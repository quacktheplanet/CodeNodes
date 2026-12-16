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
| `page`, `serve` | the page it wrote and how to open it (serve the folder: `python -m http.server`) |

Say plainly when an export is frozen. Don't describe it as live.

**What exports live today:** the `terrain` and `scatter` capabilities, and trees made of the
field and maths nodes, mesh primitives (Grid, Cube, Cone, Cylinder, UV Sphere, Circle, Line),
Set Position, Transform, Join, Delete and Separate Geometry, Distribute Points on Faces, Instance
on Points, Realize Instances, Raycast, Geometry Proximity, Sample Nearest and Sample Index, Object
and Collection Info, and node groups of those.

**What exports frozen:** anything with curve nodes (so the wall, wall_network, rooms, roof,
stairs, water, path_bridge and along_curve capabilities), Mesh Boolean, Extrude Mesh, Subdivision
Surface, Duplicate Elements, Merge by Distance, Blur Attribute, volumes, and simulation or repeat
zones. Code nodes and Code Shapes are not Geometry Nodes trees in this sense: export those with
the live web page button or `web_shape`.

When the user wants a live export, build from the nodes in the first list.

## What it writes

| File | What it gives |
|---|---|
| `<name>.js` | `build(params)`, `gpu`, `inputs`, `materials`, `live`, `name` (also the default export) |
| `codenodes_gn.js` | the runtime the module imports |
| `codenodes_game.js` | `colliders`, `lods`, `meshlets`, `visibleMeshlets`, `heightfield`, `gameAsset` |
| `codenodes_three.js` | `mesh`, `gpuMesh`, `lod`, `instanced`, `meshletMesh`, `colliders`, `colliderHelper` |
| `codenodes_rapier.js` | `addColliders(RAPIER, world, shapes, { body })` |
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
const shapes = cn.colliders(terrain, {}, { level: "heightfield" });    // plain data for any physics engine
const big = cn.meshletMesh(THREE, terrain);                     // optional; call big.userData.cull(camera) each frame
```

- `params` are input names as they read in Blender (`"Canyon Depth"`). Anything left out keeps
  the value it had at export.
- Output is Y up (three.js). `{ yUp: false }` keeps Blender's Z up.
- Collider levels: `box`, `boxes`, `hull`, `hulls`, `mesh`, `exact`, `heightfield`, `auto`.
  Use `heightfield` for ground, `hulls` or `box` for props, `exact` only for static scenery.
  Instances share one shape with a `placements` list.
- Use `build` for anything that needs numbers on the CPU (physics, placement). The shader form
  only draws.

## Checking it

There is no tool here that opens a browser. Check an export with what you have:

- Node: `node -e "import('./web/terrain.js').then(m => console.log(m.live, m.build({}).mesh.nVerts))"`
  and compare the count with `nodes_check` in Blender.
- A browser tool of your own, if you have one: serve the folder and open the page.
  `window.codenodes` on the page holds what it drew.
- Otherwise tell the user how to serve the folder and what they should see.

## Licence

The runtime files are GPL-3.0-or-later, like the add-on. Mention it when the user plans to ship
them in a game. The geometry `build` answers is only data.
