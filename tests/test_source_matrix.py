"""SRC-4, SRC-13 (#468, #469): every source kind of the config has its place for lists, as AG-7 holds every agent to
every feature. The rows come from the config's source kinds and from the registry of list sources; each kind is a list
source with every part, a kind SRC-13 (or MAIL-6) leaves out, or a gap of the spec's Gaps. A source added to the config
or to the registry with no place, or a list source missing a part, fails here."""
import json, os, re, unittest
from unittest import mock

from home import ROOT, TMP  # noqa: F401  first: the test home, before mycenter reads it
from mycenter.board import cfgtools
from mycenter.settings import config as cfgmod
from mycenter.sources import choices, lists, objects, querywriter

RULES = open(os.path.join(ROOT, "docs", "rules.md"), encoding="utf-8").read()
SETTINGS_JS = open(os.path.join(ROOT, "static", "js", "settings.js"), encoding="utf-8").read()
I18N_JS = open(os.path.join(ROOT, "static", "js", "i18n.js"), encoding="utf-8").read()
CONF_MD = open(os.path.join(ROOT, "docs", "configuration.md"), encoding="utf-8").read()
with open(os.path.join(ROOT, "mycenter", "settings", "reference.json"), encoding="utf-8") as f:
    REFERENCE = json.load(f)

# Kinds that are no list source, and the rule that says so.
LEFT_OUT = {"gmail": "MAIL-6", "exchange": "MAIL-6", "ical": "SRC-13", "teamcity": "SRC-13", "jenkins": "SRC-13"}
# Kinds a list cannot read yet: the gap that says so, and the name it is called there.
GAPS = {"gitea": ("G50", "Gitea"), "teams": ("G50", "Teams")}
# A list source's optional part it does not have yet: the gap that says so.
PART_GAPS = {("slack", "waits"): "G51", ("linear", "waits"): "G51", ("bitbucket", "choices"): "G51"}


def gap_row(g):
    m = re.search(rf"^\| {g} \| ([^|]+) \| (.+) \|$", RULES, re.M)
    return m and (m[1], m[2])


class EveryKind(unittest.TestCase):
    def test_every_kind_has_one_place(self):  # SRC-13
        for kind in cfgmod.SOURCE_KINDS:
            with self.subTest(kind):
                places = [kind in lists.REGISTRY, kind in LEFT_OUT, kind in GAPS]
                self.assertEqual(places.count(True), 1, f"{kind}: a list source, left out by a rule, or a gap")
        self.assertEqual(set(lists.REGISTRY) - set(cfgmod.SOURCE_KINDS), set(), "a list source the config does not know")

    def test_the_rules_and_gaps_say_so(self):
        for kind, rule in LEFT_OUT.items():
            with self.subTest(kind):
                self.assertTrue(re.search(rf"^{rule}\. ", RULES, re.M), f"{kind} is left out by {rule}, which the spec has")
        for kind, (g, name) in GAPS.items():
            with self.subTest(kind):
                row = gap_row(g)
                self.assertTrue(row, f"{g} is a row of the spec's Gaps")
                self.assertIn("SRC-13", row[0])
                self.assertIn(name, row[1])
        for (src, part), g in PART_GAPS.items():
            with self.subTest(f"{src}:{part}"):
                row = gap_row(g)
                self.assertTrue(row and "SRC-13" in row[0], g)
                self.assertIn(lists.REGISTRY[src].label, row[1])


class EveryPart(unittest.TestCase):
    """SRC-13: a list source registered once has every part, and nothing else names the sources."""

    def test_a_list_source_has_every_part(self):
        tools = json.dumps(cfgtools.tools())
        writer_on = {n for n in lists.REGISTRY}
        for n, s in lists.REGISTRY.items():
            with self.subTest(n):
                self.assertEqual(list(s.match)[0], n, "SRC-4: the first key is the source's own query, named after it")
                self.assertIs(lists.SOURCES[n], s.read)
                self.assertTrue(set(s.asks) <= set(s.match), "the keys that ask it are its own")
                for k in s.match:
                    self.assertIn(k, cfgtools.MATCH)
                    self.assertIn(f'"{k}"', tools, "the tools' schema offers it")
                    self.assertIn(k, CONF_MD, "docs/configuration.md names it")
                w = re.search(rf'W\("match\.{n}", "(\w+)", "\w+", \{{hint: "(\w+)"', SETTINGS_JS)
                self.assertTrue(w, f"Settings → Lists has a field for {n}")
                for key in w.groups():
                    self.assertEqual(I18N_JS.count(f"{key}: "), 4, f"{key} in each language")
                self.assertIn(f"lists[].match.{n}", REFERENCE["entries"])
                self.assertTrue(querywriter.SYNTAX.get(n), "the query writer is told its syntax")
                self.assertTrue(callable(s.connected))
                self.assertIn(n, writer_on)
                for part, has in (("waits", n in lists.WAITS), ("choices", n in choices.SOURCES)):
                    if not has:
                        self.assertIn((n, part), PART_GAPS, f"{n} has no {part}: a gap, or the part")
                    else:
                        self.assertNotIn((n, part), PART_GAPS, f"{n} has {part} now: take it out of the gaps")

    def test_the_settings_page_names_no_source(self):  # SRC-13: Settings → Lists reads them from the registry
        from mycenter.board import configure
        got = configure.settings_view()["list_sources"]
        self.assertEqual([x["name"] for x in got], list(lists.REGISTRY))
        self.assertEqual(got[1]["asks"], ["github", "github_project"])
        with mock.patch.object(lists.REGISTRY["slack"], "connected", lambda: False), mock.patch.object(lists.REGISTRY["jira"], "connected", lambda: True):
            on = {x["name"]: x["connected"] for x in configure.settings_view()["list_sources"]}
        self.assertEqual((on["jira"], on["slack"]), (True, False), "CFG-30: the editor offers the connected sources as chips")
        for name in ("Jira", "GitHub", "Slack", "Linear", "GitLab", "Bitbucket"):
            self.assertNotIn(f'["{name.lower()}", "{name}"]', SETTINGS_JS, "a list of sources written by hand")

    def test_the_query_writer_asks_the_registry(self):
        with mock.patch.dict(lists.REGISTRY, {"x": lists.ListSource("x", "X", lambda l: [], {"x": {}}, "X's", lambda: ["on"])}):
            self.assertEqual(querywriter.connected().get("x"), ["on"])

    def test_a_list_asks_the_sources_its_keys_name(self):
        self.assertTrue(lists._uses({"match": {"bitbucket": "role=AUTHOR"}}, "bitbucket"))
        self.assertFalse(lists._uses({"match": {"bitbucket": "  "}}, "bitbucket"))


class BitbucketLists(unittest.TestCase):
    """SRC-4, SRC-13: a Bitbucket list's query is Bitbucket's own REST filters, sent as written."""

    def test_the_filters(self):
        self.assertEqual(lists.bb_query("role=author"), (None, {"role": "AUTHOR", "state": "OPEN"}))
        self.assertEqual(lists.bb_query("role=REVIEWER&participantStatus=UNAPPROVED&state=all"),
                         (None, {"role": "REVIEWER", "participantStatus": "UNAPPROVED"}))  # the dashboard: no state is every state
        self.assertEqual(lists.bb_query("project=PAY&repo=payments-api&filterText=retry&state=ALL"),
                         (("PAY", "payments-api"), {"filterText": "retry", "state": "ALL"}))
        for bad in ("", "state=OPEN", "project=PAY", "role=OWNER", "role=AUTHOR&filterText=x", "project=P&repo=r&role=AUTHOR&nope=1"):
            with self.subTest(bad), self.assertRaises(ValueError):
                lists.bb_query(bad)

    def test_the_object_source_asks_bitbucket(self):  # SRC-9: the list asks the object source, which asks Bitbucket
        asked = []
        with mock.patch.object(objects.connections.bitbucket, "paged", lambda path, cap=500: asked.append((path, cap)) or []):
            objects.pulls.bitbucket_find(None, {"role": "AUTHOR", "state": "OPEN"}, 30)
            objects.pulls.bitbucket_find(("PAY", "pay api"), {"filterText": "a b"}, 5)
        self.assertEqual(asked, [("/rest/api/1.0/dashboard/pull-requests?role=AUTHOR&state=OPEN", 30),
                                 ("/rest/api/1.0/projects/PAY/repos/pay%20api/pull-requests?filterText=a+b", 5)])

    def test_on_the_recorded_bitbucket(self):  # DEMO-12: the real Bitbucket's answer (8.19), as the list reads it
        from mycenter.services import connections
        from mycenter.services.kinds import base as kbase, bitbucket as kbitbucket
        base = os.path.join(ROOT, "tests", "recorded", "bitbucket")
        by = {}
        for f in sorted(os.listdir(base)):
            with open(os.path.join(base, f), encoding="utf-8") as fh:
                r = json.load(fh)
            by[r["request"]] = r["answer"]
        conf = {"url": "http://localhost:7990", "user": "you", "password": "recorded"}
        with mock.patch.object(kbase, "rest", lambda c, path, timeout=30: by[path]), \
                mock.patch.object(kbitbucket.Bitbucket, "conf", lambda _self: conf):
            got = lists.bitbucket({"title": "Mine", "match": {"bitbucket": "role=AUTHOR"}})
        real = by["/rest/api/1.0/dashboard/pull-requests?role=AUTHOR&state=OPEN&start=0&limit=100"]["values"]
        self.assertEqual(sorted(i["title"] for i in got), sorted(p["title"] for p in real))
        one = got[0]
        self.assertEqual(one["src"], "bitbucket")
        self.assertTrue(one["id"].startswith("bb:http") and one["url"] in one["id"])
        self.assertRegex(one["key"], r"^[\w.-]+#\d+$")
        self.assertRegex(one["where"], r"^\w+/[\w.-]+$")
        self.assertRegex(one["updated"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d$")  # the lists' times (_ts), not milliseconds
        self.assertGreater(lists._ts(one["updated"]), 1.6e9)
        self.assertEqual(one["status"], "Open")
        self.assertTrue(any(i["comments"] for i in got), "Bitbucket's count of comments")

    def test_not_connected_is_the_lists_error(self):  # SRC-10: the source's own error
        from mycenter.services import connections
        from mycenter.services.kinds import base as kbase, bitbucket as kbitbucket
        with mock.patch.object(kbitbucket.Bitbucket, "conf", lambda _self: None), self.assertRaises(RuntimeError):
            lists.bitbucket({"title": "x", "match": {"bitbucket": "role=AUTHOR"}})
        self.assertEqual(lists.bitbucket({"title": "x", "match": {"jira": "a"}}), [])



MINE = {"url": "https://bb.example/projects/PAY/repos/api/pull-requests/7", "role": "author", "category": "review", "author": "me",
        "reasons": [{"code": "waiting", "who": ["Leo", "Sam"]}]}
REVIEW = {"url": "https://github.com/acme/api/pull/9", "role": "reviewer", "category": "me", "author": "maya",
          "reasons": [{"code": "requested"}]}


def snap(*prs):
    return {"mine": [p for p in prs if p["role"] == "author"], "reviews": [p for p in prs if p["role"] == "reviewer"], "ts": 1}


class MyPullRequests(unittest.TestCase):
    """SRC-14 (#470): a pull request the board reads is judged in every list as the Radar judges it; the ready-made list
    "My pull requests" shows mine in every connected source, by whom each waits for."""

    def test_judged_as_the_radar_judges_it(self):
        from mycenter.sources import prs
        it = {"id": "bb:x", "url": MINE["url"] + "/", "src": "bitbucket"}
        with mock.patch.object(prs, "snapshot", lambda: snap(MINE, REVIEW)):
            v = lists.WAITS["bitbucket"](it)
            r = lists.WAITS["github"]({"id": "gh:x", "url": REVIEW["url"], "src": "github", "_raw": {}})
            none = lists.WAITS["gitlab"]({"id": "gl:x", "url": "https://gitlab.example/a/-/issues/1", "src": "gitlab"})
        self.assertEqual((v["verdict"], v["who"]), ("pr_review", "Leo, Sam"))
        self.assertEqual(v["pr"], {"role": "author", "category": "review", "reasons": MINE["reasons"], "author": "me"})
        self.assertEqual(r["verdict"], "pr_me", "never 'waits': the Radar has it already")
        self.assertIsNone(none, "an issue, or a pull request the board does not read: no judgment of the pull requests")
        with mock.patch.object(prs, "snapshot", lambda: {**snap(MINE), "ts": 0}):
            self.assertIsNone(lists.WAITS["bitbucket"](it), "not read yet: no judgment rather than a wrong one")
        out = lists.item("l0", {"title": "Mine"}, {**it, "key": "api#7", "title": "T", "where": "PAY/api", "status": "Open",
                                                   "updated": None}, None, v, "pr_others")
        self.assertEqual(out["pr"]["category"], "review")
        self.assertFalse(out["urgent"])

    def test_github_keeps_its_own_judgment_for_the_rest(self):
        with mock.patch.object(lists, "_waits_pr", lambda it, lst=None: None), \
                mock.patch.object(lists, "_waits_github", lambda it, lst=None: {"verdict": "mine"}):
            self.assertEqual(lists.WAITS["github"]({"url": "u"}), {"verdict": "mine"})

    def test_the_ready_made_list(self):
        on = {"bitbucket": ["https://bb"], "github": True, "gitlab": None}
        with mock.patch.dict(lists.REGISTRY, {n: mock.Mock(wraps=s, connected=(lambda n=n: on.get(n))) for n, s in lists.REGISTRY.items()}):
            p = lists.prs_preset()
            with mock.patch.object(lists, "lists", lambda: []):
                offered = lists.presets()
            with mock.patch.object(lists, "lists", lambda: [{"title": "Mine", "preset": "prs"}]):
                again = lists.presets()
        self.assertEqual(p["preset"], "prs")
        self.assertEqual(p["match"], {"bitbucket": "role=AUTHOR", "github": "is:pr is:open author:@me archived:false"},
                         "only the connected sources, each in its own words (SRC-4)")
        self.assertEqual(offered, [p])
        self.assertEqual(again, [], "offered once")
        with mock.patch.dict(lists.REGISTRY, {n: mock.Mock(wraps=s, connected=lambda: None) for n, s in lists.REGISTRY.items()}):
            self.assertIsNone(lists.prs_preset())

    def test_its_pills(self):
        p = lists.prs_list({"bitbucket": "role=AUTHOR"}, "en")
        compiled = lists.compile_rules(p["rules"])
        where = lambda verdict: lists.place(p, {"title": "t", "status": "Open"}, None, verdict and {"verdict": verdict}, compiled)[0]
        self.assertEqual([where(v) for v in ("pr_me", "pr_incomplete", "pr_review", "pr_checks", "pr_ready", None)],
                         ["pr_me", "pr_me", "pr_others", "pr_others", "pr_ready", ""])
        groups, labels, named = ["l0"], {"l0": p["title"]}, {}
        lists.arrange("l0", p, [], compiled, groups, labels, named)
        self.assertEqual([labels[g] for g in groups[1:]], ["My pull requests: waiting for me", "My pull requests: waiting for others",
                                                           "My pull requests: ready to merge"])
        self.assertEqual(p["news"], {"new": False, "comments": True, "status": True})

    def test_judged_again_when_the_pull_requests_are_read(self):  # nothing fetched: from what the last poll found
        from mycenter.sources import prs
        p = lists.prs_list({"bitbucket": "role=AUTHOR"}, "en")
        it = {"id": "bb:x", "url": MINE["url"], "src": "bitbucket", "key": "api#7", "title": "T", "where": "PAY/api", "status": "Open",
              "updated": None, "comments": 0}
        groups, labels, named = ["l0"], {"l0": p["title"]}, {}
        first = lists.arrange("l0", p, [(it, None, None)], lists.compile_rules(p["rules"]), groups, labels, named)
        keep_state, keep_found = dict(lists._state), dict(lists._found)
        try:
            lists._state.update(items=first, groups=groups, labels=labels, named=named)
            lists._found.clear()
            lists._found[p["title"]] = {"match": p["match"], "items": [(it, None, None)], "verdicts": True, "ts": 1}
            with mock.patch.object(lists, "lists", lambda: [p]), mock.patch.object(prs, "snapshot", lambda: snap(MINE)):
                self.assertTrue(lists.rejudge())
                self.assertFalse(lists.rejudge(), "the same judgment: nothing placed again")
            self.assertEqual([x["group"] for x in first], ["l0"], "before: not judged, in the list's own pill")
            self.assertEqual([(x["group"], x["pr"]["category"]) for x in lists._state["items"]], [("l0:pr-others", "review")])
            self.assertIn("l0:pr-others", lists._state["groups"])
        finally:
            lists._state.clear(); lists._state.update(keep_state)
            lists._found.clear(); lists._found.update(keep_found)

    def test_reading_the_pull_requests_judges_the_lists_again(self):
        import threading
        from mycenter.sources import prs
        done = threading.Event()
        with mock.patch.object(lists, "rejudge", done.set):
            prs._merge([], [], [])
            self.assertTrue(done.wait(5))

    def test_the_choices_offer_it(self):
        with mock.patch.object(choices, "SOURCES", {}), mock.patch.object(lists, "presets", lambda: [{"preset": "prs"}]):
            self.assertEqual(choices.choices()["presets"], [{"preset": "prs"}])
            self.assertNotIn("presets", choices.choices("jira"))


if __name__ == "__main__":
    unittest.main()
