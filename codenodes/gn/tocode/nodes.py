"""What each Geometry Nodes node becomes in code.

A handler takes a NodeCtx and answers {output socket: Val}. Function nodes (maths, noise,
random values) are written once as a pair of templates, JavaScript and GLSL, so the same
node works in build() and in the vertex shader. Geometry nodes call the runtime.

To add a node: write its handler here, add what it needs to runtime/codenodes_gn.js, and
add a tree using it to tests/test_nodes_to_code.py, which builds it both ways and compares
the result with Blender's vertex by vertex.
"""

from __future__ import annotations

import json
import math

from .compiler import (GLSL_TYPE, JS_TYPE, SIZE, SOCKET_TYPE, ZERO, GpuUnsupported, Op, Unsupported, Val,
                       NodeCtx, const, empty_geo, f32, js_literal)

HANDLERS = {}
GPU_STAGES = {}


def handles(*kinds):
    def register(fn):
        for kind in kinds:
            HANDLERS[kind] = fn
        return fn
    return register


def gpu_stage(*kinds):
    def register(fn):
        for kind in kinds:
            GPU_STAGES[kind] = fn
        return fn
    return register


def label(kind):
    """'GeometryNodeCurveToMesh' -> 'Curve To Mesh'."""
    if kind in _LABELS:
        return _LABELS[kind]
    for prefix in ("GeometryNode", "FunctionNode", "ShaderNode", "Node"):
        if kind.startswith(prefix):
            kind = kind[len(prefix):]
            break
    out = ""
    for i, ch in enumerate(kind):
        if ch.isupper() and i and not kind[i - 1].isupper():
            out += " "
        out += ch
    return out


# Nodes that only ever change the geometry they are given: with nothing coming in, nothing
# comes out, so a branch that starts from an object that isn't set can be folded away.
EMPTY_THROUGH = {
    "GeometryNodeResampleCurve", "GeometryNodeCurveToMesh", "GeometryNodeCurveToPoints",
    "GeometryNodeSubdivideCurve", "GeometryNodeFilletCurve", "GeometryNodeFillCurve",
    "GeometryNodeSetCurveNormal", "GeometryNodeSetCurveRadius", "GeometryNodeSetSplineCyclic",
    "GeometryNodeTrimCurve", "GeometryNodeReverseCurve", "GeometryNodeMeshToCurve",
    "GeometryNodeSubdivideMesh", "GeometryNodeSubdivisionSurface", "GeometryNodeTriangulate",
    "GeometryNodeMergeByDistance", "GeometryNodeExtrudeMesh", "GeometryNodeDualMesh",
    "GeometryNodeSplitEdges", "GeometryNodeScaleElements", "GeometryNodeDuplicateElements",
    "GeometryNodeMeshToPoints", "GeometryNodeConvexHull", "GeometryNodeBlurAttribute",
    "GeometryNodeSetSplineType", "GeometryNodeSetSplineResolution", "GeometryNodeCurveSetHandles",
    "GeometryNodeMeshBoolean",
}


def O(js, glsl=None, py=None):
    return Op(js, glsl, py)


# ---- implicit conversions between socket types -----------------------------------------------

_GRAY_JS = "fr(0.2126 * {0}[0] + 0.7152 * {0}[1] + 0.0722 * {0}[2])"
_GRAY_GL = "dot({0}.rgb, vec3(0.2126, 0.7152, 0.0722))"
_AVG_JS = "fr(({0}[0] + {0}[1] + {0}[2]) / 3)"
_AVG_GL = "(({0}.x + {0}.y + {0}.z) / 3.0)"
CONVERT = {
    ("float", "int"): O("M.toInt({0})", "int({0})", lambda a: int(a)),
    ("float", "bool"): O("({0} > 0)", "({0} > 0.0)", lambda a: a > 0),
    ("float", "vec"): O("V.splat({0})", "vec3({0})", lambda a: [a, a, a]),
    ("float", "color"): O("[{0}, {0}, {0}, 1]", "vec4(vec3({0}), 1.0)"),
    ("int", "float"): O("{0}", "float({0})", lambda a: float(a)),
    ("int", "bool"): O("({0} > 0)", "({0} > 0)", lambda a: a > 0),
    ("int", "vec"): O("V.splat({0})", "vec3(float({0}))", lambda a: [float(a)] * 3),
    ("int", "color"): O("[{0}, {0}, {0}, 1]", "vec4(vec3(float({0})), 1.0)"),
    ("bool", "float"): O("({0} ? 1 : 0)", "float({0})", lambda a: 1.0 if a else 0.0),
    ("bool", "int"): O("({0} ? 1 : 0)", "int({0})", lambda a: 1 if a else 0),
    ("bool", "vec"): O("V.splat({0} ? 1 : 0)", "vec3(float({0}))", lambda a: [1.0 if a else 0.0] * 3),
    ("bool", "color"): O("({0} ? [1, 1, 1, 1] : [0, 0, 0, 1])", "vec4(vec3(float({0})), 1.0)"),
    ("vec", "float"): O(_AVG_JS, _AVG_GL, lambda a: f32((a[0] + a[1] + a[2]) / 3)),
    ("vec", "int"): O(f"M.toInt({_AVG_JS})", f"int({_AVG_GL})"),
    ("vec", "bool"): O("({0}[0] !== 0 || {0}[1] !== 0 || {0}[2] !== 0)", "any(notEqual({0}, vec3(0.0)))"),
    ("vec", "color"): O("[{0}[0], {0}[1], {0}[2], 1]", "vec4({0}, 1.0)"),
    ("vec", "rot"): O("Q.fromEuler({0})"),
    ("color", "float"): O(_GRAY_JS, _GRAY_GL),
    ("color", "int"): O(f"M.toInt({_GRAY_JS})", f"int({_GRAY_GL})"),
    ("color", "bool"): O(f"({_GRAY_JS} > 0)", f"({_GRAY_GL} > 0.0)"),
    ("color", "vec"): O("[{0}[0], {0}[1], {0}[2]]", "{0}.rgb"),
    ("rot", "vec"): O("Q.toEuler({0})"),
}

# ---- maths -----------------------------------------------------------------------------------

_J = "fr(Math.{}({{0}}))"
MATH = {
    "ADD": (2, O("fr({0} + {1})", "({0} + {1})", lambda a, b: f32(a + b))),
    "SUBTRACT": (2, O("fr({0} - {1})", "({0} - {1})", lambda a, b: f32(a - b))),
    "MULTIPLY": (2, O("fr({0} * {1})", "({0} * {1})", lambda a, b: f32(a * b))),
    "DIVIDE": (2, O("M.div({0}, {1})", "cn_div({0}, {1})", lambda a, b: f32(a / b) if b else 0.0)),
    "MULTIPLY_ADD": (3, O("fr(fr({0} * {1}) + {2})", "({0} * {1} + {2})",
                          lambda a, b, c: f32(f32(a * b) + c))),
    "POWER": (2, O("M.pow({0}, {1})", "cn_pow({0}, {1})")),
    "LOGARITHM": (2, O("M.log({0}, {1})", "cn_log({0}, {1})")),
    "SQRT": (1, O("M.sqrt({0})", "sqrt(max({0}, 0.0))")),
    "INVERSE_SQRT": (1, O("M.invSqrt({0})", "cn_invsqrt({0})")),
    "ABSOLUTE": (1, O("Math.abs({0})", "abs({0})", lambda a: abs(a))),
    "EXPONENT": (1, O(_J.format("exp"), "exp({0})")),
    "MINIMUM": (2, O("Math.min({0}, {1})", "min({0}, {1})", lambda a, b: min(a, b))),
    "MAXIMUM": (2, O("Math.max({0}, {1})", "max({0}, {1})", lambda a, b: max(a, b))),
    "LESS_THAN": (2, O("({0} < {1} ? 1 : 0)", "float({0} < {1})", lambda a, b: 1.0 if a < b else 0.0)),
    "GREATER_THAN": (2, O("({0} > {1} ? 1 : 0)", "float({0} > {1})", lambda a, b: 1.0 if a > b else 0.0)),
    "SIGN": (1, O("M.sign({0})", "sign({0})")),
    "COMPARE": (3, O("M.compare({0}, {1}, {2})", "cn_compare({0}, {1}, {2})")),
    "SMOOTH_MIN": (3, O("M.smin({0}, {1}, {2})", "cn_smin({0}, {1}, {2})")),
    "SMOOTH_MAX": (3, O("M.smax({0}, {1}, {2})", "(-cn_smin(-({0}), -({1}), {2}))")),
    "ROUND": (1, O("M.round({0})", "floor({0} + 0.5)")),
    "FLOOR": (1, O("Math.floor({0})", "floor({0})", lambda a: float(math.floor(a)))),
    "CEIL": (1, O("Math.ceil({0})", "ceil({0})", lambda a: float(math.ceil(a)))),
    "TRUNC": (1, O("M.trunc({0})", "trunc({0})")),
    "FRACT": (1, O("M.fract({0})", "fract({0})")),
    "MODULO": (2, O("M.mod({0}, {1})", "cn_fmod({0}, {1})")),
    "FLOORED_MODULO": (2, O("M.floorMod({0}, {1})", "cn_floormod({0}, {1})")),
    "WRAP": (3, O("M.wrap({0}, {1}, {2})", "cn_wrap({0}, {1}, {2})")),
    "SNAP": (2, O("M.snap({0}, {1})", "(floor(cn_div({0}, {1})) * {1})")),
    "PINGPONG": (2, O("M.pingpong({0}, {1})", "cn_pingpong({0}, {1})")),
    "SINE": (1, O(_J.format("sin"), "sin({0})")),
    "COSINE": (1, O(_J.format("cos"), "cos({0})")),
    "TANGENT": (1, O(_J.format("tan"), "tan({0})")),
    "ARCSINE": (1, O("M.asin({0})", "asin(clamp({0}, -1.0, 1.0))")),
    "ARCCOSINE": (1, O("M.acos({0})", "acos(clamp({0}, -1.0, 1.0))")),
    "ARCTANGENT": (1, O(_J.format("atan"), "atan({0})")),
    "ARCTAN2": (2, O("fr(Math.atan2({0}, {1}))", "atan({0}, {1})")),
    "SINH": (1, O(_J.format("sinh"), "sinh({0})")),
    "COSH": (1, O(_J.format("cosh"), "cosh({0})")),
    "TANH": (1, O(_J.format("tanh"), "tanh({0})")),
    "RADIANS": (1, O("fr({0} * 0.017453292519943295)", "radians({0})")),
    "DEGREES": (1, O("fr({0} * 57.29577951308232)", "degrees({0})")),
}
CLAMP01 = O("M.clamp01({0})", "clamp({0}, 0.0, 1.0)", lambda a: min(max(a, 0.0), 1.0))


@handles("ShaderNodeMath")
def math_node(c):
    op = c.prop("operation")
    if op not in MATH:
        c.refuse(f"the Math operation {op} isn't supported yet")
    count, tpl = MATH[op]
    args = [c.inp(key, "float") for key in ("Value", "Value_001", "Value_002")[:count]]
    out = c.apply("float", tpl, *args)
    if c.prop("use_clamp"):
        out = c.apply("float", CLAMP01, out)
    return {"Value": out}


def _each(fn_js, fn_gl):
    return O(f"V.map({{0}}, {fn_js})", fn_gl)


VECTOR_MATH = {
    # name: (inputs, output socket, template)
    "ADD": ("vv", "Vector", O("V.add({0}, {1})", "({0} + {1})")),
    "SUBTRACT": ("vv", "Vector", O("V.sub({0}, {1})", "({0} - {1})")),
    "MULTIPLY": ("vv", "Vector", O("V.mul({0}, {1})", "({0} * {1})")),
    "DIVIDE": ("vv", "Vector", O("V.div({0}, {1})", "cn_div3({0}, {1})")),
    "MULTIPLY_ADD": ("vvv", "Vector", O("V.madd({0}, {1}, {2})", "({0} * {1} + {2})")),
    "CROSS_PRODUCT": ("vv", "Vector", O("V.cross({0}, {1})", "cross({0}, {1})")),
    "PROJECT": ("vv", "Vector", O("V.project({0}, {1})", "cn_project({0}, {1})")),
    "REFLECT": ("vv", "Vector", O("V.reflect({0}, {1})", "reflect({0}, cn_normalize({1}))")),
    "REFRACT": ("vvs", "Vector", O("V.refract({0}, {1}, {2})", "refract({0}, cn_normalize({1}), {2})")),
    "FACEFORWARD": ("vvv", "Vector", O("V.faceforward({0}, {1}, {2})", "(dot({2}, {1}) < 0.0 ? {0} : -({0}))")),
    "DOT_PRODUCT": ("vv", "Value", O("V.dot({0}, {1})", "dot({0}, {1})")),
    "DISTANCE": ("vv", "Value", O("V.distance({0}, {1})", "distance({0}, {1})")),
    "LENGTH": ("v", "Value", O("V.length({0})", "length({0})")),
    "SCALE": ("vs", "Vector", O("V.scale({0}, {1})", "({0} * {1})")),
    "NORMALIZE": ("v", "Vector", O("V.normalize({0})", "cn_normalize({0})")),
    "ABSOLUTE": ("v", "Vector", O("V.abs({0})", "abs({0})")),
    "MINIMUM": ("vv", "Vector", O("V.min({0}, {1})", "min({0}, {1})")),
    "MAXIMUM": ("vv", "Vector", O("V.max({0}, {1})", "max({0}, {1})")),
    "FLOOR": ("v", "Vector", _each("Math.floor", "floor({0})")),
    "CEIL": ("v", "Vector", _each("Math.ceil", "ceil({0})")),
    "FRACTION": ("v", "Vector", _each("M.fract", "fract({0})")),
    "ROUND": ("v", "Vector", _each("M.round", "floor({0} + 0.5)")),
    "SIGN": ("v", "Vector", _each("M.sign", "sign({0})")),
    "SINE": ("v", "Vector", _each("(x) => fr(Math.sin(x))", "sin({0})")),
    "COSINE": ("v", "Vector", _each("(x) => fr(Math.cos(x))", "cos({0})")),
    "TANGENT": ("v", "Vector", _each("(x) => fr(Math.tan(x))", "tan({0})")),
    "MODULO": ("vv", "Vector", O("V.map2({0}, {1}, M.mod)", "cn_fmod3({0}, {1})")),
    "SNAP": ("vv", "Vector", O("V.map2({0}, {1}, M.snap)", "(floor(cn_div3({0}, {1})) * {1})")),
    "POWER": ("vv", "Vector", O("V.map2({0}, {1}, M.pow)", "cn_pow3({0}, {1})")),
    "WRAP": ("vvv", "Vector", O("V.map3({0}, {1}, {2}, M.wrap)", "cn_wrap3({0}, {1}, {2})")),
}


@handles("ShaderNodeVectorMath")
def vector_math(c):
    op = c.prop("operation")
    if op not in VECTOR_MATH:
        c.refuse(f"the Vector Math operation {op} isn't supported yet")
    shape, out, tpl = VECTOR_MATH[op]
    keys = ("Vector", "Vector_001", "Vector_002")
    args = []
    for i, kind in enumerate(shape):
        args.append(c.inp("Scale", "float") if kind == "s" else c.inp(keys[i], "vec"))
    return {out: c.apply("float" if out == "Value" else "vec", tpl, *args)}


@handles("ShaderNodeCombineXYZ")
def combine_xyz(c):
    return {"Vector": c.apply("vec", O("[{0}, {1}, {2}]", "vec3({0}, {1}, {2})", lambda x, y, z: [x, y, z]),
                              c.inp("X", "float"), c.inp("Y", "float"), c.inp("Z", "float"))}


@handles("ShaderNodeSeparateXYZ")
def separate_xyz(c):
    v = c.inp("Vector", "vec")
    return {axis: c.apply("float", O(f"{{0}}[{i}]", f"{{0}}.{axis.lower()}", lambda a, i=i: a[i]), v)
            for i, axis in enumerate("XYZ")}


_CMP = {"LESS_THAN": "<", "LESS_EQUAL": "<=", "GREATER_THAN": ">", "GREATER_EQUAL": ">="}
_PY_CMP = {"LESS_THAN": lambda a, b: a < b, "LESS_EQUAL": lambda a, b: a <= b,
           "GREATER_THAN": lambda a, b: a > b, "GREATER_EQUAL": lambda a, b: a >= b}


@handles("FunctionNodeCompare")
def compare(c):
    kind, op = c.prop("data_type"), c.prop("operation")
    if kind in ("FLOAT", "INT"):
        type = "float" if kind == "FLOAT" else "int"
        a, b = c.inp("A", type), c.inp("B", type)
        if op in _CMP:
            tpl = O(f"({{0}} {_CMP[op]} {{1}})", f"({{0}} {_CMP[op]} {{1}})", _PY_CMP[op])
            return {"Result": c.apply("bool", tpl, a, b)}
        if kind == "INT":
            sign = "===" if op == "EQUAL" else "!=="
            gl = "==" if op == "EQUAL" else "!="
            py = (lambda a, b: a == b) if op == "EQUAL" else (lambda a, b: a != b)
            return {"Result": c.apply("bool", O(f"({{0}} {sign} {{1}})", f"({{0}} {gl} {{1}})", py), a, b)}
        eps = c.inp("Epsilon", "float")
        sign = "<=" if op == "EQUAL" else ">"
        py = (lambda a, b, e: abs(a - b) <= e) if op == "EQUAL" else (lambda a, b, e: abs(a - b) > e)
        return {"Result": c.apply("bool", O(f"(Math.abs({{0}} - {{1}}) {sign} {{2}})",
                                            f"(abs({{0}} - {{1}}) {sign} {{2}})", py), a, b, eps)}
    if kind == "VECTOR":
        mode = c.prop("mode")
        a, b = c.inp("A", "vec"), c.inp("B", "vec")
        if mode in ("LENGTH", "AVERAGE"):
            red = (O("V.length({0})", "length({0})") if mode == "LENGTH"
                   else CONVERT[("vec", "float")])
            a, b = c.apply("float", red, a), c.apply("float", red, b)
            if op in _CMP:
                return {"Result": c.apply("bool", O(f"({{0}} {_CMP[op]} {{1}})", f"({{0}} {_CMP[op]} {{1}})"), a, b)}
            sign = "<=" if op == "EQUAL" else ">"
            return {"Result": c.apply("bool", O(f"(Math.abs({{0}} - {{1}}) {sign} {{2}})",
                                                f"(abs({{0}} - {{1}}) {sign} {{2}})"),
                                      a, b, c.inp("Epsilon", "float"))}
        if mode == "ELEMENT":
            if op in _CMP:
                s = _CMP[op]
                gl = {"<": "lessThan", "<=": "lessThanEqual", ">": "greaterThan", ">=": "greaterThanEqual"}[s]
                return {"Result": c.apply("bool", O(
                    f"({{0}}[0] {s} {{1}}[0] && {{0}}[1] {s} {{1}}[1] && {{0}}[2] {s} {{1}}[2])",
                    f"all({gl}({{0}}, {{1}}))"), a, b)}
            eps = c.inp("Epsilon", "float")
            if op == "EQUAL":
                return {"Result": c.apply("bool", O("V.eq({0}, {1}, {2})",
                                                    "all(lessThanEqual(abs({0} - {1}), vec3({2})))"), a, b, eps)}
            return {"Result": c.apply("bool", O("!V.eq({0}, {1}, {2})",
                                                "any(greaterThan(abs({0} - {1}), vec3({2})))"), a, b, eps)}
        c.refuse(f"comparing vectors by {mode} isn't supported yet")
    c.refuse(f"comparing {kind} values isn't supported yet")


BOOLEAN = {
    "AND": (2, O("({0} && {1})", "({0} && {1})", lambda a, b: a and b)),
    "OR": (2, O("({0} || {1})", "({0} || {1})", lambda a, b: a or b)),
    "NOT": (1, O("!{0}", "!{0}", lambda a: not a)),
    "NAND": (2, O("!({0} && {1})", "!({0} && {1})", lambda a, b: not (a and b))),
    "NOR": (2, O("!({0} || {1})", "!({0} || {1})", lambda a, b: not (a or b))),
    "XNOR": (2, O("({0} === {1})", "({0} == {1})", lambda a, b: a == b)),
    "XOR": (2, O("({0} !== {1})", "({0} != {1})", lambda a, b: a != b)),
    "IMPLY": (2, O("(!{0} || {1})", "(!{0} || {1})", lambda a, b: (not a) or b)),
    "NIMPLY": (2, O("({0} && !{1})", "({0} && !{1})", lambda a, b: a and not b)),
}


@handles("FunctionNodeBooleanMath")
def boolean_math(c):
    count, tpl = BOOLEAN[c.prop("operation")]
    args = [c.inp(key, "bool") for key in ("Boolean", "Boolean_001")[:count]]
    return {"Boolean": c.apply("bool", tpl, *args)}


_SWITCH_TYPES = {"FLOAT": "float", "INT": "int", "BOOLEAN": "bool", "VECTOR": "vec", "RGBA": "color",
                 "ROTATION": "rot", "GEOMETRY": "geo", "STRING": "str", "MATERIAL": "mat",
                 "OBJECT": "obj", "COLLECTION": "coll"}
PICK = O("({0} ? {2} : {1})", "({0} ? {2} : {1})")


def _choose(c, cond, false_key, true_key, type):
    """Switch between two inputs. A condition known now picks its branch without ever
    looking at the other one, so unsupported nodes on a dead branch do no harm."""
    if cond.is_const:
        return c.inp(true_key if cond.const else false_key, type)
    a, b = c.inp(false_key, type), c.inp(true_key, type)
    if type == "geo":
        if cond.kind == "field":
            c.refuse("a geometry can't be switched per element")
        return Val("geo", "geo", deps=cond.deps | a.deps | b.deps, empty=a.empty and b.empty,
                   emit=lambda top: top.decl("geo", f"({top.use(cond)} ? {top.use(b)} : {top.use(a)})"))
    if type in ("mat", "obj", "coll", "str"):
        c.refuse(f"a {type} that is switched by a slider isn't supported yet")
    return c.apply(type, PICK, cond, a, b)


@handles("GeometryNodeSwitch")
def switch(c):
    type = _SWITCH_TYPES.get(c.prop("input_type"))
    if type is None:
        c.refuse(f"switching {c.prop('input_type')} isn't supported yet")
    return {"Output": _choose(c, c.inp("Switch", "bool"), "False", "True", type)}


@handles("GeometryNodeIndexSwitch")
def index_switch(c):
    type = _SWITCH_TYPES.get(c.prop("data_type"))
    keys = [s["id"] for s in c.node["inputs"] if s["id"] != "Index"]
    index = c.inp("Index", "int")
    if index.is_const:
        i = index.const
        if not 0 <= i < len(keys):
            return {"Output": empty_geo() if type == "geo" else const(type, ZERO.get(type))}
        return {"Output": c.inp(keys[i], type)}
    vals = [c.inp(k, type) for k in keys]
    if type == "geo":
        if index.kind == "field":
            c.refuse("a geometry can't be switched per element")
        return {"Output": Val("geo", "geo", deps=index.deps.union(*[v.deps for v in vals]),
                              emit=lambda top: top.decl(
                                  "geo", f"([{', '.join(top.use(v) for v in vals)}][{top.use(index)}] || gn.EMPTY)"))}
    out = const(type, ZERO[type])
    for i in reversed(range(len(vals))):
        hit = c.apply("bool", O(f"({{0}} === {i})", f"({{0}} == {i})"), index)
        out = c.apply(type, PICK, hit, out, vals[i])
    return {"Output": out}


@handles("ShaderNodeMapRange")
def map_range(c):
    kind, interp, clamp = c.prop("data_type"), c.prop("interpolation_type"), c.prop("clamp")
    if kind != "FLOAT":
        c.refuse("Map Range on vectors isn't supported yet")
    args = [c.inp(k, "float") for k in ("Value", "From Min", "From Max", "To Min", "To Max")]
    fn = {"LINEAR": "mapLinear", "STEPPED": "mapStepped", "SMOOTHSTEP": "mapSmooth",
          "SMOOTHERSTEP": "mapSmoother"}[interp]
    if interp == "STEPPED":
        args.append(c.inp("Steps", "float"))
    n = len(args)
    holes = ", ".join(f"{{{i}}}" for i in range(n))
    out = c.apply("float", O(f"M.{fn}({holes})", f"cn_{fn}({holes})"), *args)
    if clamp and interp in ("LINEAR", "STEPPED"):
        out = c.apply("float", O("M.clampRange({0}, {1}, {2})", "cn_clampRange({0}, {1}, {2})"),
                      out, args[3], args[4])
    return {"Result": out}


@handles("ShaderNodeClamp")
def clamp(c):
    v, lo, hi = c.inp("Value", "float"), c.inp("Min", "float"), c.inp("Max", "float")
    if c.prop("clamp_type") == "RANGE":
        return {"Result": c.apply("float", O("M.clampRange({0}, {1}, {2})", "cn_clampRange({0}, {1}, {2})"), v, lo, hi)}
    return {"Result": c.apply("float", O("Math.min(Math.max({0}, {1}), {2})", "min(max({0}, {1}), {2})"), v, lo, hi)}


@handles("ShaderNodeMix")
def mix(c):
    kind = c.prop("data_type")
    if kind == "FLOAT":
        t, a, b = c.inp("Factor_Float", "float"), c.inp("A_Float", "float"), c.inp("B_Float", "float")
        if c.prop("clamp_factor"):
            t = c.apply("float", CLAMP01, t)
        return {"Result_Float": c.apply("float", O("M.mix({0}, {1}, {2})", "mix({0}, {1}, {2})"), a, b, t)}
    if kind == "VECTOR":
        a, b = c.inp("A_Vector", "vec"), c.inp("B_Vector", "vec")
        if c.prop("factor_mode") == "NON_UNIFORM":
            t = c.inp("Factor_Vector", "vec")
            if c.prop("clamp_factor"):
                t = c.apply("vec", O("V.map({0}, M.clamp01)", "clamp({0}, 0.0, 1.0)"), t)
            return {"Result_Vector": c.apply("vec", O("V.map3({0}, {1}, {2}, M.mix)", "mix({0}, {1}, {2})"), a, b, t)}
        t = c.inp("Factor_Float", "float")
        if c.prop("clamp_factor"):
            t = c.apply("float", CLAMP01, t)
        return {"Result_Vector": c.apply("vec", O("V.mix({0}, {1}, {2})", "mix({0}, {1}, {2})"), a, b, t)}
    c.refuse(f"Mix on {kind} values isn't supported yet")


# ---- values read from the element ------------------------------------------------------------

def position(c):
    def js(loop):
        col = loop.once("position", "c.position()")
        return loop.decl("vec", f"[{col}[3 * i], {col}[3 * i + 1], {col}[3 * i + 2]]")
    return c.comp.leaf("vec", js, lambda scope: "P")


def index(c):
    return c.comp.leaf("int", lambda loop: "i", lambda scope: "cnIndex")


def element_id(c):
    def js(loop):
        return f"{loop.once('id', 'c.id()')}[i]"
    return c.comp.leaf("int", js, lambda scope: "cnIndex")


@handles("GeometryNodeInputPosition")
def input_position(c):
    return {"Position": position(c)}


@handles("GeometryNodeInputIndex")
def input_index(c):
    return {"Index": index(c)}


@handles("GeometryNodeInputID")
def input_id(c):
    return {"ID": element_id(c)}


@handles("GeometryNodeInputNormal")
def input_normal(c):
    def js(loop):
        col = loop.once("normal", "c.normal()")
        return loop.decl("vec", f"[{col}[3 * i], {col}[3 * i + 1], {col}[3 * i + 2]]")
    normal = c.comp.leaf("vec", js)
    return {"Normal": normal, "True Normal": normal}


_ATTR_TYPES = {"FLOAT": "float", "INT": "int", "BOOLEAN": "bool", "FLOAT_VECTOR": "vec",
               "FLOAT_COLOR": "color", "QUATERNION": "rot"}


@handles("GeometryNodeInputNamedAttribute")
def named_attribute(c):
    type = _ATTR_TYPES.get(c.prop("data_type"))
    name = c.inp("Name", "str")
    if type is None or not name.is_const:
        c.refuse("this kind of named attribute isn't supported yet")
    key = name.const
    exists = c.comp.leaf("bool", lambda loop: loop.once(("has", key), f"c.has({json.dumps(key)})"))
    return {"Attribute": c.comp.attribute(key, type), "Exists": exists}


@handles("ShaderNodeValue")
def value_node(c):
    return {"Value": const("float", float(c.node["outputs"][0].get("value") or 0.0))}


@handles("FunctionNodeInputVector")
def input_vector(c):
    return {"Vector": const("vec", [float(x) for x in c.prop("vector")])}


@handles("FunctionNodeInputInt")
def input_int(c):
    return {"Integer": const("int", int(c.prop("integer")))}


@handles("FunctionNodeInputBool")
def input_bool(c):
    return {"Boolean": const("bool", bool(c.prop("boolean")))}


# ---- noise and random numbers ---------------------------------------------------------------

@handles("ShaderNodeTexNoise")
def noise_texture(c):
    dim = int(c.prop("noise_dimensions")[0])
    kind, normalize = c.prop("noise_type"), bool(c.prop("normalize"))
    vector = (c.inp("Vector", "vec") if c.linked("Vector") else position(c)) if dim != 1 else const("vec", [0.0, 0.0, 0.0])
    w = c.inp("W", "float") if dim in (1, 4) else const("float", 0.0)
    zero = const("float", 0.0)
    args = [vector, w, c.inp("Scale", "float"), c.inp("Detail", "float"), c.inp("Roughness", "float"),
            c.inp("Lacunarity", "float"),
            c.inp("Offset", "float") if c.has("Offset") else zero,
            c.inp("Gain", "float") if c.has("Gain") else zero,
            c.inp("Distortion", "float")]
    norm = "true" if normalize else "false"
    point_js = f"gn.noisePoint({dim}, {{0}}, {{1}}, {{2}})"
    point_gl = {1: "({1} * {2})", 2: "({0}.xy * {2})", 3: "({0} * {2})", 4: "vec4({0} * {2}, {1} * {2})"}[dim]
    rest = "{3}, {4}, {5}, {6}, {7}, {8}"
    gl = f"cn_noise_fbm({point_gl}, {{3}}, {{4}}, {{5}}, {{8}}, {norm})" if kind == "FBM" else None

    def with_noise(tpl, type):
        val = c.apply(type, tpl, *args)
        inner = val.emit

        def emit(scope):
            if scope.lang == "glsl":
                scope.needs.add("noise")
            return inner(scope)
        val.emit = emit
        return val
    fac = with_noise(O(f"gn.noise({dim}, {json.dumps(kind)}, {norm}, {point_js}, {rest})", gl), "float")
    color = with_noise(O(f"gn.noiseColor({dim}, {json.dumps(kind)}, {norm}, {point_js}, {rest})"), "color")
    return {"Fac": fac, "Color": color}


@handles("ShaderNodeTexWhiteNoise")
def white_noise(c):
    dim = int(c.prop("noise_dimensions")[0])
    vector = (c.inp("Vector", "vec") if c.linked("Vector") else position(c)) if dim != 1 else const("vec", [0.0, 0.0, 0.0])
    w = c.inp("W", "float") if dim in (1, 4) else const("float", 0.0)
    return {"Value": c.apply("float", O(f"gn.whiteNoise({dim}, gn.noisePoint({dim}, {{0}}, {{1}}, 1))"), vector, w)}


@handles("FunctionNodeRandomValue")
def random_value(c):
    kind = c.prop("data_type")
    ident = c.inp("ID", "int") if c.linked("ID") else element_id(c)
    seed = c.inp("Seed", "int")
    if kind == "FLOAT":
        return {"Value": c.apply("float", O("R.float({0}, {1}, {2}, {3})", "cn_rand_float({0}, {1}, {2}, {3})"),
                                 c.inp("Min", "float"), c.inp("Max", "float"), ident, seed)}
    if kind == "FLOAT_VECTOR":
        return {"Value": c.apply("vec", O("R.vector({0}, {1}, {2}, {3})", "cn_rand_vec({0}, {1}, {2}, {3})"),
                                 c.inp("Min", "vec"), c.inp("Max", "vec"), ident, seed)}
    if kind == "INT":
        return {"Value": c.apply("int", O("R.int({0}, {1}, {2}, {3})", "cn_rand_int({0}, {1}, {2}, {3})"),
                                 c.inp("Min", "int"), c.inp("Max", "int"), ident, seed)}
    if kind == "BOOLEAN":
        return {"Value": c.apply("bool", O("R.bool({0}, {1}, {2})", "cn_rand_bool({0}, {1}, {2})"),
                                 c.inp("Probability", "float"), ident, seed)}
    c.refuse(f"random {kind} values aren't supported yet")


# ---- rotations -------------------------------------------------------------------------------

@handles("FunctionNodeEulerToRotation")
def euler_to_rotation(c):
    return {"Rotation": c.apply("rot", O("Q.fromEuler({0})"), c.inp("Euler", "vec"))}


@handles("FunctionNodeRotationToEuler")
def rotation_to_euler(c):
    return {"Euler": c.apply("vec", O("Q.toEuler({0})"), c.inp("Rotation", "rot"))}


@handles("FunctionNodeRotateRotation")
def rotate_rotation(c):
    a, b = c.inp("Rotation", "rot"), c.inp("Rotate By", "rot")
    tpl = O("Q.mul({1}, {0})") if c.prop("rotation_space") == "GLOBAL" else O("Q.mul({0}, {1})")
    return {"Rotation": c.apply("rot", tpl, a, b)}


@handles("FunctionNodeRotateVector")
def rotate_vector(c):
    return {"Vector": c.apply("vec", O("Q.rotate({1}, {0})"), c.inp("Vector", "vec"), c.inp("Rotation", "rot"))}


@handles("FunctionNodeInvertRotation")
def invert_rotation(c):
    return {"Rotation": c.apply("rot", O("Q.invert({0})"), c.inp("Rotation", "rot"))}


@handles("FunctionNodeAxisAngleToRotation")
def axis_angle_to_rotation(c):
    return {"Rotation": c.apply("rot", O("Q.fromAxisAngle({0}, {1})"), c.inp("Axis", "vec"), c.inp("Angle", "float"))}


@handles("FunctionNodeAlignRotationToVector")
def align_rotation(c):
    axis = "XYZ".index(c.prop("axis"))
    pivot = {"AUTO": -1, "X": 0, "Y": 1, "Z": 2}[c.prop("pivot_axis")]
    return {"Rotation": c.apply("rot", O(f"Q.align({{0}}, {{1}}, {{2}}, {axis}, {pivot})"),
                                c.inp("Rotation", "rot"), c.inp("Factor", "float"), c.inp("Vector", "vec"))}


# ---- geometry: primitives --------------------------------------------------------------------

def _stmt(c, build, *vals, empty=False):
    """One runtime call making a geometry. build(top) gives the JavaScript."""
    deps = frozenset().union(*[v.deps for v in vals]) if vals else frozenset()
    return Val("geo", "geo", deps=deps, empty=empty, emit=lambda top: top.decl("geo", build(top)))


def _field_deps(entries):
    return [v for v, _ in entries.values()]


@handles("GeometryNodeMeshGrid")
def mesh_grid(c):
    args = [c.inp("Size X", "float"), c.inp("Size Y", "float"), c.inp("Vertices X", "int"), c.inp("Vertices Y", "int")]
    key = c.key("UV Map")
    geo = _stmt(c, lambda top: f"gn.meshGrid({', '.join(top.use(a) for a in args)}, {json.dumps(key)})", *args)
    return {"Mesh": geo, "UV Map": c.comp.attribute(key, "vec")}


# ---- geometry: changing what is there --------------------------------------------------------

def _selection(c, entries):
    """Add the node's Selection to its fields, unless it is left at 'everything'."""
    if c.has("Selection") and c.linked("Selection"):
        entries["selection"] = (c.inp("Selection", "bool"), "bool")
    return entries


@handles("GeometryNodeSetPosition")
def set_position(c):
    geo = c.geo()
    if geo.empty:
        return {"Geometry": geo}
    entries = _selection(c, {})
    if c.linked("Position"):
        entries["position"] = (c.inp("Position", "vec"), "vec")
    offset = c.inp("Offset", "vec")
    if not (offset.is_const and not any(offset.const)):
        entries["offset"] = (offset, "vec")
    if "position" not in entries and "offset" not in entries:
        return {"Geometry": geo}
    return {"Geometry": _stmt(c, lambda top: f"gn.setPosition({top.use(geo)}, {c.comp.fields(top, entries)})",
                              geo, *_field_deps(entries))}


@gpu_stage("GeometryNodeSetPosition")
def set_position_gpu(c, scope):
    sel = c.inp("Selection", "bool") if c.linked("Selection") else None
    pos = scope.use(c.inp("Position", "vec")) if c.linked("Position") else "P"
    offset = c.inp("Offset", "vec")
    off = None if offset.is_const and not any(offset.const) else scope.use(offset)
    target = f"({pos} + {off})" if off else pos
    if sel is not None:
        target = f"({scope.use(sel)} ? {target} : P)"
    scope.lines.append(f"P = {target};")
    scope.moved()


@handles("GeometryNodeSetMaterial")
def set_material(c):
    geo = c.geo()
    name = c.comp.material(c.inp("Material", "mat"))
    if geo.empty:
        return {"Geometry": geo}
    entries = _selection(c, {})
    fields = (lambda top: ", " + c.comp.fields(top, entries)) if entries else (lambda top: "")
    return {"Geometry": _stmt(c, lambda top: f"gn.setMaterial({top.use(geo)}, {json.dumps(name)}{fields(top)})",
                              geo, *_field_deps(entries))}


@gpu_stage("GeometryNodeSetMaterial", "GeometryNodeSetShadeSmooth")
def looks_only_gpu(c, scope):
    """Materials and smooth shading don't move vertices: the shader has nothing to do."""
    if c.type == "GeometryNodeSetMaterial":
        c.comp.material(c.inp("Material", "mat"))
        scope.skipped.append("materials")
    else:
        scope.skipped.append("smooth shading")


@handles("GeometryNodeSetShadeSmooth")
def set_shade_smooth(c):
    key = "Geometry" if c.has("Geometry") else "Mesh"
    geo = c.geo(key)
    if geo.empty:
        return {key: geo, "Geometry": geo, "Mesh": geo}
    entries = _selection(c, {"smooth": (c.inp("Shade Smooth", "bool"), "bool")})
    domain = c.prop("domain", "FACE")
    out = _stmt(c, lambda top: f"gn.setShadeSmooth({top.use(geo)}, {json.dumps(domain)}, {c.comp.fields(top, entries)})",
                geo, *_field_deps(entries))
    return {"Geometry": out, "Mesh": out}


def _capture_items(c):
    """(input socket, output socket, key, type) for each value a Capture Attribute keeps."""
    fixed = {"Geometry", "Selection"}
    ins = [s for s in c.node["inputs"] if s["id"] not in fixed]
    outs = [s for s in c.node["outputs"] if s["id"] not in fixed]
    out = []
    for i, item in enumerate(c.items.get("capture_items", [])):
        type = _ATTR_TYPES.get(item["data_type"])
        if type is None:
            c.refuse(f"capturing {item['data_type']} values isn't supported yet")
        if i < len(ins) and i < len(outs):
            out.append((ins[i], outs[i], c.key(outs[i]["id"]), type))
    return out


@handles("GeometryNodeCaptureAttribute")
def capture_attribute(c):
    geo = c.geo()
    items = _capture_items(c)
    outs = {out["id"]: c.comp.attribute(key, type) for _, out, key, type in items}
    if geo.empty:
        outs["Geometry"] = geo
        return outs
    entries = {f"v{i}": (c.inp(inp["id"]), type) for i, (inp, _, _, type) in enumerate(items)}
    spec = json.dumps([{"key": f"v{i}", "name": key, "type": JS_TYPE[type]}
                       for i, (_, _, key, type) in enumerate(items)])
    domain = c.prop("domain", "POINT")
    outs["Geometry"] = _stmt(
        c, lambda top: f"gn.storeAttributes({top.use(geo)}, {json.dumps(domain)}, {spec}, {c.comp.fields(top, entries)})",
        geo, *_field_deps(entries))
    return outs


@gpu_stage("GeometryNodeCaptureAttribute")
def capture_attribute_gpu(c, scope):
    if c.prop("domain", "POINT") != "POINT":
        raise GpuUnsupported("values captured on faces or corners")
    for inp, out, key, type in _capture_items(c):
        val = c.comp.conv(c.inp(inp["id"]), type)
        name = scope.names.new("cap")
        scope.lines.append(f"{GLSL_TYPE[type]} {name} = {scope.use(val)};")
        scope.captures[key] = name


@handles("GeometryNodeStoreNamedAttribute")
def store_named_attribute(c):
    geo = c.geo()
    type = _ATTR_TYPES.get(c.prop("data_type"))
    name = c.inp("Name", "str")
    if type is None or not name.is_const:
        c.refuse("this kind of named attribute isn't supported yet")
    if geo.empty or not name.const:
        return {"Geometry": geo}
    entries = _selection(c, {"v": (c.inp("Value"), type)})
    spec = json.dumps([{"key": "v", "name": name.const, "type": JS_TYPE[type]}])
    domain = c.prop("domain", "POINT")
    return {"Geometry": _stmt(
        c, lambda top: f"gn.storeAttributes({top.use(geo)}, {json.dumps(domain)}, {spec}, {c.comp.fields(top, entries)})",
        geo, *_field_deps(entries))}


# ---- geometry: reading ------------------------------------------------------------------------

_SIZE_OUTPUTS = {"Point Count": "points", "Edge Count": "edges", "Face Count": "faces",
                 "Face Corner Count": "corners", "Spline Count": "splines", "Instance Count": "instances"}


@handles("GeometryNodeAttributeDomainSize")
def domain_size(c):
    geo = c.geo()
    if geo.empty:
        return {name: const("int", 0) for name in _SIZE_OUTPUTS}
    component = c.prop("component", "MESH")
    if component == "CURVE":
        c.refuse("counting the points of a curve isn't supported yet")
    sizes = Val("sizes", "single", deps=geo.deps,
                emit=lambda top: top.decl("sizes", f"gn.domainSize({top.use(geo)}, {json.dumps(component)})"))
    return {name: c.apply("int", O(f"({{0}}.{field} || 0)"), sizes) for name, field in _SIZE_OUTPUTS.items()}


@handles("GeometryNodeObjectInfo")
def object_info(c):
    obj = c.inp("Object", "obj")
    zero = const("vec", [0.0, 0.0, 0.0])
    outs = {"Location": zero, "Rotation": const("rot", [1.0, 0.0, 0.0, 0.0]), "Scale": const("vec", [1.0, 1.0, 1.0])}
    if not obj.const:
        outs["Geometry"] = empty_geo()
        return outs
    name = obj.const["datablock"]
    relative = c.prop("transform_space") == "RELATIVE"
    data = c.comp.assets.object(name, relative)
    if data is None:
        c.refuse(f"the object '{name}' can't be read")
    if data.get("unsupported"):
        c.refuse(f"the object '{name}' is {data['unsupported']}, which can't be brought along yet")
    outs["Location"] = const("vec", data["location"])
    outs["Scale"] = const("vec", data["scale"])
    outs["Rotation"] = const("rot", data["rotation"])
    if c.inp("As Instance", "bool").const if c.has("As Instance") and c.inp("As Instance", "bool").is_const else False:
        c.refuse("an object brought in as an instance isn't supported yet")
    if data.get("mesh") is None:
        outs["Geometry"] = empty_geo()
        return outs
    key = c.comp.embed_mesh(f"object:{name}:{'rel' if relative else 'orig'}", data["mesh"])
    if obj.param:
        # The object came in through one of the tree's inputs, so build() can be handed another
        # geometry in its place: the module carries the object as it stood at export, no more.
        access = f"P[{json.dumps(obj.param)}]"
        outs["Geometry"] = Val("geo", "geo", deps=frozenset([obj.param]),
                               emit=lambda top: top.decl("geo", f"({access} != null ? gn.asGeometry({access}) : {key})"))
        entry = next((e for e in c.comp.inputs if e["name"] == obj.param), None)
        if entry is not None:
            entry["replaceable"] = True
    if not any(o["object"] == name and o["input"] == obj.param for o in c.comp.objects):
        c.comp.objects.append({"object": name, "input": obj.param, "replaceable": bool(obj.param)})
    if "Geometry" not in outs:
        outs["Geometry"] = Val("geo", "geo", emit=lambda top: key)
    return outs


def _fold_on_empty(c, key, outs_zero):
    """Sampling nodes over a geometry that is known to be empty answer zeros."""
    geo = c.geo(key)
    if geo.empty:
        return outs_zero
    return None


@handles("GeometryNodeProximity")
def proximity(c):
    key = "Geometry" if c.has("Geometry") else "Target"
    zeros = {"Position": const("vec", [0.0, 0.0, 0.0]), "Distance": const("float", 0.0),
             "Is Valid": const("bool", False)}
    hit = _fold_on_empty(c, key, zeros)
    if hit is not None:
        return hit
    return _proximity_real(c, key)


@handles("GeometryNodeSampleNearest")
def sample_nearest(c):
    hit = _fold_on_empty(c, "Geometry", {"Index": const("int", 0)})
    if hit is not None:
        return hit
    return _sample_nearest_real(c)


@handles("GeometryNodeSampleIndex")
def sample_index(c):
    type = _ATTR_TYPES.get(c.prop("data_type"))
    if type is None:
        c.refuse(f"sampling {c.prop('data_type')} values isn't supported yet")
    hit = _fold_on_empty(c, "Geometry", {"Value": const(type, ZERO[type])})
    if hit is not None:
        return hit
    return _sample_index_real(c, type)


def _later_refuse(c, type, reason):
    """An output nobody may be using: only asking for it refuses the tree."""
    return Val(type, "field", emit=lambda scope: c.refuse(reason))


def _args(top, vals):
    return ", ".join(top.use(v) for v in vals)


def _single(c, type, build, *vals):
    """Something read off geometries once for the whole tree (a finder, a size, a box)."""
    deps = frozenset().union(*[v.deps for v in vals]) if vals else frozenset()
    return Val(type, "single", deps=deps, emit=lambda top: top.decl(type, build(top)))


def _menu(c, key, default):
    """A choice that newer Blenders show as a socket and older ones keep on the node."""
    if c.has(key):
        val = c.inp(key)
        if not val.is_const:
            c.refuse(f"'{key}' is wired to something that changes")
        return str(val.const or default).upper().replace(" ", "_")
    return str(c.prop(key.lower().replace(" ", "_"), default)).upper()


def _proximity_real(c, key):
    target = c.geo(key)
    element = c.prop("target_element", "FACES")
    if element not in ("FACES", "POINTS"):
        c.refuse("Geometry Proximity to edges isn't supported yet")
    if c.has("Group ID") and (c.linked("Group ID") or c.linked("Sample Group ID")):
        c.refuse("Geometry Proximity in groups isn't supported yet")
    finder = _single(c, "finder", lambda top: f"gn.proximity({top.use(target)}, {json.dumps(element)})", target)
    key_pos = "Source Position" if c.has("Source Position") else "Sample Position"
    where = c.inp(key_pos, "vec") if c.linked(key_pos) else position(c)
    hit = c.apply("hit", O("{0}.nearest({1})"), finder, where)
    return {"Position": c.apply("vec", O("{0}.position"), hit),
            "Distance": c.apply("float", O("{0}.distance"), hit),
            "Is Valid": c.apply("bool", O("{0}.valid"), hit)}


def _sample_nearest_real(c):
    target = c.geo()
    domain = c.prop("domain", "POINT")
    if domain not in ("POINT", "FACE"):
        c.refuse(f"Sample Nearest on {domain.lower()}s isn't supported yet")
    finder = _single(c, "finder", lambda top: f"gn.nearestIndex({top.use(target)}, {json.dumps(domain)})", target)
    where = c.inp("Sample Position", "vec") if c.linked("Sample Position") else position(c)
    return {"Index": c.apply("int", O("{0}.index({1})"), finder, where)}


def _sample_index_real(c, type):
    target = c.geo()
    domain = c.prop("domain", "POINT")
    if domain == "EDGE":
        c.refuse("Sample Index on edges isn't supported yet")
    entries = {"v": (c.inp("Value"), type)}
    table = _single(c, "table", lambda top: f"gn.sampler({top.use(target)}, {json.dumps(domain)}, "
                    f"{json.dumps(JS_TYPE[type])}, {c.comp.fields(top, entries)})", target, *_field_deps(entries))
    clamp = "true" if c.prop("clamp") else "false"
    return {"Value": c.apply(type, O(f"{{0}}.at({{1}}, {clamp})"), table, c.inp("Index", "int"))}


@handles("GeometryNodeRaycast")
def raycast(c):
    target = c.geo("Target Geometry")
    zero = const("vec", [0.0, 0.0, 0.0])
    length = c.inp("Ray Length", "float")
    if target.empty:
        return {"Is Hit": const("bool", False), "Hit Position": zero, "Hit Normal": zero, "Hit Distance": length,
                "Attribute": _later_refuse(c, "float", "values read where a ray hits aren't supported yet")}
    caster = _single(c, "caster", lambda top: f"gn.raycaster({top.use(target)})", target)
    where = c.inp("Source Position", "vec") if c.linked("Source Position") else position(c)
    hit = c.apply("hit", O("{0}.cast({1}, {2}, {3})"), caster, where, c.inp("Ray Direction", "vec"), length)
    return {"Is Hit": c.apply("bool", O("{0}.hit"), hit), "Hit Position": c.apply("vec", O("{0}.position"), hit),
            "Hit Normal": c.apply("vec", O("{0}.normal"), hit), "Hit Distance": c.apply("float", O("{0}.distance"), hit),
            "Attribute": _later_refuse(c, "float", "values read where a ray hits aren't supported yet")}


# ---- geometry: more primitives ---------------------------------------------------------------

def _no_uv(c, what):
    return _later_refuse(c, "vec", f"the UV Map of a {what} isn't supported yet")


def _no_part(c, what):
    return _later_refuse(c, "bool", f"the Top, Side and Bottom of a {what} aren't supported yet")


@handles("GeometryNodeMeshCube")
def mesh_cube(c):
    args = [c.inp("Size", "vec"), c.inp("Vertices X", "int"), c.inp("Vertices Y", "int"), c.inp("Vertices Z", "int")]
    return {"Mesh": _stmt(c, lambda top: f"gn.meshCube({_args(top, args)})", *args), "UV Map": _no_uv(c, "Cube")}


@handles("GeometryNodeMeshCone", "GeometryNodeMeshCylinder")
def mesh_cone(c):
    cone = c.type == "GeometryNodeMeshCone"
    top_r = c.inp("Radius Top" if cone else "Radius", "float")
    bottom_r = c.inp("Radius Bottom" if cone else "Radius", "float")
    args = [top_r, bottom_r, c.inp("Depth", "float"), c.inp("Vertices", "int"), c.inp("Side Segments", "int"),
            c.inp("Fill Segments", "int") if c.has("Fill Segments") else const("int", 1)]
    fill = json.dumps(c.prop("fill_type", "NGON"))
    what = "Cone" if cone else "Cylinder"
    part = _no_part(c, what)
    lift = ", true" if cone else ""
    return {"Mesh": _stmt(c, lambda top: f"gn.meshCone({_args(top, args)}, {fill}{lift})", *args),
            "Top": part, "Side": part, "Bottom": part, "UV Map": _no_uv(c, what)}


@handles("GeometryNodeMeshUVSphere")
def mesh_uv_sphere(c):
    args = [c.inp("Radius", "float"), c.inp("Segments", "int"), c.inp("Rings", "int")]
    return {"Mesh": _stmt(c, lambda top: f"gn.meshUVSphere({_args(top, args)})", *args), "UV Map": _no_uv(c, "UV Sphere")}


@handles("GeometryNodeMeshCircle")
def mesh_circle(c):
    args = [c.inp("Radius", "float"), c.inp("Vertices", "int")]
    fill = json.dumps(c.prop("fill_type", "NONE"))
    return {"Mesh": _stmt(c, lambda top: f"gn.meshCircle({_args(top, args)}, {fill})", *args)}


@handles("GeometryNodeMeshLine")
def mesh_line(c):
    if c.prop("mode", "OFFSET") != "OFFSET" or c.prop("count_mode", "TOTAL") != "TOTAL":
        c.refuse("a Mesh Line between two end points isn't supported yet")
    args = [c.inp("Count", "int"), c.inp("Start Location", "vec"), c.inp("Offset", "vec")]
    return {"Mesh": _stmt(c, lambda top: f"gn.meshLine({_args(top, args)})", *args)}


@handles("GeometryNodePoints")
def points_node(c):
    count = c.inp("Count", "int")
    entries = {"position": (c.inp("Position", "vec"), "vec"), "radius": (c.inp("Radius", "float"), "float")}
    out = _stmt(c, lambda top: f"gn.points({top.use(count)}, {c.comp.fields(top, entries)})", count, *_field_deps(entries))
    return {"Geometry": out, "Points": out}


# ---- geometry: joining, moving, instancing -----------------------------------------------------

def _is(val, value):
    return val.is_const and list(val.const) == value


@handles("GeometryNodeTransform")
def transform(c):
    geo = c.geo()
    if geo.empty:
        return {"Geometry": geo}
    if _menu(c, "Mode", "COMPONENTS") != "COMPONENTS":
        c.refuse("Transform Geometry by a matrix isn't supported yet")
    args = [c.inp("Translation", "vec"), c.inp("Rotation", "rot"), c.inp("Scale", "vec")]
    if _is(args[0], [0.0, 0.0, 0.0]) and _is(args[1], [1.0, 0.0, 0.0, 0.0]) and _is(args[2], [1.0, 1.0, 1.0]):
        return {"Geometry": geo}
    return {"Geometry": _stmt(c, lambda top: f"gn.transform({top.use(geo)}, {_args(top, args)})", geo, *args)}


@handles("GeometryNodeJoinGeometry")
def join_geometry(c):
    parts = [g for g in c.inputs("Geometry") if not g.empty]
    if not parts:
        return {"Geometry": empty_geo()}
    if len(parts) == 1:
        return {"Geometry": parts[0]}
    return {"Geometry": _stmt(c, lambda top: f"gn.joinGeometry([{_args(top, parts)}])", *parts)}


@handles("GeometryNodeInstanceOnPoints")
def instance_on_points(c):
    points, instance = c.geo("Points"), c.geo("Instance")
    if points.empty or instance.empty:
        return {"Instances": empty_geo()}
    entries = _selection(c, {})
    pick = c.inp("Pick Instance", "bool")
    if not (pick.is_const and not pick.const):
        entries["pick"] = (pick, "bool")
        if c.linked("Instance Index"):
            entries["index"] = (c.inp("Instance Index", "int"), "int")
    rotation, scale = c.inp("Rotation", "rot"), c.inp("Scale", "vec")
    if not _is(rotation, [1.0, 0.0, 0.0, 0.0]):
        entries["rotation"] = (rotation, "rot")
    if not _is(scale, [1.0, 1.0, 1.0]):
        entries["scale"] = (scale, "vec")
    return {"Instances": _stmt(
        c, lambda top: f"gn.instanceOnPoints({top.use(points)}, {top.use(instance)}, {c.comp.fields(top, entries)})",
        points, instance, *_field_deps(entries))}


@handles("GeometryNodeRealizeInstances")
def realize_instances(c):
    geo = c.geo()
    if geo.empty:
        return {"Geometry": geo}
    if c.has("Realize All"):
        everything = c.inp("Realize All", "bool")
        if c.linked("Selection") or not (everything.is_const and everything.const):
            c.refuse("making only some instances real isn't supported yet")
    return {"Geometry": _stmt(c, lambda top: f"gn.realizeInstances({top.use(geo)})", geo)}


_INSTANCE_MOVES = {"GeometryNodeTranslateInstances": ("translate", "translation", "Translation", "vec", None),
                   "GeometryNodeRotateInstances": ("rotate", "rotation", "Rotation", "rot", ("pivot", "Pivot Point")),
                   "GeometryNodeScaleInstances": ("scale", "scale", "Scale", "vec", ("center", "Center"))}


@handles(*_INSTANCE_MOVES)
def move_instances(c):
    what, name, socket, type, pivot = _INSTANCE_MOVES[c.type]
    geo = c.geo("Instances")
    if geo.empty:
        return {"Instances": geo}
    entries = _selection(c, {name: (c.inp(socket, type), type), "local": (c.inp("Local Space", "bool"), "bool")})
    if pivot:
        entries[pivot[0]] = (c.inp(pivot[1], "vec"), "vec")
    return {"Instances": _stmt(
        c, lambda top: f"gn.moveInstances({top.use(geo)}, {json.dumps(what)}, {c.comp.fields(top, entries)})",
        geo, *_field_deps(entries))}


@handles("GeometryNodeCollectionInfo")
def collection_info(c):
    coll = c.inp("Collection", "coll")
    if not coll.const:
        return {"Instances": empty_geo()}
    name = coll.const["datablock"]
    relative = c.prop("transform_space") == "RELATIVE"
    separate, reset = c.inp("Separate Children", "bool"), c.inp("Reset Children", "bool")
    if not (separate.is_const and reset.is_const):
        c.refuse("a Collection Info whose switches change isn't supported yet")
    children = c.comp.assets.collection(name, relative, bool(separate.const), bool(reset.const))
    if children is None:
        c.refuse(f"the collection '{name}' can't be read")
    if not any(o["object"] == name for o in c.comp.objects):
        c.comp.objects.append({"object": name, "input": coll.param, "replaceable": False, "collection": True})

    def item(child):
        # one instance: an object's mesh, or a child collection kept as one piece (nested instances)
        if child.get("unsupported"):
            c.refuse(f"'{child['name']}' in the collection '{name}' is {child['unsupported']}, "
                     "which can't be brought along yet")
        if "children" in child:
            inner = [i for i in map(item, child["children"]) if i]
            if not inner:
                return None
            geometry = f"gn.collection([{', '.join(inner)}], true, false)"
        elif child.get("mesh") is None:
            return None
        else:
            geometry = c.comp.embed_mesh(f"object:{child['name']}", child["mesh"])
        matrix = ", ".join(js_literal(const("float", f32(v))) for v in child["matrix"])
        return f"{{ geometry: {geometry}, transform: [{matrix}] }}"

    items = [i for i in map(item, children) if i]
    if not items:
        return {"Instances": empty_geo()}
    # the reader already applied Separate Children and Reset Children, so the list is final
    return {"Instances": Val("geo", "geo", emit=lambda top: top.decl("geo", f"gn.collection([{', '.join(items)}], true, false)"))}


# ---- geometry: keeping and removing parts ------------------------------------------------------

@handles("GeometryNodeDeleteGeometry")
def delete_geometry(c):
    geo = c.geo()
    if geo.empty:
        return {"Geometry": geo}
    domain = c.prop("domain", "POINT")
    if c.prop("mode", "ALL") != "ALL" and domain in ("POINT", "FACE", "EDGE"):
        c.refuse("Delete Geometry that keeps the vertices isn't supported yet")
    if domain not in ("POINT", "FACE", "INSTANCE"):
        c.refuse(f"Delete Geometry on {domain.lower()}s isn't supported yet")
    sel = c.inp("Selection", "bool")
    if sel.is_const and not sel.const:
        return {"Geometry": geo}
    entries = {"selection": (sel, "bool")}
    return {"Geometry": _stmt(
        c, lambda top: f"gn.deleteGeometry({top.use(geo)}, {json.dumps(domain)}, {c.comp.fields(top, entries)})",
        geo, *_field_deps(entries))}


@handles("GeometryNodeSeparateGeometry")
def separate_geometry(c):
    geo = c.geo()
    if geo.empty:
        return {"Selection": geo, "Inverted": geo}
    domain = c.prop("domain", "POINT")
    if domain not in ("POINT", "FACE", "INSTANCE"):
        c.refuse(f"Separate Geometry on {domain.lower()}s isn't supported yet")
    entries = {"selection": (c.inp("Selection", "bool"), "bool")}
    both = _single(c, "split", lambda top: f"gn.separateGeometry({top.use(geo)}, {json.dumps(domain)}, "
                   f"{c.comp.fields(top, entries)})", geo, *_field_deps(entries))
    return {"Selection": _stmt(c, lambda top: f"{top.use(both)}.selection", both),
            "Inverted": _stmt(c, lambda top: f"{top.use(both)}.inverted", both)}


@handles("GeometryNodeFlipFaces")
def flip_faces(c):
    geo = c.geo("Mesh")
    if geo.empty:
        return {"Mesh": geo}
    entries = _selection(c, {})
    return {"Mesh": _stmt(c, lambda top: f"gn.flipFaces({top.use(geo)}, {c.comp.fields(top, entries)})",
                          geo, *_field_deps(entries))}


@handles("GeometryNodeBoundBox")
def bounding_box(c):
    geo = c.geo()
    zero = const("vec", [0.0, 0.0, 0.0])
    if geo.empty:
        return {"Bounding Box": geo, "Min": zero, "Max": zero}
    box = _single(c, "box", lambda top: f"gn.boundingBox({top.use(geo)})", geo)
    return {"Bounding Box": _stmt(c, lambda top: f"{top.use(box)}.geometry", box),
            "Min": c.apply("vec", O("{0}.min"), box), "Max": c.apply("vec", O("{0}.max"), box)}


# ---- geometry: points --------------------------------------------------------------------------

@handles("GeometryNodeMeshToPoints")
def mesh_to_points(c):
    geo = c.geo("Mesh")
    if geo.empty:
        return {"Points": geo}
    entries = _selection(c, {"radius": (c.inp("Radius", "float"), "float")})
    if c.linked("Position"):
        entries["position"] = (c.inp("Position", "vec"), "vec")
    mode = json.dumps(c.prop("mode", "VERTICES"))
    return {"Points": _stmt(c, lambda top: f"gn.meshToPoints({top.use(geo)}, {mode}, {c.comp.fields(top, entries)})",
                            geo, *_field_deps(entries))}


@handles("GeometryNodePointsToVertices")
def points_to_vertices(c):
    geo = c.geo("Points")
    if geo.empty:
        return {"Mesh": geo}
    entries = _selection(c, {})
    return {"Mesh": _stmt(c, lambda top: f"gn.pointsToVertices({top.use(geo)}, {c.comp.fields(top, entries)})",
                          geo, *_field_deps(entries))}


@handles("GeometryNodeDistributePointsOnFaces")
def distribute_points(c):
    mesh = c.geo("Mesh")
    normal_key, rotation_key = c.key("Normal"), c.key("Rotation")
    outs = {"Normal": c.comp.attribute(normal_key, "vec"), "Rotation": c.comp.attribute(rotation_key, "rot")}
    if mesh.empty:
        outs["Points"] = mesh
        return outs
    method = c.prop("distribute_method", "RANDOM")
    seed = c.inp("Seed", "int")
    singles = {"seed": seed}
    if method == "POISSON":
        singles["distanceMin"] = c.inp("Distance Min", "float")
        singles["densityMax"] = c.inp("Density Max", "float")
        density = c.inp("Density Factor", "float")
    else:
        density = c.inp("Density", "float")
    entries = _selection(c, {"density": (density, "float")})

    def build(top):
        options = [f"{k}: {top.use(v)}" for k, v in singles.items()]
        options += [f"normal: {json.dumps(normal_key)}", f"rotation: {json.dumps(rotation_key)}"]
        return (f"gn.distributePointsOnFaces({top.use(mesh)}, {json.dumps(method)}, "
                f"{{ {', '.join(options)} }}, {c.comp.fields(top, entries)})")
    outs["Points"] = _stmt(c, build, mesh, *singles.values(), *_field_deps(entries))
    return outs


# ---- CodeNodes' own code nodes ----------------------------------------------------------------
#
# A code node's code runs on the GPU, outside Geometry Nodes, and its To Geometry node reads the
# result back. Here the code travels with the module as GLSL: the mesh going into the node is
# built in JavaScript like everything else, and gn.gpuDeform runs the code over it (WebGL2) when
# build() needs real numbers. In the GPU form the code simply becomes part of the vertex shader.

_LABELS = {"CodeNodesCode": "GPU code node", "CodeNodesToGeometry": "To Geometry"}
_NUMERIC = {"VALUE", "INT", "BOOLEAN"}


def _find_code_node(c, source):
    for name, node in c.frame.tree["nodes"].items():
        if (node.get("code") or {}).get("source") == source:
            return name
    return None


def _chain_glsl(k, source):
    """The composed chain with every name made its own (cn<k>...), so two chains can share a
    shader. Answers (glsl, entry function, macros it defines)."""
    import re
    glsl = re.sub(r"\bn(\d+)_", lambda m: f"cn{k}n{m.group(1)}_", source)
    glsl = re.sub(r"\bdeform\s*\(", f"cn{k}_deform(", glsl)
    glsl = _es_names(glsl)
    macros = sorted(set(re.findall(r"^\s*#\s*define\s+(\w+)", glsl, re.M)))
    return glsl, f"cn{k}_deform", macros


def _es_names(text):
    """WebGL (GLSL ES) reserves names with two underscores in a row: CodeNodes' int sliders
    end in __i."""
    import re
    return re.sub(r"(?<=\w)__(?=\w)", "_u_", text)


def _portable_prelude(prelude):
    """The helpers code nodes are written against, without Blender's parameter buffer."""
    out = (prelude.replace("(cnParams.v[63].w)", "(uTime)")
                  .replace("(cnParams.v[63].xyz)", "(vec3(0.0))"))
    if "cnParams" in out:
        raise Unsupported("this version's code-node helpers read Blender's parameter buffer directly")
    return out


def code_chain(c):
    """The chain ending at this code node, compiled once: its base geometry, its sliders and the
    GLSL. For a Code Shape node: the mesh it made."""
    info = c.node.get("code") or {}
    key = ("code", c.frame.path, info.get("source"))
    memo = c.comp.memo
    if key in memo:
        return memo[key]
    chain = c.comp.assets.code_chain(info.get("source"))
    if chain is None:
        c.refuse("a CodeNodes code node, which only an export from Blender can read")
    if chain.get("error"):
        c.refuse(chain["error"])
    if chain["kind"] == "SHAPE":
        rec = {"kind": "SHAPE"}
        if chain.get("mesh") is None:
            rec["geo"] = empty_geo()
        else:
            data_key = c.comp.embed_mesh(f"shape:{info['source']}", chain["mesh"])
            rec["geo"] = Val("geo", "geo", emit=lambda top: data_key)
            label = info["source"].replace("CN · ", "")
            note = (f"the Code Shape '{label}' is carried as the mesh it made: its sliders don't change it "
                    "in the module (web_shape makes a page that rebuilds a shape at any slider value)")
            if note not in c.comp.notes:
                c.comp.notes.append(note)
        memo[key] = rec
        return rec

    head = _find_code_node(c, chain["names"][0])
    if head is None:
        c.refuse("the first node of this code chain isn't in the same node tree")
    hc = NodeCtx(c.comp, c.frame, head)
    base = hc.geo("Mesh") if hc.has("Mesh") else empty_geo()

    where = (c.frame.path, info.get("source"))
    k = c.comp.code_keys.get(where)
    glsl, entry, macros = _chain_glsl(k if k is not None else len(c.comp.code), chain["source"])
    sliders = []                                  # (name in the GLSL, value)
    for p in chain["params"]:
        uname = _es_names(f"cn{k if k is not None else len(c.comp.code)}{p['key']}")
        val = None
        owner = _find_code_node(c, p["node"]) if p.get("node") else None
        sock = NodeCtx(c.comp, c.frame, owner).socket(p["name"]) if owner and p.get("name") else None
        if sock is not None and sock.get("links"):
            val = c.comp.conv(NodeCtx(c.comp, c.frame, owner).inp(sock["id"]), "float")
            if val.kind == "field":
                c.refuse(f"the slider '{p['name']}' on '{p['node']}' is wired to a value that changes per element")
        elif sock is not None and sock["type"] in _NUMERIC:
            label = p["node"].replace("CN · ", "")
            kind = "int" if p["key"].endswith("__i") or sock["type"] == "INT" else "float"
            val = c.comp.conv(c.comp.extra_input(f"{label}.{p['name']}", p["value"], p.get("min"), p.get("max"), kind,
                                                 about=f"a slider of the code node '{label}'"), "float")
        else:
            val = const("float", float(p["value"]))      # a menu, or a value the node keeps to itself
        sliders.append((uname, val))
    if k is None:
        k = len(c.comp.code)
        c.comp.code_keys[where] = k
        stages = [n.replace("CN · ", "") for n in chain.get("names") or [info["source"]]]
        c.comp.code.append({"name": " → ".join(stages), "stages": stages, "glsl": glsl, "entry": entry,
                            "uniforms": [u for u, _ in sliders], "macros": macros})
        if c.comp.code_prelude is None:
            c.comp.code_prelude = _portable_prelude(chain["prelude"])
        c.comp.clock = {"time": chain["time"], "frame": chain["frame"], "fps": chain["fps"]}

    def emit(top):
        values = ", ".join(f"{json.dumps(u)}: {top.use(v)}" for u, v in sliders)
        return top.decl("geo", f"gn.gpuDeform({top.use(base)}, CODE_PRELUDE, CODE[{k}], {{ {values} }}, {{ clock: CLOCK, ...options }})")
    deps = frozenset().union(base.deps, *[v.deps for _, v in sliders])
    rec = {"kind": chain["kind"], "k": k, "base": base, "sliders": sliders,
           "geo": base if base.empty else Val("geo", "geo", deps=deps, emit=emit)}
    memo[key] = rec
    return rec


@handles("CodeNodesCode")
def code_node(c):
    rec = code_chain(c)
    return {s["id"]: rec["geo"] for s in c.node["outputs"] if s["type"] == "GEOMETRY"}


@handles("CodeNodesToGeometry")
def to_geometry(c):
    """Makes a code node's result real in Blender. Here the result is already real."""
    sock = next((s for s in c.node["inputs"] if s.get("links")), None)
    if sock is None:
        geo = empty_geo()
    else:
        geo = c.inp(sock["id"])
        if geo.kind != "geo":
            c.refuse("a To Geometry node fed by something other than a code node")
    return {s["id"]: geo for s in c.node["outputs"] if s["type"] == "GEOMETRY"}


@gpu_stage("CodeNodesToGeometry")
def to_geometry_gpu(c, scope):
    pass


def code_node_gpu(c, scope, sock_id):
    """The code node as part of the vertex shader. What goes into it stays JavaScript: its
    vertices' normals have to be the mesh's own, which only a whole mesh can give."""
    rec = code_chain(c)
    if rec["kind"] == "SHAPE":
        return rec["geo"]
    if rec["base"].empty:
        return rec["base"]
    code = c.comp.code[rec["k"]]
    scope.needs.add("code")
    if not any(code["entry"] in g for g in scope.globals):
        defines = [f"#define {u} ({scope.use(v)})" for u, v in rec["sliders"]]
        scope.globals += defines + [code["glsl"]]
        scope.globals += [f"#undef {name}" for name in [u for u, _ in rec["sliders"]] + code["macros"]]
    scope.lines.append("{ Vertex cnv; cnv.position = P; cnv.normal = cnNormal; cnv.color = cnColor; cnv.value = cnValue; "
                       f"cnv.index = float(cnIndex); {code['entry']}(cnv); P = cnv.position; cnNormal = cnv.normal; "
                       "cnColor = cnv.color; cnValue = cnv.value; }")
    scope.moved()
    return rec["base"]
