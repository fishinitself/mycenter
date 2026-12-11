"""The dialogue checks' runner (bin/dialogues.py, #107): how it reads a dialogue, without a model."""
import importlib.util, os, subprocess, sys, unittest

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
        run = lambda *calls: {"calls": [{"call": c} for c in calls], "init_tools": {"duplicates": 0}}
        sc = {"expect": {"prs_mine_at_least": 1, "config": {"prs.github": {}}}}
        cfg, prs = {"prs": {"github": {}}}, {"mine": [{"key": "gh:a/b#1"}]}
        self.assertEqual(dl.judge(sc, run("board:github_prs_preview", "board:github_prs_apply", "board:github_prs_read"), cfg, prs), [])
        self.assertEqual(dl.judge(sc, run("Bash python3 bin/mcconfig.py patch --why x --wait"), cfg, prs), [])
        self.assertEqual(dl.judge(sc, run("board:github_prs_apply"), cfg, prs), ["no read after the last write"])
        self.assertEqual(dl.judge(sc, run("board:github_prs_read"), {"prs": {}}, {"mine": []}),
                         ["the board shows 0 of my PRs, expected 1+", "config prs.github is None, expected {}"])

    def test_the_scenarios_read(self):
        import glob, json
        for p in glob.glob(os.path.join(ROOT, "tests", "dialogues", "*.json")):
            with open(p, encoding="utf-8") as f:
                sc = json.load(f)
            self.assertTrue(sc["say"] and isinstance(sc["config"], dict) and sc["expect"], p)

    def test_the_worlds_gh_is_logged_in(self):  # the scenarios start with gh logged in, as the world's user
        from mycenter.board import demo_cli
        out, code = demo_cli.GH({"github": {"me": "you", "prs": []}}, 0).run(["auth", "status"])
        self.assertEqual(code, 0)
        self.assertIn("Logged in to github.com account you", out)


if __name__ == "__main__":
    unittest.main()
