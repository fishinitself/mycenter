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
const home = mkdtempSync(join(tmpdir(), "mycenter-smoke-"));
own(() => rmSync(home, {recursive: true, force: true}));  // DEMO-15: removed however the run ends
const port = await freePort(), cdp = await freePort();
const env = {...process.env, HOME: home, USERPROFILE: home, MYCENTER_HOME: join(home, "data"), MYCENTER_PORT: String(port),
  MYCENTER_CLAUDE_CLI: join(home, "no-claude")};  // #462: the real claude is not asked for its models
for (const k of Object.keys(env)) if (k.startsWith("CLAUDE")) delete env[k];
const py = process.platform === "win32" ? "python" : "python3";
const server = own(spawn(py, [join(ROOT, "server.py")], {cwd: ROOT, env, stdio: ["ignore", "pipe", "pipe"]}));
let serverLog = ""; server.stdout.on("data", d => serverLog += d); server.stderr.on("data", d => serverLog += d);
const chromeRun = launch(chrome, cdp);  // DEMO-15 (#631): cleaned up however the run ends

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
  let id = 0, flipView = false, onPaused = null; const pend = new Map();
  sock.onmessage = m => {
    const d = JSON.parse(m.data);
    if (d.method === "Debugger.paused") { if (onPaused) onPaused(d.params); return; }  // #838: a hung step's stack
    if (d.method === "Fetch.requestPaused" && flipView) {  // #760: the stored view changes after the first paint, before the modules run
      flipView = false; sock.send(JSON.stringify({id: ++id, method: "Runtime.evaluate", params: {expression: "localStorage.setItem('mc.view', 'board')"}}));
    }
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
    const i = ++id, t = setTimeout(async () => {
      pend.delete(i);
      // #594: what the page still waits for: its requests to the server with no answer yet
      const w = await new Promise(r => { const k = ++id; pend.set(k, r); sock.send(JSON.stringify({id: k, method: "Runtime.evaluate", params: {expression: "JSON.stringify([...(window.__pending || new Map()).entries()].map(([u, at]) => u + ' ' + Math.round((performance.now() - at) / 1000) + ' s'))", returnByValue: true}})); setTimeout(() => r(null), 3000); });
      // #838: no answer even to that: the page's script runs and never stops; the debugger stops it and names where
      const stack = w ? null : await new Promise(r => { onPaused = p => r(p.callFrames.slice(0, 8).map(f =>
        `${f.functionName || "(anonymous)"} ${(f.url || "").split("/").pop()}:${f.location.lineNumber + 1}`).join(" < "));
        sock.send(JSON.stringify({id: ++id, method: "Debugger.pause"})); setTimeout(() => r(null), 5000); });
      j(new Error(`step "${what}" got no answer in ${STEP_MS / 1000} s (#594); the page waits for: ${w?.result?.result?.value || (stack ? "nothing: its script runs at " + stack : "?")}`));
    }, STEP_MS);
    pend.set(i, d => { clearTimeout(t); r(d); });
    sock.send(JSON.stringify({id: i, method, params}));
  });
  sock.onclose = () => { for (const f of pend.values()) f({result: {exceptionDetails: {text: "the browser's page closed (#594)"}}}); pend.clear(); };
  const ev = async (expr, what) => {
    const t0 = Date.now(); if (TRACE) process.stderr.write(`→ ${what || "?"}\n`);
    // #594: a step starts when the board's own refresh is not under way, so a step that changes api gets its own answer
    if (what && what !== "page ready") await cmd("Runtime.evaluate", {expression: "typeof stateGet === 'function' && stateGet.p ? stateGet.p.then(() => 1, () => 1) : 1", awaitPromise: true}, "settle before " + what);
    const r = await cmd("Runtime.evaluate", {expression: expr, awaitPromise: true, returnByValue: true}, what || expr.slice(0, 60));
    if (TRACE) process.stderr.write(`  ${what || "?"}: ${Date.now() - t0} ms\n`);
    if (r.result?.exceptionDetails) errors.push(what + ": " + (r.result.exceptionDetails.exception?.description || r.result.exceptionDetails.text));
    return r.result?.result?.value;
  };
  await cmd("Runtime.enable"); await cmd("Log.enable"); await cmd("Page.enable");
  await cmd("Debugger.enable");  // #838: so a hung script can be stopped and its place named (the pause needs it on before)
  // #594: the page's requests that have no answer yet, by URL and body, so a hung step names what it waits for
  await cmd("Page.addScriptToEvaluateOnNewDocument", {source: `window.__pending = new Map(); { const f0 = window.fetch; let n = 0;
    window.fetch = function (u, o) { const k = (++n) + " " + String(u && u.url || u) + " " + String(o && o.body || "").slice(0, 80); window.__pending.set(k, performance.now());
      return f0.apply(this, arguments).finally(() => window.__pending.delete(k)); }; }`});
  await cmd("Emulation.setDeviceMetricsOverride", {width: 1400, height: 900, deviceScaleFactor: 1, mobile: false});
  // G58 (#735): the page as the board serves it, with nothing of the tests' in it: its modules run, the board draws its
  // panes and asks for the state, and nothing fails; then the same page again with the tests' seam (page_seam.mjs)
  await cmd("Page.navigate", {url: `http://127.0.0.1:${port}/`});
  let plain = false;
  for (let i = 0; i < 300 && !(plain = await ev("document.readyState === 'complete' && !!document.querySelector('#panelTools button') && performance.getEntriesByType('resource').some(e => /\\/api\\/state/.test(e.name))", "page ready")); i++) await sleep(100);
  if (!plain) errors.push("the page as served did not start: no pane buttons or no state asked for");
  if (await ev("typeof LAST + typeof api + typeof Radar", "page ready") !== "undefinedundefinedundefined") errors.push("the page's names are globals without the tests' seam: the scripts are not modules");
  await cmd("Fetch.enable", {patterns: SEAM_PATTERNS});
  await cmd("Page.navigate", {url: `http://127.0.0.1:${port}/`});
  for (let i = 0; i < 300 && !(await ev("typeof LAST !== 'undefined' && !!LAST && document.readyState === 'complete'", "page ready")); i++) await sleep(100);
  {  // #760: VIEW starts as the view index.html painted, even if the stored one changes while the modules load
    await ev("localStorage.setItem('mc.view', 'map'), 1", "page ready");
    flipView = true;
    await cmd("Page.navigate", {url: `http://127.0.0.1:${port}/`});
    for (let i = 0; i < 300 && !(await ev("typeof LAST !== 'undefined' && !!LAST && document.readyState === 'complete'", "page ready")); i++) await sleep(100);
    const snap = await ev("[VIEW, document.documentElement.dataset.view, localStorage.getItem('mc.view')].join()", "page ready");
    if (snap !== "map,map,board") errors.push("VIEW is not the painted view (#760): " + snap);
    await ev("setView('board'), 1", "page ready");
  }
  const title = await ev("document.querySelector('h1') && document.querySelector('h1').textContent", "title");
  if (title !== "MY CENTER") errors.push("the page did not render its header: " + title);
  // PANE-11, PANE-13: new profiles start on Board. The search overlay leaves the board in place.
  const finder = await ev(`(async () => {
    const original = api, wait = ms => new Promise(r => setTimeout(r, ms)), checks = [], calls = [];
    const key = (node, k) => node.dispatchEvent(new KeyboardEvent("keydown", {key: k, bubbles: true}));
    const answer = {scope:"archived", sid:"test", agent:"claude", caps:["fork", "resume"], mid:4, title:"Closed", role:"agent", count:2, snippet:"Find <img> here"};  // M-0l: as history.py sends it
    try {
      checks.push(VIEW === "board" && document.querySelector(".viewsw button").id === "vBoard",
        !document.querySelector('[data-sec="arch"]').getClientRects().length);
      api = async (path, body) => {
        if (path === "/api/tasks") return {groups:[{issues:[{key:"TEST-1",summary:"Example", status:"Open"}]}]};
        if (path !== "/api/history") return original(path, body);
        calls.push(body);
        if (body.sid) return {mid:4, messages:[{role:"me", mid:3, body:"previous"}, {role:"agent",mid:4,body:"Find <img> here"}]};
        if (body.q === "slow") await wait(350);
        if (body.q === "empty") return {items:[], total:0};
        if (body.q === "many") return {items:Array(35).fill(answer), total:35};
        return {items:[answer, {...answer, title:body.q || "Other",sid:"next"}], total:2};
      };
      openFind("archived"); await wait(60);
      checks.push($("dFind").open, calls[0].scope === "archived");
      const input = $("findText");
      const font = node => { const s = getComputedStyle(node); return [s.fontFamily, s.fontSize, s.fontWeight].join(); };
      const picker = el("div", {class:"pk-row"}, el("span", {class:"pk-key"}));
      document.body.append(picker);
      checks.push(font(input) === font($("jKey")), font($("findTitle")) === font($("nSess").closest("h2")),
        font(document.querySelector(".find-row strong")) === font(picker.firstChild));
      picker.remove();
      const bounds = () => [$("dFind"), input, $("findToggle")].map(node => {
        const {x,y,width,height} = node.getBoundingClientRect();
        return [x,y,width,height].join();
      }).join("|");
      const initial = bounds();
      input.value = "many"; input.dispatchEvent(new Event("input"));
      key(input, "Enter");
      checks.push(bounds() === initial, $("findRows").inert, $("findDetail").hidden, !!$("findRows").querySelector(".find-row"));
      await wait(260);
      checks.push(bounds() === initial, $("findRows").querySelectorAll(".find-row").length === 35);
      input.value = "empty"; input.dispatchEvent(new Event("input")); await wait(260);
      checks.push(bounds() === initial, !$("findRows").childElementCount);
      input.value = "slow"; findStart(); await wait(40);
      checks.push(bounds() === initial);
      input.value = "Find"; findStart(); await wait(450);
      checks.push(!$("q").value && !document.body.classList.contains("q-on"),
        $("findRows").textContent.includes("Find") && !$("findRows").textContent.includes("slow"),
        !!$("findRows").querySelector("mark"), !$("findRows").querySelector("img"));
      key(input, "ArrowDown"); key(input, "Enter"); await wait(50);
      checks.push(calls.at(-1).sid === "next", $("findDetail").textContent.includes("previous"),
        !!$("findDetail").querySelector(".matched mark"), !$("findDetail").querySelector("img"));
      $("findDetail").querySelector(".find-nav button").click();
      checks.push(!$("findRows").hidden && input.value === "Find", $("findRows").querySelectorAll(".find-line > button:not(.find-row), .find-line > .resume-or-hand").length === 2);
      input.value = ""; findScope("tasks"); await wait(60);
      checks.push($("findRows").textContent.includes("Example"));
      // TEAMS-6: a Teams row has Reply; the page only passes the text on: the server asks the system's dialog
      {
        const row = ibFeed("teams", {id: "19:a", kind: "teams", type: "chat", src: "teams", key: "@Bob", where: "@Bob", title: "can you look?", to: {chat: "19:a"}});
        const reply = row.actions.find(b => b && b.textContent === t("teamsReply"));
        const sent = [];
        const keep = api;
        api = async (path, body) => path === "/api/teams/send" ? (sent.push(body), {sent: false}) : keep(path, body);
        reply?.click(); await wait(20);
        const open = $("dTeamsReply").open, to = $("trTo").textContent;
        $("trText").value = "on it"; $("trSend").click(); await wait(30);
        api = keep; $("dTeamsReply").close();
        checks.push(!!reply, open, to.includes("@Bob"), sent.length === 1 && sent[0].id === "19:a" && sent[0].text === "on it",
          !ibFeed("slack", {id: "s", kind: "slack", to: {chat: "x"}}).actions.some(b => b && b.textContent === t("teamsReply")));
        // TEAMS-8 (#507): its menu opens it in Teams (the app's link when the server gave one), not "the issue", and replies
        const app = ibFeed("teams", {id: "19:a", kind: "teams", type: "chat", src: "teams", key: "@Bob", url: "https://teams.microsoft.com/l/chat/1", app_url: "msteams:/l/chat/1", to: {chat: "19:a"}});
        const slack = ibFeed("slack", {id: "s", kind: "slack", type: "chat", src: "slack", key: "#x", to: {chat: "x"}});
        checks.push(app.m.open === "rsOpenTeams" && app.url === "msteams:/l/chat/1" && typeof app.m.reply === "function",
          slack.m.open === "rsOpenItem" && !slack.m.reply);  // M-0d (#626): a Slack message is a chat, not an issue
        // TEAMS-13 (#509): Write in Teams… only while a sign-in has New chats on; the person from the directory, then the
        // text; the page passes both on and the server asks the system's dialog
        {
          const keepF = Radar.feed("teams"), calls = [];
          Radar.setFeed("teams", {enabled: true, items: [], errors: [], groups: [], write: []}); renderInbox();
          const hidden = $("bTeamsWrite").hidden;
          Radar.setFeed("teams", {enabled: true, items: [], errors: [], groups: [], write: [{inst: 0, name: "Work"}]}); renderInbox();
          const shown = !$("bTeamsWrite").hidden;
          api = async (path, body) => (path.startsWith("/api/teams/") && calls.push([path, body]), path === "/api/teams/people"
            ? {people: [{id: "u1", name: "Pat Doe", mail: "pat@example.test", title: "QA"}]} : path === "/api/teams/write" ? {sent: false} : keep(path, body));
          $("bTeamsWrite").click(); await wait(20);
          const opened = $("dTeamsWrite").open, sendOff = $("twSend").disabled;
          $("twWho").value = "Pat"; $("twWho").oninput();
          for (let i = 0; i < 40 && !$("twPeople").querySelector("button"); i++) await wait(50);  // 300 ms of typing, then the answer
          $("twPeople").querySelector("button")?.click(); await wait(10);
          const to = $("twTo").textContent;
          $("twText").value = "hello"; $("twSend").click();
          for (let i = 0; i < 40 && calls.length < 2; i++) await wait(50);
          api = keep; $("dTeamsWrite").close(); Radar.setFeed("teams", keepF); renderInbox();
          checks.push(hidden && shown, opened && sendOff, to.includes("Pat Doe <pat@example.test>"),
            JSON.stringify(calls) === JSON.stringify([["/api/teams/people", {inst: 0, q: "Pat"}], ["/api/teams/write", {inst: 0, user: "u1", text: "hello"}]]));
        }
      }
      // AG-8 (#466): one split button: "+ session" with one agent on; with two, "+ Claude session" and its ▾, whose menu
      // switches the agent for new work; no switch apart from it that reads as a filter of the list
      {
        const keepCfg = CFG, keep = api, sent = [];
        CFG = {...keepCfg, agents_on: ["claude"], agent: "claude"}; paintAgentSw();
        const one = $("bNewAgent").hidden && $("bNew").textContent === t("newSession");
        CFG = {...keepCfg, agents_on: ["claude", "codex"], agent: "claude"}; paintAgentSw();
        const named = $("bNew").textContent === t("newSessionOf") && $("bNew").textContent.includes("Claude") && !$("bNewAgent").hidden
          && $("bNewAgent").parentElement === $("bNew").parentElement && !document.getElementById("agentSw");
        const r1 = $("bNew").getBoundingClientRect(), r2 = $("bNewAgent").getBoundingClientRect(), joined = Math.abs(r2.left - r1.right) < 1.5;
        api = async (path, body) => { sent.push([path, body]); return path === "/api/config" ? {...CFG, agent: "codex"} : {ok: true}; };
        $("bNewAgent").click();
        const items = [...document.querySelectorAll(".cm-menu .cm-item")], marked = items.map(b => (b.querySelector(".pm-check svg.gi") ? "✓" : "") + b.textContent);  // #529: the mark is drawn
        items[1].click(); await wait(150);
        const now = $("bNew").textContent.includes("Codex");
        api = keep; CFG = keepCfg; paintAgentSw();
        checks.push(one, named, joined, marked.join("|") === "✓" + t("agName_claude") + "|" + t("agName_codex"),
          sent.some(([p, b]) => p === "/api/agent" && b.agent === "codex"), now);
      }
      // AG-8 (#431): hand over to the other agent: the new-session window for it, in the folder, with a draft to edit
      {
        const keepCfg = CFG, keep = api, sent = [];
        CFG = {...keepCfg, agents_on: ["claude", "codex"]};
        handOver({agent: "claude", name: "Retry payments", focus: "retry card payments", registry_cwd: "/w/pay",
          entry: {id: "c1", branch: "retry", last_text: "Tests green, PR next.", path: "/h/.claude/projects/x/c1.jsonl"}}, "codex");
        const open = $("dNew").open, draft = $("nPrompt").value, cwd = $("nCwd").value, sum = $("nSum").textContent;
        api = async (path, body) => { sent.push([path, body]); return {sid: "x1"}; };
        $("nGo").click(); await wait(60);
        api = keep; $("dNew").open && $("dNew").close();
        const tag = archCard({id: "a1", agent: "codex", title: "Old", last_ts: new Date().toISOString(), short: "w", notes: [], caps: []}).querySelector(".agenttag");
        const noTag = archCard({id: "a2", agent: null, title: "Old", last_ts: new Date().toISOString(), short: "w", notes: [], caps: []}).querySelector(".agenttag");
        CFG = keepCfg;
        checks.push(open, cwd === "/w/pay", draft.includes("retry card payments") && draft.includes("retry") && draft.includes("Tests green") && draft.includes("c1.jsonl"),
          sum.includes("Codex"), sent.some(([p, b]) => p === "/api/new" && b.agent === "codex" && b.cwd === "/w/pay" && b.prompt === draft),
          !!tag && tag.textContent === "Codex", !noTag);
        openBlank(); $("dNew").close();
        checks.push($("nGo").dataset.agent === "");
      }
      // PR-11 (#433): an answer with an approval says so, and "can be merged" when nothing else stands in the way
      {
        const ok = {src: "BB", id: 285, reasons: [{code: "replied_ok", n: 1, who: ["Leo"]}, {code: "approved", who: ["Leo"], then: true}]};
        const more = {src: "BB", id: 286, reasons: [{code: "replied_ok", n: 1, who: ["Leo"]}, {code: "ci_failed"}]};
        checks.push(prShort(ok) === "#285: " + t("s_replied_ok", "Leo") + ", " + t("s_then_merge"),
          !prShort(more).includes(t("s_then_merge")), prReason(ok.reasons[0]) === t("r_replied_ok", "Leo"));
      }
      // S-3 (#437): a session with no color of its own still has a colored edge, the same each time
      {
        const vals = Object.values(COLORS), a = colorOf({id: "01a299fe-d811"}), b = colorOf({id: "01a299fe-d812"});
        checks.push(vals.includes(a), a === colorOf({id: "01a299fe-d811"}), colorOf({id: "x", color: "red"}) === COLORS.red, vals.includes(b));
        checks.push(a === COLORS.red && b === COLORS.blue);  // #438: the server's fallback_color gives the same (test_codex.Colors)
      }
      // CX-24: a Codex session whose terminal closed on a question: a click resumes it, no "no terminal tab"
      {
        const calls = [], keep = api;
        api = async (path, body) => { calls.push([path, body]); return {ok: true}; };
        await goTo({orphan: true, tty: null, host: "other", name: "Review PR", entry: {id: "t9"}}); await wait(30);
        api = keep;
        checks.push(calls.some(([p, b]) => p === "/api/resume" && b.sid === "t9"), labelText({code: "noterm"}) === t("lbl_noterm"));
      }
      // PANE-11: a recap found is headed by its task and opens its session (a closed one: Resume)
      const keptRecaps = LAST.recaps;
      LAST.recaps = [{sid: "rc-gone", name: "Older name", task: "Current task", done: "did a step", next: "", at: Date.now() / 1000}];
      input.value = "Current"; findScope("recaps"); await wait(80);
      const found = [...$("findRows").querySelectorAll(".find-row")].find(b => b.textContent.includes("Current task"));
      checks.push(!!found && found.textContent.includes("Older name"));
      found?.click(); await wait(40);
      const acts = [...$("findDetail").querySelectorAll(".find-nav button")].map(b => b.textContent);
      checks.push(acts.includes(t("resume")), $("findDetail").querySelector("strong")?.textContent === "Older name · Current task");  // S-22 (#628): the headline
      LAST.recaps = keptRecaps; input.value = "";
      // #764: "/" at once after closing; the dialog's close event comes late (here: sent again, so it surely comes after),
      // and must not cancel the new search
      const before = calls.length;
      $("findClose").click(); key(document.body, "/"); $("dFind").dispatchEvent(new Event("close"));
      for (let i = 0; i < 150 && calls.length === before; i++) await wait(20);
      await wait(60);
      checks.push($("dFind").open && calls.at(-1).scope === "all");
      const labels = ids => [...document.querySelectorAll(ids)].map(n => n.textContent).join("|");
      checks.push(labels("#findScopes button") === "All|Sessions|Tasks|Radar|Recaps|Archive");
      renderFind({items:[{...answer, score:100}, {...answer, scope:"live", score:1}]},
        {groups:[{issues:[{key:"TEST-1",summary:"Example", status:"Open"}]}]}, "Example", "all", 0);
      checks.push(labels("#findRows .find-group h2") === "Sessions|Tasks|Archive");
      checks.push(!$("findFilter"), !$("findTags").childElementCount, $("findMenu").hidden);
      // #353: a long list pages in the footer, not under the rows; the footer is whole; close and the filters line up
      renderFind({items:Array(40).fill(answer), total:120}, undefined, "", "archived", 0);
      const arrows = [...$("findPager").querySelectorAll("button")].map(b => b.disabled).join("/");  // #357: at the start only ‹ is off
      FIND.scope = "archived"; $("findPager").querySelectorAll("button")[1].click(); await wait(60);
      checks.push(arrows === "true/false", calls.at(-1).offset === 40);
      renderFind({items:Array(40).fill(answer), total:120}, undefined, "", "archived", 40);
      const pg = $("findPager"), r = n => n.getBoundingClientRect(), foot = r(document.querySelector(".find-foot")), dlg = r($("dFind"));
      checks.push(!$("findRows").querySelector(".find-nav"), pg.querySelectorAll("button").length === 2 && /41.80/.test(pg.textContent),
        foot.bottom <= dlg.bottom + 0.5 && document.querySelector(".find-foot").scrollHeight <= foot.height + 0.5,
        Math.abs(r($("findClose")).right - r($("findToggle")).right) < 2 && r($("findToggle")).right <= r(input).right,
        !/Esc/.test($("findClose").textContent), !/Esc/.test(document.querySelector(".find-foot").textContent));  // #440
      $("findToggle").click();
      checks.push(!$("findMenu").hidden, $("findMenu").querySelectorAll("button").length === 6);
      $("findMenu").querySelectorAll("button")[1].click();
      await wait(60);
      checks.push(calls.at(-1).q === "agent:codex", $("findMenu").hidden, $("findTags").textContent.includes("Codex"));
      input.value = "from:me is:archived Find"; input.dispatchEvent(new Event("input")); await wait(60);
      checks.push(input.value === "Find", $("findTags").childElementCount === 3, calls.at(-1).q === "Find agent:codex from:me is:archived");
      $("findTags").firstChild.click(); await wait(60);
      checks.push(calls.at(-1).q === "Find from:me is:archived", input.value === "Find", !$("q").value);
      findScope("tasks"); await wait(60);
      checks.push(!$("findTags").childElementCount, input.value === "Find");
      return checks.map((ok,i) => ok ? "" : i + ",").join("");
    } finally { $("dFind").close(); api = original; setView("board"); }
  })()`, "history window");
  if (finder !== "") errors.push("history (PANE-11, PANE-13): " + finder);
  // PANE-13 (#449): a passage is safe markdown, as the feed shows it, with the words marked; HTML stays text
  const mdFind = await ev(`(() => { const b = markedMd("Данные за **пт 04.12** собраны.\\n\\n| Задача | Время |\\n|---|---|\\n| TIME2-125 | 0:30 posting |\\n\\n<img src=x onerror=alert(1)>", "posting пт");
      return [!!b.querySelector("strong mark"), !!b.querySelector("table td mark"), !b.querySelector("img"), b.textContent.includes("<img"),
        !b.textContent.includes("**"), !b.textContent.includes("|---")].join(); })()`, "find markdown");
  if (mdFind !== "true,true,true,true,true,true") errors.push("search passage markdown (PANE-13, #449): " + mdFind);
  // PANE-14, PANE-15: shared visibility toggles, no hidden polling or implicit resume.
  const sideChecks = await ev(`(async () => {
    const original = api, resume = openSession, calls = [], ok = [], wait = ms => new Promise(r => setTimeout(r, ms));
    const input = $("archiveQuery"), rows = $("archiveRows");
    const query = s => { input.value = s; input.dispatchEvent(new Event("input")); };
    let resumed = "";
    try {
      openSession = row => { resumed = row.sid; };
      api = async (path, body) => {
        if (path !== "/api/history") return original(path, body);
        calls.push(body);
        if (body.sid) return {mid:1, messages:[{role:"me", mid:1, body:"example"}]};
        if (body.q === "slow") await wait(350);
        if (body.q === "retry") return {building:true};
        if (body.q === "fail") throw new Error("offline");
        const row = {scope:"archived", sid:"past", agent:"claude", caps:["fork", "resume"], mid:1, title:body.q || "Recent", snippet:"<img>"};
        return {items:[row,{...row, agent:"codex", sid:"cx", caps:["rename"]}], total:42};
      };
      ok.push(panesOff().join() === "recaps,archive", $("badge-archive").hidden);
      $("panel-recaps").click(); $("panel-archive").click(); await wait(60);
      ok.push(!$("rcPane").hidden, !!input.closest(".colinbox"), !document.querySelector("#paneDrawer, .panel-pin, .panel-close, #bPanes"),
        [...$("panelTools").children].map(b => b.id).join() === "panel-turn,panel-radar,panel-sessions,panel-recaps,panel-archive",
        calls.length === 1 && calls[0].scope === "archived", !rows.querySelector("img"), rows.querySelectorAll("button").length === 2);
      $("archivePager").lastChild.click(); await wait(60); ok.push(calls.at(-1).offset === 40);
      query("slow"); await wait(220); query("example"); await wait(380);
      ok.push(rows.querySelector("strong").textContent === "example", !rows.inert, calls.at(-1).offset === 0);
      rows.querySelector("button").click(); await wait(60);
      ok.push(!resumed && $("dFind").open && !$("findDetail").hidden, calls.at(-1).sid === "past");
      $("dFind").close(); await wait(50);
      // #594: wait for the Codex row's own detail (its one button), not a fixed time: a slow machine still shows the last one
      rows.children[1].click();
      for (let i = 0; i < 60 && !(calls.at(-1).sid === "cx" && $("findDetail").querySelectorAll(".find-nav button").length === 1); i++) await wait(50);
      ok.push($("findDetail").querySelectorAll(".find-nav button").length === 1);
      $("dFind").close(); await wait(50);
      rows.firstChild.click(); await wait(60);
      $("findDetail").querySelector(".find-nav .resume-btn").click(); ok.push(resumed === "past");
      $("panel-recaps").click();
      ok.push(paneNode("archive").offsetHeight > innerHeight / 2);
      for (const id of PANES) {
        const node = paneNode(id), btn = $("panel-" + id), parent = node.parentNode, hidden = node.hidden;
        btn.click();
        ok.push(node.hidden !== hidden, btn.getAttribute("aria-pressed") === String(hidden));
        btn.click();
        ok.push(node.hidden === hidden, node.parentNode === parent, btn.getAttribute("aria-pressed") === String(!hidden));
      }
      ok.push(input.value === "example");
      query("fail"); await wait(250); ok.push($("archiveStatus").textContent === t("findFailed"));
      query("retry"); await wait(250); const n = calls.length;
      $("panel-archive").click(); await wait(490);
      ok.push(calls.length === n, paneNode("archive").hidden);
      return ok.map((v,i) => v ? "" : i + ",").join("");
    } finally { api = original; openSession = resume; input.value = ""; setPanes(defaultsOff); }
  })()`, "side panel interactions");
  if (sideChecks !== "") errors.push("side panels (PANE-14, PANE-15): " + sideChecks);
  // CARD-33: the waiting count opens what each session waits for (the recap's next of its last words, else its question); a click goes there
  const waitList = await ev(`(() => {
    const w0 = WAITING, g0 = goTo, r0 = RECAPS, went = [], a = document.createElement("button"); document.body.append(a);
    try {
      goTo = s => went.push(s.entry.id);
      RECAPS = new Map([["w1", {waits: "user", next: "Pick the key scheme", cutoff: "2026-12-23T10:00:00Z"}]]);  // TURN-7: it read the last words
      WAITING = [{entry: {id: "w1", last_text_ts: "2026-12-23T10:00:00Z"}, name: "Refunds"}, {entry: {id: "w2", last_text: "Done.\\n\\nShall I post the review?"}, name: "Review"}];
      waitingMenu(a);
      const items = [...document.querySelectorAll(".wm-menu .cm-item")].map(b => b.textContent);
      document.querySelector(".wm-menu .cm-item").click();
      return JSON.stringify([items, went]);
    } finally { WAITING = w0; goTo = g0; RECAPS = r0; closeChipMenu(); a.remove(); } })()`, "waiting list");
  if (waitList !== JSON.stringify([["RefundsPick the key scheme", "ReviewShall I post the review?"], ["w1"]])) errors.push("waiting list (CARD-33): " + waitList);
  // CFG-14: a change of the sources says what it gave: the Radar checking, a source's error, what it holds; nothing for others
  const ccGot = await ev(`(() => {
    const r0 = LAST.radar.sources, ch = {ts: 10, changes: [{path: "prs"}]};
    try {
      LAST.radar.sources = [{name: "prs", ts: 0, failed: false}]; const a = ccResult(ch);
      LAST.radar.sources = [{name: "prs", ts: 20, failed: false}]; const b = ccResult(ch), c = ccResult({ts: 10, changes: [{path: "theme"}]});
      LAST.radar.sources = [{name: "prs", ts: 20, failed: true}]; const d = ccResult(ch);
      return [a === t("ccRadarChecking"), b === t("ccRadarEmpty") || b.indexOf(t("ccRadarNow", "")) === 0, c === "", d === t("rsSourceError")].join();
    } finally { LAST.radar.sources = r0; } })()`, "change result");
  if (ccGot !== "true,true,true,true") errors.push("a change's result (CFG-14): " + ccGot);
  // RAD-15: guided onboarding, manual setup and the states of the source checks.
  const firstRadar = await ev("(" + (() => {
    const radar = LAST.radar, box = $("lNeeds"), status = $("ibTs");
    const buttons = [...box.querySelectorAll("button")];
    const fresh = box.textContent.includes(t("onbTitle")) && !box.textContent.includes(t("ibClear"))
      && buttons.length === 3 && buttons[0].textContent === t("onbBtn").slice(1) && !!buttons[0].querySelector("svg.gi") && buttons[1].textContent === t("onbManual")
      && buttons[0].classList.contains("primary") && buttons.slice(1).every(b => b.classList.contains("mini"))
      && buttons[2].textContent === t("onbLater");
    const launch = ccLaunch;
    let guided = false;
    try {
      ccLaunch = (prompt, context, onboard) => { guided = prompt === t("onbAsk") && onboard; };
      buttons[0]?.click();
    } finally { ccLaunch = launch; }
    try {
      radar.sources = [{name: "prs", ts: 0, failed: false}];
      renderInbox();
      const checking = box.textContent.includes(t("rsChecking"));
      radar.sources[0].failed = true;
      renderInbox();
      const failed = box.textContent.includes(t("rsSourceError"));
      radar.sources[0] = {name: "prs", ts: Date.now() / 1000, failed: false};
      renderInbox();
      const cleared = box.textContent.includes(t("ibClear")) && status.textContent.length > 0;
      return [fresh, guided, checking, failed, cleared];
    } finally { radar.sources = []; renderInbox(); }
  }).toString() + ")()", "first-run Radar");
  if (JSON.stringify(firstRadar) !== "[true,true,true,true,true]") errors.push("Radar should offer guided setup and distinguish the source check states");
  const firstSource = await ev("(" + (async () => {
    await openSettings("sources");
    const show = Array.from($("sBody").querySelectorAll("button")).find(b => b.textContent === t("onbGithubPRs"));
    if (!show) return false;
    show.click();
    const enabled = STAB === "prs" && SWORK.prs.bitbucket === false
      && $("sBody").querySelector("input[type=checkbox]").checked;
    $("dSettings").close();
    return enabled;
  }).toString() + ")()", "first source setup");
  if (firstSource !== true) errors.push("First-run Sources should offer to show GitHub PRs");
  // RAD-16: the first screen and Sources fit an embedded browser and a narrow viewport.
  for (const width of [960, 360]) {
    await cmd("Emulation.setDeviceMetricsOverride", {width, height: 900, deviceScaleFactor: 1, mobile: false});
    const fits = await ev("(" + (async () => {
      await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));  // the row is fitted to the new width (PANE-7)
      const root = document.documentElement, radar = document.querySelector(".colinbox"), sessions = document.querySelector(".colmain");
      const card = $("lNeeds").querySelector(".onb"), firstAction = card.querySelector("button");
      const inView = e => {
        const r = e.getBoundingClientRect();
        return r.width > 0 && r.left >= 0 && r.right <= root.clientWidth;
      };
      const boardFits = root.scrollWidth === root.clientWidth
        && radar.getBoundingClientRect().bottom <= sessions.getBoundingClientRect().top
        && firstAction.getBoundingClientRect().left === card.querySelector(".onb-t").getBoundingClientRect().left
        && [$("q"), ...document.querySelectorAll("header button"), ...card.querySelectorAll("button")]
          .filter(b => b.getClientRects().length).every(inView);
      await openSettings("sources");
      const form = $("sBody"), sourcesFit = inView($("dSettings")) && form.scrollWidth <= form.clientWidth;
      $("dSettings").close();
      const over = [...document.querySelectorAll("body *")].filter(e => e.getClientRects().length && e.getBoundingClientRect().right > root.clientWidth + 1).slice(0, 4).map(e => e.id || e.className);
      return {boardFits, sourcesFit, ...(boardFits ? {} : {over})};
    }).toString() + ")()", "narrow first-run layout");
    if (!fits?.boardFits || !fits.sourcesFit) errors.push("First-run layout at " + width + " px: " + JSON.stringify(fits));
  }
  await cmd("Emulation.setDeviceMetricsOverride", {width: 1400, height: 900, deviceScaleFactor: 1, mobile: false});
  for (const v of ["board", "map"]) { await ev(`setView(${JSON.stringify(v)})`, "view " + v); await sleep(150); }
  // W-1a, W-3: the Radar's menu resumes a closed session with the task, and a review that waits again says so to it
  const task = await ev(`(() => {
    const calls = [], row = document.createElement("div"); document.body.append(row);
    const o = {kind: "review", action: "review", again: true, key: "r#1", title: "T", url: "u",
      m: {open: "rsOpenPr", sessions: [{sid: "s1", name: "Old", live: false}], ask: (sid, c) => calls.push("ask " + sid + " " + !!(c && c.again)), fresh: c => calls.push("new " + !!(c && c.again))}};
    const click = label => { rsMenu(o, row); const b = [...document.querySelectorAll(".cm-menu button")].find(x => x.firstChild.textContent === label); b ? b.click() : calls.push("no " + label); };
    const os = openSession; openSession = s => calls.push("open " + s.sid);
    click("↻ Old"); click(t("rsHand")); click(t("rsNewSession")); openSession = os; row.remove(); return calls.join(", ");
  })()`, "radar task");
  if (task !== "open s1, ask s1 true, new true") errors.push("the Radar's menu and the task (W-1a, W-3): " + task);
  // RAD-11g: a row's click only goes: to a live session, a closed one resumed; no session: the menu, never a new
  // session on the click alone; a meeting is joined; nowhere to go opens the menu. The task goes only on a ⌘-click or
  // "Hand over" (once a state: handed, the row says so and a ⌘-click only goes)
  const rsClicks = await ev(`(async () => {
    const calls = [], os = openSession, wo = window.open;
    openSession = s => { calls.push("go " + s.sid); return Promise.resolve(true); };
    window.open = u => calls.push("join " + u);
    const m = ses => ({open: "rsOpenPr", sessions: ses, ask: (sid, c) => (calls.push("ask " + sid + " " + !!(c && c.again)), Assignments.mine({assignment: {id: String(Math.random()), sid, rows: [c && c.row], state: "queued", at: 1}}, sid), true), fresh: c => calls.push("new " + !!(c && c.again))});
    const row = o => { const r = rsRow({kind: "review", action: "review", key: "r#1", title: "T", url: "u", at: 5, rk: "k" + Math.random(), ...o}); document.body.append(r); return r; };
    const click = (r, metaKey) => r.querySelector(".rs-title").dispatchEvent(new MouseEvent("click", {bubbles: true, metaKey}));
    const live = row({again: true, rk: "kk", m: m([{sid: "a", live: true}, {sid: "b", live: false}])});
    const has = r => r.querySelector(".rs-hand") ? "hand" : r.querySelector(".rs-handed") ? "handed" : "none";
    click(live); calls.push(has(live)); click(live, true); await new Promise(r => setTimeout(r, 30));
    const live2 = row({again: true, rk: "kk", m: m([{sid: "a", live: true}, {sid: "b", live: false}])}); calls.push(has(live2)); click(live2, true);
    click(row({m: m([{sid: "e", live: true}])}));
    const closed = row({m: m([{sid: "c", live: false}])}); click(closed); closed.querySelector(".rs-hand").click();
    click(row({again: true, m: m([])}));
    click(row({kind: "cal", action: "meeting", key: null, url: null, m: {join: "https://meet/x"}}));
    click(row({faded: "done", m: m([{sid: "d", live: false}])})); const menu = !!document.querySelector(".cm-menu"); closeChipMenu();
    document.querySelectorAll(".rs-row").forEach(r => r.isConnected && r.parentNode === document.body && r.remove());
    const menuKey = (() => { const r = row({m: m([{sid: "f", live: true, name: "F"}])}); rsMenu({kind: "review", action: "review", key: "r#1", title: "T", url: "u", at: 5, rk: "mk", m: m([{sid: "f", live: true, name: "F"}])}, r);
      const k = [...document.querySelectorAll(".cm-menu .cm-ses")].filter(b => b.querySelector(".cm-key")).map(b => b.querySelector(".cm-item").textContent + "=" + b.querySelector(".cm-key").textContent.trim()); closeChipMenu(); return k.join(); })();
    document.querySelectorAll(".rs-row").forEach(r => r.isConnected && r.parentNode === document.body && r.remove());
    return new Promise(res => setTimeout(() => { openSession = os; window.open = wo; Assignments.forget("kk:5"); res(calls.join(", ") + " | " + menu + " | " + menuKey); }, 50)); })()`, "radar clicks");
  const wantClicks = "go a, hand, ask a true, go a, handed, go a, go e, go c, ask c false | true | " + await ev(`"→ F=" + t("cmdClick", CMD)`, "menu key");
  if (rsClicks !== wantClicks) errors.push("radar clicks (RAD-11g): " + rsClicks + ", expected " + wantClicks);
  // #189: where no session is sure, "New session" stands where "Hand over" would, and an ⌥-click does it; a plain click
  // still only opens the menu; a row with a sure session, a faded one, a failed build's have none
  const rsNews = await ev(`(() => {
    const calls = [], os = openSession; openSession = s => { calls.push("go " + s.sid); return Promise.resolve(true); };
    const m = ses => ({open: "rsOpenPr", sessions: ses, ask: sid => (calls.push("ask " + sid), true), fresh: c => calls.push("new " + !!(c && c.again))});
    const row = o => { const r = rsRow({kind: "review", action: "review", key: "r#2", title: "T", url: "u", at: 5, rk: "n" + Math.random(), ...o}); document.body.append(r); return r; };
    const has = r => r.querySelector(".rs-new") ? "new" : r.querySelector(".rs-hand") ? "hand" : "none";
    const none = row({again: true, m: m([])}), sure = row({m: m([{sid: "a", live: true}])}), faded = row({faded: "done", m: m([])}),
      fix = row({fix: () => calls.push("fix"), m: m([])});
    const out = [has(none), has(sure), has(faded), has(fix)];
    none.querySelector(".rs-new").click();
    none.querySelector(".rs-title").dispatchEvent(new MouseEvent("click", {bubbles: true, altKey: true}));
    none.querySelector(".rs-title").dispatchEvent(new MouseEvent("click", {bubbles: true})); const menu = !!document.querySelector(".cm-menu"); closeChipMenu();
    sure.querySelector(".rs-title").dispatchEvent(new MouseEvent("click", {bubbles: true, altKey: true}));
    document.querySelectorAll(".rs-row").forEach(r => r.parentNode === document.body && r.remove()); openSession = os;
    return out.join(",") + " | " + calls.join(",") + " | " + menu; })()`, "radar new session");
  if (rsNews !== "new,hand,none,none | new true,new true,go a | true") errors.push("radar New session (#189, RAD-11g): " + rsNews);
  // RAD-11g, #147: a row has no tip of its own (but its age's short one, #87) and one link (its key); its menu heads with the whole title, who and why
  const quiet = await ev(`(() => {
    const r = rsRow({kind: "mail", action: "message", key: null, url: "https://mail/x", title: "A long subject", sub: "Ann: hello", at: 5, rk: "qr", m: {open: "rsOpenMail", sessions: []}});
    const k = rsRow({kind: "review", action: "review", key: "web#7", url: "https://x/7", title: "T", sub: "@bob", at: 5, rk: "qk", m: {sessions: []}});
    document.body.append(r, k); const out = [r.title, [...r.querySelectorAll("[title]")].map(x => x.className).join("+"), r.querySelectorAll("a").length, k.querySelectorAll("a").length];
    rsMenu({kind: "mail", action: "message", key: null, url: "u", title: "A long subject", sub: "Ann: hello", m: {}}, r);
    out.push([...document.querySelectorAll(".cm-menu .cm-head")].map(x => x.textContent).pop()); closeChipMenu(); r.remove(); k.remove();
    return out.join("|"); })()`, "quiet rows");
  // RAD-11g (#355): closed sessions of one name differ in the menu: each line ends with when it last worked
  const sameName = await ev(`(() => {
    const day = 86400000, iso = d => new Date(Date.now() - d * day).toISOString(), nm = "repo#541 feat(v4): distribution preview over a candidate override set";
    const o = {kind: "review", action: "review", key: "repo#541", title: "T", url: "u", at: 9, rk: "sn",
      m: {open: "rsOpenPr", ask: () => true, sessions: [1, 2, 5].map(d => ({sid: "s" + d, live: false, name: nm, last_ts: iso(d)}))}};
    const b = document.createElement("button"); document.body.append(b); rsMenu(o, b);
    const lines = [...document.querySelectorAll(".cm-menu .cm-ses .cm-item")].map(x => x.textContent), tip = document.querySelector(".cm-menu .cm-ses .cm-item").title;
    closeChipMenu(); b.remove();
    return [lines.length, new Set(lines).size, tip.startsWith(nm + "\\n")].join(); })()`, "same name sessions");
  if (sameName !== "3,3,true") errors.push("closed sessions of one name differ (RAD-11g, #355): " + sameName);
  // M-8 (#363): an approved PR that waits only to be merged names that; a reason is never empty
  const ready = await ev(`[prShort({id: 304, reasons: [{code: "approved", who: ["Phil"]}]}), prShort({id: 5, reasons: [{code: "can_merge"}]}),
    prShort({id: 6, reasons: []}), prShort({id: 7, reasons: [{code: "conflict"}, {code: "approved", who: ["Ann"]}]}),
    prShort({id: 862, reasons: [{code: "merge_check", text: "You cannot merge this pull request while it has failed builds."}, {code: "waiting", who: ["Phil"], then: true}]})].join("|")`, "pr short");
  const wantReady = ["#304: " + await ev(`t("rsWhy_ready") + " (" + t("r_approved", "Phil") + ")"`, "ready text"), "#5: " + await ev(`t("r_can_merge")`, "can merge"), "#6", "#7: " + await ev(`t("s_conflict")`, "conflict"), "#862: " + await ev(`t("s_ci_failed")`, "failed")].join("|");
  if (ready !== wantReady) errors.push("an approved PR's reason, a failed merge check (M-8, #363, #366): " + ready);
  // RAD-11c (#374): 25 failed builds: three Fix items and a fold; the menu stays inside the window
  const manyFix = await ev(`(() => {
    const fixes = Array.from({length: 25}, (_, i) => ["Fix [2." + i + "] Acceptance Tests", () => {}]);
    const o = {kind: "pr", action: "mypr", key: "repo#862", title: "T", url: "u", at: 9, rk: "mf", m: {open: "rsOpenPr", fixes, sessions: []}};
    const b = document.createElement("button"); b.style.cssText = "position:fixed;left:20px;bottom:20px"; document.body.append(b); rsMenu(o, b);
    const m = document.querySelector(".cm-menu"), n = () => [...m.querySelectorAll(".cm-item")].filter(x => /Acceptance/.test(x.textContent)).length;
    const before = n(), fold = m.querySelector(".cm-earlier"); fold.click();
    const r = m.getBoundingClientRect(), after = n(); closeChipMenu(); b.remove();
    return [before, !!fold, after, r.top >= 0 && r.bottom <= innerHeight].join(); })()`, "many fixes");
  if (manyFix !== "3,true,25,true") errors.push("many failed builds in a menu (RAD-11c, #374): " + manyFix);
  // PANE-11, AG-3 (#376): a closed Codex thread found by search can be resumed, as its agent says; without resume, not.
  // W-10 (#496): a closed Claude session offers Resume and Hand over, the one in front (and primary) as W-10 says, with
  // the mark in its line; Codex's resumes only (CX-13)
  const cxResume = await ev(`(() => { const btns = a => a ? [...(a.matches("button") ? [a] : a.querySelectorAll("button"))]
      .map(b => (b.classList.contains("hand-new") ? "hand" : "resume") + (b.classList.contains("primary") ? "*" : "")).join(",") : "-";
    const f = o => findSession({scope: "archived", ...o}, "");
    const cc = ["fork", "handover", "rename", "resume"];  // M-0l: a closed row carries its agent's caps, as the server sends them (history.py)
    const h = f({agent: "claude", sid: "c2", handover: true, caps: cc});
    return [btns(f({agent: "codex", sid: "cx1", caps: ["rename", "resume"]}).action), btns(f({agent: "codex", sid: "cx2", caps: ["rename"]}).action),
      btns(f({agent: "claude", sid: "c1", caps: cc}).action), btns(h.action), h.meta.includes(t("smHandover")), f({agent: "claude", sid: "c1", caps: cc}).meta.includes(t("smHandover")),
      btns(f({agent: "claude", sid: "c3"}).action)].join("|"); })()`, "resume or hand over in search");
  if (cxResume !== "resume|-|resume*,hand|hand*,resume|true|false|-") errors.push("a closed session in search: resume, hand over (PANE-11, AG-3, W-10, #376, #496): " + cxResume);
  // W-10, CARD-3 (#496): the archive's open card: the same two buttons and the mark in its head; folded, the mark too;
  // Hand over asks for the whole session's handoff (no key) and starts the new session in its folder with the text
  const archHand = await ev(`(async () => {
    const calls = [], api0 = api, op0 = opApi;
    api = (u, b) => { calls.push(u + ":" + JSON.stringify(b.key)); return Promise.resolve({draft: "From Old: stopped here", cwd: "/w/old", state: "done", text: ""}); };
    opApi = (u, b) => { calls.push(u + ":" + b.cwd + ":" + b.prompt); return Promise.resolve({}); };
    try {
      const e = (id, handover, agent) => ({id, agent, title: "Old", last_ts: new Date().toISOString(), short: "w", notes: [], caps: agent === "codex" ? ["rename", "resume"] : ["fork", "handover", "rename", "resume"], handover});  // AG-3: the server's closed caps
      const shape = c => [...c.querySelectorAll(".resume-or-hand button")].map(b => (b.classList.contains("hand-new") ? "hand" : "resume") + (b.classList.contains("primary") ? "*" : "")).join(",") || "-";
      OPEN.add("a:h1"); OPEN.add("a:h2"); OPEN.add("a:h3");
      const c1 = archCard(e("h1", true)), c2 = archCard(e("h2", false)), c3 = archCard(e("h3", true, "codex")), folded = archCard(e("h4", true));
      const out = [shape(c1), !!c1.querySelector(".top .hand-mark"), shape(c2), !!c2.querySelector(".hand-mark"), shape(c3), !!folded.querySelector(".hand-mark")];
      document.body.append(c1); c1.querySelector(".hand-new").click();
      await new Promise(r => setTimeout(r, 50));
      out.push($("dSplit").open, $("spText").value);
      $("spGo").click(); await new Promise(r => setTimeout(r, 50));
      out.push($("dSplit").open, calls.join(";"));
      c1.remove(); ["a:h1", "a:h2", "a:h3"].forEach(k => OPEN.delete(k));
      return out.join("|");
    } finally { api = api0; opApi = op0; if ($("dSplit").open) $("dSplit").close(); } })()`, "archive hand over");
  if (archHand !== 'hand*,resume|true|resume*,hand|false|resume|true|true|From Old: stopped here|false|/api/handoff:"";/api/new:/w/old:From Old: stopped here')
    errors.push("the archive's card: resume, hand over, the mark (W-10, CARD-3, #496): " + archHand);
  // #88: the keyboard: a row takes the focus and shows where it goes; Enter goes, ⌘+Enter hands over, Shift+F10 its menu
  const keys = await ev(`(async () => {
    const calls = [], os = openSession; openSession = s => { calls.push("go " + s.sid); return Promise.resolve(true); };
    const o = {kind: "review", action: "review", again: true, key: "k#1", title: "T", url: "u", at: 9, rk: "kb", m: {open: "rsOpenPr", sessions: [{sid: "a", live: true, name: "A"}], ask: (sid, c) => (calls.push("ask " + sid), Assignments.mine({assignment: {id: String(Math.random()), sid, rows: [c && c.row], state: "queued", at: 1}}, sid), true)}};
    const r = rsRow(o); $("lNeeds").prepend(r); r.focus();
    // the focus shows what the pointer would (a script's focus is not :focus-visible: the rule itself is looked for)
    const rule = [...document.styleSheets].flatMap(s => { try { return [...s.cssRules]; } catch (_) { return []; } }).some(x => (x.selectorText || "").includes(".rs-row:focus-visible .rs-hover"));
    const shows = (rule ? "flex" : "no rule") + "/" + !r.querySelector(".rs-again");
    const k = (key, x = {}) => r.dispatchEvent(new KeyboardEvent("keydown", {key, bubbles: true, ...x}));
    k("Enter"); k("Enter", {metaKey: true}); await new Promise(res => setTimeout(res, 30)); k("F10", {shiftKey: true});
    const menu = !!document.querySelector(".rs-menu"); closeChipMenu(); r.remove(); Assignments.forget("kb:9"); openSession = os;
    return [document.activeElement === document.body || !r.isConnected, shows, calls.join(","), menu].join("|"); })()`, "keyboard");
  const wantKeys = await ev(`"true|flex/true|go a,ask a,go a|true"`, "k");
  if (keys !== wantKeys) errors.push("keyboard (#88, RAD-11g): " + keys + ", expected " + wantKeys);
  // #87: a row its session works on, on the top all the same, says why in its menu; its age says what it measures
  const back = await ev(`(() => {
    const l0 = LAST.live; LAST.live = [{entry: {id: "w1", title: "W"}, name: "Wsess"}];
    const o = {kind: "pr", action: "mypr", key: "r#1", url: "u", title: "T", at: Date.now() / 1000 - 600, rk: "bk", sid: "w1", back: "snooze", m: {open: "rsOpenPr"}};
    const r = rsRow(o); $("lNeeds").prepend(r); rsMenu(o, r);
    const line = (document.querySelector(".rs-menu .rs-back") || {}).textContent, tip = r.querySelector(".ib-age").title;
    closeChipMenu(); r.remove(); LAST.live = l0;
    return [line === t("rsBack_snooze", "Wsess"), tip.startsWith(t("rsAgeLast", "").trim())].join(); })()`, "why back");
  if (back !== "true,true") errors.push("why back (#87, REC-7): " + back);
  // #95 (REC-1, CARD-35): a recap opens on the board, its lines whole; a narrow card puts its state under its name
  const r95 = await ev(`(() => { const now = Date.now() / 1000, long = "A long next step that says what is left to do in more words than one line can hold here";
    const items = [{sid: "z9", name: "Z", task: long, done: "d", next: long + "?", at: now, live: false, earlier: []}];
    $("panel-recaps").click(); renderRecaps(items, [{entry:{id:"z9"}}]); const it = () => document.querySelector("#lRecaps .rc-item"), nx = () => it().querySelector(".rc-l.rcNext"), task = () => it().querySelector(".rc-name");
    const two = Math.round(nx().getBoundingClientRect().height / parseFloat(getComputedStyle(nx()).lineHeight)), t1 = task().getBoundingClientRect().height;
    it().querySelector(".rc-more").click(); const t2 = task().getBoundingClientRect().height, open = it().classList.contains("open");
    RC_OPEN.delete("z9"); $("panel-recaps").click(); renderRecaps([], []);
    OPEN.add("n1"); const box = $("lSess"), keep = [...box.childNodes], c = liveCard({entry: {id: "n1", title: "A session name that is long"}, lane: "me", label: {code: "question"}, status_since: now, tree: {roots: [], groups: {owned: [], mention: [], hidden: []}}}); OPEN.delete("n1");
    box.replaceChildren(c); c.style.width = "300px"; const nm = c.querySelector(".name").getBoundingClientRect(), st = c.querySelector(".top > .state").getBoundingClientRect();
    box.replaceChildren(...keep);
    return [two, open, t2 > t1, st.top >= nm.bottom - 1].join(); })()`, "recap open");
  if (r95 !== "2,true,true,true") errors.push("recap opens, narrow card (#95, REC-1, CARD-35): " + r95);
  // RAD-12 (#173): every tail looks the same: name, count, (i) with how rows come in; open, its rows hang under it
  const tails = await ev(`(() => { const ri = renderInbox; renderInbox = () => {}; RS_TAILS.add("seen");
    const tl = rsTail("seen", "Seen", [{kind: "review", action: "review", key: "r#1", title: "T", url: "u", at: 5, rk: "t1"}]);
    const a = [tl.querySelectorAll(".rs-tail-rows > .rs-row").length, !tl.querySelector(".rs-tail-how"), tl.querySelector(".rs-tail-i").title === t("rsTailTip_seen", radarDays()),
      tl.querySelector(".rs-tail-name").textContent, tl.querySelector(".n").textContent];
    tl.querySelector(".rs-tail-i").click(); const b = rsTail("seen", "Seen", []).querySelector(".rs-tail-how") !== null;
    RS_TAIL_HOW.clear(); RS_TAILS.delete("seen"); renderInbox = ri; return [...a, b].join(); })()`, "tails");
  if (tails !== "1,true,true,Seen,1,true") errors.push("radar tails (RAD-12): " + tails);
  // CARD-30, RAD-10a (#96): following the terminal is a mode, off the focus is pinned; a meeting's title on the
  // day's strip opens its details and never joins, Join is an item there
  const pin = await ev(`(() => {
    const st = {key: "s:a", hist: [], tty: "t1"}, inp = f => ({tty: "t2", follow: f, valid: new Set(["s:a", "s:b"]), sessions: [{id: "a", tty: "t1"}, {id: "b", tty: "t2"}]});
    const on = mapNextFocus(st, inp(true)).key, off = mapNextFocus(st, inp(false)).key;
    const was = MAPF.follow, mr = redraw; redraw = () => Promise.resolve(); mapFollow(false); const stored = localStorage.getItem("mc.mapFollow"), f1 = MAPF.follow; mapFollow(was); redraw = mr;
    const opened = [], wo = window.open; window.open = u => opened.push(u);
    const b = el("button"); document.body.append(b);
    calDetails({subject: "Sync", s: new Date(2026, 0, 1, 10), e: new Date(2026, 0, 1, 11), join: "https://meet/x", web: "https://cal/x"}, b);
    const items = [...document.querySelectorAll(".cm-menu .cm-item")].map(x => x.textContent);
    const head = (document.querySelector(".cm-menu .cm-head") || {}).textContent;
    document.querySelector(".cm-menu .cm-item").click(); window.open = wo; b.remove();
    const row = rsTarget({m: {join: "https://meet/x"}}).act;
    return [on, off, stored, f1, head, items.join("/"), opened.join(), row].join("|"); })()`, "map pin");
  const wantPin = await ev(`["s:b", "s:a", "0", false, "Sync", t("calJoin") + "/" + t("calOutlook"), "https://meet/x", "menu"].join("|")`, "pin want");
  if (pin !== wantPin) errors.push("map pin and meeting details (CARD-30, RAD-10a): " + pin + " != " + wantPin);
  // S-19 (#97): a new session says where it opens and what it starts with; "Close all" says what closes now, waits,
  // stays; "Switch on" says what opened and what failed, with "Open it" again
  const s19 = await ev(`(() => {
    $("nPlace").checked = true; $("nName").value = "Fix"; $("nPrompt").value = "Look at the login\\nand more"; newSum(); const a = $("nSum").textContent;
    $("nDir").checked = true; $("nCwd").value = "/Users/x/work/app"; $("nPrompt").value = ""; newSum(); const b = $("nSum").textContent;
    const g = powerGroups([{entry: {id: "1"}, name: "A", tty: "t1", lane: "done", power: "close"}, {entry: {id: "2"}, name: "B", tty: "t2", lane: "busy", power: "close"}, {entry: {id: "3"}, name: "C", lane: "done", power: null}, {entry: {id: "4"}, name: "D", tty: "t4", lane: "me", pending: ["/compact"], power: "close"}]);
    const d = powerAsk([{entry: {id: "1"}, name: "A", tty: "t1", lane: "done", power: "close"}, {entry: {id: "3"}, name: "C", lane: "done", power: null}]), dl = d.querySelectorAll(".pw-g").length, go = d.querySelector(".primary").textContent; d.close();
    const calls = [], os = openSession; openSession = s => calls.push(s.sid);
    const bar = el("div", {}, ...powerOutcome({items: [{sid: "a", name: "A", state: "opened"}, {sid: "b", name: "B", state: "failed", why: "gone"}, {sid: "c", name: "C", state: "waiting"}]}));
    bar.querySelector(".pb-fail button").click(); openSession = os;
    return [a === t("sumPlace") + t("sumName", "Fix") + t("sumStart", "Look at the login"), b === t("sumDir", "~/work/app") + t("sumName", "Fix") + t("sumEmpty"),
      JSON.stringify(g), dl, go === t("powerOffGo", 1), bar.textContent.includes(t("powerOnBar", 1, 3)) && bar.textContent.includes(t("powerOnGone")) && !bar.textContent.includes(t("powerOnOk")), calls.join()].join("|"); })()`, "S-19");
  if (s19 !== 'true|true|{"now":["A"],"wait":["B","D"],"proc":[],"app":[],"stay":["C"]}|2|true|true|b') errors.push("before and after (S-19): " + s19);
  // S-19a (#669): in "Close all" each choice's mark stands beside its words, and every session to close is in sight
  const pwLay = await ev(`(() => { const L = [...Array(8)].map((_, i) => ({entry: {id: "n" + i}, name: "Session " + i, tty: "t", lane: "done", power: "close"}))
    .concat([{entry: {id: "p"}, name: "P", tty: "t", lane: "wait", power: "close", label: {arg: "a review"}}]);
    const d = powerAsk(L), out = [];
    for (const o of d.querySelectorAll(".pw-opt")) { const r = o.querySelector("input").getBoundingClientRect(), w = o.getBoundingClientRect();
      out.push(r.width < 30 && r.left - w.left < 10 && Math.abs((r.top + r.bottom) / 2 - (w.top + w.bottom) / 2) < 12); }
    const ul = d.querySelector(".pw-now ul"); out.push(ul.scrollHeight <= ul.clientHeight + 1);
    d.close(); return out.join(); })()`, "close all");
  if (pwLay !== "true,true,true") errors.push("Close all: marks beside their words, all in sight (S-19a): " + pwLay);
  // NOTE-2 (#672): one session waits anew: one notification with its name and question, a click goes there; several:
  // one notification with how many; the bell is there, off until the browser allows it, on when it does
  const note = await ev(`(async () => { const N = window.Notification, made = [], gone = [], g0 = goTo; localStorage.removeItem("mc.noteTags");
    window.Notification = function (title, o) { const n = {title, ...o, close() { n.closed = true; }}; made.push(n); return n; };
    window.Notification.permission = "granted"; localStorage.setItem("mc.notify", "1"); goTo = s => gone.push(s.entry.id);
    const S = (id, since) => ({entry: {id, last_text: "Merge #12 now?"}, name: "S" + id, lane: "me", status_since: since, label: null});
    const hf = document.hasFocus; document.hasFocus = () => false;
    Notifications.reset(); await notifyTurn([S("a", 10)]); await notifyTurn([S("a", 10), S("b", 20)]);
    const one = made.length === 1 && made[0].title === t("noteOne", waitName(S("b", 20))) && made[0].body.includes("Merge") && made[0].icon === "/images/icon-192.png";  // NOTE-3
    made[0] && made[0].onclick(); await notifyTurn([S("a", 10), S("b", 20), S("c", 30), S("d", 40)]);
    const many = made.length === 2 && made[1].title === t("noteMany", 2);
    made[0].closed = false;  // the click above closed it
    await notifyTurn([S("a", 10), S("b", 50), S("c", 30), S("d", 40)]);  // #680: b waits anew: its own tag, the old one closed
    const again = made.length === 3 && made[2].tag !== made[0].tag && made[0].closed === true;
    const col = () => getComputedStyle($("bNotify")).color, onCol = col();  // #674: on looks on, not only says it
    const cssCol = v => { const d = el("span", {style: "color:var(" + v + ")"}); document.body.append(d); const c = getComputedStyle(d).color; d.remove(); return c; };
    const bell = !$("bNotify").hidden && $("bNotify").classList.contains("on") && onCol === cssCol("--fg") && onCol !== cssCol("--me");  // #676: calm, not red
    window.Notification.permission = "denied"; notifyBell(); const offd = !$("bNotify").classList.contains("on") && col() !== onCol;
    window.Notification = N; goTo = g0; document.hasFocus = hf; localStorage.removeItem("mc.notify"); Notifications.reset(); notifyBell();
    NOTE_SHOWN.clear(); return [one, gone.join(), many, bell, offd, again].join(); })()`, "notify");
  if (note !== "true,b,true,true,true,true") errors.push("Your turn notifications (NOTE-2): " + note);
  // NOTE-4 (#690): several tabs are one board: one in front silences the others; a tag shown by one is not shown again
  const noteTabs = await ev(`(async () => { const N = window.Notification, made = [], hf = document.hasFocus;
    window.Notification = function (title, o) { const n = {title, ...o, close() {}}; made.push(n); return n; };
    window.Notification.permission = "granted"; localStorage.setItem("mc.notify", "1"); document.hasFocus = () => false;
    const S = (id, since) => ({entry: {id, last_text: "Go on?"}, name: "T" + id, lane: "me", status_since: since, label: null});
    localStorage.removeItem("mc.noteTags");
    Notifications.reset(); await notifyTurn([]);
    localStorage.setItem("mc.noteFocus", String(Date.now()));  // another board tab is in front
    await notifyTurn([S("x", 10)]); const quiet = made.length === 0;
    localStorage.setItem("mc.noteFocus", String(Date.now() - 60000));  // it was, a minute ago
    Notifications.reset(true); await notifyTurn([S("y", 20)]); const told = made.length === 1;
    Notifications.reset(true); await notifyTurn([S("y", 20)]); const once = made.length === 1;  // the same news in another tab
    // #703: tab A told y; tab B sees y and z together: only z is told, alone; two tabs at once take each wait once
    Notifications.reset(true); await notifyTurn([S("y", 20), S("z", 30)]);
    const onlyNew = made.length === 2 && made[1].title === t("noteOne", waitName(S("z", 30)));
    Notifications.reset(true); const p1 = notifyTurn([S("v", 40), S("u", 50)]); Notifications.reset(true); const p2 = notifyTurn([S("v", 40), S("u", 50)]);
    await Promise.all([p1, p2]); const both = made.length === 3;
    window.Notification = N; document.hasFocus = hf; localStorage.removeItem("mc.notify"); localStorage.removeItem("mc.noteFocus"); Notifications.reset(); NOTE_SHOWN.clear();
    localStorage.removeItem("mc.noteTags"); return [quiet, told, once, onlyNew, both].join(); })()`, "notify tabs");
  if (noteTabs !== "true,true,true,true,true") errors.push("notifications across tabs (NOTE-4): " + noteTabs);
  // PANE-3: an empty Your turn keeps the height it was given, and its handle
  const tEmpty = await ev(`(() => { const p = document.querySelector(".p-turn"), f0 = p.style.flex; p.style.flex = "0 1 300px";
    $("lTurn").dataset.sig = ""; renderTurn([]); const h0 = p.getBoundingClientRect().height, sp = p.nextElementSibling;
    const vis = !!sp && sp.classList.contains("psplit") && getComputedStyle(sp).visibility !== "hidden";
    p.style.flex = f0; $("lTurn").dataset.sig = ""; return [h0 > 200 || Math.round(h0), vis].join(); })()`, "empty turn");
  if (tEmpty !== "true,true") errors.push("empty Your turn keeps its height (PANE-3): " + tEmpty);
  // ... and the platform's merge check is not said twice when "Waiting for" names the people
  const twice = await ev(`(() => { const r = (codes) => rowReasons({reasons: codes.map(code => ({code, text: "x must approve", who: ["x"]}))}).map(r => r.code).join("+");
    return [r(["threads", "merge_check", "waiting"]), r(["merge_check"])].join("|"); })()`, "merge check once");
  if (twice !== "threads+waiting|merge_check") errors.push("merge check once (RAD-11a, RAD-11g): " + twice);
  if (quiet !== "|ib-age+icon dots rs-dots|0|1|A long subjectAnn: hello") errors.push("quiet rows (RAD-11g): " + quiet);
  // RAD-11g: a task handed over is remembered with its session: a later click goes to that one, though another one now
  // ranks first; with that one gone, the best one is handed the task
  const rsTo = await ev(`(async () => {
    const calls = [], os = openSession; openSession = s => { calls.push("go " + s.sid); return Promise.resolve(true); };
    const ask = (sid, c) => (calls.push("ask " + sid), Assignments.mine({assignment: {id: String(Math.random()), sid, rows: [c && c.row], state: "queued", at: 1}}, sid), true), o = ses => ({kind: "review", action: "review", key: "q#1", title: "T", url: "u", at: 7, rk: "to-test",
      m: {open: "rsOpenPr", sessions: ses, ask}});
    const tick = () => new Promise(r => setTimeout(r, 20));
    await rsGo(o([{sid: "a", live: true, rank: 2}]), null, true); await tick();
    await rsGo(o([{sid: "z", live: true, rank: 3}, {sid: "a", live: true, rank: 2}]), null, true); await tick();
    await rsGo(o([{sid: "z", live: true, rank: 3}]), null, true); await tick();
    openSession = os; Assignments.forget("to-test:7"); return calls.join(", "); })()`, "radar recipient");
  if (rsTo !== "ask a, go a, go a, ask z, go z") errors.push("radar recipient (RAD-11g): " + rsTo);
  await ev(`setView("board")`, "view board"); await sleep(150);
  // CARD-22, CARD-26, CARD-27: the map in the page, changed in place: a session's new state moves no node, the zoom
  // and the lit node stay, an open menu keeps its chip (the empty home has no sessions: two are made up here)
  // the map's tests below see every leaf; folding (CARD-31, #514) is tested after them
  await ev(`(() => { window.__fold0 = MAP_FOLD; MAP_FOLD = new Set(); })()`, "map unfolded");
  const still = await ev(`(() => {
    const n = (ref, role) => ({kind: "task", ref, role, key: ref, children: []});
    const s = (id, label, roots, mention) => ({entry: {id, title: id, color: "blue"}, lane: "done", label, tree: {roots, groups: {owned: [], mention, hidden: []}}});
    const box = document.createElement("div"); box.style.width = "1000px"; document.body.append(box);
    const draw = l => { const r = mapView([s("a", {text: l}, [n("ABC-1", "own")], []), s("b", {text: "x"}, [], [n("ABC-1", "mention")])]); if (r.parentNode !== box) box.append(r); mapApply(); return r; };
    const at = () => [...box.querySelectorAll(".mn")].map(e => e.dataset.k + "@" + e.getBoundingClientRect().x + "," + e.getBoundingClientRect().y).join(" ");
    draw("one"); const p1 = at(), kept = box.querySelector('[data-k="o:ABC-1"]');
    mapSetView({k: 1.3, x: -20, y: 5}); mapLight("s:a");
    const p2 = at(); draw("two");
    const out = [p1 !== "", p2 === at(), box.querySelector('[data-k="o:ABC-1"]') === kept, box.querySelector(".map-stage").style.transform.includes("1.3"),
      box.querySelector(".map-wrap").classList.contains("lit"), box.querySelectorAll(".mn.on").length];
    mapSetView(null); mapLight(null); box.remove(); MAPV.root = null; MAPV.nodes.clear(); MAPV.shown = {}; MAP.pos = null;
    return JSON.stringify(out); })()`, "the map in place");
  // the leaf, its object and the object's group light together (#522)
  if (still !== JSON.stringify([true, true, true, true, true, 3])) errors.push("the map in place (CARD-22, CARD-26, CARD-27): " + still);
  // CARD-28, CARD-30 (#500): every session a leaf of the tree, the focus open with its objects; it follows the
  // terminal's tab; a node in both focuses is the same element (it glides, it is not drawn again)
  const focus = await ev(`(() => {
    const n = (ref, role) => ({kind: "task", ref, role, key: ref, children: []});
    const s = (id, tty, roots, mention) => ({entry: {id, title: id, color: "blue"}, tty, lane: "done", label: {text: "x"}, tree: {roots, groups: {owned: [], mention, hidden: []}}});
    const ss = [s("a", "t1", [n("ABC-1", "own")], [n("ABC-2", "mention")]), s("b", "t2", [], [n("ABC-1", "mention"), n("ABC-3", "mention")]), s("c", "t3", [n("ABC-3", "own")], [])];
    const box = document.createElement("div"); box.style.width = "1000px"; document.body.append(box);
    const front = FRONT;
    const draw = tty => { FRONT = {tty}; const r = mapView(ss); if (r.parentNode !== box) box.append(r); mapApply(); return [...MAPV.nodes.keys()].sort().join(" "); };
    const one = draw("t1"), keep = MAPV.nodes.get("s:b").el, two = draw("t3"), same = MAPV.nodes.get("s:b").el === keep;
    // the focus's leaf is marked, the leaves linked to it lit; a click on a leaf goes to the session, as its card does
    // (CARD-22, #650); ◎ puts it in focus; ⋯ and a right click open the card's own menu, "Put in focus" in it
    const tiles = ["s:a", "s:b", "s:c"].map(k => { const c = MAPV.nodes.get(k).el.classList; return c.contains("center") ? "focus" : c.contains("lit") ? "lit" : "-"; }).join(",");
    const g0 = goTo; let went = ""; goTo = x => { went = x.entry.id; }; box.querySelector('[data-k="s:b"] .mn-name').click(); goTo = g0; const go = went + "/" + MAPF.key;
    const menuOf = open => { closeChipMenu(); open(); const m = document.querySelector(".cm-menu"), has = !!m && m.textContent.includes(t("cmOnBoard")) && m.textContent.includes(t("mapFocusOn")) && !m.textContent.includes(t("cmOnMap")) && m.textContent.includes(t("cmOpen", "Claude")); closeChipMenu(); return has; };
    const v0 = VIEW; VIEW = "map";
    const menus = [menuOf(() => box.querySelector('[data-k="s:b"] .mn-dots').click()),
      menuOf(() => box.querySelector('[data-k="s:b"]').dispatchEvent(new MouseEvent("contextmenu", {bubbles: true, clientX: 10, clientY: 10}))),
      !box.querySelector('[data-k="s:c"] .mn-aim'), !box.querySelector(".ms .mn-go:not(.mn-aim):not(.mn-dots)")].join("/");
    VIEW = v0;
    // CARD-27: the pointer over a line lights the line and its two ends; the line tells what it links
    const hit = box.querySelector(".ml-hit"); hit.dispatchEvent(new PointerEvent("pointerover", {bubbles: true}));
    const lineLit = [box.querySelectorAll(".ml.on").length, box.querySelectorAll(".mn.on").length, !!hit.querySelector("title").textContent].join("/");
    box.querySelector(".map-stage").dispatchEvent(new PointerEvent("pointerleave"));
    // CARD-28: a node's edge is where its text ends: no room left after it
    const gaps = [...box.querySelectorAll(".mo")].map(n => { const t = n.querySelector(".mo-t"), r = document.createRange(); r.selectNodeContents(t);
      const rs = [...r.getClientRects()].filter(x => x.width > 0), k = n.getBoundingClientRect().width / n.offsetWidth;
      return Math.round(n.getBoundingClientRect().width / k - (Math.max(...rs.map(x => x.right)) - Math.min(...rs.map(x => x.left))) / k); });
    const tight = gaps.every(g => g <= 12);
    const r0 = refresh; refresh = () => Promise.resolve(); box.querySelector('[data-k="s:a"] .mn-aim').click(); refresh = r0; const three = draw("t3");
    FRONT = front; box.remove(); MAPV.root = null; MAPV.nodes.clear(); MAPV.shown = {}; MAP.pos = null;
    Object.assign(MAPF, {key: null, hist: [], tty: undefined, view: null});
    return JSON.stringify([one, two, same, tiles, go, three, lineLit, tight || gaps, menus]); })()`, "the map's focus");
  if (focus !== JSON.stringify(["g:done k:task o:ABC-1 o:ABC-2 s:a s:b s:c", "g:done k:task o:ABC-3 s:a s:b s:c", true, "-,lit,focus", "b/s:c",
    "g:done k:task o:ABC-1 o:ABC-2 s:a s:b s:c", "1/2/true", true, "true/true/true/true"])) errors.push("the map's focus (CARD-22, CARD-27, CARD-28, CARD-30, #650): " + focus);
  // CARD-28 (#500): many sessions: each a leaf of its branch, the branches say how many; the whole tree fits the pane;
  // CARD-29: a leaf that waits for the user pulses; CARD-31: no strip and no trail above the map; CARD-30: the pin is an
  // icon among its controls
  const tree = await ev(`(async () => {
    const s = (i, tty, lane) => ({entry: {id: "n" + i, title: "A session with a rather long name number " + i, color: "blue"}, tty, lane, label: {text: "x"},
      tree: {roots: [{kind: "task", ref: "NAV-" + i, role: "own", key: "NAV-" + i, children: []}], groups: {owned: [], mention: [], hidden: []}}});
    const ss = Array.from({length: 14}, (_, i) => s(i, "nt" + i, ["me", "busy", "done", "done"][i % 4])), front = FRONT, r0 = refresh;
    Object.assign(ss[2], {lane: "wait", label: {code: "waits_on", arg: "Watch CI and merge PR 7"}});  // M-0b (#591, #597): its own branch
    Object.assign(ss[3], {lane: "others", label: {code: "waits_for", arg: "Ann's review"}});  // M-0c (#601): and waiting on others
    const box = document.createElement("div"); box.style.width = "900px"; document.body.append(box);
    try {
      refresh = () => Promise.resolve(); FRONT = {tty: "nt0"};
      const r = mapView(ss); box.append(r); mapApply();
      await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
      const vp = box.querySelector(".map").getBoundingClientRect(), ns = [...box.querySelectorAll(".mn")].map(n => n.getBoundingClientRect());
      const inside = ns.every(n => n.left >= vp.left - 1 && n.right <= vp.right + 1 && n.top >= vp.top - 1 && n.bottom <= vp.bottom + 1);
      const groups = [...box.querySelectorAll(".mg")].map(g => g.querySelector(".mn-name").textContent + " · " + g.querySelector(".mg-n").textContent).join("|"), pin = box.querySelector(".map-zoom .map-follow");
      for (const width of [360, 680, 1100]) {  // PANE-19 (#587): the legend and the zoom never overlap, in the strip kept for them
        box.style.width = width + "px";
        const vp = box.querySelector(".map"), rect = cls => box.querySelector(cls).getBoundingClientRect();
        const legend = rect(".map-legend"), zoom = rect(".map-zoom"), bounds = rect(".map");
        if (legend.right > zoom.left && legend.bottom > zoom.top || legend.top < bounds.bottom - mapToolsHeight(vp) - 1)
          throw Error("map tools overlap or outside their strip at " + width);
      }
      box.style.width = "";
      return [box.querySelectorAll(".ms").length + "/" + box.querySelectorAll(".ms.lane-me > .dot").length, groups === [t("mapGrp_me") + " · 4", t("mapGrp_busy") + " · 4", t("mapGrp_wait") + " · 1", t("mapGrp_others") + " · 1", t("mapGrp_done") + " · 4"].join("|") || groups,
        inside, !box.querySelector(".map-nav, .map-bar, .map-trail"), !!pin && !!pin.querySelector("svg") && !pin.textContent.trim(),
        [...box.querySelectorAll(".ms .mn-bd.await")].map(x => x.title).sort().join() === [t("act_waits_on") + ": Watch CI and merge PR 7", t("act_waits_for") + ": Ann's review"].sort().join()].join();
    } finally {
      refresh = r0; FRONT = front; box.remove(); MAPV.root = null; MAPV.nodes.clear(); MAPV.shown = {}; MAP.pos = null;
      Object.assign(MAPF, {key: null, hist: [], tty: undefined, view: null});
    } })()`, "the map's tree");
  if (tree !== "14/4,true,true,true,true,true") errors.push("the map's tree: leaves, branches, fits, no strip, the pin (CARD-28, CARD-29, CARD-30, CARD-31, #500): " + tree);
  // M-0a (#602): the map and the Board are views of the same states: each session the same word, sign and tip in both
  const views = await ev(`(async () => {
    const mk = (id, lane, label, more = {}) => ({entry: {id, title: "Session " + id, color: "blue", ...(more.entry || {})}, tty: "vt" + id, lane, label,
      tree: {roots: [], groups: {owned: [], mention: [], hidden: []}}, status_since: Date.now() / 1000 - 60, ...more, ...(more.entry ? {entry: {id, title: "Session " + id, color: "blue", ...more.entry}} : {})});
    const ss = [mk("q", "me", {code: "question"}), mk("p", "me", {code: "permission", arg: "Bash"}), mk("b", "busy", {code: "working"}),
      mk("w", "wait", {code: "waits_on", arg: "Watch CI"}), mk("o", "others", {code: "waits_for", arg: "Ann's review"}),
      mk("f", "done", {code: "ready"}, {entry: {turn_mark: {mark: "💡", words: "Add a test?"}}}), mk("z", "snoozed", {code: "question", snoozed: true}),
      mk("i", "done", {code: "ready"})];
    const box = document.createElement("div"); box.style.width = "1000px"; document.body.append(box);
    try {
      const r = mapView(ss); box.append(r); mapApply();
      await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
      const bad = [];
      for (const s of ss) {
        const row = liveCard(s), status = row.querySelector(".board-status"), leaf = box.querySelector('[data-k="s:' + s.entry.id + '"]') ||
          [...box.querySelectorAll(".ms")].find(n => n.title.startsWith("Session " + s.entry.id + "\\n"));
        const st = stateOf(s), tip = leaf && leaf.title.split("\\n")[1], mark = leaf && leaf.querySelector(".mn-bd.await");
        if (!leaf || tip !== st.tip || status.title !== st.tip || !status.textContent.endsWith(st.word) ||
            (status.dataset.icon || "") !== (st.icon || "") || (mark ? mark.dataset.icon : "") !== (st.icon || "")) bad.push(s.entry.id + ":" + tip + "|" + status.title + "|" + status.dataset.icon);
        // #616: a branch is a status: the map's branch, the Board's filter and count and the word are the same state
        if (mapLane(s) !== st.lane || boardLane(s) !== st.lane || st.word !== t({me: "act_question", busy: "act_busy", wait: "act_waits_on", others: "act_waits_for", done: "act_done", snoozed: "act_snoozed"}[st.lane]) || st.word !== status.textContent.replace("● ", ""))
          bad.push(s.entry.id + ":lane " + mapLane(s) + "/" + boardLane(s) + "/" + st.lane + "/" + st.word);
      }
      const p = stateOf(ss[1]), f = stateOf(ss[5]);
      return [bad.join(","), f.word === t("act_done") && f.detail === "Add a test?" && f.tip === t("act_offer") + ": Add a test?", f.icon,
        p.word === t("act_question") && p.detail === t("why_perm", "Bash"), new Set(ss.map(s => stateOf(s).lane)).size].join("/");
    } finally { box.remove(); MAPV.root = null; MAPV.nodes.clear(); MAPV.shown = {}; MAP.pos = null; Object.assign(MAPF, {key: null, hist: [], tty: undefined, view: null}); }
  })()`, "one state, two views");
  if (views !== "/true/bulb/true/6") errors.push("the map and the Board say the same; a branch is a status (M-0a, #602, #616): " + views);
  // S-22 (#628): one headline in every view: the Board's row, the map's leaf, Recaps and Your turn's name
  const heads = await ev(`(async () => {
    const s = {entry: {id: "hd1", color: "blue", first_prompt: "Hi Ann, can you look?"}, name: "Ledger cleanup", focus: "Fix the rounding", tty: "vthd",
      lane: "done", label: {code: "ready"}, status_since: Date.now() / 1000 - 60,
      tree: {roots: [{kind: "task", ref: "PAY-7", children: [{kind: "branch"}]}], groups: {owned: [], mention: [], hidden: []}}};
    const want = Session.title(s), box = document.createElement("div"); box.style.width = "1200px"; document.body.append(box);
    try {
      const row = liveCard(s), board = [row.querySelector(".board-identity strong").textContent,
        [...row.querySelectorAll(".board-identity .board-context a, .board-identity .board-context span")].map(n => n.textContent).find(x => x === "PAY-7"),
        row.querySelector(".board-goal").textContent].filter(Boolean).join(" · ");
      const r = mapView([s]); box.append(r); mapApply(); await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
      const leaf = [...box.querySelectorAll(".ms .mn-name")].map(n => n.textContent).find(x => x.startsWith("Ledger"));
      const rc = $("lRecaps"); rc.dataset.sig = ""; renderRecaps([{sid: "hd1", name: "Ledger cleanup", task: "Fix the rounding", done: "d", next: "", at: Date.now() / 1000, live: true, n_earlier: 0}], [s]);
      const recap = rc.querySelector(".rc-name").textContent;
      rc.dataset.sig = ""; renderRecaps([], []);
      OPEN.add("hd1"); const card = liveCard(s).querySelector(".top .name"); OPEN.delete("hd1");  // #627 A: the open card too
      const cardOk = card.textContent === Session.parts(s).name && card.title === want;
      return [want, board === want, leaf === want, recap === want, waitName(s) === want, cardOk].join("|");
    } finally { box.remove(); MAPV.root = null; MAPV.nodes.clear(); MAPV.shown = {}; MAP.pos = null; Object.assign(MAPF, {key: null, hist: [], tty: undefined, view: null}); }
  })()`, "one headline");
  if (heads !== "Ledger cleanup · PAY-7 · Fix the rounding|true|true|true|true|true") errors.push("one headline in every view (S-22, #628): " + heads);
  // #514: CARD-31 a folded branch keeps the focus, its links and the terminal's leaf, "+N folded" opens it; CARD-28 the
  // waiting branch names who waits longest (a click: focus), n goes to the next waiting one; CARD-29 ✗ CI and 💬 on a
  // leaf; CARD-30 >_ on the terminal's leaf, apart from the focus
  const board = await ev(`(async () => {
    const n = (ref, role) => ({kind: "task", ref, role, key: ref, children: []}), now = Date.now() / 1000;
    const s = (id, lane, tty, since, roots, mention) => ({entry: {id, title: "S " + id, color: "blue"}, tty, lane, status_since: since, label: {text: "x"},
      tree: {roots, groups: {owned: [], mention, hidden: []}}});
    const ss = [s("w1", "me", "t1", now - 600, [n("BRD-1", "own")], []), s("w2", "me", "t2", now - 3900, [], []), s("f1", "done", "t3", now - 60, [], [n("BRD-1", "mention")]),
      s("f2", "done", "t4", now - 60, [], []), s("f3", "done", "t5", now - 60, [], []), s("f4", "done", "t6", now - 60, [], [])];
    const front = FRONT, r0 = refresh, prs0 = Radar.getPrs(), last0 = LAST, feeds0 = Radar.feed("teams"), out = [];
    const box = document.createElement("div"); box.style.width = "1100px"; document.body.append(box);
    try {
      refresh = () => Promise.resolve(); MAP_FOLD = new Set(["done"]); FRONT = {tty: "t5"}; window.__view0 = VIEW; VIEW = "map"; MAPF.follow = false; MAPF.key = "s:w1"; LAST = {live: ss};
      Radar.setPrs({mine: [{key: "p1", card_of: "w2", builds: [{state: "failed", conf_name: "Build"}], reasons: []}], reviews: []});
      Radar.setFeed("teams", {enabled: true, items: [{id: "m1", card_of: "w1", title: "Ask"}, {id: "m2", card_of: "w1", title: "Ask 2"}], errors: [], groups: []});
      const draw = () => { const r = mapView(ss); if (r.parentNode !== box) box.append(r); mapApply(); return [...MAPV.nodes.keys()].filter(k => /^[sf]:/.test(k)).sort().join(" "); };
      out.push(draw());  // f1: linked to the focus; f3: the terminal's; f2, f4 folded
      const more = box.querySelector('[data-k="f:done"]'), g = box.querySelector('[data-k="g:done"]');
      out.push(more && more.textContent === t("mapFolded", 2) && g.getAttribute("aria-expanded") === "false" && g.querySelector(".mg-n").textContent === "4");
      const leaf = k => box.querySelector('[data-k="' + k + '"]');
      out.push([!!leaf("s:f3").querySelector(".mn-term"), !leaf("s:w1").querySelector(".mn-term"), leaf("s:w1").classList.contains("center")].join("/"));
      out.push([leaf("s:w2").querySelector(".mn-bd.red") ? "red" : "-", (leaf("s:w1").querySelector(".mn-bd.ask") || {}).textContent || "-"].join("/"));
      const lg = box.querySelector('[data-k="g:me"] .mg-long');
      out.push(!!lg && !!lg.querySelector("svg.ic") && lg.textContent.startsWith(" " + t("mapLongest")));  // a drawn clock (#522)
      lg.click(); out.push(MAPF.key);  // w2 waits longest
      document.body.dispatchEvent(new KeyboardEvent("keydown", {key: "n", bubbles: true})); out.push(MAPF.key);  // after w2: w1 (round)
      more.click(); out.push(draw(), JSON.parse(localStorage.getItem("mc.mapFold")).join());
      box.querySelector('[data-k="g:done"]').click(); out.push(draw().includes("f:done"));
    } catch (e) { out.push("ERR " + e.message); } finally {
      refresh = r0; FRONT = front; Radar.setPrs(prs0); LAST = last0; VIEW = window.__view0; Radar.setFeed("teams", feeds0); MAP_FOLD = new Set(); localStorage.removeItem("mc.mapFold");
      box.remove(); MAPV.root = null; MAPV.nodes.clear(); MAPV.shown = {}; MAP.pos = null; MAPF.follow = true;
      Object.assign(MAPF, {key: null, hist: [], tty: undefined, view: null});
    }
    return JSON.stringify(out); })()`, "the map as a board");
  if (board !== JSON.stringify(["f:done s:f1 s:f3 s:w1 s:w2", true, "true/true/true", "red/2", true, "s:w2", "s:w1",
    "s:f1 s:f2 s:f3 s:f4 s:w1 s:w2", "", true])) errors.push("the map as a board (CARD-28, CARD-29, CARD-30, CARD-31, #514): " + board);
  // #515: the map as a navigator. CARD-26 the tree stays when the focus changes, ← Back restores the focus and its view;
  // CARD-22 a click on an object or a line puts it (its far end) in focus; CARD-27 lines to other leaves show on hover,
  // the leaf says what it shares; CARD-28 "More N", the keys, the narrow pane
  const nav = await ev(`(async () => {
    const n = (ref, role) => ({kind: "task", ref, role, key: ref, children: []});
    const s = (id, roots, mention) => ({entry: {id, title: "S " + id, color: "blue"}, tty: "t" + id, lane: "done", label: {text: "x"}, tree: {roots, groups: {owned: [], mention, hidden: []}}});
    const ss = [s("a", [n("NAV-1", "own")], [1, 2, 3, 4, 5, 6].map(i => n("MEN-" + i, "mention"))), s("b", [], [n("NAV-1", "mention")]), s("c", [], []), s("d", [], [])];
    const front = FRONT, r0 = refresh, last0 = LAST, view0 = VIEW, out = [];
    const box = document.createElement("div"); box.style.width = "1100px"; document.body.append(box);
    const draw = () => { const r = mapView(ss); if (r.parentNode !== box) box.append(r); mapApply(); };
    const rect = k => { const b = box.querySelector('[data-k="' + k + '"]').getBoundingClientRect(); return Math.round(b.x) + "," + Math.round(b.y); };
    const key = k => document.body.dispatchEvent(new KeyboardEvent("keydown", {key: k, bubbles: true}));
    try {
      refresh = () => Promise.resolve(); FRONT = {}; MAPF.follow = false; MAP_FOLD = new Set(); MAP_GST = {}; LAST = {live: ss}; VIEW = "map";
      MAPF.key = "s:a"; draw();
      const objs = () => [...MAPV.nodes.keys()].filter(k => k.startsWith("o:")).length, kt = () => box.querySelector('[data-k="k:task"]');
      out.push(kt().querySelector(".mk-n").textContent + "/" + objs());
      const far = MAPV.paths.find(p => p.a === "s:b"), sh = box.querySelector('[data-k="s:b"] .mn-sh');
      out.push([far.el.classList.contains("far"), getComputedStyle(far.el).opacity, sh && sh.textContent === "1" && sh.title === t("mapShares", "NAV-1")].join("/"));
      mapLight("o:NAV-1"); out.push(far.el.classList.contains("on") && box.querySelector(".map-wrap").classList.contains("lit")); mapLight(null);
      mapSetView({k: 0.8, x: 10, y: 20}); const before = rect("s:c");
      box.querySelector('[data-k="o:NAV-1"]').click(); draw();
      out.push(MAPF.key, rect("s:c") === before, box.querySelector(".map-stage").style.transform.includes("scale(0.8)"));
      const hit = [...box.querySelectorAll(".ml-hit")].find(h => MAPV.paths[+h.dataset.i].a === "s:b");
      hit.dispatchEvent(new MouseEvent("click", {bubbles: true})); draw(); out.push(MAPF.key);
      mapSetView({k: 1.5, x: 0, y: 0}); key("ArrowLeft"); draw();
      out.push(MAPF.key + "/" + box.querySelector(".map-stage").style.transform.includes("scale(0.8)"));
      MAPF.key = "s:a"; draw(); key("ArrowDown"); draw(); out.push(MAPF.key); key("ArrowRight"); draw(); out.push(MAPF.key);
      // #522: a click on a group steps it: active, all, folded; the buttons set every group
      MAPF.key = "s:a"; draw(); kt().click(); draw(); kt().click(); draw(); out.push(objs() + "/" + kt().classList.contains("folded"));
      [...box.querySelectorAll(".map-gs button")][1].click(); draw(); out.push(objs() + "/" + box.querySelectorAll(".map-gs button.on").length);
      [...box.querySelectorAll(".map-gs button")][2].click(); draw(); out.push(box.querySelector(".map-gs button:nth-child(3)").classList.contains("on") && Object.keys(MAP_GST).length === MAP_KINDS_G.length + MAP_MEAN.length);  // #553: the meanings' groups too
      MAPF.key = "s:a"; draw(); const near = [...box.querySelectorAll(".ml-hit")].find(h => MAPV.paths[+h.dataset.i].a === "k:task" && MAPV.paths[+h.dataset.i].b === "o:NAV-1");  // the focus's line comes from the group (#522)
      near.dispatchEvent(new MouseEvent("click", {bubbles: true})); draw(); out.push(MAPF.key);  // from the focus: the object
      box.style.width = "700px"; MAPV.root = null; MAPV.nodes.clear(); MAPV.shown = {}; MAP.pos = null; box.replaceChildren(); MAPF.view = null; MAPF.key = "s:a"; draw(); draw();
      const P = MAP.pos; out.push(MAPV.narrow && P["o:NAV-1"].x < P["s:a"].x + 100 && P["o:NAV-1"].y > P["s:a"].y && P["s:b"].y > P["o:NAV-1"].y);
    } catch (e) { out.push("ERR " + e.message); } finally {
      refresh = r0; FRONT = front; LAST = last0; VIEW = view0; MAP_GST = {}; localStorage.removeItem("mc.mapGroups"); MAPF.follow = true;
      box.remove(); MAPV.root = null; MAPV.nodes.clear(); MAPV.shown = {}; MAP.pos = null;
      Object.assign(MAPF, {key: null, hist: [], tty: undefined, view: null, shown: null, restore: undefined}); MAPF.views.clear();
    }
    return JSON.stringify(out); })()`, "the map as a navigator");
  if (nav !== JSON.stringify(["7/7", "true/0/true", true, "o:NAV-1", true, true, "s:b", "o:NAV-1/true", "s:b", "o:NAV-1", "0/true", "7/1", true, "o:NAV-1", true]))
    errors.push("the map as a navigator (CARD-22, CARD-26, CARD-27, CARD-28, #515): " + nav);
  // #516: CARD-28 a task in focus says how many sessions it has, its PRs, branches and builds (state in words) and the
  // messages that name it stand right of it; a click on a part puts its PR in focus; CARD-27 a line's tip says why
  const objFocus = await ev(`(async () => {
    const chain = (ref, state, status) => ({kind: "chain", ref, role: "own", tc: {state, status, title: "Build " + ref, chain_url: "https://ci/" + ref}, children: []});
    const pr = ref => ({kind: "pr", ref, role: "own", label: "repo#7", children: []});
    const s = (id, roots, mention) => ({entry: {id, title: "S " + id, color: "blue"}, tty: "t" + id, lane: "done", label: {text: "x"}, tree: {roots, groups: {owned: [], mention: mention || [], hidden: []}}});
    const ss = [s("a", [{kind: "task", ref: "OBJ-1", role: "own", key: "OBJ-1", children: [{kind: "branch", ref: "b1", repo: "r", role: "own", children: [pr("https://git/r/pull/7"), chain("c1", "finished", "FAILURE")]}]}]),
      s("b", [], [{kind: "task", ref: "OBJ-1", role: "mention", key: "OBJ-1", children: []}])];
    const front = FRONT, r0 = refresh, feeds0 = Radar.feed("teams"), out = [];
    const box = document.createElement("div"); box.style.width = "1300px"; document.body.append(box);
    const draw = () => { const r = mapView(ss); if (r.parentNode !== box) box.append(r); mapApply(); };
    try {
      refresh = () => Promise.resolve(); FRONT = {}; MAPF.follow = false; MAP_FOLD = new Set();
      Radar.setFeed("teams", {enabled: true, items: [{id: "m1", where: "Release room", title: "is OBJ-1 ready?", keys: ["OBJ-1"], url: "https://teams/x"}], errors: [], groups: []});
      MAP_SIZE.set("g:me", {w: 172, h: 50}); MAPF.key = "o:OBJ-1"; draw();
      out.push(!MAP_SIZE.has("g:me"));  // CARD-28 (#514): none waits, the waiting branch's room goes
      const ks = [...MAPV.nodes.keys()].filter(k => /^[pbq]:/.test(k)).sort().join(" ");
      out.push(ks, (box.querySelector('[data-k="o:OBJ-1"] .mo-ns') || {}).textContent === t("mapNSessions", 2));
      out.push(box.querySelector('[data-k="b:c1"]').textContent.includes(t("mapBuildFail")), box.querySelector('[data-k="q:teams:m1"]').textContent.includes("Release room"));
      const P = MAP.pos; out.push(P["b:c1"].x > P["o:OBJ-1"].x && P["q:teams:m1"].x === P["b:c1"].x);
      const tips = [...box.querySelectorAll(".ml-hit title")].map(x => x.textContent);
      out.push(tips.some(x => x.endsWith(" · " + t("mapWhy_itsWork"))) && tips.some(x => x.endsWith(" · " + t("mapWhy_named"))) && tips.includes(t("mapMsgTip")));
      out.push(box.querySelectorAll(".ml.part").length);
      mapSetView({k: 1, x: 700, y: 0});  // CARD-26 (#516): a kept view where the next focus would not fit
      box.querySelector('[data-k="p:https://git/r/pull/7"]').click(); draw(); out.push(MAPF.key);
      await new Promise(r => setTimeout(r, 450));  // the glide
      const vp = box.querySelector(".map").getBoundingClientRect();
      out.push([...box.querySelectorAll(".mn")].every(n => { const r = n.getBoundingClientRect(); return r.left >= vp.left - 1 && r.right <= vp.right + 1; }));
    } catch (e) { out.push("ERR " + e.message); } finally {
      refresh = r0; FRONT = front; Radar.setFeed("teams", feeds0); MAPF.follow = true;
      box.remove(); MAPV.root = null; MAPV.nodes.clear(); MAPV.shown = {}; MAP.pos = null;
      Object.assign(MAPF, {key: null, hist: [], tty: undefined, view: null, shown: null, restore: undefined}); MAPF.views.clear();
    }
    return JSON.stringify(out); })()`, "an object in focus");
  if (objFocus !== JSON.stringify([true, "b:c1 p:https://git/r/pull/7 q:teams:m1", true, true, true, true, true, 2, "o:https://git/r/pull/7", true]))
    errors.push("an object in focus (CARD-27, CARD-28, #516): " + objFocus);
  // CARD-28: a session's finished tasks and PRs (two or more) fold into "Finished · N"; a click shows them; a session
  // linked only through them is not lit
  const fin = await ev(`(async () => {
    const n = (kind, ref, more) => ({kind, ref, role: "own", key: ref, children: [], ...more});
    const s = (id, roots, mention) => ({entry: {id, title: "S " + id, color: "blue"}, tty: "t" + id, lane: "done", label: {text: "x"}, tree: {roots, groups: {owned: [], mention: mention || [], hidden: []}}});
    const ss = [s("a", [n("task", "FIN-1"), n("task", "FIN-2", {done: true}), n("pr", "https://git/r/pull/1", {state: "MERGED", done: true}), n("pr", "https://git/r/pull/2", {state: "DECLINED", done: true})]),  // M-0n: done as the server marks it
      s("b", [], [{kind: "pr", ref: "https://git/r/pull/1", role: "mention", children: []}])];
    const r0 = refresh, out = [];
    const box = document.createElement("div"); box.style.width = "1100px"; document.body.append(box);
    const draw = () => { const r = mapView(ss); if (r.parentNode !== box) box.append(r); mapApply(); };
    try {
      refresh = () => Promise.resolve(); MAPF.follow = false; MAP_FOLD = new Set(); MAP_GST = {}; MAPF.key = "s:a"; draw();
      const objs = () => [...MAPV.nodes.keys()].filter(k => k.startsWith("o:")).sort().join(" ");
      out.push((box.querySelector('[data-k="z:task"]') || {}).textContent, (box.querySelector('[data-k="z:pr"]') || {}).textContent, objs(), MAPV.nodes.get("s:b").el.classList.contains("lit"));
      box.querySelector('[data-k="z:pr"]').click(); draw();
      out.push(objs(), !box.querySelector('[data-k="z:pr"]'), MAPV.nodes.get("s:b").el.classList.contains("lit"), MAPV.nodes.get("o:https://git/r/pull/1").el.classList.contains("done"));
      // #522: a folded group: no objects, and the pointer on it lights the sessions they lead to; its state is kept
      box.querySelector('[data-k="k:pr"]').click(); draw(); mapLight("k:pr");
      out.push(objs(), MAPV.nodes.get("s:b").el.classList.contains("on"), JSON.parse(localStorage.getItem("mc.mapGroups")).pr); mapLight(null);
      // #522: ⓘ opens the key of the marks, and closes it
      box.querySelector(".map-ki").click(); const rows = box.querySelectorAll(".map-key-r").length; box.querySelector(".map-ki").click();
      out.push(rows + "/" + box.querySelectorAll(".map-key-r").length);
      // #522: "Sessions: N" only from two
      MAPF.key = "o:https://git/r/pull/1"; draw(); const two = box.querySelector(".mo-ns");
      MAPF.key = "o:FIN-1"; draw(); out.push(two && two.textContent === t("mapNSessions", 2), !box.querySelector(".mo-ns"));
    } catch (e) { out.push("ERR " + e.message); } finally {
      refresh = r0; MAP_GST = {}; localStorage.removeItem("mc.mapGroups"); MAPF.follow = true; MAPV.keyOpen = false;
      box.remove(); MAPV.root = null; MAPV.nodes.clear(); MAPV.shown = {}; MAP.pos = null;
      Object.assign(MAPF, {key: null, hist: [], tty: undefined, view: null, shown: null, restore: undefined}); MAPF.views.clear();
    }
    return JSON.stringify(out); })()`, "finished objects");
  const finWant = await ev(`JSON.stringify([t("mapFin", 1), t("mapFin", 2), "o:FIN-1", false, "o:FIN-1 o:https://git/r/pull/1 o:https://git/r/pull/2", true, true, true,
    "o:FIN-1", true, "fold", "5/0", true, true])`, "finished want");
  if (fin !== finWant) errors.push("groups: finished ones as a row (CARD-28, #522): " + fin);
  await ev(`(() => { MAP_FOLD = window.__fold0; })()`, "map fold back");
  // CARD-16: one button folds every open card (a fold inside a card stays as it was); it shows while a card is open
  const folded = await ev(`(() => {
    const was = new Set(OPEN), r0 = refresh; refresh = () => Promise.resolve(); refresh.local = false;
    OPEN = new Set(["x1", "a:y2", "grp:x1|grp:mention"]); $("bCollapse").hidden = false;
    $("bCollapse").click();
    const left = [...OPEN].sort().join(",");
    OPEN = was; refresh = r0;
    return left; })()`, "collapse all");
  if (folded !== "grp:x1|grp:mention") errors.push("collapse all (CARD-16): " + folded);
  // CARD-14: a click on a card goes to the session (a closed one resumed); only the fold mark folds and opens; a
  // click on a link or with text selected does not go
  const clicks = await ev(`(() => {
    const log = [], os = openSession, tg = toggle;
    openSession = x => log.push("go " + x.sid); toggle = id => log.push("fold " + id);
    const e = {id: "e1", title: "Old work", short: "~/w", last_ts: "2026-11-30T10:00:00Z", tree: {roots: [], groups: {owned: [], mention: [], hidden: []}}};
    for (const open of [false, true]) {
      if (open) OPEN.add("a:e1"); else OPEN.delete("a:e1");
      const c = archCard(e); document.body.append(c);
      c.querySelector(".name").click(); c.querySelector(".tog").click();
      c.remove();
    }
    OPEN.delete("a:e1"); openSession = os; toggle = tg;
    return log.join(", "); })()`, "card clicks");
  if (clicks !== "go e1, fold a:e1, go e1, fold a:e1") errors.push("card clicks (CARD-14): " + clicks);
  // PANE-18 (#586): a fold mark from the keyboard: Tab reaches it, Enter and Space fold and open, the focus stays on it;
  // the switches say whether they are on, Settings which tab is current
  const kb = await ev(`(async () => {
    const e = {id: "k1", title: "Kb", short: "~/w", last_ts: "2026-11-30T10:00:00Z", tree: {roots: [], groups: {owned: [], mention: [], hidden: []}}};
    const box = document.createElement("div"); document.body.append(box);
    const tg = toggle, log = []; toggle = id => { log.push(id); OPEN.has(id) ? OPEN.delete(id) : OPEN.add(id); box.replaceChildren(archCard(e)); };
    try {
      OPEN.delete("a:k1"); box.replaceChildren(archCard(e));
      const m = () => box.querySelector(".tog"), m0 = m();
      const reach = m0.tabIndex === 0 && m0.getAttribute("role") === "button" && m0.getAttribute("aria-expanded") === "false";
      m0.focus(); m0.dispatchEvent(new KeyboardEvent("keydown", {key: "Enter", bubbles: true}));
      const opened = log.join() === "a:k1" && m().getAttribute("aria-expanded") === "true" && document.activeElement === m();
      m().dispatchEvent(new KeyboardEvent("keydown", {key: " ", bubbles: true}));
      m().dispatchEvent(new KeyboardEvent("keydown", {key: "x", bubbles: true}));
      const closed = log.length === 2 && m().getAttribute("aria-expanded") === "false" && document.activeElement === m();
      const views = [...document.querySelectorAll(".viewsw button")], pressed = views.length > 1 && views.every(b => b.getAttribute("aria-pressed") === String(b.dataset.view === VIEW));
      await openSettings("appearance");
      const cur = [...document.querySelectorAll("#sTabs .stab")].filter(b => b.getAttribute("aria-current") === "page");
      const themes = [...document.querySelectorAll("#sBody button.tp")], onTheme = themes.filter(b => b.getAttribute("aria-pressed") === "true");
      $("dSettings").close();
      return [reach, opened, closed, pressed, cur.length === 1 && cur[0].classList.contains("on"), themes.length > 0 && onTheme.length === 1].join();
    } catch (x) { return "ERR " + x.message; } finally { toggle = tg; OPEN.delete("a:k1"); box.remove(); } })()`, "keyboard");
  if (kb !== "true,true,true,true,true,true") errors.push("keyboard and screen readers (PANE-18, #586): " + kb);
  // PANE-18 (#590): not by a colour alone: the chosen theme's check mark, a hidden legend kind struck through, a seen Radar
  // row readable (not see-through), Poster's search button readable on its dark header
  const notColor = await ev(`(async () => {
    const lum = rgb => rgb.match(/[0-9.]+/g).slice(0, 3).reduce((s, v, i) => { const c = v / 255; return s + [0.2126, 0.7152, 0.0722][i] * (c <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4); }, 0);
    const th0 = document.documentElement.dataset.theme, out = [];
    try {
      await openSettings("appearance");
      const on = document.querySelector("#sBody button.tp.on"), off = document.querySelector("#sBody button.tp:not(.on)");
      out.push(!!on && getComputedStyle(on, "::after").content !== "none" && getComputedStyle(off, "::after").content === "none");
      $("dSettings").close();
      const lg = document.createElement("button"); lg.className = "map-lg off"; document.body.append(lg);
      out.push(getComputedStyle(lg).textDecorationLine.includes("line-through")); lg.remove();
      const row = document.createElement("div"); row.className = "rs-row faded"; row.innerHTML = '<a class="rs-title">x</a>'; document.body.append(row);
      out.push(getComputedStyle(row).opacity === "1"); row.remove();
      document.documentElement.dataset.theme = "poster"; await new Promise(r => requestAnimationFrame(r));
      const s = getComputedStyle($("openFind")), a = lum(s.backgroundColor), b = lum(s.color);
      out.push((Math.max(a, b) + .05) / (Math.min(a, b) + .05) >= 4.5);
    } catch (x) { out.push("ERR " + x.message); } finally { document.documentElement.dataset.theme = th0; }
    return out.join(); })()`, "not by a colour alone");
  if (notColor !== "true,true,true,true") errors.push("not by a colour alone (PANE-18, #590): " + notColor);
  // S-12 (#493): a closed session's card in a place offers Remove the place: the same call as Settings', what would be
  // lost shown first, a second click confirms; a card outside a place has none; the click does not go to the session
  const plRm = await ev(`(async () => {
    const calls = [], a0 = api, os = openSession, la = loadArchive; let went = 0, reloaded = 0;
    openSession = () => went++; loadArchive = () => reloaded++;
    api = async (u, b) => { calls.push(u + " " + b.path + " " + b.confirm); return b.confirm ? {removed: b.path} : {lost: [{repo: "svc", changes: 2, commits: 1}]}; };
    const e = p => ({id: "e9", title: "Old", short: "~/w", last_ts: "2026-11-30T10:00:00Z", place: p, tree: {roots: [], groups: {owned: [], mention: [], hidden: []}}});
    try {
      OPEN.add("a:e9");
      const none = !archCard(e(null)).querySelector(".pl-rm");
      const c = archCard(e("/p/ABC-1")); document.body.append(c);
      const b = c.querySelector(".pl-rm"), first = b.textContent === t("plRemove");
      b.click(); await new Promise(r => setTimeout(r, 50));
      const lost = c.querySelector(".pl-lost").textContent === t("plLost", "svc", 2, 1) && b.textContent === t("plRemoveAnyway");
      b.click(); await new Promise(r => setTimeout(r, 50));
      c.remove();
      return [none, first, lost, calls.join("|") === "/api/places/remove /p/ABC-1 false|/api/places/remove /p/ABC-1 true", reloaded === 1, went === 0].join();
    } finally { api = a0; openSession = os; loadArchive = la; OPEN.delete("a:e9"); } })()`, "place remove");
  if (plRm !== "true,true,true,true,true,true") errors.push("Remove the place from a card (S-12, #493): " + plRm);
  // REC-3, REC-4: one row per session, history opens inline;
  // expand first, then use an explicit Go to or Resume action
  const feed = await ev(`(() => {
    const calls = [], g0 = goTo, o0 = openSession;
    goTo = s => { calls.push("go " + s.entry.id); return Promise.resolve(); }; openSession = s => { calls.push("resume " + s.sid); return Promise.resolve(true); };
    const now = Date.now() / 1000, live = [{entry: {id: "a1", color: "blue"}, name: "Board"}];
    const items = [{sid: "a1", name: "Board", task: "Radar", done: "PR 407", next: "Check it", at: now - 60, live: true, n_earlier: 1},
                   {sid: "b2", name: "Docker", task: "Images", done: "Built", next: "", at: now - 3600, live: false, n_earlier: 0}];
    RC_STEPS.set("a1", {key: (now - 60) + ":1", steps: [{at: now - 900, done: "Tests"}]});  // #613: as asked for when opened
    renderRecaps(items, live);
    const pane = !!$("lRecaps").querySelector(".rc-item"), n = $("nRecaps").textContent;
    let rows = [...document.querySelectorAll("#lRecaps .rc-item")];
    const lines = rows[0].querySelectorAll(".rc-l").length + "/" + rows[1].querySelectorAll(".rc-l").length;
    rows[0].querySelector(".rc-more").click();
    const earlier = [...document.querySelectorAll("#lRecaps .rc-d")].map(x => x.textContent).join()
      + [...document.querySelectorAll("#lRecaps .rc-d")].map(x => { const c = getComputedStyle(x); return c.whiteSpace === "nowrap" && c.textOverflow === "ellipsis" && x.parentElement.title.endsWith(x.textContent) ? "" : " (not one line with its tip)"; }).join("");
    document.querySelector("#lRecaps .rc-d").click();
    document.querySelectorAll("#lRecaps .rc-more")[1].click();
    document.querySelectorAll("#lRecaps .rc-actions button").forEach(b => b.click());
    renderRecaps([], live); const gone = !!$("lRecaps").querySelector(".empty");
    goTo = g0; openSession = o0; RC_OPEN.clear(); RC_STEPS.clear();
    return [calls.join(), lines, pane, n, earlier, gone].join("|"); })()`, "sessions feed");
  if (feed !== "go a1,resume b2|2/1|true|2|Tests|true") errors.push("sessions feed (REC-3, REC-4): " + feed);
  // REC-3, REC-9, REC-10 (#605): in-layout feed, no read state or badge, compact rows.
  const rcLook = await ev(`(() => {
    const now = Date.now()/1000, ok = [], live = [{entry:{id:"read"}, lane:"me"}];
    const items = [{sid:"read", task:"Review changes", done:"Tests passed", waits:"user", next:"Ship it?", at:now, live:true},
      {sid:"closed", task:"Audit", done:"Complete", next:"None", waits:"none", at:now-50}];
    const before = $("lSess").clientWidth, rows = () => [...$("lRecaps").querySelectorAll(".rc-item")];
    $("panel-recaps").click();
    renderRecaps(items, live);
    ok.push(!$("rcPane").hidden, $("lSess").clientWidth < before, !JSON.parse(localStorage.getItem("mc.panes")).includes("recaps"),
      $("badge-recaps").hidden, !$("rcPane").querySelector(".rc-tools, #rcRead, #rcUnread"), rows()[0].querySelector(".rc-name").textContent === items[0].task,
      !!rows()[0].querySelector(".rc-ask"), !rows()[1].querySelector(".rcNext"),
      getComputedStyle(rows()[1]).borderTopWidth === "1px", getComputedStyle(rows()[0]).boxShadow === "none");
    const card = el("div", {class:"card", "data-sid":"read"}); $("lSess").append(card);
    for (const [source, target] of [[card,rows()[0]], [rows()[0],card]]) {
      source.dispatchEvent(new MouseEvent("mouseover", {bubbles:true})); ok.push(target.classList.contains("rc-peer"));
      source.dispatchEvent(new MouseEvent("mouseout", {bubbles:true})); ok.push(!target.classList.contains("rc-peer"));
    }
    card.remove();
    rows()[0].querySelector(".rc-more").click();
    ok.push(rows().length === 2, rows()[0].classList.contains("open"), $("badge-recaps").hidden, localStorage.getItem("mc.rcRead") === null);
    rows()[0].querySelector(".rc-more").click(); ok.push(rows().length === 2);
    renderRecaps([items[0], {...items[1], at:now+10, changed:now+10}], [{entry:{id:"read"}, lane:"busy"}]);  // a change goes on top
    ok.push($("badge-recaps").hidden, rows()[0].dataset.sid === "closed", !rows()[1].querySelector(".rc-ask"));
    document.body.dispatchEvent(new PointerEvent("pointerdown", {bubbles:true}));
    ok.push(!$("rcPane").hidden, !!$("rcPane").closest(".colinbox"));
    $("panel-recaps").click();
    ok.push($("rcPane").hidden, $("lSess").clientWidth === before);
    renderRecaps([], []); return ok.map((x,i) => x ? "" : i+"!").join("");
  })()`, "recaps controls");
  if (rcLook !== "") errors.push("Recaps controls (REC-9, REC-10, #605): " + rcLook);

  // RAD-18: the page reads a source again as soon as the board has read it (not at the first look); back on the board
  // after five seconds away every source is read now, at most once in 30 seconds
  const fresh = await ev(`(() => {
    const calls = [], keep = {loadPrs, loadMail, loadCal, loadFeeds, api, BACK: {...BACK}};
    loadPrs = () => calls.push("prs"); loadMail = () => calls.push("mail"); loadCal = () => calls.push("cal"); loadFeeds = () => calls.push("feeds");
    api = p => { calls.push(p); return Promise.resolve({}); };
    for (const k in SRC_TS) delete SRC_TS[k];
    const n = [followSources([{name: "prs", ts: 1}, {name: "mail", ts: 1}, {name: "lists", ts: 1}, {name: "slack", ts: 1}]),
               followSources([{name: "prs", ts: 2}, {name: "mail", ts: 1}, {name: "lists", ts: 3}, {name: "slack", ts: 3}]),
               followSources([{name: "prs", ts: 2}, {name: "mail", ts: 1}, {name: "lists", ts: 3}, {name: "slack", ts: 3}])].join();
    const loads = calls.splice(0).join();
    BACK.away = 0; BACK.at = 0;
    const t0 = 1e6;
    pageAway(t0); const short = pageBack(t0 + 3000);
    pageAway(t0 + 10000); const back = pageBack(t0 + 20000);
    pageAway(t0 + 30000); const soon = pageBack(t0 + 40000);
    pageAway(t0 + 50000); const again = pageBack(t0 + 60000);
    const stay = pageBack(t0 + 100000);
    ({loadPrs, loadMail, loadCal, loadFeeds, api} = keep); Object.assign(BACK, keep.BACK);
    return [n, loads, [short, back, soon, again, stay].join(), calls.join()].join("|"); })()`, "the page follows the sources");
  if (fresh !== "0,2,0|prs,feeds|false,true,false,true,false|/api/refresh,/api/refresh") errors.push("the page follows the sources (RAD-18): " + fresh);
  // RAD-19: the header's ↻ spins until each source has finished a read begun after the check (one going then does not
  // count), names the late ones when asked; its tip lists each source with its last read and failure
  const chk = await ev(`(async () => {
    const keep = {api, toast, CHECK: {at: 0, t0: 0, asked: false}, SOURCES}, toasts = [], b = $("bCheck");
    api = () => Promise.resolve({at: 100}); toast = m => toasts.push(m);
    const src = began => [{name: "prs", ts: 90, began: 85, failed: false}, {name: "mail", ts: 95, began, failed: true}];
    const inHeader = !!b && b.parentElement.tagName === "HEADER" && !document.querySelector(".ibhead #bCheck, #ibRefresh");
    SOURCES = src(85); await checkSources();
    const s1 = [b.classList.contains("spinning"), b.title.split("\\n").length].join();
    const ic = b.querySelector("svg.ic"), turns = [!b.firstChild.nodeValue, getComputedStyle(b).animationName, ic && getComputedStyle(ic).animationName].join("/");  // #348
    const s2 = showCheck([{...src(85)[0], began: 101}, src(99)[1]]);
    const s3 = showCheck([{...src(85)[0], began: 101}, src(102)[1]]);
    SOURCES = src(85); await checkSources(); CHECK.t0 = Date.now() - 200000; const s4 = showCheck(src(85));
    const tip = b.title;
    ({api, toast} = keep); Object.assign(CHECK, keep.CHECK); SOURCES = keep.SOURCES; showCheck();
    return [inHeader, s1, s2, s3, s4, toasts.length, /Mail|Почта/.test(toasts[0] || ""), tip.split("\\n").length, turns].join("|"); })()`, "check sources");
  if (chk !== "true|true,3|true|false|false|1|true|3|true/none/spin") errors.push("check sources (RAD-19, #348: an icon, only it turns): " + chk);
  // CFG-25: Settings' Save first shows what it would do on the board; a second Save of the same settings writes them;
  // nothing to show: it writes at once
  const sdiff = await ev(`(async () => {
    const keep = api, calls = [];
    let diff = {radar: {leave: [{title: "r#2 Theirs"}], come: [], n_leave: 1, n_come: 0, stay: 3}, tasks: []};
    api = (p, b) => p === "/api/settings/preview" || p === "/api/settings" && b ? (calls.push(p), Promise.resolve(p === "/api/settings" ? {version: "v"} : diff)) : keep(p, b);  // Save's calls; the rest goes on
    try {
      await openSettings();
      await saveSettings();
      const shown = [!$("sDiff").hidden, $("sDiff").textContent.includes("r#2 Theirs"), $("sSave").textContent === t("sdSave"), $("dSettings").open].join();
      await saveSettings();
      const first = calls.splice(0).join();
      diff = {radar: {leave: [], come: [], n_leave: 0, n_come: 0, stay: 3}, tasks: []};
      await openSettings(); await saveSettings();
      return [shown, first, calls.join(), $("sDiff").hidden, $("sSave").textContent === t("setSave")].join("|");
    } finally { api = keep; if ($("dSettings").open) $("dSettings").close(); } })()`, "settings diff");
  if (sdiff !== "true,true,true,true|/api/settings/preview,/api/settings|/api/settings/preview,/api/settings|true|true") errors.push("settings show the board difference (CFG-25): " + sdiff);
  // CFG-27: the board's proposal at the head of the Radar: Apply writes it, the toast undoes it; "Not now" asks to be quiet
  const sg = await ev(`(async () => {
    const keep = api, calls = [];
    api = (p, b) => !p.startsWith("/api/suggest") && p !== "/api/cc/undo" ? keep(p, b) : (calls.push(p + (b && b.id ? ":" + b.id : "")), Promise.resolve(
      p === "/api/suggest" ? {suggestion: calls.filter(c => c.startsWith("/api/suggest:") || c === "/api/suggest").length > 1 ? null
        : {id: "seen:prs:who:dependabot", kind: "seen", act: "apply", n: 3, args: {source: "prs", by: "dependabot"}, effect: {n_leave: 2, n_come: 0}}}
      : p === "/api/suggest/apply" ? {id: "h7"} : {}));
    try {
      await loadSuggest(true);
      const line = document.querySelector("#lNeeds .rs-suggest"), text = line ? line.textContent : "";
      const ok = text.includes(t("sgSeenBy", "dependabot", 3)) && text.includes(t("sgEffect", "−2"));
      [...line.querySelectorAll("button")].find(b => b.textContent === t("sgApply")).click();
      await new Promise(r => setTimeout(r, 80));
      const undo = $("toast").querySelector("button"); undo && undo.click(); await new Promise(r => setTimeout(r, 50));
      return [ok || text, calls.join(","), !document.querySelector("#lNeeds .rs-suggest")].join("|");
    } finally { api = keep; SUGGEST = null; renderInbox(); } })()`, "board suggests");
  if (sg !== "true|/api/suggest,/api/suggest/apply:seen:prs:who:dependabot,/api/suggest,/api/cc/undo:h7|true") errors.push("board suggests (CFG-27): " + sg);
  // CFG-26: "Don't show such": the board's own rules for the row, with their effect; a pick writes it, the toast undoes it
  const fix = await ev(`(async () => {
    const keep = api, calls = [], row = document.createElement("div"); document.body.append(row);
    api = (p, b) => !p.startsWith("/api/fix/") && p !== "/api/cc/undo" ? keep(p, b) : (calls.push(p + (b && b.id ? ":" + b.id : "")), Promise.resolve(p === "/api/fix/candidates"
      ? {candidates: [{label: {by: "dependabot"}, patch: {attention: {rules: []}}, effect: {n_leave: 2, n_come: 0}}]}
      : p === "/api/fix/apply" ? {id: "h9"} : {}));  // the fix's calls; the rest goes on
    try {
      const o = {attn: ["pr", "gh:o/r#5", "r#5 Bump", "prs"]};
      await fixMenu(o, row, "hide");
      const items = [...document.querySelectorAll(".cm-menu .cm-item")].map(b => b.textContent);
      const pick = [...document.querySelectorAll(".cm-menu .cm-item")].find(b => b.textContent.startsWith(t("fxBy", "dependabot")));
      pick.click(); await new Promise(r => setTimeout(r, 50));
      const undo = $("toast").querySelector("button"), had = !!undo && undo.textContent === t("ccUndo");
      undo && undo.click(); await new Promise(r => setTimeout(r, 50));
      const want = [t("fxBy", "dependabot") + " −2", t("fxClaude")].join("/");
      return [items.join("/") === want || items.join("/"), calls.join(","), had].join("|");
    } finally { api = keep; row.remove(); closeChipMenu(); } })()`, "fix from the row");
  if (fix !== "true|/api/fix/candidates:gh:o/r#5,/api/fix/apply,/api/cc/undo:h9|true")
    errors.push("fix from the row (CFG-26): " + fix);
  // REC-8: the recap of the terminal's current tab is framed as its card; the other rows stay fully readable;
  // not in front: a lighter frame, nothing fades; no session in that tab: nothing marked
  const rcFront = await ev(`(() => {
    const f0 = FRONT, now = Date.now() / 1000, live = [{entry: {id: "a1"}, name: "A", tty: "/dev/ttys001"}, {entry: {id: "b2"}, name: "B", tty: "/dev/ttys002"}];
    const items = [{sid: "a1", name: "A", task: "x", at: now, live: true}, {sid: "b2", name: "B", task: "y", at: now - 60, live: true}];
    const state = () => [...document.querySelectorAll("#lRecaps .rc-item")].map(x => x.className.replace("rc-item", "").trim() + ":" + getComputedStyle(x).opacity).join(",");
    const out = [];
    for (const f of [{tty: "/dev/ttys002", front: true}, {tty: "/dev/ttys002", front: false}, {tty: "/dev/ttys009", front: true}]) {
      FRONT = f; renderRecaps(items, live); out.push(state()); }
    FRONT = f0; renderRecaps([], []);
    return out.join("|"); })()`, "recaps follow the front tab");
  if (rcFront !== ":1,front:1|:1,front bg:1|:1,:1") errors.push("recaps follow the front tab (REC-8): " + rcFront);
  // REC-5: a card shows its session's recap on top, Claude's words under it (CARD-34); waiting for my answer: the whole recap above the question; no recap: as before
  const rcard = await ev(`(() => {
    const v0 = VIEW, r0 = RECAPS, base = {tty: "/dev/ttys9", tree: {roots: [], groups: {owned: [], mention: [], hidden: []}}, status_since: Date.now() / 1000};
    RECAPS = new Map([["r1", {sid: "r1", task: "Radar", done: "Feed", next: "Release", at: Date.now() / 1000}]]);
    const card = (lane, open, id = "r1") => { if (open) OPEN.add(id); const c = liveCard({...base, lane, label: {code: lane === "me" ? "question" : "ready"},
      entry: {id, title: "R", last_text: "Claude words", last_text_ts: new Date(Date.now() - 60000).toISOString(), last_prompt: "go"}}); OPEN.delete(id);
      return c.querySelectorAll(".rcp-l").length + (c.querySelector(".text.claude") ? "w" : "") + (c.querySelector(".board-row") ? "r" : ""); };
    const out = [card("done", true), card("me", true), card("done", true, "r2"), card("done", false)].join();
    RECAPS = r0; return out; })()`, "recap on cards");
  if (rcard !== "3w,3w,0w,0r") errors.push("recap on cards (REC-5): " + rcard);  // a folded session is a Board row: its goal, not the recap
  // REC-6, TURN-18 (#457): the session's mark after the PR's news (⏳ ✅ 💡) keeps a PR that waits for me from making
  // the card wait; one before the news, no mark, or a recap alone: the PR does (M-8)
  const rwait = await ev(`(() => {
    const r0 = RECAPS, now = Date.now() / 1000, pr = [{needs_me: true, reasons: [{code: "threads", n: 2}], repo: "r", id: 1, updated: now - 120}];
    const lane = (mark, at, rc) => { RECAPS = new Map(rc ? [["w1", {sid: "w1", at: now - 60, ...rc}]] : []);
      const s0 = {lane: "done", label: {code: "ready"}, entry: {id: "w1", turn_mark: mark ? {mark, words: "x", since: new Date(at * 1000).toISOString()} : null}};
      return sessionTurn(s0, pr, [], []).lane; };
    const out = [lane("⏳", now - 60), lane("✅", now - 60), lane("💡", now - 60), lane("⏳", now - 600), lane(null, 0, {waits: "other"}), lane(null, 0)].join();
    RECAPS = r0; return out; })()`, "mark waits");
  if (rwait !== "done,done,done,me,me,me") errors.push("mark waits (REC-6, #457): " + rwait);
  // CARD-14: drawing the cards again takes out only the cards that changed (one taken out under a press loses the click)
  const kept = await ev(`(() => {
    const box = document.createElement("div"), mk = n => el("div", {class: "card", text: n}); document.body.append(box);
    const [a, b, c, a2, d] = ["a", "b", "c", "a2", "d"].map(mk); box.append(a, b, c);
    const out = []; const mo = new MutationObserver(ms => ms.forEach(m => m.removedNodes.forEach(n => out.push(n.textContent)))); mo.observe(box, {childList: true});
    syncKids(box, [a2, b, c]); syncKids(box, [a2, b, c, d]); syncKids(box, [b, c, d]);
    return new Promise(res => setTimeout(() => { mo.disconnect(); const order = [...box.children].map(x => x.textContent).join(""); box.remove(); res(out.join() + "|" + order); })); })()`, "kept cards");
  if (kept !== "a,a2|bcd") errors.push("cards drawn again (CARD-14): " + kept);
  // CARD-14, CARD-21: a live card's click goes to the session at once, no menu; a right click and ⋯ open the menu,
  // its first items open in Claude, reply, show on the map, fold; the map's button again goes back
  const menu = await ev(`(() => {
    const s = {entry: {id: "m1", title: "Menu"}, lane: "done", label: {code: "ready"}, tty: "/dev/ttys9", tree: {roots: [], groups: {owned: [], mention: [], hidden: []}}};
    const c = sessCard(s, [el("div", {class: "top"}, el("span", {class: "name", text: "Menu"}))], "red", false, "");
    const v0 = VIEW; setView("board");
    const gone = [], g0 = goTo; goTo = x => { gone.push(x.entry.id); return Promise.resolve(); };
    document.body.append(c); getSelection().removeAllRanges();
    c.querySelector(".name").dispatchEvent(new MouseEvent("click", {bubbles: true, clientX: 50, clientY: 60, detail: 1}));
    const noMenu = !document.querySelector(".cm-menu");
    c.querySelector(".name").dispatchEvent(new MouseEvent("contextmenu", {bubbles: true, clientX: 50, clientY: 60}));
    const items = [...document.querySelectorAll(".cm-menu .cm-item")].slice(0, 4).map(b => b.textContent); closeChipMenu();
    c.querySelector(".card-dots").click(); const dots = !!document.querySelector(".cm-menu"); closeChipMenu();
    c.remove(); goTo = g0;
    const was = v0; setView("board"); pickView("map"); const onMap = VIEW; pickView("map"); const back = VIEW; setView(was);
    const want = [t("cmOpen", "Claude"), t("cmReply", "Claude"), t("cmOnMap"), t("cmUnfold")];  // #653: on the Board, not "show on the board"
    return JSON.stringify([JSON.stringify(items) === JSON.stringify(want) || items, onMap, back, gone.join(), noMenu, dots]); })()`, "card menu");
  if (menu !== JSON.stringify([true, "map", "board", "m1", true, true])) errors.push("card menu (CARD-14, CARD-21): " + menu);
  // CARD-17: an open card keeps its height while its session writes on; the user's action (a node opened in it, the
  // card folded and opened) takes it again
  const held = await ev(`(() => {
    const box = document.createElement("div"); box.style.width = "600px"; document.body.append(box);
    const c = document.createElement("div"); c.className = "card open"; c.dataset.sid = "h1"; c.innerHTML = "<div class='text'>one</div>"; box.append(c);
    cardHeights(box); const h1 = c.offsetHeight;
    c.insertAdjacentHTML("beforeend", "<div class='text'>two</div><div class='meta'>three</div><div class='text'>four</div>"); cardHeights(box); const h2 = c.offsetHeight;
    // the held card's blocks keep their own height and do not lie over each other: the card scrolls instead
    const apart = [...c.children].every(p => p.clientHeight >= p.scrollHeight);
    cardResize("h1"); cardHeights(box); const h3 = c.offsetHeight;
    // a shorter text makes it shorter: it does not stand half empty
    while (c.children.length > 1) c.lastChild.remove(); cardHeights(box); const h4 = c.offsetHeight;
    box.remove(); cardResize();
    return [h1 === h2, h3 > h2, apart, h4 < h3].join(); })()`, "held height");
  if (held !== "true,true,true,true") errors.push("open card's height (CARD-17): " + held);
  // CARD-12: a node's menu follows its role: own (unlink one linked by hand), has its own session (go there), mention
  // (make it own, split it off), any PR can be split off (not only one the board's list holds); all but own hide
  const menus = await ev(`(() => {
    const items = w => { w.querySelector(".cm-dots").click(); const m = [...document.querySelectorAll(".cm-menu .cm-item")].map(b => b.firstChild.textContent); closeChipMenu(); return m; };
    const has = (m, k) => m.includes(t(k)) ? k : "";
    const roles = [["own", {role: "own", linked: true}], ["owned", {role: "owned", owner: {sid: "z", live: true, name: "Z"}}], ["mention", {role: "mention"}]];
    const out = roles.map(([n, o]) => { const m = items(taskChip({ref: "ABC-1", ...o}, "s1")); return n + ":" + ["unlink", "cmGoto", "cmMakeOwn", "cmSplit", "cmRemove"].map(k => has(m, k)).filter(Boolean).join("+"); });
    const pm = items(prChip({kind: "pr", ref: "https://github.com/o/r/pull/9", role: "mention"}, "s1"));
    out.push("pr:" + ["cmSplit", "cmRemove"].map(k => has(pm, k)).filter(Boolean).join("+"));
    return out.join(" "); })()`, "node menus");
  if (menus !== "own:unlink owned:cmGoto+cmRemove mention:cmMakeOwn+cmSplit+cmRemove pr:cmSplit+cmRemove") errors.push("node menus (CARD-12): " + menus);
  // CARD-15: a card's menu holds what the user does often (snooze or wake, note, rename, color, link a task, close) and
  // leads to the properties; a session in the Claude app has no rename, color or close there
  const cmenu = await ev(`(() => {
    const items = s => { const b = document.createElement("button"); document.body.append(b); cardMenu(s, b);
      const m = document.querySelector(".cm-menu"), r = [...m.querySelectorAll(".cm-item")].map(x => x.firstChild.textContent).concat(m.querySelector(".cm-colors") ? ["colors"] : [], m.querySelector(".cm-head") ? ["head"] : [],
        [...m.querySelectorAll(".cm-row")].map(x => "row" + x.querySelectorAll(".cm-pick").length), [...m.querySelectorAll(".cm-pick")].map(x => x.textContent));
      closeChipMenu(); b.remove(); return r; };
    const v0 = VIEW; setView("board");  // not the map: there the menu has no fold
    const name = k => t(k), term = items({entry: {id: "s1", color: "blue"}, tty: "t1", status: "done", name: "X"});
    const asleep = items({entry: {id: "s1"}, tty: "t1", status: "busy", lane: "busy", snooze: {until: Date.now() / 1000 + 3600}});
    const app = items({entry: {id: "s2"}, host: "app", status: "done", caps: ["focus", "leave", "new", "resume", "send_later"]});  // as the server says (AG-3)
    const want = [t("cmOpen", "Claude"), t("cmReply", "Claude"), ...["cmOnMap", "cmUnfold", "cmRename", "cmProps", "cmClose"].map(name), "colors", "row3", ...["cmSnooze1h", "cmSnooze3h", "cmSnoozeTomorrow"].map(name)];
    return [JSON.stringify(term) === JSON.stringify(want) || JSON.stringify(term), asleep.includes(t("cmWake")) && !asleep.includes(t("cmClose")),
      !app.includes(t("cmRename")) && !app.includes("colors") && app.includes(t("cmClose")) /* S-20: off the board, the app keeps it */ && app.includes(t("cmProps")) /* #653: its task and notes */].join() + (setView(v0), ""); })()`, "card menu");
  if (cmenu !== "true,true,true") errors.push("card menu (CARD-15): " + cmenu);
  // CARD-15, M-10 (#653): Properties keeps the task and the notes: keys typed are linked, keys taken out unlinked, a note added
  const props = await ev(`(async () => {
    const a0 = api, r0 = refresh, calls = [];
    api = async (p, b) => { calls.push(p + ":" + JSON.stringify(b)); return {}; };
    refresh = () => Promise.resolve();  // the window's own refresh after Apply (800 ms) would land in a later step
    try {
      openProps({entry: {id: "p1", notes: [{text: "earlier note"}]}, linked: ["ABC-1"], caps: ["rename"], lane: "done"});
      const shown = [$("pTask").value, $("pNotes").textContent, $("pTask").offsetParent !== null, $("pNote").offsetParent !== null].join("|");
      $("pTask").value = "abc-2"; $("pNote").value = "next step";
      await applyProps(); await new Promise(r => setTimeout(r, 30));
      return shown + " / " + calls.sort().join(" ");
    } finally { api = a0; refresh = r0; if ($("dProps").open) $("dProps").close(); } })()`, "properties");
  const wantProps = 'ABC-1|earlier note|true|true / /api/link:{"sid":"p1","key":"ABC-1","on":false} /api/link:{"sid":"p1","key":"ABC-2"} /api/note:{"sid":"p1","text":"next step"}';
  if (props !== wantProps) errors.push("properties: the task and the notes (CARD-15, M-10, #653): " + props);
  // #276 (RAD-11h): a click outside an open menu only closes it; the next click acts. Real mouse events.
  const press = async xy => { for (const type of ["mousePressed", "mouseReleased"]) await cmd("Input.dispatchMouseEvent", {type, x: xy[0], y: xy[1], button: "left", clickCount: 1}); await sleep(150); };
  const outside = [];
  for (const kind of ["chip", "pop"]) {
    const at = await ev(`(() => { window.HITS = 0;
      const t = el("div", {id: "hitme", style: "position:fixed;left:40px;top:300px;width:200px;height:80px;z-index:5", onclick: () => HITS++});
      const b = el("button", {id: "opener", style: "position:fixed;left:600px;top:60px;z-index:5", text: "m"});
      document.body.append(t, b);
      if ("${kind}" === "chip") chipMenu(b, [["One", () => {}]]); else popMenu(b, "testpop", [el("button", {text: "One"})]);
      const r = t.getBoundingClientRect(); return [r.left + 20, r.top + 20]; })()`, "menu over a target");
    await sleep(50);
    await press(at);
    const first = await ev(`[HITS, !!document.querySelector(".cm-menu, #testpop")].join()`, "after the first click");
    await press(at);
    const second = await ev(`(() => { const r = [HITS].join(); document.getElementById("hitme").remove(); document.getElementById("opener").remove(); return r; })()`, "after the second");
    if (first !== "0,false" || second !== "1") outside.push(kind + ": " + first + " / " + second);
  }
  if (outside.length) errors.push("click outside a menu (#276): " + outside.join("; "));
  // CARD-36 (#281): no tooltip on the page is a page of text; a card's own text has none
  const tips = await ev(`(() => { const long = "word ".repeat(600);
    const b = el("div", {title: long}), e = el("div", {title: ""}), short = el("div", {title: "Go"});
    const bad = [...document.querySelectorAll("[title]")].filter(x => x.getAttribute("title").length > 201).map(x => x.className || x.tagName);
    return [b.title.length <= 201 && b.title.endsWith("…"), e.getAttribute("title") === "", short.title === "Go",
      ![...document.querySelectorAll(".card .now")].some(x => x.hasAttribute("title")), bad.join("+") || "none"].join(); })()`, "tooltips");
  if (tips !== "true,true,true,true,none") errors.push("tooltips (CARD-36): " + tips);
  // CARD-11: a carried PR's node has its reasons beside it and its actions in its menu; a question's node its words
  const carried = await ev(`(() => {
    const s = {entry: {id: "c1"}, tree: {roots: [], groups: {owned: [], mention: [], hidden: []}},
      prs: [{url: "https://github.com/o/r/pull/5", repo: "r", id: 5, key: "gh:o/r#5", title: "Fix", reasons: [{code: "conflict"}], events: []}],
      waits: [["jira", {key: "ABC-9", title: "Q", sub: "Is it done?", url: "#"}]], mails: []};
    const tr = objTree({...s, tree: carriedTree(s)}, new Set()); document.body.append(tr);
    const reasons = tr.querySelector(".tn-r") && tr.querySelector(".tn-r").textContent, q = tr.querySelector(".tn-q") && tr.querySelector(".tn-q").textContent;
    tr.querySelector(".cm-dots").click();
    const items = [...document.querySelectorAll(".cm-menu .cm-item")].map(b => b.firstChild.textContent); closeChipMenu(); tr.remove();
    return [!!reasons, q, items.includes(t("prAsk").slice(1)), items.includes(t("rsSeen")) && items.indexOf(t("cmOpenPr")) === 0 && items.indexOf(t("rsSeen")) > items.indexOf(t("prAsk"))].join("|"); })()`, "carried nodes");
  if (carried !== "true|Is it done?|true|true") errors.push("carried nodes (CARD-11): " + carried);
  // CARD-37: a keyless session, a narrow row, both agents and a change of turn.
  const boardRows = await ev(`(() => {
    const box = $("lSess"), keep = [...box.childNodes], prev = VIEW;
    setView("map");
    document.body.dispatchEvent(new KeyboardEvent("keydown", {key: "1", bubbles: true}));  // PANE-7: key 1 is the Board
    try {
      const session = {entry: {id: "board-test", last_text: "Private details"}, name: "Session A", agent: "codex",
        focus: "<b>Repair imports</b>", lane: "busy", status_since: Date.now() / 1000 - 20,
        label: {code: "working"}, tree: {roots: [], groups: {owned: [], mention: [], hidden: []}}};
      const c = liveCard(session), wait = liveCard({...session, agent: "claude", lane: "me", label: {code: "question"}});
      box.replaceChildren(c, wait); c.style.width = "280px";
      const goal = c.querySelector(".board-goal"), status = c.querySelector(".board-status");
      const ok = [VIEW === "board", localStorage.getItem("mc.view") === VIEW, goal.textContent === session.focus,
        !c.querySelector("b, .now, .sumline, .progress"), c.offsetHeight > 30 && c.offsetHeight < 80,
        !c.textContent.includes("Private details"), c.textContent.includes("Codex"), wait.textContent.includes("Claude"),
        status.textContent === t("act_busy"), goal.getBoundingClientRect().right <= status.getBoundingClientRect().left,
        wait.textContent.includes(t("act_question")), !!c.querySelector("[data-since]")];
      // CARD-38, CARD-41: changing evidence never replaces the identity.
      const detail = focus_detail => liveCard({...session, lane:"done", label:{code:"ready"}, focus_detail});
      const reply = detail("Tests failed <b>again</b>");
      ok.push(reply.querySelector(".board-detail").textContent === "Tests failed <b>again</b>", !reply.querySelector("b"),
        !detail(session.focus).querySelector(".board-detail"), reply.querySelector(".board-identity").textContent.includes("Session A"));
      // TURN-17 (#455), M-0a (#616): a 💡 is shown, not counted: the row says Idle (its status), with the bulb, and the
      // offer's words in its detail line and its tip
      const offer = liveCard({...session, lane: "done", label: {code: "ready"}, entry: {...session.entry, turn_mark: {mark: "💡", words: "Want **CI** too?", since: ""}}});
      const os = offer.querySelector(".board-status"), idle = detail("").querySelector(".board-status");
      ok.push(os.textContent === t("act_done") && offer.querySelector(".board-detail")?.textContent === "Want CI too?", os.title === t("act_offer") + ": Want CI too?", os.classList.contains("offer"), idle.textContent === t("act_done"));
      // M-0b (#581): idle with its own work going on says Awaiting, and what, in the task's words
      const aw = liveCard({...session, lane: "wait", label: {code: "waits_on", arg: "Watch CI and merge PR 7"}, focus_detail: "x"}), as = aw.querySelector(".board-status");
      ok.push(as.textContent === t("act_waits_on"), as.title === t("act_waits_on") + ": Watch CI and merge PR 7", as.classList.contains("waits"),
        aw.querySelector(".board-detail").textContent === "Watch CI and merge PR 7", t("act_waits_on") !== t("act_done"));
      const cfg = CFG, front = FRONT;
      try {
        CFG = {...cfg, key_routes:{ABC:"https://issues.example.org"}};
        FRONT = {tty:"t", front:true};
        const linked = {...session, linked:["ABC-1"], focus:"ABC-1: Repair imports", tty:"t", links:{repo:"sample"}};
        const active = liveCard(linked), peer = liveCard({...linked, tty:"u", agent:"claude", lane:"me", label:{code:"question"}, focus:"Run tests"});
        box.replaceChildren(active, peer);
        const link = active.querySelector(".board-identity a");
        ok.push(active.classList.contains("front"), getComputedStyle(peer).opacity === "1", getComputedStyle(peer).filter === "none",
          link.href === "https://issues.example.org/browse/ABC-1", peer.querySelector(".board-identity a").textContent === "ABC-1",
          active.querySelector(".board-goal").textContent === "Repair imports", peer.querySelector(".board-goal").textContent === "Run tests");
        const project = liveCard({...session, links:{repo:"sample"}, tree:{roots:[{kind:"pr",ref:"https://github.com/acme/sample/pull/42"}]}});
        // S-22 (#628): the name heads the row; the project is in the identity's tip
        ok.push(project.querySelector(".board-identity strong").textContent === "Session A" && project.querySelector(".board-identity").title.includes("sample"),
          project.querySelector(".board-context a").textContent === "#42");
        const owned = liveCard({...session, tree:{roots:[{kind:"task",ref:"ABC-2",children:[{kind:"branch"}]}],
          groups:{mention:[{kind:"task",ref:"ABC-9"}]}}});
        const mention = liveCard({...session, links:{repo:"app"}, focus:"app-server tests",
          tree:{roots:[], groups:{mention:[{kind:"task",ref:"ABC-9"}]}}});
        ok.push(owned.querySelector(".board-identity a").textContent === "ABC-2",
          mention.querySelector(".board-identity strong").textContent === "Session A" && mention.querySelector(".board-identity").title.includes("app"),
          mention.querySelector(".board-goal").textContent === "app-server tests");
        for (const width of [280, 420, 540, 720, 900]) {
          active.style.width = width + "px";
          const a = active.querySelector(".board-identity").getBoundingClientRect(), g = active.querySelector(".board-goal").getBoundingClientRect();
          ok.push(active.offsetHeight === 50, a.right <= g.left || a.bottom <= g.top,
            g.right <= active.querySelector(".board-status").getBoundingClientRect().left, g.width > 40);
        }
      } finally { CFG = cfg; FRONT = front; }
      // PANE-8: density changes spacing without scaling the type or changing the column breakpoint.
      const probe = liveCard(session); box.replaceChildren(probe);
      const measure = () => {
        const heading = probe.querySelector(".board-goal");
        ok.push(getComputedStyle(heading).fontSize === "14px", heading.currentCSSZoom === 1);
        return probe.getBoundingClientRect().height;
      };
      measure();
      OPEN.add("board-test"); ok.push(!!liveCard(session).querySelector(".top"));
      return ok.map((v, i) => v ? "" : i + ",").join("");
    } finally { OPEN.delete("board-test"); box.replaceChildren(...keep); setView(prev); }
  })()`, "session board");
  if (boardRows !== "") errors.push("session board (CARD-37): " + boardRows);
  // CARD-42 (#484): a row that waits for me stands out more the longer it waits (10 min, 1 h); the step follows the
  // row's clock without a new state; the state's text keeps its contrast on every step in every theme
  const waitAge = await ev(`(async () => {
    const box = $("lSess"), keep = [...box.childNodes], prev = VIEW, theme = document.documentElement.dataset.theme || "system", bad = [];
    const now = Date.now() / 1000, mk = (id, ago) => liveCard({entry: {id}, name: "W " + id, lane: "me", label: {code: "question"},
      status_since: now - ago, tree: {roots: [], groups: {owned: [], mention: [], hidden: []}}});
    const steps = [599, 600, 3599, 3600].map(waitStep).join(""); if (steps !== "0112") bad.push("steps " + steps);
    const rgb = c => { const m = (c.match(/[\\d.]+/g) || []).map(Number); return c.startsWith("color(") ? m.slice(0, 3).map(x => x * 255).concat([m[3] ?? 1]) : m.slice(0, 3).concat([m[3] ?? 1]); };
    const solid = e0 => { const layers = []; for (let e = e0; e; e = e.parentElement) { const v = rgb(getComputedStyle(e).backgroundColor); if (v[3] > 0) layers.push(v); if (v[3] >= 1) break; }
      if (!layers.length || layers.at(-1)[3] < 1) { const t = document.createElement("div"); t.style.color = "var(--bg)"; document.body.append(t); layers.push(rgb(getComputedStyle(t).color).slice(0, 3).concat([1])); t.remove(); }
      return layers.reverse().reduce((a, l) => a.map((x, i) => i < 3 ? x * (1 - l[3]) + l[i] * l[3] : 1), [0, 0, 0, 1]); };
    const lum = c => { const f = v => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }; return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]); };
    const ratio = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
    setView("board");
    try {
      const lone = mk("wc", 60), aside = document.createElement("div"); aside.append(lone); document.body.append(aside);  // out of the board's redraws
      const sp = lone.querySelector("[data-since]"); sp.dataset.since = String(+sp.dataset.since - 600);
      await new Promise(r => setTimeout(r, 1300)); aside.remove();
      if (lone.dataset.wait !== "1") bad.push("clock " + lone.dataset.wait);
      const rows = [mk("w0", 60), mk("w1", 900), mk("w2", 7200)]; box.replaceChildren(...rows);  // measured at once, before a redraw
      const got = rows.map(r => r.dataset.wait).join(""); if (got !== "012") bad.push("drawn " + got);
      for (const th of THEMES) {
        applyTheme(th);
        const bg = rows.map(r => solid(r)), c = rows.map((r, i) => { const t = rgb(getComputedStyle(r.querySelector(".board-status")).color); return t.slice(0, 3).map((x, k) => x * t[3] + bg[i][k] * (1 - t[3])); });
        const rs = rows.map((r, i) => ratio(c[i], bg[i]));
        if (rs.some(x => x < Math.min(3, rs[0]) || x < rs[0] - 0.3)) bad.push(th + " contrast " + rs.map(x => x.toFixed(2)).join("/"));
        if (!(lum(bg[0]) !== lum(bg[1]) && lum(bg[1]) !== lum(bg[2]))) bad.push(th + " steps look alike");
      }
    } finally { box.replaceChildren(...keep); applyTheme(theme); setView(prev); }
    return bad.join(", "); })()`, "waiting rows");
  if (waitAge !== "") errors.push("waiting rows (CARD-42): " + waitAge);
  // CARD-39, CARD-40: real rendering with simulated mixed workloads, no issue links or generated summaries.
  await cmd("Emulation.setDeviceMetricsOverride", {width: 1920, height: 960, deviceScaleFactor: 1, mobile: false});
  const boardChecks = await ev(`(() => {
    const saved = LAST, prev = VIEW, theme = document.documentElement.dataset.theme || "system";
    const box = $("lSess"), bad = [], rows = () => [...box.querySelectorAll(".v-board")];
    const ids = () => rows().map(r => r.dataset.sid).join();
    const button = k => $("sessCounts").querySelector('[data-lane="' + k + '"]');
    const check = (v, msg) => { if (!v) bad.push(msg); };
    const sessions = Array.from({length: 40}, (_, i) => ({
      entry: {id:"load-" + i}, came: i + 1, agent: i % 2 ? "codex" : "claude",
      name: i % 2 ? "Session " + i : "", focus: i === 1 ? "Session: 1" : "Длинное название Long goal ".repeat(5),
      status_since: i % 4 ? Date.now()/1000 - 200 : 0,
      lane: ["me","busy","done","snoozed"][i % 4],
      label: {code: ["permission","working","ready","question"][i % 4], snoozed: i % 4 === 3}
    }));
    const draw = n => { LAST = {...saved, recaps: [], live: sessions.slice(0,n)}; redraw(); };
    try {
      setView("board");
      for (const n of [1,4,10,14,20,40]) {
        draw(n);
        const cards = rows(), a = cards[0].getBoundingClientRect();
        check(cards.length === n, "count " + n);
        check(cards.every(r => r.offsetHeight === 50 && r.scrollWidth <= r.clientWidth + 1), "size " + n);
        check(cards.every((r,i) => Math.abs(r.getBoundingClientRect().top - a.top - i*50) < 1), "alignment " + n);
        if (n === 14) check(cards.at(-1).getBoundingClientRect().bottom <= innerHeight, "14 rows");
      }
      check(!rows()[1].querySelector(".board-goal").textContent && rows()[1].querySelector(".board-context").textContent === "Codex", "duplicate name");
      const ident = () => rows()[1].querySelector(".board-identity strong").textContent;
      sessions[1].focus = "Changed goal"; draw(40);
      check(ident() === "Session 1" && rows()[1].querySelector(".board-goal").textContent === "Changed goal", "stable name");  // CARD-41
      const original = ids();
      for (const th of THEMES) {
        applyTheme(th);
        check(rows().every(r => r.offsetHeight === 50), th + " height");
      }
      applyTheme(theme);
      // PANE-2, PANE-7: the status filters never push the board below its neighbours.
      const head = document.querySelector(".colmain > .ibhead"), lang = LANG;
      const top = node => node.getBoundingClientRect().top;
      setPanes([]);
      for (const th of THEMES) for (const language of ["en", "ru", "id", "el"]) {
        applyTheme(th); LANG = language; applyStatic(); setHdr(); draw(40);
        for (const width of [360, 540, 780, 895, 1100]) {
          head.style.width = width + "px"; fitViewSw();
          const y = top(rows()[0]);
          const views = [...head.querySelectorAll(".viewsw button")].filter(b => b.offsetWidth);
          if (width >= 780) check(views.length === 2, [th, language, width, "missing view icons"].join("/"));
          if (views.length === 1) check(head.classList.contains("short-new") && !document.querySelector("#bPower span").offsetWidth,
            "views collapsed before actions");
          check([document.querySelector(".turnscroll"), document.querySelector(".rcscroll")].every(n => Math.abs(top(n)-y) < 1)
            && head.scrollWidth <= head.clientWidth + 1, [th, language, width, y, top(document.querySelector(".turnscroll")), head.scrollWidth].join("/"));
        }
      }
      LANG = lang; applyStatic(); applyTheme(theme); setHdr(); draw(40);
      // A shrinking row must pass through each stage, in order, and expand on the way back.
      const stages = new Set();
      for (let w = 1200; w >= 200; w -= 10) {  // #498: without − / + the switch folds only in a narrower row
        head.style.width = w + "px"; fitViewSw();
        stages.add([!$("boardFilters").hidden, head.classList.contains("short-power"),
          head.classList.contains("short-new"), head.querySelector(".viewsw").classList.contains("compact")].map(Number).join(""));
      }
      check([...stages].join() === "0000,1000,1100,1110,1111", "toolbar order " + [...stages]);
      head.style.width = "430px"; fitViewSw();
      check(!$("boardFilters").hidden && $("boardFilters").textContent.startsWith(t("rk_filter")), "narrow filters");
      $("boardFilters").click();
      document.querySelectorAll(".cm-menu .cm-item")[1].click();
      check(BOARD_FILTER === "busy" && rows().length === 10, "filter via menu");
      $("boardFilters").click(); document.querySelectorAll(".cm-menu .cm-item")[1].click();
      check(!BOARD_FILTER && rows().length === 40, "clear via menu");
      head.style.width = ""; setPanes(defaultsOff); fitViewSw();
      const first = rows()[0], status = first.querySelector(".board-status");
      first.style.width = "280px";
      check(first.querySelector(".board-goal").getBoundingClientRect().right <= status.getBoundingClientRect().left, "narrow");
      first.style.width = "";
      button("busy").focus(); button("busy").click();
      check(rows().length === 10 && rows().every(r => r.classList.contains("lane-busy")), "working only");
      check(document.activeElement === button("busy") && button("busy").getAttribute("aria-pressed") === "true", "focus");
      check(WAITING.length === 10 && !$("q").value, "independent panels");
      button("busy").click();
      check(ids() === original, "original order");
      button("done").click(); check(rows().length === 10, "idle excludes snoozed");
      button("snoozed").click(); check(rows().length === 10 && rows()[0].dataset.sid === "load-3", "snoozed");
      button("me").click(); check(rows().length === 10, "needs me");
      $("sessCounts").querySelector(".wait-list").click();
      check(!!document.querySelector(".wm-menu"), "waiting menu"); closeChipMenu();
      sessions[0].lane = "busy"; sessions[0].label = {code:"working"};
      draw(1);
      check(!rows().length && !button("me").disabled, "empty filter");
      button("me").click(); check(ids() === "load-0", "clear empty");
      check(button("me").disabled && getComputedStyle(button("me")).color === getComputedStyle($("sessCounts")).color, "quiet zero");
      draw(40); check(ids() === original, "state change kept order");
      button("busy").click(); setView("map"); check(!BOARD_FILTER, "clear on view change");
    } finally {
      LAST = saved; applyTheme(theme); setView(prev);
    }
    return bad.join(", ");
  })()`, "board workloads");
  if (boardChecks !== "") errors.push("board workloads: " + boardChecks);
  await cmd("Emulation.setDeviceMetricsOverride", {width: 1400, height: 900, deviceScaleFactor: 1, mobile: false});
  // CARD-1..CARD-4: a folded session is a Board row, no card parts in it; the open card holds the head with the alerts
  // as marks, "Now" (busy: the tool and what it runs on) and the texts
  const folded2 = await ev(`(() => {
    const s0 = {entry: {id: "f1", title: "Fold", last_prompt: "fix the login\\nplease", last_text: "Done.\\n\\nMerge it?", ctx: 5000000, model: "claude-opus-5-5", pending_tool: "Bash", pending_input: "git push"},
      lane: "busy", label: {code: "working", arg: "Bash"}, status_since: Date.now() / 1000 - 30, tree: {roots: [], groups: {owned: [], mention: [], hidden: []}},
      snooze: {until: Date.now() / 1000 + 3600}, pending: ["/compact"], bg: [{age: 4 * 3600, cmd: "npm run dev"}], quiet: 0};
    const row = liveCard(s0);
    OPEN.add("f1"); const c = liveCard(s0), marks = c.querySelectorAll(".top .alerts .al").length; OPEN.delete("f1");
    return [!!row.querySelector(".board-row") && !row.querySelector(".now, .you, .text, .sumline, .feed"),
      c.querySelector(".now b").textContent + " " + c.querySelector(".now .now-in").textContent, marks, !!c.querySelector(".text.claude")].join(" | "); })()`, "folded card");
  if (folded2 !== "true | Bash git push | 4 | true") errors.push("folded card (CARD-1..CARD-4): " + folded2);
  // CARD-6: a reply is on demand: no box in the card (Now keeps its lines); a ↵ in a waiting card's head and "Reply…" in
  // the card's menu open a one-line box
  const reply = await ev(`(() => {
    const s0 = {entry: {id: "r1", title: "R", last_text: "Merge it?"}, lane: "me", label: {code: "question"}, status_since: Date.now() / 1000,
      tree: {roots: [], groups: {owned: [], mention: [], hidden: []}}};
    OPEN.add("r1");
    const c = liveCard(s0), box = !!c.querySelector(".reply, .reply-in");
    const btn = c.querySelector(".top .reply-btn"), busy = !!liveCard({...s0, lane: "busy", label: {code: "working"}}).querySelector(".reply-btn");
    OPEN.delete("r1");
    btn.click(); const opened = $("dAsk") && $("dAsk").open; $("dAsk").close();
    const b = document.createElement("button"); document.body.append(b); cardMenu(s0, b);
    const inMenu = [...document.querySelectorAll(".cm-menu .cm-item")].some(x => x.firstChild.textContent === t("cmReply", "Claude")); closeChipMenu(); b.remove();
    return [box, !!btn, busy, opened, inMenu].join(); })()`, "reply on demand");
  if (reply !== "false,true,false,true,true") errors.push("reply on demand (CARD-6): " + reply);
  // CARD-8, CARD-9, CARD-10: the done group: not in the summary line, folded at first in the open card
  const doneGrp = await ev(`(() => {
    const s = {entry: {id: "d1"}, tree: {roots: [{kind: "task", ref: "ABC-1", role: "own", children: []}],
      groups: {done: [{kind: "pr", ref: "https://github.com/o/r/pull/1", role: "own", state: "MERGED", children: []}, {kind: "task", ref: "ABC-2", role: "own", done: true, children: []}], owned: [], mention: [], hidden: []}}};
    const sl = sumLine(s, new Set()), tr = objTree(s, new Set());
    return [sl.textContent.includes("✓"), tr.querySelectorAll(".tn-grp").length, tr.querySelectorAll(".tn:not(.tn-grp)").length].join("|"); })()`, "done group");
  if (doneGrp !== "false|1|1") errors.push("done group (CARD-8, CARD-9): " + doneGrp);
  // CARD-4: a busy card shows no words of Claude from before the last prompt (they are an earlier turn's), this turn's yes
  const turnNow = await ev(`(() => {
    const at = (x, p) => nowBlock({entry: {last_text: "Shall I do it?", last_text_ts: x, last_prompt_ts: p, pending_tool: "Bash"}, lane: "busy", label: {}}, 3).textContent;
    return [at("2026-12-03T09:00:00Z", "2026-12-03T09:01:00Z").includes("Shall I"), at("2026-12-03T09:02:00Z", "2026-12-03T09:01:00Z").includes("Shall I")].join(); })()`, "busy now");
  if (turnNow !== "false,true") errors.push("busy now (CARD-4): " + turnNow);
  await ev("setSide(false); setSide(true)", "side column");
  // PANE-1, PANE-2: each pane hides on its own and takes no room; one stays; the choice is kept; with Sessions hidden the
  // others stand side by side; with the right ones hidden there is no right column
  const panes = await ev(`(() => {
    const vis = sel => document.querySelector(sel).getClientRects().length > 0, out = [];
    setPanes(["radar","recaps","archive"]); out.push([vis(".p-radar"), vis(".p-turn"), vis(".colmain"), JSON.parse(localStorage.getItem("mc.panes")).join()].join());
    setPanes(["sessions","recaps","archive"]); const a = document.querySelector(".p-turn").getBoundingClientRect(), b = document.querySelector(".p-radar").getBoundingClientRect();
    out.push([vis(".colmain"), Math.abs(a.top - b.top) < 2 && b.left > a.right].join());
    out.push(setPanes(PANES));
    setPanes(sides); $("panel-sessions").click(); out.push([document.documentElement.dataset.side, vis(".colinbox"), vis(".colmain")].join());
    setSide(true); out.push(panesOff().length);
    return out.join("|"); })()`, "panes");
  if (panes !== "false,true,true,radar,recaps,archive|false,true|false|off,false,true|2") errors.push("panes (PANE-1, PANE-2): " + panes);
  // REC-1: a recap line stays one line, cut with …, the whole in its tip (the pane's lines and the cards')
  const oneLine = await ev(`(() => {
    const long = "Review fixes pushed in 5a8df44; CI green; replies posted; re-review requested from the second reviewer";
    const box = el("div", {style: "width: 260px; position: absolute; left: 0; top: 0"}); document.body.append(box);
    const out = [];
    for (const cls of ["rc-l", "rcp-l"]) {
      const d = el("div", {class: cls, title: long}, recapMark("rcDone"), long); box.append(d);
      const r = document.createRange(); r.selectNodeContents(d.lastChild); const lines = new Set([...r.getClientRects()].map(x => Math.round(x.top)));
      const cs = getComputedStyle(d), ic = d.querySelector(".rcp-m .ic").getBoundingClientRect();
      out.push(lines.size === 1 && cs.textOverflow === "ellipsis" && d.scrollWidth > d.clientWidth && ic.width > 0 || JSON.stringify([lines.size, cs.textOverflow, ic.width]));
    }
    box.remove(); return out.join(); })()`, "recap one line");
  if (oneLine !== "true,true") errors.push("recap one line (REC-1): " + oneLine);
  // PANE-2: every pane's title looks the same: the top ones on one line with the sessions' title, each as far from its
  // own box, and nearer its own box than the pane above it
  const gaps = await ev(`(() => {
    const R = s => document.querySelector(s).getBoundingClientRect();
    const turn = R(".p-turn .ibscroll"), h = R(".p-radar > .ibhead h2"), box = R(".p-radar > .ibscroll"), th = R(".p-turn > .ibhead h2"), sh = R(".colmain > .ibhead h2");
    const above = h.top - turn.bottom, below = box.top - h.bottom, below0 = turn.top - th.bottom;
    return above > below + 4 && Math.abs(below - below0) < 1.5 && Math.abs(th.top - sh.top) < 1.5 || JSON.stringify([above, below, below0, th.top, sh.top]); })()`, "pane gaps");
  if (gaps !== true) errors.push("pane gaps (PANE-2): " + gaps);
  // CFG-17: the page loads anew when the board answers with another version; not while a window is open
  const follow = await ev(`(async () => {
    const was = PAGE_VER, rl = pageReload; let n = 0; pageReload = () => n++;
    PAGE_VER = "0.0.0-older"; await verCheck(); const moved = n;
    $("dNew").showModal(); await verCheck(); const held = n; $("dNew").close();
    PAGE_VER = null; await verCheck(); const first = PAGE_VER && n === held;  // the first look only learns the version
    PAGE_VER = was; pageReload = rl;
    return [moved, held, first].join(); })()`, "page follows the board");
  if (follow !== "1,1,true") errors.push("page follows the board (CFG-17): " + follow);
  // PANE-6: handles unseen until the pointer is on them; one between two stacked panes trades their heights (the
  // column's height stays), one between two columns of panes trades their widths; a double click forgets them
  const split = await ev(`(() => {
    const out = [], P = (type, x, y) => new PointerEvent(type, {clientX: x, clientY: y, button: 0, bubbles: true});
    localStorage.removeItem("mc.paneh"); localStorage.removeItem("mc.colw"); setLayout(null);
    const ps = document.querySelector(".p-radar").previousElementSibling;
    out.push(ps.classList.contains("psplit") && getComputedStyle(ps, "::after").backgroundColor === "rgba(0, 0, 0, 0)");
    const T = document.querySelector(".p-turn"), Rd = document.querySelector(".p-radar"), H = n => n.getBoundingClientRect().height;
    const t0 = H(T), r0 = H(Rd), b = ps.getBoundingClientRect(), x = b.x + 20, y = b.y + 5;
    ps.dispatchEvent(P("pointerdown", x, y)); dispatchEvent(P("pointermove", x, y + 40)); dispatchEvent(P("pointerup", x, y + 40));
    const t1 = H(T), r1 = H(Rd), b2 = ps.getBoundingClientRect();  // then the column is the window's height: a drag trades
    ps.dispatchEvent(P("pointerdown", x, b2.y + 5)); dispatchEvent(P("pointermove", x, b2.y - 15)); dispatchEvent(P("pointerup", x, b2.y - 15));
    const t2 = H(T), r2 = H(Rd);
    out.push(Math.abs(t1 - t0 - 40) < 2 && Math.abs(t1 - t2 - 20) < 2 && Math.abs(r2 - r1 - 20) < 2 || JSON.stringify([t0, t1, t2, r0, r1, r2]));
    out.push(!!(JSON.parse(localStorage.getItem("mc.paneh") || "{}")).turn);
    ps.dispatchEvent(new MouseEvent("dblclick", {bubbles: true})); out.push(localStorage.getItem("mc.paneh"));
    setLayout([["sessions"], ["turn", "recaps"], ["radar"]]);  // two columns of panes side by side
    const asides = [...document.querySelectorAll("main.cols > aside")].filter(n => !n.hidden), cs = asides[1].querySelector(":scope > .csplit");
    const W = () => asides.map(n => Math.round(n.getBoundingClientRect().width)), w0 = W(), c = cs.getBoundingClientRect();
    cs.dispatchEvent(P("pointerdown", c.x + 5, c.y + 100)); dispatchEvent(P("pointermove", c.x + 35, c.y + 100)); dispatchEvent(P("pointerup", c.x + 35, c.y + 100));
    const w1 = W();
    out.push(Math.abs(w1[0] - w0[0] - 30) < 2 && Math.abs(w0[1] - w1[1] - 30) < 2 || JSON.stringify([w0, w1]));
    out.push([...document.querySelectorAll(".csplit")].filter(n => n.getClientRects().length).length);
    cs.dispatchEvent(new MouseEvent("dblclick", {bubbles: true})); out.push(localStorage.getItem("mc.colw"));
    setLayout(null);
    return out.join("|"); })()`, "splitters");
  if (split !== "true|true|true||true|2|") errors.push("splitters (PANE-6): " + split);
  // PANE-7: the view switch is in the sessions' title row, not the header; a narrow row: one button, the rest in its menu
  const vsw = await ev(`(() => {
    const sw = document.querySelector(".viewsw"), head = document.querySelector(".colmain > .ibhead"), out = [!!sw.closest(".colmain > .ibhead"), !document.querySelector("header .viewsw")];
    fitViewSw(); out.push(sw.classList.contains("compact"));
    for (let w = 400; w >= 160 && !sw.classList.contains("compact"); w -= 10) { head.style.width = w + "px"; fitViewSw(); }  // the first width that folds it
    const shown = [...sw.querySelectorAll("button")].filter(b => b.getClientRects().length);
    out.push(sw.classList.contains("compact") && shown.length === 1 && shown[0].classList.contains("on") && head.scrollWidth <= head.clientWidth + 1);
    shown[0].click(); const items = document.querySelectorAll(".cm-menu .cm-item").length; closeChipMenu(); out.push(items);
    head.style.width = ""; fitViewSw(); out.push(sw.classList.contains("compact"));
    return out.join(); })()`, "view switch");
  if (vsw !== "true,true,false,true,2,false") errors.push("view switch (PANE-7): " + vsw);
  // ASG-6 (#693), S-10a, S-10b: a row's hand-over is the server's assignment, its state on the row; this tab tells what
  // becomes of the assignments it made, never of another tab's or of one made before it loaded; cancelled or not
  // delivered, the row offers Hand over again
  // ASG-21 (#721), G56 (#736), G57 (#737): the page's state modules run on the real page, their APIs frozen (their
  // old names are gone: check_page's MODULE table)
  const mod = await ev(`[Object.isFrozen(Assignments), typeof Assignments.fromState, Object.isFrozen(Notifications), typeof Notifications.look,
    Object.isFrozen(Radar), typeof Radar.allPrs].join()`, "state modules");
  if (mod !== "true,function,true,function,true,function") errors.push("the state modules (ASG-21, G56, G57): " + mod);
  const asked = await ev(`(() => {
    const said = [], t0 = toast; toast = m => said.push(m); Assignments.reset();
    const A = (id, sid, rows, state, at = 1) => ({id, sid, rows, state, at});
    Assignments.mine({assignment: A("m1", "s1", ["row:a"], "queued")}, "One");
    Assignments.mine({assignment: A("m2", "s2", ["row:b"], "queued")}, "Two");
    const word = (rowHanded("row:a") || {}).state + "/" + handedMark(rowHanded("row:a"), "One").textContent;
    // the server: m1 typed in, m2 cleared, o3 (another tab's) not delivered, s4 sent with no word back
    const changed = assignmentsFrom([A("m1", "s1", ["row:a"], "delivered"), A("m2", "s2", ["row:b"], "cancelled"),
      A("o3", "s3", ["row:c"], "failed"), A("s4", "s4", ["row:d"], "sent"), A("old", "s5", ["row:a"], "failed", 0)]);
    const told = said.join("|") === [t("askTyped", "One"), t("askCleared", "Two")].join("|");
    const rows = ["row:a", "row:b", "row:c", "row:d"].map(k => rowHanded(k) ? rowHanded(k).state : "-").join();
    // a state asked for before this tab's hand-over came back: its own fresh one stays; an old one of its own does not
    Assignments.mine({assignment: A("m3", "s3", ["row:e"], "queued")}, "Three"); assignmentsFrom([]);
    const kept = (rowHanded("row:e") || {}).sid === "s3";
    assignmentsFrom([], Date.now() + 120000);
    const old = !rowHanded("row:e");
    said.length = 0; assignmentsFrom([A("m1", "s1", ["row:a"], "delivered")]);
    const once = said.length === 0 && !assignmentsFrom([A("m1", "s1", ["row:a"], "delivered")]);
    // #703: typed in and working between two polls: still told, once; a watch ends once nothing more can be told
    said.length = 0; Assignments.mine({assignment: A("m4", "s4", ["row:f"], "queued")}, "Four"); Assignments.mine({assignment: A("m5", "s5", ["row:g"], "sent")}, "Five");
    const H = (id, sid, row, hist) => ({...A(id, sid, [row], hist[hist.length - 1]), history: hist.map(h => [h, 1])});
    assignmentsFrom([H("m4", "s4", "row:f", ["queued", "delivered", "working"]), H("m5", "s5", "row:g", ["sent"])]);
    assignmentsFrom([H("m4", "s4", "row:f", ["queued", "delivered", "working", "done"])]);
    const skipped = said.join("|") === t("askTyped", "Four") && !Assignments.watching("m4") && !Assignments.watching("m5");
    // ASG-12: one queued for two days is still watched, its outcome still told; its freshness is not its watch
    said.length = 0; Assignments.mine({assignment: A("m6", "s6", ["row:h"], "queued")}, "Six");
    const later = Date.now() + 2 * 86400e3;
    assignmentsFrom([A("m6", "s6", ["row:h"], "queued")], later); assignmentsFrom([], later);
    assignmentsFrom([H("m6", "s6", "row:h", ["queued", "delivered"])], later);
    const late = said.join("|") === t("askTyped", "Six");
    // ASG-12: a row moved onto a queue that held the same task already is that one's (it was handed to it last)
    Assignments.reset();
    assignmentsFrom([{...A("q0", "s7", ["row:i"], "queued"), at: 100, handed: 300}, {...A("q1", "s8", ["row:i"], "cancelled"), at: 200}]);
    const joined = (rowHanded("row:i") || {}).id === "q0";
    // ASG-14: each row by its own hand-over: row:k joining q2 does not take row:j back from q3, where it went since
    Assignments.reset();
    assignmentsFrom([{...A("q2", "s9", ["row:j", "row:k"], "queued"), at: 100, handed: {"row:j": 100, "row:k": 300}}, {...A("q3", "s10", ["row:j"], "queued"), at: 200}]);
    const perRow = rowHanded("row:j").id === "q3" && rowHanded("row:k").id === "q2";
    toast = t0; Assignments.reset();
    return [word, changed, told, rows, once, kept, old, skipped, late, joined, perRow].join(); })()`, "assignments");
  const wantAsked = await ev(`["queued/" + t("asgQueued"), true, true, "delivered,-,-,sent", true, true, true, true, true, true, true].join()`, "assignments want");
  if (asked !== wantAsked) errors.push("a row's hand-over is the server's assignment (ASG-6, S-10a, S-10b): " + asked + ", expected " + wantAsked);
  // ASG-1, ASG-6 end to end on the page: the real mailAsk sends the row's key, the server's answer marks the row, the
  // next state with it cancelled gives Hand over back; Your turn's row the same way
  const asgE2E = await ev(`(async () => {
    const a0 = api, t0 = toast, os = openSession, bodies = []; toast = () => {}; openSession = () => Promise.resolve(true); Assignments.reset();
    api = (url, body) => { bodies.push(url + " " + body.row); return Promise.resolve({result: "queued", sid: "a", assignment: {id: "e1", sid: "a", rows: [body.row], state: "queued", at: 1}}); };
    const mail = {id: "m9", subject: "S", sessions: [{sid: "a", live: true, name: "A"}]};
    const o = {kind: "mail", action: "reply", key: null, title: "S", url: null, at: 42, rk: "mail:m9", m: {open: "rsOpenMail", sessions: mail.sessions, ask: (sid, c) => mailAsk(mail, sid, c && c.row)}};
    const before = (rsHandBtn(o) || {}).className;
    await rsHand(o, mail.sessions[0], {}); await new Promise(r => setTimeout(r, 20));
    const sent = bodies.join() === "/api/mail/ask " + rsNews(o), handed = (rsHandBtn(o) || {}).className;
    assignmentsFrom([{id: "e1", sid: "a", rows: [rsNews(o)], state: "cancelled", at: 1}]);
    const back = (rsHandBtn(o) || {}).className;
    // Your turn: the hand-over goes with the row "t:" + its state, and the row reads the answer
    const mk = {entry: {id: "a", title: "a"}, name: "a", lane: "me", label: {code: "mail_waits", arg: "S"}, status_since: Date.now() / 1000 - 30,
      via: {sig: "m:m9", ask: (sid, row) => mailAsk(mail, sid, row)}};
    const g0 = goTo; goTo = () => Promise.resolve(); bodies.length = 0;
    renderTurn([mk]); $("lTurn").querySelector(".rs-hand").click(); await new Promise(r => setTimeout(r, 30));
    const turn = bodies.join() + "|" + !!$("lTurn").querySelector(".rs-handed");
    api = a0; toast = t0; openSession = os; goTo = g0; Assignments.reset(); renderTurn([]);
    return [before, sent, handed, back, turn].join(); })()`, "assignments end to end");
  if (asgE2E !== "rs-hand,true,rs-handed,rs-hand,/api/mail/ask t:m:m9|true") errors.push("assignments end to end (ASG-1, ASG-6): " + asgE2E);
  // ASG-7 (#695): an assignment the server says needs the user is a row of Your turn with its buttons; one that needs
  // nothing is not; the buttons go to /api/assignments/act
  const asgTurn = await ev(`(async () => {
    const a0 = api, t0 = toast, r0 = refresh, calls = []; toast = () => {}; refresh = () => Promise.resolve();
    api = (url, body) => { calls.push(url + " " + body.id + " " + body.act); return Promise.resolve({result: body.act === "send" ? "resumed" : "dropped"}); };
    const now = Date.now() / 1000, A = (id, sid, needs) => ({id, sid, rows: [], state: needs === "stuck" ? "queued" : needs === "unsure" ? "unsure" : "failed", at: now - 7200, history: [], needs, needs_at: needs ? now - 60 : undefined});
    const d = {assignments: [A("f1", "s1", "failed"), A("q1", "s2", "stuck"), A("u1", "s4", "unsure"), A("n1", "s3", undefined)], live: [{entry: {id: "s2"}, name: "Two", tty: "/dev/ttys5"}]};
    Assignments.fromState(d.assignments); const rows = assignTurn(d);
    renderTurn(rows);
    const shown = [...document.querySelectorAll("#lTurn .tr-row")].map(r => r.querySelector(".tr-q").textContent + "=" + [...r.querySelectorAll(".rs-hand")].map(b => b.textContent).join("+"));
    const want = [t("asgNeed_failed") + "=" + t("asgAgain") + "+" + t("asgElse") + "+" + t("asgDrop"), t("asgNeed_stuck") + "=" + t("asgElse") + "+" + t("asgUnqueue"), t("asgNeed_unsure") + "=" + t("asgAgain") + "+" + t("asgElse") + "+" + t("asgDrop")].join("|");  // ASG-22
    document.querySelectorAll("#lTurn .rs-hand").forEach(b => { b.click(); closeChipMenu(); }); await new Promise(r => setTimeout(r, 30));
    api = a0; toast = t0; refresh = r0; renderTurn([]);
    return [rows.length, rows[1].tty, shown.join("|") === want, calls.join(",")].join(); })()`, "assignments in Your turn");
  if (asgTurn !== "3,/dev/ttys5,true,/api/assignments/act f1 send,/api/assignments/act f1 drop,/api/assignments/act q1 drop,/api/assignments/act u1 send,/api/assignments/act u1 drop")
    errors.push("assignments that need you in Your turn (ASG-7): " + asgTurn);
  // ASG-8, ASG-9 (#697): working and done words (done by its mark); the card's mark lists its session's assignments;
  // "Another session…" lists the other live sessions and moves the task to the one picked
  const asgLife = await ev(`(async () => {
    const A = (state, mark) => ({id: state + (mark || ""), sid: "s1", rows: [], state, mark, at: 1, history: [], title: "PR 5"});
    const words = [A("working"), A("done", "✅"), A("done", "👉"), A("done", "⏳"), A("done", "👥"), A("done")].map(assignWord).join("|");
    const want = [t("asgWorking"), "✅ " + t("asgDone"), "👉 " + t("asgDoneMe"), "⏳ " + t("asgDoneProc"), "👥 " + t("asgDoneOthers"), t("asgDone")].join("|");
    const L0 = LAST, a0 = api, t0 = toast, r0 = refresh, calls = []; toast = () => {}; refresh = () => Promise.resolve();
    api = (url, body) => { calls.push(url + " " + body.id + " " + body.act + " " + body.to); return Promise.resolve({result: "queued", sid: body.to}); };
    LAST = {...L0, live: [{entry: {id: "s1"}, name: "One"}, {entry: {id: "s2"}, name: "Two"}, {entry: {id: "s3"}, name: "Three"}]};
    Assignments.fromState([{...A("done", "👉"), at: 100}, {...A("working"), at: 200, title: ""}, {...A("queued"), sid: "s9"}]);  // ASG-21
    const none = asgMark("s0") === null, m = asgMark("s1"), n = m.textContent;
    document.body.append(m); m.click();
    const items = [...document.querySelectorAll(".cm-menu .wm-q")].map(x => x.textContent).join("|"), first = (document.querySelector(".cm-menu .wm-n") || {}).textContent || "";
    closeChipMenu(); m.remove();
    const anchor = document.body.appendChild(el("button"));
    asgElse(anchor, {id: "f1", sid: "s1"});
    const offered = [...document.querySelectorAll(".cm-menu .cm-item")].map(x => x.textContent).join(",");
    const pick = [...document.querySelectorAll(".cm-menu .cm-item")].find(x => x.textContent === "Three"); if (pick) pick.click();
    await new Promise(r => setTimeout(r, 30)); closeChipMenu(); anchor.remove();
    LAST = L0; api = a0; toast = t0; refresh = r0; Assignments.reset();
    return [words === want, none, n, items === t("asgWorking") + "|👉 " + t("asgDoneMe"), first.endsWith(" · " + t("task")), offered, calls.join()].join(); })()`, "assignments' life");
  if (asgLife !== "true,true,2,true,true,Two,Three,/api/assignments/act f1 move s3")
    errors.push("assignments: working, done, the card's list, another session (ASG-8, ASG-9): " + asgLife);
  // SPD-6a (#612): a call with no answer fails in time; a failed state poll shows a steady mark until the next answer
  const conn = await ev(`(async () => {
    const f0 = fetch, w0 = API_WAIT, out = [];
    fetch = (p, o) => new Promise((res, rej) => o.signal.addEventListener("abort", () => rej(Object.assign(new Error("aborted"), {name: "AbortError"}))));
    API_WAIT = 50;
    try { await api("/api/state"); out.push("answered"); } catch (x) { out.push(x.message === t("apiTimeout")); }
    await refresh(); out.push(!!$("offline") && $("offline").textContent.includes(t("offlineMark")));
    fetch = f0; API_WAIT = w0; await refresh(); out.push(!$("offline"));
    stateGet.again = false; await new Promise(r => setTimeout(r, 300));  // no refresh of this test's left for the next
    return out.join(); })()`, "no connection");
  if (conn !== "true,true,true") errors.push("a hung server is seen (SPD-6a, #612): " + conn);
  // a search cleared while the tasks were still loading leaves no Tasks block behind (it drew the old search's tasks)
  const stale = await ev(`(async () => {
    const a0 = api; TASKS_Q = null;
    api = (p, b) => p === "/api/tasks" ? new Promise(r => setTimeout(() => r({groups: [{issues: [{key: "SAPI-1", summary: "pay", status: "Open", sessions: [], src: "jira"}]}]}), 200)) : a0(p, b);
    $("q").value = "pay"; const first = searchTasks(); $("q").value = ""; await searchTasks(); await first;
    api = a0; TASKS_Q = null; return $("tasksQ").style.display; })()`, "stale tasks");
  if (stale !== "none") errors.push("a cleared search left its tasks: " + stale);
  // PANE-11 (#611): a failed load is said and not kept: the next search asks again and finds
  const retry = await ev(`(async () => {
    const a0 = api; let calls = 0, down = true; TASKS_Q = null;
    api = (p, b) => p === "/api/tasks" ? (calls++, down ? Promise.reject(new Error("down")) :
      Promise.resolve({groups: [{issues: [{key: "SAPI-2", summary: "pay", status: "Open", sessions: [], mentions: [], src: "jira"}]}]})) : a0(p, b);
    $("q").value = "pay"; await searchTasks();
    const said = !!$("lTasksQ").querySelector(".tasks-failed") && $("tasksQ").style.display === "";
    down = false; await searchTasks();
    const found = $("lTasksQ").textContent.includes("SAPI-2");
    $("q").value = ""; await searchTasks(); api = a0; TASKS_Q = null;
    return [said, calls, found].join(); })()`, "tasks retry");
  if (retry !== "true,2,true") errors.push("a failed tasks load is said and retried (PANE-11, #611): " + retry);
  // PANE-7: a view change asks again whether the switch fits: the row never runs over,
  // and the switch is whole wherever it fits
  const refit = await ev(`(async () => {
    const v0 = VIEW, head = document.querySelector(".colmain > .ibhead"), sw = document.querySelector(".viewsw"), bad = [];
    for (let w = 380; w <= 1000; w += 20) {
      head.style.width = w + "px"; fitViewSw();
      for (const v of ["board", "map", "board"]) {
        setView(v);
        if (head.scrollWidth > head.clientWidth + 1) bad.push(w + ":" + v + ":over");
        const was = sw.classList.contains("compact"); fitViewSw();
        if (sw.classList.contains("compact") !== was) bad.push(w + ":" + v + ":stale");
      }
    }
    head.style.width = ""; setView(v0); fitViewSw(); return bad.join() || "ok"; })()`, "switch refit");
  if (refit !== "ok") errors.push("view switch refit (PANE-7): " + refit);
  // PANE-8 (#498): the Board has one density: no − / + beside the switch nor in its menu, the keys − and + change no
  // row, a density an older board kept is not read; PANE-7: no view but the Board and the Map
  const zoom = await ev(`(async () => {
    const v0 = VIEW, out = [];
    pickView("board"); await new Promise(r => setTimeout(r, 400));
    const probe = el("div", {class: "card v-board", text: "probe"}); $("lSess").append(probe); const h = () => probe.getBoundingClientRect().height;
    const h0 = h(); for (const k of ["-", "+", "="]) document.body.dispatchEvent(new KeyboardEvent("keydown", {key: k, bubbles: true}));
    out.push(h() === h0, !document.querySelector(".vzoom, #vLess, #vMore"), !document.documentElement.dataset.list);
    const sw = document.querySelector(".viewsw"); sw.classList.add("compact"); viewMenu(sw.querySelector("button"));
    out.push([...document.querySelectorAll(".cm-menu .cm-item, .pk-menu button")].length); closeChipMenu(); sw.classList.remove("compact");
    probe.remove();
    setView("huge"); out.push(VIEW, document.documentElement.dataset.view, localStorage.getItem("mc.view"));
    setView(v0); return out.join(); })()`, "one density");
  if (zoom !== "true,true,true,2,board,board,board") errors.push("one density (PANE-8, #498): " + zoom);
  // SEC-4 (#217): the consent bar asks one short question; what is sent shows on its link's click
  const consent = await ev(`(() => {
    consentBanner(true); const b = $("consentBanner"), what = b.querySelector(".cs-what"), out = [];
    out.push(!b.hidden, what.hidden, b.querySelector(".cs-ask").textContent === t("csAsk"));
    b.querySelector(".cs-more").click(); out.push(!what.hidden && what.textContent === t("csWhat"));
    consentBanner(false); out.push(b.hidden); return out.join(); })()`, "consent bar");
  if (consent !== "true,true,true,true,true") errors.push("consent bar (SEC-4, #217): " + consent);
  // SEC-15 (#240): the model can't answer: a bar says what is paused and until when, with Retry; gone when it can
  const mw = await ev(`(() => {
    const b = $("modelBanner"), out = [], until = Math.floor(Date.now() / 1000) + 3600;
    modelBanner({kind: "limit", text: "usage limit reached", until});
    const at = new Date(until * 1000).toLocaleTimeString(LANG, {hour: "2-digit", minute: "2-digit"});
    out.push(!b.hidden, b.querySelector(".mw-say").textContent === t("mw_limit", at), !!b.querySelector("button.mini"));
    modelBanner({kind: "login", text: "Please run /login", until}); out.push(b.querySelector(".mw-say").textContent === t("mw_login"));
    modelBanner(null); out.push(b.hidden); return out.join(); })()`, "model bar");
  if (mw !== "true,true,true,true,true") errors.push("model bar (SEC-15, #240): " + mw);
  // SPD-3 (#242): the issue's dialog opens before the server answers; what is typed meanwhile stays
  const fast = await ev(`(async () => {
    const real = api, out = []; let answer;
    api = (u, b) => u.startsWith("/api/jira") ? new Promise(r => { answer = r; }) : real(u, b);
    try {
      const p = openCreate("PAY-1");
      out.push($("dJira").open, $("jIssue").textContent.startsWith("PAY-1"), !!$("jWhere").querySelector(".j-finding"), $("jGo").disabled);
      $("jExtra").value = "mine";
      answer({key: "PAY-1", type: "Story", status: "To Do", summary: "Retry count", notes: [], where: {place: "/p/PAY-1"}, related: []}); await p;
      out.push($("jExtra").value === "mine", !$("jGo").disabled, !$("jWhere").querySelector(".j-finding"));
    } finally { api = real; $("dJira").close(); }
    return out.join(); })()`, "dialog at once");
  if (fast !== "true,true,true,true,true,true,true") errors.push("dialog at once (SPD-3, #242): " + fast);
  // S-21 (#245): a session whose tab waits for the trust question: its coming card says so, with "Go to the terminal",
  // and it is in Your turn
  const st21 = await ev(`(async () => {
    const op = {id: "op-s21", kind: "new", title: "PAY-9", sid: "s-trust", before: new Set(), started: Date.now(), answered: Date.now(), state: "waiting", steps: []};
    OPS.set(op.id, op); opNode(op); document.body.append(op.node);
    const real = api; let focused = null;
    if (stateGet.p) await stateGet.p.catch(() => {});  // #594: not the board's own refresh's answer
    api = (u, b) => u === "/api/state" ? real(u, b).then(d => ({...d, starting: {"s-trust": {why: "trust", tty: "/dev/ttys042", since: Date.now() / 1000 - 9}}}))
      : u === "/api/focus" ? (focused = b.tty, Promise.resolve({result: "ok"})) : real(u, b);
    try {
      await refresh(); opsPaint();
      const out = [op.node.querySelector(".op-now").textContent === t("st_trust"), op.node.classList.contains("op-me"), !op.node.querySelector(".op-go").hidden];
      op.node.querySelector(".op-go").click(); await new Promise(r => setTimeout(r, 50)); out.push(focused === "/dev/ttys042");
      out.push([...document.querySelectorAll("#lTurn .tr-row")].some(r => r.textContent.includes("PAY-9") && r.textContent.includes(t("st_trust"))));
      return out.join();
    } finally { api = real; OPS.delete(op.id); op.node.remove(); await refresh(); } })()`, "starting");
  if (st21 !== "true,true,true,true,true") errors.push("a session that does not start (S-21, #245): " + st21);
  // TEAMS-2 (#253): Settings → Teams: Sign in opens Microsoft's page and waits; signed in, the button signs out
  const tm = await ev(`(async () => {
    const real = api, open0 = window.open; let opened = null, st = {state: "none", signed_in: false};
    api = (u, b) => u === "/api/teams/signin" ? Promise.resolve({url: "https://login.example/authorize?x=1"}) : u === "/api/teams/status" ? Promise.resolve(st)
      : u === "/api/teams/signout" ? Promise.resolve({ok: true}) : real(u, b);
    window.open = u => { opened = u; };
    try {
      const box = teamsBtn(() => ({tenant: "t", client_id: "c"})); document.body.append(box);
      await new Promise(r => setTimeout(r, 50));
      const b = box.querySelector("button"), out = [b.textContent === t("teamsSignIn")];
      b.click(); await new Promise(r => setTimeout(r, 50));
      out.push(opened === "https://login.example/authorize?x=1", box.textContent.includes(t("teamsWaiting")));
      st = {state: "done", signed_in: true}; await new Promise(r => setTimeout(r, 2300));
      out.push(b.textContent === t("teamsSignOut"));
      b.click(); await new Promise(r => setTimeout(r, 50)); out.push(b.textContent === t("teamsSignIn"));
      box.remove(); return out.join();
    } finally { api = real; window.open = open0; } })()`, "teams sign-in");
  if (tm !== "true,true,true,true,true") errors.push("Teams sign-in (TEAMS-2, #253): " + tm);
  // SPD-6 (#244): one state request at a time; the pace follows the board; a fold does not draw the Radar again
  const pace = await ev(`(async () => {
    const real = api, realInbox = renderInbox; let n = 0, rel = [], inbox = 0;
    if (stateGet.p) await stateGet.p.catch(() => {});  // #594: not the board's own refresh under way
    api = (u, b) => u === "/api/state" ? (n++, new Promise(r => rel.push(() => real(u, b).then(r)))) : real(u, b);
    const out = [];
    try {
      const a = refresh(), b = refresh(), c = refresh();
      await new Promise(r => setTimeout(r, 50)); out.push(n === 1);  // main: 3
      const free = () => rel.splice(0).forEach(f => f());  // every one waiting (main: three)
      free(); await new Promise(r => setTimeout(r, 50)); free(); await Promise.all([a, b, c]); await new Promise(r => setTimeout(r, 100));
      out.push(n <= 2);  // the asks meanwhile: one more at most
      free();
      Object.defineProperty(document, "hidden", {get: () => true, configurable: true});
      out.push(statePace() === 30000);
      delete document.hidden;
      out.push(statePace() <= 6000);
      const sid = (LAST.live[0] || {entry: {id: "s-fold"}}).entry.id; renderInbox = () => { inbox++; return realInbox(); };
      let n0 = inbox; toggle(sid); const n1 = inbox - n0; await new Promise(r => setTimeout(r, 100));
      n0 = inbox; toggle(sid); const n2 = inbox - n0;
      out.push(n1 + n2 === 0);  // what the fold itself draws, at once (a timer's own redraw meanwhile is not the fold's); main: 4
      const own = ownersIndex();
      const sids = new Set([...own.prs.keys(), ...own.mails.keys(), ...own.waits.keys(), ...LAST.live.map(x => x.entry.id), "nobody"]);
      out.push([...sids].every(id => JSON.stringify(own.mails.get(id) || []) === JSON.stringify(sessionMails(id))
        && JSON.stringify(own.waits.get(id) || []) === JSON.stringify(sessionWaits(id))
        && (!Radar.getPrs() || JSON.stringify(own.prs.get(id) || []) === JSON.stringify(sessionPrs(id)))));
    } catch (e) { out.push("ERR " + e.message); } finally { api = real; renderInbox = realInbox; }
    return out.join(); })()`, "refresh pace");
  if (pace !== "true,true,true,true,true,true") errors.push("refresh pace (SPD-6, #244): " + pace);
  // SPD-5 (#243): Clone and Create close their dialog at once; a failed operation's card offers Retry. SPD-4: the card's
  // text says what goes on, the buttons keep their labels
  const cl = await ev(`(async () => {
    let got = null; askClone({repo: "acme/runbooks", dest: "/tmp/runbooks"}, d => { got = d; return new Promise(() => {}); });
    const out = [$("dClone").open]; cloneGo(); out.push(!$("dClone").open, got === "/tmp/runbooks");
    let again = 0; const real = api;
    api = (u, b) => u === "/api/ops" ? Promise.resolve({}) : u === "/api/from_jira" ? Promise.reject(new Error("no such folder")) : real(u, b);
    try {
      openPicker(); $("jInfo").style.display = ""; $("jGo").dataset.key = "PAY-1"; $("jWhere").replaceChildren(el("input", {type: "radio", name: "jWhere", value: "other", checked: ""}), el("input", {id: "jCwd", value: "/tmp/x"}));
      $("jGo").disabled = false; $("jGo").click(); out.push(!$("dJira").open);
      await new Promise(r => setTimeout(r, 300));
      const op = [...OPS.values()].find(o => o.title === "PAY-1");
      out.push(!!op && op.state === "failed", !!op && !!op.node && !op.node.querySelector(".op-retry").hidden);
      if (op) { op.retry = () => { again++; }; op.node.querySelector(".op-retry").click(); }
      out.push(again === 1, ![...OPS.values()].some(o => o.title === "PAY-1"));
    } finally { api = real; }
    return out.join(); })()`, "operation on the card");
  if (cl !== "true,true,true,true,true,true,true,true") errors.push("operation on the card (SPD-5, #243): " + cl);
  // S-19, S-20 (#252): Close all: a session in the Claude app leaves the board (not "stays open"); no tab, not the app: stays.
  // AG-3a (#329): the groups are the server's answer (power), never the tab: a session with a tab the server keeps, stays
  const pw = await ev(`(() => {
    const mk = (id, tty, host, power, lane) => ({entry: {id}, name: id, tty, host, power, lane: lane || "done"});
    const g = powerGroups([mk("term", "/dev/ttys1", "term", "close"), mk("app", null, "app", "leave"), mk("appbusy", null, "app", "leave", "busy"), mk("ide", null, "other", null),
                           mk("kept", "/dev/ttys2", "term", null)]);
    return JSON.stringify(g); })()`, "close all groups");
  if (pw !== '{"now":["term"],"wait":["appbusy"],"proc":[],"app":["app"],"stay":["ide","kept"]}') errors.push("close all groups (S-20, #252, AG-3a): " + pw);
  // CARD-34 (#198): a list by its indents: nested lists inside their items, the numbers kept
  const lists = await ev(`(() => {
    const tree = n => n.nodeType === 3 ? n.textContent.trim() : ["OL", "UL", "LI"].includes(n.tagName)
      ? n.tagName.toLowerCase() + (n.getAttribute("start") ? "@" + n.getAttribute("start") : "") + "(" + [...n.childNodes].map(tree).filter(Boolean).join(",") + ")"
      : [...n.childNodes].map(tree).filter(Boolean).join(",");
    const show = src => md(src).map(tree).join(" ");
    return [show("1. First.\\n   - sub a;\\n   - sub b\\n2. Second.\\n3. Third."),
            show("- one\\n  1. a\\n  2. b\\n- two"),
            show("1. top\\n   - mid\\n     - deep\\n2. next"),
            show("3. three\\n\\n4. four\\n\\nAfter."),
            show("1. item\\n   more of it\\n- other kind")].join(" | "); })()`, "nested lists");
  const want = "ol(li(First.,ul(li(sub a;),li(sub b))),li(Second.),li(Third.)) | ul(li(one,ol(li(a),li(b))),li(two)) | "
    + "ol(li(top,ul(li(mid,ul(li(deep))))),li(next)) | ol@3(li(three),li(four)) After. | ol(li(item,more of it)) ul(li(other kind))";
  if (lists !== want) errors.push("nested lists (CARD-34, #198): " + lists);
  // S-16: a Radar row that resumes a session takes one click: more clicks while it is on its way resume nothing more
  const once = await ev(`(async () => {
    let n = 0; const o = {key: "ABC-7", title: "T", at: 1, rk: "f:x:7", m: {ask: () => { n++; return new Promise(r => setTimeout(r, 300)); }}};
    const tg = rsTarget; rsTarget = () => ({act: "resume", s: {sid: "z"}});
    rsGo(o, null, true); rsGo(o, null, true); rsGo(o, null, true);
    await new Promise(r => setTimeout(r, 500));
    rsTarget = tg; const busy = RS_FLIGHT.has(rsNews(o)); RS_FLIGHT.delete(rsNews(o));
    return n + "," + busy; })()`, "one start per row");
  if (once !== "1,true") errors.push("one start per row (S-16): " + once);
  // S-17: the close dialog's note: the field is shut and covered while it is written; then it is the note; "Write it
  // myself" stops waiting at once and what comes later does not replace the user's words
  const cnote = await ev(`(async () => {
    const a0 = api, out = []; let calls = 0;
    api = (p, b) => p === "/api/close_note" ? (calls++, new Promise(r => setTimeout(() => r({task: "T", done: ["D1", "D2"], left: "L"}), 80))) : a0(p, b);
    const s = {entry: {id: "cn1", last_text_ts: "2026-12-07T10:00:00Z", away: "where"}, name: "N"};
    openClose(s); const w = $("cWait"), r = w.getBoundingClientRect(), f = $("cNote").getBoundingClientRect();
    out.push(!w.hidden && $("cNote").readOnly && Math.abs(r.top - f.top) < 2 && Math.abs(r.height - f.height) < 2 && /\\d/.test($("cWaitS").textContent));
    const p = closeNote; await p;
    out.push(w.hidden && !$("cNote").readOnly && $("cNote").value === [t("rcTask") + " T", t("rcDone"), "- D1", "- D2", t("rcNext") + " L"].join("\\n") && calls === 1); $("dClose").close();
    openClose(s); $("cSelf").click(); out.push(w.hidden && !$("cNote").readOnly && $("cNote").value === "where");
    $("cNote").value = "mine"; await new Promise(r => setTimeout(r, 150)); out.push($("cNote").value === "mine"); $("dClose").close();
    // Close never waits: while the note is written it goes at once and leaves the note to the board
    const o0 = opApi; let sent = null;
    api = p => p === "/api/close_note" ? new Promise(() => {}) : a0(p);
    opApi = (p, b) => { sent = [p, b]; return Promise.resolve({result: "ok"}); };
    openClose(s); out.push(getComputedStyle(document.querySelector(".cn-later")).display !== "none" && !!document.querySelector(".cn-later").textContent);
    $("cGo").click(); await new Promise(r => setTimeout(r, 50));
    out.push(!!sent && sent[0] === "/api/close" && sent[1].note === "" && sent[1].note_later === true && !$("dClose").open);
    opApi = o0; api = a0; return out.join(); })()`, "close note");
  if (cnote !== "true,true,true,true,true,true") errors.push("close note (S-17): " + cnote);
  // CFG-15/18: one strip: a version on disk (Restart now) before one on GitHub (is out · Update); hiding "is out" does
  // not hide "installed"; Settings offers the same next to the version, or the check
  const upd = await ev(`(() => {
    const b = $("updBanner"), out = [], ls = ["mc.updSeen", "mc.updOutSeen"].map(k => localStorage.getItem(k));
    ["mc.updSeen", "mc.updOutSeen"].forEach(k => localStorage.removeItem(k));
    updBanner({version: "0.3", newer: null, out: "0.4", notes: "https://github.com/x/y/releases"});
    out.push(!b.hidden && b.textContent.includes("0.4") && !!b.querySelector("a.upd-notes") && b.querySelector(".primary").textContent === t("updGet"));
    b.querySelector("button[title]").click(); updBanner({version: "0.3", newer: null, out: "0.4"}); out.push(b.hidden);
    updBanner({version: "0.3", newer: "0.4", out: null}); out.push(!b.hidden && b.querySelector(".primary").textContent === t("updRestart"));
    updBanner({version: "0.3", newer: "0.4", out: "0.5"}); out.push(b.querySelector(".primary").textContent === t("updRestart"));
    verLine({version: "0.3", kind: "plugin", out: "0.4", can_check: true}); out.push($("sVer").textContent.includes(t("updGetTo", "0.4")));
    verLine({version: "0.3", kind: "plugin", can_check: true}); out.push($("sVer").textContent.includes(t("updCheck")));
    verLine({version: "0.3", kind: "folder"}); out.push(!$("sVer").querySelector("button"));
    ["mc.updSeen", "mc.updOutSeen"].forEach((k, i) => ls[i] === null ? localStorage.removeItem(k) : localStorage.setItem(k, ls[i]));
    updBanner(null); return out.join(); })()`, "updates");
  if (upd !== "true,true,true,true,true,true,true") errors.push("updates (CFG-15, CFG-18): " + upd);
  // REC-6 (#457): the session's ⏳ holds the card off "waits for me" only for what had no news after it
  const rc6 = await ev(`(() => {
    const s0 = {entry: {id: "r6", turn_mark: {mark: "⏳", words: "CI", since: "2026-12-07T10:05:00Z"}}, lane: "done", label: {code: "ready"}};
    const pr = at => [{needs_me: true, updated: Date.parse(at) / 1000, repo: "r", id: 8, key: "k", reasons: []}];
    return [sessionTurn(s0, pr("2026-12-07T10:01:00Z"), [], []).lane, sessionTurn(s0, pr("2026-12-07T10:20:00Z"), [], []).lane].join(); })()`, "news after the mark");
  if (rc6 !== "done,me") errors.push("news after the mark (REC-6, #457): " + rc6);
  // RAD-11g, W-1b: a row no session works on opens the menu (no new session on a click); a row of the same person as a
  // row a live session works on offers that session first, as a guess; under the pointer the row says where it goes
  const guess = await ev(`(() => {
    const L0 = LAST; const live = {sid: "s405", name: "PAY-405 keys", live: true, rank: 3};
    const mailRow = {kind: "mail", did: "m:1", key: null, title: "Refund incidents", who: "Leo Novak", at: 1000, m: {sessions: [live], ask: () => 1, fresh: () => 1}};
    const slackRow = {kind: "slack", did: "f:slack:2", key: "@Leo Novak", title: "did you see my mail?", who: "@Leo Novak", at: 1200, m: {sessions: [], ask: () => 1, fresh: () => 1}};
    const other = {kind: "slack", did: "f:slack:3", key: "#payments", title: "alert", who: "Maya", at: 1200, m: {sessions: [], ask: () => 1, fresh: () => 1}};
    const rr = radarRows; radarRows = () => [mailRow, slackRow, other];
    const out = [rsTarget(slackRow).act + ":" + (rsTarget(slackRow).s || {}).sid, rsTarget(other).act, rsTarget(mailRow).act,
      rsTo(slackRow).textContent.startsWith("? "), rsTo(other).textContent === t("rsToChoose"), rsTo(mailRow).textContent.startsWith("→ ")];
    const b = document.createElement("div"); document.body.append(b); rsMenu(slackRow, b);
    const items = [...document.querySelectorAll(".cm-menu .cm-item")].map(x => x.firstChild.textContent);
    out.push(items.indexOf("→ PAY-405 keys") >= 0 && items.indexOf("→ PAY-405 keys") < items.findIndex(x => x.startsWith(t("rsNewSession")))  /* #189: its ⌥-click after it */ && !!document.querySelector(".cm-menu .cm-ses .cm-pick"));
    closeChipMenu(); b.remove(); radarRows = rr; LAST = L0;
    return out.join(); })()`, "radar click");
  if (guess !== "guess:s405,menu,send,true,true,true,true") errors.push("radar click (RAD-11g, W-1b): " + guess);
  // PANE-5: the layout's rules: Sessions alone in its column, at most four columns, every pane once; a move that breaks
  // them leaves the layout; moved panes stand where the layout says, and the reset brings back the first one
  const dock = await ev(`(() => {
    const L = [["sessions"], ["turn", "radar", "recaps", "archive"]], out = [];
    out.push(JSON.stringify(layoutMove(L, "radar", {newCol: 2})));
    out.push(JSON.stringify(layoutMove(L, "recaps", {col: 1, at: 0})));
    out.push(JSON.stringify(layoutMove(L, "turn", {col: 0, at: 0})) === JSON.stringify(L));
    out.push(JSON.stringify(layoutMove(L, "sessions", {newCol: 2})));
    out.push(JSON.stringify(layoutMove(layoutMove(layoutMove(L, "radar", {newCol: 2}), "recaps", {newCol: 3}), "turn", {newCol: 0})));
    setLayout(layoutMove(L, "radar", {newCol: 0}));
    const kids = [...document.querySelector("main.cols").children].filter(n => !n.hidden && n.getClientRects().length);
    out.push(kids.map(n => n.classList.contains("colmain") ? "S" : [...n.querySelectorAll(".pane")].map(x => x.className.split(" ")[1]).join("+")).join(","));
    const r = $("lNeeds").getBoundingClientRect(), s = document.querySelector(".colmain").getBoundingClientRect();
    out.push(r.right <= s.left);
    setLayout(null); out.push(localStorage.getItem("mc.layout"));
    const cs = document.querySelector("main.cols .csplit"), ps = document.querySelector(".p-radar").previousElementSibling;  // the handles came back with the panes
    out.push(!!cs && cs.getClientRects().length > 0 && !!ps && ps.classList.contains("psplit"));
    out.push([...document.querySelector("main.cols").children].filter(n => n.tagName === "ASIDE" && !n.hidden).length);
    return out.join("|"); })()`, "dock");
  if (dock !== '[["sessions"],["turn","recaps","archive"],["radar"]]|[["sessions"],["recaps","turn","radar","archive"]]|true|[["turn","radar","recaps","archive"],["sessions"]]|[["sessions"],["turn","archive"],["radar"],["recaps"]]|p-radar,S,p-turn+p-recaps+p-archive|true||true|1')
    errors.push("dock (PANE-5): " + dock);
  // PANE-2: Sessions hidden, then shown again, in both views: the rows (or the map) come back with their size
  for (const v of ["board", "map"]) {
    await ev(`setView("${v}"); setPanes(["sessions","recaps","archive"])`, "hide sessions " + v); await sleep(300);
    await ev(`setPanes(defaultsOff)`, "show sessions " + v); await sleep(400);
    const back = await ev(`(() => { const n = document.querySelector("#lSess > *"); if (!n) return "none"; const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0 || JSON.stringify(r); })()`, "sessions back " + v);
    if (back !== true && back !== "none") errors.push(`sessions back in ${v} (PANE-2): ${back}`);
  }
  await ev(`setView("board")`, "view back");
  // PANE-3: Your turn: every waiting session, the count's too: first their own questions and permissions, then those
  // waiting for an object of their card with its reason; the longest waiting first in each; none: one line
  const turn = await ev(`(async () => {
    const now = Date.now() / 1000, mk = (id, label, ago, text) => ({entry: {id, title: id, last_text: text}, name: id, lane: "me", label, status_since: now - ago});
    const pr = {code: "pr_waits", arg: "#5: changes requested"};
    renderTurn([mk("new", {code: "permission"}, 60, "Run it?"), mk("pr", pr, 900, ""), mk("old", {code: "question"}, 600, "Which one?")]);
    const rows = [...document.querySelectorAll("#lTurn .tr-row")].map(r => r.querySelector(".tr-n").textContent + ":" + (r.querySelector(".tr-q") || {}).textContent);
    // M-0h (#627 G): the reason is worded as the Board's row words it (stateOf's detail), one wording
    const want = ["old:Which one?", "new:Run it?", "pr:" + stateOf({lane: "me", label: pr, entry: {}}).detail].join();
    const n = $("nTurn").textContent;
    // a session that waits for an object's news: "Hand over" gives it, once a state; a plain click only goes
    const sent = [], g0 = goTo; goTo = s => { sent.push("go " + s.entry.id); return Promise.resolve(); };
    const obj = {...mk("obj", pr, 30, ""), via: {sig: "pr:x:1", ask: (sid, row) => (sent.push("ask " + sid), Assignments.mine({assignment: {id: String(Math.random()), sid, rows: [row], state: "queued", at: 1}}, sid), true)}};
    renderTurn([obj]); const r0 = () => $("lTurn").querySelector(".tr-row");
    r0().click(); r0().querySelector(".rs-hand").click();
    await new Promise(r => setTimeout(r, 30)); sent.push(r0().querySelector(".rs-handed") ? "handed" : "not");
    r0().dispatchEvent(new MouseEvent("click", {bubbles: true, metaKey: true})); goTo = g0; Assignments.forget("t:pr:x:1");
    renderTurn([mk("own", {code: "question"}, 30, "Which?")]); sent.push($("lTurn").querySelector(".rs-hand") ? "button on a question" : "no button");
    renderTurn([]); const empty = $("lTurn").textContent === t("turnEmpty");
    renderTurn(WAITING);
    return (rows.join() === want || rows.join()) + "|" + n + "|" + empty + "|" + sent.join(); })()`, "your turn");
  if (turn !== "true|3|true|go obj,ask obj,go obj,handed,go obj,no button") errors.push("your turn (PANE-3): " + turn);
  {
  // RAD-11h (#86): a row's menu and the keyboard's focus outlive a refresh. Real keys, the page's own refresh running.
  const key = async (k, code) => { for (const type of ["keyDown", "keyUp"]) await cmd("Input.dispatchKeyEvent", {type, key: k, code: k, windowsVirtualKeyCode: code, ...(k === "Enter" && type === "keyDown" ? {text: "\r"} : {})}); await sleep(60); };
  const redraw = "renderInbox(); refresh.local = false; await refresh(); await new Promise(r => setTimeout(r, 120));";
  const menuState = `(() => { const m = document.querySelector(".cm-menu"), a = document.activeElement, on = document.querySelector(".rs-row.on");
    return [m ? "open" : "closed", m && m.contains(a) ? "in:" + a.textContent.slice(0, 20) : a.closest(".rs-row") ? a.className + "@" + a.closest(".rs-row").querySelector(".rs-title").textContent : a.tagName,
      on ? on.querySelector(".rs-title").textContent : "-"].join("|"); })()`;
  await ev(`(() => { window.ROWS0 = inboxNeeds; const now = Date.now() / 1000; window.OPENED = [];
    window.MENUROWS = ["First", "Second", ...Array.from({length: 40}, (_, i) => "More " + i)].map((x, i) => ({did: "d" + i, dsig: "1", rk: "d" + i, key: "", title: x, sub: "", kind: "mail", at: now - 600 - i, m: {}}));
    inboxNeeds = () => MENUROWS; renderInbox();
    document.querySelectorAll(".rs-row .rs-dots")[1].focus(); })()`, "rows for the menu");
  const held = {};
  await ev(`(async () => { ${redraw} })()`, "redraw"); held.focusKept = await ev(menuState, "menu state");
  await ev(`document.querySelectorAll(".rs-row .rs-dots")[1].focus()`, "focus");
  await key("Enter", 13); held.opened = await ev(menuState, "menu state");
  await key("ArrowDown", 40); await key("ArrowUp", 38); held.arrows = await ev(menuState, "menu state");
  await ev(`(async () => { MENUROWS.unshift({...MENUROWS[0], did: "dn", rk: "dn", title: "New", at: Date.now() / 1000}); ${redraw} ${redraw} })()`, "redraw"); held.redrawn = await ev(menuState, "menu state");
  await key("Escape", 27); held.escaped = await ev(menuState, "menu state");
  await key("Enter", 13);
  const gap = `(() => { const m = document.querySelector(".cm-menu"), r = document.querySelector(".rs-row.on"); if (!m || !r) return null; const a = m.getBoundingClientRect(), b = r.getBoundingClientRect(); return Math.round(Math.min(Math.abs(a.top - b.bottom), Math.abs(b.top - a.bottom))); })()`;
  await ev(`(async () => { let n = document.querySelector(".rs-row.on"); while (n && !(n.scrollHeight > n.clientHeight + 2 && /auto|scroll/.test(getComputedStyle(n).overflowY))) n = n.parentElement;
    (n || document.scrollingElement).scrollTop += 12; await new Promise(r => setTimeout(r, 150)); })()`, "scroll");
  held.scrolled = await ev(menuState, "menu state") + "|" + await ev(gap, "gap");
  await ev(`(async () => { MENUROWS.splice(MENUROWS.findIndex(x => x.title === "Second"), 1); ${redraw} })()`, "redraw"); held.gone = (await ev(menuState, "menu state")).split("|")[0];
  // the row's text does not move under the pointer
  const at = await ev(`(() => { const r = document.querySelector(".rs-row").getBoundingClientRect(); return [r.left + 60, r.top + 8]; })()`, "row");
  const width = `document.querySelector(".rs-row .rs-title").getBoundingClientRect().width`;
  await cmd("Input.dispatchMouseEvent", {type: "mouseMoved", x: 5, y: 5}); await sleep(100); 
  await ev(`MENUROWS.forEach(o => o.m = {fresh: () => {}}); renderInbox()`, "a row that says where its click goes"); const w1 = await ev(width, "width");
  await cmd("Input.dispatchMouseEvent", {type: "mouseMoved", x: at[0], y: at[1]}); await sleep(200);
  held.hover = [w1, await ev(width, "width"), await ev(`getComputedStyle(document.querySelector(".rs-row:hover .rs-to")).display !== "none"`, "where a click goes")].join();
  if (process.env.MENU30) {  // by hand: half a minute of the page's own refresh, the sources' reads with it
    await ev(`document.querySelectorAll(".rs-row .rs-dots")[1].focus()`, "focus"); await key("Enter", 13); await sleep(32000);
    held.after30 = await ev(menuState, "menu state");
  }
  await ev(`closeChipMenu(); inboxNeeds = ROWS0; renderInbox()`, "rows back");
  const item1 = (held.opened || "").split("|")[1];
  const wantMenus = {focusKept: "closed|icon dots rs-dots@Second|-", opened: `open|${item1}|Second`, arrows: `open|${item1}|Second`, redrawn: `open|${item1}|Second`,
    escaped: "closed|icon dots rs-dots@Second|-", scrolled: `open|${item1}|Second|4`, gone: "closed", hover: [w1, w1, true].join(), ...(held.after30 ? {after30: held.after30.replace(/^closed/, "open (30 s)")} : {})};
  if (!/^in:/.test(item1)) errors.push("menu: the focus is not in it: " + held.opened);
  for (const k of Object.keys(wantMenus)) if (held[k] !== wantMenus[k]) errors.push(`menu (RAD-11h) ${k}: ${held[k]}, expected ${wantMenus[k]}`);
  if (process.env.MENU30) console.log("after 30 s: " + held.after30);
  }
  // PANE-9, PANE-10: the page's copy of the search rule; the archive read only when open; a late answer dropped; the way back
  {
  const cases = JSON.parse((await import("node:fs")).readFileSync(new URL("./find_cases.json", import.meta.url), "utf8"));
  const bad = await ev(`${JSON.stringify(cases)}.filter(([q, n, r, want]) => qHit(n, r, q) !== want).map(x => x.join(" | ")).join("; ")`, "search rule");
  if (bad) errors.push("search rule (PANE-9), the page's copy differs from mycenter/rules/find.py: " + bad);
  const find = await ev(`(async () => {
    const api0 = api, card0 = archCard, calls = [], out = [], wait = ms => new Promise(r => setTimeout(r, ms)), h = document.querySelector('h2[data-sec="arch"]');
    let built = 0, slow = 0;
    archCard = e => { built++; return el("div", {class: "card", text: e.id}); };
    api = async (p, b) => { if (!p.startsWith("/api/archive")) return api0(p, b);
      const u = new URL(p, "http://x"), q = u.searchParams.get("q"), n = +u.searchParams.get("limit"); calls.push(q + ":" + n);
      if (q === slow) await wait(400);
      return {items: n ? [{id: "for-" + q}] : [], total: 243}; };
    const cards = () => $("lArch").children.length + " " + $("nArch").textContent;
    delete SECS.arch; applySections(); await loadArchive(); await loadArchive();
    out.push(calls.splice(0).join(), built, cards());                                     // folded: the count alone
    h.click(); await wait(50); out.push(calls.splice(0).join(), $("lArch").querySelectorAll(".card").length);  // opened: its cards
    h.click(); await wait(50); out.push(calls.splice(0).join(), $("lArch").children.length); // folded again: none
    const type = v => { $("q").value = v; $("q").oninput(); };
    slow = "ab"; type("ab"); await wait(300); type("abc-1"); await wait(900);              // the answer for "ab" comes last
    out.push(calls.splice(0).join(), $("lArch").querySelector(".card").textContent, getComputedStyle($("lArch")).display !== "none", document.body.classList.contains("q-on"));
    const w0 = inboxNeeds, at = Date.now() / 1000, row = (i, url, title, ago) => ({did: "q" + i, rk: "q" + i, key: "web#" + i, url, title, sub: "", kind: "mail", at: at - ago, m: {}});
    inboxNeeds = () => [row(123, "https://github.com/o/web/pull/123", "newer", 10), row(12, "https://github.com/o/web/pull/12", "older", 9000), row(5, "https://github.com/o/web/pull/5", "other", 20)];
    // #594: the search asks the server (/api/match) first: wait for its answer, not a fixed time
    const until = async f => { for (let i = 0; i < 60 && !f(); i++) await wait(50); };
    const titles = () => [...document.querySelectorAll("#lNeeds .rs-title")].map(x => x.textContent).join();
    type("web#12"); await until(() => titles() === "older,newer"); out.push(titles());
    type("zzz nothing"); await until(() => !document.querySelectorAll("#lNeeds .rs-row").length); out.push(document.querySelectorAll("#lNeeds .rs-row").length);
    inboxNeeds = w0;
    type("abc-7"); searchDone(); await wait(400); out.push($("q").value, ($("qInfo").querySelector(".qback svg.gi") ? "↩" : "") + $("qInfo").textContent, document.body.classList.contains("q-on"));  // #529: ↩ is drawn
    $("qInfo").querySelector("button").click(); await wait(400); out.push($("q").value);
    clearSearch(); await wait(400); out.push(($("qInfo").querySelector(".qback svg.gi") ? "↩" : "") + $("qInfo").textContent);  // #529: ↩ is drawn
    api = api0; archCard = card0; await loadArchive();
    return out.join(" / "); })()`, "archive and search");
  const wantFind = ":0,:0 / 0 / 0 243 / :100 / 1 / :0 / 0 / ab:100,abc-1:100 / for-abc-1 / true / true / older,newer / 0 /  / ↩ abc-7 / false / abc-7 / ";
  if (find !== wantFind) errors.push("archive and search (PANE-9, PANE-10): " + find + ", expected " + wantFind);
  }
  // REC-4: a long history folds by day
  const steps = await ev(`(() => {
    const now = Date.now() / 1000, day = k => rsDayStart(k, now) + (k ? 40000 : 1), sh = [];
    const mk = (n, k) => Array.from({length: n}, (_, i) => ({at: day(k) - i / 100, done: "s" + k + "." + i}));
    const box = $("lRecaps"), show = () => sh.push([...box.querySelectorAll(".rc-earlier > *")].map(n => n.classList.contains("rc-e") ? "." : (n.querySelector(".rc-ar") ? (n.querySelector(".rc-ar.down") ? "▾" : "▸") : "") + n.textContent).join(""));  // #529: the fold is drawn
    const day0 = Array.from({length: 11}, (_, i) => ({at: rsDayStart(0, now) + 0.5 - i / 100, done: "t" + i}));
    const draw = earlier => { box.dataset.sig = ""; RC_OPEN.add("rx"); RC_STEPS.set("rx", {key: now + ":" + earlier.length, steps: earlier});
      renderRecaps([{sid: "rx", name: "X", task: "a", done: "b", next: "c", at: now, live: false, n_earlier: earlier.length}], []); show(); };
    draw([...day0, ...mk(3, 1), ...mk(2, 2)]);
    const btn = i => { box.querySelectorAll(".rc-fold")[i].click(); show(); };
    btn(0); btn(1); btn(0);
    RC_DAYS.clear(); draw([...mk(2, 1), ...mk(2, 2)]); btn(0);
    const n = box.querySelector(".rc-history").textContent === t("rcHistory", 4) ? "4" : "missing";
    RC_OPEN.delete("rx"); RC_DAYS.clear(); RC_STEPS.clear(); renderRecaps([], []);
    const d2 = rsDay(2, now); return sh.map(x => x.replaceAll(rsDay(1, now), "Y").replaceAll(d2, "D")).join(" / ") + " / " + n; })()`, "recap steps");
  const wantSteps = "........▸+3▸Y3▸D2 / ...........▾−3▸Y3▸D2 / ...........▾−3▾Y3...▸D2 / ........▸+3▾Y3...▸D2 / ▾Y2..▾D2.. / ▸Y2▾D2.. / 4";
  if (steps !== wantSteps) errors.push("recap steps (REC-4): " + steps + ", expected " + wantSteps);
  // SPD-6b (#613): an opened recap asks for its steps (once per change); the search asks the server about the text the
  // poll leaves out (a session's whole text, a recap's earlier steps)
  const lazy = await ev(`(async () => {
    const a0 = api, asked = [], now = Date.now() / 1000;
    api = (p, b) => { asked.push(p + (b && b.sid ? ":" + b.sid : "") + (b && b.q ? ":" + b.q : ""));
      return p === "/api/recap_steps" ? Promise.resolve({earlier: [{at: now - 900, done: "Old step"}]}) :
        p === "/api/match" ? Promise.resolve({live: ["m1"], recaps: ["r1"]}) : a0(p, b); };
    const out = [];
    try {
      const box = $("lRecaps"), items = [{sid: "r1", name: "R", task: "Radar", done: "d", next: "", at: now, live: false, n_earlier: 1}];
      RC_OPEN.add("r1"); box.dataset.sig = ""; renderRecaps(items, []);
      await new Promise(r => setTimeout(r, 50));
      box.dataset.sig = ""; renderRecaps(items, []);  // a background refresh may have drawn the real recaps meanwhile
      out.push([...box.querySelectorAll(".rc-d")].map(x => x.textContent).join());
      box.dataset.sig = ""; renderRecaps(items, []); out.push(asked.filter(x => x.startsWith("/api/recap_steps")).length);
      $("q").value = "deepword"; await searchMatch();
      out.push(sessHit({entry: {id: "m1"}, prs: [], waits: []}) > 0, sessHit({entry: {id: "m2"}, prs: [], waits: []}) > 0);
      box.dataset.sig = ""; renderRecaps(items, []); out.push(!!box.querySelector('[data-sid="r1"]'));
      await searchMatch(); out.push(asked.filter(x => x.startsWith("/api/match")).length);
    } finally { $("q").value = ""; await searchMatch(); api = a0; RC_OPEN.clear(); RC_STEPS.clear(); renderRecaps([], []); }
    return out.join(); })()`, "lazy recaps");
  if (lazy !== "Old step,1,true,false,true,1") errors.push("the poll carries what the page draws (SPD-6b, #613): " + lazy);
  // #842: a session the server matched by its text and whose key is exactly the query ranks as exact (2), not 1; the same
  // query asks the server again once the board has read the sessions anew, and says when what it matched changed
  const again = await ev(`(async () => {
    const a0 = api, out = []; let said = ["m1"], n = 0;
    api = (p, b) => p === "/api/match" ? (n++, Promise.resolve({live: said, recaps: []})) : a0(p, b);
    try {
      $("q").value = "abc-44"; await searchMatch("v1");
      out.push(sessHit({entry: {id: "m1", keys: ["ABC-44"]}, prs: [], waits: []}));
      out.push(await searchMatch("v1"), n);                  // the same answer: not asked again
      said = ["m2"]; out.push(await searchMatch("v2"), n);  // a new one: asked, and it changed
      out.push(sessHit({entry: {id: "m2"}, prs: [], waits: []}), sessHit({entry: {id: "m1"}, prs: [], waits: []}));
      n = 0; await refresh(); await new Promise(r => setTimeout(r, 50)); out.push(n);  // the board's own poll asks it
      // #853: two asks of the same query; the second answers first, the first comes later: the second's stays
      const gates = []; api = (p, b) => p === "/api/match" ? new Promise(r => gates.push(r)) : a0(p, b);
      const first = searchMatch("v3"), second = searchMatch("v4");
      gates[1]({live: ["fresh"], recaps: []}); await second;
      gates[0]({live: ["old"], recaps: []}); await first;
      out.push([...MATCH.live].join() + ":" + MATCH.ver);
    } catch (x) { out.push("ERR " + x.message); } finally { $("q").value = ""; await searchMatch(); api = a0; }
    return out.join(); })()`, "search asked again");
  if (again !== "2,false,1,true,2,1,0,1,fresh:v4") errors.push("the search: exact over text, asked again on a new answer (#842): " + again);
  // M-0d (#626): a list's pull request with a task key in its title is a pull request: "Open the PR", and the task
  // as a related link; no row picks its open word itself
  const objs = await ev(`(() => {
    const k0 = CFG; CFG = {...k0, key_routes: {ABC: "https://issues.example.org"}};
    try {
      const pr = ibFeed("lists", {id: "g:bb:1", rid: "bb:1", kind: "list", type: "pr", refs: [{type: "issue", key: "ABC-12"}], key: "gen#9",
        title: "ABC-12 Clean the work dir", url: "https://bb.example/pr/9", src: "bitbucket", sessions: []});
      const issue = ibFeed("lists", {id: "g:j:1", rid: "j:1", kind: "jira", type: "issue", refs: [], key: "ABC-13", title: "t", url: "https://issues.example.org/browse/ABC-13", src: "jira", sessions: []});
      const chat = ibFeed("teams", {id: "c1", kind: "teams", type: "chat", src: "teams", key: "Ann", title: "hi", url: "https://teams.example/c1", sessions: []});
      return [t(pr.m.open) === t("rsOpenPr"), pr.m.links.length === 1 && pr.m.links[0][0] === t("rsOpenTask", "ABC-12") && pr.m.links[0][1].includes("ABC-12"),
        t(issue.m.open) === t("rsOpenIssue"), issue.m.links.length === 0, t(chat.m.open) === t("rsOpenTeams")].join();
    } finally { CFG = k0; }
  })()`, "object types");
  if (objs !== "true,true,true,true,true") errors.push("an object is what the model says (M-0d, #626): " + objs);
  // CFG-2 (#350): one "Set up with Claude" per tab; on Where to work it gives Claude the workspace setting as context
  const oneCc = await ev(`(async () => {
    const keep = ccLaunch, got = []; ccLaunch = (text, ctx) => { got.push(ctx); return Promise.resolve(); };
    try {
      await openSettings("workspace");
      const n = $("sBody").querySelectorAll(".cc-btn").length, easy = $("sBody").querySelectorAll(".cc-easy").length;
      $("sBody").querySelector(".s-title .cc-btn").click();
      $("sBody").querySelector(".cc-box textarea").value = "x"; $("sBody").querySelector(".cc-box .primary").click();
      return [n, easy, /setting workspace; now:/.test(got[0] || "")].join();  // the field, its value: not just the tab
    } finally { ccLaunch = keep; $("dSettings").open && $("dSettings").close(); } })()`, "one cc button");
  if (oneCc !== "1,1,true") errors.push("one Set up with Claude per tab, with the field's context (CFG-2, #350): " + oneCc);
  // SRC-13 (#469): Settings → Lists names the sources from the server's registry: a list's subtitle, what the query
  // writer fills (not a source the list reads otherwise, a Linear view), and the labels of what it wrote
  const lsrc = await ev(`(async () => {
    const keep = api, sent = [];
    try {
      await openSettings("lists");
      const names = LSOURCES.map(s => s.name).join();
      const obj = {title: "x", match: {linear_view: "v1", bitbucket: "role=AUTHOR", jira: " "}};
      const sub = listSourcesOf(obj).map(s => s.label).join(" · ");
      api = async (p, b) => { sent.push(b); return p === "/api/lists/write" ? {id: "j", state: "done", cost: 0,
        result: {queries: {bitbucket: "role=REVIEWER"}, why: {}, found: {bitbucket: {count: 2}}}} : {}; };
      const w = fieldEl({type: "querywriter", key: "about"}, obj);
      w.querySelector("textarea").value = "my pull requests";
      [...w.querySelectorAll("button")].find(b => b.textContent === t("qwWrite").slice(1)).click();  // #529: its ✦ is drawn
      await new Promise(r => setTimeout(r, 100));
      const again = fieldEl({type: "querywriter", key: "about"}, obj).querySelector(".qw-line b");
      return [names, sub, (sent[0] || {}).fill.join(), again && again.textContent].join(" | ");
    } finally { api = keep; $("dSettings").open && $("dSettings").close(); } })()`, "list sources");
  if (lsrc !== "jira,github,slack,linear,gitlab,bitbucket | Linear · Bitbucket | github | Bitbucket"  /* CFG-30: only connected ones (here GitHub), none read otherwise */)
    errors.push("the list sources from the registry (SRC-13): " + lsrc);
  // SRC-14 (#470): the ready-made choices offer the board's own "My pull requests" first, added whole (queries, rules, pills)
  const preset = await ev(`(async () => {
    const keep = api, list = [], p = {title: "My pull requests", preset: "prs", match: {bitbucket: "role=AUTHOR", github: "is:pr"},
      rules: [{verdict: "^pr_ready$", to: "pr_ready"}]};
    try {
      await openSettings("lists");
      api = async path => path === "/api/lists/choices" ? {items: [], errors: [], presets: [p]} : {};
      const host = el("div"); document.body.append(host);
      await readyPanel(list, () => { const pnl = READY.get(list); if (pnl) host.replaceChildren(pnl); });
      const grp = host.querySelector(".rd-grp"), box = grp && grp.querySelector("input");
      const said = grp ? [grp.querySelector(".rd-src").textContent, grp.querySelector(".rd-detail").textContent].join(" / ") : "none";
      box.checked = true; box.onchange();
      [...host.querySelectorAll("button")].find(b => b.textContent === t("rdAdd", 1)).click();
      host.remove();
      return [said === t("rdBoard") + " / Bitbucket · GitHub" || said, list.length === 1 && list[0].preset === "prs" && list[0].rules.length === 1 && list[0] !== p].join(" | ");
    } finally { api = keep; $("dSettings").open && $("dSettings").close(); } })()`, "ready-made list");
  if (preset !== "true | true") errors.push("the ready-made My pull requests (SRC-14): " + preset);
  // CFG-30 (#478): a list's sources as chips: the connected ones, and one not connected that still has a query (marked, kept);
  // each chosen one shows one query field, its refinements folded; a chip adds a source, and takes it away with its query
  const chips = await ev(`(() => {
    const keep = LSOURCES;
    try {
      LSOURCES = [{name: "jira", label: "Jira", asks: ["jira"], connected: true}, {name: "github", label: "GitHub", asks: ["github", "github_project"], connected: true},
        {name: "slack", label: "Slack", asks: ["slack"], connected: false}, {name: "linear", label: "Linear", asks: ["linear"], connected: false}];
      const f = SCHEMA.find(x => x.tab === "lists").fields.find(x => x.key === "lists").item.find(x => x.type === "lsources");
      const obj = {title: "L", match: {github: "is:pr", github_project: "acme/7", slack: "oom"}};
      const w = fieldEl(f, obj);
      const names = () => [...w.querySelectorAll(".ls-chip")].map(c => c.textContent + (c.classList.contains("on") ? "+" : "") + (c.classList.contains("off") ? "!" : "")).join(",");
      const blocks = () => [...w.querySelectorAll(".ls-src")].map(b => b.dataset.src + ":" + b.querySelectorAll(":scope > .sform > .sfield").length + (b.querySelector(".ls-more") ? "r" : "") + (b.querySelector(".ls-warn") ? "!" : "")).join(",");
      const a = [names(), blocks()];
      w.querySelector('.ls-chip[data-src="jira"]').click();
      a.push(blocks());
      w.querySelector('.ls-chip[data-src="github"]').click();
      a.push(blocks(), JSON.stringify(obj.match));
      return a.join(" | ");
    } finally { LSOURCES = keep; } })()`, "list sources as chips");
  const wantChips = 'Jira,GitHub+,Slack+! | github:1r,slack:1! | jira:1r,github:1r,slack:1! | jira:1r,slack:1! | {"slack":"oom"}';
  if (chips !== wantChips) errors.push("a list's sources as chips (#478): " + chips);
  // CFG-30: one button writes the queries: of the chosen chips (none chosen: every connected source), replacing what is
  // there; what it replaced comes back in one click
  const writer = await ev(`(async () => {
    const keepS = LSOURCES, keepA = api, keepD = drawSettings, asked = [];
    try {
      LSOURCES = [{name: "jira", label: "Jira", asks: ["jira"], connected: true}, {name: "github", label: "GitHub", asks: ["github", "github_project"], connected: true},
        {name: "bitbucket", label: "Bitbucket", asks: ["bitbucket"], connected: true}, {name: "slack", label: "Slack", asks: ["slack"], connected: false}];
      api = async (path, body) => { if (path === "/api/lists/write") asked.push(body.fill.join("+"));
        return {state: "done", cost: 0.05, result: {queries: Object.fromEntries(body.fill.map(k => [k, "new " + k])), why: {}, found: {}}}; };
      drawSettings = () => {};
      const f = SCHEMA.find(x => x.tab === "lists").fields.find(x => x.key === "lists").item.find(x => x.type === "querywriter");
      const obj = {title: "L", about: "my PRs", match: {github: "old"}};
      LS_ON.set(obj, new Set(["bitbucket"]));
      let w = fieldEl(f, obj);
      const buttons = w.querySelectorAll(".qw-btns button").length;
      w.querySelector(".qw-btns button").click(); await new Promise(r => setTimeout(r, 50));
      const wrote = JSON.stringify(obj.match);
      w = fieldEl(f, obj); const undo = w.querySelector(".qw-undo"); if (undo) undo.click();
      const back = JSON.stringify(obj.match);
      const none = {title: "M", about: "x", match: {}}; fieldEl(f, none).querySelector(".qw-btns button").click(); await new Promise(r => setTimeout(r, 50));
      return [buttons, asked.join(","), wrote, back].join(" | ");
    } finally { LSOURCES = keepS; api = keepA; drawSettings = keepD; } })()`, "query writer");
  const wantW = '1 | github+bitbucket,jira+github+bitbucket | {"github":"new github","bitbucket":"new bitbucket"} | {"github":"old"}';
  if (writer !== wantW) errors.push("one button writes the queries (CFG-30): " + writer);
  const tabs = await ev("openSettings().then(() => SCHEMA.map(x => x.tab))", "open settings") || [];
  if (tabs.length < 5) errors.push("settings tabs: " + JSON.stringify(tabs));
  for (const tab of tabs) { await ev(`STAB = ${JSON.stringify(tab)}; drawSettings()`, "settings tab " + tab); await sleep(150); }
  // CFG-29 (#286): the tabs in their order; General has no theme previews, Appearance has them and the colors; Helper
  // has the helper, its checks and the usage; the agents' tab names each agent
  const layout = await ev(`(() => { const of = tb => { STAB = tb; drawSettings(); const b = document.getElementById("sBody");
      return {tp: b.querySelectorAll(".tp").length, dots: b.querySelectorAll(".sx-dot").length, usage: !!b.querySelector(".usage"),
        h: [...b.querySelectorAll("h4.s-h")].map(x => x.textContent + (x.querySelector(".cc-mini svg.gi") ? "✦" : "")), prompt: !!b.querySelector(".sx-prompt"), where: !!b.querySelector(".sx-where"), cols: [...b.querySelectorAll(".sx-where th")].map(x => x.textContent).filter(Boolean).join("+"),
        heads: [...b.querySelectorAll("h4.s-h")].length, empty: [...b.querySelectorAll(".sfield > label")].filter(x => !x.textContent.trim()).length}; };
    const g = of("general"), a = of("appearance"), s = of("sessions"), h = of("helper"), r = of("radar"), k = of("picker");
    return [SGROUPS.map(x => x[1].join(",")).join(" | "), g.tp === 0, a.tp > 0 && a.dots > 0 && !a.where, h.usage && !r.usage,
      s.h.join(",") + (!s.prompt && s.where && !s.dots ? "" : " parts?"), k.prompt && !document.querySelector("#sBody .sx-ex"), s.cols, s.empty].join(" ; "); })()`, "settings layout");
  // #297: each agent a block (its name, then the agent for new work); the task's first message in Tasks, its example on a click
  const wantLayout = "general,appearance,sources,sessions,workspace | radar,helper,mail,picker,calendar,lists,prs ; true ; true ; true ; " +
    // #438: the agent for new work first, then the agents' table
    await ev(`[t("fAgent") + " ✦", t("sxAgents")].join(",")`, "agent heads") + " ; true ; " +
    // AG-1, AG-6 (#299, #438): one table, a column per agent, Codex's too while it is off; no empty label line (#297)
    await ev(`Object.keys(SINFO.agents || {claude: 1}).map(n => t("agName_" + n)).join("+")`, "where columns") + " ; 0";
  if (layout !== wantLayout) errors.push("settings layout (CFG-29): " + layout);
  // AG-9 (#438): the same rows for each agent: on the board, where, model, effort, permissions; Codex off greys its column
  const agRows = await ev(`(() => { const was = clone(SWORK.codex); setP(SWORK, "codex.on", false); STAB = "sessions"; drawSettings();
      const b = document.getElementById("sBody"), cols = b.querySelectorAll(".sx-where thead th").length - 1;
      const rows = [...b.querySelectorAll(".sx-where tr.sx-new")].map(r => r.querySelectorAll("td.sx-in").length === cols);
      const off = [...b.querySelectorAll(".sx-where tr.sx-new td.sx-in")].slice(-1)[0].querySelector("select,input").disabled;
      const first = b.querySelector(".sfield label, h4.s-h").textContent.startsWith(t("fAgent"));
      document.getElementById("sxCodexOn").click(); const on = getP(SWORK, "codex.on") === true;
      const lit = !document.querySelector("#sBody .sx-where tr.sx-new td.sx-in:last-child").classList.contains("off");
      // #445: Codex's model field is as wide as the list beside it, not a 16px box
      const ins = [...document.querySelectorAll("#sBody .sx-where tr.sx-new td.sx-in")].map(td => td.querySelector("select,input").getBoundingClientRect().width);
      const wide = ins.length === 6 && ins[1] >= ins[0] - 2 && ins[1] > 60 && Math.min(...ins) >= 180;  // #464: names fit
      const rowsMeet = [...document.querySelectorAll("#sBody .sx-where tbody tr")].every(r => { const c = [...r.children].map(x => Math.round(x.getBoundingClientRect().top)); return c.every(y => y === c[0]); });
      const cxm = document.querySelector("#sBody .sx-where tr.sx-new td.sx-in:last-child select");  // #445: a list, as Claude's
      const list = !!cxm && cxm.options[0].textContent === t("sxAsCodex");
      SWORK.codex = was; drawSettings(); return [cols, rows.length, rows.every(Boolean), off, first, on, lit, wide && list && rowsMeet].join(); })()`, "agent rows");
  if (agRows !== "2,3,true,true,true,true,true,true") errors.push("agents table (AG-1, #438, #445): " + agRows);
  // AG-9 (#444): Claude has its switch too; the last agent on cannot be turned off and says why; Claude off greys its
  // column and hides its Advanced; on again, all back; Codex off hides its Advanced too, on shows it (#491)
  const clOff = await ev(`(() => { const was = [clone(SWORK.codex), clone(SWORK.claude)]; setP(SWORK, "codex.on", false); delete SWORK.claude; STAB = "sessions"; drawSettings();
      const advOf = n => [...document.querySelectorAll("#sBody details.s-adv summary")].some(x => x.textContent === t("advancedOf", t("agName_" + n)));
      const cb = () => document.getElementById("sxOn_claude"), adv = () => advOf("claude");
      const last = cb().disabled && cb().closest("td").title === t("sxLastOn") && cb().checked && !advOf("codex");  // #491: Codex off, no Advanced of its
      document.getElementById("sxCodexOn").click(); const free = !cb().disabled && advOf("codex");
      cb().click(); const off = getP(SWORK, "claude.on") === false && !cb().checked, grey = document.querySelector("#sBody .sx-where tr.sx-new td.sx-in").classList.contains("off"), noAdv = !adv();
      const codexLast = document.getElementById("sxCodexOn").disabled;
      cb().click(); const back = getP(SWORK, "claude.on") === true && adv() && !document.querySelector("#sBody .sx-where tr.sx-new td.sx-in").classList.contains("off");
      SWORK.codex = was[0]; if (was[1] === undefined) delete SWORK.claude; else SWORK.claude = was[1]; drawSettings();
      return [last, free, off, grey, noAdv, codexLast, back].join(); })()`, "claude off");
  if (clOff !== "true,true,true,true,true,true,true") errors.push("Claude off and on (AG-9, #444): " + clOff);
  // AG-9 (#462): the model lists are the agents' own: names, "More models" apart; the efforts follow the model chosen
  const cat = await ev(`(() => { const was = [clone(SINFO.agents), clone(SWORK.new_session), clone(SWORK.codex)]; setP(SWORK, "codex.on", true); STAB = "sessions";
      SINFO.agents.claude.catalog = {models: [{value: "opus", name: "Opus 9", main: true, efforts: ["low", "max"], effort: null},
        {value: "old-1", name: "Old 1", main: false, efforts: [], effort: null}], efforts: ["low", "high"], effort: null};
      SINFO.agents.codex = {...(SINFO.agents.codex || {}), catalog: {models: [{value: "cx-a", name: "cx-a", main: true, efforts: ["low", "ultra"], effort: "low"}], efforts: ["low", "ultra"], effort: "low"}};
      const cells = () => [...document.querySelectorAll("#sBody .sx-where tr.sx-new")].map(r => [...r.querySelectorAll("td.sx-in select")]);
      const opts = s => [...s.options].map(o => o.textContent).join("/");
      drawSettings(); let [m, e] = cells();
      const out = [opts(m[0]), m[0].querySelector("optgroup") && m[0].querySelector("optgroup").label === t("sxMoreModels"), opts(e[0]), opts(e[1])];
      m[0].value = "opus"; m[0].onchange(); [m, e] = cells(); out.push(opts(e[0]));
      m[0].value = "old-1"; m[0].onchange(); [m, e] = cells(); out.push(e[0].disabled);
      SINFO.agents = was[0]; SWORK.new_session = was[1]; SWORK.codex = was[2]; drawSettings(); return out.join(" | "); })()`, "agent models");
  const wantCat = await ev(`[t("sxAsClaude") + "/Opus 9/Old 1", "true", t("sxAsClaude") + "/low/high", t("sxAsCodex") + " (low)/low/ultra", t("sxAsClaude") + "/low/max", "true"].join(" | ")`, "want models");
  if (cat !== wantCat) errors.push("agents' own models (AG-9, #462): " + cat);
  // CX-12 (#303): the setup going to Claude says why, under the agent for new work and in the button's tooltip
  const why = await ev(`(() => { const was = CFG.setup_why; CFG.setup_why = {agent: "codex", code: "no_plugin"}; STAB = "sessions"; drawSettings();
      const w = (document.querySelector("#sBody .shint.warn") || {}).textContent || "", tip = setupWhy(); CFG.setup_why = null; drawSettings();
      const none = (document.querySelector("#sBody .shint.warn") || {}).textContent || ""; CFG.setup_why = was;
      return [w === tip, w.includes(t("suWhy_no_plugin", "Codex")), none === ""].join(","); })()`, "setup why");
  if (why !== "true,true,true") errors.push("setup why (CX-12): " + why);
  // SRC-12 (#280): Sources has a row per source; unticking Codex makes a rule, ticking it back lifts it
  const tt = await ev(`(async () => { STAB = "sources"; drawSettings(); for (let i = 0; i < 100 && !document.querySelector("#sBody .tt-table tbody tr"); i++) await new Promise(r => setTimeout(r, 50));
      const row = document.querySelector("#sBody .tt-table tbody tr"); if (!row) return "no rows: " + (document.querySelector("#sBody .tt") || {}).textContent;
      const src = row.querySelector("b").textContent, codex = () => document.querySelector("#sBody .tt-table tbody tr").querySelectorAll("input[type=checkbox]")[1];
      codex().click(); const made = JSON.stringify(Object.values(SWORK.text_to || {}));
      codex().click(); const back = JSON.stringify(SWORK.text_to || null);
      return made + " ; " + back; })()`, "text_to table");
  if (tt !== '[{"agents":["claude"]}] ; null') errors.push("text_to table (SRC-12): " + tt);
  // PANE-1, PANE-5, PANE-6: Appearance restores visibility, order and sizes together.
  const reset = await ev(`(() => {
    STAB = "appearance"; drawSettings();
    setPanes(["sessions", "recaps", "archive"]);
    setLayout([["sessions"], ["radar","turn"], ["recaps","archive"]]);
    setSizes("mc.colw", {"radar+turn":410}); setSizes("mc.paneh",{radar:330});
    $("resetPanels").click();
    return panesOff().join() === defaultsOff.join() && JSON.stringify(getLayout()) === JSON.stringify(LAYOUT0) &&
      ["mc.layout","mc.colw","mc.paneh","mc.sideRestore"].every(k => !localStorage.getItem(k));
  })()`, "reset layout");
  if (reset !== true) errors.push("layout reset failed");
  await ev("document.getElementById('dSettings').close()", "close settings");
  // REC-9: check the visible feed and typography in every theme at both widths.
  for (const width of [390, 1400]) {
    await cmd("Emulation.setDeviceMetricsOverride", {width, height: 900, deviceScaleFactor: 1, mobile: false});
    const failed = await ev(`(() => {
      const now = Date.now()/1000, errors = [], prior = document.documentElement.dataset.theme;
      setPanes(["archive"]);
      renderRecaps([{sid:"ux",task:"Review the deployment workflow",done:"Integration tests passed on Linux and Windows. ".repeat(5),
        next:"Approve the release?",waits:"user",live:true,at:now-60}], [{entry:{id:"ux"},lane:"me"}]);
      // REC-3, REC-9: keep shared title, detail, time and toolbar styles across themes.
      const lang = LANG, refs = el("div", {style:"position:fixed;visibility:hidden"},
        el("strong",{class:"board-goal"}),el("span",{class:"tr-q"}),el("span",{class:"tr-t"}));
      // PANE-2: exercise the same ancestors as the live rows, including theme-specific button styles.
      refs.append(el("div",{class:"board-identity"},el("strong"),el("span",{class:"board-context"})),
        el("span",{class:"board-detail"}),el("span",{class:"tr-n"}),
        el("div",{class:"rs-l1"},el("a",{class:"pk-key"}),el("span",{class:"rs-title"}),el("span",{class:"ib-age"})),
        el("button",{class:"archive-result"},el("strong"),el("span"),el("span",{class:"archive-excerpt"})));
      document.body.append(refs);
      const sameText = (a,b,props) => props.every(k => getComputedStyle(a)[k] === getComputedStyle(b)[k]);
      for (const th of THEMES) for (const language of ["en", "ru", "id", "el"]) {
        LANG = language; applyStatic(); applyTheme(th);
        for (const [id,node] of panels) {
          const btn = $("panel-" + id);
          if (!btn.title.startsWith(panelLabel(id)) || !btn.offsetWidth || btn.getBoundingClientRect().right > innerWidth ||
              btn.getAttribute("aria-pressed") !== String(!node.hidden) || btn.getAttribute("aria-controls") !== node.id) errors.push([th, language, id]);
        }
        const box = $("rcPane"), r = box.getBoundingClientRect(), d = box.querySelector(".rcDone"), css = getComputedStyle(d);
        const role = (selector, size, weight) => {
          for (const n of refs.querySelectorAll(selector)) {
            const style = getComputedStyle(n);
            if (style.fontSize !== size || style.fontWeight !== weight || style.fontFamily !== getComputedStyle(document.body).fontFamily)
              errors.push([th, language, n.className || n.parentNode.className, style.fontSize, style.fontWeight, style.fontFamily]);
          }
        };
        role("strong, .tr-n, .pk-key", "14px", "600");
        role(".rs-title", "14px", "400");
        role(".tr-q, .board-detail, .archive-excerpt", "13px", "400");
        role(".tr-t, .board-context, .ib-age, .archive-result > span:first-of-type", "12px", "400");
        if (!sameText(refs.children[0], box.querySelector(".rc-name"), ["fontSize","fontWeight","fontFamily"]) ||
            !sameText(refs.children[1], d, ["fontSize","color","fontWeight"]) ||
            !sameText(refs.children[2], box.querySelector(".rc-age"), ["fontSize","color"]) ||
            box.querySelector(".chev").getBoundingClientRect().right > box.querySelector(".rc-name").getBoundingClientRect().left ||
            getComputedStyle(box.querySelector(".rcscroll")).borderTopWidth === "0px" ||
            !$("panel-recaps").getAttribute("aria-label") || !$("panel-recaps").querySelector("svg").getClientRects().length ||
            Math.abs($("panel-recaps").offsetWidth - $("bCheck").offsetWidth) > 1 ||
            !r.width || r.right > innerWidth || r.left < 0 ||
            box.scrollWidth > box.clientWidth + 1 || $("lRecaps").scrollWidth > $("lRecaps").clientWidth + 1 ||
            Math.round(d.offsetHeight / parseFloat(css.lineHeight)) !== 2 || !box.querySelector(".rc-ask") ||
            $("panel-recaps").getBoundingClientRect().right > innerWidth)
          errors.push([th, language, r.width, box.scrollWidth, d.offsetHeight, css.lineHeight]);
      }
      // PANE-14: all panels coexist in the grid, with the same controls on every theme.
      setPanes([]);
      if (innerWidth > 1000 && Math.abs(paneNode("archive").offsetHeight - paneNode("recaps").offsetHeight) > 2)
        errors.push(["unequal default heights", paneNode("archive").offsetHeight, paneNode("recaps").offsetHeight]);
      for (const th of THEMES) {
        applyTheme(th);
        for (const id of PANES) {
          const node = paneNode(id), r = node.getBoundingClientRect();
          if (!r.width || r.left < 0 || r.right > innerWidth + 1 || !node.closest("main"))
            errors.push([th, id, r.width, r.right]);
        }
      }
      setPanes(defaultsOff);
      refs.remove(); LANG = lang; applyStatic(); applyTheme(prior || "system"); renderRecaps([],[]); return errors;
    })()`, "Recaps theme geometry");
    if (failed?.length) errors.push("Recaps themes at " + width + ": " + JSON.stringify(failed));
  }
  // #447: a meeting's title on the day's strip has the strip's size and fits its block, in every theme
  const spill = [];
  for (const th of await ev("THEMES", "themes") || []) {
    await ev(`applyTheme(${JSON.stringify(th)})`, "theme " + th); await sleep(100);
    const r = await ev(`(() => { const bar = document.createElement("div"); bar.className = "dbar"; document.body.append(bar);
        const b = document.createElement("button"); b.className = "dev"; b.style.left = "0"; b.style.width = "120px"; b.textContent = "Гречес Absence: Mikhail"; bar.append(b);
        const fs = parseFloat(getComputedStyle(b).fontSize), fits = b.scrollHeight <= b.clientHeight + 1; bar.remove(); return fs + "," + fits; })()`, "strip " + th);
    if (r !== "11,true") spill.push(th + ":" + r);
  }
  if (spill.length) errors.push("day strip text (#447): " + spill.join(" "));
  await ev('applyTheme("aurora")', "Aurora");
  const earth = await ev(`new Promise(resolve => {
    const horizon = getComputedStyle(document.body, "::after").backgroundImage;
    const image = new Image();
    image.onload = () => resolve(image.naturalWidth > 0 && horizon.includes("/images/aurora-earth.jpg"));
    image.onerror = () => resolve(false);
    image.src = "/images/aurora-earth.jpg";
  })`, "Aurora's horizon");
  if (!earth) errors.push("Aurora's horizon did not load");
  const starMotion = `[getComputedStyle(document.body, "::before"), getComputedStyle($("auroraNearStars"))]
    .map(style => style.animationName).join(",")`;
  await cmd("Emulation.setEmulatedMedia", {features: [{name: "prefers-reduced-motion", value: "no-preference"}]});
  if (await ev(starMotion, "Aurora's drift") !== "orbit-distant-drift,orbit-near-drift")
    errors.push("Aurora did not start both layers of stars");
  await cmd("Emulation.setEmulatedMedia", {features: [{name: "prefers-reduced-motion", value: "reduce"}]});
  if (await ev(starMotion, "Aurora with reduced motion") !== "none,none")
    errors.push("Aurora's stars moved with reduced motion");
  await cmd("Emulation.setEmulatedMedia", {features: []});
  // PANE-3, TURN-19 (#541): a question in Your turn is at most two lines (with …); clipped text fades by a
  // mask in every theme, so no band of another colour lies over it
  const looks = await ev(`(() => {
    const out = [], q = el("div", {class: "tr-row tr-obj"}, el("span", {class: "tr-q", text: "x ".repeat(400)})), t = el("div", {class: "text clipped", text: "y"});
    $("lTurn") ? $("lTurn").append(q) : document.body.append(q); document.body.append(t);
    for (const th of THEMES) { applyTheme(th); const qs = getComputedStyle(q.firstChild), ts = getComputedStyle(t);
      if (qs.webkitLineClamp !== "2" || q.firstChild.clientHeight > 46 || q.firstChild.clientHeight < 26) out.push(th + ":turn " + q.firstChild.clientHeight);
      if (!/gradient/.test(ts.maskImage || ts.webkitMaskImage || "")) out.push(th + ":mask"); }
    q.remove(); t.remove(); applyTheme("aurora"); return out.join() || "ok"; })()`, "one line, fade");
  if (looks !== "ok") errors.push("Your turn two lines / clipped fade: " + looks);
  await ev("openPicker(); document.getElementById('dJira').close()", "task picker");
  // the picker: a blank session is its first row (an empty filter's Enter takes it), no refresh and no Cancel buttons, a
  // close × in its head, a group with nothing in it left out
  const pick = await ev(`(() => {
    const t0 = TASKS;
    TASKS = {groups: [{title: "Mine", issues: [{key: "ABC-1", summary: "One", status: "Open", category: "new", url: "#", sessions: [], mentions: []}]},
                      {title: "Empty", issues: []}], errors: []};
    $("dJira").showModal(); showList(true); renderTasks();
    const first = document.querySelector("#jList > :first-child").classList.contains("pk-blank");
    const groups = [...document.querySelectorAll("#jList .pk-gh")].map(g => g.firstChild.textContent).join();
    $("jKey").value = ""; $("jKey").dispatchEvent(new KeyboardEvent("keydown", {key: "Enter"}));
    const blank = $("dNew").open ? 1 : 0; if ($("dNew").open) $("dNew").close();
    const out = [first, groups, blank, !document.getElementById("jBlank") && !document.getElementById("jReload"), !!document.querySelector("#dJira .pk-x"),
      ![...document.querySelectorAll("#dJira .row button")].some(b => b.textContent === t("cancel"))].join();
    if ($("dJira").open) $("dJira").close(); TASKS = t0; return out; })()`, "task picker look");
  if (pick !== "true,Mine,1,true,true,true") errors.push("task picker (no refresh, no Cancel, blank row first): " + pick);
  // #584: a task with sessions and mentions gets its row and its ⋯ menu (the row threw: the task hid the page's t)
  const pickSes = await ev(`(() => {
    const t0 = TASKS, ses = {sid: "s1", name: "Fix one", live: true, color: "blue"}, old = {sid: "s2", name: "Before", live: false}, men = {sid: "s3", name: "Talks of it", live: true};
    TASKS = {groups: [{title: "Mine", issues: [{key: "ABC-2", summary: "Two", status: "Open", category: "new", url: "#", sessions: [ses, old], mentions: [men], n_mentions: 3}]}], errors: []};
    try {
      $("dJira").showModal(); showList(true); renderTasks();
      const row = [...document.querySelectorAll("#jList .pk-row")].find(r => r.querySelector(".pk-key")?.textContent === "ABC-2");
      const items = row ? [...row.querySelectorAll(".pk-menu button")].map(b => b.textContent) : [];
      return [!!row, row?.querySelector(".pk-ses")?.textContent.includes("Fix one"), row?.querySelector(".pk-more summary")?.title === t("cardMenuTip"),
        items.length === 3 && items[0] === t("newSessionItem") && items[2].includes(t("mentions")),
        row?.querySelector(".pk-menu .meta")?.textContent === t("mentionedMore", 2)].join();
    } catch (x) { return "ERR " + x.message; } finally { if ($("dJira").open) $("dJira").close(); TASKS = t0; } })()`, "task picker sessions");
  if (pickSes !== "true,true,true,true,true") errors.push("task picker: a task with sessions (#584): " + pickSes);
  // PANE-14: boot the real shell with an extra panel and a layout saved before panel registration.
  const extension = await ev(`(async () => {
    const fixture = '<section class="pane" data-panel="time" data-icon="clock" data-label="sessions">' +
      '<div class="ibhead"><h2>Time</h2></div><div class="ibscroll">Timer</div></section>';
    const html = (await (await fetch("/")).text()).replace("</aside>", fixture + "</aside>");
    const boot = async () => {
      const frame = el("iframe", {style:"width:1400px;height:850px;position:fixed;left:-2000px"});
      const ready = new Promise(resolve => frame.onload = resolve);
      frame.srcdoc = html; document.body.append(frame); await ready;
      return frame;
    };
    localStorage.removeItem("mc.panelIds"); localStorage.removeItem("mc.drawer");
    localStorage.setItem("mc.panes", JSON.stringify(["recaps"])); localStorage.setItem("mc.rcDrawer", "1");
    localStorage.setItem("mc.layout", JSON.stringify([["radar","turn"],["sessions"],["recaps"]]));
    localStorage.setItem("mc.colw", JSON.stringify({recaps:345}));
    let f = await boot(), doc = f.contentDocument;
    const time = () => doc.getElementById("pane-time"), toggle = () => doc.getElementById("panel-time").click();
    const ok = [time().hidden, doc.getElementById("pane-archive").hidden, !doc.getElementById("rcPane").hidden,
      doc.querySelector("aside .pane").dataset.panel === "radar"];
    toggle(); ok.push(!time().hidden);
    ok.push(!!time().closest("aside"), time().closest("aside").offsetWidth === 345);
    f.remove(); f = await boot(); doc = f.contentDocument;
    ok.push(!time().hidden, doc.getElementById("pane-archive").hidden);
    toggle(); ok.push(time().hidden);
    f.remove(); return ok.join();
  })()`, "register an extra panel");
  if (extension !== Array(10).fill(true).join()) errors.push("panel registration (PANE-14): " + extension);
  // SUM-2, SUM-3, SUM-5 (#561): the header's button opens the Summary on the server's answer (no prompts here: empty);
  // a week of data draws one strip per day, seven task rows and a fold; a row puts its task in focus and closes
  const summ = await ev(`(async () => {
    const out = [];
    // #762: it waits for the page's end state, not for a class the loading page may share, nor for a fixed time
    $("bSummary").click(); for (let i = 0; i < 100 && $("sumPage").dataset.state !== "empty"; i++) await new Promise(r => setTimeout(r, 100));
    out.push($("dSummary").open, document.querySelector("#sumPage .sum-empty").textContent === t("sumEmpty"),
      SUM.mode === "day" && document.querySelector("#sumPage .sum-seg button.on")?.textContent === t("sumDay"));  // SUM-5 (#634): on today
    const a0 = api, f0 = mapSetFocus; let focus = null;
    const bk = () => Array.from({length: 144}, (_, j) => [j > 60 && j < 70 ? 1.5 : 0, j > 70 && j < 80 ? 1 : 0, j > 60 && j < 66 ? 1 : 0]);
    const day = i => i === 6 ? null : {start: i, agent: 3600 * (i + 1), you: 1800, wait: 600, resp: 90, parallel: 1.2, peak: 2, w0: 36000, w1: 50000, alone: 1800, in_day: 3000, waited: 300, busy: 3000, buckets: bk()};
    const row = (k, i) => ({key: k, agent: 7200 - i * 600, wait: 300, n: 1, live: i === 0, done: "Did " + k, task: null, ses: {id: "s" + i, title: (k || "Chat") + " work"}});
    // SUM-2 (#863): the period's numbers are the server's: the answer carries them (here the fixture's own sums)
    const tot = ds => { const s = k => ds.filter(Boolean).reduce((a, d) => a + (d[k] || 0), 0);
      return {agent: s("agent"), you: s("you"), wait: s("wait"), alone: s("alone"), waited: s("waited"), process: 0, others: 0,
        lever: s("you") ? s("agent") / s("you") : null, parallel: s("busy") ? s("agent") / s("busy") : 0, share: s("wait") / (s("in_day") + s("wait")),
        peak: 2, going: 0, going_peak: 0, resp: 90, longest: {sec: 5400, key: "ABC-1"}, worst: {day: 0, from: 71, to: 80}}; };
    const withTot = x => Object.assign(x, {total: tot(x.days)});
    // SUM-6 (#568): the week before asks for days only; its leverage was higher, so the lever's line is red
    api = async p => withTot(p.includes("t=0") ? {days: [0, 1, 2, 3, 4, 5, 6].map(i => i === 6 ? null : Object.assign(day(i), {you: 600}))} : ({days: [0, 1, 2, 3, 4, 5, 6].map(day), tasks: ["ABC-1", "ABC-2", null, "ABC-4", "ABC-5", "ABC-6", "ABC-7", "ABC-8", "ABC-9"].map(row), worked: 8, prs: 3}));  // SUM-7: the server counts the tasks worked on
    mapSetFocus = k => { focus = k; };
    await openSummary("week", new Date());
    const rows = document.querySelectorAll("#sumPage .sum-task");
    out.push(document.querySelectorAll("#sumPage .sum-row").length === 6, rows.length === 7, !!document.querySelector("#sumPage .sum-more"),
      rows[0].querySelector(".sum-tn").textContent === "work", rows[2].querySelector(".sum-key").textContent === t("sumNoTask"),
      document.querySelectorAll("#sumPage .sum-fig").length === 4 && document.querySelectorAll("#sumPage .sum-fig")[2].textContent.includes(t("sumAlone")),
      document.querySelectorAll("#sumPage .sum-cmp").length === 4 && document.querySelector("#sumPage .sum-cmp").classList.contains("down"),
      document.querySelector("#sumPage .sum-fig .sum-out").textContent === t("sumOut", 8, 3),
      // SUM-8 (#863): the longest wait I ended, with its task, under the waits for me
      [...document.querySelectorAll("#sumPage .sum-fig")][3].textContent.includes(t("sumLongest", "ABC-1", "1.5 h")),
      // #571: the Day/Week switch is one frame in every theme: its own border, none on the buttons inside
      (() => { const th0 = document.documentElement.dataset.theme, bad = [];
        for (const th of THEMES) { document.documentElement.dataset.theme = th;
          const seg = document.querySelector("#sumPage .sum-seg"), bs = [...seg.querySelectorAll("button")];
          if (parseFloat(getComputedStyle(seg).borderTopWidth) <= 0 || bs.some(b => parseFloat(getComputedStyle(b).borderTopWidth) > 0)) bad.push(th); }
        document.documentElement.dataset.theme = th0; if (bad.length) console.log("double frame: " + bad); return !bad.length; })());
    rows[2].click(); out.push(focus === "s:s2", !$("dSummary").open);
    await openSummary("day", new Date()); out.push(document.querySelectorAll("#sumPage .sum-chart.big .sum-row").length === 1);
    document.querySelector("#sumPage .sum-seg button:not(.on)").click(); await new Promise(r => setTimeout(r, 50));
    out.push(SUM.mode === "week");
    $("dSummary").close(); api = a0; mapSetFocus = f0;
    return out.join();
  })()`, "the Summary");
  if (summ !== Array(17).fill(true).join()) errors.push("the Summary (SUM-2, SUM-3, SUM-5, SUM-6, SUM-7): " + summ);
  // SUM-5a (#762): while it loads, the page keeps its shape: the first time its outline (no word on an empty page);
  // a period switch keeps the earlier page, dimmed; an older answer that comes last never paints over the newer one
  const sumLoad = await ev(`(async () => {
    const out = [], a0 = api, later = [], wait = ms => new Promise(r => setTimeout(r, ms));
    const bk = () => Array.from({length: 144}, () => [0, 0, 0]);
    const day = n => ({start: 0, agent: n, you: 60, wait: 0, resp: null, peak: 1, alone: 0, in_day: 60, waited: 0, busy: n, buckets: bk()});
    const answer = n => ({days: Array.from({length: n}, () => day(3600 * n)), tasks: [],
      total: {agent: 3600 * n * n, you: 60 * n, wait: 0, alone: 0, waited: 0, process: 0, others: 0, lever: 60, parallel: 1, share: 0, peak: 1, going: 0, going_peak: 0, resp: null, longest: null, worst: null}});
    try {
      api = (p, ...x) => !String(p).startsWith("/api/summary") ? a0(p, ...x)
        : new Promise(r => later.push(() => r(p.includes("t=0") ? null : answer(p.split("b=")[1].split("&")[0].split(",").length - 1))));
      $("sumPage").replaceChildren(); delete $("sumPage").dataset.state;
      const first = openSummary("week", new Date()); await wait(20);
      const skel = document.querySelector("#sumPage .sum-skel");
      out.push($("sumPage").dataset.state === "loading", $("sumPage").getAttribute("aria-busy") === "true", !!skel,
        skel?.querySelectorAll(".sum-fig").length === 4, skel?.querySelectorAll(".sum-row").length === 7,
        !document.querySelector("#sumPage .sum-empty"), !$("sumPage").textContent.includes(t("loading")));
      later.splice(0).forEach(f => f()); await first;
      out.push($("sumPage").dataset.state === "ready", $("sumPage").getAttribute("aria-busy") === "false", !document.querySelector("#sumPage .sum-skel"));
      // SUM-2 (#785): the lede is one sentence worded whole (a template of the language), then the wait, never pieces glued
      const lt = document.querySelector("#sumPage .sum-lede").textContent;
      out.push(lt.startsWith(t("sumLede", "§").split("§")[0]) && lt.includes("(×") && lt.endsWith(".") && !/\{\d\}/.test(lt) &&
        lt.split(". ").length === (lt.includes(" " + t("sumLedeWait", "§").split("§")[0]) ? 2 : 1));
      // the switch: Day asked first and answers last; Week asked after it answers first
      const lede = document.querySelector("#sumPage .sum-lede");
      const d = openSummary("day", new Date()); await wait(20);
      out.push($("sumPage").dataset.state === "loading", document.querySelector("#sumPage .sum-lede") === lede, !document.querySelector("#sumPage .sum-skel"));
      const dayAnswers = later.splice(0);
      const w = openSummary("week", new Date()); await wait(20);
      later.splice(0).forEach(f => f()); await w;
      dayAnswers.forEach(f => f()); await d; await wait(20);
      out.push(SUM.mode === "week", SUM.data.days.length === 7, document.querySelectorAll("#sumPage .sum-chart .sum-row").length === 7,
        !document.querySelector("#sumPage .sum-chart.big"));
    } catch (x) { out.push("ERR " + x.message); } finally { api = a0; $("dSummary").close(); }
    return out.join();
  })()`, "the Summary loading");
  if (sumLoad !== Array(18).fill(true).join()) errors.push("the Summary loading (SUM-5a, #762, SUM-2 #785): " + sumLoad);
  // #834: on the day the clocks change (Berlin, 29 March 2026: 23 hours) a slot is the local clock's: the server's 06:00
  // slot is said as 06:00, not as the time that many seconds after midnight (07:00)
  await cmd("Emulation.setTimezoneOverride", {timezoneId: "Europe/Berlin"});
  const dst = await ev(`(async () => {
    const a0 = api;
    try {
      const day = new Date(2026, 2, 29), start = day.getTime() / 1000;
      const buckets = Array.from({length: 144}, (_, j) => [j >= 30 && j < 60 ? 1 : 0, j >= 36 && j < 48 ? 1 : 0, j === 36 ? 1 : 0]);
      api = async () => ({days: [{start, end: start + 23 * 3600, agent: 18000, you: 600, wait: 7200, alone: 0, in_day: 3600, waited: 7200,
                                   busy: 18000, resp: null, parallel: 1, peak: 1, w0: start + 6 * 3600, w1: start + 12 * 3600, buckets}], tasks: [],
                           total: {agent: 18000, you: 600, wait: 7200, alone: 0, waited: 7200, process: 0, others: 0, lever: 30, parallel: 1, share: 0.67,
                                   peak: 1, going: 0, going_peak: 0, resp: null, longest: null, worst: {day: 0, from: 36, to: 48}}});
      await openSummary("day", day);
      return document.querySelector("#sumPage .sum-lede").textContent.includes("06:00–08:00");
    } catch (x) { return "ERR " + x.message; } finally { api = a0; $("dSummary").close(); }
  })()`, "the Summary on a day the clocks change");
  await cmd("Emulation.setTimezoneOverride", {timezoneId: ""});
  if (dst !== true) errors.push("the Summary on a day the clocks change (#834): " + dst);
  // AG-10 (#766): a session its agent did not answer about is the last known state: dimmed, and its card says so,
  // folded (a Board row) and open alike
  const staleCard = await ev(`(() => {
    const s = {entry: {id: "st1"}, name: "Old", agent: "codex", lane: "busy", status_since: Date.now() / 1000 - 20, label: {code: "working"},
      tree: {roots: [], groups: {owned: [], mention: [], hidden: []}}, stale: true};
    const row = liveCard(s); OPEN.add("st1"); const card = liveCard(s); OPEN.delete("st1");
    const fresh = liveCard({...s, stale: false});
    return [row, card].map(c => c.classList.contains("stale") && c.title === t("staleTip", "Codex") && getComputedStyle(c).opacity !== "1")
      .concat(!fresh.classList.contains("stale")).join();
  })()`, "a stale card");
  if (staleCard !== "true,true,true") errors.push("a stale card (AG-10, #766): " + staleCard);
  // ARCH-19 (#745): the state's terminal in front reaches page.js (every view reads FRONT there); folding all cards
  // builds them anew (rebuild: the cards' cache dropped), not only draws the old ones again
  const layers = await ev(`(async () => {
    const sg = stateGet, base = LAST;
    try {
      stateGet = async () => ({...base, front: {sid: "front-probe"}});
      await refresh();
      const front = FRONT.sid;
      stateGet = sg; await refresh();
      NODES.set("probe-card", {sig: "old", node: document.createElement("div")});  // a card built before
      collapseAll(); await new Promise(r => setTimeout(r, 120));
      return JSON.stringify([front, NODES.has("probe-card")]);
    } finally { stateGet = sg; }
  })()`, "the page's state and the cards built anew");
  if (layers !== JSON.stringify(["front-probe", false])) errors.push("ARCH-19 (#745): the page's state / rebuild: " + layers);
  // ASG-23 (#772): the page says whether the clipboard took a hand-over's text: refused is not copied; Codex's text
  // waits in its app's input box (nothing to copy)
  const copyCheck = await ev(`(async () => {
    const a0 = api, c0 = Object.getOwnPropertyDescriptor(Navigator.prototype, "clipboard"), said = [], wrote = [];
    let refuse = true;
    try {
      Object.defineProperty(navigator, "clipboard", {configurable: true, value: {writeText: async x => { wrote.push(x); if (refuse) throw new Error("denied"); }}});
      api = async (p, b) => p === "/api/assignments/copied" ? (said.push(b), {ok: true}) : a0(p, b);
      await askInApp({result: "in_app", text: "Fix", agent: "claude", assignment: {id: "a1"}});
      refuse = false;
      await askInApp({result: "in_app", text: "Look", agent: "claude", assignment: {id: "a2"}});
      await askInApp({result: "in_app", text: "Go", agent: "codex", assignment: {id: "a3"}});
      await new Promise(r => setTimeout(r, 30));
      return JSON.stringify([said, wrote]);
    } finally { api = a0; delete navigator.clipboard; if (c0) Object.defineProperty(Navigator.prototype, "clipboard", c0); }
  })()`, "the clipboard's word");
  if (copyCheck !== JSON.stringify([[{id: "a1", ok: false}, {id: "a2", ok: true}, {id: "a3", ok: true}], ["Fix", "Look"]]))
    errors.push("the clipboard's word (ASG-23, #772): " + copyCheck);
  // PANE-19 (#587): narrow windows: Settings (the agents' table, the last tab in sight), Summary's head, the picker, Search
  for (const width of [390, 740]) {
    await cmd("Emulation.setDeviceMetricsOverride", {width, height: 800, deviceScaleFactor: 1, mobile: false});
    const issues = await ev(`(async () => {
      const bad = [], fits = e => e.scrollWidth <= e.clientWidth + 1, a0 = api;
      try {
        await openSettings("sessions");
        if (!fits($("sBody")) || !fits($("dSettings"))) bad.push("agents table " + [...$("sBody").querySelectorAll("*")].filter(e => e.getBoundingClientRect().right > $("sBody").getBoundingClientRect().right + 1).slice(0, 5).map(e => e.tagName + "." + e.className + ":" + Math.round(e.getBoundingClientRect().width)).join(" "));
        const last = $("sTabs").querySelector("button:last-child");
        last.click(); await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
        const cur = $("sTabs").querySelector(".stab.on"), r = cur.getBoundingClientRect(), nav = $("sTabs").getBoundingClientRect();
        if (r.right > nav.right + 1 || r.left < nav.left - 1) bad.push("current tab out of sight");
        if ($("sPath").scrollWidth > $("sPath").clientWidth + 1 && !$("sPath").title) bad.push("path cut with no title");
        $("dSettings").close();
        await openSummary("week", new Date());
        const box = cls => document.querySelector(cls)?.getBoundingClientRect();
        if (!fits($("dSummary")) || !box(".sum-close") || box(".sum-close").top >= box(".sum-h1").bottom) bad.push("summary head");
        $("dSummary").close();
        const t0 = TASKS;
        TASKS = {groups: [{title: "Mine", issues: [{key: "LONG-999999999", summary: "A long summary ".repeat(12), status: "In Progress for a long time", category: "indeterminate", url: "#",
          sessions: [{sid: "a1", name: "A session with a long name ".repeat(3), live: true}], mentions: []}]}], errors: []};
        $("dJira").showModal(); showList(true); renderTasks();
        const row = document.querySelector("#jList .pk-row:not(.pk-blank)");
        if (!row || !fits(row) || !fits($("jList")) || row.getBoundingClientRect().right > $("dJira").getBoundingClientRect().right + 1) bad.push("picker row");
        $("dJira").close(); TASKS = t0;
        if (innerWidth <= 640) {
          $("dFind").showModal(); findScope("all");
          const sc = $("findScopes"), btns = [...sc.querySelectorAll("button")];
          if (!fits(sc) || btns.some(b => b.getBoundingClientRect().right > sc.getBoundingClientRect().right + 1) || getComputedStyle(sc).display !== "grid") bad.push("search scopes");
          $("dFind").close();
        }
      } catch (x) { bad.push("ERR " + x.message); } finally { api = a0; }
      return bad;
    })()`, "narrow dialogs");
    if (issues?.length) errors.push("narrow screens at " + width + " (PANE-19, #587): " + issues);
  }
  await cmd("Emulation.setDeviceMetricsOverride", {width: 1400, height: 900, deviceScaleFactor: 1, mobile: false});
  await sleep(500);
  sock.close();
  console.log(`views, ${tabs.length} settings tabs, themes, the task picker: ${errors.length ? errors.length + " errors" : "no errors"}`);
  code = errors.length ? 1 : 0;
} catch (e) {
  errors.push(String(e && e.stack || e));
} finally {
  chromeRun.close(); server.kill();
  await sleep(300);
  if (errors.length) console.error(errors.join("\n") + "\n--- server ---\n" + serverLog.slice(-3000));
  try { rmSync(home, {recursive: true, force: true}); } catch (_) {}
  process.exit(code);
}
