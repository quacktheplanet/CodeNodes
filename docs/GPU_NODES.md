# GPU code nodes

A code node is a node you write. It sits in a Geometry Nodes tree like any other node, but its
behaviour is a few lines of code that run on the graphics card. The code also declares the node's
inputs and outputs, so the sockets follow what you type.

You can wire code nodes together: split a particle stream, merge two, or feed one function to
many nodes. CodeNodes compiles every path through the graph into a single GPU program, so
breaking an effect into small nodes costs no speed.

**One rule to remember:** code nodes run and draw on the GPU, live in the viewport. To get
ordinary Blender geometry, add a **To Geometry** node where you want it. Nothing adds one for
you.

New here? Start with [getting-started.md](getting-started.md). Every starter node, with its
complete code, is in [NODE_REFERENCE.md](NODE_REFERENCE.md).

## The nodes

**Shift A › CodeNodes** in the Geometry Nodes editor offers these. 3D View › Add › Mesh makes
the same nodes on a new object.

| Node | What it does | Starters |
|---|---|---|
| **GPU Particles** | A particle source you write: `spawn(p)`, and optionally `update(p, dt)` | Galaxy, Flow, Attractor, Swirl, Fountain, Firefly Swarm, Spark Ball, Points from Function, Belt, Ring, Nebula |
| **GPU Stage** | One step in a chain: what particles do, how they look, a warp, a mesh deform, or functions for other nodes | listed below |
| **GPU Surface (SDF)** | A shape from a distance function (`float sdf(vec3 p)`), raymarched | Castle, Planet, Saturn, Sun, Donut, Rounded Box, Gyroid Ball, Blob |
| **GPU Mesh** | Code run on every vertex of the mesh wired into it (`void deform(inout Vertex v)`) | Wave, Noise Displace, Mesa, Planet Terrain, Twist |
| **Join Particles** | Merges two particle streams; the stages after it apply to both | — |
| **GPU Cache** | Bakes the simulation passing through it and plays it back | — |
| **To Geometry** | Turns the GPU node or chain before it into real geometry | — |
| **Code Shape** | A model written as text; real geometry straight away (see [code-shapes.md](code-shapes.md)) | Desk Lamp, Vase |

The GPU Stage starters, by menu section:

- **Particle stages** (what particles do): Wander, Rise, Gravity, Vortex, Drag, Blink, Push by
  Field, Collide with Shape, Gravity to Bodies, Collide with Bodies
- **Particle looks** (how they are drawn live): Glow Look, Firefly Look, Streak Look (trails),
  Material Look (a Blender material, lit by the scene), Star Colours (a `temp` attribute and its
  blackbody colour)
- **Warps** (for particles and meshes alike): Bend, Taper, Follow Body (carries things along with
  a moving body)
- **Mesh stages:** Ripple, Sway by Field, Colour by Height
- **Functions** for other nodes: Wind Field, Orbits, and Figure Eights (the last two have the
  same four outputs, so either can replace the other)
- **Lighting:** Scene Lights

## Writing a node

A node's sockets come from comment lines at the top of its code.

```glsl
// Push by Field: a force from a function wired into 'field'
// @in  func  vec3 field(vec3 p)        a function input: wire a function in, then call field(p)
// @in  float amount 1.0 0.0 10.0       a slider (min and max are optional)
// @in  int   steps 2 1 8               a whole number
// @in  color tint 1.0 0.6 0.2          a colour
// @out attr  heat 0.0                  a per-particle value later nodes can read and write
// @out func  force                     your function `force` becomes an output socket
void behave(inout Particle p, float dt) {
  p.velocity += field(p.position) * amount * dt;
  p.heat = length(p.velocity);
}
vec3 force(vec3 q) { return -q * amount; }
```

That node gets five inputs (a Particles stream, `field`, `amount`, `steps` and `tint`) and three
outputs (the Particles stream, `heat` and `force`). The sockets change as soon as you edit the
code.

### Declarations

| Line | Meaning |
|---|---|
| `@in float name default [min max]` | a slider |
| `@in int name default [min max]` | a whole number |
| `@in color name r g b` | a colour socket; inside the code it is a `vec3` |
| `@in func RET name(ARGS) [= value]` | a function input. Wire another node's function output into it, then call it by name. With nothing wired in, it returns zero, or the value after `=`. |
| `@in material name` | a Material socket. Its values arrive as `name_base`, `name_roughness`, `name_metallic`, `name_emit` and `name_alpha`. |
| `@out func name` | one of your functions becomes an output socket |
| `@out attr name [default]` | a per-particle value. Every later node can read and write `p.name`. It is also a field output on the node, and To Geometry writes it as an attribute. Up to four per chain. |
| `@shape point\|glow\|firefly` | how a look node draws each particle |

`// @param name default min max` also works; it means `@in float`.

End a declaration with a sentence in quotes and it becomes that socket's tooltip. The code's
first comment line is the node's description:

```glsl
// Wander: lazy curl-noise drifting, like insects on a summer evening.
// @in float calm 0.92 0.0 0.999  "How smoothly they turn: higher = lazier, smoother paths"
```

![A socket's tooltip](tooltip.png)

### Which functions make which node

What a node does follows from the functions its code defines.

| The code defines | The node has | What it is for |
|---|---|---|
| `void spawn(inout Particle p)` | Particles out | a source: where particles are born |
| `void update(inout Particle p, float dt)` | (on a source) | the source moves its own particles; optional |
| `void born(inout Particle p)` | Particles in and out | runs once when a particle is born or reborn, for example to set an attribute |
| `void behave(inout Particle p, float dt)` | Particles in and out | runs every step: change the velocity, and the chain moves the particle |
| `vec4 look(Particle p)` | Particles in and out | how it is drawn live: colour and alpha |
| `vec3 warp(vec3 q)` | Particles **and** Mesh in and out | where things are *shown*: bends particles and meshes alike |
| `void deform(inout Vertex v)` | Mesh in and out | changes each vertex of a mesh |
| `float sdf(vec3 p)` | an `sdf` function output | a GPU Surface; can be wired into Collide with Shape |

A `Particle` carries `position`, `velocity`, `age`, `life` and a per-particle `seed`.

### Functions as inputs and outputs

A function can take whole numbers, several arguments, or none. The Orbits node declares
`vec3 planetPos(int i, float t)`, `float planetRadius(int i)` and `int planetCount()`. A node
that wants one of them writes `// @in func vec3 bodyPos(int i, float t)` and calls `bodyPos`.

One function output can feed any number of nodes. Each compiled program includes it once.

### Time

- `uTime` is the simulation's time in seconds. While the viewport previews a paused scene, it
  runs ahead of the timeline.
- `uSceneTime` is the timeline's time. Use it for anything that must line up with real geometry,
  such as particles orbiting a planet that is a real mesh.

### Names and errors

Each node's functions, constants and sliders are private to it, so two nodes can both have a
slider called `strength` or a helper called `hash()`. Attributes are the exception: they are
shared along the chain by name, on purpose.

A compile error names the node and the line in the code you wrote, for example
`node 'Wander', line 4: undefined variable "gravty"`. A mistake is a message on the node, never
a crash.

## Chains and graphs

```
                                              ┌─> [Firefly Look]   heads   ┐  one GPU simulation,
[Firefly Swarm] -> [Wander] -> [Push by Field] -> [Blink]                   │  two looks
                                   ^ field    └─> [Streak Look]    trails  ┘
                              [Wind Field] ──> field of [Sway by Field] <- grass mesh -> To Mesh
[Spark Ball] ─┐
              ├─> [Join Particles] -> [Vortex] -> [Glow Look]
[Swirl] ──────┘
```

Three kinds of thing travel between code nodes, each on its own kind of socket:

- **Particles** travel on Particles sockets. Each step, the source's `update` runs, then every
  stage's `behave` in the order they are wired. If the source has no `update`, the chain then
  moves each particle by its velocity. The last `look` decides how particles are drawn.
- **Meshes** travel on ordinary Geometry sockets. A GPU Mesh node heads a mesh chain; each later
  stage's `deform` and `warp` run in order.
- **Functions** travel on Closure sockets.

Attributes come out as float fields. Blender won't wire a Particles output into a geometry
input, so particles reach the rest of your tree only through To Geometry.

A **warp** changes where things are shown and converted, never where they are simulated.
Straighten a Bend node and the motion underneath is exactly as it was.

![The same Bend node on a galaxy of particles and on a mesh column](bend.jpg)

### Splitting and merging

- **Splitting.** Wire one Particles output into several nodes and the stream splits. Branches
  that differ only in looks and warps share one simulation: the particles are stepped once and
  drawn once per branch. A branch with its own behaviour after the split runs its own copy of
  the simulation, which starts identical and then diverges.
- **Merging.** Join Particles takes two streams. Every node after it acts on both, they are
  drawn together, and a To Geometry after it outputs both.
- **To Geometry partway along** outputs the stream as it is at that point. The rest of the chain
  still draws live.

![Heads and trails from one simulation, grass swayed by the same wind, and two merged streams](graph_live.jpg)

![The graph behind it, in labelled frames](graph_nodes.jpg)

For a larger graph, where one node's functions drive planets, asteroids and a ring at once, see
the Galaxy in [tour.md](tour.md).

## Working on a node

- **✎ Edit Code** is the first input. Switch it on and the code opens in a Text Editor window;
  the toggle switches itself back off. Double-clicking the node, or pressing Ctrl E in the Node
  Editor, does the same. The node recompiles as you type.
- **Template** is a dropdown that loads another starter. If you had edited the code, your
  version is kept in a text block named "… (before *template*)".
- **The code's own inputs** are sockets you can type into or wire up.
- **Settings** are inputs too, in closed panels: Count and Emit From on sources; Look (colour
  mode, colours, glow, point size, brightness); Simulation (substeps, pre-warm, stagger); Bounds
  for surfaces.
- **The header** shows the status: `Galaxy · live · 1.0M`, `Wander · in chain`, `Castle · real`,
  or `⚠` and the error.
- **Tab into the node** to see its code in one frame and its full status or error in another.

The Node Editor sidebar (N) holds only what Blender can't put on a node: an Edit Code button, an
Add To Geometry button, and the full error text.

## To Geometry

To Geometry turns what comes before it into real geometry. Its header says what it outputs and
what that costs, for example `To Points · 5 ms` or `To Mesh · 210 ms`.

| Input | What it does |
|---|---|
| **Particles** or **Geometry** | what to convert; the input follows what is wired into it |
| **When** | *Automatic* (every frame for particles and for code that reads the time; otherwise when something changes), *Every Frame*, *When Changed*, or *Only for Render* (stays live in the viewport and is converted for F12 and Ctrl F12) |
| **Resolution** / **Max Points** | the mesh resolution for a surface, or a cap on the number of points |
| **Keep Velocity**, **Keep Age** | which particle attributes to write. The chain's own attributes are always written. |

Particles come out as points with `velocity`, `speed`, `age`, `life` and the chain's attributes.
A mesh chain comes out with the same topology, new positions, and `color` and `value`
attributes. A surface comes out as a watertight mesh.

In a shader, read **`speed`**, not `velocity`: Blender reserves `velocity` for motion blur, and a
shader can't read it back.

## Live versus converted

| | A GPU chain on its own | With To Geometry after it |
|---|---|---|
| What you get | A picture drawn from GPU memory into the 3D viewport, depth-tested against your objects | Real points or a real mesh |
| Speed (NVIDIA RTX A4500) | 1 million particles at about 190 fps; the firefly chain at about 150 | The cost of copying into Blender: 2,500 fireflies in about 5 ms; the Castle at resolution 192 in about 210 ms |
| Selectable, visible to later nodes | No | Yes |

## While the timeline is paused

Behaviour nodes change how particles *move*, so with the timeline stopped their sliders would
show nothing. To avoid that, the viewport keeps its own clock running while playback is paused:
live particle chains keep simulating, and a slider you drag shows its effect straight away.

- The scene frame doesn't change. Renders, To Geometry and the GPU Cache always use the real
  frame.
- Playing the timeline takes over from the preview. Changing the frame restarts the preview
  there.
- The preview stops while rendering and when nothing is being drawn.
- To switch it off: Preferences › Add-ons › CodeNodes › "Keep simulating in the viewport while
  paused".

## Rendering

**Press F12.** When a scene has GPU code nodes, F12, Ctrl F12 and Render › Render Image / Render
Animation include them. For each frame, CodeNodes steps the GPU chains to that frame, converts
them, and then lets Blender render. Chains without a To Geometry are converted just for the
render and then go back to live. No bake is needed.

- A still lands in the Render window. An animation is written to the output path in its format,
  movies included.
- A scene without GPU nodes gets Blender's own render, unchanged.
- The Rendered viewport (EEVEE or Cycles) keeps drawing the live GPU nodes.
- To switch this off: Preferences › Add-ons › CodeNodes › "F12 and Render menu include GPU
  nodes".

**The live glow is not lighting.** It is a viewport drawing. A render shows what your nodes
build from the converted points. The demo scene, for example, places a small firefly model on
each point and lights it from the `brightness` attribute.

**From a script,** call `bpy.ops.codenodes.render()` (or `render(animation=True)`).
`bpy.ops.render.render()` renders only what is already real.

**From the command line or on a render farm** (`blender -b scene.blend -a`), GPU nodes are
included on Blender 5.2 and newer, with CodeNodes enabled in that Blender. On 5.0 and 5.1,
background Blender has no GPU: bake first, and the farm renders the bake.

## Baking

- **Blender's own Bake node** works after To Geometry as it does on any geometry: bake a range,
  scrub it, and render it, with the code nodes switched off or the add-on removed.
- **GPU Cache** bakes a live particle simulation before any To Geometry.
  - **Mode:** *Live* simulates every frame; *Cached* plays the baked frames.
  - **Start / End:** the frames to bake. Outside them, the nearest baked frame shows.
  - **⟳ Bake Now** and **✕ Clear** are toggles that act as buttons.
  - The header says what is there, for example `Cached 1–48 · 13.0 MB`.
  - Only the simulation is cached. Looks and warps after the cache stay live, so you can restyle
    a cached simulation.
  - Frames are stored next to the .blend, in `codenodes_cache/`. As a guide to size, 20,000
    particles over 48 frames take about 13 MB.

For code that becomes an object directly, see **Bake to Disk** in
[rendering.md](rendering.md).

## Lighting and materials

- **Scene Lights** (Shift A › CodeNodes › Lighting) turns the scene's lamps and world colour
  into a function that other code nodes can call. It reads up to eight lamps (sun, point, spot
  and area), brightest first. Move a lamp and the light moves.
- **Material Look** takes a Blender material and brings in its Principled BSDF values: base
  colour, roughness, metallic, emission and alpha. Wire Scene Lights into it and particles are
  shaded by the scene's lamps.
- **GPU Surfaces** have **Lights** and **Material** inputs. With Scene Lights and a Material
  Look wired in, the raymarched surface is lit by the scene's lamps, with soft self-shadows for
  the two brightest. Without them, a surface lights itself with a sun, sky and soft shadows.

![A GPU Surface lit by Scene Lights with a Material Look (left) and the same surface converted and lit by EEVEE (right)](lit_compare.jpg)

## Feeding a code node from Geometry Nodes

- **Values.** Type a value, or wire in a Value or Integer node, a reroute, or the modifier's own
  input. A value computed by other nodes (Math, Scene Time and so on) works too. A field is read
  at the origin.
- **Geometry for particles.** Set the source's **Emit From** input to an object. CodeNodes reads
  that object's evaluated geometry, including what its own Geometry Nodes make, and re-reads it
  when the object changes. In `spawn`, call `emitPoint(seed)` and `emitNormal(seed)`.
- **Geometry for mesh chains.** Wire anything into the first node's Mesh input.

## Make Native

**Make Native** replaces a GPU Surface node with real Geometry Nodes that do the same maths, so
the file no longer needs CodeNodes at all. It needs
[ExpressNode](../expressnode/README.md), which is in this repository.

## Limits

- **Live results are a picture until converted.** They aren't selectable and later nodes can't
  see them.
- **A converted branch runs its own simulation.** Live branches share one simulation, but a
  branch that To Geometry converts steps its own copy.
- **Join Particles is for particles.** Merge meshes with an ordinary Join Geometry after To
  Geometry.
- **GPU Cache caches particle simulations only.** Bake surfaces and mesh chains with Blender's
  Bake node after To Geometry.
- **Up to four per-particle attributes per chain.**
- **Glow can clip to white** in the Solid viewport where very many glowing particles pile up.
  Lower the brightness, or use fewer, larger particles.
- **No shadows between GPU nodes and Blender objects,** in either direction.
- **Scene Lights reads lamp basics only.** Lamp textures, IES profiles, light linking and
  material nodes beyond the Principled BSDF's own values are ignored. Particles lit by a
  Material Look are shaded as small spheres facing the camera.
- **A modifier stacked before the Geometry Nodes modifier isn't seen** by a mesh chain.
- **Tested hardware:** NVIDIA GPUs, on Windows (OpenGL) and Linux (OpenGL and Vulkan). AMD,
  Intel and macOS haven't been tried.

## Blender versions

CodeNodes needs Blender 5.0 or newer. The same tests run on 5.0, 5.1 and 5.2. From 5.2,
background Blender has a GPU, so command-line renders include GPU nodes.

How code nodes are built on top of Blender is described in [internals.md](internals.md).
