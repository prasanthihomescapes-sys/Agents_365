"""Optional public synthetic inference. Provider secrets stay in the host process."""
from contextlib import contextmanager
from datetime import datetime,timezone
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import hmac
import json
import os
import secrets
import threading
from urllib.parse import urlsplit
import re
from evals.meeting import GOLDEN_TRANSCRIPT
from access_policy import POLICY,Denied

class BrokerUnavailable(RuntimeError): pass

_lock=threading.Lock()
_day=""
_count=0
DAILY_CALLS=8
MAX_RESPONSE=64000
MAX_TOKENS=1200

def config():
    if os.getenv("AGENTS365_LIVE_ENABLED")!="1" or os.getenv("AGENTS365_QUOTA_CONFIRMED")!="1":
        return None
    provider=os.getenv("AGENTS365_INFERENCE_PROVIDER","openrouter")
    key=os.getenv("AGENTS365_INFERENCE_KEY")
    if not key:return None
    if provider=="openrouter":
        return ("https://openrouter.ai/api/v1","openrouter/openrouter/free",key)
    if provider=="litellm":
        base=os.getenv("AGENTS365_INFERENCE_BASE","").rstrip("/")
        model=os.getenv("AGENTS365_INFERENCE_MODEL","")
        u=urlsplit(base)
        if u.scheme!="https" or not u.hostname or u.username or u.password or u.query or u.fragment or not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}",model):
            return None
        return (base,"openai/"+model,key)
    return None

def enabled():return config() is not None

def reserve():
    global _day,_count
    today=datetime.now(timezone.utc).date().isoformat()
    with _lock:
        if today!=_day:_day,_count=today,0
        if _count>=DAILY_CALLS:raise BrokerUnavailable("Process quota exhausted")
        _count+=1

def sdk_completion(**kwargs):
    # Load only for opt-in live execution. Do not fetch remote model-cost metadata.
    os.environ["LITELLM_LOCAL_MODEL_COST_MAP"]="True"
    os.environ["LITELLM_LOCAL_AUTOROUTER_PRESETS"]="True"
    import litellm
    litellm.telemetry=False
    litellm.suppress_debug_info=True
    return litellm.completion(**kwargs)

def provider_request(cfg):
    # No caller-controlled endpoint, model, tools, messages or fallback.
    base,model,key=cfg
    prompt=("Return exactly one JSON object with key items, a list. Each item has string fields "
            "kind (action, decision or question), text, owner, deadline, evidence. "
            "Use exact full source lines for evidence; use empty owner/deadline when not explicit. "
            "Include all explicit decisions, actions and open questions. For action text use concise imperative "
            "wording; for decisions use past tense. No extra fields or markdown.")
    response=sdk_completion(model=model,api_base=base,api_key=key,
        messages=[{"role":"system","content":prompt},{"role":"user","content":GOLDEN_TRANSCRIPT}],
        temperature=0,max_tokens=MAX_TOKENS,stream=False,timeout=15,num_retries=0,max_retries=0)
    value=response.choices[0].message.content
    if not isinstance(value,str) or len(value.encode())>MAX_RESPONSE:
        raise BrokerUnavailable("Invalid or oversized response")
    return value

@contextmanager
def broker(payload,agent):
    if not payload.get("live",False):
        yield {}
        return
    if agent!="executive-operations" or payload.get("demo") is not True or payload.get("transcript")!=GOLDEN_TRANSCRIPT:
        raise BrokerUnavailable("Only the exact fictional meeting may use remote inference")
    cfg=config()
    if not cfg:raise BrokerUnavailable("Live inference not configured")
    try: grant=POLICY.claim()
    except Denied as exc: raise BrokerUnavailable("Live approval required") from exc
    token=secrets.token_urlsafe(32)
    active=threading.Event();active.set()
    lock=threading.Lock()
    calls=0
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def setup(self):
            super().setup()
            self.connection.settimeout(3)
        def reply(self,status,data):
            raw=json.dumps(data).encode()
            try:
                self.send_response(status);self.send_header("Content-Type","application/json")
                self.send_header("Content-Length",str(len(raw)));self.end_headers();self.wfile.write(raw)
            except (OSError,TimeoutError):pass
        def do_POST(self):
            nonlocal calls
            if (not active.is_set() or not POLICY.valid(grant) or self.path!="/infer" or
                not hmac.compare_digest(self.headers.get("Authorization",""),"Bearer "+token) or
                self.headers.get("Content-Length","0")!="0" or self.headers.get("Transfer-Encoding")):
                self.reply(403,{"error":"denied"});return
            with lock:
                if calls>=2:self.reply(429,{"error":"invocation quota"});return
                calls+=1
            try:
                reserve()
                if not active.is_set() or not POLICY.valid(grant):raise BrokerUnavailable("Closed")
                value=provider_request(cfg)
                if not active.is_set() or not POLICY.valid(grant):raise BrokerUnavailable("Closed")
                self.reply(200,{"content":value})
            except Exception:
                self.reply(503,{"error":"inference unavailable"})
    srv=ThreadingHTTPServer(("127.0.0.1",0),Handler)
    thread=threading.Thread(target=srv.serve_forever,kwargs={"poll_interval":0.1},daemon=True)
    thread.start()
    try:
        yield {"AGENTS365_BROKER_PORT":str(srv.server_port),"AGENTS365_BROKER_TOKEN":token}
    finally:
        active.clear();srv.shutdown();srv.server_close();thread.join(timeout=1)
