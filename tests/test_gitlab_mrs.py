"""PR-1..PR-8 on GitLab: a merge request is a pull request; GitLab's own words decide what blocks the merge."""
import unittest
from unittest import mock

from home import TMP  # noqa: F401  first: the test home, before mycenter reads it
from mycenter.rules import turn
from mycenter.services import connections
from mycenter.sources import prs

TR = turn.Rules(bots=[r"\bbot\b"])
ISO = lambda h, m=0: f"2026-12-03T{h:02d}:{m:02d}:00.000Z"


def note(who, body, h, system=False, line=False):
    return {"author": {"username": who}, "body": body, "created_at": ISO(h), "system": system, "resolvable": line, "resolved": False}


def mr(**kw):
    x = {"id": 70, "iid": 3, "project_id": 77, "title": "OPS-1 Fix the alert", "source_branch": "OPS-1-fix", "sha": "ab12",
         "author": {"username": "me"}, "reviewers": [{"username": "ann", "name": "Ann"}], "draft": False,
         "created_at": ISO(7), "updated_at": ISO(12), "detailed_merge_status": "mergeable", "has_conflicts": False,
         "user_notes_count": 0, "web_url": "https://gitlab.example.com/acme/infra/-/merge_requests/3",
         "references": {"full": "acme/infra!3"}}
    x.update(kw)
    return x


def collect(m, discussions=(), pipeline=None, jobs=(), role="author", me="me"):
    def get(conn, path, timeout=30):
        if path.endswith("/discussions?per_page=100"):
            return list(discussions)
        if "/jobs?" in path:
            return list(jobs)
        return {"head_pipeline": pipeline, "detailed_merge_status": m["detailed_merge_status"]}
    prs._gl_cache.clear()
    with mock.patch.object(prs.objects.pulls, "gitlab", lambda conn, r, me: [m]), mock.patch.object(connections.gitlab, "get", get), \
            mock.patch.object(prs, "rules", lambda: {}):
        p = prs._gl_collect({"url": "https://gitlab.example.com"}, role, me, TR)[0]
    p["category"], p["reasons"] = (turn.my_pr if role == "author" else turn.review)(p, me)
    return p


def codes(p):
    return [r["code"] for r in p["reasons"]]


class MergeRequests(unittest.TestCase):
    def test_a_merge_request_is_a_pull_request(self):  # PR-1: its key, link, branch; named repo!iid on the page
        p = collect(mr())
        self.assertEqual((p["key"], p["src"], p["project"], p["repo"], p["id"], p["branch"]),
                         ("gl:acme/infra#3", "GL", "acme", "infra", 3, "OPS-1-fix"))

    def test_a_question_in_a_thread_waits_for_me(self):  # PR-1, PR-2
        d = [{"individual_note": False, "notes": [note("ann", "Why 5 minutes?", 9, line=True)]}]
        self.assertEqual((collect(mr(), d)["category"], codes(collect(mr(), d))[0]), ("me", "threads"))
        resolved = [{"individual_note": False, "notes": [dict(note("ann", "Why 5 minutes?", 9, line=True), resolved=True)]}]
        self.assertNotIn("threads", codes(collect(mr(), resolved)))

    def test_changes_at_the_head_wait_for_me_and_after_a_push_for_the_reviewer(self):  # PR-5
        asked = [{"individual_note": True, "notes": [note("ann", "requested changes", 9, system=True)]}]
        self.assertIn("changes", codes(collect(mr(detailed_merge_status="requested_changes"), asked)))
        pushed = asked + [{"individual_note": True, "notes": [note("me", "added 1 commit", 10, system=True)]}]
        p = collect(mr(detailed_merge_status="requested_changes"), pushed)
        self.assertNotIn("changes", codes(p))
        self.assertIn("rereview", codes(p))

    def test_a_failed_pipeline_waits_for_me_and_names_its_jobs(self):  # PR-6, CI-9
        p = collect(mr(detailed_merge_status="ci_must_pass"), pipeline={"id": 9, "status": "failed", "web_url": "u"},
                    jobs=[{"name": "terraform-plan", "web_url": "j"}])
        self.assertEqual((p["category"], p["checks"]), ("me", "failed"))
        self.assertEqual([(b["conf_name"], b["state"], b["url"]) for b in p["builds"]], [("terraform-plan", "failed", "j")])
        self.assertIn({"code": "ci_failed", "who": ["terraform-plan"]}, p["reasons"])
        running = collect(mr(detailed_merge_status="ci_still_running"), pipeline={"id": 9, "status": "running"})
        self.assertEqual(running["category"], "checks")

    def test_gitlab_says_what_blocks_the_merge(self):  # its detailed merge status
        self.assertEqual(collect(mr(detailed_merge_status="not_approved"))["blockers"], [{"kind": "approvals"}])
        self.assertIn("need_approvals", codes(collect(mr(detailed_merge_status="not_approved"))))
        self.assertIn("conflict", codes(collect(mr(detailed_merge_status="conflict", has_conflicts=True))))
        self.assertIn("behind", codes(collect(mr(detailed_merge_status="need_rebase"))))
        self.assertIsNone(collect(mr(detailed_merge_status="checking"))["can_merge"])
        approved = [{"individual_note": True, "notes": [note("ann", "approved this merge request", 9, system=True)]}]
        self.assertEqual(collect(mr(), approved)["category"], "ready")
        self.assertEqual(collect(mr(draft=True, detailed_merge_status="draft_status"))["category"], "incomplete")

    def test_a_merge_request_i_review(self):  # PR-7: mine to look at; approved at the head: done
        p = collect(mr(author={"username": "ann"}, reviewers=[{"username": "me", "name": "Me"}]), role="reviewer")
        self.assertEqual((p["category"], codes(p)), ("me", ["not_looked"]))
        mine = [{"individual_note": True, "notes": [note("me", "approved this merge request", 9, system=True)]}]
        p = collect(mr(author={"username": "ann"}, reviewers=[{"username": "me", "name": "Me"}]), mine, role="reviewer")
        self.assertEqual(p["category"], "done")

    def test_a_bot_does_not_ask(self):  # PR-3
        d = [{"individual_note": True, "notes": [note("project_77_bot_1a2b", "Can you look at the coverage?", 9)]}]
        self.assertNotIn("threads", codes(collect(mr(), d)))

    def test_the_link_of_a_merge_request(self):  # CARD-12: a merge request by its link
        from mycenter.sessions import links, workspace
        with mock.patch.object(links.cfgmod, "sources", lambda kind, cfg=None: [{"url": "https://gitlab.example.com"}] if kind == "gitlab" else []):
            info = workspace.repo_of_url("https://gitlab.example.com/acme/platform/infra/-/merge_requests/3")
        self.assertEqual((info["host"], info["owner"], info["repo"], info["number"]), ("gl", "acme/platform", "infra", 3))


if __name__ == "__main__":
    unittest.main()


class HalfAPoll(unittest.TestCase):
    def test_a_server_failing_halfway_gives_its_last_ones_whole(self):
        """#826: a server whose reviews' ask failed after its own ones answered gives its last known pull requests,
        whole: never those and a part of the new, twice; another server's answer is taken as it is."""
        from mycenter.services import connections
        a, b = {"url": "https://a.example.org", "me": "me"}, {"url": "https://b.example.org", "me": "me"}
        old = {"src": "GL", "key": "gl:a/x#1", "base": "https://a.example.org", "category": "waiting"}

        def collect(conn, role, me, tr):
            if conn is a and role == "reviewer":
                raise OSError("timed out")
            return [{"src": "GL", "key": conn["url"] + role, "base": conn["url"]}]
        with mock.patch.dict(prs._state, {"mine": [old], "reviews": []}), mock.patch.object(prs.cfgmod, "sources", return_value=[a, b]), \
                mock.patch.object(prs, "_gl_collect", side_effect=collect), mock.patch.object(connections.gitlab, "base", side_effect=lambda c: c["url"]), \
                mock.patch.object(prs.turn, "my_pr", return_value=("waiting", [])), mock.patch.object(prs.turn, "review", return_value=("me", [])):
            mine, reviews, errors = prs._poll_gl({}, None)
        self.assertEqual([p["key"] for p in mine], ["gl:a/x#1", "https://b.example.orgauthor"])
        self.assertEqual([p["key"] for p in reviews], ["https://b.example.orgreviewer"])
        self.assertEqual(len(errors), 1)
        self.assertIn("a.example.org", errors[0])


class TwoServers(unittest.TestCase):
    """#816: two GitLabs (or Gitea) with a project of the same path are two repositories: never one clone, one key."""
    A = {"host": "gl", "owner": "team", "repo": "service", "path": "team/service", "base": "https://gitlab-a.example.org"}
    B = {**A, "base": "https://gitlab-b.example.org"}

    def test_one_repository_only_on_one_server(self):
        from mycenter.sessions import workspace
        from mycenter.board import repos
        self.assertFalse(workspace.same_repo(self.A, self.B))
        self.assertTrue(workspace.same_repo(self.A, dict(self.A, base="https://GITLAB-A.example.org/")))
        self.assertTrue(workspace.same_repo(self.A, {k: v for k, v in self.A.items() if k != "base"}))  # one side unknown
        pr = {"src": "GL", "project": "team", "repo": "service", "path": "team/service", "base": "https://gitlab-b.example.org"}
        self.assertFalse(repos._same_repo(self.A, pr))
        self.assertTrue(repos._same_repo(self.B, pr))

    def test_keys_name_the_server_when_there_are_two(self):
        one = [{"url": "https://gitlab-a.example.org"}]
        with mock.patch.object(prs.cfgmod, "sources", return_value=one):
            self.assertEqual(prs._keyed("gl", "https://gitlab-a.example.org", "team/service#7"), "gl:team/service#7")  # as before
        two = one + [{"url": "https://gitlab-b.example.org"}]
        with mock.patch.object(prs.cfgmod, "sources", return_value=two):
            a = prs._keyed("gl", "https://gitlab-a.example.org", "team/service#7")
            b = prs._keyed("gl", "https://gitlab-b.example.org/", "team/service#7")
        self.assertNotEqual(a, b)
        self.assertEqual(b, "gl:gitlab-b.example.org/team/service#7")
