// G58 (#735): the browser tests' way into the page's modules. A module's names are its own: a test's `api = fake` or
// `LAST = …` would only make a global the page never reads. So the tests (never the board) take each script of the
// page as Chrome asks for it and append to it, in its own scope, a global getter and setter for each of its top-level
// names: what a test sets there is what the module and every module importing it see. A state module's API goes on
// globalThis under its name (state/radar.js: Radar). One load of the page without this, first, shows that the page
// itself runs.
import {readFileSync} from "node:fs";
import {createRequire} from "node:module";
import {dirname, join} from "node:path";
import {fileURLToPath} from "node:url";

const require = createRequire(import.meta.url);
const {topNames} = require("./jstok.js");
const STATIC = join(dirname(fileURLToPath(import.meta.url)), "..", "static");

export const SEAM_PATTERNS = [{urlPattern: "*/js/*.js", requestStage: "Request"}];

// the script at /js/<rel> with the seam appended
export function seamSource(rel) {
  const src = readFileSync(join(STATIC, "js", rel), "utf8");
  const state = rel.match(/^state\/(\w+)\.js$/);
  const add = state ? [`globalThis.${state[1][0].toUpperCase() + state[1].slice(1)} = api;`]
    : [...topNames(src)].map(n => `try { Object.defineProperty(globalThis, ${JSON.stringify(n)}, {configurable: true, get: () => ${n}, set: v => { ${n} = v; }}); } catch (_) {}`);
  return src + "\n// the tests' seam (tests/page_seam.mjs)\n" + add.join("\n") + "\n";
}

// a Fetch.requestPaused event's answer: [method, params] to send back
export function seamAnswer(p) {
  const m = new URL(p.request.url).pathname.match(/^\/js\/([\w./-]+\.js)$/);
  if (!m || m[1].includes("..")) return ["Fetch.continueRequest", {requestId: p.requestId}];
  return ["Fetch.fulfillRequest", {requestId: p.requestId, responseCode: 200, body: Buffer.from(seamSource(m[1])).toString("base64"),
    responseHeaders: [{name: "Content-Type", value: "text/javascript; charset=utf-8"}, {name: "Cache-Control", value: "no-store"}]}];
}
