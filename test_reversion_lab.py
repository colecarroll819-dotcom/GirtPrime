import tempfile,unittest
from pathlib import Path
import numpy as np
from lab import Config,load,synthetic,scores
from reversion_lab import signal,gate,filter_score


class ReversionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'data.csv'; synthetic(path,n=600); _,_,cls.p=load(path)

    def test_original_control(self):
        np.testing.assert_allclose(signal(self.p,'z',20,False,False),scores(self.p,Config('reversion',20,.02,.04,.01,False)),equal_nan=True)

    def test_signal_prefix(self):
        for method in ('z','rsi','atr'):
            full=signal(self.p,method,10,False,True)
            prefix=signal({k:v.iloc[:450] for k,v in self.p.items()},method,10,False,True)
            np.testing.assert_allclose(full[:450],prefix,equal_nan=True)

    def test_gate_prefix(self):
        for horizon in (1,5):
            full,q=gate(self.p,480,600,horizon)
            prefix,q2=gate({k:v.iloc[:550] for k,v in self.p.items()},480,550,horizon)
            self.assertEqual(q,q2); np.testing.assert_allclose(full[:70],prefix)

    def test_filter_only_removes(self):
        score=np.array([[1.,np.nan],[2.,3.],[4.,5.]])
        got,raw,passed=filter_score(score,1,3,np.array([[.4,.9],[.6,.3]]),.5)
        self.assertEqual((raw,passed),(3,1)); self.assertTrue(np.isnan(got[0,0])); self.assertEqual(got[1,0],2); self.assertEqual(score[0,0],1)


if __name__=='__main__': unittest.main()
