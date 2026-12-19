"""The power switch: close every idle session, and open them again."""
from .. import agents
import threading, time, traceback
from ..sessions import actions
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
    if not agents.of(s).reopens:  # CX-21: only what power-on can open again (Codex's: not yet)
        return None
    if s.get("tty"):
        return "close" if base.can(s, "close") else None
    return "leave" if s.get("host") == "app" and base.can(s, "leave") else None  # S-20


def power_off():
    live = [s for s in agents.live_sessions(base.INDEX) if how(s)]
    if not live:
        raise i18n.UserError("power_nothing")
    order = {tty: i for i, tty in enumerate(actions.front().get("order") or [])}
    live.sort(key=lambda s: order.get(s["tty"], len(order)))
    sids = [s["entry"].get("id") for s in live]
    actions.update_state(lambda st: st.__setitem__("power_off", {"ts": time.time(), "sessions": sids, "closing": sids}))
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
        queued, done = actions.pending(), []
        for sid in po["closing"]:
            s = live.get(sid)
            if not s:
                done.append(sid)
            elif s.get("status") in ("idle", "shell") and not queued.get(sid) and _close(s).startswith("ok"):
                done.append(sid)
        if done:
            actions.update_state(lambda st: st.get("power_off") and st["power_off"].__setitem__(
                "closing", [x for x in st["power_off"].get("closing", []) if x not in done]))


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

    def put(st):
        st.pop("power_off", None)
        st["power_on"] = {"ts": time.time(), "items": items}
    actions.update_state(put)
    threading.Thread(target=_open_all, args=(todo,), daemon=True).start()
    return len(todo)


def _outcome(sid, state, why=""):
    def f(st):
        for it in (st.get("power_on") or {}).get("items", []):
            if it["sid"] == sid:
                it["state"], it["why"] = state, why
    actions.update_state(f)


def _open_all(todo, pause=1.5):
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
