"""Demonstrate the supervisor with synthetic daily bars and an explicit stop."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
from lab import UNIVERSE
from paper_engine import PaperEngine
from supervisor import Supervisor, diagnose
from operator_dashboard import render


def run(out):
    out=Path(out); out.mkdir(parents=True,exist_ok=False)
    ledger=out/'virtual.sqlite'; engine=PaperEngine(ledger)
    cfg=dict(stop=.04,target=.08,risk=.01,bps=10,max_age=20)
    engine.register('synthetic-momentum',cfg); engine.register('synthetic-cash',cfg)
    sup=Supervisor(engine); now=datetime(2026,11,27,19,tzinfo=timezone.utc)
    sup.cycle('2026-11-27',None,{s:[100,101,99,100] for s in UNIVERSE},
              {'synthetic-momentum':{'SPY':1},'synthetic-cash':{}},'2026-11-25',now=now)
    sup.stop()
    r=diagnose(ledger,now=now); r['demo_label']='SYNTHETIC FIXTURE · OPERATOR STOP INJECTED'
    (out/'health.json').write_text(json.dumps(r,indent=2),encoding='utf-8')
    (out/'operator.html').write_text(render(r),encoding='utf-8')
    print(f'Offline demo report: {out / "operator.html"}')
    return r

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--out',required=True); run(p.parse_args().out)
