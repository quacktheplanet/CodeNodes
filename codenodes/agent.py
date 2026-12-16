"""The surface an assistant drives CodeNodes through.

Any Blender MCP that can run Python can call these. Every function returns a plain
dict and never raises for a user-fixable problem, so a model can read the error, fix
its code and try again:

    from bl_ext.user_default.codenodes import agent       # installed as an extension
    agent.help()                                          # what can be written, and how
    agent.make("mesh", "float sdf(vec3 p){ return sdSphere(p, 1.0); }", name="Ball")
    agent.look_at("Ball"); agent.light("studio")
    agent.render()                                        # -> {"path": "...png"} to look at

The point of `render` and `viewport` is the loop: make something, look at it, fix it.
"""

from __future__ import annotations

import math
import os
import tempfile

import bpy
from mathutils import Vector

from . import api, cache, mod_inputs, particles, sdf_code, shapes, volume
from .sdf_code import CODE_ERRORS

KINDS = ("mesh", "shape", "particles", "volume")


def _out_path(path, stem):
    if path:
        return bpy.path.abspath(path)
    folder = os.path.join(tempfile.gettempdir(), "codenodes_views")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, f"{stem}_{bpy.context.scene.frame_current:04d}.png")


def help(kind=None):
    """What you can write, and the helpers available. Give it to the model verbatim."""
    guides = {
        "mesh": ("Define `float sdf(vec3 p)` — negative inside the surface, positive outside, in "
                 "Blender units. Built with a GPU grid, so keep it a real distance field. Good for "
                 "organic and blended forms; it rounds sharp corners and has no useful UVs."),
        "shape": ("Not GLSL — the shape language. Declare sliders with `param name default min max` "
                  "(and worked-out values with `let name = maths`), describe a 2D profile with "
                  "move/line/arc/curve, then `revolve`, `extrude`, `sweep` or `loft` it, or skip the profile and "
                  "write `def hull(u, v) = (x, y, z)` then `surface hull` for a skin that morphs as it goes; finish a part with "
                  "`displace <maths of x, y, z> refine 2` (distance(other) measures to a part above) and `relax 5`; `drape onto other rounds 20` lays a sheet over a part. Any number can "
                  "be maths. Exact edges, clean quads, flat ends as single faces and real UVs, so this "
                  "is the one for lamps, bottles, brackets, housings and anything turned or extruded "
                  "(hard-surface work). Leave `segments`/`steps` out: counts are worked out from "
                  "`detail` (draft/normal/fine or metres) so small holes stay light and big rims "
                  "smooth. Place copies with `at (x, y, z), …` and `mirror x`. Name a profile corner "
                  "with `as lip` and bevel only those edges under `finish`: `bevel lip 0.002`, "
                  "`bevel cut 0.0008` (hole rims), `bevel body top 0.001`. For fillets that show "
                  "everywhere (the browser too), put `round 0.004` or `chamfer 0.002` after a profile "
                  "point, and `extrude 0.02 round 0.003` to round both end outlines. `noise(x, y, z)` "
                  "(0..1) and `voronoi(x, y, z)` in a `curve` add knurling, wear or rock faces that "
                  "match number for number everywhere. `def polar(r, a) = (r * cos(a), r * sin(a))` "
                  "names maths (a point body is a curve: `follow` it); `spline (x, y), ...` goes "
                  "smoothly through points; `repeat k n` runs the indented lines n times (gear teeth). "
                  "`shape_to_nodes(name)` hands a shape over as "
                  "native Geometry Nodes (sliders on the modifier, no add-on needed). Check the readout: genus is "
                  "the number of holes through, so a part with 6 bolt holes and a bore reads genus 7."),
        "particles": ("Define `void spawn(inout Particle p)` and `void update(inout Particle p, "
                      "float dt)`. Particle has position, velocity, age, life, seed. Ageing and "
                      "respawning happen for you. Shade with the `speed` attribute, not `velocity` "
                      "(Blender reserves that name for motion blur)."),
        "volume": ("Define `float density(vec3 p)` — 0 empty, ~1 thick. Fall to 0 before the edge "
                   "of the bounds or you get a visible box. Emission must be driven by the density "
                   "attribute, or the whole box glows."),
        "deform": ("A code node only (code_node(\"deform\", ...)): define `void deform(inout Vertex v)`, run on "
                   "every vertex of the mesh wired into the node's Mesh input. Vertex has position, normal, "
                   "color (vec4), value and index. To Geometry keeps the mesh's faces with the new positions "
                   "and `color` / `value` attributes. Nodes to Code exports it live."),
        "stage": ("A step added to a chain of code nodes with code_stage(object, template=...): "
                  "`void behave(inout Particle p, float dt)`, `void born(inout Particle p)` or `vec4 look(Particle p)` "
                  "for particles, `vec3 warp(vec3 q)` for particles or meshes, `void deform(inout Vertex v)` "
                  "for meshes, or only functions for other nodes (`// @out func`). Its code declares its own "
                  "sockets (`// @in float|int|color|func ...`, `// @out func|attr ...`)."),
    }
    helpers = [line.split("{")[0].strip() for line in sdf_code.PRELUDE.splitlines()
               if line.startswith(("float ", "vec3 "))]
    helpers += [line.split("{")[0].strip() for line in particles.PARTICLE_PRELUDE.splitlines()
                if line.startswith(("float ", "vec3 "))]
    from . import gn_link
    templates = {"mesh": sdf_code.TEMPLATE, "particles": particles.TEMPLATE,
                 "volume": volume.TEMPLATE, "shape": shapes.TEMPLATE,
                 "deform": gn_link.template('DEFORM'), "stage": gn_link.template('STAGE')}
    names = {k.lower(): sorted(v) for k, v in gn_link.TEMPLATES.items() if v}
    return {
        "kinds": list(KINDS),
        "code_node_kinds": ["mesh", "shape", "particles", "deform", "stage"],
        "how": guides if kind is None else {kind: guides.get(kind, "unknown kind")},
        "template_names": names,
        "helpers": helpers,
        "shape_language": {
            "statements": ["param", "let", "detail", "part", "profile", "path", "finish"],
            "bevel_names": dict(shapes.language.SELECTORS),
            "detail": dict(shapes.language.DETAIL_PRESETS, classic="the old fixed counts (48 / 12 / 24)"),
            "commands": sorted(shapes.KEYWORDS),
            "keywords": {k: list(v) for k, v in sorted(shapes.KEYWORDS.items()) if v},
            "functions": sorted(shapes.expr.FUNCTIONS) if hasattr(shapes, "expr") else [],
        },
        "params": ("GLSL kinds declare a slider with `// @param name default min max`; the shape "
                   "language uses `param name default min max`. Values survive code edits, "
                   "except a slider whose default the edit changes: it takes the new default."),
        "time": "uTime is seconds since the start frame; uFrame is the frame number (GLSL kinds).",
        "templates": templates if kind is None else {kind: templates.get(kind, "")},
    }


def make(kind, code, name=None, **options):
    """Build or update something from code. kind is 'mesh', 'particles' or 'volume'."""
    if kind not in KINDS:
        return {"ok": False, "error": f"kind must be one of {', '.join(KINDS)}"}
    try:
        if kind == "mesh":
            return api.code_to_mesh(code, name=name or "CodeMesh", **options)
        if kind == "shape":
            return api.code_to_shape(code, name=name or "CodeShape", **options)
        if kind == "particles":
            return api.code_to_particles(code, name=name or "CodeParticles", **options)
        return api.code_to_volume(code, name=name or "CodeVolume", **options)
    except TypeError as exc:
        return {"ok": False, "error": f"bad option: {exc}"}
    except CODE_ERRORS as exc:
        return {"ok": False, "error": str(exc)}


def _code_sources(obj):
    """The hidden code objects behind an object's code nodes (what code_node made), head first."""
    from . import gn_link
    out = []
    try:
        for _tree, node in gn_link.host_code_nodes(obj):
            src = gn_link.source_of(node.node_tree)
            if src is not None and src not in out:
                out.append(src)
    except Exception:
        pass
    return out


def _code_object(name, kind=None):
    """The object whose code `name` means: itself if it is a code object, else the source behind
    its code node. code_node answers both names, and either should work everywhere."""
    obj = bpy.data.objects.get(name) if isinstance(name, str) else None
    if obj is None:
        return None
    own = getattr(obj, "codenodes", None)
    if own is not None and own.text is not None and (kind is None or own.kind == kind):
        return obj
    sources = [s for s in _code_sources(obj) if kind is None or s.codenodes.kind == kind]
    return sources[0] if sources else None


def set_params(name, **values):
    """Change an object's code sliders by name. For particles, point_size sets how big each point
    renders (metres; the made-real points' radius)."""
    src = _code_object(name)
    size = values.pop("point_size", values.pop("point_radius", None))
    if size is not None:
        target = src or bpy.data.objects.get(name)
        if target is None or getattr(target, "codenodes", None) is None or target.codenodes.kind != 'PARTICLES':
            return {"ok": False, "error": f"point_size is for particles, and '{name}' isn't a particles object"}
        target.codenodes.point_radius = max(0.0, float(size))
        if not values:
            from . import live
            err = live.rebuild(target)
            return {"ok": not err, "error": err or None, "point_size": target.codenodes.point_radius,
                    "stats": target.codenodes.stats}
    return api.set_params(src.name if src is not None else name, **values)


def bake(name, frame_start=None, frame_end=None):
    return api.bake(name, frame_start, frame_end)


def bake_to_nodes(name):
    return api.bake_to_nodes(name)


def shape_to_nodes(name):
    return api.shape_to_nodes(name)


def scene():
    """What is in the scene right now, and how it will render."""
    s = bpy.context.scene
    objects = []
    for obj in s.objects:
        entry = {"name": obj.name, "type": obj.type,
                 "location": [round(v, 3) for v in obj.location]}
        cn = getattr(obj, "codenodes", None)
        if cn is not None and cn.enabled:
            entry["codenodes"] = {"kind": cn.kind, "baked": cache.is_baked(obj),
                                  "stats": cn.stats, "error": cn.last_error,
                                  "params": {p.name: round(p.value, 4) for p in cn.params}}
        if obj.type == 'MESH':
            entry["polygons"] = len(obj.data.polygons)
        objects.append(entry)
    return {"ok": True, "frame": s.frame_current, "range": [s.frame_start, s.frame_end],
            "fps": round(s.render.fps / (s.render.fps_base or 1.0), 3),
            "engine": s.render.engine, "camera": s.camera.name if s.camera else None,
            "resolution": [s.render.resolution_x, s.render.resolution_y], "objects": objects,
            "collections": _collections(s)}


def _collections(s):
    """Every collection: its objects, the collections inside it, and whether it is in the scene
    (one taken out to scatter from isn't, so its originals don't render)."""
    in_scene = {c.name for c in s.collection.children_recursive}
    return [{"name": c.name, "objects": [o.name for o in c.objects],
             "children": [child.name for child in c.children], "in_scene": c.name in in_scene}
            for c in bpy.data.collections]


def frame(number):
    bpy.context.scene.frame_set(int(number))
    return {"ok": True, "frame": bpy.context.scene.frame_current}


def _bounds(obj):
    """World-space corners of what an object draws (what its modifiers made, if any)."""
    if any(m.type == 'NODES' for m in obj.modifiers):
        info = measure(obj)                  # already in world space
        centre, half = Vector(info["centre"]), Vector(info["size"]) / 2.0
        return [centre - half, centre + half]
    return [obj.matrix_world @ Vector(c) for c in obj.bound_box]


def look_at(target, distance=None, azimuth=35.0, elevation=22.0, lens=50.0):
    """Point the camera at something from a sensible angle.

    target: an object's name; a list of names (frames them all); a point [x, y, z]; or None
    for the origin. `distance` defaults to whatever frames it. Angles are degrees, around
    the target: azimuth 0 puts the camera at -Y looking along +Y, 90 at +X, 180 at +Y,
    -90 at -X; elevation lifts it above.
    """
    s = bpy.context.scene
    # Anything moved or rotated a moment ago still has a stale matrix_world until the
    # scene is updated, and aiming at that puts the subject out of frame.
    bpy.context.view_layer.update()
    cam = s.camera
    if cam is None:
        cam = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
        s.collection.objects.link(cam)
        s.camera = cam
    point = None
    if isinstance(target, (list, tuple)) and len(target) == 3 and all(
            isinstance(v, (int, float)) for v in target):
        point, names = Vector(target), []
    elif isinstance(target, (list, tuple)):
        names = list(target)
    elif isinstance(target, str):
        names = [target]
    else:
        names = []
    missing = [n for n in names if n not in bpy.data.objects]
    if missing:
        return {"ok": False, "error": f"no object named {', '.join(repr(n) for n in missing)}"}
    if names:
        corners = [c for n in names for c in _bounds(bpy.data.objects[n])]
        low = Vector([min(c[i] for c in corners) for i in range(3)])
        high = Vector([max(c[i] for c in corners) for i in range(3)])
        centre, radius = (low + high) / 2.0, ((high - low).length / 2.0) or 1.0
    elif point is not None:
        centre, radius = point, 2.0
    else:
        centre, radius = Vector((0, 0, 0)), 2.0
    cam.data.lens = lens
    if distance is None:
        # fit the object's radius into the frame, with a margin
        half_fov = math.atan(cam.data.sensor_width / (2.0 * lens))
        distance = radius / max(math.tan(half_fov), 1e-3) * 1.6
    az, el = math.radians(azimuth), math.radians(elevation)
    offset = Vector((math.sin(az) * math.cos(el), -math.cos(az) * math.cos(el), math.sin(el)))
    cam.location = centre + offset * distance
    # a big subject is framed from far away: keep all of it inside what the camera draws
    cam.data.clip_end = max(cam.data.clip_end, (distance + radius) * 2.0)
    direction = centre - cam.location
    cam.rotation_euler = direction.to_track_quat('-Z', 'Y').to_euler()
    return {"ok": True, "camera": cam.name, "distance": round(distance, 3),
            "target": target if names else ([round(v, 3) for v in centre] if point is not None else "origin"),
            "location": [round(v, 3) for v in cam.location]}


LIGHT_STYLES = ("studio", "dark", "flat", "outdoor", "dusk")
_SKY_NODES = ("CN Sky Direction", "CN Sky Split", "CN Sky Height", "CN Sky Ramp")


def _colour(value, what):
    try:
        rgb = [float(c) for c in value][:3]
    except (TypeError, ValueError):
        rgb = []
    if len(rgb) != 3:
        raise ValueError(f"{what} should be [r, g, b] with each 0-1")
    return rgb


def _sky_gradient(world, ground, horizon, zenith):
    """A world that fades from ground colour below the horizon, through the horizon colour,
    to the zenith colour overhead. Made of nodes named "CN Sky …", so the next call replaces it."""
    nodes, links = world.node_tree.nodes, world.node_tree.links
    _clear_sky(world)
    bg = nodes.get("Background")
    coords = nodes.new("ShaderNodeTexCoord")
    split = nodes.new("ShaderNodeSeparateXYZ")
    height = nodes.new("ShaderNodeMapRange")       # direction z, -1..1, to 0..1
    ramp = nodes.new("ShaderNodeValToRGB")
    for node, name in zip((coords, split, height, ramp), _SKY_NODES):
        node.name = node.label = name
    height.inputs["From Min"].default_value, height.inputs["From Max"].default_value = -1.0, 1.0
    stops = ramp.color_ramp.elements
    stops[0].position, stops[0].color = 0.0, (*ground, 1)
    stops[1].position, stops[1].color = 0.72, (*zenith, 1)
    for position, colour in ((0.497, ground), (0.5, horizon)):
        stop = stops.new(position)
        stop.color = (*colour, 1)
    links.new(coords.outputs["Generated"], split.inputs[0])
    links.new(split.outputs["Z"], height.inputs["Value"])
    links.new(height.outputs["Result"], ramp.inputs["Fac"])
    links.new(ramp.outputs["Color"], bg.inputs[0])


def _clear_sky(world):
    nodes = world.node_tree.nodes
    for name in _SKY_NODES:
        node = nodes.get(name)
        if node is not None:
            nodes.remove(node)


def sky_colours(world):
    """The sky light() made: {"zenith", "horizon", "ground", "strength"}, or None if the
    world is something else (an image, say)."""
    if world is None or not world.use_nodes or world.node_tree is None:
        return None
    nodes = world.node_tree.nodes
    bg = nodes.get("Background")
    if bg is None:
        return None
    strength = float(bg.inputs[1].default_value)
    ramp = nodes.get("CN Sky Ramp")
    if ramp is not None and bg.inputs[0].is_linked:
        stops = sorted(ramp.color_ramp.elements, key=lambda e: e.position)
        return {"ground": list(stops[0].color[:3]), "horizon": list(stops[-2].color[:3]),
                "zenith": list(stops[-1].color[:3]), "strength": strength}
    if bg.inputs[0].is_linked:
        return None
    colour = list(bg.inputs[0].default_value[:3])
    return {"ground": colour, "horizon": colour, "zenith": colour, "strength": strength}


def light(style="studio", strength=1.0, sun_elevation=None, sun_azimuth=None, sky=None,
          horizon=None):
    """A lighting setup that photographs well. Renders come out black without one.

    style: studio (three soft area lights), dark (night: a near-black sky and one small cool
    key), flat (even grey), outdoor (afternoon sun, pale sky) or dusk (a low orange sun under
    a sky that fades from orange at the horizon to deep blue overhead).

    sun_elevation / sun_azimuth, in degrees, put the sun where you want it: elevation above
    the horizon (0 sunset, 90 noon); azimuth is the compass direction it shines FROM, with
    0 = +Y (north), 90 = +X (east), 180 = -Y (south, behind a camera that looks along +Y).
    With studio, dark or flat they add a sun (dark: a faint cool moon).
    sky / horizon: [r, g, b] for the sky overhead and at the horizon; either one makes the
    world a gradient between them.

    Each call replaces the lights earlier light() calls made (their names start with "CN "),
    a CN Sun you moved included: give sun_elevation and sun_azimuth instead. Lights the scene
    had of its own stay, and the answer names them.
    """
    if style not in LIGHT_STYLES:
        return {"ok": False, "error": "style must be " + ", ".join(f"'{x}'" for x in LIGHT_STYLES[:-1])
                                      + f" or '{LIGHT_STYLES[-1]}'"}
    try:
        strength = float(strength)
        sky = _colour(sky, "sky") if sky is not None else None
        horizon = _colour(horizon, "horizon") if horizon is not None else None
        sun_elevation = float(sun_elevation) if sun_elevation is not None else None
        sun_azimuth = float(sun_azimuth) if sun_azimuth is not None else None
    except (TypeError, ValueError) as exc:
        return {"ok": False, "error": str(exc) if "should be" in str(exc)
                else "strength, sun_elevation and sun_azimuth are numbers"}
    s = bpy.context.scene
    for obj in [o for o in s.objects if o.type == 'LIGHT' and o.name.startswith("CN ")]:
        bpy.data.objects.remove(obj, do_unlink=True)
    world = s.world
    if world is None:
        world = s.world = bpy.data.worlds.new("World")
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg is None:
        bg = world.node_tree.nodes.new("ShaderNodeBackground")
        bg.name = "Background"
        out = next((n for n in world.node_tree.nodes if n.type == 'OUTPUT_WORLD'), None) \
            or world.node_tree.nodes.new("ShaderNodeOutputWorld")
        world.node_tree.links.new(bg.outputs[0], out.inputs["Surface"])
    _clear_sky(world)

    def add(name, kind, location, energy, size=5.0, colour=(1, 1, 1)):
        data = bpy.data.lights.new(f"CN {name}", kind)
        data.energy = energy * strength
        data.color = colour
        if kind == 'AREA':
            data.size = size
        obj = bpy.data.objects.new(f"CN {name}", data)
        s.collection.objects.link(obj)
        obj.location = location
        obj.rotation_euler = (-Vector(location)).to_track_quat('-Z', 'Y').to_euler()
        return obj

    def add_sun(energy, colour, elevation, azimuth, angle=1.5):
        sun = bpy.data.lights.new("CN Sun", 'SUN')
        sun.energy = energy * strength
        sun.angle = math.radians(angle)
        sun.color = colour
        obj = bpy.data.objects.new("CN Sun", sun)
        s.collection.objects.link(obj)
        el, az = math.radians(elevation), math.radians(azimuth)
        towards = Vector((math.sin(az) * math.cos(el), math.cos(az) * math.cos(el), math.sin(el)))
        obj.rotation_euler = towards.to_track_quat('Z', 'Y').to_euler()
        return {"elevation": round(elevation, 2), "azimuth": round(azimuth % 360, 2)}

    # the style's own sky: (ground, horizon, zenith), and its sun, if it has one
    sun = None
    if style == "studio":
        ground = horizon_c = zenith = (0.05, 0.05, 0.06)
        add("Key", 'AREA', (4, -5, 4), 900)
        add("Fill", 'AREA', (-5, -3, 1.5), 250, size=6, colour=(0.8, 0.86, 1.0))
        add("Rim", 'AREA', (0, 5, 3.5), 500, colour=(1.0, 0.92, 0.85))
        extra_sun = (4.0, (1.0, 0.95, 0.88))
    elif style == "dark":
        # night: a near-black sky and one small cool key, so shapes read and the rest falls away
        ground = horizon_c = zenith = (0.004, 0.004, 0.012)
        add("Key", 'AREA', (4, -4, 3), 300, size=1.5, colour=(0.8, 0.88, 1.0))
        extra_sun = (0.25, (0.7, 0.8, 1.0))        # a moon
    elif style == "flat":
        ground = horizon_c = zenith = (0.5, 0.5, 0.52)
        extra_sun = (4.0, (1.0, 0.95, 0.88))
    elif style == "outdoor":
        # a low afternoon sun and a pale sky: long shadows read terrain and height well
        ground = horizon_c = zenith = (0.42 * 0.9, 0.56 * 0.9, 0.78 * 0.9)
        sun = (4.0, (1.0, 0.93, 0.84), 38.0, 218.0)
    else:  # dusk
        ground, horizon_c, zenith = (0.1, 0.06, 0.05), (0.95, 0.42, 0.16), (0.06, 0.06, 0.2)
        sun = (2.5, (1.0, 0.5, 0.22), 4.0, 250.0, 3.0)
    if sun is None and (sun_elevation is not None or sun_azimuth is not None):
        sun = (*extra_sun, 30.0, 218.0)
    sun_info = None
    if sun is not None:
        energy, colour, elevation, azimuth = sun[:4]
        sun_info = add_sun(energy, colour, sun_elevation if sun_elevation is not None else elevation,
                           sun_azimuth if sun_azimuth is not None else azimuth, *sun[4:])
    if sky is not None or horizon is not None:
        uniform = tuple(ground) == tuple(horizon_c) == tuple(zenith)
        zenith = sky or zenith
        if horizon is not None:
            horizon_c = horizon
        elif uniform:
            horizon_c = [min(1.0, c * 1.6 + 0.08) for c in zenith]  # a sky colour alone: lighter at the horizon
        if uniform:
            ground = [c * 0.3 for c in horizon_c]
    bg.inputs[1].default_value = 1.0
    if len(set(map(tuple, (ground, horizon_c, zenith)))) == 1:
        bg.inputs[0].default_value = (*zenith, 1)
    else:
        _sky_gradient(world, ground, horizon_c, zenith)
    out = {"ok": True, "style": style, "lights": sorted(o.name for o in s.objects
                                                        if o.type == 'LIGHT' and o.name.startswith("CN "))}
    if sun_info:
        out["sun"] = sun_info
    out["sky"] = {k: [round(c, 3) for c in v] for k, v in
                  (("zenith", zenith), ("horizon", horizon_c), ("ground", ground))}
    others = [o.name for o in s.objects if o.type == 'LIGHT' and not o.name.startswith("CN ")]
    if others:
        out["other_lights"] = others
        out["note"] = (f"the scene has other lights too ({', '.join(others)}), which still shine: "
                       "remove them for this style alone")
    return out


def collect(name, objects, parent=None, keep_in_scene=False):
    """Put objects in a collection — to scatter from (keep_in_scene=False takes them out
    of the scene, so the originals do not render), or to name a group of things, like
    everything the trees should keep clear of (keep_in_scene=True).

    A collection inside another (parent=...) is picked as one piece by scatter and
    along_curve, so a tree made of a trunk and a crown stays together.
    """
    if parent and parent == name:
        return {"ok": False, "error": "a collection cannot be inside itself"}
    col = bpy.data.collections.get(name) or bpy.data.collections.new(name)
    missing = [n for n in objects if n not in bpy.data.objects]
    if missing:
        return {"ok": False, "error": f"no object called {', '.join(missing)}"}
    for obj_name in objects:
        obj = bpy.data.objects[obj_name]
        if obj.name not in col.objects:
            col.objects.link(obj)
        if not keep_in_scene:
            for other in list(obj.users_collection):
                if other != col:
                    other.objects.unlink(obj)
    if parent:
        outer = bpy.data.collections.get(parent) or bpy.data.collections.new(parent)
        if col.name not in outer.children:
            outer.children.link(col)
    return {"ok": True, "collection": col.name, "objects": [o.name for o in col.objects],
            "parent": parent}


def material(name, color=(0.8, 0.8, 0.8), roughness=0.5, metallic=0.0, emission=None,
             emission_strength=1.0, variation=0.0, variation_scale=1.0, objects=None):
    """Make or update a simple material, by name, for anything that takes one.

    variation (0-1) breaks up a flat colour with soft noise — ground, stone and wood
    read far better with a little. emission=[r, g, b] makes it glow. objects=[names]
    also puts it on those objects.
    """
    try:
        rgb = [float(c) for c in color][:3]
    except Exception:
        return {"ok": False, "error": "color should be [r, g, b] with each 0-1"}
    try:
        roughness, metallic = float(roughness), float(metallic)
        emission_strength = float(emission_strength)
        emission = [float(c) for c in emission][:3] if emission else None
    except (TypeError, ValueError):
        return {"ok": False, "error": "roughness, metallic and emission_strength are numbers; "
                                      "emission is [r, g, b]"}
    existing = bpy.data.materials.get(name)
    if existing is not None and existing.node_tree is not None and not any(
            n.type == 'BSDF_PRINCIPLED' for n in existing.node_tree.nodes):
        return {"ok": False, "error": f"'{name}' is someone's own shader (it has no Principled "
                                      "BSDF); pick another name rather than replace it"}
    mat = existing or bpy.data.materials.new(name)
    if not getattr(mat, "use_nodes", True):
        mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    bsdf = next((n for n in nodes if n.type == 'BSDF_PRINCIPLED'), None)
    if bsdf is None:
        bsdf = nodes.new("ShaderNodeBsdfPrincipled")
        out = next((n for n in nodes if n.type == 'OUTPUT_MATERIAL'), None) or \
            nodes.new("ShaderNodeOutputMaterial")
        links.new(bsdf.outputs[0], out.inputs[0])
    for node in [n for n in nodes if n.label == "CN variation"]:
        nodes.remove(node)
    bsdf.inputs["Base Color"].default_value = (*rgb, 1.0)
    bsdf.inputs["Roughness"].default_value = float(roughness)
    bsdf.inputs["Metallic"].default_value = float(metallic)
    if variation:
        v = max(0.0, min(1.0, float(variation)))
        coord = nodes.new("ShaderNodeTexCoord")
        noise = nodes.new("ShaderNodeTexNoise")
        mix = nodes.new("ShaderNodeMix")
        for node in (coord, noise, mix):
            node.label = "CN variation"
        noise.inputs["Scale"].default_value = float(variation_scale)
        noise.inputs["Detail"].default_value = 6.0
        mix.data_type = 'RGBA'

        def by_id(sockets, identifier):      # [name] would find the Mix node's float "A"
            return next(s for s in sockets if s.identifier == identifier)
        by_id(mix.inputs, "A_Color").default_value = (*[c * (1 - 0.5 * v) for c in rgb], 1.0)
        by_id(mix.inputs, "B_Color").default_value = (*[min(1.0, c * (1 + 0.6 * v))
                                                        for c in rgb], 1.0)
        links.new(coord.outputs["Object"], noise.inputs["Vector"])
        links.new(noise.outputs["Fac"], by_id(mix.inputs, "Factor_Float"))
        links.new(by_id(mix.outputs, "Result_Color"), bsdf.inputs["Base Color"])
    if emission:
        bsdf.inputs["Emission Color"].default_value = (*[float(c) for c in emission][:3], 1.0)
        bsdf.inputs["Emission Strength"].default_value = float(emission_strength)
    else:
        bsdf.inputs["Emission Strength"].default_value = 0.0
    mat.diffuse_color = (*rgb, 1.0)
    assigned = []
    for obj_name in objects or []:
        obj = bpy.data.objects.get(obj_name)
        if obj is None or not hasattr(obj.data, "materials"):
            return {"ok": False, "error": f"no object called '{obj_name}' that can take a material"}
        # An object made by code_node shows what its hidden code object builds, and takes its
        # material from there: put it on both, so either name does what was asked.
        for target in [obj] + [src for src in _code_sources(obj) if hasattr(src.data, "materials")]:
            if target.data.materials:
                target.data.materials[0] = mat
            else:
                target.data.materials.append(mat)
            assigned.append(target.name)
    out = {"ok": True, "material": mat.name, "on": assigned}
    notes, warnings = [], []
    for obj_name in objects or []:
        _material_shows(bpy.data.objects[obj_name], mat, notes, warnings)
    if notes:
        out["notes"] = notes
    if warnings:
        out["warnings"] = warnings
    return out


def _evaluated_materials(obj):
    depsgraph = bpy.context.evaluated_depsgraph_get()
    depsgraph.update()
    geometry = obj.evaluated_get(depsgraph).evaluated_geometry()
    names = set()
    mesh = geometry.mesh
    if mesh is not None and len(mesh.polygons):
        # the materials faces really use: a mesh can list one that no face points at
        import numpy as np
        index = np.zeros(len(mesh.polygons), np.int32)
        mesh.polygons.foreach_get("material_index", index)
        slots = list(mesh.materials)
        for i in np.unique(index):
            if 0 <= i < len(slots) and slots[i]:
                names.add(slots[i].original.name)
    if geometry.pointcloud is not None:
        names |= {m.original.name for m in geometry.pointcloud.materials if m}
    return names, geometry


def _material_shows(obj, mat, notes, warnings):
    """Geometry Nodes can paint over the object's own material (a Set Material after a code node,
    say). Make the asked-for material the one that shows, or say why it can't."""
    if not any(m.type == 'NODES' and m.node_group for m in obj.modifiers):
        looks = sorted(m.name for m in getattr(obj.data, "materials", []) if m and m.get("codenodes_part_look"))
        if looks:
            notes.append(f"'{obj.name}': parts with their own color lines keep them ({', '.join(looks)}); "
                         f"'{mat.name}' shows on the parts without one")
        return
    names, geometry = _evaluated_materials(obj)
    # A Code Shape's parts with their own color lines keep their own materials ("<shape> · <part>")
    looks = {n for n in names if (m := bpy.data.materials.get(n)) is not None and m.get("codenodes_part_look")}
    if looks:
        shown = "the parts without one" if mat.name in names else "no part: every part has one"
        notes.append(f"'{obj.name}': parts with their own color lines keep them "
                     f"({', '.join(sorted(looks))}); '{mat.name}' shows on {shown}")
        names -= looks
    if mat.name in names or not names:
        return                            # it shows (no materials from the nodes: the slot does)
    if len(names) > 1:
        warnings.append(f"'{obj.name}' is drawn with {', '.join(sorted(names))}, which its Geometry Nodes "
                        "choose: set those through its inputs (nodes_use values) rather than here")
        return
    for mod in [m for m in obj.modifiers if m.type == 'NODES' and m.node_group]:
        tree = mod.node_group
        setters = [n for n in tree.nodes if n.bl_idname == "GeometryNodeSetMaterial"
                   and not n.inputs["Material"].is_linked]
        for node in setters:
            node.inputs["Material"].default_value = mat
        if setters:
            notes.append(f"'{obj.name}': its nodes set the material themselves, so "
                         f"{', '.join(repr(n.name) for n in setters)} in '{tree.name}' now set '{mat.name}'")
            continue
        out = next((n for n in tree.nodes if n.bl_idname == "NodeGroupOutput" and n.is_active_output), None)
        geo_in = next((i for i in out.inputs if i.type == 'GEOMETRY' and i.is_linked), None) if out else None
        if geo_in is None:
            continue
        link = geo_in.links[0]
        setter = tree.nodes.new("GeometryNodeSetMaterial")
        setter.name = setter.label = "CN Material"
        setter.location = (out.location.x - 200, out.location.y - 160)
        setter.inputs["Material"].default_value = mat
        source = link.from_socket
        tree.links.remove(link)
        tree.links.new(source, setter.inputs["Geometry"])
        tree.links.new(setter.outputs["Geometry"], geo_in)
        notes.append(f"'{obj.name}': its nodes made their own materials, so a Set Material "
                     f"('CN Material') now goes last in '{tree.name}'")
    names, _ = _evaluated_materials(obj)
    if mat.name not in names:
        warnings.append(f"'{obj.name}' still shows {', '.join(sorted(names))}: its Geometry Nodes choose "
                        "the material (a linked Set Material, say); change it there with nodes_edit")


def render(path=None, samples=48, width=800, engine='CYCLES', denoise=True, aspect=0.66):
    """Render the current frame to a PNG and return its path, to be looked at."""
    s = bpy.context.scene
    if s.camera is None:
        look_at(None)
    previous = (s.render.engine, s.render.resolution_x, s.render.resolution_y, s.render.filepath)
    try:
        s.render.engine = engine
    except TypeError:
        return {"ok": False, "error": f"unknown render engine '{engine}'"}
    if engine == 'CYCLES':
        s.cycles.samples = int(samples)
        s.cycles.use_denoising = bool(denoise)
    s.render.resolution_x = int(width)
    s.render.resolution_y = max(1, int(width * aspect))
    out = _out_path(path, "render")
    s.render.filepath = out
    from . import render_ops
    sources = render_ops.gpu_sources()
    temporary = []
    try:
        # GPU nodes take turns with the renderer: made real first, then this frame renders
        temporary = render_ops.prepare_frame(s, s.frame_current, sources)
        bpy.ops.render.render(write_still=True)
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    finally:
        render_ops.finish(sources, temporary)
        s.render.engine, s.render.resolution_x, s.render.resolution_y, s.render.filepath = previous
    return {"ok": True, "path": out, "frame": s.frame_current, "engine": engine,
            "exists": os.path.exists(out)}


def viewport(path=None):
    """A screenshot of the 3D viewport — quicker than a render, and shows overlays."""
    window = next((w for w in bpy.context.window_manager.windows), None)
    area = next((a for a in window.screen.areas if a.type == 'VIEW_3D'), None) if window else None
    if area is None:
        return {"ok": False, "error": "no 3D viewport is open (is Blender running with a window?)"}
    out = _out_path(path, "viewport")
    try:
        _draw_viewport(area, out)
        how = "drawn"
    except Exception:
        # A plain screenshot catches anything on top (the splash, a menu), so it is the fallback.
        with bpy.context.temp_override(window=window, area=area):
            bpy.ops.screen.screenshot_area(filepath=out)
        how = "screenshot"
    return {"ok": True, "path": out, "exists": os.path.exists(out), "how": how}


def _draw_viewport(area, out, max_side=1600):
    """Draw the 3D view offscreen, as it is shaded, from its own camera — unaffected by
    popups, other windows, or Blender being minimised."""
    import gpu
    import numpy as np
    space = area.spaces.active
    region = next(r for r in area.regions if r.type == 'WINDOW')
    scale = min(1.0, max_side / max(region.width, region.height))
    w, h = max(1, int(region.width * scale)), max(1, int(region.height * scale))
    rv3d = space.region_3d
    offscreen = gpu.types.GPUOffScreen(w, h)
    try:
        ctx = bpy.context
        offscreen.draw_view3d(ctx.scene, ctx.view_layer, space, region, rv3d.view_matrix,
                              rv3d.window_matrix, do_color_management=True)
        with offscreen.bind():
            buf = gpu.state.active_framebuffer_get().read_color(0, 0, w, h, 4, 0, 'UBYTE')
        buf.dimensions = w * h * 4
        pixels = np.asarray(buf, dtype=np.float32) / 255.0
    finally:
        offscreen.free()
    pixels[3::4] = 1.0
    image = bpy.data.images.new("codenodes viewport", w, h, alpha=False)
    try:
        image.pixels.foreach_set(pixels)
        image.filepath_raw = out
        image.file_format = 'PNG'
        image.save()
    finally:
        bpy.data.images.remove(image)


# ---- Geometry Nodes ---------------------------------------------------------------------
# Blender's own nodes, read and written as plain data, so a setup can be built, understood
# and edited rather than only generated.

NODES_GUIDE = """\
Working with Geometry Nodes here:

1. Look before you build. nodes_library() lists ready-made, tested capabilities (terrain
   with river/road carving, scatter, walls and wall networks, rooms from a floor plan,
   roofs, stairs, bridges over gaps, water…); nodes_use builds one. Prefer composing those over
   writing everything from scratch. A floor plan or wall network is one curve object with
   several splines: curve(name, splines=[[...], [...]]).
2. nodes_find("words") finds node types; nodes_describe(type) gives exact socket names,
   which take a field ("field": true), and what each dropdown accepts. Never guess a
   socket name.
3. nodes_write builds a tree from a description:
     {"interface": [{"socket": "Geometry", "type": "NodeSocketGeometry"},
                    {"socket": "Height", "type": "NodeSocketFloat", "default_value": 2,
                     "min_value": 0, "max_value": 10, "description": "..."},
                    {"socket": "Geometry", "in_out": "OUTPUT", "type": "NodeSocketGeometry"}],
      "nodes": [{"name": "in", "type": "NodeGroupInput"},
                {"name": "grid", "type": "GeometryNodeMeshGrid",
                 "values": {"Size X": 10, "Vertices X": 50}},
                {"name": "math", "type": "ShaderNodeMath", "settings": {"operation": "MULTIPLY"}},
                {"name": "out", "type": "NodeGroupOutput"}],
      "links": [{"from": ["grid", "Mesh"], "to": ["out", "Geometry"]}]}
   Sockets can be named plainly. Positions are optional; it lays the tree out. Group
   inputs become the sliders on the modifier, so expose what someone would tune.
   Nodes with sockets you add (Capture Attribute, Repeat/Simulation zones, Menu Switch,
   Index Switch, Bake) take "items", e.g. {"capture_items": [{"name": "Height",
   "data_type": "FLOAT"}]}; a zone's input node says "pairs_with": its output node.
4. To understand an existing tree: nodes_explain(group) in words, nodes_read(group) as data.
5. To change one: nodes_edit(group, [ops]) for small changes — it keeps everything else,
   including values tuned on the modifier. Rewrite with nodes_write only for big changes.
6. Always nodes_check afterwards: it reports what geometry came out (mesh, curves,
   points, instances, size) and any problems, like a field wired into a socket that
   takes a single value. Then render or grab the viewport and look at it.

Common traps: Distribute Points in Poisson mode has "Density Max", not "Density";
Index Switch starts as Float, so set data_type to GEOMETRY to switch geometry;
instances are cheap, so only Realize Instances when something needs the real mesh.
"""


def nodes_help():
    """How to work with Geometry Nodes here, and how big the surface is."""
    from .gn import catalog
    info = catalog.summary()
    info["guide"] = NODES_GUIDE
    try:
        from .gn import library
        info["capabilities"] = sorted(library.CAPABILITIES)
    except ImportError:
        pass
    return info


def nodes_find(words="", detail=False, limit=40):
    """Look up node types by plain words — 'distribute points', 'curve to mesh', 'noise'.

    With detail=True each one comes back with its sockets, which of them take a field,
    and what its dropdowns accept.
    """
    from .gn import catalog
    return catalog.search(words, limit=limit, detail=detail)


def nodes_describe(name):
    """One node type in full: every socket, whether it takes a field, and its settings."""
    from .gn import catalog
    return {"ok": "error" not in catalog.describe(name), **catalog.describe(name)}


def nodes_list():
    """The node groups in this file."""
    groups = []
    for tree in bpy.data.node_groups:
        groups.append({"name": tree.name, "kind": tree.bl_idname, "nodes": len(tree.nodes),
                       "users": tree.users,
                       "inputs": [i.name for i in tree.interface.items_tree
                                  if i.item_type == 'SOCKET' and i.in_out == 'INPUT']})
    return {"ok": True, "groups": groups}


def nodes_read(group):
    """An existing node tree as plain data — every node, setting, value and link."""
    from .gn import serialize
    tree = bpy.data.node_groups.get(group)
    if tree is None:
        return _no_group(group)
    return {"ok": True, **serialize.read(tree)}


def nodes_explain(group):
    """An existing tree in plain words: what goes in, what each node does, what comes out,
    what is not connected to anything, and anything that looks wrong."""
    from .gn import explain
    tree = bpy.data.node_groups.get(group)
    if tree is None:
        return _no_group(group)
    return {"ok": True, **explain.explain(tree)}


def _no_group(group):
    return {"ok": False, "error": f"no node group called '{group}'. There is: "
                                  f"{', '.join(t.name for t in bpy.data.node_groups) or 'nothing'}"}


def nodes_write(description, name=None, apply_to=None):
    """Build a node tree from plain data, replacing one of the same name.

    For a small change to an existing tree, nodes_edit is safer and much shorter.
    """
    from .gn import serialize
    warnings = []
    try:
        tree = serialize.write(description, name=name, warnings=warnings)
    except serialize.BuildError as exc:
        return {"ok": False, "error": str(exc)}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    result = {"ok": True, "group": tree.name, "nodes": len(tree.nodes), "links": len(tree.links),
              "warnings": warnings}
    if apply_to:
        result["applied"] = nodes_apply(apply_to, tree.name)
        if not result["applied"].get("ok"):
            result["ok"] = False
            result["error"] = f"the tree was built, but not put on '{apply_to}': {result['applied'].get('error')}"
    return result


def nodes_edit(group, ops):
    """Small changes to an existing tree — set values, add, link, insert, remove, rename,
    add or change group inputs. All or nothing: if one step fails, none are applied."""
    from .gn import edit, serialize
    tree = bpy.data.node_groups.get(group)
    if tree is None:
        return _no_group(group)
    try:
        result = edit.apply(tree, ops)
    except serialize.BuildError as exc:
        return {"ok": False, "error": str(exc), "note": "nothing was changed"}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}",
                "note": "nothing was changed"}
    for obj in bpy.data.objects:
        if any(m.type == 'NODES' and m.node_group == tree for m in obj.modifiers):
            obj.update_tag()
    return {"ok": True, "group": tree.name, **result}


def nodes_apply(object_name, group):
    """Put a node group on an object as a Geometry Nodes modifier."""
    obj = bpy.data.objects.get(object_name)
    tree = bpy.data.node_groups.get(group)
    if tree is None:
        return {"ok": False, "error": f"no node group called '{group}'"}
    created = False
    if obj is None:
        # a tree that makes its own geometry needs nothing but somewhere to live
        if not object_name or not isinstance(object_name, str):
            return {"ok": False, "error": "give the name of an object (one that doesn't exist yet is made)"}
        obj = bpy.data.objects.new(object_name, bpy.data.meshes.new(object_name))
        bpy.context.scene.collection.objects.link(obj)
        created = True
    elif obj.type not in ('MESH', 'CURVE', 'POINTCLOUD', 'VOLUME', 'CURVES', 'GREASEPENCIL'):
        return {"ok": False, "error": f"'{object_name}' is a {obj.type.lower()}, which can't carry Geometry Nodes"}
    mod = next((m for m in obj.modifiers if m.type == 'NODES' and m.node_group == tree), None)
    if mod is None:
        mod = obj.modifiers.new(group, 'NODES')
        mod.node_group = tree
    out = {"ok": True, "object": obj.name, "group": tree.name, "modifier": mod.name}
    if created:
        out["created"] = True
    return out


# ---- buildings: spec -> plan -> building -> equipment -> verify (factory/) ---------------------

def plan_site(spec=None, name="Factory", seed=1, example=None):
    """Plan a building from a spec: site size, spaces with areas and types, closeness
    ratings (A E I O U X), material flow, equipment and rules. Returns the plan as a text
    grid, every space's rectangle, measured problems and a picture. `example` starts from
    one of the example specs (see `assets`); keys in `spec` then replace the example's."""
    from .factory import tools
    return tools.plan_site(spec, name, seed, example)


def edit_plan(name, ops, seed=None):
    """Change a planned building: swap / move / resize / add_space / remove_space /
    relation / flow / rule / site / add_equipment / remove_equipment / set_equipment /
    resolve. Only swaps and moves keep the arrangement exactly; other edits re-solve
    starting from it, so untouched spaces tend to stay."""
    from .factory import tools
    return tools.edit_plan(name, ops, seed)


def build_plan(name):
    """Build a planned building in Blender: slabs, painted zones, walls with the plan's
    doors, docks and windows cut in, roof, stairs, columns, lights."""
    from .factory import tools
    return tools.build_plan(name)


def place_equipment(name, items=None, seed=None, repair=True):
    """Lay out the plan's equipment (plus `items`, added to the spec) and build it:
    conveyors, fenced robot cells, rack rows with forklift aisles, machines in rows."""
    from .factory import tools
    return tools.place_equipment(name, items, seed, repair)


def verify(name, renders=True, repair=True, views=("plan", "iso", "walk")):
    """Check a building by measurement: areas, outside walls, collisions, aisles, service
    clearance, the walk to an exit, robot reach, floating parts, mesh intersections and
    that every opening is really cut. Repairs the layout when it can; renders set views."""
    from .factory import tools
    return tools.verify(name, renders, repair, tuple(views))


def assets(kind=None):
    """The parametric generators (equipment and building parts) with their sliders,
    clearances and joints, the space types, the rules, and example specs to start from."""
    from .factory import tools
    return tools.assets(kind)


def nodes_library():
    """The ready-made capabilities: what each does, and its inputs with their ranges."""
    from .gn import library
    return {"ok": True, "capabilities": library.manifest(),
            "how": "nodes_use(capability, object=..., values={input name: value})"}


def _set_modifier_inputs(obj, mod, values):
    """Set a Geometry Nodes modifier's inputs by their names. Returns what went wrong."""
    problems = []
    tree = mod.node_group
    inputs = {i.name: i for i in tree.interface.items_tree
              if i.item_type == 'SOCKET' and i.in_out == 'INPUT'}
    places = {"NodeSocketObject": "objects", "NodeSocketCollection": "collections",
              "NodeSocketMaterial": "materials", "NodeSocketImage": "images"}
    for label, value in (values or {}).items():
        item = inputs.get(label)
        if item is None:
            problems.append(f"'{tree.name}' has no input '{label}'. It has: "
                            + ", ".join(n for n in inputs if inputs[n].socket_type
                                        != "NodeSocketGeometry"))
            continue
        if item.socket_type in places:
            if value in (None, ""):
                value = None
            else:
                found = getattr(bpy.data, places[item.socket_type]).get(str(value))
                if found is None:
                    problems.append(f"'{label}' wants a {places[item.socket_type][:-1]} called "
                                    f"'{value}', and there is none")
                    continue
                value = found
        elif isinstance(value, (list, tuple)):
            value = list(value)
        try:
            mod_inputs.of(mod)[item.identifier] = value
        except Exception as exc:
            problems.append(f"'{label}' will not take {value!r}: {exc}")
    obj.update_tag()
    return problems


def nodes_use(capability, object=None, values=None, name=None, refresh=False):
    """Build a ready-made capability and put it on an object, with its inputs set by name.

    With no object, a new empty one is made for it. Curve-following capabilities (wall,
    wall_network, rooms, stairs, water, path_bridge, along_curve) belong on a curve object
    — make one with `curve` (several splines for wall_network and rooms). The
    capability's group is shared: if it exists it is reused as it is (keeping any edits);
    refresh=True rebuilds it from the library.
    """
    from .gn import library, serialize
    warnings = []
    try:
        tree = library.build(capability, name=name, warnings=warnings, refresh=refresh)
    except KeyError as exc:
        return {"ok": False, "error": str(exc.args[0])}
    except serialize.BuildError as exc:
        return {"ok": False, "error": f"the capability did not build: {exc}"}
    except Exception as exc:
        return {"ok": False, "error": f"the capability did not build: {type(exc).__name__}: {exc}"}
    obj = bpy.data.objects.get(object) if object else None
    if object and obj is None:
        return {"ok": False, "error": f"no object called '{object}'. Make a curve with `curve`, "
                                      "or leave object out to get a new empty object"}
    if obj is None:
        obj = bpy.data.objects.new(tree.name.replace("CN ", ""), bpy.data.meshes.new(tree.name))
        bpy.context.scene.collection.objects.link(obj)
    mod = next((m for m in obj.modifiers if m.type == 'NODES' and m.node_group == tree), None)
    if mod is None:
        mod = obj.modifiers.new(tree.name.replace("CN ", ""), 'NODES')
        mod.node_group = tree
    problems = _set_modifier_inputs(obj, mod, values)
    warnings += _empty_materials(obj, mod)
    result = {"ok": not problems, "object": obj.name, "group": tree.name, "modifier": mod.name,
              "warnings": warnings}
    if problems:
        result["error"] = "; ".join(problems)
    try:
        result["made"] = measure(obj)
    except Exception as exc:
        result["made"] = {"error": f"{type(exc).__name__}: {exc}"}
    return result


def _empty_materials(obj, mod):
    """A terrain's empty Cliff Material would leave steep ground without a material (white): it
    follows Material until it is given one of its own."""
    values = mod_inputs.of(mod)
    slots = [(item.name, item.identifier) for item in mod.node_group.interface.items_tree
             if item.item_type == 'SOCKET' and item.in_out == 'INPUT'
             and item.socket_type == 'NodeSocketMaterial']
    chosen = {name: values.get(ident) for name, ident in slots}
    given = [m for m in chosen.values() if m is not None]
    if not given:
        return []
    out = []
    for name, ident in slots:
        if chosen[name] is not None:
            continue
        if name == "Cliff Material" and chosen.get("Material") is not None:
            values[ident] = chosen["Material"]
            obj.update_tag()
            out.append(f"Cliff Material was empty, so steep ground would render white: it uses "
                       f"'{chosen['Material'].name}' too for now; give it a rock material for cliffs")
    return out


def _plain(v):
    """A socket value as plain JSON: numbers stay, vectors and colours become lists, objects names."""
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    if isinstance(v, bpy.types.ID):
        return v.name
    try:
        return [float(x) for x in v]
    except TypeError:
        return str(v)


def code_node(kind="mesh", code=None, template=None, name=None, object=None, values=None, make_real=True):
    """A code node inside Geometry Nodes: geometry made by code, with the code's settings and
    sliders as inputs on the node. What a person gets from Add › Mesh › CodeNodes.

    Without `object` (or with a name that doesn't exist yet) it adds a new object named `name`
    whose Geometry Nodes tree holds one code node wired to the output. With the name of an
    object that already has a code node it updates that node: `code` replaces its code,
    `values` sets its inputs by name ({"major": 1.2, "Count": 500000}). kind is "mesh" (a GPU
    Surface: `float sdf(vec3 p)`), "particles" (GPU Particles: spawn/update), "deform" (GPU
    Mesh: `void deform(inout Vertex v)` on the mesh wired into it) or "shape"; `template`
    picks a starting template by name instead of `code`. GPU nodes are drawn live on the GPU;
    `make_real` (default on) puts a To Geometry node after a new one so it's real geometry that
    renders and that later nodes can use. The result names the object, its tree, the node
    group and the hidden source object whose code it runs.
    """
    from . import gn_link, live
    kinds = {"mesh": 'MESH', "shape": 'SHAPE', "particles": 'PARTICLES', "deform": 'DEFORM'}
    if kind == "stage":
        return {"ok": False, "error": "a stage goes into an existing chain: use code_stage(object, template=...)"}
    if kind not in kinds:
        return {"ok": False, "error": f"kind must be one of {', '.join(kinds)}"}
    obj = bpy.data.objects.get(object) if object else None
    renamed = None
    if obj is None and name and name in bpy.data.objects:
        same = bpy.data.objects[name]
        if any(gn_link.source_of(n.node_tree) is not None
               and gn_link.source_of(n.node_tree).codenodes.kind == kinds[kind]
               for _t, n in gn_link.host_code_nodes(same)):
            obj, object = same, name      # the same name again (a retry, say): update that object
        else:
            renamed = name
    found = gn_link.host_code_nodes(obj) if obj is not None else []
    if obj is not None and not found:
        return {"ok": False, "error": f"'{object}' has no code node. Leave object out to make a new "
                                      "one, or use nodes_* to edit its Geometry Nodes"}
    err = ""
    if found:
        tree, node = found[0]
        src = gn_link.source_of(node.node_tree)
        if code is not None or template:
            try:
                source = code if code is not None else gn_link.template(src.codenodes.kind, template)
            except KeyError as exc:
                return {"ok": False, "error": str(exc.args[0])}
            before = _declared_defaults(src.codenodes.kind, src.codenodes.text.as_string())
            src.codenodes.text.from_string(source)
            err = live.rebuild(src) or ""
            gn_link.sync_interface(node.node_tree, src)
            # sliders keep their values through a code edit, but a default the edit changed is the new value
            moved = False
            for key, default in _declared_defaults(src.codenodes.kind, source).items():
                sock = node.inputs.get(key)
                if (key in before and before[key] != default and key not in (values or {})
                        and sock is not None and sock.type in ('VALUE', 'INT')):
                    sock.default_value = int(round(default)) if sock.type == 'INT' else float(default)
                    moved = True
            if moved:
                gn_link.sync()
                err = live.rebuild(src) or err
            _show_template(src, node, None if code is not None and not _is_template(src, code) else
                           (template or src.codenodes.template_key))
    else:
        try:
            source = code if code is not None else None
            label = name or template or None
            obj, tree, node, err = gn_link.add_object(kinds[kind], template or None, source=source,
                                                      label=label, make_real=bool(make_real))
        except KeyError as exc:
            return {"ok": False, "error": str(exc.args[0])}
        wanted = object or name           # the object gets exactly the name asked for
        if wanted and obj.name != wanted and wanted not in bpy.data.objects:
            obj.name = wanted
        src = gn_link.source_of(node.node_tree)
        gn_link.sync()
        err = live.rebuild(src) or err or ""
    real = next((l.to_node for l in tree.links if l.from_node == node and l.to_node.type == 'GROUP'
                 and gn_link.is_make_real(l.to_node.node_tree)), None)
    if real is None:                             # after a chain of stages it follows the last of them
        real = next((n for n in tree.nodes if n.type == 'GROUP' and n.node_tree is not None
                     and gn_link.is_make_real(n.node_tree)), None)
    stages = [n for t, n in gn_link.host_code_nodes(obj) if t == tree and n != node]
    problems, notes = [], []
    for key, value in (values or {}).items():
        sock = node.inputs.get(key)
        if sock is None and real is not None:
            sock = real.inputs.get(key)          # Resolution / Max Points / When live on To Geometry
        if sock is None:                         # a slider of one of the chain's stages
            where = key.split(".", 1) if "." in key else None
            owners = [n for n in stages if n.inputs.get(where[1] if where else key) is not None
                      and (not where or where[0] in (n.node_tree.name, n.node_tree.name.split("· ")[-1]))]
            if len(owners) == 1:
                sock = owners[0].inputs.get(where[1] if where else key)
            elif len(owners) > 1:
                names = [n.node_tree.name.split("· ")[-1] for n in owners]
                problems.append(f"'{key}' is on several stages ({', '.join(names)}): say which, as '{names[0]}.{key}'")
                continue
        if sock is None:
            have = [s.name for s in node.inputs] + ([s.name for s in real.inputs] if real is not None else [])
            for n in stages:
                label = n.node_tree.name.split("· ")[-1]
                have += [f"{label}.{s.name}" for s in n.inputs if s.name and getattr(s, "default_value", None) is not None
                         and not s.name.startswith("✎")]
            problems.append(f"no input '{key}' (it has: {', '.join(have)})")
            continue
        if sock.type == 'GEOMETRY':
            # geometry comes in through a wire: an object's name wires that object in
            feed = bpy.data.objects.get(value) if isinstance(value, str) else None
            if feed is None:
                problems.append(f"'{key}' takes geometry, wired in: give the name of an object to use as it")
                continue
            if feed == obj:
                problems.append(f"'{key}' can't take '{value}': that is the object the node is on")
                continue
            info = tree.nodes.new("GeometryNodeObjectInfo")
            info.transform_space = 'RELATIVE'
            info.inputs["Object"].default_value = feed
            info.location = (sock.node.location.x - 220, sock.node.location.y - 160)
            for link in [l for l in tree.links if l.to_socket == sock]:
                tree.links.remove(link)
            tree.links.new(info.outputs["Geometry"], sock)
            wired = f"'{value}' is wired into '{key}' (Object Info, as it sits in the scene)"
            if not feed.hide_render or not feed.hide_get():
                wired += f"; '{value}' itself still shows too: hide it if only the result should"
            notes.append(wired)
            continue
        try:
            if sock.bl_idname == "NodeSocketObject" and isinstance(value, str):
                value = bpy.data.objects.get(value)
            sock.default_value = value
        except (TypeError, ValueError, AttributeError) as exc:
            problems.append(f"{key}: {exc}")
    if values:
        gn_link.sync()
        err = live.rebuild(src) or err
    s = src.codenodes
    from . import gn_sockets
    try:                                         # the header says what the code did just now, not last time
        gn_sockets.update_status(node.node_tree, src, [node])
    except Exception:
        pass
    result = {"ok": not err and not problems, "object": obj.name, "tree": tree.name,
              "node": node.node_tree.name, "source": src.name, "kind": s.kind.lower(),
              "inputs": {sock.name: _plain(getattr(sock, "default_value", None)) for sock in node.inputs},
              "status": node.label, "stats": s.stats}
    if real is not None:
        result["make_real"] = {sock.name: _plain(getattr(sock, "default_value", None)) for sock in real.inputs}
    elif s.kind in gn_link.GPU_KINDS and not any(n.type == 'GROUP' and n.node_tree is not None
                                                 and gn_link.is_make_real(n.node_tree) for n in tree.nodes):
        result["note"] = ("drawn live on the GPU only; call again with make_real on a new object, or add a To "
                          "Geometry node after it, to get real geometry")
    if "⚠" in (s.stats or ""):                 # a shape's checks: a part that floats free, a cut that cuts nothing
        result["warning"] = s.stats.split("⚠", 1)[1].strip()
    scene = bpy.context.scene
    if s.kind == 'PARTICLES' and scene.frame_current <= scene.frame_start:
        notes.append(f"the timeline is at its first frame ({scene.frame_current}), where particles have just "
                     "been born: set_frame(96), say, lets them move before a render or viewport look")
    if renamed:
        notes.append(f"an object called '{renamed}' that isn't this kind of code node exists already, "
                     f"so this one is '{obj.name}'")
    if notes:
        result["note"] = "; ".join(notes + ([result["note"]] if result.get("note") else []))
    if err or problems:
        result["error"] = "; ".join([e for e in (err,) if e] + problems)
        if not found:
            result["error"] += (f" (the object '{obj.name}' is made all the same: call again with "
                                f"name='{obj.name}' to fix its code, or remove it)")
    return result


def _declared_defaults(kind, source):
    """{slider: default} as the code declares them (nothing if the code doesn't read)."""
    try:
        if kind == 'SHAPE':
            from .shapes import parse
            return {name: float(default) for name, default, _lo, _hi in parse(source).params}
        from . import decl
        return {prm.name: float(prm.default) for prm in decl.parse(source).params}
    except Exception:
        return {}


def _is_template(src, code):
    from . import gn_link
    key = src.codenodes.template_key
    try:
        return bool(key) and code.strip() == gn_link.template(src.codenodes.kind, key).strip()
    except KeyError:
        return False


def _show_template(src, node, key):
    """The node's Template menu names where its code came from: a template, or Custom once the code
    was replaced. The menu and the source change together, or not at all: a menu left on a template
    the source no longer names would load that template over the code."""
    from . import gn_sockets
    sock = node.inputs.get("Template")
    want = key or gn_sockets.CUSTOM
    if sock is None or sock.is_linked or src.codenodes.template_key == (key or ""):
        return
    before = src.codenodes.template_key
    try:
        sock.default_value = want
        if sock.default_value != want:
            raise ValueError(want)
        src.codenodes.template_key = key or ""
    except (TypeError, ValueError):
        try:
            sock.default_value = before or gn_sockets.CUSTOM
        except (TypeError, ValueError):
            pass
        src.codenodes.template_key = before


def code_stage(object, template=None, code=None, name=None, after=None, values=None):
    """Add a GPU Stage node to an object's chain of code nodes and wire it in.

    A stage is one step you write: `behave(p, dt)` / `born(p)` / `look(p)` for particles, `warp(q)` for
    particles or meshes, `deform(v)` for meshes, or only functions for other nodes (`// @out func`).
    Its code declares its own sockets (`// @in float|int|color|func ...`, `// @out func|attr ...`).
    It goes after `after` (a node group name, e.g. "Code · Wander") or at the end of the object's
    chain, before its To Geometry node if there is one. Returns its node group name and sockets.
    """
    from . import gn_link, gn_sockets, live
    obj = bpy.data.objects.get(object)
    found = gn_link.host_code_nodes(obj) if obj is not None else []
    if not found:
        return {"ok": False, "error": f"'{object}' has no code nodes; make one with code_node first"}
    tree = found[0][0]
    by_group = {n.node_tree.name: n for _t, n in found}
    if after:
        prev = by_group.get(after)
        if prev is None:
            return {"ok": False, "error": f"no code node '{after}' (there are: {', '.join(by_group)})"}
    else:
        head = next((n for _t, n in found if gn_link.source_of(n.node_tree).codenodes.kind
                     in ('PARTICLES', 'DEFORM')), found[0][1])
        prev, seen = head, {head.name}
        while True:
            nxt = gn_link._next_stage(tree, prev, "Particles", "Particles") \
                or gn_link._next_stage(tree, prev, "Mesh", "Mesh") or gn_link._next_stage(tree, prev, "Geometry", "Mesh")
            if nxt is None or nxt.name in seen:
                break
            seen.add(nxt.name)
            prev = nxt
    try:
        group, err = gn_link.create('STAGE', template, name, code)
    except KeyError as exc:
        return {"ok": False, "error": str(exc.args[0])}
    node = gn_link.insert(tree, group, (prev.location.x + prev.width + 60, prev.location.y))
    node.width = 200
    src = gn_link.source_of(group)
    d = gn_sockets.decls_of(src)
    stream = None
    if d.takes_particles() and prev.outputs.get("Particles") is not None:
        stream = ("Particles", "Particles")
    elif d.takes_mesh():
        out = prev.outputs.get("Mesh") or prev.outputs.get("Geometry")
        if out is not None and out.bl_idname == "NodeSocketGeometry":
            stream = (out.name, "Mesh")
    if stream is not None:
        out = prev.outputs[stream[0]]
        targets = [l.to_socket for l in tree.links if l.from_socket == out]
        for l in [l for l in tree.links if l.from_socket == out]:
            tree.links.remove(l)
        tree.links.new(out, node.inputs[stream[1]])
        new_out = node.outputs.get(stream[1])
        for sock in targets:
            if new_out is not None:
                try:
                    tree.links.new(new_out, sock)
                except RuntimeError:
                    pass
    gn_link.sync()
    problems = []
    for key, value in (values or {}).items():
        sock = node.inputs.get(key)
        if sock is None:
            problems.append(f"no input '{key}' (it has: {', '.join(s.name for s in node.inputs)})")
            continue
        try:
            sock.default_value = value
        except (TypeError, ValueError) as exc:
            problems.append(f"{key}: {exc}")
    gn_link.sync()
    live.rebuild(src)
    head_err = ""
    from . import links
    for h in links.heads_of(src):
        ho = bpy.data.objects.get(h)
        if ho is not None:
            head_err = links.check_compile(ho) or head_err
    msg = "; ".join(e for e in [err, head_err] + problems if e)
    return {"ok": not msg, "object": obj.name, "tree": tree.name, "node": group.name, "after": prev.name,
            "wired": bool(stream), "inputs": [s.name for s in node.inputs], "outputs": [s.name for s in node.outputs],
            "status": node.label, **({"error": msg} if msg else {})}


def nodes_set_inputs(object, values, modifier=None):
    """Change the sliders on an object's Geometry Nodes modifier, by input name."""
    obj = bpy.data.objects.get(object)
    if obj is None:
        return {"ok": False, "error": f"no object called '{object}'"}
    mods = [m for m in obj.modifiers if m.type == 'NODES' and m.node_group is not None]
    if modifier:
        mods = [m for m in mods if m.name == modifier]
    if not mods:
        return {"ok": False, "error": f"'{object}' has no Geometry Nodes modifier"
                                      + (f" called '{modifier}'" if modifier else "")}
    if len(mods) > 1 and not modifier:
        return {"ok": False, "error": "it has several; say which modifier: "
                                      + ", ".join(m.name for m in mods)}
    problems = _set_modifier_inputs(obj, mods[0], values)
    if problems:
        return {"ok": False, "error": "; ".join(problems)}
    return {"ok": True, "object": obj.name, "modifier": mods[0].name, "made": measure(obj)}


def curve(name, points=None, cyclic=False, smooth=True, splines=None):
    """Make or reshape a curve object through the given points — a path, the line of a
    wall, a river. smooth=True makes an auto-handled Bezier, False a straight polyline.

    splines=[[points], [points], ...] makes several in one object instead: a network of
    walls (wall_network) or a floor plan of room outlines (rooms, with cyclic=True).
    """
    if splines is None:
        if points is None:
            return {"ok": False, "error": "give points, or splines (a list of point lists)"}
        splines = [points]
    parsed = []
    try:
        for pts in splines:
            parsed.append([tuple(float(c) for c in list(p)[:3]) + (0.0,) * (3 - len(list(p)[:3]))
                           for p in pts])
    except Exception:
        return {"ok": False, "error": "points should be a list of [x, y] or [x, y, z]"}
    if not parsed or any(len(pts) < 2 for pts in parsed):
        return {"ok": False, "error": "each curve needs at least two points"}
    obj = bpy.data.objects.get(name)
    if obj is not None and obj.type != 'CURVE':
        return {"ok": False, "error": f"'{name}' exists and is not a curve"}
    if obj is None:
        data = bpy.data.curves.new(name, 'CURVE')
        obj = bpy.data.objects.new(name, data)
        bpy.context.scene.collection.objects.link(obj)
    data = obj.data
    data.dimensions = '3D'
    data.splines.clear()
    length = 0.0
    for pts in parsed:
        if smooth:
            spline = data.splines.new('BEZIER')
            spline.bezier_points.add(len(pts) - 1)
            for bp, p in zip(spline.bezier_points, pts):
                bp.co = p
                bp.handle_left_type = bp.handle_right_type = 'AUTO'
        else:
            spline = data.splines.new('POLY')
            spline.points.add(len(pts) - 1)
            for sp, p in zip(spline.points, pts):
                sp.co = (*p, 1.0)
        spline.use_cyclic_u = bool(cyclic)
        length += sum(((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2) ** 0.5
                      for a, b in zip(pts, pts[1:] + (pts[:1] if cyclic else [])))
    result = {"ok": True, "object": obj.name, "points": sum(len(p) for p in parsed),
              "cyclic": bool(cyclic), "length": round(length, 3)}
    if len(parsed) > 1:
        result["splines"] = len(parsed)
    return result


def web_page(path, sliders=None, objects=None, static=None, overrides=None, title="Level",
             subtitle="", lighting=None):
    """Write the scene as a self-contained interactive web page (three.js), with sliders
    for modifier inputs: [{"object", "input", "values": [...], "label"?, "unit"?}].

    Every slider position is built here first; objects a slider changes indirectly are
    found and baked with it. static lists objects to export once regardless;
    overrides sets inputs only for the export (a lower terrain resolution, say).

    The page lights the scene the way it is lit here: its sun, its other lamps and the sky
    light() made (a gradient included); the answer's "lighting" says what it used. lighting
    changes that for the page only: {"sun": {"elevation", "azimuth", "color", "strength"}
    or null for none, "sky", "horizon", "ground": [r, g, b], "ambient": number}.
    Point clouds come along as small spheres.
    """
    from . import web
    try:
        return web.export_page(path, objects=objects, sliders=sliders or [], static=static or [],
                               overrides=overrides, title=title, subtitle=subtitle,
                               lighting_override=lighting)
    except web.WebError as exc:
        return {"ok": False, "error": str(exc)}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def web_shape(path, object=None, source=None, title=None, subtitle="", colors=None,
              color=None, roughness=0.45, metalness=0.0):
    """A page that rebuilds a Code Shape in the browser at any slider value — no baking.

    Give the shape object (its code and the slider values tuned on it), or the source.
    colors: {part name: [r, g, b]}. Parts that cut other parts are refused (they need
    Blender); use web_page for those.
    """
    from . import web
    values = None
    if object:
        obj = _code_object(object, 'SHAPE')
        if obj is None:
            return {"ok": False, "error": f"'{object}' is not a Code Shape object"}
        source = obj.codenodes.text.as_string()
        values = {p.name: p.value for p in obj.codenodes.params}
        title = title or object
    if not source:
        return {"ok": False, "error": "give a shape object or its source"}
    kwargs = {"title": title or "Shape", "subtitle": subtitle, "colors": colors, "values": values,
              "roughness": roughness, "metalness": metalness}
    if color is not None:
        kwargs["color"] = color
    try:
        return web.shape_page(bpy.path.abspath(path), source, **kwargs)
    except web.WebError as exc:
        return {"ok": False, "error": str(exc)}


VGEO_HOME = "https://github.com/quacktheplanet/solidsuzanne"


def _vgeo():
    """Solid Suzanne's VGEO add-on, if it is installed: its package, enabled here if need be."""
    import sys
    cls = getattr(bpy.types, "VGEO_OT_virtualize", None)
    if cls is None:
        import addon_utils
        for mod in addon_utils.modules():
            name = mod.__name__
            if name == "vgeo" or name.endswith(".vgeo"):
                try:
                    addon_utils.enable(name, default_set=True)
                except Exception:
                    pass
                break
        cls = getattr(bpy.types, "VGEO_OT_virtualize", None)
    if cls is None:
        return None
    name = cls.__module__                 # "vgeo", or "bl_ext.<repository>.vgeo" as an extension
    while name:
        mod = sys.modules.get(name)
        if mod is not None and hasattr(mod, "stream"):
            return mod
        name = name.rpartition(".")[0]
    return sys.modules.get(cls.__module__)


def virtualize(object, web=None, remove_source=False, cluster_size=128, chunks=0, page=True):
    """Hand an object to Solid Suzanne's VGEO add-on: its geometry becomes a cluster-LOD
    hierarchy (a .vgeo file) and a proxy that streams only the detail the view needs, so a
    mesh of millions of triangles renders in EEVEE and Cycles with its materials.

    object: any mesh object, a code node's or a capability's included (what its modifiers make
    is what gets virtualized). The original is hidden and kept (remove_source=True deletes it).
    A scatter (an object whose nodes place copies of other objects) is virtualized by its
    copies: each object it places is virtualized once, and VGEO instancers draw every copy.
    web: a folder to also write the web version to (a .vgeow file, its WebGPU viewer and a
    page). cluster_size: triangles per cluster (32-256); chunks: streaming regions (0 automatic).
    Needs the VGEO add-on (Blender 5.1+) with its native library for this platform.
    """
    obj = bpy.data.objects.get(object) if isinstance(object, str) else None
    if obj is None:
        return {"ok": False, "error": f"no object called '{object}'"}
    if obj.type != 'MESH':
        return {"ok": False, "error": f"'{obj.name}' is a {obj.type.lower()}; VGEO takes mesh objects"}
    pkg = _vgeo()
    if pkg is None:
        return {"ok": False, "error": "the VGEO add-on (Solid Suzanne) isn't installed in this Blender: "
                                      f"install it from {VGEO_HOME} and enable it, then call again"}
    if getattr(obj, "vgeo", None) is not None and obj.vgeo.uid:
        return {"ok": False, "error": f"'{obj.name}' is already a VGEO proxy; give its source "
                                      "instead, or write it for the web with vgeo_web"}
    native = getattr(pkg, "native", None)
    if native is not None and not native.available():
        try:
            native.lib()
        except RuntimeError as exc:
            return {"ok": False, "error": f"VGEO's native library can't load here: {exc}. It is built per "
                                          f"platform; see {VGEO_HOME} for building it"}
    try:
        cluster_size, chunks = int(cluster_size), int(chunks)
    except (TypeError, ValueError):
        return {"ok": False, "error": "cluster_size and chunks are whole numbers"}
    if not 32 <= cluster_size <= 256:
        return {"ok": False, "error": "cluster_size is 32 to 256 triangles"}
    if bpy.context.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    layer = bpy.context.view_layer
    layer.update()
    if obj.name not in layer.objects:
        return {"ok": False, "error": f"'{obj.name}' isn't in the scene's view layer"}
    import importlib
    import time
    started = time.time()
    try:
        scatter = importlib.import_module(pkg.__name__ + ".scatter")
        placed = scatter.scatter_instances(obj, bpy.context.evaluated_depsgraph_get())
    except (ImportError, AttributeError):
        scatter, placed = None, {}
    if placed:
        return _virtualize_copies(pkg, scatter, obj, placed, web, cluster_size, chunks, page, started)
    proxy = _virtualize_one(obj, remove_source, cluster_size, chunks)
    if isinstance(proxy, str):
        return {"ok": False, "error": proxy}
    v = proxy.vgeo
    source_name = None if remove_source else obj.name
    out = {"ok": True, "object": proxy.name, "source": source_name,
           "file": bpy.path.abspath(v.path), "bytes": int(v.file_bytes),
           "triangles": int(v.source_triangles), "seconds": round(time.time() - started, 2)}
    try:
        rt = pkg.stream.runtime_for(proxy)
        if rt.asset is not None:
            out["levels"] = len(rt.asset.level_errors())
    except Exception:
        pass
    out["note"] = (f"'{proxy.name}' streams its detail from the .vgeo file as the view moves (renders "
                   f"included); the file is {_vgeo_where(v)}. "
                   + ("The original is deleted." if remove_source else
                      f"'{source_name}' is hidden and kept; VGEO's Restore Source brings it back."))
    if web:
        made = _vgeo_web(pkg, proxy, web, page)
        if not made.get("ok"):
            out["web_error"] = made["error"]
        else:
            out["web"] = made
    return out


def _vgeo_where(v):
    return ("in the vgeo folder beside the .blend" if v.path.startswith("//") else
            "in Blender's user data folder, since the .blend isn't saved yet (save first to keep it beside it)")


def _virtualize_one(obj, remove_source, cluster_size, chunks):
    """VGEO's Virtualize Mesh on one object: its proxy, or what went wrong."""
    from . import gn_link
    layer = bpy.context.view_layer
    for other in layer.objects:
        other.select_set(False)
    if obj.name in layer.objects:
        obj.hide_set(False)
        obj.select_set(True)
        layer.objects.active = obj
    try:
        with bpy.context.temp_override(active_object=obj, object=obj, selected_objects=[obj]):
            done = bpy.ops.vgeo.virtualize('EXEC_DEFAULT', remove_source=bool(remove_source),
                                           max_triangles=cluster_size, target_chunks=max(0, chunks))
    except RuntimeError as exc:
        why = str(exc).strip()
        gpu_only = [n for _t, n in gn_link.host_code_nodes(obj)
                    if gn_link.source_of(n.node_tree).codenodes.kind in gn_link.GPU_KINDS]
        if gpu_only and not any(m.type == 'NODES' and m.node_group and any(
                g.type == 'GROUP' and g.node_tree and gn_link.is_make_real(g.node_tree)
                for g in m.node_group.nodes) for m in obj.modifiers):
            why += (" (its code nodes are drawn on the GPU only: code_node with make_real, or a To "
                    "Geometry node after them, makes real geometry to virtualize)")
        return f"VGEO couldn't virtualize '{obj.name}': {why}"
    if 'FINISHED' not in done:
        return f"VGEO didn't virtualize '{obj.name}' ({', '.join(done)})"
    proxy = layer.objects.active
    if proxy is None or not getattr(proxy, "vgeo", None) or not proxy.vgeo.uid:
        proxy = next((p for p in bpy.data.objects if p.vgeo.uid and not p.vgeo.slot_of
                      and p.vgeo.source == obj), None)
    return proxy if proxy is not None else f"VGEO made no proxy for '{obj.name}'"


def _set_aside(pkg, proxy):
    """VGEO puts a proxy in its source's collections: for an object a scatter places, that is the
    collection the scatter picks from, which would then place the proxy's pieces too. Proxies of
    placed objects live in a hidden collection of their own instead (the instancers draw them)."""
    scene = bpy.context.scene
    aside = bpy.data.collections.get("VGEO Meshes")
    if aside is None:
        aside = bpy.data.collections.new("VGEO Meshes")
    if aside.name not in scene.collection.children:
        scene.collection.children.link(aside)
    aside.hide_render = True
    family = [proxy] + list(proxy.children_recursive)
    for ob in family:
        for col in list(ob.users_collection):
            if col != aside:
                col.objects.unlink(ob)
        if ob.name not in aside.objects:
            aside.objects.link(ob)
    try:
        pkg.stream.link_chunks(proxy)        # its streamed pieces' collection follows it
    except Exception:
        pass
    layer = bpy.context.view_layer.layer_collection.children.get(aside.name)
    if layer is not None:
        layer.hide_viewport = True


def _virtualize_copies(pkg, scatter, obj, placed, web, cluster_size, chunks, page, started):
    """A scatter: virtualize each object it places (once), then let VGEO instancers draw the copies."""
    import time
    meshes = []
    for ob in placed:
        proxy = scatter.proxy_for(ob)
        if proxy is None:
            proxy = _virtualize_one(ob, False, cluster_size, chunks)
            if isinstance(proxy, str):
                return {"ok": False, "error": proxy}
        _set_aside(pkg, proxy)
        meshes.append({"object": ob.name, "proxy": proxy.name, "copies": len(placed[ob]),
                       "file": bpy.path.abspath(proxy.vgeo.path), "bytes": int(proxy.vgeo.file_bytes),
                       "triangles": int(proxy.vgeo.source_triangles)})
    layer = bpy.context.view_layer
    for other in layer.objects:
        other.select_set(False)
    obj.select_set(True)
    layer.objects.active = obj
    try:
        with bpy.context.temp_override(active_object=obj, object=obj, selected_objects=[obj]):
            done = bpy.ops.vgeo.virtualize_instances('EXEC_DEFAULT')
    except RuntimeError as exc:
        why = str(exc).strip()
        if "id properties not supported" in why:
            why = (f"this VGEO sets Geometry Nodes modifier inputs the Blender 5.1 way, which Blender "
                   f"{bpy.app.version_string} refuses (5.2 moved them to modifier.properties.inputs): its "
                   "instances.py needs updating. The placed meshes are virtualized: "
                   + ", ".join(m["proxy"] for m in meshes))
        return {"ok": False, "error": f"VGEO couldn't take over the copies '{obj.name}' places: {why}"}
    if 'FINISHED' not in done:
        return {"ok": False, "error": f"VGEO didn't take over the copies '{obj.name}' places ({', '.join(done)})"}
    made = [o for o in bpy.data.objects if o.get(getattr(scatter, "MADE_PROP", "")) == obj.name
            and o.vgeo_inst.uid]
    out = {"ok": True, "object": obj.name, "instancers": [o.name for o in made], "meshes": meshes,
           "copies": sum(m["copies"] for m in meshes), "seconds": round(time.time() - started, 2)}
    out["note"] = (f"'{obj.name}' places its copies as before, but VGEO's instancers draw them ("
                   f"{', '.join(out['instancers'])}): each copy streams the detail its distance needs. The placed "
                   "objects were virtualized once each (their .vgeo files are "
                   f"{_vgeo_where(bpy.data.objects[meshes[0]['proxy']].vgeo)}). VGEO's Restore Instances undoes it. "
                   "Moving a slider of the scatter means calling virtualize again.")
    if web:
        out["web_error"] = ("the web export writes one virtualized mesh: call vgeo_web with one of the "
                            f"proxies ({', '.join(m['proxy'] for m in meshes)})")
    return out


def _vgeo_web(pkg, proxy, folder, page=True):
    import importlib
    folder = bpy.path.abspath(folder)
    try:
        webexport = importlib.import_module(pkg.__name__ + ".webexport")
        made = webexport.export(proxy, folder, bool(page))
    except (RuntimeError, OSError) as exc:
        return {"ok": False, "error": f"the web export failed: {exc}"}
    files = [os.path.join(folder, f) for f in made["files"]]
    out = {"ok": True, "folder": folder, "asset": os.path.join(folder, made["asset"]),
           "bytes": int(made["bytes"]), "files": files}
    if page:
        out["page"] = next((f for f in files if f.endswith(".html")), None)
        out["serve"] = ("serve the folder (python -m http.server) and open the page: the viewer needs "
                        "WebGPU (Chrome or Edge, recent Safari or Firefox) and fetches the finer levels "
                        "as the view needs them")
    return out


def vgeo_web(object, path, page=True):
    """Write a VGEO proxy (what virtualize made) for the web again: the .vgeow file, its WebGPU
    viewer and a page, in the folder `path`."""
    obj = bpy.data.objects.get(object) if isinstance(object, str) else None
    if obj is None:
        return {"ok": False, "error": f"no object called '{object}'"}
    pkg = _vgeo()
    if pkg is None:
        return {"ok": False, "error": f"the VGEO add-on (Solid Suzanne) isn't installed: see {VGEO_HOME}"}
    if not getattr(obj, "vgeo", None) or not obj.vgeo.uid:
        return {"ok": False, "error": f"'{obj.name}' isn't a VGEO proxy: virtualize it first"}
    return _vgeo_web(pkg, obj, path, page)


def save(path, overwrite=False):
    """Save a copy of the scene as a .blend, to open or hand over later. The file that is open
    stays the open file. An existing file is only replaced with overwrite=True."""
    path = bpy.path.abspath(path)
    if not path.lower().endswith(".blend"):
        path += ".blend"
    if os.path.exists(path) and not overwrite:
        return {"ok": False, "error": f"'{path}' exists already; pass overwrite=True to replace it"}
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=path, copy=True)
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    return {"ok": True, "path": path, "bytes": os.path.getsize(path), "objects": len(bpy.data.objects)}


def web_live(path, object):
    """A page that runs an object's GPU code nodes live in the browser (WebGL2): its particle
    chains, GPU Surfaces and mesh chains, with every node's sliders as page controls. The same
    code that draws in the viewport, so nothing is baked and it animates.

    object: the object whose Geometry Nodes hold the code nodes (what code_node made).
    path: the .html to write, or a folder (index.html goes in it). The runtime is copied next
    to it; serve the folder to open the page.

    Shapes and ordinary Geometry Nodes are not GPU code: use web_shape and nodes_to_code.
    """
    from . import webgl
    host = bpy.data.objects.get(object) if object else None
    if host is None:
        return {"ok": False, "error": f"no object called '{object}'"}
    try:
        bundles = webgl.host_bundles(host)
    except webgl.NotPackable as exc:
        return {"ok": False, "error": f"{exc}. This page is for GPU code nodes (code_node with kind particles, "
                                      f"mesh or deform); for a shape use web_shape, for a node tree nodes_to_code"}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    path = bpy.path.abspath(path)
    if not path.endswith(".html"):
        path = os.path.join(path, "index.html")
    webgl.export_bundles(bundles, path)
    return {"ok": True, "path": path, "bytes": os.path.getsize(path), "files": [path],
            "nodes": [{"name": b.get("name"), "kind": b.get("kind"),
                       "sliders": [s.get("label") or s.get("name") for s in b.get("sliders", [])]} for b in bundles],
            "serve": "one file with everything inside: open it, or serve its folder "
                     "(python -m http.server); it needs WebGL2"}


def nodes_to_code(path, object=None, group=None, modifier=None, gpu=True, page=True, title=None):
    """Nodes to Code: a Geometry Nodes tree as a JavaScript module that builds the same thing
    in a browser or game — no Blender, no baking.

    object: an object with a Geometry Nodes modifier (its tree, with the values set on it), or
    group: a node group by name. path: the .js file to write; the runtime it imports is copied
    next to it (codenodes_gn.js, codenodes_game.js, codenodes_three.js, codenodes_rapier.js),
    and with page=True an index.html that shows it with three.js.

    The module has build(params) — real geometry, the same as Blender's — and, when the tree
    ends in nodes that only move vertices, a gpu form: the tree as a vertex shader with the
    sliders as uniforms. codenodes_game.js turns what build() answers into collision shapes
    (box, hulls, simplified mesh, heightfield...), levels of detail and meshlets.

    A tree that uses a node this can't write yet is still exported, frozen: the same module
    around the mesh Blender built. The answer says so ("live": False) and names the node.
    GPU deform code nodes (and their stages) are written as their own GLSL ("code" in the
    answer): build() runs them with WebGL2 and the gpu form puts them in the vertex shader.
    """
    from .gn import tocode
    target = None
    if object:
        target = bpy.data.objects.get(object)
        if target is None:
            return {"ok": False, "error": f"there is no object called '{object}'"}
    elif group:
        target = bpy.data.node_groups.get(group)
        if target is None:
            return _no_group(group)
    if target is None:
        return {"ok": False, "error": "give an object with a Geometry Nodes modifier, or a node group"}
    path = bpy.path.abspath(path)
    if not path.endswith(".js"):
        path = os.path.join(path, bpy.path.clean_name(object or group).lower() + ".js")
    report = tocode.export(target, path, modifier=modifier, gpu=gpu)
    if not report.get("ok"):
        return report
    if page:
        name = "index.html" if not os.path.exists(os.path.join(os.path.dirname(path), "index.html")) \
            or page == "index.html" else os.path.splitext(os.path.basename(path))[0] + ".html"
        if isinstance(page, str) and page.endswith(".html"):
            name = page
        report["page"] = tocode.write_page(os.path.join(os.path.dirname(path), name), os.path.basename(path),
                                           title or object or group)
        report["serve"] = "serve the folder (python -m http.server) and open the page"
    import json
    return json.loads(json.dumps(report, default=str))


def _surface(name):
    """((BVH tree in world space, a height above it), error) for what an object draws: its evaluated
    mesh, nodes included."""
    from mathutils.bvhtree import BVHTree
    obj = bpy.data.objects.get(name or "")
    if obj is None:
        return None, f"there is no object called '{name}'"
    depsgraph = bpy.context.evaluated_depsgraph_get()
    evaluated = obj.evaluated_get(depsgraph)
    try:
        mesh = evaluated.to_mesh()
    except RuntimeError:
        mesh = None
    if mesh is None or not len(mesh.polygons):
        if mesh is not None:
            evaluated.to_mesh_clear()
        return None, f"'{name}' has no surface to stand on (no faces)"
    world = obj.matrix_world
    verts = [world @ v.co for v in mesh.vertices]
    polys = [list(p.vertices) for p in mesh.polygons]
    evaluated.to_mesh_clear()
    # (tree, height just above it): a ray from far away loses precision (single floats)
    return (BVHTree.FromPolygons(verts, polys), max(v.z for v in verts) + 1.0), None


def ground(object, x, y):
    """The height of an object's surface (a terrain, a floor) at world x, y, looking straight
    down from above it: {"z", "normal"}, or hit False when nothing is below that point."""
    from mathutils import Vector
    found, err = _surface(object)
    if found is None:
        return {"ok": False, "error": err}
    tree, top = found
    hit = tree.ray_cast(Vector((float(x), float(y), top)), Vector((0.0, 0.0, -1.0)))
    if hit[0] is None:
        return {"ok": True, "hit": False, "x": x, "y": y,
                "note": f"nothing of '{object}' is below ({x}, {y}); measure() gives its size and centre"}
    return {"ok": True, "hit": True, "x": x, "y": y, "z": round(hit[0].z, 5),
            "normal": [round(c, 4) for c in hit[1].normalized()]}


def place(object, location=None, rotation=None, scale=None, on=None):
    """Move, turn or scale an object (the whole object, with everything its nodes make).

    location [x, y, z] in metres; rotation [x, y, z] in degrees; scale a number or [x, y, z].
    on: another object (a terrain) to stand it on: its x and y stay (or come from location) and
    its z becomes that surface's height there, so the object's origin sits on the ground. An
    object built from z = 0 up (a code shape, a tree) then stands on it.
    """
    obj = bpy.data.objects.get(object or "")
    if obj is None:
        return {"ok": False, "error": f"there is no object called '{object}'"}
    if location is not None:
        loc = list(location)
        if len(loc) == 2:
            loc.append(obj.location.z)
        obj.location = [float(v) for v in loc[:3]]
    if rotation is not None:
        obj.rotation_mode = 'XYZ'
        obj.rotation_euler = [math.radians(float(v)) for v in list(rotation)[:3]]
    if scale is not None:
        obj.scale = [float(scale)] * 3 if isinstance(scale, (int, float)) else [float(v) for v in list(scale)[:3]]
    out = {"ok": True, "object": obj.name}
    if on:
        if on == obj.name:
            return {"ok": False, "error": "an object can't stand on itself"}
        below = ground(on, obj.location.x, obj.location.y)
        if not below.get("ok"):
            return below
        if not below.get("hit"):
            return {"ok": False, "error": f"'{on}' isn't below ({obj.location.x:.3g}, {obj.location.y:.3g}): "
                                          "give a location over it"}
        obj.location.z = below["z"]
        out["ground"] = below["z"]
    bpy.context.view_layer.update()
    out.update(location=[round(v, 4) for v in obj.location],
               rotation=[round(math.degrees(v), 3) for v in obj.rotation_euler],
               scale=[round(v, 4) for v in obj.scale])
    return out


def measure(obj):
    """What an object's modifiers actually produce: mesh, curves, points and instances,
    and the size of all of it together. Instances count — to_mesh() would miss them."""
    depsgraph = bpy.context.evaluated_depsgraph_get()
    depsgraph.update()
    evaluated = obj.evaluated_get(depsgraph)
    info = {"verts": 0, "faces": 0, "curves": 0, "points": 0, "instances": 0}
    geometry = evaluated.evaluated_geometry()
    if geometry.mesh is not None:
        info["verts"], info["faces"] = len(geometry.mesh.vertices), len(geometry.mesh.polygons)
    if geometry.curves is not None:
        info["curves"] = len(geometry.curves.curves)
    if geometry.pointcloud is not None:
        info["points"] = len(geometry.pointcloud.points)
    instances = geometry.instances_pointcloud()
    if instances is not None:
        info["instances"] = len(instances.points)
    lo, hi, seen = [1e30] * 3, [-1e30] * 3, False
    for inst in depsgraph.object_instances:
        owner = inst.parent if inst.is_instance else inst.object
        if owner is None or owner.original != obj.original:
            continue
        if not inst.is_instance and (inst.object.type not in ('MESH', 'POINTCLOUD', 'CURVES')
                                     or not (info["verts"] or info["points"])):
            # an empty mesh sits at the origin, and a curve object's own box is its
            # legacy curve; what its modifiers made arrives as instances
            continue
        for corner in inst.object.bound_box:
            world = inst.matrix_world @ Vector(corner)
            lo = [min(a, b) for a, b in zip(lo, world)]
            hi = [max(a, b) for a, b in zip(hi, world)]
            seen = True
    info["size"] = [round(b - a, 3) for a, b in zip(lo, hi)] if seen else [0.0, 0.0, 0.0]
    info["centre"] = [round((a + b) / 2, 3) for a, b in zip(lo, hi)] if seen else [0.0] * 3
    return info


def nodes_check(group, on=None):
    """Build the group on an object and report what actually comes out, plus anything
    that looks wrong in the tree. The quickest way to tell whether a setup works."""
    from .gn import serialize
    tree = bpy.data.node_groups.get(group)
    if tree is None:
        return _no_group(group)
    temporary, added = None, None
    obj = bpy.data.objects.get(on) if on else None
    if on and obj is None:
        return {"ok": False, "error": f"no object called '{on}'"}
    if obj is None:
        temporary = bpy.data.objects.new(f"{group} check", bpy.data.meshes.new("check"))
        bpy.context.scene.collection.objects.link(temporary)
        obj = temporary
        mod = obj.modifiers.new("check", 'NODES')
        mod.node_group = tree
    elif not any(m.type == 'NODES' and m.node_group == tree for m in obj.modifiers):
        # measure the group on that object, not the object without it
        added = obj.modifiers.new("CodeNodes check", 'NODES')
        added.node_group = tree
    try:
        info = measure(obj)
        empty = not any(info[k] for k in ("verts", "curves", "points", "instances"))
        note = None
        if empty:
            note = ("nothing came out. Common causes: the Group Output is not connected, a "
                    "selection removed everything, or the setup expects input geometry — "
                    "try nodes_check with on= an object it is meant for.")
        return {"ok": True, "group": group, **info, "note": note,
                "problems": serialize.validate(tree), "unused": serialize.unused(tree)}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    finally:
        if added is not None:
            obj.modifiers.remove(added)
        if temporary is not None:
            data = temporary.data
            bpy.data.objects.remove(temporary, do_unlink=True)
            if data.users == 0:
                bpy.data.meshes.remove(data)


def code(name):
    """The code currently driving an object, so it can be edited rather than replaced."""
    obj = _code_object(name)
    if obj is None:
        return {"ok": False, "error": f"no CodeNodes object named '{name}'"}
    out = {"ok": True, "name": obj.name, "kind": obj.codenodes.kind,
           "code": obj.codenodes.text.as_string(), "text": obj.codenodes.text.name}
    host = bpy.data.objects.get(name)
    others = [s.name for s in _code_sources(host) if s != obj] if host is not None and host != obj else []
    if others:
        out["also"] = others                 # the object's other code nodes (stages): ask for one by name
    return out


def remove(name, delete_cache=False):
    """Remove an object. One that code_node made takes its hidden code objects ("CN · …") and
    the node groups only it used along."""
    obj = bpy.data.objects.get(name)
    if obj is None:
        return {"ok": False, "error": f"no object named '{name}'"}
    if delete_cache:
        cache.detach(obj, remove_files=True, name=name)
    sources = _code_sources(obj)
    groups = [m.node_group for m in obj.modifiers if m.type == 'NODES' and m.node_group is not None]
    particles.forget(name)
    bpy.data.objects.remove(obj, do_unlink=True)
    out = {"ok": True, "removed": name}
    also = []
    for src in sources:
        # a code object another object's nodes still run stays
        if any(src in _code_sources(o) for o in bpy.data.objects if o != src):
            continue
        also.append(src.name)
        particles.forget(src.name)
        bpy.data.objects.remove(src, do_unlink=True)

    # node groups nothing uses any more (Blender would drop them on save anyway), inner ones too
    pending, seen = list(groups), set()
    while pending:
        tree = pending.pop()
        if tree is None or tree.name in seen or tree.library is not None:
            continue
        seen.add(tree.name)
        if tree.users > (1 if tree.use_fake_user else 0) or tree.use_fake_user:
            continue
        pending += [n.node_tree for n in tree.nodes if n.type == 'GROUP' and n.node_tree is not None]
        also.append(f"node group '{tree.name}'")
        bpy.data.node_groups.remove(tree)
    if also:
        out["also_removed"] = also
    return out
