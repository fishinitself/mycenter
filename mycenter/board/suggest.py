"""CFG-27: the board proposes a setting from what it sees, one at a time: rows of one author or place marked seen again
and again, a source failing for long, a rule that never decided anything, a list that finds nothing. "Not now" silences
one for a week; radar.suggest false switches them off. A proposal that is a change of the config is applied as one
change of its own in the history (CFG-20), rebuilt from the config of that moment; the rest goes to Claude.

What it counts is kept in suggest.json from this change on: a signal over days shows only after those days."""
import hashlib, json, os, threading, time

from mycenter.settings import config

PATH = os.path.join(config.DATA, "suggest.json")
DAY = 86400
WINDOW = 30 * DAY      # dismissals counted over this long
SEEN_N = 3             # rows of one author or place marked seen this many times: hide such?
FAIL_AFTER = 30 * 60   # a source failing this long
IDLE = 14 * DAY        # a rule that decided nothing for this long, a list that found nothing for this long
QUIET = 7 * DAY        # "Not now"
_lock = threading.Lock()
_cache = {"at": 0.0, "list": None, "effect": {}}
TTL = 60


def _load():
    try:
        with config.read_open(PATH) as f:
            st = json.load(f)
        return st if isinstance(st, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(st):
    tmp = PATH + ".tmp"
    with config.private_open(tmp) as f:
        json.dump(st, f)
    os.replace(tmp, PATH)


def _update(fn):
    with _lock:
        st = _load()
        out = fn(st)
        _save(st)
        return out


def on():
    return ((config.get().get("radar") or {}).get("suggest", True)) is not False


def note_seen(source, iid, now=None):
    """A row marked seen: who and where of its object, for "rows like it are marked seen again and again"."""
    from mycenter.board import fixrow
    if not source or not iid:
        return
    try:
        it = fixrow._item(source, iid)
    except Exception:
        it = None
    if it is None:
        return
    v, now = fixrow.view_of(source, it), now or time.time()
    if not v["who"] and not v["where"]:
        return

    def f(st):
        log = [x for x in st.get("seen") or [] if now - x.get("ts", 0) < WINDOW]
        st["seen"] = (log + [{"ts": now, "source": source, "id": str(iid)[:300], **v}])[-300:]
    _update(f)
    _cache["at"] = 0


def quiet(sid, now=None):
    now = now or time.time()

    def f(st):
        q = {k: u for k, u in (st.get("quiet") or {}).items() if u > now}
        q[str(sid)[:300]] = now + QUIET
        st["quiet"] = q
    _update(f)
    _cache["at"] = 0
    return {"ok": True}


def _rule_name(r):
    from mycenter.rules import attention
    keys = ["source"] + list(attention.CONDS) + ["older_than", "newer_than"]
    strip = lambda v: str(v).removeprefix("^").removesuffix("$").replace("\\", "")
    return ", ".join(f"{k}: {strip(r[k])}" for k in keys if r.get(k) not in (None, "", [])) + " → " + str(r.get("action"))


def _covered(source, v):
    """A rule already decides rows like these (or, for a mail, its sender is a robot's)."""
    from mycenter.rules import attention, patterns
    if source == "mail":
        from mycenter.sources import mail
        return any(patterns.rx(p).search(v["who"]) for p in mail.robot_senders())
    return attention.decide(source, {"who": v.get("who") or "", "where": v.get("where") or ""}, attention._compiled()) is not None


def _seen_signals(st, now):
    from mycenter.board import fixrow
    counts = {}
    for x in st.get("seen") or []:
        if now - x.get("ts", 0) >= WINDOW:
            continue
        for k in ("who", "where"):
            if x.get(k) and not (x["source"] == "mail" and k == "where"):
                key = (x["source"], k, x[k])
                counts.setdefault(key, set()).add(x.get("id"))
    out = []
    for (source, k, val), ids in sorted(counts.items(), key=lambda kv: -len(kv[1])):
        if len(ids) < SEEN_N or _covered(source, {k: val}):
            continue
        out.append({"id": f"seen:{source}:{k}:{val}", "kind": "seen", "act": "apply", "n": len(ids),
                    "args": {"source": source, "by": val if k == "who" else None, "in": val if k == "where" else None,
                             "sender": val if source == "mail" else None},
                    "patch": lambda source=source, k=k, val=val: fixrow.rule_patch(source, {k: val}, "hide", "proposed by the board")})
    return out


def _fail_signals(now):
    from mycenter.sources import feed
    out = []
    for name, s in feed.status().items():
        since = s.get("failing")
        if s.get("enabled") and since and now - since >= FAIL_AFTER:
            out.append({"id": f"fail:{name}:{int(since)}", "kind": "fail", "act": "claude",
                        "args": {"source": name, "since": since, "error": str((s.get("errors") or [""])[0])[:300]}})
    return out


def _idle_signals(st, now):
    from mycenter.rules import attention
    rules, hits, first = attention.rules(), st.setdefault("hits", {}), st.setdefault("rules", {})
    live = {attention.fingerprint(r): r for r in rules if isinstance(r, dict)}
    for fp, at in attention.HITS.items():
        hits[fp] = max(hits.get(fp, 0), at)
    for fp in live:
        first.setdefault(fp, now)
    for fp in [fp for fp in first if fp not in live]:  # a rule gone: forget it
        first.pop(fp)
        hits.pop(fp, None)
    out = []
    for fp, r in live.items():
        if now - first[fp] >= IDLE and now - hits.get(fp, 0) >= IDLE:
            out.append({"id": "idle:" + hashlib.sha1(fp.encode()).hexdigest()[:12], "kind": "idle", "act": "apply",
                        "args": {"rule": _rule_name(r), "days": int((now - max(first[fp], hits.get(fp, 0))) // DAY)},
                        "patch": lambda fp=fp: {"attention": {"rules": [x for x in attention.rules()
                                                                        if not isinstance(x, dict) or attention.fingerprint(x) != fp]}}})
    return out


def _empty_signals(now):
    from mycenter.sources import lists
    slots, out = lists._load(), []
    for lst in lists.lists():
        title = (lst.get("title") or "").strip()
        s = slots.get(title) or {}
        if s.get("first") and now - s["first"] >= IDLE and now - (s.get("found_at") or 0) >= IDLE:
            out.append({"id": f"empty:{title}", "kind": "empty", "act": "claude",
                        "args": {"list": title, "days": int((now - max(s["first"], s.get("found_at") or 0)) // DAY)}})
    return out


def signals(now=None):
    """Every proposal that holds now, the most pressing first (not filtered by "Not now")."""
    now = now or time.time()

    def f(st):
        return _fail_signals(now) + _seen_signals(st, now) + _idle_signals(st, now) + _empty_signals(now)
    return _update(f)  # the rules' first sight and hits are kept as they are counted


def _public(s):
    return {k: v for k, v in s.items() if k != "patch"}


def current(now=None):
    """{suggestion: {id, kind, act, args, n, effect?}} or {}: one at a time; its effect on the Radar for an apply."""
    if not on():
        return {}
    now = now or time.time()
    if _cache["list"] is None or now - _cache["at"] > TTL:
        _cache.update(list=signals(now), at=now)
    q = _load().get("quiet") or {}
    s = next((x for x in _cache["list"] if q.get(x["id"], 0) <= now), None)
    if not s:
        return {}
    out = _public(s)
    if s["act"] == "apply":
        e = _cache["effect"].get(s["id"])
        if not e or now - e[0] > TTL:
            from mycenter.board import preview
            r = preview.board_diff(s["patch"](), who="board")["radar"]
            e = (now, {k: r[k] for k in ("n_leave", "n_come", "leave", "come")})
            _cache["effect"] = {s["id"]: e}
        out["effect"] = e[1]
    return {"suggestion": out}


def apply(sid, why=""):
    """Apply a proposal, its patch built now from the config of now: {id} of the change in the history, or {error}."""
    from mycenter.settings import confgate
    from mycenter.sources import feed
    s = next((x for x in signals() if x["id"] == sid and x["act"] == "apply"), None)
    if not s:
        return {"error": "this proposal no longer holds"}
    try:
        r = confgate.patch(s["patch"](), why or "proposed by the board", who="board")
    except (confgate.Refused, confgate.Conflict) as e:
        return {"error": str(e)}
    _cache["at"] = 0
    feed.refresh_all()
    return {"id": r.get("id"), "version": r.get("version")}
