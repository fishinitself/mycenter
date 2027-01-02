"""What the page does to a session: resume, close, its name and model, a handoff, snooze, links, hiding."""
from .. import agents
import datetime, os, queue, re, threading, time
from ..sessions import actions, assignments, handoff, places, workspace
from ..settings import config, i18n
from . import base, repos


def resume_session(sid, fork=False, keep_model=False, restore=None):
    """Open a closed session again in a new terminal tab (or the Claude app), under the name the board shows for it.
    Its directory gone, restore makes it again: "worktree" from its clone, "empty" an empty directory."""
    e = base.INDEX.entries.get(sid)
    if not e or not e.cwd:
        raise i18n.UserError("no_cwd")
    gone = repos.gone_dir(sid)
    if gone and restore == "worktree" and gone["clone"]:
        workspace.restore_worktree(gone["clone"], gone["path"], gone["branch"])
    elif gone and restore == "empty":
        os.makedirs(gone["path"], exist_ok=True)
    title = actions.load_state().get("titles", {}).get(sid) or e.title
    name = (title + " (fork)") if (fork and title) else (title if title != e.title else None)
    model = e.model if keep_model and (e.model or "").startswith("claude-") else None  # not "<synthetic>" and the like
    shown = title or e.ai_title
    a = base.agent_of(sid)  # AG-1: a live session's own agent, a closed one's from its entry (#333)
    if a is agents.claude and a.in_app() and not fork and shown and shown != e.title and not base.find_live(sid):
        actions.set_transcript_title(e.path, sid, shown)  # the app names an imported session by its custom title only
    a.launch(e.cwd, name=name, resume=sid, fork=fork, model=model, effort=e.effort if keep_model else None)


_notes, _notes_lock = {}, threading.Lock()  # S-17: sid -> the note being written for its close dialog


def _note_job(sid, s):
    """The note being written for this session, or a new one written now in this thread: {"done": Event, "note"}."""
    from . import recaps
    with _notes_lock:
        j = _notes.get(sid)
        if j and (not j["done"].is_set() or time.time() - j["at"] < 120):  # being written, or written a moment ago
            mine = False
        else:
            j, mine = {"done": threading.Event(), "note": None, "at": float("inf")}, True
            _notes[sid] = j
    if mine:
        try:
            j["note"] = recaps.for_close(s, agents.of(s).transcript(s, base.INDEX)) or {}
        finally:
            j["at"] = time.time()
            j["done"].set()
    else:
        j["done"].wait(recaps.TIMEOUT + 15)
    return j


def note_text(r, lang):
    """S-17: the note as the dialog shows it: the task, what was done (a list), what is left."""
    r = r or {}
    done = [d for d in r.get("done") or [] if d]
    return "\n".join(x for x in (
        r.get("task") and i18n.text("note_task", lang) + " " + r["task"],
        done and i18n.text("note_done", lang) + "\n" + "\n".join("- " + d for d in done),
        r.get("left") and i18n.text("note_left", lang) + " " + r["left"]) if x)


def close_note(b):
    """S-17: the note the close dialog offers, from the session's recap (written now when it is not fresh); a second
    ask while it is written waits for the same one."""
    s = base.find_live(b["sid"])
    if not s:
        raise i18n.UserError("not_running")
    if not agents.of(s).helper_reads:  # AG-2: another agent's conversation does not go to the helper model
        return {}
    return _note_job(b["sid"], s)["note"] or {}


def _note_later(sid, s):
    """S-17: the session was closed before its note was ready: finish it and keep it with the session."""
    text = note_text(_note_job(sid, s)["note"], i18n.lang_of(config.get().get("language")))
    if text:
        base.add_note(sid, text)


def close_in_app(sid):
    """S-20: a session in the Claude app leaves the board; the app keeps it (the board can't close it there)."""
    base.agent_of(sid).leave(sid)
    return "ok: app"


def close_session(b):
    """Type /exit into an idle live session; its note, if any, stays on the board (S-17); close its tab after it when asked."""
    s = base.find_live(b["sid"])
    if not s:
        raise i18n.UserError("not_running")
    base.require(s, "close", "leave")  # AG-3, CX-7
    app = not s.get("tty") and (s.get("host") == "app" or bool(s.get("orphan")))  # S-20, CX-24: the agent keeps it; the board forgets it
    if not s.get("tty") and not app:
        raise i18n.UserError("no_terminal")
    if s["status"] not in ("idle", "shell"):
        raise i18n.UserError("busy_close", status=s["status"])
    if (b.get("note") or "").strip():
        base.add_note(b["sid"], b["note"])
    elif b.get("note_later"):  # S-17: closed without waiting for the note: the board finishes it and keeps it
        threading.Thread(target=_note_later, args=(b["sid"], s), daemon=True).start()
    r = close_in_app(b["sid"]) if app else actions.send_exit(s["tty"], stop_background=bool(s.get("bg")))
    if r.startswith("ok"):
        closed_here(b["sid"])  # S-18: the dialog has decided on its note: the watch of closed sessions writes none
    if r.startswith("ok") and b.get("close_tab") and not app:
        threading.Thread(target=actions.close_tab_after_exit, args=(s["tty"], s["pid"]), daemon=True).start()
    return {"result": r}


# S-18: a session closed outside the board (its tab or window closed, /exit typed) gets the note a Close would give
GONE_AFTER = 20  # seconds a terminal session is gone before it counts as closed (a resume or a missed look is not)
_closed_here: dict = {}  # sid -> when the board closed it (Close, the power switch): the board decided on its note
_seen: dict = {}  # sid -> the session as last seen live (its entry is all a note needs once it is gone)
_gone_at: dict = {}  # sid -> when it was first seen gone
_seeded = {"done": False}
_jobs: "queue.Queue" = queue.Queue()
_worker: dict = {"t": None}


def closed_here(sid):
    _closed_here[sid] = time.time()


def _epoch(ts):
    try:
        return datetime.datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _noted_since(sid, s):
    """It has a note written after its last activity (a resumed session closed again with nothing new)."""
    last = _epoch((s.get("entry") or {}).get("last_ts"))
    notes = actions.load_state().get("notes", {}).get(sid, [])
    return bool(notes) and (last is None or max(n.get("ts") or 0 for n in notes) >= last)


def _write_notes():
    while True:
        sid, s = _jobs.get()
        try:
            _note_later(sid, s)
        except Exception:
            import traceback
            traceback.print_exc()


def watch_gone(live, now=None, start=True, unknown=lambda sid, s=None: False):
    """S-18: live: {sid: session}, every few seconds. A terminal session gone GONE_AFTER seconds, not closed by the board,
    with nothing noted since its last activity: its note is written as a Close's would be, one at a time, in the
    background. The first look after the board starts only takes in who is live. -> the sids whose note is queued."""
    now = now or time.time()
    for sid, s in live.items():
        _gone_at.pop(sid, None)
        if s.get("tty"):
            _seen[sid] = s
    if not _seeded["done"]:
        _seeded["done"] = True
        return []
    queued = []
    for sid in [k for k in _seen if k not in live]:
        if unknown(sid, _seen[sid]):  # #857: its agent's list is not whole: not known gone, its time starts again
            _gone_at.pop(sid, None)
            continue
        if _closed_here.pop(sid, None):
            _seen.pop(sid); _gone_at.pop(sid, None)
            continue
        if now - _gone_at.setdefault(sid, now) < GONE_AFTER:
            continue
        s = _seen.pop(sid); _gone_at.pop(sid, None)
        if _noted_since(sid, s):
            continue
        _jobs.put((sid, s)); queued.append(sid)
    for sid, t in list(_closed_here.items()):  # closed by the board but never seen live here: forgotten after a day
        if sid not in _seen and now - t > 86400:
            _closed_here.pop(sid, None)
    if queued and start and not _worker["t"]:
        t = threading.Thread(target=_write_notes, daemon=True)
        t.start()
        _worker["t"] = t
    return queued


def handoff_start(b, lang):
    """A new session for a key of this one: the excerpts now, the fork's handoff in the background."""
    a = base.agent_of(b["sid"])  # a closed one's too (#333): its conversation is not Claude's to fork
    if "handover" not in a.closed_capabilities():  # AG-3, CX-13: a fork of a Codex thread would write to the user's thread
        raise i18n.UserError("agent_cannot", agent=a.label)
    e = base.INDEX.entries.get(b["sid"])
    path = base.INDEX.find_path(b["sid"])
    if not e or not path:
        raise i18n.UserError("no_session")
    from ..agents import textgate
    for src in (actions.load_state().get("text_from") or {}).get(b["sid"]) or []:  # SRC-12: the fork reads all of it
        no = textgate.why_not(agents.claude.name, src)
        if no:
            raise i18n.UserError(no[0], **no[1])
    s = base.find_live(b["sid"])
    name = (s and s.get("name")) or e.title or e.ai_title or b["sid"][:8]
    draft = handoff.excerpts(path, b["key"], name, e.away, lang)
    home = handoff.start_dir(path, e.cwd)
    job = handoff.start(b["sid"], b["key"], home, lang) if home else {"state": "failed"}
    here = s and s.get("registry_cwd")  # where the running session is now; else where it started
    return {"draft": draft, "cwd": here if here and os.path.isdir(here) else home, **job}


def resume(b):
    """Resume (or fork) a closed session; when its directory is gone the page is asked what to do."""
    live = base.find_live(b["sid"])
    if live and not b.get("fork") and not live.get("orphan"):  # CX-24: a terminal that closed on a question resumes
        raise i18n.UserError("already_live")
    gone = repos.gone_dir(b["sid"])
    if gone and b.get("restore") not in ("worktree", "empty"):  # its directory is gone: the page asks what to do
        return {"result": "gone", "gone": {**gone, "clone": gone["clone"] and gone["clone"].replace(os.path.expanduser("~"), "~", 1),
                                           "path": gone["path"].replace(os.path.expanduser("~"), "~", 1)}}
    resume_session(b["sid"], fork=bool(b.get("fork")), restore=b.get("restore"))
    return {"ok": True}


def new_session(b):
    """A new session with an optional name and first message: in a folder of the user's, or in a new place named after
    the session and the date (S-4, S-11)."""
    cwd = places.make(key=b.get("key") or None, name=(b.get("name") or "").strip() or "session") if b.get("place") else b["cwd"]
    a = agents.default()
    if b.get("agent"):  # AG-8 (#431): handed over to that agent; only one that is on
        a = agents.AGENTS.get(b["agent"])
        if a is None or not a.on():
            raise i18n.UserError("agent_cannot", agent=str(b["agent"]))
    sid = a.launch(cwd, name=(b.get("name") or "").strip() or None,
                         prompt=(b.get("prompt") or "").strip() or None,
                         color=actions.pick_color(base.used_colors()))
    return {"sid": sid}


def props(b):
    """A session's name, color, model, effort or compact: asked of its agent (AG-3); an archived one keeps the name."""
    cfg = config.get()
    name = actions.session_name(b.get("name") or "")  # as a new session's name: up to 80, cut at a word
    vals = {}
    for k, allowed in (("color", cfg["colors"]), ("model", None), ("effort", cfg["efforts"])):
        v = (b.get(k) or "").strip()
        if v:
            if (allowed and v not in allowed) or not re.fullmatch(r"[\w.\[\]-]+", v):
                raise i18n.UserError("bad_value", field=k, value=v)
            vals[k] = v
    want = bool(name or vals or b.get("compact"))
    lv = base.find_live(b["sid"])
    asked = ({"rename"} if name else set()) | {"model" if k in ("model", "effort") else k for k in vals} | ({"compact"} if b.get("compact") else set())
    if lv and asked:
        for cap in sorted(asked):
            base.require(lv, cap)  # AG-3, CX-7
    if lv and want and not lv.get("tty") and agents.of(lv).change_needs_tab:  # commands are typed into a terminal tab
        raise i18n.UserError("no_terminal")
    if not lv:
        if name:  # archived session: keep the name locally, used on resume
            actions.update_state(lambda st: st.setdefault("titles", {}).__setitem__(b["sid"], name))
            return {"queued": [], "result": "ok"}
        raise i18n.UserError("not_live")
    return {"queued": agents.of(lv).change(b["sid"], name=name or None, compact=bool(b.get("compact")), **vals)}


def forget_prefix(b):
    """Forget the folders learned for an issue key prefix."""
    def f(st):
        st.get("dirs_by_prefix", {}).pop(b.get("prefix"), None)
        st.get("dir_by_prefix", {}).pop(b.get("prefix"), None)
    actions.update_state(f)
    return {"ok": True}


def pending_clear(b):
    """Drop the commands queued for a session."""
    def f(st):
        q = assignments.take_queue(st, b["sid"])
        assignments.settle(st, b["sid"], q, "cleared")  # ASG-4: not "typed in"; ASG-16: each entry's own
    actions.update_state(f)
    return {"ok": True}


MARK_MAX = 4000  # #828: an item's id and signature are kept whole, as the page and the server compare them; past this: refused


def _mark(b):
    """#828: an item's id and signature as given, whole (a cut one would never equal the full one it is compared with)."""
    ref, sig = str(b.get("id") or ""), str(b.get("sig") or "")
    if not ref or len(ref) > MARK_MAX or len(sig) > MARK_MAX:
        raise i18n.UserError("bad_value", field="id", value=ref[:80])
    return ref, sig


def dismiss(b):
    """Hide an item from the radar until it changes (sig); entries older than 30 days are dropped."""
    ref, sig = _mark(b)

    def f(st):
        d = st.setdefault("dismissed", {})
        for k in [k for k, v in d.items() if time.time() - v.get("ts", 0) > 30 * 86400]:
            d.pop(k)
        if b.get("off"):
            d.pop(ref, None)
        else:
            d[ref] = {"sig": sig, "ts": time.time()}
    actions.update_state(f)
    return {"ok": True}


def later(b):
    """RAD-7 "Later": a row of the Radar put off until a time (until, epoch seconds), or brought back (off). It comes back
    at that time, or earlier when the object changes (sig); a mark whose time passed a day ago is dropped."""
    ref, sig = _mark(b)

    def f(st):
        d = st.setdefault("later", {})
        for k in [k for k, v in d.items() if time.time() - (v.get("until") or 0) > 86400]:
            d.pop(k)
        if b.get("off"):
            d.pop(ref, None)
        else:
            d[ref] = {"sig": sig, "until": float(b.get("until") or 0)}
    actions.update_state(f)
    return {"ok": True}


def hide_ref(b):
    """An issue key or PR the session mentioned in passing: not shown on its card (show: that one shown again; off: all
    shown again)."""
    def f(st):
        h = st.setdefault("hidden_refs", {})
        refs = h.setdefault(b["sid"], [])
        if b.get("off"):
            h.pop(b["sid"], None)
        elif b.get("show"):
            if b.get("ref") in refs:
                refs.remove(b["ref"])
            if not refs:
                h.pop(b["sid"], None)
        elif b.get("ref") and b["ref"] not in refs:
            refs.append(str(b["ref"])[:300])
    actions.update_state(f)
    return {"ok": True}


def snooze(b):
    """Snooze a session until a time, or wake it."""
    def f(st):
        sz = st.setdefault("snooze", {})
        if b.get("until"):  # #828: when it was set to the millisecond, as the words it is compared with are
            sec, ms = divmod(round(time.time() * 1000), 1000)
            sz[b["sid"]] = {"until": float(b["until"]), "set_iso": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(sec)) + ".%03dZ" % ms}
        else:
            sz.pop(b["sid"], None)
    actions.update_state(f)
    return {"ok": True}


def link(b):
    """Link a session to an issue key (works on it), or unlink it."""
    key = (b.get("key") or "").strip().upper()
    if not re.fullmatch(r"[A-Z][A-Z0-9]+-\d+", key):
        raise i18n.UserError("bad_key", key=key)

    def f(st):
        sids = st.setdefault("tasks", {}).setdefault(key, [])
        if b.get("on", True):
            sids.append(b["sid"]) if b["sid"] not in sids else None
        elif b["sid"] in sids:
            sids.remove(b["sid"])
    actions.update_state(f)
    return {"ok": True}
