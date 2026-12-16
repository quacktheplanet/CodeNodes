# Shape to Nodes: the gaps

**Shape to Nodes** turns a Code Shape into a native Geometry Nodes modifier
([codenodes/shape_nodes.py](../codenodes/shape_nodes.py)). This is the running list of what doesn't
convert yet, or converts but comes out a little different from the add-on's own build, with
the idea for closing each one: an adapter modifier after the node one, a node group, or a
workflow. Nothing here has to be fixed before other work goes on; the list is so nothing gets
lost. How Code Shapes works in Blender, and the other known limits, are in
[code-shapes.md](code-shapes.md).

Each gap has an id. The ids under **Refused** are the ones the converter names when it says no
(`shape_nodes.GAPS`); `tests/test_shape_nodes_gaps.py` fails if one is missing here.
Status: **open** (not started), **idea** (an approach sketched, not tried), **done**.

## Refused (the converter names the line and leaves the object alone)

| id | in the code | how it could be closed | size | status |
|---|---|---|---|---|
| `path` | `path` blocks: `sweep` along a path, `helix` | Port the kernel's frames (`solids._frames`, parallel transport) to a **Repeat Zone** that walks the path points, turning the previous normal by each bend, then place the profile in each frame on a grid, as revolve does. Path sample counts come from the plan, so the topology is fixed. A quicker, inexact fallback: Curve to Mesh with Minimum Twist normals (its frames differ slightly from the kernel's). | medium | idea |
| `loft` | `loft` between profiles | **Workaround now**: write it as a `surface` (a def of u and v), which converts. To convert `loft` itself: the plan already decides how many samples each profile gets, which land on corners, and how the rings line up. In nodes, resample each profile to that count by arc length (**Sample Curve** in Length mode, one run per corner-to-corner stretch), then blend ring by ring on a grid, as `surface` does. | medium | idea |
| `shell` | `shell` (an open profile given thickness) | Offset the open outline along its normals, as `_miters` does for closed ones but with square ends, then stitch the two sides and the two ends. | small | idea |
| `named-bevel` | a bevel that picks edges by an `as` name (`bevel lip 0.002`), a part name (`bevel bolts 0.001`), `cap`, `cut` or `join`. (The words nodes can test edge by edge, `all` `sharp` `vertical` `horizontal` `top` `bottom` `convex` `concave`, convert: see *Closed*.) | The Mesh Bevel node is in place; what's missing is the selection. **Names and `cap`**: store `cn_tag_<name>` edge attributes where the grids are built: a named profile point is a grid column (revolve, extrude), so the edges along that column carry the name; `cap` is the rim of a Fill Curve / Mesh Circle cap. **Part names**: store `cn_part` on each part's faces before the booleans (Mesh Boolean carries attributes through) and pick edges with a face of that part (a face attribute read on the edge domain). **`cut` / `join`**: Mesh Boolean's *Intersecting Edges* output marks exactly the rims a boolean made; store it per boolean (difference: cut, union: join). | medium | idea |
| `slider-repeat` | `repeat k teeth` where `teeth` is a slider | When the repeated lines are plain points, unroll as **one Points node** of count n × points-per-round with `k = index // points-per-round` and each line's maths in an Index Switch on `index % points-per-round`. Rounds inside the repeat follow the same pattern per point. Or a Repeat Zone appending one round per pass. | medium | idea |

## Converts, but not quite the same as the add-on

| id | what's different | how it could be closed | size | status |
|---|---|---|---|---|
| `tidy-flat` | **Adapter in place** (a Decimate › Planar modifier after the node one, the same limited dissolve the add-on runs): the examples now have the same face counts (knob 507 / 507). Left over: the add-on only dissolves between faces of the same part, the modifier doesn't know parts (fitting and housing differ by one vertex); and with a `finish › bevel` the add-on tidies *before* bevelling, the modifier comes *after* the tree, so a bevelled corner where a cut left extra flat edges can come out with a few more faces in nodes. | Delimit the Decimate by material, with a material per part (`materials`). The order can't be fixed with stock nodes (no dissolve node); if Blender adds one, move the tidy into the tree before the bevel. | small | partly done |
| `bevel-angle` | An edge that turns by almost exactly a bevel's `angle` (30° by default) can be picked in one build and not the other (64-bit maths in the add-on, 32-bit in nodes). A 3-segment bevel on a right angle makes strips that turn by exactly 30°, so a later `finish › bevel` meets this. | Nothing worth doing in code; give the later bevel an `angle` a little away from the strips' (29 or 31), or bevel with 2 or 4 segments. | — | accepted |
| `uvs` | Nodes write no UVs; the kernel's wrap along revolves and extrudes, flat on caps and flat rings. | Store a `UVMap` face-corner attribute from each grid's (column, row) and planar coordinates on the caps, the kernel's rules. | small–medium | idea |
| `attributes` | No `cn_part` face attribute or `cn_tag_<name>` edge attributes, so Select › By Attribute finds nothing. | Store Named Attribute: the part index on each part before the booleans (Mesh Boolean carries attributes through), tags from the grid columns that named profile points trace. Also unlocks the rest of `named-bevel`. | small–medium | idea |
| `materials` | Parts aren't given materials, so a shape's `color`, `roughness` and `metal` lines (and a page's per-part colours) don't carry over. The converter accepts those lines and builds the same geometry. The add-on's own build gives each such part a material (`<shape> · <part>`, from `codenodes/shape_looks.py`). | Set Material per part (one material slot per part name). Also lets the `tidy-flat` Decimate delimit by part. | small | idea |
| `planned-drops` | A point the plan dropped as redundant that a slider later turns into a real corner: the add-on keeps it, the nodes leave it out, so that corner flattens. Rare (the point has to be on a straight line at the defaults). | Emit the planned-dropped points too, and delete the ones still on a straight line with a Delete Geometry whose selection is the same collinear test, as the kernel does. | small–medium | idea |
| `runtime-errors` | Where the add-on refuses ("round doesn't fit", "radius too small to reach that point"), the nodes build something wrong without saying so. | The **Warning** node: compute the same tests as fields and raise a warning on the modifier, as the add-on would. | medium | idea |
| `round-half` | `round()` rounds halves away from zero in nodes, to even in Python and the browser: different only at exactly .5. | Build half-to-even from Floor and Compare. | small | idea |
| `code-link` | After editing the code, Shape to Nodes has to run again (it rebuilds the tree and keeps the slider values). | The source is already stored on the tree (`tree["codenodes_shape"]`): an **Update from Code** button that recompiles in place and keeps links into the group. | small | idea |
| `precision` | Nodes compute in 32-bit floats: vertices within about 1e-7 m of the add-on, noise within about 1e-6. Maths that magnifies small errors loses more: `abs(cos(a)) ** 0.5` near cos = 0 is off by about 1e-5 m (a power below 1 of something near zero). | Nothing to do for ordinary maths; write such curves the well-behaved way (`(abs(cos(a)) ** p + abs(sin(a)) ** p) ** (-1 / p)` for a superellipse, as the column example does). | — | accepted |
| `drape-edge` | A cloth vertex (or the middle of a cloth edge or face) that sits exactly under the outline of what it is draped on, to the last digit, is held up by it in the add-on and missed by the nodes' Raycast. It takes round numbers lining up: a 3 cm ball under a sheet whose grid is 7.5 mm. | Nudge the ray a hair inward, or test the outline's edges separately. Rarely worth it: a different count or size moves the coincidence away. | small | open |
| `quad-start` | A `surface` quad starts its loop at a different corner in nodes (Mesh Grid's order) than in the add-on. Same vertices, same faces; but a quad that isn't flat (a twisting skin) can be split along the other diagonal when it is triangulated for rendering or export, which moves its middle by a hair. (`distance()` is safe from this: both builds split quads along the shorter diagonal before measuring.) | Rotate each face's corners: not possible in stock nodes. If it ever matters, triangulate both the same way (a Triangulate node with *Shortest Diagonal* in the tree, the same rule in the add-on), or raise the counts so the quads are flatter. | — | accepted |

## Directions (not gaps: ways to make the node version better)

- **Code as input/output node groups.** Each `def` becomes a node group (its inputs in, its value or
  x/y/z out), each profile a group that outputs its points, each part a group that outputs its
  geometry. The tree then mirrors the code, and parts and defs can be reused and rewired by hand
  in any Geometry Nodes tree. Today everything lands in one big tree laid out by depth.
- **An escape hatch for whatever has no node version.** A part that can't convert could run as a
  CodeNodes code node inside the tree (the add-on builds it and feeds the mesh in). That needs
  the add-on installed, but it lets one shape mix native and add-on parts instead of refusing the
  whole thing.
- **Keep repeats and arrays as instances** instead of realizing them, for lighter trees and
  scatter-friendly output.
- **Plan counts across the sliders' ranges.** Counts are worked out at the defaults, so a slider
  that bends a `surface` (or a curve) much more than its default does can leave it coarse; the
  kernel and nodes agree, but both are coarse. The planner could also try each slider's ends and
  take the most. Today: give `along` / `around` (or `steps`) by hand.

## Closed

| id | what | where |
|---|---|---|
| — | `surface` (dynamic lofts): a grid placed by the def, seams and poles merged, end caps from Mesh Circle; `around` / `along` on sliders | `shape_nodes._surface`; parity in `tests/test_shape_nodes_blender.py` (*surfaces*, *column*) |
| — | `displace` (`refine` = Subdivide Mesh, normals as Blender's), `distance(part)` (Triangulate › Shortest Diagonal, then Geometry Proximity), `relax` (Blur Attribute on positions), `drape` (Raycast down onto the part, then a Repeat Zone of one Blur Attribute round and a lift back onto the support) | `shape_nodes._displace`, `_relax`, `_drape`; parity: *displace and distance*, *relax*, *drape*, *stone* |
| — | Open parts face the same way in both builds: the add-on no longer lets bmesh guess for an open part (it keeps the kernel's winding), an open `surface` looks along u x v, and an open revolve or extrude is turned by its signed volume as it's made, in nodes as in the kernel | `solids.orient_outward`, `shape_nodes._outward(open_too=)`, `shape_build.fill_mesh` |
| `part-bevel` | `bevel` on a part, before the booleans: Blender 5.2's **Mesh Bevel** node, picked by edge fields (`all` `sharp` `vertical` `horizontal` `top` `bottom` `convex` `concave`), widths and segments on sliders. Matches bmesh's bevel with no clamping, which is now what the add-on does too (see the changelog) | `shape_nodes._bevel`, `_bevel_selection`; parity: *bevels on parts* |
| — | `finish › bevel` (the same words) in the tree instead of a Bevel modifier, so its width follows sliders; both builds first merge vertices closer than a quarter of the narrowest bevel (a sliver a boolean left would make the bevel overlap itself) | parity: *finish bevel convex*, *finish bevel on the knob* |
| `weighted-normals` | the add-on's own Weighted Normal modifier settings (face area, weight 50, keep sharp), added after the node modifier; and a bevel's faces shade smooth in both builds, so the corners match to within 0.05° | `shape_nodes.attach`, `shape_build.smooth_bevels`; *weighted normals on bevelled parts*, *stone's shading* |

## Adding to the list

A new refusal: add an id and its message to `GAPS` in `codenodes/shape_nodes.py`, make `check()`
report it, and add a row here; the gaps test keeps the two in step. A difference found by the
parity tests (`tests/test_shape_nodes_blender.py`): add a row under *Converts, but not quite
the same*. When something is closed, mark it **done** and say where.
