# A tour of two scenes

Two finished scenes that show what a graph of code nodes can do beyond a single chain. Scripts in
[`examples/`](../examples/README.md) build both, so you can open them and look around.

## The Windy Meadow: sharing pieces between nodes

`examples/meadow_demo.py` builds this scene and renders it without opening a window (Blender 5.2
or newer). It shows three ways to share work between nodes.

![The Windy Meadow: grass and chimney smoke in one wind, fireflies drifting between lanterns](meadow_render.jpg)

### One wind, used three ways

A single **Wind Field** node is wired into three other nodes. Its header says `used by 3`.

Every function input has a *use line* under it: a short expression saying how that node applies
whatever is wired in. So each node decides what the wind means to it:

| Node | Its use line | Effect |
|---|---|---|
| the grass's **Sway by Field** | `vec3(field(p).xy, 0.0) * 1.4` | sways sideways only |
| the fireflies' **Push by Field** | `field(p) * 0.25` | a gentle drift |
| the smoke's **Push by Field** | `field(p) * 1.2 + vec3(0.0, 0.0, amount * 0.4)` | bends and rises |

You can type a use line on the node or in the code; the two stay in step.

### A list that code and nodes both read

**Lanterns** is a List node: a table of positions and pulls that you edit on the graph.

- The fireflies' **Attract to List** node reads it in code (`targets(i).strength`).
- Native nodes read the same table (Get List Item → Points → Instance on Points) to stand a
  lantern on every row.

Add a row and there is another lantern, with fireflies gathering round it.

### A script pulled apart into nodes

The **Drift** node is *exploded*. Tab into it, as you would any node group: its `CALM` constant
is a Value node and its `loop()` helper is a node of its own, both wired into what is left of
Drift. Right-click › **Collapse Into Code** puts them back exactly.

Any code nodes can also be grouped with Ctrl G, and chains run straight through the group.

![The meadow's node tree: Wind Field used by 3, the Lanterns List, Drift exploded](meadow_nodes.jpg)

![Inside the exploded Drift: its CALM constant as a Value node and loop() as a node of its own](meadow_exploded.jpg)

## The Galaxy: systems that act on each other

`examples/galaxy_demo.py` builds this scene; the code for its nodes is in
`examples/galaxy_scene.py`. It is a solar system in front of a spiral galaxy and a nebula.

![The Galaxy scene rendered: planets, the Sun, the asteroid belt, a ringed planet, the galaxy and the nebula](galaxy_render.jpg)

Select **Solar System** and its node tree shows four labelled frames. Each demonstrates one idea.

### 1. Sharing: one node, many users

The **Orbits** node has no particle stream. It only gives out functions: `planetPos(i, t)`,
`planetRadius(i)`, `planetMass(i)` and `planetCount()`. The planets' placement, the asteroids'
gravity, their collisions and the ring all call those same functions.

Pick **Figure Eights** in Orbits' Template dropdown and everything follows the new paths at
once. The planets trace figures of eight, the asteroids feel them in their new places, and the
ring goes along.

### 2. Reuse: one node, three planets

Three **Planet Terrain** nodes, the same starter with different seeds and sea levels, make a
rocky world, an ocean world and an ice world. A **Colour by Height** node paints each one.

### 3. Mixing: GPU code and native nodes take turns

One chain alternates between the two kinds of node:

Ico Sphere (native) → Planet Terrain (GPU) → Colour by Height (GPU) → To Mesh → Set Material
(native) → Geometry to Instance → Instance on Points (native).

The points it instances on come from a GPU node, **Points from Function**. It places one point
per planet using Orbits' `planetPos`, and writes `bodySize` for Instance on Points to use as the
scale.

### 4. Interaction: systems affect each other

- An asteroid **Belt** runs through **Gravity to Bodies**, so it is pulled by the star and every
  planet, and through **Collide with Bodies**, so asteroids bounce off the planets and never end
  up inside one. To Points and Instance on Points then turn the asteroids into lumpy rocks.
- A **Ring** of dust goes round the second planet through **Follow Body**.

![The Galaxy's node tree, in labelled frames](galaxy_nodes.jpg)

### Around the solar system

- A **Sun**: a GPU Surface lit by its own emission, with a real Point light parented to it so
  the real planets are lit.
- A **Galaxy** of a million stars, coloured by temperature. **Star Colours** writes a `temp`
  attribute that a Blackbody node uses in renders.
- A **Nebula**: GPU sprites in the viewport, and a real volume from ordinary nodes that is
  switched on for renders.

### A note on time

The orbits use `uSceneTime`, the timeline's time. While the viewport previews a paused scene,
the asteroids keep moving, but the planets they orbit stay where the real planets are.

## Where to go next

- [GPU_NODES.md](GPU_NODES.md) explains everything used here: function inputs, attributes,
  splitting and merging.
- [NODE_REFERENCE.md](NODE_REFERENCE.md) has the code of every node in both scenes.
