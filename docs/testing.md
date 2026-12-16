# Tests

How to run the test suites.

**The easy way:** run every suite on every Blender you have.
- **Windows:** `powershell -File tools/testing/run_all_cn.ps1 -Blender <blender.exe>,<blender.exe>`.
  Windowed suites run on a hidden desktop, so no window appears while you work.
- **Linux:** `tools/testing/run_all_linux.sh <blender> [<blender> ...]` runs everything headless. For
  the window-only suites too, use `eval "$(tools/testing/xvfb_linux.sh)"` and `GPU_BACKEND=vulkan`.

Individual suites, a selection (`tests/` has the rest: GPU nodes, graphs, Uses, Lists, Explode, groups,
the web export, the render form, F12):

```bash
python tests/test_mesher.py                                    # mesher, no Blender (17 checks)
python tests/test_graph.py                                     # graph compiler, no Blender (16)
python tests/test_shapes_vendored.py                           # the copy of Code Shapes is the recorded one, and works from here (6)
python tests/test_noise_parity.py                              # Code Shapes' noise is ExpressNode's reference noise (3)
python tests/test_shape_nodes_gaps.py                          # the gaps list matches what Shape to Nodes refuses (14)
python tests/test_rpc.py                                       # the MCP wire protocol, and the MCP server matches the add-on (31)
python tests/test_factory.py                                   # spec, planner, generators, layout, verifier, edits (129)
python -m pytest tests/expressnode -q                         # ExpressNode: frontend, grouping, planning, OSL/GLSL/WGSL, evaluator (295)
python tests/expressnode/blender/run_all.py --blender <blender> # ExpressNode in Blender: Geometry Nodes vs its reference, OSL, the extension zip
blender --factory-startup --python tests/test_blender.py       # needs a window: the GPU isn't available with -b (29)
blender --factory-startup --python tests/test_nodes.py         # node editor, incl. save/reload (30)
blender --factory-startup --python tests/test_bake.py          # baking, and playback through stock nodes (18)
blender --factory-startup --python tests/test_bake_nodes.py    # code to nodes, against the GPU mesh (11; uses expressnode/)
blender -b --factory-startup --python tests/test_farm.py       # the bake renders with no GPU and no add-on (10)
blender --factory-startup --python tests/test_volume.py        # density code -> OpenVDB -> Volume object (16)
blender --factory-startup --python tests/test_particles.py     # GPU particle solver, incl. baking (22)
blender --factory-startup --python tests/test_agent.py         # the assistant-facing surface (31)
blender --factory-startup --python tests/test_live_preview.py  # template switching stress, safe errors, the paused preview (11)
blender --factory-startup --python tests/test_shape_blender.py # shapes as Blender objects (46)
blender --factory-startup --python tests/test_shape_v3_blender.py # rounds through Blender's booleans, against Manifold (15)
blender -b --factory-startup --python tests/test_shape_nodes_blender.py # Shape to Nodes builds the add-on's mesh (86)
blender --factory-startup --python tests/test_server.py        # a real socket client against Blender (26)
blender -b --factory-startup --python tests/test_gn.py         # Geometry Nodes as data, both ways (60)
blender -b --factory-startup --python tests/test_gn_library.py # every capability; editing real trees (72)
blender -b --factory-startup --python tests/test_web.py        # a scene as a web page with sliders; a live shape page (16)
blender -b --factory-startup --python tests/test_factory_blender.py   # building, equipment, scene checks, house (30)
blender -b --factory-startup --python tests/test_geonodes_library.py  # geonodes/ in plain Blender, no add-on (15)
node tests/web_shape_check.mjs <page folder>                   # a live shape page in headless Edge (7; needs puppeteer-core)
powershell -File tests/install_check.ps1 -Python <venv python> -Work <scratch folder> -Blenders <blender.exe>,...
    # the zip installed as a user installs it, then the whole loop through the real MCP process (29 per version)
```

Run `test_bake.py` before `test_farm.py`: the first saves the .blend the second opens. The
windowed tests quit by themselves when they finish. Test output goes to your temp folder, not the
repo.

## Code Shapes' own tests

The Code Shapes language, its mesh kernel and its browser build are tested in the
[Code Shapes repository](https://github.com/quacktheplanet/CodeShapes), not here. CodeNodes carries
a pinned copy (`codenodes/shapes/`, see [code-shapes.md](code-shapes.md#the-copy-inside-codenodes)).
The suites here cover what CodeNodes adds: shapes as Blender objects, bevels, and Shape to Nodes.
