"""Local-only meeting workflow. Transcript content is untrusted data."""
from typing import TypedDict
import re
from collections import Counter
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

class State(TypedDict, total=False):
    transcript: str
    model: str
    demo: bool
    live: bool
    items: list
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
    live=state.get('live',False)
    if live and not demo: raise ValueError('Live broker is fictional-only')
    if demo and transcript != SAMPLE:
        raise ValueError('Demo mode supports only the included example. Use Ollama for other transcripts.')
    try:
        items=extract_items(transcript,state.get('issues',[]),SCHEMA,state.get('model','qwen2.5:3b'),
                            fixture=SAMPLE_ITEMS if demo and not live else None, live=live)
        return {'items':items,'attempts':attempts}
    except (ValueError,KeyError,TypeError,OutputParserException):
        return {'items':[None], 'attempts':attempts}


def words(text):
    return re.findall(r"\w+",text.casefold())

def literal_phrase(phrase,source):
    needle=words(phrase)
    hay=words(source)
    return bool(needle) and any(hay[i:i+len(needle)]==needle for i in range(len(hay)))

def grounded(item,lines):
    quote=item["evidence"]
    if quote not in lines or not quote:return False
    speaker,sep,body=quote.partition(":")
    # Only a plausible leading speaker label is treated as a label.
    labeled=bool(sep and speaker.strip() and len(speaker)<=80 and re.fullmatch(r"[\w .'-]+",speaker))
    body=body if labeled else quote
    target=words(item["text"])
    if not target or Counter(target)-Counter(words(body)):return False
    owner=item["owner"]
    if owner and (owner.casefold()!=speaker.strip().casefold() if labeled else not literal_phrase(owner,body)):
        return False
    if item["deadline"] and not literal_phrase(item["deadline"],body):return False
    return True

def verify(state: State):
    accepted, issues, seen = [], [], set()
    transcript=state['transcript'].strip()
    lines={line.strip() for line in transcript.splitlines() if line.strip()}
    for i,item in enumerate(state.get('items',[])):
        if not isinstance(item,dict) or set(item)!=set(FIELDS) or any(not isinstance(item.get(f),str) for f in FIELDS):
            issues.append(f'Item {i+1}: invalid structure'); continue
        item={f:item[f].strip() for f in FIELDS}
        quote=item['evidence']
        if item['kind'] not in ('action','decision','question') or not item['text'] or not quote or quote not in lines:
            issues.append(f'Item {i+1}: missing exact source evidence or invalid item'); continue
        if not grounded(item,lines):
            issues.append(f'Item {i+1}: wording, owner or deadline not grounded in complete evidence'); continue
        key=tuple(item[f] for f in FIELDS)
        if key in seen:
            issues.append(f'Item {i+1}: duplicate item'); continue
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
