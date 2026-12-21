"""What comes in: issues, pull requests, mail, the calendar, Slack, Linear, lists, the task picker; each a feed."""

import importlib

# The modules that register a feed or the rules' view of their rows when imported (MCP-8a). Whatever lists
# them (the server's feeds, the config tools' "Which rows") loads them through load(), so the list never depends on
# what else happened to be imported before.
FEEDS = ("builds", "linear", "lists", "mail", "meetings", "prs", "slack", "teams")


def load():
    for m in FEEDS:
        importlib.import_module(f"{__name__}.{m}")
