"""Optional public synthetic inference. Provider secrets stay in the host process."""
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal,InvalidOperation,ROUND_CEILING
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
from financial_policy import configured,BudgetDenied,integer

class BrokerUnavailable(RuntimeError): pass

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

def route_name(cfg):
    return "openrouter-free" if cfg[:2]==("https://openrouter.ai/api/v1","openrouter/openrouter/free") else "scoped-proxy"

def budget_for(cfg):
    if not os.getenv("AGENTS365_SUPER_ADMIN_SUB","").strip():
        raise BudgetDenied("Immutable super-admin subject must be pinned")
    ledger=configured()
    if hasattr(ledger,"require_hardened"):
        ledger.require_hardened(os.getenv("AGENTS365_SUPER_ADMIN_SUB","").strip())
        ledger.require_split_authority()
    if not ledger.ready(route_name(cfg)):raise BudgetDenied("Financial policy disabled")
    with ledger.tx() as (db,c):
        db.execute("SELECT 1 FROM security_events LIMIT 1").fetchone()
    return ledger

def enabled():
    cfg=config()
    if not cfg:return False
    try:budget_for(cfg);return True
    except BudgetDenied:return False

@dataclass(frozen=True)
class ProviderReply:
    content: str
    prompt_tokens: int|None=None
    completion_tokens: int|None=None
    reported_microusd: int|None=None

def reported_cost(response):
    # Provider/SDK-reported value, not independently reconciled invoice data.
    try:
        value=getattr(response,"_hidden_params",{}).get("response_cost")
        if value is None:return None
        amount=int((Decimal(str(value))*1_000_000).to_integral_value(rounding=ROUND_CEILING))
        return amount if integer(amount) else None
    except (InvalidOperation,ValueError,TypeError,OverflowError,AttributeError):return None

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
    usage=getattr(response,"usage",None)
    prompt_tokens=getattr(usage,"prompt_tokens",None)
    completion_tokens=getattr(usage,"completion_tokens",None)
    return ProviderReply(value,prompt_tokens if integer(prompt_tokens) else None,
        completion_tokens if integer(completion_tokens) else None,reported_cost(response))

@contextmanager
def broker(payload,agent):
    if not payload.get("live",False):
        yield {}
        return
    if agent!="executive-operations" or payload.get("demo") is not True or payload.get("transcript")!=GOLDEN_TRANSCRIPT:
        raise BrokerUnavailable("Only the exact fictional meeting may use remote inference")
    cfg=config()
    if not cfg:raise BrokerUnavailable("Live inference not configured")
    try:
        ledger=budget_for(cfg)
        grant=POLICY.claim()
        subject,approver=POLICY.grant_details(grant)
        if approver!=os.getenv("AGENTS365_SUPER_ADMIN_SUB","").strip():
            raise Denied("Grant approver does not match pinned admin subject")
    except (Denied,BudgetDenied) as exc: raise BrokerUnavailable("Live financial approval required") from exc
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
                attempt=calls
            reservation=None
            outcome_written=False
            try:
                if not active.is_set() or not POLICY.valid(grant) or config()!=cfg or approver!=os.getenv("AGENTS365_SUPER_ADMIN_SUB","").strip():raise BrokerUnavailable("Closed")
                reservation=ledger.reserve_authorized(grant+":"+str(attempt),grant,subject,approver,route_name(cfg),cfg[1])
                if not active.is_set() or not POLICY.valid(grant) or config()!=cfg or approver!=os.getenv("AGENTS365_SUPER_ADMIN_SUB","").strip() or not ledger.ready(route_name(cfg)):
                    ledger.finish(reservation,"discarded");outcome_written=True
                    raise BrokerUnavailable("Closed")
                reply=provider_request(cfg)
                permitted=active.is_set() and POLICY.valid(grant) and config()==cfg and approver==os.getenv("AGENTS365_SUPER_ADMIN_SUB","").strip() and ledger.ready(route_name(cfg))
                ledger.finish(reservation,"returned" if permitted else "discarded",reply.prompt_tokens,reply.completion_tokens,reply.reported_microusd)
                outcome_written=True
                if not permitted:raise BrokerUnavailable("Closed")
                self.reply(200,{"content":reply.content})
            except Exception:
                if reservation and not outcome_written:
                    try:ledger.finish(reservation,"uncertain")
                    except BudgetDenied:pass  # Reservation remains consumed even if outcome is unavailable.
                self.reply(503,{"error":"inference unavailable"})
    srv=ThreadingHTTPServer(("127.0.0.1",0),Handler)
    thread=threading.Thread(target=srv.serve_forever,kwargs={"poll_interval":0.1},daemon=True)
    thread.start()
    try:
        yield {"AGENTS365_BROKER_PORT":str(srv.server_port),"AGENTS365_BROKER_TOKEN":token}
    finally:
        active.clear();srv.shutdown();srv.server_close();thread.join(timeout=1)
