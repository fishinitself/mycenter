"""CARD-6: the reply box of a waiting session's card sends the text the way "Ask Claude" does (asks.ask_route): to that
session only; an empty text sends nothing; a session that is not live is an error the page shows."""
import unittest
from unittest import mock

from home import TMP  # noqa: F401  (first: the test home, before mycenter reads it)
from mycenter.board import asks
from mycenter.settings import i18n


class Reply(unittest.TestCase):
    def test_reply(self):
        e = mock.Mock(id="s1", last_ts=None, title="T", ai_title=None, color=None, ctx=None, model=None)
        live = {"entry": {"id": "s1"}, "tty": "/dev/ttys1", "status": "waiting", "name": "T"}
        seen = []
        with mock.patch.object(asks.base, "find_live", lambda sid: live if sid == "s1" else None), \
                mock.patch.dict(asks.base.INDEX.entries, {"s1": e}), \
                mock.patch.object(asks, "ask_route", lambda items, text, sid: seen.append(([i["sid"] for i in items], text, sid)) or {"result": "queued", "sid": sid}):
            self.assertEqual(asks.reply({"sid": "s1", "text": "  yes, merge it  "}), {"result": "queued", "sid": "s1"})
            self.assertEqual(asks.reply({"sid": "s1", "text": "  "}), {"result": "empty"})
            with self.assertRaises(i18n.UserError):
                asks.reply({"sid": "gone", "text": "x"})
        self.assertEqual(seen, [(["s1"], "yes, merge it", "s1")])


if __name__ == "__main__":
    unittest.main()
