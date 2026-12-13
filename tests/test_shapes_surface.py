"""Dynamic lofts: `surface`, a def of u (around) and v (along) that gives a 3D point.

    python tests/test_shapes_surface.py          (no Blender needed)

`def hull(u, v) = (x, y, z)` then `surface hull` makes a grid of quads over u and v from 0 to
1. Whether it closes around u or along v is worked out once, at the sliders' defaults, as
are the counts (from `detail`, unless `around` / `along` give them). An end that shrinks to a
point is welded; the open ends of a loop are capped. The same code runs in the browser
(test_shape_js) and as Geometry Nodes (test_shape_nodes_blender).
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
from codenodes.shapes import language, solids  # noqa: E402

_checks = 0

BALL = "def ball(u, v) = (r * sin(v * pi) * cos(u * tau), r * sin(v * pi) * sin(u * tau), -r * cos(v * pi))"
DONUT = ("def donut(u, v) = ((R + r * cos(v * tau)) * cos(u * tau), (R + r * cos(v * tau)) * sin(u * tau), "
         "r * sin(v * tau))")
TUBE = "def tube(u, v) = (0.03 * cos(u * tau), 0.03 * sin(u * tau), 0.1 * v)"
SHEET = "def sheet(u, v) = (0.1 * u, 0.1 * v, 0.01 * sin(u * tau))"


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


def parts(src, **values):
    return language.parse(src).build_parts(values or None)


def volume(solid):
    return solids._signed_volume(solid) / 6


def counts(solid):
    polys = solid.polygons()
    return len(solid.verts), len(polys), sorted({len(p) for p in polys})


def test_shapes_of_each_kind():
    ball = parts(f"param r 0.05 0.02 0.1\n{BALL}\npart a\n  surface ball")[0].solid
    check(solids.is_closed(ball), "a ball closes: around u it meets itself, and both ends shrink to a point")
    _v, _f, sizes = counts(ball)
    check(sizes == [3, 4], "the ends of a ball are welded to one point each (fans of triangles, no caps)")
    want = 4 / 3 * math.pi * 0.05 ** 3
    check(abs(volume(ball) - want) < 0.02 * want, f"its volume is a sphere's, near enough ({volume(ball):.3g} vs {want:.3g})")

    donut = parts(f"param R 0.06 0.04 0.08\nparam r 0.02 0.01 0.03\n{DONUT}\npart a\n  surface donut")[0].solid
    v, f, sizes = counts(donut)
    check(solids.is_closed(donut) and sizes == [4] and v == f,
          "a donut closes both ways: all quads, as many faces as vertices")
    want = 2 * math.pi ** 2 * 0.06 * 0.02 ** 2
    check(abs(volume(donut) - want) < 0.02 * want, "its volume is a torus's, near enough")

    tube = parts(f"{TUBE}\npart a\n  surface tube")[0].solid
    check(solids.is_closed(tube) and counts(tube)[2][-1] > 4, "a tube's two open ends are capped, one face each")
    open_tube = parts(f"{TUBE}\npart a\n  surface tube cap no")[0].solid
    check(not solids.is_closed(open_tube) and counts(open_tube)[2] == [4], "`cap no` leaves the ends open")

    sheet = parts(f"{SHEET}\npart a\n  surface sheet")[0].solid
    check(not solids.is_closed(sheet) and counts(sheet)[2] == [4], "a sheet that closes neither way stays an open sheet")


def test_counts():
    src = f"param r 0.05 0.02 0.1\n{BALL}\npart a\n  surface ball around 12 along 6"
    v, f, _ = counts(parts(src)[0].solid)
    check((v, f) == (12 * 5 + 2, 12 * 6), "around / along give the counts: 12 x 6 with two poles")
    fine = language.parse(f"detail fine\nparam r 0.05 0.02 0.1\n{BALL}\npart a\n  surface ball")
    coarse = language.parse(f"detail draft\nparam r 0.05 0.02 0.1\n{BALL}\npart a\n  surface ball")
    nf, nc = len(fine.build_parts()[0].solid.verts), len(coarse.build_parts()[0].solid.verts)
    check(nf > nc, f"without them, `detail` sets the counts ({nf} vertices fine, {nc} draft)")
    sh = language.parse(f"param r 0.05 0.02 0.1\n{BALL}\npart a\n  surface ball")
    sh.build_parts()
    chosen = sh.info.get("chosen") or []
    check({k for _l, k, _n in chosen} >= {"around", "along"}, "the chosen counts are reported, as for curves")
    small, big = (len(sh.build_parts({"r": r})[0].solid.verts) for r in (0.02, 0.1))
    check(small == big, "the counts are planned at the defaults: moving a slider keeps the topology")
    n = language.parse(f"param r 0.05 0.02 0.1\nparam n 12 4 40\n{BALL}\npart a\n  surface ball around n along 6")
    a, b = (len(n.build_parts({"n": k})[0].solid.verts) for k in (8, 20))
    check((a, b) == (8 * 5 + 2, 20 * 5 + 2), "a count written out follows its slider")
    tri = parts(f"{TUBE}\npart a\n  surface tube around 1 along 1")[0].solid
    check(counts(tri)[0] == 6, "a closed loop gets at least 3 around")


def test_planned_closing_and_poles():
    src = f"param r 0.05 0.02 0.1\n{BALL}\npart a\n  surface ball"
    sh = language.parse(src)
    a = sh.build_parts()[0].solid
    b = sh.build_parts({"r": 0.1})[0].solid
    check(solids.is_closed(b) and counts(a)[:2] == counts(b)[:2], "closing is planned once: still one closed ball at r = 0.1")
    cone = ("param a 0.0 0 0.02\n"
            "def cone(u, v) = ((0.05 - 0.05 * v + a * v) * cos(u * tau), (0.05 - 0.05 * v + a * v) * sin(u * tau), 0.1 * v)\n"
            "part c\n  surface cone")
    sh = language.parse(cone)
    tip = sh.build_parts()[0].solid
    flat = sh.build_parts({"a": 0.02})[0].solid
    check(solids.is_closed(tip) and solids.is_closed(flat), "a cone's tip is welded, and capped once a slider opens it")
    check(len(flat.verts) > len(tip.verts), "an end is a point only while it is one (checked at every build)")


def test_shapes_with_the_rest():
    src = f"""
param r 0.05 0.02 0.1
{BALL}
part ball
  surface ball
  translate 0, 0, 0.05
part cut subtract
  profile
    move -0.1, -0.1
    line 0.1, -0.1
    line 0.1, 0.1
    line -0.1, 0.1
    close
  extrude 0.04
"""
    from codenodes.shapes import csg
    try:
        built = language.parse(src).build_parts()
        result = csg.combine(built)
    except (ImportError, csg.CsgError) as exc:
        print(f"  (skipped the boolean: {exc})")
    else:
        v = np.asarray(result.verts, float)
        check(abs(v[:, 2].min() - 0.04) < 1e-6 and v[:, 0].max() < 0.051 and result.genus == 0,
              "a surface goes through booleans and transforms like any part: the cut took the ball's bottom off")
    uv = parts(f"{SHEET}\npart a\n  surface sheet around 4 along 4")[0].solid
    us = np.asarray(uv.uvs, float) if getattr(uv, "uvs", None) is not None else None
    check(us is not None and abs(us.min()) < 1e-9 and abs(us.max() - 1) < 1e-9, "UVs run over u and v, 0 to 1")


def test_mistakes():
    check(raises(lambda: parts("part a\n  surface"), "surface needs a def"),
          "a surface without a def says what it needs")
    check(raises(lambda: parts("def flat(u, v) = (u, v)\npart a\n  surface flat"), "2 coordinates"),
          "a def giving a 2D point is refused")
    check(raises(lambda: parts("def bad(u, v) = (u, v, 1 / (u - u))\npart a\n  surface bad"), "not finite"),
          "maths that blows up is caught")
    check(raises(lambda: parts(f"{TUBE}\npart a\n  surface tube around 0"), "around"),
          "a count below 1 is refused")
    src = "param k 0.03 0.01 0.05\ndef tube2(s, u, v) = (s * cos(u * tau), s * sin(u * tau), 0.1 * v)\npart a\n  surface tube2(k, u, v)"
    check(solids.is_closed(parts(src)[0].solid), "a call can be written out, passing a slider along: `surface tube2(k, u, v)`")


def main():
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(name)
            fn()
    print(f"All {_checks} checks passed.")


if __name__ == "__main__":
    main()
