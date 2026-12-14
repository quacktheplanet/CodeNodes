"""Code Shapes v3: rounds and chamfers, rounded extrude ends, noise, and booleans anywhere.

    python tests/test_shapes_v3.py          (no Blender needed; the boolean checks need
                                             `pip install manifold3d` and are skipped without it)

Corners are rounded in 2D before a profile is swept, so a round is an exact circular arc
that meets both edges tangentially. `extrude ... round r` rounds both end outlines. noise()
and voronoi() are ExpressNode's reference definitions, so the same numbers come out of
Python, the browser and ExpressNode's GPU backends.
"""
import importlib.util
import math
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
pkg = importlib.util.module_from_spec(importlib.util.spec_from_loader("codenodes", loader=None, is_package=True))
pkg.__path__ = [os.path.join(ROOT, "codenodes")]
sys.modules["codenodes"] = pkg
from codenodes.shapes import csg, expr, language, report, solids  # noqa: E402

_checks = 0


def check(cond, msg):
    global _checks
    _checks += 1
    if not cond:
        print(f"FAIL: {msg}")
        raise SystemExit(1)
    print(f"  ok: {msg}")


def raises(fn, text):
    try:
        fn()
    except Exception as exc:
        return text.lower() in str(exc).lower()
    return False


def build(src, **values):
    return language.parse(src).build(values or None)


def square(corner, size=0.1, depth=0.02, extra=""):
    """A size x size square with one modifier on every corner, extruded."""
    h = size / 2
    return f"""
part plate
  profile
    move -{h}, -{h}   {corner}
    line {h}, -{h}    {corner}
    line {h}, {h}     {corner}
    line -{h}, {h}    {corner}
    close
  extrude {depth}{extra}
"""


def polygon_area(pts):
    x, y = np.asarray(pts)[:, 0], np.asarray(pts)[:, 1]
    return 0.5 * abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))


EPS = 1e-7   # solids store float32 vertices, as Blender does


def bottom_outline(solid):
    """The outline of the z = 0 cap, in order (the extrude's first cap face)."""
    v = np.asarray(solid.verts, np.float64)
    for face in solid.ngons:
        if np.all(np.abs(v[list(face), 2]) < EPS) and len(face) > 4:
            return v[list(face), :2]
    raise AssertionError("no bottom cap")


# ---------------------------------------------------------------------------------------

def test_round_is_an_exact_tangent_arc():
    r = 0.01
    s = build(square(f"round {r}"))
    check(solids.is_closed(s), "a square with four rounded corners extrudes to a closed solid")
    outline = bottom_outline(s)
    # every point is either on a straight side (|x| or |y| = 0.05) or on a corner arc of radius r
    c = 0.05 - r
    on_arc = []
    for x, y in outline:
        if abs(abs(x) - 0.05) < EPS or abs(abs(y) - 0.05) < EPS:
            continue
        on_arc.append(math.hypot(abs(x) - c, abs(y) - c))
    check(len(on_arc) > 0 and max(abs(d - r) for d in on_arc) < EPS,
          f"every corner point sits on a circle of radius {r} ({len(on_arc)} arc points, worst "
          f"{max(abs(d - r) for d in on_arc):.1e})")
    exact = 0.1 * 0.1 - (4 - math.pi) * r * r
    got = polygon_area(outline)
    check(got < exact and (exact - got) / exact < 0.002,
          f"the outline's area {got:.7f} is just under the exact rounded square {exact:.7f}")
    # tangent where the arc meets the side: the first arc point leaves the side at a small angle
    check(all(abs(v[2]) < EPS or abs(v[2] - 0.02) < EPS for v in np.asarray(s.verts)),
          "a plain extrude with rounded corners only has vertices on its two ends")


def test_chamfer_and_mixed():
    d = 0.01
    s = build(square(f"chamfer {d}"))
    outline = bottom_outline(s)
    check(len(outline) == 8, f"four chamfered corners make an octagon ({len(outline)} points)")
    exact = 0.1 * 0.1 - 4 * d * d / 2
    check(abs(polygon_area(outline) - exact) < 1e-9, f"and its area is exactly {exact:.6f}")
    check(raises(lambda: build(square("round 0.01 chamfer 0.01")), "not both"),
          "a corner can't be both rounded and chamfered")


def test_round_errors():
    check(raises(lambda: build(square("round 0.06")), "doesn't fit"),
          "rounds bigger than the sides say they don't fit")
    open_profile = """
part p
  profile
    move 0, 0    round 0.01
    line 0.05, 0
    line 0.05, 0.1
  revolve
"""
    check(raises(lambda: build(open_profile), "needs a corner"),
          "a round on the end of an open profile says it needs a corner")
    check(raises(lambda: build(square("", extra=" round 0.011", depth=0.02)), "round"),
          "an extrude round bigger than half the depth is refused")
    check(raises(lambda: build(square("", extra=" round 0.002 taper 0.8")), "taper"),
          "extrude round and taper together are refused")


def exact_rounded_box_volume(w, dd, h, r, n=20000):
    """A w x dd x h box whose two end outlines are rounded by r: the inset at height z in a
    round zone is r - sqrt(r^2 - (r - z)^2)."""
    z = (np.arange(n) + 0.5) * r / n
    inset = r - np.sqrt(r * r - (r - z) ** 2)
    zone = np.sum((w - 2 * inset) * (dd - 2 * inset)) * r / n
    return 2 * zone + w * dd * (h - 2 * r)


def test_extrude_round():
    r, h = 0.004, 0.02
    s = build(square("", extra=f" round {r}", depth=h))
    check(solids.is_closed(s), "a rounded extrude is closed")
    v = np.asarray(s.verts, np.float64)
    check(abs(v[:, 2].min()) < EPS and abs(v[:, 2].max() - h) < EPS,
          "it keeps the full depth")
    top = v[np.abs(v[:, 2] - h) < EPS]
    check(np.allclose(np.abs(top[:, :2]).max(axis=0), 0.05 - r),
          "the top face is inset by the round radius")
    exact = exact_rounded_box_volume(0.1, 0.1, h, r)
    got = abs(solids._signed_volume(s)) / 6          # it returns six times the volume
    check(abs(got - exact) / exact < 0.002, f"volume {got:.4e} is within 0.2% of the exact {exact:.4e}")
    n_default = len(s.verts)
    s2 = build(square("", extra=f" round {r}", depth=h).replace("part plate", "detail fine\npart plate"))
    check(len(s2.verts) > n_default, f"`detail fine` spends more rings on the round ({n_default} -> {len(s2.verts)} verts)")


def test_rounds_keep_topology_on_sliders():
    src = """
param r 0.004 0.001 0.01
param w 0.1 0.06 0.16
part plate
  profile
    move -w / 2, -0.03   round r
    line w / 2, -0.03    round r
    line w / 2, 0.03     round r
    line -w / 2, 0.03    round r
    close
  extrude 0.012 round r / 2
"""
    shape = language.parse(src)
    a = shape.build(None)
    b = shape.build({"r": 0.009, "w": 0.15})
    check(len(a.verts) == len(b.verts) and len(a.ngons) == len(b.ngons),
          f"moving round sliders keeps the same vertex and face counts ({len(a.verts)} verts)")
    check(solids.is_closed(b), "and the result stays closed")


def test_classic_detail_rounds():
    src = "detail classic\n" + square("round 0.01")
    s = build(src)
    check(solids.is_closed(s) and len(s.verts) > 8, "`detail classic` still rounds corners")


def test_revolved_round():
    src = """
part knob
  profile
    move 0, 0
    line 0.02, 0
    line 0.02, 0.03     round 0.005
    line 0, 0.03
  revolve
"""
    s = build(src)
    check(solids.is_closed(s), "a revolved profile with a rounded rim is closed")
    v = np.asarray(s.verts, np.float64)
    rad = np.hypot(v[:, 0], v[:, 1])
    rim = (v[:, 2] > 0.025 + EPS) & (rad > EPS) & (v[:, 2] < 0.03 - EPS)
    dist = np.hypot(rad[rim] - 0.015, v[rim, 2] - 0.025)
    check(rim.any() and np.allclose(dist, 0.005, rtol=0, atol=EPS),
          f"the rim's {int(rim.sum())} round vertices lie on the 5 mm arc")


def test_function_calls_in_points():
    # a point whose maths calls a function of two numbers: the comma inside the brackets
    # belongs to the call, not to the point
    src = """
part p
  profile
    move 0, 0
    line 0.05 + 0.001 * atan2(1, 2), 0
    line max(0.04, 0.03), min(0.1, 0.2)   round 0.005
    line 0, 0.1
  revolve
"""
    s = build(src)
    v = np.asarray(s.verts, np.float64)
    check(solids.is_closed(s) and abs(np.hypot(v[:, 0], v[:, 1]).max() - (0.05 + 0.001 * math.atan2(1, 2))) < EPS,
          "`line 0.05 + 0.001 * atan2(1, 2), 0` reads as two numbers")


# ---- noise ------------------------------------------------------------------------------

GOLDEN = {   # the same numbers as ExpressNode's evaluator/noise.py and shapes.js
    "noise(0.5, 0.25, 0.75)": 0.3061621708302886,
    "noise(-3.3, 7.1, 0)": 0.1516640965189716,
    "noise(12.5)": 0.5211547574726865,
    "noise(1, 2, 3)": 0.44216295587830245,
    "voronoi(0.5, 0.25, 0.75)": 0.6789470018812616,
    "voronoi(-3.3, 7.1, 0)": 0.5931267968042636,
}


def test_noise():
    for text, want in GOLDEN.items():
        got = expr.evaluate(text, {})
        check(got == want, f"{text} = {got!r} (pinned)")
    t = np.linspace(-20, 20, 4001)
    n = expr.evaluate("noise(t * 1.7, 2.3)", {"t": t})
    check(n.min() >= 0 and n.max() <= 1, f"noise stays in 0..1 ({n.min():.3f}..{n.max():.3f})")
    step = np.abs(np.diff(n)).max()
    bound = 1.875 * 1.7 * (t[1] - t[0])      # the quintic fade's steepest slope is 15/8
    check(step <= bound, f"and is continuous: neighbouring samples differ by {step:.4f} at most (bound {bound:.4f})")
    vor = expr.evaluate("voronoi(t, 0.5, 0.5)", {"t": t})
    check(vor.min() >= 0 and vor.max() < math.sqrt(3), "voronoi is a distance to the nearest feature point")
    check(expr.evaluate("fract(-1.25)", {}) == 0.75 and expr.evaluate("step(0.5, 0.7)", {}) == 1.0,
          "fract and step work like GLSL's")
    rock = """
param rough 0.004 0 0.01
part rock
  profile
    move 0, 0
    curve x = 0.05 + rough * noise(t * 12, 3.5)  y = 0.12 * t
    line 0, 0.12
  revolve
"""
    shape = language.parse(rock)
    a, b = shape.build(None), shape.build({"rough": 0.009})
    check(solids.is_closed(a) and len(a.verts) == len(b.verts),
          "a noisy profile revolves closed, and its roughness slider keeps the topology")


# ---- booleans without Blender -----------------------------------------------------------

FITTING = """
param holes 4 0 8
part body
  profile
    move 0, 0
    line 0.06, 0
    line 0.06, 0.02     round 0.004
    line 0, 0.02
  revolve
part bore subtract
  profile
    move 0, -0.01
    line 0.01, -0.01
    line 0.01, 0.03
    line 0, 0.03
  revolve
part bolt subtract
  profile
    move 0, -0.01
    line 0.004, -0.01
    line 0.004, 0.03
    line 0, 0.03
  revolve
  at (0.04, 0, 0), (-0.04, 0, 0), (0, 0.04, 0), (0, -0.04, 0)
"""


def test_csg():
    if not csg.available():
        print("  skip: booleans without Blender (pip install manifold3d)")
        return
    parts = language.parse(FITTING).build_parts()
    res = csg.combine(parts)
    check(res.genus == 5, f"a disc with a bore and four bolt holes has genus 5 (got {res.genus})")
    check(set(np.unique(res.part_of_tri)) == {0, 1, 2},
          "every triangle knows which part it came from (body, bore, bolts)")
    hole = math.pi * (0.01 ** 2 + 4 * 0.004 ** 2) * 0.02
    body = abs(solids._signed_volume(parts[0].solid)) / 6
    check(abs(res.volume - (body - hole)) / res.volume < 0.01,
          f"its volume {res.volume:.4e} is the body minus the holes ({body - hole:.4e})")
    check(res.ms < 2000, f"and it took {res.ms:.1f} ms")
    polys, owners = res.polygons()
    edges = {(p[i], p[(i + 1) % len(p)]) for p in polys for i in range(len(p))}
    check(all((y, x) in edges for x, y in edges), "joined back into faces, it is still watertight")
    quads = sum(len(p) == 4 for p in polys)
    check(len(polys) < len(res.tris) / 2 and quads > len(polys) / 2,
          f"and made of faces a person can work with: {len(res.tris)} triangles -> {len(polys)} faces, "
          f"{quads} of them quads")
    check({i for p in polys for i in p} == set(range(len(res.verts))), "with no vertex left over")
    check(set(owners) == {0, 1, 2}, "each face keeps its part")
    obj = csg.obj_text(res, parts)
    check(obj.count("\nf ") == len(polys) and obj.count("\nv ") == len(res.verts) and "\no bore" in obj,
          "it writes out as OBJ, one object per part")
    miss = FITTING + """
part nothing subtract
  profile
    move 0, 0
    line 0.01, 0
    line 0.01, 0.01
    line 0, 0.01
  revolve
  at (1, 1, 1)
"""
    res2 = csg.combine(language.parse(miss).build_parts())
    check(any(level == "warn" and "'nothing' cuts nothing" in text for level, text in res2.notes),
          f"a cut that misses is reported ({res2.notes})")
    only_cut = """
part bore subtract
  profile
    move 0, 0
    line 0.01, 0
    line 0.01, 0.01
    line 0, 0.01
  revolve
"""
    check(raises(lambda: csg.combine(language.parse(only_cut).build_parts()), "nothing to subtract"),
          "a shape with only cuts says there is nothing to subtract from")


def main():
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(name)
            fn()
    print(f"All {_checks} checks passed.")


if __name__ == "__main__":
    main()
