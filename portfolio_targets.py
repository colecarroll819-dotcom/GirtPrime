"""Bridge committed virtual sleeves to capped, account-level offline order intents.
Explicit research allocation weights only; not a qualified allocator or broker adapter.
"""
from collections import defaultdict
from contextlib import closing
from decimal import Decimal, ROUND_DOWN
import json
from order_planner import number, plan
from paper_engine import digest
from session_contract import artifact_from, verify_session
from lab import UNIVERSE
from supervisor import open_read, ledger_check, calendar_due, utcnow

D=Decimal
ZERO=D(0)
WEIGHT_UNIT=D('0.000000000001')


def targets(bots, positions, marks, allocation, families):
    """Allocation weights apply to total account equity, not each bot's cash.
    Retain internal sleeve cash, discard halted allocations, cap common symbols.
    Never redistribute unused exposure or round up.
    """
    if set(bots)!=set(families) or set(allocation)-set(bots): raise ValueError('Unknown sleeve')
    weights={i:number(v) for i,v in allocation.items()}; family=defaultdict(lambda:ZERO)
    for i,w in weights.items():
        if w>D('.25'): raise ValueError('Sleeve allocation exceeds cap')
        family[families[i]]+=w
    if sum(weights.values(),ZERO)>D('.80') or any(w>D('.40') for w in family.values()):
        raise ValueError('Portfolio or family allocation exceeds cap')
    out={}; total=defaultdict(lambda:ZERO)
    for i,b in bots.items():
        equity=number(b['equity']); cash=number(b['cash']); held=positions.get(i,{})
        values={s:number(q)*number(marks[s]) for s,q in held.items()}
        if any(number(marks[s])<=0 for s in held): raise ValueError('Invalid mark')
        if abs(cash+sum(values.values(),ZERO)-equity)>max(D('0.000001'),equity*D('0.000000001')):
            raise ValueError('Sleeve marks do not reconcile to equity')
        if b['halted'] or not weights.get(i,ZERO) or not equity: continue
        out[i]={s:weights[i]*v/equity for s,v in values.items()}
        for s,w in out[i].items(): total[s]+=w
    for sleeve in out.values():
        for s,w in sleeve.items():
            factor=min(D(1),D('.30')/total[s]) if total[s] else ZERO
            sleeve[s]=(w*factor).quantize(WEIGHT_UNIT,rounding=ROUND_DOWN)
    return out


def sleeve_evidence(path,allocation,*,now=None):
    """Read frozen target weights from the latest committed pre-open cohort.
    Explicit research allocations only; no broker data or state mutation.
    """
    due,_=calendar_due(now if now is not None else utcnow())
    with closing(open_read(path)) as db:
        db.execute('BEGIN'); day,_,_=ledger_check(db)
        artifact=artifact_from(db)
        if artifact['mode']!='PREOPEN_VIRTUAL_ONLY' or day!=due: raise ValueError('Current pre-open cohort required')
        if db.execute('SELECT stopped FROM supervisor_state WHERE id=1').fetchone()[0]: raise ValueError('Supervisor stopped')
        row=db.execute('SELECT * FROM session_inputs WHERE day=?',(day,)).fetchone()
        p=json.loads(row['provenance']); inputs=json.loads(row['inputs'])
        previous=db.execute('SELECT MAX(day) FROM sessions WHERE day<?',(day,)).fetchone()[0]
        verify_session(db,day,previous,inputs['bars'],inputs['signals'],p)
        if digest([previous,inputs['bars'],inputs['signals'],p])!=db.execute('SELECT fingerprint FROM sessions WHERE day=?',(day,)).fetchone()[0]:
            raise ValueError('Session fingerprint mismatch')
        bots={b['id']:dict(b) for b in db.execute('SELECT * FROM bots')}; positions=defaultdict(dict)
        for r in db.execute('SELECT * FROM positions'): positions[r['bot']][r['symbol']]=r['qty']
        marks={s:bar[3] for s,bar in inputs['bars'].items()}
        sleeves=targets(bots,positions,marks,allocation,{i:c['family'] for i,c in artifact['strategies'].items()})
        # Bind planning inputs to the committed session and exact allocation decision.
        evidence=dict(day=day,session_hash=digest(p),allocation={i:str(number(w)) for i,w in allocation.items()},
                      sleeve_targets={i:{s:str(w) for s,w in v.items()} for i,v in sleeves.items()})
        return evidence


def plan_from_ledger(path,allocation,snapshot_id,cash,settled_cash,holdings,prices,*,pending=False,now=None):
    if set(holdings)-set(UNIVERSE): raise ValueError('Unrecognized account holdings')
    if not isinstance(snapshot_id,str) or not snapshot_id.strip(): raise ValueError('Invalid snapshot identity')
    evidence=sleeve_evidence(path,allocation,now=now)
    result=plan(digest([snapshot_id,evidence]),cash,settled_cash,holdings,prices,evidence['sleeve_targets'],pending=pending)
    return dict(mode='OFFLINE_RESEARCH_ONLY',live_eligible=False,caller_snapshot_id=snapshot_id,evidence=evidence,plan=result)
