// The demo board in a real browser. DEMO-3: a Radar row handed over goes to its session, which takes it and works.
// CX-22 (#301): Codex there: its cards, its menu by what it can do, a name and a text that go through Codex (its
// stand-in answers as the real one), and Codex turned off.
// The page in a real browser: the server in an empty home, the board loaded in headless Chrome, then every view,
// every Settings tab, every theme and the task picker. Any uncaught JS error or console error fails the run.
// Run: node tests/browser_smoke.mjs   (Node 22+; Chrome from $CHROME, else the usual install paths; no Chrome: skipped)
import { spawn } from "node:child_process";
import { launch, own } from "../bin/chrome.mjs";
import { SEAM_PATTERNS, seamAnswer } from "./page_seam.mjs";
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
const home = mkdtempSync(join(tmpdir(), "mycenter-codex-"));
own(() => rmSync(home, {recursive: true, force: true}));  // DEMO-15: removed however the run ends
const port = await freePort();
let cdp = await freePort();
while (cdp === port + 1) cdp = await freePort();  // the demo takes the next port for its sources (DEMO-6)
const env = {...process.env, HOME: home, USERPROFILE: home};
for (const k of Object.keys(env)) if (k.startsWith("CLAUDE") || k.startsWith("CODEX")) delete env[k];
const py = process.platform === "win32" ? "python" : "python3";
// the demo board (DEMO-13): its Codex is a stand-in that answers as the real one (#301), its threads in its own world
const server = own(spawn(py, [join(ROOT, "bin", "demo.py"), "--port", String(port), "--dir", join(home, "world")], {cwd: ROOT, env, stdio: ["ignore", "pipe", "pipe"], detached: true}));
let serverLog = ""; server.stdout.on("data", d => serverLog += d); server.stderr.on("data", d => serverLog += d);
const chromeRun = launch(chrome, cdp);  // DEMO-15 (#631): cleaned up however the run ends

const errors = [];
let code = 1;
try {
  for (let i = 0; i < 600; i++) {  // the demo answers once its world is built and indexed (503 until then)
    try { if ((await fetch(`http://127.0.0.1:${port}/api/config`, {signal: AbortSignal.timeout(3000)})).ok) break; } catch (_) {}
    await sleep(100);
  }
  let ws;
  for (let i = 0; i < 600 && !ws; i++) {  // Chrome may take a while to start on a busy CI machine
    await sleep(100);
    try { ws = (await (await fetch(`http://127.0.0.1:${cdp}/json`, {signal: AbortSignal.timeout(3000)})).json()).find(x => x.type === "page")?.webSocketDebuggerUrl; } catch (_) {}
  }
  if (!ws) throw new Error("Chrome did not start");
  const sock = new WebSocket(ws); await new Promise((r, j) => { sock.onopen = r; sock.onerror = j; setTimeout(() => j(new Error("Chrome's page did not connect in 30 s (#594)")), 30000); });
  let id = 0; const pend = new Map();
  sock.onmessage = m => {
    const d = JSON.parse(m.data);
    if (d.method === "Fetch.requestPaused") { const [mm, pp] = seamAnswer(d.params); sock.send(JSON.stringify({id: ++id, method: mm, params: pp})); return; }  // G58: tests/page_seam.mjs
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
  await cmd("Fetch.enable", {patterns: SEAM_PATTERNS});
  await cmd("Page.navigate", {url: `http://127.0.0.1:${port}/`});
  const codex = () => ev(`(typeof LAST !== "undefined" && LAST && LAST.live || []).filter(s => s.agent === "codex").map(s => s.entry.id + "|" + s.host + "|" + s.status + "|" + (s.name || "")).sort().join(" ; ")`, "codex cards");
  let cards = "";
  for (let i = 0; i < 60 && !cards; i++) { await sleep(500); cards = await codex(); }
  const FLAKY = "01a2c0de-0000-7000-8000-000000000101", HTTP = "01a2c0de-0000-7000-8000-000000000102";
  // CX-2, CX-5, DEMO-13: the scenario's two Codex threads are cards: the app's, one done, one working
  const want = `${FLAKY}|app|idle|Flaky checkout test ; ${HTTP}|app|busy|Upgrade the HTTP client`;
  if (cards !== want) errors.push("codex cards (CX-2): " + cards);
  // CARD-40: a real Enter toggles the filter. Space on the same focused control restores every row. The demo's six
  // counts fold into the Filter chip at 1400 px (PANE-7), so this runs on a wider window
  await cmd("Emulation.setDeviceMetricsOverride", {width: 1800, height: 900, deviceScaleFactor: 1, mobile: false});
  await ev("fitViewSw()", "fit the counts");
  if (await ev('document.getElementById("sessCounts").classList.contains("folded")', "counts folded")) errors.push("the counts fold at 1800 px");
  await ev('document.querySelector("#sessCounts [data-lane=busy]").focus()', "focus working count");
  for (const [key, code, num, active] of [["Enter", "Enter", 13, true], [" ", "Space", 32, false]]) {
    for (const type of ["keyDown", "keyUp"])
      await cmd("Input.dispatchKeyEvent", {type, key, code, windowsVirtualKeyCode: num,
        ...(type === "keyDown" ? {text: key === "Enter" ? "\r" : " "} : {})});
    const result = await ev(`(() => {
      const current = document.activeElement, cards = [...document.querySelectorAll("#lSess .v-board")];
      return current.dataset.lane === "busy" && current.getAttribute("aria-pressed") === "${active}" &&
        cards.length > 0 && (${active} ? cards.every(c => c.classList.contains("lane-busy")) : cards.length === LAST.live.length);
    })()`, "keyboard filter " + code);
    if (!result) errors.push("board filter by " + code);
  }
  await cmd("Emulation.setDeviceMetricsOverride", {width: 1400, height: 900, deviceScaleFactor: 1, mobile: false});
  // PANE-12, PANE-13: real files, endpoint, rendered excerpts and passage for both providers.
  const historyView = await ev(`(async () => {
    const wait = () => new Promise(r => setTimeout(r, 100)), names = [];
    openFind();
    try {
      for (const [agent, word] of [["codex", "webhook"], ["claude", "ledger"]]) {
        $("findText").value = "agent:" + agent + " from:agent " + word;
        findStart();
        for (let i = 0; i < 120 && !$("findRows").querySelector(".find-row"); i++) await wait();
        const match = $("findRows").querySelector(".find-row");
        if (!match) return $("findStatus").textContent;
        match.click();
        for (let i = 0; i < 120 && !$("findDetail").querySelector(".matched mark"); i++) await wait();
        const text = $("findDetail").querySelector(".matched");
        if (!text || !text.textContent.toLowerCase().includes(word)) return "missing passage " + agent;
        names.push(text.querySelector("small").textContent.split(" · ")[0]);
        findBack();
      }
      return names.join();
    } finally { $("dFind").close(); }
  })()`, "history");
  if (historyView !== "Codex,Claude") errors.push("history (PANE-12, PANE-13): " + historyView);
  // AG-3, CX-7: the card's menu is what Codex can do in its app: open, reply, rename, take off the board, its color
  // (the board keeps it, #438); no model or compact (the properties)
  const menu = await ev(`(() => { const s = LAST.live.find(x => x.entry.id === "${FLAKY}"), b = document.createElement("button"); document.body.append(b);
      cardMenu(s, b); const m = document.querySelector(".cm-menu"), items = [...m.querySelectorAll(".cm-item, .cm-pick")].map(x => x.firstChild.textContent);
      const r = [items.includes(t("cmOpen", "Codex")), items.includes(t("cmReply", "Codex")), items.includes(t("cmRename")), items.includes(t("cmClose")),
        !!m.querySelector(".cm-colors"), items.includes(t("cmProps")) /* #653: its task and notes, for every agent */].join(); closeChipMenu(); b.remove(); return r; })()`, "codex menu");
  if (menu !== "true,true,true,true,true,true") errors.push("codex card menu (CX-7): " + menu);
  // CX-21: a name given on the board goes to Codex's own store and comes back from it
  await ev(`api("/api/props", {sid: "${FLAKY}", name: "Checkout race"})`, "rename");
  let named = "";
  for (let i = 0; i < 40 && !named.includes("Checkout race"); i++) { await sleep(500); await ev("refresh()", "refresh"); named = await codex(); }
  if (!named.includes(`${FLAKY}|app|idle|Checkout race`)) errors.push("codex rename (CX-21): " + named);
  // CX-8: Ask into a Codex session goes through Codex's queue: the app runs it, a turn starts, the card works
  const asked = await ev(`api("/api/reply", {sid: "${FLAKY}", text: "Open the PR"}).then(r => r.result || "ok", x => "error: " + x.message)`, "ask");
  let busy = "";
  for (let i = 0; i < 40 && !busy.includes(`${FLAKY}|app|busy`); i++) { await sleep(500); await ev("refresh()", "refresh"); busy = await codex(); }
  if (!busy.includes(`${FLAKY}|app|busy`)) errors.push("ask into codex (CX-8): " + asked + " ; " + busy);
  const said = await ev(`(LAST.live.find(x => x.entry.id === "${FLAKY}") || {entry: {}}).entry.last_prompt`, "asked text");
  if (said !== "Open the PR") errors.push("ask into codex (CX-8), the card's last prompt: " + said);
  // DEMO-3, W-1: "Hand over" on a Radar row gives its session the task; the session takes it and works
  const handed = await ev(`(() => { const row = [...document.querySelectorAll("#lNeeds .rs-row")].find(r => (r.querySelector(".pk-key") || {}).textContent === "PAY-405" && /Idempotency/.test(r.textContent));
      if (!row) return "no row"; row.dispatchEvent(new MouseEvent("mouseenter"));
      const b = [...row.querySelectorAll(".rs-hover button")].find(x => x.textContent === t("rsHand")); if (!b) return "no button"; b.click(); return "ok"; })()`, "hand over");
  const pay = () => ev(`(() => { const s = LAST.live.find(x => /^PAY-405/.test(x.name || "")); return s ? s.status + "|" + (s.entry.last_prompt || "").slice(0, 40) : "none"; })()`, "PAY-405");
  let took = "";
  for (let i = 0; i < 40 && !took.startsWith("busy|"); i++) { await sleep(500); await ev("refresh()", "refresh"); took = await pay(); }
  if (handed !== "ok" || !took.startsWith("busy|") || /double click on Refund/.test(took)) errors.push("hand over (DEMO-3): " + handed + " ; " + took);
  // REC-7a: PAY-412's pull request #318 is in work while its session works; idle, its recap waiting for Maya, it is
  // under "Waiting for people", and its menu says so; waiting for CI, under "Waiting for builds and tests". All in one
  // evaluation: the page's own refresh would bring the real status back between two
  const PAY412 = "d0000001-0000-4000-8000-000000000412";
  // The initial PR read may precede the demo source. Allow a full 15 s polling cycle plus
  // scheduling slack. Wait for the real row without forcing a refresh or seeding the feed.
  const readyBy = Date.now() + 25000;
  while (!await ev(`radarList("work").some(o => o.sid === "${PAY412}")`, "PR feed ready")) {
    if (Date.now() >= readyBy) throw new Error("Radar did not receive the working PR within 25 seconds");
    await sleep(200);
  }
  const tails = await ev(`(() => { ["work", "people", "build"].forEach(k => RS_TAILS.add(k));
      const s = LAST.live.find(x => x.entry.id === "${PAY412}"), w = LAST.radar.work.find(x => x.sid === "${PAY412}");
      const where = () => { renderInbox(); const t = [...document.querySelectorAll("#rsTails .rs-tail")].find(x => [...x.querySelectorAll(".rs-row")].some(r => /#318/.test(r.textContent)));
        const o = radarList("work").map(o => ({...o, inWork: true, waitOn: rsWaitOn(o)})).find(o => o.sid === "${PAY412}");
        return (t ? t.dataset.mk : "none") + "|" + (o ? rsWhyLine(o).textContent : "no row"); };
      const was = [s.status, w && JSON.stringify(w.wait), s.lane], out = [where()];
      s.status = "idle"; s.lane = "done"; out.push(where());  // M-0k: idle as the server says it, its lane too
      w.wait = {on: "build", who: "CI"}; out.push(where());
      s.status = was[0]; s.lane = was[2]; w.wait = JSON.parse(was[1] || "null"); renderInbox(); return out.join(" ; "); })()`, "waiting tails");
  const tw = (tails || "").split(" ; ");
  if (!(tw.length === 3 && tw[0].startsWith("tail:work|") && /works on it/.test(tw[0]) && tw[1].startsWith("tail:people|") && /waits for Maya/.test(tw[1])
        && /Waiting for people/.test(tw[1]) && tw[2].startsWith("tail:build|") && /waits for CI/.test(tw[2])))
    errors.push("waiting for people or builds (REC-7a): " + tails);
  // RAD-11g (#315): with a live session on a row, the closed ones fold under "Earlier sessions (N)"; a click unfolds them
  const fold = await ev(`(() => { const o0 = radarRows().find(o => ((o.m || {}).sessions || []).some(s => s.live)); if (!o0) return "no row";
      const o = {...o0, m: {...o0.m, sessions: [...o0.m.sessions, {sid: "closed-1", name: "Old review", live: false}]}};
      const b = document.createElement("button"); document.body.append(b); rsMenu(o, b);
      const m = document.querySelector(".cm-menu"), txt = () => [...m.querySelectorAll(".cm-item")].map(x => x.textContent);
      const before = txt(), more = m.querySelector(".cm-earlier"); if (more) more.click();
      const after = txt(); closeChipMenu(); b.remove();
      return [before.some(x => /Old review/.test(x)), !!more && more.textContent === t("rsEarlier", o.m.sessions.filter(s => !s.live).length), after.some(x => x === "↻ Old review")].join(); })()`, "earlier sessions");
  if (fold !== "false,true,true") errors.push("earlier sessions fold (RAD-11g): " + fold);
  // PR-10: my pull request that waits for me says my part apart from what comes after it
  const part = await ev(`(() => { const pr = {role: "author", category: "me", reasons: [{code: "threads", n: 7, who: ["jdoe"]},
      {code: "merge_check", text: "x must approve", then: true}, {code: "waiting", who: ["Leo", "Sam"], then: true}]};
      const one = {...pr, reasons: [pr.reasons[0]]};
      return [prRowReasons(pr).join(" | "), prRowReasons(one).join(" | ")].join(" ;; "); })()`, "your part");
  if (part !== "Your part: Unanswered threads: 7 (jdoe) | Then: a review from Leo, Sam ;; Unanswered threads: 7 (jdoe)")
    errors.push("my part, then (PR-10): " + part);
  // SRC-13, SRC-14 (#469, #470): "My pull requests" reads Bitbucket, GitHub and GitLab, each by its own query, with no
  // error; its pills say whom each waits for, and a row says why in the Radar's words
  let myPrs = "";
  for (let i = 0; i < 60; i++) {
    myPrs = await ev(`api("/api/feed/lists").then(d => { const g = k => (d.items || []).find(x => x.key === k) || {};
      const row = it => it.pr ? ibFeed("lists", it).sub.startsWith(prCatLabel(it.pr) + " · ") : false;
      return [(d.errors || []).join(" ") || "-", ["payments-api#318", "payments-sdk#47", "infra!3"].map(k => (g(k).group || "").split(":")[1]).join(),
        (g("payments-api#320").group || "").split(":")[1], row(g("payments-api#320"))].join("|"); })`, "my pull requests");
    if (myPrs === "-|pr-me,pr-me,pr-me|pr-others|true") break;
    await sleep(1000);
  }
  if (myPrs !== "-|pr-me,pr-me,pr-me|pr-others|true") errors.push("My pull requests (SRC-14): " + myPrs);
  // RAD-20 (#476): on the screen: the list is under the Radar, folded with its count; open, its pills are groups with
  // their rows, and a row says whom it waits for
  let onScreen = "";
  for (let i = 0; i < 30; i++) {
    onScreen = await ev(`(async () => { await loadFeeds(); renderInbox();
      const tail = () => document.querySelector('.rs-tail[data-mk="tail:list:My pull requests"]');
      if (!tail()) return "no list under the Radar";
      const n = tail().querySelector(".rs-tail-h .n").textContent;
      if (!tail().classList.contains("open")) tail().querySelector(".rs-tail-h").click();
      const T = tail(), pills = [...T.querySelectorAll(".rs-pill")].map(p => p.firstChild.textContent);
      const row = [...T.querySelectorAll(".rs-row")].find(r => r.querySelector(".pk-key") && r.querySelector(".pk-key").textContent.includes("320"));
      return [n > 3, pills.join(","), !!row && row.querySelector(".rs-l2").textContent.startsWith(prCatLabel(Radar.feed("lists").items.find(x => x.key === "payments-api#320").pr) + " · ")].join("|"); })()`, "lists on screen");
    if (onScreen === "true|waiting for me,waiting for others|true") break;
    await sleep(1000);
  }
  if (onScreen !== "true|waiting for me,waiting for others|true") errors.push("lists under the Radar (RAD-20): " + onScreen);
  // RAD-20: within a pill, what has news comes before what is quiet (the newest item made quiet goes last); a rule for
  // all lists that hides an item hides it in its list too; the search counts a list's hits
  const listOrder = await ev(`(() => { const L = Radar.feed("lists"), by = {};
    for (const it of L.items) (by[it.group] = by[it.group] || []).push(it);
    const g = Object.keys(by).find(k => by[k].length > 1), xs = by[g].sort((a, b) => Date.parse(b.when) - Date.parse(a.when));
    const top = g.split(":")[0]; RS_TAILS.add("list:" + L.labels[top]);
    const keys = () => [...document.querySelectorAll('.rs-tail[data-mk="tail:list:' + L.labels[top] + '"] .rs-row')].map(r => [r.dataset.mk, r.classList.contains("rs-quiet")]);
    const did = it => "f:lists:" + it.id;
    xs[0].quiet = true; renderInbox();
    const rows = keys().filter(([k]) => xs.some(it => did(it) === k)), last = rows[rows.length - 1];
    const order = last[0] === did(xs[0]) && last[1];
    xs[0].quiet = false;
    xs[1].attn = {action: "hide"}; renderInbox(); const hidden = !keys().some(([k]) => k === did(xs[1])); xs[1].attn = null;
    // the search: an item no one but its list holds (nothing found with the lists off) is counted with them on
    const count = (it, on) => { L.enabled = on; $("q").value = it.key; renderInbox(); return SEARCH.inbox; };
    const only = L.items.filter(it => !it.urgent).find(it => count(it, false) === 0);
    const n = only ? count(only, true) : -1;
    L.enabled = true; $("q").value = ""; renderInbox();
    return [order, hidden, n > 0].join("|"); })()`, "list order");
  if (listOrder !== "true|true|true") errors.push("lists: news first, hidden, searched (RAD-20): " + listOrder);
  // RAD-21 (#477): the tails are built-in lists: renamed, moved below a list, removed in Settings, the Radar follows; a
  // built-in has a name and rules only; a removed one is offered back by the ready-made lists
  const tailsAsLists = await ev(`(async () => {
    const pause = ms => new Promise(r => setTimeout(r, ms));
    await refresh(); renderInbox();
    const keys = () => [...document.querySelectorAll("#rsTails > .rs-tail")].map(x => x.dataset.mk);
    // a row past the strip's end (the demo has none): "+N" by the count while "Waiting long" is there, none once removed
    const plusN = () => { const e = (LAST.radar.top || []).find(x => x.kind !== "cal"); if (e) e.old = true; renderInbox(); return !!document.querySelector("#nNeeds .n-long"); };
    const hadN = plusN(); await refresh(); renderInbox();
    const before = keys();
    const k = before.map(x => x.slice(5)).find(x => !x.startsWith("list:") && x !== "long");
    await openSettings("lists");
    const L = SWORK.lists, b = L.find(x => x.builtin === k);
    const item = [...document.querySelectorAll("#sBody details.sitem")].find(d => d.querySelector(".s-title").textContent === tailName(k));
    const fields = item ? item.querySelectorAll(".sfield").length : -1;
    b.title = "Renamed tail";
    const [m] = L.splice(L.findIndex(x => x.title === "My pull requests"), 1); L.unshift(m);
    L.find(x => x.builtin === "long").removed = true;
    await saveSettings(); if ($("dSettings").open) await saveSettings();
    for (let i = 0; i < 30 && keys()[0] !== "tail:list:My pull requests"; i++) { await pause(500); await refresh(); renderInbox(); }
    const after = keys(), head = document.querySelector('.rs-tail[data-mk="tail:' + k + '"] .rs-tail-name');
    await openSettings("lists");
    const keep = api, host = el("div"); document.body.append(host);
    let back = "none";
    try {
      api = async path => path === "/api/lists/choices" ? {items: [], errors: [], presets: []} : {};
      await readyPanel(SWORK.lists, () => { const p = READY.get(SWORK.lists); if (p) host.replaceChildren(p); });
      const lab = [...host.querySelectorAll(".rd-item")].find(x => x.querySelector("b").textContent === tailName("long"));
      if (lab) { const c = lab.querySelector("input"); c.checked = true; c.onchange();
        [...host.querySelectorAll("button")].find(x => x.textContent === t("rdAdd", 1)).click();
        back = String(!SWORK.lists.find(x => x.builtin === "long").removed); }
    } finally { api = keep; host.remove(); $("dSettings").open && $("dSettings").close(); }
    const noN = !plusN(); await refresh(); renderInbox();
    return [before.length > 1, hadN, fields, after[0], head && head.textContent, after.includes("tail:long"), noN, back].join("|"); })()`, "tails as lists");
  if (tailsAsLists !== "true|true|2|tail:list:My pull requests|Renamed tail|false|true|true") errors.push("the tails as built-in lists (RAD-21): " + tailsAsLists);
  // RAD-21: a built-in's rules: its rows in the pills they name, own pill first; what they hide is not there, nor counted
  const tailPills = await ev(`(() => {
    const tail = () => [...document.querySelectorAll("#rsTails > .rs-tail")].find(x => !x.dataset.mk.startsWith("tail:list:") && x.querySelectorAll(".rs-row").length + +x.querySelector(".n").textContent > 1);
    renderInbox();
    let T = tail(); if (!T) return "no tail with two rows";
    const k = T.dataset.mk.slice(5); RS_TAILS.add(k); renderInbox(); T = tail();
    const dids = [...T.querySelectorAll(".rs-row")].map(r => r.dataset.mk), n = dids.length;
    LAST.radar.tail_pills = {[k]: {[dids[0]]: "Pill X", [dids[1]]: "hide"}}; renderInbox();
    const U = document.querySelector('.rs-tail[data-mk="tail:' + k + '"]');
    const pills = [...U.querySelectorAll(".rs-pill")].map(p => p.firstChild.textContent), rows = [...U.querySelectorAll(".rs-row")].map(r => r.dataset.mk);
    const out = [pills[pills.length - 1], rows.includes(dids[1]), +U.querySelector(".rs-tail-h .n").textContent === n - 1, rows[rows.length - 1] === dids[0]].join("|");
    LAST.radar.tail_pills = {}; renderInbox(); return out; })()`, "tail pills");
  if (tailPills !== "Pill X|false|true|true") errors.push("a built-in list's pills (RAD-21): " + tailPills);
  // CX-1: Codex turned off in Settings: its cards go
  await ev(`(async () => { await openSettings("sessions"); setP(SWORK, "codex.on", false); await saveSettings(); if ($("dSettings").open) await saveSettings(); })()`, "codex off");
  let off = "x";
  for (let i = 0; i < 40 && off; i++) { await sleep(500); await ev("refresh()", "refresh"); off = await codex(); }
  if (off) errors.push("codex off (CX-1): its cards stay: " + off);
  code = errors.length ? 1 : 0;
} catch (x) {
  errors.push("crashed: " + (x.stack || x));
} finally {
  chromeRun.close();
  try { process.kill(-server.pid, "SIGTERM"); } catch (_) { server.kill(); }
  await sleep(500);
  rmSync(home, {recursive: true, force: true});
}
console.log(errors.length ? "the demo board: " + errors.length + " error(s)\n" + errors.join("\n") + (errors.length ? "\n--- demo log ---\n" + serverLog.slice(-3000) : "") : "the demo board (hand over; waiting tails; your part; earlier sessions; Codex: cards, menu, rename, ask, off): no errors");
process.exit(errors.length ? 1 : code);
