"""End-to-end warehouse export -> audited inputs -> supervised ledger fixtures."""
from contextlib import closing
import datetime as dt
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import exchange_calendars as xc
import pandas as pd
from collect_research import collect
from lab import UNIVERSE, configs
from paper_engine import PaperEngine, digest
from session_contract import (strategy_artifact, initialize, run, build_inputs,
                              read_collection, artifact_from, sha)
from supervisor import Supervisor
from warehouse import Warehouse

NOW=dt.datetime(2021,12,30,22,tzinfo=dt.timezone.utc)
NEXT=NOW+dt.timedelta(days=1)
DAY='2021-12-30'; PRIOR='2021-12-29'; DAY2='2021-12-31'
START='2019-01-02'
ID=next(c.id for c in configs() if c.family=='momentum' and not c.ml)


class ContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory(); cls.addClassCleanup(cls.tmp.cleanup)
        cls.root=Path(cls.tmp.name); w=Warehouse(cls.root/'warehouse.sqlite')
        def market(w,symbols,start,end,**kwargs):
            dates=xc.get_calendar('XNYS',start='2018-12-01',end='2022-02-01').sessions_in_range(start,end).date
            return w.ingest('alpaca','bars',dict(start=start,end=end,**kwargs),[b'fixture only'],
                    [(s,str(d),100+i*.1,101+i*.1,99+i*.1,100+i*.1,1000) for s in symbols for i,d in enumerate(dates)])
        def macro(w,s,start,end):
            rows=[(s,d,d,'9999-12-31',20 if s=='VIXCLS' else 1.) for d in pd.date_range(start,end).strftime('%Y-%m-%d')]
            return w.ingest('fred','macro',dict(series=s),[s.encode()],rows)
        for name,end in [('one',DAY),('two',DAY2)]:
            collect(w,cls.root/name,START,end,market_fetch=market,macro_fetch=macro)

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.work=Path(self.temp.name); self.path=self.work/'ledger.sqlite'
        self.artifact=strategy_artifact(DAY,[ID]); self.sup=initialize(self.path,self.artifact,now=NOW)
        self.one=self.root/'one'; self.two=self.root/'two'

    def state(self):
        with closing(self.sup.engine.connect()) as db:
            return db.execute('SELECT stopped FROM supervisor_state').fetchone()[0],db.execute('SELECT COUNT(*) FROM session_inputs').fetchone()[0]

    def copy_edit(self,folder,fn):
        dest=self.work/'modified'; shutil.copytree(folder,dest)
        path=dest/'market_data.csv'; frame=pd.read_csv(path); fn(frame); frame.to_csv(path,index=False)
        # Recompute self-consistent local metadata to exercise prefix checks, not only hash checks.
        receipt=json.loads((dest/'receipt.json').read_text()); meta=receipt['market_manifest']; meta['sha256']=sha(path.read_bytes()); meta['audit']['input_sha256']=meta['sha256']
        (dest/'market_data.csv.metadata.json').write_text(json.dumps(meta)); (dest/'receipt.json').write_text(json.dumps(receipt)); return dest

    def test_real_collector_fixture_to_ledger_restart_replay(self):
        self.assertTrue(run(self.path,self.one,now=NOW)); before=self.sup.engine.snapshot()
        self.assertTrue(before['fills']); self.assertEqual(self.state(),(0,1))
        self.assertFalse(run(self.path,self.one,now=NOW)); self.assertEqual(before,self.sup.engine.snapshot())
        self.assertTrue(run(self.path,self.two,now=NEXT)); self.assertEqual(self.state(),(0,2))
        self.assertFalse(run(self.path,self.two,now=NEXT))
        with closing(self.sup.engine.connect()) as db:
            for row in db.execute('SELECT * FROM session_inputs ORDER BY day'):
                p=json.loads(row['provenance']); self.assertEqual(row['hash'],digest(p)); self.assertEqual(p['artifact_hash'],digest(self.artifact)); self.assertIn(ID,json.loads(row['inputs'])['signals'])

    def test_revised_history_rejected_even_with_matching_hashes(self):
        run(self.path,self.one,now=NOW); before=self.sup.engine.snapshot()
        def edit(f): f.loc[f.date==START,'volume']=2000
        dest=self.copy_edit(self.two,edit)
        with self.assertRaises(RuntimeError): run(self.path,dest,now=NEXT)
        self.assertEqual(self.state(),(1,1)); self.assertEqual(before,self.sup.engine.snapshot())

    def test_current_bar_not_used_in_signals(self):
        def edit(f): f.loc[f.date==DAY,['open','high','low','close']]*=2
        dest=self.copy_edit(self.one,edit)
        a,s,p=build_inputs(self.artifact,self.one,DAY,PRIOR,None)
        b,t,q=build_inputs(self.artifact,dest,DAY,PRIOR,None)
        self.assertEqual(s,t); self.assertNotEqual(a,b); self.assertEqual(p['prefix_before'],q['prefix_before']); self.assertNotEqual(p['prefix_after'],q['prefix_after'])

    def test_hash_mismatch_latches_before_session(self):
        dest=self.work/'bad'; shutil.copytree(self.one,dest)
        with (dest/'macro_features.csv').open('a') as f: f.write('\n')
        with self.assertRaises(RuntimeError): run(self.path,dest,now=NOW)
        self.assertEqual(self.state(),(1,0)); self.assertFalse(self.sup.engine.snapshot()['fills'])

    def test_stale_collection_rejected(self):
        with self.assertRaises(RuntimeError): run(self.path,self.one,now=NEXT)
        self.assertEqual(self.state(),(1,0))

    def test_frozen_artifact_and_runtime(self):
        self.assertEqual(len(strategy_artifact(DAY)['strategies']),48)
        with self.assertRaises(ValueError): strategy_artifact(DAY,[next(c.id for c in configs() if c.ml)])
        with self.assertRaises(FileExistsError): initialize(self.path,self.artifact,now=NOW)
        with self.assertRaises(ValueError): self.sup.engine.register('extra',dict(stop=.02,target=.04,risk=.01,bps=10,max_age=10))
        with patch('session_contract.runtime',return_value={}):
            with self.assertRaises(RuntimeError): run(self.path,self.one,now=NOW)
        self.assertEqual(self.state(),(1,0))

    def test_unmanaged_cycle_cannot_bypass(self):
        a,s,p=build_inputs(self.artifact,self.one,DAY,PRIOR,None)
        with self.assertRaises(RuntimeError): self.sup.cycle(DAY,None,a,s,PRIOR,now=NOW)
        self.assertEqual(self.state(),(1,0))

    def test_transaction_rolls_back_evidence_and_fills(self):
        # Fail on the final insert, after fills and sessions have been written.
        with closing(self.sup.engine.connect()) as db, db:
            db.execute("CREATE TRIGGER fault BEFORE INSERT ON session_inputs BEGIN SELECT RAISE(ABORT,'fixture fault'); END")
        with self.assertRaises(RuntimeError): run(self.path,self.one,now=NOW)
        self.assertEqual(self.state(),(1,0)); self.assertFalse(self.sup.engine.snapshot()['fills']); self.assertFalse(self.sup.engine.snapshot()['sessions'])
        with closing(self.sup.engine.connect()) as db, db: db.execute('DROP TRIGGER fault')
        self.sup.reset('RESET VIRTUAL ONLY'); self.assertTrue(run(self.path,self.one,now=NOW)); self.assertEqual(self.state(),(0,1))

    def test_full_cohort_and_concurrent_replay(self):
        from concurrent.futures import ThreadPoolExecutor
        path=self.work/'full.sqlite'; initialize(path,strategy_artifact(DAY),now=NOW)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda _:run(path,self.one,now=NOW),range(2)))
        self.assertEqual(sorted(results),[False,True]); snap=PaperEngine(path).snapshot()
        self.assertEqual(len(snap['bots']),48); self.assertEqual(len(snap['sessions']),1); self.assertEqual(len(snap['equity']),48)

    def test_previous_input_tamper_blocks_advance(self):
        run(self.path,self.one,now=NOW)
        with closing(self.sup.engine.connect()) as db, db: db.execute("UPDATE session_inputs SET inputs='{}'")
        with self.assertRaises(RuntimeError): run(self.path,self.two,now=NEXT)
        self.assertEqual(self.state(),(1,1))

    def test_evidence_tamper_replay_rejected(self):
        run(self.path,self.one,now=NOW)
        with closing(self.sup.engine.connect()) as db, db: db.execute("UPDATE session_inputs SET inputs='{}'")
        with self.assertRaises(RuntimeError): run(self.path,self.one,now=NOW)
        self.assertEqual(self.state(),(1,1))

if __name__=='__main__': unittest.main()
