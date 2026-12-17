"""REC-1..REC-4: a feed of the sessions' recaps under the Radar. A cheap model writes a recap of a live session in three
lines: the task, what was done, what is next. A session is recapped when its turn has ended and it has said something
new since its last recap, at most once in GAP seconds; the model reads its task (the first prompt), the tail of its
conversation and its last recap. Several sessions go in one call, in the background. Each recap is an entry of the
feed, newest on top; the feed keeps FEED_DAYS.

Config "radar": {"recaps": true, "model": "haiku"}; kept in <data>/recaps.json: {"last": {sid: recap}, "feed": [entry]}."""
import functools, json, os, re, threading, time

from mycenter.services import connections, modelgate
from mycenter.sessions import core
from mycenter.settings import config, i18n

PATH = os.path.join(config.DATA, "recaps.json")
TIMEOUT, BATCH, GAP, TAIL, KEEP, FEED_DAYS, FEED_MAX = 180, 4, 300, 6000, 14 * 86400, 7, 300
_lock = threading.Lock()
_cache: dict = {}    # sid -> its last recap {"sig", "task", "done", "next", "at"}
_feed: list = []     # the feed, oldest first: {"sid", "name", "task", "done", "next", "at"[, "since"]}
_pending: dict = {}  # sid -> {"sig", "path", "first"}
_state = {"loaded": False, "error": "", "version": 0}
_live_sig: dict = {}  # sid -> what its recap would be of now (REC-7: is its recap fresh)
_wake = threading.Event()


def settings(cfg=None):
    """(on, model): on unless radar.recaps is false or the model is empty."""
    r = (cfg if cfg is not None else config.get()).get("radar") or {}
    model = r.get("model", "haiku")
    return r.get("recaps", True) is not False and bool(model), model


def _load():
    if _state["loaded"]:
        return
    _state["loaded"] = True
    try:
        with open(PATH) as f:
            got = json.load(f)
        if isinstance(got, dict):
            _cache.update({k: v for k, v in (got.get("last") or {}).items() if isinstance(v, dict)})
            _feed.extend(x for x in got.get("feed") or [] if isinstance(x, dict))
    except (OSError, ValueError):
        pass


def _save():
    now = time.time()
    keep = {k: v for k, v in _cache.items() if now - (v.get("at") or 0) < KEEP}
    _feed[:] = [x for x in _feed if now - (x.get("at") or 0) < FEED_DAYS * 86400][-FEED_MAX:]
    tmp = PATH + ".tmp"
    with config.private_open(tmp) as f:
        json.dump({"last": keep, "feed": _feed}, f, ensure_ascii=False)
    os.replace(tmp, PATH)


def sig_of(e):
    """What a recap is of: the session's last text and last prompt; a new one of either asks for a new recap."""
    return f"{e.get('last_text_ts') or ''}|{e.get('last_prompt') or ''}"[:300]


def due(sid, sig, busy, now=None, cache=None):
    """REC-2: a session wants a recap when its turn has ended, it has something new since its recap, and its last
    recap is GAP seconds old (a session with none at once); one that said it waits for me, at once: I answered, and
    "waits for your OK" must not stay on top of what is done."""
    now = now or time.time()
    c = (cache if cache is not None else _cache).get(sid)
    if busy:
        return False
    if c is None or "waits" not in c:  # a recap from before REC-6: once more
        return True
    return c.get("sig") != sig and (c.get("waits") == "user" or now - (c.get("at") or 0) >= GAP)


def note(live, index):
    """Queue the live sessions that want a recap: live is [(session, busy)]."""
    if not settings()[0]:
        return
    woke = False
    with _lock:
        _load()
        for s, busy in live:
            e = s["entry"]
            sid, sig = e.get("id"), sig_of(e)
            if sid and _live_sig.get(sid) != sig:
                _live_sig[sid] = sig
                _state["version"] += 1
            if sid and sig != "|" and sid not in _pending and modelgate.open_() and due(sid, sig, busy):  # SEC-15
                path = index.find_path(sid)
                if path:
                    name = s.get("name") or e.get("title") or e.get("ai_title") or ""
                    _pending[sid] = {"sig": sig, "path": path, "first": e.get("first_prompt") or "", "name": name}
                    woke = True
    if woke:
        _wake.set()


def _did(content):
    """What Claude's tool calls of a message did, in the words it gave them (a call's description; the file's name for an
    edit); never their commands nor results: [(the call's id, words)]."""
    out = []
    for b in content if isinstance(content, list) else []:
        inp = b.get("input") if isinstance(b, dict) and b.get("type") == "tool_use" else None
        if not isinstance(inp, dict):
            continue
        if isinstance(inp.get("description"), str) and inp["description"].strip():
            out.append((b.get("id"), re.sub(r"\s+", " ", inp["description"]).strip()[:100]))
        elif b.get("name") in ("Edit", "Write", "NotebookEdit"):
            path = inp.get("file_path") or inp.get("notebook_path")
            if isinstance(path, str) and path:
                out.append((b.get("id"), b["name"] + " " + os.path.basename(path)[:80]))
    return out


def _did_line(calls, chars=800, head="Claude did: "):
    """One line of what was done between two texts, oldest first; of a long work, its latest."""
    steps = [x for i, (_, x) in enumerate(calls) if not i or x != calls[i - 1][1]]
    text = "; ".join(steps)
    return head + (text if len(text) <= chars else "…" + text[-chars:])


def tail(path, chars=TAIL):
    """The end of a session's conversation as text: the user's prompts, Claude's texts and, between them, what its tool
    calls did in its own words, newest last, about chars long (commands, results and side chains left out)."""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 1_500_000))
            raw = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return ""
    out: list = []
    did: list = []
    ended = set()  # the calls that gave their result: the others still run
    for line in raw:
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if rec.get("isSidechain"):
            continue
        if rec.get("type") == "user":
            got = rec.get("message", {}).get("content")
            ended.update(b.get("tool_use_id") for b in (got if isinstance(got, list) else []) if isinstance(b, dict))
        if rec.get("type") == "user" and core._is_human(rec):
            if did:
                out.append(_did_line(did))
                did = []
            out.append("User: " + core._text_of(rec.get("message", {}).get("content")).strip())
        elif rec.get("type") == "assistant":
            content = rec.get("message", {}).get("content")
            t = core._text_of(content).strip()
            if t:
                if did:
                    out.append(_did_line(did))
                    did = []
                out.append("Claude: " + t)
            did += _did(content)
    over = [x for x in did if x[0] in ended]
    if over:
        out.append(_did_line(over))
    if len(over) < len(did):
        out.append(_did_line([x for x in did if x[0] not in ended], head="Claude is doing now, not finished: "))
    text = "\n\n".join(re.sub(r"\n{3,}", "\n\n", x) for x in out)
    return text[-chars:]


def prompt(batch, lang):
    parts = []
    for i, (a, last) in enumerate(batch, 1):
        was = f"Its last recap: task: {last.get('task')}; done: {last.get('done')}; next: {last.get('next')}\n" if last else ""
        first = re.sub(r"\s+", " ", a["first"])[:600]
        parts.append(f"=== Session {i}\nIts first prompt: {first}\n{was}The end of its conversation:\n{a['text']}")
    return ("Below are coding sessions of a person, the user, with an AI assistant. For each, write a recap in three short "
            f"lines, in {lang}: \"task\" — what the session works on (a few words, name the issue or PR if there is one); "
            "\"done\" — what the session did since its last recap (lately, when it has none), work it is still at too, "
            "as begun, not as done; when nothing at all was done since, the last recap's done, word for word; \"next\" — what is left, or what the session waits for from the user. Each line "
            "at most 15 words, plain words, no lists. And \"waits\": whom the session waits for now — \"user\" when it asks the "
            "user something or waits for their decision, answer or OK; \"other\" when it waits for something else (tests, a "
            "build, a reviewer or another person, an agent, a release); \"none\" when its work is done and nothing is pending.\n"
            'Answer with JSON only: {"items": [{"id": 1, "task": "...", "done": "...", "next": "...", "waits": "user"}]}\n\n' + "\n\n".join(parts))


def run_once(ask=None):
    """Recap one batch of the queued sessions; -> how many recaps came."""
    on, model = settings()
    with _lock:
        todo = list(_pending.items())[:BATCH]
    if not on or not todo or not modelgate.open_():  # SEC-15: the model waits: queued again when it may be asked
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
    _feed.append(entry)


def _recap(todo, model, ask=None, purpose="recaps"):
    """Ask the model for the recaps of todo [(sid, {sig, path, first, name})] in one call and keep them; -> how many came."""
    lang = {"ru": "Russian", "id": "Indonesian", "el": "Greek"}.get(i18n.lang_of(config.get().get("language")), "English")
    batch = [({**a, "text": tail(a["path"])}, _cache.get(sid)) for sid, a in todo]
    try:
        answer, _cost = modelgate.call(ask or functools.partial(connections.helper.ask, purpose=purpose), prompt(batch, lang), model, TIMEOUT, own_settings=False)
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
            _cache[sid] = {"sig": a["sig"], "at": now, **r}
            _add({"sid": sid, "name": a.get("name") or "", "at": now, **r})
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
    text = tail(path, TAIL * 2) if path else ""
    if not steps and not text:
        return None
    try:
        answer, _cost = modelgate.call(ask or functools.partial(connections.helper.ask, purpose="close_note"),  # CFG-16: its own row in Usage
            close_prompt(e.get("first_prompt") or "", steps, text, lang), model, TIMEOUT, own_settings=False)
        m = re.search(r"\{.*\}", answer, re.S)
        got = json.loads(m.group(0) if m else "{}")
    except Exception as x:
        _state["error"] = config.err_text(x)
        return None
    done = [str(d).strip()[:200] for d in (got.get("done") or []) if str(d).strip()][:5] if isinstance(got.get("done"), list) else []
    task, left = str(got.get("task") or "").strip()[:200], str(got.get("left") or "").strip()[:200]
    return {"task": task, "done": done, "left": left} if task or done or left else None


def in_work(sid, since=None):
    """REC-7: the live session works on it: its last recap said whom it waits for and came after the object's last news
    (since: its time; news after the recap is something the session has not taken in). The session's own words since
    do not count: a working session writes all the time, and its next recap comes only when its turn ends (#146).
    Whoever it waits for: when it waits for me, the session in "Your turn" says so, with the right action (#133)."""
    with _lock:
        c = _cache.get(sid)
        return (bool(c) and c.get("waits") in ("user", "other", "none") and sid in _live_sig
                and (since is None or (c.get("at") or 0) >= since))


def recap_at(sid):
    """When the live session's last recap that says whom it waits for came, or None."""
    with _lock:
        c = _cache.get(sid)
        return (c.get("at") or 0) if c and c.get("waits") in ("user", "other", "none") and sid in _live_sig else None


def asks_me_since(sid):
    """When the live session's last recap said it waits for me (its time), or None (#87: a snooze ends that)."""
    with _lock:
        c = _cache.get(sid)
        return (c.get("at") or 0) if c and c.get("waits") == "user" and sid in _live_sig else None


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
