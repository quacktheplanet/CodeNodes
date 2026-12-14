"""The list of what Shape to Nodes can't do yet stays in step with the converter.

    python tests/test_shape_nodes_gaps.py          (no Blender needed)

Every id the converter can refuse with (shape_nodes.GAPS) has a row in
docs/shape-nodes-gaps.md, and check() reports each of them for a shape that uses it.
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.modules.setdefault("bpy", None)          # the converter only needs Blender to build
from codenodes import shape_nodes  # noqa: E402

_checks = 0


def check(cond, msg):
    global _checks
    _checks += 1
    if not cond:
        print(f"FAIL: {msg}")
        raise SystemExit(1)
    print(f"  ok: {msg}")


BOX = "  profile\n    move 0, 0\n    line 0.1, 0\n    line 0.1, 0.1\n    line 0, 0.1\n    close\n"
USES = {
    "path": "part a\n" + BOX + "  path\n    move 0, 0, 0\n    line 0, 0, 1\n  sweep\n",
    "loft": "part a\n" + BOX + BOX.replace("0.1", "0.2") + "  loft\n",
    "shell": "part a\n  profile\n    move 0, 0\n    line 0.1, 0.1\n    shell 0.01\n  revolve\n",
    "part-bevel": "part a\n" + BOX + "  extrude 0.1\n  bevel 0.01\n",
    "named-bevel": "part a\n  profile\n    move 0, 0\n    line 0.1, 0   as lip\n    line 0.1, 0.1\n"
                   "    line 0, 0.1\n    close\n  extrude 0.1\nfinish\n  bevel lip 0.01\n",
    "slider-repeat": "param n 4 3 8\npart a\n  profile\n    repeat k n\n"
                     "      line cos(k / n * tau), sin(k / n * tau)\n    close\n  extrude 0.1\n",
}


def main():
    with open(os.path.join(ROOT, "docs", "shape-nodes-gaps.md"), encoding="utf-8") as fh:
        doc = fh.read()
    rows = set(re.findall(r"^\| `([a-z0-9-]+)` \|", doc, re.M))
    for gap in shape_nodes.GAPS:
        check(gap in rows, f"`{gap}` has a row in docs/shape-nodes-gaps.md")
    check(set(USES) == set(shape_nodes.GAPS), "and this test has a shape for every one")
    for gap, source in USES.items():
        found = [g for _line, g in shape_nodes.check(source, ids=True)]
        check(found == [gap], f"check() reports {gap} for a shape that uses it (got {found})")
    plain = "param n 4 3 8\npart a\n" + BOX + "  extrude n * 0.01\n  array 3 around z\nfinish\n  bevel 0.01\n"
    check(shape_nodes.check(plain) == [], "and nothing for a shape that converts")
    print(f"All {_checks} checks passed.")


if __name__ == "__main__":
    main()
