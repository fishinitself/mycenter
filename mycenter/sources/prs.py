"""Pull requests: mine and the ones waiting for my review, from Bitbucket Server, GitHub, GitLab (its merge
requests) and Gitea or Forgejo.

Polling is cheap: one Bitbucket dashboard call per role plus build stats per head commit, one GitHub GraphQL
search per role. Bitbucket threads are re-read only for PRs that changed. Changes between polls become
events ("new commits", "approved by X", "CI failed", ...) that stay marked until the PR is seen.
Reasons and events are codes; the page words them.
"""
import os, re, threading, time
from concurrent.futures import ThreadPoolExecutor

from ..settings import config as cfgmod
from ..services import connections
from . import ci, events, objects
from ..rules import attention, turn
from . import feed
from ..settings.config import DATA
from ..services import issuekeys

STORE = os.path.join(DATA, "prs.json")
GH_BAD = {"FAILURE", "ERROR", "TIMED_OUT", "CANCELLED", "ACTION_REQUIRED", "STARTUP_FAILURE"}
GH_PENDING = {"PENDING", "EXPECTED", "IN_PROGRESS", "QUEUED", "WAITING", "REQUESTED"}
ORDER = turn.PR_ORDER

_lock = threading.Lock()
_state: dict = {"mine": [], "reviews": [], "ts": 0, "errors": [], "running": False}
_bb_detail: dict = {}   # key -> (fingerprint, threads, news (PR-8), when read)
_merge_cache: dict = {}  # key -> (fingerprint, (can_merge, blockers)): what the platform says blocks the merge
_gl_cache: dict = {}  # key -> (fingerprint, detail): a merge request's discussions and reviewers, read again when it changes


def rules():
    return cfgmod.get().get("prs") or {}


# ---------------------------------------------------------------- Bitbucket

def _bb_me():
    """Who I am on Bitbucket: the prs section's bitbucket_user, the connection's user, else the login its token signs
    in as (#226: a token needs no user)."""
    bb = connections.bitbucket.conf()
    return rules().get("bitbucket_user") or cfgmod.creds(bb, required=False)[0] or _bb_whoami(bb)


_whoami: dict = {}


def _bb_whoami(bb):
    key = (bb.get("url"), bb.get("token"))
    if key not in _whoami:
        _whoami[key] = connections.bitbucket.whoami(bb)
    return _whoami[key]


def _bb_checks(sha):
    try:
        s = connections.bitbucket.get(f"/rest/build-status/1.0/commits/stats/{sha}")
    except Exception:
        return "none"
    if s.get("failed"):
        return "failed"
    if s.get("inProgress"):
        return "pending"
    return "success" if s.get("successful") else "none"


def _bb_builds(sha):
    """CI-9: the build statuses of a head commit as builds (read only when the stats say one failed or runs)."""
    try:
        got = connections.bitbucket.get(f"/rest/build-status/1.0/commits/{sha}?limit=50") or {}
    except Exception:
        return []
    st = {"FAILED": "failed", "INPROGRESS": "running", "SUCCESSFUL": "passed", "CANCELLED": "canceled", "UNKNOWN": "queued"}
    return [ci.check("bitbucket", v.get("name") or v.get("key") or "", st.get((v.get("state") or "").upper(), "queued"), v.get("url") or "")
            for v in got.get("values") or []]


def _bb_veto_kind(v):
    t = ((v.get("summaryMessage") or "") + " " + (v.get("detailedMessage") or "")).lower()
    if "requested changes" in t or "needs work" in t:
        return "changes"
    if "approv" in t or "review" in t:
        return "approvals"
    if "build" in t:
        return "checks"
    if "task" in t:
        return "tasks"
    if "conflict" in t:
        return "conflict"
    return "other"


def _bb_merge(pr):
    """(can merge, blockers) from the merge checks of Bitbucket: approvals, builds, quality gates, tasks..."""
    fp = (pr["updated"], pr["head"], pr["checks"], tuple((r["login"], r["state"]) for r in pr["reviewers"]))
    hit = _merge_cache.get(pr["key"])
    if hit and hit[0] == fp:
        return hit[1]
    try:
        m = connections.bitbucket.get(f"/rest/api/1.0/projects/{pr['project']}/repos/{pr['repo']}/pull-requests/{pr['id']}/merge")
    except Exception:
        return hit[1] if hit else (None, [])
    out = (bool(m.get("canMerge")), [{"kind": _bb_veto_kind(v), "text": v.get("detailedMessage") or v.get("summaryMessage") or ""}
                                     for v in m.get("vetoes") or []]
           + ([{"kind": "conflict"}] if m.get("conflicted") else []))  # the dashboard does not say it (8.19: no mergeResult)
    _merge_cache[pr["key"]] = (fp, out)
    return out


def _walk(c):
    yield c
    for r in c.get("comments") or []:
        yield from _walk(r)


def _bb_acts(p):
    repo = p["toRef"]["repository"]
    return connections.bitbucket.paged(f"/rest/api/1.0/projects/{repo['project']['key']}/repos/{repo['slug']}/pull-requests/{p['id']}/activities")


def _bb_news(acts, me):
    """PR-8: the newest thing someone else did in the PR (a comment or a reply, a review, an approval, a push), in seconds;
    Bitbucket's own update time moves only with pushes."""
    at = [a.get("createdDate", 0) for a in acts if (a.get("user") or {}).get("name") not in (None, me)]
    at += [x.get("createdDate", 0) for a in acts if a.get("comment") for x in _walk(a["comment"])
           if (x.get("author") or {}).get("name") not in (None, me)]
    return max(at, default=0) / 1000


def _bb_commenters(acts):
    """RAD-2: who has written in the PR (a comment, a reply, a review summary): a reviewer who did is on it."""
    return sorted({(x.get("author") or {}).get("name") for a in acts if a.get("action") == "COMMENTED" and a.get("comment")
                   for x in _walk(a["comment"])} - {None})


BB_REREAD = 300  # PR-8: a PR's activity is read again at least this often (s): comments and reviews do not move its fingerprint


def _bb_threads(p, me, tr, reviewer=False, acts=None):
    """The threads of a Bitbucket PR that wait for me (rules.md CONV-1..CONV-3, decided by turn.waits): [{who, mine, bot}].

    Review summaries (config prs.summary_pattern, e.g. "**Recommendation: REQUEST CHANGES**") are not threads:
    only each reviewer's latest one counts, and only when it blocks (prs.summary_block), I have not replied to it
    and no commits were pushed after it."""
    rl = rules()
    summary_rx = re.compile(rl["summary_pattern"], re.I) if rl.get("summary_pattern") else None
    block = {v.upper() for v in rl.get("summary_block") or []}
    acts = _bb_acts(p) if acts is None else acts
    roots, pushes = {}, [a.get("createdDate", 0) for a in acts if a.get("action") == "RESCOPED"]
    reviewed_at = max((a.get("createdDate", 0) / 1000 for a in acts if a.get("action") in ("APPROVED", "REVIEWED")
                       and (a.get("user") or {}).get("name") == me), default=0)  # PR-7: my newest approval or "needs work"
    for a in acts:
        c = a.get("comment")
        if a.get("action") == "COMMENTED" and c and a.get("commentAction") == "ADDED":
            roots[c["id"]] = c
    out, latest_summary = [], {}
    for c in roots.values():
        m = summary_rx.search(c.get("text") or "") if summary_rx and not reviewer else None
        if m:
            who = (c.get("author") or {}).get("name", "")
            if who not in latest_summary or c.get("createdDate", 0) > latest_summary[who][0].get("createdDate", 0):
                latest_summary[who] = (c, (m.group(1) if m.groups() else m.group(0)).upper())
            continue
        if c.get("severity") == "BLOCKER":
            continue  # a task, not a conversation
        said = [{"who": (x.get("author") or {}).get("name", ""), "text": x.get("text") or "", "bot": False, "at": x.get("createdDate", 0) / 1000,
                 "mine": (x.get("author") or {}).get("name", "") == me} for x in sorted(_walk(c), key=lambda x: x.get("createdDate", 0))]
        conv = {"messages": said, "resolved": bool(c.get("threadResolved") or c.get("state") == "RESOLVED")}
        if reviewer and _answered(conv, reviewed_at):
            continue
        w = turn.waits(conv, tr) if not reviewer or turn.involves(conv, me) else None  # CONV-1..3; PR-7 for a PR I review
        if w:
            out.append({"who": w["who"], "mine": False, "bot": False})
    for who, (c, verdict) in latest_summary.items():
        replied = any((x.get("author") or {}).get("name") == me for x in _walk(c))
        pushed_after = any(t > c.get("createdDate", 0) for t in pushes)
        if verdict in block and not replied and not pushed_after and who != me:
            out.append({"who": who, "mine": False, "bot": tr.is_bot(who), "summary": verdict})
    return out


def _bb_collect(role, me, tr):
    out = []
    for p in objects.pulls.bitbucket(role):
        repo = p["toRef"]["repository"]
        key = f"bb:{repo['project']['key']}/{repo['slug']}#{p['id']}"
        head = p["fromRef"].get("latestCommit")
        props = p.get("properties") or {}
        fp = (p.get("updatedDate"), props.get("commentCount"), head, tuple(r.get("status") for r in p.get("reviewers") or []))  # an approval answers threads (PR-7)
        cached, now = _bb_detail.get(key), time.time()
        if cached and cached[0] == fp and now - cached[3] < BB_REREAD:
            threads, news, wrote = cached[1], cached[2], cached[4]
        else:
            try:
                acts = _bb_acts(p)
                threads, news, wrote = _bb_threads(p, me, tr, reviewer=role != "AUTHOR", acts=acts), _bb_news(acts, me), _bb_commenters(acts)
            except Exception:
                threads, news, wrote = (cached[1], cached[2], cached[4]) if cached else ([], 0, [])
            _bb_detail[key] = (fp, threads, news, now, wrote)
        base = connections.bitbucket.conf()["url"].rstrip("/")
        out.append({
            "key": key, "src": "BB", "repo": repo["slug"], "project": repo["project"]["key"], "id": p["id"],
            "title": p.get("title") or "", "url": f"{base}/projects/{repo['project']['key']}/repos/{repo['slug']}/pull-requests/{p['id']}",
            "branch": p["fromRef"].get("displayId"), "head": head, "author": ((p.get("author") or {}).get("user") or {}).get("name"),
            "draft": bool(p.get("draft")), "created": (p.get("createdDate") or 0) / 1000, "updated": max((p.get("updatedDate") or 0) / 1000, news),  # PR-8
            "reviewers": [{"login": r["user"]["name"], "name": r["user"].get("displayName") or r["user"]["name"],
                           "state": {"APPROVED": "approved", "NEEDS_WORK": "changes"}.get(r.get("status"), "none"),
                           "at_head": bool(head) and r.get("lastReviewedCommit") == head} for r in p.get("reviewers") or []],
            "requested": [], "checks": "none",
            "conflict": (props.get("mergeResult") or {}).get("outcome") == "CONFLICTED",
            "tasks": props.get("openTaskCount") or 0, "comments": props.get("commentCount") or 0,
            "threads": threads, "decision": None, "role": "author" if role == "AUTHOR" else "reviewer",
            "commented": [x for x in wrote if x in {r["user"]["name"] for r in p.get("reviewers") or []}],  # RAD-2: reviewers who wrote
        })
    def detail(pr):  # build status of the head commit, then the merge checks
        pr["checks"] = _bb_checks(pr["head"]) if pr["head"] else "none"
        pr["builds"] = _bb_builds(pr["head"]) if pr["checks"] in ("failed", "pending") else []  # CI-9
        pr["can_merge"], pr["blockers"] = _bb_merge(pr)

    with ThreadPoolExecutor(max_workers=8) as ex:
        list(ex.map(detail, out))
    return out


# ---------------------------------------------------------------- GitHub

GQL_REQUIRED = """query($id:ID!){ node(id:$id){ ... on PullRequest { commits(last:1){nodes{commit{statusCheckRollup{
  contexts(first:100){nodes{ __typename
    ... on CheckRun{name status conclusion detailsUrl isRequired(pullRequestId:$id)}
    ... on StatusContext{context state targetUrl isRequired(pullRequestId:$id)} }}}}}}}}}"""


def _gh_required(node_id):
    """The checks of a PR's head commit: (failed required names, running required names, every check as a build: CI-9)."""
    n = connections.github.graphql(GQL_REQUIRED, id=node_id).get("node") or {}
    c = ((n.get("commits") or {}).get("nodes") or [{}])[0].get("commit") or {}
    failed, running, builds = [], [], []
    for x in ((c.get("statusCheckRollup") or {}).get("contexts") or {}).get("nodes") or []:
        name = x.get("name") or x.get("context") or ""
        state = (x.get("conclusion") or x.get("state") or "").upper()
        if x.get("__typename") == "CheckRun" and (x.get("status") or "").upper() != "COMPLETED":
            st = "running"
        elif state in GH_BAD:
            st = "failed"
        elif state in GH_PENDING:
            st = "running"
        else:
            st = "canceled" if state == "CANCELLED" else "passed"
        builds.append(ci.check("github", name, st, x.get("detailsUrl") or x.get("targetUrl") or "", bool(x.get("isRequired"))))
        if not x.get("isRequired"):
            continue
        if st == "running":
            running.append(name)
        elif st == "failed":
            failed.append(name)
    return failed, running, builds


def _gh_merge(pr, node_id, state, rollup):
    """(can merge, blockers) from what GitHub says: the review decision, the required checks, the branch state."""
    decision = pr["decision"]
    blockers = []
    if decision == "CHANGES_REQUESTED":
        blockers.append({"kind": "changes"})
    elif decision == "REVIEW_REQUIRED":
        blockers.append({"kind": "approvals"})
    if pr["role"] == "author" and rollup:  # the required checks: only for my PRs, once per change
        fp = (pr["head"], rollup, pr["updated"])
        hit = _merge_cache.get(pr["key"])
        if hit and hit[0] == fp:
            req = hit[1]
        else:
            try:
                req = _gh_required(node_id)
                _merge_cache[pr["key"]] = (fp, req)
            except Exception:
                req = hit[1] if hit else ([], [], [])
        pr["builds"] = list(req[2]) if len(req) > 2 else []  # CI-9: the PR's checks as builds
        if req[0]:
            blockers.append({"kind": "checks", "who": req[0]})
        if req[1]:
            blockers.append({"kind": "checks_running", "who": req[1]})
    if state == "DIRTY":
        blockers.append({"kind": "conflict"})
    elif state == "BEHIND":
        blockers.append({"kind": "behind"})
    elif state == "BLOCKED" and not blockers:
        blockers.append({"kind": "other"})
    if state in ("CLEAN", "HAS_HOOKS", "UNSTABLE"):
        return True, blockers
    return (None if state in ("UNKNOWN", "") else False), blockers


def _ts(iso):
    return time.mktime(time.strptime(iso[:19], "%Y-%m-%dT%H:%M:%S")) - time.timezone if iso else 0


def _gh_said(nodes, me, tr):
    """GitHub comments as a conversation's words: an app (CodeRabbit, SonarCloud, ...) or a bot_patterns login is a bot."""
    out = []
    for c in nodes or []:
        a = c.get("author") or {}
        who = a.get("login", "")
        out.append({"who": who, "text": c.get("body") or "", "mine": who == me, "bot": a.get("__typename") == "Bot" or tr.is_bot(who),
                    "at": _ts(c.get("createdAt"))})
    return out


def _summary_rx():
    p = rules().get("summary_pattern")
    return re.compile(p, re.I) if p else None


def _answered(conv, reviewed_at):
    """PR-7: my review (an approval or changes asked) given after the last word of a conversation answers it."""
    last = max((m.get("at") or 0 for m in conv["messages"]), default=0)
    return bool(reviewed_at) and bool(last) and last <= reviewed_at


def _gh_conversation(n, me, tr, reviewer=False, reviewed_at=0):
    """The PR's conversation (comments outside the code) as threads: one for each word of others after my last one,
    when it waits for me (rules.md CONV-1..CONV-3, PR-1). Bitbucket's general comments are threads already. A review
    summary is not a word of the conversation: PR-4 decides it."""
    rx = _summary_rx()
    nodes = [c for c in (n.get("comments") or {}).get("nodes") or [] if not (rx and rx.search(c.get("body") or ""))]
    conv = {"messages": _gh_said(nodes, me, tr)}
    if reviewer and _answered(conv, reviewed_at):
        return []
    w = turn.waits(conv, tr) if not reviewer or turn.involves(conv, me) else None
    return [{"who": who, "mine": False, "bot": False} for who in w["words"]] if w else []


def _gh_summaries(n, me, tr, head_at):
    """Review summaries that wait for me (rules.md PR-4): in a review's text or a comment of the conversation, only
    each reviewer's newest one, when its verdict is in summary_block, I have not written since and no commit came after.
    A bot's summary counts too: it is a verdict, not a word of a conversation."""
    rx, block = _summary_rx(), {v.upper() for v in rules().get("summary_block") or []}
    if not rx:
        return []
    said = [((x.get("author") or {}), x.get("body") or "", _ts(x.get("submittedAt") or x.get("createdAt")))
            for x in ((n.get("reviews") or {}).get("nodes") or []) + ((n.get("comments") or {}).get("nodes") or [])]
    latest, mine = {}, [ts for a, _, ts in said if a.get("login") == me]
    for a, body, ts in said:
        m, who = rx.search(body), a.get("login", "")
        if m and who != me and ts >= latest.get(who, (0,))[0]:
            latest[who] = (ts, (m.group(1) if m.groups() else m.group(0)).upper(), a.get("__typename") == "Bot")
    return [{"who": who, "mine": False, "bot": bot or tr.is_bot(who), "summary": verdict}
            for who, (ts, verdict, bot) in latest.items()
            if verdict in block and not any(t > ts for t in mine) and not head_at > ts]


def _gh_collect(query, role, me, tr):
    out = []
    for n in objects.pulls.github(query):
        if not n:
            continue
        c = ((n.get("commits") or {}).get("nodes") or [{}])[0].get("commit") or {}
        rollup = ((c.get("statusCheckRollup") or {}).get("state") or "").upper()
        head_at = _ts(c.get("committedDate"))
        threads, unresolved = [], 0
        reviewed_at = max((_ts(v.get("submittedAt")) for v in (n.get("latestOpinionatedReviews") or {}).get("nodes") or []
                           if (v.get("author") or {}).get("login") == me), default=0)  # PR-7: my newest approval or changes asked
        for t in (n.get("reviewThreads") or {}).get("nodes") or []:
            unresolved += not t.get("isResolved")
            conv = {"messages": _gh_said((t.get("comments") or {}).get("nodes"), me, tr), "resolved": t.get("isResolved")}
            if role != "author" and _answered(conv, reviewed_at):
                continue
            w = turn.waits(conv, tr) if role == "author" or turn.involves(conv, me) else None  # PR-7 for a PR I review
            if w:
                threads.append({"who": w["who"], "mine": False, "bot": False})
        talk = _gh_conversation(n, me, tr, reviewer=role != "author", reviewed_at=reviewed_at)
        reviewers = [{"login": v["author"]["login"], "name": v["author"]["login"],
                      "state": {"APPROVED": "approved", "CHANGES_REQUESTED": "changes"}.get(v["state"], "none"),
                      "at_head": _ts(v.get("submittedAt")) >= head_at}
                     for v in (n.get("latestOpinionatedReviews") or {}).get("nodes") or [] if v.get("author")]
        # RAD-2: who reviewed with words only (a review "Comment", a comment on a line): they are on it too
        wrote = sorted(({(x.get("author") or {}).get("login") for x in (n.get("reviews") or {}).get("nodes") or []
                        if (x.get("author") or {}).get("__typename") != "Bot"}
                       | {(x.get("author") or {}).get("login") for t in (n.get("reviewThreads") or {}).get("nodes") or []
                          for x in (t.get("comments") or {}).get("nodes") or [] if (x.get("author") or {}).get("__typename") != "Bot"}) - {None})
        requested = [(x.get("requestedReviewer") or {}).get("login") or (x.get("requestedReviewer") or {}).get("name")
                     for x in (n.get("reviewRequests") or {}).get("nodes") or []]
        for login in requested:
            if login and login not in {r["login"] for r in reviewers}:
                reviewers.append({"login": login, "name": login, "state": "none", "at_head": False})
        repo = n["repository"]
        out.append({
            "key": f"gh:{repo['nameWithOwner']}#{n['number']}", "src": "GH", "repo": repo["name"], "project": repo["owner"]["login"],
            "id": n["number"], "title": n.get("title") or "", "url": n["url"], "branch": n.get("headRefName"), "head": c.get("oid"),
            "author": (n.get("author") or {}).get("login"), "draft": bool(n.get("isDraft")),
            "created": _ts(n.get("createdAt")), "updated": _ts(n.get("updatedAt")),
            "reviewers": reviewers, "requested": [x for x in requested if x], "commented": wrote,
            # PR-9: a word of mine in its conversation (a plain comment, not a review) counts as having looked
            "i_said": any((x.get("author") or {}).get("login") == me for x in (n.get("comments") or {}).get("nodes") or []),
            "checks": "failed" if rollup in GH_BAD else "pending" if rollup in GH_PENDING else "success" if rollup == "SUCCESS" else "none",
            "conflict": n.get("mergeable") == "CONFLICTING", "tasks": 0,
            "comments": (n.get("comments") or {}).get("totalCount", 0) + unresolved,
            "threads": threads + talk + (_gh_summaries(n, me, tr, head_at) if role == "author" else []),
            "decision": n.get("reviewDecision"), "role": role,
        })
        out[-1]["can_merge"], out[-1]["blockers"] = _gh_merge(out[-1], n.get("id") or "", (n.get("mergeStateStatus") or "").upper(), rollup)
    return out


# ---------------------------------------------------------------- GitLab (merge requests)

GL_PIPE = {"failed": "failed", "running": "pending", "pending": "pending", "created": "pending", "preparing": "pending",
           "waiting_for_resource": "pending", "scheduled": "pending", "success": "success", "manual": "pending"}
# GitLab's detailed_merge_status: what blocks the merge, in the board's kinds (None: GitLab is still checking)
GL_BLOCK = {"not_approved": "approvals", "requested_changes": "changes", "conflict": "conflict", "need_rebase": "behind",
            "ci_must_pass": "checks", "ci_still_running": "checks_running", "discussions_not_resolved": "other",
            "draft_status": "draft", "blocked_status": "other", "not_open": "other", "jira_association_missing": "other",
            "merge_request_blocked": "other", "merge_time": "other", "security_policy_violations": "other",
            "commits_status": "other", "locked_paths": "other", "locked_lfs_files": "other", "title_regex": "other"}
GL_CHECKING = {"checking", "unchecked", "preparing", "approvals_syncing", "cannot_be_merged_recheck"}
GL_VERDICT = [(re.compile(r"^approved this merge request", re.I), "approved"), (re.compile(r"^unapproved this merge request", re.I), "none"),
              (re.compile(r"^requested changes", re.I), "changes"), (re.compile(r"^(?:left review comments|reviewed)", re.I), "none")]
GL_PUSH = re.compile(r"^added \d+ (?:new )?commits?", re.I)
GL_BOT = re.compile(r"^(?:project|group)_\d+_bot|^ghost$|^alert-bot$|^support-bot$", re.I)


def _gl_ts(iso):
    try:
        import datetime
        return datetime.datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp()  # Python 3.9 reads no "Z"
    except (TypeError, ValueError):
        return 0.0


def _gl_said(notes, me, tr):
    return [{"who": (n.get("author") or {}).get("username", ""), "text": n.get("body") or "", "at": _gl_ts(n.get("created_at")),
             "mine": (n.get("author") or {}).get("username") == me,
             "bot": bool((n.get("author") or {}).get("bot")) or bool(GL_BOT.search((n.get("author") or {}).get("username") or "")) or tr.is_bot((n.get("author") or {}).get("username"))}
            for n in notes if not n.get("system")]


def _gl_threads(discussions, me, tr, reviewer=False, reviewed_at=0, head_at=0):
    """The conversations of a merge request that wait for me (PR-1..PR-4, PR-7, decided by turn.waits): a thread is a
    discussion (on a line or not, resolved when GitLab says so); the comments that are no thread (individual notes)
    are one conversation, as on GitHub; review summaries in them count as PR-4 says."""
    rx, block = _summary_rx(), {v.upper() for v in rules().get("summary_block") or []}
    out, general = [], []
    for d in discussions or []:
        notes = [n for n in d.get("notes") or [] if not n.get("system")]
        if not notes:
            continue
        if d.get("individual_note"):
            general += notes
            continue
        resolvable = [n for n in notes if n.get("resolvable")]
        conv = {"messages": _gl_said(notes, me, tr), "resolved": bool(resolvable) and all(n.get("resolved") for n in resolvable)}
        if reviewer and _answered(conv, reviewed_at):
            continue
        w = turn.waits(conv, tr) if not reviewer or turn.involves(conv, me) else None
        if w:
            out.append({"who": w["who"], "mine": False, "bot": False})
    general.sort(key=lambda n: n.get("created_at") or "")
    summaries = [n for n in general if rx and rx.search(n.get("body") or "")]
    conv = {"messages": _gl_said([n for n in general if n not in summaries], me, tr)}
    if not (reviewer and _answered(conv, reviewed_at)):
        w = turn.waits(conv, tr) if not reviewer or turn.involves(conv, me) else None
        out += [{"who": who, "mine": False, "bot": False} for who in w["words"]] if w else []
    if not reviewer and rx:  # PR-4: each reviewer's newest summary, when it blocks, I wrote nothing since and no push came after
        latest, mine = {}, [_gl_ts(n.get("created_at")) for n in general if (n.get("author") or {}).get("username") == me]
        for n in summaries:
            who, ts = (n.get("author") or {}).get("username", ""), _gl_ts(n.get("created_at"))
            m = rx.search(n.get("body") or "")
            if who != me and ts >= latest.get(who, (0,))[0]:
                latest[who] = (ts, (m.group(1) if m.groups() else m.group(0)).upper())
        out += [{"who": who, "mine": False, "bot": tr.is_bot(who) or bool(GL_BOT.search(who)), "summary": v}
                for who, (ts, v) in latest.items() if v in block and not any(t > ts for t in mine) and not head_at > ts]
    return out


def _gl_verdicts(discussions):
    """{login: (verdict, when)} from GitLab's system notes (approved, requested changes, unapproved), and the time of
    the last push ("added N commits"): a verdict before it is not at the head (PR-5)."""
    verdicts, head_at = {}, 0.0
    for d in discussions or []:
        for n in d.get("notes") or []:
            if not n.get("system"):
                continue
            body, ts = (n.get("body") or "").strip(), _gl_ts(n.get("created_at"))
            if GL_PUSH.search(body):
                head_at = max(head_at, ts)
                continue
            for rx, v in GL_VERDICT:
                if rx.search(body):
                    who = (n.get("author") or {}).get("username", "")
                    if ts >= verdicts.get(who, ("", 0))[1]:
                        verdicts[who] = (v, ts)
    return verdicts, head_at


def _gl_detail(conn, mr, me, tr, role):
    """What a merge request's list entry does not say: its head pipeline, discussions and the reviewers' verdicts; read
    again when the merge request changes (its update time, its head commit)."""
    pid, iid = mr["project_id"], mr["iid"]
    one = connections.gitlab.get(conn, objects.gl_mr(pid, iid)) or {}
    fp = (mr.get("updated_at"), mr.get("sha"), mr.get("user_notes_count"))
    key = f"{connections.gitlab.base(conn)}:{pid}!{iid}"
    hit = _gl_cache.get(key)
    if hit and hit[0] == fp:
        discussions = hit[1]
    else:
        discussions = connections.gitlab.get(conn, objects.gl_discussions(pid, iid)) or []
        _gl_cache[key] = (fp, discussions)
    return one, discussions


def _keyed(kind, base, rest):
    """A GitLab's or Gitea's pull request key: kind:path#n; with the server in it (#816) when more than one server of
    that kind is set up, so two servers' projects of the same path never share a key (one server: the key as before)."""
    if len(cfgmod.sources({"gl": "gitlab", "gt": "gitea"}[kind])) > 1:
        return f"{kind}:{re.sub(r'^https?://', '', base.rstrip('/'))}/{rest}"
    return f"{kind}:{rest}"


def _gl_collect(conn, role, me, tr):
    out = []
    base = connections.gitlab.base(conn)
    for mr in objects.pulls.gitlab(conn, role, me):
        path = ((mr.get("references") or {}).get("full") or "").split("!")[0] or str(mr.get("project_id"))
        one, discussions = _gl_detail(conn, mr, me, tr, role)
        verdicts, head_at = _gl_verdicts(discussions)
        reviewed_at = verdicts.get(me, ("", 0))[1] if verdicts.get(me, ("none",))[0] != "none" else 0
        threads = _gl_threads(discussions, me, tr, reviewer=role != "author", reviewed_at=reviewed_at, head_at=head_at)
        people = {r["username"]: r.get("name") or r["username"] for r in mr.get("reviewers") or [] if r.get("username")}
        people.update({who: who for who, (v, _) in verdicts.items() if v != "none" and who not in people and who != mr.get("author", {}).get("username")})
        reviewers = [{"login": who, "name": name, "state": verdicts.get(who, ("none", 0))[0],
                      "at_head": verdicts.get(who, ("none", 0))[1] >= head_at} for who, name in people.items()]
        pipe = one.get("head_pipeline") or {}
        checks = GL_PIPE.get(pipe.get("status") or "", "none")
        dms = one.get("detailed_merge_status") or mr.get("detailed_merge_status") or ""
        builds = []
        if checks in ("failed", "pending") and pipe.get("id"):  # CI-9: the head pipeline's jobs that failed or run
            from .ci import gitlab as glci
            scope = "failed" if checks == "failed" else "running"
            jobs = connections.gitlab.get(conn, glci.path_jobs(path, str(pipe["id"]), scope)) or []
            builds = [ci.check("gitlab", j.get("name") or "", "failed" if checks == "failed" else "running", j.get("web_url") or "") for j in jobs]
            builds = builds or [ci.check("gitlab", "pipeline", "failed" if checks == "failed" else "running", pipe.get("web_url") or "")]
        kind = GL_BLOCK.get(dms)
        blockers = [] if not kind or kind == "draft" else [{"kind": kind, **({"who": [b["conf_name"] for b in builds]} if kind in ("checks", "checks_running") else {})}]
        can = None if dms in GL_CHECKING or not dms else dms == "mergeable"
        wrote = sorted({m["who"] for d in discussions or [] for m in _gl_said(d.get("notes") or [], me, tr) if not m["bot"]})
        out.append({
            "key": _keyed("gl", base, f"{path}#{mr['iid']}"), "src": "GL", "repo": path.rsplit("/", 1)[-1], "project": path.rsplit("/", 1)[0] if "/" in path else path,
            "id": mr["iid"], "title": mr.get("title") or "", "url": mr.get("web_url") or f"{base}/{path}/-/merge_requests/{mr['iid']}",
            "branch": mr.get("source_branch"), "head": mr.get("sha"), "author": (mr.get("author") or {}).get("username"),
            "draft": bool(mr.get("draft") or mr.get("work_in_progress")), "created": _gl_ts(mr.get("created_at")), "updated": _gl_ts(mr.get("updated_at")),
            "reviewers": reviewers, "requested": list(people), "commented": [x for x in wrote if x in people],
            "checks": checks, "conflict": bool(mr.get("has_conflicts")), "tasks": 0, "comments": mr.get("user_notes_count") or 0,
            "threads": threads, "decision": None, "role": role, "can_merge": can, "blockers": blockers, "builds": builds,
            "path": path, "base": base,
        })
    return out


def _poll_gl(rl, tr):
    mine, reviews, errors = [], [], []
    for conn in cfgmod.sources("gitlab"):
        name = re.sub(r"^https?://", "", connections.gitlab.base(conn))
        try:
            me = conn.get("me") or (connections.gitlab.get(conn, "/api/v4/user") or {}).get("username") or ""
            for pr in _gl_collect(conn, "author", me, tr):
                pr["category"], pr["reasons"] = turn.my_pr(pr, me)
                mine.append(pr)
            for pr in _gl_collect(conn, "reviewer", me, tr):
                pr["category"], pr["reasons"] = turn.review(pr, me, _bots())
                pr["me"] = me
                reviews.append(pr)
        except Exception as e:
            errors.append(f"GitLab ({name}): " + cfgmod.err_text(e))
            m, r = _previous("GL", lambda p: p.get("base") == connections.gitlab.base(conn))
            mine += m
            reviews += r
    return mine, reviews, errors


# ---------------------------------------------------------------- Gitea and Forgejo (#223)

GT_STATE = {"success": "success", "failure": "failed", "error": "failed", "pending": "pending", "warning": "success"}
GT_VERDICT = {"APPROVED": "approved", "REQUEST_CHANGES": "changes"}
_gt_cache: dict = {}  # a pull request's key -> (its update time and head, its reviews, their comments, its comments, its status)


def _gt_said(cs, me, tr):
    return [{"who": (c.get("user") or {}).get("login", ""), "text": c.get("body") or "", "at": _gl_ts(c.get("created_at")),
             "mine": (c.get("user") or {}).get("login") == me, "bot": tr.is_bot((c.get("user") or {}).get("login"))} for c in cs]


def _gt_detail(conn, owner, repo, n, updated):
    """A pull request's own read, its reviews (each with its comments on lines), its conversation and its head's
    status; read again when it changed."""
    g = connections.gitea
    key = f"{connections.gitea.base(conn)}:{owner}/{repo}#{n}"
    pull = connections.gitea.get(conn, g.pull(owner, repo, n)) or {}
    fp = (updated, (pull.get("head") or {}).get("sha"))
    hit = _gt_cache.get(key)
    if hit and hit[0] == fp:
        return (pull,) + hit[1]
    reviews = connections.gitea.get(conn, g.reviews(owner, repo, n)) or []
    on_lines = [c for r in reviews if r.get("comments_count") for c in connections.gitea.get(conn, g.review_comments(owner, repo, n, r["id"])) or []]
    talk = connections.gitea.get(conn, g.comments(owner, repo, n)) or []
    sha = (pull.get("head") or {}).get("sha")
    status = connections.gitea.get(conn, g.status(owner, repo, sha)) if sha else {}
    _gt_cache[key] = (fp, (reviews, on_lines, talk, status))
    return pull, reviews, on_lines, talk, status


def _gt_collect(conn, role, me, tr):
    out, seen = [], set()
    base = connections.gitea.base(conn)
    roles = ["author"] if role == "author" else ["reviewer", "reviewed"]  # PR-7: those my review is asked in, and those I reviewed
    for r in roles:
        for it in connections.gitea.get(conn, connections.gitea.search(r)) or []:
            full = (it.get("repository") or {}).get("full_name") or ""
            if not full or it.get("html_url") in seen:
                continue
            seen.add(it.get("html_url"))
            owner, repo = full.split("/", 1)
            n = it["number"]
            pull, reviews, on_lines, talk, status = _gt_detail(conn, owner, repo, n, it.get("updated_at"))
            head = (pull.get("head") or {}).get("sha")
            # each reviewer's newest verdict, and whether it was given on the head (PR-5); a stale or dismissed one is not
            latest: dict = {}
            for v in sorted(reviews, key=lambda v: v.get("submitted_at") or ""):
                who = (v.get("user") or {}).get("login")
                if who and v.get("state") in ("APPROVED", "REQUEST_CHANGES", "COMMENT") and not v.get("dismissed"):
                    if v["state"] != "COMMENT" or who not in latest:
                        latest[who] = v
            mine_at = max((_gl_ts(v.get("submitted_at")) for w, v in latest.items() if w == me and v["state"] != "COMMENT"), default=0)
            threads = []
            by_line: dict = {}
            for c in sorted(on_lines, key=lambda c: c.get("created_at") or ""):
                by_line.setdefault((c.get("path"), c.get("original_position") or c.get("position")), []).append(c)
            for cs in by_line.values():  # a thread: the comments on one line of one file, resolved when Gitea says so
                conv = {"messages": _gt_said(cs, me, tr), "resolved": any(c.get("resolver") for c in cs)}
                if role != "author" and _answered(conv, mine_at):
                    continue
                w = turn.waits(conv, tr) if role == "author" or turn.involves(conv, me) else None
                if w:
                    threads.append({"who": w["who"], "mine": False, "bot": False})
            conv = {"messages": _gt_said(sorted(talk, key=lambda c: c.get("created_at") or ""), me, tr)}  # the conversation, as GitHub's
            if not (role != "author" and _answered(conv, mine_at)):
                w = turn.waits(conv, tr) if role == "author" or turn.involves(conv, me) else None
                threads += [{"who": who, "mine": False, "bot": False} for who in w["words"]] if w else []
            asked = [(x or {}).get("login") for x in pull.get("requested_reviewers") or []]
            people = list(dict.fromkeys([x for x in asked if x] + [w for w in latest if w != (it.get("user") or {}).get("login")]))
            reviewers = [{"login": w, "name": w, "state": GT_VERDICT.get((latest.get(w) or {}).get("state"), "none"),
                          "at_head": bool(latest.get(w)) and not latest[w].get("stale") and (latest[w].get("commit_id") in (None, "", head))}
                         for w in people]
            st = (status or {}).get("state") or ""
            checks = GT_STATE.get(st, "none") if (status or {}).get("statuses") else "none"
            builds = [ci.check("gitea", x.get("context") or "", {"failure": "failed", "error": "failed", "pending": "running"}.get(x.get("status"), "passed"),
                               x.get("target_url") or "") for x in (status or {}).get("statuses") or []]
            blockers = [{"kind": "conflict"}] if pull.get("mergeable") is False else []  # a red status: "checks" (PR-6)
            wrote = sorted({m["who"] for m in _gt_said(on_lines + talk, me, tr) if not m["bot"]})
            out.append({
                "key": _keyed("gt", base, f"{owner}/{repo}#{n}"), "src": "GT", "repo": repo, "project": owner, "id": n, "title": it.get("title") or "",
                "url": it.get("html_url") or f"{base}/{owner}/{repo}/pulls/{n}", "branch": (pull.get("head") or {}).get("ref"), "head": head,
                "author": (it.get("user") or {}).get("login"), "draft": bool(pull.get("draft")) or (it.get("title") or "").upper().startswith(("WIP:", "[WIP]")),
                "created": _gl_ts(it.get("created_at")), "updated": _gl_ts(it.get("updated_at")),
                "reviewers": reviewers, "requested": [x for x in asked if x], "commented": [x for x in wrote if x in people],
                "checks": checks, "conflict": pull.get("mergeable") is False, "tasks": 0, "comments": it.get("comments") or 0,
                "threads": threads, "decision": None, "role": role, "can_merge": None,  # Gitea's "mergeable" is only "no conflict": the approvals it requires are not said
                "blockers": blockers, "builds": builds, "path": f"{owner}/{repo}", "base": base,
            })
    return out


def _poll_gt(rl, tr):
    mine, reviews, errors = [], [], []
    for conn in cfgmod.sources("gitea"):
        name = re.sub(r"^https?://", "", connections.gitea.base(conn))
        try:
            me = conn.get("me") or (connections.gitea.get(conn, "/api/v1/user") or {}).get("login") or ""
            for pr in _gt_collect(conn, "author", me, tr):
                pr["category"], pr["reasons"] = turn.my_pr(pr, me)
                mine.append(pr)
            for pr in _gt_collect(conn, "reviewer", me, tr):
                pr["category"], pr["reasons"] = turn.review(pr, me, _bots())
                pr["me"] = me
                reviews.append(pr)
        except Exception as e:
            errors.append(f"Gitea ({name}): " + cfgmod.err_text(e))
            m, r = _previous("GT", lambda p: p.get("base") == connections.gitea.base(conn))
            mine += m
            reviews += r
    return mine, reviews, errors


# ---------------------------------------------------------------- classification

def _keys(pr):
    rx = issuekeys.key_re()
    return list(dict.fromkeys(rx.findall(pr["title"] or "") + rx.findall(pr["branch"] or "")))


# ---------------------------------------------------------------- events between polls

def _bots():
    return [re.compile(b, re.I) for b in rules().get("bot_patterns") or []]


def _fp(pr):
    return {"cat": pr["category"], "head": pr["head"], "checks": pr["checks"], "conflict": pr["conflict"],
            "comments": pr["comments"], "threads": len([t for t in pr["threads"] if not t["mine"]]),
            "approved": sorted(r["login"] for r in pr["reviewers"] if r["state"] == "approved"),
            "changes": sorted(r["login"] for r in pr["reviewers"] if r["state"] == "changes")}


# a pull request's fingerprint for the common diff (SRC-6), in the order its events are named
PR_FP = {"head": events.VALUE, "checks": events.VALUE, "conflict": events.BECAME, "approved": events.ADDED,
         "changes": events.ADDED, "comments": events.MORE, "cat": events.VALUE}


def _events(old, new, pr):
    ev = []
    for c in events.changes(old or None, new, PR_FP):
        f = c["field"]
        if f == "head":
            ev.append({"code": "ev_commits"})
        elif f == "checks" and c["now"] in ("failed", "success"):
            ev.append({"code": "ev_ci_" + c["now"]})
        elif f == "conflict":
            ev.append({"code": "ev_conflict"})
        elif f in ("approved", "changes"):
            ev.append({"code": "ev_" + f, "who": c["who"], **({"mine": True} if c["who"] == pr.get("me") else {})})
        elif f == "comments":
            ev.append({"code": "ev_comments", "n": c["n"]})
        elif f == "cat":
            ev.append({"code": "ev_category", "from": c["was"], "to": c["now"]})
    return ev


def _load_store():
    st = cfgmod.load_json(STORE)  # ARCH-22: an unread store stays Unread, so no save writes it back empty
    st.setdefault("fp", {})
    st.setdefault("events", {})
    return st


def _save_store(st):
    cfgmod.save_json(STORE, st)


def seen(key):
    with _lock:
        st = _load_store()
        st.get("events", {}).pop(key, None)
        _save_store(st)
        for pr in _state["mine"] + _state["reviews"]:
            if pr["key"] == key:
                pr["events"] = []


# ---------------------------------------------------------------- polling

def enabled():  # CFG-19: a "prs" section switches them on, an empty one too (as Settings shows it); null: off
    c = cfgmod.get()
    return c.get("prs") is not None and c.get("prs") is not False and (bool(connections.bitbucket.conf()) or bool(connections.github.cli(cfgmod.source("github", c) or {}))
                                                                      or bool(cfgmod.sources("gitlab", c)) or bool(cfgmod.sources("gitea", c)))


def poll():
    rl = rules()
    tr = turn.Rules.of(rl)  # acks and bots of the pull requests' settings (ask_patterns do not narrow here)
    tr.ask = None
    mine, reviews, errors = [], [], []
    with ThreadPoolExecutor(max_workers=4) as ex:
        f_bb = ex.submit(_poll_bb, rl, tr) if connections.bitbucket.conf() and rl.get("bitbucket", True) else None
        f_gh = ex.submit(_poll_gh_paced, rl, tr) if connections.github.cli() and rl.get("github") is not False else None
        f_gl = ex.submit(_poll_gl, rl, tr) if cfgmod.sources("gitlab") and rl.get("gitlab") is not False else None
        f_gt = ex.submit(_poll_gt, rl, tr) if cfgmod.sources("gitea") and rl.get("gitea") is not False else None
        for f in (f_bb, f_gh, f_gl, f_gt):
            if f:
                m, r, e = f.result()
                mine += m; reviews += r; errors += e
    _merge(mine, reviews, errors)


def _poll_bb(rl, tr):
    mine, reviews, errors = [], [], []
    try:
        me = _bb_me()
        for pr in _bb_collect("AUTHOR", me, tr):
            pr["category"], pr["reasons"] = turn.my_pr(pr, me)
            mine.append(pr)
        for pr in _bb_collect("REVIEWER", me, tr):
            pr["category"], pr["reasons"] = turn.review(pr, me, _bots())
            pr["me"] = me
            reviews.append(pr)
    except Exception as e:
        errors.append("Bitbucket: " + cfgmod.err_text(e))
        return _previous("BB") + (errors,)
    return mine, reviews, errors


def _poll_gh(rl, tr):
    mine, reviews, errors = [], [], []
    gh = rl.get("github") or {}
    try:
        me = connections.github.login()
        for pr in _gh_collect(gh.get("author_query", "is:pr is:open author:@me archived:false"), "author", me, tr):
            pr["category"], pr["reasons"] = turn.my_pr(pr, me)
            mine.append(pr)
        seen = set()
        for q in (gh.get("review_query", "is:pr is:open review-requested:@me archived:false"),
                  gh.get("reviewed_query", "is:pr is:open reviewed-by:@me -author:@me archived:false")):  # PR-7: after my review too
            for pr in _gh_collect(q, "reviewer", me, tr) if q else []:
                if pr["key"] not in seen:
                    seen.add(pr["key"])
                    pr["category"], pr["reasons"] = turn.review(pr, me, _bots())
                    pr["me"] = me
                    reviews.append(pr)
    except Exception as e:
        errors.append("GitHub: " + cfgmod.err_text(e))
        return _previous("GH") + (errors,)
    return mine, reviews, errors


# GitHub GraphQL allows 5000 points an hour for everything the user runs with gh (the board, Claude sessions,
# scripts); one search above costs ~16. So GitHub is polled on its own, slower period (prs.github.interval,
# default 180 s; an early poll at most once a minute), and after a rate-limit error not until the limit resets.
_gh_pace: dict = {"last": 0.0, "force": False, "until": 0.0, "errors": []}


def _poll_gh_paced(rl, tr):
    now, gh = time.time(), rl.get("github") or {}
    due = now - _gh_pace["last"] >= max(60, int(gh.get("interval", 180))) or (_gh_pace["force"] and now - _gh_pace["last"] >= 60)
    if now < _gh_pace["until"] or not due:
        return _previous("GH") + (list(_gh_pace["errors"]),)
    _gh_pace.update(last=now, force=False)
    mine, reviews, errors = _poll_gh(rl, tr)
    if any("rate limit" in e.lower() for e in errors):
        reset = _gh_reset() or now + 900
        _gh_pace["until"] = reset
        errors = [e for e in errors if "rate limit" not in e.lower()] + [
            "GitHub: API rate limit exceeded, next try at " + time.strftime("%H:%M", time.localtime(reset))]
    _gh_pace["errors"] = errors
    return mine, reviews, errors


def _gh_reset():
    """When the GraphQL limit resets (the rate_limit endpoint itself is free)."""
    try:
        return max(float(connections.github.rest("rate_limit", jq=".resources.graphql.reset", timeout=20).strip()), time.time() + 60)
    except Exception:
        return None


def _previous(src, which=lambda p: True):
    """The last known PRs of a source (which: of one of its servers), kept while it is unreachable."""
    with _lock:
        return ([dict(p) for p in _state["mine"] if p["src"] == src and which(p)],
                [dict(p) for p in _state["reviews"] if p["src"] == src and which(p)])


def _merge(mine, reviews, errors):
    with _lock:
        st = _load_store()
        fps, evs = st.setdefault("fp", {}), st.setdefault("events", {})
        live_keys = set()
        for pr in mine + reviews:
            pr["keys"] = _keys(pr)
            new = _fp(pr)
            got = _events(fps.get(pr["key"]), new, pr)
            if got:
                evs.setdefault(pr["key"], []).extend({**g, "ts": time.time()} for g in got)
                evs[pr["key"]] = evs[pr["key"]][-10:]
            fps[pr["key"]] = new
            pr["events"] = evs.get(pr["key"], [])
            live_keys.add(pr["key"])
        for k in [k for k in fps if k not in live_keys]:  # merged / declined / no longer for me
            fps.pop(k, None)
            evs.pop(k, None)
        _save_store(st)
        mine.sort(key=lambda p: (ORDER.index(p["category"]) if p["category"] in ORDER else 9, -p["updated"]))
        reviews.sort(key=lambda p: ({"me": 0, "waiting_author": 1, "team": 2, "bot": 3, "done": 4}.get(p["category"], 9), -p["updated"]))
        _state.update(mine=mine, reviews=reviews, ts=time.time(), errors=errors)
    from . import lists
    threading.Thread(target=lists.rejudge, name="lists-rejudge", daemon=True).start()  # SRC-14: the lists judge them again


def refresh_soon():
    FEED.refresh_soon()


def explain(query, limit=10):
    """Why the PRs matching query (a key such as bb:PROJ/repo#12, a URL, or a part of the title) are where they are:
    their column and reasons, and what they were decided from (reviewers, checks, the platform's merge blockers)."""
    q = (query or "").strip().lower()
    snap = snapshot()
    bots = [re.compile(b, re.I) for b in rules().get("bot_patterns") or []]
    out = []
    for pr in snap.get("mine", []) + snap.get("reviews", []):
        if q and q not in (pr.get("key") or "").lower() and q not in (pr.get("url") or "").lower() and q not in (pr.get("title") or "").lower():
            continue
        d = {k: pr.get(k) for k in ("key", "url", "title", "role", "category", "reasons", "src", "project", "repo", "target", "author", "draft",
                                     "conflict", "checks", "decision", "can_merge", "blockers", "tasks")}
        d["reviewers"] = [{"login": r["login"], "state": r["state"], "at_head": r["at_head"]} for r in pr.get("reviewers") or []]
        try:  # my login in the PR's source, to tell me from the others
            d["my_login"] = connections.github._me.get("me") if pr.get("src") == "GH" else _bb_me()
        except Exception:
            d["my_login"] = None
        d["open_threads"] = [{"who": t["who"], "summary": t.get("summary")} for t in pr.get("threads") or [] if not t.get("mine")]
        if pr.get("role") == "author":
            d["category_rule"] = ("my PR: the first column with a reason wins, in the order " + ", ".join(ORDER) +
                                  "; blockers come from the platform's merge checks, threads and summaries from the board")
        else:
            d["category_rule"] = ("a review request: waiting_author when I asked for changes and nothing new came; team (enough approvals) "
                                  "when someone else approved and the platform needs no more approvals; bot when the author matches "
                                  "bot_patterns; done when I approved the latest commit; else me")
            d["author_matches_bot_patterns"] = [b.pattern for b in bots if b.search(pr.get("author") or "")]
        d["attention"] = attention.explain("prs", pr)
        out.append(d)
        if len(out) >= limit:
            break
    return out


def snapshot():
    with _lock:
        return {"mine": list(_state["mine"]), "reviews": list(_state["reviews"]), "ts": _state["ts"],
                "errors": list(_state["errors"]), "enabled": enabled()}


def _force_gh():
    _gh_pace["force"] = True  # "poll now" polls GitHub too, whatever its pacing says


attention.register("prs", lambda pr: {"where": f"{pr.get('project') or ''}/{pr.get('repo') or ''}", "who": pr.get("author"),
                                       "key": f"{pr.get('repo')}#{pr.get('id')}", "text": pr.get("title"), "state": pr.get("category"),
                                       "ts": attention.epoch(pr.get("updated"))})
attention.items_of("prs", lambda: snapshot()["mine"] + snapshot()["reviews"])

FEED = feed.register(feed.Feed("prs", poll=lambda: poll(), enabled=lambda: enabled(), snapshot=lambda: snapshot(), rules=lambda: rules(),
                               interval=60, minimum=30, on_refresh=lambda: _force_gh()))
