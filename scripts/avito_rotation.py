"""Independent hourly heads and complete daily inspections, persisted in SQLite."""
from datetime import datetime
import time


def setup(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS rotation(target TEXT,rf INTEGER,revision INTEGER,
        completed REAL DEFAULT 0,started TEXT,expected INTEGER DEFAULT 1,
        PRIMARY KEY(target,rf));
    CREATE TABLE IF NOT EXISTS presence(id TEXT,target TEXT,rf INTEGER,last_seen TEXT,
        misses INTEGER DEFAULT 0,PRIMARY KEY(id,target,rf));
    CREATE INDEX IF NOT EXISTS presence_by_route ON presence(target,rf,last_seen);
    CREATE TABLE IF NOT EXISTS offer_prices(id TEXT,at TEXT,price INTEGER,PRIMARY KEY(id,at));
    """)


def prepare(db,items,revision):
    setup(db)
    with db:
        db.execute("""INSERT OR IGNORE INTO presence(id,target,rf,last_seen)
            SELECT id,source,origin='rf',at FROM inbox JOIN qualified USING(id)""")
        if not db.execute("SELECT 1 FROM offer_prices LIMIT 1").fetchone():
            db.execute("""INSERT OR IGNORE INTO offer_prices
                SELECT id,at,price FROM (SELECT id,at,price,
                lag(price) OVER (PARTITION BY id ORDER BY at,run) prior
                FROM seen WHERE price>0 AND price<=150000) WHERE prior IS NOT price""")
        for item in items:
            key=item["target"],item["rf"]
            chain=item["chain"]
            end=datetime.fromisoformat(chain[-1]["at"]).timestamp() if not item["next"] else 0
            db.execute("""INSERT INTO rotation(target,rf,revision,completed) VALUES(?,?,?,?)
                  ON CONFLICT(target,rf) DO UPDATE SET revision=excluded.revision,
                  completed=excluded.completed,started=NULL,expected=1
                  WHERE rotation.revision<>excluded.revision""",(*key,revision,end))
            # The site can shorten a route after a gap/restart. If the
            # cursor is closed but a partial rotation expects a later page,
            # force a new head. Never infer misses from this broken prefix.
            reset=db.execute("""UPDATE rotation SET started=NULL,expected=1
                WHERE target=? AND rf=? AND started IS NOT NULL AND expected>1
                AND EXISTS (SELECT 1 FROM crawl WHERE target=? AND rf=? AND next=0)""",
                (*key,*key))
            if reset.rowcount:
                db.execute("UPDATE crawl SET head=0 WHERE target=? AND rf=?", key)


def observe(db,key,rf,n,stamp,more,offers):
    row=db.execute("SELECT completed,started,expected FROM rotation WHERE target=? AND rf=?",(key,rf)).fetchone()
    if not row:
        return
    for lid,price in offers:
        db.execute("INSERT OR REPLACE INTO presence VALUES(?,?,?,?,0)",(lid,key,rf,stamp))
        db.execute("UPDATE presence SET misses=0 WHERE id=? AND misses>0",(lid,))
        if price:
            db.execute("""INSERT OR IGNORE INTO offer_prices SELECT ?,?,? WHERE
               (SELECT price FROM offer_prices WHERE id=? ORDER BY at DESC LIMIT 1) IS NOT ?""",
               (lid,stamp,price,lid,price))
    completed,started,expected=row
    now=datetime.fromisoformat(stamp).timestamp()
    if n==1 and more and not completed and not started:
        cursor=db.execute("SELECT next FROM crawl WHERE target=? AND rf=?",(key,rf)).fetchone()
        # A sweep inherited from an older collector has valid prior pages
        # but no complete presence baseline. A head refresh must not rewind it.
        if cursor and cursor[0]>1:
            return
    if n==1 and started and not more:
        # A refreshed head that is already terminal supersedes yesterday's
        # unfinished traversal. Never infer absence from its partial prefix.
        started,expected=stamp,1
    if n==1 and not started and completed<=now-86400:
        started,expected=stamp,1
    if started and expected==n:
        if more:
            db.execute("UPDATE rotation SET started=?,expected=? WHERE target=? AND rf=?",(started,n+1,key,rf))
        else:
            # Only complete, consecutive crawls can establish a missed appearance.
            db.execute("""UPDATE presence SET misses=misses+1 WHERE target=? AND rf=? AND last_seen<?
              AND NOT EXISTS(SELECT 1 FROM inbox WHERE inbox.id=presence.id AND inbox.at>=?)""",
              (key,rf,started,started))
            db.execute("UPDATE rotation SET completed=?,started=NULL,expected=1 WHERE target=? AND rf=?",(now,key,rf))
    elif not started and not more and n>1:
        # The first sweep may have started before the rotation table existed.
        # Preserve its terminal page but do not infer absences from an incomplete history.
        db.execute("UPDATE rotation SET completed=? WHERE target=? AND rf=?",(now,key,rf))


def due(db,run,now=None):
    now=time.time() if now is None else now
    return db.execute("""SELECT c.* FROM crawl c WHERE c.head<=?
        ORDER BY c.head,c.rowid LIMIT 2""",(now-3600,)).fetchall()


def tails(db,run,now=None):
    now=time.time() if now is None else now
    return db.execute("""SELECT c.*,w.state FROM crawl c JOIN walk w USING(target,rf)
       JOIN rotation r USING(target,rf)
       WHERE c.next>1 AND (r.started IS NOT NULL OR r.completed=0)
       AND NOT EXISTS(SELECT 1 FROM recoveries b WHERE b.run=? AND b.target=c.target
           AND b.rf=c.rf AND b.n=c.next)
       ORDER BY w.state='gap' DESC,c.touched,c.rowid""",(run,)).fetchall()
