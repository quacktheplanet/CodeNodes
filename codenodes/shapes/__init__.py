"""Code Shapes: 3D models written as text.

A shape is a short description: profiles drawn with maths, turned into solids (revolve,
extrude, sweep, loft, surface), combined (add, subtract, intersect) and finished (displace,
relax, drape). Sliders are part of the text, so one file is a whole family of models.

    from codeshapes import parse, export
    shape = parse(open("knob.shape").read())
    mesh = export.build(shape, {"height": 0.03})      # booleans included
    export.write(mesh, "knob.stl")                    # or .obj, or .glb with UVs

    from codeshapes import page
    page.shape_page("knob.html", source)              # a live page with sliders

The mesh is constructed, not sampled: edges land where the maths puts them, corners stay
sharp, and faces follow the form. Nothing here can run code: the language is a fixed set of
words, and numbers go through a small expression evaluator, so a shape from anywhere is safe
to build. See docs/language.md for every word.
"""

from . import bevel, csg, export, expr, page, report, solids
from .expr import ExprError, evaluate
from .language import KEYWORDS, SELECTORS, TEMPLATE, Part, Shape, ShapeError, parse, split_args
from .solids import (MAX_FACES, Path, Profile, Solid, array, extrude, join, loft, mirror, place,
                     revolve, shell, sweep, transform)

__version__ = "0.10.0"

__all__ = ["parse", "Shape", "Part", "ShapeError", "ExprError", "evaluate", "TEMPLATE",
           "KEYWORDS", "SELECTORS", "split_args", "Profile", "Path", "Solid", "revolve", "extrude",
           "sweep", "loft", "shell", "array", "place", "mirror", "join", "transform", "MAX_FACES",
           "solids", "expr", "report", "csg", "export", "page", "bevel"]
