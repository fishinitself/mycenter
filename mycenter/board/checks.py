"""RAD-4, RAD-5: the model check. Where words decide (a person's mail to me, a conversation whose last word is to me), the
rules only pick the candidates; a cheap model then says whether each one wants an answer or an action from me, and
which, in a few words. It sees only candidates, once per change of the object (its signature), in the background; its
verdict is kept until the object changes. With the check off, not done yet or failing, the rules' verdict stands.

Config "radar": {"check": true, "model": "haiku"}; the verdicts are kept in <data>/radar_checks.json.

SEC-4: other people's text goes to the model only after the user said yes once, on the board: the answer is kept in the
board's state ("check_consent": "yes" or "no"), not in the config, so no config tool or undo of Claude's sets it."""
import functools, json, os, re, threading, time

from mycenter.agents import textgate
from mycenter.services import connections, modelgate
from mycenter.settings import config, i18n

PATH = os.path.join(config.DATA, "radar_checks.json")
TIMEOUT, BATCH, KEEP = 180, 15, 30 * 86400
_lock = threading.Lock()
_cache: dict = {}        # key -> {"wants": bool, "why": str, "new_task": bool, "at": epoch}
_pending: dict = {}      # key -> what the model reads about the candidate
_state: dict = {"loaded": False, "version": 0, "error": "", "cost": 0.0, "lang": None, "consent": None, "held": False}
_wake = threading.Event()


def switched_on(cfg=None):
    """(on, model) of the settings alone: on unless "check" is false or the model is empty."""
    r = (cfg if cfg is not None else config.get()).get("radar") or {}
    model = r.get("model", "haiku")
    return r.get("check", True) is not False and bool(model), model


def consent():
    """SEC-4, CX-16: the user's answer for the helper that would check now (the `helper` setting's: Claude's, Codex's),
    "yes", "no" or "" (not asked yet), from the board's state; read once, then kept. A yes given to one helper is not
    one for another: their text goes to another vendor."""
    if _state["consent"] is None:
        from mycenter.sessions import actions
        st = actions.load_state()
        _state["consent"] = {"claude": st.get("check_consent") or "", **(st.get("check_consent_by") or {})}  # the old key is Claude's
    elif isinstance(_state["consent"], str):  # one answer, as before helpers had their own: Claude's
        _state["consent"] = {"claude": _state["consent"]}
    return _state["consent"].get(connections.shared_helper().name) or ""


def settings(cfg=None):
    """(on, model): the check runs when it is switched on and the user agreed (SEC-4)."""
    on, model = switched_on(cfg)
    return on and consent() == "yes", model


def asking():
    """SEC-4: the board asks now: the check is switched on, the user has not agreed, and a candidate is held back."""
    return _state["held"] and switched_on()[0] and consent() != "yes"


def answer(yes):
    """SEC-4: the user's answer on the board. Yes: the held candidates go to the check. No: the check is switched off
    in the settings too, so Settings shows what is true; switching it on there asks again."""
    from mycenter.sessions import actions
    word, who = "yes" if yes else "no", connections.shared_helper().name  # CX-16: the answer is this helper's
    consent()  # loaded, so the other helpers' answers stay
    actions.update_state(lambda st: st.setdefault("check_consent_by", {}).__setitem__(who, word) or
                         (st.__setitem__("check_consent", word) if who == "claude" else None))
    _state["consent"][who] = word
    _state["held"] = False
    if not yes and switched_on()[0]:
        from mycenter.settings import confgate
        confgate.patch({"radar": {"check": False}}, "the user said no to the Radar's model check (SEC-4)", who="settings")
    with _lock:
        _state["version"] += 1
    _wake.set()
    return {"consent": word}


def _load():
    if _state["loaded"]:
        return
    _state["loaded"] = True
    try:
        with config.read_open(PATH) as f:
            got = json.load(f)
        if isinstance(got, dict):
            _cache.update({k: v for k, v in got.items() if isinstance(v, dict)})
    except (OSError, ValueError):
        pass


def _save():
    now = time.time()
    keep = {k: v for k, v in _cache.items() if now - (v.get("at") or 0) < KEEP}
    tmp = PATH + ".tmp"
    with config.private_open(tmp) as f:
        json.dump(keep, f, ensure_ascii=False)
    os.replace(tmp, PATH)


def key(ref, sig):
    return f"{ref}|{sig or ''}"


def verdict(ref, sig, about=None):
    """The model's verdict on a candidate, {"wants", "why"}, or None while there is none. about: what the model reads
    about it ({kind, from, title, text, src}): given, a candidate without a verdict is queued for the check; src says
    where its text came from (SRC-12: a source's rule says which helpers may read it)."""
    k = key(ref, sig)
    with _lock:
        _load()
        if consent() != "yes":  # SEC-4: no yes, no model: the rules alone decide, a verdict kept from before included
            if about is not None and switched_on()[0]:
                _state["held"] = True  # the board asks
            return None
        v = _cache.get(k)
        if v is None and about is not None and settings()[0] and k not in _pending and not config.drafting() \
                and textgate.allows(connections.shared_helper().name, about):  # CFG-25; SRC-12: the source's rule
            _pending[k] = about
            _wake.set()
    return {"wants": bool(v["wants"]), "why": v.get("why") or "", "new_task": bool(v.get("new_task"))} if v else None


def allows(ref, sig, about):
    """RAD-4: the rules' candidate stays one unless the model said it wants nothing from me."""
    v = verdict(ref, sig, about)
    return v is None or v["wants"]


def retry():
    """SEC-15: the bar's Retry: the board's own calls (this check, the recaps) may ask the model at once."""
    from . import recaps
    modelgate.retry()
    _wake.set()
    recaps.wake()
    return {"ok": True}


def page_lang(value):
    """The language the page is in (it asks for the state): the model's words are in it, unless the settings name one."""
    if value:
        _state["lang"] = i18n.lang_of(value)


def version():
    """Changes when a verdict comes: what waits for me is decided again."""
    return _state["version"]


def error():
    return _state["error"]


def prompt(batch, lang):
    flat = lambda t: re.sub(r"\s+", " ", t or "").strip()
    lines = [f"- id: {i}; kind: {a.get('kind')}; from: {a.get('from') or '—'}; title: {flat(a.get('title')) or '—'}; "
             f"text: {flat(a.get('text'))[:800]}" for i, a in enumerate(batch, 1)]
    return ("You sort what reached a person, the user, on a board of what waits for them. For each item decide whether it "
            "wants an answer or an action from the user: a question to them, a request, a task for them, a decision or a "
            "review they are asked for — true. Information, thanks, a status note, an advertisement, a newsletter, a "
            "notification of a service, or something addressed to others — false.\n"
            f'Answer with JSON only: {{"items": [{{"id": 1, "wants": true, "new_task": false, "why": "..."}}]}}, where "why" says in a few '
            f"words, in {lang}, what the user is asked to do, or why nothing is asked, and \"new_task\" is true when the "
            "user is asked to take on new work (to do something new, not to answer or look at something).\n\nItems:\n" + "\n".join(lines))


def run_once(ask=None):
    """Check one batch of the queued candidates; -> how many verdicts came."""
    on, model = settings()
    with _lock:
        todo = [(k, a) for k, a in _pending.items() if k not in _cache][:BATCH]
    if not on or not todo:
        with _lock:
            for k, _ in todo:
                _pending.pop(k, None)
        return 0
    helper = connections.shared_helper()  # CX-13: the helper setting's
    if not modelgate.open_(gate=helper.name):  # SEC-15: the candidates stay queued; the rules decide meanwhile
        return 0
    held = [(k, a) for k, a in todo if not textgate.allows(helper.name, a)]  # SRC-12: queued before the helper or account changed
    if held:
        with _lock:
            for k, _ in held:
                _pending.pop(k, None)
        todo = [x for x in todo if x not in held]
        if not todo:
            return 0
    lang = {"ru": "Russian", "id": "Indonesian", "el": "Greek"}.get(i18n.lang_of(config.get().get("language") or _state["lang"]), "English")
    try:
        answer, cost = modelgate.call(ask or functools.partial(helper.ask, purpose="radar_check"), prompt([a for _, a in todo], lang), model,
                                      TIMEOUT, own_settings=False, gate=helper.name)
        m = re.search(r"\{.*\}", answer, re.S)
        got = {int(x["id"]): x for x in json.loads(m.group(0) if m else "{}").get("items") or []
               if isinstance(x, dict) and str(x.get("id", "")).isdigit()}
    except Exception as e:  # the rules' verdicts stand; asked again when the gate opens (SEC-15)
        _state["error"] = config.err_text(e)
        return 0
    now, n = time.time(), 0
    with _lock:
        for i, (k, _) in enumerate(todo, 1):
            x = got.get(i)
            _pending.pop(k, None)
            if x is None or not isinstance(x.get("wants"), bool):
                continue
            _cache[k] = {"wants": x["wants"], "why": str(x.get("why") or "")[:200], "new_task": x.get("new_task") is True, "at": now}
            n += 1
        _state.update(error="", cost=_state["cost"] + cost)
        if n:
            _state["version"] += 1
            _save()
    return n


def worker():
    """The background thread: checks what was queued, a batch at a time."""
    while True:
        _wake.wait(60)
        _wake.clear()
        try:
            while run_once():
                pass
        except Exception:
            pass
