"""What a build made, measured: the one-line readout, a diff against the last build, and
the checks for wasted or broken geometry.

    OK  V=372 F=346 (quads 320 · ngons 26) closed · genus 7 · 1 piece · 6.3e-04 m³ · 0.16×0.16×0.136 m

Pure numpy, so the same numbers come from a kernel Solid and from a Blender mesh. Genus is
the number of holes right through a closed piece: a flange with a bore and six bolt holes
should read 7, and if it doesn't, a cut went wrong.
"""

from __future__ import annotations

import numpy as np


def _components(n, edges):
    """Label of the connected piece each of `n` vertices belongs to (min-label spreading
    with pointer jumping; every pass either changes a label or stops)."""
    labels = np.arange(n)
    if not len(edges):
        return labels
    a, b = edges[:, 0], edges[:, 1]
    for _ in range(n + 1):
        before = labels.copy()
        lo = np.minimum(labels[a], labels[b])
        np.minimum.at(labels, a, lo)
        np.minimum.at(labels, b, lo)
        while True:                          # pointer jumping: follow labels to their root
            jumped = labels[labels]
            if np.array_equal(jumped, labels):
                break
            labels = jumped
        if np.array_equal(labels, before):
            break
    return labels


def measure(verts, corners, sizes):
    """Measure a polygon mesh given as vertex positions, every face's corner vertex
    indices one after another, and each face's corner count."""
    verts = np.asarray(verts, np.float64).reshape(-1, 3)
    corners = np.asarray(corners, np.int64)
    sizes = np.asarray(sizes, np.int64)
    out = {"verts": int(len(verts)), "faces": int(len(sizes)),
           "tris": int((sizes == 3).sum()), "quads": int((sizes == 4).sum()),
           "ngons": int((sizes > 4).sum())}
    if not len(sizes):
        out.update(edges=0, closed=False, open_edges=0, nonmanifold_edges=0, pieces=0, genus=None,
                   volume=0.0, area=0.0, size=[0.0, 0.0, 0.0], degenerate=0, loose_verts=int(len(verts)),
                   doubled_verts=0, quad_share=0.0)
        return out
    starts = np.concatenate([[0], np.cumsum(sizes)[:-1]])
    face_of = np.repeat(np.arange(len(sizes)), sizes)
    pos = np.arange(len(corners)) - starts[face_of]
    nxt = corners[starts[face_of] + (pos + 1) % sizes[face_of]]
    pairs = np.sort(np.stack([corners, nxt], axis=1), axis=1)
    key = pairs[:, 0] * (len(verts) + 1) + pairs[:, 1]
    uniq, inverse, counts = np.unique(key, return_inverse=True, return_counts=True)
    edges = np.stack([uniq // (len(verts) + 1), uniq % (len(verts) + 1)], axis=1)
    open_edges, over = int((counts == 1).sum()), int((counts > 2).sum())
    out.update(edges=int(len(edges)), open_edges=open_edges, nonmanifold_edges=over,
               closed=open_edges == 0 and over == 0)

    used = np.zeros(len(verts), bool)
    used[corners] = True
    out["loose_verts"] = int((~used).sum())
    labels = _components(len(verts), edges)
    pieces = np.unique(labels[used])
    out["pieces"] = int(len(pieces))

    # genus of each closed piece from its Euler characteristic: V - E + F = 2 - 2g
    if out["closed"]:
        vcount = np.bincount(labels[used], minlength=len(verts))
        ecount = np.bincount(labels[edges[:, 0]], minlength=len(verts))
        fcount = np.bincount(labels[corners[starts]], minlength=len(verts))
        chi = vcount[pieces] - ecount[pieces] + fcount[pieces]
        out["genus"] = int(((2 - chi) // 2).sum())
    else:
        out["genus"] = None

    # fan triangles for area and volume
    tri_face = face_of[pos >= 2]
    first = corners[starts[tri_face]]
    second = corners[np.nonzero(pos >= 2)[0] - 1]
    third = corners[pos >= 2]
    a, b, c = verts[first], verts[second], verts[third]
    cross = np.cross(b - a, c - a)
    tri_area = 0.5 * np.linalg.norm(cross, axis=1)
    face_area = np.bincount(tri_face, weights=tri_area, minlength=len(sizes))
    out["area"] = float(tri_area.sum())
    out["volume"] = float(abs(np.einsum("ij,ij->i", a, np.cross(b, c)).sum()) / 6.0) if out["closed"] else 0.0
    lo, hi = verts[used].min(axis=0), verts[used].max(axis=0)
    span = float((hi - lo).max()) or 1.0
    out["size"] = [round(float(v), 6) for v in (hi - lo)]
    out["degenerate"] = int((face_area < (1e-10 * span * span)).sum())
    snapped = np.round(verts[used] / (1e-7 * span)).astype(np.int64)
    out["doubled_verts"] = int(len(snapped) - len(np.unique(snapped, axis=0)))
    out["quad_share"] = round(out["quads"] / max(out["faces"], 1), 3)
    return out


def measure_solid(solid):
    polys = solid.polygons()
    sizes = [len(p) for p in polys]
    corners = [v for p in polys for v in p]
    return measure(solid.verts, corners, sizes)


def measure_mesh(me):
    """The same measurements from a Blender mesh datablock (no bmesh needed)."""
    n = len(me.vertices)
    co = np.empty(n * 3, np.float64)
    me.vertices.foreach_get("co", co)
    loops = np.empty(len(me.loops), np.int64)
    me.loops.foreach_get("vertex_index", loops)
    sizes = np.empty(len(me.polygons), np.int64)
    me.polygons.foreach_get("loop_total", sizes)
    return measure(co.reshape(-1, 3), loops, sizes)


def line(m, label="", ms=None):
    """The one-line readout."""
    if not m["faces"]:
        return f"{label}empty"
    kinds = [f"quads {m['quads']:,}"]
    if m["tris"]:
        kinds.append(f"tris {m['tris']:,}")
    if m["ngons"]:
        kinds.append(f"ngons {m['ngons']:,}")
    if m["closed"]:
        shape = f"closed · genus {m['genus']}"
    else:
        bits = []
        if m["open_edges"]:
            bits.append(f"{m['open_edges']} open edges")
        if m["nonmanifold_edges"]:
            bits.append(f"{m['nonmanifold_edges']} non-manifold edges")
        shape = "NOT closed (" + ", ".join(bits) + ")"
    sx, sy, sz = m["size"]
    vol = f" · {m['volume']:.3g} m³" if m["closed"] else ""
    took = f" · {ms:.0f} ms" if ms is not None else ""
    return (f"{label}V={m['verts']:,} F={m['faces']:,} ({' · '.join(kinds)}) {shape} · "
            f"{m['pieces']} piece{'s' if m['pieces'] != 1 else ''}{vol} · {sx:.4g}×{sy:.4g}×{sz:.4g} m{took}")


def diff(before, after):
    """What changed since the last build, in words; "" when nothing did."""
    if not before:
        return ""
    bits = []
    for key, word in (("verts", "verts"), ("faces", "faces")):
        d = after[key] - before[key]
        if d:
            bits.append(f"{word} {d:+,}")
    if before.get("genus") != after.get("genus"):
        bits.append(f"genus {before.get('genus')} → {after.get('genus')}")
    if before.get("pieces") != after.get("pieces"):
        bits.append(f"pieces {before.get('pieces')} → {after.get('pieces')}")
    if before.get("closed") != after.get("closed"):
        bits.append("now closed" if after.get("closed") else "no longer closed")
    v0, v1 = before.get("volume") or 0.0, after.get("volume") or 0.0
    if v0 and v1 and abs(v1 - v0) > 1e-4 * max(v0, v1):
        bits.append(f"volume {100 * (v1 - v0) / v0:+.2g}%")
    return ", ".join(bits)


def lint_parts(parts):
    """Checks that need no Blender: parts that are open, float free, or cut nothing.
    Returns [(severity, message)]; severity is "warn" or "info"."""
    found = []
    adds = [p for p in parts if p.mode == "add"]
    cutting = [p for p in parts if p.mode != "add"]
    boxes = {}
    for p in parts:
        m = measure_solid(p.solid)
        if not m["faces"]:
            found.append(("warn", f"part '{p.name}' is empty"))
            continue
        v = np.asarray(p.solid.verts, np.float64)
        boxes[id(p)] = (v.min(axis=0), v.max(axis=0))
        if not m["closed"] and (cutting or p.mode != "add"):
            found.append(("warn", f"part '{p.name}' isn't closed ({m['open_edges']} open edges, "
                                  f"{m['nonmanifold_edges']} non-manifold): a boolean with it will fail"))
        if m["degenerate"]:
            found.append(("warn", f"part '{p.name}' has {m['degenerate']} face(s) with no area"))
        if m["doubled_verts"]:
            found.append(("info", f"part '{p.name}' has {m['doubled_verts']} vertices sitting on "
                                  "another one (pieces that touch, or a seam not welded)"))
    if not boxes:
        return found
    all_v = np.vstack([np.asarray(p.solid.verts, np.float64) for p in parts if len(p.solid.verts)])
    eps = 1e-6 * float(np.ptp(all_v, axis=0).max() or 1.0)

    def touch(a, b):
        return bool(np.all(a[0] <= b[1] + eps) and np.all(b[0] <= a[1] + eps))

    if len(adds) > 1:
        for p in adds:
            if id(p) in boxes and not any(touch(boxes[id(p)], boxes[id(q)]) for q in adds
                                          if q is not p and id(q) in boxes):
                found.append(("warn", f"part '{p.name}' doesn't touch any other part: it floats free"))
    for p in cutting:
        if id(p) in boxes and not any(touch(boxes[id(p)], boxes[id(q)]) for q in adds if id(q) in boxes):
            found.append(("warn", f"part '{p.name}' ({p.mode}) doesn't reach anything: it cuts nothing "
                                  "and only costs time"))
    return found
