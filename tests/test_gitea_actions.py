"""CI-1..CI-6, CI-11, CI-13 on Gitea Actions (#223): a run in the common build form, what is read for it, and the off switch."""
import unittest
from unittest import mock

from home import TMP  # noqa: F401  first: the test home, before mycenter reads it
from mycenter.services import connections
from mycenter.sources import builds
from mycenter.sources.ci import gitea

NEVER = "1970-01-01T00:00:00Z"


def run(**kw):
    r = {"id": 6, "run_number": 6, "path": "tests.yml@refs/heads/PAY-420-retry", "head_branch": "PAY-420-retry", "status": "completed",
         "conclusion": "failure", "event": "push", "html_url": "https://gitea.example.com/acme/back-office/actions/runs/6",
         "trigger_actor": {"login": "you"}, "actor": {"login": "you"}, "created_at": "2026-12-15T16:50:40Z",
         "started_at": "2026-12-15T16:50:44Z", "completed_at": "2026-12-15T16:51:44Z"}
    r.update(kw)
    return r


class GiteaActions(unittest.TestCase):
    def test_a_run_is_a_build(self):  # CI-1, CI-3: its workflow is the configuration, named as the workflow says
        b = gitea.to_build(run(), "gitea.example.com", "acme/back-office", "main", {"tests.yml": "Tests"})
        self.assertEqual((b["src"], b["conf"], b["conf_name"], b["branch"], b["state"], b["number"], b["started_by"]),
                         ("gitea", "acme/back-office/tests.yml", "Tests", "PAY-420-retry", "failed", "6", "you"))
        self.assertEqual(gitea.to_build(run(), "c", "acme/back-office", "main")["conf_name"], "tests.yml", "a workflow only on a branch")

    def test_the_states_and_gitea_s_time_that_was_not(self):  # CI-3
        state = lambda **kw: gitea.to_build(run(**kw), "c", "r", "main")
        self.assertEqual(state(status="in_progress", conclusion=None)["state"], "running")
        q = state(status="queued", conclusion=None, started_at=NEVER, completed_at=NEVER)
        self.assertEqual((q["state"], q["started"], q["finished"]), ("queued", None, None))
        self.assertEqual(state(conclusion="success")["state"], "passed")
        self.assertEqual(state(conclusion="cancelled")["state"], "canceled")

    def test_a_pull_request_s_runs_are_its_checks(self):  # CI-9
        self.assertEqual([r["id"] for r in gitea.runs({"workflow_runs": [run(), run(id=7, event="pull_request")]})], [6])

    def test_what_is_read_for_my_session_branch(self):  # CI-5, CI-6: mine, my branch's, the default branch's last two
        asked = []

        def get(conf, path, timeout=30):
            asked.append(path)
            if path.endswith("/user"):
                return {"login": "you"}
            if path.endswith("/actions/workflows"):
                return {"workflows": [{"id": "tests.yml", "name": "Tests"}]}
            if "/runs" in path:
                return {"workflow_runs": [run()] if "branch=main" not in path else [run(id=2, head_branch="main", conclusion="success")]}
            return {"default_branch": "main"}
        with mock.patch.object(connections.gitea, "get", get):
            got = gitea.ADAPTER.builds({"url": "https://gitea.example.com", "token": "$T"}, [], [("acme/back-office", "PAY-420-retry")])
        self.assertEqual(asked, gitea.ADAPTER.requests({}, [], ["acme/back-office/tests.yml"], "you", [("acme/back-office", "PAY-420-retry")]))
        self.assertEqual(sorted((b["branch"], b["default_branch"]) for b in got["builds"]),
                         [("PAY-420-retry", False), ("PAY-420-retry", False), ("main", True)])

    def test_the_log_is_cut_at_the_runner_s_clean_up(self):  # CI-11: the step's output may come after its failure mark
        log = "⭐ Run Main Run the tests\n  ❌  Failure - Main Run the tests\nAssertionError: 0 != 2\nexit status 1\nCleaning up container for job unit\n🏁  Job failed"
        self.assertEqual(gitea.to_error(log).splitlines()[-2:], ["AssertionError: 0 != 2", "exit status 1"])

    def test_actions_go_by_the_gitea_source_and_its_switch(self):  # CI-13
        on, off = {"url": "https://gitea.example.com", "token": "$T"}, {"url": "https://git.acme.example", "token": "$T", "actions": False}
        with mock.patch.object(builds.cfgmod, "sources", lambda kind, cfg=None: [on, off] if kind == "gitea" else []):
            self.assertEqual([c["url"] for k, c in builds.connections() if k == "gitea"], ["https://gitea.example.com"])
        projects = [("https://gitea.example.com", "acme/back-office", "PAY-420"), ("https://gitlab.example.com", "acme/infra", "x")]
        self.assertEqual(builds.repos_of("gitea", on, [], projects), [("acme/back-office", "PAY-420")])


if __name__ == "__main__":
    unittest.main()
