"""ASG-1..ASG-6 (#692, #693): a task handed to a session is an object of the board, with a life of its own.

An assignment knows the session it went to, its agent, the way it went (path), the rows it was handed from, a hash of
its text (the text itself is not kept here), when it was made and what became of it, with the history of its states.
It is changed only inside the board's state updates (actions.update_state), where the queue is typed, cleared, stranded
or taken: the page draws what it says and decides nothing."""
import datetime
import hashlib
import os
import time
import uuid

from . import core

# ASG-2: the states. queued: in the board's queue for a tab or the app; delivered: typed in, or taken by the app's Stop
# hook; sent: given on with no word back yet (Codex's own queue, a closed session resumed with it); copied: the page
# copied it for the user to paste; cancelled: the user cleared the queue; failed: the session went away first
QUEUED, DELIVERED, SENT, COPIED, CANCELLED, FAILED = "queued", "delivered", "sent", "copied", "cancelled", "failed"
# ASG-8 (#697): then its session's turn: working (the session took it: its prompt is in the log after the hand-over, or
# the app's session works on after its Stop hook took it), done (that turn ended; mark: the session's mark of it)
WORKING, DONE = "working", "done"
# ASG-22 (#732): unsure: sent, and the board cannot tell whether it arrived (no evidence either way): its task waits on
# the session's card for the user (send again, another session, drop); its prompt showing up makes it working
UNSURE = "unsure"
COPYING = "copying"  # ASG-23 (#772): the page is putting its text on the clipboard; copied only once the page says so
OPEN = (QUEUED,)
WATCH = (DELIVERED, SENT, WORKING, UNSURE, COPYING)  # ASG-8: moved on by the session's turns
GRACE = 5      # ASG-8: for an assignment from before ASG-19 only: a prompt this much before the hand-over is its own
HOLD = 120     # ASG-19: Close all gives up waiting for a task's prompt to show in its log after this (it never will)
QUIET = 20     # ASG-8: a turn with no mark of its own ends once its session has been not busy this long
KEEP, AGE = 300, 30 * 86400   # ASG-5: what the board keeps
RECENT = 86400                # ASG-5: what the page is sent: the open ones, and the others of the last day
STUCK = 1800                  # ASG-7: a queued one this long needs the user
# ASG-24 (#781): an assignment's life is this table and nothing else: (its state, what happened) -> its next state.
# Only step() moves it; the functions below decide what happened, never where it goes.
INITIAL = {"tab": QUEUED, "app": QUEUED, "paste": COPYING}  # ASG-2: where a hand-over starts; any other path is sent
MOVES = {
    (QUEUED, "typed"): DELIVERED,     # ASG-4: typed into its tab
    (QUEUED, "taken"): DELIVERED,     # ASG-4: the app's Stop hook took it
    (QUEUED, "cleared"): CANCELLED,   # ASG-4: the user cleared the queue (or it went on from a claim: moved)
    (QUEUED, "stranded"): FAILED,     # ASG-4: its session went away before it was typed
    (COPYING, "copied"): COPIED,      # ASG-23: the page says the clipboard took it
    (COPYING, "refused"): FAILED,     # ASG-23: the clipboard refused it: it waits on the session's card
    (COPYING, "silent"): UNSURE,      # ASG-23: no word from the page within HOLD: it waits on the card
    (COPYING, "dropped"): CANCELLED,  # ASG-23: refused or silent, and the card holds that text already (a repeat)
    (DELIVERED, "arrived"): WORKING,  # ASG-8, ASG-19: its prompt is in the session's log
    (SENT, "arrived"): WORKING,
    (UNSURE, "arrived"): WORKING,     # ASG-22: it arrived after all (late, or found when sent again)
    (SENT, "lost"): UNSURE,           # ASG-20, ASG-22: a send with no proof after HOLD
    (UNSURE, "let_go"): CANCELLED,    # ASG-22 (#822): sent again, elsewhere or dropped: watched no more
    (WORKING, "ended"): DONE,         # ASG-8: its turn ended (a mark of its own, or QUIET)
    (WORKING, "gone"): DONE,          # ASG-8: its session went away
}
SETTLED = (DONE, CANCELLED, COPIED, FAILED)  # ASG-24: no move leaves these


def step(a, event, now):
    """ASG-24: the one place an assignment's state changes, by the table; a move it does not have is refused."""
    to = MOVES.get((a["state"], event))
    if to is None:
        raise ValueError(f"ASG-24: an assignment {a['state']} has no move on {event!r}")
    a["state"] = to
    a["history"].append([to, now])
    return to


def digest(text):
    return hashlib.sha256(str(text).encode("utf-8", "replace")).hexdigest()[:16]


def is_cmd(text):
    """A slash command for the session (/color, /model, ...), not a task."""
    return str(text).startswith("/")


def entry(text, asg=None, eid=None):
    """ASG-16 (#716): an entry of a session's queue: its own id, its text and, for a task, the assignment it is."""
    return {"id": eid or uuid.uuid4().hex[:12], "text": text, **({"asg": asg} if asg else {})}


def _old_id(sid, text, n):
    """The id of an entry from before ASG-16 (a bare string): the same at every load, so a read outside the state's
    lock and the update that follows agree on it."""
    return "s" + hashlib.sha256(f"{sid}\0{text}\0{n}".encode("utf-8", "replace")).hexdigest()[:11]


def normalize(st):
    """ASG-16: the queue's bare strings from before ASG-16 as entries, each task bound once to its session's open
    assignment of that text (by its hash: the last time a hash decides); a typing and a claim holding a bare string
    too. Called on every load; changes nothing in a state already made of entries."""
    pend = st.get("pending") or {}
    if not any(isinstance(x, str) for q in pend.values() for x in q) and \
            all("entry" in t for t in (st.get("typing") or {}).values()) and \
            not any(isinstance((a.get("claim") or {}).get("item"), str) for a in st.get("assignments", [])) and \
            all("id" in x for c in (st.get("stranded") or {}).values() for x in c):
        return st
    lst = st.get("assignments", [])
    bound = {x.get("asg") for q in pend.values() for x in q if isinstance(x, dict)} | \
        {t.get("asg") for t in (st.get("typing") or {}).values()} | {a["id"] for a in lst if a.get("claim")}
    free = lambda sid, text: next((a for a in lst if a["sid"] == sid and a["state"] in OPEN and a["text"] == digest(text)
                                   and a["id"] not in bound), None)
    for sid, t in (st.get("typing") or {}).items():  # a typing from before ASG-15 names no assignment: its own is found
        if "entry" not in t and not t.get("asg") and not is_cmd(t["text"]):
            a = free(sid, t["text"])
            if a:
                t["asg"] = a["id"]
                bound.add(a["id"])
    for sid, q in pend.items():
        seen = {}
        for i, x in enumerate(q):
            if not isinstance(x, str):
                continue
            seen[x] = seen.get(x, -1) + 1
            e = entry(x, eid=_old_id(sid, x, seen[x]))
            a = None if is_cmd(x) else free(sid, x)
            if a:
                e["asg"] = a["id"]
                bound.add(a["id"])
            q[i] = e
        for a in [a for a in lst if a["sid"] == sid and a["state"] in OPEN and a["id"] not in bound]:
            # before ASG-16 one string could stand for two assignments (a hand-over while the first was typed, then a
            # failed typing): each gets an entry of its own, its text taken from the string of the same hash
            text = next((x["text"] for x in q if not is_cmd(x["text"]) and digest(x["text"]) == a["text"]), None)
            if text is not None:
                q.append(entry(text, a["id"], _old_id(sid, text, "asg:" + a["id"])))
                bound.add(a["id"])
    for sid, t in (st.get("typing") or {}).items():
        if "entry" not in t:
            t["entry"] = entry(t["text"], t.get("asg"), _old_id(sid, t["text"], "typing"))
    for sid, card in (st.get("stranded") or {}).items():  # ASG-16: each task on a card has its own id too
        for n, x in enumerate(card):
            x.setdefault("id", _old_id(sid, x["text"], f"card{n}"))
    for a in lst:
        c = a.get("claim")
        if c and c["where"] == "pending" and isinstance(c.get("item"), str):
            c["item"] = entry(c["item"], a["id"], _old_id(a["sid"], c["item"], "claim"))
            for k in ("prev", "next"):  # neighbours of before: found again by their text
                if isinstance(c.get(k), str):
                    c[k] = {"id": None, "text": c[k]}
    return st


def queued(st, sid):
    """ASG-16: the texts queued for a session, in order (what the page shows)."""
    return [x["text"] for x in normalize(st).get("pending", {}).get(sid, [])]


def take_queue(st, sid, leave=None):
    """ASG-16 (inside update_state): a session's whole queue taken off it, as its entries; leave(entry): those it names
    stay queued, in sight (#820: what the taker cannot run is never dropped)."""
    every = normalize(st).get("pending", {}).pop(sid, None) or []
    kept = [x for x in every if leave and leave(x)]
    if kept:
        st["pending"][sid] = kept
    return [x for x in every if not (leave and leave(x))]


def entry_of(st, a):
    """ASG-16: the queue entry that is this assignment's task, else None."""
    normalize(st)
    return next((x for x in st.get("pending", {}).get(a["sid"], []) if x.get("asg") == a["id"]), None)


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
    h, state = digest(text), INITIAL.get(path, SENT)
    typing = {t.get("asg") for t in (st.get("typing") or {}).values()}  # ASG-15: the one being typed is not open to more
    same = next((a for a in lst if a["sid"] == sid and a["text"] == h and a["state"] in OPEN and not a.get("claim")
                 and a["id"] not in typing), None) if state == QUEUED else None
    if same:
        same["rows"] += [r for r in rows if r not in same["rows"]]
        more = [x for x in (src if isinstance(src, list) else [src]) if x and x not in srcs_of(same)]
        if more:  # ASG-12: each source's rule stays with it
            same["src"] = srcs_of(same) + more
        h0 = same.get("handed")
        same["handed"] = h0 if isinstance(h0, dict) else {r: same["at"] for r in same["rows"]}
        same["handed"].update({r: now for r in rows})  # ASG-14: each row's own last hand-over
        return same
    a = {"id": uuid.uuid4().hex[:12], "sid": sid, "agent": agent, "path": path, "text": h, "rows": list(dict.fromkeys(rows)),
         "at": now, "handed": {r: now for r in rows}, "state": state, "history": [[state, now]], "title": (title or "")[:120],  # ASG-9: what it is about
         **({"src": src} if src and src != [] else {}), **({"prompt0": _ts(prompt0)} if prompt0 else {}),
         "pk": core.prompt_key(text)}  # ASG-19: its prompt, known in the session's log by its text
    st["assignments"] = _prune(st, lst + [a], now)
    if state == COPYING:  # ASG-23: its text, until the page says whether it is on the clipboard
        st.setdefault("copying", {})[a["id"]] = text
    return a


def copied(st, aid, ok, now=None):
    """ASG-23 (#772, inside update_state): the page says whether the text is on the clipboard. Yes: copied. No: the
    text waits on its session's card (failed: Send again copies it again), unless the card holds it already (a task
    sent again from its card stays there): cancelled. True when it moved."""
    a = next((x for x in st.get("assignments", []) if x["id"] == aid), None)
    if not a or a["state"] != COPYING:
        return False
    text, now = (st.get("copying") or {}).pop(aid, None), now or time.time()
    if not st.get("copying"):
        st.pop("copying", None)
    if ok:
        step(a, "copied", now)
    else:
        _strand(st, a, text, "refused", now)
    return True


def _strand(st, a, text, event, now):
    """ASG-23: a text the page could not copy (event "refused") or never said it did ("silent") on its session's card,
    once: one the card holds already is dropped."""
    card = st.setdefault("stranded", {}).setdefault(a["sid"], [])
    if text is None or any(x.get("text") == text for x in card):
        step(a, "dropped", now)
    else:
        step(a, event, now)
        card.append({"id": uuid.uuid4().hex[:12], "text": text, "at": now, "asg": a["id"]})
    if not card:
        st["stranded"].pop(a["sid"], None)


def settle(st, sid, items, how, now=None):
    """ASG-4, ASG-16: what became of queue entries of a session (inside update_state): the open assignment each entry
    names moves on, by its id; an entry with no assignment moves none. A bare text (an assignment made with no entry,
    as from before ASG-16) is matched by its hash."""
    now = now or time.time()
    ids = {x.get("asg") for x in items if isinstance(x, dict)} - {None}
    hs, moved = {digest(t) for t in items if isinstance(t, str)}, []
    for a in st.get("assignments", []):
        if a["sid"] == sid and a["state"] in OPEN and (a["id"] in ids or a["text"] in hs):
            step(a, how, now)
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


def watchable(a, now):
    """ASG-11: an assignment its session's turns can still move: working, or handed over or sent within RECENT (one
    with no word back for a day is left as it is: nothing will confirm it now). ASG-22a (#768): an unsure one is
    watched as long as it is unsure: it waits for the user, and its prompt showing up late still settles it. ASG-23a
    (#791): a copying one too, however old (a board stopped for the weekend): the page's silence makes it unsure."""
    return a["state"] in (WORKING, UNSURE, COPYING) or (a["state"] in WATCH and now - a["history"][-1][1] < RECENT)


def advance(st, live, now=None, blind=frozenset(), closed=None):
    """ASG-8, ASG-11 (#697, #701): the assignments handed over move on by their session's turns (inside update_state;
    live: {sid: session}); True when one moved. Handed over or sent, it is working once the session's log has a prompt
    newer than the one it had when the task was handed (prompt0) and from the hand-over on, one no other assignment of
    the session took already (an app's session: once it works on after its Stop hook took it). Working, it is done
    once the session is not busy and its turn has a mark of its own (kept), or after QUIET of continuous quiet with
    none: a busy moment starts the quiet again, and waiting for an approval is not quiet; a session that went away
    ends it, unless its agent's list is not known now (blind, AG-10): no answer is not a session gone. ASG-22a (#768):
    handed over, sent or unsure in a session that closed, its prompt is looked for in the closed session's log
    (closed(sid): its entry from the index): found, it went and its turn is over (done, with that turn's own mark)."""
    now, moved = now or time.time(), False
    lst = st.get("assignments", [])
    for a in lst:
        if not watchable(a, now):
            continue
        s, since = live.get(a["sid"]), a["history"][-1][1]
        if a["state"] == COPYING:  # ASG-23: no word from the page in HOLD: whether it was copied is not known
            if now - since >= HOLD:
                text = (st.get("copying") or {}).pop(a["id"], None)
                if not st.get("copying"):
                    st.pop("copying", None)
                _strand(st, a, text, "silent", now)
                moved = True
            continue
        if not s:
            if (a.get("agent") or "claude") in blind:
                continue  # AG-10 (#766): its agent did not answer: it may still work; the next answer says
            if a["state"] == WORKING:
                e = closed and closed(a["sid"])  # ASG-25 (#818): its log keeps the mark it ended with; none: not known
                a["mark"] = mark_of(e, a.get("prompt_at", since)) if e else None
                step(a, "gone", now)
                moved = True
                continue
            e = closed and closed(a["sid"])
            if e:  # ASG-22a (#768): the session closed: its log may still show the task went
                taken = {x.get("prompt_at") for x in lst if x is not a and x["sid"] == a["sid"]}
                p = prompt_of(a, e, taken, since)
                if p:
                    arrived(st, a, p, now)
                    a["mark"] = mark_of(e, p)
                    step(a, "ended", now)
                    moved = True
            continue
        e, status = s.get("entry") or {}, s.get("status")
        if a["state"] != WORKING:
            taken = {x.get("prompt_at") for x in lst if x is not a and x["sid"] == a["sid"]}
            p = prompt_of(a, e, taken, since)
            if p or (a["path"] == "app" and a["state"] == DELIVERED and status == "busy"):
                arrived(st, a, p or now, now)
                moved = True
        elif _next_prompt(e, a.get("prompt_at", since)) and not mark_of(e, a.get("prompt_at", since)):
            # ASG-25 (#792): a later prompt began another turn: this one ended, with no mark of its own known
            a["mark"] = None
            a.pop("quiet_since", None)
            step(a, "ended", now)
            moved = True
        elif status == "busy":
            moved = a.pop("quiet_since", None) is not None or moved
        else:
            own = mark_of(e, a.get("prompt_at", since))
            if status == "waiting" and not own:  # ASG-12: an approval waited for is not quiet: the quiet starts after it
                moved = a.pop("quiet_since", None) is not None or moved
                continue
            if "quiet_since" not in a:
                a["quiet_since"], moved = now, True
            if own or now - a["quiet_since"] >= QUIET:
                a["mark"] = own
                a.pop("quiet_since", None)
                step(a, "ended", now)
                moved = True
    return moved


def _next_prompt(e, p):
    """ASG-25 (#792): when the session's next prompt after p came (the turn begun at p ends there), else None."""
    later = [t for t in (_ts(ts or 0) for ts, _ in (e.get("prompts") or [])) if t > p]
    return min(later) if later else None


def mark_of(e, p):
    """ASG-25 (#792): the session's mark of the turn begun at p: its turn mark made after p and before the next prompt
    (a later turn's mark is that turn's); else None: not known."""
    m, nxt = e.get("turn_mark") or {}, _next_prompt(e, p)
    t = _ts(m.get("since") or 0)
    return m["mark"] if m.get("mark") and t >= p and (nxt is None or t < nxt) else None


def arrived(st, a, p, now):
    """ASG-22 (inside update_state): its prompt (at p) is in the session's log: it is working; an unsure one is taken
    off the session's card (it arrived after all)."""
    a["prompt_at"] = p
    if a["state"] == UNSURE:
        x = stranded_item(st, a)
        card = st.get("stranded", {}).get(a["sid"], [])
        if x in card:
            card.remove(x)
        if not card:
            st.get("stranded", {}).pop(a["sid"], None)
    step(a, "arrived", now)


def found(st, aid, e, now=None):
    """ASG-22a (#768, inside update_state): before the user sends an unsure task again, its session's log (e: its
    entry, live or closed) is read once more: the prompt there means it arrived: working, off the card; True."""
    a = next((x for x in st.get("assignments", []) if x["id"] == aid), None)
    if not a or a["state"] != UNSURE or not e:
        return False
    taken = {x.get("prompt_at") for x in st.get("assignments", []) if x is not a and x["sid"] == a["sid"]}
    p = prompt_of(a, e, taken, a["history"][-1][1])
    if p:
        arrived(st, a, p, now or time.time())
    return bool(p)


def prompt_of(a, e, taken=(), since=None):
    """ASG-19 (#719): the time of the assignment's own prompt in its session's log (e: the session's entry), else None:
    the oldest prompt with its text's key that came after the hand-over (newer than the session's last prompt then,
    prompt0) and that no other assignment of the session took (the same text handed twice: one prompt each, in order).
    No window of time: a prompt of the user's own right after the hand-over is not it, a slow send's is. An assignment
    from before ASG-19 (no key) goes by time as it did."""
    if "pk" not in a:
        p = _ts(e.get("last_prompt_ts") or 0)
        since = a["history"][-1][1] if since is None else since
        lo = min(since, a.get("t0", since)) if a["state"] == SENT else since
        return p if p and p > a.get("prompt0", 0) and p >= lo - GRACE and p not in taken else None
    for ts, key in reversed(e.get("prompts") or []):
        p = _ts(ts or 0)
        if key == a["pk"] and p and p > a.get("prompt0", 0) and p not in taken:
            return p
    return None


def unseen(st, sid, live_entry, now=None):
    """ASG-19: a task typed into or sent to the session whose prompt its log does not show yet: the session is not free
    (Close all waits). It gives up once the session's log has a newer prompt that is not it (it went on) or after HOLD
    (its prompt will not show: a limit, not a guess at whose prompt is whose)."""
    now, e = now or time.time(), live_entry or {}
    mine = [a for a in st.get("assignments", []) if a["sid"] == sid]
    taken = {a.get("prompt_at") for a in mine} - {None}  # ASG-22: a prompt an assignment took is no other's
    for a in mine:  # in the order they were made, as advance() gives prompts out
        if a["state"] not in (DELIVERED, SENT) or a["path"] == "app" or now - a["history"][-1][1] >= HOLD:
            continue
        p = prompt_of(a, e, taken)
        if p:
            taken.add(p)
            continue
        other = any(_ts(ts or 0) > a.get("prompt0", 0) and key != a.get("pk") for ts, key in (e.get("prompts") or []))
        if not other:  # only a newer prompt of another text says the session went on without it
            return True
    return False


def stranded_item(st, a):
    """ASG-10: the task aside on a session's card that is this failed assignment's own: the card's entry names its
    assignment (an older failure of the same text, dropped or sent again, is not it); an entry from before names none."""
    items = st.get("stranded", {}).get(a["sid"], [])
    return next((x for x in items if x.get("asg") == a["id"]), None) or \
        next((x for x in items if "asg" not in x and digest(x["text"]) == a["text"]), None)


def text_of(st, a, where):
    """The text of an assignment where the board still holds it (where: "stranded" or "pending"), else None."""
    x = stranded_item(st, a) if where == "stranded" else entry_of(st, a)  # ASG-16: the queue's entry that is its own
    return x["text"] if x else None


def needs(st, a, now=None):
    """ASG-7 (#695): what of an assignment needs the user, decided here once: "failed" (not delivered, and its task still
    waits aside on the session's card: neither sent again nor dropped), "stuck" (in the queue longer than STUCK: the
    session has stayed busy), else None. A task the user cleared needs nothing: the user did it."""
    now = now or time.time()
    if a["state"] in (FAILED, UNSURE) and stranded_item(st, a) is not None:
        return a["state"]  # ASG-22: "failed", or "unsure" (whether it arrived is not known)
    if a["state"] == QUEUED and now - a["at"] > STUCK and text_of(st, a, "pending") is not None:
        return "stuck"
    return None


INTERNAL = ("text", "pk", "claim", "prompt0")  # #818: an assignment's fields the page is never sent


def public(a, st=None, now=None):
    """An assignment as the page has it: without its text, the hash of it, the move in flight (its claim holds the task
    moved and its neighbours) or the prompt before it (#818: the board's own bookkeeping); with what of it needs the
    user (ASG-7)."""
    out = {k: v for k, v in a.items() if k not in INTERNAL}
    n = needs(st, a, now) if st is not None else None
    if n:  # since when: the queue's wait past STUCK, or when it failed
        out.update(needs=n, needs_at=a["at"] + STUCK if n == "stuck" else a["history"][-1][1])
    return out


def recent(st, now=None):
    """ASG-5: what the page is sent; one that needs the user however old (ASG-7)."""
    now = now or time.time()
    return [public(a, st, now) for a in st.get("assignments", [])
            if a["state"] in OPEN + (WORKING,) or now - a["history"][-1][1] < RECENT or needs(st, a, now)]


CLAIM_AGE = 300  # ASG-13: a claim from before leases (ASG-17) older than this outlived its hand-over: given back
TTL = 30  # ASG-17: a lease's time; its holder renews it every TTL / 3 while it works (a slow resume keeps it)
RUN = uuid.uuid4().hex[:12]  # ASG-17: this run of the board: its leases are its own
TYPED = {}  # ASG-15: entry id -> how its typing ended, kept until written (a failed write is recovered with it at once)


def lease(now=None):
    """ASG-17 (#718): a hold on a task in flight (a claim, a typing), kept in state.json: which run of the board holds
    it, in which process, and until when, by the wall clock and by this process's own clock (which a sleep of the
    computer does not move)."""
    return {"run": RUN, "pid": os.getpid(), "until": (now or time.time()) + TTL, "mono": time.monotonic() + TTL}


def expired(hold, at, now):
    """ASG-17: a lease no one holds any more: this board's own once its holder stopped renewing it, by its own clock (a
    sleeping laptop keeps it); another run's at once when that run's process is gone (the board was restarted), else
    once it was not renewed in time by the wall clock (another board, hung or still running). One from before leases
    (0.9.29 and older): after CLAIM_AGE."""
    if not hold:
        return now - at > CLAIM_AGE
    if hold.get("run") == RUN:
        return time.monotonic() > hold["mono"]
    if hold.get("pid") == os.getpid() or not core.alive(hold.get("pid")):
        return True
    return now > hold["until"]


def held(st, kind, key):
    """ASG-17: the lease of a claim (kind "claim", key (assignment id, token)) or a typing ("typing", (sid, entry id))
    while it is this one's: the dict that holds it, else None (given back or recovered meanwhile)."""
    if kind == "claim":
        a = next((a for a in st.get("assignments", []) if a["id"] == key[0]), None)
        return a["claim"] if _mine(a, key[1]) else None
    if kind == "transfer":  # ASG-20: a send to another agent under way
        return (st.get("outbox") or {}).get(key)
    t = (st.get("typing") or {}).get(key[0])
    return t if t and t["entry"]["id"] == key[1] else None


def renew(st, kind, key, now=None):
    """ASG-17 (inside update_state): the holder renews its lease while it works."""
    h = held(st, kind, key)
    if h:
        h["lease"] = lease(now)


def claim(st, aid, now=None, token=None):
    """ASG-10, ASG-13 (inside update_state): take an assignment that needs the user off where its task waits (its card,
    its queue), so nothing else (the queue's typing, a second click) can have it: its text, else None. The task taken
    is kept on the assignment (state.json) until release() says it went on or give_back() puts it back, so a board
    stopped in between loses nothing: recover() gives an old claim back."""
    a = next((x for x in st.get("assignments", []) if x["id"] == aid), None)
    n = a and not a.get("claim") and needs(st, a)
    if n in ("failed", "unsure"):
        lst, x = st["stranded"][a["sid"]], stranded_item(st, a)
        where = "stranded"
    elif n == "stuck":
        lst, x = st["pending"][a["sid"]], entry_of(st, a)
        where = "pending"
    else:
        return None
    i = lst.index(x)
    lst.pop(i)
    if not lst:
        st[where].pop(a["sid"], None)
    a["claim"] = {"item": x, "where": where, "i": i, "prev": lst[i - 1] if i else None, "next": lst[i] if i < len(lst) else None,
                  "at": now or time.time(), "token": token, "lease": lease(now)}
    return x["text"]


def _mine(a, token):
    """ASG-14: the claim is the one this token made (not one given back meanwhile and made again)."""
    return a and a.get("claim") and (token is None or a["claim"].get("token") == token)


def release(st, aid, token=None):
    """ASG-13: the claimed task went on: nothing to give back. An unsure one it was is let go (#822): sent again it is
    the new one's, so a prompt of that text is never taken for the old one (one proof, one hand-over); dropped, it is
    watched no more and ages out like any settled one."""
    a = next((x for x in st.get("assignments", []) if x["id"] == aid), None)
    if _mine(a, token):
        a.pop("claim", None)
        if a["state"] == UNSURE:
            step(a, "let_go", time.time())


def give_back(st, aid, token=None):
    """ASG-10, ASG-12, ASG-13: a claimed task that did not go on goes back where it was: before the entry that came after
    it, or after the one that came before it, if still there (the queue may have changed meanwhile), else at its
    place."""
    a = next((x for x in st.get("assignments", []) if x["id"] == aid), None)
    if not _mine(a, token):
        return
    c = a.pop("claim")
    lst, prev, nxt = st.setdefault(c["where"], {}).setdefault(a["sid"], []), c["prev"], c["next"]
    at = lambda y: next((k for k, x in enumerate(lst) if y is not None and (x == y or y.get("id") is None and isinstance(x, dict)
                                                                    and x.get("text") == y.get("text"))), None)  # ASG-16: by its id
    n, p = at(nxt), at(prev)
    j = n if n is not None else p + 1 if p is not None else min(c["i"], len(lst))
    lst.insert(j, c["item"])


def recover(st, now=None):
    """ASG-13: claims and typings the board was stopped in the middle of: a claim goes back where it was; a text taken
    to be typed is taken as typed (typing is a moment: it most likely went in). Returns whether anything changed."""
    now, moved = now or time.time(), False
    sending = {(t.get("claim") or {}).get("aid") for t in (st.get("outbox") or {}).values()}
    for a in st.get("assignments", []):
        c = a.get("claim")
        if c and a["id"] not in sending and expired(c.get("lease"), c["at"], now):  # ASG-17: its board gone, or its time up
            # (ASG-20: a claim whose task is being sent elsewhere is the outbox's to settle: reconcile)
            give_back(st, a["id"])
            moved = True
    for sid in list(st.get("typing") or {}):
        t = st["typing"][sid]
        eid = t["entry"]["id"]
        if eid in TYPED or expired(t.get("lease"), t["at"], now):
            done_typing(st, sid, TYPED.get(eid, True), now, eid)
            moved = True
    if st.get("typing") == {}:
        st.pop("typing")
    return moved


def outbox(st, sid, text, path, agent, meta, claim=None, now=None):
    """ASG-20 (#720, inside update_state): a send to another agent (Codex's queue, a session resumed with the text) is
    written down before it goes: to whom, the text, what its assignment will be (meta: title, src, rows, row, prompt0),
    and the claim of a moved task (aid, token, stuck). Held by a lease while it goes. Returns its id."""
    now = now or time.time()
    if claim and not _mine(next((x for x in st.get("assignments", []) if x["id"] == claim["aid"]), None), claim["token"]):
        return None  # ASG-22: the moved task is no longer this move's (recovered meanwhile): nothing is sent
    t = {"id": uuid.uuid4().hex[:12], "sid": sid, "text": text, "path": path, "agent": agent, "at": now, "lease": lease(now),
         "meta": {k: meta.get(k) for k in ("title", "src", "rows", "row", "prompt0") if meta.get(k)},
         **({"claim": claim} if claim else {})}
    st.setdefault("outbox", {})[t["id"]] = t
    return t["id"]


def unsend(st, tid):
    """ASG-20: a send that failed (nothing went): written off the outbox; a moved task's claim is its caller's to give
    back."""
    (st.get("outbox") or {}).pop(tid, None)
    if st.get("outbox") == {}:
        st.pop("outbox")


def sent_out(st, tid):
    """ASG-20 (inside the write that records its assignment): the send is done. False when the outbox no longer has it
    (reconcile settled it meanwhile): then nothing more is written."""
    if tid not in (st.get("outbox") or {}):
        return False
    unsend(st, tid)
    return True


def _let_go(st, c, now):
    """ASG-20: a moved task that reached its new session: its claim released (a stuck one's assignment cleared), as the
    move's own write does (asks._act's gone_on)."""
    a = next((x for x in st.get("assignments", []) if x["id"] == c["aid"]), None)
    if not _mine(a, c["token"]):
        return
    if c.get("stuck"):
        settle(st, a["sid"], [{"asg": a["id"]}], "cleared", now)
    release(st, a["id"], c["token"])


def reconcile(st, entry_of, now=None):
    """ASG-20 (#720): a send no one holds any more (the board stopped between the send and its record) is settled by
    the target session's log (entry_of(sid): its entry, live or closed): its text there as a prompt newer than the one
    before the send, and not taken, means it went: its assignment is recorded (sent, its prompt taken) and a moved task
    let go. None after HOLD proves nothing (a busy Codex keeps it queued; a log may be missing): ASG-22: the assignment
    is unsure and its task waits on the session's card for the user; a moved task is let go (it is on that card now).
    Nothing is sent again by itself. Returns whether anything changed."""
    now, moved = now or time.time(), False
    for tid, t in list((st.get("outbox") or {}).items()):
        if not expired(t.get("lease"), t["at"], now):
            continue
        m, c = t["meta"], t.get("claim")
        probe = {"pk": core.prompt_key(t["text"]), "prompt0": _ts(m["prompt0"]) if m.get("prompt0") else 0}
        taken = {x.get("prompt_at") for x in st.get("assignments", []) if x["sid"] == t["sid"]}
        taken.discard(None)
        went = prompt_of(probe, entry_of(t["sid"]) or {}, taken)
        if not went and now - max(t["at"], (t.get("lease") or {}).get("until", 0)) < HOLD:
            continue
        a = make(st, t["sid"], t["agent"], t["path"], t["text"], m.get("row"), now, title=m.get("title"), src=m.get("src"),
                 rows=m.get("rows") or (), prompt0=m.get("prompt0"))
        if went:
            a["prompt_at"] = went  # ASG-22: this prompt is this one's: no other transfer or assignment takes it
        else:
            step(a, "lost", now)
            st.setdefault("stranded", {}).setdefault(t["sid"], []).append(
                {"id": uuid.uuid4().hex[:12], "text": t["text"], "at": now, "asg": a["id"]})
        if c:
            _let_go(st, c, now)
        unsend(st, tid)
        moved = True
    return moved


def forget_typed(st):
    """ASG-18: how typings ended, forgotten once state.json (st, as written) holds none of them any more."""
    live = {t["entry"]["id"] for t in (st.get("typing") or {}).values()}
    for eid in [e for e in TYPED if e not in live]:
        TYPED.pop(eid, None)


def reserve(st, sid, text, now=None):
    """ASG-13 (inside update_state): a queued text taken off the queue to be typed now, so no move can take it while it
    is typed: its entry's id when it was still queued (ASG-17: the typing's key), else None. done_typing() says how it
    went."""
    normalize(st)
    q = st.get("pending", {}).get(sid) or []
    e = next((x for x in q if x["text"] == text), None)  # ASG-16: the first entry of that text, with its assignment
    if e is None or sid in (st.get("typing") or {}):  # ASG-14: one at a time: none is written over
        return None
    q.remove(e)
    if not q:
        st["pending"].pop(sid, None)
    st.setdefault("typing", {})[sid] = {"entry": e, "text": text, "at": now or time.time(), "lease": lease(now),
                                        **({"asg": e["asg"]} if e.get("asg") else {})}
    return e["id"]


def done_typing(st, sid, ok, now=None, eid=None):
    """ASG-13, ASG-15: the text reserved was typed (its own assignment settled), or it was not (back at the queue's
    head, once: the same text queued again meanwhile is there already). ASG-17: only the typing of that entry (eid): one
    recovered meanwhile and another reserved since is not this one's. ASG-18: TYPED is not touched here (this may be a
    try on a copy, or a write that fails): it is forgotten once written (forget_typed)."""
    t = (st.get("typing") or {}).get(sid)
    if not t or (eid and t["entry"]["id"] != eid):
        return
    st["typing"].pop(sid)
    if not st["typing"]:
        st.pop("typing")
    e = t.get("entry") or entry(t["text"], t.get("asg"))
    if ok:
        settle(st, sid, [e], "typed", now)  # ASG-16: its own assignment alone
    else:  # the same entry back at the queue's head (ASG-16: a hand-over made meanwhile has an entry of its own)
        q = st.setdefault("pending", {}).setdefault(sid, [])
        if not any(x["id"] == e["id"] for x in q):
            q.insert(0, e)