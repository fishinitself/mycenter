"""ACT-1..ACT-4. Local evidence of agent work, independent of dialogue search and Recaps."""
import bisect
import hashlib
import json
import math
import os
import re
from collections import defaultdict
from pathlib import Path

from ..settings import config as cfgmod
from . import core, codexlog, history, marks


def db_path():
    """ARCH-8: the journal's file; this module owns it."""
    return os.path.join(cfgmod.DATA, "activity.db")


def answer(text, instructed):
    parsed = marks.parse(text) if instructed else None
    if parsed and parsed[0] == "⏳":  # a process: an external wait
        return "external"
    if parsed and parsed[0] == "👥":  # #601, #667: another person: a wait on others, no work going on
        return "others"
    lane, _ = core.classify({"entry": {"last_text": text, "turn_mark": {"mark": parsed[0]} if parsed else None}})
    return "human" if lane == "me" else "completed"


def claude(rec, state):
    kind = rec.get("type")
    msg = rec.get("message") or {}
    if kind == "attachment":
        a = rec.get("attachment") or {}
        if a.get("hookEvent") == "SessionStart":
            marks.instructed(state, str(a.get("content") or ""))
        if a.get("hookEvent") == "StopFailure":
            state.pop("candidate", None)
            yield "interrupted", None
        return
    if kind == "system" and rec.get("subtype") == "turn_duration":
        # Some Claude versions leave stop_reason null and confirm the end in a separate record.
        final = state.pop("candidate", None)
        if final:
            yield final, None
        return
    if kind not in ("assistant", "user"):
        return
    state.pop("candidate", None)
    content = msg.get("content")
    blocks = [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []
    if kind == "user":
        if core._text_of(content).startswith("[Request interrupted by user"):
            yield "interrupted", None
        elif core._is_human(rec):
            yield "started", None
        else:
            for b in blocks:
                if b.get("type") == "tool_result":
                    yield "result", b.get("tool_use_id")
    elif rec.get("isApiErrorMessage") or msg.get("model") == "<synthetic>":
        yield "interrupted", None
    else:
        calls = [b for b in blocks if b.get("type") == "tool_use"]
        for b in calls:  # ACT-2a (#667): a call that runs a subagent waits on that agent, whose own log is its work
            name = b.get("name")
            yield ("human" if name in ("AskUserQuestion", "ExitPlanMode") else "delegate" if name in ("Agent", "Task") else "tool"), b.get("id")
        if not calls and msg.get("stop_reason") in ("end_turn", "stop_sequence"):
            yield answer(core._text_of(content), state.get("on")), None
        elif not calls and core._text_of(content):
            state["candidate"] = answer(core._text_of(content), state.get("on"))


def codex(rec, state):
    p = rec.get("payload") or {}
    kind, sub = rec.get("type"), p.get("type")
    if kind == "event_msg":
        if sub == "task_started":
            state.pop("candidate", None)
            state["turn"] = p.get("turn_id")
            yield "started", None
        elif sub in ("task_complete", "turn_aborted"):
            turn = state.pop("turn", None)
            candidate = state.pop("candidate", "completed")
            if turn and p.get("turn_id") and turn != p["turn_id"]:
                yield "gap", None
            elif sub == "turn_aborted" or p.get("error"):
                yield "interrupted", None
            else:
                text = p.get("last_agent_message")
                yield (answer(text, state.get("on")) if text else candidate), None
    elif kind == "response_item":
        if sub == "message" and p.get("role") != "assistant":
            marks.instructed(state, " ".join(b.get("text", "") for b in p.get("content") or [] if isinstance(b, dict)))
        elif sub == "message" and p.get("phase") == "final_answer":
            text = codexlog._text(p.get("content"), "output_text")
            state["candidate"] = answer(text, state.get("on"))
        elif sub in ("function_call", "custom_tool_call"):
            state.pop("candidate", None)
            name = p.get("name") or ""
            yield ("human" if name.endswith(("request_user_input", "request_user_input_async")) else "tool"), p.get("call_id")
        elif sub in ("function_call_output", "custom_tool_call_output"):
            yield "result", p.get("call_id")


PR_URL = re.compile(r"https?://[^\s\"'<>)]+/pull(?:s|-requests)?/\d+")
PR_CREATE = re.compile(r"(?:^|[;&|(]\s*|\s)gh\s+pr\s+create\b")


PR_EXISTS = re.compile(r"already exists", re.I)  # #832: gh's answer when the branch has a PR: it names that one


def _pr_in(out, failed=False):
    """The URL a `gh pr create` printed; none when it failed or said the PR already exists (it names an old one)."""
    text = out if isinstance(out, str) else json.dumps(out)
    m = None if failed or PR_EXISTS.search(text) else PR_URL.search(text)
    return m.group(0) if m else None


def made_pr(agent, rec, state):
    """SUM-7 (#569): a pull request the session opened, as its URL, or None: the URL a `gh pr create` call printed, for
    either agent. Claude's pr-link record is not one: it comes whenever a PR is looked at, checked or merged."""
    if agent == "claude":
        content = (rec.get("message") or {}).get("content")
        for b in content if isinstance(content, list) else []:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_use" and b.get("name") == "Bash" and PR_CREATE.search(str((b.get("input") or {}).get("command") or "")):
                state.setdefault("prc", []).append(b.get("id"))
            elif b.get("type") == "tool_result" and b.get("tool_use_id") in state.get("prc", []):
                state["prc"].remove(b.get("tool_use_id"))
                return _pr_in(b.get("content"), bool(b.get("is_error")))
        return None
    p = rec.get("payload") or {}
    if rec.get("type") != "response_item":
        return None
    if p.get("type") in ("function_call", "custom_tool_call"):
        args = p.get("arguments") or p.get("input") or ""
        try:
            a = json.loads(args) if isinstance(args, str) and args.startswith("{") else args
        except ValueError:
            a = args
        cmd = a.get("cmd", a.get("command")) if isinstance(a, dict) else a
        cmd = " ".join(cmd) if isinstance(cmd, list) else cmd
        if isinstance(cmd, str) and PR_CREATE.search(cmd):
            state.setdefault("prc", []).append(p.get("call_id"))
    elif p.get("type") in ("function_call_output", "custom_tool_call_output") and p.get("call_id") in state.get("prc", []):
        state["prc"].remove(p.get("call_id"))
        return _pr_in(p.get("output"))
    return None


READ_VERSION = 3  # ACT-2a (#667): subagents' logs, a call that runs one is no work of its parent, 👥 its own kind;
# #832: a failed `gh pr create`, or one that said the PR exists, made no PR: the logs are read once more


def subagents(claude):
    """ACT-2a (#667): Claude's subagents' logs, beside their session's: projects/<dir>/<session>/subagents/agent-*.jsonl."""
    for p in (Path(claude).glob("projects/*/*/subagents/agent-*.jsonl") if claude else ()):
        if not p.is_symlink():
            yield "claude", p


def parent(sid):
    """The session a subagent's log belongs to ("<session>:<agent>"), or the session itself."""
    return str(sid).split(":", 1)[0]


class Store(history.LogStore):
    @staticmethod
    def files(claude, codex):
        yield from history.files(claude, codex)
        yield from subagents(claude)

    @staticmethod
    def sid_of(path, agent, f):
        p = Path(path)
        if agent == "claude" and p.parent.name == "subagents":
            return p.parent.parent.name + ":" + p.stem  # ACT-2a: a subagent of that session
        return history.LogStore.sid_of(path, agent, f)

    def __init__(self, path):
        super().__init__(path)
        fresh = not self.db.execute("SELECT 1 FROM sqlite_master WHERE name='outcomes'").fetchone()
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS readers(path TEXT PRIMARY KEY, state TEXT);
            CREATE TABLE IF NOT EXISTS events(path TEXT, offset INTEGER, seq INTEGER, at REAL, kind TEXT, call TEXT,
                                               PRIMARY KEY(path,offset,seq));
            CREATE TABLE IF NOT EXISTS links(sid TEXT, at REAL, tasks TEXT, PRIMARY KEY(sid,at));
            CREATE INDEX IF NOT EXISTS by_session ON logs(sid);
            CREATE INDEX IF NOT EXISTS event_at ON events(at);
            CREATE TABLE IF NOT EXISTS keep(id INTEGER PRIMARY KEY, days INTEGER);
            CREATE TABLE IF NOT EXISTS outcomes(path TEXT, offset INTEGER, at REAL, kind TEXT, ref TEXT,
                                                PRIMARY KEY(path,offset,kind));
        """)
        if fresh or self.db.execute("PRAGMA user_version").fetchone()[0] < READ_VERSION:
            # SUM-7 (#569), ACT-2a (#667): a journal made before outcomes, or before subagents, reads its logs once more
            with self.db:
                self.db.execute("UPDATE logs SET size=-1,pos=0")
                self.db.execute(f"PRAGMA user_version={READ_VERSION}")
        self.cutoff = None

    def retain(self, days, now):
        """ACT-13: keep `days` of history. Older events go, and a re-read log never brings them back; the last task link
        before the cut stays, so the first kept span still knows its task. A longer term re-reads the logs once."""
        self.cutoff = now - days * 86400
        with self.db:
            row = self.db.execute("SELECT days FROM keep").fetchone()
            if row and row[0] < days:
                self.db.execute("UPDATE logs SET size=-1,pos=0")
            self.db.execute("INSERT OR REPLACE INTO keep VALUES(1,?)", (days,))
            self.db.execute("DELETE FROM events WHERE at < ?", (self.cutoff,))
            self.db.execute("DELETE FROM outcomes WHERE at < ?", (self.cutoff,))
            self.db.execute("""DELETE FROM links WHERE at < :c AND at < (SELECT max(at) FROM links AS l
                               WHERE l.sid = links.sid AND l.at < :c)""", {"c": self.cutoff})
            self.db.execute("DELETE FROM events WHERE at IS NULL AND path NOT IN (SELECT path FROM events WHERE at IS NOT NULL)")
            gone = [r[0] for r in self.db.execute("SELECT path FROM logs WHERE path NOT IN (SELECT path FROM events)")
                    if not os.path.exists(r[0])]
            for path in gone:
                self.remove(path)

    def missing(self, paths):
        # A transcript may be archived, pruned by the agent or temporarily unavailable.
        pass

    def remove(self, path):
        self.db.execute("DELETE FROM events WHERE path=?", (path,))
        self.db.execute("DELETE FROM outcomes WHERE path=?", (path,))
        self.db.execute("DELETE FROM readers WHERE path=?", (path,))
        super().remove(path)

    def consume(self, path, agent, sid, records, append):
        row = self.db.execute("SELECT state FROM readers WHERE path=?", (path,)).fetchone()
        state = json.loads(row[0]) if row and append else {}
        parse = claude if agent == "claude" else codex
        sub = ":" in sid  # ACT-2a: a subagent's log is all sidechain
        for offset, rec in records:
            if isinstance(rec, dict) and ((rec.get("isSidechain") and not sub) or rec.get("isCompactSummary") or rec.get("isMeta")):
                continue
            try:
                url = isinstance(rec, dict) and made_pr(agent, rec, state)
                at = url and codexlog._ts(rec)
                if url and at is not None and (self.cutoff is None or at >= self.cutoff):
                    # ACT-1: no text in the journal: the PR as a hash, enough to count each one once
                    ref = hashlib.sha256(url.encode("utf-8", "replace")).hexdigest()
                    self.db.execute("INSERT OR IGNORE INTO outcomes VALUES(?,?,?,?,?)", (path, offset, at, "pr", ref))
            except (TypeError, ValueError, AttributeError, OSError, OverflowError):
                pass
            if sub and isinstance(rec, dict) and rec.get("isSidechain"):
                rec = {**rec, "isSidechain": False}  # ACT-2a: within its own log a subagent's task opens its work
            try:
                changes = list(parse(rec, state))
                if not changes:
                    continue
                at = codexlog._ts(rec)
            except (TypeError, ValueError, AttributeError, OSError, OverflowError):
                at = None
            if at is not None and self.cutoff is not None and at < self.cutoff:
                continue  # ACT-13: past the kept term; the reader's state still moved on
            if at is None:
                changes = [("gap", None)]
                state.pop("turn", None)
                state.pop("candidate", None)
            for seq, (kind, call) in enumerate(changes):
                token = hashlib.sha256(str(call).encode("utf-8", "replace")).hexdigest() if call else None
                self.db.execute("INSERT INTO events VALUES(?,?,?,?,?,?)", (path, offset, seq, at, kind, token))
        self.db.execute("INSERT OR REPLACE INTO readers VALUES(?,?)", (path, json.dumps(state)))

    def sync_links(self, snapshots, current, now):
        """Seed pre-existing links at first observation only. Never backdate a current assignment."""
        self.record_links(snapshots)
        known = {sid: json.loads(tasks) for sid, tasks in self.db.execute(
            "SELECT sid,tasks FROM links WHERE (sid,at) IN (SELECT sid,max(at) FROM links GROUP BY sid)")}
        self.record_links((sid, now, current.get(sid, [])) for sid in current.keys() | known.keys()
                          if known.get(sid, []) != current.get(sid, []))

    def record_links(self, snapshots):
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO links VALUES(?,?,?)",
                                ((sid, at, json.dumps(tasks)) for sid, at, tasks in snapshots))

    def _read(self, sid, start=None, end=None):
        """ACT-14 (#797): with a range, only the logs with an event in it or on both sides of it, each whole (a span is
        paired inside its log, so a log read whole pairs as in an unbounded read); the rest never leave SQLite. #832:
        also a log that ended before the range waiting for the user (its wait is still open); one copy of a session's
        log is chosen first, the range applies to it (a copy never depends on the range). The links are the session's
        and its parent's (a subagent works under its session's task, ACT-2a)."""
        links = defaultdict(list)
        lw, la = (" WHERE sid IN (?,?)", (sid, parent(sid))) if sid else ("", ())
        for row in self.db.execute("SELECT * FROM links" + lw + " ORDER BY at", la):
            links[row["sid"]].append((row["at"], json.loads(row["tasks"])))
        where, args = (" WHERE sid=?", (sid,)) if sid else ("", ())
        ranged, rargs = "", ()
        if start is not None or end is not None:
            lo, hi = -math.inf if start is None else start, math.inf if end is None else end
            # one pass over the events; an earlier log's last record (by the key, its order) only for those that ended before
            ranged = """ AND path IN (SELECT path FROM (SELECT path, max(at) AS hi, min(at) AS lo FROM events WHERE at IS NOT NULL
                GROUP BY path) g WHERE hi >= ? AND lo < ? OR hi < ? AND (SELECT kind FROM events e WHERE e.path = g.path
                ORDER BY offset DESC, seq DESC LIMIT 1) = 'human' OR hi < ? AND hi >= ? AND (SELECT kind FROM events e
                WHERE e.path = g.path ORDER BY offset DESC, seq DESC LIMIT 1) IN ('external', 'others'))"""
            rargs = (lo, hi, lo, lo, lo - OPEN_BEFORE)
        # A rollout can exist at its original and archived locations. Read one copy per session.
        sql = """WITH copies AS (
            SELECT agent,sid,path,row_number() OVER (
                PARTITION BY agent,sid ORDER BY mtime DESC,size DESC,path
            ) AS priority FROM logs""" + where + """)
            SELECT agent,sid,events.* FROM copies JOIN events USING(path)
            WHERE priority=1""" + ranged + " ORDER BY path,offset,seq"
        return links, self.db.execute(sql, args + rargs)

    def prs(self, start, end):
        """SUM-7 (#569): the pull requests opened in [start, end): {hash: (sid, at)}, each once, at its first record in
        the journal."""
        rows = self.db.execute("""SELECT o.ref, l.sid, min(o.at) AS at FROM outcomes o JOIN logs l USING(path)
                                  WHERE o.kind='pr' GROUP BY o.ref HAVING min(o.at) >= ? AND min(o.at) < ?""", (start, end))
        return {r["ref"]: (r["sid"], r["at"]) for r in rows}

    def events(self, start=None, end=None, sid=None, task=None):
        """UTC epoch seconds, half-open range. Undated gaps appear in unbounded reads."""
        links, rows = self._read(sid, start, end)
        out = []
        for row in rows:
            at = row["at"]
            if in_range(at, start, end):
                tasks = assigned(_history(links, row["sid"]), at)
                if not task or task in tasks:
                    out.append(dict(row, tasks=tasks))
        return sorted(out, key=lambda e: e["at"] if e["at"] is not None else float("inf"))

    def intervals(self, start=None, end=None, sid=None, task=None):
        """Pair boundaries in source order before clipping or filtering by task."""
        links, rows = self._read(sid, start, end)
        out = []
        for event, stop, kind, wait in spans(rows):
            at = event["at"]
            history_rows = _history(links, event["sid"])
            base = {k: event[k] for k in ("agent", "sid", "path", "offset")}
            if kind.startswith("gap"):  # #832: a wait for the user still open (its log's end) from before the range too
                if not task and (in_range(at, start, end) or kind in OPEN_WAITS and start is not None and at is not None and at < start):
                    out.append(dict(base, kind="gap", start=at, end=None, tasks=[], complete=False,
                                    open=kind[4:] or None))
                continue
            left = max(at, start) if start is not None else at
            right = min(stop, end) if end is not None else stop
            if right <= left:
                continue
            cuts = [t for t, _ in history_rows if left < t < right]
            for a, b in zip([left, *cuts], [*cuts, right]):
                tasks = assigned(history_rows, a)
                if not task or task in tasks:  # #836: "whole": the span's own bounds, before a link or the range cut it
                    out.append(dict(base, kind=kind, start=a, end=b, tasks=tasks, complete=True,
                                    whole=wait["whole"] if wait else (at, stop), **({"by": wait["by"]} if wait else {})))
        return sorted(out, key=lambda i: i["start"] if i["start"] is not None else float("inf"))


# #832: a wait for me still open from before a range, however old; #863: one on a process or on others only from the
# day before it (the process is long over by then; reading every old log that ended so would read them all)
OPEN_WAITS = ("gap:human", "gap:external", "gap:others")
OPEN_BEFORE = 86400


def _history(links, sid):
    """#832: a session's links over time; a subagent's are its session's (ACT-2a), its own sid kept for parallel work."""
    return links[sid] if sid in links else links.get(parent(sid), [])


def assigned(links, at):
    if at is None:
        return []
    i = bisect.bisect_left(links, (at,))
    if i < len(links) and links[i][0] == at:
        return links[i][1]
    return links[i - 1][1] if i else []


def in_range(at, start, end):
    if at is None:
        return start is None and end is None
    return (start is None or start <= at) and (end is None or at < end)


def spans(rows):
    """Never infer work between two starts, across damaged records or beyond the last event. -> [(event, stop, kind,
    wait)]. #859: wait is a wait for me's own: {"whole": (its start, its end), "by"}, the same for each of its pieces
    (another call's result cuts it, the wait goes on); "by" is what ended it: "prompt" (my prompt), "answer" (my
    answer to its question: the question call's result), "agent" (the agent went on by itself), None (not known: the
    log broke or ended)."""
    out, held = [], []
    previous = None
    pending = {}
    kind = None

    def close(by, stop=None):
        if held:
            whole = (held[0][0]["at"], stop if stop is not None else held[-1][1])
            out.extend((e, t, "human", {"whole": whole, "by": by}) for e, t in held)
            held.clear()

    def emit(event, stop, k):
        if k == "human" and stop is not None:
            held.append((event, stop))
        else:
            close(None)
            out.append((event, stop, k, None))
    for row in rows:
        new, call = row["kind"], row["call"]
        if previous is not None and previous["path"] != row["path"]:  # a log's end, as at the very end below
            emit(previous, None, "gap:" + (kind or ""))
            previous = None
            pending.clear()
        if previous is not None:
            broken = (new == "gap" or row["at"] < previous["at"] or
                      (new == "started" and kind not in ("human", "external", "others")) or
                      (new == "result" and call not in pending))
            if broken:
                emit(previous, None, "gap")
                pending.clear()
            else:
                emit(previous, row["at"], kind)
        elif new not in ("started", "gap"):
            emit(row, None, "gap")
        if new == "gap" and previous is None:
            emit(row, None, "gap")
        if new in ("completed", "interrupted", "gap"):
            close("agent" if new == "completed" else None, row["at"])
            previous = None
            pending.clear()
            continue
        if new == "started":
            pending.clear()
        elif new == "result":
            pending.pop(call, None)
        elif new in ("tool", "delegate") or (new == "human" and call):
            pending[call] = new
        if pending:  # ACT-2a: waiting only on subagents is no work of its own
            kind = "human" if "human" in pending.values() else "tool" if "tool" in pending.values() else "delegate"
        else:
            kind = new if new in ("human", "external", "others") else "work"
        if kind != "human" or new == "started":  # the wait for me ended here; a result that ends it is its question's
            close("prompt" if new == "started" else "answer" if new == "result" else "agent", row["at"])
        previous = row
    if previous is not None:  # the end: still open; "gap:human" keeps what it is open as (SUM-1, a wait for me now)
        emit(previous, None, "gap:" + (kind or ""))
    close(None)
    return out
