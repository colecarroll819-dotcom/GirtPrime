import tempfile, unittest
from pathlib import Path
import numpy as np
import pandas as pd
from lab import Config, configs, simulate, synthetic, load, features, ml_prob, scores

def fixture(n=5):
    dates=list(pd.bdate_range('2020-01-01',periods=n).date); syms=['SPY']; p={k:pd.DataFrame(np.full((n,1),100.),columns=syms) for k in ['open','high','low','close']}; p['volume']=p['close']*1000
    return dates,syms,p

class LabTests(unittest.TestCase):
    def test_grid_unique(self):
        self.assertEqual(len(configs()),96); self.assertEqual(len({c.id for c in configs()}),96)
    def test_prior_close_signal(self):
        d,s,p=fixture(); cfg=Config('momentum',10,.02,.04,.01,False); sig=np.full((5,1),np.nan); sig[1,0]=1
        m,curve,tr=simulate(d,s,p,cfg,sig,1,5,bps=0,keep=True)
        self.assertEqual(len(tr),1); self.assertEqual(tr[0]['entry_date'],str(d[2])); self.assertAlmostEqual(m['ending_equity'],1000)
    def test_stop_first(self):
        d,s,p=fixture(); cfg=Config('momentum',10,.02,.04,.01,False); sig=np.full((5,1),np.nan); sig[0,0]=1
        p['high'].iloc[1,0]=110; p['low'].iloc[1,0]=90
        m,curve,tr=simulate(d,s,p,cfg,sig,1,5,bps=0,keep=True)
        self.assertEqual(tr[0]['reason'],'stop'); self.assertAlmostEqual(tr[0]['exit'],98); self.assertAlmostEqual(m['ending_equity'],994)
    def test_gap_stop(self):
        d,s,p=fixture(); cfg=Config('momentum',10,.02,.04,.01,False); sig=np.full((5,1),np.nan); sig[0,0]=1
        for k in ['open','high','low','close']: p[k].iloc[2,0]=85
        m,curve,tr=simulate(d,s,p,cfg,sig,1,5,bps=0,keep=True)
        self.assertEqual(tr[0]['reason'],'gap_stop'); self.assertEqual(tr[0]['exit'],85); self.assertAlmostEqual(m['ending_equity'],955)
    def test_cost_accounting(self):
        d,s,p=fixture(); cfg=Config('momentum',10,.02,.04,.01,False); sig=np.full((5,1),np.nan); sig[0,0]=1
        m,curve,tr=simulate(d,s,p,cfg,sig,1,5,bps=10,keep=True)
        self.assertAlmostEqual(m['ending_equity']-1000,sum(t['pnl'] for t in tr)); self.assertLess(m['ending_equity'],1000)
    def test_drawdown_halts_reentry(self):
        d,s,p=fixture(8); cfg=Config('momentum',10,.02,.04,.01,False); sig=np.ones((8,1))
        for k in ['open','high','low','close']: p[k].iloc[2,0]=50
        m,curve,tr=simulate(d,s,p,cfg,sig,1,8,bps=0,keep=True)
        self.assertTrue(m['halted']); self.assertEqual(len(tr),1); self.assertGreater(m['max_dd_pct'],10)
    def test_portfolio_caps(self):
        d,s,p=fixture(); s=['A','B','C','D']; p={k:pd.DataFrame(np.repeat(v.to_numpy(),4,axis=1),columns=s) for k,v in p.items()}
        cfg=Config('momentum',10,.02,.04,.01,False); sig=np.full((5,4),np.nan); sig[0]=1
        m,curve,tr=simulate(d,s,p,cfg,sig,1,5,bps=0,keep=True)
        self.assertEqual(len(tr),3); self.assertLessEqual(sum(t['qty']*t['entry'] for t in tr),850+1e-8); self.assertTrue(all(t['qty']*t['entry']<=300+1e-8 for t in tr))
    def test_data_and_ml_causality(self):
        with tempfile.TemporaryDirectory() as t:
            path=Path(t)/'bars.csv'; synthetic(path,n=550); d,s,p=load(path); cfg=Config('momentum',20,.02,.04,.01,True)
            first=ml_prob(p,features(p),300,400); sc=scores(p,cfg)
            altered={k:v.copy() for k,v in p.items()}
            for k in ['open','high','low','close']: altered[k].iloc[350:]*=2
            second=ml_prob(altered,features(altered),300,400)
            np.testing.assert_allclose(first[:51],second[:51]); np.testing.assert_allclose(sc[:350],scores(altered,cfg)[:350],equal_nan=True)
            df=pd.read_csv(path); df.iloc[:-1].to_csv(path,index=False)
            with self.assertRaises(ValueError): load(path)

if __name__=='__main__': unittest.main()
