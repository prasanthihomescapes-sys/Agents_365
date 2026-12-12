"""Approved six-agent registry; closed schemas and edition/domain allowlists."""
from functools import partial
from core import Registry,Contract
from gateway import ProcessAdapter
from evals.domains import evaluate
from adapters import obj,arr,S,ITEM,RECORD,FLAGS,DRAFTS,RECORDS,OUTPUT

I={"type":"integer","minimum":0,"maximum":10**12}
N={"type":"integer","minimum":-10**15,"maximum":10**15}
B={"type":"boolean"}
D={"type":"string","pattern":r"^\d{4}-\d{2}-\d{2}$"}
CUR={"type":"string","pattern":"^[A-Z]{3}$"}
ID={"type":"string","minLength":1,"maxLength":128}
MODEL={"type":"string","minLength":1,"maxLength":100,"pattern":r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$"}
BRIEF=obj({"commitments":I,"risk_flags":I,"drafts":I,"commitment_ids":arr(S),"unavailable":arr(S),"status":{"const":"draft"}})
SPECS={
 "life-management":("personal","life.reminders",obj({"as_of":D,"tasks":arr(obj({"id":ID,"category":{"enum":["bill","exercise","travel","family","errand","renewal","other"]},"due":D,"lead_days":I,"done":B}))}),obj({"reminders":arr(obj({"id":ID,"category":S,"days_remaining":N}))})),
 "personal-finance":("personal","finance.summary",obj({"currency":CUR,"budget_minor":I,"expenses":arr(obj({"id":ID,"amount_minor":I}))}),obj({"currency":CUR,"expense_total_minor":N,"remaining_minor":N})),
 "learning-growth":("personal","learning.progress",obj({"modules":arr(obj({"id":ID,"done":B}))}),obj({"completed":I,"total":I,"completion_bps":I,"next_module":{"type":["string","null"]}})),
 "executive-operations":("business","executive.meeting",{"type":"object","properties":{"transcript":{"type":"string","minLength":1,"maxLength":24000},"demo":B,"as_of":D,"model":MODEL},"required":["transcript","demo","as_of"],"additionalProperties":False},obj({"meeting":OUTPUT,"records":RECORDS,"flags":FLAGS,"drafts":DRAFTS,"brief":BRIEF})),
 "business-growth":("business","growth.pipeline",obj({"leads":arr(obj({"id":ID,"stage":{"enum":["open","won","lost"]},"followup_due":B}))}),obj({"leads":I,"won":I,"conversion_bps":I,"followup_ids":arr(ID)})),
 "business-operations":("business","operations.variance",obj({"currency":CUR,"projects":arr(obj({"id":ID,"planned_days":I,"actual_days":I,"planned_cost_minor":I,"actual_cost_minor":I}))}),obj({"currency":CUR,"variances":arr(obj({"id":ID,"schedule_days":N,"cost_minor":N}))})),
}
EDITIONS={"personal":("life-management","personal-finance","learning-growth"),
"executive":("life-management","personal-finance","learning-growth","executive-operations"),
"business":("executive-operations","business-growth","business-operations"),
"enterprise":tuple(SPECS)}

def registry(edition,domain):
    if edition not in EDITIONS or domain not in ("personal","business"): raise ValueError("Unknown edition/domain")
    reg=Registry()
    for name in EDITIONS[edition]:
        d,kind,ins,outs=SPECS[name]
        if d!=domain:continue
        timeout=240 if name=="executive-operations" else 10
        reg.register(Contract(name,"1",(kind,),ins,outs,"1","independently_verified_domain_outcome",max_seconds=timeout+5),ProcessAdapter(name,timeout),partial(evaluate,name))
    return reg
