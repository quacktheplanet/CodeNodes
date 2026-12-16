"""The copy of Code Shapes inside CodeNodes is the one that was recorded, and it works from here.

    python tests/test_shapes_vendored.py          (no Blender needed)

Code Shapes is developed and tested in its own repository; codenodes/shapes is a copy pinned to
one commit (tools/sync_codeshapes.py). This checks that nobody edited the copy in place, and
that it imports and builds as part of this package. The language's own tests live upstream.
"""
import importlib.util
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
pkg = importlib.util.module_from_spec(importlib.util.spec_from_loader("codenodes", loader=None, is_package=True))
pkg.__path__ = [os.path.join(ROOT, "codenodes")]
sys.modules["codenodes"] = pkg
from codenodes import sdf_code  # noqa: E402
from codenodes.shapes import TEMPLATE, ExprError, ShapeError, csg, export, page, parse  # noqa: E402

spec = importlib.util.spec_from_file_location("sync_codeshapes", os.path.join(ROOT, "tools", "sync_codeshapes.py"))
sync = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sync)

_checks = 0


def check(cond, msg):
    global _checks
    _checks += 1
    if not cond:
        print(f"FAIL: {msg}")
        raise SystemExit(1)
    print(f"  ok: {msg}")


def main():
    record, problems = sync.check()
    for problem in problems:
        print("  " + problem)
    check(not problems, f"the copy matches Code Shapes {record['version']} ({record['commit'][:10]}): "
                        f"{len(record['files'])} files, none edited here")
    check(len(record["commit"]) == 40 and record["from"].startswith("https://github.com/"),
          "the record names the repository and the commit")

    shape = parse(TEMPLATE)
    solid = shape.build()
    check(len(solid.verts) > 100 and len(shape.params) == 4, "the copy parses and builds the lamp template")
    try:
        parse("part a\n  profile\n    lin 0, 0\n")
        check(False, "a mistake raises ShapeError")
    except sdf_code.CODE_ERRORS as exc:
        check(isinstance(exc, ShapeError) and isinstance(exc, ExprError) and "line 3" in str(exc)
              and not isinstance(exc, sdf_code.SdfCodeError),
              "a mistake raises ShapeError, which CODE_ERRORS catches alongside CodeNodes' own errors")

    with open(os.path.join(ROOT, "examples", "shapes", "gear.shape"), encoding="utf-8") as fh:
        gear = fh.read()
    if csg.available():
        mesh = export.build(parse(gear))
        check(mesh.combined and len(mesh.polys) > 100, "booleans work through the copy (manifold3d)")
    else:
        print("  skip: booleans (pip install manifold3d)")
    with tempfile.TemporaryDirectory() as work:
        info = page.shape_page(os.path.join(work, "gear.html"), gear, title="Gear")
        check(info["ok"] and info["bytes"] > 50_000 and info["sliders"] == ["teeth", "module", "width", "bore"],
              "and so does the live page")
    print(f"\nAll {_checks} checks passed.")


if __name__ == "__main__":
    main()
