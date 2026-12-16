"""Geometry Nodes to code: a tree (as ir.read gives it) becomes a JavaScript module.

No Blender needed here: this works on plain data, so it can be tested on its own.

How a tree is understood:

  * A socket carries one of three things. A *geometry*, one *value* for the whole tree (a
    slider, or maths on sliders), or a *field*: a value that differs per vertex or face and
    is only worked out where a geometry node asks for it.
  * A geometry node becomes one statement in build(), calling the runtime (codenodes_gn.js).
  * The fields a geometry node reads become a loop over that geometry's elements, written
    out inline as plain arithmetic. The same field read by two nodes is written twice, once
    for each, because each sees different positions.
  * Whatever does not depend on a slider is worked out here and now (a Switch whose
    condition is known picks its branch), so nodes on a branch that can never run are
    never looked at.

The GPU form takes the last stretch of the tree that only moves vertices (Set Position
after Set Position) and writes it as a GLSL function. What comes before it (the grid being
moved) stays JavaScript. Sliders that only feed the shader become uniforms.
"""

from __future__ import annotations

import json
import math

class Unsupported(Exception):
    """This tree needs something Nodes to Code can't write yet."""

    def __init__(self, reason, node=None, node_type=None):
        super().__init__(reason)
        self.reason, self.node, self.node_type = reason, node, node_type


class GpuUnsupported(Exception):
    """Fine as JavaScript, but not expressible in the vertex shader."""


JS_TYPE = {"float": "FLOAT", "int": "INT", "bool": "BOOLEAN", "vec": "FLOAT_VECTOR",
           "color": "FLOAT_COLOR", "rot": "QUATERNION"}
GLSL_TYPE = {"float": "float", "int": "int", "bool": "bool", "vec": "vec3", "color": "vec4",
             "rot": "vec4"}
SIZE = {"float": 1, "int": 1, "bool": 1, "vec": 3, "color": 4, "rot": 4}
SOCKET_TYPE = {"VALUE": "float", "INT": "int", "BOOLEAN": "bool", "VECTOR": "vec", "RGBA": "color",
               "ROTATION": "rot", "GEOMETRY": "geo", "MATERIAL": "mat", "OBJECT": "obj",
               "COLLECTION": "coll", "STRING": "str", "MENU": "str", "IMAGE": "image",
               "MATRIX": "matrix"}
ZERO = {"float": 0.0, "int": 0, "bool": False, "vec": [0.0, 0.0, 0.0],
        "color": [0.0, 0.0, 0.0, 1.0], "rot": [1.0, 0.0, 0.0, 0.0], "str": ""}


def f32(x):
    """A Python float as the 32-bit float Blender would hold."""
    import struct
    return struct.unpack("f", struct.pack("f", x))[0]


def euler_to_quat(e):
    ti, tj, th = e[0] * 0.5, e[1] * 0.5, e[2] * 0.5
    ci, cj, ch = math.cos(ti), math.cos(tj), math.cos(th)
    si, sj, sh = math.sin(ti), math.sin(tj), math.sin(th)
    cc, cs, sc, ss = ci * ch, ci * sh, si * ch, si * sh
    return [cj * cc + sj * ss, cj * sc - sj * cs, cj * ss + sj * cc, cj * cs - sj * sc]


class Val:
    """What a socket carries. kind: const, single, field or geo."""
    __slots__ = ("type", "kind", "const", "emit", "deps", "empty", "attr", "param")

    def __init__(self, type, kind, const=None, emit=None, deps=frozenset(), empty=False, attr=None):
        self.type, self.kind, self.const, self.emit = type, kind, const, emit
        self.deps, self.empty, self.attr = deps, empty, attr
        self.param = None         # for a datablock that came in through a tree input: that input's name

    @property
    def is_const(self):
        return self.kind == "const"


def const(type, value):
    return Val(type, "const", const=value)


def empty_geo():
    return Val("geo", "geo", empty=True, emit=lambda scope: "gn.EMPTY")


def _num(x):
    if isinstance(x, bool):
        return "true" if x else "false"
    if isinstance(x, int):
        return str(x)
    if x != x or x in (math.inf, -math.inf):
        return "0"
    return repr(float(x))


def js_literal(val):
    v = val.const
    if val.type in ("float", "int", "bool"):
        return _num(bool(v) if val.type == "bool" else v)
    if val.type in ("vec", "color", "rot"):
        return "[" + ", ".join(_num(float(c)) for c in v) + "]"
    if val.type in ("mat", "obj", "coll", "image"):
        return json.dumps(v["datablock"]) if v else "null"
    return json.dumps(v)


def glsl_literal(val):
    v = val.const
    if val.type == "float":
        s = _num(float(v))
        return s if ("." in s or "e" in s) else s + ".0"
    if val.type == "int":
        return str(int(v))
    if val.type == "bool":
        return "true" if v else "false"
    if val.type in ("vec", "color", "rot"):
        parts = []
        for c in v:
            s = _num(float(c))
            parts.append(s if ("." in s or "e" in s) else s + ".0")
        return f"{GLSL_TYPE[val.type]}({', '.join(parts)})"
    raise GpuUnsupported(f"a {val.type} value in the shader")


class Names:
    def __init__(self):
        self.n = 0

    def new(self, hint):
        self.n += 1
        return f"{hint}{self.n}"


class Top:
    """Statements at the top of a function: one value for the whole tree each."""
    lang = "js"

    def __init__(self, names):
        self.names, self.lines, self.memo = names, [], {}

    def use(self, val):
        if val.kind == "const":
            return js_literal(val)
        if val.kind == "field":
            raise Unsupported("a value that changes per element is wired where one value for "
                              "the whole tree is needed")
        hit = self.memo.get(id(val))
        if hit is None:
            hit = (val, val.emit(self))
            self.memo[id(val)] = hit
        return hit[1]

    def decl(self, type, expr, hint=None):
        name = self.names.new(hint or ("g" if type == "geo" else "s"))
        self.lines.append(f"const {name} = {expr};")
        return name


class Loop:
    """The body of a loop over a geometry's elements: one value per element each."""
    lang = "js"

    def __init__(self, top):
        self.top, self.names = top, top.names
        self.pre, self.body, self.memo, self.pre_memo = [], [], {}, {}

    def use(self, val):
        if val.kind == "const":
            if val.type in ("vec", "color", "rot"):          # one array, not one per element
                return self.once(("lit", js_literal(val)), js_literal(val))
            return js_literal(val)
        if val.kind == "single":
            return self.top.use(val)
        if val.kind == "geo":
            raise Unsupported("a geometry is wired into a value socket")
        hit = self.memo.get(id(val))
        if hit is None:
            hit = (val, val.emit(self))
            self.memo[id(val)] = hit
        return hit[1]

    def decl(self, type, expr, hint=None):
        name = self.names.new("t")
        self.body.append(f"const {name} = {expr};")
        return name

    def once(self, key, expr):
        """A statement before the loop, written once however often it is asked for."""
        if key not in self.pre_memo:
            name = self.names.new("k")
            self.pre.append(f"const {name} = {expr};")
            self.pre_memo[key] = name
        return self.pre_memo[key]


class Glsl:
    """The body of the vertex function. P is the vertex's position so far."""
    lang = "glsl"

    def __init__(self, utop):
        self.utop, self.names = utop, utop.names
        self.lines, self.memo, self.uniforms, self.captures, self.needs = [], {}, {}, {}, set()
        self.skipped = []
        self.globals = []         # GLSL that goes before the vertex function (code nodes' code)

    def use(self, val):
        if val.kind == "const":
            return glsl_literal(val)
        if val.kind == "geo":
            raise GpuUnsupported("a geometry inside the shader")
        if val.kind == "single":
            hit = self.uniforms.get(id(val))
            if hit is None:
                if val.type not in GLSL_TYPE:
                    raise GpuUnsupported(f"a {val.type} uniform")
                hit = {"name": self.names.new("u"), "type": val.type, "js": self.utop.use(val),
                       "deps": val.deps, "val": val}
                self.uniforms[id(val)] = hit
            return hit["name"]
        hit = self.memo.get(id(val))
        if hit is None:
            hit = (val, val.emit(self))
            self.memo[id(val)] = hit
        return hit[1]

    def decl(self, type, expr, hint=None):
        name = self.names.new("t")
        self.lines.append(f"{GLSL_TYPE[type]} {name} = {expr};")
        return name

    def moved(self):
        """The position changed: anything worked out from it has to be worked out again."""
        self.memo = {}


class Op:
    """One operation in each language. {0}, {1}... stand for the arguments."""
    __slots__ = ("js", "glsl", "py")

    def __init__(self, js, glsl=None, py=None):
        self.js, self.glsl, self.py = js, glsl, py


class Frame:
    """One tree being compiled: the top one, or a node group inside another."""

    def __init__(self, tree, parent=None, group_node=None, path=""):
        self.tree, self.parent, self.group_node, self.path = tree, parent, group_node, path


class NodeCtx:
    """What a node's handler works with."""

    def __init__(self, comp, frame, name):
        self.comp, self.frame, self.name = comp, frame, name
        self.node = frame.tree["nodes"][name]
        self.type = self.node["type"]
        self.props = self.node.get("props", {})
        self.items = self.node.get("items", {})

    def prop(self, key, default=None):
        return self.props.get(key, default)

    def socket(self, key, index=0, outputs=False):
        socks = self.node["outputs" if outputs else "inputs"]
        for s in socks:
            if s["id"] == key:
                return s
        named = [s for s in socks if s["name"] == key]
        return named[index] if index < len(named) else None

    def has(self, key, index=0):
        return self.socket(key, index) is not None

    def linked(self, key, index=0):
        s = self.socket(key, index)
        return bool(s and s.get("links"))

    def inp(self, key, type=None, index=0):
        s = self.socket(key, index)
        if s is None:
            raise Unsupported(f"the node has no input called '{key}' on this Blender",
                              self.name, self.type)
        val = self.comp.input_val(self.frame, self.name, s)
        return self.comp.conv(val, type) if type else val

    def inputs(self, key):
        """Everything wired into a socket that takes several links, in Blender's order."""
        s = self.socket(key)
        return self.comp.input_vals(self.frame, self.name, s)

    def geo(self, key="Geometry"):
        return self.inp(key, "geo")

    def out_id(self, key, index=0):
        s = self.socket(key, index, outputs=True)
        return s["id"] if s else None

    def refuse(self, reason):
        raise Unsupported(reason, self.name, self.type)

    # shorthands
    def apply(self, type, op, *args):
        return self.comp.apply(type, op, *args)

    def statement(self, expr, deps_from=(), type="geo", empty=False):
        """A value made by one runtime call in build(): a geometry, or something read off one."""
        deps = frozenset().union(*[v.deps for v in deps_from]) if deps_from else frozenset()
        return Val(type, "geo" if type == "geo" else "single", deps=deps, empty=empty,
                   emit=lambda scope, e=expr: scope.decl(type, e(scope) if callable(e) else e))

    def key(self, socket_name):
        """A name for values this node keeps on the geometry (an anonymous attribute)."""
        return f"@{self.frame.path}{self.name}.{socket_name}"


class Compiler:
    def __init__(self, ir, assets=None, values=None):
        self.ir, self.assets = ir, assets or Assets()
        self.values = values or {}
        self.groups = ir.get("groups", {})
        self.names = Names()
        self.memo = {}
        self.data = {}            # embedded geometry: name -> mesh data
        self.materials = []       # material names used, in order
        self.notes = []           # things worth telling whoever exported
        self.objects = []         # other objects written into the module: {object, input, replaceable}
        self.code = []            # GPU code chains (CodeNodes code nodes): {name, glsl, uniforms, entry}
        self.code_keys = {}       # where each chain was met -> its index in self.code
        self.code_prelude = None  # the helpers code nodes are written against (GLSL)
        self.clock = None         # Blender's clock when exported: {time, frame, fps}
        self.root = Frame(ir)
        self.inputs = self._interface()
        self.busy = set()

    # ---- the tree's own inputs --------------------------------------------------------

    def _interface(self):
        out, seen = [], {}
        for sock in self.ir["inputs"]:
            type = SOCKET_TYPE.get(sock["type"])
            name = sock["name"]
            if name in seen:                                  # Blender allows two inputs one name
                name = f"{name} ({sock['id']})"
            seen[name] = True
            value = self.values.get(sock["id"], sock.get("default"))
            entry = {"name": name, "id": sock["id"], "kind": type, "about": sock.get("about", "")}
            if type in ("float", "int", "bool", "vec", "color", "str"):
                if type == "vec" and value is not None:
                    value = list(value)[:3]
                if type == "color" and value is not None:
                    value = list(value)[:4]
                entry["default"] = value if value is not None else ZERO[type]
                for key in ("min", "max"):
                    v = sock.get(key)
                    if isinstance(v, (int, float)) and abs(v) < 3.0e38 and type in ("float", "int"):
                        if not (type == "int" and abs(v) >= 2147483647):
                            entry[key] = v
                if sock.get("subtype") and sock["subtype"] != "NONE":
                    entry["subtype"] = sock["subtype"]
            elif type == "rot":
                entry["default"] = list(value)[:3] if value is not None else [0.0, 0.0, 0.0]
            elif type in ("mat", "obj", "coll", "image"):
                entry["fixed"] = value                        # a datablock: baked in at export
            elif type == "geo":
                entry["geometry"] = True
            else:
                entry["fixed"] = None
            out.append(entry)
        return out

    def extra_input(self, name, default, lo=None, hi=None, kind="float", about=""):
        """An input of the module's own that isn't one of the tree's: a code node's slider.
        Answers its value, read from build()'s params like any other input."""
        entry = next((e for e in self.inputs if e["name"] == name), None)
        if entry is None:
            entry = {"name": name, "id": f"code:{name}", "kind": kind, "about": about,
                     "default": int(round(default)) if kind == "int" else float(default)}
            for key, v in (("min", lo), ("max", hi)):
                if isinstance(v, (int, float)):
                    entry[key] = v
            self.inputs.append(entry)
        return self.param(entry["id"])

    def param(self, sock_id):
        entry = next((e for e in self.inputs if e["id"] == sock_id), None)
        if entry is None:
            raise Unsupported(f"the tree has no input '{sock_id}'")
        key = ("param", sock_id)
        if key in self.memo:
            return self.memo[key]
        kind, name = entry["kind"], entry["name"]
        access = f"P[{json.dumps(name)}]"
        deps = frozenset([name])
        if kind in ("float", "int", "bool", "vec", "color", "str"):
            val = Val(kind, "single", deps=deps, emit=lambda scope: access)
        elif kind == "rot":
            val = Val("rot", "single", deps=deps,
                      emit=lambda scope: scope.decl("rot", f"Q.fromEuler({access})"))
        elif kind == "geo":
            self.uses_own_geometry = True
            val = Val("geo", "geo", deps=deps, emit=lambda scope: access)
        elif kind in ("mat", "obj", "coll", "image"):
            val = const(kind, entry["fixed"])
            val.param = name
        else:
            raise Unsupported(f"the input '{name}' is a {kind}, which can't be exported yet")
        self.memo[key] = val
        return val

    uses_own_geometry = False

    # ---- reading sockets --------------------------------------------------------------

    def socket_const(self, sock):
        type = SOCKET_TYPE.get(sock["type"])
        v = sock.get("value")
        if type == "geo":
            return empty_geo()
        if type is None:
            raise Unsupported(f"a socket of type {sock['type']}")
        if type == "float":
            return const("float", float(v or 0.0))
        if type == "int":
            return const("int", int(v or 0))
        if type == "bool":
            return const("bool", bool(v))
        if type == "vec":
            return const("vec", [float(c) for c in (v or [0, 0, 0])][:3])
        if type == "color":
            return const("color", [float(c) for c in (v or [0, 0, 0, 1])][:4])
        if type == "rot":
            return const("rot", [f32(c) for c in euler_to_quat(v or [0, 0, 0])])
        if type == "str":
            return const("str", v or "")
        return const(type, v if isinstance(v, dict) else None)

    def input_val(self, frame, node_name, sock):
        links = sock.get("links") or []
        want = SOCKET_TYPE.get(sock["type"])
        if not links:
            return self.socket_const(sock)
        src_node, src_sock = links[-1] if not sock.get("multi") else links[0]
        return self.conv(self.value(frame, src_node, src_sock), want)

    def input_vals(self, frame, node_name, sock):
        want = SOCKET_TYPE.get(sock["type"])
        return [self.conv(self.value(frame, n, s), want) for n, s in sock.get("links") or []]

    def value(self, frame, node_name, sock_id):
        key = (frame.path, node_name, sock_id)
        if key in self.memo:
            return self.memo[key]
        if key in self.busy:
            raise Unsupported("the tree feeds into itself", node_name)
        node = frame.tree["nodes"].get(node_name)
        if node is None:
            raise Unsupported(f"node '{node_name}' is missing")
        self.busy.add(key)
        try:
            outs = self.run(frame, node_name, node, sock_id)
        finally:
            self.busy.discard(key)
        for s in node["outputs"]:
            val = outs.get(s["id"], outs.get(s["name"]))
            if val is not None:
                self.memo[(frame.path, node_name, s["id"])] = val
        if key not in self.memo:
            raise Unsupported(f"the output '{sock_id}' of this node isn't supported yet",
                              node_name, node["type"])
        return self.memo[key]

    def run(self, frame, node_name, node, sock_id):
        kind = node["type"]
        if kind == "NodeGroupInput":                    # only the socket asked for
            return {sock_id: self._group_input(frame, sock_id)}
        if node.get("group"):
            inner = self.groups.get(node["group"])
            if inner is None:
                raise Unsupported(f"the node group '{node['group']}' is missing", node_name, kind)
            sub = Frame(inner, frame, node_name, f"{frame.path}{node_name}/")
            out_node = _group_output(inner)
            inner_sock = out_node and next((i for i in inner["nodes"][out_node]["inputs"]
                                            if i["id"] == sock_id), None)
            if inner_sock is None:
                raise Unsupported(f"the node group '{node['group']}' has no output for "
                                  f"'{sock_id}'", node_name, kind)
            return {sock_id: self.input_val(sub, out_node, inner_sock)}
        handler = node_lib.HANDLERS.get(kind)
        if handler is None:
            if kind in node_lib.EMPTY_THROUGH:
                c = NodeCtx(self, frame, node_name)
                geos = [c.inp(s["id"]) for s in node["inputs"] if s["type"] == "GEOMETRY"]
                if geos and all(g.empty for g in geos):
                    return {s["id"]: (empty_geo() if s["type"] == "GEOMETRY"
                                      else const(SOCKET_TYPE[s["type"]], ZERO[SOCKET_TYPE[s["type"]]]))
                            for s in node["outputs"] if SOCKET_TYPE.get(s["type"]) in ZERO
                            or s["type"] == "GEOMETRY"}
            raise Unsupported(f"{node_lib.label(kind)} isn't supported yet", node_name, kind)
        try:
            return handler(NodeCtx(self, frame, node_name))
        except Unsupported as exc:
            if exc.node is None:
                exc.node, exc.node_type = node_name, kind
            raise

    def _group_input(self, frame, sock_id):
        if frame.parent is None:
            return self.param(sock_id)
        outer = frame.parent.tree["nodes"][frame.group_node]
        sock = next((s for s in outer["inputs"] if s["id"] == sock_id), None)
        if sock is None:
            raise Unsupported(f"a group input '{sock_id}' has no socket on the group node")
        return self.input_val(frame.parent, frame.group_node, sock)

    # ---- building values ---------------------------------------------------------------

    def apply(self, type, op, *args):
        if op.py is not None and all(a.kind == "const" for a in args):
            return const(type, op.py(*[a.const for a in args]))
        kind = "field" if any(a.kind == "field" for a in args) else "single"
        deps = frozenset().union(*[a.deps for a in args]) if args else frozenset()

        def emit(scope):
            tpl = op.glsl if scope.lang == "glsl" else op.js
            if tpl is None:
                raise GpuUnsupported("an operation with no shader form")
            return scope.decl(type, tpl.format(*[scope.use(a) for a in args]))
        return Val(type, kind, emit=emit, deps=deps)

    def conv(self, val, to):
        if to is None or val.type == to:
            return val
        op = node_lib.CONVERT.get((val.type, to))
        if op is None:
            raise Unsupported(f"a {val.type} is wired into a {to} socket")
        return self.apply(to, op, val)

    def leaf(self, type, js, glsl=None):
        """A field read straight off the element: js(loop) and glsl(scope) give expressions."""
        def emit(scope):
            if scope.lang == "glsl":
                if glsl is None:
                    raise GpuUnsupported("a value the vertex shader can't see")
                return glsl(scope)
            return js(scope)
        return Val(type, "field", emit=emit)

    def attribute(self, key, type):
        """A field that reads values kept on the geometry under `key`."""
        js_type, size = JS_TYPE[type], SIZE[type]

        def js(loop):
            col = loop.once(("attr", key, type), f"c.attr({json.dumps(key)}, {json.dumps(js_type)})")
            return loop.decl(type, _read(col, size, type))

        def glsl(scope):
            if key not in scope.captures:
                raise GpuUnsupported("an attribute kept on the geometry")
            return scope.captures[key]
        val = self.leaf(type, js, glsl)
        val.attr = key
        return val

    def fields(self, top, entries):
        """The JavaScript of `(c) => ({ name: values })` for a node's field inputs.
        entries: {name: (Val, type)}. Values that are the same for every element are
        handed over as they are; the rest are filled in by one loop."""
        loop = Loop(top)
        fixed, cols = [], []
        for name, (val, type) in entries.items():
            val = self.conv(val, type)
            if val.kind in ("const", "single"):
                fixed.append(f"{name}: {top.use(val)}")
            else:
                cols.append((name, val, type))
        if not cols:
            return "() => ({ " + ", ".join(fixed) + " })" if fixed else "() => ({})"
        writes = []
        for name, val, type in cols:
            expr = loop.use(val)
            size = SIZE[type]
            if size == 1:
                writes.append(f"o_{name}[i] = {expr}{' ? 1 : 0' if type == 'bool' else ''};")
            else:
                writes.append(" ".join(f"o_{name}[{size} * i + {k}] = {expr}[{k}];"
                                       for k in range(size)))
        lines = ["(c) => {", "  const n = c.n;"]
        lines += [f"  {line}" for line in loop.pre]
        lines += [f"  const o_{name} = gn.column({json.dumps(JS_TYPE[type])}, n);"
                  for name, _, type in cols]
        lines.append("  for (let i = 0; i < n; i++) {")
        lines += [f"    {line}" for line in loop.body + writes]
        lines.append("  }")
        result = fixed + [f"{name}: o_{name}" for name, _, _ in cols]
        lines.append("  return { " + ", ".join(result) + " };")
        lines.append("}")
        return "\n".join(lines)

    def material(self, val):
        if not val.is_const:
            raise Unsupported("a material that changes while the tree runs")
        name = val.const["datablock"] if val.const else None
        if name and name not in self.materials:
            self.materials.append(name)
        return name

    def embed_mesh(self, key, data):
        """Carry a mesh along inside the module; answers the JavaScript that reads it."""
        self.data[key] = data
        return f"DATA[{json.dumps(key)}]()"

    # ---- the GPU form -------------------------------------------------------------------

    def geo_source(self, frame, node_name, key):
        """(frame, node, output socket) wired into a geometry input, through group borders."""
        node = frame.tree["nodes"][node_name]
        sock = next((s for s in node["inputs"] if s["id"] == key or s["name"] == key), None)
        if sock is None or not sock.get("links"):
            return None
        src_node, src_sock = sock["links"][-1]
        return self._into(frame, src_node, src_sock)

    def _into(self, frame, node_name, sock_id):
        node = frame.tree["nodes"].get(node_name)
        if node is None:
            return None
        if node["type"] == "NodeGroupInput" and frame.parent is not None:
            return self.geo_source(frame.parent, frame.group_node, sock_id)
        if node.get("group") and node["group"] in self.groups:
            inner = self.groups[node["group"]]
            out_node = _group_output(inner)
            if out_node is None:
                return None
            sub = Frame(inner, frame, node_name, f"{frame.path}{node_name}/")
            return self.geo_source(sub, out_node, sock_id)
        return (frame, node_name, sock_id)

    def gpu_walk(self, src, scope):
        """Peel vertex-moving nodes off the end of the tree into the shader, back to the
        geometry they start from. Answers that geometry (still JavaScript)."""
        frame, node_name, sock_id = src
        node = frame.tree["nodes"][node_name]
        kind = node["type"]
        c = NodeCtx(self, frame, node_name)
        if kind == "GeometryNodeSwitch" and c.prop("input_type") == "GEOMETRY":
            cond = c.inp("Switch", "bool")
            if cond.is_const:
                inner = self.geo_source(frame, node_name, "True" if cond.const else "False")
                return self.gpu_walk(inner, scope) if inner else empty_geo()
        if kind == "CodeNodesCode":
            return node_lib.code_node_gpu(c, scope, sock_id)
        stage = node_lib.GPU_STAGES.get(kind)
        if stage is None:
            return self.value(frame, node_name, sock_id)
        key = next((s["id"] for s in node["inputs"] if s["type"] == "GEOMETRY"), None)
        inner = self.geo_source(frame, node_name, key)
        if inner is None:
            return empty_geo()
        base = self.gpu_walk(inner, scope)
        stage(c, scope)
        return base


def _group_output(tree):
    outs = [n for n, node in tree["nodes"].items() if node["type"] == "NodeGroupOutput"]
    active = [n for n in outs if tree["nodes"][n].get("props", {}).get("is_active_output")]
    return (active or outs or [None])[0]


def _read(col, size, type):
    if size == 1:
        return f"{col}[i]" + (" !== 0" if type == "bool" else "")
    return "[" + ", ".join(f"{col}[{size} * i + {k}]" if k else f"{col}[{size} * i]"
                           for k in range(size)) + "]"


class Assets:
    """The things a tree reaches for outside itself. The exporter fills this from Blender;
    on its own it knows nothing, so a tree that needs an object is refused."""

    def object(self, name, relative=False):
        return None

    def collection(self, name, relative=False, separate=False, reset=False):
        return None

    def matrix(self):
        """The exported object's place in the world, 16 floats column by column, or None."""
        return None

    def material(self, name):
        return {"name": name, "color": [0.8, 0.8, 0.8], "roughness": 0.5, "metalness": 0.0}

    def own_geometry(self):
        return None

    def code_chain(self, source):
        """A CodeNodes code node's chain, composed: {"kind", "names", "source", "params",
        "time", "frame"}, or {"error"}. Only Blender can answer this."""
        return None


from . import nodes as node_lib  # noqa: E402  (nodes needs the classes above)
