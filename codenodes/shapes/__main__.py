"""The command line.

    codeshapes build knob.shape -o knob.stl --set dia=0.04      (.stl, .obj or .glb)
    codeshapes build stone.shape -o stone.glb --bake 2048       (displace as a normal map)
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
    out = args.output or os.path.splitext(args.file)[0] + ".obj"
    picture = None
    if args.bake:
        if not out.lower().endswith(".glb") or args.uv != "atlas":
            raise ExprError("--bake draws a normal map into a .glb file's own UV layout: "
                            "write to a .glb and leave --uv out")
        if args.tolerance is not None and args.refine:
            raise ExprError("--tolerance chooses the refine itself: give it or --refine, not both")
        mesh = export.build(shape, slider_values(shape, args.set), displace="map", refine=args.refine,
                            tolerance=args.tolerance)
        picture = export.bake_normal_map(mesh, args.bake)
    else:
        mesh = export.build(shape, slider_values(shape, args.set))
    shade = None
    if args.occlusion:
        if not out.lower().endswith(".glb") or args.uv != "atlas":
            raise ExprError("--occlusion draws a map into a .glb file's own UV layout: "
                            "write to a .glb and leave --uv out")
        shade = export.bake_occlusion(mesh, args.occlusion)
    tint = wear = None
    if out.lower().endswith(".glb") and args.uv == "atlas" and any(export.look_varies(mesh)):
        tint, wear = export.bake_look(mesh, args.paint)
    unit = export.write(mesh, out, args.scale, uv=args.uv, normal_map=picture, occlusion_map=shade,
                        color_map=tint, metal_rough_map=wear)
    print(_mesh_line(mesh))
    if tint is not None or wear is not None:
        made = " and ".join(name for name, image in (("colour", tint), ("metal and roughness", wear)) if image is not None)
        print(f"textures: {made}, {args.paint} x {args.paint}, from the shape's own maths")
    if shade is not None:
        print(f"occlusion map: {args.occlusion} x {args.occlusion}")
    if picture is not None:
        print(f"normal map: {args.bake} x {args.bake}, carrying what the lighter mesh can't show of each `displace`")
        if args.tolerance is not None:
            print(f"outline: within {mesh.off_by * 1000:.3g} mm of the full mesh, keeping {mesh.kept_refine} "
                  f"level{'' if mesh.kept_refine == 1 else 's'} of refine (asked for {args.tolerance * 1000:.3g} mm)")
    if out.lower().endswith(".glb") and args.uv == "atlas":
        info = mesh.atlas()[4]
        print(f"UVs: {info['charts']} charts in one layout, {info['fill'] * 100:.0f}% of the square used, "
              f"{info['stretch'] * 100:.1f}% stretch")
        if info["stretch"] > 0.1:
            print("note: some surfaces are stretched in the UV layout (round or strongly tapered ones are); "
                  "a texture will look uneven there")
    for severity, message in mesh.notes:
        print(f"{severity}: {message}")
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

    b = sub.add_parser("build", help="build a shape and write it as .obj, .stl or .glb")
    b.add_argument("file", help="a .shape file")
    b.add_argument("-o", "--output", help="where to write (.obj, .stl or .glb); default: next to the file, as .obj")
    b.add_argument("--set", action="append", metavar="NAME=VALUE", help="a slider value; repeat for more")
    b.add_argument("--scale", type=float, help="multiply every coordinate (default: 1 for .obj, 1000 for .stl; not for .glb)")
    b.add_argument("--uv", choices=("atlas", "surface"), default="atlas",
                   help="for .glb: one UV layout for the whole shape (atlas, the default), or every "
                        "surface filling the whole UV square (surface)")
    b.add_argument("--bake", type=int, nargs="?", const=1024, default=0, metavar="SIZE",
                   help="for .glb: build a lighter mesh (each `displace` without its `refine`) and bake "
                        "the detail it can't show into a normal map SIZE texels across (1024 if no "
                        "size is given)")
    b.add_argument("--occlusion", type=int, nargs="?", const=256, default=0, metavar="SIZE",
                   help="for .glb: bake an ambient occlusion map SIZE texels across (256 if no size is "
                        "given), so corners and the places where parts meet are shaded")
    b.add_argument("--paint", type=int, default=1024, metavar="SIZE",
                   help="for .glb: how many texels across to draw a `color`, `roughness` or `metal` "
                        "that changes from place to place (default 1024)")
    b.add_argument("--refine", type=int, default=0, metavar="K",
                   help="with --bake: keep up to K levels of a displace's `refine` in the mesh, for a "
                        "closer outline at the cost of more faces (default 0)")
    b.add_argument("--tolerance", type=float, default=None, metavar="METRES",
                   help="with --bake: instead of --refine, keep the least refine that holds the mesh's "
                        "outline within this distance of the full one (0.0005 is half a millimetre)")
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
