"""Offline reconciliation journal for modeled order reports. No broker adapter.
Cumulative fill quantity and notional snapshots, with explicit sequence numbers
provided by the simulator. No cash/holdings mutation or submission authority.
"""
from contextlib import closing
from decimal import Decimal, InvalidOperation
import sqlite3
from pathlib import Path
import json
import hashlib

TERMINAL={'filled','canceled','rejected'}
STATES=TERMINAL|{'accepted','partial'}


def num(x):
    try: v=Decimal(str(x))
    except InvalidOperation: raise ValueError('Invalid decimal') from None
    if not v.is_finite() or v<0: raise ValueError('Invalid nonnegative decimal')
    return v


def canon(x): return json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False)


class FillJournal:
    def __init__(self,path):
        self.path=Path(path)
        with closing(self.connect()) as db, db:
            db.executescript('''CREATE TABLE IF NOT EXISTS journal_state(id INTEGER PRIMARY KEY CHECK(id=1), blocked INTEGER NOT NULL, reason TEXT NOT NULL);
            INSERT OR IGNORE INTO journal_state VALUES(1,0,'ready');
            CREATE TABLE IF NOT EXISTS plans(id TEXT PRIMARY KEY, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS intents(id TEXT PRIMARY KEY, plan TEXT NOT NULL REFERENCES plans(id), symbol TEXT NOT NULL, side TEXT NOT NULL, qty TEXT NOT NULL, state TEXT NOT NULL, filled TEXT NOT NULL, notional TEXT NOT NULL, seq INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS reports(intent TEXT NOT NULL REFERENCES intents(id), seq INTEGER NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(intent,seq));''')

    def connect(self):
        db=sqlite3.connect(self.path,timeout=10); db.row_factory=sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON'); db.execute('PRAGMA journal_mode=WAL'); return db

    @staticmethod
    def ready(db):
        row=db.execute('SELECT blocked FROM journal_state WHERE id=1').fetchone()
        if row is None or row[0]: raise ValueError('Journal blocked; manual reconciliation required')

    @staticmethod
    def block(db): db.execute("UPDATE journal_state SET blocked=1,reason='inconsistent_report' WHERE id=1")

    def register(self,plan):
        """Register a planner output exactly once; never authorize a second active plan."""
        if plan.get('mode')!='OFFLINE_ONLY' or not plan.get('plan_id') or not plan.get('orders'):
            raise ValueError('Nonempty offline plan required')
        payload=canon(plan); pid=plan['plan_id']
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE'); self.ready(db)
            row=db.execute('SELECT payload FROM plans WHERE id=?',(pid,)).fetchone()
            if row:
                if row[0]!=payload: raise ValueError('Conflicting plan identity')
                return False
            if db.execute("SELECT 1 FROM intents WHERE state NOT IN ('filled','canceled','rejected') LIMIT 1").fetchone(): raise ValueError('Outstanding intents; reconcile first')
            db.execute('INSERT INTO plans VALUES(?,?)',(pid,payload)); symbols=set()
            for o in plan['orders']:
                if o['side']!=plan['phase'] or o['side'] not in ('BUY','SELL') or not o['symbol'] or o['symbol'] in symbols or num(o['qty'])<=0: raise ValueError('Invalid or duplicate intent')
                expect=hashlib.sha256(f"{pid}:{o['side']}:{o['symbol']}".encode()).hexdigest()
                if o['intent_id']!=expect: raise ValueError('Intent identity mismatch')
                symbols.add(o['symbol'])
                db.execute('INSERT INTO intents VALUES(?,?,?,?,?,?,?,?,?)',(o['intent_id'],pid,o['symbol'],o['side'],str(num(o['qty'])),'pending','0','0',-1))
            return True

    def report(self,intent,seq,state,filled,notional):
        """Append a cumulative snapshot. Exact duplicate no-op; conflicts latch.
        Unknown reports, missing sequence numbers, overfills and invalid terminal
        changes require review. No synthetic broker sequence is assumed real.
        """
        failure=False; changed=False
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE'); self.ready(db)
            try:
                if type(seq) is not int or seq<0 or state not in STATES: raise ValueError('Invalid report sequence or state')
                q,n=num(filled),num(notional); payload=canon([state,str(q.normalize()),str(n.normalize())])
                row=db.execute('SELECT * FROM intents WHERE id=?',(intent,)).fetchone()
                if row is None: raise ValueError('Unknown intent')
                old=db.execute('SELECT payload FROM reports WHERE intent=? AND seq=?',(intent,seq)).fetchone()
                if old:
                    if old[0]!=payload: raise ValueError('Conflicting replay')
                    return False
                prev_q,prev_n,requested=map(num,(row['filled'],row['notional'],row['qty']))
                if seq!=row['seq']+1 or row['state'] in TERMINAL or q<prev_q or q>requested or n<prev_n: raise ValueError('Invalid cumulative transition')
                if (q==prev_q and n!=prev_n) or (q>prev_q and n<=prev_n): raise ValueError('Inconsistent fill value')
                if (state=='accepted' and q!=0) or (state=='partial' and not 0<q<requested) or (state=='filled' and q!=requested) or (state=='rejected' and q!=0) or (state=='canceled' and q==requested): raise ValueError('State/quantity mismatch')
                db.execute('INSERT INTO reports VALUES(?,?,?)',(intent,seq,payload))
                db.execute('UPDATE intents SET state=?,filled=?,notional=?,seq=? WHERE id=?',(state,str(q),str(n),seq,intent)); changed=True
            except (ValueError,TypeError,KeyError,InvalidOperation):
                self.block(db); failure=True
        if failure: raise ValueError('Report inconsistent; reconciliation journal blocked')
        return changed

    def status(self):
        with closing(self.connect()) as db, db:
            db.execute('BEGIN'); state=db.execute('SELECT blocked,reason FROM journal_state WHERE id=1').fetchone()
            rows=[dict(r) for r in db.execute('SELECT * FROM intents ORDER BY id')]
            return dict(blocked=bool(state['blocked']),reason=state['reason'],outstanding=sum(r['state'] not in TERMINAL for r in rows),intents=rows,mode='OFFLINE_ONLY')
