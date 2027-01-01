# MY CENTER: notes for working on the code

A local board of coding agents' sessions (Claude Code and Codex, AG-0), and of everything else that waits for the user: PRs, issues and their news (Jira, GitHub, Linear), Slack, mail, the calendar and the user's own lists. It is one Python server and one HTML page, and it ships as a plugin for Claude Code and for Codex.
- Read `docs/architecture.md` before larger changes.
- `README.md` is the short front page; `docs/guide.md` is the user's guide; `docs/configuration.md` is the reference for config keys (its table); `docs/ROADMAP.md` is what comes next and in which order (the work items are Issues).

## Ground rules

- **Python standard library only, Python 3.9+.**
  - No pip packages at run time.
  - The page is `static/index.html` (markup), `static/css/board.css` and native ES modules in `static/js/` (entry `main.js`, ARCH-9..ARCH-19): no build step, no framework, no CDN. Fonts are bundled in `static/fonts`.
- **Nothing organization-specific in the code.** Hosts, project keys and logins come from the config.
- **Issue keys** (Jira-style `ABC-123`) never go into commit messages, PR titles, PR descriptions or branch names. The repository is meant to be public. In tests and examples use `ABC-1`.
- **The platform decides what it already knows.** Merge requirements come from GitHub and Bitbucket, not from board settings. The board's own rules are about attention: what to show, where, and what is urgent.
- **Secrets never pass through code you write or through Claude.**
  - The config takes `keychain:NAME` or `$NAME` references.
  - Claude reads and changes the config only through `bin/mcconfig.py` and the board's config tools (MCP-8); the plugin's guard hook enforces this.

## Workflow

- **One change, one branch, one git worktree** next to the main clone: `git worktree add -b <type>/<name> ../mycenter-<name> main`. The main clone stays on `main`, because the board the user runs is started from it.
- **Changes reach `main` only through a PR.** Never push to `main`. Ask the user before a push, before opening a PR, and before merging.
- **Before a PR, run all five:**

  ```
  python3 -m unittest discover -s tests       # server, state, hooks, config gateway, rules
  node tests/check_page.js                    # the page parses; every language has every text key; every Settings field is in the reference
  node tests/browser_smoke.mjs                # the page in headless Chrome: views, Settings tabs, themes, no JS errors
  ruff check .                                # bugs only: syntax, undefined names, unused imports
  mypy                                        # calls with arguments a function does not take, missing attributes (mypy.ini)
  ```

  A change to the configure or onboard skills or to the board's config tools: also `python3 bin/dialogues.py --runs 3`
  (a real Claude sets up a test board, never the user's, by the scenarios in `tests/dialogues/`; it asks a model and costs
  tokens, so it is not in the five). `--plugin DIR` runs the same on another checkout, to compare with it.

  The unit tests go in one file per package they check (`test_server`, `test_settings`, `test_services`,
  `test_sessions`, `test_rules`, `test_sources_*`, `test_board`), besides the rule and guard tests (`test_turn`,
  `test_fit`, `test_layers`, ...). A file that needs the temporary home imports `tests/home.py` before mycenter,
  and passes when run alone (`cd tests && python3 -m unittest test_rules`).

  CI also runs these five, and gitleaks over the new commits of each PR and push, and over the whole history weekly: a credential committed by mistake stays in the history even after it is removed, so it must be rotated, not just deleted.

- **See a change working on a test board, never on the user's own.**
  1. Copy the config, then start the test board in a separate command:

     ```
     install -m 600 ~/.mycenter/config.json <scratch>/home/config.json
     MYCENTER_HOME=<scratch>/home MYCENTER_PORT=7798 python3 server.py
     ```

  2. Point `bin/mcconfig.py --port 7798 --home <scratch>/home ...` at it.
  3. Do not act on the user's live sessions while testing: do not type into them, close them or focus them.
- **Every PR bumps the plugin's version** in `.claude-plugin/plugin.json` and `.codex-plugin/plugin.json` (one version, CX-11; a test checks) by one patch step (0.1.8 → 0.1.9), against the current `main`; on a conflict take `main`'s version plus one. Installed copies of the plugin update only when the version changes, and its start hook replaces a running server of an older version.

## How the code is organized

The architecture's rules are ARCH-1..ARCH-17 in `docs/rules.md`, "Architecture"; what follows is how to work by them.
Each rule here has a test that fails when the code breaks it. The rules of `docs/rules.md` are cited by the tests
that check them ("PR-5: …"); a rule without a test is listed in `tests/test_spec.py` with why, and `test_spec` fails on
a rule with neither. A feature is checked for every agent too: `tests/test_matrix.py` (AG-7) has a cell for each
session route, action and stage per agent, a test, an AG-0 exception or a gap; a new one without its cells fails. To break a rule, change the rule and its test in the same PR, after the user agrees; never work
around a test.

- **Layers (ARCH-1).** `mycenter/` is six packages and the `board` package above them. A module imports from its own package
  and from what its line allows; nothing imports the board or `server.py` (`tests/test_layers.py`, `MAY`):

  ```
  server.py   HTTP only               → anything
  board/      what the page does      → every package
  sources/    feeds: issues, PRs, mail, calendar, Slack, Linear, lists, tasks
                                      → rules, services, settings
  agents/     the agents (Claude, then Codex), one provider each
                                      → sessions, services, settings
  sessions/   Claude Code sessions, terminals, worktrees
                                      → services, settings
  rules/      decisions               → settings
  services/   connections to services → settings
  settings/   config, config gate, texts
  ```

- **A lower layer that needs something from a higher one gets it by registration** (ARCH-1), not by an import (an import
  inside a function counts too): feeds `feed.register`, the parts of the config `@confgate.check` and
  `@confgate.conversion` (`test_layers.ConfigChecks`).
- **`server.py` is HTTP only (ARCH-2):** it reads a request, calls the board or a module, and sends the answer. Logic goes in
  the board or below; a route answers with one call to the board (`test_layers.Server`).
- **The board is a package of modules, one per part of the page** (ARCH-3) (`mycenter/board/__init__.py` lists them):
  `base` (the index, a live session, colors, notes; imports no other board module), `views` (what the page shows),
  `asks` (work for a session: Ask Claude, new sessions for objects), `sessionops` (what the page does to a session),
  `repos` (clones, worktrees, directories), `power`, `watch` (the background threads), `configure` (the settings).
  A function has one name: modules call each other as `views.pr_view()`, the package re-exports nothing, and a test
  patches the module that owns the name (`test_layers.Layers`).
- **Every feature is for each agent (AG-0).** Before building one, answer: which agent does the work, which helper
  reads the text, what the page names (AG-5: `{A}`, `{C}`, `{H}`), what the docs say for each agent. A thing one agent
  cannot do is not offered for it (a capability, AG-3) and goes into AG-0's exceptions with its reason.
- **The board reaches sessions through `mycenter/agents`** (ARCH-5, AG-1..AG-4): `agents.live_sessions`, `agents.default()`
  / `agents.of(session)` and their `launch`, `send`, `in_app`, `wait_open`, `leave`, `capabilities`. Only the agents'
  providers and `sessions/` call Claude Code's own mechanics (`tests/test_agents.py`); the helper model is
  `connections.helper`.
- **Only `services/` calls a service (ARCH-4):** HTTP, IMAP, the `gh` and `teamcity` CLIs, `claude -p` (`tests/test_sources.py`,
  `OneClient`). No function only passes a call on to a connection: call the connection.
- **Objects are found through `sources/objects.py`:** issues of Jira, GitHub and Linear in one form, the PR searches
  (`tests/test_objects.py`).
- **Verdicts are made once, in `rules/turn.py` (ARCH-6):** whether a conversation waits for me, which column a PR goes in.
  Sources gather facts. A new source with conversations gets an adapter in `tests/test_conformance.py`, which runs
  the same scenarios on every source.
- **Where an object goes on the page is the server's decision too** (`turn.card_of`, `turn.needs_me`): every PR,
  mail and feed item comes with `card_of` (the live session whose card shows it) and `needs_me` (a tile). The page
  keeps only what is its own: what the user dismissed there, and drawing a list item as the mail it is.
- **Which sessions work on an object is decided once, in `sessions/fit.py`:** live first, then the most recent;
  a kind of object brings only its own tests (`fit.split`). Guarded by `test_fit.OnePlace`, which reads the code,
  not its text: no dict with "sid" and "live" outside `fit.py` (`ast`), and on the page `"/api/resume"` only in
  `openSession()`, a fork aside (a small scanner that skips comments and strings).
- **Interfaces are abstract base classes** (`abc.ABC`): a new service is a `Connection`, a mailbox a `Box`, an issue
  source an `IssueSource` (`test_sources.Interfaces`). `mypy` checks the calls.
- **Meaning is decided in the model, never in a view (ARCH-7):** a session's state in `stateOf`, an object's type,
  open word and actions in `objectOf` and the server's fields. A bug seen in one view is fixed in the model, every view
  moves onto it, and a check forbids working it out elsewhere.
- **What the board keeps has one owner (ARCH-8):** a data file is named by one module; `state.json` only through
  `actions.load_state` / `actions.update_state(fn)`; the hand-over records only through `sessions/assignments.py`
  (`test_layers.Data`).
- **The page is native ES modules (ARCH-9..ARCH-15):** `index.html` loads only `main.js`; a script imports exactly the
  names it uses from their owner (`import {a, b} from "./x.js";` at its top) and exports, in one `export {…};` at its
  end, only what another imports; nothing goes on `window`/`globalThis` (check_page says which import is missing or
  unused). A subject the page shares goes into a state module under `static/js/state/`: its state private, its API
  the default export, frozen; no DOM, words, network, storage or timers in it; it imports only its siblings; one place
  hands it the server's field; it gets a row in check_page's `MODULE`. Only `util.js` calls the network. The base
  (`cfg.js`, `page.js`, `commands.js`, `i18n.js`, `util.js`, `query.js`) imports no view; a view imports only views below it (order in
  check_page's `LAYERS`) and asks one above through `commands.js` (`UP.<verb>`, wired in `main.js`); no import cycle (ARCH-19). A browser
  test reaches the page's names through `tests/page_seam.mjs`.
- **A page script declares, `main.js` starts (ARCH-17):** start-up work goes into the script's `start<Name>()`, called by
  `main.js`; wiring the page (listeners, observers, timers, DOM reads) goes in a named `wire…()` its start calls, never
  at the top level; another script's variable changes only through its owner's setter.
- **Where new code goes:** a call to a service → `services/`; a decision → `rules/`; reading a source →
  `sources/`; Claude sessions and terminals → `sessions/`; a config key → `settings/` (see Conventions); a page
  endpoint → the board module of that part of the page plus one route in `server.py`.

## Conventions

- **Interface texts live in the `I18N` dictionary of `static/js/i18n.js`**, in four languages: `ru`, `en`, `id`, `el`. Every key must be in all four; `check_page.js` fails otherwise. Server messages are in `mycenter/settings/i18n.py`.
- **A new config key needs five things:**
  - its default in `DEFAULTS` (`mycenter/settings/config.py`);
  - its entry in the reference, `mycenter/settings/reference.json`: the configure skill reads it (`mcconfig.py schema`)
    instead of the README and the code; `tests/test_reference.py` fails without it;
  - a row or a word in the "Configuration" table of `docs/configuration.md`;
  - a field in the Settings `SCHEMA` (`static/js/settings.js`), if the user sets it there;
  - for a new top-level key, `confgate.KNOWN` accepts it from `DEFAULTS`, so check `validate` does not flag it.
- **Write for the reader.**
  - Comments and docstrings say *why* or *what for*, in plain English.
  - Commit messages have a short summary line and a body that explains the change.
- **Keep changes small and focused.** A refactor goes in its own PR.
