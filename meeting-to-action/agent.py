"""Local-only meeting workflow. Transcript content is untrusted data."""
import json
from typing import TypedDict
from chain import extract_items
from langchain_core.exceptions import OutputParserException

SAMPLE = '''Maya: We approved the pilot for three stores.
Arun: I will deliver the dashboard by Friday.
Maya: I will share the store list by Wednesday.
Leena: We still need to confirm the pilot budget.
Arun: I will check the data quality.'''
SAMPLE_ITEMS = [
    dict(kind='decision', text='Approved pilot for three stores', owner='', deadline='', evidence='Maya: We approved the pilot for three stores.'),
    dict(kind='action', text='Deliver the dashboard', owner='Arun', deadline='Friday', evidence='Arun: I will deliver the dashboard by Friday.'),
    dict(kind='action', text='Share the store list', owner='Maya', deadline='Wednesday', evidence='Maya: I will share the store list by Wednesday.'),
    dict(kind='question', text='Confirm the pilot budget', owner='', deadline='', evidence='Leena: We still need to confirm the pilot budget.'),
    dict(kind='action', text='Check the data quality', owner='Arun', deadline='', evidence='Arun: I will check the data quality.'),
]
FIELDS = ['kind','text','owner','deadline','evidence']
SCHEMA = {'type':'object','properties':{'items':{'type':'array','items':{'type':'object','properties':{f:({'type':'string','enum':['action','decision','question']} if f=='kind' else {'type':'string'}) for f in FIELDS},'required':FIELDS,'additionalProperties':False}}},'required':['items'],'additionalProperties':False}

_SAFE_PARSE_ERRORS = {
    "Non-finite value": "JSON syntax error: non-finite numeric value is not allowed",
    "Invalid JSON response": "JSON syntax error: response is not a valid bounded JSON string",
    "Expected top-level JSON object": "Schema error: expected a top-level JSON object with an 'items' array",
    "Missing required 'items' key": "Schema error: missing required 'items' key",
    "Unexpected top-level keys; expected only 'items'": "Schema error: unexpected top-level keys; only 'items' is allowed",
    "Expected 'items' to be a JSON array": "Schema error: expected 'items' to be a JSON array",
    "Expected items object": "Schema error: expected a JSON object with an 'items' array",
}

def _sanitize_parse_error(exc):
    if isinstance(exc, json.JSONDecodeError):
        return f"JSON syntax error: {exc.msg} (line {exc.lineno}, column {exc.colno})"
    if isinstance(exc, OutputParserException):
        return "Output parser error: model output could not be parsed as valid JSON"
    if isinstance(exc, ValueError):
        msg = exc.args[0] if exc.args and isinstance(exc.args[0], str) else ""
        if msg in _SAFE_PARSE_ERRORS:
            return _SAFE_PARSE_ERRORS[msg]
    return f"Parse error: invalid model response ({type(exc).__name__})"

class State(TypedDict, total=False):
    transcript: str
    model: str
    demo: bool
    items: list
    parse_error: str
    accepted: list
    issues: list
    attempts: int
    minutes: str
    email: str


def extract(state: State):
    transcript = state['transcript'].strip()
    if not transcript or len(transcript)>24000:
        raise ValueError('Enter 1–24,000 characters of authorized transcript.')
    attempts = state.get('attempts',0)+1
    demo=state.get('demo',False)
    if demo and transcript != SAMPLE:
        raise ValueError('Demo mode supports only the included example. Use Ollama for other transcripts.')
    try:
        items=extract_items(transcript,state.get('issues',[]),SCHEMA,state.get('model','qwen2.5:3b'),
                            fixture=SAMPLE_ITEMS if demo else None)
        return {'items':items,'attempts':attempts,'parse_error':''}
    except (ValueError,KeyError,TypeError,OutputParserException) as exc:
        return {'items':[], 'attempts':attempts, 'parse_error':_sanitize_parse_error(exc)}


def verify(state: State):
    accepted, issues, seen = [], [], set()
    if state.get('parse_error'):
        issues.append(state['parse_error'])
    transcript=state['transcript'].strip()
    for i,item in enumerate(state.get('items',[])):
        if not isinstance(item,dict) or any(not isinstance(item.get(f),str) for f in FIELDS):
            issues.append(f'Item {i+1}: invalid structure'); continue
        item={f:item[f].strip() for f in FIELDS}
        quote=item['evidence']
        if item['kind'] not in ('action','decision','question') or not item['text'] or not quote or quote not in transcript:
            issues.append(f'Item {i+1}: missing exact source evidence or invalid item'); continue
        if any(item[f] and item[f].casefold() not in quote.casefold() for f in ('owner','deadline')):
            issues.append(f'Item {i+1}: owner or deadline not found in evidence'); continue
        key=tuple(item[f] for f in FIELDS)
        if key not in seen:
            accepted.append(item); seen.add(key)
    return {'accepted':accepted,'issues':issues}


def route(state: State):
    return 'extract' if state.get('issues') and state.get('attempts',0)<2 else 'draft'


def draft(state: State):
    items=state.get('accepted',[])
    sections={'decision':[], 'action':[], 'question':[]}
    for item in items:
        detail=item['text']
        if item['kind']=='action':
            detail+=f" | Owner: {item['owner'] or 'Unassigned'} | Due: {item['deadline'] or 'Not specified'}"
        sections[item['kind']].append(detail)
    minutes=['# Draft meeting minutes', 'Human review required. Exact quotes are checked; semantic accuracy still requires review.', '## Summary', f"{len(sections['decision'])} decisions, {len(sections['action'])} action items, {len(sections['question'])} open questions."]
    for kind,title in [('decision','Decisions'),('action','Action items'),('question','Open questions')]:
        minutes+=['## '+title]+(['- '+s for s in sections[kind]] or ['None extracted.'])
    minutes+=['## Source evidence']+[f"- {i['text']} — {i['evidence']}" for i in items]
    if state.get('issues'): minutes+=['## Validation warnings']+state['issues']
    email=['Subject: Draft meeting follow-up','','Hi team,','','Please review the following draft meeting outcomes:']
    for kind,title in [('decision','Decisions'),('action','Actions'),('question','Open questions')]:
        email+=['',title+':']+(['- '+s for s in sections[kind]] or ['None extracted.'])
    email+=['','Please confirm the details, responsibilities and deadlines before we proceed.','','Thanks']
    return {'minutes':'\n'.join(minutes),'email':'\n'.join(email)}


def build_graph():
    from langgraph.graph import StateGraph, START, END
    graph=StateGraph(State)
    graph.add_node('extract',extract)
    graph.add_node('verify',verify)
    graph.add_node('draft',draft)
    graph.add_edge(START,'extract')
    graph.add_edge('extract','verify')
    graph.add_conditional_edges('verify',route,{'extract':'extract','draft':'draft'})
    graph.add_edge('draft',END)
    return graph.compile()

if __name__=='__main__':
    import argparse
    from pathlib import Path
    p=argparse.ArgumentParser(); p.add_argument('--file',type=Path); p.add_argument('--model',default='qwen2.5:3b'); p.add_argument('--demo',action='store_true'); args=p.parse_args()
    if not args.demo and not args.file: p.error('Use --demo or --file transcript.txt')
    text=SAMPLE if args.demo else args.file.read_text(encoding='utf-8')
    result=build_graph().invoke({'transcript':text,'model':args.model,'demo':args.demo,'attempts':0,'issues':[]})
    print(result['minutes']+'\n\n---\n\n'+result['email'])
