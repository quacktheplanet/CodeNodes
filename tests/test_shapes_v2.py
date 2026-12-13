"""Code Shapes v2: lighter, cleaner geometry and edges you can pick by name.

    python tests/test_shapes_v2.py          (no Blender needed)

Flat ends as single faces, points on straight lines dropped, curves cut to a tolerance
that is worked out once and kept as sliders move, named edges, `at`, `mirror`, `let`,
lofts that keep their corners and don't twist, and the readout and checks.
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
from codenodes.shapes import language, report, solids  # noqa: E402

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


def volume(solid):
    return solids._signed_volume(solid) / 6.0


def build(src, values=None):
    return language.parse(src).build(values or {})


L_PROFILE = """
part body
  profile
    move 0, 0
    line 0.08, 0
    line 0.08, 0.006
    line 0.006, 0.006
    line 0.006, 0.05
    line 0, 0.05
    close
  extrude 0.04
"""


def test_flat_ends():
    body = build(L_PROFILE)
    check(solids.is_closed(body), "an L extruded is closed")
    check(len(body.ngons) == 2 and len(body.tris) == 0,
          f"its two ends are one face each, not a fan around an extra vertex ({body})")
    want = (0.08 * 0.006 + 0.006 * (0.05 - 0.006)) * 0.04
    check(abs(volume(body) - want) < 1e-9, f"and the volume is exactly the L's area × depth "
          f"({volume(body):.6e} vs {want:.6e}) — a fan from the middle would spill outside a concave L")
    check(len(body.verts) == 12, f"12 corners, nothing extra ({len(body.verts)})")
    check(body.has_uvs() and len(body.loop_uvs()) == sum(len(p) for p in body.polygons()),
          "every face corner has a UV, the ends included")

    tri = solids.extrude(solids.Profile().move(0, 0).line(1, 0).line(0, 1).close(), 1)
    check(len(tri.tris) == 2 and len(tri.faces) == 3 and solids.is_closed(tri),
          "a triangle extruded is a prism: 2 triangles and 3 quads")
    pyramid = solids.extrude(solids.Profile().move(-1, -1).line(1, -1).line(1, 1).line(-1, 1).close(), 1, taper=0)
    check(solids.is_closed(pyramid) and len(pyramid.verts) == 5,
          f"tapered to nothing it is a pyramid with one tip vertex ({pyramid})")
    check(abs(volume(pyramid) - 4 / 3) < 1e-5, f"with a pyramid's volume ({volume(pyramid):.4f})")


def test_part_turn_on_axis():
    # this used to crash: the caps were added after the axis was welded
    src = """
part cam
  profile
    move 0, 0
    line 0.05, 0
    line 0.05, 0.1
    line 0, 0.1
  revolve segments 16 degrees 270
"""
    cam = build(src)
    check(solids.is_closed(cam), f"a part turn whose profile touches the axis is closed ({cam})")
    full = math.pi * 0.05 ** 2 * 0.1
    poly = 0.5 * 16 * 0.05 ** 2 * math.sin(math.radians(270 / 16)) * 0.1
    check(abs(volume(cam) - poly) < 1e-9, f"with the volume of 3/4 of a 64-gon prism ({volume(cam):.6e} vs {poly:.6e}, "
          f"circle {0.75 * full:.6e})")
    check(len(cam.tags.get("cap", ())) > 0, "and its two flat sides are tagged `cap`")


def test_dropping_straight_points():
    straight = """
part cone
  profile
    move 0, 0
    curve x = 0.1 * t  y = 0.2 * t  steps 40
    line 0, 0.2
  revolve segments 32
"""
    lean = build(straight)
    kept = build(straight.replace("  profile", "  profile keep"))
    check(len(lean.faces) + len(lean.tris) < (len(kept.faces) + len(kept.tris)) / 10,
          f"a straight 'curve' adds no rings ({len(lean.faces) + len(lean.tris)} faces vs "
          f"{len(kept.faces) + len(kept.tris)} with `profile keep`)")
    check(abs(volume(lean) - volume(kept)) < 1e-9, "and the shape is exactly the same")
    p = solids.Profile().move(0, 0).line(1, 0).line(2, 0).line(2, 1).line(1, 1, name="mid").line(0, 1).close()
    pts, _ = p.finish()
    check(len(pts) == 5, f"a point between two others on a line goes, a named one stays ({len(pts)} points)")
    spike = solids.Profile().move(0, 0).line(2, 0).line(1, 0).line(1, 1)
    check(len(spike.finish()[0]) == 4, "a path that doubles back keeps its turning point")


def test_detail():
    src = """
param r 0.05 0.01 0.2
part disc
  profile
    move 0, 0
    line r, 0
    arc r + 0.01, 0.01 radius 0.01
    line r + 0.01, 0.03
    line 0, 0.03
  revolve
"""
    counts = {}
    for level in ("draft", "normal", "fine"):
        s = build(f"detail {level}\n" + src)
        counts[level] = len(s.faces) + len(s.tris) + len(s.ngons)
    check(counts["draft"] < counts["normal"] < counts["fine"], f"finer detail, more faces ({counts})")
    shape = language.parse(src)
    shape.build_parts()
    chosen = {kind: n for _line, kind, n in shape.info["chosen"]}
    check(chosen.get("segments", 0) % 4 == 0 and chosen["segments"] >= 8,
          f"a full turn gets a multiple of 4 segments ({chosen})")
    check(len(build("detail classic\n" + src).verts) == len(build(src.replace("revolve", "revolve segments 48")
                                                                   .replace("radius 0.01", "radius 0.01 steps 12")).verts),
          "`detail classic` is the old fixed counts (48 segments, 12 per arc)")
    explicit = build(src.replace("revolve", "revolve segments 7"))
    off_axis = explicit.verts[np.hypot(explicit.verts[:, 0], explicit.verts[:, 1]) > 1e-6]
    angles = np.unique(np.round(np.degrees(np.arctan2(off_axis[:, 1], off_axis[:, 0])), 3))
    check(len(angles) == 7, f"a count that is written down is kept ({len(angles)} spokes for `segments 7`)")

    # the tolerance holds: every facet of a revolved circle within `detail` of the true circle
    for tol in (0.001, 0.0002):
        disc = build(f"detail {tol}\n" + src)
        r = np.hypot(disc.verts[:, 0], disc.verts[:, 1]).max()
        seg = solids.revolve_segments(np.array([[r, 0.0]]), 360, tol)
        sag = r * (1 - math.cos(math.pi / seg))
        check(sag <= tol + 1e-12, f"detail {tol} m: {seg} segments stray at most {sag * 1000:.3f} mm")

    # a curve thinned to a tolerance stays within it
    p = solids.Profile()
    p.curve("0.1 + 0.02 * sin(t * tau * 3)", "0.3 * t", steps=None, tolerance=0.0005)
    pts = p.finish()[0]
    dense_t = np.linspace(0, 1, 5001)
    dense = np.stack([0.1 + 0.02 * np.sin(dense_t * math.tau * 3), 0.3 * dense_t], axis=-1)
    worst = 0.0
    for q in dense[::7]:
        d = np.min([np.linalg.norm(q - (a + np.clip(np.dot(q - a, b - a) / max(np.dot(b - a, b - a), 1e-30), 0, 1) * (b - a)))
                    for a, b in zip(pts[:-1], pts[1:])])
        worst = max(worst, d)
    check(worst <= 0.0005 * 1.05, f"an adaptive curve stays within its tolerance (worst {worst * 1000:.3f} mm, "
          f"{len(pts)} points instead of a fixed count)")
    check(len(pts) < 60, "and uses few points where it can")


def test_stable_topology():
    src = """
param h 0.3 0.1 1
param neck 0.016 0.01 0.05
part body
  profile
    move 0, 0
    line 0.042, 0
    arc 0.05, 0.008 radius 0.008
    line 0.05, 0.16
    curve x = 0.05 - (0.05 - neck) * smoothstep(0, 1, t)  y = 0.16 + (h - 0.06 - 0.16) * t
    line neck, h
    line 0, h
  revolve
"""
    shape = language.parse(src)
    a = shape.build()
    b = shape.build({"h": 0.9, "neck": 0.04})
    check(len(a.verts) == len(b.verts) and np.array_equal(a.faces, b.faces) and np.array_equal(a.tris, b.tris),
          "moving sliders reshapes the mesh but keeps its topology (counts are worked out at the defaults)")
    check(abs(b.verts[:, 2].max() - 0.9) < 1e-5, "and the shape really changed")


def test_swept_curve_without_steps():
    # the quick sizing pass for relative detail once crashed on a path curve with no steps
    src = """
part handle
  profile
    move -0.01, -0.01
    line 0.01, -0.01
    line 0.01, 0.01
    line -0.01, 0.01
    close
  path
    move 0, 0, 0
    curve x = 0.1 * sin(t * pi)  y = 0  z = 0.2 * t
  sweep
"""
    s = build(src)
    check(solids.is_closed(s) and len(s.verts) > 20,
          f"a sweep along a path curve with no steps builds at the default detail ({s})")


def test_names_and_selectors():
    src = """
part flange
  profile
    move 0, 0
    line 0.08, 0
    line 0.08, 0.016   as lip
    line 0.03, 0.016
    line 0.03, 0.1     as top_rim
    line 0, 0.1
    close
  revolve segments 24
"""
    s = build(src)
    check(len(s.tags["lip"]) == 24 and len(s.tags["top_rim"]) == 24,
          f"a named corner traces one ring of edges ({ {k: len(v) for k, v in s.tags.items()} })")
    check(s.tags["lip"] <= s.sharp, "and those edges are sharp ones")
    bad = src + "finish\n  bevel lipp 0.001\n"
    check(raises(lambda: language.parse(bad).finish_options(), "no edges are called 'lipp'"),
          "a misspelt edge name is caught, with the names that exist")
    check(raises(lambda: language.parse(bad).finish_options(), "lip"), "and the list includes the real one")
    check(raises(lambda: build(src.replace("as lip", "as top")), "already means"),
          "a name can't hide a built-in selector")
    check(raises(lambda: build(src.replace("  revolve segments 24", "  revolve segments 24\n  bevel cut 0.001")),
                 "put this bevel under `finish`"),
          "`cut` edges only exist after the booleans, so a part's own bevel can't ask for them")
    opts = language.parse(src + "finish\n  bevel lip 0.002 segments 3\n  bevel vertical cap w\n  bevel 0.001\n"
                          .replace("w", "0.0005")).finish_options()
    sel = [b["select"] for b in opts["bevels"]]
    check(sel == [["lip"], ["vertical", "cap"], []], f"bevels read their names, widths and options ({sel})")
    check(opts["bevels"][0]["segments"] == 3 and abs(opts["bevels"][1]["width"] - 0.0005) < 1e-12,
          "with the width and segments of each")
    p = language.parse("param w 0.002\n" + src + "finish\n  bevel lip w * 2\n").finish_options()
    check(abs(p["bevels"][0]["width"] - 0.004) < 1e-12 and p["bevels"][0]["select"] == ["lip"],
          "a slider in the width is maths, not a name")


def test_at_mirror_let():
    src = """
param r 0.05
let off = r * 2
part peg
  profile
    move 0, 0
    line 0.01, 0
    line 0.01, 0.02
    line 0, 0.02
  revolve segments 12
  at (off, 0, 0), (-off, 0, 0), (0, off * sin(pi / 2), 0)
"""
    s = build(src)
    one = build(src.split("  at")[0])
    check(len(s.verts) == 3 * len(one.verts), "`at` puts a copy at each position")
    centres = sorted(round(float(c), 4) for c in (s.verts[:, 0].max(), s.verts[:, 0].min()))
    check(centres == [-0.11, 0.11], f"where `let` and maths put them ({centres})")
    check(raises(lambda: build(src.replace("(0, off * sin(pi / 2), 0)", "(0, 1)")), "x, y and z"),
          "a position missing a number is explained")
    m = build(src.split("  at")[0] + "  translate 0.1, 0, 0\n  mirror x\n")
    check(len(m.verts) == 2 * len(one.verts) and abs(m.verts[:, 0].min() + 0.11) < 1e-6,
          "`mirror x` adds the mirror image across the YZ plane")
    check(volume(m) > 0 and abs(volume(m) - 2 * volume(one)) < 1e-9,
          "and the mirrored copy still faces outward (twice the volume, not zero)")
    check(raises(lambda: build("let t = 2\n" + src), "reserved"), "`let` can't take a reserved name")
    check(raises(lambda: build("let a = b * 2\n" + src), "unknown name"), "a `let` using an unknown name says so")


def test_loft():
    src = """
part hull
  profile
    move -0.2, -0.1
    line 0.2, -0.1
    line 0.2, 0.1
    line -0.2, 0.1
    close
  profile
    curve x = 0.16 * cos(t * tau)  y = 0.09 * sin(t * tau)  steps 40
    close
  loft steps 4
"""
    s = build(src)
    first = s.verts[np.isclose(s.verts[:, 2], 0.0)]
    corners = [(-0.2, -0.1), (0.2, -0.1), (0.2, 0.1), (-0.2, 0.1)]
    hit = all(np.min(np.hypot(first[:, 0] - x, first[:, 1] - y)) < 1e-6 for x, y in corners)
    check(hit, "a rectangle lofted to an oval keeps its four corners (they used to be cut off)")
    check(solids.is_closed(s), "and the loft is closed")
    area_ratio = volume(s) / (0.4 * 0.2 * 1.0)
    check(area_ratio > 0.6, f"it doesn't corkscrew through a pinch: volume {area_ratio:.2f} of the box "
          "(a twisted loft came out near 0.5)")
    box = build(src.replace("""    curve x = 0.16 * cos(t * tau)  y = 0.09 * sin(t * tau)  steps 40
    close""", """    move -0.1, -0.05
    line 0.1, -0.05
    line 0.1, 0.05
    line -0.1, 0.05
    close"""))
    check(len(box.sharp) >= 4 * 4, "a rectangle lofted to a rectangle keeps its corner edges sharp")


def test_flat_ring_uvs():
    src = """
part washer
  profile
    move 0.02, 0
    line 0.05, 0
    line 0.05, 0.003
    line 0.02, 0.003
    close
  revolve segments 16
"""
    s = build(src)
    verts = s.verts
    flat = [i for i, f in enumerate(s.faces) if np.ptp(verts[f, 2]) < 1e-9]
    uv = s.uvs[flat].reshape(-1, 2)
    xy = verts[s.faces[flat].ravel(), :2]
    fitted = (xy / (2 * 0.05) + 0.5)
    check(np.allclose(uv, fitted, atol=1e-5), "flat rings of a revolve get flat UVs (seen down the axis), "
          "so they don't pinch or break at every spoke")


def test_report_and_lint():
    box = solids.extrude(solids.Profile().move(0, 0).line(1, 0).line(1, 1).line(0, 1).close(), 1)
    m = report.measure_solid(box)
    check(m["closed"] and m["genus"] == 0 and m["pieces"] == 1 and abs(m["volume"] - 1) < 1e-9,
          f"a box reads closed, genus 0, one piece, volume 1 ({report.line(m)})")
    ring_src = """
part ring
  profile
    move 0.01, 0
    line 0, 0.01
    line -0.01, 0
    line 0, -0.01
    close
  path
    helix radius 0.1 pitch 0 turns 1 steps 32
  sweep
"""
    ring = build(ring_src)
    check(report.measure_solid(ring)["genus"] == 1, "a ring reads genus 1 (one hole through it)")
    two = solids.join([box, solids.transform(box, move=(3, 0, 0))])
    check(report.measure_solid(two)["pieces"] == 2, "two boxes read as two pieces")
    before, after = report.measure_solid(box), report.measure_solid(two)
    d = report.diff(before, after)
    check("pieces 1 → 2" in d and "verts +8" in d, f"the diff says what changed ({d})")

    lint_src = """
part base
  profile
    move 0, 0
    line 0.1, 0
    line 0.1, 0.01
    line 0, 0.01
  revolve segments 16
part lost
  profile
    move 0, 0.5
    line 0.01, 0.5
    line 0.01, 0.6
    line 0, 0.6
  revolve segments 8
part miss subtract
  profile
    move 0, -1
    line 0.01, -1
    line 0.01, -0.9
    line 0, -0.9
  revolve segments 8
"""
    found = report.lint_parts(language.parse(lint_src).build_parts())
    text = " | ".join(m for _s, m in found)
    check("'lost' doesn't touch any other part" in text, f"a part floating free is flagged ({text})")
    check("'miss' (subtract) doesn't reach anything" in text, "and a cut that misses everything")
    shape = language.parse("""
part p
  profile
    move 0, 0
    line 0.1, 0
    line 0.2, 0
    line 0.2, 0.1
    line 0, 0.1
  revolve segments 400
""")
    shape.build_parts()
    said = " | ".join(m for _l, m in shape.info["notes"])
    check("dropped" in said and "more than this size needs" in said,
          f"the build notes dropped points and a count far higher than needed ({said})")


def main():
    test_flat_ends()
    test_part_turn_on_axis()
    test_dropping_straight_points()
    test_detail()
    test_stable_topology()
    test_swept_curve_without_steps()
    test_names_and_selectors()
    test_at_mirror_let()
    test_loft()
    test_flat_ring_uvs()
    test_report_and_lint()
    print(f"\nAll {_checks} checks passed.")


if __name__ == "__main__":
    main()
