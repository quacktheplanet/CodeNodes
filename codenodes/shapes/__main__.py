"""The command line.

    codeshapes build knob.shape -o knob.stl --set dia=0.04
    codeshapes page  knob.shape gear.shape -o models.html
    codeshapes check knob.shape

(or `python -m codeshapes ...` without installing.)
"""

from __future__ import annotations

import argparse
import os
import sys

from . import export, page, report
from .expr import ExprError
from .language import parse


def read(path):
    """(title, subtitle, source). A file's first line can be `# Title: subtitle`."""
    with open(path, encoding="utf-8") as fh:
        source = fh.read()
    first = source.lstrip().splitlines()[0] if source.strip() else ""
    title, subtitle = os.path.splitext(os.path.basename(path))[0].replace("_", " ").title(), ""
    if first.startswith("#") and first.lstrip("# ").strip():
        head, _, tail = first.lstrip("# ").partition(":")
        title, subtitle = head.strip(), tail.strip()
    return title, subtitle, source


def slider_values(shape, pairs):
    """`--set name=value` pairs as a dict, checked against the shape's sliders."""
    known = {name: (lo, hi) for name, _default, lo, hi in shape.params}
    values = {}
    for pair in pairs or ():
        name, eq, text = pair.partition("=")
        name = name.strip()
        if not eq or name not in known:
            raise ExprError(f"--set {pair}: write it as name=value, with one of this shape's sliders: "
                            f"{', '.join(known) or '(it has none)'}")
        try:
            values[name] = float(text)
        except ValueError:
            raise ExprError(f"--set {pair}: '{text}' isn't a number") from None
    return values


def _mesh_line(mesh):
    polys = mesh.polys
    m = report.measure(mesh.verts, [v for p in polys for v in p], [len(p) for p in polys])
    return report.line(m)


def cmd_build(args):
    _title, _sub, source = read(args.file)
    shape = parse(source)
    mesh = export.build(shape, slider_values(shape, args.set))
    out = args.output or os.path.splitext(args.file)[0] + ".obj"
    unit = export.write(mesh, out, args.scale)
    print(_mesh_line(mesh))
    for severity, message in mesh.notes:
        print(f"{severity}: {message}")
    if shape.finish_options().get("bevel") or any(p.bevels for p in shape.build_parts()):
        print("note: `bevel` lines are not built here yet; rounds and chamfers are")
    print(f"wrote {out} ({unit})")


def cmd_page(args):
    title, subtitle, source = read(args.files[0])
    out = args.output or os.path.splitext(args.files[0])[0] + ".html"
    info = page.shape_page(out, source, title=args.title or title, subtitle=subtitle,
                           examples=[read(f) for f in args.files[1:]])
    for note in info["notes"]:
        print(f"note: {note}")
    print(f"wrote {out} ({info['bytes']:,} bytes): open it in a browser")


def cmd_check(args):
    _title, _sub, source = read(args.file)
    shape = parse(source)
    values = slider_values(shape, args.set)
    parts = shape.build_parts(values)
    for name, default, lo, hi in shape.params:
        print(f"slider {name} = {values.get(name, default):g}  ({lo:g} to {hi:g})")
    for part in parts:
        print(report.line(report.measure_solid(part.solid), label=f"part {part.name} ({part.mode}): "))
    notes = report.lint_parts(parts)
    try:
        mesh = export.build(shape, values)
        print(_mesh_line(mesh).replace("V=", "whole shape: V=", 1))
        notes += mesh.notes
    except ExprError as exc:
        notes.append(("warn", str(exc)))
    for severity, message in notes:
        print(f"{severity}: {message}")
    return 1 if any(s == "warn" for s, _m in notes) else 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="codeshapes", description="Build 3D models from Code Shapes text.")
    sub = parser.add_subparsers(dest="command", required=True)

    b = sub.add_parser("build", help="build a shape and write it as .obj or .stl")
    b.add_argument("file", help="a .shape file")
    b.add_argument("-o", "--output", help="where to write (.obj or .stl); default: next to the file, as .obj")
    b.add_argument("--set", action="append", metavar="NAME=VALUE", help="a slider value; repeat for more")
    b.add_argument("--scale", type=float, help="multiply every coordinate (default: 1 for .obj, 1000 for .stl)")
    b.set_defaults(run=cmd_build)

    p = sub.add_parser("page", help="write a live web page with sliders and an editor")
    p.add_argument("files", nargs="+", help="one .shape file, or several to pick between on the page")
    p.add_argument("-o", "--output", help="the .html file to write; default: next to the first file")
    p.add_argument("--title", help="the page's title; default: the file's first comment line")
    p.set_defaults(run=cmd_page)

    c = sub.add_parser("check", help="measure a shape and report problems")
    c.add_argument("file", help="a .shape file")
    c.add_argument("--set", action="append", metavar="NAME=VALUE", help="a slider value; repeat for more")
    c.set_defaults(run=cmd_check)

    args = parser.parse_args(argv)
    try:
        return args.run(args) or 0
    except ExprError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except BrokenPipeError:
        return 0
    except OSError as exc:
        print(f"error: {exc.strerror or exc}: {exc.filename or ''}".rstrip(": "), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
