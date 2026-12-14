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
from typing import Any, Dict, List, Optional

STATES = ("queued", "running", "passed", "failed", "canceled", "decide")
REQUIRED = frozenset({"find", "link"})  # CI-2: every adapter finds my builds and gives each a link
OPTIONAL = frozenset({"log", "tests", "approve", "input"})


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

    def approve(self, conn: dict, build_id: str, project: str = "") -> None:
        """CI-10: lets a build that waits for approval go on; only for "approve" in capabilities, and only from the
        user's confirmed click on the board (server.py), never from a session's tool. project: the build's project
        (its repository, where the CI needs it). Raises when the CI refused."""
        raise NotImplementedError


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
