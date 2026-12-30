// DEMO-15 (#631): the headless Chrome that the board's scripts start (browser tests, screenshots, the tour), owned and
// cleaned up in one place. Each run's Chrome gets its own profile folder with an owner file (the script's pid, Chrome's
// pid). However the script ends (done, an error, Ctrl-C, a timeout's SIGTERM), its Chrome is stopped and its folder
// removed. A run killed outright (SIGKILL) cannot clean up: the next run does it. It stops only a Chrome that is
// verified as an orphan of such a run: its owner is gone and its command line carries that run's profile folder. A user's
// browser, or a run still going on (a concurrent job), is never touched.
import { spawn, spawnSync } from "node:child_process";
import { mkdtempSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

export const PREFIX = "mycenter-chrome-";
const OWNER = "mycenter-owner.json";
const MANY = 5;  // more leftovers than this are removed by a background rm: a Chrome profile takes a while to delete
const OLD = 3600 * 1000;  // a folder from before owner files, with no Chrome using it, is removed once this old

const base = () => process.env.MYCENTER_CHROME_TMP || tmpdir();

export function alive(pid) {
  if (!pid) return false;
  try { process.kill(pid, 0); } catch (e) { if (e.code !== "EPERM") return false; }
  const st = spawnSync("ps", ["-o", "stat=", "-p", String(pid)], {encoding: "utf8"});
  if (st.error) return true;  // no ps (Windows): the signal's answer stands
  const stat = st.stdout.trim();  // none: gone meanwhile; a zombie (ended, not yet reaped) is not alive either
  return st.status === 0 && stat !== "" && !stat.startsWith("Z");
}

// pid -> {ppid, cmd} of every process (none where `ps` is missing: Windows)
function processes() {
  const r = spawnSync("ps", ["-A", "-ww", "-o", "pid=,ppid=,args="], {encoding: "utf8"});
  if (r.status !== 0 || !r.stdout) return new Map();
  return new Map(r.stdout.split("\n").map(l => l.trim().match(/^(\d+)\s+(\d+)\s+(.*)$/)).filter(Boolean)
    .map(m => [Number(m[1]), {ppid: Number(m[2]), cmd: m[3]}]));
}

// the Chrome processes started with that profile folder (the main one and its helpers)
const usersOf = (procs, dir) => [...procs].filter(([, x]) => x.cmd.includes(`--user-data-dir=${dir}`)).map(([p]) => p);
const nap = ms => Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, ms);

function stop(pids) {
  for (const p of pids) try { process.kill(p, "SIGTERM"); } catch (_) {}
  const until = Date.now() + 3000;
  while (pids.some(alive) && Date.now() < until) nap(50);
  for (const p of pids.filter(alive)) try { process.kill(p, "SIGKILL"); } catch (_) {}
}

// The leftovers of runs that ended without cleaning up. Returns the folders removed.
export function sweep(now = Date.now()) {
  const procs = processes(), gone = [];
  let names = [];
  try { names = readdirSync(base()).filter(n => n.startsWith(PREFIX)); } catch (_) { return gone; }
  for (const n of names) {
    const dir = join(base(), n);
    let owner = null;
    try { owner = JSON.parse(readFileSync(join(dir, OWNER), "utf8")); } catch (_) {}
    if (owner && alive(owner.pid)) continue;  // a run going on: its Chrome is its own
    const users = usersOf(procs, dir);
    if (!owner) {  // from before owner files: only an old folder whose Chrome, if any, is an orphan (no run above it)
      let age = 0;
      try { age = now - statSync(dir).mtimeMs; } catch (_) {}
      const main = users.filter(p => !users.includes(procs.get(p).ppid));
      if (age < OLD || main.some(p => procs.get(p).ppid !== 1)) continue;
    }
    stop(users);
    gone.push(dir);
  }
  if (gone.length > MANY && process.platform !== "win32") {  // a backlog (runs from before #631): removed in the background
    spawn("rm", ["-rf", ...gone], {detached: true, stdio: "ignore"}).unref();
  } else {
    for (const dir of gone) try { rmSync(dir, {recursive: true, force: true}); } catch (_) {}
  }
  return gone;
}

const owned = new Set();  // other children of the script (its board server) stopped with it

// A child process stopped (or a function run: a folder removed) on the script's exit or interruption too.
export function own(x) { owned.add(x); return x; }

// Start headless Chrome on that debugging port, after a sweep. Returns {proc, dir, close}; close() is also called on
// the script's exit and on SIGINT, SIGTERM and SIGHUP.
export function launch(chrome, port, args = []) {
  sweep();
  const dir = mkdtempSync(join(base(), PREFIX));
  const proc = spawn(chrome, ["--headless=new", "--no-sandbox", "--disable-gpu", `--remote-debugging-port=${port}`, ...args,
    `--user-data-dir=${dir}`, "about:blank"], {stdio: "ignore"});
  writeFileSync(join(dir, OWNER), JSON.stringify({pid: process.pid, chrome: proc.pid, at: Date.now()}));
  let closed = false;
  const close = () => {
    if (closed) return;
    closed = true;
    stop([proc.pid, ...usersOf(processes(), dir)].filter(alive));
    try { rmSync(dir, {recursive: true, force: true}); } catch (_) {}
    for (const c of owned) {
      if (typeof c === "function") { try { c(); } catch (_) {} continue; }
      try { process.kill(-c.pid, "SIGTERM"); } catch (_) { try { c.kill(); } catch (_) {} }
    }
  };
  process.on("exit", close);
  for (const sig of ["SIGINT", "SIGTERM", "SIGHUP"]) {
    process.once(sig, () => { close(); process.exit(128 + ({SIGHUP: 1, SIGINT: 2, SIGTERM: 15})[sig]); });
  }
  return {proc, dir, close};
}
