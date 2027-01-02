import Session from "./state/session.js";
import {LANG, t} from "./i18n.js";
import {$, api, el, gi} from "./util.js";
import {mapSetFocus} from "./map.js";
// SUM-1..SUM-5 (#561): the Summary: how I worked with the agents over a day or a week, and on which tasks
let SUM = {mode: "day", at: null, data: null, all: false, ask: 0};  // SUM-5 (#634): it opens on today; ask: the latest request (#762)

function sumMidnight(d) { const x = new Date(d); x.setHours(0, 0, 0, 0); return x; }
function sumAdd(d, n) { const x = new Date(d); x.setDate(x.getDate() + n); return sumMidnight(x); }
// the range's local midnights: a day, or the week Monday..Sunday around the date (a DST day is 23 or 25 h)
function sumBounds(mode, at) {
  const d0 = sumMidnight(at);
  const first = mode === "day" ? d0 : sumAdd(d0, -((d0.getDay() + 6) % 7));
  return Array.from({length: (mode === "day" ? 1 : 7) + 1}, (_, i) => sumAdd(first, i));
}
// SUM-6 (#568): the period before this one; while this one runs, only up to the same day and hour of it
function sumPrevBounds(mode, at, now) {
  const cur = sumBounds(mode, at), prev = sumBounds(mode, sumAdd(sumMidnight(at), mode === "day" ? -1 : -7));
  const i = cur.findIndex((d, j) => j < cur.length - 1 && d <= now && now < cur[j + 1]);
  if (i < 0) return {b: prev, cut: null};
  const cut = new Date(prev[i]); cut.setHours(now.getHours(), now.getMinutes(), now.getSeconds(), 0);  // the same wall hour, across a clock change
  return {b: prev.slice(0, i + 2), cut};
}
function sumNum(x, digits = 1, fixed = false) { return Number(x).toLocaleString(LANG, {maximumFractionDigits: digits, minimumFractionDigits: fixed ? digits : 0}); }
// SUM-2 (#787): how many agents worked at once, in words as one would say it: mostly one under 1.2; about n when it is
// near a whole n of two or more (within 0.2); else the average with its tenth. The exact number is the card's
function sumParWords(x) {
  const n = Math.round(x);
  return x < 1.2 ? ["sumParOne"] : n >= 2 && Math.abs(x - n) < 0.2 ? ["sumParAbout", String(n)] : ["sumParAvg", sumNum(x, 1, true)];
}
// SUM-4: hours as hours (no days): "45 min", "1,5 h", "82 h"; #840: none is "0 min", under a minute "<1 min", no
// value a dash (a minute shown where there was none would be a number made up)
function sumDur(sec) {
  if (sec == null || Number.isNaN(sec)) return "—";
  if (sec <= 0) return "0 " + t("min");
  if (sec < 60) return "<1 " + t("min");
  const m = Math.round(sec / 60);
  if (m < 60) return m + " " + t("min");
  return sumNum(m < 600 ? Math.round(m / 6) / 10 : Math.round(m / 60)) + " " + t("h");
}
function sumFmtDay(d, opts) { return d.toLocaleDateString(LANG, opts); }
function sumTitle(b) {
  const a = b[0], z = sumAdd(b[b.length - 1], -1);
  if (SUM.mode === "day") return sumFmtDay(a, {weekday: "long", day: "numeric", month: "long"});
  return sumRange(a, z);
}
// SUM-5 (#571): a week's range in the language's own order: "21–27 декабря", "December 21 – 27", "November 30 – December 6"
function sumRange(a, z) { return new Intl.DateTimeFormat(LANG, {day: "numeric", month: "long"}).formatRange(a, z); }

async function openSummary(mode, at) {
  if (mode) SUM.mode = mode;
  SUM.at = at || SUM.at || new Date();
  SUM.all = false;
  const dlg = $("dSummary");
  if (!dlg.open) dlg.showModal();
  const b = sumBounds(SUM.mode, SUM.at), ep = xs => xs.map(d => Math.round(d.getTime() / 1000)).join(",");
  const pv = sumPrevBounds(SUM.mode, SUM.at, new Date()), ask = ++SUM.ask;
  sumDraw(b, null);
  const [data, prev] = await Promise.all([api("/api/summary?b=" + ep(b)).catch(x => ({error: x.message})),
    api("/api/summary?t=0&b=" + ep(pv.b) + (pv.cut ? "&c=" + Math.round(pv.cut.getTime() / 1000) : "")).catch(() => null)]);
  if (ask !== SUM.ask) return;  // SUM-5a (#762): a later switch asked again; an older answer never paints over it
  SUM.data = data; SUM.prev = prev && prev.days ? Object.assign(prev, {part: !!pv.cut}) : null;
  sumDraw(b, SUM.data);
}

// SUM-2: totals over the days I worked: the lever, the parallel agents, the waits for me; the usual response is the
// server's, over the whole period (#794: never a median of the days' medians)
function sumTotals(days, resp = null) {
  const sum = k => days.reduce((s, d) => s + (d[k] || 0), 0);
  // #567: parallel over the steps when an agent worked; the wait share inside my workdays, work and waits alike
  return {agent: sum("agent"), you: sum("you"), wait: sum("wait"), alone: sum("alone"), waited: sum("waited"),
    lever: sum("you") ? sum("agent") / sum("you") : 0, parallel: sum("busy") ? sum("agent") / sum("busy") : 0,
    share: sum("wait") ? sum("wait") / (sum("in_day") + sum("wait")) : 0,
    peak: Math.max(0, ...days.map(d => d.peak)), going: sum("going_any") ? sum("going_t") / sum("going_any") : 0,
    goingPeak: Math.max(0, ...days.map(d => d.going_peak || 0)), resp};
}
// SUM-2: the two hours I was waited for most
function sumWorst(days) {
  let best = null;
  for (const d of days) d.buckets.forEach((_, j) => {
    let s = 0; for (let k = j; k < Math.min(d.buckets.length, j + 12); k++) s += d.buckets[k][1];
    if (s > 0 && (!best || s > best.s)) best = {s, d, j};
  });
  return best;
}
// the hours the strip shows: 8..23, wider when work was earlier or later
function sumHours(days) {
  let lo = 8, hi = 23;
  for (const d of days) d.buckets.forEach((v, j) => { if (v[0] > 0.02 || v[1] > 0.02 || v[2] > 0.02) { lo = Math.min(lo, Math.floor(j / 6)); hi = Math.max(hi, Math.ceil((j + 1) / 6)); } });
  return [lo, hi];
}
// SUM-2: one vertical scale for every strip on the page: whole agents, at least 2, up to the highest step shown
// labels: a day's tall strip every agent up to 4 (then about 4 labels); a week's short strips at most 2
function sumScale(days, [lo, hi], big) {
  let top = 0; for (const d of days) for (const v of d.buckets.slice(lo * 6, hi * 6)) top = Math.max(top, v[0], v[1]);
  const max = Math.max(2, Math.ceil(top - 0.05)), step = Math.ceil(max / (big ? 4 : 2));
  return {max, levels: Array.from({length: Math.floor(max / step)}, (_, i) => (i + 1) * step)};
}
function sumStrip(buckets, [lo, hi], h, big, scale) {
  const NS = "http://www.w3.org/2000/svg", W = 1000, b = buckets.slice(lo * 6, hi * 6), n = b.length, max = scale.max;
  const base = big ? h - 14 : h - 8, sc = (big ? h - 30 : h - 14) / max;
  const pts = k => b.map((v, j) => [(j + .5) * W / n, base - Math.min(v[k], max) * sc]);
  const area = p => "M0," + base + " " + p.map(q => "L" + q[0].toFixed(1) + "," + q[1].toFixed(1)).join(" ") + " L" + W + "," + base + " Z";
  const line = p => "M" + p.map(q => q[0].toFixed(1) + "," + q[1].toFixed(1)).join(" L");
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", `0 0 ${W} ${h}`); svg.setAttribute("preserveAspectRatio", "none"); svg.setAttribute("aria-hidden", "true");
  const add = (tag, attrs) => { const e = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); svg.append(e); return e; };
  for (let g = 0; g <= hi - lo; g++) add("line", {x1: g * W / (hi - lo), x2: g * W / (hi - lo), y1: big ? 0 : 4, y2: base, class: "sum-grid" + (g % 2 ? "" : " even")});
  for (const l of scale.levels) add("line", {x1: 0, x2: W, y1: base - l * sc, y2: base - l * sc, class: "sum-grid level"});
  add("line", {x1: 0, x2: W, y1: base, y2: base, class: "sum-base"});
  const pa = pts(0), pw = pts(1);
  add("path", {d: area(pa), class: "sum-work"}); add("path", {d: line(pa), class: "sum-work-l"});
  add("path", {d: area(pw), class: "sum-wait"}); add("path", {d: line(pw), class: "sum-wait-l"});
  b.forEach((v, j) => { if (v[2] > .05) add("rect", {x: (j * W / n).toFixed(1), y: base + (big ? 7 : 4), width: (W / n + .6).toFixed(1), height: big ? 3 : 2, rx: 1, class: "sum-you", opacity: (.35 + .65 * Math.min(1, v[2])).toFixed(2)}); });
  // the scale's numbers left of the strip, in HTML (the stretched SVG would distort text)
  const marks = scale.levels.map(l => el("span", {class: "sum-y", style: `top:${((base - l * sc) / h * 100).toFixed(2)}%`, text: String(l)}));
  return el("div", {class: "sum-plot"}, svg, ...marks);
}
// "82 h" as ["82", "h"]: the number big, its unit small
function sumSplit(sec) { const [v, ...u] = sumDur(sec).split(" "); return [v, u.join(" ")]; }
function sumPct(x) { return Math.round(x * 100) + "%"; }
function sumFig(value, unit, dot, label, sub, tip, cmp, out) {
  return el("div", {class: "sum-fig", title: tip || null}, el("div", {class: "sum-v"}, value, unit ? el("small", {text: unit}) : null),
    el("div", {class: "sum-l"}, el("span", {class: "sum-dot " + dot}), label), el("div", {class: "sum-s", text: sub}), out || null, cmp || null);
}
// SUM-6 (#568): a number against the period before: its value then, green when it went the good way, red when the bad
// way (up is good for higher, down for lower); nothing when that period had no work
function sumCmp(now, before, text, higher) {
  if (before == null) return null;
  const d = now - before, way = Math.abs(d) < 1e-9 ? "same" : (d > 0) === higher ? "up" : "down";
  return el("div", {class: "sum-cmp " + way, text: t(SUM.mode === "day" ? (SUM.prev.part ? "sumPrevDayPart" : "sumPrevDay") : (SUM.prev.part ? "sumPrevWeekPart" : "sumPrevWeek"), String(text).replace(/ /g, "\u00a0"))});
}
function sumOpenTask(r) {
  $("dSummary").close();
  mapSetFocus(r.key ? "o:" + r.key : "s:" + r.ses.id);
}
function sumTask(r, max) {
  // its session's name, without the key it begins with; a session the board no longer knows: what its recap said it did
  const known = r.ses && (r.ses.title || r.ses.ai_title || r.ses.first_prompt);
  const name = (known ? (() => { const n = Session.name(r.ses); return r.key && n.startsWith(r.key) ? n.slice(r.key.length).replace(/^[\s:·—-]+/, "") : n; })() : "") || r.task || Session.name(r.ses);
  return el("div", {class: "sum-task", role: "button", tabindex: "0", title: t("sumFocusTip"), onclick: () => sumOpenTask(r),
      onkeydown: ev => { if (ev.key === "Enter") sumOpenTask(r); }},
    el("div", {}, el("span", {class: "sum-key" + (r.key ? "" : " none"), text: r.key || t("sumNoTask")})),
    el("div", {}, el("div", {class: "sum-tn", text: name}), r.done ? el("div", {class: "sum-td", text: r.done}) : null,
      el("div", {class: "sum-st"}, r.live ? el("span", {class: "live"}, el("span", {class: "sum-dot you"}), t("sumLive"))
        : el("span", {class: "closed"}, gi("ok"), t("sumClosed")), " · " + t("sumSessions", r.n))),
    el("div", {class: "sum-bar"}, el("div", {class: "track"}, el("div", {class: "a", style: `width:${r.agent / max * 100}%`}),
        el("div", {class: "w", style: `left:${r.agent / max * 100}%;width:${r.wait / max * 100}%`})),
      el("div", {class: "cap"}, el("span", {text: t("sumAgents", sumDur(r.agent))}), el("span", {text: r.wait >= 60 ? t("sumWaited", sumDur(r.wait)) : ""}))),
    el("div", {class: "sum-num"}, sumDur(r.agent), el("small", {text: t("sumAgentTime")})));
}
function sumDraw(b, d) {
  const today = sumMidnight(new Date()), last = sumAdd(b[b.length - 1], -1);
  const step = n => () => openSummary(null, sumAdd(b[0], n * (SUM.mode === "day" ? 1 : 7)));
  const seg = m => el("button", {class: SUM.mode === m ? "on" : "", text: t(m === "day" ? "sumDay" : "sumWeek"), "aria-pressed": String(SUM.mode === m),
    onclick: () => openSummary(m, m === "day" ? (last < today ? last : today) : b[0])});
  const head = el("div", {class: "sum-head"}, el("h2", {id: "sumHeading", class: "sum-h1", text: t("sumTitle")}),
    el("div", {class: "sum-when"}, el("div", {class: "sum-seg"}, seg("day"), seg("week")),
      el("div", {class: "sum-nav"}, el("button", {class: "sum-arrow", title: t("sumPrev"), "aria-label": t("sumPrev"), onclick: step(-1)}, gi("left")),
        el("b", {text: sumTitle(b)}),
        el("button", {class: "sum-arrow", title: t("sumNext"), "aria-label": t("sumNext"), disabled: b[b.length - 1] > today ? "" : null, onclick: step(1)}, gi("right")))),
    el("button", {class: "sum-close", title: t("close"), "aria-label": t("close"), onclick: () => $("dSummary").close()}, gi("x")));
  const page = $("sumPage"), state = (st, ...kids) => { page.dataset.state = st; page.setAttribute("aria-busy", String(st === "loading")); page.replaceChildren(head, ...kids); };
  // SUM-5a (#762): while it loads, the page keeps its shape: what an earlier period drew stays, dimmed; the first time,
  // the page's outline (the four numbers, the strips, the task rows) in quiet bars; never a word on an empty page
  if (!d) {
    const shown = page.dataset.state === "ready" || page.dataset.state === "loading" ? [...page.children].slice(1) : null;
    if (shown && shown.length) return state("loading", ...shown);
    return state("loading", sumSkeleton());
  }
  if (d.error || d.off) return state(d.off ? "off" : "error", el("div", {class: "sum-empty", text: d.off ? t("sumOff") : d.error}));
  const days = (d.days || []).map((x, i) => x && {...x, date: b[i]}).filter(Boolean);
  if (!days.length) return state("empty", el("div", {class: "sum-empty", text: t("sumEmpty")}));
  const S = sumTotals(days, d.resp ?? null), worst = sumWorst(days), hours = sumHours(days), scale = sumScale(days, hours, SUM.mode === "day");
  // #834: a slot is the local clock's (the server's strip is 24 hours of it, the day the clocks change too)
  const at = worst && new Date(new Date(worst.d.start * 1000).setHours(0, worst.j * 10, 0, 0)), hh = x => String(x.getHours()).padStart(2, "0") + ":" + String(x.getMinutes()).padStart(2, "0");
  const when = worst && (SUM.mode === "week" ? sumFmtDay(worst.d.date, {weekday: "long"}) + ", " : "") + hh(at) + "–" + hh(new Date(at.getTime() + 2 * 3600e3));
  // SUM-2: one sentence, worded whole in each language (no pieces glued together); the time without me only when there is some
  const lede = el("p", {class: "sum-lede"}, t(S.alone >= 60 ? "sumLede" : "sumLedeShort", sumDur(S.agent), sumNum(S.lever, 1, true),
    sumDur(S.you), sumDur(S.alone), t(...sumParWords(S.parallel))), when ? " " + t("sumLedeWait", when) : "");
  const pd = SUM.prev && SUM.prev.days.filter(Boolean), P = pd && pd.length ? sumTotals(pd, SUM.prev.resp ?? null) : null, was = k => P ? P[k] : null;
  const figs = el("div", {class: "sum-figs"},
    sumFig("×" + sumNum(S.lever, 1, true), "", "ag", t("sumLever"), t("sumLeverSub", sumDur(S.agent), sumDur(S.you)), null,
      sumCmp(S.lever, was("lever"), P && "×" + sumNum(P.lever, 1, true), true),
      // SUM-7 (#569): what the agents' time gave, beside the lever: the tasks worked on and the pull requests opened
      el("div", {class: "sum-out", text: t("sumOut", d.worked || 0, d.prs || 0)})),
    sumFig(sumNum(S.parallel, 1, true), t("sumPeak", Math.round(S.peak)), "par", t("sumPar"), t("sumParSub"), null,
      sumCmp(S.parallel, was("parallel"), P && sumNum(P.parallel, 1, true), true),
      // SUM-1b (#667): the sessions whose work went on without me (working, or waiting on a tool, a subagent or a process)
      S.goingPeak ? el("div", {class: "sum-out", title: t("sumGoingTip"), text: t("sumGoing", sumNum(S.going, 1, true), S.goingPeak)}) : null),
    sumFig(...sumSplit(S.alone), "alone", t("sumAlone"), t("sumAloneSub", sumPct(S.agent ? S.alone / S.agent : 0)), null,
      sumCmp(S.alone, was("alone"), P && sumDur(P.alone), true)),
    sumFig(...sumSplit(S.wait), "wait", t("sumWait"),
      S.resp != null ? t("sumWaitSub", sumPct(S.share), sumDur(S.resp)) : t("sumWaitSub0", sumPct(S.share)), t("sumWaitedTip", sumDur(S.waited)),
      sumCmp(S.share, was("share"), P && t("sumShare", sumPct(P.share)), false)));
  const chart = el("div", {class: "sum-chart" + (SUM.mode === "day" ? " big" : "")});
  if (SUM.mode === "week") for (const x of days) chart.append(el("div", {class: "sum-row"},
    el("div", {class: "sum-d"}, el("b", {text: sumFmtDay(x.date, {weekday: "short"})}), " " + x.date.getDate()), sumStrip(x.buckets, hours, 54, false, scale), el("div", {class: "sum-h", text: sumDur(x.agent)})));
  else chart.append(el("div", {class: "sum-row"}, el("div", {class: "sum-d"}), sumStrip(days[0].buckets, hours, 150, true, scale), el("div", {class: "sum-h", text: sumDur(days[0].agent)})));
  const ticks = []; for (let x = hours[0]; x <= hours[1]; x += 2) ticks.push(el("span", {style: `left:${(x - hours[0]) / (hours[1] - hours[0]) * 100}%`, text: x + ":00"}));
  chart.append(el("div", {class: "sum-axis"}, el("div"), el("div", {}, ...ticks), el("div")));
  const legend = el("div", {class: "sum-legend"}, el("span", {class: "sum-scale", text: t("sumScale")}), el("span", {}, el("i", {class: "work"}), t("sumLegWork")), el("span", {}, el("i", {class: "wait"}), t("sumLegWait")),
    el("span", {}, el("i", {class: "you"}), t("sumLegYou")));
  const rows = d.tasks || [], max = Math.max(1, ...rows.map(r => r.agent + r.wait)), shown = SUM.all ? rows : rows.slice(0, 7);
  const top = rows[0], topName = top && (top.key || Session.name(top.ses));
  const tasks = el("section", {}, el("h2", {class: "sum-h2", text: t("sumTasks")}), el("div", {class: "sum-sub", text: top ? t("sumTasksSub", d.worked || 0, topName) : ""}),
    ...shown.map(r => sumTask(r, max)),
    rows.length > shown.length ? el("div", {class: "sum-more"}, el("span", {text: t("sumMore", rows.length - shown.length, sumDur(rows.slice(shown.length).reduce((s, r) => s + r.agent, 0)))}),
      el("button", {class: "mini-btn", text: t("sumAll"), onclick: () => { SUM.all = true; sumDraw(b, d); }})) : null);
  state("ready", el("section", {}, el("div", {class: "sum-kicker", text: t("sumHow")}), lede, figs, chart, legend), tasks,
    el("div", {class: "sum-foot", text: t("sumFoot")}));
}

// SUM-5a (#762): the page's outline while the first answer comes: the lede, the four numbers, the strips, three task rows
function sumSkeleton() {
  const bone = w => el("span", {class: "sum-bone", style: `width:${w}`});
  const rows = SUM.mode === "day" ? 1 : 7;
  return el("div", {class: "sum-skel", "aria-hidden": "true"},
    el("div", {class: "sum-kicker", text: t("sumHow")}),
    el("p", {class: "sum-lede"}, bone("92%"), bone("64%")),
    el("div", {class: "sum-figs"}, ...[0, 1, 2, 3].map(() => el("div", {class: "sum-fig"}, bone("46%"), bone("72%"), bone("58%")))),
    el("div", {class: "sum-chart" + (rows === 1 ? " big" : "")}, ...Array.from({length: rows}, () => el("div", {class: "sum-row"}, el("div"), el("div", {class: "sum-bone strip"}), el("div")))),
    el("h2", {class: "sum-h2", text: t("sumTasks")}),
    ...[0, 1, 2].map(() => el("div", {class: "sum-task"}, bone("70%"), bone("80%"), bone("90%"), bone("60%"))));
}

// G58 (#735): what this script does once at the page's start, called by main.js once every module has run
function startSummary() {
  $("bSummary").onclick = () => openSummary();
}
export {startSummary};
