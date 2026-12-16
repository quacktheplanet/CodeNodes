// CodeNodes: Geometry Nodes as code. The runtime that exported node trees call.
//
//   import { build } from "./my_tree.js";          // a module written by Nodes to Code
//   const geometry = build({ Height: 6 });          // the tree runs here, in JavaScript
//   const tris = gn.toTriangles(geometry);          // plain arrays for any engine
//
// Everything here follows Blender's own definitions (the noise, the random numbers, the
// order of a grid's vertices), so a tree builds the same geometry here as in Blender.
// Coordinates are Blender's: Z is up. toTriangles({ yUp: true }) turns them for three.js.
//
// Arrays are never changed in place: a node that changes positions makes a new array and
// shares the rest, so one geometry can feed several nodes.

const fr = Math.fround;
const F32 = new Float32Array(1), U32 = new Uint32Array(F32.buffer);

// ---- scalar maths, as Blender's Math node defines it ---------------------------------

export const M = {
  div: (a, b) => (b === 0 ? 0 : fr(a / b)),
  pow: (a, b) => (a < 0 && b !== Math.trunc(b) ? 0 : fr(Math.pow(a, b))),
  log: (a, b) => {
    if (a <= 0 || b <= 0) return 0;
    const d = fr(Math.log(b));
    return d === 0 ? 0 : fr(fr(Math.log(a)) / d);
  },
  sqrt: (a) => fr(Math.sqrt(Math.max(a, 0))),
  invSqrt: (a) => (a > 0 ? fr(1 / fr(Math.sqrt(a))) : 0),
  sign: (a) => (a > 0 ? 1 : a < 0 ? -1 : 0),
  round: (a) => Math.floor(fr(a + 0.5)),
  fract: (a) => fr(a - Math.floor(a)),
  trunc: (a) => (a >= 0 ? Math.floor(a) : Math.ceil(a)),
  mod: (a, b) => (b !== 0 ? fr(a % b) : 0),
  floorMod: (a, b) => (b !== 0 ? fr(a - fr(Math.floor(fr(a / b)) * b)) : 0),
  snap: (a, b) => fr(Math.floor(M.div(a, b)) * b),
  wrap: (a, max, min) => {
    const range = fr(max - min);
    return range !== 0 ? fr(a - fr(range * Math.floor(fr(fr(a - min) / range)))) : min;
  },
  pingpong: (a, s) => (s === 0 ? 0 : fr(Math.abs(fr(M.fract(fr(fr(a - s) / fr(s * 2))) * s * 2 - s)))),
  smin: (a, b, c) => {
    if (c !== 0) {
      const h = fr(Math.max(fr(c - Math.abs(fr(a - b))), 0) / c);
      return fr(Math.min(a, b) - fr(h * h * h * c * fr(1 / 6)));
    }
    return Math.min(a, b);
  },
  smax: (a, b, c) => -M.smin(-a, -b, c),
  compare: (a, b, c) => (a === b || Math.abs(fr(a - b)) <= Math.max(c, 1.1920928955078125e-7) ? 1 : 0),
  asin: (a) => fr(Math.asin(Math.min(Math.max(a, -1), 1))),
  acos: (a) => fr(Math.acos(Math.min(Math.max(a, -1), 1))),
  clamp: (a, lo, hi) => Math.min(Math.max(a, lo), hi),
  clamp01: (a) => Math.min(Math.max(a, 0), 1),
  toInt: (a) => (Number.isFinite(a) ? Math.trunc(a) | 0 : 0),
  // integer maths
  idiv: (a, b) => (b !== 0 ? Math.trunc(a / b) | 0 : 0),
  imod: (a, b) => (b !== 0 ? a % b | 0 : 0),
  ifloorDiv: (a, b) => (b !== 0 ? Math.floor(a / b) | 0 : 0),
  iceilDiv: (a, b) => (b !== 0 ? -Math.floor(a / -b) | 0 : 0),
  ifloorMod: (a, b) => (b !== 0 ? (((a % b) + b) % b) | 0 : 0),
  ipow: (a, b) => Math.pow(a, b) | 0,
  // map range
  mapLinear: (v, fmin, fmax, tmin, tmax) => fr(tmin + fr(M.div(fr(v - fmin), fr(fmax - fmin)) * fr(tmax - tmin))),
  mapStepped: (v, fmin, fmax, tmin, tmax, steps) => {
    let f = M.div(fr(v - fmin), fr(fmax - fmin));
    f = M.div(Math.floor(fr(f * fr(steps + 1))), steps);
    return fr(tmin + fr(f * fr(tmax - tmin)));
  },
  mapSmooth: (v, fmin, fmax, tmin, tmax) => {
    const t = M.clamp01(M.div(fr(v - fmin), fr(fmax - fmin))), f = fr(fr(3 - fr(2 * t)) * fr(t * t));
    return fr(tmin + fr(f * fr(tmax - tmin)));
  },
  mapSmoother: (v, fmin, fmax, tmin, tmax) => {
    const t = M.clamp01(M.div(fr(v - fmin), fr(fmax - fmin)));
    const f = fr(t * t * t * fr(t * fr(t * 6 - 15) + 10));
    return fr(tmin + fr(f * fr(tmax - tmin)));
  },
  clampRange: (v, a, b) => (a > b ? Math.min(Math.max(v, b), a) : Math.min(Math.max(v, a), b)),
  smoothstep: (e0, e1, x) => {
    const t = M.clamp01(M.div(fr(x - e0), fr(e1 - e0)));
    return fr(t * t * fr(3 - 2 * t));
  },
  smootherstep: (e0, e1, x) => {
    const t = M.clamp01(M.div(fr(x - e0), fr(e1 - e0)));
    return fr(t * t * t * fr(t * fr(t * 6 - 15) + 10));
  },
  mix: (a, b, t) => fr(fr(a * fr(1 - t)) + fr(b * t)),
};

// ---- vectors: plain [x, y, z] ---------------------------------------------------------

const v3 = (x, y, z) => [fr(x), fr(y), fr(z)];
export const V = {
  of: v3,
  splat: (a) => [a, a, a],
  add: (a, b) => v3(a[0] + b[0], a[1] + b[1], a[2] + b[2]),
  sub: (a, b) => v3(a[0] - b[0], a[1] - b[1], a[2] - b[2]),
  mul: (a, b) => v3(a[0] * b[0], a[1] * b[1], a[2] * b[2]),
  div: (a, b) => [M.div(a[0], b[0]), M.div(a[1], b[1]), M.div(a[2], b[2])],
  scale: (a, s) => v3(a[0] * s, a[1] * s, a[2] * s),
  madd: (a, b, c) => v3(fr(a[0] * b[0]) + c[0], fr(a[1] * b[1]) + c[1], fr(a[2] * b[2]) + c[2]),
  dot: (a, b) => fr(a[0] * b[0] + a[1] * b[1] + a[2] * b[2]),
  cross: (a, b) => v3(a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]),
  length: (a) => fr(Math.sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2])),
  distance: (a, b) => fr(Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2])),
  normalize: (a) => {
    const l2 = fr(a[0] * a[0] + a[1] * a[1] + a[2] * a[2]);
    if (!(l2 > 1e-35)) return [0, 0, 0];
    const l = fr(Math.sqrt(l2));
    return v3(a[0] / l, a[1] / l, a[2] / l);
  },
  neg: (a) => [-a[0], -a[1], -a[2]],
  abs: (a) => [Math.abs(a[0]), Math.abs(a[1]), Math.abs(a[2])],
  min: (a, b) => [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.min(a[2], b[2])],
  max: (a, b) => [Math.max(a[0], b[0]), Math.max(a[1], b[1]), Math.max(a[2], b[2])],
  map: (a, f) => [f(a[0]), f(a[1]), f(a[2])],
  map2: (a, b, f) => [f(a[0], b[0]), f(a[1], b[1]), f(a[2], b[2])],
  map3: (a, b, c, f) => [f(a[0], b[0], c[0]), f(a[1], b[1], c[1]), f(a[2], b[2], c[2])],
  project: (a, b) => {
    const l = V.dot(b, b);
    return l === 0 ? [0, 0, 0] : V.scale(b, fr(V.dot(a, b) / l));
  },
  reflect: (a, n) => {
    const u = V.normalize(n);
    return V.sub(a, V.scale(u, fr(2 * V.dot(u, a))));
  },
  refract: (a, n, eta) => {
    const u = V.normalize(n), d = V.dot(u, a);
    const k = fr(1 - eta * eta * (1 - d * d));
    return k < 0 ? [0, 0, 0] : V.sub(V.scale(a, eta), V.scale(u, fr(eta * d + Math.sqrt(k))));
  },
  faceforward: (a, i, r) => (V.dot(r, i) < 0 ? a : V.neg(a)),
  mix: (a, b, t) => [M.mix(a[0], b[0], t), M.mix(a[1], b[1], t), M.mix(a[2], b[2], t)],
  eq: (a, b, eps) => Math.abs(a[0] - b[0]) <= eps && Math.abs(a[1] - b[1]) <= eps && Math.abs(a[2] - b[2]) <= eps,
};

// ---- rotations: quaternions as [w, x, y, z], like Blender ------------------------------

export const Q = {
  identity: () => [1, 0, 0, 0],
  mul: (a, b) => [
    fr(a[0] * b[0] - a[1] * b[1] - a[2] * b[2] - a[3] * b[3]),
    fr(a[0] * b[1] + a[1] * b[0] + a[2] * b[3] - a[3] * b[2]),
    fr(a[0] * b[2] + a[2] * b[0] + a[3] * b[1] - a[1] * b[3]),
    fr(a[0] * b[3] + a[3] * b[0] + a[1] * b[2] - a[2] * b[1])],
  normalize: (q) => {
    const l = Math.hypot(q[0], q[1], q[2], q[3]);
    return l > 0 ? [fr(q[0] / l), fr(q[1] / l), fr(q[2] / l), fr(q[3] / l)] : [1, 0, 0, 0];
  },
  invert: (q) => [q[0], -q[1], -q[2], -q[3]],
  // XYZ Euler angles, as Blender's to_quaternion(EulerXYZ)
  fromEuler: (e) => {
    const ti = e[0] * 0.5, tj = e[1] * 0.5, th = e[2] * 0.5;
    const ci = Math.cos(ti), cj = Math.cos(tj), ch = Math.cos(th);
    const si = Math.sin(ti), sj = Math.sin(tj), sh = Math.sin(th);
    const cc = ci * ch, cs = ci * sh, sc = si * ch, ss = si * sh;
    return [fr(cj * cc + sj * ss), fr(cj * sc - sj * cs), fr(cj * ss + sj * cc), fr(cj * cs - sj * sc)];
  },
  toMat3: (q) => {
    const q0 = Math.SQRT2 * q[0], q1 = Math.SQRT2 * q[1], q2 = Math.SQRT2 * q[2], q3 = Math.SQRT2 * q[3];
    const qda = q0 * q1, qdb = q0 * q2, qdc = q0 * q3, qaa = q1 * q1, qab = q1 * q2, qac = q1 * q3;
    const qbb = q2 * q2, qbc = q2 * q3, qcc = q3 * q3;
    // columns x, y, z
    return [1 - qbb - qcc, qdc + qab, -qdb + qac,
            -qdc + qab, 1 - qaa - qcc, qda + qbc,
            qdb + qac, -qda + qbc, 1 - qaa - qbb];
  },
  fromMat3: (m) => {
    // m: columns x, y, z (a rotation). Blender's normalized_to_quat_fast
    const m00 = m[0], m01 = m[1], m02 = m[2], m10 = m[3], m11 = m[4], m12 = m[5], m20 = m[6], m21 = m[7], m22 = m[8];
    let q;
    if (m22 < 0) {
      if (m00 > m11) {
        const t = 1 + m00 - m11 - m22;
        let s = 2 * Math.sqrt(t);
        if (m12 < m21) s = -s;
        q = [(m12 - m21) / s, 0.25 * s, (m01 + m10) / s, (m20 + m02) / s];
        if (t === 1 && q[0] === 0 && q[2] === 0 && q[3] === 0) q[1] = 1;
      } else {
        const t = 1 - m00 + m11 - m22;
        let s = 2 * Math.sqrt(t);
        if (m20 < m02) s = -s;
        q = [(m20 - m02) / s, (m01 + m10) / s, 0.25 * s, (m12 + m21) / s];
        if (t === 1 && q[0] === 0 && q[1] === 0 && q[3] === 0) q[2] = 1;
      }
    } else if (m00 < -m11) {
      const t = 1 - m00 - m11 + m22;
      let s = 2 * Math.sqrt(t);
      if (m01 < m10) s = -s;
      q = [(m01 - m10) / s, (m20 + m02) / s, (m12 + m21) / s, 0.25 * s];
      if (t === 1 && q[0] === 0 && q[1] === 0 && q[2] === 0) q[3] = 1;
    } else {
      const t = 1 + m00 + m11 + m22;
      const s = 2 * Math.sqrt(t);
      q = [0.25 * s, (m12 - m21) / s, (m20 - m02) / s, (m01 - m10) / s];
      if (t === 1 && q[1] === 0 && q[2] === 0 && q[3] === 0) q[0] = 1;
    }
    return [fr(q[0]), fr(q[1]), fr(q[2]), fr(q[3])];
  },
  toEuler: (q) => M3.toEuler(Q.toMat3(Q.normalize(q))),
  rotate: (q, v) => {
    const m = Q.toMat3(q);
    return v3(m[0] * v[0] + m[3] * v[1] + m[6] * v[2], m[1] * v[0] + m[4] * v[1] + m[7] * v[2],
              m[2] * v[0] + m[5] * v[1] + m[8] * v[2]);
  },
  // Align Rotation to Vector. axis: 0, 1 or 2; pivot: -1 for auto, else an axis
  align: (old, factor, vector, axis, pivot) => {
    if (vector[0] === 0 && vector[1] === 0 && vector[2] === 0) return old;
    const unit = (k) => [k === 0 ? 1 : 0, k === 1 ? 1 : 0, k === 2 ? 1 : 0];
    const oldAxis = Q.rotate(old, unit(axis));
    if (pivot < 0) {
      const newAxis = V.normalize(vector);
      let rotAxis = V.cross(oldAxis, newAxis);
      const zero = (a) => a[0] === 0 && a[1] === 0 && a[2] === 0;
      if (zero(rotAxis)) {
        rotAxis = V.cross(oldAxis, [1, 0, 0]);
        if (zero(rotAxis)) rotAxis = V.cross(oldAxis, [0, 1, 0]);
      }
      const d = V.dot(oldAxis, newAxis);
      const full = d >= 0 ? 2 * Math.asin(Math.min(1, V.length(V.sub(newAxis, oldAxis)) / 2)) :
        Math.PI - 2 * Math.asin(Math.min(1, V.length(V.add(newAxis, oldAxis)) / 2));
      return Q.mul(Q.fromAxisAngle(rotAxis, fr(factor * fr(full))), old);
    }
    if (axis === pivot) return old;
    const pivotAxis = Q.rotate(old, unit(pivot));
    // the signed angle from the vector to the old axis, seen along the pivot
    const flatten = (v) => V.sub(v, V.scale(pivotAxis, V.dot(v, pivotAxis)));
    const a = V.normalize(flatten(vector)), b = V.normalize(flatten(oldAxis)), d = V.dot(a, b);
    let full = d >= 0 ? 2 * Math.asin(Math.min(1, V.length(V.sub(b, a)) / 2)) :
      Math.PI - 2 * Math.asin(Math.min(1, V.length(V.add(b, a)) / 2));
    if (V.dot(V.cross(b, a), pivotAxis) < 0) full = 2 * Math.PI - full;
    if (full > Math.PI) full -= 2 * Math.PI;
    return Q.mul(Q.fromAxisAngle(pivotAxis, fr(factor * fr(full))), old);
  },
  fromAxisAngle: (axis, angle) => {
    const a = V.normalize(axis);
    if (a[0] === 0 && a[1] === 0 && a[2] === 0) return [1, 0, 0, 0];
    const s = Math.sin(angle / 2);
    return [fr(Math.cos(angle / 2)), fr(a[0] * s), fr(a[1] * s), fr(a[2] * s)];
  },
};

export const M3 = {
  mul: (a, b) => {
    const o = new Array(9);
    for (let c = 0; c < 3; c++) for (let r = 0; r < 3; r++)
      o[c * 3 + r] = a[r] * b[c * 3] + a[3 + r] * b[c * 3 + 1] + a[6 + r] * b[c * 3 + 2];
    return o;
  },
  // Blender's normalized mat3 -> EulerXYZ (the first of its two solutions, like to_euler)
  toEuler: (m) => {
    const cy = Math.hypot(m[0], m[1]);
    let e1, e2;
    if (cy > 16 * 1.1920928955078125e-7) {
      e1 = [Math.atan2(m[5], m[8]), Math.atan2(-m[2], cy), Math.atan2(m[1], m[0])];
      e2 = [Math.atan2(-m[5], -m[8]), Math.atan2(-m[2], -cy), Math.atan2(-m[1], -m[0])];
    } else {
      e1 = [Math.atan2(-m[7], m[4]), Math.atan2(-m[2], cy), 0];
      e2 = e1;
    }
    const pick = Math.abs(e1[0]) + Math.abs(e1[1]) + Math.abs(e1[2]) > Math.abs(e2[0]) + Math.abs(e2[1]) + Math.abs(e2[2]) ? e2 : e1;
    return v3(pick[0], pick[1], pick[2]);
  },
};

// ---- hashes and noise: Blender's own (BLI noise.cc) -------------------------------------

const rot = (x, k) => (x << k) | (x >>> (32 - k));
function hashFinal(a, b, c) {
  c ^= b; c = (c - rot(b, 14)) | 0;
  a ^= c; a = (a - rot(c, 11)) | 0;
  b ^= a; b = (b - rot(a, 25)) | 0;
  c ^= b; c = (c - rot(b, 16)) | 0;
  a ^= c; a = (a - rot(c, 4)) | 0;
  b ^= a; b = (b - rot(a, 14)) | 0;
  c ^= b; c = (c - rot(b, 24)) | 0;
  return c >>> 0;
}
export function hash1(kx) {
  const i = (0xdeadbeef + (1 << 2) + 13) | 0;
  return hashFinal((i + kx) | 0, i, i);
}
export function hash2(kx, ky) {
  const i = (0xdeadbeef + (2 << 2) + 13) | 0;
  return hashFinal((i + kx) | 0, (i + ky) | 0, i);
}
export function hash3(kx, ky, kz) {
  const i = (0xdeadbeef + (3 << 2) + 13) | 0;
  return hashFinal((i + kx) | 0, (i + ky) | 0, (i + kz) | 0);
}
export function hash4(kx, ky, kz, kw) {
  const i = (0xdeadbeef + (4 << 2) + 13) | 0;
  let a = (i + kx) | 0, b = (i + ky) | 0, c = (i + kz) | 0;
  a = (a - c) | 0; a ^= rot(c, 4); c = (c + b) | 0;
  b = (b - a) | 0; b ^= rot(a, 6); a = (a + c) | 0;
  c = (c - b) | 0; c ^= rot(b, 8); b = (b + a) | 0;
  a = (a - c) | 0; a ^= rot(c, 16); c = (c + b) | 0;
  b = (b - a) | 0; b ^= rot(a, 19); a = (a + c) | 0;
  c = (c - b) | 0; c ^= rot(b, 4); b = (b + a) | 0;
  return hashFinal((a + kw) | 0, b, c);
}
const bits = (f) => { F32[0] = f; return U32[0]; };
const u01 = (k) => fr(fr(k) / 4294967296);
export const hashToFloat2 = (kx, ky) => u01(hash2(kx, ky));
export const hashToFloat3 = (kx, ky, kz) => u01(hash3(kx, ky, kz));
const hff1 = (x) => u01(hash1(bits(x)));
const hff2 = (x, y) => u01(hash2(bits(x), bits(y)));
const hff3 = (x, y, z) => u01(hash3(bits(x), bits(y), bits(z)));
const hff4 = (x, y, z, w) => u01(hash4(bits(x), bits(y), bits(z), bits(w)));
export const hashFloat = { f1: hff1, f2: hff2, f3: hff3, f4: hff4 };

const fade = (t) => t * t * t * (t * (t * 6 - 15) + 10);
const lerp = (a, b, t) => (1 - t) * a + t * b;
const grad1 = (h, x) => { h &= 15; const g = 1 + (h & 7); return (h & 8 ? -g : g) * x; };
const grad2 = (h, x, y) => {
  h &= 7;
  const u = h < 4 ? x : y, v = 2 * (h < 4 ? y : x);
  return (h & 1 ? -u : u) + (h & 2 ? -v : v);
};
const grad3 = (h, x, y, z) => {
  h &= 15;
  const u = h < 8 ? x : y, vt = h === 12 || h === 14 ? x : z, v = h < 4 ? y : vt;
  return (h & 1 ? -u : u) + (h & 2 ? -v : v);
};
const grad4 = (h, x, y, z, w) => {
  h &= 31;
  const u = h < 24 ? x : y, v = h < 16 ? y : z, s = h < 8 ? z : w;
  return (h & 1 ? -u : u) + (h & 2 ? -v : v) + (h & 4 ? -s : s);
};
// Blender repeats the noise every 100000 units, with C's fmod (the sign of the dividend)
const wrapPos = (p) => fr(fr(p % 100000) + (Math.abs(p) >= 1000000 ? 0.5 : 0));

function perlin1(x) {
  x = wrapPos(x);
  const X = Math.floor(x), fx = fr(x - X), u = fade(fx);
  return fr(lerp(grad1(hash1(X), fx), grad1(hash1(X + 1), fx - 1), u) * 0.25);
}
function perlin2(x, y) {
  x = wrapPos(x); y = wrapPos(y);
  const X = Math.floor(x), Y = Math.floor(y), fx = fr(x - X), fy = fr(y - Y), u = fade(fx), v = fade(fy);
  const u1 = 1 - u;
  const r = (1 - v) * (grad2(hash2(X, Y), fx, fy) * u1 + grad2(hash2(X + 1, Y), fx - 1, fy) * u) +
    v * (grad2(hash2(X, Y + 1), fx, fy - 1) * u1 + grad2(hash2(X + 1, Y + 1), fx - 1, fy - 1) * u);
  return fr(r * 0.6616);
}
function perlin3(x, y, z) {
  x = wrapPos(x); y = wrapPos(y); z = wrapPos(z);
  const X = Math.floor(x), Y = Math.floor(y), Z = Math.floor(z);
  const fx = fr(x - X), fy = fr(y - Y), fz = fr(z - Z), u = fade(fx), v = fade(fy), w = fade(fz);
  const u1 = 1 - u, v1 = 1 - v;
  const r = (1 - w) * (v1 * (grad3(hash3(X, Y, Z), fx, fy, fz) * u1 + grad3(hash3(X + 1, Y, Z), fx - 1, fy, fz) * u) +
                       v * (grad3(hash3(X, Y + 1, Z), fx, fy - 1, fz) * u1 + grad3(hash3(X + 1, Y + 1, Z), fx - 1, fy - 1, fz) * u)) +
    w * (v1 * (grad3(hash3(X, Y, Z + 1), fx, fy, fz - 1) * u1 + grad3(hash3(X + 1, Y, Z + 1), fx - 1, fy, fz - 1) * u) +
         v * (grad3(hash3(X, Y + 1, Z + 1), fx, fy - 1, fz - 1) * u1 + grad3(hash3(X + 1, Y + 1, Z + 1), fx - 1, fy - 1, fz - 1) * u));
  return fr(r * 0.982);
}
function perlin4(x, y, z, w) {
  x = wrapPos(x); y = wrapPos(y); z = wrapPos(z); w = wrapPos(w);
  const X = Math.floor(x), Y = Math.floor(y), Z = Math.floor(z), W = Math.floor(w);
  const fx = fr(x - X), fy = fr(y - Y), fz = fr(z - Z), fw = fr(w - W);
  const u = fade(fx), v = fade(fy), t = fade(fz), s = fade(fw), u1 = 1 - u, v1 = 1 - v, t1 = 1 - t;
  const cube = (Wk, fwk) =>
    t1 * (v1 * (grad4(hash4(X, Y, Z, Wk), fx, fy, fz, fwk) * u1 + grad4(hash4(X + 1, Y, Z, Wk), fx - 1, fy, fz, fwk) * u) +
          v * (grad4(hash4(X, Y + 1, Z, Wk), fx, fy - 1, fz, fwk) * u1 + grad4(hash4(X + 1, Y + 1, Z, Wk), fx - 1, fy - 1, fz, fwk) * u)) +
    t * (v1 * (grad4(hash4(X, Y, Z + 1, Wk), fx, fy, fz - 1, fwk) * u1 + grad4(hash4(X + 1, Y, Z + 1, Wk), fx - 1, fy, fz - 1, fwk) * u) +
         v * (grad4(hash4(X, Y + 1, Z + 1, Wk), fx, fy - 1, fz - 1, fwk) * u1 + grad4(hash4(X + 1, Y + 1, Z + 1, Wk), fx - 1, fy - 1, fz - 1, fwk) * u));
  return fr(lerp(cube(W, fw), cube(W + 1, fw - 1), s) * 0.8344);
}
// signed Perlin noise of a point with `dim` coordinates
const perlin = [null,
  (p) => perlin1(p[0]), (p) => perlin2(p[0], p[1]), (p) => perlin3(p[0], p[1], p[2]),
  (p) => perlin4(p[0], p[1], p[2], p[3])];
const scaled = (p, s) => p.map((c) => fr(c * s));

function fractal(type, sgn, p, detail, roughness, lacunarity, offset, gain, normalize) {
  const whole = Math.trunc(detail), rmd = fr(detail - Math.floor(detail));
  if (type === 'FBM') {
    let fscale = 1, amp = 1, maxamp = 0, sum = 0;
    for (let i = 0; i <= whole; i++) {
      sum = fr(sum + fr(sgn(scaled(p, fscale)) * amp));
      maxamp = fr(maxamp + amp); amp = fr(amp * roughness); fscale = fr(fscale * lacunarity);
    }
    if (rmd !== 0) {
      const sum2 = fr(sum + fr(sgn(scaled(p, fscale)) * amp));
      return normalize ? fr(lerp(fr(0.5 * sum / maxamp + 0.5), fr(0.5 * sum2 / fr(maxamp + amp) + 0.5), rmd)) :
        fr(lerp(sum, sum2, rmd));
    }
    return normalize ? fr(0.5 * sum / maxamp + 0.5) : sum;
  }
  if (type === 'MULTIFRACTAL') {
    let value = 1, pwr = 1;
    for (let i = 0; i <= whole; i++) {
      value = fr(value * fr(pwr * sgn(p) + 1)); pwr = fr(pwr * roughness); p = scaled(p, lacunarity);
    }
    if (rmd !== 0) value = fr(value * fr(rmd * pwr * sgn(p) + 1));
    return value;
  }
  if (type === 'HETERO_TERRAIN') {
    let pwr = roughness, value = fr(offset + sgn(p));
    p = scaled(p, lacunarity);
    for (let i = 1; i <= whole; i++) {
      value = fr(value + fr(fr(sgn(p) + offset) * pwr * value)); pwr = fr(pwr * roughness); p = scaled(p, lacunarity);
    }
    if (rmd !== 0) value = fr(value + rmd * fr(fr(sgn(p) + offset) * pwr * value));
    return value;
  }
  if (type === 'HYBRID_MULTIFRACTAL') {
    let pwr = 1, value = 0, weight = 1;
    for (let i = 0; weight > 0.001 && i <= whole; i++) {
      weight = Math.min(weight, 1);
      const signal = fr(fr(sgn(p) + offset) * pwr);
      pwr = fr(pwr * roughness); value = fr(value + fr(weight * signal)); weight = fr(weight * fr(gain * signal));
      p = scaled(p, lacunarity);
    }
    if (rmd !== 0 && weight > 0.001) {
      weight = Math.min(weight, 1);
      value = fr(value + rmd * weight * fr(fr(sgn(p) + offset) * pwr));
    }
    return value;
  }
  if (type === 'RIDGED_MULTIFRACTAL') {
    let pwr = roughness, signal = fr(offset - Math.abs(sgn(p)));
    signal = fr(signal * signal);
    let value = signal, weight = 1;
    for (let i = 1; i <= whole; i++) {
      p = scaled(p, lacunarity);
      weight = M.clamp01(fr(signal * gain));
      signal = fr(offset - Math.abs(sgn(p)));
      signal = fr(fr(signal * signal) * weight);
      value = fr(value + fr(signal * pwr)); pwr = fr(pwr * roughness);
    }
    return value;
  }
  return 0;
}
const seedOffset = (seed, k) => fr(100 + hff2(seed, k) * 100);
const seedOffsets = (dim, seed) => (dim === 1 ? [fr(100 + hff1(seed) * 100)] :
  Array.from({ length: dim }, (_, k) => seedOffset(seed, k)));
const addv = (a, b) => a.map((c, i) => fr(c + b[i]));
function distort(dim, p, strength) {
  if (strength === 0) return p;
  const sgn = perlin[dim];
  return p.map((c, k) => fr(c + fr(sgn(addv(p, seedOffsets(dim, k))) * strength)));
}
// The Noise Texture node. p: the point already multiplied by Scale, `dim` numbers.
export function noise(dim, type, normalize, p, detail, roughness, lacunarity, offset, gain, distortion) {
  detail = M.clamp(detail, 0, 15); roughness = Math.max(roughness, 0);
  return fractal(type, perlin[dim], distort(dim, p, distortion), detail, roughness, lacunarity, offset, gain, normalize);
}
const COLOR_SEEDS = [null, [1, 2], [2, 3], [3, 4], [4, 5]];
export function noiseColor(dim, type, normalize, p, detail, roughness, lacunarity, offset, gain, distortion) {
  detail = M.clamp(detail, 0, 15); roughness = Math.max(roughness, 0);
  p = distort(dim, p, distortion);
  const one = (q) => fractal(type, perlin[dim], q, detail, roughness, lacunarity, offset, gain, normalize);
  const [s1, s2] = COLOR_SEEDS[dim];
  return [one(p), one(addv(p, seedOffsets(dim, s1))), one(addv(p, seedOffsets(dim, s2))), 1];
}
// the point a noise node samples: its Vector and W, times Scale, in `dim` dimensions
export const noisePoint = (dim, v, w, s) => (dim === 1 ? [fr(w * s)] : dim === 2 ? [fr(v[0] * s), fr(v[1] * s)] :
  dim === 3 ? [fr(v[0] * s), fr(v[1] * s), fr(v[2] * s)] : [fr(v[0] * s), fr(v[1] * s), fr(v[2] * s), fr(w * s)]);
// White Noise Texture
export const whiteNoise = (dim, p) => (dim === 1 ? hff1(p[0]) : dim === 2 ? hff2(p[0], p[1]) :
  dim === 3 ? hff3(p[0], p[1], p[2]) : hff4(p[0], p[1], p[2], p[3]));

// Random Value, by element ID and seed
export const R = {
  float: (min, max, id, seed) => fr(hashToFloat2(seed, id) * fr(max - min) + min),
  vector: (min, max, id, seed) => v3(hashToFloat3(seed, id, 0) * fr(max[0] - min[0]) + min[0],
                                     hashToFloat3(seed, id, 1) * fr(max[1] - min[1]) + min[1],
                                     hashToFloat3(seed, id, 2) * fr(max[2] - min[2]) + min[2]),
  int: (min, max, id, seed) => {
    if (min > max) { const t = min; min = max; max = t; }
    const h = hash2(id, seed), range = ((max >>> 0) - (min >>> 0) + 1) >>> 0;
    return ((min >>> 0) + (range === 0 ? h : h % range)) | 0;
  },
  bool: (probability, id, seed) => hashToFloat2(id, seed) <= probability,
};

// Blender's RandomNumberGenerator: a 48-bit linear congruential generator
export class Rng {
  constructor(seed = 0) { this.hi = (seed >>> 8) & 0xffffff; this.lo = ((seed & 0xff) << 16) | 0x330e; }
  step() {
    // x = (0x5DEECE66D * x + 0xB) mod 2^48, in two 24-bit halves
    const mlo = 0xe66d, mmid = 0xdeec, mhi = 0x5;
    const x0 = this.lo & 0xffff, x1 = ((this.lo >>> 16) | (this.hi << 8)) & 0xffff, x2 = (this.hi >>> 8) & 0xffff;
    let r0 = x0 * mlo + 0xb;
    let r1 = x1 * mlo + x0 * mmid + Math.floor(r0 / 65536);
    let r2 = x2 * mlo + x1 * mmid + x0 * mhi + Math.floor(r1 / 65536);
    r0 %= 65536; r1 %= 65536; r2 %= 65536;
    this.lo = r0 | ((r1 & 0xff) << 16);
    this.hi = (r1 >>> 8) | (r2 << 8);
  }
  int32() { this.step(); return ((this.hi << 7) | (this.lo >>> 17)) | 0; }   // bits 17..48
  float() { return fr(fr(this.int32()) / 2147483648); }
  roundProbabilistic(x) {
    const i = Math.trunc(x);
    return i + (this.float() < fr(x - i) ? 1 : 0);
  }
  barycentric() {
    let a = this.float(), b = this.float();
    if (fr(a + b) > 1) { a = fr(1 - a); b = fr(1 - b); }
    return [a, b, fr(fr(1 - a) - b)];
  }
}

// ---- geometry -------------------------------------------------------------------------

const SIZE = { FLOAT: 1, INT: 1, BOOLEAN: 1, FLOAT_VECTOR: 3, FLOAT_COLOR: 4, QUATERNION: 4, FLOAT2: 2 };
export function column(type, n) {
  if (type === 'INT') return new Int32Array(n);
  if (type === 'BOOLEAN') return new Uint8Array(n);
  const out = new Float32Array(n * SIZE[type]);
  if (type === 'QUATERNION') for (let i = 0; i < n; i++) out[4 * i] = 1;
  return out;
}

export class Mesh {
  constructor(positions, faceOffsets, cornerVerts) {
    this.positions = positions;           // Float32Array, 3 per vertex
    this.faceOffsets = faceOffsets;       // Int32Array: where each face's corners start (+ the end)
    this.cornerVerts = cornerVerts;       // Int32Array: a vertex for every corner
    this.attrs = new Map();               // name -> { domain, type, data }
    this.materials = [];                  // material names; faces pick one with material_index
    this._cache = {};
  }
  get nVerts() { return this.positions.length / 3; }
  get nFaces() { return this.faceOffsets.length - 1; }
  get nCorners() { return this.cornerVerts.length; }
  size(domain) {
    return domain === 'POINT' ? this.nVerts : domain === 'FACE' ? this.nFaces : domain === 'CORNER' ? this.nCorners : 0;
  }
  with(changes) {
    const m = new Mesh(this.positions, this.faceOffsets, this.cornerVerts);
    m.attrs = new Map(this.attrs); m.materials = this.materials;
    if (this.edges) m.edges = this.edges;
    Object.assign(m, changes);
    return m;
  }
  faceNormals() {
    if (this._cache.fn) return this._cache.fn;
    const P = this.positions, cv = this.cornerVerts, fo = this.faceOffsets, nF = this.nFaces, out = new Float32Array(nF * 3);
    for (let f = 0; f < nF; f++) {
      const s = fo[f], cnt = fo[f + 1] - s;
      let nx, ny, nz;
      if (cnt === 3 || cnt === 4) {
        const a = cv[s] * 3, b = cv[s + 1] * 3, c = cv[s + 2] * 3;
        let ax, ay, az, bx, by, bz;
        if (cnt === 3) {
          ax = fr(P[a] - P[b]); ay = fr(P[a + 1] - P[b + 1]); az = fr(P[a + 2] - P[b + 2]);
          bx = fr(P[b] - P[c]); by = fr(P[b + 1] - P[c + 1]); bz = fr(P[b + 2] - P[c + 2]);
        } else {
          const d = cv[s + 3] * 3;
          ax = fr(P[a] - P[c]); ay = fr(P[a + 1] - P[c + 1]); az = fr(P[a + 2] - P[c + 2]);
          bx = fr(P[b] - P[d]); by = fr(P[b + 1] - P[d + 1]); bz = fr(P[b + 2] - P[d + 2]);
        }
        nx = fr(fr(ay * bz) - fr(az * by)); ny = fr(fr(az * bx) - fr(ax * bz)); nz = fr(fr(ax * by) - fr(ay * bx));
      } else {
        nx = ny = nz = 0;
        let p = cv[s + cnt - 1] * 3;
        for (let k = 0; k < cnt; k++) {
          const c = cv[s + k] * 3;
          nx += (P[p + 1] - P[c + 1]) * (P[p + 2] + P[c + 2]);
          ny += (P[p + 2] - P[c + 2]) * (P[p] + P[c]);
          nz += (P[p] - P[c]) * (P[p + 1] + P[c + 1]);
          p = c;
        }
      }
      const l = Math.sqrt(fr(nx * nx + ny * ny + nz * nz));
      if (l > 1e-35) { out[3 * f] = nx / l; out[3 * f + 1] = ny / l; out[3 * f + 2] = nz / l; } else out[3 * f + 2] = 1;
    }
    return (this._cache.fn = out);
  }
  // vertex normals: face normals weighted by the corner's angle, as Blender does
  vertNormals() {
    if (this._cache.vn) return this._cache.vn;
    const P = this.positions, cv = this.cornerVerts, fo = this.faceOffsets, nF = this.nFaces;
    const FN = this.faceNormals(), acc = new Float64Array(this.nVerts * 3), out = new Float32Array(this.nVerts * 3);
    for (let f = 0; f < nF; f++) {
      const s = fo[f], cnt = fo[f + 1] - s;
      for (let k = 0; k < cnt; k++) {
        const v = cv[s + k] * 3, p = cv[s + (k + cnt - 1) % cnt] * 3, n = cv[s + (k + 1) % cnt] * 3;
        let ax = P[p] - P[v], ay = P[p + 1] - P[v + 1], az = P[p + 2] - P[v + 2];
        let bx = P[n] - P[v], by = P[n + 1] - P[v + 1], bz = P[n + 2] - P[v + 2];
        const la = Math.hypot(ax, ay, az), lb = Math.hypot(bx, by, bz);
        if (la === 0 || lb === 0) continue;
        ax /= la; ay /= la; az /= la; bx /= lb; by /= lb; bz /= lb;
        const w = Math.acos(Math.min(1, Math.max(-1, ax * bx + ay * by + az * bz)));
        acc[v] += FN[3 * f] * w; acc[v + 1] += FN[3 * f + 1] * w; acc[v + 2] += FN[3 * f + 2] * w;
      }
    }
    for (let v = 0; v < this.nVerts; v++) {
      const x = acc[3 * v], y = acc[3 * v + 1], z = acc[3 * v + 2], l = Math.hypot(x, y, z);
      if (l > 1e-35) { out[3 * v] = x / l; out[3 * v + 1] = y / l; out[3 * v + 2] = z / l; } else {
        // a vertex with no faces points away from the origin
        const px = P[3 * v], py = P[3 * v + 1], pz = P[3 * v + 2], pl = Math.hypot(px, py, pz);
        if (pl > 0) { out[3 * v] = px / pl; out[3 * v + 1] = py / pl; out[3 * v + 2] = pz / pl; } else out[3 * v + 2] = 1;
      }
    }
    return (this._cache.vn = out);
  }
  faceCenters() {
    if (this._cache.fc) return this._cache.fc;
    return (this._cache.fc = adaptDomain(this, this.positions, 'FLOAT_VECTOR', 'POINT', 'FACE'));
  }
  cornerFaces() {
    if (this._cache.cf) return this._cache.cf;
    const out = new Int32Array(this.nCorners), fo = this.faceOffsets;
    for (let f = 0; f < this.nFaces; f++) for (let c = fo[f]; c < fo[f + 1]; c++) out[c] = f;
    return (this._cache.cf = out);
  }
}

export class PointCloud {
  constructor(positions) { this.positions = positions; this.attrs = new Map(); }
  get nVerts() { return this.positions.length / 3; }
  size(domain) { return domain === 'POINT' ? this.nVerts : 0; }
  with(changes) { const p = new PointCloud(this.positions); p.attrs = new Map(this.attrs); return Object.assign(p, changes); }
}

// Instances: each one is a reference (a Geometry) placed by a 4x4 matrix (column-major, 16 numbers)
export class Instances {
  constructor(references, refIndex, transforms) {
    this.references = references; this.refIndex = refIndex; this.transforms = transforms; this.attrs = new Map();
  }
  get count() { return this.refIndex.length; }
  size(domain) { return domain === 'INSTANCE' ? this.count : 0; }
  get positions() {
    const n = this.count, out = new Float32Array(n * 3), T = this.transforms;
    for (let i = 0; i < n; i++) { out[3 * i] = T[16 * i + 12]; out[3 * i + 1] = T[16 * i + 13]; out[3 * i + 2] = T[16 * i + 14]; }
    return out;
  }
  with(changes) {
    const p = new Instances(this.references, this.refIndex, this.transforms);
    p.attrs = new Map(this.attrs);
    return Object.assign(p, changes);
  }
}

export class Geometry {
  constructor(parts = {}) { this.mesh = parts.mesh || null; this.points = parts.points || null; this.instances = parts.instances || null; }
  with(parts) { return new Geometry({ mesh: this.mesh, points: this.points, instances: this.instances, ...parts }); }
  get empty() { return !this.mesh && !this.points && !this.instances; }
}
export const EMPTY = new Geometry();
const COMPONENTS = [['mesh', 'POINT'], ['points', 'POINT'], ['instances', 'INSTANCE']];

// ---- attributes across domains ----------------------------------------------------------

// Move a mesh attribute from one domain to another, as Blender interpolates them.
export function adaptDomain(mesh, data, type, from, to) {
  if (from === to) return data;
  const sz = SIZE[type], fo = mesh.faceOffsets, cv = mesh.cornerVerts, nF = mesh.nFaces, nV = mesh.nVerts, nC = mesh.nCorners;
  const isBool = type === 'BOOLEAN';
  const out = column(type, mesh.size(to));
  if (type === 'QUATERNION') out.fill(0);
  if (from === 'POINT' && to === 'CORNER') {
    for (let c = 0; c < nC; c++) for (let k = 0; k < sz; k++) out[c * sz + k] = data[cv[c] * sz + k];
  } else if (from === 'FACE' && to === 'CORNER') {
    for (let f = 0; f < nF; f++) for (let c = fo[f]; c < fo[f + 1]; c++) for (let k = 0; k < sz; k++) out[c * sz + k] = data[f * sz + k];
  } else if (from === 'POINT' && to === 'FACE' || from === 'CORNER' && to === 'FACE') {
    const corner = from === 'CORNER';
    for (let f = 0; f < nF; f++) {
      const s = fo[f], e = fo[f + 1];
      if (isBool) {
        let all = 1;
        for (let c = s; c < e; c++) if (!data[corner ? c : cv[c]]) { all = 0; break; }
        out[f] = all;
      } else {
        for (let k = 0; k < sz; k++) {
          let sum = 0;
          for (let c = s; c < e; c++) sum = fr(sum + data[(corner ? c : cv[c]) * sz + k]);
          out[f * sz + k] = type === 'INT' ? Math.round(sum / (e - s)) : fr(sum / (e - s));
        }
      }
    }
  } else if (from === 'FACE' && to === 'POINT' || from === 'CORNER' && to === 'POINT') {
    const corner = from === 'CORNER', count = new Int32Array(nV), sum = new Float64Array(nV * sz);
    for (let f = 0; f < nF; f++) for (let c = fo[f]; c < fo[f + 1]; c++) {
      const v = cv[c], src = corner ? c : f;
      count[v]++;
      if (isBool) { if (data[src]) out[v] = 1; } else for (let k = 0; k < sz; k++) sum[v * sz + k] = fr(sum[v * sz + k] + data[src * sz + k]);
    }
    if (!isBool) for (let v = 0; v < nV; v++) if (count[v]) for (let k = 0; k < sz; k++)
      out[v * sz + k] = type === 'INT' ? Math.round(sum[v * sz + k] / count[v]) : fr(sum[v * sz + k] / count[v]);
  } else {
    throw new Error(`CodeNodes: attributes can't move from ${from} to ${to} yet`);
  }
  return out;
}

// What a field sees while it is evaluated: one component of a geometry, on one domain.
class Context {
  constructor(geometry, kind, domain) {
    this.geometry = geometry; this.kind = kind; this.domain = domain;
    this.comp = geometry[kind];
    this.n = this.comp ? this.comp.size(domain) : 0;
  }
  position() {
    const c = this.comp;
    if (this.kind !== 'mesh' || this.domain === 'POINT') return c.positions;
    if (this.domain === 'FACE') return c.faceCenters();
    return adaptDomain(c, c.positions, 'FLOAT_VECTOR', 'POINT', this.domain);
  }
  normal() {
    const c = this.comp;
    if (this.kind !== 'mesh') { const out = new Float32Array(this.n * 3); for (let i = 0; i < this.n; i++) out[3 * i + 2] = 1; return out; }
    if (this.domain === 'FACE') return c.faceNormals();
    if (this.domain === 'POINT') return c.vertNormals();
    // corners: the face's normal where the face is flat, the vertex's where it is smooth
    const sharp = c.attrs.get('sharp_face'), FN = c.faceNormals(), VN = c.vertNormals(), CF = c.cornerFaces();
    const out = new Float32Array(this.n * 3);
    for (let k = 0; k < this.n; k++) {
      const f = CF[k], flat = sharp && sharp.data[f], src = flat ? FN : VN, j = (flat ? f : c.cornerVerts[k]) * 3;
      out[3 * k] = src[j]; out[3 * k + 1] = src[j + 1]; out[3 * k + 2] = src[j + 2];
    }
    return out;
  }
  // an attribute by name on this domain, converted to `type`; zeros when it isn't there
  attr(name, type) {
    const a = this.comp && this.comp.attrs.get(name);
    if (!a) return column(type, this.n);
    let data = a.data;
    if (a.domain !== this.domain) {
      if (this.kind !== 'mesh') return column(type, this.n);
      data = adaptDomain(this.comp, data, a.type, a.domain, this.domain);
    }
    return a.type === type ? data : convertColumn(data, a.type, type, this.n);
  }
  has(name) { return !!(this.comp && this.comp.attrs.has(name)); }
  // element IDs: the "id" attribute when there is one, else the index
  id() {
    const a = this.comp && this.comp.attrs.get('id');
    if (a && a.domain === this.domain) return a.data;
    const out = new Int32Array(this.n);
    for (let i = 0; i < this.n; i++) out[i] = i;
    return out;
  }
}

function convertColumn(data, from, to, n) {
  const out = column(to, n), a = SIZE[from], b = SIZE[to];
  for (let i = 0; i < n; i++) {
    if (b === 1) {
      let v = a === 1 ? data[i] : a === 3 ? fr((data[3 * i] + data[3 * i + 1] + data[3 * i + 2]) / 3) :
        fr(0.2126 * data[4 * i] + 0.7152 * data[4 * i + 1] + 0.0722 * data[4 * i + 2]);
      out[i] = to === 'BOOLEAN' ? (v > 0 ? 1 : 0) : to === 'INT' ? M.toInt(v) : v;
    } else if (a === 1) {
      for (let k = 0; k < b; k++) out[i * b + k] = k === 3 ? 1 : data[i];
    } else {
      for (let k = 0; k < b; k++) out[i * b + k] = k < a ? data[i * a + k] : 1;
    }
  }
  return out;
}

// A field result is a typed array, or one value for every element.
function col(value, type, n) {
  if (ArrayBuffer.isView(value)) return value;
  const out = column(type, n), sz = SIZE[type];
  if (sz === 1) out.fill(type === 'BOOLEAN' ? (value ? 1 : 0) : value);
  else for (let i = 0; i < n; i++) for (let k = 0; k < sz; k++) out[i * sz + k] = value[k];
  return out;
}
const selected = (sel, i) => sel === undefined || sel === true || (sel !== false && sel[i]);

// ---- mesh primitives --------------------------------------------------------------------

function flat(mesh) {
  mesh.attrs.set('sharp_face', { domain: 'FACE', type: 'BOOLEAN', data: new Uint8Array(mesh.nFaces).fill(1) });
  return mesh;
}

export function meshGrid(sizeX, sizeY, vertsX, vertsY, uvKey) {
  vertsX = Math.trunc(vertsX); vertsY = Math.trunc(vertsY);
  if (vertsX < 1 || vertsY < 1) return EMPTY;
  const ex = vertsX - 1, ey = vertsY - 1, P = new Float32Array(vertsX * vertsY * 3);
  const dx = ex === 0 ? 0 : fr(sizeX / ex), dy = ey === 0 ? 0 : fr(sizeY / ey), sx = ex / 2, sy = ey / 2;
  for (let x = 0; x < vertsX; x++) for (let y = 0; y < vertsY; y++) {
    const v = (x * vertsY + y) * 3;
    P[v] = fr(x - sx) * dx; P[v + 1] = fr(y - sy) * dy;
  }
  const nF = ex * ey, fo = new Int32Array(nF + 1), cv = new Int32Array(nF * 4);
  for (let f = 0; f <= nF; f++) fo[f] = f * 4;
  for (let x = 0; x < ex; x++) for (let y = 0; y < ey; y++) {
    const c = (x * ey + y) * 4, v = x * vertsY + y;
    cv[c] = v; cv[c + 1] = v + vertsY; cv[c + 2] = v + vertsY + 1; cv[c + 3] = v + 1;
  }
  const mesh = flat(new Mesh(P, fo, cv));
  if (uvKey && nF) {
    const uv = new Float32Array(nF * 4 * 3);
    for (let c = 0; c < cv.length; c++) {
      const v = cv[c] * 3;
      uv[3 * c] = fr(fr(P[v] + fr(sizeX * 0.5)) / sizeX); uv[3 * c + 1] = fr(fr(P[v + 1] + fr(sizeY * 0.5)) / sizeY);
    }
    mesh.attrs.set(uvKey, { domain: 'CORNER', type: 'FLOAT_VECTOR', data: uv });
  }
  return new Geometry({ mesh });
}

// ---- nodes that change a geometry --------------------------------------------------------

// fields(c) is called once for each part of the geometry and answers
// { selection, position, offset }: each a typed array, one value, or left out.
export function setPosition(geometry, fields) {
  const parts = {};
  for (const [kind, domain] of COMPONENTS) {
    const comp = geometry[kind];
    if (!comp) continue;
    const c = new Context(geometry, kind, domain), f = fields(c), n = c.n;
    if (f.selection === false || (f.position === undefined && f.offset === undefined)) continue;
    const old = comp.positions, P = new Float32Array(old);
    const pos = f.position === undefined ? old : col(f.position, 'FLOAT_VECTOR', n);
    const off = f.offset === undefined ? null : col(f.offset, 'FLOAT_VECTOR', n), sel = f.selection;
    for (let i = 0; i < n; i++) {
      if (!selected(sel, i)) continue;
      const j = 3 * i;
      if (off) { P[j] = pos[j] + off[j]; P[j + 1] = pos[j + 1] + off[j + 1]; P[j + 2] = pos[j + 2] + off[j + 2]; }
      else { P[j] = pos[j]; P[j + 1] = pos[j + 1]; P[j + 2] = pos[j + 2]; }
    }
    if (kind === 'instances') {
      const T = new Float32Array(comp.transforms);
      for (let i = 0; i < n; i++) { T[16 * i + 12] = P[3 * i]; T[16 * i + 13] = P[3 * i + 1]; T[16 * i + 14] = P[3 * i + 2]; }
      parts[kind] = comp.with({ transforms: T });
    } else parts[kind] = comp.with({ positions: P });
  }
  return geometry.with(parts);
}

function withAttr(comp, name, attr) {
  const out = comp.with({});
  out.attrs.set(name, attr);
  return out;
}

export function setMaterial(geometry, material, fields) {
  const mesh = geometry.mesh;
  if (!mesh || !mesh.nFaces) return geometry;
  const sel = fields ? fields(new Context(geometry, 'mesh', 'FACE')).selection : true;
  if (sel === false) return geometry;
  const materials = mesh.materials.slice();
  let slot = materials.indexOf(material);
  if (slot < 0) { slot = materials.length; materials.push(material); }
  const old = mesh.attrs.get('material_index'), index = old ? new Int32Array(old.data) : new Int32Array(mesh.nFaces);
  for (let f = 0; f < mesh.nFaces; f++) if (selected(sel, f)) index[f] = slot;
  const out = withAttr(mesh, 'material_index', { domain: 'FACE', type: 'INT', data: index });
  out.materials = materials;
  return geometry.with({ mesh: out });
}

export function setShadeSmooth(geometry, domain, fields) {
  const mesh = geometry.mesh;
  if (!mesh || domain !== 'FACE') return geometry;
  const f = fields(new Context(geometry, 'mesh', 'FACE'));
  if (f.selection === false) return geometry;
  const n = mesh.nFaces, smooth = col(f.smooth, 'BOOLEAN', n), old = mesh.attrs.get('sharp_face');
  const sharp = old ? new Uint8Array(old.data) : new Uint8Array(n);
  for (let i = 0; i < n; i++) if (selected(f.selection, i)) sharp[i] = smooth[i] ? 0 : 1;
  return geometry.with({ mesh: withAttr(mesh, 'sharp_face', { domain: 'FACE', type: 'BOOLEAN', data: sharp }) });
}

const KIND_DOMAINS = { mesh: ['POINT', 'EDGE', 'FACE', 'CORNER'], points: ['POINT'], instances: ['INSTANCE'] };

// Capture Attribute and Store Named Attribute: evaluate fields on a domain and keep the
// values on the geometry under each key. items: [{ key, type }]
export function storeAttributes(geometry, domain, items, fields) {
  const parts = {};
  for (const kind of ['mesh', 'points', 'instances']) {
    let comp = geometry[kind];
    if (!comp || !KIND_DOMAINS[kind].includes(domain)) continue;
    const c = new Context(geometry, kind, domain), f = fields(c);
    if (f.selection === false) continue;
    comp = comp.with({});
    for (const item of items) {
      let data = col(f[item.key], item.type, c.n);
      if (f.selection !== undefined && f.selection !== true) {
        const old = c.attr(item.name || item.key, item.type), merged = new old.constructor(old), sz = SIZE[item.type];
        for (let i = 0; i < c.n; i++) if (f.selection[i]) for (let k = 0; k < sz; k++) merged[i * sz + k] = data[i * sz + k];
        data = merged;
      }
      comp.attrs.set(item.name || item.key, { domain, type: item.type, data });
    }
    parts[kind] = comp;
  }
  return geometry.with(parts);
}

// Evaluate a field on one part of a geometry: used by nodes that read from another geometry.
export function evaluate(geometry, kind, domain, fields) {
  return geometry[kind] ? fields(new Context(geometry, kind, domain)) : null;
}

export function domainSize(geometry, component) {
  const m = geometry.mesh, p = geometry.points, i = geometry.instances;
  if (component === 'MESH') return { points: m ? m.nVerts : 0, faces: m ? m.nFaces : 0, corners: m ? m.nCorners : 0, edges: m ? meshEdges(m).length / 2 : 0 };
  if (component === 'POINTCLOUD') return { points: p ? p.nVerts : 0 };
  if (component === 'INSTANCES') return { instances: i ? i.count : 0 };
  return { points: 0, splines: 0 };
}

// the unique edges of a mesh, in the order its faces first meet them
export function meshEdges(mesh) {
  if (mesh.edges) return mesh.edges;
  if (mesh._cache.edges) return mesh._cache.edges;
  const seen = new Map(), out = [], cv = mesh.cornerVerts, fo = mesh.faceOffsets, nV = mesh.nVerts;
  for (let f = 0; f < mesh.nFaces; f++) for (let c = fo[f]; c < fo[f + 1]; c++) {
    const a = cv[c], b = cv[c + 1 < fo[f + 1] ? c + 1 : fo[f]], key = a < b ? a * nV + b : b * nV + a;
    if (!seen.has(key)) { seen.set(key, out.length / 2); out.push(Math.min(a, b), Math.max(a, b)); }
  }
  return (mesh._cache.edges = Int32Array.from(out));
}

// Instances made into one real mesh. (Filled in with the instancing nodes below.)
export function realizeInstances(geometry) {
  if (!geometry.instances) return geometry;
  return realize(geometry);
}

// ---- triangles out ---------------------------------------------------------------------

// A geometry as plain triangle arrays for any engine: { positions, normals, indices,
// groups: [{ start, count, material }], materials }. Faces marked smooth share vertex
// normals; flat faces get their own. Instances are made real unless instances: false.
export function toTriangles(geometry, options = {}) {
  const mesh = (options.instances === false ? geometry : realizeInstances(geometry)).mesh;
  const yUp = options.yUp === true;
  if (!mesh || !mesh.nFaces) return { positions: new Float32Array(0), normals: new Float32Array(0), indices: new Uint32Array(0), groups: [], materials: [] };
  const P = mesh.positions, fo = mesh.faceOffsets, cv = mesh.cornerVerts, nF = mesh.nFaces;
  const sharp = mesh.attrs.get('sharp_face'), matAttr = mesh.attrs.get('material_index');
  const FN = mesh.faceNormals(), VN = sharp && allSet(sharp.data) ? null : mesh.vertNormals();
  const uvName = options.uv || firstUv(mesh), uvAttr = uvName ? mesh.attrs.get(uvName) : null;
  // faces sorted by material, so each material is one run of triangles
  const order = new Int32Array(nF);
  for (let f = 0; f < nF; f++) order[f] = f;
  if (matAttr) order.sort((a, b) => matAttr.data[a] - matAttr.data[b] || a - b);
  const pos = [], nor = [], uvs = uvAttr ? [] : null, idx = [], groups = [], smoothVert = new Map();
  let group = null;
  const emit = (corner, f, isFlat) => {
    const v = cv[corner];
    if (!isFlat && !uvAttr) {
      const hit = smoothVert.get(v);
      if (hit !== undefined) return hit;
    }
    const i = pos.length / 3, n = isFlat ? FN : VN, j = (isFlat ? f : v) * 3;
    pos.push(P[3 * v], P[3 * v + 1], P[3 * v + 2]); nor.push(n[j], n[j + 1], n[j + 2]);
    if (uvs) { const s = SIZE[uvAttr.type]; uvs.push(uvAttr.data[corner * s], uvAttr.data[corner * s + 1]); }
    if (!isFlat && !uvAttr) smoothVert.set(v, i);
    return i;
  };
  for (let o = 0; o < nF; o++) {
    const f = order[o], s = fo[f], cnt = fo[f + 1] - s, isFlat = !!(sharp && sharp.data[f]);
    const material = matAttr ? matAttr.data[f] : 0;
    if (!group || group.material !== material) { group = { start: idx.length, count: 0, material }; groups.push(group); }
    const first = emit(s, f, isFlat);
    let prev = emit(s + 1, f, isFlat);
    for (let k = 2; k < cnt; k++) { const cur = emit(s + k, f, isFlat); idx.push(first, prev, cur); prev = cur; }
    group.count = idx.length - group.start;
  }
  const positions = Float32Array.from(pos), normals = Float32Array.from(nor);
  if (yUp) for (const a of [positions, normals]) for (let i = 0; i < a.length; i += 3) { const y = a[i + 1]; a[i + 1] = a[i + 2]; a[i + 2] = -y; }
  const out = { positions, normals, indices: Uint32Array.from(idx), groups, materials: mesh.materials.slice() };
  if (uvs) out.uvs = Float32Array.from(uvs);
  return out;
}
const allSet = (a) => { for (let i = 0; i < a.length; i++) if (!a[i]) return false; return true; };
const firstUv = (mesh) => { for (const [name, a] of mesh.attrs) if (a.domain === 'CORNER' && (a.type === 'FLOAT2' || name === 'UVMap' || name === 'uv_map')) return name; return null; };

// ---- geometry carried inside a module ---------------------------------------------------

function bytes(text) {
  const bin = atob(text), out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}
export const u8 = (text) => bytes(text);
export const f32 = (text) => new Float32Array(bytes(text).buffer);
export const i32 = (text) => new Int32Array(bytes(text).buffer);

export function meshFromData(d) {
  const mesh = new Mesh(d.positions, d.faceOffsets, d.cornerVerts);
  if (d.sharp) mesh.attrs.set('sharp_face', { domain: 'FACE', type: 'BOOLEAN', data: d.sharp });
  if (d.materialIndex) mesh.attrs.set('material_index', { domain: 'FACE', type: 'INT', data: d.materialIndex });
  if (d.materials) mesh.materials = d.materials;
  if (d.edges) mesh.edges = d.edges;
  return new Geometry({ mesh });
}
// decode on first use, once
export function lazyMesh(make) {
  let made = null;
  return () => made || (made = meshFromData(make()));
}

// Anything that can stand in for a geometry input: a Geometry, the result of another
// module's build(), or plain { positions, indices } triangles (Blender coordinates, Z up).
export function asGeometry(value) {
  if (!value) return EMPTY;
  if (value instanceof Geometry) return value;
  if (typeof value === 'function') return asGeometry(value());
  if (value.positions && (value.indices || value.index)) {
    const idx = value.indices || value.index, nF = idx.length / 3, fo = new Int32Array(nF + 1);
    for (let f = 0; f <= nF; f++) fo[f] = 3 * f;
    return new Geometry({ mesh: new Mesh(Float32Array.from(value.positions), fo, Int32Array.from(idx)) });
  }
  throw new Error('CodeNodes: a geometry input takes a Geometry or { positions, indices }');
}

// Read parameters: defaults from the tree's inputs, clamped to their limits like Blender's sliders.
export function resolve(inputs, params) {
  const out = {};
  for (const input of inputs) {
    let v = params && params[input.name] !== undefined ? params[input.name] : input.default;
    if (input.type === 'GEOMETRY') { out[input.name] = asGeometry(v); continue; }
    if (input.type === 'INT') v = Math.trunc(v);
    if (input.type === 'BOOLEAN') v = !!v;
    if (typeof v === 'number') {
      if (input.min !== undefined && v < input.min) v = input.min;
      if (input.max !== undefined && v > input.max) v = input.max;
      if (input.type === 'FLOAT') v = fr(v);
    }
    out[input.name] = v;
  }
  return out;
}

export { Context, col, SIZE, fr };
