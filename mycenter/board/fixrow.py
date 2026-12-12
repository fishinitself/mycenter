"""CFG-26: a setting fixed from the row that shows the problem. For a row of the Radar the board proposes the rules
that would keep such rows off it ("hide") or always on it ("me"): by its author, by where it is, by both; for a mail,
its sender as a robot's (MAIL-6: there are no mail rules). Each with what it would do on the board (CFG-25). Applying
one is a change of its own in the history, undone as any other (CFG-20)."""
import re

from mycenter.board import preview
from mycenter.rules import attention
from mycenter.settings import config, confgate


def _exact(v):
    return "^" + re.escape(v) + "$"


def _item(source, iid):
    """The row's object as its source keeps it now, or None."""
    from mycenter.sources import feed, mail, prs
    if source == "prs":
        snap = prs.snapshot()
        return next((p for p in snap["mine"] + snap["reviews"] if p.get("key") == iid), None)
    if source == "mail":
        return next((m for m in mail.snapshot()["items"] if m.get("id") == iid), None)
    f = next((f for f in feed.feeds() if f.name == source and f.generic), None)
    return next((it for it in f.snapshot().get("items") or [] if it.get("id") == iid), None) if f else None


def _candidates(source, it, action):
    """[(label, patch)]: label {by, in}: the rule's conditions as the page names them."""
    if source == "mail":
        addr = (it.get("addr") or "").strip().lower()
        if action != "hide" or not addr:
            return []
        return [({"sender": addr}, rule_patch("mail", {"who": addr}, "hide"))]
    view = attention._views.get(source)
    if not view:
        return []
    v = view(it)
    who, where = str(v.get("who") or "").strip(), str(v.get("where") or "").strip(" /")
    conds = [c for c in ({"who": who}, {"where": where}, {"who": who, "where": where}) if all(c.values())]
    if len(conds) == 3 and conds[0] == conds[2]:
        conds = conds[:2]
    return [({"by": c.get("who"), "in": c.get("where")}, rule_patch(source, c, action)) for c in conds]


def view_of(source, it):
    """{who, where} of a row's object as the rules see it (a mail: its sender as who)."""
    if source == "mail":
        return {"who": (it.get("addr") or "").strip().lower(), "where": ""}
    view = attention._views.get(source)
    v = view(it) if view else {}
    return {"who": str(v.get("who") or "").strip(), "where": str(v.get("where") or "").strip(" /")}


def rule_patch(source, cond, action, note="made from a row of the Radar"):
    """The patch that puts first, before the rules saved now, a rule for rows of source matching cond {who, where}
    exactly; a mail's sender becomes a robot's (MAIL-6)."""
    if source == "mail":
        from mycenter.sources import mail
        have = list((config.get().get("mail") or {}).get("robot_patterns") or mail.DEFAULT_ROBOTS)
        return {"mail": {"robot_patterns": have + [re.escape(cond["who"])]}}
    rule = {"source": source, **{k: _exact(x) for k, x in cond.items() if x}, "action": action, "note": note}
    return {"attention": {"rules": [rule] + attention.rules()}}


def candidates(source, iid, action):
    """{candidates: [{label, patch, effect: {n_leave, n_come, leave, come}}]} or {error}."""
    if action not in ("hide", "me"):
        return {"error": "action is hide or me"}
    it = _item(source, iid)
    if it is None:
        return {"error": "the row is not in its source any more"}
    out = []
    for label, patch in _candidates(source, it, action):
        r = preview.board_diff(patch, who="board")["radar"]
        out.append({"label": label, "patch": patch,
                    "effect": {k: r[k] for k in ("n_leave", "n_come", "leave", "come")}})
    return {"candidates": out}


def apply(patch, why):
    """Write a proposed rule: a change of its own in the history ({id} to undo it)."""
    from mycenter.sources import feed
    try:
        r = confgate.patch(patch, why or "a rule made from a row of the Radar", who="board")
    except (confgate.Refused, confgate.Conflict) as e:
        return {"error": str(e)}
    feed.refresh_all()
    return {"id": r.get("id"), "version": r.get("version")}
