"""Blender with CodeNodes and no window, for an assistant working where nobody has Blender open:
a cloud sandbox, a build machine, a terminal.

    blender -b --factory-startup --python tools/blender_host.py           # a Blender download (5.2+ for GPU nodes)
    python tools/blender_host.py                                         # or Blender as a module: pip install bpy
    python tools/blender_host.py -- --open scene.blend --save-on-exit out.blend
    python tools/blender_host.py -- --addon ../solidsuzanne/addons/vgeo   # another add-on from a folder

It starts with an empty scene (a camera, nothing else) unless a file is opened; --keep-startup
leaves Blender's cube and lamp in. The `save` tool writes the scene to a .blend at any time.

It loads the add-on from this repo, starts the link the MCP tools connect to, and keeps answering
until it is stopped (Ctrl+C, or kill). Everything an assistant can do in an open Blender works here;
`viewport` draws the 3D view offscreen, so it needs the GPU below.

GPU code nodes need a GPU. Background Blender has one from 5.2 on, and Mesa's software OpenGL is
enough (Debian/Ubuntu: apt-get install libegl1 libgl1-mesa-dri). Without one, shapes, Geometry
Nodes, renders and Nodes to Code still work; the first line this prints says which you have.

Blender only runs timers while it has a window, and the link is a timer, so this stands in for the
timer queue (the way tests/headless.py does for the test suites).
"""
import heapq
import itertools
import os
import signal
import sys
import time
import traceback

os.environ.setdefault("CODENODES_LINK", "1")      # the link stays off in background Blender unless asked for

import bpy  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


def _option(name):
    return argv[argv.index(name) + 1] if name in argv and argv.index(name) + 1 < len(argv) else None


# ---- the GPU, if there is one --------------------------------------------------------------------
gpu_line = "no GPU: GPU code nodes and viewport won't work here (shapes, Geometry Nodes, renders and Nodes to Code will)"
try:
    import gpu
    if hasattr(gpu, "init"):
        gpu.init()
        gpu_line = f"GPU: {gpu.platform.renderer_get()} ({gpu.platform.backend_type_get()})"
    else:
        gpu_line = f"no GPU: Blender {bpy.app.version_string} has none in background mode (5.2 or later does)"
except Exception as exc:
    gpu_line = f"no GPU ({str(exc).splitlines()[0] if str(exc) else type(exc).__name__}): GPU code nodes won't build here"

# ---- a timer queue, since background Blender never runs its own -------------------------------------
_queue, _order, _live, _stop = [], itertools.count(), set(), []


def _register(function, first_interval=0.0, persistent=False):
    _live.add(function)
    heapq.heappush(_queue, (time.perf_counter() + first_interval, next(_order), function))


bpy.app.timers.register = _register
bpy.app.timers.unregister = _live.discard
bpy.app.timers.is_registered = lambda function: function in _live
for name in ("SIGTERM", "SIGINT"):
    signal.signal(getattr(signal, name), lambda *_: _stop.append(True))

# ---- the add-on, from this repo unless it is already installed -----------------------------------
if _option("--open"):
    bpy.ops.wm.open_mainfile(filepath=os.path.abspath(_option("--open")))
elif "--keep-startup" not in argv:
    # Blender's startup file has a cube and a lamp in it. An assistant starting a scene wants
    # neither: the lamp lights every render on top of the lights it sets.
    for startup in [o for o in bpy.data.objects if o.type in ('MESH', 'LIGHT')]:
        bpy.data.objects.remove(startup, do_unlink=True)
if not hasattr(bpy.types, "CODENODES_PT_main"):
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    import codenodes
    codenodes.register()
    from codenodes import server
else:
    import importlib
    server = importlib.import_module(next(m for m in sys.modules if m.endswith("codenodes")) + ".server")

# ---- other add-ons from folders (--addon path/to/package, as often as needed) ----------------------
addon_lines = []
for i, arg in enumerate(argv):
    if arg != "--addon" or i + 1 >= len(argv):
        continue
    folder = os.path.abspath(argv[i + 1].rstrip("/\\"))
    name = os.path.basename(folder)
    try:
        sys.path.insert(0, os.path.dirname(folder))
        package = __import__(name)
        package.register()
        addon_lines.append(f"add-on '{name}' loaded from {folder}")
    except Exception as exc:
        addon_lines.append(f"add-on '{name}' from {folder} did not load: {type(exc).__name__}: {exc}")

started = server.start()
if not started.get("running"):
    print(f"CodeNodes host: the link did not start ({started.get('error')})", flush=True)
    sys.exit(1)
print(f"CodeNodes host: Blender {bpy.app.version_string}, port {started.get('port')}, {gpu_line}", flush=True)
for line in addon_lines:
    print(f"CodeNodes host: {line}", flush=True)
print("CodeNodes host: ready", flush=True)

while not _stop:
    if not _queue:
        time.sleep(0.05)
        continue
    due, _, function = heapq.heappop(_queue)
    if function not in _live:
        continue
    wait = due - time.perf_counter()
    if wait > 0:
        time.sleep(min(wait, 0.25))
        if due > time.perf_counter() or _stop:
            heapq.heappush(_queue, (due, next(_order), function))
            continue
    try:
        bpy.context.view_layer.update()
        again = function()
    except Exception:
        traceback.print_exc()
        again = None
    if again is None:
        _live.discard(function)
    else:
        heapq.heappush(_queue, (time.perf_counter() + again, next(_order), function))

if _option("--save-on-exit"):
    bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(_option("--save-on-exit")))
server.stop()
print("CodeNodes host: stopped", flush=True)
