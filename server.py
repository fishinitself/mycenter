#!/usr/bin/env python3
"""MY CENTER — local board of Claude Code sessions. http://127.0.0.1:7777"""
import json, os, re, secrets, signal, sys, threading, time, traceback, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# importing a source registers its feed (feed.register), and the order they register in is their order on the page
from mycenter.sources import builds, linear, lists, slack, teams  # noqa: F401
from mycenter import agents
from mycenter.sessions import actions, handoff, marks, ops
from mycenter.board import asks, base, boot, history, login, update, checks, configure, mcptools, power, repos, sessionops, summary, views, watch
from mycenter.sources import choices, feed, prs, querywriter, tasks
from mycenter.settings import confgate, config, i18n
from mycenter.services import issuekeys, usage
import mycenter.sources

mycenter.sources.load()  # every feed registers before the server lists or starts them (MCP-8a)

# When the server is started from a Claude Code session (a Bash tool call, a hook), it inherits the variables
# Claude Code gives its child processes. A terminal the board starts would pass them on, and Claude started there would
# take itself for a child session: no registry entry (not on the board) and no transcript.
for _k in [k for k in os.environ if k == "CLAUDECODE" or k.startswith(("CLAUDE_CODE_", "CLAUDE_PLUGIN_"))
           or k in ("CLAUDE_PID", "CLAUDE_EFFORT", "CLAUDE_TMPDIR", "CLAUDE_PROJECT_DIR", "CLAUDE_ENV_FILE")]:
    del os.environ[_k]

PORT = base.PORT
ROOT = os.path.dirname(os.path.abspath(__file__))


def _token():
    """CSRF token for POSTs; kept across restarts so an open page keeps working."""
    path = os.path.join(config.DATA, "token")
    try:
        with open(path, encoding="utf-8") as f:
            t = f.read().strip()
        if len(t) >= 32:
            return t
    except FileNotFoundError:
        pass
    t = secrets.token_hex(16)
    with config.private_open(path) as f:
        f.write(t)
    return t


def _version():
    try:
        with open(os.path.join(ROOT, ".claude-plugin", "plugin.json"), encoding="utf-8") as f:
            return json.load(f)["version"]
    except Exception:
        return None


TOKEN = _token()
VERSION = _version()


# ---- power off / on: close every session and open them all again later ------------------------------------
# state["power_off"] = {"ts", "sessions": [sid, ...] in tab order, "closing": [sid, ...] still to close,
#                       "procs": "wait"|"stop", "cut": {sid: what it was waiting on when closed}} (S-19a)


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        if not isinstance(body, (bytes, bytearray)):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True  # the page went away mid-request (reload, closed tab): nothing to answer, nothing to log

    def _host_ok(self):
        return self.headers.get("Host") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, {"error": "bad host"})
        u = urllib.parse.urlparse(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        try:
            if u.path == "/":
                with open(os.path.join(ROOT, "static", "index.html"), "rb") as f:
                    return self._send(200, f.read().replace(b"__TOKEN__", TOKEN.encode()), "text/html")
            if u.path == "/manifest.webmanifest":  # NOTE-3 (#682): the board can be installed as an app of the browser
                with open(os.path.join(ROOT, "static", "manifest.webmanifest"), "rb") as f:
                    return self._send(200, f.read(), "application/manifest+json")
            m = re.fullmatch(r"/(fonts|css|js|js/state|images)/([\w.-]+)", u.path)
            if m:  # local assets for the board and its themes (ASG-21: js/state, the page's ES modules of its state)
                folder, name = m[1], m[2]
                path = os.path.join(ROOT, "static", folder, name)
                types = {".woff2": "font/woff2", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                         ".jpg": "image/jpeg", ".png": "image/png"}
                if os.path.splitext(name)[1] not in types or not os.path.isfile(path):
                    return self._send(404, {"error": "not found"})
                with open(path, "rb") as f:
                    body = f.read()
                self.send_response(200)
                self.send_header("Content-Type", types[os.path.splitext(name)[1]])
                self.send_header("Content-Length", str(len(body)))
                # fonts and images never change under the same name; styles and scripts change with the board, so the browser asks again each load
                self.send_header("Cache-Control", "max-age=604800" if folder in ("fonts", "images") else "no-cache")
                self.end_headers()
                self.wfile.write(body)
                return
            if u.path == "/api/version":  # for the plugin's start hook: replace a server from an older plugin version
                return self._send(200, {"version": VERSION, "root": ROOT, "pid": os.getpid(), "home": config.DATA})  # a replacement keeps the home
            if u.path.startswith("/api/") and not boot.READY.is_set():
                return self._send(503, boot.indexing())
            if u.path == "/api/usage":  # CFG-16: what the board's own model calls cost
                return self._send(200, usage.summary())
            if u.path == "/api/state":
                watch._last_view["t"] = time.time()
                checks.page_lang(self.headers.get("X-Lang"))  # the model's words in the page's language (RAD-5)
                return self._send(200, views.poll(views.state()))  # #613: what the page draws
            if u.path == "/api/front":  # long poll: answers as soon as the front tab differs from the page's
                watch._last_view["t"] = time.time()
                return self._send(200, actions.wait_front(q.get("tty"), q.get("front") == "1"))
            if u.path == "/api/archive":
                return self._send(200, views.archive_view(q.get("q"), int(q.get("offset") or 0), min(500, int(q.get("limit") or 100))))
            if u.path == "/api/summary":  # SUM-1..SUM-5 (#561): a day or a week of work with the agents
                b = summary.bounds_of(q.get("b"))
                if not b:
                    return self._send(400, {"error": "b: 2..8 local midnights"})
                return self._send(200, summary.view(b, summary.cut_of(q.get("c"), b), q.get("t") != "0"))
            if u.path == "/api/tasks":
                return self._send(200, views.tasks_view(force=q.get("force") == "1"))
            if u.path == "/api/mail":
                return self._send(200, views.mail_view())
            if u.path == "/api/calendar":
                return self._send(200, views.calendar_view())
            if u.path == "/api/prs":
                return self._send(200, views.pr_view())
            if u.path == "/api/settings":
                return self._send(200, configure.settings_view())
            if u.path == "/api/ops":  # the steps of the page's slow session operations
                return self._send(200, ops.snapshot())
            if u.path == "/api/config":
                return self._send(200, {**config.public(), **configure.offered(), "key_routes": issuekeys.key_routes(), "feeds": feed.generic(),
                                        "setup_agent": agents.setup().name, "setup_why": agents.setup_why(),
                                        "agents_on": [a.name for a in agents.on_agents()]})  # CX-12: the page's {C}; #303 why not
            if u.path.startswith("/api/feed/"):  # a feed in the common item format
                fd = feed.get(u.path[len("/api/feed/"):])
                if fd and fd.generic:
                    return self._send(200, views.feed_out(fd.name, fd.snapshot()))
                return self._send(404, {"error": "not found"})
            if u.path == "/api/places":  # the places the board made (S-12)
                return self._send(200, repos.places_view())
            if u.path == "/api/projects":
                return self._send(200, actions.projects())
            if u.path == "/api/jira":
                return self._send(200, views.issue_view(q.get("key", "")))
            return self._send(404, {"error": "not found"})
        except i18n.UserError as ex:
            return self._send(400, {"error": ex.render(i18n.lang_of(self.headers.get("X-Lang")))})
        except Exception as ex:
            return self._send(500, {"error": str(ex)})

    def do_POST(self):
        if not self._host_ok() or self.headers.get("X-Token") != TOKEN:
            return self._send(403, {"error": i18n.text("forbidden", i18n.lang_of(self.headers.get("X-Lang")))})
        n = int(self.headers.get("Content-Length") or 0)
        try:
            b = json.loads(self.rfile.read(n) or b"{}")
            p = urllib.parse.urlparse(self.path).path
            if not boot.READY.is_set():
                return self._send(503, boot.indexing())
            ops.begin(b.get("op") if isinstance(b, dict) else None)  # a slow session operation: its steps for the page
            if p.startswith("/api/cc/"):
                try:
                    r = configure.cc_call(p[len("/api/cc/"):], b)
                except confgate.Conflict as ex:
                    return self._send(409, {"error": str(ex)})
                except (confgate.Refused, config.Unreadable) as ex:
                    return self._send(400, {"error": str(ex)})
                except Exception as ex:  # the text may carry a secret, like a calendar's address in a fetch error
                    traceback.print_exc()
                    return self._send(500, confgate.scrub({"error": str(ex)}))
                return self._send(200, confgate.scrub(r)) if r is not None else self._send(404, {"error": "not found"})
            if p.startswith("/api/mcp/"):  # a tool call from a session, through the plugin's tool server (MCP-1)
                return self._send(200, mcptools.call(p[len("/api/mcp/"):], b))
            if p == "/api/hook/marks":  # TURN-12b (#665): the marks instruction for the hooks of any plugin version
                return self._send(200, marks.words())
            if p == "/api/hook/mark":  # TURN-12b: the turn's mark, read as the current instruction reads it
                return self._send(200, {"result": marks.read(b.get("agent"), b.get("records"), b.get("message"))})
            if p == "/api/hook/stop":  # the plugin's Stop hook in a Claude app session (hooks/stop.py)
                return self._send(200, {"texts": asks.take_for_app(b.get("sid") or "")})
            if p == "/api/history":
                return self._send(200, history.request(b))
            if p == "/api/match":  # #613: the sessions and recaps whose whole text has the words
                return self._send(200, views.match(b.get("q")))
            if p == "/api/recap_steps":  # #613: a recap's earlier steps, when its row is opened
                return self._send(200, views.recap_steps(b.get("sid")))
            if p == "/api/focus":
                return self._send(200, {"result": actions.focus(b["tty"])})
            if p == "/api/note":
                base.add_note(b["sid"], b["text"])
                return self._send(200, {"ok": True})
            if p == "/api/close":
                return self._send(200, sessionops.close_session(b))
            if p == "/api/close_note":
                return self._send(200, sessionops.close_note(b))
            if p == "/api/handoff":  # a new session for a key of this one: the excerpts now, the fork's handoff in the background
                return self._send(200, sessionops.handoff_start(b, i18n.lang_of(self.headers.get("X-Lang"))))
            if p == "/api/lists/write":  # Claude writes a list's queries from what the user wants to watch
                return self._send(200, querywriter.start(b.get("want") or "", b.get("fill"), views.work_context(), i18n.lang_of(self.headers.get("X-Lang"))))
            if p == "/api/lists/choices":  # Settings → Lists: what the user already prepared in the sources, to add as lists
                return self._send(200, choices.choices(b.get("source") or None))
            if p == "/api/lists/write/status":
                return self._send(200, querywriter.status(b.get("id") or ""))
            if p == "/api/lists/placement":  # the rules editor: where the list's items go under the rules being edited
                return self._send(200, configure.lists_placement(b))
            if p == "/api/lists/seen":  # an item of a list was opened: its news is no longer new
                lists.seen(b["id"], b.get("sig"))
                return self._send(200, {"ok": True})
            if p == "/api/handoff/status":
                return self._send(200, handoff.status(b["sid"], b["key"]))
            if p == "/api/resume":
                return self._send(200, sessionops.resume(b))
            if p == "/api/power_off":
                return self._send(200, {"n": power.power_off(b)})
            if p == "/api/power_on":
                return self._send(200, {"n": power.power_on()})
            if p == "/api/power_on_seen":
                return self._send(200, power.power_on_seen(b))
            if p == "/api/power_forget":
                return self._send(200, power.power_forget(b))
            if p == "/api/new":
                return self._send(200, sessionops.new_session(b))
            if p == "/api/from_jira":
                sid = asks.create_issue_session(b["key"], b.get("mode") or "other", b.get("cwd"), b.get("extra"),
                                           b.get("model"), b.get("effort"), self.headers.get("X-Lang"), b.get("also"),
                                           about=b.get("src") or None)  # SRC-12, G45: the draft's source
                return self._send(200, {"sid": sid})
            if p in ("/api/tasks/preview", "/api/tasks/boards", "/api/tasks/teams", "/api/tasks/projects", "/api/tasks/views"):  # Settings → Tasks
                try:
                    if p == "/api/tasks/preview":
                        return self._send(200, tasks.preview(b.get("group") or {}))
                    if p == "/api/tasks/boards":
                        return self._send(200, {"boards": tasks.boards(b.get("instance"), b.get("q") or "")})
                    if p == "/api/tasks/projects":  # GitHub projects to pick a project group's from
                        from mycenter.sources import ghprojects
                        return self._send(200, {"projects": ghprojects.mine()})
                    if p == "/api/tasks/views":
                        from mycenter.sources import ghprojects
                        r = ghprojects.ref(b.get("project") or "")
                        return self._send(200, {"views": ghprojects.views(*r)[1] if r else []})  # (title, views, iterates)
                    return self._send(200, {"teams": tasks.teams(b.get("instance"))})
                except i18n.UserError:
                    raise
                except Exception as ex:
                    return self._send(200, {"error": config.err_text(ex)})
            if p == "/api/tasks/start":  # a session for a GitHub or Linear task from the Tasks window
                return self._send(200, asks.start_task(b, i18n.lang_of(self.headers.get("X-Lang"))))
            if p == "/api/update/get":  # CFG-18: Claude Code fetches the version on GitHub, then the restart
                return self._send(200, update.download(base.INDEX.save))
            if p == "/api/update/check":  # CFG-18: read the channel on GitHub now
                update.check(now=True)
                return self._send(200, update.info())
            if p == "/api/update/restart":  # CFG-15: the board on the newer plugin version now, not at the next session
                return self._send(200, update.restart(base.INDEX.save))
            if p == "/api/stranded":  # S-15: send or drop a task that did not reach its session before it went away
                return self._send(200, asks.stranded(b))
            if p == "/api/assignments/copied":  # ASG-23: the page says whether the clipboard took the text
                return self._send(200, asks.assignment_copied(b))
            if p == "/api/assignments/act":  # ASG-7: an assignment that needs the user: sent again or dropped
                return self._send(200, asks.assignment_act(b))
            if p == "/api/reply":  # CARD-6: the reply box of a waiting session's card
                return self._send(200, asks.reply(b))
            if p == "/api/feed/ask":  # "Ask Claude" on an item of a feed in the common item format
                lang = i18n.lang_of(self.headers.get("X-Lang"))
                return self._send(200, asks.feed_ask(b, lang))
            if p == "/api/mail/ask":
                lang = i18n.lang_of(self.headers.get("X-Lang"))
                return self._send(200, asks.mail_ask(b, lang))
            if p == "/api/props":
                return self._send(200, sessionops.props(b))
            if p == "/api/prs/seen":
                prs.seen(b["key"])
                return self._send(200, {"ok": True})
            if p == "/api/refresh":  # the header's ↻ (RAD-19): every feed polls now; at: a read begun after it is fresh
                at = time.time()
                feed.refresh_all()
                return self._send(200, {"ok": True, "at": at})
            if p == "/api/prs/ask":
                lang = i18n.lang_of(self.headers.get("X-Lang"))
                return self._send(200, asks.pr_ask(b, lang))
            if p == "/api/prs/session":
                lang = i18n.lang_of(self.headers.get("X-Lang"))
                return self._send(200, asks.pr_session(b, lang))
            if p == "/api/settings":
                return self._send(200, configure.save_settings(b))
            if p == "/api/agent":  # AG-8: the agent for new work, from the sessions' header (the same setting as Settings')
                return self._send(200, configure.set_agent(b.get("agent")))
            if p == "/api/model/retry":  # SEC-15: the bar's Retry: the recaps and the Radar's check may ask the model again
                return self._send(200, checks.retry())
            if p == "/api/radar/consent":  # SEC-4: only the user's click on the board's question; no session tool reaches it
                return self._send(200, checks.answer(b.get("yes") is True))
            if p == "/api/builds/approve":  # CI-10: only from the row's confirmed click; no session tool reaches it
                from mycenter.sources import builds
                return self._send(200, builds.approve(str(b.get("id") or ""), str(b.get("sig") or "")))
            if p in ("/api/fix/candidates", "/api/fix/apply"):  # CFG-26: a setting fixed from a row of the Radar
                from mycenter.board import fixrow
                if p == "/api/fix/apply":
                    return self._send(200, fixrow.apply(b.get("patch") or {}, b.get("why") or ""))
                return self._send(200, fixrow.candidates(b.get("source") or "", b.get("id") or "", b.get("action") or ""))
            if p == "/api/settings/preview":  # CFG-25: what Save would do on the board, nothing saved
                from mycenter.board import preview
                return self._send(200, preview.board_diff(whole=b.get("config")))
            if p in ("/api/teams/signin", "/api/teams/status", "/api/teams/signout"):  # TEAMS-2: the values of Settings
                return self._send(200, configure.teams_auth(p.rsplit("/", 1)[1], b.get("conf") or {},
                                                                i18n.lang_of(self.headers.get("X-Lang"))))
            if p == "/api/teams/send":  # TEAMS-6: sent only after the system's dialog, never on this call alone
                from mycenter.board import teamssend
                return self._send(200, teamssend.send(b.get("id"), b.get("text")))
            if p == "/api/teams/people":  # TEAMS-13: whom to write to, from the directory
                from mycenter.board import teamssend
                return self._send(200, teamssend.people(int(b.get("inst") or 0), str(b.get("q") or "")))
            if p == "/api/teams/write":  # TEAMS-13: a new chat, sent only after the system's dialog
                from mycenter.board import teamssend
                return self._send(200, teamssend.write(int(b.get("inst") or 0), str(b.get("user") or ""), b.get("text")))
            if p == "/api/settings/test":
                return self._send(200, configure.settings_test(b.get("kind"), b.get("conf") or {}))
            if p == "/api/text_to":  # SRC-12 (#280): Settings → Sources: the sources, the Claude account's organization
                return self._send(200, configure.text_to_info())
            if p == "/api/sessions/prompt":  # the starter prompt for an example issue, for Settings → Sessions
                return self._send(200, configure.example_prompt(b, i18n.lang_of(self.headers.get("X-Lang"))))
            if p == "/api/places/add_repo":  # S-6: one more repository in a place
                return self._send(200, repos.add_place_repo(b))
            if p == "/api/places/remove":
                return self._send(200, repos.remove_place(b))
            if p == "/api/workspace/forget":  # forget the folder learned for an issue key prefix
                return self._send(200, sessionops.forget_prefix(b))
            if p == "/api/pending/clear":
                return self._send(200, sessionops.pending_clear(b))
            if p == "/api/dismiss":
                if b.get("source") and not b.get("off"):  # CFG-27: rows like it marked seen again and again
                    from mycenter.board import suggest
                    try:
                        suggest.note_seen(b.get("source"), b.get("attn_id"))
                    except Exception:
                        traceback.print_exc()
                return self._send(200, sessionops.dismiss(b))
            if p in ("/api/suggest", "/api/suggest/apply", "/api/suggest/quiet"):  # CFG-27: the board proposes a setting
                from mycenter.board import suggest
                if p == "/api/suggest/apply":
                    return self._send(200, suggest.apply(b.get("id") or "", b.get("why") or ""))
                if p == "/api/suggest/quiet":
                    return self._send(200, suggest.quiet(b.get("id") or ""))
                return self._send(200, confgate.scrub(suggest.current()))
            if p == "/api/later":
                return self._send(200, sessionops.later(b))
            if p == "/api/hide_ref":
                return self._send(200, sessionops.hide_ref(b))
            if p == "/api/snooze":
                return self._send(200, sessionops.snooze(b))
            if p == "/api/link":
                return self._send(200, sessionops.link(b))
            return self._send(404, {"error": "not found"})
        except i18n.UserError as ex:
            return self._send(400, {"error": ex.render(i18n.lang_of(self.headers.get("X-Lang")))})
        except Exception as ex:
            traceback.print_exc()
            return self._send(500, {"error": str(ex)})
        finally:
            ops.end()


def main():
    config.narrow()  # SEC-7: files an older version left readable by others
    try:  # the port first: it is the single-instance lock; the page loads at once, its data waits for the first index
        srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    except OSError as ex:
        print(f"MY CENTER: port {PORT} is taken ({ex}); is the board already running?", flush=True)
        sys.exit(1)
    signal.signal(signal.SIGTERM, lambda *_: (base.INDEX.save(), os._exit(0)))
    boot.READY.clear()
    threading.Thread(target=boot.start, daemon=True).start()  # the first index and the workers, while the page already loads
    login.watch()  # CX-19: the LaunchAgent follows the "login_start" setting
    update.watch(base.INDEX.save)  # CFG-18: the version on GitHub, once a day; CX-18: a folder Codex deleted
    print(f"MY CENTER: http://127.0.0.1:{PORT}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        base.INDEX.save()
        sys.exit(0)



if __name__ == "__main__":
    main()
