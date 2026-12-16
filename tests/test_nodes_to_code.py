"""Nodes to Code: Geometry Nodes trees written as JavaScript, checked against Blender.

    blender -b --factory-startup --python tests/test_nodes_to_code.py

Each case is a small tree. Blender evaluates it, Nodes to Code exports it, and Node.js (which
must be on PATH) runs the exported module: the vertices have to land where Blender put them
and the faces have to be the same faces. Then the library's terrain and scatter, a frozen
export, and the game side (collision shapes, levels of detail, meshlets).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

import bpy
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import codenodes  # noqa: E402
from codenodes import agent  # noqa: E402
from codenodes.gn import serialize, tocode  # noqa: E402
from codenodes.gn.builder import Graph  # noqa: E402

_checks = 0
_failed = False


def check(cond, msg):
    global _checks, _failed
    _checks += 1
    print(("  ok: " if cond else "FAIL: ") + msg, flush=True)
    if not cond:
        _failed = True


CASES = {}


def case(fn):
    CASES[fn.__name__] = fn
    return fn


def N(g, kind, inputs=None, **settings):
    return g.node("GeometryNode" + kind, inputs or {}, **settings)


def grid(g, n=6, size=4.0):
    return N(g, "MeshGrid", {"Size X": size, "Size Y": size, "Vertices X": n, "Vertices Y": n})["Mesh"]


def realize(g, geo):
    return N(g, "RealizeInstances", {"Geometry": geo})["Geometry"]



@case
def cube(g):
    return N(g, "MeshCube", {"Size": (1, 2, 3)})["Mesh"]


@case
def cube345(g):
    return N(g, "MeshCube", {"Size": (1, 2, 3), "Vertices X": 3, "Vertices Y": 4, "Vertices Z": 5})["Mesh"]


@case
def cone(g):
    return N(g, "MeshCone", {"Vertices": 12, "Radius Top": 0.0, "Radius Bottom": 1.0, "Depth": 2.0})["Mesh"]


@case
def cone_fan(g):
    return N(g, "MeshCone", {"Vertices": 7, "Side Segments": 3, "Fill Segments": 2, "Radius Top": 0.4, "Radius Bottom": 1.2, "Depth": 2.0}, fill_type="TRIANGLE_FAN")["Mesh"]


@case
def cone_open(g):
    return N(g, "MeshCone", {"Vertices": 9, "Side Segments": 2, "Radius Top": 0.5, "Radius Bottom": 1.0, "Depth": 1.0}, fill_type="NONE")["Mesh"]


@case
def cylinder(g):
    return N(g, "MeshCylinder", {"Vertices": 10, "Side Segments": 2, "Fill Segments": 2, "Radius": 0.7, "Depth": 1.5})["Mesh"]


@case
def sphere(g):
    return N(g, "MeshUVSphere", {"Segments": 9, "Rings": 6, "Radius": 1.3})["Mesh"]


@case
def circle_ngon(g):
    return N(g, "MeshCircle", {"Vertices": 11, "Radius": 2.0}, fill_type="NGON")["Mesh"]


@case
def circle_fan(g):
    return N(g, "MeshCircle", {"Vertices": 5, "Radius": 2.0}, fill_type="TRIANGLE_FAN")["Mesh"]


@case
def moved(g):
    rot = g.node("FunctionNodeEulerToRotation", {"Euler": (0.3, -0.7, 1.1)})["Rotation"]
    return N(g, "Transform", {"Geometry": cube345(g), "Translation": (1, -2, 0.5), "Rotation": rot, "Scale": (1.5, 0.5, 2)})["Geometry"]


@case
def joined(g):
    return g.join(cube(g), sphere(g), cone_fan(g))


@case
def scatter_random(g):
    return N(g, "DistributePointsOnFaces", {"Mesh": grid(g), "Density": 6.0, "Seed": 3})["Points"]


@case
def scatter_poisson(g):
    return N(g, "DistributePointsOnFaces", {"Mesh": grid(g, 9), "Distance Min": 0.35, "Density Max": 20.0, "Seed": 7}, distribute_method="POISSON")["Points"]


@case
def scatter_field(g):
    pos = g.separate(g.position())
    dens = g.math("MULTIPLY", g.math("ADD", pos["X"], 2.0), 4.0)
    sel = g.compare("GREATER_THAN", pos["Y"], -1.0)
    return N(g, "DistributePointsOnFaces", {"Mesh": grid(g, 9), "Density": dens, "Selection": sel, "Seed": 11})["Points"]


@case
def instanced(g):
    hills = N(g, "SetPosition", {"Geometry": grid(g, 12, 8.0), "Offset": g.xyz(0, 0, g.math("SINE", g.separate(g.position())["X"]))})["Geometry"]
    pts = N(g, "DistributePointsOnFaces", {"Mesh": hills, "Distance Min": 0.5, "Density Max": 3.0, "Seed": 2}, distribute_method="POISSON")
    scale = g.random("FLOAT", 0.5, 1.5, 4)
    turn = g.node("FunctionNodeEulerToRotation", {"Euler": g.xyz(0, 0, g.random("FLOAT", 0.0, 6.28, 9))})["Rotation"]
    rot = g.node("FunctionNodeRotateRotation", {"Rotation": pts["Rotation"], "Rotate By": turn}, rotation_space="LOCAL")["Rotation"]
    inst = N(g, "InstanceOnPoints", {"Points": pts["Points"], "Instance": cone(g), "Rotation": rot, "Scale": g.xyz(scale, scale, scale)})["Instances"]
    return realize(g, g.join(hills, inst))


@case
def smooth_instanced(g):
    ball = N(g, "SetShadeSmooth", {"Geometry": N(g, "MeshUVSphere", {"Segments": 16, "Rings": 8, "Radius": 3.0})["Mesh"], "Shade Smooth": True})["Geometry"]
    pts = N(g, "DistributePointsOnFaces", {"Mesh": ball, "Density": 1.0, "Seed": 5})
    inst = N(g, "InstanceOnPoints", {"Points": pts["Points"], "Instance": N(g, "MeshCube", {"Size": (0.1, 0.1, 0.6)})["Mesh"], "Rotation": pts["Rotation"]})["Instances"]
    return realize(g, inst)


@case
def delete_faces(g):
    return N(g, "DeleteGeometry", {"Geometry": grid(g, 8), "Selection": g.compare("GREATER_THAN", g.separate(g.position())["X"], 0.3)}, domain="FACE")["Geometry"]


@case
def delete_points(g):
    return N(g, "DeleteGeometry", {"Geometry": sphere(g), "Selection": g.compare("GREATER_THAN", g.separate(g.position())["Z"], 0.3)}, domain="POINT")["Geometry"]


@case
def face_points(g):
    return N(g, "MeshToPoints", {"Mesh": sphere(g)}, mode="FACES")["Points"]


@case
def near(g):
    box = N(g, "Transform", {"Geometry": cube(g), "Translation": (0.3, 0.2, 1.5)})["Geometry"]
    d = N(g, "Proximity", {"Geometry": box, "Sample Position": g.position()}, target_element="FACES")
    return N(g, "SetPosition", {"Geometry": grid(g, 15), "Offset": g.xyz(0, 0, d["Distance"])})["Geometry"]


@case
def near_points(g):
    d = N(g, "Proximity", {"Geometry": N(g, "Transform", {"Geometry": sphere(g), "Translation": (0.3, 0.2, 2.5)})["Geometry"], "Sample Position": g.position()}, target_element="POINTS")
    return N(g, "SetPosition", {"Geometry": grid(g, 15), "Position": d["Position"]})["Geometry"]


@case
def rays(g):
    ball = N(g, "Transform", {"Geometry": N(g, "MeshUVSphere", {"Segments": 24, "Rings": 12, "Radius": 1.5})["Mesh"], "Translation": (0.2, -0.1, 0)})["Geometry"]
    high = N(g, "SetPosition", {"Geometry": grid(g, 21), "Offset": (0, 0, 5)})["Geometry"]
    hit = N(g, "Raycast", {"Target Geometry": ball, "Ray Direction": (0.1, 0, -1), "Ray Length": 20.0})
    where = g.switch("VECTOR", hit["Is Hit"], g.position(), g.vmath("ADD", hit["Hit Position"], g.vmath("SCALE", hit["Hit Normal"], scale=0.25)))
    return N(g, "SetPosition", {"Geometry": high, "Position": where})["Geometry"]


@case
def boxed(g):
    return N(g, "BoundBox", {"Geometry": moved(g)})["Bounding Box"]


@case
def flipped(g):
    f = N(g, "FlipFaces", {"Mesh": sphere(g)})["Mesh"]
    return N(g, "SetPosition", {"Geometry": f, "Offset": g.vmath("SCALE", g.node("GeometryNodeInputNormal")["Normal"], scale=0.3)})["Geometry"]


@case
def smooth_normals(g):
    s = N(g, "SetShadeSmooth", {"Geometry": cone_fan(g), "Shade Smooth": True})["Geometry"]
    return N(g, "SetPosition", {"Geometry": s, "Offset": g.vmath("SCALE", g.node("GeometryNodeInputNormal")["Normal"], scale=0.3)})["Geometry"]


@case
def sampled(g):
    src = sphere(g)
    idx = N(g, "SampleNearest", {"Geometry": src, "Sample Position": g.position()})["Index"]
    val = N(g, "SampleIndex", {"Geometry": src, "Value": g.vmath("SCALE", g.position(), scale=2.0), "Index": idx}, data_type="FLOAT_VECTOR")["Value"]
    return N(g, "SetPosition", {"Geometry": grid(g, 10), "Position": val})["Geometry"]


@case
def instance_moves(g):
    pts = N(g, "MeshToPoints", {"Mesh": grid(g, 4)})["Points"]
    inst = N(g, "InstanceOnPoints", {"Points": pts, "Instance": cube345(g), "Rotation": g.node("FunctionNodeEulerToRotation", {"Euler": (0.2, 0.4, 0.9)})["Rotation"]})["Instances"]
    a = N(g, "TranslateInstances", {"Instances": inst, "Translation": (0.5, 0, 1), "Local Space": True})["Instances"]
    b = N(g, "ScaleInstances", {"Instances": a, "Scale": (0.5, 1.5, 1), "Center": (0.2, 0, 0), "Local Space": True})["Instances"]
    c = N(g, "RotateInstances", {"Instances": b, "Rotation": g.node("FunctionNodeEulerToRotation", {"Euler": (0.0, 0.5, 0.3)})["Rotation"], "Pivot Point": (0, 0.3, 0), "Local Space": True})["Instances"]
    d = N(g, "TranslateInstances", {"Instances": c, "Translation": (0, 0.2, 0), "Local Space": False})["Instances"]
    e = N(g, "ScaleInstances", {"Instances": d, "Scale": (1.2, 1, 0.8), "Center": (0, 0.1, 0), "Local Space": False})["Instances"]
    f = N(g, "RotateInstances", {"Instances": e, "Rotation": g.node("FunctionNodeEulerToRotation", {"Euler": (0.3, 0.0, 0.3)})["Rotation"], "Pivot Point": (0.1, 0, 0), "Local Space": False})["Instances"]
    return realize(g, f)


@case
def loose_points(g):
    return N(g, "Points", {"Count": 40, "Position": g.random("FLOAT_VECTOR", (-1, -1, 0), (1, 1, 2), 5)})["Geometry"]


def dump(obj, path):
    """What Blender makes of an object, for the JavaScript side to compare with."""
    depsgraph = bpy.context.evaluated_depsgraph_get()
    depsgraph.update()
    geometry = obj.evaluated_get(depsgraph).evaluated_geometry()
    out = {}
    mesh = geometry.mesh
    if mesh is not None and len(mesh.vertices):
        pos = np.empty(len(mesh.vertices) * 3, np.float32)
        mesh.vertices.foreach_get("co", pos)
        corners = np.empty(len(mesh.loops), np.int32)
        mesh.loops.foreach_get("vertex_index", corners)
        starts = np.empty(len(mesh.polygons), np.int32)
        mesh.polygons.foreach_get("loop_start", starts)
        out["mesh"] = {"positions": pos.tolist(), "cornerVerts": corners.tolist(),
                       "faceOffsets": starts.tolist() + [len(mesh.loops)]}
    cloud = geometry.pointcloud
    if cloud is not None and len(cloud.points):
        pos = np.empty(len(cloud.points) * 3, np.float32)
        cloud.attributes["position"].data.foreach_get("vector", pos)
        out["points"] = {"positions": pos.tolist()}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f)


def export(obj, folder, name, listed):
    dump(obj, os.path.join(folder, name + ".json"))
    report = tocode.export(obj, os.path.join(folder, name + ".js"))
    listed.append({"name": name, "live": report.get("live"), "reason": report.get("reason"),
                   "node": report.get("node")})
    return report


def evaluated_points(obj):
    """Positions, and the color and value a code node gives each vertex, as Blender has them."""
    depsgraph = bpy.context.evaluated_depsgraph_get()
    mesh = obj.evaluated_get(depsgraph).to_mesh()
    out = {"positions": [c for v in mesh.vertices for c in v.co]}
    for name in ("color", "value"):
        a = mesh.attributes.get(name)
        if a is not None and a.domain == 'POINT':
            out[name] = [x for d in a.data for x in (tuple(d.color) if hasattr(d, "color") else (d.value,))]
    obj.evaluated_get(depsgraph).to_mesh_clear()
    return out


def code_nodes(folder):
    """Code nodes: a GPU deform node's GLSL travels with the module. Needs Blender's GPU."""
    import gpu
    if getattr(gpu, "init", None) is not None:
        try:
            gpu.init()
        except Exception:
            pass
    made = agent.code_node("deform", template="Wave", name="Flag")
    if not made.get("ok"):
        print(f"  note: no GPU here, so code nodes were not checked ({made.get('error')})", flush=True)
        return []
    out = os.path.join(folder, "code")
    os.makedirs(out, exist_ok=True)
    bpy.context.scene.frame_set(12)
    cases = []

    def export_case(name, obj):
        got = agent.nodes_to_code(os.path.join(out, name + ".js"), object=obj, page=False)
        with open(os.path.join(out, name + ".json"), "w", encoding="utf-8") as f:
            json.dump(evaluated_points(bpy.data.objects[obj]), f)
        cases.append(name)
        return got

    got = export_case("wave", "Flag")
    check(got.get("ok") and got.get("live") and got.get("code") == ["Flag"],
          f"a GPU deform code node exports live, its GLSL in the module ({got.get('reason') or got.get('code')})")
    check({"Flag.amplitude", "Flag.frequency", "Flag.speed"} <= set(got.get("inputs", [])),
          "its sliders are the module's inputs")
    check(got.get("gpu", {}).get("available") and got["gpu"].get("code"),
          "and the GPU form runs it in the vertex shader")
    stage = agent.code_stage("Flag", template="Bend")
    check(stage.get("ok"), f"a Bend stage goes after it ({stage.get('error')})")
    bpy.context.scene.frame_set(13)          # without the host's timers, Blender redraws code on a frame change
    bpy.context.scene.frame_set(12)
    got = export_case("wave_bend", "Flag")
    check(got.get("ok") and got.get("live") and any(i.startswith("Bend.") for i in got.get("inputs", [])),
          "a chain of code stages exports live, every stage's sliders included")
    check(got.get("code") == ["Flag", "Bend"], f"the answer's code lists every stage of the chain ({got.get('code')})")
    text = open(os.path.join(out, "wave_bend.js"), encoding="utf-8").read()
    check("export const matrix = [" in text and "matrix, inputs" in text,
          "the module carries the object's place in Blender as matrix")

    sparks = agent.code_node("particles", template=None, name="Sparks")
    if sparks.get("ok"):
        got = agent.nodes_to_code(os.path.join(out, "sparks.js"), object="Sparks", page=False)
        check(got.get("ok") and got.get("live") is False and "web_live" in str(got.get("reason")),
              f"GPU particles export frozen and say where they run live ({got.get('reason')})")
    return cases


def browser_check(folder, cases):
    """build() runs the code node with WebGL2, so the check runs in a browser (Playwright)."""
    node = shutil.which("node")
    if node is None:
        print("  note: Node.js is not on PATH, so code nodes were not run in a browser", flush=True)
        return
    run = subprocess.run([node, os.path.join(ROOT, "tests", "nodes_to_code_gpu.cjs"), os.path.join(folder, "code"),
                          *cases], capture_output=True, text=True, timeout=600)
    lines = run.stdout.strip().splitlines()
    try:
        results = json.loads(lines[-1])
    except (IndexError, ValueError):
        results = None
    if results is not None and results.get("skipped"):
        print(f"  note: {results['skipped']}", flush=True)
        return
    check(results is not None, f"a browser ran the code-node modules{'' if results else ': ' + (run.stderr or run.stdout)[-800:]}")
    for entry in (results or {}).get("cases", []):
        check(entry["ok"], f"{entry['name']}: {entry['note']}")


def nested_collections(folder, listed, terrain):
    """Trees made of a trunk and a crown, each tree its own child collection (trial 2 found them split)."""
    grove = bpy.data.collections.new("Grove")
    bpy.context.scene.collection.children.link(grove)

    def put(obj, coll):
        for c in list(obj.users_collection):
            c.objects.unlink(obj)
        coll.objects.link(obj)
        return obj

    for name, x, offset in (("Oak", 3.0, (3.0, 0.0, 0.0)), ("Pine", -2.0, (0.0, 0.0, 0.0))):
        tree = bpy.data.collections.new(name)
        grove.children.link(tree)
        tree.instance_offset = offset
        bpy.ops.mesh.primitive_cylinder_add(vertices=6, radius=0.15, depth=1.0, location=(x, 0, 0.5))
        put(bpy.context.object, tree).name = name + " Trunk"
        bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=1, radius=0.6, location=(x, 0, 1.4))
        put(bpy.context.object, tree).name = name + " Crown"
    bpy.ops.mesh.primitive_cube_add(size=0.4, location=(0, 2, 0.2))
    put(bpy.context.object, grove).name = "Grove Rock"
    grove.instance_offset = (0.5, 0.0, 0.0)

    # every switch of Collection Info, realized, against Blender
    for separate in (False, True):
        for reset in (False, True):
            for space in ("ORIGINAL", "RELATIVE"):
                name = f"grove_{'sep' if separate else 'whole'}_{'reset' if reset else 'keep'}_{space.lower()}"
                tree = bpy.data.node_groups.new("T " + name, "GeometryNodeTree")
                tree.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
                info = tree.nodes.new("GeometryNodeCollectionInfo")
                info.transform_space = space
                info.inputs["Collection"].default_value = grove
                info.inputs["Separate Children"].default_value = separate
                info.inputs["Reset Children"].default_value = reset
                real = tree.nodes.new("GeometryNodeRealizeInstances")
                out = tree.nodes.new("NodeGroupOutput")
                tree.links.new(info.outputs["Instances"], real.inputs["Geometry"])
                tree.links.new(real.outputs["Geometry"], out.inputs["Geometry"])
                obj = bpy.data.objects.new("o " + name, bpy.data.meshes.new("m " + name))
                obj.location = (1.0, -2.0, 0.5)
                obj.rotation_euler = (0.0, 0.0, 0.7)
                bpy.context.scene.collection.objects.link(obj)
                obj.modifiers.new("gn", "NODES").node_group = tree
                report = export(obj, folder, name, listed)
                check(report.get("live"), f"{name}: Collection Info with child collections exports live "
                                          f"({report.get('reason')})")

    # the scatter capability picking whole trees: each picked instance is a trunk with its crown
    scatter = agent.nodes_use("scatter", values={
        "Surface Object": terrain, "Density": 0.04, "Spacing": 2.5, "Seed": 4, "Realize": True,
        "Instances": "Grove"})
    report = export(bpy.data.objects[scatter["object"]], folder, "scatter_grove", listed)
    check(report.get("live"), "a scatter of a collection of tree collections exports live")


def main():
    codenodes.register()
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    folder = tempfile.mkdtemp(prefix="cn_nodes_to_code_")
    listed = []

    # ---- node by node -----------------------------------------------------------------------
    for name, make in CASES.items():
        g = Graph("T " + name)
        g.output("Geometry", "geometry", make(g))
        tree = serialize.write(g.data(), name="T " + name)
        obj = bpy.data.objects.new("o " + name, bpy.data.meshes.new("m " + name))
        bpy.context.scene.collection.objects.link(obj)
        obj.modifiers.new("gn", "NODES").node_group = tree
        export(obj, folder, name, listed)

    # ---- the library: a terrain, and a scatter over it -------------------------------------------
    terrain = agent.nodes_use("terrain", values={"Size": 60, "Resolution": 60, "Height": 3,
                                                 "Canyon Depth": 8, "Canyon Width": 5, "Seed": 3})
    report = export(bpy.data.objects[terrain["object"]], folder, "terrain", listed)
    check(report.get("live") and report["gpu"]["available"],
          f"the terrain capability exports live, with a GPU form ({report.get('bytes')} bytes)")
    check(set(report["gpu"].get("skips", [])) <= {"materials", "smooth shading"},
          f"its shader says what it leaves to the page: {report['gpu'].get('skips')}")

    things = bpy.data.collections.new("Things")
    bpy.context.scene.collection.children.link(things)
    for i in range(2):
        if i:
            bpy.ops.mesh.primitive_ico_sphere_add(radius=0.8, subdivisions=1)
        else:
            bpy.ops.mesh.primitive_cube_add(size=0.6)
        thing = bpy.context.object
        thing.name = f"Thing{i}"
        for coll in list(thing.users_collection):
            coll.objects.unlink(thing)
        things.objects.link(thing)
    clear = bpy.data.collections.new("Clear")
    bpy.context.scene.collection.children.link(clear)
    bpy.ops.mesh.primitive_cube_add(size=14, location=(5, 5, 0))
    house = bpy.context.object
    for coll in list(house.users_collection):
        coll.objects.unlink(house)
    clear.objects.link(house)
    scatter = agent.nodes_use("scatter", values={
        "Surface Object": terrain["object"], "Density": 0.05, "Spacing": 2.0, "Seed": 9, "Realize": True,
        "Instances": "Things", "Keep Clear Of": "Clear", "Clear Distance": 3.0, "Align to Surface": True})
    report = export(bpy.data.objects[scatter["object"]], folder, "scatter", listed)
    check(report.get("live"), "the scatter capability exports live: a collection's objects, kept clear of "
                              "another collection, on the terrain")
    surface = next((o for o in report.get("objects", []) if o["object"] == terrain["object"]), {})
    check(surface.get("replaceable") and surface.get("input") == "Surface Object"
          and any("as it stood at export" in n and "Surface Object" in n for n in report.get("notes", [])),
          "the report says the terrain it reads is a copy, and names the input that replaces it")

    # ---- nested collections: a child collection is one piece, as in Blender -------------------------
    nested_collections(folder, listed, terrain["object"])

    # ---- a tree with a node that can't be written yet is exported frozen ---------------------------
    g = Graph("T frozen")
    ball = g.node("GeometryNodeMeshUVSphere", {"Segments": 12, "Rings": 6})["Mesh"]
    g.output("Geometry", "geometry", g.node("GeometryNodeSubdivisionSurface", {"Mesh": ball, "Level": 1})["Mesh"])
    tree = serialize.write(g.data(), name="T frozen")
    obj = bpy.data.objects.new("o frozen", bpy.data.meshes.new("m frozen"))
    bpy.context.scene.collection.objects.link(obj)
    obj.modifiers.new("gn", "NODES").node_group = tree
    report = export(obj, folder, "frozen", listed)
    listed[-1]["frozen"] = True
    check(report.get("ok") and report.get("live") is False and "Subdivision Surface" in str(report.get("reason")),
          f"a tree with a node that can't be written is exported frozen, and says why ({report.get('reason')})")
    check(any(m["type"] == "GeometryNodeSubdivisionSurface" for m in report.get("missing", [])),
          "the report lists the node types that are missing")
    refused = tocode.export(tree, os.path.join(folder, "refused.js"))
    check(not refused.get("ok") and "Subdivision Surface" in refused.get("error", ""),
          "a bare node group has no mesh to freeze, so that export is refused")
    cover = tocode.coverage(bpy.data.node_groups["CN Terrain"])
    check(cover["nodes"] > 40 and all(m["count"] > 0 for m in cover["missing"]),
          f"coverage() counts a tree's nodes ({cover['nodes']}) and names what is missing "
          f"({[m['name'] for m in cover['missing']]})")

    # ---- the assistant's way in: module, runtime and a page ---------------------------------------
    out = os.path.join(folder, "page")
    got = agent.nodes_to_code(os.path.join(out, "terrain.js"), object=terrain["object"], title="Terrain")
    page = open(got["page"], encoding="utf-8").read() if got.get("page") else ""
    check(got.get("ok") and got.get("live") and all(os.path.exists(os.path.join(out, f)) for f in tocode.RUNTIME_FILES),
          "agent.nodes_to_code writes the module and the runtime it imports")
    check('"./terrain.js"' in page and "__MODULE__" not in page and "__THREE__" not in page and "<title>Terrain</title>" in page,
          "and a three.js page that loads it")
    check(json.dumps(got) and not agent.nodes_to_code(os.path.join(out, "x.js"), object="Nope")["ok"],
          "its answer is plain data, and an object that isn't there is refused")
    by_group = agent.nodes_to_code(os.path.join(out, "group.js"), group="CN Terrain", page=False)
    check(by_group.get("ok") and by_group.get("live") and "page" not in by_group, "a node group exports on its own too")

    # ---- CodeNodes code nodes inside a tree ---------------------------------------------------------
    code_cases = code_nodes(folder)

    # ---- the JavaScript side ---------------------------------------------------------------------
    with open(os.path.join(folder, "cases.json"), "w", encoding="utf-8") as f:
        json.dump(listed, f)
    with open(os.path.join(folder, "package.json"), "w", encoding="utf-8") as f:
        f.write('{"type": "module"}')
    node = shutil.which("node")
    if node is None:
        print("  note: Node.js is not on PATH, so the exported modules were not run", flush=True)
    else:
        run = subprocess.run([node, os.path.join(ROOT, "tests", "nodes_to_code_check.mjs"), folder],
                             capture_output=True, text=True)
        try:
            results = json.loads(run.stdout.strip().splitlines()[-1])
        except (IndexError, ValueError):
            results = None
        check(results is not None, f"Node.js ran the exported modules{'' if results else ': ' + run.stderr[-600:]}")
        for entry in (results or {}).get("cases", []):
            check(entry["ok"], f"{entry['name']}: {entry['note']}")
        for entry in (results or {}).get("game", []):
            check(entry["ok"], f"{entry['name']}: {entry['note']}")
    if code_cases:
        browser_check(folder, code_cases)
    print(f"NODES TO CODE {folder}")

    print(("\nFAIL" if _failed else f"\nALL {_checks} CHECKS PASSED"), flush=True)


main()
