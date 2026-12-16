---
name: codenodes
description: Build geometry in the user's open Blender with the CodeNodes add-on — shapes, meshes and particles written as code, code nodes inside Geometry Nodes, ready-made Geometry Nodes capabilities (terrain, walls, rooms, roofs, stairs, scatter, water), renders to look at, and export for the web (pages with sliders, or a Geometry Nodes tree as JavaScript for three.js and browser games with collision shapes and levels of detail). Use when the user asks to model, generate or procedurally build something in Blender, to get Blender geometry or a node tree into a browser or game, or mentions CodeNodes.
---

# CodeNodes

CodeNodes is a Blender add-on that turns code into real geometry, live in the user's open
Blender. You drive it through the `codenodes` MCP tools. There is nothing for the user to
start: when Blender is open with the add-on enabled, the tools find it by themselves.

## First

1. Call `status`. If `connected` is false, ask the user to open Blender with the CodeNodes
   add-on enabled (installing it is in the README). Several open Blenders are listed with
   their ports; `use_blender(port)` switches between them.
2. Call `guide` once before writing code: it has the helper functions, the rules and a
   template for every kind (`mesh`, `shape`, `particles`, `volume`, `deform`, `stage`), and the
   names of the ready-made templates (`code_node(kind, template=...)`,
   `code_stage(object, template=...)`).

**Working in a sandbox or terminal, with nobody's Blender open?** You can start one yourself,
with no window, and use every tool. If the `codenodes` tools aren't connected
in your session, the same tools can be called from a shell. Both are in
[reference/sandbox.md](reference/sandbox.md).

## Pick the right tool

| The user wants | Use |
|---|---|
| a thing made from code that they can tweak in Geometry Nodes (the normal case) | `code_node` |
| a plain object driven by code, no nodes | `make` |
| terrain, walls, rooms, roofs, stairs, bridges, scatter, water | `nodes_library` → `nodes_use` |
| any other Geometry Nodes setup, or a change to one | `nodes_find` / `nodes_describe` → `nodes_write` or `nodes_edit` |
| a building from a floor-plan spec (experimental) | `plan_site` → `build_plan` → `place_equipment` → `verify` |
| a web page with sliders | `web_page`, `web_shape` |
| a Geometry Nodes tree as code for a browser or game (three.js), with collision shapes, levels of detail and meshlets (experimental) | `nodes_to_code` |

`code_node` makes what a person gets from Shift A › CodeNodes: an object whose Geometry
Nodes tree holds one code node (plus a To Geometry node after a GPU node, unless
`make_real=false`), with the code's sliders and the node's settings as inputs on that node. The result names the object, its tree
(`tree`) and the node group (`node`), so `nodes_read(tree)` and `nodes_edit(tree, ...)`
can wire it into more nodes (a Transform, a Join, an Instance on Points). Update it with
`code_node(object=..., code=..., values={...})`. A stage's slider is set the same way, as
`values={"Wander.strength": 0.5}` (the stage's name, a dot, the slider); a wrong name answers
with every name there is.

The result also names `source`: the hidden object that holds the code (`CN · Lamp` behind
`Lamp`). Tools that take an object take either name.

`place(object, location=[x, y, z], rotation=[x, y, z], scale=s)` moves, turns (degrees) or scales
a whole object; `place(object, location=[x, y], on="Terrain")` stands it on another object's
surface. `ground("Terrain", x, y)` gives the height and normal under a point. To move one piece
inside a node tree instead, insert a Transform after it with `nodes_edit`.

## The kinds of code

- **shape** (the shape language, not GLSL): the best choice for manufactured things —
  lamps, bottles, vases, columns, furniture parts, walls. Exact edges, clean quads, real
  UVs. `param name default min max` lines become sliders; a 2D `profile` (move / line /
  arc / curve / close / shell) is turned into a solid with `revolve`, `extrude`, `sweep`
  along a `path`, or `loft`; or skip the profile: `def hull(u, v) = (x, y, z)` then
  `surface hull` is a skin whose section can morph, twist and swell; finish a part with
  `displace amount refine k` (maths of x, y, z, with `distance(other)` to a part above, or `signed_distance(other)`,
  negative inside it) and `relax n strength w` (add `keep size` so it doesn't shrink); lay a sheet
  over parts with `drape onto other rounds n` (`drape onto table, vase` for several); `part name subtract` cuts one part from another; `bevel`
  rounds edges. Any number can be maths (`radius * 0.38`, `sin(t * pi)`). See
  [reference/shape-language.md](reference/shape-language.md).
- **mesh** (GLSL): `float sdf(vec3 p)` returns the signed distance to the surface in
  metres (negative inside). Best for organic, blended, carved forms (smin blends, gyroids).
  It rounds sharp corners and has no useful UVs. `// @param name default min max`.
- **particles** (GLSL, GPU Particles): `void spawn(inout Particle p)` and `void update(inout
  Particle p, float dt)`; Particle has position, velocity, age, life, seed. Optional `vec4
  look(Particle p)` colours them live. `emitPoint(seed)` / `emitNormal(seed)` spawn on the
  node's Emit From object. Drawn live on the GPU (millions are fine); To Geometry turns them into
  points with `velocity`, `speed`, `age`, `life`. Shade with `speed`, not `velocity`.
- **deform** (GLSL, GPU Mesh): `void deform(inout Vertex v)` runs on every vertex of the mesh
  wired into the node's Mesh input; Vertex has position, normal, color (vec4), value, index.
  To Geometry gives the same topology with new positions and `color` / `value` attributes.
  Without a mesh wired in it deforms the object's own mesh. To feed it another one, make that
  mesh as an object and pass its name: `code_node("deform", template="Wave", name="Flag",
  values={"Mesh": "Cloth Grid"})` wires it in through an Object Info node (then hide the
  original). A finer mesh gives a smoother deform.

- **stage** (GLSL, GPU Stage): one step in a chain, added with `code_stage(object, template=...
  or code=...)` after a particles or deform node. It defines `behave(p, dt)` (change velocity;
  the chain moves the particle), `born(p)`, `look(p)` (with `// @shape glow|firefly`), `warp(q)`
  (bends particles and meshes alike, without changing the simulation) and/or `deform(v)`.
  Its sockets come from its code: `// @in float|int name default min max`, `// @in color name r g b`,
  `// @in func vec3 name(vec3 p)`, `// @out func name`, `// @out attr name default` (then `p.name`
  in any later node, and an attribute after To Geometry). A whole chain compiles into one GPU
  program; errors come back as `node 'Wander', line 4: ...`. Example: `code_node("particles",
  template="Firefly Swarm", values={"Emit From": "Ground"})`, then `code_stage` Wander, Rise, Blink,
  Firefly Look.

Code nodes form a **graph**: an output wired into two stages splits the stream (e.g. Blink → Firefly
Look and Blink → Streak Look: heads and trails from one simulation); **Join Particles** merges two
streams; one function output (Wind Field's `wind`, a surface's `sdf`, Scene Lights' `light`) can
feed many nodes. **GPU Cache** bakes a particle simulation (its ⟳ Bake Now toggle) and plays it back;
Blender's own Bake node works after To Geometry. Function outputs can take any signature (ints,
several arguments): **Orbits** gives `planetPos(i, t)`, `planetRadius(i)`, `planetMass(i)` and
`planetCount()`, which **Points from Function**, **Gravity to Bodies**, **Collide with Bodies** and
**Follow Body** consume (examples/galaxy_scene.py builds a whole solar system this way). Use
`uSceneTime` (the timeline's time) in code that must line up with real geometry. **Scene Lights** + **Material Look** light code
nodes with the scene's lamps and a Blender material (`// @in material mat`); a GPU Surface has Lights
and Material inputs. Every node's code and sockets: docs/NODE_REFERENCE.md in the repo.

GPU nodes (mesh, particles, deform, stages) are drawn live in the viewport and are not real
geometry until a To Geometry node follows them; `code_node` adds one by default. `render()`
includes live-only GPU nodes too (they're made real just for that frame).

Mistakes come back as `{"ok": false, "error": "line 3: ..."}` with the line in the code
you wrote. Read it, fix the code, call again with the same `name`: that updates the object it made
rather than making another. Slider values survive code edits, except where the edit changes a
slider's declared default: then the slider takes the new default. `remove(name)` takes the hidden `CN · …` code objects and unused
node groups with it.

Particles simulate as the timeline plays: at frame 1 nothing has moved yet. Before rendering
them, go to a later frame (`set_frame(96)`); the readout says how many steps ran.

## Colour

`material(name, color, ..., objects=[...])` makes a material and puts it on objects. When an
object's Geometry Nodes set the material themselves (a Set Material after a code node), it
changes that node too, or adds one last, and says so in `notes`; `warnings` says when it couldn't.
A terrain's Cliff Material follows its Material until you give it one. Node trees
take it by name (`"Material": "Bark"` on a Set Material node, or a material input set with
`nodes_set_inputs`). A shape part with `color`, `roughness` or `metal` lines gets a material of
its own in Blender (`<shape> · <part>`), as on its pages; `material(objects=[shape])` sets the
parts without those lines, and its `notes` say which parts keep their own.

A shape's checks come back as `warning` in `code_node`'s answer: a part that floats free (touches
no other part; gaps under about 1% of the shape count as touching), a cut that cuts nothing.
The readout's **pieces** counts separate meshes, not bodies: added parts are joined without a
boolean, so each stays its own piece even where it touches another.

Particles made real are plain points in a render: matte white balls 2 cm across. Give the
particle object a material with `emission` to make them glow, and set their size with
`set_params(object, {"point_size": 0.005})` (metres). A stage's `look()` shows in the live
viewport and on `web_live` pages, not in Cycles.

## Look at what you made

Always check your work before saying it's done:

1. `light("studio")` for objects or `light("outdoor")` for landscapes; `light("dusk")` for a low
   sun under an orange-to-blue sky, `light("dark")` for night. Without light a render is black.
   `sun_elevation` and `sun_azimuth` (degrees; azimuth is where the sun shines from: 0 = +Y,
   90 = +X, 180 = −Y) place the sun; `sky` and `horizon` ([r, g, b]) colour the sky as a
   gradient. Each call replaces the "CN …" lights the last one made, so set the sun through
   these, not by moving CN Sun.
2. `look_at(object)` to frame it: also a list of names, or a point `[x, y, z]`. Azimuth 0 puts
   the camera at −Y looking along +Y, 90 at +X. For an exact shot, `place("Camera", location,
   rotation)`.
3. `viewport()` for a quick look, `render()` for a real one. Both return an image. Look at
   it and fix what's wrong: proportions, gaps, floating parts, faceting.
4. `scene()` lists what exists, each object's kind, sliders, stats and errors, and every
   collection (its objects, the collections inside it, whether it renders). Read it when a
   render surprises you: a lamp or object you didn't make may be in the scene (Blender's own
   startup file has a cube and a lamp). In the user's Blender, ask before removing their things.
5. `save(path)` writes the scene as a .blend to keep or hand over.

## Geometry Nodes

Read `nodes_help()` first. The rules that matter:

- Compose the tested capabilities (`nodes_library`, `nodes_use`) before writing trees from
  scratch. Curve-following ones (wall, wall_network, rooms, stairs, water, path_bridge,
  along_curve) go on a curve object: make it with `curve` (several splines for
  wall_network and rooms). Change their sliders later with `nodes_set_inputs`.
- Never guess a socket name: `nodes_describe(type)` gives exact names, which inputs take a
  field, and what each menu accepts.
- `nodes_edit` for small changes (keeps everything else and the user's tuned values);
  `nodes_write` only for new trees or big rewrites.
- Always `nodes_check(group)` afterwards: it says what geometry actually came out.

## Out of Blender

| The user wants | Use | What comes out |
|---|---|---|
| a picture | `render` | an image, GPU nodes included |
| a scene to show, with a few sliders | `web_page` | one page; each slider position is built in Blender first. It opens on the current camera and lighting (sun, lamps and the sky from `light`; its answer's `lighting` says what it used, and `lighting={...}` changes it for the page only), so set `light` and `look_at` first. Point clouds come along as small spheres. A page is at most 14 MB. Objects without a slider stay put when another object's slider moves |
| the scene itself | `save` | a .blend file |
| a Code Shape that rebuilds in the browser | `web_shape` | a page that carries the shape language |
| GPU code nodes running in the browser (particles, surfaces, mesh chains) | `web_live` | a WebGL2 page that runs the nodes' own code, with their sliders |
| a Geometry Nodes tree as code for their own three.js page or game | `nodes_to_code` | a JavaScript module, its runtime and a page |
| a very heavy mesh (millions of triangles) that should render in Blender and stream on the web | `virtualize` | a VGEO proxy with streamed levels of detail, and with `web=` a WebGPU page (`vgeo_web` writes it again later) |

`nodes_to_code` is experimental. Its answer says `live: true` when the whole tree became code,
or `live: false` when it had to freeze the mesh, with the node that stopped it. Terrain and
scatter export live; trees with curve nodes (walls, rooms, roofs, stairs, water, paths) export
frozen. An object or collection the tree reads is copied into the module as it stood (the
answer's `objects` and `notes` say so), so it won't follow its own sliders; an object that comes
in through a tree input can be replaced when building. The files also give collision shapes at
several levels, levels of detail and optional meshlets. GPU deform code nodes (and their stages)
export live, their GLSL included; GPU Surfaces and Particles freeze, so use `web_live` for those. Read [reference/nodes-to-code.md](reference/nodes-to-code.md) before using it or
writing code against what it exports.

**Virtualized geometry** comes from Solid Suzanne's VGEO add-on, a separate install (Blender 5.1+).
`virtualize(object)` turns what an object makes (a code node, a capability, a plain mesh) into a
cluster-LOD hierarchy saved as a `.vgeo` file, and puts a proxy in its place that streams only
the detail the view needs, in the viewport and in renders. The original is hidden and kept.
Given a scatter (a forest, say), it virtualizes each object the scatter places once and hands
the copies to VGEO instancers; moving a scatter slider afterwards means calling it again.
Use it from about a million triangles; below that a plain mesh is simpler. Save the .blend before
it, so the `.vgeo` file goes in a `vgeo` folder beside the .blend. Without the add-on the answer
says where to get it. In a sandbox, see [reference/sandbox.md](reference/sandbox.md).

## Good habits

- Real-world scale: Blender units are metres. A desk lamp is about 0.4 m tall, a door
  2.1 m, a table 0.75 m.
- Build in steps and look after each one, rather than writing everything in one call.
- Prefer editing what exists (`get_code`, `nodes_read`) over replacing it: the user may
  have tuned values.
- Final renders: F12 and Ctrl+F12 include GPU nodes when the scene has them (CodeNodes steps the GPU
  between frames). For command-line or farm renders, `bake(name)` code objects first.
- If a tool says Blender isn't open, don't retry in a loop: tell the user.
