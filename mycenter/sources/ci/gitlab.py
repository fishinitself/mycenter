"""The GitLab CI adapter of the CI layer (CI-1..CI-3): pipelines in the common build form, read over GitLab's REST API
(connections.gitlab: the token is a reference), with requests that are bounded by count and say no dates.

A pipeline is a build; its project is the configuration (a project has one pipeline, its .gitlab-ci.yml), and its
jobs and stages are parts. A merge request's pipelines are its checks (CI-9) and are left out here. A pipeline that
stopped at a manual job waits for a decision (CI-7): playing the job lets it go on, and a Developer of the project
may do it.

Requests, per GitLab project of my sessions (at most MAX_PROJECTS; each has a recording in tests/recorded/gitlab/,
DEMO-12):
  who I am             /user (unless the connection says "me")
  the project          its default branch and my access level
  manual               the pipelines that stopped at a manual job, for each its manual jobs, and for a Developer its
                       branch (protected, may Developers push or merge there: may I play the job)
  started by me        my latest pipelines
  my session branches  each branch's latest pipelines
  shared branches      the last two pipelines on the default branch and on each shared_branches branch seen (CI-6)
and, only on the user's click on Fix it (CI-11): the pipeline's failed jobs, its test report's failed tests and the
end of the first failed job's log;
and one that writes, only from the user's confirmed click on the board (CI-10):
  play                 POST /projects/:id/jobs/:job/play, for the pipeline's manual jobs that hold it
"""
import fnmatch, re, urllib.parse
from typing import Any, Dict, List, Optional

from ...services import connections
from ...settings import config as cfgmod
from . import ANSI, REQUIRED, Adapter, build, cut, register

API = "/api/v4"
COUNT_MINE, COUNT_BRANCH, COUNT_MANUAL = 30, 20, 20
MAX_PROJECTS, MAX_BRANCHES, MAX_SHARED = 10, 5, 5
DEVELOPER, MAINTAINER = 30, 40  # GitLab's access levels: a Developer plays a manual job where they may push or merge


def _q(v: str) -> str:
    return urllib.parse.quote(v, safe="")


def path_me() -> str:
    return f"{API}/user"


def path_project(project: str) -> str:
    return f"{API}/projects/{_q(project)}"


def path_mine(project: str, me: str) -> str:
    return f"{API}/projects/{_q(project)}/pipelines?username={_q(me)}&per_page={COUNT_MINE}"


def path_branch(project: str, branch: str, count: int = COUNT_BRANCH) -> str:
    return f"{API}/projects/{_q(project)}/pipelines?ref={_q(branch)}&per_page={count}"


def path_ref(project: str, branch: str) -> str:
    return f"{API}/projects/{_q(project)}/repository/branches/{_q(branch)}"


def path_manual(project: str) -> str:
    return f"{API}/projects/{_q(project)}/pipelines?status=manual&per_page={COUNT_MANUAL}"


def path_jobs(project: str, pipeline: str, scope: str) -> str:
    return f"{API}/projects/{_q(project)}/pipelines/{pipeline}/jobs?scope[]={scope}&per_page=50"


def path_test_report(project: str, pipeline: str) -> str:
    return f"{API}/projects/{_q(project)}/pipelines/{pipeline}/test_report"


def path_trace(project: str, job: str) -> str:
    return f"{API}/projects/{_q(project)}/jobs/{job}/trace"


def path_play(project: str, job: str) -> str:
    return f"{API}/projects/{_q(project)}/jobs/{job}/play"


SECTION = re.compile(r"section_(?:start|end):\d+:[^\r\n]*?\r(?:\x1b\[0K)?")
STAMP = re.compile(r"^\d{4}-\d\d-\d\dT[\d:.]+Z \d\d[OE]\+? ?", re.M)  # the runner's time and stream before each line
FAILED_AT = re.compile(r"^ERROR: Job failed")


def plain(log: str) -> str:
    """A job's log as text: without the time the runner puts before each line, its collapsible sections' marks, a
    terminal's colors and carriage returns."""
    text = SECTION.sub("", STAMP.sub("", log or "")).replace("\r\n", "\n").replace("\r", "\n")
    return ANSI.sub("", text)


def to_error(log: str) -> str:
    """CI-11: a job's log up to the line where the runner says the job failed (the uploads before it stay)."""
    lines = log.splitlines()
    last = max((i for i, x in enumerate(lines) if FAILED_AT.search(x)), default=len(lines) - 1)
    return "\n".join(lines[:last + 1])


def state_of(p: dict) -> str:
    """CI-3: a pipeline's status in the common set; one that stopped at a manual job is "decide"."""
    st = p.get("status") or ""
    if st == "running":
        return "running"
    if st == "manual":
        return "decide"
    if st == "failed":
        return "failed"
    if st in ("canceled", "canceling"):
        return "canceled"
    if st in ("success", "skipped"):
        return "passed"
    return "queued"  # created, waiting_for_resource, preparing, pending, scheduled


def ours(p: dict) -> bool:
    """A pipeline that is a build here: a merge request's are its checks (CI-9)."""
    return p.get("source") not in ("merge_request_event", "external_pull_request_event") \
        and not str(p.get("ref") or "").startswith("refs/merge-requests/")


def to_build(p: dict, conn: str, project: str, default: str, me: str = "", decision: Optional[dict] = None) -> Dict[str, Any]:
    st = state_of(p)
    if st == "decide" and decision is None:
        decision = {"kind": "approve", "what": "", "can": False}  # its manual jobs not read: not offered
    name = project.rsplit("/", 1)[-1]
    return build(src="gitlab", conn=conn, id=str(p.get("id")), conf=project, conf_name=p.get("name") or name, project=project,
                 branch=p.get("ref") or "", default_branch=bool(default) and p.get("ref") == default,
                 number=str(p.get("iid") or ""), url=p.get("web_url") or "", queued=p.get("created_at"),
                 started=p.get("created_at"), text=p.get("source") or "",
                 finished=p.get("updated_at") if st in ("passed", "failed", "canceled") else None, state=st,
                 started_by=((p.get("user") or {}).get("username")) or me, decision=decision if st == "decide" else None)


def holding(jobs: List[dict]) -> List[dict]:
    """The manual jobs that hold a pipeline: those it cannot go on without (allow_failure false), else all of them."""
    manual = [j for j in jobs if j.get("status") == "manual"]
    return [j for j in manual if not j.get("allow_failure")] or manual


def may_play(level: int, ref: dict) -> bool:
    """CI-7: whether I may play a manual job on this branch: GitLab lets a Maintainer, and a Developer where the
    branch is not protected or Developers may push or merge into it."""
    if level >= MAINTAINER:
        return True
    return level >= DEVELOPER and (not ref.get("protected") or bool(ref.get("developers_can_push") or ref.get("developers_can_merge")))


def access(project: dict) -> int:
    perms = project.get("permissions") or {}
    return max(((perms.get(k) or {}).get("access_level") or 0) for k in ("project_access", "group_access"))


class GitLabCI(Adapter):
    kind = "gitlab"
    capabilities = REQUIRED | {"approve", "log", "tests"}

    def _get(self, conn: dict, path: str) -> Any:
        return connections.gitlab.get(conn, path)

    def me(self, conn: dict) -> str:
        return conn.get("me") or (self._get(conn, path_me()) or {}).get("username") or ""

    @staticmethod
    def places(repos: Optional[List[tuple]]) -> Dict[str, List[str]]:
        """{project path: its session branches}, bounded."""
        out: Dict[str, List[str]] = {}
        for project, br in repos or []:
            if project and (project in out or len(out) < MAX_PROJECTS):
                bs = out.setdefault(project, [])
                if br and br not in bs and len(bs) < MAX_BRANCHES:
                    bs.append(br)
        return out

    def builds(self, conn: dict, branches: List[str], repos: Optional[List[tuple]] = None) -> Dict[str, Any]:
        places = self.places(repos)
        if not places:
            return {"me": conn.get("me") or "", "builds": []}
        me = self.me(conn)
        got: List[dict] = []
        failed: List[str] = []
        for project, bs in places.items():
            try:
                got += self.project_builds(conn, project, bs, me)
            except Exception as e:  # noqa: BLE001  one project I may not read is not all
                failed.append(f"{project}: {e}")
        if failed and len(failed) == len(places):
            raise RuntimeError(failed[0])  # SRC-10: GitLab's error; what it had stays
        return {"me": me, "builds": got}

    def project_builds(self, conn: dict, project: str, bs: List[str], me: str) -> List[dict]:
        cid = cfgmod.instance_id("gitlab", conn)
        info = self._get(conn, path_project(project)) or {}
        default, level, refs = info.get("default_branch") or "", access(info), {}
        got: List[dict] = []
        # the manual ones first: a pipeline read twice is the first one read (rules.latest), and only they name the job
        for p in [p for p in self._get(conn, path_manual(project)) or [] if ours(p)]:
            jobs = holding(self._get(conn, path_jobs(project, str(p["id"]), "manual")) or [])
            ref = p.get("ref") or ""
            if level >= DEVELOPER and level < MAINTAINER and ref not in refs:  # one read per branch, only where it decides
                refs[ref] = self._get(conn, path_ref(project, ref)) or {}
            d = {"kind": "approve", "what": ", ".join(j.get("name") or "" for j in jobs),
                 "can": may_play(level, refs.get(ref) or {}) and bool(jobs)}
            got.append(to_build(p, cid, project, default, decision=d))
        got += [to_build(p, cid, project, default, me) for p in self._get(conn, path_mine(project, me)) or [] if ours(p)] if me else []
        for br in bs:
            got += [to_build(p, cid, project, default) for p in self._get(conn, path_branch(project, br)) or [] if ours(p)]
        for br in self.shared(conn, got, default):
            got += [to_build(p, cid, project, default) for p in self._get(conn, path_branch(project, br, 2)) or [] if ours(p)]
        return got

    @staticmethod
    def shared(conn: dict, got: List[dict], default: str) -> List[str]:
        """The shared branches whose last two pipelines are read: the default one, and each shared_branches branch seen."""
        pats = conn.get("shared_branches") or []
        named = sorted({b["branch"] for b in got if b["branch"] and b["branch"] != default
                        and any(fnmatch.fnmatch(b["branch"], x) for x in pats)})
        return ([default] if default else []) + named[:MAX_SHARED]

    def requests(self, conn: dict, branches: List[str], confs: Optional[List[str]] = None, me: str = "",
                 repos: Optional[List[tuple]] = None, default: str = "main", manual: Optional[List[str]] = None) -> List[str]:
        """DEMO-12: the requests builds() sends for these projects (each with that default branch) and these manual
        pipelines ("group/project/pipeline id")."""
        me = conn.get("me") or me
        out = [] if conn.get("me") else [path_me()]
        for project, bs in self.places(repos).items():
            out += [path_project(project), path_manual(project)]
            mine = [m for m in manual or [] if m.rsplit("/", 1)[0] == project]
            out += [path_jobs(project, m.rsplit("/", 1)[-1], "manual") for m in mine]
            out += [path_ref(project, default)] if mine else []  # the demo's manual pipeline is on the default branch
            out += [path_mine(project, me)] if me else []
            out += [path_branch(project, b) for b in bs]
            out += [path_branch(project, default, 2)]
        return out

    def details(self, conn: dict, build_id: str, project: str = "") -> Dict[str, Any]:
        jobs = sorted(self._get(conn, path_jobs(project, build_id, "failed")) or [], key=lambda j: j.get("id") or 0)
        report = self._get(conn, path_test_report(project, build_id)) or {}
        tests = [{"name": f"{c.get('classname') or s.get('name') or ''}.{c.get('name') or ''}".strip("."),
                  "details": c.get("system_output") or ""}
                 for s in report.get("test_suites") or [] for c in s.get("test_cases") or [] if c.get("status") in ("failed", "error")]
        problems = [f"{j.get('stage') or ''}: {j.get('name') or ''} failed ({j.get('failure_reason') or 'failed'})" for j in jobs]
        log = connections.gitlab.text(conn, path_trace(project, str(jobs[0]["id"]))) if jobs else ""
        return cut({"jobs": [{"name": j.get("name") or "", "url": j.get("web_url") or ""} for j in jobs], "problems": problems,
                    "tests": tests, "log": to_error(plain(log))})

    def approve(self, conn: dict, build_id: str, project: str = "") -> None:
        """Plays the manual jobs that hold the pipeline, read again now (CI-10: as it is, not as it was)."""
        jobs = holding(self._get(conn, path_jobs(project, build_id, "manual")) or [])
        if not jobs:
            raise RuntimeError("This pipeline no longer waits for a manual job")
        for j in jobs:
            connections.gitlab.post(conn, path_play(project, str(j["id"])))


ADAPTER = register(GitLabCI())
