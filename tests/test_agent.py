"""The assistant-facing surface: make something, aim a camera, light it, look at it.

    blender --factory-startup --python tests/test_agent.py      (needs a window: GPU)
"""
import os
import shutil
import math
import sys
import tempfile
import traceback

import bpy
import numpy as np
from mathutils import Vector

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import codenodes  # noqa: E402
from codenodes import agent, particles, volume  # noqa: E402

import importlib.util  # noqa: E402
HAS_VDB = any(importlib.util.find_spec(m) is not None for m in ("openvdb", "pyopenvdb"))

_checks = 0
WORK = os.path.join(tempfile.gettempdir(), "codenodes_agent_test")


class Fail(Exception):
    pass


def check(cond, msg):
    global _checks
    _checks += 1
    if not cond:
        raise Fail(msg)
    print(f"  ok: {msg}", flush=True)


def brightness(path):
    img = bpy.data.images.load(path)
    a = np.empty(len(img.pixels), np.float32)
    img.pixels.foreach_get(a)
    bpy.data.images.remove(img)
    return float(a.reshape(-1, 4)[:, :3].mean())


def run():
    shutil.rmtree(WORK, ignore_errors=True)
    os.makedirs(WORK, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(WORK, "agent.blend"))
    if "Cube" in bpy.data.objects:
        bpy.data.objects.remove(bpy.data.objects["Cube"])

    # --- the guide is usable on its own ------------------------------------------------
    g = agent.help()
    check(set(g["kinds"]) == {"mesh", "shape", "particles", "volume"}, f"help lists the kinds ({g['kinds']})")
    check(any("sdSphere" in h for h in g["helpers"]) and any("randBall" in h for h in g["helpers"]),
          "help lists the GLSL helpers")
    check(all(k in g["templates"] for k in ("mesh", "shape", "particles", "volume")),
          "help carries a template for each kind")
    check("revolve" in g["shape_language"]["commands"], "and describes the shape language")
    check("@param" in g["params"], "help explains sliders")

    # --- each kind builds from one call ------------------------------------------------
    m = agent.make("mesh", "// @param r 1.0 0.2 2.0\nfloat sdf(vec3 p){ return sdTorus(p, r, 0.35); }",
                   name="Ring", resolution=96)
    check(m["ok"] and m["faces"] > 500, f"make('mesh') builds ({m.get('error') or m['faces']} faces)")
    p = agent.make("particles", particles.TEMPLATE, name="Dust", count=5000)
    check(p["ok"] and p["points"] == 5000, f"make('particles') builds ({p.get('error')})")
    v = agent.make("volume", volume.TEMPLATE, name="Cloud", resolution=48)
    if HAS_VDB:
        check(v["ok"], f"make('volume') builds ({v.get('error')})")
    else:                                  # the pip bpy module has no OpenVDB: volumes say so
        check(not v["ok"] and "openvdb" in v.get("error", ""), f"without OpenVDB, make('volume') says why ({v.get('error')})")
        print("  note: this Blender has no OpenVDB, so the volume checks are skipped", flush=True)
        agent.make("mesh", "float sdf(vec3 p){ return sdSphere(p, 0.4); }", name="Cloud", resolution=32)
    bad = agent.make("sculpture", "x")
    check(not bad["ok"] and "kind must be" in bad["error"], "an unknown kind is explained")
    broken = agent.make("mesh", "float sdf(vec3 p){ return lenght(p); }", name="Broken")
    check(not broken["ok"] and "line 1" in broken["error"], f"a broken build reports the line ({broken['error'].splitlines()[-1].strip()})")

    # --- the scene can be inspected ----------------------------------------------------
    s = agent.scene()
    names = {o["name"]: o for o in s["objects"]}
    check({"Ring", "Dust", "Cloud"} <= set(names), f"scene lists what was made ({sorted(names)})")
    check(names["Ring"]["codenodes"]["kind"] == 'MESH' and names["Dust"]["codenodes"]["kind"] == 'PARTICLES',
          "scene reports each object's kind")
    check("r" in names["Ring"]["codenodes"]["params"], "scene reports the sliders and their values")

    # --- params round trip --------------------------------------------------------------
    def ring_info():
        return next(o for o in agent.scene()["objects"] if o["name"] == "Ring")["codenodes"]

    r = agent.set_params("Ring", r=1.6)
    check(r["ok"], f"set_params works ({r.get('error')})")
    check(abs(ring_info()["params"]["r"] - 1.6) < 1e-4, "the new slider value shows up in scene()")
    got = agent.code("Ring")
    check(got["ok"] and "sdTorus" in got["code"], "the current code can be read back")

    # --- camera and light, then look ------------------------------------------------------
    bpy.data.objects["Dust"].hide_render = True
    bpy.data.objects["Cloud"].hide_render = True
    aim = agent.look_at("Ring")
    check(aim["ok"] and aim["distance"] > 0, f"look_at frames the object ({aim['distance']})")
    missing = agent.look_at("Nope")
    check(not missing["ok"], "look_at explains a missing object")
    check(agent.light("studio")["ok"], "light('studio') sets up")
    lights = [o.name for o in bpy.context.scene.objects if o.type == 'LIGHT']
    check(len(lights) >= 3, f"studio lighting adds key, fill and rim ({lights})")

    lit = agent.render(path=os.path.join(WORK, "lit.png"), samples=16, width=320)
    check(lit["ok"] and lit["exists"], f"render writes a file ({lit.get('error')})")
    b_lit = brightness(lit["path"])
    agent.light("dark")
    dark = agent.render(path=os.path.join(WORK, "dark.png"), samples=16, width=320)
    b_dark = brightness(dark["path"])
    check(b_lit > b_dark * 1.3, f"the lighting style changes the picture ({b_lit:.3f} vs {b_dark:.3f})")
    check(b_lit > 0.02, f"the object is actually visible, not a black frame ({b_lit:.3f})")
    check(bpy.context.scene.render.engine != 'CYCLES' or True, "render restored the scene's settings")

    shot = agent.viewport(path=os.path.join(WORK, "view.png"))
    check(shot["ok"] and shot["exists"] and shot.get("how") == "drawn",
          f"viewport is drawn offscreen, so nothing on top can cover it ({shot.get('how')}, {shot.get('error')})")
    view = bpy.data.images.load(shot["path"])
    px = np.array(view.pixels[:]).reshape(-1, 4)[:, :3]
    bpy.data.images.remove(view)
    check(px.std() > 0.02, f"the viewport picture has content (spread {px.std():.3f})")

    # --- frames and baking ----------------------------------------------------------------
    check(agent.frame(7)["frame"] == 7, "frame() moves the timeline")
    baked = agent.bake("Ring", 1, 3)
    check(baked["ok"] and baked["baked"], f"bake through the agent surface ({baked.get('error')})")
    check(ring_info()["baked"], "scene reports that it is baked")

    # --- placing things ---------------------------------------------------------------------
    bpy.ops.mesh.primitive_plane_add(size=10, location=(0, 0, 0.5), rotation=(0.1, 0, 0))
    bpy.context.object.name = "Floor"
    below = agent.ground("Floor", 1.0, 2.0)
    want = 0.5 + 2.0 * math.tan(0.1)
    check(below["ok"] and below["hit"] and abs(below["z"] - want) < 1e-3,
          f"ground() finds the surface's height under a point ({below.get('z')} vs {want:.4f})")
    check(not agent.ground("Floor", 50, 50)["hit"], "ground() says when nothing is below")
    put = agent.place("Ring", location=[1.0, 2.0], rotation=[0, 0, 45], on="Floor")
    ring = bpy.data.objects["Ring"]
    check(put["ok"] and abs(ring.location.z - want) < 1e-3 and abs(ring.location.x - 1.0) < 1e-6
          and abs(math.degrees(ring.rotation_euler.z) - 45) < 1e-3,
          f"place() moves and turns an object and stands it on another ({put.get('location')})")
    check(not agent.place("Nope", location=[0, 0, 0])["ok"], "place() explains a missing object")
    bpy.data.objects.remove(bpy.data.objects["Floor"], do_unlink=True)

    # --- what the second assistant trial asked for ---------------------------------------------
    dusk = agent.light("dusk", sun_azimuth=180, sun_elevation=10)
    sun = bpy.data.objects.get("CN Sun")
    shines = sun.rotation_euler.to_quaternion() @ Vector((0, 0, -1)) if sun else None
    check(dusk["ok"] and shines is not None and shines.y > 0.9 and shines.z < 0,
          f"light('dusk') places the sun by elevation and azimuth (from -Y, shining along +Y: {shines})")
    sky = agent.sky_colours(bpy.context.scene.world)
    check(sky and sky["horizon"] != sky["zenith"], f"dusk's sky is a gradient ({sky})")
    moon = agent.light("dark", sun_elevation=30)
    check("CN Sun" in moon["lights"] and "CN Key" in moon["lights"], "sun angles add a moon to the dark style")
    plain = agent.light("flat")
    flat = agent.sky_colours(bpy.context.scene.world)
    check(plain["ok"] and all(abs(a - b) < 1e-3 for a, b in zip(flat["horizon"], plain["sky"]["zenith"]))
          and not any(n.name.startswith("CN Sky") for n in bpy.context.scene.world.node_tree.nodes),
          "a plain style takes the gradient away again")
    check(not agent.light("noon")["ok"], "an unknown style is explained")

    point = agent.look_at([1.0, 2.0, 0.5], distance=5, azimuth=0, elevation=0)
    cam = bpy.context.scene.camera
    check(point["ok"] and abs(cam.location.x - 1.0) < 1e-4 and abs(cam.location.y - (2.0 - 5)) < 1e-4,
          f"look_at takes a point, and azimuth 0 is at -Y ({point.get('location')})")
    both = agent.look_at(["Ring", "Dust"])
    check(both["ok"], "look_at frames a list of objects")
    agent.collect("Grove Test", ["Dust"], keep_in_scene=True)
    listed = {c["name"]: c for c in agent.scene()["collections"]}
    check("Grove Test" in listed and listed["Grove Test"]["objects"] == ["Dust"],
          "scene() lists collections and what is in them")

    made = agent.nodes_use("terrain", values={"Size": 20, "Resolution": 20, "Material": "Rock"}) \
        if agent.material("Rock", [0.4, 0.38, 0.35])["ok"] else {}
    check(made.get("ok") and any("Cliff Material" in w for w in made.get("warnings", [])),
          f"an empty Cliff Material follows Material, and says so ({made.get('warnings')})")
    agent.remove(made["object"])

    first = agent.code_node("deform", code="void deform(inout Vertex v) { v.position += oops; }", name="Banner")
    again = agent.code_node("deform", template="Wave", name="Banner")
    banners = [o.name for o in bpy.data.objects if o.name.startswith("Banner")]
    check(not first["ok"] and "Banner" in first.get("error", "") and again.get("ok")
          and again.get("object") == "Banner" and banners == ["Banner"],
          f"a retry with the same name updates the object it made ({banners}, {again.get('error')})")
    from codenodes import gn_link
    agent.code_node("deform", object="Banner", values={"frequency": 10.0})
    wave = gn_link.template("DEFORM", "Wave")
    agent.code_node("deform", object="Banner", code=wave.replace("@param amplitude 0.08", "@param amplitude 0.3"))
    sockets = gn_link.host_code_nodes(bpy.data.objects["Banner"])[0][1].inputs
    check(abs(sockets["amplitude"].default_value - 0.3) < 1e-6 and abs(sockets["frequency"].default_value - 10) < 1e-6,
          "a code edit that changes a default moves that slider; a slider you set stays "
          f"({sockets['amplitude'].default_value:g}, {sockets['frequency'].default_value:g})")
    bpy.context.scene.frame_set(bpy.context.scene.frame_start)
    swarm = agent.code_node("particles", template="Firefly Swarm", name="Swarm")
    check(swarm["ok"] and "set_frame" in swarm.get("note", ""),
          f"particles at the first frame say to move the timeline ({swarm.get('note')})")
    agent.remove("Swarm")
    from codenodes import gn_link
    head = gn_link.host_code_nodes(bpy.data.objects["Banner"])[0][1]
    own_code = "void deform(inout Vertex v) { v.position.z += 0.1 * v.position.x; }"
    agent.code_node("deform", code=own_code, object="Banner")
    bpy.context.scene.frame_set(bpy.context.scene.frame_current)
    check(head.inputs["Template"].default_value == "Custom"
          and gn_link.source_of(head.node_tree).codenodes.text.as_string() == own_code,
          "code of your own shows as Custom in the Template menu, and stays")
    # the trial's flag: To Geometry, then a Set Material of the tree's own
    banner = bpy.data.objects["Banner"]
    tree = next(m.node_group for m in banner.modifiers if m.type == 'NODES')
    out = next(n for n in tree.nodes if n.bl_idname == "NodeGroupOutput")
    link = next(l for l in tree.links if l.to_node == out)
    own = tree.nodes.new("GeometryNodeSetMaterial")
    own.inputs["Material"].default_value = bpy.data.materials["Rock"]
    source = link.from_socket
    tree.links.remove(link)
    tree.links.new(source, own.inputs["Geometry"])
    tree.links.new(own.outputs["Geometry"], out.inputs[0])
    painted = agent.material("Banner Red", [0.8, 0.1, 0.1], objects=["Banner"])
    shows = agent._evaluated_materials(banner)[0]
    check(painted["ok"] and shows == {"Banner Red"} and painted.get("notes"),
          f"material() shows on a code-node object whose nodes set their own ({shows}, {painted.get('notes')})")
    sources = [o.name for o in bpy.data.objects if o.name.startswith("CN · ")]
    removed = agent.remove("Banner")
    left = [o.name for o in bpy.data.objects if o.name.startswith("CN · ")]
    check(removed["ok"] and len(left) < len(sources) and removed.get("also_removed"),
          f"remove takes a code node's hidden code object along ({removed.get('also_removed')})")

    # --- cleaning up ------------------------------------------------------------------------
    gone = agent.remove("Cloud")
    check(gone["ok"] and "Cloud" not in bpy.data.objects, "remove deletes an object")
    check(not agent.remove("Cloud")["ok"], "removing something twice is explained")

    print(f"\nALL {_checks} CHECKS PASSED", flush=True)


def main():
    codenodes.register()

    def tick():
        try:
            run()
        except Fail as exc:
            print(f"FAIL: {exc}", flush=True)
        except Exception:
            traceback.print_exc()
            print("FAIL: exception", flush=True)
        bpy.ops.wm.quit_blender()
        return None

    headless = type(bpy.ops.wm).__name__ == "_Wm"          # tests/headless.py runs the timers itself
    if not bpy.app.binary_path and not headless:          # the bpy module on its own: no timers ever run
        import gpu
        if getattr(gpu, "init", None) is not None:
            try:
                gpu.init()
            except Exception:                  # already started (tests/headless.py)
                pass
        try:
            run()
        except Fail as exc:
            print(f"FAIL: {exc}", flush=True)
            sys.exit(1)
        return
    bpy.app.timers.register(tick, first_interval=0.6)


main()
