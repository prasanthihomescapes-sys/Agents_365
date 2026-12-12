"""Ephemeral OCI worker adapter with kill-switch, timeout, and bounded I/O enforcement."""
from __future__ import annotations

import json
import os
import select
import signal
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

from worker_launcher import (
    MAX_OUTPUT_BYTES,
    build_oci_command,
    kill_worker_container,
    make_container_name,
    validate_worker_name,
)


class AdapterStopped(RuntimeError):
    pass


class AdapterTimeout(RuntimeError):
    pass


class AdapterFailure(RuntimeError):
    pass


class ProcessAdapter:
    """Invokes an allowlisted worker in an ephemeral, mount-free OCI container."""

    def __init__(self, name, timeout, runtime="oci", image=None, launcher_socket=None):
        self.name = validate_worker_name(name)
        self.timeout = timeout
        if runtime not in ("oci", "demo_local"):
            raise ValueError(f"Unsupported worker runtime: {runtime!r}")
        self.runtime = runtime
        self.image = image
        self.launcher_socket = launcher_socket

    def invoke(self, payload, permitted):
        if not permitted():
            raise AdapterStopped("disabled")
        if self.runtime == "demo_local":
            return self._invoke_demo_local(payload, permitted)
        sock_path = self.launcher_socket or os.environ.get("AGENTS365_LAUNCHER_SOCKET")
        if sock_path:
            return self._invoke_via_launcher_socket(sock_path, payload, permitted)
        return self._invoke_oci_direct(payload, permitted)

    def _invoke_oci_direct(self, payload, permitted):
        container_name = make_container_name()
        cmd = build_oci_command(self.name, container_name, image=self.image)
        with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=stdout,
                stderr=stderr,
                start_new_session=(os.name == "posix"),
            )
            start = time.monotonic()
            try:
                data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
                first = True
                while True:
                    if not permitted():
                        raise AdapterStopped("disabled during execution")
                    if time.monotonic() - start >= self.timeout:
                        raise AdapterTimeout("adapter deadline")
                    if os.fstat(stdout.fileno()).st_size > MAX_OUTPUT_BYTES or os.fstat(stderr.fileno()).st_size > MAX_OUTPUT_BYTES:
                        raise AdapterFailure("worker output exceeds limit")
                    try:
                        proc.communicate(input=data if first else None, timeout=0.2)
                        break
                    except subprocess.TimeoutExpired:
                        first = False
                if not permitted():
                    raise AdapterStopped("disabled before output")
                if proc.returncode != 0:
                    raise AdapterFailure("worker exited unsuccessfully")
                stdout.seek(0)
                raw = stdout.read(MAX_OUTPUT_BYTES + 1)
                if len(raw) > MAX_OUTPUT_BYTES:
                    raise AdapterFailure("worker output exceeds limit")
                return json.loads(raw)
            finally:
                kill_worker_container(container_name)
                if os.name == "posix":
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                elif proc.poll() is None:
                    proc.kill()
                proc.wait()

    def _invoke_via_launcher_socket(self, sock_path, payload, permitted):
        job_id = uuid.uuid4().hex
        req = {
            "action": "run",
            "job_id": job_id,
            "op": self.name,
            "payload": payload,
            "timeout": self.timeout,
        }
        wire = (json.dumps(req, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
        start = time.monotonic()
        cancelled = False

        def cancel_remote():
            nonlocal cancelled
            if cancelled:
                return
            cancelled = True
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as c:
                    c.settimeout(2.0)
                    c.connect(str(sock_path))
                    c.sendall((json.dumps({"action": "cancel", "job_id": job_id}) + "\n").encode("utf-8"))
            except OSError:
                pass

        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(5.0)
            conn.connect(str(sock_path))
            conn.sendall(wire)
            conn.setblocking(False)
            buf = bytearray()
            try:
                while True:
                    if not permitted():
                        cancel_remote()
                        raise AdapterStopped("disabled during execution")
                    if time.monotonic() - start >= self.timeout:
                        cancel_remote()
                        raise AdapterTimeout("adapter deadline")
                    ready, _, _ = select.select([conn], [], [], 0.2)
                    if not ready:
                        continue
                    chunk = conn.recv(65536)
                    if not chunk:
                        break
                    buf.extend(chunk)
                    if len(buf) > MAX_OUTPUT_BYTES + 4096:
                        cancel_remote()
                        raise AdapterFailure("worker output exceeds limit")
                    if b"\n" in chunk:
                        break
                if not permitted():
                    cancel_remote()
                    raise AdapterStopped("disabled before output")
                resp = json.loads(bytes(buf).decode("utf-8"))
                if not resp.get("ok"):
                    err = resp.get("error", "worker_failed")
                    if err == "timeout":
                        raise AdapterTimeout("adapter deadline")
                    raise AdapterFailure(f"launcher error: {err}")
                return resp["output"]
            except Exception:
                cancel_remote()
                raise

    def _invoke_demo_local(self, payload, permitted):
        """Public fictional demo fallback when no OCI engine is available (e.g., Render)."""
        script = Path(__file__).resolve().with_name("worker_entry.py")
        env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "WINDIR", "LANG", "LC_ALL") if k in os.environ}
        env.update(PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1")
        with tempfile.TemporaryDirectory(prefix="agents365-demo-worker-") as d:
            env["HOME"] = d
            env["TMPDIR"] = d
            with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
                proc = subprocess.Popen(
                    [sys.executable, str(script), self.name],
                    stdin=subprocess.PIPE,
                    stdout=stdout,
                    stderr=stderr,
                    cwd=d,
                    env=env,
                    start_new_session=(os.name == "posix"),
                )
                start = time.monotonic()
                try:
                    data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
                    first = True
                    while True:
                        if not permitted():
                            raise AdapterStopped("disabled during execution")
                        if time.monotonic() - start >= self.timeout:
                            raise AdapterTimeout("adapter deadline")
                        if os.fstat(stdout.fileno()).st_size > MAX_OUTPUT_BYTES or os.fstat(stderr.fileno()).st_size > MAX_OUTPUT_BYTES:
                            raise AdapterFailure("worker output exceeds limit")
                        try:
                            proc.communicate(input=data if first else None, timeout=0.2)
                            break
                        except subprocess.TimeoutExpired:
                            first = False
                    if not permitted():
                        raise AdapterStopped("disabled before output")
                    if proc.returncode != 0:
                        raise AdapterFailure("worker exited unsuccessfully")
                    stdout.seek(0)
                    raw = stdout.read(MAX_OUTPUT_BYTES + 1)
                    if len(raw) > MAX_OUTPUT_BYTES:
                        raise AdapterFailure("worker output exceeds limit")
                    return json.loads(raw)
                finally:
                    if os.name == "posix":
                        try:
                            os.killpg(proc.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                    elif proc.poll() is None:
                        proc.kill()
                    proc.wait()
