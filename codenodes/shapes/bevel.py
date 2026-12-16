"""Bevels: the edges of a solid rounded or cut, picked by angle, direction, part or name.

A bevel here is done with the same boolean engine as everything else. Along every edge it
picks, a thin bar is built whose cross-section is the corner to remove: the edge itself, a
point `width` along each of the two faces, and an arc between them that meets both faces
smoothly (`segments` straight pieces; 1 is a flat chamfer). An outside corner has its bar
subtracted. An inside corner has the same bar added, which fills it in.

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

NOT_YET = ("cap",)          # needs the solid to remember which command made each face


class NotBuiltYet(ExprError):
    """A way of picking edges that only the Blender host builds so far."""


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


def pick(edges, names, angle, parts):
    """Which edges a bevel's names pick (a bool for each). Names only narrow the edges that
    turn by `angle` or more; with no names, all of those."""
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
        elif name in NOT_YET:
            raise NotBuiltYet(f"bevel {name}: picking edges by `{name}` is not built yet")
        else:
            raise NotBuiltYet(f"bevel {name}: picking edges by an `as` name is not built yet")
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


def bars(points, tris, owner, spec, parts):
    """The bars for one bevel: [(points, tris, part, convex)].

    A bar ends square at the end of its edge. That is exact where the edge stops at a face or
    turns a right angle or sharper. Where another picked edge carries on round a gentler bend
    (the next piece of a round rim, the next side of a hexagon), a square end would leave a
    ridge between the two bars, so each runs on just far enough to meet the other at a mitre."""
    edges = find_edges(points, tris, owner)
    chosen = np.nonzero(pick(edges, spec.get("select"), spec.get("angle", 30.0), parts))[0]
    width, segments = float(spec["width"]), max(1, int(spec.get("segments", 2)))
    if width <= 0 or not len(chosen):
        return []
    extent = float(np.ptp(points, axis=0).max()) or 1.0
    nudge = max(1e-3 * width, 1e-6 * extent)
    meeting = {}                                   # vertex -> the chosen edges that end there
    for e in chosen:
        meeting.setdefault(int(edges["a"][e]), []).append(int(e))
        meeting.setdefault(int(edges["b"][e]), []).append(int(e))
    out = []
    for e in chosen:
        e = int(e)
        convex = bool(edges["convex"][e])
        along = edges["along"][e]
        section, _middle = _section(edges["n1"][e], edges["n2"][e], along, width, segments, convex, nudge)
        reach = []
        for vertex, leaving in ((int(edges["a"][e]), -along), (int(edges["b"][e]), along)):
            gentlest = math.pi
            for o in meeting[vertex]:
                if o != e and bool(edges["convex"][o]) == convex:
                    onward = edges["along"][o] if int(edges["a"][o]) == vertex else -edges["along"][o]
                    gentlest = min(gentlest, math.acos(float(np.clip(np.dot(leaving, onward), -1.0, 1.0))))
            reach.append(width * math.tan(gentlest / 2) + nudge if gentlest < math.radians(85) else 0.0)
        bar_points, bar_tris = _bar(section, points[edges["a"][e]] - along * reach[0],
                                    points[edges["b"][e]] + along * reach[1])
        out.append((bar_points, bar_tris, int(edges["o1"][e]), convex))
    return out
