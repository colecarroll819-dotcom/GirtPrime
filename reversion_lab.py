"""Synthetic challenger study; never submits orders."""
import argparse,itertools,json
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from lab import Config, FEATURES, features, load, ml_prob, simulate, synthetic, benchmark


def signal(p, method, n, strict, market):
    c=p['close']; trend=c>c.rolling(100).mean()
    if market: trend=trend & (c.SPY>c.SPY.rolling(100).mean()).to_numpy()[:,None]
    if method=='z':
        v=(c.rolling(n).mean()-c)/c.rolling(n).std(); threshold=2 if strict else 1.25
    elif method=='rsi':
        d=c.diff(); u=d.clip(lower=0).rolling(n).mean(); w=(-d.clip(upper=0)).rolling(n).mean()
        v=100-100*u/(u+w); threshold=75 if strict else 65
    elif method=='atr':
        prev=c.shift(); h=p['high']; l=p['low']; tr=np.maximum(h-l,np.maximum(abs(h-prev),abs(l-prev)))
        v=(c.shift(3)-c)/tr.rolling(n).mean(); threshold=2 if strict else 1.25
    else: raise ValueError(method)
    return v.where((v>threshold)&trend).to_numpy()


def gate(p,start,end,horizon):
    f=features(p); x=np.stack([f[k].to_numpy() for k in FEATURES],axis=2)
    o=p['open'].to_numpy(); y=np.full(o.shape,np.nan)
    y[:-(horizon+1)]=(o[horizon+1:]/o[1:-horizon]-1>.002).astype(float)
    cut=int(start*.8); boundary=cut-horizon-1
    tx=x[:boundary].reshape(-1,len(FEATURES)); ty=y[:boundary].ravel()
    mask=np.isfinite(tx).all(axis=1)&np.isfinite(ty)
    model=make_pipeline(StandardScaler(),LogisticRegression(C=.1,max_iter=500,random_state=0)).fit(tx[mask],ty[mask])
    def predict(a):
        flat=a.reshape(-1,len(FEATURES)); good=np.isfinite(flat).all(axis=1); pr=np.full(len(flat),np.nan)
        pr[good]=model.predict_proba(flat[good])[:,1]; return pr.reshape(a.shape[:2])
    # Cutoff frozen on pre-evaluation scores; no future labels across train boundary.
    cutoff=float(np.nanquantile(predict(x[cut:start-1]),.60))
    return predict(x[start-1:end-1]),cutoff


def filter_score(score,start,end,pr,cut):
    score=score.copy(); window=score[start-1:end-1]; raw=int(np.isfinite(window).sum())
    window[~(pr>=cut)]=np.nan
    return score,raw,int(np.isfinite(window).sum())


def run(out):
    out=Path(out); out.mkdir(parents=True,exist_ok=False); rows=[]; diagnostics=[]; benches=[]
    for seed in (101,202,303):
        path=out/f'seed_{seed}.csv'; synthetic(path,seed=seed,n=1500)
        dates,symbols,p=load(path); start,end=1200,1500
        one,q1=gate(p,start,end,1); five,q5=gate(p,start,end,5); legacy=ml_prob(p,features(p),start,end)[:end-start]
        for name,pr,cut in [('legacy_fixed',legacy,.5),('one_fixed',one,.5),('one_rank',one,q1),('five_rank',five,q5)]:
            diagnostics.append(dict(seed=seed,gate=name,cutoff=cut,p_min=float(np.nanmin(pr)),p_max=float(np.nanmax(pr)),pass_pct=float(np.mean(pr>=cut)*100)))
        for method,n,strict,market in itertools.product(('z','rsi','atr'),(10,20),(False,True),(False,True)):
            raw=signal(p,method,n,strict,market); cfg=Config('reversion',n,.02,.04,.01,False)
            for name,pr,cut in [('off',np.ones_like(one),0),('one_fixed',one,.5),('one_rank',one,q1),('five_rank',five,q5)]:
                score,a,b=filter_score(raw,start,end,pr,cut); m,_,_=simulate(dates,symbols,p,cfg,score,start,end,bps=10)
                rows.append(dict(seed=seed,method=method,lookback=n,strict=strict,market=market,gate=name,raw_signals=a,passed_signals=b,**m))
        b,_=benchmark(p,start,end,1000,10); benches.append(dict(seed=seed,**b))
    df=pd.DataFrame(rows); df.to_csv(out/'results.csv',index=False); pd.DataFrame(diagnostics).to_csv(out/'ml_diagnostics.csv',index=False); pd.DataFrame(benches).to_csv(out/'benchmarks.csv',index=False)
    summary=df.groupby(['method','lookback','strict','market','gate']).agg(mean_return=('return_pct','mean'),worst_return=('return_pct','min'),positive_paths=('return_pct',lambda x:int((x>0).sum())),trades=('trades','sum'),max_dd=('max_dd_pct','max'),halts=('halted','sum')).reset_index().sort_values('mean_return',ascending=False)
    summary.to_csv(out/'leaderboard.csv',index=False)
    (out/'manifest.json').write_text(json.dumps(dict(data='SYNTHETIC ONLY',seeds=[101,202,303],configurations=96,evaluation_sessions_per_path=300,live_eligible=False),indent=2))
    print(summary.head(10).to_string(index=False))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__); parser.add_argument('--out',required=True); run(parser.parse_args().out)
