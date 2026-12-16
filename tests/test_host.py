"""Blender without a window, driven the way a sandboxed assistant drives it: tools/blender_host.py
serving the link, and mcp/call.py calling tools through the MCP server.

    python tests/test_host.py                       # with a Python that has the bpy module
    python tests/test_host.py /path/to/blender      # or a Blender binary (5.2+ for the GPU checks)

It uses its own CODENODES_HOME, so it neither sees nor disturbs a Blender you have open.
"""
import importlib.util
import json
import os
import signal
import subprocess
import sys
import tempfile
import time

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
HOST, CALL = os.path.join(ROOT, "tools", "blender_host.py"), os.path.join(ROOT, "mcp", "call.py")
_checks, _failed = 0, 0


def check(cond, msg):
    global _checks, _failed
    _checks += 1
    _failed += not cond
    print(("  ok: " if cond else "FAIL: ") + msg, flush=True)


blender = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("BLENDER")
if blender:
    command = [blender, "-b", "--factory-startup", "--python", HOST, "--"]
elif importlib.util.find_spec("bpy"):
    command = [sys.executable, HOST, "--"]
else:
    print("SKIPPED: no bpy module in this Python and no Blender given")
    sys.exit(0)

work = tempfile.mkdtemp(prefix="cn_host_")
env = dict(os.environ, CODENODES_HOME=os.path.join(work, "home"))
env.pop("CODENODES_PORT", None)
saved = os.path.join(work, "saved.blend")
log = open(os.path.join(work, "host.log"), "w+", encoding="utf-8", errors="replace")
host = subprocess.Popen(command + ["--save-on-exit", saved], stdout=log, stderr=subprocess.STDOUT, env=env)


def host_log():
    log.flush()
    with open(log.name, encoding="utf-8", errors="replace") as fh:
        return fh.read()


def call(tool, args=None, *extra):
    """(exit code, parsed answer or text) from one mcp/call.py run."""
    done = subprocess.run([sys.executable, CALL, tool] + ([json.dumps(args)] if args is not None else []) + list(extra),
                          capture_output=True, text=True, env=env, timeout=600)
    text = done.stdout.strip()
    try:
        return done.returncode, json.loads(text)
    except ValueError:
        return done.returncode, text


try:
    deadline = time.time() + 180
    while time.time() < deadline and "CodeNodes host: ready" not in host_log() and host.poll() is None:
        time.sleep(0.5)
    text = host_log()
    check("CodeNodes host: ready" in text, "the host starts and says it is ready")
    has_gpu = "GPU: " in text and "no GPU" not in text
    print("  note: " + next((l for l in text.splitlines() if "port" in l and "CodeNodes host" in l), "no status line"), flush=True)

    code, got = call("status")
    check(code == 0 and isinstance(got, dict) and got.get("connected") and got["current"]["running"],
          "status, called from a shell through the MCP server, finds it")
    code, listing = call("--tools")
    check(code == 0 and all(f"\n{name}(" in "\n" + listing for name in ("web_live", "nodes_to_code", "render", "code_node")),
          "the shell lists the tools with their descriptions")

    code, got = call("scene")
    names = [o.get("name") for o in got.get("objects", [])] if isinstance(got, dict) else []
    check(code == 0 and "Cube" not in names and "Light" not in names, f"it starts with an empty scene ({names})")

    # a tree written as data, on an object that doesn't exist yet, with a material given by name
    call("material", {"name": "Bark", "color": [0.3, 0.2, 0.1]})
    tree = {"name": "Post Tree", "interface": [{"socket": "Geometry", "in_out": "OUTPUT", "type": "NodeSocketGeometry"}],
            "nodes": [{"name": "cyl", "type": "GeometryNodeMeshCylinder"},
                      {"name": "mat", "type": "GeometryNodeSetMaterial", "values": {"Material": "Bark"}},
                      {"name": "out", "type": "NodeGroupOutput"}],
            "links": [{"from": ["cyl", "Mesh"], "to": ["mat", "Geometry"]},
                      {"from": ["mat", "Geometry"], "to": ["out", "Geometry"]}]}
    code, got = call("nodes_write", {"description": tree, "apply_to": "Trunk"})
    check(code == 0 and got.get("ok") and got.get("applied", {}).get("created"),
          f"nodes_write puts a tree on a new object, with a material named in a node ({got.get('error') or got.get('warnings')})")
    code, got = call("nodes_check", {"group": "Post Tree", "on": "Trunk"})
    check(code == 0 and got.get("ok"), "and it builds")

    code, got = call("nodes_use", {"capability": "terrain", "values": {"Resolution": 24}})
    check(code == 0 and got.get("ok"), f"a library capability is built ({got.get('object') if isinstance(got, dict) else got})")
    terrain = got.get("object", "Terrain")
    code, got = call("nodes_to_code", {"path": os.path.join(work, "web", "terrain.js"), "object": terrain})
    check(code == 0 and got.get("live") and os.path.exists(os.path.join(work, "web", "terrain.js"))
          and os.path.exists(os.path.join(work, "web", "codenodes_game.js")), "and exported with Nodes to Code, live")

    shape = "param r 0.2 0.05 1\nparam h 1.0 0.2 3\nprofile\n  move 0, 0\n  line r, 0\n  line r, h\n  line 0, h\n  close\nrevolve segments 32"
    code, got = call("make", {"kind": "shape", "code": shape, "name": "Post"})
    check(code == 0 and got.get("ok") and got.get("faces", 0) > 50, "a Code Shape is built")
    code, got = call("web_shape", {"path": os.path.join(work, "post.html"), "object": "Post"})
    check(code == 0 and got.get("ok") and os.path.exists(os.path.join(work, "post.html")), "and written as a live page")
    # a shape made as a code node has two names (the object and its hidden code object): either works
    code, got = call("code_node", {"kind": "shape", "code": shape, "name": "Lamp"})
    check(code == 0 and got.get("ok") and got.get("source") != "Lamp", f"a Code Shape node is made (its code object is {got.get('source')})")
    source = got.get("source")
    code, got = call("material", {"name": "Enamel", "color": [0.8, 0.1, 0.1], "objects": ["Lamp"]})
    check(code == 0 and source in got.get("on", []), f"a material given to the object reaches its code object ({got.get('on')})")
    code, got = call("get_code", {"name": "Lamp"})
    check(code == 0 and got.get("ok") and "revolve" in got.get("code", ""), "get_code takes the object's name")
    code, got = call("web_shape", {"path": os.path.join(work, "lamp.html"), "object": "Lamp"})
    check(code == 0 and got.get("ok"), "and so does web_shape")

    code, got = call("look_at", {"target": terrain})
    check(code == 0 and got.get("ok"), f"a big object is framed (from {got.get('distance')} m)")
    blend = os.path.join(work, "copy.blend")
    code, got = call("save", {"path": blend})
    again = call("save", {"path": blend})[1]
    check(code == 0 and got.get("ok") and os.path.getsize(blend) > 10000 and not again.get("ok") and "overwrite" in again.get("error", ""),
          "save writes a .blend, and won't replace a file unless told to")

    code, got = call("web_live", {"path": os.path.join(work, "post_live.html"), "object": "Post"})
    check(code == 0 and not got.get("ok") and "web_shape" in got.get("error", ""),
          "web_live refuses a shape and names the tool that does it")

    shot = os.path.join(work, "viewport.png")
    code, got = call("viewport", {}, "--image", shot)
    if has_gpu:
        check(code == 0 and os.path.exists(shot) and os.path.getsize(shot) > 1000, "with a GPU, viewport draws the 3D view with no window")
    else:
        check(code == 1 and isinstance(got, str) and got.startswith("viewport:"), f"without a GPU, viewport says why it can't ({got})")

    picture = os.path.join(work, "look.png")
    call("light", {"style": "studio"})
    call("look_at", {"target": "Post"})
    code, got = call("render", {"samples": 4, "width": 240}, "--image", picture)
    check(code == 0 and os.path.exists(picture) and open(picture, "rb").read(8) == b"\x89PNG\r\n\x1a\n",
          "a render comes back as a picture file")

    done = subprocess.run([sys.executable, CALL, "status", "{not json"], capture_output=True, text=True, env=env)
    check(done.returncode == 1 and "not JSON" in done.stdout, "arguments that aren't JSON are refused in words")

    if has_gpu:
        code, got = call("code_node", {"kind": "particles", "template": "Firefly Swarm", "name": "Flies"})
        check(code == 0 and got.get("ok"), "a GPU particle node is built with a software or real GPU")
        call("code_stage", {"object": "Flies", "template": "Wander"})
        code, got = call("code_node", {"object": "Flies", "values": {"no such slider": 1}})
        offered = str(got.get("error", ""))
        stage_input = next((part.strip() for part in offered.split(",")
                            if part.strip().startswith("Wander.") and "Template" not in part), None)
        check(stage_input is not None, f"a chain's stage sliders are listed with the stage's name ({stage_input})")
        if stage_input:
            code, got = call("code_node", {"object": "Flies", "values": {stage_input.rstrip(")"): 0.5}})
            check(code == 0 and got.get("ok") and "note" not in got, f"and set through code_node ({got.get('error')})")
        page = os.path.join(work, "live", "index.html")
        code, got = call("web_live", {"path": page, "object": "Flies"})
        check(code == 0 and got.get("ok") and got["nodes"][0]["kind"] == "particles" and os.path.exists(page)
              and os.path.exists(os.path.join(work, "live", "codenodes_webgl.js")),
              "and web_live writes its live page, with the runtime beside it")
    else:
        print("  note: no GPU here, so the GPU code node checks were left out", flush=True)
finally:
    host.send_signal(signal.SIGTERM)
    try:
        host.wait(timeout=60)
    except subprocess.TimeoutExpired:
        host.kill()

check("CodeNodes host: stopped" in host_log() and os.path.exists(saved), "stopping it saves the scene it was asked to save")
print(("\nFAIL (log: " + log.name + ")") if _failed else f"\nALL {_checks} CHECKS PASSED", flush=True)
sys.exit(1 if _failed else 0)
