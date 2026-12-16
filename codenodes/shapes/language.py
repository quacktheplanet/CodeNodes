"""The shape language: readable text in, a solid out.

    param height 0.30  0.05 1.0      # a slider; this comment is its tooltip
    param shade  0.16
    let   rim = shade * 0.45         # a worked-out value (not a slider)
    detail normal                    # how finely curves are cut: draft, normal, fine, or a tolerance in metres

    part shade                       # a named part; parts are joined at the end
      profile
        move  rim, height
        line  shade, height * 0.45   as lip     # `as` names the edge this corner traces
        curve x = shade * (1 - 0.35 * t)  y = height * 0.45 * (1 - t)
      revolve                        # no segment count: worked out from `detail`
      shell 0.004                    # give it thickness

    part base
      profile
        move 0, 0
        line 0.09, 0
        arc  0.10, 0.012  radius 0.014
        line 0.10, 0.02
        line 0, 0.02
        close
      revolve segments 64            # a count given is a count kept

    part feet
      profile
        ...
      extrude 0.01
      at (0.06, 0, 0), (-0.03, 0.052, 0), (-0.03, -0.052, 0)    # a copy at each spot
      mirror x                                                    # and its mirror image

    finish
      bevel lip 0.001                # bevel just the named edges...
      bevel vertical 0.002 segments 3        # ...or picked by where they are
      bevel cut 0.0005               # ...or the rims a subtract left behind

A part can also be one function of u (around) and v (along) giving a point, a dynamic loft:

    def hull(u, v) = (r(v) * cos(u * tau), r(v) * sin(u * tau), 0.3 * v)
    part body
      surface hull                   # around n / along m / cap no

A part can be finished: `displace 0.002 * noise(x * 40, y * 40, z * 40) refine 2` moves each
vertex along its normal (`distance(other)` in that maths measures to a part above), and
`relax 5 strength 0.5` evens the mesh out (`keep size` stops it shrinking), and `drape onto table rounds 20` lays a sheet over a
part above.

Every number can be maths (`height * 0.45`, `sin(t * tau)`), so a shape is a formula,
not a list of coordinates. Nothing here can run code: the words below are the whole
language, and numbers go through the expression evaluator.

How finely things are cut is worked out once, at the sliders' defaults, and then kept:
moving a slider reshapes each part without changing its topology (the booleans between
parts can still cut differently).
"""

from __future__ import annotations

import math
import re

import numpy as np

from . import solids
from .expr import FUNCTIONS, CONSTANTS, ExprError, evaluate, integer, number, parse_def

VECTOR_WORDS = ("move", "rotate", "scale", "offset")


class ShapeError(ExprError):
    """A problem with a shape description, with the line it came from."""


def _fail(line_no, message):
    raise ShapeError(f"line {line_no}: {message}")


def tokenise(line):
    """Split a line into the leading word and the rest, honouring `name = expression`."""
    parts = line.strip().split(None, 1)
    return parts[0].lower(), (parts[1] if len(parts) > 1 else "")


# Keywords whose value is one plain word; everything else takes an expression, which
# runs on until the next keyword.
SINGLE_WORD = {"axis", "around", "clockwise", "cap", "as"}

# What each command accepts. Knowing this is what lets `move shade_r * 0.45, height`
# keep "height" as maths while `array 6 around z` reads "around z" as a keyword.
KEYWORDS = {
    "move": ("as", "round", "chamfer"), "line": ("as", "round", "chamfer"),
    "arc": ("radius", "steps", "clockwise", "as"),
    "curve": ("x", "y", "z", "steps", "as"),
    "follow": ("from", "to", "steps", "as"),
    "surface": ("around", "along", "cap"),
    "displace": ("refine",),
    "relax": ("strength", "keep"),
    "drape": ("onto", "rounds", "gap", "floor"),
    "spline": ("steps", "as"),
    "repeat": (),
    "helix": ("radius", "pitch", "turns", "steps", "start"),
    "revolve": ("segments", "degrees", "angle", "axis", "cap"),
    "extrude": ("depth", "steps", "axis", "taper", "cap", "round"),
    "sweep": ("twist", "scale", "cap"),
    "loft": ("steps", "axis", "cap"),
    "translate": ("x", "y", "z"), "rotate": ("x", "y", "z"), "scale": ("x", "y", "z"),
    "array": ("count", "around", "x", "y", "z"),
    "shell": ("thickness",), "smooth": (), "close": (),
    "bevel": ("width", "segments", "shape", "angle"),
    "at": (), "mirror": (),
}

PART_MODES = ("add", "subtract", "intersect")
PROFILE_WORDS = ("move", "line", "arc", "curve", "follow", "spline", "repeat", "close", "shell")
PATH_WORDS = ("move", "line", "curve", "follow", "spline", "repeat", "helix")
REPEAT_WORDS = ("move", "line", "arc", "curve", "follow", "spline", "repeat", "helix")


class Repeat(str):
    """The rest of a `repeat k n` line, carrying the indented lines it repeats in `.body`
    (as (word, rest, line) like any other block). A str, so code that only reads the line
    still works."""
    body: list


def repeat_header(rest, line_no):
    """`k n` -> (name, count expression)."""
    found = re.match(r"^\s*([A-Za-z_]\w*)\s+(.+)$", str(rest))
    if not found:
        _fail(line_no, "repeat needs a name and how many times: `repeat k teeth` runs the lines "
                       "indented under it with k = 0, 1, ... teeth - 1")
    return found.group(1), found.group(2).strip()


def _key(line_no, rounds):
    """What a profile or path command is known by in the plan and in point origins: its line,
    or its line and the repeat rounds it sits in."""
    return (line_no,) + tuple(rounds) if rounds else line_no
SOLID_WORDS = ("revolve", "extrude", "sweep", "loft", "surface", "translate", "rotate", "scale",
               "array", "smooth", "bevel", "at", "mirror", "displace", "relax", "drape",
               "color", "roughness", "metal")
LOOK_WORDS = ("color", "roughness", "metal")     # how a part looks; they don't change its shape

# How finely to cut curves when no count is given: the most a facet may stray from the
# true curve, as a fraction of the whole shape's size. `classic` is the old fixed counts.
DETAIL_PRESETS = {"draft": 0.003, "normal": 0.001, "fine": 0.0003}
CLASSIC = {"segments": 48, "arc": 12, "curve": 24, "path": 32}
DRAFT = {"segments": 8, "arc": 2, "curve": 8, "path": 8, "round": 2, "spline": 8, "around": 8, "along": 4}

# Edge sets a bevel can pick by name, besides the names given with `as` and part names.
SELECTORS = {
    "all": "every sharp edge (the same as giving no name)",
    "sharp": "every edge where the surface really turns",
    "vertical": "sharp edges running up and down (along Z)",
    "horizontal": "sharp edges lying flat (across Z)",
    "top": "sharp edges around faces that look up",
    "bottom": "sharp edges around faces that look down",
    "convex": "outside corners",
    "concave": "inside corners",
    "cap": "the edges around flat ends of adding parts (an extrude, sweep, loft or part turn)",
    "cut": "the rims a subtract or intersect left behind",
    "join": "the seams where two adding parts meet",
}
AFTER_BOOLEANS = {"cut", "join"}


def split_args(text, keywords=()):
    """Split `0.1, 0.02 radius 0.014` into ["0.1", "0.02"], {"radius": "0.014"}.

    Also handles `x = a * t  y = b`. Only the names in `keywords` start a keyword, so
    a variable of the same name inside an expression is left alone.
    """
    text = text.strip()
    if not text:
        return [], {}
    wanted = {k.lower() for k in keywords}
    if not wanted:
        return [p.strip() for p in _top_level_split(text)], {}

    # A word only starts a keyword if it is outside brackets, is not the first token of
    # the previous keyword's value, and does not follow an operator. That last rule is
    # what keeps `turns (length - thick) / pitch` reading `pitch` as a variable, while
    # `pitch pitch` still reads as "the keyword, then a parameter of the same name".
    found, depth, skip_to, ignore_at = [], 0, 0, -1
    for match in re.finditer(r"[()]|[A-Za-z_]\w*", text):
        token = match.group(0)
        if token == "(":
            depth += 1
            continue
        if token == ")":
            depth -= 1
            continue
        if match.start() == ignore_at:
            ignore_at = -1
            continue
        before = text[:match.start()].rstrip()
        if depth or match.start() < skip_to or token.lower() not in wanted \
                or (before and before[-1] in "+-*/%,=("):
            continue
        word = token.lower()
        after = text[match.end():]
        equals = re.match(r"\s*=\s*", after)
        value_start = match.end() + (equals.end() if equals else 0)
        if word in SINGLE_WORD:
            single = re.match(r"\s*(\S+)", text[value_start:])
            if not single:
                continue
            found.append((match.start(), word, single.group(1).strip(",")))
            skip_to = value_start + single.end()
        else:
            found.append((match.start(), word, value_start))     # end filled in below
            lead = re.match(r"\s*", text[value_start:])
            ignore_at = value_start + lead.end()                 # the value's first token

    named, ends = {}, [f[0] for f in found[1:]] + [len(text)]
    for (start, word, value), end in zip(found, ends):
        if isinstance(value, str):
            named[word] = value
        else:
            named[word] = text[value:end].strip().rstrip(",").strip()
    head = text[:found[0][0]].strip().rstrip(",") if found else text
    positional = [p.strip() for p in _top_level_split(head)] if head else []   # `atan2(a, b), 0` is two
    return positional, named


def _groups(text):
    """`(1, 2, 3), (a, sin(b), c)` -> [["1", "2", "3"], ["a", "sin(b)", "c"]]; a bare
    `1, 2, 3` is one group. Commas inside a function's brackets stay with it."""
    groups, depth, start, current, inside = [], 0, 0, [], False
    text = text.strip()
    if "(" not in text or not text.startswith("("):
        return [[p.strip() for p in _top_level_split(text)]] if text else []
    for i, ch in enumerate(text):
        if ch == "(":
            depth += 1
            if depth == 1:
                start, current, inside = i + 1, [], True
                continue
        elif ch == ")":
            depth -= 1
            if depth == 0 and inside:
                current.append(text[start:i].strip())
                groups.append(current)
                inside = False
                continue
        elif ch == "," and depth == 1:
            current.append(text[start:i].strip())
            start = i + 1
    if depth != 0:
        raise ExprError("the brackets don't match")
    return groups


def _top_level_split(text):
    out, depth, start = [], 0, 0
    for i, ch in enumerate(text):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == "," and depth == 0:
            out.append(text[start:i])
            start = i + 1
    out.append(text[start:])
    return [p for p in out if p.strip()]


class Part:
    """One piece of a shape: its solid, how it combines, and any bevels asked for.

    `bevels` is every bevel the part asks for, in order; `bevel` is the first (or None),
    as it was when a part could only have one."""

    __slots__ = ("name", "mode", "solid", "bevels", "detail", "base", "look")

    def __init__(self, name, mode, solid, bevel=None, detail=None, base=None, look=None):
        self.name, self.mode, self.solid = name, mode, solid
        # How the part looks, as written: {"color": [r, g, b], "roughness": .., "metal": ..},
        # each a piece of maths that may use x, y and z, with "scope": the values to work it
        # out with. Empty when the shape doesn't say.
        self.look = dict(look or {})
        # For baking (build_parts(displace="map")): the displacements to draw into a map,
        # [(maths of x, y, z; the parts its distance() calls measure; the values in scope)],
        # and the solid as it was before them, vertex for vertex the same as `solid`.
        self.detail = list(detail or [])
        self.base = base
        self.bevels = list(bevel) if isinstance(bevel, (list, tuple)) else ([bevel] if bevel else [])

    @property
    def bevel(self):
        return self.bevels[0] if self.bevels else None

    def __repr__(self):
        return f"Part({self.name!r}, {self.mode}, {self.solid})"


class _Resolution:
    """How finely each curve, arc and revolve without a count gets cut.

    `plan` mode works the counts out from the tolerance and records them by line;
    `use` mode reads them back, so a shape keeps its topology as sliders move;
    `draft` mode is coarse, just to measure how big the shape is."""

    def __init__(self, mode, tolerance, plan=None):
        self.mode, self.tolerance = mode, tolerance
        self.plan = plan if plan is not None else {}
        self.notes = []          # (line, message) worth telling whoever wrote it
        self.chosen = []         # (line, what, count) picked automatically

    def lookup(self, line_no, kind):
        if self.mode == "draft":
            return DRAFT[kind] if kind not in ("curve", "path", "spline") else np.linspace(0, 1, DRAFT[kind] + 1)
        if self.mode == "use" and line_no in self.plan:
            return self.plan[line_no]
        return None

    def record(self, line_no, kind, value):
        if self.mode != "plan":
            return
        self.plan[line_no] = value
        count = len(value) - 1 if isinstance(value, np.ndarray) else int(value)
        self.chosen.append((line_no, kind, count))

    def note(self, line_no, message):
        if self.mode == "plan":
            self.notes.append((line_no, message))


class Shape:
    """A parsed shape: its sliders, worked-out values, parts, and what to do at the end."""

    def __init__(self, params, parts, finish=None, lets=None, detail=None, defs=None):
        self.params = params            # [(name, default, min, max)]
        self.parts = parts              # [(name, mode, [operations])]
        self.finish = finish or []      # operations applied to the joined result
        self.lets = lets or []          # [(name, expression, line)]
        self.detail = detail            # (text, line) or None for `normal`
        self.defs = defs or {}          # name -> ([inputs], body tree, body text, line)
        self._cache = None
        self.info = {}

    def values(self, overrides=None):
        scope = {name: default for name, default, _lo, _hi in self.params}
        if self.defs:
            scope["_defs"] = {n: (d[0], d[1], d[2]) for n, d in self.defs.items()}
        for key, value in (overrides or {}).items():
            if key in scope:
                scope[key] = float(value)
        for name, source, line_no in self.lets:
            try:
                scope[name] = number(source, scope, name=name)
            except ExprError as exc:
                _fail(line_no, str(exc))
        return scope

    # -- resolution -------------------------------------------------------------------
    def tolerance(self):
        """(tolerance in metres or None for classic counts, how it was arrived at)."""
        return self._resolution()[1], self._resolution()[3]

    def _detail(self):
        if self.detail is None:
            return "relative", DETAIL_PRESETS["normal"], "normal"
        text, line_no = self.detail
        word = text.strip().lower()
        if word == "classic":
            return "classic", None, "classic"
        if word in DETAIL_PRESETS:
            return "relative", DETAIL_PRESETS[word], word
        try:
            value = number(text, self.values(), name="detail")
        except ExprError as exc:
            _fail(line_no, str(exc))
        if value <= 0:
            _fail(line_no, "detail is the most a facet may stray from the true curve, in metres; "
                           "it has to be above 0 (or say draft, normal, fine or classic)")
        return "absolute", value, f"{value:g} m"

    def _resolution(self):
        """Worked out once, at the defaults: (plan, tolerance, parts at defaults, how)."""
        if self._cache is not None:
            return self._cache
        kind, value, label = self._detail()
        scope = self.values()
        if kind == "classic":
            parts = _build_all(self.parts, scope, None)
            self._cache = ({}, None, parts, label, [], [])
            return self._cache
        if kind == "relative":
            draft = _Resolution("draft", None)
            lo, hi = np.full(3, np.inf), np.full(3, -np.inf)
            for part in _build_all(self.parts, scope, draft):
                solid = part.solid
                if len(solid.verts):
                    lo = np.minimum(lo, solid.verts.min(axis=0))
                    hi = np.maximum(hi, solid.verts.max(axis=0))
            size = float((hi - lo).max()) if np.isfinite(lo).all() else 1.0
            tolerance = value * (size or 1.0)
            label = f"{label} ({tolerance * 1000:.3g} mm on a {size:.3g} m shape)"
        else:
            tolerance = value
        res = _Resolution("plan", tolerance)
        parts = _build_all(self.parts, scope, res)
        self._cache = (res.plan, tolerance, parts, label, res.chosen, res.notes)
        return self._cache

    def build_parts(self, overrides=None, displace="geometry", refine=0):
        """Every part as a Part. Booleans and bevels are described, not applied:
        `export.build` (or `csg.combine`) applies the booleans.

        displace="map" builds a light version for baking. Each `displace` still moves the
        vertices, so the outline is right, but its `refine` is cut down to `refine` (none by
        default), so there are far fewer faces. What those faces are too coarse to show is
        noted on the part (`Part.detail`, `Part.base`) for a normal map to carry.
        A part that is moved, copied or draped after its displace is built in full instead."""
        if displace not in ("geometry", "map"):
            raise ShapeError(f"displace is 'geometry' or 'map', not {displace!r}")
        plan, tolerance, at_defaults, label, chosen, notes = self._resolution()
        self.info = {"detail": label, "tolerance": tolerance, "chosen": chosen, "notes": notes}
        defaults = {name: default for name, default, _lo, _hi in self.params}
        if displace == "map":
            res = _Resolution("use", tolerance, plan) if tolerance is not None else None
            return _build_all(self.parts, self.values(overrides), res, hold=max(0, int(refine)))
        if not overrides or all(abs(float(overrides.get(k, v)) - v) < 1e-15 for k, v in defaults.items()):
            return [Part(p.name, p.mode, p.solid.copy(), list(p.bevels), look=p.look) for p in at_defaults]
        scope = self.values(overrides)
        res = _Resolution("use", tolerance, plan) if tolerance is not None else None
        return _build_all(self.parts, scope, res)

    def finish_options(self, overrides=None):
        """What to do once the parts are combined: bevels, smooth."""
        scope = self.values(overrides)
        options = {"bevels": []}
        allowed = set(SELECTORS) | self.tag_names() | {name for name, _m, _o in self.parts}
        for word, rest, line_no in self.finish:
            if word == "bevel":
                bevel = _bevel_options(rest, scope, line_no)
                _check_selectors(bevel, allowed)
                options["bevels"].append(bevel)
            elif word == "smooth":
                options["smooth"] = True
            elif word == "normals":
                options["normals"] = rest.strip().lower()
        if options["bevels"]:
            options["bevel"] = options["bevels"][0]
        else:
            del options["bevels"]
        return options

    def tag_names(self):
        """Edge names given with `as` anywhere in the shape."""
        names = set()
        for _n, _m, ops in self.parts:
            for word, rest, _line in ops:
                if word == "profile":
                    for _w, r, _l in rest:
                        found = re.search(r"\bas\s+([A-Za-z_]\w*)", r)
                        if found:
                            names.add(found.group(1))
        return names

    def build(self, overrides=None):
        """The whole shape as one solid, joining the parts.

        This only puts the parts side by side: a part that subtracts or intersects is
        joined in like the rest. `export.build` applies the booleans.
        """
        return solids.join([p.solid for p in self.build_parts(overrides)])


RESERVED = ("t", "pi", "tau", "e")


def parse(source):
    """Text -> Shape. Raises ShapeError with a line number."""
    params, parts, finish, lets = [], [], [], []
    defs = {}
    detail = None
    current = None                       # (name, mode, [ops])
    block = None                         # the profile or path being written into
    in_finish = False
    seen = set()
    repeats = []                         # open `repeat` lines: (indent, Repeat)

    for line_no, raw in enumerate(source.splitlines(), 1):
        line = raw.split("#")[0].rstrip()
        if not line.strip():
            continue
        word, rest = tokenise(line)
        indent = len(line) - len(line.lstrip())
        while repeats and indent <= repeats[-1][0]:
            repeats.pop()
        if repeats and word not in REPEAT_WORDS:
            _fail(line_no, f"'{word}' can't be repeated: inside a repeat go move, line, arc, curve, "
                           "follow, spline and more repeats")

        if word == "finish":
            in_finish = True
            block = None
            continue

        if in_finish:
            if word in ("bevel", "smooth", "normals"):
                if word == "normals" and rest.strip().lower() not in ("weighted", "smooth"):
                    _fail(line_no, "normals takes `weighted` (the default: flat faces stay flat next "
                                   "to bevels) or `smooth` (plain averaged normals)")
                finish.append((word, rest, line_no))
                continue
            _fail(line_no, f"after `finish` only bevel, smooth and normals make sense, not '{word}'")

        if word == "param":
            bits = rest.split()
            if not bits:
                _fail(line_no, "param needs a name and a default, e.g. `param height 0.3`")
            name = bits[0]
            if not re.match(r"^[a-zA-Z_]\w*$", name):
                _fail(line_no, f"'{name}' is not a usable name")
            if name in seen:
                _fail(line_no, f"'{name}' is declared twice")
            if name in RESERVED:
                _fail(line_no, f"'{name}' is reserved")
            seen.add(name)
            try:
                default = number(bits[1], name=name) if len(bits) > 1 else 1.0
                lo = number(bits[2], name=name) if len(bits) > 3 else min(0.0, default)
                hi = number(bits[3], name=name) if len(bits) > 3 else max(1.0, default * 2 or 1.0)
            except ExprError as exc:
                _fail(line_no, str(exc))
            params.append((name, default, lo, hi))
            continue

        if word == "let":
            found = re.match(r"^\s*([A-Za-z_]\w*)\s*=\s*(.+)$", rest)
            if not found:
                _fail(line_no, "let gives a name to some maths: `let rim = radius * 0.9`")
            name, expression = found.group(1), found.group(2).strip()
            if name in seen:
                _fail(line_no, f"'{name}' is declared twice")
            if name in RESERVED or name in FUNCTIONS:
                _fail(line_no, f"'{name}' is reserved")
            seen.add(name)
            lets.append((name, expression, line_no))
            continue

        if word == "def":
            try:
                name, inputs, body, text = parse_def(rest)
            except ExprError as exc:
                _fail(line_no, str(exc))
            if name in seen or name in defs:
                _fail(line_no, f"'{name}' is declared twice")
            if name in RESERVED:
                _fail(line_no, f"'{name}' is reserved")
            defs[name] = (inputs, body, text, line_no)
            continue

        if word == "detail":
            if not rest.strip():
                _fail(line_no, "detail takes draft, normal, fine, classic, or a tolerance in metres")
            detail = (rest.strip(), line_no)
            continue

        if word == "part":
            bits = rest.split()
            mode = "add"
            if bits and bits[-1].lower() in PART_MODES:
                mode = bits.pop().lower()
            name = " ".join(bits) or f"part{len(parts) + 1}"
            current = (name, mode, [])
            parts.append(current)
            block = None
            continue

        if current is None:              # everything before the first `part` is one unnamed part
            current = ("shape", "add", [])
            parts.append(current)

        if word in ("profile", "path"):
            block = (word, [])
            repeats = []
            current[2].append((word, block[1], line_no))
            flag = rest.strip().lower()
            if flag == "keep" and word == "profile":
                block[1].append(("keep", "", line_no))
            elif flag:
                _fail(line_no, f"'{word}' takes nothing after it" +
                      (" except `keep`" if word == "profile" else ""))
            continue

        if word in PROFILE_WORDS or word in PATH_WORDS:
            if block is None:
                _fail(line_no, f"'{word}' belongs inside a `profile` or `path` block")
            allowed = PROFILE_WORDS if block[0] == "profile" else PATH_WORDS
            if word not in allowed:
                _fail(line_no, f"'{word}' can't be used inside a `{block[0]}` block")
            into = repeats[-1][1].body if repeats else block[1]
            if word == "repeat":
                repeat_header(rest, line_no)
                rest = Repeat(rest)
                rest.body = []
                repeats.append((indent, rest))
            into.append((word, rest, line_no))
            continue

        if word in SOLID_WORDS:
            current[2].append((word, rest, line_no))
            block = None
            continue

        _fail(line_no, f"'{word}' is not a shape command. Try: param, let, def, detail, part, finish, "
                       "profile, path, " + ", ".join(sorted(set(PROFILE_WORDS + PATH_WORDS + SOLID_WORDS))))

    if not parts:
        raise ShapeError("nothing to build: describe a profile and a revolve or extrude")
    clash = sorted(set(defs) & seen)
    if clash:
        _fail(defs[clash[0]][3], f"'{clash[0]}' is both a def and a param or let")
    return Shape(params, parts, finish, lets, detail, defs)


def _vector(positional, named, scope, default=(0.0, 0.0, 0.0), line_no=0):
    """Three numbers from `x, y, z` (or one positional number meaning all three, as in
    `scale 2`), or from named components (`rotate x 90`, `translate y 1 z 2`), where the
    ones left out keep `default` (0 for moves and turns, 1 for scale)."""
    if positional:
        if len(positional) == 1:
            v = number(positional[0], scope, name="value")
            return (v, v, v)
        if len(positional) != 3:
            _fail(line_no, f"expected three numbers, got {len(positional)}")
        return tuple(number(b, scope, name="value") for b in positional)
    if not any(named.get(k) is not None for k in ("x", "y", "z")):
        return tuple(default)
    return tuple(number(named[k], scope, name=k) if named.get(k) is not None else float(d)
                 for k, d in zip(("x", "y", "z"), default))


def _check_selectors(bevel, allowed):
    unknown = [s for s in bevel["select"] if s not in allowed]
    if unknown:
        names = sorted(allowed - {"all"})
        _fail(bevel["line"], f"no edges are called '{unknown[0]}'. A bevel can pick: " + ", ".join(names))


def _bevel_options(rest, scope, line_no):
    """`bevel [names...] width [segments n] [shape s] [angle a]`. Leading words that are
    not names in scope pick which edges (by `as` name, part name or a SELECTORS word);
    with none, every sharp edge is bevelled, as before."""
    positional, named = split_args(rest, KEYWORDS["bevel"])
    head = positional[0] if positional else ""
    if len(positional) > 1:
        head = ", ".join(positional)
    select = []
    while True:
        found = re.match(r"^\s*([A-Za-z_]\w*)\b(.*)$", head)
        if not found:
            break
        token, remainder = found.group(1), found.group(2)
        if token in scope or token in FUNCTIONS or token in CONSTANTS or token == "t" \
                or remainder.lstrip().startswith(("(", "*", "/", "+", "-", "%")):
            break
        select.append(token)
        head = remainder
    width = head.strip() or named.get("width")
    if not width:
        _fail(line_no, "bevel needs a width, e.g. `bevel 0.002 segments 2` or `bevel vertical 0.002`")
    try:
        return {"width": number(width, scope, "bevel width"),
                "segments": integer(named.get("segments", 2), scope, "segments", 1, 64),
                "shape": number(named.get("shape", 0.5), scope, "shape"),
                "angle": number(named.get("angle", 30.0), scope, "angle"),
                "select": [s for s in select if s != "all"],
                "line": line_no,
                # the maths as written, so Geometry Nodes can follow sliders
                "texts": {"width": str(width), "segments": str(named.get("segments", 2)),
                          "shape": str(named.get("shape", 0.5)), "angle": str(named.get("angle", 30.0))}}
    except ShapeError:
        raise
    except ExprError as exc:
        _fail(line_no, str(exc))


PATH_KEYWORDS = dict(KEYWORDS, line=("steps",))     # a path's straight run can be divided


def _build_path(ops, scope, res=None, share=0.5):
    path = solids.Path()
    tolerance = None if res is None or res.tolerance is None else res.tolerance * share

    def curve_of(xe, ye, ze, named, scope, key, steps_default):
        if "steps" in named or res is None:
            path.curve(xe, ye, ze, steps=integer(named.get("steps", steps_default), scope, "steps", 1, 8192),
                       scope=scope)
        else:
            path.curve(xe, ye, ze, steps=None, scope=scope, t=res.lookup(key, "path"), tolerance=tolerance)
            res.record(key, "path curve", path.chosen)

    def run(ops, scope, rounds):
        for word, rest, line_no in ops:
            key = _key(line_no, rounds)
            if word == "repeat":
                var, count = repeat_header(rest, line_no)
                try:
                    times = integer(count, scope, "repeat count", 0, 4096)
                except ExprError as exc:
                    _fail(line_no, str(exc))
                for i in range(times):
                    run(rest.body, dict(scope, **{var: float(i)}), tuple(rounds) + (i,))
                continue
            positional, named = split_args(rest, PATH_KEYWORDS.get(word, ()))
            try:
                if word in ("move", "line"):
                    if len(positional) != 3:
                        _fail(line_no, f"inside a path, '{word}' needs three numbers: `{word} x, y, z`")
                    x, y, z = (number(v, scope, name=word) for v in positional)
                    if word == "move":
                        path.move(x, y, z)
                    else:
                        path.line(x, y, z, steps=integer(named.get("steps", 1), scope, "steps", 1, 4096))
                elif word == "curve":
                    missing = [k for k in ("x", "y", "z") if k not in named]
                    if missing:
                        _fail(line_no, "a path curve needs x, y and z, e.g. "
                                       "`curve x = cos(t*tau)  y = sin(t*tau)  z = t  steps 64`")
                    curve_of(named["x"], named["y"], named["z"], named, scope, key, CLASSIC["path"])
                elif word == "follow":
                    call = follow_call(positional, named, line_no)
                    curve_of(f"({call})[0]", f"({call})[1]", f"({call})[2]", named, scope, key, CLASSIC["path"])
                elif word == "spline":
                    points = spline_points(positional, line_no, scope, 3)
                    if "steps" in named or res is None:
                        path.spline(points, steps=integer(named.get("steps", CLASSIC["path"]), scope, "steps", 1, 8192))
                    else:
                        path.spline(points, steps=None, t=res.lookup(key, "spline"), tolerance=tolerance)
                        res.record(key, "spline", path.chosen)
                elif word == "helix":
                    for need in ("radius", "pitch", "turns"):
                        if need not in named:
                            _fail(line_no, "helix needs radius, pitch and turns, e.g. "
                                           "`helix radius 0.02 pitch 0.006 turns 5`")
                    path.helix(number(named["radius"], scope, "radius"),
                               number(named["pitch"], scope, "pitch"),
                               number(named["turns"], scope, "turns"),
                               steps=integer(named["steps"], scope, "steps", 2, 20000) if "steps" in named else None,
                               start=number(named.get("start", 0.0), scope, "start"))
            except ShapeError:
                raise
            except ExprError as exc:
                _fail(line_no, str(exc))

    run(ops, scope, ())
    return path


def _point_name(named, line_no):
    name = named.get("as")
    if name is None:
        return None
    if not re.match(r"^[A-Za-z_]\w*$", name):
        _fail(line_no, f"'{name}' can't name an edge: use letters, digits and _")
    if name in SELECTORS:
        _fail(line_no, f"'{name}' already means {SELECTORS[name]}; pick another name")
    return name


def _build_profile(ops, scope, res=None, share=1.0):
    """`share` is the part of the tolerance this profile may use: a curved profile that is
    then spun or swept shares the budget with the spin, so the two errors can't add up to
    more than `detail` allows."""
    p = solids.Profile()
    tolerance = None if res is None or res.tolerance is None else res.tolerance * share

    def round_steps(line, radius, angle):
        if res is None:
            return None                     # classic: 6 pieces per quarter turn
        key = ("round", line)
        steps = res.lookup(key, "round")
        if steps is None:
            steps = solids.circle_steps(radius, angle, tolerance)
        res.record(key, "round", steps)
        return steps

    def corners(profile, line):
        try:
            return profile.apply_corners(round_steps)
        except ShapeError:
            raise
        except ExprError as exc:
            text = str(exc)
            if text.startswith("line "):
                raise ShapeError(text) from None
            _fail(line, text)

    def curve_of(x_expr, y_expr, named, scope, line_no, key):
        if "steps" in named or res is None:
            p.curve(x_expr, y_expr,
                    steps=integer(named.get("steps", CLASSIC["curve"]), scope, "steps", 1, 4096),
                    scope=scope, name=_point_name(named, line_no))
        else:
            p.curve(x_expr, y_expr, steps=None, scope=scope,
                    name=_point_name(named, line_no), t=res.lookup(key, "curve"),
                    tolerance=tolerance)
            res.record(key, "curve", p.chosen)

    def run(ops, scope, rounds):
        nonlocal p
        for word, rest, line_no in ops:
            if word == "keep":
                p.keep = True
                continue
            key = _key(line_no, rounds)
            p.op = key                       # so every point knows which line made it
            if word == "repeat":
                var, count = repeat_header(rest, line_no)
                try:
                    times = integer(count, scope, "repeat count", 0, 4096)
                except ExprError as exc:
                    _fail(line_no, str(exc))
                for i in range(times):
                    run(rest.body, dict(scope, **{var: float(i)}), tuple(rounds) + (i,))
                continue
            positional, named = split_args(rest, KEYWORDS.get(word, ()))
            try:
                if word == "shell":
                    value = positional[0] if positional else named.get("thickness")
                    if value is None:
                        _fail(line_no, "shell needs a thickness, e.g. `shell 0.004`")
                    p = solids.shell(corners(p, line_no), number(value, scope, "thickness"))
                elif word == "close":
                    p.close()
                elif word in ("move", "line"):
                    if len(positional) != 2:
                        _fail(line_no, f"'{word}' needs two numbers: `{word} x, y`")
                    x, y = (number(v, scope, name=word) for v in positional)
                    corner = None
                    for kind in ("round", "chamfer"):
                        if named.get(kind) is not None:
                            if corner is not None:
                                _fail(line_no, "a corner can be rounded or chamfered, not both")
                            corner = (kind, number(named[kind], scope, kind), key)
                    (p.move if word == "move" else p.line)(x, y, name=_point_name(named, line_no), corner=corner)
                elif word == "arc":
                    if len(positional) != 2:
                        _fail(line_no, "'arc' needs `arc x, y radius r`")
                    if "radius" not in named:
                        _fail(line_no, "'arc' needs a radius, e.g. `arc 0.1, 0.02 radius 0.014`")
                    x, y = (number(v, scope, name="arc") for v in positional)
                    if "steps" in named or res is None:
                        steps = integer(named.get("steps", CLASSIC["arc"]), scope, "steps", 2, 4096)
                    else:
                        steps = res.lookup(key, "arc")
                    p.arc(x, y, number(named["radius"], scope, name="radius"), steps=steps,
                          clockwise=str(named.get("clockwise", "")).lower() in ("1", "true", "yes"),
                          name=_point_name(named, line_no), tolerance=tolerance)
                    if res is not None and "steps" not in named:
                        res.record(key, "arc", p.chosen)
                elif word == "curve":
                    if "x" not in named or "y" not in named:
                        _fail(line_no, "'curve' needs x and y, e.g. `curve x = r*t  y = h*t  steps 24`")
                    curve_of(named["x"], named["y"], named, scope, line_no, key)
                elif word == "follow":
                    call = follow_call(positional, named, line_no)
                    curve_of(f"({call})[0]", f"({call})[1]", named, scope, line_no, key)
                elif word == "spline":
                    points = spline_points(positional, line_no, scope, 2)
                    if "steps" in named or res is None:
                        p.spline(points, steps=integer(named.get("steps", CLASSIC["curve"]), scope, "steps", 1, 4096),
                                 name=_point_name(named, line_no))
                    else:
                        p.spline(points, steps=None, name=_point_name(named, line_no),
                                 t=res.lookup(key, "spline"), tolerance=tolerance)
                        res.record(key, "spline", p.chosen)
            except ShapeError:
                raise
            except ExprError as exc:
                _fail(line_no, str(exc))

    run(ops, scope, ())
    return corners(p, ops[-1][2] if ops else 0)


def follow_call(positional, named, line_no):
    """`follow rim [from a to b]` -> the call to make for each t: rim(a + (b - a) * t). With
    the call written out (`follow ring(0.05, t)`), t runs 0 to 1 as written."""
    if not positional:
        _fail(line_no, "follow needs a def to walk along: `follow rim` (with `def rim(t) = (x, y)`)")
    text = ", ".join(positional).strip()
    if re.match(r"^[A-Za-z_]\w*$", text):
        lo, hi = named.get("from", "0"), named.get("to", "1")
        return f"{text}(({lo}) + (({hi}) - ({lo})) * t)"
    if named.get("from") is not None or named.get("to") is not None:
        _fail(line_no, "from and to go with a plain name (`follow rim from 0 to 0.5`); a call written "
                       "out takes t from 0 to 1")
    return text


def spline_points(positional, line_no, scope, dims):
    """`(x, y), (x, y), ...` -> numbers."""
    groups = _groups(", ".join(positional)) if positional else []
    if not groups or any(len(g) != dims for g in groups) or not all(str(p).strip().startswith("(")
                                                                   for p in positional):
        coords = "x, y" if dims == 2 else "x, y, z"
        _fail(line_no, f"spline goes through points written ({coords}): `spline ({coords}), ({coords})`")
    return [tuple(number(v, scope, name="spline point") for v in g) for g in groups]


def surface_call(positional, line_no):
    """`surface hull` -> hull(u, v); a call written out (`surface hull(0.3, u, v)`) as written."""
    if not positional:
        _fail(line_no, "surface needs a def of u (around) and v (along) giving a point: "
                       "`def hull(u, v) = (x, y, z)` then `surface hull`")
    text = ", ".join(positional).strip()
    return f"{text}(u, v)" if re.match(r"^[A-Za-z_]\w*$", text) else text


def surface_setup(positional, named, scope, res, line_no):
    """(the call as maths, columns_at(u, v) for the current values, the planned shape, cap?)"""
    call = surface_call(positional, line_no)
    exprs = [f"({call})[{k}]" for k in range(3)]

    def columns_at(u, v):
        names = dict(scope)
        names["u"], names["v"] = u, v
        return np.stack([np.broadcast_to(np.asarray(evaluate(e, names), float), u.shape) for e in exprs], axis=-1)

    given = {k: integer(named[k], scope, k, 1, 4096) for k in ("around", "along") if k in named}
    key = ("surface", line_no)
    shape = res.lookup(key, "surface") if res is not None and res.mode == "use" else None
    if shape is None:
        tolerance = None if res is None or res.tolerance is None else res.tolerance
        if res is not None and res.mode == "draft":
            given = {"around": given.get("around", DRAFT["around"]), "along": given.get("along", DRAFT["along"])}
        shape = solids.surface_shape(columns_at, tolerance, given.get("around"), given.get("along"))
        if res is not None and res.mode == "plan":
            res.plan[key] = shape
            for k in ("around", "along"):
                if k not in given:
                    res.chosen.append((line_no, k, shape[k]))
    # a count written out follows its sliders; one worked out from `detail` stays as planned
    shape = dict(shape)
    for k, closed in (("around", "closed_u"), ("along", "closed_v")):
        if k in given:
            shape[k] = max(3 if shape[closed] else 1, given[k])
    cap = str(named.get("cap", "yes")).lower() not in ("0", "no", "false")
    return call, columns_at, shape, cap


def _build_surface(positional, named, scope, res, line_no):
    _call, columns_at, shape, cap = surface_setup(positional, named, scope, res, line_no)
    pts, us, vs = solids.surface_points(columns_at, shape["around"], shape["along"],
                                        shape["closed_u"], shape["closed_v"])
    return solids.surface(pts, us, vs, shape["closed_u"], shape["closed_v"], cap=cap)


def _curved(ops):
    """Does a profile have arcs or curves (at any depth of repeats)? Then a spin shares its tolerance."""
    return any(w in ("arc", "curve", "follow", "spline") or (w == "repeat" and _curved(r.body))
               for w, r, _l in ops)


def _build_all(parts, scope, res, hold=None):
    """Every part in order; a part's maths can measure the distance to one built before it.
    With `hold` (how much `refine` to keep), each part is built light, for baking."""
    built, others = [], {}
    for n, m, ops in parts:
        look = {}
        if hold is None:
            part = Part(n, m, *_build_part(n, m, ops, scope, res, others, look=look), look=look)
        else:
            held = {"refine": hold, "detail": [], "base": None, "moved": False}
            solid, bevels = _build_part(n, m, ops, scope, res, others, held, look=look)
            if held["moved"]:                        # can't be followed vertex for vertex: build it whole
                solid, bevels = _build_part(n, m, ops, scope, res, others)
                held["detail"], held["base"] = [], None
            part = Part(n, m, solid, bevels, detail=held["detail"], base=held["base"], look=look)
        built.append(part)
        others[n] = part.solid
    return built


DISTANCE_CALL = re.compile(r"\b(signed_distance|distance)\s*\(\s*([A-Za-z_]\w*)\s*\)")


def displace_maths(text, others, line_no):
    """`distance(handle)` and `signed_distance(handle)` in displace maths -> a name for the
    per-vertex values, and what they need: [(kind, part name), ...] with kind "distance" or
    "signed_distance". Only parts written above this one can be measured. `others` only has
    to know the names (a host that builds parts its own way passes its own mapping)."""
    needed = []

    def swap(match):
        kind, name = match.group(1), match.group(2)
        if name not in others:
            _fail(line_no, f"{kind}({name}): there is no part called '{name}' above this one "
                           "(a part can measure the distance to parts written before it)")
        if (kind, name) not in needed:
            needed.append((kind, name))
        return f"_{kind}_{name}"
    text = DISTANCE_CALL.sub(swap, text)
    if re.search(r"\b(signed_)?distance\s*\(", text):
        _fail(line_no, "distance takes the name of a part: `distance(handle)`")
    return text, needed


def measured(needed, points, others):
    """The values `displace_maths` named, at these points: {"_distance_handle": array, ...}."""
    measure = {"distance": solids.distance_to, "signed_distance": solids.signed_distance_to}
    return {f"_{kind}_{name}": measure[kind](points, others[name]) for kind, name in needed}


def _displace(solid, positional, named, scope, others, line_no):
    if not positional:
        _fail(line_no, "displace needs an amount, as maths of x, y and z: "
                       "`displace 0.002 * noise(x * 40, y * 40, z * 40)`")
    text, needed = displace_maths(", ".join(positional), others, line_no)
    for kind, name in needed:
        if kind == "signed_distance" and not solids.is_closed(others[name]):
            _fail(line_no, f"signed_distance({name}): '{name}' is open, so it has no inside; "
                           f"use distance({name})")
    if "refine" in named:
        solid = solids.subdivide(solid, integer(named["refine"], scope, "refine", 0, 6))
    v = np.asarray(solid.verts, np.float64)
    names = dict(scope)
    names["x"], names["y"], names["z"] = v[:, 0], v[:, 1], v[:, 2]
    names.update(measured(needed, v, others))
    amounts = np.broadcast_to(np.asarray(evaluate(text, names), float), (len(v),))
    return solids.displace(solid, amounts)


def _relax(solid, positional, named, scope, line_no):
    if not positional:
        _fail(line_no, "relax needs how many rounds: `relax 10`, or `relax 10 strength 0.5`")
    rounds = integer(positional[0], scope, "rounds", 0, 1000)
    keep = str(named.get("keep", "")).strip().lower()
    if "keep" in named and keep != "size":
        _fail(line_no, f"relax keep {keep}: the only thing relax can keep is `size`: `relax 10 keep size`")
    weights = 1.0
    if "strength" in named:
        v = np.asarray(solid.verts, np.float64)
        names = dict(scope)
        names["x"], names["y"], names["z"] = v[:, 0], v[:, 1], v[:, 2]
        weights = evaluate(named["strength"], names)
    return solids.relax(solid, rounds, weights, keep_size=bool(keep))


def drape_targets(named, others, line_no):
    """The names after `onto`: one part, or several with commas between them."""
    names = [n.strip() for n in str(named.get("onto", "")).split(",")]
    if not all(re.fullmatch(r"[A-Za-z_]\w*", n) for n in names):
        _fail(line_no, "drape needs something to lie on: `drape onto table`, or `drape onto table, ball`")
    for name in names:
        if name not in others:
            _fail(line_no, f"drape onto {name}: there is no part called '{name}' above this one "
                           "(a part can only lie on parts written before it)")
    return list(dict.fromkeys(names))


def _drape(solid, named, scope, others, line_no):
    target = [others[name] for name in drape_targets(named, others, line_no)]
    rounds = integer(named.get("rounds", 20), scope, "rounds", 0, 1000)
    gap = number(named.get("gap", 0), scope, "gap")
    floor = number(named["floor"], scope, "floor") if "floor" in named else None
    return solids.drape(solid, target, rounds, gap, floor)


def _look(word, positional, scope, line_no):
    """`color r, g, b`, `roughness x` or `metal x`: the maths as written, checked once."""
    texts = [str(t).strip() for t in positional]
    if len(texts) != (3 if word == "color" else 1) or not all(texts):
        _fail(line_no, "color takes red, green and blue from 0 to 1: `color 0.8, 0.3, 0.1`" if word == "color"
              else f"{word} takes one number from 0 to 1: `{word} 0.4`")
    names = dict(scope)
    names["x"] = names["y"] = names["z"] = 0.0
    for text in texts:
        try:
            value = float(np.asarray(evaluate(text, names), float))
        except ExprError as exc:
            _fail(line_no, str(exc))
        if not math.isfinite(value):
            _fail(line_no, f"{word} came out as {value}: check the maths")
    return texts if word == "color" else texts[0]


def _build_part(name, mode, ops, scope, res=None, others=None, held=None, look=None):
    others = {} if others is None else others
    profiles = []
    path = None
    solid = None
    smooth_only = False
    bevels = []

    carried = any(w in ("revolve", "sweep", "loft") for w, _r, _l in ops)
    curved = False                         # does the newest profile have arcs or curves?
    for entry in ops:
        word, rest, line_no = entry
        if word == "profile":
            curved = _curved(rest)
            profile = _build_profile(rest, scope, res, share=0.5 if carried and curved else 1.0)
            profiles.append(profile)
            if res is not None and res.mode == "use":
                profile.planned_keep = res.plan.get(("keep", line_no))
            if res is not None and res.mode == "plan":
                try:
                    dropped = profile.finish_full()[3]
                    res.plan[("keep", line_no)] = list(profile.kept_idx)
                except ExprError:
                    dropped = 0
                if dropped:
                    res.note(line_no, f"part '{name}': {dropped} point{'s' if dropped != 1 else ''} "
                                      "on a straight line dropped (they would only add rings)")
            continue
        if word == "path":
            path = _build_path(rest, scope, res)
            continue
        profile = profiles[-1] if profiles else None
        positional, named = split_args(rest, KEYWORDS.get(word, ()))
        if word in LOOK_WORDS:
            if look is not None:
                look[word] = _look(word, positional, scope, line_no)
                look["scope"] = dict(scope)
            continue
        if held is not None and held["base"] is not None and word not in ("displace", "relax", "smooth", "bevel"):
            held["moved"] = True
        try:
            if word == "revolve":
                if profile is None:
                    _fail(line_no, "revolve needs a profile above it")
                degrees = number(named.get("degrees", named.get("angle", 360)), scope, "degrees")
                if "segments" in named or res is None:
                    segments = integer(named.get("segments", CLASSIC["segments"]), scope, "segments", 3, 4096)
                    if res is not None and res.mode == "plan":
                        want = solids.revolve_segments(profile.finish()[0], degrees, res.tolerance)
                        if segments > 2 * want and segments - want >= 16:
                            res.note(line_no, f"part '{name}': segments {segments} is more than this "
                                              f"size needs at this detail ({want} would do)")
                        elif segments * 2 < want:
                            res.note(line_no, f"part '{name}': segments {segments} will look faceted "
                                              f"at this detail ({want} would be smooth)")
                else:
                    segments = res.lookup(line_no, "segments")
                    if segments is None:
                        segments = solids.revolve_segments(profile.finish()[0], degrees,
                                                           res.tolerance * (0.5 if curved else 1.0))
                    res.record(line_no, "segments", segments)
                solid = solids.revolve(
                    profile, segments=segments, degrees=degrees,
                    axis=named.get("axis", "z"),
                    cap=str(named.get("cap", "yes")).lower() not in ("0", "no", "false"))
                profile = None
            elif word == "extrude":
                if profile is None:
                    _fail(line_no, "extrude needs a profile above it")
                depth = positional[0] if positional else named.get("depth", 1.0)
                rounding = number(named.get("round", 0.0), scope, "round")
                pieces = 4
                if rounding > 0 and res is not None:
                    key = ("round", line_no)
                    pieces = res.lookup(key, "round")
                    if pieces is None:
                        pieces = solids.circle_steps(rounding, math.pi / 2, res.tolerance)
                    res.record(key, "round", pieces)
                solid = solids.extrude(
                    profile,
                    depth=number(depth, scope, "depth"),
                    steps=integer(named.get("steps", 1), scope, "steps", 1, 4096),
                    axis=named.get("axis", "z"),
                    taper=number(named.get("taper", 1.0), scope, "taper"),
                    cap=str(named.get("cap", "yes")).lower() not in ("0", "no", "false"),
                    round=rounding, round_steps=pieces)
                profiles = []
            elif word == "surface":
                solid = _build_surface(positional, named, scope, res, line_no)
                profiles = []
            elif word == "sweep":
                if profile is None:
                    _fail(line_no, "sweep needs a profile above it")
                if path is None:
                    _fail(line_no, "sweep needs a `path` block saying where to carry the profile")
                solid = solids.sweep(
                    profile, path,
                    twist=number(named.get("twist", 0.0), scope, "twist"),
                    scale_end=number(named.get("scale", 1.0), scope, "scale"),
                    cap=str(named.get("cap", "yes")).lower() not in ("0", "no", "false"))
                profiles, path = [], None
            elif word == "loft":
                if len(profiles) < 2:
                    _fail(line_no, f"loft needs at least two profiles above it (found {len(profiles)})")
                solid = solids.loft(
                    profiles,
                    steps=integer(named.get("steps", 1), scope, "steps", 1, 512),
                    axis=named.get("axis", "z"),
                    cap=str(named.get("cap", "yes")).lower() not in ("0", "no", "false"))
                profiles = []
            elif word == "bevel":
                bevel = _bevel_options(rest, scope, line_no)
                late = [s for s in bevel["select"] if s in AFTER_BOOLEANS]
                if late:
                    _fail(line_no, f"'{late[0]}' edges only exist once parts are combined: "
                                   "put this bevel under `finish`")
                bevels.append(bevel)
            elif word in ("translate", "rotate", "scale"):
                if solid is None:
                    _fail(line_no, f"{word} needs something to act on")
                vec = _vector(positional, named, scope,
                              default=(1.0, 1.0, 1.0) if word == "scale" else (0.0, 0.0, 0.0),
                              line_no=line_no)
                solid = solids.transform(solid, **{{"translate": "move"}.get(word, word): vec})
            elif word == "array":
                if solid is None:
                    _fail(line_no, "array needs something to repeat")
                count = integer(positional[0] if positional else named.get("count", 2),
                                scope, "count", 1, 4096)
                around = named.get("around")
                step = (0.0, 0.0, 0.0) if around else _vector(
                    [], {k: named[k] for k in ("x", "y", "z") if k in named}, scope, line_no=line_no)
                if around is None and step == (0.0, 0.0, 0.0):
                    _fail(line_no, "array needs a direction (x, y or z) or `around z`")
                solid = solids.array(solid, count, move=step, around=around)
            elif word == "at":
                if solid is None:
                    _fail(line_no, "at needs something to place")
                try:
                    groups = _groups(rest)
                except ExprError as exc:
                    _fail(line_no, str(exc))
                if not groups:
                    _fail(line_no, "at needs positions: `at (0.1, 0, 0), (-0.1, 0, 0)`")
                spots = []
                for g in groups:
                    if len(g) != 3:
                        _fail(line_no, f"each position needs x, y and z (got {len(g)} numbers)")
                    spots.append(tuple(number(v, scope, name="position") for v in g))
                solid = solids.place(solid, spots)
            elif word == "mirror":
                if solid is None:
                    _fail(line_no, "mirror needs something to mirror")
                axes = "".join(rest.replace(",", " ").split()).lower()
                if not axes or any(a not in "xyz" for a in axes):
                    _fail(line_no, "mirror takes the axes to mirror across: `mirror x`, `mirror x y`")
                solid = solids.mirror(solid, axes)
            elif word == "smooth":
                smooth_only = True
            elif word == "displace":
                if solid is None:
                    _fail(line_no, "displace needs something to move: put it after revolve, extrude, surface…")
                if held is None:
                    solid = _displace(solid, positional, named, scope, others, line_no)
                else:
                    if not positional:
                        _fail(line_no, "displace needs an amount, as maths of x, y and z")
                    light = dict(named)
                    wanted = integer(light.pop("refine"), scope, "refine", 0, 6) if "refine" in light else 0
                    if held["base"] is None:         # the first: refine what is kept, and remember it
                        if min(wanted, held["refine"]):
                            solid = solids.subdivide(solid, min(wanted, held["refine"]))
                        held["base"] = solid.copy()
                    text, needed = displace_maths(", ".join(positional), others, line_no)
                    held["detail"].append((text, list(needed), dict(scope)))
                    solid = _displace(solid, positional, light, scope, others, line_no)
            elif word == "relax":
                if solid is None:
                    _fail(line_no, "relax needs something to even out: put it after revolve, extrude, surface…")
                # the draft pass only measures the shape's size, to turn `detail` into a
                # tolerance. How much a plain relax shrinks depends on how fine the mesh is,
                # and on a draft mesh that is a lot: the size is taken before relaxing.
                if res is None or res.mode != "draft":
                    solid = _relax(solid, positional, named, scope, line_no)
            elif word == "drape":
                if solid is None:
                    _fail(line_no, "drape needs a sheet to lay down: a `surface` (or any part) above it")
                solid = _drape(solid, named, scope, others, line_no)
        except ShapeError:
            raise
        except ExprError as exc:
            _fail(line_no, str(exc))

    if solid is None:
        raise ShapeError(f"part '{name}' never becomes a solid: add a revolve, extrude, "
                         "sweep, loft or surface")
    if smooth_only:
        solid.sharp = set()
    for bevel in bevels:                 # names have to exist on this part
        _check_selectors(bevel, (set(SELECTORS) - AFTER_BOOLEANS) | set(solid.tags))
    return solid, (bevels or None)


TEMPLATE = """\
# A desk lamp. Every number can be maths, so the whole thing is one formula.
param height   0.34   0.10 0.80    # Height of the lamp, in metres
param shade_r  0.14   0.03 0.40    # Radius of the shade at its rim
param stem_r   0.010  0.003 0.05   # Thickness of the stem
param base_r   0.095  0.03 0.30    # Radius of the base

part shade
  profile
    move  shade_r * 0.38, height
    curve x = shade_r * (0.38 + 0.62 * t)   y = height - height * 0.22 * t   steps 20
    line  shade_r * 0.98, height - height * 0.23
  revolve segments 72

part stem
  profile
    move 0, 0.016
    line stem_r, 0.016
    line stem_r, height - height * 0.24
    line 0, height - height * 0.24
    close
  revolve segments 32

part base
  profile
    move 0, 0
    line base_r * 0.92, 0
    arc  base_r, 0.008  radius 0.010
    line base_r * 0.96, 0.016
    line 0, 0.016
    close
  revolve segments 72
"""
