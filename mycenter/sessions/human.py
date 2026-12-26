"""ACT-7..ACT-9. Focus evidence and explicit corrections share the journal transaction."""
import time

from . import history, marks

LIMITS = (60, 180, 300)
RETENTION = (0, 7, 30, 90, 365)


def prepare(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS human_settings(id INTEGER PRIMARY KEY, days INTEGER, cutoff REAL,
                                                   idle INTEGER, front INTEGER, calendar INTEGER);
        CREATE TABLE IF NOT EXISTS prompts(path TEXT, at REAL, PRIMARY KEY(path,at));
        CREATE INDEX IF NOT EXISTS prompt_times ON prompts(at);
        CREATE TABLE IF NOT EXISTS foreground(at REAL PRIMARY KEY, agent TEXT, sid TEXT);
        CREATE TABLE IF NOT EXISTS focus_busy(start REAL PRIMARY KEY, end REAL);
        CREATE TABLE IF NOT EXISTS corrections(start REAL PRIMARY KEY, end REAL, mode TEXT, task TEXT);
    """)
    if db.execute("SELECT 1 FROM human_settings").fetchone():
        return
    with db:
        if db.execute("INSERT OR IGNORE INTO human_settings VALUES(1,30,0,60,0,0)").rowcount:
            # Re-read available logs once on upgrade. Missing transcripts keep their old agent history.
            db.execute("UPDATE logs SET size=-1,pos=0")


def settings(db):
    return dict(db.execute("SELECT days,cutoff,idle,front,calendar FROM human_settings").fetchone())


def prune(db, now):
    """Advance a watermark so a transcript replay cannot bring back deleted evidence."""
    prefs = settings(db)
    cutoff = max(prefs["cutoff"], now - prefs["days"] * 86400)
    db.execute("UPDATE human_settings SET cutoff=?", (cutoff,))
    db.execute("DELETE FROM prompts WHERE at<?", (cutoff,))
    db.execute("DELETE FROM foreground WHERE at<?", (cutoff,))
    db.execute("DELETE FROM focus_busy WHERE end<=?", (cutoff,))
    db.execute("DELETE FROM corrections WHERE end<=?", (cutoff,))
    db.execute("UPDATE corrections SET start=? WHERE start<?", (cutoff, cutoff))


def configure(db, days, idle, front, calendar, erase=False):
    now = time.time()
    with db:
        if erase or not days or not settings(db)["days"]:
            for table in ("prompts", "foreground", "corrections", "focus_busy"):
                db.execute("DELETE FROM " + table)
            db.execute("UPDATE human_settings SET cutoff=?", (now,))
        if not calendar:
            db.execute("DELETE FROM focus_busy")
        if not front:
            db.execute("DELETE FROM foreground")
        db.execute("UPDATE human_settings SET days=?,idle=?,front=?,calendar=?", (days, idle, front, calendar))
        prune(db, now)


def prompt(agent, rec):
    if rec.get("type") not in ("user", "response_item"):
        return False
    if agent == "codex" and (rec.get("payload") or {}).get("role") != "user":
        return False
    item = history.message(agent, rec)
    return bool(item and item[0] == "me" and not item[1].startswith("[Request interrupted by user")
                and marks.REPAIR_PREFIX not in item[1] and marks.TOKEN not in item[1])


def correct(db, start, end, mode, task):
    """Replace only the selected half-open range, preserving both sides of any earlier edit."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        prefs = settings(db)
        if not prefs["days"] or start < prefs["cutoff"] or end > time.time():
            return False
        old = db.execute("SELECT * FROM corrections WHERE start<? AND end>?", (end, start)).fetchall()
        db.execute("DELETE FROM corrections WHERE start<? AND end>?", (end, start))
        insert = "INSERT INTO corrections VALUES(?,?,?,?)"
        for row in old:
            if row["start"] < start:
                db.execute(insert, (row["start"], start, row["mode"], row["task"]))
            if row["end"] > end:
                db.execute(insert, (end, row["end"], row["mode"], row["task"]))
        if mode != "auto":
            db.execute(insert, (start, end, mode, task))
    return True


def evidence(db, start, end, enabled, prefs):
    since = max(prefs["cutoff"], start - prefs["idle"])
    signals = []
    for at, agent, sid in db.execute("""SELECT DISTINCT at,agent,sid FROM prompts JOIN logs USING(path)
                                      WHERE at>=? AND at<?""", (since, end)):
        if agent in enabled:
            signals.append((at, "prompt", agent, sid))
    if prefs["front"]:
        for at, agent, sid in db.execute("SELECT * FROM foreground WHERE at>=? AND at<?", (since, end)):
            signals.append((at, "front", agent, sid) if agent in enabled else (at, "leave", "", ""))
    edits = [dict(r) for r in db.execute("SELECT * FROM corrections WHERE start<? AND end>? ORDER BY start", (end, start))]
    return sorted(signals), edits
