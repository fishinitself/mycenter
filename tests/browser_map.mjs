// The map in a real browser, fast (seconds, not the whole smoke run): its boxes in every theme and language, wide and
// narrow (#522). Run: node tests/browser_map.mjs   (Node 22+; Chrome from $CHROME, else the usual install paths; none: skipped)
import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const CHROMES = [process.env.CHROME, "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/usr/bin/google-chrome",
  "/usr/bin/google-chrome-stable", "/usr/bin/chromium", "/usr/bin/chromium-browser",
  "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe", "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe"];
const chrome = CHROMES.find(p => p && existsSync(p));
if (!chrome) { console.log("skipped: no Chrome found (set $CHROME)"); process.exit(0); }

const sleep = ms => new Promise(r => setTimeout(r, ms));
const freePort = () => new Promise(r => { const s = createServer().listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => r(p)); }); });
const home = mkdtempSync(join(tmpdir(), "mycenter-map-"));
const port = await freePort(), cdp = await freePort();
const env = {...process.env, HOME: home, USERPROFILE: home, MYCENTER_HOME: join(home, "data"), MYCENTER_PORT: String(port),
  MYCENTER_CLAUDE_CLI: join(home, "no-claude")};  // #462: the real claude is not asked for its models
for (const k of Object.keys(env)) if (k.startsWith("CLAUDE")) delete env[k];
const py = process.platform === "win32" ? "python" : "python3";
const server = spawn(py, [join(ROOT, "server.py")], {cwd: ROOT, env, stdio: ["ignore", "pipe", "pipe"]});
let serverLog = ""; server.stdout.on("data", d => serverLog += d); server.stderr.on("data", d => serverLog += d);
const browser = spawn(chrome, ["--headless=new", "--no-sandbox", "--disable-gpu", `--remote-debugging-port=${cdp}`,
  `--user-data-dir=${mkdtempSync(join(tmpdir(), "mycenter-chrome-"))}`, "about:blank"], {stdio: "ignore"});

const errors = [];
let code = 1;
try {
  for (let i = 0; i < 300; i++) {  // the server answers once the (empty) index is built
    try { if ((await fetch(`http://127.0.0.1:${port}/api/version`, {signal: AbortSignal.timeout(3000)})).ok) break; } catch (_) {}
    await sleep(100);
  }
  let ws;
  for (let i = 0; i < 300 && !ws; i++) {  // Chrome may take a while to start on a busy CI machine
    await sleep(100);
    try { ws = (await (await fetch(`http://127.0.0.1:${cdp}/json`, {signal: AbortSignal.timeout(3000)})).json()).find(x => x.type === "page")?.webSocketDebuggerUrl; } catch (_) {}
  }
  if (!ws) throw new Error("Chrome did not start");
  const sock = new WebSocket(ws); await new Promise((r, j) => { sock.onopen = r; sock.onerror = j; setTimeout(() => j(new Error("Chrome's page did not connect in 30 s (#594)")), 30000); });
  let id = 0; const pend = new Map();
  sock.onmessage = m => {
    const d = JSON.parse(m.data);
    if (pend.has(d.id)) { pend.get(d.id)(d); pend.delete(d.id); return; }
    if (d.method === "Page.javascriptDialogOpening") {  // #594: an alert or confirm would stop the page: say so, dismiss it
      errors.push("a dialog opened: " + d.params.type + " " + d.params.message);
      sock.send(JSON.stringify({id: ++id, method: "Page.handleJavaScriptDialog", params: {accept: false}}));
    }
    if (d.method === "Runtime.exceptionThrown") errors.push("exception: " + (d.params.exceptionDetails.exception?.description || d.params.exceptionDetails.text));
    if (d.method === "Runtime.consoleAPICalled" && d.params.type === "error") errors.push("console.error: " + d.params.args.map(a => a.value ?? a.description).join(" "));
    if (d.method === "Log.entryAdded" && d.params.entry.level === "error" && !/favicon/.test(d.params.entry.url || "")) errors.push("log: " + d.params.entry.text + " " + (d.params.entry.url || ""));
  };
  // #594: a step that never answers fails with its name after STEP_MS, instead of hanging the run with no output
  const STEP_MS = Number(process.env.SMOKE_STEP_MS) || 180000, TRACE = !!process.env.SMOKE_TRACE;
  const cmd = (method, params = {}, what = method) => new Promise((r, j) => {
    const i = ++id, t = setTimeout(() => { pend.delete(i); j(new Error(`step "${what}" got no answer in ${STEP_MS / 1000} s (#594)`)); }, STEP_MS);
    pend.set(i, d => { clearTimeout(t); r(d); });
    sock.send(JSON.stringify({id: i, method, params}));
  });
  sock.onclose = () => { for (const f of pend.values()) f({result: {exceptionDetails: {text: "the browser's page closed (#594)"}}}); pend.clear(); };
  const ev = async (expr, what) => {
    const t0 = Date.now(); if (TRACE) process.stderr.write(`→ ${what || "?"}\n`);
    const r = await cmd("Runtime.evaluate", {expression: expr, awaitPromise: true, returnByValue: true}, what || expr.slice(0, 60));
    if (TRACE) process.stderr.write(`  ${what || "?"}: ${Date.now() - t0} ms\n`);
    if (r.result?.exceptionDetails) errors.push(what + ": " + (r.result.exceptionDetails.exception?.description || r.result.exceptionDetails.text));
    return r.result?.result?.value;
  };
  await cmd("Runtime.enable"); await cmd("Log.enable"); await cmd("Page.enable");
  await cmd("Emulation.setDeviceMetricsOverride", {width: 1400, height: 900, deviceScaleFactor: 1, mobile: false});
  await cmd("Page.navigate", {url: `http://127.0.0.1:${port}/`});
  for (let i = 0; i < 300 && !(await ev("typeof LAST !== 'undefined' && !!LAST && document.readyState === 'complete'", "page ready")); i++) await sleep(100);
  // #522: in every theme and language, wide and narrow, the map's text stays in its boxes, no two boxes overlap, and in
  // a narrow pane the focus's line to a group is an elbow from under its leaf (a branch as wide as its words: "the
  // longest 26 h 40 min"; long names; groups, folded and open, and the row of the finished ones)
  const fit = await ev(`(async () => {
    const n = (kind, ref, more) => ({kind, ref, role: "own", key: ref, children: [], ...more});
    const now = Date.now() / 1000, s = (id, lane, title, roots) => ({entry: {id, title, color: "blue"}, tty: "t" + id, lane, label: {text: "x", since: now - 96000},
      waitSince: now - 96000, tree: {roots, groups: {owned: [], mention: [], hidden: []}}});
    const ss = [s("a", "me", "payments-gateway-client#3 ci: pin the shared workflows", [n("pr", "https://git/r/pull/3"), n("task", "FIT-1", {children: [{kind: "branch", ref: "fit-1", repo: "r", children: [
        {kind: "chain", ref: "c1", tc: {state: "finished", status: "FAILURE", title: "integration-tests", root: {url: "https://tc/b/1", name: "integration-tests"}}}, {kind: "chain", ref: "c2", tc: {state: "running", title: "lint"}}]}]}), n("task", "FIT-2", {done: true})]),
      s("b", "me", "Переключись на ветку PR #12 и проверь сборку", [n("task", "FIT-1")]), s("c", "busy", "Upgrade the HTTP client", []), s("d", "done", "Ηλεκτρονικό ταχυδρομείο", []),
      s("e", "done", "Flaky checkout test", []), s("f", "done", "Review: mobile-app#221", [])];
    const bad = [], box = document.createElement("div"); document.body.append(box);
    const draw = () => { const r = mapView(ss); if (r.parentNode !== box) box.append(r); mapApply(); mapDraw(MAP.pos); };
    const inside = (c, p) => c.left >= p.left - 1 && c.right <= p.right + 1 && c.top >= p.top - 1 && c.bottom <= p.bottom + 1;
    refresh = () => Promise.resolve(); MAPF.follow = false; MAP_FOLD = new Set();
    // CARD-43 (#554): the failed build is in the builds feed as mine: its row offers Fix it; the live sessions for "go to"
    FEEDS.builds = {items: [{id: "b1", kind: "build", type: "build", state: "failed", url: "https://tc/b/1", conf: "integration-tests"}]}; LAST = {...(LAST || {}), live: ss};
    // CARD-43 (#552): a task in focus too: its line of what its parts mean
    for (const th of THEMES) for (const language of ["en", "ru", "id", "el"]) for (const width of [1300, 700]) for (const fk of ["s:a", "o:FIT-1"]) {
      const at = th + "/" + language + "/" + width + "/" + fk + ": ";
      applyTheme(th); LANG = language; MAP_GST = {pr: "fold"};
      box.style.width = width + "px"; MAPV.root = null; MAPV.nodes.clear(); MAPV.shown = {}; MAP.pos = null; box.replaceChildren(); MAPF.key = fk; draw(); draw();
      if (fk !== "s:a") {
        const sum = box.querySelector('.map-stage > .mn[data-k="o:FIT-1"] .mo-sum'), want = [["block", 1], ["me", 2], ["work", 3]].map(([x, c]) => t("mapMean_" + x) + " " + c).join(" · ");
        if (!sum || sum.textContent !== want) bad.push(at + "the task's line: " + (sum && sum.textContent));
        // CARD-43 (#553): its parts in groups by meaning, in their order; the sessions that wait for me are rows
        const gs = Object.keys(MAP.pos).filter(k => k.startsWith("k:")).sort((x, y) => MAP.pos[x].y - MAP.pos[y].y).join(" ");
        if (gs !== "k:block k:me k:work") bad.push(at + "groups " + gs);
        if (!MAP.pos["a:a"] || !MAP.pos["a:b"] || !MAP.pos["b:c1"]) bad.push(at + "rows " + Object.keys(MAP.pos).filter(k => /^[abpq]:/.test(k)).join(" "));
        // CARD-43 (#554): Answer on a waiting session's row goes to it; Fix it on the failed build hands it over
        const row = k => box.querySelector('.map-stage > .mn[data-k="' + k + '"]'), ans = row("a:a") && row("a:a").querySelector(".mo-act"), fix = row("b:c1") && row("b:c1").querySelector(".mo-act");
        const g0 = goTo, f0 = feedAsk; let did = []; goTo = x => did.push("go " + x.entry.id); feedAsk = (n, it) => did.push("fix " + it.id);
        if (ans) ans.click(); if (fix) fix.click(); const go = row("b:c2") && row("b:c2").querySelector(".mo-go"); if (go) go.click();
        goTo = g0; feedAsk = f0; MAPF.key = fk;
        if (!ans || ans.textContent !== t("mapAnswer") || !fix || fix.textContent !== t("fixIt") || did.join() !== "go a,fix b1,go a") bad.push(at + "actions " + did.join());
        if (row("b:c2") && row("b:c2").querySelector(".mo-act")) bad.push(at + "Fix it on a running build");
      }
      const nodes = [...box.querySelectorAll(".map-stage > .mn")], rs = nodes.map(x => x.getBoundingClientRect());
      nodes.forEach((x, i) => { for (const c of x.querySelectorAll("*")) { if (c.closest("svg") && c.tagName !== "svg") continue;
        const r = c.getBoundingClientRect(); if (r.width && !inside(r, rs[i])) { bad.push(at + x.dataset.k + " " + c.textContent.slice(0, 30)); break; } } });
      for (let i = 0; i < rs.length; i++) for (let j = i + 1; j < rs.length; j++) { const p = rs[i], q = rs[j];
        if (p.left < q.right - 1 && q.left < p.right - 1 && p.top < q.bottom - 1 && q.top < p.bottom - 1) bad.push(at + nodes[i].dataset.k + " over " + nodes[j].dataset.k); }
      // #565: a line ends on a box's edge or outside it, never inside a box or its ring (a focused object's outline)
      const boxes = nodes.map(x => { const cs = getComputedStyle(x), ring = cs.outlineStyle !== "none" ? parseFloat(cs.outlineWidth) + parseFloat(cs.outlineOffset) : 0;
        return {k: x.dataset.k, x0: parseFloat(x.style.left) - ring, y0: parseFloat(x.style.top) - ring, x1: parseFloat(x.style.left) + x.offsetWidth + ring, y1: parseFloat(x.style.top) + x.offsetHeight + ring}; });
      for (const pth of box.querySelectorAll(".map-lines path.ml")) {
        const n = (pth.getAttribute("d") || "").match(/-?[0-9.]+/g); if (!n || n.length < 4) continue;
        for (const [px, py] of [[+n[0], +n[1]], [+n[n.length - 2], +n[n.length - 1]]]) {
          const hit = boxes.find(q => px > q.x0 + 1 && px < q.x1 - 1 && py > q.y0 + 1 && py < q.y1 - 1);
          if (hit) { bad.push(at + "a line ends inside " + hit.k + " at " + Math.round(px) + "," + Math.round(py)); break; }
        }
      }
      // #529 (PANE-16): every icon is drawn and big enough to read, in every theme; no glyph stands in for one (its size at 100%: the map may be zoomed)
      if (width === 1300 && language === "en") {
        const chips = el("div", {}, taskChip({ref: "FIT-1", owner: {name: "x"}}), prChip({ref: "https://git/r/pull/3"}), branchChip({ref: "main"}), gi("handover"), gi("dots"));
        box.append(chips);
        for (const ic of box.querySelectorAll("svg.ic")) { const z = ic.closest(".map-stage") ? mapCurView().k : 1, b0 = ic.getBoundingClientRect(), r = {width: b0.width / z, height: b0.height / z}; if (ic.closest(".map-ov, .map-stage, div") && r.width && (r.width < 10 || r.height < 10)) { bad.push(at + "icon too small " + r.width.toFixed(1) + " in " + (ic.parentNode.className || ic.parentNode.tagName)); break; } }
        if (/[▸▾◆⇄⎇⟳✓✗↗✕⋯✉◎◐ⓘ⏱]/.test(box.textContent)) bad.push(at + "a glyph as text: " + box.textContent.match(/.{0,20}[▸▾◆⇄⎇⟳✓✗↗✕⋯✉◎◐ⓘ⏱]/)[0]);
        chips.remove();
      }
      // CARD-28 (#544): no root; a leaf's name is whole (its marks a sign and a number each), in every theme and language
      if (box.querySelector(".map-stage > .mr") || "r:" in MAP.pos) bad.push(at + "a root");
      for (const nm of box.querySelectorAll(".map-stage > .ms .mn-name")) if (nm.scrollWidth > nm.clientWidth + 1) bad.push(at + "name cut: " + nm.textContent.slice(0, 30));
      for (const mk of box.querySelectorAll(".map-stage > .ms .mn-sh, .map-stage > .ms .mn-bd")) if (!mk.querySelector("svg.ic") || !/^[0-9]*$/.test(mk.textContent.trim())) bad.push(at + "a mark in words: " + mk.textContent);
      if (width === 1300 && fk === "s:a" && !box.querySelector('.map-stage > .ms[data-k="s:b"] .mn-sh')) bad.push(at + "no shared mark on a lit leaf");
      // the leaves stand right of the widest branch, room for the lines between
      const right = Math.max(...Object.keys(MAP.pos).filter(k => k.startsWith("g:")).map(k => MAP.pos[k].x + mapBox(k).w));
      for (const k of Object.keys(MAP.pos)) if (k.startsWith("s:") && MAP.pos[k].x < right + 20) bad.push(at + k + " too near the branches");
      // wide: a branch's three leaves on an arc around it, and its lines leave it from three points, not one
      if (width === 1300 && fk === "s:a") {
        const X = k => MAP.pos[k].x, ys = MAPV.tree.filter(p => p.a === "g:done").map(p => +p.el.getAttribute("d").slice(1).split(/[ ,C]/)[1]);
        if (!(X("s:e") > X("s:d") && X("s:e") > X("s:f"))) bad.push(at + "leaves not on an arc " + [X("s:d"), X("s:e"), X("s:f")]);
        if (new Set(ys.map(Math.round)).size !== 3) bad.push(at + "the branch's lines from one point " + ys);
      }
      if (width === 700 && fk === "s:a") for (const p of MAPV.paths) if (p.a === "s:a" && p.b.startsWith("k:")) {
        const [x, y] = p.el.getAttribute("d").slice(1).split(/[ ,L]/).map(Number), A = MAP.pos["s:a"], B = MAP.pos[p.b];
        if (!(Math.abs(y - (A.y + mapBox("s:a").h)) < 2 && x < B.x)) bad.push(at + p.b + " line " + p.el.getAttribute("d").slice(0, 30));
      }
    }
    // S-22 (#539): a name pinned on the board is the session's name on the map too, and unpinned the agent's again
    applyTheme(THEMES[0]); LANG = "en"; box.style.width = "1300px";
    const leafName = () => (box.querySelector('.map-stage > .mn[data-k="s:c"] .mn-name') || {}).textContent;
    localStorage.setItem("mc.boardPin.c", "Pinned here"); MAPV.root = null; MAPV.nodes.clear(); box.replaceChildren(); draw(); draw();
    const pinned = leafName();
    localStorage.removeItem("mc.boardPin.c"); MAPV.root = null; MAPV.nodes.clear(); box.replaceChildren(); draw(); draw();
    if (pinned !== "Pinned here" || leafName() !== "Upgrade the HTTP client") bad.push("S-22: the pinned name on the map: " + pinned + " / " + leafName());
    const kinds = new Map(); for (const b of bad) { const k = b.replace(/^[^:]*: /, "").split(" ")[0].replace(/:.*/, ":"); if (!kinds.has(k)) kinds.set(k, b); }
    return JSON.stringify([...kinds.values()].concat(bad.length ? [bad.length + " in all"] : [])); })()`, "the map fits");
  if (fit !== "[]") errors.push("the map's text in its boxes in every theme and language (CARD-28, #522): " + fit);
  sock.close();
  console.log(`the map in every theme, 4 languages, wide and narrow: ${errors.length ? errors.length + " errors" : "no errors"}`);
  code = errors.length ? 1 : 0;
} catch (e) {
  errors.push(String(e && e.stack || e));
} finally {
  browser.kill(); server.kill();
  await sleep(300);
  if (errors.length) console.error(errors.join("\n") + "\n--- server ---\n" + serverLog.slice(-3000));
  try { rmSync(home, {recursive: true, force: true}); } catch (_) {}
  process.exit(code);
}
