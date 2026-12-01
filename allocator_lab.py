"""Research-only sleeve allocation; synthetic NAV proxies, never places orders."""
import argparse
import hashlib
import json
from dataclasses import asdict
from pathlib import Path
import numpy as np
import pandas as pd
from evolution_lab import Genome, regimes, entry_scores
from lab import synthetic, load, simulate, benchmark, metrics

MODES = ('equal', 'risk', 'regime')
# Freeze a diverse cohort, rather than select from the new evaluation results.
COHORT = {
    'momentum30': Genome('momentum','original',30,.02,.04,.01,False,False,'bullish'),
    'momentum15': Genome('momentum','original',15,.02,.04,.005,False,False,'bullish'),
    'breakout60': Genome('breakout','original',60,.03,.06,.01,False,False,'all'),
    'breakout20': Genome('breakout','original',20,.02,.04,.005,False,False,'all'),
    'rsi10': Genome('reversion','rsi',10,.02,.04,.01,False,True,'all'),
    'z20': Genome('reversion','z',20,.02,.04,.01,False,False,'all'),
    'relative12': Genome('relative','original',12,.02,.04,.01,False,False,'all'),
    'relative20': Genome('relative','original',20,.02,.04,.005,False,False,'all'),
}
FAMILIES = {name:g.family for name,g in COHORT.items()}


def target(history, labels, current, families, mode, disabled=()):
    """Target at rebalance: 20% cash minimum, 25% sleeve / 40% family caps."""
    if mode not in MODES: raise ValueError('Unknown mode')
    h=history.tail(126); w=pd.Series(0.,index=h.columns)
    if len(h)<126 or not np.isfinite(h.to_numpy()).all() or set(h.columns)!=set(families):
        raise ValueError('Invalid history or universe')
    if not h.index.equals(labels.tail(len(h)).index): raise ValueError('Regime dates misaligned')
    active=[s for s in h if s not in disabled]
    if mode=='equal':
        for s in active:
            w[s]=min(.8/len(h.columns),.25,.40/sum(families[t]==families[s] for t in active))
        return w
    vol=h.std(ddof=1); mu=h.mean(); est=mu.copy()
    if mode=='regime':
        subset=h.loc[labels.tail(len(h))==current]
        # Shrink conditional estimate toward unconditional; ignore sparse labels.
        if len(subset)>=12:
            blend=len(subset)/(len(subset)+30)
            est=(1-blend)*mu+blend*subset.mean()
    score=est/vol.clip(lower=.0005)
    # Positive historical score only; cash is a valid result, not a forced allocation.
    candidates=sorted([s for s in active if vol[s]>.0001 and score[s]>0],key=lambda s:(-score[s],s))
    corr=h.corr(); chosen=[]
    for s in candidates:
        if not any(pd.isna(corr.loc[s,t]) or corr.loc[s,t]>.80 for t in chosen): chosen.append(s)
    if not chosen: return w
    strengths=score[chosen]; remaining=.8
    # Bounded proportional allocation; excess stays in cash when caps bind.
    for _ in range(len(chosen)+len(set(families.values()))+2):
        eligible=[s for s in chosen if .25-w[s]>1e-10 and .40-sum(w[t] for t in w.index if families[t]==families[s])>1e-10]
        if not eligible or remaining<1e-10: break
        proposed=remaining*strengths[eligible]/strengths[eligible].sum()
        inc=pd.Series({s:min(proposed[s],.25-w[s]) for s in eligible})
        for f in set(families.values()):
            members=[s for s in eligible if families[s]==f]
            room=.40-sum(w[t] for t in w.index if families[t]==f)
            if members and inc[members].sum()>room: inc[members]*=max(0,room)/inc[members].sum()
        w.loc[eligible]+=inc; remaining-=inc.sum()
    return w


def allocate(returns, labels, families, mode, start, bps=10):
    """Monthly NAV-transfer proxy at prior close; no executable asset orders.
    Returns are already net of modeled sleeve execution costs. Additional cost
    on gross sleeve transfers is a sensitivity assumption, not broker pricing.
    """
    if not (126<=start<len(returns) and 0<=bps<1000): raise ValueError('Invalid start/cost')
    if (not returns.index.equals(labels.index) or not returns.index.is_monotonic_increasing
            or not returns.index.is_unique or not np.isfinite(returns.to_numpy()).all()
            or (returns<=-1).any().any()): raise ValueError('Invalid return panel')
    if set(families)!=set(returns.columns) or mode not in MODES: raise ValueError('Invalid cohort/mode')
    nav=(1+returns).cumprod(); peaks=nav.cummax().clip(lower=1.)
    disabled=((nav/peaks)<=.90).cummax()
    v=pd.Series(0.,index=returns.columns); cash=1000.; peak=1000.; halted=False; logs=[]; reb=[]
    for t in range(start,len(returns)):
        day=returns.index[t]; equity=cash+v.sum(); turnover=fee=0.
        if t==start or day.month!=returns.index[t-1].month or (halted and v.sum()>0):
            w=pd.Series(0.,index=v.index) if halted else target(returns.iloc[:t],labels.iloc[:t],labels.iloc[t-1],families,mode,disabled.columns[disabled.iloc[t-1]].tolist())
            # Use pre-fee target for conservative gross transfer estimate; calculate holdings after fee.
            turnover=float((w*equity-v).abs().sum()/equity); fee=equity*turnover*bps/10000
            v=w*(equity-fee); cash=float((equity-fee)*(1-w.sum()))
            reb.append(dict(date=str(day),regime=labels.iloc[t-1],cash_weight=1-float(w.sum()),turnover=turnover,fee=fee,**w.to_dict()))
        v*=1+returns.iloc[t]; equity=float(cash+v.sum()); peak=max(peak,equity); halted=halted or equity<=peak*.90
        logs.append(dict(date=str(day),equity=equity,cash_weight=cash/equity,halted=halted,fee=fee))
    # Charge final sleeve unwind; no claim this replicates underlying orders.
    logs[-1]['equity']-=float(v.sum())*bps/10000; logs[-1]['fee']+=float(v.sum())*bps/10000
    logs[-1]['cash_weight']=1.; halted=halted or logs[-1]['equity']<=peak*.90; logs[-1]['halted']=halted
    m=metrics([1000.,*[r['equity'] for r in logs]],[])
    m.update(halted=halted,allocation_fees=sum(r['fee'] for r in logs),mean_cash_pct=100*np.mean([r['cash_weight'] for r in logs]),rebalance_count=len(reb))
    return m,logs,reb


def run(out):
    out=Path(out); out.mkdir(parents=True,exist_ok=False)
    summary=[]; curves=[]; weights=[]; manifest=dict(data='SYNTHETIC ONLY',seeds=[811,912,1013],cohort={k:asdict(g) for k,g in COHORT.items()},inputs={},evaluation=[1200,1500],live_eligible=False)
    (out/'manifest.json').write_text(json.dumps(manifest,indent=2))
    for seed in manifest['seeds']:
        path=out/f'seed_{seed}.csv'; synthetic(path,seed=seed,n=1500)
        dates,symbols,p=load(path); labels=regimes(p['close'].SPY)
        manifest['inputs'][str(seed)]=hashlib.sha256(path.read_bytes()).hexdigest()
        for cost in (10,30):
            cols={}
            for name,g in COHORT.items():
                _,curve,_=simulate(dates,symbols,p,g.config(),entry_scores(p,g,labels),600,1500,bps=cost,keep=True)
                eq=np.array([1000.,*[e for _,e in curve]]); cols[name]=eq[1:]/eq[:-1]-1
            index=pd.to_datetime(dates[600:]); returns=pd.DataFrame(cols,index=index); lab=pd.Series(labels.iloc[600:].to_numpy(),index=index)
            for mode in MODES:
                m,logs,reb=allocate(returns,lab,FAMILIES,mode,600,cost)
                summary.append(dict(seed=seed,bps=cost,mode=mode,**m)); curves.extend(dict(seed=seed,bps=cost,mode=mode,**r) for r in logs); weights.extend(dict(seed=seed,bps=cost,mode=mode,**r) for r in reb)
            m,eq=benchmark(p,1200,1500,1000,cost); summary.append(dict(seed=seed,bps=cost,mode='SPY',**m)); summary.append(dict(seed=seed,bps=cost,mode='cash',**metrics([1000.]*301,[])))
            for name in cols:
                eq=1000*np.r_[1.,np.cumprod(1+returns[name].iloc[600:])]; summary.append(dict(seed=seed,bps=cost,mode=name,**metrics(eq,[])))
    pd.DataFrame(summary).to_csv(out/'summary.csv',index=False); pd.DataFrame(curves).to_csv(out/'equity.csv',index=False); pd.DataFrame(weights).to_csv(out/'weights.csv',index=False)
    (out/'manifest.json').write_text(json.dumps(manifest,indent=2)); print(pd.DataFrame(summary).query('mode in ["equal","risk","regime","SPY","cash"]').groupby(['bps','mode'])[['return_pct','max_dd_pct','sharpe','mean_cash_pct']].mean().round(3).to_string())


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__); parser.add_argument('--out',required=True); run(parser.parse_args().out)
