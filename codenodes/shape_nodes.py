"""Code Shapes as Geometry Nodes: a shape compiled into a node tree that Blender runs itself.

The add-on's Code Shape rebuilds the mesh in Python whenever a slider moves. This turns the
same shape into an ordinary Geometry Nodes modifier instead: the sliders become the
modifier's inputs, the maths becomes Math nodes, and the mesh is built by stock nodes every
time Blender evaluates it. The result opens, edits, animates and renders in any Blender 5,
without CodeNodes installed, and it can be instanced, scattered and stacked like any other
Geometry Nodes object.

How it stays the same shape: the Python kernel decides the topology once, at the sliders'
defaults (how many segments a revolve gets, which t values a curve is sampled at, which
points survive), exactly as it already does to keep topology stable while sliders move. The
node tree is given those counts and computes every position from the sliders with the same
maths. Rounds and chamfers, arcs, curves, noise() and voronoi() are rebuilt node for node
(the noise uses the same uint32 hash, with Blender's integer and bit nodes). Booleans use
Geometry Nodes' Mesh Boolean, the same exact solver the add-on uses.

    from codenodes import shape_nodes
    tree = shape_nodes.compile_shape(source, name="Knob")     # a node group
    obj = shape_nodes.make_object(source, name="Knob")       # an object carrying it

What has no node version yet raises NotInNodes naming the line: paths (sweep, helix),
profile-to-profile lofts (a `surface` converts), shells, bevels that pick edges by an `as` name,
a part name, cap, cut or join, and repeat counts that follow a slider. Other bevels (on a part
or under `finish`) are Mesh Bevel nodes in the tree. After the node modifier, `attach` adds the
add-on's Weighted Normal settings and, for shapes with cuts, a Decimate › Planar that does the
add-on's flat-face tidy. docs/shape-nodes-gaps.md keeps the full list.
"""

from __future__ import annotations

import ast
import math

import numpy as np

from .shapes import language, solids
from .shapes.expr import ExprError
from .shapes.language import (CLASSIC, KEYWORDS, ShapeError, _build_profile, _groups,
                              _Resolution, split_args, surface_setup)

PREFIX = "CS "
PROFILE_WORDS = {"move", "line", "arc", "curve", "follow", "spline", "repeat", "close", "keep"}
PART_WORDS = {"profile", "revolve", "extrude", "surface", "translate", "rotate", "scale", "at",
              "mirror", "array", "smooth", "displace", "relax", "drape", "color", "roughness", "metal"}
SKEW = (0.3713906763541037, 0.5570860145311556, 0.7427813527082074)   # (2, 3, 4) / sqrt(29): no part's faces line up with it by accident
LOOK_WORDS = {"color", "roughness", "metal"}     # how a part looks: no geometry, so nothing to build
FINISH_WORDS = {"smooth", "bevel", "normals"}
CONSTANTS = {"pi": math.pi, "tau": math.tau, "e": math.e}
SHARP_ANGLE = 30.0          # degrees: the add-on re-marks sharp edges by this angle after building
SLIVER = 1e-5               # metres: what shape_build._weld_slivers merges after each boolean
BEVEL_FACES = "cn_bevel_face"   # as shape_build.BEVEL_FACES
SEED, M1, M2 = 0x9E3779B1, 0x85EBCA77, 0xC2B2AE3D


class NotInNodes(ShapeError):
    """The shape uses something that has no Geometry Nodes version yet."""


def _i32(u):
    """An unsigned 32-bit constant as the signed int a Blender integer socket holds."""
    u &= 0xFFFFFFFF
    return u - (1 << 32) if u >= 1 << 31 else u


# ---------------------------------------------------------------------------------------
# a small builder: values are Python floats (constants, folded) or node sockets

class Graph:
    def __init__(self, tree):
        self.tree, self.nodes, self.links = tree, tree.nodes, tree.links
        self.inputs = {}                 # interface name -> socket on the Group Input node
        self.gin = self.nodes.new("NodeGroupInput")
        self.gout = self.nodes.new("NodeGroupOutput")
        self._index = None

    # -- plumbing --------------------------------------------------------------------
    def node(self, kind, **props):
        n = self.nodes.new(kind)
        for k, v in props.items():
            setattr(n, k, v)
        return n

    def put(self, socket, value):
        if value is None:
            return
        if hasattr(value, "links") or hasattr(value, "is_output"):
            self.links.new(value, socket)
        elif isinstance(value, (tuple, list)):
            socket.default_value = tuple(float(v) for v in value)
        elif isinstance(value, bool) or isinstance(socket.default_value, bool):
            socket.default_value = bool(value)
        elif isinstance(socket.default_value, int):
            socket.default_value = int(round(value))
        else:
            socket.default_value = float(value)

    def input(self, name, kind="NodeSocketFloat", default=None, lo=None, hi=None):
        """A group input, made on first use."""
        if name not in self.inputs:
            sock = self.tree.interface.new_socket(name, in_out="INPUT", socket_type=kind)
            if default is not None:
                sock.default_value = default
            if lo is not None:
                sock.min_value = lo
            if hi is not None:
                sock.max_value = hi
            self.inputs[name] = self.gin.outputs[name]
        return self.inputs[name]

    def output(self, name, value, kind="NodeSocketGeometry"):
        self.tree.interface.new_socket(name, in_out="OUTPUT", socket_type=kind)
        self.links.new(value, self.gout.inputs[name])

    @property
    def index(self):
        if self._index is None:
            self._index = self.node("GeometryNodeInputIndex").outputs[0]
        return self._index

    # -- float maths -----------------------------------------------------------------
    def math(self, op, *args):
        if all(isinstance(a, (int, float)) for a in args):
            return _fold(op, *args)
        n = self.node("ShaderNodeMath", operation=op)
        for sock, a in zip(n.inputs, args):
            self.put(sock, a)
        return n.outputs[0]

    def add(self, a, b):
        if isinstance(a, (int, float)) and a == 0:
            return b
        if isinstance(b, (int, float)) and b == 0:
            return a
        return self.math("ADD", a, b)

    def sub(self, a, b):
        if isinstance(b, (int, float)) and b == 0:
            return a
        return self.math("SUBTRACT", a, b)

    def mul(self, a, b):
        for x, y in ((a, b), (b, a)):
            if isinstance(x, (int, float)):
                if x == 0:
                    return 0.0
                if x == 1:
                    return y
        return self.math("MULTIPLY", a, b)

    def div(self, a, b):
        if isinstance(b, (int, float)) and b == 1:
            return a
        return self.math("DIVIDE", a, b)

    def neg(self, a):
        return self.mul(a, -1.0)

    def truth(self, a):                  # 0/1: is it non-zero
        return self.sub(1.0, self.math("COMPARE", a, 0.0, 0.0))

    def mix(self, a, b, t):              # a*(1-t) + b*t, as expr.py writes it
        return self.add(self.mul(a, self.sub(1.0, t)), self.mul(b, t))

    # -- integer maths (for the hash) ------------------------------------------------
    def imath(self, op, a, b=None):
        n = self.node("FunctionNodeIntegerMath", operation=op)
        self.put(n.inputs[0], a)
        if b is not None:
            self.put(n.inputs[1], b)
        return n.outputs[0]

    def bits(self, op, a, b=None, shift=None):
        n = self.node("FunctionNodeBitMath", operation=op)
        self.put(n.inputs["A"], a)
        if b is not None:
            self.put(n.inputs["B"], b)
        if shift is not None:
            self.put(n.inputs["Shift"], shift)
        return n.outputs[0]

    def to_int(self, a, mode="FLOOR"):
        n = self.node("FunctionNodeFloatToInt", rounding_mode=mode)
        self.put(n.inputs[0], a)
        return n.outputs[0]

    # -- vectors ---------------------------------------------------------------------
    def xyz(self, x, y, z=0.0):
        if all(isinstance(v, (int, float)) for v in (x, y, z)):
            return (float(x), float(y), float(z))
        n = self.node("ShaderNodeCombineXYZ")
        for sock, v in zip(n.inputs, (x, y, z)):
            self.put(sock, v)
        return n.outputs[0]

    def vector(self, vec):
        """A socket for a vector, even a constant one (an implicit-field input such as Set
        Position's Position ignores its default value)."""
        if not isinstance(vec, tuple):
            return vec
        n = self.node("ShaderNodeCombineXYZ")
        for sock, v in zip(n.inputs, vec):
            sock.default_value = float(v)
        return n.outputs[0]

    def split(self, vec):
        if isinstance(vec, tuple):
            return vec
        n = self.node("ShaderNodeSeparateXYZ")
        self.links.new(vec, n.inputs[0])
        return n.outputs[0], n.outputs[1], n.outputs[2]

    def table(self, values, index):
        """values[index] for a list of constants: an Index Switch (one constant per entry)."""
        values = [float(v) for v in values]
        if len(set(values)) == 1:
            return values[0]
        n = self.node("GeometryNodeIndexSwitch", data_type="FLOAT")
        while len(n.index_switch_items) < len(values):
            n.index_switch_items.new()
        self.put(n.inputs["Index"], index)
        for k, v in enumerate(values):
            n.inputs[k + 1].default_value = v
        return n.outputs[0]

    def group(self, tree, **inputs):
        n = self.node("GeometryNodeGroup")
        n.node_tree = tree
        for name, value in inputs.items():
            self.put(n.inputs[name], value)
        return n

    # -- geometry --------------------------------------------------------------------
    def geo(self, kind, geometry=None, **inputs):
        n = self.node(kind)
        if geometry is not None:
            self.links.new(geometry, n.inputs[0])
        for name, value in inputs.items():
            self.put(n.inputs[name], value)
        return n

    def join(self, geometries):
        if len(geometries) == 1:
            return geometries[0]
        n = self.node("GeometryNodeJoinGeometry")
        # Join takes its inputs top to bottom, and a new link goes on top: link the last first
        for g in reversed(geometries):
            self.links.new(g, n.inputs[0])
        return n.outputs[0]


def _in(node, name):
    """The input called `name` that is in use (nodes with typed sockets keep one per type)."""
    found = [s for s in node.inputs if s.name == name]
    return next((s for s in found if s.enabled), found[0])


def _out(node, name=None):
    found = [s for s in node.outputs if name is None or s.name == name]
    return next((s for s in found if s.enabled), found[0])


def _fold(op, *a):
    f = {
        "ADD": lambda x, y: x + y, "SUBTRACT": lambda x, y: x - y, "MULTIPLY": lambda x, y: x * y,
        "DIVIDE": lambda x, y: x / y if y != 0 else 0.0, "POWER": _safe_pow,
        "LOGARITHM": lambda x, b: math.log(x) / math.log(b) if x > 0 and b > 0 and b != 1 else 0.0,
        "SQRT": lambda x: math.sqrt(x) if x > 0 else 0.0, "ABSOLUTE": abs, "EXPONENT": math.exp,
        "MINIMUM": min, "MAXIMUM": max, "LESS_THAN": lambda x, y: float(x < y),
        "GREATER_THAN": lambda x, y: float(x > y), "SIGN": lambda x: float(np.sign(x)),
        "COMPARE": lambda x, y, e: float(abs(x - y) <= max(e, 1e-5) if e else x == y),
        "ROUND": lambda x: math.floor(x + 0.5), "FLOOR": math.floor, "CEIL": math.ceil,
        "FLOORED_MODULO": lambda x, y: x - y * math.floor(x / y) if y else 0.0,
        "SINE": math.sin, "COSINE": math.cos, "TANGENT": math.tan,
        "ARCSINE": lambda x: math.asin(max(-1.0, min(1.0, x))),
        "ARCCOSINE": lambda x: math.acos(max(-1.0, min(1.0, x))),
        "ARCTANGENT": math.atan, "ARCTAN2": math.atan2,
        "RADIANS": math.radians, "DEGREES": math.degrees,
    }[op]
    return float(f(*[float(x) for x in a]))


def _safe_pow(x, y):
    try:
        r = math.pow(x, y)
    except (ValueError, OverflowError):
        return 0.0
    return r


# ---------------------------------------------------------------------------------------
# shared groups: the hash, value noise and Voronoi F1, the same as shapes/expr.py

def shape_functions():
    from .shapes.expr import FUNCTIONS
    return FUNCTIONS


def _hash_group(parts):
    """uint32 hash of `parts` integers -> 0..1, exactly as expr._hash01 (in float32)."""
    import bpy
    name = f"{PREFIX}Hash{parts}"
    tree = bpy.data.node_groups.get(name)
    if tree is not None:
        return tree
    tree = bpy.data.node_groups.new(name, "GeometryNodeTree")
    g = Graph(tree)
    h = _i32(SEED)
    for k in range(parts):
        p = g.input("ABCDE"[k], "NodeSocketInt")
        h = g.imath("MULTIPLY", g.bits("XOR", h, p), _i32(M1))
        h = g.bits("XOR", h, g.bits("SHIFT", h, shift=-13))   # negative shift: logical right
    h = g.imath("MULTIPLY", g.bits("XOR", h, g.bits("SHIFT", h, shift=-15)), _i32(M2))
    h = g.bits("XOR", h, g.bits("SHIFT", h, shift=-13))
    hi = g.bits("SHIFT", h, shift=-8)                          # top 24 bits: exact as a float
    lo = g.bits("AND", h, 255)
    value = g.add(g.div(hi, 16777216.0), g.div(lo, 4294967296.0))
    g.output("Value", value, "NodeSocketFloat")
    _layout(tree)
    return tree


def _fade(g, t):
    return g.mul(g.mul(g.mul(t, t), t), g.add(g.mul(t, g.sub(g.mul(t, 6.0), 15.0)), 10.0))


def _noise_group():
    import bpy
    name = f"{PREFIX}Noise"
    tree = bpy.data.node_groups.get(name)
    if tree is not None:
        return tree
    tree = bpy.data.node_groups.new(name, "GeometryNodeTree")
    g = Graph(tree)
    hash5 = _hash_group(5)
    coords = [g.input(a) for a in "XYZ"]
    cells = [g.to_int(c) for c in coords]
    fades = [_fade(g, g.sub(c, cell)) for c, cell in zip(coords, cells)]

    def corner(dx, dy, dz):
        parts = [cells[0] if not dx else g.imath("ADD", cells[0], 1),
                 cells[1] if not dy else g.imath("ADD", cells[1], 1),
                 cells[2] if not dz else g.imath("ADD", cells[2], 1)]
        return g.group(hash5, A=parts[0], B=parts[1], C=parts[2], D=0, E=0).outputs[0]

    def lerp(a, b, w):
        return g.add(a, g.mul(g.sub(b, a), w))

    ux, uy, uz = fades
    x00 = lerp(corner(0, 0, 0), corner(1, 0, 0), ux)
    x10 = lerp(corner(0, 1, 0), corner(1, 1, 0), ux)
    x01 = lerp(corner(0, 0, 1), corner(1, 0, 1), ux)
    x11 = lerp(corner(0, 1, 1), corner(1, 1, 1), ux)
    g.output("Value", lerp(lerp(x00, x10, uy), lerp(x01, x11, uy), uz), "NodeSocketFloat")
    _layout(tree)
    return tree


def _voronoi_group():
    import bpy
    name = f"{PREFIX}Voronoi"
    tree = bpy.data.node_groups.get(name)
    if tree is not None:
        return tree
    tree = bpy.data.node_groups.new(name, "GeometryNodeTree")
    g = Graph(tree)
    hash4 = _hash_group(4)
    coords = [g.input(a) for a in "XYZ"]
    base = [g.to_int(c) for c in coords]
    best = None
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            for dz in (-1, 0, 1):
                cx, cy, cz = (b if not d else g.imath("ADD", b, d) for b, d in zip(base, (dx, dy, dz)))
                fx = g.add(cx, g.group(hash4, A=cx, B=cy, C=cz, D=0).outputs[0])
                fy = g.add(cy, g.group(hash4, A=cy, B=cz, C=cx, D=0).outputs[0])
                fz = g.add(cz, g.group(hash4, A=cz, B=cx, C=cy, D=0).outputs[0])
                ex, ey, ez = g.sub(coords[0], fx), g.sub(coords[1], fy), g.sub(coords[2], fz)
                d = g.math("SQRT", g.add(g.add(g.mul(ex, ex), g.mul(ey, ey)), g.mul(ez, ez)))
                best = d if best is None else g.math("MINIMUM", best, d)
    g.output("Value", best, "NodeSocketFloat")
    _layout(tree)
    return tree


# ---------------------------------------------------------------------------------------
# maths -> nodes

POINT_MATHS = ("a point (x, y) can't be used in arithmetic or a function: pick one coordinate "
               "with [0], [1] or [2]")


class Exprs:
    """Compile shape-language maths (expr.py's syntax) into Math nodes. A call to a `def` is
    inlined: its body compiled with its inputs bound to the arguments' nodes."""

    def __init__(self, g, lookup, defs=None):
        self.g, self.lookup = g, lookup      # lookup(name) -> value, or None if unknown
        self.defs = defs or {}               # name -> ([inputs], body tree, body text, ...)
        self.depth = 0

    def scalar(self, value, text):
        if isinstance(value, tuple):
            raise ExprError(f"{POINT_MATHS} (in {text!r})")
        return value

    def __call__(self, text, extra=None):
        try:
            tree = ast.parse(str(text).strip(), mode="eval")
        except SyntaxError:
            raise ExprError(f"can't read the maths {text!r}") from None
        return self.walk(tree.body, extra or {}, text)

    def name(self, ident, extra, text):
        if ident in extra:
            return extra[ident]
        value = self.lookup(ident)
        if value is not None:
            return value
        if ident in CONSTANTS:
            return CONSTANTS[ident]
        raise ExprError(f"unknown name '{ident}' in {text!r}")

    def walk(self, node, extra, text):
        g = self.g
        if isinstance(node, ast.Constant):
            return float(node.value)
        if isinstance(node, ast.Name):
            return self.name(node.id, extra, text)
        if isinstance(node, ast.Tuple):
            if not 2 <= len(node.elts) <= 3:
                raise ExprError(f"a point has two or three coordinates (in {text!r})")
            return tuple(self.scalar(self.walk(e, extra, text), text) for e in node.elts)
        if isinstance(node, ast.Subscript):
            value = self.walk(node.value, extra, text)
            index = node.slice
            if not (isinstance(index, ast.Constant) and isinstance(index.value, int)):
                raise ExprError(f"pick a coordinate with [0], [1] or [2] (in {text!r})")
            if not isinstance(value, tuple) or not -len(value) <= index.value < len(value):
                raise ExprError(f"only a point can be picked from with [{index.value}] (in {text!r})")
            return value[index.value]
        if isinstance(node, ast.UnaryOp):
            v = self.scalar(self.walk(node.operand, extra, text), text)
            if isinstance(node.op, ast.USub):
                return g.neg(v)
            if isinstance(node.op, ast.Not):
                return g.math("COMPARE", v, 0.0, 0.0)
            return v
        if isinstance(node, ast.BinOp):
            a = self.scalar(self.walk(node.left, extra, text), text)
            b = self.scalar(self.walk(node.right, extra, text), text)
            op = type(node.op)
            if op is ast.Add:
                return g.add(a, b)
            if op is ast.Sub:
                return g.sub(a, b)
            if op is ast.Mult:
                return g.mul(a, b)
            if op is ast.Div:
                return g.div(a, b)
            if op is ast.Pow:
                return g.math("POWER", a, b)
            if op is ast.Mod:
                return g.math("FLOORED_MODULO", a, b)
            if op is ast.FloorDiv:
                return g.math("FLOOR", g.div(a, b))
            raise ExprError(f"that operator isn't allowed in {text!r}")
        if isinstance(node, ast.Compare):
            a = self.scalar(self.walk(node.left, extra, text), text)
            b = self.scalar(self.walk(node.comparators[0], extra, text), text)
            op = type(node.ops[0])
            if op is ast.Lt:
                return g.math("LESS_THAN", a, b)
            if op is ast.Gt:
                return g.math("GREATER_THAN", a, b)
            if op is ast.LtE:
                return g.sub(1.0, g.math("GREATER_THAN", a, b))
            if op is ast.GtE:
                return g.sub(1.0, g.math("LESS_THAN", a, b))
            if op is ast.Eq:
                return g.math("COMPARE", a, b, 0.0)
            return g.sub(1.0, g.math("COMPARE", a, b, 0.0))
        if isinstance(node, ast.BoolOp):
            values = [g.truth(self.scalar(self.walk(v, extra, text), text)) for v in node.values]
            out = values[0]
            for v in values[1:]:
                out = g.mul(out, v) if isinstance(node.op, ast.And) else g.math("MAXIMUM", out, v)
            return out
        if isinstance(node, ast.IfExp):
            test = g.truth(self.scalar(self.walk(node.test, extra, text), text))
            body, other = self.walk(node.body, extra, text), self.walk(node.orelse, extra, text)
            if isinstance(body, tuple) or isinstance(other, tuple):
                if not (isinstance(body, tuple) and isinstance(other, tuple) and len(body) == len(other)):
                    raise ExprError(f"both sides of the `if` need to be points of the same size (in {text!r})")
                return tuple(g.mix(o, b, test) for b, o in zip(body, other))
            return g.mix(other, body, test)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            name = node.func.id
            if name in self.defs and name not in shape_functions():
                return self.inline(name, node, extra, text)
            args = [self.scalar(self.walk(a, extra, text), text) for a in node.args]
            return self.call(name, args, text)
        raise ExprError(f"{type(node).__name__} isn't allowed in an expression ({text!r})")

    def inline(self, name, node, extra, text):
        inputs, body, body_text = self.defs[name][:3]
        if len(node.args) != len(inputs):
            raise ExprError(f"{name} takes {len(inputs)} input{'s' if len(inputs) != 1 else ''} "
                            f"({', '.join(inputs)}), got {len(node.args)} in {text!r}")
        if self.depth >= 32:
            raise ExprError(f"{name} calls itself (or goes 32 calls deep), which never finishes")
        inner = dict(extra)
        inner.update({p: self.walk(a, extra, text) for p, a in zip(inputs, node.args)})
        self.depth += 1
        try:
            return self.walk(body, inner, body_text)
        finally:
            self.depth -= 1

    def call(self, fn, a, text):
        g = self.g
        simple = {"sin": "SINE", "cos": "COSINE", "tan": "TANGENT", "asin": "ARCSINE",
                  "acos": "ARCCOSINE", "atan": "ARCTANGENT", "sqrt": "SQRT", "abs": "ABSOLUTE",
                  "sign": "SIGN", "floor": "FLOOR", "ceil": "CEIL", "round": "ROUND",
                  "exp": "EXPONENT", "radians": "RADIANS", "degrees": "DEGREES"}
        if fn in simple and len(a) == 1:
            return g.math(simple[fn], a[0])
        if fn == "atan2" and len(a) == 2:
            return g.math("ARCTAN2", a[0], a[1])
        if fn == "log" and len(a) == 1:
            return g.math("LOGARITHM", a[0], math.e)
        if fn == "pow" and len(a) == 2:
            return g.math("POWER", a[0], a[1])
        if fn in ("min", "max") and len(a) == 2:
            return g.math("MINIMUM" if fn == "min" else "MAXIMUM", a[0], a[1])
        if fn == "mod" and len(a) == 2:
            return g.math("FLOORED_MODULO", a[0], a[1])
        if fn == "hypot" and len(a) == 2:
            return g.math("SQRT", g.add(g.mul(a[0], a[0]), g.mul(a[1], a[1])))
        if fn == "clamp" and 1 <= len(a) <= 3:
            lo, hi = (a + [0.0, 1.0][len(a) - 1:])[1:3] if len(a) > 1 else (0.0, 1.0)
            return g.math("MINIMUM", g.math("MAXIMUM", a[0], lo), hi)
        if fn in ("mix", "lerp") and len(a) == 3:
            return g.mix(a[0], a[1], a[2])
        if fn == "smoothstep" and len(a) == 3:
            span = g.sub(a[1], a[0])
            t = g.math("MINIMUM", g.math("MAXIMUM", g.div(g.sub(a[2], a[0]), span), 0.0), 1.0)
            return g.mul(g.mul(t, t), g.sub(3.0, g.mul(2.0, t)))
        if fn == "fract" and len(a) == 1:
            return g.sub(a[0], g.math("FLOOR", a[0]))
        if fn == "step" and len(a) == 2:
            return g.sub(1.0, g.math("LESS_THAN", a[1], a[0]))
        if fn in ("noise", "voronoi") and 1 <= len(a) <= 3:
            args = a + [0.0] * (3 - len(a))
            tree = _noise_group() if fn == "noise" else _voronoi_group()
            if all(isinstance(v, float) for v in args):
                from .shapes import expr as shape_expr
                return float(shape_expr.evaluate(f"{fn}({args[0]!r}, {args[1]!r}, {args[2]!r})", {}))
            return g.group(tree, X=args[0], Y=args[1], Z=args[2]).outputs[0]
        raise ExprError(f"{fn}() with {len(a)} argument(s) has no node version in {text!r}")


# ---------------------------------------------------------------------------------------
# profiles: the kernel's points, rebuilt from the same maths

class ProfileNodes:
    """Turns one `profile` block into a point cloud (one point per profile point, in order),
    using the kernel's profile at the defaults to know which points exist."""

    def __init__(self, g, ex, ops, kernel_profile, scope):
        self.g, self.ex, self.k = g, ex, kernel_profile
        self.ops = {}                    # key -> (word, positional, named, repeat values)
        self._collect(ops, scope, {}, ())
        self.closed = kernel_profile.closed
        self.origins = kernel_profile.final_origin
        self._cache = {}

    def _collect(self, ops, scope, extra, rounds):
        """Every command by the key the kernel gave it, with the repeat values it ran with
        (repeats unrolled here; check() refuses counts that follow a slider)."""
        for word, rest, line in ops:
            if word == "keep":
                continue
            key = language._key(line, rounds)
            if word == "repeat":
                var, count = language.repeat_header(rest, line)
                times = language.integer(count, dict(scope, **extra), "repeat count", 0, 4096)
                for i in range(times):
                    self._collect(rest.body, scope, dict(extra, **{var: float(i)}), tuple(rounds) + (i,))
                continue
            pos, named = split_args(rest, KEYWORDS.get(word, ()))
            if word == "follow":
                call = language.follow_call(pos, named, line)
                named = dict(named, x=f"({call})[0]", y=f"({call})[1]")
            self.ops[key] = (word, pos, named, extra)

    def _op(self, line):
        return self.ops[line][:3]

    def E(self, key, text, more=None):
        """Compile maths written on the command `key`, with its repeat values in scope."""
        extra = self.ops[key][3]
        return self.ex(text, dict(extra, **(more or {})) if (extra or more) else None)

    # single values (not fields) for any point the kernel made before corners were cut
    def point(self, origin):
        if origin in self._cache:
            return self._cache[origin]
        line, kind, k = origin
        word, pos, named = self._op(line)
        if kind == "pt":
            value = (self.E(line, pos[0]), self.E(line, pos[1]))
        elif kind == "curve":
            t = float(self.k.curves[line][k])
            value = (self.E(line, named["x"], {"t": t}), self.E(line, named["y"], {"t": t}))
        elif kind == "arc":
            value = self.arc_point(line, float(k))
        elif kind == "spline":
            value = self.spline_points(line, [k])[0]
        else:
            raise NotInNodes(f"line {line}: a corner next to another corner's rounding has no node version")
        self._cache[origin] = value
        return value

    def arc_geometry(self, line):
        key = ("arcgeo", line)
        if key in self._cache:
            return self._cache[key]
        g = self.g
        info = self.k.arcs[line]
        word, pos, named = self._op(line)
        x0, y0 = self.point(info["start"])
        x1, y1 = self.E(line, pos[0]), self.E(line, pos[1])
        radius = self.E(line, named["radius"])
        dx, dy = g.sub(x1, x0), g.sub(y1, y0)
        span = g.math("SQRT", g.add(g.mul(dx, dx), g.mul(dy, dy)))
        half = g.mul(span, 0.5)
        height = g.math("SQRT", g.math("MAXIMUM", g.sub(g.mul(radius, radius), g.mul(half, half)), 0.0))
        side = -1.0 if info["clockwise"] else 1.0
        mx, my = g.mul(g.add(x0, x1), 0.5), g.mul(g.add(y0, y1), 0.5)
        nx, ny = g.div(g.neg(dy), span), g.div(dx, span)
        cx, cy = g.add(mx, g.mul(nx, g.mul(height, side))), g.add(my, g.mul(ny, g.mul(height, side)))
        a0 = g.math("ARCTAN2", g.sub(y0, cy), g.sub(x0, cx))
        a1 = g.math("ARCTAN2", g.sub(y1, cy), g.sub(x1, cx))
        if info["clockwise"]:
            a1 = g.sub(a1, g.mul(math.tau, g.math("GREATER_THAN", a1, a0)))
        else:
            a1 = g.add(a1, g.mul(math.tau, g.math("LESS_THAN", a1, a0)))
        geo = (cx, cy, g.math("ABSOLUTE", radius), a0, g.sub(a1, a0), info["steps"])
        self._cache[key] = geo
        return geo

    def arc_point(self, line, k):
        g = self.g
        cx, cy, r, a0, sweep, steps = self.arc_geometry(line)
        a = g.add(a0, g.mul(sweep, g.div(k, float(steps))))
        return g.add(cx, g.mul(r, g.math("COSINE", a))), g.add(cy, g.mul(r, g.math("SINE", a)))

    def corner_geometry(self, line):
        key = ("corner", line)
        if key in self._cache:
            return self._cache[key]
        g = self.g
        info = self.k.corner_info[line]
        word, pos, named = self._op(line)
        size = self.E(line, named[info["kind"]])
        (px, py), (cx, cy), (nx, ny) = (self.point(info[w]) for w in ("prev", "at", "next"))

        def unit(x, y):
            length = g.math("SQRT", g.add(g.mul(x, x), g.mul(y, y)))
            return g.div(x, length), g.div(y, length)

        uax, uay = unit(g.sub(cx, px), g.sub(cy, py))
        ubx, uby = unit(g.sub(nx, cx), g.sub(ny, cy))
        cosine = g.math("MINIMUM", g.math("MAXIMUM", g.add(g.mul(uax, ubx), g.mul(uay, uby)), -1.0), 1.0)
        turn = g.math("ARCCOSINE", cosine)
        cut = g.mul(size, g.math("TANGENT", g.mul(turn, 0.5))) if info["kind"] == "round" else size
        q1 = (g.sub(cx, g.mul(uax, cut)), g.sub(cy, g.mul(uay, cut)))
        q2 = (g.add(cx, g.mul(ubx, cut)), g.add(cy, g.mul(uby, cut)))
        if info["kind"] == "chamfer":
            geo = ("chamfer", q1, q2)
        else:
            bx, by = unit(g.sub(ubx, uax), g.sub(uby, uay))
            reach = g.div(size, g.math("COSINE", g.mul(turn, 0.5)))
            ox, oy = g.add(cx, g.mul(bx, reach)), g.add(cy, g.mul(by, reach))
            a0 = g.math("ARCTAN2", g.sub(q1[1], oy), g.sub(q1[0], ox))
            side = g.sub(g.mul(uax, uby), g.mul(uay, ubx))
            sweep = g.mul(turn, g.sub(g.mul(2.0, g.math("GREATER_THAN", side, 0.0)), 1.0))
            geo = ("round", ox, oy, size, a0, sweep, info["steps"])
        self._cache[key] = geo
        return geo

    # the run of points, as fields over a Points node's index
    def run(self, line, kind, ks):
        g = self.g
        contiguous = all(b - a == 1 for a, b in zip(ks, ks[1:]))
        kf = g.add(g.index, float(ks[0])) if contiguous else g.table(ks, g.index)
        word, pos, named = self._op(line) if line in self.ops else (None, [], {})
        if kind == "pt":
            x, y = self.point((line, kind, ks[0]))
        elif kind == "curve":
            t = g.table([float(self.k.curves[line][k]) for k in ks], g.index)
            x, y = self.E(line, named["x"], {"t": t}), self.E(line, named["y"], {"t": t})
        elif kind == "spline":
            return g.join(self.spline_runs(line, ks))
        elif kind == "arc":
            x, y = self.arc_point(line, kf)
        else:
            geo = self.corner_geometry(line)
            if geo[0] == "chamfer":
                (x1, y1), (x2, y2) = geo[1], geo[2]
                x, y = g.mix(x1, x2, kf), g.mix(y1, y2, kf)
            else:
                _kind, ox, oy, size, a0, sweep, steps = geo
                a = g.add(a0, g.mul(sweep, g.div(kf, float(steps))))
                x, y = g.add(ox, g.mul(size, g.math("COSINE", a))), g.add(oy, g.mul(size, g.math("SINE", a)))
        pts = g.geo("GeometryNodePoints", Count=len(ks), Position=g.xyz(x, y, 0.0))
        return pts.outputs[0]

    # splines: each span between two points is its own run, with that span's four control
    # points as single values and u (0..1 along the span) per point, as solids.spline_at
    def _spline_controls(self, line):
        key = ("splinectl", line)
        if key not in self._cache:
            g = self.g
            info = self.k.splines[line]
            word, pos, named = self._op(line)
            listed = [tuple(self.E(line, v) for v in grp) for grp in _groups(", ".join(pos))]
            ctrl = ([self.point(info["start"])] if info["start"] is not None else []) + listed
            first = tuple(g.sub(g.mul(2.0, a), b) for a, b in zip(ctrl[0], ctrl[1]))
            last = tuple(g.sub(g.mul(2.0, a), b) for a, b in zip(ctrl[-1], ctrl[-2]))
            self._cache[key] = ([first] + ctrl + [last], len(ctrl) - 1)
        return self._cache[key]

    def _span(self, P, seg, u):
        g = self.g
        p0, p1, p2, p3 = P[seg], P[seg + 1], P[seg + 2], P[seg + 3]

        def knot(a, b):
            dx, dy = g.sub(b[0], a[0]), g.sub(b[1], a[1])
            d = g.math("SQRT", g.add(g.mul(dx, dx), g.mul(dy, dy)))
            return g.math("SQRT", g.math("MAXIMUM", d, 1e-12))
        t1 = knot(p0, p1)
        t2 = g.add(t1, knot(p1, p2))
        t3 = g.add(t2, knot(p2, p3))
        tt = g.add(t1, g.mul(u, g.sub(t2, t1)))

        def lerp(a, b, ta, tb):
            w = g.div(g.sub(tt, ta), g.sub(tb, ta))
            return tuple(g.add(av, g.mul(g.sub(bv, av), w)) for av, bv in zip(a, b))
        a1, a2, a3 = lerp(p0, p1, 0.0, t1), lerp(p1, p2, t1, t2), lerp(p2, p3, t2, t3)
        b1, b2 = lerp(a1, a2, 0.0, t2), lerp(a2, a3, t1, t3)
        return lerp(b1, b2, t1, t2)

    def _seg_u(self, line, k):
        P, m = self._spline_controls(line)
        t = float(self.k.splines[line]["t"][k])
        s = min(max(t * m, 0.0), float(m))
        seg = min(int(math.floor(s)), m - 1)
        return seg, s - seg

    def spline_points(self, line, ks):
        P, _m = self._spline_controls(line)
        return [self._span(P, *self._seg_u(line, k))[:2] for k in ks]

    def spline_runs(self, line, ks):
        g = self.g
        P, _m = self._spline_controls(line)
        runs, cur = [], None
        for k in ks:
            seg, u = self._seg_u(line, k)
            if cur and cur[0] == seg:
                cur[1].append(u)
            else:
                cur = [seg, [u]]
                runs.append(cur)
        out = []
        for seg, us in runs:
            x, y = self._span(P, seg, g.table(us, g.index))
            out.append(g.geo("GeometryNodePoints", Count=len(us), Position=g.xyz(x, y, 0.0)).outputs[0])
        return out

    def cloud(self):
        runs, cur = [], None
        for line, kind, k in self.origins:
            if cur and cur[0] == line and cur[1] == kind:
                cur[2].append(k)
            else:
                cur = [line, kind, [k]]
                runs.append(cur)
        return self.g.join([self.run(line, kind, ks) for line, kind, ks in runs]), len(self.origins)


# ---------------------------------------------------------------------------------------
# solids

def _sample(g, cloud, field, index, kind="FLOAT_VECTOR"):
    n = g.node("GeometryNodeSampleIndex", data_type=kind, domain="POINT")
    g.links.new(cloud, _in(n, "Geometry"))
    g.put(_in(n, "Value"), field)
    g.put(_in(n, "Index"), index)
    return _out(n, "Value")


def _position(g):
    return g.node("GeometryNodeInputPosition").outputs[0]


def _orient_axis(g, geometry, axis):
    """The kernel builds along +Z and swaps axes for `axis y` / `axis x` (solids._orient)."""
    axis = str(axis or "z").lower().lstrip("+")
    if axis == "z":
        return geometry
    x, y, z = g.split(_position(g))
    vec = g.xyz(x, g.neg(z), y) if axis == "y" else g.xyz(z, y, g.neg(x))
    return g.geo("GeometryNodeSetPosition", geometry, Position=g.vector(vec)).outputs[0]


def _grid(g, columns, rows):
    """A grid of columns x rows vertices with quads between them; (col, row) per vertex."""
    grid = g.geo("GeometryNodeMeshGrid", **{"Vertices X": columns, "Vertices Y": rows})
    col = g.imath("DIVIDE_FLOOR", g.index, rows)
    row = g.imath("MODULO", g.index, rows)
    return grid.outputs[0], col, row


def _merge(g, geometry, distance):
    return g.geo("GeometryNodeMergeByDistance", geometry, Distance=distance).outputs[0]


def _revolve(g, cloud, n, closed, segments, axis, distance, degrees=None, cap=True):
    """Spin the profile: a grid of profile points x rings, welded where the rings close and
    on the axis. `degrees` (a value) makes a part turn, whose two ends get the profile itself
    as a face (an outline that starts and ends on the axis, or a closed one), as
    solids.revolve does."""
    columns = n + (1 if closed else 0)
    rows = g.add(segments, 1) if not isinstance(segments, (int, float)) else int(segments) + 1
    if not isinstance(rows, int):
        rows = g.to_int(rows, "ROUND")
    mesh, col, row = _grid(g, columns, rows)
    prof = _sample(g, cloud, _position(g), g.imath("MODULO", col, n) if closed else col)
    r, z, _ = g.split(prof)
    sweep = math.tau if degrees is None else g.math("RADIANS", degrees)
    angle = g.mul(row, g.div(sweep, segments))
    pos = g.xyz(g.mul(r, g.math("COSINE", angle)), g.mul(r, g.math("SINE", angle)), z)
    mesh = g.geo("GeometryNodeSetPosition", mesh, Position=g.vector(pos)).outputs[0]
    pieces = [mesh]
    if degrees is not None and cap:
        # the side faces look in for an anticlockwise profile; Fill Curve's face looks up
        # +Z, which the turn to the start plane points at -Y (out of the start end)
        ccw = _counter_clockwise(g, cloud, n)
        curve = g.geo("GeometryNodePointsToCurves", cloud).outputs[0]
        curve = g.geo("GeometryNodeSetSplineCyclic", curve, Cyclic=True).outputs[0]
        for end, theta in ((0, 0.0), (1, sweep)):
            fill = g.geo("GeometryNodeFillCurve", curve)
            _in(fill, "Mode").default_value = "N-gons"
            x, y, _ = g.split(_position(g))
            placed = g.geo("GeometryNodeSetPosition", fill.outputs[0],
                           Position=g.vector(g.xyz(g.mul(x, g.math("COSINE", theta)),
                                                   g.mul(x, g.math("SINE", theta)), y)))
            flip = g.geo("GeometryNodeFlipFaces", placed.outputs[0])
            g.put(flip.inputs["Selection"], ccw if end == 0 else g.sub(1.0, ccw))
            pieces.append(flip.outputs[0])
    return _merge(g, _orient_axis(g, g.join(pieces), axis), distance)


def _counter_clockwise(g, cloud, n):
    """1 if the closed outline runs anticlockwise (positive area), else 0."""
    pos = _position(g)
    nxt = _sample(g, cloud, pos, g.imath("MODULO", g.imath("ADD", g.index, 1), n))
    bx, by, _ = g.split(pos)
    nx, ny, _ = g.split(nxt)
    stat = g.node("GeometryNodeAttributeStatistic", data_type="FLOAT", domain="POINT")
    g.links.new(cloud, _in(stat, "Geometry"))
    g.put(_in(stat, "Attribute"), g.sub(g.mul(bx, ny), g.mul(nx, by)))
    return g.math("GREATER_THAN", _out(stat, "Sum"), 0.0)


def _miters(g, cloud, n):
    """Per point: the corner's inset direction for a unit inset (solids.inset), stored as
    the attribute `cs_miter` on the cloud."""
    pos = _position(g)
    prev = _sample(g, cloud, pos, g.imath("FLOORED_MODULO", g.imath("ADD", g.index, -1), n))
    nxt = _sample(g, cloud, pos, g.imath("MODULO", g.imath("ADD", g.index, 1), n))
    px, py, _ = g.split(prev)
    bx, by, _ = g.split(pos)
    nx, ny, _ = g.split(nxt)
    turn = g.sub(g.mul(2.0, _counter_clockwise(g, cloud, n)), 1.0)

    def normal(ax, ay, cx, cy):
        ex, ey = g.sub(cx, ax), g.sub(cy, ay)
        length = g.math("SQRT", g.add(g.mul(ex, ex), g.mul(ey, ey)))
        return g.mul(g.div(g.neg(ey), length), turn), g.mul(g.div(ex, length), turn)

    n1x, n1y = normal(px, py, bx, by)
    n2x, n2y = normal(bx, by, nx, ny)
    k = g.add(1.0, g.add(g.mul(n1x, n2x), g.mul(n1y, n2y)))
    miter = g.xyz(g.div(g.add(n1x, n2x), k), g.div(g.add(n1y, n2y), k), 0.0)
    store = g.node("GeometryNodeStoreNamedAttribute", data_type="FLOAT_VECTOR", domain="POINT")
    g.links.new(cloud, _in(store, "Geometry"))
    _in(store, "Name").default_value = "cs_miter"
    g.put(_in(store, "Value"), miter)
    return _out(store, "Geometry")


def _extrude_rows(g, ex, named, positional, scope, res, line_no, depth, taper):
    """Row constants (a, b, c, e) so that, with L = |depth|, r = round radius:
    z = (a*r + b*L) * sign(depth), inset = c*r, scale = 1 + (taper - 1)*e."""
    rounding = float(language.number(named.get("round", 0.0), scope, "round"))
    steps = language.integer(named.get("steps", 1), scope, "steps", 1, 4096)
    if rounding <= 0:
        rows = [(0.0, k / steps, 0.0, k / steps) for k in range(steps + 1)]
        return rows, None
    pieces = 4
    if res is not None:
        pieces = res.lookup(("round", line_no), "round") or solids.circle_steps(rounding, math.pi / 2, res.tolerance)
    pieces = max(1, int(pieces))
    length = abs(float(language.number(depth, scope, "depth")))
    rows = []
    for k in range(pieces + 1):
        a = (math.pi / 2) * k / pieces
        rows.append((1 - math.cos(a), 0.0, 1 - math.sin(a), 0.0))
    if length - 2 * rounding > 1e-12 * length:
        for k in range(1, steps):
            rows.append((1.0 - 2.0 * k / steps, k / steps, 0.0, 0.0))     # r + (L - 2r) k/steps
    top = []
    for k in range(pieces, -1, -1):
        a = (math.pi / 2) * k / pieces
        top.append((-(1 - math.cos(a)), 1.0, 1 - math.sin(a), 0.0))      # L - r(1 - cos a)
    if length - 2 * rounding <= 1e-12 * length:                          # meets the bottom
        top = top[1:]
    return rows + top, ex(named["round"])


def _extrude(g, ex, cloud, n, closed, named, positional, scope, res, line_no, distance):
    if named.get("taper") is not None and named.get("round") is not None:
        raise NotInNodes(f"line {line_no}: an extrude can taper or round its ends, not both")
    depth_text = positional[0] if positional else named.get("depth", 1.0)
    depth = ex(depth_text)
    taper = ex(named.get("taper", 1.0))
    rows, radius = _extrude_rows(g, ex, named, positional, scope, res, line_no, depth_text, taper)
    if radius is not None and not closed:
        raise NotInNodes(f"line {line_no}: rounding the ends needs a closed profile")
    length, sign = g.math("ABSOLUTE", depth), g.sub(g.mul(2.0, g.sub(1.0, g.math("LESS_THAN", depth, 0.0))), 1.0)
    if radius is not None:
        cloud = _miters(g, cloud, n)
    columns = n + (1 if closed else 0)
    mesh, col, row = _grid(g, columns, len(rows))
    a, b, c, e = (g.table([r[i] for r in rows], row) for i in range(4))
    rr = radius if radius is not None else 0.0

    def ring_xy(index_field, cc, ee):
        p = _sample(g, cloud, _position(g), index_field)
        x, y, _ = g.split(p)
        if radius is not None:
            m = g.node("GeometryNodeInputNamedAttribute", data_type="FLOAT_VECTOR")
            _in(m, "Name").default_value = "cs_miter"
            mx, my, _ = g.split(_sample(g, cloud, _out(m, "Attribute"), index_field))
            d = g.mul(cc, rr)
            x, y = g.add(x, g.mul(mx, d)), g.add(y, g.mul(my, d))
        s = g.add(1.0, g.mul(g.sub(taper, 1.0), ee))
        return g.mul(x, s), g.mul(y, s)

    x, y = ring_xy(g.imath("MODULO", col, n) if closed else col, c, e)
    z = g.mul(g.add(g.mul(a, rr), g.mul(b, length)), sign)
    mesh = g.geo("GeometryNodeSetPosition", mesh, Position=g.vector(g.xyz(x, y, z))).outputs[0]
    pieces = [mesh]
    capped = str(named.get("cap", "yes")).lower() not in ("0", "no", "false")
    if closed and capped:
        # Fill Curve's face always looks up +Z, while the sides face out for an anticlockwise
        # outline and in for a clockwise one: flip the caps to match the sides (the whole part
        # is turned outward at the end)
        ccw = _counter_clockwise(g, cloud, n)
        for which in (0, len(rows) - 1):
            ra, rb, rc, re = rows[which]
            cx, cy = ring_xy(g.index, rc, re)
            flat = g.geo("GeometryNodeSetPosition", cloud, Position=g.vector(g.xyz(cx, cy, 0.0))).outputs[0]
            curve = g.geo("GeometryNodePointsToCurves", flat).outputs[0]
            curve = g.geo("GeometryNodeSetSplineCyclic", curve, Cyclic=True).outputs[0]
            fill = g.geo("GeometryNodeFillCurve", curve)
            _in(fill, "Mode").default_value = "N-gons"
            cz = g.mul(g.add(g.mul(ra, rr), g.mul(rb, length)), sign)
            cap = g.geo("GeometryNodeSetPosition", fill.outputs[0], Offset=g.xyz(0.0, 0.0, cz)).outputs[0]
            flip = g.geo("GeometryNodeFlipFaces", cap)
            g.put(flip.inputs["Selection"], g.sub(1.0, ccw) if which else ccw)
            pieces.append(flip.outputs[0])
    mesh = _merge(g, g.join(pieces), distance)
    return _orient_axis(g, mesh, named.get("axis", "z"))


def _surface(g, ex, positional, named, scope, res, line_no, distance):
    """A def of (u, v): a grid with one more column and row than the kernel's, every vertex
    placed by the def; Merge by Distance joins the seams where it closes and an end that
    shrinks to a point, as solids.surface does. An end of a loop gets an n-gon from Mesh
    Circle (dropped by the merge where that end has shrunk to a point)."""
    call, _columns_at, shape, cap = surface_setup(positional, named, scope, res, line_no)
    closed_u, closed_v = shape["closed_u"], shape["closed_v"]

    def count(key, closed):
        if key not in named:
            return int(shape[key])
        value = ex(named[key])            # written out: follows its sliders
        if isinstance(value, float):
            return int(shape[key])
        value = g.math("MAXIMUM", g.math("MINIMUM", g.math("ROUND", value), 4096.0), 3.0 if closed else 1.0)
        return g.to_int(value, "ROUND")
    n_u, n_v = count("around", closed_u), count("along", closed_v)

    def plus_one(n):
        return n + 1 if isinstance(n, int) else g.imath("ADD", n, 1)

    def at(u, v):
        point = ex(call, {"u": u, "v": v})
        if not isinstance(point, tuple) or len(point) != 3:
            raise ExprError(f"line {line_no}: the surface needs a point with three coordinates")
        return g.xyz(*point)

    mesh, col, row = _grid(g, plus_one(n_u), plus_one(n_v))
    # where it closes, the last column (row) is worked out as the first, so the two meet exactly
    u = g.div(g.imath("MODULO", col, n_u) if closed_u else col, float(n_u) if isinstance(n_u, int) else n_u)
    v = g.div(g.imath("MODULO", row, n_v) if closed_v else row, float(n_v) if isinstance(n_v, int) else n_v)
    mesh = g.geo("GeometryNodeSetPosition", mesh, Position=g.vector(at(u, v))).outputs[0]
    pieces = [mesh]
    if cap and closed_u and not closed_v:
        # Mesh Grid's quads look along u x v; the start end's n-gon is flipped to match and
        # the far end's isn't (a closed part is turned outward at the end of the part)
        for end in (0, 1):
            ring = g.geo("GeometryNodeMeshCircle", Vertices=n_u)
            ring.fill_type = "NGON"
            placed = g.geo("GeometryNodeSetPosition", ring.outputs[0],
                           Position=g.vector(at(g.div(g.index, float(n_u) if isinstance(n_u, int) else n_u),
                                                float(end)))).outputs[0]
            if end == 0:
                placed = g.geo("GeometryNodeFlipFaces", placed).outputs[0]
            pieces.append(placed)
    # an open sheet keeps Mesh Grid's winding (faces look along u x v), as solids.surface winds it
    return _merge(g, g.join(pieces), distance)


def _euler(g, x, y, z):
    n = g.node("FunctionNodeEulerToRotation")
    g.put(n.inputs[0], g.xyz(x, y, z))
    return n.outputs[0]


def _transform(g, geometry, move=(0.0, 0.0, 0.0), rotate=(0.0, 0.0, 0.0), scale=(1.0, 1.0, 1.0)):
    n = g.geo("GeometryNodeTransform", geometry)
    g.put(n.inputs["Translation"], g.xyz(*move))
    if any(not (isinstance(v, float) and v == 0.0) for v in rotate):
        g.put(n.inputs["Rotation"], _euler(g, *(g.math("RADIANS", v) for v in rotate)))
    g.put(n.inputs["Scale"], g.xyz(*scale))
    out = n.outputs[0]
    product = g.mul(g.mul(scale[0], scale[1]), scale[2])
    if not (isinstance(product, float) and product > 0):
        flip = g.geo("GeometryNodeFlipFaces", out)
        g.put(flip.inputs["Selection"], g.math("LESS_THAN", product, 0.0))
        out = flip.outputs[0]
    return out


def _outward(g, geometry, open_too=False):
    """Flip the whole part if its faces point in (signed volume below zero), as the kernel's
    orient_outward does. Right after a revolve or extrude that goes for open parts too, as in
    the kernel; later (after transforms, which move an open part's signed volume about) only a
    closed part is turned."""
    pos, normal = _position(g), g.node("GeometryNodeInputNormal").outputs[0]
    area = g.node("GeometryNodeInputMeshFaceArea").outputs[0]
    dot = g.node("ShaderNodeVectorMath", operation="DOT_PRODUCT")
    g.links.new(pos, dot.inputs[0])
    g.links.new(normal, dot.inputs[1])
    stat = g.node("GeometryNodeAttributeStatistic", data_type="FLOAT", domain="FACE")
    g.links.new(geometry, _in(stat, "Geometry"))
    g.put(_in(stat, "Attribute"), g.mul(_out(dot, "Value"), area))
    # closed: every edge has exactly two faces (solids.is_closed)
    neighbours = g.node("GeometryNodeInputMeshEdgeNeighbors")
    open_edge = g.sub(1.0, g.math("COMPARE", _out(neighbours, "Face Count"), 2.0, 0.5))
    edges = g.node("GeometryNodeAttributeStatistic", data_type="FLOAT", domain="EDGE")
    g.links.new(geometry, _in(edges, "Geometry"))
    g.put(_in(edges, "Attribute"), open_edge)
    closed = g.math("LESS_THAN", _out(edges, "Max"), 0.5)
    flip = g.geo("GeometryNodeFlipFaces", geometry)
    g.put(flip.inputs["Selection"], g.math("LESS_THAN", _out(stat, "Sum"), 0.0) if open_too
          else g.mul(g.math("LESS_THAN", _out(stat, "Sum"), 0.0), closed))
    return flip.outputs[0]


def _vector_exprs(positional, named, default):
    if positional:
        if len(positional) == 1:
            return (positional[0],) * 3
        return tuple(positional)
    return tuple(named.get(k) if named.get(k) is not None else d for k, d in zip("xyz", default))


# ---------------------------------------------------------------------------------------
# a whole shape

# What a shape can use that has no node version yet: an id, and what the refusal says.
# docs/shape-nodes-gaps.md lists every id with what happens now and how it could be closed
# (an adapter modifier, a node group, a workflow); a test keeps the two lists in step.
GAPS = {
    "path": "a path (sweep along it, helix)",
    "loft": "a loft between profiles (write it as a `surface` instead)",
    "shell": "a shell (an open profile given thickness)",
    "named-bevel": "a bevel that picks edges by an `as` name, a part name, cap, cut or join",
    "slider-repeat": "a repeat whose count follows a slider",
}
_WORD_GAPS = {"path": "path", "sweep": "path", "helix": "path", "loft": "loft", "shell": "shell"}


def check(source, ids=False):
    """[(line, what)] for everything in the shape that has no node version yet (with
    `ids=True`, [(line, gap id)]: the ids in GAPS)."""
    shape = language.parse(source)
    found = []
    varying = _varying(shape)

    def gap(line, word):
        found.append((line, _WORD_GAPS.get(word, word)))

    def profile_problems(ops):
        for w, r, ln in ops:
            if w not in PROFILE_WORDS:
                gap(ln, w)
            elif w == "repeat":
                _var, count = language.repeat_header(r, ln)
                from .shapes.expr import names_used
                if names_used(count) & varying:
                    found.append((ln, "slider-repeat"))
                profile_problems(r.body)

    for _name, _mode, ops in shape.parts:
        paths = False
        for word, rest, line in ops:
            if word == "profile":
                profile_problems(rest)
            elif word == "bevel":
                try:
                    picked = language._bevel_options(rest, shape.values(), line)["select"]
                except (ShapeError, ExprError):
                    picked = []
                if set(picked) - NODE_SELECTORS:
                    found.append((line, "named-bevel"))
            elif word == "sweep" and paths:
                continue                 # the path block above already said so
            elif word not in PART_WORDS:
                paths = paths or word == "path"
                gap(line, word)
    for word, rest, line in shape.finish:
        if word not in FINISH_WORDS:
            gap(line, word)
        elif word == "bevel":
            try:
                picked = language._bevel_options(rest, shape.values(), line)["select"]
            except (ShapeError, ExprError):
                picked = []
            if set(picked) - NODE_SELECTORS:
                found.append((line, "named-bevel"))
    return found if ids else [(line, GAPS.get(g, g)) for line, g in found]


def _varying(shape):
    """The params, and the lets that change when a param does (tried at each end of its range)."""
    names = {p[0] for p in shape.params}
    base = shape.values()
    for name, _default, lo, hi in shape.params:
        for v in (lo, hi):
            try:
                other = shape.values({name: v})
            except ExprError:
                continue
            names |= {k for k, _t, _l in shape.lets if other.get(k) != base.get(k)}
    return names



def compile_shape(source, name="Code Shape", smooth=True):
    """The shape as a Geometry Nodes group: one input per `param`, a Geometry output.
    `smooth` shades it smooth with sharp edges by angle, as the add-on does (False: flat).
    Raises NotInNodes (naming the line) if it uses something with no node version."""
    import bpy
    problems = check(source)
    if problems:
        line, what = problems[0]
        raise NotInNodes(f"line {line}: {what} has no Geometry Nodes version yet "
                         "(keep this one as an add-on Code Shape)")
    shape = language.parse(source)
    plan, tolerance, at_defaults, _label, _chosen, _notes = shape._resolution()
    scope = shape.values()
    res = _Resolution("use", tolerance, plan) if tolerance is not None else None
    size = max((float(np.ptp(p.solid.verts, axis=0).max()) for p in at_defaults if len(p.solid.verts)),
               default=1.0) or 1.0
    distance = max(size * 1e-6, 1e-9)

    tree_name = f"{PREFIX}{name}"
    old = bpy.data.node_groups.get(tree_name)
    if old is not None:
        bpy.data.node_groups.remove(old)
    tree = bpy.data.node_groups.new(tree_name, "GeometryNodeTree")
    tree["codenodes_shape"] = source
    g = Graph(tree)
    values = {}
    for pname, default, lo, hi in shape.params:
        values[pname] = g.input(pname, "NodeSocketFloat", default, lo, hi)
    ex = Exprs(g, lambda ident: values.get(ident), shape.defs)
    for lname, text, _line in shape.lets:
        values[lname] = ex(text)

    parts, others = [], {}
    for pname, mode, ops in shape.parts:
        geometry = _part(g, ex, pname, ops, scope, res, distance, others)
        parts.append((pname, mode, geometry))

    adds = [p for p in parts if p[1] == "add"]
    if not adds:
        raise ShapeError("there is nothing to subtract from: give the shape a part that adds")
    cuts = [p for p in parts if p[1] != "add"]
    # like the add-on: parts that only add are put together; once something cuts, the adds
    # are unioned first (a cut through overlapping shells goes wrong) and then cut in order
    result = adds[0][2] if cuts else g.join([p[2] for p in adds])
    if cuts:
        for pname, mode, geometry in adds[1:] + cuts:
            op = {"add": "UNION", "subtract": "DIFFERENCE", "intersect": "INTERSECT"}[mode]
            b = g.node("GeometryNodeMeshBoolean", operation=op, solver="EXACT")
            b.label = f"{mode} {pname}"
            first, second = b.inputs[0], b.inputs[1]          # Mesh 1, and Mesh 2 (takes many)
            if op == "DIFFERENCE":
                g.links.new(result, first)
                g.links.new(geometry, second)
            else:
                g.links.new(result, second)
                g.links.new(geometry, second)
            # as the add-on does after every boolean: weld vertices it left a hair apart where
            # two parts' seams line up (they'd be zero-length edges and holes otherwise)
            result = _merge(g, _out(b, "Mesh"), SLIVER)

    finish = shape.finish_options()
    old_bevels = []
    if finish.get("bevels") and not _has_mesh_bevel():
        # before Blender 5.2 there is no Mesh Bevel node: a bevel of every sharp edge becomes a
        # Bevel modifier after the node one (limited by angle), as Shape to Nodes did before
        picky = [b for b in finish["bevels"] if b["select"]]
        if picky:
            raise NotInNodes(f"line {picky[0]['line']}: a bevel that picks edges needs Blender 5.2 or "
                             "newer (its Mesh Bevel node); keep this one as an add-on Code Shape")
        old_bevels, finish["bevels"] = finish["bevels"], []
    if finish.get("bevels"):
        # bevels once everything is cut, in the tree (Mesh Bevel), so widths follow sliders
        # tidy first, as the add-on does: merge what sits closer than a quarter of the
        # narrowest bevel (a sliver edge a boolean left would make the bevel overlap itself)
        widths = [ex(b["texts"]["width"]) for b in finish["bevels"]]
        narrowest = widths[0]
        for w in widths[1:]:
            narrowest = g.math("MINIMUM", narrowest, w)
        result = _merge(g, result, g.mul(narrowest, 0.25))
        result = _bevel(g, ex, result, finish["bevels"])
    if smooth:
        result = _shade(g, result, finish.get("smooth", False))
    g.output("Geometry", result)
    _layout(tree)
    # Bevel modifiers attach adds: only on a Blender without the Mesh Bevel node
    tree["codenodes_bevels"] = repr([(b["width"], b.get("segments", 1), b.get("angle", 30.0)) for b in old_bevels])
    # face-area weighted normals, the add-on's default: the same Weighted Normal modifier
    # shape_build.weighted_normals uses, after the node one (attach adds it)
    tree["codenodes_normals"] = finish.get("normals", "weighted") if smooth else ""
    # after booleans the add-on joins faces a cut split but left flat (shape_build._tidy_flat,
    # bmesh's limited dissolve); nodes can't dissolve, so attach adds a Decimate (Planar)
    # modifier, the same dissolve, after the node one
    tree["codenodes_tidy"] = bool(cuts)
    return tree


def _shade(g, geometry, all_smooth):
    faces = g.node("GeometryNodeSetShadeSmooth", domain="FACE")
    g.links.new(geometry, faces.inputs[0])
    faces.inputs["Shade Smooth"].default_value = True
    if all_smooth:
        return _drop(g, faces.outputs[0], BEVEL_FACES)
    edges = g.node("GeometryNodeSetShadeSmooth", domain="EDGE")
    g.links.new(faces.outputs[0], edges.inputs[0])
    angle = g.node("GeometryNodeInputMeshEdgeAngle").outputs["Unsigned Angle"]
    # sharp where the surface turns, except round a bevel's own faces (shape_build.smooth_bevels)
    made = g.node("GeometryNodeInputNamedAttribute", data_type="FLOAT")
    _in(made, "Name").default_value = BEVEL_FACES
    per_face = g.node("GeometryNodeFieldOnDomain", domain="FACE", data_type="FLOAT")
    g.links.new(_out(made, "Attribute"), _in(per_face, "Value"))
    on_edge = g.node("GeometryNodeFieldOnDomain", domain="EDGE", data_type="FLOAT")
    g.links.new(_out(per_face, "Value"), _in(on_edge, "Value"))
    smooth = g.math("MAXIMUM", g.math("LESS_THAN", angle, math.radians(SHARP_ANGLE)),
                    g.math("GREATER_THAN", _out(on_edge, "Value"), 0.0))
    g.put(edges.inputs["Shade Smooth"], smooth)
    return _drop(g, edges.outputs[0], BEVEL_FACES)


def _drop(g, geometry, name):
    drop = g.geo("GeometryNodeRemoveAttribute", geometry)
    _in(drop, "Name").default_value = name
    return drop.outputs[0]


# bevel selector words nodes can test edge by edge (the rest need part and name attributes:
# see `named-bevel` in docs/shape-nodes-gaps.md)
NODE_SELECTORS = {"sharp", "vertical", "horizontal", "top", "bottom", "convex", "concave"}


def _has_mesh_bevel():
    """Blender 5.2 added the Mesh Bevel node; before it, bevels go the old way (or not at all)."""
    import bpy
    return hasattr(bpy.types, "GeometryNodeMeshBevel")


def _shortest_diagonal(tri):
    """Triangulate splitting quads along their shorter diagonal: a menu socket in Blender 5,
    a property before."""
    if "Quad Method" in tri.inputs:
        _in(tri, "Quad Method").default_value = "Shortest Diagonal"
    else:
        tri.quad_method = 'SHORTEST_DIAGONAL'
    return tri


def _bevel_selection(g, ex, bevel):
    """0/1 per edge, as shape_build.edge_selection picks: of the edges between two faces
    that turn by `angle` or more, the ones every selector word matches."""
    texts = bevel["texts"]
    neighbours = g.node("GeometryNodeInputMeshEdgeNeighbors")
    two = g.math("COMPARE", _out(neighbours, "Face Count"), 2.0, 0.5)
    angles = g.node("GeometryNodeInputMeshEdgeAngle")
    limit = g.math("RADIANS", ex(texts["angle"]))
    real = g.mul(two, g.math("GREATER_THAN", _out(angles, "Unsigned Angle"), g.sub(limit, 1e-6)))
    keep = real
    direction_z = None
    for word in bevel["select"]:
        if word == "sharp":
            pick = real
        elif word in ("vertical", "horizontal"):
            if direction_z is None:
                ends = g.node("GeometryNodeInputMeshEdgeVertices")
                d = g.node("ShaderNodeVectorMath", operation="SUBTRACT")
                g.links.new(_out(ends, "Position 2"), d.inputs[0])
                g.links.new(_out(ends, "Position 1"), d.inputs[1])
                unit = g.node("ShaderNodeVectorMath", operation="NORMALIZE")
                g.links.new(_out(d, "Vector"), unit.inputs[0])
                sep = g.node("ShaderNodeSeparateXYZ")
                g.links.new(_out(unit, "Vector"), sep.inputs[0])
                direction_z = g.math("ABSOLUTE", sep.outputs[2])
            pick = g.mul(real, g.math("GREATER_THAN", direction_z, math.cos(math.radians(10)))
                         if word == "vertical" else g.math("LESS_THAN", direction_z, math.sin(math.radians(10))))
        elif word in ("top", "bottom"):
            sep = g.node("ShaderNodeSeparateXYZ")
            g.links.new(g.node("GeometryNodeInputNormal").outputs[0], sep.inputs[0])
            facing = (g.math("GREATER_THAN", sep.outputs[2], 0.9) if word == "top"
                      else g.math("LESS_THAN", sep.outputs[2], -0.9))
            # read per face, then carried to the edges: the mean of an edge's two faces is
            # above 0 when either of them looks that way
            per_face = g.node("GeometryNodeFieldOnDomain", domain="FACE", data_type="FLOAT")
            g.put(_in(per_face, "Value"), facing)
            on_edge = g.node("GeometryNodeFieldOnDomain", domain="EDGE", data_type="FLOAT")
            g.links.new(_out(per_face, "Value"), _in(on_edge, "Value"))
            pick = g.mul(real, g.math("GREATER_THAN", _out(on_edge, "Value"), 0.25))
        elif word in ("convex", "concave"):
            signed = _out(angles, "Signed Angle")
            pick = g.mul(real, g.math("GREATER_THAN", signed, 0.0) if word == "convex"
                         else g.math("LESS_THAN", signed, 0.0))
        else:
            raise NotInNodes(f"line {bevel.get('line')}: {GAPS['named-bevel']} has no Geometry Nodes "
                             "version yet (keep this one as an add-on Code Shape)")
        keep = g.mul(keep, pick)
    return keep


def _bevel(g, ex, geometry, bevels):
    """Bevels in turn with the Mesh Bevel node, as shape_build.apply_bevels does with bmesh:
    every set is picked on the unbevelled mesh first (kept as an edge attribute through the
    bevels before it), widths and segments can follow sliders."""
    names = []
    for k, bevel in enumerate(bevels):
        name = f"cn_bevel_{k}"
        store = g.node("GeometryNodeStoreNamedAttribute", data_type="BOOLEAN", domain="EDGE")
        g.links.new(geometry, store.inputs[0])
        _in(store, "Name").default_value = name
        g.put(_in(store, "Value"), g.math("GREATER_THAN", _bevel_selection(g, ex, bevel), 0.5))
        geometry = store.outputs[0]
        names.append(name)
    for bevel, name in zip(bevels, names):
        texts = bevel["texts"]
        picked = g.node("GeometryNodeInputNamedAttribute", data_type="BOOLEAN")
        _in(picked, "Name").default_value = name
        node = g.geo("GeometryNodeMeshBevel", geometry)
        g.links.new(_out(picked, "Attribute"), node.inputs["Selection"])
        width = ex(texts["width"])
        for key in ("Offset", "Start Left Offset", "Start Right Offset", "End Left Offset", "End Right Offset"):
            g.put(node.inputs[key], width)
        segments = ex(texts["segments"])
        g.put(node.inputs["Segments"], max(1, min(64, int(round(segments)))) if isinstance(segments, float)
              else g.to_int(g.math("MINIMUM", g.math("MAXIMUM", segments, 1.0), 64.0), "ROUND"))
        g.put(node.inputs["Shape"], ex(texts["shape"]))
        # remember the faces it made: their edges shade smooth (_shade, shape_build.smooth_bevels)
        mark = g.node("GeometryNodeStoreNamedAttribute", data_type="BOOLEAN", domain="FACE")
        g.links.new(node.outputs[0], mark.inputs[0])
        _in(mark, "Name").default_value = BEVEL_FACES
        before = g.node("GeometryNodeInputNamedAttribute", data_type="BOOLEAN")
        _in(before, "Name").default_value = BEVEL_FACES
        made = g.math("MAXIMUM", g.math("MAXIMUM", _out(node, "Edge Face"), _out(node, "Vertex Face")),
                      _out(before, "Attribute"))
        g.put(_in(mark, "Value"), g.math("GREATER_THAN", made, 0.5))
        geometry = mark.outputs[0]
    for name in names:
        drop = g.geo("GeometryNodeRemoveAttribute", geometry)
        _in(drop, "Name").default_value = name
        geometry = drop.outputs[0]
    return geometry


def _displace(g, ex, solid, positional, named, others, line_no):
    """Each vertex moved along its normal by maths of x, y, z (solids.displace): the part is
    turned outward first so the normals point out, Subdivide Mesh does `refine`, Geometry
    Proximity measures `distance(part)`, and Set Position moves by normal x amount."""
    text, needed = language.displace_maths(", ".join(positional), others, line_no)
    solid = _outward(g, solid)
    if "refine" in named:
        level = ex(named["refine"])
        sub = g.geo("GeometryNodeSubdivideMesh", solid)
        g.put(sub.inputs["Level"], max(0, min(6, int(round(level)))) if isinstance(level, float)
              else g.to_int(g.math("MINIMUM", g.math("MAXIMUM", level, 0.0), 6.0), "ROUND"))
        solid = sub.outputs[0]
    sep = g.node("ShaderNodeSeparateXYZ")
    g.links.new(_position(g), sep.inputs[0])
    extra = {"x": sep.outputs[0], "y": sep.outputs[1], "z": sep.outputs[2]}
    for kind, other in needed:
        # split quads along the shorter diagonal first, as the kernel does: a quad that isn't
        # flat then measures the same wherever its loop starts (see `quad-start`)
        signed = kind == "signed_distance"
        tri = _shortest_diagonal(g.geo("GeometryNodeTriangulate", _outward(g, others[other]) if signed else others[other]))
        prox = g.node("GeometryNodeProximity")
        prox.target_element = "FACES"
        g.links.new(tri.outputs[0], prox.inputs[0])
        value = _out(prox, "Distance")
        if signed:
            # inside or out: a ray from the vertex meets the part's skin from behind (the face
            # looks the way the ray goes) only when it starts inside. The kernel adds up solid
            # angles instead (solids.inside); the two agree except for a ray that runs exactly
            # along an edge, which a skew direction keeps rare.
            ray = g.node("GeometryNodeRaycast")
            g.links.new(tri.outputs[0], _in(ray, "Target Geometry"))
            _in(ray, "Ray Direction").default_value = SKEW
            _in(ray, "Ray Length").default_value = 1.0e4
            facing = g.node("ShaderNodeVectorMath", operation="DOT_PRODUCT")
            g.links.new(_out(ray, "Hit Normal"), facing.inputs[0])
            facing.inputs[1].default_value = SKEW
            within = g.mul(_out(ray, "Is Hit"), g.math("GREATER_THAN", _out(facing, "Value"), 0.0))
            value = g.mul(value, g.sub(1.0, g.mul(2.0, within)))
        extra[f"_{kind}_{other}"] = value
    amount = ex(text, extra)
    offset = g.node("ShaderNodeVectorMath", operation="SCALE")
    g.links.new(g.node("GeometryNodeInputNormal").outputs[0], offset.inputs[0])
    g.put(_in(offset, "Scale"), amount)
    moved = g.geo("GeometryNodeSetPosition", solid)
    g.links.new(_out(offset, "Vector"), moved.inputs["Offset"])
    return moved.outputs[0]


def _relax(g, ex, solid, positional, named):
    """Blur Attribute on the positions (solids.relax): Iterations rounds, the strength as the
    Weight (held at 0 or above), worked out on the mesh before the first round."""
    rounds = ex(positional[0])
    count = max(0, min(1000, int(round(rounds)))) if isinstance(rounds, float) \
        else g.to_int(g.math("MINIMUM", g.math("MAXIMUM", rounds, 0.0), 1000.0), "ROUND")
    if str(named.get("keep", "")).strip().lower() == "size":
        return _relax_keeping_size(g, ex, solid, named, count)
    blur = g.node("GeometryNodeBlurAttribute", data_type="FLOAT_VECTOR")
    g.links.new(_position(g), _in(blur, "Value"))
    g.put(blur.inputs["Iterations"], count)
    if "strength" in named:
        sep = g.node("ShaderNodeSeparateXYZ")
        g.links.new(_position(g), sep.inputs[0])
        weight = ex(named["strength"], {"x": sep.outputs[0], "y": sep.outputs[1], "z": sep.outputs[2]})
        g.put(blur.inputs["Weight"], g.math("MAXIMUM", weight, 0.0))
    else:
        blur.inputs["Weight"].default_value = 1.0
    moved = g.geo("GeometryNodeSetPosition", solid)
    g.links.new(_out(blur, "Value"), moved.inputs["Position"])
    return moved.outputs[0]


def _relax_keeping_size(g, ex, solid, named, count):
    """`relax n keep size` (solids.relax, keep_size): a Repeat Zone of two steps, each one
    round of Blur Attribute: half-way to where the blur puts a vertex, then the same half step
    back out from where the next blur would put it. The strength is worked out once, before
    the first round, and kept as an attribute for the blurs to read."""
    if "strength" in named:
        sep = g.node("ShaderNodeSeparateXYZ")
        g.links.new(_position(g), sep.inputs[0])
        weight = g.math("MAXIMUM", ex(named["strength"], {"x": sep.outputs[0], "y": sep.outputs[1], "z": sep.outputs[2]}), 0.0)
    else:
        weight = 1.0
    store = g.node("GeometryNodeStoreNamedAttribute", data_type="FLOAT", domain="POINT")
    g.links.new(solid, store.inputs[0])
    _in(store, "Name").default_value = "cn_relax"
    g.put(_in(store, "Value"), weight)
    held = g.node("GeometryNodeInputNamedAttribute", data_type="FLOAT")
    _in(held, "Name").default_value = "cn_relax"
    zone_in, zone_out = g.node("GeometryNodeRepeatInput"), g.node("GeometryNodeRepeatOutput")
    zone_in.pair_with_output(zone_out)
    g.put(zone_in.inputs["Iterations"], count)
    g.links.new(store.outputs[0], zone_in.inputs["Geometry"])
    geometry = zone_in.outputs["Geometry"]
    for step in (0.5, -0.5):
        blur = g.node("GeometryNodeBlurAttribute", data_type="FLOAT_VECTOR")
        g.links.new(_position(g), _in(blur, "Value"))
        blur.inputs["Iterations"].default_value = 1
        g.links.new(_out(held, "Attribute"), blur.inputs["Weight"])
        toward = g.node("ShaderNodeVectorMath", operation="SUBTRACT")
        g.links.new(_out(blur, "Value"), toward.inputs[0])
        g.links.new(_position(g), toward.inputs[1])
        scaled = g.node("ShaderNodeVectorMath", operation="SCALE")
        g.links.new(_out(toward, "Vector"), scaled.inputs[0])
        _in(scaled, "Scale").default_value = step
        moved = g.geo("GeometryNodeSetPosition", geometry)
        g.links.new(_out(scaled, "Vector"), moved.inputs["Offset"])
        geometry = moved.outputs[0]
    g.links.new(geometry, zone_out.inputs["Geometry"])
    return _drop(g, zone_out.outputs["Geometry"], "cn_relax")


def _drape(g, ex, solid, named, others, line_no):
    """A cloth over one part or several joined (solids.drape): Raycast straight down onto it (Triangulate ›
    Shortest Diagonal first, as the kernel splits quads) at the vertices, edge middles and face
    centres gives each vertex its support, kept as an attribute; then a Repeat Zone evens the
    heights out (Blur Attribute, one round) and lifts them back onto the support, `rounds` times."""
    names = language.drape_targets(named, others, line_no)
    target = others[names[0]] if len(names) == 1 else g.join([others[name] for name in names])
    tri = _shortest_diagonal(g.geo("GeometryNodeTriangulate", target))
    box = g.geo("GeometryNodeBoundBox", target)
    low, high = g.node("ShaderNodeSeparateXYZ"), g.node("ShaderNodeSeparateXYZ")
    g.links.new(_out(box, "Min"), low.inputs[0])
    g.links.new(_out(box, "Max"), high.inputs[0])
    z_min, z_max = low.outputs[2], high.outputs[2]
    floor = ex(named["floor"]) if "floor" in named else z_min
    gap = ex(named.get("gap", "0"))
    here = g.node("ShaderNodeSeparateXYZ")
    g.links.new(_position(g), here.inputs[0])
    ray = g.node("GeometryNodeRaycast")
    g.links.new(tri.outputs[0], _in(ray, "Target Geometry"))
    start = g.add(z_max, 1.0)
    g.put(_in(ray, "Source Position"), g.xyz(here.outputs[0], here.outputs[1], start))
    _in(ray, "Ray Direction").default_value = (0.0, 0.0, -1.0)
    g.put(_in(ray, "Ray Length"), g.add(g.sub(start, z_min), 1.0))
    hit_z = g.node("ShaderNodeSeparateXYZ")
    g.links.new(_out(ray, "Hit Position"), hit_z.inputs[0])
    # the height of the part straight below wherever this is evaluated: at a vertex, the middle
    # of an edge (Position on the edge domain) or the centre of a face (on the face domain)
    top = g.mix(-1e6, hit_z.outputs[2], _out(ray, "Is Hit"))
    # held up by the faces round it (solids.drape_support): a face by the highest of the part
    # under its corners, edge middles and centre, a vertex by the highest of its faces, worked
    # on the corner domain with Field Min & Max grouped by face, then by vertex
    vertex = g.node("GeometryNodeVertexOfCorner").outputs[0]
    face = _out(g.node("GeometryNodeFaceOfCorner"), "Face Index")
    next_edge = _out(g.node("GeometryNodeEdgesOfCorner"), "Next Edge Index")

    def at(domain, index):
        node = g.node("GeometryNodeFieldAtIndex", domain=domain, data_type="FLOAT")
        g.put(_in(node, "Value"), top)
        g.links.new(index, _in(node, "Index"))
        return _out(node, "Value")

    def group_max(value, group):
        node = g.node("GeometryNodeFieldMinAndMax", domain="CORNER", data_type="FLOAT")
        g.put(_in(node, "Value"), value)
        g.links.new(group, _in(node, "Group ID"))
        return _out(node, "Max")
    corner = g.math("MAXIMUM", at("POINT", vertex), at("EDGE", next_edge))
    by_face = g.math("MAXIMUM", group_max(corner, face), at("FACE", face))
    by_vertex = g.node("GeometryNodeFieldOnDomain", domain="CORNER", data_type="FLOAT")
    g.put(_in(by_vertex, "Value"), group_max(by_face, vertex))
    support = g.math("MAXIMUM", g.add(_out(by_vertex, "Value"), gap), floor)
    store = g.node("GeometryNodeStoreNamedAttribute", data_type="FLOAT", domain="POINT")
    g.links.new(solid, store.inputs[0])
    _in(store, "Name").default_value = "cn_support"
    g.put(_in(store, "Value"), support)
    held = g.node("GeometryNodeInputNamedAttribute", data_type="FLOAT")
    _in(held, "Name").default_value = "cn_support"
    held = _out(held, "Attribute")
    placed = g.geo("GeometryNodeSetPosition", store.outputs[0])
    g.links.new(g.xyz(here.outputs[0], here.outputs[1], held), placed.inputs["Position"])
    rounds = ex(named.get("rounds", "20"))
    zone_in, zone_out = g.node("GeometryNodeRepeatInput"), g.node("GeometryNodeRepeatOutput")
    zone_in.pair_with_output(zone_out)
    g.put(zone_in.inputs["Iterations"], max(0, min(1000, int(round(rounds)))) if isinstance(rounds, float)
          else g.to_int(g.math("MINIMUM", g.math("MAXIMUM", rounds, 0.0), 1000.0), "ROUND"))
    g.links.new(placed.outputs[0], zone_in.inputs["Geometry"])
    blur = g.node("GeometryNodeBlurAttribute", data_type="FLOAT")
    g.links.new(here.outputs[2], _in(blur, "Value"))
    blur.inputs["Iterations"].default_value = 1
    blur.inputs["Weight"].default_value = 1.0
    lifted = g.geo("GeometryNodeSetPosition", zone_in.outputs["Geometry"])
    g.links.new(g.xyz(here.outputs[0], here.outputs[1], g.math("MAXIMUM", _out(blur, "Value"), held)),
                lifted.inputs["Position"])
    g.links.new(lifted.outputs[0], zone_out.inputs["Geometry"])
    return _drop(g, zone_out.outputs["Geometry"], "cn_support")


def _part(g, ex, pname, ops, scope, res, distance, others=None):
    others = {} if others is None else others
    solid = None
    bevels = []
    cloud = None
    carried = any(w == "revolve" for w, _r, _l in ops)
    for word, rest, line_no in ops:
        if word == "profile":
            curved = language._curved(rest)
            kp = _build_profile(rest, scope, res, share=0.5 if carried and curved else 1.0)
            kp.finish_full()
            pn = ProfileNodes(g, ex, rest, kp, scope)
            cloud, n = pn.cloud()
            closed = kp.closed
            kernel_profile = kp
            continue
        if word in LOOK_WORDS:
            continue
        positional, named = split_args(rest, KEYWORDS.get(word, ()))
        if word == "revolve":
            if "segments" in named or res is None:
                segments = ex(named.get("segments", CLASSIC["segments"]))
                if isinstance(segments, float):
                    segments = max(3, int(round(segments)))
            else:
                segments = res.lookup(line_no, "segments")
                if segments is None:
                    segments = solids.revolve_segments(kernel_profile.finish()[0], 360.0, res.tolerance)
            angle_text = named.get("degrees", named.get("angle"))
            partial = angle_text is not None and abs(language.number(angle_text, scope, "degrees")) < 359.999
            solid = _outward(g, _revolve(g, cloud, n, closed, segments, named.get("axis", "z"), distance,
                                         degrees=ex(angle_text) if partial else None,
                                         cap=str(named.get("cap", "yes")).lower() not in ("0", "no", "false")),
                             open_too=True)
        elif word == "extrude":
            solid = _outward(g, _extrude(g, ex, cloud, n, closed, named, positional, scope, res, line_no,
                                         distance), open_too=True)
        elif word == "surface":
            solid = _surface(g, ex, positional, named, scope, res, line_no, distance)
        elif word == "displace":
            solid = _displace(g, ex, solid, positional, named, others, line_no)
        elif word == "relax":
            solid = _relax(g, ex, solid, positional, named)
        elif word == "drape":
            solid = _drape(g, ex, solid, named, others, line_no)
        elif word == "bevel":
            if not _has_mesh_bevel():
                raise NotInNodes(f"line {line_no}: a bevel on a part needs Blender 5.2 or newer (its Mesh "
                                 "Bevel node); keep this one as an add-on Code Shape, or bevel under `finish`")
            bevels.append(language._bevel_options(rest, scope, line_no))
        elif word in ("translate", "rotate", "scale"):
            vec = tuple(ex(v) if isinstance(v, str) else float(v) for v in
                        _vector_exprs(positional, named, (1.0, 1.0, 1.0) if word == "scale" else (0.0, 0.0, 0.0)))
            key = {"translate": "move", "rotate": "rotate", "scale": "scale"}[word]
            solid = _transform(g, solid, **{key: vec})
        elif word == "at":
            spots = [tuple(ex(v) for v in grp) for grp in _groups(rest)]
            solid = g.join([_transform(g, solid, move=s) for s in spots])
        elif word == "mirror":
            copies = [solid]
            for axis in "".join(rest.replace(",", " ").split()).lower():
                flip = tuple(-1.0 if a == axis else 1.0 for a in "xyz")
                copies = copies + [_transform(g, c, scale=flip) for c in copies]
            solid = g.join(copies)
        elif word == "array":
            count = ex(positional[0] if positional else named.get("count", 2))
            count = g.to_int(count, "ROUND") if not isinstance(count, float) else max(1, int(round(count)))
            pts = g.geo("GeometryNodePoints", Count=count)
            around = named.get("around")
            inst = g.node("GeometryNodeInstanceOnPoints")
            g.links.new(solid, inst.inputs["Instance"])
            if around is not None:
                turn = g.div(g.mul(g.index, math.tau), count)
                axis = str(around).lower()
                rot = (turn if axis == "x" else 0.0, turn if axis == "y" else 0.0, turn if axis == "z" else 0.0)
                g.put(inst.inputs["Rotation"], _euler(g, *rot))
            else:
                step = tuple(ex(named[k]) if named.get(k) is not None else 0.0 for k in "xyz")
                g.put(pts.inputs["Position"], g.xyz(*(g.mul(g.index, s) for s in step)))
            g.links.new(pts.outputs[0], inst.inputs["Points"])
            solid = g.geo("GeometryNodeRealizeInstances", inst.outputs[0]).outputs[0]
    if solid is None:
        raise ShapeError(f"part '{pname}' never becomes a solid")
    solid = _outward(g, solid)
    # what later parts measure `distance` to: the part as the kernel built it, before its
    # bevels (the add-on bevels in Blender, after the kernel)
    others[pname] = solid
    # like the add-on: a part's bevels come once it is whole, before anything is cut
    return _bevel(g, ex, solid, bevels) if bevels else solid


# ---------------------------------------------------------------------------------------
# layout: columns by depth, so the tree reads left to right

def _layout(tree):
    nodes = list(tree.nodes)
    depth = {n.name: 0 for n in nodes}
    incoming = {n.name: [] for n in nodes}
    for link in tree.links:
        incoming[link.to_node.name].append(link.from_node.name)
    for _ in range(len(nodes)):
        changed = False
        for n in nodes:
            d = max((depth[m] + 1 for m in incoming[n.name]), default=0)
            if d > depth[n.name]:
                depth[n.name] = d
                changed = True
        if not changed:
            break
    rows = {}
    for n in nodes:
        if n.bl_idname == "NodeGroupOutput":
            depth[n.name] = max(depth.values()) + 1
    for n in sorted(nodes, key=lambda n: depth[n.name]):
        d = depth[n.name]
        y = rows.get(d, 0)
        n.location = (d * 220.0, -y)
        rows[d] = y + 60 + 22 * (len([s for s in n.inputs if s.enabled]) + len([s for s in n.outputs if s.enabled]))


# ---------------------------------------------------------------------------------------
# objects

def convert(obj):
    """Turn an add-on Code Shape object into a node-tree object, in place: its sliders move
    to the modifier with their current values, the add-on stops rebuilding it (the code
    text stays), and its stored mesh is emptied, since the modifier makes it now."""
    s = obj.codenodes
    if s.text is None or s.kind != 'SHAPE':
        raise ShapeError(f"'{obj.name}' is not a Code Shape object")
    source = s.text.as_string()
    tree = compile_shape(source, obj.name, smooth=bool(s.smooth))
    attach(obj, tree, {p.name: p.value for p in s.params})
    s.enabled = False
    s.animate = False
    obj.data.clear_geometry()
    obj.update_tag()
    return tree


def make_object(source, name="Code Shape", values=None, collection=None):
    """A new object whose mesh comes from the shape's node tree: an empty mesh with a Nodes
    modifier, plus a Weighted Normal modifier for the add-on's weighted normals."""
    import bpy
    tree = compile_shape(source, name)
    mesh = bpy.data.meshes.new(name)
    obj = bpy.data.objects.new(name, mesh)
    (collection or bpy.context.scene.collection).objects.link(obj)
    attach(obj, tree, values)
    return obj


def attach(obj, tree, values=None):
    """Put the node tree on `obj` (replacing an earlier one) and set slider values."""
    mod = next((m for m in obj.modifiers if m.type == 'NODES' and m.node_group is not None
                and m.node_group.name.startswith(PREFIX)), None) or obj.modifiers.new("Code Shape", 'NODES')
    mod.node_group = tree
    set_values(obj, values or {})
    for b in [m for m in obj.modifiers if m.type == 'BEVEL' and m.name.startswith("Code Shape bevel")]:
        obj.modifiers.remove(b)
    for m in [m for m in obj.modifiers if m.type in ('WEIGHTED_NORMAL', 'DECIMATE')
              and m.name.startswith(("Code Shape normals", "Code Shape tidy"))]:
        obj.modifiers.remove(m)
    if tree.get("codenodes_tidy", False):
        tidy = obj.modifiers.new("Code Shape tidy", 'DECIMATE')
        tidy.decimate_type = 'DISSOLVE'
        tidy.angle_limit = math.radians(0.05)
        tidy.delimit = {'SEAM', 'SHARP', 'UV'}
        tidy.use_dissolve_boundaries = False
    # the add-on's order: tidy after the booleans, bevel, then weighted normals last
    for k, (width, segments, angle) in enumerate(ast.literal_eval(tree.get("codenodes_bevels", "[]"))):
        bev = obj.modifiers.new(f"Code Shape bevel {k + 1}", 'BEVEL')
        bev.width = float(width)
        bev.segments = int(segments)
        bev.limit_method = 'ANGLE'
        bev.angle_limit = math.radians(float(angle))
        bev.harden_normals = False
    if tree.get("codenodes_normals", "") == "weighted":
        wn = obj.modifiers.new("Code Shape normals", 'WEIGHTED_NORMAL')
        wn.mode = 'FACE_AREA'
        wn.weight = 50
        wn.keep_sharp = True
    return mod


def set_values(obj, values):
    """Set the node modifier's inputs by param name."""
    mod = next((m for m in obj.modifiers if m.type == 'NODES' and m.node_group is not None
                and m.node_group.name.startswith(PREFIX)), None)
    if mod is None:
        return
    from . import mod_inputs
    inputs = mod_inputs.of(mod)
    for item in mod.node_group.interface.items_tree:
        if getattr(item, "in_out", None) == "INPUT" and item.name in values:
            inputs[item.identifier] = float(values[item.name])
    obj.update_tag()


__all__ = ["compile_shape", "convert", "make_object", "attach", "set_values", "check", "NotInNodes"]
