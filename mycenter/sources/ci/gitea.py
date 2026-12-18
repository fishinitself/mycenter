"""The Gitea Actions adapter of the CI layer (CI-1..CI-3, #223): workflow runs of Gitea and Forgejo in the common build
form, read over their REST API (connections.gitea: the token is a reference), with requests that are bounded by count
and say no dates. Actions are part of the Gitea source (CI-13): its "actions": false switches them off.

A run is a build; its workflow (the file under .gitea/workflows or .github/workflows) is the configuration, its
repository the project. A pull request's runs are its checks (CI-9) and are left out here. Gitea asks an approval only
for a pull request's runs from a fork, so no build of this layer waits for a decision.

Requests, per Gitea repository of my sessions (at most MAX_REPOS; each has a recording in tests/recorded/gitea-ci/,
DEMO-12):
  who I am             /user (unless the connection says "me")
  the repository       its default branch
  its workflows        their names (Gitea's run carries only the file)
  started by me        my latest runs (actor)
  my session branches  each branch's latest runs
  the default branch   the last two runs of each workflow I ran, there (CI-6: the latest and the one before it)
and, only on the user's click on Fix it (CI-11): the run's jobs (the failed ones and their failed steps) and the end
of the first failed job's log.
"""
import re, urllib.parse
from typing import Any, Dict, List, Optional

from ...services import connections
from ...settings import config as cfgmod
from . import REQUIRED, Adapter, build, cut, register
from .github import state_of, strip_times

API = "/api/v1"
COUNT_MINE, COUNT_BRANCH = 30, 20
MAX_REPOS, MAX_BRANCHES, MAX_WORKFLOWS = 10, 5, 10
NEVER = "1970-01-01T00:00:00Z"  # Gitea's time that was not yet
CLEAN_UP = re.compile(r"^Cleaning up container for job |^🏁\s+Job ")  # the runner's own end of a job


def _q(v: str) -> str:
    return urllib.parse.quote(v, safe="")


def path_me() -> str:
    return f"{API}/user"


def path_repo(repo: str) -> str:
    return f"{API}/repos/{repo}"


def path_workflows(repo: str) -> str:
    return f"{API}/repos/{repo}/actions/workflows"


def path_mine(repo: str, me: str) -> str:
    return f"{API}/repos/{repo}/actions/runs?actor={_q(me)}&limit={COUNT_MINE}"


def path_branch(repo: str, branch: str) -> str:
    return f"{API}/repos/{repo}/actions/runs?branch={_q(branch)}&limit={COUNT_BRANCH}"


def path_workflow(repo: str, workflow: str, branch: str) -> str:
    return f"{API}/repos/{repo}/actions/workflows/{_q(workflow)}/runs?branch={_q(branch)}&limit=2"


def path_jobs(repo: str, run_id: str) -> str:
    return f"{API}/repos/{repo}/actions/runs/{run_id}/jobs"


def path_job_log(repo: str, job_id: str) -> str:
    return f"{API}/repos/{repo}/actions/jobs/{job_id}/logs"


def when(t: Any) -> Optional[str]:
    return None if not t or t == NEVER else t


def workflow_of(run: dict) -> str:
    """The workflow's file: Gitea gives its path as "file.yml@refs/heads/branch"."""
    return (run.get("path") or "").split("@", 1)[0].rsplit("/", 1)[-1]


def to_error(log: str) -> str:
    """CI-11: a job's log without the runner's clean-up at its end. The step's output may come after the runner's
    "❌ Failure" line (they are written apart), so the cut is at the clean-up, not there."""
    lines = log.splitlines()
    end = next((i for i, x in enumerate(lines) if CLEAN_UP.search(x)), len(lines))
    return "\n".join(lines[:end])


def to_build(run: dict, conn: str, repo: str, default: str, names: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    wf = workflow_of(run)
    done = run.get("status") == "completed"
    who = ((run.get("trigger_actor") or run.get("actor") or {}).get("login")) or ""
    return build(src="gitea", conn=conn, id=str(run.get("id")), conf=f"{repo}/{wf}", conf_name=(names or {}).get(wf) or wf,
                 project=repo, branch=run.get("head_branch") or "", default_branch=bool(default) and run.get("head_branch") == default,
                 number=str(run.get("run_number") or ""), url=run.get("html_url") or "", queued=when(run.get("created_at")),
                 started=when(run.get("started_at")), finished=when(run.get("completed_at")) if done else None,
                 text=run.get("event") or "", state=state_of(run), started_by=who, authors=[who] if who else [])


def runs(answer: Any) -> List[dict]:
    """The runs of an answer that are builds here: a pull request's are its checks."""
    return [r for r in (answer or {}).get("workflow_runs") or [] if r.get("event") not in ("pull_request", "pull_request_target")]


class GiteaActions(Adapter):
    kind = "gitea"
    capabilities = REQUIRED | {"log"}

    def _get(self, conn: dict, path: str) -> Any:
        return connections.gitea.get(conn, path)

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
        if not places:
            return {"me": conn.get("me") or "", "builds": []}
        me = self.me(conn)
        got: List[dict] = []
        failed: List[str] = []
        for repo, bs in places.items():
            try:
                got += self.repo_builds(conn, repo, bs, me)
            except Exception as e:  # noqa: BLE001  one repository I may not read (no Actions, no access) is not all
                failed.append(f"{repo}: {e}")
        if failed and len(failed) == len(places):
            raise RuntimeError(failed[0])  # SRC-10: Gitea's error; what it had stays
        return {"me": me, "builds": got}

    def repo_builds(self, conn: dict, repo: str, bs: List[str], me: str) -> List[dict]:
        cid = cfgmod.instance_id("gitea", conn)
        default = (self._get(conn, path_repo(repo)) or {}).get("default_branch") or ""
        names = {w.get("id") or "": w.get("name") or "" for w in (self._get(conn, path_workflows(repo)) or {}).get("workflows") or []}
        mine = [to_build(r, cid, repo, default, names) for r in runs(self._get(conn, path_mine(repo, me)))] if me else []
        for br in bs:
            mine += [to_build(r, cid, repo, default, names) for r in runs(self._get(conn, path_branch(repo, br)))]
        got = list(mine)
        if default:
            for wf in self.workflows(mine):
                got += [to_build(r, cid, repo, default, names) for r in runs(self._get(conn, path_workflow(repo, wf, default)))]
        return got

    @staticmethod
    def workflows(got: List[dict]) -> List[str]:
        return list(dict.fromkeys(b["conf"].rsplit("/", 1)[-1] for b in got if b["conf"]))[:MAX_WORKFLOWS]

    def requests(self, conn: dict, branches: List[str], confs: Optional[List[str]] = None, me: str = "",
                 repos: Optional[List[tuple]] = None, default: str = "main") -> List[str]:
        """DEMO-12: the requests builds() sends for these repositories (each with that default branch) and these
        workflows (confs: "owner/name/file")."""
        me = conn.get("me") or me
        out = [] if conn.get("me") else [path_me()]
        for repo, bs in self.places(repos).items():
            out += [path_repo(repo), path_workflows(repo)]
            out += [path_mine(repo, me)] if me else []
            out += [path_branch(repo, b) for b in bs]
            out += [path_workflow(repo, c.rsplit("/", 1)[-1], default) for c in confs or [] if c.rsplit("/", 1)[0] == repo]
        return out

    def details(self, conn: dict, build_id: str, project: str = "") -> Dict[str, Any]:
        jobs = [j for j in (self._get(conn, path_jobs(project, build_id)) or {}).get("jobs") or [] if j.get("conclusion") == "failure"]
        problems = [f"{j.get('name') or ''}: step {s.get('name') or ''} failed" for j in jobs[:2]
                    for s in j.get("steps") or [] if s.get("conclusion") == "failure"]
        log = connections.gitea.call(conn, path_job_log(project, str(jobs[0]["id"]))) if jobs else ""
        return cut({"jobs": [{"name": j.get("name") or "", "url": j.get("html_url") or ""} for j in jobs], "problems": problems,
                    "log": to_error(strip_times(log or ""))})


ADAPTER = register(GiteaActions())
