"""MCP-8 (#112): the board's settings as typed tools for Claude, one capability at a time, GitHub pull requests first.

A tool's JSON schema is the contract: the types, what null means, the values a registry allows (filled from the
registries when the list is asked for), and the board checks each call against it. The tools and the CLI (mcconfig.py)
run the same functions (configure.do_*); every write goes through confgate and its history, no secret goes in or out
(CFG-4). A write tool (WRITES) asks the user's permission outside the configure and onboard skills."""
import json, os, re

from mycenter.settings import config, confgate

GH_DEFAULTS = {"author_query": "is:pr is:open author:@me archived:false",
               "review_query": "is:pr is:open review-requested:@me archived:false",
               "reviewed_query": "is:pr is:open reviewed-by:@me -author:@me archived:false",
               "interval": 180}
WRITES = ("github_prs_apply", "bitbucket_prs_apply", "list_apply", "task_group_apply", "mail_apply", "calendar_apply", "radar_apply", "sessions_apply", "workspace_apply", "config_undo")
REF = r"^(keychain:[^\s]+|\$[A-Za-z_][A-Za-z0-9_]*)$"  # CFG-4: a secret goes in as a reference, never as its value
SAMPLE = 3


def _q(what):
    return {"type": ["string", "null"], "description": f"A GitHub search for {what}; null: back to the default "
                                                      f"(github_prs_read shows it); \"\": none."}


GH_FIELDS = {
    "on": {"type": "boolean", "description": "true: pull requests from GitHub on (it makes the prs section if there is none, "
                                             "so Bitbucket's come too when Bitbucket is connected); false: GitHub's off "
                                             "(prs.github false), Bitbucket's untouched. Setting a field below turns it on too."},
    "author_query": _q("my pull requests"),
    "review_query": _q("pull requests waiting for my review"),
    "reviewed_query": _q("pull requests I reviewed that are still open (they come back when they wait for me again)"),
    "interval": {"type": ["integer", "null"], "minimum": 60,
                 "description": "Seconds between GitHub reads (GitHub's GraphQL budget is shared with all gh use); null: the default."},
}


BB_FIELDS = {
    "on": {"type": "boolean", "description": "true: pull requests from Bitbucket on (it makes the prs section if there is none, so "
                                             "GitHub's come too when gh is set up); false: Bitbucket's off (prs.bitbucket false), "
                                             "the connection kept for branch links."},
    "url": {"type": "string", "description": "The Bitbucket Server/Data Center address, e.g. https://bitbucket.example.com"},
    "user": {"type": "string", "description": "The login, or an environment $VARIABLE that holds it."},
    "password_ref": {"type": "string", "pattern": REF,
                     "description": "Where the password (or a token used as one) is: keychain:NAME (the user stores it with one "
                                    "command outside the chat) or $VARIABLE. Never the value itself. Older servers only."},
    "token_ref": {"type": "string", "pattern": REF,
                  "description": "Where the HTTP access token is (keychain:NAME or $VARIABLE, never the token): the board signs in "
                                 "with it as Bearer, which Bitbucket 10+ requires (Basic authentication is off there); with it "
                                 "the user is not needed. Prefer it."},
}


S, N = {"type": ["string", "null"]}, {"type": "null"}
MATCH = {  # a list's queries per source (lists.SOURCES: a test holds each source here)
    "jira": {**S, "description": "A JQL"}, "jira_instance": {**S, "description": "Which Jira (its name in Sources), when there are several"},
    "jira_instances": {"type": ["array", "null"], "items": {"type": "string"}, "description": "Several Jira instances; [] all"},
    "github": {**S, "description": "A GitHub search, e.g. OutOfMemoryError org:my-org in:title,body"},
    "github_project": {**S, "description": "A GitHub project: owner/number or its URL"},
    "github_project_view": {"type": ["integer", "string", "null"], "description": "The number of the project's view (…/views/3)"},
    "github_project_query": {**S, "description": "The project's filter, as in its filter bar"},
    "slack": {**S, "description": "A Slack search, e.g. OutOfMemoryError in:#incidents"},
    "linear": {**S, "description": "Words to search Linear issues for"}, "linear_view": {**S, "description": "A Linear saved view's id (list_choices linear)"},
    "linear_filter": {"type": ["object", "null"], "description": "A Linear IssueFilter as JSON"},
    "linear_workspace": {**S, "description": "Which Linear workspace the view or filter belongs to"},
    "gitlab": {**S, "description": "GitLab's own API filters: project=group/name or group=..., type=merge_requests (else issues), "
                                   "labels=..., search=..., state=opened, assignee_username=..., joined with &"},
    "gitlab_instance": {**S, "description": "Which GitLab (its host), when there are several"}}
NEWS = ("new", "comments", "status")


def _list_schema():
    from mycenter.rules import attention
    rule = {"type": "object", "properties": {
        "to": {"type": "string", "description": "\"waits\" (the Radar), \"hide\", or a pill's name (for information)"},
        "verdict": {"type": ["string", "array"], "description": "The source's own judgment: Jira waits | fyi; GitHub waits | assigned | mine | involved"},
        "news": {"type": ["string", "array"], "description": "The kind of news: " + " | ".join(NEWS)},
        **{k: {"type": ["string", "array"], "description": "A pattern (regex) on the item's " + k} for k in attention.CONDS},
        "older_than": {"type": "number"}, "newer_than": {"type": "number"}, "note": {"type": "string"}},
        "required": ["to"], "additionalProperties": False}
    return {"type": "object", "additionalProperties": False, "description": "A merge patch on the list: a field null removes it; an "
            "object merges; any other value replaces it (rules and lists whole).", "properties": {
        "title": {"type": "string", "description": "A new title (renames the list)"},
        "about": {**S, "description": "What to watch, in the user's words"},
        "match": {"type": "object", "properties": MATCH, "additionalProperties": False},
        "news": {"type": ["object", "null"], "properties": {k: {"type": "boolean"} for k in NEWS}, "additionalProperties": False,
                 "description": "What counts as news: new items, new comments, status changes"},
        "rules": {"type": ["array", "null"], "items": rule, "description": "Where each item goes: the first that matches decides; none: news is for information"},
        "waits": {"type": ["boolean", "null"], "description": "What waits for me (each source's own rule: Jira and GitHub) goes to the Radar"},
        "ask_patterns": {"type": ["array", "null"], "items": {"type": "string"}, "description": "What counts as a question (regex); [] off"},
        "interval": {"type": ["integer", "null"], "minimum": 60, "description": "Seconds between reads"},
        "limit": {"type": ["integer", "null"], "minimum": 1, "description": "How many items a query reads"}}}


def _group_schema():
    from mycenter.sources import tasks
    d = config.get()  # the models and efforts the board offers (config models, efforts)
    st = lambda what: {**S, "description": what}
    return {"type": "object", "additionalProperties": False, "description": "A merge patch on the group: a field null removes it.", "properties": {
        "title": {"type": ["string", "object"], "description": "A new name: a text, or {language: text}; {sprint} in it is the sprint's name"},
        "source": {"type": "string", "enum": sorted(tasks.SHOWS), "description": "Which tracker the group reads"},
        "show": {"type": "string", "enum": sorted({x for v in tasks.SHOWS.values() for x in v}),
                 "description": "; ".join(f"{k}: {', '.join(v)}" for k, v in tasks.SHOWS.items()) + ". mine: my open issues; sprint: a Jira board's "
                                "active sprint, a Linear team's cycle, a GitHub project's iteration; project: a GitHub project's items; custom: its own query"},
        "instance": st("Jira: which instance (its host, as in Sources); Linear: the workspace"),
        "board": {"type": ["integer", "null"], "description": "Jira: the board whose active sprint sprint shows (list_choices jira offers them)"},
        "team": st("Linear: the team key whose cycle sprint shows"), "project": st("GitHub: owner/number or the project's URL"),
        "view": {"type": ["integer", "null"], "description": "GitHub: the project view's number (…/views/3)"},
        "scope": st("GitHub: where to look, e.g. org:my-org"), "query": st("Its own query: JQL, a GitHub search, or a project filter"),
        "limit": {"type": ["integer", "null"], "minimum": 1}, "exclude_previous": {"type": ["boolean", "null"], "description": "Leave out what a group above shows"},
        "model": {"type": ["string", "null"], "enum": d["models"] + [None], "description": "The model of sessions started from it"},
        "effort": {"type": ["string", "null"], "enum": d["efforts"] + [None], "description": "The effort of sessions started from it"}}}


def _mail_fields():
    from mycenter.sources import mailboxes
    arr = {"type": "array", "items": {"type": "string"}}
    return {
        "on": {"type": "boolean", "description": "true: mail on the Radar (the mail section); false: no mail on the Radar (the mailboxes stay for the calendar)"},
        "my_names": {"type": ["array", "null"], "items": {"type": "string"}, "description": "How the user appears in To (a part of the address "
                     "or name, lower case); null: asked from each mailbox. A mail comes to the Radar only when one is in To"},
        "robots_add": {**arr, "description": "Senders that are robots (a part of the address or name, or a regex): their mail stays off the "
                       "Radar. Added to the list in use, the built-in ones kept"},
        "robots_remove": {**arr, "description": "Patterns taken out of the list in use (exactly as mail_read shows them)"},
        "robots_built_in": {"type": "boolean", "description": "true: back to the built-in list of robots alone (nothing else with it)"},
        "unread_limit": {"type": ["integer", "null"], "minimum": 1, "description": "How many of the latest unread mails to look at"},
        "interval": {"type": ["integer", "null"], "minimum": 30, "description": "Seconds between reads"},
        "mailbox": {"type": "object", "additionalProperties": False, "required": ["kind"], "description": "One mailbox; the others and their passwords stay", "properties": {
            "kind": {"type": "string", "enum": sorted(mailboxes.KINDS)}, "user": {"type": "string", "description": "Which one, when there are several (its user); with password_ref, a Gmail address not there yet is added"},
            "read_mail": {"type": "boolean", "description": "false: this mailbox's mail is left out (not for work)"},
            "enabled": {"type": "boolean", "description": "false: the mailbox is off, kept in the config"},
            "password_ref": {"type": "string", "pattern": REF, "description": "Gmail: where its app password is: keychain:NAME or $NAME, never the password"}}}}


def _cal_fields():
    return {
        "on": {"type": "boolean", "description": "true: meetings on the board (the calendar section); false: none (the calendars stay in Sources)"},
        "workday": {"type": ["array", "null"], "items": {"type": "string"}, "description": "[start, end] as HH:MM, e.g. [\"09:00\", \"18:00\"]: the day strip and its free windows; null: the default"},
        "remind_minutes": {"type": ["integer", "null"], "minimum": 0, "description": "How many minutes before its start a meeting comes to the Radar"},
        "interval": {"type": ["integer", "null"], "minimum": 60, "description": "Seconds between reads"},
        "join_patterns": {"type": ["array", "null"], "items": {"type": "string"}, "description": "Regexes of a join link in the location or description; null: Teams, Zoom, Google Meet"},
        "ical_add": {"type": "object", "additionalProperties": False, "required": ["url_ref"], "properties": {
            "url_ref": {"type": "string", "pattern": REF, "description": "Where the calendar's secret iCal address is: keychain:NAME or $VARIABLE (Google: settings → Secret address in iCal format). Never the address itself"},
            "name": {"type": "string", "description": "A label for it"},
            "email": {"type": "string", "description": "My address in it, to see invitations without my answer (Google's comes from the link)"}}},
        "ical_remove": {"type": "string", "description": "The name of an iCal calendar to remove (calendar_read names them)"}}


def _rule_schema():
    from mycenter import sources
    from mycenter.rules import attention
    sources.load()  # MCP-8a: every source's rows, whatever was imported before
    pat = {"type": ["string", "array"], "items": {"type": "string"}}
    return {"type": "object", "additionalProperties": False, "required": ["action"], "properties": {
        "source": {"type": ["string", "array"], "items": {"type": "string"}, "description": "Which rows: " + ", ".join(sorted(attention._views))
                   + ", or a list's title; none: all"},
        **{k: {**pat, "description": f"A pattern (regex, case-insensitive) on the row's {k}; board_explain shows how a row looks to the rules"} for k in attention.CONDS},
        "older_than": {"type": "number", "description": "Days"}, "newer_than": {"type": "number", "description": "Days"},
        "action": {"type": "string", "enum": list(attention.ACTIONS), "description": "me: on the strip; fyi: for information, off it; hide: nowhere"},
        "note": {"type": "string", "description": "Why, in the user's words"}}}


def _radar_fields():
    from mycenter.board import radar
    d = config.get()
    return {
        "days": {"type": "integer", "minimum": 1, "description": "How far back the strip goes; what waits longer moves to the tail Waiting long"},
        "hide_done": {"type": "boolean", "description": "Done and seen rows leave the strip at once, instead of staying faded till its end"},
        "place": {"type": "object", "additionalProperties": False, "description": "Per action: on the strip or off the Radar",
                  "properties": {a: {"type": "string", "enum": ["top", "off"]} for a in radar.ACTIONS}},
        "check": {"type": "boolean", "description": "A cheap model reads people's mail and the questions in issues and drops what wants nothing from the user"},
        "model": {"type": "string", "enum": d["models"] + [""], "description": "The check's model; \"\": no check"},
        "recaps": {"type": "boolean", "description": "Session recaps by the same model"},
        "suggest": {"type": "boolean", "description": "The board's proposals at the head of the Radar"},
        "rule_add": {**_rule_schema(), "description": "An attention rule, put first (the first that matches decides)"},
        "rule_remove": {"type": "object", "additionalProperties": False, "required": ["index", "is"], "properties": {
            "index": {"type": "integer", "minimum": 0}, "is": {**_rule_schema(), "required": [], "description": "The rule as radar_read showed it: refused if another is there now"}}}}


NEVER_MODES = ("bypassPermissions",)  # S-1: tasks carry text from mail and chats; no tool offers it, whatever the config lists


CODEX_EFFORTS = ("minimal", "low", "medium", "high", "xhigh")  # AG-1 (#438): codex.new_session, as the reference's values
CODEX_PERMS = ("read-only", "workspace-write", "auto")


def _session_fields():
    from mycenter.sessions import terminals
    d = config.get()
    one = lambda vals, what: {"type": ["string", "null"], "enum": list(vals) + [None], "description": what}
    return {
        "model": one(d["models"], "The model of new sessions (claude --model); null: Claude Code's own"),
        "effort": one(d["efforts"], "The effort of new sessions (claude --effort); null: the model's default"),
        "permission_mode": one([m for m in d["permission_modes"] if m not in NEVER_MODES],
                               "The permission mode of new sessions (claude --permission-mode); null: Claude Code's own. A resumed session keeps its own"),
        "codex_model": {"type": ["string", "null"], "description": "The model of new Codex sessions in a terminal (codex -m); null: Codex's own"},
        "codex_effort": one(CODEX_EFFORTS, "The reasoning effort of new Codex sessions in a terminal; null: Codex's own"),
        "codex_permissions": one(CODEX_PERMS, "What new Codex sessions in a terminal may do: read-only, workspace-write, or auto "
                                              "(codex --approve-for-me); null: Codex's own. Never danger-full-access"),
        "open_in": {"type": "string", "enum": sorted(terminals.DRIVERS) + ["app"], "description": "Where new and reopened sessions open: a terminal, or the Claude app"},
        "tab_color": {"type": "boolean", "description": "Color the iTerm2 tab like the session"},
        "auto_colors_exclude": {"type": ["array", "null"], "items": {"type": "string", "enum": list(d["colors"])},
                                "description": "Colors never picked automatically for a new session"}}


HINTS = ("pr", "session", "component", "prefix")
PREFIX = r"^[A-Z][A-Z0-9_]*$"


def _workspace_fields():
    path = {"type": "string", "minLength": 1}
    return {
        "roots_add": {"type": "array", "items": path, "description": "Folders (and their subfolders) to offer when a session is created"},
        "roots_remove": {"type": "array", "items": path, "description": "Folders to stop offering, as workspace_read shows them"},
        "prefix_dirs": {"type": "object", "description": "Per issue key prefix, its folder (e.g. {\"ABC\": \"~/src/abc\"}); null: the board learns it again",
                        "additionalProperties": {"type": ["string", "null"], "minLength": 1}},
        "key_prefixes": {"type": "array", "items": {"type": "string", "pattern": PREFIX},
                         "description": "Which KEY-123 strings count as issues; empty: the project keys of the configured Jira instances"},
        "mode": {"type": "string", "enum": ["worktree", "clone"], "description": "worktree: a session for an issue works in its own place with a git worktree; clone: in the repository as it is"},
        "worktree_root": {**path, "description": "Where the places of issues go: <worktree_root>/<KEY>"},
        "housekeeping_days": {"type": "integer", "minimum": 0, "description": "Places unused this many days are removed when nothing would be lost; 0: never"},
        "branch": {"type": "object", "additionalProperties": False, "description": "A new worktree without a PR: a new branch named so (\"{key}\" is the issue key), or null: detached",
                   "properties": {h: {"type": ["string", "null"], "minLength": 1} for h in ("github", "bitbucket")}},
        "hints": {"type": "array", "items": {"type": "string", "enum": list(HINTS)},
                  "description": "How the board finds an issue's repository, in order: its PR, earlier sessions about it, a repository named like its component, the prefix's folder"},
        "fetch": {"type": "boolean", "description": "git fetch before a worktree is made"}}


def tools():
    """The tools, with the values of their registries as of now."""
    from . import configure
    obj = lambda props, req=(): {"type": "object", "properties": props, "required": list(req), "additionalProperties": False}
    return [
        {"name": "github_prs_read", "inputSchema": obj({"since": {"type": "number", "description": "An apply's saved_at: then status.fresh says whether the PRs were read with that change yet."}}),
         "description": "GitHub pull requests on the board: whether they are on, the searches in use and their defaults, the gh login, "
                        "what the last read reported. Call it first when the user asks about GitHub PRs on the board."},
        {"name": "github_prs_preview", "inputSchema": obj(GH_FIELDS),
         "description": "What a change of GitHub PRs would do, nothing saved: the merge patch, the Radar rows that would leave "
                        "and come, and what each search finds now (count, first titles). Show it to the user before apply."},
        {"name": "github_prs_apply", "inputSchema": obj({**GH_FIELDS,
                                                          "base_version": {"type": "string", "description": "The version github_prs_read gave: refused if the config changed since."},
                                                          "why": {"type": "string", "description": "The reason in the user's words; the history shows it."}},
                                                         ["base_version", "why"]),
         "description": "Write a change of GitHub PRs: one change in the config's history (config_undo takes it back). Returns its "
                        "id and saved_at; then github_prs_read with since=saved_at shows the first read with it."},
        {"name": "github_prs_test", "inputSchema": obj({}),
         "description": "Check GitHub PRs now: gh's login, and what each search in use finds (count, first titles, or the error)."},
        {"name": "bitbucket_prs_read", "inputSchema": obj({"since": {"type": "number", "description": "An apply's saved_at: then status.fresh says whether the PRs were read with that change yet."}}),
         "description": "Bitbucket pull requests on the board: the connection (address, login, where the token is), whether PRs "
                        "from it are on, what the last read reported. Call it first when the user asks about Bitbucket on the board."},
        {"name": "bitbucket_prs_preview", "inputSchema": obj(BB_FIELDS),
         "description": "What a change of Bitbucket would do, nothing saved: the merge patch, the Radar rows that would leave and "
                        "come, and with a new address, login or token, a check of that connection with how many PRs it finds."},
        {"name": "bitbucket_prs_apply", "inputSchema": obj({**BB_FIELDS,
                                                             "base_version": {"type": "string", "description": "The version bitbucket_prs_read gave: refused if the config changed since."},
                                                             "why": {"type": "string", "description": "The reason in the user's words; the history shows it."}},
                                                            ["base_version", "why"]),
         "description": "Write a change of Bitbucket: one change in the config's history (config_undo takes it back). Returns its id "
                        "and saved_at; then bitbucket_prs_read with since=saved_at shows the first read with it."},
        {"name": "bitbucket_prs_test", "inputSchema": obj({}),
         "description": "Check Bitbucket now with the saved config: the server, the login, how many open PRs are mine and wait for my review."},
        {"name": "lists_read", "inputSchema": obj({"title": {"type": "string", "description": "One list in full; without it, every list in short."}}),
         "description": "The lists (what the user watches beyond what involves them): each with its queries, rules, what it found at "
                        "its last read and since when it finds nothing; one in full with its title."},
        {"name": "list_choices", "inputSchema": obj({"source": {"type": "string", "enum": sorted(choices_sources())}}),
         "description": "What the user already made in the sources (Jira filters and boards, GitHub repositories, projects and views, "
                        "Slack channels, Linear views, projects and teams), each with the match it gives a list. Offer these before writing a query."},
        {"name": "list_preview", "inputSchema": obj({"title": {"type": "string", "description": "The list's title (a new one for a new list)."},
                                                      "list": _list_schema()}, ["title"]),
         "description": "What a list would be, nothing saved: what each of its queries finds now (count, first titles, or the error), where "
                        "its items would go under its rules, and the Radar rows that would leave and come. With the title alone, the saved list checked now."},
        {"name": "list_apply", "inputSchema": obj({"title": {"type": "string", "description": "The list's title; a title not there makes a new list."},
                                                    "list": _list_schema(),
                                                    "remove": {"type": "boolean", "description": "true: remove the list (nothing else with it)"},
                                                    "base_version": {"type": "string", "description": "The version lists_read gave."},
                                                    "why": {"type": "string", "description": "The reason in the user's words."}},
                                                   ["title", "base_version", "why"]),
         "description": "Write one list: the merge patch on it (a new list with a title not there), or its removal; the other lists "
                        "stay as they are. One change in the history (config_undo takes it back)."},
        {"name": "tasks_read", "inputSchema": obj({"title": {"type": "string", "description": "One group in full; without it, every group in short."}}),
         "description": "The groups of the Tasks window (the user's issues, sprints, projects to start sessions from), in their order, "
                        "and the trackers a group can read."},
        {"name": "task_group_preview", "inputSchema": obj({"title": {"type": "string", "description": "The group's title (in any language it has; a new one for a new group)."},
                                                            "group": _group_schema()}, ["title"]),
         "description": "What a group would show, nothing saved: the count and first tasks, its link, and the problems of the draft. With the title alone, the saved group checked now."},
        {"name": "task_group_apply", "inputSchema": obj({"title": {"type": "string", "description": "The group's title; a title not there makes a new group."},
                                                          "group": _group_schema(),
                                                          "position": {"type": "integer", "minimum": 0, "description": "Its place among the groups, 0 first (exclude_previous looks above it)"},
                                                          "remove": {"type": "boolean", "description": "true: remove the group"},
                                                          "base_version": {"type": "string", "description": "The version tasks_read gave."},
                                                          "why": {"type": "string", "description": "The reason in the user's words."}},
                                                         ["title", "base_version", "why"]),
         "description": "Write one group of the Tasks window: the merge patch on it (a new group with a title not there), its place, or "
                        "its removal; the other groups stay. Refused when the group would have a problem. One change in the history. Its answer says what the saved group shows, read after the save."},
        {"name": "mail_read", "inputSchema": obj({"since": {"type": "number", "description": "An apply's saved_at: then status.fresh says whether mail was read with it."}}),
         "description": "Mail on the board: the mailboxes and whether each is read, my names in To, the robots' senders in use and "
                        "the built-in ones, how many mails of the last read came to the Radar and why not the others. The board is no "
                        "mail client: a mail comes to the Radar when a person wrote it to me (MAIL-2); there are no mail rules."},
        {"name": "mail_preview", "inputSchema": obj(_mail_fields()),
         "description": "What a change of mail would do, nothing saved: the merge patch, and the mails of the last read that would "
                        "come to the Radar or leave it (subject, sender, before and after)."},
        {"name": "mail_apply", "inputSchema": obj({**_mail_fields(),
                                                    "base_version": {"type": "string", "description": "The version mail_read gave."},
                                                    "why": {"type": "string", "description": "The reason in the user's words."}},
                                                   ["base_version", "why"]),
         "description": "Write a change of mail: one change in the history (config_undo takes it back)."},
        {"name": "calendar_read", "inputSchema": obj({"since": {"type": "number", "description": "An apply's saved_at: then status.fresh says whether the calendars were read with it."}}),
         "description": "Meetings on the board: the calendars (Exchange, iCal ones by name) and how many meetings each gave today and "
                        "tomorrow, the workday, how early a meeting comes to the Radar, the join link patterns, errors."},
        {"name": "calendar_preview", "inputSchema": obj(_cal_fields()),
         "description": "What a change of the calendar would do, nothing saved: the merge patch, its problems, the Radar rows that leave and "
                        "come, and with a new iCal calendar, a read of it (how many meetings today and tomorrow)."},
        {"name": "calendar_apply", "inputSchema": obj({**_cal_fields(),
                                                        "base_version": {"type": "string", "description": "The version calendar_read gave."},
                                                        "why": {"type": "string", "description": "The reason in the user's words."}},
                                                       ["base_version", "why"]),
         "description": "Write a change of the calendar: one change in the history (config_undo takes it back)."},
        {"name": "radar_read", "inputSchema": obj({}),
         "description": "The Radar's settings (the strip's length, done rows, which actions are on it, the model check, recaps, "
                        "proposals) and the attention rules in order, each with when it last decided a row."},
        {"name": "radar_preview", "inputSchema": obj(_radar_fields()),
         "description": "What a change of the Radar would do, nothing saved: the merge patch, its problems, and the Radar rows that leave and come (a few by name)."},
        {"name": "radar_apply", "inputSchema": obj({**_radar_fields(),
                                                     "base_version": {"type": "string", "description": "The version radar_read gave."},
                                                     "why": {"type": "string", "description": "The reason in the user's words."}},
                                                    ["base_version", "why"]),
         "description": "Write a change of the Radar: one change in the history (config_undo takes it back)."},
        {"name": "sessions_read", "inputSchema": obj({}),
         "description": "How the board starts sessions: their model, effort and permission mode, where they open and what this machine "
                        "has (iTerm2, Terminal, tmux, the Claude app), the tab colors."},
        {"name": "sessions_preview", "inputSchema": obj(_session_fields()),
         "description": "What a change of how sessions start would do, nothing saved: the merge patch, the flags a new session would get, and "
                        "where it would open, with a warning when this machine lacks it."},
        {"name": "sessions_apply", "inputSchema": obj({**_session_fields(),
                                                        "base_version": {"type": "string", "description": "The version sessions_read gave."},
                                                        "why": {"type": "string", "description": "The reason in the user's words."}},
                                                       ["base_version", "why"]),
         "description": "Write a change of how sessions start: one change in the history (config_undo takes it back). Running sessions keep theirs."},
        {"name": "workspace_read", "inputSchema": obj({}),
         "description": "Where sessions work: the folders offered (with how many repositories each holds), the folder per issue key prefix "
                        "(set, or learned from the user's choices), which keys count as issues, and how a session for an issue gets its place."},
        {"name": "workspace_preview", "inputSchema": obj(_workspace_fields()),
         "description": "What a change of where sessions work would do, nothing saved: the merge patch, its problems, and per folder named "
                        "whether it exists and how many repositories it holds."},
        {"name": "workspace_apply", "inputSchema": obj({**_workspace_fields(),
                                                         "base_version": {"type": "string", "description": "The version workspace_read gave."},
                                                         "why": {"type": "string", "description": "The reason in the user's words."}},
                                                        ["base_version", "why"]),
         "description": "Write a change of where sessions work: one change in the history (config_undo takes it back). Places already made stay."},
        {"name": "source_test", "inputSchema": obj({"kind": {"type": "string", "enum": configure.test_kinds()},
                                                     "instance": {"type": "string", "description": "Which one, when there are several: a Gmail's address, a calendar's name, else its host or URL. Without it, all of the kind."}}, ["kind"]),
         "description": "Check a source's saved connections, as Settings' Check does: ok is true only when every one checked passes; the answer names them."},
        {"name": "board_explain", "inputSchema": obj({"source": {"type": "string", "enum": sorted(configure.EXPLAINERS)},
                                                       "text": {"type": "string", "description": "A key, a URL, or a part of the title, sender or text."}}, ["source", "text"]),
         "description": "Why an item is where it is on the board: its facts, the rule that decided, and the settings that would move it."},
        {"name": "config_undo", "inputSchema": obj({"change_id": {"type": "string", "description": "The id an apply returned, or one from the history."}}, ["change_id"]),
         "description": "Take back one change of the config and only it; later changes stay. Refused when a later change touched the same setting."},
    ]


def _type_ok(v, t):
    ts = t if isinstance(t, list) else [t]
    return any({"string": isinstance(v, str), "number": isinstance(v, (int, float)) and not isinstance(v, bool),
                "integer": isinstance(v, int) and not isinstance(v, bool), "boolean": isinstance(v, bool),
                "null": v is None, "object": isinstance(v, dict), "array": isinstance(v, list)}[x] for x in ts)


def check(schema, args, at=""):
    """The problems of a call's arguments against the tool's schema: [text]; objects and arrays inside are checked too."""
    if not isinstance(args, dict):
        return [f"{at.rstrip('.') or 'the arguments'} must be an object"]
    props, more, bad = schema.get("properties") or {}, schema.get("additionalProperties", True), []
    bad += [f"{at}{k} is required" for k in schema.get("required") or [] if k not in args]
    for k0, v in args.items():
        p = props.get(k0)
        if p is None and isinstance(more, dict):
            p = more
        if p is None:
            if more is False:
                bad.append(f"{at}{k0} is not an argument here (it takes {', '.join(props) or 'none'})")
            continue
        bad += _value(p, v, at + k0)
    return bad


def _value(p, v, k):
    """The problems of one value against its schema, at any depth."""
    if "type" in p and not _type_ok(v, p["type"]):
        return [f"{k} must be {p['type'] if isinstance(p['type'], str) else ' or '.join(p['type'])}"]
    if "enum" in p and v not in p["enum"]:
        return [f"{k} must be one of {', '.join(str(x) for x in p['enum'] if x is not None)}"]
    if isinstance(v, str):
        if "pattern" in p and not re.search(p["pattern"], v):
            return [f"{k} must match {p['pattern']}" + (": a reference, not the secret itself" if p["pattern"] == REF else "")]
        if len(v) < p.get("minLength", 0):
            return [f"{k} must not be empty"]
    if isinstance(v, (int, float)) and not isinstance(v, bool) and "minimum" in p and v < p["minimum"]:
        return [f"{k} must be at least {p['minimum']}"]
    if isinstance(v, dict) and ("properties" in p or isinstance(p.get("additionalProperties"), dict)):
        return check(p, v, k + ".")
    if isinstance(v, list) and isinstance(p.get("items"), dict):
        return [x for i, y in enumerate(v) for x in _value(p["items"], y, f"{k}[{i}]")]
    return []


def _gh_now():
    prs = config.user_config().get("prs")
    gh = prs.get("github") if isinstance(prs, dict) else None
    return prs, gh


def _patch(a):
    """The merge patch of GitHub PR fields: on false turns GitHub's off; any other field (or on true) writes them on."""
    fields = {k: a[k] for k in ("author_query", "review_query", "reviewed_query", "interval") if k in a}
    if a.get("on") is False:
        if fields:
            raise confgate.Refused("on false takes no other field: GitHub PRs off keep no searches")
        return {"prs": {"github": False}}
    if "on" not in a and not fields:
        raise confgate.Refused("nothing to change: give on, or a field")
    prs, gh = _gh_now()
    if isinstance(prs, dict) and isinstance(gh, dict) and not fields and a.get("on"):
        return {}  # on already
    return {"prs": {"github": fields}}


def _found(queries):
    from mycenter.sources import objects
    out = {}
    for k, q in queries.items():
        if not q:
            out[k] = {"none": True}
            continue
        try:
            got = objects.github.query(q, 30)
            out[k] = {"count": len(got), "titles": [f"{o.get('key')} {o.get('title')}" for o in got[:SAMPLE]]}
        except Exception as e:
            out[k] = {"error": config.err_text(e)[:300]}
    return out


def _in_use(gh):
    gh = gh if isinstance(gh, dict) else {}
    return {k: gh.get(k, GH_DEFAULTS[k]) for k in ("author_query", "review_query", "reviewed_query")}


def read(a):
    from mycenter.services import connections
    from mycenter.sources import feed, prs as prsmod
    cfg = config.user_config()
    prs, gh = _gh_now()
    try:
        login = connections.github.login()
    except Exception as e:
        login = {"error": config.err_text(e)[:300]}
    st = feed.status(a.get("since")).get("prs") or {}
    section = "absent" if "prs" not in cfg else "off" if prs in (None, False) else "on"
    return {"version": confgate.version(cfg), "on": bool(prsmod.enabled() and gh is not False and connections.github.cli(config.source("github") or {})),
            "prs_section": section, "github": gh,
            "in_use": {**_in_use(gh), "interval": gh.get("interval", GH_DEFAULTS["interval"]) if isinstance(gh, dict) else GH_DEFAULTS["interval"]},
            "defaults": GH_DEFAULTS, "login": login,
            "status": {k: st.get(k) for k in ("enabled", "errors", "polled", "fresh") if k in st}}


def preview_(a):
    from . import preview
    patch = _patch(a)
    _, gh = _gh_now()
    new = (patch.get("prs") or {}).get("github") if patch else {}
    out = {"patch": patch, "board": preview.board_diff(patch) if patch else {"note": "nothing changes"}}
    if new is not False:  # what the searches in use after the change find now
        after = {**(gh if isinstance(gh, dict) else {}), **{k: v for k, v in (new or {}).items() if v is not None}}
        for k, v in (new or {}).items():
            if v is None:
                after.pop(k, None)  # null: back to the default
        out["found"] = _found(_in_use(after))
    return out


def apply(a):
    from . import configure
    patch = _patch({k: v for k, v in a.items() if k not in ("base_version", "why")})
    if not patch:
        return {"note": "nothing changes: GitHub PRs are on already", "version": confgate.version()}
    r = configure.do_patch(patch, a["why"], base=a["base_version"])
    return {"id": r.get("id"), "version": r.get("version"), "saved_at": r["saved_at"], "patch": patch,
            "next": "github_prs_read with since=saved_at: status.fresh true once the PRs were read with this change"}


def test(a):
    from mycenter.services import connections
    _, gh = _gh_now()
    r = connections.github.test(config.source("github") or {})
    return {"login": r, "found": _found(_in_use(gh)) if r.get("ok") else {}}


# ---------------------------------------------------------------- lists

def choices_sources():
    from mycenter.sources import choices
    return list(choices.SOURCES)


def _lists():
    ls = config.user_config().get("lists")
    return ls if isinstance(ls, list) else []


def _find(title):
    t = (title or "").strip()
    return next((i for i, x in enumerate(_lists()) if isinstance(x, dict) and (x.get("title") or "").strip() == t), None)


def _drafted(a):
    """(the lists after the call, the list after it or None, its index or None, new)."""
    ls, i = [dict(x) if isinstance(x, dict) else x for x in _lists()], _find(a["title"])
    if a.get("remove"):
        if a.get("list"):
            raise confgate.Refused("remove takes no list patch")
        if i is None:
            raise confgate.Refused(f"no list titled {a['title']!r} (lists_read names them)")
        return ls[:i] + ls[i + 1:], None, i, False
    patch = a.get("list") or {}
    if i is None:
        if not (patch.get("match") or {}):
            raise confgate.Refused("a new list needs a match (list_choices offers what the user made in the sources)")
        new = confgate.merge({"title": a["title"].strip()}, patch)
        return ls + [new], new, len(ls), True
    if ls[i].get("preset") and "match" in patch:
        raise confgate.Refused(f"{a['title']!r} is a built-in list: its queries are kept by the board; change its rules or news")
    got = confgate.merge(ls[i], patch)
    if (got.get("title") or "").strip() != a["title"].strip() and _find(got.get("title")) is not None:
        raise confgate.Refused(f"another list is titled {got.get('title')!r}")
    ls[i] = got
    return ls, got, i, False


def lists_read(a):
    from mycenter.sources import lists
    slots, cfg = lists._load(), config.user_config()
    found = {t: v for t, v in lists._found.items()}

    def short(x):
        t = (x.get("title") or "").strip()
        s, f = slots.get(t) or {}, found.get(t) or {}
        return {"title": t, "preset": x.get("preset"), "match": x.get("match"), "rules": len(x.get("rules") or []), "waits": x.get("waits"),
                "last_read": {"items": len(f.get("items") or []), "at": f.get("ts")} if f else None,
                "found_nothing_since": s.get("found_at") or s.get("first") if s and not f.get("items") else None}
    ls = [x for x in _lists() if isinstance(x, dict)]
    if a.get("title"):
        i = _find(a["title"])
        if i is None:
            return {"error": f"no list titled {a['title']!r}", "titles": [x.get("title") for x in ls]}
        return {"version": confgate.version(cfg), "list": confgate.redact(ls[i]), "now": short(ls[i])}
    return {"version": confgate.version(cfg), "lists": [short(x) for x in ls]}


def list_preview(a):
    from mycenter.sources import lists
    from . import preview
    change = bool(a.get("list") or a.get("remove"))
    if change:
        ls, lst, _, new = _drafted(a)
    else:  # the saved list, checked now
        i = _find(a["title"])
        if i is None:
            return {"error": f"no list titled {a['title']!r}: give list with its match to see a new one"}
        ls, lst, new = _lists(), _lists()[i], False
    out = {}
    if lst is not None:
        try:
            out["found"] = lists.preview(lst) or {"error": "the list has no query"}
        except Exception as e:
            out["found"] = {"error": config.err_text(e)[:300]}
        if lst.get("rules") is not None and not new:
            r = lists.placement(lst, lst.get("rules"), draft=True)
            out["placement"] = {"state": r.get("state"), "moves": [x for x in r.get("items") or [] if x.get("from") != x.get("to")][:20]}
    if change:
        out["board"] = preview.board_diff({"lists": ls})
    return out


def list_apply(a):
    from . import configure
    ls, lst, _, new = _drafted(a)
    r = configure.do_patch({"lists": ls}, a["why"], base=a["base_version"])
    return {"id": r.get("id"), "version": r.get("version"), "saved_at": r["saved_at"], "made" if new else "removed" if lst is None else "changed": a["title"],
            "next": "list_preview with the title: what it finds now"}


# ---------------------------------------------------------------- Tasks groups

def _groups():
    g = config.user_config().get("picker")
    return g if isinstance(g, list) else []


def _titled(g, title):
    t, x = (title or "").strip(), (g or {}).get("title")
    return bool(t) and (t in [str(v).strip() for v in x.values()] if isinstance(x, dict) else str(x or "").strip() == t)


def _gfind(title):
    return next((i for i, g in enumerate(_groups()) if isinstance(g, dict) and _titled(g, title)), None)


def _gdrafted(a):
    """(the groups after the call, the group after it or None, new)."""
    gs, i = [dict(g) if isinstance(g, dict) else g for g in _groups()], _gfind(a["title"])
    if a.get("remove"):
        if a.get("group") or "position" in a:
            raise confgate.Refused("remove takes nothing else")
        if i is None:
            raise confgate.Refused(f"no group titled {a['title']!r} (tasks_read names them)")
        return gs[:i] + gs[i + 1:], None, False
    patch, new = a.get("group") or {}, i is None
    if new:
        if not patch.get("source") or not patch.get("show"):
            raise confgate.Refused("a new group needs its source and show")
        g = confgate.merge({"title": a["title"].strip()}, patch)
        gs.append(g)
        i = len(gs) - 1
    else:
        g = gs[i] = confgate.merge(gs[i], patch)
        if "title" in patch and any(_titled(x, t) for j, x in enumerate(gs) if j != i
                                    for t in ((patch["title"].values() if isinstance(patch["title"], dict) else [patch["title"]]))):
            raise confgate.Refused("another group has that title")
    if "position" in a:
        gs.insert(min(a["position"], len(gs) - 1), gs.pop(i))
    return gs, g, new


def _gproblems(gs):
    _, problems = confgate.drafted({"picker": gs})
    return [p for p in problems if p["path"].startswith("picker")]


def tasks_read(a):
    from mycenter.sources import tasks
    gs = [g for g in _groups() if isinstance(g, dict)]
    ver = confgate.version()
    if a.get("title"):
        i = _gfind(a["title"])
        if i is None:
            return {"error": f"no group titled {a['title']!r}", "titles": [tasks.label(g) for g in gs]}
        return {"version": ver, "position": i, "group": gs[i], "as_read": tasks.normalize(gs[i])}
    return {"version": ver, "groups": [{"position": i, "title": g.get("title"), "source": tasks.normalize(g)["source"], "show": tasks.normalize(g).get("show")}
                                       for i, g in enumerate(gs)], "trackers": tasks.available()}


def group_preview(a):
    if a.get("group"):
        gs, g, _ = _gdrafted(a)
        out = {"problems": _gproblems(gs)}
    else:
        i = _gfind(a["title"])
        if i is None:
            return {"error": f"no group titled {a['title']!r}: give group with its source and show to see a new one"}
        g, out = _groups()[i], {}
    if out.get("problems"):
        return out
    out["shows"] = _gshows(g)
    return out


def _gshows(g):
    """What a group shows, read now, or the error."""
    from mycenter.sources import tasks
    try:
        return tasks.preview(tasks.normalize(g))
    except Exception as e:
        return {"error": config.err_text(e)[:300]}


def group_apply(a):
    from . import configure
    gs, g, new = _gdrafted(a)
    bad = _gproblems(gs) if g is not None else []
    if bad:
        return {"error": "the group would have problems: " + "; ".join(f"{p['path']}: {p['problem']}" for p in bad)}
    r = configure.do_patch({"picker": gs}, a["why"], base=a["base_version"])
    out = {"id": r.get("id"), "version": r.get("version"), "made" if new else "removed" if g is None else "changed": a["title"]}
    if g is not None:  # #137: what it shows, read after the save: the count to tell is this one, not the preview's
        out["shows"] = _gshows(g)
    return out


# ---------------------------------------------------------------- mail

def _mail_patch(a):
    from mycenter.sources import mail
    cfg = config.user_config()
    m, p = cfg.get("mail") if isinstance(cfg.get("mail"), dict) else {}, {}
    if not a:
        raise confgate.Refused("nothing to change: give on, or a field")
    if a.get("on") is False:
        if len(a) > 1:
            raise confgate.Refused("on false takes no other field")
        return {"mail": None}
    mp = {k: a[k] for k in ("my_names", "unread_limit", "interval") if k in a}
    if "my_names" in mp and mp["my_names"] is not None:
        mp["my_names"] = [n.strip().lower() for n in mp["my_names"] if n.strip()]
    if a.get("robots_built_in"):
        if a.get("robots_add") or a.get("robots_remove"):
            raise confgate.Refused("robots_built_in takes no robots_add or robots_remove")
        mp["robot_patterns"] = None
    elif a.get("robots_add") or a.get("robots_remove"):
        have = list(m.get("robot_patterns") or mail.DEFAULT_ROBOTS)
        gone = [x for x in a.get("robots_remove") or [] if x not in have]
        if gone:
            raise confgate.Refused(f"not in the list in use: {', '.join(gone)} (mail_read shows it)")
        new = [x for x in have if x not in (a.get("robots_remove") or [])] + [x for x in a.get("robots_add") or [] if x not in have]
        mp["robot_patterns"] = None if new == mail.DEFAULT_ROBOTS else new
    if mp or a.get("on") is True and cfg.get("mail") is None:
        p["mail"] = mp
    if a.get("mailbox"):
        b = a["mailbox"]
        kind, v = b["kind"], cfg.get(b["kind"])
        new = {k: b[k] for k in ("read_mail", "enabled") if k in b}
        if "password_ref" in b:
            if kind != "gmail" or not b.get("user"):
                raise confgate.Refused("password_ref is for a Gmail, named by user")
            new["password"] = b["password_ref"]
        if not new:
            raise confgate.Refused("mailbox: give read_mail, enabled or password_ref")
        have = v if isinstance(v, list) else [v] if isinstance(v, dict) else []
        hit = [i for i, c in enumerate(have) if isinstance(c, dict) and (not b.get("user") or (c.get("user") or "").lower() == b["user"].lower())]
        if not hit and "password" in new:
            p[kind] = have + [{"user": b["user"], **new}]
        elif len(hit) != 1:
            raise confgate.Refused(f"{'no' if not hit else 'several'} {kind} mailboxes" + ("" if hit else f" for {b.get('user')}") + ": name it by user")
        elif isinstance(v, dict):
            p[kind] = new
        else:
            p[kind] = [{**c, **new} if i == hit[0] else c for i, c in enumerate(have)]
    return p


def _mail_check(a, cfg):
    """{"check": ...} of the mailbox a call connects (a new password, or on again), under a config; {} for any other."""
    from mycenter.services import connections
    b = a.get("mailbox") or {}
    if "password_ref" not in b and b.get("enabled") is not True:
        return {}
    hit = [c for c in config.sources(b["kind"], cfg) if not b.get("user") or (c.get("user") or "").lower() == b["user"].lower()]
    return {"check": {"instance": config.instance_id(b["kind"], hit[0]), **connections.get(b["kind"]).test(hit[0])}} if hit else {}


def _mail_verdicts(cfg):
    """The last read's mails as a config decides them: [(why entry, verdict)]."""
    from mycenter.rules import patterns
    from mycenter.sources import mail
    with mail._lock:
        why = [dict(w) for w in mail._state.get("why") or []]
    m = cfg.get("mail") if isinstance(cfg.get("mail"), dict) else {}
    robots = patterns.rx(m.get("robot_patterns") or mail.DEFAULT_ROBOTS)
    names = [n.lower() for n in m["my_names"]] if m.get("my_names") else None
    return [(w, mail.verdict(w, names if names is not None else w.get("my_names") or [], robots)) for w in why]


def mail_read(a):
    from mycenter.sources import feed, mail, mailboxes
    cfg = config.user_config()
    m = cfg.get("mail") if isinstance(cfg.get("mail"), dict) else {}
    reads = {b.key for b in mailboxes.boxes()}
    boxes = []
    for kind in sorted(mailboxes.KINDS):
        v = cfg.get(kind)
        for c in v if isinstance(v, list) else [v] if isinstance(v, dict) else []:
            if isinstance(c, dict):
                key = mail._BOX_KEY[kind](c)
                boxes.append({"kind": kind, "user": c.get("user"), "read_mail": c.get("read_mail", True) is not False,
                              "enabled": c.get("enabled", True) is not False, "read_now": key in reads})
    vs = _mail_verdicts(cfg)
    st = feed.status(a.get("since")).get("mail") or {}
    return {"version": confgate.version(cfg), "on": cfg.get("mail") is not None and bool(reads), "mailboxes": boxes,
            "my_names": {"set": m.get("my_names"), "asked_from_the_mailboxes": sorted({n for w, _ in vs for n in w.get("my_names") or []})},
            "robots": {"in_use": m.get("robot_patterns") or mail.DEFAULT_ROBOTS, "own_list": bool(m.get("robot_patterns")), "built_in": mail.DEFAULT_ROBOTS},
            "unread_limit": m.get("unread_limit", 100), "interval": m.get("interval", 90),
            "last_read": {v: sum(1 for _, x in vs if x == v) for v in ("me", "robot", "other")},
            "status": {k: st.get(k) for k in ("enabled", "errors", "polled", "fresh") if k in st}}


def mail_preview(a):
    patch = _mail_patch(a)
    draft, problems = confgate.drafted(patch)
    before, after = _mail_verdicts(config.user_config()), dict((w["id"], v) for w, v in _mail_verdicts(draft))
    moves = [{"subject": w["subject"], "from": w["from"], "before": v, "after": after.get(w["id"])} for w, v in before if after.get(w["id"]) != v]
    off = (patch.get("mail", 0) is None) or any(isinstance(patch.get(k), (dict, list)) for k in ("exchange", "gmail"))
    return {"patch": patch, "problems": [p for p in problems if p["path"].startswith(("mail", "exchange", "gmail"))],
            **_mail_check(a, draft),
            "radar": {"come": [x for x in moves if x["after"] == "me"], "leave": [x for x in moves if x["before"] == "me"]},
            **({"note": "a mailbox or mail itself switched: its mail comes or goes at the next read"} if off else {})}


def mail_apply(a):
    from . import configure
    patch = _mail_patch({k: v for k, v in a.items() if k not in ("base_version", "why")})
    if not patch:
        return {"note": "nothing changes", "version": confgate.version()}
    r = configure.do_patch(patch, a["why"], base=a["base_version"])
    return {"id": r.get("id"), "version": r.get("version"), "saved_at": r["saved_at"], "patch": patch, **_mail_check(a, config.user_config()),
            "next": "mail_read with since=saved_at: status.fresh true once mail was read with this change"}


# ---------------------------------------------------------------- calendar

def _icals():
    v = config.user_config().get("ical")
    return [c for c in (v if isinstance(v, list) else [v] if isinstance(v, dict) else []) if isinstance(c, dict)]


def _cal_patch(a):
    cfg = config.user_config()
    if not a:
        raise confgate.Refused("nothing to change: give on, or a field")
    if a.get("on") is False:
        if len(a) > 1:
            raise confgate.Refused("on false takes no other field")
        return {"calendar": None}
    p, cp = {}, {k: a[k] for k in ("workday", "remind_minutes", "interval", "join_patterns") if k in a}
    wd = cp.get("workday")
    if wd is not None and not (len(wd) == 2 and all(re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", x) for x in wd) and wd[0] < wd[1]):
        raise confgate.Refused("workday is [start, end] as HH:MM, the start before the end, e.g. [\"09:00\", \"18:00\"]")
    if cp or a.get("on") is True and cfg.get("calendar") is None:
        p["calendar"] = cp
    cals = _icals()
    if a.get("ical_remove"):
        hit = [c for c in cals if (c.get("name") or "").strip().lower() == a["ical_remove"].strip().lower()]
        if len(hit) != 1:
            raise confgate.Refused(f"no single iCal calendar named {a['ical_remove']!r} (calendar_read names them)")
        cals = [c for c in cals if c is not hit[0]]
    if a.get("ical_add"):
        x = a["ical_add"]
        if any(c.get("url") == x["url_ref"] for c in cals):
            raise confgate.Refused("that calendar is there already")
        cals = cals + [{"url": x["url_ref"], **{k: x[k] for k in ("name", "email") if x.get(k)}}]
    if a.get("ical_add") or a.get("ical_remove"):
        p["ical"] = cals or None
    return p


def calendar_read(a):
    from mycenter.services import exchange, ical
    from mycenter.sources import feed, meetings
    cfg = config.user_config()
    c = cfg.get("calendar") if isinstance(cfg.get("calendar"), dict) else {}
    with meetings._lock:
        got = {k: len(v or []) for k, v in meetings._state.get("by_src", {}).items()}
    cals = ([{"kind": "exchange", "meetings": got.get("exchange")}] if exchange.enabled() else [])
    for x in _icals():
        u = x.get("url") or ""
        cals.append({"kind": "ical", "name": x.get("name"), "url_ref": u if re.search(REF, u) else "an address kept in config.json: offer to move it to keychain:NAME",
                     "email": x.get("email"), "meetings": got.get(ical.source_key(x))})
    st = feed.status(a.get("since")).get("calendar") or {}
    return {"version": confgate.version(cfg), "on": meetings.enabled(), "calendars": cals,
            "workday": c.get("workday") or ["09:00", "18:00"], "remind_minutes": c.get("remind_minutes", 10), "interval": c.get("interval"),
            "join_patterns": {"in_use": c.get("join_patterns") or meetings.DEFAULT_JOIN, "own": bool(c.get("join_patterns"))},
            "status": {k: st.get(k) for k in ("enabled", "errors", "polled", "fresh") if k in st}}


def calendar_preview(a):
    from mycenter.services import connections
    from . import preview
    patch = _cal_patch(a)
    _, problems = confgate.drafted(patch)
    out = {"patch": patch, "problems": [p for p in problems if p["path"].startswith(("calendar", "ical"))], "board": preview.board_diff(patch)}
    if a.get("ical_add"):  # the new calendar, read before it is written
        x = a["ical_add"]
        out["check"] = connections.ical.test({"url": x["url_ref"], **{k: x[k] for k in ("name", "email") if x.get(k)}})
    return out


def calendar_apply(a):
    from . import configure
    patch = _cal_patch({k: v for k, v in a.items() if k not in ("base_version", "why")})
    if not patch:
        return {"note": "nothing changes", "version": confgate.version()}
    r = configure.do_patch(patch, a["why"], base=a["base_version"])
    return {"id": r.get("id"), "version": r.get("version"), "saved_at": r["saved_at"], "patch": patch,
            "next": "calendar_read with since=saved_at: status.fresh true once the calendars were read with this change"}


# ---------------------------------------------------------------- Radar

def _radar_patch(a):
    from mycenter.rules import attention
    if not a:
        raise confgate.Refused("nothing to change: give a field")
    rp = {k: a[k] for k in ("days", "hide_done", "check", "model", "recaps", "suggest") if k in a}
    if "place" in a:
        rp["place"] = {k: ("off" if v == "off" else None) for k, v in a["place"].items()}  # on the strip: the key goes
    p = {"radar": rp} if rp else {}
    if a.get("rule_add") or a.get("rule_remove"):
        rules = list(attention.rules())
        rm = a.get("rule_remove")
        if rm:
            i = rm["index"]
            if i >= len(rules) or attention.fingerprint(rules[i]) != attention.fingerprint(rm["is"]):  # its note aside
                raise confgate.Refused(f"rule {i} is not the one given: read the rules again (radar_read)")
            rules.pop(i)
        if a.get("rule_add"):
            rules = [a["rule_add"]] + rules
        p["attention"] = {"rules": rules}
    return p


def radar_read(a):
    from mycenter.board import radar, suggest
    from mycenter.rules import attention
    cfg = config.get()
    r = cfg.get("radar") or {}
    days, hide_done, off = radar.settings(cfg)
    hits = {**(suggest._load().get("hits") or {}), **attention.HITS}
    return {"version": confgate.version(), "days": days, "hide_done": hide_done,
            "place": {x: "off" if x in off else "top" for x in radar.ACTIONS},
            "check": r.get("check", True) is not False and bool(r.get("model", "haiku")), "model": r.get("model", "haiku"),
            "recaps": r.get("recaps", True) is not False, "suggest": r.get("suggest", True) is not False,
            "rules": [{"index": i, "rule": x, "last_decided": hits.get(attention.fingerprint(x))} for i, x in enumerate(attention.rules())]}


def radar_preview(a):
    from . import preview
    patch = _radar_patch(a)
    _, problems = confgate.drafted(patch)
    d = preview.board_diff(patch)
    return {"patch": patch, "problems": [p for p in problems if p["path"].startswith(("radar", "attention"))], "radar": d.get("radar"),
            "needs_read": d.get("needs_read")}


def radar_apply(a):
    from . import configure
    patch = _radar_patch({k: v for k, v in a.items() if k not in ("base_version", "why")})
    r = configure.do_patch(patch, a["why"], base=a["base_version"])
    return {"id": r.get("id"), "version": r.get("version"), "patch": patch}


# ---------------------------------------------------------------- sessions

def _sessions_patch(a):
    if not a:
        raise confgate.Refused("nothing to change: give a field")
    p = {k: a[k] for k in ("open_in", "tab_color", "auto_colors_exclude") if k in a}
    ns = {k: a[k] for k in ("model", "effort", "permission_mode") if k in a}
    if ns:
        p["new_session"] = ns
    cx = {k: a["codex_" + k] for k in ("model", "effort", "permissions") if "codex_" + k in a}  # AG-1 (#438)
    if cx:
        p["codex"] = {"new_session": cx}
    return p


def _flags(ns):
    return " ".join(f"--{f} {ns[k]}" for k, f in (("model", "model"), ("effort", "effort"), ("permission_mode", "permission-mode")) if ns.get(k)) or "(none: Claude Code's own settings)"


def sessions_read(a):
    from . import configure
    cfg = config.get()
    ns = cfg.get("new_session") or {}
    return {"version": confgate.version(), "new_session": {k: ns.get(k) for k in ("model", "effort", "permission_mode")}, "flags": _flags(ns),
            "codex_new_session": {k: ((cfg.get("codex") or {}).get("new_session") or {}).get(k) for k in ("model", "effort", "permissions")},
            "open_in": cfg.get("open_in") or "iterm", "this_machine_has": configure.sessions_info()["open_in"],
            "tab_color": cfg.get("tab_color", True) is not False, "auto_colors_exclude": cfg.get("auto_colors_exclude") or [],
            "offered": {"models": cfg["models"], "efforts": cfg["efforts"], "permission_modes": [m for m in cfg["permission_modes"] if m not in NEVER_MODES]}}


def sessions_preview(a):
    from . import configure
    patch = _sessions_patch(a)
    draft, problems = confgate.drafted(patch)
    where = draft.get("open_in") or "iterm"
    has = configure.sessions_info()["open_in"]
    out = {"patch": patch, "problems": problems, "flags": _flags(draft.get("new_session") or {}), "opens_in": where}
    if not has.get(where):
        out["warning"] = f"this machine has no {where}: new sessions could not open there"
    return out


def sessions_apply(a):
    from . import configure
    patch = _sessions_patch({k: v for k, v in a.items() if k not in ("base_version", "why")})
    r = configure.do_patch(patch, a["why"], base=a["base_version"])
    return {"id": r.get("id"), "version": r.get("version"), "patch": patch, "note": "new sessions start so; running ones keep theirs"}


# ---------------------------------------------------------------- workspace

def _workspace_patch(a):
    if not a:
        raise confgate.Refused("nothing to change: give a field")
    cfg = config.get()
    p = {}
    if "roots_add" in a or "roots_remove" in a:
        roots = list(cfg.get("roots") or [])
        gone = [r for r in a.get("roots_remove") or [] if r not in roots]
        if gone:
            raise confgate.Refused(f"not among the folders offered: {', '.join(gone)} (workspace_read lists them)")
        roots = [r for r in roots if r not in (a.get("roots_remove") or [])]
        roots += [r for r in a.get("roots_add") or [] if r not in roots]
        if not roots:
            raise confgate.Refused("no folder would be offered: keep one")
        p["roots"] = roots
    if "prefix_dirs" in a:
        bad = [k for k in a["prefix_dirs"] if not re.match(PREFIX, k)]
        if bad:
            raise confgate.Refused(f"not a key prefix: {', '.join(bad)}")
        p["dir_by_prefix"] = a["prefix_dirs"]
    if "key_prefixes" in a:
        p["key_prefixes"] = a["key_prefixes"]
    if "hints" in a and len(set(a["hints"])) != len(a["hints"]):
        raise confgate.Refused("a hint is given twice")
    ws = {k: a[k] for k in ("mode", "worktree_root", "housekeeping_days", "branch", "hints", "fetch") if k in a}
    if ws:
        p["workspace"] = ws
    return p


def _folder(path):
    p = os.path.expanduser(path)
    if not os.path.isdir(p):
        return {"exists": False}
    try:
        n = sum(1 for d in os.listdir(p) if os.path.isdir(os.path.join(p, d, ".git")))
    except OSError:
        n = None
    return {"exists": True, "git_repository": os.path.exists(os.path.join(p, ".git")), "repositories_inside": n}


def workspace_read(a):
    from . import configure
    from mycenter.sessions import workspace
    cfg = config.get()
    ws = workspace.settings()
    info = configure.workspace_info()
    return {"version": confgate.version(), "roots": info["roots"], "prefix_dirs": info["remembered"], "key_prefixes": cfg.get("key_prefixes") or [],
            "places": {k: ws.get(k) for k in ("mode", "worktree_root", "housekeeping_days", "branch", "hints", "fetch")}}


def workspace_preview(a):
    patch = _workspace_patch(a)
    _, problems = confgate.drafted(patch)
    named = list(a.get("roots_add") or []) + [d for d in (a.get("prefix_dirs") or {}).values() if d] + ([a["worktree_root"]] if a.get("worktree_root") else [])
    out = {"patch": patch, "problems": problems, "folders": {d: _folder(d) for d in named}}
    missing = [d for d, f in out["folders"].items() if not f["exists"] and d != a.get("worktree_root")]
    if missing:
        out["warning"] = f"no such folder: {', '.join(missing)}"
    return out


def workspace_apply(a):
    from . import configure
    patch = _workspace_patch({k: v for k, v in a.items() if k not in ("base_version", "why")})
    r = configure.do_patch(patch, a["why"], base=a["base_version"])
    return {"id": r.get("id"), "version": r.get("version"), "patch": patch, "note": "places already made stay where they are"}


# ---------------------------------------------------------------- Bitbucket

def _bb_conn_patch(a):
    m = {"url": "url", "user": "user", "password_ref": "password", "token_ref": "token"}
    return {m[k]: a[k].rstrip("/") if k == "url" else a[k] for k in m if k in a}


def _bb_patch(a):
    """The merge patch of Bitbucket fields: the connection's, and on (prs.bitbucket false or not)."""
    conn, p = _bb_conn_patch(a), {}
    if conn:
        p["bitbucket"] = conn
    prs = config.user_config().get("prs")
    if a.get("on") is False:
        p["prs"] = {"bitbucket": False}
    elif a.get("on") is True and not (isinstance(prs, dict) and prs.get("bitbucket") is not False):
        p["prs"] = {"bitbucket": None}  # null: on (and the prs section made when there was none)
    if not a:
        raise confgate.Refused("nothing to change: give on, or a field")
    return p


def _bb_found(conf):
    """The connection's check and how many open PRs are mine and wait for my review: a login that fails says so."""
    from mycenter.services import connections
    r = connections.bitbucket.test(conf)
    if not r.get("ok"):
        return {"connection": r}
    out = {"connection": r}
    try:
        for role, k in (("AUTHOR", "mine"), ("REVIEWER", "reviews")):
            out[k] = connections.bitbucket.open_prs(conf, role)
    except Exception as e:
        out["login"] = {"ok": False, "detail": config.err_text(e)[:300]}
    return out


def bb_read(a):
    from mycenter.sources import feed, prs as prsmod
    cfg = config.user_config()
    bb, prs = cfg.get("bitbucket") if isinstance(cfg.get("bitbucket"), dict) else None, cfg.get("prs")
    st = feed.status(a.get("since")).get("prs") or {}
    pw, tok = (bb or {}).get("password"), (bb or {}).get("token")
    ref = lambda v: v if isinstance(v, str) and re.search(REF, v) else ("a value kept in config.json: offer to move it to keychain:NAME" if v else None)
    return {"version": confgate.version(cfg),
            "connection": {"url": (bb or {}).get("url"), "user": (bb or {}).get("user"), "password_ref": ref(pw), "token_ref": ref(tok)} if bb else None,
            "on": bool(bb and bb.get("url") and prsmod.enabled() and not (isinstance(prs, dict) and prs.get("bitbucket") is False)),
            "prs_section": "absent" if "prs" not in cfg else "off" if prs in (None, False) else "on",
            "status": {k: st.get(k) for k in ("enabled", "errors", "polled", "fresh") if k in st}}


def bb_preview(a):
    from . import preview
    patch = _bb_patch(a)
    out = {"patch": patch, "board": preview.board_diff(patch) if patch else {"note": "nothing changes"}}
    if "bitbucket" in patch:  # the new connection, checked before it is written
        conf = {**(config.user_config().get("bitbucket") or {}), **patch["bitbucket"]}
        out["check"] = _bb_found(conf)  # a reference is read where the request is made (config.auth_header)
    return out


def bb_apply(a):
    from . import configure
    patch = _bb_patch({k: v for k, v in a.items() if k not in ("base_version", "why")})
    if not patch:
        return {"note": "nothing changes: Bitbucket PRs are on already", "version": confgate.version()}
    r = configure.do_patch(patch, a["why"], base=a["base_version"])
    return {"id": r.get("id"), "version": r.get("version"), "saved_at": r["saved_at"], "patch": patch,
            "next": "bitbucket_prs_read with since=saved_at: status.fresh true once the PRs were read with this change"}


def bb_test(a):
    from mycenter.services import connections
    conf = connections.bitbucket.conf()
    return _bb_found(conf) if conf else {"connection": {"ok": False, "detail": "no Bitbucket in the config: bitbucket_prs_apply with url, user and password_ref"}}


def call(name, args):
    """A tool call: its answer (a dict), or {error} for arguments the schema refuses, a refusal or a conflict."""
    from . import configure
    t = next((x for x in tools() if x["name"] == name), None)
    if not t:
        return {"error": f"unknown tool {name!r}"}
    bad = check(t["inputSchema"], args)
    if bad:
        return {"error": "; ".join(bad)}
    try:
        if name == "github_prs_read":
            return read(args)
        if name == "github_prs_preview":
            return preview_(args)
        if name == "github_prs_apply":
            return apply(args)
        if name == "github_prs_test":
            return test(args)
        if name.startswith("bitbucket_prs_"):
            return {"read": bb_read, "preview": bb_preview, "apply": bb_apply, "test": bb_test}[name[len("bitbucket_prs_"):]](args)
        if name == "lists_read":
            return lists_read(args)
        if name == "list_choices":
            from mycenter.sources import choices
            return choices.choices(args.get("source"))
        if name == "list_preview":
            return list_preview(args)
        if name == "list_apply":
            return list_apply(args)
        if name == "tasks_read":
            return tasks_read(args)
        if name == "task_group_preview":
            return group_preview(args)
        if name == "task_group_apply":
            return group_apply(args)
        if name == "mail_read":
            return mail_read(args)
        if name == "mail_preview":
            return mail_preview(args)
        if name == "mail_apply":
            return mail_apply(args)
        if name == "calendar_read":
            return calendar_read(args)
        if name == "calendar_preview":
            return calendar_preview(args)
        if name == "calendar_apply":
            return calendar_apply(args)
        if name == "radar_read":
            return radar_read(args)
        if name == "radar_preview":
            return radar_preview(args)
        if name == "radar_apply":
            return radar_apply(args)
        if name == "sessions_read":
            return sessions_read(args)
        if name == "sessions_preview":
            return sessions_preview(args)
        if name == "sessions_apply":
            return sessions_apply(args)
        if name == "workspace_read":
            return workspace_read(args)
        if name == "workspace_preview":
            return workspace_preview(args)
        if name == "workspace_apply":
            return workspace_apply(args)
        if name == "source_test":
            return configure.do_test(args["kind"], args.get("instance"))
        if name == "board_explain":
            return configure.do_explain(args["source"], args["text"])
        if name == "config_undo":
            return configure.do_undo(args["change_id"])
    except (confgate.Refused, confgate.Conflict, config.Unreadable) as e:
        return {"error": str(e)}
    return {"error": f"unknown tool {name!r}"}


def text(name, args):
    """The answer as the tool gives it to the session: JSON, secrets hidden."""
    return json.dumps(confgate.scrub(call(name, args)), ensure_ascii=False, indent=1)
