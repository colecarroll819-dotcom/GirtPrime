import datetime as dt
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from contextlib import closing
import test_session_contract as fixture
from session_contract import initialize,strategy_artifact
from cycle_worker import tick

class WorkerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.ContractTests.setUpClass(); cls.addClassCleanup(fixture.ContractTests.doClassCleanups); cls.root=fixture.ContractTests.root
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.base=Path(tmp.name)
        self.ledger=self.base/'paper.sqlite'; self.runtime=self.base/'runtime'; self.collections=self.base/'collections'; self.collections.mkdir()
        self.sup=initialize(self.ledger,strategy_artifact(fixture.DAY2,[fixture.ID],preopen=True),now=fixture.NOW)
    def collect(self,which):
        d=fixture.DAY if which=='one' else fixture.DAY2
        shutil.copytree(self.root/which,self.collections/d)
    def tick(self,now): return tick(self.ledger,self.collections,self.runtime,now=now)['status']
    def stopped(self):
        with closing(self.sup.engine.connect()) as db: return bool(db.execute('SELECT stopped FROM supervisor_state').fetchone()[0])
    def test_complete_cycle(self):
        self.assertEqual(self.tick(fixture.NOW),'WAIT_COLLECTION'); self.collect('one')
        self.assertEqual(self.tick(fixture.NOW),'PREPARED'); self.assertEqual(self.tick(fixture.NOW),'WAIT_CLOSE')
        self.collect('two'); self.assertEqual(self.tick(fixture.NEXT),'EXECUTED')
        self.assertEqual(self.tick(fixture.NEXT),'PREPARED') # next session uses same finalized prior collection
        self.assertEqual(self.tick(fixture.NEXT),'WAIT_CLOSE')
        self.assertEqual(json.loads((self.runtime/'heartbeat.json').read_text())['status'],'WAIT_CLOSE')
        self.assertEqual(len(self.sup.engine.snapshot()['sessions']),1)
    def test_missing_commitment(self):
        self.assertEqual(self.tick(fixture.NEXT),'MISSED_COMMITMENT'); self.assertTrue(self.stopped())
        self.assertEqual(self.tick(fixture.NEXT),'STOPPED')
    def test_missed_execution_deadline(self):
        self.collect('one'); self.assertEqual(self.tick(fixture.NOW),'PREPARED')
        late=dt.datetime(2022,1,3,15,tzinfo=dt.timezone.utc)
        self.assertEqual(self.tick(late),'MISSED_SESSION'); self.assertTrue(self.stopped())
    def test_busy_worker(self):
        self.tick(fixture.NOW)
        with closing(sqlite3.connect(self.runtime/'worker.sqlite')) as db:
            db.execute('BEGIN IMMEDIATE'); self.assertEqual(self.tick(fixture.NOW),'BUSY'); db.rollback()
    def test_clock_regression(self):
        self.tick(fixture.NOW); self.assertEqual(self.tick(fixture.NOW-dt.timedelta(minutes=1)),'CLOCK_REGRESSION'); self.assertTrue(self.stopped())
    def test_cycle_failure_latches(self):
        self.collect('one'); (self.collections/fixture.DAY/'market_data.csv').write_text('bad')
        self.assertEqual(self.tick(fixture.NOW),'CYCLE_FAILED'); self.assertTrue(self.stopped())
    def test_recovery_after_commit_before_worker_receipt(self):
        self.collect('one'); self.collect('two'); self.tick(fixture.NOW)
        from session_contract import run
        self.assertTrue(run(self.ledger,self.collections/fixture.DAY2,now=fixture.NEXT))
        self.assertEqual(self.tick(fixture.NEXT),'PREPARED'); self.assertEqual(len(self.sup.engine.snapshot()['sessions']),1)
    def test_failed_callback_cannot_leave_worker_enabled(self):
        self.collect('one')
        with patch('cycle_worker.prepare',side_effect=RuntimeError('simulated unexpected failure')):
            self.assertEqual(self.tick(fixture.NOW),'CYCLE_FAILED')
        self.assertTrue(self.stopped())

    def test_incomplete_collection_not_executed(self):
        self.collect('one'); p=self.collections/fixture.DAY/'receipt.json'; p.write_text('{"status":"failed"}')
        self.assertEqual(self.tick(fixture.NOW),'WAIT_COLLECTION'); self.assertFalse(self.stopped())

if __name__=='__main__': unittest.main()
