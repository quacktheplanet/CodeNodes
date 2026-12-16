/* The shape language in the browser: the same text, the same mesh, at any slider value.
 *
 * A line-for-line port of codeshapes (expr.py, language.py, solids.py), so a page
 * can re-evaluate a shape as a slider moves instead of switching between baked copies.
 * tests/test_browser.py builds the same shapes with both and compares every vertex.
 *
 *   const shape = CodeShapes.parse(source);
 *   const parts = shape.buildParts({ height: 0.4 });   // [{name, mode, solid}]
 *   const solid = shape.build({ height: 0.4 });        // every part joined
 *   // solid.verts: Float64Array xyz (Z up), solid.quads / solid.tris: Int32Array,
 *   // solid.ngons: [Int32Array] (flat ends); CodeShapes.triangulate(verts, poly) fills one
 *
 * Like the Python, it never runs code: expressions are parsed by hand and only numbers,
 * the names in scope and the functions below can appear. Booleans are done by Manifold
 * (see codeshapes/page.py), and so are bevels: combine(parts, wasm, shape.finishBevels(values)).
 */
(function (root) {
"use strict";

class ExprError extends Error {}
class ShapeError extends ExprError {}

// ---- expressions --------------------------------------------------------------------------
// Values are numbers or Float64Arrays (a whole curve at once); booleans are 1 and 0.

const isArr = (v) => v instanceof Float64Array;
function map1(a, f) {
  if (a instanceof Point) throw new ExprError(POINT_MATHS);
  if (!isArr(a)) return f(a);
  const out = new Float64Array(a.length);
  for (let i = 0; i < a.length; i++) out[i] = f(a[i]);
  return out;
}
function mapN(args, f) {
  let n = -1;
  for (const a of args) if (a instanceof Point) throw new ExprError(POINT_MATHS);
  for (const a of args) if (isArr(a)) {
    if (n >= 0 && a.length !== n) throw new ExprError(`values of different lengths (${n} and ${a.length})`);
    n = a.length;
  }
  if (n < 0) return f(...args);
  const out = new Float64Array(n), row = new Array(args.length);
  for (let i = 0; i < n; i++) {
    for (let k = 0; k < args.length; k++) row[k] = isArr(args[k]) ? args[k][i] : args[k];
    out[i] = f(...row);
  }
  return out;
}
const pymod = (a, b) => { const r = a - b * Math.floor(a / b); return b === 0 ? NaN : r; };
function roundHalfEven(x) {
  if (!isFinite(x)) return x;
  const f = Math.floor(x), d = x - f;
  if (d > 0.5) return f + 1;
  if (d < 0.5) return f;
  return f % 2 === 0 ? f : f + 1;
}
const clip = (x, lo, hi) => Math.min(Math.max(x, lo), hi);

const FN = {
  sin: [1, Math.sin], cos: [1, Math.cos], tan: [1, Math.tan],
  asin: [1, Math.asin], acos: [1, Math.acos], atan: [1, Math.atan], atan2: [2, Math.atan2],
  sqrt: [1, Math.sqrt], abs: [1, Math.abs], sign: [1, Math.sign],
  floor: [1, Math.floor], ceil: [1, Math.ceil], round: [1, roundHalfEven],
  exp: [1, Math.exp], log: [1, Math.log], pow: [2, Math.pow],
  min: [2, Math.min], max: [2, Math.max], mod: [2, pymod], hypot: [2, Math.hypot],
  clamp: [[1, 3], (x, lo = 0, hi = 1) => clip(x, lo, hi)],
  mix: [3, (a, b, t) => a * (1 - t) + b * t], lerp: [3, (a, b, t) => a * (1 - t) + b * t],
  smoothstep: [3, (e0, e1, x) => {
    const t = clip((x - e0) / (e1 - e0 === 0 ? 1e-12 : e1 - e0), 0, 1);
    return t * t * (3 - 2 * t);
  }],
  radians: [1, (d) => d * Math.PI / 180], degrees: [1, (r) => r * 180 / Math.PI],
  fract: [1, (x) => x - Math.floor(x)], step: [2, (edge, x) => (x >= edge ? 1 : 0)],
  noise: [[1, 3], (x, y = 0, z = 0) => valueNoise(x, y, z)], voronoi: [[1, 3], (x, y = 0, z = 0) => voronoiF1(x, y, z)],
};
// noise: the same uint32 hash, fade and lattice as expr.py (and ExpressNode's reference)
function hashU32(parts) {
  let h = 0x9E3779B1 >>> 0;
  for (const p of parts) { h = Math.imul((h ^ (p >>> 0)) >>> 0, 0x85EBCA77) >>> 0; h = (h ^ (h >>> 13)) >>> 0; }
  h = Math.imul((h ^ (h >>> 15)) >>> 0, 0xC2B2AE3D) >>> 0;
  return (h ^ (h >>> 13)) >>> 0;
}
const hash01 = (...parts) => hashU32(parts) / 4294967296;
const fade = (t) => t * t * t * (t * (t * 6 - 15) + 10);
function valueNoise(x, y, z) {
  const ix = Math.floor(x), iy = Math.floor(y), iz = Math.floor(z);
  const ux = fade(x - ix), uy = fade(y - iy), uz = fade(z - iz);
  const c = (dx, dy, dz) => hash01(ix + dx, iy + dy, iz + dz, 0, 0);
  const lerp = (a, b, w) => a + (b - a) * w;
  const x00 = lerp(c(0, 0, 0), c(1, 0, 0), ux), x10 = lerp(c(0, 1, 0), c(1, 1, 0), ux);
  const x01 = lerp(c(0, 0, 1), c(1, 0, 1), ux), x11 = lerp(c(0, 1, 1), c(1, 1, 1), ux);
  return lerp(lerp(x00, x10, uy), lerp(x01, x11, uy), uz);
}
function voronoiF1(x, y, z) {
  const bx = Math.floor(x), by = Math.floor(y), bz = Math.floor(z);
  let best = Infinity;
  for (const dx of [-1, 0, 1]) for (const dy of [-1, 0, 1]) for (const dz of [-1, 0, 1]) {
    const cx = bx + dx, cy = by + dy, cz = bz + dz;
    const ex = x - (cx + hash01(cx, cy, cz, 0)), ey = y - (cy + hash01(cy, cz, cx, 0)), ez = z - (cz + hash01(cz, cx, cy, 0));
    best = Math.min(best, Math.sqrt(ex * ex + ey * ey + ez * ez));
  }
  return best;
}
const CONSTANTS = { pi: Math.PI, tau: 2 * Math.PI, e: Math.E };
// a point made by maths: (x, y) or (x, y, z); pick a coordinate with [0], [1], [2]
class Point { constructor(v) { this.v = v; } }
const POINT_MATHS = "a point (x, y) can't be used in arithmetic or a function: pick one coordinate with [0], [1] or [2]";
const MAX_DEPTH = 32;
const WORDS = new Set(["if", "else", "and", "or", "not", "in", "is", "lambda", "for"]);

function tokens(text) {
  const out = [];
  const re = /\s*(?:(\d[\d_]*\.?[\d_]*(?:[eE][+-]?\d+)?|\.\d[\d_]*(?:[eE][+-]?\d+)?)|([A-Za-z_]\w*)|(\*\*|\/\/|<=|>=|==|!=|[-+*\/%<>(),\[\]]))/y;
  let at = 0;
  while (at < text.length) {
    if (/^\s*$/.test(text.slice(at))) break;
    re.lastIndex = at;
    const m = re.exec(text);
    if (!m) throw new ExprError(`'${text}' is not a valid expression: unexpected '${text.slice(at).trim()[0]}'`);
    if (m[1] !== undefined) out.push({ k: "num", v: parseFloat(m[1].replace(/_/g, "")) });
    else if (m[2] !== undefined) out.push({ k: WORDS.has(m[2]) ? "kw" : "name", v: m[2] });
    else out.push({ k: "op", v: m[3] });
    at = re.lastIndex;
  }
  return out;
}

function compile(text) {
  const toks = tokens(text);
  let i = 0;
  const peek = () => toks[i], bad = (why) => { throw new ExprError(`'${text}' is not a valid expression: ${why}`); };
  const isOp = (v) => toks[i] && toks[i].k === "op" && toks[i].v === v;
  const isKw = (v) => toks[i] && toks[i].k === "kw" && toks[i].v === v;

  function expr() {
    const body = orTest();
    if (isKw("if")) {
      i++;
      const test = orTest();
      if (!isKw("else")) bad("expected 'else'");
      i++;
      const other = expr();
      return (s) => { const c = test(s), a = body(s), b = other(s); return mapN([c, a, b], (c, a, b) => (c ? a : b)); };
    }
    return body;
  }
  function orTest() {
    let left = andTest();
    while (isKw("or")) { i++; const l = left, r = andTest(); left = (s) => mapN([l(s), r(s)], (a, b) => (a || b ? 1 : 0)); }
    return left;
  }
  function andTest() {
    let left = notTest();
    while (isKw("and")) { i++; const l = left, r = notTest(); left = (s) => mapN([l(s), r(s)], (a, b) => (a && b ? 1 : 0)); }
    return left;
  }
  function notTest() {
    if (isKw("not")) { i++; const v = notTest(); return (s) => map1(v(s), (a) => (a ? 0 : 1)); }
    return comparison();
  }
  const CMP = { "<": (a, b) => a < b, "<=": (a, b) => a <= b, ">": (a, b) => a > b, ">=": (a, b) => a >= b,
                "==": (a, b) => a === b, "!=": (a, b) => a !== b };
  function comparison() {
    const left = arith();
    const t = peek();
    if (t && t.k === "op" && CMP[t.v]) {
      i++;
      const right = arith(), f = CMP[t.v];
      const n = peek();
      if (n && n.k === "op" && CMP[n.v]) throw new ExprError("chained comparisons aren't supported");
      return (s) => mapN([left(s), right(s)], (a, b) => (f(a, b) ? 1 : 0));
    }
    return left;
  }
  function arith() {
    let left = term();
    while (isOp("+") || isOp("-")) {
      const op = toks[i++].v, l = left, r = term();
      left = op === "+" ? (s) => mapN([l(s), r(s)], (a, b) => a + b) : (s) => mapN([l(s), r(s)], (a, b) => a - b);
    }
    return left;
  }
  const MUL = { "*": (a, b) => a * b, "/": (a, b) => a / b, "//": (a, b) => Math.floor(a / b), "%": pymod };
  function term() {
    let left = factor();
    while (toks[i] && toks[i].k === "op" && MUL[toks[i].v]) {
      const f = MUL[toks[i++].v], l = left, r = factor();
      left = (s) => mapN([l(s), r(s)], f);
    }
    return left;
  }
  function factor() {
    if (isOp("-")) { i++; const v = factor(); return (s) => map1(v(s), (a) => -a); }
    if (isOp("+")) { i++; return factor(); }
    return power();
  }
  function power() {
    let base = atom();
    while (isOp("[")) {                      // rim(t)[0]: one coordinate of a point
      i++;
      const t = toks[i++];
      if (!t || t.k !== "num" || !Number.isInteger(t.v) || !isOp("]")) bad("pick a coordinate with [0], [1] or [2]");
      i++;
      const from = base, idx = t.v;
      base = (s) => {
        const v = from(s);
        if (!(v instanceof Point)) throw new ExprError(`only a point can be picked from with [${idx}] (in '${text}')`);
        if (idx >= v.v.length) throw new ExprError(`that point has ${v.v.length} coordinates, so [${idx}] isn't one (in '${text}')`);
        return v.v[idx];
      };
    }
    if (isOp("**")) { i++; const b = base, ex = factor(); return (s) => mapN([b(s), ex(s)], Math.pow); }
    return base;
  }
  function atom() {
    const t = toks[i++];
    if (!t) bad("it ends too soon");
    if (t.k === "num") { const v = t.v; return () => v; }
    if (t.k === "op" && t.v === "(") {
      const inner = expr();
      if (isOp(",")) {                       // a point: (x, y) or (x, y, z)
        const parts = [inner];
        while (isOp(",")) { i++; if (isOp(")")) break; parts.push(expr()); }
        if (!isOp(")")) bad("a bracket is not closed");
        i++;
        if (parts.length < 2 || parts.length > 3) throw new ExprError(`a point has two or three coordinates (in '${text}')`);
        return (s) => new Point(parts.map((f) => { const v = f(s); if (v instanceof Point) throw new ExprError(`${POINT_MATHS} (in '${text}')`); return v; }));
      }
      if (!isOp(")")) bad("a bracket is not closed");
      i++;
      return inner;
    }
    if (t.k === "name") {
      if (t.v === "True" || t.v === "False" || t.v === "None") throw new ExprError(`${t.v} is not a number`);
      if (isOp("(")) {
        i++;
        const args = [];
        if (!isOp(")")) {
          for (;;) {
            args.push(expr());
            if (isOp(",")) { i++; continue; }
            break;
          }
        }
        if (!isOp(")")) bad("a function call is not closed");
        i++;
        const entry = FN[t.v];
        if (!entry) {                        // a def: its body, with its inputs bound to the arguments
          const name = t.v;
          return (s) => {
            const d = s._defs && Object.prototype.hasOwnProperty.call(s._defs, name) ? s._defs[name] : null;
            if (!d) throw new ExprError(`unknown function '${name}'. Available: ${Array.from(new Set(Object.keys(FN).concat(Object.keys(s._defs || {})))).sort().join(", ")}`);
            if (args.length !== d.params.length)
              throw new ExprError(`${name} takes ${d.params.length} input${d.params.length !== 1 ? "s" : ""} (${d.params.join(", ")}), got ${args.length} in '${text}'`);
            const depth = s._depth || 0;
            if (depth >= MAX_DEPTH) throw new ExprError(`${name} calls itself (or goes ${MAX_DEPTH} calls deep), which never finishes`);
            const inner = Object.assign({}, s, { _depth: depth + 1 });
            d.params.forEach((prm, k) => { inner[prm] = args[k](s); });
            return compiledFn(d.body)(inner);
          };
        }
        const [arity, f] = entry;
        const [lo, hi] = Array.isArray(arity) ? arity : [arity, arity];
        if (args.length < lo || args.length > hi) throw new ExprError(`${t.v}: takes ${lo === hi ? lo : lo + " to " + hi} arguments, got ${args.length}`);
        return (s) => mapN(args.map((a) => a(s)), f);
      }
      const name = t.v;
      return (s) => {
        if (Object.prototype.hasOwnProperty.call(s, name)) return s[name];
        const known = Object.keys(s).filter((k) => !k.startsWith("_")).sort().join(", ") || "nothing";
        throw new ExprError(`unknown name '${name}' in '${text}'. In scope: ${known}`);
      };
    }
    bad(`unexpected '${t.v}'`);
  }
  const fn = expr();
  if (i < toks.length) bad(`unexpected '${toks[i].v}'`);
  return fn;
}

const compiled = new Map();
function compiledFn(text) {
  let fn = compiled.get(text);
  if (!fn) { fn = compile(text); compiled.set(text, fn); }
  return fn;
}
// `name(a, b) = body` (or `name(a, b): body`) -> {name, params, body}
function parseDef(text) {
  const m = /^\s*([A-Za-z_]\w*)\s*\(([^)]*)\)\s*[=:]\s*(.+)$/.exec(text);
  if (!m) throw new ExprError("def gives maths a name: `def bump(x, w) = exp(-(x / w) ** 2)`, or a point: `def rim(t) = (0.05 * cos(t * tau), 0.05 * sin(t * tau))`");
  const name = m[1], params = m[2].split(",").map((p) => p.trim()).filter(Boolean), body = m[3].trim();
  for (const prm of params) if (!/^[A-Za-z_]\w*$/.test(prm)) throw new ExprError(`'${prm}' is not a usable name for an input of ${name}`);
  if (new Set(params).size !== params.length) throw new ExprError(`${name} names an input twice`);
  if (name in FN) throw new ExprError(`'${name}' is already a function`);
  compiledFn(body);
  return { name, params, body };
}
function evaluate(source, scope) {
  if (typeof source === "number" || isArr(source)) return source;
  const text = String(source).trim();
  if (!text) throw new ExprError("the expression is empty");
  let fn = compiled.get(text);
  if (!fn) { fn = compile(text); compiled.set(text, fn); }
  return fn(Object.assign({}, CONSTANTS, scope || {}));
}
function number(source, scope, name = "value") {
  const v = evaluate(source, scope);
  if (v instanceof Point) throw new ExprError(`${name} is a point, not a number: pick one coordinate with [0] or [1]`);
  if (isArr(v)) throw new ExprError(`${name} must be a single number, got ${v.length} values`);
  if (!isFinite(v)) throw new ExprError(`${name} came out as ${v} — check the maths`);
  return v;
}
function integer(source, scope, name = "value", low = null, high = null) {
  const r = roundHalfEven(number(source, scope, name));
  if (low !== null && r < low) throw new ExprError(`${name} must be at least ${low} (got ${r})`);
  if (high !== null && r > high) throw new ExprError(`${name} must be at most ${high} (got ${r})`);
  return r;
}
function linspace(a, b, n, endpoint = true) {
  const out = new Float64Array(n);
  const div = endpoint ? n - 1 : n, step = div > 0 ? (b - a) / div : 0;
  for (let k = 0; k < n; k++) out[k] = a + k * step;
  if (endpoint && n > 1) out[n - 1] = b;
  return out;
}
const broadcast = (v, n) => (isArr(v) ? v : new Float64Array(n).fill(v));

// ---- solids -------------------------------------------------------------------------------

const MAX_POINTS = 100000, MAX_FACES = 2000000;
const CORNER_ANGLE = 25 * Math.PI / 180;
const COLLINEAR = 1e-7, DENSE = 1024;
const dist2 = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
const dist3 = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
const f32 = (arr) => { for (let i = 0; i < arr.length; i++) arr[i] = Math.fround(arr[i]); return arr; };
const range = (n, offset = 0) => Array.from({ length: n }, (_, k) => k + offset);

// how many straight pieces an arc of `radius` through `span` radians needs to stay within `tolerance`
function circleSteps(radius, span, tolerance, minimum = 2, multiple = 1, maximum = 4096) {
  radius = Math.abs(radius); span = Math.abs(span);
  let n;
  if (radius <= 0 || tolerance <= 0 || span <= 0) n = minimum;
  else {
    const c = 1 - tolerance / radius;
    const step = c <= -1 ? Math.PI : 2 * Math.acos(Math.min(1, c));
    n = Math.max(minimum, Math.ceil(span / Math.max(step, 1e-9) - 1e-9));
  }
  n = Math.ceil(n / multiple) * multiple;
  return Math.min(Math.max(n, minimum), maximum);
}
function revolveSegments(points, degrees, tolerance) {
  let radius = 0;
  for (const p of points) radius = Math.max(radius, p[0]);
  if (!points.length) radius = 0;
  const span = Math.abs(degrees) * Math.PI / 180;
  if (span >= 2 * Math.PI - 1e-6) return circleSteps(radius, 2 * Math.PI, tolerance, 8, 4, 256);
  return circleSteps(radius, span, tolerance, Math.max(2, Math.ceil(8 * span / (2 * Math.PI))), 1, 256);
}
// Douglas–Peucker with a stack: indices of the points to keep
function simplify(pts, tolerance) {
  const n = pts.length, keep = new Uint8Array(n);
  if (!n) return [];
  keep[0] = keep[n - 1] = 1;
  const stack = [[0, n - 1]];
  while (stack.length) {
    const [i, j] = stack.pop();
    if (j <= i + 1) continue;
    const a = pts[i], b = pts[j], dim = a.length;
    const ab = a.map((v, k) => b[k] - v);
    let length2 = 0;
    for (let k = 0; k < dim; k++) length2 += ab[k] * ab[k];
    let best = -1, bestD = -Infinity;
    const ds = new Float64Array(j - i - 1);
    for (let m = i + 1; m < j; m++) {
      const p = pts[m];
      let t = 0;
      if (length2 >= 1e-30) {
        let dot = 0;
        for (let k = 0; k < dim; k++) dot += (p[k] - a[k]) * ab[k];
        t = Math.min(Math.max(dot / length2, 0), 1);
      }
      let d2 = 0;
      for (let k = 0; k < dim; k++) { const q = length2 < 1e-30 ? p[k] - a[k] : p[k] - (a[k] + t * ab[k]); d2 += q * q; }
      const d = Math.sqrt(d2);
      ds[m - i - 1] = d;
      if (d > bestD) bestD = d;
    }
    // the first of the (near-)furthest points, as solids.simplify picks it
    const near = bestD * (1 - 1e-9) - 1e-15;
    for (let m = i + 1; m < j; m++) if (ds[m - i - 1] >= near) { best = m; break; }
    if (bestD > tolerance) { keep[best] = 1; stack.push([i, best]); stack.push([best, j]); }
  }
  const out = [];
  for (let k = 0; k < n; k++) if (keep[k]) out.push(k);
  return out;
}
function evalColumns(exprs, scope, t) {
  const names = Object.assign({}, scope || {}, { t });
  return exprs.map((e) => broadcast(evaluate(e, names), t.length));
}
function adaptiveT(exprs, scope, tolerance, dense = DENSE) {
  const t = linspace(0, 1, dense + 1);
  const cols = evalColumns(exprs, scope, t);
  const pts = Array.from(t, (_, k) => cols.map((c) => c[k]));
  for (const p of pts) for (const v of p) if (!isFinite(v)) throw new ExprError("the curve produced values that are not finite — check the maths");
  return Float64Array.from(simplify(pts, tolerance).map((k) => t[k]));
}

// a centripetal Catmull-Rom spline through `points` (2D or 3D) at each t in 0..1, each span
// taking an equal share of t, with a mirrored point added at each end (solids.spline_at)
function splineAt(points, ts) {
  const d = points[0].length, m = points.length - 1;
  const first = points[0].map((v, k) => 2 * v - points[1][k]);
  const last = points[m].map((v, k) => 2 * v - points[m - 1][k]);
  const P = [first].concat(points, [last]);
  return Array.from(ts, (t) => {
    const s = Math.min(Math.max(t * m, 0), m);
    const seg = Math.min(Math.floor(s), m - 1), u = s - seg;
    return splineSpan(P[seg], P[seg + 1], P[seg + 2], P[seg + 3], u, d);
  });
}
function splineSpan(p0, p1, p2, p3, u, d) {
  const knot = (a, b) => { let q = 0; for (let k = 0; k < d; k++) { const e = b[k] - a[k]; q += e * e; } return Math.sqrt(Math.max(Math.sqrt(q), 1e-12)); };
  const t1 = knot(p0, p1), t2 = t1 + knot(p1, p2), t3 = t2 + knot(p2, p3);
  const tt = t1 + u * (t2 - t1);
  const lerp = (a, b, ta, tb) => { const w = (tt - ta) / (tb - ta); return a.map((v, k) => v + (b[k] - v) * w); };
  const a1 = lerp(p0, p1, 0, t1), a2 = lerp(p1, p2, t1, t2), a3 = lerp(p2, p3, t2, t3);
  const b1 = lerp(a1, a2, 0, t2), b2 = lerp(a2, a3, t1, t3);
  return lerp(b1, b2, t1, t2);
}
function splineAdaptive(ctrl, tolerance, dense = DENSE) {
  const t = linspace(0, 1, dense + 1);
  const pts = splineAt(ctrl, t);
  for (const p of pts) for (const v of p) if (!isFinite(v)) throw new ExprError("the spline produced values that are not finite");
  return Float64Array.from(simplify(pts, tolerance).map((k) => t[k]));
}

class Profile {
  constructor() { this.points = []; this.hard = []; this.names = []; this.mods = []; this.closed = false; this.keep = false; this.chosen = null; }
  _mod(corner) { while (this.mods.length < this.points.length - 1) this.mods.push(null); this.mods.push(corner); }
  move(x, y, name = null, corner = null) {
    if (this.points.length) throw new ExprError("'move' can only start a profile; use line, arc or curve after that");
    this.points.push([x, y]); this.hard.push(true); this.names.push(name); this._mod(corner); return this;
  }
  _here(what) {
    if (!this.points.length) throw new ExprError(`'${what}' needs a starting point: put a 'move' first`);
    return this.points[this.points.length - 1];
  }
  // with nothing before it, a line starts the outline (so a repeat can open a profile)
  line(x, y, name = null, corner = null) { this.points.push([x, y]); this.hard.push(true); this.names.push(name); this._mod(corner); return this; }
  spline(points, steps = null, name = null, t = null, tolerance = null) {
    const ctrl = (this.points.length ? [this.points[this.points.length - 1]] : []).concat(points);
    if (ctrl.length < 2) throw new ExprError("a spline needs at least two points to pass through");
    if (t === null || t === undefined) {
      if (steps === null || steps === undefined) t = splineAdaptive(ctrl, tolerance || 0);
      else t = linspace(0, 1, Math.max(1, Math.trunc(steps)) + 1);
    }
    this.chosen = t;
    const pts = splineAt(ctrl, t);
    for (const q of pts) if (!isFinite(q[0]) || !isFinite(q[1])) throw new ExprError("the spline produced values that are not finite");
    for (let k = this.points.length ? 1 : 0; k < t.length; k++) {
      this.points.push([pts[k][0], pts[k][1]]); this.hard.push(k === t.length - 1 || k === 0); this.names.push(k === t.length - 1 ? name : null);
    }
    return this;
  }
  // `round r` corners become arcs tangent to both runs, `chamfer d` corners a straight cut (solids.apply_corners)
  applyCorners(stepsFor = null) {
    const mods = this.mods.concat(new Array(Math.max(0, this.points.length - this.mods.length)).fill(null));
    if (!mods.some(Boolean)) return this;
    let pts = [], hard = [], names = [], mm = [];
    this.points.forEach((p, k) => {
      if (pts.length && dist2(p, pts[pts.length - 1]) <= 1e-9) {
        const e = pts.length - 1;
        hard[e] = hard[e] || this.hard[k]; names[e] = names[e] || this.names[k]; mm[e] = mm[e] || mods[k];
        return;
      }
      pts.push(p); hard.push(this.hard[k]); names.push(this.names[k]); mm.push(mods[k]);
    });
    if (this.closed && pts.length > 1 && dist2(pts[0], pts[pts.length - 1]) <= 1e-9) {
      pts.pop(); hard.pop(); const nm = names.pop(); names[0] = names[0] || nm; const md = mm.pop(); mm[0] = mm[0] || md;
    }
    const n = pts.length, cut = new Array(n).fill(0), info = new Array(n).fill(null);
    mm.forEach((md, i) => {
      if (!md) return;
      const [kind, size, line] = md;
      if (!this.closed && (i === 0 || i === n - 1)) throw new ExprError(`line ${lineOf(line)}: \`${kind}\` needs a corner, but this is the end of an open profile`);
      const a = pts[(i - 1 + n) % n], b = pts[(i + 1) % n];
      const ax = pts[i][0] - a[0], ay = pts[i][1] - a[1], bx = b[0] - pts[i][0], by = b[1] - pts[i][1];
      const la = Math.sqrt(ax * ax + ay * ay), lb = Math.sqrt(bx * bx + by * by);
      const ua = [ax / la, ay / la], ub = [bx / lb, by / lb];
      const turn = Math.acos(Math.min(1, Math.max(-1, ua[0] * ub[0] + ua[1] * ub[1])));
      if (turn < 1e-6) throw new ExprError(`line ${lineOf(line)}: \`${kind}\` needs a corner, but the outline runs straight on here`);
      if (turn > Math.PI - 1e-6) throw new ExprError(`line ${lineOf(line)}: the outline doubles back here, so there is no corner to ${kind}`);
      if (size <= 0) throw new ExprError(`line ${lineOf(line)}: ${kind} needs a size above 0`);
      cut[i] = kind === "round" ? size * Math.tan(turn / 2) : size;
      info[i] = [kind, size, line, ua, ub, turn, ua[0] * ub[1] - ua[1] * ub[0]];
    });
    for (let i = 0; i < (this.closed ? n : n - 1); i++) {
      const j = (i + 1) % n, length = dist2(pts[i], pts[j]);
      if (cut[i] + cut[j] > length * (1 + 1e-9) + 1e-12) {
        const [big, other] = cut[i] >= cut[j] ? [i, j] : [j, i];
        const [kind, size, line] = info[big];
        const also = info[other] ? ` beside the ${info[other][0]} on line ${lineOf(info[other][2])}` : "";
        throw new ExprError(`line ${lineOf(line)}: ${kind} ${size} doesn't fit${also}: it needs ${(cut[i] + cut[j]).toPrecision(4)} of a straight run only ${length.toPrecision(4)} long`);
      }
    }
    const outP = [], outH = [], outN = [];
    for (let i = 0; i < n; i++) {
      if (!info[i]) { outP.push(pts[i]); outH.push(hard[i]); outN.push(names[i]); continue; }
      const [kind, size, line, ua, ub, turn, side] = info[i], t = cut[i];
      const q1 = [pts[i][0] - ua[0] * t, pts[i][1] - ua[1] * t], q2 = [pts[i][0] + ub[0] * t, pts[i][1] + ub[1] * t];
      if (kind === "chamfer") { outP.push(q1, q2); outH.push(true, true); outN.push(names[i], names[i]); continue; }
      let steps = stepsFor ? stepsFor(line, size, turn) : null;
      if (steps === null || steps === undefined) steps = Math.ceil(turn / (Math.PI / 2) * 6);
      steps = Math.max(2, Math.trunc(steps));
      const bx = ub[0] - ua[0], by = ub[1] - ua[1], bl = Math.sqrt(bx * bx + by * by), reach = size / Math.cos(turn / 2);
      const c = [pts[i][0] + bx / bl * reach, pts[i][1] + by / bl * reach];
      const a0 = Math.atan2(q1[1] - c[1], q1[0] - c[0]), sweep = side > 0 ? turn : -turn;
      const arc = [q1];
      for (let k = 1; k < steps; k++) arc.push([c[0] + size * Math.cos(a0 + sweep * k / steps), c[1] + size * Math.sin(a0 + sweep * k / steps)]);
      arc.push(q2);
      for (const q of arc) { outP.push(q); outH.push(false); outN.push(names[i]); }
    }
    this.points = outP; this.hard = outH; this.names = outN; this.mods = outP.map(() => null);
    return this;
  }
  arc(x, y, radius, steps = 16, clockwise = false, name = null, tolerance = null) {
    const [x0, y0] = this._here("arc");
    const dx = x - x0, dy = y - y0, span = Math.hypot(dx, dy);
    if (span < 1e-12) throw new ExprError("an arc needs to end somewhere else than it starts");
    if (Math.abs(radius) < span / 2 - 1e-9)
      throw new ExprError(`radius ${radius} is too small to reach that point (needs at least ${span / 2})`);
    const height = Math.sqrt(Math.max(radius * radius - (span / 2) ** 2, 0));
    const mx = (x0 + x) / 2, my = (y0 + y) / 2, nx = -dy / span, ny = dx / span;
    const side = clockwise ? -1 : 1;
    const cx = mx + nx * height * side, cy = my + ny * height * side;
    const a0 = Math.atan2(y0 - cy, x0 - cx);
    let a1 = Math.atan2(y - cy, x - cx);
    if (clockwise && a1 > a0) a1 -= 2 * Math.PI;
    if (!clockwise && a1 < a0) a1 += 2 * Math.PI;
    if (steps === null || steps === undefined) steps = circleSteps(radius, a1 - a0, tolerance || 0);
    steps = Math.max(2, Math.trunc(steps));
    this.chosen = steps;
    const r = Math.abs(radius);
    for (let k = 1; k <= steps; k++) {
      const a = a0 + (a1 - a0) * k / steps;
      this.points.push([cx + r * Math.cos(a), cy + r * Math.sin(a)]);
      this.hard.push(k === steps); this.names.push(k === steps ? name : null);
    }
    return this;
  }
  curve(xExpr, yExpr, steps = 24, scope = null, name = null, t = null, tolerance = null) {
    if (t === null || t === undefined) {
      if (steps === null || steps === undefined) t = adaptiveT([xExpr, yExpr], scope, tolerance || 0);
      else t = linspace(0, 1, Math.max(1, Math.trunc(steps)) + 1);
    }
    this.chosen = t;
    const names = Object.assign({}, scope || {}, { t });
    const xs = broadcast(evaluate(xExpr, names), t.length), ys = broadcast(evaluate(yExpr, names), t.length);
    for (let k = 0; k < t.length; k++)
      if (!isFinite(xs[k]) || !isFinite(ys[k])) throw new ExprError("the curve produced values that are not finite — check the maths");
    if (!this.points.length) { this.points.push([xs[0], ys[0]]); this.hard.push(true); this.names.push(null); }
    for (let k = 1; k < t.length; k++) {
      this.points.push([xs[k], ys[k]]); this.hard.push(k === t.length - 1); this.names.push(k === t.length - 1 ? name : null);
    }
    return this;
  }
  close() { this.closed = true; return this; }
  finish() { return this.finishFull().points; }
  // {points, sharp, names, dropped}: repeats removed, and points on a straight line between
  // their neighbours dropped (they trace nothing new when swept)
  finishFull() {
    if (this.points.length < 2) throw new ExprError("a profile needs at least two points");
    const namesIn = this.names.length === this.points.length ? this.names : this.points.map(() => null);
    let pts = [this.points[0]], hard = [this.hard[0]], names = [namesIn[0]];
    for (let i = 1; i < this.points.length; i++) {
      if (dist2(this.points[i], pts[pts.length - 1]) > 1e-9) { pts.push(this.points[i]); hard.push(this.hard[i]); names.push(namesIn[i]); }
      else {
        if (this.hard[i]) hard[hard.length - 1] = true;
        if (namesIn[i] && !names[names.length - 1]) names[names.length - 1] = namesIn[i];
      }
    }
    if (this.closed && dist2(pts[0], pts[pts.length - 1]) < 1e-9) {
      pts.pop(); hard.pop(); const nm = names.pop();
      if (nm && !names[0]) names[0] = nm;
    }
    if (pts.length < 2) throw new ExprError("a profile needs at least two points that aren't in the same place");
    if (pts.length > MAX_POINTS) throw new ExprError(`that profile has ${pts.length} points; keep it under ${MAX_POINTS}`);
    let dropped = 0;
    this.keptIdx = range(pts.length);
    if (!this.keep && pts.length >= 3) {
      let idx = dropCollinear(pts, names, this.closed);
      const plan = this.plannedKeep;
      if (plan && (!plan.length || Math.max(...plan) < pts.length)) {
        // drop only what the plan dropped and is still on a straight line now (solids.finish_full)
        const planned = new Set(plan), now = new Set(idx);
        idx = range(pts.length).filter((i) => planned.has(i) || now.has(i));
      }
      this.keptIdx = idx.slice();
      dropped = pts.length - idx.length;
      if (dropped) { pts = idx.map((i) => pts[i]); hard = idx.map((i) => hard[i]); names = idx.map((i) => names[i]); }
    }
    return { points: pts, sharp: corners(pts, hard, this.closed), names, dropped };
  }
}

function onSegment(a, p, b, tol) {
  const abx = b[0] - a[0], aby = b[1] - a[1], length2 = abx * abx + aby * aby;
  if (length2 < 1e-30) return false;
  const t = ((p[0] - a[0]) * abx + (p[1] - a[1]) * aby) / length2;
  if (t <= 0 || t >= 1) return false;
  const dx = p[0] - (a[0] + t * abx), dy = p[1] - (a[1] + t * aby);
  return Math.sqrt(dx * dx + dy * dy) <= tol;
}
function dropCollinear(points, names, closed) {
  const n = points.length;
  let size = 0;
  for (let k = 0; k < 2; k++) {
    let lo = Infinity, hi = -Infinity;
    for (const p of points) { lo = Math.min(lo, p[k]); hi = Math.max(hi, p[k]); }
    size = Math.max(size, hi - lo);
  }
  const tol = COLLINEAR * (size || 1);
  let keep = range(n);
  for (let pass = 0; pass < n; pass++) {
    const m = keep.length;
    if (m <= (closed ? 3 : 2)) break;
    const out = [];
    let removed = false;
    for (let k = 0; k < m; k++) {
      const i = keep[k];
      if ((!closed && (k === 0 || k === m - 1)) || names[i]) { out.push(i); continue; }
      const prev = out.length ? out[out.length - 1] : keep[(k - 1 + m) % m];
      const nxt = keep[(k + 1) % m];
      if (onSegment(points[prev], points[i], points[nxt], tol)) { removed = true; continue; }
      out.push(i);
    }
    keep = out;
    if (!removed) break;
  }
  return keep;
}
function corners(points, hard, closed) {
  const n = points.length, sharp = new Array(n).fill(false);
  for (let i = 0; i < n; i++) {
    if (!hard[i]) continue;
    const prev = (i > 0 || closed) ? points[(i - 1 + n) % n] : null;
    const nxt = (i < n - 1 || closed) ? points[(i + 1) % n] : null;
    if (!prev || !nxt) { sharp[i] = true; continue; }
    const ax = points[i][0] - prev[0], ay = points[i][1] - prev[1], bx = nxt[0] - points[i][0], by = nxt[1] - points[i][1];
    const na = Math.sqrt(ax * ax + ay * ay), nb = Math.sqrt(bx * bx + by * by);
    if (na < 1e-12 || nb < 1e-12) continue;
    const cosine = (ax / na) * (bx / nb) + (ay / na) * (by / nb);
    sharp[i] = Math.acos(Math.min(1, Math.max(-1, cosine))) > CORNER_ANGLE;
  }
  return sharp;
}

class Path {
  constructor() { this.points = []; this.chosen = null; }
  move(x, y, z) {
    if (this.points.length) throw new ExprError("'move' can only start a path");
    this.points.push([x, y, z]); return this;
  }
  line(x, y, z, steps = 1) {
    if (!this.points.length) throw new ExprError("a path needs a starting point: put a 'move' first");
    const [x0, y0, z0] = this.points[this.points.length - 1];
    steps = Math.max(1, Math.trunc(steps));
    for (let k = 1; k <= steps; k++) {
      const f = k / steps;
      this.points.push([x0 + (x - x0) * f, y0 + (y - y0) * f, z0 + (z - z0) * f]);
    }
    return this;
  }
  curve(xe, ye, ze, steps = 32, scope = null, t = null, tolerance = null) {
    if (t === null || t === undefined) {
      if (steps === null || steps === undefined) t = adaptiveT([xe, ye, ze], scope, tolerance || 0);
      else t = linspace(0, 1, Math.max(1, Math.trunc(steps)) + 1);
    }
    this.chosen = t;
    const cols = evalColumns([xe, ye, ze], scope, t);
    for (let k = 0; k < t.length; k++)
      if (!isFinite(cols[0][k]) || !isFinite(cols[1][k]) || !isFinite(cols[2][k]))
        throw new ExprError("the path produced values that are not finite — check the maths");
    for (let k = this.points.length ? 1 : 0; k < t.length; k++) this.points.push([cols[0][k], cols[1][k], cols[2][k]]);
    return this;
  }
  spline(points, steps = null, t = null, tolerance = null) {
    const ctrl = (this.points.length ? [this.points[this.points.length - 1]] : []).concat(points);
    if (ctrl.length < 2) throw new ExprError("a spline needs at least two points to pass through");
    if (t === null || t === undefined) {
      if (steps === null || steps === undefined) t = splineAdaptive(ctrl, tolerance || 0);
      else t = linspace(0, 1, Math.max(1, Math.trunc(steps)) + 1);
    }
    this.chosen = t;
    const pts = splineAt(ctrl, t);
    for (let k = this.points.length ? 1 : 0; k < t.length; k++) this.points.push(pts[k].slice());
    return this;
  }
  helix(radius, pitch, turns, steps = null, start = 0) {
    if (Math.abs(turns) < 1e-9) throw new ExprError("a helix needs at least a fraction of a turn");
    steps = steps ? Math.trunc(steps) : Math.max(8, Math.trunc(Math.abs(turns) * 32));
    const t = linspace(0, turns, steps + 1);
    for (let k = this.points.length ? 1 : 0; k < t.length; k++) {
      const a = 2 * Math.PI * t[k] + start * Math.PI / 180;
      this.points.push([radius * Math.cos(a), radius * Math.sin(a), pitch * t[k]]);
    }
    return this;
  }
  finish() {
    if (this.points.length < 2) throw new ExprError("a path needs at least two points");
    const pts = [this.points[0]];
    for (let i = 1; i < this.points.length; i++) if (dist3(this.points[i], pts[pts.length - 1]) > 1e-9) pts.push(this.points[i]);
    if (pts.length < 2) throw new ExprError("a path needs at least two points that aren't in the same place");
    if (pts.length > MAX_POINTS) throw new ExprError(`that path has ${pts.length} points; keep it under ${MAX_POINTS}`);
    return pts;
  }
}

// A mesh: verts as flat xyz, quads (4 per face), tris (3 per face) and n-gons (flat ends),
// kept apart like the Python so the polygon order — quads, triangles, n-gons — is the same.
// `tags` are the named edge sets it carries, {name: [[a, b], ...]} with a < b: the loops traced
// by profile points given a name with `as`, and `cap` for the outlines of flat ends. A bevel
// can pick by them (solids.Solid.tags).
class Solid {
  constructor(verts, quads, tris, ngons, tags) {
    this.verts = f32(Float64Array.from(verts));
    this.quads = Int32Array.from(quads || []);
    this.tris = Int32Array.from(tris || []);
    this.ngons = (ngons || []).map((g) => Int32Array.from(g));
    this.tags = new Map();
    if (tags instanceof Map) for (const [name, pairs] of tags) this.tags.set(name, pairs.map((e) => [e[0], e[1]]));
  }
  get tagNames() { return new Set(this.tags.keys()); }
  addTag(name, pairs) {
    if (!this.tags.has(name)) this.tags.set(name, []);
    for (const [a, b] of pairs) this.tags.get(name).push(a < b ? [a, b] : [b, a]);
  }
  get empty() { return this.quads.length === 0 && this.tris.length === 0 && this.ngons.length === 0; }
  get faceCount() { return this.quads.length / 4 + this.tris.length / 3 + this.ngons.length; }
  polygons() {
    const out = [];
    for (let i = 0; i < this.quads.length; i += 4) out.push([this.quads[i], this.quads[i + 1], this.quads[i + 2], this.quads[i + 3]]);
    for (let i = 0; i < this.tris.length; i += 3) out.push([this.tris[i], this.tris[i + 1], this.tris[i + 2]]);
    for (const g of this.ngons) out.push(Array.from(g));
    return out;
  }
}

// Triangles for one face (indices into verts), by ear clipping in the face's own plane, so
// a concave end (an L, a letter) is filled correctly; quads and triangles are fanned.
function triangulate(verts, poly) {
  const n = poly.length;
  if (n === 3) return [poly.slice()];
  if (n === 4) return [[poly[0], poly[1], poly[2]], [poly[0], poly[2], poly[3]]];
  let nx = 0, ny = 0, nz = 0;
  for (let k = 0; k < n; k++) {
    const a = 3 * poly[k], b = 3 * poly[(k + 1) % n];
    nx += (verts[a + 1] - verts[b + 1]) * (verts[a + 2] + verts[b + 2]);
    ny += (verts[a + 2] - verts[b + 2]) * (verts[a] + verts[b]);
    nz += (verts[a] - verts[b]) * (verts[a + 1] + verts[b + 1]);
  }
  const ax = Math.abs(nx), ay = Math.abs(ny), az = Math.abs(nz);
  const [u, v, sgn] = az >= ax && az >= ay ? [0, 1, Math.sign(nz)] : ax >= ay ? [1, 2, Math.sign(nx)] : [2, 0, Math.sign(ny)];
  const P = (i) => [verts[3 * i + u], verts[3 * i + v]];
  const cross = (o, a, b) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
  const idx = poly.slice(), out = [];
  let guard = 0;
  while (idx.length > 3 && guard++ < 4 * n * n) {
    let clipped = false;
    for (let k = 0; k < idx.length; k++) {
      const i0 = idx[(k - 1 + idx.length) % idx.length], i1 = idx[k], i2 = idx[(k + 1) % idx.length];
      const a = P(i0), b = P(i1), c = P(i2);
      if (cross(a, b, c) * (sgn || 1) <= 0) continue;           // reflex corner, not an ear
      let inside = false;
      for (const j of idx) {
        if (j === i0 || j === i1 || j === i2) continue;
        const p = P(j), s = sgn || 1;
        if (cross(a, b, p) * s >= 0 && cross(b, c, p) * s >= 0 && cross(c, a, p) * s >= 0) { inside = true; break; }
      }
      if (inside) continue;
      out.push([i0, i1, i2]); idx.splice(k, 1); clipped = true; break;
    }
    if (!clipped) break;                                         // degenerate: fan what is left
  }
  for (let k = 1; k < idx.length - 1; k++) out.push([idx[0], idx[k], idx[k + 1]]);
  return out;
}

function checkSize(rings, perRing) {
  if (rings * perRing > MAX_FACES)
    throw new ExprError(`that would make about ${rings * perRing} faces; lower the segments or steps (limit ${MAX_FACES})`);
}

function orient(verts, axis) {
  axis = String(axis).toLowerCase();
  if (axis === "z" || axis === "+z") return verts;
  const out = new Float64Array(verts.length);
  for (let i = 0; i < verts.length; i += 3) {
    const x = verts[i], y = verts[i + 1], z = verts[i + 2];
    if (axis === "y" || axis === "+y") { out[i] = x; out[i + 1] = -z; out[i + 2] = y; }
    else if (axis === "x" || axis === "+x") { out[i] = z; out[i + 1] = y; out[i + 2] = -x; }
    else throw new ExprError(`axis must be x, y or z (got '${axis}')`);
  }
  return out;
}

function stitch(rings, count, closeRings, closeProfile) {
  const ringPairs = closeRings ? rings : rings - 1, profPairs = closeProfile ? count : count - 1;
  const quads = [];
  for (let r = 0; r < ringPairs; r++) {
    const r1 = (r + 1) % rings;
    for (let p = 0; p < profPairs; p++) {
      const p1 = (p + 1) % count;
      quads.push(r * count + p, r1 * count + p, r1 * count + p1, r * count + p1);
    }
  }
  return quads;
}
// the edge loops traced by named profile points: column j of every ring to the next (solids._stitch)
function namesTraced(names, rings, count, closeRings) {
  const tags = new Map(), ringPairs = closeRings ? rings : rings - 1;
  names.forEach((name, j) => {
    if (!name) return;
    if (!tags.has(name)) tags.set(name, []);
    for (let r = 0; r < ringPairs; r++) {
      const a = r * count + j, b = ((r + 1) % rings) * count + j;
      tags.get(name).push(a < b ? [a, b] : [b, a]);
    }
  });
  return tags;
}

function addPolygon(solid, ring) {
  if (ring.length < 3) return;
  if (ring.length === 3) solid.tris = Int32Array.from([...solid.tris, ...ring]);
  else if (ring.length === 4) solid.quads = Int32Array.from([...solid.quads, ...ring]);
  else solid.ngons.push(Int32Array.from(ring));
}
function addCap(solid, ring, reverse) {
  if (ring.length < 3) return;
  addPolygon(solid, reverse ? ring.slice().reverse() : ring);
  solid.addTag("cap", ring.map((v, i) => [v, ring[(i + 1) % ring.length]]));
}
function addEndCaps(solid, rings, count) {
  addCap(solid, range(count), false);
  addCap(solid, range(count, (rings - 1) * count), true);
}

function isClosed(solid) {
  const counts = new Map();
  for (const f of solid.polygons())
    for (let i = 0; i < f.length; i++) {
      const a = f[i], b = f[(i + 1) % f.length], key = a < b ? a * 4294967296 + b : b * 4294967296 + a;
      counts.set(key, (counts.get(key) || 0) + 1);
    }
  if (!counts.size) return false;
  for (const c of counts.values()) if (c !== 2) return false;
  return true;
}
function signedVolume(solid) {
  let total = 0;
  const v = solid.verts;
  for (const f of solid.polygons()) {
    const a = 3 * f[0];
    for (let i = 1; i < f.length - 1; i++) {
      const b = 3 * f[i], c = 3 * f[i + 1];
      const cx = v[b + 1] * v[c + 2] - v[b + 2] * v[c + 1];
      const cy = v[b + 2] * v[c] - v[b] * v[c + 2];
      const cz = v[b] * v[c + 1] - v[b + 1] * v[c];
      total += v[a] * cx + v[a + 1] * cy + v[a + 2] * cz;
    }
  }
  return total;
}
function reversed(flat, size) {
  const out = new Int32Array(flat.length);
  for (let i = 0; i < flat.length; i += size) for (let k = 0; k < size; k++) out[i + k] = flat[i + size - 1 - k];
  return out;
}
function flipped(solid) {
  return new Solid(solid.verts, reversed(solid.quads, 4), reversed(solid.tris, 3),
                   solid.ngons.map((g) => Array.from(g).reverse()), solid.tags);
}
// faces point outward (signed volume above zero); an open part faces away from the origin on
// balance by the same rule, and an open surface is wound along u x v instead (solids.orient_outward)
function orientOutward(solid) {
  if (signedVolume(solid) >= 0) return solid;
  return flipped(solid);
}

// Merge vertices by `remap`, collapsing faces that lose a corner. Faces untouched by the
// merge come first, then the collapsed ones, as solids._weld does.
function weld(solid, remap) {
  const quads = [], tris = [], ngons = [];
  const route = (idx) => { if (idx.length === 3) tris.push(idx); else if (idx.length === 4) quads.push(idx); else if (idx.length > 4) ngons.push(idx); };
  const collapse = (face) => {
    const idx = face.map((v) => remap[v]);
    const out = idx.filter((v, k) => v !== idx[(k - 1 + idx.length) % idx.length]);
    if (new Set(out).size < 3) return;
    route(out);
  };
  for (const [arr, size] of [[solid.quads, 4], [solid.tris, 3]]) {
    const bad = [];
    for (let i = 0; i < arr.length; i += size) {
      const face = Array.from(arr.slice(i, i + size)), mapped = face.map((v) => remap[v]);
      if (mapped.some((v, k) => v === mapped[(k - 1 + size) % size])) bad.push(face);
      else route(mapped);
    }
    for (const face of bad) collapse(face);
  }
  for (const g of solid.ngons) collapse(Array.from(g));
  const used = Array.from(new Set([...quads.flat(), ...tris.flat(), ...ngons.flat()])).sort((a, b) => a - b);
  const nv = solid.verts.length / 3, compact = new Int32Array(nv).fill(-1);
  used.forEach((v, k) => { compact[v] = k; });
  const verts = new Float64Array(used.length * 3);
  used.forEach((v, k) => { verts[3 * k] = solid.verts[3 * v]; verts[3 * k + 1] = solid.verts[3 * v + 1]; verts[3 * k + 2] = solid.verts[3 * v + 2]; });
  const tags = new Map();
  for (const [name, pairs] of solid.tags) {
    const kept = [];
    for (const [a0, b0] of pairs) {
      const a = remap[a0], b = remap[b0];
      if (a !== b && compact[a] >= 0 && compact[b] >= 0) kept.push(compact[a] < compact[b] ? [compact[a], compact[b]] : [compact[b], compact[a]]);
    }
    tags.set(name, kept);
  }
  return new Solid(verts, quads.flat().map((v) => compact[v]), tris.flat().map((v) => compact[v]),
                   ngons.map((g) => g.map((v) => compact[v])), tags);
}

function cumulative(points) {
  const along = [0];
  for (let i = 1; i < points.length; i++) along.push(along[i - 1] + Math.hypot(...points[i].map((c, k) => c - points[i - 1][k])));
  return along;
}

function revolve(profile, segments = 48, degrees = 360, axis = "z", cap = true) {
  const { points, names } = profile.finishFull();
  segments = Math.max(3, Math.trunc(segments));
  if (Math.abs(degrees) < 1e-6) throw new ExprError("revolve needs an angle to sweep through");
  const full = Math.abs(degrees) >= 359.999;
  if (points.some((p) => p[0] < -1e-9)) throw new ExprError("a revolved profile can't have negative x: x is the distance from the axis");
  const rings = full ? segments : segments + 1;
  checkSize(rings, points.length);
  const angles = linspace(0, degrees, rings, !full).map((a) => a * Math.PI / 180);
  const n = points.length, raw = new Float64Array(rings * n * 3);
  for (let r = 0; r < rings; r++) {
    const ca = Math.cos(angles[r]), sa = Math.sin(angles[r]);
    for (let j = 0; j < n; j++) {
      const o = 3 * (r * n + j);
      raw[o] = points[j][0] * ca; raw[o + 1] = points[j][0] * sa; raw[o + 2] = points[j][1];
    }
  }
  let solid = new Solid(orient(raw, axis), stitch(rings, n, full, profile.closed), [], [], namesTraced(names, rings, n, full));
  if (cap && !full) {
    addCap(solid, range(n), false);
    addCap(solid, range(n, (rings - 1) * n), true);
  }
  const onAxis = points.map((p) => p[0] < 1e-9);
  if (onAxis.some(Boolean)) {
    const remap = Int32Array.from(range(solid.verts.length / 3));
    onAxis.forEach((on, j) => { if (on) for (let r = 1; r < rings; r++) remap[r * n + j] = j; });
    solid = weld(solid, remap);
  }
  return orientOutward(solid);
}

// ---- surfaces: a def of (u, v) (solids.surface_shape / surface_points / surface) ----------
function surfaceShape(columnsAt, tolerance, around, along) {
  const probe = linspace(0, 1, 9), dense = linspace(0, 1, Math.floor(DENSE / 4) + 1);
  const full = (n, v) => new Float64Array(n).fill(v);
  const linesU = Array.from(probe, (v) => columnsAt(dense, full(dense.length, v)));
  const linesV = Array.from(probe, (u) => columnsAt(full(dense.length, u), dense));
  const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
  for (const line of linesU.concat(linesV)) for (const p of line) for (let k = 0; k < 3; k++) {
    if (!isFinite(p[k])) throw new ExprError("the surface produced values that are not finite — check the maths");
    lo[k] = Math.min(lo[k], p[k]); hi[k] = Math.max(hi[k], p[k]);
  }
  const size = Math.max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]) || 1, near = 1e-6 * size;
  const gap = (line) => Math.hypot(line[0][0] - line[line.length - 1][0], line[0][1] - line[line.length - 1][1], line[0][2] - line[line.length - 1][2]);
  const closedU = linesU.every((l) => gap(l) <= near), closedV = linesV.every((l) => gap(l) <= near);
  const count = (lines, closed, given, least) => {
    if (given !== null && given !== undefined) return Math.max(least, Math.trunc(given));
    if (!tolerance) return Math.max(least, closed ? 24 : 12);
    return Math.min(4096, Math.max(least, Math.max(...lines.map((l) => uniformSteps(l, tolerance)))));
  };
  return { around: count(linesU, closedU, around, closedU ? 3 : 1), along: count(linesV, closedV, along, closedV ? 3 : 1), closedU, closedV };
}
// how many equal steps of the parameter keep a polyline within `tolerance` of a densely
// sampled line: a chord L across a bend of curvature k strays L^2 k / 8 (solids.uniform_steps)
function uniformSteps(line, tolerance) {
  const n = line.length - 1, ex = [], len = [];
  for (let i = 0; i < n; i++) {
    const e = [line[i + 1][0] - line[i][0], line[i + 1][1] - line[i][1], line[i + 1][2] - line[i][2]];
    ex.push(e); len.push(Math.sqrt(e[0] * e[0] + e[1] * e[1] + e[2] * e[2]));
  }
  let worst = -1;
  for (let i = 0; i + 1 < n; i++) {
    const la = len[i], lb = len[i + 1];
    if (!(la > 1e-15 && lb > 1e-15)) continue;
    const a = ex[i], b = ex[i + 1];
    const c = Math.min(1, Math.max(-1, (a[0] * b[0] + a[1] * b[1] + a[2] * b[2]) / (la * lb)));
    worst = Math.max(worst, Math.sqrt(0.5 * (la + lb) * Math.acos(c) / (8 * tolerance)));
  }
  return worst < 0 ? 0 : Math.ceil(n * worst - 1e-9);
}
function surfaceSolid(columnsAt, shape, cap) {
  const { around: nU, along: nV, closedU, closedV } = shape;
  const us = range(nU + (closedU ? 0 : 1)).map((k) => k / nU), vs = range(nV + (closedV ? 0 : 1)).map((j) => j / nV);
  const U = new Float64Array(us.length * vs.length), V = new Float64Array(us.length * vs.length);
  vs.forEach((v, j) => us.forEach((u, k) => { U[j * us.length + k] = u; V[j * us.length + k] = v; }));
  const pts = columnsAt(U, V);
  const verts = [];
  for (const p of pts) {
    if (!isFinite(p[0]) || !isFinite(p[1]) || !isFinite(p[2])) throw new ExprError("the surface produced values that are not finite — check the maths");
    verts.push(p[0], p[1], p[2]);
  }
  const rows = vs.length, cols = us.length;
  const spread = (from, to) => {
    let most = 0;
    for (let k = 0; k < 3; k++) { let a = Infinity, b = -Infinity; for (let i = from; i < to; i++) { a = Math.min(a, verts[3 * i + k]); b = Math.max(b, verts[3 * i + k]); } most = Math.max(most, b - a); }
    return most;
  };
  const near = 1e-6 * (spread(0, rows * cols) || 1);
  const poles = [0, rows - 1].map((row) => !closedV && spread(row * cols, (row + 1) * cols) <= near);
  let solid = new Solid(verts, stitch(rows, cols, closedV, closedU), [], [], []);
  if (cap && closedU && !closedV) {
    if (!poles[0]) addCap(solid, range(cols), false);
    if (!poles[1]) addCap(solid, range(cols, (rows - 1) * cols), true);
  }
  if (!closedV && (poles[0] || poles[1])) {
    const remap = Int32Array.from(range(solid.verts.length / 3));
    [[0, 0], [1, rows - 1]].forEach(([end, row]) => { if (poles[end]) for (let k = 0; k < cols; k++) remap[row * cols + k] = row * cols; });
    solid = weld(solid, remap);
  }
  // an open skin can't be turned outward: wind it so its faces look along u x v (solids.surface)
  if (!isClosed(solid)) return flipped(solid);
  return orientOutward(solid);
}
function buildSurface(pos, named, scope, res, line) {
  if (!pos.length) fail(line, "surface needs a def of u (around) and v (along) giving a point: `def hull(u, v) = (x, y, z)` then `surface hull`");
  const text = pos.join(", ").trim();
  const call = /^[A-Za-z_]\w*$/.test(text) ? `${text}(u, v)` : text;
  const exprs = [0, 1, 2].map((k) => `(${call})[${k}]`);
  const columnsAt = (u, v) => {
    const names = Object.assign({}, scope, { u, v });
    const cols = exprs.map((e) => broadcast(evaluate(e, names), u.length));
    return Array.from(u, (_, i) => [cols[0][i], cols[1][i], cols[2][i]]);
  };
  const given = {};
  for (const k of ["around", "along"]) if (named[k] !== undefined) given[k] = integer(named[k], scope, k, 1, 4096);
  const key = "surface:" + line;
  let shape = res && res.mode === "use" && res.plan.has(key) ? res.plan.get(key) : null;
  if (!shape) {
    if (res && res.mode === "draft") { given.around = given.around ?? DRAFT.around; given.along = given.along ?? DRAFT.along; }
    shape = surfaceShape(columnsAt, res && res.tolerance !== null ? res.tolerance : null, given.around, given.along);
    if (res && res.mode === "plan") {
      res.plan.set(key, shape);
      for (const k of ["around", "along"]) if (given[k] === undefined) res.chosen.push([line, k, shape[k]]);
    }
  }
  // a count written out follows its sliders; one worked out from `detail` stays as planned
  shape = Object.assign({}, shape);
  if (given.around !== undefined) shape.around = Math.max(shape.closedU ? 3 : 1, given.around);
  if (given.along !== undefined) shape.along = Math.max(shape.closedV ? 3 : 1, given.along);
  return surfaceSolid(columnsAt, shape, !["0", "no", "false"].includes(String(named.cap ?? "yes").toLowerCase()));
}

// ---- displacement: vertex normals, simple subdivision, distance to a part (solids.*) ------
function vertexNormals(solid) {
  const v = solid.verts, acc = new Float64Array(v.length);
  for (const poly of solid.polygons()) {
    const n = poly.length, P = poly.map((i) => [v[3 * i], v[3 * i + 1], v[3 * i + 2]]);
    let ax = 0, ay = 0, az = 0;
    for (let k = 0; k < n; k++) {
      const a = P[k], b = P[(k + 1) % n];
      ax += a[1] * b[2] - a[2] * b[1]; ay += a[2] * b[0] - a[0] * b[2]; az += a[0] * b[1] - a[1] * b[0];
    }
    const len = Math.sqrt(ax * ax + ay * ay + az * az);
    const nx = len > 0 ? ax / len : 0, ny = len > 0 ? ay / len : 0, nz = len > 0 ? az / len : 0;
    for (let k = 0; k < n; k++) {
      const c = P[k], pr = P[(k + n - 1) % n], nx2 = P[(k + 1) % n];
      let p0 = pr[0] - c[0], p1 = pr[1] - c[1], p2 = pr[2] - c[2];
      let q0 = nx2[0] - c[0], q1 = nx2[1] - c[1], q2 = nx2[2] - c[2];
      const lp = Math.sqrt(p0 * p0 + p1 * p1 + p2 * p2), lq = Math.sqrt(q0 * q0 + q1 * q1 + q2 * q2);
      if (lp > 0) { p0 /= lp; p1 /= lp; p2 /= lp; } else { p0 = p1 = p2 = 0; }
      if (lq > 0) { q0 /= lq; q1 /= lq; q2 /= lq; } else { q0 = q1 = q2 = 0; }
      const angle = Math.acos(Math.min(1, Math.max(-1, p0 * q0 + p1 * q1 + p2 * q2)));
      const i = 3 * poly[k];
      acc[i] += nx * angle; acc[i + 1] += ny * angle; acc[i + 2] += nz * angle;
    }
  }
  const out = new Float64Array(v.length);
  for (let i = 0; i < v.length; i += 3) {
    const len = Math.sqrt(acc[i] ** 2 + acc[i + 1] ** 2 + acc[i + 2] ** 2);
    if (len > 1e-30) { out[i] = acc[i] / len; out[i + 1] = acc[i + 1] / len; out[i + 2] = acc[i + 2] / len; }
    else { const l = Math.max(Math.sqrt(v[i] ** 2 + v[i + 1] ** 2 + v[i + 2] ** 2), 1e-30); out[i] = v[i] / l; out[i + 1] = v[i + 1] / l; out[i + 2] = v[i + 2] / l; }
  }
  return out;
}
function subdivide(solid, levels) {
  for (let l = 0; l < levels; l++) {
    const v = solid.verts, verts = Array.from(v), mids = new Map(), quads = [];
    const mid = (a, b) => {
      const key = a < b ? a + "," + b : b + "," + a;
      if (!mids.has(key)) { mids.set(key, verts.length / 3); verts.push(0.5 * (v[3 * a] + v[3 * b]), 0.5 * (v[3 * a + 1] + v[3 * b + 1]), 0.5 * (v[3 * a + 2] + v[3 * b + 2])); }
      return mids.get(key);
    };
    for (const poly of solid.polygons()) {
      const n = poly.length, centre = verts.length / 3;
      let cx = 0, cy = 0, cz = 0;
      for (const i of poly) { cx += v[3 * i]; cy += v[3 * i + 1]; cz += v[3 * i + 2]; }
      verts.push(cx / n, cy / n, cz / n);
      const m = poly.map((a, i) => mid(a, poly[(i + 1) % n]));
      for (let i = 0; i < n; i++) quads.push(poly[i], m[i], centre, m[(i + n - 1) % n]);
    }
    const tags = new Map();
    for (const [name, pairs] of solid.tags) {
      const split = [];
      for (const [a, b] of pairs) {
        const m = mids.get(a < b ? a + "," + b : b + "," + a);
        if (m === undefined) continue;
        split.push([Math.min(a, m), Math.max(a, m)], [Math.min(b, m), Math.max(b, m)]);
      }
      tags.set(name, split);
    }
    solid = new Solid(verts, quads, [], [], tags);
  }
  return solid;
}
function trianglesOf(solid) {
  const v = solid.verts, out = [];
  const P = (i) => [v[3 * i], v[3 * i + 1], v[3 * i + 2]];
  for (const poly of solid.polygons()) {
    let tris;
    if (poly.length === 3) tris = [poly];
    else if (poly.length === 4) {
      // the shorter diagonal, so a quad that isn't flat splits the same wherever its loop starts
      const [a, b, c, d] = poly, sq = (i, j) => (v[3 * i] - v[3 * j]) ** 2 + (v[3 * i + 1] - v[3 * j + 1]) ** 2 + (v[3 * i + 2] - v[3 * j + 2]) ** 2;
      tris = sq(a, c) <= sq(b, d) ? [[a, b, c], [a, c, d]] : [[b, c, d], [b, d, a]];
    } else tris = triangulate(v, poly);
    for (const t of tris) out.push([P(t[0]), P(t[1]), P(t[2])]);
  }
  return out;
}
// distance from p to triangle (a, b, c): closest point by region (Ericson 5.1.5), as solids._point_triangle
function pointTriangle(p, a, b, c) {
  const sub = (x, y) => [x[0] - y[0], x[1] - y[1], x[2] - y[2]], dot = (x, y) => x[0] * y[0] + x[1] * y[1] + x[2] * y[2];
  const ab = sub(b, a), ac = sub(c, a), ap = sub(p, a), bp = sub(p, b), cp = sub(p, c);
  const d1 = dot(ab, ap), d2 = dot(ac, ap), d3 = dot(ab, bp), d4 = dot(ac, bp), d5 = dot(ab, cp), d6 = dot(ac, cp);
  const va = d3 * d6 - d5 * d4, vb = d5 * d2 - d1 * d6, vc = d1 * d4 - d3 * d2;
  const at = (o, d, t) => [o[0] + d[0] * t, o[1] + d[1] * t, o[2] + d[2] * t];
  let q;
  if (d1 <= 0 && d2 <= 0) q = a;
  else if (d3 >= 0 && d4 <= d3) q = b;
  else if (vc <= 0 && d1 >= 0 && d3 <= 0) q = at(a, ab, d1 / (d1 - d3));
  else if (d6 >= 0 && d5 <= d6) q = c;
  else if (vb <= 0 && d2 >= 0 && d6 <= 0) q = at(a, ac, d2 / (d2 - d6));
  else if (va <= 0 && d4 - d3 >= 0 && d5 - d6 >= 0) q = at(b, sub(c, b), (d4 - d3) / ((d4 - d3) + (d5 - d6)));
  else {
    const denom = va + vb + vc, w1 = vb / denom, w2 = vc / denom;
    q = [a[0] + ab[0] * w1 + ac[0] * w2, a[1] + ab[1] * w1 + ac[1] * w2, a[2] + ab[2] * w1 + ac[2] * w2];
    if (!q.every(isFinite)) q = a;
  }
  const d = sub(p, q);
  return Math.sqrt(dot(d, d));
}
// a tree of boxes over triangles: each node is the box round its triangles, split in two at the
// middle one along its longest side until 8 or fewer are left (solids.box_tree)
function boxTree(tris) {
  const n = tris.length, cen = new Float64Array(3 * n), order = Array.from({ length: n }, (_, i) => i);
  tris.forEach((t, j) => { for (let k = 0; k < 3; k++) cen[3 * j + k] = 0.5 * (Math.min(t[0][k], t[1][k], t[2][k]) + Math.max(t[0][k], t[1][k], t[2][k])); });
  const low = [], high = [], left = [], right = [], first = [], count = [];
  const build = (start, end) => {
    const me = left.length, lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
    const clo = [Infinity, Infinity, Infinity], chi = [-Infinity, -Infinity, -Infinity];
    for (let i = start; i < end; i++) {
      const j = order[i];
      for (const q of tris[j]) for (let k = 0; k < 3; k++) { if (q[k] < lo[k]) lo[k] = q[k]; if (q[k] > hi[k]) hi[k] = q[k]; }
      for (let k = 0; k < 3; k++) { clo[k] = Math.min(clo[k], cen[3 * j + k]); chi[k] = Math.max(chi[k], cen[3 * j + k]); }
    }
    low.push(...lo); high.push(...hi); left.push(-1); right.push(-1); first.push(start); count.push(end - start);
    if (end - start > 8) {
      const size = [chi[0] - clo[0], chi[1] - clo[1], chi[2] - clo[2]], axis = size[0] >= size[1] && size[0] >= size[2] ? 0 : size[1] >= size[2] ? 1 : 2;
      const part = order.slice(start, end).sort((a, b) => cen[3 * a + axis] - cen[3 * b + axis] || a - b);
      for (let i = start; i < end; i++) order[i] = part[i - start];
      const half = start + ((end - start) >> 1);
      left[me] = build(start, half); right[me] = build(half, end);
    }
    return me;
  };
  build(0, n);
  return { low: Float64Array.from(low), high: Float64Array.from(high), left, right, first, count, order };
}
// how far each point is from the nearest face of `solid` (solids.distance_to): a point walks the
// tree nearest box first, leaving any box that is farther than its best so far
function distanceTo(verts, solid) {
  const tris = trianglesOf(solid);
  if (!tris.length) throw new ExprError("distance: that part has no faces");
  const tree = boxTree(tris), { low, high, left, right, first, count, order } = tree;
  const out = new Float64Array(verts.length / 3), stack = new Int32Array(128);
  let scale = 1e-30;
  for (let i = 0; i < low.length; i++) scale = Math.max(scale, Math.abs(low[i]), Math.abs(high[i]));
  for (let i = 0; i < verts.length; i++) scale = Math.max(scale, Math.abs(verts[i]));
  const slack = 1e-12 * scale;
  for (let i = 0; i < out.length; i++) {
    const p = [verts[3 * i], verts[3 * i + 1], verts[3 * i + 2]];
    const toBox = (node) => {
      let sum = 0;
      for (let k = 0; k < 3; k++) { const g = Math.max(low[3 * node + k] - p[k], p[k] - high[3 * node + k], 0); sum += g * g; }
      return Math.sqrt(sum);
    };
    let best = Infinity, top = 0;
    stack[top++] = 0;
    while (top) {
      const node = stack[--top];
      if (toBox(node) > best + slack) continue;
      if (left[node] < 0) {
        for (let j = first[node]; j < first[node] + count[node]; j++) { const t = tris[order[j]]; best = Math.min(best, pointTriangle(p, t[0], t[1], t[2])); }
      } else {
        const a = left[node], b = right[node];
        if (toBox(a) <= toBox(b)) { stack[top++] = b; stack[top++] = a; } else { stack[top++] = a; stack[top++] = b; }
      }
    }
    out[i] = best;
  }
  return out;
}
// true when every edge is shared by exactly two faces: the mesh has an inside (solids.is_closed)
function isClosed(solid) {
  const count = new Map();
  for (const poly of solid.polygons()) for (let k = 0; k < poly.length; k++) {
    const a = Math.min(poly[k], poly[(k + 1) % poly.length]), b = Math.max(poly[k], poly[(k + 1) % poly.length]);
    count.set(a * 4294967296 + b, (count.get(a * 4294967296 + b) || 0) + 1);
  }
  if (!count.size) return false;
  for (const c of count.values()) if (c !== 2) return false;
  return true;
}
// which points are inside a closed solid: the winding number of its faces round each point
// (Van Oosterom and Strackee's solid angles, added up); solids.inside
function insideOf(verts, solid) {
  const tris = trianglesOf(solid), n = verts.length / 3, out = new Uint8Array(n);
  if (!tris.length) return out;
  const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
  for (const t of tris) for (const q of t) for (let k = 0; k < 3; k++) { lo[k] = Math.min(lo[k], q[k]); hi[k] = Math.max(hi[k], q[k]); }
  for (let i = 0; i < n; i++) {
    const px = verts[3 * i], py = verts[3 * i + 1], pz = verts[3 * i + 2];
    if (px < lo[0] || px > hi[0] || py < lo[1] || py > hi[1] || pz < lo[2] || pz > hi[2]) continue;
    let turns = 0;
    for (const [A, B, C] of tris) {
      const ax = A[0] - px, ay = A[1] - py, az = A[2] - pz, bx = B[0] - px, by = B[1] - py, bz = B[2] - pz, cx = C[0] - px, cy = C[1] - py, cz = C[2] - pz;
      const la = Math.sqrt(ax * ax + ay * ay + az * az), lb = Math.sqrt(bx * bx + by * by + bz * bz), lc = Math.sqrt(cx * cx + cy * cy + cz * cz);
      const triple = ax * (by * cz - bz * cy) + ay * (bz * cx - bx * cz) + az * (bx * cy - by * cx);
      const under = la * lb * lc + (ax * bx + ay * by + az * bz) * lc + (bx * cx + by * cy + bz * cz) * la + (cx * ax + cy * ay + cz * az) * lb;
      turns += Math.atan2(triple, under);
    }
    out[i] = Math.abs(turns / (2 * Math.PI)) > 0.5 ? 1 : 0;
  }
  return out;
}
function signedDistanceTo(verts, solid) {
  const d = distanceTo(verts, solid), within = insideOf(verts, solid);
  for (let i = 0; i < d.length; i++) if (within[i] && d[i] > 0) d[i] = -d[i];
  return d;
}
// even the mesh out as Blur Attribute does: (p + w * sum of neighbours) / (1 + w * count), all at once (solids.relax)
function relaxSolid(solid, pos, named, scope, line) {
  if (!pos.length) fail(line, "relax needs how many rounds: `relax 10`, or `relax 10 strength 0.5`");
  const rounds = integer(pos[0], scope, "rounds", 0, 1000);
  const keep = String(named.keep ?? "").trim().toLowerCase();
  if (named.keep !== undefined && keep !== "size") fail(line, `relax keep ${keep}: the only thing relax can keep is \`size\`: \`relax 10 keep size\``);
  let v = Float64Array.from(solid.verts);
  const n = v.length / 3;
  let w = new Float64Array(n).fill(1);
  if (named.strength !== undefined) {
    const xs = new Float64Array(n), ys = new Float64Array(n), zs = new Float64Array(n);
    for (let i = 0; i < n; i++) { xs[i] = v[3 * i]; ys[i] = v[3 * i + 1]; zs[i] = v[3 * i + 2]; }
    w = Float64Array.from(broadcast(evaluate(named.strength, Object.assign({}, scope, { x: xs, y: ys, z: zs })), n));
  }
  for (let i = 0; i < n; i++) {
    if (!isFinite(w[i])) throw new ExprError("relax: the strength is not finite — check the maths");
    w[i] = Math.max(w[i], 0);
  }
  const seen = new Set(), edges = [];
  for (const poly of solid.polygons()) for (let k = 0; k < poly.length; k++) {
    const a = Math.min(poly[k], poly[(k + 1) % poly.length]), b = Math.max(poly[k], poly[(k + 1) % poly.length]);
    const key = a * 4294967296 + b;
    if (!seen.has(key)) { seen.add(key); edges.push(a, b); }
  }
  const deg = new Float64Array(n);
  for (const i of edges) deg[i] += 1;
  const evened = (v) => {
    const total = new Float64Array(3 * n);
    for (let e = 0; e < edges.length; e += 2) {
      const a = edges[e], b = edges[e + 1];
      for (let k = 0; k < 3; k++) { total[3 * a + k] += v[3 * b + k]; total[3 * b + k] += v[3 * a + k]; }
    }
    const next = new Float64Array(3 * n);
    for (let i = 0; i < n; i++) for (let k = 0; k < 3; k++) next[3 * i + k] = (v[3 * i + k] + w[i] * total[3 * i + k]) / (1 + w[i] * deg[i]);
    return next;
  };
  // keep size: half a step in, then the same half step back out (solids.relax, KEEP_STEP)
  const stepped = (v, by) => { const e = evened(v); for (let i = 0; i < e.length; i++) e[i] = v[i] + by * (e[i] - v[i]); return e; };
  for (let r = 0; r < rounds; r++) v = keep ? stepped(stepped(v, 0.5), -0.5) : evened(v);
  return new Solid(v, solid.quads, solid.tris, solid.ngons, solid.tags);
}
// the highest face of `solid` straight above or below each point, or -Infinity (solids.tops)
function tops(verts, solid) {
  const tris = trianglesOf(solid), n = verts.length / 3, out = new Float64Array(n).fill(-Infinity);
  const T = tris.length, lo = new Float64Array(2 * T), hi = new Float64Array(2 * T), det = new Float64Array(T);
  tris.forEach(([a, b, c], j) => {
    lo[2 * j] = Math.min(a[0], b[0], c[0]); hi[2 * j] = Math.max(a[0], b[0], c[0]);
    lo[2 * j + 1] = Math.min(a[1], b[1], c[1]); hi[2 * j + 1] = Math.max(a[1], b[1], c[1]);
    det[j] = (b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1]);
  });
  for (let i = 0; i < n; i++) {
    const x = verts[3 * i], y = verts[3 * i + 1];
    let best = -Infinity;
    for (let j = 0; j < T; j++) {
      if (!(Math.abs(det[j]) > 1e-30) || x < lo[2 * j] - 1e-12 || x > hi[2 * j] + 1e-12 || y < lo[2 * j + 1] - 1e-12 || y > hi[2 * j + 1] + 1e-12) continue;
      const [a, b, c] = tris[j], d = det[j];
      const w1 = ((x - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (y - a[1])) / d;
      const w2 = ((b[0] - a[0]) * (y - a[1]) - (x - a[0]) * (b[1] - a[1])) / d;
      if (w1 >= -1e-12 && w2 >= -1e-12 && w1 + w2 <= 1 + 1e-12) best = Math.max(best, a[2] + w1 * (b[2] - a[2]) + w2 * (c[2] - a[2]));
    }
    out[i] = best;
  }
  return out;
}
// a cloth laid over another part: start on what's under each vertex, then even the heights out
// and lift them back onto anything they sank into, `rounds` times (solids.drape)
function drapeSolid(solid, named, scope, others, line) {
  const names = String(named.onto ?? "").split(",").map((s) => s.trim());
  if (!names.every((s) => /^[A-Za-z_]\w*$/.test(s))) fail(line, "drape needs something to lie on: `drape onto table`, or `drape onto table, ball`");
  for (const name of names) if (!others.has(name)) fail(line, `drape onto ${name}: there is no part called '${name}' above this one (a part can only lie on parts written before it)`);
  const targets = [...new Set(names)].map((name) => others.get(name));
  // the highest of the targets under each point
  const highest = (points) => {
    const best = new Float64Array(points.length / 3).fill(-Infinity);
    for (const target of targets) { const t = tops(points, target); for (let i = 0; i < best.length; i++) best[i] = Math.max(best[i], t[i]); }
    return best;
  };
  const rounds = integer(named.rounds ?? 20, scope, "rounds", 0, 1000);
  const gap = number(named.gap ?? 0, scope, "gap");
  let floor = Infinity;
  if (named.floor !== undefined) floor = number(named.floor, scope, "floor");
  else for (const target of targets) for (let i = 2; i < target.verts.length; i += 3) floor = Math.min(floor, target.verts[i]);
  const v = Float64Array.from(solid.verts), n = v.length / 3;
  const seen = new Map(), edges = [], polys = solid.polygons();
  for (const poly of polys) for (let k = 0; k < poly.length; k++) {
    const a = Math.min(poly[k], poly[(k + 1) % poly.length]), b = Math.max(poly[k], poly[(k + 1) % poly.length]);
    const key = a * 4294967296 + b;
    if (!seen.has(key)) { seen.set(key, edges.length / 2); edges.push(a, b); }
  }
  // the support: high enough that no face round a vertex dips into the part (solids.drape_support)
  const tVert = highest(v);
  const mids = new Float64Array(3 * (edges.length / 2)), cents = new Float64Array(3 * polys.length);
  for (let e = 0; e < edges.length; e += 2) for (let k = 0; k < 3; k++) mids[3 * (e / 2) + k] = 0.5 * (v[3 * edges[e] + k] + v[3 * edges[e + 1] + k]);
  polys.forEach((poly, f) => { for (let k = 0; k < 3; k++) { let sum = 0; for (const i of poly) sum += v[3 * i + k]; cents[3 * f + k] = sum / poly.length; } });
  const tEdge = highest(mids), tFace = highest(cents), held = Float64Array.from(tVert);
  polys.forEach((poly, f) => {
    let high = tFace[f];
    for (let k = 0; k < poly.length; k++) {
      const a = Math.min(poly[k], poly[(k + 1) % poly.length]), b = Math.max(poly[k], poly[(k + 1) % poly.length]);
      high = Math.max(high, tVert[poly[k]], tEdge[seen.get(a * 4294967296 + b)]);
    }
    for (const i of poly) held[i] = Math.max(held[i], high);
  });
  const support = new Float64Array(n);
  for (let i = 0; i < n; i++) support[i] = Math.max(held[i] + gap, floor);
  const deg = new Float64Array(n);
  for (const i of edges) deg[i] += 1;
  let z = Float64Array.from(support);
  for (let r = 0; r < rounds; r++) {
    const total = new Float64Array(n);
    for (let e = 0; e < edges.length; e += 2) { total[edges[e]] += z[edges[e + 1]]; total[edges[e + 1]] += z[edges[e]]; }
    const next = new Float64Array(n);
    for (let i = 0; i < n; i++) next[i] = Math.max((z[i] + total[i]) / (1 + deg[i]), support[i]);
    z = next;
  }
  for (let i = 0; i < n; i++) v[3 * i + 2] = z[i];
  return new Solid(v, solid.quads, solid.tris, solid.ngons, solid.tags);
}
function displaceMaths(text, others, line) {
  const needed = [];
  text = text.replace(/\b(signed_distance|distance)\s*\(\s*([A-Za-z_]\w*)\s*\)/g, (_m, kind, name) => {
    if (!others.has(name)) fail(line, `${kind}(${name}): there is no part called '${name}' above this one (a part can measure the distance to parts written before it)`);
    if (kind === "signed_distance" && !isClosed(others.get(name))) fail(line, `signed_distance(${name}): '${name}' is open, so it has no inside; use distance(${name})`);
    if (!needed.some(([k, n]) => k === kind && n === name)) needed.push([kind, name]);
    return `_${kind}_${name}`;
  });
  if (/\b(signed_)?distance\s*\(/.test(text)) fail(line, "distance takes the name of a part: `distance(handle)`");
  return [text, needed];
}
function displaceSolid(solid, pos, named, scope, others, line) {
  if (!pos.length) fail(line, "displace needs an amount, as maths of x, y and z: `displace 0.002 * noise(x * 40, y * 40, z * 40)`");
  const [text, needed] = displaceMaths(pos.join(", "), others, line);
  if (named.refine !== undefined) solid = subdivide(solid, integer(named.refine, scope, "refine", 0, 6));
  const v = solid.verts, n = v.length / 3;
  const xs = new Float64Array(n), ys = new Float64Array(n), zs = new Float64Array(n);
  for (let i = 0; i < n; i++) { xs[i] = v[3 * i]; ys[i] = v[3 * i + 1]; zs[i] = v[3 * i + 2]; }
  const names = Object.assign({}, scope, { x: xs, y: ys, z: zs });
  for (const [kind, other] of needed) names[`_${kind}_${other}`] = (kind === "distance" ? distanceTo : signedDistanceTo)(v, others.get(other));
  const amounts = broadcast(evaluate(text, names), n);
  const normals = vertexNormals(solid), moved = new Float64Array(v.length);
  for (let i = 0; i < n; i++) {
    if (!isFinite(amounts[i])) throw new ExprError("displace produced values that are not finite — check the maths");
    for (let k = 0; k < 3; k++) moved[3 * i + k] = v[3 * i + k] + normals[3 * i + k] * amounts[i];
  }
  const out = new Solid(moved, solid.quads, solid.tris, solid.ngons, solid.tags);
  return out;
}

// a closed outline moved inward by `distance`, corner by corner along the bisector (solids.inset)
function inset(points, distance) {
  const n = points.length;
  let area = 0;
  for (let i = 0; i < n; i++) { const j = (i + 1) % n; area += points[i][0] * points[j][1] - points[j][0] * points[i][1]; }
  const turn = area > 0 ? 1 : -1;
  return points.map((b, i) => {
    const a = points[(i - 1 + n) % n], c = points[(i + 1) % n];
    const e1x = b[0] - a[0], e1y = b[1] - a[1], e2x = c[0] - b[0], e2y = c[1] - b[1];
    const l1 = Math.sqrt(e1x * e1x + e1y * e1y), l2 = Math.sqrt(e2x * e2x + e2y * e2y);
    const n1x = -e1y / l1 * turn, n1y = e1x / l1 * turn, n2x = -e2y / l2 * turn, n2y = e2x / l2 * turn;
    const k = 1 + n1x * n2x + n1y * n2y;
    if (k < 1e-6) throw new ExprError("the outline turns back on itself, so it can't be rounded");
    return [b[0] + (n1x + n2x) / k * distance, b[1] + (n1y + n2y) / k * distance];
  });
}
function roundedRings(points, depth, radius, steps, middle) {
  const length = Math.abs(depth), sign = depth >= 0 ? 1 : -1;
  if (radius * 2 > length * (1 + 1e-9)) throw new ExprError(`round ${radius} is more than half the depth (${length})`);
  const deepest = inset(points, radius);
  for (let i = 0; i < points.length; i++) {
    const j = (i + 1) % points.length;
    const ox = points[j][0] - points[i][0], oy = points[j][1] - points[i][1], nx = deepest[j][0] - deepest[i][0], ny = deepest[j][1] - deepest[i][1];
    if (ox * nx + oy * ny <= 1e-12 * (ox * ox + oy * oy))
      throw new ExprError(`round ${radius} is too big for this outline: a side would shrink to nothing (make the round smaller or the outline bigger)`);
  }
  const levels = [];
  for (let k = 0; k <= steps; k++) { const a = (Math.PI / 2) * k / steps; levels.push([radius * (1 - Math.cos(a)), radius * (1 - Math.sin(a))]); }
  const flat = length - 2 * radius;
  if (flat > 1e-12 * length) for (let k = 1; k < middle; k++) levels.push([radius + flat * k / middle, 0]);
  for (let k = steps; k >= 0; k--) {
    const a = (Math.PI / 2) * k / steps, z = length - radius * (1 - Math.cos(a));
    if (levels.length && Math.abs(z - levels[levels.length - 1][0]) <= 1e-12 * length) continue;
    levels.push([z, radius * (1 - Math.sin(a))]);
  }
  return levels.map(([z, d]) => [z * sign, d > 0 ? inset(points, d) : points]);
}

function extrude(profile, depth = 1, steps = 1, axis = "z", cap = true, taper = 1, round = 0, roundSteps = 4) {
  const { points, names } = profile.finishFull();
  steps = Math.max(1, Math.trunc(steps));
  if (round > 0) {
    if (Math.abs(taper - 1) > 1e-12) throw new ExprError("an extrude can taper or round its ends, not both");
    if (!profile.closed) throw new ExprError("rounding the ends needs a closed profile (end it with `close`)");
    const rings = roundedRings(points, depth, round, Math.max(1, Math.trunc(roundSteps)), steps), n = points.length;
    checkSize(rings.length, n);
    const raw = new Float64Array(rings.length * n * 3);
    rings.forEach(([z, ring], r) => ring.forEach((p, j) => { const o = 3 * (r * n + j); raw[o] = p[0]; raw[o + 1] = p[1]; raw[o + 2] = z; }));
    const solid = new Solid(orient(raw, axis), stitch(rings.length, n, false, true), [], [], namesTraced(names, rings.length, n, false));
    if (cap) { addCap(solid, range(n), false); addCap(solid, range(n, (rings.length - 1) * n), true); }
    return orientOutward(solid);
  }
  const rings = steps + 1, n = points.length;
  checkSize(rings, n);
  const t = linspace(0, 1, rings), raw = new Float64Array(rings * n * 3);
  for (let r = 0; r < rings; r++) {
    const s = 1 + (taper - 1) * t[r];
    for (let j = 0; j < n; j++) {
      const o = 3 * (r * n + j);
      raw[o] = points[j][0] * s; raw[o + 1] = points[j][1] * s; raw[o + 2] = t[r] * depth;
    }
  }
  let solid = new Solid(orient(raw, axis), stitch(rings, n, false, profile.closed), [], [], namesTraced(names, rings, n, false));
  if (cap && profile.closed) addEndCaps(solid, rings, n);
  if (Math.abs(taper) < 1e-12) {
    const last = (rings - 1) * n, remap = Int32Array.from(range(solid.verts.length / 3));
    for (let j = 0; j < n; j++) remap[last + j] = last;
    solid = weld(solid, remap);
  }
  return orientOutward(solid);
}

const sub3 = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const cross3 = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const dot3 = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const scale3 = (a, s) => [a[0] * s, a[1] * s, a[2] * s];
const norm3 = (a) => Math.hypot(a[0], a[1], a[2]);
function rotateAbout(v, axis, angle) {
  const c = Math.cos(angle), s = Math.sin(angle), cr = cross3(axis, v), d = dot3(axis, v) * (1 - c);
  return [v[0] * c + cr[0] * s + axis[0] * d, v[1] * c + cr[1] * s + axis[1] * d, v[2] * c + cr[2] * s + axis[2] * d];
}
// Parallel-transport frames; on a closed path the turn left over after going round is
// spread evenly so the ends meet (as solids.py does).
function frames(points, closed = false) {
  const n = points.length, tan = new Array(n);
  if (closed) {
    for (let i = 0; i < n; i++) tan[i] = sub3(points[(i + 1) % n], points[(i - 1 + n) % n]);
  } else {
    tan[0] = sub3(points[1], points[0]);
    tan[n - 1] = sub3(points[n - 1], points[n - 2]);
    for (let i = 1; i < n - 1; i++) tan[i] = sub3(points[i + 1], points[i - 1]);
  }
  for (let i = 0; i < n; i++) tan[i] = scale3(tan[i], 1 / Math.max(norm3(tan[i]), 1e-12));
  let seed = [0, 0, 1];
  if (Math.abs(dot3(seed, tan[0])) > 0.9) seed = [1, 0, 0];
  const normal = new Array(n), first = cross3(seed, tan[0]);
  normal[0] = scale3(first, 1 / Math.max(norm3(first), 1e-12));
  const carry = (prev, t0, t1) => {
    const cr = cross3(t0, t1), len = norm3(cr);
    let nrm = len < 1e-9 ? prev.slice() : rotateAbout(prev, scale3(cr, 1 / len), Math.atan2(len, dot3(t0, t1)));
    nrm = sub3(nrm, scale3(t1, dot3(nrm, t1)));
    return scale3(nrm, 1 / Math.max(norm3(nrm), 1e-12));
  };
  for (let i = 1; i < n; i++) normal[i] = carry(normal[i - 1], tan[i - 1], tan[i]);
  if (closed) {
    const back = carry(normal[n - 1], tan[n - 1], tan[0]);
    const phi = Math.atan2(dot3(cross3(back, normal[0]), tan[0]), dot3(back, normal[0]));
    for (let i = 1; i < n; i++) normal[i] = rotateAbout(normal[i], tan[i], phi * i / n);
  }
  return [tan, normal, tan.map((t, i) => cross3(t, normal[i]))];
}

function isClosedPath(spine) {
  if (spine.length < 4) return false;
  let size = 0;
  for (let k = 0; k < 3; k++) {
    let lo = Infinity, hi = -Infinity;
    for (const p of spine) { lo = Math.min(lo, p[k]); hi = Math.max(hi, p[k]); }
    size = Math.max(size, hi - lo);
  }
  return norm3(sub3(spine[spine.length - 1], spine[0])) <= 1e-6 * Math.max(size, 1e-3);
}

// A path that ends where it starts becomes a closed loop with no end caps.
function sweep(profile, path, twist = 0, scaleEnd = 1, cap = true) {
  const { points, names } = profile.finishFull();
  let spine = path.finish();
  const loop = isClosedPath(spine) && Math.abs(scaleEnd - 1) < 1e-9;
  if (loop) spine = spine.slice(0, -1);
  const rings = spine.length, n = points.length;
  checkSize(rings, n);
  const [, normal, binormal] = frames(spine, loop);
  const steps = loop ? Array.from({ length: rings }, (_, r) => r / rings) : linspace(0, 1, rings);
  const raw = new Float64Array(rings * n * 3);
  for (let r = 0; r < rings; r++) {
    const a = twist * Math.PI / 180 * steps[r], s = 1 + (scaleEnd - 1) * steps[r];
    const ca = Math.cos(a), sa = Math.sin(a);
    for (let j = 0; j < n; j++) {
      const px = points[j][0], py = points[j][1];
      const rx = (px * ca - py * sa) * s, ry = (px * sa + py * ca) * s;
      const o = 3 * (r * n + j);
      for (let k = 0; k < 3; k++) raw[o + k] = spine[r][k] + rx * normal[r][k] + ry * binormal[r][k];
    }
  }
  const solid = new Solid(raw, stitch(rings, n, loop, profile.closed), [], [], namesTraced(names, rings, n, loop));
  if (cap && profile.closed && !loop) addEndCaps(solid, rings, n);
  return orientOutward(solid);
}

function interp(x, xp, fp) {
  if (x <= xp[0]) return fp[0];
  if (x >= xp[xp.length - 1]) return fp[fp.length - 1];
  let lo = 0, hi = xp.length - 1;
  while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (xp[mid] <= x) lo = mid; else hi = mid; }
  const span = xp[hi] - xp[lo];
  return span === 0 ? fp[hi] : fp[lo] + (fp[hi] - fp[lo]) * (x - xp[lo]) / span;
}
function resample(points, count, closed) {
  const loop = closed ? points.concat([points[0]]) : points;
  const along = cumulative(loop), total = along[along.length - 1];
  if (total < 1e-12) throw new ExprError("a profile in a loft has no length");
  const want = linspace(0, total, count, !closed), xs = loop.map((p) => p[0]), ys = loop.map((p) => p[1]);
  return Array.from(want, (w) => [interp(w, along, xs), interp(w, along, ys)]);
}
// like resample, but every corner lands on a sample; [points, isCorner]
function resampleCorners(points, sharp, count, closed) {
  const real = new Set(points.map((_, i) => i).filter((i) => sharp[i]));
  const cornerSet = new Set(real); cornerSet.add(0); if (!closed) cornerSet.add(points.length - 1);
  const cs = Array.from(cornerSet).sort((a, b) => a - b);
  if (!real.size || cs.length > count) return [resample(points, count, closed), new Array(count).fill(false)];
  const loop = closed ? points.concat([points[0]]) : points;
  const along = cumulative(loop), total = along[along.length - 1];
  if (total < 1e-12) throw new ExprError("a profile in a loft has no length");
  const stops = cs.map((c) => along[c]);
  const spans = closed
    ? stops.map((s, k) => [s, stops[(k + 1) % stops.length] + (k === stops.length - 1 ? total : 0)])
    : stops.slice(0, -1).map((s, k) => [s, stops[k + 1]]);
  const free = count - cs.length;
  const lengths = spans.map(([a, b]) => b - a);
  const sum = lengths.reduce((x, y) => x + y, 0) || 1;
  const share = lengths.map((l) => l / sum * free);
  const extra = share.map((x) => Math.floor(x));
  const order = share.map((x, k) => k).sort((p, q) => -(share[p] - extra[p]) - -(share[q] - extra[q]));
  let left = free - extra.reduce((x, y) => x + y, 0);
  for (const k of order) { if (left <= 0) break; extra[k] += 1; left--; }
  const want = [], isCorner = [];
  spans.forEach(([a, b], k) => {
    for (let m = 0; m <= extra[k]; m++) { want.push(a + (b - a) * m / (extra[k] + 1)); isCorner.push(m === 0 && real.has(cs[k])); }
  });
  if (!closed) { want.push(stops[stops.length - 1]); isCorner.push(real.has(cs[cs.length - 1])); }
  const xs = loop.map((p) => p[0]), ys = loop.map((p) => p[1]);
  const pts = want.map((w0) => { const w = closed ? w0 - total * Math.floor(w0 / total) : w0; return [interp(w, along, xs), interp(w, along, ys)]; });
  return [pts, isCorner];
}
function signedArea(pts) {
  let total = 0;
  for (let i = 0; i < pts.length; i++) { const j = (i + 1) % pts.length; total += pts[i][0] * pts[j][1] - pts[j][0] * pts[i][1]; }
  return 0.5 * total;
}
const roll = (arr, k) => { const n = arr.length; return arr.map((_, i) => arr[(((i + k) % n) + n) % n]); };
function alignLoopRows(sampled) {
  const out = [sampled[0]];
  const sign = Math.sign(signedArea(sampled[0][0]) || 1) || 1;
  const normal = (pts) => {
    const n = pts.length;
    let cx = 0, cy = 0;
    for (const p of pts) cx += p[0];
    for (const p of pts) cy += p[1];
    cx /= n; cy /= n;
    const c = pts.map((p) => [p[0] - cx, p[1] - cy]);
    let ss = 0;
    for (const [x, y] of c) ss += x * x + y * y;
    const scale = Math.sqrt(ss / n) || 1;
    return c.map(([x, y]) => [x / scale, y / scale]);
  };
  for (let [pts, crn] of sampled.slice(1)) {
    const area = signedArea(pts);
    if ((Math.sign(area || sign) || sign) !== sign) { pts = roll(pts.slice().reverse(), -1); crn = roll(crn.slice().reverse(), -1); }
    const a = normal(out[out.length - 1][0]), b = normal(pts), n = b.length;
    const cost = [];
    for (let k = 0; k < n; k++) {
      let total = 0;
      for (let i = 0; i < n; i++) { const dx = a[i][0] - b[(i + k) % n][0], dy = a[i][1] - b[(i + k) % n][1]; total += dx * dx + dy * dy; }
      cost.push(total);
    }
    const best = Math.min(...cost);
    const k = cost.findIndex((c) => c <= best * (1 + 1e-9) + 1e-15);
    out.push([roll(pts, k), roll(crn, k)]);
  }
  return out;
}
function loft(profiles, steps = 1, cap = true, axis = "z") {
  if (profiles.length < 2) throw new ExprError("a loft needs at least two profiles");
  const closed = profiles[0].closed;
  if (profiles.some((p) => p.closed !== closed)) throw new ExprError("every profile in a loft must be open, or every one closed");
  const shapes = profiles.map((p) => p.finishFull());
  const count = Math.max(...shapes.map((s) => s.points.length));
  let sampled = shapes.map((s) => resampleCorners(s.points, s.sharp, count, closed));
  if (closed) sampled = alignLoopRows(sampled);
  const rows = sampled.map((s) => s[0]);
  const heights = Array.from(linspace(0, 1, rows.length));
  steps = Math.max(1, Math.trunc(steps));
  const rings = [], levels = [];
  for (let i = 0; i < rows.length - 1; i++)
    for (let k = 0; k < (i < rows.length - 2 ? steps : steps + 1); k++) {
      const f = k / steps;
      rings.push(rows[i].map((p, j) => [p[0] * (1 - f) + rows[i + 1][j][0] * f, p[1] * (1 - f) + rows[i + 1][j][1] * f]));
      levels.push(heights[i] * (1 - f) + heights[i + 1] * f);
    }
  checkSize(rings.length, count);
  const raw = new Float64Array(rings.length * count * 3);
  rings.forEach((ring, r) => ring.forEach((p, j) => { const o = 3 * (r * count + j); raw[o] = p[0]; raw[o + 1] = p[1]; raw[o + 2] = levels[r]; }));
  const solid = new Solid(orient(raw, axis), stitch(rings.length, count, false, closed), [], [], []);
  if (cap && closed) {
    addCap(solid, range(count), false);
    addCap(solid, range(count, (rings.length - 1) * count), true);
  }
  return orientOutward(solid);
}

function shell(profile, thickness) {
  const points = profile.finish();
  if (profile.closed) throw new ExprError("shell works on an open profile; a closed one is already a solid");
  if (Math.abs(thickness) < 1e-9) throw new ExprError("shell needs a thickness");
  const n = points.length, normals = points.map(() => [0, 0]);
  for (let i = 0; i < n - 1; i++) {
    let sx = points[i + 1][0] - points[i][0], sy = points[i + 1][1] - points[i][1];
    const len = Math.max(Math.hypot(sx, sy), 1e-12);
    sx /= len; sy /= len;
    normals[i][0] += -sy; normals[i][1] += sx;
    normals[i + 1][0] += -sy; normals[i + 1][1] += sx;
  }
  const outer = points.map((p, i) => {
    const len = Math.max(Math.hypot(normals[i][0], normals[i][1]), 1e-12);
    return [p[0] + normals[i][0] / len * thickness, p[1] + normals[i][1] / len * thickness];
  });
  const shelled = new Profile();
  shelled.points = points.map((p) => p.slice()).concat(outer.reverse());
  shelled.hard = shelled.points.map(() => false);
  shelled.hard[0] = shelled.hard[n - 1] = shelled.hard[n] = shelled.hard[shelled.hard.length - 1] = true;
  shelled.names = shelled.points.map(() => null);
  shelled.closed = true;
  shelled.keep = profile.keep;
  return shelled;
}

function join(solids) {
  solids = solids.filter((s) => s && !s.empty);
  if (!solids.length) return new Solid([], [], [], [], []);
  const verts = [], quads = [], tris = [], ngons = [], tags = new Map();
  let offset = 0;
  for (const s of solids) {
    for (const v of s.verts) verts.push(v);
    for (const q of s.quads) quads.push(q + offset);
    for (const t of s.tris) tris.push(t + offset);
    for (const g of s.ngons) ngons.push(Array.from(g, (v) => v + offset));
    for (const [name, pairs] of s.tags) {
      if (!tags.has(name)) tags.set(name, []);
      for (const [a, b] of pairs) tags.get(name).push([a + offset, b + offset]);
    }
    offset += s.verts.length / 3;
  }
  return new Solid(verts, quads, tris, ngons, tags);
}

function transform(solid, move = [0, 0, 0], rotate = [0, 0, 0], scale = [1, 1, 1]) {
  const v = Float64Array.from(solid.verts);
  for (let i = 0; i < v.length; i += 3) for (let k = 0; k < 3; k++) v[i + k] *= scale[k];
  const angles = rotate.map((a) => number(a, null, "rotation") * Math.PI / 180);
  [[angles[0], 1, 2], [angles[1], 2, 0], [angles[2], 0, 1]].forEach(([angle, a, b]) => {
    if (Math.abs(angle) < 1e-12) return;
    const c = Math.cos(angle), s = Math.sin(angle);
    for (let i = 0; i < v.length; i += 3) { const x = v[i + a], y = v[i + b]; v[i + a] = x * c - y * s; v[i + b] = x * s + y * c; }
  });
  for (let i = 0; i < v.length; i += 3) for (let k = 0; k < 3; k++) v[i + k] += move[k];
  const out = new Solid(v, solid.quads, solid.tris, solid.ngons, solid.tags);
  return scale[0] * scale[1] * scale[2] < 0 ? flipped(out) : out;
}

function array(solid, count, move = [0, 0, 0], around = null) {
  count = Math.trunc(count);
  if (count < 1) throw new ExprError("an array needs a count of at least 1");
  const each = solid.faceCount;
  if (count * Math.max(each, 1) > MAX_FACES) throw new ExprError(`${count} copies would be about ${count * each} faces`);
  const copies = [];
  for (let i = 0; i < count; i++) {
    if (around !== null && around !== undefined) {
      const a = String(around).toLowerCase(), turn = 360 * i / count;
      copies.push(transform(solid, [0, 0, 0], a === "z" ? [0, 0, turn] : a === "x" ? [turn, 0, 0] : [0, turn, 0]));
    } else {
      copies.push(transform(solid, move.map((m) => m * i), [0, 0, 0], [1, 1, 1]));
    }
  }
  return join(copies);
}
function place(solid, positions) {
  if (!positions.length) throw new ExprError("`at` needs at least one position");
  const each = solid.faceCount;
  if (positions.length * Math.max(each, 1) > MAX_FACES) throw new ExprError(`${positions.length} copies would be about ${positions.length * each} faces`);
  return join(positions.map((p) => transform(solid, p)));
}
function mirror(solid, axes) {
  let out = [solid];
  for (const axis of String(axes).toLowerCase()) {
    if (!"xyz".includes(axis)) throw new ExprError(`mirror takes x, y or z (got '${axis}')`);
    const flip = ["x", "y", "z"].map((a) => (a === axis ? -1 : 1));
    out = out.concat(out.map((s) => transform(s, [0, 0, 0], [0, 0, 0], flip)));
  }
  return join(out);
}

// ---- the language -------------------------------------------------------------------------

const SINGLE_WORD = new Set(["axis", "around", "clockwise", "cap", "as"]);
const KEYWORDS = {
  move: ["as", "round", "chamfer"], line: ["as", "round", "chamfer"], arc: ["radius", "steps", "clockwise", "as"], curve: ["x", "y", "z", "steps", "as"],
  follow: ["from", "to", "steps", "as"], spline: ["steps", "as"], repeat: [], surface: ["around", "along", "cap"], displace: ["refine"], relax: ["strength", "keep"], drape: ["onto", "rounds", "gap", "floor"],
  helix: ["radius", "pitch", "turns", "steps", "start"],
  revolve: ["segments", "degrees", "angle", "axis", "cap"], extrude: ["depth", "steps", "axis", "taper", "cap", "round"],
  sweep: ["twist", "scale", "cap"], loft: ["steps", "axis", "cap"],
  translate: ["x", "y", "z"], rotate: ["x", "y", "z"], scale: ["x", "y", "z"],
  array: ["count", "around", "x", "y", "z"], shell: ["thickness"], smooth: [], close: [],
  bevel: ["width", "segments", "shape", "angle"], at: [], mirror: [],
};
const PART_MODES = ["add", "subtract", "intersect"];
const PROFILE_WORDS = ["move", "line", "arc", "curve", "follow", "spline", "repeat", "close", "shell"];
const PATH_WORDS = ["move", "line", "curve", "follow", "spline", "repeat", "helix"];
const REPEAT_WORDS = ["move", "line", "arc", "curve", "follow", "spline", "repeat", "helix"];
// `repeat k n` -> [name, count expression]
function repeatHeader(rest, line) {
  const m = /^\s*([A-Za-z_]\w*)\s+(.+)$/.exec(String(rest));
  if (!m) fail(line, "repeat needs a name and how many times: `repeat k teeth` runs the lines indented under it with k = 0, 1, ... teeth - 1");
  return [m[1], m[2].trim()];
}
// what a profile or path command is known by in the plan: its line, or its line and repeat rounds
const opKey = (line, rounds) => (rounds.length ? `${line}@${rounds.join(".")}` : line);
const lineOf = (key) => String(key).split("@")[0];
const SOLID_WORDS = ["revolve", "extrude", "sweep", "loft", "surface", "displace", "relax", "drape", "translate", "rotate", "scale", "array", "smooth", "bevel", "at", "mirror", "color", "roughness", "metal"];
// how a part looks; these change no geometry, so this build only checks them and moves on
const LOOK_WORDS = ["color", "roughness", "metal"];
const DETAIL_PRESETS = { draft: 0.003, normal: 0.001, fine: 0.0003 };
const CLASSIC = { segments: 48, arc: 12, curve: 24, path: 32 };
const DRAFT = { segments: 8, arc: 2, curve: 8, path: 8, round: 2, spline: 8, around: 8, along: 4 };
const SELECTORS = ["all", "sharp", "vertical", "horizontal", "top", "bottom", "convex", "concave", "cap", "cut", "join"];
const AFTER_BOOLEANS = ["cut", "join"];
const RESERVED = ["t", "pi", "tau", "e"];

const fail = (line, message) => { throw new ShapeError(`line ${line}: ${message}`); };
function commas(text) {          // split at commas outside brackets: `atan2(a, b), 0` is two
  const out = [];
  let depth = 0, start = 0;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (ch === "(") depth++;
    else if (ch === ")") depth--;
    else if (ch === "," && depth === 0) { out.push(text.slice(start, i)); start = i + 1; }
  }
  out.push(text.slice(start));
  return out.map((p) => p.trim()).filter(Boolean);
}
const yes = (v, dflt) => !["0", "no", "false"].includes(String(v === undefined ? dflt : v).toLowerCase());

function splitArgs(text, keywords = []) {
  text = text.trim();
  if (!text) return [[], {}];
  const wanted = new Set(keywords.map((k) => k.toLowerCase()));
  if (!wanted.size) return [commas(text), {}];
  const found = [];
  let depth = 0, skipTo = 0, ignoreAt = -1;
  const re = /[()]|[A-Za-z_]\w*/g;
  let m;
  while ((m = re.exec(text))) {
    const token = m[0], start = m.index, end = start + token.length;
    if (token === "(") { depth++; continue; }
    if (token === ")") { depth--; continue; }
    if (start === ignoreAt) { ignoreAt = -1; continue; }
    const before = text.slice(0, start).trimEnd();
    if (depth || start < skipTo || !wanted.has(token.toLowerCase()) || (before && "+-*/%,=(".includes(before[before.length - 1]))) continue;
    const word = token.toLowerCase();
    const equals = /^\s*=\s*/.exec(text.slice(end));
    const valueStart = end + (equals ? equals[0].length : 0);
    if (SINGLE_WORD.has(word)) {
      const single = /^\s*(\S+)/.exec(text.slice(valueStart));
      if (!single) continue;
      found.push([start, word, single[1].replace(/^,+|,+$/g, "")]);
      skipTo = valueStart + single[0].length;
    } else {
      found.push([start, word, valueStart]);
      ignoreAt = valueStart + /^\s*/.exec(text.slice(valueStart))[0].length;
    }
  }
  const named = {}, ends = found.slice(1).map((f) => f[0]).concat([text.length]);
  found.forEach(([start, word, value], k) => {
    named[word] = typeof value === "string" ? value : text.slice(value, ends[k]).trim().replace(/,+$/, "").trim();
  });
  const head = found.length ? text.slice(0, found[0][0]).trim().replace(/,+$/, "") : text;
  return [head ? commas(head) : [], named];
}

// `(1, 2, 3), (a, sin(b), c)` -> [["1","2","3"], ["a","sin(b)","c"]]; a bare `1, 2, 3` is one group
function groups(text) {
  text = text.trim();
  const topSplit = (t) => {
    const out = []; let depth = 0, start = 0;
    for (let i = 0; i < t.length; i++) {
      const ch = t[i];
      if (ch === "(") depth++; else if (ch === ")") depth--;
      else if (ch === "," && depth === 0) { out.push(t.slice(start, i)); start = i + 1; }
    }
    out.push(t.slice(start));
    return out.filter((p) => p.trim()).map((p) => p.trim());
  };
  if (!text.includes("(") || !text.startsWith("(")) return text ? [topSplit(text)] : [];
  const out = [];
  let depth = 0, start = 0, current = [], inside = false;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (ch === "(") { depth++; if (depth === 1) { start = i + 1; current = []; inside = true; continue; } }
    else if (ch === ")") { depth--; if (depth === 0 && inside) { current.push(text.slice(start, i).trim()); out.push(current); inside = false; continue; } }
    else if (ch === "," && depth === 1) { current.push(text.slice(start, i).trim()); start = i + 1; }
  }
  if (depth !== 0) throw new ExprError("the brackets don't match");
  return out;
}

// Three numbers from `x, y, z` (or one positional number meaning all three, as in
// `scale 2`), or from named components (`rotate x 90`, `translate y 1 z 2`), where the
// ones left out keep the default (0 for moves and turns, 1 for scale).
function vector(positional, named, scope, dflt, line) {
  if (positional.length) {
    if (positional.length === 1) { const v = number(positional[0], scope, "value"); return [v, v, v]; }
    if (positional.length !== 3) fail(line, `expected three numbers, got ${positional.length}`);
    return positional.map((b) => number(b, scope, "value"));
  }
  const keys = ["x", "y", "z"];
  if (!keys.some((k) => named[k] !== undefined && named[k] !== null)) return dflt.slice();
  return keys.map((k, i) => (named[k] !== undefined && named[k] !== null ? number(named[k], scope, k) : dflt[i]));
}

function wrapLine(line, fn) {
  try { return fn(); } catch (e) {
    if (e instanceof ShapeError) throw e;
    if (e instanceof ExprError) fail(line, e.message);
    throw e;
  }
}

// How finely each curve, arc and revolve without a count is cut: worked out once at the
// defaults ("plan"), then read back ("use") so topology stays put as sliders move.
class Resolution {
  constructor(mode, tolerance, plan) { this.mode = mode; this.tolerance = tolerance; this.plan = plan || new Map(); this.chosen = []; }
  lookup(line, kind) {
    if (this.mode === "draft") return kind === "curve" || kind === "path" || kind === "spline" ? linspace(0, 1, DRAFT[kind] + 1) : DRAFT[kind];
    if (this.mode === "use" && this.plan.has(line)) return this.plan.get(line);
    return null;
  }
  record(line, kind, value) {
    if (this.mode !== "plan") return;
    this.plan.set(line, value);
    this.chosen.push([line, kind, value instanceof Float64Array ? value.length - 1 : value]);
  }
}

function pointName(named, line) {
  const name = named.as;
  if (name === undefined) return null;
  if (!/^[A-Za-z_]\w*$/.test(name)) fail(line, `'${name}' can't name an edge: use letters, digits and _`);
  if (SELECTORS.includes(name)) fail(line, `'${name}' already means something; pick another name`);
  return name;
}

function bevelOptions(rest, scope, line) {
  const [pos, named] = splitArgs(rest, KEYWORDS.bevel);
  let head = pos.join(", ");
  const select = [];
  for (;;) {
    const m = /^\s*([A-Za-z_]\w*)\b([\s\S]*)$/.exec(head);
    if (!m) break;
    const token = m[1], remainder = m[2];
    if (token in scope || token in FN || token in CONSTANTS || token === "t" || /^\s*[(*/+\-%]/.test(remainder)) break;
    select.push(token); head = remainder;
  }
  const width = head.trim() || named.width;
  if (!width) fail(line, "bevel needs a width, e.g. `bevel 0.002 segments 2` or `bevel vertical 0.002`");
  return wrapLine(line, () => ({ width: number(width, scope, "bevel width"),
    segments: integer(named.segments ?? 2, scope, "segments", 1, 64), angle: number(named.angle ?? 30, scope, "angle"),
    select: select.filter((s) => s !== "all"), line }));
}
function checkSelectors(bevel, allowed) {
  const unknown = bevel.select.filter((s) => !allowed.has(s));
  if (unknown.length) fail(bevel.line, `no edges are called '${unknown[0]}'`);
}

function buildProfile(ops, scope, res = null, share = 1) {
  let p = new Profile();
  const tolerance = res && res.tolerance !== null ? res.tolerance * share : null;
  const roundSteps = (line, radius, angle) => {
    if (!res) return null;
    const key = "round:" + line;
    let steps = res.lookup(key, "round");
    if (steps === null) steps = circleSteps(radius, angle, tolerance);
    res.record(key, "round", steps);
    return steps;
  };
  const corners = (profile, line) => {
    try { return profile.applyCorners(roundSteps); } catch (e) {
      if (e instanceof ShapeError) throw e;
      if (e instanceof ExprError) { if (/^line \d+:/.test(e.message)) throw new ShapeError(e.message); fail(line, e.message); }
      throw e;
    }
  };
  const curveOf = (xe, ye, named, sc, line, key) => {
    if (named.steps !== undefined || !res) p.curve(xe, ye, integer(named.steps ?? CLASSIC.curve, sc, "steps", 1, 4096), sc, pointName(named, line));
    else {
      p.curve(xe, ye, null, sc, pointName(named, line), res.lookup(key, "curve"), tolerance);
      res.record(key, "curve", p.chosen);
    }
  };
  const run = (list, sc, rounds) => {
    for (const [word, rest, line, body] of list) {
      if (word === "keep") { p.keep = true; continue; }
      const key = opKey(line, rounds);
      if (word === "repeat") {
        const [name, count] = repeatHeader(rest, line);
        const times = wrapLine(line, () => integer(count, sc, "repeat count", 0, 4096));
        for (let i = 0; i < times; i++) run(body, Object.assign({}, sc, { [name]: i }), rounds.concat([i]));
        continue;
      }
      const [pos, named] = splitArgs(rest, KEYWORDS[word] || []);
      wrapLine(line, () => {
        if (word === "shell") {
          const value = pos.length ? pos[0] : named.thickness;
          if (value === undefined) fail(line, "shell needs a thickness, e.g. `shell 0.004`");
          p = shell(corners(p, line), number(value, sc, "thickness"));
        } else if (word === "close") p.close();
        else if (word === "move" || word === "line") {
          if (pos.length !== 2) fail(line, `'${word}' needs two numbers: \`${word} x, y\``);
          const [x, y] = pos.map((v) => number(v, sc, word));
          let corner = null;
          for (const kind of ["round", "chamfer"]) if (named[kind] !== undefined) {
            if (corner) fail(line, "a corner can be rounded or chamfered, not both");
            corner = [kind, number(named[kind], sc, kind), key];
          }
          word === "move" ? p.move(x, y, pointName(named, line), corner) : p.line(x, y, pointName(named, line), corner);
        } else if (word === "arc") {
          if (pos.length !== 2) fail(line, "'arc' needs `arc x, y radius r`");
          if (named.radius === undefined) fail(line, "'arc' needs a radius, e.g. `arc 0.1, 0.02 radius 0.014`");
          const [x, y] = pos.map((v) => number(v, sc, "arc"));
          const steps = named.steps !== undefined || !res ? integer(named.steps ?? CLASSIC.arc, sc, "steps", 2, 4096) : res.lookup(key, "arc");
          p.arc(x, y, number(named.radius, sc, "radius"), steps,
                ["1", "true", "yes"].includes(String(named.clockwise ?? "").toLowerCase()), pointName(named, line), tolerance);
          if (res && named.steps === undefined) res.record(key, "arc", p.chosen);
        } else if (word === "curve") {
          if (named.x === undefined || named.y === undefined) fail(line, "'curve' needs x and y, e.g. `curve x = r*t  y = h*t  steps 24`");
          curveOf(named.x, named.y, named, sc, line, key);
        } else if (word === "follow") {
          const call = followCall(pos, named, line);
          curveOf(`(${call})[0]`, `(${call})[1]`, named, sc, line, key);
        } else if (word === "spline") {
          const points = splinePoints(pos, line, sc, 2);
          if (named.steps !== undefined || !res) p.spline(points, integer(named.steps ?? CLASSIC.curve, sc, "steps", 1, 4096), pointName(named, line));
          else {
            p.spline(points, null, pointName(named, line), res.lookup(key, "spline"), tolerance);
            res.record(key, "spline", p.chosen);
          }
        }
      });
    }
  };
  run(ops, scope, []);
  return corners(p, ops.length ? ops[ops.length - 1][2] : 0);
}

// `follow rim [from a to b]` -> the call to make for each t; a call written out takes t 0..1 as written
function followCall(pos, named, line) {
  if (!pos.length) fail(line, "follow needs a def to walk along: `follow rim` (with `def rim(t) = (x, y)`)");
  const text = pos.join(", ").trim();
  if (/^[A-Za-z_]\w*$/.test(text)) {
    const lo = named.from ?? "0", hi = named.to ?? "1";
    return `${text}((${lo}) + ((${hi}) - (${lo})) * t)`;
  }
  if (named.from !== undefined || named.to !== undefined)
    fail(line, "from and to go with a plain name (`follow rim from 0 to 0.5`); a call written out takes t from 0 to 1");
  return text;
}
function splinePoints(pos, line, sc, dims) {
  const gs = pos.length ? groups(pos.join(", ")) : [];
  if (!gs.length || gs.some((g) => g.length !== dims) || !pos.every((q) => String(q).trim().startsWith("("))) {
    const coords = dims === 2 ? "x, y" : "x, y, z";
    fail(line, `spline goes through points written (${coords}): \`spline (${coords}), (${coords})\``);
  }
  return gs.map((g) => g.map((v) => number(v, sc, "spline point")));
}

const PATH_KEYWORDS = Object.assign({}, KEYWORDS, { line: ["steps"] });   // a path's straight run can be divided

function buildPath(ops, scope, res = null, share = 0.5) {
  const path = new Path();
  const tolerance = res && res.tolerance !== null ? res.tolerance * share : null;
  const curveOf = (xe, ye, ze, named, sc, key) => {
    if (named.steps !== undefined || !res) path.curve(xe, ye, ze, integer(named.steps ?? CLASSIC.path, sc, "steps", 1, 8192), sc);
    else {
      path.curve(xe, ye, ze, null, sc, res.lookup(key, "path"), tolerance);
      res.record(key, "path curve", path.chosen);
    }
  };
  const run = (list, sc, rounds) => {
    for (const [word, rest, line, body] of list) {
      const key = opKey(line, rounds);
      if (word === "repeat") {
        const [name, count] = repeatHeader(rest, line);
        const times = wrapLine(line, () => integer(count, sc, "repeat count", 0, 4096));
        for (let i = 0; i < times; i++) run(body, Object.assign({}, sc, { [name]: i }), rounds.concat([i]));
        continue;
      }
      const [pos, named] = splitArgs(rest, PATH_KEYWORDS[word] || []);
      wrapLine(line, () => {
        if (word === "move" || word === "line") {
          if (pos.length !== 3) fail(line, `inside a path, '${word}' needs three numbers: \`${word} x, y, z\``);
          const [x, y, z] = pos.map((v) => number(v, sc, word));
          word === "move" ? path.move(x, y, z) : path.line(x, y, z, integer(named.steps ?? 1, sc, "steps", 1, 4096));
        } else if (word === "curve") {
          const missing = ["x", "y", "z"].filter((k) => named[k] === undefined);
          if (missing.length) fail(line, "a path curve needs x, y and z, e.g. `curve x = cos(t*tau)  y = sin(t*tau)  z = t  steps 64`");
          curveOf(named.x, named.y, named.z, named, sc, key);
        } else if (word === "follow") {
          const call = followCall(pos, named, line);
          curveOf(`(${call})[0]`, `(${call})[1]`, `(${call})[2]`, named, sc, key);
        } else if (word === "spline") {
          const points = splinePoints(pos, line, sc, 3);
          if (named.steps !== undefined || !res) path.spline(points, integer(named.steps ?? CLASSIC.path, sc, "steps", 1, 8192));
          else {
            path.spline(points, null, res.lookup(key, "spline"), tolerance);
            res.record(key, "spline", path.chosen);
          }
        } else if (word === "helix") {
          for (const need of ["radius", "pitch", "turns"])
            if (named[need] === undefined) fail(line, "helix needs radius, pitch and turns, e.g. `helix radius 0.02 pitch 0.006 turns 5`");
          path.helix(number(named.radius, sc, "radius"), number(named.pitch, sc, "pitch"), number(named.turns, sc, "turns"),
                     named.steps !== undefined ? integer(named.steps, sc, "steps", 2, 20000) : null,
                     number(named.start ?? 0, sc, "start"));
        }
      });
    }
  };
  run(ops, scope, []);
  return path;
}

// does a profile have arcs or curves (at any depth of repeats)? then a spin shares its tolerance
const isCurved = (ops) => ops.some(([w, , , body]) => ["arc", "curve", "follow", "spline"].includes(w) || (w === "repeat" && isCurved(body)));

// every part in order; a part's maths can measure the distance to one built before it
function buildAll(parts, scope, res) {
  const others = new Map();
  return parts.map(([name, mode, ops]) => {
    const part = Object.assign({ name, mode }, buildPart(name, ops, scope, res, others));
    others.set(name, part.solid);
    return part;
  });
}
function buildPart(name, ops, scope, res = null, others = new Map()) {
  let profiles = [], path = null, solid = null;
  const bevels = [];
  const carried = ops.some(([w]) => w === "revolve" || w === "sweep" || w === "loft");
  let curved = false;
  for (const [word, rest, line] of ops) {
    if (word === "profile") {
      curved = isCurved(rest);
      const profile = buildProfile(rest, scope, res, carried && curved ? 0.5 : 1);
      if (res && res.mode === "use" && res.plan.has("keep:" + line)) profile.plannedKeep = res.plan.get("keep:" + line);
      if (res && res.mode === "plan") {
        try { profile.finishFull(); res.plan.set("keep:" + line, profile.keptIdx.slice()); } catch (e) { if (!(e instanceof ExprError)) throw e; }
      }
      profiles.push(profile);
      continue;
    }
    if (word === "path") { path = buildPath(rest, scope, res); continue; }
    const profile = profiles.length ? profiles[profiles.length - 1] : null;
    const [pos, named] = splitArgs(rest, KEYWORDS[word] || []);
    if (LOOK_WORDS.includes(word)) {
      if (pos.length !== (word === "color" ? 3 : 1) || pos.some((t) => !String(t).trim())) {
        fail(line, word === "color" ? "color takes red, green and blue from 0 to 1: `color 0.8, 0.3, 0.1`"
          : `${word} takes one number from 0 to 1: \`${word} 0.4\``);
      }
      continue;
    }
    wrapLine(line, () => {
      if (word === "revolve") {
        if (!profile) fail(line, "revolve needs a profile above it");
        const degrees = number(named.degrees ?? named.angle ?? 360, scope, "degrees");
        let segments;
        if (named.segments !== undefined || !res) segments = integer(named.segments ?? CLASSIC.segments, scope, "segments", 3, 4096);
        else {
          segments = res.lookup(line, "segments");
          if (segments === null) segments = revolveSegments(profile.finish(), degrees, res.tolerance * (curved ? 0.5 : 1));
          res.record(line, "segments", segments);
        }
        solid = revolve(profile, segments, degrees, named.axis ?? "z", yes(named.cap, "yes"));
      } else if (word === "extrude") {
        if (!profile) fail(line, "extrude needs a profile above it");
        const rounding = number(named.round ?? 0, scope, "round");
        let pieces = 4;
        if (rounding > 0 && res) {
          const key = "round:" + line;
          pieces = res.lookup(key, "round");
          if (pieces === null) pieces = circleSteps(rounding, Math.PI / 2, res.tolerance);
          res.record(key, "round", pieces);
        }
        solid = extrude(profile, number(pos.length ? pos[0] : named.depth ?? 1, scope, "depth"),
                        integer(named.steps ?? 1, scope, "steps", 1, 4096), named.axis ?? "z", yes(named.cap, "yes"),
                        number(named.taper ?? 1, scope, "taper"), rounding, pieces);
        profiles = [];
      } else if (word === "surface") {
        solid = buildSurface(pos, named, scope, res, line);
        profiles = [];
      } else if (word === "sweep") {
        if (!profile) fail(line, "sweep needs a profile above it");
        if (!path) fail(line, "sweep needs a `path` block saying where to carry the profile");
        solid = sweep(profile, path, number(named.twist ?? 0, scope, "twist"), number(named.scale ?? 1, scope, "scale"), yes(named.cap, "yes"));
        profiles = []; path = null;
      } else if (word === "loft") {
        if (profiles.length < 2) fail(line, `loft needs at least two profiles above it (found ${profiles.length})`);
        solid = loft(profiles, integer(named.steps ?? 1, scope, "steps", 1, 512), yes(named.cap, "yes"), named.axis ?? "z");
        profiles = [];
      } else if (word === "bevel") {
        const b = bevelOptions(rest, scope, line);
        const late = b.select.filter((s) => AFTER_BOOLEANS.includes(s));
        if (late.length) fail(line, `'${late[0]}' edges only exist once parts are combined: put this bevel under \`finish\``);
        bevels.push(b);
      } else if (word === "translate" || word === "rotate" || word === "scale") {
        if (!solid) fail(line, `${word} needs something to act on`);
        const vec = vector(pos, named, scope, word === "scale" ? [1, 1, 1] : [0, 0, 0], line);
        solid = word === "translate" ? transform(solid, vec) : word === "rotate" ? transform(solid, [0, 0, 0], vec) : transform(solid, [0, 0, 0], [0, 0, 0], vec);
      } else if (word === "array") {
        if (!solid) fail(line, "array needs something to repeat");
        const count = integer(pos.length ? pos[0] : named.count ?? 2, scope, "count", 1, 4096);
        const around = named.around;
        let step = [0, 0, 0];
        if (around === undefined) {
          const only = {};
          for (const k of ["x", "y", "z"]) if (named[k] !== undefined) only[k] = named[k];
          step = vector([], only, scope, [0, 0, 0], line);
          if (step.every((v) => v === 0)) fail(line, "array needs a direction (x, y or z) or `around z`");
        }
        solid = array(solid, count, step, around === undefined ? null : around);
      } else if (word === "at") {
        if (!solid) fail(line, "at needs something to place");
        const gs = groups(rest);
        if (!gs.length) fail(line, "at needs positions: `at (0.1, 0, 0), (-0.1, 0, 0)`");
        const spots = gs.map((g) => {
          if (g.length !== 3) fail(line, `each position needs x, y and z (got ${g.length} numbers)`);
          return g.map((v) => number(v, scope, "position"));
        });
        solid = place(solid, spots);
      } else if (word === "displace") {
        if (!solid) fail(line, "displace needs something to move: put it after revolve, extrude, surface…");
        solid = displaceSolid(solid, pos, named, scope, others, line);
      } else if (word === "relax") {
        if (!solid) fail(line, "relax needs something to even out: put it after revolve, extrude, surface…");
        // the draft pass only measures the size; a plain relax shrinks a draft mesh a lot (language.py)
        if (!res || res.mode !== "draft") solid = relaxSolid(solid, pos, named, scope, line);
      } else if (word === "drape") {
        if (!solid) fail(line, "drape needs a sheet to lay down: a `surface` (or any part) above it");
        solid = drapeSolid(solid, named, scope, others, line);
      } else if (word === "mirror") {
        if (!solid) fail(line, "mirror needs something to mirror");
        const axes = rest.replace(/,/g, " ").split(/\s+/).join("").toLowerCase();
        if (!axes || [...axes].some((a) => !"xyz".includes(a))) fail(line, "mirror takes the axes to mirror across: `mirror x`, `mirror x y`");
        solid = mirror(solid, axes);
      }
    });
  }
  if (!solid) throw new ShapeError(`part '${name}' never becomes a solid: add a revolve, extrude, sweep, loft or surface`);
  const allowed = new Set([...SELECTORS.filter((s) => !AFTER_BOOLEANS.includes(s)), ...solid.tagNames]);
  for (const b of bevels) checkSelectors(b, allowed);
  return { solid, bevel: bevels.length ? bevels : null };
}

class Shape {
  constructor(params, parts, finish, lets, detail, defs) {
    this.params = params; this.parts = parts; this.finish = finish; this.lets = lets || []; this.detail = detail || null; this._cache = null;
    this.defs = defs || {};
  }
  values(overrides) {
    const scope = {};
    for (const p of this.params) scope[p.name] = p.default;
    if (Object.keys(this.defs).length) scope._defs = this.defs;
    for (const [k, v] of Object.entries(overrides || {})) if (k in scope) scope[k] = Number(v);
    for (const [name, source, line] of this.lets) scope[name] = wrapLine(line, () => number(source, scope, name));
    return scope;
  }
  _detail() {
    if (!this.detail) return ["relative", DETAIL_PRESETS.normal];
    const [text, line] = this.detail, word = text.trim().toLowerCase();
    if (word === "classic") return ["classic", null];
    if (word in DETAIL_PRESETS) return ["relative", DETAIL_PRESETS[word]];
    const value = wrapLine(line, () => number(text, this.values(), "detail"));
    if (value <= 0) fail(line, "detail is the most a facet may stray from the true curve, in metres; it has to be above 0 (or say draft, normal, fine or classic)");
    return ["absolute", value];
  }
  _resolution() {
    if (this._cache) return this._cache;
    const [kind, value] = this._detail();
    const scope = this.values();
    const make = (res) => buildAll(this.parts, scope, res);
    if (kind === "classic") { this._cache = { plan: null, tolerance: null, parts: make(null) }; return this._cache; }
    let tolerance = value;
    if (kind === "relative") {
      const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
      for (const part of make(new Resolution("draft", null))) {
        const v = part.solid.verts;
        for (let i = 0; i < v.length; i += 3) for (let k = 0; k < 3; k++) { lo[k] = Math.min(lo[k], v[i + k]); hi[k] = Math.max(hi[k], v[i + k]); }
      }
      const size = isFinite(lo[0]) ? Math.max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]) : 1;
      tolerance = value * (size || 1);
    }
    const res = new Resolution("plan", tolerance);
    const parts = make(res);
    this._cache = { plan: res.plan, tolerance, parts, chosen: res.chosen };
    return this._cache;
  }
  buildParts(overrides) {
    const r = this._resolution();
    const defaults = {};
    for (const p of this.params) defaults[p.name] = p.default;
    const same = !overrides || Object.entries(defaults).every(([k, v]) => !(k in overrides) || Math.abs(Number(overrides[k]) - v) < 1e-15);
    if (same) return r.parts;
    const scope = this.values(overrides);
    const res = r.tolerance === null ? null : new Resolution("use", r.tolerance, r.plan);
    return buildAll(this.parts, scope, res);
  }
  build(overrides) { return join(this.buildParts(overrides).map((p) => p.solid)); }
  // the bevels under `finish`, in order (what combine() takes as its third argument)
  finishBevels(overrides) {
    const scope = this.values(overrides);
    return this.finish.filter(([word]) => word === "bevel").map(([, rest, line]) => bevelOptions(rest, scope, line));
  }
}

function parse(source) {
  const params = [], parts = [], finish = [], lets = [], seen = new Set(), defs = {};
  let current = null, block = null, inFinish = false, detail = null, repeats = [];
  String(source).split(/\r?\n/).forEach((raw, k) => {
    const line = k + 1, text = raw.split("#")[0].trimEnd();
    if (!text.trim()) return;
    const bits0 = text.trim().split(/\s+/);
    const word = bits0[0].toLowerCase(), rest = text.trim().slice(bits0[0].length).trim();
    const indent = text.length - text.trimStart().length;
    while (repeats.length && indent <= repeats[repeats.length - 1][0]) repeats.pop();
    if (repeats.length && !REPEAT_WORDS.includes(word))
      fail(line, `'${word}' can't be repeated: inside a repeat go move, line, arc, curve, follow, spline and more repeats`);
    if (word === "finish") { inFinish = true; block = null; return; }
    if (inFinish) {
      if (word === "bevel" || word === "smooth" || word === "normals") {
        if (word === "normals" && !["weighted", "smooth"].includes(rest.trim().toLowerCase()))
          fail(line, "normals takes `weighted` (the default) or `smooth`");
        finish.push([word, rest, line]); return;
      }
      fail(line, `after \`finish\` only bevel, smooth and normals make sense, not '${word}'`);
    }
    if (word === "param") {
      const bits = rest.split(/\s+/).filter(Boolean);
      if (!bits.length) fail(line, "param needs a name and a default, e.g. `param height 0.3`");
      const name = bits[0];
      if (!/^[a-zA-Z_]\w*$/.test(name)) fail(line, `'${name}' is not a usable name`);
      if (seen.has(name)) fail(line, `'${name}' is declared twice`);
      if (RESERVED.includes(name)) fail(line, `'${name}' is reserved`);
      seen.add(name);
      wrapLine(line, () => {
        const dflt = bits.length > 1 ? number(bits[1], null, name) : 1;
        const lo = bits.length > 3 ? number(bits[2], null, name) : Math.min(0, dflt);
        const hi = bits.length > 3 ? number(bits[3], null, name) : Math.max(1, dflt * 2 || 1);
        params.push({ name, default: dflt, min: lo, max: hi });
      });
      return;
    }
    if (word === "let") {
      const m = /^\s*([A-Za-z_]\w*)\s*=\s*(.+)$/.exec(rest);
      if (!m) fail(line, "let gives a name to some maths: `let rim = radius * 0.9`");
      const name = m[1];
      if (seen.has(name)) fail(line, `'${name}' is declared twice`);
      if (RESERVED.includes(name) || name in FN) fail(line, `'${name}' is reserved`);
      seen.add(name);
      lets.push([name, m[2].trim(), line]);
      return;
    }
    if (word === "def") {
      const d = wrapLine(line, () => parseDef(rest));
      if (seen.has(d.name) || d.name in defs) fail(line, `'${d.name}' is declared twice`);
      if (RESERVED.includes(d.name)) fail(line, `'${d.name}' is reserved`);
      defs[d.name] = { params: d.params, body: d.body, line };
      return;
    }
    if (word === "detail") {
      if (!rest.trim()) fail(line, "detail takes draft, normal, fine, classic, or a tolerance in metres");
      detail = [rest.trim(), line];
      return;
    }
    if (word === "part") {
      const bits = rest.split(/\s+/).filter(Boolean);
      let mode = "add";
      if (bits.length && PART_MODES.includes(bits[bits.length - 1].toLowerCase())) mode = bits.pop().toLowerCase();
      current = [bits.join(" ") || `part${parts.length + 1}`, mode, []];
      parts.push(current);
      block = null;
      return;
    }
    if (!current) { current = ["shape", "add", []]; parts.push(current); }
    if (word === "profile" || word === "path") {
      block = [word, []]; repeats = []; current[2].push([word, block[1], line]);
      const flag = rest.trim().toLowerCase();
      if (flag === "keep" && word === "profile") block[1].push(["keep", "", line]);
      else if (flag) fail(line, `'${word}' takes nothing after it` + (word === "profile" ? " except `keep`" : ""));
      return;
    }
    if (PROFILE_WORDS.includes(word) || PATH_WORDS.includes(word)) {
      if (!block) fail(line, `'${word}' belongs inside a \`profile\` or \`path\` block`);
      const allowed = block[0] === "profile" ? PROFILE_WORDS : PATH_WORDS;
      if (!allowed.includes(word)) fail(line, `'${word}' can't be used inside a \`${block[0]}\` block`);
      const into = repeats.length ? repeats[repeats.length - 1][1] : block[1];
      if (word === "repeat") {
        repeatHeader(rest, line);
        const body = [];
        into.push([word, rest, line, body]);
        repeats.push([indent, body]);
      } else into.push([word, rest, line]);
      return;
    }
    if (SOLID_WORDS.includes(word)) { current[2].push([word, rest, line]); block = null; return; }
    fail(line, `'${word}' is not a shape command. Try: param, let, def, detail, part, finish, profile, path, ` +
      Array.from(new Set(PROFILE_WORDS.concat(PATH_WORDS, SOLID_WORDS))).sort().join(", "));
  });
  if (!parts.length) throw new ShapeError("nothing to build: describe a profile and a revolve or extrude");
  const clash = Object.keys(defs).filter((n) => seen.has(n)).sort();
  if (clash.length) fail(defs[clash[0]].line, `'${clash[0]}' is both a def and a param or let`);
  return new Shape(params, parts, finish, lets, detail, defs);
}

// ---- booleans, with Manifold (csg.py does the same in Python) ----------------------------
// `wasm` is the initialised manifold-3d module. Adding parts are unioned in order, then each
// subtract / intersect is applied in order. Returns triangles, the part each came from, and
// the genus and volume; every Manifold object made here is freed before returning.
// ---- bevels (a port of bevel.py) ----------------------------------------------------------
// Along every edge a bevel picks, a bar is built whose cross-section is the corner to remove:
// the edge, a point `width` along each of its two faces, and an arc between them. An outside
// corner has its bar subtracted; an inside corner has the same bar added.

class NotBuiltYet extends ShapeError {}
const BEVEL_FACE = 1 << 24;
const v3 = {
  sub: (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]],
  add: (a, b) => [a[0] + b[0], a[1] + b[1], a[2] + b[2]],
  mul: (a, k) => [a[0] * k, a[1] * k, a[2] * k],
  dot: (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2],
  cross: (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]],
  unit: (a) => { const n = Math.max(Math.hypot(a[0], a[1], a[2]), 1e-30); return [a[0] / n, a[1] / n, a[2] / n]; },
};
const clamp1 = (x) => Math.min(1, Math.max(-1, x));
// numpy rounds halves to even; so must this, or the two builds could weld differently
const roundEven = (x) => { const r = Math.round(x); return Math.abs(x % 1) === 0.5 && r % 2 !== 0 ? r - 1 : r; };

// points at the same place made one, numbered in sorted order (as numpy.unique does)
function bevelWeld(verts, tris) {
  const n = verts.length / 3;
  let lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
  for (let i = 0; i < n; i++) for (let c = 0; c < 3; c++) { lo[c] = Math.min(lo[c], verts[3 * i + c]); hi[c] = Math.max(hi[c], verts[3 * i + c]); }
  const extent = Math.max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]) || 1, cell = 1e-7 * extent;
  const keys = [];
  for (let i = 0; i < n; i++) keys.push([roundEven(verts[3 * i] / cell), roundEven(verts[3 * i + 1] / cell), roundEven(verts[3 * i + 2] / cell), i]);
  keys.sort((a, b) => a[0] - b[0] || a[1] - b[1] || a[2] - b[2] || a[3] - b[3]);
  const where = new Int32Array(n), points = [];
  for (let k = 0; k < n; k++) {
    const same = k > 0 && keys[k][0] === keys[k - 1][0] && keys[k][1] === keys[k - 1][1] && keys[k][2] === keys[k - 1][2];
    if (!same) { const i = keys[k][3]; points.push([verts[3 * i], verts[3 * i + 1], verts[3 * i + 2]]); }
    where[keys[k][3]] = points.length - 1;
  }
  const out = [];
  for (let t = 0; t < tris.length; t += 3) out.push([where[tris[t]], where[tris[t + 1]], where[tris[t + 2]]]);
  return { points, tris: out, extent };
}

// every edge two triangles share, in the order the triangles list them
// a normal for each triangle: its flat face's, where the face it came from is flat, so a
// sliver's own poor normal never counts (bevel.face_normals)
const BEVEL_FLAT = Math.cos(0.5 * Math.PI / 180);
function bevelNormals(points, tris, owner, face) {
  const cross = tris.map((t) => v3.cross(v3.sub(points[t[1]], points[t[0]]), v3.sub(points[t[2]], points[t[0]])));
  const normal = cross.map((c) => v3.unit(c));
  if (!face || !tris.length) return normal;
  const groups = new Map();
  cross.forEach((c, k) => {
    const key = owner[k] + ":" + face[k];
    let g = groups.get(key);
    if (!g) { g = { total: [0, 0, 0], weight: 0 }; groups.set(key, g); }
    g.total = v3.add(g.total, c);
    g.weight += Math.sqrt(v3.dot(c, c));
  });
  return normal.map((n, k) => {
    const g = groups.get(owner[k] + ":" + face[k]), size = Math.sqrt(v3.dot(g.total, g.total));
    return size >= BEVEL_FLAT * g.weight && size > 0 ? [g.total[0] / size, g.total[1] / size, g.total[2] / size] : n;
  });
}

function bevelEdges(points, tris, owner, normals) {
  const normal = normals || bevelNormals(points, tris, owner, null);
  const count = points.length, half = new Map();
  tris.forEach((t, k) => { for (let c = 0; c < 3; c++) half.set(t[c] * count + t[(c + 1) % 3], k); });
  const edges = [];
  tris.forEach((t, k) => {
    for (let c = 0; c < 3; c++) {
      const a = t[c], b = t[(c + 1) % 3];
      if (a >= b || !half.has(b * count + a)) continue;
      const other = half.get(b * count + a), n1 = normal[k], n2 = normal[other], run = v3.sub(points[b], points[a]);
      edges.push({ a, b, n1, n2, o1: owner[k], o2: owner[other], t1: k, t2: other, along: v3.unit(run),
        turn: Math.acos(clamp1(v3.dot(n1, n2))) * 180 / Math.PI, convex: v3.dot(v3.cross(n1, n2), run) > 0 });
    }
  });
  return edges;
}

// which of the edges still in `keep` lie along an edge a part carries under `name` (bevel.on_named):
// both ends on one of the named edges, and both faces from the part that named it
function bevelOnNamed(points, edges, keep, name, parts) {
  const out = edges.map(() => false);
  let lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
  for (const p of points) for (let k = 0; k < 3; k++) { lo[k] = Math.min(lo[k], p[k]); hi[k] = Math.max(hi[k], p[k]); }
  const reach = 1e-6 * (Math.max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]) || 1);
  parts.forEach((part, index) => {
    const pairs = part.solid.tags.get(name);
    if (!pairs || !pairs.length) return;
    const v = part.solid.verts, segs = pairs.map(([a, b]) => {
      const s = [v[3 * a], v[3 * a + 1], v[3 * a + 2]], run = [v[3 * b] - s[0], v[3 * b + 1] - s[1], v[3 * b + 2] - s[2]];
      return { s, run, len2: Math.max(v3.dot(run, run), 1e-300) };
    });
    const away = (p, g) => {
      const t = Math.min(1, Math.max(0, v3.dot(v3.sub(p, g.s), g.run) / g.len2));
      const gap = v3.sub(p, v3.add(g.s, v3.mul(g.run, t)));
      return Math.sqrt(v3.dot(gap, gap));
    };
    edges.forEach((e, i) => {
      if (!keep[i] || out[i] || e.o1 !== index || e.o2 !== index) return;
      const a = points[e.a], b = points[e.b];
      out[i] = segs.some((g) => away(a, g) <= reach && away(b, g) <= reach);
    });
  });
  return out;
}

// which of the edges still in `keep` are on the outline of a flat end of an adding part
// (bevel.on_cap): in the plane the end's own outline lies in, both faces the part's, and
// exactly one of them the flat end itself
function bevelOnCap(points, edges, keep, parts) {
  const out = edges.map(() => false);
  let lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
  for (const p of points) for (let k = 0; k < 3; k++) { lo[k] = Math.min(lo[k], p[k]); hi[k] = Math.max(hi[k], p[k]); }
  const reach = 1e-6 * (Math.max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]) || 1), flat = Math.cos(Math.PI / 180);
  parts.forEach((part, index) => {
    const pairs = part.solid.tags.get("cap");
    if (!pairs || !pairs.length || part.mode !== "add") return;
    const around = new Map();
    for (const [a, b] of pairs) { for (const [x, y] of [[a, b], [b, a]]) { if (!around.has(x)) around.set(x, []); around.get(x).push(y); } }
    const seen = new Set(), v = part.solid.verts;
    for (const start of [...around.keys()].sort((a, b) => a - b)) {
      if (seen.has(start)) continue;
      const loop = [], stack = [start];
      while (stack.length) { const x = stack.pop(); if (seen.has(x)) continue; seen.add(x); loop.push(x); for (const y of around.get(x)) if (!seen.has(y)) stack.push(y); }
      const ring = loop.map((i) => [v[3 * i], v[3 * i + 1], v[3 * i + 2]]), middle = [0, 0, 0];
      for (const p of ring) for (let k = 0; k < 3; k++) middle[k] += p[k] / ring.length;
      // the plane through the outline: across the two points of it that are farthest apart, and the one farthest from that line
      let far = ring[0], best = -1;
      for (const p of ring) { const d = v3.sub(p, middle), q = v3.dot(d, d); if (q > best) { best = q; far = p; } }
      const first = v3.sub(far, middle);
      let normal = null; best = 0;
      for (const p of ring) { const c = v3.cross(first, v3.sub(p, middle)), q = v3.dot(c, c); if (q > best) { best = q; normal = c; } }
      if (!normal) continue;
      normal = unit3(normal);
      if (ring.some((p) => Math.abs(v3.dot(v3.sub(p, middle), normal)) > reach)) continue;   // not flat: no plane to go by
      edges.forEach((e, i) => {
        if (!keep[i] || out[i] || e.o1 !== index || e.o2 !== index) return;
        const inPlane = Math.abs(v3.dot(v3.sub(points[e.a], middle), normal)) <= reach && Math.abs(v3.dot(v3.sub(points[e.b], middle), normal)) <= reach;
        out[i] = inPlane && (Math.abs(v3.dot(e.n1, normal)) > flat) !== (Math.abs(v3.dot(e.n2, normal)) > flat);
      });
    }
  });
  return out;
}

function bevelPick(edges, names, angle, parts, points) {
  const cos10 = Math.cos(10 * Math.PI / 180), sin10 = Math.sin(10 * Math.PI / 180);
  const cuts = (o) => o >= 0 && o < parts.length && parts[o].mode !== "add";
  const byName = {};
  parts.forEach((p, i) => { (byName[p.name] = byName[p.name] || []).push(i); });
  let keep = edges.map((e) => e.turn >= angle);
  for (const name of names || []) {
    let test;
    if (name === "all" || name === "sharp") continue;
    else if (name === "vertical") test = (e) => Math.abs(e.along[2]) > cos10;
    else if (name === "horizontal") test = (e) => Math.abs(e.along[2]) < sin10;
    else if (name === "top") test = (e) => Math.max(e.n1[2], e.n2[2]) > 0.9;
    else if (name === "bottom") test = (e) => Math.min(e.n1[2], e.n2[2]) < -0.9;
    else if (name === "convex") test = (e) => e.convex;
    else if (name === "concave") test = (e) => !e.convex;
    else if (name === "cut" || name === "join") test = (e) => e.o1 !== e.o2 && ((cuts(e.o1) || cuts(e.o2)) === (name === "cut"));
    else if (Object.prototype.hasOwnProperty.call(byName, name)) test = (e) => byName[name].includes(e.o1) || byName[name].includes(e.o2);
    else {                                         // `cap`, or a name given with `as`
      if (!points) throw new NotBuiltYet(`bevel ${name}: picking edges by name needs the mesh's points`);
      const on = name === "cap" ? bevelOnCap(points, edges, keep, parts) : bevelOnNamed(points, edges, keep, name, parts);
      test = (e, i) => on[i];
    }
    keep = keep.map((k, i) => k && test(edges[i], i));
  }
  return keep;
}

function bevelSection(n1, n2, along, width, segments, convex, nudge) {
  const d1 = v3.cross(n1, along), d2 = v3.mul(v3.cross(n2, along), -1);
  const half = 0.5 * Math.acos(clamp1(v3.dot(d1, d2)));
  const centre = v3.mul(v3.unit(v3.add(d1, d2)), width / Math.max(Math.cos(half), 1e-9));
  const fromA = v3.sub(v3.mul(d1, width), centre), fromB = v3.sub(v3.mul(d2, width), centre);
  const sweep = Math.acos(clamp1(v3.dot(v3.unit(fromA), v3.unit(fromB))));
  const arc = [];
  for (let k = 0; k <= segments; k++) {
    const t = k / segments;
    if (sweep < 1e-9) arc.push(v3.add(centre, v3.add(v3.mul(fromA, 1 - t), v3.mul(fromB, t))));
    else arc.push(v3.add(centre, v3.mul(v3.add(v3.mul(fromA, Math.sin((1 - t) * sweep)), v3.mul(fromB, Math.sin(t * sweep))), 1 / Math.sin(sweep))));
  }
  const side = convex ? nudge : -nudge;
  return [v3.mul(v3.add(n1, n2), side), v3.add(v3.mul(d1, width), v3.mul(n1, side))].concat(arc, [v3.add(v3.mul(d2, width), v3.mul(n2, side))]);
}


// the bars for one bevel: [{points, tris, part, convex}]
// ---- corners: where three picked edges meet square to each other, the three bars stop a width
// short and a corner piece joins them into one tool whose inside is a patch of a ball (bevel.py)
const BEVEL_RIGHT = 0.02;
const BEVEL_SLANT = Math.cos(30 * Math.PI / 180);     // edges closer than 30 degrees (or further than 150) get no corner piece
const unit3 = (a) => { const n = Math.max(Math.sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2]), 1e-30); return [a[0] / n, a[1] / n, a[2] / n]; };
// the corners that get a rounded patch: three picked edges of a kind, each pair in one flat
// face, not too far from square, each edge long enough for the pieces at its ends (bevel._corners)
function bevelCorners(points, edges, meeting, width) {
  const out = new Map(), takes = new Map();
  for (const [vertex, three] of meeting) {
    if (three.length !== 3 || new Set(three.map((e) => edges[e].convex)).size !== 1) continue;
    const away = three.map((e) => (edges[e].a === vertex ? edges[e].along : v3.mul(edges[e].along, -1)));
    if ([[0, 1], [0, 2], [1, 2]].some(([i, j]) => Math.abs(v3.dot(away[i], away[j])) > BEVEL_SLANT)) continue;
    let faces = true;
    three.forEach((e, i) => {
      const ed = edges[e], d1 = v3.cross(ed.n1, ed.along), d2 = v3.mul(v3.cross(ed.n2, ed.along), -1);
      const others = [0, 1, 2].filter((j) => j !== i).map((j) => away[j]);
      faces = faces && [0, 1].some((a) => Math.abs(v3.dot(ed.n1, others[a])) < BEVEL_RIGHT && v3.dot(d1, others[a]) > 0
        && Math.abs(v3.dot(ed.n2, others[1 - a])) < BEVEL_RIGHT && v3.dot(d2, others[1 - a]) > 0);
    });
    if (!faces) continue;
    const reach = bevelCornerReach(away, width);
    if (!reach) continue;
    out.set(vertex, { three, away });
    three.forEach((e, i) => { if (!takes.has(e)) takes.set(e, []); takes.get(e).push([vertex, reach[i]]); });
  }
  // an edge too short for the pieces at its ends: neither end gets one
  const short = new Set();
  for (const [e, ends] of takes) {
    const d = v3.sub(points[edges[e].b], points[edges[e].a]), length = Math.sqrt(v3.dot(d, d));
    const sum = ends.reduce((t, x) => t + x[1], 0), most = Math.max(...ends.map((x) => x[1]));
    if (1.001 * Math.max(sum, 2 * most) >= length) for (const [vertex] of ends) short.add(vertex);
  }
  for (const vertex of short) out.delete(vertex);
  return out;
}
// what a corner piece is measured with: how far along each pair of edges the point of their
// face a width from both lies, and how far along each edge its bar's end is (bevel._corner_frame)
function bevelCornerFrame(away, width) {
  const reach = [[0, 0, 0], [0, 0, 0], [0, 0, 0]];
  for (const [i, j] of [[0, 1], [0, 2], [1, 2]]) {
    const cosine = clamp1(v3.dot(away[i], away[j]));
    reach[i][j] = reach[j][i] = width / Math.sqrt(Math.max(1 - cosine * cosine, 1e-12));
  }
  return { reach, middle: [0.5 * (reach[0][1] + reach[0][2]), 0.5 * (reach[0][1] + reach[1][2]), 0.5 * (reach[0][2] + reach[1][2])] };
}
// the plane each of a corner's three bars ends on: [a point of it, its normal] (bevel._corner_ends)
function bevelCornerEnds(origin, away, width) {
  const { reach, middle } = bevelCornerFrame(away, width);
  return [0, 1, 2].map((i) => {
    const [j, k] = [0, 1, 2].filter((x) => x !== i);
    const onJ = v3.add(origin, v3.mul(v3.add(away[i], away[j]), reach[i][j]));
    const onK = v3.add(origin, v3.mul(v3.add(away[i], away[k]), reach[i][k]));
    const centre = v3.add(v3.add(v3.add(origin, v3.mul(away[i], middle[i])), v3.mul(away[j], reach[i][j])), v3.mul(away[k], reach[i][k]));
    return [onJ, unit3(v3.cross(v3.sub(onK, onJ), v3.sub(centre, onJ)))];
  });
}
// how far along each edge a corner piece reaches, or null if the corner is too far from square
function bevelCornerReach(away, width) {
  const planes = bevelCornerEnds([0, 0, 0], away, width), { reach } = bevelCornerFrame(away, width), out = [];
  for (let i = 0; i < 3; i++) {
    if (Math.abs(v3.dot(planes[i][1], away[i])) < 0.5) return null;
    out.push(Math.max(...reach[i]) * 1.05);
  }
  return out;
}
const bevelOnto = (point, along, plane) => v3.add(point, v3.mul(along, v3.dot(v3.sub(plane[0], point), plane[1]) / v3.dot(along, plane[1])));
// the tool for one corner: an eighth of a ball where the corner is square; elsewhere that
// patch sheared three ways, once to suit each bar, mixed, and its borders moved onto the
// bars' own arcs (bevel._corner_piece)
function bevelCornerPiece(origin, away, width, segments, nudge) {
  const [e0, e1, e2] = away, n = segments;
  const at = (a, b, c) => v3.add(v3.add(v3.add(origin, v3.mul(e0, a)), v3.mul(e1, b)), v3.mul(e2, c));
  const { reach, middle } = bevelCornerFrame(away, width), planes = bevelCornerEnds(origin, away, width), rise = [];
  for (let t = 0; t <= n; t++) rise.push(Math.sin(t / n * Math.PI / 2));
  const pairOf = (axis) => [0, 1, 2].filter((x) => x !== axis);
  const sheared = (q, axis) => {
    const [first, second] = pairOf(axis), where = [0, 0, 0];
    where[axis] = middle[axis] * q[axis] + (reach[axis][first] - middle[axis]) * q[first] + (reach[axis][second] - middle[axis]) * q[second];
    where[first] = reach[axis][first] * q[first]; where[second] = reach[axis][second] * q[second];
    return at(...where);
  };
  const shares = (index) => {
    const u = index.map((x) => x / n), weights = [0, 1, 2].map((a) => (u[(a + 1) % 3] * u[(a + 2) % 3]) ** 2);
    const total = weights[0] + weights[1] + weights[2];
    return weights.map((x) => x / total);
  };
  const patch = new Map();
  for (let i = 0; i <= n; i++) for (let j = 0; j <= n - i; j++) {
    const k = n - i - j, index = [i, j, k], key = index.join(",");
    if (index.filter((t) => t === 0).length === 2) {
      const [x, y] = [0, 1, 2].filter((p) => index[p] !== n), where = [0, 0, 0];
      where[x] = where[y] = reach[x][y];
      patch.set(key, at(...where));
      continue;
    }
    const size = Math.sqrt(rise[i] * rise[i] + rise[j] * rise[j] + rise[k] * rise[k]);
    const q = [1 - rise[i] / size, 1 - rise[j] / size, 1 - rise[k] / size];
    if (index.includes(0)) patch.set(key, sheared(q, index.indexOf(0)));
    else {
      let mixed = [0, 0, 0];
      shares(index).forEach((share, axis) => { mixed = v3.add(mixed, v3.mul(sheared(q, axis), share)); });
      patch.set(key, mixed);
    }
  }
  // each border, as the bar that ends there has it: its arc, slid along its edge onto its end
  const moved = new Map();
  for (let axis = 0; axis < 3; axis++) {
    const [first, second] = pairOf(axis), along = away[axis];
    const d1 = unit3(v3.sub(away[first], v3.mul(along, v3.dot(away[first], along))));
    const d2 = unit3(v3.sub(away[second], v3.mul(along, v3.dot(away[second], along))));
    const half = 0.5 * Math.acos(clamp1(v3.dot(d1, d2)));
    const centre = v3.mul(unit3(v3.add(d1, d2)), width / Math.max(Math.cos(half), 1e-9));
    const fromA = v3.sub(v3.mul(d1, width), centre), fromB = v3.sub(v3.mul(d2, width), centre);
    const sweep = Math.acos(clamp1(v3.dot(unit3(fromA), unit3(fromB))));
    for (let t = 1; t < n; t++) {
      const index = [0, 0, 0], f = t / n;
      index[first] = t; index[second] = n - t;
      const offset = sweep < 1e-9 ? v3.add(centre, v3.add(v3.mul(fromA, 1 - f), v3.mul(fromB, f)))
        : v3.add(centre, v3.mul(v3.add(v3.mul(fromA, Math.sin((1 - f) * sweep)), v3.mul(fromB, Math.sin(f * sweep))), 1 / Math.sin(sweep)));
      const key = index.join(",");
      moved.set(key, v3.sub(bevelOnto(v3.add(origin, offset), along, planes[axis]), patch.get(key)));
    }
  }
  const border = (axis, f) => {
    const [first, second] = pairOf(axis), t = Math.min(Math.floor(f * n), n - 1);
    const ends = [t, t + 1].map((step) => { const index = [0, 0, 0]; index[first] = step; index[second] = n - step; return moved.get(index.join(",")) || [0, 0, 0]; });
    return v3.add(ends[0], v3.mul(v3.sub(ends[1], ends[0]), f * n - t));
  };
  for (const [key, point] of patch) {
    const index = key.split(",").map(Number);
    if (index.includes(0)) { if (moved.has(key)) patch.set(key, v3.add(point, moved.get(key))); continue; }
    const u = index.map((x) => x / n);
    let now = point;
    shares(index).forEach((share, axis) => {
      const [first, second] = pairOf(axis);
      now = v3.add(now, v3.mul(border(axis, u[first] / (u[first] + u[second])), share * (1 - u[axis])));
    });
    patch.set(key, now);
  }
  const lo = -nudge, outer = { o: at(lo, lo, lo), edge: [], face: new Map() };
  for (let axis = 0; axis < 3; axis++) { const where = [lo, lo, lo]; where[axis] = 0; outer.edge.push(bevelOnto(at(...where), away[axis], planes[axis])); }
  for (const [i, j] of [[0, 1], [0, 2], [1, 2]]) {
    const where = [lo, lo, lo];
    where[i] = where[j] = reach[i][j];
    const point = at(...where);
    outer.face.set(i + "," + j, point); outer.face.set(j + "," + i, point);
  }
  return { at, patch, outer };
}
function bevelLoop(piece, axis, first, second, segments) {
  const loop = [piece.outer.edge[axis], piece.outer.face.get(axis + "," + first)];
  for (let t = 0; t <= segments; t++) { const index = [0, 0, 0]; index[first] = t; index[second] = segments - t; loop.push(piece.patch.get(index.join(","))); }
  loop.push(piece.outer.face.get(axis + "," + second));
  return loop;
}
// a bar through two or more cross-sections, with or without its end faces: points, tris, which
// end each triangle caps (-1 for the sides), and a number for each flat face (bevel._tube)
function bevelTube(loops, capStart, capEnd) {
  const m = loops[0].length, last = (loops.length - 1) * m, points = [].concat(...loops);
  const side = [], face = [], closed = [], tris = [], caps = [];
  for (let r = 0; r < loops.length - 1; r++) for (let i = 0; i < m; i++) {
    const j = (i + 1) % m;
    side.push([r * m + i, r * m + j, (r + 1) * m + j], [r * m + i, (r + 1) * m + j, (r + 1) * m + i]);
    face.push(r * m + i, r * m + i);
  }
  for (const t of side) { closed.push(t); tris.push(t); caps.push(-1); }
  for (let i = 1; i < m - 1; i++) {
    const a = [0, i + 1, i], b = [last, last + i, last + i + 1];
    closed.push(a, b);
    if (capStart) { tris.push(a); caps.push(0); face.push(last); }
    if (capEnd) { tris.push(b); caps.push(1); face.push(last + 1); }
  }
  let volume = 0;
  for (const t of closed) volume += v3.dot(points[t[0]], v3.cross(points[t[1]], points[t[2]]));
  return { points, tris: volume > 0 ? tris : tris.map((t) => [t[2], t[1], t[0]]), caps, face };
}
function bevelCornerMesh(piece, segments, nudge) {
  const n = segments, lo = -nudge;
  const keys = [];
  for (let i = 0; i <= n; i++) for (let j = 0; j <= n - i; j++) keys.push([i, j, n - i - j]);   // sorted, as python sorts them
  const index = new Map(keys.map((key, i) => [key.join(","), i]));
  const points = keys.map((key) => piece.patch.get(key.join(","))), tris = [];
  const at = (i, j, k) => index.get(i + "," + j + "," + k);
  for (let i = 0; i < n; i++) for (let j = 0; j < n - i; j++) {
    const k = n - 1 - i - j;
    tris.push([at(i + 1, j, k), at(i, j + 1, k), at(i, j, k + 1)]);
    if (k >= 1) tris.push([at(i, j + 1, k), at(i + 1, j, k), at(i + 1, j + 1, k - 1)]);
  }
  const patchCount = tris.length, base = points.length;
  points.push(piece.outer.o, ...piece.outer.edge, piece.outer.face.get("0,1"), piece.outer.face.get("1,2"), piece.outer.face.get("0,2"));
  const [o, a, b, c, ab, bc, ac] = [0, 1, 2, 3, 4, 5, 6].map((x) => base + x);
  tris.push([o, a, ab], [o, ab, b], [o, b, bc], [o, bc, c], [o, c, ac], [o, ac, a]);
  const inside = piece.at(lo / 2, lo / 2, lo / 2);
  const turned = tris.map((t) => {
    const p0 = points[t[0]], p1 = points[t[1]], p2 = points[t[2]];
    const mean = [(p0[0] + p1[0] + p2[0]) / 3, (p0[1] + p1[1] + p2[1]) / 3, (p0[2] + p1[2] + p2[2]) / 3];
    return v3.dot(v3.cross(v3.sub(p1, p0), v3.sub(p2, p0)), v3.sub(mean, inside)) > 0 ? t : [t[2], t[1], t[0]];
  });
  return { points, tris: turned, patchCount };
}

// of the outside edges picked on a shape whose inside corners have just been filled, the ones
// to cut: the outside edges picked before (or pieces of them), and the rims of fillings: the
// edge between a filling's curved face and its own end, where that lies flush in the face the
// inside edge ran into (bevel._after_filling)
function bevelAfterFilling(points, edges, keep, before, face, extent) {
  const reach = 1e-6 * extent;
  const segs = before.start.map((s, k) => { const run = v3.sub(before.end[k], s); return { s, run, len2: Math.max(v3.dot(run, run), 1e-300) }; });
  const away = (p, g) => {
    const t = Math.min(1, Math.max(0, v3.dot(v3.sub(p, g.s), g.run) / g.len2));
    const gap = v3.sub(p, v3.add(g.s, v3.mul(g.run, t)));
    return Math.sqrt(v3.dot(gap, gap));
  };
  return edges.map((e, i) => {
    if (!keep[i] || !e.convex) return false;
    const a = points[e.a], b = points[e.b];
    if (segs.some((g) => away(a, g) <= reach && away(b, g) <= reach)) return true;
    if (!face || !before.curved) return false;
    const f1 = face[e.t1], f2 = face[e.t2];
    return (before.curved.has(f1) && before.flush.has(f2)) || (before.curved.has(f2) && before.flush.has(f1));
  });
}

// the picked edges, with every run of pieces that carry straight on from one another (the same
// two faces, the same direction, nothing else picked where they meet) made one edge (bevel._fused)
function bevelFused(points, edges, chosen) {
  const at = new Map();
  for (const i of chosen) for (const v of [edges[i].a, edges[i].b]) { if (!at.has(v)) at.set(v, []); at.get(v).push(i); }
  const onward = (i, vertex) => {
    const there = at.get(vertex);
    if (there.length !== 2) return null;
    const o = there[1] === i ? there[0] : there[1], e = edges[i], f = edges[o];
    if (f.convex !== e.convex) return null;
    if (Math.abs(Math.abs(v3.dot(f.along, e.along)) - 1) > 1e-9) return null;
    const same = Math.min(v3.dot(e.n1, f.n1), v3.dot(e.n2, f.n2)) > 1 - 1e-9;
    const swapped = Math.min(v3.dot(e.n1, f.n2), v3.dot(e.n2, f.n1)) > 1 - 1e-9;
    return same || swapped ? o : null;
  };
  const out = [], done = new Set();
  for (const i of chosen) {
    if (done.has(i)) continue;
    done.add(i);
    const ends = [];
    for (let vertex of [edges[i].a, edges[i].b]) {
      let piece = i;
      for (;;) {
        const next = onward(piece, vertex);
        if (next === null || done.has(next)) break;
        done.add(next);
        vertex = edges[next].a === vertex ? edges[next].b : edges[next].a;
        piece = next;
      }
      ends.push(vertex);
    }
    // which way round an edge is held, and the order the edges come in, follow from where
    // they are, not from how the mesh happened to be cut into triangles
    const e = edges[i], before = (p, q) => p[0] !== q[0] ? p[0] < q[0] : p[1] !== q[1] ? p[1] < q[1] : p[2] <= q[2];
    if (before(points[ends[0]], points[ends[1]])) out.push(Object.assign({}, e, { a: ends[0], b: ends[1] }));
    else out.push(Object.assign({}, e, { a: ends[1], b: ends[0], n1: e.n2, n2: e.n1, o1: e.o2, o2: e.o1, along: v3.mul(e.along, -1) }));
  }
  const order = (p, q) => p[0] - q[0] || p[1] - q[1] || p[2] - q[2];
  return out.sort((e, f) => order(points[e.a], points[f.a]) || order(points[e.b], points[f.b]));
}

// the tools for one bevel: [{points, tris, face, kind, mergeFrom, mergeTo, part, convex}] (or
// {shared: [two of those]} for a corner that gets what two short bars have in common), and what
// a second pass needs to know about this one (bevel.plan)
const BEVEL_POINTED = 80 * Math.PI / 180;
const BEVEL_BARE = 1e-3;          // how much of its width a bar that has faded out still has
function bevelBars(points, tris, owner, spec, parts, extent, before, face) {
  const normalOf = bevelNormals(points, tris, owner, face);
  let edges = bevelEdges(points, tris, owner, normalOf);
  let keep = bevelPick(edges, spec.select, spec.angle ?? 30, parts, points);
  const width = Number(spec.width), segments = Math.max(1, Math.trunc(spec.segments ?? 2));
  const nudge = Math.max(1e-3 * width, 1e-6 * extent), meeting = new Map();
  if (before) keep = bevelAfterFilling(points, edges, keep, before, face, extent);
  const told = { start: [], end: [] };
  if (!(width > 0) || !keep.some(Boolean)) return { tools: [], told };
  const raw = edges, creases = new Map();          // every edge of the mesh; vertex -> its sharp edges
  raw.forEach((e, k) => { if (e.turn >= 30) for (const v of [e.a, e.b]) { if (!creases.has(v)) creases.set(v, []); creases.get(v).push(k); } });
  // where a filling's curved face runs out into a flat one there is no crease, but the flat
  // face ends there all the same: vertex -> [the flat face's normal, the line's direction]
  const fillEnds = new Map(), curved = before && face && before.curved ? tris.map((t, k) => before.curved.has(face[k])) : null;
  if (curved) raw.forEach((e) => {
    if (curved[e.t1] === curved[e.t2]) return;
    const flatSide = curved[e.t1] ? e.n2 : e.n1;
    for (const v of [e.a, e.b]) { if (!fillEnds.has(v)) fillEnds.set(v, []); fillEnds.get(v).push([flatSide, e.along]); }
  });
  edges = bevelFused(points, edges, edges.map((e, i) => i).filter((i) => keep[i]));
  const chosen = edges.map((e, i) => i);
  for (const i of chosen) for (const v of [edges[i].a, edges[i].b]) { if (!meeting.has(v)) meeting.set(v, []); meeting.get(v).push(i); }
  for (const i of chosen) if (edges[i].convex) { told.start.push(points[edges[i].a]); told.end.push(points[edges[i].b]); }
  const corners = bevelCorners(points, edges, meeting, width), pieces = new Map();
  for (const [vertex, c] of corners) pieces.set(vertex, bevelCornerPiece(points[vertex], c.away, width, segments, nudge));
  const sections = new Map();
  const sectionOf = (i) => {
    if (!sections.has(i)) { const e = edges[i]; sections.set(i, bevelSection(e.n1, e.n2, e.along, width, segments, e.convex, nudge)); }
    return sections.get(i);
  };
  const far = (p, q) => { const d = v3.sub(p, q); return Math.sqrt(v3.dot(d, d)); };
  const lengthOf = (i) => far(points[edges[i].b], points[edges[i].a]);
  const cos75 = Math.cos(75 * Math.PI / 180), sameFace = Math.cos(20 * Math.PI / 180);
  // where exactly two picked edges of a kind meet: one crease carrying on shares a section
  // (joints); two creases that merely meet each stop at the other's own face (seams)
  const joints = new Map(), seams = new Map();
  for (const [vertex, there] of meeting) {
    if (corners.has(vertex)) continue;
    for (const kind of [true, false]) {
      const pair = there.filter((i) => edges[i].convex === kind);
      if (pair.length !== 2) continue;
      const leaving = pair.map((i) => (edges[i].a === vertex ? v3.mul(edges[i].along, -1) : edges[i].along));
      let across = v3.sub(leaving[0], leaving[1]);
      const size = Math.sqrt(v3.dot(across, across));
      if (size < 2 * cos75) continue;                                 // doubles back on itself: leave the ends square
      across = [across[0] / size, across[1] / size, across[2] / size];
      // the plane the two bars meet on: through the two lines where each face of one edge
      // meets its counterpart on the other, so the shared cross-section lies on both
      const sides = pair.map((i) => [edges[i].n1, edges[i].n2]);
      const straight = v3.dot(sides[0][0], sides[1][0]) + v3.dot(sides[0][1], sides[1][1]);
      const crossed = v3.dot(sides[0][0], sides[1][1]) + v3.dot(sides[0][1], sides[1][0]);
      const partner = straight >= crossed ? sides[1] : [sides[1][1], sides[1][0]];
      const lines = sides[0].map((mine, k) => {
        let line = v3.cross(mine, partner[k]);
        if (Math.sqrt(v3.dot(line, line)) < Math.sin(Math.PI / 180)) line = v3.cross(v3.add(mine, partner[k]), across);
        return unit3(line);
      });
      let plane = v3.cross(lines[0], lines[1]);
      if (Math.sqrt(v3.dot(plane, plane)) > 1e-6) {
        plane = unit3(plane);
        if (v3.dot(plane, across) < 0) plane = v3.mul(plane, -1);
        if (v3.dot(plane, across) > Math.cos(45 * Math.PI / 180)) across = plane;
      }
      const slid = [];
      let fits = true;
      pair.forEach((i, k) => {
        const out = leaving[k], down = v3.dot(out, across);
        let least = Infinity;
        slid.push(sectionOf(i).map((q) => {
          const slide = -v3.dot(q, across) / down;
          least = Math.min(least, slide);
          return v3.add(v3.add(points[vertex], q), v3.mul(out, slide));
        }));
        fits = fits && least > -0.45 * lengthOf(i);                   // or the bar would be pulled back through itself
      });
      if (!fits) continue;
      const m = slid[0].length, sameWay = far(slid[1][1], slid[0][1]) <= far(slid[1][1], slid[0][m - 1]);
      const turned = (loop) => (sameWay ? loop : [loop[0]].concat(loop.slice(1).reverse()));
      const second = turned(slid[1]);
      let apart = 0;
      for (let k = 0; k < m; k++) apart = Math.max(apart, far(slid[0][k], second[k]));
      const key = vertex + (kind ? "+" : "-");
      if (apart > 0.2 * width) {
        // each bar stops on the plane of the face only the other crease has
        const faces = pair.map((i) => [edges[i].n1, edges[i].n2]);
        let match = [-Infinity, 0, 0];
        for (let i = 0; i < 2; i++) for (let j = 0; j < 2; j++) {
          const d = v3.dot(faces[0][i], faces[1][j]);
          if (d > match[0] || (d === match[0] && (i > match[1] || (i === match[1] && j > match[2])))) match = [d, i, j];
        }
        const endsHere = new Map();
        if (match[0] > sameFace) {
          const own = [faces[0][1 - match[1]], faces[1][1 - match[2]]];
          pair.forEach((i, k) => {
            const out = leaving[k], wall = own[1 - k], down = v3.dot(out, wall);
            if (Math.abs(down) <= cos75) return;
            const slides = sectionOf(i).map((q) => -v3.dot(q, wall) / down);
            if (!(Math.min(...slides) > -0.45 * lengthOf(i))) return;
            const more = (down > 0) === kind ? nudge : 0;
            endsHere.set(i, sectionOf(i).map((q, n) => v3.add(v3.add(points[vertex], q), v3.mul(out, slides[n] + more))));
          });
        }
        for (const i of pair) if (!endsHere.has(i)) endsHere.set(i, sectionOf(i).map((q) => v3.add(points[vertex], q)));
        seams.set(key, { pair, leaving, endsHere, kind, vertex });
        continue;
      }
      const shared = slid[0].map((p, k) => v3.mul(v3.add(p, second[k]), 0.5));   // halfway, so neither edge is favoured
      const joint = new Map([[pair[0], shared], [pair[1], turned(shared)]]);
      joint.pair = pair;
      joints.set(key, joint);
    }
  }
  // the triangles round each vertex, for finding the face an edge stops at
  const roundVertex = new Map();
  tris.forEach((t, k) => { for (let c = 0; c < 3; c++) { if (!roundVertex.has(t[c])) roundVertex.set(t[c], []); roundVertex.get(t[c]).push([k, c]); } });
  const cornerAngle = (k, c) => {
    const t = tris[k], here = points[t[c]], one = points[t[(c + 1) % 3]], two = points[t[(c + 2) % 3]];
    return Math.acos(clamp1(v3.dot(unit3(v3.sub(one, here)), unit3(v3.sub(two, here)))));
  };
  const stopsAt = (vertex, i) => {
    const e = edges[i], others = [];
    let total = [0, 0, 0];
    for (const [k, c] of roundVertex.get(vertex)) {
      const n = normalOf[k];
      if (Math.max(v3.dot(n, e.n1), v3.dot(n, e.n2)) > sameFace) continue;
      total = v3.add(total, v3.mul(n, cornerAngle(k, c)));
      others.push(n);
    }
    if (!others.length || Math.sqrt(v3.dot(total, total)) < 1e-12) return null;
    const flat = unit3(total);
    return others.every((n) => v3.dot(n, flat) > sameFace) ? flat : null;
  };
  const squeezed = (vertex, i) => {
    const e = edges[i];
    let narrowest = Math.PI;
    for (const own of [e.n1, e.n2]) {
      let otherKind = false;
      for (const k of creases.get(vertex) || []) {
        if (Math.abs(v3.dot(raw[k].along, e.along)) > 1 - 1e-6) continue;     // a piece of the edge itself
        const onFace = Math.max(v3.dot(raw[k].n1, own), v3.dot(raw[k].n2, own)) > sameFace;
        otherKind = otherKind || (onFace && raw[k].convex !== e.convex);
      }
      // an outside edge's face that ends at a filling has no more room than one that ends at an inside edge
      if (e.convex) for (const [flatSide, line] of fillEnds.get(vertex) || []) {
        otherKind = otherKind || (Math.abs(v3.dot(line, e.along)) <= 1 - 1e-6 && v3.dot(flatSide, own) > sameFace);
      }
      if (!otherKind) continue;
      let corner = 0;
      for (const [k, c] of roundVertex.get(vertex)) if (v3.dot(normalOf[k], own) > sameFace && !(curved && curved[k])) corner += cornerAngle(k, c);
      narrowest = Math.min(narrowest, corner);
    }
    return narrowest;
  };
  const kindsOf = (caps, local, m) => caps.map((c, n) => { const strip = local[n] % m; return c < 0 && strip >= 2 && strip <= segments + 1 ? 1 : 0; });
  const tube = (i) => {
    const e = edges[i], section = sectionOf(i), side = e.convex ? nudge : -nudge, m = section.length;
    // the section of a bar of almost no width: little but the nudges
    let bare = section.map(() => [0, 0, 0]);
    bare[0] = v3.mul(v3.add(e.n1, e.n2), side); bare[1] = v3.mul(e.n1, side); bare[m - 1] = v3.mul(e.n2, side);
    bare = bare.map((b, n) => v3.add(b, v3.mul(v3.sub(section[n], b), BEVEL_BARE)));
    const firstPoint = points[e.a], lastPoint = points[e.b], length = lengthOf(i);
    const d1 = v3.cross(e.n1, e.along), ends = [], joined = [], flush = [], taper = [], gone = [];
    for (const [vertex, leaving] of [[e.a, v3.mul(e.along, -1)], [e.b, e.along]]) {
      flush.push(false); taper.push(0); gone.push(0);
      const key = vertex + (e.convex ? "+" : "-");
      if (joints.has(key)) { ends.push(joints.get(key).get(i)); joined.push(true); continue; }
      if (corners.has(vertex)) {
        const c = corners.get(vertex), axis = c.three.indexOf(i);
        let first = -1;
        for (let j = 0; j < 3; j++) if (j !== axis && (first < 0 || v3.dot(d1, c.away[j]) > v3.dot(d1, c.away[first]))) first = j;
        ends.push(bevelLoop(pieces.get(vertex), axis, first, 3 - axis - first, segments));
        joined.push(true);
        continue;
      }
      joined.push(false);
      if (seams.has(key)) { ends.push(seams.get(key).endsHere.get(i)); continue; }
      const others = meeting.get(vertex).filter((o) => o !== i && edges[o].convex === e.convex).length;
      const narrow = squeezed(vertex, i);
      if (others < 2 && narrow < BEVEL_POINTED) {
        // a face with no room: the bevel fades to nothing over the stretch where it is too narrow
        taper[taper.length - 1] = 2 * width / Math.max(Math.tan(narrow), 1e-9);
        let clear = 0;
        if (!e.convex) {
          for (const o of meeting.get(vertex)) if (edges[o].convex) {
            const along = v3.dot(e.along, edges[o].along), lean = Math.sqrt(Math.max(0, 1 - along * along));
            clear = Math.max(clear, Math.min(3 * width, width / Math.max(lean, 0.2)));
          }
        }
        // either kind starts where the face is already wider than the little the bar has left there
        clear = Math.min(Math.max(clear, 2 * BEVEL_BARE * width / Math.max(Math.tan(narrow), 1e-9)), 0.5 * length);
        gone[gone.length - 1] = clear;
        ends.push(bare.map((b) => v3.add(v3.sub(points[vertex], v3.mul(leaving, clear)), b)));
        continue;
      }
      const flat = others === 0 ? stopsAt(vertex, i) : null;
      if (flat && Math.abs(v3.dot(leaving, flat)) > cos75) {
        // the edge stops at a face: so does its bar, on that face's own plane
        const down = v3.dot(leaving, flat), outThrough = down > 0;
        const slides = section.map((q) => -v3.dot(q, flat) / down);
        if (Math.min(...slides) > -0.45 * length) {
          const more = e.convex === outThrough ? nudge : 0;
          ends.push(section.map((q, n) => v3.add(v3.add(points[vertex], q), v3.mul(leaving, slides[n] + more))));
          flush[flush.length - 1] = outThrough && !e.convex;
          continue;
        }
      }
      let gentlest = Math.PI;
      for (const o of meeting.get(vertex)) {
        if (o === i || edges[o].convex !== e.convex) continue;
        const onward = edges[o].a === vertex ? edges[o].along : v3.mul(edges[o].along, -1);
        gentlest = Math.min(gentlest, Math.acos(clamp1(v3.dot(leaving, onward))));
      }
      const reach = gentlest < 85 * Math.PI / 180 ? width * Math.tan(gentlest / 2) + nudge : 0;
      const end = v3.add(points[vertex], v3.mul(leaving, reach));
      ends.push(section.map((q) => v3.add(end, q)));
    }
    // how far each end's own cross-section reaches back along the edge; what is left is the room there is
    [[firstPoint, v3.mul(e.along, -1)], [lastPoint, e.along]].forEach(([vertexPoint, out], end) => {
      if (taper[end]) return;
      let back = 0;
      for (const p of ends[end]) back = Math.max(back, v3.dot(v3.sub(vertexPoint, p), out));
      gone[end] = back;
    });
    const room = Math.max(length - gone[0] - gone[1], 0), full = (at) => section.map((q) => v3.add(at, q));
    let loops;
    if (taper[0] && taper[1] && taper[0] + taper[1] > 0.98 * room) {
      const share = taper[0] / (taper[0] + taper[1]), at = v3.add(firstPoint, v3.mul(e.along, gone[0] + room * share)), f = room * share / taper[0];
      loops = [ends[0], bare.map((b, n) => v3.add(v3.add(at, b), v3.mul(v3.sub(section[n], b), f))), ends[1]];
    } else {
      loops = [ends[0]];
      if (taper[0] && taper[0] < 0.98 * room) loops.push(full(v3.add(firstPoint, v3.mul(e.along, gone[0] + taper[0]))));
      if (taper[1] && taper[1] < 0.98 * room) loops.push(full(v3.sub(lastPoint, v3.mul(e.along, gone[1] + taper[1]))));
      loops.push(ends[1]);
    }
    const bar = bevelTube(loops, !joined[0], !joined[1]);
    const kind = kindsOf(bar.caps, bar.face, m);
    for (const end of [0, 1]) if (flush[end]) bar.caps.forEach((c, n) => { if (c === end) kind[n] = 2; });
    return { points: bar.points, tris: bar.tris, kind, local: bar.face };
  };
  // bars that share a corner piece or a section, and the piece, are one tool
  const group = new Map();
  const find = (x) => { if (!group.has(x)) group.set(x, x); while (group.get(x) !== x) { group.set(x, group.get(group.get(x))); x = group.get(x); } return x; };
  for (const [vertex, c] of corners) for (const e of c.three) group.set(find("e" + e), find("c" + vertex));
  for (const joint of joints.values()) group.set(find("e" + joint.pair[1]), find("e" + joint.pair[0]));
  const out = [], done = new Set();
  let slot = 0;
  for (const i of chosen) {
    const root = find("e" + i);
    if (done.has(root)) continue;
    done.add(root);
    const mine = chosen.filter((x) => find("e" + x) === root), toolPoints = [], toolTris = [], toolFace = [], toolKind = [];
    let start = 0;
    for (const x of mine) {
      const bar = tube(x);
      for (const p of bar.points) toolPoints.push(p);
      bar.tris.forEach((t, k) => { toolTris.push([t[0] + start, t[1] + start, t[2] + start]); toolFace.push(slot * 256 + bar.local[k]); toolKind.push(bar.kind[k]); });
      start += bar.points.length; slot += 1;
    }
    for (const vertex of [...corners.keys()].filter((v) => find("c" + v) === root).sort((a, b) => a - b)) {
      const mesh = bevelCornerMesh(pieces.get(vertex), segments, nudge);
      for (const p of mesh.points) toolPoints.push(p);
      mesh.tris.forEach((t, k) => {
        toolTris.push([t[0] + start, t[1] + start, t[2] + start]);
        toolFace.push(slot * 256 + (k < mesh.patchCount ? k : mesh.patchCount + Math.floor((k - mesh.patchCount) / 2)));
        toolKind.push(k < mesh.patchCount ? 1 : 0);
      });
      start += mesh.points.length; slot += Math.ceil((mesh.patchCount + 3) / 256);
    }
    const mergeFrom = [], mergeTo = [];
    if (mine.length > 1) {
      const seen = new Map();
      toolPoints.forEach((p, k) => {
        const key = Math.fround(p[0]) + "," + Math.fround(p[1]) + "," + Math.fround(p[2]);
        if (seen.has(key)) { mergeFrom.push(k); mergeTo.push(seen.get(key)); } else seen.set(key, k);
      });
    }
    out.push({ points: toolPoints, tris: toolTris, face: toolFace, kind: toolKind, mergeFrom, mergeTo, part: edges[i].o1, convex: edges[i].convex });
  }
  // the corners where two different creases meet: two short bars, of which the part they share is used
  for (const seam of seams.values()) {
    const both = seam.pair.map((i, k) => {
      const onward = seam.leaving[k], loop = seam.endsHere.get(i);
      const bar = bevelTube([loop.map((p) => v3.sub(p, v3.mul(onward, 2 * nudge))), loop.map((p) => v3.add(p, v3.mul(onward, 4 * width)))], true, true);
      const tool = { points: bar.points, tris: bar.tris, face: bar.face.map((f) => slot * 256 + f), kind: kindsOf(bar.caps, bar.face, loop.length),
        mergeFrom: [], mergeTo: [], part: edges[i].o1, convex: seam.kind };
      slot += 1;
      return tool;
    });
    out.push({ shared: both, part: both[0].part, convex: seam.kind, face: both[0].face.concat(both[1].face), kind: both[0].kind.concat(both[1].kind) });
  }
  return { tools: out, told };
}

// `result` with each bevel applied, in order (csg._bevelled)
function bevelled(result, owner, specs, parts, wasm, keep, notes) {
  const { Manifold, Mesh } = wasm;
  const planned = (result, spec, before) => {
    const mesh = result.getMesh(), np = mesh.numProp, nv = mesh.vertProperties.length / np;
    if (!mesh.triVerts.length) return { tools: [], told: null };
    const verts = new Float64Array(nv * 3);
    for (let k = 0; k < nv; k++) for (let c = 0; c < 3; c++) verts[3 * k + c] = mesh.vertProperties[np * k + c];
    const partOfTri = new Int32Array(mesh.triVerts.length / 3).fill(-1);
    for (let r = 0; r < mesh.runOriginalID.length; r++) {
      partOfTri.fill(owner.has(mesh.runOriginalID[r]) ? owner.get(mesh.runOriginalID[r]) : -1, mesh.runIndex[r] / 3, mesh.runIndex[r + 1] / 3);
    }
    const welded = bevelWeld(verts, mesh.triVerts);
    const face = mesh.faceID && mesh.faceID.length === mesh.triVerts.length / 3 ? mesh.faceID : null;
    return bevelBars(welded.points, welded.tris, partOfTri, spec, parts, welded.extent, before, face);
  };
  const solidOf = (tool, number, firstSlot) => {
    const original = Manifold.reserveIDs(1);
    owner.set(original, tool.part);
    const face = Uint32Array.from(tool.face, (f) => BEVEL_FACE + (number * 4096 + firstSlot) * 256 + f);
    const options = { numProp: 3, vertProperties: Float32Array.from(tool.points.flat()),
      triVerts: Uint32Array.from(tool.tris.flat()), faceID: face, runOriginalID: Uint32Array.of(original),
      runIndex: Uint32Array.of(0, 3 * tool.tris.length) };
    if (tool.mergeFrom.length) { options.mergeFromVert = Uint32Array.from(tool.mergeFrom); options.mergeToVert = Uint32Array.from(tool.mergeTo); }
    return keep(new Manifold(new Mesh(options)));
  };
  const solidsOf = (tools, number, firstSlot) => {
    const out = [];
    for (const tool of tools) {
      if (tool.shared) {                           // a corner: what two short bars have in common
        const solid = keep(solidOf(tool.shared[0], number, firstSlot).intersect(solidOf(tool.shared[1], number, firstSlot)));
        if (!solid.isEmpty()) out.push(solid);
      } else out.push(solidOf(tool, number, firstSlot));
    }
    return out;
  };
  const united = (solids) => (solids.length === 1 ? solids[0] : keep(Manifold.union(solids)));
  (specs || []).forEach((spec, number) => {
    let made;
    try { made = planned(result, spec, null); } catch (e) {
      if (!(e instanceof NotBuiltYet)) throw e;
      notes.push(["warn", `line ${spec.line ?? "?"}: ${e.message}; this bevel is left off`]);
      return;
    }
    const fill = made.tools.filter((t) => !t.convex);
    let cut = made.tools.filter((t) => t.convex), slots = 0;
    // inside corners are filled first; that changes the outside edges that ran into them, so
    // those are found again on the filled shape before they are cut
    if (fill.length) { const solids = solidsOf(fill, number, 0); if (solids.length) result = keep(result.add(united(solids))); }
    if (fill.length && cut.length) {
      const curved = new Set(), flush = new Set();
      for (const t of made.tools) for (const f of t.face) slots = Math.max(slots, Math.floor(f / 256) + 1);
      for (const t of fill) t.face.forEach((f, n) => {
        const id = BEVEL_FACE + number * 4096 * 256 + f;
        if (t.kind[n] === 1) curved.add(id); else if (t.kind[n] === 2) flush.add(id);
      });
      made.told.curved = curved; made.told.flush = flush;
      cut = planned(result, spec, made.told).tools;
    }
    if (cut.length) { const solids = solidsOf(cut, number, slots); if (solids.length) result = keep(result.subtract(united(solids))); }
  });
  return result;
}

function combine(parts, wasm, finish) {
  const { Manifold, Mesh } = wasm, t0 = (typeof performance !== "undefined" ? performance : Date).now();
  const live = [], keep = (m) => { live.push(m); return m; };
  const order = parts.map((p, i) => i).filter((i) => parts[i].mode === "add" && !parts[i].solid.empty)
    .concat(parts.map((p, i) => i).filter((i) => parts[i].mode !== "add" && !parts[i].solid.empty));
  if (!order.length || parts[order[0]].mode !== "add") throw new ShapeError("there is nothing to subtract from: give the shape a part that adds");
  const owner = new Map(), notes = [];
  try {
    let result = null;
    for (const i of order) {
      // each triangle remembers its part (a reserved original ID) and its face (a face ID)
      const part = parts[i], tris = [], face = [];
      part.solid.polygons().forEach((poly, k) => {
        for (const t of triangulate(part.solid.verts, poly)) { tris.push(t[0], t[1], t[2]); face.push(k); }
      });
      const original = Manifold.reserveIDs(1);
      let piece;
      try {
        piece = keep(new Manifold(new Mesh({ numProp: 3, vertProperties: Float32Array.from(part.solid.verts), triVerts: Uint32Array.from(tris),
          faceID: Uint32Array.from(face), runOriginalID: Uint32Array.of(original), runIndex: Uint32Array.of(0, tris.length) })));
      } catch (e) { throw new ShapeError(`part '${part.name}' isn't a closed solid, so it can't be cut or added`); }
      if (piece.status() !== "NoError") throw new ShapeError(`part '${part.name}' isn't a closed solid, so it can't be cut or added (${piece.status()})`);
      owner.set(original, i);
      piece = bevelled(piece, owner, part.bevel, parts, wasm, keep, notes);
      if (!result) { result = piece; continue; }
      const before = result.volume();
      if (part.mode === "add") {
        result = keep(result.add(piece));
        if (result.volume() - before < 1e-6 * Math.max(piece.volume(), 1e-18)) notes.push(["warn", `part '${part.name}' adds nothing: it is hidden inside the others`]);
      } else if (part.mode === "subtract") {
        result = keep(result.subtract(piece));
        if (before - result.volume() < 1e-6 * Math.max(before, 1e-18)) notes.push(["warn", `part '${part.name}' cuts nothing: it removes no material`]);
      } else result = keep(result.intersect(piece));
    }
    result = bevelled(result, owner, finish, parts, wasm, keep, notes);
    const mesh = result.getMesh(), np = mesh.numProp, nv = mesh.vertProperties.length / np;
    const verts = new Float32Array(nv * 3);
    for (let k = 0; k < nv; k++) for (let c = 0; c < 3; c++) verts[3 * k + c] = mesh.vertProperties[np * k + c];
    const tris = Uint32Array.from(mesh.triVerts), partOfTri = new Int32Array(tris.length / 3).fill(-1);
    for (let r = 0; r < mesh.runOriginalID.length; r++) {
      const who = owner.has(mesh.runOriginalID[r]) ? owner.get(mesh.runOriginalID[r]) : -1;
      partOfTri.fill(who, mesh.runIndex[r] / 3, mesh.runIndex[r + 1] / 3);
    }
    const faceOfTri = Int32Array.from(mesh.faceID);
    const ms = (typeof performance !== "undefined" ? performance : Date).now() - t0;
    return { verts, tris, partOfTri, faceOfTri, genus: result.genus(), volume: result.volume(), notes, ms };
  } finally {
    for (const m of live) { try { m.delete(); } catch (e) { /* already freed */ } }
  }
}

// ---- back to faces a person can work with (the same as csg.polygons in Python) -----------
function singleLoop(tris) {
  const edges = new Set(), key = (a, b) => a + "," + b;
  for (const t of tris) for (let k = 0; k < 3; k++) edges.add(key(t[k], t[(k + 1) % 3]));
  const nxt = new Map();
  for (const t of tris) for (let k = 0; k < 3; k++) {
    const a = t[k], b = t[(k + 1) % 3];
    if (edges.has(key(b, a))) continue;
    if (nxt.has(a)) return null;                     // the outline touches itself
    nxt.set(a, b);
  }
  if (!nxt.size) return null;
  const start = Math.min(...nxt.keys()), loop = [start];
  let v = nxt.get(start);
  while (v !== start) {
    loop.push(v); v = nxt.get(v);
    if (v === undefined || loop.length > nxt.size) return null;
  }
  return loop.length === nxt.size ? loop : null;
}
function convexPieces(tris, verts) {
  const V = (i) => [verts[3 * i], verts[3 * i + 1], verts[3 * i + 2]];
  const sub = (p, q) => [p[0] - q[0], p[1] - q[1], p[2] - q[2]];
  const cross = (p, q) => [p[1] * q[2] - p[2] * q[1], p[2] * q[0] - p[0] * q[2], p[0] * q[1] - p[1] * q[0]];
  const dot = (p, q) => p[0] * q[0] + p[1] * q[1] + p[2] * q[2];
  const [a, b, c] = tris[0].map(V), n = cross(sub(b, a), sub(c, a));
  const polys = new Map(tris.map((t, k) => [k, [t[0], t[1], t[2]]])), owner = new Map(), key = (x, y) => x + "," + y;
  for (const [k, p] of polys) for (let i = 0; i < 3; i++) owner.set(key(p[i], p[(i + 1) % 3]), k);
  const inner = [];
  for (const t of tris) for (let i = 0; i < 3; i++) {
    const x = Math.min(t[i], t[(i + 1) % 3]), y = Math.max(t[i], t[(i + 1) % 3]);
    if (owner.has(key(x, y)) && owner.has(key(y, x))) inner.push([x, y]);
  }
  inner.sort((p, q) => p[0] - q[0] || p[1] - q[1]);
  const left = (p, q, r) => dot(cross(sub(V(q), V(p)), sub(V(r), V(q))), n) >= -1e-15;
  let last = null;
  for (const [x, y] of inner) {
    if (last && last[0] === x && last[1] === y) continue;
    last = [x, y];
    if (!owner.has(key(x, y)) || !owner.has(key(y, x))) continue;
    const P = owner.get(key(x, y)), Q = owner.get(key(y, x));
    if (P === Q) continue;
    const pp = polys.get(P), qq = polys.get(Q), i = pp.indexOf(y), j = qq.indexOf(x);
    const pr = pp.slice(i).concat(pp.slice(0, i)), qr = qq.slice(j).concat(qq.slice(0, j));
    const merged = pr.concat(qr.slice(1, -1)), k = pr.length - 1;
    if (!(left(merged[k - 1], x, merged[(k + 1) % merged.length]) && left(merged[merged.length - 1], y, merged[1]))) continue;
    owner.delete(key(x, y)); owner.delete(key(y, x));
    for (let e = 0; e < qq.length; e++) { const kk = key(qq[e], qq[(e + 1) % qq.length]); if (owner.has(kk)) owner.set(kk, P); }
    polys.set(P, merged); polys.delete(Q);
  }
  return [...polys.keys()].sort((p, q) => p - q).map((k) => polys.get(k));
}
function patches(tris) {
  const parent = tris.map((t, k) => k);
  const root = (i) => { while (parent[i] !== i) { parent[i] = parent[parent[i]]; i = parent[i]; } return i; };
  const seen = new Map();
  tris.forEach((t, k) => {
    for (let i = 0; i < 3; i++) {
      const e = Math.min(t[i], t[(i + 1) % 3]) + "," + Math.max(t[i], t[(i + 1) % 3]);
      if (seen.has(e)) parent[root(k)] = root(seen.get(e)); else seen.set(e, k);
    }
  });
  const groups = new Map();
  tris.forEach((t, k) => { const r = root(k); if (!groups.has(r)) groups.set(r, []); groups.get(r).push(t); });
  return [...groups.keys()].sort((p, q) => p - q).map((r) => groups.get(r));
}
// Manifold's triangles joined back into the faces they were cut from: one n-gon where a face
// kept a single outline, a few convex pieces where a cut left holes in it. Watertight.
function polygonsOf(cut) {
  const nt = cut.tris.length / 3, polys = [], owners = [];
  if (!nt) return { polys, owners };
  let maxFace = 0;
  for (let k = 0; k < nt; k++) maxFace = Math.max(maxFace, cut.faceOfTri[k]);
  const key = (k) => (cut.partOfTri[k] + 1) * (maxFace + 1) + cut.faceOfTri[k];
  const order = Array.from({ length: nt }, (_, k) => k).sort((p, q) => key(p) - key(q) || p - q);
  for (let s = 0; s < nt;) {
    let e = s;
    while (e < nt && key(order[e]) === key(order[s])) e++;
    const group = order.slice(s, e).map((k) => [cut.tris[3 * k], cut.tris[3 * k + 1], cut.tris[3 * k + 2]]);
    for (const patch of patches(group)) {
      const loop = singleLoop(patch), pieces = loop ? [loop] : convexPieces(patch, cut.verts);
      for (const p of pieces) { polys.push(p); owners.push(cut.partOfTri[order[s]]); }
    }
    s = e;
  }
  return { polys, owners };
}

const CodeShapes = { parse, evaluate, splitArgs, ExprError, ShapeError, Solid, join, triangulate, combine, polygonsOf };
if (typeof module !== "undefined" && module.exports) module.exports = CodeShapes;
else root.CodeShapes = CodeShapes;
})(typeof self !== "undefined" ? self : this);
