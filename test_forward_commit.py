import datetime as dt
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
import json
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
import test_session_contract as fixture
from forward_commit import prepare, preparation_window, read_commitment
from session_contract import initialize, strategy_artifact, run
from paper_engine import digest, canonical
from portfolio_targets import plan_from_ledger

class ForwardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.ContractTests.setUpClass()
        cls.addClassCleanup(fixture.ContractTests.doClassCleanups)
        cls.root=fixture.ContractTests.root

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'forward.sqlite'
        self.artifact=strategy_artifact(fixture.DAY2,[fixture.ID],preopen=True)
        self.sup=initialize(self.path,self.artifact,now=fixture.NOW)
        self.one=self.root/'one'; self.two=self.root/'two'

    def count(self):
        with closing(self.sup.engine.connect()) as db:
            return tuple(db.execute('SELECT (SELECT COUNT(*) FROM preopen_commitments),(SELECT COUNT(*) FROM sessions),(SELECT stopped FROM supervisor_state)').fetchone())

    def test_prepare_and_execute_frozen_signal(self):
        self.assertTrue(prepare(self.path,self.one,now=fixture.NOW))
        self.assertFalse(prepare(self.path,self.one,now=fixture.NOW+dt.timedelta(minutes=1)))
        self.assertEqual(self.count(),(1,0,0))
        # No retrospective signal scoring in forward mode.
        with patch('session_contract.derive_signals',side_effect=AssertionError('unexpected rescore')):
            self.assertTrue(run(self.path,self.two,now=fixture.NEXT))
            self.assertFalse(run(self.path,self.two,now=fixture.NEXT))
        self.assertEqual(self.count(),(1,1,0))
        with closing(self.sup.engine.connect()) as db:
            p=read_commitment(db,fixture.DAY2); row=db.execute('SELECT provenance,inputs FROM session_inputs').fetchone()
            self.assertEqual(json.loads(row['provenance'])['commitment_hash'],digest(p))
            self.assertEqual(json.loads(row['inputs'])['signals'],p['signals'])
        result=plan_from_ledger(self.path,{fixture.ID:.25},'fixture',1000,1000,{},dict.fromkeys(fixture.UNIVERSE,100),now=fixture.NEXT)
        self.assertFalse(result['live_eligible']); self.assertEqual(result['evidence']['day'],fixture.DAY2)
        self.assertTrue(result['plan']['orders'])
        self.sup.stop()
        with self.assertRaises(ValueError): plan_from_ledger(self.path,{fixture.ID:.25},'fixture',1000,1000,{},dict.fromkeys(fixture.UNIVERSE,100),now=fixture.NEXT)

    def test_missing_commitment(self):
        with self.assertRaises(RuntimeError): run(self.path,self.two,now=fixture.NEXT)
        self.assertEqual(self.count(),(0,0,1))

    def test_late_prepare(self):
        opening=dt.datetime(2021,12,31,14,30,tzinfo=dt.timezone.utc)
        with self.assertRaises(RuntimeError): prepare(self.path,self.one,now=opening)
        self.assertEqual(self.count(),(0,0,1))

    def test_future_collection_rejected(self):
        with self.assertRaises(RuntimeError): prepare(self.path,self.two,now=fixture.NOW)
        self.assertEqual(self.count(),(0,0,1))

    def test_tampered_commitment(self):
        prepare(self.path,self.one,now=fixture.NOW)
        with closing(self.sup.engine.connect()) as db, db: db.execute("UPDATE preopen_commitments SET payload='{}'")
        with self.assertRaises(RuntimeError): run(self.path,self.two,now=fixture.NEXT)
        self.assertEqual(self.count(),(1,0,1))

    def test_self_consistent_but_late_commitment(self):
        prepare(self.path,self.one,now=fixture.NOW)
        with closing(self.sup.engine.connect()) as db, db:
            p=read_commitment(db,fixture.DAY2); p['committed_at']=fixture.NEXT.isoformat()
            db.execute('UPDATE preopen_commitments SET payload=?,hash=?',(canonical(p),digest(p)))
        with self.assertRaises(RuntimeError): run(self.path,self.two,now=fixture.NEXT)
        self.assertEqual(self.count(),(1,0,1))

    def test_conflicting_prepare(self):
        prepare(self.path,self.one,now=fixture.NOW)
        import shutil,pandas as pd
        dest=Path(self.tmp.name)/'changed_prior'; shutil.copytree(self.one,dest)
        f=dest/'market_data.csv'; data=pd.read_csv(f); data.loc[data.date==fixture.START,'volume']=2000; data.to_csv(f,index=False)
        r=json.loads((dest/'receipt.json').read_text()); m=r['market_manifest']; m['sha256']=fixture.sha(f.read_bytes()); m['audit']['input_sha256']=m['sha256']
        (dest/'receipt.json').write_text(json.dumps(r)); (dest/'market_data.csv.metadata.json').write_text(json.dumps(m))
        with self.assertRaises(RuntimeError): prepare(self.path,dest,now=fixture.NOW)
        self.assertEqual(self.count(),(1,0,1))

    def test_revised_prefix(self):
        prepare(self.path,self.one,now=fixture.NOW)
        import shutil,pandas as pd
        dest=Path(self.tmp.name)/'changed'; shutil.copytree(self.two,dest)
        f=dest/'market_data.csv'; data=pd.read_csv(f); data.loc[data.date==fixture.START,'volume']=2000; data.to_csv(f,index=False)
        r=json.loads((dest/'receipt.json').read_text()); m=r['market_manifest']; m['sha256']=fixture.sha(f.read_bytes()); m['audit']['input_sha256']=m['sha256']
        (dest/'receipt.json').write_text(json.dumps(r)); (dest/'market_data.csv.metadata.json').write_text(json.dumps(m))
        with self.assertRaises(RuntimeError): run(self.path,dest,now=fixture.NEXT)
        self.assertEqual(self.count(),(1,0,1))

    def test_concurrent_prepare(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(lambda _:prepare(self.path,self.one,now=fixture.NOW),range(2))),[False,True])
        self.assertEqual(self.count(),(1,0,0))

    def test_late_postclose_processing_blocked(self):
        prepare(self.path,self.one,now=fixture.NOW)
        next_open=dt.datetime(2022,1,3,14,30,tzinfo=dt.timezone.utc)
        with self.assertRaises(RuntimeError): run(self.path,self.two,now=next_open)
        self.assertEqual(self.count(),(1,0,1))

    def test_holiday_window(self):
        t=dt.datetime(2026,11,25,22,tzinfo=dt.timezone.utc)
        day,prior,opening=preparation_window(t)
        self.assertEqual((day,prior),('2026-11-27','2026-11-25'))
        self.assertEqual(opening.hour,14)

if __name__=='__main__': unittest.main()
