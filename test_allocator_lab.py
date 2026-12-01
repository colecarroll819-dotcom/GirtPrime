import unittest
import numpy as np
import pandas as pd
from allocator_lab import target, allocate, MODES

class Tests(unittest.TestCase):
    def setUp(self):
        rng=np.random.default_rng(42); idx=pd.bdate_range('2020-01-01',periods=300)
        a=rng.normal(.001,.005,300); b=rng.normal(.001,.005,300)
        self.r=pd.DataFrame({'a':a,'clone':a,'b':b,'c':rng.normal(.001,.005,300)},index=idx)
        self.labels=pd.Series(np.resize(['bullish','bearish','sideways','high_volatility'],300),index=idx)
        self.f={'a':'m','clone':'m','b':'r','c':'r'}
    def test_caps_and_correlation(self):
        for mode in MODES:
            w=target(self.r,self.labels,'bullish',self.f,mode)
            self.assertLessEqual(w.sum(),.800000001); self.assertLessEqual(w.max(),.250000001)
            self.assertLessEqual(w[['a','clone']].sum(),.400000001)
            self.assertLessEqual(w[['b','c']].sum(),.400000001)
            if mode!='equal': self.assertFalse(w.a>0 and w.clone>0)
    def test_negative_scores_stay_cash(self):
        r=-self.r.abs(); w=target(r,self.labels,'bullish',self.f,'risk'); self.assertEqual(w.sum(),0)
    def test_disabled(self):
        for mode in MODES: self.assertEqual(target(self.r,self.labels,'bullish',self.f,mode,['a']).a,0)
    def test_prefix_independence(self):
        for mode in MODES:
            _,l,w=allocate(self.r,self.labels,self.f,mode,150)
            _,l2,w2=allocate(self.r.iloc[:250],self.labels.iloc[:250],self.f,mode,150)
            self.assertEqual(l[:99],l2[:99]); self.assertEqual(w[:len(w2)],w2)
    def test_friction(self):
        _,a,_=allocate(self.r,self.labels,self.f,'equal',150,0)
        _,b,_=allocate(self.r,self.labels,self.f,'equal',150,30)
        self.assertLess(b[-1]['equity'],a[-1]['equity']); self.assertGreater(sum(x['fee'] for x in b),0)
    def test_halt_persists(self):
        r=self.r.copy(); r.iloc[150]=-.3
        m,l,w=allocate(r,self.labels,self.f,'equal',150)
        self.assertTrue(m['halted']); self.assertTrue(all(x['halted'] for x in l)); self.assertEqual(l[1]['cash_weight'],1)
    def test_bad_alignment(self):
        with self.assertRaises(ValueError): allocate(self.r,self.labels.iloc[::-1],self.f,'risk',150)

if __name__=='__main__': unittest.main()
