#!/usr/bin/env node
// The README's story GIF, recorded on the demo board (a made-up team): several sessions work, one waits for me, Leo's
// question comes in on the Radar, one click hands it to the session that works on that issue; then the map and the
// Summary. Run it again before a
// release so the GIF shows the board as it is:
//
//     node bin/tour.mjs [docs/images/tour.gif]
//
// Needs Chrome and ffmpeg. It starts bin/demo.py on free ports, drives headless Chrome through the story (a drawn
// cursor, real mouse events, captions over the page), takes a frame every ~80 ms and has ffmpeg make the GIF.
import { spawn, spawnSync } from "node:child_process";
import { launch, own } from "./chrome.mjs";
import { SEAM_PATTERNS, seamAnswer } from "../tests/page_seam.mjs";  // G58: the page's names for the script
import { existsSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const OUT = process.argv[2] || join(ROOT, "docs", "images", "tour.gif");
const W = 1500, H = 900, GIF_W = 1100, FPS = 10;  // 1500: the six state counts stay in one row (PANE-7)
const CHROME = [process.env.CHROME, "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/usr/bin/google-chrome",
  "/usr/bin/chromium"].find(p => p && existsSync(p));
if (!CHROME) { console.error("no Chrome found (set $CHROME)"); process.exit(1); }
if (spawnSync("ffmpeg", ["-version"]).status !== 0) { console.error("ffmpeg is needed"); process.exit(1); }

const sleep = ms => new Promise(r => setTimeout(r, ms));
const freePort = () => new Promise(r => { const s = createServer().listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => r(p)); }); });
const work = mkdtempSync(join(tmpdir(), "mycenter-tour-")), frames = join(work, "frames");
own(() => rmSync(work, {recursive: true, force: true}));  // DEMO-15: removed however the run ends
mkdirSync(frames);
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
  await cmd("Emulation.setDeviceMetricsOverride", {width: W, height: H, deviceScaleFactor: 1, mobile: false});
  await cmd("Fetch.enable", {patterns: SEAM_PATTERNS});
  await cmd("Page.navigate", {url: `http://127.0.0.1:${port}/`});
  await sleep(7000);

  // the overlay: a drawn cursor and a caption, above the page and out of its way
  await ev(`(() => {
    const st = document.createElement("style");
    st.textContent = "#tCur{position:fixed;z-index:99999;width:22px;height:22px;pointer-events:none;transition:none;filter:drop-shadow(0 1px 2px #0008)}" +
      "#tCap{position:fixed;z-index:99998;left:50%;top:40px;transform:translateX(-50%);padding:10px 22px;border-radius:12px;" +
      "background:#000c;color:#fff;font:600 22px/1.3 system-ui,-apple-system,sans-serif;letter-spacing:.2px;opacity:0;transition:opacity .35s;pointer-events:none;white-space:nowrap}" +
      ".tRing{outline:3px solid #ffd54a !important;outline-offset:2px;border-radius:10px;transition:outline-color .3s}";
    document.head.append(st);
    const c = document.createElement("div"); c.id = "tCur";
    c.innerHTML = '<svg viewBox="0 0 22 22" width="22" height="22"><path d="M3 2 L3 18 L7.5 14 L10.5 20.5 L13 19.4 L10 13 L16 13 Z" fill="#fff" stroke="#111" stroke-width="1.3" stroke-linejoin="round"/></svg>';
    c.style.left = "700px"; c.style.top = "430px";
    const p = document.createElement("div"); p.id = "tCap";
    document.body.append(c, p);
  })()`);

  // frames: one every ~80 ms, with the time each was taken
  const shots = [];
  let rec = true;
  const recorder = (async () => {
    while (rec) {
      const t = Date.now();
      const r = await cmd("Page.captureScreenshot", {format: "jpeg", quality: 92});
      const f = join(frames, String(shots.length).padStart(5, "0") + ".jpg");
      writeFileSync(f, Buffer.from(r.result.data, "base64"));
      shots.push([f, t]);
      const left = 80 - (Date.now() - t);
      if (left > 0) await sleep(left);
    }
  })();

  let cur = [700, 430];
  const caption = text => ev(`(() => { const p = document.getElementById("tCap"); if (${JSON.stringify(text)}) { p.textContent = ${JSON.stringify(text)}; p.style.opacity = 1; } else p.style.opacity = 0; })()`);
  const at = sel => ev(`(() => { const e = ${sel}; if (!e) return null; e.scrollIntoView({block: "nearest"}); const r = e.getBoundingClientRect(); return [Math.round(r.left + Math.min(r.width / 2, 90)), Math.round(r.top + r.height / 2)]; })()`);
  const move = async (to, ms = 900) => {  // the drawn cursor glides; real mouse events follow it (hover)
    const [x0, y0] = cur, n = Math.max(6, Math.round(ms / 40));
    for (let i = 1; i <= n; i++) {
      const k = i / n, e = k < .5 ? 2 * k * k : 1 - (-2 * k + 2) ** 2 / 2, x = Math.round(x0 + (to[0] - x0) * e), y = Math.round(y0 + (to[1] - y0) * e);
      await ev(`(() => { const c = document.getElementById("tCur"); c.style.left = "${x}px"; c.style.top = "${y}px"; })()`);
      await cmd("Input.dispatchMouseEvent", {type: "mouseMoved", x, y});
      await sleep(ms / n);
    }
    cur = to;
  };
  // to a thing on the page: the Radar may get a row while the cursor travels, so measure again and finish the way
  const reach = async (sel, ms = 900) => {
    let to = await at(sel);
    if (!to) throw new Error("not on the page: " + sel.slice(0, 80));
    await move(to, ms);
    for (let i = 0; i < 4; i++) {
      to = await at(sel);
      if (!to || (Math.abs(to[0] - cur[0]) < 3 && Math.abs(to[1] - cur[1]) < 3)) break;
      await move(to, 200);
    }
  };
  const click = async () => {
    await ev(`document.getElementById("tCur").style.transform = "scale(.85)"`);
    for (const type of ["mousePressed", "mouseReleased"]) await cmd("Input.dispatchMouseEvent", {type, x: cur[0], y: cur[1], button: "left", clickCount: 1});
    await sleep(120);
    await ev(`document.getElementById("tCur").style.transform = ""`);
  };
  const ring = (sel, on) => ev(`(() => { const e = ${sel}; if (e) e.classList.toggle("tRing", ${on}); })()`);
  // PAY-405's card in any view: the cards show its title, the session board its key and goal
  const CARD405 = `[...document.querySelectorAll(".card")].find(c => /PAY-405(?!\\d)[\\s\\S]*idempoten/i.test(c.textContent))`;
  if (!await ev(CARD405 + " ? 1 : 0")) throw new Error("no card of PAY-405");
  const ROW405 = `[...document.querySelectorAll("#lNeeds .rs-row")].find(r => (r.querySelector(".pk-key") || {}).textContent === "PAY-405" && /Idempotency/.test(r.textContent))`;
  const TURN = `document.querySelector("#lTurn .tr-row")`;

  // 1. the board: sessions of both agents at work
  await sleep(600);
  await caption("Claude Code and Codex, working in parallel.");
  await sleep(2600);
  // 2. one waits for me: Your turn has it, with its question
  await caption("One session needs my answer.");
  await reach(TURN, 1000);
  await ring(TURN, true);
  await sleep(2200);
  await ring(TURN, false);
  // 3. meanwhile Leo asks in PAY-405
  await caption("Leo asks in Jira if the fix will ship Friday.");
  await reach(ROW405, 1000);
  await sleep(2600);  // the longest pause: the story turns here
  // 4. the session that works on PAY-405 is there already: the row says so
  await caption("A session is already working on that issue.");
  await ring(CARD405, true);
  await sleep(2200);
  // 5. one click hands it Leo's question
  await caption("One click sends it Leo's question.");
  await reach(ROW405, 200);
  const hand = await ev(`(() => { const r = ${ROW405}; const b = r && [...r.querySelectorAll(".rs-hover button")].find(x => x.textContent === t("rsHand")); if (!b) return null; const q = b.getBoundingClientRect(); return q.width ? [Math.round(q.left + q.width / 2), Math.round(q.top + q.height / 2)] : null; })()`);
  if (!hand) throw new Error("no Hand over button on PAY-405's row");
  await move(hand, 700);
  await sleep(300);
  await click();
  for (let i = 0; i < 20; i++) {
    await sleep(300);
    await ev("refresh()");
    if (await ev(`(() => { const s = LAST.live.find(x => /^PAY-405/.test(x.name || "")); return s && s.status === "busy"; })()`)) break;
  }
  await ring(CARD405, false);
  await sleep(300);
  await ring(CARD405, true);
  await caption("The session takes it and gets to work.");
  await sleep(2600);
  await caption("");
  await ring(CARD405, false);
  await sleep(500);  // the card is laid out anew once its session works
  await reach(CARD405, 900);
  await sleep(300); await reach(CARD405, 200);
  await sleep(1200);
  // 7. the map: the sessions as a tree; PAY-405 in focus, then its task with the sessions that share it (DEMO-14)
  const LEAF405 = `[...document.querySelectorAll(".map-stage > .mn")].find(n => /^s:/.test(n.dataset.k) && /^PAY-405/.test((n.querySelector(".mn-name") || {}).textContent || ""))`;
  const TASK405 = `document.querySelector('.map-stage > .mn[data-k="o:PAY-405"]')`;
  const AIM405 = `(() => { const n = ${LEAF405}; return n && n.querySelector(".mn-aim"); })()`;  // CARD-22 (#650): ◎ on hover; a click on the leaf goes to the session
  await caption("The map: every session, by its state.");
  await reach(`document.getElementById("vMap")`, 900);
  await click();
  await cmd("Input.dispatchKeyEvent", {type: "keyDown", key: "\\", code: "Backslash", text: "\\", windowsVirtualKeyCode: 220});  // PANE-1: Sessions alone, the map wide
  await cmd("Input.dispatchKeyEvent", {type: "keyUp", key: "\\", code: "Backslash", windowsVirtualKeyCode: 220});
  for (let i = 0; i < 20 && !await ev(LEAF405 + " ? 1 : 0"); i++) await sleep(150);
  await sleep(2200);
  await reach(LEAF405, 900);
  await sleep(400);
  await reach(AIM405, 300);
  await click();
  for (let i = 0; i < 20 && !await ev(TASK405 + " ? 1 : 0"); i++) await sleep(150);
  await caption("A session in focus: its tasks and pull requests.");
  await sleep(2400);
  if (await ev(TASK405 + " ? 1 : 0")) {
    await reach(TASK405, 900);
    await click();
    await caption("Its task: who works on it, and what blocks it.");
    await sleep(2800);
  }
  // 8. the Summary: the day with the agents in numbers (SUM-1)
  await caption("");
  await reach(`document.getElementById("bSummary")`, 900);
  await click();
  for (let i = 0; i < 20 && !await ev(`document.getElementById("dSummary").open && document.querySelector("#sumPage .sum-grid") ? 1 : 0`); i++) await sleep(150);
  await caption("The day in numbers: sessions in parallel, my time, theirs.");
  await sleep(3200);
  await caption("");
  await sleep(800);
  rec = false;
  await recorder;

  // the GIF: each frame as long as it was on screen, then a palette for these frames
  const list = shots.map(([f, t], i) => `file '${f}'\nduration ${(((shots[i + 1] || [f, t + 80])[1] - t) / 1000).toFixed(3)}`).join("\n") + `\nfile '${shots[shots.length - 1][0]}'\n`;
  writeFileSync(join(work, "list.txt"), list);
  const vf = `fps=${FPS},scale=${GIF_W}:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=200:stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle`;
  const r = spawnSync("ffmpeg", ["-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", join(work, "list.txt"), "-vf", vf, "-loop", "0", OUT], {stdio: "inherit"});
  if (r.status !== 0) throw new Error("ffmpeg failed");
  console.log(`${OUT}: ${shots.length} frames, ${((shots[shots.length - 1][1] - shots[0][1]) / 1000).toFixed(1)} s`);
  code = 0;
} catch (x) {
  console.error("tour failed: " + (x.stack || x));
} finally {
  chromeRun.close();
  try { process.kill(-demo.pid, "SIGTERM"); } catch (_) { demo.kill(); }
  await sleep(500);
  rmSync(work, {recursive: true, force: true});
}
process.exit(code);
