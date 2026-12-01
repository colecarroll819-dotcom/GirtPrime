"""Single-worker, virtual-only scheduling tick. No network or broker calls.
An external scheduler may call tick after explicit operational review. Never catches
up, never resets a stop. The managed ledger is authoritative after a process crash.
"""
import argparse
from contextlib import closing
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import exchange_calendars as xc
from forward_commit import prepare, schedule, read_commitment, validate
from paper_engine import PaperEngine, digest
from session_contract import artifact_from, run, verify_session
from supervisor import Supervisor, calendar_due, ledger_check, open_read, stamp, utcnow


def following(day):
    d=datetime.fromisoformat(day).date()
    cal=xc.get_calendar('XNYS',start=str(d-timedelta(days=14)),end=str(d+timedelta(days=30)))
    if not cal.is_session(day): raise ValueError('Invalid session')
    return str(cal.next_session(day).date())


def publish(path, payload):
    path=Path(path)
    with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,delete=False) as f:
        tmp=Path(f.name); json.dump(payload,f,sort_keys=True,allow_nan=False); f.flush(); os.fsync(f.fileno())
    try: os.replace(tmp,path)
    finally: tmp.unlink(missing_ok=True)


def inspect(ledger):
    with closing(open_read(ledger)) as db:
        db.execute('BEGIN'); artifact=artifact_from(db); last,_,_=ledger_check(db)
        if artifact['mode']!='PREOPEN_VIRTUAL_ONLY': raise ValueError('Forward cohort required')
        stopped=db.execute('SELECT stopped FROM supervisor_state WHERE id=1').fetchone()[0]
        if last:
            row=db.execute('SELECT * FROM session_inputs WHERE day=?',(last,)).fetchone()
            p=json.loads(row['provenance']); inputs=json.loads(row['inputs'])
            previous=db.execute('SELECT MAX(day) FROM sessions WHERE day<?',(last,)).fetchone()[0]
            verify_session(db,last,previous,inputs['bars'],inputs['signals'],p)
            if digest([previous,inputs['bars'],inputs['signals'],p])!=db.execute('SELECT fingerprint FROM sessions WHERE day=?',(last,)).fetchone()[0]:
                raise ValueError('Latest session fingerprint mismatch')
        nextday=following(last) if last else artifact['first_session']
        committed=db.execute('SELECT 1 FROM preopen_commitments WHERE day=?',(nextday,)).fetchone() is not None
        if committed: validate(read_commitment(db,nextday),artifact,nextday,last)
        return artifact,last,nextday,committed,bool(stopped)


def choose(ledger, now):
    artifact,last,nextday,committed,stopped=inspect(ledger)
    prior,ready,opening=schedule(nextday); due,_=calendar_due(now)
    if stopped: return artifact,'STOPPED',nextday,None
    if due>nextday: return artifact,'MISSED_SESSION',nextday,None
    if now>=opening and not committed: return artifact,'MISSED_COMMITMENT',nextday,None
    if due==nextday:
        # Once the next session opens, the previous session cannot be processed late.
        _,_,next_open=schedule(following(nextday))
        if now>=next_open: return artifact,'MISSED_SESSION',nextday,None
        return artifact,'EXECUTE',nextday,nextday
    if committed: return artifact,'WAIT_CLOSE',nextday,None
    if now<ready: return artifact,'WAIT_PREPARATION',nextday,None
    if due!=prior: return artifact,'MISSED_SESSION',nextday,None
    return artifact,'PREPARE',nextday,prior


def tick(ledger, collections, runtime, *, now=None):
    """Run at most one virtual transition. Folder layout: collections/YYYY-MM-DD/.
    Lock is process-scoped SQLite transaction; a crash releases it. Heartbeat is
    a replace-atomic diagnostic (not a trade authorization). No auto-retry/reset.
    """
    ledger=Path(ledger).resolve(); runtime=Path(runtime).resolve(); collections=Path(collections).resolve()
    if not ledger.is_file(): raise FileNotFoundError('Initialize forward ledger first')
    runtime.mkdir(parents=True,exist_ok=True); lock=runtime/'worker.sqlite'; heart=runtime/'heartbeat.json'
    if lock==ledger or heart==ledger: raise ValueError('Runtime and ledger must be separate')
    clock=lambda: now if now is not None else utcnow()
    with closing(sqlite3.connect(lock,timeout=0)) as db:
        try: db.execute('BEGIN IMMEDIATE')
        except sqlite3.OperationalError as exc:
            if 'locked' not in str(exc).lower(): raise
            return dict(status='BUSY',live_eligible=False)
        with db:
            db.execute('CREATE TABLE IF NOT EXISTS binding(id INTEGER PRIMARY KEY CHECK(id=1),ledger TEXT NOT NULL,artifact TEXT NOT NULL,last_clock TEXT NOT NULL)')
            at=stamp(clock()); binding=db.execute('SELECT ledger,artifact,last_clock FROM binding WHERE id=1').fetchone()
            # A wrong runtime directory must not change an unrelated ledger.
            if binding and binding[0]!=str(ledger): raise ValueError('Worker bound to another ledger')
            try:
                artifact,action,session,folder=choose(ledger,clock()); identity=digest(artifact)
            except Exception:
                if binding: Supervisor(PaperEngine(ledger)).change(True,'integrity_failed')
                publish(heart,dict(status='INTEGRITY_FAILED',at=at,live_eligible=False)); raise RuntimeError('Worker inspection failed') from None
            if binding and binding[1]!=identity: raise ValueError('Worker artifact changed')
            if binding and datetime.fromisoformat(at)<datetime.fromisoformat(binding[2]): action='CLOCK_REGRESSION'
            if not binding: db.execute('INSERT INTO binding VALUES(1,?,?,?)',(str(ledger),identity,at))
            report=dict(status=action,session=session,at=at,artifact_hash=identity,live_eligible=False)
            if action in ('MISSED_SESSION','MISSED_COMMITMENT','CLOCK_REGRESSION'):
                Supervisor(PaperEngine(ledger)).change(True,'cycle_failed')
            elif action in ('PREPARE','EXECUTE'):
                source=collections/folder
                if not (source/'receipt.json').is_file(): report['status']='WAIT_COLLECTION'
                else:
                    # A failed or partially published collection is not a valid cycle input.
                    try: ready=json.loads((source/'receipt.json').read_bytes()).get('status')=='collected_not_qualified'
                    except (OSError,ValueError,AttributeError): ready=False
                    if not ready: report['status']='WAIT_COLLECTION'
                    else:
                        publish(heart,dict(report,status='RUNNING',stage=action))
                        try:
                            changed=(prepare if action=='PREPARE' else run)(ledger,source,now=now)
                            report['status']=('PREPARED' if action=='PREPARE' else 'EXECUTED') if changed else 'IDENTICAL_RETRY'
                        except Exception:
                            # Confirm a stop is persisted, even if the underlying call failed before latching.
                            try: Supervisor(PaperEngine(ledger)).change(True,'cycle_failed')
                            except Exception:
                                publish(heart,dict(report,status='STOP_PERSISTENCE_FAILED')); raise RuntimeError('Worker stop persistence failed') from None
                            report['status']='CYCLE_FAILED'
            end=stamp(clock()); report['finished_at']=end
            db.execute('UPDATE binding SET last_clock=? WHERE id=1',(max(at,end,binding[2] if binding else at),))
            publish(heart,report)
            return report


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--ledger',required=True); p.add_argument('--collections',required=True); p.add_argument('--runtime',required=True); p.add_argument('--confirm',required=True); a=p.parse_args()
    if a.confirm!='REVIEWED VIRTUAL ONLY': p.error('Explicit virtual-only confirmation required')
    r=tick(a.ledger,a.collections,a.runtime); print(json.dumps(r,indent=2)); return int(r['status'] in ('STOPPED','MISSED_SESSION','MISSED_COMMITMENT','CLOCK_REGRESSION','CYCLE_FAILED'))

if __name__=='__main__': raise SystemExit(main())
