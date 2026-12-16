"""Code Shapes v2 inside Blender: named-edge bevels, booleans that keep their tags,
tidy flat faces, weighted normals, the readout, and builds that can't break the model.

    blender --factory-startup --python tests/test_shape_v2_blender.py
"""
import os
import sys
import traceback

import bpy
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from codenodes import shape_build  # noqa: E402
from codenodes.shapes import ShapeError  # noqa: E402

_checks = 0


class Fail(Exception):
    pass


def check(cond, msg):
    global _checks
    _checks += 1
    if not cond:
        raise Fail(msg)
    print(f"  ok: {msg}", flush=True)


def built(source, name="v2", report=None):
    me = bpy.data.meshes.get(name) or bpy.data.meshes.new(name)
    shape_build.build_into(me, source, report=report)
    return me


def co(me):
    a = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", a)
    return a.reshape(-1, 3)


def faces_at(me, axis, value, tol=1e-6):
    v = co(me)
    return [p for p in me.polygons if np.allclose(v[list(p.vertices), axis], value, atol=tol)]


FITTING = """
param flange_r 0.08 0.04 0.15
param neck_r   0.035 0.02 0.06
let bolt_r = flange_r * 0.75
part body
  profile
    move 0, 0
    line flange_r, 0
    line flange_r, 0.016      as lip
    line neck_r, 0.016
    line neck_r, 0.12
    line neck_r * 1.7, 0.12
    line neck_r * 1.7, 0.136  as lip
    line 0, 0.136
    close
  revolve
part bore subtract
  profile
    move 0, -0.01
    line neck_r * 0.7, -0.01
    line neck_r * 0.7, 0.15
    line 0, 0.15
    close
  revolve
part bolts subtract
  profile
    move 0, -0.01
    line 0.0065, -0.01
    line 0.0065, 0.03
    line 0, 0.03
    close
  revolve
  at (bolt_r, 0, 0), (bolt_r * 0.5, bolt_r * 0.866, 0), (-bolt_r * 0.5, bolt_r * 0.866, 0), (-bolt_r, 0, 0), (-bolt_r * 0.5, -bolt_r * 0.866, 0), (bolt_r * 0.5, -bolt_r * 0.866, 0)
finish
  bevel lip 0.002 segments 3
  bevel cut 0.0008 segments 2
"""

BOX = """
part box
  profile
    move -0.05, -0.05
    line 0.05, -0.05
    line 0.05, 0.05
    line -0.05, 0.05
    close
  extrude 0.1
"""

PLATE = """
part plate
  profile
    move -0.05, -0.05
    line 0.05, -0.05
    line 0.05, 0.05
    line -0.05, 0.05
    close
  extrude 0.01
part hole subtract
  profile
    move 0, -0.01
    line 0.01, -0.01
    line 0.01, 0.03
    line 0, 0.03
    close
  revolve segments 32
"""


def run():
    # --- the fitting: booleans, named bevels, readout ------------------------------------
    rep = {}
    me = built(FITTING, "Fitting", rep)
    m = rep["measure"]
    check(m["closed"] and m["genus"] == 7 and m["pieces"] == 1,
          f"the fitting is one closed piece with genus 7: the bore and six bolt holes ({rep['line']})")
    check(m["tris"] == 0, f"with no triangles at all ({m['quads']} quads, {m['ngons']} n-gons)")
    check("genus 7" in rep["line"] and "ms" in rep["line"], "the one-line readout says so")
    names = {a.name for a in me.attributes}
    check("cn_tag_lip" in names and "cn_part" in names,
          "named edges and the part each face came from are attributes (Select ▸ By Attribute)")
    check(me.has_custom_normals, "weighted normals are on by default")
    check(not me.validate(verbose=False), "Blender accepts the mesh without repairs")
    tops = faces_at(me, 2, 0.136)
    check(len(tops) <= 4, f"the flat top is a few faces, not a ring of slivers ({len(tops)})")
    check(len(me.uv_layers) == 1, "and it has UVs")

    # --- picking edges --------------------------------------------------------------------
    me = built(BOX + "finish\n  bevel vertical 0.01 segments 2\n", "BoxV")
    top = faces_at(me, 2, 0.1)
    check(len(me.polygons) == 6 + 4 * 2 and len(top) == 1 and len(top[0].vertices) == 12,
          f"`bevel vertical` rounds only the four upright edges ({len(me.polygons)} faces, "
          f"top has {len(top[0].vertices) if top else 0} corners)")
    me = built(BOX + "finish\n  bevel top 0.01 segments 2\n", "BoxT")
    bottom = faces_at(me, 2, 0.0)
    check(len(bottom) == 1 and len(bottom[0].vertices) == 4, "`bevel top` leaves the bottom face alone")
    top_v = co(me)[co(me)[:, 2] > 0.1 - 1e-6]
    check(np.abs(top_v[:, 0]).max() < 0.05 - 0.009, "and pulls the top face in by the bevel width")
    me = built(BOX + "finish\n  bevel vertical 0.01\n  bevel bottom 0.004\n", "BoxVB")
    check(len(me.polygons) > 14 and not me.validate(verbose=False), "two bevels on different edges both apply")

    rep = {}
    me = built(PLATE + "finish\n  bevel cut 0.002 segments 1\n", "PlateCut", rep)
    v = co(me)
    top = v[np.isclose(v[:, 2], 0.01)]
    radial = np.hypot(top[:, 0], top[:, 1])
    inner = radial[radial < 0.03].min()
    check(abs(inner - 0.012) < 0.0005, f"`bevel cut` chamfers the hole's rim (nearest top vertex {inner * 1000:.2f} mm out)")
    corners = [np.min(np.hypot(top[:, 0] - x, top[:, 1] - y)) for x in (-0.05, 0.05) for y in (-0.05, 0.05)]
    check(max(corners) < 1e-6, "and leaves the plate's outer corners sharp")
    me = built(PLATE + "finish\n  bevel hole 0.002 segments 1\n", "PlateHole")
    v2 = co(me)
    check(len(v2) == len(v), "a part's name picks the edges it left behind (`bevel hole` = `bevel cut` here)")

    # --- concave ends, UVs everywhere ------------------------------------------------------
    rep = {}
    me = built("""
part bracket
  profile
    move 0, 0
    line 0.08, 0
    line 0.08, 0.006
    line 0.006, 0.006
    line 0.006, 0.05
    line 0, 0.05
    close
  extrude 0.04
""", "Bracket", rep)
    want = (0.08 * 0.006 + 0.006 * 0.044) * 0.04
    check(rep["measure"]["closed"] and abs(rep["measure"]["volume"] - want) < 1e-9,
          f"an L-shaped profile extrudes to a correct closed L ({rep['measure']['volume']:.3e} m³)")
    check(rep["measure"]["faces"] == 8, f"in 8 faces: 6 sides and one face per end ({rep['measure']['faces']})")
    uv = shape_build.get_uvs(me.uv_layers[0], len(me.loops))
    ends = [p for p in me.polygons if len(p.vertices) == 6]
    spans = [np.ptp(uv[list(p.loop_indices)], axis=0).min() for p in ends]
    check(len(ends) == 2 and min(spans) > 0.05, "and the ends have real UVs, not all corners at 0,0")

    # --- the build never leaves a broken model behind --------------------------------------
    me = built(FITTING, "Keep")
    before = (len(me.vertices), len(me.polygons))
    broken = FITTING.replace("bevel cut 0.0008 segments 2", "bevel cut 0.0008 segments 2\n  bevel nosuch 0.001")
    try:
        built(broken, "Keep")
        msg = ""
    except ShapeError as exc:
        msg = str(exc)
    check("nosuch" in msg, f"a mistake is reported ({msg[:80]})")
    check((len(me.vertices), len(me.polygons)) == before, "and the last good model is left exactly as it was")
    eight = """
part a
  profile
    move 0, 0
    line 0.05, 0
    line 0.05, 0.05
    line 0, 0.05
    close
  revolve segments 16
part b subtract
  profile
    move 0, -1
    line 2, -1
    line 2, 2
    line 0, 2
    close
  revolve segments 16
"""
    try:
        built(eight, "Keep")
    except ShapeError:
        pass
    check((len(me.vertices), len(me.polygons)) == before, "even when the booleans themselves fail")

    # --- options and checks ----------------------------------------------------------------
    me = built(BOX + "finish\n  bevel 0.005\n  normals smooth\n", "Smooth")
    check(not me.has_custom_normals, "`normals smooth` leaves plain averaged normals")
    rep = {}
    built(PLATE + """
part far subtract
  profile
    move 0, 1
    line 0.01, 1
    line 0.01, 1.1
    line 0, 1.1
    close
  revolve segments 8
part inside
  profile
    move 0.02, 0.002
    line 0.03, 0.002
    line 0.03, 0.008
    line 0.02, 0.008
    close
  revolve segments 8
""", "Notes", rep)
    said = " | ".join(m for _s, m in rep["notes"])
    check("'far'" in said and ("cuts nothing" in said or "reach anything" in said),
          f"a cut that misses is reported as wasted ({said[:160]})")
    check("'inside' adds nothing" in said, "and a part hidden inside another")

    # --- the old way still works -----------------------------------------------------------
    me = built(BOX + "finish\n  bevel 0.005 segments 2\n", "Old")
    check(len(me.polygons) > 6 + 12, "a bevel with no names still rounds every sharp edge")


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
