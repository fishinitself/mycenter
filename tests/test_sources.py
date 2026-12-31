"""rules.md, Sources: the connections (SRC-1, SRC-2, ARCH-4): only the connections (mycenter/services/connections.py, its
registry, and the kinds behind it in mycenter/services/kinds/) call a service."""
import os, re, sys, tempfile, unittest
from unittest import mock

TMP = tempfile.mkdtemp()
os.environ.setdefault("MYCENTER_HOME", os.path.join(TMP, "data"))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# a call that goes to a service: HTTP, the gh or teamcity CLIs (or reading which command they are), IMAP, curl for EWS,
# Claude Code run headless (claude -p), Codex's app-server (CX-2)
NETWORK = re.compile(r'urlopen\(|"api",|IMAP4|tc_cmd\(|\["curl"|\.get\("cli"\)|\["claude", "-p"|"app-server"')
# modules that still call a service themselves; empty since gap G10 was closed, and it stays so
NOT_YET = set()
KINDS = {"jira", "bitbucket", "github", "teamcity", "gitlab", "gitea", "jenkins", "exchange", "gmail", "ical", "slack", "linear", "teams"}


def code_files():
    """(name, path) of every module: server.py and the rest at the top, and mycenter/ with its subpackages."""
    out = [(f, os.path.join(ROOT, f)) for f in sorted(os.listdir(ROOT)) if f.endswith(".py")]
    for d, _, fs in sorted(os.walk(os.path.join(ROOT, "mycenter"))):
        out += [(f, os.path.join(d, f)) for f in sorted(fs) if f.endswith(".py")]
    assert len(out) > 30, out  # the scan sees the modules (it did not after they moved into subpackages)
    return out


def a_connection(path):
    """ARCH-4: the registry or one of the kinds behind it."""
    rel = os.path.relpath(path, ROOT).replace(os.sep, "/")
    return rel == "mycenter/services/connections.py" or rel.startswith("mycenter/services/kinds/")


def callers():
    """The modules, apart from the connections, that call a service."""
    out = set()
    for f, path in code_files():
        if not a_connection(path) and f != "demo_cli.py":  # demo_cli is the demo's gh and teamcity (DEMO-8): it answers calls, makes none
            src = open(path, encoding="utf-8").read()
            if any(NETWORK.search(line) and not line.lstrip().startswith("#") for line in src.splitlines()):
                out.add(f)
    return out


class OneClient(unittest.TestCase):
    """ARCH-4, SRC-2: only connections call a service; SEC-1: so what leaves the computer goes through one module."""

    def test_no_new_callers(self):
        self.assertEqual(callers() - NOT_YET, set(), "call the service through mycenter.services.connections")

    def test_no_pass_through_helpers(self):  # a function that only calls a connection: call the connection instead
        import ast
        found = []
        for f, path in code_files():
            if a_connection(path):
                continue
            for n in ast.parse(open(path, encoding="utf-8").read()).body:
                body = [b for b in getattr(n, "body", []) if not (isinstance(b, ast.Expr) and isinstance(b.value, ast.Constant))]
                if isinstance(n, ast.FunctionDef) and len(body) == 1 and isinstance(body[0], ast.Return) \
                        and isinstance(body[0].value, ast.Call) and ast.unparse(body[0].value.func).startswith("connections."):
                    found.append(f"{f}:{n.name}")
        self.assertEqual(found, [], "call mycenter.services.connections directly")

    def test_list_shrinks(self):
        self.assertEqual(NOT_YET - callers(), set(), "these no longer call a service: take them out of NOT_YET")


class JiraVariants(unittest.TestCase):
    """SRC-2a: the Jira connection hides Cloud and Server/Data Center (gap G13 closed)."""

    def test_mention_and_search(self):
        from mycenter.services import connections
        from mycenter.services.kinds import base as kbase, exchange as kexchange
        j = connections.jira
        server, cloud = {"url": "https://jira.example.com"}, {"url": "https://acme.atlassian.net"}
        self.assertEqual((j.mention(server, "ann"), j.mention(cloud, "5b10")), ("[~ann]", "[~accountid:5b10]"))
        self.assertEqual((j.user_id({"name": "ann"}), j.user_id({"accountId": "5b10"})), ("ann", "5b10"))
        paths = []
        with mock.patch.object(j, "get", lambda inst, path, timeout=30: paths.append(path) or {"issues": [{"key": "A-1"}], "isLast": True}):
            self.assertEqual(j.search(server, "x", "summary"), [{"key": "A-1"}])
            self.assertEqual(j.search(cloud, "x", "summary"), [{"key": "A-1"}])
        self.assertTrue(paths[0].startswith("/rest/api/2/search?") and paths[1].startswith("/rest/api/3/search/jql?"))


class Registry(unittest.TestCase):
    """SRC-1: every connection kind is registered and has the same interface."""

    def test_kinds(self):
        from mycenter.services import connections
        from mycenter.services.kinds import base as kbase, exchange as kexchange
        self.assertEqual(set(connections.KINDS), KINDS)
        for kind, c in connections.KINDS.items():
            self.assertEqual(c.kind, kind)
            self.assertTrue(callable(c.test), kind)

    def test_each_kind_is_its_own_module(self):
        """ARCH-4 (#738): a kind is a module of services/kinds/ behind the shared contract; connections.py only makes one
        of each (it defines no connection of its own)."""
        import ast
        from mycenter.services import connections
        from mycenter.services.kinds import base
        for kind, c in connections.KINDS.items():
            self.assertEqual(type(c).__module__, "mycenter.services.kinds." + kind, kind)
            self.assertIsInstance(c, base.Connection, kind)
        with open(os.path.join(ROOT, "mycenter", "services", "connections.py"), encoding="utf-8") as f:
            self.assertEqual([n.name for n in ast.parse(f.read()).body if isinstance(n, ast.ClassDef)], [])

    def test_settings_check_goes_through_the_connection(self):
        from mycenter.board import configure
        from mycenter.services import connections
        from mycenter.services.kinds import base as kbase, exchange as kexchange
        for kind in KINDS:
            with mock.patch.object(connections.KINDS[kind], "test", return_value={"ok": False, "detail": "mocked " + kind}):
                self.assertEqual(configure._settings_test(kind, {}), {"ok": False, "detail": "mocked " + kind})

    def test_a_failing_check_is_an_answer(self):
        """SRC-10: an error of a source is its own: the check reports it, nothing is raised."""
        from mycenter.services import connections
        from mycenter.services.kinds import base as kbase, exchange as kexchange
        r = connections.KINDS["jira"].test({"url": "http://127.0.0.1:9", "user": "u", "password": "p"})
        self.assertFalse(r["ok"])
        self.assertTrue(r["detail"])



class Interfaces(unittest.TestCase):
    """ARCH-4: a kind that leaves out a method of its base cannot be made (the bases are abc.ABC)."""

    def test_a_kind_without_its_methods_cannot_be_made(self):
        from mycenter.services import connections
        from mycenter.services.kinds import base as kbase, exchange as kexchange
        from mycenter.sources import mailboxes, objects
        for base in (kbase.Connection, mailboxes.Box, objects.IssueSource):
            with self.subTest(base=base.__name__), self.assertRaises(TypeError):
                type("Half", (base,), {})({}) if base is mailboxes.Box else type("Half", (base,), {})()

    def test_the_exchange_box_reaches_its_connection(self):  # a keyword the connection does not take broke Exchange mail
        from mycenter.services import connections
        from mycenter.services.kinds import base as kbase, exchange as kexchange
        from mycenter.sources import mailboxes
        conf = {"url": "https://mail.example.com/EWS/Exchange.asmx"}
        with mock.patch.object(kexchange.Exchange, "call", autospec=True, return_value="<ok/>") as call:
            self.assertEqual(mailboxes.ExchangeBox(conf).call("<body/>"), "<ok/>")
        self.assertIs(call.call_args.kwargs["conf"], conf)

    def test_a_session_entry_declares_its_fields(self):  # for the type checker, which does not see the setattr loop
        from mycenter.sessions import core
        self.assertEqual(set(core.Entry.__annotations__), set(core.Entry.FIELDS))

if __name__ == "__main__":
    unittest.main()
