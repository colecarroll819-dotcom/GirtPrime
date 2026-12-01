import unittest
from decimal import Decimal as D
from order_planner import plan


class PlannerTests(unittest.TestCase):
    def test_net_targets(self):
        p=plan('a',900,900,{'SPY':1},{'SPY':100},{'a':{'SPY':.10},'b':{'SPY':.125}})
        self.assertEqual(len(p['orders']),1)
        self.assertEqual(D(p['orders'][0]['qty']),D('1.25'))
    def test_sell_first(self):
        args=('a',100,100,{'SPY':9},{'SPY':100,'GLD':100},{'a':{'GLD':.25}})
        p=plan(*args); self.assertEqual(p['phase'],'SELL'); self.assertEqual(len(p['orders']),1)
        self.assertEqual(D(p['orders'][0]['qty']),9)
        p=plan('b',1000,100,{},args[4],args[5]); self.assertEqual(p['phase'],'BUY')
        self.assertLessEqual(D(p['orders'][0]['estimated_notional'])*D('1.003'),100)
    def test_cash_buffer(self):
        p=plan('a',1000,1000,{},dict(A=100,B=100,C=100,D=100),{s:{s:.20} for s in 'ABCD'})
        self.assertLessEqual(sum(D(o['estimated_notional'])*D('1.003') for o in p['orders']),800)
    def test_caps(self):
        with self.assertRaises(ValueError): plan('a',1000,1000,{},dict(A=100),{'x':{'A':.2},'y':{'A':.2}})
        with self.assertRaises(ValueError): plan('a',1000,1000,{},dict(A=100),{'x':{'A':.26}})
    def test_halt(self):
        p=plan('a',800,800,{'A':2},dict(A=100),{'x':{'A':.9}},halted=True)
        self.assertEqual(p['phase'],'SELL'); self.assertEqual(D(p['orders'][0]['qty']),2)
    def test_idempotent_plan(self):
        args=('a',1000,1000,{},dict(A=100),{'x':{'A':.2}})
        self.assertEqual(plan(*args),plan(*args)); self.assertNotEqual(plan(*args)['plan_id'],plan('b',*args[1:])['plan_id'])
    def test_pending(self):
        with self.assertRaises(ValueError): plan('a',1000,1000,{},dict(A=100),{'x':{'A':.2}},pending=True)
    def test_bad_inputs(self):
        for cash in ('NaN',-1):
            with self.assertRaises(ValueError): plan('a',cash,0,{},dict(A=100),{})
        with self.assertRaises(ValueError): plan('a',1000,1000,{},dict(A=0),{'x':{'A':.2}})
        with self.assertRaises(ValueError): plan('a',1000,1000,{},dict(A=100),{'x':{'A':-.2}})
    def test_small_buy(self):
        self.assertEqual(plan('a',1000,1000,{},dict(A=100),{'x':{'A':.0005}})['orders'],[])

if __name__=='__main__': unittest.main()
