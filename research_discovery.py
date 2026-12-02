"""Audited, discovery-only baseline experiment. No broker, no holdout evaluation."""
import argparse
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import platform
import tempfile
import numpy as np
import pandas as pd
import sklearn
from audit_panel import audit
from lab import configs, features, load, scores, ml_prob, simulate, benchmark, metrics
from research_stats import daily_returns, passive_weight, matched_returns, analyze


def sha(data): return hashlib.sha256(data).hexdigest()


def publish(path, data):
    tmp=path.with_suffix('.tmp'); tmp.write_text(json.dumps(data,indent=2,allow_nan=False),encoding='utf-8'); tmp.replace(path)


def source_hash():
    root=Path(__file__).resolve().parent
    return {p.name:sha(p.read_bytes()) for p in sorted([*root.glob('*.py'),root/'requirements.txt'])}


def audited_development_panel(path):
    # Snapshot input bytes once, audit and parse the exact same copy.
    path=Path(path); payload=path.read_bytes(); h=sha(payload)
    meta=json.loads(Path(str(path)+'.metadata.json').read_text(encoding='utf-8'))
    source=meta.get('source_meta',{})
    if (meta.get('sha256')!=h or meta.get('source')!='alpaca' or not (meta.get('audit') or {}).get('passed')
        or source.get('feed')!='sip' or source.get('adjustment')!='all'):
        raise ValueError('Expected hashed, audited Alpaca SIP all-adjusted warehouse export')
    with tempfile.TemporaryDirectory() as scratch:
        frozen=Path(scratch)/'panel.csv'; frozen.write_bytes(payload)
        report=audit(frozen,source['start'],source['end'])
        if not report['passed']: raise ValueError('Independent calendar audit failed')
        dates,symbols,p=load(frozen)
    n=len(dates); cuts=[int(n*x) for x in (.35,.50,.65,.80)]; stop=cuts[-1]
    dates=dates[:stop]; p={k:v.iloc[:stop].copy() for k,v in p.items()}
    return dates, symbols, p, cuts, n-stop, h, meta, report


def discovery(path,out,*,fixture=False):
    out = Path(out)
    dates, symbols, p, cuts, withheld, h, meta, report = audited_development_panel(path)
    # All score/model evaluation receives only the discovery prefix.
    folds=list(zip(cuts[:-1],cuts[1:])); cs=configs(); bps=10; capital=1000.
    calibration=126
    if cuts[0]-calibration<120 or min(b-a for a,b in folds)<60:
        raise ValueError('Insufficient history for calibration and bootstrap')
    manifest=dict(status='running',mode='FIXTURE_ONLY' if fixture else 'UNVERIFIED_VENDOR_DISCOVERY',
                  market_sha256=h,market_batch=meta.get('batch'),audit=report,source_files=source_hash(),
                  python=platform.python_version(),packages={'numpy':np.__version__,'pandas':pd.__version__,'scikit-learn':sklearn.__version__},
                  folds=[[str(dates[a]),str(dates[b-1])] for a,b in folds],holdout_sessions=withheld,
                  holdout_evaluated=False,live_eligible=False,configs=[dict(id=c.id,**asdict(c)) for c in cs],
                  capital=capital,bps=bps,execution='shared_kernel_v1',statistics=dict(blocks=[5,10,20],draws=19999,seed=731,calibration=calibration,method='paired circular blocks, Holm across configs x controls',exploratory=True),selection='median Sharpe; 20 trades, <=10% drawdown, >=2 positive folds, no halts; one per family')
    out.mkdir(parents=True,exist_ok=False); publish(out/'manifest.json',manifest)
    try:
        ft=features(p); probs={(a,b):ml_prob(p,ft,a,b) for a,b in folds}; cache={}; rows=[]; ranks=[]; controls=[]; daily=[]; weights=[]
        # Calibration runs end before the discovery fold opens.
        cal_probs={a:ml_prob(p,ft,a-calibration,a) for a,b in folds}
        spy_curves={(a,b):benchmark(p,a,b,capital,bps)[1] for a,b in folds}
        cal_spy={a:daily_returns(np.r_[capital,benchmark(p,a-calibration,a,capital,bps)[1]]) for a,b in folds}
        for c in cs:
            key=c.family,c.lookback
            if key not in cache: cache[key]=scores(p,c)
            mm=[]
            for i,(a,b) in enumerate(folds,1):
                m,curve,_=simulate(dates,symbols,p,c,cache[key],a,b,probs[a,b],capital,bps,keep=True)
                _,cal_curve,_=simulate(dates,symbols,p,c,cache[key],a-calibration,a,cal_probs[a],capital,bps,keep=True)
                w=passive_weight(daily_returns([capital]+[v for _,v in cal_curve]),cal_spy[a])
                actual=daily_returns([capital]+[v for _,v in curve]); spy=daily_returns(np.r_[capital,spy_curves[a,b]])
                matched=matched_returns(spy_curves[a,b],capital,w)
                weights.append(dict(id=c.id,fold=i,weight=w,cal_start=str(dates[a-calibration]),cal_end=str(dates[a-1]),evaluation_start=str(dates[a]),strategy_vol=float(actual.std(ddof=1)*np.sqrt(252)),matched_vol=float(matched.std(ddof=1)*np.sqrt(252))))
                daily.extend(dict(id=c.id,fold=i,date=d,strategy=float(r),spy=float(s),matched=float(q),cash=0.) for (d,_),r,s,q in zip(curve,actual,spy,matched))
                mm.append(m); rows.append(dict(id=c.id,fold=i,**m))
            ranks.append(dict(id=c.id,family=c.family,median_sharpe=float(np.median([m['sharpe'] for m in mm])),
                              mean_return=float(np.mean([m['return_pct'] for m in mm])),worst_dd=max(m['max_dd_pct'] for m in mm),
                              trades=sum(m['trades'] for m in mm),positive=sum(m['return_pct']>0 for m in mm),halts=sum(m['halted'] for m in mm)))
        for i,(a,b) in enumerate(folds,1):
            m,_=benchmark(p,a,b,capital,bps); controls.append(dict(id='SPY',fold=i,**m))
            controls.append(dict(id='cash',fold=i,**metrics([capital]*(b-a+1),[])))
        rank=pd.DataFrame(ranks).sort_values(['median_sharpe','mean_return','id'],ascending=[False,False,True]); rank['screen']=((rank.trades>=20)&(rank.worst_dd<=10)&(rank.positive>=2)&(rank.halts==0)&(rank.median_sharpe>0))
        chosen=rank[rank.screen].drop_duplicates('family').id.tolist()
        pd.DataFrame(rows+controls).to_csv(out/'folds.csv',index=False); rank.to_csv(out/'rank.csv',index=False)
        frame=pd.DataFrame(daily); frame.to_csv(out/'daily_returns.csv',index=False)
        pd.DataFrame(weights).to_csv(out/'passive_weights.csv',index=False)
        stats=analyze(frame); stats.to_csv(out/'statistics.csv',index=False)
        publish(out/'candidates.json',dict(ids=chosen,holdout_evaluated=False,approved=False))
        manifest.update(status='discovery_complete',candidate_count=len(chosen),output_hashes={x:sha((out/x).read_bytes()) for x in ('folds.csv','rank.csv','candidates.json','daily_returns.csv','passive_weights.csv','statistics.csv')}); publish(out/'manifest.json',manifest)
    except Exception as exc:
        manifest.update(status='failed',error_type=type(exc).__name__); publish(out/'manifest.json',manifest); raise
    return manifest


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--market',required=True); p.add_argument('--out',required=True); a=p.parse_args()
    m=discovery(a.market,a.out); print(json.dumps({k:m[k] for k in ('status','candidate_count','holdout_evaluated','live_eligible')}))
