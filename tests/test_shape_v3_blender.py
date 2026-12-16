"""Code Shapes v3 inside Blender: rounded and chamfered corners and rounded extrude ends
come through Blender's booleans as the same solid the browser and Manifold make.

    blender --factory-startup --python tests/test_shape_v3_blender.py
"""
import os
import sys
import traceback

import bpy
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from codenodes import shape_build  # noqa: E402
from codenodes.shapes import csg, parse  # noqa: E402
from codenodes.shapes import report as shape_report  # noqa: E402

_checks = 0


class Fail(Exception):
    pass


def check(cond, msg):
    global _checks
    _checks += 1
    if not cond:
        raise Fail(msg)
    print(f"  ok: {msg}", flush=True)


def built(source, name="v3", values=None, report=None):
    me = bpy.data.meshes.get(name) or bpy.data.meshes.new(name)
    shape_build.build_into(me, source, values, report=report)
    return me


def co(me):
    a = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", a)
    return a.reshape(-1, 3)


def volume(me):
    v = co(me)
    total = 0.0
    for p in me.polygons:
        idx = list(p.vertices)
        a = v[idx[0]]
        for i in range(1, len(idx) - 1):
            total += np.dot(a, np.cross(v[idx[i]], v[idx[i + 1]]))
    return total / 6


FITTING = """
param flange_r 0.08 0.04 0.15
param neck_r   0.035 0.02 0.06
let bolt_r = flange_r * 0.75
part body
  profile
    move 0, 0
    line flange_r, 0
    line flange_r, 0.016      round 0.003
    line neck_r, 0.016        round 0.004
    line neck_r, 0.12
    line neck_r * 1.7, 0.12
    line neck_r * 1.7, 0.136  round 0.002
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
  at (bolt_r, 0, 0), (-bolt_r, 0, 0), (0, bolt_r, 0), (0, -bolt_r, 0)
"""

HOUSING = """
param vents 6 2 10
part shell
  profile
    move -0.06, -0.04    round 0.01
    line 0.06, -0.04     round 0.01
    line 0.06, 0.04      round 0.01
    line -0.06, 0.04     round 0.01
    close
  extrude 0.03 round 0.004
part pocket subtract
  profile
    move -0.05, -0.03    round 0.006
    line 0.05, -0.03     round 0.006
    line 0.05, 0.03      chamfer 0.004
    line -0.05, 0.03     round 0.006
    close
  extrude 0.03
  at (0, 0, 0.004)
"""


def run():
    print("rounded fitting through Blender's booleans")
    rep = {}
    me = built(FITTING, "fitting", report=rep)
    st = shape_build.mesh_stats(me)
    check(st["closed"] and st["pieces"] == 1, f"closed, one piece ({st['verts']} verts, {st['faces']} faces)")
    check(st["genus"] == 5, f"genus 5: the bore and four bolt holes (got {st['genus']})")
    if csg.available():
        res = csg.combine(parse(FITTING).build_parts())
        check(res.genus == st["genus"], f"Manifold agrees on the genus ({res.genus})")
        vb = volume(me)
        check(abs(vb - res.volume) / res.volume < 1e-3,
              f"and on the volume: Blender {vb:.6e}, Manifold {res.volume:.6e}")
    v = co(me)
    r = np.hypot(v[:, 0], v[:, 1])
    rim = (np.abs(r - (0.08 - 0.003)) < 0.003 + 1e-6) & (v[:, 2] > 0.013 - 1e-6) & (v[:, 2] < 0.016 + 1e-6)
    d = np.hypot(r[rim] - 0.077, v[rim, 2] - 0.013)
    check(rim.sum() > 0 and np.allclose(d, 0.003, atol=2e-6),
          f"the flange's rounded rim survives the cuts on its 3 mm arc ({int(rim.sum())} verts)")
    tris = sum(1 for p in me.polygons if len(p.vertices) == 3)
    check(tris / len(me.polygons) < 0.25, f"mostly quads and n-gons ({tris} of {len(me.polygons)} faces are triangles)")
    before = len(me.vertices)
    built(FITTING, "fitting", values={"flange_r": 0.11})
    check(shape_build.mesh_stats(me)["genus"] == 5, "a slider change rebuilds it with the same holes")
    check(len(me.vertices) == before, f"and the same vertex count ({before})")

    print("rounded box with a chamfered pocket")
    me = built(HOUSING, "housing")
    st = shape_build.mesh_stats(me)
    check(st["closed"] and st["genus"] == 0, f"closed, genus 0 ({st['verts']} verts)")
    check(abs(st["size"][2] - 0.03) < 1e-4, "full height kept")
    if csg.available():
        res = csg.combine(parse(HOUSING).build_parts())
        vb = volume(me)
        check(abs(vb - res.volume) / res.volume < 1e-3, f"volume matches Manifold ({vb:.4e} vs {res.volume:.4e})")

    print("noise in Blender")
    rock = """
param rough 0.004 0 0.01
part rock
  profile
    move 0, 0
    curve x = 0.05 + rough * noise(t * 12, 3.5)  y = 0.12 * t
    line 0, 0.12
  revolve
"""
    me = built(rock, "rock")
    check(shape_build.mesh_stats(me)["closed"], "a noisy revolve builds closed")

    print("a bad round keeps the last good model")
    me = built(HOUSING, "housing")
    n = len(me.vertices)
    error = None
    try:
        built(HOUSING.replace("round 0.01", "round 0.075", 1), "housing")
    except Exception as exc:
        error = str(exc)
    check(error is not None and "doesn't fit" in error, f"a round too big for its sides fails and says why: {error}")
    check(len(me.vertices) == n, "and the model is untouched")

    print("a full round (a slot) where two rounds meet")
    me = built(HOUSING.replace("round 0.01", "round 0.04"), "slot")
    st = shape_build.mesh_stats(me)
    check(st["closed"], f"rounds that use up a whole side leave no doubled points ({st['verts']} verts)")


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
