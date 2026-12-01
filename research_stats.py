"""Discovery-only paired block bootstrap and risk-matched passive controls.
No broker calls. Tests are exploratory; no automatic promotion.
"""
import numpy as np
import pandas as pd


def daily_returns(equity):
    e = np.asarray(equity, dtype=float)
    if e.ndim != 1 or len(e) < 2 or not np.isfinite(e).all() or (e <= 0).any():
        raise ValueError('Invalid equity path')
    return e[1:] / e[:-1] - 1


def passive_weight(strategy, spy):
    """Freeze a long-only SPY weight from an earlier calibration interval."""
    a, b = np.asarray(strategy, dtype=float), np.asarray(spy, dtype=float)
    if a.ndim != 1 or a.shape != b.shape or len(a) < 60 or not np.isfinite(a).all() or not np.isfinite(b).all():
        raise ValueError('Invalid calibration returns')
    sd = b.std(ddof=1)
    return float(np.clip(a.std(ddof=1) / sd, 0, 1)) if sd > 1e-12 else 0.


def matched_returns(spy_equity, capital, weight):
    """Buy-and-hold SPY sleeve plus zero-interest cash, no rebalancing."""
    if not np.isfinite(weight) or not 0 <= weight <= 1 or not np.isfinite(capital) or capital <= 0:
        raise ValueError('Invalid passive weight or capital')
    equity = capital * (1-weight) + weight * np.asarray(spy_equity, dtype=float)
    return daily_returns(np.r_[capital, equity])


def holm(p):
    p = np.asarray(p, dtype=float)
    if p.ndim != 1 or not len(p) or not np.isfinite(p).all() or ((p<0)|(p>1)).any():
        raise ValueError('Invalid p-values')
    order = np.argsort(p, kind='stable')
    adjusted = np.empty_like(p)
    adjusted[order] = np.minimum(1., np.maximum.accumulate(p[order] * np.arange(len(p),0,-1)))
    return adjusted


def block_inference(folds, *, block=10, draws=19999, seed=731):
    """Joint circular-block bootstrap within each fold, one-sided mean test.

    Each fold is T x K aligned daily *excess* returns. All columns share
    resampling indices. Use equal session weights across folds. Center at
    observed overall mean (boundary null), not zero raw returns. Approximate
    marginal CIs and Holm adjustment; not a formal White/SPA test.
    """
    fs = [np.asarray(f, dtype=float) for f in folds]
    if (not fs or type(block) is not int or block < 2 or type(draws) is not int or draws < 99
        or any(f.ndim != 2 or not f.shape[1] or len(f)<max(60,3*block) or not np.isfinite(f).all() for f in fs)
        or len({f.shape[1] for f in fs}) != 1):
        raise ValueError('Invalid aligned folds or bootstrap settings')
    n = sum(map(len,fs)); observed = sum(f.sum(axis=0) for f in fs)/n
    rng = np.random.default_rng(seed); boot = np.empty((draws,len(observed)))
    # Chunking avoids allocating a full draws x sessions x hypotheses tensor.
    for begin in range(0,draws,64):
        size=min(64,draws-begin); acc=np.zeros((size,len(observed)))
        for f in fs:
            starts=rng.integers(0,len(f),size=(size,(len(f)+block-1)//block))
            ix=((starts[:,:,None]+np.arange(block))%len(f)).reshape(size,-1)[:,:len(f)]
            acc+=f[ix].sum(axis=1)
        boot[begin:begin+size]=acc/n
    centered=boot-observed
    p=(1+(centered>=observed-1e-15).sum(axis=0))/(draws+1)
    # Zero variation has no empirical uncertainty estimate; fail closed.
    degenerate=boot.std(axis=0)<1e-12
    p[degenerate]=1.
    lo,hi=np.quantile(boot,[.025,.975],axis=0)
    return dict(mean=observed,ci_low=lo,ci_high=hi,p=p,holm=holm(p),degenerate=degenerate)


def analyze(daily, *, blocks=(5,10,20), draws=19999, seed=731):
    """All configuration x benchmark hypotheses corrected together per block.

    Expected columns: fold,date,id,strategy,spy,matched,cash (daily net returns).
    Reject missing/duplicate rows rather than silently changing the test family.
    """
    required={'fold','date','id','strategy','spy','matched','cash'}
    if not required<=set(daily) or daily.empty or daily.duplicated(['fold','date','id']).any():
        raise ValueError('Invalid daily return table')
    ids=sorted(daily.id.unique()); fs=[]; controls=('cash','spy','matched')
    if daily.groupby('date').fold.nunique().gt(1).any(): raise ValueError('Overlapping folds')
    for _,group in daily.groupby('fold',sort=True):
        tables={k:group.pivot(index='date',columns='id',values=k).sort_index().reindex(columns=ids) for k in ('strategy',*controls)}
        if any(not np.isfinite(x.to_numpy()).all() or (x<=-1).any().any() for x in tables.values()): raise ValueError('Incomplete or invalid returns')
        if any(not (tables[k].nunique(axis=1)==1).all() for k in ('cash','spy')) or (tables['cash']!=0).any().any(): raise ValueError('Inconsistent shared benchmark')
        fs.append(np.concatenate([(tables['strategy']-tables[k]).to_numpy() for k in controls],axis=1))
    rows=[]
    for block in blocks:
        stats=block_inference(fs,block=block,draws=draws,seed=seed+block)
        for j,(control,id) in enumerate((c,i) for c in controls for i in ids):
            rows.append(dict(id=id,benchmark=control,block=block,sessions=sum(map(len,fs)),hypotheses=len(ids)*len(controls),draws=draws,
                mean_daily_excess_bps=stats['mean'][j]*10000,ci_low_bps=stats['ci_low'][j]*10000,ci_high_bps=stats['ci_high'][j]*10000,
                p_raw=stats['p'][j],p_holm=stats['holm'][j],degenerate=bool(stats['degenerate'][j])))
    return pd.DataFrame(rows)
