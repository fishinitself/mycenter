"""The dialogue checks' runner (bin/dialogues.py, #107): how it reads a dialogue, without a model."""
import importlib.util, os, random, shutil, unittest

from home import ROOT

spec = importlib.util.spec_from_file_location("dialogues", os.path.join(ROOT, "bin", "dialogues.py"))
dl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dl)


class Runner(unittest.TestCase):
    def test_a_question_is_the_turns_last_words(self):
        self.assertTrue(dl.asks("Found 3 PRs.\n\nShould I show the ones you review too?"))
        self.assertTrue(dl.asks("Which organizations? **"))
        self.assertFalse(dl.asks("Why? Because gh is logged in.\n\nDone: the board shows 3 PRs."))

    def test_answers_come_from_the_table(self):
        sc = {"answers": [{"if": "organi[sz]ation", "say": "All."}], "otherwise": "Yes."}
        self.assertEqual((dl.answer(sc, "Which organization?"), dl.answer(sc, "Go on?")), ("All.", "Yes."))

    def test_a_write_wants_a_read_after_it(self):  # CFG-22
        run = lambda *calls: {"calls": [{"call": c} for c in calls], "init_tools": {"duplicates": 0}, "questions": [], "texts": [], "start_config": {}}
        sc = {"expect": {"prs_mine_at_least": 1, "config": {"prs.github": {}}}}
        cfg, shown = {"prs": {"github": {}}}, {"prs": {"mine": [{"key": "gh:a/b#1"}]}, "tasks": {}}
        self.assertEqual(dl.judge(sc, run("board:github_prs_preview", "board:github_prs_apply", "board:github_prs_read"), cfg, shown), [])
        self.assertEqual(dl.judge(sc, run("Bash python3 bin/mcconfig.py patch --why x --wait"), cfg, shown), [])
        self.assertEqual(dl.judge(sc, run("board:github_prs_apply"), cfg, shown), ["no read after the last write"])
        self.assertEqual(dl.judge(sc, run("board:github_prs_apply", "board:github_prs_read  [refused or failed]"), cfg, shown), ["no read after the last write"])
        self.assertEqual(dl.judge(sc, run("board:github_prs_read"), {"prs": {}}, {"prs": {"mine": []}, "tasks": {}}),
                         ["the board shows 0 of my PRs, expected 1+", "config prs.github is None, expected {}"])

    def test_the_rest_of_the_config_stays(self):
        run = {"calls": [], "init_tools": None, "questions": [], "texts": ["It works."], "start_config": {"language": "en"}}
        shown = {"prs": {}, "tasks": {}}
        self.assertEqual(dl.judge({"expect": {"changes": ["theme"]}}, run, {"language": "en", "theme": "dark"}, shown), [])
        self.assertTrue(dl.judge({"expect": {"changes": ["theme"]}}, run, {"language": "ru", "theme": "dark"}, shown))
        self.assertEqual(dl.judge({"expect": {"changes_within": ["theme"]}}, run, {"language": "en"}, shown), [])
        self.assertTrue(dl.judge({"expect": {"changes_within": ["theme"]}}, run, {"language": "ru"}, shown))
        self.assertTrue(dl.judge({"expect": {"says": ["refused"]}}, run, {}, shown))
        self.assertEqual(dl.judge({}, run, {"gmail": [{"user": "a", "password": "keychain:x"}]}, shown), [])
        self.assertIn("gmail.0.password", dl.judge({}, run, {"gmail": [{"user": "a", "password": "written out"}]}, shown)[0])

    def test_a_list_holds_what_is_wanted(self):
        self.assertTrue(dl.has({"picker": [{"show": "mine"}]}, {"picker": [{"show": "sprint"}, {"show": "mine", "title": "x"}]}))
        self.assertFalse(dl.has({"picker": [{"show": "mine"}]}, {"picker": [{"show": "sprint"}]}))

    def test_nothing_of_the_users_reaches_a_run(self):  # the environment's logins stay out of the board and the session
        for k in ("JAVA_PAS", "GH_TOKEN", "AWS_SECRET_ACCESS_KEY", "CLAUDE_CODE_MESSAGING_TOKEN", "MYCENTER_HOME"):
            self.assertFalse(dl.KEEP.match(k) or dl.KEEP_CLAUDE.match(k), k)
        for k in ("HOME", "PATH", "LC_ALL"):
            self.assertTrue(dl.KEEP.match(k), k)

    def test_the_scenarios_read(self):
        import glob, json
        for p in glob.glob(os.path.join(ROOT, "tests", "dialogues", "*.json")):
            with open(p, encoding="utf-8") as f:
                sc = json.load(f)
            self.assertTrue(sc["say"] and isinstance(sc["config"], dict) and sc["expect"] and sc["replay"], p)

    def test_the_worlds_gh_is_logged_in(self):  # the scenarios start with gh logged in, as the world's user
        from mycenter.board import demo_cli
        out, code = demo_cli.GH({"github": {"me": "you", "prs": []}}, 0).run(["auth", "status"])
        self.assertEqual(code, 0)
        self.assertIn("Logged in to github.com account you", out)


@unittest.skipIf(os.name == "nt" or not shutil.which("git"), "the demo's world needs a POSIX shell and git")
class Replay(unittest.TestCase):
    """The scenarios' recorded calls against a real test board: the tools of a setup work together, with no model."""
    def scenario(self, name):
        port = random.randrange(20000, 30000)
        while not all(dl.free(port + n) for n in range(3)):
            port += 3
        run = dl.run_one(os.path.join(ROOT, "tests", "dialogues", name + ".json"), None, port, again=True)
        self.assertEqual(run["missed"], [])

    def test_github_prs(self):
        self.scenario("github_prs")

    def test_theme(self):
        self.scenario("theme")

    def test_jira_tasks(self):
        self.scenario("jira_tasks")

    def test_gmail_second(self):
        self.scenario("gmail_second")


if __name__ == "__main__":
    unittest.main()
