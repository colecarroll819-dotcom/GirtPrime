import tempfile
import unittest
from pathlib import Path
import numpy as np
import pandas as pd
from lab import load, synthetic
from evolution_lab import Genome, entry_scores, evolve, mutations, regimes, select


class EvolutionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'data.csv'; synthetic(path,seed=707,n=1500)
            cls.dates,cls.symbols,cls.panel=load(path)

    def test_regimes_causal(self):
        close=self.panel['close'].SPY
        full=regimes(close); pd.testing.assert_series_equal(full.iloc[:900],regimes(close.iloc[:900]))
        self.assertEqual(full.iloc[0],'unknown')
        self.assertEqual(set(full.unique()),{'unknown','bullish','bearish','sideways','high_volatility'})

    def test_regime_signal_mask(self):
        g=Genome('reversion','rsi',10,.02,.04,.01,False,False,'bullish')
        labels=regimes(self.panel['close'].SPY); s=entry_scores(self.panel,g,labels)
        self.assertFalse(np.isfinite(s[labels!='bullish']).any())
        self.assertTrue(np.isfinite(s).any())

    def test_mutation_identity_and_risk(self):
        g=Genome('reversion','rsi',10,.02,.04,.01,False,False,'all'); m=mutations(g)
        self.assertEqual(len(set(x.id for x in m)),len(m))
        self.assertNotIn(g.id,[x.id for x in m]); self.assertTrue(all(x.risk<=.01 and x.target==2*x.stop and x.family==g.family for x in m))

    def test_selection_filters_and_diversity(self):
        gs={g.id:g for g in [Genome('momentum','original',n,.02,.04,.01,False,False,'all') for n in (10,12,15,20,30)]}
        rows=[dict(id=i,fitness=10-j,trades=2 if j==0 else 10,halted=j==1) for j,i in enumerate(gs)]
        chosen=select(rows,gs); self.assertEqual(chosen,list(gs)[2:4])

    def test_evolution_reproducible_and_holdout_independent(self):
        folds=[(600,800),(800,1000),(1000,1200)]
        p={k:v.iloc[:1200] for k,v in self.panel.items()}
        one=evolve(self.dates[:1200],self.symbols,p,707,folds)
        two=evolve(self.dates,self.symbols,self.panel,707,folds)
        self.assertEqual(one,two)
        gs,lineage,rows,_,retained=one
        self.assertEqual(len(gs),len(lineage)); self.assertLessEqual(len(rows),48); self.assertLessEqual(len(retained),6)
        seen=set()
        for row in lineage:
            if row['kind']=='mutation': self.assertIn(row['parent'],seen)
            seen.add(row['id'])


if __name__=='__main__': unittest.main()
