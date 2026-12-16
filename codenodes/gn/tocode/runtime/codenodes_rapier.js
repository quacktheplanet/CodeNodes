// CodeNodes: collision shapes into a Rapier world (https://rapier.rs). Nothing is imported:
// hand RAPIER in, so this works with whichever build your game already loads.
//
//   import RAPIER from "@dimforge/rapier3d-compat";
//   import { colliders } from "./codenodes_game.js";
//   import { addColliders } from "./codenodes_rapier.js";
//   import terrain from "./terrain.js";
//
//   await RAPIER.init();
//   const world = new RAPIER.World({ x: 0, y: -9.81, z: 0 });
//   addColliders(RAPIER, world, colliders(terrain.build({})));            // static ground
//   addColliders(RAPIER, world, colliders(crate.build({}), { level: 'box' }), { body });
//
// The shapes must be Y up, which is what colliders() gives unless you ask for yUp: false.
// Checked with Rapier 0.21 (see tests/nodes_to_code_rapier.mjs).

const turn = (q, v) => {                                  // v turned by the quaternion [x, y, z, w]
  const [x, y, z, w] = q, [a, b, c] = v;
  const tx = 2 * (y * c - z * b), ty = 2 * (z * a - x * c), tz = 2 * (x * b - y * a);
  return [a + w * tx + (y * tz - z * ty), b + w * ty + (z * tx - x * tz), c + w * tz + (x * ty - y * tx)];
};
const times = (a, b) => [
  a[3] * b[0] + a[0] * b[3] + a[1] * b[2] - a[2] * b[1],
  a[3] * b[1] - a[0] * b[2] + a[1] * b[3] + a[2] * b[0],
  a[3] * b[2] + a[0] * b[1] - a[1] * b[0] + a[2] * b[3],
  a[3] * b[3] - a[0] * b[0] - a[1] * b[1] - a[2] * b[2]];

const scaled = (points, s) => {
  if (s[0] === 1 && s[1] === 1 && s[2] === 1) return points;
  const out = new Float32Array(points.length);
  for (let i = 0; i < points.length; i += 3) { out[i] = points[i] * s[0]; out[i + 1] = points[i + 1] * s[1]; out[i + 2] = points[i + 2] * s[2]; }
  return out;
};

// One Rapier collider description for one copy of a shape, or null if Rapier can't make it.
export function colliderDesc(RAPIER, shape, placement) {
  const D = RAPIER.ColliderDesc, s = placement.scale, q = placement.quaternion, p = placement.position;
  let desc = null, at = p, rotation = q;
  if (shape.type === 'box') {
    const h = shape.halfExtents;
    desc = D.cuboid(Math.max(1e-4, h[0] * Math.abs(s[0])), Math.max(1e-4, h[1] * Math.abs(s[1])), Math.max(1e-4, h[2] * Math.abs(s[2])));
    const c = turn(q, [shape.center[0] * s[0], shape.center[1] * s[1], shape.center[2] * s[2]]);
    at = [p[0] + c[0], p[1] + c[1], p[2] + c[2]];
    rotation = times(q, shape.quaternion);
  } else if (shape.type === 'hull') {
    desc = D.convexHull(scaled(shape.points, s)) || D.trimesh(scaled(shape.points, s), new Uint32Array(shape.indices));
  } else if (shape.type === 'trimesh') {
    desc = D.trimesh(scaled(shape.positions, s), new Uint32Array(shape.indices));
  } else if (shape.type === 'heightfield') {
    // Rapier wants (rows + 1) x (columns + 1) heights, column by column, on a field centred
    // on its own origin: rows run along Z and columns along X.
    const R = shape.rows, C = shape.columns, heights = new Float32Array(R * C);
    for (let r = 0; r < R; r++) for (let c = 0; c < C; c++) heights[c * R + r] = shape.heights[r * C + c];
    const sizeX = (C - 1) * shape.cellSize[0], sizeZ = (R - 1) * shape.cellSize[1];
    desc = D.heightfield(R - 1, C - 1, heights, { x: sizeX, y: 1, z: sizeZ });
    at = [p[0] + shape.origin[0] + sizeX / 2, p[1], p[2] + shape.origin[1] + sizeZ / 2];
  }
  if (!desc) return null;
  desc.setTranslation(at[0], at[1], at[2]);
  desc.setRotation({ x: rotation[0], y: rotation[1], z: rotation[2], w: rotation[3] });
  return desc;
}

// Put every copy of every shape in the world. options:
//   body         a rigid body to hang them on (left out: fixed colliders, for scenery)
//   friction, restitution, sensor, groups
//   each(desc, shape, placement)   last word on every collider before it is made
// Answers the Rapier colliders it made.
export function addColliders(RAPIER, world, result, options = {}) {
  const made = [];
  for (const shape of result.shapes) for (const placement of shape.placements) {
    const desc = colliderDesc(RAPIER, shape, placement);
    if (!desc) continue;
    if (options.friction !== undefined) desc.setFriction(options.friction);
    if (options.restitution !== undefined) desc.setRestitution(options.restitution);
    if (options.sensor) desc.setSensor(true);
    if (options.groups !== undefined) desc.setCollisionGroups(options.groups);
    if (options.each) options.each(desc, shape, placement);
    made.push(options.body ? world.createCollider(desc, options.body) : world.createCollider(desc));
  }
  return made;
}
