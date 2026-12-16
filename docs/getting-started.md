# Getting started

This page takes you from a fresh install to a rendered particle effect, then points to one thing
to try for each of the other features. It assumes you know your way around Blender's Geometry
Nodes editor. You don't need to know any shader code yet.

Install CodeNodes first: see [Install](../README.md#install).

## Your first effect: fireflies

You will build a chain of five small nodes. The first one creates particles; each node after it
changes how they move or look.

![The Geometry Nodes workspace with a firefly chain drawn live in the viewport](gpu_workspace.jpg)

### 1. Add a particle source

1. Select a mesh. A plane works well.
2. Open the **Geometry Nodes** editor and create a new node tree for it.
3. Press **Shift A** and choose **CodeNodes › GPU Particles › Firefly Swarm**.
4. On the new node, set **Emit From** to your plane.

### 2. Add behaviours and a look

1. Press **Shift A** and add **CodeNodes › Particle Stages › Wander**, then **Rise**, then
   **Blink**.
2. Add **CodeNodes › Particle Looks › Firefly Look**.
3. Wire each node's **Particles** output into the next node's **Particles** input, in that order.

Fireflies appear in the 3D viewport: glowing, blinking, with flapping wings. They are drawn
straight from the graphics card. The first node's header reads `Firefly Swarm · live · 2.5k`, and
each node after it reads `in chain`.

### 3. Change something

Everything you can change is on the nodes. Each node's sliders come from its code.

- Drag **Wander**'s `strength` slider. The motion changes straight away, even with the timeline
  paused, because the viewport keeps simulating while you work.
- Hover over any socket for a sentence that says what it does.

### 4. Edit the code

1. Switch on **✎ Edit Code**, the first input on a node. The node's code opens in a Text Editor
   window. Double-clicking the node, or pressing **Ctrl E**, does the same.
2. Change the code. The fireflies follow as you type.
3. Add this line near the top:

   ```glsl
   // @in float gust 1 0 5  "How strong the gusts are"
   ```

   The node grows a new slider called `gust`, with a default of 1, a range of 0 to 5, and that
   sentence as its tooltip. You can now use `gust` in the code below it.

A line that starts with `// @out attr` adds an output in the same way. The full syntax is in
[GPU_NODES.md](GPU_NODES.md#writing-a-node).

If the code has a mistake, the node's header shows `⚠` and the error, with the line number in
the code you wrote. Nothing crashes; fix the line and carry on.

### 5. Turn it into geometry

What you see so far is a live picture. Other nodes can't use it, and you can't select it. One
node turns it into ordinary Blender geometry.

1. Press **Shift A** and add **CodeNodes › To Geometry** after the last node. Its header changes
   to **To Points**.
2. Wire its output into **Instance on Points**, **Set Material**, or anything else. The points
   carry `velocity` and `age`, plus each attribute the chain declares (Blink's `brightness` and
   `phase`).
3. To keep the fast live picture in the viewport and convert only when rendering, set the
   node's **When** input to *Only for Render*.

### 6. Render

Press **F12** to render a frame, or **Ctrl F12** to render the animation. The GPU nodes are
included, and no baking is needed. Animations are written to the scene's output path in its
format, movies included.

## Going further with the same scene

- **Two looks from one simulation.** Wire Blink's **Particles** output into both **Firefly Look**
  and **Streak Look**. You get glowing heads and trails, and the particles are only simulated
  once.
- **Merge two streams.** **Join Particles** takes two particle chains; every node after it acts
  on both.
- **One wind for everything.** A **Wind Field** node can push the fireflies and sway a grass
  mesh at the same time.
- **Use your scene's lights and materials.** **Scene Lights** lights code nodes with your lamps
  and world. **Material Look** brings in a Blender material.
- **Bake a simulation.** **GPU Cache** records a simulation (⟳ Bake Now) and plays it back.

[tour.md](tour.md) walks through two finished scenes that use all of these.

## Try the other features

| To try | Do this |
|---|---|
| A different particle system | Geometry Nodes › Shift A › CodeNodes › **GPU Particles › Galaxy** (or Flow, Attractor…), wired to the output; play the timeline. |
| A surface from a distance function | Shift A › CodeNodes › **GPU Surface › Castle**. Add **To Geometry** after it for a real mesh. |
| Code on every vertex of a mesh | Wire any mesh into Shift A › CodeNodes › **GPU Mesh › Wave**, then **To Geometry** for the modified mesh. |
| A model written as text | Add › Mesh › **Code Shape**. Sliders appear on the node for every `param` line. See [code-shapes.md](code-shapes.md). |
| Smoke or cloud from a density | From the Python console: `from bl_ext.user_default.codenodes import api, volume`, then `api.code_to_volume(volume.TEMPLATE, name="Smoke")`. See [code-objects.md](code-objects.md). |
| The CodeNodes node editor | Open a Node Editor and switch its type to **CodeNodes**, or use Sidebar › CodeNodes › **New Node Graph**. |
| The library without the add-on | Open anything in [`geonodes/`](../geonodes/) in plain Blender. See its README. |

## Run the example scenes

The scripts in [`examples/`](../examples/README.md) build complete scenes. They run straight from
a clone of the repository, with nothing to install.

| Scene | Command |
|---|---|
| The demo (fireflies and a castle) | `blender --factory-startup --window-geometry 0 0 1600 960 --python examples/gpu_demo.py -- out` builds `out/codenodes_demo_v3.blend` and renders it. It needs a window. |
| A village from Geometry Nodes capabilities | `blender -b --factory-startup --python examples/village_demo.py -- out` |
| A web page with sliders | `blender -b --factory-startup --python examples/web_simple.py -- courtyard.html`, then open the page in a browser. |

## Where to go next

- [GPU_NODES.md](GPU_NODES.md): how to write code nodes, in full.
- [NODE_REFERENCE.md](NODE_REFERENCE.md): every starter node, with its code and sockets.
- [features.md](features.md): everything CodeNodes does, with its status.
