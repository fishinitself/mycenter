"""CFG-25: what a change would do on the board, before it is written: the Radar worked out twice from what the sources
read last, under the saved config and under the draft, and the difference in the user's terms (these rows leave, these
come); Tasks groups that change, as they would show now. Nothing is saved: not the config, not the strip's memory, and
no model check is queued for a row the draft brings."""
import copy, time

from mycenter.board import radar
from mycenter.settings import config, confgate

SAMPLE = 8
# the parts the sources read with: a change to them shows in full only after the next read (their queries, who is me)
READ_BY_SOURCES = set(config.SOURCE_KINDS) | {"prs", "mail", "calendar", "lists", "questions", "issues"}


def _label(e):
    o = e.get("obj") or {}
    if e.get("kind") in ("pr", "review"):
        return f"{o.get('repo', '')}#{o.get('id', '')} {o.get('title') or ''}".strip()
    if e.get("kind") == "mail":
        return f"{o.get('subject') or '—'} ({o.get('from') or ''})"
    return " ".join(x for x in (o.get("key"), o.get("title") or o.get("subject")) if x) or e.get("ref", "")


def _row(e):
    return {"ref": e["ref"], "action": e.get("action") or radar.action_of(e.get("kind")), "title": _label(e)}


def _strip(cfg, dismissed, later, now, journal):
    with config.drafted(cfg):
        r = radar.compute(dismissed, later, now, copy.deepcopy(journal))
    return {e["ref"]: e for e in r["top"]}


def _groups(cfg):
    return [g for g in (cfg.get("picker") or []) if isinstance(g, dict)]


def board_diff(patch=None, who="claude", whole=None):
    """{radar: {leave, come, stay}, tasks: [{title, count, sample} or {title, error}, {title, gone: true}], needs_read:
    [parts], problems: [the draft's new problems]}. whole: the whole config Settings would save, instead of a patch."""
    from mycenter.sessions import actions
    from mycenter.sources import tasks
    draft, problems = confgate.drafted_whole(whole) if whole is not None else confgate.drafted(patch, who)
    saved = {**copy.deepcopy(config.DEFAULTS), **confgate.convert(config.user_config())}  # as the draft: both as the board reads them
    st = actions.load_state()
    dismissed, later, now = st.get("dismissed") or {}, st.get("later") or {}, time.time()
    with radar._jlock:
        journal = radar.load_journal()
    before = _strip(saved, dismissed, later, now, journal)
    after = _strip(draft, dismissed, later, now, journal)
    leave, come = [before[k] for k in before if k not in after], [after[k] for k in after if k not in before]
    out = {"radar": {"leave": [_row(e) for e in leave[:SAMPLE]], "come": [_row(e) for e in come[:SAMPLE]],
                     "n_leave": len(leave), "n_come": len(come), "stay": len(set(before) & set(after))},
           "tasks": [], "problems": problems,
           "needs_read": sorted(k for k in READ_BY_SOURCES if saved.get(k) != draft.get(k))}
    old = _groups(saved)
    for g in _groups(draft):
        if g in old:
            continue
        title = g.get("title") or g.get("jql") or g.get("source") or "group"
        try:
            p = tasks.preview(g)
            out["tasks"].append({"title": p.get("title") or title, "count": p["count"], "sample": [f"{i['key']} {i['summary']}" for i in p["issues"]]})
        except Exception as e:
            out["tasks"].append({"title": title, "error": config.err_text(e)[:200]})
    new = _groups(draft)
    out["tasks"] += [{"title": g.get("title") or g.get("jql") or "group", "gone": True} for g in old if g not in new]
    return out
