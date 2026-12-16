# Nodes to Code, for an assistant

`nodes_to_code` writes a Geometry Nodes tree as a JavaScript module that rebuilds the same
geometry in a browser or game, with no Blender. Status: experimental.

## Export

```
nodes_to_code(path="web/terrain.js", object="Terrain")      # an object's modifier, with its values
nodes_to_code(path="web/scatter.js", group="CN Scatter")    # or a node group by name
```

Other arguments: `modifier` (when the object has several), `gpu=False` (skip the shader form),
`page=False` or `page="forest.html"` (the page to try it in), `title`.

Read the answer before telling the user anything:

| Field | Meaning |
|---|---|
| `live: true` | the whole tree is code: every input works in the browser |
| `live: false` | **frozen**: the module holds the mesh Blender built, and its inputs do nothing. `reason` names the node that stopped it and `missing` lists every node type that can't be written yet |
| `gpu.available` | the end of the tree is also a vertex shader. `gpu.rebuilds` are the inputs that still rebuild the mesh; `gpu.uses` are plain uniforms |
| `inputs` | the names `build(params)` takes |
| `objects`, `notes` | other objects and collections the tree reads. They are **copied into the module as they stood at export** and do not follow their own sliders. `replaceable: true` means `build({ "<input>": geometry })` puts another geometry in that object's place |
| `materials` | the materials the module knows (name, colour, roughness, metalness) |
| `page`, `serve` | the page it wrote and how to open it (serve the folder: `python -m http.server`) |

Say plainly when an export is frozen. Don't describe it as live.

**Two trees that depend on each other.** A scatter that reads the terrain through its `Surface
Object` input is live, but the terrain inside it is a copy. To have the trees follow a terrain
the game changes, export both and hand one to the other:

```js
const ground = terrain.build({ Height: 6 });
const trees = forest.build({ "Surface Object": ground });     // an object input that takes a geometry
// or, when the scatter is a second modifier on the terrain object (export each with modifier=...):
const trees2 = forest.build({ Geometry: ground });
```

Always test an export with a changed input, not only the defaults.

**What exports live today:** the `terrain` and `scatter` capabilities, and trees made of the
field and maths nodes, mesh primitives (Grid, Cube, Cone, Cylinder, UV Sphere, Circle, Line),
Set Position, Transform, Join, Delete and Separate Geometry, Distribute Points on Faces, Instance
on Points, Realize Instances, Raycast, Geometry Proximity, Sample Nearest and Sample Index, Object
and Collection Info, node groups of those, and GPU deform code nodes (GPU Mesh, with their
stages): their GLSL goes into the module and their sliders become inputs named
`"<node>.<slider>"`.

**What exports frozen:** anything with curve nodes (so the wall, wall_network, rooms, roof,
stairs, water, path_bridge and along_curve capabilities), Mesh Boolean, Extrude Mesh, Subdivision
Surface, Duplicate Elements, Merge by Distance, Blur Attribute, volumes, and simulation or repeat
zones, and GPU Surface or GPU Particles code nodes (use `web_live` for those). A Code Shape in a
tree is carried as the mesh it made (`web_shape` rebuilds it live).

A module with a code node runs it on the graphics card: `build()` needs WebGL2, which any
browser has (in Node.js pass one as `build(params, { gl })`, or check it in a browser). The
answer's `code` lists such nodes, every stage of a chain included (`["Flag", "Gust"]`). Its clock
is Blender's time at export: `build(params, { time })` moves it, and on the GPU form
`gpuMesh(...).setTime(seconds)` animates it. The colour and value a code node gives each vertex
are point attributes on the mesh: `g.mesh.attrs` is a `Map`, so read them with
`g.mesh.attrs.get("color").data` (`Object.keys` shows nothing).

When the user wants a live export, build from the nodes in the first list.

## What it writes

| File | What it gives |
|---|---|
| `<name>.js` | `build(params)`, `gpu`, `inputs`, `materials`, `matrix`, `live`, `name` (also the default export) |
| `codenodes_gn.js` | the runtime the module imports |
| `codenodes_game.js` | `colliders`, `lods`, `meshlets`, `visibleMeshlets`, `heightfield`, `gameAsset` |
| `codenodes_three.js` | `mesh`, `gpuMesh`, `lod`, `instanced`, `meshletMesh`, `colliders`, `colliderHelper`, `place` |
| `codenodes_rapier.js` | `addColliders(RAPIER, world, result, { body })`: `result` is all of what `colliders` answered |
| `index.html` | a three.js page with a slider for each input |

## Using it in the user's game

```js
import * as THREE from "three";
import * as cn from "./codenodes_three.js";
import terrain from "./terrain.js";
import forest from "./forest.js";

scene.add(cn.mesh(THREE, terrain, { Height: 6 }));              // exact geometry
const land = cn.gpuMesh(THREE, terrain); land.update({ Height: 6 });   // or the shader form
scene.add(cn.lod(THREE, terrain));                              // levels of detail
scene.add(cn.instanced(THREE, forest, { Geometry: terrain.build({ Height: 6 }) }));   // one tree feeding another
const result = cn.colliders(terrain, {}, { level: "heightfield" });    // { level, shapes, bounds }: plain data
addColliders(RAPIER, world, result);                            // codenodes_rapier.js: the whole result
const big = cn.meshletMesh(THREE, terrain);                     // optional; call big.userData.cull(camera) each frame
cn.place(THREE, land, terrain);                                 // where the object stood in Blender
```

- `params` are input names as they read in Blender (`"Canyon Depth"`). Anything left out keeps
  the value it had at export.
- `build()` answers Blender's own geometry, **Z up** (`g.mesh.positions`, `g.instances`). The
  three.js helpers and everything in `codenodes_game.js` turn it to **Y up** as they hand it
  over, so three.js x = Blender x, y = Blender z and **z = −Blender y**; `{ yUp: false }`
  keeps Z up.
- The geometry is in the object's own space: the object's location, rotation and scale in
  Blender are not applied. The module carries them as `matrix` (Blender's, column by column),
  and `cn.place(THREE, thing, module)` puts a three.js object there.
- `cn.gpuMesh`'s bounds are the base mesh's, turned Y up and grown by `boundsMargin` (metres,
  default a quarter of its size), because the shader moves the vertices after. Measure what it
  draws with `cn.evaluateOnGpu`, not with its bounding box.
- Materials: `cn.mesh(THREE, forest, {}, { materials: { Leaves: myMaterial } })` uses your own
  three.js material for a name (the last argument of `mesh`, `instanced`, `lod`, `meshletMesh`).
- `colliders` has two forms. In `codenodes_three.js` it takes a module:
  `cn.colliders(module, params, options)`. In `codenodes_game.js` it takes what `build` answered:
  `colliders(geometry, options)`. Both answer `{ level, shapes, bounds }`; each shape has
  `placements`. Hand the whole answer to `addColliders`.
- A heightfield is the shape `result.shapes[0]`: `heights[row * columns + column]`, with (Y up)
  `x = origin[0] + column * cellSize[0]` and `z = origin[1] + row * cellSize[1]` (z = −Blender y).
  It samples the ground on a grid of about 64 cells along the longer side, so it can miss sharp
  detail by a few centimetres; `{ cellSize: 0.5 }` (metres) or `{ rows, columns }` makes it finer.
- Collider levels: `box`, `boxes`, `hull`, `hulls`, `mesh`, `exact`, `heightfield`, `auto`.
  Use `heightfield` for ground, `hulls` or `box` for props, `exact` only for static scenery.
  Instances share one shape with a `placements` list.
- Use `build` for anything that needs numbers on the CPU (physics, placement). The shader form
  only draws.

## Checking it

There is no tool here that opens a browser. Check an export with what you have:

- Node: `node -e "import('./web/terrain.js').then(m => { const g = m.build({}); console.log(m.live, g.mesh && g.mesh.nVerts, g.instances && g.instances.count) })"`
  and compare the counts with `nodes_check` in Blender. Then build again with a changed input
  and check the result changed the way it should.
- A browser tool of your own, if you have one: serve the folder and open the page.
  `window.codenodes` on the page holds what it drew.
- Otherwise tell the user how to serve the folder and what they should see.

## Licence

The runtime files are GPL-3.0-or-later, like the add-on. Mention it when the user plans to ship
them in a game. The geometry `build` answers is only data.
