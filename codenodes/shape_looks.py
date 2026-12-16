# SPDX-License-Identifier: GPL-3.0-or-later
"""A Code Shape's `color`, `roughness` and `metal` lines as Blender materials, one per part.

The shape language says how each part looks; Blender used to show the whole shape in one
material. Now a part that says how it looks gets a material of its own, named
"<shape> · <part>", and its faces use it. Slot 0 stays the object's own material, for the parts
that don't say, and is what `material(objects=[shape])` sets. A colour written as maths of x, y
and z is different from place to place: it goes into a colour attribute (`cn_look`) that the
part's material reads.
"""
import numpy as np

from .shapes.export import _USES_PLACE, _look_at, DEFAULT_ROUGHNESS, DEFAULT_METAL

LOOK_ATTR = "cn_look"
SEP = " · "


def _material(name, colour, varies, roughness, metal):
    import bpy
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    mat["codenodes_part_look"] = True
    if not getattr(mat, "use_nodes", True):
        mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    bsdf = next((n for n in nodes if n.type == 'BSDF_PRINCIPLED'), None)
    if bsdf is None:
        bsdf = nodes.new("ShaderNodeBsdfPrincipled")
        out = next((n for n in nodes if n.type == 'OUTPUT_MATERIAL'), None) or nodes.new("ShaderNodeOutputMaterial")
        links.new(bsdf.outputs[0], out.inputs[0])
    attr = nodes.get("CN look")
    if varies:
        if attr is None:
            attr = nodes.new("ShaderNodeAttribute")
            attr.name = attr.label = "CN look"
        attr.attribute_name = LOOK_ATTR
        links.new(attr.outputs["Color"], bsdf.inputs["Base Color"])
    elif attr is not None:
        nodes.remove(attr)
    bsdf.inputs["Base Color"].default_value = (*colour, 1.0)
    bsdf.inputs["Roughness"].default_value = float(roughness)
    bsdf.inputs["Metallic"].default_value = float(metal)
    mat.diffuse_color = (*colour, 1.0)
    mat.roughness, mat.metallic = float(roughness), float(metal)
    return mat


def apply(me, parts, prefix):
    """Give `me` (a built shape, its faces marked with their part) a material per part that says
    how it looks. Answers the material names, by part; nothing changes when no part says."""
    from .shape_build import PART_ATTR
    looked = [i for i, p in enumerate(parts) if any(k in p.look for k in ("color", "roughness", "metal"))]
    stale = [i for i, m in enumerate(me.materials) if i and m is not None and m.get("codenodes_part_look")]
    if not looked and not stale:
        return {}
    n = len(me.polygons)
    owner = np.zeros(n, np.int32)
    attr = me.attributes.get(PART_ATTR)
    if attr is not None and attr.domain == 'FACE' and n:
        attr.data.foreach_get("value", owner)
    verts = np.empty(len(me.vertices) * 3, np.float64)
    me.vertices.foreach_get("co", verts)
    verts = verts.reshape(-1, 3)
    starts = np.empty(n, np.int32)
    me.polygons.foreach_get("loop_start", starts)
    totals = np.empty(n, np.int32)
    me.polygons.foreach_get("loop_total", totals)
    corner_vert = np.empty(len(me.loops), np.int32)
    me.loops.foreach_get("vertex_index", corner_vert)

    keep = me.materials[0] if len(me.materials) else None
    while len(me.materials):
        me.materials.pop()
    me.materials.append(keep)
    index = np.zeros(n, np.int32)
    colours = None
    names = {}
    for i in looked:
        part = parts[i]
        faces = np.nonzero(owner == i)[0]
        if not len(faces):
            continue
        corners = np.concatenate([np.arange(starts[f], starts[f] + totals[f]) for f in faces])
        points = verts[corner_vert[corners]]
        colour = _look_at(part, "color", points)
        varies = colour is not None and any(_USES_PLACE.search(t) for t in part.look["color"])
        if varies:
            if colours is None:
                colours = np.ones((len(me.loops), 4), np.float32)
            colours[corners, :3] = colour
        centre = points.mean(axis=0, keepdims=True)
        mean = colour.mean(axis=0) if colour is not None else np.array([0.8, 0.8, 0.8])
        rough = _look_at(part, "roughness", centre)
        metal = _look_at(part, "metal", centre)
        name = f"{prefix}{SEP}{part.name}"
        mat = _material(name, [float(c) for c in mean], varies,
                        DEFAULT_ROUGHNESS if rough is None else float(rough[0]),
                        DEFAULT_METAL if metal is None else float(metal[0]))
        slot = next((k for k, m in enumerate(me.materials) if m == mat), None)
        if slot is None:
            me.materials.append(mat)
            slot = len(me.materials) - 1
        index[faces] = slot
        names[part.name] = mat.name
    me.polygons.foreach_set("material_index", index)
    old = me.attributes.get(LOOK_ATTR)
    if old is not None:
        me.attributes.remove(old)
    if colours is not None:
        layer = me.color_attributes.new(LOOK_ATTR, 'FLOAT_COLOR', 'CORNER')
        layer.data.foreach_set("color", colours.ravel())
    me.update()
    return names
