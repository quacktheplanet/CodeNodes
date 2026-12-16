# Nodes to Code

Nodes to Code writes a Geometry Nodes tree as a JavaScript module. The module builds the same
geometry in a browser or a game as the tree builds in Blender, at any slider value, with no
Blender and nothing baked. It works on ordinary Blender nodes, and on CodeNodes' GPU deform code
nodes inside them (their GLSL travels with the module; see [Code nodes](#code-nodes)).

![Four pages written by Nodes to Code](nodes_to_code.jpg)

*Top: a terrain tree running as a vertex shader, and its levels of detail with a heightfield
collider. Bottom: the same terrain as meshlets with a cut-down collision mesh, and a scatter
tree growing instanced trees on it, each with a convex hull.*

One export gives you three things:

| | What it is | Use it for |
|---|---|---|
| **Geometry** | `build(params)`: the tree in JavaScript. The result matches Blender vertex for vertex. | anything you need the real mesh for |
| **GPU form** | the last part of the tree as a vertex shader, with the sliders as uniforms | moving a slider without rebuilding anything |
| **Game data** | collision shapes at several levels, levels of detail, meshlets | physics and drawing big things cheaply |

> **Status: experimental.** About 60 node types are covered, enough for the library's terrain and
> scatter. Trees that use anything else are still exported, [frozen](#trees-it-cant-write-yet).
> See [which nodes](#which-nodes-it-can-write).

## Export a tree

Any of these writes the module, the runtime it imports and a page to try it in:

- **In Blender:** select an object with a Geometry Nodes modifier, then **Export Nodes to Code**
  in the CodeNodes sidebar panel, or **File › Export › Geometry Nodes to Code (.js)**.
- **From Python or an assistant:**

  ```python
  from codenodes import agent
  agent.nodes_to_code("web/terrain.js", object="Terrain")
  # {'ok': True, 'live': True, 'gpu': {'available': True, 'rebuilds': ['Resolution', 'Size'], ...},
  #  'inputs': ['Size', 'Resolution', ...], 'bytes': 19908, 'page': 'web/index.html', ...}
  ```

  `group="CN Terrain"` exports a node group by name instead of an object's modifier. The MCP tool
  has the same name and arguments.
- **The example:** `blender -b --python examples/nodes_to_code_demo.py -- out` writes a terrain
  and a forest that grows on it.

The folder holds:

| File | What it is |
|---|---|
| `terrain.js` | your tree: `build`, `gpu`, `inputs`, `materials`, `live`, `name` |
| `codenodes_gn.js` | the runtime: Blender's nodes in JavaScript (about 100 KB before compression) |
| `codenodes_game.js` | collision shapes, levels of detail and meshlets from any geometry |
| `codenodes_three.js` | three.js helpers |
| `codenodes_rapier.js` | puts the collision shapes into a [Rapier](https://rapier.rs) world |
| `index.html` | a page with a slider for each input; serve the folder (`python -m http.server`) |

Nothing here depends on three.js or Rapier except the two helper files, and those take the
library as an argument, so they use whichever build your game already loads.

## In three.js

```js
import * as THREE from "three";
import * as cn from "./codenodes_three.js";
import terrain from "./terrain.js";

scene.add(cn.mesh(THREE, terrain, { Height: 6, Seed: 12 }));
```

`params` are the tree's inputs by name; anything left out keeps the value it had in Blender.
`terrain.inputs` lists them with their types, defaults and limits. `mesh.userData.rebuild(params)`
builds again in place.

Blender is Z up and three.js is Y up, so the helpers and the game functions turn everything to
Y up: three.js x, y, z are Blender's x, z and −y. Pass `yUp: false` to keep Blender's axes.

The geometry is in the object's own space. Where the object stood in Blender (its location,
rotation and scale) is in the module as `matrix`, and `cn.place(THREE, thing, terrain)` puts a
three.js object there.

**One tree can feed another.** A geometry input takes what another module built:

```js
import forest from "./forest.js";
const ground = terrain.build({ Height: 6 });
scene.add(cn.instanced(THREE, forest, { Geometry: ground, Density: 0.05 }));
```

`cn.instanced` draws instances as `THREE.InstancedMesh`: one draw for every copy of a thing.
`cn.mesh` merges them into one mesh instead.

Materials arrive as colour, roughness and metalness read from the Blender material. Pass
`{ materials: { Grass: myMaterial } }` in the options to use your own.

## The tree as a shader

When a tree ends in nodes that only move vertices (Set Position and the field maths behind it),
that part is also written as GLSL:

```js
const land = cn.gpuMesh(THREE, terrain);
scene.add(land);
land.update({ Height: 6, "Canyon Depth": 9 });   // uniforms: nothing is rebuilt
```

The mesh the shader starts from is built once in JavaScript. `terrain.gpu.rebuilds` names the
inputs that change that mesh (Size and Resolution, for the terrain); `update` rebuilds only when
one of those changes. `cn.patchMaterial(material, terrain.gpu, uniforms)` adds the same vertex
code to a material of your own.

The shader's positions match Blender's to within 0.00001 m on the library terrain. Normals come
from screen-space derivatives, so GPU meshes are flat shaded. The mesh's bounds are the base
mesh's, turned Y up and grown by `{ boundsMargin }` (metres; a quarter of its size by default),
since the shader moves the vertices afterwards: measure what it draws with `cn.evaluateOnGpu`. The GPU form has fewer nodes than
the JavaScript one (see the list below); a tree it can't cover simply has `gpu: null`.

Collision still needs real numbers on the CPU. Use `build` for those: it is the same tree.

## Code nodes

A GPU deform code node (Add › Mesh › CodeNodes › GPU Mesh), with or without stages after it, is
written into the module as its own GLSL. Its sliders become the module's inputs, named
`"<node>.<slider>"` (`"Flag.amplitude"`, `"Bend.angle"`), and a slider wired from the tree's own
inputs follows that input instead.

- **`build(params, options)`** runs the code on the graphics card, as Blender does: each vertex
  of the mesh wired into the node goes through `deform()` (WebGL2 transform feedback) and comes
  back, with the code's `color` and `value` as point attributes (`mesh.attrs` is a `Map`:
  `g.mesh.attrs.get("color").data`). Everything else in the tree
  stays JavaScript. A browser has WebGL2 already; elsewhere pass a context as
  `build(params, { gl })`. `options.time` and `options.frame` set the clock the code sees: by
  default it is the time Blender was on when you exported (`module.CLOCK`).
- **The GPU form** puts the code into the vertex shader itself, ahead of any Set Position after
  it. `gpuMesh(...).setTime(seconds)` moves the clock each frame, and `{ colors: true }` in its
  options multiplies the material by the code's colour. The exported page does both.

Positions match Blender's to within 0.0007 m on the Wave and Wave + Bend templates, colour and
value to 0.0004. The GPU form gives the same numbers as `build`. The export's `code` lists every
code node it carries, each stage of a chain included.

Not yet: GPU Surfaces (distance functions), GPU Particles and volumes export frozen, with a
reason that points to `web_live`, which puts them on a page that runs them live. A Code Shape
inside a tree is carried as the mesh it made; `web_shape` makes a page that rebuilds it.

## Collision shapes

Games rarely want the drawn triangles as their colliders. `colliders` wraps a geometry at the
level you choose:

```js
import { colliders } from "./codenodes_game.js";
const result = colliders(terrain.build({}), { level: "heightfield" });   // { level, bounds, shapes }
```

| Level | What you get | Cost |
|---|---|---|
| `box` | one box around each thing | cheapest |
| `boxes` | a box around each separate piece | |
| `hull` | one convex hull around each thing, 32 corners at most | |
| `hulls` | a convex hull around each separate piece | |
| `mesh` | the triangles, cut down to 15% of them | |
| `exact` | every triangle | dearest; fine for static scenery |
| `heightfield` | a grid of heights: the usual choice for terrain | cheap and accurate for ground |
| `auto` (default) | a heightfield for ground-like sheets, `hulls` for the rest | |

"Each thing" is the geometry's own mesh plus whatever it instances. Two hundred instanced trees
give one hull with two hundred placements, not two hundred hulls.

The answer is plain data, so any physics engine can take it:

```js
{ level, bounds, shapes: [
    { type: "box", center, halfExtents, quaternion, placements },
    { type: "hull", points, indices, placements },
    { type: "trimesh", positions, indices, placements },
    { type: "heightfield", rows, columns, heights, origin, cellSize, placements } ] }
// placements: [{ position, quaternion, scale }]; quaternions are [x, y, z, w]
```

Options: `ratio` and `minTriangles` for `mesh`, `maxHullVertices`, `cellSize` (or `rows` and
`columns`) for `heightfield`, `perInstance: false` to wrap instances as one merged mesh.

A heightfield is in three.js's axes, like everything the helpers hand over: height
`heights[row * columns + column]` at `x = origin[0] + column * cellSize[0]` and
`z = origin[1] + row * cellSize[1]`, where three.js z is minus Blender's y. By default it samples
about 64 cells along the longer side (0.94 m on a 60 m terrain, within a few centimetres of
Blender); pass `cellSize` in metres for a finer one.

For Rapier there is a ready-made adapter:

```js
import RAPIER from "@dimforge/rapier3d-compat";
import { addColliders } from "./codenodes_rapier.js";

await RAPIER.init();
const world = new RAPIER.World({ x: 0, y: -9.81, z: 0 });
addColliders(RAPIER, world, colliders(terrain.build({})));                        // fixed scenery
addColliders(RAPIER, world, colliders(crate.build({}), { level: "box" }), { body });  // on a body
```

`addColliders` takes the whole answer of `colliders`, not its `shapes`. To look at what the
physics will see: `scene.add(cn.colliderHelper(THREE, result))`.

## Levels of detail

```js
scene.add(cn.lod(THREE, terrain));            // a THREE.LOD, switched by distance
```

`lods(geometry, { ratios: [1, 0.5, 0.25, 0.1] })` in `codenodes_game.js` gives the same levels as
plain arrays, each with a triangle count, the distance it strayed from the original (`error`) and
a suggested switching distance. Open edges stay where they are, so neighbouring tiles still meet.
On the 28,000-triangle demo terrain all four levels take about a third of a second to make.

## Meshlets

Meshlets are optional. They cut a mesh into clusters of up to 64 vertices and 124 triangles, each
with a bounding sphere and a cone of the directions it faces, so clusters that are off screen or
turned away are not drawn.

```js
const big = cn.meshletMesh(THREE, terrain);
scene.add(big);
// each frame, before rendering:
big.userData.cull(camera);                    // big.userData.stats: how many were drawn
```

`meshlets(triangles)` gives the raw data in [meshoptimizer](https://github.com/zeux/meshoptimizer)'s
layout (`meshlets`, `meshletVertices`, `meshletTriangles`, `bounds`), which most meshlet renderers
read, plus `indices` and `ranges` for drawing with an ordinary index buffer.

They are off by default for two reasons. Culling runs on the CPU each time the camera moves, and
on small meshes it costs more than it saves. And this is one flat layer of clusters: it is not a
cluster hierarchy that swaps detail piece by piece, as Nanite-style renderers do. Use `cn.lod`
for detail by distance.

`gameAsset(geometry, { colliders: "auto", lods: [1, 0.5, 0.25], meshlets: true })` gives triangles,
levels, shapes and meshlets in one call.

## Which nodes it can write

In JavaScript (`build`):

- **Fields and maths:** Math, Vector Math, Boolean Math, Compare, Clamp, Map Range, Mix, Switch,
  Index Switch, Combine XYZ, Separate XYZ, Random Value, Noise Texture, White Noise, Value,
  Vector, Integer, Boolean
- **Rotation:** Euler to Rotation, Rotation to Euler, Axis Angle to Rotation, Rotate Rotation,
  Invert Rotation, Rotate Vector, Align Rotation to Vector
- **Reading:** Position, Normal, Index, ID, Named Attribute, Domain Size, Bounding Box
- **Mesh primitives:** Grid, Cube, Cone, Cylinder, UV Sphere, Circle, Line, Points
- **Geometry:** Set Position, Transform, Join Geometry, Delete Geometry, Separate Geometry, Flip
  Faces, Mesh to Points, Points to Vertices, Set Material, Set Shade Smooth, Capture Attribute,
  Store Named Attribute
- **Scattering and instances:** Distribute Points on Faces (Random and Poisson Disk), Instance on
  Points, Realize Instances, Translate, Rotate and Scale Instances, Object Info, Collection Info
- **Queries:** Raycast, Geometry Proximity (faces and points), Sample Nearest, Sample Index
- Node groups, to any depth

As a shader (`gpu`): Set Position, Set Material, Set Shade Smooth and Capture Attribute at the
end of the tree, fed by the field and maths nodes above. Noise is fractal (fBM) only, and the
rotation nodes are not there yet.

These are ports of Blender's own code, down to the random number generators, so a scatter puts
every point where Blender puts it. Each node is compared with Blender in
`tests/test_nodes_to_code.py`.

Objects and collections a tree reads are written into the module as meshes, as they stood at
export. They don't follow their own sliders, and the export's answer lists them under `objects`
and `notes`. An object that comes in through one of the tree's inputs can be replaced when
building: `forest.build({ "Surface Object": terrain.build({ Height: 6 }) })`. Their materials
come along too. A collection keeps Blender's shape: a collection inside it (a tree's trunk and
crown, say) is one instance, an empty that instances a collection is one too, and Separate
Children, Reset Children and the Original / Relative switch work as in Blender.

`tocode.coverage(tree)` (in `codenodes.gn.tocode`) lists a tree's node types and which of them
can't be written, without exporting anything.

## Trees it can't write yet

A tree that uses any other node is exported **frozen**: the same module, around the mesh Blender
built. It loads and draws the same way, and collision shapes, levels of detail and meshlets all
work on it, but its inputs do nothing. The report says so:

```python
{'ok': True, 'live': False, 'reason': "Curve Primitive Line isn't supported yet (node 'CurvePrimitiveLine')",
 'missing': [{'type': 'GeometryNodeCurveToMesh', 'name': 'Curve To Mesh', 'count': 1}, ...]}
```

The main gaps:

- **Curves:** Curve to Mesh, the curve primitives, Resample, Fillet, Sample Curve. Eight of the
  library's ten capabilities use these (walls, paths, rooms, roofs, stairs, water), so today only
  **terrain** and **scatter** export live.
- Mesh Boolean, Extrude Mesh, Subdivision Surface, Duplicate Elements, Merge by Distance, Blur
  Attribute
- UV maps from the primitives; faces with more than four corners are split as a fan, where
  Blender clips ears, so the triangles of a concave n-gon can differ
- Volumes, simulation and repeat zones
- GPU Surfaces and GPU Particles code nodes (see [Code nodes](#code-nodes))

## Licence

The runtime files are ports of Blender's code and carry the add-on's licence, GPL-3.0-or-later.
A game that ships them is distributing GPL code, and every exported module imports them, frozen
ones included. What `build` answers is only data. If the GPL doesn't suit your game, run the
module in a build step of your own and ship the arrays it gives (as glTF, say) along with the
collision shapes, without the runtime. This is a plain reading of the licence, not legal advice.
