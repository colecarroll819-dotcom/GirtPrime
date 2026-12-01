"""Versioned, supervised, offline-only forward virtual-session contract.
Local consistency checks, not cryptographic authentication of vendor data.
"""
import argparse
from contextlib import closing
from dataclasses import asdict
from datetime import date
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import platform
import tempfile
import math
import numpy as np
from audit_panel import audit
from lab import Config, FIELDS, UNIVERSE, configs, load, scores
from paper_engine import PaperEngine, canonical, digest
from supervisor import Supervisor, calendar_due, utcnow

SCHEMA = 2
FILES = ('lab.py','execution_kernel.py','paper_engine.py','supervisor.py','audit_panel.py','session_contract.py','forward_commit.py')
PACKAGES = ('numpy','pandas','scikit-learn','exchange-calendars','tzdata')


def sha(payload): return hashlib.sha256(payload).hexdigest()


def runtime():
    root=Path(__file__).resolve().parent
    return dict(python=platform.python_version(),packages={p:version(p) for p in PACKAGES},
                files={name:sha((root/name).read_bytes()) for name in FILES})


def strategy_artifact(first_session, ids=None, *, preopen=False):
    """Freeze rule-only controls; no candidate qualification or ML retraining."""
    if date.fromisoformat(first_session).isoformat()!=first_session: raise ValueError('Invalid first session')
    available={c.id:c for c in configs() if not c.ml}
    requested=sorted(available if ids is None else ids)
    if not requested or len(set(requested))!=len(requested) or set(requested)-set(available):
        raise ValueError('Only unique baseline rule-only configurations supported')
    return dict(schema=SCHEMA,mode='PREOPEN_VIRTUAL_ONLY' if preopen else 'RETROSPECTIVE_VIRTUAL_ONLY',first_session=first_session,
                capital=1000.,bps=10.,strategies={i:asdict(available[i]) for i in requested},
                runtime=runtime(),live_eligible=False)


def settings(c, artifact):
    return {**c,'bps':artifact['bps'],'max_age':max(3,min(20,c['lookback']))}


def initialize(path, artifact, *, now=None):
    """New empty managed cohort; no upgrade of an existing ledger."""
    preopen=artifact['mode']=='PREOPEN_VIRTUAL_ONLY'
    if preopen:
        from forward_commit import preparation_window
        due,_,_=preparation_window(now or utcnow())
    else:
        due,_=calendar_due(now or utcnow())
    expected=strategy_artifact(due,artifact['strategies'],preopen=preopen)
    if artifact!=expected: raise ValueError('Invalid artifact or first session is not currently due')
    path=Path(path)
    # Exclusive creation avoids silently attaching to an existing ledger.
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('xb'): pass
    engine=PaperEngine(path)
    sup=Supervisor(engine)
    with closing(engine.connect()) as db, db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('CREATE TABLE managed_cohort(id INTEGER PRIMARY KEY CHECK(id=1), artifact TEXT NOT NULL, hash TEXT NOT NULL)')
        db.execute('CREATE TABLE session_inputs(day TEXT PRIMARY KEY REFERENCES sessions(day), hash TEXT NOT NULL, provenance TEXT NOT NULL, inputs TEXT NOT NULL)')
        if preopen:
            db.execute('CREATE TABLE preopen_commitments(day TEXT PRIMARY KEY, hash TEXT NOT NULL, payload TEXT NOT NULL)')
        db.execute('INSERT INTO managed_cohort VALUES(1,?,?)',(canonical(artifact),digest(artifact)))
        for name,c in artifact['strategies'].items():
            capital=artifact['capital']
            db.execute('INSERT INTO bots VALUES(?,?,?,?,?,?,0)',(name,canonical(settings(c,artifact)),capital,capital,capital,capital))
    return sup


def read_collection(folder,due):
    """Read each file exactly once and validate those same bytes, not mutable paths."""
    folder=Path(folder)
    raw=(folder/'receipt.json').read_bytes(); receipt=json.loads(raw)
    if receipt.get('status')!='collected_not_qualified' or receipt.get('live_eligible') is not False or receipt.get('end')!=due:
        raise ValueError('Incomplete or stale collection')
    market=receipt['market_manifest']; macro=receipt['macro_manifest']; source=market['source_meta']
    if (market['source']!='alpaca' or source['feed']!='sip' or source['adjustment']!='all'
        or source['end']!=due or source['start']!=receipt['start'] or not market['audit']['passed']
        or market['batch']!=macro['market_batch'] or receipt['batches']['alpaca']!=market['batch']):
        raise ValueError('Unexpected market provenance')
    payloads={}
    for filename,meta in [('market_data.csv',market),('macro_features.csv',macro)]:
        data=(folder/filename).read_bytes(); payloads[filename]=data
        if sha(data)!=meta['sha256'] or json.loads((folder/(filename+'.metadata.json')).read_bytes())!=meta:
            raise ValueError('Snapshot hash or metadata mismatch')
    coverage=receipt['macro_coverage_after_warmup']
    if not isinstance(coverage,(int,float)) or not math.isfinite(coverage) or not 0<=coverage<=1: raise ValueError('Invalid coverage')
    with tempfile.TemporaryDirectory() as tmp:
        frozen=Path(tmp)/'market.csv'; frozen.write_bytes(payloads['market_data.csv'])
        report=audit(frozen,source['start'],due)
        if not report['passed']: raise ValueError('Independent market audit failed')
        dates,symbols,panel=load(frozen)
    if str(dates[-1])!=due: raise ValueError('Unexpected final session')
    return dates,symbols,panel,dict(receipt_sha256=sha(raw),market_sha256=market['sha256'],macro_sha256=macro['sha256'],market_batch=market['batch'],start=source['start'],end=due)


def prefix_hash(dates,symbols,panel,n):
    # Hash normalized float64 values (canonical little-endian) and ordered date/symbol keys.
    h=hashlib.sha256(canonical([list(map(str,dates[:n])),symbols,FIELDS]).encode())
    for field in FIELDS: h.update(np.ascontiguousarray(panel[field].iloc[:n].to_numpy(),dtype='<f8').tobytes())
    return h.hexdigest()


def derive_signals(artifact, symbols, history):
    signals={}; cache={}
    for name,c in artifact['strategies'].items():
        cfg=Config(**c); key=cfg.family,cfg.lookback
        if key not in cache: cache[key]=scores(history,cfg)[-1]
        signals[name]={s:float(v) for s,v in zip(symbols,cache[key]) if np.isfinite(v)}
    return signals


def build_inputs(artifact, folder, day, prior, previous, commitment=None):
    if runtime()!=artifact['runtime']: raise ValueError('Strategy runtime changed; new cohort review required')
    dates,symbols,panel,meta=read_collection(folder,day)
    if str(dates[-2])!=prior: raise ValueError('Wrong prior market session')
    # Exclude the execution-day bar physically from every signal calculation.
    history={k:v.iloc[:-1].copy() for k,v in panel.items()}
    signals=derive_signals(artifact,symbols,history) if commitment is None else commitment['signals']
    bars={s:[float(panel[f].iloc[-1,j]) for f in FIELDS[:4]] for j,s in enumerate(symbols)}
    provenance=dict(schema=SCHEMA,artifact_hash=digest(artifact),collection=meta,day=day,signal_asof=prior,
                    prefix_before=prefix_hash(dates,symbols,panel,len(dates)-1),
                    prefix_after=prefix_hash(dates,symbols,panel,len(dates)),
                    input_hash=digest([previous,bars,signals]))
    if commitment is not None: provenance['commitment_hash']=digest(commitment)
    return bars,signals,provenance


def artifact_from(db):
    row=db.execute('SELECT artifact,hash FROM managed_cohort WHERE id=1').fetchone()
    if not row: raise ValueError('Missing cohort artifact')
    artifact=json.loads(row['artifact'])
    if digest(artifact)!=row['hash'] or artifact!=strategy_artifact(artifact['first_session'],artifact['strategies'],preopen=artifact['mode']=='PREOPEN_VIRTUAL_ONLY'):
        raise ValueError('Artifact/runtime integrity failure')
    actual={b['id']:(b['config'],b['initial']) for b in db.execute('SELECT id,config,initial FROM bots')}
    expected={i:(canonical(settings(c,artifact)),artifact['capital']) for i,c in artifact['strategies'].items()}
    if actual!=expected: raise ValueError('Cohort configuration changed')
    return artifact


def verify_session(db,day,previous,bars,signals,p):
    """Called inside the same write transaction as fills and session commit."""
    artifact=artifact_from(db)
    if (p['schema']!=SCHEMA or p['artifact_hash']!=digest(artifact) or p['day']!=day
        or p['collection']['end']!=day or p['input_hash']!=digest([previous,bars,signals])):
        raise ValueError('Session input contract mismatch')
    if artifact['mode']=='PREOPEN_VIRTUAL_ONLY':
        from forward_commit import verify_commitment
        verify_commitment(db,artifact,day,previous,signals,p)
    if db.execute('SELECT COUNT(*) FROM sessions').fetchone()[0]!=db.execute('SELECT COUNT(*) FROM session_inputs').fetchone()[0]:
        raise ValueError('Session evidence missing')
    current=db.execute('SELECT hash,provenance,inputs FROM session_inputs WHERE day=?',(day,)).fetchone()
    if current and (current['hash']!=digest(p) or current['provenance']!=canonical(p) or current['inputs']!=canonical(dict(bars=bars,signals=signals))):
        raise ValueError('Conflicting replay or session evidence corrupted')
    if previous is None:
        if day!=artifact['first_session']: raise ValueError('Wrong initial session')
    else:
        row=db.execute('SELECT provenance,hash,inputs FROM session_inputs WHERE day=?',(previous,)).fetchone()
        if row is None: raise ValueError('Prior session evidence missing')
        prior=json.loads(row['provenance'])
        predecessor=db.execute('SELECT MAX(day) FROM sessions WHERE day<?',(previous,)).fetchone()[0]
        recorded=json.loads(row['inputs']); stored=db.execute('SELECT fingerprint FROM sessions WHERE day=?',(previous,)).fetchone()
        if (stored is None or digest([predecessor,recorded['bars'],recorded['signals'],prior])!=stored[0]
            or prior['input_hash']!=digest([predecessor,recorded['bars'],recorded['signals']])
            or digest(prior)!=row['hash'] or prior['prefix_after']!=p['prefix_before']
            or prior['collection']['start']!=p['collection']['start'] or previous!=p['signal_asof']):
            raise ValueError('Historical revision or session discontinuity; review required')


def run(path,folder,*,now=None):
    """One completed session. No automatic catchup, no network, no broker."""
    if not Path(path).is_file(): raise FileNotFoundError('Initialize a managed ledger first')
    sup=Supervisor(PaperEngine(path)); engine=sup.engine
    clock=lambda:now if now is not None else utcnow()
    try:
        due,prior=calendar_due(clock())
        with closing(engine.connect()) as db, db:
            db.execute('BEGIN'); artifact=artifact_from(db)
            days=[r[0] for r in db.execute('SELECT day FROM sessions ORDER BY day DESC LIMIT 2')]
        if days and days[0]==due: previous=days[1] if len(days)>1 else None
        else: previous=days[0] if days else None
        commitment=None
        if artifact['mode']=='PREOPEN_VIRTUAL_ONLY':
            from forward_commit import read_commitment, preparation_window
            # A finalized session may not be applied after the next opening.
            preparation_window(clock())
            with closing(engine.connect()) as db: commitment=read_commitment(db,due)
        bars,signals,p=build_inputs(artifact,folder,due,prior,previous,commitment)
        at=clock()
        if commitment is not None: preparation_window(at)
        return sup.cycle(due,previous,bars,signals,prior,now=at,provenance=p)
    except Exception:
        try: sup.change(True,'cycle_failed')
        except Exception: raise RuntimeError('Managed cycle failed; stop persistence unavailable') from None
        raise RuntimeError('Managed virtual cycle blocked; review local input, cohort and supervisor state') from None


def main():
    p=argparse.ArgumentParser(description=__doc__); sub=p.add_subparsers(dest='command',required=True)
    init=sub.add_parser('init'); init.add_argument('--ledger',required=True); init.add_argument('--confirm',required=True); init.add_argument('--retrospective',action='store_true')
    cycle=sub.add_parser('cycle'); cycle.add_argument('--ledger',required=True); cycle.add_argument('--collection',required=True)
    a=p.parse_args()
    if a.command=='init':
        if a.confirm!='REVIEWED VIRTUAL ONLY': p.error('Explicit reviewed virtual-only confirmation required')
        now=utcnow()
        if a.retrospective: due,_=calendar_due(now)
        else:
            from forward_commit import preparation_window
            due,_,_=preparation_window(now)
        artifact=strategy_artifact(due,preopen=not a.retrospective)
        initialize(a.ledger,artifact,now=now); print(json.dumps(dict(status='initialized',artifact_hash=digest(artifact),bots=len(artifact['strategies']),first_session=due)))
    else:
        print(json.dumps(dict(status='committed' if run(a.ledger,a.collection) else 'identical_replay',live_eligible=False)))

if __name__=='__main__': main()
