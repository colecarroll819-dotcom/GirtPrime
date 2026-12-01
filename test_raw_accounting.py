from contextlib import closing
import sqlite3
import tempfile
import unittest
from pathlib import Path
from decimal import Decimal as D
from raw_accounting import RawLedger, initial, advance, next_session


def batch(d,mark='100',actions=(),fills=(),payments=()):
    return dict(day=d,price_basis='raw',action_coverage='reviewed',source_sha256='a'*64,marks={'SPY':mark},actions=list(actions),fills=list(fills),payments=list(payments))
def fill(i,side,qty,price='100'):
    return dict(id=i,symbol='SPY',side=side,qty=qty,price=price)
def split(d,new,old):
    return dict(id='split',symbol='SPY',kind='split',effective_session=d,new=new,old=old)
def dividend(d,pay):
    return dict(id='div',symbol='SPY',kind='cash_dividend',effective_session=d,credit_session=pay,per_share='2')

class Tests(unittest.TestCase):
    def setUp(self):
        self.st=initial('1000',['SPY']); self.d='2026-11-25'; self.n='2026-11-27'
        self.b=batch(self.d,fills=[fill('b','BUY','3')]); self.held=advance(self.st,self.b)
    def test_split_equity(self):
        s=advance(self.held,batch(self.n,'50',actions=[split(self.n,'2','1')]))
        self.assertEqual(D(s['equity']),1000); self.assertEqual(D(s['positions']['SPY']),6)
        self.assertEqual(D(self.held['positions']['SPY']),3)
    def test_reverse_split_dust(self):
        with self.assertRaises(ValueError): advance(self.held,batch(self.n,'300',actions=[split(self.n,'1','7')]))
    def test_dividend_entitlement_and_credit(self):
        s=advance(self.held,batch(self.n,'98',actions=[dividend(self.n,'2026-11-30')],fills=[fill('s','SELL','3','98')]))
        self.assertEqual(D(s['receivables']['div']['amount']),6); self.assertEqual(D(s['equity']),1000); self.assertEqual(D(s['settled']),700)
        s=advance(s,batch('2026-11-30','98',payments=[dict(id='pay',symbol='SPY',action_id='div',amount='6')]))
        self.assertEqual(D(s['settled']),1000); self.assertFalse(s['receivables']); self.assertFalse(s['unsettled'])
    def test_no_dividend_for_ex_date_purchase(self):
        s=advance(self.st,batch(self.d,actions=[dividend(self.d,self.n)],fills=[fill('b','BUY','3')]))
        self.assertFalse(s['receivables'])
    def test_holiday_t1_and_no_unsettled_reuse(self):
        self.assertEqual(next_session(self.d),self.n)
        s=advance(self.st,batch(self.d,fills=[fill('b','BUY','10'),fill('s','SELL','10')]))
        self.assertEqual(D(s['settled']),0); self.assertEqual(D(s['unsettled'][self.n]),1000)
        with self.assertRaises(ValueError): advance(self.st,batch(self.d,fills=[fill('b','BUY','10'),fill('s','SELL','10'),fill('c','BUY','1')]))
        s=advance(s,batch(self.n,fills=[fill('c','BUY','1')])); self.assertEqual(D(s['settled']),900)
    def test_fail_closed(self):
        for b in [dict(batch(self.n),price_basis='all'),dict(batch(self.n),action_coverage='missing'),batch('2026-11-30'),batch(self.n,actions=[dict(split(self.n,'2','1'),kind='merger')]),batch(self.n,fills=[fill('s','SELL','4')]),batch(self.n,fills=[fill('b','BUY','1')])]:
            with self.subTest(b=b),self.assertRaises(ValueError): advance(self.held,b)
    def test_missing_payment_rolls_back(self):
        s=advance(self.held,batch(self.n,'98',actions=[dividend(self.n,'2026-11-30')]))
        with self.assertRaises(ValueError): advance(s,batch('2026-11-30'))
    def test_atomic_replay_tamper(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'ledger.sqlite'; l=RawLedger(path,'1000',['SPY']); self.assertTrue(l.apply(self.b)); snap=l.snapshot()
            l=RawLedger(path); self.assertFalse(l.apply(self.b)); self.assertEqual(l.snapshot(),snap)
            with self.assertRaises(ValueError): l.apply(batch(self.d,'101'))
            with self.assertRaises(ValueError): l.apply(batch(self.n,fills=[fill('s','SELL','4')]))
            self.assertEqual(l.snapshot(),snap)
            with closing(sqlite3.connect(path)) as db, db: db.execute("UPDATE raw_sessions SET state='{}'")
            with self.assertRaises(ValueError): l.snapshot()
    def test_t1_era_only(self):
        with self.assertRaises(ValueError): next_session('2024-05-24')

if __name__=='__main__': unittest.main()
