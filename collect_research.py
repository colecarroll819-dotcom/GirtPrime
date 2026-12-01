"""One-shot read-only collection of a frozen research snapshot.
No scheduler, no brokerage orders, no secrets in receipts. Full refresh, not incremental.
"""
import argparse, datetime as dt, json, os
from pathlib import Path
from lab import UNIVERSE
from warehouse import Warehouse, day
from warehouse_ingest import alpaca, fred, interval, SERIES as ALL_SERIES
from warehouse_features import build
from macro_lab import SERIES as CORE_SERIES, macro_states
import pandas as pd


def publish(path, value):
    tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps(value,indent=2),encoding='utf-8'); os.replace(tmp,path)


def collect(w,out,start,end,all_series=False,*,market_fetch=alpaca,macro_fetch=fred):
    interval(start,end)
    macro_start=(day(start)-dt.timedelta(days=366)).isoformat()
    out=Path(out); out.mkdir(parents=True,exist_ok=False)
    receipt=out/'receipt.json'; info=dict(status='in_progress',start=start,end=end,macro_start=macro_start,batches={},live_eligible=False)
    publish(receipt,info)
    stage='market'
    try:
        m=market_fetch(w,UNIVERSE,start,end,adjustment='all',feed='sip'); info['batches']['alpaca']=m; publish(receipt,info)
        stage='market_audit'; info['market_manifest']=w.bars_csv(m,out/'market_data.csv',require_full=True); publish(receipt,info)
        for s in (ALL_SERIES if all_series else CORE_SERIES):
            stage='fred_'+s; info['batches'][s]=macro_fetch(w,s,macro_start,end); publish(receipt,info)
        stage='macro_export'; info['macro_manifest']=build(w,m,[v for k,v in info['batches'].items() if k!='alpaca'],out/'macro_features.csv')
        stage='macro_preflight'; f=pd.read_csv(out/'macro_features.csv'); states=macro_states(f,f.date)
        info['macro_coverage_after_warmup']=float(states.covered.iloc[63:].mean()); info['status']='collected_not_qualified'; publish(receipt,info)
    except Exception as exc:
        info.update(status='failed',failed_stage=stage,error_type=type(exc).__name__); publish(receipt,info)
        # Suppress provider text in logs to avoid incidental credential leakage.
        raise RuntimeError(f'Collection failed at {stage} ({type(exc).__name__}); see receipt.') from None
    return info


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--db',default='warehouse/market.sqlite'); p.add_argument('--out',required=True); p.add_argument('--start',required=True); p.add_argument('--end',required=True); p.add_argument('--all-series',action='store_true'); a=p.parse_args()
    try:
        r=collect(Warehouse(a.db),a.out,a.start,a.end,a.all_series)
    except (RuntimeError,ValueError,OSError) as exc:
        p.exit(1,f'Collection not completed ({type(exc).__name__}); inspect local receipt if created.\n')
    print(json.dumps(dict(status=r['status'],market_sessions=r['market_manifest']['audit']['actual_sessions'],macro_coverage_after_warmup=r['macro_coverage_after_warmup'],receipt=str(Path(a.out)/'receipt.json')),indent=2))
