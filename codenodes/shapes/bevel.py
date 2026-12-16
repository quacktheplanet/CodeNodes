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


def find_edges(points, tris, owner):
    """Every edge two triangles share, as a dict of arrays: a, b (its ends, in the order the
    first triangle winds them), n1, n2 (the two triangles' normals), o1, o2 (their parts),
    turn (degrees the surface turns there), convex (an outside corner), along (its direction)."""
    corners = points[tris]
    normal = _unit(np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]))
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
            "convex": convex, "along": along}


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


def _bar(section, start, end):
    """A closed mesh: the cross-section carried from `start` to `end`. (points, tris), facing out."""
    m = len(section)
    points = np.vstack([start + section, end + section])
    tris = []
    for i in range(m):
        j = (i + 1) % m
        tris += [(i, j, m + j), (i, m + j, m + i)]
    for i in range(1, m - 1):
        tris += [(0, i + 1, i), (m, m + i, m + i + 1)]
    tris = np.array(tris, np.int64)
    corners = points[tris]
    volume = float(np.einsum("ij,ij->i", corners[:, 0], np.cross(corners[:, 1], corners[:, 2])).sum())
    return points, (tris if volume > 0 else tris[:, ::-1])


RIGHT = 0.02               # how far from square (as a cosine, about 1.1 degrees) a corner may be and still get a patch


def _corners(points, edges, chosen, meeting, width):
    """The corners that get a rounded patch: where exactly three picked edges meet, all outside
    corners or all inside ones, square to each other, each long enough to give up `width` at
    both ends. {vertex: (the three edges, their unit directions away from the vertex)}."""
    out = {}
    for vertex, three in meeting.items():
        if len(three) != 3 or len({bool(edges["convex"][e]) for e in three}) != 1:
            continue
        away = [edges["along"][e] if int(edges["a"][e]) == vertex else -edges["along"][e] for e in three]
        long_enough = all(np.linalg.norm(points[edges["b"][e]] - points[edges["a"][e]]) > 2.002 * width for e in three)
        square = all(abs(float(np.dot(away[i], away[j]))) < RIGHT for i, j in ((0, 1), (0, 2), (1, 2)))
        # and each edge's two faces are the planes through it and one of the other two
        faces = True
        for i, e in enumerate(three):
            along = edges["along"][e]
            d1, d2 = np.cross(edges["n1"][e], along), -np.cross(edges["n2"][e], along)
            others = [away[j] for j in range(3) if j != i]
            faces &= any(float(np.dot(d1, others[a])) > 1 - RIGHT and float(np.dot(d2, others[1 - a])) > 1 - RIGHT
                         for a in (0, 1))
        if long_enough and square and faces:
            out[vertex] = (list(three), away)
    return out


def _corner_piece(origin, away, width, segments, nudge):
    """The tool for one corner, in the corner's own frame (`away`: the three edge directions).
    It is the little cube from -nudge to `width` along each edge, less what the patch keeps:
    the patch is an eighth of a ball of radius `width`, centred a `width` in along all three,
    cut into `segments` steps a side so that its three borders are the bars' own arcs.

    Returns (at, patch): at(a, b, c) is the point that far along each of the three edges, and
    patch[(i, j, k)], i + j + k = segments, are the patch's points (i steps toward the face
    across the first edge, and so on)."""
    e0, e1, e2 = away
    n = segments

    def at(a, b, c):
        return origin + a * e0 + b * e1 + c * e2
    centre = at(width, width, width)
    rise = [math.sin(t / n * math.pi / 2) for t in range(n + 1)]
    patch = {}
    for i in range(n + 1):
        for j in range(n + 1 - i):
            k = n - i - j
            if (i, j, k).count(0) == 2:                 # a corner of the patch: exactly on a face
                patch[(i, j, k)] = at(*[0.0 if t == n else width for t in (i, j, k)])
            else:
                patch[(i, j, k)] = centre - width * _unit(rise[i] * e0 + rise[j] * e1 + rise[k] * e2)
    return at, patch


def _loop(at, patch, axis, first, second, width, segments, nudge):
    """A bar's cross-section where it meets a corner piece: the points the piece itself has
    there, in the bar's order (past the edge, past the first face, the arc, past the second
    face). `axis` is which of the corner's three directions the bar runs along; `first` and
    `second` are the directions its two faces run in."""
    def point(along_first, along_second):
        where = [0.0, 0.0, 0.0]
        where[axis], where[first], where[second] = width, along_first, along_second
        return at(*where)
    arc = []
    for t in range(segments + 1):
        index = [0, 0, 0]
        index[first], index[second] = t, segments - t
        arc.append(patch[tuple(index)])
    return np.array([point(-nudge, -nudge), point(width, -nudge)] + arc + [point(-nudge, width)])


def _tube(start, end, cap_start, cap_end):
    """A bar between two cross-sections (the same points in the same order at each end), with
    or without its end faces. (points, tris), facing out."""
    m = len(start)
    points = np.vstack([start, end])
    side, ends = [], []
    for i in range(m):
        j = (i + 1) % m
        side += [(i, j, m + j), (i, m + j, m + i)]
    for i in range(1, m - 1):
        ends += [((0, i + 1, i), cap_start), ((m, m + i, m + i + 1), cap_end)]
    closed = np.array(side + [t for t, _keep in ends], np.int64)
    corners = points[closed]
    volume = float(np.einsum("ij,ij->i", corners[:, 0], np.cross(corners[:, 1], corners[:, 2])).sum())
    tris = np.array(side + [t for t, keep in ends if keep], np.int64)
    return points, (tris if volume > 0 else tris[:, ::-1])


def _corner_mesh(at, patch, width, segments, nudge):
    """The corner piece's own faces, without the three it shares with its bars: the patch and
    the three outer squares. (points, tris, how many of the tris are patch), facing out."""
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
    cube = [(lo, lo, lo), (width, lo, lo), (lo, width, lo), (lo, lo, width), (width, width, lo), (lo, width, width), (width, lo, width)]
    points += [at(*c) for c in cube]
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
    """UVs for a bar's 2 x m points: along the edge, and round the section, in metres."""
    step = np.linalg.norm(np.diff(points[:m], axis=0), axis=1)
    across = np.concatenate([[0.0], np.cumsum(step)])
    length = float(np.linalg.norm(points[m] - points[0]))
    return np.stack([np.repeat([0.0, length], m), np.tile(across, 2)], axis=1)


def _after_filling(points, edges, keep, before, width, nudge):
    """Of the outside edges picked on a shape whose inside corners have just been filled, the
    ones to cut. Filling changes the mesh, so the edges are found again; but the fillings also
    leave small faces of their own (the ends of bars that stop in mid-surface), and their
    edges must not be picked up. So an edge counts when it is one of the outside edges picked
    before the filling (or a piece of one), or when it is the rim of a filling that ends flush
    with a flat face: where an inside edge ran straight into a face that outside edges were
    picked on (the top of a pocket's corner), the rim now goes round the filling."""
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
    flat = math.cos(math.radians(1.0))
    near = width * 1.001 + nudge + reach
    for corner, along in before["flush"]:
        some = mine[~out[mine]]
        if not len(some):
            break
        close = (np.linalg.norm(a[some] - corner, axis=1) <= near) & (np.linalg.norm(b[some] - corner, axis=1) <= near)
        level = (np.abs((a[some] - corner) @ along) <= reach) & (np.abs((b[some] - corner) @ along) <= reach)
        faces = (np.abs(edges["n1"][some] @ along) > flat) != (np.abs(edges["n2"][some] @ along) > flat)
        out[some] = close & level & faces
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


def plan(points, tris, owner, spec, parts, before=None):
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
    edges = find_edges(points, tris, owner)
    keep = pick(edges, spec.get("select"), spec.get("angle", 30.0), parts, points)
    width, segments = float(spec["width"]), max(1, int(spec.get("segments", 2)))
    extent = float(np.ptp(points, axis=0).max()) or 1.0
    nudge = max(1e-3 * width, 1e-6 * extent)
    if before is not None:
        keep = _after_filling(points, edges, keep, before, width, nudge)
    told = {"start": np.zeros((0, 3)), "end": np.zeros((0, 3)), "flush": []}
    if width <= 0 or not keep.any():
        return [], told
    edges = _fused(points, edges, np.nonzero(keep)[0])
    chosen = np.arange(len(edges["a"]))
    meeting = {}                                   # vertex -> the chosen edges that end there
    for e in chosen:
        meeting.setdefault(int(edges["a"][e]), []).append(int(e))
        meeting.setdefault(int(edges["b"][e]), []).append(int(e))
    outside = [int(e) for e in chosen if edges["convex"][e]]
    told["start"], told["end"] = points[edges["a"][outside]], points[edges["b"][outside]]
    for vertex, there in meeting.items():          # where a picked inside edge ends among picked outside ones
        if any(edges["convex"][e] for e in there):
            told["flush"] += [(points[vertex], edges["along"][e]) for e in there if not edges["convex"][e]]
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
    joints = {}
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
            # Only edges that are one crease carrying on have sections that agree there. Two
            # edges that merely meet (a flute's rim and its end wall) do not: no joint for them.
            if float(np.linalg.norm(slid[0] - turned(slid[1]), axis=1).max()) > 0.2 * width:
                continue
            shared = 0.5 * (slid[0] + turned(slid[1]))      # halfway between the two, so neither edge is favoured
            joints[(vertex, kind)] = (pair, {pair[0]: shared, pair[1]: turned(shared)})

    def tube(e):
        """Edge e's bar: (points, tris, which ends are open onto a corner piece or the next bar)."""
        convex = bool(edges["convex"][e])
        along = edges["along"][e]
        section = section_of(e)
        d1 = np.cross(edges["n1"][e], along)
        loops, ends, joined = [], [], []
        for vertex, leaving in ((int(edges["a"][e]), -along), (int(edges["b"][e]), along)):
            if (vertex, convex) in joints:
                loops.append(joints[(vertex, convex)][1][e])
                ends.append(None)
                joined.append(True)
                continue
            if vertex in corners:
                three, away = corners[vertex]
                axis = three.index(e)
                first = max((j for j in range(3) if j != axis), key=lambda j: float(np.dot(d1, away[j])))
                second = 3 - axis - first
                at, patch = pieces[vertex]
                loops.append(_loop(at, patch, axis, first, second, width, segments, nudge))
                ends.append(None)
                joined.append(True)
                continue
            gentlest = math.pi
            for o in meeting[vertex]:
                if o != e and bool(edges["convex"][o]) == convex:
                    onward = edges["along"][o] if int(edges["a"][o]) == vertex else -edges["along"][o]
                    gentlest = min(gentlest, math.acos(float(np.clip(np.dot(leaving, onward), -1.0, 1.0))))
            reach = width * math.tan(gentlest / 2) + nudge if gentlest < math.radians(85) else 0.0
            ends.append(points[vertex] + leaving * reach)
            loops.append(ends[-1] + section)
            joined.append(False)
        if not any(joined):
            return _bar(section, ends[0], ends[1]) + (joined,)
        return _tube(loops[0], loops[1], not joined[0], not joined[1]) + (joined,)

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
        tool_points, tool_tris, tool_uv, tool_face = [], [], [], []
        start = 0
        for x in mine:
            bar_points, bar_tris, _joined = tube(x)
            tool_points.append(bar_points)
            tool_tris.append(bar_tris + start)
            tool_uv.append(_bar_uv(bar_points, m))
            tool_face.append(slot * 256 + np.arange(len(bar_tris)) // 2)
            start += len(bar_points)
            slot += 1
        for vertex in sorted(v for v in corners if find(("corner", v)) == root):
            at, patch = pieces[vertex]
            c_points, c_tris, patch_count = _corner_mesh(at, patch, width, segments, nudge)
            tool_points.append(c_points)
            tool_tris.append(c_tris + start)
            # the patch laid flat as a triangle, its sides as long as the arcs they are
            side = width * math.pi / 2 / segments
            keys = sorted(patch)
            flat = [(side * (j + 0.5 * k), side * 0.8660254037844386 * k) for (_i, j, k) in keys]
            tool_uv.append(np.array(flat + [(0.0, 0.0)] * 7))
            tool_face.append(slot * 256 + np.concatenate([np.arange(patch_count), patch_count + np.arange(6) // 2]))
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
                    "merge_from": np.array(merge_from, np.uint32), "merge_to": np.array(merge_to, np.uint32),
                    "part": int(edges["o1"][e]), "convex": bool(edges["convex"][e])})
    return out, told
