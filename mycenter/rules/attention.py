"""Attention rules: where the user wants to look, across feeds. Merge requirements stay with the platforms; these
rules only move items within the "Radar" column.

"Rules for all lists": they apply to every feed and to the items of every list, before a list's own rules.
Config "attention": {"rules": [{"source": "prs", "where": ..., "who": ..., "key": ..., "text": ..., "state": ...,
"older_than": days, "newer_than": days, "action": "me" | "fyi" | "hide", "note": ...}]}.

The first rule that matches an item decides. A condition is a pattern or a list of them (any matches; see
patterns.py); "source" is a feed name, a list's title ("Jira"), or a list of them; "state" is how the board itself filed the item, in the
values of that source (STATES). A rule with no condition at all is skipped.
- me: into the tiles of "Radar" even when the board decided otherwise;
- fyi: out of the tiles, still in its list;
- hide: out of the column, into its "hidden by rules" pill.

Rules are applied when items leave the server: each feed keeps its own classification, and an item gets
attn = {"action", "index", "rule"} (or None). Each source registers how its items look to the rules (register).
"""
import json, re, threading, time

from ..settings import config as cfgmod
from ..settings import confgate
from . import patterns

ACTIONS = ("me", "fyi", "hide")
CONDS = ("where", "who", "key", "text", "state")
STATES = {  # how each source files its items, for validation and the editor
    "prs": ["me", "incomplete", "checks", "review", "ready", "waiting_author", "team", "bot", "done"],
    "questions": ["me", "fyi"],
    "calendar": [],
    "issues": ["me", "assigned", "mine", "involved"],
    "slack": ["me", "dm", "mention", "thread"],
    "teams": ["me", "chat", "mention", "thread"],
    "linear": ["me", "inbox", "assigned"],
    # an item of a list: the source's verdict ("me" when it waits for me, as Jira news and GitHub issues named it) or its news
    "lists": ["me", "fyi", "assigned", "mine", "involved", "new", "comments", "status"],
}
SOURCES = tuple(STATES)
_views = {}  # source -> item -> {where, who, key, text, state, ts}
_aliases = {}  # source -> item -> other names a rule's "source" may give it (a list's title; the feed it replaced)
_cache = {"version": None, "compiled": None}
_lock = threading.Lock()


def register(source, view):
    """How a source's items look to the rules: view(item) -> {where, who, key, text, state, ts (epoch seconds)}."""
    _views[source] = view


def rules(cfg=None):
    a = (cfg if cfg is not None else cfgmod.get()).get("attention")
    rs = a.get("rules") if isinstance(a, dict) else None
    return [r for r in rs if isinstance(r, dict)] if isinstance(rs, list) else []


def aliases(source, fn):
    """Other names for the items of a source: a rule for "Jira" (a list's title) or "questions" (the feed that list
    replaced) applies to them as one for "lists" does."""
    _aliases[source] = fn


def _names(source, item):
    try:
        return {source, *(_aliases[source](item) if source in _aliases else ())}
    except Exception:
        return {source}


def epoch(v):
    """An ISO time or epoch seconds as epoch seconds (None when unknown)."""
    if isinstance(v, (int, float)):
        return float(v) or None
    if isinstance(v, str) and v:
        try:
            import datetime as dt
            return dt.datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
    return None


def compile_rules(rs):
    out = []
    for i, r in enumerate(rs):
        if r.get("action") not in ACTIONS:
            continue
        srcs = patterns.vals(r.get("source"))
        conds = {k: patterns.rx(r.get(k)) for k in CONDS if patterns.vals(r.get(k))}
        ages = {k: float(r[k]) for k in ("older_than", "newer_than") if isinstance(r.get(k), (int, float))}
        if not (srcs or conds or ages):
            continue  # a rule not filled in matches nothing
        out.append((i, set(srcs), conds, ages, r))
    return out


def _compiled():
    from ..settings import confgate
    v = confgate.mtime_version()
    with _lock:
        if _cache["version"] != v:
            _cache.update(version=v, compiled=compile_rules(rules()))
        return _cache["compiled"]


def decide(source, view, compiled, now=None):
    """(index, rule) of the first rule that matches, or None."""
    now = now or time.time()
    names = source if isinstance(source, (set, frozenset)) else {source}  # a source and the item's other names
    for i, srcs, conds, ages, r in compiled:
        if srcs and not (srcs & names):
            continue
        if any(not rx.search(str(view.get(k) or "")) for k, rx in conds.items()):
            continue
        ts = view.get("ts")
        if "older_than" in ages and not (ts and now - ts > ages["older_than"] * 86400):
            continue
        if "newer_than" in ages and not (ts and now - ts < ages["newer_than"] * 86400):
            continue
        return i, r
    return None


HITS: dict = {}  # CFG-27: a rule's fingerprint -> when it last decided a real item (not a draft's)


def fingerprint(rule):
    """A rule by its conditions and action, its note aside: rules move when one is put first."""
    return json.dumps({k: v for k, v in (rule or {}).items() if k != "note"}, sort_keys=True, ensure_ascii=False)


def _attn(source, item, compiled, now):
    view = _views.get(source)
    if not view or not compiled:
        return None
    hit = decide(_names(source, item), view(item), compiled, now)
    if not hit:
        return None
    i, r = hit
    if not cfgmod.drafting():
        HITS[fingerprint(r)] = now
    return {"action": r["action"], "index": i, "note": r.get("note") or ""}


def annotate(source, items, compiled=None):
    """Copies of the items, each with attn (the rule that decided where it goes, or None)."""
    compiled = _compiled() if compiled is None else compiled
    now = time.time()
    return [{**it, "attn": _attn(source, it, compiled, now)} for it in items]


def explain(source, item):
    """For explain-*: how the item looks to the rules and which rule, if any, decides."""
    view = _views.get(source)
    if not view:
        return None
    v = view(item)
    hit = decide(_names(source, item), v, _compiled())
    return {"seen_as": {k: v.get(k) for k in CONDS}, "rule": ({"index": hit[0], **hit[1]} if hit else "no rule"),
            "note": "attention rules (config attention.rules) move items within Radar: me, fyi, hide; the first match decides"}


_sources = {}  # source -> () -> its current items, for preview


def items_of(source, fn):
    _sources[source] = fn


def preview(candidate):
    """What a set of rules would change: per source, the items whose action would differ from now."""
    new, cur, now = compile_rules(candidate if isinstance(candidate, list) else []), _compiled(), time.time()
    out = {}
    for source, fn in _sources.items():
        try:
            items = fn()
        except Exception:
            continue
        view = _views.get(source)
        changed = []
        for it in items:
            a, b = _attn(source, it, cur, now), _attn(source, it, new, now)
            if (a or {}).get("action") != (b or {}).get("action"):
                v = view(it)
                changed.append({"key": v.get("key"), "text": (v.get("text") or "")[:120], "who": v.get("who"),
                                "from": (a or {}).get("action") or "board", "to": (b or {}).get("action") or "board"})
        if changed:
            out[source] = changed
    return out


@confgate.check
def validate(cfg):
    """Problems of the attention rules, as confgate.validate reports them."""
    out = []
    a = cfg.get("attention")
    if a is None:
        return out
    rs = a.get("rules") if isinstance(a, dict) else None
    if not isinstance(rs, list):
        return [{"path": "attention.rules", "problem": "a list of rules"}]
    titles = {(x.get("title") or "").strip() for x in confgate.convert(cfg).get("lists") or [] if isinstance(x, dict) and not x.get("builtin")} - {""}
    for i, r in enumerate(rs):
        p = f"attention.rules[{i}]"
        if not isinstance(r, dict):
            out.append({"path": p, "problem": "a rule is an object"})
            continue
        if r.get("action") not in ACTIONS:
            out.append({"path": p + ".action", "problem": "one of " + ", ".join(ACTIONS)})
        srcs = patterns.vals(r.get("source"))
        for s in srcs:
            if s not in SOURCES and s not in titles:
                out.append({"path": p + ".source", "problem": f"{s!r} is not one of {', '.join(SOURCES)} nor the title of a list"})
        for st in patterns.vals(r.get("state")):
            allowed = set().union(*(STATES.get("lists" if s in titles else s, []) for s in srcs)) if srcs else {"me"}
            if not re.fullmatch(r"[\w|^$()]+", st) or not any(re.fullmatch(st, x) for x in allowed):
                out.append({"path": p + ".state", "problem": f"{st!r} matches no state of {', '.join(srcs) or 'every source (only me)'}: "
                                                              + ", ".join(sorted(allowed))})
        for k in CONDS:
            for x in patterns.vals(r.get(k)):
                if not patterns.valid(x):
                    out.append({"path": f"{p}.{k}", "problem": f"{x!r} is not a valid regular expression (matches as plain text)"})
        for k in ("older_than", "newer_than"):
            if k in r and not isinstance(r[k], (int, float)):
                out.append({"path": f"{p}.{k}", "problem": "a number of days"})
        unknown = set(r) - {"source", "action", "note", "older_than", "newer_than", *CONDS}
        if unknown:
            out.append({"path": p, "problem": "unknown keys: " + ", ".join(sorted(unknown))})
        if not (srcs or any(patterns.vals(r.get(k)) for k in CONDS) or any(k in r for k in ("older_than", "newer_than"))):
            out.append({"path": p, "problem": "no conditions: the rule matches nothing and is skipped"})
    return out
