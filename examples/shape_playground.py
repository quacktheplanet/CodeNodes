"""Nine Code Shapes on one live page, no Blender needed: pick a model, drag its sliders or
edit its source, and it rebuilds in the browser, holes and pockets cut by Manifold.

    python examples/shape_playground.py [playground.html]
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from codenodes import web  # noqa: E402

HERE = os.path.join(ROOT, "examples", "shapes")


def read(name):
    """(title, subtitle, source): the first line of a .shape file is `# Title: subtitle`."""
    with open(os.path.join(HERE, name + ".shape"), encoding="utf-8") as fh:
        source = fh.read()
    first = source.splitlines()[0].lstrip("# ")
    title, _, subtitle = first.partition(":")
    return title.strip(), subtitle.strip(), source


page = next((a for a in sys.argv[1:] if a.endswith(".html")), os.path.join(ROOT, "examples", "playground.html"))
title, subtitle, source = read("knob")
info = web.shape_page(page, source, title=title, subtitle=subtitle,
                      examples=[read(n) for n in ("column", "stone", "cloth", "gear", "vase", "fitting", "housing", "pebble")],
                      colors={"knob": [0.09, 0.1, 0.11], "dish": [0.55, 0.52, 0.47]})
print(f"{page}: {info['bytes']:,} bytes; open it in a browser")
