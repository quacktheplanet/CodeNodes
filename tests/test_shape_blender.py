"""Parametric shapes as real Blender objects.

    blender --factory-startup --python tests/test_shape_blender.py
"""
import os
import sys
import tempfile
import traceback

import bmesh
import bpy
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import codenodes  # noqa: E402
from codenodes import agent, api, shapes  # noqa: E402

_checks = 0
WORK = os.path.join(tempfile.gettempdir(), "codenodes_shape_test")


class Fail(Exception):
    pass


def check(cond, msg):
    global _checks
    _checks += 1
    if not cond:
        raise Fail(msg)
    print(f"  ok: {msg}", flush=True)


def face_sizes(me):
    sizes = {}
    for poly in me.polygons:
        sizes[poly.loop_total] = sizes.get(poly.loop_total, 0) + 1
    return sizes


def run():
    os.makedirs(WORK, exist_ok=True)
    if "Cube" in bpy.data.objects:
        bpy.data.objects.remove(bpy.data.objects["Cube"])

    r = api.code_to_shape(shapes.TEMPLATE, name="Lamp")
    check(r["ok"], f"the lamp builds ({r.get('error')})")
    lamp = bpy.data.objects["Lamp"]
    me = lamp.data
    check(len(me.polygons) > 300, f"it has real geometry ({len(me.polygons):,} faces; the shade's "
          "straight 'curve' no longer adds 20 rings that change nothing)")
    check(not me.validate(verbose=False), "Blender accepts the mesh without repairs")

    sizes = face_sizes(me)
    check(sizes.get(4, 0) > sizes.get(3, 0), f"mostly quads, with triangles only at the caps ({sizes})")
    check(len(me.uv_layers) == 1, f"it has UVs ({[layer.name for layer in me.uv_layers]})")
    from codenodes.shape_build import get_uvs
    uv = get_uvs(me.uv_layers[0], len(me.loops))
    check(uv.min() >= -1e-6 and uv.max() <= 1.0 + 1e-6, f"the UVs sit in 0..1 ({uv.min():.3f}..{uv.max():.3f})")
    check(uv.max() > 0.9, "and they actually span the surface")

    sharp = sum(1 for e in me.edges if e.use_edge_sharp)
    check(sharp > 0, f"corners are marked sharp, so they stay crisp ({sharp:,} edges)")

    height = max(v.co.z for v in me.vertices)
    check(abs(height - 0.34) < 1e-4, f"it is the height the parameter says ({height:.4f} m)")
    names = [p.name for p in lamp.codenodes.params]
    check(names == ["height", "shade_r", "stem_r", "base_r"], f"its sliders are on the object ({names})")

    r = api.set_params("Lamp", height=0.5)
    check(r["ok"] and abs(max(v.co.z for v in me.vertices) - 0.5) < 1e-4,
          "changing a slider rebuilds it at the new size")

    # the shape is watertight where it should be
    bm = bmesh.new()
    bm.from_mesh(bpy.data.objects["Lamp"].data)
    open_edges = sum(1 for e in bm.edges if len(e.link_faces) == 1)
    bm.free()
    check(open_edges <= 2 * 72, f"only the open shade rim is a boundary ({open_edges} edges)")

    # errors carry the line
    bad = api.code_to_shape("param h 1\nprofile\n  move 0, 0\n  line nope, 1\nrevolve", name="Bad")
    check(not bad["ok"] and "line 4" in bad["error"] and "nope" in bad["error"],
          f"a mistake names its line ({bad['error']})")
    worse = api.code_to_shape("profile\n  move 0,0\n  line 1,0\n", name="Bad2")
    check(not worse["ok"] and "never becomes a solid" in worse["error"], "an unfinished shape is explained")

    # through the assistant surface
    got = agent.help("shape")
    check("revolve" in got["shape_language"]["commands"] and got["templates"]["shape"],
          "help describes the shape language")
    made = agent.make("shape", """
param radius 0.4
param height 0.9
profile
  move 0, 0
  line radius, 0
  curve x = radius * (1 - 0.55 * t * t)  y = height * t  steps 28
  line 0, height
  close
revolve segments 64
""", name="Vase")
    check(made["ok"] and made["faces"] > 500, f"a vase is built through agent.make ({made.get('error')})")
    vase = bpy.data.objects["Vase"]
    top = max(v.co.z for v in vase.data.vertices)
    check(abs(top - 0.9) < 1e-5, f"to the size the maths says ({top:.4f} m)")

    # --- booleans: a part can cut another ------------------------------------------------
    solid_block = api.code_to_shape("""
part block
  profile
    move -0.5, -0.5
    line 0.5, -0.5
    line 0.5, 0.5
    line -0.5, 0.5
    close
  extrude 1.0
""", name="Block")
    check(solid_block["ok"], f"a plain block builds ({solid_block.get('error')})")
    whole = len(bpy.data.objects["Block"].data.polygons)

    drilled = api.code_to_shape("""
part block
  profile
    move -0.5, -0.5
    line 0.5, -0.5
    line 0.5, 0.5
    line -0.5, 0.5
    close
  extrude 1.0
part hole subtract
  profile
    move 0, -0.2
    line 0.25, -0.2
    line 0.25, 1.2
    line 0, 1.2
    close
  revolve segments 32
""", name="Drilled")
    check(drilled["ok"], f"a block with a hole builds ({drilled.get('error')})")
    dm = bpy.data.objects["Drilled"].data
    check(len(dm.polygons) > whole, f"subtract really cut it ({whole} -> {len(dm.polygons)} faces)")
    inner = [v for v in dm.vertices if 0.2 < (v.co.x ** 2 + v.co.y ** 2) ** 0.5 < 0.3]
    check(len(inner) > 20, f"and left a round hole through it ({len(inner)} vertices on its wall)")
    bm = bmesh.new()
    bm.from_mesh(dm)
    open_edges = sum(1 for e in bm.edges if len(e.link_faces) != 2)
    bm.free()
    check(open_edges == 0, f"the cut result is still watertight ({open_edges} loose edges)")

    # --- bevel ------------------------------------------------------------------------------
    sharp_cube = """
part cube
  profile
    move -0.5, -0.5
    line 0.5, -0.5
    line 0.5, 0.5
    line -0.5, 0.5
    close
  extrude 1.0
"""
    api.code_to_shape(sharp_cube, name="Sharp")
    before = len(bpy.data.objects["Sharp"].data.polygons)
    bev = api.code_to_shape(sharp_cube + "finish\n  bevel 0.08 segments 3\n", name="Rounded")
    check(bev["ok"], f"a bevelled shape builds ({bev.get('error')})")
    rounded = bpy.data.objects["Rounded"].data
    check(len(rounded.polygons) > before * 2,
          f"a bevel adds the rounded edges ({before} -> {len(rounded.polygons)} faces)")
    widest = max(abs(v.co.x) for v in rounded.vertices)
    check(widest <= 0.5 + 1e-4, f"and stays inside the original size (half-width {widest:.6f})")

    # --- sweep and loft through the object API -------------------------------------------------
    spring = api.code_to_shape("""
param wire 0.015
param coil 0.09
profile
  curve x = wire * cos(t * tau)  y = wire * sin(t * tau)  steps 14
  close
path
  helix radius coil pitch 0.05 turns 4 steps 200
sweep
""", name="Spring")
    check(spring["ok"] and spring["faces"] > 2000, f"a swept spring builds ({spring.get('error')})")
    sv = bpy.data.objects["Spring"].data.vertices
    rise = max(v.co.z for v in sv) - min(v.co.z for v in sv)
    check(abs(rise - (0.05 * 4 + 2 * 0.015)) < 0.01, f"with the right rise ({rise:.3f} m)")

    # --- the profile can be drawn as a curve, to judge by eye ---------------------------------
    from codenodes import shape_build
    curve, found = shape_build.profiles_to_curve(shapes.TEMPLATE, name="LampProfile")
    check(curve.type == 'CURVE' and found == 3, f"all three lamp profiles are drawn ({found} splines)")
    pts = [p.co for spline in curve.data.splines for p in spline.points]
    check(len(pts) > 10 and max(p.z for p in pts) > 0.3,      # (the shade's straight curve is 2 points now)
          f"in the XZ plane at the model's size ({len(pts)} points, top {max(p.z for p in pts):.2f})")
    check(any(s.use_cyclic_u for s in curve.data.splines), "closed profiles come out closed")

    # --- the Shape node in the editor -----------------------------------------------------------
    from codenodes import nodes
    tree = bpy.data.node_groups.new("T_ShapeGraph", nodes.TREE)
    node = tree.nodes.new("CN_NodeShape")
    text = bpy.data.texts.new("node_shape")
    text.from_string("param r 0.3\nprofile\n  move 0, 0\n  line r, 0\n  line r, 0.5\n"
                     "  line 0, 0.5\n  close\nrevolve segments 24")
    node.text = text
    err = nodes.build_output(tree, node)
    check(not err and node.target is not None, f"a Shape node builds its object ({err or node.stats})")
    check([s.name for s in node.inputs] == ["r"], "its param became an input socket")
    node.inputs["r"].default_value = 0.6
    nodes.build_output(tree, node)
    widest = max(abs(v.co.x) for v in node.target.data.vertices)
    check(abs(widest - 0.6) < 1e-4, f"and the socket drives the model ({widest:.3f})")
    text.from_string("param r 0.3\nprofile\n  move 0, 0\n  line nope, 0\nrevolve")
    err = nodes.build_output(tree, node)
    check("line 4" in err and "nope" in err, f"a mistake in the node names its line ({err})")

    # and it renders
    bpy.data.objects["Vase"].hide_render = True
    agent.look_at("Lamp")
    agent.light("studio")
    shot = agent.render(path=os.path.join(WORK, "lamp.png"), samples=24, width=400)
    check(shot["ok"] and shot["exists"], f"it renders ({shot.get('error')})")
    img = bpy.data.images.load(shot["path"])
    px = np.empty(len(img.pixels), np.float32)
    img.pixels.foreach_get(px)
    bpy.data.images.remove(img)
    check(float(px.reshape(-1, 4)[:, :3].mean()) > 0.02, "and the picture is not black")

    closed_rings_and_checked_booleans()
    part_looks()
    defaults_follow()
    print(f"\nALL {_checks} CHECKS PASSED", flush=True)


RING_ROCKET = """
part body
  profile
    move 0, 0
    line 0.3, 0
    line 0.3, 1.2
    line 0, 1.6
  revolve segments 32
part ring
  profile
    move -0.06, -0.06
    line 0.06, -0.06
    line 0.06, 0.06
    line -0.06, 0.06
    close
  path
    helix radius 0.3 pitch 0 turns 1
  sweep
  translate z 0.4
part port subtract
  profile
    move 0, 0
    line 0.12, 0
    line 0.12, 1
    line 0, 1
    close
  revolve segments 24
  rotate x 90
  translate z 0.9
"""


def closed_rings_and_checked_booleans():
    """A ring swept on a closed helix, plus a subtract part: the booleans keep every part.
    And a boolean fed a broken solid is an error that names the part, not a quiet fragment."""
    from codenodes import shape_build
    from codenodes.shapes import ShapeError, parse
    r = api.code_to_shape(RING_ROCKET, name="RingRocket")
    check(r["ok"], f"a body + a ring on a closed helix + a subtract builds ({r.get('error')})")
    me = bpy.data.objects["RingRocket"].data
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    lo, hi = co.min(axis=0), co.max(axis=0)
    check(abs(hi[2] - 1.6) < 1e-3 and abs(lo[2]) < 1e-3, f"the body's full height is kept (z {lo[2]:.3f}..{hi[2]:.3f})")
    check(abs(hi[0] - 0.36) < 5e-3, f"and so is the ring around it (reaches x {hi[0]:.3f}, wants 0.36)")
    bm = bmesh.new()
    bm.from_mesh(me)
    open_edges = sum(1 for e in bm.edges if not e.is_manifold)
    volume = bm.calc_volume()
    bm.free()
    check(open_edges == 0, f"and the result is manifold ({open_edges} open edges)")
    body = parse(RING_ROCKET.split("part ring")[0]).build_parts({})[0].solid
    body_volume = abs(float(shapes.solids._signed_volume(body))) / 6
    check(volume > body_volume * 0.95, f"with the body's volume kept ({volume:.4f} vs body {body_volume:.4f} m³)")
    # a profile that crosses itself: Blender's EXACT boolean returns an empty mesh for it,
    # which used to be handed back as a successful (and empty) shape
    eight = RING_ROCKET.split("part ring")[0] + """
part eight
  profile
    move 0.1, 0.2
    line 0.5, 0.6
    line 0.5, 0.2
    line 0.1, 0.6
    close
  revolve segments 24
""" + "part port" + RING_ROCKET.split("part port")[1]
    r = api.code_to_shape(eight, name="BrokenRocket")
    check(not r["ok"] and "part 'eight'" in (r.get("error") or ""),
          f"a broken solid gives an error naming its part, not a partial mesh ({(r.get('error') or 'no error')[:110]})")
    try:
        shape_build._combine(parse(eight).build_parts({}), smooth=False)
        msg = "no error"
    except ShapeError as exc:
        msg = str(exc)
    check("empty" in msg, "the error says what went wrong")
    check(shape_build.check_boolean('UNION', (1.0, (np.zeros(3), np.ones(3))), (0.5, (np.zeros(3), np.ones(3))),
                                    (0.1, (np.zeros(3), np.ones(3)))) != "",
          "a union that lost most of the volume is flagged")
    check(shape_build.check_boolean('DIFFERENCE', (1.0, (np.zeros(3), np.ones(3))), (0.2, (np.zeros(3), np.ones(3))),
                                    (0.85, (np.zeros(3), np.ones(3)))) == "",
          "an ordinary cut is not")
    check(shape_build.check_boolean('DIFFERENCE', (1.0, (np.zeros(3), np.ones(3))), (0.2, (np.zeros(3), np.ones(3))),
                                    (0.0, None)) != "", "an empty result is flagged")


def part_looks():
    """A part's color, roughness and metal lines become a material of its own in Blender."""
    from codenodes.shapes import TEMPLATE
    src = (TEMPLATE.replace("part shade\n", "part shade\n  color 0.9, 0.5, 0.15\n  roughness 0.3\n")
           .replace("part stem\n", "part stem\n  color 0.2 + 0.6 * z, 0.2, 0.25\n  metal 1\n"))
    made = agent.make("shape", src, name="Looks")
    check(made["ok"], f"a lamp with coloured parts builds ({made.get('error')})")
    me = bpy.data.objects["Looks"].data
    slots = [m.name if m else None for m in me.materials]
    check(slots == [None, "Looks · shade", "Looks · stem"], f"each coloured part has a material ({slots})")
    shade = bpy.data.materials["Looks · shade"]
    bsdf = next(n for n in shade.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    colour = tuple(bsdf.inputs["Base Color"].default_value)[:3]
    check(np.allclose(colour, (0.9, 0.5, 0.15), atol=1e-4) and abs(bsdf.inputs["Roughness"].default_value - 0.3) < 1e-4,
          f"with the colour and roughness the lines say ({colour})")
    stem = bpy.data.materials["Looks · stem"]
    check(stem.node_tree.nodes.get("CN look") is not None and "cn_look" in me.color_attributes,
          "a colour that changes with z is read from a colour attribute")
    used = sorted({p.material_index for p in me.polygons})
    check(used == [0, 1, 2], f"the base keeps slot 0 and the parts use theirs ({used})")
    got = agent.material("LooksBrass", [0.8, 0.6, 0.2], objects=["Looks"])
    check(got["ok"] and me.materials[0].name == "LooksBrass" and any("keep them" in n for n in got.get("notes", [])),
          f"material() sets the parts without lines and says the others keep theirs ({got.get('notes')})")
    agent.set_params("Looks", height=0.5)
    slots = [m.name if m else None for m in me.materials]
    check(slots == ["LooksBrass", "Looks · shade", "Looks · stem"], f"and all of it survives a rebuild ({slots})")
    plain = agent.make("shape", TEMPLATE, name="Plain")
    check(plain["ok"] and len(bpy.data.objects["Plain"].data.materials) <= 1,
          "a shape without looks gets no extra materials")
    node = agent.code_node("shape", code=src, name="LooksNode")
    host = bpy.data.objects[node["object"]]
    names, _ = agent._evaluated_materials(host)
    check(node["ok"] and {"LooksNode · shade", "LooksNode · stem"} <= names,
          f"a shape code node shows its parts' materials ({sorted(names)})")


def defaults_follow():
    """A code edit keeps the slider values, except one whose default the edit changed."""
    import re
    from codenodes import live
    from codenodes.shapes import TEMPLATE
    agent.make("shape", TEMPLATE, name="Follow")
    agent.set_params("Follow", stem_r=0.03)
    obj = bpy.data.objects["Follow"]
    obj.codenodes.text.from_string(re.sub(r"param height +0.34", "param height 0.5", TEMPLATE))
    live.rebuild(obj)
    values = {p.name: round(p.value, 4) for p in obj.codenodes.params}
    check(values["height"] == 0.5 and values["stem_r"] == 0.03,
          f"a changed default moves its slider, a slider you set stays ({values})")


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

    bpy.app.timers.register(tick, first_interval=0.5)


main()
