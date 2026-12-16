"""A Geometry Nodes tree read in full, as plain data the compiler works from.

serialize.read() leaves out whatever a fresh node would have anyway, which is right for
rebuilding a tree and wrong for compiling one. This reads every enabled socket with its
value and where it is linked from, with reroutes and muted nodes already followed, so the
compiler sees only nodes that do something.

    {"name", "inputs": [...], "outputs": [...], "nodes": {name: node}, "groups": {name: tree}}

A node:   {"type", "props", "items", "inputs": [socket], "outputs": [socket], "group"}
A socket: {"id", "name", "type", "value", "links": [[node, socket id], ...], "multi"}
"""

from __future__ import annotations

import bpy

from .. import serialize
from ... import mod_inputs

SKIP = {"NodeFrame", "NodeReroute", "NodeGroupInput", "NodeGroupOutput"}


def _plain(value):
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if serialize._datablock(value):
        return {"datablock": value.name, "kind": type(value).__name__}
    try:
        return [_plain(v) for v in value]
    except TypeError:
        if hasattr(value, "to_euler") and hasattr(value, "w"):
            return [value.w, value.x, value.y, value.z]
        return str(value)


def _value(socket):
    if not hasattr(socket, "default_value"):
        return None
    value = socket.default_value
    if socket.type == 'ROTATION':                       # an Euler; the compiler wants radians XYZ
        return [value[0], value[1], value[2]]
    return _plain(value)


def _source(socket, seen=None):
    """Where an output socket's value really comes from: through reroutes and muted nodes.
    Returns (node, output socket) or None when the chain ends unconnected."""
    node = socket.node
    seen = seen or set()
    if (node.name, socket.identifier) in seen:
        return None
    seen.add((node.name, socket.identifier))
    if node.bl_idname == 'NodeReroute':
        links = [l for l in node.inputs[0].links if l.is_valid and not l.is_muted]
        return _source(links[0].from_socket, seen) if links else None
    if node.mute:
        for inner in node.internal_links:
            if inner.to_socket.identifier == socket.identifier and inner.to_socket.is_output:
                links = [l for l in inner.from_socket.links if l.is_valid and not l.is_muted]
                if links:
                    return _source(links[0].from_socket, seen)
                return ("__value__", inner.from_socket)
        return None
    return (node, socket)


def _socket(socket, is_input):
    entry = {"id": socket.identifier, "name": socket.name, "type": socket.type}
    if not is_input:
        return entry
    entry["value"] = _value(socket)
    links = [l for l in socket.links if l.is_valid and not l.is_muted]
    if socket.is_multi_input:
        entry["multi"] = True
        # Blender joins from the last link made to the first
        links.sort(key=lambda l: l.multi_input_sort_id, reverse=True)
    out = []
    for link in links:
        src = _source(link.from_socket)
        if src is None:
            continue
        if src[0] == "__value__":                       # a muted node passing on an unlinked value
            entry["value"] = _value(src[1])
            continue
        out.append([src[0].name, src[1].identifier])
    entry["links"] = out
    return entry


def _code_group(inner):
    """{"type", "code"} for a CodeNodes code group or To Geometry group, else None."""
    if inner is None:
        return None
    try:
        from ... import gn_link
    except Exception:
        return None
    if gn_link.is_make_real(inner):
        return {"type": "CodeNodesToGeometry"}
    if gn_link.is_code_group(inner):
        src = gn_link.source_of(inner)
        return {"type": "CodeNodesCode", "code": {"source": src.name if src is not None else None,
                                                  "group": inner.name}}
    return None


def read(tree, _groups=None):
    """The whole tree as plain data, node groups it uses included (once each)."""
    groups = {} if _groups is None else _groups
    nodes = {}
    for node in tree.nodes:
        if node.bl_idname in ('NodeFrame', 'NodeReroute') or node.mute:
            continue
        entry = {"type": node.bl_idname,
                 "props": serialize._settings(node),
                 "inputs": [_socket(s, True) for s in node.inputs
                            if s.enabled and s.type != 'CUSTOM'],
                 "outputs": [_socket(s, False) for s in node.outputs
                             if s.enabled and s.type != 'CUSTOM']}
        items = serialize._items(node)
        if items:
            entry["items"] = items
        inner = getattr(node, "node_tree", None)
        code = _code_group(inner)
        if code is not None:
            # A CodeNodes code node, or its To Geometry: what is inside the group is plumbing for
            # Blender (the code runs on the GPU outside Geometry Nodes), so it is read as one node.
            entry["type"] = code.pop("type")
            entry.update(code)
        elif inner is not None:
            entry["group"] = inner.name
            if inner.name not in groups:
                groups[inner.name] = None               # guards against a group using itself
                groups[inner.name] = read(inner, groups)
        nodes[node.name] = entry
    data = {"name": tree.name, "nodes": nodes, "inputs": [], "outputs": []}
    for item in tree.interface.items_tree:
        if item.item_type != 'SOCKET':
            continue
        sock = {"id": item.identifier, "name": item.name,
                "type": _iface_type(item), "about": item.description or ""}
        if item.in_out == 'INPUT':
            for key in ("default_value", "min_value", "max_value", "subtype"):
                if hasattr(item, key):
                    sock[key.replace("_value", "")] = _plain(getattr(item, key))
            data["inputs"].append(sock)
        else:
            data["outputs"].append(sock)
    if _groups is None:
        data["groups"] = {k: v for k, v in groups.items() if v is not None}
    return data


_IFACE = {"NodeSocketFloat": "VALUE", "NodeSocketInt": "INT", "NodeSocketBool": "BOOLEAN",
          "NodeSocketVector": "VECTOR", "NodeSocketColor": "RGBA", "NodeSocketRotation": "ROTATION",
          "NodeSocketGeometry": "GEOMETRY", "NodeSocketMaterial": "MATERIAL",
          "NodeSocketObject": "OBJECT", "NodeSocketCollection": "COLLECTION",
          "NodeSocketString": "STRING", "NodeSocketImage": "IMAGE", "NodeSocketMenu": "MENU",
          "NodeSocketMatrix": "MATRIX"}


def _iface_type(item):
    kind = item.socket_type
    for prefix, name in _IFACE.items():
        if kind.startswith(prefix):
            return name
    return kind


def modifier_values(obj, mod):
    """The values set on a modifier, by input identifier (datablocks as references)."""
    store = mod_inputs.of(mod)
    out = {}
    for item in mod.node_group.interface.items_tree:
        if item.item_type != 'SOCKET' or item.in_out != 'INPUT':
            continue
        try:
            value = store.get(item.identifier)
        except Exception:                               # noqa: BLE001 - not every type has a value
            continue
        if value is not None:
            out[item.identifier] = _plain(value)
    return out


# ---- the data a tree reaches for outside itself -------------------------------------------

def mesh_data(mesh, matrix=None):
    """A mesh's vertices, faces and per-face data as plain lists (numpy inside)."""
    import numpy as np
    nv, nf, nc = len(mesh.vertices), len(mesh.polygons), len(mesh.loops)
    pos = np.empty(nv * 3, np.float32)
    mesh.vertices.foreach_get("co", pos)
    if matrix is not None:
        m = np.array(matrix, np.float64)
        p = pos.reshape(-1, 3).astype(np.float64)
        pos = (p @ m[:3, :3].T + m[:3, 3]).astype(np.float32).ravel()
    starts = np.empty(nf, np.int32)
    mesh.polygons.foreach_get("loop_start", starts)
    corners = np.empty(nc, np.int32)
    mesh.loops.foreach_get("vertex_index", corners)
    data = {"positions": pos, "faceOffsets": np.append(starts, nc).astype(np.int32),
            "cornerVerts": corners}
    smooth = np.empty(nf, bool)
    mesh.polygons.foreach_get("use_smooth", smooth)
    data["sharp"] = (~smooth).astype(np.uint8)
    mats = np.empty(nf, np.int32)
    mesh.polygons.foreach_get("material_index", mats)
    data["materialIndex"] = mats
    data["materials"] = [m.name if m else "" for m in mesh.materials]
    if not nf and len(mesh.edges):
        edges = np.empty(len(mesh.edges) * 2, np.int32)
        mesh.edges.foreach_get("vertices", edges)
        data["edges"] = edges
    return data


def material_data(mat):
    """What a web page needs to stand in for a Blender material: colour, roughness, metal."""
    out = {"name": mat.name, "color": [0.8, 0.8, 0.8], "roughness": 0.5, "metalness": 0.0}
    tree = mat.node_tree
    shader = None
    if tree is not None:
        shader = next((n for n in tree.nodes if n.bl_idname == 'ShaderNodeBsdfPrincipled'), None)
    if shader is not None:
        c = shader.inputs["Base Color"].default_value
        out["color"] = [c[0], c[1], c[2]]
        out["roughness"] = shader.inputs["Roughness"].default_value
        out["metalness"] = shader.inputs["Metallic"].default_value
        if "Emission Strength" in shader.inputs and shader.inputs["Emission Strength"].default_value > 0:
            e = shader.inputs["Emission Color"].default_value
            s = shader.inputs["Emission Strength"].default_value
            out["emissive"] = [e[0] * s, e[1] * s, e[2] * s]
    else:
        c = mat.diffuse_color
        out["color"] = [c[0], c[1], c[2]]
        out["roughness"] = mat.roughness
        out["metalness"] = mat.metallic
    return out
