"""Narrow, non-privileged OCI worker launcher boundary."""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import socketserver
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path

DEFAULT_WORKER_IMAGE = "agents365-worker:0.5"
WORKER_UID_GID = "10003:10003"
MAX_INPUT_BYTES = 100_000
MAX_OUTPUT_BYTES = 1_000_000
MAX_TIMEOUT_SECONDS = 300

ALLOWED_WORKERS = frozenset({
    "meeting-to-action",
    "commitment-ledger",
    "risk-deadline",
    "followup-drafting",
    "executive-briefing",
    "life-management",
    "personal-finance",
    "learning-growth",
    "executive-operations",
    "business-growth",
    "business-operations",
})

_IMAGE_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._:/@-]{0,200}$")
_CONTAINER_NAME_RE = re.compile(r"^agents365-worker-[a-f0-9]{16,32}$")


def validate_worker_name(name: str) -> str:
    if not isinstance(name, str) or name not in ALLOWED_WORKERS:
        raise ValueError(f"Worker operation not in allowlist: {name!r}")
    return name


def validate_worker_image(image: str | None = None) -> str:
    resolved = image or os.environ.get("AGENTS365_WORKER_IMAGE", DEFAULT_WORKER_IMAGE)
    if not isinstance(resolved, str) or not _IMAGE_RE.match(resolved) or resolved.startswith("-"):
        raise ValueError(f"Invalid pinned worker image: {resolved!r}")
    return resolved


def make_container_name(job_id: str | None = None) -> str:
    suffix = job_id if job_id and re.fullmatch(r"[a-f0-9]{16,32}", job_id) else uuid.uuid4().hex
    return f"agents365-worker-{suffix}"


def build_oci_command(
    op_name: str,
    container_name: str,
    *,
    image: str | None = None,
    docker_bin: str | None = None,
) -> list[str]:
    """Build a hardened, mount-free OCI container invocation for a fixed worker op."""
    validate_worker_name(op_name)
    pinned_image = validate_worker_image(image)
    if not _CONTAINER_NAME_RE.match(container_name):
        raise ValueError(f"Invalid container name: {container_name!r}")
    engine = docker_bin or shutil.which("docker")
    if not engine:
        raise RuntimeError("OCI container engine (docker) not found")
    # Never mount /data, key files, or Docker control sockets.
    # Fixed image entrypoint is ["python", "/app/orchestrator/worker_entry.py"].
    return [
        engine,
        "run",
        "--rm",
        "--init",
        "--interactive",
        "--name",
        container_name,
        "--network=none",
        "--read-only",
        "--tmpfs",
        "/tmp:rw,noexec,nosuid,size=64m",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges:true",
        "--user",
        WORKER_UID_GID,
        "--cpus=1",
        "--memory=256m",
        "--pids-limit=64",
        "--env",
        "HOME=/tmp",
        "--env",
        "TMPDIR=/tmp",
        "--env",
        "PYTHONNOUSERSITE=1",
        "--env",
        "PYTHONDONTWRITEBYTECODE=1",
        pinned_image,
        op_name,
    ]


def kill_worker_container(container_name: str, *, docker_bin: str | None = None) -> None:
    """Force-remove a running worker container by validated name."""
    if not _CONTAINER_NAME_RE.match(container_name):
        return
    engine = docker_bin or shutil.which("docker")
    if not engine:
        return
    try:
        subprocess.run(
            [engine, "rm", "-f", container_name],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
            check=False,
        )
    except Exception:
        pass


class _LauncherThreadingUnixServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    allow_reuse_address = True


class WorkerLauncherServer:
    """Narrow Unix-socket launcher so domain containers never mount /var/run/docker.sock."""

    def __init__(self, socket_path: str | Path, *, image: str | None = None, docker_bin: str | None = None):
        self.socket_path = Path(socket_path)
        self.image = validate_worker_image(image)
        self.docker_bin = docker_bin or shutil.which("docker")
        self._active: dict[str, tuple[str, subprocess.Popen]] = {}
        self._lock = threading.Lock()
        self._server: _LauncherThreadingUnixServer | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self.socket_path.parent.mkdir(parents=True, exist_ok=True)
        if self.socket_path.exists():
            self.socket_path.unlink()
        launcher = self

        class Handler(socketserver.StreamRequestHandler):
            def handle(self) -> None:
                raw_line = self.rfile.readline(MAX_INPUT_BYTES + 4096)
                if not raw_line or len(raw_line) > MAX_INPUT_BYTES + 4096:
                    self._send({"ok": False, "error": "request_too_large"})
                    return
                try:
                    req = json.loads(raw_line.decode("utf-8"))
                except Exception:
                    self._send({"ok": False, "error": "invalid_json"})
                    return
                if not isinstance(req, dict):
                    self._send({"ok": False, "error": "invalid_request"})
                    return
                action = req.get("action")
                if action == "cancel":
                    job_id = str(req.get("job_id", ""))
                    launcher.cancel(job_id)
                    self._send({"ok": True})
                    return
                if action != "run":
                    self._send({"ok": False, "error": "unknown_action"})
                    return
                resp = launcher.execute(
                    op_name=req.get("op"),
                    payload=req.get("payload"),
                    timeout=req.get("timeout", 10),
                    job_id=req.get("job_id"),
                )
                self._send(resp)

            def _send(self, obj: dict) -> None:
                data = (json.dumps(obj, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
                try:
                    self.wfile.write(data)
                    self.wfile.flush()
                except BrokenPipeError:
                    pass

        self._server = _LauncherThreadingUnixServer(str(self.socket_path), Handler)
        if os.name == "posix":
            os.chmod(self.socket_path, 0o600)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self.socket_path.exists():
            try:
                self.socket_path.unlink()
            except OSError:
                pass

    def cancel(self, job_id: str) -> None:
        with self._lock:
            entry = self._active.get(job_id)
        if not entry:
            return
        cname, proc = entry
        kill_worker_container(cname, docker_bin=self.docker_bin)
        if proc.poll() is None:
            proc.kill()

    def execute(self, *, op_name: object, payload: object, timeout: object, job_id: object = None) -> dict:
        try:
            op = validate_worker_name(op_name)  # type: ignore[arg-type]
        except ValueError:
            return {"ok": False, "error": "disallowed_worker"}
        if not isinstance(timeout, (int, float)) or not 0 < float(timeout) <= MAX_TIMEOUT_SECONDS:
            return {"ok": False, "error": "invalid_timeout"}
        try:
            data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        except Exception:
            return {"ok": False, "error": "invalid_payload"}
        if len(data) > MAX_INPUT_BYTES:
            return {"ok": False, "error": "payload_too_large"}

        jid = job_id if isinstance(job_id, str) and re.fullmatch(r"[a-f0-9]{16,32}", job_id) else uuid.uuid4().hex
        cname = make_container_name(jid)
        try:
            cmd = build_oci_command(op, cname, image=self.image, docker_bin=self.docker_bin)
        except Exception as exc:
            return {"ok": False, "error": f"launcher_error:{type(exc).__name__}"}

        with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=stdout, stderr=stderr)
            with self._lock:
                self._active[jid] = (cname, proc)
            start = time.monotonic()
            try:
                first = True
                while True:
                    if time.monotonic() - start >= float(timeout):
                        return {"ok": False, "error": "timeout"}
                    if os.fstat(stdout.fileno()).st_size > MAX_OUTPUT_BYTES or os.fstat(stderr.fileno()).st_size > MAX_OUTPUT_BYTES:
                        return {"ok": False, "error": "output_limit"}
                    try:
                        proc.communicate(input=data if first else None, timeout=0.2)
                        break
                    except subprocess.TimeoutExpired:
                        first = False
                if proc.returncode != 0:
                    return {"ok": False, "error": "worker_failed"}
                stdout.seek(0)
                raw = stdout.read(MAX_OUTPUT_BYTES + 1)
                if len(raw) > MAX_OUTPUT_BYTES:
                    return {"ok": False, "error": "output_limit"}
                return {"ok": True, "output": json.loads(raw)}
            except Exception:
                return {"ok": False, "error": "worker_failed"}
            finally:
                with self._lock:
                    self._active.pop(jid, None)
                kill_worker_container(cname, docker_bin=self.docker_bin)
                if proc.poll() is None:
                    proc.kill()
                proc.wait()
