"""Builds: the CI layer's feed (docs/rules.md, Builds). Every connection of a CI kind the layer has an adapter for
(mycenter/sources/ci) is read for my builds; rules/builds.py decides whose each is and whether it waits for me. One
item per configuration and branch, its newest build: a failure that waits for me is "me" (on the Radar, CI-6); a build
that runs or waits for another's decision is "machine" (CI-8); one that waits for a decision I can make is "me"
(CI-7); the rest of mine are "done", so a passed build takes its failure's row away with news.

A feed in the common item format (see feed.py)."""
import re, threading, time
from typing import Any, Callable, Dict, List

from ..rules import builds as rules
from ..settings import config as cfgmod, confgate
from . import feed
from .ci import ADAPTERS, each, gitea, github, gitlab, jenkins, teamcity  # noqa: F401  each registers its adapter

GROUPS = ["me", "machine", "done"]
DAYS = 7  # a build older than this is not shown
KEY = re.compile(r"[A-Z][A-Z0-9]+-\d+")

_lock = threading.Lock()
_state: Dict[str, Any] = {"items": [], "ts": 0, "errors": []}


BRANCHES: Callable[[], List[str]] = lambda: []  # CI-5: the branches of my sessions; the board sets it (boot.py), not a source
REPOS: Callable[[], List[tuple]] = lambda: []  # (GitHub "owner/name", branch) of my sessions, the same way
PROJECTS: Callable[[], List[tuple]] = lambda: []  # (a GitLab's or a Gitea's URL, the project's path, branch) of my sessions


def repos_of(kind: str, conn: dict, repos: List[tuple], projects: List[tuple]) -> List[tuple]:
    """The (repository, branch) of my sessions that live on this connection's server: GitHub's, a GitLab's, a Gitea's."""
    if kind == "github":
        return repos
    if kind == "gitlab":
        from ..services import connections as conns
        base = conns.gitlab.base(conn)
        return [(p, br) for b, p, br in projects if b == base]
    if kind == "gitea":
        from ..services import connections as conns
        base = conns.gitea.base(conn)
        return [(p, br) for b, p, br in projects if b == base]
    return []


def connections() -> List[tuple]:
    """The CI connections: each of an adapter's kind; GitHub's unless its "actions" is false (CI-13)."""
    return [(kind, c) for kind in ADAPTERS for c in cfgmod.sources(kind) if c.get("actions", True) is not False]


def enabled() -> bool:
    """On with a CI that has its own config (TeamCity, GitLab, Gitea, Jenkins), or with GitHub (on by default) once my sessions have a GitHub
    repository: a fresh board has no source of its own until one is set up (RAD-15)."""
    kinds = {k for k, _ in connections()}
    if kinds - {"github"}:
        return True
    try:
        return bool(kinds) and bool(REPOS())
    except Exception:  # noqa: BLE001  the sessions' index not ready
        return False


def _epoch(iso: Any) -> float:
    try:
        import datetime
        return datetime.datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp()  # Python 3.9 reads no "Z"
    except (TypeError, ValueError):
        return 0.0


def items_of(builds: List[dict], me: set, branches: List[str], patterns: List[str], now: float) -> List[dict]:
    out = []
    for b in rules.latest(builds):
        v = rules.verdict(b, me, branches, patterns)
        if not v["why"]:
            continue  # not mine: not on the board (a pull request's check is the PR's: CI-9)
        when = b["finished"] or b["started"] or b.get("queued")
        if when and now - _epoch(when) > DAYS * 86400:
            continue
        group = {"mine": "me", "machine": "machine"}.get(v["turn"], "done")
        k = KEY.search(b["branch"] or "")
        out.append({"id": f"{b['conn']}:{b['conf']}:{b['branch'] or '-'}", "kind": "build", "type": "build", "src": b["src"], "conn": b["conn"],
                    "key": k[0] if k else None, "where": b["project"],
                    "title": b["conf_name"] if k else f"{b['conf_name']} · {b['branch'] or '-'}",
                    "sub": " · ".join(x for x in (b["branch"], b["text"]) if x), "url": b["url"],
                    "who": b["started_by"] or (b["authors"] or [""])[0], "when": when, "group": group,
                    "urgent": v["turn"] == "mine", "sig": b["id"], "branch": b["branch"], "conf": b["conf_name"], "state": b["state"],
                    "prev": b["prev"], "reasons": v["reasons"], "decision": b.get("decision"),
                    "carry": v["turn"] == "mine",  # only what waits for me goes on a session's card
                    "why": {"mine": v["why"], "turn": v["turn"], "state": b["state"], "prev": b["prev"],
                            "shared": rules.shared(b, patterns)}})
    out.sort(key=lambda i: i["when"] or "", reverse=True)
    out.sort(key=lambda i: GROUPS.index(i["group"]))
    return out


def _sessions(read: Callable[[], List], errors: List[str]) -> List:
    """What my sessions give (their branches, repositories, projects); one that fails is said, and the others stay."""
    try:
        return read()
    except Exception as e:  # noqa: BLE001  the sessions' index not ready: none yet
        errors.append("sessions: " + cfgmod.err_text(e))
        return []


def poll():
    errors: List[str] = []
    items: List[dict] = []
    now = time.time()
    with _lock:
        prev = list(_state["items"])
    branches, repos, projects = (_sessions(f, errors) for f in (BRANCHES, REPOS, PROJECTS))
    def one(kc):
        kind, conn = kc
        cid = cfgmod.instance_id(kind, conn)
        try:
            got = ADAPTERS[kind].builds(conn, branches, repos_of(kind, conn, repos, projects))
            me = rules.me_names(got["me"], conn.get("me_emails") or [])
            return items_of(got["builds"], me, branches, conn.get("shared_branches") or [], now), None
        except Exception as e:  # SRC-10: a source's error stays its own; what it had stays
            return [i for i in prev if i["src"] == kind and i["id"].startswith(cid + ":")], f"{kind} ({cid}): " + cfgmod.err_text(e)
    for got, error in each(one, connections()):  # CI-15 (#575): the CIs at once, in their order
        items += got
        if error:
            errors.append(error)
    with _lock:
        _state.update(items=items, ts=time.time(), errors=errors)


def snapshot():
    with _lock:
        return {"items": list(_state["items"]), "groups": GROUPS, "ts": _state["ts"], "errors": list(_state["errors"]),
                "enabled": enabled()}


@confgate.check
def validate(cfg):
    """CI-13: a CI connection's me is a login, me_emails and shared_branches are lists of text, GitHub's actions on/off."""
    out = []
    for kind in ADAPTERS:
        v = cfg.get(kind)
        for i, c in enumerate(v if isinstance(v, list) else [v] if isinstance(v, dict) else []):
            if not isinstance(c, dict):
                continue
            p = f"{kind}[{i}]" if isinstance(v, list) else kind
            if c.get("me") is not None and not isinstance(c.get("me"), str):
                out.append({"path": p + ".me", "problem": "a login: text"})
            if c.get("actions") is not None and not isinstance(c.get("actions"), bool):
                out.append({"path": p + ".actions", "problem": "true or false"})
            for k in ("me_emails", "shared_branches", "jobs"):
                x = c.get(k)
                if x is not None and not (isinstance(x, list) and all(isinstance(y, str) for y in x)):
                    out.append({"path": f"{p}.{k}", "problem": "a list of text"})
    return out


def approve(item_id: str, sig: str) -> dict:
    """CI-10: the user's confirmed click on a row that waits for their approval: the build the row showed (sig: its id,
    so a newer build is not approved unseen) goes on. Only a row of this feed in the state "decide" that I can approve,
    on a CI whose adapter approves; nothing else is approved. The row leaves at once (machine), the next read confirms."""
    with _lock:
        it = next((i for i in _state["items"] if i["id"] == item_id), None)
    if not it or it.get("state") != "decide" or not (it.get("decision") or {}).get("can") or str(it.get("sig")) != str(sig):
        return {"error": "This build no longer waits for your approval"}
    for kind, conn in connections():
        cid = cfgmod.instance_id(kind, conn)
        if kind == it.get("src") and item_id.startswith(cid + ":"):  # two CIs may share a host (their ids, its name)
            ad = ADAPTERS[kind]
            need = "input" if (it.get("decision") or {}).get("kind") == "input" else "approve"
            if need not in ad.capabilities:
                return {"error": f"{kind} builds are not approved from the board"}
            try:
                ad.approve(conn, str(sig), it.get("where") or "")
            except Exception as e:  # noqa: BLE001  the CI said no: the row stays as it was
                return {"error": cfgmod.err_text(e)}
            with _lock:
                _state["items"] = [dict(i, group="machine", urgent=False, state="queued", decision=None,
                                        reasons=[{"code": "ci_running"}], why=dict(i["why"], turn="machine", state="queued"))
                                   if i["id"] == item_id else i for i in _state["items"]]
            refresh_soon()
            return {"ok": True}
    return {"error": "This build's server is no longer in the config"}


def details(item_id: str) -> Dict[str, Any]:
    """CI-11: what failed in the build of a row, for Fix it, read now from its CI (empty when the CI cannot tell, or
    the build did not fail)."""
    with _lock:
        it = next((i for i in _state["items"] if i["id"] == item_id), None)
    if not it or it.get("state") != "failed":
        return {}
    for kind, conn in connections():
        if kind == it.get("src") and item_id.startswith(cfgmod.instance_id(kind, conn) + ":"):
            ad = ADAPTERS[kind]
            if "log" not in ad.capabilities and "tests" not in ad.capabilities:
                return {}
            try:
                return ad.details(conn, str(it["sig"]), it.get("where") or "")
            except Exception:  # noqa: BLE001  Fix it goes on with the link alone
                return {}
    return {}


def refresh_soon():
    FEED.refresh_soon()


FEED = feed.register(feed.Feed("builds", poll=lambda: poll(), enabled=lambda: enabled(), snapshot=lambda: snapshot(),
                               rules=lambda: {}, interval=120, minimum=60, generic=True))
