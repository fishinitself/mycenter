// ACT-10..ACT-12. Build boundaries in the browser's calendar, including short and long days.
function openReports(selected, openDay, iso, duration) {
  const dialog = el("dialog", {class: "reports", "aria-labelledby": "rp-title"});
  const label = keys => keys.join(" + ") || t("tlUnknown");
  const elapsed = seconds => duration(Math.round(seconds));
  const dayName = at => new Date(at * 1000).toLocaleDateString(LANG, {day: "numeric", month: "short"});
  const average = row => row.active ? (row.work / row.active).toLocaleString(LANG, {maximumFractionDigits: 2}) : "—";
  const content = el("div", {class: "rp-content"});
  const period = el("div", {class: "rp-switch"});
  const date = el("input", {type: "date", value: selected, "aria-label": t("tlDate"), onchange: load});
  let week = false, group = "tasks", rev = 0;
  function move(n) {
    const d = new Date(date.value + "T00:00");
    d.setDate(d.getDate() + n * (week ? 7 : 1));
    date.value = iso(d);
    load();
  }
  async function load() {
    const id = ++rev;
    if (!date.value) date.value = iso(new Date());
    const d = new Date(date.value + "T00:00");
    if (week) d.setDate(d.getDate() - (d.getDay() + 6) % 7);
    const bounds = [];
    for (let i = 0; i <= (week ? 7 : 1); i++) {
      bounds.push(+d / 1000);
      d.setDate(d.getDate() + 1);
    }
    [...period.children].forEach((btn, i) => btn.setAttribute("aria-pressed", week === !!i));
    content.textContent = t("loading");
    try {
      const data = await api("/api/reports", {bounds});
      if (id !== rev || !dialog.open) return;
      if (data.failed) { content.textContent = t("findFailed"); return; }
      render(data, bounds);
    } catch (_) { if (id === rev) content.textContent = t("findFailed"); }
  }

  function render(data, bounds) {
    const r = data.total;
    const metric = (key, value, note, cls) => el("div", {class: cls}, el("small", {text: t(key)}),
      el("strong", {text: value}), el("small", {text: note}));
    const range = week ? dayName(bounds[0]) + " – " + dayName(bounds[6]) : dayName(bounds[0]);
    const go = at => { dialog.close(); openDay(iso(new Date(at * 1000))); };
    content.replaceChildren(el("div", {class: "rp-range"}, el("strong", {text: range}),
      !week && el("button", {text: t("tlTitle"), onclick: () => go(bounds[0])})),
      el("div", {class: "rp-metrics"},
        metric("hfTitle", elapsed(r.focus), t("rpManual", elapsed(r.manual)), "rp-focus"),
        metric("tlTotal", elapsed(r.work), t("rpActive", elapsed(r.active)), "tl-work"),
        metric("tl_human", elapsed(r.human), t("rpOther", elapsed(r.tool + r.external)), "tl-human"),
        metric("rpConcurrency", average(r), t("rpPeak", r.peak), "tl-tool")));
    if (data.focusStart === null || data.focusStart > bounds[0])
      content.append(el("p", {text: t(data.focusStart === null ? "rpDisabled" : "rpPartial")}));
    if (data.gaps) content.append(el("p", {text: t("rpGaps", data.gaps)}));
    if (week) {
      const max = Math.max(1, ...data.days.flatMap(x => [x.focus, x.work]));
      const chart = el("div", {class: "rp-chart"});
      data.days.forEach((day, i) => {
        const name = new Date(bounds[i] * 1000).toLocaleDateString(LANG, {weekday: "short", day: "numeric"});
        const hint = [dayName(bounds[i]), t("hfTitle") + " " + elapsed(day.focus), t("tlTotal") + " " + elapsed(day.work)].join(" · ");
        const bar = (value, cls) => {
          const b = el("i", {class: cls});
          b.style.height = (value * 100 / max) + "%";
          return b;
        };
        chart.append(el("button", {title: hint, "aria-label": hint, onclick: () => go(bounds[i])},
          el("div", {}, bar(day.focus, "rp-focus"), bar(day.work, "tl-work")), el("small", {text: name})));
      });
      content.append(el("div", {class: "rp-legend"},
        el("span", {class: "rp-focus", text: t("hfTitle")}),
        el("span", {class: "tl-work", text: t("tlTotal")})), chart);
    }
    const tabs = el("div", {class: "rp-switch"}), table = el("div", {class: "rp-table"});
    const columns = [["focus", "hfTitle"], ["work", "tlTotal"], ["human", "tl_human"], ["switches", "rpSwitches"]];
    function cells(row) {
      return columns.map(([field, key]) => el("span", {}, el("small", {text: t(key)}),
        row ? (field === "switches" ? String(row.switches) : elapsed(row[field])) : ""));
    }
    function refresh() {
      [...tabs.children].forEach(btn => btn.setAttribute("aria-pressed", btn.value === group));
      const rows = [...data[group]].sort((a, b) => b.focus - a.focus || b.work - a.work || label(a.keys).localeCompare(label(b.keys)));
      if (!rows.length) { table.textContent = t("tlEmpty"); return; }
      table.replaceChildren(el("div", {class: "rp-line rp-header"}, el("small", {text: t(group === "tasks" ? "rpTask" : "rpProject")}), cells()));
      for (const x of rows) {
        const summary = el("summary", {class: "rp-line"}, el("b", {}, gi("chevR"), label(x.keys)), cells(x));
        const details = el("div", {class: "rp-details"});
        for (const [k, seconds] of [["rpElapsed", x.elapsed], ["rpEstimated", x.focus - x.manual], ["hf_manual", x.manual],
          ["tl_tool", x.tool], ["tl_external", x.external]]) {
          details.append(el("span", {text: t(k) + " " + elapsed(seconds)}));
        }
        const item = el("details", {}, summary, details);
        if (x.recaps.length) item.append(el("ul", {}, x.recaps.map(text => el("li", {text}))));
        table.append(item);
      }
      table.append(el("div", {class: "rp-line rp-total"}, el("b", {text: t("rpTotal")}), cells(r)));
    }
    for (const [value, key] of [["tasks", "tlTask"], ["projects", "rpProjects"]])
      tabs.append(el("button", {text: t(key), value, onclick: () => { group = value; refresh(); }}));
    content.append(tabs, table, el("p", {text: t("rpNote")}));
    refresh();
  }

  for (const [flag, key] of [[false, "rpDay"], [true, "rpWeek"]])
    period.append(el("button", {text: t(key), onclick: () => { week = flag; load(); }}));
  dialog.append(el("div", {class: "find-head"}, el("h2", {id: "rp-title", text: t("rpTitle")}),
    el("button", {text: "×", "aria-label": t("close"), onclick: () => dialog.close()})),
    el("div", {class: "tl-controls"}, period, el("div", {class: "rp-dates"}, el("button", {text: "‹", "aria-label": t("rpPrev"), onclick: () => move(-1)}),
      date, el("button", {text: "›", "aria-label": t("rpNext"), onclick: () => move(1)})),
      el("button", {text: t("tlToday"), onclick: () => { date.value = iso(new Date()); load(); }})), content);
  document.body.append(dialog);
  dialog.onclose = () => dialog.remove();
  dialog.showModal();
  load();
}
