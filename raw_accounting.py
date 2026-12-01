"""Reviewed raw-price accounting pilot; separate from adjusted-bar simulation.
No broker I/O. US ETF cash trades, T+1 era only. Explicit action coverage is
caller-attested, not proof of vendor completeness. Unsupported actions halt.
"""
from contextlib import closing
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path
import hashlib
import json
import re
import sqlite3
import exchange_calendars as xc

D = Decimal
ZERO = D(0)
SHARE = D('0.000001')
CASH = D('0.000000000001')
FIRST = date(2024, 5, 28)


def dec(value, *, positive=False):
    try:
        if isinstance(value, (bool, float)): raise ValueError('Use exact decimal strings')
        x = D(str(value))
        if not x.is_finite() or x < 0 or (positive and not x): raise ValueError('Invalid amount')
        if x > D('1000000000000') or x.as_tuple().exponent < -12: raise ValueError('Amount out of range')
        return x
    except (InvalidOperation, TypeError): raise ValueError('Invalid decimal') from None


def qty(value, *, positive=False):
    x = dec(value, positive=positive)
    if x != x.quantize(SHARE): raise ValueError('Unsupported fractional shares; manual review')
    return x


def cashstr(x):
    if x < 0 or x != x.quantize(CASH): raise ValueError('Unsupported cash precision')
    return format(x, 'f')


def sym(s):
    if not isinstance(s,str) or not re.fullmatch(r'[A-Z][A-Z0-9.]{0,9}',s): raise ValueError('Invalid symbol')
    return s


def day(s):
    d=date.fromisoformat(s)
    if d.isoformat()!=s or d<FIRST: raise ValueError('T+1 era ISO date required')
    return d


def calendar(d):
    return xc.get_calendar('XNYS',start=str(d-timedelta(days=14)),end=str(d+timedelta(days=45)))


def next_session(s):
    d=day(s); cal=calendar(d)
    if not cal.is_session(s): raise ValueError('Not an exchange session')
    return str(cal.next_session(s).date())


def canonical(o): return json.dumps(o,sort_keys=True,separators=(',',':'),allow_nan=False)
def digest(o): return hashlib.sha256(canonical(o).encode()).hexdigest()


def initial(cash, universe):
    u=sorted(sym(s) for s in universe)
    if not u or len(set(u))!=len(u): raise ValueError('Invalid universe')
    c=cashstr(dec(cash,positive=True))
    return dict(day=None,universe=u,settled=c,positions={},unsettled={},receivables={},seen=[],equity=c,cash=c)


def advance(state, batch):
    """One completed raw-price session. All actions precede fills; payments post-close.
    Cash dividend entitlement is prior-close holdings, only for ordinary cash dividends.
    Unsupported distribution, special ex-date/record rules, or cash-in-lieu must be reviewed.
    Fills are explicit fixtures/reviewed reports, not generated from bar signals.
    """
    with localcontext() as ctx:
        ctx.prec=40
        return _advance(state,batch)


def _opening(state,batch):
    s=json.loads(canonical(state)); d=batch['day']; due=next_session(d)
    if s['day'] is not None and next_session(s['day'])!=d: raise ValueError('Missing or out-of-order session')
    if batch.get('price_basis')!='raw' or batch.get('action_coverage')!='reviewed': raise ValueError('Raw marks and reviewed action coverage required')
    if not re.fullmatch(r'[0-9a-f]{64}',batch.get('source_sha256','')): raise ValueError('Source hash required')
    if set(batch['marks'])!=set(s['universe']): raise ValueError('Incomplete raw marks')
    marks={k:dec(v,positive=True) for k,v in batch['marks'].items()}
    settled=dec(s['settled']); pos={k:qty(v,positive=True) for k,v in s['positions'].items()}
    unsettled=s['unsettled']; recv=s['receivables']; seen=set(s['seen'])
    for key in sorted(list(unsettled)):
        if key<d: raise ValueError('Missed settlement')
        if key==d: settled+=dec(unsettled.pop(key))
    def event(e):
        ident=e['id']
        if not isinstance(ident,str) or not ident or ident in seen: raise ValueError('Duplicate event identity')
        seen.add(ident)
        if sym(e['symbol']) not in marks: raise ValueError('Unexpected symbol')
        return e['symbol']
    # Reject ambiguous simultaneous splits/dividends for same asset.
    affected=set()
    for a in batch['actions']:
        k=event(a)
        if k in affected: raise ValueError('Multiple same-day actions require review')
        affected.add(k)
        if a.get('effective_session')!=d: raise ValueError('Action date mismatch')
        if a['kind']=='split':
            n=dec(a['new'],positive=True); old=dec(a['old'],positive=True)
            if n!=n.to_integral_value() or old!=old.to_integral_value(): raise ValueError('Integer split ratio required')
            before=pos.get(k,ZERO); after=before*n/old
            if after!=after.quantize(SHARE) or after*old!=before*n: raise ValueError('Split requires fractional/cash-in-lieu review')
            if before: pos[k]=qty(str(after.normalize()),positive=True)
        elif a['kind']=='cash_dividend':
            pay=a['credit_session']; day(pay)
            if pay<d or not calendar(day(pay)).is_session(pay): raise ValueError('Invalid reviewed credit session')
            value=pos.get(k,ZERO)*dec(a['per_share'],positive=True)
            if value: recv[a['id']]=dict(symbol=k,credit_session=pay,amount=cashstr(value))
        else: raise ValueError('Unsupported corporate action')
    return s,d,due,marks,settled,pos,unsettled,recv,seen,event


def opening_state(state,batch):
    """After T+1 settlements and reviewed actions; before fills/dividend credits."""
    with localcontext() as ctx:
        ctx.prec=40
        s,d,due,marks,settled,pos,unsettled,recv,seen,event=_opening(state,batch)
        return dict(settled=cashstr(settled),cash=cashstr(settled+sum(map(dec,unsettled.values()),ZERO)),
                    positions={k:format(v,'f') for k,v in pos.items()},receivables=recv)


def _advance(state,batch):
    s,d,due,marks,settled,pos,unsettled,recv,seen,event=_opening(state,batch)
    for f in batch['fills']:
        k=event(f); q=qty(f['qty'],positive=True); price=dec(f['price'],positive=True); fee=dec(f.get('fee','0'))
        if f['side']=='BUY':
            spent=q*price+fee
            if spent>settled: raise ValueError('Insufficient settled cash')
            settled-=spent; pos[k]=qty(str((pos.get(k,ZERO)+q).normalize()),positive=True)
        elif f['side']=='SELL':
            if q>pos.get(k,ZERO) or q*price<fee: raise ValueError('Invalid sale')
            pos[k]-=q
            if not pos[k]: del pos[k]
            unsettled[due]=cashstr(dec(unsettled.get(due,'0'))+q*price-fee)
        else: raise ValueError('Invalid side')
    # Credit dividend only on explicit confirmation, never on ex-date by assumption.
    paid=set()
    for p in batch['payments']:
        k=event(p); ref=p['action_id']; r=recv.get(ref)
        if not r or ref in paid or r['symbol']!=k or r['credit_session']!=d or dec(p['amount'])!=dec(r['amount']):
            raise ValueError('Unexpected dividend payment')
        paid.add(ref); settled+=dec(r['amount']); del recv[ref]
    if any(r['credit_session']<=d for r in recv.values()): raise ValueError('Missing confirmed dividend payment')
    total=settled+sum(map(dec,unsettled.values()),ZERO)
    equity=total+sum((q*marks[k] for k,q in pos.items()),ZERO)+sum((dec(r['amount']) for r in recv.values()),ZERO)
    s.update(day=d,settled=cashstr(settled),positions={k:format(q,'f') for k,q in pos.items()},cash=cashstr(total),equity=cashstr(equity),seen=sorted(seen))
    return s


class RawLedger:
    """Atomic, append-only session evidence. Replay verifies the entire chain."""
    def __init__(self,path,cash=None,universe=None):
        self.path=Path(path)
        if not self.path.exists() and cash is None: raise ValueError('Ledger not initialized')
        if cash is None:
            with closing(sqlite3.connect(self.path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
                if not db.execute('SELECT state FROM genesis WHERE id=1').fetchone(): raise ValueError('Missing genesis')
            return
        with closing(self.connect()) as db, db:
            db.executescript('CREATE TABLE IF NOT EXISTS genesis(id INTEGER PRIMARY KEY CHECK(id=1), state TEXT NOT NULL); CREATE TABLE IF NOT EXISTS raw_sessions(day TEXT PRIMARY KEY, batch TEXT NOT NULL, hash TEXT NOT NULL, state TEXT NOT NULL);')
            db.execute('BEGIN IMMEDIATE')
            r=db.execute('SELECT state FROM genesis').fetchone()
            if cash is not None:
                st=canonical(initial(cash,universe))
                if r and r[0]!=st: raise ValueError('Genesis mismatch')
                if not r: db.execute('INSERT INTO genesis VALUES(1,?)',(st,))
            elif not r: raise ValueError('Missing genesis')
    def connect(self): return sqlite3.connect(self.path,timeout=15)
    @staticmethod
    def replay(db):
        st=json.loads(db.execute('SELECT state FROM genesis').fetchone()[0]); chain=digest(st)
        for d,b,h,nextst in db.execute('SELECT day,batch,hash,state FROM raw_sessions ORDER BY day'):
            batch=json.loads(b)
            if batch['day']!=d or digest([chain,batch])!=h: raise ValueError('Raw evidence mismatch')
            st=advance(st,batch)
            if canonical(st)!=nextst: raise ValueError('Raw state mismatch')
            chain=h
        return st,chain
    def apply(self,batch):
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE'); st,chain=self.replay(db)
            old=db.execute('SELECT batch FROM raw_sessions WHERE day=?',(batch['day'],)).fetchone()
            if old:
                if old[0]!=canonical(batch): raise ValueError('Conflicting raw session replay')
                return False
            st=advance(st,batch)
            db.execute('INSERT INTO raw_sessions VALUES(?,?,?,?)',(batch['day'],canonical(batch),digest([chain,batch]),canonical(st)))
            return True
    def snapshot(self):
        with closing(sqlite3.connect(self.path.resolve().as_uri()+'?mode=ro',uri=True)) as db, db:
            db.execute('BEGIN'); st,chain=self.replay(db)
            return dict(mode='REVIEWED_RAW_PILOT',state=st,evidence_sha256=chain)
