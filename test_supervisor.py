from contextlib import closing
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from paper_engine import PaperEngine
from supervisor import Supervisor, calendar_due, diagnose, receipt_check
from operator_dashboard import render
from lab import UNIVERSE

NOW=dt.datetime(2026,11,27,19,0,tzinfo=dt.timezone.utc) # Black Friday early close 18:00 UTC
DAY='2026-11-27'; PRIOR='2026-11-25'
CFG=dict(stop=.04,target=.08,risk=.01,bps=10,max_age=20)

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name); self.path=self.root/'ledger.sqlite'; self.engine=PaperEngine(self.path)
        self.engine.register('A',CFG); self.engine.register('B',CFG); self.sup=Supervisor(self.engine)
        self.bars={s:[100,101,99,100] for s in UNIVERSE}; self.sig={'A':{'SPY':1},'B':{}}
    def cycle(self,**kw):
        args=dict(day=DAY,previous=None,bars=self.bars,signals=self.sig,signal_asof=PRIOR,now=NOW); args.update(kw); return self.sup.cycle(**args)
    def stopped(self):
        with closing(sqlite3.connect(self.path)) as db, db: return bool(db.execute('select stopped from supervisor_state').fetchone()[0])
    def test_holiday_early_close_and_dst(self):
        self.assertEqual(calendar_due(NOW),(DAY,PRIOR))
        self.assertEqual(calendar_due(NOW-dt.timedelta(hours=1)),(PRIOR,'2026-11-24'))
        self.assertEqual(calendar_due(NOW+dt.timedelta(days=2)),(DAY,PRIOR))
        self.assertEqual(calendar_due(dt.datetime(2026,7,6,20,20,tzinfo=dt.timezone.utc))[0],'2026-07-02')
    def test_guarded_replay_and_no_direct_bypass(self):
        with self.assertRaises(ValueError): self.engine.session(DAY,None,self.bars,self.sig)
        self.assertTrue(self.cycle()); before=self.engine.snapshot(); self.assertFalse(self.cycle()); self.assertEqual(before,self.engine.snapshot())
    def test_stop_survives_restart(self):
        self.sup.stop(); self.sup=Supervisor(PaperEngine(self.path)); self.assertTrue(self.stopped())
        with self.assertRaises(RuntimeError): self.cycle()
        self.assertFalse(self.engine.snapshot()['sessions'])
        with self.assertRaises(ValueError): self.sup.reset('yes')
        self.sup.reset('RESET VIRTUAL ONLY'); self.assertFalse(self.stopped()); self.assertTrue(self.cycle())
    def test_stale_or_future_signals_stop(self):
        for args in [dict(day=PRIOR),dict(signal_asof=DAY),dict(bars={'SPY':[100,101,99,100]})]:
            with self.assertRaises(RuntimeError): self.cycle(**args)
            self.assertTrue(self.stopped()); self.assertFalse(self.engine.snapshot()['sessions']); self.sup.reset('RESET VIRTUAL ONLY')
    def test_missed_session_blocks(self):
        self.cycle()
        with self.assertRaises(RuntimeError): self.cycle(day='2026-12-01',previous=DAY,signal_asof='2026-11-30',now=dt.datetime(2026,12,1,22,tzinfo=dt.timezone.utc))
        self.assertTrue(self.stopped()); self.assertEqual(len(self.engine.snapshot()['sessions']),1)
    def test_rollback_and_no_secret_leak(self):
        with patch.object(PaperEngine,'step',side_effect=RuntimeError('SECRET_SENTINEL')):
            with self.assertRaises(RuntimeError) as c: self.cycle()
        self.assertNotIn('SECRET_SENTINEL',str(c.exception)); self.assertTrue(self.stopped()); self.assertFalse(self.engine.snapshot()['fills'])
        self.assertNotIn(b'SECRET_SENTINEL',self.path.read_bytes())
    def test_actual_process_death_rolls_back(self):
        code='''import os,sys,datetime as dt\nfrom paper_engine import PaperEngine\nfrom supervisor import Supervisor\nfrom lab import UNIVERSE\ne=PaperEngine(sys.argv[1]); s=Supervisor(e); old=PaperEngine.step\ndef crash(db,day,b,bars,sig):\n old(db,day,b,bars,sig)\n os._exit(91)\nPaperEngine.step=staticmethod(crash)\ns.cycle('2026-11-27',None,{k:[100,101,99,100] for k in UNIVERSE},{'A':{'SPY':1},'B':{}},'2026-11-25',now=dt.datetime(2026,11,27,19,tzinfo=dt.timezone.utc))\n'''
        r=subprocess.run([sys.executable,'-c',code,str(self.path)],timeout=20,capture_output=True)
        self.assertEqual(r.returncode,91,r.stderr.decode()); self.assertFalse(self.engine.snapshot()['fills']); self.assertFalse(self.engine.snapshot()['sessions']); self.assertTrue(self.cycle())
    def test_bad_ledger_blocks_and_reset_fails(self):
        with closing(sqlite3.connect(self.path)) as db, db: db.execute("UPDATE bots SET cash=-1 WHERE id='A'")
        self.assertEqual(diagnose(self.path,now=NOW)['status'],'BLOCKED')
        with self.assertRaises(RuntimeError): self.cycle()
        with self.assertRaises(ValueError): self.sup.reset('RESET VIRTUAL ONLY')
    def test_missing_ledger_does_not_create(self):
        missing=self.root/'missing.sqlite'; self.assertEqual(diagnose(missing,now=NOW)['status'],'BLOCKED'); self.assertFalse(missing.exists())
    def test_receipt_hash_and_stale_checks(self):
        folder=self.root/'col'; folder.mkdir(); h=hashlib.sha256(b'fixture').hexdigest()
        m=dict(sha256=h,batch='A',audit={'passed':True},source_meta={'end':DAY}); f=dict(sha256=h,market_batch='A')
        for name,meta in [('market_data.csv',m),('macro_features.csv',f)]:
            (folder/name).write_bytes(b'fixture'); (folder/(name+'.metadata.json')).write_text(json.dumps(meta))
        r=dict(status='collected_not_qualified',live_eligible=False,market_manifest=m,macro_manifest=f,end=DAY,macro_coverage_after_warmup=.9)
        (folder/'receipt.json').write_text(json.dumps(r)); self.assertEqual(receipt_check(folder,DAY),.9)
        self.cycle(); self.assertEqual(diagnose(self.path,folder,NOW)['status'],'CHECKS_PASS')
        with self.assertRaises(ValueError): receipt_check(folder,'2026-11-30')
        (folder/'market_data.csv').write_bytes(b'changed'); self.assertEqual(diagnose(self.path,folder,NOW)['status'],'BLOCKED')
    def test_dashboard_escape_and_read_only(self):
        r=diagnose(self.path,now=NOW); r['checks'].append(dict(name='<script>',state='INFO',detail='test'))
        page=render(r); self.assertIn('&lt;script&gt;',page); self.assertNotIn('<script>',page); self.assertIn('DISABLED',page)

if __name__=='__main__': unittest.main()
