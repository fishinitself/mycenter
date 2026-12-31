"""Connections: the registry of the ways to one account of one service (rules.md, Sources: SRC-1, SRC-2; ARCH-4).

Each service kind is its own module under services/kinds/, behind the shared contract (kinds/base.py: Connection);
this module makes one of each and is where the rest of the board reaches them (connections.github, connections.KINDS,
the helper models)."""
import json, urllib.request

from mycenter.settings import config
from .kinds.base import Connection
from .kinds.bitbucket import Bitbucket
from .kinds.claude import ClaudeCLI
from .kinds.codex import CodexCLI, CodexServer
from .kinds.exchange import Exchange
from .kinds.gitea import Gitea
from .kinds.github import GitHub
from .kinds.gitlab import GitLab
from .kinds.gmail import Gmail
from .kinds.ical import ICal
from .kinds.jenkins import Jenkins
from .kinds.jira import Jira
from .kinds.linear import Linear
from .kinds.slack import Slack
from .kinds.teamcity import TeamCity
from .kinds.teams import Teams


codex = CodexServer()
claude = ClaudeCLI()
codex_cli = CodexCLI(codex)
helper = claude  # AG-2: the helper model of Claude's sessions and of the hand-offs; agents.helper() picks the others'


def shared_helper():
    """CX-13: the helper of the jobs that read no session (the Radar's check, a list's queries): the `helper` setting,
    Codex only while it is on; else Claude, and Codex when Claude is off (#444)."""
    c = config.get()
    on = bool((c.get("codex") or {}).get("on")) and bool(codex.exe())
    claude_off = (c.get("claude") or {}).get("on") is False  # #444: with Codex on, Claude off is off (AG-1)
    return codex_cli if on and (c.get("helper") == "codex" or claude_off) else claude


github, jira, bitbucket, teamcity, gitlab, gitea, jenkins = GitHub(), Jira(), Bitbucket(), TeamCity(), GitLab(), Gitea(), Jenkins()
exchange, gmail, ical, slack, linear, teams = Exchange(), Gmail(), ICal(), Slack(), Linear(), Teams()
KINDS: dict[str, Connection] = {c.kind: c for c in (jira, bitbucket, github, teamcity, gitlab, gitea, jenkins, exchange, gmail, ical, slack, linear, teams)}


def get(kind):
    return KINDS.get(kind)


def public_json(url, timeout=5):
    """A public JSON file (CFG-18: the plugin's version on GitHub): no login, a generic agent name, nothing about the
    user; the system's proxy."""
    req = urllib.request.Request(url, headers={"User-Agent": "mycenter-update-check"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read(65536).decode("utf-8"))
