// Nodes to Code collision shapes in a real physics engine: rays cast through a Rapier world
// land where the geometry is, and a ball dropped on the terrain comes to rest on it.
//
//   blender --background --python examples/nodes_to_code_demo.py -- <folder>
//   npm install @dimforge/rapier3d-compat        (anywhere Node will find it from here)
//   node tests/nodes_to_code_rapier.mjs <folder>
//
// Without Rapier installed it says so and stops, with nothing failed.
import path from "node:path";
import { pathToFileURL } from "node:url";

const folder = path.resolve(process.argv[2] || ".");
const load = (name) => import(pathToFileURL(path.join(folder, name)).href);
let RAPIER;
try { RAPIER = (await import("@dimforge/rapier3d-compat")).default; } catch (e) {
  console.log("SKIPPED: @dimforge/rapier3d-compat is not installed"); process.exit(0);
}
await RAPIER.init();
const gn = await load("codenodes_gn.js"), game = await load("codenodes_game.js"), { addColliders } = await load("codenodes_rapier.js");
const terrain = (await load("terrain.js")).default.build({}), forest = (await load("forest.js")).default.build({});

let failed = 0;
const check = (name, ok, detail) => { console.log(`${ok ? "PASS" : "FAIL"}: ${name} (${detail})`); if (!ok) failed++; };
const down = (world, x, z) => { const hit = world.castRay(new RAPIER.Ray({ x, y: 200, z }, { x: 0, y: -1, z: 0 }), 500, true); return hit ? 200 - hit.timeOfImpact : null; };
const worldOf = (shapes) => { const world = new RAPIER.World({ x: 0, y: -9.81, z: 0 }); const made = addColliders(RAPIER, world, shapes); world.step(); return { world, made }; };

// rays down through the colliders against rays down through the geometry itself
function compare(geometry, shapes, count = 600) {
  const b = gn.bounds(gn.realizeInstances(geometry)), caster = gn.raycaster(gn.realizeInstances(geometry)), { world, made } = worldOf(shapes);
  let worst = 0, both = 0, onlyOne = 0;
  for (let i = 0; i < count; i++) {
    const x = b.min[0] + (b.max[0] - b.min[0]) * (0.02 + 0.96 * ((i * 0.6180339) % 1)), y = b.min[1] + (b.max[1] - b.min[1]) * (0.02 + 0.96 * ((i * 0.7548776) % 1));
    const hit = caster.cast([x, y, 200], [0, 0, -1], 500), want = hit.hit ? hit.position[2] : null, got = down(world, x, -y);
    if (want === null && got === null) continue;
    if (want === null || got === null) { onlyOne++; continue; }
    both++; worst = Math.max(worst, Math.abs(want - got));
  }
  return { worst, both, onlyOne, colliders: made.length };
}

const field = compare(terrain, game.colliders(terrain, { level: "heightfield", cellSize: 0.5 }));
check("terrain as a heightfield", field.colliders === 1 && field.onlyOne === 0 && field.worst < 0.1, `one collider, within ${field.worst.toFixed(3)} m at ${field.both} places`);
const exact = compare(terrain, game.colliders(terrain, { level: "exact" }));
check("terrain as every triangle", exact.onlyOne === 0 && exact.worst < 1e-3, `within ${exact.worst.toFixed(4)} m`);
const cut = compare(terrain, game.colliders(terrain, { level: "mesh" }));
check("terrain as a cut-down mesh", cut.onlyOne === 0 && cut.worst < 0.25, `within ${cut.worst.toFixed(3)} m`);
const box = compare(terrain, game.colliders(terrain, { level: "box" }));
check("terrain as a box", box.colliders === 1 && box.worst < 20 && box.worst > exact.worst, `one box, off by up to ${box.worst.toFixed(2)} m: cheap, and rough`);

const auto = game.colliders(terrain);
const { world } = worldOf(auto);
const body = world.createRigidBody(RAPIER.RigidBodyDesc.dynamic().setTranslation(3, 30, -5).setLinearDamping(2).setAngularDamping(2));
world.createCollider(RAPIER.ColliderDesc.ball(0.5), body);
for (let i = 0; i < 1500; i++) world.step();
const at = body.translation(), ground = down(world, at.x, at.z + 1e-4);
const hit = gn.raycaster(terrain).cast([at.x, -at.z, 200], [0, 0, -1], 500);
check("a ball dropped on the terrain", auto.level === "heightfield" && Math.abs(at.y - 0.5 - hit.position[2]) < 0.15, `rests ${(at.y - 0.5 - hit.position[2]).toFixed(3)} m off the ground it built`);

const hulls = game.colliders(forest, { level: "hulls" }), trees = compare(forest, hulls, 3000);
const copies = hulls.shapes.reduce((n, s) => n + s.placements.length, 0);
check("instances as hulls", copies > hulls.shapes.length && trees.colliders === copies && trees.onlyOne === 0 && trees.worst < 0.05,
      `${hulls.shapes.length} shapes placed ${copies} times, within ${trees.worst.toFixed(3)} m`);
const boxes = compare(forest, game.colliders(forest, { level: "box" }), 3000);
check("instances as boxes", boxes.colliders === copies && boxes.onlyOne === 0 && boxes.worst > trees.worst, `off by up to ${boxes.worst.toFixed(2)} m`);

console.log(failed ? `${failed} FAILED` : "ALL 7 CHECKS PASSED");
process.exit(failed ? 1 : 0);
