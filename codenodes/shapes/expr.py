"""Maths expressions, evaluated safely and all at once.

The shape language lets you write real maths anywhere a number is expected:

    curve x = radius * (1 - 0.3 * t)   y = height * t

Those strings are parsed to a syntax tree and walked by hand — no `eval`, no imports,
no attribute access, no subscripts. Only numbers, the names in scope and the functions
below can appear, so an expression coming from anywhere (a file, an assistant, the
network) can be evaluated without handing over the process.

Values may be numpy arrays, so a whole curve is evaluated in one pass: pass
``t = np.linspace(0, 1, steps)`` and get every point back at once.
"""

from __future__ import annotations

import ast
import math

import numpy as np

from ..sdf_code import SdfCodeError


class ExprError(SdfCodeError):
    """A problem with an expression, worded for whoever wrote it.

    Shares a base with the GLSL-side errors so every layer above — the panel, the API,
    the MCP server — reports all of them the same way.
    """


def _clamp(x, lo=0.0, hi=1.0):
    return np.clip(x, lo, hi)


def _mix(a, b, t):
    return np.asarray(a) * (1.0 - np.asarray(t)) + np.asarray(b) * np.asarray(t)


def _smoothstep(edge0, edge1, x):
    t = np.clip((np.asarray(x) - edge0) / np.where(np.asarray(edge1) - np.asarray(edge0) == 0,
                                                   1e-12, np.asarray(edge1) - np.asarray(edge0)), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


# ---- noise: the same definition as ExpressNode's reference evaluator --------------------
# Value noise on an integer lattice with a quintic fade, and cellular (Voronoi F1) distance,
# both built on one uint32 hash, so Python, the browser and ExpressNode's GPU backends all
# give the same numbers. noise() is in 0..1; voronoi() is a distance (0 at a feature point).

_U32 = np.uint32


def _hash_u32(*parts):
    with np.errstate(over="ignore"):
        h = np.broadcast_to(_U32(0x9E3779B1), np.shape(parts[0])).copy()
        for p in parts:
            h = (h ^ np.asarray(p).astype(np.int64).astype(_U32)) * _U32(0x85EBCA77)
            h ^= h >> _U32(13)
        h = (h ^ (h >> _U32(15))) * _U32(0xC2B2AE3D)
        h ^= h >> _U32(13)
    return h


def _hash01(*parts):
    return _hash_u32(*parts).astype(np.float64) / 4294967296.0


def _fade(t):
    return t * t * t * (t * (t * 6.0 - 15.0) + 10.0)


def _noise(x, y=0.0, z=0.0):
    x, y, z = np.broadcast_arrays(*(np.asarray(v, np.float64) for v in (x, y, z)))
    ix, iy, iz = (np.floor(v).astype(np.int64) for v in (x, y, z))
    ux, uy, uz = _fade(x - ix), _fade(y - iy), _fade(z - iz)
    zero = np.zeros_like(ix)

    def corner(dx, dy, dz):
        return _hash01(ix + dx, iy + dy, iz + dz, zero, zero)

    def lerp(a, b, w):
        return a + (b - a) * w

    x00, x10 = lerp(corner(0, 0, 0), corner(1, 0, 0), ux), lerp(corner(0, 1, 0), corner(1, 1, 0), ux)
    x01, x11 = lerp(corner(0, 0, 1), corner(1, 0, 1), ux), lerp(corner(0, 1, 1), corner(1, 1, 1), ux)
    out = lerp(lerp(x00, x10, uy), lerp(x01, x11, uy), uz)
    return out if out.shape else float(out)


def _voronoi(x, y=0.0, z=0.0):
    x, y, z = np.broadcast_arrays(*(np.asarray(v, np.float64) for v in (x, y, z)))
    bx, by, bz = (np.floor(v).astype(np.int64) for v in (x, y, z))
    best = np.full(x.shape, np.inf)
    zero = np.zeros_like(bx)
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            for dz in (-1, 0, 1):
                cx, cy, cz = bx + dx, by + dy, bz + dz
                fx = cx + _hash01(cx, cy, cz, zero)
                fy = cy + _hash01(cy, cz, cx, zero)
                fz = cz + _hash01(cz, cx, cy, zero)
                ex, ey, ez = x - fx, y - fy, z - fz
                best = np.minimum(best, np.sqrt(ex * ex + ey * ey + ez * ez))
    return best if best.shape else float(best)


FUNCTIONS = {
    "sin": np.sin, "cos": np.cos, "tan": np.tan,
    "asin": np.arcsin, "acos": np.arccos, "atan": np.arctan, "atan2": np.arctan2,
    "sqrt": np.sqrt, "abs": np.abs, "sign": np.sign,
    "floor": np.floor, "ceil": np.ceil, "round": np.round,
    "exp": np.exp, "log": np.log, "pow": np.power,
    "min": np.minimum, "max": np.maximum, "mod": np.mod, "hypot": np.hypot,
    "clamp": _clamp, "mix": _mix, "lerp": _mix, "smoothstep": _smoothstep,
    "radians": np.radians, "degrees": np.degrees,
    "fract": lambda x: np.asarray(x) - np.floor(x), "step": lambda edge, x: np.where(np.asarray(x) >= edge, 1.0, 0.0),
    "noise": _noise, "voronoi": _voronoi,
}

CONSTANTS = {"pi": math.pi, "tau": math.tau, "e": math.e}

_BINOPS = {
    ast.Add: np.add, ast.Sub: np.subtract, ast.Mult: np.multiply,
    ast.Div: np.divide, ast.FloorDiv: np.floor_divide, ast.Mod: np.mod, ast.Pow: np.power,
}
_COMPARE = {
    ast.Lt: np.less, ast.LtE: np.less_equal, ast.Gt: np.greater,
    ast.GtE: np.greater_equal, ast.Eq: np.equal, ast.NotEq: np.not_equal,
}


def evaluate(source, scope=None):
    """Evaluate one expression. `scope` maps names to numbers or numpy arrays."""
    if isinstance(source, (int, float, np.ndarray)):
        return source
    text = str(source).strip()
    if not text:
        raise ExprError("the expression is empty")
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError as exc:
        raise ExprError(f"{text!r} is not a valid expression: {exc.msg}") from None
    names = dict(CONSTANTS)
    names.update(scope or {})
    return _walk(tree.body, names, text)


def names_used(source):
    """Every name an expression refers to — for telling someone about a typo early."""
    try:
        tree = ast.parse(str(source), mode="eval")
    except SyntaxError:
        return set()
    return {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}


POINT_MATHS = ("a point (x, y) can't be used in arithmetic or a function: pick one coordinate "
               "with [0], [1] or [2]")
MAX_DEPTH = 32


def _number_like(value, text):
    if isinstance(value, tuple):
        raise ExprError(f"{POINT_MATHS} (in {text!r})")
    return value


def parse_def(text):
    """`name(a, b) = body` (or `name(a, b): body`) -> (name, [params], body tree, body text)."""
    import re
    found = re.match(r"^\s*([A-Za-z_]\w*)\s*\(([^)]*)\)\s*[=:]\s*(.+)$", text)
    if not found:
        raise ExprError("def gives maths a name: `def bump(x, w) = exp(-(x / w) ** 2)`, or a point: "
                        "`def rim(t) = (0.05 * cos(t * tau), 0.05 * sin(t * tau))`")
    name, params, body = found.group(1), found.group(2), found.group(3).strip()
    params = [p.strip() for p in params.split(",") if p.strip()]
    for prm in params:
        if not re.match(r"^[A-Za-z_]\w*$", prm):
            raise ExprError(f"'{prm}' is not a usable name for an input of {name}")
    if len(set(params)) != len(params):
        raise ExprError(f"{name} names an input twice")
    if name in FUNCTIONS:
        raise ExprError(f"'{name}' is already a function")
    try:
        tree = ast.parse(body, mode="eval")
    except SyntaxError as exc:
        raise ExprError(f"{body!r} is not a valid expression: {exc.msg}") from None
    return name, params, tree.body, body


def _walk(node, names, text):
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise ExprError(f"{node.value!r} is not a number")
        return float(node.value)

    if isinstance(node, ast.Name):
        if node.id in names:
            return names[node.id]
        known = ", ".join(sorted(k for k in names if not k.startswith("_"))) or "nothing"
        raise ExprError(f"unknown name '{node.id}' in {text!r}. In scope: {known}")

    if isinstance(node, ast.BinOp):
        op = _BINOPS.get(type(node.op))
        if op is None:
            raise ExprError(f"the operator in {text!r} isn't allowed here")
        left = _number_like(_walk(node.left, names, text), text)
        right = _number_like(_walk(node.right, names, text), text)
        with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
            return op(left, right)

    if isinstance(node, ast.UnaryOp):
        if isinstance(node.op, ast.USub):
            return np.negative(_number_like(_walk(node.operand, names, text), text))
        if isinstance(node.op, ast.UAdd):
            return _walk(node.operand, names, text)
        if isinstance(node.op, ast.Not):
            return np.logical_not(_number_like(_walk(node.operand, names, text), text))
        raise ExprError(f"that operator isn't allowed in {text!r}")

    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name):
            raise ExprError(f"only plain function calls are allowed in {text!r}")
        fn = FUNCTIONS.get(node.func.id)
        defs = names.get("_defs") or {}
        if fn is None and node.func.id in defs:
            return _call_def(node, defs[node.func.id], names, text)
        if fn is None:
            raise ExprError(f"unknown function '{node.func.id}'. Available: "
                            + ", ".join(sorted(set(FUNCTIONS) | set(defs))))
        if node.keywords:
            raise ExprError(f"'{node.func.id}' takes plain arguments, not name=value")
        args = [_number_like(_walk(a, names, text), text) for a in node.args]
        try:
            with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
                return fn(*args)
        except TypeError as exc:
            raise ExprError(f"{node.func.id}: {exc}") from None

    if isinstance(node, ast.Compare):
        if len(node.ops) != 1:
            raise ExprError("chained comparisons aren't supported")
        op = _COMPARE.get(type(node.ops[0]))
        if op is None:
            raise ExprError(f"that comparison isn't allowed in {text!r}")
        return op(_walk(node.left, names, text), _walk(node.comparators[0], names, text))

    if isinstance(node, ast.BoolOp):
        op = np.logical_and if isinstance(node.op, ast.And) else np.logical_or
        result = _walk(node.values[0], names, text)
        for value in node.values[1:]:
            result = op(result, _walk(value, names, text))
        return result

    if isinstance(node, ast.Tuple):        # a point: (x, y) or (x, y, z)
        if not 2 <= len(node.elts) <= 3:
            raise ExprError(f"a point has two or three coordinates (in {text!r})")
        return tuple(_number_like(_walk(e, names, text), text) for e in node.elts)

    if isinstance(node, ast.Subscript):    # rim(t)[0]: one coordinate of a point
        value = _walk(node.value, names, text)
        index = node.slice
        if not (isinstance(index, ast.Constant) and isinstance(index.value, int)
                and not isinstance(index.value, bool)):
            raise ExprError(f"pick a coordinate with [0], [1] or [2] (in {text!r})")
        if not isinstance(value, tuple):
            raise ExprError(f"only a point can be picked from with [{index.value}] (in {text!r})")
        if not -len(value) <= index.value < len(value):
            raise ExprError(f"that point has {len(value)} coordinates, so [{index.value}] isn't one (in {text!r})")
        return value[index.value]

    if isinstance(node, ast.IfExp):        # a if condition else b
        return np.where(_walk(node.test, names, text),
                        _walk(node.body, names, text),
                        _walk(node.orelse, names, text))

    raise ExprError(f"{type(node).__name__} isn't allowed in an expression ({text!r})")


def _call_def(node, definition, names, text):
    """A call to a `def`: its body, with its inputs bound to the arguments."""
    params, body, body_text = definition
    name = node.func.id
    if node.keywords:
        raise ExprError(f"'{name}' takes plain arguments, not name=value")
    if len(node.args) != len(params):
        raise ExprError(f"{name} takes {len(params)} input{'s' if len(params) != 1 else ''} "
                        f"({', '.join(params)}), got {len(node.args)} in {text!r}")
    depth = names.get("_depth", 0)
    if depth >= MAX_DEPTH:
        raise ExprError(f"{name} calls itself (or goes {MAX_DEPTH} calls deep), which never finishes")
    inner = dict(names)
    inner.update({p: _walk(a, names, text) for p, a in zip(params, node.args)})
    inner["_depth"] = depth + 1
    return _walk(body, inner, body_text)


def number(source, scope=None, name="value"):
    """Evaluate to a single float, complaining if it isn't one."""
    value = evaluate(source, scope)
    if isinstance(value, tuple):
        raise ExprError(f"{name} is a point, not a number: pick one coordinate with [0] or [1]")
    array = np.asarray(value, dtype=float)
    if array.ndim != 0:
        raise ExprError(f"{name} must be a single number, got {array.size} values")
    if not np.isfinite(array):
        raise ExprError(f"{name} came out as {array} — check the maths")
    return float(array)


def integer(source, scope=None, name="value", low=None, high=None):
    value = number(source, scope, name)
    result = int(round(value))
    if low is not None and result < low:
        raise ExprError(f"{name} must be at least {low} (got {result})")
    if high is not None and result > high:
        raise ExprError(f"{name} must be at most {high} (got {result})")
    return result
