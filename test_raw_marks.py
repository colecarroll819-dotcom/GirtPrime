import json, sqlite3, tempfile, unittest
from contextlib import closing
from pathlib import Path
from warehouse import Warehouse
from raw_marks import extract
from raw_accounting import RawLedger

class Tests(unittest.TestCase):
    def test_raw_provenance(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'warehouse.sqlite'; w=Warehouse(p); d='2026-11-25'
            meta=dict(symbols=['SPY'],start=d,end=d,adjustment='raw',feed='sip')
            payload=b'{"bars":{"SPY":[{"t":"2026-11-25T05:00:00Z","o":100.01,"h":101.0,"l":99.0,"c":100.123456789,"v":1000}]}}'
            rows=[('SPY',d,100.01,101.,99.,100.123456789,1000.)]
            b=w.ingest('alpaca','bars',meta,[payload],rows)
            marks=extract(p,b,d,['SPY']); self.assertEqual(marks['marks'],{'SPY':'100.123456789'})
            ledger=RawLedger(Path(tmp)/'raw.sqlite','1000',['SPY'])
            self.assertTrue(ledger.apply(dict(**marks,action_coverage='reviewed',actions=[],fills=[],payments=[])))
            self.assertEqual(ledger.snapshot()['state']['day'],d)
            adjusted=w.ingest('alpaca','bars',dict(meta,adjustment='all'),[payload],rows)
            with self.assertRaises(ValueError): extract(p,adjusted,d,['SPY'])
            with self.assertRaises(ValueError): extract(p,b,d,['SPY','GLD'])
            with closing(sqlite3.connect(p)) as db,db: db.execute('UPDATE bars SET close=100 WHERE batch=?',(b,))
            with self.assertRaises(ValueError): extract(p,b,d,['SPY'])

if __name__=='__main__': unittest.main()
