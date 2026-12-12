"""First downstream contract: Meeting-to-Action."""
import sys
from pathlib import Path
from core import Contract, Registry

def __getattr__(name):
    if name == "SAMPLE":
        meeting_dir = str(Path(__file__).resolve().parents[1] / "meeting-to-action")
        if meeting_dir not in sys.path:
            sys.path.insert(0, meeting_dir)
        from agent import SAMPLE
        return SAMPLE
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

INPUT={"type":"object","properties":{"transcript":{"type":"string","minLength":1,"maxLength":24000},"demo":{"type":"boolean"},"model":{"type":"string","maxLength":100}},"required":["transcript","demo"],"additionalProperties":False}
OUTPUT={"type":"object","properties":{"accepted":{"type":"array","items":{"type":"object","required":["kind","text","owner","deadline","evidence"],"properties":{k:{"type":"string"} for k in ["kind","text","owner","deadline","evidence"]},"additionalProperties":False}},"issues":{"type":"array","items":{"type":"string"}},"minutes":{"type":"string"},"email":{"type":"string"}},"required":["accepted","issues","minutes","email"],"additionalProperties":False}

from gateway import ProcessAdapter
from evals.meeting import evaluate, RUBRIC_VERSION
from evals.workers import evaluate as worker_evaluate
from functools import partial

def obj(props):
    return {"type":"object","properties":props,"required":list(props),"additionalProperties":False}
def arr(schema): return {"type":"array","items":schema,"maxItems":1000}
S={"type":"string","maxLength":24000}
ITEM=obj({k:S for k in ("kind","text","owner","deadline","evidence")})
RECORD=obj({k:S for k in ("id","task","owner","deadline","evidence")})
FLAG=obj({"id":S,"code":{"enum":["missing_owner","missing_deadline","overdue","deadline_requires_resolution"]}})
DRAFT=obj({**RECORD["properties"],"status":{"const":"draft"},"recipient":{"type":"null"}})
RECORDS=arr(RECORD)
FLAGS=arr(FLAG)
DRAFTS=arr(DRAFT)

def registry():
    reg=Registry()
    reg.register(Contract("meeting-to-action","0.3",("meeting.minutes",),INPUT,OUTPUT,RUBRIC_VERSION,"owner_acceptance_of_accurate_draft",max_seconds=250),ProcessAdapter("meeting-to-action",240),evaluate)
    specs=[
        ("commitment-ledger","commitments.normalize",obj({"items":arr(ITEM)}),obj({"records":RECORDS})),
        ("risk-deadline","commitments.risk",obj({"records":RECORDS,"as_of":{"type":"string","pattern":r"^\d{4}-\d{2}-\d{2}$"}}),obj({"flags":FLAGS})),
        ("followup-drafting","followup.draft",obj({"records":RECORDS}),obj({"drafts":DRAFTS})),
        ("executive-briefing","briefing.draft",obj({"records":RECORDS,"flags":FLAGS,"drafts":DRAFTS,"unavailable":arr(S)}),obj({"commitments":{"type":"integer","minimum":0},"risk_flags":{"type":"integer","minimum":0},"drafts":{"type":"integer","minimum":0},"commitment_ids":arr(S),"unavailable":arr(S),"status":{"const":"draft"}})),
    ]
    for name,kind,ins,outs in specs:
        reg.register(Contract(name,"1", (kind,),ins,outs,"1","independent_exact_invariants",max_seconds=15),ProcessAdapter(name,10),partial(worker_evaluate,name))
    return reg
