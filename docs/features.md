# Everything CodeNodes does

Every feature, grouped by what it is for, with its status.

- **Works** means the feature is covered by automated tests on Blender 5.0, 5.1 and 5.2.
- **Experimental** means it runs and has tests, but its results are rough or its design may
  change.

## GPU code nodes in Geometry Nodes

Guide: [GPU_NODES.md](GPU_NODES.md).

| Feature | What it does | Status |
|---|---|---|
| **Code nodes you write** | A node's code declares its inputs (sliders, whole numbers, colours, functions) and outputs (streams, functions, per-particle attributes). The sockets follow the code as you type. | works |
| **GPU Particles** | A particle source you write, drawn live in the millions. Can emit from another object's surface. | works |
| **GPU Stage** | One step in a chain: behaviours, looks (glow, fireflies with flapping wings), warps (Bend, Taper), mesh stages, or functions for other nodes. | works |
| **GPU Surface** | A distance function raymarched live in the viewport, lit, and depth-tested against your objects. | works |
| **GPU Mesh** | Code run on every vertex of the mesh wired into it. | works |
| **Graphs of code nodes** | Streams split into branches and merge with Join Particles. One function can feed any number of nodes. Every path compiles into one GPU program. | works |
| **To Geometry** | Turns a GPU result into real geometry: points with velocity, age and the chain's attributes, or a mesh. Can run every frame, when changed, or only for renders. | works |
| **Settings on the node** | Template dropdown, counts, colours and toggles are node inputs. The header shows the status. ✎ Edit Code opens the code. | works |
| **Use lines** | Each node decides what a shared function input, such as a wind field, means to it. | works |
| **Lists** | A List node (a table you edit) and list inputs on code nodes. On Blender 5.2 these are real Geometry Nodes lists. | works |
| **Explode / Collapse** | Pull a script's constants and helper functions out onto the graph as nodes, and put them back. Code nodes also work inside node groups. | works |
| **Computed values as inputs** | Values computed by other nodes (Math, Scene Time and so on) feed code-node inputs. | works (a field is read at the origin) |

## Rendering, lighting and baking

| Feature | What it does | Status |
|---|---|---|
| **Rendering GPU nodes** | F12, Ctrl F12 and the Render menu include GPU nodes. No bake is needed. | works |
| **Scene Lights / Material Look** | Your lamps, world and Blender materials on code nodes. | works |
| **GPU Cache** | Bakes a live particle simulation to disk and plays it back. | works |
| **Bake to Disk** | Writes an animated code object to files that play back with stock nodes. Renders with no GPU and no add-on. | works |
| **Render form** | GPU Mesh code and warps compiled to native Geometry Nodes, so they render with no GPU code at all. | experimental (needs ExpressNode) |
| **Bake to Nodes** | Distance-function code becomes a Geometry Nodes network. | experimental (needs ExpressNode) |

## Code that becomes an object

Guide: [code-objects.md](code-objects.md).

| Feature | What it does | Status |
|---|---|---|
| **Code → Mesh** | A distance function becomes a watertight quad mesh, sampled on the GPU. | works |
| **Code → Volume** | A density function becomes an OpenVDB volume that renders natively. | works (from scripts only; no panel yet) |
| **CodeNodes node editor** | A separate editor where code nodes with typed sockets compile into one GPU program. | works |

## Code Shapes

Guide: [code-shapes.md](code-shapes.md).

| Feature | What it does | Status |
|---|---|---|
| **Code Shape** | A model written as text becomes an exact, constructed mesh with sharp edges, bevels and UVs. | works |
| **Shape to Nodes** | Turns a shape into a native Geometry Nodes modifier that builds the same mesh. | works (some commands don't convert yet) |

## Assistants and Geometry Nodes

Guide: [assistants.md](assistants.md).

| Feature | What it does | Status |
|---|---|---|
| **Claude plugin** | Claude builds, renders and looks at its work in your open Blender. A fixed list of tools; no arbitrary code. | works |
| **Geometry Nodes as data** | Build, explain and edit any node tree as plain data. | works |
| **Capability library** | Tested Geometry Nodes setups: terrain, scatter, walls, rooms, roofs, stairs, water, paths. | works |
| **Buildings from a spec** | A written spec becomes a floor plan, a building, equipment and a set of checks. | experimental |
| **`geonodes/` library** | Node-group assets and example scenes that open in plain Blender, with no add-on. | experimental |

## Web pages

Guide: [web.md](web.md).

| Feature | What it does | Status |
|---|---|---|
| **Live pages from code nodes** | Particle chains, GPU Surfaces and mesh chains run in a browser (WebGL2), with each node's sliders. | works |
| **Scenes with sliders** | A Geometry Nodes scene as one self-contained page. | works |
| **Live Code Shapes** | A shape rebuilds in the browser as its sliders move. | works |

## Nodes to Code

Guide: [nodes-to-code.md](nodes-to-code.md).

| Feature | What it does | Status |
|---|---|---|
| **Trees as JavaScript** | A Geometry Nodes tree as a module whose `build(params)` matches Blender's geometry. About 60 node types; the library's terrain and scatter export live. | experimental |
| **Trees as a shader** | The vertex-moving end of a tree as GLSL, with sliders as uniforms. | experimental |
| **Frozen export** | A tree with a node that can't be written yet is exported around the mesh Blender built, and the report names the node. | experimental |
| **Collision shapes** | Boxes, convex hulls, a cut-down mesh, every triangle or a heightfield, with one shape shared by every instance. An adapter for Rapier. | experimental |
| **Levels of detail** | The same mesh at several triangle budgets, as a `THREE.LOD` or plain arrays. | experimental |
| **Meshlets** | Optional clusters with bounds, culled by view and facing, in meshoptimizer's layout. | experimental |
