# CodeNodes

**Write a few lines of code in Blender and get particles, surfaces and models that update live.**

CodeNodes is a Blender add-on. It adds *code nodes* to Geometry Nodes: nodes whose behaviour you
write yourself, in a few lines, instead of wiring dozens of built-in nodes together. The code runs
on the graphics card, so a million particles or a raymarched castle redraw in the viewport as you
type. When you want ordinary Blender geometry to shade, instance or export, one node converts it.

![Night falls on the Aerie castle: fireflies glow across a plateau shaped by GPU code](docs/gpu_demo.jpg)

*The demo scene (`examples/gpu_demo.py`), rendered with F12: a flat grid shaped into a plateau by
a code node, a castle drawn from a distance function, and fireflies from a chain of six small code
nodes.*

## What is in it

CodeNodes is three tools that work together. Each has its own language, suited to its job.

| Part | You write | You get |
|---|---|---|
| **GPU code nodes** | short shader-style code (GLSL) inside Geometry Nodes | particle systems, raymarched surfaces and mesh deformers that run live on the GPU, and convert to real geometry with one node |
| **Code Shapes** | a model as text: sliders, a profile, `revolve` or `extrude` | exact, clean meshes for parts like knobs, gears and housings, with bevels, and a button that turns the shape into native Geometry Nodes |
| **ExpressNode** | a maths expression such as `sin(r * freq - t) * amp` | a tidy, native Geometry Nodes group that does that maths, with no add-on needed to open the file |

Around those:

- **An assistant can drive all of it.** A Claude plugin lets Claude build, render and look at its
  work in your open Blender. It also comes with a library of tested Geometry Nodes setups
  (terrain, walls, rooms, roofs, stairs, scatter, water) for an assistant to compose.
- **Web pages.** Code nodes, scenes with sliders and Code Shapes can all be exported as pages
  that run in a browser.
- **Nodes to Code** (experimental). An ordinary Geometry Nodes tree written as JavaScript that
  builds the same geometry in a browser or game, with a shader form, collision shapes, levels of
  detail and meshlets.

[Code Shapes](https://github.com/quacktheplanet/CodeShapes) is also its own project, usable
without Blender. CodeNodes carries a copy of it and adds the Blender side.

> **Status: early (v0.6).** Everything listed as *works* in [docs/features.md](docs/features.md)
> is covered by tests on Blender 5.0, 5.1 and 5.2: on Windows with OpenGL, and on Linux with
> OpenGL and Vulkan (including headless), all on NVIDIA GPUs. AMD, Intel and macOS haven't been
> tried yet. See the [roadmap](ROADMAP.md).

## Requirements

- **Blender 5.0 or newer.**
- **A GPU** for the live GPU features. On Blender 5.0 and 5.1 they need a Blender window, because
  background Blender (`-b`) has no GPU there, so bake first for headless renders. On 5.2 and newer,
  background Blender has a GPU, and command-line renders include GPU nodes. Shapes, Geometry Nodes and
  the web export work headless on every version.
- **To use it with Claude:** Claude Code, and Python 3.10+ on the PATH (the MCP server uses the
  standard library only: nothing to install).

## Install

1. **Get the extension zip.** Download it from the Releases page once one is published, or build it
   from a clone of this repo:

   ```
   mkdir dist
   blender --command extension build --source-dir codenodes --output-dir dist
   ```

   That writes `dist/codenodes-0.6.0.zip` (Blender needs the `dist` folder to exist first).
2. **Install it.** Edit › Preferences › Get Extensions › the ⌄ menu at the top right ›
   **Install from Disk…** › pick the zip. It's enabled straight away.

**ExpressNode** is a separate, small extension, for people who only want expressions in Geometry
Nodes: `python tools/expressnode/package_addon.py dist` builds its zip, which installs the same way.
CodeNodes uses it for *Bake to Nodes* and *Make Native*; from a clone of this repository it is found
automatically. See [expressnode/README.md](expressnode/README.md).

## A first look

After installing, try a particle effect. The full walkthrough, with pictures, is in
[docs/getting-started.md](docs/getting-started.md).

1. Select a mesh (a plane works) and open the **Geometry Nodes** editor.
2. Add **Shift A › CodeNodes › GPU Particles › Firefly Swarm** and set its **Emit From** to the
   plane.
3. Add **Particle Stages › Wander**, **Rise** and **Blink**, then **Particle Looks › Firefly
   Look**, and wire each node's **Particles** output into the next. Fireflies appear in the
   viewport.
4. Drag a slider on any node, or switch on **✎ Edit Code** to open a node's code and change it.
   The fireflies follow as you type.
5. Add **To Geometry** after the last node to get real points, then press **F12** to render.

A node's sliders and sockets come from its code. This line adds a slider called `gust`, with a
default, a range and a tooltip:

```glsl
// @in float gust 1 0 5  "How strong the gusts are"
```

To try Code Shapes instead: Add › Mesh › **Code Shape**. See
[docs/code-shapes.md](docs/code-shapes.md).

## Use it with Claude

CodeNodes comes with a Claude Code plugin: an MCP server that drives the add-on, and a skill that
teaches Claude how to use it. Two commands, once:

```
claude plugin marketplace add quacktheplanet/CodeNodes
claude plugin install codenodes@codenodes
```

Then open Blender (with the add-on installed) and ask Claude for something: *"use CodeNodes to make a
vase with a wavy rim and render it"*, or *"make a donut code node and wire three copies into a
Join"*. There's nothing to start or copy in Blender: the add-on lets assistants on this computer
connect by itself, and the MCP server finds the open Blender (or lets Claude pick one when several
are open).

- **Turning it off:** Edit › Preferences › Add-ons › CodeNodes › **Let assistants connect**.
- **Only this computer can connect.** The link listens on 127.0.0.1 and checks a random token that
  Blender writes to `~/.codenodes/` for the MCP server to read. It doesn't start in background
  (`-b`) Blender.
- **In a sandbox with no screen:** `python tools/blender_host.py` runs Blender with the add-on and
  no window, so an assistant can build, render and export where nobody has Blender open. See
  [mcp/README.md](mcp/README.md#without-a-window-and-without-an-mcp-client).
- **Fixed tool list.** The add-on answers only the names in its own tool table; there is no tool
  that runs arbitrary code in Blender.
- **Without the plugin:** any MCP client can run the server directly:
  `claude mcp add codenodes -- python path/to/CodeNodes/mcp/run_server.py`.

## Documentation

| I want to | Read |
|---|---|
| follow a first example step by step | [docs/getting-started.md](docs/getting-started.md) |
| see what bigger scenes look like | [docs/tour.md](docs/tour.md) |
| see every feature and its status | [docs/features.md](docs/features.md) |
| write GPU code nodes | [docs/GPU_NODES.md](docs/GPU_NODES.md), and every starter node in [docs/NODE_REFERENCE.md](docs/NODE_REFERENCE.md) |
| write models as text | [docs/code-shapes.md](docs/code-shapes.md) |
| compile maths to Geometry Nodes | [expressnode/README.md](expressnode/README.md) |
| drive it from an assistant | [docs/assistants.md](docs/assistants.md) |
| export web pages | [docs/web.md](docs/web.md) |
| run a Geometry Nodes tree in a browser or game | [docs/nodes-to-code.md](docs/nodes-to-code.md) |
| render animations, and know the limits | [docs/rendering.md](docs/rendering.md) |
| run the examples | [examples/README.md](examples/README.md) |

The full index is [docs/README.md](docs/README.md).

## Project layout

| Folder | What's there |
|---|---|
| `codenodes/` | the Blender extension (the part you install); `codenodes/shapes/` is the copy of Code Shapes |
| `expressnode/` | ExpressNode, the expression-to-Geometry-Nodes compiler, its own extension ([its README](expressnode/README.md)); its tests, docs, examples and tools are in the `expressnode/` folder of each |
| `mcp/` | the MCP server that connects an assistant to the extension |
| `geonodes/` | node-group assets and example scenes that need no add-on |
| `examples/` | scripts that build the demo scenes and pages |
| `web/` | standalone browser showcases |
| `docs/` | guides, reference, research notes and images; start at [docs/README.md](docs/README.md) |
| `tests/` | the test suites |
| `skills/`, `.claude-plugin/` | the Claude plugin: a skill that teaches Claude to use CodeNodes |
| `tools/` | scripts for testing, packaging and updating the copy of Code Shapes |

## Tests

`tools/testing/run_all_linux.sh <blender>` (Linux) or
`powershell -File tools/testing/run_all_cn.ps1 -Blender <blender.exe>` (Windows) runs every suite.
The individual suites are listed in [docs/testing.md](docs/testing.md).

## Licence

GPL-3.0-or-later, like Blender itself: see [LICENSE](LICENSE). That covers the add-on, ExpressNode, the
MCP server, the node-group assets and the examples.

The copy of Code Shapes in `codenodes/shapes/` is under the MIT licence, which is compatible
with the GPL: see [codenodes/shapes/LICENSE](codenodes/shapes/LICENSE).
