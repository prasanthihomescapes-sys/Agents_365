"""Killable subprocess adapter. Process separation is not an OS security sandbox."""
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

STDERR_ERROR_LIMIT = 4096
ALLOWED_WORKER_ERROR_CODES = frozenset({
    "ollama_unreachable",
    "ollama_timeout",
    "ollama_http_error",
    "ollama_response_too_large",
    "ollama_invalid_envelope",
})

class AdapterStopped(RuntimeError): pass
class AdapterTimeout(RuntimeError): pass
class AdapterFailure(RuntimeError):
    def __init__(self, message, *, error_code="worker_failed", retryable=True):
        super().__init__(message)
        self.error_code = error_code
        self.retryable = retryable

class AdapterDependencyUnavailable(AdapterFailure):
    def __init__(self, message, *, error_code="ollama_unreachable"):
        super().__init__(message, error_code=error_code, retryable=False)

def _parse_worker_error(stderr_file):
    stderr_file.seek(0)
    raw = stderr_file.read(STDERR_ERROR_LIMIT + 1)
    if not raw or len(raw) > STDERR_ERROR_LIMIT:
        return None, True
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None, True
    if not isinstance(payload, dict) or set(payload) != {"error_code", "retryable"}:
        return None, True
    code = payload.get("error_code")
    retryable = payload.get("retryable")
    if not isinstance(code, str) or code not in ALLOWED_WORKER_ERROR_CODES or type(retryable) is not bool:
        return None, True
    return code, retryable

class ProcessAdapter:
    def __init__(self,name,timeout):
        self.name=name
        self.timeout=timeout

    def invoke(self,payload,permitted):
        if not permitted(): raise AdapterStopped("disabled")
        script=Path(__file__).resolve().with_name("worker_entry.py")
        env={k:os.environ[k] for k in ("PATH","SYSTEMROOT","WINDIR","LANG","LC_ALL") if k in os.environ}
        env.update(PYTHONNOUSERSITE="1",PYTHONDONTWRITEBYTECODE="1")
        with tempfile.TemporaryDirectory(prefix="agents365-worker-") as d:
            env["HOME"]=d
            env["TMPDIR"]=d
            with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
                proc=subprocess.Popen([sys.executable,str(script),self.name],stdin=subprocess.PIPE,stdout=stdout,stderr=stderr,cwd=d,env=env,start_new_session=(os.name=="posix"))
                start=time.monotonic()
                try:
                    data=json.dumps(payload,ensure_ascii=False).encode()
                    # communicate manages stdin without blocking the polling loop indefinitely.
                    first=True
                    while True:
                        if not permitted(): raise AdapterStopped("disabled during execution")
                        if time.monotonic()-start>=self.timeout: raise AdapterTimeout("adapter deadline")
                        if os.fstat(stdout.fileno()).st_size>1_000_000 or os.fstat(stderr.fileno()).st_size>1_000_000:
                            raise AdapterFailure("worker output exceeds limit")
                        try:
                            proc.communicate(input=data if first else None,timeout=0.2)
                            break
                        except subprocess.TimeoutExpired:
                            first=False
                    if not permitted(): raise AdapterStopped("disabled before output")
                    if proc.returncode!=0:
                        error_code, retryable = _parse_worker_error(stderr)
                        if error_code is None:
                            raise AdapterFailure("worker exited unsuccessfully", error_code="worker_failed", retryable=True)
                        if not retryable:
                            raise AdapterDependencyUnavailable("worker dependency unavailable", error_code=error_code)
                        raise AdapterFailure("worker exited unsuccessfully", error_code=error_code, retryable=True)
                    stdout.seek(0)
                    raw=stdout.read(1_000_001)
                    if len(raw)>1_000_000: raise AdapterFailure("worker output exceeds limit")
                    return json.loads(raw)
                finally:
                    # Kill process group on POSIX, including ordinary descendants. On Windows only child.
                    if os.name=="posix":
                        try: os.killpg(proc.pid,signal.SIGKILL)
                        except ProcessLookupError: pass
                    elif proc.poll() is None: proc.kill()
                    proc.wait()
