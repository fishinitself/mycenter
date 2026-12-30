// DEMO-15 (#631): the headless Chrome of the board's scripts is cleaned up however a run ends, and a run killed outright
// is cleaned up by the next one, never touching a run still going on or a browser of the user. A stand-in plays Chrome
// (a node script that sleeps), in a folder of its own (MYCENTER_CHROME_TMP). Run: node tests/chrome_lifecycle.mjs
import { spawn } from "node:child_process";
import { chmodSync, existsSync, mkdirSync, mkdtempSync, rmSync, utimesSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

if (process.platform === "win32") { console.log("skipped: no ps on Windows"); process.exit(0); }
const HERE = dirname(fileURLToPath(import.meta.url));
const box = mkdtempSync(join(tmpdir(), "mycenter-lifecycle-")), tmp = join(box, "tmp");
mkdirSync(tmp);
process.env.MYCENTER_CHROME_TMP = tmp;
const fake = join(box, "fake-chrome");
writeFileSync(fake, `#!${process.execPath}\nsetInterval(() => {}, 1000);\n`);
chmodSync(fake, 0o755);
const { launch, sweep, alive, PREFIX } = await import("../bin/chrome.mjs");

const sleep = ms => new Promise(r => setTimeout(r, ms));
const fails = [];
let checks = 0;
const check = (ok, what) => { checks++; if (!ok) fails.push(what); };
const until = async (f, ms = 5000) => { for (let t = 0; t < ms && !f(); t += 50) await sleep(50); return f(); };

// a run in a child process: it launches the stand-in, prints its pid and folder, then waits to be ended
const runner = join(box, "runner.mjs");
writeFileSync(runner, `import { launch } from ${JSON.stringify(join(HERE, "..", "bin", "chrome.mjs"))};
const r = launch(${JSON.stringify(fake)}, 1);
console.log(JSON.stringify({chrome: r.proc.pid, dir: r.dir}));
setInterval(() => {}, 1000);\n`);
const run = () => new Promise(res => {
  const c = spawn(process.execPath, [runner], {env: process.env, stdio: ["ignore", "pipe", "inherit"]});
  c.stdout.once("data", d => res({child: c, ...JSON.parse(String(d))}));
});

try {
  // ends as it should: close() stops its Chrome and removes its folder
  const a = launch(fake, 1);
  await sleep(200);
  check(alive(a.proc.pid) && existsSync(a.dir), "launched");
  a.close();
  check(!alive(a.proc.pid) && !existsSync(a.dir), "a run's close stops its Chrome and removes its folder");

  // interrupted (Ctrl-C, a timeout's SIGTERM): the run cleans up on its way out
  for (const sig of ["SIGTERM", "SIGINT"]) {
    const r = await run();
    r.child.kill(sig);
    check(await until(() => !alive(r.chrome) && !existsSync(r.dir)), `a run ended by ${sig} cleans up (chrome ${alive(r.chrome)}, folder ${existsSync(r.dir)}, run ${r.child.exitCode ?? r.child.signalCode})`);
  }

  // killed outright: its Chrome is left; the next run stops it and removes its folder, not a run going on
  const dead = await run(), going = await run();
  dead.child.kill("SIGKILL");
  await until(() => !alive(dead.child.pid));
  check(alive(dead.chrome), "SIGKILL leaves the Chrome (what #631 saw)");
  // a browser of the user, and a folder of ours from before owner files that a live process still uses
  const user = spawn(fake, ["--user-data-dir=" + join(box, "my-profile")], {stdio: "ignore"});
  const legacy = join(tmp, PREFIX + "legacy");
  mkdirSync(legacy);
  const legacyUser = spawn(fake, ["--user-data-dir=" + legacy], {stdio: "ignore"});  // its parent (this run) lives
  const stale = join(tmp, PREFIX + "stale");
  mkdirSync(stale);
  utimesSync(stale, new Date(Date.now() - 2 * 3600e3), new Date(Date.now() - 2 * 3600e3));
  utimesSync(legacy, new Date(Date.now() - 2 * 3600e3), new Date(Date.now() - 2 * 3600e3));
  const fresh = join(tmp, PREFIX + "fresh");  // a run that has just made its folder, not yet its owner file
  mkdirSync(fresh);
  await sleep(200);
  const next = launch(fake, 1);  // the next run sweeps first
  check(!alive(dead.chrome) && !existsSync(dead.dir), "the next run stops a killed run's Chrome and removes its folder");
  check(alive(going.chrome) && existsSync(going.dir), "a run going on (a concurrent job) is not touched");
  check(alive(user.pid), "a browser of the user is not touched");
  check(alive(legacyUser.pid) && existsSync(legacy), "an old folder whose Chrome still has its run is not touched");
  check(!existsSync(stale), "an old folder nothing uses is removed");
  check(existsSync(fresh), "a new folder with no owner file yet (a run starting) is not touched");
  check(sweep().length === 0, "nothing more to sweep");
  next.close();
  going.child.kill("SIGTERM");
  check(await until(() => !alive(going.chrome) && !existsSync(going.dir)), "the concurrent run cleans up itself");
  for (const p of [user, legacyUser]) p.kill("SIGKILL");
  // a backlog of old folders is removed in the background: the run does not wait for it
  const old = Array.from({length: 8}, (_, i) => join(tmp, PREFIX + "old" + i));
  for (const d of old) { mkdirSync(d); utimesSync(d, new Date(Date.now() - 2 * 3600e3), new Date(Date.now() - 2 * 3600e3)); }
  const swept = sweep();
  check(old.every(d => swept.includes(d)), "the whole backlog is swept");
  check(await until(() => old.every(d => !existsSync(d))), "the backlog is removed in the background");
} finally {
  for (const [p] of [...(await import("node:child_process")).spawnSync("ps", ["-A", "-ww", "-o", "pid=,args="], {encoding: "utf8"}).stdout
    .split("\n").map(l => l.trim().split(/\s+(.*)/)).filter(([, a]) => a && a.includes(box))]) try { process.kill(Number(p), "SIGKILL"); } catch (_) {}
  rmSync(box, {recursive: true, force: true});
}
if (fails.length) { console.error("FAILED:\n" + fails.join("\n")); process.exit(1); }
console.log(`chrome lifecycle: ${checks} checks ok`);
