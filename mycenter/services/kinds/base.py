"""The shared contract of the connections (ARCH-4, SRC-1): what every kind gives, and what several share."""
import abc, json, urllib.request
from mycenter.settings import config, i18n


# gh 2.108 refuses an answer with terminal escape sequences without this flag; older gh does not know it (#532). The
# sequences never reach a message: a log is cleaned before (sources/ci ANSI)
ESCAPES = "--allow-escape-sequences"


class Connection(abc.ABC):
    """What every connection gives; a kind must define check, or it cannot be made."""
    kind = ""

    def test(self, conf):
        """The settings' check: {ok, detail}. A failure is an answer, never an exception (SRC-10)."""
        try:
            return self.check(conf)
        except Exception as e:
            return {"ok": False, "detail": (e.render("en") if isinstance(e, i18n.UserError) else str(e))[:200]}

    @abc.abstractmethod
    def check(self, conf):
        """{ok, detail} of these settings; test() turns an exception into a failure."""


def rest(conf, path, timeout=30):
    """A GET of a REST API with the account's login (Jira, Bitbucket): its JSON."""
    req = urllib.request.Request(conf["url"].rstrip("/") + path, headers={**config.auth_header(conf), "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)
