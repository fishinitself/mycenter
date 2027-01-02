"""The background threads: the indexer, the front tab, queued commands, early polls after a session's work, the
housekeeping of places."""
from .. import agents
import copy, datetime, os, sys, time, traceback
from contextlib import closing
from ..services import connections
from ..sessions import activity as activity_log
from ..sessions import actions, assignments, places, workspace
from ..settings import config
from ..sources import lists, prs
from . import base, power, sessionops


def sync_activity(now=None):
    path = activity_log.db_path()
    days = config.get().get("activity_days", 90)
    if not isinstance(days, int) or isinstance(days, bool) or days < 0:
        days = 90
    if not days:  # ACT-13: 0 keeps no journal: what was kept is erased, and link changes are not stored
        actions.flush_links(None)
        for p in (path, path + "-journal"):
            if os.path.exists(p):
                os.remove(p)
        return
    claude = config.CLAUDE_HOME if agents.claude.on() else None
    codex = connections.codex.home() if agents.codex.on() else None
    with closing(activity_log.Store(path)) as store:
        store.retain(days, time.time() if now is None else now)
        actions.flush_links(store)
        store.sync(claude, codex)


def activity_worker():
    while True:
        try:
            sync_activity()
        except Exception:
            traceback.print_exc()
        time.sleep(60)


def indexer():
    while True:
        try:
            base.INDEX.scan_all()
        except Exception:
            traceback.print_exc()
        time.sleep(60)


def _epoch(ts):
    try:
        return datetime.datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def activity():
    """(the live sessions' directories, {a session's directory: when it was last active}) for the housekeeping."""
    live = [(s.get("entry") or {}).get("cwd") for s in agents.live_sessions(base.INDEX)]
    last = {}
    with base.INDEX.lock:  # ARCH-22 (#806): a folder's last activity is its latest session's, whatever the order
        for e in base.INDEX.entries.values():
            t = _epoch(e.last_ts) if e.cwd and e.last_ts else None
            if t and t > (last.get(e.cwd) or 0):
                last[e.cwd] = t
    return live, last


def housekeep_once():
    """S-13 now: the places nobody worked in for workspace.housekeeping_days, with nothing to lose, are removed; and
    what the board left in its data directory that is no longer needed (SEC-8)."""
    gone = config.clean_leftovers()
    if gone:
        print(time.strftime("%H:%M:%S"), f"housekeeping removed {len(gone)} old files of the board's", file=sys.stderr, flush=True)
    live, last = activity()
    def fresh():  # #847: who works where, asked again before each removal; #857: of the agents themselves, not a copy
        agents.forget()
        return activity()[0], agents.blind()
    r = places.housekeep(int(workspace.settings().get("housekeeping_days") or 0), live, last, blind=agents.blind(), fresh=fresh)
    if r["removed"]:
        print(time.strftime("%H:%M:%S"), "housekeeping removed places:", ", ".join(r["removed"]), file=sys.stderr, flush=True)
    return r


def housekeeper():
    """At start (after the first index scan) and every six hours."""
    time.sleep(120)
    while True:
        try:
            housekeep_once()
        except Exception:
            traceback.print_exc()
        time.sleep(6 * 3600)


_last_view = {"t": 0}  # when the page last asked for the state: the front tab is polled only while it is open


def front_watcher():
    actions.watch_front(lambda: time.time() - _last_view["t"] < 40)


def _not_known_gone(blind):
    """#857, AG-10: a test of a session missing from the live list: its agent's list is not whole now (no answer, or cut
    at its budget), so its absence says nothing; a session whose agent the board does not know is not known gone either
    while any agent is blind."""
    if not blind:
        return lambda sid, s=None: False

    def unknown(sid, s=None):
        a = (s or {}).get("agent") or getattr(base.INDEX.entries.get(sid), "agent", None)
        return a in blind if a else True
    return unknown


def applier():
    """Types queued slash commands (rename, color, model, effort, compact) into sessions once they are idle."""
    while True:
        try:
            apply_once()
        except Exception:
            traceback.print_exc()
        time.sleep(3)


def apply_once():
    """One round of the applier."""
    live = {s["entry"].get("id"): s for s in agents.live_sessions(base.INDEX)}
    unknown = _not_known_gone(agents.blind())  # #857, AG-10: missing from a list that is not whole is no news
    actions.strand_gone(live, unknown=unknown)  # S-15: tasks queued for a session that went away are not typed into it later
    sessionops.watch_gone(live, unknown=unknown)  # S-18: a session closed outside the board gets its note
    if actions.pending():
        actions.run_pending(live)
    power.power_tick(live)
    actions.sync_tab_colors(live)
    watch_pr_links(live)
    watch_done(live)
    watch_assignments(live)


def watch_assignments(live):
    """ASG-8, ASG-11 (#697, #701): the assignments handed over move on by their session's turns; the state is written
    only when one moves (tried on a copy first)."""
    st, now = actions.load_state(), time.time()
    blind = agents.blind()  # AG-10 (#766): a session missing from a list that failed is not gone

    def closed(sid):  # ASG-22a (#768): a closed session's log, from the index
        e = base.INDEX.entries.get(sid)
        return e.to_dict() if e else None
    if any(assignments.watchable(a, now) for a in st.get("assignments", [])) and assignments.advance(copy.deepcopy(st), live, now, blind, closed):
        actions.update_state(lambda s: assignments.advance(s, live, now, blind, closed))
    if assignments.recover(copy.deepcopy(st), now):  # ASG-13: a claim or a typing the board stopped in the middle of
        actions.update_state(lambda s: assignments.recover(s, now))
        assignments.forget_typed(actions.load_state())  # ASG-18: only after the write
    def entry_of(sid):  # ASG-20, ASG-22: a send the board stopped in: by the target's log, live or closed
        if sid in live:
            return live[sid].get("entry")
        e = base.INDEX.entries.get(sid)
        return e.to_dict() if e else None
    if assignments.reconcile(copy.deepcopy(st), entry_of, now):
        actions.update_state(lambda s: assignments.reconcile(s, entry_of, now))


_pr_links = {"n": None}


def watch_pr_links(live):
    """A new pr-link in a live session (Claude created or pushed a PR) triggers an early PR poll."""
    n = sum(len(s["entry"].get("prs") or []) for s in live.values())
    if _pr_links["n"] is not None and n != _pr_links["n"]:
        prs.refresh_soon()
    _pr_links["n"] = n


_was_busy: dict = {}  # sid -> was busy at the last look


_done_at = {"t": 0.0}


DONE_GAP = 60  # seconds: sessions finishing one after another read the sources again once


def watch_done(live):
    """A session finished its work (busy → anything else): it may have pushed, opened a PR, commented on an issue or
    moved it, so its PRs, Jira questions and lists are read again now, not at their next poll (GitHub keeps its own
    pace: an early read at most once a minute)."""
    done = [sid for sid, busy in _was_busy.items() if busy and (live.get(sid) or {}).get("status") != "busy"]  # or gone while busy
    _was_busy.clear()
    _was_busy.update({sid: s.get("status") == "busy" for sid, s in live.items()})
    now = time.time()
    if done and now - _done_at["t"] >= DONE_GAP:
        _done_at["t"] = now
        print(time.strftime("%H:%M:%S"), "a session finished: PRs and lists are read now", file=sys.stderr, flush=True)
        prs.refresh_soon()
        lists.refresh_soon()
