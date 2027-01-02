"""Links for a session's branch: repo browse URL, PRs (Bitbucket/GitHub) and TeamCity builds. Cached, fetched in background."""
import json, os, re, subprocess, threading, time, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor

from ..settings import config as cfgmod
from ..services import connections
from . import fit
TTL = 120
_cache: dict = {}
_remote: dict = {}
_lock = threading.Lock()
_pool = ThreadPoolExecutor(max_workers=4)


def _run(cmd, timeout=20, env=None):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
    return r.stdout if r.returncode == 0 else None


REMOTES = os.path.join(cfgmod.DATA, "remotes.json")
_urls: dict = {"loaded": False, "map": {}, "dirty": False}  # SPD-2: dir -> [its git config's mtime, origin's URL]


def _stamp(cwd):
    """The mtime of the git config of the repository a folder is in (a worktree: its .git file): a remote that changes
    changes it. None for a folder in no repository."""
    d = os.path.abspath(cwd)
    while True:  # #824: a folder inside a repository is its root's: kept by the same stamp, never cached for good
        g = os.path.join(d, ".git")
        try:
            return os.stat(os.path.join(g, "config") if os.path.isdir(g) else g).st_mtime
        except OSError:
            if d == os.path.dirname(d):
                return None
            d = os.path.dirname(d)


def remote_url(cwd):
    """SPD-2 (#242): origin's URL of a folder; a repository's root is kept on disk by its git config's mtime, so after a
    restart the board asks git only for what changed."""
    if not cwd or not os.path.isdir(cwd):
        return ""
    stamp = _stamp(cwd)
    with _lock:
        if not _urls["loaded"]:
            _urls["loaded"] = True
            try:
                with cfgmod.read_open(REMOTES) as f:
                    got = json.load(f)
                _urls["map"].update({k: v for k, v in got.items() if isinstance(v, list) and len(v) == 2} if isinstance(got, dict) else {})
            except (OSError, ValueError):
                pass
        kept = _urls["map"].get(cwd)
    if stamp is not None and kept and kept[0] == stamp:
        return kept[1]
    url = (_run(["git", "-C", cwd, "remote", "get-url", "origin"], 5) or "").strip()
    if stamp is not None:
        with _lock:
            _urls["map"][cwd] = [stamp, url]
            _urls["dirty"] = True
    return url


def save_remotes():
    """Keep the remotes found (SPD-2) when they changed."""
    with _lock:
        if not _urls["dirty"]:
            return
        _urls["dirty"] = False
        data = {k: v for k, v in _urls["map"].items() if os.path.isdir(k)}
    tmp = REMOTES + ".tmp"
    try:
        with cfgmod.private_open(tmp) as f:
            json.dump(data, f)
        os.replace(tmp, REMOTES)
    except OSError:
        pass


def repo_of(cwd):
    """{'host': 'bb'|'gh'|'gl', 'project'/'owner', 'repo'} from `git remote get-url origin`, cached per cwd. A GitLab
    project ('gl') also has its full 'path' (nested groups: its owner is the group path) and its server's 'base'."""
    url = remote_url(cwd)  # #824: kept by the git config's stamp: a changed origin is read again
    conns = (connections.bitbucket.conf() or {}).get("url"), repr(cfgmod.sources("gitlab")), repr(cfgmod.sources("gitea"))
    kept = _remote.get(cwd)
    if kept and kept[:2] == (url, conns):  # the same origin on the same connections: the same repository
        return kept[2]
    info = None
    bb = connections.bitbucket.conf()
    if bb:
        host = re.escape(re.sub(r"^https?://", "", bb["url"].rstrip("/")))
        m = re.search(host + r"[:/](?:\d+/)?(?:scm/)?([^/]+)/([^/]+?)(?:\.git)?$", url)
        if m:
            info = {"host": "bb", "project": m[1].upper(), "repo": m[2]}
    m = re.search(r"github\.com[:/]([^/]+)/([^/]+?)(?:\.git)?$", url)
    if m:
        info = {"host": "gh", "owner": m[1], "repo": m[2]}
    info = gitea_of(url) or gitlab_of(url) or info
    _remote[cwd] = (url, conns, info)
    return info


def gitlab_of(url):
    """CI-5: a remote on a configured GitLab (its https or ssh address, under the server's own path when it has one)
    as {'host': 'gl', 'owner': the group path, 'repo', 'path', 'base': the server's URL}, else None."""
    for gl in cfgmod.sources("gitlab"):
        base = (gl.get("url") or "https://gitlab.com").rstrip("/")
        p = urllib.parse.urlsplit(base)
        host, root = re.escape(p.hostname or ""), re.escape(p.path.rstrip("/"))
        m = (re.fullmatch(rf"(?:https?|ssh)://(?:[^@/]+@)?{host}(?::\d+)?{root}/(.+?)(?:\.git)?/?", url or "")
             or re.fullmatch(rf"[^@/:]+@{host}:(.+?)(?:\.git)?/?", url or ""))
        if m and "/" in m[1]:
            owner, repo = m[1].rsplit("/", 1)
            return {"host": "gl", "owner": owner, "repo": repo, "path": m[1], "base": base}
    return None


def gitea_of(url):
    """A remote on a configured Gitea or Forgejo (https or ssh) as {'host': 'gt', 'owner', 'repo', 'path', 'base'},
    else None (#223)."""
    for gt in cfgmod.sources("gitea"):
        base = (gt.get("url") or "").rstrip("/")
        p = urllib.parse.urlsplit(base)
        if not p.hostname:
            continue
        host, root = re.escape(p.hostname), re.escape(p.path.rstrip("/"))
        m = (re.fullmatch(rf"(?:https?|ssh)://(?:[^@/]+@)?{host}(?::\d+)?{root}/([^/]+)/([^/]+?)(?:\.git)?/?", url or "")
             or re.fullmatch(rf"[^@/:]+@{host}:([^/]+)/([^/]+?)(?:\.git)?/?", url or ""))
        if m:
            return {"host": "gt", "owner": m[1], "repo": m[2], "path": f"{m[1]}/{m[2]}", "base": base}
    return None


def _prs(repo, branch):
    if repo["host"] == "gt":  # the pull requests of the branch (#223)
        gt = next((c for c in cfgmod.sources("gitea") if connections.gitea.base(c) == repo["base"]), None)
        d = connections.gitea.get(gt, connections.gitea.branch_pulls(repo["owner"], repo["repo"]), timeout=20) if gt else []
        state = lambda p: "MERGED" if p.get("merged") else "OPEN" if p.get("state") == "open" else "DECLINED"
        return [{"url": p["html_url"], "label": f"{repo['repo']}#{p['number']}", "state": state(p), "title": p.get("title")}
                for p in d or [] if (p.get("head") or {}).get("ref") == branch][:10]
    if repo["host"] == "gl":  # the merge requests of the branch (#184)
        gl = next((c for c in cfgmod.sources("gitlab") if connections.gitlab.base(c) == repo["base"]), None)
        d = connections.gitlab.get(gl, connections.gitlab.branch_mrs(repo["path"], branch), timeout=20) if gl else []
        st = {"opened": "OPEN", "merged": "MERGED", "closed": "DECLINED"}
        return [{"url": m["web_url"], "label": f"{repo['repo']}!{m['iid']}", "state": st.get(m.get("state"), "OPEN"), "title": m.get("title")}
                for m in d or []]
    if repo["host"] == "bb":
        ref = urllib.parse.quote("refs/heads/" + branch, safe="")
        d = connections.bitbucket.get(f"/rest/api/1.0/projects/{repo['project']}/repos/{repo['repo']}/pull-requests"
                    f"?at={ref}&direction=OUTGOING&state=ALL&limit=10", timeout=20) or {}
        base = connections.bitbucket.conf()["url"].rstrip("/")
        return [{"url": f"{base}/projects/{repo['project']}/repos/{repo['repo']}/pull-requests/{p['id']}",
                 "label": f"{repo['repo']}#{p['id']}", "state": p.get("state"), "title": p.get("title")} for p in d.get("values", [])]
    if not connections.github.cli():
        return []
    try:
        out = connections.github.run(["pr", "list", "-R", f"{repo['owner']}/{repo['repo']}", "--head", branch, "--state", "all",
                                      "--json", "number,url,state,title", "--limit", "10"], timeout=20)
    except Exception:
        out = None
    return [{"url": p["url"], "label": f"{repo['repo']}#{p['number']}", "state": p["state"], "title": p.get("title")} for p in json.loads(out or "[]")]


def _natkey(name):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", name or "")]


def _tc(branch):
    """Latest build of each configuration on the branch, grouped into build chains (as TeamCity shows them).

    Returns groups: {root, members (whole chain incl. root, natural order), count, state, status}.
    The root is a build no other build on the branch depends on, e.g. [3.1] Coverage on top of [3.0] Aggregate.
    """
    groups = []
    for tc in cfgmod.sources("teamcity"):
        groups += _tc_one(tc, branch)
    # running chains first, then failed, then green; bigger chains before single builds
    groups.sort(key=lambda g: (g["state"] == "finished", g["status"] == "SUCCESS", -g["count"]))
    return groups


def tc_builds_path(branch):
    """DEMO-12: the one request for a branch's builds; the board, the demo's stand-in test and bin/record.py use it."""
    loc = f"branch:(name:{branch}),defaultFilter:false,count:300"
    return ("/app/rest/builds?locator=" + urllib.parse.quote(loc, safe=":(),") +
            "&fields=build(id,number,status,state,buildTypeId,webUrl,composite,buildType(name,projectName),snapshot-dependencies(build(id)))")


def _tc_one(tc, branch):
    """The build chains of one TeamCity server; each group names the server's host."""
    out = connections.teamcity.api(tc, tc_builds_path(branch))
    server = re.sub(r"^https?://", "", (tc.get("url") or "").rstrip("/"))
    return tc_chains(json.loads(out) if out else {}, server)


def tc_chains(answer, server):
    """DEMO-12: the build chains in TeamCity's answer to tc_builds_path (tested on recorded real answers)."""
    latest = {}
    for b in answer.get("build", []):
        latest.setdefault(b["buildTypeId"], b)  # newest first
    by_id = {b["id"]: b for b in latest.values()}
    deps = {b["id"]: [x["id"] for x in (b.get("snapshot-dependencies") or {}).get("build", []) if x["id"] in by_id]
            for b in latest.values()}
    depended = {d for ds in deps.values() for d in ds}

    def slim(b):
        return {"id": b["id"], "url": b["webUrl"], "name": (b.get("buildType") or {}).get("name") or b["buildTypeId"],
                "number": b.get("number"), "state": b.get("state"), "status": b.get("status"),
                "composite": bool(b.get("composite")), "deps": deps.get(b["id"], []),
                "project": (b.get("buildType") or {}).get("projectName")}

    groups = []
    for root in (b for b in latest.values() if b["id"] not in depended):
        seen, stack = set(), [root["id"]]
        while stack:
            i = stack.pop()
            if i not in seen:
                seen.add(i)
                stack += deps.get(i, [])
        members = sorted((slim(by_id[i]) for i in seen), key=lambda m: _natkey(m["name"]))
        running = any(m["state"] != "finished" for m in members)
        failed = [m for m in members if m["state"] == "finished" and m["status"] != "SUCCESS"]
        # name a chain by its TeamCity project, e.g. "Payments Tool [Engine]"
        projects = {m["project"] for m in members if m.get("project")}
        path = projects.pop() if len(projects) == 1 else slim(root)["project"] or slim(root)["name"]
        groups.append({"root": slim(root), "title": path.split(" / ")[-1], "project_path": path, "members": members, "count": len(members),
                       "state": "running" if running else "finished",
                       "status": "FAILURE" if failed else "SUCCESS", "failed": len(failed),
                       "chain_url": root["webUrl"] + ("&" if "?" in root["webUrl"] else "?") + "buildTab=dependencies", "server": server})
    return groups


def browse_url(repo, branch):
    if repo["host"] == "gt":
        return f"{repo['base']}/{repo['path']}/src/branch/{urllib.parse.quote(branch, safe='/')}"
    if repo["host"] == "gl":
        return f"{repo['base']}/{repo['path']}/-/tree/{urllib.parse.quote(branch, safe='/')}"
    if repo["host"] == "bb":
        return f"{connections.bitbucket.conf()['url'].rstrip('/')}/projects/{repo['project']}/repos/{repo['repo']}/browse?at=" + urllib.parse.quote("refs/heads/" + branch, safe="")
    return f"https://github.com/{repo['owner']}/{repo['repo']}/tree/{urllib.parse.quote(branch, safe='/')}"


def _fetch(key, cwd, branch):
    res = {"ts": time.time(), "prs": [], "tc": [], "branch_url": None, "repo": None}
    try:
        repo = repo_of(cwd)
        if repo and branch:
            res["repo"] = repo["repo"]
            res["branch_url"] = browse_url(repo, branch)
            if branch not in fit.DEFAULT_BRANCHES:  # CARD-13: every other branch, develop too
                try:
                    res["prs"] = _prs(repo, branch)
                except Exception as ex:
                    res["error"] = "PR: " + str(ex)
                try:
                    res["tc"] = _tc(branch)
                except Exception as ex:
                    res["error"] = "TC: " + str(ex)
    finally:
        with _lock:
            _cache[key] = res


def get(cwd, branch):
    """Cached links for (cwd, branch); refreshes in the background when stale. Never blocks."""
    if not cwd or not branch:
        return None
    key = (cwd, branch)
    with _lock:
        c = _cache.get(key)
        stale = not c or time.time() - c["ts"] > TTL
        if stale:
            _cache[key] = {**(c or {"prs": [], "tc": []}), "ts": time.time()}  # mark in-flight
    if stale:
        _pool.submit(_fetch, key, cwd, branch)
    return c
