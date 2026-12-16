"""A built shape as one mesh, and as files other programs open.

    from codeshapes import parse, export
    mesh = export.build(parse(source), {"height": 0.4})
    mesh.verts, mesh.polys, mesh.part_of_poly, mesh.part_names
    export.write(mesh, "knob.obj")          # or .stl, or .glb

When a part cuts another (subtract, intersect) or the shape has a `bevel`, every part is
combined with Manifold into one closed solid and the bevels are applied. Otherwise the parts
are kept as they are, side by side, so open parts such as a draped sheet survive.

Shapes are written in metres. OBJ files keep metres and faces (quads and n-gons); STL files
are triangles, in millimetres by default, because that is what slicers expect. glTF files
(.glb) are triangles in metres with normals, UVs and a material per part: the format game
engines, web viewers and most 3D programs read.
"""

from __future__ import annotations

import json
import math
import os
import re
import struct
import zlib

import numpy as np

from . import csg, solids
from .expr import ExprError, evaluate
from .language import measured


class Mesh:
    """Vertices, faces, and which part each face came from."""

    def __init__(self, verts, polys, part_of_poly, part_names, combined, notes=(), parts=None, finish=None):
        self.verts = np.asarray(verts, np.float64).reshape(-1, 3)
        self.polys = [tuple(int(i) for i in p) for p in polys]
        self.part_of_poly = [int(w) for w in part_of_poly]
        self.part_names = list(part_names)
        self.combined = combined            # True when Manifold made one solid of the parts
        self.notes = list(notes)            # [(severity, message)] from the booleans
        self._parts = parts                 # what it was built from, for `textured()`
        self._finish = finish               # the bevels applied after combining
        self._textured = None
        self._before = None                 # where each textured() point was before displacing
        self._atlas = None

    def triangles(self):
        """(m, 3) vertex indices: every face triangulated."""
        tris = []
        for poly in self.polys:
            tris.extend(solids.triangulate(self.verts, list(poly)))
        return np.asarray(tris, np.int64).reshape(-1, 3)

    def textured(self):
        """The same surface as triangles with a UV on every vertex: (points (n, 3), uvs (n, 2),
        tris (m, 3), part_of_tri (m,)). A point is repeated where its UVs differ (a seam, or an
        edge between two surfaces). UVs go through booleans: a cut face carries the cutter's."""
        if self._textured is None:
            if self._parts is None:
                raise ExprError("this mesh wasn't made by export.build, so its UVs aren't known")
            if self.combined:
                *self._textured, self._before = csg.combine_textured(self._parts, before=True, finish=self._finish)
                self._textured = tuple(self._textured)
            else:
                points, uvs, tris, owner, before, start = [], [], [], [], [], 0
                for k, part in enumerate(self._parts):
                    props, t, _from, _to = csg.textured(part)
                    points.append(props[:, :3]); uvs.append(props[:, 3:5]); before.append(props[:, 5:8])
                    tris.append(t.astype(np.int64) + start); owner += [k] * len(t)
                    start += len(props)
                self._textured = (np.vstack(points).astype(np.float64), np.vstack(uvs).astype(np.float64),
                                  np.vstack(tris), np.asarray(owner, np.int64))
                self._before = np.vstack(before).astype(np.float64)
        return self._textured

    def atlas(self, margin=0.01):
        """`textured()` with one UV layout for the whole shape: see `atlas`. Returns
        (points, uvs, tris, part_of_tri, info)."""
        key = float(margin)
        if self._atlas is None or self._atlas[0] != key:
            self._atlas = (key, atlas(*self.textured(), margin=margin))
        return self._atlas[1]

    def __repr__(self):
        return f"Mesh({len(self.verts)} verts, {len(self.polys)} faces, {len(self.part_names)} parts)"


def build(shape, values=None, displace="geometry", refine=0, tolerance=None):
    """The shape at these slider values, as one Mesh. Raises ExprError (CsgError for a boolean
    that can't be done) worded for whoever wrote the shape.

    displace="map" builds a light version for `bake_normal_map`: every `displace` still moves
    the vertices, so the outline is right, but its `refine` is cut down to `refine` (none by
    default). The normal map then carries what the faces are too coarse to show.

    With `tolerance` (metres) the refine is chosen instead: the least that keeps the light
    mesh within that distance of the full one everywhere. The mesh says what was chosen and
    how far off it is, in `mesh.kept_refine` and `mesh.off_by`."""
    if displace == "map" and tolerance is not None:
        tolerance = float(tolerance)
        if not tolerance > 0:
            raise ExprError("the tolerance is a distance in metres, above zero: 0.0005 is half a millimetre")
        full = build(shape, values)
        for kept in range(0, 7):
            mesh = build(shape, values, displace="map", refine=kept)
            mesh.kept_refine, mesh.off_by = kept, off_by(full, mesh)
            if mesh.off_by <= tolerance:
                break
        return mesh
    parts = [p for p in shape.build_parts(values, displace=displace, refine=refine) if not p.solid.empty]
    names = [p.name for p in parts]
    finish = shape.finish_options(values).get("bevels", [])
    if any(p.mode != "add" for p in parts) or finish or any(p.bevels for p in parts):
        result = csg.combine(parts, finish)
        polys, owners = csg.polygons(result)
        return Mesh(result.verts, polys, owners, names, True, result.notes, parts, finish)
    verts, polys, owners, start = [], [], [], 0
    for k, part in enumerate(parts):
        v = np.asarray(part.solid.verts, np.float64)
        verts.append(v)
        for poly in part.solid.polygons():
            polys.append([start + int(i) for i in poly])
            owners.append(k)
        start += len(v)
    return Mesh(np.vstack(verts) if verts else np.zeros((0, 3)), polys, owners, names, False, (), parts)


def off_by(full, light):
    """The farthest any vertex of `full` is from the surface of `light`, in metres: how much of
    the full mesh's outline the light one misses."""
    if not len(full.verts) or not len(light.verts):
        return 0.0
    return float(solids.distance_to_triangles(full.verts, light.verts[light.triangles()]).max())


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


SMOOTH_ANGLE = 30.0        # glTF normals: faces meeting at less than this shade as one surface
DEFAULT_COLOR = (0.72, 0.7, 0.66)


def smooth_normals(points, tris, angle=SMOOTH_ANGLE):
    """A normal for every triangle corner, (m, 3, 3). Around each point, a corner's normal is
    the area-weighted average of the faces there that turn less than `angle` degrees from its
    own, so curved surfaces shade smooth and real edges stay crisp. Points that coincide count
    as one, so a UV seam doesn't show."""
    p = points[tris]
    face = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])               # length = twice the area
    length = np.linalg.norm(face, axis=1, keepdims=True)
    unit = np.divide(face, length, out=np.zeros_like(face), where=length > 0)
    _same, where = np.unique(np.round(points, 7), axis=0, return_inverse=True)
    place = where.reshape(-1)[tris]                                      # (m, 3) welded point ids
    around = {}                                                          # point -> its corners
    for t in range(len(tris)):
        for c in range(3):
            around.setdefault(int(place[t, c]), []).append((t, c))
    limit = math.cos(math.radians(angle))
    out = np.zeros((len(tris), 3, 3))
    for corners in around.values():
        f = np.fromiter((t for t, _c in corners), np.int64, len(corners))
        near = unit[f] @ unit[f].T >= limit                             # which faces count for which
        summed = near.astype(np.float64) @ face[f]
        norm = np.linalg.norm(summed, axis=1, keepdims=True)
        summed = np.divide(summed, norm, out=unit[f].copy(), where=norm > 0)
        for row, (t, c) in enumerate(corners):
            out[t, c] = summed[row]
    return out


# ---- one UV layout for the whole shape ---------------------------------------------------
# Every command gives its surfaces UVs of their own (around and along a revolve, across a
# cap), each filling the 0 to 1 square. To paint or bake one texture for a whole shape, the
# surfaces must share the square without overlapping, at one scale. The code already says what
# the surfaces are, so nothing is unwrapped: each connected piece of UVs is a chart, each chart
# is stretched to its real proportions, and the charts are packed side by side.

def _charts(tris, owner):
    """Which chart each triangle is in: triangles of one part joined across shared edges. A
    vertex is a point with one UV, so a seam or a hard edge between two surfaces has no shared
    edge and ends a chart. (Sharing one vertex is not enough: a cap and a wall can agree on a
    corner's UV by chance.)"""
    parent = list(range(len(tris)))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    seen = {}
    for k, (t, who) in enumerate(zip(tris, owner)):
        for i in range(3):
            a, b = int(t[i]), int(t[(i + 1) % 3])
            edge = (int(who), min(a, b), max(a, b))
            if edge in seen:
                parent[find(k)] = find(seen[edge])
            else:
                seen[edge] = k
    roots = [find(k) for k in range(len(tris))]
    names = {r: k for k, r in enumerate(dict.fromkeys(roots))}
    return np.asarray([names[r] for r in roots], np.int64)


def _true_scale(points, uvs, tris):
    """(su, sv): how far one unit of u and of v really goes on this chart, as the best fit of
    its triangle edges' lengths (length^2 = (su du)^2 + (sv dv)^2). None if the UVs are flat."""
    a, b = tris[:, [0, 1, 2]].reshape(-1), tris[:, [1, 2, 0]].reshape(-1)
    d = (uvs[b] - uvs[a]) ** 2
    length = ((points[b] - points[a]) ** 2).sum(axis=1)
    if float(d.sum()) < 1e-18:
        return None
    fit, *_ = np.linalg.lstsq(d, length, rcond=None)
    if not np.isfinite(fit).all() or fit.min() <= 0:               # one direction unused: share the other's
        both = float(length.sum() / d.sum())
        fit = np.where(fit > 0, fit, both)
    return math.sqrt(float(fit[0])), math.sqrt(float(fit[1]))


def _edge_error(points, flat, tris):
    """(sum of squared differences between drawn and real edge lengths, sum of squared real
    lengths): their ratio's square root is the stretch."""
    a, b = tris[:, [0, 1, 2]].reshape(-1), tris[:, [1, 2, 0]].reshape(-1)
    real = np.linalg.norm(points[b] - points[a], axis=1)
    drawn = np.linalg.norm(flat[b] - flat[a], axis=1)
    return float(((drawn - real) ** 2).sum()), float((real ** 2).sum())


def _eased(points, uvs, tris, along, gores, bins=24):
    """A round surface laid out the way a globe's skin is printed. Its UVs run around it one
    way and along it the other (`along` says which), and how wide it is changes as you go
    along: a ball is widest at its middle, a vase at its belly. So each row is drawn at its
    real width, at its real distance along, and the surface is cut into `gores` strips that
    each stay close to their own middle line. Returns [(triangle rows, vertices, their
    triangles, flat UVs)], or None if the surface isn't laid out that way."""
    al, ar = uvs[:, along], uvs[:, 1 - along]
    a, b = tris[:, [0, 1, 2]].reshape(-1), tris[:, [1, 2, 0]].reshape(-1)
    d_al, d_ar = np.abs(al[b] - al[a]), np.abs(ar[b] - ar[a])
    real = np.linalg.norm(points[b] - points[a], axis=1)
    lo, hi = float(al.min()), float(al.max())
    if hi - lo < 1e-9 or float(np.ptp(ar)) < 1e-9:
        return None
    middle = (al[a] + al[b]) / 2
    slot = np.minimum(((middle - lo) / (hi - lo) * bins).astype(int), bins - 1)
    centres = lo + (np.arange(bins) + 0.5) * (hi - lo) / bins

    def per_slot(pick, ratio):
        got = np.full(bins, np.nan)
        for k in range(bins):
            mine = pick & (slot == k)
            if mine.any():
                got[k] = np.median(ratio[mine])
        known = np.isfinite(got)
        return np.interp(centres, centres[known], got[known]) if known.sum() >= 2 else None

    around = (d_ar > 3 * d_al) & (d_ar > 1e-12)
    across = (d_al > 3 * d_ar) & (d_al > 1e-12)
    width = per_slot(around, real / np.where(around, d_ar, 1.0))       # metres per unit around, by row
    pace = per_slot(across, real / np.where(across, d_al, 1.0))        # metres per unit along, by row
    if width is None or pace is None:
        return None
    edges = lo + np.arange(bins + 1) * (hi - lo) / bins
    gone = np.concatenate([[0.0], np.cumsum(pace * (hi - lo) / bins)])
    y = np.interp(al, edges, gone)
    w = np.interp(al, centres, width)
    start, span = float(ar.min()), float(np.ptp(ar))
    where = ar[tris].mean(axis=1)
    which = np.minimum(((where - start) / span * gores).astype(int), gores - 1)
    out = []
    for g in range(gores):
        rows = np.nonzero(which == g)[0]
        if not len(rows):
            continue
        verts, local = np.unique(tris[rows], return_inverse=True)
        centre = start + (g + 0.5) * span / gores
        flat = np.stack([(ar[verts] - centre) * w[verts], y[verts]], axis=1)
        out.append((rows, verts, local.reshape(-1, 3), flat))
    return out


def _signed_areas(flat, tris):
    a, b, c = flat[tris[:, 0]], flat[tris[:, 1]], flat[tris[:, 2]]
    return (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])


def _overlaps_itself(flat, tris, across=128):
    """Does any part of this layout lie on top of another part of it? Every triangle is drawn
    onto a grid; a square inside two of them is an overlap."""
    lo = flat.min(axis=0)
    px = (flat - lo) / (float((flat.max(axis=0) - lo).max()) or 1.0) * across
    grid = np.zeros((across + 1, across + 1), np.int32)
    for t in tris:
        a, b, c = px[t]
        low = np.floor(np.minimum(np.minimum(a, b), c)).astype(int)
        high = np.ceil(np.maximum(np.maximum(a, b), c)).astype(int) + 1
        ys, xs = np.mgrid[low[1]:high[1], low[0]:high[0]]
        qx, qy = xs + 0.5, ys + 0.5
        e0 = (b[0] - a[0]) * (qy - a[1]) - (b[1] - a[1]) * (qx - a[0])
        e1 = (c[0] - b[0]) * (qy - b[1]) - (c[1] - b[1]) * (qx - b[0])
        e2 = (a[0] - c[0]) * (qy - c[1]) - (a[1] - c[1]) * (qx - c[0])
        m = 1e-6
        inside = ((e0 > m) & (e1 > m) & (e2 > m)) | ((e0 < -m) & (e1 < -m) & (e2 < -m))
        grid[low[1]:high[1], low[0]:high[0]][inside[:grid.shape[0] - low[1], :grid.shape[1] - low[0]]] += 1
    return bool((grid > 1).any())


def _relaxed(points, flat, tris, rounds=400):
    """The layout eased so its edges come closer to their real lengths: each round, every
    vertex moves to where its neighbours, each holding its edge at its real length, would on
    average put it. Returns None if that would fold the layout over itself."""
    pairs = np.unique(np.sort(np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]]), axis=1), axis=0)
    i, j = pairs[:, 0], pairs[:, 1]
    real = np.linalg.norm(points[i] - points[j], axis=1)[:, None]
    degree = np.bincount(np.concatenate([i, j]), minlength=len(flat)).astype(float)[:, None]
    if (degree == 0).any():
        return None
    x = flat.astype(np.float64).copy()
    for _ in range(rounds):
        d = x[i] - x[j]
        reach = d / np.maximum(np.linalg.norm(d, axis=1, keepdims=True), 1e-15) * real
        pull = np.zeros_like(x)
        np.add.at(pull, i, x[j] + reach)
        np.add.at(pull, j, x[i] - reach)
        x = pull / degree
    before, after = _signed_areas(flat, tris), _signed_areas(x, tris)
    scale = float(np.abs(before).max()) or 1.0
    if ((np.sign(before) != np.sign(after)) & (np.abs(before) > 1e-9 * scale)).any():
        return None
    return x


def _by_direction(points, tris):
    """A surface that won't lie flat in one piece, cut by which way it faces: every triangle
    goes with the axis its normal is nearest to (six directions), joined pieces of those are
    each seen straight on, and then eased. [(triangle rows, vertices, their triangles, flat)]."""
    p = points[tris]
    normal = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    axis = np.abs(normal).argmax(axis=1)
    facing = axis * 2 + (normal[np.arange(len(tris)), axis] < 0)
    piece = _charts(tris, facing)                    # joined across edges, within one direction
    # A few triangles on their own (a step in a slope) go with a neighbour, if they face its way.
    size = np.bincount(piece)
    beside = {}
    for t, tri in enumerate(tris):
        for c in range(3):
            a, b = int(tri[c]), int(tri[(c + 1) % 3])
            beside.setdefault((min(a, b), max(a, b)), []).append(t)
    for pair in beside.values():
        for t, other in ((pair[0], pair[-1]), (pair[-1], pair[0])):
            if size[piece[t]] < SMALL_PIECE <= size[piece[other]]:
                way = int(facing[other])
                if normal[t, way // 2] * (-1 if way % 2 else 1) > 0:
                    facing[t] = way
    piece = _charts(tris, facing)
    out = []
    for k in range(int(piece.max()) + 1):
        rows = np.nonzero(piece == k)[0]
        verts, local = np.unique(tris[rows], return_inverse=True)
        local = local.reshape(-1, 3)
        keep = [c for c in range(3) if c != int(facing[rows[0]]) // 2]
        flat = points[verts][:, keep]
        better = _relaxed(points[verts], flat, local)
        if better is not None and not _overlaps_itself(better, local):
            flat = better
        elif _overlaps_itself(flat, local):
            return None
        out.append((rows, verts, local, flat))
    return out


EASE_ABOVE = 0.05          # a chart stretched more than this is laid out as a round surface
EASE_TO = 0.03             # ...cut into as few strips as bring it under this
GORES = (1, 2, 3, 4, 6, 8, 12)
MOST_PIECES = 48           # cutting by facing is given up if it would make more pieces than this
SMALL_PIECE = 8            # ...and pieces with fewer triangles than this join a neighbour


def _lay_out(points, uvs, tris):
    """One chart, flat: [(triangle rows, vertices, their triangles, flat UVs in metres)]. Most
    charts are one piece, their UVs scaled to their real proportions. One that still stretches
    (it is round) is eased; see `_eased`."""
    everything = (np.arange(len(tris)), np.arange(len(points)), tris)
    scale = _true_scale(points, uvs, tris)
    if not scale:
        return [everything + (_flat(points),)]
    plain = uvs * scale
    error, weight = _edge_error(points, plain, tris)
    best, least = [everything + (plain,)], math.sqrt(error / weight) if weight else 0.0
    if least <= EASE_ABOVE:
        return best
    for gores in GORES:
        for along in (0, 1):
            pieces = _eased(points, uvs, tris, along, gores)
            if not pieces:
                continue
            error = sum(_edge_error(points[v], f, t)[0] for _r, v, t, f in pieces)
            stretch = math.sqrt(error / weight)
            if stretch < least - 1e-9:
                best, least = pieces, stretch
        if least <= EASE_TO:
            break
    if least > EASE_TO:                              # still stretched: ease each piece's edges
        eased = []
        for rows, verts, sub, flat in best:
            better = _relaxed(points[verts], flat, sub)
            if better is not None and _overlaps_itself(better, sub):
                better = None
            eased.append((rows, verts, sub, flat if better is None else better))
        error = sum(_edge_error(points[v], f, t)[0] for _r, v, t, f in eased)
        if math.sqrt(error / weight) < least:
            best, least = eased, math.sqrt(error / weight)
    if least > EASE_ABOVE:                           # it won't lie flat in these pieces: cut by facing
        cut = _by_direction(points, tris)
        if cut and len(cut) <= MOST_PIECES:
            error = sum(_edge_error(points[v], f, t)[0] for _r, v, t, f in cut)
            if math.sqrt(error / weight) < least:
                best = cut
    return best


def _flat(points):
    """UVs for a chart that has none: its points laid flat on its own best plane, in metres."""
    centred = points - points.mean(axis=0)
    _u, _s, axes = np.linalg.svd(centred, full_matrices=False)
    return centred @ axes[:2].T


def _pack(sizes, margin):
    """Lay boxes (w, h) out in rows inside a square: ([(x, y)], side). Tallest first, trying a
    few row widths and keeping the smallest square."""
    order = sorted(range(len(sizes)), key=lambda k: -sizes[k][1])
    area = sum((w + margin) * (h + margin) for w, h in sizes)
    widest = max(w for w, _h in sizes) + margin
    best = None
    for grow in (1.0, 1.05, 1.1, 1.2, 1.35, 1.5, 1.75, 2.0, 2.5, 3.0):
        row_width = max(widest, math.sqrt(area) * grow)
        x = y = row = 0.0
        spots = [None] * len(sizes)
        for k in order:
            w, h = sizes[k][0] + margin, sizes[k][1] + margin
            if x > 0 and x + w > row_width + 1e-12:
                x, y, row = 0.0, y + row, 0.0
            spots[k] = (x + margin / 2, y + margin / 2)
            x, row = x + w, max(row, h)
        side = max(row_width, y + row)
        if best is None or side < best[1]:
            best = (spots, side)
    return best


def atlas(points, uvs, tris, owner, margin=0.01):
    """One UV layout for the whole shape: (points, uvs, tris, owner, info). Each chart (a
    connected piece of a part's UVs) is scaled to its real proportions, all at the same size,
    and the charts are packed into the 0 to 1 square without overlapping, `margin` (a share of
    the square) apart. Vertices are repeated where two charts met at one.

    info: charts, texels_per_metre (how many square widths one metre covers), from (which of
    the vertices given each new vertex is), fill (the share of the square in use) and stretch (how far edge lengths in UV are from the real ones, as
    a root-mean-square share: 0 is none)."""
    chart = _charts(tris, owner)
    count = int(chart.max()) + 1 if len(chart) else 0
    if not count:
        return points, uvs, tris, owner, {"charts": 0, "texels_per_metre": 0.0, "fill": 0.0, "stretch": 0.0,
                                           "from": np.arange(len(points))}
    pieces = []                                   # (its triangles, their points, local triangles, flat UVs)
    error = weight = 0.0
    for c in range(count):
        mine = np.nonzero(chart == c)[0]
        used, local = np.unique(tris[mine], return_inverse=True)
        local = local.reshape(-1, 3)
        for rows, verts, sub, flat in _lay_out(points[used], uvs[used], local):
            e, w = _edge_error(points[used][verts], flat, sub)
            error, weight = error + e, weight + w
            if np.ptp(flat[:, 1]) > np.ptp(flat[:, 0]):         # lay every piece on its side
                flat = flat[:, ::-1]
            pieces.append((mine[rows], used[verts], sub, flat - flat.min(axis=0)))
    span = math.sqrt(sum(float(np.prod(f.max(axis=0))) for _m, _p, _l, f in pieces)) or 1.0
    cut = []                                      # a strip longer than the square is cut into lengths
    for mine, came, local, flat in pieces:
        lengths = int(math.ceil(float(flat[:, 0].max()) / span - 1e-9))
        if lengths <= 1:
            cut.append((mine, came, local, flat))
            continue
        middle = flat[local][:, :, 0].mean(axis=1)
        which = np.minimum((middle / (float(flat[:, 0].max()) / lengths)).astype(int), lengths - 1)
        for k in range(lengths):
            rows = np.nonzero(which == k)[0]
            if not len(rows):
                continue
            used, again = np.unique(local[rows], return_inverse=True)
            cut.append((mine[rows], came[used], again.reshape(-1, 3), flat[used] - flat[used].min(axis=0)))
    boxes = [(float(f[:, 0].max()), float(f[:, 1].max())) for _m, _p, _l, f in cut]
    spots, side = _pack(boxes, margin * span)
    source, new_uvs, new_tris, start = [], [], np.zeros_like(tris), 0
    for (mine, came, local, flat), (x, y) in zip(cut, spots):
        new_tris[mine] = local + start
        source.append(came)
        new_uvs.append((flat + (x, y)) / side)
        start += len(came)
    source = np.concatenate(source)
    info = {"charts": len(cut), "texels_per_metre": 1.0 / side, "from": source,
            "fill": sum(w * h for w, h in boxes) / (side * side),
            "stretch": math.sqrt(error / weight) if weight else 0.0}
    return points[source], np.vstack(new_uvs), new_tris, owner, info


# ---- a normal map from the code ----------------------------------------------------------
# A baker normally shoots rays from a low-poly mesh to find a high-poly one, and a cage steers
# the rays. Here both come from the same code: the surface is the mesh, and the detail is the
# `displace` maths, a height at every point in space. So for each texel: where is it on the
# surface, how fast does the height change there along the texture's two directions, and that
# slope is the normal. No second mesh, no rays, no cage.

def tangents(points, uvs, tris, normals):
    """A tangent for every triangle corner, (m, 3, 4): xyz points the way u grows, at right
    angles to the corner's normal, and w is +1 or -1 so that cross(normal, tangent) * w points
    the way v grows (up the image). This is glTF's TANGENT, and the frame a viewer works out
    for itself when a file has none (MikkTSpace), so a baked map reads the same either way."""
    p, uv = points[tris], uvs[tris]
    e1, e2 = p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]
    d1, d2 = uv[:, 1] - uv[:, 0], uv[:, 2] - uv[:, 0]
    det = d1[:, 0] * d2[:, 1] - d2[:, 0] * d1[:, 1]
    inv = 1.0 / np.where(np.abs(det) > 1e-30, det, 1.0)
    along_u = (e1 * d2[:, 1:2] - e2 * d1[:, 1:2]) * inv[:, None]
    along_v = (e2 * d1[:, 0:1] - e1 * d2[:, 0:1]) * inv[:, None]
    sum_u, sum_v = np.zeros_like(points), np.zeros_like(points)
    for corner in range(3):                                   # shared by the triangles round a vertex
        np.add.at(sum_u, tris[:, corner], along_u)
        np.add.at(sum_v, tris[:, corner], along_v)
    t = sum_u[tris]
    t = t - normals * (normals * t).sum(axis=-1, keepdims=True)
    length = np.linalg.norm(t, axis=-1, keepdims=True)
    spare = np.cross(normals, np.where(np.abs(normals[..., :1]) < 0.9, [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]))
    t = np.where(length > 1e-20, t / np.where(length > 1e-20, length, 1.0), spare)
    hand = np.sign((np.cross(normals, t) * sum_v[tris]).sum(axis=-1, keepdims=True))
    return np.concatenate([t, np.where(hand == 0, 1.0, hand)], axis=-1)


def _height(mesh, who, points):
    """The displacement the code asks for at these points of part `who`, in metres."""
    part = mesh._parts[who]
    total = np.zeros(len(points))
    for text, needed, scope in part.detail:
        names = dict(scope)
        names["x"], names["y"], names["z"] = points[:, 0], points[:, 1], points[:, 2]
        names.update(measured(needed, points, {p.name: p.solid for p in mesh._parts}))
        total = total + np.broadcast_to(np.asarray(evaluate(text, names), float), (len(points),))
    return total


def _texels(uvs, tris, size):
    """Which texels of a size x size picture each triangle covers: (rows, cols, triangle,
    weights (n, 3, 1)), the weights being how much of each corner the texel's centre is."""
    rows, cols, which, weights = [], [], [], []
    px = np.stack([uvs[:, 0] * size, (1.0 - uvs[:, 1]) * size], axis=1)
    for k, t in enumerate(tris):
        a, b, c = px[t]
        area = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        if abs(area) < 1e-12:
            continue
        lo = np.floor(np.minimum(np.minimum(a, b), c) - 0.5).astype(int).clip(0, size - 1)
        hi = np.ceil(np.maximum(np.maximum(a, b), c) + 0.5).astype(int).clip(0, size)
        ys, xs = np.mgrid[lo[1]:hi[1], lo[0]:hi[0]]
        qx, qy = xs + 0.5, ys + 0.5
        w0 = ((b[0] - qx) * (c[1] - qy) - (b[1] - qy) * (c[0] - qx)) / area
        w1 = ((c[0] - qx) * (a[1] - qy) - (c[1] - qy) * (a[0] - qx)) / area
        w2 = 1.0 - w0 - w1
        inside = (w0 >= -1e-9) & (w1 >= -1e-9) & (w2 >= -1e-9)
        if inside.any():
            rows.append(ys[inside]); cols.append(xs[inside])
            which.append(np.full(int(inside.sum()), k))
            weights.append(np.stack([w0[inside], w1[inside], w2[inside]], axis=1))
    if not rows:
        return np.zeros(0, int), np.zeros(0, int), np.zeros(0, int), np.zeros((0, 3, 1))
    return np.concatenate(rows), np.concatenate(cols), np.concatenate(which), np.concatenate(weights)[:, :, None]


def _spread(image, done, texels):
    """Paint each chart's edge colour `texels` further out, so filtering doesn't pull in the
    background."""
    for _ in range(int(texels)):
        grown, painted = image.copy(), done.copy()
        for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)):
            src = np.roll(done, (dy, dx), axis=(0, 1))
            if dy == 1: src[0, :] = False
            if dy == -1: src[-1, :] = False
            if dx == 1: src[:, 0] = False
            if dx == -1: src[:, -1] = False
            take = src & ~painted
            grown[take] = np.roll(image, (dy, dx), axis=(0, 1))[take]
            painted |= take
        image, done = grown, painted
    return image


def _any_hit(origin, direction, reach, a, e1, e2, tree):
    """Which rays (origin + t x direction, 0 < t < reach) meet any triangle (corner a, edges e1
    and e2). Every ray walks the tree of boxes at once: the (ray, box) pairs still alive are
    tested together, a pair whose ray misses the box is dropped, the rest move on to the box's
    two children, and at a leaf the ray is tested against its few triangles. A ray that has hit
    something drops out of every pair."""
    node_low, node_high, left, right, first, count, order = tree
    pad = 1e-6 * float(np.abs(np.concatenate([node_low[0], node_high[0]])).max() + reach)
    node_low, node_high = (node_low - pad).astype(np.float32), (node_high + pad).astype(np.float32)
    a, e1, e2 = a.astype(np.float32), e1.astype(np.float32), e2.astype(np.float32)
    blocked = np.zeros(len(origin), bool)
    reach = np.float32(reach)
    for start in range(0, len(origin), 200_000):
        o = origin[start:start + 200_000].astype(np.float32)
        d = direction[start:start + 200_000].astype(np.float32)
        with np.errstate(divide="ignore"):
            inv = np.float32(1.0) / d
        hit_any = np.zeros(len(o), bool)
        ray, node = np.arange(len(o)), np.zeros(len(o), np.int64)
        while len(ray):
            with np.errstate(invalid="ignore"):
                t0, t1 = (node_low[node] - o[ray]) * inv[ray], (node_high[node] - o[ray]) * inv[ray]
            near = np.fmax(np.fmin(t0, t1).max(axis=1), 0.0)       # fmin/fmax: 0 x inf (a ray along a face) counts as no limit
            far = np.fmin(np.fmax(t0, t1).min(axis=1), reach)
            through = near <= far
            ray, node = ray[through], node[through]
            at_leaf = left[node] < 0
            leaf_ray, leaf_node = ray[at_leaf], node[at_leaf]
            if len(leaf_ray):
                n = count[leaf_node]
                r = np.repeat(leaf_ray, n)
                within = np.arange(int(n.sum())) - np.repeat(np.cumsum(n) - n, n)
                tri = order[np.repeat(first[leaf_node], n) + within]
                D, E1, E2 = d[r], e1[tri], e2[tri]
                P = np.cross(D, E2)
                det = (E1 * P).sum(axis=1)
                ok = np.abs(det) > 1e-12
                inv_det = 1.0 / np.where(ok, det, 1.0)
                T = o[r] - a[tri]
                u = (T * P).sum(axis=1) * inv_det
                Q = np.cross(T, E1)
                v = (D * Q).sum(axis=1) * inv_det
                t = (E2 * Q).sum(axis=1) * inv_det
                hit = ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 0) & (t < reach)
                hit_any[r[hit]] = True
            ray, node = ray[~at_leaf], node[~at_leaf]
            ray, node = np.concatenate([ray, ray]), np.concatenate([left[node], right[node]])
            alive = ~hit_any[ray]
            ray, node = ray[alive], node[alive]
        blocked[start:start + 200_000] = hit_any
    return blocked


def bake_occlusion(mesh, size=256, rays=32, reach=None, spread=4):
    """An ambient occlusion map, (size, size, 3) uint8 grey, in the mesh's `atlas()` layout:
    how open each point of the surface is to its surroundings, white for fully open. From each
    texel, `rays` rays go out over the half of space the surface faces; the share that reach
    `reach` metres (a fifth of the shape's size unless given) without meeting the shape is
    the value. Corners, holes and the places where parts meet come out darker."""
    size, rays = int(size), int(rays)
    if not 16 <= size <= 4096 or not 4 <= rays <= 512:
        raise ExprError("an occlusion map is 16 to 4096 texels across, from 4 to 512 rays a texel")
    points, uvs, tris, _owner, _info = mesh.atlas()
    extent = float(np.linalg.norm(np.ptp(points, axis=0))) or 1.0
    reach = float(reach) if reach else 0.2 * extent
    rows, cols, which, weights = _texels(uvs, tris, size)
    image = np.full((size, size, 3), 255, np.uint8)
    done = np.zeros((size, size), bool)
    if not len(rows):
        return image
    corners = points[tris]
    a, e1, e2 = corners[:, 0], corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]
    face = np.cross(e1, e2)
    face /= np.maximum(np.linalg.norm(face, axis=1, keepdims=True), 1e-30)
    origin = (corners[which] * weights).sum(axis=1) + face[which] * (1e-4 * extent)
    n = (smooth_normals(points, tris)[which] * weights).sum(axis=1)
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-30)
    t = np.cross(n, np.where(np.abs(n[:, :1]) < 0.9, [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]))
    t /= np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-30)
    b = np.cross(n, t)
    # the same spread of directions for every texel (more of them near the normal, so each
    # counts the same), turned by a different angle at each texel so no pattern shows
    k = np.arange(rays) + 0.5
    radius, angle = np.sqrt(k / rays), k * math.pi * (3.0 - math.sqrt(5.0))
    turn = ((rows * 73856093) ^ (cols * 19349663)) % 1024 / 1024.0 * 2 * math.pi
    ang = angle[None, :] + turn[:, None]
    dx, dy, dz = radius * np.cos(ang), radius * np.sin(ang), np.sqrt(1.0 - radius ** 2)[None, :]
    direction = dx[..., None] * t[:, None, :] + dy[..., None] * b[:, None, :] + dz[..., None] * n[:, None, :]
    # every ray against a tree of boxes round the triangles, so a ray only meets the few
    # triangles near its path
    tree = solids.box_tree(corners.min(axis=1), corners.max(axis=1))
    count = len(origin)
    blocked = _any_hit(np.repeat(origin, rays, axis=0), direction.reshape(-1, 3), reach, a, e1, e2, tree)
    blocked = blocked.reshape(count, rays)
    open_share = 1.0 - blocked.mean(axis=1)
    image[rows, cols] = np.clip(np.round(open_share * 255), 0, 255).astype(np.uint8)[:, None]
    done[rows, cols] = True
    return _spread(image, done, spread)


def bake_normal_map(mesh, size=1024, spread=4):
    """A tangent-space normal map, (size, size, 3) uint8, of what a light mesh (built with
    displace="map") is too coarse to show of its `displace` commands. The mesh's vertices are
    already displaced, so the outline is right; the map makes up the difference between the
    mesh's own shading and the surface the code means. It is drawn in the mesh's `atlas()`
    layout, for the tangents `tangents()` gives, which is what `gltf_bytes` writes.
    `spread` texels of each chart's edge colour are painted past the edge, so filtering
    doesn't pull in the background."""
    if mesh._parts is None or not any(p.detail for p in mesh._parts):
        raise ExprError("nothing to bake: build the mesh with displace=\"map\" from a shape that has a `displace`")
    size = int(size)
    if not 16 <= size <= 8192:
        raise ExprError("a normal map is between 16 and 8192 texels across")
    points, uvs, tris, owner, info = mesh.atlas()
    normals = smooth_normals(points, tris)
    tangent = tangents(points, uvs, tris, normals)
    rows, cols, which, weights = _texels(uvs, tris, size)
    image = np.zeros((size, size, 3), np.uint8)
    image[:] = (128, 128, 255)
    done = np.zeros((size, size), bool)
    if len(rows):
        unit = lambda v: v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-30)
        n = unit((normals[which] * weights).sum(axis=1))
        t = (tangent[which][:, :, :3] * weights).sum(axis=1)
        t = unit(t - n * (n * t).sum(axis=1, keepdims=True))
        b = np.cross(n, t) * tangent[which][:, 0, 3:4]
        # The surface the code means: each point of the mesh before displacing, moved along the
        # normal there by the height at that point. Its normal leans against the height's slope.
        before = mesh._before[info["from"]]
        before_normals = smooth_normals(before, tris)
        q = (before[tris[which]] * weights).sum(axis=1)
        n0 = unit((before_normals[which] * weights).sum(axis=1))
        side_a = unit(np.cross(n0, np.where(np.abs(n0[:, :1]) < 0.9, [1.0, 0.0, 0.0], [0.0, 1.0, 0.0])))
        side_b = np.cross(n0, side_a)
        step = 0.5 / (info["texels_per_metre"] * size)                 # half a texel, in metres
        meant = n0.copy()
        for who in sorted(set(owner[which].tolist())):
            if not mesh._parts[who].detail:
                continue
            m = owner[which] == who
            da = (_height(mesh, who, q[m] + step * side_a[m]) - _height(mesh, who, q[m] - step * side_a[m])) / (2 * step)
            db = (_height(mesh, who, q[m] + step * side_b[m]) - _height(mesh, who, q[m] - step * side_b[m])) / (2 * step)
            meant[m] = unit(n0[m] - da[:, None] * side_a[m] - db[:, None] * side_b[m])
        # ...written down as seen from the mesh that is there: its own normal, and the texture's
        # two directions. Where the mesh already leans the right way, the map has little to add.
        bent = np.stack([(meant * t).sum(axis=1), (meant * b).sum(axis=1), (meant * n).sum(axis=1)], axis=1)
        bent[:, 2] = np.maximum(bent[:, 2], 0.05)
        bent = unit(bent)
        image[rows, cols] = np.clip(np.round((bent * 0.5 + 0.5) * 255), 0, 255).astype(np.uint8)
        done[rows, cols] = True
    return _spread(image, done, spread)


# ---- how parts look ----------------------------------------------------------------------
# `color`, `roughness` and `metal` are maths. A plain number is a material setting. Maths that
# uses x, y or z is different at every point of the surface, so it is drawn into a texture.

_USES_PLACE = re.compile(r"\b[xyz]\b")
DEFAULT_ROUGHNESS, DEFAULT_METAL = 0.45, 0.0


def _look_at(part, word, points):
    """What `word` (color, roughness or metal) comes to at these points: (n, 3) for color,
    (n,) otherwise; None if the part doesn't say."""
    written = part.look.get(word)
    if written is None:
        return None
    names = dict(part.look.get("scope", {}))
    names["x"], names["y"], names["z"] = points[:, 0], points[:, 1], points[:, 2]
    one = lambda text: np.clip(np.broadcast_to(np.asarray(evaluate(text, names), float), (len(points),)), 0.0, 1.0)
    return np.stack([one(t) for t in written], axis=1) if word == "color" else one(written)


def look_varies(mesh):
    """(does any part's color change from place to place, does any roughness or metal)."""
    parts = mesh._parts or []
    uses = lambda part, word: any(_USES_PLACE.search(t) for t in np.atleast_1d(part.look.get(word, "")))
    return (any(uses(p, "color") for p in parts),
            any(uses(p, "roughness") or uses(p, "metal") for p in parts))


def bake_look(mesh, size=1024, color=DEFAULT_COLOR, spread=4):
    """The textures a shape's `color`, `roughness` and `metal` maths ask for, in the mesh's
    `atlas()` layout: (base colour, metal and roughness), each (size, size, 3) uint8, or None
    where no part's maths changes from place to place (plain material settings do the job).
    The colour picture is sRGB, as glTF wants; the other holds roughness in green and metal in
    blue. Parts that don't say get `color` and the default roughness and metal."""
    if mesh._parts is None:
        raise ExprError("this mesh wasn't made by export.build, so how its parts look isn't known")
    size = int(size)
    if not 16 <= size <= 8192:
        raise ExprError("a texture is between 16 and 8192 texels across")
    want_color, want_rest = look_varies(mesh)
    if not (want_color or want_rest):
        return None, None
    points, uvs, tris, owner, _info = mesh.atlas()
    rows, cols, which, weights = _texels(uvs, tris, size)
    place = (points[tris[which]] * weights).sum(axis=1)
    tint = np.tile(np.asarray(color, float), (len(place), 1))
    rough = np.full(len(place), DEFAULT_ROUGHNESS)
    metal = np.full(len(place), DEFAULT_METAL)
    for who in sorted(set(owner[which].tolist())):
        if not 0 <= who < len(mesh._parts):
            continue
        m = owner[which] == who
        for word, target in (("color", tint), ("roughness", rough), ("metal", metal)):
            got = _look_at(mesh._parts[who], word, place[m])
            if got is not None:
                target[m] = got
    done = np.zeros((size, size), bool)
    done[rows, cols] = True
    pictures = []
    if want_color:
        encoded = np.where(tint <= 0.0031308, tint * 12.92, 1.055 * np.power(np.maximum(tint, 1e-12), 1 / 2.4) - 0.055)
        image = np.zeros((size, size, 3), np.uint8)
        image[:] = np.clip(np.round(np.asarray(color) * 255), 0, 255)
        image[rows, cols] = np.clip(np.round(encoded * 255), 0, 255).astype(np.uint8)
        pictures.append(_spread(image, done, spread))
    else:
        pictures.append(None)
    if want_rest:
        image = np.full((size, size, 3), 255, np.uint8)
        image[rows, cols, 1] = np.clip(np.round(rough * 255), 0, 255).astype(np.uint8)
        image[rows, cols, 2] = np.clip(np.round(metal * 255), 0, 255).astype(np.uint8)
        pictures.append(_spread(image, done, spread))
    else:
        pictures.append(None)
    return tuple(pictures)


def png_bytes(image):
    """An (h, w, 3) uint8 picture as a PNG file."""
    image = np.ascontiguousarray(image, np.uint8)
    h, w = image.shape[:2]
    raw = np.concatenate([np.zeros((h, 1), np.uint8), image.reshape(h, w * 3)], axis=1).tobytes()

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def gltf_bytes(mesh, colors=None, color=DEFAULT_COLOR, roughness=DEFAULT_ROUGHNESS, metalness=DEFAULT_METAL,
               uv="atlas", normal_map=None, occlusion_map=None, color_map=None, metal_rough_map=None):
    """Binary glTF 2.0 (.glb): one mesh, a primitive and a material per part, with positions,
    normals and UVs. Metres, Y up (glTF's convention; shapes are written Z up). `colors` is
    {part name: (r, g, b)}, linear 0-1; a part not named there takes what the shape's own
    `color`, `roughness` and `metal` lines say, and failing that `color`, `roughness` and
    `metalness`. `color_map` and `metal_rough_map` are pictures from `bake_look`, for looks
    that change from place to place. `uv` is "atlas" (one layout for
    the whole shape: nothing overlaps, everything at one scale; see `atlas`) or "surface" (each
    surface fills the 0 to 1 square, as the commands made them). `normal_map` is a picture from
    `bake_normal_map` and `occlusion_map` one from `bake_occlusion`; they are stored in the
    file and used by every material."""
    if uv not in ("atlas", "surface"):
        raise ExprError(f"uv is 'atlas' or 'surface', not {uv!r}")
    pictures = [(name, image) for name, image in (("color", color_map), ("metal and roughness", metal_rough_map),
                                                    ("normal", normal_map), ("occlusion", occlusion_map))
                if image is not None]
    slot = {name: k for k, (name, _image) in enumerate(pictures)}
    if pictures and uv != "atlas":
        raise ExprError("baked maps are drawn in the atlas layout: leave uv as 'atlas'")
    points, uvs, tris, owner = mesh.atlas()[:4] if uv == "atlas" else mesh.textured()
    normals = smooth_normals(points, tris)
    tangent = tangents(points, uvs, tris, normals) if normal_map is not None else None
    y_up = lambda a: np.stack([a[..., 0], a[..., 2], -a[..., 1]], axis=-1)
    chunks, views, accessors, primitives, materials = [], [], [], [], []
    offset = 0

    def add(array, kind, target, bounds=False):
        nonlocal offset
        data = np.ascontiguousarray(array).tobytes()
        pad = (-len(data)) % 4
        views.append({"buffer": 0, "byteOffset": offset, "byteLength": len(data), "target": target})
        entry = {"bufferView": len(views) - 1, "componentType": 5126 if array.dtype == np.float32 else 5125,
                 "count": len(array), "type": kind}
        if bounds:
            entry["min"], entry["max"] = array.min(axis=0).tolist(), array.max(axis=0).tolist()
        accessors.append(entry)
        chunks.append(data + b"\0" * pad)
        offset += len(data) + pad
        return len(accessors) - 1

    for who in sorted(set(owner.tolist())):
        mine = tris[owner == who]
        n = normals[owner == who]
        # a glTF vertex is a point, a UV and a normal: split where the normal differs
        keys = np.concatenate([mine.reshape(-1, 1).astype(np.float64), np.round(n.reshape(-1, 3), 5)], axis=1)
        _unique, first, index = np.unique(keys, axis=0, return_index=True, return_inverse=True)
        source = mine.reshape(-1)[first]
        name = mesh.part_names[who] if 0 <= who < len(mesh.part_names) else "shape"
        part = mesh._parts[who] if mesh._parts and 0 <= who < len(mesh._parts) else None
        said = lambda word: None if part is None else _look_at(part, word, np.zeros((1, 3)))
        rgb = (colors or {}).get(name)
        if rgb is None:
            rgb = said("color")[0] if said("color") is not None else color
        surface = {"baseColorFactor": [float(rgb[0]), float(rgb[1]), float(rgb[2]), 1.0],
                   "roughnessFactor": float(said("roughness")[0]) if said("roughness") is not None else float(roughness),
                   "metallicFactor": float(said("metal")[0]) if said("metal") is not None else float(metalness)}
        if "color" in slot:                         # the picture says it all: don't tint it
            surface["baseColorFactor"] = [1.0, 1.0, 1.0, 1.0]
            surface["baseColorTexture"] = {"index": slot["color"]}
        if "metal and roughness" in slot:
            surface["roughnessFactor"] = surface["metallicFactor"] = 1.0
            surface["metallicRoughnessTexture"] = {"index": slot["metal and roughness"]}
        materials.append({"name": name, "doubleSided": not mesh.combined, "pbrMetallicRoughness": surface})
        if "normal" in slot:
            materials[-1]["normalTexture"] = {"index": slot["normal"]}
        if "occlusion" in slot:
            materials[-1]["occlusionTexture"] = {"index": slot["occlusion"]}
        texcoord = uvs[source].copy()
        texcoord[:, 1] = 1.0 - texcoord[:, 1]                           # glTF's V runs down the image
        primitives.append({"attributes": {
            "POSITION": add(y_up(points[source]).astype(np.float32), "VEC3", 34962, bounds=True),
            "NORMAL": add(y_up(n.reshape(-1, 3)[first]).astype(np.float32), "VEC3", 34962),
            "TEXCOORD_0": add(texcoord.astype(np.float32), "VEC2", 34962)},
            "indices": add(index.reshape(-1).astype(np.uint32), "SCALAR", 34963),
            "material": len(materials) - 1})
        if tangent is not None:
            mine_t = tangent[owner == who].reshape(-1, 4)[first]
            turned = np.concatenate([y_up(mine_t[:, :3]), mine_t[:, 3:]], axis=1)
            primitives[-1]["attributes"]["TANGENT"] = add(turned.astype(np.float32), "VEC4", 34962)
    document = {"asset": {"version": "2.0", "generator": "Code Shapes"}, "scene": 0, "scenes": [{"nodes": [0]}],
                "nodes": [{"mesh": 0, "name": "shape"}], "meshes": [{"name": "shape", "primitives": primitives}],
                "materials": materials, "accessors": accessors, "bufferViews": views,
                "buffers": [{"byteLength": offset}]}
    if pictures:
        document["images"], document["textures"] = [], []
        document["samplers"] = [{"magFilter": 9729, "minFilter": 9987, "wrapS": 33071, "wrapT": 33071}]
        for name, image in pictures:
            picture = png_bytes(image)
            views.append({"buffer": 0, "byteOffset": offset, "byteLength": len(picture)})
            chunks.append(picture + b"\0" * ((-len(picture)) % 4))
            offset += len(chunks[-1])
            document["images"].append({"bufferView": len(views) - 1, "mimeType": "image/png", "name": name})
            document["textures"].append({"source": len(document["images"]) - 1, "sampler": 0})
        document["buffers"][0]["byteLength"] = offset
    text = json.dumps(document, separators=(",", ":")).encode("utf-8")
    text += b" " * ((-len(text)) % 4)
    binary = b"".join(chunks)
    return (struct.pack("<4sII", b"glTF", 2, 12 + 8 + len(text) + 8 + len(binary))
            + struct.pack("<I4s", len(text), b"JSON") + text + struct.pack("<I4s", len(binary), b"BIN\0") + binary)


def write(mesh, path, scale=None, colors=None, uv="atlas", normal_map=None, occlusion_map=None,
          color_map=None, metal_rough_map=None):
    """Write the mesh to `path`; the ending picks the format (.obj, .stl or .glb). `scale`
    multiplies every coordinate: 1 for OBJ and 1000 for STL unless given (glTF is always
    metres). `colors` is {part name: (r, g, b)} and `uv` is "atlas" or "surface", both for glTF.
    Returns the unit written."""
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
    if ending == ".glb":
        if scale not in (None, 1, 1.0):
            raise ExprError("glTF is always in metres: leave --scale out")
        with open(path, "wb") as fh:
            fh.write(gltf_bytes(mesh, colors, uv=uv, normal_map=normal_map, occlusion_map=occlusion_map,
                                color_map=color_map, metal_rough_map=metal_rough_map))
        return "metres"
    raise ExprError(f"don't know how to write '{ending or path}': use .obj, .stl or .glb")
