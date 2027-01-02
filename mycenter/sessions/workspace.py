"""Where a session for an issue should run: find the issue's repository and, by default, give the task its own
git worktree. Everything specific (roots, worktree location, branch naming, hint order) comes from the config:

  "workspace": {
    "mode": "worktree",                        # worktree | clone : the default choice in the dialog
    "worktree_root": "~/worktrees",
    "branch": {"github": null, "bitbucket": null},   # name template for a new branch, e.g. "{key}"; null = detached
    "hints": ["pr", "session", "component", "prefix"],  # how to find the repository, in order
    "fetch": true                               # git fetch before creating a worktree
  }
"""
import json, os, re, subprocess, threading, time, urllib.parse

from ..settings import config as cfgmod
from ..services import connections
from . import links, ops
from ..settings.i18n import UserError
from ..services import issuekeys

DEFAULTS = {"mode": "worktree", "worktree_root": "~/worktrees", "housekeeping_days": 7,
            "branch": {"github": None, "bitbucket": None}, "hints": ["pr", "session", "component", "prefix"], "fetch": True}


def settings():
    c = dict(DEFAULTS)
    c.update(cfgmod.get().get("workspace") or {})
    return c


def _git(cwd, *args, timeout=60):
    r = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


# ---- repository identity ------------------------------------------------------

def repo_of_url(url):
    """PR URL -> {host, project|owner, repo, number} (a GitLab merge request: also its path and server)."""
    m = re.search(r"github\.com/([^/]+)/([^/]+)/pull/(\d+)", url or "")
    if m:
        return {"host": "gh", "owner": m[1], "repo": m[2], "number": int(m[3])}
    m = re.match(r"(.+?/[^/]+/[^/]+)/pulls/(\d+)$", url or "")
    g = links.gitea_of(m[1] + ".git") if m else None
    if g:
        return {**g, "number": int(m[2])}
    m = re.match(r"(.+?)/-/merge_requests/(\d+)", url or "")
    g = links.gitlab_of(m[1] + ".git") if m else None
    if g:
        return {**g, "number": int(m[2])}
    bb = cfgmod.source("bitbucket") or {}
    if bb.get("url"):
        host = re.escape(re.sub(r"^https?://", "", bb["url"].rstrip("/")))
        m = re.search(host + r"/projects/([^/]+)/repos/([^/]+)/pull-requests/(\d+)", url or "")
        if m:
            return {"host": "bb", "project": m[1].upper(), "repo": m[2], "number": int(m[3])}
    return None


def _server(x):
    return (x.get("base") or "").rstrip("/").lower()


def same_repo(a, b):
    """One repository: the same kind of host, path and (#816) server: two GitLabs or Gitea with the same project path
    are two repositories."""
    if not a or not b or a.get("host") != b.get("host") or a.get("repo") != b.get("repo"):
        return False
    if _server(a) and _server(b) and _server(a) != _server(b):
        return False
    if a["host"] == "bb":
        return a.get("project", "").upper() == b.get("project", "").upper()
    return a.get("owner", "").lower() == b.get("owner", "").lower()


_clone_cache: dict = {}


def find_clone(info, candidates):
    """The main local clone of a repository among candidate directories (not one of its worktrees)."""
    key = json.dumps({k: info.get(k) for k in ("host", "owner", "project", "repo", "base")}, sort_keys=True)
    if key in _clone_cache and os.path.isdir(_clone_cache[key] or ""):
        return _clone_cache[key]
    found = None
    for d in candidates:
        if os.path.isdir(os.path.join(d, ".git")) and same_repo(links.repo_of(d), info):  # .git is a dir only in a main clone
            found = d
            break
    _clone_cache[key] = found
    return found


def clone_by_name(name, candidates):
    for d in candidates:
        if os.path.basename(d.rstrip("/")) == name and os.path.isdir(os.path.join(d, ".git")):
            return d
    return None


# ---- PRs of an issue -----------------------------------------------------------

def issue_pr_urls(inst, issue_key, jira_get):
    """PR links of an issue in Jira: remote links (GitHub) and the development panel (Bitbucket)."""
    urls = []
    try:
        for r in jira_get(inst, f"/rest/api/2/issue/{issue_key}/remotelink"):
            u = (r.get("object") or {}).get("url") or ""
            if repo_of_url(u):
                urls.append(u)
    except Exception:
        pass
    try:
        iid = jira_get(inst, f"/rest/api/2/issue/{issue_key}?fields=id")["id"]
        d = jira_get(inst, f"/rest/dev-status/latest/issue/detail?issueId={iid}&applicationType=stash&dataType=pullrequest")
        for x in d.get("detail") or []:
            for p in x.get("pullRequests") or []:
                if p.get("status") == "OPEN" and repo_of_url(p.get("url")):
                    urls.append(p["url"])
    except Exception:
        pass
    return list(dict.fromkeys(urls))


def pr_branch(info, known):
    """Head branch of a PR: from the PR engine's snapshot if it has it, else from the server."""
    if known:
        return known
    try:
        if info["host"] == "gt":
            gt = next(c for c in cfgmod.sources("gitea") if connections.gitea.base(c) == info["base"])
            return (connections.gitea.get(gt, connections.gitea.pull(info["owner"], info["repo"], info["number"])).get("head") or {}).get("ref") or None
        if info["host"] == "gl":
            gl = next(c for c in cfgmod.sources("gitlab") if connections.gitlab.base(c) == info["base"])
            p = urllib.parse.quote(info["path"], safe="")
            return connections.gitlab.get(gl, f"/api/v4/projects/{p}/merge_requests/{info['number']}").get("source_branch") or None
        if info["host"] == "gh":
            return connections.github.rest(f"repos/{info['owner']}/{info['repo']}/pulls/{info['number']}", jq=".head.ref",
                                           timeout=30).strip() or None
        d = connections.bitbucket.get(f"/rest/api/1.0/projects/{info['project']}/repos/{info['repo']}/pull-requests/{info['number']}")
        return d["fromRef"]["displayId"]
    except Exception:
        return None


# ---- suggestion ----------------------------------------------------------------

def suggest(issue, candidates, prs_snapshot, jira_get, remembered=None, session_dirs=()):
    """-> {clone, repo, branch, pr, source}: the repository an issue's facts point to, by the hints in order."""
    ws = settings()
    key = issue["key"]
    inst = issuekeys.jira_for(key)
    clone = branch = pr = source = None
    for hint in ws["hints"]:
        if clone:
            break
        if hint == "pr":
            urls = [p["url"] for p in prs_snapshot if key in (p.get("keys") or [])]
            urls += issue_pr_urls(inst, key, jira_get) if inst else []
            for u in dict.fromkeys(urls):
                info = repo_of_url(u)
                c = find_clone(info, candidates) if info else None
                if c:
                    known = next((p.get("branch") for p in prs_snapshot if p["url"] == u), None)
                    clone, pr, source = c, u, "pr"
                    branch = pr_branch(info, known)
                    break
        elif hint == "session":  # where earlier sessions about the issue worked
            for d in session_dirs:
                d = os.path.expanduser(d or "")
                if os.path.isdir(d):
                    top = _git(d, "rev-parse", "--show-toplevel")[1] if os.path.exists(os.path.join(d, ".git")) else ""
                    main = _main_clone(top) if top else None
                    clone, source = main or d, "session"
                    break
        elif hint == "component":
            for comp in issue.get("components") or []:
                c = clone_by_name(comp, candidates)
                if c:
                    clone, source = c, "component"
                    break
        elif hint == "prefix" and remembered:
            d = os.path.expanduser(remembered)
            if os.path.isdir(d):
                clone, source = d, "prefix"
    # what the facts point to; where the session then works (its place or this project) is the user's (places.py)
    return {"clone": clone, "branch": branch, "pr": pr, "source": source, "repo": os.path.basename(clone.rstrip("/")) if clone else None}


# ---- worktree ------------------------------------------------------------------

def _main_clone(top):
    """The main clone a worktree belongs to (or the directory itself when it is one)."""
    rc, out, _ = _git(top, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if rc == 0 and out.endswith("/.git"):
        return out[:-5]
    return top


def _worktrees(clone):
    """branch -> path of the clone's worktrees (the main clone included)."""
    rc, out, _ = _git(clone, "worktree", "list", "--porcelain")
    res, path = {}, None
    for line in out.splitlines():
        if line.startswith("worktree "):
            path = line[9:]
        elif line.startswith("branch refs/heads/") and path:
            res[line[18:]] = path
    return res


def _default_ref(clone):
    rc, out, _ = _git(clone, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    return out if rc == 0 and out else "origin/main"


def clone_for(path, candidates):
    """The main clone a vanished worktree came from: a git clone among the candidate directories whose name is one of
    the path's folders, the nearest to its end first ({root}/{repo}/{key} gives the repo's name just above the key)."""
    parts = [p for p in os.path.normpath(os.path.expanduser(path)).split(os.sep) if p][:-1]
    clones = {}
    for c in candidates:
        if os.path.isdir(os.path.join(c, ".git")):  # a main clone (a worktree has a .git file)
            clones.setdefault(os.path.basename(c.rstrip("/")), c)
    for name in reversed(parts):
        if name in clones:
            return clones[name]
    return None


FETCH_FRESH = 60  # SPD-5: a fetch this many seconds old still serves
_fetched: dict = {}  # the clone's real path -> when it was fetched (or cloned)
_fetch_locks: dict = {}
_fetch_guard = threading.Lock()


def fetched(clone):
    """SPD-5: the clone is as fresh as a fetch now (it was just cloned)."""
    _fetched[os.path.realpath(clone)] = time.time()


def fetch_origin(clone):
    """SPD-5 (#243): git fetch origin, one at a time per repository; one done in the last FETCH_FRESH seconds (or a
    clone made then) serves, and a second asker waits for the running one instead of starting its own. Only one that
    succeeded is kept (#824): a failed one is tried again by the next asker. True when origin's state is fresh; False:
    the work goes on with what the clone had."""
    key = os.path.realpath(clone)
    with _fetch_guard:
        lock = _fetch_locks.setdefault(key, threading.Lock())
    with lock:
        if time.time() - _fetched.get(key, 0) < FETCH_FRESH:
            return True
        ops.step("fetch")
        if _git(clone, "fetch", "--quiet", "origin", timeout=120)[0]:
            return False
        _fetched[key] = time.time()
        return True


def restore_worktree(clone, path, branch=None):
    """Make a vanished worktree again at the same path (a session resumes only in its own directory): on its branch
    when that still exists and is free, else detached at the default branch. Returns what it was made on."""
    path = os.path.expanduser(path)
    if os.path.isdir(path):
        return {"on": "existing"}
    if settings().get("fetch", True):
        fetch_origin(clone)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    _git(clone, "worktree", "prune")  # the vanished one's record, so the path is free again
    ops.step("worktree")
    if branch and branch != "HEAD" and branch not in _worktrees(clone) and (
            _git(clone, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}")[0] == 0
            or _git(clone, "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{branch}")[0] == 0):
        rc, out, err = _git(clone, "worktree", "add", path, branch, timeout=120)
        if rc == 0:
            return {"on": branch}
    base = _default_ref(clone)
    rc, out, err = _git(clone, "worktree", "add", "--detach", path, base, timeout=120)
    if rc:
        raise UserError("worktree_failed", error=(err or out)[:300])
    return {"on": base}


def expected_branch(key, branch=None, host=None, ws=None):
    """#849: the branch a task works on: the one asked for, else the settings' template for its host made with its key
    (branch.github / branch.bitbucket), else none (a detached worktree)."""
    if branch:
        return branch
    tmpl = ((ws if ws is not None else settings()).get("branch") or {}).get("github" if host == "gh" else "bitbucket")
    return tmpl.format(key=key) if tmpl and key else None


def host_of(clone, host=None):
    """#855: the host whose branch template a task follows: the one the caller knows, else its clone's remote's."""
    return host or ((links.repo_of(clone) or {}).get("host") if clone else None)


def reuse(clone, path, key, branch=None, host=None):
    """#849: an existing folder a task would run in, checked as ensure_worktree checks one: this clone's, on the branch
    the task works on (the template's when none is asked for); else the user is told and nothing is switched."""
    return _own(clone, os.path.expanduser(path), expected_branch(key, branch, host_of(clone, host)))


def ensure_worktree(clone, path, key, branch=None, host=None):
    """Create (or reuse) the task's worktree. Returns the directory to run the session in."""
    ws = settings()
    path = os.path.expanduser(path)
    want = expected_branch(key, branch, host_of(clone, host), ws)  # #849: the template's branch is known before a reuse is checked
    if os.path.isdir(path):  # already there: reused only if it is this clone's, on this branch (#824)
        return _own(clone, path, want)
    if want:
        taken = _worktrees(clone).get(want)
        if taken and os.path.isdir(taken):
            return _own(clone, taken, want)  # the branch is checked out somewhere: work there (SPD-5: no fetch for it)
        if taken:  # #824: a vanished worktree's record holds the branch: let it go, then make it here
            _git(clone, "worktree", "prune")
    if ws.get("fetch", True):
        fetch_origin(clone)
    if branch:
        args = ["worktree", "add", path, branch]  # git creates a tracking branch from origin/<branch> if needed
    else:
        base = _default_ref(clone)
        args = ["worktree", "add", "-b", want, path, base] if want else ["worktree", "add", "--detach", path, base]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    ops.step("worktree")
    rc, out, err = _git(clone, *args, timeout=120)
    if rc:
        raise UserError("worktree_failed", error=(err or out)[:300])
    return path


def _own(clone, path, branch):
    """#824: a folder a task would run in, if it is a worktree of this clone (git's common dir is the clone's) and on the
    task's branch when it has one; else the user is told, and nothing of it is touched or switched."""
    common = lambda d: _git(d, "rev-parse", "--path-format=absolute", "--git-common-dir")
    rc, got, _ = common(path)
    rc2, want, _ = common(clone)
    if rc or rc2 or os.path.realpath(got) != os.path.realpath(want):
        raise UserError("worktree_not_repo", path=path)
    if branch:
        rc, on, _ = _git(path, "symbolic-ref", "--short", "HEAD")
        if rc or on != branch:
            raise UserError("worktree_other_branch", path=path, branch=branch)
    return path


def git_root(d):
    """The main clone of the git repository a folder is in (a worktree's main clone), or None."""
    d = os.path.realpath(d)
    while d and d != os.path.dirname(d):
        if os.path.exists(os.path.join(d, ".git")):
            gf = os.path.join(d, ".git")
            if os.path.isfile(gf):  # a worktree: its main clone
                try:
                    with open(gf, encoding="utf-8") as f:
                        m = re.search(r"gitdir:\s*(.+?)/\.git/worktrees/", f.read())
                    if m:
                        return m[1]
                except OSError:
                    pass
            return d
        d = os.path.dirname(d)
    return None
