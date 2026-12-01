"""Bounded strategy evolution and causal market regimes. Synthetic only; no orders."""
import argparse
import hashlib
import itertools
import json
import random
from dataclasses import asdict, dataclass, replace
from pathlib import Path
import numpy as np
import pandas as pd
from lab import Config, benchmark, load, scores, simulate, synthetic
from reversion_lab import signal

FAMILIES = ('momentum', 'reversion', 'breakout', 'relative')
REGIMES = ('bullish', 'bearish', 'sideways', 'high_volatility')
LOOKBACKS = (10, 12, 15, 20, 30, 60)
PAIRS = ((.02, .04), (.03, .06), (.04, .08))


def regimes(close):
    """Label at completed close; high volatility takes precedence. No future bars."""
    vol = close.pct_change().rolling(20).std() * np.sqrt(252)
    cutoff = vol.shift(1).rolling(252, min_periods=126).quantile(.75)
    distance = close / close.rolling(100).mean() - 1
    trend = close.pct_change(20)
    valid = cutoff.notna() & distance.notna() & trend.notna()
    result = pd.Series('unknown', index=close.index)
    result.loc[valid] = 'sideways'
    result.loc[valid & (distance > .015) & (trend > 0)] = 'bullish'
    result.loc[valid & (distance < -.015) & (trend < 0)] = 'bearish'
    result.loc[valid & (vol > cutoff)] = 'high_volatility'
    return result


@dataclass(frozen=True)
class Genome:
    family: str
    indicator: str
    lookback: int
    stop: float
    target: float
    risk: float
    strict: bool
    market: bool
    regime: str

    @property
    def id(self):
        return hashlib.sha256(json.dumps(asdict(self), sort_keys=True).encode()).hexdigest()[:16]

    def config(self):
        return Config(self.family, self.lookback, self.stop, self.target, self.risk, False)


def space(family):
    indicators = ('z','rsi','atr') if family == 'reversion' else ('original',)
    for i,n,(s,t),r,g in itertools.product(indicators,LOOKBACKS,PAIRS,(.005,.01),('all',*REGIMES)):
        for strict,market in itertools.product((False,True),repeat=2) if family=='reversion' else [(False,False)]:
            yield Genome(family,i,n,s,t,r,strict,market,g)


def mutations(g):
    choices = {'lookback':LOOKBACKS, 'risk':(.005,.01), 'regime':('all',*REGIMES)}
    if g.family == 'reversion': choices.update(indicator=('z','rsi','atr'),strict=(False,True),market=(False,True))
    return [replace(g,**{k:v}) for k,values in choices.items() for v in values if getattr(g,k)!=v]+[replace(g,stop=s,target=t) for s,t in PAIRS if (s,t)!=(g.stop,g.target)]


def entry_scores(panel,g,labels):
    s=signal(panel,g.indicator,g.lookback,g.strict,g.market) if g.family=='reversion' else scores(panel,g.config())
    if g.regime!='all': s=np.where((labels==g.regime).to_numpy()[:,None],s,np.nan)
    return s


def evaluate(dates,symbols,panel,labels,g,a,b,bps=10):
    m,curve,trades=simulate(dates,symbols,panel,g.config(),entry_scores(panel,g,labels),a,b,bps=bps,keep=True)
    equity=np.array([1000.,*[e for _,e in curve]])
    daily=equity[1:]/equity[:-1]-1
    r=labels.iloc[a-1:b-1].to_numpy()
    attribution=[]
    for name in (*REGIMES,'unknown'):
        subset=daily[r==name]
        attribution.append(dict(regime=name,sessions=len(subset),mean_daily_bps=float(subset.mean()*10000) if len(subset) else None,
                                compounded_pct=float((np.prod(1+subset)-1)*100)))
    # Attribution is conditional daily mark-to-market return, not standalone tradable strategy P&L.
    return dict(id=g.id,**m,fitness=m['return_pct']-.5*m['max_dd_pct']),attribution


def select(rows, genomes, limit=6):
    # Research retention only, not qualification. A losing bot can be retained for comparison.
    chosen=[]; counts={}
    for row in sorted(rows,key=lambda x:(-x['fitness'],x['id'])):
        f=genomes[row['id']].family
        if row['halted'] or row['trades']<6 or counts.get(f,0)>=2: continue
        chosen.append(row['id']); counts[f]=counts.get(f,0)+1
        if len(chosen)>=limit: break
    return chosen


def evolve(dates,symbols,panel,seed,folds):
    rng=random.Random(seed); labels=regimes(panel['close'].SPY)
    genomes={}; lineage=[]; evaluations=[]; attribution=[]
    def add(g,gen,kind,parent=None):
        if g.id in genomes: return False
        genomes[g.id]=g; lineage.append(dict(id=g.id,generation=gen,kind=kind,parent=parent,**asdict(g))); return True
    def explore(f,gen):
        candidates=[g for g in space(f) if g.id not in genomes]
        if not candidates: raise ValueError('Search space exhausted')
        g=rng.choice(candidates); add(g,gen,'explore'); return g.id
    cohort=[]
    for f in FAMILIES:
        # Transparent original baselines plus broad explorations.
        for n in (10,20,60):
            g=Genome(f,'z' if f=='reversion' else 'original',n,.02,.04,.01,False,False,'all'); add(g,0,'baseline'); cohort.append(g.id)
        cohort.append(explore(f,0))
    retained=[]
    for gen,(a,b) in enumerate(folds):
        if gen:
            cohort=list(retained)
            for parent in retained:
                candidates=[g for g in mutations(genomes[parent]) if g.id not in genomes]
                if candidates:
                    g=rng.choice(candidates); add(g,gen,'mutation',parent); cohort.append(g.id)
            for f in FAMILIES: cohort.append(explore(f,gen))
        rows=[]
        for id in cohort:
            row,reg=evaluate(dates,symbols,panel,labels,genomes[id],a,b)
            row.update(generation=gen,start=str(dates[a]),end=str(dates[b-1])); rows.append(row)
            attribution.extend(dict(id=id,generation=gen,**r) for r in reg)
        retained=select(rows,genomes); evaluations.extend(dict(**row,retained=row['id'] in retained) for row in rows)
    return genomes,lineage,evaluations,attribution,retained


def run(out, seed=707):
    out=Path(out); out.mkdir(parents=True,exist_ok=False)
    path=out/'SYNTHETIC_data.csv'; synthetic(path,seed=seed,n=1500)
    dates,symbols,panel=load(path); folds=[(600,800),(800,1000),(1000,1200)]
    # Pass only discovery prefix into evolution. Holdout cannot influence candidates.
    prefix={k:v.iloc[:1200] for k,v in panel.items()}
    genomes,lineage,results,attribution,retained=evolve(dates[:1200],symbols,prefix,seed,folds)
    manifest=dict(data='SYNTHETIC ONLY',seed=seed,input_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),folds=folds,holdout=[1200,1500],frozen=[dict(id=i,**asdict(genomes[i])) for i in retained],live_eligible=False)
    (out/'frozen.json').write_text(json.dumps(manifest,indent=2))
    pd.DataFrame(lineage).to_csv(out/'lineage.csv',index=False)
    pd.DataFrame(results).to_csv(out/'generations.csv',index=False)
    pd.DataFrame(attribution).to_csv(out/'discovery_regimes.csv',index=False)
    labels=regimes(panel['close'].SPY); hold=[]; attr=[]
    for id in retained:
        for cost in (10,20,30):
            row,reg=evaluate(dates,symbols,panel,labels,genomes[id],1200,1500,cost)
            hold.append(dict(**row,bps=cost)); attr.extend(dict(id=id,bps=cost,**r) for r in reg)
    for cost in (10,20,30):
        m,_=benchmark(panel,1200,1500,1000,cost); hold.append(dict(id='SPY',bps=cost,**m))
        hold.append(dict(id='cash',bps=cost,return_pct=0.,sharpe=0.,max_dd_pct=0.,trades=0,ending_equity=1000.))
    pd.DataFrame(hold).to_csv(out/'holdout.csv',index=False)
    pd.DataFrame(attr,columns=['id','bps','regime','sessions','mean_daily_bps','compounded_pct']).to_csv(out/'holdout_regimes.csv',index=False)
    counts=labels.iloc[1199:1499].value_counts().to_dict(); print(json.dumps(dict(unique=len(genomes),evaluations=len(results),finalists=retained,holdout_regimes=counts),indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__); parser.add_argument('--out',required=True); parser.add_argument('--seed',type=int,default=707); a=parser.parse_args(); run(a.out,a.seed)
