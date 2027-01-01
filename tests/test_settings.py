"""mycenter/settings: secrets, the sources' config shapes, the config gate.
Run: python3 -m unittest discover -s tests"""
import json, os, shutil, subprocess, sys, time, unittest
from unittest import mock

import home  # noqa: F401  (first: the test home, before mycenter reads it)
from home import ROOT
from mycenter.settings import config, i18n
from mycenter.rules import attention  # noqa: F401  (these register their config checks and conversions, as on the board)
from mycenter.sources import lists, mail, tasks  # noqa: F401


class Secrets(unittest.TestCase):
    """user/password values: the value itself, $NAME from the environment, keychain:NAME from the OS keychain."""

    def setUp(self):
        config._keychain.clear()

    def test_value_and_env(self):
        os.environ["MC_TEST_SECRET"] = "s3"
        self.assertEqual(config.secret("plain"), "plain")
        self.assertEqual(config.secret("$MC_TEST_SECRET"), "s3")
        self.assertEqual(config.secret("${MC_TEST_SECRET}"), "s3")
        self.assertEqual(config.secret("$$literal"), "$literal")

    def test_keychain_lookup_is_cached(self):
        calls = []

        def run(cmd, **kw):
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, stdout="pw\n", stderr="")
        real, real_which = config.subprocess.run, config.shutil.which
        config.subprocess.run, config.shutil.which = run, lambda name: "/usr/bin/" + name
        try:
            self.assertEqual(config.secret("keychain:mc-test"), "pw")
            self.assertEqual(config.secret("keychain:mc-test"), "pw")
        finally:
            config.subprocess.run, config.shutil.which = real, real_which
        if sys.platform in ("darwin", "linux"):
            self.assertEqual(len(calls), 1)
            self.assertIn("mc-test", calls[0])

    def test_missing_keychain_entry_is_looked_up_again(self):
        out = ["", "pw"]

        def run(cmd, **kw):
            v = out.pop(0)
            return subprocess.CompletedProcess(cmd, 0 if v else 44, stdout=v + "\n" if v else "", stderr="")
        real, real_which = config.subprocess.run, config.shutil.which
        config.subprocess.run, config.shutil.which = run, lambda name: "/usr/bin/" + name
        try:
            if sys.platform in ("darwin", "linux"):
                self.assertEqual(config.secret("keychain:mc-later"), "")  # not stored yet
                self.assertEqual(config.secret("keychain:mc-later"), "pw")  # stored meanwhile: found at once
        finally:
            config.subprocess.run, config.shutil.which = real, real_which

    def test_missing_keychain_entry(self):
        self.assertEqual(config.secret("keychain:mycenter-test-no-such-entry"), "")

    def test_missing_creds_name_the_reference(self):
        with self.assertRaises(i18n.UserError) as cm:
            config.creds({"user": "me", "password": "keychain:mycenter-test-no-such-entry"})
        self.assertIn("keychain:mycenter-test-no-such-entry", cm.exception.render("en"))


class Sources(unittest.TestCase):
    """config.sources(kind): one object, a list, null, or switched off with "enabled": false."""

    def test_shapes(self):
        cfg = {"teamcity": {"url": "a"}, "jira": [{"url": "j1"}, {"url": "j2", "enabled": False}],
               "bitbucket": None, "exchange": {"ews_url": "e", "enabled": False}}
        self.assertEqual(config.sources("teamcity", cfg), [{"url": "a"}])
        self.assertEqual([j["url"] for j in config.sources("jira", cfg)], ["j1"])
        self.assertEqual(config.sources("bitbucket", cfg), [])
        self.assertIsNone(config.source("exchange", cfg))
        self.assertEqual(config.sources("github", {"github": [{"cli": "gh"}, {"cli": "gh2"}]})[1]["cli"], "gh2")


class ConfGate(unittest.TestCase):
    """Claude's way to the config: secrets hidden and kept, references only, checks, history and undo, conflicts."""

    def setUp(self):
        from mycenter.settings import confgate
        self.g = confgate
        self.saved = config.user_config()
        shutil.rmtree(confgate.HIST, ignore_errors=True)
        config.save_user_config({"jira": [{"url": "https://j.example.com", "user": "ann", "password": "s3cret"},
                                          {"url": "https://k.example.com", "user": "bob", "password": "keychain:k"}],
                                 "ical": [{"url": "https://calendar.google.com/private-abc/basic.ics"}],
                                 "mail": {"rules": [{"from": "github", "action": "normal"}]}})

    def tearDown(self):
        config.save_user_config(self.saved)
        shutil.rmtree(self.g.HIST, ignore_errors=True)

    def test_redact(self):  # CFG-4, SEC-6: Claude never sees a secret
        r = self.g.redact(config.user_config())
        self.assertEqual(r["jira"][0]["password"], "***")
        self.assertEqual(r["jira"][1]["password"], "keychain:k")  # a reference is not a secret
        self.assertEqual(r["ical"][0]["url"], "https://calendar.google.com/***")
        self.assertNotIn("s3cret", json.dumps(r))

    def test_patch_keeps_secrets(self):
        view = self.g.redact(config.user_config())
        jira = list(reversed(view["jira"]))  # the list comes back reordered, masks and all
        jira.append({"url": "https://new.example.com", "user": "cy", "password": "$NEW_PASS"})
        r = self.g.patch({"jira": jira, "mail": {"unread_limit": 50}}, "add a Jira", base=self.g.version())
        cfg = config.user_config()
        self.assertEqual([j["password"] for j in cfg["jira"]], ["keychain:k", "s3cret", "$NEW_PASS"])
        self.assertEqual(cfg["ical"][0]["url"], "https://calendar.google.com/private-abc/basic.ics")
        self.assertNotIn("rules", cfg["mail"])  # an old mail.rules is stored as what is left of it (MAIL-6): no rules
        self.assertFalse([x for x in cfg.get("lists") or [] if x.get("preset") == "mail"])
        self.assertTrue(r["changes"] and r["id"])
        self.assertNotIn("s3cret", json.dumps(r))

    def test_refusals(self):
        with self.assertRaises(self.g.Refused):  # a secret as a value
            self.g.patch({"jira": [{"url": "https://x", "password": "plain"}]}, "x")
        with self.assertRaises(self.g.Refused):  # no reason
            self.g.patch({"theme": "dark"}, "")
        with self.assertRaises(self.g.Refused):  # a typo in a top-level key
            self.g.patch({"thme": "dark"}, "x")
        with self.assertRaises(self.g.Conflict):
            self.g.patch({"theme": "dark"}, "x", base="0000")
        with self.assertRaises(self.g.Refused):  # a masked secret with nothing to keep
            self.g.patch({"bitbucket": {"url": "https://b", "password": "***"}}, "x")

    def test_a_change_by_hand_is_in_the_history(self):  # CFG-12
        import os, time
        self.g.patch({"theme": "dark"}, "dark theme")
        cfg = config.user_config()
        config.save_user_config({**cfg, "theme": "light", "open_in": "tmux"})  # by hand, as an editor would
        os.utime(config.PATH, (time.time() + 5, time.time() + 5))  # a later time even on a coarse clock
        top = self.g.history(5)[0]
        self.assertEqual(top["who"], "by hand")
        self.assertIn("open_in", [c["path"] for c in top["changes"]])
        self.assertEqual(self.g.history(5)[0]["id"], top["id"])  # once
        self.g.patch({"mail": {"unread_limit": 9}}, "fewer unread")
        self.g.undo()  # undoing the later change keeps the hand edit
        self.assertEqual(config.user_config()["open_in"], "tmux")
        self.g.undo(top["id"])  # and the hand edit itself is undone like any other
        self.assertEqual(config.user_config()["theme"], "dark")
        self.assertNotIn("open_in", config.user_config())
        config.save_user_config({**config.user_config(), "open_in": "iterm"})  # by hand, and a save right after it
        os.utime(config.PATH, (time.time() + 9, time.time() + 9))
        self.g.patch({"mail": {"unread_limit": 7}}, "fewer unread")
        self.g.undo()
        self.assertEqual(config.user_config()["open_in"], "iterm")

    def test_scrub(self):
        err = {"errors": ["fetch https://calendar.google.com/private-abc/basic.ics failed", "login ann/s3cret refused"]}
        out = json.dumps(self.g.scrub(err))
        self.assertNotIn("s3cret", out)
        self.assertNotIn("private-abc", out)

    def test_validate(self):
        probs = self.g.validate({"mail": {"robot_patterns": ["a("]}, "jira": [{}]})
        paths = {p["path"] for p in probs}
        self.assertTrue({"mail.robot_patterns", "jira[0].url"} <= paths)

    def test_undo_the_change_named_in_one_tick(self):  # CFG-10: two changes in one clock tick (Windows): each undone as named
        from unittest import mock
        with mock.patch.object(self.g.time, "time", return_value=1_800_000_000.123456):
            self.g.patch({"theme": "dark"}, "dark theme")
            self.g.patch({"language": "en"}, "english")
        h = self.g.history()
        self.assertNotEqual(h[0]["id"], h[1]["id"])
        self.g.undo(h[1]["id"])  # "dark theme" itself, not "english"
        self.assertNotIn("theme", config.user_config())
        self.assertEqual(config.user_config()["language"], "en")

    def test_undo_keeps_later_changes(self):  # CFG-20: undo takes back one change; later ones stay or refuse it
        self.g.patch({"theme": "dark", "mail": {"unread_limit": 7}}, "dark and fewer")
        first = self.g.history()[0]["id"]
        self.g.patch({"language": "en", "mail": {"interval": 120}}, "english, slower mail")
        self.g.undo(first)
        c = config.user_config()
        self.assertNotIn("theme", c)
        self.assertEqual((c["language"], c["mail"].get("interval"), c["mail"].get("unread_limit")), ("en", 120, None))
        self.g.patch({"theme": "light"}, "light")
        light = self.g.history()[0]["id"]
        self.g.patch({"theme": "comic"}, "comic")
        with self.assertRaises(self.g.Refused) as e:  # a later change touched the theme
            self.g.undo(light)
        self.assertIn("theme", str(e.exception))
        self.assertEqual(config.user_config()["theme"], "comic")
        self.g.rollback(light)  # the whole config before "light": the later "comic" goes too
        self.assertNotIn("theme", config.user_config())
        self.assertEqual(config.user_config()["language"], "en")

    def test_undo_one_item_of_a_list(self):  # CFG-20: lists item by item while their length is the same
        self.g.patch({"roots": ["~/a", "~/b"]}, "two roots")
        self.g.patch({"roots": ["~/a2", "~/b"]}, "first root")
        first = self.g.history()[0]["id"]
        self.g.patch({"roots": ["~/a2", "~/b2"]}, "second root")
        self.g.undo(first)
        self.assertEqual(config.user_config()["roots"], ["~/a", "~/b2"])
        self.g.patch({"roots": ["~/a", "~/b2", "~/c"]}, "third root")
        with self.assertRaises(self.g.Refused):  # the length changed later: the list is one setting
            self.g.undo(first)

    def test_undo_never_changes_another_item(self):  # CFG-20 (#808): a list item is undone only while it is the same one
        import time as t

        def by_hand(cfg):  # CFG-12: a change of the file, each a step of the history
            t.sleep(0.01)
            config.save_user_config(cfg)
            return self.g.history()[0]["id"]
        self.g.patch({"theme": "dark"}, "a history to start from")
        base = config.user_config().get("jira") or []
        n = len(base)
        a = {"url": "https://a.example", "user": "ann", "password": "x", "enabled": True}
        b = {"url": "https://b.example", "user": "bob", "password": "y", "enabled": False}
        by_hand({**config.user_config(), "jira": base + [a, b]})
        off = by_hand({**config.user_config(), "jira": base + [dict(a, enabled=False), b]})  # A off
        by_hand({**config.user_config(), "jira": base + [b]})  # A removed: B takes its index
        with self.assertRaises(self.g.Refused):
            self.g.undo(off)
        self.assertEqual([j["enabled"] for j in config.user_config()["jira"][n:]], [False])  # B untouched
        # the same length, the items swapped: the index holds another server now
        by_hand({**config.user_config(), "jira": base + [dict(a, enabled=True), dict(b, enabled=False)]})
        off = by_hand({**config.user_config(), "jira": base + [dict(a, enabled=False), dict(b, enabled=False)]})
        by_hand({**config.user_config(), "jira": base + [dict(b, enabled=False), dict(a, enabled=False)]})
        with self.assertRaises(self.g.Refused):  # B at A's index, off as A was left: only who it is tells
            self.g.undo(off)
        self.assertEqual([j["url"] for j in config.user_config()["jira"][n:] if j["enabled"]], [])
        # a list of plain values: an item removed shifts the next to the index; its value alone cannot tell
        by_hand({**config.user_config(), "roots": ["~/a", "~/b"]})
        first = by_hand({**config.user_config(), "roots": ["~/b", "~/b"]})
        by_hand({**config.user_config(), "roots": ["~/b"]})
        with self.assertRaises(self.g.Refused):
            self.g.undo(first)
        self.assertEqual(config.user_config()["roots"], ["~/b"])
        # the same item, still at its index: undone as before
        by_hand({**config.user_config(), "jira": base + [dict(a, enabled=True), dict(b, enabled=True)]})
        off = by_hand({**config.user_config(), "jira": base + [dict(a, enabled=False), dict(b, enabled=True)]})
        self.g.undo(off)
        self.assertEqual([j["enabled"] for j in config.user_config()["jira"][n:]], [True, True])

    def test_the_first_change_undoes(self):  # CFG-10 (#808): on a fresh board, with no config yet, too
        config.save_user_config({})
        for f in self.g._hist_files():
            os.remove(os.path.join(self.g.HIST, f))
        self.g.patch({"theme": "dark"}, "dark theme")
        self.g.undo(self.g.history()[0]["id"])
        self.assertNotIn("theme", config.user_config())

    def test_history_undo(self):  # CFG-10: any change can be undone
        self.g.patch({"theme": "dark"}, "dark theme")
        self.g.patch({"theme": "light"}, "light theme")
        h = self.g.history()
        self.assertEqual([x["why"] for x in h[:2]], ["light theme", "dark theme"])
        self.g.undo()
        self.assertEqual(config.user_config()["theme"], "dark")
        self.g.undo(h[1]["id"])  # before "dark theme": no theme
        self.assertNotIn("theme", config.user_config())
        self.assertEqual(config.user_config()["jira"][0]["password"], "s3cret")


class PatchStoresListsForm(unittest.TestCase):
    """A patch with an old section (Jira news, GitHub issues) is stored as the lists the board reads it as, as Settings
    saves it."""

    def test_questions_patch_becomes_the_jira_list(self):
        from unittest import mock
        from mycenter.settings import confgate
        saved = {}
        with mock.patch.object(confgate.cfgmod, "user_config", lambda: {}), \
                mock.patch.object(confgate.cfgmod, "save_user_config", lambda c: saved.update(c)), \
                mock.patch.object(confgate, "_write_hist", lambda *a, **k: "h1"), mock.patch.object(confgate, "_hist_files", lambda: ["x"]), \
                mock.patch.object(confgate, "_catch_up", lambda: None):
            r = confgate.patch({"questions": {"days": 7}, "issues": {}}, "onboarding")
        self.assertNotIn("questions", saved)
        self.assertNotIn("issues", saved)
        self.assertEqual([x.get("preset") for x in saved["lists"]], ["jira", "github"])
        self.assertIn("updated >= -7d", saved["lists"][0]["match"]["jira"])
        self.assertTrue(r["changes"])


class Utf8(unittest.TestCase):
    """The config and its history are UTF-8 whatever the locale (Windows' code page cannot write Cyrillic); an older
    file in the locale's code page still reads."""

    def test_written_and_read_as_utf8(self):
        from unittest import mock
        from mycenter.settings import config, confgate
        saved = config.user_config()
        try:
            confgate.patch({"picker": [{"title": {"ru": "Мои задачи"}, "source": "jira", "show": "mine"}]}, "кириллица")  # UTF-8 bytes, whatever the locale
            with open(config.PATH, "rb") as f:
                self.assertIn("Мои задачи".encode("utf-8"), f.read())
            self.assertEqual(confgate.history(1)[0]["why"], "кириллица")
            with open(config.PATH, "wb") as f:
                f.write('{"theme": "café"}'.encode("cp1252"))  # an older file in Windows' code page
            with mock.patch("locale.getpreferredencoding", lambda *a: "cp1252"):
                self.assertEqual(config.read_text(config.PATH), '{"theme": "café"}')
        finally:
            config.save_user_config(saved)


class OnAndOff(unittest.TestCase):
    """docs/rules.md CFG-19: on and off mean the same from Settings, from Claude and in the file."""

    def patched(self, old, p):
        from unittest import mock
        from mycenter.settings import confgate
        saved = {}
        with mock.patch.object(confgate.cfgmod, "user_config", lambda: dict(old)), \
                mock.patch.object(confgate.cfgmod, "save_user_config", lambda c: saved.update(c)), \
                mock.patch.object(confgate, "_write_hist", lambda *a, **k: "h1"), mock.patch.object(confgate, "_hist_files", lambda: ["x"]), \
                mock.patch.object(confgate, "_catch_up", lambda: None):
            confgate.patch(p, "test")
        return saved

    def test_github_null_switches_it_off(self):
        self.assertEqual(self.patched({"github": {"cli": "gh"}}, {"github": None}), {"github": None})
        self.assertEqual(self.patched({}, {"github": None}), {"github": None})  # off, not the default back
        self.assertEqual(self.patched({"teamcity": {"url": "https://tc"}}, {"teamcity": None}), {})  # others: taken out

    def test_a_section_switches_prs_on(self):
        from unittest import mock
        from mycenter.sources import prs
        for sec, on in (({}, True), ({"interval": 60}, True), (None, False), (False, False)):
            with mock.patch.object(prs.cfgmod, "get", lambda: {"prs": sec, "github": {"cli": "gh"}}), \
                    mock.patch.object(prs.connections.github, "cli", lambda *a: "gh"), \
                    mock.patch.object(prs.connections.bitbucket, "conf", lambda *a: None):
                self.assertEqual(prs.enabled(), on, sec)


class ToldIsTrue(unittest.TestCase):
    """docs/rules.md CFG-21: what Claude is told the board can do, it can do."""

    def test_choices_names_what_it_covers(self):
        import re
        from mycenter.sources import choices
        for kind in ("gmail", "exchange", "mail"):
            r = choices.choices(kind)
            self.assertEqual(r["items"], [])
            self.assertIn("jira", r["unsupported"])
        self.assertNotIn("unsupported", choices.choices("slack"))
        for f in ("bin/mcconfig.py", "docs/configuration.md"):
            with open(os.path.join(ROOT, f), encoding="utf-8") as fh:
                text = re.sub(r"\s+", " ", fh.read())
            told = re.search(r"sources: ([a-z, ]+?)[;)]", text)
            self.assertEqual(set(told.group(1).replace(" ", "").split(",")), set(choices.SOURCES), f)
            self.assertNotIn("Gmail labels", text, f)

    def test_mail_rules_from_claude_are_refused(self):
        from unittest import mock
        from mycenter.settings import confgate
        saved = {}
        with mock.patch.object(confgate.cfgmod, "user_config", lambda: {}), \
                mock.patch.object(confgate.cfgmod, "save_user_config", lambda c: saved.update(c)), \
                mock.patch.object(confgate, "_write_hist", lambda *a, **k: "h1"), mock.patch.object(confgate, "_hist_files", lambda: ["x"]), \
                mock.patch.object(confgate, "_catch_up", lambda: None):
            for p in ({"mail": {"rules": [{"subject": "invoice", "action": "hide"}]}},
                      {"lists": [{"title": "Mail", "preset": "mail", "mail_rules": []}]}):
                with self.assertRaises(confgate.Refused) as e:
                    confgate.patch(p, "hide invoices")
                self.assertIn("robot_patterns", str(e.exception))
            self.assertEqual(saved, {})
            confgate.patch({"mail": {"robot_patterns": ["billing@"]}}, "billing is a robot")  # what works goes through
            self.assertEqual(saved["mail"]["robot_patterns"], ["billing@"])
            saved.clear()
            confgate.patch({"mail": {"rules": [{"from": "x@y", "action": "noise"}]}}, "by hand", who="settings")
            self.assertNotIn("rules", saved["mail"])  # not Claude: an old form is still read as before (converted)

    def test_not_right_on_a_mail_tells_what_works(self):
        import re
        with open(os.path.join(ROOT, "static", "js", "i18n.js"), encoding="utf-8") as fh:
            texts = re.findall(r'ruleCtxMail: "([^"]*)"', fh.read())
        self.assertEqual(len(texts), 4)
        for x in texts:
            self.assertNotIn("mail.rules", x)
            self.assertIn("robot_patterns", x)


class ConfigProblems(unittest.TestCase):
    """docs/rules.md CFG-1: a file changed by hand is read at once, and its problems reach the page; a broken file
    does not take the sources away: the board keeps the last good config."""

    def setUp(self):
        from mycenter.settings import confgate
        self.g = confgate
        self.saved = config.user_config()

    def tearDown(self):
        config.save_user_config(self.saved)

    def write(self, text):
        with open(config.PATH, "w") as f:
            f.write(text)
        self._t = max(getattr(self, "_t", 0), time.time()) + 2  # a new mtime each time, 2 s on: a coarse clock (Windows) cannot merge two writes
        os.utime(config.PATH, (self._t, self._t))

    def test_hand_edits(self):
        self.write('{"mail": {"unread_limit": 7}}')
        self.assertEqual(config.get()["mail"]["unread_limit"], 7)
        self.assertEqual(self.g.problems(), [])
        self.write('{"mail": {"unread_limit": 7},')  # broken by hand
        self.assertEqual(config.get()["mail"]["unread_limit"], 7)  # the last good config stays
        p = self.g.problems()
        self.assertEqual(len(p), 1)
        self.assertIn("cannot be read", p[0]["problem"])
        self.assertIn("keeps the last good settings", p[0]["problem"])
        with self.assertRaises(config.Unreadable):  # Settings and Claude get a plain refusal, not a crash
            config.user_config()
        self.assertEqual(self.g.scrub({"x": 1}), {"x": 1})  # hiding secrets still works, from the last good config
        self.write('{"mial": {}}')  # readable, but wrong
        self.assertIsNone(config.read_error())
        self.assertIn("mial", [x["path"] for x in self.g.problems()])
        self.write('{}')
        self.assertEqual(self.g.problems(), [])


if __name__ == "__main__":
    unittest.main()


class BoardUpdate(unittest.TestCase):
    """CFG-15: a newer plugin version on disk, how the board was installed, and the marketplace's auto-update, from
    this computer alone."""
    def test_info(self):
        import tempfile
        from mycenter.board import update
        ch = tempfile.mkdtemp()
        cache = update.plugin_dir(ch)
        for v in ("0.1.9", "0.1.10", "0.1.11"):
            os.makedirs(os.path.join(cache, v, ".claude-plugin"))
            with open(os.path.join(cache, v, ".claude-plugin", "plugin.json"), "w") as f:
                json.dump({"version": v}, f)
            if v != "0.1.11":  # a version with no server.py cannot run a board
                open(os.path.join(cache, v, "server.py"), "w").close()
        old = os.path.join(cache, "0.1.9")
        self.assertEqual(update.info(old, ch), {"version": "0.1.9", "kind": "plugin", "newer": "0.1.10", "auto_update": None,
                                                  "out": None, "can_check": False, "notes": None})
        self.assertIsNone(update.info(os.path.join(cache, "0.1.10"), ch)["newer"])  # 0.1.10 > 0.1.9: by number, not text
        os.makedirs(os.path.join(ch, "plugins"), exist_ok=True)
        with open(os.path.join(ch, "plugins", "known_marketplaces.json"), "w") as f:
            json.dump({"mycenter": {"source": {}}}, f)
        self.assertIs(update.info(old, ch)["auto_update"], False)  # a third party's marketplace: off unless turned on
        folder = update.info(os.path.dirname(os.path.dirname(os.path.abspath(update.__file__))), ch)
        self.assertEqual((folder["kind"], folder["newer"]), ("folder", None))


class UpdateFromGitHub(unittest.TestCase):
    """CFG-18: once a day the version on the plugin's own channel on GitHub; one strip, a version on disk first; the
    update on the user's word through Claude Code; off by the setting and for a board from a folder."""
    def setUp(self):
        import tempfile
        from mycenter.board import update
        self.u = update
        self.saved = dict(update._gh)
        update._gh.update(at=0.0, channel=None, version=None, loaded=True)
        update._cache["info"] = None
        self.ch = tempfile.mkdtemp()
        cache = update.plugin_dir(self.ch)
        for v in ("0.3", "0.3.3"):
            os.makedirs(os.path.join(cache, v, ".claude-plugin"))
            with open(os.path.join(cache, v, ".claude-plugin", "plugin.json"), "w") as f:
                json.dump({"version": v}, f)
            open(os.path.join(cache, v, "server.py"), "w").close()
        self.root = os.path.join(cache, "0.3")
        self.market({"source": "github", "repo": "fishinitself/mycenter", "ref": "release"})
        self.cfg = mock.patch.object(update.config, "get", return_value={})
        self.cfg.start()
        self.data = mock.patch.object(update.config, "DATA", self.ch)
        self.data.start()

    def tearDown(self):
        self.cfg.stop(); self.data.stop()
        self.u._gh.clear(); self.u._gh.update(self.saved)
        self.u._cache["info"] = None

    def market(self, src):
        os.makedirs(os.path.join(self.ch, "plugins"), exist_ok=True)
        with open(os.path.join(self.ch, "plugins", "known_marketplaces.json"), "w") as f:
            json.dump({"mycenter": {"source": src}}, f)

    def check(self, got="0.4", now=False, root=None):
        seen = []
        def fetch(url):
            seen.append(url)
            if isinstance(got, Exception):
                raise got
            return {"version": got}
        return self.u.check(now=now, home=self.ch, fetch=fetch, root=root or self.root), seen

    def test_channel(self):
        self.assertEqual(self.u.channel(self.ch), "fishinitself/mycenter@release")
        self.market({"source": "github", "repo": "fishinitself/mycenter"})
        self.assertEqual(self.u.channel(self.ch), "fishinitself/mycenter@HEAD")  # the default branch
        self.market({"source": "git", "url": "https://example.com/x.git"})
        self.assertIsNone(self.u.channel(self.ch))
        self.assertIsNone(self.check()[0])

    def test_once_a_day_and_its_own_branch(self):
        v, seen = self.check()
        self.assertEqual((v, seen), ("0.4", ["https://raw.githubusercontent.com/fishinitself/mycenter/release/.claude-plugin/plugin.json"]))
        self.assertEqual(self.check("0.5")[1], [])  # read today already
        self.assertEqual(self.check("0.5", now=True)[0], "0.5")  # "Check for updates"
        with open(os.path.join(self.ch, "update.json")) as f:
            self.assertEqual(json.load(f)["version"], "0.5")  # kept over restarts

    def test_one_strip(self):
        self.check("0.4")
        i = self.u.info(self.root, self.ch)
        self.assertEqual((i["newer"], i["out"], i["notes"]), ("0.3.3", None, "https://github.com/fishinitself/mycenter/releases"))  # on disk wins
        i = self.u.info(os.path.join(self.u.plugin_dir(self.ch), "0.3.3"), self.ch)
        self.assertEqual((i["newer"], i["out"]), (None, "0.4"))
        self.check("0.3.3", now=True)
        self.assertIsNone(self.u.info(os.path.join(self.u.plugin_dir(self.ch), "0.3.3"), self.ch)["out"])  # the same: nothing

    def test_main_builds(self):
        self.market({"source": "github", "repo": "fishinitself/mycenter"})
        self.check("0.3.4")
        self.assertEqual(self.u.info(os.path.join(self.u.plugin_dir(self.ch), "0.3.3"), self.ch)["out"], "0.3.4")

    def test_a_failed_read_says_nothing(self):
        self.check("0.4")
        v, _ = self.check(OSError("blocked"), now=True)
        self.assertEqual(v, "0.4")  # the last one stays
        self.u._gh.update(at=0.0, channel=None, version=None)
        self.assertIsNone(self.check(OSError("blocked"))[0])
        self.assertIsNone(self.check("not a version", now=True)[0])

    def test_off_and_folder(self):
        self.cfg.stop()
        with mock.patch.object(self.u.config, "get", return_value={"update_check": False}):
            self.assertEqual(self.check(), (None, []))
            self.u._gh.update(channel="fishinitself/mycenter@release", version="0.4")
            i = self.u.info(os.path.join(self.u.plugin_dir(self.ch), "0.3.3"), self.ch)
            self.assertEqual((i["out"], i["can_check"]), (None, False))
        self.cfg.start()
        folder = os.path.dirname(os.path.dirname(os.path.abspath(self.u.__file__)))
        self.assertEqual(self.check(root=folder), (None, []))  # a folder and the demo never read GitHub
        self.assertIsNone(self.u.info(folder, self.ch)["out"])

    def test_download(self):
        calls = []
        def run(args, **kw):
            calls.append(args[1:])
            return mock.Mock(returncode=0, stdout="ok", stderr="")
        with mock.patch.object(self.u, "restart", return_value={"result": "restarting", "version": "0.4"}) as rs:
            self.assertEqual(self.u.download(lambda: None, run=run)["result"], "restarting")
        self.assertEqual(calls, [["plugin", "marketplace", "update", "mycenter"], ["plugin", "update", "mycenter@mycenter"]])
        rs.assert_called_once()
        def bad(args, **kw):
            return mock.Mock(returncode=1, stdout="", stderr="Checking…\nError: network unreachable\n")
        from mycenter.settings import i18n
        with self.assertRaises(i18n.UserError) as x:
            self.u.download(lambda: None, run=bad)
        self.assertIn("network unreachable", x.exception.render("en"))


class Versions(unittest.TestCase):
    """REL-1: versions are numbers, a release two parts and the builds after it three; REL-2: installed from the
    release channel."""
    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def test_compared_as_numbers(self):
        from mycenter.board import update
        sys.path.insert(0, os.path.join(self.ROOT, "hooks"))
        import start  # the plugin's start hook: it replaces a board of an older version
        import tempfile

        def plugin(v):  # a plugin folder of version v, as the hook reads it
            d = tempfile.mkdtemp()
            os.makedirs(os.path.join(d, ".claude-plugin"))
            with open(os.path.join(d, ".claude-plugin", "plugin.json"), "w") as f:
                json.dump({"version": v}, f)
            return d
        for older, newer in (("0.1.300", "0.2"), ("0.2", "0.2.1"), ("0.2.5", "0.3"), ("0.1.9", "0.1.10")):
            self.assertLess(update._ver(older), update._ver(newer))
            self.assertLess(start.version_of(plugin(older)), start.version_of(plugin(newer)))

    def test_the_version_has_two_or_three_parts(self):
        with open(os.path.join(self.ROOT, ".claude-plugin", "plugin.json")) as f:
            v = json.load(f)["version"]
        self.assertRegex(v, r"^\d+\.\d+(\.\d+)?$")

    def test_installed_from_the_release_channel(self):
        import re
        for doc in ("README.md", os.path.join("docs", "guide.md")):
            with open(os.path.join(self.ROOT, doc), encoding="utf-8") as f:
                text = f.read()
            adds = re.findall(r"^/plugin marketplace add (\S+)$", text, re.M)  # the install commands in code blocks
            self.assertTrue(adds, doc)
            self.assertEqual(set(adds), {"fishinitself/mycenter#release"}, doc)


class Usage(unittest.TestCase):
    """CFG-16: each of the board's own model calls is counted under its purpose; the sum by purpose, today and 7 days."""
    def setUp(self):
        from mycenter.services import usage
        self.u = usage
        try:
            os.remove(usage.path())
        except OSError:
            pass

    def answer(self, cost, out=10):
        return {"total_cost_usd": cost, "usage": {"input_tokens": 5, "output_tokens": out, "cache_creation_input_tokens": 100,
                                                  "cache_read_input_tokens": 1000}, "modelUsage": {"claude-haiku-5-5": {}}}

    def test_summary(self):
        now = time.time()
        self.u.record("recaps", self.answer(0.01), now - 60)
        self.u.record("recaps", self.answer(0.02), now - 3 * 86400)
        self.u.record("radar_check", self.answer(0.005), now - 60)
        self.u.record("recaps", self.answer(1.0), now - 40 * 86400)  # past the 30 days kept: dropped
        s = self.u.summary(now)
        rows = {r["purpose"]: r for r in s["rows"]}
        self.assertEqual(rows["recaps"]["today"], {"calls": 1, "tokens": 115, "cache_read": 1000, "cost": 0.01})
        self.assertEqual(rows["recaps"]["week"]["calls"], 2)
        self.assertEqual(rows["handoff"]["week"]["calls"], 0)
        self.assertEqual(s["total"]["today"]["calls"], 2)
        with open(self.u.path()) as f:
            self.assertEqual(len(f.readlines()), 3)

    def test_a_call_is_counted_under_its_purpose(self):
        from unittest import mock
        from mycenter.services import connections
        done = mock.Mock(returncode=0, stdout=json.dumps({**self.answer(0.003), "result": "ok"}), stderr="")
        with mock.patch.object(subprocess, "run", return_value=done):
            self.assertEqual(connections.claude.ask("hi", "haiku", 10, purpose="lists"), ("ok", 0.003))
        rows = {r["purpose"]: r for r in self.u.summary()["rows"]}
        self.assertEqual(rows["lists"]["today"]["calls"], 1)


class OnlyTheUserLoosens(unittest.TestCase):
    """TEAMS-7, SRC-12 (#411): a session's config tools, the board and undo may add or narrow where a source's text goes,
    never loosen it; Settings may."""
    ORG = "00000000-0000-4000-8000-0000000000d1"

    def setUp(self):
        from mycenter.settings import confgate
        self.g, self.saved = confgate, config.user_config()
        shutil.rmtree(confgate.HIST, ignore_errors=True)
        config.save_user_config({"text_to": {"teams": {"agents": ["claude"], "claude_org": self.ORG}, "slack": {"agents": ["claude", "codex"]}}})

    def tearDown(self):
        config.save_user_config(self.saved)
        shutil.rmtree(self.g.HIST, ignore_errors=True)

    def rules(self):
        return config.user_config().get("text_to")

    def test_claude_cannot_loosen(self):
        before = self.rules()
        for p in ({"text_to": None}, {"text_to": {"teams": None}},
                  {"text_to": {"teams": {"claude_org": None}}}, {"text_to": {"teams": {"claude_org": ""}}},
                  {"text_to": {"teams": {"claude_org": "00000000-0000-4000-8000-0000000000d2"}}},
                  {"text_to": {"teams": {"agents": ["claude", "codex"]}}}, {"text_to": {"teams": {"agents": []}}},
                  {"text_to": {"slack": {"agents": []}}}):
            with self.subTest(p):
                for who in ("claude", "board"):
                    with self.assertRaises(self.g.Refused) as e:
                        self.g.patch(p, "loosen", who=who)
                    self.assertIn("Settings", str(e.exception))
                with self.assertRaises(self.g.Refused):
                    self.g.drafted(p)
                self.assertEqual(self.rules(), before)

    def test_adding_and_narrowing_go_through(self):
        self.g.patch({"text_to": {"mail": {"agents": ["claude"]}}}, "a new rule")
        self.g.patch({"text_to": {"slack": {"agents": ["codex"]}}}, "narrower")
        self.g.patch({"text_to": {"slack": {"claude_org": ""}}}, "an organization asked for")
        self.assertEqual(self.rules()["slack"], {"agents": ["codex"], "claude_org": ""})
        self.assertEqual(self.rules()["teams"]["claude_org"], self.ORG)

    def test_undo_cannot_loosen_but_settings_can(self):
        self.g.patch({"text_to": {"mail": {"agents": ["claude"]}}}, "a new rule")
        with self.assertRaises(self.g.Refused):
            self.g.undo()  # taking the rule back is loosening: the user does it in Settings
        with self.assertRaises(self.g.Refused):
            self.g.rollback(self.g.history(1)[0]["id"])
        self.assertIn("mail", self.rules())
        cfg = config.user_config()
        cfg["text_to"] = {}
        self.g.save(cfg, "settings", "the user lifts the rules")
        self.assertEqual(self.rules(), {})
