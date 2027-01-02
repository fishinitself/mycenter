"""The power switch: close every idle session, and open them again."""
from .. import agents
import threading, time, traceback
from ..sessions import actions, assignments, core
from ..settings import i18n
from . import base, sessionops


def _close(s):
    if not s.get("tty"):  # S-20: a session in the Claude app leaves the board; the app keeps it
        r = sessionops.close_in_app(s["entry"].get("id"))
        sessionops.closed_here(s["entry"].get("id"))
        return r
    r = actions.send_exit(s["tty"], stop_background=bool(s.get("bg")))
    if r.startswith("ok"):
        sessionops.closed_here(s["entry"].get("id"))  # S-18: the power switch closes to open them again: no notes
        threading.Thread(target=actions.close_tab_after_exit, args=(s["tty"], s["pid"]), daemon=True).start()
    return r


def how(s):
    """AG-3, S-19: what the power switch does with a live session: "close" (its tab), "leave" (an app's session leaves
    the board, the app keeps it) or None (it stays). The page groups Close all's dialog by this same answer."""
    if not agents.of(s).reopens:  # CX-21: only what power-on can open again
        return None
    if s.get("tty"):
        return "close" if base.can(s, "close") else None
    return "leave" if s.get("host") == "app" and base.can(s, "leave") else None  # S-20


def power_off(b=None):
    """procs (S-19a, #599): what becomes of a session that waits on a process: "wait" closes it when its background
    shells have ended, "stop" closes it as an idle one; either way power-on tells it what was cut off."""
    procs = "stop" if (b or {}).get("procs") == "stop" else "wait"
    live = [s for s in agents.live_sessions(base.INDEX) if how(s)]
    if not live:
        raise i18n.UserError("power_nothing")
    order = {tty: i for i, tty in enumerate(actions.front().get("order") or [])}
    live.sort(key=lambda s: order.get(s["tty"], len(order)))
    sids = [s["entry"].get("id") for s in live]
    actions.update_state(lambda st: st.__setitem__("power_off", {"ts": time.time(), "sessions": sids, "closing": sids, "procs": procs, "cut": {}}))
    power_tick({s["entry"].get("id"): s for s in live})
    return len(sids)


_power_lock = threading.Lock()


def power_tick(live):
    """Close the sessions of a power-off as they become free (idle, nothing queued for them); a session that is
    gone (closed by hand) is crossed off."""
    with _power_lock:
        po = actions.load_state().get("power_off")
        if not po or not po.get("closing"):
            return
        done, cut = [], {}
        wait_procs = po.get("procs", "wait") == "wait"
        blind = agents.blind()
        for sid in po["closing"]:
            s = live.get(sid)
            if not s:
                if (getattr(base.INDEX.entries.get(sid), "agent", None) or "claude") in blind:
                    continue  # ARCH-22 (#814): its agent did not answer: missing from its list is not gone
                done.append(sid)
                continue
            if s.get("stale"):
                continue  # ARCH-22, AG-10 (#814): a status its agent last gave, not now's: idle then may be working now
            if s.get("status") == "shell" and wait_procs:
                continue  # S-19a (#599): its background shells still run: it closes when they end
            st = actions.load_state()  # ASG-19: read for each session just before closing it (closing one takes a while)
            # ASG-14, ASG-19: work still to do: a task queued, being typed, or typed whose prompt its log does not show yet
            busy = assignments.queued(st, sid) or sid in (st.get("typing") or {}) or assignments.unseen(st, sid, s.get("entry")) \
                or any(o.get("sid") == sid for o in (st.get("outbox") or {}).values())  # (#814) a send still going
            if s.get("status") in ("idle", "shell") and not busy:
                what = core.waits_on(s)  # a wake-up not come, or shells stopped on the user's word
                if _close(s).startswith("ok"):
                    done.append(sid)
                    if what is not None:
                        cut[sid] = what

        def put(st):
            if not st.get("power_off"):
                return
            st["power_off"]["closing"] = [x for x in st["power_off"].get("closing", []) if x not in done]
            st["power_off"].setdefault("cut", {}).update(cut)
        if done:
            actions.update_state(put)


def power_on():
    """Open again, in their tab order, the sessions of the last power-off that are not running."""
    po = actions.load_state().get("power_off")
    if not po:
        raise i18n.UserError("power_nothing_off")
    live = {s["entry"].get("id") for s in agents.live_sessions(base.INDEX)}
    todo = [sid for sid in po["sessions"] if sid not in live and base.INDEX.entries.get(sid)]
    # #97: what became of each, for the page: waiting, opened, or failed with why (its folder is gone, an error)
    titles = actions.load_state().get("titles", {})
    items = [{"sid": sid, "name": titles.get(sid) or base.INDEX.entries[sid].title or base.INDEX.entries[sid].ai_title or sid[:8],
              "state": "waiting"} for sid in todo]
    # ARCH-22 (#820): one the board has not read yet is not left out in silence: failed, with why, and Retry opens it
    items += [{"sid": sid, "name": titles.get(sid) or sid[:8], "state": "failed", "why": "unknown"}
              for sid in po["sessions"] if sid not in live and not base.INDEX.entries.get(sid)]

    def put(st):
        st.pop("power_off", None)
        st["power_on"] = {"ts": time.time(), "items": items}
    actions.update_state(put)
    threading.Thread(target=_open_all, args=(todo, 1.5, po.get("cut") or {}), daemon=True).start()
    return len(todo)


def _outcome(sid, state, why=""):
    def f(st):
        for it in (st.get("power_on") or {}).get("items", []):
            if it["sid"] == sid:
                it["state"], it["why"] = state, why
    actions.update_state(f)


CUT_NOTE = ("MY CENTER's Close all stopped what this session was waiting on: \"{0}\". If it is still needed, "
            "start it again; if not, say so in a word.")


def _tell_cut(sid, what, timeout=60):
    """S-19a (#599): a session opened again is told what Close all cut off, once it is live (a task queued for a session
    that is not live would be stranded, S-15); it decides whether to start it again, the board never reruns it."""
    end = time.time() + timeout
    while time.time() < end:
        if base.find_live(sid):
            base.agent_of(sid).send(sid, [CUT_NOTE.format(what or "a background task")])  # AG-4: through its agent
            return True
        time.sleep(2)
    return False


def _open_all(todo, pause=1.5, cut=None):
    from . import repos
    for sid in todo:
        try:
            if repos.gone_dir(sid):
                _outcome(sid, "failed", "gone")  # its folder is gone: opened alone, the page asks how to make it again
                continue
            sent = time.time()
            sessionops.resume_session(sid, keep_model=True)
            a = base.agent_of(sid)  # AG-1: closed sessions: the default agent (the archive is Claude's)
            if a.in_app() and not a.wait_open(sid, sent):  # S-20: the app's store says whether it came
                a.leave(sid)
                _outcome(sid, "failed", "app")  # the app dropped the link (it asks one question at a time)
                continue
            _outcome(sid, "opened")
            if sid in (cut or {}):
                threading.Thread(target=_tell_cut, args=(sid, cut[sid]), daemon=True).start()
        except Exception as x:
            traceback.print_exc()
            _outcome(sid, "failed", str(x)[:200])
        time.sleep(pause)  # one tab after another, so they keep their order


def power_on_seen(b):
    """#97: the outcome of the last switch-on read: its bar goes."""
    actions.update_state(lambda st: st.pop("power_on", None))
    return {"ok": True}


def power_forget(b):
    """Forget the sessions the last power-off closed."""
    actions.update_state(lambda st: st.pop("power_off", None))
    return {"ok": True}
