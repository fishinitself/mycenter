"""Whose turn it is, decided once for every source (rules.md: M-4..M-6, Conversations CONV-1..CONV-3; gap G11).

A source gives facts: a conversation is {messages: [{who, text, mine, bot, when, to_me, to_others}], resolved, closed,
concerns}; to_me / to_others: the word mentions me / mentions others and not me (each source knows its own mention
syntax); closed: the issue is done; concerns: False when the issue is not mine to answer (CONV-4). This module gives
the verdict. Sources move here one at a time."""
import re

# a short reply made only of these words closes a conversation (CONV-2), unless the user sets ack_patterns
ACK_WORDS = ("thanks", "thank you", "thx", "ty", "ok", "okay", "lgtm", "done", "спасибо", "ок", "ага", "понял", "поняла",
             "принято")
ACK_MAX_WORDS = 4
THANKS = ("thanks", "thank you", "thx", "спасибо", "благодарю")  # a reply that starts with these is an ack at any length,
ACK_BUT = ("but", "please", "also", "но", "однако", "пожалуйста", "ещё", "еще")  # unless it asks or adds a request
GREETINGS = ("dear", "hi", "hello", "hey", "all", "everyone", "team", "привет", "добрый день", "коллеги", "всем")
MENTION_ANY = re.compile(r"\[~[^\]]*\]|(?<![\w@.-])@[\w.-]+")  # a mention of anyone: Jira's [~name], or @login


def _rx(patterns, flags=re.I | re.S):
    return [p if hasattr(p, "search") else re.compile(p, flags) for p in patterns or []]


class Rules:
    """What closes a conversation (ack), what asks (ask: None = every word asks) and who is a bot."""

    def __init__(self, ack=None, ask=None, bots=None):
        self.ack = _rx(ack) if ack else None  # None: the default words
        self.ask = _rx(ask) if ask else None
        self.bots = _rx(bots, re.I)

    @classmethod
    def of(cls, section):
        """From a settings section: ack_patterns, ask_patterns, bot_patterns (the user's lists replace the defaults)."""
        s = section or {}
        return cls(s.get("ack_patterns"), s.get("ask_patterns"), s.get("bot_patterns"))

    def is_ack(self, text):
        t = (text or "").strip()
        if self.ack is not None:
            return any(r.search(t) for r in self.ack)
        if "?" in t:
            return False  # a question is not an ack
        words = re.sub(r"[^\w\s]", " ", MENTION_ANY.sub(" ", t).lower()).split()  # mentions and greetings do not count
        while words:
            g = next((x for x in GREETINGS if words[:len(x.split())] == x.split()), None)
            if not g:
                break
            words = words[len(g.split()):]
        if "👍" in t and not words:
            return True
        lead = next((x for x in THANKS if words[:len(x.split())] == x.split()), None)
        if lead and not any(w in ACK_BUT for w in words) and not self._asks_someone(t):
            return True
        rest = " ".join(words)
        for w in sorted(ACK_WORDS, key=len, reverse=True):
            rest = re.sub(r"(?<!\w)" + re.escape(w) + r"(?!\w)", " ", rest)
        return bool(words) and len(words) <= ACK_MAX_WORDS and not rest.split()

    def _asks_someone(self, t):
        """#840: after a mention (@me, @login, [~name]) come words that are not themselves an ack: "Thanks! @me rerun CI"
        asks me, "@bob thanks for the fix" does not."""
        for m in MENTION_ANY.finditer(t):
            after = t[m.end():].strip(" \t\n,.:;!—-")
            if re.search(r"\w", MENTION_ANY.sub(" ", after)) and not self.is_ack(after):
                return True
        return False

    def asks(self, text):
        return self.ask is None or any(r.search(text or "") for r in self.ask)

    def is_bot(self, who):
        return any(r.search(who or "") for r in self.bots)


def mentions(text, me):
    """The text names me (@login)."""
    return bool(me) and re.search(r"(?<![\w@.-])@" + re.escape(me) + r"(?![\w-])", text or "", re.I) is not None


def involves(conv, me):
    """I took part in the conversation, or someone mentioned me after my last word (rules.md PR-7)."""
    said = conv.get("messages") or []
    mine = max((i for i, m in enumerate(said) if m.get("mine")), default=-1)
    return mine >= 0 or any(mentions(m.get("text"), me) for m in said[mine + 1:])


def waits(conv, rules):
    """None, or why the conversation waits for me: {code, who (the last word's author), people (everyone who wrote
    after my last word), words (the author of each word after mine), text, when}."""
    if conv.get("resolved"):
        return None  # CONV-2
    said = [m for m in conv.get("messages") or [] if m.get("mine") or not (m.get("bot") or rules.is_bot(m.get("who")))]  # CONV-3
    if not said:
        return None
    last = said[-1]
    to_me = bool(last.get("to_me"))
    if last.get("mine") or (last.get("to_others") and not to_me):
        return None  # CONV-1, CONV-6
    if not to_me and (conv.get("closed") or conv.get("concerns") is False):
        return None  # CONV-7, CONV-4: then only a word to me waits
    if rules.is_ack(last.get("text")) or not (to_me or rules.asks(last.get("text"))):
        return None  # CONV-2, CONV-5
    mine = max((i for i, m in enumerate(said) if m.get("mine")), default=-1)
    words = [m.get("who") for m in said[mine + 1:]]
    return {"code": "unanswered", "who": last.get("who"), "people": list(dict.fromkeys(words)), "words": words,
            "text": last.get("text") or "", "when": last.get("when")}


def for_me(conv):
    """The words since my last one that are for me: not a bot's (CONV-3), not to others only (CONV-6); to me, or the
    conversation concerns me (CONV-4) and is not closed (CONV-7). A conversation with some and no wait is "for
    information"."""
    said = conv.get("messages") or []
    mine = max((i for i, m in enumerate(said) if m.get("mine")), default=-1)
    concerns, closed = conv.get("concerns") is not False, bool(conv.get("closed"))
    return [m for m in said[mine + 1:] if not m.get("bot") and not (m.get("to_others") and not m.get("to_me"))
            and (m.get("to_me") or (concerns and not closed))]


# ---------------------------------------------------------------- pull requests (rules.md PR-1..PR-7)

PR_ORDER = ["me", "incomplete", "checks", "review", "ready"]  # my pull request: the first column with a reason wins


def my_pr(pr, me):
    """-> (category, reasons); reasons are {code, ...} the page words. What blocks the merge comes from the platform
    (its merge checks: approvals, required builds, quality gates, ...); threads, summaries and drafts from the board."""
    reasons = {k: [] for k in PR_ORDER}
    rs = [r for r in pr["reviewers"] if r["login"] != me]
    known = pr.get("can_merge") is not None
    blockers = pr.get("blockers") or []
    kinds = {b["kind"] for b in blockers}
    if known:
        for b in blockers:
            if b["kind"] in ("changes", "tasks", "conflict"):
                continue  # worded below from the PR itself
            code = {"checks": "ci_failed" if pr["src"] in ("GH", "GL", "GT") else "merge_check", "checks_running": "ci_running",
                    "approvals": "merge_check" if pr["src"] == "BB" else "need_approvals",
                    "behind": "behind", "other": "merge_check" if pr["src"] == "BB" else "blocked"}[b["kind"]]
            if pr["src"] == "BB" and b["kind"] == "checks" and pr["checks"] == "pending":
                code = "ci_running"
            r = {"code": code}
            if b.get("who"):
                r["who"] = b["who"]
            if code == "merge_check":
                r["text"] = b.get("text") or ""
            reasons["checks" if code == "ci_running" else "review" if b["kind"] == "approvals" else "me"].append(r)
    if pr["checks"] == "failed" and "checks" not in kinds:
        reasons["me"].append({"code": "ci_failed"})  # rules.md PR-6: any red check, required for the merge or not
    if pr["conflict"] or "conflict" in kinds:
        reasons["me"].append({"code": "conflict"})
    changes_now = [r["name"] for r in rs if r["state"] == "changes" and r["at_head"]]
    if changes_now:
        reasons["me"].append({"code": "changes", "who": changes_now})
    summaries = [t for t in pr["threads"] if t.get("summary")]
    if summaries:
        reasons["me"].append({"code": "summary", "who": sorted({t["who"] for t in summaries}), "verdict": summaries[0]["summary"]})
    waiting_threads = [t for t in pr["threads"] if not t["mine"] and not t.get("summary")]
    ok_now = {r["login"]: r["name"] for r in rs if r["state"] == "approved" and r["at_head"]}
    if waiting_threads and all(t["who"] in ok_now for t in waiting_threads):  # PR-11 (#433): they answered and approved
        reasons["me"].append({"code": "replied_ok", "n": len(waiting_threads), "who": sorted({ok_now[t["who"]] for t in waiting_threads})})
    elif waiting_threads:
        reasons["me"].append({"code": "threads", "n": len(waiting_threads), "who": sorted({t["who"] for t in waiting_threads})})
    if pr["tasks"]:
        reasons["me"].append({"code": "tasks", "n": pr["tasks"]})
    if pr["draft"]:
        reasons["incomplete"].append({"code": "draft"})
    if not rs:
        reasons["incomplete"].append({"code": "no_reviewers"})
    if not known and pr["checks"] == "pending":
        reasons["checks"].append({"code": "ci_running"})
    approved = [r["name"] for r in rs if r["state"] == "approved"]
    stale = [r["name"] for r in rs if r["state"] == "changes" and not r["at_head"]]
    idle = [r["name"] for r in rs if r["state"] == "none"]
    if stale:
        reasons["review"].append({"code": "rereview", "who": stale})
    if known:
        mergeable = pr["can_merge"] and not changes_now and not stale and pr["checks"] != "failed"
    else:
        blocked = pr["decision"] == "REVIEW_REQUIRED" or (pr["decision"] is None and pr["src"] == "GH" and not approved and rs)
        mergeable = approved and not changes_now and not stale and not blocked and pr["checks"] != "failed"
    if mergeable:
        reasons["ready"].append({"code": "approved", "who": approved} if approved else {"code": "can_merge"})
    elif rs:
        if idle or not approved:
            reasons["review"].append({"code": "waiting", "who": idle or [r["name"] for r in rs if r["state"] != "approved"]})
        if approved:
            reasons["review"].append({"code": "approved", "who": approved})
    cat = next((k for k in PR_ORDER if reasons[k]), "review")
    if cat == "me":  # PR-10: what comes after my part (checks, the reviewers' approval) is marked "then"
        for k in PR_ORDER[1:]:
            for r in reasons[k]:
                r["then"] = True
    return cat, [r for k in PR_ORDER for r in reasons[k]]


def review(pr, me, bots=()):
    """-> (category, reasons) of a pull request I review; bots: who is not a person (the pull requests' bot_patterns)."""
    mine = next((r for r in pr["reviewers"] if r["login"] == me), None)
    talk = [t for t in pr.get("threads") or [] if not t["mine"] and not t.get("summary")]
    if talk:  # rules.md PR-7: a conversation I am in, or a mention of me, waits for my answer, whatever my review says
        return "me", [{"code": "threads", "n": len(talk), "who": sorted({t["who"] for t in talk})}]
    reasons = []
    if mine and mine["state"] == "approved" and mine["at_head"]:
        return "done", [{"code": "you_approved"}]
    if mine and mine["state"] == "approved":
        reasons.append({"code": "approval_stale"})
    elif mine and mine["state"] == "changes":
        reasons.append({"code": "you_changes_pushed" if not mine["at_head"] else "you_changes"})
    elif me in (pr.get("commented") or []) or pr.get("i_said"):  # PR-9: I wrote in it, with no review: not "not looked"
        reasons.append({"code": "you_commented"})
    else:
        reasons.append({"code": "not_looked"})
    others_ok = [r["name"] for r in pr["reviewers"] if r["login"] != me and r["state"] == "approved"]
    # enough approvals by the platform's own rules: no approval among what blocks the merge, and someone approved
    enough = bool(others_ok) and pr.get("can_merge") is not None and not any(b["kind"] == "approvals" for b in pr.get("blockers") or [])
    if enough:
        reasons.append({"code": "enough_approvals", "who": others_ok})
    if pr["checks"] == "failed":
        reasons.append({"code": "ci_failed"})
    if pr["conflict"]:
        reasons.append({"code": "conflict"})
    if not mine or mine["state"] == "none":  # RAD-2: not mine to take when someone else reviews it, or a team is asked, not me
        others = [{"who": r["name"], "state": r["state"]} for r in pr["reviewers"]
                  if r["login"] not in (me, pr.get("author")) and r["state"] in ("approved", "changes")
                  and not any(b.search(r["login"] or "") for b in bots)]
        # RAD-2: a reviewer who has written in it (a comment, a review summary) is on it too, approval or not
        names, on = {r["login"]: r["name"] for r in pr["reviewers"]}, {o["who"] for o in others}
        others += [{"who": names.get(x, x), "state": "commented"} for x in pr.get("commented") or []
                   if x not in (me, pr.get("author")) and names.get(x, x) not in on and not any(b.search(x or "") for b in bots)]
        if others:
            reasons.append({"code": "others_review", "who": [o["who"] for o in others], "states": others})
        elif not mine:
            reasons.append({"code": "team_request"})
    if mine and mine["state"] == "changes" and mine["at_head"]:
        cat = "waiting_author"
    elif mine and mine["state"] == "changes":
        cat = "me"  # RAD-2 review_again: the author pushed after my changes requested: my look again, approvals or not
    elif enough:
        cat = "team"
    elif any(b.search(pr["author"] or "") for b in bots):
        cat = "bot"
    else:
        cat = "me"
    return cat, reasons


# verdicts that are only information: such an object stays where its turn puts it even when a live session works on
# it (M-1); anything else is carried by that session's card. The user's rules decide over it (the page: attn me / hide)
INFO = frozenset({"fyi", "robot", "noise"})


def carried(verdict, flagged=False):
    """A live session that works on the object shows it in its card: unless the object is only information (M-1)."""
    return bool(flagged) or verdict not in INFO


def attn_of(item):
    """What the user's attention rule does with the item: "me", "fyi", "hide", or None (no rule matched)."""
    return (item.get("attn") or {}).get("action")


def carries(item):
    """The object goes into the card of a live session that works on it (M-1): unless it is only information (the
    item's "carry", see carried). The user's rule decides over that: "me" carries it, "hide" and "fyi" do not."""
    a = attn_of(item)
    return a == "me" or (bool(item.get("carry")) and a not in ("hide", "fyi"))


def card_of(item, carry=True):
    """The live session whose card shows the object, or None: the first of its sessions (best first, W-1) that is live
    and not quiet (M-11), when the object is carried there; a quiet one ahead of it does not take the object back to
    its own turn (M-3, #494). A pull request is carried by any live session that works on it (carry=True)."""
    s = next((x for x in item.get("sessions") or [] if x.get("live") and not x.get("quiet")), None)
    return s["sid"] if carry and s else None


def needs_me(item, board_says):
    """The object waits for me (a tile on the page): the user's rule decides; without one, the board's own decision
    for its kind (board_says: my PR of category "me", an unread mail of group "me", an urgent feed item)."""
    a = attn_of(item)
    return a == "me" or (bool(board_says) and not a)
