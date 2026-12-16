# Documentation

Start with the [README](../README.md): what CodeNodes is, how to install it, and a first example.

## Using it

| Page | What it covers |
|---|---|
| [getting-started.md](getting-started.md) | A first particle effect, step by step, and one thing to try for each feature |
| [tour.md](tour.md) | Two example scenes explained: the Windy Meadow and the Galaxy |
| [features.md](features.md) | Every feature with its status |
| [GPU_NODES.md](GPU_NODES.md) | GPU code nodes in depth: the syntax, how chains compile into one GPU program, To Geometry, rendering, limits |
| [NODE_REFERENCE.md](NODE_REFERENCE.md) | Every starter node, with its code and sockets |
| [code-objects.md](code-objects.md) | Code that becomes an object directly (mesh, volume, particles), the Python API, and the CodeNodes node editor |
| [code-shapes.md](code-shapes.md) | Code Shapes in Blender: models written as text, bevels, Shape to Nodes |
| [../skills/codenodes/reference/shape-language.md](../skills/codenodes/reference/shape-language.md) | The Code Shapes language, word by word |
| [../expressnode/README.md](../expressnode/README.md) | ExpressNode: maths expressions compiled to Geometry Nodes |
| [assistants.md](assistants.md) | Driving CodeNodes from an AI assistant; Geometry Nodes built as data; buildings from a spec |
| [../mcp/README.md](../mcp/README.md) | The MCP server: its tools and its limits |
| [web.md](web.md) | Web pages: live GPU code, scenes with sliders, live Code Shapes |
| [nodes-to-code.md](nodes-to-code.md) | Nodes to Code: Geometry Nodes trees as JavaScript for browsers and games, with collision shapes, levels of detail and meshlets |
| [rendering.md](rendering.md) | Animation and baking, crash protection, known limitations |
| [../examples/README.md](../examples/README.md) | The example scripts and how to run them |
| [../geonodes/README.md](../geonodes/README.md) | The node-group library that works without the add-on |

## Working on it

| Page | What it covers |
|---|---|
| [../ROADMAP.md](../ROADMAP.md) | Where things stand, what is next, how to contribute |
| [testing.md](testing.md) | Running the test suites |
| [internals.md](internals.md) | How code nodes are built on top of Blender, and why rendering takes turns |
| [shape-nodes-gaps.md](shape-nodes-gaps.md) | What Shape to Nodes can't convert yet, and how each gap could be closed |
| [../CHANGELOG.md](../CHANGELOG.md) | Release notes |

## Background

[notes/](notes/README.md) holds working notes kept for the record: research, feasibility tests,
ExpressNode's design plans and build history, and the September 2026 roadmap. They are dated and
are not documentation of how CodeNodes works today.

The images in this folder are renders made by the example scripts and the test suites.
