"""The CI layer (docs/rules.md, Builds): a build is one object, the same from every CI (CI-1); an adapter maps its CI's
answers onto it and declares what it can do (CI-2); its states are one set (CI-3). Whose build it is and whether it waits
for me are decided in mycenter/rules/builds.py, not here (SRC-5).

A build:
  src            the CI kind ("teamcity", ...)
  conn           the connection's id (config.instance_id), no secret in it
  id             the CI's id of the build
  conf, conf_name, project   its configuration (CI words: build configuration, workflow, pipeline, job)
  branch, default_branch     its branch and whether that is the repository's default one
  number, url, queued, started, finished (ISO times), text (the CI's one line about it)
  state          one of STATES
  started_by     the CI login of who started it ("" when a trigger did)
  authors        the head changes' authors as the CI names them (logins, or the commit's user name)
  prev           the previous build's state of the same configuration on the same branch, when it was read
  decision       for a build in the state "decide": {"kind": "approve", "what": what it lets go on, "can": I may make it}
"""
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, Iterable, List, Optional

STATES = ("queued", "running", "passed", "failed", "canceled", "decide")
REQUIRED = frozenset({"find", "link"})  # CI-2: every adapter finds my builds and gives each a link
OPTIONAL = frozenset({"log", "tests", "approve", "input"})
WORKERS = 6  # CI-15 (#575): at most this many requests of one CI at once


def each(fn: Callable[[Any], Any], items: Iterable[Any], workers: int = WORKERS) -> List[Any]:
    """CI-15 (#575): fn over the items, up to `workers` at once, the results in the items' order (a build read twice is
    the first one read: rules.latest); the first error in that order is raised, as a loop would."""
    items = list(items)
    if len(items) < 2:
        return [fn(x) for x in items]
    with ThreadPoolExecutor(min(workers, len(items)), thread_name_prefix="ci-read") as ex:
        return list(ex.map(fn, items))


def build(**kw: Any) -> Dict[str, Any]:
    """A build in the common form; an unknown state is refused (the adapter maps every state of its CI: CI-3)."""
    b: Dict[str, Any] = {"src": "", "conn": "", "id": "", "conf": "", "conf_name": "", "project": "", "branch": "",
                         "default_branch": False, "number": "", "url": "", "queued": None, "started": None, "finished": None, "text": "",
                         "state": "", "started_by": "", "authors": [], "prev": None,
                         "decision": None}
    b.update(kw)
    if b["state"] not in STATES:
        raise ValueError(f"not a build state: {b['state']!r}")
    if b["prev"] is not None and b["prev"] not in STATES:
        raise ValueError(f"not a build state: {b['prev']!r}")
    return b


class Adapter:
    """What every CI adapter gives. kind: the source kind in the config (CI-13); capabilities: REQUIRED and any of
    OPTIONAL (the board offers only these: CI-2)."""
    kind = ""
    capabilities: frozenset = REQUIRED

    def builds(self, conn: dict, branches: List[str], repos: Optional[List[tuple]] = None) -> Dict[str, Any]:
        """{"me": the CI login, "builds": [build...]}: my builds (CI-5's candidates: started by me, on the given branches
        of my sessions, on a shared branch of a configuration I build) with prev read where a shared branch needs it.
        repos: (repository "owner/name", branch) of my sessions, for a CI whose builds live in a repository (GitHub)."""
        raise NotImplementedError

    def requests(self, conn: dict, branches: List[str], confs: Optional[List[str]] = None, me: str = "") -> List[str]:
        """DEMO-12: every request builds() can send for these branches and configurations (me: the login the CI gives
        when the connection does not say it), so each has a recording."""
        raise NotImplementedError

    def details(self, conn: dict, build_id: str, project: str = "") -> Dict[str, Any]:
        """CI-11: what failed in a build, for Fix it, read on the user's click only: {"jobs": [{"name", "url"}] (the
        failed jobs or steps), "problems": [text] (build problems, annotations), "tests": [{"name", "details"}] (failed
        tests), "log": the end of the log}, each cut to a size (cut())."""
        raise NotImplementedError

    def approve(self, conn: dict, build_id: str, project: str = "") -> None:
        """CI-10: lets a build that waits for approval go on; only for "approve" in capabilities, and only from the
        user's confirmed click on the board (server.py), never from a session's tool. project: the build's project
        (its repository, where the CI needs it). Raises when the CI refused."""
        raise NotImplementedError


LOG_LINES, LOG_CHARS, ITEMS, ITEM_CHARS = 80, 6000, 10, 600  # CI-11: what Fix it's first message holds at most
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def cut(details: Dict[str, Any]) -> Dict[str, Any]:
    """CI-11: the details cut to a size: the log's last lines, the first items, each item's text."""
    short = lambda s: (s or "")[:ITEM_CHARS]
    log = ANSI.sub("", details.get("log") or "")  # a terminal's colors are no text
    log = "\n".join(log.rstrip().splitlines()[-LOG_LINES:])[-LOG_CHARS:]
    return {"jobs": [{"name": short(j.get("name")), "url": j.get("url") or ""} for j in (details.get("jobs") or [])[:ITEMS]],
            "problems": [short(p) for p in (details.get("problems") or [])[:ITEMS]],
            "tests": [{"name": short(t.get("name")), "details": short(t.get("details"))} for t in (details.get("tests") or [])[:ITEMS]],
            "log": log}


def check(src: str, name: str, state: str, url: str = "", required: bool = False) -> Dict[str, Any]:
    """CI-9: a check of a pull request as a build: what the platform says of its head commit (a CI's build or another
    status check, a quality gate), with its name and link."""
    b = build(src=src, conf=name, conf_name=name, url=url, state=state)
    b["required"] = required
    return b


ADAPTERS: Dict[str, Adapter] = {}


def register(adapter: Adapter) -> Adapter:
    assert REQUIRED <= adapter.capabilities and adapter.capabilities <= REQUIRED | OPTIONAL, adapter.kind
    ADAPTERS[adapter.kind] = adapter
    return adapter
