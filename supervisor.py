"""Offline virtual-service interlock and read-only operator diagnostics.
No external orders, background process, or automatic reset. Caller clock and
signal provenance are assertions, not authenticated exchange data.
"""
import argparse
from contextlib import closing
from datetime import datetime, timezone, timedelta
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import exchange_calendars as xc
from lab import UNIVERSE
from paper_engine import PaperEngine


def utcnow():
    return datetime.now(timezone.utc)


def stamp(now):
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError('Timezone-aware clock required')
    return now.astimezone(timezone.utc).isoformat()


def calendar_due(now):
    """Latest XNYS session whose close is at least 30 minutes old."""
    stamp(now)
    today=now.astimezone(timezone.utc).date()
    cal=xc.get_calendar('XNYS',start=str(today-timedelta(days=30)),end=str(today+timedelta(days=5)))
    eligible=[d for d in cal.sessions if cal.session_close(d).to_pydatetime()+timedelta(minutes=30)<=now]
    if len(eligible)<2: raise ValueError('No calendar coverage')
    return str(eligible[-1].date()),str(eligible[-2].date())


def open_read(path):
    p=Path(path).resolve()
    if not p.is_file(): raise FileNotFoundError('Ledger unavailable')
    db=sqlite3.connect(p.as_uri()+'?mode=ro',uri=True,timeout=3)
    db.row_factory=sqlite3.Row
    return db


def ledger_check(db):
    if db.execute('PRAGMA quick_check').fetchone()[0]!='ok': raise ValueError('Ledger integrity check failed')
    if db.execute('PRAGMA foreign_key_check').fetchone(): raise ValueError('Ledger references invalid')
    bots=db.execute('SELECT * FROM bots').fetchall()
    if not bots: raise ValueError('No registered portfolios')
    for b in bots:
        if not all(math.isfinite(b[k]) and b[k]>=0 for k in ('cash','equity','peak','initial')) or b['initial']<=0 or b['peak']<b['equity'] or b['halted'] not in (0,1):
            raise ValueError('Invalid balance state')
        if b['cash']>b['equity']+1e-7: raise ValueError('Invalid equity state')
    for p in db.execute('SELECT * FROM positions'):
        if not all(math.isfinite(p[k]) and p[k]>0 for k in ('qty','entry','spent','stop','target')) or not p['stop']<p['entry']<p['target']:
            raise ValueError('Invalid position state')
    latest=db.execute('SELECT MAX(day) FROM sessions').fetchone()[0]
    if latest:
        for b in bots:
            e=db.execute('SELECT value,halted FROM equity WHERE day=? AND bot=?',(latest,b['id'])).fetchone()
            if e is None or e['value']!=b['equity'] or e['halted']!=b['halted']:
                raise ValueError('Latest equity mismatch')
    return latest,len(bots),sum(b['halted'] for b in bots)


class Supervisor:
    def __init__(self, engine):
        self.engine=engine
        with closing(engine.connect()) as db, db:
            db.executescript('''CREATE TABLE IF NOT EXISTS supervisor_state(id INTEGER PRIMARY KEY CHECK(id=1), stopped INTEGER NOT NULL, reason TEXT NOT NULL, updated TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS supervisor_events(seq INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, event TEXT NOT NULL, reason TEXT NOT NULL);''')
            db.execute('INSERT OR IGNORE INTO supervisor_state VALUES(1,0,?,?)',('initialized_virtual_only',stamp(utcnow())))

    def change(self, stopped, reason):
        # Fixed, nonsecret reason codes only; never persist provider exception text.
        if reason not in {'operator_stop','operator_reset','cycle_failed','integrity_failed'}: raise ValueError('Unknown reason')
        now=stamp(utcnow())
        with closing(self.engine.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            if not stopped:
                ledger_check(db)
            current=db.execute('SELECT stopped FROM supervisor_state WHERE id=1').fetchone()
            if current is None: raise ValueError('Supervisor state missing')
            if stopped and current[0] and reason!='operator_stop': return
            db.execute('UPDATE supervisor_state SET stopped=?,reason=?,updated=? WHERE id=1',(int(stopped),reason,now))
            db.execute('INSERT INTO supervisor_events(at,event,reason) VALUES(?,?,?)',(now,'STOP' if stopped else 'RESET',reason))

    def stop(self): self.change(True,'operator_stop')

    def reset(self, confirmation):
        if confirmation!='RESET VIRTUAL ONLY': raise ValueError('Explicit reset confirmation required')
        # Integrity check and reset commit together; next cycle also checks.
        self.change(False,'operator_reset')

    def cycle(self, day, previous, bars, signals, signal_asof, *, now=None, provenance=None):
        """Process only latest finalized session, exact universe and prior-session signals.
        No catch-up/replay of missed days automatically. Clock may be injected for tests.
        A failed virtual cycle latches a global stop. Existing per-bot stops survive reset.
        """
        try:
            due,prior=calendar_due(now if now is not None else utcnow())
            if day!=due or signal_asof!=prior or set(bars)!=set(UNIVERSE): raise ValueError('Session, signal or universe mismatch')
            def guard(db):
                last,_,_=ledger_check(db)
                if last not in (None,prior,day) or (last is not None and last!=day and previous!=prior):
                    raise ValueError('Missed or mismatched session; manual review required')
            return self.engine.session(day,previous,bars,signals,guard=guard,provenance=provenance)
        except Exception:
            # Fail closed even if error text contains credentials. A damaged/unwritable
            # database can prevent recording the latch; do not retry in that case.
            try: self.change(True,'cycle_failed')
            except Exception: raise RuntimeError('Virtual cycle failed; stop persistence unavailable') from None
            raise RuntimeError('Virtual cycle blocked; inspect local inputs and reset explicitly') from None


def receipt_check(folder, due):
    """Check local frozen collection receipt and exported hashes, not source authenticity."""
    folder=Path(folder)
    r=json.loads((folder/'receipt.json').read_text(encoding='utf-8'))
    if r.get('status')!='collected_not_qualified' or r.get('live_eligible') is not False: raise ValueError('Incomplete collection')
    market=r['market_manifest']; macro=r['macro_manifest']
    for filename,meta in [('market_data.csv',market),('macro_features.csv',macro)]:
        if hashlib.sha256((folder/filename).read_bytes()).hexdigest()!=meta['sha256']: raise ValueError('Snapshot hash mismatch')
        if json.loads((folder/(filename+'.metadata.json')).read_text(encoding='utf-8'))!=meta: raise ValueError('Manifest mismatch')
    if not market['audit']['passed'] or market['batch']!=macro['market_batch']: raise ValueError('Failed market audit or batch mismatch')
    if market['source_meta']['end']!=due or r['end']!=due: raise ValueError('Snapshot not current through expected session')
    coverage=r['macro_coverage_after_warmup']
    if not isinstance(coverage,(int,float)) or not math.isfinite(coverage) or not 0<=coverage<=1: raise ValueError('Invalid macro coverage')
    return coverage


def diagnose(ledger, folder=None, now=None):
    now=now if now is not None else utcnow()
    checks=[]; result=dict(mode='VIRTUAL_ONLY',checked_at=stamp(now),checks=checks,broker_connected=False,real_trading_enabled=False)
    def check(name, state, detail): checks.append(dict(name=name,state=state,detail=detail))
    try:
        due,_=calendar_due(now); result['expected_session']=due; check('Exchange calendar','PASS',due)
    except Exception:
        due=None; check('Exchange calendar','BLOCKED','Calendar unavailable')
    try:
        with closing(open_read(ledger)) as db:
            db.execute('BEGIN'); latest,n,halted=ledger_check(db); result.update(last_session=latest,bots=n,halted_bots=halted)
            check('Ledger integrity','PASS',f'{n} virtual portfolios; {halted} individually halted')
            row=db.execute('SELECT stopped,reason,updated FROM supervisor_state WHERE id=1').fetchone()
            if row is None: raise ValueError('Missing supervisor')
            check('Supervisor interlock','BLOCKED' if row['stopped'] else 'PASS',row['reason'])
            check('Virtual session freshness','PASS' if latest==due and due else 'BLOCKED',latest or 'No committed sessions')
    except Exception:
        check('Ledger / supervisor','BLOCKED','Unavailable, invalid or not initialized')
    if folder is None: check('Collection snapshot','BLOCKED','No collection selected')
    else:
        try:
            if not due: raise ValueError('Unknown expected session')
            coverage=receipt_check(folder,due)
            check('Collection snapshot','PASS','Receipt and exported hashes match expected session')
            check('Macro coverage','INFO',f'{coverage:.1%} historical coverage; latest feature freshness not certified')
        except Exception: check('Collection snapshot','BLOCKED','Incomplete, stale, or hash/metadata mismatch')
    result['status']='BLOCKED' if any(c['state']=='BLOCKED' for c in checks) else 'CHECKS_PASS'
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--ledger',required=True); p.add_argument('--collection'); p.add_argument('--html'); p.add_argument('--stop',action='store_true'); p.add_argument('--reset',action='store_true'); a=p.parse_args()
    if a.stop and a.reset: p.error('Choose stop or reset')
    if a.stop or a.reset:
        if not Path(a.ledger).is_file(): p.error('Existing ledger required')
        sup=Supervisor(PaperEngine(a.ledger))
        if a.stop: sup.stop()
        else: sup.reset(input('Type RESET VIRTUAL ONLY after reviewing the failure: '))
    r=diagnose(a.ledger,a.collection); print(json.dumps(r,indent=2))
    if a.html:
        from operator_dashboard import render
        Path(a.html).write_text(render(r),encoding='utf-8')
    return 1 if r['status']=='BLOCKED' else 0

if __name__=='__main__': raise SystemExit(main())
