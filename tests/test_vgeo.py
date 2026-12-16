"""virtualize: handing an object to Solid Suzanne's VGEO add-on (virtualized geometry).

    blender -b --factory-startup --python tests/test_vgeo.py
    VGEO_ADDON=path/to/solidsuzanne/addons/vgeo python tests/test_vgeo.py    (the bpy module)

It needs the VGEO add-on with its native library built for this platform. It looks for it at
$VGEO_ADDON, then beside this repo (../solidsuzanne/addons/vgeo), and prints SKIPPED without it.
"""
import os
import sys
import tempfile
import traceback

import bpy
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import codenodes  # noqa: E402
from codenodes import agent  # noqa: E402

_checks = 0


class Fail(Exception):
    pass


def check(cond, msg):
    global _checks
    _checks += 1
    if not cond:
        raise Fail(msg)
    print(f"  ok: {msg}", flush=True)


def find_vgeo():
    for folder in (os.environ.get("VGEO_ADDON"),
                   os.path.join(os.path.dirname(ROOT), "solidsuzanne", "addons", "vgeo"),
                   os.path.join(os.path.dirname(ROOT), "quacktheplanet", "solidsuzanne", "addons", "vgeo")):
        if folder and os.path.isfile(os.path.join(folder, "__init__.py")):
            return os.path.abspath(folder)
    return None


def triangles(obj):
    depsgraph = bpy.context.evaluated_depsgraph_get()
    mesh = obj.evaluated_get(depsgraph).to_mesh()
    mesh.calc_loop_triangles()
    n = len(mesh.loop_triangles)
    obj.evaluated_get(depsgraph).to_mesh_clear()
    return n


def run(folder):
    work = tempfile.mkdtemp(prefix="codenodes_vgeo_")
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)

    check(not agent.virtualize("Nope")["ok"], "a missing object is explained")
    if not hasattr(bpy.types, "VGEO_OT_virtualize"):
        bpy.ops.mesh.primitive_cube_add()
        bpy.context.object.name = "Box"
        without = agent.virtualize("Box")
        check(not without["ok"] and "solidsuzanne" in without["error"],
              "without the add-on, the answer says where to get it")
        bpy.data.objects.remove(bpy.data.objects["Box"], do_unlink=True)
    sys.path.insert(0, os.path.dirname(folder))
    vgeo = __import__(os.path.basename(folder))
    if not hasattr(bpy.types, "VGEO_OT_virtualize"):
        vgeo.register()
    try:
        vgeo.native.lib()
    except Exception as exc:
        print(f"SKIPPED: VGEO's native library isn't built for this platform ({exc})", flush=True)
        return

    # a dense distance-function surface, made by code
    made = agent.make("mesh", "float sdf(vec3 p){ return sdTorus(p, 1.0, 0.35) - 0.02*sin(18.0*p.x); }",
                      name="Ring", resolution=180)
    check(made.get("ok"), f"a dense ring to virtualize ({made.get('error')})")
    want = triangles(bpy.data.objects["Ring"])
    web = os.path.join(work, "web")
    got = agent.virtualize("Ring", web=web)
    check(got["ok"], f"virtualize hands it to VGEO ({got.get('error')})")
    check(got["triangles"] == want and got.get("levels", 0) >= 5,
          f"every triangle goes in, as a hierarchy of levels ({got['triangles']:,} of {want:,}, "
          f"{got.get('levels')} levels)")
    proxy = bpy.data.objects.get(got["object"])
    check(proxy is not None and proxy.vgeo.uid and os.path.getsize(got["file"]) == got["bytes"],
          "a streaming proxy, backed by a .vgeo file of the size it says")
    ring = bpy.data.objects["Ring"]
    check(ring.hide_render and got["source"] == "Ring", "the original is hidden and kept")
    files = got.get("web", {}).get("files", [])
    check(len(files) >= 3 and all(os.path.isfile(f) for f in files)
          and any(f.endswith(".vgeow") for f in files) and got["web"]["page"].endswith(".html"),
          f"web= writes the .vgeow file, its viewer and a page ({[os.path.basename(f) for f in files]})")

    agent.light("studio")
    agent.look_at(proxy.name)
    shot = agent.render(os.path.join(work, "proxy.png"), samples=8, width=240)
    img = bpy.data.images.load(shot["path"])
    px = np.empty(len(img.pixels), np.float32)
    img.pixels.foreach_get(px)
    bpy.data.images.remove(img)
    rgb = px.reshape(-1, 4)[:, :3]
    check(shot["ok"] and rgb.std() > 0.05, f"the proxy renders in Cycles (spread {rgb.std():.3f})")

    again = agent.virtualize(proxy.name)
    check(not again["ok"] and "vgeo_web" in again["error"], "a proxy isn't virtualized twice")
    rewrite = agent.vgeo_web(proxy.name, os.path.join(work, "again"), page=False)
    check(rewrite["ok"] and rewrite["files"] == [rewrite["asset"]], "vgeo_web writes a proxy again, page or not")
    check(not agent.vgeo_web("Ring", work)["ok"], "and refuses what isn't a proxy")
    check(not agent.virtualize("Camera" if "Camera" in bpy.data.objects else "Nope")["ok"],
          "only mesh objects are taken")
    check(not agent.virtualize("Ring", cluster_size=1000)["ok"], "a cluster size out of range is explained")

    # a Geometry Nodes capability, deleting the original
    terrain = agent.nodes_use("terrain", values={"Resolution": 120})
    gone = agent.virtualize(terrain["object"], remove_source=True, cluster_size=64)
    check(gone["ok"] and gone["source"] is None and terrain["object"] not in bpy.data.objects,
          f"a capability's result goes in too, and remove_source deletes the original ({gone.get('error')})")

    # a scatter: each placed object is virtualized once, and VGEO instancers draw the copies
    ground = agent.nodes_use("terrain", values={"Size": 30, "Resolution": 40})
    bpy.ops.mesh.primitive_cone_add(vertices=48, radius1=0.6, depth=2.0)
    tree = bpy.context.object
    tree.name = "Pine"
    trees = bpy.data.collections.new("Pines")
    bpy.context.scene.collection.children.link(trees)
    for col in list(tree.users_collection):
        col.objects.unlink(tree)
    trees.objects.link(tree)
    forest = agent.nodes_use("scatter", values={"Surface Object": ground["object"], "Instances": "Pines",
                                                "Density": 0.05})
    dg = bpy.context.evaluated_depsgraph_get()
    placed = sum(1 for i in dg.object_instances if i.is_instance and i.parent
                 and i.parent.original.name == forest["object"])
    copies = agent.virtualize(forest["object"])
    if not copies["ok"] and "5.1 way" in copies.get("error", ""):
        check("Pine VGEO" in copies["error"], "a VGEO not yet updated for Blender 5.2 is named as the cause, "
                                              "with the meshes it did virtualize")
    else:
        check(copies["ok"] and copies["copies"] == placed > 10 and copies["meshes"][0]["object"] == "Pine"
              and len(copies["instancers"]) == 1,
              f"a scatter's {placed} copies go to a VGEO instancer ({copies.get('error')})")
        check([o.name for o in trees.objects] == ["Pine"] and not trees.children,
              "the placed object's proxy is kept out of the collection the scatter picks from")
    print(f"\nALL {_checks} CHECKS PASSED", flush=True)


def main():
    folder = find_vgeo()
    if folder is None:
        print("SKIPPED: the VGEO add-on (Solid Suzanne) isn't here; set VGEO_ADDON to its addons/vgeo folder",
              flush=True)
        return
    codenodes.register()
    import gpu
    if getattr(gpu, "init", None) is not None:
        try:
            gpu.init()
        except Exception:
            pass
    try:
        run(folder)
    except Fail as exc:
        print(f"FAIL: {exc}", flush=True)
        sys.exit(1)
    except Exception:
        traceback.print_exc()
        print("FAIL: exception", flush=True)
        sys.exit(1)


main()
if bpy.app.binary_path and bpy.app.background:
    sys.exit(0)
