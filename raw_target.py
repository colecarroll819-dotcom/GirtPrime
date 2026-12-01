"""Pre-open frozen portfolio targets -> raw-open hypothetical execution.
No broker, no order submission, no ledger mutation. Hypothetical results must
never be imported as broker reports. Corporate actions remain reviewed inputs.
"""
from datetime import datetime, timedelta
from decimal import Decimal, localcontext, ROUND_UP
from hashlib import sha256
from pathlib import Path
from contextlib import closing
import json
from forward_commit import preparation_window, schedule
from raw_accounting import RawLedger, opening_state, advance, dec, qty, digest
from raw_marks import extract_ohlc
from portfolio_targets import sleeve_evidence
from order_planner import plan
from supervisor import utcnow, stamp, calendar_due, open_read

D=Decimal
FILES=('raw_target.py','raw_accounting.py','raw_marks.py','portfolio_targets.py','order_planner.py')


def version():
    root=Path(__file__).resolve().parent
    return {f:sha256((root/f).read_bytes()).hexdigest() for f in FILES}


def freeze(virtual_ledger,raw_ledger,allocation,*,now=None,cost_bps='30'):
    """Returns a target commitment for local immutable storage before open.
    The raw ledger must contain a reviewed baseline at the prior session close.
    """
    clock=lambda:now if now is not None else utcnow()
    at=clock(); day,prior,opening=preparation_window(at)
    raw=RawLedger(raw_ledger).snapshot()
    if raw['state']['day']!=prior: raise ValueError('Raw ledger not current')
    evidence=sleeve_evidence(virtual_ledger,allocation,now=at)
    if evidence['day']!=prior: raise ValueError('Virtual ledger not current')
    if set(s for w in evidence['sleeve_targets'].values() for s in w)-set(raw['state']['universe']): raise ValueError('Target universe mismatch')
    cost=dec(cost_bps)
    if cost>D('100'): raise ValueError('Unsupported cost assumption')
    finished=clock()
    if not at<=finished<opening: raise ValueError('Commitment deadline elapsed')
    p=dict(mode='HYPOTHETICAL_RAW_TARGET',day=day,prior=prior,committed_at=stamp(finished),opening=stamp(opening),
           raw_chain=raw['evidence_sha256'],targets=evidence,cost_bps=str(cost),runtime=version(),live_eligible=False)
    return dict(payload=p,sha256=digest(p))


def preview(commitment,raw_ledger,warehouse,batch_id,actions,payments,*,coverage,now=None):
    """Reproduce staged hypothetical fills at raw opening price + modeled cost.
    No same-day sale proceeds or close-only data used to size entries. If sales
    are required, no buys that session. Actual high/low/close never select fills.
    A post-close preview is NOT a forward broker fill or realized return.
    """
    if coverage!='reviewed': raise ValueError('Reviewed action coverage required')
    p=commitment['payload']
    if commitment['sha256']!=digest(p) or p['runtime']!=version() or p['mode']!='HYPOTHETICAL_RAW_TARGET' or p['live_eligible'] is not False: raise ValueError('Commitment changed')
    prior,ready,opening=schedule(p['day']); when=datetime.fromisoformat(p['committed_at']); stamp(when)
    if p['prior']!=prior or p['targets']['day']!=prior or p['opening']!=stamp(opening) or not ready<=when<opening: raise ValueError('Late or inconsistent commitment')
    clock=now if now is not None else utcnow()
    if calendar_due(clock)[0]!=p['day']: raise ValueError('Finalized target session required')
    raw=RawLedger(raw_ledger).snapshot(); st=raw['state']
    if raw['evidence_sha256']!=p['raw_chain'] or st['day']!=prior: raise ValueError('Raw ledger changed after freeze')
    marks=extract_ohlc(warehouse,batch_id,p['day'],st['universe']); opens=marks.pop('opens')
    batch=dict(**marks,action_coverage=coverage,actions=actions,payments=payments,fills=[])
    with localcontext() as ctx:
        ctx.prec=40
        morning=opening_state(st,batch)
        cost=dec(p['cost_bps']); factor=cost/10000
        if cost>100: raise ValueError('Unsupported cost assumption')
        # RawLedger currently has no portfolio peak latch. Reject preview if
        # total open equity (including receivables) breaches reviewed 10% peak.
        # Use historical ledger state equity only, never today's close.
        with closing(open_read(raw_ledger)) as db:
            db.execute('BEGIN'); state,chain=RawLedger.replay(db)
            if chain!=p['raw_chain']: raise ValueError('Raw ledger changed')
            historical=[json.loads(r[0])['equity'] for r in db.execute('SELECT state FROM raw_sessions ORDER BY day')]
            genesis=json.loads(db.execute('SELECT state FROM genesis').fetchone()[0])['equity']
        peak=max(map(dec,[genesis,*historical])); opening_equity=dec(morning['cash'])+sum(dec(v['amount']) for v in morning['receivables'].values())+sum(qty(q)*dec(opens[s],positive=True) for s,q in morning['positions'].items())
        # Also preserve any previous recorded close breach, even if recovered.
        running=dec(genesis); breached=False
        for e in map(dec,historical):
            running=max(running,e); breached=breached or e<=running*D('.90')
        halted=breached or opening_equity<=peak*D('.90')
        intents=plan(commitment['sha256'],morning['cash'],morning['settled'],morning['positions'],opens,p['targets']['sleeve_targets'],halted=halted,cost_bps=cost)
        for order in intents['orders']:
            price=dec(opens[order['symbol']],positive=True); q=qty(order['qty'],positive=True)
            # Model cost as explicit cash fee, rounding conservatively to a
            # bounded precision. No price improvement or fill guarantee.
            fee=(q*price*factor).quantize(D('.000000000001'),rounding=ROUND_UP)
            batch['fills'].append(dict(id='hypothetical-'+order['intent_id'],symbol=order['symbol'],side=order['side'],qty=order['qty'],price=str(price),fee=str(fee)))
        ending=advance(st,batch) # shared corporate-action/settlement accounting
        return dict(mode='HYPOTHETICAL_RAW_TARGET_PREVIEW',live_eligible=False,order_authorized=False,commitment_sha256=commitment['sha256'],source_sha256=batch_id,phase=intents['phase'],
                    halted_at_open=halted,close_breach=dec(ending['equity'])<=max(peak,opening_equity)*D('.90'),
                    hypothetical_fills=batch['fills'],hypothetical_ending_state=ending,raw_chain=p['raw_chain'])


def write_once(path,payload):
    """Refuse overwrite; an incomplete file after a crash is invalid, never repaired in place."""
    with Path(path).open('x',encoding='utf-8') as f:
        json.dump(payload,f,sort_keys=True,allow_nan=False,indent=2)


def main():
    import argparse
    parser=argparse.ArgumentParser(description=__doc__); sub=parser.add_subparsers(dest='cmd',required=True)
    prep=sub.add_parser('freeze'); prep.add_argument('--virtual',required=True); prep.add_argument('--raw',required=True); prep.add_argument('--allocation',required=True); prep.add_argument('--out',required=True)
    prev=sub.add_parser('preview'); prev.add_argument('--commitment',required=True); prev.add_argument('--raw',required=True); prev.add_argument('--warehouse',required=True); prev.add_argument('--batch',required=True); prev.add_argument('--reviewed-actions',required=True); prev.add_argument('--out',required=True)
    a=parser.parse_args()
    try:
        if a.cmd=='freeze': result=freeze(a.virtual,a.raw,json.loads(Path(a.allocation).read_bytes()))
        else:
            reviewed=json.loads(Path(a.reviewed_actions).read_bytes()); commitment=json.loads(Path(a.commitment).read_bytes())
            if reviewed['day']!=commitment['payload']['day']: raise ValueError('Wrong action session')
            result=preview(commitment,a.raw,a.warehouse,a.batch,reviewed['actions'],reviewed['payments'],coverage=reviewed['coverage'])
        write_once(a.out,result)
    except (ValueError,RuntimeError,KeyError,TypeError,OSError): parser.exit(1,'Raw target diagnostic blocked; inspect local inputs. No orders sent.\n')
    print(json.dumps(dict(status='written',live_eligible=False)))

if __name__=='__main__': main()
