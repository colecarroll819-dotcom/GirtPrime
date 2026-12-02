"""Regression contracts across research, execution and discovery boundaries."""
from dataclasses import asdict
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import numpy as np
import pandas as pd
from lab import Config, simulate, UNIVERSE
from paper_engine import PaperEngine
from research_discovery import discovery, sha
from audit_panel import audit
import json
import exchange_calendars as xc


class Integration(unittest.TestCase):
    def test_opening_gap_halt_parity(self):
        # Open breaches 10% drawdown, recovers intraday. Research must not reenter.
        dates=pd.bdate_range('2020-01-01',periods=6).date; syms=['SPY']
        p={k:pd.DataFrame(np.full((6,1),100.),columns=syms) for k in ('open','high','low','close')}
        p['open'].iloc[2,0]=50; p['low'].iloc[2,0]=49; p['high'].iloc[2,0]=102
        c=Config('momentum',10,.02,.04,.01,False); score=np.ones((6,1))
        m,curve,trades=simulate(dates,syms,p,c,score,1,6,bps=10,keep=True)
        with tempfile.TemporaryDirectory() as tmp:
            e=PaperEngine(Path(tmp)/'db.sqlite'); e.register('x',{**asdict(c),'bps':10,'max_age':10}); prev=None
            for t in range(1,6):
                day=str(dates[t]); e.session(day,prev,{'SPY':[float(p[k].iloc[t,0]) for k in ('open','high','low','close')]},{'x':{'SPY':1}}); prev=day
            snap=e.snapshot(); self.assertTrue(snap['bots'][0]['halted']); self.assertTrue(m['halted']); self.assertEqual(len(trades),1)
            self.assertEqual([v for _,v in curve],[r['value'] for r in snap['equity']]); self.assertAlmostEqual(trades[0]['pnl'],snap['fills'][-1]['pnl'])
    def test_parity_before_terminal_liquidation(self):
        dates=pd.bdate_range('2020-01-01',periods=6).date; syms=['SPY']
        p={k:pd.DataFrame(np.full((6,1),100.),columns=syms) for k in ('open','high','low','close')}
        c=Config('momentum',10,.02,.04,.01,False); score=np.ones((6,1)); m,curve,trades=simulate(dates,syms,p,c,score,1,6,bps=10,keep=True)
        with tempfile.TemporaryDirectory() as tmp:
            e=PaperEngine(Path(tmp)/'db.sqlite'); e.register('x',{**asdict(c),'bps':10,'max_age':10}); prev=None
            for t in range(1,6):
                day=str(dates[t]); e.session(day,prev,{'SPY':[100]*4},{'x':{'SPY':1}}); prev=day
            snap=e.snapshot(); self.assertEqual([v for _,v in curve[:-1]],[r['value'] for r in snap['equity'][:-1]])
            self.assertEqual(trades[-1]['reason'],'sample_end'); self.assertEqual(len(snap['positions']),1)
            self.assertAlmostEqual(snap['bots'][0]['equity']-m['ending_equity'],snap['positions'][0]['qty']*.1)
    def test_discovery_prefix_and_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); path=root/'panel.csv'; start,end='2019-01-01','2021-12-31'
            dates=xc.get_calendar('XNYS',start='2018-12-01',end='2022-02-01').sessions_in_range(start,end).date
            rng=np.random.default_rng(1); rows=[]
            for s in UNIVERSE:
                values=100*np.exp(np.cumsum(rng.normal(0,.01,len(dates))))
                rows.extend((d,s,v,v*1.01,v*.99,v,1000) for d,v in zip(dates,values))
            pd.DataFrame(rows,columns=['date','symbol','open','high','low','close','volume']).to_csv(path,index=False)
            meta=dict(source='alpaca',source_meta=dict(start=start,end=end,feed='sip',adjustment='all'),sha256=sha(path.read_bytes()),audit=audit(path,start,end),batch='fixture')
            Path(str(path)+'.metadata.json').write_text(json.dumps(meta)); stop=int(.8*len(dates))
            from paired_discovery import compare, PARENT, CHALLENGER
            pair = compare(path, root/'pair')
            dashboard = (root/'pair'/'research_results.html').read_text(encoding='utf-8')
            embedded = dashboard.split('type="application/json">', 1)[1].split('</script>', 1)[0]
            self.assertEqual(json.loads(embedded), pair)
            self.assertEqual(len(pair['folds']), 6)
            self.assertEqual(pair['holdout_sessions'], len(dates)-stop)
            self.assertEqual(max(row['end'] for row in pair['folds']), str(dates[stop-1]))
            self.assertFalse(pair['decision']['paper_promotion'])
            self.assertEqual(pair['data_kind'], 'synthetic')
            for cost, buckets in pair['period_diagnostics'].items():
                grouped = sum(bucket['sessions'] for bucket in buckets.values())
                self.assertEqual(grouped, stop-int(.35*len(dates)))
                import math
                for strategy in ('parent', 'challenger', 'SPY'):
                    expected = math.prod(1+row[strategy]['return_pct']/100 for row in pair['folds'] if row['bps']==int(cost))
                    self.assertAlmostEqual(math.prod(b['growth'][strategy] for b in buckets.values()), expected)
            self.assertEqual(pair['challenger_parent_id'], PARENT.id)
            self.assertNotEqual(CHALLENGER.id, PARENT.id)
            import research_discovery as rd
            original=rd.features
            def checked(p): self.assertEqual(len(p['close']),stop); return original(p)
            with patch.object(rd,'features',side_effect=checked):
                manifest=discovery(path,root/'run',fixture=True)
            self.assertEqual(manifest['status'],'discovery_complete'); self.assertFalse(manifest['holdout_evaluated']); self.assertEqual(len(pd.read_csv(root/'run'/'folds.csv')),294)
            daily=pd.read_csv(root/'run'/'daily_returns.csv'); weights=pd.read_csv(root/'run'/'passive_weights.csv'); stats=pd.read_csv(root/'run'/'statistics.csv')
            self.assertEqual(len(stats),864); self.assertEqual(set(stats.hypotheses),{288}); self.assertEqual(daily.id.nunique(),96)
            self.assertEqual(len(weights),288); self.assertTrue((weights.cal_end<weights.evaluation_start).all()); self.assertTrue(weights.weight.between(0,1).all())
            self.assertTrue((stats.p_holm>=stats.p_raw-1e-12).all()); self.assertTrue((daily.date<=str(dates[stop-1])).all())
            for file,h in manifest['output_hashes'].items(): self.assertEqual(sha((root/'run'/file).read_bytes()),h)
            with self.assertRaises(FileExistsError): discovery(path,root/'run',fixture=True)
            path.write_bytes(path.read_bytes()+b'\n')
            with self.assertRaises(ValueError): discovery(path,root/'tampered',fixture=True)
            self.assertFalse((root/'tampered').exists())

if __name__=='__main__': unittest.main()
