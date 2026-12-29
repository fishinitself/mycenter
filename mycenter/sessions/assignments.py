"""ASG-1..ASG-6 (#692, #693): a task handed to a session is an object of the board, with a life of its own.

An assignment knows the session it went to, its agent, the way it went (path), the rows it was handed from, a hash of
its text (the text itself is not kept here), when it was made and what became of it, with the history of its states.
It is changed only inside the board's state updates (actions.update_state), where the queue is typed, cleared, stranded
or taken: the page draws what it says and decides nothing."""
import datetime
import hashlib
import time
import uuid

# ASG-2: the states. queued: in the board's queue for a tab or the app; delivered: typed in, or taken by the app's Stop
# hook; sent: given on with no word back yet (Codex's own queue, a closed session resumed with it); copied: the page
# copied it for the user to paste; cancelled: the user cleared the queue; failed: the session went away first
QUEUED, DELIVERED, SENT, COPIED, CANCELLED, FAILED = "queued", "delivered", "sent", "copied", "cancelled", "failed"
# ASG-8 (#697): then its session's turn: working (the session took it: its prompt is in the log after the hand-over, or
# the app's session works on after its Stop hook took it), done (that turn ended; mark: the session's mark of it)
WORKING, DONE = "working", "done"
OPEN = (QUEUED,)
WATCH = (DELIVERED, SENT, WORKING)  # ASG-8: moved on by the session's turns
GRACE = 5      # ASG-8: a prompt this much before the hand-over's time is still its own (clocks, the log's write)
QUIET = 20     # ASG-8: a turn with no mark of its own ends once its session has been not busy this long
KEEP, AGE = 300, 30 * 86400   # ASG-5: what the board keeps
RECENT = 86400                # ASG-5: what the page is sent: the open ones, and the others of the last day
STUCK = 1800                  # ASG-7: a queued one this long needs the user
SETTLE = {"typed": DELIVERED, "taken": DELIVERED, "cleared": CANCELLED, "stranded": FAILED}


def digest(text):
    return hashlib.sha256(str(text).encode("utf-8", "replace")).hexdigest()[:16]


def _prune(lst, now):
    return [a for a in lst if now - a["at"] < AGE][-KEEP:]


def make(st, sid, agent, path, text, row=None, now=None, title=None):
    """ASG-1, ASG-3: record a hand-over (inside update_state). A text already queued for that session (the queue keeps
    it once) is the same assignment: it learns the new row. Returns the assignment."""
    now = now or time.time()
    st.pop("outcomes", None)  # #693: what the queue's outcomes were before assignments
    lst = st.setdefault("assignments", [])
    h, state = digest(text), (QUEUED if path in ("tab", "app") else COPIED if path == "paste" else SENT)
    same = next((a for a in lst if a["sid"] == sid and a["text"] == h and a["state"] in OPEN), None) if state == QUEUED else None
    if same:
        if row and row not in same["rows"]:
            same["rows"].append(row)
        return same
    a = {"id": uuid.uuid4().hex[:12], "sid": sid, "agent": agent, "path": path, "text": h, "rows": [row] if row else [],
         "at": now, "state": state, "history": [[state, now]], "title": (title or "")[:120]}  # ASG-9: what it is about
    st["assignments"] = _prune(lst + [a], now)
    return a


def settle(st, sid, texts, how, now=None):
    """ASG-4: what became of the queued texts of a session (inside update_state): each open assignment of that session
    with that text moves on, by its identity, never by count."""
    now, to = now or time.time(), SETTLE[how]
    hs = {digest(t) for t in texts}
    for a in st.get("assignments", []):
        if a["sid"] == sid and a["state"] in OPEN and a["text"] in hs:
            a["state"] = to
            a["history"].append([to, now])


def _ts(v):
    """A time of the log (seconds, or an ISO string) as seconds."""
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return datetime.datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _to(a, state, now):
    a["state"] = state
    a["history"].append([state, now])


def advance(st, live, now=None):
    """ASG-8 (#697): the assignments handed over move on by their session's turns (inside update_state; live: {sid:
    session}). Handed over or sent, it is working once the session's log has its prompt from the hand-over on (an app's
    session: once it works on after its Stop hook took it); working, it is done once the session is not busy and its
    turn has a mark of its own (kept), or after QUIET with none; a session that went away ends it."""
    now = now or time.time()
    for a in st.get("assignments", []):
        if a["state"] not in WATCH:
            continue
        s, since = live.get(a["sid"]), a["history"][-1][1]
        if not s:
            if a["state"] == WORKING:
                _to(a, DONE, now)
            continue
        e, busy = s.get("entry") or {}, s.get("status") == "busy"
        if a["state"] != WORKING:
            p = _ts(e.get("last_prompt_ts") or 0)
            if p >= since - GRACE or (a["path"] == "app" and busy):
                a["prompt_at"] = p if p >= since - GRACE else now
                _to(a, WORKING, now)
        elif not busy:
            m = e.get("turn_mark") or {}
            own = m.get("mark") and _ts(m.get("since") or 0) >= a.get("prompt_at", since)
            if own or now - since >= QUIET:
                a["mark"] = m["mark"] if own else None
                _to(a, DONE, now)


def text_of(st, a, where):
    """The text of an assignment where the board still holds it (where: "stranded" or "pending"), else None."""
    items = st.get(where, {}).get(a["sid"], [])
    return next((t for t in (x["text"] if isinstance(x, dict) else x for x in items) if digest(t) == a["text"]), None)


def needs(st, a, now=None):
    """ASG-7 (#695): what of an assignment needs the user, decided here once: "failed" (not delivered, and its task still
    waits aside on the session's card: neither sent again nor dropped), "stuck" (in the queue longer than STUCK: the
    session has stayed busy), else None. A task the user cleared needs nothing: the user did it."""
    now = now or time.time()
    if a["state"] == FAILED and text_of(st, a, "stranded") is not None:
        return "failed"
    if a["state"] == QUEUED and now - a["at"] > STUCK and text_of(st, a, "pending") is not None:
        return "stuck"
    return None


def public(a, st=None, now=None):
    """An assignment as the page has it: without the hash of its text, with what of it needs the user (ASG-7)."""
    out = {k: v for k, v in a.items() if k != "text"}
    n = needs(st, a, now) if st is not None else None
    if n:  # since when: the queue's wait past STUCK, or when it failed
        out.update(needs=n, needs_at=a["at"] + STUCK if n == "stuck" else a["history"][-1][1])
    return out


def recent(st, now=None):
    """ASG-5: what the page is sent; one that needs the user however old (ASG-7)."""
    now = now or time.time()
    return [public(a, st, now) for a in st.get("assignments", [])
            if a["state"] in OPEN + (WORKING,) or now - a["history"][-1][1] < RECENT or needs(st, a, now)]


def drop_queued(st, a):
    """ASG-7: a stuck assignment taken off its session's queue by the user (inside update_state): cancelled."""
    q = st.get("pending", {}).get(a["sid"], [])
    t = text_of(st, a, "pending")
    if t is not None:
        q.remove(t)
        if not q:
            st["pending"].pop(a["sid"], None)
        settle(st, a["sid"], [t], "cleared")
