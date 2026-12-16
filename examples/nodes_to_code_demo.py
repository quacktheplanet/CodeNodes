"""Nodes to Code: Geometry Nodes trees written as JavaScript that runs in a browser or game.

    blender --background --python examples/nodes_to_code_demo.py -- /path/to/out

Makes a terrain and a forest on it from the Geometry Nodes library, then exports both. The
folder it writes holds:

    terrain.js, forest.js     the trees as code: build(params) and, for the terrain, a GPU form
    codenodes_gn.js           the runtime the modules import (Blender's nodes, in JavaScript)
    codenodes_game.js         collision shapes, levels of detail and meshlets from any geometry
    codenodes_three.js        three.js helpers: meshes, the GPU form, LOD, instancing, wireframes
    codenodes_rapier.js       puts the collision shapes into a Rapier physics world
    index.html, forest.html   pages to try them (serve the folder: python -m http.server);
                              forest.html?from=terrain.js grows the forest on the terrain

In your own game:

    import * as THREE from "three";
    import * as cn from "./codenodes_three.js";
    import terrain from "./terrain.js";

    scene.add(cn.mesh(THREE, terrain, { Height: 6, Seed: 12 }));      // exact geometry
    const shapes = cn.colliders(terrain, { Height: 6, Seed: 12 }, { level: "heightfield" });

    import forest from "./forest.js";                                 // one tree feeding another
    scene.add(cn.instanced(THREE, forest, { Geometry: terrain.build({ Height: 6 }) }));
"""

import os
import sys

import bpy

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import codenodes  # noqa: E402

if not hasattr(bpy.types, "CODENODES_PT_main"):
    codenodes.register()
from codenodes import agent  # noqa: E402

args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
out = os.path.abspath(args[0] if args else "nodes_to_code_demo")

agent.material("Grass", [0.21, 0.33, 0.12], roughness=0.95)
terrain = agent.nodes_use("terrain", values={"Size": 80, "Resolution": 160, "Height": 4, "Seed": 7,
                                             "Material": "Grass"})
got = agent.nodes_to_code(os.path.join(out, "terrain.js"), object=terrain["object"], title="Terrain")
print("terrain:", "live" if got.get("live") else f"frozen ({got.get('reason')})",
      "| GPU form:", (got.get("gpu") or {}).get("available"), "|", got.get("bytes"), "bytes")

# The forest scatters over whatever geometry it is handed. Here that is a small plane; on the
# page it is the terrain module's output: forest.build({ Geometry: terrain.build() }).
bpy.ops.mesh.primitive_plane_add(size=40)
bpy.context.object.name = "Forest"
forest = agent.nodes_use("scatter", object="Forest", values={"Density": 0.04, "Spacing": 2.5, "Seed": 3,
                                                             "Keep Surface": True})
got = agent.nodes_to_code(os.path.join(out, "forest.js"), object=forest["object"], page="forest.html",
                          title="Forest")
print("forest:", "live" if got.get("live") else f"frozen ({got.get('reason')})", "|", got.get("bytes"), "bytes")
print("wrote", out, "- serve it (python -m http.server) and open index.html and forest.html?from=terrain.js")
