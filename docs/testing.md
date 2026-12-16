# Tests

CodeNodes has more than forty test suites. Some are plain Python, some run inside Blender without a
window, and some need a Blender window with a GPU.

## Run everything

The runners find every suite and run it on each Blender you name.

- **Windows:**
  `powershell -File tools/testing/run_all_cn.ps1 -Blender <blender.exe>,<blender.exe>`.
  Suites that need a window run on a hidden desktop, so no window appears while you work.
- **Linux:** `tools/testing/run_all_linux.sh <blender> [<blender> ...]` runs everything that can
  run without a window. To run the window suites too, start a virtual display with
  `eval "$(tools/testing/xvfb_linux.sh)"` and set `GPU_BACKEND=vulkan`.

Run the suites on Blender 5.0, 5.1 and 5.2 before a release. Test output goes to your temporary
folder, not into the repository.

## Run one suite

The number after each command is how many checks the suite makes.

### Plain Python (no Blender)

```bash
python tests/test_mesher.py              # the mesher (17)
python tests/test_graph.py               # the graph compiler (16)
python tests/test_decl.py                # @in / @out declarations, compile errors on the right line (52)
python tests/test_rpc.py                 # the MCP wire protocol; the server matches the add-on (31)
python tests/test_factory.py             # buildings from a spec: planner, generators, checks (129)
python tests/test_shapes_vendored.py     # the copy of Code Shapes is the recorded one (6)
python tests/test_noise_parity.py        # Code Shapes' noise equals ExpressNode's (3)
python tests/test_shape_nodes_gaps.py    # the gaps list matches what Shape to Nodes refuses (14)
python -m pytest tests/expressnode -q    # ExpressNode (295)
```

### Blender without a window

```bash
blender -b --factory-startup --python tests/test_gn.py                  # Geometry Nodes as data (60)
blender -b --factory-startup --python tests/test_gn_library.py          # every capability (72)
blender -b --factory-startup --python tests/test_nodes_to_code.py      # Nodes to Code against Blender, node by node (86; uses Node if it is on the PATH, and Playwright for code nodes)
blender -b --factory-startup --python tests/test_web.py                 # web pages (22)
blender -b --factory-startup --python tests/test_vgeo.py                # virtualize, with Solid Suzanne's VGEO add-on (17; SKIPPED without it: set VGEO_ADDON)
blender -b --factory-startup --python tests/test_factory_blender.py     # buildings in Blender (30)
blender -b --factory-startup --python tests/test_geonodes_library.py    # geonodes/ without the add-on (15)
blender -b --factory-startup --python tests/test_shape_nodes_blender.py # Shape to Nodes builds the add-on's mesh (86)
blender -b --factory-startup --python tests/test_farm.py                # a bake renders with no GPU and no add-on (10)
```

Run `test_bake.py` before `test_farm.py`: the first saves the .blend that the second opens.

### Blender with a window

These use the GPU. On Blender 5.0 and 5.1 the GPU is only available with a window. The window
closes by itself when the suite finishes.

```bash
blender --factory-startup --python tests/test_blender.py          # code to mesh (29)
blender --factory-startup --python tests/test_nodes.py            # the CodeNodes node editor, with save and reload (30)
blender --factory-startup --python tests/test_bake.py             # baking, and playback through stock nodes (18)
blender --factory-startup --python tests/test_bake_nodes.py       # Bake to Nodes against the GPU mesh (11)
blender --factory-startup --python tests/test_volume.py           # density code to an OpenVDB volume (16)
blender --factory-startup --python tests/test_particles.py        # the particle solver, with baking (22)
blender --factory-startup --python tests/test_agent.py            # the assistant functions (50; also runs with the bpy module)
blender --factory-startup --python tests/test_server.py           # a real socket client against Blender (26)
blender --factory-startup --python tests/test_live_preview.py     # switching templates, safe errors, the paused preview (11)
blender --factory-startup --python tests/test_shape_blender.py    # Code Shapes as Blender objects (56)
blender --factory-startup --python tests/test_shape_v3_blender.py # rounds through Blender's booleans (15)
```

The `tests/` folder has more suites for GPU nodes, graphs, use lines, lists, Explode, groups,
the web export, the render form and F12.

On Linux with no Blender installed, `tools/testing/ubuntu_blender.sh <folder>` unpacks Ubuntu
26.04's Blender 5.0.1 (with OpenVDB) into a folder and writes a `blender` launcher there; run the
windowed suites with it under `xvfb-run -a -s "-screen 0 1280x800x24"`. That is how
`test_volume` runs where the bpy module (which has no OpenVDB) can't. Ubuntu's Cycles renders no
volumes, so `test_volume` leaves out its render check there and says so.
The launcher sets `BLENDER` to itself: the suites that start a second Blender (to reopen a saved
file, or render from the command line) start `$BLENDER` when it is set.

### Other checks

```bash
python tests/expressnode/blender/run_all.py --blender <blender>
    # ExpressNode in Blender: Geometry Nodes against its reference, OSL, the extension zip
python tests/test_host.py [blender]
    # Blender with no window, driven from a shell through the MCP server (25; needs the bpy module or a Blender)
node tests/nodes_to_code_rapier.mjs <folder written by examples/nodes_to_code_demo.py>
    # Nodes to Code collision shapes in a Rapier world (7; needs @dimforge/rapier3d-compat)
node tests/web_shape_check.mjs <page folder>
    # a live shape page in headless Edge (7; needs puppeteer-core)
powershell -File tests/install_check.ps1 -Python <venv python> -Work <scratch folder> -Blenders <blender.exe>,...
    # the zip installed as a user installs it, then driven through the real MCP process (35 per version)
```

## Code Shapes' own tests

The Code Shapes language, its mesh kernel and its browser build are tested in the
[Code Shapes repository](https://github.com/quacktheplanet/CodeShapes), not here. CodeNodes
carries a pinned copy; see [code-shapes.md](code-shapes.md#the-copy-inside-codenodes).

The suites here cover what CodeNodes adds: shapes as Blender objects, bevels, and Shape to
Nodes.

## After changing a starter node

`docs/NODE_REFERENCE.md` is generated. Regenerate it with `python tools/gen_node_reference.py`;
`tests/test_node_reference.py` checks that it matches the starters.
