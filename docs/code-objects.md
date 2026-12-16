# Code that becomes an object

Most of CodeNodes is about code nodes inside Geometry Nodes. This page covers the older, simpler
route: a piece of code that turns directly into a Blender object, with no node tree.

Inside Blender, prefer the node versions; they do more. This route is still the easiest one from
a script or an assistant, where one call makes one object.

| You write | You get | In the interface | From Python |
|---|---|---|---|
| a distance function | a watertight quad mesh | Add › Mesh › Scripted (no nodes) › **Scripted Code Mesh** | `api.code_to_mesh` |
| a density function | a volume (smoke, cloud, nebula) | not yet | `api.code_to_volume` |
| a particle solver | a point cloud | Add › Mesh › Scripted (no nodes) › **Scripted Code Particles** | `api.code_to_particles` |
| a shape description | an exact mesh | see [code-shapes.md](code-shapes.md) | `api.code_to_shape` |

## Code → Mesh

Write a signed distance function: negative inside the shape, positive outside. CodeNodes samples
it on the GPU and builds a real, watertight quad mesh.

```glsl
// @param radius 1.0 0.2 2.0
// @param thickness 0.3 0.05 0.8
float sdf(vec3 p) {
  return smin(sdTorus(p, radius, thickness), sdSphere(p, 0.6), 0.4);
}
```

- Each `// @param name default min max` line becomes a slider.
- Slider values are kept when the code changes, so the code can be rewritten without resetting
  what you tuned.
- **Live** rebuilds as you edit. **Animate** rebuilds every frame, with the time in `uTime`.

Because the mesh is sampled on a grid, sharp edges come out slightly rounded. For crisp edges,
use a [Code Shape](code-shapes.md).

## Code → Volume

Write a density instead of a distance, and get a volume that EEVEE and Cycles render natively.

```glsl
// @param scale 1.6 0.2 6.0
float density(vec3 p) {
  return clamp(1.0 - length(p) / 1.6 + 0.5 * (fbm3(p * scale) - 0.55), 0.0, 1.0);
}
```

```python
api.code_to_volume(source, name="Smoke", resolution=96)                    # one frame
api.code_to_volume(source, name="Smoke", frame_start=1, frame_end=48)      # a .vdb sequence
```

Volumes are written as OpenVDB files, so a sequence plays back with no add-on and no GPU. There
is no panel for volumes yet; use Python or an assistant.

## Code → Particles

Write the solver yourself. `spawn` places a particle and `update` moves it. CodeNodes keeps the
state on the GPU and steps it as the frame changes.

```glsl
// @param speed 1.0 0.0 4.0
void spawn(inout Particle p) {
  p.position = randBall(p.seed) * 1.8;
  p.life = 4.0 + rand1(p.seed * 3.3) * 3.0;      // then it respawns
}
void update(inout Particle p, float dt) {
  p.velocity = vec3(-p.position.y, p.position.x, 0.2) * speed;  // your own field: a swirl
  p.position += p.velocity * dt;
}
```

A `Particle` carries `position`, `velocity`, `age`, `life` and a per-particle `seed`.

The result is a real point cloud with `velocity`, `speed`, `age` and `life` attributes. Geometry
Nodes can instance anything onto the points, and Cycles uses `velocity` for motion blur. In a
shader, read **`speed`**, not `velocity`: Blender reserves that name for motion blur, and a
shader can't read it back.

As a guide to speed, 300,000 particles simulate in about 12 ms per frame on an NVIDIA RTX A4500.

```python
api.code_to_particles(source, name="Swirl", count=20000)
```

## The Python API

```python
from bl_ext.user_default.codenodes import api      # the extension's module path

api.code_to_mesh(source, name="Ring", resolution=128)
# {"ok": True, "faces": 18432, ...}
# or {"ok": False, "error": "line 3: undefined variable 'lenght'"}

api.set_params("Ring", radius=1.4)
print(api.reference())                             # the helper functions available in the code
```

Errors never raise an exception. They come back as a dictionary, with the line number in *your*
code, so a script or an assistant can fix the code and try again.

To animate or bake a code object, see [rendering.md](rendering.md).

## The CodeNodes node editor

CodeNodes also has its own small node editor, separate from Geometry Nodes. It combines several
pieces of code into one GPU program. Open a Node Editor and switch its type to **CodeNodes**, or
use 3D View › Sidebar › CodeNodes › **New Node Graph** for a starter graph (a small Saturn).

| Node | What it does |
|---|---|
| **SDF Code** | code in a text block; each `@param` line becomes an input socket |
| **Combine** | Union, Subtract, Intersect, Smooth Union, Smooth Subtract (with a blend width) |
| **Transform** | moves, rotates and scales a shape |
| **Offset** | grows or shrinks a shape |
| **Mesh Output** | builds the mesh: target object, resolution, bounds, Live, Animate |
| **Particles** | a solver in code; its `@param` lines become input sockets |
| **Points Output** | simulates and shows the points on an object |
| **Shape** | a Code Shape; its `param` lines become input sockets |

- The whole graph compiles into one GPU program.
- Each code node's names are private to it, so two nodes can both define `bump()`.
- A compile error names the node and the line inside it, and that node shows the error.
- Reroutes and muted nodes pass shapes through.
- A graph can have up to 256 sliders.
