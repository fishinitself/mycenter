"""The tests' home: a temporary HOME and MYCENTER_HOME, set before mycenter reads them (a test module that needs them
imports this before mycenter), removed when the run ends; and what starting a server in it takes."""
import atexit, os, shutil, socket, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="mycenter-test-")
os.environ.update(HOME=TMP, USERPROFILE=TMP, MYCENTER_HOME=os.path.join(TMP, "data"))
os.environ.setdefault("MYCENTER_CLAUDE_CLI", os.path.join(TMP, "no-claude"))  # #462: no test starts the real claude
# #838: nor reaches the real Codex: not its daemon (through a CODEX_HOME of mine), nor its binary on the PATH; a test
# that wants one sets its own
os.environ["CODEX_HOME"] = os.path.join(TMP, ".codex")
os.environ.setdefault("MYCENTER_CODEX_CLI", os.path.join(TMP, "no-codex"))
sys.path.insert(0, ROOT)
atexit.register(shutil.rmtree, TMP, ignore_errors=True)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def clean_env(**kw):
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}
    env.update(kw)
    return env
