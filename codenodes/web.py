"""A scene as an interactive web page: three.js, orbit controls, and real sliders.

Geometry Nodes cannot run in a browser, so every position a slider can reach is built
in Blender first (headless is fine) and exported as glTF. What makes that correct rather
than approximate is working out what each slider actually changes: widen a trail and
the forest that keeps clear of it moves too. So each slider is tried at every value and
any object whose result changes belongs to it. Sliders that change the same objects are
baked together as combinations, so the page never shows a mix that could not exist.
Everything else is exported once.

The page is one self-contained HTML file. Scripts come from jsdelivr; the models are
embedded.
"""

from __future__ import annotations

import base64
import itertools
import json
import math
import os
import shutil
import tempfile

import bpy
from mathutils import Vector

from . import mod_inputs

MAX_COMBINATIONS = 64
MAX_BYTES = 14_000_000


class WebError(ValueError):
    pass


def _modifier_with(obj, label):
    for mod in obj.modifiers:
        if mod.type == 'NODES' and mod.node_group is not None:
            for item in mod.node_group.interface.items_tree:
                if item.item_type == 'SOCKET' and item.in_out == 'INPUT' and item.name == label:
                    return mod, item.identifier
    return None, None


def _signature(obj):
    from . import agent
    info = agent.measure(obj)
    return (info["verts"], info["faces"], info["curves"], info["points"], info["instances"],
            tuple(round(v, 3) for v in info["size"]), tuple(round(v, 3) for v in info["centre"]))


def _set(obj, mod, ident, value):
    mod_inputs.of(mod)[ident] = value
    obj.update_tag()


def _get(mod, ident):
    """A copy of a modifier input's value: vectors come back as live views that would
    follow later changes (or dangle), which is no use for putting things back."""
    from .gn.serialize import _copy_idprop
    return _copy_idprop(mod_inputs.of(mod)[ident])


def _export(objects, path):
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    for o in objects:
        o.select_set(True)
    kwargs = dict(filepath=path, export_format='GLB', use_selection=True, export_apply=True,
                  export_cameras=False, export_lights=False)
    names = {p.identifier for p in bpy.ops.export_scene.gltf.get_rna_type().properties}
    if "export_gn_mesh" in names:
        kwargs["export_gn_mesh"] = True
    meshes = [o for o in objects if not _points_only(o)]
    glb = None
    if meshes:
        for o in objects:
            o.select_set(o in meshes)
        bpy.ops.export_scene.gltf(**kwargs)
        with open(path, "rb") as f:
            glb = base64.b64encode(f.read()).decode("ascii")
    points = _points(objects)
    if not points:
        return glb
    return {"glb": glb, "points": points}


MAX_POINTS = 250_000


def _points_only(obj):
    geometry = obj.evaluated_get(bpy.context.evaluated_depsgraph_get()).evaluated_geometry()
    mesh = geometry.mesh
    return (geometry.pointcloud is not None and len(geometry.pointcloud.points)
            and (mesh is None or not len(mesh.vertices)) and not len(geometry.instance_references()))


def _points(objects):
    """Point clouds, which glTF leaves out: world positions (Y-up), radii and a material each,
    drawn by the page as small spheres the way Blender renders them."""
    import numpy as np
    depsgraph = bpy.context.evaluated_depsgraph_get()
    out = []
    for obj in objects:
        geometry = obj.evaluated_get(depsgraph).evaluated_geometry()
        cloud = geometry.pointcloud
        if cloud is None or not len(cloud.points):
            continue
        n = len(cloud.points)
        pos = np.empty(n * 3, np.float32)
        cloud.attributes["position"].data.foreach_get("vector", pos)
        radius = np.full(n, 0.05, np.float32)
        if "radius" in cloud.attributes:
            cloud.attributes["radius"].data.foreach_get("value", radius)
        if n > MAX_POINTS:              # an even thinning keeps the look and the page size
            keep = np.linspace(0, n - 1, MAX_POINTS).astype(np.int64)
            pos, radius, n = pos.reshape(-1, 3)[keep].ravel(), radius[keep], MAX_POINTS
        m = np.array(obj.matrix_world, np.float64)
        p = pos.reshape(-1, 3).astype(np.float64) @ m[:3, :3].T + m[:3, 3]
        scale = float(np.cbrt(abs(np.linalg.det(m[:3, :3])))) or 1.0
        p = np.stack([p[:, 0], p[:, 2], -p[:, 1]], axis=1).astype(np.float32)
        material = next((mat.name for mat in getattr(cloud, "materials", []) if mat), None)
        if material is None:
            material = next((slot.material.name for slot in obj.material_slots if slot.material), None)
        out.append({"object": obj.name, "count": int(n), "material": material,
                    "positions": base64.b64encode(p.tobytes()).decode("ascii"),
                    "radii": base64.b64encode((radius * scale).astype(np.float32).tobytes()).decode("ascii")})
    return out


def _size(part):
    if part is None:
        return 0
    if isinstance(part, str):
        return len(part)
    return len(part["glb"] or "") + sum(len(p["positions"]) + len(p["radii"]) for p in part["points"])


def _to_gltf(v):
    """Blender is Z-up, glTF is Y-up."""
    return [round(v[0], 4), round(v[2], 4), round(-v[1], 4)]


def _palette(objects):
    palette = {}
    mats = set()
    for obj in objects:
        for slot in getattr(obj, "material_slots", []):
            if slot.material:
                mats.add(slot.material)
        for mod in obj.modifiers:
            if mod.type == 'NODES' and mod.node_group:
                values = mod_inputs.of(mod)
                for key in values.keys():
                    value = values[key]
                    if isinstance(value, bpy.types.Material):
                        mats.add(value)
    # what the objects really draw with, instanced assets and point clouds included (a scene's
    # leftover materials stay out)
    chosen = set(objects)
    depsgraph = bpy.context.evaluated_depsgraph_get()
    for inst in depsgraph.object_instances:
        owner = (inst.parent if inst.is_instance else inst.object)
        if owner is None or owner.original not in chosen:
            continue
        data = getattr(inst.object, "data", None)
        for mat in getattr(data, "materials", []) or []:
            if mat:
                mats.add(mat.original)
    for obj in objects:
        geometry = obj.evaluated_get(depsgraph).evaluated_geometry()
        for comp in (geometry.mesh, geometry.pointcloud):
            for mat in getattr(comp, "materials", []) if comp is not None else []:
                if mat:
                    mats.add(mat.original)
    for mat in mats:
        entry = {"color": list(mat.diffuse_color[:3]), "roughness": 0.6, "metalness": 0.0,
                 "emissive": [0, 0, 0], "emissiveIntensity": 0.0}
        bsdf = next((n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'), None) \
            if mat.node_tree else None
        if bsdf is not None:
            base = bsdf.inputs["Base Color"]
            if not base.is_linked:
                entry["color"] = list(base.default_value[:3])
            entry["roughness"] = float(bsdf.inputs["Roughness"].default_value)
            entry["metalness"] = float(bsdf.inputs["Metallic"].default_value)
            strength = float(bsdf.inputs["Emission Strength"].default_value)
            if strength > 0:
                entry["emissive"] = list(bsdf.inputs["Emission Color"].default_value[:3])
                entry["emissiveIntensity"] = min(strength, 6.0)
        palette[mat.name] = {k: ([round(c, 4) for c in v] if isinstance(v, list) else round(v, 4))
                             for k, v in entry.items()}
    return palette


def _view(lighting_override=None):
    s = bpy.context.scene
    cam = s.camera
    view = {}
    if cam is not None:
        bpy.context.view_layer.update()
        forward = cam.matrix_world.to_quaternion() @ Vector((0, 0, -1))
        target = cam.matrix_world.translation + forward * 50.0
        # aim at the ground rather than into the air if the camera looks down
        if forward.z < -0.05:
            target = cam.matrix_world.translation + forward * (cam.matrix_world.translation.z
                                                               / -forward.z)
        fov = 2 * math.degrees(math.atan(cam.data.sensor_width / (2 * cam.data.lens)))
        view = {"position": _to_gltf(cam.matrix_world.translation), "target": _to_gltf(target),
                "fov": round(min(fov * 0.66, 75), 2)}
    lighting(view, s, lighting_override)
    return view


# Blender's watts and three.js's units differ; these keep a page's light close to the render
SUN_SCALE = 0.75


def lighting(view, scene, override=None):
    """The scene's light rig for the page: its sun, its other lights and its sky.

    override: {"sun": {"elevation", "azimuth", "color", "strength"} or None,
    "sky": [r, g, b], "horizon": [r, g, b], "ground": [r, g, b], "ambient": number}.
    Adds view["lighting"], a short account of what the page uses.
    """
    from . import agent
    override = override or {}
    lights = [o for o in scene.objects if o.type == 'LIGHT' and not o.hide_render]
    sun = next((o for o in lights if o.data.type == 'SUN'), None)
    said = []
    if sun is not None:
        towards = sun.matrix_world.to_quaternion() @ Vector((0, 0, 1))
        view["sun"] = {"direction": _to_gltf(towards), "color": [round(c, 4) for c in sun.data.color],
                       "strength": round(min(sun.data.energy, 8.0), 3)}
        said.append(f"the sun '{sun.name}'")
    view["lights"] = []
    for obj in lights:
        if obj.data.type == 'SUN':
            continue
        entry = {"type": obj.data.type.lower(), "position": _to_gltf(obj.matrix_world.translation),
                 "color": [round(c, 4) for c in obj.data.color],
                 "watts": round(float(obj.data.energy), 3)}
        if obj.data.type in ('AREA', 'SPOT'):
            entry["direction"] = _to_gltf(obj.matrix_world.to_quaternion() @ Vector((0, 0, -1)))
        if obj.data.type == 'SPOT':
            entry["angle"] = round(float(obj.data.spot_size), 4)
        view["lights"].append(entry)
    if view["lights"]:
        said.append(f"{len(view['lights'])} lamp{'s' if len(view['lights']) != 1 else ''} "
                    f"({', '.join(o.name for o in lights if o.data.type != 'SUN')})")
    colours = agent.sky_colours(scene.world)
    if colours is None:
        colours = {"zenith": [0.42, 0.56, 0.78], "horizon": [0.42, 0.56, 0.78], "ground": [0.16, 0.14, 0.1],
                   "strength": 1.0}
        said.append("a default pale sky (the world isn't a plain colour or a light() sky)")
    else:
        said.append("the world's sky" if colours["zenith"] == colours["horizon"] else "the world's sky gradient")
    k = colours.get("strength", 1.0)
    for key in ("zenith", "horizon", "ground"):
        colour = override.get("sky" if key == "zenith" else key, [c * k for c in colours[key]])
        view["sky" if key == "zenith" else key] = [round(float(c), 4) for c in colour]
    if "ambient" in override:
        view["ambient"] = float(override["ambient"])
    if "sun" in override:
        sun_override = override["sun"]
        if sun_override is None:
            view.pop("sun", None)
            said = [x for x in said if not x.startswith("the sun")]
        else:
            el = math.radians(float(sun_override.get("elevation", 35.0)))
            az = math.radians(float(sun_override.get("azimuth", 218.0)))
            towards = Vector((math.sin(az) * math.cos(el), math.cos(az) * math.cos(el), math.sin(el)))
            base = view.get("sun", {})
            view["sun"] = {"direction": _to_gltf(towards),
                           "color": list(sun_override.get("color", base.get("color", [1.0, 0.95, 0.88]))),
                           "strength": float(sun_override.get("strength", base.get("strength", 4.0)))}
            said = [x for x in said if not x.startswith("the sun")] + ["a sun from the lighting override"]
    if "sun" not in view and not view["lights"]:
        view["sun"] = {"direction": [0.37, 0.93, 0.28], "color": [1.0, 1.0, 1.0], "strength": 4.0}
        said.append("a default white sun, because the scene has no lights (call light() first)")
    view["lighting"] = "; ".join(said)
    return view


def export_page(path, objects=None, sliders=(), static=(), overrides=None, title="Level",
                subtitle="", lighting_override=None):
    """Write the page. sliders: [{"object", "input", "values", "label"?, "unit"?}].

    static: objects to leave out of change detection (they are exported once, as they
    are). overrides: {object: {input: value}} used only while exporting — a lower
    terrain resolution, say, to keep the page small. lighting_override: see lighting().
    """
    if not str(path).lower().endswith(".html"):
        raise WebError("the page has to be written to a .html file")
    bpy.context.view_layer.update()       # objects linked a moment ago aren't visible before this
    scene_objs = list(bpy.context.view_layer.objects)
    if objects:
        missing = [n for n in objects if n not in bpy.data.objects]
        if missing:
            raise WebError(f"no object called {', '.join(missing)}")
        chosen = [bpy.data.objects[n] for n in objects]
    else:
        chosen = [o for o in scene_objs if o.type in ('MESH', 'CURVE', 'CURVES')
                  and o.visible_get()]
    restore = []
    selected = [o for o in scene_objs if o.select_get()]
    folder = tempfile.mkdtemp(prefix="codenodes_web_")
    try:
        for name, values in (overrides or {}).items():
            obj = bpy.data.objects.get(name)
            if obj is None:
                raise WebError(f"override for '{name}', which does not exist")
            for label, value in values.items():
                mod, ident = _modifier_with(obj, label)
                if mod is None:
                    raise WebError(f"'{name}' has no input '{label}'")
                restore.append((obj, mod, ident, _get(mod, ident)))
                _set(obj, mod, ident, value)

        specs = []
        for spec in sliders:
            obj = bpy.data.objects.get(spec.get("object", ""))
            if obj is None:
                raise WebError(f"slider on '{spec.get('object')}', which does not exist")
            mod, ident = _modifier_with(obj, spec.get("input", ""))
            if mod is None:
                raise WebError(f"'{obj.name}' has no input '{spec.get('input')}'")
            values = list(spec.get("values") or [])
            if len(values) < 2:
                raise WebError(f"slider '{spec.get('input')}' needs at least two values")
            current = _get(mod, ident)
            if not all(isinstance(v, (int, float)) for v in values + [current]):
                raise WebError(f"slider '{spec['input']}' has to be a number or on/off input, "
                               "with number values")
            restore.append((obj, mod, ident, current))
            # Blender keeps floats as float32: 3.2 comes back as 3.2000000476837
            near = [i for i, v in enumerate(values) if v == current or (
                isinstance(v, (int, float)) and isinstance(current, (int, float))
                and abs(v - current) < 1e-4)]
            if near:
                start = near[0]
            else:
                values = sorted(values + [current]) if all(
                    isinstance(v, (int, float)) for v in values) else [current] + values
                start = values.index(current)
            specs.append({"obj": obj, "mod": mod, "ident": ident, "values": values,
                          "base": start,
                          "label": spec.get("label") or spec["input"],
                          "unit": spec.get("unit", ""), "input": spec["input"]})

        # what does each slider really change?
        frozen = {bpy.data.objects[n] for n in static if n in bpy.data.objects}
        base = {o: _signature(o) for o in chosen}
        for spec in specs:
            touched = set()
            for i, value in enumerate(spec["values"]):
                if i == spec["base"]:
                    continue
                _set(spec["obj"], spec["mod"], spec["ident"], value)
                touched |= {o for o in chosen if o not in frozen and _signature(o) != base[o]}
            _set(spec["obj"], spec["mod"], spec["ident"], spec["values"][spec["base"]])
            if spec["obj"] in chosen:
                touched.add(spec["obj"])
            spec["touches"] = touched

        # sliders that change the same things are baked together
        clusters = []
        for spec in specs:
            joined = [c for c in clusters if c["objects"] & spec["touches"]]
            merged = {"specs": [spec], "objects": set(spec["touches"])}
            for c in joined:
                merged["specs"] = c["specs"] + merged["specs"]
                merged["objects"] |= c["objects"]
                clusters.remove(c)
            clusters.append(merged)

        moving = set().union(*(c["objects"] for c in clusters)) if clusters else set()
        still = [o for o in chosen if o not in moving]
        data = {"title": title, "subtitle": subtitle, "view": _view(lighting_override),
                "palette": _palette(chosen), "static": None, "groups": []}
        if still:
            data["static"] = _export(still, os.path.join(folder, "static.glb"))
        total = _size(data["static"])
        if total > MAX_BYTES:
            raise WebError(f"the page would be too big: the objects without sliders alone pass "
                           f"{MAX_BYTES / 1e6:.0f} MB; use a lower resolution through overrides, or "
                           "leave objects out with objects=[...]")
        for n, cluster in enumerate(clusters):
            combos = list(itertools.product(*(range(len(s["values"])) for s in cluster["specs"])))
            if len(combos) > MAX_COMBINATIONS:
                raise WebError("sliders " + ", ".join(s["label"] for s in cluster["specs"])
                               + f" change the same objects, so every combination is baked: "
                                 f"{len(combos)} is too many. Use fewer values, or list an "
                                 f"object in static")
            variants = {}
            for combo in combos:
                for spec, i in zip(cluster["specs"], combo):
                    _set(spec["obj"], spec["mod"], spec["ident"], spec["values"][i])
                variants[",".join(map(str, combo))] = _export(
                    sorted(cluster["objects"], key=lambda o: o.name),
                    os.path.join(folder, f"g{n}_{'_'.join(map(str, combo))}.glb"))
                total += _size(variants[",".join(map(str, combo))])
                if total > MAX_BYTES:
                    raise WebError(f"the page would be too big: past {MAX_BYTES / 1e6:.0f} MB after "
                                   f"{len(variants)} of {len(combos)} baked variants of "
                                   + ", ".join(s["label"] for s in cluster["specs"])
                                   + "; use fewer slider values, or a lower resolution through overrides")
            for spec in cluster["specs"]:
                _set(spec["obj"], spec["mod"], spec["ident"], spec["values"][spec["base"]])
            data["groups"].append({
                "objects": sorted(o.name for o in cluster["objects"]),
                "sliders": [{"label": s["label"], "unit": s["unit"], "values": s["values"],
                             "start": s["base"], "object": s["obj"].name, "input": s["input"],
                             "moves": sorted(o.name for o in s["touches"] if o != s["obj"])}
                            for s in cluster["specs"]],
                "variants": variants})
    finally:
        # everything back as it was, however far the export got
        for obj, mod, ident, value in reversed(restore):
            try:
                _set(obj, mod, ident, value)
            except Exception:
                pass
        for o in bpy.context.view_layer.objects:
            o.select_set(o in selected)
        shutil.rmtree(folder, ignore_errors=True)

    payload = json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
    html = TEMPLATE.replace("__TITLE__", _escape(title)).replace("__DATA__", payload)
    target = os.path.abspath(path)
    if not os.path.isdir(os.path.dirname(target)):
        raise WebError(f"the folder {os.path.dirname(target)} does not exist")
    partial = target + ".part"
    with open(partial, "w", encoding="utf-8") as f:
        f.write(html)
    os.replace(partial, target)       # never leave a half-written page behind
    clouds = []
    for part in [data["static"]] + [v for g in data["groups"] for v in g["variants"].values()]:
        if isinstance(part, dict):
            clouds += [p["object"] for p in part["points"] if p["object"] not in clouds]
    out = {"ok": True, "path": os.path.abspath(path), "bytes": len(html),
           "lighting": data["view"]["lighting"], "static": [o.name for o in still],
            "groups": [{"sliders": [s["label"] for s in g["sliders"]], "objects": g["objects"],
                        "variants": len(g["variants"])} for g in data["groups"]]}
    if clouds:
        out["point_clouds"] = clouds
        out["note"] = ("point clouds are drawn as small spheres, like Cycles draws them"
                       + (f" (thinned to {MAX_POINTS:,} points each)" if any(
                           p["count"] >= MAX_POINTS for part in [data["static"]]
                           + [v for g in data["groups"] for v in g["variants"].values()]
                           if isinstance(part, dict) for p in part["points"]) else ""))
    return out


def _escape(text):
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


TEMPLATE = r"""<!DOCTYPE html>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Barlow+Semi+Condensed:wght@500;600;700&family=IBM+Plex+Mono:wght@400;500&display=swap">
<style>
:root {
  --paper: #F2F4EF; --ink: #1D2822; --muted: #5E6B63; --line: #D5DBD3;
  --accent: #2E6A9E; --track: #C9D1CA; --glass: rgba(242, 244, 239, 0.92);
  --display: "Barlow Semi Condensed", "Arial Narrow", "Segoe UI", sans-serif;
  --mono: "IBM Plex Mono", ui-monospace, "Cascadia Mono", Consolas, monospace;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    --paper: #141A17; --ink: #E4EBE6; --muted: #98A69D; --line: #2A332E;
    --accent: #86B6DF; --track: #34403A; --glass: rgba(20, 26, 23, 0.9); color-scheme: dark;
  }
}
:root[data-theme="dark"] {
  --paper: #141A17; --ink: #E4EBE6; --muted: #98A69D; --line: #2A332E;
  --accent: #86B6DF; --track: #34403A; --glass: rgba(20, 26, 23, 0.9); color-scheme: dark;
}
html, body { height: 100%; }
body { background: var(--paper); color: var(--ink); font-family: var(--display); overflow: hidden; }
#stage { position: fixed; inset: 0; }
#stage canvas { display: block; width: 100%; height: 100%; touch-action: none; }
.panel {
  position: fixed; top: calc(16px + env(safe-area-inset-top, 0px)); left: 16px;
  box-sizing: border-box; width: min(368px, calc(100% - 32px)); max-height: calc(100% - 32px); overflow: auto;
  background: var(--glass); backdrop-filter: blur(10px); border: 1px solid var(--line);
  border-radius: 10px; padding: 16px 18px; display: grid; gap: 14px;
}
.panel h1 { margin: 0; font-size: 26px; font-weight: 700; letter-spacing: 0.01em; line-height: 1.05; text-wrap: balance; }
.panel .sub { margin: 4px 0 0; color: var(--muted); font-size: 15px; line-height: 1.35; }
.controls { display: grid; gap: 14px; }
.ctl { display: grid; gap: 6px; }
.ctl .row { display: flex; justify-content: space-between; align-items: baseline; gap: 12px; }
.ctl label { font-size: 13px; font-weight: 600; letter-spacing: 0.08em; text-transform: uppercase; }
.ctl output { font-family: var(--mono); font-size: 14px; font-variant-numeric: tabular-nums; color: var(--accent); }
.ctl .note { font-size: 13px; color: var(--muted); }
input[type=range] { width: 100%; accent-color: var(--accent); margin: 0; height: 24px; }
input[type=range]:focus-visible { outline: 2px solid var(--accent); outline-offset: 3px; border-radius: 4px; }
.ticks { display: flex; justify-content: space-between; font-family: var(--mono); font-size: 11px; color: var(--muted); padding-inline: 2px; }
.foot { display: flex; justify-content: space-between; gap: 10px; flex-wrap: wrap; font-size: 13px; color: var(--muted); border-top: 1px solid var(--line); padding-top: 10px; }
.foot button { font: inherit; font-weight: 600; color: var(--accent); background: none; border: 1px solid var(--line); border-radius: 6px; padding: 4px 10px; cursor: pointer; }
.foot button:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
#status { position: fixed; right: 16px; bottom: calc(16px + env(safe-area-inset-bottom, 0px)); font-family: var(--mono); font-size: 12px; color: var(--ink); background: var(--glass); border: 1px solid var(--line); border-radius: 6px; padding: 4px 8px; }
@media (max-width: 640px) {
  .panel { top: auto; bottom: calc(12px + env(safe-area-inset-bottom, 0px)); left: 12px; width: calc(100% - 24px); max-height: 46%; padding: 12px 14px; gap: 10px; }
  .panel h1 { font-size: 21px; }
  .panel .sub { display: none; }
  #status { top: calc(12px + env(safe-area-inset-top, 0px)); bottom: auto; right: 12px; }
}
</style>
<div id="stage"></div>
<section class="panel" aria-label="Scene controls">
  <div>
    <h1 id="title"></h1>
    <p class="sub" id="subtitle"></p>
  </div>
  <div class="controls" id="controls"></div>
  <div class="foot"><span>Drag to orbit · scroll or pinch to zoom</span><button type="button" id="reset">Reset view</button></div>
</section>
<div id="status" role="status">Loading scene…</div>
<script type="application/json" id="scene-data">__DATA__</script>
<script>
// Say what went wrong on the page itself; a silent "Loading…" helps nobody.
window.addEventListener("error", function (e) { var s = document.getElementById("status"); if (s) { s.hidden = false; s.textContent = "Error: " + (e.message || e); } });
window.addEventListener("unhandledrejection", function (e) { var s = document.getElementById("status"); if (s) { s.hidden = false; s.textContent = "Error: " + ((e.reason && e.reason.message) || e.reason); } });
</script>
<!-- Classic scripts rather than ES modules and an import map: a host that adds its own
     module script first makes the browser ignore a later import map. -->
<script src="https://cdn.jsdelivr.net/npm/three@0.147.0/build/three.min.js"></script>
<script src="https://cdn.jsdelivr.net/npm/three@0.147.0/examples/js/controls/OrbitControls.js"></script>
<script src="https://cdn.jsdelivr.net/npm/three@0.147.0/examples/js/loaders/GLTFLoader.js"></script>
<script>
(function () {
const status = document.getElementById("status");
if (!window.THREE || !THREE.GLTFLoader || !THREE.OrbitControls) {
  status.textContent = "Could not load three.js from cdn.jsdelivr.net.";
  return;
}
const OrbitControls = THREE.OrbitControls, GLTFLoader = THREE.GLTFLoader;
const data = JSON.parse(document.getElementById("scene-data").textContent);
document.getElementById("title").textContent = data.title;
document.getElementById("subtitle").textContent = data.subtitle || "";

const stage = document.getElementById("stage");
const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 0.9;
renderer.outputEncoding = THREE.sRGBEncoding;
renderer.physicallyCorrectLights = true;
stage.appendChild(renderer.domElement);

// three 0.147 treats colours as linear already, which is what Blender hands over
const lin = (c) => new THREE.Color(c[0], c[1], c[2]);
const scene = new THREE.Scene();
const view = data.view;
const sky = lin(view.sky), horizon = lin(view.horizon || view.sky), ground = lin(view.ground || [0.16, 0.14, 0.1]);
scene.background = horizon;
let dome = null;
if (view.horizon && view.horizon.join() !== view.sky.join()) {
  // the sky gradient light() made: ground colour below the horizon, horizon colour, then the sky
  dome = new THREE.Mesh(new THREE.SphereGeometry(1, 48, 24), new THREE.ShaderMaterial({
    side: THREE.BackSide, depthWrite: false, fog: false,
    uniforms: { zenith: { value: sky }, horizon: { value: horizon }, ground: { value: ground } },
    vertexShader: "varying vec3 vDir; void main() { vDir = position; vec4 p = projectionMatrix * modelViewMatrix * vec4(position, 1.0); gl_Position = p.xyww; }",
    fragmentShader: "uniform vec3 zenith, horizon, ground; varying vec3 vDir; void main() { float y = normalize(vDir).y; " +
      "vec3 c = y < -0.006 ? ground : mix(horizon, zenith, smoothstep(0.0, 0.44, y)); gl_FragColor = vec4(c, 1.0); }",
  }));
  dome.frustumCulled = false; dome.renderOrder = -1;
  dome.onBeforeRender = (r, s, cam) => { dome.position.copy(cam.position); dome.scale.setScalar(cam.far * 0.9); };
  scene.add(dome);
}
const camera = new THREE.PerspectiveCamera(view.fov || 45, 1, 0.1, 2000);
const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;
controls.maxPolarAngle = Math.PI * 0.49;

// the sky lights the scene from above, the ground from below, as Blender's world does
scene.add(new THREE.HemisphereLight(sky.clone().lerp(horizon, 0.5), ground, view.ambient ?? 1.1));
const sun = new THREE.DirectionalLight(view.sun ? lin(view.sun.color) : 0xffffff, view.sun ? view.sun.strength * 0.75 : 0);
const sunDir = new THREE.Vector3(...(view.sun ? view.sun.direction : [0.4, 1, 0.3])).normalize();
// lamps: Blender's watts, in the same scale as the sun (watts / 4π for a point, / π along an area light)
for (const l of view.lights || []) {
  const colour = lin(l.color);
  let lamp;
  if (l.type === "point") lamp = new THREE.PointLight(colour, 0.75 * l.watts / (4 * Math.PI), 0, 2);
  else {
    const angle = l.type === "spot" ? Math.min(l.angle / 2, Math.PI / 2 - 0.01) : Math.PI * 0.45;
    lamp = new THREE.SpotLight(colour, 0.75 * l.watts / (l.type === "spot" ? 4 * Math.PI : Math.PI), 0, angle, 1, 2);
    lamp.target.position.set(l.position[0] + l.direction[0], l.position[1] + l.direction[1], l.position[2] + l.direction[2]);
    scene.add(lamp.target);
  }
  lamp.position.set(...l.position);
  scene.add(lamp);
}
sun.castShadow = true;
sun.shadow.mapSize.set(2048, 2048);
sun.shadow.bias = -0.0004;
sun.shadow.normalBias = 0.03;
scene.add(sun, sun.target);

const materials = {};
function paletteMaterial(name) {
  const p = data.palette[name];
  if (!p) return null;
  if (!materials[name]) {
    materials[name] = new THREE.MeshStandardMaterial({
      color: lin(p.color), roughness: p.roughness, metalness: p.metalness,
      emissive: lin(p.emissive), emissiveIntensity: p.emissiveIntensity, name });
  }
  return materials[name];
}
function paint(root) {
  root.traverse((o) => {
    if (!o.isMesh) return;
    o.castShadow = true; o.receiveShadow = true;
    const swap = (m) => paletteMaterial(m.name) || m;
    o.material = Array.isArray(o.material) ? o.material.map(swap) : swap(o.material);
  });
  return root;
}

const loader = new GLTFLoader();
const bytesOf = (b64) => {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return bytes;
};
function parseGlb(b64) {
  return new Promise((resolve, reject) => loader.parse(bytesOf(b64).buffer, "", (g) => resolve(paint(g.scene)), reject));
}
// a point cloud as small spheres, one draw for all of them (Cycles draws points as spheres too)
const ball = new THREE.IcosahedronGeometry(1, 1);
function pointCloud(cloud) {
  const P = new Float32Array(bytesOf(cloud.positions).buffer), R = new Float32Array(bytesOf(cloud.radii).buffer);
  const material = paletteMaterial(cloud.material) || new THREE.MeshStandardMaterial({ color: 0xcccccc });
  const mesh = new THREE.InstancedMesh(ball, material, cloud.count);
  const m = new THREE.Matrix4();
  for (let i = 0; i < cloud.count; i++) {
    m.makeScale(R[i], R[i], R[i]).setPosition(P[3 * i], P[3 * i + 1], P[3 * i + 2]);
    mesh.setMatrixAt(i, m);
  }
  mesh.instanceMatrix.needsUpdate = true;
  mesh.frustumCulled = false;            // three 0.147 bounds an InstancedMesh by its one ball
  mesh.name = cloud.object;
  return mesh;
}
async function parse(part) {
  if (typeof part === "string") return parseGlb(part);
  const group = part.glb ? await parseGlb(part.glb) : new THREE.Group();
  for (const cloud of part.points) group.add(pointCloud(cloud));
  return group;
}

let framed = false;
function frame() {
  if (dome) scene.remove(dome);          // the sky is not part of what to frame
  const box = new THREE.Box3().setFromObject(scene);
  if (dome) scene.add(dome);
  if (box.isEmpty()) return;
  const size = box.getSize(new THREE.Vector3()), centre = box.getCenter(new THREE.Vector3());
  const radius = size.length() / 2;
  sun.position.copy(centre).addScaledVector(sunDir, radius * 2);
  sun.target.position.copy(centre);
  const cam = sun.shadow.camera;
  cam.left = cam.bottom = -radius; cam.right = cam.top = radius;
  cam.near = 0.5; cam.far = radius * 4; cam.updateProjectionMatrix();
  scene.fog = new THREE.Fog(horizon, radius * 1.6, radius * 4);
  if (!framed) { resetView(centre, radius); framed = true; }
}
let home = null;
function resetView(centre, radius) {
  if (!home) {
    home = view.position
      ? { pos: new THREE.Vector3(...view.position), target: new THREE.Vector3(...view.target) }
      : { pos: centre.clone().add(new THREE.Vector3(radius, radius * 0.8, radius)), target: centre.clone() };
  }
  camera.position.copy(home.pos);
  controls.target.copy(home.target);
  controls.update();
}
document.getElementById("reset").addEventListener("click", () => resetView());

const fmt = (v, unit) => (typeof v === "number" ? (Number.isInteger(v) ? String(v) : v.toFixed(v < 10 ? 2 : 1).replace(/\.?0+$/, "")) : String(v)) + (unit ? " " + unit : "");

async function main() {
  if (data.static) scene.add(await parse(data.static));
  const controlsEl = document.getElementById("controls");
  for (const [g, group] of data.groups.entries()) {
    const holder = new THREE.Group();
    scene.add(holder);
    const cache = {};
    const picks = group.sliders.map((s) => s.start);
    let token = 0;
    async function show() {
      const key = picks.join(",");
      const mine = ++token;
      status.textContent = "Building…"; status.hidden = false;
      if (!cache[key]) cache[key] = parse(group.variants[key]);
      const model = await cache[key];
      if (mine !== token) return;
      holder.clear(); holder.add(model);
      frame();
      status.hidden = true;
    }
    group.sliders.forEach((s, i) => {
      const id = `slider-${g}-${i}`;
      const wrap = document.createElement("div");
      wrap.className = "ctl";
      const moves = s.moves.length ? `Also moves ${s.moves.join(", ")}` : "";
      wrap.innerHTML = `<div class="row"><label for="${id}"></label><output for="${id}"></output></div>
        <input type="range" id="${id}" min="0" max="${s.values.length - 1}" step="1" value="${s.start}">
        <div class="ticks"><span></span><span></span></div>${moves ? '<div class="note"></div>' : ""}`;
      wrap.querySelector("label").textContent = s.label;
      const out = wrap.querySelector("output");
      const ticks = wrap.querySelectorAll(".ticks span");
      ticks[0].textContent = fmt(s.values[0], s.unit);
      ticks[1].textContent = fmt(s.values[s.values.length - 1], s.unit);
      if (moves) wrap.querySelector(".note").textContent = moves;
      const input = wrap.querySelector("input");
      const update = () => { out.textContent = fmt(s.values[input.value], s.unit); };
      input.addEventListener("input", () => { picks[i] = Number(input.value); update(); show(); });
      update();
      controlsEl.appendChild(wrap);
    });
    await show();
  }
  frame();
  status.hidden = true;
}

function resize() {
  const w = stage.clientWidth, h = stage.clientHeight;
  renderer.setSize(w, h, false);
  camera.aspect = w / h; camera.updateProjectionMatrix();
}
window.addEventListener("resize", resize);
resize();
renderer.setAnimationLoop(() => { controls.update(); renderer.render(scene, camera); });
main().catch((e) => { status.textContent = "Could not load the scene: " + e.message; status.hidden = false; });
})();
</script>
"""


# ---- live shape pages ----------------------------------------------------------------------
# A shape description is Code Shapes' own small language, so the browser can build it itself:
# the page carries the text and the JavaScript build of the language, and rebuilds the mesh as
# a slider moves. The page is made by Code Shapes (shapes/page.py); this passes it on.

def shape_page(path, source, title="Shape", subtitle="", colors=None, color=(0.72, 0.7, 0.66),
               roughness=0.45, metalness=0.0, values=None, manifold_url=None, examples=None):
    """Write a page that rebuilds a shape in the browser as its sliders move.

    values: slider values to start from (what was tuned in Blender), by name.
    colors: {part name: [r, g, b]} (linear, 0-1); other parts get `color`. Parts that cut
    another part are cut in the browser by Manifold, and bevels are built there too (by
    Code Shapes' own method, so corners differ slightly from Blender's bevel).
    examples: more models to pick from on the page, as [(title, subtitle, source), ...].
    """
    from .shapes import page as shape_page_module
    try:
        made = shape_page_module.shape_page(
            path, source, title=title, subtitle=subtitle, colors=colors, color=color,
            roughness=roughness, metalness=metalness, values=values, examples=examples,
            manifold_url=manifold_url or shape_page_module.MANIFOLD_JS)
    except shape_page_module.PageError as exc:
        raise WebError(str(exc)) from None
    _refit_shape_page(made["path"])
    made["bytes"] = os.path.getsize(made["path"])
    return made


# The page comes from Code Shapes (vendored, kept unedited), and frames the model only the first
# time it builds: a slider that makes it taller or wider left part of it out of the picture. The
# copy written here backs the camera off, along the way it already looks, when the model outgrows
# the view; when it shrinks the view stays put.
_FRAME_ONCE = "if (!framed) { home(centre, radius); framed = true; }"
_FRAME_GROWN = ("if (!framed) { home(centre, radius); framed = true; }\n"
                "    else if (homeView && radius > homeView.radius * 1.05) {   // grown past the view: back off (CodeNodes)\n"
                "      const t = Math.tan(camera.fov * Math.PI / 360), half = Math.atan(Math.min(t * fitV, t * camera.aspect * fitH));\n"
                "      const dir = camera.position.clone().sub(controls.target).normalize();\n"
                "      homeView = { target: centre.clone(), radius };\n"
                "      camera.position.copy(centre).addScaledVector(dir, radius / Math.sin(half));\n"
                "      controls.target.copy(centre); controls.update();\n"
                "    }")


def _refit_shape_page(path):
    try:
        with open(path, encoding="utf-8") as f:
            html = f.read()
    except OSError:
        return
    if html.count(_FRAME_ONCE) != 1:
        return                            # a newer page that does its own framing
    with open(path, "w", encoding="utf-8") as f:
        f.write(html.replace(_FRAME_ONCE, _FRAME_GROWN))
