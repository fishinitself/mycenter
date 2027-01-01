// ARCH-19 (#745, G61): what a view asks of a view above it. A view imports from the views below it; to draw, open or
// load something a view above it owns (the Board drawn again, a dialog opened, the archive reloaded) it calls the
// command here, never the owner's function: so no view imports one above it. Commands are verbs only, never data.
// main.js wires each to its owner once, before any start; a command not wired, or wired twice, or not in NAMES, throws.
const NAMES = Object.freeze(["applyConfig", "askDone", "cardResize", "ccLaunch", "dismiss", "feedAsk", "handOver",
  "hideRef", "loadArchive", "mailAsk", "mapApply", "mapSetFocus", "mapView", "openClose", "openCreate", "openFind",
  "openOwn", "openPicker", "openSettings", "paceKick", "paintViewBtns", "pickView", "prAsk", "prNewSession",
  "prSeen", "rebuild", "redraw", "refresh", "renderArchive", "renderPower", "renderPrs", "searchDone", "searchTasks",
  "setPanelCount", "showRef", "splitKey", "splitPr", "toggleChain"]);
const SLOT = {};
const UP = Object.freeze(Object.fromEntries(NAMES.map(n => [n, (...a) => {
  if (!SLOT[n]) throw new Error("command " + n + " is not wired (main.js)");
  return SLOT[n](...a);
}])));
function wireCommands(fns) {
  for (const [n, f] of Object.entries(fns)) {
    if (!NAMES.includes(n) || SLOT[n]) throw new Error("command " + n + ": not in NAMES, or wired twice");
    SLOT[n] = f;
  }
}

export {UP, wireCommands};
