"""ASG-1..ASG-6 (#692, #693): a task handed to a session is an object of the board, with a life of its own.

An assignment knows the session it went to, its agent, the way it went (path), the rows it was handed from, a hash of
its text (the text itself is not kept here), when it was made and what became of it, with the history of its states.
It is changed only inside the board's state updates (actions.update_state), where the queue is typed, cleared, stranded
or taken: the page draws what it says and decides nothing."""
import hashlib
import time
import uuid

# ASG-2: the states. queued: in the board's queue for a tab or the app; delivered: typed in, or taken by the app's Stop
# hook; sent: given on with no word back yet (Codex's own queue, a closed session resumed with it); copied: the page
# copied it for the user to paste; cancelled: the user cleared the queue; failed: the session went away first
QUEUED, DELIVERED, SENT, COPIED, CANCELLED, FAILED = "queued", "delivered", "sent", "copied", "cancelled", "failed"
OPEN = (QUEUED,)
KEEP, AGE = 300, 30 * 86400   # ASG-5: what the board keeps
RECENT = 86400                # ASG-5: what the page is sent: the open ones, and the others of the last day
SETTLE = {"typed": DELIVERED, "taken": DELIVERED, "cleared": CANCELLED, "stranded": FAILED}


def digest(text):
    return hashlib.sha256(str(text).encode("utf-8", "replace")).hexdigest()[:16]


def _prune(lst, now):
    return [a for a in lst if now - a["at"] < AGE][-KEEP:]


def make(st, sid, agent, path, text, row=None, now=None):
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
         "at": now, "state": state, "history": [[state, now]]}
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


def public(a):
    """An assignment as the page has it: without the hash of its text."""
    return {k: v for k, v in a.items() if k != "text"}


def recent(st, now=None):
    """ASG-5: what the page is sent."""
    now = now or time.time()
    return [public(a) for a in st.get("assignments", []) if a["state"] in OPEN or now - a["history"][-1][1] < RECENT]
