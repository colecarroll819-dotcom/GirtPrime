import datetime as dt,json,os,sqlite3,tempfile,unittest
from pathlib import Path
from contextlib import closing
from unittest.mock import patch
from warehouse import Warehouse
from warehouse_ingest import alpaca,fred,massive,cboe

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.root=Path(self.tmp.name); self.w=Warehouse(self.root/'db.sqlite')
        self.row=('SPY','2020-01-02',100.,102.,99.,101.,1000.)
    def batch(self,source='alpaca',adjustment='raw',row=None):
        return self.w.ingest(source,'bars',dict(adjustment=adjustment),[b'raw fixture'],[row or self.row])
    def test_immutable_replay(self):
        a=self.batch(); self.assertEqual(a,self.batch()); b=self.batch(row=(*self.row[:5],100.,1000.)); self.assertNotEqual(a,b); self.assertEqual(len(self.w.status()),2); self.assertTrue(self.w.verify(a)); self.assertTrue(self.w.verify(b))
    def test_invalid_and_atomic_duplicate(self):
        with self.assertRaises(ValueError): self.batch(row=(*self.row[:-1],0.))
        with self.assertRaises(sqlite3.IntegrityError): self.w.ingest('fixture','bars',{},[b'bad'],[self.row,self.row])
        self.assertEqual(self.w.status(),[])
    def test_vintage_no_lookahead(self):
        b=self.w.ingest('fred','macro',{},[b'vintages'],[('CPI','2020-01-01','2020-02-13','2020-03-11',100.),('CPI','2020-01-01','2020-03-12','9999-12-31',102.)])
        self.assertEqual(self.w.macro_asof(b,'2020-02-13'),[]); self.assertEqual(self.w.macro_asof(b,'2020-02-14')[0]['value'],100); self.assertEqual(self.w.macro_asof(b,'2020-03-12')[0]['value'],100); self.assertEqual(self.w.macro_asof(b,'2020-03-13')[0]['value'],102)
    def test_vintage_overlap_and_missing(self):
        a=('CPI','2020-01-01','2020-02-01','9999-12-31',None); b=('CPI','2020-01-01','2020-03-01','9999-12-31',102.)
        with self.assertRaises(ValueError): self.w.ingest('fred','macro',{},[b'overlap'],[a,b])
        i=self.w.ingest('fred','macro',{},[b'missing'],[a]); self.assertIsNone(self.w.macro_asof(i,'2020-03-01')[0]['value'])
    def test_export_and_raw_compare(self):
        a=self.batch(); b=self.batch('massive',row=(*self.row[:5],100.,1000.)); r=self.w.compare(a,b); self.assertEqual(r['overlap'],1); self.assertEqual(len(r['disagreements']),1)
        out=self.root/'market.csv'; m=self.w.bars_csv(a,out); self.assertEqual(m['rows'],1); self.assertIn('SPY',out.read_text()); self.assertTrue(out.with_suffix('.csv.metadata.json').exists())
        with self.assertRaises(FileExistsError): self.w.bars_csv(a,out)
        with self.assertRaises(ValueError): self.w.compare(self.batch(adjustment='all'),b)
    def test_raw_integrity(self):
        a=self.batch()
        with closing(self.w.connect()) as c, c: c.execute("UPDATE raw SET payload=?",(b'corrupt',))
        self.assertFalse(self.w.verify(a))
        with self.assertRaises(ValueError): self.w.bars_csv(a,self.root/'out.csv')
    @patch.dict(os.environ,{'APCA_API_KEY_ID':'testkey','APCA_API_SECRET_KEY':'testsecret'})
    def test_alpaca_pagination(self):
        def fetch(url,p,h,s):
            token=p.get('page_token'); b=dict(t='2020-01-02T05:00:00Z',o=100,h=102,l=99,c=101,v=1000)
            return json.dumps({'bars':{('QQQ' if token else 'SPY'):[b]},'next_page_token':None if token else 'next'}).encode()
        a=alpaca(self.w,['SPY','QQQ'],'2020-01-01','2020-01-03',fetch=fetch); self.assertEqual(self.w.status()[0]['rows'],2); self.assertTrue(self.w.verify(a))
    @patch.dict(os.environ,{'FRED_API_KEY':'testkey'})
    def test_fred_pagination(self):
        def fetch(url,p,h,s):
            i=p['offset']; r=dict(date='2020-01-01',realtime_start=['2020-02-01','2020-03-01'][i],realtime_end=['2020-02-29','9999-12-31'][i],value=['.','100'][i]); return json.dumps(dict(count=2,observations=[r])).encode()
        a=fred(self.w,'CPI','2020-01-01','2020-02-01',fetch=fetch); self.assertIsNone(self.w.macro_asof(a,'2020-02-02')[0]['value']); self.assertEqual(self.w.macro_asof(a,'2020-03-02')[0]['value'],100)
    @patch.dict(os.environ,{'MASSIVE_API_KEY':'testkey'})
    def test_massive_raw(self):
        def fetch(*args): return json.dumps(dict(ticker='SPY',adjusted=False,status='OK',results=[dict(t=1577941200000,o=100,h=102,l=99,c=101,v=1000)])).encode()
        a=massive(self.w,'SPY','2020-01-01','2020-01-03',fetch=fetch); self.assertEqual(self.w.compare(self.batch(),a)['overlap'],1)
    def test_cboe_not_vintage(self):
        a=cboe(self.w,'2020-01-01','2020-01-03',fetch=lambda *a:b'DATE,OPEN,HIGH,LOW,CLOSE\n01/02/2020,12,13,11,12.5\n'); self.assertTrue(self.w.verify(a));
        with self.assertRaises(ValueError): self.w.macro_asof(a,'2020-01-03')
    def test_research_export(self):
        from lab import UNIVERSE
        from exchange_calendars import get_calendar
        # lab.load requires a minimum history; use actual full-length range below.
        cal=get_calendar('XNYS',start='2018-12-01',end='2022-02-01'); dates=cal.sessions_in_range('2019-01-01','2021-12-31').date
        rows=[(s,str(d),100.,102.,99.,101.,1000.) for s in UNIVERSE for d in dates]
        b=self.w.ingest('alpaca','bars',dict(feed='sip',adjustment='all',start='2019-01-01',end='2021-12-31'),[b'fixture'],rows); m=self.w.bars_csv(b,self.root/'full.csv',True); self.assertTrue(m['audit']['passed'])
        bad=self.w.ingest('alpaca','bars',dict(feed='sip',adjustment='all',start='2019-01-01',end='2021-12-31'),[b'fixture'],rows[:-1]);
        with self.assertRaises(ValueError): self.w.bars_csv(bad,self.root/'bad.csv',True)
        self.assertFalse((self.root/'bad.csv').exists())

    def test_feature_alignment(self):
        import csv
        from warehouse_features import build
        dates=['2020-02-13','2020-02-14','2020-03-12','2020-03-13']
        m=self.w.ingest('fixture','bars',{},[b'prices'],[(self.row[0],d,*self.row[2:]) for d in dates])
        b=self.w.ingest('fred','macro',{'series':'CPI'},[b'vintages'],[('CPI','2020-01-01','2020-02-13','2020-03-11',100.),('CPI','2020-01-01','2020-03-12','9999-12-31',102.)])
        out=self.root/'features.csv'; info=build(self.w,m,[b],out)
        with out.open() as f: rows=list(csv.DictReader(f))
        self.assertEqual([r['CPI_value'] for r in rows],['','100.0','100.0','102.0']); self.assertEqual(info['missing']['CPI'],1)
        self.assertEqual(rows[-1]['CPI_vintage'],'2020-03-12')

if __name__=='__main__': unittest.main()
