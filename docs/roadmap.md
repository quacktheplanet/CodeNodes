# Code Shapes: where things stand

Written 13 December 2026, after the overnight run through the roadmap. This page says what is
built, how to land it, and everything that is still to do or could be better. It sits alongside
[shape-nodes-gaps.md](shape-nodes-gaps.md), which keeps the detailed list for the Geometry Nodes
converter, and [design.md](design.md), which proposes the foundations to build next (provenance,
UVs by construction, baking from code, a kernel that stands alone). When something here is done, move it to *Built* or delete it.

## Built

The roadmap had four layers. All four now have working pieces in every build: the Python
kernel, the browser engine (`shapes.js`, held identical to Python by `tests/test_shape_js.py`)
and native Geometry Nodes (`shape_nodes.py`, held to the add-on's mesh by
`tests/test_shape_nodes_blender.py`).

| layer | what | PR |
|---|---|---|
| language v2 | lighter geometry, edges picked by name | #1 |
| v3, web | rounds and chamfers, noise, booleans in the browser, the live page and playground | #2 |
| Shape to Nodes | Code Shapes as native Geometry Nodes | #3 |
| one repo | ExpressNode merged in with its history | #4 (onto `main`) |
| 1. curves as code | `def`, `follow`, `spline`, `repeat`; the gaps list | #5 |
| 2. dynamic lofts | `surface`: a def of (u, v) that returns a point | #6 |
| 3. finishing | `displace` (+ `refine`), `distance(part)`, bevels in nodes (Mesh Bevel), edge cleanup (tidy before bevel, the flat-face tidy and weighted normals in nodes) | #7 |
| 4. simulation | `relax` (Blur Attribute rule), `drape onto` (a cloth that settles over a part) | #7 |

Examples in `examples/shapes/`: knob, fitting, housing, pebble, gear, vase, column (a surface),
stone (displace by distance, relax, a bevelled plinth) and cloth (drape). All nine are on the
playground page.

## Landing it

The PRs are stacked: **#1 → #2 → #3 → #5 → #6 → #7**, each based on the one before. #4 is
separate and goes onto `main`.

1. Merge in that order. Each PR's diff only shows its own layer, as long as the one below it is
   merged first. GitHub retargets the next PR to `main` when its base branch merges.
2. Merging #4 (ExpressNode) will clash a little with the stack in `README.md`, `CHANGELOG.md`
   and the two test runners (`tools/testing/run_all_linux.sh`, `run_all_cn.ps1`): both sides
   add lines in the same places. Keep both sides' lines.
3. Done: `tests/test_noise_parity.py` holds CodeNodes' `noise()` and `voronoi()` equal to
   ExpressNode's reference (exactly, at 4,400 points including lattice planes).
4. Run everything: `tools/testing/run_all_linux.sh` (Linux) or `run_all_cn.ps1` (Windows). The
   OSL part of the ExpressNode suite needs `oslquery`, which wasn't available here.

### Behaviour changes in #7 to check

These change what the add-on itself builds, not only the node version. Each makes the two builds
agree and is better on its own terms, but they change existing models, so look before merging:

- **Bevels aren't clamped any more.** bmesh's clamp shrank *every* bevel in the mesh to what the
  shortest neighbouring edge allowed. One sliver from a boolean thinned them all: the knob's
  0.5 mm finish bevel came out at about 0.03 mm. Now the width is what you asked for, as the
  Mesh Bevel node gives. The risk is a bevel wider than a small feature, which overlaps
  itself; the next item keeps slivers from causing that.
- **Tidy before a finish bevel.** Vertices closer than a quarter of the narrowest bevel are
  merged first.
- **Bevel faces shade smooth.** They used to inherit the sharp mark of the corner they replaced,
  so a 2-segment round showed as facets. Weighted normals keep the flat faces beside them flat.
- **`convex` / `concave` fixed.** The fold was read from the neighbouring face's centre, which
  lands on the wrong side when that face is concave (the cap of an L). It now comes from the
  edge's direction in its face. Before the fix, `bevel concave` on an L-shaped extrude also
  picked the cap edges.
- **The flat-face tidy also drops points in the middle of straight runs**, as Blender's
  Decimate › Planar does. Nothing visible changes; there are fewer vertices.
- **Which way open parts face.** An open part is a lamp shade, a sheet, or anything with
  `cap no`. The add-on no longer lets bmesh guess its winding:
  - It keeps the kernel's.
  - An open `surface` faces along u × v, so a sheet with x = u, y = v faces up.
  - An open revolve or extrude is turned by its signed volume as it is made.

## Still to do

### Simulation (layer 4)

- **Drape is a height field.** Each vertex keeps its x and y and only moves up and down, so the
  cloth can't hang over an edge or fold. A real hanging cloth needs:
  - vertices that move in 3D;
  - edge-length constraints, which a Repeat Zone can do with Evaluate on Domain and
    Accumulate Field;
  - collision against the part, via Geometry Proximity plus an inside test.

  That version is still deterministic and slider-driven: n rounds, no timeline. It is the
  next step.
- **Drape onto one part only.** Take a list (`drape onto table, vase`). The support is then the
  highest of them.
- **Drape only straight down.** An `along x|y|z` option would cover wraps and side drapes.
- **Many rounds lift the whole cloth.** With nothing pulling down, a lot of rounds raise
  everything toward the top. A weak pull toward the starting height (gravity) would give a
  natural stopping point.
- **Growing isn't built.** Designs, best first:
  - **Differential growth on a curve or surface.** In a Repeat Zone, split long edges, push
    vertices apart where they get close (Geometry Proximity onto itself), then relax. This
    gives coral, brain and lettuce shapes. It needs an edge-split step in the kernel and the
    node graph.
  - **Branching**, by space colonisation or an L-system, kept as instances or swept curves.
    This needs `path` / `sweep` in nodes first (the `path` gap).
  - **Grow over a surface by geodesic distance**: rings or patterns that spread from a point.
- **`relax` shrinks things.** Add a volume-keeping variant (Taubin: alternate +λ and −μ
  rounds). An option to hold an open sheet's border still would also help (today use
  `strength` maths).

### Proximity

- `distance()` isn't signed: inside reads the same as outside. A signed version would allow
  blends and fillets where parts meet. The inside test could be ray parity in the kernel, and
  Raycast with a normal check in nodes.
- `distance()` only works inside `displace`. It would be useful in `relax` strength, surface
  defs and profile maths.
- `distance()` measures to the part before its bevels and booleans. The final result would
  sometimes be wanted, but the kernel would need Blender's bevel for that.
- `nearest(part)` (the closest point, or its normal) would allow snapping, and "grow toward"
  effects.

### Displacement

- Only along normals. Add vector displacement (`displace x = …, y = …, z = …`).
- `refine` splits every face. Adaptive refinement, only where the amount changes fast, would be
  lighter.
- No image-driven displacement. Nodes have Image Texture, but the kernel and browser would need
  to sample images. UVs in nodes (the `uvs` gap) come first.

### Bevels

- **Bevels picked by an `as` name, a part name, `cap`, `cut` or `join`** don't convert to nodes
  yet. The Mesh Bevel node is in place; what's missing is the edge selection. See `named-bevel`
  in the gaps list for the plan: tag attributes, part attributes, and Mesh Boolean's
  *Intersecting Edges*.
- **No clamp at all now.** A gentler clamp, per vertex and only where a bevel would overlap,
  would be safer than both the old global clamp and none. It would have to be built in both
  builds alike: bmesh only offers the global one, and the Mesh Bevel node has no clamp.
- **The browser doesn't bevel.** The playground shows parts unbevelled. Manifold has no bevel;
  a straight bevel could be added to the JS kernel for convex edges, but the node and add-on
  builds stay the truth.
- **Before Blender 5.3** (the add-on supports 5.0+):
  - A part's bevel, or a finish bevel that picks edges, doesn't convert to nodes: there is no
    Mesh Bevel node. Shape to Nodes says so.
  - A plain finish bevel still becomes a Bevel modifier, but its width doesn't follow sliders.

### Edge cleanup

- **The tidy happens later in nodes.** With a finish bevel, the add-on tidies flat faces before
  bevelling. The Decimate modifier in nodes comes after the whole tree, so bevelled corners next
  to boolean-split faces can have a few more faces in nodes. Geometry Nodes has no dissolve
  node; if Blender adds one, move the tidy into the tree.
- **Decimate doesn't know parts.** The add-on only dissolves within one part. Give each part a
  material and delimit by material (the `materials` gap).
- **The sliver weld is absolute.** The weld after each boolean is a fixed 1e-5 m. On large models
  that's too small to catch slivers; on tiny ones it could merge real detail. Making it relative
  to size is an easy change, but it needs care to keep parity.

### From the gaps list

Still open there: `path` (sweep, helix), `loft` between profiles (a `surface` converts),
`shell`, `slider-repeat`, `uvs`, `attributes`, `materials`, `planned-drops`, `runtime-errors`,
`round-half` and `code-link`. Each row has an approach.

## Could be better

- **Counts are planned at the defaults.** A slider that bends a surface or curve much more than
  its default leaves it coarse. That's why the column example sets `along 24` by hand. The
  planner could also try each slider's ends and take the most.
- **`detail` follows the finished size.** The relative tolerance is measured on the parts after
  `displace`, `relax` and `drape`, so a finishing step that changes the size also changes the
  counts upstream. Measuring the size before finishing would be steadier.
- **Distance and drape speed.** In Python, `distance()` and drape's height lookup use a
  bounding-sphere prune over every triangle. That's fine up to roughly 10k × 5k, about
  0.1–0.3 s. The browser does the same in plain loops. A BVH would make both scale; nodes are
  already fast (Blender's BVH).
- **The hem of a drape at low stiffness.** Nothing shows through any more, since each vertex
  is held up by the faces around it. But at very few rounds the cloth hangs straight down from
  the widest point, and where that skirt meets the floor its hem is a staircase (a square grid
  tracing a circle). More rounds or a finer sheet hide it; letting x and y move (a real hanging
  cloth, above) would fix it.
- **Big trees.** Every displace, relax and drape adds a handful of nodes. The "code as node
  groups" idea in the gaps list would keep large shapes readable.
- **Slow Blender tests.** The node parity suite takes several minutes. Splitting it into a
  quick set (one value per feature) and the full set would help day-to-day work.
- **One noise copy.** CodeNodes and ExpressNode each still keep a copy of the noise, held
  equal by `tests/test_noise_parity.py`; one could import the other.

## Numbers at the end of the run

| suite | checks |
|---|---|
| test_shapes, v2, v3, curves | 116, 54, 44, 27 |
| test_shapes_surface | 24 |
| test_shapes_finish (displace, distance, relax, drape) | 35 |
| test_shape_js (browser = Python) | 90 |
| test_shape_nodes_gaps | 14 |
| test_shape_nodes_blender (nodes = add-on) | 86 |
| test_shape_blender, v2, v3 | 46, 25, 15 |
| test_web, test_rpc, test_bake, test_farm, test_blender | 18, 31, 18, 10, 26 |
