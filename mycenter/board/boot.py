"""The board's start: it answers at once (its page, styles, scripts and /api/version), while the first index of the
transcripts is built (seconds on a long history) and then the workers start. A call before then gets 503 with how
far the index has got, and the page waits for it."""
import threading, time

from mycenter.board import base, checks, recaps, repos, watch
from mycenter.sources import builds, feed, lists, mail, prs

READY = threading.Event()
READY.set()  # set for the tests and tools that use the handler directly; server.main() clears it until start() is done


def indexing():
    """What a call made before the first index gets (503)."""
    return {"indexing": True, "error": "indexing", "progress": getattr(base.INDEX, "progress", None)}


def session_branches():
    """CI-5: the branches of my sessions: live ones first, then those active in the last days."""
    from mycenter.sessions import fit
    entries, live = fit.known(base.INDEX)
    now, out = time.time(), []
    for e in sorted(entries, key=lambda e: (e.id not in live, -(e.mtime or 0))):
        if e.branch and (e.id in live or now - (e.mtime or 0) < builds.DAYS * 86400) and e.branch not in out:
            out.append(e.branch)
    return out


def session_repos():
    """CI-5: (GitHub "owner/name", branch) of my sessions, in the order of session_branches."""
    from mycenter.sessions import fit, links
    entries, live = fit.known(base.INDEX)
    now, out = time.time(), []
    for e in sorted(entries, key=lambda e: (e.id not in live, -(e.mtime or 0))):
        if e.cwd and (e.id in live or now - (e.mtime or 0) < builds.DAYS * 86400):
            r = links.repo_of(e.cwd)
            if r and r.get("host") == "gh" and (r["owner"] + "/" + r["repo"], e.branch) not in out:
                out.append((r["owner"] + "/" + r["repo"], e.branch))
    return out


def session_projects():
    """CI-5: (a GitLab's or a Gitea's URL, the project's path, branch) of my sessions, in the order of session_branches."""
    from mycenter.sessions import fit, links
    entries, live = fit.known(base.INDEX)
    now, out = time.time(), []
    for e in sorted(entries, key=lambda e: (e.id not in live, -(e.mtime or 0))):
        if e.cwd and (e.id in live or now - (e.mtime or 0) < builds.DAYS * 86400):
            r = links.repo_of(e.cwd)
            if r and r.get("host") in ("gl", "gt") and (r["base"], r["path"], e.branch) not in out:
                out.append((r["base"], r["path"], e.branch))
    return out


def start():
    """The first index of the transcripts, then the workers and the feeds; then the board answers every call."""
    print("indexing transcripts…", flush=True)
    t0 = time.time()
    base.INDEX.scan_all()
    print(f"indexed {len(base.INDEX.entries)} transcripts in {time.time() - t0:.1f}s", flush=True)
    threading.Thread(target=watch.indexer, daemon=True).start()
    threading.Thread(target=watch.activity_worker, daemon=True).start()
    from .. import agents
    for a in agents.AGENTS.values():  # AG-9 (#462): the agents' model lists, read before Settings asks
        a.catalog()
    threading.Thread(target=watch.applier, daemon=True).start()
    threading.Thread(target=watch.front_watcher, daemon=True).start()
    threading.Thread(target=watch.housekeeper, daemon=True).start()
    threading.Thread(target=checks.worker, daemon=True).start()  # RAD-4: the model check of the Radar's candidates
    threading.Thread(target=recaps.worker, daemon=True).start()  # REC-1: the sessions' recaps
    threading.Thread(target=repos.warm, daemon=True).start()  # SPD-2: the local repositories' remotes, before a click needs them
    mail.on_signal.update(pr=prs.refresh_soon, jira=lists.refresh_soon)  # a notification mail = poll that source now
    builds.BRANCHES, builds.REPOS, builds.PROJECTS = session_branches, session_repos, session_projects  # CI-5: the builds feed reads the branches of my sessions
    feed.start_all()  # PRs, Jira news, mail, the calendar
    READY.set()
