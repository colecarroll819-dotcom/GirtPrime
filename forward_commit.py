"""Local two-phase pre-open commitments for virtual sessions; no broker access."""
import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import exchange_calendars as xc
from paper_engine import PaperEngine, canonical, digest
from supervisor import Supervisor, calendar_due, ledger_check, stamp, utcnow


def schedule(day):
    d=datetime.fromisoformat(day).date()
    cal=xc.get_calendar('XNYS',start=str(d-timedelta(days=30)),end=str(d+timedelta(days=10)))
    prior=cal.previous_session(day)
    return str(prior.date()),cal.session_close(prior).to_pydatetime()+timedelta(minutes=30),cal.session_open(day).to_pydatetime()


def preparation_window(now):
    stamp(now)
    today=now.astimezone(timezone.utc).date()
    cal=xc.get_calendar('XNYS',start=str(today-timedelta(days=30)),end=str(today+timedelta(days=10)))
    upcoming=[d for d in cal.sessions if cal.session_open(d).to_pydatetime()>now]
    if not upcoming: raise ValueError('Calendar unavailable')
    day=str(upcoming[0].date()); prior,ready,opening=schedule(day)
    if not ready<=now<opening or calendar_due(now)[0]!=prior:
        raise ValueError('Outside preparation window')
    return day,prior,opening


def read_commitment(db,day):
    row=db.execute('SELECT hash,payload FROM preopen_commitments WHERE day=?',(day,)).fetchone()
    if row is None: raise ValueError('Missing pre-open commitment')
    p=json.loads(row['payload'])
    if row['hash']!=digest(p) or row['payload']!=canonical(p): raise ValueError('Commitment integrity failure')
    return p


def validate(p,artifact,day,previous):
    prior,ready,opening=schedule(day); when=datetime.fromisoformat(p['committed_at'])
    stamp(when)
    if (p['day']!=day or p['prior']!=prior or p['previous']!=previous or p['artifact_hash']!=digest(artifact)
        or p['opening']!=stamp(opening) or not ready<=when<opening or p['collection']['end']!=prior
        or set(p['signals'])!=set(artifact['strategies'])):
        raise ValueError('Invalid commitment')


def verify_commitment(db,artifact,day,previous,signals,provenance):
    p=read_commitment(db,day); validate(p,artifact,day,previous)
    if (provenance.get('commitment_hash')!=digest(p) or p['signals']!=signals
        or p['prefix']!=provenance['prefix_before'] or p['collection']['start']!=provenance['collection']['start']):
        raise ValueError('Prepared signals or historical data changed')


def prepare(path,folder,*,now=None):
    """Commit before exchange open, from prior finalized collection only. Identical retry is a no-op."""
    from session_contract import artifact_from, derive_signals, prefix_hash, read_collection
    if not Path(path).is_file(): raise FileNotFoundError('Initialize a managed ledger first')
    engine=PaperEngine(path); sup=Supervisor(engine)
    clock=lambda: now if now is not None else utcnow()
    try:
        day,prior,opening=preparation_window(clock())
        with closing(engine.connect()) as db, db:
            db.execute('BEGIN'); artifact=artifact_from(db)
        if artifact['mode']!='PREOPEN_VIRTUAL_ONLY': raise ValueError('Pre-open cohort required')
        dates,symbols,panel,meta=read_collection(folder,prior)
        prefix=prefix_hash(dates,symbols,panel,len(dates)); signals=derive_signals(artifact,symbols,panel)
        with closing(engine.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            # Recheck actual time after potentially slow data reads and lock acquisition.
            at=clock(); actual,actual_prior,_=preparation_window(at)
            if (day,prior)!=(actual,actual_prior): raise ValueError('Preparation window changed')
            if artifact_from(db)!=artifact: raise ValueError('Cohort changed')
            if db.execute('SELECT stopped FROM supervisor_state WHERE id=1').fetchone()[0]: raise ValueError('Stopped')
            previous,_,_=ledger_check(db)
            if previous is None:
                if day!=artifact['first_session']: raise ValueError('Missed first session')
            elif previous!=prior: raise ValueError('Missed session; manual review required')
            if previous:
                row=db.execute('SELECT provenance,hash FROM session_inputs WHERE day=?',(previous,)).fetchone()
                p=json.loads(row['provenance'])
                if digest(p)!=row['hash'] or p['prefix_after']!=prefix or p['collection']['start']!=meta['start']:
                    raise ValueError('Prior history changed')
            payload=dict(day=day,prior=prior,previous=previous,artifact_hash=digest(artifact),opening=stamp(opening),
                         committed_at=stamp(at),collection=meta,prefix=prefix,signals=signals)
            if db.execute('SELECT 1 FROM preopen_commitments WHERE day=?',(day,)).fetchone():
                old=read_commitment(db,day); validate(old,artifact,day,previous)
                payload['committed_at']=old['committed_at']
                if old!=payload: raise ValueError('Conflicting commitment')
                return False
            validate(payload,artifact,day,previous)
            db.execute('INSERT INTO preopen_commitments VALUES(?,?,?)',(day,digest(payload),canonical(payload)))
            # Check deadline again before transaction context commits. Local clock only.
            if clock()>=opening: raise ValueError('Preparation deadline elapsed')
            return True
    except Exception:
        try: sup.change(True,'cycle_failed')
        except Exception: raise RuntimeError('Preparation failed; stop persistence unavailable') from None
        raise RuntimeError('Pre-open preparation blocked; review local inputs and supervisor') from None


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__); parser.add_argument('--ledger',required=True); parser.add_argument('--collection',required=True); a=parser.parse_args()
    print(json.dumps(dict(status='committed' if prepare(a.ledger,a.collection) else 'identical_retry',live_eligible=False)))
