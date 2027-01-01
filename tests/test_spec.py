"""The spec and the tests stay tied (docs/rules.md): every rule has a test that cites its ID, or is listed below with why
it has none; nothing cites a rule that does not exist; every Gaps row names a rule.

A test cites a rule by its ID anywhere in its text (a docstring or a comment by the test), as in "PR-5: changes
requested at the head wait for me". To cover a rule, write the test, cite the rule and take it off NOT_COVERED."""
import glob, os, re, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RULES = os.path.join(ROOT, "docs", "rules.md")
ID = r"(?:M|S|W|SRC|CONV|PR|CFG|CARD|MCP|RAD|MAIL|REC|DEMO|PANE|REL|CI|SEC|SPD|TEAMS|AG|CX|ACT|SUM|TURN|NOTE|ASG|ARCH)-\d+[a-z]?"

# Rules no test checks yet, and why. This list only shrinks: a rule gets a test, or the rule changes.
NOT_COVERED = {
    "W-5a": "a rule of what the board does not do (no code marks a task done): nothing to run",
    "DEMO-14": "the README's GIF, recorded by bin/tour.mjs before a release; its story (a task handed over) is checked by tests/browser_demo.mjs (DEMO-3)",
    "SRC-8": "a principle of the architecture: one pipeline for every source",
    "CFG-8": "the configure skill's behaviour (find, propose, ask): read in skills/configure/SKILL.md, no test runs Claude",
    **{f"RAD-{i}": "the Radar section is new (2026-12-01): its tests come with its code (gaps G29-G38)" for i in range(1, 14) if i not in (1, 2, 4, 5, 7, 8, 10, 12, 13)},
    **{f"RAD-11{c}": "how the page draws a row: words, time, items, colors, tails, tokens; checked by screenshots" for c in "bdef"},
    "RAD-8a": "a mail the user read is gone from the mailbox's unread list: nothing for the board to keep",
    "RAD-10c": "how the page draws the strip: checked by screenshots",
    "MAIL-3": "a mail as a row of the strip is any row (RAD-7, RAD-8); task_mail is the model check's new_task (RAD-4)",
    "MAIL-5": "a mail's menu and its session mark are any row's (RAD-7 \"In work\", RAD-11c)",
    "CI-14": "written with #178: the cards' chains as builds come later (gap G41)",
    "SEC-14": "a statement of what the board does not protect against: nothing to run",
    "CFG-9": "the configure skill's behaviour (plain words, before and after): read in its SKILL.md, no test runs Claude",
}


def rules():
    with open(RULES, encoding="utf-8") as f:
        return re.findall(r"^(?:### )?(" + ID + r")\.", f.read(), re.M)


def texts(*patterns):
    out = {}
    for p in patterns:
        for f in glob.glob(os.path.join(ROOT, p), recursive=True):
            if not os.path.isfile(f) or f.endswith((".png", ".pyc", ".gif")):
                continue
            with open(f, encoding="utf-8") as fh:
                out[os.path.relpath(f, ROOT)] = fh.read()
    return out


def cited(text):
    """The rule IDs a text names, ranges like CONV-1..CONV-3 counted whole."""
    out = set(re.findall(r"\b(" + ID + r")\b", text))
    for a, n1, n2 in re.findall(r"\b([A-Z]+)-(\d+)\.\.(?:[A-Z]+-)?(\d+)\b", text):
        out |= {f"{a}-{i}" for i in range(int(n1), int(n2) + 1)}
    return out


class Spec(unittest.TestCase):
    def setUp(self):
        self.rules = rules()
        self.tests = texts("tests/*.py", "tests/*.js", "tests/*.mjs")
        self.tests.pop(os.path.relpath(__file__, ROOT), None)  # its own list of rules without a test cites nothing
        self.code = texts("mycenter/**/*.py", "static/js/*.js", "static/js/state/*.js", "static/css/*.css", "static/index.html", "skills/*/SKILL.md",
                          "server.py", "bin/*", "hooks/*", "demo/**/*.json", "CLAUDE.md", "README.md", "CHANGELOG.md", "docs/*.md")
        self.code.pop(os.path.join("docs", "rules.md"), None)  # the spec itself: its rules name each other

    def test_rule_ids_are_unique(self):
        self.assertEqual(sorted({r for r in self.rules if self.rules.count(r) > 1}), [])

    def test_every_rule_has_a_test(self):
        by_tests = set().union(*map(cited, self.tests.values()))
        missing = [r for r in self.rules if r not in by_tests and r not in NOT_COVERED]
        self.assertEqual(missing, [], "write a test that cites the rule, or list it in NOT_COVERED with why")
        done = sorted(r for r in NOT_COVERED if r in by_tests)
        self.assertEqual(done, [], "a test cites these now: take them off NOT_COVERED")
        self.assertEqual(sorted(set(NOT_COVERED) - set(self.rules)), [], "NOT_COVERED names a rule that is gone")

    def test_nothing_cites_a_missing_rule(self):
        known, bad = set(self.rules), []
        for f, text in {**self.tests, **self.code}.items():
            bad += [f"{f}: {r}" for r in sorted(cited(text) - known)]
        self.assertEqual(bad, [])

    def test_rules_read_as_lists(self):
        """ARCH-16 (#783): a rule's lines under its ID line are a blank, a bullet (one sentence), a nested item or a
        table row, never a paragraph wrapped onto the next line; rules stand apart by a blank line."""
        with open(RULES, encoding="utf-8") as f:
            lines = f.read().split("\n")
        rule, bad = None, []
        for n, line in enumerate(lines, 1):
            if re.match(r"^" + ID + r"\. ", line):
                if rule and lines[n - 2].strip():
                    bad.append(f"{n}: {line[:20]} follows {rule} with no blank line")
                rule = line.split(".")[0]
            elif not line.strip() or line.startswith("#"):
                rule = None if line.startswith("#") else rule
            elif rule and not re.match(r"^(- |\s+(- |\d+\. )|\|)", line):
                bad.append(f"{n}: {rule}: a wrapped line: {line[:60]}")
        self.assertEqual(bad, [], "a rule's line is not a bullet, a nested item or a table row")

    def test_gaps_name_rules(self):
        with open(RULES, encoding="utf-8") as f:
            gaps = f.read().split("## Gaps", 1)[1]
        rows = re.findall(r"^\| (G\d+) \| ([^|]+) \|", gaps, re.M)
        bad = [g for g, rs in rows if not cited(rs) or cited(rs) - set(self.rules)]
        self.assertEqual(bad, [])

    def test_gaps_have_an_open_issue(self):
        """#614: each gap row names the issue that tracks it; a closed one (the gap is closed) fails bin/check_gaps.py,
        which CI runs against GitHub. Here: the table's form, and the check on a stand-in for GitHub."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("check_gaps", os.path.join(ROOT, "bin", "check_gaps.py"))
        cg = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cg)
        with open(RULES, encoding="utf-8") as f:
            text = f.read()
        self.assertTrue(cg.rows(text), "the gap table is read")
        self.assertEqual(cg.stale(text, lambda n: "OPEN"), [], "every row has its issue")
        fake = "## Gaps\n| # | Rule | Gap | Issue |\n| G1 | A-1 | x | #5 |\n| G2 | A-2 | y (#6) |\n| G3 | A-3 | z | #7 |\n"
        self.assertEqual(cg.stale(fake, {5: "CLOSED", 7: "OPEN"}.get),
                         ["G1: its issue #5 is closed: the gap is closed, take the row off", "G2: no tracking issue in the last column"])

    def test_the_check_catches_a_break(self):
        self.assertEqual(cited("CONV-1..CONV-3 and PR-5, not PR-"), {"CONV-1", "CONV-2", "CONV-3", "PR-5"})
        self.assertEqual(cited("as in CFG-1..3"), {"CFG-1", "CFG-2", "CFG-3"})


if __name__ == "__main__":
    unittest.main()
