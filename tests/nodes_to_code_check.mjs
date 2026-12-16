// The JavaScript half of tests/test_nodes_to_code.py: run each exported module and compare what
// it builds with what Blender built; then the game side. Prints one JSON line at the end.
//
//   node tests/nodes_to_code_check.mjs <folder written by the test>
import fs from "fs";
import path from "path";
import { pathToFileURL } from "url";

const dir = path.resolve(process.argv[2]);
const load = (file) => import(pathToFileURL(path.join(dir, file)).href);
const gn = await load("codenodes_gn.js"), game = await load("codenodes_game.js");
const listed = JSON.parse(fs.readFileSync(path.join(dir, "cases.json")));
const worst = (a, b) => { let w = 0; for (let i = 0; i < a.length; i++) { const d = Math.abs(a[i] - b[i]); if (!(d <= w)) w = d; } return w; };
const same = (a, b) => a.length === b.length && a.every((v, i) => v === b[i]);
const cases = [], built = {};

for (const c of listed) {
  const notes = [];
  let ok = true;
  try {
    if (!c.frozen && !c.live) throw new Error(`exported frozen: ${c.reason}`);
    const mod = await load(c.name + ".js"), ref = JSON.parse(fs.readFileSync(path.join(dir, c.name + ".json")));
    if (!!mod.live !== !c.frozen) { ok = false; notes.push(`live is ${mod.live}`); }
    let g = mod.build({});
    if (g.instances) g = gn.realizeInstances(g);
    built[c.name] = { mod, g };
    for (const kind of ["mesh", "points"]) {
      const r = ref[kind], m = g[kind];
      if (!r && !m) continue;
      if (!r || !m) { ok = false; notes.push(`${kind} ${r ? "is missing" : "should not be there"}`); continue; }
      if (r.positions.length !== m.positions.length) { ok = false; notes.push(`${m.positions.length / 3} ${kind} points, Blender has ${r.positions.length / 3}`); continue; }
      const w = worst(m.positions, r.positions);
      if (!(w < 2e-4)) ok = false;
      notes.push(`${r.positions.length / 3} ${kind === "mesh" ? "vertices" : "points"} within ${w.toExponential(1)} m`);
      // a frozen export is triangles of the same surface, not the same faces
      if (kind === "mesh" && !c.frozen) {
        const faces = same(Array.from(m.cornerVerts), r.cornerVerts) && same(Array.from(m.faceOffsets), r.faceOffsets);
        if (!faces) ok = false;
        notes.push(faces ? `${m.nFaces} faces the same` : "the faces differ");
      }
    }
  } catch (e) { ok = false; notes.push(String(e.message || e).split("\n")[0]); }
  cases.push({ name: c.name, ok, note: notes.join(", ") });
}

// ---- the game side ---------------------------------------------------------------------------
const gameChecks = [];
const say = (name, ok, note) => gameChecks.push({ name, ok: !!ok, note });
try {
  const terrain = built.terrain.g, scatter = built.scatter.g;
  const kinds = (c) => c.shapes.map((s) => s.type).join(",");
  const box = game.colliders(terrain, { level: "box" });
  say("collider: box", box.shapes.length === 1 && box.shapes[0].type === "box" && Math.abs(box.shapes[0].halfExtents[0] - 30) < 0.01 && box.shapes[0].halfExtents[1] < 12,
      `one box, half extents ${box.shapes[0].halfExtents.map((v) => v.toFixed(1))} (Y up)`);
  const field = game.colliders(terrain, { level: "auto" }), f = field.shapes[0];
  const P = terrain.mesh.positions;
  let off = 0;
  for (let i = 0; i < 400; i++) {
    // a vertex of the terrain, looked up in the heightfield (Blender x, y, z -> x, z, -y)
    const v = (i * 37) % (P.length / 3), x = P[3 * v], z = -P[3 * v + 1];
    const c = (x - f.origin[0]) / f.cellSize[0], r = (z - f.origin[1]) / f.cellSize[1];
    const c0 = Math.min(f.columns - 2, Math.max(0, Math.floor(c))), r0 = Math.min(f.rows - 2, Math.max(0, Math.floor(r))), u = c - c0, w = r - r0;
    const h = (a, b) => f.heights[a * f.columns + b];
    const height = h(r0, c0) * (1 - u) * (1 - w) + h(r0, c0 + 1) * u * (1 - w) + h(r0 + 1, c0) * (1 - u) * w + h(r0 + 1, c0 + 1) * u * w;
    off = Math.max(off, Math.abs(height - P[3 * v + 2]));
  }
  say("collider: auto", field.level === "heightfield" && f.rows * f.columns === f.heights.length && off < 1.2,
      `ground gets a ${f.rows} x ${f.columns} heightfield, within ${off.toFixed(2)} m of the surface where sampled`);
  const hulls = game.colliders(scatter, { level: "hulls" });
  say("collider: hulls", hulls.shapes.length > 10 && hulls.shapes.every((s) => s.type === "hull" ? s.points.length / 3 <= 32 && s.indices.length % 3 === 0 : s.type === "box"),
      `${hulls.shapes.length} pieces of the scatter each get a hull of at most 32 corners`);
  const cut = game.colliders(terrain, { level: "mesh", ratio: 0.1 }), exact = game.colliders(terrain, { level: "exact" });
  say("collider: mesh", cut.shapes[0].type === "trimesh" && cut.shapes[0].indices.length < exact.shapes[0].indices.length * 0.12 && exact.shapes[0].indices.length / 3 === terrain.mesh.cornerTris().count,
      `a tenth of the triangles (${cut.shapes[0].indices.length / 3} of ${exact.shapes[0].indices.length / 3}), or all of them (${kinds(exact)})`);
  let refused = "";
  try { game.colliders(terrain, { level: "sphere" }); } catch (e) { refused = e.message; }
  say("collider: unknown level", refused.includes("hulls"), "an unknown level is refused, with the list of real ones");

  // instances keep one shape for every copy
  const cone = gn.meshCone(0, 1, 2, 12, 1, 1, "NGON", true), spots = gn.meshGrid(20, 20, 5, 5);
  const forest = gn.instanceOnPoints(spots, cone, () => ({}));
  const perCopy = game.colliders(forest, { level: "hull" }), merged = game.colliders(forest, { level: "hulls", perInstance: false });
  say("collider: instances", perCopy.shapes.length === 1 && perCopy.shapes[0].placements.length === 25 && merged.shapes.length === 25 &&
      Math.abs(perCopy.shapes[0].placements[24].position[0] - 10) < 1e-5 && Math.abs(perCopy.shapes[0].placements[24].position[2] + 10) < 1e-5,
      "25 instanced cones share one hull with 25 placements; made real, they are 25 hulls");
  say("instance groups", gn.instanceGroups(forest).length === 1 && gn.instanceGroups(forest)[0].transforms.length === 25 * 16, "and one group of 25 transforms to draw them instanced");

  const levels = game.lods(terrain);
  say("levels of detail", levels.length === 4 && levels.every((l, i) => i === 0 || (l.triangles < levels[i - 1].triangles && l.distance > levels[i - 1].distance)) &&
      Math.abs(levels[3].triangles / levels[0].triangles - 0.1) < 0.02 && levels[3].error < 1.5,
      `${levels.map((l) => l.triangles).join(" > ")} triangles, the last within ${levels[3].error.toFixed(2)} m`);
  const tris = levels[0], m = game.meshlets(tris);
  let total = 0, big = 0;
  for (let i = 0; i < m.count; i++) { total += m.meshlets[4 * i + 3]; big = Math.max(big, m.meshlets[4 * i + 2]); }
  const seen = new Uint8Array(m.count), above = game.visibleMeshlets(m, { position: [0, 80, 0] }, seen), below = game.visibleMeshlets(m, { position: [0, -80, 0] }, seen);
  say("meshlets", total === tris.indices.length / 3 && big <= 64 && m.indices.length === tris.indices.length && above === m.count && below < m.count / 2,
      `${m.count} meshlets hold every triangle, none over 64 vertices; from below, ${m.count - below} of them are skipped as facing away`);
  // an object the tree reads can be replaced by another geometry when building
  const swap = built.scatter.mod, row = swap.inputs.find((i) => i.name === "Surface Object");
  const flat = gn.meshGrid(60, 60, 30, 30), onFlat = gn.realizeInstances(swap.build({ "Surface Object": flat }));
  let high = 0;
  for (let i = 2; i < onFlat.mesh.positions.length; i += 3) high = Math.max(high, Math.abs(onFlat.mesh.positions[i]));
  say("replacing an object", row && row.takes === "GEOMETRY" && onFlat.mesh.nVerts > 0 && high < 2.5 && onFlat.mesh.nVerts !== scatter.mesh.nVerts,
      `the scatter read the terrain as an object; handed a flat grid instead, everything sits within ${high.toFixed(2)} m of z = 0`);
  const asset = game.gameAsset(scatter, { meshlets: true, colliders: "boxes" });
  say("gameAsset", asset.triangles.indices.length > 0 && asset.lods.length === 4 && asset.colliders.shapes.length > 10 && asset.meshlets.count > 0, "triangles, levels, shapes and meshlets in one call");
} catch (e) { say("game", false, String(e.stack || e).split("\n").slice(0, 3).join(" | ")); }

console.log(JSON.stringify({ cases, game: gameChecks }));
