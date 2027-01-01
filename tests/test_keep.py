"""ARCH-22 (#804): no confirmation is not a confirmation of absence. A file of the board's that could not be read is
never written over with nothing; a broken one is kept aside for the user; only a missing one starts empty."""
import json, os, re, tempfile, unittest
from unittest import mock

from home import TMP, ROOT
from mycenter.settings import config
from mycenter.sessions import actions
from mycenter.board import recaps, radar, suggest
from mycenter.sources import lists, meetings, prs


def passing_error(path):
    """read_text raising PermissionError for this one file, as a disk or a lock would for a moment."""
    real = config.read_text

    def read(p):
        if os.path.abspath(p) == os.path.abspath(path):
            raise PermissionError(13, "Permission denied", p)
        return real(p)
    return mock.patch.object(config, "read_text", read)


class State(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(dir=TMP)
        self.path = os.path.join(self.d, "state.json")
        p = mock.patch.object(actions, "STATE_PATH", self.path)
        p.start()
        self.addCleanup(p.stop)

    def test_a_read_that_failed_is_never_written_back(self):
        """The reviewer's case: a note, then a read that fails once, then a rename: the note is still there."""
        actions.update_state(lambda st: st["notes"].__setitem__("s1", "keep me"))
        before = open(self.path).read()
        with passing_error(self.path):
            self.assertIsInstance(actions.load_state(), config.Unread)  # empty to look at
            self.assertEqual(actions.load_state()["notes"], {})
            with self.assertRaises(config.StoreUnreadable):
                actions.update_state(lambda st: st.setdefault("titles", {}).__setitem__("s1", "New name"))
        self.assertEqual(open(self.path).read(), before)
        actions.update_state(lambda st: st.setdefault("titles", {}).__setitem__("s1", "New name"))
        st = actions.load_state()
        self.assertEqual((st["notes"]["s1"], st["titles"]["s1"]), ("keep me", "New name"))

    def test_a_broken_file_is_kept_aside(self):
        """Not JSON, or not an object: kept as state.json.broken for the user; the board starts from an empty state."""
        for bad in ("{not json", "[1, 2]"):
            with open(self.path, "w") as f:
                f.write(bad)
            self.assertEqual(actions.load_state()["notes"], {})
            self.assertEqual(open(self.path + ".broken").read(), bad)
            actions.update_state(lambda st: st["notes"].__setitem__("s1", "x"))
            self.assertEqual(actions.load_state()["notes"], {"s1": "x"})

    def test_a_missing_file_starts_empty(self):
        self.assertFalse(os.path.exists(self.path))
        self.assertEqual(actions.load_state()["notes"], {})
        self.assertNotIsInstance(actions.load_state(), config.Unread)


class Recaps(unittest.TestCase):
    def test_a_history_never_read_is_never_replaced(self):
        """A read of recaps.json that failed once is tried again; a save before it is read writes nothing; what came
        meanwhile joins what was on disk."""
        d = tempfile.mkdtemp(dir=TMP)
        path = os.path.join(d, "recaps.json")
        with open(path, "w") as f:
            json.dump({"last": {"a": {"at": 9e9, "text": "old"}}, "feed": [{"at": 9e9, "sid": "a", "text": "yesterday"}]}, f)
        with mock.patch.object(recaps, "PATH", path), mock.patch.dict(recaps._state, {"loaded": False}), \
                mock.patch.dict(recaps._cache, {}, clear=True), mock.patch.object(recaps, "_feed", []):
            with passing_error(path):
                recaps._load()
                self.assertFalse(recaps._state["loaded"])
                recaps._feed.append({"at": 9e9, "sid": "b", "text": "today"})
                recaps._save()
            with open(path) as f:
                self.assertEqual([x["text"] for x in json.load(f)["feed"]], ["yesterday"])
            recaps._save()
            with open(path) as f:
                self.assertEqual([x["text"] for x in json.load(f)["feed"]], ["yesterday", "today"])


class Config(unittest.TestCase):
    def test_a_root_that_is_not_an_object_is_unreadable(self):
        """CFG (#804): config.json holding a JSON array is unreadable, never an empty config a save would write over."""
        d = tempfile.mkdtemp(dir=TMP)
        path = os.path.join(d, "config.json")
        with open(path, "w") as f:
            f.write("[1, 2]")
        with mock.patch.object(config, "PATH", path):
            with self.assertRaises(config.Unreadable):
                config.user_config()
        self.assertEqual(open(path).read(), "[1, 2]")


class Stores(unittest.TestCase):
    """Every store of the user's data: a failed read gives what no save writes."""

    def test_every_store(self):
        d = tempfile.mkdtemp(dir=TMP)
        cases = [(radar, "JOURNAL_PATH", radar.load_journal, radar.save_journal),
                 (suggest, "PATH", suggest._load, suggest._save),
                 (lists, "STATE_PATH", lists._load, lists._save),
                 (prs, "STORE", prs._load_store, prs._save_store)]
        for mod, attr, load, save in cases:
            path = os.path.join(d, f"{mod.__name__}.json")
            with open(path, "w") as f:
                json.dump({"mine": 1, "fp": {}, "events": {}}, f)
            with mock.patch.object(mod, attr, path):
                with passing_error(path):
                    st = load()
                    st["new"] = 2
                    with self.assertRaises(config.StoreUnreadable, msg=mod.__name__):
                        save(st)
                self.assertEqual(json.load(open(path))["mine"], 1, mod.__name__)
                st = load()
                st["new"] = 2
                save(st)
                self.assertEqual((json.load(open(path))["mine"], json.load(open(path))["new"]), (1, 2), mod.__name__)
        path = os.path.join(d, "meetings.json")
        with open(path, "w") as f:
            json.dump({"by_src": {"cal1": {"x": 1}}}, f)
        with mock.patch.object(meetings, "STATE_PATH", path):
            with passing_error(path):
                meetings._keep({"cal2": {"y": 2}}, {"cal2"})
            self.assertEqual(json.load(open(path))["by_src"], {"cal1": {"x": 1}})
            meetings._keep({"cal2": {"y": 2}}, {"cal2"})
            self.assertEqual(json.load(open(path))["by_src"], {"cal1": {"x": 1}, "cal2": {"y": 2}})

    def test_every_write_goes_through_save_json(self):
        """ARCH-22: a JSON file of the board's is written by config.save_json only; the few others are caches the board
        rebuilds (a lost one costs a re-read, never the user's data) or not JSON, each named here with why."""
        others = {
            "mycenter/settings/config.py": "save_json itself; the config (with its .bak) and its Unread check",
            "mycenter/board/checks.py": "cache: the model's verdicts, asked again when lost",
            "mycenter/board/login.py": "the login item's plist, not JSON",
            "mycenter/sessions/core.py": "cache: the index of transcripts, rebuilt from them",
            "mycenter/sessions/links.py": "cache: the folders' git remotes, asked of git again",
            "mycenter/sessions/appstore.py": "cache: when the app last opened a session, read from the app again",
            "mycenter/sessions/actions.py": "Claude Code's settings.json, the user's own file, changed in place",
            "mycenter/services/usage.py": "a JSON-lines log, rewritten only after it was read whole",
        }
        found = set()
        for base, _, files in os.walk(os.path.join(ROOT, "mycenter")):
            for name in files:
                if name.endswith(".py"):
                    rel = os.path.relpath(os.path.join(base, name), ROOT).replace(os.sep, "/")
                    with open(os.path.join(base, name), encoding="utf-8") as f:
                        if re.search(r"os\.replace\(", f.read()):
                            found.add(rel)
        self.assertEqual(sorted(found - set(others)), [], "write these through config.save_json (ARCH-22)")


if __name__ == "__main__":
    unittest.main()
