"""PR-1..PR-8 on Gitea, Forgejo and Codeberg (#223): its pull requests, reviews, comments on lines and commit statuses."""
import unittest
from unittest import mock

from home import TMP  # noqa: F401  first: the test home, before mycenter reads it
from mycenter.rules import turn
from mycenter.services import connections
from mycenter.sessions import links, workspace
from mycenter.settings import config as cfgmod
from mycenter.sources import prs

TR = turn.Rules(bots=[r"\bbot\b"])
ISO = lambda h, m=0: f"2026-12-03T{h:02d}:{m:02d}:00Z"
BASE = "https://gitea.example.com"


def issue(author="me"):
    return {"number": 7, "title": "DOCS-19 Payments runbook", "html_url": f"{BASE}/acme/handbook/pulls/7", "user": {"login": author},
            "created_at": ISO(7), "updated_at": ISO(12), "comments": 0, "repository": {"full_name": "acme/handbook"}}


def pull(**kw):
    x = {"number": 7, "head": {"ref": "DOCS-19-runbook", "sha": "ab12"}, "mergeable": True, "draft": False, "requested_reviewers": [{"login": "ann"}]}
    x.update(kw)
    return x


def review(who, state, h, sha="ab12", n=0, **kw):
    return {"id": 700 + h, "user": {"login": who}, "state": state, "commit_id": sha, "submitted_at": ISO(h), "comments_count": n,
            "stale": False, "dismissed": False, **kw}


def said(who, text, h, line=12, resolver=None):
    return {"user": {"login": who}, "body": text, "created_at": ISO(h), "path": "runbook.md", "position": line,
            "original_position": line, "resolver": resolver}


def collect(p=None, reviews=(), on_lines=(), talk=(), status=None, role="author", me="me", author="me"):
    p = p or pull()

    def get(conn, path, timeout=30):
        if "/repos/issues/search" in path:
            return [issue(author)] if ("created=true" in path) == (role == "author") and "reviewed=true" not in path else []
        if path.endswith("/reviews?limit=50"):
            return list(reviews)
        if "/reviews/" in path:
            return list(on_lines)
        if "/comments?" in path:
            return list(talk)
        if "/status" in path:
            return status or {}
        return p
    prs._gt_cache.clear()
    with mock.patch.object(connections.gitea, "get", get), mock.patch.object(prs, "rules", lambda: {}):
        x = prs._gt_collect({"url": BASE}, role, me, TR)[0]
    x["category"], x["reasons"] = (turn.my_pr if role == "author" else turn.review)(x, me)
    return x


def codes(p):
    return [r["code"] for r in p["reasons"]]


class PullRequests(unittest.TestCase):
    def test_a_pull_request_of_gitea(self):  # PR-1: its key, link and branch
        p = collect()
        self.assertEqual((p["key"], p["src"], p["url"], p["branch"]), ("gt:acme/handbook#7", "GT", f"{BASE}/acme/handbook/pulls/7", "DOCS-19-runbook"))
        self.assertEqual((p["category"], codes(p)), ("review", ["waiting"]))  # asked of ann, not looked yet: not ready

    def test_a_question_on_a_line_waits_for_me_until_resolved(self):  # PR-1, PR-2
        r = [review("ann", "COMMENT", 9, n=1)]
        self.assertIn("threads", codes(collect(reviews=r, on_lines=[said("ann", "Why this way?", 9)])))
        self.assertNotIn("threads", codes(collect(reviews=r, on_lines=[said("ann", "Why this way?", 9), said("me", "See the doc.", 10)])))
        self.assertNotIn("threads", codes(collect(reviews=r, on_lines=[said("ann", "Why this way?", 9, resolver={"login": "me"})])))

    def test_changes_asked_wait_until_gitea_marks_them_stale(self):  # PR-5
        self.assertEqual(codes(collect(reviews=[review("ann", "REQUEST_CHANGES", 9)]))[:1], ["changes"])
        stale = collect(reviews=[review("ann", "REQUEST_CHANGES", 9, stale=True)])
        self.assertNotIn("changes", codes(stale))
        self.assertNotIn("changes", codes(collect(reviews=[review("ann", "REQUEST_CHANGES", 9, dismissed=True)])))

    def test_a_red_status_and_a_conflict_wait_for_me(self):  # PR-6
        red = {"state": "failure", "statuses": [{"status": "failure", "context": "ci/build", "target_url": f"{BASE}/acme/handbook/actions/runs/4"}]}
        p = collect(reviews=[review("ann", "APPROVED", 9)], status=red)
        self.assertEqual((p["category"], codes(p)[0], p["checks"]), ("me", "ci_failed", "failed"))
        self.assertEqual([(b["conf_name"], b["state"]) for b in p["builds"]], [("ci/build", "failed")])
        self.assertIn("conflict", codes(collect(pull(mergeable=False), reviews=[review("ann", "APPROVED", 9)])))
        ok = collect(reviews=[review("ann", "APPROVED", 9)], status={"state": "success", "statuses": [{"status": "success", "context": "ci"}]})
        self.assertEqual((ok["category"], ok["checks"]), ("ready", "success"))

    def test_a_pull_request_i_review(self):  # PR-7: mine to look at; approved at the head: done
        p = collect(pull(requested_reviewers=[{"login": "me"}]), role="reviewer", author="ann")
        self.assertEqual((p["category"], codes(p)), ("me", ["not_looked"]))
        p = collect(pull(requested_reviewers=[]), reviews=[review("me", "APPROVED", 9)], role="reviewer", author="ann")
        self.assertEqual(p["category"], "done")

    def test_a_bot_does_not_ask(self):  # PR-3
        self.assertNotIn("threads", codes(collect(talk=[said("renovate-bot", "Can you look at the coverage?", 9)])))

    def test_a_remote_and_a_link_of_gitea(self):  # a session's repository by its remote; CARD-12: a pull request by its link
        with mock.patch.object(cfgmod, "sources", lambda kind, cfg=None: [{"url": BASE}] if kind == "gitea" else []):
            for url in (f"{BASE}/acme/handbook.git", "git@gitea.example.com:acme/handbook.git", "ssh://git@gitea.example.com:2222/acme/handbook.git"):
                self.assertEqual((links.gitea_of(url) or {}).get("path"), "acme/handbook", url)
            info = workspace.repo_of_url(f"{BASE}/acme/handbook/pulls/7")
            self.assertTrue(cfgmod.pr_re().fullmatch(f"{BASE}/acme/handbook/pulls/7"))
        self.assertEqual((info["host"], info["owner"], info["repo"], info["number"]), ("gt", "acme", "handbook", 7))
        self.assertEqual(links.browse_url(info, "DOCS-19"), f"{BASE}/acme/handbook/src/branch/DOCS-19")


if __name__ == "__main__":
    unittest.main()
