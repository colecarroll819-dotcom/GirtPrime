from decimal import Decimal as D
import unittest
from portfolio_targets import targets

class TargetTests(unittest.TestCase):
    def setUp(self):
        self.bots={i:dict(cash=200,equity=1000,halted=False) for i in ('a','b','c')}
        self.positions={i:{'SPY':8} for i in self.bots}; self.marks={'SPY':100}
        self.families={'a':'momentum','b':'reversion','c':'breakout'}
    def test_overlap_and_cash(self):
        t=targets(self.bots,self.positions,self.marks,{'a':.25,'b':.25,'c':.25},self.families)
        self.assertEqual(sum(w['SPY'] for w in t.values()),D('.30'))
        t=targets(self.bots,self.positions,self.marks,{'a':.25},self.families)
        self.assertEqual(t['a']['SPY'],D('.20'))
    def test_halted_stays_cash(self):
        self.bots['a']['halted']=True
        t=targets(self.bots,self.positions,self.marks,{'a':.25,'b':.25},self.families)
        self.assertNotIn('a',t); self.assertEqual(t['b']['SPY'],D('.20'))
    def test_family_limit(self):
        self.families['b']='momentum'
        with self.assertRaises(ValueError): targets(self.bots,self.positions,self.marks,{'a':.25,'b':.25},self.families)
    def test_mark_mismatch(self):
        with self.assertRaises(ValueError): targets(self.bots,self.positions,{'SPY':101},{'a':.25},self.families)
    def test_unknown_sleeve(self):
        with self.assertRaises(ValueError): targets(self.bots,self.positions,self.marks,{'x':.1},self.families)

if __name__=='__main__': unittest.main()
