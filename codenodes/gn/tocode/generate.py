"""The JavaScript module a tree becomes: build(), and where it can be had, the GPU form.

    generate(ir, assets, values) -> {"js": text, "report": {...}}

No Blender needed. A tree that can't be written as code raises compiler.Unsupported;
frozen() writes a module with the same shape around geometry Blender has already built.
"""

from __future__ import annotations

import base64
import json
import os
import re

from .compiler import (GLSL_TYPE, Assets, Compiler, Glsl, GpuUnsupported, Top, Unsupported,
                       _group_output)

RUNTIME_DIR = os.path.join(os.path.dirname(__file__), "runtime")
RUNTIME_FILES = ("codenodes_gn.js", "codenodes_game.js", "codenodes_three.js", "codenodes_rapier.js")
_KIND_NAMES = {"float": "FLOAT", "int": "INT", "bool": "BOOLEAN", "vec": "VECTOR", "color": "COLOR",
               "str": "STRING", "rot": "ROTATION", "geo": "GEOMETRY", "mat": "MATERIAL",
               "obj": "OBJECT", "coll": "COLLECTION", "image": "IMAGE"}


def _indent(lines, by="  "):
    out = []
    for line in lines:
        out += [by + part if part else part for part in line.split("\n")]
    return "\n".join(out)


def _glsl_library():
    with open(os.path.join(RUNTIME_DIR, "codenodes_gn.glsl"), encoding="utf-8") as f:
        text = f.read()
    parts = re.split(r"^// ==== (\w+) ====\n", text, flags=re.M)
    return {parts[i]: parts[i + 1].strip("\n") for i in range(1, len(parts), 2)}


def _b64(array):
    return base64.b64encode(bytes(memoryview(array).cast("B"))).decode("ascii")


def _mesh_literal(data):
    """The JavaScript that carries a mesh inside the module (binary as base64)."""
    fields = [f'positions: gn.f32("{_b64(data["positions"])}")',
              f'faceOffsets: gn.i32("{_b64(data["faceOffsets"])}")',
              f'cornerVerts: gn.i32("{_b64(data["cornerVerts"])}")']
    if data.get("sharp") is not None and len(data["sharp"]):
        fields.append(f'sharp: gn.u8("{_b64(data["sharp"])}")')
    if data.get("materialIndex") is not None and len(data["materialIndex"]) and any(data["materialIndex"]):
        fields.append(f'materialIndex: gn.i32("{_b64(data["materialIndex"])}")')
    if data.get("materials"):
        fields.append(f'materials: {json.dumps(data["materials"])}')
    if data.get("edges") is not None:
        fields.append(f'edges: gn.i32("{_b64(data["edges"])}")')
    return "gn.lazyMesh(() => ({ " + ", ".join(fields) + " }))"


def _inputs_js(comp, own_key):
    rows = []
    for e in comp.inputs:
        row = {"name": e["name"], "type": _KIND_NAMES.get(e["kind"], "OTHER")}
        for key in ("default", "min", "max", "subtype"):
            if key in e:
                row[key] = e[key]
        if e.get("about"):
            row["about"] = e["about"]
        if "fixed" in e:
            row["fixed"] = e["fixed"]["datablock"] if isinstance(e["fixed"], dict) else None
        if e.get("replaceable"):
            row["takes"] = "GEOMETRY"             # build({ name: geometry }) stands in for the object
        text = json.dumps(row)
        if e.get("geometry"):
            default = f'DATA[{json.dumps(own_key)}]' if own_key else "() => gn.EMPTY"
            text = text[:-1] + f', "default": {default}' + "}"
        rows.append("  " + text + ",")
    return "[\n" + "\n".join(rows) + "\n]" if rows else "[]"


def _object_notes(comp):
    """Say plainly which other objects are inside the module, and that they are copies."""
    notes = []
    for o in comp.objects:
        what = "collection" if o.get("collection") else "object"
        text = (f"the {what} '{o['object']}' is written into the module as it stood at export: "
                "it does not follow its own sliders or later edits")
        if o["replaceable"]:
            text += f". build({{ {json.dumps(o['input'])}: geometry }}) puts another geometry in its place"
        elif o["input"]:
            text += f" (input '{o['input']}')"
        notes.append(text)
    return notes


def _output(ir):
    out_node = _group_output(ir)
    if out_node is None:
        raise Unsupported("the tree has no Group Output")
    sock = next((s for s in ir["nodes"][out_node]["inputs"] if s["type"] == "GEOMETRY"), None)
    if sock is None:
        raise Unsupported("the tree has no geometry output")
    return out_node, sock


def _own_geometry(comp, assets):
    if not comp.uses_own_geometry:
        return None
    data = assets.own_geometry()
    if data is None:
        return None
    comp.data["own"] = data
    return "own"


def generate(ir, assets=None, values=None, runtime="./codenodes_gn.js", want_gpu=True):
    assets = assets or Assets()
    comp = Compiler(ir, assets, values)
    out_node, sock = _output(ir)
    top = Top(comp.names)
    result = top.use(comp.input_val(comp.root, out_node, sock))
    body = top.lines + [f"return {result};"]

    gpu_js, gpu_report = None, {"available": False, "reason": "not asked for"}
    if want_gpu:
        try:
            gpu_js, gpu_report = _gpu(ir, assets, values, comp, out_node, sock)
        except GpuUnsupported as exc:
            gpu_report = {"available": False, "reason": str(exc)}
        except Unsupported as exc:
            gpu_report = {"available": False, "reason": exc.reason}

    own_key = _own_geometry(comp, assets)
    names = list(comp.materials)
    for data in comp.data.values():                    # and those of the objects it carries along
        names += [m for m in data.get("materials") or [] if m and m not in names]
    materials = [assets.material(name) for name in names]
    lines = [
        f"// {ir['name']}: a Geometry Nodes tree as code. Written by CodeNodes (Nodes to Code).",
        "// build(params) runs the tree in JavaScript and answers its geometry.",
        f"import * as gn from {json.dumps(runtime)};",
        "const { M, V, Q, R, fr } = gn;",
        "",
        f"export const name = {json.dumps(ir['name'])};",
        "export const live = true;",
        _matrix_line(assets.matrix()),
    ]
    if comp.code:
        lines += ["",
                  "// CodeNodes code nodes in the tree: their GLSL, run on the graphics card (WebGL2) by build(),",
                  "// and part of the vertex shader in the GPU form. CLOCK: Blender's time when exported.",
                  f"const CODE_PRELUDE = {json.dumps(comp.code_prelude)};",
                  "const CODE = " + json.dumps([{k: c[k] for k in ("name", "glsl", "entry", "uniforms")}
                                                for c in comp.code]) + ";",
                  f"export const CLOCK = {json.dumps(comp.clock)};"]
    if comp.data:
        lines += ["", "const DATA = {"]
        lines += [f"  {json.dumps(key)}: {_mesh_literal(data)}," for key, data in comp.data.items()]
        lines += ["};"]
    lines += ["",
              "// The tree's inputs: what build() takes, with Blender's defaults and limits.",
              f"export const inputs = {_inputs_js(comp, own_key)};",
              "",
              f"export const materials = {json.dumps(materials)};",
              "",
              "// options (only for code nodes): { time, frame } for the clock they see, { gl } a WebGL2 context",
              "export function build(params = {}, options = {}) {",
              "  const P = gn.resolve(inputs, params);",
              _indent(body),
              "}",
              ""]
    if gpu_js:
        lines += [gpu_js, ""]
    else:
        lines += ["export const gpu = null;", ""]
    lines += ["export default { name, live, matrix, inputs, materials, build, gpu };", ""]
    if comp.code:
        comp.notes.append("build() runs the code node" + ("s " if len(comp.code) > 1 else " ")
                          + ", ".join(f"'{c['name']}'" for c in comp.code)
                          + " on the graphics card (WebGL2): a browser has one; elsewhere hand one in as build(params, { gl })")
    report = {"live": True, "name": ir["name"], "gpu": gpu_report,
              "code": [stage for c in comp.code for stage in c.get("stages", [c["name"]])],
              "inputs": [e["name"] for e in comp.inputs if "default" in e],
              "materials": [m["name"] for m in materials], "notes": comp.notes + _object_notes(comp),
              "embedded": sorted(comp.data), "objects": comp.objects}
    return {"js": "\n".join(lines), "report": report}


def _gpu(ir, assets, values, main, out_node, sock):
    comp = Compiler(ir, assets, values)
    comp.names = main.names
    comp.data, comp.materials = main.data, main.materials
    comp.inputs, comp.notes = main.inputs, main.notes
    comp.code, comp.code_keys = main.code, main.code_keys
    comp.code_prelude, comp.clock = main.code_prelude, main.clock
    base_top, utop = Top(comp.names), Top(comp.names)
    scope = Glsl(utop)
    src = comp.geo_source(comp.root, out_node, sock["id"])
    if src is None:
        raise GpuUnsupported("nothing is wired to the output")
    base = comp.gpu_walk(src, scope)
    if not scope.lines:
        raise GpuUnsupported("the tree doesn't end in nodes that move vertices (Set Position)")
    if base.empty:
        raise GpuUnsupported("there is no geometry to move")
    base_js = base_top.use(base)
    if comp.uses_own_geometry:
        main.uses_own_geometry = True
    library = _glsl_library()
    uniforms = sorted(scope.uniforms.values(), key=lambda u: int(u["name"][1:]))
    glsl = [f"uniform {GLSL_TYPE[u['type']]} {u['name']};" for u in uniforms]
    code = "code" in scope.needs
    if code:
        glsl += ["uniform float uTime;", "uniform float uFrame;"]
    glsl += [library["core"]]
    if "noise" in scope.needs:
        glsl += [library["noise"]]
    if code:
        glsl += [comp.code_prelude] + scope.globals
    glsl += ["vec4 cnColor = vec4(1.0);   // what code nodes give each vertex (Blender: the color and value attributes)",
             "float cnValue = 0.0;",
             "vec3 cnDeform(vec3 position, vec3 cnNormal, int cnIndex) {",
             "  vec3 P = position;", "  cnColor = vec4(1.0); cnValue = 0.0;"]
    glsl += ["  " + line for line in scope.lines]
    glsl += ["  return P;", "}"]
    uses = sorted(set().union(*[u["deps"] for u in uniforms]) if uniforms else set())
    rebuilds = sorted(base.deps)
    uniform_rows = ", ".join(f'{u["name"]}: {{ type: {json.dumps(GLSL_TYPE[u["type"]])}, value: {u["js"]} }}'
                             for u in uniforms)
    if code:
        clock = ("uTime: { type: \"float\", value: clock.time ?? CLOCK.time }, "
                 "uFrame: { type: \"float\", value: clock.frame ?? CLOCK.frame + ((clock.time ?? CLOCK.time) - CLOCK.time) * CLOCK.fps }")
        uniform_rows = clock + (", " + uniform_rows if uniform_rows else "")
    js = [
        "// The GPU form: base() is the mesh before it is moved (JavaScript, rebuilt only when",
        "// one of `rebuilds` changes), vertex is the tree's vertex-moving part as GLSL, and",
        "// uniforms() are its sliders. The geometry itself never leaves the graphics card.",
        "export const gpu = {",
        f"  rebuilds: {json.dumps(rebuilds)},",
        f"  uses: {json.dumps(uses)},",
        f"  skips: {json.dumps(sorted(set(scope.skipped)))},",
        f"  clock: {'CLOCK' if code else 'null'},",
        "  base(params = {}, options = {}) {",
        "    const P = gn.resolve(inputs, params);",
        _indent(base_top.lines + [f"return {base_js};"], "    "),
        "  },",
        "  uniforms(params = {}, clock = {}) {",
        "    const P = gn.resolve(inputs, params);",
        _indent(utop.lines + ["return { " + uniform_rows + " };"], "    "),
        "  },",
        "  vertex: `" + "\n".join(glsl).replace("\\", "\\\\").replace("`", "\\`") + "`,",
        "};",
    ]
    report = {"available": True, "rebuilds": rebuilds, "uses": uses, "code": code,
              "skips": sorted(set(scope.skipped)), "uniforms": len(uniforms)}
    return "\n".join(js), report


def _matrix_line(matrix):
    if matrix is None:
        return "export const matrix = null;   // exported without an object: no place of its own"
    return ("// where the object sits in Blender (Z-up, column by column): place(THREE, thing, module)\n"
            "// in codenodes_three.js puts a three.js object there\n"
            "export const matrix = [" + ", ".join(f"{v:.6g}" for v in matrix) + "];")


def frozen(name, mesh, materials, reason, inputs=(), runtime="./codenodes_gn.js", matrix=None):
    """A module with the same shape as a live one, around geometry Blender already built.
    build() ignores its parameters: the sliders did their work in Blender."""
    lines = [
        f"// {name}: a Geometry Nodes tree, as Blender built it. Written by CodeNodes (Nodes to Code).",
        f"// This tree couldn't be written as code: {reason}",
        "// So this module carries the finished geometry instead. build() always answers the same thing.",
        f"import * as gn from {json.dumps(runtime)};",
        "",
        f"export const name = {json.dumps(name)};",
        "export const live = false;",
        f"export const reason = {json.dumps(reason)};",
        _matrix_line(matrix),
        f"const DATA = {{ result: {_mesh_literal(mesh)} }};",
        f"export const inputs = {json.dumps(list(inputs))};",
        f"export const materials = {json.dumps(list(materials))};",
        "export function build() { return DATA.result(); }",
        "export const gpu = null;",
        "export default { name, live, reason, matrix, inputs, materials, build, gpu };",
        "",
    ]
    return "\n".join(lines)
