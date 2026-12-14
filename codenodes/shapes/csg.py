"""Booleans without Blender: add, subtract and intersect parts with Manifold.

Manifold (Apache-2.0, https://github.com/elalish/manifold) is a fast, robust mesh boolean
library that always returns a closed, consistently wound solid. The same library runs
in the browser as WebAssembly (`manifold-3d` on npm), so a live shape page cuts its parts
exactly as this does: the same genus, triangle count, volume and area per part
(vertices can differ by rounding along straight edges; the surface is the same). Inside Blender,
`shape_build` still uses Blender's own solver, whose n-gon output is nicer to edit.

    from codenodes.shapes import parse, csg
    result = csg.combine(parse(source).build_parts())
    result.genus, result.volume, result.verts, result.tris, result.part_of_tri

Needs `pip install manifold3d`; `available()` says whether it is there.
"""

from __future__ import annotations

import time

import numpy as np

from . import solids
from .expr import ExprError

try:                                    # optional: everything else works without it
    import manifold3d as _m3
except ImportError:                     # pragma: no cover - depends on the environment
    _m3 = None


def available():
    return _m3 is not None


class CsgError(ExprError):
    """A boolean that couldn't be done, naming the part."""


class Result:
    """A combined shape: triangles, which part each came from, and its measurements."""

    def __init__(self, verts, tris, part_of_tri, genus, volume, area, notes, ms, face_of_tri=None):
        self.verts, self.tris, self.part_of_tri = verts, tris, part_of_tri
        self.face_of_tri = face_of_tri if face_of_tri is not None else np.arange(len(tris))
        self.genus, self.volume, self.area = genus, volume, area
        self.notes, self.ms = notes, ms

    def polygons(self):
        """The faces a person would want: see `polygons()`."""
        return polygons(self)

    def __repr__(self):
        return (f"Result({len(self.verts)} verts, {len(self.tris)} tris, genus {self.genus}, "
                f"volume {self.volume:.4g})")


def triangles(solid, faces=False):
    """(verts float32 (n, 3), tris uint32 (m, 3)) with every face triangulated the same way
    the browser does it (ear clipping for n-gons). With `faces=True`, also which of the
    solid's faces each triangle came from."""
    tris, face = [], []
    for k, poly in enumerate(solid.polygons()):
        t = solids.triangulate(solid.verts, poly)
        tris.extend(t)
        face.extend([k] * len(t))
    out = (np.ascontiguousarray(solid.verts, np.float32), np.asarray(tris, np.uint32).reshape(-1, 3))
    return out + (np.asarray(face, np.uint32),) if faces else out


def _manifold(part):
    """The part as a Manifold that remembers, through every boolean, which part and which of
    its faces each triangle came from (a reserved original ID, and face IDs)."""
    verts, tris, face = triangles(part.solid, faces=True)
    original = _m3.Manifold.reserve_ids(1)
    mesh = _m3.Mesh(vert_properties=verts, tri_verts=tris, face_id=face,
                    run_original_id=np.asarray([original], np.uint32),
                    run_index=np.asarray([0, 3 * len(tris)], np.uint32))
    try:
        solid = _m3.Manifold(mesh)
    except Exception as exc:            # newer bindings raise rather than set a status
        raise CsgError(f"part '{part.name}' isn't a closed solid, so it can't be cut or added ({exc})") from None
    status = solid.status()
    if status != _m3.Error.NoError:
        raise CsgError(f"part '{part.name}' isn't a closed solid, so it can't be cut or added "
                       f"({getattr(status, 'name', status)})")
    return solid, original


def combine(parts):
    """Union the adding parts in order, then apply each subtract / intersect in order (the
    same order Blender's path uses). Returns a Result; raises CsgError naming a part."""
    if _m3 is None:
        raise CsgError("booleans without Blender need the manifold3d package (pip install manifold3d)")
    t0 = time.perf_counter()
    order = [i for i, p in enumerate(parts) if p.mode == "add" and not p.solid.empty] + \
            [i for i, p in enumerate(parts) if p.mode != "add" and not p.solid.empty]
    if not order or parts[order[0]].mode != "add":
        raise CsgError("there is nothing to subtract from: give the shape a part that adds")
    owner, notes = {}, []
    result = None
    for i in order:
        part = parts[i]
        piece, original = _manifold(part)
        owner[original] = i
        if result is None:
            result = piece
            continue
        before = result.volume()
        if part.mode == "add":
            result = result + piece
            if result.volume() - before < 1e-6 * max(piece.volume(), 1e-18):
                notes.append(("warn", f"part '{part.name}' adds nothing: it is hidden inside the others"))
        elif part.mode == "subtract":
            result = result - piece
            if before - result.volume() < 1e-6 * max(before, 1e-18):
                notes.append(("warn", f"part '{part.name}' cuts nothing: it removes no material"))
        else:
            result = result ^ piece
    mesh = result.to_mesh()
    verts = np.asarray(mesh.vert_properties, np.float32)[:, :3]
    tris = np.asarray(mesh.tri_verts, np.int64).reshape(-1, 3)
    part_of_tri = np.full(len(tris), -1, np.int64)
    runs, starts = list(mesh.run_original_id), list(mesh.run_index)
    for k, original in enumerate(runs):
        part_of_tri[int(starts[k]) // 3:int(starts[k + 1]) // 3] = owner.get(int(original), -1)
    face_of_tri = np.asarray(mesh.face_id, np.int64)
    a, b, c = (verts[tris[:, k]].astype(np.float64) for k in range(3))
    area = float(0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1).sum())
    return Result(verts, tris, part_of_tri, int(result.genus()), float(result.volume()), area,
                  notes, (time.perf_counter() - t0) * 1000, face_of_tri)


# ---- back to faces a person can work with -----------------------------------------------
# Manifold hands back triangles. Each one remembers the part and the face it was cut from,
# so the triangles of one face are joined back into that face: one n-gon where the face kept
# a single outline, a few convex pieces where a cut left holes in it (an n-gon can't hold a
# hole). Only edges inside a face are removed; every vertex on an outline stays, so the
# result is watertight. The browser does exactly the same (CodeShapes.polygonsOf).

def _single_loop(tris):
    """The outline of a patch of triangles if it is one simple loop, else None."""
    edges = {(int(t[k]), int(t[(k + 1) % 3])) for t in tris for k in range(3)}
    nxt = {}
    for a, b in edges:
        if (b, a) not in edges:
            if a in nxt:
                return None                 # the outline touches itself
            nxt[a] = b
    if not nxt:
        return None
    start = min(nxt)
    loop, v = [start], nxt[start]
    while v != start:
        loop.append(v)
        v = nxt.get(v)
        if v is None or len(loop) > len(nxt):
            return None
    return loop if len(loop) == len(nxt) else None


def _convex_pieces(tris, verts):
    """Join triangles across inner edges while the joined piece stays convex (Hertel and
    Mehlhorn's method: never more than four times the fewest convex pieces)."""
    v = verts.astype(np.float64)
    a, b, c = v[tris[0][0]], v[tris[0][1]], v[tris[0][2]]
    n = np.cross(b - a, c - a)
    polys = {k: [int(x) for x in t] for k, t in enumerate(tris)}
    owner = {(p[i], p[(i + 1) % 3]): k for k, p in polys.items() for i in range(3)}
    inner = sorted({(min(e), max(e)) for e in owner if (e[1], e[0]) in owner})

    def turns_left(p, q, r):
        return float(np.dot(np.cross(v[q] - v[p], v[r] - v[q]), n)) >= -1e-15

    for x, y in inner:
        if (x, y) not in owner or (y, x) not in owner:
            continue
        P, Q = owner[(x, y)], owner[(y, x)]
        if P == Q:
            continue
        pp, qq = polys[P], polys[Q]
        i, j = pp.index(y), qq.index(x)
        pr = pp[i:] + pp[:i]                # y ... x
        qr = qq[j:] + qq[:j]                # x ... y
        merged = pr + qr[1:-1]
        k = len(pr) - 1                     # where x sits in merged
        if not (turns_left(merged[k - 1], x, merged[(k + 1) % len(merged)])
                and turns_left(merged[-1], y, merged[1])):
            continue
        del owner[(x, y)], owner[(y, x)]
        for e in zip(qq, qq[1:] + qq[:1]):
            if e in owner:
                owner[e] = P
        polys[P] = merged
        del polys[Q]
    return [polys[k] for k in sorted(polys)]


def polygons(result):
    """(polys, part_of_poly): the combined shape as faces rather than triangles."""
    tris, part, face = result.tris, result.part_of_tri, result.face_of_tri
    if not len(tris):
        return [], []
    key = (part.astype(np.int64) + 1) * (int(face.max()) + 1) + face
    order = np.argsort(key, kind="stable")
    cuts = np.flatnonzero(np.diff(key[order])) + 1
    polys, owners = [], []
    for group in np.split(order, cuts):
        for patch in _patches(tris[group]):
            loop = _single_loop(patch)
            pieces = [loop] if loop else _convex_pieces(patch, result.verts)
            polys += pieces
            owners += [int(part[group[0]])] * len(pieces)
    return polys, owners


def _patches(tris):
    """Split triangles into edge-connected patches."""
    parent = list(range(len(tris)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    seen = {}
    for k, t in enumerate(tris):
        for i in range(3):
            e = (min(int(t[i]), int(t[(i + 1) % 3])), max(int(t[i]), int(t[(i + 1) % 3])))
            if e in seen:
                parent[root(k)] = root(seen[e])
            else:
                seen[e] = k
    groups = {}
    for k in range(len(tris)):
        groups.setdefault(root(k), []).append(tris[k])
    return [groups[r] for r in sorted(groups)]


def obj_text(result, parts, y_up=True):
    """The combined shape as Wavefront OBJ text, one object per part, in faces rather than
    triangles. Y up by default (what OBJ readers, Blender's included, expect)."""
    polys, owners = polygons(result)
    v = np.asarray(result.verts, np.float64)
    if y_up:
        v = np.stack([v[:, 0], v[:, 2], -v[:, 1]], axis=1)
    lines = ["# Code Shapes, metres" + (", Y up" if y_up else ", Z up")]
    lines += [f"v {x:.6g} {y:.6g} {z:.6g}" for x, y, z in v]
    for who in sorted(set(owners)):
        lines.append(f"o {parts[who].name if who >= 0 else 'shape'}")
        lines += ["f " + " ".join(str(i + 1) for i in poly) for poly, w in zip(polys, owners) if w == who]
    return "\n".join(lines) + "\n"
