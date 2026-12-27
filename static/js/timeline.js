// ACT-5. Local midnights account for short and long days. Only the visible range is scaled.
(function timeline() {
  const dialog = $("dTimeline"), kinds = ["work", "human", "tool", "external", "gap"];
  const pad = n => String(n).padStart(2, "0");
  const iso = d => [d.getFullYear(), pad(d.getMonth() + 1), pad(d.getDate())].join("-");
  const clock = sec => new Date(sec * 1000).toLocaleTimeString(LANG, {hourCycle: "h23", hour: "2-digit", minute: "2-digit", second: "2-digit"});
  const duration = s => [Math.floor(s / 3600), Math.floor(s / 60) % 60, Math.floor(s % 60)].map(pad).join(":");
  const label = span => clock(span.start) + (span.end ? " – " + clock(span.end) : "") + " · " + t("tl_" + span.kind);
  let person, personal, curves, dayStart, dayEnd, minutes = 5, extra = false, expanded = true;
  let revision = 0, date, grouping, plot, detail, rows;
  dialog.addEventListener("close", () => { if (!dialog.open) { revision++; rows = curves = person = null; } });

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
    rows = person = null; personal.disabled = true;
    detail.replaceChildren();
    plot.textContent = t("loading");
    try {
      const data = await api("/api/timeline", {start, end: +d / 1000});
      if (rev !== revision) return;
      rows = data.rows;
      curves = data.load;
      dayStart = start; dayEnd = +d / 1000;
      if (data.focus && rows) {
        person = humanTime(data.focus, rows, dayStart, dayEnd, load, clock, duration);
        personal.disabled = false;
      }
      render();
    } catch (_) { if (rev === revision) plot.textContent = t("findFailed"); }
  }

  // ACT-6. All series share the tracks' time axis and a common vertical scale.
  function loadChart(from, until, last) {
    const box = el("section", {class: "tl-load"});
    const windows = el("div", {class: "tl-windows", role: "group", "aria-label": t("tlAverage")});
    const stamp = el("time"), scale = el("small"), body = el("div");
    const more = el("button", {text: t("tlOther"), onclick: () => { extra = !extra; draw(); }});
    const toggle = el("button", {onclick: () => { expanded = !expanded; draw(); }});
    let cursor = last;
    const number = new Intl.NumberFormat(LANG, {minimumFractionDigits: 2, maximumFractionDigits: 2});
    const x = at => 100 * (at - from) / (until - from);
    const stop = Math.min(until, Math.max(last, Date.now() / 1000));
    function value(points, at) {
      let a = 0, b = points.length - 1;
      while (b - a > 1) {
        const mid = (a + b) >> 1;
        if (points[mid][0] <= at) a = mid;
        else b = mid;
      }
      const [left, low] = points[a], [right, high] = points[b];
      return low + (high - low) * (at - left) / (right - left);
    }
    function draw() {
      toggle.replaceChildren(gi(expanded ? "chevD" : "chevR"), t(expanded ? "tlAverage" : "tlLoad"));
      toggle.setAttribute("aria-expanded", expanded);
      body.hidden = windows.hidden = more.hidden = stamp.hidden = scale.hidden = !expanded;
      if (!expanded) return;
      more.setAttribute("aria-pressed", extra);
      windows.replaceChildren(...[1, 5, 15].map(n => el("button", {text: t("tlMinutes", n), "aria-pressed": n === minutes,
        onclick: () => { minutes = n; draw(); windows.querySelector('[aria-pressed=true]').focus(); }})));
      const charts = kinds.slice(0, extra ? 4 : 2).map(kind => {
        const points = curves[minutes][kind];
        const visible = [[from, value(points, from)], ...points.filter(([at]) => at > from && at < stop), [stop, value(points, stop)]];
        return {kind, points, visible, output: el("b"), marker: el("i")};
      });
      const top = charts.reduce((peak, c) => c.visible.reduce((m, p) => Math.max(m, Math.ceil(p[1] - 1e-8)), peak), 1);
      scale.textContent = "0 – " + top;
      function inspect(at) {
        cursor = Math.max(from, Math.min(stop, at));
        stamp.textContent = clock(cursor);
        for (const c of charts) {
          c.output.textContent = number.format(value(c.points, cursor));
          c.marker.style.left = x(cursor) + "%";
          c.slider.value = cursor - from;
          c.slider.setAttribute("aria-valuetext", stamp.textContent + " · " + c.output.textContent);
        }
      }
      body.replaceChildren(...charts.map(c => {
        const caption = t(c.kind === "work" ? "tlLoad" : "tl_" + c.kind);
        const ns = "http://www.w3.org/2000/svg", svg = document.createElementNS(ns, "svg");
        svg.setAttribute("viewBox", "0 0 100 40");
        svg.setAttribute("preserveAspectRatio", "none");
        svg.setAttribute("aria-hidden", "true");
        const line = c.visible.map(([at, v]) => x(at) + "," + (39 - 37 * v / top)).join(" ");
        for (const tag of ["polygon", "polyline"]) {
          const path = document.createElementNS(ns, tag);
          path.setAttribute("points", tag === "polygon" ? "0,40 " + line + " " + x(stop) + ",40" : line);
          svg.append(path);
        }
        const slide = e => {
          const r = e.currentTarget.getBoundingClientRect();
          if (r.width) inspect(from + (stop - from) * (e.clientX - r.left) / r.width);
        };
        c.slider = el("input", {type: "range", min: 0, max: stop - from, step: 1, "aria-label": caption,
          oninput: e => inspect(from + Number(e.target.value)), onpointermove: slide, onpointerdown: slide});
        c.slider.style.width = x(stop) + "%";
        return el("div", {class: "tl-row tl-curve tl-" + c.kind},
          el("div", {class: "tl-reading"}, el("span", {text: caption}), c.output),
          el("div", {class: "tl-graph"}, svg, c.marker, c.slider));
      }));
      inspect(cursor);
    }
    box.append(el("div", {class: "tl-load-head"}, toggle, windows, more, scale, stamp), body);
    draw();
    return box;
  }

  function render() {
    detail.replaceChildren();
    if (!rows?.length && !person?.spans.length) { plot.textContent = t(rows ? "tlEmpty" : "findFailed"); return; }
    const byTask = grouping.value === "task", groups = new Map();
    let min = Infinity, max = -Infinity, total = 0;
    for (const span of person?.spans || []) {
      min = Math.min(min, span.start);
      max = Math.max(max, span.end);
    }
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
    const from = Math.max(dayStart, Math.floor(min / 900) * 900);
    const until = Math.min(dayEnd, Math.max(from + 900, Math.ceil(max / 900) * 900));
    const pct = n => (n * 100 / (until - from)) + "%";
    const ticks = el("div", {class: "tl-ticks"});
    for (let i = 0; i <= 4; i++) ticks.append(el("span", {text: clock(from + (until - from) * i / 4).slice(0, 5)}));
    plot.replaceChildren(el("div", {class: "tl-row tl-axis"}, el("strong", {text: t("tlTotal") + " " + duration(total)}), ticks));
    if (person) plot.append(person.lane(pct, from));
    if (curves) plot.append(loadChart(from, until, max));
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

  $("bTimeline").replaceChildren(icon("clock"));
  $("bTimeline").onclick = $("rcTimeline").onclick = () => {
    date = el("input", {type: "date", value: iso(new Date()), "aria-label": t("tlDate"), onchange: load});
    grouping = el("select", {"aria-label": t("tlGroup"), onchange: render},
      el("option", {text: t("tlSession"), value: "session"}), el("option", {text: t("tlTask"), value: "task"}));
    const reports = el("button", {text: t("rpTitle"), class: "tl-reports",
      onclick: () => openReports(date.value, value => { date.value = value; load(); }, iso, duration)});
    personal = el("button", {text: t("hfTitle"), onclick: () => person?.open()});
    plot = el("div", {class: "tl-plot"});
    detail = el("div", {class: "tl-detail"});
    dialog.replaceChildren(el("div", {class: "find-head"}, el("h2", {id: "tlTitle", text: t("tlTitle")}),
      el("button", {text: "×", "aria-label": t("close"), onclick: () => dialog.close()})),
      el("div", {class: "tl-controls"},
        el("button", {text: "‹", "aria-label": t("tlPrev"), onclick: () => move(-1)}), date,
        el("button", {text: "›", "aria-label": t("tlNext"), onclick: () => move(1)}),
        el("button", {text: t("tlToday"), onclick: () => { date.value = iso(new Date()); load(); }}), reports, personal, grouping),
      el("div", {class: "tl-legend"}, kinds.map(k => el("span", {}, el("i", {class: "tl-" + k}), t("tl_" + k)))),
      plot, detail);
    dialog.showModal();
    load();
  };
})();
