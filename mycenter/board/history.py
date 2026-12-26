"""PANE-11..PANE-13: local history, requested only while the search window is open."""
import os
import threading
import time
from contextlib import closing

from .. import agents
from ..rules import find
from ..services import connections
from ..sessions import actions, fit, focus, history
from ..settings import config
from . import base

_lock = threading.Lock()
_scanning = False
_scanned = 0.0
_source = None
_failed = False


def scan(path, home):
    global _scanning, _scanned, _failed, _source
    failed = True
    try:
        with closing(history.Store(path)) as db:
            db.sync(*home)
        failed = False
    finally:
        with _lock:
            _scanned, _scanning, _failed, _source = time.monotonic(), False, failed, home


def request(body):
    global _scanning
    # #444: each agent's history only while it is on
    home = (config.CLAUDE_HOME if agents.claude.on() else None, connections.codex.home() if agents.codex.on() else None)
    path = os.path.join(config.DATA, "dialogue.db")
    with _lock:
        if _scanning:
            return {"building": True}
        if not _scanned or _source != home or time.monotonic() - _scanned > 5:
            _scanning = True
            threading.Thread(target=scan, args=(path, home), daemon=True).start()
            return {"building": True}
        if _failed:
            return {"failed": True}
    with closing(history.Store(path)) as db:
        return results(db, body, bool(home))


def parse(text):
    opts, words = {}, []
    for word in text.strip().split():
        key, sep, val = word.lower().partition(":")
        if sep and val in {"agent": ("claude", "codex"), "from": ("me", "agent"), "is": ("live", "archived")}.get(key, ()):
            opts[key] = val
        else:
            words.append(word)
    return " ".join(words), opts


def results(db, body, codex):
    q, opts = parse(str(body.get("q") or "")[:300].replace("\0", ""))
    role, agent = opts.get("from", ""), opts.get("agent", "")
    sid = body.get("sid")
    if sid:
        provider = body.get("agent")
        if provider not in (("claude", "codex") if codex else ("claude",)):
            return {"messages": []}
        mid = int(body.get("mid") or 0)
        if type(body.get("at")) in (int, float):
            mid = db.nearest(provider, sid, body["at"])
        elif body.get("hit"):
            hits = db.matches(q, role, provider, sid, max(1, int(body["hit"])))
            if not hits:
                return {"messages": []}
            mid = hits[0]["mid"]
        return {"messages": db.context(provider, sid, mid), "mid": mid}

    live = {(s.get("agent", "claude"), s["entry"]["id"]): s for s in agents.live_sessions(base.INDEX)}
    with base.INDEX.lock:
        entries = base.INDEX.entries.copy()
    state = actions.load_state()
    tasks = base.linked_keys(state)
    hits = {(m["agent"], m["sid"]): m for m in db.matches(q, role, agent)} if q or role else {}
    rows = {(r["agent"], r["sid"]): dict(r) for r in db.catalog()}
    for key in live:
        rows.setdefault(key, {})
    out = []
    for key, row in rows.items():
        name, ident = key
        if (name == "codex" and not codex) or (agent and agent != name):
            continue
        s = live.get(key, {})
        scope = "live" if s else "archived"
        if opts.get("is", scope) != scope or body.get("scope") not in (None, "all", scope):
            continue
        e = s.get("entry") or {}
        p = entries.get(ident)  # #376: the index holds either agent's closed sessions (CX-23)
        past = p if p and (getattr(p, "agent", None) or "claude") == name else None
        if past and not e:
            e = past.to_dict()
        title = (s.get("name") or state.get("titles", {}).get(ident) or e.get("title") or e.get("ai_title")
                 or row.get("title") or e.get("first_prompt") or ident)
        goal = focus.current_goal(e) if s else ""
        names = " ".join(filter(None, [title, goal, e.get("branch"), *(e.get("keys") or []),
                                        *(e.get("prs") or []), *(e.get("pr_links") or []), *tasks.get(ident, [])]))
        extra = " ".join(filter(None, [e.get("cwd"), e.get("away"), *(n.get("text") for n in state.get("notes", {}).get(ident, []))]))
        match = hits.get(key)
        how = find.hit(q, names, extra)
        if not match and (not how or role):
            continue
        score = 0
        if q:
            score = (100 if how == 2 or title.lower() == q.lower() else 85 if q.lower() in names.lower()
                     else 75 if how else 60 if match and match["phrase"] else 50)
        item = match or row
        excerpt = item.get("snippet", "") if match or not goal else goal
        out.append({"agent": name, "sid": ident, "scope": scope, "title": title[:160], "score": score,
                    "stamp": item.get("stamp") or e.get("last_ts") or "", "mid": item.get("mid"),
                    "role": item.get("role") if match or not goal else "agent", "count": item.get("count", 0), "snippet": excerpt,
                    # AG-3 (#376): what its agent can do with a closed session, as the archive's cards say
                    **({"caps": sorted(agents.of({"agent": name}).closed_capabilities()),
                        "handover": bool(past) and name == "claude" and fit.handover(past)} if scope == "archived" else {})})  # W-10 (#496)
    out.sort(key=lambda r: (r["score"], r["stamp"]), reverse=True)
    limit = min(200, max(1, int(body.get("limit") or 30)))
    offset = max(0, int(body.get("offset") or 0))
    page = out[offset:offset + limit]
    if body.get("scope") == "all":
        # Five results and one sentinel for each section, even with many hits in the other.
        page = [r for scope in ("live", "archived") for r in [x for x in out if x["scope"] == scope][:6]]
    return {"items": page, "total": len(out), "query": q, "filters": opts}
