"""Curves as code: def, points, follow, spline and repeat.

    python tests/test_shapes_curves.py          (no Blender needed)

`def` names maths, and a def whose body is a point `(x, y)` is a curve: `follow` walks it.
`spline` draws a centripetal Catmull-Rom curve through points, and `repeat` runs the
indented lines under it once per round. The same code runs in the browser (test_shape_js)
and as Geometry Nodes (test_shape_nodes_blender).
"""
import importlib.util
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
pkg = importlib.util.module_from_spec(importlib.util.spec_from_loader("codenodes", loader=None, is_package=True))
pkg.__path__ = [os.path.join(ROOT, "codenodes")]
sys.modules["codenodes"] = pkg
from codenodes.shapes import expr, language, solids  # noqa: E402

_checks = 0
EPS = 1e-7          # solids store float32 vertices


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


def test_def():
    src = """
param w 0.1 0.05 0.2
def half(x) = x / 2
def corner(sx, sy) = (sx * half(w), sy * half(w))
let edge = half(w) * 2
part plate
  profile
    move corner(-1, -1)[0], corner(-1, -1)[1]
    line corner(1, -1)[0], corner(1, -1)[1]
    line corner(1, 1)[0], corner(1, 1)[1]
    line -half(edge), half(edge)
    close
  extrude 0.01
"""
    s = build(src)
    v = np.asarray(s.verts, float)
    check(np.allclose(np.ptp(v[:, :2], axis=0), 0.1), "defs work in points, in lets, and inside other defs")
    s2 = build(src, w=0.16)
    check(np.allclose(np.ptp(np.asarray(s2.verts, float)[:, :2], axis=0), 0.16), "and follow the sliders")
    bad = "def p(t) = (t, t)\npart a\n  profile\n    move 0, 0\n    line p(1) + 1, 1\n    line 1, 0\n    close\n  extrude 1"
    check(raises(lambda: build(bad), "pick one coordinate"), "a point used in arithmetic says to pick a coordinate")
    loop = "def f(x) = f(x)\npart a\n  profile\n    move 0, 0\n    line f(1), 1\n    line 1, 0\n    close\n  extrude 1"
    check(raises(lambda: build(loop), "calls itself"), "a def that calls itself is stopped")
    twice = "param a 1\ndef a(x) = x\npart b\n  profile\n    move 0, 0\n    line 1, 0\n    line 1, 1\n    close\n  extrude 1"
    check(raises(lambda: build(twice), "declared twice"), "a def can't reuse a param's name")
    check(raises(lambda: expr.parse_def("sin(x) = x"), "already a function"), "nor a function's")


def test_follow():
    src = """
param r 0.05 0.02 0.1
def circle(t) = (r * cos(t * tau), r * sin(t * tau))
part disc
  profile
    follow circle steps 48
    close
  extrude 0.01
"""
    s = build(src)
    v = np.asarray(s.verts, float)
    rad = np.hypot(v[:, 0], v[:, 1])
    check(np.allclose(rad, 0.05, atol=EPS), f"`follow circle` walks the def: every point at radius 0.05 ({len(v)} verts)")
    half = build(src.replace("follow circle steps 48", "move 0, 0\n    follow circle from 0 to 0.5 steps 24"))
    hv = np.asarray(half.verts, float)
    check(hv[:, 1].min() > -EPS and abs(hv[:, 1].max() - 0.05) < 1e-6,
          "`from 0 to 0.5` walks half of it (a half disc)")
    call = build(src.replace("def circle(t)", "def circle2(rad, t) = (rad * cos(t * tau), rad * sin(t * tau))\ndef circle(t)")
                 .replace("follow circle steps 48", "follow circle2(0.03, t) steps 48"))
    check(np.allclose(np.hypot(*np.asarray(call.verts, float)[:, :2].T), 0.03, atol=EPS),
          "a call written out (`follow circle2(0.03, t)`) works too")
    auto = build(src.replace(" steps 48", ""))
    check(4 < len(auto.verts) < 1000, f"without steps the count comes from detail ({len(auto.verts) // 2} points)")
    bad = "def n(t) = t\npart a\n  profile\n    move 0, 0\n    follow n\n    line 1, 0\n    close\n  extrude 1"
    check(raises(lambda: build(bad), "only a point"), "following a def that isn't a point says so")


def test_spline():
    pts = [(0.0, 0.0), (0.03, 0.05), (0.06, 0.02), (0.1, 0.06)]
    at = solids.spline_at(pts, np.linspace(0, 1, 4))
    check(np.allclose(at, pts), "a spline passes through every point it is given")
    dense = solids.spline_at(pts, np.linspace(0, 1, 301))
    steps = np.linalg.norm(np.diff(dense, axis=0), axis=1)
    check(steps.max() < 3 * steps.mean(), "and is smooth (no jumps between samples)")
    bunched = solids.spline_at([(0, 0), (1, 0), (1.001, 0.001), (2, 0)], np.linspace(0, 1, 301))
    check(np.abs(bunched[:, 1]).max() < 0.05, "centripetal: points bunched together don't make it loop")
    src = """
param belly 0.07 0.04 0.1
part vase
  profile
    move 0, 0
    line 0.045, 0
    spline (belly, 0.08), (0.03, 0.2), (0.031, 0.25)
    line 0, 0.25
  revolve
"""
    shape = language.parse(src)
    a, b = shape.build(None), shape.build({"belly": 0.095})
    check(solids.is_closed(a) and len(a.verts) == len(b.verts),
          f"a spline in a profile revolves closed, and its slider keeps the topology ({len(a.verts)} verts)")
    rad = np.hypot(np.asarray(b.verts, float)[:, 0], np.asarray(b.verts, float)[:, 1])
    check(abs(rad.max() - 0.095) < 2e-3, f"the belly follows its slider (widest {rad.max():.4f})")
    bad = "part a\n  profile\n    move 0, 0\n    spline 1, 2\n    close\n  extrude 1"
    check(raises(lambda: build(bad), "spline goes through points"), "spline without (x, y) points says how")


def test_repeat():
    src = """
param teeth 8 4 20
part star
  profile
    repeat k teeth
      line 0.05 * cos(k / teeth * tau), 0.05 * sin(k / teeth * tau)
      line 0.02 * cos((k + 0.5) / teeth * tau), 0.02 * sin((k + 0.5) / teeth * tau)
    close
  extrude 0.01
"""
    shape = language.parse(src)
    a, b = shape.build(None), shape.build({"teeth": 13})
    check(len(a.verts) == 8 * 2 * 2 and len(b.verts) == 13 * 2 * 2,
          f"a repeat runs its lines once per round, and the count can be a slider ({len(a.verts)} -> {len(b.verts)} verts)")
    check(solids.is_closed(b), "the star closes")
    nested = """
part grid
  profile
    move 0, 0
    repeat i 3
      repeat j 2
        line i * 0.1 + j * 0.03 + 0.03, (j + 1) * 0.02
      line (i + 1) * 0.1, 0
    line 0, 0.0001
    close
  extrude 0.01
"""
    s = build(nested)
    check(solids.is_closed(s), "repeats nest")
    rounded = """
let n = 6
part cog
  profile
    repeat k n
      line 0.04 * cos(k / n * tau), 0.04 * sin(k / n * tau)       round 0.004
      line 0.025 * cos((k + 0.5) / n * tau), 0.025 * sin((k + 0.5) / n * tau)
    close
  extrude 0.01
"""
    s = build(rounded)
    check(solids.is_closed(s) and len(s.verts) > 2 * 12, "corners round inside a repeat, each round its own")
    bad = "part a\n  profile\n    repeat k 3\n      line k, 0\n      extrude 1"
    check(raises(lambda: build(bad), "can't be repeated"), "a solid command inside a repeat is refused")
    check(raises(lambda: build("part a\n  profile\n    repeat 3\n      line 1, 0\n  extrude 1"), "repeat needs a name"),
          "a repeat without a name says how to write one")


def test_topology_holds_when_points_line_up():
    src = """
param lift 0.006 0 0.012
def lip(t) = (0.03 + lift * sin(t * pi), 0.25 * t)
part p
  profile
    move 0, 0
    follow lip
    line 0, 0.25
  revolve
"""
    shape = language.parse(src)
    a, flat = shape.build(None), shape.build({"lift": 0.0})
    check(len(a.verts) == len(flat.verts),
          f"a slider that straightens a curve keeps its points: the topology holds ({len(a.verts)} verts)")
    v = np.asarray(flat.verts, float)
    rad = np.hypot(v[:, 0], v[:, 1])
    wall = (rad > 1e-4) & (v[:, 2] > 1e-6) & (v[:, 2] < 0.25 - 1e-6)
    check(wall.any() and np.allclose(rad[wall], 0.03, atol=EPS), "and the straightened wall is straight")


def test_paths():
    src = """
param turns 3 1 6
def coil(t) = (0.03 * cos(t * tau * turns), 0.03 * sin(t * tau * turns), 0.08 * t)
part spring
  profile
    move 0.003, 0
    line 0, 0.003
    line -0.003, 0
    line 0, -0.003
    close
  path
    move 0.03, 0, 0
    follow coil
  sweep
part cable
  profile
    move 0.002, 0
    line 0, 0.002
    line -0.002, 0
    close
  path
    spline (0.1, 0, 0.02), (0.15, 0.05, 0.05), (0.2, 0, 0.08)
    repeat k 3
      line 0.2 + 0.01 * (k + 1), 0, 0.08
  sweep
"""
    parts = language.parse(src).build_parts()
    check(all(solids.is_closed(p.solid) for p in parts), "follow, spline and repeat work in paths (a spring and a cable)")
    v = np.asarray(parts[0].solid.verts, float)
    check(abs(v[:, 2].max() - 0.08) < 0.004, "the spring climbs as its def says")


def main():
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(name)
            fn()
    print(f"All {_checks} checks passed.")


if __name__ == "__main__":
    main()
