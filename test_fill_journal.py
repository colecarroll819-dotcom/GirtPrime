import tempfile,unittest
from pathlib import Path
from decimal import Decimal
from order_planner import plan
from fill_journal import FillJournal

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.path=Path(self.tmp.name)/'fills.sqlite'; self.j=FillJournal(self.path)
        self.p=plan('a',1000,1000,{},dict(SPY=100),{'a':{'SPY':.2}}); self.j.register(self.p); self.o=self.p['orders'][0]; self.id=self.o['intent_id']; self.qty=Decimal(self.o['qty'])
    def test_partial_and_restart(self):
        self.assertTrue(self.j.report(self.id,0,'accepted',0,0)); self.j.report(self.id,1,'partial',1,100)
        self.j=FillJournal(self.path); self.assertFalse(self.j.report(self.id,1,'partial','1.0','100.00')); self.assertEqual(self.j.status()['outstanding'],1)
        self.j.report(self.id,2,'filled',self.qty,self.qty*100); self.assertEqual(self.j.status()['outstanding'],0)
    def test_pending_blocks_new_plan(self):
        self.assertFalse(self.j.register(self.p)); p=plan('b',1000,1000,{},dict(SPY=100),{'a':{'SPY':.1}})
        with self.assertRaises(ValueError): self.j.register(p)
        self.j.report(self.id,0,'canceled',0,0); self.assertTrue(self.j.register(p))
    def test_overfill_latches(self):
        with self.assertRaises(ValueError): self.j.report(self.id,0,'filled',self.qty+1,300)
        self.j=FillJournal(self.path); self.assertTrue(self.j.status()['blocked']); self.assertEqual(self.j.status()['intents'][0]['filled'],'0')
    def test_unknown_and_gaps(self):
        with self.assertRaises(ValueError): self.j.report('unknown',0,'accepted',0,0)
        self.assertTrue(self.j.status()['blocked'])
    def test_sequence_gap(self):
        with self.assertRaises(ValueError): self.j.report(self.id,2,'accepted',0,0)
        self.assertTrue(self.j.status()['blocked'])
    def test_conflicting_duplicate(self):
        self.j.report(self.id,0,'partial',1,100)
        with self.assertRaises(ValueError): self.j.report(self.id,0,'partial',1,101)
        self.assertTrue(self.j.status()['blocked']); self.assertEqual(self.j.status()['intents'][0]['notional'],'100')
    def test_terminal_cancel_partial(self):
        self.j.report(self.id,0,'partial',1,100); self.j.report(self.id,1,'canceled',1,100)
        self.assertEqual(self.j.status()['outstanding'],0)
        with self.assertRaises(ValueError): self.j.report(self.id,2,'filled',self.qty,self.qty*100)
        self.assertTrue(self.j.status()['blocked'])
    def test_rejected_no_fill(self):
        self.j.report(self.id,0,'rejected',0,0); self.assertEqual(self.j.status()['outstanding'],0)
    def test_value_without_qty(self):
        with self.assertRaises(ValueError): self.j.report(self.id,0,'accepted',0,1)
        self.assertTrue(self.j.status()['blocked'])

if __name__=='__main__': unittest.main()
