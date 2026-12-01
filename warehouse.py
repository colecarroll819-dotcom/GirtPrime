"""Immutable daily research snapshots; read-only data feeds, no trading endpoints."""
import argparse
import csv
import datetime as dt
import hashlib
import io
import json
import math
import sqlite3
from contextlib import closing
from pathlib import Path


def digest(b): return hashlib.sha256(b).hexdigest()
def canonical(x): return json.dumps(x, sort_keys=True, separators=(',', ':'), allow_nan=False)
def day(x):
    d=dt.date.fromisoformat(x)
    if d.isoformat()!=x: raise ValueError('Date must be YYYY-MM-DD')
    return d


class Warehouse:
    def __init__(self, path):
        self.path=Path(path); self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db, db:
            db.executescript('''
            CREATE TABLE IF NOT EXISTS raw(hash TEXT PRIMARY KEY, payload BLOB NOT NULL);
            CREATE TABLE IF NOT EXISTS batches(id TEXT PRIMARY KEY, source TEXT NOT NULL,
                kind TEXT NOT NULL, meta TEXT NOT NULL, created TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS batch_raw(batch TEXT REFERENCES batches(id),
                ordinal INTEGER, hash TEXT REFERENCES raw(hash), PRIMARY KEY(batch,ordinal));
            CREATE TABLE IF NOT EXISTS bars(batch TEXT REFERENCES batches(id), symbol TEXT,
                day TEXT, open REAL, high REAL, low REAL, close REAL, volume REAL,
                PRIMARY KEY(batch,symbol,day));
            CREATE TABLE IF NOT EXISTS macro(batch TEXT REFERENCES batches(id), series TEXT,
                observation TEXT, vintage_start TEXT, vintage_end TEXT, value REAL,
                PRIMARY KEY(batch,series,observation,vintage_start));
            ''')

    def connect(self):
        db=sqlite3.connect(self.path,timeout=30); db.row_factory=sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON'); db.execute('PRAGMA journal_mode=WAL'); return db

    def ingest(self, source, kind, meta, pages, rows):
        """Insert one complete immutable batch; replay of same contents is idempotent."""
        if source not in ('alpaca','massive','fred','cboe','fixture') or kind not in ('bars','macro'):
            raise ValueError('Unsupported source or kind')
        if not pages or not rows or any(not isinstance(p,bytes) or not p for p in pages):
            raise ValueError('Empty input')
        for row in rows:
            if kind=='bars':
                s,d,o,h,l,c,v=row; day(d)
                if not s or not all(math.isfinite(x) and x>0 for x in (o,h,l,c,v)) or h<max(o,l,c) or l>min(o,h,c):
                    raise ValueError('Invalid OHLCV')
            else:
                s,d,a,b,v=row
                if not s or day(d)>day(a) or day(a)>day(b) or (v is not None and not math.isfinite(v)):
                    raise ValueError('Invalid macro vintage')
        hashes=[digest(p) for p in pages]
        batch=digest(canonical([1,source,kind,meta,hashes,sorted(rows,key=lambda r:tuple(r[:4] if kind=='macro' else r[:2]))]).encode())
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute('SELECT 1 FROM batches WHERE id=?',(batch,)).fetchone(): return batch
            db.execute('INSERT INTO batches VALUES(?,?,?,?,?)',(batch,source,kind,canonical(meta),dt.datetime.now(dt.timezone.utc).isoformat()))
            for i,(h,p) in enumerate(zip(hashes,pages)):
                db.execute('INSERT OR IGNORE INTO raw VALUES(?,?)',(h,p)); db.execute('INSERT INTO batch_raw VALUES(?,?,?)',(batch,i,h))
            table='bars' if kind=='bars' else 'macro'; placeholders=','.join('?' for _ in range(8 if kind=='bars' else 6))
            db.executemany(f'INSERT INTO {table} VALUES({placeholders})',[(batch,*r) for r in rows])
            if kind=='macro':
                # A release's interval must not overlap another vintage of the same observation.
                overlap=db.execute('''SELECT 1 FROM macro a JOIN macro b ON a.batch=b.batch AND a.series=b.series AND a.observation=b.observation
                 AND a.vintage_start<b.vintage_start AND a.vintage_end>=b.vintage_start WHERE a.batch=? LIMIT 1''',(batch,)).fetchone()
                if overlap: raise ValueError('Overlapping macro vintages')
        return batch

    def status(self):
        with closing(self.connect()) as db:
            return [dict(r) for r in db.execute('''SELECT b.*, (SELECT count(*) FROM bars WHERE batch=b.id)+(SELECT count(*) FROM macro WHERE batch=b.id) AS rows FROM batches b ORDER BY created,id''')]

    def _info(self,db,batch,kind):
        info=db.execute('SELECT * FROM batches WHERE id=? AND kind=?',(batch,kind)).fetchone()
        if not info: raise ValueError('Unknown or wrong-kind batch')
        return dict(info)

    def verify(self,batch):
        with closing(self.connect()) as db:
            records=db.execute('SELECT r.hash,r.payload FROM batch_raw b JOIN raw r ON r.hash=b.hash WHERE b.batch=? ORDER BY b.ordinal',(batch,)).fetchall()
            return bool(records) and all(digest(r['payload'])==r['hash'] for r in records)

    def macro_asof(self,batch,asof):
        """Conservative day-granularity query: only vintages through previous calendar day.
        Missing values remain missing. No silent fallback to a previous observation.
        """
        cutoff=(day(asof)-dt.timedelta(days=1)).isoformat()
        with closing(self.connect()) as db:
            info=self._info(db,batch,'macro')
            if info['source']=='cboe': raise ValueError('Cboe download is not a vintage archive; use FRED VIXCLS vintages for strict as-of queries')
            return [dict(r) for r in db.execute('''SELECT series,observation,vintage_start,vintage_end,value FROM macro
                WHERE batch=? AND observation<=? AND vintage_start<=? AND vintage_end>=?
                ORDER BY series,observation''',(batch,cutoff,cutoff,cutoff))]

    def bars_csv(self,batch,out,require_full=False):
        """Export a single frozen batch; never splice together providers or revisions."""
        out=Path(out); meta_path=out.with_suffix(out.suffix+'.metadata.json')
        if out.exists() or meta_path.exists(): raise FileExistsError('Choose a new export path')
        with closing(self.connect()) as db:
            info=self._info(db,batch,'bars'); meta=json.loads(info['meta'])
            if not self.verify(batch): raise ValueError('Raw integrity check failed')
            rows=db.execute('SELECT day,symbol,open,high,low,close,volume FROM bars WHERE batch=? ORDER BY day,symbol',(batch,)).fetchall()
        buf=io.StringIO(newline=''); writer=csv.writer(buf); writer.writerow(['date','symbol','open','high','low','close','volume']); writer.writerows(rows)
        payload=buf.getvalue().encode(); out.parent.mkdir(parents=True,exist_ok=True)
        # Audit in a scratch file before publishing to the existing research engine.
        import tempfile
        report=None
        if require_full:
            if info['source']!='alpaca' or meta.get('feed')!='sip' or meta.get('adjustment')!='all':
                raise ValueError('Research panel requires Alpaca SIP all-adjusted data')
            from audit_panel import audit
            with tempfile.TemporaryDirectory() as tmp:
                p=Path(tmp)/'panel.csv'; p.write_bytes(payload); report=audit(p,meta['start'],meta['end'])
            if not report['passed']: raise ValueError('Full research panel audit failed: '+canonical(report))
        manifest=dict(batch=batch,source=info['source'],source_meta=meta,rows=len(rows),sha256=digest(payload),audit=report,
                      warning='Vendor historical snapshot; not certified point-in-time prices or executable fill prices')
        with out.open('xb') as f: f.write(payload)
        with meta_path.open('x',encoding='utf-8') as f: json.dump(manifest,f,indent=2)
        return manifest

    def compare(self,left,right,tolerance=.005):
        """Compare raw closes only, with missing keys and disagreements reported."""
        if not 0<=tolerance<=1: raise ValueError('Invalid tolerance')
        with closing(self.connect()) as db:
            a,b=(self._info(db,x,'bars') for x in (left,right))
            if a['source']==b['source'] or any(json.loads(i['meta']).get('adjustment')!='raw' for i in (a,b)):
                raise ValueError('Compare distinct providers with raw prices only')
            l={(r['symbol'],r['day']):r['close'] for r in db.execute('SELECT * FROM bars WHERE batch=?',(left,))}
            r={(r['symbol'],r['day']):r['close'] for r in db.execute('SELECT * FROM bars WHERE batch=?',(right,))}
        common=sorted(l.keys()&r.keys()); diff=[dict(symbol=k[0],day=k[1],left=l[k],right=r[k],relative_difference=abs(l[k]/r[k]-1)) for k in common if abs(l[k]/r[k]-1)>tolerance]
        return dict(overlap=len(common),left_only=len(l.keys()-r.keys()),right_only=len(r.keys()-l.keys()),tolerance=tolerance,disagreements=diff)


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--db',default='warehouse/market.sqlite'); sub=p.add_subparsers(dest='cmd',required=True)
    sub.add_parser('status'); a=sub.add_parser('asof'); a.add_argument('batch'); a.add_argument('date')
    e=sub.add_parser('export'); e.add_argument('batch'); e.add_argument('out'); e.add_argument('--research',action='store_true')
    c=sub.add_parser('compare'); c.add_argument('left'); c.add_argument('right')
    v=sub.add_parser('verify'); v.add_argument('batch')
    a=p.parse_args(); w=Warehouse(a.db)
    if a.cmd=='status': result=w.status()
    elif a.cmd=='asof': result=w.macro_asof(a.batch,a.date)
    elif a.cmd=='export': result=w.bars_csv(a.batch,a.out,a.research)
    elif a.cmd=='compare': result=w.compare(a.left,a.right)
    else: result={'raw_verified':w.verify(a.batch)}
    print(json.dumps(result,indent=2)); return 1 if a.cmd=='verify' and not result['raw_verified'] else 0

if __name__=='__main__': raise SystemExit(main())
