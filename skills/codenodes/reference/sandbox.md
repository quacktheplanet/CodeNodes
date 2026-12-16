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
there is a GPU. Then `status` shows it connected, and every tool works as it does in an open
Blender. Stop it with `kill <pid>` when you are done.

- `-- --open scene.blend` starts from a file; `-- --save-on-exit out.blend` saves when stopped.
- One host is one scene. It keeps everything you make until it stops.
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
python mcp/call.py render '{"samples": 24, "width": 640}' --image look.png
```

It prints the tool's answer as JSON. A picture is saved and its path printed; open that file to
look at it.

## What is different without a window

| | |
|---|---|
| `viewport` | drawn offscreen, so it needs the GPU (software is fine). It shows the 3D view from its own angle, not the camera's; `render` is what the user will see |
| `render` | Cycles on the CPU. Keep it small while iterating (`samples` 16 to 32, `width` 640); a frame takes from seconds to a minute |
| GPU code nodes | work with a software GPU, slowly. Keep particle counts and mesh resolutions modest |
| `make("volume", ...)` | needs the `openvdb` module, which the `bpy` package from pip leaves out |

## Check what you exported

- **A module from `nodes_to_code`:** `node -e "import('./out/terrain.js').then(m => console.log(m.live, m.build({}).mesh.nVerts))"`
- **A page** (`web_page`, `web_shape`, `web_live`, or the page beside a module): serve the folder
  (`python -m http.server`) and open it in a headless browser if you have one (Playwright,
  Puppeteer). Software WebGL is fine. Take a screenshot and look at it. The Nodes to Code page
  sets `window.codenodes` once it has drawn.
- The `web_page`, `web_shape` and Nodes to Code pages load three.js from cdn.jsdelivr.net. In a
  sandbox with no route to it, `npm install three` and answer those requests from the local copy
  in the browser tool (Playwright: `page.route`). The `web_live` page carries everything it needs.

Tell the user what you checked and what you could not.
