"""Nodes to Code: a Geometry Nodes tree exported as JavaScript that builds the same thing.

    report = tocode.export(obj, "out/terrain.js")       # the object's Geometry Nodes modifier

writes a module with build(params) (the tree, run in JavaScript), and where the tree ends in
nodes that only move vertices, a GPU form (a vertex shader with the sliders as uniforms).
The runtime it imports is copied next to it. A tree that uses nodes this can't write yet is
exported frozen: the same module shape around the mesh Blender built, and the report says
which node stopped it.

The compiler itself (compiler.py, nodes.py, generate.py) needs no Blender; this file is the
part that reads a tree and what it reaches for out of a .blend.
"""

from __future__ import annotations

import os
import shutil

from .compiler import Assets, Unsupported
from .generate import RUNTIME_DIR, RUNTIME_FILES, frozen, generate

__all__ = ["export", "coverage", "generate", "frozen", "write_page", "Unsupported"]

THREE_URL = "https://cdn.jsdelivr.net/npm/three@0.180.0/build/three.module.js"


def _decompose(matrix):
    loc, rot, scale = matrix.decompose()
    return list(loc), [rot.w, rot.x, rot.y, rot.z], list(scale)


class BlenderAssets(Assets):
    """What a tree reaches for outside itself, read from the open .blend."""

    def __init__(self, obj=None, modifier=None):
        self.obj, self.modifier = obj, modifier

    def _evaluated(self, obj):
        import bpy
        depsgraph = bpy.context.evaluated_depsgraph_get()
        depsgraph.update()
        return obj.evaluated_get(depsgraph)

    def object(self, name, relative=False):
        import bpy
        from mathutils import Matrix
        from . import ir
        obj = bpy.data.objects.get(name)
        if obj is None:
            return None
        matrix = obj.matrix_world.copy()
        if relative and self.obj is not None:
            matrix = self.obj.matrix_world.inverted() @ matrix
        loc, rot, scale = _decompose(matrix if relative else obj.matrix_world)
        out = {"location": loc, "rotation": rot, "scale": scale, "mesh": None}
        evaluated = self._evaluated(obj)
        geometry = evaluated.evaluated_geometry()
        if geometry.curves is not None and len(geometry.curves.curves):
            out["unsupported"] = "a curve"
            return out
        if geometry.mesh is not None and len(geometry.mesh.vertices):
            out["mesh"] = ir.mesh_data(geometry.mesh, matrix if relative else Matrix.Identity(4))
        return out

    def matrix(self):
        return _flat(self.obj.matrix_world) if self.obj is not None else None

    def collection(self, name, relative=False, separate=False, reset=False):
        """What Blender's Collection Info gives for a collection, as an instance tree.

        Each item is {name, matrix, mesh} for an object, or {name, matrix, children} for a
        child collection (or an empty that instances one), whose children are items in the
        child's own space. The rules follow Blender's node: with Separate Children each direct
        child, object or collection, is one instance, sorted by name; without it the whole
        collection is one instance. A child collection stays one piece, as it does in Blender.
        """
        import bpy
        from mathutils import Matrix, Vector
        coll = bpy.data.collections.get(name)
        if coll is None:
            return None
        self_inv = (self.obj.matrix_world.inverted() if relative and self.obj is not None
                    else Matrix.Identity(4))
        offset = Vector(coll.instance_offset)
        if separate:
            items = []
            for child in coll.children:
                if reset:
                    matrix = Matrix.Identity(4)
                elif relative:
                    matrix = self_inv @ Matrix.Translation(child.instance_offset)
                else:
                    matrix = Matrix.Translation(Vector(child.instance_offset) - offset)
                items.append(self._collection_item(child, matrix, set()))
            for obj in coll.objects:
                if reset:
                    matrix = Matrix.Identity(4)
                elif relative:
                    matrix = self_inv @ obj.matrix_world
                else:
                    matrix = Matrix.Translation(-offset) @ obj.matrix_world
                items.append(self._object_item(obj, matrix, set()))
            items.sort(key=lambda item: _natural(item["name"]))
            return items
        matrix = self_inv @ Matrix.Translation(offset) if relative else Matrix.Identity(4)
        return [self._collection_item(coll, matrix, set())]

    def _collection_item(self, coll, matrix, seen):
        """A collection as one instance: its child collections, then its objects (Blender's order)."""
        from mathutils import Matrix, Vector
        item = {"name": coll.name, "matrix": _flat(matrix), "children": []}
        if coll.name in seen:
            item["unsupported"] = "a collection that instances itself"
            return item
        seen = seen | {coll.name}
        offset = Vector(coll.instance_offset)
        for child in coll.children:
            local = Matrix.Translation(Vector(child.instance_offset) - offset)
            item["children"].append(self._collection_item(child, local, seen))
        for obj in coll.objects:
            item["children"].append(self._object_item(obj, Matrix.Translation(-offset) @ obj.matrix_world, seen))
        return item

    def _object_item(self, obj, matrix, seen):
        """An object as one instance: its evaluated mesh, or the collection an empty instances."""
        from mathutils import Matrix, Vector
        from . import ir
        if obj.type == "EMPTY":
            inst = obj.instance_collection if obj.instance_type == "COLLECTION" else None
            if inst is None:
                return {"name": obj.name, "matrix": _flat(matrix), "mesh": None}
            local = matrix @ Matrix.Translation(-Vector(inst.instance_offset))
            item = self._collection_item(inst, local, seen)
            item["name"] = obj.name
            return item
        entry = {"name": obj.name, "mesh": None, "matrix": _flat(matrix)}
        geometry = self._evaluated(obj).evaluated_geometry()
        if geometry.curves is not None and len(geometry.curves.curves):
            entry["unsupported"] = "a curve"
        elif geometry.mesh is not None and len(geometry.mesh.vertices):
            entry["mesh"] = ir.mesh_data(geometry.mesh, Matrix.Identity(4))
        return entry

    def material(self, name):
        import bpy
        from . import ir
        mat = bpy.data.materials.get(name)
        return ir.material_data(mat) if mat else super().material(name)

    def code_chain(self, source):
        """A CodeNodes code node's chain, composed into one program, as Blender runs it."""
        import bpy
        from mathutils import Matrix
        from . import ir
        from ... import links, sdf_code
        obj = bpy.data.objects.get(source or "")
        if obj is None or getattr(obj, "codenodes", None) is None:
            return {"error": f"the code node's code object '{source}' is missing"}
        kind = obj.codenodes.kind
        if kind == 'SHAPE':
            geometry = self._evaluated(obj).evaluated_geometry()
            if geometry.mesh is None or not len(geometry.mesh.vertices):
                return {"kind": kind, "mesh": None}
            return {"kind": kind, "mesh": ir.mesh_data(geometry.mesh, Matrix.Identity(4))}
        # the pipeline that ends at this node: a head alone, or a head and its stages
        head, names = None, [obj.name]
        for name, info in links.CHAINS.items():
            chain = [info.get("source", name)] + list(info.get("stages", []))
            if chain[-1] == obj.name:
                head, names = bpy.data.objects.get(name), chain
                break
        if head is None:
            if obj.codenodes.kind == 'STAGE' and obj.name in links.STAGE_HEADS:
                return {"error": f"the stage '{source}' isn't the end of a chain that Nodes to Code can follow"}
            head = obj
        ekind = links.ekind(head)
        if ekind != 'DEFORM':
            what = {"MESH": "a GPU Surface (a surface found on the GPU from a distance function)",
                    "PARTICLES": "GPU particles", "VOLUME": "a volume"}.get(ekind, f"a {str(ekind).lower()} code node")
            return {"error": f"{what} can't be written as code yet: web_live puts it on a page that runs it live",
                    "kind": ekind}
        try:
            comp, values = links.composite(head)
        except Exception as exc:
            return {"error": f"the code node's code doesn't compile: {exc}"}
        by_key = {key: (node, label) for node, label, key in comp.slots}
        params = []
        for p in sdf_code.parse_params(comp.source):
            node, label = by_key.get(p.name, (None, None))
            params.append({"key": p.name, "node": node, "name": label, "default": float(p.default),
                           "min": p.min, "max": p.max, "value": float(values.get(p.name, p.default))})
        scene = bpy.context.scene
        fps = scene.render.fps / (scene.render.fps_base or 1.0)
        from ... import deform
        from ...particles import NOISE_PRELUDE
        prelude = sdf_code.PRELUDE + NOISE_PRELUDE + deform.VERTEX_PRELUDE
        return {"kind": ekind, "names": names, "source": comp.source, "params": params, "prelude": prelude,
                "time": (scene.frame_current - scene.frame_start) / fps, "frame": scene.frame_current,
                "fps": fps}

    def own_geometry(self):
        """The mesh that goes into the modifier: the object with this modifier and every
        one after it switched off."""
        from . import ir
        obj = self.obj
        if obj is None or obj.type != 'MESH':
            return None
        later, seen = [], False
        for mod in obj.modifiers:
            seen = seen or mod == self.modifier
            if seen and mod.show_viewport:
                later.append(mod)
        for mod in later:
            mod.show_viewport = False
        try:
            evaluated = self._evaluated(obj)
            mesh = evaluated.to_mesh()
            data = ir.mesh_data(mesh)
            evaluated.to_mesh_clear()
        finally:
            for mod in later:
                mod.show_viewport = True
        return data


def realized_mesh(obj):
    """Everything an object's modifiers make, instances included, as one mesh's data."""
    import bpy
    import numpy as np
    from . import ir
    depsgraph = bpy.context.evaluated_depsgraph_get()
    depsgraph.update()
    evaluated = obj.evaluated_get(depsgraph)
    inverse = obj.matrix_world.inverted()
    parts, materials = [], []
    for inst in depsgraph.object_instances:
        source = inst.object
        if not (source.original == obj or (inst.is_instance and inst.parent and inst.parent.original == obj)):
            continue
        if source.type not in ('MESH', 'CURVE', 'SURFACE', 'FONT', 'META'):
            continue
        try:
            mesh = source.to_mesh()
        except RuntimeError:
            continue
        if mesh is None or not len(mesh.polygons):
            source.to_mesh_clear()
            continue
        data = ir.mesh_data(mesh, inverse @ inst.matrix_world)
        remap = []
        for name in data["materials"] or [""]:
            if name not in materials:
                materials.append(name)
            remap.append(materials.index(name))
        if not data["materials"]:
            data["materialIndex"][:] = remap[0]
        else:
            data["materialIndex"] = np.array(remap, np.int32)[np.clip(data["materialIndex"], 0, len(remap) - 1)]
        parts.append(data)
        source.to_mesh_clear()
    del evaluated
    if not parts:
        return {"positions": np.zeros(0, np.float32), "faceOffsets": np.zeros(1, np.int32),
                "cornerVerts": np.zeros(0, np.int32), "sharp": np.zeros(0, np.uint8),
                "materialIndex": np.zeros(0, np.int32), "materials": []}, []
    vert_base = np.cumsum([0] + [len(p["positions"]) // 3 for p in parts])
    corner_base = np.cumsum([0] + [len(p["cornerVerts"]) for p in parts])
    out = {
        "positions": np.concatenate([p["positions"] for p in parts]),
        "cornerVerts": np.concatenate([p["cornerVerts"] + vert_base[i] for i, p in enumerate(parts)]).astype(np.int32),
        "faceOffsets": np.concatenate([p["faceOffsets"][:-1] + corner_base[i] for i, p in enumerate(parts)]
                                      + [[corner_base[-1]]]).astype(np.int32),
        "sharp": np.concatenate([p["sharp"] for p in parts]),
        "materialIndex": np.concatenate([p["materialIndex"] for p in parts]).astype(np.int32),
        "materials": materials,
    }
    return out, materials


def _find_modifier(obj, modifier=None):
    mods = [m for m in obj.modifiers if m.type == 'NODES' and m.node_group is not None]
    if modifier is not None:
        mods = [m for m in mods if m.name == modifier or m == modifier]
    return mods[-1] if mods else None


def copy_runtime(folder):
    for name in RUNTIME_FILES:
        src = os.path.join(RUNTIME_DIR, name)
        if os.path.exists(src):
            shutil.copyfile(src, os.path.join(folder, name))


def coverage(tree):
    """Which of a tree's nodes Nodes to Code has no handler for. A rough answer: a node on
    a branch that never runs doesn't stop an export, and this counts it anyway."""
    from . import ir, nodes
    data = ir.read(tree)
    missing = {}
    for group in [data] + list(data.get("groups", {}).values()):
        for node in group["nodes"].values():
            kind = node["type"]
            if kind in nodes.HANDLERS or node.get("group") or kind in ("NodeGroupInput", "NodeGroupOutput"):
                continue
            missing[kind] = missing.get(kind, 0) + 1
    return {"nodes": sum(len(g["nodes"]) for g in [data] + list(data.get("groups", {}).values())),
            "missing": [{"type": k, "name": nodes.label(k), "count": n} for k, n in sorted(missing.items())]}


def export(target, path, modifier=None, gpu=True, freeze_unsupported=True, runtime=True):
    """Write `target` (an object with a Geometry Nodes modifier, or a node tree) as a
    JavaScript module at `path`. Answers a report: {"ok", "live", "gpu", "reason", ...}."""
    import bpy
    from . import ir
    obj, mod, tree, values = None, None, target, {}
    if isinstance(target, bpy.types.Object):
        obj = target
        mod = _find_modifier(obj, modifier)
        if mod is None:
            return {"ok": False, "error": f"'{obj.name}' has no Geometry Nodes modifier"}
        tree = mod.node_group
        values = ir.modifier_values(obj, mod)
    path = os.path.abspath(path)
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    assets = BlenderAssets(obj, mod)
    data = ir.read(tree)
    report = {"ok": True, "path": path, "tree": tree.name}
    try:
        made = generate(data, assets, values, want_gpu=gpu)
        text = made["js"]
        report.update(made["report"])
    except Unsupported as exc:
        where = f" (node '{exc.node}')" if exc.node else ""
        reason = f"{exc.reason}{where}"
        if obj is None or not freeze_unsupported:
            return {"ok": False, "error": reason, "node": exc.node, "node_type": exc.node_type,
                    "missing": coverage(tree)["missing"]}
        mesh, names = realized_mesh(obj)
        text = frozen(tree.name, mesh, [assets.material(n) for n in names if n], reason, matrix=assets.matrix())
        report.update({"live": False, "reason": reason, "node": exc.node,
                       "node_type": exc.node_type, "gpu": {"available": False, "reason": "the tree is frozen"},
                       "missing": coverage(tree)["missing"],
                       "faces": int(len(mesh["faceOffsets"]) - 1)})
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    if runtime:
        copy_runtime(folder)
    report["bytes"] = len(text.encode("utf-8"))
    return report


def write_page(path, module, title="Nodes to Code", three=THREE_URL):
    """A page next to an exported module that shows it with three.js: sliders for the tree's
    inputs, the GPU form, levels of detail, meshlets and collision shapes to switch between."""
    with open(os.path.join(RUNTIME_DIR, "viewer.html"), encoding="utf-8") as f:
        text = f.read()
    text = text.replace("__TITLE__", title).replace("__MODULE__", module).replace("__THREE__", three)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def _flat(matrix):
    """A 4x4 matrix as 16 floats, column by column (the order three.js and the runtime use)."""
    return [matrix[r][c] for c in range(4) for r in range(4)]


def _natural(name):
    """Blender's natural, case-blind name order (BLI_strcasecmp_natural): 'Tree 2' before 'Tree 10'."""
    import re
    return [(0, int(part), "") if part.isdigit() else (1, 0, part.lower())
            for part in re.split(r"(\d+)", name) if part]
