# Code Shapes: design foundations

Written 14 December 2026. Status: **proposal**, with one part tested by experiment.

[roadmap.md](roadmap.md) lists features. This page is about what sits under them: the few
decisions that, made well, mean we stop fixing gaps one at a time. It covers what other tools do,
what our open gaps have in common, four foundations to build on, and the order to build them.

## The goal

**The code is the model.** A Code Shape file should be enough to produce a finished asset:
geometry, UVs, materials, normal maps, at whatever level of detail the destination needs. No
manual unwrap, no cage, no bake setup.

**Blender is the best host, not a requirement.** Blender users get live sliders and native
Geometry Nodes. Someone who has never opened Blender gets the same model from a web page or a
command line, and takes it to a game engine, a printer or another 3D app.

## How others do it

| problem | how it's done elsewhere | what we take from it |
|---|---|---|
| **Geometry kernel** | Three families. Mesh booleans (OpenSCAD, Manifold): fast and robust, but a mesh forgets how it was made. Exact surfaces (CadQuery and build123d on OpenCascade): every face keeps its maths, so fillets and UV-like parameters are natural, but the kernel is heavy and booleans can fail. Distance fields (libfive, Womp): blends are trivial, but sharp edges and UVs are hard. | Stay on meshes with Manifold, but keep what exact-surface kernels keep: where each face came from. See foundation 1. |
| **Keeping track of faces** | Manifold carries any number of per-vertex values through its operations and interpolates them, and reports which input each output triangle came from. FreeCAD spent years on the "topological naming problem" (a face's name changing after an edit broke later steps); version 1.0 shipped an algorithm that derives stable names from history. | Names and attributes must come from history, never from index order. Manifold already gives us the plumbing. |
| **UVs** | Automatic unwrappers work in three steps: cut the mesh into charts, flatten each chart, pack the charts. xatlas is the common open library (used by Godot; it can also pack charts you already have). Blender 4.3 added a "Minimum Stretch" method (the SLIM algorithm) that flattens with less distortion. Research such as PartUV (SIGGRAPH Asia 2025) uses a learned sense of an object's parts to choose fewer, more sensible charts. | All of these guess at structure from a finished mesh. We don't have to guess: the code says what the parts and surfaces are. Use the algorithms only where we have no history. |
| **Normal maps** | A baker shoots rays from the low-poly mesh along its normals to find the high-poly mesh. A cage steers the rays; matching by mesh name stops parts bleeding into each other. Most of the craft is managing those rays. | The rays exist because the two meshes are unrelated. Ours come from the same code. See foundation 3. |
| **Portable result** | glTF 2.0 is the common delivery format: PBR materials and tangent-space normal maps, with MikkTSpace as the default way to compute tangents when a file doesn't include them. | Export glTF with UVs, normals, tangents and maps. Compute tangents the MikkTSpace way so any viewer agrees. |
| **One tool, many hosts** | Houdini Engine: a small API a host plugin calls. The host sends parameter values; the engine computes and returns geometry. The asset file is the same everywhere. | The same shape: one kernel, a thin plugin per host. |

Sources are listed at the end.

## What our gaps have in common

Two patterns show up when reading the [gaps list](shape-nodes-gaps.md) and the roadmap together.

**The kernel knows things and throws them away.** Bevels picked by name, UVs, per-part
attributes, materials, the tidy step that needs to know parts, hand edits that should survive a
rebuild: each is on the list as a separate gap with a separate fix. They are one gap. At the
moment a face is made, the kernel knows which part it belongs to, which command made it and
where on that command's surface it sits. Little of that reaches the output: face IDs survive
booleans, named edges survive on the add-on route, and the rest is re-derived by each build or
lost.

**Every feature is written three times.** Python, JavaScript and Geometry Nodes are separate
hand-written implementations held together by parity tests. That has worked, and the tests are
valuable. But the cost of each new feature is tripled, and Geometry Nodes ends up steering
language design, because a feature that can't be done with stock nodes becomes a "gap".

## Four foundations

### 1. Provenance is data

Every face, edge and vertex carries where it came from, as ordinary attributes:

- **part**: which part it belongs to;
- **source**: which command made it (this revolve, that cap, that boolean cut), with a stable ID
  that comes from the code's structure, not from index order;
- **surface coordinates**: its (u, v) on that command's surface (around and along for a revolve
  or surface, outline and depth for an extrude, flat coordinates on a cap);
- **names**: `as` names from profiles and paths.

Every operation must pass these through: transforms trivially, `refine` and bevels by
interpolation, booleans through Manifold's per-vertex properties and triangle origins.

Everything else then reads from this one layer:

| need | how it reads provenance |
|---|---|
| bevel by name, part, `cap`, `cut`, `join` | select edges by attribute |
| materials | assign by part or source |
| UVs | surface coordinates per source (foundation 2) |
| normal-map baking | each low-poly texel knows which surface it sits on (foundation 3) |
| flat-face tidy that respects parts | delimit by part |
| hand edits that survive rebuilds | store edits against provenance, not vertex numbers |
| Geometry Nodes | the same attributes, stored with Store Named Attribute |

### 2. UVs by construction, algorithms as the fallback

Artists struggle with UVs because a finished mesh doesn't say where to cut. The code does.

- **Charts** are the surfaces the code made: a revolve's wall, each cap, each side of an
  extrude, a `surface`. Each already has natural (u, v) from foundation 1.
- **Seams** fall on edges that are already hard: where surfaces meet, where parts meet, where a
  boolean cut. That is where an artist would put them.
- **Even texel density**: scale each chart to its real size (arc lengths are known).
- **Packing**: hand the charts to a packer (xatlas has a pack-only mode).
- **Check, don't hope**: measure each chart's stretch. A chart that stretches too much (a
  heavily displaced or tapered surface) is relaxed or split.
- **Fallback**: a mesh with no history (an imported hand-made asset) goes through a full
  automatic unwrap. That path can adopt better algorithms as they arrive without changing
  anything else.

Texture that is a function of 3D position needs no UVs at all. UVs matter only when maps are
written to images, which is exactly when they can be generated without anyone looking at them.

### 3. Detail is a function, realised at the level the destination needs

`displace`, a bevel's round, colour and roughness are all functions over the surface. The same
function can be delivered three ways:

- **as geometry** (what `displace` does today): for close-ups and 3D printing;
- **as maps** (normal, height, ambient occlusion, colour, roughness): for games and the web;
- **as shader code**: for renderers. ExpressNode already compiles expressions to Geometry Nodes,
  OSL, GLSL and WGSL.

**Normal maps without a cage.** For each texel: find its point on the low-poly surface (known
from the UVs), evaluate the detailed surface there from the code, take its normal, and write it
in the low-poly mesh's tangent frame. No high-poly mesh is built, and no rays are cast.

**One rule decides geometry versus map.** `detail` already sets a tolerance for curves. Extend
it: features larger than the tolerance become geometry, smaller ones go to the map. A game
export and a print export are then the same file at two settings.

**Limits to design for, honestly:**

- A normal map never changes the silhouette. Large displacement must stay geometry; the
  tolerance rule handles this.
- Detail that isn't a height over the surface (a bevel's round, a small boolean cut) needs its
  own handling. A bevel's profile is known, so its normals can be written directly. For
  anything else, fall back to ray baking, but restricted to faces with matching provenance.
  That removes the ambiguity cages exist to solve.
- Tangents must match what viewers compute (MikkTSpace), or shading shows seams.

### 4. One definition, many hosts

- **A spec and a conformance suite.** The language reference becomes the spec. The parity tests
  become data: shape files plus expected results that any implementation must reproduce.
- **A kernel that stands alone**: installable for Python and JavaScript, with a command line
  (`codeshapes build knob.shape --gltf`). It exports glTF (with UVs, tangents and maps), plus
  STL/3MF for printing and OBJ.
- **Thin hosts**: the Blender add-on, the web playground, and later game-engine importers. Each
  sends parameter values and receives the mesh and maps.
- **Geometry Nodes becomes one backend among several.** A feature is designed for the kernel
  first. If stock nodes can do it, Shape to Nodes converts it. If not, the Blender add-on still
  builds it through the kernel, so Blender users are never blocked and the language isn't held
  back.
- **One core, eventually.** Three hand-written implementations won't scale to this plan. The
  likely answer is a single compiled core (Rust or C++, as Manifold and xatlas are) that runs
  natively and in the browser. That is a large step, so it comes after the spec and conformance
  suite exist to make it safe. Until then, new kernel features go into Python first and are
  ported only once their design has settled.

### Bridging with hand-made assets

With the foundations in place this needs no special machinery:

- A hand-made mesh is a part whose provenance says "imported". It keeps its own UVs, and takes
  part in booleans, `distance()`, `drape` and bevels like any other part.
- Code can run on top of a hand-made mesh (displace, bevel, drape) without destroying it.
- Hand edits to a code-made mesh are stored against provenance and re-applied after a rebuild.
- Curves drawn by hand can stand in for `profile` and `path`.

## The experiment: a normal map from code

To check foundation 3 before building on it, `examples/experiments/normal_map_from_code.py`
bakes a normal map directly from a shape's code and writes glTF files. It uses the kernel's own
evaluator and nothing from Blender.

| | triangles | file |
|---|---|---|
| low-poly mesh | 1,024 | 26 KB |
| low-poly mesh + baked normal map (1024 × 512) | 1,024 | 976 KB |
| real displaced geometry | 261,120 | 6.1 MB |

![Left: the low-poly mesh. Middle: the same mesh with the normal map baked from code. Right: the real displaced geometry.](images/normal-map-from-code.png)

The bake took 4.4 seconds in plain numpy on one core. Blender was used only as an independent
viewer: it imported the three files and rendered them side by side. The low-poly mesh with the
map shows the same surface detail as the real geometry; only the outline stays smooth, as
expected.

What the experiment does **not** cover: more than one surface, booleans, packing several charts,
MikkTSpace tangents (it writes its own tangents into the file), and detail that isn't a height
function. Those are the real work of step 3 below.

## Proposed order

1. **Provenance layer** in the kernel, through every operation including booleans. This alone
   closes `named-bevel`, `attributes` and `materials`, and it is the base for everything after.
2. **UVs by construction** and a **standalone glTF export** with tangents and materials; the
   command line and installable packages.
3. **Baking from code**: normal, height, occlusion, colour and roughness maps; the tolerance rule
   for geometry versus map; chart packing.
4. **Materials as code**: colour and roughness as functions; a noise that gives identical
   results in shaders, so per-pixel detail matches the geometry.
5. **Hand-made assets**: meshes as parts, automatic unwrap as the fallback, edits that survive
   rebuilds.
6. **The single core**, once the spec and conformance suite are in place.

Geometry Nodes support follows each step where stock nodes allow.

## Open questions

- **Licence.** CodeNodes is GPL-3.0, as Blender add-ons are. If the kernel is to be embedded in
  web apps and other tools, its licence decides who can use it. The kernel doesn't depend on
  Blender, so this is the owner's choice to make; it's worth deciding before publishing
  packages. (This isn't legal advice.)
- **Which core language**, and when. Rust and C++ both reach native and the browser.
- **Triangles or n-gons for export.** Tangents are defined on triangles; our meshes keep quads
  and n-gons. Export needs one fixed triangulation used for both baking and delivery.
- **Texel budget.** How the code states resolution: per shape, per part, or as real-world
  density (texels per centimetre).
- **How far to take learned methods.** Part-aware unwrapping matters for imported meshes only;
  worth revisiting once the fallback path exists.

## Sources

- Manifold: vertex properties and input tracking: https://manifoldcad.org/docs/jsuser/classes/Manifold.html and https://manifoldcad.org/docs/html/structmanifold_1_1_mesh_g_l_p.html
- FreeCAD: the topological naming problem: https://wiki.freecad.org/Topological_naming_problem/en
- xatlas: charts, parameterisation, packing: https://github.com/jpcy/xatlas
- Blender 4.3 release notes, "Minimum Stretch" (SLIM): https://developer.blender.org/docs/release_notes/4.3/modeling/
- PartUV: Part-Based UV Unwrapping of 3D Meshes (SIGGRAPH Asia 2025): https://arxiv.org/abs/2511.16659
- Substance 3D bakers: rays, cages, matching by name: https://helpx.adobe.com/substance-3d-bake/common-issues/seam-visible-on-every-face.html and https://helpx.adobe.com/substance-3d-bake/features/matching-by-name.html
- glTF 2.0 specification: https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html
- Houdini Engine overview: https://www.sidefx.com/docs/hengine/_h_a_p_i__overview.html
