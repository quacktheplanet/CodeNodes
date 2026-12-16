"""Bevels: the edges of a solid rounded or cut, picked by angle, direction, part or name.

A bevel here is done with the same boolean engine as everything else. Along every edge it
picks, a thin bar is built whose cross-section is the corner to remove: the edge itself, a
point `width` along each of the two faces, and an arc between them that meets both faces
smoothly (`segments` straight pieces; 1 is a flat chamfer). An outside corner has its bar
subtracted. An inside corner has the same bar added, which fills it in.

Bars that follow one another are joined into one tool with a true mitre at each bend, and
where three picked edges meet square to each other a corner piece joins the three, so the
corner comes out as a patch of a ball. Inside corners are filled before outside ones are cut.

    bevel 0.002 segments 3            every sharp edge
    bevel vertical 0.002              only the upright ones
    bevel cut 0.0005                  the rims a subtract left behind

Edges are picked the way the language reference describes: of the edges where the surface turns
by `angle` degrees or more, the ones every name matches.
"""

from __future__ import annotations

import math

import numpy as np

from .expr import ExprError

class NotBuiltYet(ExprError):
    """A way of picking edges that isn't built: the bevel is left off, with a note."""


def _unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-30)


def weld(points, tris):
    """(points, tris) with points at the same place made one, so edges can be followed."""
    extent = float(np.ptp(points, axis=0).max()) or 1.0
    _same, first, where = np.unique(np.round(points / (1e-7 * extent)).astype(np.int64), axis=0,
                                    return_index=True, return_inverse=True)
    return points[first], where.reshape(-1)[tris]


FLAT = math.cos(math.radians(0.5))


def face_normals(points, tris, owner, face=None):
    """A normal for each triangle. Where `face` says which flat face of its part a triangle
    belongs to, and that face is flat, every triangle of it gets the face's normal (its
    triangles' normals, weighed by their size). A boolean can leave slivers, far longer than
    they are wide, whose own normals are no better than the last digit of their corners; this
    way the face is known as well as its largest triangle knows it."""
    corners = points[tris]
    cross = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    normal = _unit(cross)
    if face is None or not len(tris):
        return normal
    key = (np.asarray(owner, np.int64) + 1) * (int(face.max()) + 1) + face
    _, group = np.unique(key, return_inverse=True)
    total = np.zeros((int(group.max()) + 1, 3))
    np.add.at(total, group, cross)
    weight = np.bincount(group, np.linalg.norm(cross, axis=1))
    size = np.linalg.norm(total, axis=1)
    flat = (size >= FLAT * weight) & (size > 0)
    use = flat[group]
    normal[use] = total[group[use]] / size[group[use], None]
    return normal


def find_edges(points, tris, owner, normal=None):
    """Every edge two triangles share, as a dict of arrays: a, b (its ends, in the order the
    first triangle winds them), n1, n2 (the two triangles' normals, or the ones given), o1, o2
    (their parts), turn (degrees the surface turns there), convex (an outside corner), along
    (its direction), t1, t2 (the two triangles)."""
    if normal is None:
        normal = face_normals(points, tris, owner)
    count = len(points)
    start = tris[:, [0, 1, 2]].reshape(-1)
    end = tris[:, [1, 2, 0]].reshape(-1)
    tri = np.repeat(np.arange(len(tris)), 3)
    key = start.astype(np.int64) * count + end
    order = np.argsort(key)
    back = end.astype(np.int64) * count + start
    at = np.searchsorted(key[order], back)
    found = (at < len(key)) & (key[order][np.minimum(at, len(key) - 1)] == back)
    first = found & (start < end)
    other = tri[order][np.minimum(at, len(key) - 1)]
    a, b, t1, t2 = start[first], end[first], tri[first], other[first]
    n1, n2 = normal[t1], normal[t2]
    along = _unit(points[b] - points[a])
    turn = np.degrees(np.arccos(np.clip((n1 * n2).sum(axis=1), -1.0, 1.0)))
    convex = (np.cross(n1, n2) * (points[b] - points[a])).sum(axis=1) > 0
    return {"a": a, "b": b, "n1": n1, "n2": n2, "o1": owner[t1], "o2": owner[t2], "turn": turn,
            "convex": convex, "along": along, "t1": t1, "t2": t2}


def _loops(pairs):
    """Edges (index pairs) sorted into the closed loops they make: a list of lists of vertices."""
    around = {}
    for a, b in sorted(pairs):
        around.setdefault(a, []).append(b)
        around.setdefault(b, []).append(a)
    loops, seen = [], set()
    for start in sorted(around):
        if start in seen:
            continue
        loop, stack = [], [start]
        while stack:
            v = stack.pop()
            if v in seen:
                continue
            seen.add(v)
            loop.append(v)
            stack += [n for n in around[v] if n not in seen]
        loops.append(loop)
    return loops


def on_cap(points, edges, keep, parts):
    """Which of the edges still in `keep` are on the outline of a flat end (`cap`) of an adding
    part. A flat end is known by its plane (the one its own outline lies in): an edge is on
    its outline when it lies in that plane, both its faces are the part's, and exactly one of
    them is the flat end itself. Going by the plane, not the first outline, means the outline
    is still found after another bevel has rounded its corners."""
    out = np.zeros(len(keep), bool)
    extent = float(np.ptp(points, axis=0).max()) or 1.0
    reach = 1e-6 * extent
    flat = math.cos(math.radians(1.0))
    for index, part in enumerate(parts):
        pairs = part.solid.tags.get("cap")
        if not pairs or part.mode != "add":
            continue
        mine = np.nonzero(keep & ~out & (edges["o1"] == index) & (edges["o2"] == index))[0]
        if not len(mine):
            continue
        verts = np.asarray(part.solid.verts, np.float64)
        a, b = points[edges["a"][mine]], points[edges["b"][mine]]
        n1, n2 = edges["n1"][mine], edges["n2"][mine]
        for loop in _loops(pairs):
            ring = verts[loop]
            middle = ring.mean(axis=0)
            # the plane through the outline: across the point of it farthest from the middle,
            # and the one farthest from the line to that
            spread = ring - middle
            first = spread[int(np.argmax((spread * spread).sum(axis=1)))]
            across = np.cross(first, spread)
            size = (across * across).sum(axis=1)
            if not size.max() > 0:
                continue
            normal = _unit(across[int(np.argmax(size))])
            if np.abs(spread @ normal).max() > reach:
                continue                              # not flat (it was displaced): no plane to go by
            in_plane = (np.abs((a - middle) @ normal) <= reach) & (np.abs((b - middle) @ normal) <= reach)
            end1, end2 = np.abs(n1 @ normal) > flat, np.abs(n2 @ normal) > flat
            out[mine] |= in_plane & (end1 != end2)
    return out


def on_named(points, edges, keep, name, parts):
    """Which of the edges still in `keep` lie along an edge a part carries under `name` (a
    name given with `as`). A part's named edges are index pairs into its own mesh, from before
    any boolean; after the booleans the same edge may be in pieces, or partly cut away. So the
    test is where the edge is: both its ends on one of the named edges, and both its faces
    from the part that named it (a rim a boolean cut through that edge is not the edge)."""
    out = np.zeros(len(keep), bool)
    extent = float(np.ptp(points, axis=0).max()) or 1.0
    reach = 1e-6 * extent
    for index, part in enumerate(parts):
        pairs = part.solid.tags.get(name)
        if not pairs:
            continue
        mine = np.nonzero(keep & ~out & (edges["o1"] == index) & (edges["o2"] == index))[0]
        if not len(mine):
            continue
        pairs = np.asarray(sorted(pairs), np.int64)
        verts = np.asarray(part.solid.verts, np.float64)
        start, run = verts[pairs[:, 0]], verts[pairs[:, 1]] - verts[pairs[:, 0]]
        length2 = np.maximum((run * run).sum(axis=1), 1e-300)

        def away(p):                                  # (points, named edges): distance from each to each
            t = np.clip(((p[:, None, :] - start[None]) * run[None]).sum(axis=2) / length2[None], 0.0, 1.0)
            gap = p[:, None, :] - (start[None] + t[..., None] * run[None])
            return np.sqrt((gap * gap).sum(axis=2))
        step = max(1, 2_000_000 // len(pairs))
        for at in range(0, len(mine), step):
            some = mine[at:at + step]
            near = (away(points[edges["a"][some]]) <= reach) & (away(points[edges["b"][some]]) <= reach)
            out[some] = near.any(axis=1)
    return out


def pick(edges, names, angle, parts, points=None):
    """Which edges a bevel's names pick (a bool for each). Names only narrow the edges that
    turn by `angle` or more; with no names, all of those. `points` are the mesh's own, for
    the names that go by where an edge is (`cap`, and names given with `as`)."""
    real = edges["turn"] >= float(angle)
    keep = real.copy()
    modes = np.array([p.mode != "add" for p in parts] + [False])
    by_name = {}
    for index, part in enumerate(parts):
        by_name.setdefault(part.name, []).append(index)
    o1, o2 = edges["o1"], edges["o2"]
    for name in names or ():
        if name in ("all", "sharp"):
            continue
        if name == "vertical":
            keep &= np.abs(edges["along"][:, 2]) > math.cos(math.radians(10))
        elif name == "horizontal":
            keep &= np.abs(edges["along"][:, 2]) < math.sin(math.radians(10))
        elif name == "top":
            keep &= np.maximum(edges["n1"][:, 2], edges["n2"][:, 2]) > 0.9
        elif name == "bottom":
            keep &= np.minimum(edges["n1"][:, 2], edges["n2"][:, 2]) < -0.9
        elif name == "convex":
            keep &= edges["convex"]
        elif name == "concave":
            keep &= ~edges["convex"]
        elif name in ("cut", "join"):
            cuts = modes[o1] | modes[o2]
            keep &= (o1 != o2) & (cuts if name == "cut" else ~cuts)
        elif name in by_name:
            keep &= np.isin(o1, by_name[name]) | np.isin(o2, by_name[name])
        elif points is not None and name == "cap":
            keep &= on_cap(points, edges, keep, parts)
        elif points is not None:                   # a name given with `as`
            keep &= on_named(points, edges, keep, name, parts)
        else:
            raise NotBuiltYet(f"bevel {name}: picking edges by name needs the mesh's points")
    return keep


def _section(n1, n2, along, width, segments, convex, nudge):
    """The bar's cross-section, as offsets from the edge: [past the edge, past the first face,
    the arc from one face to the other, past the second face]. `nudge` pushes the three
    outer points a little way out of an outside corner (or into an inside one), so the bar
    never shares a face with the solid."""
    d1, d2 = np.cross(n1, along), -np.cross(n2, along)
    half = 0.5 * math.acos(float(np.clip(np.dot(d1, d2), -1.0, 1.0)))
    middle = _unit(d1 + d2)
    centre = middle * (width / max(math.cos(half), 1e-9))
    from_a, from_b = width * d1 - centre, width * d2 - centre
    sweep = math.acos(float(np.clip(np.dot(_unit(from_a), _unit(from_b)), -1.0, 1.0)))
    arc = []
    for k in range(segments + 1):
        t = k / segments
        if sweep < 1e-9:
            arc.append(centre + from_a * (1 - t) + from_b * t)
        else:
            arc.append(centre + (math.sin((1 - t) * sweep) * from_a + math.sin(t * sweep) * from_b) / math.sin(sweep))
    side = nudge if convex else -nudge
    return np.array([side * (n1 + n2), width * d1 + side * n1] + arc + [width * d2 + side * n2]), middle


POINTED = math.radians(80)     # a face corner narrower than this, between an edge and one of the other kind, has no room for a full bevel
BARE = 1e-3                    # how much of its width a bar that has faded out still has
RIGHT = 0.02                   # how far (as a cosine, about 1.1 degrees) a face may be from the plane through two edges
SLANT = math.cos(math.radians(30))   # edges closer to each other than 30 degrees (or further apart than 150) get no corner piece


def _corners(points, edges, chosen, meeting, width):
    """The corners that get a rounded patch: where exactly three picked edges meet, all outside
    corners or all inside ones, each pair of them lying in one flat face of the solid, at
    angles not too far from square, each edge long enough for what the pieces at its two ends
    take. {vertex: (the three edges, their unit directions away from the vertex)}."""
    out, takes = {}, {}
    for vertex, three in meeting.items():
        if len(three) != 3 or len({bool(edges["convex"][e]) for e in three}) != 1:
            continue
        away = [edges["along"][e] if int(edges["a"][e]) == vertex else -edges["along"][e] for e in three]
        if any(abs(float(np.dot(away[i], away[j]))) > SLANT for i, j in ((0, 1), (0, 2), (1, 2))):
            continue
        # each edge's two faces are the planes through it and one of the other two
        faces = True
        for i, e in enumerate(three):
            along = edges["along"][e]
            n1, n2 = edges["n1"][e], edges["n2"][e]
            d1, d2 = np.cross(n1, along), -np.cross(n2, along)
            others = [away[j] for j in range(3) if j != i]
            faces &= any(abs(float(np.dot(n1, others[a]))) < RIGHT and float(np.dot(d1, others[a])) > 0
                         and abs(float(np.dot(n2, others[1 - a]))) < RIGHT and float(np.dot(d2, others[1 - a])) > 0
                         for a in (0, 1))
        if not faces:
            continue
        reach = _corner_reach(away, width)
        if reach is None:
            continue
        out[vertex] = (list(three), away)
        for e, far in zip(three, reach):
            takes.setdefault(e, []).append((vertex, far))
    # an edge too short for the pieces at its ends: neither end gets one
    short = set()
    for e, ends in takes.items():
        length = float(np.linalg.norm(points[edges["b"][e]] - points[edges["a"][e]]))
        if 1.001 * max(sum(far for _v, far in ends), 2 * max(far for _v, far in ends)) >= length:
            short.update(vertex for vertex, _far in ends)
    return {vertex: corner for vertex, corner in out.items() if vertex not in short}


def _corner_frame(away, width):
    """What a corner piece is measured with. Along each pair of edges, how far the point of
    the face between them that is a `width` from both lies (`reach[i][j]`, the same along
    either); and `middle`, how far along each edge its bar's end is, taken at the edge itself.
    In a square corner all of these are `width`."""
    reach = [[0.0] * 3 for _ in range(3)]
    for i, j in ((0, 1), (0, 2), (1, 2)):
        cosine = float(np.clip(np.dot(away[i], away[j]), -1.0, 1.0))
        reach[i][j] = reach[j][i] = width / math.sqrt(max(1.0 - cosine * cosine, 1e-12))
    middle = [0.5 * (reach[0][1] + reach[0][2]), 0.5 * (reach[0][1] + reach[1][2]), 0.5 * (reach[0][2] + reach[1][2])]
    return reach, middle


def _corner_ends(origin, away, width):
    """For each of a corner's three edges, the plane its bar ends on: (a point of it, its
    normal). It goes through the two points where the bar's sides touch the faces, a `width`
    from both edges of each face, and leans no more than it must to do so; in a square corner
    it is square to the edge, a `width` along it."""
    reach, middle = _corner_frame(away, width)
    planes = []
    for i in range(3):
        j, k = [x for x in range(3) if x != i]
        on_j = origin + reach[i][j] * (away[i] + away[j])
        on_k = origin + reach[i][k] * (away[i] + away[k])
        centre = origin + middle[i] * away[i] + reach[i][j] * away[j] + reach[i][k] * away[k]
        planes.append((on_j, _unit(np.cross(on_k - on_j, centre - on_j))))
    return planes


def _corner_reach(away, width):
    """How far along each of its three edges a corner piece reaches, or None if the corner is
    too far from square for one (a bar's end would lie too flat along its edge)."""
    planes = _corner_ends(np.zeros(3), away, width)
    reach, middle = _corner_frame(away, width)
    out = []
    for i in range(3):
        _point, normal = planes[i]
        if abs(float(np.dot(normal, away[i]))) < 0.5:
            return None
        out.append(max(reach[i]) * 1.05)
    return out


def _onto(point, along, plane):
    """`point` moved along `along` onto `plane` (a point of it, its normal)."""
    on, normal = plane
    return point + along * (float(np.dot(on - point, normal)) / float(np.dot(along, normal)))


def _corner_piece(origin, away, width, segments, nudge):
    """The tool for one corner, in the corner's own frame (`away`: the three edge directions).
    It is the corner itself, out to where the three bars end, less what the patch keeps.

    In a square corner the patch is an eighth of a ball of radius `width`, centred a `width`
    in along all three edges, cut into `segments` steps a side so that its three borders are
    the bars' own arcs. No ball fits a corner that is not square: its three bars have
    different radii. There the patch is that eighth of a ball sheared three ways, once for
    each bar, so that it runs on from that bar in the bar's own direction and touches the
    bar's two faces where the bar does; a point of the patch is a mix of the three, each
    counting for everything at its own bar's border and for less further from it. Last, each
    border is moved the little it takes to be exactly its bar's arc, and the inside follows.

    Returns (at, patch, outer): at(a, b, c) is the point that far along each of the three
    edges; patch[(i, j, k)], i + j + k = segments, are the patch's points (i steps toward the
    face across the first edge, and so on); and outer holds the piece's other corners: "o"
    just outside the corner itself, "edge" one on each edge where its bar ends, "face" one on
    each face ({(i, j): point}), all a `nudge` outside the solid."""
    e0, e1, e2 = away
    n = segments

    def at(a, b, c):
        return origin + a * e0 + b * e1 + c * e2
    reach, middle = _corner_frame(away, width)
    planes = _corner_ends(origin, away, width)
    rise = [math.sin(t / n * math.pi / 2) for t in range(n + 1)]

    def sheared(q, axis):
        """Where the square corner's point q (in widths along its three edges) goes when the
        corner is sheared to suit the bar along `axis`."""
        first, second = [p for p in range(3) if p != axis]
        where = [0.0, 0.0, 0.0]
        where[axis] = (middle[axis] * q[axis] + (reach[axis][first] - middle[axis]) * q[first]
                       + (reach[axis][second] - middle[axis]) * q[second])
        where[first], where[second] = reach[axis][first] * q[first], reach[axis][second] * q[second]
        return at(*where)

    def shares(index):
        """How much each bar's shearing counts at a point of the patch: all of it on the
        bar's own border, and less the further in (the weights of Nielson's side-vertex blend)."""
        u = [x / n for x in index]
        weights = [(u[(a + 1) % 3] * u[(a + 2) % 3]) ** 2 for a in range(3)]
        total = sum(weights)
        return [x / total for x in weights]
    patch = {}
    for i in range(n + 1):
        for j in range(n + 1 - i):
            k = n - i - j
            index = (i, j, k)
            if index.count(0) == 2:                     # a corner of the patch: exactly on a face
                x, y = [p for p in range(3) if index[p] != n]
                where = [0.0, 0.0, 0.0]
                where[x] = where[y] = reach[x][y]
                patch[index] = at(*where)
            else:
                toward = np.array([rise[i], rise[j], rise[k]])
                q = 1.0 - toward / float(np.linalg.norm(toward))
                if 0 in index:
                    patch[index] = sheared(q, index.index(0))
                else:
                    patch[index] = sum(share * sheared(q, axis) for axis, share in enumerate(shares(index)))
    # each border, as the bar that ends there has it: its arc, slid along its edge onto its end
    moved = {}
    for axis in range(3):
        first, second = [p for p in range(3) if p != axis]
        along = away[axis]
        d1 = _unit(away[first] - float(np.dot(away[first], along)) * along)
        d2 = _unit(away[second] - float(np.dot(away[second], along)) * along)
        half = 0.5 * math.acos(float(np.clip(np.dot(d1, d2), -1.0, 1.0)))
        centre = _unit(d1 + d2) * (width / max(math.cos(half), 1e-9))
        from_a, from_b = width * d1 - centre, width * d2 - centre
        sweep = math.acos(float(np.clip(np.dot(_unit(from_a), _unit(from_b)), -1.0, 1.0)))
        for t in range(1, n):
            index = [0, 0, 0]
            index[first], index[second] = t, n - t      # t steps from the first face's side to the second's
            f = t / n
            if sweep < 1e-9:
                offset = centre + from_a * (1 - f) + from_b * f
            else:
                offset = centre + (math.sin((1 - f) * sweep) * from_a + math.sin(f * sweep) * from_b) / math.sin(sweep)
            moved[tuple(index)] = _onto(origin + offset, along, planes[axis]) - patch[tuple(index)]

    def border(axis, f):
        """How far the border across `axis` was moved, a fraction f of the way along it."""
        first, second = [p for p in range(3) if p != axis]
        t = min(int(f * n), n - 1)
        ends = []
        for step in (t, t + 1):
            index = [0, 0, 0]
            index[first], index[second] = step, n - step
            ends.append(moved.get(tuple(index), np.zeros(3)))
        return ends[0] + (ends[1] - ends[0]) * (f * n - t)
    for index in sorted(patch):
        if 0 in index:
            patch[index] = patch[index] + moved.get(index, np.zeros(3))
            continue
        # inside: each border's move, taken along the line from the patch's opposite corner
        u = [x / n for x in index]
        for axis, share in enumerate(shares(index)):
            first, second = [p for p in range(3) if p != axis]
            patch[index] = patch[index] + share * (1 - u[axis]) * border(axis, u[first] / (u[first] + u[second]))
    lo = -nudge
    outer = {"o": at(lo, lo, lo), "edge": [], "face": {}}
    for axis in range(3):
        where = [lo, lo, lo]
        where[axis] = 0.0
        outer["edge"].append(_onto(at(*where), away[axis], planes[axis]))
    for i, j in ((0, 1), (0, 2), (1, 2)):
        where = [lo, lo, lo]
        where[i] = where[j] = reach[i][j]
        outer["face"][(i, j)] = outer["face"][(j, i)] = at(*where)
    return at, patch, outer


def _loop(patch, outer, axis, first, second, segments):
    """A bar's cross-section where it meets a corner piece: the points the piece itself has
    there, in the bar's order (past the edge, past the first face, the arc, past the second
    face). `axis` is which of the corner's three directions the bar runs along; `first` and
    `second` are the directions its two faces run in."""
    arc = []
    for t in range(segments + 1):
        index = [0, 0, 0]
        index[first], index[second] = t, segments - t
        arc.append(patch[tuple(index)])
    return np.array([outer["edge"][axis], outer["face"][(axis, first)]] + arc + [outer["face"][(axis, second)]])


def _tube(loops, cap_start, cap_end):
    """A bar through two or more cross-sections (the same points in the same order at each),
    with or without its end faces. (points, tris, which end each triangle caps: -1 for the
    sides, 0 for the start, 1 for the end, and a number for each flat face), facing out."""
    m, last = len(loops[0]), (len(loops) - 1) * len(loops[0])
    points = np.vstack(loops)
    side, face, ends = [], [], []
    for r in range(len(loops) - 1):
        for i in range(m):
            j = (i + 1) % m
            side += [(r * m + i, r * m + j, (r + 1) * m + j), (r * m + i, (r + 1) * m + j, (r + 1) * m + i)]
            face += [r * m + i, r * m + i]
    for i in range(1, m - 1):
        ends += [((0, i + 1, i), cap_start, 0), ((last, last + i, last + i + 1), cap_end, 1)]
    closed = np.array(side + [t for t, _keep, _which in ends], np.int64)
    corners = points[closed]
    volume = float(np.einsum("ij,ij->i", corners[:, 0], np.cross(corners[:, 1], corners[:, 2])).sum())
    tris = np.array(side + [t for t, keep, _which in ends if keep], np.int64)
    caps = np.array([-1] * len(side) + [which for _t, keep, which in ends if keep], np.int64)
    face = np.array(face + [last + which for _t, keep, which in ends if keep], np.int64)
    return points, (tris if volume > 0 else tris[:, ::-1]), caps, face


def _corner_mesh(at, patch, outer, segments, nudge):
    """The corner piece's own faces, without the three it shares with its bars: the patch and
    the three outer faces. (points, tris, how many of the tris are patch), facing out."""
    n, lo = segments, -nudge
    keys = sorted(patch)
    index = {key: i for i, key in enumerate(keys)}
    points = [patch[key] for key in keys]
    tris = []
    for i in range(n):
        for j in range(n - i):
            k = n - 1 - i - j
            tris.append((index[(i + 1, j, k)], index[(i, j + 1, k)], index[(i, j, k + 1)]))
            if k >= 1:
                tris.append((index[(i, j + 1, k)], index[(i + 1, j, k)], index[(i + 1, j + 1, k - 1)]))
    patch_count = len(tris)
    base = len(points)
    points += [outer["o"]] + outer["edge"] + [outer["face"][(0, 1)], outer["face"][(1, 2)], outer["face"][(0, 2)]]
    o, a, b, c, ab, bc, ac = range(base, base + 7)
    tris += [(o, a, ab), (o, ab, b), (o, b, bc), (o, bc, c), (o, c, ac), (o, ac, a)]
    points = np.array(points)
    tris = np.array(tris, np.int64)
    # every face is seen from a point just inside the cube's corner, so each can be turned to face away from it
    inside = at(lo / 2, lo / 2, lo / 2)
    corners = points[tris]
    out = np.einsum("ij,ij->i", np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]),
                    corners.mean(axis=1) - inside) > 0
    tris[~out] = tris[~out][:, ::-1]
    return points, tris, patch_count


def _bar_uv(points, m):
    """UVs for a bar's cross-sections of m points each: along the edge, and round the section
    (the widest one's, for a bar that tapers), in metres."""
    loops = points.reshape(-1, m, 3)
    step = np.linalg.norm(np.diff(loops, axis=1), axis=2)
    across = np.concatenate([[0.0], np.cumsum(step[int(np.argmax(step.sum(axis=1)))])])
    along = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(loops[:, 0], axis=0), axis=1))])
    return np.stack([np.repeat(along, m), np.tile(across, len(loops))], axis=1)


def _after_filling(points, edges, keep, before, face):
    """Of the outside edges picked on a shape whose inside corners have just been filled, the
    ones to cut. Filling changes the mesh, so the edges are found again; but the fillings also
    leave small faces of their own (the ends of bars that stop in mid-surface), and their
    edges must not be picked up. So an edge counts when it is one of the outside edges picked
    before the filling (or a piece of one), or when it is the rim of a filling: the edge
    between a filling's curved face and its own end, where that end lies flush in the face
    the inside edge ran into (the top of a pocket's corner). The rim now goes round the
    filling, and so does its bevel.

    `face` is the mesh's face number for each triangle; before["curved"] and before["flush"]
    are the numbers of the fillings' curved faces and of their flush ends."""
    extent = float(np.ptp(points, axis=0).max()) or 1.0
    reach = 1e-6 * extent
    a, b = points[edges["a"]], points[edges["b"]]
    out = np.zeros(len(keep), bool)
    mine = np.nonzero(keep & edges["convex"])[0]
    start, end = before["start"], before["end"]
    if len(mine) and len(start):
        run = end - start
        length2 = np.maximum((run * run).sum(axis=1), 1e-300)

        def away(p):
            t = np.clip(((p[:, None, :] - start[None]) * run[None]).sum(axis=2) / length2[None], 0.0, 1.0)
            gap = p[:, None, :] - (start[None] + t[..., None] * run[None])
            return np.sqrt((gap * gap).sum(axis=2))
        step = max(1, 2_000_000 // len(start))
        for at in range(0, len(mine), step):
            some = mine[at:at + step]
            out[some] = ((away(a[some]) <= reach) & (away(b[some]) <= reach)).any(axis=1)
    if face is not None and len(mine):
        f1, f2 = face[edges["t1"][mine]], face[edges["t2"][mine]]
        curved1, curved2 = np.isin(f1, before["curved"]), np.isin(f2, before["curved"])
        flush1, flush2 = np.isin(f1, before["flush"]), np.isin(f2, before["flush"])
        out[mine] |= (curved1 & flush2) | (curved2 & flush1)
    return out


def _fused(points, edges, chosen):
    """The picked edges, with every run of pieces that carry straight on from one another (the
    same two faces, the same direction, nothing else picked where they meet) made one edge. A
    boolean cuts a straight edge into pieces wherever it likes, and differently from one
    engine to the next; the bevel should not depend on that."""
    at = {}
    for e in chosen:
        at.setdefault(int(edges["a"][e]), []).append(int(e))
        at.setdefault(int(edges["b"][e]), []).append(int(e))

    def onward(e, vertex):
        """The piece that carries straight on from `e` past `vertex`, or None."""
        there = at[vertex]
        if len(there) != 2:
            return None
        o = there[0] if there[1] == e else there[1]
        if bool(edges["convex"][o]) != bool(edges["convex"][e]):
            return None
        if abs(abs(float(np.dot(edges["along"][o], edges["along"][e]))) - 1.0) > 1e-9:
            return None
        n1, n2, m1, m2 = edges["n1"][e], edges["n2"][e], edges["n1"][o], edges["n2"][o]
        same = min(float(np.dot(n1, m1)), float(np.dot(n2, m2))) > 1 - 1e-9
        swapped = min(float(np.dot(n1, m2)), float(np.dot(n2, m1))) > 1 - 1e-9
        return o if same or swapped else None

    out = {key: [] for key in ("a", "b", "n1", "n2", "o1", "o2", "convex", "along")}
    done = set()
    for e in chosen:
        e = int(e)
        if e in done:
            continue
        done.add(e)
        ends = []
        for vertex in (int(edges["a"][e]), int(edges["b"][e])):      # walk out from each end of this piece
            piece = e
            while True:
                nxt = onward(piece, vertex)
                if nxt is None or nxt in done:
                    break
                done.add(nxt)
                vertex = int(edges["b"][nxt]) if int(edges["a"][nxt]) == vertex else int(edges["a"][nxt])
                piece = nxt
            ends.append(vertex)
        # Which way round an edge is held, and the order the edges come in, follow from where
        # they are, not from how the mesh happened to be cut into triangles.
        forward = tuple(points[ends[0]]) <= tuple(points[ends[1]])
        out["a"].append(ends[0] if forward else ends[1])
        out["b"].append(ends[1] if forward else ends[0])
        out["n1"].append(edges["n1"][e] if forward else edges["n2"][e])
        out["n2"].append(edges["n2"][e] if forward else edges["n1"][e])
        out["o1"].append(edges["o1"][e] if forward else edges["o2"][e])
        out["o2"].append(edges["o2"][e] if forward else edges["o1"][e])
        out["convex"].append(edges["convex"][e])
        out["along"].append(edges["along"][e] if forward else -edges["along"][e])
    order = sorted(range(len(out["a"])), key=lambda k: (tuple(points[out["a"][k]]), tuple(points[out["b"][k]])))
    return {key: np.array([value[k] for k in order]) for key, value in out.items()}


def bars(points, tris, owner, spec, parts):
    """The tools for one bevel (see `plan`)."""
    return plan(points, tris, owner, spec, parts)[0]


def plan(points, tris, owner, spec, parts, before=None, face=None):
    """The tools for one bevel, and what a second pass needs to know about this one.

    `before` is that knowledge from a first pass, given when the shape's inside corners have
    been filled since: then only outside edges are picked, and only the ones `_after_filling`
    allows. Each tool is a dict: points, tris, uv (metres, a point each), face (a
    number for each triangle, the same for triangles of one flat face), merge_from and
    merge_to (points that are one point of the mesh), part and convex.

    A bar ends square at the end of its edge. That is exact where the edge stops at a face or
    turns a right angle or sharper. Where another picked edge carries on round a gentler bend
    (the next piece of a round rim, the next side of a hexagon), a square end would leave a
    ridge between the two bars, so each runs on just far enough to meet the other at a mitre.

    Where three picked edges meet square to each other (the corner of a box, of a pocket), the
    three bars stop a `width` short and a corner piece joins them: one tool, whose inside is a
    patch of a ball, so the corner comes out round (or, with one segment, cut flat) instead of
    as three cuts crossing."""
    normal_of = face_normals(points, tris, owner, face)
    edges = find_edges(points, tris, owner, normal_of)
    keep = pick(edges, spec.get("select"), spec.get("angle", 30.0), parts, points)
    width, segments = float(spec["width"]), max(1, int(spec.get("segments", 2)))
    extent = float(np.ptp(points, axis=0).max()) or 1.0
    nudge = max(1e-3 * width, 1e-6 * extent)
    if before is not None:
        keep = _after_filling(points, edges, keep, before, face)
    told = {"start": np.zeros((0, 3)), "end": np.zeros((0, 3))}
    if width <= 0 or not keep.any():
        return [], told
    raw = edges                                    # every edge of the mesh, picked or not
    creases = {}                                   # vertex -> the mesh's sharp edges that end there
    for k in np.nonzero(raw["turn"] >= 30.0)[0]:
        creases.setdefault(int(raw["a"][k]), []).append(int(k))
        creases.setdefault(int(raw["b"][k]), []).append(int(k))
    # Where a filling's curved face runs out into a flat one there is no crease, but the flat
    # face ends there all the same: {vertex: the normal of the flat face, and the line's direction}
    fill_ends, curved = {}, np.zeros(len(tris), bool)
    if before is not None and face is not None and "curved" in before:
        curved = np.isin(face, before["curved"])
        one, two = curved[raw["t1"]], curved[raw["t2"]]
        for k in np.nonzero(one != two)[0]:
            flat_side = raw["n2"][k] if one[k] else raw["n1"][k]
            for vertex in (int(raw["a"][k]), int(raw["b"][k])):
                fill_ends.setdefault(vertex, []).append((flat_side, raw["along"][k]))
    edges = _fused(points, edges, np.nonzero(keep)[0])
    chosen = np.arange(len(edges["a"]))
    meeting = {}                                   # vertex -> the chosen edges that end there
    for e in chosen:
        meeting.setdefault(int(edges["a"][e]), []).append(int(e))
        meeting.setdefault(int(edges["b"][e]), []).append(int(e))
    outside = [int(e) for e in chosen if edges["convex"][e]]
    told["start"], told["end"] = points[edges["a"][outside]], points[edges["b"][outside]]
    corners = _corners(points, edges, chosen, meeting, width)
    pieces = {vertex: _corner_piece(points[vertex], away, width, segments, nudge) for vertex, (_three, away) in corners.items()}
    sections = {}

    def section_of(e):
        if e not in sections:
            sections[e] = _section(edges["n1"][e], edges["n2"][e], edges["along"][e], width, segments,
                                   bool(edges["convex"][e]), nudge)[0]
        return sections[e]

    # Where exactly two picked edges of a kind meet (one carrying on from the other, round a
    # bend or straight on), their bars share one cross-section there and become one tool: the
    # section slid along each edge onto the plane that halves the bend, which is a true mitre
    # whichever way the bend goes. {vertex: (the two edges, the shared loop in each one's order)}
    joints, seams = {}, {}
    for vertex, there in meeting.items():
        if vertex in corners:
            continue
        for kind in (True, False):
            pair = [e for e in there if bool(edges["convex"][e]) == kind]
            if len(pair) != 2:
                continue
            leaving = [-edges["along"][e] if int(edges["a"][e]) == vertex else edges["along"][e] for e in pair]
            across = leaving[0] - leaving[1]
            size = float(np.linalg.norm(across))
            if size < 2 * math.cos(math.radians(75)):        # doubles back on itself: leave the ends square
                continue
            across = across / size
            # The plane the two bars meet on. Halving the bend is right when both edges lie
            # square to the line their faces meet on (a rim round the top of an upright
            # shape). In general it is the plane through the two lines where each face of one
            # edge meets its counterpart on the other: on it, what one bar has on a face the
            # other has on that face's counterpart, so the shared cross-section lies on both.
            faces = [(edges["n1"][e], edges["n2"][e]) for e in pair]
            straight = float(np.dot(faces[0][0], faces[1][0]) + np.dot(faces[0][1], faces[1][1]))
            crossed = float(np.dot(faces[0][0], faces[1][1]) + np.dot(faces[0][1], faces[1][0]))
            lines = []
            for mine, theirs in zip(faces[0], faces[1] if straight >= crossed else faces[1][::-1]):
                line = np.cross(mine, theirs)
                if float(np.linalg.norm(line)) < math.sin(math.radians(1.0)):
                    line = np.cross(mine + theirs, across)       # one face carrying on: the line halving the bend in it
                lines.append(_unit(line))
            plane = np.cross(lines[0], lines[1])
            if float(np.linalg.norm(plane)) > 1e-6:
                plane = _unit(plane) * (1.0 if float(np.dot(plane, across)) >= 0 else -1.0)
                if float(np.dot(plane, across)) > math.cos(math.radians(45)):
                    across = plane
            slid, fits = [], True
            for e, out in zip(pair, leaving):
                slide = -(section_of(e) @ across) / float(np.dot(out, across))
                length = float(np.linalg.norm(points[edges["b"][e]] - points[edges["a"][e]]))
                fits &= float(slide.min()) > -0.45 * length   # or the bar would be pulled back through itself
                slid.append(points[vertex] + section_of(e) + slide[:, None] * out)
            if not fits:
                continue
            # the second edge's section runs the same way round as the first's, or the other
            same_way = np.linalg.norm(slid[1][1] - slid[0][1]) <= np.linalg.norm(slid[1][1] - slid[0][-1])
            turned = (lambda loop: loop) if same_way else (lambda loop: np.vstack([loop[:1], loop[:0:-1]]))
            # One crease carrying on has the same section either side of the bend, and the
            # two bars share it. Two creases that merely meet (a groove's rim and its end
            # wall's) do not. Their bars end square at the corner, and the corner itself gets
            # what both bars would take if each ran on past it: only what is under both cut
            # faces, so neither cut runs on into the other's side.
            if float(np.linalg.norm(slid[0] - turned(slid[1]), axis=1).max()) > 0.2 * width:
                # Each bar stops on the plane of the face only the other crease has (a groove's
                # rim stops at the end wall, the end wall's rim at the groove's side), so
                # neither cuts in behind the other's face.
                faces = [(edges["n1"][e], edges["n2"][e]) for e in pair]
                match = max(((float(np.dot(a, b)), i, j) for i, a in enumerate(faces[0]) for j, b in enumerate(faces[1])))
                ends_here = {}
                if match[0] > math.cos(math.radians(20)):
                    own = (faces[0][1 - match[1]], faces[1][1 - match[2]])      # the face each crease has to itself
                    for k, (e, out) in enumerate(zip(pair, leaving)):
                        wall = own[1 - k]
                        down = float(np.dot(out, wall))
                        length = float(np.linalg.norm(points[edges["b"][e]] - points[edges["a"][e]]))
                        if abs(down) > math.cos(math.radians(75)):
                            slide = -(section_of(e) @ wall) / down
                            if float(slide.min()) > -0.45 * length:
                                if (down > 0) == kind:       # out into the air (a cut), or on into the solid (a filling): a hair further
                                    slide = slide + nudge
                                ends_here[e] = points[vertex] + section_of(e) + slide[:, None] * out
                for e in pair:
                    ends_here.setdefault(e, points[vertex] + section_of(e))
                seams[(vertex, kind)] = (pair, leaving, ends_here)
                continue
            shared = 0.5 * (slid[0] + turned(slid[1]))      # halfway between the two, so neither edge is favoured
            joints[(vertex, kind)] = (pair, {pair[0]: shared, pair[1]: turned(shared)})

    # the triangles round each vertex, for finding the face an edge stops at
    round_vertex = {}
    for k, tri in enumerate(tris):
        for c in range(3):
            round_vertex.setdefault(int(tri[c]), []).append((k, c))
    same_face = math.cos(math.radians(20))

    def stops_at(vertex, e):
        """The face edge e runs into at `vertex`: the outward direction of the faces there that
        are not the edge's own two, when they are one face (or one gently curved one). Each
        triangle counts by the angle it takes up at the vertex, so how a flat face happens to
        be cut into triangles makes no difference."""
        total, others = np.zeros(3), []
        for k, c in round_vertex[vertex]:
            n = normal_of[k]
            if max(float(np.dot(n, edges["n1"][e])), float(np.dot(n, edges["n2"][e]))) > same_face:
                continue
            here, one, two = points[tris[k][c]], points[tris[k][(c + 1) % 3]], points[tris[k][(c + 2) % 3]]
            angle = math.acos(float(np.clip(np.dot(_unit(one - here), _unit(two - here)), -1.0, 1.0)))
            total = total + angle * n
            others.append(n)
        if not others or float(np.linalg.norm(total)) < 1e-12:
            return None
        face = _unit(total)
        return face if all(float(np.dot(n, face)) > same_face for n in others) else None

    def squeezed(vertex, e):
        """How narrow the corner is, in radians, of a face of edge e that has no room for a
        bevel where the edge ends at `vertex` (pi if neither is short of room). A face is short
        of room when its other side there is an edge of the other kind: a cut that ran its
        full width to the end would dig in past an inside edge (or into the filling that has
        taken the inside edge's place), and a filling would stand proud of an outside one."""
        convex, along = bool(edges["convex"][e]), edges["along"][e]
        narrowest = math.pi
        for own in (edges["n1"][e], edges["n2"][e]):
            other_kind = False
            for k in creases.get(vertex, ()):
                if abs(float(np.dot(raw["along"][k], along))) > 1 - 1e-6:
                    continue                                    # a piece of the edge itself
                on_face = max(float(np.dot(raw["n1"][k], own)), float(np.dot(raw["n2"][k], own))) > same_face
                other_kind |= on_face and bool(raw["convex"][k]) != convex
            for flat_side, line in fill_ends.get(vertex, ()) if convex else ():
                # an outside edge's face that ends at a filling there has no more room than one that ends at an inside edge
                other_kind |= abs(float(np.dot(line, along))) <= 1 - 1e-6 and float(np.dot(flat_side, own)) > same_face
            if not other_kind:
                continue
            corner = 0.0
            for k, c in round_vertex[vertex]:
                if float(np.dot(normal_of[k], own)) > same_face and not curved[k]:
                    here, one, two = points[tris[k][c]], points[tris[k][(c + 1) % 3]], points[tris[k][(c + 2) % 3]]
                    corner += math.acos(float(np.clip(np.dot(_unit(one - here), _unit(two - here)), -1.0, 1.0)))
            narrowest = min(narrowest, corner)
        return narrowest

    def tube(e):
        """Edge e's bar: (points, tris, what each triangle is: 1 its curved side, 2 an end that
        lies flush in the face the edge stops at, 0 anything else; and a number for each flat face)."""
        convex = bool(edges["convex"][e])
        along = edges["along"][e]
        section = section_of(e)
        side = nudge if convex else -nudge
        bare = np.zeros_like(section)                 # the section of a bar of almost no width: little but the nudges
        bare[0], bare[1], bare[-1] = side * (edges["n1"][e] + edges["n2"][e]), side * edges["n1"][e], side * edges["n2"][e]
        bare = bare + BARE * (section - bare)         # a thousandth of the width, so no two of its points are one point
        first_point, last_point = points[edges["a"][e]], points[edges["b"][e]]
        length = float(np.linalg.norm(last_point - first_point))
        d1 = np.cross(edges["n1"][e], along)
        loops, joined, flush, taper, gone = [], [], [], [], []
        for vertex, leaving in ((int(edges["a"][e]), -along), (int(edges["b"][e]), along)):
            flush.append(False)
            taper.append(0.0)        # this end fades from nothing: how far along it reaches full width
            gone.append(0.0)         # and how far from the vertex the nothing is
            if (vertex, convex) in joints:
                loops.append(joints[(vertex, convex)][1][e])
                joined.append(True)
                continue
            if vertex in corners:
                three, away = corners[vertex]
                axis = three.index(e)
                first = max((j for j in range(3) if j != axis), key=lambda j: float(np.dot(d1, away[j])))
                second = 3 - axis - first
                _at, patch, outer = pieces[vertex]
                loops.append(_loop(patch, outer, axis, first, second, segments))
                joined.append(True)
                continue
            joined.append(False)
            if (vertex, convex) in seams:
                loops.append(seams[(vertex, convex)][2][e])
                continue
            others = sum(1 for o in meeting[vertex] if o != e and bool(edges["convex"][o]) == convex)
            narrow = squeezed(vertex, e)
            if others < 2 and narrow < POINTED:
                # One of the edge's faces comes to a point here, with an edge of the other
                # kind along its far side (the end of a groove that runs out). A bevel of full
                # width has no room, so it fades to nothing over the stretch where the face is
                # narrower than two widths.
                taper[-1] = 2 * width / max(math.tan(narrow), 1e-9)
                if not convex:
                    # A filling that fades out where outside edges are bevelled too starts
                    # clear of their cuts, which take the faces it would sit on.
                    for o in meeting[vertex]:
                        if edges["convex"][o]:
                            lean = math.sqrt(max(0.0, 1.0 - float(np.dot(along, edges["along"][o])) ** 2))
                            gone[-1] = max(gone[-1], min(3 * width, width / max(lean, 0.2)))
                # and either kind starts where the face is already wider than the little the
                # bar has left there, so nothing of it reaches past the face's other edge
                gone[-1] = min(max(gone[-1], 2 * BARE * width / max(math.tan(narrow), 1e-9)), 0.5 * length)
                loops.append(points[vertex] - leaving * gone[-1] + bare)
                continue
            face = stops_at(vertex, e) if others == 0 else None
            if face is not None and abs(float(np.dot(leaving, face))) > math.cos(math.radians(75)):
                # The edge stops at a face: so does its bar, on that face's own plane, however
                # the face is tilted. A cut carries on a hair past a face it comes out
                # through, and a filling a hair into one it runs into; the other two cases
                # stop exactly on the plane, the filling's end lying flush in the face.
                out_through = float(np.dot(leaving, face)) > 0
                slide = -(section @ face) / float(np.dot(leaving, face))
                if float(slide.min()) > -0.45 * length:
                    if convex == out_through:
                        slide = slide + nudge
                    loops.append(points[vertex] + section + slide[:, None] * leaving)
                    flush[-1] = out_through and not convex
                    continue
            gentlest = math.pi
            for o in meeting[vertex]:
                if o != e and bool(edges["convex"][o]) == convex:
                    onward = edges["along"][o] if int(edges["a"][o]) == vertex else -edges["along"][o]
                    gentlest = min(gentlest, math.acos(float(np.clip(np.dot(leaving, onward), -1.0, 1.0))))
            reach = width * math.tan(gentlest / 2) + nudge if gentlest < math.radians(85) else 0.0
            loops.append(points[vertex] + leaving * reach + section)
        # where an end tapers, the bar has a cross-section more: full width from there on
        # how far each end's own cross-section reaches back along the edge (a corner piece's
        # sits a width in, a mitred one leans): what is left between them is the room there is
        vertices = (first_point, last_point)
        for end, out in ((0, -along), (1, along)):
            if not taper[end]:
                gone[end] = max(0.0, float(((vertices[end] - loops[end]) @ out).max()))
        room = max(length - gone[0] - gone[1], 0.0)
        if taper[0] and taper[1] and taper[0] + taper[1] > 0.98 * room:
            share = taper[0] / (taper[0] + taper[1])                 # the two tapers meet before either is full
            middle = first_point + along * (gone[0] + room * share) + bare + (room * share / taper[0]) * (section - bare)
            loops = [loops[0], middle, loops[1]]
        else:
            inner = []
            if taper[0] and taper[0] < 0.98 * room:
                inner.append(first_point + along * (gone[0] + taper[0]) + section)
            if taper[1] and taper[1] < 0.98 * room:
                inner.append(last_point - along * (gone[1] + taper[1]) + section)
            loops = [loops[0]] + inner + [loops[1]]
        bar_points, bar_tris, caps, local = _tube(loops, not joined[0], not joined[1])
        # the curved face is the strips of the arc; the other strips are the bar's back, which
        # is buried in the solid (a filling) or out in the air (a cut)
        strip = local % len(section)
        kind = np.where((caps < 0) & (strip >= 2) & (strip <= segments + 1), 1, 0)
        for end in (0, 1):
            if flush[end]:
                kind[caps == end] = 2
        return bar_points, bar_tris, kind, local

    # bars that share a corner piece, and the piece, are one tool
    group = {}
    def find(x):
        while group.setdefault(x, x) != x:
            group[x] = group[group[x]]
            x = group[x]
        return x
    for vertex, (three, _away) in corners.items():
        for e in three:
            group[find(("edge", e))] = find(("corner", vertex))
    for (_vertex, _kind), (pair, _loops_there) in joints.items():
        group[find(("edge", pair[1]))] = find(("edge", pair[0]))
    out, done, slot = [], set(), 0
    m = segments + 4
    for e in chosen:
        e = int(e)
        root = find(("edge", e))
        if root in done:
            continue
        done.add(root)
        mine = [int(x) for x in chosen if find(("edge", int(x))) == root]
        tool_points, tool_tris, tool_uv, tool_face, tool_curved = [], [], [], [], []
        start = 0
        for x in mine:
            bar_points, bar_tris, kind, local = tube(x)
            tool_points.append(bar_points)
            tool_tris.append(bar_tris + start)
            tool_uv.append(_bar_uv(bar_points, m))
            tool_face.append(slot * 256 + local)
            tool_curved.append(kind)
            start += len(bar_points)
            slot += 1
        for vertex in sorted(v for v in corners if find(("corner", v)) == root):
            at, patch, outer = pieces[vertex]
            c_points, c_tris, patch_count = _corner_mesh(at, patch, outer, segments, nudge)
            tool_points.append(c_points)
            tool_tris.append(c_tris + start)
            # the patch laid flat as a triangle, its sides as long as the arcs they are
            side = width * math.pi / 2 / segments
            keys = sorted(patch)
            flat = [(side * (j + 0.5 * k), side * 0.8660254037844386 * k) for (_i, j, k) in keys]
            tool_uv.append(np.array(flat + [(0.0, 0.0)] * 7))
            tool_face.append(slot * 256 + np.concatenate([np.arange(patch_count), patch_count + np.arange(6) // 2]))
            tool_curved.append((np.arange(patch_count + 6) < patch_count).astype(np.int64))
            start += len(c_points)
            slot += -(-(patch_count + 3) // 256)
        tool_points, tool_tris = np.vstack(tool_points), np.vstack(tool_tris)
        seen, merge_from, merge_to = {}, [], []
        if len(mine) > 1:
            for i, p in enumerate(tool_points.astype(np.float32)):
                key = p.tobytes()
                if key in seen:
                    merge_from.append(i)
                    merge_to.append(seen[key])
                else:
                    seen[key] = i
        out.append({"points": tool_points, "tris": tool_tris, "uv": np.vstack(tool_uv), "face": np.concatenate(tool_face),
                    "kind": np.concatenate(tool_curved),
                    "merge_from": np.array(merge_from, np.uint32), "merge_to": np.array(merge_to, np.uint32),
                    "part": int(edges["o1"][e]), "convex": bool(edges["convex"][e])})
    # the corners where two different creases meet: two short bars, of which the part they share is used
    for (vertex, kind), (pair, leaving, ends_here) in seams.items():
        both = []
        for e, onward in zip(pair, leaving):
            section = section_of(e)
            p, t, caps, local = _tube([ends_here[e] - 2 * nudge * onward, ends_here[e] + 4 * width * onward], True, True)
            strip = local % len(section)
            both.append({"points": p, "tris": t, "uv": _bar_uv(p, m), "face": slot * 256 + local,
                         "kind": np.where((caps < 0) & (strip >= 2) & (strip <= segments + 1), 1, 0),
                         "merge_from": np.zeros(0, np.uint32), "merge_to": np.zeros(0, np.uint32),
                         "part": int(edges["o1"][e]), "convex": kind})
            slot += 1
        out.append({"shared": both, "part": both[0]["part"], "convex": kind, "face": np.concatenate([b["face"] for b in both]),
                    "kind": np.concatenate([b["kind"] for b in both])})
    return out, told
