import hashlib, json, re, uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from .db import connect, now, rows, event

BUG_CODE = """def collection_total(accounts):
    # BUG: cancelled accounts must not contribute to collections
    return sum(a['amount'] for a in accounts)
"""
FIXED_CODE = """def collection_total(accounts):
    return sum(a['amount'] for a in accounts if a['status'] == 'active')
"""
ACCOUNTS = [{'id':'A-101','status':'active','amount':1200},{'id':'A-102','status':'cancelled','amount':800},{'id':'A-103','status':'active','amount':500}]

def classify(text):
    t=text.lower()
    if any(x in t for x in ('after 7', '7 pm', 'not allowing', 'compliance', 'timezone')): return ('configuration', .72, 'This may be a policy-enforced calling restriction; policy must be checked before treating it as a defect.')
    if any(x in t for x in ('incorrect', 'wrong', 'error', 'broken', 'dashboard')): return ('bug', .82, 'The request reports observed behavior that differs from an expected outcome.')
    if any(x in t for x in ('need', 'build', 'improve', 'feature', 'ai ')): return ('new_feature', .76, 'The request asks for a new outcome rather than reporting an existing failure.')
    return ('enhancement', .55, 'The request appears to seek a change to existing behavior.')

def followups(kind, facts):
    if kind=='bug':
        options=[('expected_behavior','What total did you expect, and for which date/portfolio?'),('scope','Which dashboard, user role, and examples are affected?')]
    elif kind=='configuration':
        options=[('timezone','Which timezone, customer segment, and call time are involved?'),('policy_expectation','What approved calling policy should apply?')]
    else:
        options=[('users','Which agent roles and workflow are affected?'),('baseline','How do you measure productivity today, and what baseline should improve?')]
    for key,q in options:
        if key not in facts: return q
    return None

def create_request(text, db=None):
    if not isinstance(text, str) or not text.strip(): raise ValueError('A non-empty request description is required.')
    text=text.strip()
    c=db or connect(); rid='REQ-'+uuid.uuid4().hex[:8].upper(); kind, conf, rationale=classify(text); ts=now()
    c.execute('INSERT INTO requests VALUES(?,?,?,?,?,?)',(rid,text,kind,'needs_context',ts,ts))
    c.execute('INSERT INTO messages(request_id,role,text,created_at) VALUES(?,?,?,?)',(rid,'requester',text,ts))
    c.execute('INSERT INTO classifications(request_id,category,confidence,rationale,created_at) VALUES(?,?,?,?,?)',(rid,kind,conf,rationale,ts))
    event(c,rid,'request_created',{'text':text}); event(c,rid,'classification_proposed',{'category':kind,'confidence':conf}); c.commit()
    return get_request(rid,c)

def list_requests(db=None):
    c=db or connect()
    return rows(c, 'SELECT id,text,kind,status,created_at,updated_at FROM requests ORDER BY updated_at DESC LIMIT 100')

def get_request(rid, db=None):
    c=db or connect(); r=c.execute('SELECT * FROM requests WHERE id=?',(rid,)).fetchone()
    if not r: raise KeyError(rid)
    d=dict(r); d['facts']={x['key']:x['value'] for x in rows(c,'SELECT key,value FROM facts WHERE request_id=?',(rid,))}
    d['classifications']=rows(c,'SELECT category,confidence,rationale,created_at FROM classifications WHERE request_id=? ORDER BY id',(rid,))
    for table in ('messages','evidence','hypotheses','approvals','prds','conflicts') : d[table]=rows(c,f'SELECT * FROM {table} WHERE request_id=? ORDER BY id' if table not in ('approvals',) else 'SELECT * FROM approvals WHERE request_id=?',(rid,))
    d['events']=rows(c,'SELECT * FROM events WHERE request_id=? ORDER BY id DESC',(rid,))
    d['next_question']=followups(d['kind'],d['facts']) if d['status']=='needs_context' else None
    return d

def answer(rid, text, db=None):
    if not isinstance(text, str) or not text.strip(): raise ValueError('A non-empty context response is required.')
    c=db or connect(); d=get_request(rid,c); q=d['next_question']; key={'What total':'expected_behavior','Which dashboard':'scope','Which timezone':'timezone','What approved':'policy_expectation','Which agent':'users','How do you':'baseline'}.get(next((x for x in ['What total','Which dashboard','Which timezone','What approved','Which agent','How do you'] if q and q.startswith(x)),''),'answer')
    text=text.strip(); c.execute('INSERT OR REPLACE INTO facts VALUES(?,?,?)',(rid,key,text)); c.execute('INSERT INTO messages(request_id,role,text,created_at) VALUES(?,?,?,?)',(rid,'requester',text,now())); event(c,rid,'context_captured',{'field':key});
    updated=get_request(rid,c)
    if not followups(updated['kind'],updated['facts']):
        c.execute("UPDATE requests SET status='ready_for_investigation',updated_at=? WHERE id=?",(now(),rid)); event(c,rid,'context_sufficient',{})
    c.commit(); return get_request(rid,c)

def investigate(rid, db=None):
    c=db or connect(); d=get_request(rid,c)
    if d['status'] != 'ready_for_investigation': raise ValueError('Investigation is available only after required context is collected.')
    if d['kind']=='configuration':
        evidence=[('policy:calling-hours','Approved policy permits customer calls only 09:00–19:00 local customer time.','authoritative_policy'),('config:calling-window','Fixture configuration blocks calls at 19:00.','configuration')]
        result='Restriction is intentional under the authoritative policy; no bypass is permitted.'
        c.execute("UPDATE requests SET status='resolved_policy',updated_at=? WHERE id=?",(now(),rid))
    elif d['kind']=='bug':
        evidence=[('sample-db:accounts',f"Active amounts: 1200 + 500 = 1700; displayed aggregation includes cancelled amount 800, yielding 2500.",'observed_data'),('sample-code:collection_total','Aggregation sums every account without filtering status.','observed_code'),('sample-test:reproduction','Expected 1700; current behavior returns 2500.','reproduction')]
        c.execute('INSERT INTO hypotheses(request_id,statement,state,rationale,created_at) VALUES(?,?,?,?,?)',(rid,'Cancelled accounts are included in the collection aggregate.','confirmed','Code and fixture data reproduce the discrepancy.',now()))
        result='Confirmed root cause: cancelled accounts are included. A scoped patch is available for approval.'; c.execute("UPDATE requests SET status='awaiting_approval',updated_at=? WHERE id=?",(now(),rid))
    else:
        evidence=[('knowledge:capabilities','Current agent workspace has case search and notes, but no summarization or next-best-action feature.','knowledge')]
        result='Discovery evidence is ready. Generate a PRD after validating objectives.'; c.execute("UPDATE requests SET status='product_discovery',updated_at=? WHERE id=?",(now(),rid))
    for source,obs,kind in evidence: c.execute('INSERT INTO evidence(request_id,source,observation,kind,created_at) VALUES(?,?,?,?,?)',(rid,source,obs,kind,now()))
    event(c,rid,'investigation_completed',{'outcome':result}); c.commit(); return get_request(rid,c)

def fingerprint(rid): return hashlib.sha256((rid+'|apply_collection_filter|'+FIXED_CODE).encode()).hexdigest()
def approve(rid, db=None):
    c=db or connect(); d=get_request(rid,c)
    if d['status'] != 'awaiting_approval': raise ValueError('Approval is not available in the current workflow state.')
    existing=c.execute("SELECT id FROM approvals WHERE request_id=? AND status='active'",(rid,)).fetchone()
    if existing: raise ValueError('An active approval already exists for this patch.')
    aid='APR-'+uuid.uuid4().hex[:8].upper(); expires=(datetime.now(timezone.utc)+timedelta(minutes=30)).isoformat(); fp=fingerprint(rid)
    c.execute('INSERT INTO approvals VALUES(?,?,?,?,?,?,?)',(aid,rid,'apply_collection_filter',fp,'active',expires,now())); event(c,rid,'approval_granted',{'approval_id':aid,'action':'apply_collection_filter','fingerprint':fp}); c.commit(); return get_request(rid,c)
def apply_patch(rid, approval_id, inject_failure=False, db=None):
    c=db or connect(); d=get_request(rid,c)
    if d['status'] != 'awaiting_approval': raise ValueError('Patch execution is not available in the current workflow state.')
    a=c.execute('SELECT * FROM approvals WHERE id=? AND request_id=?',(approval_id,rid)).fetchone()
    if not a or a['status']!='active' or a['fingerprint']!=fingerprint(rid) or a['expires_at']<now(): raise PermissionError('A current approval bound to this exact patch is required.')
    actual=sum(a['amount'] for a in ACCOUNTS if a['status']=='active'); passed=(actual==1700 and not inject_failure)
    c.execute('INSERT INTO evidence(request_id,source,observation,kind,created_at) VALUES(?,?,?,?,?)',(rid,'sandbox:test',f"collection_total fixture: expected 1700, got {actual}; {'PASS' if passed else 'FAIL'}",'test_report',now()))
    status='resolved_pending_validation' if passed else 'escalated'; c.execute('UPDATE requests SET status=?,updated_at=? WHERE id=?',(status,now(),rid)); c.execute("UPDATE approvals SET status='consumed' WHERE id=?",(approval_id,)); event(c,rid,'patch_tested',{'passed':passed,'production_changed':False}); c.commit(); return get_request(rid,c)

def generate_prd(rid, db=None):
    c=db or connect(); d=get_request(rid,c)
    if d['status'] != 'product_discovery': raise ValueError('A PRD can be generated only from product discovery.')
    v=len(d['prds'])+1; facts=d['facts']; content={'problem':d['text'],'users':facts.get('users','Agents (validation pending)'),'baseline':facts.get('baseline','Not yet supplied'),'alternatives':['Conversation summarization','Case prioritization','Next-best-action assistance'],'acceptance_criteria':['Pilot agents reduce average case handling time by 10% without lowering QA score.','Users can reject suggestions and feedback is audited.'],'open_questions':['Confirm target workflow and baseline metric.']}
    c.execute('INSERT INTO prds(request_id,version,content,status,created_at) VALUES(?,?,?,?,?)',(rid,v,json.dumps(content),'awaiting_stakeholder_review',now())); c.execute("UPDATE requests SET status='awaiting_stakeholder_review',updated_at=? WHERE id=?",(now(),rid)); event(c,rid,'prd_version_created',{'version':v}); c.commit(); return get_request(rid,c)
def add_conflict(rid,a,b,db=None):
    c=db or connect(); c.execute('INSERT INTO conflicts(request_id,statement_a,statement_b,status,decision,created_at) VALUES(?,?,?,?,?,?)',(rid,a,b,'needs_decision',None,now())); c.execute("UPDATE requests SET status='blocked_on_decision' WHERE id=?",(rid,)); event(c,rid,'conflict_detected',{'statements':[a,b]}); c.commit(); return get_request(rid,c)
def resolve_conflict(rid, decision, db=None):
    if not isinstance(decision, str) or not decision.strip(): raise ValueError('An explicit stakeholder decision is required.')
    c=db or connect(); conflict=c.execute("SELECT id FROM conflicts WHERE request_id=? AND status='needs_decision' ORDER BY id DESC LIMIT 1",(rid,)).fetchone()
    if not conflict: raise ValueError('There is no unresolved conflict for this request.')
    c.execute("UPDATE conflicts SET status='resolved',decision=? WHERE id=?",(decision.strip(),conflict['id']))
    c.execute("UPDATE requests SET status='product_discovery',updated_at=? WHERE id=?",(now(),rid))
    event(c,rid,'conflict_resolved',{'decision':decision.strip(),'conflict_id':conflict['id']}); c.commit(); return get_request(rid,c)
def validate(rid, accepted, db=None):
    c=db or connect(); d=get_request(rid,c)
    if d['status'] != 'resolved_pending_validation': raise ValueError('Requester validation is not available in the current workflow state.')
    status='closed' if accepted else 'reopened'; c.execute('UPDATE requests SET status=?,updated_at=? WHERE id=?',(status,now(),rid)); event(c,rid,'outcome_validated',{'accepted':accepted}); c.commit(); return get_request(rid,c)

DEMO_SCENARIOS = {
    'dashboard_bug': 'The collection dashboard is showing incorrect numbers.',
    'productivity': 'We need AI to improve agent productivity.',
    'calling_policy': 'The system is not allowing agents to call customers after 7 PM. Please fix this.',
    'conflict': 'We need AI to improve agent productivity for collections agents.',
    'failed_patch': 'The collection dashboard is showing incorrect numbers.'
}
def demo(name, db=None):
    """Create a deterministic offline demonstration request; no external system is used."""
    if name not in DEMO_SCENARIOS: raise KeyError(name)
    c=db or connect(); r=create_request(DEMO_SCENARIOS[name],c)
    answers = {'bug':['Expected 1700 for the December portfolio.','Collections dashboard; supervisors and analysts.'], 'configuration':['Asia/Kolkata customer timezone.','The approved calling policy should apply.'], 'new_feature':['Collections agents handling delinquency cases.','Average handling time and QA score; baseline is 14 minutes.']}
    for value in answers.get(r['kind'],[]):
        if r['next_question']: r=answer(r['id'],value,c)
    r=investigate(r['id'],c)
    if name=='conflict': r=add_conflict(r['id'],'Show the complete customer timeline to all agents.','Never show customer payment history in the agent workspace.',c)
    if name=='failed_patch':
        r=approve(r['id'],c); r=apply_patch(r['id'],r['approvals'][0]['id'],True,c)
    return r
