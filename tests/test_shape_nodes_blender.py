"""Code Shapes as Geometry Nodes: the node tree builds the same mesh the add-on does.

    blender -b --factory-startup --python tests/test_shape_nodes_blender.py

Every shape is built twice, by the add-on's Python build (shape_build.build_into) and by
the node tree shape_nodes compiles, at several slider values, and the two are compared:
without booleans they must have the same vertices (to float precision), faces and volume;
with booleans the same volume, genus and closedness (the add-on tidies flat faces after a
boolean, which nodes can't, so the face counts there can differ). The noise group is
checked against expr.py number for number, and a saved file reopens and still builds.
"""
import os
import sys
import tempfile
import traceback

import bpy
import math
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from codenodes import shape_build, shape_nodes  # noqa: E402
from codenodes.shapes import TEMPLATE, expr, language  # noqa: E402

_checks = 0


class Fail(Exception):
    pass


def check(cond, msg):
    global _checks
    _checks += 1
    if not cond:
        raise Fail(msg)
    print(f"  ok: {msg}", flush=True)


def example(name):
    with open(os.path.join(ROOT, "examples", "shapes", name + ".shape"), encoding="utf-8") as fh:
        return fh.read()


SQUARE = """
part plate
  profile
    move -0.05, -0.05
    line {b}
    line 0.05, 0.05
    line {d}
    close
  extrude 0.02
"""

PLATE = """
param w 0.1 0.05 0.2
param r 0.008 0.002 0.012
part plate
  profile
    move -w / 2, -0.03      round r
    line w / 2, -0.03       round r
    line w / 2, 0.03        chamfer 0.006
    line -w / 2, 0.03       round r
    close
  extrude 0.012 round 0.003
part knob
  profile
    move 0, 0.012
    line 0.012, 0.012
    line 0.012, 0.03       round 0.004
    line 0, 0.03
  revolve
part rail
  profile
    move -0.004, 0         chamfer 0.001
    line 0.004, 0          chamfer 0.001
    line 0.004, 0.006      round 0.002
    line -0.004, 0.006     round 0.002
    close
  extrude 0.05 axis y
"""

PART_RING = """
param turn 270 30 330
param wide 0.03 0.01 0.05
part ring
  profile
    move 0.02, 0
    line 0.02 + wide, 0
    line 0.02 + wide, 0.01
    line 0.02, 0.01
    close
  revolve segments 12 degrees turn
part back
  profile
    move 0.03, 0.02
    line 0.03, 0.03
    line 0.05, 0.03
    line 0.05, 0.02
    close
  revolve segments 9 degrees turn / 2
"""

TURNS = """
param n 6 1 12
param lean 20 0 45
let reach = 0.1 + 0.02 * n
part cam
  profile
    move 0, 0
    line 0.05, 0
    arc 0.06, 0.01 radius 0.01
    line 0.06, 0.1
    line 0, 0.1
  revolve segments 16 degrees 270
part spike
  profile
    move -0.01, -0.01
    line 0.01, -0.01
    line 0.01, 0.01
    line -0.01, 0.01
    close
  extrude 0.05 taper 0
  translate reach, 0, 0
part fins
  profile
    move 0, 0
    line 0.04, 0
    line 0.04 if n > 3 else 0.03, 0.01
    line 0, 0.01
    close
  extrude 0.004 steps 2 taper 0.5 axis x
  rotate 0, lean, 0
  translate 0.2, 0, 0
  array n around z
part pair
  profile
    move 0.01, 0
    line 0.02, 0
    line 0.02, 0.03
    line 0.01, 0.03
    close
  revolve segments 10
  scale 1, 1, -1
  translate 0, 0.3, 0
  mirror x
"""

ROCK = """
param rough 0.004 0 0.01
part rock
  profile
    move 0, 0
    curve x = 0.05 + rough * noise(t * 12, 3.5) - 0.002 * voronoi(t * 9, 1.5)  y = 0.12 * t
    line 0, 0.12
  revolve
"""

CLASSIC = "detail classic\n" + PLATE

SURFACES = """
param r 0.05 0.02 0.1
param a 0.0 0 0.02
param n 16 6 40
def ball(u, v) = (r * sin(v * pi) * cos(u * tau), r * sin(v * pi) * sin(u * tau), -r * cos(v * pi))
def donut(u, v) = ((0.06 + 0.02 * cos(v * tau)) * cos(u * tau), (0.06 + 0.02 * cos(v * tau)) * sin(u * tau), 0.02 * sin(v * tau))
def sheet(u, v) = (u * 0.1, v * 0.1, 0.01 * sin(u * tau) * sin(v * pi))
def cone(u, v) = ((0.05 - 0.05 * v + a * v) * cos(u * tau), (0.05 - 0.05 * v + a * v) * sin(u * tau), 0.1 * v)
part ball
  surface ball
part donut
  surface donut around n
  translate 0.2, 0, 0
part sheet
  surface sheet
  translate -0.2, 0, 0
part cone
  surface cone
  translate 0, 0.2, 0
"""

FINISHING = """
param bump 0.002 0 0.005
param reach 0.01 0.004 0.02
def ball(u, v) = (0.02 * sin(v * pi) * cos(u * tau), 0.02 * sin(v * pi) * sin(u * tau), -0.02 * cos(v * pi))
def donut(u, v) = ((0.045 + 0.006 * cos(v * tau)) * cos(u * tau), (0.045 + 0.006 * cos(v * tau)) * sin(u * tau), 0.02 + 0.006 * sin(v * tau))
part knob
  profile
    move 0, 0
    line 0.03, 0
    line 0.03, 0.04
    line 0, 0.04
  revolve
  displace bump * noise(x * 60, y * 60, z * 60) refine 2
part cap
  surface ball
  translate 0, 0, 0.06
  displace 0.001 * sin(z * 400)
part ring
  surface donut
  displace -0.004 * clamp(1 - distance(knob) / reach, 0, 1)
part block
  profile
    move -0.01, -0.01
    line 0.01, -0.01
    line 0.01, 0.01
    line -0.01, 0.01
    close
  extrude 0.02
  translate 0.08, 0, 0
  displace 0.002 * (1 - smoothstep(0, 0.03, distance(cap))) refine 1
"""

RELAX = """
param rounds 6 0 20
param soft 0.6 0 1
def ball(u, v) = (0.05 * sin(v * pi) * cos(u * tau), 0.05 * sin(v * pi) * sin(u * tau), -0.05 * cos(v * pi))
part rock
  surface ball around 24 along 12
  displace 0.012 * noise(x * 30, y * 30, z * 30) - 0.004
  relax rounds strength soft * clamp(z / 0.05 + 0.5, 0, 1)
part block
  profile
    move -0.03, -0.03
    line 0.03, -0.03
    line 0.03, 0.03
    line -0.03, 0.03
    close
  extrude 0.06
  translate 0.12, 0, 0
  displace 0 refine 2
  relax rounds
"""

BEVELS = """
param w 0.004 0.001 0.008
part box
  profile
    move -0.03, -0.03
    line 0.03, -0.03
    line 0.03, 0.03
    line -0.03, 0.03
    close
  extrude 0.04
  bevel vertical w segments 2
part ell
  profile
    move 0, 0
    line 0.06, 0
    line 0.06, 0.02
    line 0.02, 0.02
    line 0.02, 0.06
    line 0, 0.06
    close
  extrude 0.03
  translate 0.08, 0, 0
  bevel concave 0.003 segments 2
part drum
  profile
    move 0, 0
    line 0.025, 0
    line 0.025, 0.03
    line 0, 0.03
  revolve
  translate -0.08, 0, 0
  bevel top w * 0.5 segments 2
"""

CLOTH = """
param stiff 25 0 80
param gap 0.002 0 0.01
def ball(u, v) = (0.05 * sin(v * pi) * cos(u * tau), 0.05 * sin(v * pi) * sin(u * tau), 0.05 - 0.05 * cos(v * pi))
def sheet(u, v) = (-0.13 + 0.26 * u, -0.13 + 0.26 * v, 0)
part ball
  surface ball
part cloth
  surface sheet around 48 along 48
  drape onto ball rounds stiff gap gap
"""

CURVES = """
param module 0.002 0.001 0.004
param belly 0.07 0.04 0.1
param lift 0.006 0 0.012
let teeth = 14
let r = module * teeth / 2
def at_angle(rad, a) = (rad * cos(a), rad * sin(a))
def tooth(k, f, rad) = at_angle(rad, (k + f) / teeth * tau)
def lip(t) = (0.03 + lift * sin(t * pi), 0.25 + 0.01 * t)
def ring(rad, t) = (rad * cos(t * tau), rad * sin(t * tau))
part gear
  profile
    repeat k teeth
      line tooth(k, 0, r - 1.25 * module)[0], tooth(k, 0, r - 1.25 * module)[1]
      line tooth(k, 0.2, r + module)[0], tooth(k, 0.2, r + module)[1]    round module * 0.3
      line tooth(k, 0.45, r + module)[0], tooth(k, 0.45, r + module)[1]  round module * 0.3
      line tooth(k, 0.65, r - 1.25 * module)[0], tooth(k, 0.65, r - 1.25 * module)[1]
    close
  extrude 0.008
part vase
  profile
    move 0, 0
    line 0.045, 0
    spline (belly, 0.08), (0.03, 0.2), (0.031, 0.25)
    follow lip
    line 0, 0.26
  revolve
  translate 0.2, 0, 0
part washer
  profile
    follow ring(0.02 + lift, t) steps 40
    close
  extrude 0.003
  translate -0.2, 0, 0
part arc
  profile
    move 0, 0
    follow lip from 0.25 to 0.75 steps 9
    line 0, 0.26
  revolve segments 12
  translate 0, 0.2, 0
"""


SIGNED = """
param bump 0.004 0 0.01
param reach 0.02 0.004 0.05
def ball(u, v) = (0.05 * sin(v * pi) * cos(u * tau), 0.05 * sin(v * pi) * sin(u * tau), 0.05 - 0.05 * cos(v * pi))
part block
  profile
    move -0.07, -0.02
    line 0.02, -0.02
    line 0.02, 0.03
    line -0.07, 0.03
    close
  extrude 0.06
part rock
  surface ball around 32 along 16
  displace bump * clamp(signed_distance(block) / reach, -1, 1) + 0.0005 * distance(block) / reach
"""

KEEP_SIZE = """
param rounds 12 0 60
param soft 1 0 1
def ball(u, v) = (0.05 * sin(v * pi) * cos(u * tau), 0.05 * sin(v * pi) * sin(u * tau), -0.05 * cos(v * pi))
def sheet(u, v) = (0.1 + u * 0.1, v * 0.1, 0.01 * sin(u * tau * 3) * sin(v * pi))
part rock
  surface ball around 32 along 16
  displace 0.006 * noise(x * 200, y * 200, z * 200) - 0.003
  relax rounds keep size
part rag
  surface sheet around 16 along 16
  relax rounds strength soft * clamp(y / 0.1, 0, 1) keep size
"""

CLOTH_ON_TWO = """
param stiff 6 0 60
param gap 0.001 0 0.01
def ball(u, v) = (0.029 * sin(v * pi) * cos(u * tau), 0.029 * sin(v * pi) * sin(u * tau), 0.059 + 0.029 * cos(v * pi))
def sheet(u, v) = (0.3 * (u - 0.5), 0.3 * (v - 0.5), 0.2)
part table
  profile
    move -0.08, -0.08
    line 0.08, -0.08
    line 0.08, 0.08
    line -0.08, 0.08
    close
  extrude 0.03
part ball
  surface ball around 24 along 12
part cloth
  surface sheet around 40 along 40
  drape onto table, ball rounds stiff gap gap
"""


def arrays(me):
    v = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", v)
    return v.reshape(-1, 3), [list(p.vertices) for p in me.polygons]


def volume(v, faces):
    """Signed volume, each face fanned from its centre: a quad that isn't flat (a twisting
    surface) then counts the same whichever corner its loop starts at."""
    total = 0.0
    for f in faces:
        c = v[f].mean(axis=0)
        for i in range(len(f)):
            total += np.dot(c, np.cross(v[f[i]], v[f[(i + 1) % len(f)]]))
    return total / 6


def directed(a, b):
    """The furthest any point of a is from b."""
    if not len(a):
        return 0.0
    out = 0.0
    for chunk in range(0, len(a), 512):
        d = np.sqrt(((a[chunk:chunk + 512, None, :] - b[None, :, :]) ** 2).sum(-1)).min(axis=1)
        out = max(out, float(d.max()))
    return out


def evaluated(obj):
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    ev = obj.evaluated_get(dg)
    me = bpy.data.meshes.new_from_object(ev)
    return me


def both(label, source, values=None, obj=None):
    me = bpy.data.meshes.new("addon_" + label)
    shape_build.build_into(me, source, values)
    full = {name: default for name, default, _lo, _hi in language.parse(source).params}
    full.update(values or {})
    if obj is None:
        obj = shape_nodes.make_object(source, "nodes_" + label, full)
    else:
        shape_nodes.set_values(obj, full)
    nm = evaluated(obj)
    return me, nm, obj


def corner_normals(me):
    """[(vertex position, corner normal)] for every face corner."""
    co = np.array([v.co[:] for v in me.vertices])
    verts = np.array([lp.vertex_index for lp in me.loops])
    normals = np.array([c.vector[:] for c in me.corner_normals])
    return co[verts], normals


def same_normals(label, source):
    """The node object's shading (after its Weighted Normal modifier) matches the add-on's."""
    me, nm, obj = both(label, source, {})
    kp, kn = corner_normals(me)
    np_, nn = corner_normals(nm)
    worst = 0.0
    for p, n in zip(np_, nn):
        near = np.linalg.norm(kp - p, axis=1) < 1e-6
        best = float(np.max(kn[near] @ n)) if near.any() else -1.0
        worst = max(worst, math.degrees(math.acos(min(1.0, max(-1.0, best)))))
    check(worst < 0.5, f"{label}: every corner shades the same as the add-on (within {worst:.2g} degrees)")
    bpy.data.meshes.remove(me)
    bpy.data.meshes.remove(nm)


def same_mesh(label, source, value_sets, booleans=False):
    obj = None
    for values in value_sets:
        me, nm, obj = both(label, source, values, obj)
        kv, kf = arrays(me)
        nv, nf = arrays(nm)
        km, mm = shape_build.report_mesh(me), shape_build.report_mesh(nm)
        kvol, nvol = volume(kv, kf), volume(nv, nf)
        size = float(np.ptp(kv, axis=0).max()) or 1.0
        tag = f"{label} {values or 'defaults'}"
        if booleans:
            # where the add-on's boolean leaves a hole (parts touching exactly), the nodes'
            # weld may close it; otherwise the two must agree
            agree = km["closed"] == mm["closed"] and km["genus"] == mm["genus"]
            better = mm["closed"] and not km["closed"]
            check((agree or better) and abs(kvol - nvol) <= 5e-3 * abs(kvol) + 1e-12,
                  f"{tag}: the same solid after the booleans (genus {km['genus']} / {mm['genus']}, "
                  f"closed {km['closed']} / {mm['closed']}, volume {kvol:.6g} / {nvol:.6g}; "
                  f"{len(kf)} faces in the add-on, {len(nf)} in nodes)")
        else:
            far = max(directed(kv, nv), directed(nv, kv))
            check(len(kv) == len(nv) and len(kf) == len(nf) and km["genus"] == mm["genus"]
                  and abs(kvol - nvol) <= 1e-5 * abs(kvol) + 1e-12 and far <= 2e-6 * size,
                  f"{tag}: the same mesh, {len(kv)} vertices and {len(kf)} faces, every vertex "
                  f"within {far:.1e} m, volume {kvol:.6g}")
        bpy.data.meshes.remove(me)
        bpy.data.meshes.remove(nm)
    return obj


def noise_parity():
    """noise() and voronoi() in nodes against expr.py at scattered points."""
    rng = np.random.default_rng(7)
    pts = rng.uniform(-20, 20, (48, 3))
    tree = bpy.data.node_groups.new("noise probe", "GeometryNodeTree")
    g = shape_nodes.Graph(tree)
    xs, ys, zs = (g.table(pts[:, k].tolist(), g.index) for k in range(3))
    cloud = g.geo("GeometryNodePoints", Count=len(pts), Position=g.xyz(xs, ys, zs)).outputs[0]
    ex = shape_nodes.Exprs(g, lambda name: {"x": xs, "y": ys, "z": zs}.get(name))
    for name, text in (("n", "noise(x, y, z)"), ("v", "voronoi(x, y, z)"), ("n1", "noise(x)")):
        store = g.node("GeometryNodeStoreNamedAttribute", data_type="FLOAT", domain="POINT")
        g.links.new(cloud, shape_nodes._in(store, "Geometry"))
        shape_nodes._in(store, "Name").default_value = name
        g.put(shape_nodes._in(store, "Value"), ex(text))
        cloud = shape_nodes._out(store, "Geometry")
    mesh = g.geo("GeometryNodePointsToVertices", cloud).outputs[0]
    g.output("Geometry", mesh)
    obj = bpy.data.objects.new("noise probe", bpy.data.meshes.new("noise probe"))
    bpy.context.scene.collection.objects.link(obj)
    obj.modifiers.new("probe", "NODES").node_group = tree
    me = evaluated(obj)
    for name, text in (("n", "noise(x, y, z)"), ("v", "voronoi(x, y, z)"), ("n1", "noise(x)")):
        got = np.array([d.value for d in me.attributes[name].data])
        want = expr.evaluate(text, {"x": pts[:, 0], "y": pts[:, 1], "z": pts[:, 2]})
        worst = float(np.abs(got - want).max())
        check(worst < 2e-6, f"{text} in nodes matches expr.py at 48 points (largest difference {worst:.1e})")


def run():
    print("noise")
    noise_parity()

    print("shapes without booleans: the same mesh")
    same_mesh("square ccw", SQUARE.format(b="0.05, -0.05", d="-0.05, 0.05"), [{}])
    same_mesh("square cw", SQUARE.format(b="-0.05, 0.05", d="0.05, -0.05"), [{}])
    same_mesh("lamp", TEMPLATE, [{}, {"height": 0.6, "shade_r": 0.3}, {"base_r": 0.05, "stem_r": 0.03}])
    same_mesh("rounds", PLATE, [{}, {"w": 0.18, "r": 0.011}, {"w": 0.06, "r": 0.005}])
    same_mesh("classic", CLASSIC, [{}, {"w": 0.15}])
    same_mesh("turns", TURNS, [{}, {"n": 11, "lean": 40}, {"n": 2, "lean": 0}])
    same_mesh("a closed outline turned part of the way round (capped at both ends, either winding)", PART_RING,
              [{}, {"turn": 90, "wide": 0.05}, {"turn": 330, "wide": 0.01}])
    same_mesh("rock", ROCK, [{}, {"rough": 0.009}, {"rough": 0.0}])
    same_mesh("curves as code", CURVES, [{}, {"module": 0.003, "belly": 0.09, "lift": 0.011},
                                          {"module": 0.0012, "belly": 0.05, "lift": 0.0}])
    same_mesh("surfaces", SURFACES, [{}, {"r": 0.08, "a": 0.02, "n": 9}, {"r": 0.03, "a": 0.01, "n": 30}])
    same_mesh("displace and distance", FINISHING, [{}, {"bump": 0.005, "reach": 0.02}, {"bump": 0.0, "reach": 0.004}])
    same_mesh("relax", RELAX, [{}, {"rounds": 20, "soft": 1}, {"rounds": 0}])
    same_mesh("drape: a cloth over a ball (Raycast, a Repeat Zone of Blur Attribute)", CLOTH,
              [{}, {"stiff": 0, "gap": 0.0}, {"stiff": 80, "gap": 0.01}])
    same_mesh("signed distance (Proximity, signed by a Raycast)", SIGNED,
              [{}, {"bump": 0.01, "reach": 0.004}, {"bump": 0.0}])
    same_mesh("relax keep size (a Repeat Zone of two Blur Attribute steps)", KEEP_SIZE,
              [{}, {"rounds": 60, "soft": 0.3}, {"rounds": 0}])
    same_mesh("drape onto two parts (joined, then Raycast)", CLOTH_ON_TWO,
              [{}, {"stiff": 0, "gap": 0.0}, {"stiff": 60, "gap": 0.01}])
    # bevels in the tree are Mesh Bevel nodes, which Blender 5.0 and 5.1 don't have: there the
    # conversion refuses them (checked further down), so there is nothing to compare
    mesh_bevel = shape_nodes._has_mesh_bevel()
    if mesh_bevel:
        same_normals("weighted normals on bevelled parts", BEVELS)
        same_mesh("bevels on parts (vertical, concave, top; width on a slider)", BEVELS,
                  [{}, {"w": 0.008}, {"w": 0.001}])
        same_mesh("finish bevel convex", BEVELS.replace("  bevel concave 0.003 segments 2\n", "")
                  + "finish\n  bevel convex 0.002 segments 2\n", [{}, {"w": 0.007}])
        same_mesh("finish bevel on the knob (tidied first, after the booleans)",
                  example("knob") + "finish\n  bevel 0.0005 segments 2\n", [{}, {"dia": 0.05, "flutes": 9}],
                  booleans=True)
    else:
        print("  skip: bevels as Mesh Bevel nodes (this Blender has no Mesh Bevel node)", flush=True)
    for name in ("knob", "fitting", "housing", "pebble", "column"):
        src = example(name)
        parts = src.split("\npart ")
        head = parts[0]
        for block in parts[1:]:
            part = block.split()[0]
            same_mesh(f"{name} › {part}", head + "\npart " + block.replace(" subtract", "", 1), [{}])
    if mesh_bevel:
        sh = language.parse(example("stone"))
        same_mesh("stone (displace by distance to a bevelled plinth, relax)", example("stone"),
                  [{}, {p[0]: p[3] for p in sh.params}, {p[0]: p[2] for p in sh.params}])
        same_normals("stone's shading", example("stone"))
    else:
        print("  skip: stone (its plinth has a bevel on a part)", flush=True)

    print("shapes with booleans: the same solid")
    for name in ("knob", "fitting", "housing", "pebble", "column"):
        src = example(name)
        sh = language.parse(src)
        same_mesh(name, src, [{}, {p[0]: p[3] for p in sh.params}, {p[0]: p[2] for p in sh.params}],
                  booleans=True)

    print("sliders, files, and what has no node version")
    obj = shape_nodes.make_object(example("fitting"), "Fitting")
    tree = obj.modifiers[0].node_group
    names = [i.name for i in tree.interface.items_tree if getattr(i, "in_out", "") == "INPUT"]
    flange = next(i for i in tree.interface.items_tree if getattr(i, "name", "") == "flange_r")
    check(names == ["flange_r", "neck_r", "bolts"] and abs(flange.min_value - 0.05) < 1e-6
          and abs(flange.max_value - 0.12) < 1e-6,
          f"each param is a modifier input with its range ({', '.join(names)})")
    stock = {n.bl_idname for t in bpy.data.node_groups for n in t.nodes}
    check(all(i.startswith(("GeometryNode", "FunctionNode", "ShaderNode", "NodeGroup", "NodeFrame", "NodeReroute"))
              for i in stock), f"the trees use only stock nodes ({len(stock)} kinds)")
    before = len(evaluated(obj).vertices)
    path = os.path.join(tempfile.mkdtemp(), "fitting_nodes.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    again = bpy.data.objects["Fitting"]
    check(len(evaluated(again).vertices) == before,
          f"a saved file reopens and builds the same mesh with no add-on code involved ({before} vertices)")
    shape_nodes.set_values(again, {"flange_r": 0.11})
    check(shape_build.report_mesh(evaluated(again))["genus"] == 7, "and its sliders still work (genus 7)")

    if mesh_bevel:
        bev = shape_nodes.make_object(example("knob") + "finish\n  bevel 0.0005 segments 2\n", "Bevelled")
        mods = [m.type for m in bev.modifiers]
        kinds = {n.bl_idname for n in bev.modifiers[0].node_group.nodes}
    real = shape_nodes._has_mesh_bevel
    shape_nodes._has_mesh_bevel = lambda: False          # as on Blender 5.0 and 5.1
    try:
        old = shape_nodes.make_object(example("knob") + "finish\n  bevel 0.0005 segments 2\n", "Old Blender")
        old_mods = [m.type for m in old.modifiers]
        try:
            shape_nodes.make_object(BEVELS, "Old Blender part bevel")
            refused = False
        except shape_nodes.NotInNodes as exc:
            refused = "5.2" in str(exc)
    finally:
        shape_nodes._has_mesh_bevel = real
    check(old_mods == ["NODES", "DECIMATE", "BEVEL", "WEIGHTED_NORMAL"] and refused,
          "without the Mesh Bevel node (before Blender 5.2) a plain `finish › bevel` is a Bevel modifier "
          "again, and a part's bevel is refused, saying it needs 5.2")
    if mesh_bevel:
        check(mods == ["NODES", "DECIMATE", "WEIGHTED_NORMAL"] and "GeometryNodeMeshBevel" in kinds,
              "a `finish › bevel` is a Mesh Bevel node in the tree (no Bevel modifier), so its width can follow a "
              "slider; after the tree come the add-on's flat-face tidy (Decimate › Planar) and weighted normals")

    sweep = "part s\n  profile\n    move 0, 0\n    line 0.01, 0\n    line 0, 0.01\n    close\n" \
            "  path\n    move 0, 0, 0\n    line 0, 0, 1\n  sweep\n"
    try:
        shape_nodes.compile_shape(sweep, "Nope")
        said = None
    except shape_nodes.NotInNodes as exc:
        said = str(exc)
    check(said is not None and said.startswith("line 7") and "path" in said,
          f"a sweep says it has no node version yet, naming the line ({said})")
    check(all(shape_nodes.check(example(n)) == [] for n in ("pebble", "column")), "the examples have no unsupported parts")
    sliding = CURVES.replace("let teeth = 14", "param teeth 14 8 30")
    said = shape_nodes.check(sliding)
    check(said and "count follows a slider" in said[0][1],
          f"a repeat whose count is a slider says it has no node version yet ({said[0] if said else None})")

    print("from the add-on: Shape to Nodes")
    import codenodes
    from codenodes import api
    codenodes.register()
    made = api.code_to_shape(example("housing"), name="Housing")
    obj = bpy.data.objects["Housing"]
    next(p for p in obj.codenodes.params if p.name == "vents").value = 3
    obj.codenodes.params[0].value = 0.15
    from codenodes import live
    live.rebuild(obj)
    tuned = {p.name: p.value for p in obj.codenodes.params}
    want = bpy.data.meshes.new("want")
    shape_build.build_into(want, example("housing"), tuned)
    result = bpy.ops.codenodes.shape_nodes(object_name="Housing")
    mod = next(m for m in obj.modifiers if m.type == 'NODES')
    from codenodes import mod_inputs
    vents_id = next(i.identifier for i in mod.node_group.interface.items_tree if getattr(i, "name", "") == "vents")
    check(made.get("ok") is not False and result == {'FINISHED'} and not obj.codenodes.enabled
          and abs(mod_inputs.of(mod)[vents_id] - 3) < 1e-6,
          "the button turns a Code Shape into a node modifier, keeping the tuned slider values")
    got = evaluated(obj)
    gv, gf = arrays(got)
    wv, wf = arrays(want)
    check(shape_build.report_mesh(got)["genus"] == shape_build.report_mesh(want)["genus"]
          and abs(volume(gv, gf) - volume(wv, wf)) <= 5e-3 * abs(volume(wv, wf)),
          f"and the node version is the same solid at those values (volume {volume(gv, gf):.6g})")
    refused = api.shape_to_nodes("Nope")
    check(not refused["ok"] and "no Code Shape" in refused["error"], "something that isn't a Code Shape is refused")


def main():
    def tick():
        try:
            run()
            print(f"\nALL {_checks} CHECKS PASSED", flush=True)
        except Fail as exc:
            print(f"FAIL: {exc}", flush=True)
        except Exception:
            traceback.print_exc()
            print("FAIL: exception", flush=True)
        bpy.ops.wm.quit_blender()
        return None

    if bpy.app.background:      # no event loop without a window, so a timer would never fire
        tick()
    else:
        bpy.app.timers.register(tick, first_interval=0.5)


main()
