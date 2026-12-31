// ARCH-13, ARCH-17, G58 (#735): a small tokenizer for the page's scripts, without a parser to install: it knows strings,
// template literals (their ${…} read as code, nested), comments and regular expressions, and gives the code's
// identifiers with what comes before and after them. check_page uses it to find the names a script uses of another
// (what it must import: refs), what it declares (topNames) and what runs at its load (eagerRefs).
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
  // #760: a callback an array method calls at once (list.forEach(x => …), .map, .filter, …): its body runs now too
  const nowParen = new Set(), nowArrow = new Set(), SYNC = /^(forEach|map|filter|some|every|find|findIndex|findLast|flatMap|reduce|reduceRight|sort)$/;
  for (let k = 1; k < ts.length - 1; k++) {
    if (!(ts[k].t === "id" && SYNC.test(ts[k].v) && ts[k - 1].t === "punct" && (ts[k - 1].v === "." || ts[k - 1].v === "?.") && ts[k + 1].t === "punct" && ts[k + 1].v === "(")) continue;
    const j = close(k + 1);
    for (let m = k + 2, d = 0; m < j; m++) {
      const v = ts[m].t === "punct" ? ts[m].v : null;
      if (!d) {  // an argument that is a function: (a, b) => …, a => …, function (…) { … }
        let arrow = -1;
        if (v === "(" && ts[close(m) + 1] && ts[close(m) + 1].v === "=>") { nowParen.add(m); arrow = close(m) + 1; }
        else if (ts[m].t === "id" && ts[m + 1] && ts[m + 1].v === "=>") arrow = m + 1;
        else if (ts[m].t === "id" && ts[m].v === "function") { const q = ts.findIndex((y, i) => i > m && y.v === "("); nowParen.add(q); if (ts[close(q) + 1] && ts[close(q) + 1].v === "{") now.add(close(q) + 1); }
        if (arrow >= 0) { nowArrow.add(arrow); if (ts[arrow + 1] && ts[arrow + 1].v === "{") now.add(arrow + 1); }
      }
      if (v === "(" || v === "[" || v === "{") d++; else if (v === ")" || v === "]" || v === "}") d--;
    }
  }
  for (let k = 0; k < ts.length; k++) {
    const x = ts[k];
    if (x.t === "punct" && x.v === "{" && isFnBody(k) && !now.has(k)) { k = close(k); continue; }
    if (x.t === "punct" && x.v === "(" && !nowParen.has(k)) {  // a function's parameters (their defaults run at the call): skipped with its body
      const j = close(k), after = ts[j + 1];
      if (after && after.t === "punct" && after.v === "=>") { k = j; continue; }
      if (after && after.t === "punct" && after.v === "{" && isFnBody(j + 1) && !now.has(j + 1)) { k = close(j + 1); continue; }
    }
    if (x.t === "punct" && x.v === "=>" && !nowArrow.has(k) && !(ts[k + 1].t === "punct" && ts[k + 1].v === "{")) {  // a concise body: to its end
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
      if (n && n.t === "punct" && n.v === ":" && p && p.t === "punct" && (p.v === "{" || p.v === ",")) continue;
      out.push([x.line, x.v]);
    }
  }
  return out;
}

// G58: the names a script uses and what each one is: a local of some function or block, one of the script's own
// top-level names, or free (another script's, or the browser's). Scopes are blocks and functions; a declaration counts
// in its whole block (hoisting, roughly). -> [{name, line, where: "local" | "top" | "free", assign}]
function refs(src) {
  const ts = tokens(src);
  const P = (x, v) => x && x.t === "punct" && x.v === v;
  const close = k => { let d = 0; for (let j = k; j < ts.length; j++) { const v = ts[j].t === "punct" ? ts[j].v : null;
    if (v === "(" || v === "[" || v === "{") d++; else if (v === ")" || v === "]" || v === "}") { d--; if (!d) return j; } } return ts.length - 1; };
  const exprEnd = k => {  // the end of an expression starting at k (a concise arrow's body)
    let d = 0, j = k;
    for (; j < ts.length; j++) {
      const v = ts[j].t === "punct" ? ts[j].v : null;
      if (v === "(" || v === "[" || v === "{") d++;
      else if (v === ")" || v === "]" || v === "}") { if (!d) return j - 1; d--; }
      else if (!d && (v === "," || v === ";")) return j - 1;
      else if (!d && j > k && ts[j].line !== ts[j - 1].line && ts[j].t === "id" && /^(const|let|var|function|class|if|for|return|while|try)$/.test(ts[j].v)) return j - 1;
    }
    return j - 1;
  };
  const stmtEnd = j => {  // the last token of the statement starting at j (a loop's body without braces)
    const x = ts[j], id = v => x && x.t === "id" && x.v === v;
    if (P(x, "{")) return close(j);
    if (id("if")) { const e = stmtEnd(close(j + 1) + 1); return ts[e + 1] && ts[e + 1].t === "id" && ts[e + 1].v === "else" ? stmtEnd(e + 2) : e; }
    if (id("for") || id("while")) return stmtEnd(close(j + 1) + 1);
    let d = 0;
    for (let m = j; m < ts.length; m++) {
      const v = ts[m].t === "punct" ? ts[m].v : null;
      if (v === "(" || v === "[" || v === "{") d++;
      else if (v === ")" || v === "]" || v === "}") { if (!d) return m - 1; d--; }
      else if (!d && v === ";") return m;
      else if (!d && m > j && ts[m].line !== ts[m - 1].line && ts[m].t === "id" && /^(const|let|var|function|class|if|for|return|while|try|else)$/.test(ts[m].v)) return m - 1;
    }
    return ts.length - 1;
  };
  const KEYWORD = /^(if|for|while|switch|catch|with|function|return|typeof|new|delete|void|in|of|instanceof|await|yield|async|do|else|try|finally|throw|case|default|break|continue|this|null|true|false|undefined|const|let|var|class|extends|super|import|export|from|as|get|set|static)$/;
  const isFnBrace = k => {  // ts[k] is "{": a function's or method's body
    const p = ts[k - 1];
    if (P(p, "=>")) return true;
    if (!P(p, ")")) return false;
    let d = 0, j = k - 1;
    for (; j >= 0; j--) { const v = ts[j].t === "punct" ? ts[j].v : null; if (v === ")") d++; else if (v === "(") { d--; if (!d) break; } }
    const b = ts[j - 1];
    return !(b && b.t === "id" && /^(if|for|while|switch|catch|with)$/.test(b.v));
  };
  const top = {parent: null, decl: new Set()}, scopeAt = new Array(ts.length);
  const binding = new Set();  // token indexes that declare a name
  const pending = new Map();  // index of a "{" -> the scope made for it beforehand (a function's parameters, a catch's)
  const popAt = new Map();    // index -> scopes to leave after it
  const stack = [top], ranges = [];
  const cur = () => stack[stack.length - 1];
  const leaveAfter = (j, sc) => { if (!popAt.has(j)) popAt.set(j, []); popAt.get(j).push(sc); };
  // the names a pattern from k to e binds: a, {a, b: c, ...d, [key]: f}, [a, , b = g(h)]. A default's value and a
  // computed key are code (uses), never names. Into scope sc as declarations; with no sc, the indexes are returned (the
  // targets of a destructuring assignment)
  const pattern = (k, e, sc) => {
    const hit = [];
    for (let m = k; m <= e; m++) {
      const x = ts[m], p = ts[m - 1];
      if (m > k && P(x, "=")) {  // a default: its value runs to the next "," or bracket at its depth
        let d = 0;
        for (m++; m <= e; m++) {
          const v = ts[m].t === "punct" ? ts[m].v : null;
          if (v === "(" || v === "[" || v === "{") d++;
          else if (v === ")" || v === "]" || v === "}") { if (!d) break; d--; }
          else if (!d && v === ",") break;
        }
        m--; continue;
      }
      if (P(x, "[") && (P(p, "{") || P(p, ",")) && P(ts[close(m) + 1], ":")) { m = close(m); continue; }  // {[key]: name}
      if (x.t !== "id" || KEYWORD.test(x.v)) continue;
      const n = ts[m + 1];
      if (P(n, ":") && !P(p, "?")) continue;           // a key: {key: name}
      if (m === k || P(p, "{") || P(p, ",") || P(p, "[") || P(p, "(") || P(p, "...") || P(p, ":")) {
        if (sc) { sc.decl.add(x.v); binding.add(m); } else hit.push(m);
      }
    }
    return hit;
  };
  // a parameter list ( … ) at k..j: a new scope with its names
  const params = (k, j) => {
    const sc = {parent: cur(), decl: new Set()};
    let d = 0, start = k + 1;
    for (let m = k + 1; m <= j; m++) {  // each parameter: its pattern up to "=" (its default is a use)
      const v = ts[m].t === "punct" ? ts[m].v : null;
      if (v === "(" || v === "[" || v === "{") d++;
      if (v === ")" || v === "]" || v === "}") d--;
      if ((d === 0 && v === ",") || m === j) {
        let e = m - 1, dd = 0;
        for (let q = start; q < m; q++) { const w = ts[q].t === "punct" ? ts[q].v : null; if (w === "(" || w === "[" || w === "{") dd++; if (w === ")" || w === "]" || w === "}") dd--; if (!dd && w === "=") { e = q - 1; break; } }
        pattern(start, e, sc);
        start = m + 1;
      }
    }
    return sc;
  };
  for (let k = 0; k < ts.length; k++) {
    const x = ts[k];
    scopeAt[k] = cur();
    if (P(x, "{")) {
      const sc = pending.get(k) || {parent: cur(), decl: new Set()};
      if (sc.parent !== cur() && !pending.has(k)) sc.parent = cur();
      stack.push(sc); leaveAfter(close(k), sc);
    } else if (P(x, "(")) {
      const j = close(k), after = ts[j + 1];
      if (P(after, "=>") || (P(after, "{") && isFnBrace(j + 1))) {
        const sc = params(k, j);
        ranges.push([k, j, sc]);  // a default may use an earlier parameter: f(s, id = s.id)
        if (P(after, "{")) pending.set(j + 1, sc);
        else if (P(ts[j + 2], "{")) pending.set(j + 2, sc);
        else { stack.push(sc); leaveAfter(exprEnd(j + 2), sc); }
      } else if (ts[k - 1] && ts[k - 1].t === "id" && ts[k - 1].v === "catch") {
        const sc = {parent: cur(), decl: new Set()}; pattern(k + 1, j - 1, sc); if (P(after, "{")) pending.set(j + 1, sc);
      } else if (ts[k - 1] && ts[k - 1].t === "id" && ts[k - 1].v === "for") {
        const sc = {parent: cur(), decl: new Set()};
        stack.push(sc);
        const body = ts[j + 1];
        leaveAfter(P(body, "{") ? close(j + 1) : stmtEnd(j + 1), sc);
      }
    } else if (x.t === "id" && P(ts[k + 1], "=>") && !P(ts[k - 1], ".")) {  // a => …
      const sc = {parent: cur(), decl: new Set([x.v])}; binding.add(k);
      if (P(ts[k + 2], "{")) pending.set(k + 2, sc);
      else { stack.push(sc); scopeAt[k] = sc; leaveAfter(exprEnd(k + 2), sc); }
    } else if (x.t === "id" && (x.v === "function" || x.v === "class")) {
      let n = ts[k + 1]; if (P(n, "*")) n = ts[k + 2];
      if (n && n.t === "id" && !KEYWORD.test(n.v)) { cur().decl.add(n.v); binding.add(ts.indexOf(n, k)); }
    } else if (x.t === "id" && x.v === "import" && stack.length === 1) {  // import X from …; import {a, b as c} from …
      for (let m = k + 1; m < ts.length && !(ts[m].t === "id" && ts[m].v === "from"); m++)
        if (ts[m].t === "id" && !KEYWORD.test(ts[m].v)) { binding.add(m); if (!(ts[m + 1] && ts[m + 1].t === "id" && ts[m + 1].v === "as")) top.decl.add(ts[m].v); }
    } else if (x.t === "id" && /^(const|let|var)$/.test(x.v)) {
      // each declarator: its pattern, then its value (uses), to the next "," at this depth
      let m = k + 1;
      while (m < ts.length) {
        const e = P(ts[m], "{") || P(ts[m], "[") ? close(m) : m;
        pattern(m, e, cur());
        m = e + 1;
        if (P(ts[m], "=")) {
          let d = 0;
          for (m++; m < ts.length; m++) {
            const v = ts[m].t === "punct" ? ts[m].v : null;
            if (v === "(" || v === "[" || v === "{") d++;
            else if (v === ")" || v === "]" || v === "}") { if (!d) break; d--; }
            else if (!d && (v === "," || v === ";")) break;
            else if (!d && ts[m].line !== ts[m - 1].line && ts[m].t === "id" && /^(const|let|var|function|class|if|for|return|while|try)$/.test(ts[m].v)) break;
          }
        }
        if (P(ts[m], ",")) { m++; continue; }
        break;
      }
    }
    for (const sc of popAt.get(k) || []) { const i = stack.lastIndexOf(sc); if (i > 0) stack.splice(i, 1); }
  }
  for (const [k, j, sc] of ranges) for (let m = k; m <= j; m++) if (scopeAt[m] === sc.parent) scopeAt[m] = sc;
  // a destructuring assignment, ({a, b: c} = o) or [a, b] = arr: its targets are written
  const written = new Set();
  for (let k = 0; k < ts.length; k++) {
    const x = ts[k], p = ts[k - 1];
    if (!(P(x, "{") || (P(x, "[") && !(p && (p.t === "id" || p.t === "str" || P(p, ")") || P(p, "]")))))) continue;
    const j = close(k);
    if (!P(ts[j + 1], "=") || P(ts[j + 2], ">")) continue;
    if (P(x, "{") && !(P(p, "(") || P(p, ",") || P(p, "=") || P(p, "["))) continue;  // a block, not an object
    for (const m of pattern(k + 1, j - 1)) if (!binding.has(m)) written.add(m);
  }
  // and a loop's own target with no declaration: for (x of …), for ({a, b} of …), for ([a] in …) (#760)
  const ofIn = x => x && x.t === "id" && (x.v === "of" || x.v === "in");
  for (let k = 0; k < ts.length - 2; k++) {
    if (!(ts[k].t === "id" && ts[k].v === "for" && P(ts[k + 1], "("))) continue;
    const x = ts[k + 2];
    if (x.t === "id" && !KEYWORD.test(x.v) && ofIn(ts[k + 3])) written.add(k + 2);
    else if ((P(x, "{") || P(x, "[")) && ofIn(ts[close(k + 2) + 1]))
      for (const m of pattern(k + 3, close(k + 2) - 1)) if (!binding.has(m)) written.add(m);
  }
  const out = [];
  for (let k = 0; k < ts.length; k++) {
    const x = ts[k];
    if (x.t !== "id" || binding.has(k) || KEYWORD.test(x.v)) continue;
    const p = ts[k - 1], n = ts[k + 1];
    if (P(p, ".") || P(p, "?.")) continue;
    if (P(n, ":") && (P(p, "{") || P(p, ","))) continue;   // an object's key
    if (P(n, "(") && (P(p, "{") || P(p, ",") || P(p, "}") || P(p, ";") || (p && p.t === "id" && /^(get|set|static|async)$/.test(p.v)))) {  // a method: name(…) {
      const j = close(k + 1); if (P(ts[j + 1], "{") && isFnBrace(j + 1)) continue;
    }
    let sc = scopeAt[k], where = "free";
    for (; sc; sc = sc.parent) if (sc.decl.has(x.v)) { where = sc === top ? "top" : "local"; break; }
    const assign = (P(n, "=") || /^(\+=|-=|\*=|\/=|%=|\*\*=|<<=|>>=|&&=|\|\|=|\?\?=|\+\+|--)$/.test(n && n.t === "punct" ? n.v : "")) || P(p, "++") || P(p, "--");
    out.push({name: x.v, line: x.line, where, assign: (!!assign && !(P(n, "=") && P(ts[k + 2], ">"))) || written.has(k)});
  }
  return out;
}

module.exports = {tokens, topNames, eagerRefs, refs};
