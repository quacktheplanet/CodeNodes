"""Whether the parts of a Code Shape really touch.

Code Shapes' own check (shapes.report.lint_parts, vendored) compares the parts' bounding boxes, so
a part whose box overlaps another's but which touches nothing (a lampshade hanging beside its
arm, a block in the hole of a ring) isn't reported. This looks at the parts themselves: each is
filled into a grid over the whole shape, and two parts touch when their cells meet.
"""
import numpy as np

FLOATS = "doesn't touch any other part: it floats free"


def refine(parts, notes):
    """Add a floats-free warning for every added part that touches no other one, where the box
    check missed it. `notes` is lint_parts' list of (severity, message); answers the new list."""
    adds = [p for p in parts if p.mode == "add" and len(p.solid.verts)]
    if len(adds) < 2 or len(adds) > MAX_CONTACT_PARTS:
        return notes
    flagged = {m for _s, m in notes if FLOATS in m}
    try:
        cells = _occupancy(adds)
    except (ValueError, MemoryError):
        return notes
    out = list(notes)
    for p in adds:
        message = f"part '{p.name}' {FLOATS}"
        if message in flagged:
            continue
        if not any(np.any(cells[id(p)] & cells[id(q)]) for q in adds if q is not p):
            out.append(("warn", message))
    return out


MAX_CONTACT_PARTS = 64      # more parts than this: only their boxes are compared
CONTACT_CELLS = 96          # grid cells along the longest side, for telling whether parts touch


def _occupancy(parts):
    """{id(part): boolean grid} of the cells each part fills (inside, or on its surface), grown by
    one cell, on one grid over all the parts. Two parts touch when their grids share a cell: a
    gap narrower than about one cell (1% of the whole) counts as touching."""
    from .shapes.solids import triangles_of
    tris = {id(p): np.asarray(triangles_of(p.solid), np.float64).reshape(-1, 3, 3) for p in parts}
    every = np.vstack([t.reshape(-1, 3) for t in tris.values() if len(t)])
    lo, hi = every.min(axis=0), every.max(axis=0)
    cell = float((hi - lo).max() or 1.0) / CONTACT_CELLS
    lo = lo - 2 * cell
    dims = np.maximum(np.ceil((hi - lo) / cell).astype(int) + 3, 1)
    out = {}
    for p in parts:
        t = tris[id(p)]
        grid = np.zeros(dims, bool)
        if len(t):
            # the surface: corners, edge midpoints and centres of every triangle, and points between
            samples = [t[:, 0], t[:, 1], t[:, 2], (t[:, 0] + t[:, 1]) / 2, (t[:, 1] + t[:, 2]) / 2,
                       (t[:, 2] + t[:, 0]) / 2, t.mean(axis=1)]
            longest = float(np.linalg.norm(t - np.roll(t, 1, axis=1), axis=2).max())
            steps = int(min(24, np.ceil(longest / cell)))
            for k in range(1, steps):
                for i, j in ((0, 1), (1, 2), (2, 0)):
                    samples.append(t[:, i] + (t[:, j] - t[:, i]) * (k / steps))
            ijk = np.floor((np.vstack(samples) - lo) / cell).astype(int)
            ijk = np.clip(ijk, 0, dims - 1)
            grid[ijk[:, 0], ijk[:, 1], ijk[:, 2]] = True
            grid |= _filled(t, lo, cell, dims)
        out[id(p)] = _grow(grid)
    return out


def _filled(t, lo, cell, dims):
    """Cells whose centre is inside the closed surface `t`: a ray up each column, counting crossings."""
    inside = np.zeros(dims, bool)
    xs = lo[0] + (np.arange(dims[0]) + 0.5) * cell
    ys = lo[1] + (np.arange(dims[1]) + 0.5) * cell
    zs = lo[2] + (np.arange(dims[2]) + 0.5) * cell
    a, b, c = t[:, 0], t[:, 1], t[:, 2]
    det = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (c[:, 0] - a[:, 0]) * (b[:, 1] - a[:, 1])
    keep = np.abs(det) > 1e-18
    a, b, c, det = a[keep], b[keep], c[keep], det[keep]
    if not len(a):
        return inside
    tlo = np.minimum(np.minimum(a, b), c)
    thi = np.maximum(np.maximum(a, b), c)
    for i, x in enumerate(xs):
        hit_x = (tlo[:, 0] <= x) & (thi[:, 0] >= x)
        if not hit_x.any():
            continue
        A, B, C, D = a[hit_x], b[hit_x], c[hit_x], det[hit_x]
        for j, y in enumerate(ys):
            sel = (tlo[hit_x, 1] <= y) & (thi[hit_x, 1] >= y)
            if not sel.any():
                continue
            a2, b2, c2, d2 = A[sel], B[sel], C[sel], D[sel]
            # barycentric coordinates of (x, y) in each triangle seen from above
            u = ((x - a2[:, 0]) * (c2[:, 1] - a2[:, 1]) - (c2[:, 0] - a2[:, 0]) * (y - a2[:, 1])) / d2
            v = ((b2[:, 0] - a2[:, 0]) * (y - a2[:, 1]) - (x - a2[:, 0]) * (b2[:, 1] - a2[:, 1])) / d2
            ok = (u >= 0) & (v >= 0) & (u + v <= 1)
            if not ok.any():
                continue
            z = np.sort(a2[ok, 2] + u[ok] * (b2[ok, 2] - a2[ok, 2]) + v[ok] * (c2[ok, 2] - a2[ok, 2]))
            crossings = np.searchsorted(z, zs)          # surfaces below each cell centre
            inside[i, j] = crossings % 2 == 1
    return inside


def _grow(grid):
    """The grid and the cells beside a filled one: two parts touch across a gap under two cells."""
    out = grid.copy()
    for axis in range(3):
        for shift in (1, -1):
            out |= np.roll(grid, shift, axis=axis)
    return out
