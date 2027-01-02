"""PANE-12: a rebuildable local dialogue index, separate from the live card tail."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3

from . import core, codexlog
from ..settings import config


def message(agent, rec):
    if not isinstance(rec, dict) or rec.get("isSidechain") or rec.get("isMeta") or rec.get("isCompactSummary"):
        return None
    if agent == "claude":
        msg = rec.get("message")
        if not isinstance(msg, dict):
            return None
        role = rec.get("type")
        if role == "user" and not core._is_human(rec):
            return None
        text = core._text_of(msg.get("content"))
    else:
        msg = rec.get("payload")
        if rec.get("type") != "response_item" or not isinstance(msg, dict) or msg.get("type") != "message":
            return None
        role = msg.get("role")
        text = codexlog._text(msg.get("content"), "input_text" if role == "user" else "output_text")
        if role == "user" and codexlog.is_service(text):  # #844: Codex's own blocks, one rule with the reader
            return None
    if role in ("user", "assistant") and text.strip():
        return ("me" if role == "user" else "agent", text.strip(), str(rec.get("timestamp") or ""))
    return None


def files(claude, codex):
    for p in (Path(claude).glob("projects/*/*.jsonl") if claude else ()):  # #444: none while Claude is off
        if not p.is_symlink():
            yield "claude", p
    if codex:
        for folder in ("sessions", "archived_sessions"):
            for p in (Path(codex) / folder).rglob("rollout-*.jsonl"):
                if not p.is_symlink():
                    yield "codex", p


# CX-3: the originators of Codex threads that are not the user's: the board's own clients, and Codex run for another
# agent's session (#429: the Codex plugin of Claude Code); the live list (agents/codex.py) and closed threads alike (#492)
CODEX_OWN = ("mycenter",)
CODEX_FOR_AGENT = ("Claude Code",)


def thread_id(f):
    first = json.loads(f.readline())
    meta = first.get("payload") if isinstance(first, dict) and first.get("type") == "session_meta" else None
    if not isinstance(meta, dict) or meta.get("parent_thread_id") or meta.get("agent_role"):
        return None
    source = meta.get("source")
    if str(meta.get("originator") or "").startswith(CODEX_OWN + CODEX_FOR_AGENT) or isinstance(source, dict) and "subagent" in source:
        return None  # CX-3 (#492): closed threads as the live ones
    return meta.get("id")


HEAD = 4096  # #844: the first bytes of a log, whose print tells a log rewritten in place from one appended to


def boundary(f, pos):
    """The print of what was read up to pos: its first HEAD bytes, then the 128 before pos (a raw log tail may include
    tool output or other excluded content). #844: the tail alone took a log rewritten with the same last bytes for an
    append, and kept its old text."""
    f.seek(0)
    head = hashlib.sha256(f.read(min(pos, HEAD))).digest()
    f.seek(max(0, pos - 128))
    return head + hashlib.sha256(f.read(min(pos, 128))).digest()


def same_boundary(saved, now):
    """The saved print is this one; one saved before #844 (the tail's alone) is checked by its tail, and the next save
    writes the whole print."""
    return saved == now or (len(saved or b"") == 32 and saved == now[32:])


class LogStore:
    """Shared JSONL checkpoints. Each consumer owns its database and processes a file in one transaction."""
    def __init__(self, path):
        config.private_dir(os.path.dirname(path))
        with config.private_open(path, "ab"):
            pass
        self.db = sqlite3.connect(path, timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA temp_store=MEMORY;
            PRAGMA secure_delete=ON;
            CREATE TABLE IF NOT EXISTS logs(path TEXT PRIMARY KEY, agent TEXT, sid TEXT, inode TEXT,
                                            size INTEGER, mtime INTEGER, pos INTEGER, tail BLOB);
        """)

    def close(self):
        self.db.close()

    def remove(self, path):
        self.db.execute("DELETE FROM logs WHERE path=?", (path,))

    def missing(self, paths):
        with self.db:
            for path in paths:
                self.remove(path)

    def sync(self, claude, codex):
        known = {r["path"]: r for r in self.db.execute("SELECT * FROM logs")}
        for agent, p in self.files(claude, codex):
            path = str(p)
            old = known.pop(path, None)
            try:
                st = p.stat()
                if old and (old["inode"], old["size"], old["mtime"]) == (str(st.st_ino), st.st_size, st.st_mtime_ns):
                    continue
                with self.db, p.open("rb") as f:
                    self.update(path, agent, f, old, st)
            except (OSError, ValueError):
                self.missing([path])
        self.missing(known)

    @staticmethod
    def files(claude, codex):
        return files(claude, codex)

    @staticmethod
    def sid_of(path, agent, f):
        return Path(path).stem if agent == "claude" else thread_id(f)

    def update(self, path, agent, f, old, st):
        pos = 0
        # The tail at the saved boundary distinguishes an append from a log rewritten in place.
        if old and old["inode"] == str(st.st_ino) and old["size"] < st.st_size and old["pos"]:
            if same_boundary(old["tail"], boundary(f, old["pos"])):
                pos = old["pos"]
        if not pos and old:
            self.remove(path)
        f.seek(pos)
        sid = old["sid"] if pos else self.sid_of(path, agent, f)
        if not isinstance(sid, str) or not sid:
            return
        pos = f.tell()
        self.consume(path, agent, sid, self.records(f, pos, st.st_size), bool(pos))
        pos = f.tell()
        self.db.execute("INSERT OR REPLACE INTO logs VALUES(?,?,?,?,?,?,?,?)",
                        (path, agent, sid, str(st.st_ino), st.st_size, st.st_mtime_ns, pos, boundary(f, pos)))

    @staticmethod
    def records(f, pos, size):
        while pos < size:
            raw = f.readline(size - pos)
            if not raw.endswith(b"\n"):
                f.seek(pos)
                break
            try:
                rec = json.loads(raw)
            except ValueError:
                rec = None
            yield pos, rec
            pos = f.tell()

    def consume(self, path, agent, sid, records, append):
        raise NotImplementedError


class Store(LogStore):
    def __init__(self, path):
        super().__init__(path)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS lines(mid INTEGER PRIMARY KEY AUTOINCREMENT, path TEXT, role TEXT,
                                             stamp TEXT, body TEXT, folded TEXT);
            CREATE INDEX IF NOT EXISTS by_path ON lines(path,mid);
        """)
        try:
            self.db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS words USING fts5(folded,content='lines',content_rowid='mid',tokenize='trigram')")
            self.db.execute("SELECT rowid FROM words LIMIT 0")
        except sqlite3.OperationalError as exc:
            if "no such module" not in str(exc) and "no such tokenizer" not in str(exc):
                raise
            self.fts = False
            if self.db.execute("PRAGMA user_version").fetchone()[0]:
                self.db.executescript("""
                    BEGIN;
                    DROP TRIGGER IF EXISTS added;
                    DROP TRIGGER IF EXISTS removed;
                    PRAGMA user_version=0;
                    COMMIT;
                """)
        else:
            self.fts = True
            if not self.db.execute("PRAGMA user_version").fetchone()[0]:
                self.db.executescript("""
                    BEGIN;
                    INSERT INTO words(words) VALUES ('rebuild');
                    CREATE TRIGGER IF NOT EXISTS added AFTER INSERT ON lines BEGIN
                      INSERT INTO words(rowid,folded) VALUES(new.mid,new.folded);
                    END;
                    CREATE TRIGGER IF NOT EXISTS removed AFTER DELETE ON lines BEGIN
                      INSERT INTO words(words,rowid,folded) VALUES('delete',old.mid,old.folded);
                    END;
                    PRAGMA user_version=1;
                    COMMIT;
                """)

    def remove(self, path):
        self.db.execute("DELETE FROM lines WHERE path=?", (path,))
        super().remove(path)

    def consume(self, path, agent, sid, records, append):
        for _, rec in records:
            try:
                item = message(agent, rec)
            except (TypeError, ValueError, AttributeError):
                continue
            if item:
                role, text, stamp = item
                text = text.encode("utf-8", "replace").decode()
                self.db.execute("INSERT INTO lines(path,role,stamp,body,folded) VALUES(?,?,?,?,?)",
                                (path, role, stamp, text, text.lower()))

    def matches(self, query, role="", agent="", sid="", hit=1):
        """FTS narrows candidates. Literal checks have identical semantics on SQLite without trigram."""
        words = list(dict.fromkeys(query.lower().split()))
        where, values = [], []
        terms = [w for w in words if len(w) >= 3]
        if terms and self.fts:
            where.append("mid IN (SELECT rowid FROM words WHERE words MATCH ?)")
            values.append(" AND ".join('"' + w.replace('"', '""') + '"' for w in terms))
        for word in words:
            where.append("instr(folded,?)>0")
            values.append(word)
        for key, value in (("role", role), ("agent", agent), ("sid", sid)):
            if value:
                where.append(key + "=?")
                values.append(value)
        # One representative passage per conversation. Prefer the actual phrase, then its latest occurrence.
        sql = """SELECT agent,sid,mid,role,stamp,body,phrase,n AS count FROM (
            SELECT agent,sid,mid,role,stamp,instr(folded,?)>0 AS phrase,
            count(*) OVER (PARTITION BY agent,sid) n,
            row_number() OVER (PARTITION BY agent,sid ORDER BY (instr(folded,?)>0) DESC,mid DESC) rn
            FROM lines JOIN logs USING(path) WHERE """ + (" AND ".join(where) or "1") + """
            ) JOIN lines USING(mid,role,stamp) WHERE rn=?"""
        hits = []
        for row in self.db.execute(sql, [query.lower(), query.lower(), *values, hit]):
            d = dict(row)
            body = d.pop("body")
            start = max(0, body.lower().find(words[0]) - 55) if words else 0
            d["snippet"] = ("…" if start else "") + " ".join(body[start:start + 190].split()) + ("…" if len(body) > start + 190 else "")
            hits.append(d)
        return hits

    def catalog(self):
        return self.db.execute("""SELECT agent,sid,mid,role,stamp,substr(body,1,160) snippet,
          (SELECT substr(body,1,80) FROM lines WHERE path=logs.path AND role='me' ORDER BY mid LIMIT 1) title
          FROM logs JOIN lines ON mid=(SELECT max(mid) FROM lines WHERE path=logs.path)""")

    def context(self, agent, sid, mid):
        where = " FROM lines JOIN logs USING(path) WHERE agent=? AND sid=? AND mid"
        args = (agent, sid, mid)
        if not self.db.execute("SELECT 1" + where + "=?", args).fetchone():
            return []
        sel = "SELECT mid, role, stamp, body" + where
        before = list(self.db.execute(sel + "<? ORDER BY mid DESC LIMIT 2", args))
        after = list(self.db.execute(sel + ">=? ORDER BY mid LIMIT 3", args))
        return [dict(r) for r in before[::-1] + after]
