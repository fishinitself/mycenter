import {CFG} from "./cfg.js";
import {LANG, t} from "./i18n.js";
const COLORS = {red:"#d6452f",blue:"#3a6fc4",green:"#2f9d57",yellow:"#d4a514",purple:"#8a4fd0",orange:"#e07b22",pink:"#e0529c",cyan:"#1fa6b8"};
// S-3 (#437): a session with no color of its own (Codex has no /color) gets one from its id, so its card's edge is never empty
function colorOf(e) {
  if (COLORS[e.color]) return COLORS[e.color];
  const k = Object.keys(COLORS); let h = 0;
  for (const c of String(e.id || "")) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return COLORS[k[h % k.length]];
}
const $ = id => document.getElementById(id);

// line icons drawn alike (the ⚙ and ⏻ glyphs come out at different sizes in different fonts)
const ICONS = {
  terminal: `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="2" y="4" width="20" height="16" rx="3"/><path d="m6 9 3 3-3 3m6 0h5"/></svg>`,
  radar: `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="M12 12V2a10 10 0 0 1 9.66 7.41Z" stroke="none" fill="currentColor" opacity=".32"/><path d="m12 12 9.66-2.59"/><g fill="currentColor" stroke="none"><circle cx="7.5" cy="9" r="1.6"/><circle cx="14" cy="17" r="1.6"/></g></svg>`,
  archive: `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="2" y="3" width="20" height="5" rx="1"/><path d="M4 8v11a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8M9 13h6"/></svg>`,
  recaps: `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 2h10l5 5v15H4V2zM14 2v6h6M8 12h8M8 16h6"/></svg>`,
aim: `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="2.5"/><line x1="12" y1="1.5" x2="12" y2="5"/><line x1="12" y1="19" x2="12" y2="22.5"/><line x1="1.5" y1="12" x2="5" y2="12"/><line x1="19" y1="12" x2="22.5" y2="12"/></svg>`, check: `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="20 6 9 17 4 12"/></svg>`, ask: `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6.8 7.6a5.2 5.2 0 1 1 7.4 4.7c-1.4.7-2.2 1.8-2.2 3.3v.6"/><line x1="12" y1="20.5" x2="12.01" y2="20.5"/></svg>`, clock: `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>`, moon: `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>`, link: `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/></svg>`, alert: `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>`, msg: `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"/></svg>`, search: `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>`, pr: `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="18" cy="18" r="3"/><circle cx="6" cy="6" r="3"/><path d="M13 6h3a2 2 0 0 1 2 2v7"/><line x1="6" y1="9" x2="6" y2="21"/></svg>`, mail: `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 4h16c1.1 0 2 .9 2 2v12c0 1.1-.9 2-2 2H4c-1.1 0-2-.9-2-2V6c0-1.1.9-2 2-2z"/><polyline points="22,6 12,13 2,6"/></svg>`, cal: `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="4" width="18" height="18" rx="2" ry="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg>`, phone: `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72 12.84 12.84 0 0 0 .7 2.81 2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45 12.84 12.84 0 0 0 2.81.7A2 2 0 0 1 22 16.92z"/></svg>`, max: `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 3H5a2 2 0 0 0-2 2v3m18 0V5a2 2 0 0 0-2-2h-3m0 18h3a2 2 0 0 0 2-2v-3M3 16v3a2 2 0 0 0 2 2h3"/></svg>`, min: `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 3v3a2 2 0 0 1-2 2H3m18 0h-3a2 2 0 0 1-2-2V3m0 18v-3a2 2 0 0 1 2-2h3M3 16h3a2 2 0 0 1 2 2v3"/></svg>`, gear: `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>`, vmap: `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m2 6 6.5-3 7 3L22 3v15l-6.5 3-7-3L2 21zM8.5 3v15m7-12v15"/></svg>`, power: `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18.36 6.64a9 9 0 1 1-12.73 0"/><line x1="12" y1="2" x2="12" y2="12"/></svg>`};
ICONS.vboard = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><rect x="2" y="4" width="20" height="16" rx="2"/><path d="M6 9h6m5 0h1M6 15h6m5 0h1"/></svg>`;
// the Radar's actions (RAD-11d): what to do, not what the object is
// #522: the map's groups: fold all (chevrons in), active only (a half-filled circle), unfold all (chevrons out)
ICONS.foldAll = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 4l5 5 5-5M7 20l5-5 5 5"/></svg>`;
ICONS.activeOnly = `<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" fill="none" stroke="currentColor" stroke-width="2"/><path d="M12 6.5a5.5 5.5 0 0 1 0 11z" fill="currentColor"/></svg>`;  // #529: a ring, a half disc inside, apart
ICONS.unfoldAll = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 9l5-5 5 5M7 15l5 5 5-5"/></svg>`;
ICONS.info = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6"/><circle cx="12" cy="7.5" r="1.1" fill="currentColor" stroke="none"/></svg>`;
// #522: a branch's or a group's state on the map: folded (chevron right), open (chevron down); drawn, not a font glyph
ICONS.chevR = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 5l7 7-7 7"/></svg>`;
ICONS.chevD = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 9l7 7 7-7"/></svg>`;
ICONS.clock = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="13" r="8"/><path d="M12 9v4l2.5 2M10 2h4"/></svg>`;
// M-0c (#601): waiting on others: two people
ICONS.people = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="9" cy="8" r="3.2"/><path d="M3 20c0-3.3 2.7-6 6-6s6 2.7 6 6"/><circle cx="17" cy="9" r="2.6"/><path d="M16.5 14.2c2.6.3 4.5 2.6 4.5 5.3"/></svg>`;
// M-0, #602: offers (💡): a bulb
ICONS.bulb = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 18h6M10 21h4"/><path d="M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2.1h5c0-.9.4-1.6 1-2.1A6 6 0 0 0 12 3z"/></svg>`;
// NOTE-2 (#672): notifications of Your turn: a bell
ICONS.bell = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/></svg>`;
ICONS.eye = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg>`;
ICONS.reply = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="9 14 4 9 9 4"/><path d="M20 20v-7a4 4 0 0 0-4-4H4"/></svg>`;
ICONS.wrench = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"/></svg>`;
ICONS.hand = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18 11V6a2 2 0 0 0-4 0"/><path d="M14 10V4a2 2 0 0 0-4 0v2"/><path d="M10 10.5V6a2 2 0 0 0-4 0v8"/><path d="M18 8a2 2 0 1 1 4 0v6a8 8 0 0 1-8 8h-2c-2.8 0-4.5-.86-6-2.34l-3.6-3.6a2 2 0 0 1 2.83-2.82L7 15"/></svg>`;
ICONS.hammer = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m15 12-8.4 8.4a2.1 2.1 0 0 1-3-3L12 9"/><path d="m18 15 4-4"/><path d="m21.5 11.5-1.9-1.9A2 2 0 0 1 19 8.2V7l-2.3-2.3a6 6 0 0 0-4.2-1.7L9 3l.9.8A6.2 6.2 0 0 1 12 8.4V10l2 2h1.2a2 2 0 0 1 1.4.6l1.9 1.9"/></svg>`;  // CI-6: fix a build
ICONS.app = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="2" y="3" width="20" height="14" rx="2"/><line x1="8" y1="21" x2="16" y2="21"/><line x1="12" y1="17" x2="12" y2="21"/></svg>`;
ICONS.pin = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="12" y1="17" x2="12" y2="22"/><path d="M5 17h14v-1.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V6h1a2 2 0 0 0 0-4H8a2 2 0 0 0 0 4h1v4.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24Z"/></svg>`;
ICONS.term = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/></svg>`;
ICONS.zoomOut = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="5" y1="12" x2="19" y2="12"/></svg>`;
// the map's ← Back to the focus before (CARD-26, #515)
ICONS.back = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M19 12H5m6-6-6 6 6 6"/></svg>`;
// the map's next waiting session (CARD-28, #514): a play-next mark
ICONS.next = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 5 8 7-8 7z"/><line x1="18" y1="5" x2="18" y2="19"/></svg>`;
ICONS.zoomIn = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>`;
ICONS.fit = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 8V5a2 2 0 0 1 2-2h3M16 3h3a2 2 0 0 1 2 2v3M21 16v3a2 2 0 0 1-2 2h-3M8 21H5a2 2 0 0 1-2-2v-3"/></svg>`;
ICONS.collapse = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="7 11 12 6 17 11"/><polyline points="7 18 12 13 17 18"/></svg>`;
// #529: the board's glyph icons, drawn (font glyphs come out tiny, blurred or as another sign in some themes)
ICONS.task = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3.5l8.5 8.5-8.5 8.5L3.5 12z" fill="currentColor"/></svg>`;
ICONS.pr = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="6" cy="6" r="2.5"/><circle cx="6" cy="18" r="2.5"/><circle cx="18" cy="18" r="2.5"/><path d="M6 8.5v7M18 15.5V10a3 3 0 0 0-3-3h-4M13 4.5 10.5 7 13 9.5"/></svg>`;
ICONS.branch = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="6" cy="5" r="2.5"/><circle cx="6" cy="19" r="2.5"/><circle cx="18" cy="7" r="2.5"/><path d="M6 7.5v9M18 9.5c0 4.5-6 3.5-11 7.5"/></svg>`;
ICONS.run = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 12a8 8 0 1 1-2.4-5.7M20 4v5h-5"/></svg>`;
ICONS.ok = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7"/></svg>`;
ICONS.x = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18"/></svg>`;
ICONS.open = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 17 17 7M9 7h8v8"/></svg>`;
ICONS.dots = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="5" cy="12" r="1.9" fill="currentColor" stroke="none"/><circle cx="12" cy="12" r="1.9" fill="currentColor" stroke="none"/><circle cx="19" cy="12" r="1.9" fill="currentColor" stroke="none"/></svg>`;
ICONS.mail = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="5" width="18" height="14" rx="2"/><path d="m3 7 9 6 9-6"/></svg>`;
ICONS.copy = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/></svg>`;
ICONS.pencil = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 20h4L19 9l-4-4L4 16z"/></svg>`;
ICONS.note = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 4h14v10l-6 6H5z"/><path d="M13 20v-6h6"/></svg>`;
ICONS.queue = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 3h10M7 21h10M8 3v3l4 6 4-6V3M8 21v-3l4-6 4 6v3"/></svg>`;
ICONS.gear = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="3"/><path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3M5.3 5.3l2.1 2.1M16.6 16.6l2.1 2.1M5.3 18.7l2.1-2.1M16.6 7.4l2.1-2.1"/></svg>`;
ICONS.spark = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3l2 7 7 2-7 2-2 7-2-7-7-2 7-2z" fill="currentColor"/></svg>`;
ICONS.undo = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 14 4 9l5-5"/><path d="M4 9h10a6 6 0 0 1 0 12h-3"/></svg>`;
ICONS.handover = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 12h2.5M8.5 12H11M14 12h6M16 7l5 5-5 5"/></svg>`;
ICONS.swap = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 8h15M15 4l4 4-4 4M20 16H5M9 12l-4 4 4 4"/></svg>`;
ICONS.triU = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 6l7 11H5z" fill="currentColor" stroke="none"/></svg>`;
ICONS.triD = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 18 5 7h14z" fill="currentColor" stroke="none"/></svg>`;
// SUM-5 (#561): the Summary's day/week arrows
ICONS.left = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m15 18-6-6 6-6"/></svg>`;
ICONS.right = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m9 18 6-6-6-6"/></svg>`;
const icon = n => { const t = document.createElement("template"); t.innerHTML = ICONS[n]; return t.content.firstChild; };
// #529: an icon inside a line of text, as big as the text
const gi = n => { const e = icon(n); e.classList.add("gi"); return e; };
// #529: a button that removes or closes: a drawn ✕, its tip read aloud
const xBtn = props => el("button", {"aria-label": props.title, ...props}, gi("x"));

const TIP_MAX = 200;  // #281: a tooltip is a hint, not a reader: a longer text is cut (the card or row shows it all)
const tipOf = v => { v = String(v); return v.length > TIP_MAX ? v.slice(0, TIP_MAX).replace(/\s+\S*$/, "") + "…" : v; };
// #529: a label that starts with one of these signs (the translations' "✦ Ask", "✓ Handed over") shows it drawn
const LEAD_ICON = {"✦": "spark", "✓": "ok", "✗": "x", "↩": "undo"};
function el(tag, props = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "title" && v != null) e.setAttribute("title", v === "" ? "" : tipOf(v));  // "": no tooltip, not the parent's
    else if (k === "text") { const g = LEAD_ICON[String(v)[0]]; if (g && String(v)[1] === " ") e.append(gi(g), String(v).slice(1)); else e.textContent = v; }
    else if (k === "class") e.className = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (v != null) e.setAttribute(k, v);
  }
  for (const k of kids.flat()) if (k) e.append(k);
  return e;
}
// M-0, S-22 (#539): one session, one model of who it is; every view (the Board, the map, Your turn, the Radar's menus,
// Recaps, search, dialogs) shows it from here and computes nothing of its own.
// #653: the one ⋯ that opens a session's or a row's menu, the same in the card, the map's leaf and the Radar's row
function dotsBtn(cls, open) {
  return el("button", {class: "icon dots " + cls, title: t("cardMenuTip"), "aria-label": t("cardMenuTip"), onclick: ev => { ev.stopPropagation(); ev.preventDefault(); open(ev.currentTarget); }}, gi("dots"));
}
// S-22 (#628): its name: the agent's name (one that is a file or a picture, cleaned by the server:
// board_name), else its goal, else its first words, else its id. First words are not a name: an agent's name that
// is only the start of the first request gives way to the goal. x: a live session, a closed one ({sid, name}), an entry
function sesName(x) {
  if (!x) return "";
  const e = x.entry || x, id = e.id || x.sid || "";
  const first = String(e.first_prompt || "").replace(/\s+/g, " ").trim(), low = first.toLowerCase();
  const own = String(x.board_name ?? (x.name || e.title || e.ai_title || x.title || "")).replace(/^MY CENTER:\s*/, "").trim();
  const firstWords = n => !!first && low.startsWith(n.replace(/\s+/g, " ").replace(/…$/, "").trim().toLowerCase());
  const goal = String(x.focus || x.task || "").trim();  // a recap's task is its goal
  return (own && !firstWords(own) ? own : goal || own) || first.slice(0, 60) || id.slice(0, 8);
}
// S-22 (#628): a session's headline everywhere: Name [key, unless the name holds it] [goal, unless the name holds it];
// where room is short the goal goes first, then the key, never the name. The one place a headline is made.
function sesParts(x) {
  if (!x) return {name: "", key: "", goal: ""};
  const name = sesName(x), low = name.toLowerCase();
  const lead = String(x.task || x.name || x.entry?.title || "").match(/^\s*([A-Z][A-Z0-9]*-\d+)\b/);
  const key0 = (x.entry && (x.tree || x.linked) ? sesKey(x) : "") || (lead ? lead[1] : "");
  const has = k => new RegExp("(^|[^A-Za-z0-9-])" + k.replace(/[-]/g, "\\-") + "($|[^0-9])", "i").test(name);
  const key = key0 && !has(key0) ? key0 : "";
  let goal = String(x.focus || x.task || "").replace(/\s+/g, " ").trim();
  if (key0) goal = goal.replace(new RegExp("^" + key0 + "[\\s:—–-]*", "i"), "");
  if (goal && low.includes(goal.toLowerCase())) goal = "";
  return {name, key, goal};
}
function sesTitle(x, short) { const p = sesParts(x); return [p.name, p.key, short ? "" : p.goal].filter(Boolean).join(" · "); }
// its task: the key it took (take_key), else the key its name begins with among its own tasks, else its own task
// with a branch, else its first own task. Mentions never choose (CARD-41)
function sesKey(s) {
  const roots = [...(s.tree?.roots || []), ...(s.tree?.groups?.done || [])], tasks = roots.filter(n => n.kind === "task");
  const lead = ((s.name || s.entry?.title || "").match(/^\s*([A-Z][A-Z0-9]*-\d+)\b/) || [])[1];
  return s.linked?.[0] || (lead && tasks.find(n => n.ref === lead) ? lead : "") || (tasks.find(n => n.children?.some(c => c.kind === "branch")) || tasks[0])?.ref || "";
}
function toast(msg) {  // a message at the bottom: it rises in, stays 4 s and fades out (each theme draws its own)
  const t = $("toast"); t.textContent = msg; t.classList.remove("show"); void t.offsetWidth; t.classList.add("show");
  clearTimeout(toast.t); toast.t = setTimeout(() => t.classList.remove("show"), 4000);
}
let API_WAIT = 30000;   // SPD-6a (#612): a call the server does not answer in 30 s fails, so a hung server shows
// ARCH-15: the board's version, asked without the page's token (a board started again has another one); null when it
// does not answer
const boardVersion = () => fetch("/api/version").then(r => r.json()).then(d => d.version || null, () => null);
async function api(path, body) {
  const ctl = new AbortController(), timer = setTimeout(() => ctl.abort(), API_WAIT);
  let r;
  try {
    r = await fetch(path, body ? {method: "POST", headers: {"Content-Type": "application/json", "X-Token": TOKEN, "X-Lang": LANG}, body: JSON.stringify(body), signal: ctl.signal}
      : {headers: {"X-Lang": LANG}, signal: ctl.signal});
  } catch (x) { throw x.name === "AbortError" ? new Error(t("apiTimeout")) : x; } finally { clearTimeout(timer); }
  const d = await r.json().catch(() => ({}));
  if (r.status === 503 && d.indexing) {  // the board is reading the sessions' history: say so, wait, ask again
    const box = document.getElementById("lSess"), pr = d.progress, n = pr && pr[1] ? pr[0] + " / " + pr[1] : "";
    if (box && !box.querySelector(".card")) box.replaceChildren(el("div", {class: "empty", text: t("loadingHistory", n)}));
    await new Promise(res => setTimeout(res, 700));
    return api(path, body);
  }
  if (r.status === 403 && body) { toast(t("stalePage")); setTimeout(() => location.reload(), 800); }
  if (!r.ok) throw new Error(d.error || r.statusText);
  return d;
}
function ago(sec) {
  if (sec < 60) return t("justNow");
  const m = Math.floor(sec / 60); if (m < 60) return m + " " + t("min");
  // PANE-17 (#543): minutes only while they matter: "1 h 50 min", "2 h", "26 h"; days from two
  const h = Math.floor(m / 60); if (h < 48) return h + " " + t("h") + (h < 10 && m % 60 ? " " + (m % 60) + " " + t("min") : "");
  return Math.floor(h / 24) + " " + t("d");
}
function tsSec(iso) { return iso ? Date.parse(iso) / 1000 : 0; }
// M-0f (#627 D): since when a session is in its state, one answer for the Board, its card, the map and Your turn: a
// working one since its turn began; one that waits for me for an object (a PR, a question, a mail) since that object
// came; else since its last words or its state's start, whichever is later
function sinceOf(s) {
  if (s.lane === "busy" || /_waits$/.test((s.label || {}).code || "")) return s.status_since || 0;
  return Math.max(s.status_since || 0, tsSec((s.entry || {}).last_text_ts));
}
// M-0g (#627 F): whether a session's recap is current, one answer for Your turn, its card, Recaps and the Radar's menu:
// the session is not working, and the recap read its last words (its cutoff; else it came after them) and nothing
// was said or asked since
function recapFresh(s, rc) {
  if (!s || !rc || s.lane === "busy") return false;
  const e = s.entry || {}, read = rc.cutoff ? tsSec(rc.cutoff) + 1 : (rc.at || 0) + 5;
  return Math.max(tsSec(e.last_text_ts), tsSec(e.last_prompt_ts)) <= read;
}
function keyUrl(k) {
  const p = k.split("-")[0], b = CFG.issue_bases;
  if (CFG.key_routes && CFG.key_routes[p]) return CFG.key_routes[p] + "/browse/" + k;
  const inst = b.find(j => j.prefixes.includes(p)) || b.find(j => j.prefixes.includes("*"));
  return inst ? inst.url + "/browse/" + k : null;
}
function prRef(pr) { return pr.repo + (pr.src === "GL" ? "!" : "#") + pr.id; }  // GitLab names a merge request repo!iid
// M-0i (#627 H): a pull request's one name: "repo#12" (GitLab "repo!12"), short "#12" / "!12"; from the board's
// record, a tree node ({label, ref}) or its address; every view names it so
function prName(x, short) {
  const full = typeof x === "string" ? prLabel(x) : x.id != null ? (x.repo || "") + (x.src === "GL" ? "!" : "#") + x.id : x.label || prLabel(x.ref || x.url || "");
  const m = short && full.match(/([#!]\d+)$/);
  return m ? m[1] : full;
}
// M-0m (#627 I): a tree's node (a task, a branch, a pull request, a mail, a build) as every view shows it: its icon,
// its label (a pull request by its one name, M-0i) and where it opens; the card's line and tree and the map ask this
function nodeOf(n, short) {
  const k = n.kind, icon = {task: "task", branch: "branch", mail: "mail", pr: "pr"}[k] || null;
  const label = k === "task" || k === "branch" ? n.ref : k === "mail" ? n.label || (n.mail && n.mail.from) || "" : k === "pr" ? prName(n, short)
    : "TC " + tcLabel(n.ref || "");
  const url = k === "task" ? (n.keyless ? n.url : keyUrl(n.ref)) : k === "pr" ? n.ref : k === "mail" ? n.web || (n.mail && n.mail.web) || null : null;
  return {kind: k, icon, label, url};
}
function prLabel(u) {
  const g = u.match(/\/([^/]+)\/-\/merge_requests\/(\d+)/);  // GitLab: repo!iid
  if (g) return g[1] + "!" + g[2];
  const m = u.match(/repos\/([^/]+)\/pull-requests\/(\d+)/) || u.match(/github\.com\/[^/]+\/([^/]+)\/pull\/(\d+)/)
    || u.match(/\/[^/]+\/([^/]+)\/pulls\/(\d+)$/);  // Gitea, Forgejo: <owner>/<repo>/pulls/<index>
  return m ? m[1] + "#" + m[2] : u;
}

// a PR no longer on the board's list: an open one in the chip's own colour (green read as "done"), merged purple, closed grey
const PR_ST = {OPEN: "var(--fg)", MERGED: "#8a4fd0", DECLINED: "var(--muted)", CLOSED: "var(--muted)"};
function tcLabel(u) { const m = u.match(/buildConfiguration\/([^/]+)\/(\d+)/) || u.match(/buildId=(\d+)/) || u.match(/build\/(\d+)/); return m ? (m[2] ? m[1].replace(/^.*?_/, "") + " #" + m[2] : "#" + m[1]) : u; }
function link(href, text, title, style) { return el("a", {class: "chip", href, target: "_blank", text, title, style}); }
// a chip with "⋯" on hover: a menu of what can be done with it, in words. items: {head} (what the chip is to the session) |
// [label, action, bold?] | "-" (a line) | a string (a note) | null (left out)
function chipWrap(chip, kind, items) {
  const w = el("span", {class: "mchip" + (kind ? " " + kind : "")}, chip);
  if (items) w.append(el("button", {class: "cm-dots", title: t("cmTip"), "aria-label": t("cmTip"), onclick: ev => { ev.stopPropagation(); ev.preventDefault(); chipMenu(w, items); }}, gi("dots")));
  return w;
}
let CHIP_MENU = null;
// a line of text from the user, in a small dialog of the page (the browser's own prompt dialog blocks the page): ok(text) on
// Enter or the button; its promise's error is told
function askText(title, value, ok) {
  let d = $("dAsk");
  if (!d) {
    d = el("dialog", {id: "dAsk", class: "ask-dlg", "aria-labelledby": "aTitle"}, el("p", {id: "aTitle"}), el("input", {id: "aInput"}),
      el("div", {class: "row"}, el("button", {id: "aNo", text: t("cancel"), onclick: () => d.close()}), el("button", {class: "primary", id: "aGo", text: t("apply")})));
    document.body.append(d);
  }
  $("aTitle").textContent = title; $("aInput").value = value || ""; $("aNo").textContent = t("cancel"); $("aGo").textContent = t("apply");
  const go = () => { const v = $("aInput").value.trim(); if (!v) return; d.close(); Promise.resolve(ok(v)).catch(x => toast(x.message)); };
  $("aGo").onclick = go; $("aInput").onkeydown = ev => { if (ev.key === "Enter") go(); };
  d.showModal(); $("aInput").focus(); $("aInput").select();
}
// RAD-11h: a redraw makes the page's elements anew. An element's mark finds the one that stands for it now: by the object
// it is of (a Radar row's data-mk, a card's session, else the nearest id) and, inside, the same kind with the same words
function markOf(n) {
  const h = n && n.closest && n.closest("[data-mk], .card[data-sid], [id]");
  if (!h) return null;
  const sel = h.dataset.mk ? `[data-mk="${CSS.escape(h.dataset.mk)}"]` : h.dataset.sid ? `.card[data-sid="${CSS.escape(h.dataset.sid)}"]` : "#" + CSS.escape(h.id);
  if (h === n) return {sel};
  const like = x => x.tagName === n.tagName && (x.classList[0] || "") === (n.classList[0] || "") && x.textContent === n.textContent;
  return {sel, like, i: [...h.querySelectorAll("*")].filter(like).indexOf(n)};
}
function twinOf(m) {
  const h = m && document.querySelector(m.sel);
  return !h ? null : m.like ? [...h.querySelectorAll("*")].filter(m.like)[m.i] || null : h;
}
// the keyboard's focus over a redraw: -> what puts it back where it was
function holdFocus() {
  const a = document.activeElement, m = a && a !== document.body ? markOf(a) : null;
  return () => { if (m && !a.isConnected) { const n = twinOf(m); if (n) n.focus({preventScroll: true}); } };
}
// after a redraw: the open menu belongs to its object's new element; with the object gone, it closes
function keepMenu() {
  if (!CHIP_MENU || CHIP_MENU.anchor.isConnected) return;
  const a = twinOf(CHIP_MENU.mark);
  if (!a) return closeChipMenu();
  CHIP_MENU.anchor = a; a.classList.add("on");
}
function placeChipMenu() {
  const {menu: m, anchor: w} = CHIP_MENU, r = w.getBoundingClientRect(), mw = m.offsetWidth, mh = m.offsetHeight;
  m.style.left = Math.max(8, Math.min(r.left, innerWidth - mw - 8)) + "px";
  // #374: never out of the window: a menu taller than it scrolls, and its top stays inside
  m.style.maxHeight = (innerHeight - 16) + "px";
  const h = Math.min(mh, innerHeight - 16);
  m.style.top = Math.max(8, r.bottom + 4 + h > innerHeight - 8 ? r.top - 4 - h : r.bottom + 4) + "px";
}
function chipMenu(w, items) {
  if (!w.isConnected) w = twinOf(markOf(w)) || w;  // drawn again since
  if (CHIP_MENU) { const same = CHIP_MENU.anchor === w; closeChipMenu(); if (same) return; }
  const list = items.filter(Boolean), m = el("div", {class: "cm-menu", role: "menu", tabindex: "-1"}), was = document.activeElement;
  for (const it of list) {
    if (it === "-") m.append(el("hr"));
    else if (it.head !== undefined) { if (it.head) m.append(el("div", {class: "cm-head", text: it.head})); }  // an empty head: none
    else if (typeof it === "string") m.append(el("div", {class: "cm-note", text: it}));
    else if (it instanceof Element) m.append(it);  // a row of its own (a card menu's colors)
    else m.append(el("button", {class: "cm-item", onclick: ev => { ev.stopPropagation(); closeChipMenu(true); it[1](); }}, typeof it[0] === "string" ? el("span", {text: it[0]}) : it[0], it[2] ? el("b", {}, " ", it[2]) : null));  // #529: a label's sign drawn
  }
  while (m.firstChild && m.firstChild.tagName === "HR") m.firstChild.remove();
  document.body.append(m);
  w.classList.add("on");
  CHIP_MENU = {menu: m, anchor: w, mark: markOf(w), from: was && was !== document.body ? {node: was, mark: markOf(was)} : null};
  placeChipMenu();
  (m.querySelector("button") || m).focus({preventScroll: true});
}
// a legend's click, as in Grafana (CARD-32, RAD-10d): a click shows only that kind, or all again when it was the only one
// shown; with ⌘ or Ctrl it adds the kind to those shown or takes it away; hiding them all shows them all -> the hidden kinds
function legendPick(hidden, all, k, add) {
  if (add) {
    const h = new Set(hidden);
    if (h.has(k)) h.delete(k); else h.add(k);
    return all.every(x => h.has(x)) ? new Set() : h;
  }
  const shown = all.filter(x => !hidden.has(x));
  return shown.length === 1 && shown[0] === k ? new Set() : new Set(all.filter(x => x !== k));
}
// CARD-15, RAD-11g: one line of a menu: a word, then its choices as small buttons (snooze for 1 h, 3 h, until tomorrow)
function menuRow(label, choices) {
  return el("div", {class: "cm-row"}, el("span", {class: "cm-row-l", text: label}),
    ...choices.filter(Boolean).map(([txt, go]) => el("button", {class: "cm-pick", text: txt, onclick: ev => { ev.stopPropagation(); closeChipMenu(true); go(); }})));
}
// a message with one action (CFG-26: Undo of a rule just made); it stays longer than a plain toast
function actToast(msg, label, act, ms = 8000) {
  const tt = $("toast");
  tt.replaceChildren(el("span", {text: msg + " "}), el("button", {class: "mini-btn", text: label, onclick: () => { tt.classList.remove("show"); act(); }}));
  tt.classList.remove("show"); void tt.offsetWidth; tt.classList.add("show");
  clearTimeout(toast.t); toast.t = setTimeout(() => tt.classList.remove("show"), ms);
}
function closeChipMenu(back) {  // back: the focus goes back to what opened it (Escape, a pick)
  if (!CHIP_MENU) return;
  const {menu, anchor, from} = CHIP_MENU;
  CHIP_MENU = null; menu.remove(); anchor.classList.remove("on");
  const n = back && from && (from.node.isConnected ? from.node : twinOf(from.mark));
  if (n) n.focus({preventScroll: true});
}
// #276, RAD-11h: the click that closes a menu only closes it: it does not reach what lies under it (a card would open
// its session, and a Codex card asks the browser to open another app)
function swallowClick() {
  const f = ev => { ev.stopPropagation(); ev.preventDefault(); off(); };
  const off = () => removeEventListener("click", f, true);
  addEventListener("click", f, true);
  setTimeout(off, 800);  // a press that ends in no click (a drag) leaves nothing behind
}
function wireChipMenu() {  // a chip's menu: closed by a press elsewhere, kept by the keys, taken along on scroll
  addEventListener("mousedown", ev => {
    if (CHIP_MENU && !CHIP_MENU.menu.contains(ev.target) && !CHIP_MENU.anchor.contains(ev.target)) {
      closeChipMenu();
      if (ev.button === 0) swallowClick();
    }
  });
  addEventListener("keydown", ev => {
    if (!CHIP_MENU) return;
    if (ev.key === "Escape") { ev.preventDefault(); ev.stopPropagation(); return closeChipMenu(true); }
    const m = CHIP_MENU.menu, all = [...m.querySelectorAll("button")], i = all.indexOf(document.activeElement);
    if (!m.contains(document.activeElement)) return;
    if (ev.key === "Tab") return closeChipMenu(true);  // and on from what opened it
    const to = {ArrowDown: (i + 1) % all.length, ArrowUp: (i - 1 + all.length) % all.length, Home: 0, End: all.length - 1}[ev.key];
    if (to === undefined || !all.length) return;
    ev.preventDefault(); all[to].focus();
  }, true);
  // RAD-11h: a scroll takes the menu along with its element, till that is out of sight; a scroll elsewhere leaves it alone
  addEventListener("scroll", ev => {
    if (!CHIP_MENU || CHIP_MENU.menu.contains(ev.target)) return;
    const a = CHIP_MENU.anchor, page = ev.target === document, at = a.classList.contains("at-pointer");
    if (!page && !ev.target.contains(at ? a.under : a)) return;
    if (at) return closeChipMenu();  // opened at the pointer: what was there is elsewhere now
    const r = a.getBoundingClientRect(), b = page ? {top: 0, bottom: innerHeight} : ev.target.getBoundingClientRect();
    if (r.bottom < b.top || r.top > b.bottom) closeChipMenu(); else placeChipMenu();
  }, {passive: true, capture: true});
}
// M-0j (#627 K): a build's state is "run", "ok" or "fail", one answer for the card, its tree, the pipeline and the
// map: a chain's record (finished, and SUCCESS or not) or the CI layer's word (queued, running, passed, failed, ...)
function buildState(g) {
  const s = (g && g.state) || "";
  if (s === "failed" || s === "canceled") return "fail";
  if (s === "passed") return "ok";
  return s !== "finished" ? "run" : g.status === "SUCCESS" ? "ok" : "fail";
}
// several builds: running while one runs, failed while one failed, else passed
const buildsState = gs => gs.some(g => buildState(g) === "run") ? "run" : gs.some(g => buildState(g) === "fail") ? "fail" : "ok";
const BUILD_LOOK = {run: ["run", "var(--busy)"], ok: ["ok", "var(--done)"], fail: ["x", "var(--me)"]};  // #529: an icon's name and color
const tcStyle = b => BUILD_LOOK[buildState(b)];
function tcCounts(g) {
  return buildState(g) === "run" ? `${g.members.filter(m => buildState(m) === "run").length}/${g.count} ${t("running")}`
       : g.failed ? `${g.failed}/${g.count} ${t("failed")}` : `${g.count} ${t("builds")}`;
}
// CARD-11: the objects M-1 gives a session (its pull requests on the board's list, its Jira questions, its mails) are
// nodes of its tree, not blocks of their own: one already a node gets what it carries (a mention becomes a root of
// its own), one that is not becomes a root; a question or mail that waits for the user, or a PR whose turn is the
// user's, is marked so the summary line shows it
// M-0e (#627 B, C): whether an object (a pull request, a mail, a list's or a feed's item) waits for me is the server's
// one answer (needs_me: the user's rule, else the board's rule for its kind); every view asks this, never its fields
const waitsForMe = o => !!(o && o.needs_me);
function carriedTree(s) {
  const tree = JSON.parse(JSON.stringify(s.tree || {roots: [], groups: {}}));
  tree.roots = tree.roots || []; tree.groups = tree.groups || {};
  const all = [], walk = ns => { for (const n of ns || []) { all.push(n); walk(n.children); } };
  walk(tree.roots); for (const g of Object.values(tree.groups)) walk(g);
  const find = (kind, ref) => all.find(n => n.kind === kind && n.ref === ref);
  const lift = n => { for (const g of Object.values(tree.groups)) { const i = g.indexOf(n); if (i >= 0) { g.splice(i, 1); n.role = "own"; tree.roots.push(n); } } };
  for (const pr of s.prs || []) {
    const n = find("pr", pr.url);
    if (n) { n.carried = pr; n.me = n.me || waitsForMe(pr); lift(n); }
    else tree.roots.push({kind: "pr", ref: pr.url, role: "own", label: prRef(pr), title: pr.title, me: waitsForMe(pr), carried: pr, children: []});
  }
  for (const [name, it] of s.waits || []) {
    const n = it.key && find("task", it.key), q = {name, it};  // a build has no key when its branch names none
    if (n) { n.question = q; n.me = n.me || waitsForMe(it); lift(n); } else tree.roots.push({kind: "task", ref: it.key || it.title, keyless: !it.key, url: it.url, role: "own", title: it.key ? it.title : "", me: waitsForMe(it), question: q, children: []});
  }
  for (const m of s.mails || []) tree.roots.push({kind: "mail", ref: "mail:" + m.id, role: "own", title: m.subject, me: waitsForMe(m), mail: m, children: []});
  return tree;
}
function renameBtn(id, cur, after) {
  return el("button", {class: "icon", title: t("name") + ": " + t("nameTip"), "aria-label": t("name"), onclick: ev => { ev.stopPropagation();
    askText(t("newName"), cur || "", n => n === cur ? null : api("/api/props", {sid: id, name: n}).then(() => { toast(t("renamed")); after && after(); }));
  }}, icon("pencil"));
}
// Minimal, safe markdown -> DOM (never innerHTML): headings, lists, code, tables, bold/italic, links
function mdInline(text) {
  const out = [], rx = /(`[^`\n]+`)|\*\*([^*\n]+?)\*\*|__([^_\n]+?)__|(?<![\w*])\*([^*\n]+?)\*(?!\w)|\[([^\]\n]+)\]\((https?:\/\/[^)\s]+)\)|(https?:\/\/[^\s<>()`]+[^\s<>()`.,;:!?'"])/g;
  let last = 0, m;
  while ((m = rx.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    if (m[1]) out.push(el("code", {text: m[1].slice(1, -1)}));
    else if (m[2] || m[3]) out.push(el("strong", {}, mdInline(m[2] || m[3])));
    else if (m[4]) out.push(el("em", {}, mdInline(m[4])));
    else if (m[5]) out.push(el("a", {href: m[6], target: "_blank", text: m[5]}));
    else if (m[7]) out.push(el("a", {href: m[7], target: "_blank", text: m[7].replace(/^https?:\/\//, "").slice(0, 60)}));
    last = rx.lastIndex;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}
// CARD-34: a list by its indents: an item indented more than the list's own opens a list inside the item before it
// (bullets under a numbered item stay bullets, and the numbers go on after them); a list keeps its first number; a
// blank line between items does not end it, nor does an indented line, which goes on the item's text
function mdList(lines, i) {
  const LIST = /^(\s*)([-*+]|(\d+)[.)])\s+(.*)$/, ind = l => l.replace(/\t/g, "    ").match(/^ */)[0].length;
  const first = lines[i].match(LIST), base = ind(lines[i]), ordered = !!first[3];
  const list = el(ordered ? "ol" : "ul");
  if (ordered && +first[3] !== 1) list.setAttribute("start", first[3]);
  while (i < lines.length) {
    const l = lines[i];
    if (!l.trim()) {  // a blank line: the list goes on only if what comes next belongs to it
      let j = i; while (j < lines.length && !lines[j].trim()) j++;
      if (j < lines.length && (ind(lines[j]) > base || (LIST.test(lines[j]) && ind(lines[j]) === base))) { i = j; continue; }
      break;
    }
    const m = l.match(LIST), at = ind(l);
    if (m && at > base && list.lastChild) { const [sub, next] = mdList(lines, i); list.lastChild.append(sub); i = next; continue; }
    if (m && at === base && !!m[3] === ordered) { list.append(el("li", {}, mdInline(m[4]))); i++; continue; }
    if (!m && at > base && list.lastChild) { list.lastChild.append(" ", ...mdInline(l.trim())); i++; continue; }
    break;  // less indented, another kind of list at this level, or a paragraph: the list ends
  }
  return [list, i];
}
function md(src) {
  const lines = src.replace(/\r/g, "").split("\n"), out = [];
  let i = 0;
  const isList = l => /^\s*([-*+]|\d+[.)])\s+/.test(l);
  while (i < lines.length) {
    const l = lines[i];
    if (/^\s*```/.test(l)) {
      const buf = []; i++;
      while (i < lines.length && !/^\s*```/.test(lines[i])) buf.push(lines[i++]);
      i++; out.push(el("pre", {}, el("code", {text: buf.join("\n")}))); continue;
    }
    if (!l.trim()) { i++; continue; }
    let h = l.match(/^(#{1,6})\s+(.*)/);
    if (h) { out.push(el("div", {class: "h"}, mdInline(h[2]))); i++; continue; }
    if (/^\s*\|/.test(l) && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1])) {
      const row = r => r.trim().replace(/^\||\|$/g, "").split("|").map(c => c.trim());
      const head = row(l); i += 2;
      const body = [];
      while (i < lines.length && /^\s*\|/.test(lines[i])) body.push(row(lines[i++]));
      out.push(el("div", {class: "tbl"}, el("table", {},
        el("tr", {}, head.map(c => el("th", {}, mdInline(c)))),
        body.map(r => el("tr", {}, r.map(c => el("td", {}, mdInline(c))))))));
      continue;
    }
    if (isList(l)) { const [list, next] = mdList(lines, i); out.push(list); i = next; continue; }
    if (/^\s*>/.test(l)) {
      const buf = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) buf.push(lines[i++].replace(/^\s*>\s?/, ""));
      out.push(el("blockquote", {}, md(buf.join("\n")))); continue;
    }
    if (/^\s*([-*_])\1{2,}\s*$/.test(l)) { out.push(el("hr")); i++; continue; }
    // a paragraph always takes its first line: a line no block above accepted ("| not a table", "  # text") would
    // otherwise never be consumed, and the loop would add empty paragraphs until the tab ran out of memory
    const p = el("p");
    while (i < lines.length && lines[i].trim() && (!p.childNodes.length || !/^\s*(```|#{1,6}\s|>|\|)/.test(lines[i]) && !isList(lines[i]))) {
      if (p.childNodes.length) p.append(el("br"));
      p.append(...mdInline(lines[i++]));
    }
    out.push(p);
  }
  return out;
}

// a menu by a button, on the page's body, one at a time: a click outside it, or on one of its buttons, closes it
function popMenu(btn, id, children) {
  document.querySelectorAll(".pop-menu").forEach(x => x.remove());
  const m = el("div", {id, class: "pk-menu pop-menu"}, ...children);
  const from = {node: btn, mark: markOf(btn)};
  document.body.append(m);
  const r = btn.getBoundingClientRect();
  m.style.right = Math.max(8, innerWidth - r.right) + "px";
  if (r.bottom + m.offsetHeight + 8 > innerHeight) m.style.bottom = (innerHeight - r.top + 2) + "px"; else m.style.top = (r.bottom + 2) + "px";
  m.addEventListener("click", e => { if (e.target.closest("button")) m.remove(); });
  m.addEventListener("keydown", e => {
    if (e.key !== "Escape") return;
    e.preventDefault(); e.stopPropagation(); m.remove();
    const n = from.node.isConnected ? from.node : twinOf(from.mark);
    if (n) n.focus({preventScroll: true}); });
  const first = m.querySelector("button");
  if (first) first.focus({preventScroll: true});
  setTimeout(() => document.addEventListener("click", function off(e) {
    if (m.contains(e.target)) return;
    document.removeEventListener("click", off, true);
    if (!m.isConnected) return;
    m.remove(); e.stopPropagation(); e.preventDefault();  // #276: the click outside only closes it
  }, true));
  return m;
}
// SPD-6: a timer for the other sources: in a background tab it runs five times slower; a tab that comes back runs
// what fell due while it was away
function every(fn, ms) {
  let last = Date.now();
  const tick = () => { const due = document.hidden ? ms * 5 : ms; if (Date.now() - last >= due) { last = Date.now(); fn(); } };
  setInterval(tick, Math.min(ms, 5000));
  addEventListener("visibilitychange", () => { if (!document.hidden) tick(); });
}
// #756: what this script does once at the page's start, called by main.js once every module has run
// G61 (#745): small models the views share: a source's name, a task's id, the other agent, an assignment's word
const srcName = s => t("src_" + s.name) === "src_" + s.name ? s.name : t("src_" + s.name);
const taskId = i => (i.src || "jira") + ":" + i.key;  // a Linear key can look like a Jira one
const otherAgent = a => ((CFG && CFG.agents_on) || ["claude"]).find(x => x !== (a || "claude")) || null;
const ASSIGN_WORD = {queued: "asgQueued", delivered: "rsHanded", sent: "asgSent", copying: "asgCopying", copied: "asgCopied", working: "asgWorking", cancelled: "asgCancelled", failed: "asgFailed", unsure: "asgUnsure"};
// ASG-8: done says how its turn ended: the session's mark of it, worded as the Board words a state
const ASSIGN_DONE = {"👉": "asgDoneMe", "⏳": "asgDoneProc", "👥": "asgDoneOthers"};
const assignWord = a => a.state === "done" ? (a.mark ? a.mark + " " : "") + t(ASSIGN_DONE[a.mark] || "asgDone") : t(ASSIGN_WORD[a.state]);
// G61 (#745): a pull request's, a mail's and a list row's words and marks, as every view shows them
function whoList(w) { return (w || []).join(", "); }
function prReason(r) {
  const k = "r_" + r.code;
  if (r.code === "threads") return t(k, r.n, whoList(r.who));
  if (r.code === "replied_ok") return t(k, whoList(r.who));  // PR-11
  if (r.code === "tasks") return t(k, r.n);
  if (r.code === "summary") return t(k, whoList(r.who), r.verdict);
  if (r.code === "merge_check") return r.text;  // the platform's own words
  if (r.code === "others_review") return (r.states || []).map(x => t("r_other_" + x.state, x.who)).join(", ");  // RAD-2: who else is on it
  if ((r.code === "ci_failed" || r.code === "ci_running") && r.who) return t(k + "_req", whoList(r.who));
  return t(k, whoList(r.who));
}
function prCatLabel(pr) { return pr.role === "reviewer" ? t("rcat_" + pr.category) : t("cat_" + pr.category); }
// a PR's state as a colored dot (my PRs): waits for me, not ready, checks, in review, ready to merge
const CAT_COLOR = {me: "var(--me)", incomplete: "var(--muted)", checks: "var(--busy)", review: "#d4a514", ready: "var(--done)"};
const catDot = pr => pr.role !== "reviewer" && CAT_COLOR[pr.category] ? el("span", {class: "cdot", style: "background:" + CAT_COLOR[pr.category]}) : null;
function mailWhen(m) { return ago(Date.now() / 1000 - tsSec(m.received)); }
const prD = pr => ({did: "pr:" + pr.key, dsig: String(pr.updated)});
const mD = m => ({did: "m:" + m.id, dsig: ""});
// a list's row as the Radar marks and dismisses it: its id, its version, and whose attention it is (the source's item)
const fD = (name, it) => ({did: "f:" + name + ":" + it.id, dsig: it.sig || "", attn: [it.kind, it.id, it.key + " " + it.title, name]});
function startUtil() { wireChipMenu(); }
export {startUtil, $, actToast, CAT_COLOR, whoList, ago, api, askText, assignWord, boardVersion, BUILD_LOOK, buildsState, buildState,
  carriedTree, catDot, CHIP_MENU, chipMenu, chipWrap, closeChipMenu, colorOf, COLORS, dotsBtn, el, every, fD, gi,
  holdFocus, icon, keepMenu, keyUrl, legendPick, link, mailWhen, mD, md, menuRow, nodeOf, otherAgent, placeChipMenu,
  popMenu, PR_ST, prCatLabel, prD, prLabel, prName, prReason, prRef, recapFresh, renameBtn, sesKey, sesName,
  sesParts, sesTitle, sinceOf, srcName, taskId, tcCounts, tcLabel, tcStyle, toast, tsSec, waitsForMe, xBtn};
