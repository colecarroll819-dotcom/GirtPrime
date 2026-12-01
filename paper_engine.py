"""Persistent daily-bar virtual execution. No network or broker access."""
import hashlib
import json
import math
import sqlite3
from contextlib import closing
from datetime import date


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), allow_nan=False)


def digest(obj):
    return hashlib.sha256(canonical(obj).encode()).hexdigest()


class PaperEngine:
    def __init__(self, path):
        self.path = path
        with closing(self.connect()) as db, db:
            db.executescript('''
            CREATE TABLE IF NOT EXISTS bots(id TEXT PRIMARY KEY, config TEXT NOT NULL,
              initial REAL NOT NULL, cash REAL NOT NULL, peak REAL NOT NULL,
              equity REAL NOT NULL, halted INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS positions(bot TEXT REFERENCES bots(id), symbol TEXT,
              qty REAL, entry REAL, spent REAL, stop REAL, target REAL, age INTEGER,
              PRIMARY KEY(bot,symbol));
            CREATE TABLE IF NOT EXISTS sessions(day TEXT PRIMARY KEY, fingerprint TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS fills(day TEXT, bot TEXT, symbol TEXT, side TEXT,
              qty REAL, price REAL, pnl REAL, reason TEXT);
            CREATE TABLE IF NOT EXISTS equity(day TEXT, bot TEXT, value REAL, halted INTEGER,
              PRIMARY KEY(day,bot));
            ''')

    def connect(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('PRAGMA journal_mode=WAL')
        return db

    def register(self, bot, cfg, capital=1000):
        if not bot or not math.isfinite(capital) or capital <= 0:
            raise ValueError('Invalid bot or capital')
        if not (0 < cfg['stop'] < 1 and cfg['target'] > 0 and 0 < cfg['risk'] <= .01
                and 0 <= cfg['bps'] < 1000 and type(cfg['max_age']) is int and cfg['max_age'] > 0):
            raise ValueError('Invalid configuration')
        encoded = canonical(cfg)
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT config,initial FROM bots WHERE id=?',(bot,)).fetchone()
            if row:
                if (row['config'],row['initial']) != (encoded,capital):
                    raise ValueError('Bot identity is immutable')
                return
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='managed_cohort'").fetchone():
                raise ValueError('Managed cohort is immutable')
            if db.execute('SELECT 1 FROM sessions LIMIT 1').fetchone():
                raise ValueError('Freeze cohort before first session')
            db.execute('INSERT INTO bots VALUES(?,?,?,?,?,?,0)',(bot,encoded,capital,capital,capital,capital))

    def session(self, day, previous, bars, signals, *, guard=None, provenance=None):
        """Apply one completed session. Caller supplies prior-close signals and calendar predecessor.
        bars: {symbol: [open,high,low,close]}; signals: {bot: {symbol: finite score}}.
        No fill is submitted externally. Returns False on identical replay.
        """
        if date.fromisoformat(day).isoformat() != day or (previous is not None and
                (date.fromisoformat(previous).isoformat()!=previous or previous>=day)):
            raise ValueError('Invalid date sequence')
        if not bars:
            raise ValueError('Empty bars')
        for s, (o,h,l,c) in bars.items():
            if not s or not all(math.isfinite(v) and v>0 for v in (o,h,l,c)) or h<max(o,l,c) or l>min(o,h,c):
                raise ValueError('Invalid OHLC')
        for sig in signals.values():
            if any(s not in bars or not math.isfinite(v) for s,v in sig.items()):
                raise ValueError('Invalid signal')
        fp=digest([previous,bars,signals] if provenance is None else [previous,bars,signals,provenance])
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='supervisor_state'").fetchone():
                state=db.execute('SELECT stopped FROM supervisor_state WHERE id=1').fetchone()
                if state is None or state[0] or guard is None:
                    raise ValueError('Supervisor blocks virtual session')
                guard(db)
            elif guard is not None:
                raise ValueError('Supervisor not initialized')
            managed=db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='managed_cohort'").fetchone()
            if bool(managed) != (provenance is not None) or (managed and guard is None):
                raise ValueError('Managed session provenance required or unexpected')
            if managed:
                from session_contract import verify_session
                verify_session(db,day,previous,bars,signals,provenance)
            row=db.execute('SELECT fingerprint FROM sessions WHERE day=?',(day,)).fetchone()
            if row:
                if row[0]!=fp: raise ValueError('Conflicting replay')
                return False
            last=db.execute('SELECT MAX(day) FROM sessions').fetchone()[0]
            if last!=previous: raise ValueError('Session predecessor mismatch')
            bots=db.execute('SELECT * FROM bots ORDER BY id').fetchall()
            if not bots or set(signals)!={b['id'] for b in bots}: raise ValueError('Cohort mismatch')
            for b in bots: self.step(db,day,b,bars,signals[b['id']])
            db.execute('INSERT INTO sessions VALUES(?,?)',(day,fp))
            if managed:
                db.execute('INSERT INTO session_inputs VALUES(?,?,?,?)',(day,digest(provenance),canonical(provenance),canonical(dict(bars=bars,signals=signals))))
            return True

    @staticmethod
    def step(db,day,b,bars,sig):
        from execution_kernel import State, advance
        bot=b['id']; cfg=json.loads(b['config'])
        pos={r['symbol']:dict(r) for r in db.execute('SELECT * FROM positions WHERE bot=?',(bot,))}
        state,fills=advance(State(b['cash'],b['equity'],b['peak'],bool(b['halted']),pos),cfg,bars,sig,day)
        for f in fills:
            db.execute('INSERT INTO fills VALUES(?,?,?,?,?,?,?,?)',(day,bot,f['symbol'],f['side'],f['qty'],f['price'],f['pnl'],f['reason']))
        db.execute('DELETE FROM positions WHERE bot=?',(bot,))
        for s,p in state.positions.items():
            db.execute('INSERT INTO positions VALUES(?,?,?,?,?,?,?,?)',(bot,s,p['qty'],p['entry'],p['spent'],p['stop'],p['target'],p['age']))
        db.execute('UPDATE bots SET cash=?,equity=?,peak=?,halted=? WHERE id=?',(state.cash,state.equity,state.peak,int(state.halted),bot))
        db.execute('INSERT INTO equity VALUES(?,?,?,?)',(day,bot,state.equity,int(state.halted)))

    def snapshot(self):
        with closing(self.connect()) as db, db:
            db.execute('BEGIN')
            return {t:[dict(r) for r in db.execute('SELECT * FROM '+t+' ORDER BY '+order)]
                    for t,order in [('bots','id'),('positions','bot,symbol'),('sessions','day'),
                                    ('equity','day,bot'),('fills','rowid')]}
