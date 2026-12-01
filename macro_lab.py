"""Discovery-only macro overlays; all decisions use completed-close information.
No brokerage access, no automatic strategy promotion, no holdout reporting.
"""
import argparse, hashlib, json
from dataclasses import asdict
from pathlib import Path
import numpy as np
import pandas as pd
from lab import load, synthetic, simulate, benchmark, metrics
from audit_panel import audit
from evolution_lab import Genome, regimes, entry_scores

SERIES = {'VIXCLS': 7, 'T10Y2Y': 7, 'DFF': 10}
POLICIES = ('price_only', 'coverage_control', 'vix_guard', 'curve_guard', 'policy_guard', 'combined_guard')
COHORT = {
    'momentum30': Genome('momentum','original',30,.02,.04,.01,False,False,'all'),
    'rsi10': Genome('reversion','rsi',10,.02,.04,.01,False,True,'all'),
    'z20': Genome('reversion','z',20,.02,.04,.01,False,False,'all'),
    'breakout60': Genome('breakout','original',60,.03,.06,.01,False,False,'all'),
    'relative20': Genome('relative','original',20,.02,.04,.005,False,False,'all'),
}


def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def metadata(path):
    m=json.loads(Path(str(path)+'.metadata.json').read_text(encoding='utf-8'))
    if m.get('sha256')!=file_hash(path): raise ValueError('Input hash mismatch')
    return m


def inputs(market, macro):
    a,b=metadata(market),metadata(macro)
    if (a.get('source')!='alpaca' or a.get('source_meta',{}).get('feed')!='sip'
            or a['source_meta'].get('adjustment')!='all' or not (a.get('audit') or {}).get('passed')):
        raise ValueError('Audited Alpaca SIP all-adjusted panel required')
    if (a.get('batch')!=b.get('market_batch') or b.get('availability')!='through_previous_calendar_day'
            or not set(SERIES).issubset(b.get('series_batches',{}))):
        raise ValueError('Macro export does not match market batch or vintage contract')
    if not audit(market,a['source_meta']['start'],a['source_meta']['end'])['passed']:
        raise ValueError('Market re-audit failed')
    return a,b


def macro_states(frame, dates):
    """A row is available at its session close; macro data through previous calendar day.
    Rate change compares two as-known values, not today's vintage of past observations.
    Missing/stale features never enable any macro policy entry.
    """
    dates=pd.DatetimeIndex(pd.to_datetime(dates)); f=frame.copy()
    if not dates.is_unique or not dates.is_monotonic_increasing: raise ValueError('Invalid market dates')
    idx=pd.DatetimeIndex(pd.to_datetime(f.pop('date'),format='%Y-%m-%d',errors='raise'))
    if not idx.equals(dates): raise ValueError('Macro and market dates must match exactly in order')
    f.index=idx; out=pd.DataFrame(index=idx)
    for s,max_age in SERIES.items():
        value=pd.to_numeric(f[s+'_value'],errors='raise')
        observation=pd.to_datetime(f[s+'_observation'],format='%Y-%m-%d',errors='raise')
        vintage=pd.to_datetime(f[s+'_vintage'],format='%Y-%m-%d',errors='raise')
        age=pd.to_numeric(f[s+'_age_days'],errors='raise'); actual_age=(pd.Series(idx,index=idx)-observation).dt.days
        cutoff=pd.Series(idx-pd.Timedelta(days=1),index=idx)
        if (observation>cutoff).any() or (vintage>cutoff).any(): raise ValueError('Future observation or vintage')
        if (value.notna() & (~np.isfinite(value) | observation.isna() | vintage.isna() | age.isna() | (age!=actual_age))).any():
            raise ValueError('Invalid value or provenance')
        if s=='VIXCLS' and (value.dropna()<=0).any(): raise ValueError('Nonpositive VIX')
        out[s]=value.where((actual_age>=1)&(actual_age<=max_age))
    out['rate_delta_pp']=out.DFF-out.DFF.shift(63)
    out['covered']=out[['VIXCLS','T10Y2Y','DFF','rate_delta_pp']].notna().all(axis=1)
    out['volatility']=np.select([out.VIXCLS.isna(),out.VIXCLS>=25],['unknown','stress'],default='normal')
    out['curve']=np.select([out.T10Y2Y.isna(),out.T10Y2Y<0],['unknown','inverted'],default='noninverted')
    d=out.rate_delta_pp
    out['policy']=np.select([d.isna(),d>=.25,d<=-.25],['unknown','tightening','easing'],default='stable')
    return out


def policy_mask(states, policy):
    c=states.covered
    if policy=='price_only': return np.ones(len(c),dtype=bool)
    if policy=='coverage_control': return c.to_numpy()
    v=states.volatility=='normal'; y=states.curve=='noninverted'; p=states.policy!='tightening'
    filters={'vix_guard':v,'curve_guard':y,'policy_guard':p,'combined_guard':v&y&p}
    if policy not in filters: raise ValueError('Unknown policy')
    return (c&filters[policy]).to_numpy()


def demo_macro(dates, seed=2026):
    """Artificial features, independent of asset returns. Not economic observations."""
    rng=np.random.default_rng(seed); t=np.arange(len(dates)); d=pd.DatetimeIndex(dates)
    f=pd.DataFrame({'date':d.strftime('%Y-%m-%d')})
    for s,v in {'VIXCLS':22+9*np.sin(t/43)+rng.normal(0,1,len(t)),
                'T10Y2Y':.2+.9*np.sin(t/100), 'DFF':2+1.2*np.sin(t/145)}.items():
        f[s+'_value']=v; f[s+'_observation']=(d-pd.Timedelta(days=1)).strftime('%Y-%m-%d')
        f[s+'_vintage']=f[s+'_observation']; f[s+'_age_days']=1
    return f


def run(market,macro,out,demo=False):
    out=Path(out)
    if out.exists(): raise FileExistsError('Choose a new run directory')
    if not demo: a,b=inputs(market,macro)
    else: a,b={},{}
    dates,symbols,panel=load(market); n=len(dates); cuts=[int(n*x) for x in (.35,.50,.65,.80)]
    stop=cuts[-1]; folds=list(zip(cuts[:-1],cuts[1:])); all_macro=pd.read_csv(macro)
    # Exclude the final 20% from every feature calculation and simulation.
    if len(all_macro)!=n: raise ValueError('Incorrect macro row count')
    dates=dates[:stop]; panel={k:v.iloc[:stop] for k,v in panel.items()}; states=macro_states(all_macro.iloc[:stop],dates)
    market_labels=regimes(panel['close'].SPY)
    out.mkdir(parents=True,exist_ok=False)
    manifest=dict(mode='SYNTHETIC FIXTURE ONLY' if demo else 'DISCOVERY ONLY — NOT QUALIFICATION',market_hash=file_hash(market),macro_hash=file_hash(macro),market_batch=a.get('batch'),series_batches=b.get('series_batches'),folds=[[str(dates[i]),str(dates[j-1])] for i,j in folds],holdout_evaluated=False,live_eligible=False,policies=POLICIES,cohort={k:asdict(g) for k,g in COHORT.items()},costs=[10,30],thresholds=dict(vix=25,curve=0,policy_delta_pp=.25,policy_lookback=63,maximum_age_days=SERIES))
    (out/'manifest.json').write_text(json.dumps(manifest,indent=2))
    states.to_csv(out/'discovery_macro_states.csv',index_label='date')
    rows=[]; coverage=[]
    for k,(start,end) in enumerate(folds,1):
        window=states.iloc[start-1:end-1]; coverage.append(dict(fold=k,sessions=len(window),covered=int(window.covered.sum()),stress=int((window.volatility=='stress').sum()),inverted=int((window.curve=='inverted').sum()),tightening=int((window.policy=='tightening').sum())))
        for name,g in COHORT.items():
            raw=entry_scores(panel,g,market_labels)
            for policy in POLICIES:
                mask=policy_mask(states,policy); signal=np.where(mask[:,None],raw,np.nan)
                candidates=int(np.isfinite(signal[start-1:end-1]).sum())
                for cost in (10,30):
                    m,_,_=simulate(dates,symbols,panel,g.config(),signal,start,end,bps=cost)
                    rows.append(dict(fold=k,bot=name,policy=policy,bps=cost,entry_candidates=candidates,**m))
        for cost in (10,30):
            m,_=benchmark(panel,start,end,1000,cost); rows.append(dict(fold=k,bot='SPY',policy='benchmark',bps=cost,**m))
            rows.append(dict(fold=k,bot='cash',policy='benchmark',bps=cost,**metrics([1000.]*(end-start+1),[])))
    df=pd.DataFrame(rows); df.to_csv(out/'folds.csv',index=False); pd.DataFrame(coverage).to_csv(out/'coverage.csv',index=False)
    strategies=df[df.policy.isin(POLICIES)].copy(); control=strategies[strategies.policy=='coverage_control'].set_index(['fold','bot','bps']).return_pct
    strategies['delta_vs_coverage_pp']=[r.return_pct-control.loc[(r.fold,r.bot,r.bps)] for r in strategies.itertuples()]
    summary=strategies.groupby(['policy','bps']).agg(mean_return_pct=('return_pct','mean'),mean_delta_vs_coverage_pp=('delta_vs_coverage_pp','mean'),mean_drawdown_pct=('max_dd_pct','mean'),closed_trades=('trades','sum'),halts=('halted','sum')).reset_index()
    summary.to_csv(out/'summary.csv',index=False); print(summary.round(3).to_string(index=False)); return summary


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--market'); p.add_argument('--macro'); p.add_argument('--out',required=True); p.add_argument('--demo',action='store_true'); a=p.parse_args()
    if a.demo:
        if a.market or a.macro: p.error('Demo cannot use supplied data')
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            m=Path(tmp)/'synthetic.csv'; f=Path(tmp)/'synthetic_macro.csv'; synthetic(m,seed=401,n=1500); dates,_,_=load(m); demo_macro(dates).to_csv(f,index=False); run(m,f,a.out,True)
    elif a.market and a.macro: run(a.market,a.macro,a.out)
    else: p.error('Supply --market and --macro, or --demo')
