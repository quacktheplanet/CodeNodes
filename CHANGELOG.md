# Changelog

## Unreleased: Nodes to Code

- **New: Nodes to Code** (experimental). An ordinary Geometry Nodes tree is written as a JavaScript
  module that builds the same geometry in a browser or game, at any input value, with no Blender.
  **Export Nodes to Code** in the sidebar, **File › Export › Geometry Nodes to Code**,
  `agent.nodes_to_code` and an MCP tool of the same name all write the module, its runtime and a
  three.js page with a slider for each input. See [docs/nodes-to-code.md](docs/nodes-to-code.md).
- **The geometry matches Blender's.** About 60 node types are ported from Blender's source,
  including its random numbers, noise, mesh primitives, Distribute Points on Faces, instancing,
  Raycast and Geometry Proximity. The library's terrain and scatter export live, and each node is
  compared with Blender vertex for vertex.
- **A shader form.** When a tree ends in nodes that only move vertices, that part is also written
  as GLSL with the sliders as uniforms, so a slider moves without rebuilding.
- **Trees with other nodes are exported frozen:** the same module around the mesh Blender built.
  The report names the node that stopped it. Curve nodes are the main gap, so the other eight
  library capabilities are frozen for now.
- **Game data from any geometry** (`codenodes_game.js`): collision shapes as a box, boxes, a hull,
  hulls, a cut-down mesh, every triangle or a heightfield, with one shape shared by all copies of
  an instance; levels of detail; and optional meshlets in meshoptimizer's layout with view and
  facing culling. `codenodes_rapier.js` puts the shapes into a Rapier world.
- three.js helpers (`codenodes_three.js`): meshes, the shader form, `THREE.LOD`, `InstancedMesh`,
  meshlet meshes and wireframes of the collision shapes.
- The Claude skill has a section on getting work out of Blender (renders, pages, Nodes to Code)
  and a reference for `nodes_to_code`: what exports live, what the files give, how to check it.
- **Code nodes inside a tree export live.** A GPU deform code node (with its stages) is written
  into the module as its own GLSL: `build()` runs it on the graphics card over the mesh wired into
  it, as Blender does, and the GPU form puts it in the vertex shader with a clock to animate it.
  Its sliders become the module's inputs. GPU Surfaces and GPU Particles still export frozen and
  point to `web_live`.
- **An object a tree reads can be replaced when building.** A scatter that reads the terrain as
  an object used to carry a fixed copy of it with nothing to say so. The export now lists such
  objects, and `build({ "Surface Object": geometry })` puts another geometry in their place. The
  materials of objects carried along are kept, where they used to be dropped.
- **Found by running an assistant through the whole loop with only the skill to go on**, and
  fixed: `material`, `get_code`, `set_params` and `web_shape` take the name `code_node` answers
  (they wanted the hidden code object's); `nodes_write` and `nodes_apply` make the object when it
  doesn't exist, and a failed apply is no longer reported as ok; a material, object or collection
  can be given by name in a node's values; `look_at` no longer frames a large object beyond the
  camera's reach; `code_node` sets a stage's sliders (`"Wander.strength"`).
- **Found by the second round of fixes:** `code_node`'s `status` is the node's state after the
  call, not before it, and the "drawn live on the GPU only" note no longer appears on a node that
  has its To Geometry; a geometry input such as `Mesh` takes an object's name and wires that
  object in; a Code Shape's part that floats free is found from the parts themselves, not their
  bounding boxes (a block in the hole of a ring used to pass), and comes back as `warning`;
  particle stats count every step since the start frame (they said "0 steps" when nothing new
  was simulated); `set_params(..., point_size=)` sets how big particles render; `light("dark")`
  is darker and every `light` names the scene's other lights, which still shine; `guide` covers
  `deform` and `stage` and lists the template names; integer sliders on Nodes to Code pages reach
  at least 100; `.mcp.json` starts the server when the repository is opened as a project, not
  only as a plugin; `tests/test_agent.py` runs with the `bpy` module and skips volumes when
  Blender has no OpenVDB.
- **New tools `virtualize` and `vgeo_web`: virtualized geometry through Solid Suzanne.** An
  object's geometry (a code node's, a capability's or a plain mesh) is handed to the VGEO add-on,
  which builds a cluster-LOD hierarchy and a proxy that streams only the detail the view needs, in
  the viewport and in renders; `web=` also writes the `.vgeow` file, its WebGPU viewer and a page.
  Without the add-on the answer says where to get it. `tools/blender_host.py --addon <folder>`
  loads another add-on from a folder, so a sandbox can use VGEO built from source. New test
  `tests/test_vgeo.py` (15; skipped without the add-on).
- **Found by a second assistant run, with the skill held fixed:**
  - **A collection inside another exported apart.** Nodes to Code took every object of a
    collection on its own, so a scatter of trees made of a trunk and a crown put bare trunks and
    floating crowns in the browser while Blender kept the trees whole. Collection Info now follows
    Blender's rules: a child collection (or an empty that instances one) is one instance, and
    Separate Children, Reset Children, instance offsets and Original / Relative match Blender
    vertex for vertex (checked on all eight switch settings and a scatter).
  - **Lighting:** `light("dusk")` (a low orange sun under a sky fading from orange to deep blue);
    `sun_elevation` and `sun_azimuth` place the sun in any style (with `dark`, a moon); `sky` and
    `horizon` colour the sky as a gradient. The answer lists the lights, the sun and the sky.
  - **`web_page` lights a page like the scene:** its sun, its lamps and the sky gradient, where
    it used to fall back to a white sun and daylight whatever the scene had. Its answer says what
    it used, and `lighting={...}` overrides it for the page. Point clouds, which glTF leaves out,
    are drawn as small spheres; the palette holds only the materials the page uses; a page that
    is too big says the limit (14 MB) and how far the export got.
  - **`material(objects=[...])` on an object whose nodes set the material themselves** (a Set
    Material after a code node) answered ok and changed nothing. It now changes that node, or
    adds one last, and says so; it warns when it can't.
  - **`code_node`:** a new node whose code doesn't compile answered ok; it now says so, names the
    object it made, and the same `name` again updates that object instead of making a second
    one. `remove` takes the hidden `CN · …` code objects and unused node groups along.
  - **Nodes to Code:** `code` lists every stage of a chain (it named the last one); each module
    carries the object's place in Blender as `matrix`, with `place(THREE, thing, module)` to put a
    three.js object there; `gpuMesh` bounds are turned Y up and allow for the shader's movement.
    The docs say what `colliders` answers, that `addColliders` takes all of it, how the
    heightfield's axes and resolution work, and that `mesh.attrs` is a `Map`.
  - **Also:** an empty terrain Cliff Material follows Material (steep ground rendered white);
    `look_at` takes a point or a list of objects, and its azimuth is documented; `scene()` lists
    collections; `web_live` names the runtime file the page needs; `web_page` sees objects linked a
    moment before.
  - **A Code Shape's `color`, `roughness` and `metal` lines show in Blender.** They were only
    for pages and files, so a shape was one material in Blender. Each part that says how it looks
    now gets a material of its own (`<shape> · <part>`); a colour written as maths of x, y and z
    goes into a colour attribute the material reads. `material(objects=[shape])` sets the parts
    that don't say, and its notes say which keep their own.
  - **`virtualize` takes a scatter:** each object it places is virtualized once and VGEO
    instancers draw every copy. The proxy is kept out of the collection the scatter picks from
    (VGEO puts it beside its source, so the scatter started placing the proxy's pieces too).
    A code node drawn only on the GPU is named as the reason when there is nothing to virtualize.
  - **`web_live` pages are one file:** the WebGL runtime is inside the page, so it can be moved
    alone or opened from disk.
  - **A code edit that changes a slider's default moves that slider;** sliders whose default
    stayed keep their values (code nodes and code objects alike). A particle node made at the
    first frame says to move the timeline before looking.
  - **Volumes work in Linux distributions' Blender,** whose OpenVDB module is `pyopenvdb`.
    `tools/testing/ubuntu_blender.sh` unpacks Ubuntu 26.04's Blender 5.0.1 into a folder, for
    the suites that need Blender itself; every windowed suite passes on it. `$BLENDER` names the
    Blender the suites start a second time.
  - **Cosmetic:** a Code Shapes page backs the camera off when a slider makes the model outgrow
    the view (it framed only once); fireflies are 2 cm by default and can go to 50 cm, so they can
    be seen across a big scene; a code node given code of your own shows **Custom** in its
    Template menu instead of the template it started from.
- **New tools `place` and `ground`:** move, turn or scale an object, or stand it on a terrain;
  and the height and normal of a surface under a point.
- **New tool `save`:** a copy of the scene as a .blend.
- **New tool `web_live`:** an object's GPU code nodes as a live WebGL2 page, which was a sidebar
  button only. With it an assistant can reach every export.
- **Blender with no window for assistants:** `tools/blender_host.py` runs the add-on and its link
  in background Blender or the `bpy` module, so an assistant in a sandbox can build, render and
  export where nobody has Blender open. `mcp/call.py` calls any tool from a shell through the MCP
  server, for sessions with no MCP connection. New test `tests/test_host.py` (25).
- **Fixed with Mesa's OpenGL:** a mistake in GLSL code was reported as being in CodeNodes' own
  code, at the column number instead of the line. It now names the line you wrote, as on other
  drivers.
- New example `examples/nodes_to_code_demo.py`, and new tests: `tests/test_nodes_to_code.py` (86,
  with code nodes checked in a browser by `tests/nodes_to_code_gpu.cjs`) and
  `tests/nodes_to_code_rapier.mjs` (7).

## Unreleased: a bevel fix on Blender 5.0, and test fixes from a run on Windows with a GPU

- **Fixed on Blender 5.0: a bevel by name also bevelled the holes.** A bevel that picks edges
  named with `as` (such as `bevel lip 0.002`) was also applied to the rims that cuts leave, because
  Blender 5.0's boolean copies the name onto them. A fitting with a 2 mm lip had 2 mm bevels round
  its bore and bolt holes too, and stray triangles. A name now only picks edges whose two faces
  belong to the same part, so 5.0 builds the same mesh as 5.1 and 5.2.
- **The Mesh Bevel node arrived in Blender 5.2, not 5.3.** The messages Shape to Nodes gives on
  5.0 and 5.1 (a bevel on a part, or a finish bevel that picks edges) and the docs now say 5.2.
  Which Blender gets bevels as nodes hasn't changed: that was always decided by whether the node
  exists.
- `tools/testing/run_all_cn.ps1` accepts `-Blender a,b` when run with `powershell -File`, as the
  docs give it. The whole list used to arrive as one path, and no Blender suite started.
- `test_shape_v2_blender.py`, `test_shape_v3_blender.py` and `test_shape_nodes_blender.py` run in
  background Blender (`-b`), which is how both runners start them. They waited on a timer that
  never fires without a window, and ended with no result.
- `test_shape_nodes_blender.py` skips its Mesh Bevel comparisons on Blender 5.0 and 5.1, and says
  so (13 fewer checks there than on 5.2).
- The install check expected more than 100 faces from a lamp shade that is correctly one ring of
  48, and stopped there. It now runs to the end (35 checks).

## Unreleased: Code Shapes 0.12

- The copy of Code Shapes is updated from 0.1.0 to 0.12.0.
- **Web pages build every bevel.** A page written by `web.shape_page` now picks edges by `cap`
  and by names given with `as`, which it used to leave off. Square corners come out round, a
  rim's bevel follows it round bends with true mitres, and inside corners are filled before
  outside ones are cut. The add-on's own bevels in Blender are unchanged.
- **`distance()` is faster.** It walks a search tree instead of checking every triangle, with
  the same numbers to the last digit: 10,000 points against 7,568 triangles took 2.1 s and now
  take 0.26 s. Web pages gain more (6.4 s to 0.3 s on a similar case).
- New in the copy, usable from Python (`codenodes.shapes.export`): occlusion baking is about
  six times faster on the stone example, and `export.build(shape, displace="map",
  tolerance=…)` chooses how much of each `refine` a baked mesh keeps.
- **New in the language, built by the add-on and converted by Shape to Nodes:**
  `relax n keep size` (smooths without shrinking; in nodes, a Repeat Zone of two Blur Attribute
  steps), `signed_distance(part)` in `displace` maths (negative inside the part; in nodes,
  Geometry Proximity signed by a Raycast) and `drape onto table, vase` (several parts; in nodes
  they are joined before the Raycast). The node versions match the add-on to within 3e-7 m on
  the test shapes.
- **Fixed: `relax` with many rounds could run out of memory** when `detail` chose the counts
  (the default). `relax 100` on a ball asked for millions of faces. Shapes that relax may get
  slightly different counts than before.
- A new entry in the Shape to Nodes gap list, `drape-edge`: a cloth vertex exactly under the
  outline of what it lies on is held up in the add-on and missed in nodes.
- **Web pages show bevels.** A page written by `web.shape_page` now builds `bevel` in the
  browser instead of leaving it off. Bevels picked by `cap` or an `as` name are still built in
  Blender only; the page leaves those off and names the line.
- **New in the language: `color`, `roughness` and `metal`** on a part, each as maths. The add-on
  and Shape to Nodes accept them and build the same geometry; neither gives the object a
  material from them yet (the `materials` gap). A glTF export from the standalone package does.
- **Fixed: UVs at a seam.** The last face of a full turn, or of a closed outline, had UVs that ran
  back across the whole surface, which showed as a smeared strip under a texture. A Code Shape's
  UVs change slightly as a result: a closed outline's sides now share v by their real lengths.
- Code Shapes is now under the MIT licence. Its notice is kept with the copy
  (`codenodes/shapes/LICENSE`). CodeNodes itself stays GPL-3.0-or-later.
- New in the copy, usable from Python (`codenodes.shapes.export`): glTF export, one UV layout for
  a whole shape (round surfaces included), and normal and ambient occlusion maps baked from a
  shape's code. The standalone package also builds `bevel` now, with booleans; the add-on keeps
  using Blender's bevel. Nothing in the add-on's
  interface uses them yet.

## Unreleased: Code Shapes becomes its own project; a shorter README

- **Code Shapes moved out.** The language, its mesh kernel, its browser build and their tests now
  live in the [Code Shapes repository](https://github.com/quacktheplanet/CodeShapes), which needs
  no Blender. CodeNodes ships a copy pinned to one commit: `codenodes/shapes/`, the examples in
  `examples/shapes/`, and the language reference in `skills/`. `tools/sync_codeshapes.py` updates
  the copy and records a checksum of every file; `tests/test_shapes_vendored.py` fails if a copy
  was edited in place.
- What stays here is the Blender side: shapes as Blender objects and bevels (`shape_build.py`),
  Shape to Nodes (`shape_nodes.py`), and their tests.
- Nothing changes for users of the add-on. For code that imports the add-on:
  - Code Shapes errors (`ExprError`, `ShapeError`) no longer inherit from `SdfCodeError`. Every
    place in the add-on that caught `SdfCodeError` now catches `sdf_code.CODE_ERRORS`, which is
    both, so reporting is the same as before.
  - `shapes.report.measure_mesh` is now `shape_build.report_mesh`.
  - The live shape page is made by Code Shapes (`shapes/page.py`); `web.shape_page` passes it on.
  - A tenth example, `examples/shapes/pot.shape`. `examples/shape_playground.py` moved to Code
    Shapes as `tools/build_playground.py`.
- **A shorter README.** It now says what CodeNodes is, shows the three parts, and covers install
  and a first example in about 160 lines. The rest moved, unchanged, into pages under `docs/`:
  getting started, a tour of two scenes, the feature list, code objects, Code Shapes in Blender,
  assistants, web pages, rendering and limits, and tests. `docs/README.md` is the index.
- **The guides are rewritten for readers who are new to CodeNodes:** getting started (a step-by-step
  tutorial), GPU code nodes (a user guide), the feature list (grouped by purpose), the tour, code
  objects, assistants, web pages, rendering and tests. Implementation notes moved to a new
  `docs/internals.md`, and the starter-node proposals moved to the roadmap.
- `TODO.md` is now `ROADMAP.md`. The September 2026 roadmap, the research pages and
  ExpressNode's design plans and build history moved to `docs/notes/`, which is labelled as dated
  working notes. On Windows
  and macOS, `docs/ROADMAP.md` and `docs/roadmap.md` were the same file name; that clash is gone.
- The design proposal (`docs/design.md`) and the normal-map experiment moved to Code Shapes.

## Unreleased: drape never lets what's under it show through

- `drape` used to keep each cloth *vertex* above the part, so a face between a vertex on the
  part and one beside it could cut straight through (the ball showed through the cloth: up to
  5 cm at low stiffness, about 2 mm with `gap 0`). Each vertex is now held up by the faces
  around it: a face by the highest of the part under its corners, edge middles and centre.
  The cloth now stays the full `gap` clear everywhere. At stiffness 0 it hangs straight down
  from the widest point, like a skirt.
- Same rule in the browser and in Geometry Nodes (Raycast evaluated on the point, edge and face
  domains, then Field Min & Max grouped by face and by vertex on the corner domain).
- `tests/test_noise_parity.py` holds Code Shape `noise()` / `voronoi()` equal to ExpressNode's
  reference noise. tests/test_shapes_finish.py checks that nothing pokes through (39).

## Unreleased: ExpressNode joins the repository

- ExpressNode (formerly quacktheplanet/ExpressNode) is merged in with its full history. The package
  is `expressnode/` and still builds as its own extension (`tools/expressnode/package_addon.py`);
  its tests, docs, examples and tools are under `tests/expressnode/`, `docs/expressnode/`,
  `examples/expressnode/` and `tools/expressnode/`.
- Bake to Nodes, Make Native and the render form find `expressnode/` beside the add-on when running
  from a checkout, as well as an installed ExpressNode extension; the tests use the in-repo copy
  (CODENODES_EXPRESSION_NODES still points them at another).
- `tools/testing/run_all_linux.sh` and `run_all_cn.ps1` run ExpressNode's pytest suite (295 tests);
  the Linux script also runs its Blender suites when given Blenders (`-o expressnode_blender`).

## Unreleased: Finishing — displace, distance, relax, drape, bevels in nodes

- **`displace amount [refine k]`**: every vertex moves along its normal by maths of `x, y, z`.
  Normals are worked out as Blender does (face normals weighted by corner angle), so the node
  version matches. `refine k` (0–6) first splits each face k times (simple subdivision, the
  Subdivide Mesh node in nodes).
- **`distance(part)`** inside displace maths: how far each vertex is from a part written above
  (as built, before its bevels and booleans). Exact point-to-triangle distances with quads split
  along their shorter diagonal in every build; Geometry Proximity in nodes.
- **`relax n [strength w]`**: Laplacian relaxing with Blender's Blur Attribute rule,
  `(p + w·Σ neighbours) / (1 + w·count)` all at once; `w` can be maths of `x, y, z` (0 holds still).
- **`drape onto part [rounds n] [gap g] [floor f]`**: a sheet laid over a part written above.
  Each vertex keeps x and y and settles on the part (or the floor), then `rounds` of evening the
  heights out and lifting them back onto the support make a stiffer cloth. In nodes: Raycast
  straight down, then a Repeat Zone of Blur Attribute and a lift.
- **Which way open parts face** is now the same in every build: the add-on keeps the kernel's
  winding for an open part (it used to let bmesh guess), an open `surface` faces along u x v (a
  sheet with x = u, y = v faces up), and open revolves and extrudes are turned by their signed
  volume as they are made (nodes did that at the end of the part, after any transforms).
- **Bevels in Geometry Nodes**: Blender 5.2's Mesh Bevel node. A part's `bevel` and `finish ›
  bevel` convert when they pick edges by `all`, `sharp`, `vertical`, `horizontal`, `top`,
  `bottom`, `convex` or `concave`; widths and segments can follow sliders. The `part-bevel` gap
  is closed; `named-bevel` now covers only `as` names, part names, `cap`, `cut` and `join`.
- **Bevels in the add-on (behaviour change)**:
  - No clamping. bmesh shrank every bevel in the mesh to what its shortest neighbouring edge
    allowed, so a sliver from a boolean silently thinned all of them (the knob's 0.5 mm finish
    bevel came out at about 0.03 mm). The Mesh Bevel node doesn't clamp either.
  - Before a `finish › bevel`, vertices closer than a quarter of the narrowest bevel are merged
    (in both builds), so such a sliver doesn't make the bevel overlap itself.
  - A bevel's faces now shade smooth. They used to inherit the sharp corner they replaced, so a
    2-segment round showed as facets; weighted normals keep the flat faces beside them flat.
  - `convex` / `concave` read the fold from the edge's direction in its face instead of the
    neighbouring face's centre, which sat on the wrong side for a concave face (the cap of an L)
    and picked the wrong edges.
- **Edge cleanup in nodes**: a Decimate › Planar modifier after the node one does the add-on's
  flat-face tidy (the examples now have the same face counts as the add-on: knob 507 / 507), and
  the add-on's tidy also drops points left in the middle of straight runs, as Decimate does.
- **Weighted normals in nodes**: `attach` adds the same Weighted Normal modifier the add-on uses;
  corners shade within 0.05° of the add-on.
- Examples: `examples/shapes/stone.shape`, a pebble whose grain fades by its distance to a
  bevelled plinth, relaxed; `examples/shapes/cloth.shape`, a sheet draped over a ball.
- docs/roadmap.md: where everything stands, what's left and what could be better.
- Tests: tests/test_shapes_finish.py (35), 4 JS parity shapes, the stone and 2 error cases (90), and in
  tests/test_shape_nodes_blender.py (85) displace and distance, relax, drape, bevels on parts,
  finish bevels (convex, the knob), shading parity and the stone.

## Unreleased: Surfaces — dynamic lofts

- **`surface name`**: a def of `u` (around) and `v` (along) giving a point `(x, y, z)` is a whole
  skin, so a section can morph, twist and swell as it goes (`surface hull(0.3, u, v)` passes more
  inputs). An even grid of quads with u and v as the UVs.
- Whether it closes around u or along v is worked out at the defaults; a tube's open ends get one
  face each (`cap no` leaves them open); an end that shrinks to a point is welded while it is one.
- Counts from `detail`: enough equal steps that no facet strays more than the tolerance at the
  tightest bend (a circle gets what a revolve would). Or `around n` / `along m`, which can follow
  a slider.
- Runs the same in the browser and converts to Geometry Nodes (counts on sliders included):
  a grid placed by the def, seams and poles merged, caps from Mesh Circle.
- Example: `examples/shapes/column.shape`, a fluted rounded square that twists into a circle, with
  a bore cut into it.
- Gaps list: `loft` points to `surface` as the convertible way; new rows `quad-start` (a non-flat
  quad may split along the other diagonal in nodes) and an idea to plan counts across the
  sliders' ranges; a *Closed* table.
- The node parity test's volume fans each face from its centre, so it doesn't depend on which
  corner a face's loop starts at.
- Tests: tests/test_shapes_surface.py (24), 2 JS parity shapes, the column through the JS boolean
  parity and 2 error cases (77), surfaces and the column in tests/test_shape_nodes_blender.py (64).

## Unreleased: Curves as code — def, follow, spline, repeat

- **`def name(a, b) = maths`**: your own functions, usable in any maths. A body written as a point
  `(x, y)` (or `(x, y, z)`) is a curve; pick a coordinate with `[0]`, `[1]`, `[2]`.
- **`follow`** walks a curve def in a profile or a path (`from`/`to` for part of it, `steps`, or
  counted from `detail`); `follow ring(0.02, t)` passes more inputs.
- **`spline (x, y), ...`**: a centripetal Catmull-Rom curve through points, from where the
  profile or path is (no loops where points bunch up).
- **`repeat k n`** runs the lines indented under it n times (k = 0 .. n − 1), nested, with a
  slider allowed as the count. A `line` with nothing before it now starts the outline.
- **Topology holds when a slider lines points up**: which points to drop as redundant is decided
  at the defaults, and a point is only dropped later if it is still on a straight line.
- **Python and the browser pick the same points on symmetric curves**: the curve thinning breaks
  near-ties the same way in both (the last digit of a sine can differ between maths libraries).
- Geometry Nodes: defs are inlined, points and `[k]` compile, follow and splines become runs of
  points (each spline span its own run), and fixed-count repeats unroll. A repeat whose count
  follows a slider says it has no node version yet.
- Examples: `examples/shapes/gear.shape`, `examples/shapes/vase.shape`.
- `docs/shape-nodes-gaps.md`: the running list of what Shape to Nodes refuses or builds differently,
  with an adapter, node group or workflow idea for each; refusals come from `shape_nodes.GAPS`, and
  tests/test_shape_nodes_gaps.py keeps the list and the converter in step.
- Tests: tests/test_shapes_curves.py (27), 4 more JS parity shapes and 6 error cases (68),
  a curves shape in tests/test_shape_nodes_blender.py at three slider settings (56).

## Unreleased: Shape to Nodes — Code Shapes as native Geometry Nodes

- **Shape to Nodes** (Code Shape panel, `api.shape_to_nodes`, `agent.shape_to_nodes`, MCP
  `shape_to_nodes`): a shape becomes an ordinary Geometry Nodes modifier. Each `param` is a
  modifier input with its range, the maths is Math nodes, and stock nodes build the mesh every
  evaluation, so the file works without CodeNodes. `codenodes/shape_nodes.py`.
- **The same mesh as the add-on**: the kernel fixes the topology at the sliders' defaults (as it
  already does) and records where every profile point came from; the nodes compute each position
  from the sliders. Profiles (line, arc, curve, round, chamfer), revolve and part turns, extrude
  (steps, taper, round, axis), translate/rotate/scale, `at`, `mirror`, `array` (a slider can set
  the count), `let`, conditionals. `noise()`/`voronoi()` are the same uint32 hash built from
  Blender's integer and bit nodes (within 1.3e-6 of Python).
- Booleans use Mesh Boolean (exact) with the add-on's order and its sliver weld; a plain
  `finish › bevel` becomes a Bevel modifier. Not yet: paths, lofts, shells, bevels by name.
- Moving a slider is faster in nodes than rebuilding in the add-on (fitting 102 ms vs 149 ms,
  knob 58 vs 96, pebble 25 vs 54).
- Tests: tests/test_shape_nodes_blender.py (52): every part of every example and test shape
  against build_into at several slider values (same vertex and face counts, every vertex within
  2e-6 of size, same volume), booleans (same volume, genus, closed), noise parity, a saved file
  reopening and rebuilding, and the panel button.

## Unreleased: Code Shapes v3 — rounds, noise, and everything live in the browser

The whole model now lives in the browser, booleans included, and the language gains exact
fillets and organic detail that come out the same in Blender, Python and the browser.

- **Rounds and chamfers in the profile.** `line x, y  round r` / `chamfer d` rounds or cuts that
  corner in the 2D outline before it is spun, pushed or swept: an exact arc tangent to both sides,
  clean quads, counts from `detail` that stay put as sliders move. Rounds too big for their sides
  are an error naming both lines; two rounds that use up a side make a full round.
- **`extrude depth round r`** rounds the outline of both ends.
- **`noise()` and `voronoi()`** (with `fract` and `step`): ExpressNode's reference definitions,
  bit-identical in Python, JavaScript and ExpressNode, for knurling, wear and rock faces.
- **Booleans anywhere.** `codenodes.shapes.csg` cuts parts with Manifold (`pip install manifold3d`)
  without Blender, and the live page cuts them in the browser with the same engine as
  WebAssembly, so shapes with `subtract`/`intersect` are no longer refused. Each triangle keeps
  its part and face, and `polygons()` / `CodeShapes.polygonsOf()` join them back into the faces
  they were cut from: quads and n-gons, watertight (a fitting: 1,184 triangles → 452 faces, 0
  triangles). `csg.obj_text()` writes OBJ.
- **The live page is an editor.** "Edit the model" rebuilds as you type, sliders follow the
  `param` lines and keep values you've set, mistakes show their line and keep the last good
  model; "OBJ" downloads what's on screen; the model is framed in the space the panel leaves free
  (and the panel no longer runs off a phone's screen).
- **Fixed:** a `sweep` along a path `curve` with no `steps` crashed under relative detail.
- Tests: tests/test_shapes_v3.py (44), tests/test_shape_v3_blender.py (15, Blender's booleans
  against Manifold), 14 more JS parity checks including boolean parity (needs manifold3d and the
  manifold-3d npm package; set CODENODES_MANIFOLD_JS to its manifold.js).

## Unreleased: Code Shapes v2 — lighter, cleaner, pickable

Hard-surface geometry that is lighter, shades cleanly and stays easy to work on by hand, with
edges a bevel can pick by name. On six test parts (a flanged fitting, an L bracket, a vented
housing, a bottle, a lofted nose, the lamp template) v2 builds 1.5–5× faster; five of them use
36–74% fewer vertices and stay within the stated tolerance of a very fine reference. (The lofted
nose uses 30% more: the old loft twisted through a pinch, 126 mm off on a 1 m part.)

- **Flat ends are one face.** Extrude, sweep, loft and part-turn ends are a single quad or n-gon
  (with UVs) instead of a fan of triangles around an extra vertex. Fixes concave profiles (an L,
  a channel, a letter), whose fan spilled outside the outline and left a web across the inside.
- **No wasted rings.** Profile points lying on a straight line between their neighbours are
  dropped (`profile keep` keeps them). The lamp template's shade "curve" is a straight line, so
  it is now one ring instead of twenty.
- **Counts worked out from `detail`.** `revolve`, `arc` and `curve` without a count are cut to a
  tolerance (`detail draft|normal|fine|classic|<metres>`, default 0.1% of the shape's size):
  small holes get few segments, big rims many, curves get points only where they bend. The
  tolerance holds for the whole surface (a curved profile that is spun shares the budget with
  the spin). Counts are worked out at the sliders' defaults and kept, so a part's topology never
  changes as a slider moves (booleans between parts can still cut differently). Written counts are kept exactly.
- **Named edges and picked bevels.** `line x, y  as lip` names the edge loop a corner traces;
  `bevel lip 0.002`, `bevel cut 0.0008` (rims a subtract left), `bevel bolts …` (a part's edges),
  `vertical`, `horizontal`, `top`, `bottom`, `convex`, `concave`, `cap`, `join`; names narrow, and
  as many bevels as you like run under `finish`. Names travel through the booleans as edge
  attributes (`cn_tag_<name>`); every face carries `cn_part`.
- **`at (x, y, z), …`, `mirror x`, `let name = maths`.**
- **Lofts keep corners and don't twist.** Corners land exactly on samples, and closed profiles
  are wound the same way and turned to line up before blending.
- **Clean shading.** Flat faces a boolean split up are merged back; flat rings of a revolve get
  flat UVs; normals are face-area weighted by default (`finish › normals smooth` to opt out).
- **A readout and checks.** Every build reports vertices, faces by kind, closed, genus (holes
  through), pieces, volume and size, and warns about parts that float free, cuts that remove
  nothing and parts hidden inside others. Shown in the node's stats line.
- **A failed build leaves the last good model.** Building happens in a scratch mesh.
- **Fixed:** a part-turn revolve whose profile touches the axis crashed (IndexError).
- The browser builder (shapes.js) does all of the above vertex for vertex, and fills concave ends
  by ear clipping.
- Tests: tests/test_shapes_v2.py (53 checks, no Blender), tests/test_shape_v2_blender.py (25),
  17 more JS parity checks.

## 0.6.0 (2026-10-08): the first public release

### Code nodes on the web

- **Particle chains run live in a browser.** `codenodes/webgl.py` packages every particle chain on an
  object (its composed GLSL, slider values, look, emitter samples and the object's place) and
  `webgl_runtime.js` runs it in WebGL2: the chain's own code, unchanged (spawn, born, behave, look, warps,
  functions wired in, use lines, Lists, exploded pieces), stepped by a fragment shader into float textures.
  Several chains share one canvas and one camera (the scene camera's view to start, then drag and zoom).
  The page offers every node's sliders, one per node even when a node is shared by several chains.
  - In Blender: sidebar › **Export Live Web Page** (with a code node selected).
  - A companion web-page add-on (not yet public) can place it on a page through the same bundle.
  - tests/test_webgl.py checks the packaging; a browser check runs the page in Chrome.
  - **GPU Surfaces too:** the raymarcher runs as one fragment shader at the page's resolution (the SDF, its
    `color(p)`, the sun or the scene's lights and a material when wired in, soft shadows, ambient occlusion,
    fog) and writes depth, so particles pass behind a castle.
  - **Looks with a shape draw as in the viewport:** glow billboards with a hot core and halo, fireflies with
    flapping wings, streaks along the motion (the viewport's sprite shader, as is), sized by their sliders live.
  - **Mesh chains too** (GPU Mesh nodes, and warps or deforms heading a chain from plain geometry): the
    mesh the chain receives is shipped once and its `deform` runs in the vertex shader each frame. The
    whole Windy Meadow runs on a page: swaying grass, smoke and fireflies, one Wind Field slider for all.

### The modular workflow

Built in three steps: Uses, then Lists, then Explode / Collapse.

- **Use lines: one shared function, each node decides what it means.** Every function input shows a
  text input under it (`wind · use`) holding one expression: `wind(p) * 0.4`, `vec3(wind(p).xy, 0)`,
  `wind(p) + vec3(0, 0, rise)`. The node's code keeps calling `wind(p)`; the compiler wraps the wired
  function in the expression (nothing extra when it's the plain call). It lives in the code as
  `// @in func vec3 wind(vec3 p) use: wind(p) * 0.4` and stays in sync with the node both ways. A
  shared function's header says how many nodes use it (`Wind Field · used by 3`); a function wired in
  with a different signature shows a ⚠ on the node that takes it. tests/test_decl.py (pure Python) and
  tests/test_uses.py (Blender; measures the pushes) cover it.
- **Lists: data you can see and edit on the graph.** A **List node** is a table (`// @list`, then a
  header and rows; `position:3` columns hold vectors). A code node takes one with `// @in list vec3 pts`
  (one column) or `// @in list Attractor targets` (a whole table into a struct the code defines) and reads
  `targets_count()` and `targets(i).strength`; the data is compiled in as constants. On Blender 5.2 a
  List node's outputs are real Geometry Nodes lists too, so native nodes read the same table; before 5.2
  lists travel on bundle sockets. New starters: **Attractors** (a List) and **Attract to List**.
  tests/test_lists.py (all versions; on 5.2 it measures the pull and reads the lists natively).
- **Explode and Collapse: a script's pieces on the graph, and back.** Explode (right-click a code node)
  turns it into a node group you Tab or double-click into: the node keeps its entry points, and each
  top-level constant becomes a Value node, each constant array a List node and each helper function a
  function node, wired back in (pieces that use each other or the node's inputs are wired to them).
  The node's inputs stay on the outside. Collapse puts the pieces back where they came from;
  Explode then Collapse gives back the code exactly, for all 50 starters (tests/test_explode.py), and
  an exploded node gives exactly the same particles.
- **Code nodes work inside node groups.** Ctrl+G any code nodes (groups in groups too): chains,
  function and list links, values and To Geometry run through the group's sockets
  (tests/test_groups.py: identical results grouped four ways). Double-click a group of code nodes to
  go into it.
- **Native lists into code nodes** (Blender 5.2): a list input of single values takes any Geometry
  Nodes list (Field to List over a mesh, Filter / Sort List, ...). A hidden helper evaluates it and the
  code node compiles it in like a List node's table, following it as it changes.
- **Values computed by nodes feed code nodes.** Math, Scene Time and any other computed value wired into a
  code node's input is evaluated by a hidden helper and read back, so it drives the node (renders refresh it
  every frame). Before, the typed value was used. tests/test_uses.py measures it.
- **Code Shape tooltips:** a comment at the end of a `param` line (`param height 0.34 0.1 0.8  # Height of
  the lamp`) is that slider's tooltip; the starter shapes have them, and a slider without one says how to add it.
- **Install check on Linux** (tools/testing/install_check_linux.sh): builds the extension zip, installs it
  into a throwaway profile on each Blender, and runs a use line, a List and Explode/Collapse from the
  installed copy. Passes on 5.0.1, 5.1.2 and 5.2.2.
- **Shift A › CodeNodes has submenus**, one per kind of node and per stage section, like Blender's own Add
  menu. It used to be one long list that ran off a 1080p screen (found in a first-open review).
- **Every suite runs on Linux, window suites included:** tools/testing/xvfb_linux.sh makes a virtual display
  with no root, and with `GPU_BACKEND=vulkan` the windowed suites (live viewport, F12 / Ctrl+F12 key presses,
  and the new tests/test_explode_ui.py) run on the real GPU. All pass.
- **Vulkan:** `GPU_BACKEND=vulkan tools/testing/run_all_linux.sh` runs the suites on Blender's Vulkan backend
  (headless on 5.2). Every suite passes, so the GPU code compiles under Vulkan's stricter rules too.
- **The Windy Meadow** (`examples/meadow_demo.py`, docs/meadow_render.jpg): use lines, a List read by
  code and native nodes, and an exploded node, built and rendered with no window on Blender 5.2.
- Fix: with overlays hidden, the Rendered and Material Preview viewports (EEVEE) showed no live GPU nodes: it hands draw handlers
  a depth buffer of zeros, so nothing passed the depth test. CodeNodes now starts from an empty depth buffer
  there. tests/test_render_f12.py compares the view with and without the live particles, overlays hidden.
- Fix: duplicating a code node whose menus weren't built yet no longer raises.
- Fix: a command-line render (`blender -b scene.blend -a`, or bpy.ops.codenodes.render in a script) ran
  each particle source without its stages, because the node-graph sync is timer-driven and hadn't run
  in a fresh background Blender. It now runs before the frames are prepared; tests/test_cli_render.py
  checks a stage's effect is in the picture.
- Fix: in renders, a live-only particle chain's points are joined in as an instance. Join Geometry
  merging point clouds keeps only one material list (Blender 5.2), which took the material off the
  tree's own made-real points.

## 0.5.0 (development build, not released): the Galaxy, and graphs that do more than a line of nodes

- **The Galaxy scene** (`examples/galaxy_demo.py`, `examples/galaxy_scene.py`): a solar system in front
  of a spiral galaxy and a nebula, built to show reuse (one Planet Terrain node, three planets), sharing
  (one Orbits node's functions feed the planets, the asteroids' gravity and collisions, and a ring),
  mixing (GPU code and native nodes taking turns) and interaction (asteroids pulled by and bouncing off
  the planets). tests/test_galaxy.py checks all of it.
- New starters:
  - functions: **Orbits** and **Figure Eights**, with the same outputs, so either can replace the other
  - sources: **Points from Function**, **Belt**, **Ring**, **Nebula**
  - stages: **Gravity to Bodies**, **Collide with Bodies**, **Follow Body** (a warp), **Star Colours**,
    **Colour by Height**
  - **Planet Terrain** (GPU Mesh) and **Sun** (GPU Surface)
- **F12 and Ctrl+F12 render GPU nodes.** With GPU code nodes in the scene, F12, Ctrl+F12 and Render ›
  Render Image / Render Animation step the GPU for each frame, convert, then render (the GPU and the
  renderer take turns). Stills go to the Render window; animations go to the output path in its format,
  movies included. A scene without GPU nodes gets Blender's own render. tests/test_render_f12.py
  presses the real keys, and passes with a copy of a real user profile (other add-ons installed) too.
- **`uSceneTime`**: the timeline's time, which stays on the timeline's frame while the viewport
  previews a paused scene, so live particles line up with real geometry.
- Function inputs with any signature (ints, several arguments, none) are documented and used by the
  new starters.
- **Blender 5.2 LTS.** Modifier inputs (5.2 moved them from ID properties to RNA) go through
  `codenodes/mod_inputs.py`; saved node descriptions with typed socket names (`B_INT`) load on 5.2's
  typed nodes; the Galaxy finds Random Value's sockets by name.
- **Command-line and farm renders with GPU nodes (5.2+):** `blender -b scene.blend -a` renders them with
  no bake and no script. 5.2's `gpu.init()` gives background mode the GPU; CodeNodes steps every frame up
  front and swaps the meshes in as Blender renders. `bpy.ops.codenodes.render()` works in background too.
  tests/test_cli_render.py.
- **Linux and headless testing:** tests/headless.py runs the windowed suites in background Blender 5.2+;
  tools/testing/run_all_linux.sh runs the whole matrix with no display. A blank socket shape (5.0.0 in
  background mode) counts as single-value in the catalog.

## 0.4.1 (development build, not released): a crash fixed, sliders you can see, tooltips

- **Fixed a crash when switching a node's Template** (reported from the v4 demo). Rebuilding a group's
  sockets freed the old ones; an error printed afterwards asked Python for "Did you mean …?"
  suggestions, which call dir() on the (freed) Blender struct. CodeNodes now takes Blender structs off
  every error before it prints (its own reports and, while enabled, `sys.excepthook`), and never keeps
  references to nodes or sockets across a rebuild. A stress test switches templates 27 times with
  undo and redo in between.
- **The viewport keeps simulating while the timeline is paused**, so behaviour sliders show their
  effect straight away (a preference turns it off). Renders, To Geometry and the GPU Cache use the real
  frame.
- **Tooltips on every socket**: end a declaration line with a sentence in quotes; every shipped node's
  inputs and outputs are described, and so are the sockets CodeNodes adds (Edit Code, Template, Count,
  Emit From, the settings panels, To Geometry, GPU Cache, Join Particles). NODE_REFERENCE.md gains
  "What it does" columns.
- **No dark jagged line where a live surface meets a mesh** (the castle's archway): the composite pass
  reads the hit distance unfiltered instead of blending it with "no hit" across the outline.
- Demo: the firefly render setup is one **Firefly Model** node (Size, Flap Speed, Glow Strength).

## 0.4.0 (development build, not released): code-node graphs, caching and lighting

### Graphs, not just chains
- A stream wired into several stages splits into branches, each going its own way (glowing heads and
  trails from the same particles). Branches that differ only in looks and warps share one GPU
  simulation; a branch with its own behaviour after the split runs its own copy.
- **Join Particles** merges two streams: the stages after it run on both, and a To Geometry after it
  outputs both.
- One function output feeds any number of nodes in any chains (a Wind Field pushing particles and
  swaying a mesh).
- To Geometry partway along a chain outputs the stream at that point.
- Every path from a source to where its stream ends is compiled into one GPU program.

### Baking
- **GPU Cache** node: Mode (Live / Cached), Start / End, ⟳ Bake Now and ✕ Clear toggles, and a header
  that says what's cached. Frames are 16-bit floats, zlib-compressed, next to the .blend
  (`codenodes_cache/`); 20,000 particles × 48 frames = 13 MB. Cached frames play back when scrubbing and
  feed To Geometry and Render with CodeNodes.
- **Blender's own Bake node** now works after To Geometry: code nodes convert each frame before
  Blender evaluates it (frame_change_pre), so playback shows the current frame and the Bake node
  captures every frame.

### Lighting
- **Scene Lights**: the scene's lamps (up to 8) and world as a `light()` function, kept in step with
  the scene without recompiling; lamp size widens highlights as in EEVEE.
- **Material Look**: a Blender material's Principled BSDF values on particles, lit by Scene Lights.
- GPU Surfaces take **Lights** and **Material** inputs; lit that way they look close to the same
  surface made real and rendered by EEVEE.
- New declarations: `// @in material name` (a Material socket) and `// @in hidden name` (a value the
  add-on fills in, no socket).

### Looks and starters
- **Streak Look** (`@shape streak`): each particle drawn as a glowing streak along its motion.
- **Sway by Field**: a mesh stage bent by a function (grass in the wind).
- Firefly wings read as small translucent wings (a teardrop outline, bright rims, veins, a clear
  beat with a pause) and sit over the glow; the default wing size is larger.
- Galaxy: a dimmer bulge and inner disk, so the core glows instead of clipping.

### Documentation
- **docs/NODE_REFERENCE.md**: the full declaration syntax, and every node's complete code and sockets
  (type, default, range), generated from the add-on by `tools/gen_node_reference.py`;
  `tests/test_node_reference.py` fails when they disagree.

### Fixes
- Function-provider names inside a program no longer contain `__` (GLSL reserves it; NVIDIA refused
  some programs).
- Mesh stages get the random and noise helpers (`curlNoise`, `gnoise`, `rand1`...) that particles
  have, so a Wind Field can feed a mesh chain.

## 0.3.0 (development build, not released): code nodes you write, wired into chains

### A node's sockets come from its code
- `// @in float|int name default min max`, `// @in color name r g b` and
  `// @in func vec3 name(vec3 p)` become inputs; `// @out func name` and `// @out attr name` become
  outputs. `@param` still works. Sockets change as soon as the code does.
- Streams follow from the functions a node defines: `spawn` (a source, Particles out), `born` /
  `behave` / `look` (particle stages), `warp` (particles and meshes alike), `deform` (meshes).
- Socket types show what connects to what: Particles travel on Bundle sockets, functions on Closure
  sockets, meshes on Geometry sockets, per-particle attributes come out as float fields.

### Chains compile into one GPU program
- A particle source and the GPU Stage nodes wired after it (or a mesh and its stages) are stitched
  together. Each node's names get a per-node prefix, so nodes never clash, and modularity costs no
  speed (the six-node firefly chain draws at about 150 fps).
- Function sockets wire one node's function into another's input (Wind Field -> Push by Field; a GPU
  Surface's `sdf` -> Collide with Shape).
- Per-particle attributes (up to four per chain) are shared state every later node can read and
  write, and To Geometry writes them out.
- Compile errors name the node and the line in the code you wrote.
- Warps run where particles are shown and converted, never in the simulation: straighten a Bend and
  the swirl is exactly as before.

### New: GPU Stage, and the starters the examples need
- Particle stages: Wander, Rise, Gravity, Vortex, Drag, Blink, Push by Field, Collide with Shape.
- Looks: Glow Look, and Firefly Look (a glowing abdomen with a soft halo, and flapping wings).
- Warps: Bend (with an axis, stretch and twist) and Taper, on particles and meshes.
- Mesh stages: Ripple. Functions: Wind Field.
- Sources: Firefly Swarm and Spark Ball. GPU Mesh: Mesa.
- The rest of the starter library is written up as proposals in docs/GPU_NODES.md.

### Make Real is now To Geometry
- Same node, clearer name; older files are renamed when they open. Its first input follows what comes
  in (Particles or Geometry), and it writes every attribute the chain declares.

### Also
- A Bend (or any warp or deform stage) wired straight to ordinary geometry heads its own mesh chain.
- The CodeNodes Sources collection is excluded from the view layer, so the Outliner stays clean.
- The demo (`examples/gpu_demo.py`) has two scenes: Fireflies (a six-node chain; a firefly model with
  flapping wings on each point for renders, lit by `brightness`, with bloom) and Bend. It is saved at a
  window size that fits common screens, without the Spreadsheet, and every code node shows its
  template's name.
- The assistant can build chains: `code_stage` adds and wires a stage (MCP tool and skill updated).
- `update()` is optional on a particle source: without it, the chain moves particles by their
  velocity.
- tests/test_modular.py (27 checks, Blender 5.0.1 and 5.1.2).

## 0.2.0 (development build, not released): GPU nodes

### GPU code as nodes, drawn live
- **GPU Particles** are stepped by a compute shader and drawn straight from GPU memory into the
  viewport, with no copy into Blender. On an RTX A4500: 1M particles at about 190 fps, 4.2M at about
  160. The templates Galaxy, Flow and Attractor come from Myriad; `look(p)` colours them from code.
  **Emit From** spawns them on another object's evaluated surface (`emitPoint`, `emitNormal`).
- **GPU Surface** raymarches `sdf(p)` live, depth-tested against your objects, with sun, sky, soft
  shadows, ambient occlusion and fog. An optional `color(p)` colours it. New templates: Castle (from
  Aerie), Planet (Tellus-style), Saturn.
- **GPU Mesh** is new: `deform(v)` runs on every vertex of the mesh wired into the node (deform,
  displace, recolour), fed through a hidden "tap" copy of your tree. Templates: Wave, Noise Displace,
  Twist.

### Make Real
- A node (Shift A › CodeNodes › Make Real, like Realize Instances) turns the GPU node before it into
  real geometry:
  - particles become points with `velocity`, `speed`, `age` and `life`
  - surfaces become a mesh
  - GPU Mesh gives the same topology with `color` and `value`
- Its inputs: **When** (Automatic / Every Frame / When Changed / Only for Render), **Resolution** or
  **Max Points**, and which particle attributes to keep. Its header shows the cost.

### Everything on the node
- Settings are node inputs: the **Template** dropdown (switching keeps your edited code in a backup
  text), Count, Emit From, and Look / Simulation / Bounds panels.
- **✎ Edit Code**, the first input, opens the code in a pop-up Text Editor window and switches itself
  back off. Double-click or Ctrl+E does the same. Code recompiles as you type.
- The header shows the status (`Galaxy · live · 1.0M`, `⚠ line 12 …`). Tab in to see the code and
  the full status in frames. The sidebar keeps only buttons and the full error.

### Rendering
- **Render › Render Image / Animation with CodeNodes:** for each frame, the GPU steps, the result is
  made real, then that frame renders. The GPU and the renderer never overlap, so no bake is needed.
  Live-only nodes are made real just for the render.
- All GPU work goes through one guard that refuses it during any render; the tests count 0.

### Also
- Particle seeds use an integer hash (PCG). The old `sin`-based hash lined up in streaks at millions
  of particles.
- Particles are placed at reset (`update(p, 0)`), so kinematic motions like Galaxy start in shape.
- Shader push constants stay within 128 bytes, the most Vulkan guarantees.
- **Behaviour change:** a GPU Surface or GPU Particles node's own output is empty until a Make Real
  node follows it. 3D View › Add › Mesh › GPU Surface adds one when asked, and so does the
  assistant's `code_node` (`make_real`, on by default).

## 0.1.2 (development build, not released)

### Nodes first
- **3D Viewport › Add › Mesh › Code Mesh / Code Shape / Code Particles** now make an object whose
  Geometry Nodes tree holds a code node wired to the output (the code's sliders are inputs on that
  node). **Code Templates** lists every template; the old code-driven objects without nodes moved to
  **Scripted (no nodes)**, and files that use them still work.
- The 3D Viewport sidebar shows the selected object's code nodes: their inputs, **Edit Code**,
  **Show Nodes** (opens Geometry Nodes on that tree with the node selected), Live / Animate, Rebuild
  and Make Native.

### Claude, with nothing to start
- The **Assistant panel and Start button are gone.** The add-on lets assistants on this computer
  connect by itself when it's enabled (not in background Blender); Edit › Preferences › Add-ons ›
  CodeNodes › *Let assistants connect* turns it off.
- Each open Blender registers its port and token in `~/.codenodes/instances/`, so the MCP server finds
  Blender by itself and several Blenders can be open at once (ports 9877, 9878, …). On Windows a
  second Blender can no longer bind the same port.
- **Claude Code plugin** in the repo: `claude plugin marketplace add quacktheplanet/CodeNodes`, then
  `claude plugin install codenodes@codenodes`. It brings the MCP server and a `codenodes` skill.
- The MCP server is now **standard library only** (no MCP SDK to install). New tools: `code_node`
  (make or update a code node inside Geometry Nodes), `use_blender`; `status` lists every open
  Blender.

### Shapes
- `rotate x 90`, `translate z 1`, `scale z 2`, `array 3 x 0.5`: named components leave the others at
  their default. Before, one named value was applied to every axis and two failed.
- A sweep along a path that ends where it starts (a full turn with no pitch) joins into a ring with
  no end caps.
- Booleans are checked one part at a time: an empty or implausible result is an error naming the
  part, instead of a partial mesh reported as fine.

## 0.1.1 (development build, not released)

### Code nodes in Geometry Nodes
- **Add › CodeNodes** in the Geometry Nodes editor: Code Mesh (SDF), Code Shape and Code Particles,
  with starting templates (Donut, Rounded Box, Gyroid Ball, Blob; Desk Lamp, Vase; Swirl, Fountain).
  Each is a Group node whose inputs are the code's sliders and whose output is the code's geometry.
- Values typed on the node, or linked from a Value / Integer node, a reroute or the modifier's input,
  rebuild the geometry live. Editing the code adds or removes inputs to match. Shift D gives the copy
  its own code. Everything survives save and reopen.
- **Node Editor › Sidebar › CodeNodes:** Edit Code, Replace with Template, Live / Animate, Rebuild, and
  **Make Native** (a Code Mesh becomes plain Geometry Nodes through ExpressNode).
- Renders never run GPU code, now also for blocking renders (`bpy.ops.render.render`) started from
  scripts.

### First use
- The 3D Viewport sidebar explains where things live, shows which node graph made the selected object,
  and has **Open Node Graph** and a clearly labelled **Edit Code** button.
- The starter node graph makes a small Saturn instead of an unexplained blob.
- README: a "Your first five minutes" section.

## 0.1.0 (development build, not released)

The first public version. Tested on Blender 5.0.1 and 5.1.2, Windows 11, NVIDIA RTX A4500.

### Code into geometry
- **Code → Mesh:** a GLSL signed distance function, sampled on the GPU and meshed into a watertight
  quad mesh. `// @param` lines become sliders, and tuned values survive code edits. Live rebuild and
  per-frame Animate.
- **Code → Shape:** a small parametric language (profiles, paths, revolve, extrude, sweep, loft,
  booleans, bevels) that builds exact meshes with sharp edges and meaningful UVs.
- **Code → Volume:** a GLSL density written to OpenVDB, single frames or sequences.
- **Code → Particles:** your own `spawn`/`update` solver on the GPU, output as a point cloud with
  velocity, speed, age and life.
- **Node editor:** SDF Code, Combine, Transform, Offset, Mesh Output, Particles, Points Output and
  Shape nodes, compiled into one GPU program.
- Errors come back with the line number in your code instead of raising. Shader compile failures,
  slow code and oversized grids are caught before they can crash Blender or stall the GPU.

### Animation
- **Bake to Disk:** per-frame files played back by stock Geometry Nodes, so bakes render in F12, on
  machines with no GPU and without the add-on.
- **Bake to Nodes (experimental):** GLSL translated into a native Geometry Nodes network through the
  ExpressNode add-on (not public yet).

### Assistants
- `codenodes.agent`: a dict-returning surface for assistants (make, set sliders, frame, light,
  render, inspect, bake).
- An MCP server (`mcp/`) exposing it to MCP clients such as Claude Code: localhost only, token
  required, a fixed tool table with no arbitrary code execution. Works with MCP SDK 1.x and 2.x.

### Geometry Nodes
- Build, read, explain, edit and check any node tree as plain data, with a catalog read from Blender
  itself (field vs single-value sockets, menu choices).
- A library of tested capabilities: terrain (with canyon and carving), scatter, wall, wall network,
  rooms, roof, stairs, water, path/bridge, along-curve.

### Web
- `web_page`: a scene as one self-contained three.js page with sliders, every slider position baked
  to glTF.
- `web_shape`: a Code Shape as a live page that rebuilds in the browser from a JavaScript port of the
  shape language.

### Experimental
- **Buildings from a spec:** spec → floor plan → building → equipment → checks, with six assistant
  tools and 17 parametric equipment generators.
- **`geonodes/`:** node-group assets and example scenes (factory, warehouse, house) that open in
  plain Blender with no add-on.

### Known limitations
See "Known limitations" in the README.
