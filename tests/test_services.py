"""mycenter/services: TeamCity servers, iCal calendars, Jira Cloud.
Run: python3 -m unittest discover -s tests"""
import datetime as dt, os, unittest
from unittest import mock

import home  # noqa: F401  (first: the test home, before mycenter reads it)
from mycenter.settings import config
from mycenter.services import connections


class TeamCity(unittest.TestCase):
    """Several TeamCity servers: the CLI runs with the server's URL (and token), links of any server are found."""

    def test_cli_per_server(self):
        os.environ["MC_TC_TOKEN"] = "tok"
        from mycenter.services import connections
        cmd, env = connections.teamcity.cmd({"url": "https://tc2.example.com/", "cli": "tc", "token": "$MC_TC_TOKEN"}, "api", "/x")
        self.assertEqual(cmd, ["tc", "api", "/x"])
        self.assertEqual((env["TEAMCITY_URL"], env["TEAMCITY_TOKEN"]), ("https://tc2.example.com", "tok"))
        cmd, env = connections.teamcity.cmd({"url": "https://tc1.example.com"}, "api")
        self.assertEqual(cmd[0], "teamcity")
        self.assertEqual(env.get("TEAMCITY_TOKEN"), os.environ.get("TEAMCITY_TOKEN"))  # no token: the CLI's own login

    def test_links_of_every_server(self):
        real = config.get
        config.get = lambda: {"teamcity": [{"url": "https://tc1.example.com"}, {"url": "https://tc2.example.com"}]}
        try:
            rx = config.tc_re()
        finally:
            config.get = real
        self.assertTrue(rx.search("see https://tc1.example.com/buildConfiguration/A_B/12"))
        self.assertTrue(rx.search("see https://tc2.example.com/viewLog.html?buildId=7"))
        self.assertFalse(rx.search("https://tc3.example.com/build/1"))


class ICal(unittest.TestCase):
    """iCal calendars: recurring events, exceptions, moved occurrences, my answer to an invitation."""
    ICS = "\r\n".join([
        "BEGIN:VCALENDAR", "X-WR-CALNAME:Work", "BEGIN:VTIMEZONE", "TZID:Europe/Berlin", "END:VTIMEZONE",
        "BEGIN:VEVENT", "UID:w1", "SUMMARY:Standup\\, team", "DTSTART;TZID=Europe/Berlin:20260105T100000",
        "DTEND;TZID=Europe/Berlin:20260105T101500", "RRULE:FREQ=WEEKLY;BYDAY=MO,WE",
        "EXDATE;TZID=Europe/Berlin:20261125T100000", "END:VEVENT",
        "BEGIN:VEVENT", "UID:w1", "RECURRENCE-ID;TZID=Europe/Berlin:20261123T100000", "SUMMARY:Standup (moved)",
        "DTSTART;TZID=Europe/Berlin:20261123T150000", "DTEND;TZID=Europe/Berlin:20261123T151500", "END:VEVENT",
        "BEGIN:VEVENT", "UID:m1", "SUMMARY:Retro", "DTSTART:20260130T130000Z", "DURATION:PT1H",
        "RRULE:FREQ=MONTHLY;BYDAY=-1FR", "END:VEVENT",
        "BEGIN:VEVENT", "UID:d1", "SUMMARY:Three days", "DTSTART:20261120T080000Z", "DTEND:20261120T083000Z",
        "RRULE:FREQ=DAILY;COUNT=3", "END:VEVENT",
        "BEGIN:VEVENT", "UID:a1", "SUMMARY:Holiday", "DTSTART;VALUE=DATE:20261124", "DTEND;VALUE=DATE:20261125", "END:VEVENT",
        "BEGIN:VEVENT", "UID:i1", "SUMMARY:Invite ABC-7 review with a very long title that is folded over two line",
        " s of the file", "DTSTART:20261124T120000Z", "DTEND:20261124T130000Z", "ORGANIZER;CN=Ann:mailto:ann@x.com",
        "ATTENDEE;PARTSTAT=NEEDS-ACTION;CN=Me:mailto:me@gmail.com", "LOCATION:https://meet.google.com/abc-defg-hij",
        "STATUS:CONFIRMED", "END:VEVENT",
        "BEGIN:VEVENT", "UID:c1", "SUMMARY:Gone", "DTSTART:20261124T140000Z", "DTEND:20261124T150000Z", "STATUS:CANCELLED", "END:VEVENT",
        "END:VCALENDAR", ""])

    def at(self, a, b):
        from mycenter.services import ical
        u = lambda s: dt.datetime.fromisoformat(s).replace(tzinfo=dt.timezone.utc)
        return {(e["subject"], e["start"]) for e in ical.events(self.ICS, u(a), u(b), "me@gmail.com")}, ical

    def test_weekly_exdate_moved(self):
        try:
            from zoneinfo import ZoneInfo
            ZoneInfo("Europe/Berlin")
        except Exception:  # Windows without the tzdata package
            self.skipTest("no time zone data")
        got, _ = self.at("2026-11-23T00:00:00", "2026-12-01T00:00:00")
        self.assertIn(("Standup (moved)", "2026-11-23T14:00:00Z"), got)  # 15:00 Berlin, instead of 10:00
        self.assertNotIn(("Standup, team", "2026-11-23T09:00:00Z"), got)
        self.assertNotIn(("Standup, team", "2026-11-25T09:00:00Z"), got)  # EXDATE
        self.assertIn(("Standup, team", "2026-11-30T09:00:00Z"), got)

    def test_monthly_count_allday(self):
        got, _ = self.at("2026-11-22T00:00:00", "2026-11-28T00:00:00")
        self.assertIn(("Retro", "2026-11-27T13:00:00Z"), got)  # the last Friday of November
        self.assertEqual([s for s, _ in got if s == "Three days"], ["Three days"])  # 20, 21, 22: only the 22nd here
        self.assertIn("Holiday", {s for s, _ in got})

    def test_invitation_and_owner(self):
        from mycenter.services import ical
        u = lambda s: dt.datetime.fromisoformat(s).replace(tzinfo=dt.timezone.utc)
        evs = {e["subject"]: e for e in ical.events(self.ICS, u("2026-11-24T00:00:00"), u("2026-11-25T00:00:00"), "me@gmail.com")}
        inv = evs["Invite ABC-7 review with a very long title that is folded over two lines of the file"]
        self.assertEqual((inv["response"], inv["organizer"], inv["cancelled"]), ("NoResponseReceived", "Ann", False))
        self.assertTrue(evs["Gone"]["cancelled"])
        self.assertTrue(evs["Holiday"]["all_day"])
        self.assertEqual(ical.owner("https://calendar.google.com/calendar/ical/me%40gmail.com/private-x/basic.ics", {}), "me@gmail.com")

    def test_not_a_feed(self):
        from mycenter.services import ical
        ical.check("https://x/basic.ics", self.ICS)  # a calendar passes
        page = "<!doctype html><html><body>Calendar</body></html>"
        for url, text, words in (("https://calendar.google.com/calendar/u/0", page, "Secret address in iCal format"),
                                 ("https://example.com/cal", page, "web page"), ("https://example.com/cal", "  ", "nothing"),
                                 ("https://example.com/cal", "hello", "BEGIN:VCALENDAR")):
            with self.assertRaises(ical.NotICal) as c:
                ical.check(url, text)
            self.assertIn(words, str(c.exception))
            self.assertNotIn(url, str(c.exception))  # the address is a secret


class JiraCloud(unittest.TestCase):
    """Jira Cloud: people by accountId, its mention form, and which instances are Cloud."""

    def test_cloud_and_users(self):
        self.assertTrue(connections.jira.cloud({"url": "https://abc.atlassian.net"}))
        self.assertFalse(connections.jira.cloud({"url": "https://jira.example.com"}))
        self.assertTrue(connections.jira.cloud({"url": "https://jira.example.com", "cloud": True}))
        self.assertEqual(connections.jira.user_id({"name": "ann", "accountId": "x"}), "ann")
        self.assertEqual(connections.jira.user_id({"accountId": "557058:abc"}), "557058:abc")
        self.assertEqual(connections.jira.user_id(None), "")

    def test_plain_mentions(self):
        from mycenter.sources import questions
        self.assertEqual(questions.plain("[~accountid:557058:abc] can you? [~ann] too"), "@… can you? @ann too")
        questions._names[("https://abc.atlassian.net", "557058:abc")] = "Ann Lee"  # as if asked from Jira
        inst = {"url": "https://abc.atlassian.net"}
        self.assertEqual(questions.plain(questions.named_mentions(inst, "[~accountid:557058:abc] can you?")), "@Ann Lee can you?")



class GenericKeys(unittest.TestCase):
    """With no tracker set up (a new user), any KEY-123 is a key, and the pattern answers every call the code makes:
    the index of a fresh board read a session's issue writes with fullmatch() and failed to start."""
    def test_findall_and_fullmatch(self):
        from mycenter.services import issuekeys
        with mock.patch.object(issuekeys, "effective_prefixes", lambda: []):
            rx = issuekeys.key_re()
        self.assertEqual(rx.findall("see ABC-1 and XY-22"), ["ABC-1", "XY-22"])
        self.assertTrue(rx.fullmatch("ABC-1"))
        self.assertFalse(rx.fullmatch("ABC-1 more"))
        self.assertFalse(rx.fullmatch(""))

    def test_ignored_prefixes(self):  # key_ignore: a spec's rule ids (PR-7) are no issues, even of a real project
        from mycenter.services import issuekeys
        with mock.patch.object(issuekeys, "ignored", lambda: {"PR"}):
            with mock.patch.object(issuekeys, "effective_prefixes", lambda: ["ABC", "PR"]):
                rx = issuekeys.key_re()
            self.assertEqual(rx.findall("PR-7 and ABC-1"), ["ABC-1"])
            with mock.patch.object(issuekeys, "effective_prefixes", lambda: ["PR"]):
                self.assertEqual(issuekeys.key_re().findall("PR-7 and ABC-1"), [])
            with mock.patch.object(issuekeys, "effective_prefixes", lambda: []):
                rx = issuekeys.key_re()
            self.assertEqual(rx.findall("PR-7 and ABC-1"), ["ABC-1"])
            self.assertFalse(rx.fullmatch("PR-7"))

if __name__ == "__main__":
    unittest.main()


class BitbucketToken(unittest.TestCase):
    """#226: Bitbucket 10+ ships with Basic authentication off; a connection with a token signs in as Bearer, needs no
    user (the server names it in X-AUSERNAME), and a check against a server that refuses Basic says a token is needed."""

    def test_a_token_signs_in_as_bearer(self):
        from unittest import mock
        from mycenter.settings import config
        with mock.patch.dict(os.environ, {"BB_TOK": "BBDC-abc"}):
            self.assertEqual(config.auth_header({"url": "u", "token": "$BB_TOK", "user": "ann", "password": "x"}),
                             {"Authorization": "Bearer BBDC-abc"})
            self.assertTrue(config.auth_header({"url": "u", "user": "ann", "password": "x"})["Authorization"].startswith("Basic "))

    def answer(self, code=200, body=b"{}", headers=None):
        from unittest import mock
        import email.message, io, urllib.error
        h = email.message.Message()
        for k, v in (headers or {}).items():
            h[k] = v
        if code != 200:
            return mock.patch("urllib.request.urlopen", side_effect=urllib.error.HTTPError("u", code, "x", h, io.BytesIO(body)))
        r = mock.MagicMock()
        r.__enter__.return_value = r
        r.headers = h
        r.read.return_value = body
        return mock.patch("urllib.request.urlopen", return_value=r)

    def test_who_a_token_is(self):
        from unittest import mock
        with mock.patch.dict(os.environ, {"BB_TOK": "BBDC-abc"}), self.answer(headers={"X-AUSERNAME": "you"}):
            self.assertEqual(connections.bitbucket.whoami({"url": "https://bb.example.com", "token": "$BB_TOK"}), "you")

    def test_a_server_without_basic_asks_for_a_token(self):
        from unittest import mock
        body = b'{"errors":[{"message":"Basic Authentication has been disabled on this instance."}]}'
        with mock.patch.object(connections.bitbucket, "get", lambda path, timeout=30, conf=None: {"version": "11.0.0"}), \
                self.answer(403, body):
            r = connections.bitbucket.test({"url": "https://bb.example.com", "user": "you", "password": "pw"})
        self.assertFalse(r["ok"])
        self.assertIn("HTTP access token", r["detail"])
