# Working with an AI assistant

CodeNodes is designed so that an AI assistant can drive it and check its own work.

- Every call returns plain data, never an exception, so the assistant can read an error, fix its
  code and try again.
- Errors are worded to be acted on, with line numbers and the names that do exist.
- The assistant can render and look at the result.
- There is no tool that runs arbitrary code in Blender. The add-on answers only the names in its
  own tool list.

To connect Claude, see [Use it with Claude](../README.md#use-it-with-claude). The server that
makes the connection is described in [mcp/README.md](../mcp/README.md). Any assistant that speaks
the Model Context Protocol (MCP) can use it.

## The basic loop: make, look, adjust

`codenodes.agent` is the Python module an assistant works through. The MCP tools are the same
functions under the same names.

```python
from bl_ext.user_default.codenodes import agent

agent.help()                                   # the kinds of code, the helpers, a template for each
agent.make("mesh", code, name="Ring")          # or "particles" / "volume" / "shape"
agent.set_params("Ring", radius=1.4)
agent.look_at("Ring"); agent.light("studio")   # frame it, light it
agent.render()                                 # -> {"path": "...png"} to open and look at
agent.scene()                                  # what exists, with each object's kind and sliders
agent.bake("Ring", 1, 48)
```

`look_at` and `light` exist because a render with no camera aim and no lighting comes out black,
which wastes a whole round trip.

## Building with Geometry Nodes

![A level built entirely through the tools](level_demo.jpg)

*Terrain with a canyon, a trail that becomes a bridge where it crosses, a walled courtyard that
follows the ground, a forest that keeps clear of both, and lamps along the trail. Every step was
one tool call ([`examples/level_demo.py`](../examples/level_demo.py)). It builds in under a
second.*

`codenodes.gn` lets an assistant work with ordinary Geometry Nodes in two ways: by composing
ready-made setups, and by reading and writing any node tree as data.

### A library of tested setups

Each capability is an ordinary node group with its controls as modifier sliders. The same seed
always gives the same result.

| Capability | What it does |
|---|---|
| `terrain` | rolling ground from noise, with an optional winding canyon, and rock on anything steeper than Cliff Angle |
| `scatter` | trees, rocks and props over a surface, kept off steep slopes and clear of paths and buildings |
| `wall` | a solid wall along a curve, with doorways and posts; follows uneven ground and stays vertical |
| `wall_network` | walls along every spline of a curve, joined into one solid at corners, T-junctions and crossings |
| `path_bridge` | a walkway that hugs the ground and becomes a bridge, with railings and pillars, wherever the ground falls away |
| `along_curve` | things placed beside a curve at a spacing (lamps, benches): one side, both, or alternating |
| `rooms` | a floor plan of closed outlines becomes floors, walls, a doorway between each pair of rooms, windows along outside walls, and an entrance |
| `roof` | flat, gable or hip, with an overhang; stacked after `rooms` on the same object |
| `stairs` | stairs or a ramp along a curve, between its two end heights, solid to the ground |
| `water` | a water surface along a curve. Terrain's **Carve** inputs cut a riverbed, or flatten a road, along a curve. |

```python
agent.curve("Trail", [[-9, -44, 1], [0, -8, 1.6], [12, 44, 1]])
agent.nodes_use("path_bridge", "Trail", {"Ground": "Ground", "Gap Depth": 1.2})
agent.nodes_set_inputs("Trail", {"Width": 3.0})          # later: "make it wider"

agent.curve("House", splines=[[[0, 0], [7, 0], [7, 5], [0, 5]],     # rooms share corners
                              [[7, 0], [11, 0], [11, 5], [7, 5]]], cyclic=True, smooth=False)
agent.nodes_use("rooms", "House", {"Entrance": 0})
agent.nodes_use("roof", "House", {"Style": 2})             # the next modifier: sits on the walls
```

![A village built from these capabilities](village_demo.jpg)

*A house from a three-room floor plan with a hip roof, a yard of walls on uneven ground, stairs,
and a river carved into the terrain
([`examples/village_demo.py`](../examples/village_demo.py)).*

### Any node tree, as data

```python
agent.nodes_find("distribute points")     # what exists, and exactly what it takes
agent.nodes_write(description)            # build a tree from plain data
agent.nodes_explain("MyGroup")            # an existing tree in words, in flow order
agent.nodes_edit("MyGroup", [{"op": "insert", "node": {...}, "between": {...}}])
agent.nodes_check("MyGroup")              # what came out: mesh, curves, points, instances, size
```

- **A catalog read from Blender itself.** It covers about 320 node types. For every socket it
  says whether the socket can take a field or only a single value, which is the most common way
  a node setup goes wrong. For menu sockets it lists the choices.
- **Reading and writing lose nothing.** That includes the parts that usually break: nodes whose
  sockets you add yourself (Capture Attribute, Repeat and Simulation zones, Menu and Index
  Switch), groups inside groups, and panels.
- **An edit either fully applies or does nothing.** It is tried on a copy first. It also keeps
  the group's socket identifiers, so values tuned on the modifier survive.
- **Mistakes are explained in terms of the node.** For example: *"'Value' is a field (it varies
  per element) but 'Vertices X' on 'grid' takes a single value"*, or *"'grid' has no input
  'Sise'. It has: Size, Vertices X…"*.

The same tools are MCP tools, alongside `material`, `collect`, `curve`, `light("outdoor")`,
`look_at` and `render`. An assistant can build a scene, look at it, and fix what it sees.

Out of Blender, an assistant has `render`, `web_page`, `web_shape`, `web_live` (GPU code nodes as
a live page) and `nodes_to_code`. Where nobody has Blender open (a cloud sandbox),
`tools/blender_host.py` runs one with no window; see
[mcp/README.md](../mcp/README.md#without-a-window-and-without-an-mcp-client).

`nodes_to_code` writes a tree as a JavaScript module for a browser or game, with collision
shapes, levels of detail and meshlets (experimental). See [nodes-to-code.md](nodes-to-code.md).

## Buildings from a spec (experimental)

A request such as "make me a 60 × 40 m factory floor with docks, racking, machining, two robot
cells, QA and offices" becomes a spec: spaces with areas, which spaces should be close, how
material flows, and what equipment goes where. Six tools do the rest.

```python
agent.plan_site(spec, name="Plant")      # or example="factory"; a plan, a text grid, a picture
agent.edit_plan("Plant", [{"op": "swap", "a": "QA", "b": "Offices"}])
agent.build_plan("Plant")                # walls with every door and dock cut, roof, columns, lights
agent.place_equipment("Plant")           # conveyors, fenced robot cells, rack rows, machine rows
agent.verify("Plant")                    # collisions, aisles, egress walk, reach, floating parts,
                                         # openings, mesh intersections; renders three views
agent.assets("robot_arm")                # a generator's sliders, clearances and joints
```

![The example factory](factory_demo.jpg)

Everything is built from the Geometry Nodes library above and 17 parametric generators.

This is a first version. Layouts are sensible and every check passes, but the equipment is
simple and blocky, and house plans come out boxy. How it works, and the research behind it, is
in [MODELING_RESEARCH.md](notes/MODELING_RESEARCH.md).
