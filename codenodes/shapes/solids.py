"""Profiles, and the operations that turn them into solids.

A **profile** is a 2D path: straight runs, arcs, and curves given as maths. Sweeping one
of those through space makes a solid:

    revolve   spin it around an axis  — vases, lamp shades, bottles, bowls, columns
    extrude   push it along a line    — walls, plates, extrusions, letters

Unlike marching a distance field, this makes the mesh directly, so edges land exactly
where the maths says, corners stay sharp, quads follow the shape, and the UVs mean
something (along the profile, and around or along the sweep).

What comes out is meant to be light and easy to keep working on by hand:

* flat ends are single faces (a quad or an n-gon), not a fan of triangles around an
  extra vertex, and they get UVs too;
* points that sit on a straight line between their neighbours are dropped, since a
  straight run swept or spun needs no rings in between (``Profile.keep`` turns it off);
* curves and arcs can be sampled to a tolerance rather than a fixed count, so a gentle
  curve gets few points and a tight one gets many;
* edges remember where they came from (a named profile corner, a cap), so a bevel can
  pick them by name instead of by angle.

Pure numpy, so it can be tested on its own.
"""

from __future__ import annotations

import math

import numpy as np

from .expr import ExprError, evaluate, number

MAX_POINTS = 100_000
MAX_FACES = 2_000_000
CORNER_ANGLE = math.radians(25.0)      # sharper than this counts as an edge, not a curve
COLLINEAR = 1e-7                       # a point this close to the line (x profile size) adds nothing
DENSE = 1024                           # samples taken before a curve is thinned to a tolerance


# ---- resolution ------------------------------------------------------------------------

def circle_steps(radius, span, tolerance, minimum=2, multiple=1, maximum=4096):
    """How many straight pieces an arc of `radius` through `span` radians needs so it
    never strays more than `tolerance` from the true circle."""
    radius, span, tolerance = abs(float(radius)), abs(float(span)), float(tolerance)
    if radius <= 0 or tolerance <= 0 or span <= 0:
        n = minimum
    else:
        c = 1.0 - tolerance / radius
        step = math.pi if c <= -1.0 else 2.0 * math.acos(min(1.0, c))
        n = max(minimum, math.ceil(span / max(step, 1e-9) - 1e-9))
    n = int(math.ceil(n / multiple) * multiple)
    return int(min(max(n, minimum), maximum))


def revolve_segments(points, degrees, tolerance):
    """Segments for a revolve: enough for its widest point, a multiple of 4 on a full
    turn so the mesh is symmetric across both axes (a hole lines up with a cut)."""
    radius = float(np.max(points[:, 0])) if len(points) else 0.0
    span = math.radians(abs(float(degrees)))
    if span >= math.tau - 1e-6:
        return circle_steps(radius, math.tau, tolerance, minimum=8, multiple=4, maximum=256)
    return circle_steps(radius, span, tolerance, minimum=max(2, math.ceil(8 * span / math.tau)),
                        maximum=256)


def simplify(points, tolerance):
    """Indices of the points to keep so the polyline never strays more than `tolerance`
    from the original (Douglas–Peucker, done with a stack rather than recursion)."""
    pts = np.asarray(points, float)
    n = len(pts)
    keep = np.zeros(n, bool)
    if n == 0:
        return np.zeros(0, int)
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        i, j = stack.pop()
        if j <= i + 1:
            continue
        a, b = pts[i], pts[j]
        seg = pts[i + 1:j]
        ab = b - a
        # plain sums of products (no BLAS), so the JavaScript copy gets the same numbers
        length2 = float((ab * ab).sum())
        if length2 < 1e-30:
            diff = seg - a
        else:
            t = np.clip(((seg - a) * ab).sum(axis=1) / length2, 0.0, 1.0)
            diff = seg - (a + t[:, None] * ab)
        d = np.sqrt((diff * diff).sum(axis=1))
        # the first of the (near-)furthest points: on a symmetric curve several tie, and the
        # last bit of a sine can differ between maths libraries, so a plain argmax could pick
        # a different point in the browser than here
        k = int(np.argmax(d >= d.max() * (1 - 1e-9) - 1e-15))
        if d[k] > tolerance:
            m = i + 1 + k
            keep[m] = True
            stack.append((i, m))
            stack.append((m, j))
    return np.nonzero(keep)[0]


def adaptive_t(columns, tolerance, dense=DENSE):
    """The values of t (0..1) worth keeping for a curve given as `columns(t) -> (n, d)`,
    so the thinned curve stays within `tolerance` of the true one."""
    t = np.linspace(0.0, 1.0, dense + 1)
    pts = columns(t)
    if not np.isfinite(pts).all():
        raise ExprError("the curve produced values that are not finite — check the maths")
    return t[simplify(pts, tolerance)]


def _eval_columns(exprs, scope, t):
    names = dict(scope or {})
    names["t"] = t
    return np.stack([np.broadcast_to(np.asarray(evaluate(e, names), dtype=float), t.shape)
                     for e in exprs], axis=-1)


# ---- profiles ----------------------------------------------------------------------------

def _line_of(key):
    """A command's line number from its key (the line, or the line and its repeat rounds)."""
    return key[0] if isinstance(key, tuple) else key


def spline_controls(points):
    """Control points with a mirrored one added at each end, so the curve starts and ends
    on the first and last points heading towards their neighbours."""
    ctrl = np.asarray(points, np.float64)
    return np.vstack([2 * ctrl[0] - ctrl[1], ctrl, 2 * ctrl[-1] - ctrl[-2]])


def spline_at(points, t):
    """A centripetal Catmull-Rom spline through `points` (2D or 3D) at t in 0..1, each span
    between neighbouring points taking an equal share of t. Centripetal: no cusps or loops
    where points bunch up, unlike the uniform kind. (Barry and Goldman's pyramid; the same
    arithmetic as shapes.js and the node version.)"""
    P = spline_controls(points)
    m = len(points) - 1
    t = np.atleast_1d(np.asarray(t, np.float64))
    s = np.clip(t * m, 0.0, m)
    seg = np.minimum(np.floor(s).astype(np.int64), m - 1)
    u = s - seg
    return spline_span(P[seg], P[seg + 1], P[seg + 2], P[seg + 3], u)


def spline_span(p0, p1, p2, p3, u):
    def knot(a, b):
        d = np.sqrt(((b - a) ** 2).sum(axis=-1))
        return np.sqrt(np.maximum(d, 1e-12))
    t1 = knot(p0, p1)
    t2 = t1 + knot(p1, p2)
    t3 = t2 + knot(p2, p3)
    tt = t1 + u * (t2 - t1)

    def lerp(a, b, ta, tb):
        w = ((tt - ta) / (tb - ta))[..., None]
        return a + (b - a) * w
    a1 = lerp(p0, p1, 0.0, t1)
    a2 = lerp(p1, p2, t1, t2)
    a3 = lerp(p2, p3, t2, t3)
    b1 = lerp(a1, a2, 0.0, t2)
    b2 = lerp(a2, a3, t1, t3)
    return lerp(b1, b2, t1, t2)


class Profile:
    """A 2D path in the (x, y) plane. x is the radius when revolved."""

    def __init__(self):
        self.points = []        # [(x, y)]
        self.hard = []          # was this point placed as a corner?
        self.names = []         # a name for the edge this point traces, or None
        self.mods = []          # ("round", r, line) / ("chamfer", d, line) for that corner, or None
        self.closed = False
        self.keep = False       # keep points even when they sit on a straight line
        self.chosen = None      # the count (or t values) the last arc / curve used
        # Where each point came from, so another builder (Geometry Nodes) can rebuild the
        # same points from the same maths: (line, "pt"|"arc"|"curve"|"corner", sample).
        self.op = None          # the line being built; set by whoever drives the profile
        self.origin = []
        self.arcs = {}          # line -> {"start": origin, "steps": n, "clockwise": bool}
        self.curves = {}        # line -> the t values used
        self.splines = {}       # line -> {"start": origin or None, "t": t values, "count": points}
        self.corner_info = {}   # line -> {"prev", "at", "next": origins, "kind", "steps"}
        self.final_origin = None
        # which points (after repeats are merged) the plan kept: points a slider later lines
        # up are kept anyway, so the topology doesn't change (None: decide now)
        self.planned_keep = None
        self.kept_idx = None

    # -- building ---------------------------------------------------------------------
    def _mod(self, corner):
        while len(self.mods) < len(self.points) - 1:
            self.mods.append(None)
        self.mods.append(corner)

    def move(self, x, y, name=None, corner=None):
        if self.points:
            raise ExprError("'move' can only start a profile; use line, arc or curve after that")
        self.points.append((float(x), float(y)))
        self.hard.append(True)
        self.names.append(name)
        self.origin.append((self.op, "pt", 0))
        self._mod(corner)
        return self

    def _here(self, what):
        if not self.points:
            raise ExprError(f"'{what}' needs a starting point: put a 'move' first")
        return self.points[-1]

    def line(self, x, y, name=None, corner=None):
        # with nothing before it, a line starts the outline (so a repeat can open a profile)
        self.points.append((float(x), float(y)))
        self.hard.append(True)
        self.names.append(name)
        self.origin.append((self.op, "pt", 0))
        self._mod(corner)
        return self

    def apply_corners(self, steps_for=None):
        """Turn each corner marked `round r` into an arc tangent to both runs, and each
        `chamfer d` into a straight cut, in the profile itself, so the fillet is exact,
        made of clean quads once swept, and the same in every build of the language.
        `steps_for(line, radius, angle)` says how many pieces an arc gets."""
        mods = list(self.mods) + [None] * (len(self.points) - len(self.mods))
        if not any(mods):
            return self
        origins = self.origin if len(self.origin) == len(self.points) else [None] * len(self.points)
        pts, hard, names, mm, org = [], [], [], [], []
        for p, h, nm, md, og in zip(self.points, self.hard, self.names, mods, origins):
            if pts and math.dist(p, pts[-1]) <= 1e-9:
                hard[-1] = hard[-1] or h
                names[-1] = names[-1] or nm
                mm[-1] = mm[-1] or md
                continue
            pts.append(p); hard.append(h); names.append(nm); mm.append(md); org.append(og)
        if self.closed and len(pts) > 1 and math.dist(pts[0], pts[-1]) <= 1e-9:
            pts.pop(); hard.pop(); names[0] = names[0] or names.pop(); mm[0] = mm[0] or mm.pop(); org.pop()
        n = len(pts)
        cut = [0.0] * n                     # how far each corner eats into its runs
        info = [None] * n
        for i, md in enumerate(mm):
            if md is None:
                continue
            kind, size, line = md
            if not self.closed and (i == 0 or i == n - 1):
                raise ExprError(f"line {_line_of(line)}: `{kind}` needs a corner, but this is the end of an open profile")
            a, b = pts[i - 1], pts[(i + 1) % n]
            ax, ay = pts[i][0] - a[0], pts[i][1] - a[1]
            bx, by = b[0] - pts[i][0], b[1] - pts[i][1]
            la, lb = math.sqrt(ax * ax + ay * ay), math.sqrt(bx * bx + by * by)
            ua, ub = (ax / la, ay / la), (bx / lb, by / lb)
            cosine = min(1.0, max(-1.0, ua[0] * ub[0] + ua[1] * ub[1]))
            turn = math.acos(cosine)
            if turn < 1e-6:
                raise ExprError(f"line {_line_of(line)}: `{kind}` needs a corner, but the outline runs straight on here")
            if turn > math.pi - 1e-6:
                raise ExprError(f"line {_line_of(line)}: the outline doubles back here, so there is no corner to {kind}")
            size = float(size)
            if size <= 0:
                raise ExprError(f"line {_line_of(line)}: {kind} needs a size above 0")
            cut[i] = size * math.tan(turn / 2) if kind == "round" else size
            info[i] = (kind, size, line, ua, ub, turn, ua[0] * ub[1] - ua[1] * ub[0])
        for i in range(n if self.closed else n - 1):
            j = (i + 1) % n
            length = math.dist(pts[i], pts[j])
            if cut[i] + cut[j] > length * (1 + 1e-9) + 1e-12:
                big, other = (i, j) if cut[i] >= cut[j] else (j, i)
                kind, size, line = info[big][:3]
                also = f" beside the {info[other][0]} on line {_line_of(info[other][2])}" if info[other] else ""
                raise ExprError(f"line {_line_of(line)}: {kind} {size:g} doesn't fit{also}: it needs "
                                f"{cut[i] + cut[j]:.4g} of a straight run only {length:.4g} long")
        out_p, out_h, out_n, out_o = [], [], [], []
        for i in range(n):
            if info[i] is None:
                out_p.append(pts[i]); out_h.append(hard[i]); out_n.append(names[i]); out_o.append(org[i])
                continue
            kind, size, line, ua, ub, turn, side = info[i]
            t = cut[i]
            q1 = (pts[i][0] - ua[0] * t, pts[i][1] - ua[1] * t)
            q2 = (pts[i][0] + ub[0] * t, pts[i][1] + ub[1] * t)
            self.corner_info[line] = {"prev": org[i - 1], "at": org[i], "next": org[(i + 1) % n],
                                      "kind": kind, "steps": 1}
            if kind == "chamfer":
                out_p += [q1, q2]; out_h += [True, True]; out_n += [names[i], names[i]]
                out_o += [(line, "corner", 0), (line, "corner", 1)]
                continue
            steps = steps_for(line, size, turn) if steps_for else None
            if steps is None:                   # no detail to go by: 6 pieces per quarter turn
                steps = math.ceil(turn / (math.pi / 2) * 6)
            steps = max(2, int(steps))
            bx, by = ub[0] - ua[0], ub[1] - ua[1]
            bl = math.sqrt(bx * bx + by * by)
            reach = size / math.cos(turn / 2)
            c = (pts[i][0] + bx / bl * reach, pts[i][1] + by / bl * reach)
            a0 = math.atan2(q1[1] - c[1], q1[0] - c[0])
            sweep = turn if side > 0 else -turn
            arc = [q1] + [(c[0] + size * math.cos(a0 + sweep * k / steps),
                           c[1] + size * math.sin(a0 + sweep * k / steps)) for k in range(1, steps)] + [q2]
            out_p += arc; out_h += [False] * len(arc); out_n += [names[i]] * len(arc)
            out_o += [(line, "corner", k) for k in range(steps + 1)]
            self.corner_info[line]["steps"] = steps
        self.points, self.hard, self.names, self.origin = out_p, out_h, out_n, out_o
        self.mods = [None] * len(out_p)
        return self

    def arc(self, x, y, radius, steps=16, clockwise=False, name=None, tolerance=None):
        """A circular arc from where we are to (x, y), bulging by `radius`. With
        `steps=None` the count comes from `tolerance`."""
        x0, y0 = self._here("arc")
        x1, y1 = float(x), float(y)
        dx, dy = x1 - x0, y1 - y0
        span = math.hypot(dx, dy)
        if span < 1e-12:
            raise ExprError("an arc needs to end somewhere else than it starts")
        radius = float(radius)
        if abs(radius) < span / 2 - 1e-9:
            raise ExprError(f"radius {radius:g} is too small to reach that point "
                            f"(needs at least {span / 2:g})")
        height = math.sqrt(max(abs(radius) ** 2 - (span / 2) ** 2, 0.0))
        mx, my = (x0 + x1) / 2, (y0 + y1) / 2
        nx, ny = -dy / span, dx / span
        side = -1.0 if clockwise else 1.0
        cx, cy = mx + nx * height * side, my + ny * height * side
        a0 = math.atan2(y0 - cy, x0 - cx)
        a1 = math.atan2(y1 - cy, x1 - cx)
        if clockwise and a1 > a0:
            a1 -= math.tau
        if not clockwise and a1 < a0:
            a1 += math.tau
        if steps is None:
            steps = circle_steps(radius, a1 - a0, tolerance or 0.0)
        steps = max(2, int(steps))
        self.chosen = steps
        self.arcs[self.op] = {"start": self.origin[-1], "steps": steps, "clockwise": bool(clockwise)}
        for k in range(1, steps + 1):
            a = a0 + (a1 - a0) * k / steps
            self.points.append((cx + abs(radius) * math.cos(a), cy + abs(radius) * math.sin(a)))
            self.hard.append(k == steps)
            self.names.append(name if k == steps else None)
            self.origin.append((self.op, "arc", k))
        return self

    def curve(self, x_expr, y_expr, steps=24, scope=None, name=None, t=None, tolerance=None):
        """A run of points from maths: x and y as functions of t, which goes 0 → 1.

        `t` gives the exact parameter values to use; `steps=None` with a `tolerance`
        picks them adaptively (more where it bends, none where it is straight)."""
        if t is None:
            if steps is None:
                t = adaptive_t(lambda tt: _eval_columns((x_expr, y_expr), scope, tt), tolerance or 0.0)
            else:
                t = np.linspace(0.0, 1.0, max(1, int(steps)) + 1)
        t = np.asarray(t, float)
        self.chosen = t
        names = dict(scope or {})
        names["t"] = t
        xs = np.broadcast_to(np.asarray(evaluate(x_expr, names), dtype=float), t.shape)
        ys = np.broadcast_to(np.asarray(evaluate(y_expr, names), dtype=float), t.shape)
        if not (np.isfinite(xs).all() and np.isfinite(ys).all()):
            raise ExprError("the curve produced values that are not finite — check the maths")
        first = 1 if self.points else 0          # t=0 repeats where we already are
        self.curves[self.op] = t
        if not self.points:
            self.points.append((float(xs[0]), float(ys[0])))
            self.hard.append(True)
            self.names.append(None)
            self.origin.append((self.op, "curve", 0))
        for k in range(max(first, 1), len(t)):
            self.points.append((float(xs[k]), float(ys[k])))
            self.hard.append(k == len(t) - 1)
            self.names.append(name if k == len(t) - 1 else None)
            self.origin.append((self.op, "curve", k))
        return self

    def spline(self, points, steps=None, name=None, t=None, tolerance=None):
        """A smooth curve from where we are (if anywhere) through `points`, ending on the last."""
        listed = [(float(x), float(y)) for x, y in points]
        start = self.origin[-1] if self.points else None
        ctrl = ([self.points[-1]] if self.points else []) + listed
        if len(ctrl) < 2:
            raise ExprError("a spline needs at least two points to pass through")
        if t is None:
            if steps is None:
                t = adaptive_t(lambda tt: spline_at(ctrl, tt), tolerance or 0.0)
            else:
                t = np.linspace(0.0, 1.0, max(1, int(steps)) + 1)
        t = np.asarray(t, float)
        self.chosen = t
        self.splines[self.op] = {"start": start, "t": t, "count": len(listed)}
        pts = spline_at(ctrl, t)
        if not np.isfinite(pts).all():
            raise ExprError("the spline produced values that are not finite")
        first = 1 if self.points else 0
        for k in range(first, len(t)):
            self.points.append((float(pts[k, 0]), float(pts[k, 1])))
            self.hard.append(k == len(t) - 1 or k == 0)
            self.names.append(name if k == len(t) - 1 else None)
            self.origin.append((self.op, "spline", k))
        return self

    def close(self):
        self.closed = True
        return self

    # -- what came out -------------------------------------------------------------------
    def finish(self):
        """(points, sharp) with repeats removed. sharp marks a real corner."""
        points, sharp, _names, _dropped = self.finish_full()
        return points, sharp

    def finish_full(self):
        """(points, sharp, names, dropped): as `finish`, plus each point's edge name and how
        many points were dropped for sitting on a straight line between their neighbours."""
        if len(self.points) < 2:
            raise ExprError("a profile needs at least two points")
        names_in = self.names if len(self.names) == len(self.points) else [None] * len(self.points)
        org_in = self.origin if len(self.origin) == len(self.points) else [None] * len(self.points)
        pts, hard, names, org = [self.points[0]], [self.hard[0]], [names_in[0]], [org_in[0]]
        for p, h, nm, og in zip(self.points[1:], self.hard[1:], names_in[1:], org_in[1:]):
            if math.dist(p, pts[-1]) > 1e-9:
                pts.append(p)
                hard.append(h)
                names.append(nm)
                org.append(og)
            else:
                if h:
                    hard[-1] = True
                if nm and not names[-1]:
                    names[-1] = nm
        if self.closed and math.dist(pts[0], pts[-1]) < 1e-9:
            pts.pop()
            hard.pop()
            org.pop()
            nm = names.pop()
            if nm and not names[0]:
                names[0] = nm
        if len(pts) < 2:
            raise ExprError("a profile needs at least two points that aren't in the same place")
        if len(pts) > MAX_POINTS:
            raise ExprError(f"that profile has {len(pts):,} points; keep it under {MAX_POINTS:,}")
        arr = np.array(pts, dtype=np.float64)
        dropped = 0
        self.kept_idx = list(range(len(arr)))
        if not self.keep and len(arr) >= 3:
            idx = _drop_collinear(arr, names, self.closed)
            plan = self.planned_keep
            if plan is not None and (not plan or max(plan) < len(arr)):
                # drop only what the plan dropped and is still on a straight line now
                planned, now = set(plan), set(idx)
                idx = [i for i in range(len(arr)) if i in planned or i in now]
            self.kept_idx = list(idx)
            dropped = len(arr) - len(idx)
            if dropped:
                arr = arr[idx]
                hard = [hard[i] for i in idx]
                names = [names[i] for i in idx]
                org = [org[i] for i in idx]
        self.final_origin = org
        return arr, _corners(arr, np.array(hard, bool), self.closed), names, dropped

    def length(self):
        pts, _ = self.finish()
        seg = np.linalg.norm(np.diff(pts, axis=0), axis=1)
        return float(seg.sum())


def _drop_collinear(points, names, closed):
    """Indices of the points worth keeping: a point lying on the straight line between its
    neighbours (and between them, not a spike back) traces nothing new when swept."""
    n = len(points)
    size = float(np.ptp(points, axis=0).max()) or 1.0
    tol = COLLINEAR * size
    keep = list(range(n))
    for _ in range(n):                      # each pass removes something or stops
        m = len(keep)
        if m <= (3 if closed else 2):
            break
        out, removed = [], False
        for k in range(m):
            i = keep[k]
            if (not closed and (k == 0 or k == m - 1)) or names[i]:
                out.append(i)
                continue
            prev = out[-1] if out else keep[k - 1]
            nxt = keep[(k + 1) % m]
            if _on_segment(points[prev], points[i], points[nxt], tol):
                removed = True
                continue
            out.append(i)
        keep = out
        if not removed:
            break
    return keep


def _on_segment(a, p, b, tol):
    abx, aby = float(b[0] - a[0]), float(b[1] - a[1])
    length2 = abx * abx + aby * aby
    if length2 < 1e-30:
        return False
    t = (float(p[0] - a[0]) * abx + float(p[1] - a[1]) * aby) / length2
    if t <= 0.0 or t >= 1.0:
        return False
    dx, dy = float(p[0]) - (float(a[0]) + t * abx), float(p[1]) - (float(a[1]) + t * aby)
    return math.sqrt(dx * dx + dy * dy) <= tol


def _corners(points, hard, closed):
    """A point is a corner if the path actually turns there, not just because it was typed."""
    n = len(points)
    sharp = np.zeros(n, bool)
    for i in range(n):
        if not hard[i]:
            continue
        prev = points[i - 1] if (i > 0 or closed) else None
        nxt = points[(i + 1) % n] if (i < n - 1 or closed) else None
        if prev is None or nxt is None:
            sharp[i] = True                      # an open end is always an edge
            continue
        ax, ay = float(points[i][0] - prev[0]), float(points[i][1] - prev[1])
        bx, by = float(nxt[0] - points[i][0]), float(nxt[1] - points[i][1])
        na, nb = math.sqrt(ax * ax + ay * ay), math.sqrt(bx * bx + by * by)
        if na < 1e-12 or nb < 1e-12:
            continue
        cosine = (ax / na) * (bx / nb) + (ay / na) * (by / nb)
        angle = math.acos(min(1.0, max(-1.0, cosine)))
        sharp[i] = angle > CORNER_ANGLE
    return sharp


class Path:
    """A 3D path to sweep a profile along: straight runs, maths curves, helices."""

    def __init__(self):
        self.points = []
        self.chosen = None

    def move(self, x, y, z):
        if self.points:
            raise ExprError("'move' can only start a path")
        self.points.append((float(x), float(y), float(z)))
        return self

    def line(self, x, y, z, steps=1):
        if not self.points:
            raise ExprError("a path needs a starting point: put a 'move' first")
        x0, y0, z0 = self.points[-1]
        steps = max(1, int(steps))
        for k in range(1, steps + 1):
            f = k / steps
            self.points.append((x0 + (x - x0) * f, y0 + (y - y0) * f, z0 + (z - z0) * f))
        return self

    def curve(self, x_expr, y_expr, z_expr, steps=32, scope=None, t=None, tolerance=None):
        if t is None:
            if steps is None:
                t = adaptive_t(lambda tt: _eval_columns((x_expr, y_expr, z_expr), scope, tt),
                               tolerance or 0.0)
            else:
                t = np.linspace(0.0, 1.0, max(1, int(steps)) + 1)
        t = np.asarray(t, float)
        self.chosen = t
        pts = _eval_columns((x_expr, y_expr, z_expr), scope, t)
        if not np.isfinite(pts).all():
            raise ExprError("the path produced values that are not finite — check the maths")
        start = 1 if self.points else 0
        for k in range(start, len(t)):
            self.points.append(tuple(float(v) for v in pts[k]))
        return self

    def spline(self, points, steps=None, t=None, tolerance=None):
        """A smooth 3D curve from where we are (if anywhere) through `points`."""
        ctrl = ([self.points[-1]] if self.points else []) + [tuple(float(c) for c in p) for p in points]
        if len(ctrl) < 2:
            raise ExprError("a spline needs at least two points to pass through")
        if t is None:
            if steps is None:
                t = adaptive_t(lambda tt: spline_at(ctrl, tt), tolerance or 0.0)
            else:
                t = np.linspace(0.0, 1.0, max(1, int(steps)) + 1)
        t = np.asarray(t, float)
        self.chosen = t
        pts = spline_at(ctrl, t)
        first = 1 if self.points else 0
        for k in range(first, len(t)):
            self.points.append(tuple(float(v) for v in pts[k]))
        return self

    def helix(self, radius, pitch, turns, steps=None, start=0.0):
        """A spiral: `pitch` is the rise per turn. The backbone of a screw thread."""
        turns = float(turns)
        if abs(turns) < 1e-9:
            raise ExprError("a helix needs at least a fraction of a turn")
        steps = int(steps) if steps else max(8, int(abs(turns) * 32))
        t = np.linspace(0.0, turns, steps + 1)
        angle = math.tau * t + math.radians(float(start))
        pts = np.stack([radius * np.cos(angle), radius * np.sin(angle), pitch * t], axis=-1)
        first = 1 if self.points else 0
        for k in range(first, len(t)):
            self.points.append(tuple(float(v) for v in pts[k]))
        return self

    def finish(self):
        if len(self.points) < 2:
            raise ExprError("a path needs at least two points")
        pts = [self.points[0]]
        for p in self.points[1:]:
            if math.dist(p, pts[-1]) > 1e-9:
                pts.append(p)
        if len(pts) < 2:
            raise ExprError("a path needs at least two points that aren't in the same place")
        if len(pts) > MAX_POINTS:
            raise ExprError(f"that path has {len(pts):,} points; keep it under {MAX_POINTS:,}")
        return np.array(pts, dtype=np.float64)


# ---- the mesh ----------------------------------------------------------------------------

def _uv_ok(uvs, count):
    return count == 0 or (uvs is not None and len(uvs) == count)


class Solid:
    """A mesh: vertices, quads, triangles, n-gons (flat ends), their UVs, the sharp edges,
    and named edge sets (`tags`) a bevel can pick by name."""

    __slots__ = ("verts", "faces", "tris", "ngons", "uvs", "tri_uvs", "ngon_uvs", "sharp", "tags")

    def __init__(self, verts, faces, uvs=None, sharp=None, tris=None, ngons=None,
                 tri_uvs=None, ngon_uvs=None, tags=None):
        self.verts = np.asarray(verts, np.float32).reshape(-1, 3)
        self.faces = np.asarray(faces, np.int32).reshape(-1, 4)
        self.tris = np.zeros((0, 3), np.int32) if tris is None else np.asarray(tris, np.int32).reshape(-1, 3)
        self.ngons = [np.asarray(g, np.int32) for g in (ngons or [])]
        self.uvs = None if uvs is None else np.asarray(uvs, np.float32)
        self.tri_uvs = None if tri_uvs is None else np.asarray(tri_uvs, np.float32).reshape(-1, 3, 2)
        self.ngon_uvs = None if ngon_uvs is None else [np.asarray(u, np.float32) for u in ngon_uvs]
        self.sharp = sharp if sharp is not None else set()   # {(a, b)} vertex-index pairs
        self.tags = tags if tags is not None else {}          # {name: {(a, b)}}

    def __repr__(self):
        extra = f", {len(self.ngons)} n-gons" if self.ngons else ""
        return f"Solid({len(self.verts)} verts, {len(self.faces)} quads, {len(self.tris)} tris{extra})"

    @property
    def empty(self):
        return len(self.faces) == 0 and len(self.tris) == 0 and not self.ngons

    def polygons(self):
        """Every face as a tuple of vertex indices — quads, then triangles, then n-gons."""
        return [tuple(int(v) for v in f) for f in self.faces] + \
               [tuple(int(v) for v in t) for t in self.tris] + \
               [tuple(int(v) for v in g) for g in self.ngons]

    def has_uvs(self):
        if self.empty:
            return False
        return (_uv_ok(self.uvs, len(self.faces)) and _uv_ok(self.tri_uvs, len(self.tris))
                and (not self.ngons or (self.ngon_uvs is not None and len(self.ngon_uvs) == len(self.ngons))))

    def loop_uvs(self):
        """UVs for every face corner, in `polygons()` order; None if some face has none."""
        if not self.has_uvs():
            return None
        parts = []
        if len(self.faces):
            parts.append(self.uvs.reshape(-1, 2))
        if len(self.tris):
            parts.append(self.tri_uvs.reshape(-1, 2))
        parts += [u.reshape(-1, 2) for u in (self.ngon_uvs or [])]
        return np.vstack(parts).astype(np.float32)

    def copy(self, verts=None):
        return Solid(self.verts if verts is None else verts, self.faces, self.uvs, set(self.sharp),
                     self.tris, list(self.ngons), self.tri_uvs,
                     None if self.ngon_uvs is None else list(self.ngon_uvs),
                     {k: set(v) for k, v in self.tags.items()})


def _sign(v):
    return 1.0 if v > 0 else (-1.0 if v < 0 else 0.0)


def triangulate(verts, poly):
    """Triangles for one face, by ear clipping in the face's own plane, so a concave end
    (an L, a letter) is filled correctly; quads and triangles are fanned. The same steps,
    in the same order, as CodeShapes.triangulate, so both feed a boolean the same mesh."""
    poly = [int(v) for v in poly]
    n = len(poly)
    if n == 3:
        return [poly[:]]
    if n == 4:
        return [[poly[0], poly[1], poly[2]], [poly[0], poly[2], poly[3]]]
    V = np.asarray(verts, np.float64)
    nx = ny = nz = 0.0
    for k in range(n):
        a, b = V[poly[k]], V[poly[(k + 1) % n]]
        nx += (a[1] - b[1]) * (a[2] + b[2])
        ny += (a[2] - b[2]) * (a[0] + b[0])
        nz += (a[0] - b[0]) * (a[1] + b[1])
    ax, ay, az = abs(nx), abs(ny), abs(nz)
    if az >= ax and az >= ay:
        u, w, sgn = 0, 1, _sign(nz)
    elif ax >= ay:
        u, w, sgn = 1, 2, _sign(nx)
    else:
        u, w, sgn = 2, 0, _sign(ny)
    s = sgn or 1.0

    def P(i):
        return (float(V[i][u]), float(V[i][w]))

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    idx, out, guard = poly[:], [], 0
    while len(idx) > 3 and guard < 4 * n * n:
        guard += 1
        clipped = False
        for k in range(len(idx)):
            i0, i1, i2 = idx[(k - 1) % len(idx)], idx[k], idx[(k + 1) % len(idx)]
            a, b, c = P(i0), P(i1), P(i2)
            if cross(a, b, c) * s <= 0:
                continue
            inside = False
            for j in idx:
                if j in (i0, i1, i2):
                    continue
                p = P(j)
                if cross(a, b, p) * s >= 0 and cross(b, c, p) * s >= 0 and cross(c, a, p) * s >= 0:
                    inside = True
                    break
            if inside:
                continue
            out.append([i0, i1, i2])
            idx.pop(k)
            clipped = True
            break
        if not clipped:
            break
    for k in range(1, len(idx) - 1):
        out.append([idx[0], idx[k], idx[k + 1]])
    return out


def _check_size(rings, per_ring):
    if rings * per_ring > MAX_FACES:
        raise ExprError(f"that would make about {rings * per_ring:,} faces; "
                        f"lower the segments or steps (limit {MAX_FACES:,})")


def _pair(a, b):
    return (a, b) if a < b else (b, a)


def _planar_uv(pts2d):
    """UVs for a flat end: the profile itself, fitted into 0..1 without stretching."""
    pts = np.asarray(pts2d, float)
    lo = pts.min(axis=0)
    span = float((pts.max(axis=0) - lo).max()) or 1.0
    return ((pts - lo) / span).astype(np.float32)


def _add_polygon(solid, ring, uv=None):
    """Add one face, filed by size: a triangle, a quad, or an n-gon."""
    ring = np.asarray(ring, np.int32)
    k = len(ring)
    if k < 3:
        return
    uv = None if uv is None else np.asarray(uv, np.float32).reshape(k, 2)
    if k == 3:
        had = len(solid.tris)
        solid.tris = np.vstack([solid.tris, ring[None, :]])
        if uv is not None and _uv_ok(solid.tri_uvs, had):
            solid.tri_uvs = uv[None] if solid.tri_uvs is None or not had else np.vstack([solid.tri_uvs, uv[None]])
        else:
            solid.tri_uvs = None
    elif k == 4:
        had = len(solid.faces)
        solid.faces = np.vstack([solid.faces, ring[None, :]])
        if uv is not None and _uv_ok(solid.uvs, had):
            solid.uvs = uv[None] if solid.uvs is None or not had else np.vstack([solid.uvs, uv[None]])
        else:
            solid.uvs = None
    else:
        had = len(solid.ngons)
        solid.ngons.append(ring)
        if uv is not None and (had == 0 or solid.ngon_uvs is not None):
            solid.ngon_uvs = (solid.ngon_uvs or []) + [uv]
        else:
            solid.ngon_uvs = None


def _add_cap(solid, ring, pts2d, reverse, sharp=True):
    """Close an end with one flat face whose boundary is tagged `cap` (and stays sharp,
    unless the end was rounded into it)."""
    ring = np.asarray(ring, np.int32)
    if len(ring) < 3:
        return
    uv = _planar_uv(pts2d)
    if reverse:
        ring, uv = ring[::-1], uv[::-1]
    _add_polygon(solid, ring, uv)
    cap = solid.tags.setdefault("cap", set())
    for i in range(len(ring)):
        e = _pair(int(ring[i]), int(ring[(i + 1) % len(ring)]))
        if sharp:
            solid.sharp.add(e)
        cap.add(e)


def revolve(profile, segments=48, degrees=360.0, axis="z", cap=True):
    """Spin a profile around an axis. x becomes the radius, y goes along the axis."""
    points, sharp, names, _dropped = profile.finish_full()
    segments = max(3, int(segments))
    degrees = float(degrees)
    if abs(degrees) < 1e-6:
        raise ExprError("revolve needs an angle to sweep through")
    full = abs(degrees) >= 359.999
    if (points[:, 0] < -1e-9).any():
        raise ExprError("a revolved profile can't have negative x: x is the distance from the axis")
    rings = segments if full else segments + 1
    _check_size(rings, len(points))

    angles = np.radians(np.linspace(0.0, degrees, rings, endpoint=not full))
    radius = points[:, 0][None, :]
    height = points[:, 1][None, :]
    ca, sa = np.cos(angles)[:, None], np.sin(angles)[:, None]
    x, y, z = radius * ca, radius * sa, np.broadcast_to(height, (rings, len(points)))
    verts = _orient(np.stack([x, y, z], axis=-1).reshape(-1, 3), axis)

    # distance along the profile, for a v coordinate that doesn't stretch
    v = _across(points, profile.closed)
    u = np.abs(angles) / (math.radians(abs(degrees)) or 1.0)

    faces, uvs, sharp_edges, tags = _stitch(rings, len(points), u, v,
                                            close_rings=full, close_profile=profile.closed,
                                            sharp_along=sharp, names=names)
    count = len(points)
    # A flat ring (a profile run square to the axis: the top of a flange, a washer face)
    # gets UVs laid flat, as seen down the axis, instead of wrapped around: a wrapped map
    # pinches to a point there and breaks at every spoke.
    prof_pairs = count if profile.closed else count - 1
    size = float(np.ptp(points, axis=0).max()) or 1.0
    flat = [j for j in range(prof_pairs)
            if abs(points[(j + 1) % count, 1] - points[j, 1]) <= 1e-9 * size]
    if flat:
        reach = float(points[:, 0].max()) or 1.0
        local = np.stack([radius * ca, radius * sa], axis=-1).reshape(-1, 2)   # before _orient
        planar = (local / (2.0 * reach) + 0.5).astype(np.float32)
        ring_pairs = rings if full else rings - 1
        for j in flat:
            rows = np.arange(ring_pairs) * prof_pairs + j
            uvs[rows] = planar[faces[rows]]
    solid = Solid(verts, faces, uvs, sharp_edges, tags=tags)
    if cap and not profile.closed and not full:
        # The flat ends of a part turn are the profile itself (closed along the axis).
        # Added before the axis is welded so their corners are welded with everything else.
        _add_cap(solid, np.arange(count), points, reverse=False)
        _add_cap(solid, np.arange(count) + (rings - 1) * count, points, reverse=True)
    on_axis = points[:, 0] < AXIS_EPS
    if on_axis.any():
        # Points sitting on the axis trace no circle: every ring would put a separate
        # vertex in the same place, which leaves the mesh non-manifold and unusable as a
        # boolean cutter. Share one vertex there, and let those quads become triangles.
        remap = np.arange(len(solid.verts))
        for j in np.nonzero(on_axis)[0]:
            remap[np.arange(1, rings) * count + j] = j
        solid = _weld(solid, remap)
    return orient_outward(solid)


AXIS_EPS = 1e-9


def _weld(solid, remap):
    """Merge vertices by `remap` (old index -> new index), collapsing faces that lose a
    corner (a quad becomes a triangle), carrying UVs, sharp edges and tags along, and
    dropping vertices nothing uses any more."""
    remap = np.asarray(remap, np.int64)
    have_uv = solid.has_uvs()
    quads, quad_uv, tris, tri_uv, ngons, ngon_uv = [], [], [], [], [], []

    def route(idx, uv):
        k = len(idx)
        if k == 3:
            tris.append(idx)
            tri_uv.append(uv)
        elif k == 4:
            quads.append(idx)
            quad_uv.append(uv)
        elif k > 4:
            ngons.append(np.asarray(idx, np.int32))
            ngon_uv.append(uv)

    def collapse(face, uv):
        idx = [int(remap[v]) for v in face]
        keep = [i for i in range(len(idx)) if idx[i] != idx[i - 1]]
        out = [idx[i] for i in keep]
        if len(set(out)) < 3:
            return
        route(out, None if uv is None else uv[keep])

    # quads and triangles that don't touch a merged vertex just get renumbered
    for arr, uvarr, size in ((solid.faces, solid.uvs, 4), (solid.tris, solid.tri_uvs, 3)):
        if not len(arr):
            continue
        mapped = remap[arr]
        bad = (mapped == np.roll(mapped, 1, axis=1)).any(axis=1)
        for i in np.nonzero(~bad)[0]:
            route(list(mapped[i]), uvarr[i] if have_uv else None)
        for i in np.nonzero(bad)[0]:
            collapse(arr[i], uvarr[i] if have_uv else None)
    for i, g in enumerate(solid.ngons):
        collapse(g, solid.ngon_uvs[i] if have_uv else None)

    def edges(pairs):
        out = set()
        for a, b in pairs:
            a, b = int(remap[a]), int(remap[b])
            if a != b:
                out.add(_pair(a, b))
        return out

    used_parts = [np.asarray(quads, np.int64).ravel(), np.asarray(tris, np.int64).ravel()] + \
                 [g.astype(np.int64) for g in ngons]
    used = np.unique(np.concatenate(used_parts)) if any(len(u) for u in used_parts) else np.zeros(0, np.int64)
    compact = np.full(len(solid.verts), -1, np.int64)
    compact[used] = np.arange(len(used))

    def cedges(pairs):
        return {_pair(int(compact[a]), int(compact[b])) for a, b in pairs
                if compact[a] >= 0 and compact[b] >= 0}

    return Solid(solid.verts[used],
                 compact[np.asarray(quads, np.int64)].reshape(-1, 4) if quads else np.zeros((0, 4)),
                 np.array(quad_uv, np.float32) if have_uv and quads else None,
                 cedges(edges(solid.sharp)),
                 compact[np.asarray(tris, np.int64)].reshape(-1, 3) if tris else None,
                 [compact[g] for g in ngons],
                 np.array(tri_uv, np.float32) if have_uv and tris else None,
                 [np.asarray(u, np.float32) for u in ngon_uv] if have_uv and ngons else None,
                 {k: cedges(edges(v)) for k, v in solid.tags.items()})


def inset(points, distance):
    """A closed outline moved inward by `distance` (outward if negative), corner by corner
    along the bisector, so straight runs stay parallel to themselves."""
    pts = np.asarray(points, np.float64)
    n = len(pts)
    area = 0.0
    for i in range(n):
        j = (i + 1) % n
        area += float(pts[i][0]) * float(pts[j][1]) - float(pts[j][0]) * float(pts[i][1])
    turn = 1.0 if area > 0 else -1.0            # inward is to the left of a CCW outline
    out = np.zeros_like(pts)
    for i in range(n):
        a, b, c = pts[i - 1], pts[i], pts[(i + 1) % n]
        e1x, e1y = float(b[0] - a[0]), float(b[1] - a[1])
        e2x, e2y = float(c[0] - b[0]), float(c[1] - b[1])
        l1, l2 = math.sqrt(e1x * e1x + e1y * e1y), math.sqrt(e2x * e2x + e2y * e2y)
        n1x, n1y = -e1y / l1 * turn, e1x / l1 * turn
        n2x, n2y = -e2y / l2 * turn, e2x / l2 * turn
        k = 1.0 + n1x * n2x + n1y * n2y
        if k < 1e-6:
            raise ExprError("the outline turns back on itself, so it can't be rounded")
        out[i] = (float(b[0]) + (n1x + n2x) / k * distance, float(b[1]) + (n1y + n2y) / k * distance)
    return out


def _rounded_rings(points, depth, radius, steps, middle):
    """(z, outline) for an extrusion whose two end outlines are rounded over by `radius`."""
    length = abs(depth)
    sign = 1.0 if depth >= 0 else -1.0
    if radius * 2 > length * (1 + 1e-9):
        raise ExprError(f"round {radius:g} is more than half the depth ({length:g})")
    deepest = inset(points, radius)
    for i in range(len(points)):
        j = (i + 1) % len(points)
        ox, oy = points[j][0] - points[i][0], points[j][1] - points[i][1]
        nx, ny = deepest[j][0] - deepest[i][0], deepest[j][1] - deepest[i][1]
        if ox * nx + oy * ny <= 1e-12 * (ox * ox + oy * oy):
            raise ExprError(f"round {radius:g} is too big for this outline: a side would shrink to "
                            "nothing (make the round smaller or the outline bigger)")
    levels = []
    for k in range(steps + 1):                      # up the bottom rounding
        a = (math.pi / 2) * k / steps
        levels.append((radius * (1 - math.cos(a)), radius * (1 - math.sin(a))))
    flat = length - 2 * radius
    if flat > 1e-12 * length:
        for k in range(1, middle):
            levels.append((radius + flat * k / middle, 0.0))
    for k in range(steps, -1, -1):                  # and over the top
        a = (math.pi / 2) * k / steps
        z = length - radius * (1 - math.cos(a))
        if levels and abs(z - levels[-1][0]) <= 1e-12 * length:
            continue
        levels.append((z, radius * (1 - math.sin(a))))
    return [(z * sign, inset(points, d) if d > 0 else np.asarray(points, np.float64)) for z, d in levels]


def extrude(profile, depth=1.0, steps=1, axis="z", cap=True, taper=1.0, round=0.0, round_steps=4):
    """Push a profile along an axis. A closed profile gets a flat face at each end; with
    `round` the two end outlines are rounded over (a quarter circle) into those faces."""
    points, sharp, names, _dropped = profile.finish_full()
    depth = float(depth)
    steps = max(1, int(steps))
    if float(round) > 0:
        if abs(float(taper) - 1.0) > 1e-12:
            raise ExprError("an extrude can taper or round its ends, not both")
        if not profile.closed:
            raise ExprError("rounding the ends needs a closed profile (end it with `close`)")
        rings = _rounded_rings(points, depth, float(round), max(1, int(round_steps)), steps)
        count = len(points)
        _check_size(len(rings), count)
        verts = _orient(np.concatenate([np.column_stack([r[:, 0], r[:, 1], np.full(count, z)])
                                        for z, r in rings]), axis)
        t = np.array([z for z, _r in rings]) / (depth or 1.0)
        v = _across(points, True)
        faces, uvs, sharp_edges, tags = _stitch(len(rings), count, t, v, close_rings=False,
                                                close_profile=True, sharp_along=sharp, names=names)
        solid = Solid(verts, faces, uvs, sharp_edges, tags=tags)
        if cap:
            _add_cap(solid, np.arange(count), rings[0][1], reverse=False, sharp=False)
            _add_cap(solid, np.arange(count) + (len(rings) - 1) * count, rings[-1][1], reverse=True, sharp=False)
        return orient_outward(solid)
    rings = steps + 1
    _check_size(rings, len(points))

    t = np.linspace(0.0, 1.0, rings)
    scale = 1.0 + (float(taper) - 1.0) * t
    xy = points[None, :, :] * scale[:, None, None]
    z = (t * depth)[:, None]
    verts = _orient(np.stack([xy[..., 0], xy[..., 1],
                              np.broadcast_to(z, xy.shape[:2])], axis=-1).reshape(-1, 3), axis)

    v = _across(points, profile.closed)
    faces, uvs, sharp_edges, tags = _stitch(rings, len(points), t, v,
                                            close_rings=False, close_profile=profile.closed,
                                            sharp_along=sharp, names=names)
    solid = Solid(verts, faces, uvs, sharp_edges, tags=tags)
    if cap and profile.closed:
        _add_end_caps(solid, rings, len(points), points)
    if abs(float(taper)) < 1e-12:
        # tapered to nothing: the last ring is one point (a pyramid or cone tip), so weld
        # it rather than leave a face with every corner in the same place
        count = len(points)
        last = (rings - 1) * count
        remap = np.arange(len(solid.verts))
        remap[last:last + count] = last
        solid = _weld(solid, remap)
    return orient_outward(solid)


# ---- surfaces: a def of (u, v) ------------------------------------------------------------

def surface_points(columns_at, n_u, n_v, closed_u, closed_v):
    """The grid of points: rows along v, columns around u, the closing column / row left
    out where the surface joins itself. `columns_at(u, v)` -> (n, 3) for flat arrays."""
    us = np.arange(n_u + (0 if closed_u else 1)) / n_u
    vs = np.arange(n_v + (0 if closed_v else 1)) / n_v
    uu, vv = np.meshgrid(us, vs)
    pts = columns_at(uu.ravel(), vv.ravel())
    if not np.isfinite(pts).all():
        raise ExprError("the surface produced values that are not finite — check the maths")
    return pts.reshape(len(vs), len(us), 3), us, vs


def surface_shape(columns_at, tolerance, around=None, along=None):
    """What a surface needs decided once (at the sliders' defaults): how many columns and rows
    for `tolerance`, and whether it closes around u or along v."""
    probe = np.linspace(0.0, 1.0, 9)
    dense = np.linspace(0.0, 1.0, DENSE // 4 + 1)     # 9 lines each way: enough to size the grid
    lines_u = [columns_at(dense, np.full_like(dense, v)) for v in probe]
    lines_v = [columns_at(np.full_like(dense, u), dense) for u in probe]
    pts = np.concatenate(lines_u + lines_v)
    if not np.isfinite(pts).all():
        raise ExprError("the surface produced values that are not finite — check the maths")
    size = float(np.ptp(pts, axis=0).max()) or 1.0
    near = 1e-6 * size
    closed_u = all(np.linalg.norm(line[0] - line[-1]) <= near for line in lines_u)
    closed_v = all(np.linalg.norm(line[0] - line[-1]) <= near for line in lines_v)

    def count(lines, closed, given, least):
        if given is not None:
            return max(least, int(given))
        if not tolerance:
            return max(least, 24 if closed else 12)
        return min(4096, max(least, max(uniform_steps(line, tolerance) for line in lines)))
    n_u = count(lines_u, closed_u, around, 3 if closed_u else 1)
    n_v = count(lines_v, closed_v, along, 3 if closed_v else 1)
    return {"around": n_u, "along": n_v, "closed_u": closed_u, "closed_v": closed_v}


def uniform_steps(line, tolerance):
    """How many equal steps of the parameter keep a polyline through them within `tolerance`
    of `line` (densely sampled at equal steps): a chord of length L across a bend of
    curvature k strays L^2 k / 8, so the worst bend sets the count."""
    pts = np.asarray(line, float)
    e = pts[1:] - pts[:-1]
    length = np.sqrt((e * e).sum(axis=1))
    a, b = e[:-1], e[1:]
    la, lb = length[:-1], length[1:]
    ok = (la > 1e-15) & (lb > 1e-15)
    if not ok.any():
        return 0
    cos = (a[ok] * b[ok]).sum(axis=1) / (la[ok] * lb[ok])
    turn = np.arccos(np.clip(cos, -1.0, 1.0))
    worst = float(np.max(np.sqrt(0.5 * (la[ok] + lb[ok]) * turn / (8.0 * tolerance))))
    return int(math.ceil(len(e) * worst - 1e-9))


def surface(points, us, vs, closed_u, closed_v, cap=True):
    """Quads over the grid (UVs are u and v), joined where it closes, an end that shrinks to a
    point (now) welded to one vertex, and the other ends of a closed loop capped with one face."""
    rows, cols = points.shape[:2]
    near = 1e-6 * (float(np.ptp(points.reshape(-1, 3), axis=0).max()) or 1.0)
    poles = [not closed_v and float(np.ptp(points[row], axis=0).max()) <= near for row in (0, rows - 1)]
    verts = points.reshape(-1, 3)
    faces, uvs, sharp, tags = _stitch(rows, cols, np.asarray(vs, float), np.asarray(us, float),
                                      close_rings=closed_v, close_profile=closed_u,
                                      sharp_along=np.zeros(cols, bool))
    solid = Solid(verts, faces, uvs, sharp, tags=tags)
    if cap and closed_u and not closed_v:
        for end, row, reverse in ((0, 0, False), (1, rows - 1, True)):
            if poles[end]:
                continue
            ring = np.arange(cols) + row * cols
            _add_cap(solid, ring, _flat2d(points[row]), reverse=reverse)
    if not closed_v and any(poles):
        remap = np.arange(len(solid.verts))
        for end, row in ((0, 0), (1, rows - 1)):
            if poles[end]:
                remap[row * cols:(row + 1) * cols] = row * cols
        solid = _weld(solid, remap)
    if not is_closed(solid):
        # an open skin can't be turned outward: wind it so its faces look along u x v
        # (a sheet with x = u, y = v faces up), which is also Mesh Grid's way in nodes
        return _flipped(solid)
    return orient_outward(solid)


def _flat2d(loop):
    """A 3D loop laid flat on the plane it best fits, for a cap's UVs."""
    pts = np.asarray(loop, float)
    centred = pts - pts.mean(axis=0)
    _u, _s, vt = np.linalg.svd(centred, full_matrices=False)
    return centred @ vt[:2].T


# ---- displacement: vertex normals, simple subdivision ---------------------------------------

def vertex_normals(solid):
    """Vertex normals as Blender works them out: each face's normal (its vector area,
    normalised) added to its corners weighted by the corner's angle, then normalised. A
    vertex with no usable faces points away from the origin."""
    v = np.asarray(solid.verts, np.float64)
    acc = np.zeros_like(v)
    for poly in (solid.faces, solid.tris) + tuple(g[None, :] for g in solid.ngons):
        if not len(poly):
            continue
        poly = np.asarray(poly, np.int64)
        pts = v[poly]                                         # (f, n, 3)
        nxt = np.roll(pts, -1, axis=1)
        area = np.cross(pts, nxt).sum(axis=1)                 # Newell: twice the vector area
        length = np.linalg.norm(area, axis=1, keepdims=True)
        normal = np.divide(area, length, out=np.zeros_like(area), where=length > 0)
        to_prev = np.roll(pts, 1, axis=1) - pts
        to_next = nxt - pts
        lp = np.linalg.norm(to_prev, axis=2, keepdims=True)
        ln = np.linalg.norm(to_next, axis=2, keepdims=True)
        to_prev = np.divide(to_prev, lp, out=np.zeros_like(to_prev), where=lp > 0)
        to_next = np.divide(to_next, ln, out=np.zeros_like(to_next), where=ln > 0)
        angle = np.arccos(np.clip((to_prev * to_next).sum(axis=2), -1.0, 1.0))   # (f, n)
        np.add.at(acc, poly.ravel(), (normal[:, None, :] * angle[:, :, None]).reshape(-1, 3))
    length = np.linalg.norm(acc, axis=1, keepdims=True)
    fallback = v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-30)
    return np.where(length > 1e-30, acc / np.maximum(length, 1e-30), fallback)


def subdivide(solid, levels=1):
    """Simple subdivision, as Blender's Subdivide Mesh node does it: a point in the middle of
    every edge and every face (the average of its corners), each n-sided face becoming n
    quads. The shape doesn't change; UVs, sharp edges and named edges carry over."""
    for _ in range(int(levels)):
        solid = _subdivide_once(solid)
    return solid


def _subdivide_once(solid):
    v = np.asarray(solid.verts, np.float64)
    polys = solid.polygons()
    loop_uv = solid.loop_uvs()
    edge_mid = {}
    verts = list(v)

    def mid(a, b):
        key = (a, b) if a < b else (b, a)
        if key not in edge_mid:
            edge_mid[key] = len(verts)
            verts.append(0.5 * (v[a] + v[b]))
        return edge_mid[key]

    quads, uvs, corner = [], [], 0
    for poly in polys:
        n = len(poly)
        centre = len(verts)
        verts.append(v[list(poly)].mean(axis=0))
        mids = [mid(poly[i], poly[(i + 1) % n]) for i in range(n)]
        if loop_uv is not None:
            fuv = loop_uv[corner:corner + n].astype(np.float64)
            cuv = fuv.mean(axis=0)
        for i in range(n):
            quads.append((poly[i], mids[i], centre, mids[i - 1]))
            if loop_uv is not None:
                uvs.append((fuv[i], 0.5 * (fuv[i] + fuv[(i + 1) % n]), cuv, 0.5 * (fuv[i - 1] + fuv[i])))
        corner += n

    def split(edges):
        out = set()
        for a, b in edges:
            m = edge_mid.get((a, b) if a < b else (b, a))
            if m is None:
                continue
            out.add((min(a, m), max(a, m)))
            out.add((min(b, m), max(b, m)))
        return out
    return Solid(np.asarray(verts), quads, np.asarray(uvs) if loop_uv is not None else None,
                 split(solid.sharp), tags={k: split(e) for k, e in solid.tags.items()})


def triangles_of(solid):
    """(t, 3, 3) corner positions: quads split along their shorter diagonal (so a quad that
    isn't flat gives the same triangles wherever its loop starts; nodes use Triangulate's
    Shortest Diagonal), n-gons by ear clipping."""
    v = np.asarray(solid.verts, np.float64)
    tris = []
    for poly in solid.polygons():
        if len(poly) == 3:
            tris.append(poly)
        elif len(poly) == 4:
            a, b, c, d = poly
            if ((v[a] - v[c]) ** 2).sum() <= ((v[b] - v[d]) ** 2).sum():
                tris += [(a, b, c), (a, c, d)]
            else:
                tris += [(b, c, d), (b, d, a)]
        else:
            tris += [tuple(t) for t in triangulate(v, list(poly))]
    return v[np.asarray(tris, np.int64).reshape(-1, 3)]


def box_tree(low, high, leaf=8):
    """A tree of boxes over triangles (given each one's own box): every node is the box round
    its triangles, split in two at the middle one along its longest side until `leaf` or fewer
    are left. Returns (node low, node high, left child or -1, right child, first, count, order):
    a leaf's triangles are order[first:first + count]."""
    centre = 0.5 * (low + high)
    order = np.arange(len(low))
    node_low, node_high, left, right, first, count = [], [], [], [], [], []
    stack = [(0, len(low), -1, False)]
    while stack:
        start, end, parent, is_right = stack.pop()
        me = len(node_low)
        if parent >= 0:
            (right if is_right else left)[parent] = me
        idx = order[start:end]
        node_low.append(low[idx].min(axis=0))
        node_high.append(high[idx].max(axis=0))
        left.append(-1)
        right.append(-1)
        first.append(start)
        count.append(end - start)
        if end - start > leaf:
            c = centre[idx]
            axis = int(np.argmax(c.max(axis=0) - c.min(axis=0)))
            half = (end - start) // 2
            order[start:end] = idx[np.argpartition(c[:, axis], half)]
            stack.append((start + half, end, me, True))
            stack.append((start, start + half, me, False))
    return (np.array(node_low), np.array(node_high), np.array(left), np.array(right),
            np.array(first), np.array(count), order)


FEW_TRIANGLES = 32


def _distance_to_few(pts, tri):
    """distance_to for a part with few triangles, where a tree costs more than it saves:
    every point against every triangle, a ball round each one ruling most of them out."""
    centre = tri.mean(axis=1)
    radius = np.linalg.norm(tri - centre[:, None, :], axis=2).max(axis=1)
    out = np.empty(len(pts))
    step = max(1, 4_000_000 // max(1, len(tri)))
    for start in range(0, len(pts), step):
        p = pts[start:start + step]
        d = np.linalg.norm(p[:, None, :] - centre[None, :, :], axis=2)
        upper = (d + radius).min(axis=1)
        pi, ti = np.nonzero(d - radius <= upper[:, None] + 1e-12)
        exact = _point_triangle(p[pi], tri[ti])
        best = np.full(len(p), np.inf)
        np.minimum.at(best, pi, exact)
        out[start:start + step] = best
    return out


def _to_boxes(p, low, high):
    """How far each point is from its box (0 inside it)."""
    gap = np.maximum(np.maximum(low - p, p - high), 0.0)
    return np.sqrt((gap * gap).sum(axis=1))


def distance_to(points, solid):
    """How far each point is from the nearest face of `solid` (not signed). The triangles are
    kept in a tree of boxes (box_tree). Each point first walks down to the leaf whose box is
    nearest, which gives it a distance to beat; then all points walk the tree together, a
    point leaving any box that is farther than its best so far, and measuring exactly against
    the few triangles in the leaves it reaches."""
    tri = triangles_of(solid)
    if not len(tri):
        raise ExprError("distance: that part has no faces")
    return distance_to_triangles(points, tri)


def distance_to_triangles(points, tri):
    """distance_to for triangles given as (t, 3, 3) corner positions."""
    pts = np.asarray(points, np.float64).reshape(-1, 3)
    tri = np.asarray(tri, np.float64)
    if len(tri) <= FEW_TRIANGLES:
        return _distance_to_few(pts, tri)
    node_low, node_high, left, right, first, count, order = box_tree(tri.min(axis=1), tri.max(axis=1))
    slack = 1e-12 * float(np.abs(tri).max() + np.abs(pts).max() + 1e-30)
    out = np.empty(len(pts))
    for start in range(0, len(pts), 100_000):
        p = pts[start:start + 100_000]
        best = np.full(len(p), np.inf)

        def measure(who, node):                      # exact, against every triangle of each leaf
            n = count[node]
            r = np.repeat(who, n)
            within = np.arange(int(n.sum())) - np.repeat(np.cumsum(n) - n, n)
            t = order[np.repeat(first[node], n) + within]
            np.minimum.at(best, r, _point_triangle(p[r], tri[t]))
        # down to one leaf each, always into the nearer child
        node = np.zeros(len(p), np.int64)
        going = np.arange(len(p))
        while len(going):
            going = going[left[node[going]] >= 0]
            a, b = left[node[going]], right[node[going]]
            nearer = _to_boxes(p[going], node_low[a], node_high[a]) <= _to_boxes(p[going], node_low[b], node_high[b])
            node[going] = np.where(nearer, a, b)
        measure(np.arange(len(p)), node)
        # then the whole tree, leaving every box that can't beat that; the leaves a point
        # reaches are measured nearest box first, so each one tightens what the rest must beat
        seen = node
        who, node = np.arange(len(p)), np.zeros(len(p), np.int64)
        leaf_who, leaf_node, leaf_far = [], [], []
        while len(who):
            far = _to_boxes(p[who], node_low[node], node_high[node])
            keep = (far <= best[who] + slack) & (node != seen[who])
            who, node, far = who[keep], node[keep], far[keep]
            leaf = left[node] < 0
            leaf_who.append(who[leaf])
            leaf_node.append(node[leaf])
            leaf_far.append(far[leaf])
            who, node = who[~leaf], node[~leaf]
            who, node = np.concatenate([who, who]), np.concatenate([left[node], right[node]])
        who, node, far = np.concatenate(leaf_who), np.concatenate(leaf_node), np.concatenate(leaf_far)
        by = np.lexsort((far, who))
        who, node, far = who[by], node[by], far[by]
        turn = np.arange(len(who)) - np.searchsorted(who, who)      # 0 for a point's nearest leaf, 1 for the next…
        for k in range(int(turn.max()) + 1 if len(turn) else 0):
            now = (turn == k) & (far <= best[who] + slack)
            if now.any():
                measure(who[now], node[now])
        out[start:start + 100_000] = best
    return out


def _point_triangle(p, tri):
    """Distance from each point to its triangle (closest point by region, Ericson 5.1.5)."""
    a, b, c = tri[:, 0], tri[:, 1], tri[:, 2]
    ab, ac, ap = b - a, c - a, p - a
    d1, d2 = (ab * ap).sum(1), (ac * ap).sum(1)
    bp = p - b
    d3, d4 = (ab * bp).sum(1), (ac * bp).sum(1)
    cp = p - c
    d5, d6 = (ab * cp).sum(1), (ac * cp).sum(1)
    va, vb, vc = d3 * d6 - d5 * d4, d5 * d2 - d1 * d6, d1 * d4 - d3 * d2
    q = np.empty_like(p)
    done = np.zeros(len(p), bool)

    def put(mask, value):
        nonlocal done
        mask = mask & ~done
        q[mask] = value[mask] if value.ndim == 2 else value
        done = done | mask

    with np.errstate(divide="ignore", invalid="ignore"):
        put((d1 <= 0) & (d2 <= 0), a)
        put((d3 >= 0) & (d4 <= d3), b)
        t = d1 / (d1 - d3)
        put((vc <= 0) & (d1 >= 0) & (d3 <= 0), a + ab * t[:, None])
        put((d6 >= 0) & (d5 <= d6), c)
        t = d2 / (d2 - d6)
        put((vb <= 0) & (d2 >= 0) & (d6 <= 0), a + ac * t[:, None])
        t = (d4 - d3) / ((d4 - d3) + (d5 - d6))
        put((va <= 0) & ((d4 - d3) >= 0) & ((d5 - d6) >= 0), b + (c - b) * t[:, None])
        denom = va + vb + vc
        v_, w_ = vb / denom, vc / denom
        inside = a + ab * v_[:, None] + ac * w_[:, None]
        put(np.isfinite(inside).all(axis=1), inside)
        put(np.ones(len(p), bool), a)                    # a degenerate triangle: its first corner
    return np.linalg.norm(p - q, axis=1)


def inside(points, solid):
    """Which points are inside a closed `solid`: the winding number of its faces round each
    point (the solid angles they cover, added up; Van Oosterom and Strackee's formula). It is
    1 inside and 0 outside whatever the faces look like, so thin walls and sharp corners can't
    fool it the way counting ray crossings can. Points outside the part's box skip the sum."""
    pts = np.asarray(points, np.float64).reshape(-1, 3)
    tri = triangles_of(solid)
    out = np.zeros(len(pts), bool)
    if not len(tri):
        return out
    lo, hi = tri.reshape(-1, 3).min(axis=0), tri.reshape(-1, 3).max(axis=0)
    near = np.nonzero(((pts >= lo) & (pts <= hi)).all(axis=1))[0]
    step = max(1, 1_000_000 // max(1, len(tri)))
    for start in range(0, len(near), step):
        idx = near[start:start + step]
        a = tri[None, :, 0, :] - pts[idx, None, :]
        b = tri[None, :, 1, :] - pts[idx, None, :]
        c = tri[None, :, 2, :] - pts[idx, None, :]
        la, lb, lc = np.linalg.norm(a, axis=2), np.linalg.norm(b, axis=2), np.linalg.norm(c, axis=2)
        triple = (a * np.cross(b, c)).sum(axis=2)
        under = la * lb * lc + (a * b).sum(axis=2) * lc + (b * c).sum(axis=2) * la + (c * a).sum(axis=2) * lb
        turns = np.arctan2(triple, under).sum(axis=1) / (2.0 * math.pi)
        out[idx] = np.abs(turns) > 0.5
    return out


def signed_distance_to(points, solid):
    """distance_to with a sign: negative inside `solid`, which has to be closed."""
    d = distance_to(points, solid)
    return np.where(inside(points, solid) & (d > 0), -d, d)


def mesh_edges(solid):
    """Every edge once, as an (e, 2) array of vertex pairs, smaller index first."""
    pairs = []
    for poly in solid.polygons():
        n = len(poly)
        pairs += [(poly[i], poly[(i + 1) % n]) for i in range(n)]
    if not pairs:
        return np.zeros((0, 2), np.int64)
    e = np.sort(np.asarray(pairs, np.int64), axis=1)
    return np.unique(e, axis=0)


KEEP_STEP = 0.5


def relax(solid, rounds, weights=1.0, keep_size=False):
    """Even the mesh out, as Blender's Blur Attribute node does to positions: each round,
    every vertex moves to (itself + w x the sum of its neighbours) / (1 + w x how many), all at
    once; w (one per vertex, 0 holds it still) is worked out before the first round. It
    shrinks a shape as it smooths it.

    keep_size: each round is two steps instead: half-way to where that move would put the
    vertex, then the same half step back out from where it would put it next (Taubin's
    two-step smoothing with equal steps). What one step shrinks the other restores, so only
    what differs between them goes: bumps a few faces across. The shape as a whole stays
    put, and nothing is ever made larger."""
    v = np.asarray(solid.verts, np.float64)
    w = np.maximum(np.broadcast_to(np.asarray(weights, np.float64), (len(v),)), 0.0)
    if not np.isfinite(w).all():
        raise ExprError("relax: the strength is not finite — check the maths")
    e = mesh_edges(solid)
    deg = np.bincount(e.ravel(), minlength=len(v)).astype(np.float64)
    def evened(v):
        total = np.zeros_like(v)
        np.add.at(total, e[:, 0], v[e[:, 1]])
        np.add.at(total, e[:, 1], v[e[:, 0]])
        return (v + w[:, None] * total) / (1.0 + w * deg)[:, None]
    for _ in range(int(rounds)):
        if keep_size:
            v = v + KEEP_STEP * (evened(v) - v)
            v = v - KEEP_STEP * (evened(v) - v)
        else:
            v = evened(v)
    return solid.copy(verts=v)


def tops(points, solid):
    """For each point, the height of the highest face of `solid` straight below or above it
    (what a ray coming down from above `solid` would hit first), or -inf where nothing is
    under it. Quads split along their shorter diagonal, as distance_to does."""
    pts = np.asarray(points, np.float64).reshape(-1, 3)
    tri = triangles_of(solid)
    out = np.full(len(pts), -np.inf)
    if not len(tri):
        return out
    lo, hi = tri[:, :, :2].min(axis=1), tri[:, :, :2].max(axis=1)
    a, b, c = tri[:, 0], tri[:, 1], tri[:, 2]
    det = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (c[:, 0] - a[:, 0]) * (b[:, 1] - a[:, 1])
    flat = np.abs(det) > 1e-30                       # triangles seen edge-on from above have no area
    step = max(1, 4_000_000 // max(1, len(tri)))
    for start in range(0, len(pts), step):
        p = pts[start:start + step, :2]
        inside = ((p[:, None, 0] >= lo[None, :, 0] - 1e-12) & (p[:, None, 0] <= hi[None, :, 0] + 1e-12)
                  & (p[:, None, 1] >= lo[None, :, 1] - 1e-12) & (p[:, None, 1] <= hi[None, :, 1] + 1e-12)
                  & flat[None, :])
        pi, ti = np.nonzero(inside)
        q = p[pi]
        ta, tb, tc, d = a[ti], b[ti], c[ti], det[ti]
        w1 = ((q[:, 0] - ta[:, 0]) * (tc[:, 1] - ta[:, 1]) - (tc[:, 0] - ta[:, 0]) * (q[:, 1] - ta[:, 1])) / d
        w2 = ((tb[:, 0] - ta[:, 0]) * (q[:, 1] - ta[:, 1]) - (q[:, 0] - ta[:, 0]) * (tb[:, 1] - ta[:, 1])) / d
        hit = (w1 >= -1e-12) & (w2 >= -1e-12) & (w1 + w2 <= 1 + 1e-12)
        z = ta[:, 2] + w1 * (tb[:, 2] - ta[:, 2]) + w2 * (tc[:, 2] - ta[:, 2])
        best = np.full(len(p), -np.inf)
        np.maximum.at(best, pi[hit], z[hit])
        out[start:start + step] = best
    return out


def drape_support(solid, onto, gap=0.0, floor=None):
    """How low each vertex of a cloth may go over `onto` (one solid or several): high enough
    that none of the faces around it dips into any of them (`gap` clear), or the floor (their
    lowest point unless given). A face is held up by the highest of `onto` under its corners, the middles of its
    edges and its centre; each vertex by the highest of the faces round it. Checking the
    vertices alone let the faces between them cut through, most of all where the cloth leaves
    the edge of what it lies on."""
    v = np.asarray(solid.verts, np.float64)
    targets = list(onto) if isinstance(onto, (list, tuple)) else [onto]
    if floor is None:
        floor = min(float(np.asarray(t.verts, np.float64)[:, 2].min()) for t in targets)
    floor = float(floor)
    polys = solid.polygons()
    edges = mesh_edges(solid)

    def highest(points):                             # the highest of the targets under each point
        best = np.full(len(points), -np.inf)
        for target in targets:
            best = np.maximum(best, tops(points, target))
        return best
    t_vert = highest(v)
    t_edge = highest(0.5 * (v[edges[:, 0]] + v[edges[:, 1]])) if len(edges) else np.zeros(0)
    t_face = highest(np.array([v[list(p)].mean(axis=0) for p in polys])) if polys else np.zeros(0)
    edge_of = {(int(a), int(b)): k for k, (a, b) in enumerate(edges)}
    held = t_vert.copy()
    for f, poly in enumerate(polys):
        n = len(poly)
        high = max(t_face[f], max(t_vert[i] for i in poly),
                   max(t_edge[edge_of[(min(poly[i], poly[(i + 1) % n]), max(poly[i], poly[(i + 1) % n]))]]
                       for i in range(n)))
        for i in poly:
            held[i] = max(held[i], high)
    return np.maximum(held + gap, floor)


def drape(solid, onto, rounds=20, gap=0.0, floor=None):
    """A cloth laid over `onto`: every vertex keeps its x and y and starts on its support
    (drape_support: high enough that no face around it dips into `onto`), then `rounds` times
    its height is evened out with its neighbours (as relax does, heights only) and lifted back
    onto the support. Few rounds hug the shape; more make a stiffer cloth that tents between
    the high points."""
    v = np.asarray(solid.verts, np.float64).copy()
    support = drape_support(solid, onto, gap, floor)
    z = support.copy()
    e = mesh_edges(solid)
    deg = np.bincount(e.ravel(), minlength=len(v)).astype(np.float64)
    for _ in range(int(rounds)):
        total = np.zeros(len(v))
        np.add.at(total, e[:, 0], z[e[:, 1]])
        np.add.at(total, e[:, 1], z[e[:, 0]])
        z = np.maximum((z + total) / (1.0 + deg), support)
    v[:, 2] = z
    return solid.copy(verts=v)


def displace(solid, amounts, normals=None):
    """Each vertex moved along its normal by its amount (a number, or one per vertex)."""
    n = vertex_normals(solid) if normals is None else normals
    amounts = np.broadcast_to(np.asarray(amounts, np.float64), (len(solid.verts),))
    if not np.isfinite(amounts).all():
        raise ExprError("displace produced values that are not finite — check the maths")
    return solid.copy(verts=np.asarray(solid.verts, np.float64) + n * amounts[:, None])


def _rotate_about(vector, axis, angle):
    c, s = math.cos(angle), math.sin(angle)
    return (vector * c + np.cross(axis, vector) * s +
            axis * float(np.dot(axis, vector)) * (1.0 - c))


def _frames(points, closed=False):
    """A tangent, normal and binormal at every point, carried along without twisting.

    (Parallel transport: each frame is the previous one turned by the same rotation
    that turns the previous tangent into this one. Without it a swept profile spins.)
    On a closed path the frame carried all the way round generally comes back turned;
    that mismatch is spread evenly over the loop so the ends meet.
    """
    n = len(points)
    tan = np.zeros((n, 3))
    if closed:
        tan[:] = np.roll(points, -1, axis=0) - np.roll(points, 1, axis=0)
    else:
        tan[0] = points[1] - points[0]
        tan[-1] = points[-1] - points[-2]
        if n > 2:
            tan[1:-1] = points[2:] - points[:-2]
    tan /= np.maximum(np.linalg.norm(tan, axis=1, keepdims=True), 1e-12)

    seed = np.array([0.0, 0.0, 1.0])
    if abs(float(np.dot(seed, tan[0]))) > 0.9:
        seed = np.array([1.0, 0.0, 0.0])
    normal = np.zeros((n, 3))
    first = np.cross(seed, tan[0])
    normal[0] = first / max(np.linalg.norm(first), 1e-12)

    def carry(prev_normal, t0, t1):
        cross = np.cross(t0, t1)
        length = float(np.linalg.norm(cross))
        if length < 1e-9:
            out = prev_normal.copy()
        else:
            angle = math.atan2(length, float(np.dot(t0, t1)))
            out = _rotate_about(prev_normal, cross / length, angle)
        out = out - t1 * float(np.dot(out, t1))            # keep it square to the path
        return out / max(np.linalg.norm(out), 1e-12)

    for i in range(1, n):
        normal[i] = carry(normal[i - 1], tan[i - 1], tan[i])
    if closed:
        back = carry(normal[-1], tan[-1], tan[0])
        phi = math.atan2(float(np.dot(np.cross(back, normal[0]), tan[0])), float(np.dot(back, normal[0])))
        for i in range(1, n):
            normal[i] = _rotate_about(normal[i], tan[i], phi * i / n)
    return tan, normal, np.cross(tan, normal)


def is_closed_path(spine):
    """Whether a path ends where it starts (a ring: a full-turn helix with no pitch, a
    closed curve), so a sweep along it should join up rather than get two end caps."""
    if len(spine) < 4:
        return False
    size = float(np.ptp(spine, axis=0).max())
    return float(np.linalg.norm(spine[-1] - spine[0])) <= 1e-6 * max(size, 1e-3)


def sweep(profile, path, twist=0.0, scale_end=1.0, cap=True):
    """Carry a 2D profile along a 3D path. Tubes, handles, mouldings, screw threads.

    A path that ends where it starts (a ring) is joined into a closed loop with no end
    caps, so the result is a proper closed solid (two caps on top of each other would
    break the booleans that cut it later)."""
    points, sharp, names, _dropped = profile.finish_full()
    spine = path.finish() if isinstance(path, Path) else np.asarray(path, float)
    loop = is_closed_path(spine) and abs(float(scale_end) - 1.0) < 1e-9
    if loop:
        spine = spine[:-1]
    rings = len(spine)
    _check_size(rings, len(points))
    tan, normal, binormal = _frames(spine, closed=loop)

    steps = np.arange(rings) / rings if loop else np.linspace(0.0, 1.0, rings)
    angle = np.radians(float(twist)) * steps
    scale = 1.0 + (float(scale_end) - 1.0) * steps
    px, py = points[:, 0][None, :], points[:, 1][None, :]
    ca, sa = np.cos(angle)[:, None], np.sin(angle)[:, None]
    rx = (px * ca - py * sa) * scale[:, None]
    ry = (px * sa + py * ca) * scale[:, None]
    verts = (spine[:, None, :] + rx[..., None] * normal[:, None, :]
             + ry[..., None] * binormal[:, None, :]).reshape(-1, 3)

    along = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(spine, axis=0), axis=1))])
    total = along[-1] + (float(np.linalg.norm(spine[0] - spine[-1])) if loop else 0.0)
    u = along / (total or 1.0)
    v = _across(points, profile.closed)

    faces, uvs, sharp_edges, tags = _stitch(rings, len(points), u, v,
                                            close_rings=loop, close_profile=profile.closed,
                                            sharp_along=sharp, names=names)
    solid = Solid(verts, faces, uvs, sharp_edges, tags=tags)
    if cap and profile.closed and not loop:
        _add_end_caps(solid, rings, len(points), points)
    return orient_outward(solid)


def _resample(points, count, closed):
    """Put `count` points evenly along a profile, so two profiles can be lofted."""
    loop = np.vstack([points, points[:1]]) if closed else points
    seg = np.linalg.norm(np.diff(loop, axis=0), axis=1)
    along = np.concatenate([[0.0], np.cumsum(seg)])
    total = along[-1]
    if total < 1e-12:
        raise ExprError("a profile in a loft has no length")
    want = np.linspace(0.0, total, count, endpoint=not closed)
    return np.stack([np.interp(want, along, loop[:, 0]), np.interp(want, along, loop[:, 1])], axis=-1)


def _resample_corners(points, sharp, count, closed):
    """Like `_resample`, but every corner lands exactly on a sample, so a rectangle lofted
    to something else keeps its corners instead of having them cut off. Returns the
    points and which samples are corners."""
    real = {i for i in range(len(points)) if sharp[i]}
    # sampling always starts at the first point, as `_resample` does, so profiles stay
    # lined up with each other and the loft doesn't twist
    corners = sorted(real | {0, len(points) - 1}) if not closed else sorted(real | {0})
    if not real or len(corners) > count:
        return _resample(points, count, closed), np.zeros(count, bool)
    loop = np.vstack([points, points[:1]]) if closed else points
    seg = np.linalg.norm(np.diff(loop, axis=0), axis=1)
    along = np.concatenate([[0.0], np.cumsum(seg)])
    total = along[-1]
    if total < 1e-12:
        raise ExprError("a profile in a loft has no length")
    # stretches between consecutive corners, around the loop if it is closed
    stops = [along[c] for c in corners]
    if closed:
        spans = [(stops[k], stops[(k + 1) % len(stops)] + (total if k == len(stops) - 1 else 0.0))
                 for k in range(len(stops))]
    else:
        spans = [(stops[k], stops[k + 1]) for k in range(len(stops) - 1)]
    free = count - len(corners)
    lengths = np.array([b - a for a, b in spans])
    share = lengths / (lengths.sum() or 1.0) * free
    extra = np.floor(share).astype(int)
    for k in np.argsort(-(share - extra), kind="stable")[:free - int(extra.sum())]:
        extra[k] += 1
    want, is_corner = [], []
    for c, (a, b), n in zip(corners, spans, extra):
        for k in range(n + 1):                       # the corner, then n evenly between
            want.append(a + (b - a) * k / (n + 1))
            is_corner.append(k == 0 and c in real)
    if not closed:
        want.append(stops[-1])
        is_corner.append(corners[-1] in real)
    want = np.mod(np.asarray(want), total) if closed else np.asarray(want)
    pts = np.stack([np.interp(want, along, loop[:, 0]), np.interp(want, along, loop[:, 1])], axis=-1)
    return pts, np.asarray(is_corner, bool)


def _signed_area(pts):
    total = 0.0
    n = len(pts)
    for i in range(n):
        j = (i + 1) % n
        total += float(pts[i][0]) * float(pts[j][1]) - float(pts[j][0]) * float(pts[i][1])
    return 0.5 * total


def _align_loop_rows(sampled):
    """Line closed loft profiles up with each other: wind them the same way, then turn
    each one's starting sample to wherever matches the profile before it best (compared
    after centring and scaling, so a big rectangle still lines up with a small oval).
    Without this a rectangle that starts at a corner lofted to a circle that starts at
    3 o'clock corkscrews through a pinch."""
    out = [sampled[0]]
    sign = math.copysign(1.0, _signed_area(sampled[0][0]) or 1.0)

    def normal(pts):
        n = len(pts)
        cx = sum(float(p[0]) for p in pts) / n
        cy = sum(float(p[1]) for p in pts) / n
        c = [(float(p[0]) - cx, float(p[1]) - cy) for p in pts]
        scale = math.sqrt(sum(x * x + y * y for x, y in c) / n) or 1.0
        return [(x / scale, y / scale) for x, y in c]

    for pts, corners in sampled[1:]:
        if math.copysign(1.0, _signed_area(pts) or sign) != sign:
            pts, corners = np.roll(pts[::-1], 1, axis=0), np.roll(corners[::-1], 1)
        a, b = normal(out[-1][0]), normal(pts)
        n = len(b)
        cost = []
        for k in range(n):
            total = 0.0
            for i in range(n):
                dx = a[i][0] - b[(i + k) % n][0]
                dy = a[i][1] - b[(i + k) % n][1]
                total += dx * dx + dy * dy
            cost.append(total)
        # the first of the best (symmetric profiles tie; a hair's difference mustn't decide)
        best = min(cost)
        k = next(i for i, c in enumerate(cost) if c <= best * (1 + 1e-9) + 1e-15)
        out.append((np.roll(pts, -k, axis=0), np.roll(corners, -k)))
    return out


def loft(profiles, heights=None, steps=1, cap=True, axis="z"):
    """Blend from one profile to the next, stacked along an axis. Corners are kept as
    corners, and stay sharp where every profile has one."""
    if len(profiles) < 2:
        raise ExprError("a loft needs at least two profiles")
    closed = profiles[0].closed
    if any(p.closed != closed for p in profiles):
        raise ExprError("every profile in a loft must be open, or every one closed")
    shapes = [p.finish() for p in profiles]
    count = max(len(pts) for pts, _ in shapes)
    sampled = [_resample_corners(pts, sharp, count, closed) for pts, sharp in shapes]
    if closed:
        sampled = _align_loop_rows(sampled)
    rows = [s[0] for s in sampled]
    corner_cols = np.logical_and.reduce([s[1] for s in sampled])
    if heights is None:
        heights = list(np.linspace(0.0, 1.0, len(rows)))
    if len(heights) != len(rows):
        raise ExprError("a loft needs one height per profile")

    steps = max(1, int(steps))
    rings, levels = [], []
    for i in range(len(rows) - 1):
        for k in range(steps if i < len(rows) - 2 else steps + 1):
            f = k / steps
            rings.append(rows[i] * (1 - f) + rows[i + 1] * f)
            levels.append(heights[i] * (1 - f) + heights[i + 1] * f)
    _check_size(len(rings), count)

    grid = np.stack(rings)
    z = np.asarray(levels, float)[:, None]
    verts = _orient(np.stack([grid[..., 0], grid[..., 1],
                              np.broadcast_to(z, grid.shape[:2])], axis=-1).reshape(-1, 3), axis)
    u = (np.asarray(levels, float) - levels[0]) / ((levels[-1] - levels[0]) or 1.0)
    v = np.linspace(0.0, 1.0, count)
    faces, uvs, sharp_edges, tags = _stitch(len(rings), count, u, v,
                                            close_rings=False, close_profile=closed,
                                            sharp_along=corner_cols)
    solid = Solid(verts, faces, uvs, sharp_edges, tags=tags)
    if cap and closed:
        r0 = np.arange(count)
        r1 = np.arange(count) + (len(rings) - 1) * count
        _add_cap(solid, r0, rows[0], reverse=False)
        _add_cap(solid, r1, rows[-1], reverse=True)
    return orient_outward(solid)


def shell(profile, thickness, cap=True):
    """Give an open profile thickness, by offsetting it and closing the ends.

    Turns a lamp shade's outline into a real shell with two surfaces.
    """
    points, _sharp = profile.finish()
    if profile.closed:
        raise ExprError("shell works on an open profile; a closed one is already a solid")
    thickness = float(thickness)
    if abs(thickness) < 1e-9:
        raise ExprError("shell needs a thickness")
    normals = np.zeros_like(points)
    seg = np.diff(points, axis=0)
    seg /= np.maximum(np.linalg.norm(seg, axis=1, keepdims=True), 1e-12)
    perp = np.stack([-seg[:, 1], seg[:, 0]], axis=-1)      # turn each segment 90°
    normals[:-1] += perp
    normals[1:] += perp
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)
    outer = points + normals * thickness

    shelled = Profile()
    shelled.points = [tuple(p) for p in points] + [tuple(p) for p in outer[::-1]]
    shelled.hard = [False] * len(points) + [False] * len(outer)
    shelled.hard[0] = shelled.hard[len(points) - 1] = True
    shelled.hard[len(points)] = shelled.hard[-1] = True
    shelled.names = [None] * len(shelled.points)
    shelled.closed = True
    shelled.keep = profile.keep
    return shelled


def _orient(verts, axis):
    """The sweep is built along +Z; turn it to face another way if asked."""
    axis = str(axis).lower()
    if axis in ("z", "+z"):
        return verts
    x, y, z = verts[:, 0], verts[:, 1], verts[:, 2]
    if axis in ("y", "+y"):
        return np.stack([x, -z, y], axis=-1)
    if axis in ("x", "+x"):
        return np.stack([z, y, -x], axis=-1)
    raise ExprError(f"axis must be x, y or z (got {axis!r})")


def _across(points, closed):
    """How far along the outline each point is, from 0 to 1. A closed outline's last point
    stops short of 1: the rest is the edge back to the start."""
    along = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(points, axis=0), axis=1))])
    total = along[-1] + (float(np.linalg.norm(points[0] - points[-1])) if closed else 0.0)
    return along / (total or 1.0)


def _stitch(rings, count, u, v, close_rings, close_profile, sharp_along, names=None):
    """Quads between consecutive rings, with UVs, the edges that stay sharp, and the edge
    loops traced by named profile points."""
    ring_pairs = rings if close_rings else rings - 1
    prof_pairs = count if close_profile else count - 1
    a = np.arange(rings)[:, None]
    b = np.arange(count)[None, :]
    idx = (a * count + b)

    r0 = np.arange(ring_pairs)[:, None]
    r1 = (r0 + 1) % rings
    p0 = np.arange(prof_pairs)[None, :]
    p1 = (p0 + 1) % count
    faces = np.stack([idx[r0, p0], idx[r1, p0], idx[r1, p1], idx[r0, p1]], axis=-1).reshape(-1, 4)

    # A face that closes a loop runs on to 1, not back to the first ring's 0: its UVs must not
    # stretch back across the whole surface.
    u_on = np.append(u, 1.0) if close_rings else np.asarray(u, float)
    v_on = np.append(v, 1.0) if close_profile else np.asarray(v, float)
    uu = np.broadcast_to(u_on[:, None], (len(u_on), len(v_on)))
    vv = np.broadcast_to(v_on[None, :], (len(u_on), len(v_on)))
    corner_uv = np.stack([uu, vv], axis=-1)
    uvs = np.stack([corner_uv[r0, p0], corner_uv[r0 + 1, p0], corner_uv[r0 + 1, p0 + 1], corner_uv[r0, p0 + 1]],
                   axis=-2).reshape(-1, 4, 2)

    def run(j):
        return {_pair(int(idx[r, j]), int(idx[(r + 1) % rings, j])) for r in range(ring_pairs)}

    sharp = set()
    for j in np.nonzero(sharp_along)[0]:          # the corner runs the length of the sweep
        sharp |= run(j)
    tags = {}
    for j, name in enumerate(names or []):
        if name:
            tags.setdefault(name, set()).update(run(j))
    return faces, uvs, sharp, tags


def _add_end_caps(solid, rings, count, points):
    """Close a closed profile at both ends of a sweep with one flat face each.

    The winding has to match the sides: `_stitch` builds a quad as
    (start_i, end_i, end_i+1, start_i+1), which for a counter-clockwise profile faces
    inward, so the start cap goes forward and the end cap backwards. The whole solid is
    then flipped once by `orient_outward`, so it ends up facing out either way.
    """
    _add_cap(solid, np.arange(count), points, reverse=False)
    _add_cap(solid, np.arange(count) + (rings - 1) * count, points, reverse=True)


def _edge_array(solid):
    """Every face edge as (a, b) in winding order."""
    parts = []
    for arr in (solid.faces, solid.tris):
        if len(arr):
            parts.append(np.stack([arr, np.roll(arr, -1, axis=1)], axis=-1).reshape(-1, 2))
    for g in solid.ngons:
        parts.append(np.stack([g, np.roll(g, -1)], axis=-1))
    return np.vstack(parts).astype(np.int64) if parts else np.zeros((0, 2), np.int64)


def _triangles(solid):
    """Every face as triangles (fans), for volumes and areas."""
    parts = []
    if len(solid.faces):
        f = solid.faces
        parts += [f[:, [0, 1, 2]], f[:, [0, 2, 3]]]
    if len(solid.tris):
        parts.append(solid.tris)
    for g in solid.ngons:
        parts.append(np.stack([np.full(len(g) - 2, g[0]), g[1:-1], g[2:]], axis=-1))
    return np.vstack(parts).astype(np.int64) if parts else np.zeros((0, 3), np.int64)


def _signed_volume(solid):
    """Six times the enclosed volume. Negative means the faces are wound inward."""
    tri = _triangles(solid)
    if not len(tri):
        return 0.0
    v = solid.verts.astype(np.float64)
    a, b, c = v[tri[:, 0]], v[tri[:, 1]], v[tri[:, 2]]
    return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum())


def is_closed(solid):
    e = _edge_array(solid)
    if not len(e):
        return False
    k = np.sort(e, axis=1)
    key = k[:, 0] * (int(k.max()) + 1) + k[:, 1]
    _, counts = np.unique(key, return_counts=True)
    return bool((counts == 2).all())


def orient_outward(solid):
    """Make a solid's faces point outward (signed volume above zero).

    Which way a sweep winds depends on how the profile was drawn, and Blender's Manifold
    boolean solver refuses a solid that is inside out. An open part (a lamp shade, a revolve
    with `cap no`) has no inside, but the same rule makes it face away from the origin on
    balance, and gives Shape to Nodes a rule it can follow exactly (an open `surface` is
    wound along u x v instead).
    """
    if _signed_volume(solid) >= 0:
        return solid
    return _flipped(solid)


def _flipped(solid):
    """The same solid wound the other way round (every face, and its UVs, reversed)."""
    return Solid(solid.verts, solid.faces[:, ::-1] if len(solid.faces) else solid.faces,
                 solid.uvs[:, ::-1] if solid.uvs is not None and len(solid.uvs) else solid.uvs,
                 set(solid.sharp),
                 solid.tris[:, ::-1] if len(solid.tris) else solid.tris,
                 [g[::-1] for g in solid.ngons],
                 solid.tri_uvs[:, ::-1] if solid.tri_uvs is not None and len(solid.tri_uvs) else solid.tri_uvs,
                 None if solid.ngon_uvs is None else [u[::-1] for u in solid.ngon_uvs],
                 {k: set(v) for k, v in solid.tags.items()})


def join(solids):
    """Put several solids into one mesh (no boolean — they just sit together)."""
    solids = [s for s in solids if s is not None and not s.empty]
    if not solids:
        return Solid(np.zeros((0, 3), np.float32), np.zeros((0, 4), np.int32))
    verts, faces, tris, ngons, sharp, tags = [], [], [], [], set(), {}
    with_uv = all(s.has_uvs() for s in solids)
    uvs, tri_uvs, ngon_uvs = [], [], []
    offset = 0
    for s in solids:
        verts.append(s.verts)
        faces.append(s.faces + offset)
        tris.append(s.tris + offset)
        ngons += [g + offset for g in s.ngons]
        if with_uv:
            if len(s.faces):
                uvs.append(s.uvs)
            if len(s.tris):
                tri_uvs.append(s.tri_uvs)
            ngon_uvs += list(s.ngon_uvs or [])
        for a, b in s.sharp:
            sharp.add(_pair(a + offset, b + offset))
        for name, pairs in s.tags.items():
            tags.setdefault(name, set()).update(_pair(a + offset, b + offset) for a, b in pairs)
        offset += len(s.verts)
    faces, tris = np.vstack(faces), np.vstack(tris)
    return Solid(np.vstack(verts), faces,
                 (np.vstack(uvs) if uvs else np.zeros((0, 4, 2), np.float32)) if with_uv else None,
                 sharp, tris, ngons,
                 (np.vstack(tri_uvs) if tri_uvs else np.zeros((0, 3, 2), np.float32)) if with_uv else None,
                 ngon_uvs if with_uv else None, tags)


def transform(solid, move=(0, 0, 0), rotate=(0, 0, 0), scale=(1, 1, 1)):
    """Move, turn and scale a solid. Rotation is degrees, applied X then Y then Z."""
    verts = solid.verts.astype(np.float64) * np.asarray(scale, float)
    rx, ry, rz = (math.radians(number(a, name="rotation")) for a in rotate)
    for angle, (i, j) in ((rx, (1, 2)), (ry, (2, 0)), (rz, (0, 1))):
        if abs(angle) < 1e-12:
            continue
        c, s = math.cos(angle), math.sin(angle)
        a, b = verts[:, i].copy(), verts[:, j].copy()
        verts[:, i], verts[:, j] = a * c - b * s, a * s + b * c
    verts += np.asarray(move, float)
    out = solid.copy(verts)
    if np.prod(np.asarray(scale, float)) < 0:
        out = _flipped(out)
    return out


def array(solid, count, move=(0, 0, 0), rotate=(0, 0, 0), scale=(1, 1, 1), around=None):
    """Repeat a solid: in a line, or `around` an axis by equal turns."""
    count = int(count)
    if count < 1:
        raise ExprError("an array needs a count of at least 1")
    each = len(solid.faces) + len(solid.tris) + len(solid.ngons)
    if count * max(each, 1) > MAX_FACES:
        raise ExprError(f"{count} copies would be about {count * each:,} faces")
    copies = []
    for i in range(count):
        if around is not None:
            copies.append(transform(solid, rotate=(0, 0, 360.0 * i / count) if str(around).lower() == "z"
                                    else ((360.0 * i / count, 0, 0) if str(around).lower() == "x"
                                          else (0, 360.0 * i / count, 0))))
        else:
            copies.append(transform(solid,
                                    move=tuple(m * i for m in move),
                                    rotate=tuple(r * i for r in rotate),
                                    scale=tuple(s ** i for s in scale)))
    return join(copies)


def place(solid, positions):
    """A copy of the solid at each position: bolt holes, feet, rivets, vents."""
    positions = [tuple(float(c) for c in p) for p in positions]
    if not positions:
        raise ExprError("`at` needs at least one position")
    each = len(solid.faces) + len(solid.tris) + len(solid.ngons)
    if len(positions) * max(each, 1) > MAX_FACES:
        raise ExprError(f"{len(positions)} copies would be about {len(positions) * each:,} faces")
    return join([transform(solid, move=p) for p in positions])


def mirror(solid, axes):
    """The solid plus its mirror image across each axis named (`x` mirrors across the YZ
    plane). Mirrored copies are rewound so they still face outward."""
    out = [solid]
    for axis in str(axes).lower():
        if axis not in "xyz":
            raise ExprError(f"mirror takes x, y or z (got {axis!r})")
        flip = tuple(-1.0 if a == axis else 1.0 for a in "xyz")
        out = out + [transform(s, scale=flip) for s in out]
    return join(out)
