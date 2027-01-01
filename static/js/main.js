// ARCH-14, ARCH-17, G58 (#735): the page's entry, the one script index.html loads. Importing the scripts runs every
// module, each of which only declares what it has and sets up its own data; then what each does once at the start
// (wiring the page, the first loads) runs here, in this order, after the views' commands are wired (ARCH-19).
import {wireCommands} from "./commands.js";
import {startUtil} from "./util.js";
import {cardResize, openOwn, splitKey, splitPr, startSessions, toggleChain} from "./sessions.js";
import {mapApply, mapSetFocus, mapView, startMap} from "./map.js";
import {askDone, dismiss, feedAsk, hideRef, mailAsk, prAsk, prNewSession, prSeen, renderPrs, showRef,
  startInbox} from "./inbox.js";
import {loadArchive, paceKick, paintViewBtns, pickView, rebuild, redraw, refresh, setPanelCount,
  startBoard} from "./board.js";
import {applyConfig, ccLaunch, openSettings, renderArchive, startSettings} from "./settings.js";
import {handOver, openClose, openCreate, openPicker, renderPower, searchDone, searchTasks,
  startDialogs} from "./dialogs.js";
import {openFind, startSearch} from "./search.js";
import {startSummary} from "./summary.js";
// the views' commands to the views above them (commands.js): wrapped, so a test's stub of the owner's name is what runs
wireCommands({applyConfig: (...a) => applyConfig(...a), askDone: (...a) => askDone(...a),
  cardResize: (...a) => cardResize(...a), ccLaunch: (...a) => ccLaunch(...a), dismiss: (...a) => dismiss(...a),
  feedAsk: (...a) => feedAsk(...a), handOver: (...a) => handOver(...a), hideRef: (...a) => hideRef(...a),
  loadArchive: (...a) => loadArchive(...a), mailAsk: (...a) => mailAsk(...a), mapApply: (...a) => mapApply(...a),
  mapSetFocus: (...a) => mapSetFocus(...a), mapView: (...a) => mapView(...a), openClose: (...a) => openClose(...a),
  openCreate: (...a) => openCreate(...a), openFind: (...a) => openFind(...a), openOwn: (...a) => openOwn(...a),
  openPicker: (...a) => openPicker(...a), openSettings: (...a) => openSettings(...a),
  paceKick: (...a) => paceKick(...a), paintViewBtns: (...a) => paintViewBtns(...a),
  pickView: (...a) => pickView(...a), prAsk: (...a) => prAsk(...a), prNewSession: (...a) => prNewSession(...a),
  prSeen: (...a) => prSeen(...a), rebuild: (...a) => rebuild(...a), redraw: (...a) => redraw(...a),
  refresh: (...a) => refresh(...a), renderArchive: (...a) => renderArchive(...a),
  renderPower: (...a) => renderPower(...a), renderPrs: (...a) => renderPrs(...a),
  searchDone: (...a) => searchDone(...a), searchTasks: (...a) => searchTasks(...a),
  setPanelCount: (...a) => setPanelCount(...a), showRef: (...a) => showRef(...a), splitKey: (...a) => splitKey(...a),
  splitPr: (...a) => splitPr(...a), toggleChain: (...a) => toggleChain(...a)});
startUtil(); startSessions(); startMap(); startInbox(); startBoard(); startSettings(); startDialogs(); startSearch(); startSummary();
