"""Alpaca paper GET-only diagnostic adapter. Never authorizes or submits orders."""
import argparse
import datetime as dt
import hashlib
import json
import os
import time
import sqlite3
import urllib.error
import urllib.request
from urllib.parse import urlencode
import re
from decimal import Decimal, InvalidOperation
from raw_accounting import RawLedger
from warehouse_ingest import NoRedirect

BASE='https://paper-api.alpaca.markets'
PATHS=('/v2/account','/v2/positions','/v2/orders?status=open&limit=500&nested=false')


def get(path):
    if path not in PATHS: raise ValueError('Endpoint not allowlisted')
    return _request(path)


def activity_page(session, token=None):
    from raw_accounting import day
    day(session)
    params=dict(date=session,direction='asc',page_size=100)
    if token is not None:
        if not isinstance(token,str) or not re.fullmatch(r'[A-Za-z0-9:_-]{1,256}',token): raise ValueError('Invalid activity token')
        params['page_token']=token
    return _request('/v2/account/activities?'+urlencode(params))


def _request(path):
    key=os.environ.get('APCA_API_KEY_ID'); secret=os.environ.get('APCA_API_SECRET_KEY')
    if not key or not secret: raise ValueError('Set paper API credentials locally')
    request=urllib.request.Request(BASE+path,method='GET',headers={'APCA-API-KEY-ID':key,'APCA-API-SECRET-KEY':secret})
    try:
        with urllib.request.build_opener(NoRedirect()).open(request,timeout=10) as r:
            data=r.read(8*1024*1024+1)
        if len(data)>8*1024*1024 or any(s.encode() in data for s in (key,secret)): raise ValueError('Invalid or sensitive response')
        return json.loads(data)
    except urllib.error.HTTPError as e: raise RuntimeError(f'Paper API HTTP {e.code}') from None
    except (urllib.error.URLError, TimeoutError): raise RuntimeError('Paper API network failure') from None
    except (UnicodeError,json.JSONDecodeError): raise ValueError('Malformed paper response') from None


def number(v):
    try:
        x=Decimal(str(v))
        if not x.is_finite() or x<0: raise ValueError('Negative or nonfinite broker amount')
        return x
    except InvalidOperation: raise ValueError('Invalid broker amount') from None


def normalize(a,p,o):
    if not isinstance(a,dict) or not isinstance(p,list) or not isinstance(o,list): raise ValueError('Invalid broker response shape')
    if a.get('currency')!='USD' or not isinstance(a.get('id'),str) or not a['id']: raise ValueError('Invalid account identity/currency')
    flags={k:a.get(k) for k in ('account_blocked','trading_blocked','trade_suspended_by_user')}
    if any(type(v) is not bool for v in flags.values()): raise ValueError('Missing account flags')
    positions={}
    for row in p:
        s=row['symbol']; q=number(row['qty'])
        if not isinstance(s,str) or not s or s in positions or not q or row['side']!='long' or row['asset_class']!='us_equity': raise ValueError('Unsupported or duplicate position')
        positions[s]=q
    if len(o)>=500: raise ValueError('Open order result may be truncated')
    orders=[]; ids=set()
    for row in o:
        i=row['id']; status=row['status']
        if not isinstance(i,str) or not i or i in ids or not isinstance(status,str): raise ValueError('Invalid order identity')
        ids.add(i); orders.append((i,status,str(number(row['filled_qty']).normalize())))
    return dict(account_hash=hashlib.sha256(a['id'].encode()).hexdigest(),status=a['status'],flags=flags,
                cash=number(a['cash']),positions=positions,orders=sorted(orders))


def snapshot(fetch=get, *, monotonic=time.monotonic):
    start=monotonic()
    first=normalize(*(fetch(p) for p in PATHS)); second=normalize(*(fetch(p) for p in PATHS))
    if monotonic()-start>30 or first!=second: raise ValueError('Unstable or slow account snapshot; retry manually')
    # No authoritative settled cash is exposed by this adapter. Do not use margin buying power.
    return dict(mode='PAPER_READ_ONLY',observed_utc=dt.datetime.now(dt.timezone.utc).isoformat(),**second,settled_cash_verified=False)


def reconcile(snap,expected):
    """Diagnostic equality check, not an authorization. No local state is rewritten."""
    st=expected['state']; problems=[]
    if snap['mode']!='PAPER_READ_ONLY' or expected['mode']!='REVIEWED_RAW_PILOT': raise ValueError('Incompatible snapshot mode')
    if snap['status']!='ACTIVE' or any(snap['flags'].values()): problems.append('account_blocked_or_inactive')
    if snap['orders']: problems.append('outstanding_orders')
    if snap['cash']!=number(st['cash']): problems.append('cash_mismatch')
    if snap['positions']!={s:number(q) for s,q in st['positions'].items()}: problems.append('position_mismatch')
    if st['receivables']: problems.append('unresolved_dividends')
    if st['unsettled']: problems.append('unsettled_sales')
    return dict(mode='PAPER_READ_ONLY',balances_match=not any(p.endswith('_mismatch') for p in problems),
                issues=problems+['settled_cash_not_verified'],order_authorized=False,
                evidence_sha256=expected['evidence_sha256'],observed_utc=snap['observed_utc'])


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--ledger'); a=p.parse_args()
    try:
        snap=snapshot()
        if a.ledger: report=reconcile(snap,RawLedger(a.ledger).snapshot())
        else: report=dict(mode=snap['mode'],account_hash=snap['account_hash'],observed_utc=snap['observed_utc'],status=snap['status'],flags=snap['flags'],position_count=len(snap['positions']),open_order_count=len(snap['orders']),settled_cash_verified=False,order_authorized=False)
        print(json.dumps(report,indent=2)); return 1 if report.get('issues') else 0
    except (RuntimeError,ValueError,KeyError,TypeError,OSError,sqlite3.Error):
        print('Paper read-only diagnostic failed; verify local credentials, account and ledger. No orders sent.'); return 1

if __name__=='__main__': raise SystemExit(main())
