"""Claude Code run headless (claude -p): the helper model of Claude's sessions (AG-2)."""
import json, os, subprocess, threading
from mycenter.settings import config


class ClaudeCLI:
    """Claude Code run headless (claude -p) for a short job: a handoff, a list's queries. Not a source: no settings."""
    name = "claude"

    def env(self):
        """The board may run under a Claude Code session (the plugin starts it): a nested claude must not think it is one."""
        return {k: v for k, v in os.environ.items() if k != "CLAUDECODE" and not k.startswith("CLAUDE_CODE_")}  # CLAUDE_CONFIG_DIR stays

    def args(self, model, fork_of=None, own_settings=False):
        """The command (SEC-2): no tools, neither the built-in ones nor the user's MCP servers (it only writes), nothing
        kept; fork_of: a session whose conversation it starts from. SEC-16: none of the user's or the project's settings,
        CLAUDE.md, memory, hooks or plugins (own_settings loads them; no caller asks for it). The prompt is not in it: it goes on stdin (SEC-5)."""
        exe = os.environ.get("MYCENTER_CLAUDE_CLI") or "claude"  # DEMO-4: the demo's stand-in, which asks no model
        return ([exe, "-p", "--model", model] + (["--resume", fork_of, "--fork-session"] if fork_of else [])
                + ([] if own_settings else ["--setting-sources", ""])
                + ["--strict-mcp-config", "--no-session-persistence", "--tools", "", "--output-format", "json"])

    def ask(self, text, model, timeout, fork_of=None, own_settings=False, cwd=None, purpose=None):
        """-> (the answer, its cost in USD). RuntimeError with claude's own last line when it fails or says nothing;
        OSError when there is no claude, subprocess.TimeoutExpired after timeout seconds. purpose: what the call is for,
        so its tokens and cost are counted under it (CFG-16)."""
        r = subprocess.run(self.args(model, fork_of, own_settings), input=text, cwd=cwd, env=self.env(), capture_output=True,
                           text=True, timeout=timeout)  # SEC-5: the prompt on stdin, never in the arguments
        d = json.loads(r.stdout or "{}") if r.returncode == 0 else {}
        if d.get("usage") or d.get("total_cost_usd"):  # CFG-16: a failed call that ran costs too
            try:
                from mycenter.services import usage
                usage.record(purpose, d)
            except OSError:
                pass
        answer = (d.get("result") or "").strip()
        if r.returncode or d.get("is_error") or not answer:
            msg = (r.stderr or r.stdout or "").strip()
            raise RuntimeError(msg.splitlines()[-1][:300] if msg else "no answer")
        return answer, float(d.get("total_cost_usd") or 0)


    def models(self, timeout=20):
        """AG-9 (#462): Claude Code's own model list, as its /model picker has it: the answer to an initialize request
        in stream-json, with no prompt, so no model is asked and nothing is spent; none of the user's settings, hooks or
        plugins (SEC-16). The raw entries ({value, displayName, supportedEffortLevels, overflow, ...}); None when
        claude does not answer."""
        exe = os.environ.get("MYCENTER_CLAUDE_CLI") or "claude"
        args = [exe, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose", "--setting-sources", "",
                "--strict-mcp-config", "--no-session-persistence", "--tools", ""]
        try:
            p = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                 env=self.env(), cwd=config.DATA)
        except OSError:
            return None
        got = None
        try:
            killer = threading.Timer(timeout, p.kill)
            killer.start()
            assert p.stdin is not None and p.stdout is not None
            p.stdin.write(json.dumps({"type": "control_request", "request_id": "mycenter-models", "request": {"subtype": "initialize"}}) + "\n")
            p.stdin.flush()
            for line in p.stdout:
                try:
                    m = json.loads(line)
                except ValueError:
                    continue
                if m.get("type") == "control_response":
                    r = (m.get("response") or {}).get("response") or {}
                    got = r.get("models") if isinstance(r.get("models"), list) else None
                    break
            killer.cancel()
        except (OSError, ValueError):
            pass
        finally:
            p.kill()
            p.wait()
        return got
