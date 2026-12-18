"""Claude writes a list's queries: from what the user wants to watch, in their words, one query per connected source.

Two rounds of `claude -p` with no tools: Claude writes the queries; the board runs each one (as "Check" does, lists.preview)
and shows Claude the counts, the first titles and the errors; Claude fixes what found nothing, far too much or failed. The
page fills the empty fields with the result (nothing is saved)."""
import json, re, subprocess, threading, time, uuid

from ..settings import config as cfgmod
from ..services import connections, modelgate
from . import lists

TIMEOUT = 150
LANG_NAME = {"en": "English", "ru": "Russian", "id": "Indonesian", "el": "Greek"}
SYNTAX = {
    "jira": "JQL. Words go in text ~ \"...\" (or summary ~ for titles); combine with AND/OR; restrict to a project (project in (...)) "
            "only when the request names one or its key prefix is obvious; add ORDER BY updated DESC; no date limit unless asked.",
    "github": "GitHub issue and pull request search, as in the search box: words or \"exact phrases\", qualifiers such as org:, "
              "repo:, is:issue, is:pr, is:open, label:, in:title,body.",
    "slack": "Slack search, as in the search box: words or \"exact phrases\", in:#channel, from:@person, during:, after:.",
    "linear": "Plain words: Linear's text search over the issues (no qualifiers).",
    "gitlab": "GitLab's own API filters as a query string: project=group/name or group=group (none: every project), "
              "type=merge_requests for merge requests (else issues), labels=a,b, search=words, state=opened (the default), "
              "assignee_username=, author_username=, reviewer_username=, target_branch=, joined with &.",
}
_jobs: dict = {}
_lock = threading.Lock()


def connected():
    """The sources a list can search, as Claude needs to know them: Jira instances, GitHub, Slack and Linear workspaces."""
    out = {}
    jira = cfgmod.sources("jira")
    if jira:
        out["jira"] = [j.get("url") for j in jira if j.get("url")]
    if connections.github.cli():
        out["github"] = True
    try:
        from . import slack
        if slack.workspaces():
            out["slack"] = [w.get("name") or "Slack" for w in slack.workspaces()]
    except Exception:
        pass
    try:
        from . import linear
        if linear.workspaces():
            out["linear"] = True
    except Exception:
        pass
    if cfgmod.sources("gitlab"):
        out["gitlab"] = [connections.gitlab.base(c) for c in cfgmod.sources("gitlab")]
    return out


def _ask(text, model):
    # no settings sources: none of the user's CLAUDE.md, memory or plugins is needed to write queries (and it costs ~10x less)
    helper = connections.shared_helper()  # CX-13: the helper setting's; a list's description holds no Teams text
    answer, cost = modelgate.call(helper.ask, text, model, TIMEOUT, own_settings=False, purpose="lists", gate=helper.name)
    m = re.search(r"\{.*\}", answer, re.S)  # the answer is JSON, maybe inside a code fence
    if not m:
        raise RuntimeError("the answer is not JSON")
    return json.loads(m.group(0)), cost


def prompt(want, srcs, ctx, lang):
    lines = []
    for s in srcs:
        rule = SYNTAX[s]
        extra = {"jira": f" Instances: {', '.join(ctx['connected'].get('jira') or [])}. The same query runs on every instance: a "
                         "project or field one of them does not have makes it fail there, so name projects only when asked.",
                 "slack": f" Workspaces: {', '.join(ctx['connected'].get('slack') or [])}."}.get(s, "")
        lines.append(f"- {s}: {rule}{extra}")
    return (
        "You write the search queries of a \"list\" on the user's personal work board: the board runs each query in its source "
        "and shows what it finds.\n"
        f"What the user wants to watch, in their words:\n<<<\n{want}\n>>>\n\n"
        f"Write one query for each of these sources, in that source's own syntax:\n" + "\n".join(lines) + "\n\n"
        "What the board knows about the user's work (use it only where it helps the request):\n"
        f"- issue key prefixes they work with: {', '.join(ctx.get('prefixes') or []) or 'unknown'}\n"
        f"- GitHub repositories they work in: {', '.join(ctx.get('repos') or []) or 'unknown'}\n\n"
        "Aim at what the request means, not at every word in it: a query that finds a few dozen relevant items is better than "
        "one that finds hundreds of loose matches or none. Leave a source out when the request has nothing to do with it.\n"
        "Answer with JSON only, no prose: {\"title\": \"a short name for the list\", \"queries\": {\"<source>\": \"<query>\"}, "
        f"\"why\": {{\"<source>\": \"one line: what the query looks for\"}}}}. Write title and why in {LANG_NAME.get(lang, 'English')}.")


def refine(first, found, lang):
    seen = []
    for s, q in first.get("queries", {}).items():
        r = found.get(s) or {}
        if "error" in r:
            seen.append(f"- {s}: {q}\n  ERROR: {r['error']}")
        else:
            n = r.get("count", 0)
            seen.append(f"- {s}: {q}\n  found {n}{'+' if n >= 50 else ''}" + "".join(f"\n    · {x}" for x in r.get("titles") or []))
    return ("Here are the queries you wrote and what each one finds now (at most 50 are counted; the first titles below):\n"
            + "\n".join(seen) + "\n\n"
            "Fix a query that fails, that finds nothing although the source surely has such items, or whose titles show it "
            "catches unrelated things or far too many (50+). Keep a query that looks right exactly as it is. You may drop a "
            "source whose query cannot work. Answer with the same JSON only: {\"title\", \"queries\", \"why\"}, title and why "
            f"in {LANG_NAME.get(lang, 'English')}.")


def _clean(ans, srcs):
    q = ans.get("queries") if isinstance(ans.get("queries"), dict) else {}
    why = ans.get("why") if isinstance(ans.get("why"), dict) else {}
    q = {s: str(v).strip() for s, v in q.items() if s in srcs and isinstance(v, str) and v.strip()}
    return {"title": str(ans.get("title") or "").strip()[:80], "queries": q, "why": {s: str(why.get(s) or "")[:200] for s in q}}


def _run(jid, want, srcs, ctx, lang, model):
    job = _jobs[jid]
    try:
        job["step"] = "writing"
        first, cost = _ask(prompt(want, srcs, ctx, lang), model)
        first = _clean(first, srcs)
        if not first["queries"]:
            raise RuntimeError("no query")
        job["step"] = "checking"
        found = lists.preview({"title": "?", "match": dict(first["queries"])}, n=5)
        job["step"] = "refining"
        second, c2 = _ask(prompt(want, srcs, ctx, lang) + "\n\n---\n\nYour first answer:\n" + json.dumps(first, ensure_ascii=False)
                          + "\n\n" + refine(first, found, lang), model)
        final = _clean(second, srcs)
        if not final["queries"]:
            final = first
        job["step"] = "checking"
        again = lists.preview({"title": "?", "match": dict(final["queries"])}, n=3)
        for k in list(final["queries"]):  # a fix that fails where the first query worked: the first one stays
            if "error" in (again.get(k) or {}) and k in first["queries"] and "error" not in (found.get(k) or {}):
                final["queries"][k], final["why"][k], again[k] = first["queries"][k], first["why"].get(k, ""), found[k]
        found = again
        job.update(state="done", result={**final, "found": found}, cost=round(cost + c2, 3))
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as ex:
        job.update(state="failed", error=str(ex)[:300])


def start(want, fill, ctx, lang):
    """Start writing the queries for the sources in fill (those connected); returns the job's id and state."""
    con = connected()
    srcs = [s for s in (fill or list(SYNTAX)) if s in SYNTAX and s in con]
    if not (want or "").strip():
        return {"state": "failed", "error": "empty"}
    if not srcs:
        return {"state": "failed", "error": "no source"}
    model = cfgmod.get().get("query_model") or cfgmod.DEFAULTS["query_model"]
    jid = uuid.uuid4().hex[:12]
    with _lock:
        _jobs[jid] = {"state": "running", "step": "writing", "started": time.time(), "sources": srcs}
        for k in [k for k, j in _jobs.items() if time.time() - j["started"] > 3600]:
            _jobs.pop(k)
    threading.Thread(target=_run, args=(jid, want.strip()[:2000], srcs, {**ctx, "connected": con}, lang, model),
                     name="querywriter", daemon=True).start()
    return {"id": jid, **_jobs[jid]}


def status(jid):
    j = _jobs.get(jid)
    return {"id": jid, **j} if j else {"id": jid, "state": "none"}
