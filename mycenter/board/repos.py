"""Where an object's work is: clones, worktrees, the directory a session starts in."""
from .. import agents
import os, re, subprocess, time, urllib.parse
from ..sessions import actions, fit, links, ops, places, workspace
from ..sources import prs
from ..settings import i18n
from ..services import connections
from . import base


def _same_repo(info, pr):
    if not info:
        return False
    if info.get("base") and pr.get("base") and info["base"].rstrip("/").lower() != pr["base"].rstrip("/").lower():
        return False  # (#816) another server's project of the same path
    if pr["src"] == "GT":
        return info.get("host") == "gt" and info.get("path", "").lower() == f"{pr['project']}/{pr['repo']}".lower()
    if pr["src"] == "GL":
        return info.get("host") == "gl" and info.get("path", "").lower() == (pr.get("path") or f"{pr['project']}/{pr['repo']}").lower()
    if pr["src"] == "BB":
        return info.get("host") == "bb" and info.get("project", "").upper() == pr["project"].upper() and info.get("repo") == pr["repo"]
    return info.get("host") == "gh" and info.get("owner", "").lower() == pr["project"].lower() and info.get("repo") == pr["repo"]


_clones: dict = {}


def find_clone(pr):
    """A local clone of the PR's repository: a directory of a session first, then the project roots."""
    if pr["key"] in _clones and os.path.isdir(_clones[pr["key"]] or ""):
        return _clones[pr["key"]]
    with base.INDEX.lock:
        cwds = list(dict.fromkeys(e.cwd for e in base.INDEX.entries.values() if e.cwd))
    for d in cwds + actions.projects():
        if os.path.isdir(os.path.join(d, ".git")) and _same_repo(links.repo_of(d), pr):
            _clones[pr["key"]] = d
            return d
    _clones[pr["key"]] = None
    return None


def clone_target(pr):
    """Where to clone a PR's repository: the project root that already holds the most clones from the same place
    (the same host, then the same owner or project), as <root>/<repo>."""
    host = {"BB": "bb", "GL": "gl", "GT": "gt"}.get(pr["src"], "gh")
    roots = [r for r in (os.path.expanduser(x) for x in actions.config()["roots"]) if os.path.isdir(r)] or [os.path.expanduser("~")]

    def score(root):
        n = 0
        for d in os.listdir(root):
            info = links.repo_of(os.path.join(root, d)) if os.path.isdir(os.path.join(root, d, ".git")) else None
            if info and info.get("host") == host:
                n += 1 + ((info.get("owner") or info.get("project") or "").lower() == pr["project"].lower())
        return n
    root = max(roots, key=score)  # the first root on a tie
    dest = os.path.join(root, pr["repo"])
    return dest if not os.path.exists(dest) else f"{dest}-{pr['project'].lower()}"


def _bb_clone_url(pr):
    """A Bitbucket repository's clone address in the form the other clones from that server use (ssh://git@host:7999/p/r.git
    or https://host/scm/p/r.git): the user's git is set up for that form. With none, the https form from the PR's link."""
    host = urllib.parse.urlparse(pr["url"]).hostname or ""
    for d in actions.projects():
        if not os.path.isdir(os.path.join(d, ".git")):
            continue
        code, url, _ = workspace._git(d, "remote", "get-url", "origin", timeout=5)
        if code == 0 and host and host in url and (links.repo_of(d) or {}).get("host") == "bb":
            return re.sub(r"[^/:]+/[^/]+?(\.git)?/?$", f"{pr['project'].lower()}/{pr['repo']}.git", url)
    return f"{pr['url'].split('/projects/')[0]}/scm/{pr['project'].lower()}/{pr['repo']}.git"  # .../projects/P/repos/r/pull-requests/N


def clone_repo(pr, dest):
    """A clone of the PR's repository at dest: an existing clone of it is taken as it is, otherwise it is cloned there
    (gh for GitHub, git for Bitbucket; no password prompt: git's credential helper or gh's login must do)."""
    dest = os.path.abspath(os.path.expanduser(dest.strip()))
    if os.path.isdir(os.path.join(dest, ".git")):
        if not _same_repo(links.repo_of(dest), pr):
            raise i18n.UserError("clone_other", path=dest, repo=pr["repo"])
    else:
        if os.path.exists(dest) and (not os.path.isdir(dest) or os.listdir(dest)):
            raise i18n.UserError("clone_busy", path=dest)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        ops.step("clone")  # SPD-5: on the coming session's card
        if pr["src"] == "BB":
            cmd = ["git", "clone", _bb_clone_url(pr), dest]
        elif pr["src"] == "GT":
            cmd = ["git", "clone", pr["url"].split("/pulls/")[0] + ".git", dest]
        elif pr["src"] == "GL":  # git, the way the user's git is set up for that server (its credential helper)
            cmd = ["git", "clone", pr["url"].split("/-/merge_requests/")[0] + ".git", dest]
        else:  # gh clones the way gh is set up (https or ssh)
            cmd = ["gh", "repo", "clone", pr["url"].split("/pull/")[0], dest]
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}  # no password prompt: nobody would see it
        env.setdefault("GIT_SSH_COMMAND", "ssh -o BatchMode=yes")
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=900, stdin=subprocess.DEVNULL, env=env)
        except (OSError, subprocess.TimeoutExpired) as ex:
            raise i18n.UserError("clone_failed", repo=pr["repo"], error=str(ex))
        if r.returncode:
            err = [x for x in (r.stderr or r.stdout).strip().splitlines() if x.strip()]
            raise i18n.UserError("clone_failed", repo=pr["repo"], error=err[-1] if err else f"exit {r.returncode}")
        workspace.fetched(dest)  # SPD-5: just cloned: no fetch right after it
    _clones[pr["key"]] = dest
    return dest


def clone_of(repo, host="gh"):
    """A local clone of a GitHub repository ("owner/name"), or of a GitLab project (host "gl": "group/sub/name"), among
    the session folders and project roots, or None."""
    owner, _, name = (repo or "").rpartition("/")
    if not owner or not name:
        return None
    want = {"host": host, "owner": owner, "repo": name}
    return next((d for d in candidate_dirs() if os.path.isdir(os.path.join(d, ".git")) and workspace.same_repo(links.repo_of(d), want)), None)


def candidate_dirs():
    with base.INDEX.lock:
        cwds = list(dict.fromkeys(e.cwd for e in base.INDEX.entries.values() if e.cwd and os.path.isdir(e.cwd)))
    return list(dict.fromkeys(actions.projects() + cwds))


def suggest_workspace(issue):
    snap = prs.snapshot()
    remembered = actions.prefix_dir(issue["key"].split("-")[0])
    entries, live = base.known()
    by_id = {e.id: e for e in entries}
    strong, mention = fit.for_key(issue["key"], entries, live, set(actions.load_state().get("tasks", {}).get(issue["key"], [])))
    dirs = [by_id[x["sid"]].cwd for x in strong if x["sid"] in by_id and by_id[x["sid"]].cwd]  # sessions about the issue, not ones that only mention it
    return workspace.suggest(issue, candidate_dirs(), snap["mine"] + snap["reviews"], connections.jira.get, remembered, dirs)


def work_dir(key=None, name=None, clone=None, branch=None, host=None):
    """S-4..S-6 for a session the board starts at once (a task from the Tasks window, a pull request, an item of a
    list): by the workspace's mode, its place (named after its key, or its name and the date) with a worktree of the
    clone, on the branch given or detached; or the clone as it is. Without a clone: the place, empty."""
    git = bool(clone and os.path.isdir(os.path.join(clone, ".git")))
    if clone and workspace.settings().get("mode") == "clone":
        return clone
    place = places.make(key=key, name=name)
    return places.add_repo(place, clone, key, branch, host) if git else place


def warm():
    """SPD-2 (#242): the remotes of the local repositories found in the background after the start (the session folders,
    the projects, the roots' clones), so a click that looks for a clone or where to clone does not wait for git."""
    roots = [r for r in (os.path.expanduser(x) for x in actions.config()["roots"]) if os.path.isdir(r)]
    dirs = candidate_dirs() + [os.path.join(r, d) for r in roots for d in sorted(os.listdir(r)) if os.path.isdir(os.path.join(r, d, ".git"))]
    for d in dict.fromkeys(dirs):
        try:
            links.repo_of(d)
        except Exception:
            pass
    links.save_remotes()


_kept: dict = {}  # SPD-3: key -> (at, the issue, where its work goes), as the dialog showed them
KEEP_ISSUE = 300


def issue_where(key, fresh=False):
    """SPD-3 (#242): an issue and where its work goes, as the new-session dialog asked for them a moment ago: Create
    takes them as they were shown, not asking Jira and the repositories again."""
    k = (key or "").strip().upper()
    got = _kept.get(k)
    if not fresh and got and time.time() - got[0] < KEEP_ISSUE:
        return got[1], got[2]
    issue = actions.jira_issue(key)
    w = where(issue)
    _kept[issue["key"]] = (time.time(), issue, w)
    return issue, w


def _live_cwds():
    return [(s.get("entry") or {}).get("cwd") for s in agents.live_sessions(base.INDEX)]


def places_view():
    """Settings → Where to work: the places the board made (S-12), the old ones housekeeping keeps because something
    would be lost there, and the latest it removed (S-13)."""
    from . import watch
    st = actions.load_state()
    days = int(workspace.settings().get("housekeeping_days") or 0)
    live, last = watch.activity()
    stale = {path: lost for path, _, lost in places.idle(days, live, last, blind=agents.blind())}  # nothing is removed here
    return {"places": [{**p, "idle": p["path"] in stale, "stale_lost": stale.get(p["path"]) or None} for p in places.listing(live)],
            "removed": (st.get("places_removed") or [])[:10], "days": days}


def remove_place(b):
    """Remove a place (S-12): {"removed"} or, with something to lose and no confirmation yet, {"lost"} to show."""
    return places.remove(b.get("path") or "", _live_cwds(), confirm=bool(b.get("confirm")), blind=agents.blind())  # #847


def add_place_repo(b):
    """S-6: one more repository of the user's in a place: a worktree of it at <place>/<repo>, on the place's task
    branch or detached. A place that is itself a worktree made before places holds only its own."""
    path, clone = os.path.realpath(b.get("path") or ""), os.path.realpath(os.path.expanduser(b.get("repo") or ""))
    reg = {os.path.realpath(p): (p, v) for p, v in places.registry().items()}  # as registered, the way sessions see it
    if path not in reg:
        raise i18n.UserError("no_place", path=path)
    place, entry = reg[path]
    if places.is_legacy(place):
        raise i18n.UserError("place_legacy", path=place)
    if not os.path.isdir(os.path.join(clone, ".git")):
        raise i18n.UserError("not_a_repo", path=clone)
    return {"cwd": places.add_repo(place, clone, entry.get("key"), None, (links.repo_of(clone) or {}).get("host"))}


def where(issue):
    """S-4: what the board proposes for a session for an issue: its project, as the issue's facts point to it (a pull
    request's repository, where its earlier sessions worked, its component, the last choice for its prefix), with the
    live sessions already working there (S-5); and its place, the one the task has or a new one, with the repository
    it will hold."""
    sg = suggest_workspace(issue)
    clone = sg.get("clone")
    git = bool(clone and os.path.isdir(os.path.join(clone, ".git")))
    place = places.for_key(issue["key"])
    live = [(s.get("entry") or {}).get("cwd") for s in agents.live_sessions(base.INDEX)]
    legacy = bool(place and places.is_legacy(place))
    return {"project": clone, "source": sg.get("source"), "pr": sg.get("pr"), "busy": len(places.live_in(clone, live)) if clone else 0,
            "place": place or os.path.join(places.root(), places.name_for(issue["key"])), "place_exists": bool(place),
            "repo": None if legacy or not git else os.path.basename(clone.rstrip("/")), "branch": sg.get("branch"),
            "mode": "place" if workspace.settings().get("mode") != "clone" else "project"}


def gone_dir(sid):
    """A closed session whose directory is gone (a removed worktree): {path, clone, branch} for the page to offer
    restoring it; None when the directory is there."""
    e = base.INDEX.entries.get(sid)
    if not e or not e.cwd or os.path.isdir(e.cwd):
        return None
    return {"path": e.cwd, "clone": workspace.clone_for(e.cwd, candidate_dirs()), "branch": e.branch if e.branch and e.branch != "HEAD" else None}
