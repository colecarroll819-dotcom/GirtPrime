"""Trading Lab: offline daily-bar strategy competition. Never submits orders."""
from __future__ import annotations
import argparse, hashlib, itertools, json, math, platform, sys
from dataclasses import dataclass, asdict
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
import sklearn

UNIVERSE = ('SPY','QQQ','IWM','DIA','XLF','XLK','XLE','XLV','XLI','XLP','XLU','XLY','XLB','TLT','GLD')
FIELDS = ['open','high','low','close','volume']
FEATURES = ['r5','r20','r60','vol20','distance','z','relative']

@dataclass(frozen=True)
class Config:
    family: str
    lookback: int
    stop: float
    target: float
    risk: float
    ml: bool
    @property
    def id(self):
        return f'{self.family}-L{self.lookback}-S{self.stop:g}-T{self.target:g}-R{self.risk:g}-ML{int(self.ml)}'

def configs():
    return [Config(f,l,s,t,r,m) for f,l,(s,t),r,m in itertools.product(
        ['momentum','reversion','breakout','relative'],[10,20,60],[(.02,.04),(.04,.08)],[.005,.01],[False,True])]

def load(path):
    df=pd.read_csv(path)
    needed={'date','symbol',*FIELDS}
    if not needed.issubset(df): raise ValueError(f'Missing columns: {needed-set(df)}')
    df=df[list(needed)].copy()
    df.date=pd.to_datetime(df.date,utc=True,errors='raise').dt.tz_convert('America/New_York').dt.date if df.date.astype(str).str.contains('T').any() else pd.to_datetime(df.date,errors='raise').dt.date
    df.symbol=df.symbol.astype(str).str.strip().str.upper()
    df[FIELDS]=df[FIELDS].apply(pd.to_numeric,errors='raise')
    if df.duplicated(['date','symbol']).any(): raise ValueError('Duplicate date/symbol')
    if not np.isfinite(df[FIELDS]).all().all() or (df[FIELDS[:4]]<=0).any().any() or (df.volume<0).any(): raise ValueError('Invalid price or volume')
    if ((df.high<df[['open','close','low']].max(axis=1))|(df.low>df[['open','close','high']].min(axis=1))).any(): raise ValueError('Inconsistent OHLC')
    symbols=sorted(df.symbol.unique()); dates=sorted(df.date.unique())
    if 'SPY' not in symbols or len(dates)<500: raise ValueError('Require SPY and at least 500 daily sessions (5+ years recommended)')
    if len(df)!=len(symbols)*len(dates): raise ValueError('Incomplete symbol/date panel: repair missing data, do not forward fill')
    if any(d.weekday()>=5 for d in dates): raise ValueError('Weekend daily bars detected')
    panel={f:df.pivot(index='date',columns='symbol',values=f).reindex(index=dates,columns=symbols) for f in FIELDS}
    return dates,symbols,panel

def synthetic(path, seed=47, n=1500):
    rng=np.random.default_rng(seed); dates=pd.bdate_range('2018-01-02',periods=n)
    market=rng.normal(.00018,.009,n)+.0005*np.sin(np.arange(n)/60)
    rows=[]
    for j,s in enumerate(UNIVERSE):
        ret=market*(.7+.6*rng.random())+rng.normal(0,.006,n)
        close=(70+8*j)*np.exp(np.cumsum(ret)); op=np.r_[close[0],close[:-1]]*np.exp(rng.normal(0,.003,n))
        high=np.maximum(op,close)*(1+rng.uniform(0,.009,n)); low=np.minimum(op,close)*(1-rng.uniform(0,.009,n))
        rows.extend(zip(dates.strftime('%Y-%m-%d'),[s]*n,op,high,low,close,rng.integers(100000,10000000,n)))
    pd.DataFrame(rows,columns=['date','symbol',*FIELDS]).to_csv(path,index=False)

def features(panel):
    c=panel['close']; r=c.pct_change(); spy=c['SPY'].pct_change(20)
    return {'r5':c.pct_change(5),'r20':c.pct_change(20),'r60':c.pct_change(60),
        'vol20':r.rolling(20).std(),'distance':c/c.rolling(50).mean()-1,
        'z':(c-c.rolling(20).mean())/c.rolling(20).std(),
        'relative':c.pct_change(20).sub(spy,axis=0)}

def ml_prob(panel, feat, start, end):
    # A signal on close t targets open t+1 to open t+2. Training rows
    # end at start-3, so every label is known before the evaluation begins.
    X=np.stack([feat[f].to_numpy() for f in FEATURES],axis=2)
    o=panel['open'].to_numpy(); y=np.full(o.shape,np.nan); y[:-2]=(o[2:]/o[1:-1]-1 > .002).astype(float)
    tx=X[:start-2].reshape(-1,len(FEATURES)); ty=y[:start-2].ravel(); mask=np.isfinite(tx).all(axis=1)&np.isfinite(ty)
    if mask.sum()<100 or len(np.unique(ty[mask]))<2: raise ValueError('Insufficient ML training data')
    model=make_pipeline(StandardScaler(),LogisticRegression(C=.1,max_iter=500,random_state=0))
    model.fit(tx[mask],ty[mask]); vals=X[start-1:end].reshape(-1,len(FEATURES)); valid=np.isfinite(vals).all(axis=1)
    p=np.zeros(len(vals)); p[valid]=model.predict_proba(vals[valid])[:,1]
    return p.reshape(end-start+1,-1)

def scores(panel, cfg):
    c=panel['close']; l=cfg.lookback; r=c.pct_change(l); ma=c.rolling(l).mean(); vol=c.rolling(l).std()
    trend=c>c.rolling(100).mean()
    if cfg.family=='momentum': score=r.where((r>0)&trend)
    elif cfg.family=='reversion':
        z=(c-ma)/vol; score=(-z).where((z<-1.25)&trend)
    elif cfg.family=='breakout':
        prev=panel['high'].rolling(l).max().shift(1); score=(c/prev-1).where((c>prev)&trend)
    elif cfg.family=='relative':
        rs=r.sub(r.SPY,axis=0); score=rs.where((rs>0)&(r>0)&trend)
    else: raise ValueError(cfg.family)
    return score.to_numpy()

def simulate(dates, symbols, p, cfg, score, start, end, prob=None, capital=1000., bps=10., keep=False):
    # All signals use prior close; fills occur at next open. Stop/target
    # intrabar ambiguity is resolved stop-first. No leverage or short selling.
    if not (0<=bps<1000 and capital>0 and 0<cfg.risk<=.01 and 0<cfg.stop<1 and cfg.target>0): raise ValueError('Invalid risk/cost')
    if not 1<=start<end<=len(dates): raise ValueError('Invalid simulation interval')
    from execution_kernel import State, advance
    arrays=[p[f].to_numpy() for f in FIELDS[:4]]
    settings=dict(stop=cfg.stop,target=cfg.target,risk=cfg.risk,bps=bps,max_age=max(3,min(20,cfg.lookback)))
    state=State(capital,capital,capital,False,{})
    trades=[]; curve=[]
    for t in range(start,end):
        sig=score[t-1].copy()
        if cfg.ml:
            if prob is None: raise ValueError('ML probabilities required')
            sig[~(prob[t-start]>=.50)]=np.nan
        signals={s:float(sig[j]) for j,s in enumerate(symbols) if np.isfinite(sig[j])}
        bars={s:[float(a[t,j]) for a in arrays] for j,s in enumerate(symbols)}
        state,fills=advance(state,settings,bars,signals,str(dates[t]),liquidate=t==end-1)
        for f in fills:
            if f['side']=='SELL':
                trades.append(dict(date=f['date'],symbol=f['symbol'],entry_date=f['entry_date'],entry=f['entry'],exit=f['price'],qty=f['qty'],pnl=f['pnl'],reason='drawdown_halt' if f['reason']=='halt' else f['reason']))
        curve.append((str(dates[t]),state.equity))
    m=metrics([capital]+[x[1] for x in curve],trades); m['halted']=state.halted
    return m,curve if keep else [],trades if keep else []

def metrics(equity,trades):
    e=np.array(equity); r=e[1:]/e[:-1]-1; sd=r.std(ddof=1) if len(r)>1 else 0
    gains=sum(max(t['pnl'],0) for t in trades); losses=-sum(min(t['pnl'],0) for t in trades)
    return {'return_pct':float((e[-1]/e[0]-1)*100),'sharpe':float(r.mean()/sd*np.sqrt(252)) if sd>1e-12 else 0.,
        'max_dd_pct':float((1-e/np.maximum.accumulate(e)).max()*100),'trades':len(trades),
        'profit_factor':float(gains/losses) if losses>0 else None,'ending_equity':float(e[-1])}

def buy_and_hold(opens,closes,start,end,capital,bps):
    """Buy at the first open, hold through the closes, sell at the last close."""
    cost=bps/10000; c=np.asarray(closes[start:end],dtype=float); entry=float(opens[start])*(1+cost)
    e=capital*c/entry; e[-1]*=1-cost
    return metrics([capital,*e],[]),e

def benchmark(panel,start,end,capital,bps):
    return buy_and_hold(panel['open'].SPY.to_numpy(),panel['close'].SPY.to_numpy(),start,end,capital,bps)

def run(path,out,capital=1000,bps=10,synthetic_data=False):
    if not synthetic_data:
        raise ValueError('Real-data holdout is locked. Use research_discovery.py; separate qualification review required.')
    out=Path(out); out.mkdir(parents=True,exist_ok=True)
    dates,symbols,p=load(path); n=len(dates); cuts=[int(n*x) for x in (.35,.50,.65,.80)]; hold=cuts[-1]
    folds=list(zip(cuts[:-1],cuts[1:])); ft=features(p)
    probs={(a,b):ml_prob(p,ft,a,b) for a,b in folds}; cs=configs(); rows=[]; foldrows=[]; score_cache={}
    for cfg in cs:
        key=(cfg.family,cfg.lookback)
        if key not in score_cache: score_cache[key]=scores(p,cfg)
        score=score_cache[key]; mm=[]
        for a,b in folds:
            m,_,_=simulate(dates,symbols,p,cfg,score,a,b,probs[a,b],capital,bps); mm.append(m); foldrows.append({'id':cfg.id,'start':str(dates[a]),'end':str(dates[b-1]),**m})
        rows.append({'id':cfg.id,**asdict(cfg),'validation_sharpe':float(np.median([m['sharpe'] for m in mm])),
            'validation_mean_return_pct':float(np.mean([m['return_pct'] for m in mm])),
            'validation_worst_dd_pct':max(m['max_dd_pct'] for m in mm),'validation_trades':sum(m['trades'] for m in mm),
            'positive_folds':sum(m['return_pct']>0 for m in mm),'halted_folds':sum(m['halted'] for m in mm)})
    rank=pd.DataFrame(rows).sort_values(['validation_sharpe','validation_mean_return_pct','id'],ascending=[False,False,True]); rank.to_csv(out/'validation.csv',index=False); pd.DataFrame(foldrows).to_csv(out/'validation_folds.csv',index=False)
    eligible=rank[(rank.validation_trades>=20)&(rank.validation_worst_dd_pct<=10)&(rank.positive_folds>=2)&(rank.halted_folds==0)&(rank.validation_sharpe>0)]
    # At most one per strategy family and four total, frozen before holdout.
    finalists=eligible.drop_duplicates('family').head(4); byid={c.id:c for c in cs}; frozen=list(finalists.id)
    (out/'frozen_candidates.json').write_text(json.dumps(frozen,indent=2))
    hp=ml_prob(p,ft,hold,n); curves=[]; holdrows=[]; fills=[]
    for id in frozen:
        cfg=byid[id]; score=score_cache[cfg.family,cfg.lookback]
        for friction in sorted({bps, max(2*bps,20),max(3*bps,30)}):
            m,curve,trades=simulate(dates,symbols,p,cfg,score,hold,n,hp,capital,friction,keep=True)
            holdrows.append({'id':id,'cost_bps_per_side':friction,**m})
            if friction==bps:
                curves.extend({'date':d,'id':id,'equity':e} for d,e in curve)
                fills.extend({'id':id,**t} for t in trades)
    for friction in sorted({bps,max(2*bps,20),max(3*bps,30)}):
        m,e=benchmark(p,hold,n,capital,friction); holdrows.append({'id':'SPY_buy_hold','cost_bps_per_side':friction,**m})
        if friction==bps: curves.extend({'date':str(d),'id':'SPY_buy_hold','equity':float(v)} for d,v in zip(dates[hold:],e))
    holdrows.append({'id':'cash','cost_bps_per_side':bps,**metrics([capital]*(n-hold+1),[])})
    curves.extend({'date':str(d),'id':'cash','equity':capital} for d in dates[hold:])
    holdframe=pd.DataFrame(holdrows); holdframe.to_csv(out/'holdout.csv',index=False);
    gates=[]
    for id in frozen:
        group=holdframe[holdframe.id==id]; base=group[group.cost_bps_per_side==bps].iloc[0]; bench=holdframe[(holdframe.id=='SPY_buy_hold')&(holdframe.cost_bps_per_side==bps)].iloc[0]
        checks={'positive_net_return':bool(base.return_pct>0),'sharpe_above_one':bool(base.sharpe>1),'profit_factor_above_1_5':bool(pd.notna(base.profit_factor) and base.profit_factor>1.5),'drawdown_below_10':bool(base.max_dd_pct<10),'at_least_30_trades':bool(base.trades>=30),'beats_spy_sharpe':bool(base.sharpe>bench.sharpe),'positive_under_cost_stress':bool((group.return_pct>0).all()),'no_halt_at_any_cost':bool(not group.halted.any())}
        gates.append({'id':id,**checks,'historical_screen_pass':all(checks.values()),'eligible_for_live':False})
    (out/'gates.json').write_text(json.dumps(gates,indent=2)); pd.DataFrame(curves).to_csv(out/'equity.csv',index=False)
    pd.DataFrame(fills,columns=['id','date','symbol','entry_date','entry','exit','qty','pnl','reason']).to_csv(out/'trades.csv',index=False)
    meta={'data_kind':'SYNTHETIC - NOT INVESTMENT EVIDENCE' if synthetic_data else 'USER-SUPPLIED - provenance not independently verified',
        'input_sha256':hashlib.sha256(Path(path).read_bytes()).hexdigest(),'symbols':symbols,'sessions':n,'capital':capital,'base_cost_bps_per_side':bps,
        'configurations':len(cs),'folds':[[str(dates[a]),str(dates[b-1])] for a,b in folds], 'holdout':[str(dates[hold]),str(dates[-1])],
        'frozen_candidates':frozen,'historical_screen_passes':sum(x['historical_screen_pass'] for x in gates),'live_orders_enabled':False,'versions':{'python':platform.python_version(),'numpy':np.__version__,'pandas':pd.__version__,'sklearn':sklearn.__version__}}
    (out/'manifest.json').write_text(json.dumps(meta,indent=2)); print(json.dumps(meta,indent=2)); return meta

if __name__=='__main__':
    ap=argparse.ArgumentParser(); ap.add_argument('--data'); ap.add_argument('--out',default='results'); ap.add_argument('--demo',action='store_true'); ap.add_argument('--capital',type=float,default=1000); ap.add_argument('--bps',type=float,default=10); args=ap.parse_args()
    if not args.demo or args.data: ap.error('Legacy runner is synthetic-only (--demo). Use research_discovery.py for audited real data.')
    if args.demo:
        Path(args.out).mkdir(parents=True,exist_ok=True); args.data=Path(args.out)/'SYNTHETIC_data.csv'; synthetic(args.data)
    run(args.data,args.out,args.capital,args.bps,args.demo)
