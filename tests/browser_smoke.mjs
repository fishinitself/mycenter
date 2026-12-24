// The page in a real browser: the server in an empty home, the board loaded in headless Chrome, then every view,
// every Settings tab, every theme and the task picker. Any uncaught JS error or console error fails the run.
// Run: node tests/browser_smoke.mjs   (Node 22+; Chrome from $CHROME, else the usual install paths; no Chrome: skipped)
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
const home = mkdtempSync(join(tmpdir(), "mycenter-smoke-"));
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
    try { if ((await fetch(`http://127.0.0.1:${port}/api/version`)).ok) break; } catch (_) {}
    await sleep(100);
  }
  let ws;
  for (let i = 0; i < 300 && !ws; i++) {  // Chrome may take a while to start on a busy CI machine
    await sleep(100);
    try { ws = (await (await fetch(`http://127.0.0.1:${cdp}/json`)).json()).find(x => x.type === "page")?.webSocketDebuggerUrl; } catch (_) {}
  }
  if (!ws) throw new Error("Chrome did not start");
  const sock = new WebSocket(ws); await new Promise((r, j) => { sock.onopen = r; sock.onerror = j; });
  let id = 0; const pend = new Map();
  sock.onmessage = m => {
    const d = JSON.parse(m.data);
    if (pend.has(d.id)) { pend.get(d.id)(d); pend.delete(d.id); return; }
    if (d.method === "Runtime.exceptionThrown") errors.push("exception: " + (d.params.exceptionDetails.exception?.description || d.params.exceptionDetails.text));
    if (d.method === "Runtime.consoleAPICalled" && d.params.type === "error") errors.push("console.error: " + d.params.args.map(a => a.value ?? a.description).join(" "));
    if (d.method === "Log.entryAdded" && d.params.entry.level === "error" && !/favicon/.test(d.params.entry.url || "")) errors.push("log: " + d.params.entry.text + " " + (d.params.entry.url || ""));
  };
  const cmd = (method, params = {}) => new Promise(r => { const i = ++id; pend.set(i, r); sock.send(JSON.stringify({id: i, method, params})); });
  const ev = async (expr, what) => {
    const r = await cmd("Runtime.evaluate", {expression: expr, awaitPromise: true, returnByValue: true});
    if (r.result?.exceptionDetails) errors.push(what + ": " + (r.result.exceptionDetails.exception?.description || r.result.exceptionDetails.text));
    return r.result?.result?.value;
  };
  await cmd("Runtime.enable"); await cmd("Log.enable");
  await cmd("Emulation.setDeviceMetricsOverride", {width: 1400, height: 900, deviceScaleFactor: 1, mobile: false});
  await cmd("Page.navigate", {url: `http://127.0.0.1:${port}/`});
  for (let i = 0; i < 300 && !(await ev("typeof LAST !== 'undefined' && !!LAST && document.readyState === 'complete'", "page ready")); i++) await sleep(100);
  const title = await ev("document.querySelector('h1') && document.querySelector('h1').textContent", "title");
  if (title !== "MY CENTER") errors.push("the page did not render its header: " + title);
  // PANE-11, PANE-13: new profiles start on Board. The search overlay leaves the board in place.
  const finder = await ev(`(async () => {
    const original = api, wait = ms => new Promise(r => setTimeout(r, ms)), checks = [], calls = [];
    const key = (node, k) => node.dispatchEvent(new KeyboardEvent("keydown", {key: k, bubbles: true}));
    const answer = {scope:"archived", sid:"test", agent:"claude", mid:4, title:"Closed", role:"agent", count:2, snippet:"Find <img> here"};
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
      checks.push(!$("findRows").hidden && input.value === "Find", $("findRows").querySelectorAll(".find-line > button:not(.find-row)").length === 2);
      input.value = ""; findScope("tasks"); await wait(60);
      checks.push($("findRows").textContent.includes("Example"));
      // TEAMS-6: a Teams row has Reply; the page only passes the text on: the server asks the system's dialog
      {
        const row = ibFeed("teams", {id: "19:a", kind: "teams", key: "@Bob", where: "@Bob", title: "can you look?", to: {chat: "19:a"}});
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
        const items = [...document.querySelectorAll(".cm-menu .cm-item")], marked = items.map(b => b.textContent);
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
      checks.push(acts.includes(t("resume")), $("findDetail").querySelector("strong")?.textContent === "Current task");
      LAST.recaps = keptRecaps; input.value = "";
      $("findClose").click(); await wait(50); key(document.body, "/"); await wait(60);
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
    } finally { $("dFind").close(); api = original; setView("big"); }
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
        const row = {scope:"archived", sid:"past", agent:"claude", mid:1, title:body.q || "Recent", snippet:"<img>"};
        return {items:[row,{...row, agent:"codex", sid:"cx"}], total:42};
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
      rows.children[1].click(); await wait(60);
      ok.push($("findDetail").querySelectorAll(".find-nav button").length === 1);
      $("dFind").close(); await wait(50);
      rows.firstChild.click(); await wait(60);
      $("findDetail").querySelector(".find-nav button:last-child").click(); ok.push(resumed === "past");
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
      && buttons.length === 3 && buttons[0].textContent === t("onbBtn") && buttons[1].textContent === t("onbManual")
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
      return {boardFits, sourcesFit};
    }).toString() + ")()", "narrow first-run layout");
    if (!fits?.boardFits || !fits.sourcesFit) errors.push("First-run layout at " + width + " px: " + JSON.stringify(fits));
  }
  await cmd("Emulation.setDeviceMetricsOverride", {width: 1400, height: 900, deviceScaleFactor: 1, mobile: false});
  for (const v of ["huge", "big", "small", "list", "board", "map", "fit"]) { await ev(`setView(${JSON.stringify(v)})`, "view " + v); await sleep(150); }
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
    const calls = [], os = openSession, ut = undoToast, wo = window.open;
    openSession = s => { calls.push("go " + s.sid); return Promise.resolve(true); };
    undoToast = (msg, go) => { calls.push("soon"); go(); }; window.open = u => calls.push("join " + u);
    const m = ses => ({open: "rsOpenPr", sessions: ses, ask: (sid, c) => (calls.push("ask " + sid + " " + !!(c && c.again)), true), fresh: c => calls.push("new " + !!(c && c.again))});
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
    return new Promise(res => setTimeout(() => { openSession = os; undoToast = ut; window.open = wo; RS_SENT.delete("kk:5"); res(calls.join(", ") + " | " + menu + " | " + menuKey); }, 50)); })()`, "radar clicks");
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
  // PANE-11, AG-3 (#376): a closed Codex thread found by search can be resumed, as its agent says; without resume, not
  const cxResume = await ev(`[findSession({scope: "archived", agent: "codex", sid: "cx1", caps: ["rename", "resume"]}, "").action,
    findSession({scope: "archived", agent: "codex", sid: "cx2", caps: ["rename"]}, "").action, findSession({scope: "archived", agent: "claude", sid: "c1"}, "").action]
    .map(b => b ? b.textContent : "-").join("|")`, "codex resume in search");
  if (cxResume !== [await ev(`t("resume")`, "resume"), "-", await ev(`t("resume")`, "resume")].join("|")) errors.push("a closed Codex thread in search (PANE-11, AG-3, #376): " + cxResume);
  // #88: the keyboard: a row takes the focus and shows where it goes; Enter goes, ⌘+Enter hands over, Shift+F10 its menu
  const keys = await ev(`(async () => {
    const calls = [], os = openSession; openSession = s => { calls.push("go " + s.sid); return Promise.resolve(true); };
    const o = {kind: "review", action: "review", again: true, key: "k#1", title: "T", url: "u", at: 9, rk: "kb", m: {open: "rsOpenPr", sessions: [{sid: "a", live: true, name: "A"}], ask: sid => (calls.push("ask " + sid), true)}};
    const r = rsRow(o); $("lNeeds").prepend(r); r.focus();
    // the focus shows what the pointer would (a script's focus is not :focus-visible: the rule itself is looked for)
    const rule = [...document.styleSheets].flatMap(s => { try { return [...s.cssRules]; } catch (_) { return []; } }).some(x => (x.selectorText || "").includes(".rs-row:focus-visible .rs-hover"));
    const shows = (rule ? "flex" : "no rule") + "/" + !r.querySelector(".rs-again");
    const k = (key, x = {}) => r.dispatchEvent(new KeyboardEvent("keydown", {key, bubbles: true, ...x}));
    k("Enter"); k("Enter", {metaKey: true}); await new Promise(res => setTimeout(res, 30)); k("F10", {shiftKey: true});
    const menu = !!document.querySelector(".rs-menu"); closeChipMenu(); r.remove(); RS_SENT.delete("kb:9"); openSession = os;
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
    const box = $("lSess"), keep = [...box.childNodes], c = liveCard({entry: {id: "n1", title: "A session name that is long"}, lane: "me", label: {code: "question"}, status_since: now, tree: {roots: [], groups: {owned: [], mention: [], hidden: []}}});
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
    const was = MAPF.follow, mr = mapRefresh; mapRefresh = () => {}; mapFollow(false); const stored = localStorage.getItem("mc.mapFollow"), f1 = MAPF.follow; mapFollow(was); mapRefresh = mr;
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
  if (s19 !== 'true|true|{"now":["A"],"wait":["B","D"],"app":[],"stay":["C"]}|2|true|true|b') errors.push("before and after (S-19): " + s19);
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
  if (quiet !== "|ib-age+icon rs-dots|0|1|A long subjectAnn: hello") errors.push("quiet rows (RAD-11g): " + quiet);
  // RAD-11g: a task handed over is remembered with its session: a later click goes to that one, though another one now
  // ranks first; with that one gone, the best one is handed the task
  const rsTo = await ev(`(async () => {
    const calls = [], os = openSession; openSession = s => { calls.push("go " + s.sid); return Promise.resolve(true); };
    const ask = sid => (calls.push("ask " + sid), true), o = ses => ({kind: "review", action: "review", key: "q#1", title: "T", url: "u", at: 7, rk: "to-test",
      m: {open: "rsOpenPr", sessions: ses, ask}});
    const tick = () => new Promise(r => setTimeout(r, 20));
    await rsGo(o([{sid: "a", live: true, rank: 2}]), null, true); await tick();
    await rsGo(o([{sid: "z", live: true, rank: 3}, {sid: "a", live: true, rank: 2}]), null, true); await tick();
    await rsGo(o([{sid: "z", live: true, rank: 3}]), null, true); await tick();
    openSession = os; RS_SENT.delete("to-test:7"); return calls.join(", "); })()`, "radar recipient");
  if (rsTo !== "ask a, go a, go a, ask z, go z") errors.push("radar recipient (RAD-11g): " + rsTo);
  // CARD-2: "Fill the screen": the cards share the room under the title and end above the window's edge; with more
  // cards they drop "Now", "You" and the summary line, down to the head, and the page scrolls past the minimum
  const fit = await ev(`(() => {
    const box = document.getElementById("lSess"), keep = [...box.childNodes];
    const card = () => el("div", {class: "card v-fit"}, el("div", {class: "top"}, el("span", {class: "name", text: "n"}), el("span", {class: "state", text: "s"})),
      el("div", {class: "you", text: "y"}), el("div", {class: "now", text: "w"}), el("div", {class: "sumline", text: "o"}));
    const run = n => { box.replaceChildren(...Array.from({length: n}, card)); FIT.sig = ""; fitCards();
      const last = box.lastElementChild.getBoundingClientRect(), h = box.firstElementChild.getBoundingClientRect().height;
      return [box.dataset.fit, Math.round(last.bottom) <= innerHeight ? "in" : "out", Math.round(h) === parseInt(box.style.getPropertyValue("--card-h")) ? "h" : "h?" + h,
        getComputedStyle(box.firstElementChild.querySelector(".now")).display === "none" ? "-now" : "+now"].join(" "); };
    const r = [run(4), run(60)]; box.replaceChildren(...keep); FIT.sig = ""; return r.join(" | ");
  })()`, "fit");
  if (fit !== "all in h +now | head out h -now") errors.push("fill the screen (CARD-2): " + fit);
  await ev(`setView("big")`, "view big"); await sleep(150);
  // CARD-22, CARD-26, CARD-27: the map in the page, changed in place: a session's new state moves no node, the zoom
  // and the lit node stay, an open menu keeps its chip (the empty home has no sessions: two are made up here)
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
    mapSetView(null); mapLight(null); box.remove(); MAPV.root = null; MAPV.nodes.clear(); MAPV.shown = {}; MAP.key = null; MAP.pos = null;
    return JSON.stringify(out); })()`, "the map in place");
  if (still !== JSON.stringify([true, true, true, true, true, 2])) errors.push("the map in place (CARD-22, CARD-26, CARD-27): " + still);
  // CARD-28, CARD-30: in focus the map shows the focus and its links only; it follows the terminal's tab; a node in
  // both focuses is the same element (it glides, it is not drawn again)
  const focus = await ev(`(() => {
    const n = (ref, role) => ({kind: "task", ref, role, key: ref, children: []});
    const s = (id, tty, roots, mention) => ({entry: {id, title: id, color: "blue"}, tty, lane: "done", label: {text: "x"}, tree: {roots, groups: {owned: [], mention, hidden: []}}});
    const ss = [s("a", "t1", [n("ABC-1", "own")], [n("ABC-2", "mention")]), s("b", "t2", [], [n("ABC-1", "mention"), n("ABC-3", "mention")]), s("c", "t3", [n("ABC-3", "own")], [])];
    const box = document.createElement("div"); box.style.width = "1000px"; document.body.append(box);
    const front = FRONT;
    const draw = tty => { FRONT = {tty}; const r = mapView(ss); if (r.parentNode !== box) box.append(r); mapApply(); return [...MAPV.nodes.keys()].sort().join(" "); };
    const one = draw("t1"), keep = MAPV.nodes.get("s:b").el, two = draw("t3"), same = MAPV.nodes.get("s:b").el === keep;
    // CARD-31: the navigator has a tile for each session; a click on one puts it in focus
    const tiles = [...box.querySelectorAll(".map-nav .nv")].map(b => b.className.replace("nv", "").trim() || "-").join(",");
    // CARD-27: the pointer over a line lights the line and its two ends; the line tells what it links
    const hit = box.querySelector(".ml-hit"); hit.dispatchEvent(new PointerEvent("pointerover", {bubbles: true}));
    const lineLit = [box.querySelectorAll(".ml.on").length, box.querySelectorAll(".mn.on").length, !!hit.querySelector("title").textContent].join("/");
    box.querySelector(".map-stage").dispatchEvent(new PointerEvent("pointerleave"));
    // CARD-28: a node's edge is where its text ends: no room left after it
    const gaps = [...box.querySelectorAll(".mo")].map(n => { const t = n.querySelector(".mo-t"), r = document.createRange(); r.selectNodeContents(t);
      const rs = [...r.getClientRects()].filter(x => x.width > 0), k = n.getBoundingClientRect().width / n.offsetWidth;
      return Math.round(n.getBoundingClientRect().width / k - (Math.max(...rs.map(x => x.right)) - Math.min(...rs.map(x => x.left))) / k); });
    const tight = gaps.every(g => g <= 12);
    const r0 = refresh; refresh = () => Promise.resolve(); box.querySelectorAll(".map-nav .nv")[0].click(); refresh = r0; const three = draw("t3");
    FRONT = front; box.remove(); MAPV.root = null; MAPV.nodes.clear(); MAPV.shown = {}; MAP.key = null; MAP.pos = null;
    Object.assign(MAPF, {key: null, hist: [], tty: undefined, view: null});
    return JSON.stringify([one, two, same, tiles, three, lineLit, tight || gaps]); })()`, "the map's focus");
  if (focus !== JSON.stringify(["o:ABC-1 o:ABC-2 s:a s:b", "o:ABC-3 s:b s:c", true, "-,lit,focus", "o:ABC-1 o:ABC-2 s:a s:b", "1/2/true", true])) errors.push("the map's focus (CARD-27, CARD-28, CARD-30, CARD-31): " + focus);
  // CARD-31 (#372): many sessions in a narrow pane: the navigator is three rows at most, the focus in view; the trail one line
  const narrow = await ev(`(async () => {
    const s = (i, tty) => ({entry: {id: "n" + i, title: "A session with a rather long name number " + i, color: "blue"}, tty, lane: "done", label: {text: "x"},
      tree: {roots: [{kind: "task", ref: "NAV-" + i, role: "own", key: "NAV-" + i, children: []}], groups: {owned: [], mention: [], hidden: []}}});
    const ss = Array.from({length: 14}, (_, i) => s(i, "nt" + i)), front = FRONT, r0 = refresh;
    const box = document.createElement("div"); box.style.width = "434px"; document.body.append(box);
    const draw = tty => { FRONT = {tty}; const r = mapView(ss); if (r.parentNode !== box) box.append(r); mapApply(); };
    try {
      refresh = () => Promise.resolve();
      draw("nt0"); for (const i of [5, 9]) { mapSetFocus("s:n" + i); draw("nt0"); }
      mapSetFocus("s:n13"); draw("nt0");
      await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
      const nav = box.querySelector(".map-nav"), n = nav.getBoundingClientRect(), f = nav.querySelector(".nv.focus").getBoundingClientRect();
      // #383: no trail above the map; the pin is an icon among the map's controls
      const pin = box.querySelector(".map-zoom .map-follow");
      return [n.height <= 104, nav.scrollHeight > nav.clientHeight, f.top >= n.top - 1 && f.bottom <= n.bottom + 1, !box.querySelector(".map-bar, .map-trail"), !!pin && !!pin.querySelector("svg") && !pin.textContent.trim()].join();
    } finally {
      refresh = r0; FRONT = front; box.remove(); MAPV.root = null; MAPV.nodes.clear(); MAPV.shown = {}; MAP.key = null; MAP.pos = null;
      Object.assign(MAPF, {key: null, hist: [], tty: undefined, view: null});
    } })()`, "the map's navigator, narrow");
  if (narrow !== "true,true,true,true,true") errors.push("the map's navigator in a narrow pane, no trail, the pin among the controls (CARD-30, CARD-31, #372, #383): " + narrow);
  // CARD-28a (#383): in a wide pane the list keeps each object on one line, as wide as the pane allows
  const wide = await ev(`(async () => {
    const long = i => "A rather long title of task number " + i + " that does not fit in four hundred pixels at all";
    const ss = [{entry: {id: "w0", title: "Wide", color: "blue"}, tty: "wt0", lane: "done", label: {text: "x"},
      tree: {roots: Array.from({length: 8}, (_, i) => ({kind: "task", ref: "WID-" + i, role: "own", key: "WID-" + i, title: long(i), children: []})), groups: {owned: [], mention: [], hidden: []}}}];
    const front = FRONT, r0 = refresh, box = document.createElement("div"); box.style.cssText = "position: fixed; top: 0; left: 0; width: 800px"; document.body.append(box);  // a tall pane, as in #383
    try {
      refresh = () => Promise.resolve(); FRONT = {tty: "wt0"};
      const r = mapView(ss); box.append(r); mapApply(); mapView(ss); mapApply();  // the second, as the page does: the pane now has its width
      await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
      const hs = [...MAPV.nodes].filter(([k]) => k.startsWith("o:")).map(([, n]) => n.el.style.height);
      return [MAP.kind, hs.length, [...new Set(hs)].join("/")].join();
    } finally {
      refresh = r0; FRONT = front; box.remove(); MAPV.root = null; MAPV.nodes.clear(); MAPV.shown = {}; MAP.key = null; MAP.pos = null; MAP.smax = 0;
      Object.assign(MAPF, {key: null, hist: [], tty: undefined, view: null});
    } })()`, "the map's list in a wide pane");
  if (wide !== "stack,8,26px") errors.push("the map's list in a wide pane: objects on one line (CARD-28a, #383): " + wide);
  // CARD-28a (#387): a tall list (20 objects) with another session beside it: bound by the height, so its objects take
  // one line, which draws it bigger than two
  const tall = await ev(`(async () => {
    const long = i => i % 3 ? "A rather long title of task number " + i + " that does not fit in four hundred pixels"
      : "Wide WWW letters (mm/ww-qq): MMMM quote the \\"Wombat Mammoth Warehouse\\" of WWW Wimbledon; widths matter " + i;
    const task = i => ({kind: "task", ref: "TAL-" + i, role: "own", key: "TAL-" + i, title: long(i), children: []});
    const ss = [{entry: {id: "t0", title: "Tall", color: "blue"}, tty: "tt0", lane: "done", label: {text: "x"},
      tree: {roots: Array.from({length: 20}, (_, i) => task(i)), groups: {owned: [], mention: [], hidden: []}}},
      {entry: {id: "t1", title: "Beside", color: "green"}, tty: "tt1", lane: "done", label: {text: "x"},
      tree: {roots: [task(3), task(4)], groups: {owned: [], mention: [], hidden: []}}}];
    const front = FRONT, r0 = refresh, box = document.createElement("div"); box.style.cssText = "position: fixed; top: 0; left: 0; width: 790px"; document.body.append(box);
    try {
      refresh = () => Promise.resolve(); FRONT = {tty: "tt0"};
      const r = mapView(ss); box.append(r); mapApply(); mapView(ss); mapApply();
      await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
      const hs = [...MAPV.nodes].filter(([k]) => k.startsWith("o:") && +k.split("-")[1] % 3).map(([, n]) => n.el.style.height);  // the usual titles
      // #392: each object's text fits its box as the browser lays it out (a one-line box holds one line, none is cut)
      const lines = t => { const r = document.createRange(); r.selectNodeContents(t); const b = r.getBoundingClientRect(), z = t.getBoundingClientRect().height / t.offsetHeight || 1; return Math.round(b.height / z / 19); };
      const spill = [...MAPV.nodes].filter(([k]) => k.startsWith("o:")).filter(([, n]) => { const t = n.el.querySelector(".mo-t");
        return lines(t) > (parseInt(n.el.style.height) > 30 ? 2 : 1); }).map(([k, n]) => k + ":" + n.el.style.height + ":" + lines(n.el.querySelector(".mo-t")));
      // #389: the pane resized clearly: once it rests, laid out again for its new width (the refresh it asks, done here)
      const lw = MAP.lw, kind0 = MAP.kind, smax0 = MAP.smax; let asked = false; refresh = () => { asked = true; return Promise.resolve(); };
      box.style.width = "1500px"; await new Promise(r => setTimeout(r, 500)); mapView(ss); mapApply();
      return [kind0, hs.length, [...new Set(hs)].join("/"), smax0 > 400, asked && lw < 800 && MAP.lw > 1400, spill.join(" ") || "fits"].join();
    } finally {
      refresh = r0; FRONT = front; box.remove(); MAPV.root = null; MAPV.nodes.clear(); MAPV.shown = {}; MAP.key = null; MAP.pos = null; MAP.smax = 0;
      Object.assign(MAPF, {key: null, hist: [], tty: undefined, view: null});
    } })()`, "the map's tall list");
  if (tall !== "stack,13,26px,true,true,fits") errors.push("the map's tall list beside another session: objects on one line (CARD-28a, #387): " + tall);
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
  // REC-3, REC-4: one row per session, history opens inline;
  // expand first, then use an explicit Go to or Resume action
  const feed = await ev(`(() => {
    const calls = [], g0 = goTo, o0 = openSession;
    goTo = s => { calls.push("go " + s.entry.id); return Promise.resolve(); }; openSession = s => { calls.push("resume " + s.sid); return Promise.resolve(true); };
    const now = Date.now() / 1000, live = [{entry: {id: "a1", color: "blue"}, name: "Board"}];
    const items = [{sid: "a1", name: "Board", task: "Radar", done: "PR 407", next: "Check it", at: now - 60, live: true, earlier: [{at: now - 900, done: "Tests"}]},
                   {sid: "b2", name: "Docker", task: "Images", done: "Built", next: "", at: now - 3600, live: false, earlier: []}];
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
    goTo = g0; openSession = o0; RC_OPEN.clear();
    return [calls.join(), lines, pane, n, earlier, gone].join("|"); })()`, "sessions feed");
  if (feed !== "go a1,resume b2|2/1|true|2|Tests|true") errors.push("sessions feed (REC-3, REC-4): " + feed);
  // REC-3, REC-9, REC-10: in-layout feed, explicit read state and compact rows.
  const rcLook = await ev(`(() => {
    const now = Date.now()/1000, ok = [], live = [{entry:{id:"read"}, lane:"me"}];
    const items = [{sid:"read", task:"Review changes", done:"Tests passed", waits:"user", next:"Ship it?", at:now, live:true},
      {sid:"closed", task:"Audit", done:"Complete", next:"None", waits:"none", at:now-50}];
    const before = $("lSess").clientWidth, rows = () => [...$("lRecaps").querySelectorAll(".rc-item")];
    $("panel-recaps").click();
    RC_READ = null; renderRecaps(items, live);
    ok.push($("badge-recaps").hidden);
    RC_READ = new Map(); renderRecaps(items, live);
    ok.push(!$("rcPane").hidden, $("lSess").clientWidth < before, !JSON.parse(localStorage.getItem("mc.panes")).includes("recaps"),
      $("badge-recaps").textContent === "2", rows()[0].querySelector(".rc-name").textContent === items[0].task,
      !!rows()[0].querySelector(".rc-ask"), !rows()[1].querySelector(".rcNext"),
      getComputedStyle(rows()[1]).borderTopWidth === "1px", getComputedStyle(rows()[0]).boxShadow === "none");
    const card = el("div", {class:"card", "data-sid":"read"}); $("lSess").append(card);
    for (const [source, target] of [[card,rows()[0]], [rows()[0],card]]) {
      source.dispatchEvent(new MouseEvent("mouseover", {bubbles:true})); ok.push(target.classList.contains("rc-peer"));
      source.dispatchEvent(new MouseEvent("mouseout", {bubbles:true})); ok.push(!target.classList.contains("rc-peer"));
    }
    card.remove();
    $("rcUnread").click(); rows()[0].querySelector(".rc-more").click();
    ok.push(rows().length === 2, $("badge-recaps").textContent === "1", new Map(JSON.parse(localStorage.getItem("mc.rcRead"))).get("read") === now);
    rows()[0].querySelector(".rc-more").click(); ok.push(rows().length === 1);
    $("rcRead").click(); ok.push(!rows().length, $("badge-recaps").hidden);
    $("rcAll").click();
    renderRecaps([{...items[0], at:now+5, changed:now},items[1]], live);
    ok.push($("badge-recaps").hidden);
    renderRecaps([{...items[0], at:now+10},items[1]], [{entry:{id:"read"}, lane:"busy"}]);
    ok.push($("badge-recaps").textContent === "1", !rows()[0].querySelector(".rc-ask"));
    document.body.dispatchEvent(new PointerEvent("pointerdown", {bubbles:true}));
    ok.push(!$("rcPane").hidden, !!$("rcPane").closest(".colinbox"));
    $("panel-recaps").click();
    ok.push($("rcPane").hidden, $("lSess").clientWidth === before);
    renderRecaps([], []); return ok.map((x,i) => x ? "" : i+"!").join("");
  })()`, "recaps controls");
  if (rcLook !== "") errors.push("Recaps controls (REC-9, REC-10): " + rcLook);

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
    const card = (lane, view, id = "r1") => { VIEW = view; const c = liveCard({...base, lane, label: {code: lane === "me" ? "question" : "ready"},
      entry: {id, title: "R", last_text: "Claude words", last_text_ts: new Date(Date.now() - 60000).toISOString(), last_prompt: "go"}}); VIEW = v0;
      return c.querySelectorAll(".rcp-l").length + (c.querySelector(".now") ? "w" : "") + (c.querySelector(".recap.stale") ? "s" : ""); };
    const out = [card("done", "big"), card("done", "small"), card("me", "big"), card("me", "small"), card("done", "big", "r2")].join();
    RECAPS = r0; return out; })()`, "recap on cards");
  if (rcard !== "3w,3w,3w,3w,0w") errors.push("recap on cards (REC-5, CARD-34): " + rcard);  // small too: the feed keeps Claude's last words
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
    const v0 = VIEW; setView("big");
    const gone = [], g0 = goTo; goTo = x => { gone.push(x.entry.id); return Promise.resolve(); };
    document.body.append(c); getSelection().removeAllRanges();
    c.querySelector(".name").dispatchEvent(new MouseEvent("click", {bubbles: true, clientX: 50, clientY: 60, detail: 1}));
    const noMenu = !document.querySelector(".cm-menu");
    c.querySelector(".name").dispatchEvent(new MouseEvent("contextmenu", {bubbles: true, clientX: 50, clientY: 60}));
    const items = [...document.querySelectorAll(".cm-menu .cm-item")].slice(0, 4).map(b => b.textContent); closeChipMenu();
    c.querySelector(".card-dots").click(); const dots = !!document.querySelector(".cm-menu"); closeChipMenu();
    c.remove(); goTo = g0;
    const was = v0; setView("small"); pickView("map"); const onMap = VIEW; pickView("map"); const back = VIEW; setView(was);
    const want = [t("cmOpen", "Claude"), t("cmReply", "Claude"), t("cmOnMap"), t("cmUnfold")];
    return JSON.stringify([JSON.stringify(items) === JSON.stringify(want) || items, onMap, back, gone.join(), noMenu, dots]); })()`, "card menu");
  if (menu !== JSON.stringify([true, "map", "small", "m1", true, true])) errors.push("card menu (CARD-14, CARD-21): " + menu);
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
    const v0 = VIEW; setView("big");  // not the map: there the menu has no fold
    const name = k => t(k), term = items({entry: {id: "s1", color: "blue"}, tty: "t1", status: "done", name: "X"});
    const asleep = items({entry: {id: "s1"}, tty: "t1", status: "busy", snooze: {until: Date.now() / 1000 + 3600}});
    const app = items({entry: {id: "s2"}, host: "app", status: "done", caps: ["focus", "leave", "new", "resume", "send_later"]});  // as the server says (AG-3)
    const want = [t("cmOpen", "Claude"), t("cmReply", "Claude"), ...["cmOnMap", "cmUnfold", "cmProps", "cmClose"].map(name), "colors", "row3", "row3", ...["cmNotePick", "cmRenamePick", "cmLinkPick", "cmSnooze1h", "cmSnooze3h", "cmSnoozeTomorrow"].map(name)];
    return [JSON.stringify(term) === JSON.stringify(want) || JSON.stringify(term), asleep.includes(t("cmWake")) && !asleep.includes(t("cmClose")),
      !app.includes(t("cmRenamePick")) && app.includes(t("cmNotePick")) && !app.includes("colors") && app.includes(t("cmClose")) /* S-20: off the board, the app keeps it */ && !app.includes(t("cmProps"))].join() + (setView(v0), ""); })()`, "card menu");
  if (cmenu !== "true,true,true") errors.push("card menu (CARD-15): " + cmenu);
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
  // CARD-28: on the flower's left side a long title is cut, never its key
  const lkey = await ev(`(() => {
    const n = el("div", {class: "mn mo lft", style: "position:absolute;left:0;top:0;width:220px;height:42px"},
      el("div", {class: "mo-t"}, el("span", {class: "tn-t", text: "A very long title of an issue that does not fit in two lines of this node at all, not even close"}),
        taskChip({ref: "ABC-1", role: "own"}, "s1")));
    document.body.append(n); const r = n.getBoundingClientRect(), c = n.querySelector(".chip, .mchip").getBoundingClientRect(); n.remove();
    return c.width > 0 && c.right <= r.right + 1 && c.bottom <= r.bottom + 1 && c.top >= r.top - 1 || JSON.stringify([r, c]); })()`, "left key");
  if (lkey !== true) errors.push("left key (CARD-28): " + lkey);
  // CARD-11: a carried PR's node has its reasons beside it and its actions in its menu; a question's node its words
  const carried = await ev(`(() => {
    const s = {entry: {id: "c1"}, tree: {roots: [], groups: {owned: [], mention: [], hidden: []}},
      prs: [{url: "https://github.com/o/r/pull/5", repo: "r", id: 5, key: "gh:o/r#5", title: "Fix", reasons: [{code: "conflict"}], events: []}],
      waits: [["jira", {key: "ABC-9", title: "Q", sub: "Is it done?", url: "#"}]], mails: []};
    const tr = objTree({...s, tree: carriedTree(s)}, new Set()); document.body.append(tr);
    const reasons = tr.querySelector(".tn-r") && tr.querySelector(".tn-r").textContent, q = tr.querySelector(".tn-q") && tr.querySelector(".tn-q").textContent;
    tr.querySelector(".cm-dots").click();
    const items = [...document.querySelectorAll(".cm-menu .cm-item")].map(b => b.firstChild.textContent); closeChipMenu(); tr.remove();
    return [!!reasons, q, items.includes(t("prAsk")), items.includes(t("rsSeen")) && items.indexOf(t("cmOpenPr")) === 0 && items.indexOf(t("rsSeen")) > items.indexOf(t("prAsk"))].join("|"); })()`, "carried nodes");
  if (carried !== "true|Is it done?|true|true") errors.push("carried nodes (CARD-11): " + carried);
  // CARD-37: a keyless session, a narrow row, both agents and a change of turn.
  const boardRows = await ev(`(() => {
    const box = $("lSess"), keep = [...box.childNodes], prev = VIEW, size = LIST_SIZE;
    // CARD-2: a fitted grid writes inline sizes. Switching to the board must release them.
    setView("fit");
    box.replaceChildren(...Array.from({length: 14}, () => el("div", {class: "card"})));
    fitCards();
    const fitted = !!box.style.getPropertyValue("--card-h");
    document.body.dispatchEvent(new KeyboardEvent("keydown", {key: "5", bubbles: true}));
    try {
      const session = {entry: {id: "board-test", last_text: "Private details"}, name: "Session A", agent: "codex",
        focus: "<b>Repair imports</b>", lane: "busy", activity: "test", status_since: Date.now() / 1000 - 20,
        label: {code: "working"}, tree: {roots: [], groups: {owned: [], mention: [], hidden: []}}};
      const c = liveCard(session), wait = liveCard({...session, agent: "claude", lane: "me", label: {code: "question"}});
      box.replaceChildren(c, wait); c.style.width = "280px";
      const goal = c.querySelector(".board-goal"), status = c.querySelector(".board-status");
      const ok = [fitted, !box.style.getPropertyValue("--card-h"), !box.style.getPropertyValue("--fit-cols"),
        !box.dataset.fit, VIEW === "board", localStorage.getItem("mc.view") === VIEW, goal.textContent === session.focus,
        !c.querySelector("b, .now, .sumline, .progress"), c.offsetHeight > 30 && c.offsetHeight < 80,
        !c.textContent.includes("Private details"), c.textContent.includes("Codex"), wait.textContent.includes("Claude"),
        status.textContent === t("act_test"), goal.getBoundingClientRect().right <= status.getBoundingClientRect().left,
        wait.textContent.includes(t("act_question")), !!c.querySelector("[data-since]")];
      // CARD-38, CARD-41: changing evidence never replaces the identity.
      const detail = focus_detail => liveCard({...session, lane:"done", label:{code:"ready"}, focus_detail});
      const reply = detail("Tests failed <b>again</b>");
      ok.push(reply.querySelector(".board-detail").textContent === "Tests failed <b>again</b>", !reply.querySelector("b"),
        !detail(session.focus).querySelector(".board-detail"), reply.querySelector(".board-identity").textContent.includes("Session A"));
      // TURN-17 (#455): a 💡 is shown, not counted: an idle row says Offers, the offer's words on hover
      const offer = liveCard({...session, lane: "done", label: {code: "ready"}, entry: {...session.entry, turn_mark: {mark: "💡", words: "Want **CI** too?", since: ""}}});
      const os = offer.querySelector(".board-status"), idle = detail("").querySelector(".board-status");
      ok.push(os.textContent === t("act_offer"), os.title === "💡 Want CI too?", os.classList.contains("offer"), idle.textContent === t("act_done"));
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
        ok.push(project.querySelector(".board-identity strong").textContent === "sample",
          project.querySelector(".board-context a").textContent === "#42");
        const owned = liveCard({...session, tree:{roots:[{kind:"task",ref:"ABC-2",children:[{kind:"branch"}]}],
          groups:{mention:[{kind:"task",ref:"ABC-9"}]}}});
        const mention = liveCard({...session, links:{repo:"app"}, focus:"app-server tests",
          tree:{roots:[], groups:{mention:[{kind:"task",ref:"ABC-9"}]}}});
        ok.push(owned.querySelector(".board-identity a").textContent === "ABC-2",
          mention.querySelector(".board-identity strong").textContent === "app",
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
      const medium = measure(); zoomView(-1); const compact = measure();
      zoomView(1); zoomView(1);
      ok.push(LIST_SIZE === "l", compact < medium, measure() > medium);
      OPEN.add("board-test"); ok.push(!!liveCard(session).querySelector(".top"));
      return ok.map((v, i) => v ? "" : i + ",").join("");
    } finally { OPEN.delete("board-test"); box.replaceChildren(...keep); if (size !== LIST_SIZE) zoomView(-1); setView(prev); }
  })()`, "session board");
  if (boardRows !== "") errors.push("session board (CARD-37): " + boardRows);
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
      lane: ["me","busy","done","done"][i % 4],
      label: {code: ["permission","working","ready","question"][i % 4], snoozed: i % 4 === 3}
    }));
    const draw = n => { LAST = {...saved, recaps: [], live: sessions.slice(0,n)}; refresh.local = true; refresh(); };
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
      setBoardPin("load-1", "Pinned <b>topic</b>");
      const pinned = () => rows()[1].querySelector(".board-identity strong").textContent;
      check(pinned() === "Pinned <b>topic</b>" && !rows()[1].querySelector("b"), "pin as text");
      const query = $("q").value;
      $("q").value = "Pinned"; draw(40);
      check(rows().length === 1 && ids() === "load-1", "find pinned name");
      $("q").value = query;
      sessions[1].focus = "Changed goal"; draw(40);
      check(pinned() === "Pinned <b>topic</b>" && rows()[1].querySelector(".board-goal").textContent === "Changed goal", "stable pin");
      setBoardPin("load-1", "");
      check(pinned() === "Session 1", "unpin");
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
          if (width >= 780) check(views.length === 5, [th, language, width, "missing view icons"].join("/"));
          if (views.length === 1) check(head.classList.contains("short-new") && !document.querySelector("#bPower span").offsetWidth,
            "views collapsed before actions");
          check([document.querySelector(".turnscroll"), document.querySelector(".rcscroll")].every(n => Math.abs(top(n)-y) < 1)
            && head.scrollWidth <= head.clientWidth + 1, [th, language, width, y, top(document.querySelector(".turnscroll")), head.scrollWidth].join("/"));
        }
      }
      LANG = lang; applyStatic(); applyTheme(theme); setHdr(); draw(40);
      // A shrinking row must pass through each stage, in order, and expand on the way back.
      const stages = new Set();
      for (let w = 1200; w >= 360; w -= 10) {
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
      button("busy").click(); setView("big"); check(!BOARD_FILTER, "clear on view change");
    } finally {
      LAST = saved; applyTheme(theme); setView(prev);
    }
    return bad.join(", ");
  })()`, "board workloads");
  if (boardChecks !== "") errors.push("board workloads: " + boardChecks);
  await cmd("Emulation.setDeviceMetricsOverride", {width: 1400, height: 900, deviceScaleFactor: 1, mobile: false});
  // CARD-1..CARD-4: a folded card holds the head (with the alerts as marks), "You" in one line, "Now" in the view's
  // lines (busy: the tool and what it runs on) and the summary line when it has roots (none here: CARD-9), nothing else;
  // the list row has no text (CARD-2)
  const folded2 = await ev(`(() => {
    const s0 = {entry: {id: "f1", title: "Fold", last_prompt: "fix the login\\nplease", last_text: "Done.\\n\\nMerge it?", ctx: 5000000, model: "claude-opus-5-5", pending_tool: "Bash", pending_input: "git push"},
      lane: "busy", label: {code: "working", arg: "Bash"}, status_since: Date.now() / 1000 - 30, tree: {roots: [], groups: {owned: [], mention: [], hidden: []}},
      snooze: {until: Date.now() / 1000 + 3600}, pending: ["/compact"], bg: [{age: 4 * 3600, cmd: "npm run dev"}], quiet: 0};
    const v0 = VIEW, out = [];
    for (const v of ["small", "big", "huge"]) {
      VIEW = v; const c = liveCard(s0);
      out.push([v, c.querySelector(".now").style.getPropertyValue("--lines"), !!c.querySelector(".you"), !!c.querySelector(".sumline"), !c.querySelector(".text"),
        c.querySelector(".now b") && c.querySelector(".now b").textContent + " " + (c.querySelector(".now .now-in") || {}).textContent].join(":"));
    }
    const card = liveCard({...s0, lane: "me", label: {code: "question"}}), marks = card.querySelectorAll(".top .alerts .al").length;
    VIEW = "list"; const row = liveCard(s0); VIEW = v0;
    return out.join(" ") + " | " + card.querySelector(".now").textContent + " | " + marks + " | " + !row.querySelector(".lsnip, .text, .now"); })()`, "folded card");
  if (folded2 !== "small:2:true:false:true:Bash git push big:3:true:false:true:Bash git push huge:6:true:false:true:Bash git push | Done.Merge it? | 4 | true")
    errors.push("folded card (CARD-1..CARD-4): " + folded2);
  // CARD-6: a reply is on demand: no box in the card (Now keeps its lines); a ↵ in a waiting card's head and "Reply…" in
  // the card's menu open a one-line box
  const reply = await ev(`(() => {
    const s0 = {entry: {id: "r1", title: "R", last_text: "Merge it?"}, lane: "me", label: {code: "question"}, status_since: Date.now() / 1000,
      tree: {roots: [], groups: {owned: [], mention: [], hidden: []}}};
    const v0 = VIEW; VIEW = "big";
    const c = liveCard(s0), box = !!c.querySelector(".reply, .reply-in"), lines = c.querySelector(".now").style.getPropertyValue("--lines");
    const btn = c.querySelector(".top .reply-btn"), busy = !!liveCard({...s0, lane: "busy", label: {code: "working"}}).querySelector(".reply-btn");
    btn.click(); const opened = $("dAsk") && $("dAsk").open; $("dAsk").close();
    const b = document.createElement("button"); document.body.append(b); cardMenu(s0, b);
    const inMenu = [...document.querySelectorAll(".cm-menu .cm-item")].some(x => x.firstChild.textContent === t("cmReply", "Claude")); closeChipMenu(); b.remove();
    VIEW = v0;
    return [box, lines, !!btn, busy, opened, inMenu].join(); })()`, "reply on demand");
  if (reply !== "false,3,true,false,true,true") errors.push("reply on demand (CARD-6): " + reply);
  // the list view is columns: every row's name, its summary line and its state's right edge line up,
  // with the waiting dot or without it
  const cols = await ev(`(() => {
    const v0 = VIEW; VIEW = "list";
    const mk = (id, lane, name, label) => liveCard({entry: {id, title: name}, lane, label, status_since: Date.now() / 1000 - 99,
      tree: {roots: [{kind: "task", ref: "ABC-1", role: "own", children: []}], groups: {owned: [], mention: [], hidden: []}}});
    const box = document.createElement("div"); box.style.width = "1300px"; document.body.append(box);
    box.append(mk("l1", "me", "A long name of a session that waits", {code: "question"}), mk("l2", "done", "Short", {code: "ready"}));
    const at = [...box.children].map(c => [c.querySelector(".name").getBoundingClientRect().x, c.querySelector(".top > .state").getBoundingClientRect().right, c.querySelector(".sumline").getBoundingClientRect().x].map(Math.round));
    box.remove(); VIEW = v0;
    return JSON.stringify(at[0]) === JSON.stringify(at[1]) || JSON.stringify(at); })()`, "list columns");
  if (cols !== true) errors.push("list columns: " + cols);
  // CARD-9 (#385): many roots in a narrow row: the ones that fit, each whole, never over each other, then +N
  const slfit = await ev(`(() => {
    const v0 = VIEW; VIEW = "list";
    const roots = Array.from({length: 7}, (_, i) => ({kind: "task", ref: "ESCR-18" + i, role: "own", title: "A task with a title " + i, children: []}));
    const c = liveCard({entry: {id: "sf1", title: "Docker images of the distribution"}, lane: "me", label: {code: "question"}, status_since: Date.now() / 1000 - 9,
      tree: {roots, groups: {owned: [], mention: [], hidden: []}}});
    const box = document.createElement("div"); box.style.width = "800px"; box.id = "sfBox"; document.body.append(box); box.append(c);
    slFit(box);
    const line = c.querySelector(".sl-roots"), lr = line.getBoundingClientRect();
    const shown = [...line.querySelectorAll(":scope > .sl-root")].filter(r => !r.hidden).map(r => r.getBoundingClientRect());
    const more = line.querySelector(".sl-more");
    const ok = [shown.length >= 1 && shown.length < 7, shown.every((r, i) => i === 0 || r.left >= shown[i - 1].right - 0.5), shown.every(r => r.right <= lr.right + 0.5),
      !!more && more.textContent === "+" + (7 - shown.length) && more.title.split("\\n").length === 7 - shown.length];
    box.remove(); VIEW = v0;
    return ok.join(); })()`, "summary line in a narrow row");
  if (slfit !== "true,true,true,true") errors.push("the summary line in a narrow row (CARD-9, #385): " + slfit);
  // CARD-8, CARD-9, CARD-10: the done group: not in the summary line, folded at first in the open card; a card with no
  // roots shows what it finished lately instead (muted, marked done), and nothing when it finished nothing
  const doneGrp = await ev(`(() => {
    const s = {entry: {id: "d1"}, tree: {roots: [{kind: "task", ref: "ABC-1", role: "own", children: []}],
      groups: {done: [{kind: "pr", ref: "https://github.com/o/r/pull/1", role: "own", state: "MERGED", children: []}, {kind: "task", ref: "ABC-2", role: "own", done: true, children: []}], owned: [], mention: [], hidden: []}}};
    const sl = sumLine(s, new Set()), tr = objTree(s, new Set());
    return [sl.textContent.includes("✓"), tr.querySelectorAll(".tn-grp").length, tr.querySelectorAll(".tn:not(.tn-grp)").length,
      ownLine({...s, tree: {...s.tree, roots: []}}).textContent.replace(/\s+/g, ""),
      ownLine({...s, tree: {roots: [], groups: {done: []}}}) === null].join("|"); })()`, "done group");
  if (doneGrp !== "false|1|1|✓#1ABC-2|true") errors.push("done group (CARD-8, CARD-9): " + doneGrp);
  // CARD-4: a busy card shows no words of Claude from before the last prompt (they are an earlier turn's), this turn's yes
  const turnNow = await ev(`(() => {
    const at = (x, p) => nowBlock({entry: {last_text: "Shall I do it?", last_text_ts: x, last_prompt_ts: p, pending_tool: "Bash"}, lane: "busy", label: {}}, 3).textContent;
    return [at("2026-12-03T09:00:00Z", "2026-12-03T09:01:00Z").includes("Shall I"), at("2026-12-03T09:02:00Z", "2026-12-03T09:01:00Z").includes("Shall I")].join(); })()`, "busy now");
  if (turnNow !== "false,true") errors.push("busy now (CARD-4): " + turnNow);
  // CARD-4, CARD-34: a turn just begun has above "You" what Claude said before it; once Claude speaks, its words are below
  const prev = await ev(`(() => {
    const at = tt => { const f = feedBlock({entry: {last_prompt: "yes", last_prompt_ts: "2026-12-03T10:13:00Z", last_text: "Long story.\\n\\nShall I do it?", last_text_ts: tt}, lane: "busy", label: {}}, 3);
      return [...f.children].filter(x => x.className !== "fd-old").map(x => x.className.split(" ").pop()).join(">"); };
    return [at("2026-12-03T10:12:00Z"), at("2026-12-03T10:14:00Z")].join("|"); })()`, "previous turn");
  if (prev !== "fd-prev>fd-you>busy|fd-you>busy") errors.push("previous turn (CARD-4, CARD-34): " + prev);
  // CARD-34: in every view my last words and Claude's last are in the card, the card keeps its height; one card filling
  // the screen shows the turns before them too
  const cfeed = await ev(`(() => {
    const box = $("lSess"), keep = [...box.childNodes], v0 = VIEW, r0 = RECAPS;
    const turns = [["you", "Make the board"], ["claude", "Made it."], ["you", "Now the feed please"], ["claude", "Working on the feed: three parts."], ["you", "And tests"], ["claude", "Tests added, all green."]]
      .map(([who, text], i) => ({who, text, ts: "2026-12-03T10:0" + i + ":00Z"}));
    const rc = new Map([["fd1", {sid: "fd1", task: "Feed", done: "Wrote the parser and the card part", next: "Run the checks and open the pull request", at: Date.now() / 1000}]]);
    const s = {entry: {id: "fd1", title: "F", turns, last_text: "Tests added, all green.", last_text_ts: turns[5].ts, last_prompt: "And tests", last_prompt_ts: turns[4].ts},
      lane: "done", label: {code: "ready"}, status_since: Date.now() / 1000, tree: {roots: [], groups: {owned: [], mention: [], hidden: []}}};
    const inside = (c, x) => { const a = c.getBoundingClientRect(), b = x && x.getBoundingClientRect(); return !!b && b.height > 0 && b.top >= a.top - 1 && b.bottom <= a.bottom + 1; };
    const out = [];
    for (const v of ["small", "big", "huge", "fit"]) {
      setView(v); RECAPS = rc; const c = liveCard(s); box.replaceChildren(c); FIT.sig = "x"; fitCards(); markClipped(box);
      const h = Math.round(c.getBoundingClientRect().height), want = parseInt(getComputedStyle(box).getPropertyValue("--card-h"));
      const olds = [...c.querySelectorAll(".fd-old > .fd-i")].filter(x => inside(c, x) && inside(c.querySelector(".fd-old"), x)).length;
      out.push(v + ":" + [!!c.querySelector(".recap .rcTask") && inside(c, c.querySelector(".recap .rcTask")), inside(c, c.querySelector(".fd-you")), inside(c, c.querySelector(".feed > .now")), Math.abs(h - want) <= 1, v === "fit" ? olds >= 2 : true].join());
    }
    box.replaceChildren(...keep); RECAPS = r0; setView(v0); FIT.sig = ""; fitCards();
    return out.join(" "); })()`, "feed");
  // ... my words apart from Claude's: tinted with a bar, Claude's plain
  const apart = await ev(`(() => { const f = feedBlock({entry: {turns: [{who: "you", text: "a", ts: "1"}, {who: "claude", text: "b", ts: "2"}, {who: "you", text: "c", ts: "3"}, {who: "claude", text: "d", ts: "4"}]}, lane: "done", label: {}}, 3);
    const c = el("div", {class: "card"}, f); document.body.append(c); const bg = x => getComputedStyle(x).backgroundColor, clear = "rgba(0, 0, 0, 0)";
    const r = [bg(f.querySelector(".fd-u")) !== clear, getComputedStyle(f.querySelector(".fd-u")).borderLeftWidth, bg(f.querySelector(".fd-you")) !== clear, bg(f.querySelector(".fd-c")) === clear, bg(f.querySelector(".now")) === clear].join(); c.remove(); return r; })()`, "apart");
  // #165: Claude's earlier words keep their markdown: a table is a table, not "| a | b |"
  const fmd = await ev(`(() => { const f = feedBlock({entry: {turns: [{who: "claude", text: "Done:\\n\\n| A | B |\\n|---|---|\\n| 1 | 2 |\\n\\n**ok** \x60x\x60", ts: "1"}, {who: "you", text: "c", ts: "2"}, {who: "claude", text: "d", ts: "3"}, {who: "you", text: "e", ts: "4"}]}, lane: "busy", label: {}}, 3);
    const o = f.querySelector(".fd-old .fd-c"); return [!!o.querySelector("table"), !!o.querySelector("b, strong"), !!o.querySelector("code"), !o.textContent.includes("|")].join(); })()`, "feed markdown");
  if (fmd !== "true,true,true,true") errors.push("feed markdown (CARD-34, #165): " + fmd);
  // ... cut at three lines, whole when the card has room (one card filling the screen)
  const fwhole = await ev(`(() => { const box = $("lSess"), keep = [...box.childNodes], v0 = VIEW;
    const long = Array.from({length: 8}, (_, i) => "Line " + i + " of the result").join("\\n\\n");
    const T = [{who: "claude", text: long, ts: "1"}, {who: "you", text: "ok", ts: "2"}, {who: "claude", text: "done", ts: "3"}];
    const s = {entry: {id: "w9", turns: T, last_text: "done", last_text_ts: "3", last_prompt: "ok", last_prompt_ts: "2"}, lane: "done", label: {code: "ready"}, status_since: Date.now() / 1000, tree: {roots: [], groups: {owned: [], mention: [], hidden: []}}};
    const at = v => { setView(v); const c = liveCard(s); box.replaceChildren(c); FIT.sig = "x"; fitCards(); markClipped(box); return c.querySelector(".fd-old .fd-c").classList.contains("whole"); };
    const r = [at("small"), at("fit")].join(); box.replaceChildren(...keep); setView(v0); FIT.sig = "x"; fitCards(); return r; })()`, "feed whole");
  if (fwhole !== "false,true") errors.push("feed whole (CARD-34, #165): " + fwhole);
  if (apart !== "true,2px,true,true,true") errors.push("my words apart (CARD-34): " + apart);
  if (cfeed !== "small:true,true,true,true,true big:true,true,true,true,true huge:true,true,true,true,true fit:true,true,true,true,true") errors.push("feed (CARD-34): " + cfeed);
  // #208: a long turn is a live feed: Claude's updates of the running turn stand between "You" and "Now", the newest
  // nearest it; a card that fills the screen shows them (not an empty half), a small one keeps "You" and "Now"
  const live = await ev(`(() => {
    const box = $("lSess"), keep = [...box.childNodes], v0 = VIEW, r0 = RECAPS;
    const turns = [{who: "you", text: "Earlier ask", ts: "2026-12-03T09:00:00Z"}, {who: "claude", text: "Earlier answer", ts: "2026-12-03T09:01:00Z"},
      {who: "you", text: "Work on the security epic", ts: "2026-12-03T10:00:00Z"}]
      .concat([1, 2, 3, 4, 5, 6].map(i => ({who: "claude", text: "Update " + i + ": done the part " + i + ".", ts: "2026-12-03T10:0" + i + ":00Z"})));
    const s = {entry: {id: "lv1", title: "L", turns, last_text: "Update 6: done the part 6.", last_text_ts: turns[8].ts, last_prompt: "Work on the security epic",
      last_prompt_ts: turns[2].ts, pending_tool: "Bash"}, lane: "busy", label: {code: "working"}, status_since: Date.now() / 1000,
      tree: {roots: [], groups: {owned: [], mention: [], hidden: []}}};
    const inside = (c, x) => { const a = c.getBoundingClientRect(), b = x && x.getBoundingClientRect(); return !!b && b.height > 0 && b.top >= a.top - 1 && b.bottom <= a.bottom + 1; };
    const out = [];
    for (const v of ["small", "fit"]) {
      setView(v); RECAPS = new Map(); const c = liveCard(s); box.replaceChildren(c); FIT.sig = "x"; fitCards(); markClipped(box);
      const f = c.querySelector(".feed"), order = [...f.children].filter(x => x.offsetHeight).map(x => x.classList.contains("fd-turn") ? "turn" : x.classList.contains("fd-you") ? "you" : x.classList.contains("now") ? "now" : "old").join(">");
      const ups = [...c.querySelectorAll(".fd-turn > .fd-i")].filter(x => inside(c, x) && inside(c.querySelector(".fd-turn"), x)).map(x => x.textContent.match(/Update (\\d)/)[1]).join("");
      out.push(v + ":" + [inside(c, c.querySelector(".fd-you")), inside(c, f.querySelector(":scope > .now")), order.replace(/^old>/, ""), v === "fit" ? ups : ""].join());
    }
    box.replaceChildren(...keep); RECAPS = r0; setView(v0); FIT.sig = ""; fitCards();
    return out.join(" "); })()`, "live feed");
  if (!/^small:true,true,you>(turn>)?now, fit:true,true,you>turn>now,12345$/.test(live)) errors.push("live feed of a long turn (#208, CARD-34): " + live);
  // CARD-2, CARD-5: a list row with nothing of its own shows Claude's words in the objects' place: a result's first paragraph
  const bare = await ev(`(() => {
    const v0 = VIEW; VIEW = "list";
    const c = liveCard({entry: {id: "l3", title: "Bare", last_text: "First part.\\n\\nAll worklogs are posted."}, lane: "done", label: {code: "ready"},
      status_since: Date.now() / 1000 - 99, tree: {roots: [], groups: {owned: [], mention: [], hidden: []}}});
    VIEW = v0; const x = c.querySelector(".sumline .sl-last"); return x ? x.textContent : "none"; })()`, "bare list row");
  if (bare !== "First part.") errors.push("bare list row (CARD-2): " + bare);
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
    head.style.width = "430px"; fitViewSw();
    const shown = [...sw.querySelectorAll("button")].filter(b => b.getClientRects().length);
    out.push(sw.classList.contains("compact") && shown.length === 1 && shown[0].classList.contains("on") && head.scrollWidth <= head.clientWidth + 1);
    shown[0].click(); const items = document.querySelectorAll(".cm-menu .cm-item").length; closeChipMenu(); out.push(items);
    head.style.width = ""; fitViewSw(); out.push(sw.classList.contains("compact"));
    return out.join(); })()`, "view switch");
  if (vsw !== "true,true,false,true,7,false") errors.push("view switch (PANE-7): " + vsw);
  // a search cleared while the tasks were still loading leaves no Tasks block behind (it drew the old search's tasks)
  const stale = await ev(`(async () => {
    const a0 = api; TASKS_Q = null;
    api = (p, b) => p === "/api/tasks" ? new Promise(r => setTimeout(() => r({groups: [{issues: [{key: "SAPI-1", summary: "pay", status: "Open", sessions: [], src: "jira"}]}]}), 200)) : a0(p, b);
    $("q").value = "pay"; const first = searchTasks(); $("q").value = ""; await searchTasks(); await first;
    api = a0; TASKS_Q = null; return $("tasksQ").style.display; })()`, "stale tasks");
  if (stale !== "none") errors.push("a cleared search left its tasks: " + stale);
  // PANE-7, PANE-8: a view change that brings − / + back asks again whether the switch fits: the row never runs over,
  // and the switch is whole wherever it fits
  const refit = await ev(`(async () => {
    const v0 = VIEW, head = document.querySelector(".colmain > .ibhead"), sw = document.querySelector(".viewsw"), bad = [];
    for (let w = 380; w <= 1000; w += 20) {
      head.style.width = w + "px"; fitViewSw();
      for (const v of ["fit", "big", "list", "fit", "small"]) {
        setView(v);
        if (head.scrollWidth > head.clientWidth + 1) bad.push(w + ":" + v + ":over");
        const was = sw.classList.contains("compact"); fitViewSw();
        if (sw.classList.contains("compact") !== was) bad.push(w + ":" + v + ":stale");
      }
    }
    head.style.width = ""; setView(v0); fitViewSw(); return bad.join() || "ok"; })()`, "switch refit");
  if (refit !== "ok") errors.push("view switch refit (PANE-7): " + refit);
  // PANE-8: − / + step through the cards' sizes and the list's densities, off at the ends and where there is no size;
  // the cards' button comes back to the size last used
  const zoom = await ev(`(async () => {
    const v0 = VIEW, l0 = LIST_SIZE, out = [];
    setView("big"); zoomView(1); out.push(VIEW); zoomView(1); out.push(VIEW, $("vMore").disabled);
    zoomView(-1); zoomView(-1); zoomView(-1); out.push(VIEW, $("vLess").disabled);
    out.push(document.querySelector("#vMosaic").classList.contains("on"));
    pickView("list"); out.push(document.querySelector("#vMosaic").classList.contains("on"));
    pickView("mosaic"); out.push(VIEW);
    pickView("list"); await new Promise(r => setTimeout(r, 400)); const probe = el("div", {class: "card v-list", text: "probe"}); $("lSess").append(probe); const h = () => probe.getBoundingClientRect().height;
    for (let i = 0; i < 3 && LIST_SIZE !== "m"; i++) zoomView(LIST_SIZE === "s" ? 1 : -1);
    const m = h(); zoomView(1); const l = h(); out.push(LIST_SIZE, document.documentElement.dataset.list, l > m);
    zoomView(-1); zoomView(-1); out.push(LIST_SIZE, h() < m);
    for (let i = 0; i < 3 && LIST_SIZE !== l0; i++) zoomView(LIST_SIZES.indexOf(l0) > LIST_SIZES.indexOf(LIST_SIZE) ? 1 : -1);
    probe.remove(); pickView("fit"); out.push(document.querySelector(".vzoom").classList.contains("off"));
    setView(v0); return out.join(); })()`, "view size");
  if (zoom !== "huge,huge,true,small,true,true,false,small,l,l,true,s,true,true") errors.push("view size (PANE-8): " + zoom);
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
        && (!PRS || JSON.stringify(own.prs.get(id) || []) === JSON.stringify(sessionPrs(id)))));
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
  if (pw !== '{"now":["term"],"wait":["appbusy"],"app":["app"],"stay":["ide","kept"]}') errors.push("close all groups (S-20, #252, AG-3a): " + pw);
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
  // PANE-8 (#196): a size is the cards' least width: one card takes the row, two share it, in every size of the cards
  const share = await ev(`(async () => {
    const v0 = VIEW, box = $("lSess"), out = [], pad = () => parseFloat(getComputedStyle(box).paddingLeft) + parseFloat(getComputedStyle(box).paddingRight);
    for (const v of ["small", "big", "huge"]) {
      setView(v); await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));  // the view draws the cards anew
      const others = [...box.children]; others.forEach(c => c.style.display = "none");
      const probes = [0, 1].map(i => el("div", {class: "card v-" + v, text: "probe " + i})); box.append(...probes);
      const wide = box.clientWidth - pad(), gap = parseFloat(getComputedStyle(box).columnGap) || 0;
      probes[1].style.display = "none"; const one = probes[0].getBoundingClientRect().width;
      probes[1].style.display = ""; const two = probes[0].getBoundingClientRect().width + probes[1].getBoundingClientRect().width + gap;
      const row = probes[0].getBoundingClientRect().top === probes[1].getBoundingClientRect().top;
      if (Math.abs(one - wide) > 2) out.push(v + ": one card " + Math.round(one) + " of " + Math.round(wide));
      if (row && Math.abs(two - wide) > 2) out.push(v + ": two cards " + Math.round(two) + " of " + Math.round(wide));
      probes.forEach(p => p.remove()); others.forEach(c => c.style.display = "");
    }
    setView(v0); return out.join("; ") || "ok"; })()`, "cards share the row");
  if (share !== "ok") errors.push("cards share the row (PANE-8, #196): " + share);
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
  // PANE-2: Sessions hidden, then shown again, in every view: the cards (or the map) come back with their size
  for (const v of ["huge", "big", "small", "list", "fit", "map"]) {
    await ev(`setView("${v}"); setPanes(["sessions","recaps","archive"])`, "hide sessions " + v); await sleep(300);
    await ev(`setPanes(defaultsOff)`, "show sessions " + v); await sleep(400);
    const back = await ev(`(() => { const n = document.querySelector("#lSess > *"); if (!n) return "none"; const r = n.getBoundingClientRect(); return r.width > 0 && r.height > 0 || JSON.stringify(r); })()`, "sessions back " + v);
    if (back !== true && back !== "none") errors.push(`sessions back in ${v} (PANE-2): ${back}`);
  }
  await ev(`setView("big")`, "view back");
  // PANE-3: Your turn: every waiting session, the count's too: first their own questions and permissions, then those
  // waiting for an object of their card with its reason; the longest waiting first in each; none: one line
  const turn = await ev(`(async () => {
    const now = Date.now() / 1000, mk = (id, label, ago, text) => ({entry: {id, title: id, last_text: text}, name: id, lane: "me", label, status_since: now - ago});
    const pr = {code: "pr_waits", arg: "#5: changes requested"};
    renderTurn([mk("new", {code: "permission"}, 60, "Run it?"), mk("pr", pr, 900, ""), mk("old", {code: "question"}, 600, "Which one?")]);
    const rows = [...document.querySelectorAll("#lTurn .tr-row")].map(r => r.querySelector(".tr-n").textContent + ":" + (r.querySelector(".tr-q") || {}).textContent);
    const want = ["old:Which one?", "new:Run it?", "pr:" + labelText(pr)].join();
    const n = $("nTurn").textContent;
    // a session that waits for an object's news: "Hand over" gives it, once a state; a plain click only goes
    const sent = [], g0 = goTo; goTo = s => { sent.push("go " + s.entry.id); return Promise.resolve(); };
    const obj = {...mk("obj", pr, 30, ""), via: {sig: "pr:x:1", ask: sid => (sent.push("ask " + sid), true)}};
    renderTurn([obj]); const r0 = () => $("lTurn").querySelector(".tr-row");
    r0().click(); r0().querySelector(".rs-hand").click();
    await new Promise(r => setTimeout(r, 30)); sent.push(r0().querySelector(".rs-handed") ? "handed" : "not");
    r0().dispatchEvent(new MouseEvent("click", {bubbles: true, metaKey: true})); goTo = g0; RS_SENT.delete("t:pr:x:1");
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
  const wantMenus = {focusKept: "closed|icon rs-dots@Second|-", opened: `open|${item1}|Second`, arrows: `open|${item1}|Second`, redrawn: `open|${item1}|Second`,
    escaped: "closed|icon rs-dots@Second|-", scrolled: `open|${item1}|Second|4`, gone: "closed", hover: [w1, w1, true].join(), ...(held.after30 ? {after30: held.after30.replace(/^closed/, "open (30 s)")} : {})};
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
    type("web#12"); await wait(300); out.push([...document.querySelectorAll("#lNeeds .rs-title")].map(x => x.textContent).join());
    type("zzz nothing"); await wait(300); out.push(document.querySelectorAll("#lNeeds .rs-row").length);
    inboxNeeds = w0;
    type("abc-7"); searchDone(); await wait(400); out.push($("q").value, $("qInfo").textContent, document.body.classList.contains("q-on"));
    $("qInfo").querySelector("button").click(); await wait(400); out.push($("q").value);
    clearSearch(); await wait(400); out.push($("qInfo").textContent);
    api = api0; archCard = card0; await loadArchive();
    return out.join(" / "); })()`, "archive and search");
  const wantFind = ":0,:0 / 0 / 0 243 / :100 / 1 / :0 / 0 / ab:100,abc-1:100 / for-abc-1 / true / true / older,newer / 0 /  / ↩ abc-7 / false / abc-7 / ";
  if (find !== wantFind) errors.push("archive and search (PANE-9, PANE-10): " + find + ", expected " + wantFind);
  }
  // REC-4: a long history folds by day
  const steps = await ev(`(() => {
    const now = Date.now() / 1000, day = k => rsDayStart(k, now) + (k ? 40000 : 1), sh = [];
    const mk = (n, k) => Array.from({length: n}, (_, i) => ({at: day(k) - i / 100, done: "s" + k + "." + i}));
    const box = $("lRecaps"), show = () => sh.push([...box.querySelectorAll(".rc-earlier > *")].map(n => n.classList.contains("rc-e") ? "." : n.textContent).join(""));
    const day0 = Array.from({length: 11}, (_, i) => ({at: rsDayStart(0, now) + 0.5 - i / 100, done: "t" + i}));
    const draw = earlier => { box.dataset.sig = ""; RC_OPEN.add("rx"); renderRecaps([{sid: "rx", name: "X", task: "a", done: "b", next: "c", at: now, live: false, earlier}], []); show(); };
    draw([...day0, ...mk(3, 1), ...mk(2, 2)]);
    const btn = i => { box.querySelectorAll(".rc-fold")[i].click(); show(); };
    btn(0); btn(1); btn(0);
    RC_DAYS.clear(); draw([...mk(2, 1), ...mk(2, 2)]); btn(0);
    const n = box.querySelector(".rc-history").textContent === t("rcHistory", 4) ? "4" : "missing";
    RC_OPEN.delete("rx"); RC_DAYS.clear(); renderRecaps([], []);
    const d2 = rsDay(2, now); return sh.map(x => x.replaceAll(rsDay(1, now), "Y").replaceAll(d2, "D")).join(" / ") + " / " + n; })()`, "recap steps");
  const wantSteps = "........▸+3▸Y3▸D2 / ...........▾−3▸Y3▸D2 / ...........▾−3▾Y3...▸D2 / ........▸+3▾Y3...▸D2 / ▾Y2..▾D2.. / ▸Y2▾D2.. / 4";
  if (steps !== wantSteps) errors.push("recap steps (REC-4): " + steps + ", expected " + wantSteps);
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
      [...w.querySelectorAll("button")].find(b => b.textContent === t("qwWrite")).click();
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
        h: [...b.querySelectorAll("h4.s-h")].map(x => x.textContent), prompt: !!b.querySelector(".sx-prompt"), where: !!b.querySelector(".sx-where"), cols: [...b.querySelectorAll(".sx-where th")].map(x => x.textContent).filter(Boolean).join("+"),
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
  // column and hides its Advanced; on again, all back
  const clOff = await ev(`(() => { const was = [clone(SWORK.codex), clone(SWORK.claude)]; setP(SWORK, "codex.on", false); delete SWORK.claude; STAB = "sessions"; drawSettings();
      const cb = () => document.getElementById("sxOn_claude"), adv = () => [...document.querySelectorAll("#sBody details.s-adv summary")].some(x => x.textContent === t("advancedOf", t("agName_claude")));
      const last = cb().disabled && cb().closest("td").title === t("sxLastOn") && cb().checked;
      document.getElementById("sxCodexOn").click(); const free = !cb().disabled;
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
            $("rcRead").getBoundingClientRect().right > r.right+1 || $("panel-recaps").getBoundingClientRect().right > innerWidth)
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
  // PANE-3: a question in Your turn is one line (with …); clipped text fades by a
  // mask in every theme, so no band of another colour lies over it
  const looks = await ev(`(() => {
    const out = [], q = el("div", {class: "tr-row tr-obj"}, el("span", {class: "tr-q", text: "x ".repeat(400)})), t = el("div", {class: "text clipped", text: "y"});
    $("lTurn") ? $("lTurn").append(q) : document.body.append(q); document.body.append(t);
    for (const th of THEMES) { applyTheme(th); const qs = getComputedStyle(q.firstChild), ts = getComputedStyle(t);
      if (qs.whiteSpace !== "nowrap" || qs.textOverflow !== "ellipsis" || q.firstChild.clientHeight > 24) out.push(th + ":turn");
      if (!/gradient/.test(ts.maskImage || ts.webkitMaskImage || "")) out.push(th + ":mask"); }
    q.remove(); t.remove(); applyTheme("aurora"); return out.join() || "ok"; })()`, "one line, fade");
  if (looks !== "ok") errors.push("Your turn one line / clipped fade: " + looks);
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
  await sleep(500);
  sock.close();
  console.log(`views, ${tabs.length} settings tabs, themes, the task picker: ${errors.length ? errors.length + " errors" : "no errors"}`);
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
