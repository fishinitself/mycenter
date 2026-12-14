"""The TeamCity adapter of the CI layer (CI-1..CI-3): its builds in the common form, read through the teamcity CLI's
login (connections.teamcity), with read-only requests that are bounded by count.

Requests (each has a recording in tests/recorded/teamcity/, DEMO-12):
  who I am            /app/rest/users/current (unless the connection says "me")
  started by me       my latest builds on any branch
  my session branches each branch's latest builds
  shared branches     the last two builds of each configuration I build, on the default branch and on the connection's
                      shared_branches that have builds: the latest and the one before it (CI-6)
  the queue           its first builds, for those that wait for an approval I can give (CI-7): TeamCity has no list
                      of them, and a build waiting for me may be anybody's on any branch
and, only on the user's click on Fix it (CI-11): the build's problems, its failed tests and the end of its log
(the CLI's "run log --tail");
and one that writes, only from the user's confirmed click on the board (CI-10):
  approve             POST /app/rest/buildQueue/id:N/approve
"""
import datetime, fnmatch, json, re, urllib.parse
from typing import Any, Dict, List, Optional

from ...services import connections
from ...settings import config as cfgmod
from . import REQUIRED, Adapter, build, cut, register

FIELDS = ("build(id,number,status,state,buildTypeId,webUrl,branchName,defaultBranch,startDate,finishDate,statusText,"
          "buildType(name,projectName),triggered(type,user(username)),lastChanges(change(username,user(username))))")
FIELDS_QUEUE = FIELDS[:-1] + ",queuedDate,approvalInfo(status,canBeApprovedByCurrentUser))"  # the queue: who may approve
COUNT_MINE, COUNT_BRANCH, COUNT_QUEUE = 100, 50, 100
MAX_BRANCHES, MAX_CONFS = 20, 30


def _q(loc: str) -> str:
    return urllib.parse.quote(loc, safe=":(),")


def path_me() -> str:
    return "/app/rest/users/current?fields=username"


def path_started_by(me: str) -> str:
    return f"/app/rest/builds?locator={_q(f'user:(username:{me}),defaultFilter:false,count:{COUNT_MINE}')}&fields={FIELDS}"


def path_branch(branch: str) -> str:
    return f"/app/rest/builds?locator={_q(f'branch:(name:{branch}),defaultFilter:false,count:{COUNT_BRANCH}')}&fields={FIELDS}"


def path_conf(conf: str, branch: Optional[str]) -> str:
    """The last two builds of a configuration on the default branch (branch None) or on a named one."""
    b = "default:true" if branch is None else f"name:{branch}"
    return f"/app/rest/builds?locator={_q(f'buildType:(id:{conf}),branch:({b}),defaultFilter:false,count:2')}&fields={FIELDS}"


def path_queue() -> str:
    return f"/app/rest/buildQueue?locator=count:{COUNT_QUEUE}&fields={FIELDS_QUEUE}"


def path_problems(build_id: str) -> str:
    return f"/app/rest/problemOccurrences?locator=build:(id:{build_id}),count:20&fields=problemOccurrence(type,details)"


def path_tests(build_id: str) -> str:
    return f"/app/rest/testOccurrences?locator=build:(id:{build_id}),status:FAILURE,count:20&fields=testOccurrence(name,details)"


LOG_TAIL = 200  # the log's last lines read: the failure is before the publishing and clean-up at its end (to_error)
LOG_REQUEST = f"run log {{failed}} --tail {LOG_TAIL}"  # the CLI's command, as its recording names it (DEMO-12)


FAILED_AT = re.compile(r"^Step .* failed$|Process exited with code [1-9]|Changed build status to failed|testFailed|Tests failed")


def to_error(log: str) -> str:
    """CI-11: a build's log up to its last line about the failure: what comes after is publishing and clean-up."""
    lines = log.splitlines()
    last = max((i for i, x in enumerate(lines) if FAILED_AT.search(x)), default=len(lines) - 1)
    return "\n".join(lines[:last + 1])


def path_approve(build_id: str) -> str:
    return f"/app/rest/buildQueue/id:{build_id}/approve"


def state_of(b: dict) -> str:
    """CI-3: TeamCity's state and status in the common set; a queued build that waits for approval is "decide"."""
    st = (b.get("state") or "").lower()
    if st == "queued":
        return "decide" if (b.get("approvalInfo") or {}).get("status") == "waitingForApproval" else "queued"
    if st == "running":
        return "running"
    if b.get("canceledInfo") or (b.get("status") or "").upper() == "UNKNOWN":
        return "canceled"
    return "failed" if (b.get("status") or "").upper() in ("FAILURE", "ERROR") else "passed"


def iso(t: Optional[str]) -> Optional[str]:
    """TeamCity's 20261213T114900+0000 as ISO 8601."""
    if not t:
        return None
    try:
        return datetime.datetime.strptime(t, "%Y%m%dT%H%M%S%z").isoformat()
    except ValueError:
        return None


def to_build(b: dict, conn: str) -> Dict[str, Any]:
    bt = b.get("buildType") or {}
    changes = ((b.get("lastChanges") or {}).get("change")) or []
    authors = []
    for c in changes:
        for name in ((c.get("user") or {}).get("username"), c.get("username")):
            if name and name not in authors:
                authors.append(name)
    st = state_of(b)
    ap = b.get("approvalInfo") or {}
    decision = {"kind": "approve", "what": b.get("branchName") or "", "can": bool(ap.get("canBeApprovedByCurrentUser"))} \
        if st == "decide" else None
    return build(src="teamcity", conn=conn, id=str(b.get("id")), conf=b.get("buildTypeId") or "",
                 conf_name=bt.get("name") or b.get("buildTypeId") or "", project=bt.get("projectName") or "",
                 branch=b.get("branchName") or "", default_branch=bool(b.get("defaultBranch")) or not b.get("branchName"),
                 number=str(b.get("number") or ""), url=b.get("webUrl") or "", queued=iso(b.get("queuedDate")), started=iso(b.get("startDate")),
                 finished=iso(b.get("finishDate")), text=b.get("statusText") or "", state=st, decision=decision,
                 started_by=((b.get("triggered") or {}).get("user") or {}).get("username") or "", authors=authors)


def parse(answer: Optional[dict], conn: str) -> List[Dict[str, Any]]:
    return [to_build(b, conn) for b in (answer or {}).get("build", [])]


class TeamCity(Adapter):
    kind = "teamcity"
    capabilities = REQUIRED | {"approve", "log", "tests"}

    def _get(self, conn: dict, path: str) -> Optional[dict]:
        out = connections.teamcity.api(conn, path)
        if out is None:
            raise RuntimeError("TeamCity did not answer " + path.split("?")[0])
        return json.loads(out) if out.strip() else {}

    def me(self, conn: dict) -> str:
        return conn.get("me") or (self._get(conn, path_me()) or {}).get("username") or ""

    def builds(self, conn: dict, branches: List[str], repos: Optional[List[tuple]] = None) -> Dict[str, Any]:
        cid = cfgmod.instance_id("teamcity", conn)
        me = self.me(conn)
        # the queue first: a build read twice is the first one read (rules.latest), and only the queue says "decide"
        got = [b for b in parse(self._get(conn, path_queue()), cid) if b["state"] == "decide"]
        got += parse(self._get(conn, path_started_by(me)), cid) if me else []
        for br in branches[:MAX_BRANCHES]:
            got += parse(self._get(conn, path_branch(br)), cid)
        for conf, br in self.shared_reads(conn, got):
            got += parse(self._get(conn, path_conf(conf, br)), cid)
        return {"me": me, "builds": got}

    def details(self, conn: dict, build_id: str, project: str = "") -> Dict[str, Any]:
        probs = (self._get(conn, path_problems(build_id)) or {}).get("problemOccurrence") or []
        tests = (self._get(conn, path_tests(build_id)) or {}).get("testOccurrence") or []
        return cut({"problems": [p.get("details") or p.get("type") or "" for p in probs],
                    "tests": [{"name": t.get("name") or "", "details": t.get("details") or ""} for t in tests],
                    "log": to_error(connections.teamcity.log(conn, build_id, LOG_TAIL) or "")})

    def approve(self, conn: dict, build_id: str, project: str = "") -> None:
        connections.teamcity.post(conn, path_approve(build_id))

    @staticmethod
    def shared_reads(conn: dict, got: List[dict]) -> List[tuple]:
        """The (configuration, branch or None for the default) pairs whose last two builds are read: each configuration
        I build, on the default branch, and on each shared_branches branch it was seen on."""
        confs = list(dict.fromkeys(b["conf"] for b in got if b["conf"] and b["state"] != "decide"))[:MAX_CONFS]
        pats = conn.get("shared_branches") or []
        named = {(b["conf"], b["branch"]) for b in got if b["branch"] and not b["default_branch"]
                 and any(fnmatch.fnmatch(b["branch"], p) for p in pats)}
        return [(c, None) for c in confs] + sorted(named)

    def requests(self, conn: dict, branches: List[str], confs: Optional[List[str]] = None, me: str = "") -> List[str]:
        me = conn.get("me") or me
        out = ([] if conn.get("me") else [path_me()]) + ([path_started_by(me)] if me else [])
        out += [path_branch(b) for b in branches[:MAX_BRANCHES]]
        out += [path_conf(c, None) for c in (confs or [])[:MAX_CONFS]]
        return out + [path_queue()]


ADAPTER = register(TeamCity())


def conf_of(path: str) -> Optional[str]:
    m = re.search(r"buildType:\(id:([^)]*)\)", urllib.parse.unquote(path))
    return m[1] if m else None
