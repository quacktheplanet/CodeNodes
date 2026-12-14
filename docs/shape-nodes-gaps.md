# Shape to Nodes: the gaps

**Shape to Nodes** turns a Code Shape into a native Geometry Nodes modifier
([codenodes/shape_nodes.py](../codenodes/shape_nodes.py)). This is the running list of what doesn't
convert yet, or converts but comes out a little different from the add-on's own build, with
the idea for closing each one: an adapter modifier after the node one, a node group, or a
workflow. Nothing here has to be fixed before other work goes on; the list is so nothing gets
lost.

Each gap has an id. The ids under **Refused** are the ones the converter names when it says no
(`shape_nodes.GAPS`); `tests/test_shape_nodes_gaps.py` fails if one is missing here.
Status: **open** (not started), **idea** (an approach sketched, not tried), **done**.

## Refused (the converter names the line and leaves the object alone)

| id | in the code | how it could be closed | size | status |
|---|---|---|---|---|
| `path` | `path` blocks: `sweep` along a path, `helix` | Port the kernel's frames (`solids._frames`, parallel transport) to a **Repeat Zone** that walks the path points, turning the previous normal by each bend, then place the profile in each frame on a grid, as revolve does. Path sample counts come from the plan, so the topology is fixed. A quicker, inexact fallback: Curve to Mesh with Minimum Twist normals (its frames differ slightly from the kernel's). | medium | idea |
| `loft` | `loft` between profiles | **Workaround now**: write it as a `surface` (a def of u and v), which converts. To convert `loft` itself: the plan already decides how many samples each profile gets, which land on corners, and how the rings line up. In nodes, resample each profile to that count by arc length (**Sample Curve** in Length mode, one run per corner-to-corner stretch), then blend ring by ring on a grid, as `surface` does. | medium | idea |
| `shell` | `shell` (an open profile given thickness) | Offset the open outline along its normals, as `_miters` does for closed ones but with square ends, then stitch the two sides and the two ends. | small | idea |
| `part-bevel` | `bevel` on a part (before the booleans) | Geometry Nodes has no bevel node, and a modifier can't run in the middle of a tree. Options: steer people to `round`/`chamfer` in the profile (exact everywhere already); or a **two-object workflow**: the part as its own object with Shape to Nodes + Bevel modifier, used by a Boolean modifier on the main one. | large | open |
| `named-bevel` | `finish › bevel lip 0.002`, `bevel cut …`, `bevel top …` | **Adapter**: the tree writes each name as an edge attribute (`cn_tag_<name>`, as the add-on does) and one float attribute per bevel; one **Bevel modifier** per bevel after the node modifier, its *Edge Weight* set to that attribute (`BevelModifier.edge_weight`). Selector words (`top`, `vertical`, `cut`, `convex`, …) become edge-field tests in the tree. | medium | idea |
| `slider-repeat` | `repeat k teeth` where `teeth` is a slider | When the repeated lines are plain points, unroll as **one Points node** of count n × points-per-round with `k = index // points-per-round` and each line's maths in an Index Switch on `index % points-per-round`. Rounds inside the repeat follow the same pattern per point. Or a Repeat Zone appending one round per pass. | medium | idea |

## Converts, but not quite the same as the add-on

| id | what's different | how it could be closed | size | status |
|---|---|---|---|---|
| `tidy-flat` | After a boolean the add-on merges faces the cut split but left flat; nodes can't dissolve, so cut shapes have more faces (the knob: 600 vs 507). | **Adapter**: a **Decimate modifier** (Planar, angle ≈ 0.05°, delimit by material with a material per part) after the node modifier does the same dissolve. | small | idea |
| `weighted-normals` | `finish › normals weighted` (the add-on's default) isn't applied, so big flat faces next to bevels and holes shade a little soft. | **Adapter**: a **Weighted Normal modifier** after the node one (face influence, keep sharp). | small | idea |
| `uvs` | Nodes write no UVs; the kernel's wrap along revolves and extrudes, flat on caps and flat rings. | Store a `UVMap` face-corner attribute from each grid's (column, row) and planar coordinates on the caps, the kernel's rules. | small–medium | idea |
| `attributes` | No `cn_part` face attribute or `cn_tag_<name>` edge attributes, so Select › By Attribute finds nothing. | Store Named Attribute: the part index on each part before the booleans (Mesh Boolean carries attributes through), tags from the grid columns that named profile points trace. Also unlocks `named-bevel`. | small–medium | idea |
| `materials` | Parts aren't given materials, so a page's per-part colours don't carry over. | Set Material per part (one material slot per part name). Also lets the `tidy-flat` Decimate delimit by part. | small | idea |
| `planned-drops` | A point the plan dropped as redundant that a slider later turns into a real corner: the add-on keeps it, the nodes leave it out, so that corner flattens. Rare (the point has to be on a straight line at the defaults). | Emit the planned-dropped points too, and delete the ones still on a straight line with a Delete Geometry whose selection is the same collinear test, as the kernel does. | small–medium | idea |
| `runtime-errors` | Where the add-on refuses ("round doesn't fit", "radius too small to reach that point"), the nodes build something wrong without saying so. | The **Warning** node: compute the same tests as fields and raise a warning on the modifier, as the add-on would. | medium | idea |
| `round-half` | `round()` rounds halves away from zero in nodes, to even in Python and the browser: different only at exactly .5. | Build half-to-even from Floor and Compare. | small | idea |
| `code-link` | After editing the code, Shape to Nodes has to run again (it rebuilds the tree and keeps the slider values). | The source is already stored on the tree (`tree["codenodes_shape"]`): an **Update from Code** button that recompiles in place and keeps links into the group. | small | idea |
| `precision` | Nodes compute in 32-bit floats: vertices within about 1e-7 m of the add-on, noise within about 1e-6. Maths that magnifies small errors loses more: `abs(cos(a)) ** 0.5` near cos = 0 is off by about 1e-5 m (a power below 1 of something near zero). | Nothing to do for ordinary maths; write such curves the well-behaved way (`(abs(cos(a)) ** p + abs(sin(a)) ** p) ** (-1 / p)` for a superellipse, as the column example does). | — | accepted |
| `quad-start` | A `surface` quad starts its loop at a different corner in nodes (Mesh Grid's order) than in the add-on. Same vertices, same faces; but a quad that isn't flat (a twisting skin) can be split along the other diagonal when it is triangulated for rendering or export, which moves its middle by a hair. | Rotate each face's corners: not possible in stock nodes. If it ever matters, triangulate both the same way (a Triangulate node with *Beauty* in the tree, `triangulate` in the add-on), or raise the counts so the quads are flatter. | — | accepted |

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

## Adding to the list

A new refusal: add an id and its message to `GAPS` in `codenodes/shape_nodes.py`, make `check()`
report it, and add a row here; the gaps test keeps the two in step. A difference found by the
parity tests (`tests/test_shape_nodes_blender.py`): add a row under *Converts, but not quite
the same*. When something is closed, mark it **done** and say where.
