"""SEC-15: one state of the board's calls to the model. A call that fails says why: the usage limit, no login, no
`claude`, or something else (the network, a bad answer). The calls the board makes by itself (the recaps, the Radar's
check) wait while the state says so: until the limit's reset time (when claude names it) or LIMIT_WAIT; LOGIN_WAIT
after a login error; MISSING_WAIT with no claude; after another error, a pause that grows (BACKOFF). A call on the
user's click is never held, and its success opens the gate at once, as the Retry on the board does."""
import datetime, re, subprocess, threading, time

BACKOFF = (60, 120, 300, 600, 1800)
LIMIT_WAIT, LOGIN_WAIT, MISSING_WAIT = 1800, 900, 3600
_lock = threading.Lock()
_states: dict = {}  # CX-14: one gate per helper ("claude", "codex"): one's limit does not stop the other


def _st(gate):
    return _states.setdefault(gate or "claude", {"kind": "", "text": "", "until": 0.0, "fails": 0})

_LIMIT = re.compile(r"usage limit|limit reached|hit your (usage )?limit|rate.?limit|quota|credit balance|out of (extra )?usage", re.I)
_LOGIN = re.compile(r"/login|not logged in|log ?in again|invalid api key|authenticat|oauth token|unauthori[sz]ed|\b401\b", re.I)


def kind_of(e):
    """What a failed call says: "limit", "login", "missing" (no claude) or "error"."""
    if isinstance(e, OSError) and not isinstance(e, subprocess.TimeoutExpired):
        return "missing"
    txt = str(e)
    return "limit" if _LIMIT.search(txt) else "login" if _LOGIN.search(txt) else "error"


def reset_at(text, now=None):
    """The time the limit resets, as claude says it: an epoch after a bar ("...limit reached|1765000000"), or a clock
    time ("resets 3pm", "resets at 15:30", "resets 3:30pm"), the next one from now; None when it names none."""
    now = now or time.time()
    m = re.search(r"\|(\d{10})\b", text)
    if m:
        return float(m.group(1))
    m = re.search(r"resets?(?: at)? (\d{1,2})(?::(\d{2}))? ?([ap]m)?\b", text, re.I)
    if not m:
        return None
    h, mi, ap = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower()
    if ap:
        h = h % 12 + (12 if ap == "pm" else 0)
    if h > 23 or mi > 59:
        return None
    base = datetime.datetime.fromtimestamp(now)
    t = base.replace(hour=h, minute=mi, second=0, microsecond=0)
    if t.timestamp() <= now:
        t += datetime.timedelta(days=1)
    return t.timestamp()


def failed(e, now=None, gate="claude"):
    """A call failed: the gate closes for as long as its kind says."""
    now = now or time.time()
    kind, text = kind_of(e), str(e).strip()[:300]
    with _lock:
        _state = _st(gate)
        fails = _state["fails"] + 1
        if kind == "limit":
            at = reset_at(text, now)
            until = at + 60 if at and at > now else now + LIMIT_WAIT
        elif kind == "login":
            until = now + LOGIN_WAIT
        elif kind == "missing":
            until = now + MISSING_WAIT
        else:
            until = now + BACKOFF[min(fails, len(BACKOFF)) - 1]
        _state.update(kind=kind, text=text, until=until, fails=fails)


def ok(gate="claude"):
    """A call answered: the gate opens."""
    with _lock:
        _st(gate).update(kind="", text="", until=0.0, fails=0)


def retry():
    """The user's Retry: the calls the board makes by itself may go at once, every helper's (a failure closes the gate
    again)."""
    with _lock:
        for st in _states.values():
            st["until"] = 0.0


def open_(now=None, gate="claude"):
    """The board may call this helper's model by itself now."""
    return (now or time.time()) >= _st(gate)["until"]


def call(fn, *a, gate="claude", **kw):
    """fn(*a, **kw), the helper's gate told how it went."""
    try:
        got = fn(*a, **kw)
    except Exception as e:
        failed(e, gate=gate)
        raise
    ok(gate)
    return got


def status(now=None):
    """For the page: {"kind", "text", "until"} while the gate is shut for a reason the user should see (the limit, the
    login, no claude); None otherwise, a passing error included (it only slows the calls)."""
    now = now or time.time()
    with _lock:
        for gate, st in sorted(_states.items()):
            if st["kind"] and st["kind"] != "error" and now < st["until"]:
                return {"kind": st["kind"], "text": st["text"], "until": int(st["until"]), "agent": gate}  # CX-14: whose
        return None
