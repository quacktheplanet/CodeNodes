"""A built shape as one mesh, and as files other programs open.

    from codeshapes import parse, export
    mesh = export.build(parse(source), {"height": 0.4})
    mesh.verts, mesh.polys, mesh.part_of_poly, mesh.part_names
    export.write(mesh, "knob.obj")          # or .stl

`build` does what the live page does. When a part cuts another (subtract, intersect), every
part is combined with Manifold into one closed solid. When no part cuts, the parts are kept as
they are, side by side, so open parts such as a draped sheet survive.

Shapes are written in metres. OBJ files keep metres and faces (quads and n-gons); STL files
are triangles, in millimetres by default, because that is what slicers expect.
"""

from __future__ import annotations

import os
import struct

import numpy as np

from . import csg, solids
from .expr import ExprError


class Mesh:
    """Vertices, faces, and which part each face came from."""

    def __init__(self, verts, polys, part_of_poly, part_names, combined, notes=()):
        self.verts = np.asarray(verts, np.float64).reshape(-1, 3)
        self.polys = [tuple(int(i) for i in p) for p in polys]
        self.part_of_poly = [int(w) for w in part_of_poly]
        self.part_names = list(part_names)
        self.combined = combined            # True when Manifold made one solid of the parts
        self.notes = list(notes)            # [(severity, message)] from the booleans

    def triangles(self):
        """(m, 3) vertex indices: every face triangulated."""
        tris = []
        for poly in self.polys:
            tris.extend(solids.triangulate(self.verts, list(poly)))
        return np.asarray(tris, np.int64).reshape(-1, 3)

    def __repr__(self):
        return f"Mesh({len(self.verts)} verts, {len(self.polys)} faces, {len(self.part_names)} parts)"


def build(shape, values=None):
    """The shape at these slider values, as one Mesh. Raises ExprError (CsgError for a boolean
    that can't be done) worded for whoever wrote the shape."""
    parts = [p for p in shape.build_parts(values) if not p.solid.empty]
    names = [p.name for p in parts]
    if any(p.mode != "add" for p in parts):
        result = csg.combine(parts)
        polys, owners = csg.polygons(result)
        return Mesh(result.verts, polys, owners, names, True, result.notes)
    verts, polys, owners, start = [], [], [], 0
    for k, part in enumerate(parts):
        v = np.asarray(part.solid.verts, np.float64)
        verts.append(v)
        for poly in part.solid.polygons():
            polys.append([start + int(i) for i in poly])
            owners.append(k)
        start += len(v)
    return Mesh(np.vstack(verts) if verts else np.zeros((0, 3)), polys, owners, names, False)


def obj_text(mesh, y_up=True):
    """Wavefront OBJ: one object per part, faces kept as quads and n-gons, metres. Y up by
    default, which is what OBJ readers expect; shapes themselves are written Z up."""
    v = mesh.verts
    if y_up:
        v = np.stack([v[:, 0], v[:, 2], -v[:, 1]], axis=1)
    lines = ["# Code Shapes, metres" + (", Y up" if y_up else ", Z up")]
    lines += [f"v {x:.6g} {y:.6g} {z:.6g}" for x, y, z in v]
    for who in sorted(set(mesh.part_of_poly)):
        lines.append(f"o {mesh.part_names[who] if 0 <= who < len(mesh.part_names) else 'shape'}")
        lines += ["f " + " ".join(str(i + 1) for i in poly)
                  for poly, w in zip(mesh.polys, mesh.part_of_poly) if w == who]
    return "\n".join(lines) + "\n"


def stl_bytes(mesh, scale=1000.0):
    """Binary STL: triangles, Z up, scaled (millimetres by default)."""
    tris = mesh.triangles()
    p = mesh.verts[tris] * float(scale)                     # (m, 3 corners, 3)
    normal = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    length = np.linalg.norm(normal, axis=1, keepdims=True)
    normal = np.divide(normal, length, out=np.zeros_like(normal), where=length > 0)
    record = np.zeros(len(tris), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("attr", "<u2")])
    record["n"], record["v"] = normal, p
    return b"Code Shapes".ljust(80, b" ") + struct.pack("<I", len(tris)) + record.tobytes()


def write(mesh, path, scale=None):
    """Write the mesh to `path`; the ending picks the format (.obj or .stl). `scale` multiplies
    every coordinate: 1 for OBJ and 1000 for STL unless given. Returns the unit written."""
    ending = os.path.splitext(str(path))[1].lower()
    if ending == ".obj":
        if scale not in (None, 1, 1.0):
            mesh = Mesh(mesh.verts * float(scale), mesh.polys, mesh.part_of_poly, mesh.part_names, mesh.combined)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(obj_text(mesh))
        return "metres" if scale in (None, 1, 1.0) else f"metres × {scale:g}"
    if ending == ".stl":
        with open(path, "wb") as fh:
            fh.write(stl_bytes(mesh, 1000.0 if scale is None else scale))
        return "millimetres" if scale in (None, 1000, 1000.0) else f"metres × {scale:g}"
    raise ExprError(f"don't know how to write '{ending or path}': use .obj or .stl")
