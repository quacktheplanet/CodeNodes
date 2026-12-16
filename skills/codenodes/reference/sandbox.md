# Running Blender yourself, with no window

For an assistant in a cloud sandbox, a container or a terminal, where no person has Blender
open. Paths are from the CodeNodes repo, which is also this plugin's folder.

## Start Blender

```bash
pip install bpy                      # Blender as a Python module (about 900 MB installed; it needs the
                                     # Python that Blender release uses: 3.13 for Blender 5.2)
python tools/blender_host.py > host.log 2>&1 &
# with a Blender download instead:  blender -b --factory-startup --python tools/blender_host.py
```

Wait for `CodeNodes host: ready` in the log (about ten seconds). The line before it says whether
there is a GPU; `EGL Error ... EGL_BAD_MATCH` lines above that are harmless. Then `status` shows it connected, and every tool works as it does in an open
Blender. Stop it with `kill <pid>` when you are done.

- `-- --open scene.blend` starts from a file; `-- --save-on-exit out.blend` saves when stopped.
- One host is one scene. It starts empty (a camera, nothing else) and keeps everything you make
  until it stops. `save(path)` writes it to a .blend at any time.
- Running the tools writes `__pycache__` folders beside the code; set `PYTHONDONTWRITEBYTECODE=1`
  before starting the host if the folder must stay untouched.
- **GPU code nodes** (kinds `mesh`, `particles`, `deform`, stages) and `viewport` need OpenGL. A
  software one is enough: `apt-get install -y libegl1 libgl1-mesa-dri` on Debian or Ubuntu. Without it,
  shapes, Geometry Nodes, renders and Nodes to Code still work.

## Call the tools

If your session has the `codenodes` MCP tools, use them. If it doesn't, call the same tools
from a shell. This goes through the same server:

```bash
python mcp/call.py --tools                                   # every tool, with its description
python mcp/call.py status
python mcp/call.py nodes_use '{"capability": "terrain", "values": {"Height": 6}}'
python mcp/call.py code_node @args.json                      # arguments from a file: easier for code
python mcp/call.py render '{"samples": 24, "width": 640}' --image /tmp/look.png
```

It prints the tool's answer as JSON. A picture is saved and its path printed; open that file to
look at it. `--image` paths, like every relative path you give a tool, are taken from the folder
you run `call.py` in, not from where the files go: pass absolute paths to keep things together.

## What is different without a window

| | |
|---|---|
| `viewport` | drawn offscreen, so it needs the GPU (software is fine). It shows the 3D view from its own angle, not the camera's; `render` is what the user will see |
| `render` | Cycles on the CPU. Keep it small while iterating (`samples` 16 to 32, `width` 640); a frame takes from seconds to a minute |
| GPU code nodes | work with a software GPU, slowly. Keep particle counts and mesh resolutions modest |
| `make("volume", ...)` | needs the `openvdb` module, which the `bpy` package from pip leaves out |

## Virtualized geometry (VGEO)

`virtualize` needs Solid Suzanne's VGEO add-on and its native library, which is released for
Windows only but builds on Linux (CMake 3.20+, a C++20 compiler; it fetches meshoptimizer from
GitHub):

```bash
git clone https://github.com/quacktheplanet/solidsuzanne ../solidsuzanne
cmake -S ../solidsuzanne -B ../vgeo-build -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build ../vgeo-build                       # writes addons/vgeo/bin/vgeo_stream.so
python tools/blender_host.py -- --addon ../solidsuzanne/addons/vgeo > host.log 2>&1 &
```

The host's first lines say whether the add-on loaded. A scatter needs VGEO's Virtualize
Instances, which on Blender 5.2 needs VGEO's `instances.py` to set modifier inputs the 5.2 way
(`modifier.properties.inputs`); until then `virtualize` on a scatter says so. Its WebGPU page can't be checked in a
headless browser without WebGPU: check that the files exist and their sizes, and say so.

## Check what you exported

- **A module from `nodes_to_code`:** `node -e "import('./out/terrain.js').then(m => console.log(m.live, m.build({}).mesh.nVerts))"`
- **A page** (`web_page`, `web_shape`, `web_live`, or the page beside a module): serve the folder
  (`python -m http.server`) and open it in a headless browser if you have one (Playwright,
  Puppeteer). Software WebGL is fine. Take a screenshot and look at it. The Nodes to Code page
  sets `window.codenodes` once it has drawn.
- Most pages load three.js from cdn.jsdelivr.net, at a version they name. In a sandbox with no
  route to it, install that exact version and answer the requests from the local copy in the
  browser tool (Playwright: `page.route`):
  - Nodes to Code pages: `three@0.180.0` (`build/three.module.js`, which imports `three.core.js`).
  - `web_page` and `web_shape`: `three@0.147.0` (`build/three.min.js` and files under
    `examples/js/`, which newer versions no longer have); `web_shape` may also ask for
    `manifold-3d@4.0.0`, and both ask Google Fonts for a typeface they work without.
  - `web_live` pages need no CDN and no other file: the runtime is inside the page.

Tell the user what you checked and what you could not.
