"""RAD-21 (#477): the Radar's tails are built-in lists. A board that does not name them has them first, in order; the
config names them only once changed; a removed one stays away; their rules put rows into pills or hide them."""
import unittest
from unittest import mock

from home import ROOT, TMP  # noqa: F401  first: the test home, before mycenter reads it
from mycenter.board import radar
from mycenter.settings import confgate
from mycenter.sources import lists

USER = {"title": "Mine", "match": {"bitbucket": "role=AUTHOR"}}


def with_cfg(cfg):
    return mock.patch.object(lists.cfgmod, "get", lambda: cfg)


class BuiltinLists(unittest.TestCase):
    def test_unnamed_come_first_in_order(self):  # RAD-21
        cfg = confgate.convert({"lists": [USER]})
        self.assertEqual([x.get("builtin") or x["title"] for x in cfg["lists"]], [*lists.TAILS, "Mine"])
        with with_cfg({"lists": [USER]}):
            self.assertEqual([x["title"] for x in lists.lists()], ["Mine"], "a built-in is never polled")
            self.assertEqual(lists.layout(), [*({"builtin": k} for k in lists.TAILS), {"list": "Mine"}])

    def test_order_name_and_removed_kept(self):  # RAD-21
        own = [USER, {"builtin": "others", "title": "Чужие ревью"}, {"builtin": "seen", "removed": True}]
        with with_cfg({"lists": own}):
            lay = lists.layout()
            self.assertEqual([x["title"] for x in lists.lists()], ["Mine"], "a renamed built-in is not polled either")
        rest = [k for k in lists.TAILS if k not in ("others", "seen")]
        self.assertEqual(lay, [*({"builtin": k} for k in rest), {"list": "Mine"}, {"builtin": "others", "title": "Чужие ревью"}])

    def test_default_not_written_changed_written(self):  # RAD-21: saving the Settings window as it shows them
        def saved(new, old):
            out = {}
            with mock.patch.object(confgate.cfgmod, "user_config", lambda: old), \
                    mock.patch.object(confgate.cfgmod, "save_user_config", lambda c: out.update(c)), \
                    mock.patch.object(confgate, "_write_hist", lambda *a, **k: "h"), mock.patch.object(confgate, "_hist_files", lambda: ["x"]), \
                    mock.patch.object(confgate, "_catch_up", lambda: None):
                r = confgate.save(new)
            return out, r["changes"]
        shown = confgate.convert({"theme": "dawn"})
        self.assertEqual(saved(shown, {"theme": "dawn"}), ({}, []), "as the board has them by default: nothing written")
        shown = confgate.convert({"lists": [USER]})
        out, _ = saved({**shown, "theme": "comic"}, {"lists": [USER]})
        self.assertEqual(out["lists"], [USER])
        moved = [x for x in shown["lists"] if x.get("builtin") != "long"] + [{"builtin": "long", "removed": True}]
        out, _ = saved({**shown, "lists": moved}, {"lists": [USER]})
        self.assertEqual(out["lists"][-1], {"builtin": "long", "removed": True})
        self.assertEqual(len([x for x in out["lists"] if x.get("builtin")]), len(lists.TAILS))
        again = confgate.convert(out)
        self.assertEqual([x for x in again["lists"] if x.get("builtin") == "long"], [{"builtin": "long", "removed": True}], "stays removed")

    def test_rules_pills_and_hide_never_waits(self):  # RAD-21
        def e(ref, key, title, kind="review"):
            return {"ref": ref, "kind": kind, "action": radar.action_of(kind), "obj": {"key": key, "title": title, "repo": "acme/api", "author": "maya"}}
        r = {"others": [e("pr:1", "api#1", "Bump deps"), e("pr:2", "api#2", "Fix login"), e("pr:3", "api#3", "Docs")]}
        cfg = {"lists": [{"builtin": "others", "rules": [{"text": "Bump", "to": "hide"}, {"who": "maya", "key": "api#2", "to": "Maya"},
                                                         {"key": "api#3", "to": "waits"}]}]}
        with with_cfg(cfg):
            self.assertEqual(lists.tail_pills(r), {"others": {"pr:1": "hide", "pr:2": "Maya"}})
        self.assertEqual([p["path"] for p in confgate.validate({"lists": [*cfg["lists"], {"builtin": "nope"}]})
                          if p["path"].startswith("lists")], ["lists[0].rules[2].to", "lists[1].builtin"])

    def test_the_page_gets_them(self):  # RAD-21: the Radar's state carries the order and the pills
        out = radar.refs({"top": [], "seen": [], "layout": [{"builtin": "work"}], "tail_pills": {"others": {"pr:1": "hide"}}})
        self.assertEqual((out["layout"], out["tail_pills"]), ([{"builtin": "work"}], {"others": {"pr:1": "hide"}}))


if __name__ == "__main__":
    unittest.main()
