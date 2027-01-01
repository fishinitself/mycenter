"""The one way Claude reads and changes the config: secrets hidden, changes merged, checked, kept in history.

Read: the config with every literal secret shown as MASK; references ("$NAME", "keychain:NAME") stay, they are not
secrets. Change: a JSON merge patch (objects merge, null removes, anything else replaces); a MASK that comes back is the
old secret again. A secret written by Claude must be a reference, never the value itself. Every write, from the
settings window or from Claude, is kept in the history with who made it and why, and can be undone.
"""
import copy, hashlib, json, os, re, threading, time
from urllib.parse import urlsplit

from . import config as cfgmod, textrules

MASK = "***"
SECRET_KEY = re.compile(r"(^|_)(password|pass|token|secret|api_?key)$", re.I)
HIST = os.path.join(cfgmod.DATA, "config-history")
KEEP = 100
_lock = threading.RLock()  # read, check the version, write: one change at a time


class Conflict(Exception):
    """The config changed since the version the change was made against."""


class Refused(Exception):
    """The change is not allowed (a literal secret from Claude, a lost secret, a broken config)."""


# ---------------------------------------------------------------- secrets

def _is_secret(key, value, parent_key=""):
    if not isinstance(value, str) or not value:
        return False
    if SECRET_KEY.search(key or ""):
        return not cfgmod.is_ref(value)
    return parent_key == "ical" and key == "url" and not cfgmod.is_ref(value)  # a calendar's secret address


def _mask_url(u):
    p = urlsplit(u)
    return f"{p.scheme}://{p.netloc}/{MASK}" if p.netloc else MASK


def redact(cfg, _parent=""):
    """The config as Claude may see it."""
    if isinstance(cfg, dict):
        out = {}
        for k, v in cfg.items():
            if _is_secret(k, v, _parent):
                out[k] = _mask_url(v) if k == "url" else MASK
            else:
                out[k] = redact(v, k if isinstance(v, (dict, list)) else _parent)
        return out
    if isinstance(cfg, list):
        return [redact(x, _parent) for x in cfg]
    return cfg


def literal_values(cfg, _parent=""):
    """The secrets written as values in a config (to scrub them from anything the board says to Claude)."""
    out = set()
    if isinstance(cfg, dict):
        for k, v in cfg.items():
            if _is_secret(k, v, _parent):
                out.add(v)
                if k == "url":
                    out.add(urlsplit(v).path)
            else:
                out |= literal_values(v, k if isinstance(v, (dict, list)) else _parent)
    elif isinstance(cfg, list):
        for x in cfg:
            out |= literal_values(x, _parent)
    return out


def scrub(obj, cfg=None):
    """obj with every literal secret of the config replaced by MASK, wherever it appears (error texts too)."""
    if cfg is None:
        try:
            cfg = cfgmod.user_config()
        except cfgmod.Unreadable:  # a file broken by hand: hide the secrets of the last good one
            cfg = cfgmod.get()
    vals = sorted((v for v in literal_values(cfg) if len(v) >= 4), key=len, reverse=True)
    if not vals:
        return obj
    text = json.dumps(obj, ensure_ascii=False)
    for v in vals:
        text = text.replace(json.dumps(v, ensure_ascii=False)[1:-1], MASK)
    return json.loads(text)


def _masked(v):
    return isinstance(v, str) and (v == MASK or v.endswith("/" + MASK))


def _ident(x):
    return next((("k", k, x[k]) for k in ("url", "user", "name", "title", "key") if isinstance(x, dict) and x.get(k)
                 and not _masked(x[k])), None)


def _match(old_list, item, i):
    """The item of the old list the new one stands for: the same url/user/name, else the same place."""
    idn = _ident(item)
    if idn:
        hit = next((o for o in old_list if _ident(o) == idn), None)
        if hit is not None:
            return hit
    return old_list[i] if i < len(old_list) else None


def unmask_item(kind, conf):
    """SEC-6: one source's values from the settings page, its *** taken back from the saved source it stands for (the
    same url, user or name); Refused when a hidden value has nothing to come from."""
    old = cfgmod.user_config().get(kind)
    if isinstance(old, list):
        old = _match(old, conf, len(old))
    return restore(conf, old, kind or "")


def restore(new, old, path=""):
    """New with every MASK taken back from old; Refused when a masked secret has nothing to come from."""
    if _masked(new):
        if not isinstance(old, str) or not old:
            raise Refused(f"{path}: the hidden value has no old value to keep; write a reference ($NAME or keychain:NAME)")
        return old
    if isinstance(new, dict):
        o = old if isinstance(old, dict) else {}
        return {k: restore(v, o.get(k), f"{path}.{k}" if path else k) for k, v in new.items()}
    if isinstance(new, list):
        o = old if isinstance(old, list) else []
        return [restore(v, _match(o, v, i), f"{path}[{i}]") for i, v in enumerate(new)]
    return new


def literal_secrets(new, old, path="", parent=""):
    """Paths where a secret is written as the value itself and differs from what was there."""
    out = []
    if isinstance(new, dict):
        o = old if isinstance(old, dict) else {}
        for k, v in new.items():
            p = f"{path}.{k}" if path else k
            if _is_secret(k, v, parent) and v != o.get(k):
                out.append(p)
            else:
                out += literal_secrets(v, o.get(k), p, k if isinstance(v, (dict, list)) else parent)
    elif isinstance(new, list):
        o = old if isinstance(old, list) else []
        for i, v in enumerate(new):
            out += literal_secrets(v, _match(o, v, i), f"{path}[{i}]", parent)
    return out


# ---------------------------------------------------------------- versions, merge, diff

def version(cfg=None):
    cfg = cfgmod.user_config() if cfg is None else cfg
    return hashlib.sha1(json.dumps(cfg, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]


def mtime_version():
    """A cheap mark of the config file that changes with each write (for the page to notice changes)."""
    try:
        st = os.stat(cfgmod.PATH)
        return f"{st.st_mtime_ns}-{st.st_size}"
    except OSError:
        return "none"


def merge(base, patch):
    """RFC 7386 JSON merge patch."""
    if not isinstance(patch, dict):
        return copy.deepcopy(patch)
    out = copy.deepcopy(base) if isinstance(base, dict) else {}
    for k, v in patch.items():
        if v is None:
            out.pop(k, None)
        else:
            out[k] = merge(out.get(k), v)
    return out


def diff(old, new, path=""):
    """[{path, old, new}] between two configs, secrets hidden."""
    old, new = redact(old) if not path else old, redact(new) if not path else new
    if isinstance(old, dict) and isinstance(new, dict):
        out = []
        for k in list(old) + [k for k in new if k not in old]:
            p = f"{path}.{k}" if path else k
            if k not in new:
                out.append({"path": p, "old": old[k], "new": None})
            elif k not in old:
                out.append({"path": p, "old": None, "new": new[k]})
            elif old[k] != new[k]:
                out += diff(old[k], new[k], p)
        return out
    return [] if old == new else [{"path": path, "old": old, "new": new}]


# ---------------------------------------------------------------- checks

KNOWN = set(cfgmod.DEFAULTS) | set(cfgmod.SOURCE_KINDS) | {"workspace", "task_prompt", "$schema"}


# The parts of the config other modules own register here, as feeds do with feed.register: their checks
# (cfg -> [{path, problem}]) and the conversions of their old forms (cfg -> cfg, as the board reads it).
CHECKS: list = []
CONVERSIONS: list = []
REFUSALS: list = []  # a change from Claude (patch -> a reason, or None) that would be dropped by a conversion: refused (CFG-21)


def check(f):
    CHECKS.append(f)
    return f


def conversion(f):
    CONVERSIONS.append(f)
    return f


PLAIN: list = []  # cfg -> cfg without what a conversion adds by default and the user did not change (written so)


def plain(f):
    PLAIN.append(f)
    return f


def refusal(f):
    REFUSALS.append(f)
    return f


def convert(cfg):
    """The config as the board reads it: every registered conversion of an old form applied."""
    for f in CONVERSIONS:
        cfg = f(cfg)
    return cfg


def _rx_ok(p):
    try:
        re.compile(p)
        return True
    except (re.error, TypeError):
        return False


_problems = {"version": None, "out": []}


def problems():
    """What is wrong with the config file now, for the page (docs/rules.md CFG-1, a file changed by hand too): it
    cannot be read, or the problems validate finds. Kept per version of the file, so the page may ask often."""
    err = cfgmod.read_error()
    if err:
        return [{"path": "", "problem": err}]
    v = mtime_version()
    if _problems["version"] != v:
        _problems.update(version=v, out=validate())
    return _problems["out"]


def _required(kind):
    from . import reference
    return [re.split(r"[.\]]", p)[-1] for p, e in reference.constrained().items() if e.get("required") and reference.section_of(p) == kind]


def _bad_values(cfg):
    """A setting the reference limits to some values (#106: "values") that has another one; null or none is its default."""
    from . import reference
    out = []
    for p, e in reference.constrained().items():
        if not e.get("values"):
            continue
        head, *rest = re.split(r"\[\]\.|\.", p)
        tops = cfg.get(head)
        insts = [(head, cfg)] if not rest else [(f"{head}[{i}]", x) for i, x in enumerate(tops)] if isinstance(tops, list) else [(head, tops)]
        for pre, x in insts:
            if not rest:
                v = x.get(head) if isinstance(x, dict) else None
            else:
                v = x
                for k in rest:
                    v = v.get(k) if isinstance(v, dict) else None
            if v not in (None, "") and v not in e["values"]:
                where = pre + "".join("." + k for k in rest)
                out.append({"path": where, "problem": "not one of: " + ", ".join(map(str, e["values"])) + " (it is " + json.dumps(v) + ")"})
    return out


def validate(cfg=None):
    """Problems of a config: [{path, problem}]. Unknown keys, wrong shapes, patterns that do not compile."""
    cfg = cfgmod.user_config() if cfg is None else cfg
    out = []
    if not isinstance(cfg, dict):
        return [{"path": "", "problem": "the config must be a JSON object"}]
    for k in cfg:
        if k not in KNOWN:
            near = [x for x in sorted(KNOWN) if x[:3] == k[:3]]
            out.append({"path": k, "problem": "unknown key" + (f" (did you mean {', '.join(near)}?)" if near else "")})
    for kind in cfgmod.SOURCE_KINDS:
        v = cfg.get(kind)
        if v is not None and not isinstance(v, (dict, list)):
            out.append({"path": kind, "problem": "a source is an object, a list of them, or null"})
        for i, x in enumerate(v if isinstance(v, list) else [v] if isinstance(v, dict) else []):
            if not isinstance(x, dict):
                out.append({"path": f"{kind}[{i}]", "problem": "a source instance is an object"})
            else:
                for key in _required(kind):  # from the reference (#106), not a list of its own here
                    if not x.get(key):
                        out.append({"path": f"{kind}[{i}].{key}" if isinstance(v, list) else f"{kind}.{key}", "problem": "missing"})
    for sec, k in (("prs", "ack_patterns"), ("prs", "bot_patterns"), ("questions", "ask_patterns"), ("questions", "bot_patterns"),
                   ("mail", "robot_patterns"), ("mail", "noise_patterns"), ("mail", "keep_patterns"), ("calendar", "join_patterns")):
        for i, p in enumerate((cfg.get(sec) or {}).get(k) or [] if isinstance(cfg.get(sec), dict) else []):
            if not _rx_ok(p):
                out.append({"path": f"{sec}.{k}[{i}]", "problem": "not a valid regular expression (it will match as plain text)"})
    for kind in ("slack", "linear"):  # a source's own ask_patterns (rules.md CONV-8)
        v = cfg.get(kind)
        for wi, w in enumerate(v if isinstance(v, list) else [v] if isinstance(v, dict) else []):
            pre = f"{kind}[{wi}]" if isinstance(v, list) else kind
            for i, p in enumerate(w.get("ask_patterns") or [] if isinstance(w, dict) and isinstance(w.get("ask_patterns"), list) else []):
                if not _rx_ok(p):
                    out.append({"path": f"{pre}.ask_patterns[{i}]", "problem": "not a valid regular expression (it will match as plain text)"})
    for li, lst in enumerate(cfg.get("lists") or [] if isinstance(cfg.get("lists"), list) else []):
        for i, p in enumerate(lst.get("ask_patterns") or [] if isinstance(lst, dict) and isinstance(lst.get("ask_patterns"), list) else []):
            if not _rx_ok(p):
                out.append({"path": f"lists[{li}].ask_patterns[{i}]", "problem": "not a valid regular expression (it will match as plain text)"})
    for li, lst in enumerate(cfg.get("lists") or [] if isinstance(cfg.get("lists"), list) else []):  # the Jira list's own
        jr = lst.get("jira_rules") if isinstance(lst, dict) and isinstance(lst.get("jira_rules"), dict) else {}  # (ex "questions")
        for k in ("ask_patterns", "bot_patterns"):
            for i, p in enumerate(jr.get(k) or [] if isinstance(jr.get(k), list) else []):
                if not _rx_ok(p):
                    out.append({"path": f"lists[{li}].jira_rules.{k}[{i}]", "problem": "not a valid regular expression (it will match as plain text)"})
    out += _bad_values(cfg)
    for f in CHECKS:  # the checks of the parts other modules own
        out += f(cfg)
    return out


# ---------------------------------------------------------------- history

def _write_hist(cfg, who, why, ver):
    cfgmod.private_dir(HIST)
    t = time.time()
    hid = time.strftime("%Y%m%d-%H%M%S", time.localtime(t)) + f"{int(t * 1e6) % 1000000:06d}"
    last = _hist_files()[:1]
    if last and last[0][:-5] >= hid:  # ids sort in the order of the changes
        hid = last[0][:-5] + "1"
    path = os.path.join(HIST, hid + ".json")
    with cfgmod.private_open(path, encoding="utf-8") as f:  # it may hold passwords
        json.dump({"id": hid, "ts": time.time(), "who": who, "why": why, "version": ver, "config": cfg}, f, ensure_ascii=False)
    files = sorted(x for x in os.listdir(HIST) if x.endswith(".json"))
    for x in files[:-KEEP]:
        os.remove(os.path.join(HIST, x))
    return hid


def _hist_files():
    try:
        return sorted((x for x in os.listdir(HIST) if x.endswith(".json")), reverse=True)
    except FileNotFoundError:
        return []


def _load(name):
    return json.loads(cfgmod.read_text(os.path.join(HIST, name)))


_seen = {"mtime": None}  # the file's time when it was last compared with the history


def _catch_up():
    """CFG-12: a change of the file by hand, not through the board, goes into the history as "by hand", so it can be
    undone like any other. Compared only when the file's time changed; called under _lock."""
    try:
        m = os.stat(cfgmod.PATH).st_mtime
    except FileNotFoundError:
        m = None
    if m == _seen["mtime"]:
        return
    files = _hist_files()
    if files:  # before the first recorded change the file is "before" (_save)
        try:
            cur = cfgmod.user_config()
        except cfgmod.Unreadable:
            return  # compared again once it can be read
        if cur != _load(files[0])["config"]:
            _write_hist(cur, "by hand", "changed in the file, not through the board", version(cur))
    _seen["mtime"] = m


def history(limit=20):
    """The latest changes, newest first: {id, ts, who, why, changes} with secrets hidden."""
    with _lock:
        _catch_up()
    files = _hist_files()[:limit + 1]
    recs = [_load(x) for x in files]
    out = []
    for i, r in enumerate(recs[:limit]):
        prev = recs[i + 1]["config"] if i + 1 < len(recs) else None
        out.append({"id": r["id"], "ts": r["ts"], "who": r["who"], "why": r["why"],
                    "changes": diff(prev, r["config"]) if prev is not None else None})
    return out


_latest = {"name": None, "rec": None}


def latest():
    """The latest change {id, ts, who, why, changes}, or None; cached until the history changes."""
    with _lock:
        _catch_up()
    files = _hist_files()
    if not files:
        return None
    if _latest["name"] != files[0]:
        h = history(1)
        _latest.update(name=files[0], rec=h[0] if h else None)
    return _latest["rec"]


def save(cfg, who="settings", why="", base=None):
    """Write the whole config; Conflict when it changed since base. Returns {version, changes, id}."""
    with _lock:
        return _save(cfg, who, why, base)


def _save(cfg, who, why, base):
    _catch_up()  # a change by hand stays a step of its own: undoing this one does not undo it
    old = cfgmod.user_config()
    if base and base != version(old):
        raise Conflict("the config changed since it was read; read it again")
    loose = textrules.loosened(old.get("text_to"), cfg.get("text_to")) if who != "settings" else []
    if loose:  # SRC-12, #411: only the user, in Settings, makes a source's text go further than its rule says
        raise Refused("only the user may loosen where a source's text goes (text_to: " + ", ".join(loose)
                      + "): they do it in Settings → Sources; adding or narrowing a rule is fine")
    for f in PLAIN:
        cfg = f(cfg, old)
    if cfg == old:
        return {"version": version(old), "changes": [], "id": None}
    if not _hist_files():  # the first change: keep what was there before, an empty config too (#808), so it undoes
        _write_hist(old, "before", "the config before the first recorded change", version(old))
    cfgmod.save_user_config(cfg)
    ver = version(cfg)
    hid = _write_hist(cfg, who, why, ver)
    return {"version": ver, "changes": diff(old, cfg), "id": hid}


def patch(p, why, base=None, who="claude"):
    """Apply a merge patch made against the hidden view. Returns {version, changes, problems, id}."""
    with _lock:
        return _patch(p, why, base, who)


def drafted(p, who="claude"):
    """CFG-25: the config a patch would make, as the board reads it (the defaults under it), and its new problems;
    nothing is saved. Refused as patch would refuse it."""
    if not isinstance(p, dict):
        raise Refused("the patch must be a JSON object")
    if who == "claude":
        why_not = [r for r in (f(p) for f in REFUSALS) if r]
        if why_not:
            raise Refused("; ".join(why_not))
    old = cfgmod.user_config()
    new = restore(merge(redact(old), p), old)
    for k in cfgmod.NULL_OFF:
        if k in p and p[k] is None:
            new[k] = None
    new = convert(new)
    loose = textrules.loosened(old.get("text_to"), new.get("text_to")) if who != "settings" else []
    if loose:  # #411: refused as the patch would be
        raise Refused("only the user may loosen where a source's text goes (text_to: " + ", ".join(loose) + "): in Settings")
    before = {(x["path"], x["problem"]) for x in validate(old)}
    return {**copy.deepcopy(cfgmod.DEFAULTS), **new}, [x for x in validate(new) if (x["path"], x["problem"]) not in before]


def drafted_whole(cfg):
    """CFG-25: a whole config from Settings as the board would read it once saved, and its new problems; nothing saved."""
    if not isinstance(cfg, dict):
        raise Refused("the config must be a JSON object")
    old = cfgmod.user_config()
    new = convert(restore(cfg, old))  # SEC-6: the page holds *** where a secret is
    before = {(x["path"], x["problem"]) for x in validate(old)}
    return {**copy.deepcopy(cfgmod.DEFAULTS), **new}, [x for x in validate(new) if (x["path"], x["problem"]) not in before]


def _patch(p, why, base, who):
    if not isinstance(p, dict):
        raise Refused("the patch must be a JSON object")
    if not (why or "").strip():
        raise Refused("say why: the reason goes into the history")
    old = cfgmod.user_config()
    if base and base != version(old):
        raise Conflict("the config changed since it was read; read it again")
    if who == "claude":  # CFG-21: what the board would drop is refused, not saved as if it took
        why_not = [r for r in (f(p) for f in REFUSALS) if r]
        if why_not:
            raise Refused("; ".join(why_not))
    new = restore(merge(redact(old), p), old)
    for k in cfgmod.NULL_OFF:  # CFG-19: {"github": null} switches GitHub off, as in the file, not back to its default
        if k in p and p[k] is None:
            new[k] = None
    new = convert(new)  # stored as the board reads it and Settings saves it (an old "questions" section becomes a list...)
    lit = literal_secrets(new, old)
    if who == "claude" and lit:
        raise Refused("secrets must be references ($NAME or keychain:NAME), not values: " + ", ".join(lit))
    probs = validate(new)
    before = {(x["path"], x["problem"]) for x in validate(old)}
    fresh = [x for x in probs if (x["path"], x["problem"]) not in before]
    if fresh and any("unknown key" in x["problem"] or "must be" in x["problem"] for x in fresh):
        raise Refused("the change breaks the config: " + "; ".join(f"{x['path']}: {x['problem']}" for x in fresh))
    if new == old:
        return {"version": version(old), "changes": [], "problems": probs, "id": None}
    r = _save(new, who, why.strip(), None)
    return {**r, "problems": probs}


def undo(hid=None, who="undo"):
    """Take back change hid (the latest when None) and only it (CFG-20): what later changes did stays; refused when a
    later change touched the same setting."""
    with _lock:
        return _undo(hid, who)


def rollback(hid, who="undo"):
    """Bring back the whole config as it was before change hid: later changes go too (CFG-20)."""
    with _lock:
        target, prev = _pair(hid)
        return _save(prev["config"], who, f"back to before {target['id']}: {target['why']}", None)


def _pair(hid):
    """(the change hid, or the latest, and the step before it) from the history."""
    _catch_up()
    files = _hist_files()
    if hid:
        names = [x for x in files if x == hid + ".json"]  # exactly: two changes in one clock tick get ids X and X1 (CFG-10)
        if not names:
            raise Refused(f"no change {hid} in the history")
        i = files.index(names[0])
    else:
        i = 0
    if i + 1 >= len(files):
        raise Refused("nothing before that change to go back to")
    return _load(files[i]), _load(files[i + 1])


_GONE = object()  # a key that is not there


def _steps(a, b, path=()):
    """[(path, a's value, b's value)] of the settings that differ: dicts key by key, lists of one length item by item
    (an edit of one item and a later edit of another do not touch), anything else whole."""
    if isinstance(a, dict) and isinstance(b, dict):
        return [x for k in list(a) + [k for k in b if k not in a] for x in _steps(a.get(k, _GONE), b.get(k, _GONE), path + (k,))]
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return [x for i, (u, v) in enumerate(zip(a, b)) for x in _steps(u, v, path + (i,))]
    return [] if a == b else [(path, a, b)]


def _at(c, path):
    for k in path:
        if isinstance(c, dict) and k in c:
            c = c[k]
        elif isinstance(c, list) and isinstance(k, int) and k < len(c):
            c = c[k]
        else:
            return _GONE
    return c


def _put(c, path, v):
    for k in path[:-1]:
        c = c.setdefault(k, {}) if isinstance(c, dict) else c[k]
    if v is _GONE:
        c.pop(path[-1], None)
    else:
        c[path[-1]] = copy.deepcopy(v)


_WHO = ("id", "name", "url", "ews_url", "base", "host", "user", "instance")  # what tells one list item (a server) from another


def _moved(cur, target, path):
    """CFG-20 (#808): whether a list on the path is no longer the list this change was made on: its length changed
    (an item added or removed, so the same index is another item), or the item at the index is another one (its url,
    name or user differ: the items were reordered)."""
    for k in range(len(path) - 1):
        a, b = _at(target, path[:k + 1]), _at(cur, path[:k + 1])
        if isinstance(a, list) and isinstance(path[k + 1], int):
            if not isinstance(b, list) or len(a) != len(b):
                return True
            ta, tb = a[path[k + 1]], b[path[k + 1]] if path[k + 1] < len(b) else _GONE
            if isinstance(ta, dict) and (not isinstance(tb, dict) or any(ta.get(w) != tb.get(w) for w in _WHO if w in ta)):
                return True
    return False


def _pstr(path):
    return "".join(f"[{k}]" if isinstance(k, int) else ("." if i else "") + str(k) for i, k in enumerate(path))


def _undo(hid, who):
    target, prev = _pair(hid)
    cur = copy.deepcopy(cfgmod.user_config())
    steps = _steps(prev["config"], target["config"])
    clash = [_pstr(p) for p, before, after in steps  # a later change of it, or of the setting that holds it
             if _at(cur, p) != after or before is not _GONE and len(p) > 1 and not isinstance(_at(cur, p[:-1]), (dict, list, type(_GONE)))
             or _moved(cur, target["config"], p)]
    if clash:
        raise Refused(f"a later change touched {', '.join(clash)}: undo that one first, or bring back the whole config as "
                      f"it was before this change (rollback {target['id']}), which takes the later changes back too")
    for p, before, _ in steps:
        _put(cur, p, before)
    return _save(cur, who, f"undo {target['id']}: {target['why']}", None)
