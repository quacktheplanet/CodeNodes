# Animation, baking and known limits

This page covers animation for **code objects**: a mesh, shape or particle system made directly
from code (see [code-objects.md](code-objects.md)). It also lists what CodeNodes can't do yet.

For code nodes inside Geometry Nodes, rendering is simpler: press F12. See
[GPU_NODES.md](GPU_NODES.md#rendering).

## Three ways to animate a code object

### 1. Live

Turn on **Animate** and the mesh rebuilds on every frame change. The code reads the time from
`uTime`.

Use this while you work. It is not for final renders: Blender's renderer and GPU code can't run
at the same time, and background Blender has no GPU before version 5.2.

### 2. Bake to Disk

Press **Bake to Disk** and pick a frame range. CodeNodes writes one file per frame next to your
.blend and builds a small node group that plays them back.

From then on the object is ordinary Geometry Nodes geometry. It renders with F12, on a machine
with no GPU, and without this add-on. **Remove Cache** goes back to live.

### 3. Bake to Nodes (experimental)

The code itself becomes a Geometry Nodes network: no files and no GPU, evaluated natively every
frame, with the sliders on the modifier. It needs
[ExpressNode](../expressnode/README.md), which is in this repository.

The result is checked against the GPU mesh from the same code: the same vertices, after a slider
change and on an animated frame. A rebuild takes about 8 ms at resolution 96.

- **Translates:** local variables, maths, `?:`, your own helper functions, CodeNodes' distance
  helpers (`sdSphere`, `sdBox`, `smin`, `rotateZ` and others), and `uTime` / `uFrame`.
- **Doesn't translate yet:** loops, `if` statements, and `noise3` / `fbm3`. The button says
  which line is in the way and suggests Bake to Disk.

### From Python

```python
api.bake("Blob", 1, 48)     # to disk
api.bake_to_nodes("Ring")   # to nodes
# {"ok": True, "sliders": [...]}  or
# {"ok": False, "error": "line 9: a loop...", "fallback": "bake"}
```

## Mistakes don't crash Blender

- Code that doesn't compile shows a message with the line number in *your* code.
- Code that would take too long is refused before it runs.
- A failed build leaves the object as it was.

The details are in [internals.md](internals.md#what-keeps-bad-code-from-crashing-blender).

## Known limitations

### Hardware and versions

- **Tested on NVIDIA GPUs only:** Windows (OpenGL) and Linux (OpenGL and Vulkan). AMD, Intel and
  macOS (Metal) haven't been tried.
- **Blender 5.0 and 5.1:** GPU code needs Blender with a window. Bake first for command-line
  renders. From 5.2, background Blender has a GPU.

### Rendering

- GPU nodes and Blender objects don't shadow each other.
- The live glow isn't tone-mapped in the Solid viewport, so dense glow can clip to white.

### Features

- **Code → Volume** has no node or panel yet. Use it from scripts or an assistant.
- **Code → Mesh rounds off sharp edges** and corners slightly, because it samples a grid. For
  crisp edges, use [Code Shapes](code-shapes.md).
- **Baked file paths are absolute.** Moving a .blend that has a bake breaks its playback.
- **Roofs** cover a plan's bounding box. L-shaped and T-shaped plans don't get proper roofs yet.
- **Bake to Nodes and Make Native** need the ExpressNode extension installed. From a clone of
  this repository, CodeNodes finds it by itself.
- **Experimental:** buildings from a spec, and the `geonodes/` library.

Limits specific to GPU code nodes are in [GPU_NODES.md](GPU_NODES.md#limits). Limits specific to
Code Shapes are in [code-shapes.md](code-shapes.md#known-limits-in-blender).
