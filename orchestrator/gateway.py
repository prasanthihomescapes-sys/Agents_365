"""Killable subprocess adapter. Process separation is not an OS security sandbox."""
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

class AdapterStopped(RuntimeError): pass
class AdapterTimeout(RuntimeError): pass
class AdapterFailure(RuntimeError): pass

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
                    poll_interval=0.2
                    max_poll_interval=1.0
                    next_check=start+poll_interval
                    while True:
                        now=time.monotonic()
                        if now>=next_check:
                            if not permitted(): raise AdapterStopped("disabled during execution")
                            poll_interval=min(poll_interval*2,max_poll_interval)
                            next_check=now+poll_interval
                        if now-start>=self.timeout: raise AdapterTimeout("adapter deadline")
                        if os.fstat(stdout.fileno()).st_size>1_000_000 or os.fstat(stderr.fileno()).st_size>1_000_000:
                            raise AdapterFailure("worker output exceeds limit")
                        try:
                            wait=min(0.2,max(0.0,next_check-now))
                            proc.communicate(input=data if first else None,timeout=wait)
                            break
                        except subprocess.TimeoutExpired:
                            first=False
                    if not permitted(): raise AdapterStopped("disabled before output")
                    if proc.returncode!=0: raise AdapterFailure("worker exited unsuccessfully")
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
