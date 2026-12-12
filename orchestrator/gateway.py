"""Killable subprocess adapter. Process separation is not an OS security sandbox."""
import json
import os
import queue
import selectors
import signal
import subprocess
import sys
import tempfile
import threading
import time
import weakref
from pathlib import Path

MAX_OUTPUT_BYTES = 1_000_000
POLL_INTERVAL = 0.05

class AdapterStopped(RuntimeError): pass
class AdapterTimeout(RuntimeError): pass
class AdapterFailure(RuntimeError): pass


def _terminate_state(state, graceful=False):
    proc = state.get("proc")
    state["proc"] = None
    state["generation"] = None
    if proc is not None:
        if graceful and proc.poll() is None and proc.stdin is not None:
            try:
                proc.stdin.close()
            except OSError:
                pass
            try:
                proc.wait(timeout=0.1)
            except subprocess.TimeoutExpired:
                pass
        # Kill process group on POSIX, including ordinary descendants. On Windows only child.
        if os.name == "posix":
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        elif proc.poll() is None:
            proc.kill()
        for pipe in (proc.stdin, proc.stdout, proc.stderr):
            if pipe is not None:
                try:
                    pipe.close()
                except OSError:
                    pass
        try:
            proc.wait()
        except Exception:
            pass
    tmpdir = state.get("tmpdir")
    state["tmpdir"] = None
    if tmpdir is not None:
        try:
            tmpdir.cleanup()
        except OSError:
            pass


class ProcessAdapter:
    def __init__(self, name, timeout):
        self.name = name
        self.timeout = timeout
        self._state = {"proc": None, "tmpdir": None, "generation": None}
        self._lock = threading.Lock()
        self._finalizer = weakref.finalize(self, _terminate_state, self._state, True)

    @property
    def pid(self):
        proc = self._state.get("proc")
        return proc.pid if proc is not None and proc.poll() is None else None

    def close(self):
        with self._lock:
            _terminate_state(self._state, graceful=True)

    def _kill(self):
        _terminate_state(self._state, graceful=False)

    def _spawn(self, generation):
        script = Path(__file__).resolve().with_name("worker_entry.py")
        env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "WINDIR", "LANG", "LC_ALL") if k in os.environ}
        env["PYTHONNOUSERSITE"] = "1"
        tmpdir = tempfile.TemporaryDirectory(prefix="agents365-worker-")
        env["HOME"] = tmpdir.name
        env["TMPDIR"] = tmpdir.name
        try:
            proc = subprocess.Popen(
                [sys.executable, str(script), self.name],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=0,
                cwd=tmpdir.name,
                env=env,
                start_new_session=(os.name == "posix"),
            )
        except Exception:
            tmpdir.cleanup()
            raise
        if os.name == "posix":
            for pipe in (proc.stdin, proc.stdout, proc.stderr):
                os.set_blocking(pipe.fileno(), False)
        self._state["proc"] = proc
        self._state["tmpdir"] = tmpdir
        self._state["generation"] = generation
        return proc

    def _exchange_posix(self, proc, data, permitted, deadline):
        stdin_fd = proc.stdin.fileno()
        stdout_fd = proc.stdout.fileno()
        stderr_fd = proc.stderr.fileno()
        mv = memoryview(data)
        written = 0
        stdout_buf = bytearray()
        stderr_bytes = 0
        sel = selectors.DefaultSelector()
        try:
            sel.register(stdin_fd, selectors.EVENT_WRITE, "stdin")
            sel.register(stdout_fd, selectors.EVENT_READ, "stdout")
            sel.register(stderr_fd, selectors.EVENT_READ, "stderr")
            while True:
                if not permitted():
                    self._kill()
                    raise AdapterStopped("disabled during execution")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    self._kill()
                    raise AdapterTimeout("adapter deadline")
                events = sel.select(timeout=min(POLL_INTERVAL, remaining))
                for key, _ in events:
                    tag = key.data
                    if tag == "stdin":
                        try:
                            n = os.write(stdin_fd, mv[written:])
                        except BlockingIOError:
                            continue
                        except OSError:
                            self._kill()
                            raise AdapterFailure("worker exited unsuccessfully")
                        written += n
                        if written >= len(data):
                            sel.unregister(stdin_fd)
                    elif tag == "stdout":
                        try:
                            chunk = os.read(stdout_fd, 65536)
                        except BlockingIOError:
                            continue
                        except OSError:
                            self._kill()
                            raise AdapterFailure("worker exited unsuccessfully")
                        if not chunk:
                            self._kill()
                            raise AdapterFailure("worker exited unsuccessfully")
                        stdout_buf.extend(chunk)
                        if len(stdout_buf) + stderr_bytes > MAX_OUTPUT_BYTES:
                            self._kill()
                            raise AdapterFailure("worker output exceeds limit")
                        nl = stdout_buf.find(b"\n")
                        if nl != -1:
                            if nl != len(stdout_buf) - 1:
                                self._kill()
                                raise AdapterFailure("unexpected worker output")
                            if written >= len(data):
                                return bytes(stdout_buf[:nl])
                    elif tag == "stderr":
                        try:
                            chunk = os.read(stderr_fd, 65536)
                        except BlockingIOError:
                            continue
                        except OSError:
                            sel.unregister(stderr_fd)
                            continue
                        if not chunk:
                            sel.unregister(stderr_fd)
                            continue
                        stderr_bytes += len(chunk)
                        if len(stdout_buf) + stderr_bytes > MAX_OUTPUT_BYTES:
                            self._kill()
                            raise AdapterFailure("worker output exceeds limit")
        finally:
            sel.close()

    def _exchange_windows(self, proc, data, permitted, deadline):
        result_q = queue.Queue()

        def io_worker():
            try:
                proc.stdin.write(data)
                proc.stdin.flush()
                line = proc.stdout.readline(MAX_OUTPUT_BYTES + 2)
                result_q.put(("ok", line))
            except BaseException as exc:
                result_q.put(("err", exc))

        t = threading.Thread(target=io_worker, daemon=True)
        t.start()
        while True:
            if not permitted():
                self._kill()
                raise AdapterStopped("disabled during execution")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self._kill()
                raise AdapterTimeout("adapter deadline")
            try:
                kind, value = result_q.get(timeout=min(POLL_INTERVAL, remaining))
                break
            except queue.Empty:
                continue
        if kind == "err" or not value:
            self._kill()
            raise AdapterFailure("worker exited unsuccessfully")
        raw = value.rstrip(b"\r\n")
        if len(raw) > MAX_OUTPUT_BYTES:
            self._kill()
            raise AdapterFailure("worker output exceeds limit")
        return raw

    def invoke(self, payload, permitted, generation=None):
        with self._lock:
            if not permitted():
                self._kill()
                raise AdapterStopped("disabled")
            proc = self._state.get("proc")
            if proc is not None and (proc.poll() is not None or self._state.get("generation") != generation):
                self._kill()
                proc = None
            if proc is None:
                proc = self._spawn(generation)
            data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8") + b"\n"
            deadline = time.monotonic() + self.timeout
            try:
                if os.name == "posix":
                    raw = self._exchange_posix(proc, data, permitted, deadline)
                else:
                    raw = self._exchange_windows(proc, data, permitted, deadline)
                if not permitted():
                    self._kill()
                    raise AdapterStopped("disabled before output")
                try:
                    return json.loads(raw)
                except Exception:
                    self._kill()
                    raise AdapterFailure("invalid worker output")
            except (AdapterStopped, AdapterTimeout, AdapterFailure):
                raise
            except BaseException:
                self._kill()
                raise
