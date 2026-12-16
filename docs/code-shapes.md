# Code Shapes in Blender

[Code Shapes](https://github.com/quacktheplanet/CodeShapes) is a small language for writing 3D
models as text: declare sliders, draw a 2D profile with maths, then spin, push or sweep it into
a solid. It is its own project and works without Blender. CodeNodes includes it and adds the
things only Blender can do: a live object with sliders, bevels, and conversion to native
Geometry Nodes.

```
param height  0.34  0.10 0.80   # Height of the lamp
param radius  0.14  0.03 0.40

part shade
  profile
    move  radius * 0.38, height
    curve x = radius * (0.38 + 0.62 * t)  y = height - height * 0.22 * t
  revolve
```

Every number can be maths, so the whole object is one formula. Because the mesh is built rather
than sampled on a grid, edges land exactly where the maths puts them and corners stay sharp. It
suits lamps, bottles, columns, brackets, housings and anything turned or extruded.

- **The language, word by word:**
  [shape-language.md](../skills/codenodes/reference/shape-language.md).
- **Examples:** eleven `.shape` files in [`examples/shapes/`](../examples/shapes/).

## Making a shape

- **In the interface:** Add › Mesh › **Code Shape** makes a Code Shape node on a new object. It
  starts from a desk lamp; a vase is the other starter. In an existing Geometry Nodes tree, use
  Shift A › CodeNodes › **Code Shape**. Every `param` line becomes a slider on the node, and the comment after it is
  the slider's tooltip.
- **From Python:** `api.code_to_shape(source, name="Lamp")`, then `api.set_params("Lamp", height=0.5)`.
- **From an assistant:** `agent.make("shape", source, name="Lamp")` (the MCP tool `make`).

A build happens off to the side and replaces the model only once it has worked, so a mistake
leaves the last good model in place and shows the line that is wrong.

## What the Blender build adds

- **Bevels by Blender.** `bevel` lines (on a part or under `finish`) are built with Blender's own
  bevel, which makes a rounded patch where three bevelled edges meet and can pick edges by `cap`
  and by `as` names. (The standalone Code Shapes package builds bevels too, with booleans, but
  not those two ways of picking.) A bevel rounds every sharp edge, or only the edges its names
  pick: a corner named with `as lip`, a part's name, `cut` (the rims a subtract
  left), `join`, `cap`, `vertical`, `horizontal`, `top`, `bottom`, `convex`, `concave`.
- **Booleans with Blender's exact solver**, and faces a boolean split but left flat are merged
  back into one.
- **Shading.** Normals are weighted by face area, so big flat faces stay flat next to bevels
  and holes (`normals smooth` under `finish` turns that off). Bevel faces shade smooth.
- **Attributes to select by.** Named edges are boolean edge attributes `cn_tag_<name>`, and
  every face carries `cn_part`, so they can be picked by hand (Select › By Attribute).
- **A readout** after every build, with the genus (the number of holes right through) and
  warnings about parts that float free, cut nothing or hide inside others.
- **Profile as Curve** draws the 2D outlines as a real curve object, which is far easier to
  judge by eye than a column of numbers.

## Shape to Nodes

**Shape to Nodes** (on the Code Shape panel, `api.shape_to_nodes(name)`, or the MCP tool
`shape_to_nodes`) turns a shape into an ordinary Geometry Nodes modifier. Each `param` becomes a
modifier input with its range, the maths becomes Math nodes, and stock nodes build the mesh every
time Blender evaluates it. The file then opens, edits, animates and renders without CodeNodes,
and the object can be instanced and scattered like any other.

It is the same mesh the add-on builds: the same vertices, faces and volume.

- **Converts:** profiles with rounds, arcs and curves; `def`, `follow`, `spline` and fixed-count
  `repeat`; `revolve` and `extrude`; `surface`, with counts on sliders; transforms, arrays and
  mirrors; booleans; `displace` (with `refine`, `distance` and `signed_distance`), `relax` (plain and `keep size`) and `drape` (onto one part or several);
  `noise()` and `voronoi()`; bevels that pick edges with `all`, `sharp`, `vertical`,
  `horizontal`, `top`, `bottom`, `convex` or `concave` (as Mesh Bevel nodes, Blender 5.3+).
- **Doesn't convert yet:** paths (`sweep`, `helix`), `loft` between profiles (write it as a
  `surface`), `shell`, `repeat` counts that follow a slider, and bevels picked by an `as` name,
  a part name, `cap`, `cut` or `join`. Converting says which line is in the way and leaves the
  object alone.

[shape-nodes-gaps.md](shape-nodes-gaps.md) keeps the list of gaps, with an idea for closing
each one.

## A shape as a web page

`agent.web_shape("lamp.html", object="Lamp")` writes a page that rebuilds the shape in the
browser as its sliders move. See [web.md](web.md#code-shapes-rebuilt-in-the-browser).

## The copy inside CodeNodes

A Blender add-on has to carry everything it needs, so CodeNodes ships a copy of Code Shapes,
pinned to one commit:

| here | is a copy of |
|---|---|
| `codenodes/shapes/` | the `codeshapes` Python package and its browser build, `shapes.js` |
| `examples/shapes/` | the example `.shape` files |
| `skills/codenodes/reference/shape-language.md` | the language reference |
| `codenodes/shapes/LICENSE` | Code Shapes' licence |

Code Shapes is under the MIT licence; CodeNodes as a whole is GPL-3.0-or-later. The two fit
together: MIT code may be included in a GPL project, as long as its notice stays with it.

**Don't edit these here.** Change the language in the Code Shapes repository, where its tests
are, then run `python tools/sync_codeshapes.py /path/to/CodeShapes`. That copies the files and
records the commit and a checksum of each file in `codenodes/shapes/VENDORED.json`.
`tests/test_shapes_vendored.py` fails if a copy no longer matches its record.

What belongs to CodeNodes is the Blender side: `codenodes/shape_build.py` (shapes as Blender
objects, bevels) and `codenodes/shape_nodes.py` (Shape to Nodes), with their tests.

## Known limits in Blender

- **Bevels have no clamp.** Blender's own clamp shrank every bevel in the mesh to what the
  shortest neighbouring edge allowed, so one sliver from a boolean thinned them all. Now the
  width is what you asked for, and vertices closer than a quarter of the narrowest bevel are
  merged first. A bevel wider than a small feature can still overlap itself.
- **Before Blender 5.3** there is no Mesh Bevel node. A part's bevel, or a finish bevel that
  picks edges, doesn't convert to nodes there; a plain finish bevel becomes a Bevel modifier
  whose width doesn't follow sliders.
- **The node version of a cut shape can have a few more faces.** The add-on tidies flat faces
  before bevelling; in nodes the tidy is a Decimate modifier after the whole tree, and it
  doesn't know which part a face belongs to.
- **The sliver weld is a fixed 0.01 mm.** On large models that is too small to catch slivers
  after a boolean; on tiny ones it could merge real detail.
- **Big node trees.** Every displace, relax and drape adds a handful of nodes, so large shapes
  convert to large trees.
- **`color`, `roughness` and `metal` are accepted but not applied.** The add-on builds the same
  geometry and gives the object no material from them yet.
- **Two copies of the noise.** Code Shapes and ExpressNode each define the same noise;
  `tests/test_noise_parity.py` holds them equal.
