"""Booleans: add, subtract and intersect parts with Manifold.

Manifold (Apache-2.0, https://github.com/elalish/manifold) is a fast, robust mesh boolean
library that always returns a closed, consistently wound solid. The same library runs
in the browser as WebAssembly (`manifold-3d` on npm), so a live shape page cuts its parts
exactly as this does: the same genus, triangle count, volume and area per part
(vertices can differ by rounding along straight edges; the surface is the same).

    from codeshapes import parse, csg
    result = csg.combine(parse(source).build_parts())
    result.genus, result.volume, result.verts, result.tris, result.part_of_tri

Needs `pip install manifold3d`; `available()` says whether it is there.
"""

from __future__ import annotations

import time

import numpy as np

from . import bevel, solids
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


BEVEL_FACE = 1 << 24        # face numbers for the faces bevels make, clear of a part's own


def _part_of_tri(mesh, owner, count):
    part = np.full(count, -1, np.int64)
    runs, starts = list(mesh.run_original_id), list(mesh.run_index)
    for k, original in enumerate(runs):
        part[int(starts[k]) // 3:int(starts[k + 1]) // 3] = owner.get(int(original), -1)
    return part


def _bevelled(result, owner, specs, parts, columns, notes=None):
    """`result` with each bevel in `specs` applied, in order. `owner` (original id -> part) is
    added to: a bevel's faces belong to the part whose edge it was. `columns` is how many
    numbers each vertex carries (3: a point; 8: point, UV, and where it was before displacing)."""
    def tools(result, spec, before=None):
        mesh = result.to_mesh()
        props = np.asarray(mesh.vert_properties, np.float64)
        tris = np.asarray(mesh.tri_verts, np.int64).reshape(-1, 3)
        if not len(tris):
            return [], None
        points, welded = bevel.weld(props[:, :3], tris)
        face = np.asarray(mesh.face_id, np.int64) if len(mesh.face_id) == len(tris) else None
        return bevel.plan(points, welded, _part_of_tri(mesh, owner, len(tris)), spec, parts, before, face)

    def solid_of(tool, number, spec, first_slot):
        original = _m3.Manifold.reserve_ids(1)
        owner[original] = tool["part"]
        data = tool["points"] if columns == 3 else np.hstack([tool["points"], tool["uv"], tool["points"]])
        face = BEVEL_FACE + (number * 4096 + first_slot) * 256 + tool["face"]
        merging = {"merge_from_vert": tool["merge_from"], "merge_to_vert": tool["merge_to"]} if len(tool["merge_from"]) else {}
        solid = _m3.Manifold(_m3.Mesh(vert_properties=np.ascontiguousarray(data, np.float32),
                                      tri_verts=np.ascontiguousarray(tool["tris"], np.uint32),
                                      face_id=face.astype(np.uint32),
                                      run_original_id=np.asarray([original], np.uint32),
                                      run_index=np.asarray([0, 3 * len(tool["tris"])], np.uint32), **merging))
        if solid.status() != _m3.Error.NoError:
            raise CsgError(f"line {spec.get('line', '?')}: a bevel's own tool did not come out closed "
                           f"({getattr(solid.status(), 'name', solid.status())})")
        return solid

    def solids_of(made, number, spec, first_slot=0):
        out = []
        for tool in made:
            if "shared" in tool:                      # a corner: what two short bars have in common
                one, two = (solid_of(t, number, spec, first_slot) for t in tool["shared"])
                solid = one ^ two
                if solid.is_empty():
                    continue
            else:
                solid = solid_of(tool, number, spec, first_slot)
            out.append(solid)
        return out

    for number, spec in enumerate(specs or ()):
        try:
            made, told = tools(result, spec)
        except bevel.NotBuiltYet as exc:            # leave this one bevel off, and say so
            if notes is not None:
                notes.append(("warn", f"line {spec.get('line', '?')}: {exc}; this bevel is left off"))
            continue
        fill = [t for t in made if not t["convex"]]
        cut = [t for t in made if t["convex"]]
        slots = 0
        # Inside corners are filled first. That changes the outside edges that ran into them
        # (a rim now goes round the filling instead of into a corner), so the outside edges
        # are found again on the filled shape before they are cut.
        if fill:
            solids = solids_of(fill, number, spec)
            if solids:
                result = result + (solids[0] if len(solids) == 1 else _m3.Manifold.batch_boolean(solids, _m3.OpType.Add))
        if fill and cut:
            slots = max(int(t["face"].max()) for t in made) // 256 + 1
            numbered = [BEVEL_FACE + number * 4096 * 256 + t["face"] for t in fill]
            told["curved"] = np.unique(np.concatenate([n[t["kind"] == 1] for n, t in zip(numbered, fill)]))
            told["flush"] = np.unique(np.concatenate([n[t["kind"] == 2] for n, t in zip(numbered, fill)]))
            cut = tools(result, spec, told)[0]
        if cut:
            solids = solids_of(cut, number, spec, slots)
            if solids:
                result = result - (solids[0] if len(solids) == 1 else _m3.Manifold.batch_boolean(solids, _m3.OpType.Add))
    return result


def combine(parts, finish=None):
    """Union the adding parts in order, then apply each subtract / intersect in order (the
    same order every build of the language uses), then the `finish` bevels. A part's own
    bevels are applied to it first. Returns a Result; raises CsgError naming a part."""
    if _m3 is None:
        raise CsgError("booleans need the manifold3d package (pip install manifold3d)")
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
        piece = _bevelled(piece, owner, part.bevels, parts, 3, notes)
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
    result = _bevelled(result, owner, finish, parts, 3, notes)
    mesh = result.to_mesh()
    verts = np.asarray(mesh.vert_properties, np.float32)[:, :3]
    tris = np.asarray(mesh.tri_verts, np.int64).reshape(-1, 3)
    part_of_tri = _part_of_tri(mesh, owner, len(tris))
    face_of_tri = np.asarray(mesh.face_id, np.int64)
    a, b, c = (verts[tris[:, k]].astype(np.float64) for k in range(3))
    area = float(0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1).sum())
    return Result(verts, tris, part_of_tri, int(result.genus()), float(result.volume()), area,
                  notes, (time.perf_counter() - t0) * 1000, face_of_tri)


# ---- with UVs ---------------------------------------------------------------------------
# A part's UVs live on face corners, so one vertex can carry several (a revolve's seam, a hard
# edge between a wall and a cap). Manifold carries per-vertex properties through a boolean and
# interpolates them onto the new vertices a cut makes, as long as it is told which split
# vertices are really the same point (the merge vectors). So each part is fed in with a vertex
# per (point, UV) pair, and what comes back is triangles with a UV on every vertex.

def textured(part):
    """One part as (properties float32 (n, 8): x, y, z, u, v, and where the point was before
    the part's displacements (`Part.base`; the point itself if there are none); tris uint32
    (m, 3); merge_from, merge_to): a vertex for every different UV at a point, and which of
    them coincide."""
    solid = part.solid
    base = getattr(part, "base", None)
    before = solid.verts if base is None or len(base.verts) != len(solid.verts) else base.verts
    polys = solid.polygons()
    loop = solid.loop_uvs()
    props, index, first, tris, merge_from, merge_to = [], {}, {}, [], [], []
    start = 0
    for poly in polys:
        n = len(poly)
        uv = loop[start:start + n] if loop is not None else np.zeros((n, 2), np.float32)
        start += n
        corner = {v: i for i, v in enumerate(poly)}

        def vertex(v):
            u = uv[corner[v]]
            key = (v, round(float(u[0]), 6), round(float(u[1]), 6))
            if key not in index:
                index[key] = len(props)
                props.append((*solid.verts[v], u[0], u[1], *before[v]))
                if v in first:
                    merge_from.append(index[key])
                    merge_to.append(first[v])
                else:
                    first[v] = index[key]
            return index[key]

        for tri in solids.triangulate(solid.verts, poly):
            tris.append([vertex(v) for v in tri])
    return (np.asarray(props, np.float32).reshape(-1, 8), np.asarray(tris, np.uint32).reshape(-1, 3),
            np.asarray(merge_from, np.uint32), np.asarray(merge_to, np.uint32))


def combine_textured(parts, before=False, finish=None):
    """`combine`, keeping UVs: (points (n, 3), uvs (n, 2), tris (m, 3), part_of_tri (m,)). The
    surface is the one `combine` makes; vertices are repeated where the UVs differ. With
    `before`, a fifth array: where each point was before its part's displacements."""
    if _m3 is None:
        raise CsgError("booleans need the manifold3d package (pip install manifold3d)")
    order = [i for i, p in enumerate(parts) if p.mode == "add" and not p.solid.empty] + \
            [i for i, p in enumerate(parts) if p.mode != "add" and not p.solid.empty]
    if not order or parts[order[0]].mode != "add":
        raise CsgError("there is nothing to subtract from: give the shape a part that adds")
    owner, result = {}, None
    for i in order:
        part = parts[i]
        props, tris, merge_from, merge_to = textured(part)
        original = _m3.Manifold.reserve_ids(1)
        mesh = _m3.Mesh(vert_properties=props, tri_verts=tris, merge_from_vert=merge_from,
                        merge_to_vert=merge_to, run_original_id=np.asarray([original], np.uint32),
                        run_index=np.asarray([0, 3 * len(tris)], np.uint32))
        try:
            piece = _m3.Manifold(mesh)
            status = piece.status()
        except Exception as exc:
            raise CsgError(f"part '{part.name}' isn't a closed solid, so it can't be cut or added ({exc})") from None
        if status != _m3.Error.NoError:
            raise CsgError(f"part '{part.name}' isn't a closed solid, so it can't be cut or added "
                           f"({getattr(status, 'name', status)})")
        owner[original] = i
        piece = _bevelled(piece, owner, part.bevels, parts, 8)
        if result is None:
            result = piece
        elif part.mode == "add":
            result = result + piece
        elif part.mode == "subtract":
            result = result - piece
        else:
            result = result ^ piece
    result = _bevelled(result, owner, finish, parts, 8)
    mesh = result.to_mesh()
    props = np.asarray(mesh.vert_properties, np.float32)
    tris = np.asarray(mesh.tri_verts, np.int64).reshape(-1, 3)
    part_of_tri = _part_of_tri(mesh, owner, len(tris))
    out = (props[:, :3].astype(np.float64), props[:, 3:5].astype(np.float64), tris, part_of_tri)
    return out + (props[:, 5:8].astype(np.float64),) if before else out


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
    triangles. Y up by default (what OBJ readers expect)."""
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
