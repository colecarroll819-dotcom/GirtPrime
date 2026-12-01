"""Replay the original lab's 96 configurations into the persistent ledger.
Synthetic demonstration only; no broker access or deployment decisions.
"""
import argparse
from dataclasses import asdict
from pathlib import Path
import numpy as np
from lab import configs, synthetic, load, features, scores, ml_prob
from paper_engine import PaperEngine
from paper_dashboard import render


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out', required=True)
    p.add_argument('--sessions', type=int, default=90)
    a=p.parse_args()
    if not 2 <= a.sessions <= 500: p.error('sessions must be between 2 and 500')
    out=Path(a.out); out.mkdir(parents=True,exist_ok=False)
    source=out/'SYNTHETIC_data.csv'; synthetic(source,n=1500)
    dates,symbols,panel=load(source); end=len(dates); start=end-a.sessions
    engine=PaperEngine(out/'virtual.sqlite'); cs=configs()
    cached={(c.family,c.lookback):scores(panel,c) for c in cs if not c.ml and c.risk==.005 and c.stop==.02}
    probabilities=ml_prob(panel,features(panel),start,end)
    for c in cs:
        engine.register(c.id,{**asdict(c),'bps':10,'max_age':max(3,min(20,c.lookback))})
    engine.register('cash',dict(risk=.005,stop=.02,target=.04,bps=10,max_age=20))
    arrays=[panel[f].to_numpy() for f in ['open','high','low','close']]
    prev=None
    for t in range(start,end):
        bars={s:[float(a[t,j]) for a in arrays] for j,s in enumerate(symbols)}
        signals={'cash':{}}
        for c in cs:
            row=cached[c.family,c.lookback][t-1]
            signals[c.id]={s:float(row[j]) for j,s in enumerate(symbols)
                           if np.isfinite(row[j]) and (not c.ml or probabilities[t-start,j]>=.5)}
        day=str(dates[t]); engine.session(day,prev,bars,signals); prev=day
    snap=engine.snapshot(); (out/'dashboard.html').write_text(render(snap,'SYNTHETIC DEMO'),encoding='utf-8')
    print(f"{len(snap['bots'])} portfolios, {len(snap['sessions'])} sessions, {len(snap['fills'])} fills; synthetic data only.")


if __name__=='__main__': main()
