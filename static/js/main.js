// ARCH-14, ARCH-17, G58 (#735): the page's entry, the one script index.html loads. Importing the scripts runs every
// module, each of which only declares what it has and sets up its own data; then what each does once at the start
// (wiring the page, the first loads) runs here, in this order.
import {startUtil} from "./util.js";
import {startSessions} from "./sessions.js";
import {startMap} from "./map.js";
import {startInbox} from "./inbox.js";
import {startBoard} from "./board.js";
import {startSettings} from "./settings.js";
import {startDialogs} from "./dialogs.js";
import {startSearch} from "./search.js";
import {startSummary} from "./summary.js";
startUtil(); startSessions(); startMap(); startInbox(); startBoard(); startSettings(); startDialogs(); startSearch(); startSummary();
