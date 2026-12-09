"""The power switch: close every idle session, and open them again."""
import threading, time, traceback
from ..sessions import actions, core
from ..settings import i18n
from . import base, sessionops


def _close(s):
    r = actions.send_exit(s["tty"], stop_background=bool(s.get("bg")))
    if r.startswith("ok"):
        sessionops.closed_here(s["entry"].get("id"))  # S-18: the power switch closes to open them again: no notes
        threading.Thread(target=actions.close_tab_after_exit, args=(s["tty"], s["pid"]), daemon=True).start()
    return r


def power_off():
    live = [s for s in core.live_sessions(base.INDEX) if s.get("tty")]  # sessions in the Claude app cannot be closed from here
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
    actions.update_state(lambda st: st.pop("power_off", None))
    live = {s["entry"].get("id") for s in core.live_sessions(base.INDEX)}
    todo = [sid for sid in po["sessions"] if sid not in live and base.INDEX.entries.get(sid)]

    def run():
        for sid in todo:
            try:
                sessionops.resume_session(sid, keep_model=True)
            except Exception:
                traceback.print_exc()
            time.sleep(1.5)  # one tab after another, so they keep their order
    threading.Thread(target=run, daemon=True).start()
    return len(todo)


def power_forget(b):
    """Forget the sessions the last power-off closed."""
    actions.update_state(lambda st: st.pop("power_off", None))
    return {"ok": True}
