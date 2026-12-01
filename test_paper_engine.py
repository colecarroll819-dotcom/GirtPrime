import tempfile
import unittest
from pathlib import Path
from paper_engine import PaperEngine


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'db.sqlite'; self.engine=PaperEngine(self.path)
        self.cfg=dict(stop=.04,target=.08,risk=.01,bps=10,max_age=20)
        self.engine.register('A',self.cfg); self.engine.register('B',self.cfg)
        self.bars={'SPY':[100,101,99,100]}; self.sig={'A':{'SPY':1},'B':{}}

    def first(self): return self.engine.session('2026-01-05',None,self.bars,self.sig)

    def test_restart_replay_and_isolation(self):
        self.assertTrue(self.first()); before=self.engine.snapshot()
        self.engine=PaperEngine(self.path); self.assertFalse(self.first())
        self.assertEqual(before,self.engine.snapshot()); self.assertEqual(len(before['fills']),1)
        self.assertEqual(before['bots'][1]['cash'],1000); self.assertEqual(before['positions'][0]['bot'],'A')

    def test_conflicting_replay_and_sequence(self):
        self.first(); before=self.engine.snapshot()
        with self.assertRaises(ValueError): self.engine.session('2026-01-05',None,self.bars,{'A':{},'B':{}})
        with self.assertRaises(ValueError): self.engine.session('2026-01-07','2026-01-06',self.bars,self.sig)
        self.assertEqual(before,self.engine.snapshot())

    def test_atomic_rollback(self):
        self.first(); before=self.engine.snapshot()
        # Give B a holding too; then force an exception during B's step after A's step.
        original=PaperEngine.step
        def fail(db,day,b,bars,sig):
            if b['id']=='B': raise RuntimeError('simulated crash')
            original(db,day,b,bars,sig)
        from unittest.mock import patch
        with patch.object(PaperEngine,'step',staticmethod(fail)):
            with self.assertRaises(RuntimeError): self.engine.session('2026-01-06','2026-01-05',self.bars,self.sig)
        self.assertEqual(before,self.engine.snapshot())
        self.assertTrue(self.engine.session('2026-01-06','2026-01-05',self.bars,self.sig))

    def test_open_gap_halt_sticks(self):
        self.first(); self.engine.session('2026-01-06','2026-01-05',{'SPY':[10,100,9,99]},self.sig)
        snap=self.engine.snapshot(); self.assertTrue(snap['bots'][0]['halted']); self.assertFalse(snap['positions'])
        self.assertEqual(snap['fills'][-1]['reason'],'halt')
        self.engine.session('2026-01-07','2026-01-06',self.bars,self.sig)
        self.assertEqual(len(self.engine.snapshot()['fills']),2)

    def test_ambiguous_bar_stop_first(self):
        self.engine.session('2026-01-05',None,{'SPY':[100,120,80,100]},self.sig)
        self.assertEqual(self.engine.snapshot()['fills'][-1]['reason'],'stop')

    def test_immutable_cohort(self):
        self.first(); self.engine.register('A',self.cfg)
        with self.assertRaises(ValueError): self.engine.register('A',dict(self.cfg,risk=.005))
        with self.assertRaises(ValueError): self.engine.register('C',self.cfg)

    def test_invalid_bar_and_signal(self):
        with self.assertRaises(ValueError): self.engine.session('2026-01-05',None,{'SPY':[100,90,80,100]},self.sig)
        with self.assertRaises(ValueError): self.engine.session('2026-01-05',None,self.bars,{'A':{'SPY':float('nan')},'B':{}})
        self.assertFalse(self.engine.snapshot()['sessions'])


if __name__=='__main__': unittest.main()
