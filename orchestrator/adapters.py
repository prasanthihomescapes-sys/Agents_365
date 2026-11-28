"""First downstream contract: Meeting-to-Action."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"meeting-to-action"))
from agent import SAMPLE, build_graph
from core import Contract, Registry

INPUT={"type":"object","properties":{"transcript":{"type":"string","minLength":1,"maxLength":24000},"demo":{"type":"boolean"},"model":{"type":"string","maxLength":100}},"required":["transcript","demo"],"additionalProperties":False}
OUTPUT={"type":"object","properties":{"accepted":{"type":"array","items":{"type":"object","required":["kind","text","owner","deadline","evidence"],"properties":{k:{"type":"string"} for k in ["kind","text","owner","deadline","evidence"]},"additionalProperties":False}},"issues":{"type":"array","items":{"type":"string"}},"minutes":{"type":"string"},"email":{"type":"string"}},"required":["accepted","issues","minutes","email"],"additionalProperties":False}

def handle(payload):
    result=build_graph().invoke({**payload,"attempts":0,"issues":[]})
    return {k:result[k] for k in OUTPUT["required"]}

from evals.meeting import evaluate, RUBRIC_VERSION

def registry():
    reg=Registry()
    reg.register(Contract("meeting-to-action","0.2",("meeting.minutes",),INPUT,OUTPUT,RUBRIC_VERSION,"owner_acceptance_of_accurate_draft",max_seconds=250),handle,evaluate)
    return reg
