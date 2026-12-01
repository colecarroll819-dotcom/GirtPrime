import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from activity_reconcile import read_all, compare, audit
from raw_accounting import RawLedger
from broker_readonly import activity_page
from test_raw_accounting import batch,fill
from decimal import Decimal

DAY='2026-11-25'
def activity(i='a',q='1',cum='1',leaves='0',kind='fill'):
    return dict(id=i,activity_type='FILL',symbol='SPY',side='buy',qty=q,cum_qty=cum,leaves_qty=leaves,price='100',type=kind,order_id='o',transaction_time=DAY+'T15:00:00Z')

class Tests(unittest.TestCase):
    def test_pagination(self):
        rows=[dict(id=str(i)) for i in range(101)]
        def fetch(d,token): return rows[:100] if token is None else rows[100:]
        self.assertEqual(read_all(DAY,fetch),rows)
        with self.assertRaises(ValueError): read_all(DAY,lambda d,t:rows[:100])
        with self.assertRaises(ValueError): read_all(DAY,lambda d,t:rows)
    def test_bounded_pagination(self):
        with patch('activity_reconcile.MAX_PAGES',2):
            with self.assertRaises(ValueError): read_all(DAY,lambda d,t:[dict(id=str(i)) for i in range(100 if t is None else 100,200)] if t else [dict(id=str(i)) for i in range(100)])
    def test_get_query_encoded(self):
        with patch('broker_readonly._request') as r:
            activity_page(DAY,'abc::xyz'); self.assertEqual(r.call_args.args[0],'/v2/account/activities?date=2026-11-25&direction=asc&page_size=100&page_token=abc%3A%3Axyz')
            with self.assertRaises(ValueError): activity_page(DAY,'x&evil=1')
    def test_fill_partial_match(self):
        b=batch(DAY,fills=[fill('a','BUY','1'),fill('b','BUY','2')]); rows=[activity(leaves='2',kind='partial_fill'),activity('b','2','3')]
        self.assertTrue(compare(b,rows)['activity_match']); self.assertFalse(compare(b,rows[:1])['activity_match'])
        rows[1]['cum_qty']='4'
        with self.assertRaises(ValueError): compare(b,rows)
    def test_unsupported_and_wrong_date(self):
        b=batch(DAY,fills=[fill('a','BUY','1')]); r=compare(b,[activity(),dict(id='fee',activity_type='FEE')]); self.assertIn('unsupported_account_activity',r['issues'])
        row=activity(); row['transaction_time']=DAY+'T23:00:00Z'
        with self.assertRaises(ValueError): compare(b,[row])
    def test_dividend_and_fee_checks(self):
        b=batch(DAY,payments=[dict(id='div',symbol='SPY',amount='2')]); row=dict(id='div',activity_type='DIV',symbol='SPY',net_amount='2',date=DAY)
        self.assertTrue(compare(b,[row])['activity_match']); row['net_amount']='1'; self.assertFalse(compare(b,[row])['activity_match'])
        b=batch(DAY,fills=[dict(fill('a','BUY','1'),fee='0.01')]); self.assertIn('fill_fees_not_verified',compare(b,[activity()])['issues'])
    def test_audit_account_binding_and_stability(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'raw.sqlite'; l=RawLedger(p,'1000',['SPY']); l.apply(batch(DAY,fills=[fill('a','BUY','1')]))
            prior=l.snapshot(); snap=dict(mode='PAPER_READ_ONLY',account_hash='a'*64,status='ACTIVE',flags={'account_blocked':False},cash=Decimal('900'),positions={'SPY':Decimal(1)},orders=[],observed_utc='now',settled_cash_verified=False)
            r=audit(p,DAY,'a'*64,fetch=lambda d,t:[activity()],read_snapshot=lambda:copy.deepcopy(snap))
            self.assertTrue(r['activity_match']); self.assertTrue(r['current_balance_check']['balances_match']); self.assertFalse(r['order_authorized']); self.assertEqual(l.snapshot(),prior)
            with self.assertRaises(ValueError): audit(p,DAY,'b'*64,fetch=lambda d,t:[],read_snapshot=lambda:snap)
            stream=iter([[activity()],[]])
            with self.assertRaises(ValueError): audit(p,DAY,'a'*64,fetch=lambda d,t:next(stream),read_snapshot=lambda:snap)

if __name__=='__main__': unittest.main()
