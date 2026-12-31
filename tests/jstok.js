// ARCH-10, G58 (#735): a small tokenizer for the page's scripts, without a parser to install: it knows strings,
// template literals (their ${…} read as code, nested), comments and regular expressions, and gives the code's
// identifiers with what comes before and after them. check_page uses it to find the names a script uses of another
// (what it must import) and its top-level statements.
"use strict";

const ID0 = /[A-Za-z_$\u00c0-\uffff]/, IDN = /[\w$\u00c0-\uffff]/;
// after one of these, a "/" starts a regular expression; after anything else (a name, a number, ")" or "]"), division
const REGEX_AFTER = new Set(["(", ",", "=", ":", "[", "!", "&", "|", "?", "{", "}", ";", "+", "-", "*", "%", "<", ">", "~", "^",
  "=>", "return", "typeof", "case", "do", "else", "in", "of", "new", "delete", "void", "throw", "yield", "await", "&&", "||", "??"]);

// -> [{t: "id"|"str"|"num"|"punct"|"tpl"|"re", v, i (offset), line}]; a template literal's parts are "tpl" tokens and
// its ${…} are tokens of their own, in order
function tokens(src) {
  const out = [];
  let i = 0, line = 1;
  const stack = [];  // "{" for a block, "${" for a template's code: a "}" closes the last
  const prev = () => { for (let k = out.length - 1; k >= 0; k--) if (out[k].t !== "tpl") return out[k]; return null; };
  const push = (t, v, at) => out.push({t, v, i: at, line});
  const template = () => {  // at a "`" or right after a "}" that closes a ${…}: read to the next ${ or the closing `
    const at = i;
    while (i < src.length) {
      const c = src[i];
      if (c === "\\") { i += 2; continue; }
      if (c === "`") { i++; push("tpl", src.slice(at, i), at); return; }
      if (c === "$" && src[i + 1] === "{") { i += 2; push("tpl", src.slice(at, i), at); stack.push("${"); return; }
      if (c === "\n") line++;
      i++;
    }
    throw new Error("unterminated template literal at line " + line);
  };
  while (i < src.length) {
    const c = src[i];
    if (c === "\n") { line++; i++; continue; }
    if (/\s/.test(c)) { i++; continue; }
    if (c === "/" && src[i + 1] === "/") { while (i < src.length && src[i] !== "\n") i++; continue; }
    if (c === "/" && src[i + 1] === "*") { const e = src.indexOf("*/", i + 2); if (e < 0) throw new Error("unterminated comment at line " + line);
      line += (src.slice(i, e).match(/\n/g) || []).length; i = e + 2; continue; }
    if (c === "'" || c === '"') {
      const at = i++;
      while (i < src.length && src[i] !== c) { if (src[i] === "\\") i++; if (src[i] === "\n") throw new Error("unterminated string at line " + line); i++; }
      i++; push("str", src.slice(at, i), at); continue;
    }
    if (c === "`") { i++; template(); continue; }
    if (ID0.test(c)) { const at = i; while (i < src.length && IDN.test(src[i])) i++; push("id", src.slice(at, i), at); continue; }
    if (/[0-9]/.test(c) || (c === "." && /[0-9]/.test(src[i + 1]))) { const at = i; while (i < src.length && /[\w.]/.test(src[i])) i++; push("num", src.slice(at, i), at); continue; }
    if (c === "/") {
      const p = prev();
      if (!p || (p.t === "punct" && REGEX_AFTER.has(p.v)) || (p.t === "id" && REGEX_AFTER.has(p.v))) {
        const at = i++;
        let cls = false;
        while (i < src.length) {
          const d = src[i];
          if (d === "\\") { i += 2; continue; }
          if (d === "\n") throw new Error("unterminated regular expression at line " + line);
          if (d === "[") cls = true; else if (d === "]") cls = false; else if (d === "/" && !cls) break;
          i++;
        }
        i++;
        while (i < src.length && /[a-z]/.test(src[i])) i++;
        push("re", src.slice(at, i), at); continue;
      }
    }
    if (c === "{") { stack.push("{"); push("punct", c, i++); continue; }
    if (c === "}") {
      const top = stack.pop();
      if (top === "${") { i++; template(); continue; }
      push("punct", c, i++); continue;
    }
    const three = src.slice(i, i + 3), two = src.slice(i, i + 2);
    const op = ["===", "!==", "...", "**=", "<<=", ">>=", "&&=", "||=", "??="].includes(three) ? three
      : ["=>", "==", "!=", "<=", ">=", "&&", "||", "??", "?.", "++", "--", "+=", "-=", "*=", "/=", "%=", "**", "<<", ">>"].includes(two) ? two : c;
    push("punct", op, i); i += op.length;
  }
  if (stack.length) throw new Error("unbalanced braces: " + stack.join(""));
  return out;
}

// the names a script uses that are not a property (after "." or "?."), an object's key ({key: …}) or a label: what it
// may need of another script
function usedNames(src) {
  const ts = tokens(src), out = new Set();
  for (let k = 0; k < ts.length; k++) {
    const x = ts[k];
    if (x.t !== "id") continue;
    const p = ts[k - 1], n = ts[k + 1];
    if (p && p.t === "punct" && (p.v === "." || p.v === "?.")) continue;
    if (n && n.t === "punct" && n.v === ":" && p && p.t === "punct" && (p.v === "{" || p.v === ",") && !isTernary(ts, k)) continue;
    out.add(x.v);
  }
  return out;
}
// whether the ":" after ts[k] closes a "? …" (a ternary), not an object's key
function isTernary(ts, k) {
  let depth = 0;
  for (let j = k - 1; j >= 0; j--) {
    const v = ts[j].t === "punct" ? ts[j].v : null;
    if (v === ")" || v === "]" || v === "}") depth++;
    else if (v === "(" || v === "[" || v === "{") { if (!depth) return false; depth--; }
    else if (v === "?" && !depth) return true;
  }
  return false;
}

// the names a script declares at its top level (functions, classes, const/let/var, a destructured const's names)
function topNames(src) {
  const ts = tokens(src), out = new Set();
  let depth = 0;
  for (let k = 0; k < ts.length; k++) {
    const x = ts[k];
    if (x.t === "punct" && (x.v === "{" || x.v === "(" || x.v === "[")) depth++;
    else if (x.t === "punct" && (x.v === "}" || x.v === ")" || x.v === "]")) depth--;
    if (depth || x.t !== "id") continue;
    if (x.v === "function" || x.v === "class") { const n = ts[k + 1].v === "*" ? ts[k + 2] : ts[k + 1]; if (n.t === "id") out.add(n.v); }
    if (x.v === "const" || x.v === "let" || x.v === "var") {
      // a, b = 1, {c, d: e} = …: the names declared, up to the statement's end
      let d = 0;
      for (let j = k + 1; j < ts.length; j++) {
        const y = ts[j];
        if (y.t === "punct" && "{([".includes(y.v)) d++;
        else if (y.t === "punct" && "})]".includes(y.v)) d--;
        if (d < 0 || (!d && y.t === "punct" && y.v === ";")) break;
        if (y.t === "id" && (ts[j - 1].v === "const" || ts[j - 1].v === "let" || ts[j - 1].v === "var" || (!d && ts[j - 1].v === ",") || (d === 1 && (ts[j - 1].v === "{" || ts[j - 1].v === ",") && ts[j + 1].v !== ":") || (d === 1 && ts[j - 1].v === ":")))
          if (ts[j + 1].v === "=" || ts[j + 1].v === "," || ts[j + 1].v === ";" || ts[j + 1].v === "}" || ts[j + 1].v === "]") out.add(y.v);
        if (!d && y.t === "punct" && y.v === "=") {  // skip the value to the next top "," or ";"
          let e = 0;
          for (j++; j < ts.length; j++) {
            const z = ts[j];
            if (z.t === "punct" && "{([".includes(z.v)) e++;
            else if (z.t === "punct" && "})]".includes(z.v)) { if (!e) { j--; break; } e--; }
            else if (!e && z.t === "punct" && (z.v === "," || z.v === ";")) { j--; break; }
            else if (!e && z.line !== ts[j - 1].line && z.t === "id" && /^(const|let|var|function|class|async|if|for|try|while|addEventListener|document|window)$/.test(z.v)) { j--; break; }
          }
        }
      }
    }
  }
  return out;
}

// G58: the names a script reads at its top level while it is evaluated (not inside a function's body, an arrow's or a
// method's): [line, name] for each of `names` used so. A page module may use another module's names only later (in
// its functions, or in its init), since modules that import each other run in an order of their own.
function eagerRefs(src, names) {
  const ts = tokens(src), out = [];
  const closer = {"(": ")", "[": "]", "{": "}"};
  // the index of the token that closes the bracket at k
  const close = k => { let d = 0; for (let j = k; j < ts.length; j++) { const v = ts[j].t === "punct" ? ts[j].v : null;
    if (v === "(" || v === "[" || v === "{") d++; else if (v === ")" || v === "]" || v === "}") { d--; if (!d) return j; } } return ts.length - 1; };
  const isFnBody = k => {  // ts[k] is "{": a function's body?
    const p = ts[k - 1];
    if (!p) return false;
    if (p.t === "punct" && p.v === "=>") return true;
    if (p.t === "punct" && p.v === ")") {  // ( … ) { : a function's, a method's, or if/for/while/switch/catch's
      let d = 0, j = k - 1;
      for (; j >= 0; j--) { const v = ts[j].t === "punct" ? ts[j].v : null; if (v === ")") d++; else if (v === "(") { d--; if (!d) break; } }
      const b = ts[j - 1];
      if (!b) return false;
      if (b.t === "id" && /^(if|for|while|switch|catch|with)$/.test(b.v)) return false;
      return true;  // function name(…) {, function (…) {, a method name(…) {
    }
    return false;
  };
  const now = new Set();  // the bodies of functions called where they are written ((function () { … })()): read at once
  for (let k = 0; k < ts.length; k++) {
    if (!(ts[k].t === "punct" && ts[k].v === "(")) continue;
    const j = close(k);
    if (!(ts[j + 1] && ts[j + 1].t === "punct" && ts[j + 1].v === "(")) continue;
    let d = 0;
    for (let m = k + 1; m < j; m++) {
      const v = ts[m].t === "punct" ? ts[m].v : null;
      if (v === "{" && !d && isFnBody(m)) now.add(m);
      if (v === "(" || v === "[" || v === "{") d++; else if (v === ")" || v === "]" || v === "}") d--;
    }
  }
  for (let k = 0; k < ts.length; k++) {
    const x = ts[k];
    if (x.t === "punct" && x.v === "{" && isFnBody(k) && !now.has(k)) { k = close(k); continue; }
    if (x.t === "punct" && x.v === "(") {  // a function's parameters (their defaults run at the call): skipped with its body
      const j = close(k), after = ts[j + 1];
      if (after && after.t === "punct" && after.v === "=>") { k = j; continue; }
      if (after && after.t === "punct" && after.v === "{" && isFnBody(j + 1) && !now.has(j + 1)) { k = close(j + 1); continue; }
    }
    if (x.t === "punct" && x.v === "=>" && !(ts[k + 1].t === "punct" && ts[k + 1].v === "{")) {  // a concise body: to its end
      let d = 0;
      for (k++; k < ts.length; k++) {
        const v = ts[k].t === "punct" ? ts[k].v : null;
        if (v === "(" || v === "[" || v === "{") d++;
        else if (v === ")" || v === "]" || v === "}") { if (!d) { k--; break; } d--; }
        else if (!d && (v === "," || v === ";")) { k--; break; }
        else if (!d && ts[k].line !== ts[k - 1].line && ts[k].t === "id" && /^(const|let|var|function|class)$/.test(ts[k].v)) { k--; break; }
      }
      continue;
    }
    if (x.t === "id" && names.has(x.v)) {
      const p = ts[k - 1], n = ts[k + 1];
      if (p && p.t === "id" && /^(function|class|const|let|var)$/.test(p.v)) continue;  // the name declared, not used
      if (p && p.t === "punct" && p.v === "*" && ts[k - 2] && ts[k - 2].v === "function") continue;
      if (p && p.t === "punct" && (p.v === "." || p.v === "?.")) continue;
      if (n && n.t === "punct" && n.v === ":" && p && p.t === "punct" && (p.v === "{" || p.v === ",") && !isTernary(ts, k)) continue;
      out.push([x.line, x.v]);
    }
  }
  return out;
}

// every name a script declares anywhere (in a function too): const/let/var (each name of a list), functions, and the
// parameters of functions and arrows; coarse, so a check that looks for another script's variable skips a name the
// script has of its own
function declaredNames(src) {
  const ts = tokens(src), out = new Set();
  const isPunct = (x, v) => x && x.t === "punct" && x.v === v;
  for (let k = 0; k < ts.length; k++) {
    const x = ts[k];
    if (x.t === "id" && (x.v === "function" || x.v === "class") && ts[k + 1] && ts[k + 1].t === "id") out.add(ts[k + 1].v);
    if (x.t === "id" && /^(const|let|var)$/.test(x.v)) {
      let d = 0;
      for (let j = k + 1; j < ts.length; j++) {
        const y = ts[j];
        if (y.t === "punct" && "{([".includes(y.v)) d++;
        else if (y.t === "punct" && "})]".includes(y.v)) { if (!d) break; d--; }
        else if (!d && (isPunct(y, ";"))) break;
        else if (!d && j > k + 1 && y.line !== ts[j - 1].line && y.t === "id" && /^(const|let|var|function|class|if|for|return)$/.test(y.v)) break;
        if (y.t === "id" && (j === k + 1 || isPunct(ts[j - 1], ",") || isPunct(ts[j - 1], "{") || isPunct(ts[j - 1], "[")) && !isPunct(ts[j + 1], ":")) out.add(y.v);
      }
    }
    if (isPunct(x, "(")) {  // parameters: ( a, b = 1, {c} ) followed by => or a function's body
      let d = 0, j = k;
      for (; j < ts.length; j++) { const v = ts[j].t === "punct" ? ts[j].v : null; if (v === "(" || v === "[" || v === "{") d++; else if (v === ")" || v === "]" || v === "}") { d--; if (!d) break; } }
      const after = ts[j + 1];
      if (after && (isPunct(after, "=>") || (isPunct(after, "{") && ts[k - 1] && !(ts[k - 1].t === "id" && /^(if|for|while|switch|catch|with)$/.test(ts[k - 1].v)))))
        for (let m = k + 1; m < j; m++) if (ts[m].t === "id" && (isPunct(ts[m - 1], "(") || isPunct(ts[m - 1], ",") || isPunct(ts[m - 1], "{") || isPunct(ts[m - 1], "[") || isPunct(ts[m - 1], "...")) && !isPunct(ts[m + 1], ":")) out.add(ts[m].v);
    }
    if (x.t === "id" && isPunct(ts[k + 1], "=>")) out.add(x.v);  // ev => …
  }
  return out;
}

module.exports = {tokens, usedNames, topNames, eagerRefs, declaredNames};
