import unittest
import numpy as np
import pandas as pd
from macro_lab import demo_macro, macro_states, policy_mask, POLICIES

class MacroTests(unittest.TestCase):
    def setUp(self):
        self.d=pd.bdate_range('2020-01-01',periods=200)
        self.f=demo_macro(self.d)
    def test_prefix(self):
        a=macro_states(self.f,self.d); b=macro_states(self.f.iloc[:150],self.d[:150])
        pd.testing.assert_frame_equal(a.iloc[:150],b)
    def test_future_rejected(self):
        for field in ('VIXCLS_vintage','DFF_observation'):
            f=self.f.copy(); f.loc[100,field]=self.d[100].strftime('%Y-%m-%d')
            with self.assertRaises(ValueError): macro_states(f,self.d)
    def test_stale_and_missing(self):
        f=self.f.copy(); f.loc[100,'VIXCLS_observation']=(self.d[100]-pd.Timedelta(days=8)).strftime('%Y-%m-%d'); f.loc[100,'VIXCLS_age_days']=8
        f.loc[101,'T10Y2Y_value']=np.nan; s=macro_states(f,self.d)
        for p in POLICIES[1:]: self.assertFalse(policy_mask(s,p)[100:102].any())
        self.assertTrue(policy_mask(s,'price_only')[100:102].all())
    def test_bad_provenance(self):
        f=self.f.copy(); f.loc[100,'DFF_age_days']=3
        with self.assertRaises(ValueError): macro_states(f,self.d)
        with self.assertRaises(ValueError): macro_states(self.f.iloc[::-1],self.d)
    def test_guard_conditions(self):
        f=self.f.copy(); f.loc[100,['VIXCLS_value','T10Y2Y_value','DFF_value']]=[35,-1,8]
        s=macro_states(f,self.d); self.assertTrue(policy_mask(s,'coverage_control')[100])
        for p in POLICIES[2:]: self.assertFalse(policy_mask(s,p)[100])
    def test_warmup(self):
        s=macro_states(self.f,self.d); self.assertFalse(s.covered.iloc[:63].any()); self.assertTrue(s.covered.iloc[63:].all())

if __name__=='__main__': unittest.main()
