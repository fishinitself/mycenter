"""Where a session works (docs/rules.md S-4..S-6, S-11): one of the user's own projects, left as it is, or a place: a
folder the board makes for a piece of work under the workspace's worktree_root, <root>/<name>/<repo> for each
repository it holds.

A place made for a task is named after its key, else after the session and the date. The places the board made are
kept in state.json ("places": {path: {name, key, created, repos}}), so the board only ever cleans up its own (S-13).
A worktree made before places (<root>/<KEY> itself a worktree) is a place that holds its one repository at its root:
it is adopted where it is, since a session resumes only in its own directory."""
import datetime, os, re, time

from . import actions, workspace


def root():
    return os.path.expanduser(workspace.settings()["worktree_root"])


def registry(st=None):
    return (st if st is not None else actions.load_state()).get("places") or {}


def of_cwd(cwd, reg=None):
    """S-12 (#493): the place a folder is in, as registered, or None: the place itself or a folder in it."""
    if not cwd:
        return None
    real = os.path.realpath(os.path.expanduser(cwd))
    for p in (reg if reg is not None else registry()):
        rp = os.path.realpath(p)
        if (real == rp or real.startswith(rp.rstrip(os.sep) + os.sep)) and os.path.isdir(p):
            return p
    return None


def _slug(text):
    return re.sub(r"[^A-Za-z0-9._-]+", "-", text or "").strip("-.")[:60] or "session"


def name_for(key=None, name=None, today=None):
    """A place's name: the task's key, or the date and the session's name ("2026-11-29-sonar-flaky")."""
    if key:
        return _slug(key)
    return (today or datetime.date.today()).isoformat() + "-" + _slug(name)


def for_key(key):
    """The place of a task, or None: the one registered for the key, else a folder of the root named after it (a
    place made before the registry, or a worktree made before places)."""
    for path, p in registry().items():
        if p.get("key") == key and os.path.isdir(path):
            return path
    old = os.path.join(root(), _slug(key))
    return old if os.path.isdir(old) else None


def is_legacy(place):
    """A worktree made before places: the place is the repository itself."""
    return os.path.exists(os.path.join(place, ".git"))


def _register(path, key=None, repo=None, adopted=False):
    def upd(st):
        p = st.setdefault("places", {}).setdefault(path, {"name": os.path.basename(path), "key": key, "created": time.time(), "repos": []})
        if adopted and "adopted" not in p:
            p["adopted"] = True  # #849: a folder found by its name, not made by the board: housekeeping never removes it
        if key and not p.get("key"):
            p["key"] = key
        if repo and repo not in p["repos"]:
            p["repos"].append(repo)
    actions.update_state(upd)


def make(key=None, name=None):
    """The place for a piece of work: the task's own when it has one (found again for every session of the task), else
    a new folder; it is registered either way."""
    path = for_key(key) if key else None
    adopted = bool(path) and path not in registry()  # #849: there before, under the task's name: not the board's own
    if not path:
        path = base = os.path.join(root(), name_for(key, name))
        n = 2
        while os.path.exists(path):  # a name taken by another piece of work
            path, n = f"{base}-{n}", n + 1
        os.makedirs(path)
    _register(path, key, adopted=adopted)
    return path


def add_repo(place, clone, key=None, branch=None, host=None):
    """A worktree of the user's repository in the place (S-6): <place>/<repo>, on the task's branch or detached.
    Returns the directory the session works in. A place that is itself a worktree holds only that one."""
    if is_legacy(place):  # #849: it is the repository: this clone's, on the task's branch, or the user is told
        return workspace.reuse(clone, place, key or os.path.basename(place), branch, host)
    path = workspace.ensure_worktree(clone, os.path.join(place, os.path.basename(clone.rstrip("/"))), key or os.path.basename(place), branch, host)
    _register(place, key, clone)
    return path


def live_in(folder, live_cwds):
    """The live sessions' directories inside a folder (S-5: the board warns before a second session works there)."""
    folder = os.path.realpath(os.path.expanduser(folder))
    return [c for c in live_cwds if c and (os.path.realpath(c) == folder or os.path.realpath(c).startswith(folder + os.sep))]


def _git(cwd, *args):
    return workspace._git(cwd, *args)


def repos_in(place):
    """The git working copies in a place: the place itself for a worktree made before places, else its subfolders."""
    if is_legacy(place):
        return [place]
    return [os.path.join(place, d) for d in sorted(os.listdir(place)) if os.path.exists(os.path.join(place, d, ".git"))]


# #847: files git ignores that are still one's own work (secrets, local databases): counted as changes
PRECIOUS = (":(glob)**/.env", ":(glob)**/.env.*", ":(glob)**/*.db", ":(glob)**/*.sqlite", ":(glob)**/*.sqlite3")


def check(place, blind=()):
    """What removing the place would lose (S-12): per working copy the changes not committed (every untracked file,
    whatever git's status.showUntrackedFiles says, and the ignored PRECIOUS ones) and the commits not pushed, and the
    place's own files outside them (a session's .claude folder aside). blind: the agents that did not answer: a session
    of theirs may work here (#847)."""
    lost = [{"agents": sorted(blind)}] if blind else []
    for r in repos_in(place):
        if os.path.isdir(os.path.join(r, ".git")):  # #857: a clone of its own, not a worktree: its branches, stashes and
            lost.append({"repo": os.path.basename(r), "clone": True})  # history go with it; the board makes only worktrees
            continue
        rc, out, err = _git(r, "status", "--porcelain=v1", "--untracked-files=all")
        if rc == 0:
            rc3, out3, err3 = _git(r, "ls-files", "--others", "--ignored", "--exclude-standard", "--", *PRECIOUS)
            rc, out, err = (rc3, out + "\n" + out3, err3) if rc3 else (rc, out + "\n" + out3, err)
        rc2, out2, err2 = _git(r, "log", "--oneline", "HEAD", "--not", "--remotes")
        if rc != 0 or rc2 != 0:  # ARCH-22 (#806): git could not say: as much to lose as can be, never nothing
            lost.append({"repo": os.path.basename(r), "unknown": ((err if rc else err2) or "git failed").strip()[:200]})
            continue
        changes = len([x for x in out.splitlines() if x.strip()])
        commits = len([x for x in out2.splitlines() if x.strip()])
        if changes or commits:
            lost.append({"repo": os.path.basename(r), "changes": changes, "commits": commits})
    if not is_legacy(place):
        own = [f for f in os.listdir(place) if f != ".claude" and not os.path.exists(os.path.join(place, f, ".git"))]
        if own:
            lost.append({"files": sorted(own)[:20], "n_files": len(own)})
    return lost


def remove(place, live_cwds, confirm=False, blind=()):
    """Remove a place the board made (S-12): never while a live session works in it; with something to lose only when
    the user confirmed after seeing it. A worktree leaves its repository too. -> {"removed": path} | {"lost": [...]}"""
    import shutil
    from ..settings.i18n import UserError
    place = os.path.realpath(place)
    reg = {os.path.realpath(p): p for p in registry()}
    if place not in reg or not os.path.isdir(place):
        raise UserError("no_place", path=place)
    if live_in(place, live_cwds):
        raise UserError("place_busy", path=place)
    lost = check(place, blind)
    if lost and not confirm:
        return {"lost": lost}
    for r in repos_in(place):
        common = _git(r, "rev-parse", "--path-format=absolute", "--git-common-dir")[1]
        main = os.path.dirname(common) if common else None
        if main and os.path.realpath(main) != os.path.realpath(r):
            _git(main, "worktree", "remove", "--force", r)
    shutil.rmtree(place, ignore_errors=True)
    if os.path.exists(place):  # ARCH-22 (#806): removed only when it is gone; it stays the board's to try again
        raise UserError("place_not_removed", path=place)
    actions.update_state(lambda st: (st.get("places") or {}).pop(reg[place], None))
    return {"removed": place}


def listing(live_cwds):
    """The places the board made that are still there, newest first: with their task, repositories and live sessions."""
    out = []
    for path, p in registry().items():
        if os.path.isdir(path):
            out.append({"path": path, "name": p.get("name") or os.path.basename(path), "key": p.get("key"), "created": p.get("created"),
                        "repos": [os.path.basename(r) for r in repos_in(path)], "live": len(live_in(path, live_cwds)), "legacy": is_legacy(path)})
    return sorted(out, key=lambda x: -(x["created"] or 0))


SKIP = {".git", "node_modules", ".gradle", "target", "build", "dist", ".venv", "venv", "__pycache__", ".idea"}


def last_change(place, limit=20000):
    """When a file in the place last changed (big generated folders aside); None when there are more files than the
    board looks at, so such a place is never taken for an idle one."""
    newest, n = os.path.getmtime(place), 0
    for d, dirs, files in os.walk(place):
        dirs[:] = [x for x in dirs if x not in SKIP]
        for f in files:
            n += 1
            if n > limit:
                return None
            try:
                newest = max(newest, os.lstat(os.path.join(d, f)).st_mtime)
            except OSError:
                pass
    return newest


def idle(days, live_cwds, sessions_last, now=None, blind=()):
    """S-13: the board's places nobody has worked in for `days`: no live session, no session active in it and no file
    changed since. Nothing is removed here. sessions_last: {a session's cwd: when it was last active}.
    -> [(path, its registry entry, what removing it would lose)]"""
    out = []
    if not days:
        return out
    now = now or time.time()
    edge = now - days * 86400
    for path, p in list(registry().items()):
        if not os.path.isdir(path):  # removed by hand: forget it
            actions.update_state(lambda st, path=path: (st.get("places") or {}).pop(path, None))
            continue
        if live_in(path, live_cwds) or p.get("adopted"):  # #849: a folder the board found, not made, is never removed
            continue
        used = max([t for c, t in sessions_last.items() if t and live_in(path, [c])] + [p.get("created") or 0])
        if used >= edge:
            continue
        changed = last_change(path)
        if changed is None or changed >= edge:
            continue
        out.append((path, p, check(path, blind)))
    return out


def housekeep(days, live_cwds, sessions_last, now=None, blind=(), fresh=None):
    """S-13: remove the idle places with nothing to lose; an idle place with something to lose stays, for the user to
    look at. Each removal is kept in the history ("places_removed"). #847: while an agent does not answer (blind) a
    place may hold a session of its: nothing is removed; fresh() -> (live cwds, blind) is asked again just before each
    removal, as Close all reads each session again before closing it.
    -> {"removed": [names], "kept": [{"name", "path", "lost"}]}"""
    out: dict = {"removed": [], "kept": []}
    now = now or time.time()
    for path, p, lost in idle(days, live_cwds, sessions_last, now, blind):
        if not lost and fresh:
            live_cwds, blind = fresh()
            lost = [{"agents": sorted(blind)}] if blind else []
        if lost:
            out["kept"].append({"name": p.get("name") or os.path.basename(path), "path": path, "lost": lost})
            continue
        try:
            r = remove(path, live_cwds, blind=blind)
        except Exception as e:  # ARCH-22 (#806): not removed (busy now, or the disk refused): kept, with why
            out["kept"].append({"name": p.get("name") or os.path.basename(path), "path": path, "lost": [{"error": str(e)[:200]}]})
            continue
        if "removed" not in r:  # something to lose turned up since idle() looked
            out["kept"].append({"name": p.get("name") or os.path.basename(path), "path": path, "lost": r.get("lost") or []})
            continue
        rec = {"name": p.get("name") or os.path.basename(path), "path": path, "key": p.get("key"), "at": now, "why": f"nobody worked in it for {days} days"}
        actions.update_state(lambda st, rec=rec: st.__setitem__("places_removed", ([rec] + (st.get("places_removed") or []))[:50]))
        out["removed"].append(rec["name"])
    return out
