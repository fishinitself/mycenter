---
name: onboard
description: First setup of the MY CENTER board. Finds what this computer and past Claude sessions show (repositories, issue trackers, code review, CI, tools), then walks the user through the board from the most important part on - language and where sessions run, where tasks live (Jira, GitHub, Linear), code review (Bitbucket, GitHub), messages (Slack, mail), calendar, CI (TeamCity) and watch lists - connecting and checking each source. Use when the board has no sources yet or the user asks to set the board up from scratch.
argument-hint: "[anything to start with]"
allowed-tools: Bash(python3 ${CLAUDE_PLUGIN_ROOT}/bin/mcconfig.py *), Bash(gh auth status*), Read(/${CLAUDE_PLUGIN_ROOT}/**)
---

# First setup of the MY CENTER board

The user's words: $ARGUMENTS

First read `${CLAUDE_PLUGIN_ROOT}/skills/configure/SKILL.md`. All of it holds here: the tool, its rules, "How to talk", "The usual way" and "Connecting a source". This file adds only what to set up and in which order.

For the keys of each part, ask the reference: `mcconfig.py schema <section>`, only for the part you are on. Do not read the README or the code for them.

## What is different in a first setup

The user may know nothing about the board yet.

- **Explain, then ask.** Each step opens with a line on what this part of the board does ("Tasks: the issues assigned to you, to start a session from"); a source with what the user gets from connecting it and what it needs from them (a login, a token). Each question says what the setting changes for the user, then gives the choices with the proposed one first.
- **One step per message:** a short message (what this part does, what you found) and one dialog of at most four questions. Everything has a default, so the recommended option, "Not now", or ticking nothing in a `multiSelect` question is always an answer.
- **Most important first.** The steps go from what makes the board useful at once to what is nice to have. The user may stop after any step; what is set up works.
- **No question about which questions to ask** ("What else to set up? Lists / Theme / Model"). Ask the questions themselves, each with its own answers.
- **Apply as you go.** One `patch` per step with all of that step's answers (a source's check in the same call), so the user can watch the board change. Add a source only after the user agreed to it.
- **Offer every kind the board supports**, not only what was found. Past sessions rarely show Slack, Linear, mail or a calendar, so each is still worth one line.

## 0. Look before asking

Run `mcconfig.py overview`: the board's status, its config and what `discover` found, in one call. If the config already has sources, this is not a first setup: say what is there and offer only the missing parts. GitHub does not count: it is on by default through `gh` (`discover` shows it as configured on an empty board).

`discover` gives:
- **repositories**, where they live and how many sessions ran in each, and their parent directories;
- **issue key prefixes** seen in sessions;
- **hosts seen in links**: Jira (a Service Desk is a Jira too), Bitbucket, TeamCity, and GitHub organizations;
- **tools**: `gh` and the account it is logged in as, the `teamcity` CLI, tmux, iTerm, the Claude app.

## The first message

Before step 1, in the same message, say in a few lines:
- **what the board is**: one page, at the board's address, in two columns: **Claude sessions** on the left, and the **Radar** on the right, with what waits for them (questions in their trackers, PRs to review, mail, meetings) as tiles and everything else they watch under pills;
- **what happens now**: you go through it part by part, most important first (how they work, tasks, code review, messages, calendar, CI), one short question at a time, about 5–10 minutes; they can stop after any part, and what is set up already works;
- **nothing is final**: a skipped part can be added later and any answer changed, in ⚙ Settings or by asking Claude ("✦ Set up with Claude" there, or `/mycenter:configure`); every change can be undone;
- **safety**: passwords and tokens never go into the chat or the config file; the user stores each one in the system keychain with one command, and the board only reads it;
- **how to answer**: mostly by picking an option; typing their own answer is always possible;
- **what you found** on this computer, in two or three lines (where their repositories are, which trackers and services past sessions used, which tools are installed).

Then step 1. For example:

> **Let's set up MY CENTER.** It's one page (http://127.0.0.1:7777): your Claude sessions on the left, and the Radar on
> the right with what waits for you: questions in your trackers, PRs to review, mail and meetings.
>
> We'll go part by part, most important first: how you work, tasks, code review, messages, calendar, CI. Each step is
> one short question, about 5–10 minutes in all, and you can stop after any step. Nothing is final: anything you
> skip or want to change later is in ⚙ Settings, or just ask Claude ("✦ Set up with Claude" there), and every change
> can be undone. Passwords never go into the chat: you store each one in the keychain with one command. You'll mostly
> pick from options; you can always type your own answer instead.
>
> **What I found:** your repositories are mostly in `~/code`; past sessions used Jira at jira.example.com and GitHub;
> iTerm and `gh` are installed.
>
> **Step 1 of 7: how you work.** This decides how the board looks and where it starts new Claude sessions for you.

and then one dialog with four questions:

1. **Language.** "The board's buttons and texts, and the prompts it types into sessions, are in this language. Which
   one?" — English (Recommended) · Русский · Bahasa Indonesia · Ελληνικά.
2. **Sessions.** "When you start or reopen a session from the board, it opens a new tab or window for it. Where?" —
   iTerm (Recommended): "a new iTerm tab" · tmux: "a new window in your tmux session" · Claude app.
3. **Folders.** "New session offers these folders and the projects in them. Which ones?" (`multiSelect`) — `~/code`
   (Recommended): "12 repositories, most of your sessions" · `~/src`: "3 repositories".
4. **Issue sessions.** "A session for an issue can work in its own copy of the repository, so your main clone and
   other sessions are not disturbed. Which way?" — Own worktree in ~/worktrees (Recommended) · The main clone.

Without a dialog tool, the same as a numbered list, each with its explanation and the proposal in bold, ending with
"answer each, or "yes" to take all the proposals in bold".

## 1. Language and how you work

Needs no source. After this step the board already shows the sessions and the archive the way the user works. The keys: `schema language`, `schema open_in`, `schema roots`, `schema workspace`.

- **Language**: if the user's words are in one of the four, propose it; with no words, ask in English and list them. From here on, talk to the user in that language.
- **Where sessions open**: iTerm if it is installed, else Terminal; tmux or the Claude app only if the user works there. Ask only when more than one fits.
- **Directories for new sessions**: the parent directories of the found repositories, the busiest first. Drop a directory that lies inside another one already proposed. No repositories found: ask, default `~`.
- **A task's own worktree**: by default a session for an issue gets its own git worktree under `~/worktrees`. Propose it, and the other choice: work in the main clone. Ask where worktrees should live only if the user wants them.

## 2. Where your tasks live

The issue trackers. Each gives the Tasks window a group of the user's issues, and its news a list on the board. Connect each as the configure skill's "Connecting a source" says (`schema jira`, `schema linear`).

- **Jira** (Server/Data Center or Cloud), one entry per instance (a Service Desk counts). Ask which of the found instances are the user's, and the login:
  - Server/Data Center: the login name, and a personal access token (Profile → Personal Access Tokens) or the password;
  - Cloud (`*.atlassian.net`): the account's e-mail, and an API token made with **Create API token** (not one with scopes).
- **GitHub issues**: needs only `gh` logged in (`gh auth status`). Nothing to store.
- **GitHub Projects**: ask whether the user plans work in GitHub Projects (boards with Status columns and iterations). If so, reading them needs one more scope of gh's token: `! gh auth refresh -s read:project` (it shows a code to confirm on github.com/login/device). Then their projects and views are among the prepared criteria below, and a project with iterations gives a Tasks group of its current iteration, like a Jira sprint.
- **Linear**: a personal API key (Linear → Settings → Security & access → Personal API keys; read access is enough).

Then switch on what they feed:
- **Task picker** (`schema picker`): one group "my open issues" per tracker. Offer a sprint group when the user works in sprints: a Jira board's active sprint, a Linear team's cycle, a GitHub project's current iteration. What the user already set up in the trackers makes groups without a query: offer the items of `mcconfig.py choices` ("Prepared criteria" below) that have a `group`.
- **Jira news**: switch on the `questions` section (`schema questions`); the board stores it as the "Jira" list (the reply's `changes` show it): questions to the user wait in the tiles of the Radar, the rest goes under a pill. Later changes go to that list.
- **GitHub issues**: the `issues` section, stored as the "GitHub" list the same way.
- Linear's inbox shows as soon as Linear is connected.
- **Issue keys** (`schema key_prefixes`): leave them empty. The board then takes the project keys of the connected Jira instances. Set them only when the user's keys live elsewhere, and then list every prefix: the list replaces the Jira keys.

## 3. Where your code is reviewed

- **GitHub**: through `gh`, as in step 2. Nothing to store.
- **Bitbucket** (Server/Data Center): the login and a personal access token (Profile → Manage account → HTTP access tokens; read is enough). `schema bitbucket`.
- Other hosts (GitLab, Gerrit, Azure DevOps) are not supported. Say so if the user names one.

Then switch on PRs (`schema prs`). The user's own PRs show what each still needs, and review requests wait under a pill.

## 4. Messages

- **Slack** (`schema slack`): the user makes a small app in their own workspace (api.slack.com/apps → Create New App → From scratch), adds the read-only user token scopes `search:read`, `im:read`, `im:history`, `mpim:read`, `mpim:history`, `channels:history`, `groups:history` and `users:read`, installs it, and copies the User OAuth Token (`xoxp-…`). Direct messages, mentions and answered threads then show on the board.
- **Mail**, read-only; the board never marks mail read.
  - Exchange (Exchange Web Services, `schema exchange`): the EWS address (usually `https://<mail host>/EWS/Exchange.asmx`), the login and password, and the Outlook on the web address for "open in Outlook".
  - Gmail over IMAP (`schema gmail`): the address and a Google app password (Google Account → Security → App passwords), not the account password.
  - Then switch mail on (`schema mail`). The board is no mail client: an unread mail a person wrote to the user comes to the Radar, and robots' mail only makes PRs and issues be read sooner. A mailbox that is not for work (a personal Gmail): offer `read_mail: false` on it.

## 5. Calendar

- Exchange, if connected in step 4, needs nothing more.
- A calendar by its iCal address (`schema ical`). The address is a secret too, so the user stores it in the keychain. Say exactly which address: for Google Calendar it is **not** the address of the calendar's page in the browser, but ⚙ Settings → the calendar on the left → "Integrate calendar" → **"Secret address in iCal format"**, which looks like `https://calendar.google.com/calendar/ical/…/private-…/basic.ics`. Outlook.com: Calendar settings → Shared calendars → Publish a calendar → the ICS link. If the check says it is the calendar's page, not its iCal feed, the user stored the wrong one.
- Then switch the calendar on (`schema calendar`). Ask for working hours only if the user's day is not 09:00–18:00.

## 6. CI

- **TeamCity**, through the `teamcity` CLI (`schema teamcity`). The user logs in once with `! teamcity auth login -s <url>`, so nothing goes in the config but the address. Without the CLI, say where to get it and skip.

## 7. Nice to have

One dialog of concrete questions, each with its own answers. Skipping a question leaves its default. Then finish.
- **Watch lists** (`schema lists`): what to keep an eye on beyond what involves the user. A `multiSelect` question with the prepared criteria themselves ("Prepared criteria" below: the filters, folders, labels, views by name), the most likely first, "tick none to skip". Watching something not offered: the user types it, and you write the query, or they use the list's "Claude writes the queries" field in ⚙ Settings → Lists.
- **Theme** (`schema theme`): a pick of one, the current one first, each option a theme with a few words of what it looks like, for example: Aurora: "night violet sky with glows and stars"; Dawn: "warm cream with pastel glows"; Comic: "pop-art yellow, ink outlines, hard shadows"; Cyber: "90s neon terminal, CRT grid". Name the others (Arena: a shooter HUD; Poster: an early-Soviet print; plain light, dark, system) in the question, and say that ⚙ Settings → General shows them all as previews.
- **New sessions' model** (`schema new_session`): a pick of one: "As in Claude Code (Recommended)", then the models the board offers, each with a few words (the most capable; balanced; the fastest and cheapest).

## Prepared criteria

The user has usually already said what matters to them, in their sources: Jira filters and boards, GitHub repositories, projects and their views, Slack channels, Linear saved views, projects and teams. Reuse them instead of asking for a query.

- Run `mcconfig.py choices` once the sources are connected (or `choices <source>` right after connecting one). Each item has `source`, `kind` (filter, board, repository, project, channel, view, team), `name`, `detail` (a filter's query, a board's type and project, a repository's description), `match` (what a list holds) and, where it can be one, `group` (a Tasks group).
- Linear's saved views are the best of all: the list follows the view as the user changes it in Linear. Offer them first among Linear's items.
- Offer them in `multiSelect` questions, one per source and purpose ("Your Jira filters: which should be lists on the board? Tick none to skip."), each option an item's name with its `detail` in plain words as the description; up to four options, the most likely first, the rest named in the question text so the user can type them.
- A picked item becomes a list named like it, with its `match`, or a Tasks group (its `group`).
- Something the user names that is not offered still works by hand: a Jira filter as `filter = <id or "name">`, a channel as `in:#name`, a repository as `repo:owner/name is:open`.
- `errors` say which source had nothing to offer. Mention one only when it matters: Slack without the `channels:read` and `groups:read` scopes cannot list channels (the user can add them and reinstall the app, or type channel names); GitHub projects need `! gh auth refresh -s read:project`.

## 8. Finish

- Run `status` after a minute: every part that is on should show a recent poll and no errors.
- Tell the user in two or three lines what is connected and what was left out. Mention:
  - ⚙ Settings shows all of it;
  - "✦ Set up with Claude" there changes anything later;
  - every change is in the history and can be undone.
