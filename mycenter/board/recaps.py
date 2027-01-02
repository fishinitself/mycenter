"""REC-1..REC-4: a feed of the sessions' recaps under the Radar. A cheap model writes a recap of a live session in three
lines: the task, what was done, what is next. A session is recapped when its turn has ended and it has said something
new since its last recap, at most once in GAP seconds; the model reads its task (the first prompt), the tail of its
conversation and its last recap. Several sessions go in one call, in the background. Each recap is an entry of the
feed, newest on top; the feed keeps FEED_DAYS, at most FEED_MAX entries (REC-3a).

Config "radar": {"recaps": true, "model": "haiku"}; kept in <data>/recaps.json: {"last": {sid: recap}, "feed": [entry]}."""
import functools, json, os, re, threading, time

from mycenter import agents
from mycenter.agents import textgate
from mycenter.rules.attention import epoch
from mycenter.services import modelgate
from mycenter.sessions import tails
from mycenter.settings import config, i18n

PATH = os.path.join(config.DATA, "recaps.json")
TIMEOUT, BATCH, GAP, TAIL, KEEP, FEED_DAYS, FEED_MAX = 180, 4, 300, 6000, 14 * 86400, 7, 1000
_lock = threading.Lock()
_cache: dict = {}    # sid -> its last recap {"sig", "task", "done", "next", "at"}
_feed: list = []     # the feed, oldest first: {"sid", "name", "task", "done", "next", "at"[, "since"]}
_pending: dict = {}  # sid -> {"sig", "path", "first"}
_state = {"loaded": False, "error": "", "version": 0}
_live_sig: dict = {}  # sid -> what its recap would be of now (REC-7: is its recap fresh)
_marks: dict = {}  # TURN-18 (#455): each live session's current turn mark, as the reader gives it
_busy: dict = {}  # REC-7a (#457): whether the live session works now
_wake = threading.Event()


def settings(cfg=None):
    """(on, model): on unless radar.recaps is false or the model is empty."""
    r = (cfg if cfg is not None else config.get()).get("radar") or {}
    model = r.get("model", "haiku")
    return r.get("recaps", True) is not False and bool(model), model


def _load():
    """ARCH-22 (#804): loaded once it was read; a read that failed is tried again, and what came in meanwhile stays."""
    if _state["loaded"]:
        return
    got = config.load_json(PATH)
    if isinstance(got, config.Unread):
        return
    _state["loaded"] = True
    _cache.update({k: v for k, v in (got.get("last") or {}).items() if isinstance(v, dict) and k not in _cache})
    _feed[:0] = [x for x in got.get("feed") or [] if isinstance(x, dict)]


def _save():
    _load()
    if not _state["loaded"]:  # ARCH-22: the history on disk was never read: not written over
        return
    now = time.time()
    keep = {k: v for k, v in _cache.items() if now - (v.get("at") or 0) < KEEP}
    _feed[:] = [x for x in _feed if now - (x.get("at") or 0) < FEED_DAYS * 86400][-FEED_MAX:]
    config.save_json(PATH, {"last": keep, "feed": _feed}, ensure_ascii=False)


def sig_of(e):
    """What a recap is of: the session's last text and last prompt; a new one of either asks for a new recap. #834: a
    prompt by its time (its text where there is none): "continue" twice is two prompts."""
    return f"{e.get('last_text_ts') or ''}|{e.get('last_prompt_ts') or e.get('last_prompt') or ''}"[:300]


def due(sid, sig, busy, now=None, cache=None):
    """REC-2: a session wants a recap when its turn has ended, it has something new since its recap, and its last
    recap is GAP seconds old (a session with none at once); one that said it waits for me, at once: I answered, and
    "waits for your OK" must not stay on top of what is done."""
    now = now or time.time()
    c = (cache if cache is not None else _cache).get(sid)
    if busy:
        return False
    if c is None or "waits" not in c or (c.get("waits") == "other" and "on" not in c):  # from before REC-6 or REC-6a: once more
        return True
    return c.get("sig") != sig and (c.get("waits") == "user" or now - (c.get("at") or 0) >= GAP)


def note(live, index):
    """Queue the live sessions that want a recap: live is [(session, busy)]. Whether each works and the mark it ended
    its turn with are kept whether recaps are on or not (#830: they route its pull requests, REC-7; the recaps only
    word them)."""
    on, woke = settings()[0], False
    with _lock:
        for s, busy in live:
            e = s["entry"]
            sid, sig = e.get("id"), sig_of(e)
            if sid:  # TURN-18 (#455): the session's own mark is what it says it waits for; the recap only words it
                _marks[sid] = None if busy else e.get("turn_mark")
                _busy[sid] = busy
            if sid and _live_sig.get(sid) != sig:
                _live_sig[sid] = sig
                _state["version"] += 1
        now_live = {s["entry"].get("id") for s, _ in live}
        for sid in [x for x in _live_sig if x not in now_live]:  # #830: gone: it works on nothing and waits for no one
            _live_sig.pop(sid)
            _busy.pop(sid, None)
            _marks.pop(sid, None)
        if not on:
            return
        _load()
        for s, busy in live:
            e = s["entry"]
            sid, sig = e.get("id"), sig_of(e)
            ag = agents.of(s)  # CX-13: each agent's conversations go to its own helper, on its own gate (CX-14)
            if sid and sig != "|" and sid not in _pending and ag.helper() and modelgate.open_(gate=ag.name) and due(sid, sig, busy):  # SEC-15
                path = ag.transcript(s, index)
                if path:
                    name = s.get("name") or e.get("title") or e.get("ai_title") or ""
                    _pending[sid] = {"sig": sig, "path": path, "first": e.get("first_prompt") or "",
                                     "name": name, "agent": ag.name,
                                     "prompt_ts": e.get("last_prompt_ts"), "cutoff": e.get("last_text_ts")}
                    woke = True
    if woke:
        _wake.set()


_did, _did_line, tail = tails._did, tails._did_line, tails.claude  # moved to sessions/tails (CX-13); the tests' names stay


def prompt(batch, lang):
    parts = []
    for i, (a, last) in enumerate(batch, 1):
        was = f"Its last recap: task: {last.get('task')}; done: {last.get('done')}; next: {last.get('next')}\n" if last else ""
        first = re.sub(r"\s+", " ", a["first"])[:600]
        parts.append(f"=== Session {i}\nIts first prompt: {first}\n{was}The end of its conversation:\n{a['text']}")
    return ("Below are coding sessions of a person, the user, with an AI assistant. For each, write a recap in three short "
            f"lines, in {lang}: \"task\" — the current subject (include an issue or PR only when relevant). "
            "Keep the subject across choices and confirmations. Replace it when the user changes topics. "
            "Never use attachment headers or a short answer as the subject. "
            "\"done\" — what the session did since its last recap (lately, when it has none), work it is still at too, "
            "as begun, not as done; when nothing at all was done since, the last recap's done, word for word; \"next\" — a concrete pending step or question, empty when nothing is pending. Each line "
            "at most 15 words, plain words, no lists. And \"waits\": whom the session waits for now — \"user\" when it asks the "
            "user something or waits for their decision, answer or OK; \"other\" when it waits for something else (tests, a "
            "build, a reviewer or another person, an agent, a release); \"none\" when its work is done and nothing is pending. "
            "An offer the user may take or leave (\"if you want X now, say so\") is not waiting for the user: then it waits "
            "for whom its work waits for (\"other\"), or for nothing (\"none\"). The work described in issues the session "
            "created, or left for later, is not pending: not \"next\", and not waiting for the user. "
            "With \"other\", also \"on\": \"person\" when it waits for people (an author, a reviewer, a colleague), \"build\" "
            "when for something that runs (a build, tests, CI, a deploy, a release, an agent); and \"who\": whom or what, at "
            "most 4 words, as the conversation names them (\"jdoe\", \"CI's integration suite\").\n"
            'Answer with JSON only: {"items": [{"id": 1, "task": "...", "done": "...", "next": "...", "waits": "other", '
            '"on": "person", "who": "..."}]}\n\n' + "\n\n".join(parts))


def run_once(ask=None):
    """Recap one batch of the queued sessions; -> how many recaps came."""
    on, model = settings()
    with _lock:  # CX-13: one call reads one agent's sessions
        first = next(iter(_pending.values()), {}).get("agent") or "claude"
        todo = [(k, v) for k, v in _pending.items() if (v.get("agent") or "claude") == first][:BATCH]
    if not on or not todo or not modelgate.open_(gate=first):  # SEC-15: the model waits: queued again when it may be asked
        with _lock:
            for sid, _ in todo:
                _pending.pop(sid, None)
        return 0
    return _recap(todo, model, ask)


def _same(a, b):
    """REC-4: two recaps tell of one step: the same done, case, spaces and the end's punctuation aside."""
    x, y = (re.sub(r"\s+", " ", v.get("done") or "").strip().rstrip(".!…").lower() for v in (a, b))
    return x == y


def _add(entry):
    """REC-4: a new entry of the feed; one that tells of the session's last step again takes its place, with the time of
    the first (since)."""
    i = next((i for i in range(len(_feed) - 1, -1, -1) if _feed[i].get("sid") == entry["sid"]), None)
    if i is not None and _same(_feed[i], entry):
        was = _feed.pop(i)
        entry["since"] = was.get("since") or was.get("at")
        # A refreshed timestamp alone must not light the unread badge again.
        if (entry.get("waits"), entry.get("task")) == (was.get("waits"), was.get("task")) and (
                entry.get("waits") == "none" or entry.get("next") == was.get("next")):
            entry["changed"] = was.get("changed") or was.get("at")
    _feed.append(entry)


def _recap(todo, model, ask=None, purpose="recaps"):
    """Ask the model for the recaps of todo [(sid, {sig, path, first, name})] in one call and keep them; -> how many came."""
    lang = {"ru": "Russian", "id": "Indonesian", "el": "Greek"}.get(i18n.lang_of(config.get().get("language")), "English")
    ag = agents.get(todo[0][1].get("agent")) or agents.claude
    todo = [(sid, a) for sid, a in todo if textgate.session_ok(ag.name, sid)]  # SRC-12: what it took may not go there now
    if not todo:
        return 0
    batch = [({**a, "text": ag.tail(a["path"], TAIL)}, _cache.get(sid)) for sid, a in todo]
    try:
        helper = ag.helper()
        if not helper:
            raise RuntimeError(f"{ag.label} is off")
        answer, _cost = modelgate.call(ask or functools.partial(helper.ask, purpose=purpose), prompt(batch, lang), model, TIMEOUT,
                                       own_settings=False, gate=ag.name)
        m = re.search(r"\{.*\}", answer, re.S)
        got = {int(x["id"]): x for x in json.loads(m.group(0) if m else "{}").get("items") or []
               if isinstance(x, dict) and str(x.get("id", "")).isdigit()}
    except Exception as e:  # SEC-15: asked again when the gate opens (the limit's reset, a pause that grows)
        _state["error"] = config.err_text(e)
        with _lock:
            for sid, _ in todo:
                _pending.pop(sid, None)
        return 0
    now, n = time.time(), 0
    with _lock:
        for i, (sid, a) in enumerate(todo, 1):
            _pending.pop(sid, None)
            x = got.get(i)
            if not x or not all(isinstance(x.get(k), str) for k in ("task", "done", "next")):
                continue
            r = {k: x[k].strip()[:200] for k in ("task", "done", "next")}
            r["waits"] = x.get("waits") if x.get("waits") in ("user", "other", "none") else ""  # REC-6
            if r["waits"] == "other":  # REC-6a: a person or something that runs, and which
                r["on"] = x.get("on") if x.get("on") in ("person", "build") else ""
                r["who"] = re.sub(r"\s+", " ", x["who"]).strip()[:40] if isinstance(x.get("who"), str) else ""
            # TURN-7 (#459): the cutoff is the time of the session's last words the recap read
            _cache[sid] = {"sig": a["sig"], "at": now, "prompt_ts": a.get("prompt_ts"), "cutoff": a.get("cutoff"), **r}
            _add({"sid": sid, "name": a.get("name") or "", "at": now, "cutoff": a.get("cutoff"), **r})
            n += 1
        _state["error"] = ""
        if n:
            _state["version"] += 1
            _save()
    return n


def close_prompt(first, steps, text, lang):
    """S-17: what the model reads for a closing session's note: its task, its recaps in time (what each step did and what
    was next), and the end of its conversation."""
    first = re.sub(r"\s+", " ", first or "")[:800]
    hist = "\n".join(f"- {x.get('done')} (next then: {x.get('next')})" for x in steps if x.get("done")) or "- (none)"
    return ("Below is a finished coding session of a person, the user, with an AI assistant. Write a short note about the whole "
            f"session for later, in {lang}: \"task\" — what the session worked on (a few words, name the issue or PR if there is "
            "one); \"done\" — what the session did and reached over all of it, 1 to 5 items, oldest first, results rather than "
            "attempts (a PR opened, reviewed or merged, a commit, a comment posted, a decision taken), each at most 15 words, "
            "no repeats; \"left\" — what is left or what it waits for, one line, or that nothing is left.\n"
            'Answer with JSON only: {"task": "...", "done": ["...", "..."], "left": "..."}\n\n'
            f"Its first prompt: {first}\nIts recaps, oldest first (each was written after a step):\n{hist}\n"
            f"The end of its conversation:\n{text}")


def for_close(s, path, ask=None):
    """S-17: the note offered when a live session is closed: what the whole session did, written now by the recaps'
    model from its task, its recaps and the end of its conversation (one call, counted as close_note); None with recaps
    off or when the model gives nothing. -> {"task", "done": [items], "left"}."""
    on, model = settings()
    e = s.get("entry") or {}
    sid = e.get("id")
    if not on or not sid:
        return None
    with _lock:
        _load()
        steps = sorted((x for x in _feed if x.get("sid") == sid), key=lambda x: x.get("at") or 0)
    lang = {"ru": "Russian", "id": "Indonesian", "el": "Greek"}.get(i18n.lang_of(config.get().get("language")), "English")
    ag = agents.of(s)  # CX-13: the session's own agent's helper
    helper = ag.helper() if textgate.session_ok(ag.name, sid) else None  # SRC-12
    text = ag.tail(path, TAIL * 2) if path else ""
    if not helper or (not steps and not text):
        return None
    try:
        answer, _cost = modelgate.call(ask or functools.partial(helper.ask, purpose="close_note"),  # CFG-16: its own row in Usage
            close_prompt(e.get("first_prompt") or "", steps, text, lang), model, TIMEOUT, own_settings=False, gate=ag.name)
        m = re.search(r"\{.*\}", answer, re.S)
        got = json.loads(m.group(0) if m else "{}")
    except Exception as x:
        _state["error"] = config.err_text(x)
        return None
    done = [str(d).strip()[:200] for d in (got.get("done") or []) if str(d).strip()][:5] if isinstance(got.get("done"), list) else []
    task, left = str(got.get("task") or "").strip()[:200], str(got.get("left") or "").strip()[:200]
    return {"task": task, "done": done, "left": left} if task or done or left else None


MARK_WAITS = {"👉": "user", "⏳": "other", "👥": "other", "✅": "none", "💡": "none"}


def _says(sid):
    """Whom the live session says it waits for and since when: (waits, at, recap). Its current turn's mark first
    (TURN-18, #455), its recap only where it has none (an uninstructed session, an unmarked answer); None when it is
    not live. Called under _lock."""
    if sid not in _live_sig:
        return None
    c, tm = _cache.get(sid), _marks.get(sid)
    if _busy.get(sid):  # REC-7a: it works: whatever comes, it takes in
        return "work", float("inf"), c
    if tm and tm.get("mark") in MARK_WAITS:
        return MARK_WAITS[tm["mark"]], epoch(tm.get("since")) or 0, c
    return None


def in_work(sid, since=None):
    """REC-7: the live session works on it: its last recap said whom it waits for and came after the object's last news
    (since: its time; news after the recap is something the session has not taken in). The session's own words since
    do not count: a working session writes all the time, and its next recap comes only when its turn ends (#146).
    Whoever it waits for: when it waits for me, the session in "Your turn" says so, with the right action (#133)."""
    with _lock:
        w = _says(sid)
        return bool(w) and (since is None or w[1] >= since)


def waiting(sid):
    """REC-6a: whom the live session waits for when it waits for someone else: {"on": "person" | "build" | "", "who"}."""
    with _lock:
        w = _says(sid)
        if not w or w[0] not in ("other", "work"):  # working, its recap's whom is ready for when it stops (REC-7a)
            return None
        if w[0] == "work" and not (w[2] and w[2].get("waits") == "other"):
            return None
        c = w[2] if w[2] and w[2].get("waits") == "other" else {}  # whom: the recap's words, when it says so too
        return {"on": c.get("on") or "", "who": c.get("who") or ""}


def current_recaps(live):
    """CARD-38: keep the last topic until the next regular recap. Only the result expires each turn."""
    if not settings()[0]:
        return {}
    out = {}
    with _lock:
        for s in live:
            e = s["entry"]
            c = _cache.get(e["id"])
            if not c:
                continue
            current = c.get("sig") == sig_of(e)
            if c.get("prompt_ts"):
                current = current and c["prompt_ts"] == e.get("last_prompt_ts")
            elif current:
                prompt, reply = epoch(e.get("last_prompt_ts")), epoch(e.get("last_text_ts"))
                if prompt and reply and prompt > reply:
                    current = False
            out[e["id"]] = {"task": c.get("task", ""), "done": c.get("done", "") if current else ""}
    return out


def recap_at(sid):
    """When the live session's last recap that says whom it waits for came, or None."""
    with _lock:
        w = _says(sid)
        return w[1] if w else None


def asks_me_since(sid):
    """When the live session's last recap said it waits for me (its time), or None (#87: a snooze ends that)."""
    with _lock:
        w = _says(sid)
        return w[1] if w and w[0] == "user" else None


def version():
    return _state["version"]


def items(live):
    """REC-3, REC-4: the feed, one entry per session: its newest recap, newest first, with whether the session is live and
    its earlier steps (when, what was done), newest first, one that repeats (written before _add) once: [{sid, name, task, done, next, at, live, earlier}]."""
    ids = {s["entry"].get("id") for s in live}
    since = time.time() - FEED_DAYS * 86400
    latest: dict = {}
    last: dict = {}  # sid -> its step seen last, the next one in time
    with _lock:
        _load()
        for x in reversed(_feed):
            if (x.get("at") or 0) < since:
                continue
            sid = x.get("sid")
            if sid not in latest:
                latest[sid] = {**x, "live": sid in ids, "earlier": []}
            elif not _same(x, last[sid]):
                latest[sid]["earlier"].append({"at": x.get("since") or x.get("at"), "done": x.get("done") or ""})
            elif latest[sid]["earlier"]:
                latest[sid]["earlier"][-1]["at"] = x.get("since") or x.get("at")  # the step's first time
            last[sid] = x
    return list(latest.values())


def wake():
    _wake.set()


def error():
    return _state["error"]


def worker():
    """The background thread: recaps what was queued, a batch at a time."""
    while True:
        _wake.wait(60)
        _wake.clear()
        try:
            while run_once():
                pass
        except Exception:
            pass
