import copy
import unittest
from unittest.mock import patch, MagicMock
from broker_readonly import PATHS, BASE, get, snapshot, reconcile
from raw_accounting import initial

class Tests(unittest.TestCase):
    def setUp(self):
        self.account=dict(id='paper-id',currency='USD',status='ACTIVE',cash='1000',account_blocked=False,trading_blocked=False,trade_suspended_by_user=False,buying_power='4000')
        self.data=dict(zip(PATHS,[self.account,[],[]])); self.fetch=lambda p:copy.deepcopy(self.data[p]); self.expected=dict(mode='REVIEWED_RAW_PILOT',state=initial('1000',['SPY']),evidence_sha256='a'*64)
    def test_no_authorization_even_if_match(self):
        s=snapshot(self.fetch); r=reconcile(s,self.expected)
        self.assertTrue(r['balances_match']); self.assertFalse(r['order_authorized']); self.assertEqual(r['issues'],['settled_cash_not_verified']); self.assertNotIn('buying_power',s)
    def test_mismatch_and_pending(self):
        self.account['cash']='900'; self.data[PATHS[1]]=[dict(symbol='SPY',qty='1',side='long',asset_class='us_equity')]; self.data[PATHS[2]]=[dict(id='x',status='partially_filled',filled_qty='1')]
        r=reconcile(snapshot(self.fetch),self.expected); self.assertFalse(r['balances_match']); self.assertIn('outstanding_orders',r['issues']); self.assertIn('position_mismatch',r['issues']); self.assertIn('cash_mismatch',r['issues'])
    def test_unstable(self):
        def fetch(p):
            out=self.fetch(p)
            if p==PATHS[0]: self.account['cash']='999'
            return out
        with self.assertRaises(ValueError): snapshot(fetch)
        with self.assertRaises(ValueError): snapshot(self.fetch,monotonic=iter([0,31]).__next__)
    def test_unknown_flags_and_short(self):
        self.account.pop('account_blocked')
        with self.assertRaises(ValueError): snapshot(self.fetch)
        self.account['account_blocked']=False; self.data[PATHS[1]]=[dict(symbol='SPY',qty='1',side='short',asset_class='us_equity')]
        with self.assertRaises(ValueError): snapshot(self.fetch)
    def test_truncated_order_response(self):
        self.data[PATHS[2]]=[dict(id=str(i),status='new',filled_qty='0') for i in range(500)]
        with self.assertRaises(ValueError): snapshot(self.fetch)
    def test_network_get_only(self):
        response=MagicMock(); response.__enter__.return_value.read.return_value=b'{}'
        with patch.dict('os.environ',{'APCA_API_KEY_ID':'test-credential','APCA_API_SECRET_KEY':'test-secret'}),patch('broker_readonly.urllib.request.build_opener') as opener:
            opener.return_value.open.return_value=response
            self.assertEqual(get(PATHS[0]),{}); req=opener.return_value.open.call_args.args[0]
            self.assertEqual(req.full_url,BASE+PATHS[0]); self.assertEqual(req.get_method(),'GET')
            with self.assertRaises(ValueError): get('/v2/orders')
            with self.assertRaises(ValueError): get('https://api.alpaca.markets/v2/account')
            response.__enter__.return_value.read.return_value=b'{"x":"test-secret"}'
            with self.assertRaises(ValueError): get(PATHS[0])

if __name__=='__main__': unittest.main()
