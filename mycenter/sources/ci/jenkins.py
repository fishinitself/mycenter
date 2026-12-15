"""The Jenkins adapter of the CI layer (CI-1..CI-3): builds of the jobs a connection names, in the common build form,
read over Jenkins's REST API (connections.jenkins: a user and an API token as a reference), bounded by count.

Jenkins has no "my builds" query across jobs, so a connection names its jobs (`jobs`: paths such as
"payments/payments-api"; without them, the top-level jobs, at most MAX_JOBS). A job is the configuration; in a
multibranch job each branch is a job of its own and only the branches of my sessions and the shared ones are read. A
build waiting at an `input` step waits for a decision (CI-7): answering it ("proceed") lets it go on.

Requests (each has a recording in tests/recorded/jenkins/, DEMO-12):
  who I am             /me/api/json (unless the connection says "me")
  a job                its kind, and a multibranch job's branches
  builds               a job's (or a branch's) latest builds: who started them, the head changes' authors
  inputs               for a running build, the inputs it waits at (Pipeline: Stage View's wfapi)
and, only on the user's click on Fix it (CI-11): the build's failed stages, its failed tests and the end of its log;
and one that writes, only from the user's confirmed click on the board (CI-10):
  proceed              POST <build>/input/<id>/proceedEmpty
"""
import fnmatch, re, urllib.parse
from typing import Any, Dict, List, Optional

from ...services import connections
from ...settings import config as cfgmod
from . import REQUIRED, Adapter, build, cut, register

BUILD = ("number,url,result,building,inProgress,timestamp,duration,displayName,"
         "actions[causes[userId,userName]],changeSets[items[authorEmail,author[id]]]")
COUNT_JOB, COUNT_BRANCH, COUNT_SHARED = 20, 10, 2
MAX_JOBS, MAX_BRANCHES, MAX_RUNNING = 20, 30, 10
SHARED = ("main", "master", "develop")  # the branches a multibranch job is taken to share, with shared_branches


def job_path(job: str) -> str:
    """"folder/job" as Jenkins's URL path: /job/folder/job/job."""
    return "".join("/job/" + urllib.parse.quote(p, safe="") for p in job.strip("/").split("/") if p)


def branch_seg(branch: str) -> str:
    """A multibranch job's branch job: Jenkins names it with "/" as %2F, and that name is quoted again in its URL."""
    return "/job/" + urllib.parse.quote(urllib.parse.quote(branch, safe=""), safe="")


def path_me() -> str:
    return "/me/api/json?tree=id"


def path_top() -> str:
    return f"/api/json?tree=jobs[name,_class]{{0,{MAX_JOBS}}}"


def path_job(job: str) -> str:
    return f"{job_path(job)}/api/json?tree=_class,name,jobs[name,_class]{{0,200}}"


def path_builds(jp: str, n: int) -> str:
    return f"{jp}/api/json?tree=builds[{BUILD}]{{0,{n}}}"


def path_inputs(build_url_path: str) -> str:
    return f"{build_url_path}wfapi/pendingInputActions"


def path_stages(build_url_path: str) -> str:
    return f"{build_url_path}wfapi/describe"


def path_tests(build_url_path: str) -> str:
    return f"{build_url_path}testReport/api/json?tree=suites[name,cases[className,name,status,errorDetails]{{0,200}}]{{0,20}}"


def path_log(build_url_path: str, start: int = 0) -> str:
    return f"{build_url_path}logText/progressiveText?start={start}"


def path_proceed(build_url_path: str, input_id: str) -> str:
    return f"{build_url_path}input/{urllib.parse.quote(input_id, safe='')}/proceedEmpty"


LOG_BYTES = 64000  # the log's end that is read (CI-11): the failure is near the end
NOTE = re.compile(r"\x1b\[8mha:[^\x1b]*\x1b\[0m")  # Jenkins's console notes (hidden HTML), encoded in the log's text
FAILED_AT = re.compile(r"^(?:ERROR: |Finished: (?:FAILURE|UNSTABLE)|\[Pipeline\] error|Build step .* marked build as failure)")


def to_error(log: str) -> str:
    """CI-11: a build's log up to its last line about the failure (the post steps and clean-up after it are dropped)."""
    lines = [x for x in NOTE.sub("", log).splitlines() if not x.startswith("[Pipeline] ") or "error" in x]
    last = max((i for i, x in enumerate(lines) if FAILED_AT.search(x)), default=len(lines) - 1)
    return "\n".join(lines[:last + 1])


def url_path(conn: dict, url: str) -> str:
    """A build's URL as a path under the connection's server (Jenkins gives absolute URLs, by its own root URL)."""
    path = urllib.parse.urlsplit(url).path
    root = urllib.parse.urlsplit(conn.get("url") or "").path.rstrip("/")
    return path[len(root):] if root and path.startswith(root + "/") else path


def state_of(b: dict) -> str:
    """CI-3: Jenkins's result in the common set; an unstable build (failed tests) is failed; running at an input is
    "decide" (set by the caller, who read the inputs)."""
    if b.get("building") or b.get("inProgress"):
        return "running"
    r = (b.get("result") or "").upper()
    if r in ("FAILURE", "UNSTABLE"):
        return "failed"
    if r in ("ABORTED", "NOT_BUILT"):
        return "canceled"
    return "passed" if r == "SUCCESS" else "queued"


def iso(ms: Optional[int]) -> Optional[str]:
    import datetime
    return datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone.utc).isoformat() if ms else None


def to_build(b: dict, conn: str, job: str, branch: str, default: bool, decision: Optional[dict] = None) -> Dict[str, Any]:
    causes = [c for a in b.get("actions") or [] if isinstance(a, dict) for c in a.get("causes") or []]
    authors: List[str] = []
    for cs in b.get("changeSets") or []:
        for it in cs.get("items") or []:
            for x in (it.get("authorEmail"), (it.get("author") or {}).get("id")):
                if x and x not in authors:
                    authors.append(x)
    st = "decide" if decision else state_of(b)
    end = (b.get("timestamp") or 0) + (b.get("duration") or 0)
    return build(src="jenkins", conn=conn, id=f"{job}#{branch}#{b.get('number')}",  # its address: rules.latest orders by the number
                 conf=job, conf_name=job.rsplit("/", 1)[-1], project=job, branch=branch, default_branch=default,
                 number=str(b.get("number") or ""), url=b.get("url") or "", queued=iso(b.get("timestamp")),
                 started=iso(b.get("timestamp")), finished=iso(end) if st in ("passed", "failed", "canceled") else None,
                 text=b.get("displayName") or "", state=st, decision=decision,
                 started_by=next((c.get("userId") for c in causes if c.get("userId")), "") or "", authors=authors)


class Jenkins(Adapter):
    kind = "jenkins"
    capabilities = REQUIRED | {"log", "tests", "input"}

    def _get(self, conn: dict, path: str) -> Any:
        return connections.jenkins.get(conn, path)

    def me(self, conn: dict) -> str:
        return conn.get("me") or (self._get(conn, path_me()) or {}).get("id") or ""

    def jobs(self, conn: dict) -> List[str]:
        named = [j for j in conn.get("jobs") or [] if isinstance(j, str) and j.strip()]
        if named:
            return named[:MAX_JOBS]
        return [j["name"] for j in (self._get(conn, path_top()) or {}).get("jobs") or [] if j.get("name")][:MAX_JOBS]

    @staticmethod
    def shared(branch: str, patterns: List[str]) -> bool:
        return branch in SHARED or any(fnmatch.fnmatch(branch, p) for p in patterns)

    def builds(self, conn: dict, branches: List[str], repos: Optional[List[tuple]] = None) -> Dict[str, Any]:
        cid = cfgmod.instance_id("jenkins", conn)
        me = self.me(conn)
        pats = conn.get("shared_branches") or []
        got: List[dict] = []
        failed: List[str] = []
        jobs = self.jobs(conn)
        for job in jobs:
            try:
                got += self.job_builds(conn, cid, job, branches, pats, me)
            except Exception as e:  # noqa: BLE001  one job I may not read is not all
                failed.append(f"{job}: {e}")
        if failed and len(failed) == len(jobs):
            raise RuntimeError(failed[0])  # SRC-10: Jenkins's error; what it had stays
        return {"me": me, "builds": got}

    def job_builds(self, conn: dict, cid: str, job: str, branches: List[str], pats: List[str], me: str) -> List[dict]:
        info = self._get(conn, path_job(job)) or {}
        jp = job_path(job)
        if "MultiBranch" not in (info.get("_class") or ""):  # one job, one configuration: its latest builds
            raw = [(b, "", True) for b in (self._get(conn, path_builds(jp, COUNT_JOB)) or {}).get("builds") or []]
        else:
            names = [urllib.parse.unquote(j["name"]) for j in info.get("jobs") or [] if j.get("name")]
            mine = [b for b in names if b in set(branches)][:MAX_BRANCHES]
            common = [b for b in names if self.shared(b, pats) and b not in mine][:MAX_BRANCHES]
            raw = []
            for br in mine + common:
                shared = br in common
                n = COUNT_SHARED if shared else COUNT_BRANCH
                raw += [(b, br, shared) for b in (self._get(conn, path_builds(jp + branch_seg(br), n)) or {}).get("builds") or []]
        out, running = [], 0
        for b, br, shared in raw:
            decision = None
            if (b.get("building") or b.get("inProgress")) and running < MAX_RUNNING:
                running += 1
                waits = self._get(conn, path_inputs(url_path(conn, b.get("url") or ""))) or []
                if waits:
                    causes = [c for a in b.get("actions") or [] if isinstance(a, dict) for c in a.get("causes") or []]
                    mine = any(c.get("userId") == me for c in causes) or br in set(branches)
                    decision = {"kind": "input", "what": waits[0].get("message") or "", "can": bool(me) and mine,
                                "input": waits[0].get("id") or ""}
            out.append(to_build(b, cid, job, br, shared, decision))
        return out

    def requests(self, conn: dict, branches: List[str], confs: Optional[List[str]] = None, me: str = "",
                 shared: Optional[Dict[str, List[str]]] = None, running: Optional[List[str]] = None) -> List[str]:
        """DEMO-12: the requests builds() sends for these jobs (confs; multibranch ones with their shared branches in
        `shared`) and these running builds (their URL paths)."""
        out = [] if conn.get("me") else [path_me()]
        for job in confs or []:
            jp = job_path(job)
            out.append(path_job(job))
            if job not in (shared or {}):
                out.append(path_builds(jp, COUNT_JOB))
                continue
            out += [path_builds(jp + branch_seg(b), COUNT_BRANCH) for b in branches]
            out += [path_builds(jp + branch_seg(b), COUNT_SHARED) for b in (shared or {})[job]]
        return out + [path_inputs(p) for p in running or []]

    def details(self, conn: dict, build_id: str, project: str = "") -> Dict[str, Any]:
        """build_id: the build's URL path (the row's link) is not kept, so it is found again: "<job>[/<branch>]#<n>"."""
        bp = self.build_path(build_id)
        stages = [s for s in (self._get(conn, path_stages(bp)) or {}).get("stages") or [] if s.get("status") in ("FAILED", "UNSTABLE")]
        try:
            report = self._get(conn, path_tests(bp)) or {}
        except RuntimeError:  # no test report: Jenkins answers 404
            report = {}
        tests = [{"name": f"{c.get('className') or ''}.{c.get('name') or ''}".strip("."), "details": c.get("errorDetails") or ""}
                 for s in report.get("suites") or [] for c in s.get("cases") or [] if c.get("status") in ("FAILED", "REGRESSION")]
        text, h = connections.jenkins.call(conn, path_log(bp, 0), headers=True)
        size = int(h.get("X-Text-Size") or len(text))
        if size > LOG_BYTES:
            text = connections.jenkins.call(conn, path_log(bp, size - LOG_BYTES))
        return cut({"jobs": [{"name": s.get("name") or "", "url": ""} for s in stages],
                    "problems": [f"stage {s.get('name')}: {s.get('status', '').lower()}" for s in stages],
                    "tests": tests, "log": to_error(text)})

    @staticmethod
    def build_path(build_id: str) -> str:
        """A build's URL path from its id "<job>#<branch>#<number>" (no branch: a job of one configuration)."""
        job, rest = build_id.split("#", 1)
        branch, _, n = rest.rpartition("#")
        return f"{job_path(job)}{branch_seg(branch) if branch else ''}/{n}/"

    def answer(self, conn: dict, build_id: str, project: str = "") -> None:
        """Answers the input the build waits at, read again now (CI-10: as it is, not as it was): "proceed"."""
        bp = self.build_path(build_id)
        waits = self._get(conn, path_inputs(bp)) or []
        if not waits:
            raise RuntimeError("This build no longer waits for an input")
        connections.jenkins.post(conn, path_proceed(bp, waits[0].get("id") or ""))

    approve = answer  # the board's one action on a decision (CI-10)


ADAPTER = register(Jenkins())
