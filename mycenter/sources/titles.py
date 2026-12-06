"""The titles of the issues and pull requests a card shows (CARD-23): each issue's summary and status from its Jira,
fetched in the background in batches, and each pull request's title and state by its link (for one that is not on the
board's list), kept for an hour. A card never waits for them: what is not known yet comes on a later refresh."""
import threading, time

from ..services import connections, issuekeys
from . import objects

TTL, RETRY = 3600, 600  # a known title is fetched again after an hour; a failed or unknown one after ten minutes
OPEN_TTL = 300  # a pull request still open is asked again sooner: merged a few minutes after, it must not show open for an hour
ENDED = {"MERGED", "CLOSED", "DECLINED"}


def _ttl(k, c):
    """How long a cached entry holds: a failed or unknown one briefly, an open pull request's state a few minutes."""
    if c.get("missing") or c.get("failed"):
        return RETRY
    if k.startswith("pr:") and (c.get("state") or "").upper() not in ENDED:
        return OPEN_TTL
    return TTL
_cache: dict = {}  # key -> {"title", "status", "done", "ts"}, {"missing": True, "ts"} (its tracker has no such issue) or {"failed": True, "ts"}
_want: set = set()
_lock = threading.Lock()
_busy = [False]


def get(keys):
    """{key: {title, status, done}} for the keys known now; the others (and the stale) are fetched in the background."""
    now, out, new = time.time(), {}, []
    with _lock:
        for k in keys:
            c = _cache.get(k)
            if c and not c.get("missing") and not c.get("failed"):
                out[k] = c
            if (not c or now - c["ts"] > _ttl(k, c)) and k not in _want:
                new.append(k)
        _want.update(new)
        start = bool(_want) and not _busy[0]
        if start:
            _busy[0] = True
    if start:
        threading.Thread(target=_run, daemon=True).start()
    return out


def missing(keys):
    """CARD-23: the keys their tracker answered it has no issue for (not a tracker that could not be asked)."""
    with _lock:
        return {k for k in keys if (_cache.get(k) or {}).get("missing")}


def get_prs(urls):
    """{url: {title, state}} for the pull requests known now; the others are looked up in the background."""
    return {k[3:]: v for k, v in get(["pr:" + u for u in urls]).items()}


def _run():
    while True:
        with _lock:
            batch = sorted(_want)[:50]
            if not batch:
                _busy[0] = False
                return
        got, failed = {}, set()
        issues = [k for k in batch if not k.startswith("pr:")]
        try:
            got.update(fetch(issues))
        except Exception:  # the tracker could not be asked: nothing is known missing, it is asked again later
            failed.update(issues)
        got.update({"pr:" + u: v for u, v in fetch_prs([k[3:] for k in batch if k.startswith("pr:")]).items()})
        now = time.time()
        with _lock:
            for k in batch:
                _cache[k] = ({**got[k], "ts": now} if k in got else {"failed": True, "ts": now} if k in failed or k.startswith("pr:")
                             else {"missing": True, "ts": now})
            _want.difference_update(batch)


def _item(o):
    return {"title": o["title"], "status": o["status"], "done": o["category"] == "done"}


def fetch_prs(urls):
    """{url: {title, state}} for the pull requests a lookup by link finds; one that fails is left out (tried again later)."""
    out = {}
    for u in urls:
        try:
            p = objects.pulls.one(u)
        except Exception:
            p = None
        if p:
            out[u] = p
    return out


def fetch(keys):
    """{key: {title, status, done}} from each key's Jira: one search per instance; a key the search does not return
    under its own name (moved to another project) is read on its own, which follows the move."""
    out, by = {}, {}
    for k in keys:
        j = issuekeys.jira_for(k)
        if j:
            by.setdefault(j["url"], (j, []))[1].append(k)
    for inst, ks in by.values():
        found = objects.jira.query(inst, "key in (%s)" % ",".join(ks), limit=len(ks), lenient=True)
        out.update({o["key"]: _item(o) for o in found if o["key"] in ks})
        for k in [k for k in ks if k not in out][:10]:
            try:
                out[k] = _item(objects.jira.issue(inst, connections.jira.get(inst, f"/rest/api/2/issue/{k}?fields={objects.jira.FIELDS}")))
            except Exception:
                pass
    return out
