#!/usr/bin/env node
// The guide's pictures (docs/guide.md "What it shows" and "Codex"), taken on the demo board (a made-up team), so they show
// the board as it is. Run it again before a release, then look at them:
//
//     node bin/shots.mjs [docs/images]
//
// Needs Chrome. It starts bin/demo.py on free ports and headless Chrome, and writes map.png, radar.png, board.png and
// codex.png at twice the CSS size. Nothing of yours is touched (the demo has its own data and Claude home).
import { spawn } from "node:child_process";
import { launch, own } from "./chrome.mjs";
import { SEAM_PATTERNS, seamAnswer } from "../tests/page_seam.mjs";  // G58: the page's names for the script
import { existsSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const OUT = process.argv[2] || join(ROOT, "docs", "images");
const W = 1500, H = 1250, SCALE = 2;
const CHROME = [process.env.CHROME, "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/usr/bin/google-chrome",
  "/usr/bin/chromium"].find(p => p && existsSync(p));
if (!CHROME) { console.error("no Chrome found (set $CHROME)"); process.exit(1); }

const sleep = ms => new Promise(r => setTimeout(r, ms));
const freePort = () => new Promise(r => { const s = createServer().listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => r(p)); }); });
const work = mkdtempSync(join(tmpdir(), "mycenter-shots-"));
own(() => rmSync(work, {recursive: true, force: true}));  // DEMO-15: removed however the run ends
const port = await freePort();
let cdp = await freePort();
while (cdp === port + 1) cdp = await freePort();  // the demo takes the next port for its sources
const env = {...process.env};
for (const k of Object.keys(env)) if (k.startsWith("CLAUDE") || k.startsWith("CODEX") || k.startsWith("MYCENTER_")) delete env[k];
const demo = own(spawn("python3", [join(ROOT, "bin", "demo.py"), "--port", String(port), "--dir", join(work, "world")],
  {cwd: ROOT, env, stdio: "ignore", detached: true}));
const chromeRun = launch(CHROME, cdp, ["--hide-scrollbars"]);  // DEMO-15 (#631): cleaned up however the run ends

let code = 1;
try {
  for (let i = 0; i < 600; i++) {
    try { if ((await fetch(`http://127.0.0.1:${port}/api/config`)).ok) break; } catch (_) {}
    await sleep(100);
  }
  let ws;
  for (let i = 0; i < 600 && !ws; i++) {
    await sleep(100);
    try { ws = (await (await fetch(`http://127.0.0.1:${cdp}/json`)).json()).find(x => x.type === "page")?.webSocketDebuggerUrl; } catch (_) {}
  }
  const sock = new WebSocket(ws); await new Promise((r, j) => { sock.onopen = r; sock.onerror = j; });
  let id = 0; const pend = new Map();
  sock.onmessage = m => { const d = JSON.parse(m.data); if (d.method === "Fetch.requestPaused") { const [mm, pp] = seamAnswer(d.params); sock.send(JSON.stringify({id: ++id, method: mm, params: pp})); return; } if (pend.has(d.id)) { pend.get(d.id)(d); pend.delete(d.id); } };
  const cmd = (method, params = {}) => new Promise(r => { const i = ++id; pend.set(i, r); sock.send(JSON.stringify({id: i, method, params})); });
  const ev = async expr => (await cmd("Runtime.evaluate", {expression: expr, awaitPromise: true, returnByValue: true})).result?.result?.value;
  await cmd("Emulation.setDeviceMetricsOverride", {width: W, height: H, deviceScaleFactor: SCALE, mobile: false});
  await cmd("Fetch.enable", {patterns: SEAM_PATTERNS});
  await cmd("Page.navigate", {url: `http://127.0.0.1:${port}/`});
  await sleep(7000);


  // a picture of one box on the page (CSS pixels), with a margin, kept inside the page
  const box = expr => ev(`(() => { const e = ${expr}; if (!e) return null; const r = e.getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; })()`);
  const shoot = async (name, rect, pad = 8) => {
    if (!rect) throw new Error("nothing to take for " + name);
    const [x, y, w, h] = rect, x0 = Math.max(0, x - pad), y0 = Math.max(0, y - pad);
    const r = await cmd("Page.captureScreenshot", {format: "png", captureBeyondViewport: true,
      clip: {x: x0, y: y0, width: Math.min(W - x0, w + 2 * pad), height: h + 2 * pad, scale: 1}});
    if (!r.result) throw new Error(name + ": " + JSON.stringify(r.error));
    writeFileSync(join(OUT, name), Buffer.from(r.result.data, "base64"));
    console.log(`${join(OUT, name)}: ${Math.round(w + 2 * pad) * SCALE}×${Math.round(h + 2 * pad) * SCALE}`);
  };
  const union = sel => ev(`(() => { const es = [...document.querySelectorAll(${JSON.stringify(sel)})].map(e => e.getBoundingClientRect()).filter(r => r.width);
    if (!es.length) return null; const l = Math.min(...es.map(r => r.left)), t = Math.min(...es.map(r => r.top));
    return [l, t, Math.max(...es.map(r => r.right)) - l, Math.max(...es.map(r => r.bottom)) - t]; })()`);
  const view = async v => { await ev(`setView(${JSON.stringify(v)})`); await sleep(1500); };
  const CARD = re => `[...document.querySelectorAll("#lSess > .card")].find(c => ${re}.test(c.querySelector(".nm, .name, h3, .title")?.textContent || c.textContent))`;

  // 1. Your turn and the Radar, the left column
  await view("board");
  await shoot("radar.png", await union(".p-turn, .p-radar"));

  // 2. the session board: the first twelve rows
  await shoot("board.png", await ev(`(() => { const cs = [...document.querySelectorAll("#lSess > .card")].slice(0, 12).map(c => c.getBoundingClientRect());
    if (!cs.length) return null; const l = Math.min(...cs.map(r => r.left)), t = Math.min(...cs.map(r => r.top));
    return [l, t, Math.max(...cs.map(r => r.right)) - l, Math.max(...cs.map(r => r.bottom)) - t]; })()`), 2);

  // 3. two Codex rows around a Claude row (the others hidden for the picture)
  await shoot("codex.png", await ev(`(() => {
    const cs = [...document.querySelectorAll("#lSess > .card")], codex = c => /Codex/.test((c.querySelector(".board-identity") || c).textContent);
    const two = cs.filter(codex).slice(0, 2), pick = [two[0], cs.find(c => !codex(c) && c.classList.contains("lane-me")), two[1]];
    if (pick.some(c => !c)) return null;
    cs.forEach(c => { if (!pick.includes(c)) c.style.display = "none"; });
    const box = document.getElementById("lSess"); box.style.width = "820px";
    pick.forEach(c => box.append(c));
    const rs = pick.map(c => c.getBoundingClientRect()); const l = Math.min(...rs.map(r => r.left)), t = Math.min(...rs.map(r => r.top));
    return [l, t, Math.max(...rs.map(r => r.right)) - l, Math.max(...rs.map(r => r.bottom)) - t]; })()`));
  await ev(`location.reload()`); await sleep(6000);

  // 4. the map, the release session in focus: the tree of sessions, its objects and their lines
  await view("map");
  const focus = await ev(`(() => { MAPF.follow = false; const s = LAST.live.find(x => /Release 3\\.2/.test(x.name || (x.entry && x.entry.name) || ""));
    if (!s) return null; mapSetFocus("s:" + (s.entry ? s.entry.id : s.id)); return MAPF.key; })()`);
  if (!focus) throw new Error("no release session for the map");
  await sleep(2500);
  await shoot("map.png", await union(".map-stage .mn, .map-stage .mo-t, .map-stage .chip, .map-stage .mo-br"), 24);
  code = 0;
} catch (x) {
  console.error("shots failed: " + (x.stack || x));
} finally {
  chromeRun.close();
  try { process.kill(-demo.pid, "SIGTERM"); } catch (_) { demo.kill(); }
  await sleep(500);
  rmSync(work, {recursive: true, force: true});
}
process.exit(code);
