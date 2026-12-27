"""The GitHub Actions adapter of the CI layer (CI-1..CI-3): workflow runs in the common build form, read through the gh
CLI's login (connections.github), with requests that are bounded by count and say no dates. Actions are part of the
GitHub source (CI-13): its "actions": false switches them off.

A run is a build; its workflow (the file under .github/workflows) is the configuration, its repository the project. A
pull request's runs are its checks and are left out here.

Requests, per repository of my sessions (at most MAX_REPOS; each has a recording in tests/recorded/github/, DEMO-12):
  the repository       its default branch
  started by me        my latest runs (actor)
  my session branches  each branch's latest runs
  the default branch   the last two runs of each workflow I ran, there (CI-6: the latest and the one before it)
  waiting              the runs that wait, and for each its pending deployments: an approval I can give (CI-7)
and, only on the user's click on Fix it (CI-11): the run's failed jobs and steps, their annotations (the errors the
tools reported) and the end of the first failed job's log;
and one that writes, only from the user's confirmed click on the board (CI-10):
  approve              POST .../actions/runs/{id}/pending_deployments, the environments I may approve
"""
import json, re, urllib.parse
from typing import Any, Dict, List, Optional

from ...services import connections
from . import REQUIRED, Adapter, build, cut, each, register

RUN = ("{id, name, path, head_branch, status, conclusion, event, html_url, run_started_at, created_at, updated_at, "
       "actor: {login: .actor.login}, triggering_actor: {login: .triggering_actor.login}, "
       "head_commit: {author: .head_commit.author}}")
JQ_RUNS = "{workflow_runs: [.workflow_runs[] | " + RUN + "]}"
JQ_REPO = "{default_branch}"
JQ_ME = "{login}"
JQ_PENDING = "[.[] | {environment: {id: .environment.id, name: .environment.name}, current_user_can_approve}]"
COUNT_MINE, COUNT_BRANCH, COUNT_WAITING = 30, 20, 20
MAX_REPOS, MAX_BRANCHES, MAX_WORKFLOWS = 10, 5, 10
NOREPLY = re.compile(r"^(?:\d+\+)?([^@]+)@users\.noreply\.github\.com$", re.I)


TIME = re.compile(r"^\d{4}-\d\d-\d\dT[\d:.]+Z ", re.M)


def strip_times(log: str) -> str:
    """A job's log without the byte-order mark and the time GitHub puts before each line."""
    return TIME.sub("", log.lstrip("\ufeff"))


def to_error(log: str) -> str:
    """CI-11: a job's log up to its last error (GitHub writes "##[error]" there): what comes after is the job's clean-up."""
    lines = log.splitlines()
    last = max((i for i, x in enumerate(lines) if x.startswith("##[error]")), default=len(lines) - 1)
    return "\n".join(lines[:last + 1])


def _q(v: str) -> str:
    return urllib.parse.quote(v, safe="")


def path_me() -> str:
    return "user"


def path_repo(repo: str) -> str:
    return f"repos/{repo}"


def path_mine(repo: str, me: str) -> str:
    return f"repos/{repo}/actions/runs?actor={_q(me)}&per_page={COUNT_MINE}"


def path_branch(repo: str, branch: str) -> str:
    return f"repos/{repo}/actions/runs?branch={_q(branch)}&per_page={COUNT_BRANCH}"


def path_workflow(repo: str, workflow: str, branch: str) -> str:
    return f"repos/{repo}/actions/workflows/{_q(workflow)}/runs?branch={_q(branch)}&per_page=2"


def path_waiting(repo: str) -> str:
    return f"repos/{repo}/actions/runs?status=waiting&per_page={COUNT_WAITING}"


def path_jobs(repo: str, run_id: str) -> str:
    return f"repos/{repo}/actions/runs/{run_id}/jobs?filter=latest&per_page=30"


def path_annotations(repo: str, job_id: str) -> str:
    return f"repos/{repo}/check-runs/{job_id}/annotations?per_page=20"


def path_job_log(repo: str, job_id: str) -> str:
    return f"repos/{repo}/actions/jobs/{job_id}/logs"


JQ_JOBS = "{jobs: [.jobs[] | {id, name, conclusion, html_url, steps: [.steps[]? | {name, conclusion}]}]}"
JQ_ANNOTATIONS = "[.[] | {annotation_level, message, path, start_line}]"


def path_pending(repo: str, run_id: str) -> str:
    return f"repos/{repo}/actions/runs/{run_id}/pending_deployments"


def jq_of(path: str) -> str:
    """The projection a request is read with (the recordings hold what it gives)."""
    if path == "user":
        return JQ_ME
    if path.endswith("/pending_deployments"):
        return JQ_PENDING
    if "/jobs?" in path:
        return JQ_JOBS
    if "/annotations" in path:
        return JQ_ANNOTATIONS
    if path.endswith("/logs"):
        return ""  # text
    return JQ_RUNS if "/actions/" in path else JQ_REPO


def state_of(run: dict) -> str:
    """CI-3: a run's status and conclusion in the common set ("decide" is set from its pending deployments)."""
    st = run.get("status") or ""
    if st == "in_progress":
        return "running"
    if st != "completed":
        return "queued"  # queued, requested, pending, waiting
    c = run.get("conclusion") or ""
    if c in ("failure", "timed_out", "startup_failure"):
        return "failed"
    if c in ("cancelled", "stale"):
        return "canceled"
    if c == "action_required":
        return "queued"
    return "passed"  # success, neutral, skipped


def authors_of(run: dict) -> List[str]:
    """The head commit's author as GitHub gives it: the mail and the name; a noreply mail names the login too."""
    a = ((run.get("head_commit") or {}).get("author")) or {}
    out = [x for x in (a.get("email"), a.get("name")) if x]
    m = NOREPLY.match(a.get("email") or "")
    if m:
        out.append(m[1])
    return out


def to_build(run: dict, conn: str, repo: str, default: str, decision: Optional[dict] = None) -> Dict[str, Any]:
    wf = (run.get("path") or "").rsplit("/", 1)[-1] or str(run.get("name") or "")
    st = "decide" if decision else state_of(run)
    return build(src="github", conn=conn, id=str(run.get("id")), conf=f"{repo}/{wf}", conf_name=run.get("name") or wf,
                 project=repo, branch=run.get("head_branch") or "", default_branch=bool(default) and run.get("head_branch") == default,
                 number="", url=run.get("html_url") or "", queued=run.get("created_at"), started=run.get("run_started_at"),
                 finished=run.get("updated_at") if run.get("status") == "completed" else None, text=run.get("event") or "",
                 state=st, started_by=((run.get("triggering_actor") or run.get("actor") or {}).get("login")) or "",
                 authors=authors_of(run), decision=decision)


def runs(answer: Optional[dict]) -> List[dict]:
    """The runs of an answer that are builds here: a pull request's are its checks."""
    return [r for r in (answer or {}).get("workflow_runs", []) if r.get("event") not in ("pull_request", "pull_request_target")]


class GitHubActions(Adapter):
    kind = "github"
    capabilities = REQUIRED | {"approve", "log"}

    def _get(self, conn: dict, path: str) -> Any:
        out = connections.github.rest(path, jq=jq_of(path) or None, timeout=30, conf=conn)
        if not jq_of(path):
            return out or ""
        return json.loads(out) if out and out.strip() else {}

    def me(self, conn: dict) -> str:
        return conn.get("me") or (self._get(conn, path_me()) or {}).get("login") or ""

    @staticmethod
    def places(repos: Optional[List[tuple]]) -> Dict[str, List[str]]:
        """{repository: its session branches}, bounded."""
        out: Dict[str, List[str]] = {}
        for repo, br in repos or []:
            if repo and (repo in out or len(out) < MAX_REPOS):
                bs = out.setdefault(repo, [])
                if br and br not in bs and len(bs) < MAX_BRANCHES:
                    bs.append(br)
        return out

    def builds(self, conn: dict, branches: List[str], repos: Optional[List[tuple]] = None) -> Dict[str, Any]:
        places = self.places(repos)
        if not places or not connections.github.cli(conn):
            return {"me": conn.get("me") or "", "builds": []}
        me = self.me(conn)
        got: List[dict] = []
        failed: List[str] = []
        def one(place):
            repo, bs = place
            try:
                return self.repo_builds(conn, repo, bs, me), None
            except Exception as e:  # noqa: BLE001  one repository I may not read (no Actions, no access) is not all
                return [], f"{repo}: {e}"
        for builds, error in each(one, places.items()):  # CI-15 (#575): the repositories at once, in their order
            got += builds
            if error:
                failed.append(error)
        if failed and len(failed) == len(places):
            raise RuntimeError(failed[0])  # SRC-10: GitHub's error; what it had stays
        return {"me": me, "builds": got}

    def repo_builds(self, conn: dict, repo: str, bs: List[str], me: str) -> List[dict]:
        got: List[dict] = []
        default = (self._get(conn, path_repo(repo)) or {}).get("default_branch") or ""
        # the waiting ones first: a run read twice is the first one read (rules.latest), and only they say "decide"
        for r in runs(self._get(conn, path_waiting(repo))):
            pend = self._get(conn, path_pending(repo, str(r["id"]))) or []
            if pend:
                d = {"kind": "approve", "what": ", ".join(p["environment"]["name"] for p in pend),
                     "can": any(p.get("current_user_can_approve") for p in pend)}
                got.append(to_build(r, "github", repo, default, d))
        mine = [to_build(r, "github", repo, default) for r in runs(self._get(conn, path_mine(repo, me)))] if me else []
        for br in bs:
            mine += [to_build(r, "github", repo, default) for r in runs(self._get(conn, path_branch(repo, br)))]
        got += mine
        if default:
            for wf in self.workflows(mine):
                got += [to_build(r, "github", repo, default) for r in runs(self._get(conn, path_workflow(repo, wf, default)))]
        return got

    @staticmethod
    def workflows(got: List[dict]) -> List[str]:
        return list(dict.fromkeys(b["conf"].rsplit("/", 1)[-1] for b in got if b["conf"]))[:MAX_WORKFLOWS]

    def requests(self, conn: dict, branches: List[str], confs: Optional[List[str]] = None, me: str = "",
                 repos: Optional[List[tuple]] = None, default: str = "main", waiting: Optional[List[str]] = None) -> List[str]:
        """DEMO-12: the requests builds() sends for these repositories (each with that default branch), these workflows
        (confs: "owner/name/file") and these waiting runs ("owner/name/run id")."""
        me = conn.get("me") or me
        out = [] if conn.get("me") else [path_me()]
        for repo, bs in self.places(repos).items():
            out += [path_repo(repo), path_waiting(repo)]
            out += [path_pending(repo, w.rsplit("/", 1)[-1]) for w in waiting or [] if w.rsplit("/", 1)[0] == repo]
            out += [path_mine(repo, me)] if me else []
            out += [path_branch(repo, b) for b in bs]
            out += [path_workflow(repo, c.rsplit("/", 1)[-1], default) for c in confs or [] if c.rsplit("/", 1)[0] == repo]
        return out

    def details(self, conn: dict, build_id: str, project: str = "") -> Dict[str, Any]:
        jobs = [j for j in (self._get(conn, path_jobs(project, build_id)) or {}).get("jobs") or []
                if j.get("conclusion") in ("failure", "timed_out", "startup_failure")]
        problems: List[str] = []
        for j in jobs[:2]:
            steps = [s["name"] for s in j.get("steps") or [] if s.get("conclusion") == "failure"]
            problems += [f"{j['name']}: step {s} failed" for s in steps]
            problems += [f"{a.get('path') or ''}:{a.get('start_line') or ''} {a.get('message') or ''}".strip()
                         for a in self._get(conn, path_annotations(project, str(j["id"]))) or [] if a.get("annotation_level") == "failure"]
        log = self._get(conn, path_job_log(project, str(jobs[0]["id"]))) if jobs else ""
        return cut({"jobs": [{"name": j.get("name") or "", "url": j.get("html_url") or ""} for j in jobs], "problems": problems,
                    "log": to_error(strip_times(log if isinstance(log, str) else ""))})

    def approve(self, conn: dict, build_id: str, project: str = "") -> None:
        """Approves the environments of the run that I may approve, read again now (CI-10: as it is, not as it was)."""
        pend = [p for p in (self._get(conn, path_pending(project, build_id)) or []) if p.get("current_user_can_approve")]
        if not pend:
            raise RuntimeError("This run no longer waits for your approval")
        connections.github.post(path_pending(project, build_id), fields=["state=approved", "comment=Approved on MY CENTER"],
                                typed=[f"environment_ids[]={p['environment']['id']}" for p in pend], conf=conn)


ADAPTER = register(GitHubActions())
