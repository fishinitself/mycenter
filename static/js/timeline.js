// ACT-5. Local midnights account for short and long days. Only the visible range is scaled.
(function timeline() {
  const dialog = $("dTimeline"), kinds = ["work", "human", "tool", "external", "gap"];
  const pad = n => String(n).padStart(2, "0");
  const iso = d => [d.getFullYear(), pad(d.getMonth() + 1), pad(d.getDate())].join("-");
  const clock = sec => new Date(sec * 1000).toLocaleTimeString(LANG, {hourCycle: "h23", hour: "2-digit", minute: "2-digit", second: "2-digit"});
  const duration = s => [Math.floor(s / 3600), Math.floor(s / 60) % 60, Math.floor(s % 60)].map(pad).join(":");
  const label = span => clock(span.start) + (span.end ? " – " + clock(span.end) : "") + " · " + t("tl_" + span.kind);
  let revision = 0, date, grouping, plot, detail, rows;
  dialog.addEventListener("close", () => { revision++; rows = null; });

  function move(step) {
    const d = new Date(date.value + "T00:00");
    d.setDate(d.getDate() + step);
    date.value = iso(d);
    load();
  }
  async function load() {
    const rev = ++revision;
    if (!date.value) date.value = iso(new Date());
    const d = new Date(date.value + "T00:00"), start = +d / 1000;
    d.setDate(d.getDate() + 1);
    rows = null;
    detail.replaceChildren();
    plot.textContent = t("loading");
    try {
      const data = await api("/api/timeline", {start, end: +d / 1000});
      if (rev !== revision) return;
      rows = data.rows;
      render();
    } catch (_) { if (rev === revision) plot.textContent = t("findFailed"); }
  }

  function render() {
    detail.replaceChildren();
    if (!rows?.length) { plot.textContent = t(rows ? "tlEmpty" : "findFailed"); return; }
    const byTask = grouping.value === "task", groups = new Map();
    let min = Infinity, max = -Infinity, total = 0;
    for (const row of rows) {
      const live = LAST?.live?.find(x => x.entry.id === row.sid && (x.agent || "claude") === row.agent);
      const name = sesName(live || row);
      for (const span of row.spans) {
        const key = byTask ? span.tasks.join(" + ") || t("tlUnknown") : "";
        if (!groups.has(key)) groups.set(key, new Map());
        const lanes = groups.get(key);
        if (!lanes.has(row)) lanes.set(row, {name, spans: []});
        lanes.get(row).spans.push(span);
        min = Math.min(min, span.start);
        max = Math.max(max, span.end ?? span.start);
        if (span.kind === "work") total += span.end - span.start;
      }
    }
    const from = Math.floor(min / 900) * 900, until = Math.max(from + 900, Math.ceil(max / 900) * 900);
    const pct = n => (n * 100 / (until - from)) + "%";
    const ticks = el("div", {class: "tl-ticks"});
    for (let i = 0; i <= 4; i++) ticks.append(el("span", {text: clock(from + (until - from) * i / 4).slice(0, 5)}));
    plot.replaceChildren(el("div", {class: "tl-row tl-axis"}, el("strong", {text: t("tlTotal") + " " + duration(total)}), ticks));
    for (const [key, lanes] of groups) {
      if (key) plot.append(el("h3", {text: key}));
      for (const [row, lane] of lanes) {
        const track = el("div", {class: "tl-track"});
        const title = el("button", {class: "tl-name", title: lane.name, onclick: () => select(row, lane, 0, track)},
          el("b", {text: lane.name}), el("small", {text: AGENT_NAMES[row.agent]}));
        lane.spans.forEach((s, i) => {
          const hint = lane.name + " · " + label(s);
          const bar = el("button", {class: "tl-bar tl-" + s.kind, title: hint, "aria-label": hint,
            onclick: () => select(row, lane, i, track)});
          bar.style.left = pct(s.start - from);
          bar.style.width = pct((s.end ?? s.start) - s.start);
          if (s.recaps) bar.classList.add("tl-note");
          track.append(bar);
        });
        plot.append(el("div", {class: "tl-row"}, title, track));
      }
    }
  }

  function select(row, lane, index, track) {
    const span = lane.spans[index], rev = ++revision;
    plot.querySelector(".tl-selected")?.classList.remove("tl-selected");
    track.children[index].classList.add("tl-selected");
    const list = el("select", {"aria-label": t("tlInterval"), onchange: () => select(row, lane, list.selectedIndex, track)},
      lane.spans.map(s => el("option", {text: label(s)})));
    list.selectedIndex = index;
    const head = el("div", {class: "tl-controls"}, el("strong", {text: [lane.name, ...span.tasks].join(" · ")}), list);
    const messages = el("div", {class: "find-messages", text: t("loading")});
    detail.replaceChildren(head, ...(span.recaps || []).map(text => el("p", {text})), messages);
    detail.scrollTop = 0;
    async function passage() {
      if (rev !== revision) return;
      try {
        const data = await api("/api/history", {sid: row.sid, agent: row.agent, at: span.start});
        if (rev !== revision) return;
        if (data.building) { setTimeout(passage, 400); return; }
        if (!data.messages?.length) { messages.textContent = t(data.failed ? "findFailed" : "findNoText"); return; }
        messages.replaceChildren(...data.messages.map(m => el("article", {class: m.mid === data.mid ? "matched" : ""},
          el("small", {text: findByline({...m, agent: row.agent})}), markedMd(m.body, ""))));
        const match = messages.querySelector(".matched");
        if (match) messages.scrollTop = match.offsetTop - messages.offsetTop;
      } catch (_) { if (rev === revision) messages.textContent = t("findFailed"); }
    }
    passage();
  }

  $("rcTimeline").onclick = () => {
    date = el("input", {type: "date", value: iso(new Date()), "aria-label": t("tlDate"), onchange: load});
    grouping = el("select", {"aria-label": t("tlGroup"), onchange: render},
      el("option", {text: t("tlSession"), value: "session"}), el("option", {text: t("tlTask"), value: "task"}));
    plot = el("div", {class: "tl-plot"});
    detail = el("div", {class: "tl-detail"});
    dialog.replaceChildren(el("div", {class: "find-head"}, el("h2", {id: "tlTitle", text: t("tlTitle")}),
      el("button", {text: "×", "aria-label": t("close"), onclick: () => dialog.close()})),
      el("div", {class: "tl-controls"},
        el("button", {text: "‹", "aria-label": t("tlPrev"), onclick: () => move(-1)}), date,
        el("button", {text: "›", "aria-label": t("tlNext"), onclick: () => move(1)}),
        el("button", {text: t("tlToday"), onclick: () => { date.value = iso(new Date()); load(); }}), grouping),
      el("div", {class: "tl-legend"}, kinds.map(k => el("span", {}, el("i", {class: "tl-" + k}), t("tl_" + k)))),
      plot, detail);
    dialog.showModal();
    load();
  };
})();
