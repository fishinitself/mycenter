// ACT-7..ACT-9. A separate clock for the person, even when several agents run at once.
function humanTime(data, rows, day, end, reload, clock, duration) {
  const {settings, spans} = data;
  const total = spans.reduce((s, x) => s + (x.source === "exclude" ? 0 : x.end - x.start), 0);
  const title = t("hfTitle") + " · " + duration(total);
  const name = x => {
    const row = rows.find(r => r.sid === x.sid && r.agent === x.agent);
    return x.sid ? sesName(row || x) : "";
  };
  const time = at => at === end ? "24:00:00" : clock(at);
  const describe = x => [time(x.start) + " – " + time(x.end), t("hf_" + x.source),
    x.source !== "exclude" && (x.task || t("tlUnknown")), name(x)].filter(Boolean).join(" · ");

  function open(selected) {
    const dialog = el("dialog", {class: "hf", "aria-labelledby": "hfTitle"});
    const error = el("div", {role: "alert"});
    const header = el("div", {class: "find-head"}, el("h2", {id: "hfTitle", text: title}),
      el("button", {text: "×", "aria-label": t("close"), onclick: () => dialog.close()}));
    const choice = (values, display) => el("select", {}, values.map(v => el("option", {value: v, text: display(v)})));
    const field = (label, input) => el("label", {}, t(label), input);
    async function save(button, payload) {
      button.disabled = true;
      try {
        const response = await api("/api/human", payload);
        if (!response.ok) { error.textContent = t("hfError"); return; }
        dialog.close(); reload();
      } catch (_) { error.textContent = t("findFailed"); }
      finally { button.disabled = false; }
    }

    const list = el("div", {class: "hf-list"});
    const from = el("input", {type: "time", step: 1}), to = el("input", {type: "time", step: 1});
    const mode = choice(["manual", "exclude", "auto"], key => t("hf_" + key));
    const task = el("input", {type: "text", maxlength: 100, placeholder: t("tlUnknown"), list: "hfKeys"});
    const keys = new Set([...rows.flatMap(r => r.spans.flatMap(x => x.tasks)), ...spans.map(x => x.task)]);
    const options = el("datalist", {id: "hfKeys"}, [...keys].filter(Boolean).map(value => el("option", {value})));
    mode.onchange = () => { task.disabled = mode.value !== "manual"; };
    const evidence = el("p");
    function choose(x) {
      selected = x;
      from.value = clock(x.start); to.value = clock(x.end);
      task.value = x.task || "";
      mode.value = x.source === "exclude" ? "exclude" : "manual"; mode.onchange();
      evidence.textContent = x.at != null ? t("hfSignal", t("hf_" + x.source), clock(x.at)) : t("hfRange");
      [...list.children].forEach((b, i) => b.setAttribute("aria-pressed", spans[i] === x));
      error.textContent = "";
    }
    for (const x of spans) {
      list.append(el("button", {onclick: () => choose(x)}, el("span", {text: time(x.start) + " – " + time(x.end)}),
        el("b", {text: x.source === "exclude" ? "—" : x.task || t("tlUnknown")}),
        el("span", {text: [t("hf_" + x.source), name(x)].filter(Boolean).join(" · ")})));
    }
    function instant(input, original) {
      if (!input.value) return NaN;
      const [h, m, s = 0] = input.value.split(":").map(Number);
      const d = new Date(day * 1000);
      d.setHours(h, m, s, 0);
      if (d.getHours() !== h) return NaN;
      if (original != null && clock(original) === clock(+d / 1000)) return original;
      if (input === to && h + m + s === 0) return end;
      return +d / 1000;
    }
    const apply = el("button", {class: "primary", text: t("apply"), onclick: () => {
      const start = instant(from, selected?.start), finish = instant(to, selected?.end);
      if (!(day <= start && start < finish && finish <= end && finish <= Date.now() / 1000)) {
        error.textContent = t("hfError"); return;
      }
      save(apply, {action: "edit", start, end: finish, mode: mode.value, task: task.disabled ? "" : task.value.trim()});
    }});
    const editor = el("div", {class: "hf-editor"}, field("hfFrom", from), field("hfTo", to),
      field("hfMode", mode), field("hfTask", task), options, apply);
    if (selected || spans.length) choose(selected || spans[0]);
    else evidence.textContent = t("hfRange");

    const idle = choice([60, 180, 300], v => t("tlMinutes", v / 60));
    const days = choice([0, 7, 30, 90, 365], v => v ? t("hfDays", v) : t("hfOff"));
    idle.value = settings.idle; days.value = settings.days;
    const front = el("input", {type: "checkbox"}), calendar = el("input", {type: "checkbox"});
    front.checked = settings.front; calendar.checked = settings.calendar;
    function configure(button, erase) {
      if ((erase || Number(days.value) < settings.days) && !confirm(t("hfConfirm"))) return;
      save(button, {action: "settings", days: Number(days.value), idle: Number(idle.value),
        front: front.checked, calendar: calendar.checked, erase});
    }
    const prefs = el("details", {}, el("summary", {text: t("hfSettings")}),
      el("div", {class: "hf-editor"}, field("hfIdle", idle), field("hfKeep", days)),
      el("label", {}, front, t("hfFront")), el("label", {}, calendar, t("hfCalendar")),
      el("div", {class: "hf-editor"}, el("button", {text: t("apply"), onclick: e => configure(e.currentTarget, false)}),
        el("button", {text: t("hfErase"), onclick: e => configure(e.currentTarget, true)})));
    prefs.open = !settings.days;
    dialog.append(header, el("strong", {text: new Date(day * 1000).toLocaleDateString(LANG, {dateStyle: "long"})}));
    if (settings.days) dialog.append(el("p", {text: t("hfInfo", settings.idle / 60)}), list, evidence, editor);
    dialog.append(error, prefs);
    document.body.append(dialog);
    dialog.onclose = () => dialog.remove();
    dialog.showModal();
    const active = list.querySelector('[aria-pressed=true]');
    if (active) list.scrollTop = active.offsetTop - list.offsetTop;
  }

  function lane(pct, from) {
    const track = el("div", {class: "tl-track hf-track"});
    for (const x of spans) {
      const hint = describe(x);
      const bar = el("button", {class: "tl-bar hf-" + x.source, title: hint, "aria-label": hint, onclick: () => open(x)});
      bar.style.left = pct(x.start - from);
      bar.style.width = pct(x.end - x.start);
      track.append(bar);
    }
    return el("div", {class: "tl-row hf-row"}, el("button", {class: "tl-name", onclick: () => open()},
      el("b", {text: t("hfTitle")}), el("small", {text: duration(total)})), track);
  }
  return {open, lane, spans};
}
