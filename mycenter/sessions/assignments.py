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


def _prune(st, lst, now):
    """ASG-5, ASG-11, ASG-12: the limits apply to the history that is settled, aged and ordered by when it settled; an
    assignment still open, working, watched (handed over or sent, not yet confirmed), claimed or needing the user is
    kept however old, and however many came after it."""
    live = [a for a in lst if a["state"] in OPEN + (WORKING,) or watchable(a, now) or a.get("claim") or needs(st, a, now)]
    ids = {id(a) for a in live}
    done = sorted((a for a in lst if id(a) not in ids and now - a["history"][-1][1] < AGE), key=lambda a: a["history"][-1][1])
    keep = ids | {id(a) for a in (done[-(KEEP - len(live)):] if len(live) < KEEP else [])}
    return [a for a in lst if id(a) in keep]


def srcs_of(a):
    """ASG-12: every source whose text an assignment carries (the same text from two sources is one assignment)."""
    s = a.get("src")
    return [x for x in (s if isinstance(s, list) else [s]) if x]


def make(st, sid, agent, path, text, row=None, now=None, title=None, src=None, rows=(), prompt0=None):
    """ASG-1, ASG-3: record a hand-over (inside update_state). A text already queued for that session (the queue keeps
    it once) is the same assignment: it learns the new rows. rows: more rows it stands for (ASG-10: a task sent again
    or elsewhere keeps the rows of the one it replaces); src: the source its text came from (ASG-10: a retry asks the
    source's rule again). Returns the assignment."""
    rows = [r for r in ([row] if row else []) + list(rows or []) if r]
    now = now or time.time()
    st.pop("outcomes", None)  # #693: what the queue's outcomes were before assignments
    lst = st.setdefault("assignments", [])
    h, state = digest(text), (QUEUED if path in ("tab", "app") else COPIED if path == "paste" else SENT)
    same = next((a for a in lst if a["sid"] == sid and a["text"] == h and a["state"] in OPEN), None) if state == QUEUED else None
    if same:
        same["rows"] += [r for r in rows if r not in same["rows"]]
        if src and src not in srcs_of(same):  # ASG-12: each source's rule stays with it
            same["src"] = srcs_of(same) + [src]
        same["handed"] = now  # ASG-12: its rows' newest hand-over
        return same
    a = {"id": uuid.uuid4().hex[:12], "sid": sid, "agent": agent, "path": path, "text": h, "rows": list(dict.fromkeys(rows)),
         "at": now, "handed": now, "state": state, "history": [[state, now]], "title": (title or "")[:120],  # ASG-9: what it is about
         **({"src": src} if src else {}), **({"prompt0": _ts(prompt0)} if prompt0 else {})}
    st["assignments"] = _prune(st, lst + [a], now)
    return a


def settle(st, sid, texts, how, now=None):
    """ASG-4: what became of the queued texts of a session (inside update_state): each open assignment of that session
    with that text moves on, by its identity, never by count."""
    now, to = now or time.time(), SETTLE[how]
    hs, moved = {digest(t) for t in texts}, []
    for a in st.get("assignments", []):
        if a["sid"] == sid and a["state"] in OPEN and a["text"] in hs:
            a["state"] = to
            a["history"].append([to, now])
            moved.append(a)
    return moved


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


def watchable(a, now):
    """ASG-11: an assignment its session's turns can still move: working, or handed over or sent within RECENT (one
    with no word back for a day is left as it is: nothing will confirm it now)."""
    return a["state"] == WORKING or (a["state"] in WATCH and now - a["history"][-1][1] < RECENT)


def advance(st, live, now=None):
    """ASG-8, ASG-11 (#697, #701): the assignments handed over move on by their session's turns (inside update_state;
    live: {sid: session}); True when one moved. Handed over or sent, it is working once the session's log has a prompt
    newer than the one it had when the task was handed (prompt0) and from the hand-over on, one no other assignment of
    the session took already (an app's session: once it works on after its Stop hook took it). Working, it is done
    once the session is not busy and its turn has a mark of its own (kept), or after QUIET of continuous quiet with
    none: a busy moment starts the quiet again, and waiting for an approval is not quiet; a session that went away
    ends it."""
    now, moved = now or time.time(), False
    lst = st.get("assignments", [])
    for a in lst:
        if not watchable(a, now):
            continue
        s, since = live.get(a["sid"]), a["history"][-1][1]
        if not s:
            if a["state"] == WORKING:
                _to(a, DONE, now)
                moved = True
            continue
        e, status = s.get("entry") or {}, s.get("status")
        if a["state"] != WORKING:
            p = _ts(e.get("last_prompt_ts") or 0)
            taken = {x.get("prompt_at") for x in lst if x is not a and x["sid"] == a["sid"]}
            own = p and p > a.get("prompt0", 0) and p >= since - GRACE and p not in taken
            if own or (a["path"] == "app" and a["state"] == DELIVERED and status == "busy"):
                a["prompt_at"] = p if own else now
                _to(a, WORKING, now)
                moved = True
        elif status == "busy":
            moved = a.pop("quiet_since", None) is not None or moved
        else:
            m = e.get("turn_mark") or {}
            own = m.get("mark") and _ts(m.get("since") or 0) >= a.get("prompt_at", since)
            if status == "waiting" and not own:  # ASG-12: an approval waited for is not quiet: the quiet starts after it
                moved = a.pop("quiet_since", None) is not None or moved
                continue
            if "quiet_since" not in a:
                a["quiet_since"], moved = now, True
            if own or now - a["quiet_since"] >= QUIET:
                a["mark"] = m["mark"] if own else None
                a.pop("quiet_since", None)
                _to(a, DONE, now)
                moved = True
    return moved


def stranded_item(st, a):
    """ASG-10: the task aside on a session's card that is this failed assignment's own: the card's entry names its
    assignment (an older failure of the same text, dropped or sent again, is not it); an entry from before names none."""
    items = st.get("stranded", {}).get(a["sid"], [])
    return next((x for x in items if x.get("asg") == a["id"]), None) or \
        next((x for x in items if "asg" not in x and digest(x["text"]) == a["text"]), None)


def text_of(st, a, where):
    """The text of an assignment where the board still holds it (where: "stranded" or "pending"), else None."""
    if where == "stranded":
        x = stranded_item(st, a)
        return x["text"] if x else None
    return next((t for t in st.get(where, {}).get(a["sid"], []) if digest(t) == a["text"]), None)


def needs(st, a, now=None):
    """ASG-7 (#695): what of an assignment needs the user, decided here once: "failed" (not delivered, and its task still
    waits aside on the session's card: neither sent again nor dropped), "stuck" (in the queue longer than STUCK: the
    session has stayed busy), else None. A task the user cleared needs nothing: the user did it."""
    now = now or time.time()
    if a["state"] == FAILED and stranded_item(st, a) is not None:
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


def claim(st, aid):
    """ASG-10 (inside update_state): take an assignment that needs the user off where its task waits (its card, its
    queue), so nothing else (the queue's typing, a second click) can have it: (text, where, index), else None. It is
    settled only once the task has gone on; give_back() puts it back if it has not."""
    a = next((x for x in st.get("assignments", []) if x["id"] == aid), None)
    n = a and needs(st, a)
    if n == "failed":
        lst, x = st["stranded"][a["sid"]], stranded_item(st, a)
        i = lst.index(x)
        lst.pop(i)
        if not lst:
            st["stranded"].pop(a["sid"], None)
        return x, "stranded", i, (lst[i - 1] if i else None), (lst[i] if i < len(lst) else None), a["sid"]
    if n == "stuck":
        q, t = st["pending"][a["sid"]], text_of(st, a, "pending")
        i = q.index(t)
        q.pop(i)
        if not q:
            st["pending"].pop(a["sid"], None)
        return t, "pending", i, (q[i - 1] if i else None), (q[i] if i < len(q) else None), a["sid"]
    return None


def give_back(st, aid, got):
    """ASG-10, ASG-12: a claimed task that did not go on goes back where it was: before the entry that came after it, or
    after the one that came before it, if still there (the queue may have changed meanwhile), else at its place."""
    item, where, i, prev, nxt, sid = got
    lst = st.setdefault(where, {}).setdefault(sid, [])
    j = lst.index(nxt) if nxt is not None and nxt in lst else lst.index(prev) + 1 if prev is not None and prev in lst else min(i, len(lst))
    lst.insert(j, item)
