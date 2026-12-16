"""Putting a built Solid into Blender: quads, n-gon ends, UVs, sharp edges, named edges,
the booleans between parts, and bevels picked by name.

Kept apart from `shapes/` so that package stays free of bpy and can be tested on its own.

Named edges travel as boolean edge attributes called `cn_tag_<name>` (select them by
hand with Select ▸ By Attribute), and every face carries `cn_part`, the index of the part
it came from, so the rims a subtract leaves behind can be found after the cut. A build
happens in a scratch mesh and only replaces the real one once it has worked, so a
mistake leaves the last good model where it was.
"""

from __future__ import annotations

import math
import time

import numpy as np

from .shapes import ShapeError, parse, solids
from .shapes import report as shape_report
from . import shape_contact, shape_looks

TAG_PREFIX = "cn_tag_"
PART_ATTR = "cn_part"
BEVEL_SETS = "cn_bevel_sets"
BEVEL_FACES = "cn_bevel_face"     # faces a bevel made: their edges shade smooth (see smooth_bevels)


def _recalculate_normals(me):
    """Point every face outward.

    The kernel gets the winding right on its own, but this is cheap and makes a wrong
    one impossible — and a solid that is inside out bevels outward and breaks booleans.
    """
    import bmesh
    if not me.polygons:
        return
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me)
    bm.free()


def set_uvs(layer, coords):
    """Write UVs, whichever spelling this Blender uses ('vector' in 5.x, 'uv' before)."""
    flat = np.ascontiguousarray(coords, np.float32).ravel()
    for holder, attr in ((getattr(layer, "uv", None), "vector"), (layer.data, "uv")):
        if holder is None:
            continue
        try:
            holder.foreach_set(attr, flat)
            return True
        except (AttributeError, TypeError, RuntimeError):
            continue
    return False


def get_uvs(layer, count):
    flat = np.empty(count * 2, np.float32)
    for holder, attr in ((getattr(layer, "uv", None), "vector"), (layer.data, "uv")):
        if holder is None:
            continue
        try:
            holder.foreach_get(attr, flat)
            return flat.reshape(-1, 2)
        except (AttributeError, TypeError, RuntimeError):
            continue
    return np.zeros((count, 2), np.float32)


def _edge_lookup(me):
    """(sorted keys, edge index per key) for finding edges by their two vertices."""
    n = len(me.vertices) + 1
    ev = np.empty(len(me.edges) * 2, np.int64)
    me.edges.foreach_get("vertices", ev)
    ev = np.sort(ev.reshape(-1, 2), axis=1)
    key = ev[:, 0] * n + ev[:, 1]
    order = np.argsort(key)
    return key[order], order, n


def _edges_for(pairs, lookup):
    keys, order, n = lookup
    if not pairs or not len(keys):
        return np.zeros(0, np.int64)
    p = np.array(sorted(pairs), np.int64).reshape(-1, 2)
    want = p[:, 0] * n + p[:, 1]
    pos = np.clip(np.searchsorted(keys, want), 0, len(keys) - 1)
    hit = keys[pos] == want
    return order[pos[hit]]


def _set_edge_bool(me, name, indices):
    attr = me.attributes.get(name) or me.attributes.new(name, 'BOOLEAN', 'EDGE')
    values = np.zeros(len(me.edges), bool)
    values[indices] = True
    attr.data.foreach_set("value", values)


def _get_attr(me, name, domain_len, dtype=bool):
    attr = me.attributes.get(name)
    values = np.zeros(domain_len, dtype)
    if attr is not None:
        attr.data.foreach_get("value", values)
    return values


def fill_mesh(me, solid, smooth=True, uv_name="UVMap", part_index=None):
    """Replace a mesh datablock's geometry with a Solid, in place: faces of every size,
    UVs on every face, sharp edges, named edges as attributes, and which part it is."""
    me.clear_geometry()
    if solid.empty:
        me.update()
        return me
    polygons = solid.polygons()
    me.from_pydata([tuple(v) for v in solid.verts.astype(float)], [], polygons)
    uv = solid.loop_uvs()
    if uv is not None and len(uv) == len(me.loops):
        layer = me.uv_layers.get(uv_name) or me.uv_layers.new(name=uv_name)
        set_uvs(layer, uv)
    elif solid.uvs is not None and len(solid.uvs) == len(solid.faces) and len(solid.faces):
        layer = me.uv_layers.get(uv_name) or me.uv_layers.new(name=uv_name)
        coords = np.zeros((len(me.loops), 2), np.float32)
        coords[:4 * len(solid.faces)] = solid.uvs.reshape(-1, 2)
        set_uvs(layer, coords)
    me.validate(verbose=False)
    if solids.is_closed(solid):
        # an open part (a sheet, a revolve with `cap no`) has no outside to point at: keep the
        # kernel's winding, which Shape to Nodes matches, rather than bmesh's guess
        _recalculate_normals(me)

    if smooth:
        me.shade_smooth()
    lookup = _edge_lookup(me)
    if solid.sharp:
        sharp = np.zeros(len(me.edges), bool)
        sharp[_edges_for(solid.sharp, lookup)] = True
        me.edges.foreach_set("use_edge_sharp", sharp)
    for name, pairs in solid.tags.items():
        _set_edge_bool(me, TAG_PREFIX + name, _edges_for(pairs, lookup))
    if part_index is not None:
        attr = me.attributes.get(PART_ATTR) or me.attributes.new(PART_ATTR, 'INT', 'FACE')
        attr.data.foreach_set("value", np.full(len(me.polygons), int(part_index), np.int32))
    me.update()
    return me


# ---- picking edges -------------------------------------------------------------------

def _first_loop_starts(me):
    """For every edge: the vertex it starts from as its first face winds round (-1 for none),
    which says which way the edge runs in that face."""
    loops_edge = np.empty(len(me.loops), np.int64)
    me.loops.foreach_get("edge_index", loops_edge)
    loops_vert = np.empty(len(me.loops), np.int64)
    me.loops.foreach_get("vertex_index", loops_vert)
    order = np.argsort(loops_edge, kind="stable")
    count = np.bincount(loops_edge, minlength=len(me.edges))
    starts = np.concatenate([[0], np.cumsum(count)[:-1]])
    out = np.full(len(me.edges), -1, np.int64)
    has = count >= 1
    out[has] = loops_vert[order[starts[has]]]
    return out


def _edge_faces(me):
    """For every edge: its two faces (-1 where it has fewer), and how many it has."""
    loops_edge = np.empty(len(me.loops), np.int64)
    me.loops.foreach_get("edge_index", loops_edge)
    sizes = np.empty(len(me.polygons), np.int64)
    me.polygons.foreach_get("loop_total", sizes)
    face_of = np.repeat(np.arange(len(sizes)), sizes)
    count = np.bincount(loops_edge, minlength=len(me.edges))
    order = np.argsort(loops_edge, kind="stable")
    first = np.full(len(me.edges), -1, np.int64)
    second = np.full(len(me.edges), -1, np.int64)
    starts = np.concatenate([[0], np.cumsum(count)[:-1]])
    has = count >= 1
    first[has] = face_of[order[starts[has]]]
    two = count >= 2
    second[two] = face_of[order[starts[two] + 1]]
    return first, second, count


def edge_selection(me, select, angle=30.0, part_modes=None, part_names=None):
    """Indices of the edges a bevel's names pick: of the edges where the surface turns by
    `angle` or more, the ones every name matches (names narrow, they never add). With no
    names: all of those edges, which is the old rule."""
    n_edges = len(me.edges)
    if not n_edges or not len(me.polygons):
        return np.zeros(0, np.int64)
    first, second, count = _edge_faces(me)
    manifold = count == 2
    normals = np.empty(len(me.polygons) * 3, np.float64)
    me.polygons.foreach_get("normal", normals)
    normals = normals.reshape(-1, 3)
    f1, f2 = np.where(manifold, first, 0), np.where(manifold, second, 0)
    n1, n2 = normals[f1], normals[f2]
    turn = np.degrees(np.arccos(np.clip(np.einsum("ij,ij->i", n1, n2), -1.0, 1.0)))
    turn[~manifold] = 0.0
    co = np.empty(len(me.vertices) * 3, np.float64)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    ev = np.empty(n_edges * 2, np.int64)
    me.edges.foreach_get("vertices", ev)
    ev = ev.reshape(-1, 2)
    direction = co[ev[:, 1]] - co[ev[:, 0]]
    direction /= np.maximum(np.linalg.norm(direction, axis=1, keepdims=True), 1e-12)

    # names only ever narrow down the real edges (turning by `angle` or more): the facets
    # of a curved wall turn a little at every edge and must never be bevelled
    real = manifold & (turn >= float(angle))
    creased = real
    keep = np.ones(n_edges, bool)
    names = [s for s in (select or []) if s != "all"]
    if not names:
        return np.nonzero(real)[0]
    parts = _get_attr(me, PART_ATTR, len(me.polygons), np.int32)
    p1, p2 = parts[f1], parts[f2]
    modes = part_modes or {}
    # A name given with `as` belongs to an edge of one part, so both its faces are that part's.
    # Blender 5.0's boolean also copies the name onto the new rim it cuts where another part
    # meets it (5.1 and newer don't); a rim has a face from each part, which rules it out.
    own = p1 == p2
    for name in names:
        if name == "sharp":
            pick = real
        elif name == "vertical":
            pick = real & (np.abs(direction[:, 2]) > math.cos(math.radians(10)))
        elif name == "horizontal":
            pick = real & (np.abs(direction[:, 2]) < math.sin(math.radians(10)))
        elif name == "top":
            pick = real & (np.maximum(n1[:, 2], n2[:, 2]) > 0.9)
        elif name == "bottom":
            pick = real & (np.minimum(n1[:, 2], n2[:, 2]) < -0.9)
        elif name in ("convex", "concave"):
            # which way the faces fold, from the edge as the first face winds round it: a
            # face's centre can sit on the wrong side when the face itself is concave (an L)
            start = _first_loop_starts(me)
            end = ev[:, 0] + ev[:, 1] - start
            run = co[end] - co[np.maximum(start, 0)]
            outward = np.einsum("ij,ij->i", np.cross(n1, n2), run) > 0
            pick = creased & (outward if name == "convex" else ~outward)
        elif name in ("cut", "join"):
            boundary = creased & (p1 != p2)
            cutting = np.array([modes.get(int(i), "add") != "add" for i in range(int(parts.max()) + 1)]) \
                if len(parts) else np.zeros(1, bool)
            either_cuts = cutting[p1] | cutting[p2]
            pick = boundary & (either_cuts if name == "cut" else ~either_cuts)
        elif part_names and name in part_names:
            # every edge touching that part's faces: its own corners and the rims it
            # meets others at (`bolts` = the bolt holes, `body top` = the body's top edges)
            ids = np.array(sorted(part_names[name]))
            pick = creased & (np.isin(p1, ids) | np.isin(p2, ids))
        elif name == "cap":
            # flat ends of parts that add; a cutter's end becomes a pocket floor, which
            # wants its own treatment (pick it with the cutter's name: `vents cap`)
            adding = np.array([modes.get(int(i), "add") == "add" for i in range(int(parts.max()) + 1)]) \
                if len(parts) else np.ones(1, bool)
            tagged = creased & own & _get_attr(me, TAG_PREFIX + name, n_edges, bool)
            pick = tagged & (adding[p1] & adding[p2])
            if any(n in (part_names or {}) for n in names):     # scoped by a part name: keep all
                pick = tagged
        else:
            pick = creased & own & _get_attr(me, TAG_PREFIX + name, n_edges, bool)
        keep &= pick
    return np.nonzero(keep)[0]


def apply_bevels(me, bevels, part_modes=None, part_names=None):
    """Bevel each set of edges in turn (baked, like `apply_bevel`). Every set is picked on
    the unbevelled mesh first, so one bevel doesn't change what the next one picks."""
    import bmesh
    bevels = [b for b in bevels if float(b.get("width", 0.0)) > 0]
    if not bevels:
        return me
    if len(bevels) > 30:
        raise ShapeError("more than 30 bevels: combine some of them")
    sets = np.zeros(len(me.edges), np.int32)
    picked = []
    for k, b in enumerate(bevels):
        idx = edge_selection(me, b.get("select"), b.get("angle", 30.0), part_modes, part_names)
        sets[idx] |= (1 << k)
        picked.append(len(idx))
    attr = me.attributes.get(BEVEL_SETS) or me.attributes.new(BEVEL_SETS, 'INT', 'EDGE')
    attr.data.foreach_set("value", sets)
    for k, b in enumerate(bevels):
        if not picked[k]:
            continue
        bm = bmesh.new()
        try:
            bm.from_mesh(me)
            layer = bm.edges.layers.int.get(BEVEL_SETS)
            # the face layer first: adding one later invalidates the faces the bevel returns
            faces_layer = bm.faces.layers.int.get(BEVEL_FACES) or bm.faces.layers.int.new(BEVEL_FACES)
            edges = [e for e in bm.edges if e[layer] & (1 << k) and len(e.link_faces) == 2]
            if edges:
                verts = list({v.index: v for e in edges for v in e.verts}.values())
                # no clamping: bmesh clamps every bevel in the mesh to what its shortest
                # neighbouring edge allows, so one sliver left by a boolean would quietly
                # thin all of them (the knob's 0.5 mm bevel came out about 0.03 mm). This is
                # also what Geometry Nodes' Mesh Bevel does, so Shape to Nodes matches.
                made = bmesh.ops.bevel(bm, geom=edges + verts,
                                       offset=float(b["width"]), offset_type='OFFSET',
                                       segments=int(b.get("segments", 2)),
                                       profile=float(b.get("shape", 0.5)),
                                       affect='EDGES', clamp_overlap=False, loop_slide=False)
                for face in made["faces"]:
                    face[faces_layer] = 1
            bm.to_mesh(me)
        except Exception as exc:
            where = f"line {b['line']}: " if b.get("line") else ""
            raise ShapeError(f"{where}the bevel failed ({exc}); try a smaller width") from None
        finally:
            bm.free()
    if BEVEL_SETS in me.attributes:
        me.attributes.remove(me.attributes[BEVEL_SETS])
    me.update()
    return me


def apply_bevel(me, options):
    """Round the sharp edges (every edge turning by `angle` or more), baked into the mesh."""
    return apply_bevels(me, [dict(options, select=options.get("select") or [])])


# ---- booleans ------------------------------------------------------------------------

def _temp_object(name, solid, smooth, part_index=None):
    """A throwaway object for the boolean modifier; `solid` may already be a mesh."""
    import bpy
    if isinstance(solid, bpy.types.Mesh):
        me = solid
    else:
        me = bpy.data.meshes.new(f"{name}_tmp")
        fill_mesh(me, solid, smooth, part_index=part_index)
    obj = bpy.data.objects.new(f"{name}_tmp", me)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def report_mesh(me):
    """The readout's measurements (`shapes.report.measure`) of a Blender mesh datablock, so a
    built object and a kernel Solid are measured by the same code."""
    co = np.empty(len(me.vertices) * 3, np.float64)
    me.vertices.foreach_get("co", co)
    loops = np.empty(len(me.loops), np.int64)
    me.loops.foreach_get("vertex_index", loops)
    sizes = np.empty(len(me.polygons), np.int64)
    me.polygons.foreach_get("loop_total", sizes)
    return shape_report.measure(co.reshape(-1, 3), loops, sizes)


def _measure_mesh(me):
    """(volume, (min corner, max corner)) of a mesh; (0, None) when it's empty."""
    import bmesh
    if not len(me.vertices):
        return 0.0, None
    bm = bmesh.new()
    try:
        bm.from_mesh(me)
        volume = abs(bm.calc_volume(signed=False))
    finally:
        bm.free()
    co = np.empty(len(me.vertices) * 3, np.float64)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    return volume, (co.min(axis=0), co.max(axis=0))


def _measure_solid(solid):
    if not len(solid.verts):
        return 0.0, None
    volume = abs(float(solids._signed_volume(solid))) / 6.0
    verts = np.asarray(solid.verts, np.float64)
    return volume, (verts.min(axis=0), verts.max(axis=0))


def bevel_tidy_distance(bevels):
    """How close two vertices may be before a finish bevel merges them: a quarter of the
    narrowest bevel (0 when there is none)."""
    widths = [float(b.get("width", 0.0)) for b in bevels if float(b.get("width", 0.0)) > 0]
    return min(widths) / 4.0 if widths else 0.0


def _weld_slivers(me, distance=1e-5):
    """Merge vertices a boolean left a hair apart (where two parts' seams line up), which
    otherwise become zero-length edges that the next boolean trips over."""
    import bmesh
    bm = bmesh.new()
    try:
        bm.from_mesh(me)
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=distance)
        bmesh.ops.dissolve_degenerate(bm, edges=bm.edges, dist=distance)
        bm.to_mesh(me)
    finally:
        bm.free()


def _tidy_flat(me, degrees=0.05):
    """Join faces a boolean split up but left in one plane (it triangulates around every
    hole it cuts). Only faces that are flat to within `degrees`, from the same part and
    with no seam or sharp edge between them, are merged, so nothing visible changes."""
    import bmesh
    bm = bmesh.new()
    try:
        bm.from_mesh(me)
        before = len(bm.faces)
        layer = bm.faces.layers.int.get(PART_ATTR)
        if layer is not None:
            # only merge across edges whose two faces came from the same part
            edges = [e for e in bm.edges if len(e.link_faces) == 2
                     and e.link_faces[0][layer] == e.link_faces[1][layer]]
        else:
            edges = list(bm.edges)
        # vertices too: a point left in the middle of a straight run goes (as Blender's
        # Decimate › Planar does, which is what Shape to Nodes adds after its tree)
        bmesh.ops.dissolve_limit(bm, angle_limit=math.radians(degrees), use_dissolve_boundaries=False,
                                 verts=list(bm.verts), edges=edges, delimit={'SEAM', 'SHARP', 'UV'})
        after = len(bm.faces)
        bm.to_mesh(me)
    finally:
        bm.free()
    return before - after


def check_boolean(operation, before, cutter, after):
    """Whether a boolean result is believable, from volumes and bounding boxes. Returns
    "" or what's wrong. (EXACT booleans on a solid that isn't closed, such as a sweep whose
    two end caps overlap, can return a fragment without complaining.)"""
    (v0, b0), (vc, bc), (v1, b1) = before, cutter, after
    if b1 is None:
        return "the result is empty"
    tol = 0.03 * max(v0, vc, 1e-12)
    size = float(np.max(np.maximum(b0[1], bc[1]) - np.minimum(b0[0], bc[0])))
    slack = 0.02 * size + 1e-6
    if operation == 'UNION':
        if v1 < max(v0, vc) - tol:
            return f"the result ({v1:.4g} m³) is smaller than one of the pieces ({max(v0, vc):.4g} m³)"
        want_lo, want_hi = np.minimum(b0[0], bc[0]), np.maximum(b0[1], bc[1])
        if np.any(b1[0] > want_lo + slack) or np.any(b1[1] < want_hi - slack):
            return "the result doesn't reach as far as its pieces do"
    elif operation == 'DIFFERENCE':
        if v1 < v0 - vc - tol:
            return (f"it removed more ({v0 - v1:.4g} m³) than the cutting part holds ({vc:.4g} m³)")
        if v1 > v0 + tol:
            return "cutting made it bigger"
        if np.any(b1[0] < b0[0] - slack) or np.any(b1[1] > b0[1] + slack):
            return "cutting made it reach further than before"
    elif operation == 'INTERSECT':
        if v1 > min(v0, vc) + tol:
            return "the overlap came out bigger than either piece"
    return ""


def _combine(parts, smooth, meshes=None, notes=None, union_adds=True):
    """Apply the parts' add / subtract / intersect using Blender's boolean solver.

    bmesh has no boolean operator, so this goes through the Boolean modifier on throwaway
    objects and reads the evaluated result back, one operation at a time, and checks each
    result: a boolean that silently returns garbage becomes an error naming the part.
    `meshes` (one per part, already carrying `cn_part` and any bevel) are used instead
    of building from the solids, and are consumed. Cuts that remove nothing and parts
    that add nothing are noted in `notes`, since they only cost time and geometry.
    """
    import bpy
    order = list(range(len(parts)))
    adds = [i for i in order if parts[i].mode == "add"]
    others = [i for i in order if parts[i].mode != "add"]
    if not adds:
        raise ShapeError("there is nothing to subtract from: give the shape a part that adds")

    def source(i):
        return meshes[i] if meshes is not None else parts[i].solid

    def volume_of(i):
        return _measure_mesh(meshes[i]) if meshes is not None else _measure_solid(parts[i].solid)

    # The adds are unioned rather than merely put together: parts usually overlap (a
    # thread into its shank), and a later cut through overlapping shells goes wrong.
    base = _temp_object("cn_shape", source(adds[0]), smooth, part_index=adds[0])
    temporary = [base]
    current = volume_of(adds[0])
    verbs = {'UNION': "adding", 'DIFFERENCE': "subtracting", 'INTERSECT': "intersecting with"}
    try:
        operations = ([(i, 'UNION') for i in adds[1:]] if union_adds else []) \
            + [(i, 'DIFFERENCE' if parts[i].mode == "subtract" else 'INTERSECT') for i in others]
        for i, operation in operations:
            part = parts[i]
            piece = volume_of(i)
            cutter = _temp_object(f"cn_{part.name}", source(i), smooth, part_index=i)
            temporary.append(cutter)
            mod = base.modifiers.new(f"bool_{part.name}", 'BOOLEAN')
            mod.operation = operation
            mod.object = cutter
            # EXACT, not MANIFOLD: Blender 5's Manifold solver refuses these solids
            # ("non-manifold inputs") even when every edge has exactly two faces —
            # the triangle fans at a lathe's poles seem to be enough to put it off.
            mod.solver = 'EXACT'
            # deliberately not hidden: a hidden object is left out of the depsgraph, and
            # then the boolean has nothing to cut with
            depsgraph = bpy.context.evaluated_depsgraph_get()
            depsgraph.update()
            result = bpy.data.meshes.new_from_object(base.evaluated_get(depsgraph))
            _weld_slivers(result)
            base.modifiers.remove(mod)
            old, base.data = base.data, result
            if old.users == 0:
                bpy.data.meshes.remove(old)
            after = _measure_mesh(result)
            problem = check_boolean(operation, current, piece, after)
            if problem:
                raise ShapeError(
                    f"part '{part.name}': {verbs[operation]} it went wrong ({problem}). This usually "
                    "means one of the solids isn't closed, e.g. a profile that crosses itself or "
                    "two parts that only touch along a face")
            if notes is not None and after[1] is not None:
                change = abs(after[0] - current[0])
                if operation == 'DIFFERENCE' and change < 1e-6 * max(current[0], 1e-12):
                    notes.append(("warn", f"part '{part.name}' cuts nothing: it removes no material"))
                elif operation == 'UNION' and change < 1e-6 * max(piece[0], 1e-12):
                    notes.append(("warn", f"part '{part.name}' adds nothing: it is hidden inside the others"))
            current = after
            temporary.remove(cutter)
            data = cutter.data
            bpy.data.objects.remove(cutter, do_unlink=True)
            if data.users == 0:
                bpy.data.meshes.remove(data)
        final = base.data
        base.data = bpy.data.meshes.new("cn_shape_empty")
        return final
    finally:
        for obj in temporary:
            data = obj.data
            bpy.data.objects.remove(obj, do_unlink=True)
            if data.users == 0:
                bpy.data.meshes.remove(data)


def _join_meshes(meshes, target):
    """Put several meshes into `target` as they are (no boolean), keeping attributes."""
    import bmesh
    bm = bmesh.new()
    try:
        for m in meshes:
            bm.from_mesh(m)
        bm.to_mesh(target)
    finally:
        bm.free()
    return target


def _copy_into(source, target):
    """Replace `target`'s geometry, attributes and UVs with `source`'s."""
    return _join_meshes([source], target)


def build_into(me, source, values=None, smooth=True, report=None):
    """The whole pipeline: parse, build the parts, cut them, bevel, into `me`.

    Built in a scratch mesh and copied into `me` only when every step has worked, so a
    mistake leaves the last good model in place. Pass a dict as `report` to get the
    readout, the checks and timings back."""
    import bpy
    t0 = time.perf_counter()
    shape = parse(source)
    parts = shape.build_parts(values or {})
    options = shape.finish_options(values or {})
    t_kernel = time.perf_counter() - t0
    if options.get("smooth"):
        smooth = True
    notes = shape_contact.refine(parts, list(shape_report.lint_parts(parts)))
    notes += [("info", f"line {ln}: {msg}") for ln, msg in shape.info.get("notes", [])]
    part_modes = {i: p.mode for i, p in enumerate(parts)}
    part_names = {}
    for i, p in enumerate(parts):
        part_names.setdefault(p.name, set()).add(i)
    bevels = options.get("bevels", [])
    needs_union = any(s == "join" or (s in part_names and any(parts[i].mode == "add" for i in part_names[s]))
                      for b in bevels for s in b.get("select", []))

    work = bpy.data.meshes.new("cn_shape_work")
    meshes = []
    try:
        for i, part in enumerate(parts):
            pm = bpy.data.meshes.new(f"cn_part_{part.name}")
            meshes.append(pm)
            fill_mesh(pm, part.solid, smooth, part_index=i)
            if part.bevels:                  # a per-part bevel, before anything is cut
                apply_bevels(pm, part.bevels)
        merged_flat = 0
        if any(p.mode != "add" for p in parts) or (needs_union and len(parts) > 1):
            combined = _combine(parts, smooth, meshes=meshes, notes=notes)
            merged_flat = _tidy_flat(combined)
            _copy_into(combined, work)
            bpy.data.meshes.remove(combined)
        else:
            _join_meshes(meshes, work)
        if bevels:
            # tidy first: an edge a boolean left shorter than a quarter of the narrowest
            # bevel would only make that bevel overlap itself
            tidy = bevel_tidy_distance(bevels)
            if tidy:
                _weld_slivers(work, tidy)
            apply_bevels(work, bevels, part_modes, part_names)
        if smooth:
            work.shade_smooth()
            # A boolean throws away some of the sharp edges we marked, so a hex head would
            # come back shaded as a blob. Re-mark by angle: smooth along curves, crisp at corners.
            mark_sharp_by_angle(work, options.get("sharp_angle", 30.0))
            smooth_bevels(work)
            if options.get("normals", "weighted") == "weighted":
                weighted_normals(work)
        work.update()
        _copy_into(work, me)
        looks = shape_looks.apply(me, parts, _shape_name(me))
        me.update()
    finally:
        for m in meshes:
            try:                             # a boolean may already have used it up
                if m.users == 0:
                    bpy.data.meshes.remove(m)
            except ReferenceError:
                pass
        bpy.data.meshes.remove(work)

    if report is not None:
        m = report_mesh(me)
        report.update(measure=m, notes=notes, detail=shape.info.get("detail"),
                      chosen=shape.info.get("chosen", []), merged_flat=merged_flat,
                      kernel_ms=t_kernel * 1000, total_ms=(time.perf_counter() - t0) * 1000)
        report["line"] = shape_report.line(m, ms=report["total_ms"])
        report["looks"] = looks
    return me


def _shape_name(me):
    """The shape's name for its part materials: its mesh's, without CodeNodes' prefixes."""
    name = me.name
    for prefix in ("CN · ", "CN "):
        if name.startswith(prefix):
            name = name[len(prefix):]
    return name


def weighted_normals(me, weight=50):
    """Face-area weighted normals, the usual hard-surface fix: a big flat face keeps its
    own normal right to its edge, and the narrow bevel strips beside it take the bend, so
    flat faces don't show smudges where a bevel or a hole tilts their vertex normals.
    Stored as custom normals, so they survive export (glTF, FBX)."""
    import bpy
    if not me.polygons:
        return me
    obj = bpy.data.objects.new("cn_normals_tmp", me)
    bpy.context.scene.collection.objects.link(obj)
    try:
        mod = obj.modifiers.new("cn_weighted", 'WEIGHTED_NORMAL')
        mod.mode = 'FACE_AREA'
        mod.weight = int(weight)
        mod.keep_sharp = True
        depsgraph = bpy.context.evaluated_depsgraph_get()
        depsgraph.update()
        result = bpy.data.meshes.new_from_object(obj.evaluated_get(depsgraph))
    finally:
        bpy.data.objects.remove(obj, do_unlink=True)
    try:
        _copy_into(result, me)
    finally:
        bpy.data.meshes.remove(result)
    return me


def smooth_bevels(me):
    """Every edge of a face a bevel made shades smooth, whatever its angle: the strips are
    there to catch light as one curve (with weighted normals keeping the flat faces beside
    them flat). Without this a strip inherits the sharp corner it replaced and shows facets."""
    attr = me.attributes.get(BEVEL_FACES)
    if attr is None:
        return me
    made = np.zeros(len(me.polygons), np.int32)
    attr.data.foreach_get("value", made)
    if made.any():
        first, second, count = _edge_faces(me)
        touch = ((first >= 0) & (made[np.maximum(first, 0)] > 0)) | ((second >= 0) & (made[np.maximum(second, 0)] > 0))
        sharp = np.zeros(len(me.edges), bool)
        me.edges.foreach_get("use_edge_sharp", sharp)
        me.edges.foreach_set("use_edge_sharp", sharp & ~touch)
    me.attributes.remove(me.attributes[BEVEL_FACES])
    return me


def mark_sharp_by_angle(me, degrees=30.0):
    """Mark every edge where the surface really turns, so curves stay smooth and
    corners stay crisp."""
    import bmesh
    if not me.polygons:
        return me
    limit = math.radians(float(degrees))
    bm = bmesh.new()
    bm.from_mesh(me)
    for edge in bm.edges:
        if len(edge.link_faces) == 2 and edge.calc_face_angle(0.0) >= limit:
            edge.smooth = False
    bm.to_mesh(me)
    bm.free()
    return me


def _copy_mesh(source, target):
    """Copy a mesh's geometry, UVs and attributes into another (kept for callers)."""
    return _copy_into(source, target)


def _solid_from_mesh(me):
    """A Blender mesh back into a Solid, so a bevelled part can still be cut with."""
    verts = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", verts)
    quads, tris, ngons = [], [], []
    for poly in me.polygons:
        idx = tuple(poly.vertices)
        (quads if len(idx) == 4 else tris if len(idx) == 3 else ngons).append(idx)
    sharp = set()
    for edge in me.edges:
        if edge.use_edge_sharp:
            a, b = edge.vertices
            sharp.add((a, b) if a < b else (b, a))
    return solids.Solid(verts.reshape(-1, 3),
                        np.array(quads, np.int32).reshape(-1, 4) if quads else np.zeros((0, 4), np.int32),
                        None, sharp,
                        np.array(tris, np.int32).reshape(-1, 3) if tris else np.zeros((0, 3), np.int32),
                        ngons)


def profiles_to_curve(source, values=None, name="Profile"):
    """Every profile in a description as a Blender curve, laid out in the XZ plane.

    A lathe profile drawn as a curve is much easier to judge by eye than a column of
    numbers, and it can be reshaped by hand to work out what the maths should say.
    """
    import bpy
    shape = parse(source)
    scope = shape.values(values or {})
    from .shapes import language
    plan, tolerance = shape._resolution()[:2]
    res = language._Resolution("use", tolerance, plan) if tolerance is not None else None
    data = bpy.data.curves.new(name, 'CURVE')
    data.dimensions = '3D'
    found = 0
    for part_name, _mode, ops in shape.parts:
        for word, rest, _line in ops:
            if word != "profile":
                continue
            profile = language._build_profile(rest, scope, res)
            points, _sharp = profile.finish()
            spline = data.splines.new('POLY')
            spline.points.add(len(points) - 1)
            flat = np.zeros((len(points), 4), np.float32)
            flat[:, 0] = points[:, 0]           # profile x  -> world x (the radius)
            flat[:, 2] = points[:, 1]           # profile y  -> world z (up)
            flat[:, 3] = 1.0
            spline.points.foreach_set("co", flat.ravel())
            spline.use_cyclic_u = profile.closed
            found += 1
    if not found:
        bpy.data.curves.remove(data)
        raise ShapeError("this description has no profile to draw")
    obj = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(obj)
    return obj, found


def build(source, values=None):
    """Text -> Solid, adding every part. Booleans and bevels need Blender: see build_into."""
    return parse(source).build(values or {})


def params_of(source):
    """The sliders a shape declares, as (name, default, min, max)."""
    return parse(source).params


def mesh_stats(me):
    """What ended up in Blender, after any booleans and bevels."""
    m = report_mesh(me)
    sharp = np.zeros(len(me.edges), bool)
    if len(me.edges):
        me.edges.foreach_get("use_edge_sharp", sharp)
    return {"verts": m["verts"], "faces": m["faces"], "quads": m["quads"],
            "tris": m["tris"], "ngons": m["ngons"], "sharp_edges": int(sharp.sum()),
            "closed": m["closed"], "genus": m["genus"], "pieces": m["pieces"],
            "size": [round(float(v), 4) for v in m["size"]]}


def stats(solid):
    size = (solid.verts.max(axis=0) - solid.verts.min(axis=0)) if len(solid.verts) else np.zeros(3)
    return {"verts": len(solid.verts), "quads": len(solid.faces), "tris": len(solid.tris),
            "ngons": len(solid.ngons), "sharp_edges": len(solid.sharp),
            "size": [round(float(v), 4) for v in size]}


__all__ = ["fill_mesh", "build", "params_of", "stats", "ShapeError", "build_into", "edge_selection"]
