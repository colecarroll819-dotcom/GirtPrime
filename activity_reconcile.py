"""Read-only paper activity diagnostics against reviewed raw-ledger evidence.
No imported fills, orders, cash changes or settlement authorization.
"""
import argparse
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
import re
import sqlite3
import time
from pathlib import Path
from zoneinfo import ZoneInfo
from broker_readonly import activity_page, snapshot, reconcile
from raw_accounting import RawLedger, calendar, day, dec, qty, sym, digest

NY=ZoneInfo('America/New_York')
PAGE=100
MAX_PAGES=20


def ident(v):
    if not isinstance(v,str) or not re.fullmatch(r'[A-Za-z0-9:_-]{1,256}',v): raise ValueError('Invalid activity identity')
    return v


def read_all(session,fetch=activity_page):
    """Unfiltered activity categories. Refuse incomplete or repeated pages."""
    day(session); rows=[]; seen=set(); token=None
    for _ in range(MAX_PAGES):
        page=fetch(session,token)
        if not isinstance(page,list) or len(page)>PAGE: raise ValueError('Unexpected activity page')
        for row in page:
            if not isinstance(row,dict): raise ValueError('Invalid activity record')
            i=ident(row['id'])
            if i in seen: raise ValueError('Duplicate/repeated activity page')
            seen.add(i); rows.append(row)
        if len(page)<PAGE: return rows
        token=rows[-1]['id']
    raise ValueError('Activity pagination limit reached; manual review')


def normalize(rows,session):
    d=day(session); cal=calendar(d)
    if not cal.is_session(session): raise ValueError('Session required')
    opening=cal.session_open(session).to_pydatetime(); closing_time=cal.session_close(session).to_pydatetime()
    fills={}; divs={}; unsupported={}; seen=set(); order_progress={}; last_time=None
    for row in rows:
        i=ident(row['id']); kind=row['activity_type']
        if i in seen: raise ValueError('Duplicate activity')
        seen.add(i)
        if kind=='FILL':
            when=datetime.fromisoformat(row['transaction_time'].replace('Z','+00:00'))
            if when.tzinfo is None or when.astimezone(NY).date()!=d or not opening<=when<=closing_time: raise ValueError('Fill outside reviewed regular session')
            if last_time and when<last_time: raise ValueError('Activity order inconsistent')
            last_time=when
            side=row['side']; order=ident(row['order_id']); symbol=sym(row['symbol'])
            q=qty(row['qty'],positive=True); cum=qty(row['cum_qty'],positive=True); leaves=qty(row['leaves_qty']); price=dec(row['price'],positive=True)
            if side not in ('buy','sell') or cum<q or row['type'] not in ('fill','partial_fill') or (row['type']=='fill')!=(leaves==0): raise ValueError('Invalid fill progress')
            if order in order_progress:
                prev=order_progress[order]
                if prev[0:2]!=(symbol,side) or prev[2]+q!=cum or not prev[3]: raise ValueError('Conflicting cumulative fill activity')
            order_progress[order]=(symbol,side,cum,leaves)
            fills[i]=(symbol,side.upper(),q,price)
        elif kind=='DIV':
            if row['date']!=session: raise ValueError('Dividend credit date mismatch')
            divs[i]=(sym(row['symbol']),dec(row['net_amount'],positive=True))
        else:
            # Unknown/special actions, fees, deposits, adjustments: block rather than guess.
            if not isinstance(kind,str) or not kind: raise ValueError('Invalid activity type')
            unsupported[kind]=unsupported.get(kind,0)+1
    return fills,divs,unsupported


def compare(batch,rows):
    fills,divs,unsupported=normalize(rows,batch['day']); issues=[]
    expected_fills={ident(f['id']):(sym(f['symbol']),f['side'],qty(f['qty'],positive=True),dec(f['price'],positive=True)) for f in batch['fills']}
    expected_divs={ident(p['id']):(sym(p['symbol']),dec(p['amount'],positive=True)) for p in batch['payments']}
    if len(expected_fills)!=len(batch['fills']) or len(expected_divs)!=len(batch['payments']): raise ValueError('Duplicate expected events')
    if fills!=expected_fills: issues.append('fill_activity_mismatch')
    if divs!=expected_divs: issues.append('dividend_activity_mismatch')
    if unsupported: issues.append('unsupported_account_activity')
    if any(dec(f.get('fee','0')) for f in batch['fills']): issues.append('fill_fees_not_verified')
    if any(a['kind']=='split' for a in batch['actions']): issues.append('split_activity_review_required')
    return dict(activity_match=not issues,issues=issues,fill_count=len(fills),dividend_count=len(divs),unsupported_count=sum(unsupported.values()),order_authorized=False)


def ledger_evidence(path,session):
    # Entire verified chain and requested batch read in the same SQLite read transaction.
    p=Path(path).resolve()
    with closing(sqlite3.connect(p.as_uri()+'?mode=ro',uri=True)) as db:
        db.execute('BEGIN'); state,chain=RawLedger.replay(db)
        r=db.execute('SELECT batch,hash FROM raw_sessions WHERE day=?',(session,)).fetchone()
        if not r: raise ValueError('Reviewed session evidence missing')
        return json.loads(r[0]),r[1],dict(mode='REVIEWED_RAW_PILOT',state=state,evidence_sha256=chain)


def audit(path,session,account_hash,*,fetch=activity_page,read_snapshot=snapshot,monotonic=time.monotonic):
    """Compare all activities for a fixed completed date, two stable reads.
    Caller pins account hash out-of-band. Never infers settlement or mutates ledger.
    Current balance check is separate from historical session activity comparison.
    """
    if not isinstance(account_hash,str) or not re.fullmatch('[0-9a-f]{64}',account_hash): raise ValueError('Reviewed account hash required')
    batch,batch_hash,expected=ledger_evidence(path,session); start=monotonic()
    first=read_snapshot()
    if first['account_hash']!=account_hash: raise ValueError('Account identity mismatch')
    one=read_all(session,fetch); two=read_all(session,fetch); second=read_snapshot()
    # Ignore observational timestamp only. No atomicity guarantee across API endpoints.
    stable=lambda s:{k:v for k,v in s.items() if k!='observed_utc'}
    if second['account_hash']!=account_hash or stable(first)!=stable(second) or digest(one)!=digest(two) or monotonic()-start>120:
        raise ValueError('Unstable or slow activity snapshot')
    report=compare(batch,two); balances=reconcile(second,expected)
    return dict(mode='PAPER_READ_ONLY_ACTIVITY_DIAGNOSTIC',session=session,session_evidence_sha256=batch_hash,
                activity_sha256=digest(two),**report,latest_ledger_day=expected['state']['day'],
                current_balance_check=balances,settled_cash_verified=False)


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--ledger',required=True); p.add_argument('--session',required=True); p.add_argument('--account-hash',required=True); a=p.parse_args()
    try: report=audit(a.ledger,a.session,a.account_hash)
    except (ValueError,RuntimeError,KeyError,TypeError,OSError,sqlite3.Error):
        p.exit(1,'Activity diagnostic blocked; review local account binding and session evidence. No orders sent.\n')
    print(json.dumps(report,indent=2)); return int(not report['activity_match'] or bool(report['current_balance_check']['issues']))

if __name__=='__main__': raise SystemExit(main())
