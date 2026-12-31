"""S-20 (#252): the Claude app's own sessions. Since app 19, a session open in the app has a Claude Code process (and a
file in ~/.claude/sessions) only while a turn runs; the app keeps its sessions in its own store, one file per session
(local_<id>.json: cliSessionId, cwd, title, isArchived, lastFocusedAt, lastActivityAt). The board reads it, never
writes it.

The board's sessions in the app: the ones it opened there and the ones that ran a turn there while the board looked
(kept in <data>/app_open.json, cli session id -> when). Such a session is live on the board while the app has it and
has not archived it; closing it on the board forgets it there (the app keeps it)."""
import glob, json, os, sys, threading, time

from ..settings import config as cfgmod

OPEN_PATH = os.path.join(cfgmod.DATA, "app_open.json")
_lock = threading.Lock()
_files: dict = {}  # path -> (mtime, the record)
_open: dict = {"loaded": False, "map": {}}


def roots():
    """Where the app keeps its Claude Code sessions, per account and organization."""
    if sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support/Claude")
    elif os.name == "nt":
        base = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "Claude")
    else:
        base = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "Claude")
    return [os.path.join(base, "claude-code-sessions")]


def records():
    """{cli session id: {"app_id", "cwd", "title", "archived", "focused", "activity"}} of the app's store (times in
    seconds); a file read again only when it changed."""
    out = {}
    seen = set()
    for root in roots():
        for path in glob.glob(os.path.join(root, "*", "*", "local_*.json")):
            seen.add(path)
            try:
                mt = os.stat(path).st_mtime
            except OSError:
                continue
            kept = _files.get(path)
            if not kept or kept[0] != mt:
                try:
                    with open(path, encoding="utf-8") as f:
                        d = json.load(f)
                except (OSError, ValueError):
                    continue
                rec = {"app_id": d.get("sessionId"), "sid": d.get("cliSessionId"), "cwd": d.get("cwd") or d.get("originCwd"),
                       "title": d.get("title") or "", "archived": bool(d.get("isArchived")),
                       "focused": (d.get("lastFocusedAt") or 0) / 1000, "activity": (d.get("lastActivityAt") or 0) / 1000,
                       "created": (d.get("createdAt") or 0) / 1000}
                _files[path] = kept = (mt, rec)
            if kept[1].get("sid"):
                out[kept[1]["sid"]] = kept[1]
    for path in [p for p in _files if p not in seen]:
        _files.pop(path, None)
    return out


def _load():
    if _open["loaded"]:
        return
    _open["loaded"] = True
    try:
        with cfgmod.read_open(OPEN_PATH) as f:
            got = json.load(f)
        if isinstance(got, dict):
            _open["map"].update({k: v for k, v in got.items() if isinstance(v, (int, float))})
    except (OSError, ValueError):
        pass


def _save():
    tmp = OPEN_PATH + ".tmp"
    try:
        with cfgmod.private_open(tmp) as f:
            json.dump(_open["map"], f)
        os.replace(tmp, OPEN_PATH)
    except OSError:
        pass


def opened():
    """The board's sessions in the app: {cli session id: since when}."""
    with _lock:
        _load()
        return dict(_open["map"])


def mark(sid, at=None):
    """The session is the board's, in the app (it opened it there, or it ran a turn there)."""
    if not sid:
        return
    with _lock:
        _load()
        if sid not in _open["map"]:
            _open["map"][sid] = at or time.time()
            _save()


def forget(sid):
    """Closed on the board: the app keeps it, the board no longer shows it."""
    with _lock:
        _load()
        if _open["map"].pop(sid, None) is not None:
            _save()


def live():
    """The board's sessions the app has now, not archived: [(cli session id, record, since)]. One the app has archived or
    dropped is forgotten."""
    mine = opened()
    if not mine:
        return []
    recs, out, gone = records(), [], []
    for sid, since in mine.items():
        r = recs.get(sid)
        if r and not r["archived"]:
            out.append((sid, r, since))
        elif r and r["archived"] or (not r and time.time() - since > 120):  # a link just sent: the app may not have it yet
            gone.append(sid)
    for sid in gone:
        forget(sid)
    return out


def wait_open(sid, since, timeout=20.0, step=0.5):
    """A resume link was sent at since: True once the app has the session and focused it after that."""
    end = time.time() + timeout
    while time.time() < end:
        r = records().get(sid)
        if r and not r["archived"] and r["focused"] >= since - 2:
            return True
        time.sleep(step)
    return False


def wait_new(cwd, since, timeout=20.0, step=0.5):
    """A new-session link for cwd was sent at since: the cli session id of the app's new session there, or None."""
    want = os.path.realpath(os.path.expanduser(cwd))
    end = time.time() + timeout
    while time.time() < end:
        for sid, r in records().items():
            if r["cwd"] and os.path.realpath(r["cwd"]) == want and r["created"] >= since - 2 and not r["archived"]:
                return sid
        time.sleep(step)
    return None
