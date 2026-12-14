"""The JavaScript shape language builds exactly what the Python one does.

    python tests/test_shape_js.py          (needs numpy and node; no Blender)

Every command, at the defaults and at other slider values: same vertices (to float32
precision), same faces in the same order. And a mistake is reported on the same line.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.modules.setdefault("bpy", None)          # the shapes package never needs it
from codenodes.shapes import language  # noqa: E402

SOURCES = {
    "lamp (the template)": (language.TEMPLATE, [{}, {"height": 0.6, "shade_r": 0.25}, {"base_r": 0.2}]),
    "bottle, touching the axis": ("""
param h 0.3 0.1 1
param neck 0.02 0.01 0.05
part body
  profile
    move 0, 0
    line 0.05, 0
    arc 0.06, 0.01 radius 0.012
    curve x = 0.06 - (0.06 - neck) * smoothstep(0.5, 0.9, t)  y = 0.01 + (h - 0.01) * t  steps 30
    line 0, h
  revolve segments 40
""", [{}, {"h": 0.8, "neck": 0.045}]),
    "shell and part turn": ("""
param open 270 30 359
part cup
  profile
    move 0.02, 0
    curve x = 0.02 + 0.03 * t ** 0.5  y = 0.06 * t  steps 16
  shell 0.003
  revolve segments 36 degrees open
""", [{}, {"open": 90}]),
    "extrude with taper, on x": ("""
param w 1 0.2 3
part plate
  profile
    move 0, 0
    line w, 0
    line w, 0.5
    arc 0, 0.5 radius w * 0.6
    close
  extrude 0.2 steps 3 taper 0.8 axis x
""", [{}, {"w": 2.2}]),
    "sweep along a helix, twisted": ("""
param turns 4 1 10
part spring
  profile
    move 0.004, 0
    arc -0.004, 0 radius 0.004 steps 8
    arc 0.004, 0 radius 0.004 steps 8
    close
  path
    helix radius 0.03 pitch 0.012 turns turns steps 120
  sweep twist 90 scale 0.5
""", [{}, {"turns": 7}]),
    "sweep along a maths path": ("""
part handle
  profile
    move -0.01, -0.01
    line 0.01, -0.01
    line 0.01, 0.01
    line -0.01, 0.01
    close
  path
    move 0, 0, 0
    curve x = 0.1 * sin(t * pi)  y = 0  z = 0.2 * t  steps 24
    line 0, 0, 0.3 steps 4
  sweep
""", [{}]),
    "loft, closed profiles": ("""
param top 0.5 0.1 2
part vase
  profile
    move 1, 0
    line 0, 1
    line -1, 0
    line 0, -1
    close
  profile
    move top, top
    line -top, top
    line -top, -top
    line top, -top
    close
  loft steps 4 axis y
""", [{}, {"top": 1.5}]),
    "arrays, turns and a mirror": ("""
param n 6 1 12
part spokes
  profile
    move 0, 0
    line 0.5, 0
    line 0.5, 0.05
    line 0, 0.05
    close
  extrude 0.02
  translate 0.1, 0, 0
  array n around z
part row subtract
  profile
    move 0, 0
    line 0.1, 0
    line 0.1, 0.1
    close
  revolve segments 12
  rotate 30, 0, 45
  scale -1, 1, 1
  array 3 x 0.3
""", [{}, {"n": 11}]),
    "named components (rotate x, translate z, scale z)": ("""
param size 1 0.5 3
part rod
  profile
    move 0, 0
    line 0.1, 0
    line 0.1, size
    line 0, size
    close
  revolve segments 16
  rotate x 90
  translate z 1
part cap
  profile
    move 0, 0
    line 0.2, 0
    line 0.2, 0.1
    line 0, 0.1
    close
  revolve segments 12
  scale z 2
  translate y 1 z 2
  array 3 x 0.5
part knob
  profile
    move 0, 0
    line 0.05, 0
    line 0.05, 0.05
    line 0, 0.05
    close
  revolve segments 8
  scale 2
""", [{}, {"size": 2}]),
    "ring on a closed helix, and a twisted ring": ("""
param r 0.5 0.2 1
part ring
  profile
    move -0.05, -0.05
    line 0.05, -0.05
    line 0.05, 0.05
    line -0.05, 0.05
    close
  path
    helix radius r pitch 0 turns 1
  sweep
part band
  profile
    move -0.02, -0.08
    line 0.02, -0.08
    line 0.02, 0.08
    line -0.02, 0.08
    close
  path
    helix radius r * 1.5 pitch 0 turns 1 steps 48
  sweep twist 360
""", [{}, {"r": 0.8}]),
    "if-else and ranges": ("""
param bumps 3 1 8
part wavy
  profile
    move 0, 0
    curve x = 0.5 + (0.1 if t > 0.5 else 0.05) * sin(t * tau * bumps)  y = t  steps 64
    line 0, 1
  revolve segments 24 axis y cap no
""", [{}, {"bumps": 7}]),
    # --- v2: worked-out detail, named edges, at / mirror / let, flat ends, lofts that line up
    "v2 bottle, every count worked out": ("""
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
    line neck * 1.25, h
    line neck * 1.25, h + 0.008   as lip
    line 0, h + 0.008
  revolve
""", [{}, {"h": 0.8, "neck": 0.04}]),
    "v2 detail presets and a tolerance": ("""
detail fine
param r 0.05 0.01 0.2
part disc
  profile
    move 0, 0
    line r, 0
    arc r + 0.01, 0.01 radius 0.01
    line r + 0.01, 0.03
    line 0, 0.03
  revolve
part knob
  profile
    move 0, 0.03
    curve x = 0.02 * (1 - t * t)  y = 0.03 + 0.02 * t
  revolve degrees 300
""", [{}, {"r": 0.15}]),
    "v2 absolute detail, a swept maths path": ("""
detail 0.0005
part handle
  profile
    move -0.01, -0.01
    line 0.01, -0.01
    line 0.01, 0.01
    line -0.01, 0.01
    close
  path
    move 0, 0, 0
    curve x = 0.1 * sin(t * pi)  y = 0.02 * t  z = 0.2 * t
  sweep
""", [{}]),
    "v2 concave L, at, mirror, let": ("""
param th 0.006 0.003 0.012
let reach = 0.08 - th
part body
  profile
    move 0, 0
    line 0.08, 0
    line 0.08, th
    line th + 0.006, th
    arc th, th + 0.006 radius 0.006 clockwise yes
    line th, 0.05
    line 0, 0.05
    close
  extrude 0.04 axis y
part pegs
  profile
    move 0, 0
    line 0.003, 0
    line 0.003, 0.01
    line 0, 0.01
  revolve segments 12
  at (reach * 0.7, -0.01, th), (reach * 0.7, -0.03, th), (reach * 0.4, -0.02, th)
part fins
  profile
    move 0, 0
    line 0.01, 0
    line 0.01, 0.02
    line 0, 0.02
    close
  extrude 0.002
  translate 0.02, 0.01, 0
  mirror x y
""", [{}, {"th": 0.01}]),
    "v2 part turn on the axis, taper to a point, profile keep": ("""
part cam
  profile
    move 0, 0
    line 0.05, 0
    line 0.05, 0.1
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
part cone
  profile keep
    move 0, 0
    curve x = 0.1 * t  y = 0.2 * t  steps 10
    line 0, 0.2
  revolve segments 12
""", [{}]),
    "v2 loft lines up and keeps corners": ("""
param w 0.2 0.1 0.4
part hull
  profile
    move -w, -0.1
    line w, -0.1
    line w, 0.1
    line -w, 0.1
    close
  profile
    curve x = 0.16 * cos(t * tau)  y = 0.09 * sin(t * tau)
    close
  profile
    move 0.05, 0
    line 0, 0.04
    line -0.05, 0
    line 0, -0.04
    close
  loft steps 4 axis x
""", [{}, {"w": 0.35}]),
    "v2 classic detail, a part's own named bevel": ("""
detail classic
part ring
  profile
    move 0.02, 0
    line 0.05, 0
    line 0.05, 0.01   as edge
    line 0.02, 0.01
    close
  revolve
  bevel edge 0.001
  bevel cap vertical 0.0005
""", [{}]),
}

ERRORS = {
    "unknown name": "part a\n  profile\n    move 0, 0\n    line wide, 1\n  revolve",
    "bad command": "part a\n  wobble 3",
    "radius too small": "part a\n  profile\n    move 0, 0\n    arc 1, 0 radius 0.1\n  revolve",
    "no solid": "part a\n  profile\n    move 0, 0\n    line 1, 1",
    "v2 unknown edge name": "part a\n  profile\n    move 0, 0\n    line 1, 0\n    line 1, 1\n    line 0, 1\n    close\n  extrude 1\n  bevel lipp 0.1",
    "v2 cut before the booleans": "part a\n  profile\n    move 0, 0\n    line 1, 0\n    line 1, 1\n    close\n  extrude 1\n  bevel cut 0.1",
    "v2 bad detail": "detail -2\npart a\n  profile\n    move 0, 0\n    line 1, 0\n    line 1, 1\n    close\n  extrude 1",
    "v2 let with an unknown name": "let a = nope * 2\npart b\n  profile\n    move 0, 0\n    line a, 0\n    line 1, 1\n    close\n  extrude 1",
    "v2 at missing a number": "part a\n  profile\n    move 0, 0\n    line 1, 0\n    line 1, 1\n    close\n  extrude 1\n  at (1, 2), (3, 4, 5)",
    "v2 a name that is a selector": "part a\n  profile\n    move 0, 0\n    line 1, 0  as top\n    line 1, 1\n    close\n  extrude 1",
}

_checks = 0
_failed = False


def check(cond, msg):
    global _checks, _failed
    _checks += 1
    print(("  ok: " if cond else "FAIL: ") + msg, flush=True)
    if not cond:
        _failed = True


NODE_SCRIPT = r"""
const fs = require("fs");
const CodeShapes = require(process.argv[2]);
const cases = JSON.parse(fs.readFileSync(process.argv[3], "utf8"));
const out = {};
for (const [key, c] of Object.entries(cases)) {
  try {
    const t0 = process.hrtime.bigint();
    const s = CodeShapes.parse(c.source).build(c.values);
    out[key] = { verts: Array.from(s.verts), polys: s.polygons(), ms: Number(process.hrtime.bigint() - t0) / 1e6 };
  } catch (e) { out[key] = { error: String(e.message), kind: e.constructor.name }; }
}
fs.writeFileSync(process.argv[4], JSON.stringify(out));
"""


def main():
    node = shutil.which("node")
    check(node is not None, f"node is available ({node})")
    if node is None:
        print("\nFAIL")
        return
    cases, expected = {}, {}
    for name, (source, values_list) in SOURCES.items():
        shape = language.parse(source)
        for values in values_list:
            key = f"{name} {json.dumps(values)}"
            solid = shape.build(values)
            cases[key] = {"source": source, "values": values}
            expected[key] = solid
    for name, source in ERRORS.items():
        cases[f"error: {name}"] = {"source": source, "values": {}}
        try:
            language.parse(source).build()
            expected[f"error: {name}"] = "no error"
        except language.ShapeError as exc:
            expected[f"error: {name}"] = str(exc)

    work = tempfile.mkdtemp(prefix="codenodes_shapejs_")
    try:
        script = os.path.join(work, "run.js")
        with open(script, "w", encoding="utf-8") as fh:
            fh.write(NODE_SCRIPT)
        with open(os.path.join(work, "cases.json"), "w", encoding="utf-8") as fh:
            json.dump(cases, fh)
        subprocess.run([node, script, os.path.join(ROOT, "codenodes", "shapes", "shapes.js"),
                        os.path.join(work, "cases.json"), os.path.join(work, "out.json")], check=True)
        with open(os.path.join(work, "out.json"), encoding="utf-8") as fh:
            got = json.load(fh)
    finally:
        shutil.rmtree(work, ignore_errors=True)

    for key, want in expected.items():
        mine = got[key]
        if isinstance(want, str):
            line = want.split(":")[0]
            check("error" in mine and mine["error"].split(":")[0] == line and mine["kind"] == "ShapeError",
                  f"{key}: reported on the same line ({line!r}; js said {mine.get('error', 'nothing')[:60]!r})")
            continue
        if "error" in mine:
            check(False, f"{key}: js failed: {mine['error']}")
            continue
        verts = np.asarray(mine["verts"], np.float64).reshape(-1, 3)
        py_polys = want.polygons()
        same_faces = [tuple(p) for p in mine["polys"]] == py_polys
        scale = max(float(np.abs(want.verts).max()), 1e-6)
        err = float(np.abs(verts - want.verts.astype(np.float64)).max()) if len(verts) == len(want.verts) else float("inf")
        check(len(verts) == len(want.verts) and same_faces and err <= 2e-6 * scale,
              f"{key}: {len(verts)} verts, {len(py_polys)} faces, same order; largest difference "
              f"{err:.1e} ({mine['ms']:.1f} ms in js)")
    print(("\nFAIL" if _failed else f"\nALL {_checks} CHECKS PASSED"), flush=True)


main()
