import datetime as dt
from decimal import Decimal as D
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import json
from raw_target import freeze,preview
from raw_accounting import RawLedger,digest
from warehouse import Warehouse
from test_raw_accounting import batch,fill,dividend

PRIOR='2026-11-25'; DAY='2026-11-27'; AFTER=dt.datetime(2026,11,27,19,tzinfo=dt.timezone.utc); BEFORE=dt.datetime(2026,11,25,22,tzinfo=dt.timezone.utc)

class Tests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); self.root=Path(t.name)
        self.raw=self.root/'raw.sqlite'; self.w=Warehouse(self.root/'warehouse.sqlite'); self.l=RawLedger(self.raw,'1000',['SPY','GLD']); self.base=dict(batch(PRIOR),marks={'SPY':'100','GLD':'100'}); self.l.apply(self.base)
    def make_commit(self,weights=None):
        evidence=dict(day=PRIOR,session_hash='x'*64,allocation={'a':'0.25'},sleeve_targets={'a':{'SPY':'0.25'}} if weights is None else weights)
        with patch('raw_target.sleeve_evidence',return_value=evidence): return freeze('virtual',self.raw,{'a':'.25'},now=BEFORE)
    def bars(self,opening='100',close='100',gld='100'):
        rows=[]; payload={'bars':{}}
        for s,o,c in [('SPY',opening,close),('GLD',gld,gld)]:
            high=max(D(o),D(c))+1; low=min(D(o),D(c))-1
            payload['bars'][s]=[dict(t=DAY+'T05:00:00Z',o=float(o),h=float(high),l=float(low),c=float(c),v=1000)]
            rows.append((s,DAY,float(o),float(high),float(low),float(c),1000.))
        return self.w.ingest('alpaca','bars',dict(symbols=['SPY','GLD'],start=DAY,end=DAY,adjustment='raw',feed='sip'),[json.dumps(payload).encode()],rows)
    def preview(self,c,bar,actions=(),payments=()): return preview(c,self.raw,self.w.path,bar,list(actions),list(payments),coverage='reviewed',now=AFTER)
    def test_hypothetical_fill_no_mutation(self):
        c=self.make_commit(); before=self.l.snapshot(); r=self.preview(c,self.bars()); self.assertEqual(r['phase'],'BUY'); f=r['hypothetical_fills'][0]; self.assertEqual(D(f['qty']),D('2.5')); self.assertEqual(D(f['fee']),D('.75')); self.assertEqual(D(r['hypothetical_ending_state']['settled']),D('749.25')); self.assertEqual(self.l.snapshot(),before); self.assertFalse(r['order_authorized'])
    def test_close_does_not_affect_open_fills(self):
        c=self.make_commit(); a=self.preview(c,self.bars(close='90')); b=self.preview(c,self.bars(close='110')); self.assertEqual(a['hypothetical_fills'],b['hypothetical_fills']); self.assertNotEqual(a['hypothetical_ending_state']['equity'],b['hypothetical_ending_state']['equity'])
    def test_tampered_and_late_commit(self):
        c=self.make_commit(); bar=self.bars(); c['payload']['cost_bps']='0'
        with self.assertRaises(ValueError): self.preview(c,bar)
        c['payload']['committed_at']=AFTER.isoformat(); c['sha256']=digest(c['payload'])
        with self.assertRaises(ValueError): self.preview(c,bar)
    def test_changed_raw_chain(self):
        c=self.make_commit(); self.l.apply(dict(batch(DAY),marks={'SPY':'100','GLD':'100'}))
        with self.assertRaises(ValueError): self.preview(c,self.bars())
    def test_sell_first_and_no_same_day_buy(self):
        # Separate reviewed ledger with initial SPY holdings.
        self.raw=self.root/'held.sqlite'; self.l=RawLedger(self.raw,'1000',['SPY','GLD']); self.l.apply(dict(self.base,fills=[fill('old','BUY','3')]))
        c=self.make_commit({'a':{'GLD':'0.25'}}); r=self.preview(c,self.bars()); self.assertEqual(r['phase'],'SELL'); self.assertEqual(len(r['hypothetical_fills']),1); self.assertEqual(r['hypothetical_fills'][0]['symbol'],'SPY'); self.assertEqual(D(r['hypothetical_ending_state']['settled']),700); self.assertEqual(D(r['hypothetical_ending_state']['unsettled']['2026-11-30']),D('299.1'))
    def test_open_breach_liquidates(self):
        self.raw=self.root/'held.sqlite'; self.l=RawLedger(self.raw,'1000',['SPY','GLD']); self.l.apply(dict(self.base,fills=[fill('old','BUY','5')]))
        c=self.make_commit(); r=self.preview(c,self.bars(opening='50',close='100')); self.assertTrue(r['halted_at_open']); self.assertEqual(r['phase'],'SELL'); self.assertFalse(r['hypothetical_ending_state']['positions'])
    def test_dividend_entitlement_not_spendable(self):
        self.raw=self.root/'held.sqlite'; self.l=RawLedger(self.raw,'1000',['SPY','GLD']); self.l.apply(dict(self.base,fills=[fill('old','BUY','2')]))
        c=self.make_commit(); a=dividend(DAY,'2026-11-30'); r=self.preview(c,self.bars(opening='98',close='98'),[a]); self.assertEqual(D(r['hypothetical_ending_state']['receivables']['div']['amount']),4)

class Integration(unittest.TestCase):
    def test_managed_cohort_to_raw_open_preview(self):
        import exchange_calendars as xc
        import pandas as pd
        from collect_research import collect
        from lab import UNIVERSE,configs
        from session_contract import initialize,strategy_artifact,run
        from forward_commit import prepare
        from raw_target import write_once
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); w=Warehouse(root/'market.sqlite'); start='2024-01-02'; previous='2026-11-24'
            def market(w,symbols,start,end,**kwargs):
                dates=xc.get_calendar('XNYS',start='2023-12-01',end='2026-12-31').sessions_in_range(start,end).date
                return w.ingest('alpaca','bars',dict(start=start,end=end,**kwargs),[b'fixture only'],[(s,str(d),100+i*.1,101+i*.1,99+i*.1,100+i*.1,1000) for s in symbols for i,d in enumerate(dates)])
            def macro(w,s,start,end):
                rows=[(s,d,d,'9999-12-31',20 if s=='VIXCLS' else 1.) for d in pd.date_range(start,end).strftime('%Y-%m-%d')]
                return w.ingest('fred','macro',dict(series=s),[s.encode()],rows)
            collect(w,root/'pre',start,previous,market_fetch=market,macro_fetch=macro)
            collect(w,root/'post',start,PRIOR,market_fetch=market,macro_fetch=macro)
            at=BEFORE-dt.timedelta(days=1); virtual=root/'virtual.sqlite'; ident=next(c.id for c in configs() if c.family=='momentum' and not c.ml)
            initialize(virtual,strategy_artifact(PRIOR,[ident],preopen=True),now=at)
            prepare(virtual,root/'pre',now=at); run(virtual,root/'post',now=BEFORE)
            raw=root/'raw.sqlite'; ledger=RawLedger(raw,'1000',UNIVERSE); ledger.apply(dict(batch(PRIOR),marks=dict.fromkeys(UNIVERSE,'100')))
            commit=freeze(virtual,raw,{ident:'.25'},now=BEFORE); self.assertTrue(commit['payload']['targets']['sleeve_targets'][ident]); write_once(root/'target.json',commit)
            with self.assertRaises(FileExistsError): write_once(root/'target.json',commit)
            payload={'bars':{s:[dict(t=DAY+'T05:00:00Z',o=100,h=101,l=99,c=100,v=1000)] for s in UNIVERSE}}
            rows=[(s,DAY,100.,101.,99.,100.,1000.) for s in UNIVERSE]; b=w.ingest('alpaca','bars',dict(symbols=UNIVERSE,start=DAY,end=DAY,adjustment='raw',feed='sip'),[json.dumps(payload).encode()],rows)
            result=preview(json.loads((root/'target.json').read_bytes()),raw,w.path,b,[],[],coverage='reviewed',now=AFTER)
            self.assertTrue(result['hypothetical_fills']); self.assertFalse(result['order_authorized']); self.assertEqual(ledger.snapshot()['state']['day'],PRIOR)

if __name__=='__main__': unittest.main()
