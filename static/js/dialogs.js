import Objects from "./state/objects.js";
import Session from "./state/session.js";
import {UP} from "./commands.js";
import {AGENT_NAMES, I18N, LANG, applyStatic, setLang, t} from "./i18n.js";
import {CFG, setCfg} from "./cfg.js";
import {$, COLORS, api, chipMenu, el, every, gi, icon, prLabel, taskId, toast} from "./util.js";
import {PROPS, applyProps, askInApp, collapseAll, goTo, opApi, openLabels, openProps, openSession, openingMsg, queued} from "./sessions.js";
import {cloneGo, hhmm, isCmd, loadCal, loadFeeds, loadMail, loadPrs, renderPrs, teamsWrite} from "./inbox.js";
import {NODES, applySections, checkSources, fitViewSw, loadArchive, paceLoop, paintViewBtns, pickView, redraw, refresh,
  runSearch, setQBack, setSide, viewMenu} from "./board.js";
import {FRONT, LAST, setFront} from "./page.js";
import {SEARCH, qHit, qWords} from "./query.js";

// dialogs
function wireClose() { document.querySelectorAll("[data-close]").forEach(b => b.onclick = () => b.closest("dialog").close()); }
async function loadProjects() {
  const ps = await api("/api/projects");
  $("projList").replaceChildren(...ps.map(p => el("option", {value: p})));
}
// one "new session" button: the task picker (with "blank, no task" in it), or the blank form when no picker is configured
const openBlank = () => { $("nCwd").value = ""; $("nName").value = ""; $("nPrompt").value = ""; $("nPlace").checked = true; $("nGo").dataset.key = ""; $("nGo").dataset.agent = ""; newSum(); $("dNew").showModal(); };
// AG-8 (#431): hand a session to another agent: a new session of that agent in the same folder, with a text the user
// edits first (what it was about, where it stopped, its history's file); nothing goes until "Start"
function handOver(s, to) {
  const e = s.entry || s, from = AGENT_NAMES[s.agent || e.agent] || "Claude", name = Session.name(s);
  const lines = [t("hoIntro", from, name), "",
    (s.focus || e.first_prompt) ? t("hoTask") + " " + (s.focus || e.first_prompt).trim().slice(0, 600) : null,
    e.branch ? t("hoBranch") + " " + e.branch : null,
    (e.away || e.last_text) ? t("hoLast") + " " + (e.away || e.last_text).trim().slice(0, 1200) : null,
    e.path ? t("hoLog") + " " + e.path : null];
  $("nCwd").value = s.registry_cwd || e.cwd || ""; $("nPlace").checked = !$("nCwd").value; $("nName").value = name;
  $("nPrompt").value = lines.filter(x => x !== null).join("\n"); $("nGo").dataset.key = ""; $("nGo").dataset.agent = to;
  newSum(); $("dNew").showModal();
}
// S-19: before a session opens, what it will be: where (its own new place, or a folder), its name, what it starts with
function firstLine(x, n = 90) { const l = (x || "").trim().split("\n")[0]; return l.length > n ? l.slice(0, n - 1) + "…" : l; }
function newSum() {
  const where = $("nPlace").checked ? t("sumPlace") : $("nCwd").value.trim() ? t("sumDir", homeShort($("nCwd").value.trim())) : t("sumNoDir");
  const bits = [$("nGo").dataset.agent ? t("sumAgent", AGENT_NAMES[$("nGo").dataset.agent] || $("nGo").dataset.agent) : null, where, $("nName").value.trim() ? t("sumName", $("nName").value.trim()) : null, $("nPrompt").value.trim() ? t("sumStart", firstLine($("nPrompt").value)) : t("sumEmpty")];
  $("nSum").replaceChildren(...bits.filter(Boolean).map(b => el("div", {text: b})));
}
function jiraSum() {
  const w = document.querySelector('input[name="jWhere"]:checked'), lbl = w && w.closest(".where-opt");
  const where = !w ? "" : w.value === "other" ? ($("jCwd").value.trim() ? t("sumDir", homeShort($("jCwd").value.trim())) : t("sumNoDir"))
    : (lbl.querySelector("b").textContent + (lbl.querySelector(".where-detail") ? ": " + lbl.querySelector(".where-detail").textContent : ""));
  const also = [...document.querySelectorAll(".j-also:checked")].map(x => x.value).concat((($("jAlsoMore") || {}).value || "").split(/[\s,]+/).filter(Boolean));
  const bits = [where, t("sumTask", $("jGo").dataset.key || "") + (also.length ? " + " + also.join(", ") : ""), $("jExtra").value.trim() ? t("sumStart", firstLine($("jExtra").value)) : null];
  $("jSum").replaceChildren(...bits.filter(Boolean).map(b => el("div", {text: b})));
}
// AG-8 (#466): one control for a new session and its agent: "+ Claude session" with ▾, whose menu switches who takes
// new work (the same setting as Settings → Agents and sessions); nothing beside it looks like a filter of the list. A
// session already there keeps its own agent whatever this says. With one agent on: "+ session", no ▾
async function setAgent(a) {
  if (a === CFG.agent) return;
  try { await api("/api/agent", {agent: a}); setCfg(await api("/api/config")); paintAgentSw(); toast(t("agentNow", t("agName_" + CFG.agent))); }
  catch (x) { toast(x.message); }
}
function paintAgentSw() {
  const on = (CFG && CFG.agents_on) || ["claude"], two = on.length > 1, b = $("bNew"), more = $("bNewAgent");
  b.dataset.i18n = two ? "newSessionOf" : "newSession"; b.textContent = t(b.dataset.i18n);
  more.hidden = !two; $("newSplit").classList.toggle("split", two);
  more.title = t("h_agent"); more.setAttribute("aria-label", t("fAgent"));
  more.onclick = ev => { ev.stopPropagation(); chipMenu(more, [{head: t("fAgent")},
    ...on.map(a => [el("span", {class: "pm-i"}, el("span", {class: "pm-check"}, a === CFG.agent ? gi("ok") : ""), t("agName_" + a)), () => setAgent(a)])]); };
  fitViewSw();
}

// ---- task picker: groups from the config ("picker") -> go to the task's session or create one
let TASKS = null;
const CAT = {done: "var(--done)", indeterminate: "var(--busy)", new: "var(--muted)"};
function showList(on) {
  $("jList").style.display = on ? "" : "none"; $("jKey").style.display = on ? "" : "none";
  $("jInfo").style.display = on ? "none" : ""; $("jGo").style.display = on ? "none" : ""; $("jBack").style.display = on ? "none" : "";
}
async function loadTasks(force) {  // force: read the trackers anew, quietly, over what is shown
  if (!force || !TASKS) $("jSub").textContent = t("loading");
  try { TASKS = await api("/api/tasks" + (force ? "?force=1" : "")); if ($("dJira").open) renderTasks(); }
  catch (x) { if (!force) { $("jSub").textContent = ""; toast(x.message); } }
}
function sessAction(ss) {
  return () => openSession(ss).then(ok => ok !== false && $("dJira").close());
}
function taskRow(task) {  // #584: `t` is the page's words; a task named t hid it, and a row with a menu threw
  const best = task.sessions[0];
  const main = best ? sessAction(best) : Objects.of({...task, type: "issue"}).issue ? () => openCreate(task.key, task._g) : () => startTask(task);
  const extra = [...task.sessions.slice(1), ...task.mentions];
  const row = el("div", {class: "pk-row", tabindex: 0, onclick: ev => { if (!ev.target.closest("button,a,details")) main(); },
                         onkeydown: ev => { if (ev.key === "Enter" && ev.target === ev.currentTarget) main(); }},
    el("span", {class: "pk-st", text: task.status, style: "color:" + (CAT[task.category] || "var(--muted)")}),
    el("a", {class: "pk-key", href: task.url, target: "_blank", text: task.key}),
    el("span", {class: "pk-sum", text: task.summary, title: task.summary}),
    el("span", {class: "pk-act"},  // what a click on the row does: its session (a dot in its color and its name), or create one
      best ? el("button", {class: "pk-ses" + (best.live ? "" : " gone"), title: best.live ? t("goLiveTip") : t("resumeArchTip"), onclick: main},
                 el("span", {class: "pk-dot", style: "background:" + (COLORS[best.color] || "var(--muted)")}), (best.live ? "" : "↻ ") + (Session.name(best) || t("session")))
           : el("button", {class: "pk-new", text: t("create"), onclick: main}),
      extra.length || best ? el("details", {class: "pk-more", ontoggle: placeMenu}, el("summary", {title: t("cardMenuTip")}, gi("dots")),
        el("div", {class: "pk-menu"},
          best ? el("button", {text: t("newSessionItem"), onclick: () => openCreate(task.key, task._g)}) : null,
          extra.map(ss => el("button", {text: (ss.live ? "→ " : "↻ ") + Session.name(ss) +
            (task.mentions.includes(ss) ? t("mentions") : ""), onclick: sessAction(ss)})),
          task.n_mentions > task.mentions.length ? el("span", {class: "meta", text: t("mentionedMore", task.n_mentions - task.mentions.length)}) : null))
        : el("span", {class: "pk-more-sp"})));  // no menu: its room kept, so the buttons line up
  if (best && best.live && best.color) row.style.boxShadow = "inset 3px 0 0 " + (COLORS[best.color] || best.color);
  row.dataset.hay = (task.key + " " + task.summary + " " + task.status + " " + task.sessions.map(x => x.name).join(" ")).toLowerCase();
  return row;
}
// the "⋯" menu floats over the dialog (fixed position), so it is never clipped by the scrolling list
function placeMenu(ev) {
  const d = ev.target;
  if (!d.open) return;
  document.querySelectorAll("#dJira details.pk-more[open]").forEach(o => { if (o !== d) o.open = false; });
  const r = d.querySelector("summary").getBoundingClientRect(), m = d.querySelector(".pk-menu");
  m.style.right = Math.max(8, innerWidth - r.right) + "px";
  m.style.top = m.style.bottom = "";
  if (r.bottom + m.offsetHeight + 8 > innerHeight) m.style.bottom = (innerHeight - r.top + 2) + "px";
  else m.style.top = (r.bottom + 2) + "px";
}
function closeMenus(ev) {
  document.querySelectorAll("#dJira details.pk-more[open]").forEach(o => { if (!ev || !o.contains(ev.target)) o.open = false; });
}
function startTask(it) {  // a GitHub or Linear task: the board finds its folder, or asks for one
  opApi("/api/tasks/start", {src: it.src, key: it.key, url: it.url, summary: it.summary, repo: it.repo, slug: it.slug}, {kind: "new", title: it.key + " " + (it.summary || "")}).then(r => {
    if (r.result === "choose_dir") { $("dJira").close(); $("nCwd").value = ""; $("nPlace").checked = true; $("nGo").dataset.key = r.key || ""; $("nName").value = r.name || ""; $("nPrompt").value = r.text; newSum(); $("dNew").showModal(); toast(t("needDir")); return; }
    $("dJira").close();
    if (r.result === "in_app") return askInApp(r);
    toast(openingMsg());
  }).catch(x => toast(x.message));
}
function groupTitle(g) {  // a group without its own title: what it shows, and where
  const a = g.auto || {};
  const what = a.show === "sprint" ? (a.source === "linear" ? t("tshow_cycle") : a.source === "github" ? (a.sprint && a.sprint !== "—" ? a.sprint : t("tshow_iteration", "—")) : t("tshow_sprint", a.sprint || "—")) : t("tshow_" + (a.show || "mine"));
  const where = a.show === "sprint" ? (a.source === "linear" ? a.team : a.source === "github" ? a.where : t("tshowBoard", a.board)) : a.where;
  return [what, where].filter(Boolean).join(" · ");
}
function renderTasks() {
  if (!TASKS) return;
  const title = g => { const x = g.title; return x && typeof x === "object" ? (x[LANG] || x.en || Object.values(x)[0]) : x || groupTitle(g); };
  // issues with a live session of their own go to "In progress" on top and leave their groups
  const seen = new Set(), active = [];
  for (const g of TASKS.groups) for (const i of g.issues)
    if (i.sessions[0] && i.sessions[0].live && !seen.has(taskId(i))) { seen.add(taskId(i)); active.push({...i, _g: g}); }
  const groups = [...(active.length ? [[t("inProgress"), active, null]] : []),
    ...TASKS.groups.map(g => [title(g), g.issues.filter(i => !seen.has(taskId(i))).map(i => ({...i, _g: g})), g.url])];
  // a blank session, no task, is the list's first row (Enter on an empty filter takes it); a group with nothing in it is left out
  const blank = el("div", {class: "pk-row pk-blank", tabindex: 0, onclick: () => { $("dJira").close(); openBlank(); },
    onkeydown: ev => { if (ev.key === "Enter") { $("dJira").close(); openBlank(); } }}, el("span", {class: "pk-sum", text: "＋ " + t("blankSession")}));
  blank.dataset.hay = "";
  const full = groups.filter(([, items]) => items.length);
  $("jList").replaceChildren(blank, ...(!full.length ? [el("div", {class: "empty", text: groups.length ? t("none") : t("noPicker", CFG.config_path)})]
    : full.map(([title, items, url]) => el("section", {class: "pk-grp"},
      el("div", {class: "pk-gh"}, url ? el("a", {href: url, target: "_blank", text: title}) : title, el("span", {class: "n", text: items.length})),
      items.map(taskRow)))));
  const n = [...new Map(TASKS.groups.flatMap(g => g.issues).map(i => [taskId(i), i])).values()];
  $("jSub").textContent = t("tasksCount", n.length, n.filter(x => x.sessions.length).length) + (TASKS.errors.length ? " · " + t("errors", TASKS.errors.join("; ")) : "");
  filterTasks();
}
function filterTasks() {
  const q = $("jKey").value.trim().toLowerCase();
  document.querySelectorAll("#jList .pk-row").forEach(r => r.style.display = !q || (r.dataset.hay && q.split(/\s+/).every(w => r.dataset.hay.includes(w))) ? "" : "none");
  document.querySelectorAll("#jList .pk-grp").forEach(g => g.style.display = [...g.querySelectorAll(".pk-row")].some(r => r.style.display !== "none") || !q ? "" : "none");
}
function whereOpt(mode, title, detail, checked) {
  const id = "jw-" + mode;
  return el("label", {class: "where-opt", for: id},
    el("input", {type: "radio", name: "jWhere", id, value: mode, ...(checked ? {checked: ""} : {})}),
    el("span", {}, el("b", {text: title}), detail ? el("div", {class: "meta where-detail", text: detail}) : null));
}
function homeShort(p) { return (p || "").replace(/^\/Users\/[^/]+|^\/home\/[^/]+/, "~"); }
function renderWhere(w) {  // S-4: its own place, or my project as it is (S-5: never changed), or another folder of mine
  const src = w.source ? t("src_" + w.source) + (w.pr ? " " + prLabel(w.pr) : "") : "";
  const opts = [];
  if (w.place) opts.push(whereOpt("place", t("whereWorktree"), homeShort(w.place) + (w.place_exists ? " · " + t("wherePlaceHas") : "") +
    (w.repo ? " · " + t("whereAdds", w.repo) + " · " + (w.branch ? w.branch : t("whereDetached")) : ""), w.mode === "place" || !w.project));
  if (w.project) opts.push(whereOpt("project", t("whereClone"), homeShort(w.project) + (src ? " · " + src : "") +
    (w.busy ? " · " + t("whereBusy", w.busy) : ""), w.mode === "project"));
  const other = el("input", {id: "jCwd", list: "projList", placeholder: "~/…"});
  other.onfocus = () => { $("jw-other").checked = true; };
  opts.push(el("label", {class: "where-opt", for: "jw-other"},
    el("input", {type: "radio", name: "jWhere", id: "jw-other", value: "other", ...(opts.length ? {} : {checked: ""})}),
    el("span", {}, el("b", {text: t("whereOther")})), other));
  $("jWhere").replaceChildren(...opts);
}
function renderAlso(related) {  // S-9: the issue's pull requests (on by default) and any other keys, worked on in the same session
  const more = el("input", {id: "jAlsoMore", placeholder: t("jAlsoPh")});
  $("jAlso").replaceChildren(...related.map(r => el("label", {class: "where-opt"},
    el("input", {type: "checkbox", class: "j-also", value: r.key, checked: ""}), el("span", {}, el("b", {text: r.title})))), more);
}
async function openCreate(key, group) {
  // #242: the dialog opens at once with what the list already knows (key, summary); where the work goes and the rest
  // come when the server answers; what the user types meanwhile stays
  $("jGo").dataset.model = (group && group.model) || ""; $("jGo").dataset.effort = (group && group.effort) || "";
  const ask = openCreate.n = (openCreate.n || 0) + 1;
  const known = TASKS && TASKS.groups.flatMap(g => g.issues).find(i => i.key === key);
  $("jIssue").textContent = key + (known && known.summary ? "\n" + known.summary : "");
  $("jWhere").replaceChildren(el("div", {class: "meta j-finding", text: t("jFinding")}));
  renderAlso([]); $("jExtra").value = ""; $("jGo").dataset.src = ""; $("jGo").dataset.key = key; $("jGo").disabled = true; jiraSum();
  showList(false);
  if (!$("dJira").open) { $("dJira").showModal(); loadTasks(false); }  // called from the global search
  try {
    const i = await api("/api/jira?key=" + encodeURIComponent(key));
    if (ask !== openCreate.n || !$("dJira").open) return;  // closed, or another task opened meanwhile
    $("jIssue").textContent = `${i.key} · ${i.type} · ${i.status}${i.assignee ? " · " + i.assignee : ""}\n${i.summary}` +
      (i.notes.length ? "\n\n" + t("fromEarlier") + "\n" + i.notes.join("\n") : "");
    renderWhere(i.where || {}); renderAlso(i.related || []); $("jGo").dataset.key = i.key; $("jGo").disabled = false; jiraSum();
  } catch (x) {
    if (ask !== openCreate.n) return;
    $("jWhere").replaceChildren(el("div", {class: "meta j-finding", text: x.message}));
    toast(x.message);
  }
}
// what is known shows at once, and the trackers are read anew behind it: no button to refresh
function openPicker() { $("jKey").value = ""; showList(true); $("dJira").showModal(); $("jKey").focus(); if (TASKS) { renderTasks(); loadTasks(true); } else loadTasks(false).then(() => loadTasks(true)); }


let closing = null, closeNote = null;
// S-17: the note for later: what the whole session did, written by the recaps' model as the dialog opens; recaps off:
// Claude Code's own "where it stopped". What the user typed meanwhile is never replaced.
const recapNote = r => !r || !(r.task || (r.done || []).length || r.left) ? "" : [r.task ? t("rcTask") + " " + r.task : "",
  (r.done || []).length ? t("rcDone") + "\n" + r.done.map(x => "- " + x).join("\n") : "", r.left ? t("rcNext") + " " + r.left : ""].filter(Boolean).join("\n");
function openClose(s) {
  let ct = "1"; try { ct = localStorage.getItem("mc.closeTab") ?? "1"; } catch (_) {}
  $("cTab").checked = ct !== "0";
  closing = s; $("cName").textContent = Session.name(s);
  const e = s.entry, box = $("cNote");
  // S-17: while the note is written the field is shut and covered by the wait, with its seconds; "Write it myself"
  // stops waiting and opens the field
  box.value = ""; box.placeholder = ""; box.readOnly = true; $("cWait").hidden = false;
  const t0 = Date.now(), tick = () => { $("cWaitS").textContent = Math.floor((Date.now() - t0) / 1000) + " " + t("s"); };
  tick(); clearInterval(openClose.tm); openClose.tm = setInterval(tick, 500);
  let mine = false;
  const open = () => { clearInterval(openClose.tm); $("cWait").hidden = true; box.readOnly = false; closeNote = null; };
  $("cSelf").onclick = () => { mine = true; open(); box.value = e.away || ""; box.focus(); };
  closeNote = api("/api/close_note", {sid: e.id}).catch(() => ({})).then(r => {
    if (closing !== s || mine || !$("dClose").open) return;
    box.value = recapNote(r) || e.away || ""; open();
  });
  $("cBg").textContent = s.bg && s.bg.length ? t("bgWillStop", s.bg.length) : "";
  $("cGo").disabled = false;
  $("dClose").showModal();
}


let qT;  // the archive's search waits for the typing to pause
const clearSearch = () => { $("q").value = ""; $("q").oninput(); };
const searchDone = () => { setQBack($("q").value.trim()); clearSearch(); };  // the search took the user somewhere (PANE-9)
// a search is a way to get somewhere: once a found item is acted on (go to or resume a session, create one, open
// a link), the board shows everything again. Expanding a card, "+N", "⋯", ✕ and mail actions keep the search,
// so several found items can be handled one after another
function wireSearchKeys() {
  document.querySelector("main").addEventListener("click", ev => {
    if (!qWords().length || ev.target.closest("summary")) return;
    const b = ev.target.closest("a[target=_blank], button, .pk-row");
    const go = b && (b.matches("a, .pk-row, button.primary") || /^[→↻]/.test(b.textContent) || [t("create"), t("goTo")].includes(b.textContent));
    if (go) setTimeout(searchDone);  // after the click's own handler has run
  }, true);
  document.addEventListener("keydown", ev => {  // "/" jumps to the search, as on GitHub; 1 2 switch the view, \\ the right column
    const free = !ev.target.closest("input,textarea,select,[contenteditable]") && !document.querySelector("dialog[open]") && !ev.metaKey && !ev.ctrlKey && !ev.altKey;
    if (free && ["1", "2"].includes(ev.key)) { ev.preventDefault(); pickView(["board", "map"][+ev.key - 1]); return; }  // PANE-7
    if (free && ev.key === "\\") { ev.preventDefault(); setSide(document.documentElement.dataset.side === "off"); return; }
    if (((free && ev.key === "/") || (isCmd(ev) && ev.key.toLowerCase() === "k")) && !document.querySelector("dialog[open]")) {
      ev.preventDefault(); UP.openFind();
    }
  });
}

const setHdr = () => document.documentElement.style.setProperty("--hdr", document.querySelector("header").offsetHeight + "px");
function wireHeader() {
  setHdr(); window.addEventListener("resize", setHdr); new ResizeObserver(setHdr).observe(document.querySelector("header"));
  document.addEventListener("fullscreenchange", () => { const on = !!document.fullscreenElement;
    $("bFull").replaceChildren(icon(on ? "min" : "max")); $("bFull").title = t(on ? "exitFullScreen" : "fullScreen"); });
  for (const b of document.querySelectorAll(".viewsw button")) b.onclick = () => b.parentElement.classList.contains("compact") ? viewMenu(b) : pickView(b.dataset.view);
}
// power: close every session (busy ones once Claude finishes) and open them all again later, in their tab order
function renderPower(po, nLive, pon) {
  const b = $("bPower");
  // by the sessions' title, in words: it closes the sessions (and can open them again), it does not switch the board off;
  // while they are switched off, the bar under the title has "Switch on"
  b.replaceChildren(icon("power"), el("span", {text: t("powerOffLbl")})); b.title = t("powerOffTip"); b.setAttribute("aria-label", t("powerOffLbl"));
  b.hidden = !!po || !nLive;
  const bar = $("powerBar");
  bar.hidden = !po && !pon;
  if (!po && pon) return bar.replaceChildren(...powerOutcome(pon));
  if (!po) return bar.replaceChildren();
  const closing = (po.closing || []).length;
  bar.replaceChildren(...[el("span", {class: "pb-what", text: t("powerBar", po.sessions.length, hhmm(new Date(po.ts * 1000)))}),
    closing ? el("span", {class: "pb-closing", text: t("powerClosing", closing)}) : null,  // replaceChildren would print a null
    el("span", {class: "pb-btns"}, el("button", {class: "primary", text: t("powerOn"), onclick: powerOn}),
      el("button", {text: t("powerForget"), title: t("powerForgetTip"), onclick: () => api("/api/power_forget", {}).then(() => refresh()).catch(x => toast(x.message))}))].filter(Boolean));
}
// S-19: what became of each session switched on: opened, still waiting its turn, or failed (why, and "Open it" again,
// which asks how to make its folder again when it is gone)
function powerOutcome(pon) {
  const its = pon.items || [], by = k => its.filter(x => x.state === k);
  const failed = by("failed"), waiting = by("waiting").length;
  return [el("span", {class: "pb-what", text: t("powerOnBar", by("opened").length, its.length)}),
    waiting ? el("span", {class: "pb-closing", text: t("powerOnWaiting", waiting)}) : null,
    ...failed.map(x => el("span", {class: "pb-fail"}, el("b", {text: x.name}), " " + (x.why === "gone" ? t("powerOnGone") : x.why === "app" ? t("powerOnApp") : x.why === "unknown" ? t("powerOnUnknown") : x.why ? t("powerOnErr", x.why) : t("powerOnFailed")) + " ",
      el("button", {class: "mini-btn", text: t("powerOnRetry"), onclick: () => openSession({sid: x.sid, live: false, name: x.name})}))),
    el("span", {class: "pb-btns"}, waiting ? null : el("button", {text: t("powerOnOk"), onclick: () => api("/api/power_on_seen", {}).then(() => refresh()).catch(x => toast(x.message))}))].filter(Boolean);
}
function powerOn() { api("/api/power_on", {}).then(r => { toast(t("powerOnDone", r.n)); setTimeout(refresh, 2000); }).catch(x => toast(x.message)); }
// S-19: before closing them all, what becomes of each: closes now, closes when Claude finishes, stays open (in the app)
function powerGroups(live) {
  const name = Session.name;  // S-22
  const g = {now: [], wait: [], proc: [], app: [], stay: []};  // S-20: one in the Claude app leaves the board, the app keeps it
  // AG-3: the server's answer (power), the one the power switch closes by: a Codex session stays (CX-21)
  // S-19a (#599): one that waits on a process is asked about apart, with what it waits for
  for (const s of live) {
    const k = !s.power ? "stay" : s.lane === "busy" || queued(s).length ? "wait" : s.lane === "wait" ? "proc" : s.power === "leave" ? "app" : "now";
    g[k].push(k === "proc" && s.label && s.label.arg ? name(s) + " — " + s.label.arg : name(s));
  }
  return g;
}
function powerAsk(live) {
  const g = powerGroups(live), n = g.now.length + g.wait.length + g.proc.length + g.app.length;
  let procs = "wait";  // S-19a (#599): wait for their processes, unless the user says stop them
  const choice = (v, label) => el("label", {class: "pw-opt"}, el("input", {type: "radio", name: "pwProcs", value: v, checked: v === procs ? "" : null,
    onchange: () => { procs = v; }}), " " + t(label));
  const procPart = g.proc.length ? el("div", {class: "pw-g pw-proc"}, el("div", {class: "pw-h", text: t("pw_proc", g.proc.length)}),
    el("ul", {}, ...g.proc.map(x => el("li", {text: x}))), choice("wait", "pwProcWait"), choice("stop", "pwProcStop")) : null;
  const part = (k, list) => list.length ? el("div", {class: "pw-g pw-" + k}, el("div", {class: "pw-h", text: t("pw_" + k, list.length)}),
    el("ul", {}, ...list.map(x => el("li", {text: x})))) : null;
  const d = el("dialog", {class: "pw-dlg", "aria-labelledby": "pwHeading"}, el("h3", {id: "pwHeading", text: t("powerOffLbl")}), part("now", g.now), part("wait", g.wait), procPart, part("app", g.app), part("stay", g.stay),
    el("p", {class: "meta", text: t("powerOffLater")}),
    el("div", {class: "row"}, el("button", {text: t("cancel"), onclick: () => d.close()}),
      el("button", {class: "primary", text: t("powerOffGo", n), disabled: n ? null : "", onclick: () => { d.close();
        api("/api/power_off", {procs}).then(r => { toast(t("powerOffDone", r.n)); setTimeout(refresh, 2500); }).catch(x => toast(x.message)); }})));
  d.addEventListener("close", () => d.remove());
  document.body.append(d); d.showModal(); return d;
}
// the theme comes from the config ("theme": null | "light" | "dark"); the browser keeps a copy so the next load
// paints in it at once (see the script in <head>)
function applyTheme(th) {  // no theme in the config: Aurora
  if (!THEMES.includes(th)) th = "aurora";
  themeFonts(th);
  if (th === "system") delete document.documentElement.dataset.theme; else document.documentElement.dataset.theme = th;
  try { localStorage.setItem("mc.theme", th); } catch (_) {}
}
function themeDoc() {  // the board as it is now, without scripts, dialogs and motion: each preview shows it in one theme
  const css = "*, *::before, *::after { animation: none !important; transition: none !important; }";
  const fonts = ["/css/board.css", "/fonts/comic.css", "/fonts/poster.css"].map(f => `<link rel="stylesheet" href="${location.origin}${f}">`).join("");
  const body = document.body.cloneNode(true);
  body.querySelectorAll("script, dialog, #toast, .toast").forEach(x => x.remove());
  return {head: `<meta charset="utf-8"><base href="${location.origin}/">${fonts}<style>${css}</style>`, body: body.innerHTML,
    cls: document.body.className, view: document.documentElement.dataset.view || "", side: document.documentElement.dataset.side || "", off: document.documentElement.dataset.off || "",
    w: Math.max(window.innerWidth, 1000), h: Math.max(window.innerHeight, 640)};
}
function themePreview(th, doc) {  // a scaled copy of the board in the theme
  const W = 206, k = W / doc.w;
  const attrs = (th === "system" ? "" : ` data-theme="${th}"`) + (doc.view ? ` data-view="${doc.view}"` : "") + (doc.side ? ` data-side="${doc.side}"` : "") + (doc.off ? ` data-off="${doc.off}"` : "");
  const f = el("iframe", {class: "tp-frame", sandbox: "allow-same-origin", tabindex: "-1", "aria-hidden": "true", loading: "lazy",
    style: `width:${doc.w}px;height:${doc.h}px;transform:scale(${k})`});
  f.srcdoc = `<!doctype html><html${attrs}><head>${doc.head}</head><body class="${doc.cls}">${doc.body}</body></html>`;
  return el("div", {class: "tp-board", style: `width:${W}px;height:${Math.round(doc.h * k)}px`}, f);
}
// #chains: open the first chain graph (handy for screenshots)
function hashActions() {
  if (location.hash === "#chains" || location.hash === "#ungroup") setTimeout(() => document.querySelector('.chain button')?.click(), 2500);
  if (location.hash === "#props") setTimeout(() => LAST && LAST.live[0] && openProps(LAST.live[0]), 2500);
  if (location.hash.startsWith("#create=")) setTimeout(() => { openPicker(); openCreate(location.hash.slice(8)); }, 800);
  if (location.hash === "#tasks") setTimeout(() => openPicker(), 500);
  if (location.hash === "#ungroup") setTimeout(() => document.querySelector('.pipe-sub a')?.click(), 4000);
}
// CARD-14: a press of the mouse is let finish before the cards are drawn again, so the click it makes is not lost
let PRESSED = 0;
function wirePress() {
  addEventListener("pointerdown", () => { PRESSED = Date.now(); }, true);
  for (const k of ["pointerup", "pointercancel"]) addEventListener(k, () => setTimeout(() => { PRESSED = 0; }), true);  // after the click
}
const released = async () => { while (PRESSED && Date.now() - PRESSED < 1500) await new Promise(r => setTimeout(r, 30)); };

let TASKS_Q = null;  // loaded on the first search
async function searchTasks() {
  const w = qWords(), box = $("lTasksQ");
  if (!w.length) { $("tasksQ").style.display = "none"; SEARCH.tasks = 0; return; }
  // PANE-11 (#611): only an answer is kept (2 min); a failure is not, so the next search asks again
  let tasks = TASKS_Q;
  if (!tasks) { try { tasks = TASKS_Q = await api("/api/tasks"); setTimeout(() => TASKS_Q = null, 120e3); } catch (_) { tasks = null; } }
  if (qWords().join(" ") !== w.join(" ")) return;  // the search changed while the tasks loaded: that later call draws
  if (!tasks) {
    SEARCH.tasks = 0; $("nTasksQ").textContent = "0"; $("tasksQ").style.display = "";
    return box.replaceChildren(el("div", {class: "meta tasks-failed", text: t("tasksLoadFailed")}));
  }
  const seen = new Set(), found = [];
  for (const g of tasks.groups) for (const i of g.issues) {
    const how = qHit(i.key + " " + (i.url || ""), i.summary + " " + i.status + " " + i.sessions.map(x => x.name).join(" "));
    if (!seen.has(taskId(i)) && how) { seen.add(taskId(i)); found.push({...i, _g: g, _how: how}); }
  }
  found.sort((a, b) => b._how - a._how);
  const v = $("q").value.trim();
  const isKey = /^[A-Za-z][A-Za-z0-9]+-\d+$/.test(v) && !found.some(i => i.key === v.toUpperCase());
  const rows = found.slice(0, 15).map(taskRow);
  if (isKey) rows.unshift(el("div", {class: "pk-row", tabindex: 0, onclick: () => openCreate(v.toUpperCase())},
    el("span", {class: "pk-st"}), el("b", {class: "pk-key", text: v.toUpperCase()}), el("span", {class: "pk-sum meta", text: t("keyOpenTip")}),
    el("span", {class: "pk-act"}, el("button", {text: t("create")}))));
  if (found.length > 15) rows.push(el("div", {class: "meta", text: t("moreFound", found.length - 15)}));
  SEARCH.tasks = found.length + (isKey ? 1 : 0);
  $("nTasksQ").textContent = SEARCH.tasks;
  $("tasksQ").style.display = rows.length ? "" : "none";
  box.replaceChildren(...rows);
}
// G58 (#735): what this script does once at the page's start, called by main.js once every module has run
function startDialogs() {
  wireClose(); wireSearchKeys(); wireHeader(); wirePress();
  $("nCwd").onfocus = () => { $("nDir").checked = true; };
  $("dNew").addEventListener("input", newSum); $("dNew").addEventListener("change", newSum);
  $("dJira").addEventListener("input", jiraSum); $("dJira").addEventListener("change", jiraSum);
  $("bNew").onclick = () => CFG && CFG.picker === false ? openBlank() : openPicker();
  $("bTeamsWrite").onclick = () => teamsWrite();  // TEAMS-13
  $("nGo").onclick = () => opApi("/api/new", {place: $("nPlace").checked, key: $("nGo").dataset.key || "", cwd: $("nCwd").value, name: $("nName").value, prompt: $("nPrompt").value, ...($("nGo").dataset.agent ? {agent: $("nGo").dataset.agent} : {})}, {kind: "new", title: $("nName").value || $("nCwd").value.split("/").filter(Boolean).pop()})
    .then(() => { $("dNew").close(); toast(openingMsg()); }).catch(x => toast(x.message));
  $("dJira").addEventListener("mousedown", ev => { if (ev.target === $("dJira")) $("dJira").close(); });  // a click outside it closes it
  $("jBack").onclick = () => showList(true);
  $("jKey").oninput = filterTasks;
  $("dJira").addEventListener("click", closeMenus);
  $("jList").addEventListener("scroll", () => closeMenus());
  $("jKey").onkeydown = ev => {
    if (ev.key !== "Enter") return;
    const vis = [...document.querySelectorAll("#jList .pk-row")].filter(r => r.style.display !== "none");
    const v = $("jKey").value.trim();
    if (/^[A-Za-z][A-Za-z0-9]+-\d+$/.test(v) && !vis.some(r => r.dataset.hay.startsWith(v.toLowerCase() + " "))) openCreate(v);
    else if (!v) document.querySelector("#jList .pk-blank").click();  // an empty filter: a blank session
    else if (vis.length === 1) vis[0].click();
  };
  $("jGo").onclick = () => {
    const mode = (document.querySelector('input[name="jWhere"]:checked') || {}).value || "other";
    if (mode === "other" && !$("jCwd").value.trim()) { $("jCwd").focus(); toast(t("needDir")); return; }
    const also = [...document.querySelectorAll(".j-also:checked")].map(x => x.value).concat((($("jAlsoMore") || {}).value || "").split(/[\s,]+/).filter(Boolean));
    const key = $("jGo").dataset.key, body = {key, mode, cwd: $("jCwd").value, extra: $("jExtra").value, also,
      model: $("jGo").dataset.model || null, effort: $("jGo").dataset.effort || null, src: $("jGo").dataset.src || null};  // SRC-12: the draft's source
    // SPD-5 (#243): the dialog goes at once; the coming session's card shows the steps, and Retry if it fails
    const go = () => opApi("/api/from_jira", body, {kind: "new", title: key, retry: go}).then(() => toast(openingMsg())).catch(x => { if (inApp()) toast(x.message); });
    $("dJira").close(); go();
  };
  $("pGo").onclick = applyProps;
  $("pCompact").onclick = () => api("/api/props", {sid: PROPS.entry.id, compact: true}).then(() => { $("dProps").close(); toast(t("compactQueued")); setTimeout(refresh, 800); }).catch(x => toast(x.message));
  $("pPendingClear").onclick = () => api("/api/pending/clear", {sid: PROPS.entry.id}).then(() => { $("dProps").close(); refresh(); });
  // S-10: one close per click: the button is off until the answer comes (a double click sent /exit twice)
  // S-17: Close never waits for the note: one still being written is finished and kept by the board
  $("cGo").onclick = () => !$("cGo").disabled && ($("cGo").disabled = true) && ((function () { try { localStorage.setItem("mc.closeTab", $("cTab").checked ? "1" : "0"); } catch (_) {} })() ||
    Promise.resolve(!!closeNote).then(later => opApi("/api/close", {sid: closing.entry.id, note: later ? "" : $("cNote").value, note_later: later, close_tab: $("cTab").checked}, {kind: "close", sid: closing.entry.id, title: Session.name(closing)})
    .then(r => { $("dClose").close(); clearInterval(openClose.tm); closing = closeNote = null;
      toast(r.result === "ok" ? t("exitSent") : r.result === "ok-stopped-background" ? t("exitSentBg") : t("tabMissing"));
      setTimeout(() => { refresh(); loadArchive(); }, 2500); }))
    .catch(x => toast(x.message)).finally(() => { $("cGo").disabled = false; }));
  $("frontPtr").onclick = () => { const c = document.querySelector("#lSess > .card.front"); if (c) c.scrollIntoView({behavior: "smooth", block: "center"}); };
  $("clGo").onclick = cloneGo; $("clDir").onkeydown = ev => { if (ev.key === "Enter") cloneGo(); };
  $("q").oninput = () => { runSearch(); clearTimeout(qT); qT = setTimeout(loadArchive, 250); };
  $("qClear").onclick = () => { clearSearch(); $("q").focus(); };
  $("q").onkeydown = ev => {
    if (ev.key === "Escape") { clearSearch(); $("q").blur(); }
    if (ev.key === "Enter") {  // the first hit: a live session, else a task, else an exact key
      const card = $("lSess").querySelector(".card[data-go]"), task = $("lTasksQ").querySelector(".pk-row");
      const one = SEARCH.sess === 1 && card && LAST && LAST.live.find(x => x.entry.id === card.dataset.sid);
      if (one) { goTo(one); setTimeout(searchDone); } else if (task) task.click();  // a card's click opens its menu: Enter goes there
    }
  };
  api("/api/config").then(c => { setCfg(c); applyTheme(c.theme); openLabels(); paintAgentSw();
    if (c.language && I18N[c.language] && c.language !== LANG) { setLang(c.language); applyStatic(); renderPrs(); } if (LAST) { NODES.clear(); refresh(); } UP.renderArchive(); }).catch(() => {});
  applyStatic(); applySections();
  // full screen: the board alone on the display; Esc or the same button leaves it
  $("bFull").onclick = () => document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen().catch(x => toast(x.message));
  $("bCollapse").append(icon("collapse"));
  $("bCollapse").onclick = () => collapseAll();
  paintViewBtns();
  $("bPower").onclick = () => {
    if (LAST && LAST.power) return powerOn();
    if (LAST && LAST.live.length) powerAsk(LAST.live);
  };
  $("bCheck").onclick = () => checkSources();  // RAD-19: every source is read now; the button spins until they are
  { const q0 = new URLSearchParams(location.search).get("q"); if (q0) $("q").value = q0; }  // ?q=... opens the board with a search
  // ASG-21, ASG-22: the first loads and the state's polling start here, once every module has run (main.js)
  loadArchive(); loadProjects(); loadPrs(); loadCal(); loadMail(); setTimeout(loadFeeds, 1500); paceLoop();
  hashActions();  // #chains, #props, #create=, #tasks, #ungroup: for screenshots and links (#settings: settings.js)
  if ($("q").value.trim()) setTimeout(runSearch, 1500);
  every(loadMail, 30000);
  every(loadCal, 120000);
  every(loadFeeds, 30000);
  every(loadPrs, 15000);
  (async function watchFront() {  // the server answers as soon as another iTerm2 tab comes to the front
    for (;;) {
      try {
        const f = await api(`/api/front?tty=${encodeURIComponent(FRONT.tty || "")}&front=${FRONT.front ? 1 : 0}`);
        if (f.tty !== FRONT.tty || !!f.front !== !!FRONT.front) {
          await released();
          setFront(f);
          if (LAST) { LAST.front = f; await redraw(); }
        }
      } catch (_) { await new Promise(r => setTimeout(r, 3000)); }
    }
  })();
  every(loadArchive, 60000);  // SPD-6 (paceLoop: once the modules have run, above)
}
export {applyTheme, handOver, homeShort, loadProjects, openClose, openCreate, openPicker, paintAgentSw, renderPower,
  searchDone, searchTasks, startDialogs, taskRow, themeDoc, themePreview};
