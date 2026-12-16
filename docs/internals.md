# How CodeNodes works inside

This page is for people changing CodeNodes, or wondering why it behaves as it does. It explains
how code nodes are built on top of Blender, and the constraints behind a few design choices. To
*use* code nodes, read [GPU_NODES.md](GPU_NODES.md) instead.

## A code node is a group node

Blender doesn't let add-ons define new node types inside Geometry Nodes. So a code node is an
ordinary **Group node**, and its sockets are the group's inputs and outputs. CodeNodes rebuilds
the group's interface whenever the code's declarations change.

- Each node you add, or duplicate with Shift D, gets its own code.
- A value that arrives through a link is followed back to a Value or Integer node, a reroute, or
  the modifier's own input.
- A value computed by other nodes (Math, Scene Time and so on) is evaluated by a hidden helper
  object and read back, frame by frame. This is why a field is read at the origin: the helper
  evaluates it on a single point.
- A declaration `// @in hidden name` makes a value the add-on fills in itself, with no socket.
  Scene Lights uses these for the lamp data.
- Buttons can't be placed on a group node, so **✎ Edit Code**, **⟳ Bake Now** and **✕ Clear**
  are toggles that switch themselves back off.

## From a graph to GPU programs

CodeNodes turns a graph into *pipelines*. A pipeline is one path from a source to where a stream
ends: either a node nothing continues from (drawn live) or a node wired into To Geometry
(converted there). Each pipeline compiles into one GPU program.

- Each node's functions, constants and sliders get a per-node prefix, so names never clash. A
  function wired into several nodes is included once per program.
- Branches that share a source and the same behaviour stages share one simulation. The first
  path keeps the source node's own object. Each extra branch gets a hidden object in the
  "CodeNodes Sources" collection, named `source › last stage`.
- That collection is excluded from the view layer, so the helper objects stay out of the way.
  Object Info can still read them.
- Shaders keep their push constants within the 128 bytes that Vulkan guarantees.

## How a mesh chain gets its mesh

Blender can't hand a node's incoming geometry to Python. So for a mesh chain, CodeNodes keeps a
hidden "tap": an object whose Geometry Nodes are a trimmed copy of your tree, ending at the
chain's Mesh input. The tap is kept in step with your tree automatically.

This is why a modifier stacked *before* the Geometry Nodes modifier isn't seen by a mesh chain:
the tap evaluates the tree, not the modifier stack.

## How live surfaces meet meshes

A live GPU Surface is raymarched at its Live Resolution and scaled up to the viewport. Its depth
is read unfiltered, so the surface meets Blender's own objects without a dark fringe.

![A castle gate against a Blender mesh, before and after depth was read unfiltered](archway_before_after.jpg)

## Why rendering takes turns

Running GPU code while Blender's renderer works crashes Blender. Blender also runs its render
handlers (`render_init`, and `frame_change_pre` during an animation render) on the render job's
thread, where GPU work is not allowed. A render handler therefore can't step the simulation.

Instead, CodeNodes adds F12 and Ctrl F12 to the Screen key map and takes the Render menu's first
two items, calling its own operator, `codenodes.render_auto`. For each frame, on Blender's main
thread, it:

1. steps every GPU chain to that frame;
2. converts it (chains without To Geometry are converted just for the render);
3. renders that one frame and waits for it.

CodeNodes refuses all GPU work while any final render runs. An animation in a movie format is
rendered as frames and then encoded with Blender's own movie writer.

**Command-line renders** work differently, because once the first frame has rendered, Python
can't use the GPU again until the render ends. When a background render starts on Blender 5.2 or
newer, CodeNodes steps every frame of the range on the GPU first, converts each, and keeps the
results as meshes. It then swaps each frame's meshes in as Blender renders it.

**Blender's Bake node** captures code nodes because CodeNodes converts each frame in a
`frame_change_pre` handler, before Blender evaluates it. A script that bakes should refresh the
object afterwards with `obj.update_tag()`; Blender's interface does that itself.

## What keeps bad code from crashing Blender

- A shader that doesn't compile is reported as a message. The driver's log is captured and
  mapped back to the line numbers of the code the user wrote.
- For code that becomes a mesh, the GPU only samples the grid; the meshing is done in numpy. One
  slice is timed first, and code that would take too long is refused before it can stall the
  GPU. Work runs in short slabs.
- Resolution (8 to 512), memory (1 GiB) and texture size are checked before anything runs.
- A new mesh is built on the side and swapped in only when everything succeeded. A failed build
  leaves the object as it was. Materials and modifiers carry over, and old mesh data is freed.
- Rebuilding a node never keeps Python references to Blender data across the rebuild. Users are
  saved and found again by name.
- Before an error is printed, Blender structs are taken off it. Python's "Did you mean …?"
  suggestion calls `dir()` on them, which crashes Blender when the struct has just been freed.

## The GPU Cache format

Each frame is stored as position, velocity, age, life and each attribute, as 16-bit floats,
compressed with zlib. That comes to about 14 bytes per particle per frame. Positions stay within
1 mm of the live simulation. Files are written next to the .blend in
`codenodes_cache/<source>/`, or in Blender's temporary folder until the file is saved.

## Differences between Blender versions

Blender 5.0, 5.1 and 5.2 all have what CodeNodes needs: compute shaders, image load and store,
Menu, Bundle and Closure sockets, and node frames that show text.

Blender 5.2 changed three things that CodeNodes handles:

- **Modifier inputs** moved from ID properties (`mod["Socket_2"]`) to RNA
  (`mod.properties.inputs.Socket_2.value`). `codenodes/mod_inputs.py` accepts the old keys on
  every version.
- **Typed nodes** (Compare, Random Value, Switch and others) show only the current type's
  sockets, named without the type, so `B_INT` became `B`. Saved node descriptions still load: a
  missing typed identifier falls back to the plain one.
- **Background mode has a GPU** (`gpu.init()`), so most GPU test suites and command-line renders
  run without a window. See `tests/headless.py` and `tools/testing/run_all_linux.sh`.

## Code Shapes

The Code Shapes language is a pinned copy of a separate project. How the copy is kept, and which
files belong to CodeNodes, is in
[code-shapes.md](code-shapes.md#the-copy-inside-codenodes).
