import json, tempfile, unittest
from pathlib import Path
from exchange_calendars import get_calendar
from warehouse import Warehouse
from collect_research import collect
from macro_lab import inputs

class CollectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.root=Path(self.tmp.name); self.w=Warehouse(self.root/'db.sqlite')
    def market(self,w,symbols,start,end,**kwargs):
        dates=get_calendar('XNYS',start='2018-12-01',end='2022-02-01').sessions_in_range(start,end).date
        return w.ingest('alpaca','bars',dict(start=start,end=end,**kwargs),[b'fixture only'],[(s,str(d),100,101,99,100,1000) for s in symbols for d in dates])
    def macro(self,w,s,start,end):
        # One value per calendar day; fixtures, not actual release timings.
        import pandas as pd
        rows=[(s,d,d,'9999-12-31',20 if s=='VIXCLS' else 1.) for d in pd.date_range(start,end).strftime('%Y-%m-%d')]
        return w.ingest('fred','macro',dict(series=s),[s.encode()],rows)
    def test_collect_and_validate(self):
        out=self.root/'run'; r=collect(self.w,out,'2019-01-01','2021-12-31',market_fetch=self.market,macro_fetch=self.macro)
        self.assertEqual(r['status'],'collected_not_qualified'); self.assertEqual(r['macro_coverage_after_warmup'],1.)
        inputs(out/'market_data.csv',out/'macro_features.csv')
        with (out/'macro_features.csv').open('a') as f: f.write('\n')
        with self.assertRaises(ValueError): inputs(out/'market_data.csv',out/'macro_features.csv')
        with self.assertRaises(FileExistsError): collect(self.w,out,'2019-01-01','2021-12-31',market_fetch=self.market,macro_fetch=self.macro)
    def test_failure_receipt(self):
        def fail(*args,**kwargs): raise RuntimeError('SECRET SENTINEL')
        out=self.root/'fail'
        with self.assertRaises(RuntimeError) as exc: collect(self.w,out,'2019-01-01','2021-12-31',market_fetch=self.market,macro_fetch=fail)
        self.assertNotIn('SECRET SENTINEL',str(exc.exception)); txt=(out/'receipt.json').read_text(); self.assertNotIn('SECRET SENTINEL',txt)
        r=json.loads(txt); self.assertEqual(r['status'],'failed'); self.assertEqual(r['failed_stage'],'fred_VIXCLS'); self.assertIn('alpaca',r['batches']); self.assertFalse((out/'macro_features.csv').exists())

if __name__=='__main__': unittest.main()
