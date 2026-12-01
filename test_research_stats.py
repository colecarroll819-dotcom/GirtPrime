import unittest
import numpy as np
import pandas as pd
from research_stats import daily_returns, passive_weight, matched_returns, holm, block_inference, analyze


class StatsTests(unittest.TestCase):
    def test_legacy_holdout_locked(self):
        from lab import run
        with self.assertRaisesRegex(ValueError, "holdout is locked"):
            run("not-read.csv", "not-created")

    def test_holm_known(self):
        np.testing.assert_allclose(holm([.04,.01,.03,.2]),[.09,.04,.09,.2])

    def test_returns_and_passive(self):
        np.testing.assert_allclose(daily_returns([100,110,99]),[.1,-.1])
        spy=np.tile([-.01,.01],30)
        self.assertAlmostEqual(passive_weight(spy*.4,spy),.4)
        self.assertEqual(passive_weight(spy*2,spy),1)
        self.assertEqual(passive_weight(spy,np.zeros(60)),0)
        np.testing.assert_allclose(matched_returns([1100,900],1000,.5),[.05,950/1050-1])
        np.testing.assert_allclose(matched_returns([1100,900],1000,0),[0,0])
        with self.assertRaises(ValueError): daily_returns([100,0])
        with self.assertRaises(ValueError): matched_returns([1000],1000,2)

    def test_bootstrap_effect_direction_and_degenerate(self):
        rng=np.random.default_rng(15); noise=rng.normal(0,.001,240)
        x=np.column_stack([noise+.004,noise-.004,np.zeros(240),noise+.004])
        out=block_inference([x[:120],x[120:]],draws=999)
        self.assertLess(out['holm'][0],.05)
        self.assertGreater(out['holm'][1],.95)
        self.assertEqual(out['p'][2],1)
        self.assertTrue(out['degenerate'][2])
        self.assertEqual(out['p'][0],out['p'][3]); self.assertTrue((out['holm']>=out['p']).all())
        for k,v in out.items(): np.testing.assert_array_equal(v,block_inference([x[:120],x[120:]],draws=999)[k])

    def test_missing_and_short_data(self):
        with self.assertRaises(ValueError): block_inference([np.zeros((59,2))])
        with self.assertRaises(ValueError): block_inference([np.zeros((60,2)),np.zeros((60,3))])
        with self.assertRaises(ValueError): holm([float('nan')])

    def fixture(self):
        rng=np.random.default_rng(8); dates=pd.bdate_range('2020-01-01',periods=120)
        return pd.DataFrame([dict(fold=j//60+1,date=str(d.date()),id=i,strategy=float(rng.normal(0,.01)),spy=.001,matched=.0004,cash=0.) for j,d in enumerate(dates) for i in ['A','B']])

    def test_all_hypotheses_and_blocks(self):
        df=self.fixture(); result=analyze(df,draws=199)
        self.assertEqual(len(result),18); self.assertEqual(set(result.hypotheses),{6}); self.assertEqual(set(result.sessions),{120})
        self.assertEqual(set(result.block),{5,10,20}); self.assertTrue((result.p_holm>=result.p_raw).all())
        pd.testing.assert_frame_equal(result,analyze(df.sample(frac=1,random_state=3),draws=199))

    def test_alignment_rejections(self):
        df=self.fixture()
        with self.assertRaises(ValueError): analyze(df.iloc[1:],draws=199)
        with self.assertRaises(ValueError): analyze(pd.concat([df,df.iloc[:1]]),draws=199)
        bad=df.copy(); bad.loc[0,'spy']=.002
        with self.assertRaises(ValueError): analyze(bad,draws=199)
        bad=df.copy(); bad.loc[0,'fold']=2
        with self.assertRaises(ValueError): analyze(bad,draws=199)

if __name__=='__main__': unittest.main()
