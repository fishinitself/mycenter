import Radar from "./state/radar.js";
import {AGENT_NAMES, I18N, LANG, applyStatic, setLang, t} from "./i18n.js";
import {CFG, setCfg} from "./cfg.js";
import {$, COLORS, api, el, gi, icon, toast, xBtn} from "./util.js";
import {archCard, openLabels, placeLostText} from "./sessions.js";
import {PREVIEW, boardPreview, loadCal, loadFeeds, loadMail, loadPrs, pvHighlight, renderPrs, tailName} from "./inbox.js";
import {ARCH, ARCH_READ, ARCH_TOTAL, NODES, applySections, archiveMore, refresh, resetPanels, setArch, updBanner,
  updGet, updRestart} from "./board.js";
import {applyTheme, homeShort, loadProjects, paintAgentSw, themeDoc, themePreview} from "./dialogs.js";
// ---- settings window: edits ~/.mycenter/config.json; fields come from this schema ----
const W = (key, label, type, extra = {}) => ({key, label, type, ...extra});
// Sources the board reads, one row per instance in Settings → Sources. many: several instances (a list in the
// config); the others take one for now (an object). blank: a new instance. New kinds are added here.
const SOURCE_KINDS = [
  {key: "jira", label: "Jira", many: true, test: "jira", sub: it => hostOf(it.url), blank: {url: "", user: "", password: ""}, item: [
    W("url", "fUrl", "text", {hint: "h_jiraUrl"}), W("user", "fUser", "text", {hint: "h_user", half: true}), W("password", "fPassword", "secret", {hint: "h_password", half: true}),
    W("prefixes", "fPrefixes", "csv", {hint: "h_prefixes", adv: true})]},
  {key: "bitbucket", label: "Bitbucket", test: "bitbucket", sub: g => hostOf(g.url), blank: {url: "", token: ""}, item: [
    W("url", "fUrl", "text", {hint: "h_bbUrl"}), W("token", "fToken", "secret", {hint: "h_bbToken"}),
    W("user", "fUser", "text", {hint: "h_user", half: true, adv: true}), W("password", "fPassword", "secret", {hint: "h_password", half: true, adv: true})]},
  // the row says both: how the board reaches GitHub, and whether its PRs come to the Radar (on only with a "prs" section)
  {key: "github", label: "GitHub", test: "github", sub: g => g.cli + (getP(SWORK, "prs") ? "" : " · " + t("ghPrsOff")), blank: {cli: "gh"}, item: [W("cli", "fCli", "text", {hint: "h_ghCli", half: true}),
    W("actions", "fGhActions", "bool", {dflt: true, hint: "h_ghActions"}),
    W("me", "fCiMe", "text", {hint: "h_ghMe", adv: true, half: true}), W("me_emails", "fCiEmails", "list", {hint: "h_ciEmails", adv: true})]},
  {key: "teamcity", label: "TeamCity", many: true, test: "teamcity", sub: g => hostOf(g.url), blank: {url: "", cli: "teamcity"}, item: [
    W("url", "fUrl", "text", {hint: "h_tcUrl", half: true}), W("cli", "fCli", "text", {hint: "h_tcCli", half: true}),
    W("token", "fToken", "secret", {hint: "h_tcToken", adv: true}),
    W("me", "fCiMe", "text", {hint: "h_ciMe", adv: true, half: true}), W("me_emails", "fCiEmails", "list", {hint: "h_ciEmails", adv: true}),
    W("shared_branches", "fCiShared", "list", {hint: "h_ciShared", adv: true})]},
  {key: "gitlab", label: "GitLab", many: true, test: "gitlab", sub: g => hostOf(g.url) || "gitlab.com", blank: {url: "", token: ""}, item: [
    W("url", "fUrl", "text", {hint: "h_glUrl", half: true}), W("token", "fToken", "secret", {hint: "h_glToken", half: true}),
    W("me", "fCiMe", "text", {hint: "h_glMe", adv: true, half: true}), W("me_emails", "fCiEmails", "list", {hint: "h_ciEmails", adv: true}),
    W("shared_branches", "fCiShared", "list", {hint: "h_ciShared", adv: true})]},
  {key: "gitea", label: "Gitea", many: true, test: "gitea", sub: g => hostOf(g.url), blank: {url: "", token: ""}, item: [
    W("url", "fUrl", "text", {hint: "h_gtUrl", half: true}), W("token", "fToken", "secret", {hint: "h_gtToken", half: true}),
    W("me", "fCiMe", "text", {hint: "h_gtMe", adv: true, half: true}),
    W("actions", "fGtActions", "bool", {dflt: true, hint: "h_gtActions"})]},
  {key: "jenkins", label: "Jenkins", many: true, test: "jenkins", sub: g => hostOf(g.url), blank: {url: "", user: "", token: ""}, item: [
    W("url", "fUrl", "text", {hint: "h_jkUrl"}), W("user", "fUser", "text", {hint: "h_jkUser", half: true}), W("token", "fToken", "secret", {hint: "h_jkToken", half: true}),
    W("jobs", "fJkJobs", "list", {hint: "h_jkJobs"}),
    W("me", "fCiMe", "text", {hint: "h_ciMe", adv: true, half: true}), W("me_emails", "fCiEmails", "list", {hint: "h_ciEmails", adv: true}),
    W("shared_branches", "fCiShared", "list", {hint: "h_ciShared", adv: true})]},
  {key: "gmail", label: "Gmail", many: true, test: "gmail", sub: g => g.user, blank: {user: "", password: ""}, item: [
    W("user", "fGmailUser", "text", {hint: "h_gmailUser", half: true}), W("password", "fGmailPass", "secret", {hint: "h_gmailPass", half: true}),
    W("read_mail", "fReadMail", "bool", {dflt: true, hint: "h_readMail"})]},
  {key: "slack", label: "Slack", many: true, test: "slack", sub: g => g.name || "", blank: {token: "", name: ""}, item: [
    W("token", "fSlackToken", "secret", {hint: "h_slackToken"}), W("name", "fSlackName", "text", {hint: "h_slackName", half: true}),
    W("days", "fSlackDays", "number", {half: true}), W("ask_patterns", "fAsk", "list", {hint: "h_ask", adv: true})]},
  {key: "linear", label: "Linear", many: true, test: "linear", sub: g => g.name || "", blank: {api_key: "", name: ""}, item: [
    W("api_key", "fLinearKey", "secret", {hint: "h_linearKey"}), W("name", "fSlackName", "text", {hint: "h_slackName", half: true}),
    W("days", "fSlackDays", "number", {half: true}), W("ask_patterns", "fAsk", "list", {hint: "h_ask", adv: true})]},
  // TEAMS-1: an app registered in the organization's Entra ID; the sign-in itself is the button by Check (TEAMS-2)
  {key: "teams", label: "Teams", many: true, test: "teams", signin: true, sub: g => g.name || "", blank: {tenant: "", client_id: "", secret: "", name: "", send: false, new_chats: false}, item: [
    W("tenant", "fTeamsTenant", "text", {hint: "h_teamsTenant", half: true}), W("client_id", "fTeamsClient", "text", {hint: "h_teamsClient", half: true}),
    W("secret", "fTeamsSecret", "secret", {hint: "h_teamsSecret"}), W("name", "fSlackName", "text", {hint: "h_slackName", half: true}),
    W("send", "fTeamsSend", "bool", {dflt: false, hint: "h_teamsSend", half: true}), W("new_chats", "fTeamsNew", "bool", {dflt: false, hint: "h_teamsNew", half: true})]},
  {key: "ical", label: "iCal", many: true, test: "ical", sub: g => g.name || (/^(keychain:|\$)/.test(g.url || "") ? g.url : hostOf(g.url)), blank: {url: "", name: ""}, item: [
    W("url", "fIcalUrl", "secret", {hint: "h_icalUrl"}), W("name", "fIcalName", "text", {hint: "h_icalName", half: true}), W("email", "fIcalEmail", "text", {hint: "h_icalEmail", half: true})]},
  {key: "exchange", label: "Exchange", test: "exchange", sub: g => hostOf(g.ews_url), blank: {ews_url: "", user: "", password: "", auth: "ntlm"}, item: [
    W("ews_url", "fEwsUrl", "text", {hint: "fEwsUrlHint"}), W("user", "fUser", "text", {hint: "h_user", half: true}), W("password", "fPassword", "secret", {hint: "h_password", half: true}),
    W("web_url", "fWebUrl", "text", {hint: "fWebUrlHint"}), W("read_mail", "fReadMail", "bool", {dflt: true, hint: "h_readMail"}), W("auth", "fEwsAuth", "select", {options: [["ntlm", "NTLM"], ["basic", "Basic"]], hint: "h_ewsAuth", adv: true})]},
];
const SCHEMA = [
  {tab: "general", grp: "base", fields: [
    W("language", "setLanguage", "select", {options: [["", "langAuto"], ["en", "English"], ["ru", "Русский"], ["id", "Bahasa Indonesia"], ["el", "Ελληνικά"]], half: true}),
    W("autostart", "setAutostart", "bool", {dflt: true, hint: "h_autostart"}),
    W("login_start", "setLoginStart", "bool", {dflt: false, hint: "h_loginStart"}),
    W("update_check", "setUpdateCheck", "bool", {dflt: true, hint: "h_updateCheck"}),
  ]},
  {tab: "appearance", grp: "base", fields: [W("theme", "setTheme", "themes"), W("", "", "sessions", {part: "colors"})]},  // #286
  {tab: "sources", grp: "base", fields: [W("sources", "tab_sources", "catalog", {kinds: SOURCE_KINDS, cc: "ccEasySources"}),
    W("text_to", "fTextTo", "textto", {head: true, hint: "h_textTo"})]},  // SRC-12 (#280): where each source's text may go
  {tab: "picker", grp: "feat", fields: [W("picker", "fTaskGroups", "taskgroups", {hint: "h_taskGroups", cc: "ccEasyTasks"}),
    W("", "sxPrompt", "h"), W("", "", "sessions", {part: "prompt"})]},  // #297: a task session's first message, with the tasks
  {tab: "workspace", grp: "base", fields: [W("workspace", "", "workspace", {cc: "ccEasyWorkspace"}),
    W("key_prefixes", "setKeyPrefixes", "list", {hint: "h_keyPrefixes", adv: true}),  // #286: which task a session's words name
    W("key_ignore", "setKeyIgnore", "list", {hint: "h_keyIgnore", adv: true})]},
  {tab: "calendar", grp: "feat", fields: [W("calendar", "fCalEnabled", "group", {item: [
    W("workday.0", "fWorkStart", "text", {hint: "h_time", half: true, narrow: true, ph: "09:00"}), W("workday.1", "fWorkEnd", "text", {hint: "h_time", half: true, narrow: true, ph: "18:00"}),
    W("remind_minutes", "fRemind", "number", {half: true, narrow: true, ph: 10}),
    W("interval", "fInterval", "number", {adv: true, half: true}), W("join_patterns", "fJoin", "list", {hint: "fJoinHint", adv: true})]})]},
  {tab: "mail", grp: "feat", fields: [W("mail", "fMailEnabled", "group", {item: [
    W("", "fMailWhat", "note"),  // MAIL-2: what of the mail comes to the Radar
    W("robot_patterns", "fRobotSenders", "list", {hint: "h_robotSenders", defs: () => MROBOTS}),
    W("my_names", "fMyNames", "csv", {hint: "fMyNamesHint"}),
    W("unread_limit", "fUnreadLimit", "number", {adv: true, half: true}), W("interval", "fInterval", "number", {adv: true, half: true})]})]},
  // Jira news is the "Jira" list now: the server reads an old "questions" section as it (lists.converted)
  {tab: "lists", grp: "feat", fields: [W("attention.rules", "fAttnRules", "attnrules", {hint: "h_attnRules", cc: "ccEasyRules"}), W("lists", "fLists", "objlist", {hint: "h_lists", cc: "ccEasyLists", addLabel: "listAdd", test: "list", ready: true,
    title: it => it.builtin ? (it.title || tailName(it.builtin)) : it.title,
    sub: it => it.builtin ? t("lsBuiltin") : listSourcesOf(it).map(s => s.label).join(" · "),  // SRC-13: the sources it asks
    // RAD-21: a built-in list (a Radar tail): its name and rules; ✕ keeps it removed; every list moves up and down
    itemFor: it => it.builtin ? [W("title", "fListTitle", "text", {hint: "h_builtinTitle"}), W("rules", "fListRules", "listrules", {hint: "h_builtinRules"})] : null,
    skip: it => !!(it.builtin && it.removed), remove: (list, i) => { if (list[i].builtin) list[i].removed = true; else list.splice(i, 1); }, order: true,
    blank: {title: "", match: {}, news: {new: true, comments: true, status: true}},
    item: [W("title", "fListTitle", "text", {hint: "h_listTitle"}), W("about", "fListAbout", "querywriter", {hint: "h_listAbout"}),
      // #478: the connected sources as chips; a chosen one shows its query, its refinements folded by it
      W("", "fListSources", "lsources", {hint: "h_listSources", item: [
        W("match.jira", "fListJira", "textarea", {hint: "h_listJira", src: "jira"}), W("match.jira_instance", "fListJiraInst", "jirasel", {src: "jira", more: true}),
        W("match.github", "fListGithub", "text", {hint: "h_listGithub", src: "github"}),
        W("match.github_project", "fListGhProject", "text", {hint: "h_listGhProject", src: "github", more: true}),
        W("match.github_project_view", "fListGhView", "number", {hint: "h_listGhView", half: true, src: "github", more: true}),
        W("match.github_project_query", "fListGhQuery", "text", {hint: "h_listGhQuery", src: "github", more: true}),
        W("match.slack", "fListSlack", "text", {hint: "h_listSlack", src: "slack"}),
        W("match.linear", "fListLinear", "text", {hint: "h_listLinear", src: "linear"}), W("match", "", "linearsrc", {src: "linear", more: true}),
        W("match.gitlab", "fListGitlab", "text", {hint: "h_listGitlab", src: "gitlab"}),
        W("match.bitbucket", "fListBitbucket", "text", {hint: "h_listBitbucket", src: "bitbucket"})]}),
      W("rules", "fListRules", "listrules", {hint: "h_listRules", cc: "ccEasyRules"}),  // with its preview, in sight
      W("waits", "fListWaits", "bool", {hint: "h_listWaits", adv: true}),
      W("ask_patterns", "fAsk", "list", {hint: "h_ask", adv: true}),
      W("news.new", "fListNew", "bool", {half: true, adv: true}), W("news.comments", "fListComments", "bool", {half: true, adv: true}),
      W("news.status", "fListStatus", "bool", {half: true, adv: true})]})]},
  {tab: "prs", grp: "feat", fields: [W("prs", "fPrsEnabled", "group", {item: [
    W("github.author_query", "fGhAuthor", "text", {hint: "h_ghQuery", adv: true}), W("github.review_query", "fGhReview", "text", {hint: "h_ghQuery", adv: true}),
    W("interval", "fInterval", "number", {adv: true, half: true}), W("bitbucket_user", "fBbUser", "text", {adv: true, half: true}), W("ack_patterns", "fAck", "list", {hint: "h_ack", adv: true}),
    W("summary_pattern", "fSummary", "text", {hint: "h_summary", adv: true}), W("summary_block", "fSummaryBlock", "csv", {hint: "h_summaryBlock", adv: true}),
    W("bot_patterns", "fBots", "list", {hint: "h_bots", adv: true})]})]},
  {tab: "radar", grp: "feat", fields: [  // RAD-13
    W("radar.days", "fRadarDays", "number", {hint: "h_radarDays", half: true, narrow: true, ph: 7}),
    W("radar.hide_done", "fRadarHideDone", "bool", {hint: "h_radarHideDone"}),
    W("radar.suggest", "fRadarSuggest", "bool", {hint: "h_radarSuggest"}),
    W("", "fRadarPlace", "note"),
    ...["answer", "review", "mypr", "message", "meeting", "build"].map(a => W("radar.place." + a, "rsAct_" + a, "select", {half: true,
      options: [["", "pTop"], ["off", "pOff"]]}))]},
  {tab: "sessions", grp: "base", fields: [  // #438: the agent for new work first, then one table, a column per agent
    W("agent", "fAgent", "select", {head: true, hint: "h_agent", half: true, options: [["claude", "agName_claude"], ["codex", "agName_codex"]]}),  // CX-10, AG-8
    W("", "sxAgents", "h"), W("", "", "sessions", {part: "where"}),  // AG-1, AG-6 (#299, #438): on the board, where, new sessions
    W("", "", "sessions", {part: "claude"}), W("", "", "sessions", {part: "codex"}),  // each agent's Advanced
    W("", "", "setupwhy")]},
  {tab: "helper", grp: "feat", fields: [  // #286: the helper model, what it does, and what it costs (CFG-16)
    W("helper", "fHelper", "select", {hint: "h_helper", half: true, options: [["claude", "agName_claude"], ["codex", "agName_codex"]]}),  // CX-13
    W("radar.check", "fRadarCheck", "bool", {dflt: true, hint: "h_radarCheck"}),
    W("radar.recaps", "fRadarRecaps", "bool", {dflt: true, hint: "h_radarRecaps"}),
    W("radar.model", "fRadarModel", "text", {hint: "h_radarModel", half: true, narrow: true, ph: "haiku"}),
    W("codex.helper_model", "fCodexModel", "text", {hint: "h_codexModel", half: true, narrow: true}),
    W("", "", "usage")]},
  {tab: "json", grp: "raw", fields: []},
];
// the order of the sections in the left column
const SGROUPS = [["base", ["general", "appearance", "sources", "sessions", "workspace"]],
  ["feat", ["radar", "helper", "mail", "picker", "calendar", "lists", "prs"]]];
const hostOf = u => (u || "").replace(/^https?:\/\//, "").replace(/\/.*$/, "");
// SRC-13: the sources a list can read, as the server's registry gives them ({name, label, asks: the keys that ask it})
let LSOURCES = [];
const LS_ON = new WeakMap();  // #478: a list's sources chosen in the settings window before their query is typed
const listSourcesOf = it => LSOURCES.filter(s => it.match && s.asks.some(k => { const v = it.match[k]; return typeof v === "string" ? v.trim() : v; }));
let SINFO = {}, TSOURCES = [], TSHOWS = {}, WSINFO = {}, ARULES = [], ASTATES = {}, SVER = null, SORIG = "", CFGCH = null, CFGVER = null, CFGPROB = [], SWORK = {}, SDEF = {}, STAB = "general", MROBOTS = [];
// G58: what the board says of the config (its change, version, problems) and the open tab, set by their owner
function setCfgNews(ch) { CFGCH = ch; }
function setCfgVer(v) { CFGVER = v; }
function setCfgProb(p) { CFGPROB = p; }
function setSettingsTab(tb) { STAB = tb; }
const clone = o => JSON.parse(JSON.stringify(o ?? null));
function getP(o, path) { return path.split(".").reduce((a, k) => a == null ? undefined : a[k], o); }
function setP(o, path, v) {
  const ks = path.split("."), last = ks.pop();
  let cur = o;
  for (const k of ks) { if (cur[k] == null || typeof cur[k] !== "object") cur[k] = {}; cur = cur[k]; }
  if (v === undefined) delete cur[last]; else cur[last] = v;
}
const shown = v => v == null ? "" : Array.isArray(v) ? v.join(", ") : typeof v === "object" ? JSON.stringify(v) : String(v);
// CX-12 (#303): why the board's setup sessions are not the agent for new work's ("" when they are)
function setupWhy() { const w = CFG && CFG.setup_why; return w ? t("suWhy_" + w.code, AGENT_NAMES[w.agent] || w.agent) + " " + t("suFallback", AGENT_NAMES[CFG.setup_agent] || "Claude") : ""; }
function lbl(k) { return I18N.en[k] || I18N.ru[k] ? t(k) : k; }
// where an object of the form sits in the config ("lists[2]", "jira[0]", "calendar"): set where an item or a group
// is drawn, read by the ✦ of its fields, so Claude gets the exact setting (docs/rules.md CFG-3)
const OBJ_PATH = new WeakMap();
const pathOf = obj => OBJ_PATH.get(obj) || "";
const pathJoin = (a, b) => a && b ? a + "." + b : a || b || "";
const enText = k => (I18N.en || {})[k] || k || "";
function ctxValue(f, v) {  // a setting's value for Claude: never a secret itself, only a reference to one
  if (v === undefined || v === null || v === "") return "not set";
  if (f && f.type === "secret") return /^(\$(?!\$)|keychain:)/.test(String(v)) ? "the reference " + v : "a secret (hidden)";
  const s = typeof v === "string" ? v : JSON.stringify(v);
  return s.length > 300 ? s.slice(0, 300) + "…" : s;
}
const ccHere = (anchor, ctx) => el("button", {class: "cc-mini", type: "button", title: t("ccHereTip"), "aria-label": t("ccHereTip"),
  onclick: ev => { ev.preventDefault(); ev.stopPropagation(); toggleCcBox(anchor(), ctx()); }}, gi("spark"));
const fieldCtx = (f, path, obj) => t("ccCtxField", enText("tab_" + STAB), f.label ? enText(f.label) : "(the whole tab)", path, ctxValue(f, getP(obj, f.key)));
function sourcesCtx(obj) {  // the Sources tab is no setting of its own: say which sources are there
  const got = SOURCE_KINDS.map(k => [k.key, getP(obj, k.key)]).filter(([, v]) => v).map(([k, v]) => Array.isArray(v) ? k + " ×" + v.length : k);
  return t("ccCtxTab", enText("tab_" + STAB), STAB) + "; configured sources: " + (got.join(", ") || "none");
}
// AG-9 (#462): an agent's models as it tells them (Settings' info: catalog): its main ones, the user's own names, then
// "More" with the rest; with no catalog, the given list as before. The value is what starts the session (--model, -m)
const catalogOf = n => ((SINFO.agents || {})[n] || {}).catalog || null;
function modelSel(n, list, cur, none, onch) {
  const cat = catalogOf(n), s2 = el("select", {}, el("option", {value: "", text: none})), opt1 = x => el("option", {value: x.value || x, text: x.name || x});
  if (cat && cat.models.length) {
    const known = new Set(cat.models.map(m => m.value)), more = cat.models.filter(m => !m.main);
    s2.append(...cat.models.filter(m => m.main).map(opt1), ...[...new Set([...(list || []), cur].filter(x => x && !known.has(x)))].map(opt1));
    if (more.length) s2.append(el("optgroup", {label: t("sxMoreModels")}, ...more.map(opt1)));
  } else s2.append(...[...new Set([...(list || []), cur].filter(Boolean))].map(opt1));
  s2.value = cur || ""; s2.onchange = () => onch(s2.value || undefined);
  return s2;
}
// AG-9 (#462): the efforts the chosen model supports (no model chosen: the agent's default model's), its default named
// in the first option; a model with no effort greys it
function effortSel(n, model, fallback, cur, none, onch) {
  const cat = catalogOf(n), m = cat && model ? cat.models.find(x => x.value === model) : null;
  const list = !cat ? fallback : m ? m.efforts : model ? fallback : (cat.efforts.length ? cat.efforts : fallback);
  const dflt = m ? m.effort : cat && !model ? cat.effort : null;
  const s2 = el("select", {}, el("option", {value: "", text: none + (dflt ? " (" + dflt + ")" : "")}),
    ...[...new Set([...(list || []), cur].filter(Boolean))].map(x => el("option", {value: x, text: x})));
  s2.value = cur || ""; s2.disabled = !!(m && !m.efforts.length && !cur); s2.onchange = () => onch(s2.value || undefined);
  return s2;
}
// AG-9 (#444): an agent is on in the settings being edited: Claude unless turned off, Codex once turned on
const agentOn = n => n === "claude" ? getP(SWORK, "claude.on") !== false : !!getP(SWORK, n + ".on");
function fieldsEl(fields, obj) {  // a two-column form: basic fields, then the advanced ones folded under "Advanced"
  const basic = fields.filter(f => !f.adv).map(f => fieldEl(f, obj)), adv = fields.filter(f => f.adv);
  if (adv.length) basic.push(el("details", {class: "adv"}, el("summary", {text: t("advanced")}), el("div", {class: "sform"}, adv.map(f => fieldEl(f, obj)))));
  return [el("div", {class: "sform"}, basic)];
}
const OPEN_ITEMS = new WeakSet();  // list items expanded in the settings window
const OPEN_GROUPS = new Set();  // folded integration blocks expanded in it
// switched-on Jira instances to choose from; keep: values already chosen stay offered even when switched off, so they can be unchecked
const jiraHosts = (keep = []) => {
  const all = (Array.isArray(SWORK.jira) ? SWORK.jira : SWORK.jira ? [SWORK.jira] : []);
  const on = all.filter(j => j.enabled !== false).map(j => hostOf(j.url)).filter(Boolean);
  return [...new Set([...on, ...keep.filter(Boolean)])];
};
// a list of rules, one line each, checked from the top: attention rules and a list's rules. o: {list, attach() (the first
// change writes the list), scope {key, label, options(), name(k)}, conds [[key, label, wide?]], actions, actionKey,
// dflt, extra(r) -> [[label, input]], sumExtra(r) -> [text], hint(r), tail(), fresh()}
function ruleListEditor(o) {
  const list = o.list;
  let attached = false;
  const attach = () => { if (!attached) { attached = true; o.attach(); } };
  const vals = v => (Array.isArray(v) ? v : [v]).filter(x => typeof x === "string" && x.trim());
  // o.field: where a rule keeps its target ("action"; lists: "to"); o.free: a target may also be a name typed in (a pill)
  const AF = o.field || "action", sk = o.scope.key, act = r => r[AF] || o.dflt;
  const actName = x => o.actions.includes(x) ? t(o.actionKey + x) : x;
  const open = new Set();
  const box = el("div", {class: "mrules"});
  const summary = r => {
    const parts = [];
    if (r[sk]) parts.push(el("span", {class: "mr-box", text: vals(r[sk]).map(o.scope.name).join(", ")}));
    for (const [k, lab] of o.conds) {
      const v = vals(r[k]); if (!v.length) continue;
      parts.push(el("span", {class: "mr-c", title: v.join("\n")}, el("b", {text: t(lab)}), v[0], v.length > 1 ? el("span", {class: "mr-more", text: " " + t("mrMore", v.length - 1)}) : ""));
    }
    for (const x of o.sumExtra ? o.sumExtra(r) : []) parts.push(el("span", {class: "mr-c", text: x}));
    if (!parts.length) parts.push(el("span", {class: "mr-c mr-empty", text: t("mrEmpty")}));
    else if (!o.conds.some(([k]) => vals(r[k]).length) && !(o.sumExtra && o.sumExtra(r).length)) parts.push(el("span", {class: "mr-c", text: t(o.allKey || "mrAll")}));
    return parts;
  };
  const editor = r => {
    const sel = el("select", {}, ...[...new Set([...o.scope.options(), ...vals(r[sk])])].map(k => el("option", {value: k, text: o.scope.name(k)})));
    sel.value = vals(r[sk])[0] || ""; sel.onchange = () => { attach(); if (sel.value) r[sk] = sel.value; else delete r[sk]; redrawSum(); hint.textContent = o.hint(r); };
    const area = k => { const v = vals(r[k]), x = el("textarea", {rows: Math.max(1, Math.min(8, v.length)), placeholder: t("mrAny")}); x.value = v.join("\n");
      x.oninput = () => { attach(); const l = x.value.split("\n").map(y => y.trim()).filter(Boolean);
        if (l.length > 1) r[k] = l; else if (l.length) r[k] = l[0]; else delete r[k]; redrawSum(); }; return x; };
    let a;
    if (o.free) {  // a choice, or a pill's name typed in
      const dl = "dl-" + Math.random().toString(36).slice(2);
      a = el("input", {list: dl, placeholder: t(o.actionKey + o.dflt)});
      a.value = o.actions.includes(act(r)) ? t(o.actionKey + act(r)) : act(r);
      a.oninput = () => { attach(); const v = a.value.trim(), k = o.actions.find(x => t(o.actionKey + x) === v); r[AF] = k || v || o.dflt; redrawSum(); };
      a = el("span", {class: "mr-free"}, a, el("datalist", {id: dl}, ...[...o.actions.map(x => t(o.actionKey + x)), ...(o.names ? o.names() : [])].map(v => el("option", {value: v}))));
    } else {
      a = el("select", {}, ...o.actions.map(x => el("option", {value: x, text: t(o.actionKey + x)})));
      a.value = act(r); a.onchange = () => { attach(); r[AF] = a.value; redrawSum(); };
    }
    const lab = (k, input, wide) => el("label", {class: "mr-f" + (wide ? " mr-wide" : "")}, el("span", {text: t(k)}), input);
    const extra = (o.extra ? o.extra(r) : []).map(([k, input]) => { input.addEventListener("input", () => { attach(); redrawSum(); }); return lab(k, input); });
    const hint = el("div", {class: "shint mr-wide", text: o.hint(r)});
    return el("div", {class: "mr-edit"}, lab(o.scope.label, sel), lab("mrAction", a), ...o.conds.map(([k, l, wide]) => lab(l, area(k), wide)), ...extra, hint);
  };
  let redrawSum = () => {};
  const draw = () => {
    redrawSum = () => { box.querySelectorAll(".mr-line").forEach((ln, i) => { ln.querySelector(".mr-sum").replaceChildren(...summary(list[i]));
      const b = ln.querySelector(".mr-act"); b.className = "mr-act a-" + act(list[i]); b.textContent = actName(act(list[i])); }); if (o.changed) o.changed(); };
    box.replaceChildren(
      ...list.flatMap((r, i) => {
        const mv = d => { attach(); [list[i], list[i + d]] = [list[i + d], list[i]]; draw(); };
        const line = el("div", {class: "mr-line" + (open.has(r) ? " on" : ""), onmouseenter: () => o.focus && o.focus(i), onmouseleave: () => o.focus && o.focus(null)},
          el("span", {class: "mr-sum", title: t("mrEdit"), onclick: () => { open.has(r) ? open.delete(r) : open.add(r); draw(); }}, ...summary(r)),
          el("span", {class: "mr-arrow", text: "→"}), el("span", {class: "mr-act a-" + act(r), text: actName(act(r))}),
          ...(o.changed ? [el("span", {class: "mr-n"})] : []),
          el("span", {class: "mr-btns"},
            el("button", {class: "icon", text: "↑", title: t("mrUp"), disabled: i === 0 ? "" : null, onclick: () => mv(-1)}),
            el("button", {class: "icon", text: "↓", title: t("mrDown"), disabled: i === list.length - 1 ? "" : null, onclick: () => mv(1)}),
            xBtn({class: "icon s-x", title: t("setRemove"), onclick: () => { attach(); list.splice(i, 1); draw(); }})));
        return open.has(r) ? [line, editor(r)] : [line];
      }),
      ...(o.tail ? [el("div", {class: "mr-tail"}, o.tail())] : []),
      el("button", {class: "s-add", text: t("mrAdd"), onclick: () => { attach(); const r = o.fresh(); list.unshift(r); open.add(r); draw(); box.querySelector(".mr-edit textarea").focus(); }}));
    if (o.sticky) o.sticky(list.findIndex(r => open.has(r)));  // the rule open in the editor: pointed at while nothing is hovered
    if (o.changed) o.changed();
  };
  // o.changed: told of every change (a preview follows the rules); box.counts(f): f(i) is the text of rule i's count
  box.counts = f => box.querySelectorAll(".mr-line").forEach((ln, i) => { const n = ln.querySelector(".mr-n"); if (n) { n.textContent = f(i); n.title = t("pvRuleN", f(i) || 0); } });
  draw();
  return box;
}
function fieldEl(f, obj) {
  const cur = getP(obj, f.key), def = getP(SDEF, f.key);
  const path = pathJoin(pathOf(obj), f.key), ask = f.label && f.type !== "note" ? ccHere(() => wrap, () => fieldCtx(f, path, obj)) : null;
  const wrap = el("div", {class: "sfield" + (f.half ? " half" : "") + (["list", "map", "textarea"].includes(f.type) ? " grow" : "")},
    ...(f.label ? [el(f.head ? "h4" : "label", f.head ? {class: "s-h"} : {}, lbl(f.label), ask ? " " : "", ask)] : []));  // #297: head: the field heads its part of the tab; no label, no empty line
  // a setting that is easier to describe than to fill in (rules, lists, sources): Settings say so and offer Claude here (CFG-2)
  // #350: the tab's one "Set up with Claude" in its title asks about this field; the line is a hint, with no button of its own
  if (f.cc) { TAB_CC.push(() => f.type === "catalog" ? sourcesCtx(obj) : fieldCtx(f, path, obj)); wrap.append(el("div", {class: "cc-easy"}, el("span", {}, gi("spark"), " " + t(f.cc)))); }
  let input;
  // the default as the placeholder: from the defaults, or from the field when its section has none (the calendar is off by default)
  const ph = def != null && def !== "" ? t("setDefault", shown(def)) : f.ph != null ? t("setDefault", shown(f.ph)) : "";
  if (f.type === "secret") {
    const isVar = v => /^(\$(?!\$)|keychain:)/.test(v);  // points elsewhere: shown as text
    input = el("input", {type: isVar(cur ?? "") || !cur ? "text" : "password", value: cur ?? "", placeholder: ph, autocomplete: "off"});
    input.oninput = () => { if (input.value && !isVar(input.value)) input.type = "password"; else input.type = "text";
      setP(obj, f.key, input.value === "" ? undefined : input.value); };
  } else if (f.type === "text" || f.type === "number") {
    input = el("input", {type: f.type === "number" ? "number" : "text", value: cur ?? "", placeholder: ph, class: f.narrow ? "narrow" : null});
    input.oninput = () => setP(obj, f.key, input.value === "" ? undefined : f.type === "number" ? Number(input.value) : input.value);
  } else if (f.type === "textarea") {
    input = el("textarea", {placeholder: ph}); input.value = cur ?? "";
    input.oninput = () => setP(obj, f.key, input.value.trim() ? input.value : undefined);
  } else if (f.type === "bool") {
    input = el("input", {type: "checkbox", ...((cur ?? def ?? f.dflt) ? {checked: ""} : {})});
    input.onchange = () => setP(obj, f.key, input.checked);
    wrap.replaceChildren(el("label", {class: "check"}, input, " " + lbl(f.label), ask ? " " : "", ask));
    return wrap;
  } else if (f.type === "jirasel") {
    input = el("select", {}, el("option", {value: "", text: t("firstJira")}), ...jiraHosts(cur ? [cur] : []).map(h => el("option", {value: h, text: h, ...(cur === h ? {selected: ""} : {})})));
    input.onchange = () => setP(obj, f.key, input.value || undefined);
  } else if (f.type === "jiramulti") {
    const sel = new Set(Array.isArray(cur) ? cur : []);
    input = el("div", {class: "multi"}, ...jiraHosts([...sel]).map(h => {
      const c = el("input", {type: "checkbox", ...(sel.has(h) ? {checked: ""} : {})});
      c.onchange = () => { c.checked ? sel.add(h) : sel.delete(h); setP(obj, f.key, sel.size ? [...sel] : undefined); };
      return el("label", {class: "check"}, c, " " + h);
    }));
  } else if (f.type === "select") {
    input = el("select", {}, f.options.map(([v, l]) => el("option", {value: v, text: lbl(l), ...((cur ?? "") === v ? {selected: ""} : {})})));
    input.onchange = () => setP(obj, f.key, input.value === "" ? undefined : input.value);
  } else if (f.type === "list" || f.type === "csv") {
    const arr = Array.isArray(cur) ? cur : [];
    const dl = f.defs ? f.defs() : def;
    if (f.type === "list") { input = el("textarea", {placeholder: Array.isArray(dl) ? dl.join("\n") : ph}); input.value = arr.join("\n"); }
    else input = el("input", {type: "text", value: arr.join(", "), placeholder: ph});
    input.oninput = () => { const v = input.value.split(f.type === "list" ? "\n" : ",").map(x => x.trim()).filter(Boolean); setP(obj, f.key, v.length ? v : undefined); };
  } else if (f.type === "map") {
    input = el("textarea", {placeholder: def && typeof def === "object" ? Object.entries(def).map(([k, v]) => `${k} = ${v}`).join("\n") : ""});
    input.value = cur && typeof cur === "object" ? Object.entries(cur).map(([k, v]) => `${k} = ${v}`).join("\n") : "";
    input.oninput = () => {
      const m = {};
      for (const line of input.value.split("\n")) { const i = line.indexOf("="); if (i > 0) { const k = line.slice(0, i).trim(), v = line.slice(i + 1).trim(); if (k) m[k] = f.num ? Number(v) : v; } }
      setP(obj, f.key, Object.keys(m).length ? m : undefined);
    };
  } else if (f.type === "setupwhy") {  // CX-12 (#303): why the board's setup goes to another agent than the one for new work
    return el("div", {class: "shint warn", text: setupWhy() || ""});
  } else if (f.type === "h") {  // #286: a heading inside a tab (an agent's own settings)
    return el("h4", {class: "s-h", text: lbl(f.label)});
  } else if (f.type === "note") {  // a line of text: where something lives now
    return el("div", {class: "sfield"}, el("div", {class: "shint", text: lbl(f.label)}));
  } else if (f.type === "lsources") {  // #478: the sources a list reads, as chips: the connected ones, and one it still asks
    obj.match = obj.match || {};
    const m = obj.match, body = el("div", {class: "ls-body"});
    const on = LS_ON.get(obj) || LS_ON.set(obj, new Set()).get(obj);  // chosen in this window, its query not typed yet
    const keysOf = s => [...new Set([...s.asks, ...f.item.filter(x => x.src === s.name && x.key.startsWith("match.")).map(x => x.key.slice(6))])];
    const filled = v => v != null && (Array.isArray(v) ? v.length > 0 : String(v).trim() !== "");
    const has = s => keysOf(s).some(k => filled(m[k])), chosen = s => has(s) || on.has(s.name);
    const draw = () => {
      const shown = LSOURCES.filter(s => s.connected !== false || has(s));  // a query of a source no longer connected is kept, marked
      const chips = el("div", {class: "ls-chips"}, ...shown.map(s => el("button", {type: "button", "data-src": s.name, text: s.label,
        class: "ls-chip" + (chosen(s) ? " on" : "") + (s.connected === false ? " off" : ""), title: s.connected === false ? t("lsNotConnected") : "",
        onclick: () => { if (chosen(s)) { on.delete(s.name); for (const k of keysOf(s)) delete m[k]; } else on.add(s.name); draw(); }})));
      const blocks = shown.filter(chosen).map(s => {
        const own = f.item.filter(x => x.src === s.name), main = own.filter(x => !x.more), more = own.filter(x => x.more);
        return el("div", {class: "ls-src", "data-src": s.name},
          s.connected === false ? el("div", {class: "ls-warn", text: s.label + ": " + t("lsNotConnected")}) : null,  // the field names its source
          el("div", {class: "sform"}, (main.length ? main : [W("match." + s.name, "", "text")]).map(x => fieldEl(x, obj))),  // SRC-13: a source with no fields of its own: its query
          more.length ? el("details", {class: "adv ls-more"}, el("summary", {text: t("lsRefine")}), el("div", {class: "sform"}, more.map(x => fieldEl(x, obj)))) : null);
      });
      body.replaceChildren(chips, ...(blocks.length ? blocks : [el("div", {class: "shint", text: t("lsPick")})]));
    };
    draw();
    wrap.classList.add("grow"); wrap.append(body);
    if (f.hint) wrap.insertBefore(el("div", {class: "shint", text: lbl(f.hint)}), body);
    return wrap;
  } else if (f.type === "linearsrc") {  // what a list reads in Linear besides its words: a saved view or a filter (from Claude's choices)
    const m = cur || {}, f2 = m.linear_filter || {};
    if (!m.linear_view && !m.linear_filter) return el("div", {hidden: ""});
    const what = m.linear_view ? t("lvView") : f2.project ? t("lvProject") : f2.team ? t("lvTeam", ((f2.team.key || {}).eq) || "") : t("lvFilter");
    const row = el("div", {class: "sfield"}, el("div", {class: "shint"}, what + (m.linear_workspace ? " · " + m.linear_workspace : "") + " ",
      xBtn({class: "mini", title: t("setRemove"), onclick: () => {
        ["linear_view", "linear_filter", "linear_workspace"].forEach(k => delete m[k]);
        row.dispatchEvent(new Event("input", {bubbles: true}));  // the item's header shows its sources: redraw it
        row.replaceWith(el("div", {hidden: ""})); }})));
    return row;
  } else if (f.type === "title" || f.type === "title_ru") {  // one title (English by default); a Russian one only if it differs
    const parts = c => typeof c === "string" ? {en: c, ru: ""} : {en: (c && (c.en || c.ru)) || "", ru: c && c.ru && c.ru !== c.en ? c.ru : ""};
    const p0 = parts(cur);
    input = el("input", {type: "text", value: f.type === "title" ? p0.en : p0.ru});
    input.oninput = () => { const p = parts(getP(obj, f.key)); p[f.type === "title" ? "en" : "ru"] = input.value;
      setP(obj, f.key, p.ru ? {en: p.en || p.ru, ru: p.ru} : p.en || undefined); };
  } else if (f.type === "objlist") {
    const list = Array.isArray(cur) ? cur : [];
    if (!Array.isArray(cur)) setP(obj, f.key, list);
    const box = el("div", {class: "objlist"});
    const shownAt = () => list.map((it, i) => i).filter(i => !(f.skip && f.skip(list[i])));
    const mv = (i, d) => { const at = shownAt(), k = at.indexOf(i), j = at[k + d]; if (j == null) return; [list[i], list[j]] = [list[j], list[i]]; draw(); };
    const draw = () => box.replaceChildren(...list.map((it, i) => {
      if (f.skip && f.skip(it)) return null;
      // a check's result: a second line of the header, under the title and the buttons (beside them it pushed the title out)
      const res = el("div", {class: "s-res meta", "data-own": 1}), ipath = pathJoin(pathOf(obj), f.key) + "[" + i + "]";
      OBJ_PATH.set(it, ipath);
      const head = el("summary", {},
        el("span", {class: "s-title", text: (f.title && f.title(it)) || t("setNew")}),
        el("span", {class: "s-sub", text: f.sub ? f.sub(it) || "" : ""}),
        el("span", {class: "s-acts", onclick: ev => ev.preventDefault()},  // the buttons do not fold the row
          f.order ? el("button", {class: "icon s-up", text: "↑", title: t("mrUp"), disabled: shownAt()[0] === i ? "" : null, onclick: () => mv(i, -1)}) : null,
          f.order ? el("button", {class: "icon s-down", text: "↓", title: t("mrDown"), disabled: shownAt().slice(-1)[0] === i ? "" : null, onclick: () => mv(i, 1)}) : null,
          f.test && !it.builtin ? testBtn(f.test, () => it, res) : null,
          ccHere(() => head, () => t("ccCtxItem", enText("tab_" + STAB), enText(f.label), (f.title && f.title(it)) || "new", ipath)),
          xBtn({class: "s-x", title: t("setRemove"), onclick: () => { if (f.remove) f.remove(list, i); else list.splice(i, 1); draw(); }})), res);
      const d = el("details", {class: "sitem", ...(OPEN_ITEMS.has(it) ? {open: ""} : {})}, head, ...fieldsEl((f.itemFor && f.itemFor(it)) || f.item, it));
      d.addEventListener("toggle", () => d.open ? OPEN_ITEMS.add(it) : OPEN_ITEMS.delete(it));
      d.addEventListener("input", () => { const ti = head.querySelector(".s-title"); ti.textContent = (f.title && f.title(it)) || t("setNew");
        if (f.sub) head.querySelector(".s-sub").textContent = f.sub(it) || ""; });
      return d;
    }).filter(Boolean), el("div", {class: "s-addrow"}, el("button", {class: "s-add", text: t(f.addLabel || "setAdd"), onclick: () => { const it = clone(f.blank || {}); OPEN_ITEMS.add(it); list.push(it); draw(); }}),
      f.ready ? el("button", {class: "s-add", text: t("rdOpen"), title: t("rdTip"), onclick: () => readyPanel(list, draw)}) : null),
      READY.get(list) || "");
    draw();
    wrap.append(box);
    if (f.hint) wrap.insertBefore(el("div", {class: "shint", text: lbl(f.hint)}), box);
    return wrap;
  } else if (f.type === "usage") {  // CFG-16: what the board's own model calls cost, by feature, today and 7 days
    const box = el("div", {class: "usage"}), where = {recaps: "helper", close_note: "helper", radar_check: "helper", lists: "lists", handoff: "sessions"};
    const num = n => new Intl.NumberFormat(LANG, {notation: "compact", maximumFractionDigits: 1}).format(n);
    const money = c => c >= 0.01 ? "≈$" + c.toFixed(2) : c > 0 ? "<$0.01" : "$0";  // a few cents' worth is not shown as nothing
    const cell = a => el("td", {title: t("useCacheTip", num(a.cache_read)), text: a.calls ? t("useCell", a.calls, num(a.tokens), money(a.cost)) : "—"});
    box.append(el("div", {class: "meta", text: t("useLoading")}));
    api("/api/usage").then(d => {
      const rows = d.rows.filter(r => r.week.calls || where[r.purpose]);
      box.replaceChildren(el("table", {class: "use-t"},
        el("thead", {}, el("tr", {}, el("th", {text: ""}), el("th", {text: t("useToday")}), el("th", {text: t("useWeek")}), el("th", {text: ""}))),
        el("tbody", {}, ...rows.map(r => el("tr", {}, el("td", {text: t("use_" + r.purpose)}), cell(r.today), cell(r.week),
          el("td", {class: "use-go"}, where[r.purpose] ? el("button", {class: "icon use-gear", title: t("useWhere") + ": " + t("tab_" + where[r.purpose]),
            "aria-label": t("useWhere"), onclick: () => { STAB = where[r.purpose]; drawSettings(); }}, icon("gear")) : null))),
          el("tr", {class: "use-total"}, el("td", {text: t("useTotal")}), cell(d.total.today), cell(d.total.week), el("td")))),
        el("div", {class: "shint", text: t("useOnly")}), el("div", {class: "shint", text: t("useHead")}), el("div", {class: "shint", text: t("useNote")}));
    }).catch(x => box.replaceChildren(el("div", {class: "meta", text: x.message})));
    return box;
  } else if (f.type === "sessions") {  // where sessions open, their model and effort, colors, and the starter prompt of a task
    // #286: one part per place: "claude" (Agents and sessions), "colors" (Appearance), "prompt" (Agents and sessions)
    const part = f.part || "claude";
    const box = el("div", {class: "wsx sx"}), D = SDEF;
    const val = k => getP(SWORK, k) ?? getP(D, k);
    const opt = (list, cur, none) => { const s2 = el("select", {}, el("option", {value: "", text: none}), ...[...new Set([...(list || []), ...(cur ? [cur] : [])])].map(x => el("option", {value: x, text: x}))); s2.value = cur || ""; return s2; };
    let promptTimer = null;
    const draw = () => {
      const avail = SINFO.open_in || {}, cur = val("open_in") || "iterm";
      const model = modelSel("claude", catalogOf("claude") ? getP(SWORK, "models") : val("models"), getP(SWORK, "new_session.model"), t("sxAsClaude"), v => { setP(SWORK, "new_session.model", v); draw(); });
      const effort = effortSel("claude", getP(SWORK, "new_session.model"), getP(SWORK, "efforts") || val("efforts"), getP(SWORK, "new_session.effort"), t("sxAsClaude"), v => setP(SWORK, "new_session.effort", v));
      const perm = opt(val("permission_modes"), getP(SWORK, "new_session.permission_mode"), t("sxAsClaude"));
      perm.onchange = () => setP(SWORK, "new_session.permission_mode", perm.value || undefined);
      const tabc = el("input", {type: "checkbox"}); tabc.checked = val("tab_color") !== false; tabc.onchange = () => { SWORK.tab_color = tabc.checked; };
      const excl = new Set(val("auto_colors_exclude") || []);
      const dots = el("div", {class: "sx-dots"}, ...(val("colors") || Object.keys(COLORS)).map(c => el("button", {class: "sx-dot" + (excl.has(c) ? " no" : ""), title: c + " — " + t(excl.has(c) ? "sxColorOff" : "sxColorOn"),
        style: "background:" + (COLORS[c] || c), onclick: () => { excl.has(c) ? excl.delete(c) : excl.add(c); SWORK.auto_colors_exclude = [...excl]; draw(); }})));
      // the starter prompt: the built-in one in the page's language, or the user's own, with an example below
      const own = Array.isArray(SWORK.task_prompt) && SWORK.task_prompt.length, built = (SINFO.builtin_prompt || {})[LANG] || (SINFO.builtin_prompt || {}).en || [];
      const ex = el("pre", {class: "sx-ex", text: t("tgLoading")});
      const showEx = lines => { clearTimeout(promptTimer); promptTimer = setTimeout(() => api("/api/sessions/prompt", {lines}).then(r => { ex.textContent = r.error || r.text; ex.classList.toggle("err", !!r.error); }).catch(x => { ex.textContent = x.message; }), 300); };
      const ta = el("textarea", {rows: 7, class: "sx-prompt"}); ta.value = (own ? SWORK.task_prompt : built).join("\n"); ta.readOnly = !own;
      ta.oninput = () => { SWORK.task_prompt = ta.value.split("\n"); showEx(SWORK.task_prompt); };
      const chips = el("div", {class: "sx-chips"}, ...["key", "summary", "url", "type", "status", "components_line", "description_block", "notes_block"].map(k => el("button", {class: "chip", text: "{" + k + "}", title: t("sxPh_" + k),
        onclick: () => { if (ta.readOnly) return; const p = ta.selectionStart; ta.value = ta.value.slice(0, p) + "{" + k + "}" + ta.value.slice(ta.selectionEnd); ta.focus(); ta.oninput(); }})));
      const pbtn = own ? el("button", {class: "mini-btn", text: t("sxPromptReset"), onclick: () => { delete SWORK.task_prompt; draw(); }})
        : el("button", {class: "mini-btn", text: t("sxPromptEdit"), onclick: () => { SWORK.task_prompt = built.slice(); draw(); }});
      // context window per model: only for a model the board does not know yet
      const ctx = Object.entries(getP(SWORK, "context_window") || {});
      const ctxRows = el("div", {class: "ws-list"}, ...ctx.map(([m, n]) => el("div", {class: "ws-row"}, el("span", {class: "ws-path", text: m}), el("span", {class: "meta", text: Number(n).toLocaleString()}),
        xBtn({class: "icon s-x", title: t("setRemove"), onclick: () => { const c = {...SWORK.context_window}; delete c[m]; SWORK.context_window = Object.keys(c).length ? c : undefined; if (!SWORK.context_window) delete SWORK.context_window; draw(); }}))));
      const cm = el("input", {type: "text", placeholder: t("sxCtxModel")}), cn = el("input", {type: "number", placeholder: "200000"});
      if (part === "colors") return box.replaceChildren(el("h4", {text: t("sxColors")}), el("label", {class: "ws-q"}, tabc, t("sxTabColor")),
        el("div", {class: "ws-q"}, el("span", {class: "ws-l", text: t("sxAutoColors")}), dots));
      // #438: an agent's block is its column in the table and its Advanced below
      if (part === "prompt") {
        const shown = !!draw.exOpen;
        const tog = el("button", {class: "mini-btn", text: t(shown ? "sxHideEx" : "sxShowEx"), onclick: () => { draw.exOpen = !shown; draw(); }});
        box.replaceChildren(el("div", {class: "shint", text: t(own ? "sxPromptOwn" : "sxPromptBuilt")}),
          ta, el("div", {class: "ws-q"}, ...[pbtn, own ? chips : null, tog].filter(Boolean)), ...(shown ? [el("div", {class: "meta", text: t("sxPromptEx")}), ex] : []));
        if (!shown) ta.oninput = () => { SWORK.task_prompt = ta.value.split("\n"); };
        return shown ? showEx(own ? SWORK.task_prompt : null) : null;
      }
      if (part === "where") {  // AG-1, AG-6 (#438): a column per agent, the same rows for each: on the board, where, new sessions
        const ags = SINFO.agents || {claude: {places: avail}}, names = Object.keys(ags);
        const live = agentOn;
        const curOf = n => n === "claude" ? cur : (getP(SWORK, "codex.open_in") || "app");
        const setOf = (n, p) => { if (n === "claude") SWORK.open_in = p; else setP(SWORK, "codex.open_in", p); draw(); };
        const places = ["app", "iterm", "terminal", "tmux"];
        const cell = (n, p) => { const has = (ags[n].places || {})[p], can = p in (ags[n].places || {});
          const r = el("input", {type: "radio", name: "sx-open-" + n, value: p}); r.checked = curOf(n) === p; r.disabled = !live(n) || (!has && curOf(n) !== p);
          r.onchange = () => setOf(n, p);
          return el("td", {class: "sx-c" + (has && live(n) ? "" : " off"), title: !can ? t("sxNoAgentPlace", t("agName_" + n)) : has ? "" : t("sxNotHere")}, r); };
        const rowName = p => p === "app" ? [el("b", {text: t("sxItsApp")}), el("span", {class: "meta", text: t("sxOpen_app")})]
          : [el("b", {text: t("o_" + p)}), el("span", {class: "meta", text: t("sxOpen_" + p)})];
        // AG-9 (#444): each agent has its switch; the last one on cannot be turned off, and says why
        const onCell = n => {
          const c = el("input", {type: "checkbox", id: n === "codex" ? "sxCodexOn" : "sxOn_" + n}), last = live(n) && !names.some(o => o !== n && live(o));
          c.checked = live(n); c.disabled = last;
          c.onchange = () => { setP(SWORK, n + ".on", c.checked); const y = $("sBody").scrollTop; drawSettings(); $("sBody").scrollTop = y; };
          return el("td", {class: "sx-c", title: last ? t("sxLastOn") : ""}, c);
        };
        // new sessions: Claude's from new_session, Codex's from codex.new_session (in a terminal; the app keeps its own)
        const cxSel = (k, list, label) => { const s2 = el("select", {}, el("option", {value: "", text: t("sxAsCodex")}),
            ...list.map(x => el("option", {value: x, text: label ? t(label + x) : x}))); s2.value = getP(SWORK, "codex.new_session." + k) || "";
          s2.onchange = () => setP(SWORK, "codex.new_session." + k, s2.value || undefined); return s2; };
        // #445, #462: a list as Claude's: Codex's own models as it tells them, its config.toml's and the user's codex.models
        const cxCur = getP(SWORK, "codex.new_session.model");
        const cxModel = modelSel("codex", [(ags.codex || {}).own_model, ...(getP(SWORK, "codex.models") || [])].filter(Boolean), cxCur, t("sxAsCodex"),
          v => { setP(SWORK, "codex.new_session.model", v); draw(); });
        const cxEffort = effortSel("codex", cxCur, ["low", "medium", "high", "xhigh"], getP(SWORK, "codex.new_session.effort"), t("sxAsCodex"),
          v => setP(SWORK, "codex.new_session.effort", v));
        const NEW = {model: {claude: model, codex: cxModel}, effort: {claude: effort, codex: cxEffort},
          perm: {claude: perm, codex: cxSel("permissions", ["read-only", "workspace-write", "auto"], "cxPerm_")}};
        const newCell = (k, n) => { const x = NEW[k][n]; if (x) x.disabled = x.disabled || !live(n); return el("td", {class: "sx-c sx-in" + (live(n) ? "" : " off")}, x || null); };
        const newRow = (k, label) => el("tr", {class: "sx-new"}, el("td", {class: "sx-p"}, el("b", {text: t(label)})), ...names.map(n => newCell(k, n)));
        const sep = key => el("tr", {class: "sx-sep"}, el("td", {colspan: String(names.length + 1)}, el("span", {class: "ws-l", text: t(key)})));
        const appNote = live("codex") && curOf("codex") === "app" && names.includes("codex");
        return box.replaceChildren(el("table", {class: "sx-where"},
          el("thead", {}, el("tr", {}, el("th", {}), ...names.map(n => el("th", {text: t("agName_" + n)})))),
          el("tbody", {}, el("tr", {}, el("td", {class: "sx-p"}, el("b", {text: t("sxOnBoard")})), ...names.map(onCell)),
            sep("sxWhere"), ...places.map(p => el("tr", {}, el("td", {class: "sx-p"}, ...rowName(p)), ...names.map(n => cell(n, p)))),
            sep("sxNew"), newRow("model", "sxModel"), newRow("effort", "sxEffort"), newRow("perm", "sxPerm"))),
          el("div", {class: "shint", text: t("sxNewHint") + (appNote ? " " + t("sxCodexAppOwn") : "")}));
      }
      if (part === "codex") {
        if (!agentOn("codex")) return box.replaceChildren();  // AG-1, AG-9 (#491): off, nothing of Codex's is offered, as Claude's
        const hours = el("input", {type: "number", min: 1, value: getP(SWORK, "codex.live_hours") ?? "", placeholder: "8"});
        hours.onchange = () => setP(SWORK, "codex.live_hours", hours.value ? Number(hours.value) : undefined);
        const cxModels = el("input", {type: "text", value: (getP(SWORK, "codex.models") || []).join(", "), placeholder: catalogOf("codex") ? catalogOf("codex").models.filter(m => m.main).map(m => m.value).join(", ") : (SINFO.agents?.codex?.own_model) || ""});  // #462
        cxModels.onchange = () => { const l = cxModels.value.split(",").map(y => y.trim()).filter(Boolean); setP(SWORK, "codex.models", l.length ? l : undefined); draw(); };
        return box.replaceChildren(el("details", {class: "s-adv"}, el("summary", {text: t("advancedOf", t("agName_codex"))}),
          el("div", {class: "shint", text: t("h_codexOn")}),
          el("div", {class: "ws-q"}, el("span", {class: "ws-l", text: t("sxModels")}), cxModels),  // #445: as Claude's
          el("div", {class: "shint", text: t("sxListsHint")}),
          el("div", {class: "ws-q"}, el("span", {class: "ws-l", text: t("fCodexHours")}), hours), el("div", {class: "shint", text: t("h_codexHours")})));
      }
      if (!agentOn("claude")) return box.replaceChildren();  // #444: off, nothing of Claude's is offered
      box.replaceChildren(  // #438: its new sessions are in the table; here its Advanced
        el("details", {class: "s-adv"}, el("summary", {text: t("advancedOf", t("agName_claude"))}),
          el("div", {class: "ws-q"}, el("span", {class: "ws-l", text: t("sxModels")}), (() => { const x = el("input", {type: "text", value: (getP(SWORK, "models") || []).join(", "), placeholder: (catalogOf("claude") ? catalogOf("claude").models.filter(m => m.main).map(m => m.value) : D.models || []).join(", ")});  // #462
            x.onchange = () => { const l = x.value.split(",").map(y => y.trim()).filter(Boolean); if (l.length) SWORK.models = l; else delete SWORK.models; draw(); }; return x; })()),
          el("div", {class: "ws-q"}, el("span", {class: "ws-l", text: t("sxEfforts")}), (() => { const x = el("input", {type: "text", value: (getP(SWORK, "efforts") || []).join(", "), placeholder: ((catalogOf("claude") || {}).efforts || D.efforts || []).join(", ")});  // #462
            x.onchange = () => { const l = x.value.split(",").map(y => y.trim()).filter(Boolean); if (l.length) SWORK.efforts = l; else delete SWORK.efforts; draw(); }; return x; })()),
          el("div", {class: "shint", text: t("sxListsHint")}),
          el("div", {class: "ws-l", text: t("sxCtx")}), el("div", {class: "shint", text: t("sxCtxHint")}), ctxRows,
          el("div", {class: "ws-row ws-add"}, cm, cn, el("button", {class: "mini-btn", text: t("wsAdd"), onclick: () => {
            const m = cm.value.trim(), n = parseInt(cn.value, 10); if (!m || !(n > 0)) return; SWORK.context_window = {...(SWORK.context_window || {}), [m]: n}; draw(); }}))));
    };
    draw();
    wrap.append(box);
    return wrap;
  } else if (f.type === "textto") {  // SRC-12 (#280): a row per source; the agents its text may go to, Claude's organization
    const box = el("div", {class: "wsx tt"});
    const AG = ["claude", "codex"];
    const rules = () => (SWORK.text_to && typeof SWORK.text_to === "object") ? SWORK.text_to : {};
    const put = (src, r) => { const all = {...rules()}; if (r) all[src] = r; else delete all[src];
      if (Object.keys(all).length) SWORK.text_to = all; else delete SWORK.text_to; };
    const draw = info => {
      const acc = info.account, rows = info.sources || [];
      const row = s => {
        const r = rules()[s.src] || {}, ags = (r.agents || []).length ? r.agents : AG, org = r.claude_org;
        const save = (agents, o) => { const nr = {}; if (agents.length < AG.length) nr.agents = agents; if (o != null && agents.includes("claude")) nr.claude_org = o;
          put(s.src, Object.keys(nr).length ? nr : null); draw(info); };
        const box2 = n => { const c = el("input", {type: "checkbox"}); c.checked = ags.includes(n);
          c.onchange = () => save(AG.filter(x => x === n ? c.checked : ags.includes(x)), org); return el("td", {class: "sx-c"}, c); };
        // the organization: any, the one signed in now, or one set before (by its id) that is not signed in now
        const opts = [["", t("ttAnyOrg")], ...(acc ? [[acc.org, t("ttMine", acc.org_name || acc.org.slice(0, 8))]] : []),
          ...(org && (!acc || org !== acc.org) ? [[org, t("ttOnly", org.slice(0, 8) + "…")]] : [])];
        const oi = el("select", {class: "tt-org", disabled: !ags.includes("claude")}, ...opts.map(([v, x]) => el("option", {value: v, text: x})));
        oi.value = org || "";
        oi.onchange = () => save(ags, oi.value || null);
        const state = org == null ? "" : !acc ? t("ttNoAccount") : acc.org === org ? "" : t("ttOther");
        return el("tr", {}, el("td", {class: "sx-p"}, el("b", {text: s.name})), ...AG.map(box2),
          el("td", {}, oi, ...(state ? [el("div", {class: "meta", text: state})] : [])));
      };
      box.replaceChildren(...(rows.length ? [el("table", {class: "sx-where tt-table"},
        el("thead", {}, el("tr", {}, el("th", {}), ...AG.map(n => el("th", {text: t("agName_" + n)})), el("th", {text: t("ttOrg")}))),
        el("tbody", {}, ...rows.map(row)))] : [el("div", {class: "meta", text: t("ttNoSources")})]),
        el("div", {class: "shint", text: acc ? t("ttSignedIn", acc.org_name || acc.org) : t("ttNoAccount")}));
    };
    box.append(el("div", {class: "meta", text: t("tgLoading")}));
    api("/api/text_to", {}).then(draw).catch(x => box.replaceChildren(el("div", {class: "meta err", text: x.message})));
    wrap.append(box);
    return wrap;
  } else if (f.type === "workspace") {  // where a session for a task runs: the repositories, the task's own copy, its branch
    const ws = () => { if (!SWORK.workspace || typeof SWORK.workspace !== "object") SWORK.workspace = {}; return SWORK.workspace; };
    const D = SDEF.workspace || {}, box = el("div", {class: "wsx"});
    const val = k => (SWORK.workspace || {})[k] ?? D[k];
    const branch = () => { const b = val("branch") || {}; return b.github ?? b.bitbucket ?? null; };
    const seg = (opts, cur, on) => el("div", {class: "seg"}, ...opts.map(([v, lab]) => el("button", {class: "seg-b" + (v === cur ? " on" : ""), text: t(lab), onclick: () => { on(v); draw(); }})));
    const draw = () => {
      const roots = Array.isArray(SWORK.roots) ? SWORK.roots : (SDEF.roots || []).slice();
      const info = Object.fromEntries((WSINFO.roots || []).map(r => [r.path, r.repos]));
      const add = el("input", {type: "text", placeholder: t("wsAddPh")});
      const doAdd = () => { const v = add.value.trim(); if (!v) return; SWORK.roots = [...new Set([...roots, v])]; draw(); };
      add.onkeydown = ev => { if (ev.key === "Enter") { ev.preventDefault(); doAdd(); } };
      const mode = val("mode") || "worktree", b = branch();
      const bKind = b == null || b === "" ? "none" : b === "{key}" ? "key" : "custom";
      const rootIn = el("input", {type: "text", value: val("worktree_root") || "", placeholder: D.worktree_root || "~/worktrees"});
      rootIn.oninput = () => { if (rootIn.value.trim()) ws().worktree_root = rootIn.value.trim(); else delete ws().worktree_root; ex.textContent = ""; ex.append(...example()); };
      const custom = el("input", {type: "text", value: bKind === "custom" ? b : "", placeholder: "feature/{key}"});
      custom.oninput = () => { const v = custom.value.trim() || null; ws().branch = {github: v, bitbucket: v}; ex.textContent = ""; ex.append(...example()); };
      const example = () => { const m2 = val("mode") || "worktree", b2 = branch(), k2 = b2 == null || b2 === "" ? "none" : b2 === "{key}" ? "key" : "custom";
        const r2 = val("worktree_root") || "~/worktrees";
        const f2 = s => s.replace(/\{root\}/g, r2).replace(/\{repo\}/g, "my-service").replace(/\{key\}/g, "ABC-123");
        return [el("b", {text: "ABC-123"}), " → ", t("wsExIn"), " ", el("b", {text: "my-service"}), " → ",
          m2 === "clone" ? t("wsExRepo", (roots[0] || "~/work").replace(/\/$/, "") + "/my-service") : el("code", {text: f2("{root}/{key}/{repo}")}),
          " · ", k2 === "none" ? t("wsExNoBranch") : t("wsExBranch", f2(b2))]; };
      const ex = el("div", {class: "ws-ex"}, ...example());
      const remembered = WSINFO.remembered || [];
      // S-12: the places the board made; removing one shows first what would be lost, then removes on a second click
      const placesBox = el("div", {class: "ws-list"}, el("div", {class: "meta", text: t("tgLoading")}));
      const placeRow = p => {
        const lost = el("div", {class: "meta pl-lost"}), x = xBtn({class: "icon s-x", title: t("plRemove")});
        const row = el("div", {class: "ws-row pl-row"}, el("b", {class: "ws-pre", text: p.name}), el("span", {class: "ws-path", text: homeShort(p.path)}),
          el("span", {class: "meta", text: [p.key, p.repos.join(", "), p.live ? t("plLive", p.live) : "", p.idle ? t("plIdle") : ""].filter(Boolean).join(" · ")}), x, lost);
        const lostText = placeLostText;
        if (p.stale_lost) lost.textContent = t("plKept") + " " + lostText(p.stale_lost);  // S-13: old, but something would be lost
        x.onclick = async () => {
          x.disabled = true;
          try {
            const r = await api("/api/places/remove", {path: p.path, confirm: x.dataset.confirm === "1"});
            if (r.lost) {
              lost.textContent = lostText(r.lost);
              x.textContent = t("plRemoveAnyway"); x.classList.add("danger"); x.dataset.confirm = "1";
            } else { row.remove(); toast(t("plRemoved", p.name)); }
          } catch (e) { toast(e.message); }
          x.disabled = false;
        };
        if (!p.legacy) {  // S-6: one more of my repositories in the place
          const inp = el("input", {type: "text", list: "projList", placeholder: t("plAddRepoPh")});
          const add = el("button", {class: "mini-btn", text: t("plAddRepo"), onclick: async () => {
            if (!inp.value.trim()) return;
            add.disabled = true;
            try { await api("/api/places/add_repo", {path: p.path, repo: inp.value.trim()}); p.repos.push(inp.value.trim().split("/").filter(Boolean).pop()); row.replaceWith(placeRow(p)); toast(t("plRepoAdded")); }
            catch (e) { toast(e.message); }
            add.disabled = false;
          }});
          row.append(el("div", {class: "pl-add"}, inp, add));
        }
        return row;
      };
      if (!$("projList").children.length) loadProjects().catch(() => {});
      api("/api/places").then(r => placesBox.replaceChildren(...(r.places.length ? r.places.map(placeRow) : [el("div", {class: "meta", text: t("plNone")})]),
        ...(r.removed.length ? [el("div", {class: "meta pl-gone", text: t("plGone") + " " + r.removed.map(g => g.name + " (" + new Date(g.at * 1000).toLocaleDateString() + ")").join(", ")})] : [])))
        .catch(e => placesBox.replaceChildren(el("div", {class: "meta", text: e.message})));
      box.replaceChildren(...[  // replaceChildren writes a null child as the text "null": the rows left out are dropped
        el("h4", {text: t("wsRepos")}), el("div", {class: "shint", text: t("h_wsRepos")}),
        el("div", {class: "ws-list"}, ...roots.map((r, i) => el("div", {class: "ws-row"}, el("span", {class: "ws-path", text: r}),
          el("span", {class: "meta", text: r in info ? (info[r] == null ? t("wsNoDir") : t("wsRepoN", info[r])) : t("wsNew")}),
          xBtn({class: "icon s-x", title: t("setRemove"), onclick: () => { SWORK.roots = roots.filter((_, j) => j !== i); draw(); }}))),
          el("div", {class: "ws-row ws-add"}, add, el("button", {class: "mini-btn", text: t("wsAdd"), onclick: doAdd}))),
        el("h4", {text: t("wsTask")}), ex,
        el("div", {class: "ws-q"}, el("span", {class: "ws-l", text: t("wsMode")}),
          seg([["worktree", "wsModeCopy"], ["clone", "wsModeRepo"]], mode, v => { ws().mode = v; })),
        mode === "worktree" ? el("div", {class: "ws-q"}, el("span", {class: "ws-l", text: t("wsRoot")}), rootIn, testBtn("dir", () => ({path: rootIn.value.trim() || D.worktree_root}))) : null,
        el("div", {class: "ws-q"}, el("span", {class: "ws-l", text: t("wsBranch")}),
          seg([["none", "wsBranchNone"], ["key", "wsBranchKey"], ["custom", "wsBranchCustom"]], bKind,
            v => { ws().branch = v === "none" ? {github: null, bitbucket: null} : v === "key" ? {github: "{key}", bitbucket: "{key}"} : {github: "feature/{key}", bitbucket: "feature/{key}"}; }),
          bKind === "custom" ? custom : null),
        el("h4", {text: t("wsKnown")}), el("div", {class: "shint", text: t(remembered.length ? "h_wsKnown" : "wsKnownNone")}),
        remembered.length ? el("div", {class: "ws-list"}, ...remembered.map(r => el("div", {class: "ws-row"},
          el("b", {class: "ws-pre", text: r.prefix}), el("span", {class: "ws-path", text: r.dir}), el("span", {class: "meta", text: t(r.how === "set" ? "wsSet" : "wsLearned")}),
          xBtn({class: "icon s-x", title: t("wsForget"), onclick: async () => {
            if (r.how === "set") { if (SWORK.dir_by_prefix) delete SWORK.dir_by_prefix[r.prefix]; }
            else { try { await api("/api/workspace/forget", {prefix: r.prefix}); } catch (_) {} }
            WSINFO.remembered = remembered.filter(x => x !== r); draw(); }})))) : null,
        el("h4", {text: t("wsPlaces")}), el("div", {class: "shint", text: t("h_wsPlaces")}), placesBox,
        el("details", {class: "s-adv"}, el("summary", {text: t("advanced")}),
          el("div", {class: "ws-q"}, el("span", {class: "ws-l", text: t("fWsHousekeep")}), (() => { const x = el("input", {type: "number", min: 0, value: val("housekeeping_days") ?? 7});
            x.oninput = () => { const n = parseInt(x.value, 10); if (Number.isFinite(n) && n >= 0) ws().housekeeping_days = n; else delete ws().housekeeping_days; }; return x; })()),
          el("div", {class: "shint", text: t("h_wsHousekeep")}),
          el("label", {class: "ws-q"}, (() => { const c = el("input", {type: "checkbox"}); c.checked = val("fetch") !== false;
            c.onchange = () => { ws().fetch = c.checked; }; return c; })(), t("fWsFetch")))].filter(Boolean));
    };
    draw();
    wrap.append(box);
    return wrap;
  } else if (f.type === "taskgroups") {  // groups of the Tasks window: a tracker and what it shows, with a live preview
    const groups = () => { if (!Array.isArray(getP(obj, f.key))) setP(obj, f.key, []); return getP(obj, f.key); };
    const modern = g => {  // an older Jira group becomes the current shape on its first change
      if (!g.source) { g.source = "jira"; if (g.jira) g.instance = g.jira; g.show = g.board ? "sprint" : "custom"; if (g.jql) g.query = g.jql; delete g.jira; delete g.jql; }
      return g;
    };
    const view = g => g.source ? g : {...g, source: "jira", instance: g.jira, show: g.board ? "sprint" : "custom", query: g.jql};
    const srcOf = g => TSOURCES.find(x => x.source === view(g).source && (x.instance || "") === (view(g).instance || "")) || TSOURCES.find(x => x.source === view(g).source);
    const autoTitle = g => { const v = view(g), sl = (srcOf(g) || {}).label || v.source;
      return [v.show === "sprint" ? (v.source === "linear" ? t("tshow_cycle") + (v.team ? " · " + v.team : "") : v.source === "github" ? t("tshow_iteration", "").trim() + (v.project ? " · " + v.project : "")
        : t("tshow_sprint", "") .trim() + (v.board ? " · " + t("tshowBoard", v.board) : "")) : t("tshow_" + (v.show || "mine")) + (v.show === "project" && v.project ? " · " + v.project : ""), sl].join(" · "); };
    const pick = x => x && typeof x === "object" ? (x[LANG] || x.en || Object.values(x)[0]) : x;
    const titleOf = g => { const r = prev.get(g);  // the server fills {sprint} with the sprint's name; until it answers, "…"
      return g.title ? (r && r.title ? pick(r.title) : pick(g.title).replace("{sprint}", "…")) : autoTitle(g); };
    const open = new Set(), prev = new Map(), box = el("div", {class: "mrules tg"});
    let timer = null;
    const asked = new WeakMap();  // a group's latest preview request: an earlier answer that comes later is dropped
    const loadPreview = (g, node) => { clearTimeout(timer); node.replaceChildren(el("span", {class: "meta", text: t("tgLoading")}));
      const n = (asked.get(g) || 0) + 1; asked.set(g, n);
      timer = setTimeout(async () => {
        try { const r = await api("/api/tasks/preview", {group: view(g)}); if (asked.get(g) !== n) return; prev.set(g, r); paintPreview(g, node); redrawLines(); }
        catch (x) { if (asked.get(g) === n) node.replaceChildren(el("span", {class: "meta", text: x.message})); } }, 500); };
    const paintPreview = (g, node) => { const r = prev.get(g); if (!r) return;
      node.replaceChildren(r.error ? el("span", {class: "meta err", text: r.error}) : el("div", {},
        el("b", {text: t("tgCount", r.count)}), ...r.issues.map(i => el("div", {class: "tg-i"}, el("span", {class: "pk-key", text: i.key}), el("span", {text: i.summary})))));
    };
    const field = (lab, input) => el("label", {class: "mr-f"}, el("span", {text: t(lab)}), input);
    const editor = g => {
      const v = view(g), pv = el("div", {class: "tg-prev"});
      const changed = () => { redrawLines(); loadPreview(g, pv); };
      const src = el("select", {}, ...TSOURCES.map((x, i) => el("option", {value: i, text: x.label})));
      src.value = Math.max(0, TSOURCES.indexOf(srcOf(g)));
      src.onchange = () => { modern(g); const x = TSOURCES[+src.value]; g.source = x.source; if (x.instance) g.instance = x.instance; else delete g.instance;
        if (!(TSHOWS[g.source] || []).includes(g.show)) g.show = "mine"; delete g.board; delete g.team; delete g.scope; delete g.query; draw(); };
      const shows = el("div", {class: "seg"}, ...(TSHOWS[v.source] || []).map(sh => el("button", {class: "seg-b" + (sh === (v.show || "mine") ? " on" : ""),
        text: sh === "sprint" && v.source === "linear" ? t("tshow_cycle") : sh === "sprint" && v.source === "github" ? t("tshowL_iteration") : t("tshowL_" + sh),
        onclick: () => { modern(g); if (g.show !== sh) { delete g.query; if (sh !== "sprint") delete g.board; if (sh !== "project") delete g.view; if (sh !== "sprint" && sh !== "project") delete g.project; } g.show = sh; prev.delete(g); draw(); }})));  // a query belongs to the choice it was written for
      const rows = [field("tgSource", src), el("div", {class: "mr-f mr-wide"}, el("span", {text: t("tgShow")}), shows)];
      if (v.show === "sprint" && v.source === "jira") {
        const dl = el("datalist", {id: "tgBoards"}), inp = el("input", {type: "text", list: "tgBoards", value: g.board || "", placeholder: t("tgBoardPh")});
        let bt = null;
        inp.oninput = () => { clearTimeout(bt); const q = inp.value.trim(); const m = q.match(/^(\d+)\b/);
          if (m) { modern(g); g.board = +m[1]; changed(); return; }
          bt = setTimeout(async () => { try { const r = await api("/api/tasks/boards", {instance: v.instance, q});
            dl.replaceChildren(...(r.boards || []).map(b => el("option", {value: b.id + " — " + b.name}))); } catch (_) {} }, 350); };
        rows.push(field("tgBoard", el("span", {class: "tg-in"}, inp, dl)));
      }
      if (v.show === "sprint" && v.source === "linear") {
        const sel = el("select", {}, el("option", {value: "", text: "—"}), ...(v.team ? [el("option", {value: v.team, text: v.team})] : []));
        sel.value = v.team || "";
        api("/api/tasks/teams", {instance: v.instance}).then(r => { sel.replaceChildren(el("option", {value: "", text: "—"}),
          ...(r.teams || []).map(x => el("option", {value: x.key, text: x.key + " — " + x.name}))); sel.value = g.team || ""; }).catch(() => {});
        sel.onchange = () => { modern(g); if (sel.value) g.team = sel.value; else delete g.team; changed(); };
        rows.push(field("tgTeam", sel));
      }
      const ghProject = v.source === "github" && (v.show === "sprint" || v.show === "project");
      if (ghProject) {  // a GitHub project: the user's and their organizations' to pick from, or typed (owner/number or its URL)
        const dl = el("datalist", {id: "tgProjects"}), inp = el("input", {type: "text", list: "tgProjects", value: g.project || "", placeholder: "my-org/7"});
        api("/api/tasks/projects", {}).then(r => { if (r.error) return;
          dl.replaceChildren(...(r.projects || []).map(x => el("option", {value: x.owner + "/" + x.number, label: x.title}))); }).catch(() => {});
        inp.oninput = () => { modern(g); const val = inp.value.trim(); if (val) g.project = val; else delete g.project; delete g.view; changed(); };
        inp.onchange = () => draw();  // the views of the project just chosen
        rows.push(field("tgProject", el("span", {class: "tg-in"}, inp, dl)));
        if (v.show === "project" && g.project) {
          const sel = el("select", {}, el("option", {value: "", text: t("tgNoView")}), ...(g.view ? [el("option", {value: g.view, text: "#" + g.view})] : []));
          sel.value = g.view || "";
          api("/api/tasks/views", {project: g.project}).then(r => { if (r.error) return;
            sel.replaceChildren(el("option", {value: "", text: t("tgNoView")}), ...(r.views || []).map(x => el("option", {value: x.number, text: x.name + (x.filter ? " — " + x.filter : "")})));
            sel.value = g.view || ""; }).catch(() => {});
          sel.onchange = () => { modern(g); if (sel.value) g.view = +sel.value; else delete g.view; changed(); };
          rows.push(field("tgView", sel));
        }
        const ta = el("textarea", {rows: 2, placeholder: t(v.show === "sprint" ? "tgIterQueryPh" : "tgProjQueryPh")});
        ta.value = v.query || "";
        ta.oninput = () => { modern(g); if (ta.value.trim()) g.query = ta.value.trim(); else delete g.query; changed(); };
        rows.push(el("label", {class: "mr-f mr-wide"}, el("span", {text: t("tgProjQuery")}), ta));
      }
      if (v.show === "custom" || (v.show === "sprint" && v.source === "jira")) {
        const ta = el("textarea", {rows: 2, placeholder: v.show === "sprint" ? t("tgSprintQueryPh") : v.source === "github" ? t("tgGhQueryPh") : t("tgJqlPh")});
        ta.value = v.query || "";
        ta.oninput = () => { modern(g); if (ta.value.trim()) g.query = ta.value.trim(); else delete g.query; changed(); };
        rows.push(el("label", {class: "mr-f mr-wide"}, el("span", {text: t(v.show === "sprint" ? "tgSprintQuery" : "tgQuery")}), ta));
      }
      if (v.source === "github" && !ghProject) {
        const sc = el("input", {type: "text", value: v.scope || "", placeholder: "org:my-org"});
        sc.oninput = () => { modern(g); if (sc.value.trim()) g.scope = sc.value.trim(); else delete g.scope; changed(); };
        rows.push(field("tgScope", sc));
      }
      const ti = el("input", {type: "text", value: g.title ? pick(g.title) : "", placeholder: autoTitle(g)});  // the template, {sprint} included
      ti.oninput = () => { if (ti.value.trim()) g.title = ti.value.trim(); else delete g.title; redrawLines(); };
      rows.push(field("tgTitle", ti));
      const ex = el("input", {type: "checkbox"}); ex.checked = !!g.exclude_previous;
      ex.onchange = () => { if (ex.checked) g.exclude_previous = true; else delete g.exclude_previous; changed(); };
      rows.push(el("label", {class: "mr-f mr-wide tg-chk"}, ex, el("span", {text: t("tgExclude")})));
      const num = (k, lab) => { const x = el("input", {type: k === "limit" ? "number" : "text", value: g[k] ?? "", placeholder: k === "limit" ? "100" : "—"});
        x.oninput = () => { const val = x.value.trim(); if (!val) delete g[k]; else g[k] = k === "limit" ? +val : val; if (k === "limit") changed(); }; return field(lab, x); };
      const adv = el("details", {class: "s-adv mr-wide"}, el("summary", {text: t("advanced")}), el("div", {class: "mr-edit tg-adv"},
        num("limit", "fLimit"), num("model", "tgModel"), num("effort", "tgEffort"), el("div", {class: "shint mr-wide", text: t("tgModelHint")})));
      const ed = el("div", {class: "mr-edit"}, ...rows, adv, el("div", {class: "mr-wide"}, el("span", {class: "meta", text: t("tgPreview")}), pv));
      if (prev.has(g)) paintPreview(g, pv); else loadPreview(g, pv);
      return ed;
    };
    const line = (g, i, all) => {
      const r = prev.get(g), mv = d => { [all[i], all[i + d]] = [all[i + d], all[i]]; draw(); };
      return el("div", {class: "mr-line" + (open.has(g) ? " on" : "")},
        el("span", {class: "mr-sum", onclick: () => { open.has(g) ? open.delete(g) : open.add(g); draw(); }},
          el("span", {class: "mr-box", text: (srcOf(g) || {}).label || view(g).source}), el("b", {class: "mr-c", text: titleOf(g)})),
        el("span", {class: "mr-act", text: r ? (r.error ? "!" : t("tgCount", r.count)) : "…"}),
        el("span", {class: "mr-btns"},
          el("button", {class: "icon", text: "↑", title: t("mrUp"), disabled: i === 0 ? "" : null, onclick: () => mv(-1)}),
          el("button", {class: "icon", text: "↓", title: t("mrDown"), disabled: i === all.length - 1 ? "" : null, onclick: () => mv(1)}),
          xBtn({class: "icon s-x", title: t("setRemove"), onclick: () => { all.splice(i, 1); draw(); }})));
    };
    let redrawLines = () => {};
    const draw = () => {
      const all = Array.isArray(getP(obj, f.key)) ? getP(obj, f.key) : [];
      redrawLines = () => box.querySelectorAll(":scope > .mr-line").forEach((ln, i) => ln.replaceWith(line(all[i], i, all)));
      box.replaceChildren(...all.flatMap((g, i) => open.has(g) ? [line(g, i, all), editor(g)] : [line(g, i, all)]),
        TSOURCES.length ? el("button", {class: "s-add", text: t("tgAdd"), onclick: () => { const x = TSOURCES[0], g = {source: x.source, show: "mine", ...(x.instance ? {instance: x.instance} : {})};
          groups().push(g); open.add(g); draw(); }}) : el("div", {class: "meta", text: t("tgNoSources")}));
      all.forEach(g => { if (!prev.has(g) && !open.has(g)) api("/api/tasks/preview", {group: view(g)}).then(r => { prev.set(g, r); redrawLines(); }).catch(() => {}); });
    };
    draw();
    wrap.classList.add("grow"); wrap.append(box);
    if (f.hint) wrap.insertBefore(el("div", {class: "shint", text: lbl(f.hint)}), box);
    return wrap;
  } else if (f.type === "querywriter") {  // what to watch, in the user's words: Claude writes the queries below from it
    if (obj.preset) { wrap.style.display = "none"; return wrap; }  // a built-in list's queries are its own
    const ta = el("textarea", {rows: 2, placeholder: t("qwPh")}); ta.value = cur || "";
    ta.oninput = () => setP(obj, f.key, ta.value.trim() || undefined);
    const out = el("div", {class: "qw-out"});
    const note = QW_NOTES.get(obj);  // what the last writing gave: per source what it found, and why
    if (note) out.append(...note.lines.map(([lab, n, why, err]) => el("div", {class: "qw-line" + (err ? " err" : "")},
      el("b", {text: lab}), el("span", {class: "qw-n", text: err ? err : t("qwFound", n)}), why ? el("span", {class: "qw-why", text: why}) : null)),
      el("div", {class: "shint", text: t("qwCost", note.cost)}),
      // the queries it replaced: back in one click
      note.before ? el("button", {class: "mini qw-undo", text: t("qwUndo"), title: t("qwUndoTip"), onclick: () => {
        for (const [k, v] of Object.entries(note.before)) { if (v === undefined) delete obj.match[k]; else obj.match[k] = v; }
        QW_NOTES.delete(obj); drawSettings(); }}) : null);
    const go = async () => {
      const want = ta.value.trim();
      if (!want) { ta.focus(); return; }
      // a source a list already reads otherwise (a Linear view or filter, a GitHub project) is not given words on top of it
      // #478: for the sources chosen as chips; none chosen: every connected one, and Claude picks (its queries light their chips)
      const m = obj.match || {}, on = LS_ON.get(obj) || new Set();
      const free = LSOURCES.filter(s => s.connected !== false && !s.asks.slice(1).some(k => m[k]));
      const chosen = free.filter(s => on.has(s.name) || (m[s.name] || "").trim());
      const fill = (chosen.length ? chosen : free).map(s => s.name);
      if (!fill.length) { out.replaceChildren(el("div", {class: "shint", text: t("qwNoSource")})); return; }
      write.disabled = true;
      try {
        let j = await api("/api/lists/write", {want, fill});
        const id = j.id;
        while (j.state === "running") {
          out.replaceChildren(el("div", {class: "qw-step", text: t("qwStep_" + j.step)}));
          await new Promise(r => setTimeout(r, 1500));
          j = await api("/api/lists/write/status", {id});
        }
        if (j.state !== "done") { const code = "qwErr_" + (j.error || "").replace(/\W+/g, "_"); throw new Error(I18N.en[code] ? t(code) : j.error || "?"); }
        const r = j.result;
        obj.match = obj.match || {};
        const before = {}; let replaced = false;
        for (const [k, q] of Object.entries(r.queries)) { before[k] = obj.match[k]; if ((obj.match[k] || "").trim() && obj.match[k] !== q) replaced = true; obj.match[k] = q; }
        if (!(obj.title || "").trim() && r.title) obj.title = r.title;
        QW_NOTES.set(obj, {cost: (j.cost || 0).toFixed(2), lines: Object.keys(r.queries).map(k => {
          const fd = (r.found || {})[k] || {}, lab = (LSOURCES.find(s => s.name === k) || {label: k}).label;
          return [lab, fd.count >= 50 ? "50+" : fd.count || 0, r.why[k] || "", fd.error || ""]; }), before: replaced ? before : null});
        drawSettings();
      } catch (x) { out.replaceChildren(el("div", {class: "qw-line err", text: t("qwFailed", x.message)})); }
      finally { write.disabled = false; }
    };
    // one button (#478): it writes the chosen sources' queries, replacing what is there; what it replaced comes back
    const write = el("button", {class: "primary mini", text: t("qwWrite"), title: t("qwWriteTip"), onclick: () => go()});
    wrap.classList.add("grow");
    wrap.append(ta, el("div", {class: "qw-btns"}, write), out);
    if (f.hint) wrap.insertBefore(el("div", {class: "shint", text: lbl(f.hint)}), ta);
    return wrap;
  } else if (f.type === "listrules") {  // a list's rules: where each item goes; the same kind of list as attention rules
    const list = Array.isArray(cur) ? cur : [];
    const age = (r, k, lab) => { const x = el("input", {type: "number", min: "0", step: "1", value: r[k] ?? "", placeholder: "—"});
      x.oninput = () => { const n = parseFloat(x.value); if (n >= 0) r[k] = n; else delete r[k]; }; return [lab, x, k]; };
    const news = r => { const x = el("select", {}, ...["", "new", "comments", "status"].map(k => el("option", {value: k, text: t("lrNews_" + (k || "any"))})));
      x.value = r.news || ""; x.oninput = () => { if (x.value) r.news = x.value; else delete r.news; }; return ["lrNews", x, "news"]; };
    // a preset's own pills are codes, named in the board's language (a name typed here is a pill of that name)
    const own = {jira: ["fyi"], github: ["assigned", "mine", "involved"]}[obj.preset] || [];
    const bi = !!obj.builtin;  // RAD-21: a built-in list's rules put rows into pills or hide them; never on the strip
    const actions = bi ? ["hide"] : ["waits", ...own, "hide"];
    // the preview: the items of the list's last poll, placed by these rules as they are edited; what moves is marked
    const pv = el("div", {class: "lpv"}), shut = new Set(), opened = new Set(), full = new Set();
    const title = () => (obj.title || "").trim();
    let last = null, sticky = -1, hover = null;  // the last answer; the open rule; what the mouse is on (a rule, a row, an item)
    const point = () => {  // what the editor points at, on the board: the items' tiles, and the pills that hold them
      if (!last || last.state !== "ok" || !last.feed) return pvHighlight(null);
      const sel = hover || (sticky >= 0 ? {rule: sticky} : null);
      if (!sel) return pvHighlight(null);
      const scroll = !!hover;  // the open rule lights up where it is; a hovered one is brought into view
      const its = last.items.filter(x => sel.rid ? x.rid === sel.rid : "to" in sel ? x.to === sel.to : x.rule === sel.rule);
      const at = Object.fromEntries(last.feed.items.map(x => [x.rid, x]));
      const rks = new Set(its.map(x => x.rid)), gs = new Set(its.map(x => at[x.rid]).filter(x => x && !x.urgent).map(x => x.group));
      pvHighlight({rks, gs}, scroll);
    };
    const aim = h => { hover = h; point(); };
    const tName = to => to === null ? t("pvNone") : to === "" ? title() : actions.includes(to) ? t("lrTo_" + to) : to;
    const paint = r => {
      last = r;
      if (!r || r.state !== "ok") { pv.replaceChildren(el("div", {class: "shint", text: t(r && r.state === "waiting" ? "pvWaiting" : "pvUnsaved")})); box.counts(() => "");
        if (PREVIEW && PREVIEW.title === title()) boardPreview(null); return; }
      if (r.feed && pv.offsetParent) {  // the board shows the draft: the moved items blink once when what moves changes
        const moved = new Set(r.items.filter(x => x.from !== x.to).map(x => x.rid)), was = PREVIEW && PREVIEW.title === title() ? PREVIEW.moved : new Set();
        boardPreview({feed: r.feed, gid: r.feed.draft, ts: Radar.feed("lists") && Radar.feed("lists").ts, title: title(), moved, again: ask});
        if ([...moved].some(x => !was.has(x))) pvBlink();
        $("dSettings").classList.add("pv-live");
      }
      point();
      const order = ["waits", "", ...list.map(x => (x.to || "").trim()).filter(x => x && !["waits", "hide", "pill", title()].includes(x)), ...r.items.flatMap(x => [x.from, x.to]).filter(x => x !== "hide" && x !== null), "hide", null];
      const targets = order.filter((x, i) => order.indexOf(x) === i && r.items.some(it => it.to === x || it.from === x));
      const moved = r.items.filter(x => x.from !== x.to).length;
      const at = new Date(r.ts * 1000).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"});
      const head = el("div", {class: "lpv-head"}, el("b", {text: t("pvHead")}), el("span", {class: "lpv-at", text: t("pvAt", at)}),
        el("span", {class: "lpv-moved" + (moved ? " on" : ""), text: moved ? t("pvMoved", moved) : t("pvNoMove")}));
      const rows = targets.map(to => {
        const here = r.items.filter(x => x.to === to), gone = r.items.filter(x => x.from === to && x.to !== to);
        const came = here.filter(x => x.from !== to), k = String(to);
        const line = it => el("div", {class: "lpv-it" + (it.from !== it.to ? " moved" : ""), onmouseenter: () => aim({rid: it.rid}), onmouseleave: () => aim(null)},
          el("a", {href: it.url || "#", target: "_blank", rel: "noopener", text: it.key || "", class: "lpv-key"}), el("span", {class: "lpv-t", text: it.title, title: it.title}),
          it.attn ? el("span", {class: "lpv-attn", text: t("pvAttn_" + it.attn), title: t("pvAttnTip")}) : "",
          it.from !== it.to ? el("span", {class: "lpv-was", text: (it.from === to ? t("pvNow", tName(it.to)) : t("pvWas", tName(it.from)))}) : "");
        const d = el("details", {class: "lpv-row t-" + (to === null ? "none" : to === "" ? "own" : to)},
          el("summary", {onmouseenter: () => aim({to}), onmouseleave: () => aim(null)}, el("span", {class: "lpv-name", text: tName(to)}), el("span", {class: "lpv-n", text: String(here.length)}),
            came.length ? el("span", {class: "lpv-d in", text: "+" + came.length}) : "", gone.length ? el("span", {class: "lpv-d out", text: "−" + gone.length}) : ""),
          ...[...came, ...gone].map(line));
        const stay = here.filter(x => x.from === to), few = full.has(k) ? stay : stay.slice(0, 8);  // what stays: a few, the rest on a click
        d.append(...few.map(line));
        if (stay.length > few.length) { const more = el("button", {class: "lpv-more", text: t("pvMore", stay.length - few.length),
          onclick: () => { full.add(k); more.replaceWith(...stay.slice(few.length).map(line)); }}); d.append(more); }
        d.open = opened.has(k) || (came.length > 0 && !shut.has(k));  // open where items arrive; where they left, on a click
        d.ontoggle = () => { if (d.open) { opened.add(k); shut.delete(k); } else { shut.add(k); opened.delete(k); } };
        return d;
      });
      pv.replaceChildren(head, ...rows, ...(r.pending ? [el("div", {class: "shint", text: t("pvPending")})] : []),
        el("div", {class: "shint", text: t("pvHint")}));
      if (r.pending) { clearTimeout(timer); timer = setTimeout(ask, 3000); }  // the verdicts are being asked: look again soon
      const per = {}; for (const x of r.items) if (x.rule != null) per[x.rule] = (per[x.rule] || 0) + 1;
      box.counts(i => per[i] ? String(per[i]) : "");
    };
    let timer = null, seq = 0;
    const ask = () => { if (bi) return; clearTimeout(timer); timer = setTimeout(async () => {
      const n = ++seq;
      try { const r = await api("/api/lists/placement", {list: {title: title(), match: obj.match || {}}, rules: list, draft: true}); if (n === seq) paint(r); } catch (_) {}
    }, 350); };
    const box = ruleListEditor({list, attach: () => setP(obj, f.key, list), field: "to", free: true, changed: ask,
      focus: i => aim(i == null ? null : {rule: i}), sticky: i => { sticky = i; },
      names: () => [...new Set(list.map(r => r.to).filter(x => x && !actions.includes(x)))],
      scope: bi ? {key: "state", label: "lsAction", options: () => ["", "answer", "review", "mypr", "message", "meeting", "build"],
        name: k => k ? t("rsAct_" + k) : t("lrVerdict_any")}
        : {key: "verdict", label: "lrVerdict", options: () => ["", "waits", "fyi", "assigned", "mine", "involved"],
        name: k => t("lrVerdict_" + (k || "any"))},
      conds: bi ? [["who", "arWho"], ["key", "arKey"], ["where", "arWhere"], ["text", "arText", true]]
        : [["who", "arWho"], ["key", "arKey"], ["state", "arState"], ["where", "arWhere"], ["text", "arText", true]],
      actions, actionKey: "lrTo_", dflt: bi ? "hide" : "waits",
      extra: r => [bi ? null : news(r), age(r, "older_than", "arOlder"), age(r, "newer_than", "arNewer")].filter(Boolean),
      sumExtra: r => [r.news ? t("lrNews_" + r.news) : "", r.older_than != null ? t("arOlderSum", r.older_than) : "", r.newer_than != null ? t("arNewerSum", r.newer_than) : ""].filter(Boolean),
      hint: () => t("h_lrRules"), fresh: () => ({to: bi ? "hide" : "waits"}), allKey: "lrAll"});
    wrap.classList.add("grow"); wrap.append(box, ...(bi ? [] : [pv]));
    setTimeout(() => { const it = wrap.closest("details.sitem");  // the list folded: the board is itself again; unfolded: the draft
      if (it) it.addEventListener("toggle", () => { if (!it.open && PREVIEW && PREVIEW.title === title()) pvOff(); else if (it.open) ask(); }); });
    if (f.hint) wrap.insertBefore(el("div", {class: "shint", text: lbl(f.hint)}), box);
    return wrap;
  } else if (f.type === "attnrules") {  // attention rules over every feed, the same kind of list as a list's rules
    const list = clone(ARULES);
    // a rule's source: a feed, or a list by its title (its items' states are those of "lists"); the feeds lists replaced are not offered
    const titles = () => (SWORK.lists || []).map(l => (l.title || "").trim()).filter(Boolean);
    const states = r => { const ss = (Array.isArray(r.source) ? r.source : r.source ? [r.source] : []); return ss.length ? [...new Set(ss.flatMap(x => ASTATES[titles().includes(x) ? "lists" : x] || []))] : ["me"]; };
    const age = (r, k, lab) => { const x = el("input", {type: "number", min: "0", step: "1", value: r[k] ?? "", placeholder: "—"});
      x.oninput = () => { const n = parseFloat(x.value); if (n >= 0) r[k] = n; else delete r[k]; }; return [lab, x, k]; };
    const box = ruleListEditor({list, attach: () => setP(obj, f.key, list),
      scope: {key: "source", label: "arSource", options: () => ["", ...Object.keys(ASTATES).filter(k => !["questions", "issues", "lists"].includes(k)), ...titles()],
        name: k => !k ? t("arAnySrc") : titles().includes(k) ? t("arList", k) : t("arSrc_" + k)},
      conds: [["where", "arWhere"], ["who", "arWho"], ["key", "arKey"], ["state", "arState"], ["text", "arText", true]],
      actions: ["me", "fyi", "hide"], actionKey: "ara_", dflt: "me",
      extra: r => [age(r, "older_than", "arOlder"), age(r, "newer_than", "arNewer")],
      sumExtra: r => [r.older_than != null ? t("arOlderSum", r.older_than) : "", r.newer_than != null ? t("arNewerSum", r.newer_than) : ""].filter(Boolean),
      hint: r => t("h_arPatterns") + " " + t("arStates", states(r).join(", ")), fresh: () => ({action: "hide"})});
    wrap.classList.add("grow"); wrap.append(box);
    if (f.hint) wrap.insertBefore(el("div", {class: "shint", text: lbl(f.hint)}), box);
    return wrap;
  } else if (f.type === "themes") {  // the themes as small previews; a click shows it on the page at once
    const sel0 = THEMES.includes(cur) ? cur : "aurora";
    const grid = el("div", {class: "tp-grid"}), doc = themeDoc();
    const cards = THEMES.map(th => el("button", {class: "tp", title: t("theme_" + th), "data-th": th,
      onclick: () => { setP(obj, f.key, th === "aurora" ? undefined : th); applyTheme(th); mark(th); }},
      th === "system" ? el("div", {class: "tp-split"}, themePreview("light", doc), themePreview("dark", doc)) : themePreview(th, doc),
      el("span", {class: "tp-name", text: t("theme_" + th)})));
    const mark = sel => cards.forEach(c => c.setAttribute("aria-pressed", String(c.classList.toggle("on", c.dataset.th === sel))));  // PANE-18
    grid.append(...cards); mark(sel0);
    wrap.append(grid, el("div", {class: "panel-reset"}, el("button", {id: "resetPanels", type: "button",
      text: t("panesReset"), onclick: () => { resetPanels(); drawSettings(); }}), el("span", {class: "shint", text: t("paneMoveHint")})));
    return wrap;
  } else if (f.type === "catalog") {  // every configured source as one row: kind, host, check, switch, remove
    const box = el("div", {class: "objlist catalog"});
    const stored = k => { const v = getP(obj, k.key); return Array.isArray(v) ? v : v && typeof v === "object" ? [v] : []; };
    const shown = k => {  // a source on by default (GitHub) shows its default until it is edited
      const v = stored(k), d = getP(SDEF, k.key);
      if (v.length || getP(obj, k.key) !== undefined || !d) return v;
      return Array.isArray(d) ? d.map(clone) : [clone(d)];  // a list's default is its items: none for an empty one (no blank Jira row)
    };
    const keep = (k, it) => { if (getP(obj, k.key) === undefined) setP(obj, k.key, k.many ? [it] : it); };  // a shown default becomes the user's
    const remove = (k, it) => {
      if (k.many) { const l = stored(k); l.splice(l.indexOf(it), 1); setP(obj, k.key, l); }
      else setP(obj, k.key, getP(SDEF, k.key) ? null : undefined);  // null switches off a source that is on by default
      draw();
    };
    const add = k => {
      const it = clone(k.blank); OPEN_ITEMS.add(it);
      if (k.many) { const l = Array.isArray(getP(obj, k.key)) ? getP(obj, k.key) : stored(k); l.push(it); setP(obj, k.key, l); } else setP(obj, k.key, it);
      draw();
    };
    const row = (k, it) => {
      const on = it.enabled !== false, spath = k.many ? k.key + "[" + Math.max(0, stored(k).indexOf(it)) + "]" : k.key;
      OBJ_PATH.set(it, spath);
      const chk = el("input", {type: "checkbox", class: "switch", title: t("setEnabled"), ...(on ? {checked: ""} : {})});
      const sub = el("span", {class: "s-sub", text: k.sub(it) || ""});
      const d = el("details", {class: "sitem" + (on ? "" : " off"), ...(OPEN_ITEMS.has(it) ? {open: ""} : {})},
        el("summary", {}, el("span", {class: "s-title", text: k.label}), sub,
          el("span", {class: "s-acts", onclick: ev => { if (ev.target !== chk) ev.preventDefault(); }},  // the buttons do not fold the row
            k.signin ? teamsBtn(() => it) : null, testBtn(k.test, () => it), ccHere(() => d.querySelector("summary"), () => t("ccCtxItem", enText("tab_" + STAB), k.label, k.sub(it) || "new", spath)), chk,
            xBtn({class: "s-x", title: t("setRemove"), onclick: () => remove(k, it)}))),
        ...fieldsEl(k.item, it));
      chk.onchange = () => {
        keep(k, it);
        if (chk.checked) delete it.enabled; else it.enabled = false;
        if (k.key === "github") draw(); else d.classList.toggle("off", !chk.checked);
      };
      d.addEventListener("toggle", () => d.open ? OPEN_ITEMS.add(it) : OPEN_ITEMS.delete(it));
      d.addEventListener("input", () => { keep(k, it); sub.textContent = k.sub(it) || ""; });
      d.addEventListener("change", () => keep(k, it));
      return d;
    };
    const draw = () => {
      const rows = f.kinds.flatMap(k => shown(k).map(it => row(k, it)));
      const free = f.kinds.filter(k => k.many || !shown(k).length);
      const menu = el("div", {class: "s-addmenu", hidden: ""}, ...free.map(k => el("button", {class: "chip", text: k.label, onclick: () => add(k)})));
      const addBtn = el("button", {class: "s-add", text: t("setAddSource"), onclick: () => { addBtn.hidden = true; menu.hidden = false; }});
      const github = shown(f.kinds.find(k => k.key === "github"))[0];
      const firstPRs = github && github.enabled !== false && !getP(obj, "prs") ? el("div", {class: "cc-easy"},
        el("span", {text: t("onbGithubHint")}),
        el("button", {class: "mini", text: t("onbGithubPRs"), onclick: () => {
          const bb = f.kinds.find(k => k.key === "bitbucket");  // a non-empty section turns PRs on; Bitbucket's stay on if it is there
          setP(obj, "prs", bb && shown(bb).length ? {interval: 60} : {bitbucket: false});
          STAB = "prs"; drawSettings();
        }})) : null;
      box.replaceChildren(...rows, ...(rows.length ? [] : [el("div", {class: "shint", text: t("setNoSources")})]),
        ...[firstPRs, ...(free.length ? [addBtn, menu] : [])].filter(Boolean));
    };
    draw();
    return f.cc ? el("div", {}, wrap.querySelector(".cc-easy"), box) : box;  // its own row, with the line pointing to Claude above it
  } else if (f.type === "group") {
    const chk = el("input", {type: "checkbox", class: "switch", title: t("setEnabled"), ...(cur != null ? {checked: ""} : {})});
    const acts = el("span", {class: "s-acts"});
    if (f.fold) {  // folded like a Jira instance: the name, its host, check and the switch in one row
      const d = el("details", {class: "sitem" + (cur != null ? "" : " off"), ...(OPEN_GROUPS.has(f.key) ? {open: ""} : {})});
      d.addEventListener("toggle", () => d.open ? OPEN_GROUPS.add(f.key) : OPEN_GROUPS.delete(f.key));
      acts.onclick = ev => { if (ev.target !== chk) ev.preventDefault(); };  // the buttons do not fold the row
      const draw = () => {
        const g = getP(obj, f.key);
        d.classList.toggle("off", !g);
        acts.replaceChildren(...(g && f.test ? [testBtn(f.test, () => getP(obj, f.key))] : []), chk);
        const sub = el("span", {class: "s-sub", text: g && f.sub ? f.sub(g) || "" : ""});
        if (g) OBJ_PATH.set(g, pathJoin(pathOf(obj), f.key));
        d.replaceChildren(el("summary", {onclick: ev => { if (!getP(obj, f.key) && ev.target !== chk) ev.preventDefault(); }}, el("span", {class: "s-title", text: lbl(f.label)}), sub, acts), ...(g ? fieldsEl(f.item, g) : []));
        d.oninput = () => { sub.textContent = f.sub(getP(obj, f.key) || {}) || ""; };
      };
      let kept = cur;
      chk.onchange = () => { if (!chk.checked) kept = getP(obj, f.key); setP(obj, f.key, chk.checked ? (kept || clone(getP(SDEF, f.key)) || {}) : null);
        if (!chk.checked) { OPEN_GROUPS.delete(f.key); d.open = false; } draw(); drawNav(); };  // the switch never unfolds the row
      draw();
      return d;
    }
    const card = el("div", {class: "scard"});
    const draw = () => {
      const g = getP(obj, f.key);
      card.classList.toggle("on", !!g);
      acts.replaceChildren(...(g && f.test ? [testBtn(f.test, () => getP(obj, f.key))] : []), chk);
      if (g) OBJ_PATH.set(g, pathJoin(pathOf(obj), f.key));
      card.replaceChildren(el("div", {class: "s-chead"}, el("b", {text: lbl(f.label)}), acts), ...(g ? fieldsEl(f.item, g) : []));
    };
    let kept = cur;  // switching off and on again brings the values back, not the defaults
    chk.onchange = () => { if (!chk.checked) kept = getP(obj, f.key); setP(obj, f.key, chk.checked ? (kept || clone(getP(SDEF, f.key)) || {}) : null); draw(); drawNav(); };
    draw();
    return card;
  }
  wrap.append(input);
  if (f.hint) wrap.append(el("div", {class: "shint", text: lbl(f.hint)}));
  if (f.test) wrap.append(testBtn(f.test, () => ({path: getP(obj, f.key)})));
  return wrap;
}
// TEAMS-2: Sign in opens Microsoft's page in the browser and waits for its answer; signed in, the button signs out
function teamsBtn(conf) {
  const out = el("span", {class: "meta"}), b = el("button", {text: t("teamsSignIn")});
  const show = r => { b.textContent = t(r.signed_in ? "teamsSignOut" : "teamsSignIn"); b.dataset.on = r.signed_in ? "1" : "";
    out.textContent = r.state === "waiting" ? t("teamsWaiting") : r.state === "failed" ? t("setFail", r.error || "") : r.error ? t("setFail", r.error) : "";
    out.style.color = r.state === "failed" || r.error ? "var(--me)" : ""; out.title = out.textContent; };
  const poll = async () => {
    for (let i = 0; i < 160; i++) {
      await new Promise(r => setTimeout(r, 2000));
      const r = await api("/api/teams/status", {conf: conf()}).catch(() => null);
      if (!r || r.state !== "waiting") { if (r) show(r); return; }
    }
  };
  b.onclick = async () => {
    if (b.dataset.on) { show(await api("/api/teams/signout", {conf: conf()}).then(() => ({signed_in: false})).catch(x => ({error: x.message}))); return; }
    const r = await api("/api/teams/signin", {conf: conf()}).catch(x => ({error: x.message}));
    if (!r.url) { show(r); return; }
    window.open(r.url, "_blank", "noopener"); show({state: "waiting"}); poll();
  };
  api("/api/teams/status", {conf: conf()}).then(show).catch(() => {});
  return el("span", {class: "stest"}, b, out);
}
function testBtn(kind, conf, out) {  // out: where the result goes (a line of its own under a list's header); by the button without one
  out = out || el("span", {class: "meta"});
  return el("span", {class: "stest"}, el("button", {text: t("setCheck"), onclick: () => {
    out.textContent = "…";
    api("/api/settings/test", {kind, conf: conf()}).then(r => { out.textContent = r.ok ? t("setOk", r.detail || "") : t("setFail", r.detail || ""); out.style.color = r.ok ? "var(--done)" : "var(--me)"; out.title = out.textContent;
      if (!r.ok) out.append(" ", el("button", {class: "cc-btn", text: t("ccAsk"), onclick: () => ccLaunch(t("ccFixCheck", kind), t("ccCtxCheck", kind, r.detail || ""))})); })
      .catch(x => { out.textContent = t("setFail", x.message); });
  }}), out.isConnected || out.dataset.own ? null : out);
}
function syncJson() {
  const ta = $("sJson");
  if (!ta) return true;
  try { SWORK = JSON.parse(ta.value || "{}"); return true; } catch (x) { toast(t("setBadJson", x.message)); return false; }
}
// PANE-19 (#587): in a narrow window the tabs are a row that scrolls: the current one is brought into sight
function revealSettingsTab() {
  $("sTabs").querySelector(".on")?.scrollIntoView({block: "nearest", inline: "nearest"});
}
function drawNav() {
  const back = $("sTabs").contains(document.activeElement);  // PANE-18 (#586): a tab chosen from the keyboard keeps the focus
  $("sTabs").replaceChildren(...SGROUPS.flatMap(([g, tabs]) => [el("div", {class: "sgrp", text: g === "raw" ? "" : t("sgrp_" + g)}),
    ...tabs.map(tab => el("button", {class: "stab" + (tab === STAB ? " on" : ""), "aria-current": tab === STAB ? "page" : null, onclick: () => { if (STAB === "json" && !syncJson()) return; STAB = tab; drawSettings(); }},
      t("tab_" + tab)))]));
  if (back) $("sTabs").querySelector(".on")?.focus({preventScroll: true});
  if ($("dSettings").open) revealSettingsTab();
}
// Settings → Lists, "from what you already have": the criteria the user prepared in the connected sources (Jira filters and
// boards, GitHub repositories and projects, Slack channels, Linear views, projects and
// teams), picked with check boxes and added as lists; what a list already reads is marked as added
const READY = new WeakMap();  // the open panel of a list array, so a redraw keeps it
const READY_SRC = new Proxy({}, {get: (_, k) => (LSOURCES.find(s => s.name === k) || {}).label});  // SRC-13: the registry's labels
async function readyPanel(list, draw) {
  if (READY.get(list)) { READY.delete(list); draw(); return; }  // the button again: close
  const panel = el("div", {class: "ready"}, el("div", {class: "shint", text: t("rdLoading")}));
  READY.set(list, panel); draw();
  let r;
  try { r = await api("/api/lists/choices", {}); } catch (x) { panel.replaceChildren(el("div", {class: "qw-line err", text: x.message})); return; }
  const same = (a, b) => JSON.stringify(a || {}) === JSON.stringify(b || {});
  const added = it => list.some(l => same(l.match, it.match));
  const picked = new Set();
  const addBtn = el("button", {class: "primary mini", text: t("rdAdd", 0), disabled: ""});
  const count = () => { addBtn.textContent = t("rdAdd", picked.size); addBtn.disabled = !picked.size; };
  const groups = {};
  for (const it of r.items || []) (groups[it.source + "\u0000" + (it.instance || "")] ||= []).push(it);
  const body = Object.entries(groups).map(([k, items]) => {
    const [src, inst] = k.split("\u0000");
    return el("div", {class: "rd-grp"}, el("div", {class: "rd-src", text: (READY_SRC[src] || src) + (inst ? " · " + inst : "")}),
      ...items.map(it => {
        const was = added(it), c = el("input", {type: "checkbox", ...(was ? {disabled: "", checked: ""} : {})});
        c.onchange = () => { c.checked ? picked.add(it) : picked.delete(it); count(); };
        return el("label", {class: "rd-item" + (was ? " was" : ""), title: it.detail || ""}, c,
          el("span", {class: "rd-kind", text: t("rk_" + it.kind)}), el("b", {text: it.name}),
          el("span", {class: "meta rd-detail", text: was ? t("rdAdded") : it.detail || ""}));
      }));
  });
  const errs = (r.errors || []).map(e => el("div", {class: "meta rd-err", text: (READY_SRC[e.source] || e.source) + (e.instance ? " · " + e.instance : "") + ": " + e.error}));
  // SRC-14: the board's own ready-made lists first (My pull requests), each whole: its queries, rules and pills
  const pre = (r.presets || []).map(p => { const c = el("input", {type: "checkbox"}), it = {preset: p};
    c.onchange = () => { c.checked ? picked.add(it) : picked.delete(it); count(); };
    return el("label", {class: "rd-item"}, c, el("b", {text: p.title}),
      el("span", {class: "meta rd-detail", text: Object.keys(p.match).map(k => READY_SRC[k] || k).join(" · ")})); });
  for (const x of list.filter(x => x.builtin && x.removed)) {  // RAD-21: a removed built-in list comes back from here
    const c = el("input", {type: "checkbox"}), it = {back: x};
    c.onchange = () => { c.checked ? picked.add(it) : picked.delete(it); count(); };
    pre.push(el("label", {class: "rd-item"}, c, el("b", {text: x.title || tailName(x.builtin)}), el("span", {class: "meta rd-detail", text: t("lsBuiltin")})));
  }
  if (pre.length) body.unshift(el("div", {class: "rd-grp"}, el("div", {class: "rd-src", text: t("rdBoard")}), ...pre));
  addBtn.onclick = () => {
    for (const it of picked) if (it.back) delete it.back.removed; else list.push(it.preset ? clone(it.preset) : {title: it.name, match: clone(it.match), news: {new: true, comments: true, status: true}});
    READY.delete(list); draw();
  };
  panel.replaceChildren(
    el("div", {class: "shint", text: t("rdHint")}),
    ...(body.length ? body : [el("div", {class: "shint", text: t("rdNone")})]), ...errs,
    el("div", {class: "qw-btns"}, addBtn, el("button", {class: "mini", text: t("rdClose"), onclick: () => { READY.delete(list); draw(); }})));
}

let TAB_CC = [];  // CFG-2 (#350): the context of the tab's settings that are easier with Claude, for its title's button
function drawSettings() {
  if (STAB !== "lists" && PREVIEW) pvOff();  // the board shows a list's draft only beside its rules
  drawNav(); $("sPath").classList.toggle("on", STAB === "json");
  TAB_CC = [];
  const title = el("div", {class: "s-title"}, el("h4", {text: t("tab_" + STAB)}),
    el("button", {class: "cc-btn", text: t("ccBtn"), title: t("ccTip") + (setupWhy() ? "\n" + setupWhy() : ""),
      onclick: ev => toggleCcBox(ev.currentTarget.parentElement, TAB_CC.length ? TAB_CC.map(f => f()).join("; ") : undefined)}));
  if (STAB === "json") {
    const ta = el("textarea", {id: "sJson", class: "sjson", spellcheck: "false"}); ta.value = JSON.stringify(SWORK, null, 2);
    $("sBody").replaceChildren(title, el("div", {class: "s-intro", text: t("jsonHint")}), ta);
    return;
  }
  $("sBody").replaceChildren(title, ...fieldsEl(SCHEMA.find(x => x.tab === STAB).fields, SWORK));
  $("sBody").scrollTop = 0;
  requestAnimationFrame(growAreas);
}
function sDirty() {  // the settings differ from what was read
  if (STAB === "json" && $("sJson")) { try { return JSON.stringify(prune(JSON.parse($("sJson").value))) !== SORIG; } catch (_) { return true; } }
  return JSON.stringify(prune(clone(SWORK))) !== SORIG;
}
function toggleCcBox(after, ctx) {  // "what to set up?" under the tab's title, a field or an item; ctx: where it was asked
  const old = $("sBody").querySelector(".cc-box");
  if (old) { old.remove(); if (old.anchor === after) return; }  // the same ✦ again closes it; another one moves it
  const ta = el("textarea", {rows: 5, placeholder: t("ccPh")}), dirty = sDirty();
  const go = el("button", {class: "primary", text: t(dirty ? "ccSaveGo" : "ccGo"), onclick: () => ccLaunch(ta.value, ctx || t("ccCtxTab", enText("tab_" + STAB), STAB))});
  ta.onkeydown = ev => { if (ev.key === "Enter" && (ev.metaKey || ev.ctrlKey)) go.click(); };
  const box = el("div", {class: "cc-box"}, ta, el("div", {class: "row"}, el("span", {class: "meta", text: t(dirty ? "ccDirty" : "ccHint")}), go));
  box.anchor = after;
  if (after.tagName === "SUMMARY") after.parentElement.open = true;
  after.after(box);
  ta.focus();
}
async function ccLaunch(text, context, onboard) {  // a Claude session that configures the board (the plugin's configure skill)
  const dlg = $("dSettings");
  if (dlg.open) {
    if (sDirty()) { await saveSettings(); if (dlg.open) return; }  // not saved: the error is shown, stay
    else dlg.close();
  }
  try { await api("/api/cc/session", {text, context, lang: LANG, onboard: !!onboard}); toast(t("ccStarted")); } catch (x) { toast(x.message); }
}
function growAreas() {  // lists share the free height of the dialog (it has one size for every tab)
  const body = $("sBody"), areas = [...body.querySelectorAll(":scope > .sform > .sfield.grow textarea")];
  if (!areas.length || !body.lastElementChild) return;
  const free = body.getBoundingClientRect().bottom - parseFloat(getComputedStyle(body).paddingBottom) - body.lastElementChild.getBoundingClientRect().bottom - 8;
  if (free > 0) areas.forEach(a => a.style.height = Math.min(a.offsetHeight + free / areas.length, 420) + "px");
}
function prune(o, top = true) {  // drop empty objects left behind by cleared fields
  // but not a section at the top: "calendar": {} is a feature switched on with its defaults; dropped, it would be off
  if (!o || typeof o !== "object" || Array.isArray(o)) return o;
  for (const k of Object.keys(o)) { o[k] = prune(o[k], false); if (!top && o[k] && typeof o[k] === "object" && !Array.isArray(o[k]) && !Object.keys(o[k]).length) delete o[k]; }
  return o;
}
async function openSettings(tab = "general") {
  const d = await api("/api/settings");
  SWORK = clone(d.config) || {}; SVER = d.version; SDEF = d.defaults || {}; SINFO = d.sessions_info || {}; TSOURCES = d.task_sources || []; LSOURCES = d.list_sources || []; TSHOWS = d.task_shows || {}; WSINFO = d.workspace_info || {}; ARULES = (d.attention || {}).rules || []; ASTATES = (d.attention || {}).states || {}; MROBOTS = d.mail_robots || []; STAB = tab;
  const host = j => (j.url || "").replace(/^https?:\/\//, "").replace(/\/.*$/, "");
  const byName = Object.fromEntries((SWORK.jira || []).filter(j => j.name).map(j => [j.name, host(j)]));
  for (const g of SWORK.picker || []) if (byName[g.jira]) g.jira = byName[g.jira];
  if (SWORK.questions && Array.isArray(SWORK.questions.instances)) SWORK.questions.instances = SWORK.questions.instances.map(n => byName[n] || n);
  for (const j of SWORK.jira || []) delete j.name;
  for (const b of [...(SWORK.jira || []), SWORK.bitbucket, SWORK.exchange]) {
    if (!b) continue;
    if (b.user_env && !b.user) b.user = "$" + b.user_env;
    if (b.pass_env && !b.password) b.password = "$" + b.pass_env;
    delete b.user_env; delete b.pass_env;
  }
  $("sPath").textContent = t("setFile", homeShort(d.path));
  $("sPath").title = t("jsonOpen") + "\n" + d.path;  // PANE-19: cut short in a narrow head, whole on hover
  verLine(d.board || {});
  $("sPath").onclick = () => { if (STAB !== "json") { STAB = "json"; drawSettings(); } };
  SORIG = JSON.stringify(prune(clone(SWORK)));
  drawSettings(); $("dSettings").showModal(); placeSettings(); revealSettingsTab();
}
// CFG-15: the version that runs, how it is installed, and how it is kept up to date; CFG-18: a newer one on GitHub, and
// a check now
function verLine(bv) {
  $("sVer").replaceChildren(...[t(bv.kind === "plugin" ? "verPlugin" : "verFolder", bv.version || "?"),
    bv.kind === "plugin" && bv.auto_update === false ? el("span", {class: "sver-auto", title: t("verAutoOffTip"), text: "· " + t("verAutoOff")}) : null,
    bv.newer ? el("button", {class: "mini", text: t("updRestart"), title: t("updNewer", bv.newer, bv.version), onclick: () => updRestart()})
      : bv.out ? el("button", {class: "mini primary", text: t("updGetTo", bv.out), title: t("updOut", bv.out, bv.version), onclick: ev => updGet(bv.out, ev.currentTarget)})
      : bv.can_check ? el("button", {class: "mini", text: t("updCheck"), onclick: ev => { ev.currentTarget.disabled = true;
          api("/api/update/check", {}).then(u => { verLine(u); updBanner(u); if (!u.newer && !u.out) toast(t("updLatest")); }).catch(x => toast(x.message)); }}) : null].filter(Boolean));
}
let SSAVED = false;
const QW_NOTES = new WeakMap();  // a list -> what Claude's writing of its queries found (shown until Settings is drawn anew from the file)
// a list's rules shown on the board: Settings steps aside, to the side away from "Radar"
// Settings opens right beside "Radar" (when there is room), so a list's draft is seen there as the rules change
function placeSettings() {
  const d = $("dSettings"), c = $("lNeeds").closest(".colinbox"), r = c && c.getBoundingClientRect();
  const room = r && r.width && r.left > innerWidth / 2 ? r.left - 24 : 0, w = Math.min(980, room), on = room >= 560;
  d.classList.toggle("beside", on);
  d.style.width = on ? w + "px" : ""; d.style.left = on ? (r.left - 12 - w) + "px" : "";
}
function wirePlace() { addEventListener("resize", () => { if ($("dSettings").open) placeSettings(); }); }
function pvOff() { $("dSettings").classList.remove("pv-live"); pvHighlight(null); boardPreview(null); }
function pvBlink() {
  const col = $("lNeeds").closest(".colinbox");
  col.classList.remove("pv-blink"); void col.offsetWidth; col.classList.add("pv-blink");
  clearTimeout(pvBlink.t); pvBlink.t = setTimeout(() => col.classList.remove("pv-blink"), 1600);
}
// CFG-25: Save first shows what it would do on the board (rows that leave or come to the Radar, Tasks groups); a
// second Save of the same settings writes them. Nothing to show: it writes at once
let SDIFF = null;
function diffShown(d) {
  const r = (d && d.radar) || {}, tk = (d && d.tasks) || [];
  if (!r.n_leave && !r.n_come && !tk.length) return false;
  const row = (sign, x) => el("div", {class: "sd-row", text: sign + " " + x.title});
  const more = (n, shown) => n > shown ? [el("div", {class: "sd-row meta", text: t("sdMore", n - shown)})] : [];
  $("sDiff").replaceChildren(el("b", {text: t("sdHead")}),
    ...(r.n_leave ? [el("div", {text: t("sdLeave", r.n_leave)}), ...(r.leave || []).map(x => row("−", x)), ...more(r.n_leave, (r.leave || []).length)] : []),
    ...(r.n_come ? [el("div", {text: t("sdCome", r.n_come)}), ...(r.come || []).map(x => row("+", x)), ...more(r.n_come, (r.come || []).length)] : []),
    ...tk.map(g => el("div", {text: g.gone ? t("sdTaskGone", g.title) : g.error ? t("sdTaskErr", g.title, g.error) : t("sdTask", g.title, g.count)})));
  $("sDiff").hidden = false; $("sSave").textContent = t("sdSave");
  return true;
}
function diffHide() { SDIFF = null; $("sDiff").hidden = true; $("sSave").textContent = t("setSave"); }
async function saveSettings() {
  if (STAB === "json" && !syncJson()) return;
  const cfg = prune(clone(SWORK)), key = JSON.stringify(cfg);
  if (key !== SDIFF) {
    const d = await api("/api/settings/preview", {config: cfg}).catch(() => null);  // a failed preview does not stop Save
    if (diffShown(d)) { SDIFF = key; return; }
  }
  diffHide();
  try {
    const r = await api("/api/settings", {config: cfg, base: SVER}); SVER = r.version;
    SSAVED = true; $("dSettings").close(); toast(t("setSaved"));
    CFGVER = null; await applyConfig();  // the next state brings the new file mark
  } catch (x) { toast(x.message); }
}
async function applyConfig() {  // the config changed (here, by Claude or in the file): language, theme, labels, data
  setCfg(await api("/api/config")); openLabels(); paintAgentSw();
  applyTheme(CFG.theme);
  if (CFG.language && CFG.language !== LANG) { setLang(CFG.language); try { localStorage.setItem("mc.lang", LANG); } catch (_) {} }
  applyStatic(); NODES.clear(); refresh(); renderArchive(); renderPrs(); loadProjects(); setTimeout(loadPrs, 4000); setTimeout(loadCal, 4000); setTimeout(loadCal, 15000); setTimeout(loadMail, 4000); setTimeout(loadFeeds, 4000);
}  // the sources poll at once on a change; a slow calendar gets a second look
let LIVE_IDS = new Set();
function setLiveIds(x) { LIVE_IDS = x; }
function renderArchive() {
  setArch(ARCH.filter(e => !LIVE_IDS.has(e.id)));
  const more = ARCH_TOTAL > ARCH.length ? el("button", {class: "arch-more", text: t("archMore", Math.min(100, ARCH_TOTAL - ARCH.length)), onclick: archiveMore}) : null;
  if (!ARCH_READ) { $("lArch").replaceChildren(); $("nArch").textContent = ARCH_TOTAL; return applySections(); }
  $("lArch").replaceChildren(...(ARCH.length ? ARCH.map(archCard) : [el("div", {class: "empty", text: t("nothingFound")})]), ...(more ? [more] : []));
  $("nArch").textContent = ARCH_TOTAL > ARCH.length ? t("archOf", ARCH.length, ARCH_TOTAL) : ARCH.length;
  applySections();
}

// G58 (#735): what this script does once at the page's start, called by main.js once every module has run
// the Settings window's own buttons, and #settings[=tab] in the address (for screenshots and links)
function wireSettingsOpen() {
  $("bSettings").onclick = () => openSettings().catch(x => toast(x.message));
  $("sSave").onclick = saveSettings;
  if (location.hash.startsWith("#settings")) setTimeout(() => openSettings().then(() => { const tb = location.hash.split("=")[1]; if (tb) { setSettingsTab(["questions", "issues", "attention"].includes(tb) ? "lists" : tb); drawSettings(); } }), 800);
}
function startSettings() {
  wirePlace();
  wireSettingsOpen();
  $("dSettings").addEventListener("close", () => {
    diffHide();
    const saved = SSAVED;
    if (!saved) applyTheme(CFG && CFG.theme); SSAVED = false; $("dSettings").classList.remove("pv-live"); pvHighlight(null);
    if (saved && PREVIEW) { PREVIEW.until = Date.now() / 1000; PREVIEW.again = null; setTimeout(() => { if (PREVIEW && PREVIEW.until) boardPreview(null); }, 60000); }
    else boardPreview(null);  // saved: the draft stays until the board places the items so itself (no flash of the old places)
  });
}
export {CFGPROB, CFGVER, LIVE_IDS, applyConfig, ccLaunch, openSettings, renderArchive, setCfgNews, setCfgProb,
  setCfgVer, setLiveIds, startSettings};
