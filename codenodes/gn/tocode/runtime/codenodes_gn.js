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
  skip(n) { while (n-- > 0) this.step(); }
  int32() { this.step(); return ((this.hi << 7) | (this.lo >>> 17)) | 0; }   // bits 17..48
  float() { return fr(fr(this.int32()) / 2147483648); }
  roundProbabilistic(x) {
    const i = Math.trunc(x);
    return i + (fr(x - Math.floor(x)) > this.float() ? 1 : 0);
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
    // normals, triangles and search trees stay good while the shape itself is untouched
    if (!changes.positions && !changes.faceOffsets && !changes.cornerVerts) m._cache = this._cache;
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

// Instances made into one real mesh.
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

// ---- 4x4 matrices: 16 numbers, column by column -------------------------------------------

export const M4 = {
  identity: () => [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1],
  // location, rotation (quaternion) and scale as one matrix, as Blender's from_loc_rot_scale
  compose: (loc, q, s) => {
    const m = Q.toMat3(q);
    return [fr(m[0] * s[0]), fr(m[1] * s[0]), fr(m[2] * s[0]), 0, fr(m[3] * s[1]), fr(m[4] * s[1]), fr(m[5] * s[1]), 0,
            fr(m[6] * s[2]), fr(m[7] * s[2]), fr(m[8] * s[2]), 0, loc[0], loc[1], loc[2], 1];
  },
  mul: (a, b) => {
    const o = new Array(16);
    for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++)
      o[c * 4 + r] = fr(a[r] * b[c * 4] + a[4 + r] * b[c * 4 + 1] + a[8 + r] * b[c * 4 + 2] + a[12 + r] * b[c * 4 + 3]);
    return o;
  },
  translation: (t) => [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, t[0], t[1], t[2], 1],
  scaling: (s) => [s[0], 0, 0, 0, 0, s[1], 0, 0, 0, 0, s[2], 0, 0, 0, 0, 1],
  rotation: (q) => M4.compose([0, 0, 0], q, [1, 1, 1]),
};

// points moved by a matrix, into a new array
function movePoints(src, m, out, at) {
  for (let i = 0, j = at * 3; i < src.length; i += 3, j += 3) {
    const x = src[i], y = src[i + 1], z = src[i + 2];
    out[j] = fr(m[0] * x) + fr(m[4] * y) + fr(m[8] * z) + m[12];
    out[j + 1] = fr(m[1] * x) + fr(m[5] * y) + fr(m[9] * z) + m[13];
    out[j + 2] = fr(m[2] * x) + fr(m[6] * y) + fr(m[10] * z) + m[14];
  }
}

// ---- triangles inside the faces: Blender's own split of quads ------------------------------

Mesh.prototype.cornerTris = function () {
  if (this._cache.tris) return this._cache.tris;
  const P = this.positions, cv = this.cornerVerts, fo = this.faceOffsets, nF = this.nFaces;
  let nT = 0;
  for (let f = 0; f < nF; f++) nT += Math.max(0, fo[f + 1] - fo[f] - 2);
  const tris = new Int32Array(nT * 3), faces = new Int32Array(nT);
  let t = 0;
  for (let f = 0; f < nF; f++) {
    const s = fo[f], cnt = fo[f + 1] - s;
    if (cnt === 4) {
      const a = cv[s] * 3, b = cv[s + 1] * 3, c = cv[s + 2] * 3, d = cv[s + 3] * 3;
      const x2 = fr(P[b] - P[a]), y2 = fr(P[b + 1] - P[a + 1]), z2 = fr(P[b + 2] - P[a + 2]);
      const x3 = fr(P[c] - P[a]), y3 = fr(P[c + 1] - P[a + 1]), z3 = fr(P[c + 2] - P[a + 2]);
      const x4 = fr(P[d] - P[a]), y4 = fr(P[d + 1] - P[a + 1]), z4 = fr(P[d + 2] - P[a + 2]);
      const ax = fr(fr(y2 * z3) - fr(z2 * y3)), ay = fr(fr(z2 * x3) - fr(x2 * z3)), az = fr(fr(x2 * y3) - fr(y2 * x3));
      const bx = fr(fr(y4 * z3) - fr(z4 * y3)), by = fr(fr(z4 * x3) - fr(x4 * z3)), bz = fr(fr(x4 * y3) - fr(y4 * x3));
      if (fr(fr(fr(ax * bx) + fr(ay * by)) + fr(az * bz)) > 0) {
        tris[t * 3] = s; tris[t * 3 + 1] = s + 1; tris[t * 3 + 2] = s + 3; faces[t++] = f;
        tris[t * 3] = s + 1; tris[t * 3 + 1] = s + 2; tris[t * 3 + 2] = s + 3; faces[t++] = f;
      } else {
        tris[t * 3] = s; tris[t * 3 + 1] = s + 1; tris[t * 3 + 2] = s + 2; faces[t++] = f;
        tris[t * 3] = s; tris[t * 3 + 1] = s + 2; tris[t * 3 + 2] = s + 3; faces[t++] = f;
      }
    } else {
      // faces with more corners are fanned (Blender ear-clips them, so these can differ)
      for (let k = 2; k < cnt; k++) { tris[t * 3] = s; tris[t * 3 + 1] = s + k - 1; tris[t * 3 + 2] = s + k; faces[t++] = f; }
    }
  }
  return (this._cache.tris = { tris, faces, count: nT });
};

// corner normals: the face's where the face is flat, the vertex's where it is smooth
Mesh.prototype.normalsDomain = function () {
  const sharp = this.attrs.get('sharp_face');
  if (!sharp || !this.nFaces) return 'POINT';
  let on = 0;
  for (let i = 0; i < sharp.data.length; i++) if (sharp.data[i]) on++;
  return on === 0 ? 'POINT' : on === sharp.data.length ? 'FACE' : 'CORNER';
};

// ---- more mesh primitives -----------------------------------------------------------------

const quadMesh = (P, cv) => {
  const nF = cv.length / 4, fo = new Int32Array(nF + 1);
  for (let f = 0; f <= nF; f++) fo[f] = 4 * f;
  return flat(new Mesh(P, fo, cv));
};

export function meshCube(size, vx, vy, vz) {
  vx = Math.trunc(vx); vy = Math.trunc(vy); vz = Math.trunc(vz);
  if (vx < 1 || vy < 1 || vz < 1) return EMPTY;
  if (vx < 2 || vy < 2 || vz < 2) throw new Error('CodeNodes: a Cube needs at least 2 vertices on every side');
  const ex = vx - 1, ey = vy - 1, ez = vz - 1;
  const ring = vx * vy - (vx - 2) * (vy - 2), nV = vx * vy * vz - (vx - 2) * (vy - 2) * (vz - 2);
  const P = new Float32Array(nV * 3);
  const x0 = fr(-size[0] / 2), y0 = fr(-size[1] / 2), z0 = fr(-size[2] / 2);
  const dx = fr(size[0] / ex), dy = fr(size[1] / ey), dz = fr(size[2] / ez);
  let v = 0;
  const put = (x, y, z) => { P[v++] = x; P[v++] = y; P[v++] = z; };
  for (let z = 0; z < vz; z++) {
    const pz = z0 + fr(dz * z);
    for (let y = 0; y < vy; y++) {
      const py = y0 + fr(dy * y);
      if (z === 0 || z === ez || y === 0 || y === ey) for (let x = 0; x < vx; x++) put(x0 + fr(dx * x), py, pz);
      else { put(x0, py, pz); put(x0 + fr(dx * ex), py, pz); }
    }
  }
  const nF = 2 * (ex * ey + ey * ez + ez * ex), cv = new Int32Array(nF * 4);
  let c = 0;
  const quad = (a, b, d, e) => { cv[c++] = a; cv[c++] = b; cv[c++] = d; cv[c++] = e; };
  let s1 = 0, s2;
  for (let y = 0; y < ey; y++) { for (let x = 0; x < ex; x++) quad(s1 + x, s1 + vx + x, s1 + vx + x + 1, s1 + x + 1); s1 += vx; }
  s1 = 0; s2 = vx * vy;
  for (let z = 0; z < ez; z++) { for (let x = 0; x < ex; x++) quad(s1 + x, s1 + x + 1, s2 + x + 1, s2 + x); s1 = s2; s2 += ring; }
  s1 = vx * vy + (vz - 2) * ring; s2 = s1 + vx;
  for (let y = 0; y < ey; y++) { for (let x = 0; x < ex; x++) quad(s1 + x, s1 + x + 1, s2 + x + 1, s2 + x); s2 += vx; s1 += vx; }
  s1 = vx * ey; s2 = s1 + ring;
  for (let z = 0; z < ez; z++) {
    if (z === ez - 1) s2 += (vx - 2) * (vy - 2);
    for (let x = 0; x < ex; x++) quad(s1 + x, s2 + x, s2 + x + 1, s1 + x + 1);
    s2 += ring; s1 += ring;
  }
  s1 = 0; s2 = vx * vy;
  for (let z = 0; z < ez; z++) {
    for (let y = 0; y < ey; y++) {
      let a, b, d, e;
      if (z === 0 || y === 0) { a = s1 + vx * y; e = a + vx; } else { a = s1 + 2 * y + vx - 2; e = a + 2; }
      if (y === 0 || z === ez - 1) { b = s2 + vx * y; d = b + vx; } else { b = s2 + 2 * y + vx - 2; d = b + 2; }
      quad(a, b, d, e);
    }
    s1 += z === 0 ? vx * vy : ring; s2 += ring;
  }
  s1 = ex; s2 = s1 + vx * vy;
  for (let z = 0; z < ez; z++) {
    for (let y = 0; y < ey; y++) {
      let a, b, d, e;
      if (z === 0) { a = s1 + vx * y; e = a + vx; } else { a = s1 + 2 * y; e = a + 2; }
      if (z === ez - 1) { b = s2 + vx * y; d = b + vx; } else { b = s2 + 2 * y; d = b + 2; }
      if (y === ey - 1) { d = b + vx; e = a + vx; }
      quad(a, e, d, b);
    }
    s1 += z === 0 ? vx * vy : ring; s2 += ring;
  }
  return new Geometry({ mesh: quadMesh(P, cv) });
}

// Cone and Cylinder. fill: 'NONE', 'NGON' or 'TRIANGLE_FAN'. A cylinder has two equal radii.
export function meshCone(radiusTop, radiusBottom, depth, circle, side, fillSegs, fill, lift) {
  const g = coneMesh(radiusTop, radiusBottom, depth, circle, side, fillSegs, fill);
  if (!lift || !g.mesh) return g;
  // a Cone stands on its base; a Cylinder is centred
  const P = g.mesh.positions, up = fr(depth * 0.5);
  for (let i = 2; i < P.length; i += 3) P[i] = P[i] + up;
  return g;
}
function coneMesh(radiusTop, radiusBottom, depth, circle, side, fillSegs, fill) {
  circle = Math.trunc(circle); side = Math.trunc(side); fillSegs = Math.trunc(fillSegs);
  if (circle < 3 || side < 1 || fillSegs < 1) return EMPTY;
  const h = fr(0.5 * depth), topPoint = radiusTop === 0, botPoint = radiusBottom === 0;
  const topCentre = topPoint || fill === 'TRIANGLE_FAN', botCentre = botPoint || fill === 'TRIANGLE_FAN';
  if (topPoint && botPoint) {
    const P = new Float32Array((side + 1) * 3), d = fr(-2 * h / side), edges = new Int32Array(side * 2);
    for (let i = 0; i <= side; i++) P[3 * i + 2] = h + fr(d * i);
    for (let i = 0; i < side; i++) { edges[2 * i] = i; edges[2 * i + 1] = i + 1; }
    const line = new Mesh(P, new Int32Array(1), new Int32Array(0));
    line.edges = edges;
    return new Geometry({ mesh: line });
  }
  let quadRings = (topPoint ? 0 : fillSegs - 1) + (!topPoint && !botPoint ? side : side - 1) + (botPoint ? 0 : fillSegs - 1);
  const nV = (topCentre ? 1 : 0) + (topPoint ? 0 : circle * fillSegs) + circle * (side - 1) + (botPoint ? 0 : circle * fillSegs) + (botCentre ? 1 : 0);
  const P = new Float32Array(nV * 3), cx = new Float32Array(circle), cy = new Float32Array(circle);
  const delta = fr(2 * fr(Math.PI / circle));
  let angle = 0;
  for (let i = 0; i < circle; i++) { cx[i] = Math.cos(angle); cy[i] = Math.sin(angle); angle = fr(angle + delta); }
  let v = 0;
  const ringAt = (r, z) => { for (let j = 0; j < circle; j++) { P[v++] = cx[j] * r; P[v++] = cy[j] * r; P[v++] = z; } };
  if (topCentre) { P[v + 2] = h; v += 3; }
  if (!topPoint) { const d = fr(radiusTop / fillSegs); for (let i = 0; i < fillSegs; i++) ringAt(fr(d * (i + 1)), h); }
  const dr = fr(fr(radiusBottom - radiusTop) / side), dh = fr(fr(2 * h) / side);
  for (let i = 0; i < side - 1; i++) ringAt(fr(radiusTop + fr(dr * (i + 1))), fr(h - fr(dh * (i + 1))));
  if (!botPoint) { const d = fr(radiusBottom / fillSegs); for (let i = 0; i < fillSegs; i++) ringAt(fr(radiusBottom - fr(i * d)), -h); }
  if (botCentre) { P[v + 2] = -h; v += 3; }
  const first = topCentre ? 1 : 0, last = nV - 1, lastRing = last - circle;
  const sizes = [], cv = [];
  if (topCentre) for (let i = 0; i < circle; i++) { sizes.push(3); cv.push(first + i, first + (i + 1) % circle, 0); }
  else if (fill === 'NGON') { sizes.push(circle); for (let i = 0; i < circle; i++) cv.push(i); }
  for (let i = 0; i < quadRings; i++) {
    const a = first + i * circle, b = a + circle;
    for (let j = 0; j < circle; j++) { sizes.push(4); cv.push(a + j, b + j, b + (j + 1) % circle, a + (j + 1) % circle); }
  }
  if (botCentre) for (let i = 0; i < circle; i++) { sizes.push(3); cv.push(lastRing + i, last, lastRing + (i + 1) % circle); }
  else if (fill === 'NGON') { sizes.push(circle); for (let i = 0; i < circle; i++) cv.push(last - i); }
  const fo = new Int32Array(sizes.length + 1);
  for (let f = 0; f < sizes.length; f++) fo[f + 1] = fo[f] + sizes[f];
  return new Geometry({ mesh: flat(new Mesh(P, fo, Int32Array.from(cv))) });
}

export function meshUVSphere(radius, segments, rings) {
  segments = Math.trunc(segments); rings = Math.trunc(rings);
  if (segments < 3 || rings < 2) return EMPTY;
  const nV = segments * (rings - 1) + 2, P = new Float32Array(nV * 3);
  const dTheta = fr(Math.PI / rings), dPhi = fr(fr(2 * Math.PI) / segments);
  // Blender keeps the sphere's true normals with it, rather than working them out from the faces
  const normals = new Float32Array(nV * 3);
  P[2] = radius; normals[2] = 1;
  let v = 3;
  for (let ring = 1; ring < rings; ring++) {
    const theta = fr(ring * dTheta), st = fr(Math.sin(theta)), z = fr(Math.cos(theta));
    for (let s = 1; s <= segments; s++) {
      const phi = fr(s * dPhi), x = fr(st * fr(Math.cos(phi))), y = fr(st * fr(Math.sin(phi)));
      normals[v] = x; normals[v + 1] = y; normals[v + 2] = z;
      P[v++] = x * radius; P[v++] = y * radius; P[v++] = z * radius;
    }
  }
  P[v + 2] = -radius; normals[v + 2] = -1;
  const nF = segments * rings, fo = new Int32Array(nF + 1), cv = [];
  const next = (s) => (s === segments - 1 ? 0 : s + 1), last = nV - 1, lastRing = last - segments;
  for (let s = 0; s < segments; s++) cv.push(0, 1 + s, 1 + next(s));
  for (let ring = 1; ring < rings - 1; ring++) {
    const a = 1 + (ring - 1) * segments, b = a + segments;
    for (let s = 0; s < segments; s++) cv.push(a + s, b + s, b + next(s), a + next(s));
  }
  for (let s = 0; s < segments; s++) cv.push(last, lastRing + next(s), lastRing + s);
  for (let f = 0; f < nF; f++) fo[f + 1] = fo[f] + (f < segments || f >= nF - segments ? 3 : 4);
  const mesh = flat(new Mesh(P, fo, Int32Array.from(cv)));
  mesh._cache.vn = normals;
  return new Geometry({ mesh });
}

export function meshCircle(radius, verts, fill) {
  verts = Math.trunc(verts);
  if (verts < 3) return EMPTY;
  const fan = fill === 'TRIANGLE_FAN', P = new Float32Array((verts + (fan ? 1 : 0)) * 3), delta = fr(2 * fr(Math.PI / verts));
  for (let i = 0; i < verts; i++) { const a = fr(i * delta); P[3 * i] = fr(Math.cos(a)) * radius; P[3 * i + 1] = fr(Math.sin(a)) * radius; }
  let mesh;
  if (fill === 'NGON') {
    const cv = new Int32Array(verts);
    for (let i = 0; i < verts; i++) cv[i] = i;
    mesh = flat(new Mesh(P, Int32Array.of(0, verts), cv));
  } else if (fan) {
    const cv = new Int32Array(verts * 3), fo = new Int32Array(verts + 1);
    for (let i = 0; i < verts; i++) { cv[3 * i] = i; cv[3 * i + 1] = (i + 1) % verts; cv[3 * i + 2] = verts; fo[i + 1] = 3 * i + 3; }
    mesh = flat(new Mesh(P, fo, cv));
  } else {
    mesh = new Mesh(P, new Int32Array(1), new Int32Array(0));
    mesh.edges = new Int32Array(verts * 2);
    for (let i = 0; i < verts; i++) { mesh.edges[2 * i] = i; mesh.edges[2 * i + 1] = (i + 1) % verts; }
  }
  return new Geometry({ mesh });
}

// a row of vertices joined by edges: start, then steps of `delta`
export function meshLine(count, start, delta) {
  count = Math.trunc(count);
  if (count < 1) return EMPTY;
  const P = new Float32Array(count * 3), mesh = new Mesh(P, new Int32Array(1), new Int32Array(0));
  for (let i = 0; i < count; i++) for (let k = 0; k < 3; k++) P[3 * i + k] = start[k] + fr(delta[k] * i);
  mesh.edges = new Int32Array(Math.max(0, count - 1) * 2);
  for (let i = 0; i < count - 1; i++) { mesh.edges[2 * i] = i; mesh.edges[2 * i + 1] = i + 1; }
  return new Geometry({ mesh });
}

// ---- joining, moving, instancing -----------------------------------------------------------

function mergeAttrs(kind, parts, totals) {
  const spec = new Map(), out = new Map();
  for (const p of parts) for (const [name, a] of p.comp.attrs) if (!spec.has(name)) spec.set(name, a);
  for (const [name, s] of spec) {
    const data = column(s.type, totals[s.domain] || 0), sz = SIZE[s.type];
    for (const p of parts) {
      const a = p.comp.attrs.get(name);
      if (!a) continue;
      let src = a.data;
      if (a.domain !== s.domain) {
        if (kind !== 'mesh') continue;
        try { src = adaptDomain(p.comp, src, a.type, a.domain, s.domain); } catch (e) { continue; }
      }
      if (a.type !== s.type) src = convertColumn(src, a.type, s.type, p.comp.size(s.domain));
      data.set(src, p.at[s.domain] * sz);
    }
    out.set(name, { domain: s.domain, type: s.type, data });
  }
  return out;
}

// several meshes as one; each may come with a matrix that places it
function mergeMeshes(items) {
  items = items.filter((it) => it.mesh && it.mesh.nVerts);
  if (!items.length) return null;
  if (items.length === 1 && !items[0].matrix) return items[0].mesh;
  let nV = 0, nF = 0, nC = 0, nE = 0;
  const parts = [], allEdges = items.every((it) => it.mesh.edges);
  for (const it of items) {
    parts.push({ comp: it.mesh, matrix: it.matrix, at: { POINT: nV, FACE: nF, CORNER: nC } });
    nV += it.mesh.nVerts; nF += it.mesh.nFaces; nC += it.mesh.nCorners;
    if (allEdges) nE += it.mesh.edges.length;
  }
  const P = new Float32Array(nV * 3), fo = new Int32Array(nF + 1), cv = new Int32Array(nC);
  const edges = allEdges ? new Int32Array(nE) : null;
  let e = 0;
  for (const p of parts) {
    const m = p.comp, v0 = p.at.POINT, f0 = p.at.FACE, c0 = p.at.CORNER;
    if (p.matrix) movePoints(m.positions, p.matrix, P, v0); else P.set(m.positions, v0 * 3);
    for (let f = 0; f < m.nFaces; f++) fo[f0 + f] = c0 + m.faceOffsets[f];
    for (let c = 0; c < m.nCorners; c++) cv[c0 + c] = m.cornerVerts[c] + v0;
    if (edges) { for (let k = 0; k < m.edges.length; k++) edges[e + k] = m.edges[k] + v0; e += m.edges.length; }
  }
  fo[nF] = nC;
  const out = new Mesh(P, fo, cv);
  if (edges) out.edges = edges;
  out.attrs = mergeAttrs('mesh', parts, { POINT: nV, FACE: nF, CORNER: nC });
  // materials: one list for all, each face pointed at its material's new place
  if (items.some((it) => it.mesh.materials.length)) {
    const materials = [], slot = (name) => { let i = materials.indexOf(name); if (i < 0) { i = materials.length; materials.push(name); } return i; };
    let index = out.attrs.get('material_index');
    if (!index) { index = { domain: 'FACE', type: 'INT', data: new Int32Array(nF) }; out.attrs.set('material_index', index); }
    for (const p of parts) {
      const m = p.comp, map = m.materials.length ? m.materials.map(slot) : m.nFaces ? [slot(null)] : [0];
      for (let f = 0; f < m.nFaces; f++) { const i = p.at.FACE + f, old = index.data[i]; index.data[i] = map[old >= 0 && old < map.length ? old : 0]; }
    }
    out.materials = materials;
  }
  return out;
}

function mergePoints(items) {
  items = items.filter((it) => it.comp && it.comp.nVerts);
  if (!items.length) return null;
  if (items.length === 1 && !items[0].matrix) return items[0].comp;
  let n = 0;
  const parts = [];
  for (const it of items) { parts.push({ comp: it.comp, matrix: it.matrix, at: { POINT: n } }); n += it.comp.nVerts; }
  const P = new Float32Array(n * 3);
  for (const p of parts) { if (p.matrix) movePoints(p.comp.positions, p.matrix, P, p.at.POINT); else P.set(p.comp.positions, p.at.POINT * 3); }
  const out = new PointCloud(P);
  out.attrs = mergeAttrs('points', parts, { POINT: n });
  return out;
}

function mergeInstances(list) {
  list = list.filter((it) => it && it.count);
  if (!list.length) return null;
  if (list.length === 1) return list[0];
  let n = 0;
  const parts = [], references = [];
  for (const it of list) { parts.push({ comp: it, at: { INSTANCE: n } }); n += it.count; }
  const refIndex = new Int32Array(n), T = new Float32Array(n * 16);
  for (const p of parts) {
    const map = p.comp.references.map((r) => { let i = references.indexOf(r); if (i < 0) { i = references.length; references.push(r); } return i; });
    for (let i = 0; i < p.comp.count; i++) { const r = p.comp.refIndex[i]; refIndex[p.at.INSTANCE + i] = r < 0 ? -1 : map[r]; }
    T.set(p.comp.transforms, p.at.INSTANCE * 16);
  }
  const out = new Instances(references, refIndex, T);
  out.attrs = mergeAttrs('instances', parts, { INSTANCE: n });
  return out;
}

// Join Geometry: the list in the order Blender joins it
export function joinGeometry(list) {
  list = list.filter((g) => g && !g.empty);
  if (!list.length) return EMPTY;
  if (list.length === 1) return list[0];
  return new Geometry({
    mesh: mergeMeshes(list.map((g) => ({ mesh: g.mesh }))),
    points: mergePoints(list.map((g) => ({ comp: g.points }))),
    instances: mergeInstances(list.map((g) => g.instances)),
  });
}

function realize(geometry) {
  const meshes = [], clouds = [];
  const walk = (g, m) => {
    if (g.mesh) meshes.push({ mesh: g.mesh, matrix: m });
    if (g.points) clouds.push({ comp: g.points, matrix: m });
    const inst = g.instances;
    if (!inst) return;
    for (let i = 0; i < inst.count; i++) {
      const ref = inst.references[inst.refIndex[i]];
      if (!ref || ref.empty) continue;
      const t = inst.transforms.subarray(16 * i, 16 * i + 16);
      walk(ref, m ? M4.mul(m, t) : t);
    }
  };
  walk(geometry, null);
  return new Geometry({ mesh: mergeMeshes(meshes), points: mergePoints(clouds) });
}

// Instances grouped by what they place, for engines that draw instances themselves:
// [{ geometry, transforms: Float32Array (16 per instance, Blender space) }]
export function instanceGroups(geometry) {
  const groups = new Map();
  const walk = (g, m) => {
    const inst = g.instances;
    if (!inst) return;
    for (let i = 0; i < inst.count; i++) {
      const ref = inst.references[inst.refIndex[i]];
      if (!ref || ref.empty) continue;
      const t = inst.transforms.subarray(16 * i, 16 * i + 16), full = m ? M4.mul(m, t) : t;
      if (ref.mesh || ref.points) {
        let group = groups.get(ref);
        if (!group) groups.set(ref, (group = { geometry: new Geometry({ mesh: ref.mesh, points: ref.points }), list: [] }));
        group.list.push(full);
      }
      if (ref.instances) walk(ref, full);
    }
  };
  walk(geometry, null);
  return [...groups.values()].map((g) => {
    const transforms = new Float32Array(g.list.length * 16);
    g.list.forEach((t, i) => transforms.set(t, i * 16));
    return { geometry: g.geometry, transforms };
  });
}

// Transform Geometry by one matrix
export function transformGeometry(geometry, m) {
  if (geometry.empty) return geometry;
  const parts = {};
  for (const kind of ['mesh', 'points']) {
    const comp = geometry[kind];
    if (!comp) continue;
    const P = new Float32Array(comp.positions.length);
    movePoints(comp.positions, m, P, 0);
    parts[kind] = comp.with({ positions: P });
  }
  const inst = geometry.instances;
  if (inst) {
    const T = new Float32Array(inst.transforms.length);
    for (let i = 0; i < inst.count; i++) T.set(M4.mul(m, inst.transforms.subarray(16 * i, 16 * i + 16)), 16 * i);
    parts.instances = inst.with({ transforms: T });
  }
  return geometry.with(parts);
}
export const transform = (geometry, translation, rotation, scale) =>
  transformGeometry(geometry, M4.compose(translation, rotation, scale));

// Instance on Points. fields(c) answers { selection, pick, index, rotation, scale }
export function instanceOnPoints(geometry, instance, fields) {
  const made = [], src = instance.instances;
  for (const kind of ['mesh', 'points']) {
    const comp = geometry[kind];
    if (!comp || !comp.nVerts) continue;
    const c = new Context(geometry, kind, 'POINT'), f = fields(c), n = c.n, sel = f.selection;
    if (sel === false) continue;
    const keep = [];
    for (let i = 0; i < n; i++) if (selected(sel, i)) keep.push(i);
    if (!keep.length) continue;
    const pick = f.pick === undefined ? false : f.pick, picks = ArrayBuffer.isView(pick);
    const index = f.index === undefined ? null : col(f.index, 'INT', n);
    const rot = col(f.rotation === undefined ? [1, 0, 0, 0] : f.rotation, 'QUATERNION', n);
    const scale = col(f.scale === undefined ? [1, 1, 1] : f.scale, 'FLOAT_VECTOR', n);
    const references = src ? src.references.slice() : [], whole = references.length;
    references.push(instance);
    const refIndex = new Int32Array(keep.length), T = new Float32Array(keep.length * 16), P = comp.positions;
    for (let k = 0; k < keep.length; k++) {
      const i = keep[k];
      let m = M4.compose([P[3 * i], P[3 * i + 1], P[3 * i + 2]], [rot[4 * i], rot[4 * i + 1], rot[4 * i + 2], rot[4 * i + 3]],
                         [scale[3 * i], scale[3 * i + 1], scale[3 * i + 2]]);
      let ref = whole;
      if (picks ? pick[i] : pick) {
        ref = -1;
        if (src && src.count) {
          const j = M.floorMod(index ? index[i] : i, src.count);
          ref = src.refIndex[j];
          m = M4.mul(m, src.transforms.subarray(16 * j, 16 * j + 16));
        }
      }
      refIndex[k] = ref; T.set(m, 16 * k);
    }
    const out = new Instances(references, refIndex, T);
    for (const [name, a] of comp.attrs) {
      if (a.domain !== 'POINT' || name === 'radius' || name === 'sharp_face' || name === 'material_index') continue;
      out.attrs.set(name, { domain: 'INSTANCE', type: a.type, data: gather(a.data, keep, SIZE[a.type]) });
    }
    made.push(out);
  }
  return new Geometry({ instances: mergeInstances(made) });
}

function gather(data, indices, sz) {
  const out = new data.constructor(indices.length * sz);
  for (let k = 0; k < indices.length; k++) for (let j = 0; j < sz; j++) out[k * sz + j] = data[indices[k] * sz + j];
  return out;
}

// Translate, Rotate and Scale Instances. fields(c) answers { selection, translation | rotation | scale, pivot | center, local }
export function moveInstances(geometry, what, fields) {
  const inst = geometry.instances;
  if (!inst || !inst.count) return geometry;
  const c = new Context(geometry, 'instances', 'INSTANCE'), f = fields(c), n = c.n;
  if (f.selection === false) return geometry;
  const T = new Float32Array(inst.transforms);
  const vec = (v, i, d) => (v === undefined ? d : ArrayBuffer.isView(v) ? [v[3 * i], v[3 * i + 1], v[3 * i + 2]] : v);
  const flag = (v, i) => (ArrayBuffer.isView(v) ? !!v[i] : !!v);
  for (let i = 0; i < n; i++) {
    if (!selected(f.selection, i)) continue;
    const old = Array.from(T.subarray(16 * i, 16 * i + 16)), local = flag(f.local, i);
    let m;
    if (what === 'translate') {
      const t = vec(f.translation, i, [0, 0, 0]);
      if (local) m = M4.mul(old, M4.translation(t));
      else { m = old; m[12] = fr(m[12] + t[0]); m[13] = fr(m[13] + t[1]); m[14] = fr(m[14] + t[2]); }
    } else {
      const pivot = vec(what === 'scale' ? f.center : f.pivot, i, [0, 0, 0]);
      const change = what === 'scale' ? M4.scaling(vec(f.scale, i, [1, 1, 1])) :
        M4.rotation(ArrayBuffer.isView(f.rotation) ? [f.rotation[4 * i], f.rotation[4 * i + 1], f.rotation[4 * i + 2], f.rotation[4 * i + 3]] : (f.rotation || [1, 0, 0, 0]));
      if (local && what === 'rotate') {
        // turned about the instance's own axes, around a pivot given in its own space
        const q = ArrayBuffer.isView(f.rotation) ? [f.rotation[4 * i], f.rotation[4 * i + 1], f.rotation[4 * i + 2], f.rotation[4 * i + 3]] : (f.rotation || [1, 0, 0, 0]);
        const e = Q.toEuler(q), about = (k) => M4.rotation(Q.fromAxisAngle([old[4 * k], old[4 * k + 1], old[4 * k + 2]], e[k]));
        const turn = M4.mul(M4.mul(about(2), about(1)), about(0)), at = [0, 0, 0];
        movePoints(pivot, old, at, 0);
        m = M4.mul(M4.mul(M4.mul(M4.translation(at), turn), M4.translation(V.neg(at))), old);
      } else if (local) {
        m = M4.mul(M4.mul(M4.mul(old, M4.translation(pivot)), change), M4.translation(V.neg(pivot)));
      } else {
        m = M4.mul(M4.mul(M4.mul(M4.translation(pivot), change), M4.translation(V.neg(pivot))), old);
      }
    }
    T.set(m, 16 * i);
  }
  return geometry.with({ instances: inst.with({ transforms: T }) });
}

// ---- keeping and removing parts --------------------------------------------------------------

function pickAttrs(comp, maps) {
  const out = new Map();
  for (const [name, a] of comp.attrs) if (maps[a.domain]) out.set(name, { domain: a.domain, type: a.type, data: gather(a.data, maps[a.domain], SIZE[a.type]) });
  return out;
}

function meshSubset(mesh, domain, keep) {
  const nV = mesh.nVerts, nF = mesh.nFaces, fo = mesh.faceOffsets, cv = mesh.cornerVerts;
  let keepVert, faces = [];
  if (domain === 'POINT') {
    keepVert = keep;
    for (let f = 0; f < nF; f++) {
      let all = true;
      for (let c = fo[f]; c < fo[f + 1]; c++) if (!keep[cv[c]]) { all = false; break; }
      if (all) faces.push(f);
    }
  } else {
    keepVert = new Uint8Array(nV);
    for (let f = 0; f < nF; f++) if (keep[f]) { faces.push(f); for (let c = fo[f]; c < fo[f + 1]; c++) keepVert[cv[c]] = 1; }
  }
  const verts = [], newVert = new Int32Array(nV).fill(-1);
  for (let v = 0; v < nV; v++) if (keepVert[v]) { newVert[v] = verts.length; verts.push(v); }
  if (!verts.length) return null;
  const corners = [], newFo = new Int32Array(faces.length + 1);
  faces.forEach((f, k) => { for (let c = fo[f]; c < fo[f + 1]; c++) corners.push(c); newFo[k + 1] = corners.length; });
  const out = new Mesh(gather(mesh.positions, verts, 3), newFo, Int32Array.from(corners, (c) => newVert[cv[c]]));
  out.attrs = pickAttrs(mesh, { POINT: verts, FACE: faces, CORNER: corners });
  out.materials = mesh.materials;
  if (mesh.edges) {
    const edges = [];
    for (let k = 0; k < mesh.edges.length; k += 2) { const a = newVert[mesh.edges[k]], b = newVert[mesh.edges[k + 1]]; if (a >= 0 && b >= 0) edges.push(a, b); }
    out.edges = Int32Array.from(edges);
  }
  return out;
}

// Separate Geometry: the selected part and the rest. fields(c) answers { selection }.
// Delete Geometry is the same thing, keeping only the rest.
export function separateGeometry(geometry, domain, fields, want) {
  const out = { selection: {}, inverted: {} };
  const kinds = { POINT: ['mesh', 'points'], FACE: ['mesh'], INSTANCE: ['instances'] }[domain];
  if (!kinds) throw new Error(`CodeNodes: Separate and Delete Geometry don't work on ${domain} yet`);
  for (const kind of ['mesh', 'points', 'instances']) {
    const comp = geometry[kind];
    if (!comp) continue;
    if (!kinds.includes(kind)) { out.inverted[kind] = comp; continue; }
    const c = new Context(geometry, kind, domain), n = c.n, sel = col(fields(c).selection, 'BOOLEAN', n);
    for (const side of ['selection', 'inverted']) {
      if (want && want !== side) continue;
      const keep = side === 'selection' ? sel : sel.map((v) => (v ? 0 : 1));
      let count = 0;
      for (let i = 0; i < n; i++) if (keep[i]) count++;
      if (count === n) { out[side][kind] = comp; continue; }
      if (count === 0) continue;
      if (kind === 'mesh') { out[side].mesh = meshSubset(comp, domain, keep); continue; }
      const list = [];
      for (let i = 0; i < n; i++) if (keep[i]) list.push(i);
      if (kind === 'points') {
        const p = new PointCloud(gather(comp.positions, list, 3));
        p.attrs = pickAttrs(comp, { POINT: list });
        out[side].points = p;
      } else {
        const p = new Instances(comp.references, gather(comp.refIndex, list, 1), gather(comp.transforms, list, 16));
        p.attrs = pickAttrs(comp, { INSTANCE: list });
        out[side].instances = p;
      }
    }
  }
  return { selection: new Geometry(out.selection), inverted: new Geometry(out.inverted) };
}
export const deleteGeometry = (geometry, domain, fields) => separateGeometry(geometry, domain, fields, 'inverted').inverted;

// ---- points ----------------------------------------------------------------------------------

// Mesh to Points. mode: 'VERTICES', 'FACES' or 'CORNERS'. fields(c) answers { selection, position, radius }
export function meshToPoints(geometry, mode, fields) {
  const mesh = geometry.mesh, domain = { VERTICES: 'POINT', FACES: 'FACE', CORNERS: 'CORNER' }[mode];
  if (!domain) throw new Error(`CodeNodes: Mesh to Points on ${mode} isn't supported yet`);
  if (!mesh) return new Geometry({ points: geometry.points, instances: geometry.instances });
  const c = new Context(geometry, 'mesh', domain), f = fields(c), n = c.n;
  const keep = [];
  if (f.selection !== false) for (let i = 0; i < n; i++) if (selected(f.selection, i)) keep.push(i);
  if (!keep.length) return new Geometry({ instances: geometry.instances });
  const points = new PointCloud(gather(f.position === undefined ? c.position() : col(f.position, 'FLOAT_VECTOR', n), keep, 3));
  for (const [name, a] of mesh.attrs) {
    if (name === 'sharp_face' || name === 'material_index') continue;
    let data = a.data;
    if (a.domain !== domain) { try { data = adaptDomain(mesh, data, a.type, a.domain, domain); } catch (e) { continue; } }
    points.attrs.set(name, { domain: 'POINT', type: a.type, data: gather(data, keep, SIZE[a.type]) });
  }
  points.attrs.set('radius', { domain: 'POINT', type: 'FLOAT', data: gather(col(f.radius === undefined ? 0.05 : f.radius, 'FLOAT', n), keep, 1) });
  return new Geometry({ points, instances: geometry.instances });
}

// Points: `count` of them; fields(c) answers { position, radius }
export function points(count, fields) {
  count = Math.max(0, Math.trunc(count));
  if (!count) return EMPTY;
  const blank = new Geometry({ points: new PointCloud(new Float32Array(count * 3)) });
  const f = fields(new Context(blank, 'points', 'POINT'));
  const cloud = new PointCloud(Float32Array.from(col(f.position === undefined ? [0, 0, 0] : f.position, 'FLOAT_VECTOR', count)));
  cloud.attrs.set('radius', { domain: 'POINT', type: 'FLOAT', data: Float32Array.from(col(f.radius === undefined ? 0.1 : f.radius, 'FLOAT', count)) });
  return new Geometry({ points: cloud });
}

export function pointsToVertices(geometry, fields) {
  const cloud = geometry.points;
  if (!cloud) return new Geometry({ mesh: geometry.mesh, instances: geometry.instances });
  const c = new Context(geometry, 'points', 'POINT'), sel = fields ? fields(c).selection : true, keep = [];
  if (sel !== false) for (let i = 0; i < c.n; i++) if (selected(sel, i)) keep.push(i);
  const mesh = new Mesh(gather(cloud.positions, keep, 3), new Int32Array(1), new Int32Array(0));
  mesh.attrs = pickAttrs(cloud, { POINT: keep });
  mesh.attrs.delete('radius');
  return new Geometry({ mesh: mergeMeshes([{ mesh: geometry.mesh }, { mesh }]), instances: geometry.instances });
}

// Blender's vec_to_quat for "-Z forward, Y up": the rotation a scattered point gets from its normal
function normalToRotation(x, y, z) {
  const len = fr(Math.sqrt(fr(x * x + y * y + z * z)));
  if (len === 0) return [1, 0, 0, 0];
  let nx = -y, ny = x;
  if (fr(Math.abs(x) + Math.abs(y)) < 1e-4) { nx = 1; ny = 0; }
  const nl = fr(Math.sqrt(fr(nx * nx + ny * ny)));
  nx = fr(nx / nl); ny = fr(ny / nl);
  const co = fr(z / len), phi = fr(0.5 * fr(Math.acos(Math.min(1, Math.max(-1, co))))), si = fr(Math.sin(phi));
  const q = [fr(Math.cos(phi)), fr(nx * si), fr(ny * si), 0];
  const m = Q.toMat3(q), angle = fr(-0.5 * fr(Math.atan2(-fr(m[6]), -fr(m[7]))));
  const s2 = fr(fr(Math.sin(angle)) / len);
  return Q.normalize(Q.mul([fr(Math.cos(angle)), fr(x * s2), fr(y * s2), fr(z * s2)], q));
}

// Distribute Points on Faces, with Blender's own random numbers so the points land where
// Blender puts them. method: 'RANDOM' or 'POISSON'. options: { seed, density, distanceMin,
// densityMax, normal, rotation } (the last two: names to keep those values under).
// fields(c), on corners, answers { selection, density }.
export function distributePointsOnFaces(geometry, method, options, fields) {
  const mesh = geometry.mesh;
  if (!mesh || !mesh.nFaces) return EMPTY;
  const seed = Math.imul(Math.trunc(options.seed || 0), 5383843);
  const { tris, faces, count: nT } = mesh.cornerTris(), P = mesh.positions, cv = mesh.cornerVerts;
  const c = new Context(geometry, 'mesh', 'CORNER'), f = fields ? fields(c) : {}, nC = c.n;
  const varying = ArrayBuffer.isView(f.density) || ArrayBuffer.isView(f.selection);
  const perCorner = () => {
    const out = new Float32Array(nC), d = f.density === undefined ? 1 : f.density;
    if (f.selection === false) return out;
    for (let i = 0; i < nC; i++) if (selected(f.selection, i)) out[i] = Math.max(0, ArrayBuffer.isView(d) ? d[i] : d);
    return out;
  };
  const poisson = method === 'POISSON';
  if (poisson && !(options.densityMax > 0)) return EMPTY;
  const dens = !poisson && varying ? perCorner() : null;
  const flatDensity = poisson ? fr(options.densityMax) : fr(Math.max(0, typeof f.density === 'number' ? f.density : 0));
  const counts = new Int32Array(nT);
  let total = 0;
  for (let t = 0; t < nT; t++) {
    const a = cv[tris[3 * t]] * 3, b = cv[tris[3 * t + 1]] * 3, d = cv[tris[3 * t + 2]] * 3;
    const ux = fr(P[a] - P[b]), uy = fr(P[a + 1] - P[b + 1]), uz = fr(P[a + 2] - P[b + 2]);
    const wx = fr(P[b] - P[d]), wy = fr(P[b + 1] - P[d + 1]), wz = fr(P[b + 2] - P[d + 2]);
    const nx = fr(fr(uy * wz) - fr(uz * wy)), ny = fr(fr(uz * wx) - fr(ux * wz)), nz = fr(fr(ux * wy) - fr(uy * wx));
    const area = fr(fr(Math.sqrt(fr(fr(fr(nx * nx) + fr(ny * ny)) + fr(nz * nz)))) * 0.5);
    const density = dens ? fr(fr(fr(dens[tris[3 * t]] + dens[tris[3 * t + 1]]) + dens[tris[3 * t + 2]]) / 3) : flatDensity;
    counts[t] = new Rng(hash2(t, seed)).roundProbabilistic(fr(area * density));
    total += counts[t];
  }
  if (!total) return EMPTY;
  let pos = new Float32Array(total * 3), bary = new Float32Array(total * 3), tri = new Int32Array(total), n = 0;
  for (let t = 0; t < nT; t++) {
    if (!counts[t]) continue;
    const a = cv[tris[3 * t]] * 3, b = cv[tris[3 * t + 1]] * 3, d = cv[tris[3 * t + 2]] * 3;
    const rng = new Rng(hash2(t, seed));
    rng.skip(1);
    for (let k = 0; k < counts[t]; k++, n++) {
      const w = rng.barycentric();
      for (let j = 0; j < 3; j++) pos[3 * n + j] = fr(fr(fr(w[0] * P[a + j]) + fr(w[1] * P[b + j])) + fr(w[2] * P[d + j]));
      bary[3 * n] = w[0]; bary[3 * n + 1] = w[1]; bary[3 * n + 2] = w[2]; tri[n] = t;
    }
  }
  if (poisson) {
    const gone = new Uint8Array(n), min = options.distanceMin || 0;
    if (min > 0) {
      // a grid as wide as the distance: only the neighbouring cells need looking at
      const cells = new Map(), key = (x, y, z) => `${x},${y},${z}`, cell = (v) => Math.floor(v / min), r2 = min * min;
      for (let i = 0; i < n; i++) {
        const k = key(cell(pos[3 * i]), cell(pos[3 * i + 1]), cell(pos[3 * i + 2]));
        const list = cells.get(k);
        if (list) list.push(i); else cells.set(k, [i]);
      }
      for (let i = 0; i < n; i++) {
        if (gone[i]) continue;
        const x = pos[3 * i], y = pos[3 * i + 1], z = pos[3 * i + 2], gx = cell(x), gy = cell(y), gz = cell(z);
        for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) for (let dz = -1; dz <= 1; dz++) {
          const list = cells.get(key(gx + dx, gy + dy, gz + dz));
          if (!list) continue;
          for (const j of list) {
            if (j === i) continue;
            const ex = pos[3 * j] - x, ey = pos[3 * j + 1] - y, ez = pos[3 * j + 2] - z;
            if (fr(ex * ex + ey * ey + ez * ez) <= r2) gone[j] = 1;
          }
        }
      }
    }
    const factors = perCorner();
    for (let i = 0; i < n; i++) {
      if (gone[i]) continue;
      const t = tri[i], x = bary[3 * i], y = bary[3 * i + 1], z = bary[3 * i + 2];
      const probability = fr(fr(fr(factors[tris[3 * t]] * x) + fr(factors[tris[3 * t + 1]] * y)) + fr(factors[tris[3 * t + 2]] * z));
      if (hff3(x, y, z) > probability) gone[i] = 1;
    }
    // Blender takes the removed ones out from the end, moving the last one into each gap
    for (let i = n - 1; i >= 0; i--) {
      if (!gone[i]) continue;
      const l = n - 1;
      if (i !== l) { for (let j = 0; j < 3; j++) { pos[3 * i + j] = pos[3 * l + j]; bary[3 * i + j] = bary[3 * l + j]; } tri[i] = tri[l]; }
      n--;
    }
    if (!n) return EMPTY;
    pos = pos.slice(0, n * 3); bary = bary.slice(0, n * 3); tri = tri.slice(0, n);
  }
  const cloud = new PointCloud(pos), ids = new Int32Array(n);
  for (let i = 0; i < n; i++) ids[i] = hash2(hash3(bits(bary[3 * i]), bits(bary[3 * i + 1]), bits(bary[3 * i + 2])), tri[i]);
  cloud.attrs.set('radius', { domain: 'POINT', type: 'FLOAT', data: new Float32Array(n).fill(0.05) });
  // values kept on the mesh come along, blended across each triangle
  for (const [name, a] of mesh.attrs) {
    if (name === 'sharp_face' || name === 'material_index' || name === 'id' || a.domain === 'EDGE') continue;
    const sz = SIZE[a.type], data = column(a.type, n), src = a.data, whole = a.type === 'INT' || a.type === 'BOOLEAN';
    for (let i = 0; i < n; i++) {
      const t = tri[i];
      if (a.domain === 'FACE') { for (let j = 0; j < sz; j++) data[i * sz + j] = src[faces[t] * sz + j]; continue; }
      const k0 = a.domain === 'POINT' ? cv[tris[3 * t]] : tris[3 * t], k1 = a.domain === 'POINT' ? cv[tris[3 * t + 1]] : tris[3 * t + 1];
      const k2 = a.domain === 'POINT' ? cv[tris[3 * t + 2]] : tris[3 * t + 2];
      for (let j = 0; j < sz; j++) {
        const v = bary[3 * i] * src[k0 * sz + j] + bary[3 * i + 1] * src[k1 * sz + j] + bary[3 * i + 2] * src[k2 * sz + j];
        data[i * sz + j] = a.type === 'BOOLEAN' ? (v >= 0.5 ? 1 : 0) : whole ? Math.round(v) : v;
      }
    }
    cloud.attrs.set(name, { domain: 'POINT', type: a.type, data });
  }
  cloud.attrs.set('id', { domain: 'POINT', type: 'INT', data: ids });
  if (options.normal || options.rotation) {
    const normals = new Float32Array(n * 3), domain = mesh.normalsDomain(), FN = mesh.faceNormals();
    const VN = domain === 'FACE' ? null : mesh.vertNormals(), sharp = mesh.attrs.get('sharp_face');
    for (let i = 0; i < n; i++) {
      const t = tri[i], face = faces[t];
      if (domain === 'FACE') { normals[3 * i] = FN[3 * face]; normals[3 * i + 1] = FN[3 * face + 1]; normals[3 * i + 2] = FN[3 * face + 2]; continue; }
      const isFlat = domain === 'CORNER' && sharp.data[face];
      let x = 0, y = 0, z = 0;
      for (let k = 0; k < 3; k++) {
        const src = isFlat ? FN : VN, j = (isFlat ? face : cv[tris[3 * t + k]]) * 3, w = bary[3 * i + k];
        x = fr(x + fr(w * src[j])); y = fr(y + fr(w * src[j + 1])); z = fr(z + fr(w * src[j + 2]));
      }
      const l = Math.sqrt(fr(x * x + y * y + z * z));
      if (l > 0) { normals[3 * i] = x / l; normals[3 * i + 1] = y / l; normals[3 * i + 2] = z / l; }
    }
    if (options.normal) cloud.attrs.set(options.normal, { domain: 'POINT', type: 'FLOAT_VECTOR', data: normals });
    if (options.rotation) {
      const rot = new Float32Array(n * 4);
      for (let i = 0; i < n; i++) rot.set(normalToRotation(normals[3 * i], normals[3 * i + 1], normals[3 * i + 2]), 4 * i);
      cloud.attrs.set(options.rotation, { domain: 'POINT', type: 'QUATERNION', data: rot });
    }
  }
  return new Geometry({ points: cloud });
}

// ---- measuring a geometry --------------------------------------------------------------------

export function bounds(geometry) {
  const min = [Infinity, Infinity, Infinity], max = [-Infinity, -Infinity, -Infinity];
  for (const kind of ['mesh', 'points']) {
    const P = geometry[kind] && geometry[kind].positions;
    if (P) for (let i = 0; i < P.length; i++) { const k = i % 3, v = P[i]; if (v < min[k]) min[k] = v; if (v > max[k]) max[k] = v; }
  }
  return min[0] === Infinity ? null : { min, max };
}

// Bounding Box: { geometry, min, max }
export function boundingBox(geometry) {
  const b = bounds(geometry.instances ? realize(geometry) : geometry);
  if (!b) return { geometry: EMPTY, min: [0, 0, 0], max: [0, 0, 0] };
  const size = V.sub(b.max, b.min), centre = V.add(b.min, V.scale(size, 0.5));
  return { geometry: transformGeometry(meshCube(size, 2, 2, 2), M4.translation(centre)), min: b.min, max: b.max };
}

export function flipFaces(geometry, fields) {
  const mesh = geometry.mesh;
  if (!mesh || !mesh.nFaces) return geometry;
  const sel = fields ? fields(new Context(geometry, 'mesh', 'FACE')).selection : true;
  if (sel === false) return geometry;
  const fo = mesh.faceOffsets, cv = new Int32Array(mesh.cornerVerts), order = new Int32Array(mesh.nCorners);
  for (let i = 0; i < order.length; i++) order[i] = i;
  // the first corner stays, the rest run backwards
  for (let f = 0; f < mesh.nFaces; f++) if (selected(sel, f)) for (let a = fo[f] + 1, b = fo[f + 1] - 1; a < b; a++, b--) { const t = order[a]; order[a] = order[b]; order[b] = t; }
  for (let i = 0; i < order.length; i++) cv[i] = mesh.cornerVerts[order[i]];
  const out = mesh.with({ cornerVerts: cv });
  for (const [name, a] of mesh.attrs) if (a.domain === 'CORNER') out.attrs.set(name, { domain: a.domain, type: a.type, data: gather(a.data, order, SIZE[a.type]) });
  return geometry.with({ mesh: out });
}

// ---- finding things in a geometry: a tree of boxes over triangles or points ---------------------

class Bvh {
  // n things; box(i, out) writes [minX, minY, minZ, maxX, maxY, maxZ]
  constructor(n, box) {
    const boxes = new Float32Array(n * 6), tmp = new Float32Array(6);
    for (let i = 0; i < n; i++) { box(i, tmp); boxes.set(tmp, i * 6); }
    this.order = new Int32Array(n);
    for (let i = 0; i < n; i++) this.order[i] = i;
    this.nodes = [];          // [min3, max3, start, count, left, right] flattened, 10 per node
    if (n) this.split(boxes, 0, n);
    this.nodes = Float64Array.from(this.nodes);
  }
  split(boxes, start, count) {
    const at = this.nodes.length, lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity], order = this.order;
    for (let k = start; k < start + count; k++) for (let a = 0; a < 3; a++) {
      const b = order[k] * 6;
      if (boxes[b + a] < lo[a]) lo[a] = boxes[b + a];
      if (boxes[b + 3 + a] > hi[a]) hi[a] = boxes[b + 3 + a];
    }
    this.nodes.push(lo[0], lo[1], lo[2], hi[0], hi[1], hi[2], start, count, -1, -1);
    if (count <= 4) return at;
    let axis = 0;
    if (hi[1] - lo[1] > hi[axis] - lo[axis]) axis = 1;
    if (hi[2] - lo[2] > hi[axis] - lo[axis]) axis = 2;
    const part = Array.from(order.subarray(start, start + count));
    part.sort((p, q) => boxes[p * 6 + axis] + boxes[p * 6 + 3 + axis] - boxes[q * 6 + axis] - boxes[q * 6 + 3 + axis]);
    order.set(part, start);
    const half = count >> 1;
    this.nodes[at + 7] = 0;
    this.nodes[at + 8] = this.split(boxes, start, half);
    this.nodes[at + 9] = this.split(boxes, start + half, count - half);
    return at;
  }
  // the nearest thing to a point. near(i) answers its squared distance.
  nearest(x, y, z, near) {
    const N = this.nodes, order = this.order, stack = [0];
    let best = Infinity, hit = -1;
    if (!N.length) return { index: -1, d2: Infinity };
    while (stack.length) {
      const at = stack.pop();
      const dx = Math.max(N[at] - x, 0, x - N[at + 3]), dy = Math.max(N[at + 1] - y, 0, y - N[at + 4]), dz = Math.max(N[at + 2] - z, 0, z - N[at + 5]);
      if (dx * dx + dy * dy + dz * dz >= best) continue;
      if (N[at + 8] < 0) {
        for (let k = N[at + 6], end = k + N[at + 7]; k < end; k++) { const d = near(order[k]); if (d < best) { best = d; hit = order[k]; } }
      } else stack.push(N[at + 9], N[at + 8]);
    }
    return { index: hit, d2: best };
  }
  // the first thing a ray meets. meet(i, limit) answers how far along the ray, or Infinity.
  cast(ox, oy, oz, dx, dy, dz, limit, meet) {
    const N = this.nodes, order = this.order, stack = [0], ix = 1 / dx, iy = 1 / dy, iz = 1 / dz;
    let best = limit, hit = -1;
    if (!N.length) return { index: -1, t: limit };
    while (stack.length) {
      const at = stack.pop();
      let t0 = 0, t1 = best;
      for (let a = 0; a < 3; a++) {
        const o = a === 0 ? ox : a === 1 ? oy : oz, inv = a === 0 ? ix : a === 1 ? iy : iz;
        let n = (N[at + a] - o) * inv, f = (N[at + 3 + a] - o) * inv;
        if (n > f) { const s = n; n = f; f = s; }
        if (n > t0) t0 = n;
        if (f < t1) t1 = f;
      }
      if (!(t0 <= t1)) continue;
      if (N[at + 8] < 0) {
        for (let k = N[at + 6], end = k + N[at + 7]; k < end; k++) { const t = meet(order[k], best); if (t < best) { best = t; hit = order[k]; } }
      } else stack.push(N[at + 9], N[at + 8]);
    }
    return { index: hit, t: best };
  }
}

// the nearest point of triangle abc to p; answers the squared distance and writes the point to `out`
function nearOnTriangle(P, a, b, c, px, py, pz, out) {
  const ax = P[a], ay = P[a + 1], az = P[a + 2];
  const abx = P[b] - ax, aby = P[b + 1] - ay, abz = P[b + 2] - az, acx = P[c] - ax, acy = P[c + 1] - ay, acz = P[c + 2] - az;
  const apx = px - ax, apy = py - ay, apz = pz - az;
  const d1 = abx * apx + aby * apy + abz * apz, d2 = acx * apx + acy * apy + acz * apz;
  let u = 0, v = 0;
  if (d1 <= 0 && d2 <= 0) { /* corner a */ } else {
    const bpx = apx - abx, bpy = apy - aby, bpz = apz - abz;
    const d3 = abx * bpx + aby * bpy + abz * bpz, d4 = acx * bpx + acy * bpy + acz * bpz;
    if (d3 >= 0 && d4 <= d3) u = 1; else {
      const vc = d1 * d4 - d3 * d2;
      if (vc <= 0 && d1 >= 0 && d3 <= 0) u = d1 / (d1 - d3); else {
        const cpx = apx - acx, cpy = apy - acy, cpz = apz - acz;
        const d5 = abx * cpx + aby * cpy + abz * cpz, d6 = acx * cpx + acy * cpy + acz * cpz;
        if (d6 >= 0 && d5 <= d6) v = 1; else {
          const vb = d5 * d2 - d1 * d6;
          if (vb <= 0 && d2 >= 0 && d6 <= 0) v = d2 / (d2 - d6); else {
            const va = d3 * d6 - d5 * d4;
            if (va <= 0 && d4 - d3 >= 0 && d5 - d6 >= 0) { v = (d4 - d3) / (d4 - d3 + d5 - d6); u = 1 - v; } else {
              const den = 1 / (va + vb + vc);
              u = vb * den; v = vc * den;
            }
          }
        }
      }
    }
  }
  const x = ax + abx * u + acx * v, y = ay + aby * u + acy * v, z = az + abz * u + acz * v;
  out[0] = x; out[1] = y; out[2] = z;
  return (x - px) * (x - px) + (y - py) * (y - py) + (z - pz) * (z - pz);
}

function triangleTree(mesh) {
  if (mesh._cache.tree) return mesh._cache.tree;
  const { tris, count } = mesh.cornerTris(), P = mesh.positions, cv = mesh.cornerVerts;
  return (mesh._cache.tree = new Bvh(count, (t, out) => {
    out[0] = out[1] = out[2] = Infinity; out[3] = out[4] = out[5] = -Infinity;
    for (let k = 0; k < 3; k++) for (let a = 0; a < 3; a++) {
      const v = P[cv[tris[3 * t + k]] * 3 + a];
      if (v < out[a]) out[a] = v;
      if (v > out[3 + a]) out[3 + a] = v;
    }
  }));
}
function pointTree(P) {
  return new Bvh(P.length / 3, (i, out) => { for (let a = 0; a < 3; a++) out[a] = out[3 + a] = P[3 * i + a]; });
}
const realMesh = (geometry) => (geometry.instances ? realize(geometry) : geometry);

// Geometry Proximity. element: 'FACES' or 'POINTS'. nearest(p) -> { position, distance, valid, index }
export function proximity(geometry, element) {
  const g = realMesh(geometry), mesh = g.mesh, none = { position: [0, 0, 0], distance: 0, valid: false, index: -1 };
  if (element === 'FACES') {
    if (!mesh || !mesh.nFaces) return { nearest: () => none };
    const tree = triangleTree(mesh), { tris, faces } = mesh.cornerTris(), P = mesh.positions, cv = mesh.cornerVerts, tmp = [0, 0, 0];
    return {
      nearest(p) {
        const hit = tree.nearest(p[0], p[1], p[2], (t) => nearOnTriangle(P, cv[tris[3 * t]] * 3, cv[tris[3 * t + 1]] * 3, cv[tris[3 * t + 2]] * 3, p[0], p[1], p[2], tmp));
        nearOnTriangle(P, cv[tris[3 * hit.index]] * 3, cv[tris[3 * hit.index + 1]] * 3, cv[tris[3 * hit.index + 2]] * 3, p[0], p[1], p[2], tmp);
        return { position: v3(tmp[0], tmp[1], tmp[2]), distance: fr(Math.sqrt(hit.d2)), valid: true, index: faces[hit.index], triangle: hit.index };
      },
    };
  }
  const list = [mesh && mesh.positions, g.points && g.points.positions].filter((a) => a && a.length);
  if (!list.length) return { nearest: () => none };
  const P = list.length === 1 ? list[0] : Float32Array.of(...list[0], ...list[1]), tree = pointTree(P);
  return {
    nearest(p) {
      const hit = tree.nearest(p[0], p[1], p[2], (i) => (P[3 * i] - p[0]) ** 2 + (P[3 * i + 1] - p[1]) ** 2 + (P[3 * i + 2] - p[2]) ** 2);
      return { position: [P[3 * hit.index], P[3 * hit.index + 1], P[3 * hit.index + 2]], distance: fr(Math.sqrt(hit.d2)), valid: true, index: hit.index };
    },
  };
}

// Raycast. cast(origin, direction, length) -> { hit, position, normal, distance, face }
export function raycaster(geometry) {
  const mesh = realMesh(geometry).mesh;
  const miss = (length) => ({ hit: false, position: [0, 0, 0], normal: [0, 0, 0], distance: length, face: -1 });
  if (!mesh || !mesh.nFaces) return { cast: (o, d, length) => miss(length) };
  const tree = triangleTree(mesh), { tris, faces } = mesh.cornerTris(), P = mesh.positions, cv = mesh.cornerVerts;
  return {
    cast(o, dir, length) {
      const l = Math.hypot(dir[0], dir[1], dir[2]);
      if (!(l > 0) || !(length > 0)) return miss(length);
      const dx = dir[0] / l, dy = dir[1] / l, dz = dir[2] / l;
      const hit = tree.cast(o[0], o[1], o[2], dx, dy, dz, length, (t) => {
        const a = cv[tris[3 * t]] * 3, b = cv[tris[3 * t + 1]] * 3, c = cv[tris[3 * t + 2]] * 3;
        const e1x = P[b] - P[a], e1y = P[b + 1] - P[a + 1], e1z = P[b + 2] - P[a + 2], e2x = P[c] - P[a], e2y = P[c + 1] - P[a + 1], e2z = P[c + 2] - P[a + 2];
        const px = dy * e2z - dz * e2y, py = dz * e2x - dx * e2z, pz = dx * e2y - dy * e2x, det = e1x * px + e1y * py + e1z * pz;
        if (det > -1e-12 && det < 1e-12) return Infinity;
        const inv = 1 / det, tx = o[0] - P[a], ty = o[1] - P[a + 1], tz = o[2] - P[a + 2], u = (tx * px + ty * py + tz * pz) * inv;
        if (u < 0 || u > 1) return Infinity;
        const qx = ty * e1z - tz * e1y, qy = tz * e1x - tx * e1z, qz = tx * e1y - ty * e1x, v = (dx * qx + dy * qy + dz * qz) * inv;
        if (v < 0 || u + v > 1) return Infinity;
        const d = (e2x * qx + e2y * qy + e2z * qz) * inv;
        return d >= 0 ? d : Infinity;
      });
      if (hit.index < 0) return miss(length);
      const t = hit.index, a = cv[tris[3 * t]] * 3, b = cv[tris[3 * t + 1]] * 3, c = cv[tris[3 * t + 2]] * 3;
      const n = V.normalize(V.cross([P[b] - P[a], P[b + 1] - P[a + 1], P[b + 2] - P[a + 2]], [P[c] - P[a], P[c + 1] - P[a + 1], P[c + 2] - P[a + 2]]));
      return { hit: true, position: v3(o[0] + dx * hit.t, o[1] + dy * hit.t, o[2] + dz * hit.t), normal: n, distance: fr(hit.t), face: faces[t] };
    },
  };
}

// Sample Nearest: index(p) is the nearest point or face
export function nearestIndex(geometry, domain) {
  const g = realMesh(geometry), mesh = g.mesh;
  if (domain === 'FACE' && mesh && mesh.nFaces) { const finder = proximity(g, 'FACES'); return { index: (p) => finder.nearest(p).index }; }
  const P = mesh && mesh.nVerts ? mesh.positions : g.points ? g.points.positions : null;
  if (!P || domain !== 'POINT') return { index: () => 0 };
  const tree = pointTree(P);
  return { index: (p) => tree.nearest(p[0], p[1], p[2], (i) => (P[3 * i] - p[0]) ** 2 + (P[3 * i + 1] - p[1]) ** 2 + (P[3 * i + 2] - p[2]) ** 2).index };
}

// Sample Index: a field worked out on another geometry, read by index. fields(c) answers { v }
export function sampler(geometry, domain, type, fields) {
  const kind = domain === 'INSTANCE' ? 'instances' : geometry.mesh ? 'mesh' : 'points';
  const sz = SIZE[type], zero = sz === 1 ? (type === 'BOOLEAN' ? false : 0) : Array.from(column(type, 1));
  if (!geometry[kind]) return { at: () => zero };
  const c = new Context(geometry, kind, domain), data = col(fields(c).v, type, c.n), n = c.n;
  return {
    at(i, clamp) {
      if (clamp) i = Math.min(n - 1, Math.max(0, i));
      if (!(i >= 0 && i < n)) return zero;
      if (sz === 1) return type === 'BOOLEAN' ? data[i] !== 0 : data[i];
      const out = new Array(sz);
      for (let k = 0; k < sz; k++) out[k] = data[i * sz + k];
      return out;
    },
  };
}

// a collection's children as instances. children: [{ geometry, transform }]; a child collection
// comes as one child whose geometry is itself a collection (Blender keeps it one piece).
// Reset Children only applies with Separate Children, as in Blender.
export function collection(children, separate, reset) {
  if (!children.length) return EMPTY;
  const T = new Float32Array(children.length * 16), refIndex = new Int32Array(children.length);
  children.forEach((ch, i) => { T.set(reset && separate ? M4.identity() : ch.transform, 16 * i); refIndex[i] = i; });
  const all = new Geometry({ instances: new Instances(children.map((ch) => ch.geometry), refIndex, T) });
  if (separate) return all;
  return new Geometry({ instances: new Instances([all], new Int32Array(1), Float32Array.from(M4.identity())) });
}

// ---- CodeNodes code nodes ---------------------------------------------------------------
//
// A code node's GLSL runs on the graphics card here too: each vertex of the incoming mesh goes
// through its deform(), and the moved vertices come back (WebGL2 transform feedback). Blender
// does the same with a compute shader. options.gl: a WebGL2 context to use (a page makes its
// own when there is none); options.time / options.frame: the clock the code sees.

let sharedGl = null;
const programs = new WeakMap();

function webgl2(options) {
  if (options && options.gl) return options.gl;
  if (sharedGl && !sharedGl.isContextLost()) return sharedGl;
  let canvas = null;
  if (typeof OffscreenCanvas !== 'undefined') canvas = new OffscreenCanvas(1, 1);
  else if (typeof document !== 'undefined') canvas = document.createElement('canvas');
  sharedGl = canvas && canvas.getContext('webgl2');
  if (!sharedGl) {
    throw new Error('CodeNodes: this tree runs a code node, which needs WebGL2: in a browser it is found by itself; ' +
      'elsewhere pass one as build(params, { gl })');
  }
  return sharedGl;
}

function deformProgram(gl, prelude, code) {
  let cache = programs.get(gl);
  if (!cache) programs.set(gl, (cache = new Map()));
  const key = code.glsl;
  if (cache.has(key)) return cache.get(key);
  const compile = (type, source) => {
    const s = gl.createShader(type);
    gl.shaderSource(s, source); gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(`CodeNodes: the code node "${code.name}" didn't compile: ` + gl.getShaderInfoLog(s));
    return s;
  };
  const vertex = '#version 300 es\nprecision highp float;\nprecision highp int;\n' +
    'uniform float uTime;\nuniform float uFrame;\n' + code.uniforms.map((u) => `uniform float ${u};\n`).join('') +
    prelude + '\n' + code.glsl + '\n' +
    'in vec3 cnInP;\nin vec3 cnInN;\nout vec3 cnOutP;\nout vec4 cnOutC;\nout float cnOutV;\n' +
    'void main() {\n  Vertex v; v.position = cnInP; v.normal = cnInN; v.color = vec4(1.0); v.value = 0.0; v.index = float(gl_VertexID);\n' +
    `  ${code.entry}(v);\n  cnOutP = v.position; cnOutC = v.color; cnOutV = v.value; gl_Position = vec4(0.0);\n}\n`;
  const program = gl.createProgram();
  gl.attachShader(program, compile(gl.VERTEX_SHADER, vertex));
  gl.attachShader(program, compile(gl.FRAGMENT_SHADER, '#version 300 es\nprecision highp float;\nout vec4 c;\nvoid main() { c = vec4(0.0); }'));
  gl.transformFeedbackVaryings(program, ['cnOutP', 'cnOutC', 'cnOutV'], gl.SEPARATE_ATTRIBS);
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(`CodeNodes: the code node "${code.name}" didn't link: ` + gl.getProgramInfoLog(program));
  cache.set(key, program);
  return program;
}

// Run a code node's deform() over a geometry's mesh. values: its sliders, by uniform name.
// Answers the geometry with the moved vertices and the code's `color` and `value` attributes.
export function gpuDeform(geometry, prelude, code, values = {}, options = {}) {
  geometry = asGeometry(geometry);
  const mesh = geometry.mesh;
  if (!mesh || !mesh.nVerts) return geometry;
  const gl = webgl2(options), program = deformProgram(gl, prelude, code), n = mesh.nVerts;
  gl.useProgram(program);
  const clock = options.clock || {};
  const time = options.time ?? clock.time ?? 0, frame = options.frame ?? clock.frame ?? 0;
  const set = (name, v) => { const loc = gl.getUniformLocation(program, name); if (loc !== null) gl.uniform1f(loc, Number(v)); };
  set('uTime', time); set('uFrame', frame);
  for (const u of code.uniforms) set(u, values[u] ?? 0);
  const vao = gl.createVertexArray();
  gl.bindVertexArray(vao);
  const feed = (name, data) => {
    const loc = gl.getAttribLocation(program, name), buf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW);
    if (loc >= 0) { gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 3, gl.FLOAT, false, 0, 0); }
    return buf;
  };
  const inputs = [feed('cnInP', mesh.positions), feed('cnInN', mesh.vertNormals())];
  const sizes = [3, 4, 1], outputs = sizes.map((k) => {
    const buf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER, n * k * 4, gl.STATIC_READ);
    return buf;
  });
  gl.bindBuffer(gl.ARRAY_BUFFER, null);
  const tf = gl.createTransformFeedback();
  gl.bindTransformFeedback(gl.TRANSFORM_FEEDBACK, tf);
  outputs.forEach((buf, i) => gl.bindBufferBase(gl.TRANSFORM_FEEDBACK_BUFFER, i, buf));
  gl.enable(gl.RASTERIZER_DISCARD);
  gl.beginTransformFeedback(gl.POINTS);
  gl.drawArrays(gl.POINTS, 0, n);
  gl.endTransformFeedback();
  gl.disable(gl.RASTERIZER_DISCARD);
  gl.bindTransformFeedback(gl.TRANSFORM_FEEDBACK, null);
  outputs.forEach((_, i) => gl.bindBufferBase(gl.TRANSFORM_FEEDBACK_BUFFER, i, null));
  const read = outputs.map((buf, i) => {
    const out = new Float32Array(n * sizes[i]);
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.getBufferSubData(gl.ARRAY_BUFFER, 0, out);
    return out;
  });
  gl.bindBuffer(gl.ARRAY_BUFFER, null);
  gl.bindVertexArray(null);
  for (const buf of [...inputs, ...outputs]) gl.deleteBuffer(buf);
  gl.deleteVertexArray(vao); gl.deleteTransformFeedback(tf);
  const moved = mesh.with({ positions: read[0] });
  moved.attrs.set('color', { domain: 'POINT', type: 'FLOAT_COLOR', data: read[1] });
  moved.attrs.set('value', { domain: 'POINT', type: 'FLOAT', data: read[2] });
  return geometry.with({ mesh: moved });
}
