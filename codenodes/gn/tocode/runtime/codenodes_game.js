// CodeNodes — what a game needs around a geometry: collision shapes, levels of detail, meshlets.
//
// Everything here takes a Geometry from codenodes_gn.js (what a module's build() answers) and
// gives back plain arrays and numbers, so it fits any engine or physics library.
//
//   colliders(geometry, { level })   collision shapes, from one box up to the exact triangles
//   lods(geometry, { ratios })       the same mesh at several triangle budgets
//   meshlets(triangles)              small clusters with bounds, for culling piece by piece
//
// Results are Y up (three.js, most engines) unless you pass { yUp: false } for Blender's Z up.
//
// SPDX-License-Identifier: GPL-3.0-or-later

import * as gn from './codenodes_gn.js';

// ---- small helpers ------------------------------------------------------------------------------

const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const len = (a) => Math.hypot(a[0], a[1], a[2]);
const at = (P, i) => [P[3 * i], P[3 * i + 1], P[3 * i + 2]];

// Blender (Z up) to Y up: (x, y, z) -> (x, z, -y)
function turnPoints(P) {
  const out = new Float32Array(P.length);
  for (let i = 0; i < P.length; i += 3) { out[i] = P[i]; out[i + 1] = P[i + 2]; out[i + 2] = -P[i + 1]; }
  return out;
}
const turnVec = (v) => [v[0], v[2], -v[1]];
// a 4x4 (column by column) seen in Y-up space
export function turnMatrix(m) {
  const r = (row, col) => m[col * 4 + row], o = new Array(16).fill(0);
  const map = [0, 2, 1], sign = [1, 1, -1];           // new axis k reads old axis map[k], times sign[k]
  for (let row = 0; row < 3; row++) for (let col = 0; col < 3; col++) o[col * 4 + row] = sign[row] * sign[col] * r(map[row], map[col]);
  for (let row = 0; row < 3; row++) o[12 + row] = sign[row] * r(map[row], 3);
  o[15] = 1;
  return o;
}
// rotation matrix columns (9 numbers) -> quaternion [x, y, z, w]
function quatFromColumns(m) {
  const m00 = m[0], m10 = m[1], m20 = m[2], m01 = m[3], m11 = m[4], m21 = m[5], m02 = m[6], m12 = m[7], m22 = m[8];
  const t = m00 + m11 + m22;
  let x, y, z, w;
  if (t > 0) { const s = Math.sqrt(t + 1) * 2; w = s / 4; x = (m21 - m12) / s; y = (m02 - m20) / s; z = (m10 - m01) / s; }
  else if (m00 > m11 && m00 > m22) { const s = Math.sqrt(1 + m00 - m11 - m22) * 2; w = (m21 - m12) / s; x = s / 4; y = (m01 + m10) / s; z = (m02 + m20) / s; }
  else if (m11 > m22) { const s = Math.sqrt(1 + m11 - m00 - m22) * 2; w = (m02 - m20) / s; x = (m01 + m10) / s; y = s / 4; z = (m12 + m21) / s; }
  else { const s = Math.sqrt(1 + m22 - m00 - m11) * 2; w = (m10 - m01) / s; x = (m02 + m20) / s; y = (m12 + m21) / s; z = s / 4; }
  const l = Math.hypot(x, y, z, w) || 1;
  return [x / l, y / l, z / l, w / l];
}
// a 4x4 as { position, quaternion [x, y, z, w], scale }
export function decompose(m) {
  let sx = Math.hypot(m[0], m[1], m[2]);
  const sy = Math.hypot(m[4], m[5], m[6]), sz = Math.hypot(m[8], m[9], m[10]);
  const det = m[0] * (m[5] * m[10] - m[6] * m[9]) - m[4] * (m[1] * m[10] - m[2] * m[9]) + m[8] * (m[1] * m[6] - m[2] * m[5]);
  if (det < 0) sx = -sx;
  const rot = [m[0] / (sx || 1), m[1] / (sx || 1), m[2] / (sx || 1), m[4] / (sy || 1), m[5] / (sy || 1), m[6] / (sy || 1), m[8] / (sz || 1), m[9] / (sz || 1), m[10] / (sz || 1)];
  return { position: [m[12], m[13], m[14]], quaternion: quatFromColumns(rot), scale: [sx, sy, sz] };
}
const IDENTITY = { position: [0, 0, 0], quaternion: [0, 0, 0, 1], scale: [1, 1, 1] };

// ---- a mesh as welded triangles -------------------------------------------------------------------

// { positions, indices, material (per triangle), flat } with vertices at one place merged
export function weldedTriangles(mesh) {
  const { tris, faces, count } = mesh.cornerTris(), cv = mesh.cornerVerts, P = mesh.positions;
  const seen = new Map(), remap = new Int32Array(mesh.nVerts), pos = [];
  for (let v = 0; v < mesh.nVerts; v++) {
    const key = `${P[3 * v]},${P[3 * v + 1]},${P[3 * v + 2]}`;
    let i = seen.get(key);
    if (i === undefined) { i = pos.length / 3; seen.set(key, i); pos.push(P[3 * v], P[3 * v + 1], P[3 * v + 2]); }
    remap[v] = i;
  }
  const idx = [], material = [], mat = mesh.attrs.get('material_index');
  for (let t = 0; t < count; t++) {
    const a = remap[cv[tris[3 * t]]], b = remap[cv[tris[3 * t + 1]]], c = remap[cv[tris[3 * t + 2]]];
    if (a === b || b === c || a === c) continue;
    idx.push(a, b, c); material.push(mat ? mat.data[faces[t]] : 0);
  }
  const sharp = mesh.attrs.get('sharp_face');
  let flat = !!sharp;
  if (sharp) for (let i = 0; i < sharp.data.length; i++) if (!sharp.data[i]) { flat = false; break; }
  return { positions: Float32Array.from(pos), indices: Uint32Array.from(idx), material: Int32Array.from(material), flat, materials: mesh.materials.slice() };
}

// the pieces of a triangle mesh that don't touch each other: a part number for every triangle
export function connectedParts(indices, nVerts) {
  const parent = new Int32Array(nVerts);
  for (let i = 0; i < nVerts; i++) parent[i] = i;
  const find = (i) => { while (parent[i] !== i) { parent[i] = parent[parent[i]]; i = parent[i]; } return i; };
  for (let t = 0; t < indices.length; t += 3) {
    const a = find(indices[t]), b = find(indices[t + 1]), c = find(indices[t + 2]);
    parent[b] = a; parent[find(c)] = a;
  }
  const label = new Map(), part = new Int32Array(indices.length / 3);
  for (let t = 0; t < part.length; t++) {
    const root = find(indices[3 * t]);
    if (!label.has(root)) label.set(root, label.size);
    part[t] = label.get(root);
  }
  return { part, count: label.size };
}

// ---- boxes --------------------------------------------------------------------------------------

function aabb(P) {
  const min = [Infinity, Infinity, Infinity], max = [-Infinity, -Infinity, -Infinity];
  for (let i = 0; i < P.length; i++) { const k = i % 3; if (P[i] < min[k]) min[k] = P[i]; if (P[i] > max[k]) max[k] = P[i]; }
  return { min, max };
}
function alignedBox(P) {
  const { min, max } = aabb(P);
  return { center: [(min[0] + max[0]) / 2, (min[1] + max[1]) / 2, (min[2] + max[2]) / 2],
           halfExtents: [(max[0] - min[0]) / 2, (max[1] - min[1]) / 2, (max[2] - min[2]) / 2], quaternion: [0, 0, 0, 1] };
}
// the tightest box found by turning to the points' own main directions (or the plain one, if smaller)
export function orientedBox(P) {
  const n = P.length / 3, plain = alignedBox(P);
  if (n < 4) return plain;
  const mean = [0, 0, 0];
  for (let i = 0; i < P.length; i++) mean[i % 3] += P[i] / n;
  const c = [0, 0, 0, 0, 0, 0];                      // xx xy xz yy yz zz
  for (let i = 0; i < n; i++) {
    const x = P[3 * i] - mean[0], y = P[3 * i + 1] - mean[1], z = P[3 * i + 2] - mean[2];
    c[0] += x * x; c[1] += x * y; c[2] += x * z; c[3] += y * y; c[4] += y * z; c[5] += z * z;
  }
  // Jacobi turns until the matrix is diagonal: the columns of `v` are the main directions
  let a = [[c[0], c[1], c[2]], [c[1], c[3], c[4]], [c[2], c[4], c[5]]], v = [[1, 0, 0], [0, 1, 0], [0, 0, 1]];
  for (let sweep = 0; sweep < 24; sweep++) {
    let p = 0, q = 1;
    if (Math.abs(a[0][2]) > Math.abs(a[p][q])) { p = 0; q = 2; }
    if (Math.abs(a[1][2]) > Math.abs(a[p][q])) { p = 1; q = 2; }
    if (Math.abs(a[p][q]) < 1e-12) break;
    const theta = 0.5 * Math.atan2(2 * a[p][q], a[q][q] - a[p][p]), cs = Math.cos(theta), sn = Math.sin(theta);
    for (let k = 0; k < 3; k++) { const kp = a[k][p], kq = a[k][q]; a[k][p] = cs * kp - sn * kq; a[k][q] = sn * kp + cs * kq; }
    for (let k = 0; k < 3; k++) { const pk = a[p][k], qk = a[q][k]; a[p][k] = cs * pk - sn * qk; a[q][k] = sn * pk + cs * qk; }
    for (let k = 0; k < 3; k++) { const kp = v[k][p], kq = v[k][q]; v[k][p] = cs * kp - sn * kq; v[k][q] = sn * kp + cs * kq; }
  }
  let ax = [v[0][0], v[1][0], v[2][0]], ay = [v[0][1], v[1][1], v[2][1]];
  ax = ax.map((x) => x / (len(ax) || 1));
  let az = cross(ax, ay);
  az = az.map((x) => x / (len(az) || 1));
  ay = cross(az, ax);
  const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity], axes = [ax, ay, az];
  for (let i = 0; i < n; i++) for (let k = 0; k < 3; k++) {
    const d = P[3 * i] * axes[k][0] + P[3 * i + 1] * axes[k][1] + P[3 * i + 2] * axes[k][2];
    if (d < lo[k]) lo[k] = d;
    if (d > hi[k]) hi[k] = d;
  }
  const half = [(hi[0] - lo[0]) / 2, (hi[1] - lo[1]) / 2, (hi[2] - lo[2]) / 2], mid = [(hi[0] + lo[0]) / 2, (hi[1] + lo[1]) / 2, (hi[2] + lo[2]) / 2];
  const volume = (h) => h[0] * h[1] * h[2];
  if (!(volume(half) < volume(plain.halfExtents) * 0.98)) return plain;
  return { center: [0, 1, 2].map((k) => ax[k] * mid[0] + ay[k] * mid[1] + az[k] * mid[2]), halfExtents: half,
           quaternion: quatFromColumns([...ax, ...ay, ...az]) };
}

// ---- convex hulls ---------------------------------------------------------------------------------

function sphereDirections(count) {
  const out = [], golden = Math.PI * (3 - Math.sqrt(5));
  for (let i = 0; i < count; i++) {
    const y = 1 - (2 * (i + 0.5)) / count, r = Math.sqrt(1 - y * y), t = golden * i;
    out.push([Math.cos(t) * r, y, Math.sin(t) * r]);
  }
  return out;
}
// the points that stick out furthest in `count` directions: a small set with nearly the same hull
function extremes(P, count) {
  const n = P.length / 3, keep = new Set();
  for (const d of sphereDirections(count)) {
    let best = -Infinity, hit = 0;
    for (let i = 0; i < n; i++) { const v = P[3 * i] * d[0] + P[3 * i + 1] * d[1] + P[3 * i + 2] * d[2]; if (v > best) { best = v; hit = i; } }
    keep.add(hit);
  }
  const out = new Float32Array(keep.size * 3);
  let k = 0;
  for (const i of keep) { out[k++] = P[3 * i]; out[k++] = P[3 * i + 1]; out[k++] = P[3 * i + 2]; }
  return out;
}

// The convex hull of a set of points, kept to at most maxVerts corners (physics engines like
// them small). Answers { points, indices } or null when the points are flat or in a line.
export function convexHull(points, maxVerts = 32) {
  let P = points.length / 3 > 600 ? extremes(points, 512) : Float32Array.from(points);
  let hull = hullOf(P);
  if (hull && hull.points.length / 3 > maxVerts) {
    hull = hullOf(extremes(hull.points, maxVerts)) || hull;
    // fewer corners cut the shape short: grow it a little so it still covers what it wraps
    const H = hull.points, n = H.length / 3, mid = [0, 0, 0];
    for (let i = 0; i < H.length; i++) mid[i % 3] += H[i] / n;
    let grow = 1;
    for (let t = 0; t < hull.indices.length; t += 3) {
      const a = at(H, hull.indices[t]), nrm = cross(sub(at(H, hull.indices[t + 1]), a), sub(at(H, hull.indices[t + 2]), a)), reach = dot(nrm, sub(a, mid));
      if (!(reach > 0)) continue;
      for (let i = 0; i < P.length; i += 3) { const r = (nrm[0] * (P[i] - mid[0]) + nrm[1] * (P[i + 1] - mid[1]) + nrm[2] * (P[i + 2] - mid[2])) / reach; if (r > grow) grow = r; }
    }
    grow = Math.min(grow, 1.25);
    if (grow > 1) for (let i = 0; i < H.length; i++) H[i] = mid[i % 3] + (H[i] - mid[i % 3]) * grow;
  }
  return hull;
}
function hullOf(P) {
  const n = P.length / 3;
  if (n < 4) return null;
  const p = (i) => at(P, i), box = aabb(P), size = Math.max(box.max[0] - box.min[0], box.max[1] - box.min[1], box.max[2] - box.min[2]);
  const eps = size * 1e-7;
  if (!(size > 0)) return null;
  // a first tetrahedron: two far-apart points, the one furthest from their line, then from their plane
  let i0 = 0, i1 = 0;
  for (let i = 0; i < n; i++) { if (P[3 * i] < P[3 * i0]) i0 = i; if (P[3 * i] > P[3 * i1]) i1 = i; }
  if (i0 === i1) for (let i = 0; i < n; i++) { if (P[3 * i + 1] < P[3 * i0 + 1]) i0 = i; if (P[3 * i + 1] > P[3 * i1 + 1]) i1 = i; }
  if (i0 === i1) for (let i = 0; i < n; i++) { if (P[3 * i + 2] < P[3 * i0 + 2]) i0 = i; if (P[3 * i + 2] > P[3 * i1 + 2]) i1 = i; }
  if (i0 === i1) return null;
  const line = sub(p(i1), p(i0));
  let i2 = -1, best = eps * eps;
  for (let i = 0; i < n; i++) { const c = cross(line, sub(p(i), p(i0))), d = dot(c, c); if (d > best) { best = d; i2 = i; } }
  if (i2 < 0) return null;
  const normal = cross(line, sub(p(i2), p(i0)));
  let i3 = -1;
  best = eps * len(normal);
  for (let i = 0; i < n; i++) { const d = Math.abs(dot(normal, sub(p(i), p(i0)))); if (d > best) { best = d; i3 = i; } }
  if (i3 < 0) return null;
  const inside = [0, 1, 2].map((k) => (P[3 * i0 + k] + P[3 * i1 + k] + P[3 * i2 + k] + P[3 * i3 + k]) / 4);
  let faces = [];
  const add = (a, b, c) => {
    let nrm = cross(sub(p(b), p(a)), sub(p(c), p(a)));
    if (dot(nrm, sub(inside, p(a))) > 0) { const t = b; b = c; c = t; nrm = [-nrm[0], -nrm[1], -nrm[2]]; }
    const l = len(nrm) || 1;
    faces.push({ a, b, c, n: [nrm[0] / l, nrm[1] / l, nrm[2] / l] });
  };
  add(i0, i1, i2); add(i0, i1, i3); add(i0, i2, i3); add(i1, i2, i3);
  for (let i = 0; i < n; i++) {
    if (i === i0 || i === i1 || i === i2 || i === i3) continue;
    const q = p(i), seen = [], rest = [];
    for (const f of faces) (dot(f.n, sub(q, p(f.a))) > eps ? seen : rest).push(f);
    if (!seen.length) continue;
    // the rim of what the point can see: edges whose other side stays
    const edges = new Set();
    for (const f of seen) for (const [u, v] of [[f.a, f.b], [f.b, f.c], [f.c, f.a]]) edges.add(u * n + v);
    faces = rest;
    for (const f of seen) for (const [u, v] of [[f.a, f.b], [f.b, f.c], [f.c, f.a]]) if (!edges.has(v * n + u)) add(u, v, i);
  }
  const used = new Map(), pts = [], idx = [];
  const take = (i) => { let k = used.get(i); if (k === undefined) { k = used.size; used.set(i, k); pts.push(P[3 * i], P[3 * i + 1], P[3 * i + 2]); } return k; };
  for (const f of faces) idx.push(take(f.a), take(f.b), take(f.c));
  return { points: Float32Array.from(pts), indices: Uint32Array.from(idx) };
}

// ---- fewer triangles: edges folded away where it changes the shape least ----------------------------

// positions and indices of a welded triangle mesh, cut down to about `target` triangles.
// options: { material (per triangle, carried along), locked (per vertex: never moves),
// maxError (stop when folding would move the surface further than this) }
export function simplify(positions, indices, target, options = {}) {
  const nV = positions.length / 3, nT = indices.length / 3;
  const P = Float64Array.from(positions), tri = Int32Array.from(indices), alive = new Uint8Array(nT).fill(1);
  const locked = options.locked || null, Qm = new Float64Array(nV * 10), vertTris = Array.from({ length: nV }, () => []);
  const addPlane = (v, a, b, c, d, w) => {
    const q = v * 10;
    Qm[q] += w * a * a; Qm[q + 1] += w * a * b; Qm[q + 2] += w * a * c; Qm[q + 3] += w * a * d; Qm[q + 4] += w * b * b;
    Qm[q + 5] += w * b * c; Qm[q + 6] += w * b * d; Qm[q + 7] += w * c * c; Qm[q + 8] += w * c * d; Qm[q + 9] += w * d * d;
  };
  const triNormal = (t, out) => {
    const a = tri[3 * t] * 3, b = tri[3 * t + 1] * 3, c = tri[3 * t + 2] * 3;
    const ux = P[b] - P[a], uy = P[b + 1] - P[a + 1], uz = P[b + 2] - P[a + 2], vx = P[c] - P[a], vy = P[c + 1] - P[a + 1], vz = P[c + 2] - P[a + 2];
    out[0] = uy * vz - uz * vy; out[1] = uz * vx - ux * vz; out[2] = ux * vy - uy * vx;
  };
  const edgeCount = new Map(), nrm = [0, 0, 0];
  for (let t = 0; t < nT; t++) {
    triNormal(t, nrm);
    const l = Math.hypot(nrm[0], nrm[1], nrm[2]);
    for (let k = 0; k < 3; k++) {
      const v = tri[3 * t + k], w = tri[3 * t + (k + 1) % 3], key = v < w ? v * nV + w : w * nV + v;
      vertTris[v].push(t);
      edgeCount.set(key, (edgeCount.get(key) || 0) + 1);
    }
    if (!(l > 0)) continue;
    const a = nrm[0] / l, b = nrm[1] / l, c = nrm[2] / l, v0 = tri[3 * t] * 3, d = -(a * P[v0] + b * P[v0 + 1] + c * P[v0 + 2]);
    for (let k = 0; k < 3; k++) addPlane(tri[3 * t + k], a, b, c, d, l * 0.5);
  }
  // open edges hold their line: a wall through each one, square to its face
  for (let t = 0; t < nT; t++) {
    triNormal(t, nrm);
    const l = Math.hypot(nrm[0], nrm[1], nrm[2]);
    if (!(l > 0)) continue;
    for (let k = 0; k < 3; k++) {
      const v = tri[3 * t + k], w = tri[3 * t + (k + 1) % 3];
      if (edgeCount.get(v < w ? v * nV + w : w * nV + v) !== 1) continue;
      const e = [P[3 * w] - P[3 * v], P[3 * w + 1] - P[3 * v + 1], P[3 * w + 2] - P[3 * v + 2]];
      let wall = cross(e, nrm);
      const wl = len(wall);
      if (!(wl > 0)) continue;
      wall = wall.map((x) => x / wl);
      const d = -(wall[0] * P[3 * v] + wall[1] * P[3 * v + 1] + wall[2] * P[3 * v + 2]), weight = dot(e, e) * 8;
      addPlane(v, wall[0], wall[1], wall[2], d, weight); addPlane(w, wall[0], wall[1], wall[2], d, weight);
    }
  }
  const q = new Float64Array(10);
  const errorAt = (x, y, z) => q[0] * x * x + 2 * q[1] * x * y + 2 * q[2] * x * z + 2 * q[3] * x + q[4] * y * y + 2 * q[5] * y * z + 2 * q[6] * y + q[7] * z * z + 2 * q[8] * z + q[9];
  // the cheapest place to put the vertex an edge folds into
  const plan = (a, b) => {
    for (let k = 0; k < 10; k++) q[k] = Qm[a * 10 + k] + Qm[b * 10 + k];
    const pa = at(P, a), pb = at(P, b);
    if (locked && locked[a]) return { cost: errorAt(...pa), to: pa };
    if (locked && locked[b]) return { cost: errorAt(...pb), to: pb };
    let to = [(pa[0] + pb[0]) / 2, (pa[1] + pb[1]) / 2, (pa[2] + pb[2]) / 2], cost = errorAt(...to);
    for (const c of [pa, pb]) { const e = errorAt(...c); if (e < cost) { cost = e; to = c; } }
    const det = q[0] * (q[4] * q[7] - q[5] * q[5]) - q[1] * (q[1] * q[7] - q[5] * q[2]) + q[2] * (q[1] * q[5] - q[4] * q[2]);
    if (Math.abs(det) > 1e-12 * (Math.abs(q[0] * q[4] * q[7]) + 1e-30)) {
      const x = -(q[3] * (q[4] * q[7] - q[5] * q[5]) - q[1] * (q[6] * q[7] - q[5] * q[8]) + q[2] * (q[6] * q[5] - q[4] * q[8])) / det;
      const y = -(q[0] * (q[6] * q[7] - q[8] * q[5]) - q[3] * (q[1] * q[7] - q[5] * q[2]) + q[2] * (q[1] * q[8] - q[6] * q[2])) / det;
      const z = -(q[0] * (q[4] * q[8] - q[5] * q[6]) - q[1] * (q[1] * q[8] - q[6] * q[2]) + q[3] * (q[1] * q[5] - q[4] * q[2])) / det;
      const span = Math.hypot(pa[0] - pb[0], pa[1] - pb[1], pa[2] - pb[2]);
      // only when it lands near the edge: far-off answers come from nearly flat patches
      if (Math.hypot(x - to[0], y - to[1], z - to[2]) < span * 2) { const e = errorAt(x, y, z); if (e < cost) { cost = e; to = [x, y, z]; } }
    }
    return { cost: Math.max(cost, 0), to };
  };
  // a heap of edges, cheapest first; an entry is stale once either end has changed
  const heap = [], stamp = new Int32Array(nV), dead = new Uint8Array(nV);
  const push = (a, b) => {
    if (locked && locked[a] && locked[b]) return;
    const pl = plan(a, b), item = { cost: pl.cost, a, b, to: pl.to, sa: stamp[a], sb: stamp[b] };
    let i = heap.length;
    heap.push(item);
    while (i > 0) { const up = (i - 1) >> 1; if (heap[up].cost <= item.cost) break; heap[i] = heap[up]; i = up; }
    heap[i] = item;
  };
  const pop = () => {
    const top = heap[0], last = heap.pop();
    if (heap.length) {
      let i = 0;
      for (;;) {
        let k = 2 * i + 1;
        if (k >= heap.length) break;
        if (k + 1 < heap.length && heap[k + 1].cost < heap[k].cost) k++;
        if (heap[k].cost >= last.cost) break;
        heap[i] = heap[k]; i = k;
      }
      heap[i] = last;
    }
    return top;
  };
  for (const key of edgeCount.keys()) push(Math.floor(key / nV), key % nV);
  let left = nT, worst = 0;
  const maxError = options.maxError === undefined ? Infinity : options.maxError * options.maxError;
  const before = [0, 0, 0], after = [0, 0, 0];
  // would moving vertex v to `to` turn any of its triangles (other than the ones that vanish) over?
  const flips = (v, other, to) => {
    for (const t of vertTris[v]) {
      if (!alive[t]) continue;
      const i0 = tri[3 * t], i1 = tri[3 * t + 1], i2 = tri[3 * t + 2];
      if (i0 === other || i1 === other || i2 === other) continue;
      triNormal(t, before);
      const keep = [P[3 * v], P[3 * v + 1], P[3 * v + 2]];
      P[3 * v] = to[0]; P[3 * v + 1] = to[1]; P[3 * v + 2] = to[2];
      triNormal(t, after);
      P[3 * v] = keep[0]; P[3 * v + 1] = keep[1]; P[3 * v + 2] = keep[2];
      if (dot(before, after) < 0.2 * len(before) * len(after)) return true;
    }
    return false;
  };
  while (left > target && heap.length) {
    const item = pop(), a = item.a, b = item.b;
    if (dead[a] || dead[b] || item.sa !== stamp[a] || item.sb !== stamp[b]) continue;
    if (item.cost > maxError) break;
    if (flips(a, b, item.to) || flips(b, a, item.to)) continue;
    // fold b into a
    P[3 * a] = item.to[0]; P[3 * a + 1] = item.to[1]; P[3 * a + 2] = item.to[2];
    for (let k = 0; k < 10; k++) Qm[a * 10 + k] += Qm[b * 10 + k];
    for (const t of vertTris[b]) {
      if (!alive[t]) continue;
      const base = 3 * t;
      if (tri[base] === a || tri[base + 1] === a || tri[base + 2] === a) { alive[t] = 0; left--; continue; }
      for (let k = 0; k < 3; k++) if (tri[base + k] === b) tri[base + k] = a;
      vertTris[a].push(t);
    }
    vertTris[a] = vertTris[a].filter((t) => alive[t]);
    vertTris[b] = [];
    dead[b] = 1; stamp[a]++;
    if (locked && locked[b]) locked[a] = 1;
    if (item.cost > worst) worst = item.cost;
    const near = new Set();
    for (const t of vertTris[a]) for (let k = 0; k < 3; k++) if (tri[3 * t + k] !== a) near.add(tri[3 * t + k]);
    for (const v of near) push(a, v);
  }
  // pack what is left
  const newIndex = new Int32Array(nV).fill(-1), pos = [], idx = [], material = options.material ? [] : null;
  for (let t = 0; t < nT; t++) {
    if (!alive[t]) continue;
    for (let k = 0; k < 3; k++) {
      const v = tri[3 * t + k];
      if (newIndex[v] < 0) { newIndex[v] = pos.length / 3; pos.push(P[3 * v], P[3 * v + 1], P[3 * v + 2]); }
      idx.push(newIndex[v]);
    }
    if (material) material.push(options.material[t]);
  }
  const out = { positions: Float32Array.from(pos), indices: Uint32Array.from(idx), error: Math.sqrt(worst) };
  if (material) out.material = Int32Array.from(material);
  return out;
}

// ---- triangles ready to draw ----------------------------------------------------------------------

// welded triangles -> { positions, normals, indices, groups, materials, flat }, one run per material
function drawable(w, yUp) {
  const nT = w.indices.length / 3, order = new Int32Array(nT);
  for (let t = 0; t < nT; t++) order[t] = t;
  if (w.material) order.sort((a, b) => w.material[a] - w.material[b] || a - b);
  const indices = new Uint32Array(nT * 3), groups = [];
  let group = null;
  for (let o = 0; o < nT; o++) {
    const t = order[o], m = w.material ? w.material[t] : 0;
    if (!group || group.material !== m) { group = { start: o * 3, count: 0, material: m }; groups.push(group); }
    indices[3 * o] = w.indices[3 * t]; indices[3 * o + 1] = w.indices[3 * t + 1]; indices[3 * o + 2] = w.indices[3 * t + 2];
    group.count += 3;
  }
  const P = w.positions, normals = new Float32Array(P.length);
  for (let t = 0; t < indices.length; t += 3) {
    const a = indices[t], b = indices[t + 1], c = indices[t + 2], n = cross(sub(at(P, b), at(P, a)), sub(at(P, c), at(P, a)));
    for (const v of [a, b, c]) { normals[3 * v] += n[0]; normals[3 * v + 1] += n[1]; normals[3 * v + 2] += n[2]; }
  }
  for (let i = 0; i < normals.length; i += 3) { const l = Math.hypot(normals[i], normals[i + 1], normals[i + 2]) || 1; normals[i] /= l; normals[i + 1] /= l; normals[i + 2] /= l; }
  return { positions: yUp ? turnPoints(P) : P, normals: yUp ? turnPoints(normals) : normals, indices, groups,
           materials: w.materials || [], flat: !!w.flat };
}

// ---- levels of detail ---------------------------------------------------------------------------

// The same mesh at several triangle budgets. options: { ratios: [1, 0.5, 0.25, 0.1], yUp: true }.
// Answers [{ ratio, triangles, error, distance, positions, normals, indices, groups, materials, flat }]
// where `distance` is a suggested distance to switch to that level at (from the mesh's size).
export function lods(geometry, options = {}) {
  const yUp = options.yUp !== false, ratios = options.ratios || [1, 0.5, 0.25, 0.1];
  const mesh = gn.realizeInstances(gn.asGeometry(geometry)).mesh;
  if (!mesh || !mesh.nFaces) return [];
  const full = weldedTriangles(mesh), box = aabb(full.positions), radius = len(sub(box.max, box.min)) / 2;
  const nT = full.indices.length / 3, out = [];
  let current = full;
  for (const ratio of ratios) {
    if (ratio < 1) {
      // each level starts from the one before: quicker, and the levels nest
      const cut = simplify(current.positions, current.indices, Math.max(4, Math.round(nT * ratio)), { material: current.material });
      current = { ...cut, materials: full.materials, flat: full.flat };
    }
    const level = drawable(current, yUp);
    out.push({ ratio, triangles: level.indices.length / 3, error: current.error || 0,
               distance: ratio >= 1 ? 0 : radius * (options.distanceScale || 4) / Math.sqrt(ratio), ...level });
  }
  return out;
}

// ---- collision shapes -----------------------------------------------------------------------------

export const COLLIDER_LEVELS = ['box', 'boxes', 'hull', 'hulls', 'mesh', 'exact'];

// the things to wrap: the geometry's own mesh, and each thing it instances with where it is placed
function collisionParts(geometry, perInstance) {
  const g = gn.asGeometry(geometry), out = [];
  if (!perInstance || !g.instances) {
    const mesh = gn.realizeInstances(g).mesh;
    if (mesh && mesh.nFaces) out.push({ mesh, matrices: null });
    return out;
  }
  if (g.mesh && g.mesh.nFaces) out.push({ mesh: g.mesh, matrices: null });
  for (const group of gn.instanceGroups(g)) if (group.geometry.mesh && group.geometry.mesh.nFaces) out.push({ mesh: group.geometry.mesh, matrices: group.transforms });
  return out;
}

// Collision shapes for a geometry, at the level of detail you ask for:
//
//   'box'     one box around each thing              (cheapest)
//   'boxes'   a box around each separate piece
//   'hull'    one convex hull around each thing
//   'hulls'   a convex hull around each separate piece
//   'mesh'    the triangles, cut down to `ratio` of them (default 0.15, never below `minTriangles`, 48)
//   'exact'   every triangle                         (dearest; fine for static ground)
//   'heightfield'  a grid of heights: the usual choice for terrain
//   'auto'    a heightfield for ground-like sheets, hulls for the rest
//
// "Each thing" is the geometry's own mesh, plus whatever it instances: an instanced tree gets
// one shape, with a placement for every copy, instead of thousands of shapes.
//
// Answers { level, shapes, bounds }. A shape is one of
//   { type: 'box', center, halfExtents, quaternion }
//   { type: 'hull', points, indices }
//   { type: 'trimesh', positions, indices }
//   { type: 'heightfield', rows, columns, heights, origin, cellSize }
// and always has `placements`: [{ position, quaternion, scale }] (quaternions are [x, y, z, w]).
// The shape is in its own space; a placement puts one copy of it in the world.
export function colliders(geometry, options = {}) {
  const yUp = options.yUp !== false;
  let level = options.level || 'auto';
  const g = gn.asGeometry(geometry);
  if (level === 'auto') level = looksLikeGround(g) ? 'heightfield' : 'hulls';
  if (level === 'heightfield') {
    const field = heightfield(g, options);
    return { level, shapes: field ? [field] : [], bounds: worldBounds(g, yUp) };
  }
  if (!COLLIDER_LEVELS.includes(level)) throw new Error(`CodeNodes: no collider level called '${level}'. There is: ${COLLIDER_LEVELS.join(', ')}, heightfield, auto`);
  const shapes = [];
  for (const part of collisionParts(g, options.perInstance !== false)) {
    const w = weldedTriangles(part.mesh);
    if (!w.indices.length) continue;
    const placements = part.matrices ? placementsOf(part.matrices, yUp) : [IDENTITY];
    const fixed = !!part.matrices;                       // placed copies may be stretched: keep boxes square to them
    const pieces = level === 'boxes' || level === 'hulls' ? splitParts(w, options.maxPieces || 256) : [w.positions];
    for (const pts of pieces) {
      const P = yUp ? turnPoints(pts) : pts;
      if (level === 'box' || level === 'boxes') { shapes.push({ type: 'box', ...(fixed ? alignedBox(P) : orientedBox(P)), placements }); continue; }
      if (level === 'hull' || level === 'hulls') {
        const hull = convexHull(P, options.maxHullVertices || 32);
        shapes.push(hull ? { type: 'hull', ...hull, placements } : { type: 'box', ...alignedBox(P), placements });
      }
    }
    if (level === 'mesh' || level === 'exact') {
      const nT = w.indices.length / 3, ratio = options.ratio === undefined ? 0.15 : options.ratio;
      const cut = level === 'exact' ? w : simplify(w.positions, w.indices, Math.max(Math.min(nT, options.minTriangles || 48), Math.round(nT * ratio)), { maxError: options.maxError });
      shapes.push({ type: 'trimesh', positions: yUp ? turnPoints(cut.positions) : cut.positions, indices: yUp ? cut.indices : cut.indices, placements });
    }
  }
  return { level, shapes, bounds: worldBounds(g, yUp) };
}

function placementsOf(matrices, yUp) {
  const out = [];
  for (let i = 0; i < matrices.length; i += 16) {
    const m = Array.from(matrices.subarray(i, i + 16));
    out.push(decompose(yUp ? turnMatrix(m) : m));
  }
  return out;
}

// the points of each separate piece of a welded mesh (small pieces past `limit` share one)
function splitParts(w, limit) {
  const { part, count } = connectedParts(w.indices, w.positions.length / 3);
  if (count <= 1) return [w.positions];
  const sets = Array.from({ length: Math.min(count, limit) }, () => new Set());
  for (let t = 0; t < part.length; t++) {
    const s = sets[Math.min(part[t], limit - 1)];
    s.add(w.indices[3 * t]); s.add(w.indices[3 * t + 1]); s.add(w.indices[3 * t + 2]);
  }
  return sets.map((s) => { const P = new Float32Array(s.size * 3); let k = 0; for (const v of s) { P[k++] = w.positions[3 * v]; P[k++] = w.positions[3 * v + 1]; P[k++] = w.positions[3 * v + 2]; } return P; });
}

function worldBounds(g, yUp) {
  const b = gn.bounds(gn.realizeInstances(g));
  if (!b) return null;
  if (!yUp) return b;
  return { min: [b.min[0], b.min[2], -b.max[1]], max: [b.max[0], b.max[2], -b.min[1]] };
}

// ground-like: one sheet whose faces all look up, with nothing instanced on it
function looksLikeGround(g) {
  const mesh = g.mesh;
  if (!mesh || !mesh.nFaces || g.instances) return false;
  const N = mesh.faceNormals();
  for (let f = 0; f < mesh.nFaces; f++) if (N[3 * f + 2] < 0.05) return false;
  return true;
}

// A grid of heights read off the top of the geometry. options: { cellSize } or { rows, columns }.
// heights[row * columns + column] is the height at
//   Y up:  x = origin[0] + column * cellSize[0],  z = origin[1] + row * cellSize[1]   (height along +Y)
//   Z up:  x = origin[0] + column * cellSize[0],  y = origin[1] + row * cellSize[1]   (height along +Z)
// Where nothing is below a cell the height is `floor` (default: the lowest point of the geometry).
export function heightfield(geometry, options = {}) {
  const yUp = options.yUp !== false, g = gn.realizeInstances(gn.asGeometry(geometry)), b = gn.bounds(g);
  if (!b || !g.mesh || !g.mesh.nFaces) return null;
  const sizeX = b.max[0] - b.min[0], sizeY = b.max[1] - b.min[1];
  let columns = options.columns, rows = options.rows;
  if (!columns || !rows) {
    const cell = options.cellSize || Math.max(sizeX, sizeY) / 64;
    columns = Math.max(2, Math.round(sizeX / cell) + 1); rows = Math.max(2, Math.round(sizeY / cell) + 1);
  }
  const dx = sizeX / (columns - 1), dy = sizeY / (rows - 1), heights = new Float32Array(rows * columns);
  const caster = gn.raycaster(g), top = b.max[2] + 1, reach = b.max[2] - b.min[2] + 2;
  const floor = options.floor === undefined ? b.min[2] : options.floor;
  for (let r = 0; r < rows; r++) for (let c = 0; c < columns; c++) {
    // rows run along +Z when Y is up, which is Blender's -Y
    const x = Math.min(b.max[0] - 1e-5, Math.max(b.min[0] + 1e-5, b.min[0] + c * dx));
    const yb = yUp ? b.max[1] - r * dy : b.min[1] + r * dy, y = Math.min(b.max[1] - 1e-5, Math.max(b.min[1] + 1e-5, yb));
    const hit = caster.cast([x, y, top], [0, 0, -1], reach);
    heights[r * columns + c] = hit.hit ? hit.position[2] : floor;
  }
  return { type: 'heightfield', rows, columns, heights, origin: yUp ? [b.min[0], -b.max[1]] : [b.min[0], b.min[1]],
           cellSize: [dx, dy], minHeight: b.min[2], maxHeight: b.max[2], placements: [IDENTITY] };
}

// call fn(shape, placement) for every copy of every shape
export function eachCollider(result, fn) {
  for (const shape of result.shapes) for (const placement of shape.placements) fn(shape, placement);
}

// ---- meshlets ---------------------------------------------------------------------------------------

// Split drawable triangles ({ positions, indices }) into meshlets: small clusters of neighbouring
// triangles, each with a bounding sphere and a cone of the directions it faces, so a renderer
// can skip the ones that are off screen or turned away. options: { maxVertices: 64, maxTriangles: 124 }
//
// The layout follows meshoptimizer, which most meshlet renderers read:
//   meshlets          Uint32Array, 4 per meshlet: vertex offset, triangle offset, vertex count, triangle count
//   meshletVertices   Uint32Array: indices into `positions`
//   meshletTriangles  Uint8Array: 3 per triangle, indices into that meshlet's slice of meshletVertices
//   bounds            Float32Array, 8 per meshlet: centre xyz, radius, cone axis xyz, cone cutoff
// plus, for drawing without any of that:
//   indices           the triangles reordered meshlet by meshlet
//   ranges            Uint32Array, 2 per meshlet: where its indices start, and how many
export function meshlets(triangles, options = {}) {
  const P = triangles.positions, index = triangles.indices, nT = index.length / 3, nV = P.length / 3;
  const maxV = Math.min(255, options.maxVertices || 64), maxT = options.maxTriangles || 124;
  // triangles that share an edge
  const edgeTris = new Map(), neighbours = Array.from({ length: nT }, () => []);
  for (let t = 0; t < nT; t++) for (let k = 0; k < 3; k++) {
    const a = index[3 * t + k], b = index[3 * t + (k + 1) % 3], key = a < b ? a * nV + b : b * nV + a, list = edgeTris.get(key);
    if (list) { for (const o of list) { neighbours[t].push(o); neighbours[o].push(t); } list.push(t); } else edgeTris.set(key, [t]);
  }
  const centre = new Float32Array(nT * 3);
  for (let t = 0; t < nT; t++) for (let k = 0; k < 3; k++) centre[3 * t + k] = (P[3 * index[3 * t] + k] + P[3 * index[3 * t + 1] + k] + P[3 * index[3 * t + 2] + k]) / 3;
  const done = new Uint8Array(nT), local = new Int32Array(nV).fill(-1);
  const lets = [], verts = [], tris = [], frontier = new Set();
  let next = 0;
  while (true) {
    // start beside the last meshlet when there is something there, else at the first triangle left
    let seed = -1;
    for (const t of frontier) { if (!done[t]) { seed = t; break; } }
    frontier.clear();
    while (seed < 0 && next < nT) { if (!done[next]) seed = next; else next++; }
    if (seed < 0) break;
    const mine = [], myVerts = [], mid = [0, 0, 0];
    const take = (t) => {
      done[t] = 1; mine.push(t);
      for (let k = 0; k < 3; k++) { const v = index[3 * t + k]; if (local[v] < 0) { local[v] = myVerts.length; myVerts.push(v); } mid[k] += centre[3 * t + k]; }
      frontier.delete(t);
      for (const o of neighbours[t]) if (!done[o]) frontier.add(o);
    };
    const extra = (t) => (local[index[3 * t]] < 0 ? 1 : 0) + (local[index[3 * t + 1]] < 0 ? 1 : 0) + (local[index[3 * t + 2]] < 0 ? 1 : 0);
    take(seed);
    while (mine.length < maxT) {
      // the neighbour that adds the fewest new vertices, and of those the nearest to the middle
      let best = -1, bestScore = Infinity;
      for (const t of frontier) {
        const add = extra(t);
        if (myVerts.length + add > maxV) continue;
        const d = Math.hypot(centre[3 * t] - mid[0] / mine.length, centre[3 * t + 1] - mid[1] / mine.length, centre[3 * t + 2] - mid[2] / mine.length);
        const score = add * 1e6 + d;
        if (score < bestScore) { bestScore = score; best = t; }
      }
      if (best < 0) break;
      take(best);
    }
    lets.push(verts.length, tris.length / 3, myVerts.length, mine.length);
    for (const t of mine) tris.push(local[index[3 * t]], local[index[3 * t + 1]], local[index[3 * t + 2]]);
    for (const v of myVerts) { verts.push(v); local[v] = -1; }
  }
  const count = lets.length / 4, bounds = new Float32Array(count * 8), indices = new Uint32Array(tris.length), ranges = new Uint32Array(count * 2);
  for (let m = 0; m < count; m++) {
    const v0 = lets[4 * m], t0 = lets[4 * m + 1], vn = lets[4 * m + 2], tn = lets[4 * m + 3];
    const c = [0, 0, 0], axis = [0, 0, 0], normals = [];
    for (let i = 0; i < vn; i++) for (let k = 0; k < 3; k++) c[k] += P[3 * verts[v0 + i] + k] / vn;
    let radius = 0;
    for (let i = 0; i < vn; i++) radius = Math.max(radius, Math.hypot(P[3 * verts[v0 + i]] - c[0], P[3 * verts[v0 + i] + 1] - c[1], P[3 * verts[v0 + i] + 2] - c[2]));
    for (let t = 0; t < tn; t++) {
      const a = verts[v0 + tris[3 * (t0 + t)]], b = verts[v0 + tris[3 * (t0 + t) + 1]], d = verts[v0 + tris[3 * (t0 + t) + 2]];
      indices[3 * (t0 + t)] = a; indices[3 * (t0 + t) + 1] = b; indices[3 * (t0 + t) + 2] = d;
      const n = cross(sub(at(P, b), at(P, a)), sub(at(P, d), at(P, a))), l = len(n);
      if (l > 0) { normals.push([n[0] / l, n[1] / l, n[2] / l]); axis[0] += n[0]; axis[1] += n[1]; axis[2] += n[2]; }
    }
    const al = len(axis) || 1, unit = [axis[0] / al, axis[1] / al, axis[2] / al];
    let spread = 1;
    for (const n of normals) spread = Math.min(spread, dot(n, unit));
    // cutoff 1 means "faces every way: never skip it for looking away"
    bounds.set([c[0], c[1], c[2], radius, unit[0], unit[1], unit[2], spread <= 0.1 ? 1 : Math.sqrt(1 - spread * spread)], m * 8);
    ranges[2 * m] = 3 * t0; ranges[2 * m + 1] = 3 * tn;
  }
  return { count, meshlets: Uint32Array.from(lets), meshletVertices: Uint32Array.from(verts), meshletTriangles: Uint8Array.from(tris), bounds, indices, ranges };
}

// Which meshlets can be seen. camera: { position, planes } where planes are 6 x [nx, ny, nz, d]
// (inside when n·p + d >= 0), in the same space as the meshlets; `planes` may be left out.
// Writes 1 or 0 for each meshlet into `out` and answers how many are visible.
export function visibleMeshlets(result, camera, out) {
  const B = result.bounds, eye = camera.position, planes = camera.planes;
  let shown = 0;
  for (let m = 0; m < result.count; m++) {
    const x = B[8 * m], y = B[8 * m + 1], z = B[8 * m + 2], r = B[8 * m + 3];
    let see = 1;
    if (planes) for (const p of planes) if (p[0] * x + p[1] * y + p[2] * z + p[3] < -r) { see = 0; break; }
    if (see && eye && B[8 * m + 7] < 1) {
      const dx = x - eye[0], dy = y - eye[1], dz = z - eye[2], d = Math.hypot(dx, dy, dz);
      // every triangle in the meshlet faces away from the eye
      if (dx * B[8 * m + 4] + dy * B[8 * m + 5] + dz * B[8 * m + 6] >= B[8 * m + 7] * d + r) see = 0;
    }
    out[m] = see; shown += see;
  }
  return shown;
}

// Everything a game wants from one geometry in one go: triangles to draw, levels of detail,
// collision shapes and (if asked) meshlets. options: { yUp, lods: [ratios] | false,
// colliders: level | options | false, meshlets: true | options | false }
export function gameAsset(geometry, options = {}) {
  const yUp = options.yUp !== false, g = gn.asGeometry(geometry), out = { triangles: gn.toTriangles(g, { yUp }) };
  if (options.lods !== false) out.lods = lods(g, { yUp, ratios: Array.isArray(options.lods) ? options.lods : undefined });
  if (options.colliders !== false) out.colliders = colliders(g, typeof options.colliders === 'string' ? { level: options.colliders, yUp } : { yUp, ...(options.colliders || {}) });
  if (options.meshlets) {
    const source = out.lods ? out.lods[0] : drawable(weldedTriangles(gn.realizeInstances(g).mesh), yUp);
    out.meshlets = { ...source, ...meshlets(source, options.meshlets === true ? {} : options.meshlets) };
  }
  return out;
}
