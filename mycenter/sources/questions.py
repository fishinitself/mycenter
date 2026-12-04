"""Jira news's rule: whether an issue waits for my answer, like a PR that waits for me. The "Jira" list
(lists.jira_preset) reads the issues with one JQL search and gives each this verdict (_evaluate); its settings
(sources, ask_patterns, bot_patterns, skip_done) are the list's "jira_rules", where an older "questions" section goes.

An issue waits for me when the last word in it is not mine and it is relevant to me (a comment that mentions me, a
new comment on an issue assigned to me or reported by me, or the issue newly assigned to me), and the latest comment
asks something (ask_patterns: a question mark, "please", "could you", ...); otherwise it is "for information". In done
issues only comments addressed to me count; comments addressed only to someone else are skipped. The ask patterns are
also what Slack, Linear and the lists take as a question unless they have their own (ask_patterns()).
"""
import re, urllib.parse

from ..rules import turn
from ..services import connections

_me = {}       # inst url -> my login

DEFAULT_BOTS = [r"\bbot\b", r"automation"]
# a comment "asks" me when it has a question or a request; otherwise it is for information
DEFAULT_ASK = [r"\?", r"\bplease\b", r"\bpls\b", r"\b(could|can|would|will) you\b", r"\btake a look\b", r"\bany updates?\b",
               r"\blet me know\b", r"\bneed (you|your)\b", r"пожалуйста", r"\bпрошу\b", r"посмотри", r"подскаж", r"\bнужн[оа]\b.*\bтеб",
               r"\bможешь\b|\bсможешь\b|\bможете\b", r"\bответь", r"\bуточни",
               r"\btolong\b", r"\bmohon\b", r"\bbisa(kah)? (kamu|anda|tolong|dicek|dilihat)\b", r"\bgimana\b|\bbagaimana\b",
               r"παρακαλώ", r"μπορείς|μπορείτε", r"ρίξε μια ματιά|ρίξτε μια ματιά", r"\bπες μου\b|\bπείτε μου\b", r"[α-ωάέήίόύώϊϋΐΰ][;\u037e]"]  # the Greek question mark is ";" right after a Greek word


def jira_rules():
    """The Jira news settings: the "Jira" list's jira_rules (an older "questions" section is read as that list)."""
    from . import lists
    jl = next((x for x in lists.lists() if x.get("preset") == "jira"), None)
    return (jl or {}).get("jira_rules") or {}


def ask_patterns(*own):
    """What counts as a question (rules.md CONV-8): the first set of own (a source's or a list's ask_patterns), else the
    Jira list's, else the defaults. An empty list switches them off: then every word asks."""
    for p in own + (jira_rules().get("ask_patterns"),):
        if p is not None:
            return p
    return DEFAULT_ASK


def _myself(inst):
    if inst["url"] not in _me:
        _me[inst["url"]] = connections.jira.user_id(connections.jira.get(inst, "/rest/api/2/myself"))
    return _me[inst["url"]]


MARKUP = [(re.compile(r"\[~accountid:[\w:\-]+\]"), "@…"), (re.compile(r"\[~([\w.\-]+)\]"), r"@\1"), (re.compile(r"\{\{(.*?)\}\}"), r"\1"), (re.compile(r"![^!\s]+!"), ""), (re.compile(r"\{(?:code|noformat|quote|panel)[^}]*\}"), ""),
          (re.compile(r"\[([^|\]]+)\|[^\]]+\]"), r"\1"), (re.compile(r"[*_]{1,2}(\S[^*_\n]*?)[*_]{1,2}"), r"\1"),
          (re.compile(r"\s+"), " ")]


_names = {}  # (instance url, accountId) -> display name


def named_mentions(inst, text):
    """Jira Cloud writes a mention as [~accountid:ID]: put the person's name in its place (asked once per person)."""
    def one(m):
        k = (inst["url"], m[1])
        if k not in _names:
            try:
                _names[k] = connections.jira.get(inst, "/rest/api/2/user?" + urllib.parse.urlencode({"accountId": m[1]})).get("displayName") or ""
            except Exception:
                _names[k] = ""
        return "@" + _names[k] if _names[k] else m[0]
    return re.sub(r"\[~accountid:([\w:\-]+)\]", one, text or "")


def plain(text):
    t = text or ""
    for rx, rep in MARKUP:
        t = rx.sub(rep, t)
    return t.strip()


def _evaluate(inst, issue, me, srcs, ask, bots, done=False):
    """-> None (nothing for me) or {category, who, pings, last, reasons, assigned_only}."""
    d = connections.jira.get(inst, f"/rest/api/2/issue/{issue['key']}?fields=comment&expand=changelog")
    comments = (d.get("fields") or {}).get("comment", {}).get("comments") or []
    f = issue["fields"]
    uid = connections.jira.user_id
    assignee, reporter = uid(f.get("assignee")), uid(f.get("reporter"))
    def is_bot(author):
        a = author if isinstance(author, dict) else {"name": author}
        return any(b.search(a.get("name") or "") or b.search(a.get("displayName") or "") for b in bots)
    mine_ts = [c["created"] for c in comments if uid(c.get("author")) == me]
    my_last = max(mine_ts) if mine_ts else ""
    mention = connections.jira.mention(inst, me)
    said = []  # the facts of the conversation (rules.md CONV-1..CONV-7); turn.waits decides
    for c in comments:
        body, a = c.get("body") or "", c.get("author") or {}
        said.append({"who": uid(a), "text": plain(named_mentions(inst, body)), "mine": uid(a) == me, "bot": is_bot(a),
                     "when": c["created"], "to_me": srcs.get("mentions", True) and mention in body,
                     "to_others": mention not in body and bool(re.search(r"\[~(?:accountid:)?[\w.:\-]+\]", body)), "c": c})
    concerns = (srcs.get("assigned", True) and assignee == me) or (srcs.get("reported", True) and reporter == me) \
        or any(m["mine"] for m in said)  # CONV-4: also when I took part
    conv = {"messages": said, "closed": done, "concerns": concerns}
    waits = turn.waits(conv, turn.Rules(ask=ask, bots=bots))
    relevant = [m["c"] for m in turn.for_me(conv)]  # what concerns me since my last word: "for information" at least
    assigned_by = None
    if srcs.get("assignments", True) and assignee == me and not done:
        for h in reversed((d.get("changelog") or {}).get("histories") or []):
            if any(i.get("field") == "assignee" and i.get("to") == me for i in h.get("items") or []):
                by = uid(h.get("author"))
                if by and by != me and not is_bot(h.get("author") or {}) and h["created"] > my_last:
                    assigned_by = {"who": by, "name": (h.get("author") or {}).get("displayName") or by, "when": h["created"]}
                break
    last_any = comments[-1] if comments else None
    if last_any and uid(last_any.get("author")) == me and not assigned_by:
        return None  # I spoke last
    if not relevant and not assigned_by:
        return None
    reasons = []
    if relevant:
        last = relevant[-1]
        text = plain(named_mentions(inst, last.get("body")))
        names = list(dict.fromkeys((c.get("author") or {}).get("displayName") or uid(c.get("author")) for c in relevant))
        reasons.append({"code": "q_comment", "who": names, "n": len(relevant)})
        hit = next((r.pattern for r in ask if r.search(text)), None)
        cat = "me" if waits or assigned_by else "fyi"
        last_out = {"who": (last.get("author") or {}).get("displayName") or uid(last.get("author")),
                    "when": last["created"], "text": text[:600], "id": last["id"]}
    else:
        cat, last_out, hit = "me", None, None
    if assigned_by:
        reasons.insert(0, {"code": "q_assigned", "who": [assigned_by["name"]]})
    def why_relevant(c):
        body = c.get("body") or ""
        return [w for w, ok in (("mentions me", mention in body), ("assigned to me", assignee == me), ("reported by me", reporter == me)) if ok]
    why = {"done_issue": done, "comments_after_my_last": len(relevant),
           "relevant_because": why_relevant(relevant[-1]) if relevant else [],
           "assigned_to_me_by": assigned_by["name"] if assigned_by else None,
           "asks_pattern": hit, "category_rule": "waits for me by rules.md CONV-1..CONV-7 (the last word asks or mentions me, in an "
                                                 "issue that concerns me) or when the issue was assigned to me; otherwise for information"}
    # RAD-2 task_new: it waits only because it came to me (no word waits): opening it is its action (RAD-8)
    return {"category": cat, "reasons": reasons, "last": last_out, "pings": len(relevant), "why": why, "assigned_only": bool(assigned_by and not waits),
            "since": (relevant[0]["created"] if relevant else assigned_by["when"])}
