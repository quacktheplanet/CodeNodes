"""The JavaScript shape language builds exactly what the Python one does.

    python tests/test_shape_js.py          (needs numpy and node; no Blender)

Every command, at the defaults and at other slider values: same vertices (to float32
precision), same faces in the same order. And a mistake is reported on the same line.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.modules.setdefault("bpy", None)          # the shapes package never needs it
from codenodes.shapes import language  # noqa: E402

SOURCES = {
    "lamp (the template)": (language.TEMPLATE, [{}, {"height": 0.6, "shade_r": 0.25}, {"base_r": 0.2}]),
    "bottle, touching the axis": ("""
param h 0.3 0.1 1
param neck 0.02 0.01 0.05
part body
  profile
    move 0, 0
    line 0.05, 0
    arc 0.06, 0.01 radius 0.012
    curve x = 0.06 - (0.06 - neck) * smoothstep(0.5, 0.9, t)  y = 0.01 + (h - 0.01) * t  steps 30
    line 0, h
  revolve segments 40
""", [{}, {"h": 0.8, "neck": 0.045}]),
    "shell and part turn": ("""
param open 270 30 359
part cup
  profile
    move 0.02, 0
    curve x = 0.02 + 0.03 * t ** 0.5  y = 0.06 * t  steps 16
  shell 0.003
  revolve segments 36 degrees open
""", [{}, {"open": 90}]),
    "extrude with taper, on x": ("""
param w 1 0.2 3
part plate
  profile
    move 0, 0
    line w, 0
    line w, 0.5
    arc 0, 0.5 radius w * 0.6
    close
  extrude 0.2 steps 3 taper 0.8 axis x
""", [{}, {"w": 2.2}]),
    "sweep along a helix, twisted": ("""
param turns 4 1 10
part spring
  profile
    move 0.004, 0
    arc -0.004, 0 radius 0.004 steps 8
    arc 0.004, 0 radius 0.004 steps 8
    close
  path
    helix radius 0.03 pitch 0.012 turns turns steps 120
  sweep twist 90 scale 0.5
""", [{}, {"turns": 7}]),
    "sweep along a maths path": ("""
part handle
  profile
    move -0.01, -0.01
    line 0.01, -0.01
    line 0.01, 0.01
    line -0.01, 0.01
    close
  path
    move 0, 0, 0
    curve x = 0.1 * sin(t * pi)  y = 0  z = 0.2 * t  steps 24
    line 0, 0, 0.3 steps 4
  sweep
""", [{}]),
    "loft, closed profiles": ("""
param top 0.5 0.1 2
part vase
  profile
    move 1, 0
    line 0, 1
    line -1, 0
    line 0, -1
    close
  profile
    move top, top
    line -top, top
    line -top, -top
    line top, -top
    close
  loft steps 4 axis y
""", [{}, {"top": 1.5}]),
    "arrays, turns and a mirror": ("""
param n 6 1 12
part spokes
  profile
    move 0, 0
    line 0.5, 0
    line 0.5, 0.05
    line 0, 0.05
    close
  extrude 0.02
  translate 0.1, 0, 0
  array n around z
part row subtract
  profile
    move 0, 0
    line 0.1, 0
    line 0.1, 0.1
    close
  revolve segments 12
  rotate 30, 0, 45
  scale -1, 1, 1
  array 3 x 0.3
""", [{}, {"n": 11}]),
    "named components (rotate x, translate z, scale z)": ("""
param size 1 0.5 3
part rod
  profile
    move 0, 0
    line 0.1, 0
    line 0.1, size
    line 0, size
    close
  revolve segments 16
  rotate x 90
  translate z 1
part cap
  profile
    move 0, 0
    line 0.2, 0
    line 0.2, 0.1
    line 0, 0.1
    close
  revolve segments 12
  scale z 2
  translate y 1 z 2
  array 3 x 0.5
part knob
  profile
    move 0, 0
    line 0.05, 0
    line 0.05, 0.05
    line 0, 0.05
    close
  revolve segments 8
  scale 2
""", [{}, {"size": 2}]),
    "ring on a closed helix, and a twisted ring": ("""
param r 0.5 0.2 1
part ring
  profile
    move -0.05, -0.05
    line 0.05, -0.05
    line 0.05, 0.05
    line -0.05, 0.05
    close
  path
    helix radius r pitch 0 turns 1
  sweep
part band
  profile
    move -0.02, -0.08
    line 0.02, -0.08
    line 0.02, 0.08
    line -0.02, 0.08
    close
  path
    helix radius r * 1.5 pitch 0 turns 1 steps 48
  sweep twist 360
""", [{}, {"r": 0.8}]),
    "if-else and ranges": ("""
param bumps 3 1 8
part wavy
  profile
    move 0, 0
    curve x = 0.5 + (0.1 if t > 0.5 else 0.05) * sin(t * tau * bumps)  y = t  steps 64
    line 0, 1
  revolve segments 24 axis y cap no
""", [{}, {"bumps": 7}]),
    # --- v2: worked-out detail, named edges, at / mirror / let, flat ends, lofts that line up
    "v2 bottle, every count worked out": ("""
param h 0.3 0.1 1
param neck 0.016 0.01 0.05
part body
  profile
    move 0, 0
    line 0.042, 0
    arc 0.05, 0.008 radius 0.008
    line 0.05, 0.16
    curve x = 0.05 - (0.05 - neck) * smoothstep(0, 1, t)  y = 0.16 + (h - 0.06 - 0.16) * t
    line neck, h
    line neck * 1.25, h
    line neck * 1.25, h + 0.008   as lip
    line 0, h + 0.008
  revolve
""", [{}, {"h": 0.8, "neck": 0.04}]),
    "v2 detail presets and a tolerance": ("""
detail fine
param r 0.05 0.01 0.2
part disc
  profile
    move 0, 0
    line r, 0
    arc r + 0.01, 0.01 radius 0.01
    line r + 0.01, 0.03
    line 0, 0.03
  revolve
part knob
  profile
    move 0, 0.03
    curve x = 0.02 * (1 - t * t)  y = 0.03 + 0.02 * t
  revolve degrees 300
""", [{}, {"r": 0.15}]),
    "v2 absolute detail, a swept maths path": ("""
detail 0.0005
part handle
  profile
    move -0.01, -0.01
    line 0.01, -0.01
    line 0.01, 0.01
    line -0.01, 0.01
    close
  path
    move 0, 0, 0
    curve x = 0.1 * sin(t * pi)  y = 0.02 * t  z = 0.2 * t
  sweep
""", [{}]),
    "v2 concave L, at, mirror, let": ("""
param th 0.006 0.003 0.012
let reach = 0.08 - th
part body
  profile
    move 0, 0
    line 0.08, 0
    line 0.08, th
    line th + 0.006, th
    arc th, th + 0.006 radius 0.006 clockwise yes
    line th, 0.05
    line 0, 0.05
    close
  extrude 0.04 axis y
part pegs
  profile
    move 0, 0
    line 0.003, 0
    line 0.003, 0.01
    line 0, 0.01
  revolve segments 12
  at (reach * 0.7, -0.01, th), (reach * 0.7, -0.03, th), (reach * 0.4, -0.02, th)
part fins
  profile
    move 0, 0
    line 0.01, 0
    line 0.01, 0.02
    line 0, 0.02
    close
  extrude 0.002
  translate 0.02, 0.01, 0
  mirror x y
""", [{}, {"th": 0.01}]),
    "v2 part turn on the axis, taper to a point, profile keep": ("""
part cam
  profile
    move 0, 0
    line 0.05, 0
    line 0.05, 0.1
    line 0, 0.1
  revolve segments 16 degrees 270
part spike
  profile
    move -0.01, -0.01
    line 0.01, -0.01
    line 0.01, 0.01
    line -0.01, 0.01
    close
  extrude 0.05 taper 0
part cone
  profile keep
    move 0, 0
    curve x = 0.1 * t  y = 0.2 * t  steps 10
    line 0, 0.2
  revolve segments 12
""", [{}]),
    "v2 loft lines up and keeps corners": ("""
param w 0.2 0.1 0.4
part hull
  profile
    move -w, -0.1
    line w, -0.1
    line w, 0.1
    line -w, 0.1
    close
  profile
    curve x = 0.16 * cos(t * tau)  y = 0.09 * sin(t * tau)
    close
  profile
    move 0.05, 0
    line 0, 0.04
    line -0.05, 0
    line 0, -0.04
    close
  loft steps 4 axis x
""", [{}, {"w": 0.35}]),
    "v3 rounded and chamfered corners, rounded extrude ends": ("""
param w 0.1 0.05 0.2
part plate
  profile
    move -w / 2, -0.03      round 0.008
    line w / 2, -0.03       round 0.008
    line w / 2, 0.03        chamfer 0.006
    line -w / 2, 0.03       round 0.008
    close
  extrude 0.012 round 0.003
part knob
  profile
    move 0, 0.012
    line 0.012, 0.012
    line 0.012, 0.03       round 0.004
    line 0, 0.03
  revolve
part rail
  profile
    move -0.004, 0         chamfer 0.001
    line 0.004, 0          chamfer 0.001
    line 0.004, 0.006      round 0.002
    line -0.004, 0.006     round 0.002
    close
  extrude 0.05 axis y
""", [{}, {"w": 0.18}]),
    "v3 noise and voronoi in curves and paths": ("""
param rough 0.004 0 0.01
part rock
  profile
    move 0, 0
    curve x = 0.05 + rough * noise(t * 12, 3.5) - 0.002 * voronoi(t * 9, 1.5)  y = 0.12 * t
    line 0, 0.12
  revolve
part vine
  profile
    move 0.003, 0
    line 0, 0.003
    line -0.003, 0
    line 0, -0.003
    close
  path
    move 0, 0, 0
    curve x = 0.06 * cos(t * tau) * (0.7 + 0.3 * noise(t * 4))  y = 0.06 * sin(t * tau)  z = 0.1 * t + 0.01 * fract(t * 3) * step(0.5, t)
  sweep
""", [{}, {"rough": 0.009}]),
    "v3 function calls with commas inside points": ("""
param s 0.07 0.04 0.11
part pebble
  profile
    move s * (1 + 0.2 * (noise(1.4, 0) - 0.5)), 0
    curve x = s * (1 + 0.2 * (noise(1.4 * cos(t * tau), 1.4 * sin(t * tau)) - 0.5)) * cos(t * tau)  y = s * 0.7 * sin(t * tau)
    close
  extrude 0.02 round 0.006
part notch
  profile
    move atan2(1, 50), max(0.001, 0.002)
    line 0.01, 0.002
    line 0.01, min(0.02, 0.03)    round 0.003
    line 0, 0.02
  revolve
""", [{}, {"s": 0.1}]),
    "curves: def, follow, spline, repeat in profiles": ("""
param teeth 12 6 30
param belly 0.07 0.04 0.1
let r = 0.002 * teeth / 2
def at_angle(rad, a) = (rad * cos(a), rad * sin(a))
def lip(t) = (0.03 + 0.006 * sin(t * pi), 0.25 + 0.01 * t)
def bump(x, w) = exp(-(x / w) ** 2)
part gear
  profile
    repeat k teeth
      line at_angle(r - 0.0025, k / teeth * tau)[0], at_angle(r - 0.0025, k / teeth * tau)[1]
      line at_angle(r + 0.002, (k + 0.25) / teeth * tau)[0], at_angle(r + 0.002, (k + 0.25) / teeth * tau)[1]  round 0.0004
      line at_angle(r + 0.002, (k + 0.45) / teeth * tau)[0], at_angle(r + 0.002, (k + 0.45) / teeth * tau)[1]  round 0.0004
      line at_angle(r - 0.0025, (k + 0.7) / teeth * tau)[0], at_angle(r - 0.0025, (k + 0.7) / teeth * tau)[1]
    close
  extrude 0.008
part vase
  profile
    move 0, 0
    line 0.045, 0
    spline (belly, 0.08), (0.03, 0.2), (0.031, 0.25)
    follow lip
    line 0, 0.26
  revolve
  translate 0.2, 0, 0
part bead
  profile
    move 0, 0
    follow ring(0.02, t) steps 30
    line 0, 0.04
  revolve segments 16
  translate -0.2, 0, 0
def ring(rad, t) = (rad * (1 + 0.3 * bump(t - 0.5, 0.2)), 0.04 * t)
""", [{}, {"teeth": 20, "belly": 0.09}]),
    "curves: follow, spline and repeat in paths": ("""
param turns 3 1 6
def coil(t) = (0.03 * cos(t * tau * turns), 0.03 * sin(t * tau * turns), 0.08 * t)
part spring
  profile
    move 0.003, 0
    line 0, 0.003
    line -0.003, 0
    line 0, -0.003
    close
  path
    move 0.03, 0, 0
    follow coil from 0 to 1
  sweep
part cable
  profile
    move 0.002, 0
    arc -0.002, 0 radius 0.002
    arc 0.002, 0 radius 0.002
  path
    spline (0.1, 0, 0.02), (0.15, 0.05, 0.05), (0.2, 0, 0.08)
    repeat k 3
      line 0.2 + 0.01 * (k + 1), 0, 0.08
  sweep
""", [{}, {"turns": 5}]),
    "lofts: surfaces of u and v (a twisting column, a ball, a donut, an open sheet)": ("""param height 0.3 0.1 0.5
param twist 90 0 360
param bulge 0.01 0 0.03
def rim(a, p) = (abs(cos(a)) ** p + abs(sin(a)) ** p) ** (-1 / p)
def width(v) = 0.04 + bulge * sin(v * pi)
def column(u, v) = (rim(u * tau, 4 - 2 * v) * width(v) * cos(u * tau + radians(twist) * v), rim(u * tau, 4 - 2 * v) * width(v) * sin(u * tau + radians(twist) * v), height * v)
part column
  surface column
param r 0.05 0.02 0.1
def ball(u, v) = (r * sin(v * pi) * cos(u * tau), r * sin(v * pi) * sin(u * tau), -r * cos(v * pi))
def donut(u, v) = ((0.06 + 0.02 * cos(v * tau)) * cos(u * tau), (0.06 + 0.02 * cos(v * tau)) * sin(u * tau), 0.02 * sin(v * tau))
def sheet(u, v) = (u * 0.1, v * 0.1, 0.01 * sin(u * tau) * sin(v * pi))
part ball
  surface ball around 20 along 10
part ball2
  surface ball
part donut
  surface donut
  translate 0.2, 0, 0
part sheet
  surface sheet
  translate -0.2, 0, 0
""", [{}, {"twist": 300, "bulge": 0.025, "r": 0.08}]),
    "lofts: a cone whose tip opens, a count on a slider, a call written out": ("""
param a 0.0 0 0.02
param n 16 6 40
def cone(u, v) = ((0.05 - 0.05 * v + a * v) * cos(u * tau), (0.05 - 0.05 * v + a * v) * sin(u * tau), 0.1 * v)
def tube(s, u, v) = (s * cos(u * tau), s * sin(u * tau), 0.1 * v + 0.01 * sin(u * tau * 3))
part cone
  surface cone
part tube
  surface tube(0.02 + a, u, v) around n cap no
  translate 0.2, 0, 0
""", [{}, {"a": 0.02, "n": 7}, {"a": 0.01, "n": 33}]),
    "finishing: displace (noise, refine), distance to an earlier part": ("""
param bump 0.002 0 0.005
param reach 0.01 0.004 0.02
def ball(u, v) = (0.02 * sin(v * pi) * cos(u * tau), 0.02 * sin(v * pi) * sin(u * tau), -0.02 * cos(v * pi))
def donut(u, v) = ((0.045 + 0.006 * cos(v * tau)) * cos(u * tau), (0.045 + 0.006 * cos(v * tau)) * sin(u * tau), 0.02 + 0.006 * sin(v * tau))
part knob
  profile
    move 0, 0
    line 0.03, 0
    line 0.03, 0.04
    line 0, 0.04
  revolve
  displace bump * noise(x * 60, y * 60, z * 60) refine 2
part cap
  surface ball
  translate 0, 0, 0.06
  displace 0.001 * sin(z * 400)
part ring
  surface donut
  displace -0.004 * clamp(1 - distance(knob) / reach, 0, 1)
part block
  profile
    move -0.01, -0.01
    line 0.01, -0.01
    line 0.01, 0.01
    line -0.01, 0.01
    close
  extrude 0.02
  translate 0.08, 0, 0
  displace 0.002 * (1 - smoothstep(0, 0.03, distance(cap))) refine 1
""", [{}, {"bump": 0.005, "reach": 0.02}, {"bump": 0.0, "reach": 0.004}]),
    "finishing: relax with a strength of x, y, z": ("""
param rounds 6 0 20
param soft 0.6 0 1
def ball(u, v) = (0.05 * sin(v * pi) * cos(u * tau), 0.05 * sin(v * pi) * sin(u * tau), -0.05 * cos(v * pi))
part rock
  surface ball around 24 along 12
  displace 0.012 * noise(x * 30, y * 30, z * 30) - 0.004
  relax rounds strength soft * clamp(z / 0.05 + 0.5, 0, 1)
part block
  profile
    move -0.03, -0.03
    line 0.03, -0.03
    line 0.03, 0.03
    line -0.03, 0.03
    close
  extrude 0.06
  translate 0.12, 0, 0
  displace 0 refine 2
  relax rounds
""", [{}, {"rounds": 20, "soft": 1}, {"rounds": 0}]),
    "simulation: a cloth draped over a ball": ("""
param stiff 25 0 80
param gap 0.002 0 0.01
def ball(u, v) = (0.05 * sin(v * pi) * cos(u * tau), 0.05 * sin(v * pi) * sin(u * tau), 0.05 - 0.05 * cos(v * pi))
def sheet(u, v) = (-0.13 + 0.26 * u, -0.13 + 0.26 * v, 0)
part ball
  surface ball
part cloth
  surface sheet around 48 along 48
  drape onto ball rounds stiff gap gap
""", [{}, {"stiff": 0, "gap": 0.0}, {"stiff": 80, "gap": 0.01}]),
    "v3 classic detail rounds": ("""
detail classic
part tile
  profile
    move 0, 0            round 0.01
    line 0.05, 0         round 0.01
    line 0.05, 0.05      round 0.01
    line 0, 0.05         round 0.01
    close
  extrude 0.01 round 0.002 steps 2
""", [{}]),
    "v2 classic detail, a part's own named bevel": ("""
detail classic
part ring
  profile
    move 0.02, 0
    line 0.05, 0
    line 0.05, 0.01   as edge
    line 0.02, 0.01
    close
  revolve
  bevel edge 0.001
  bevel cap vertical 0.0005
""", [{}]),
}

ERRORS = {
    "finishing: displace with no amount": "part a\n  profile\n    move 0, 0\n    line 0.1, 0\n    line 0.1, 0.1\n    close\n  extrude 0.1\n  displace",
    "finishing: distance to a part that isn't above": "part a\n  profile\n    move 0, 0\n    line 0.1, 0\n    line 0.1, 0.1\n    close\n  extrude 0.1\n  displace distance(b)",
    "lofts: a surface def that isn't a 3D point": "def flat(u, v) = (u, v)\npart a\n  surface flat",
    "lofts: surface without a def": "part a\n  surface",
    "curves: a point used as a number": "def p(t) = (t, 2 * t)\npart a\n  profile\n    move 0, 0\n    line p(1), 1\n    line 1, 0\n    close\n  extrude 1",
    "curves: a def given the wrong inputs": "def w(x, y) = x * y\npart a\n  profile\n    move 0, 0\n    line w(1), 1\n    line 1, 0\n    close\n  extrude 1",
    "curves: a def that calls itself": "def f(x) = f(x) + 1\npart a\n  profile\n    move 0, 0\n    line f(1), 1\n    line 1, 0\n    close\n  extrude 1",
    "curves: follow a number": "def n(t) = t\npart a\n  profile\n    move 0, 0\n    follow n\n    line 1, 0\n    close\n  extrude 1",
    "curves: spline without points": "part a\n  profile\n    move 0, 0\n    spline 1, 2\n    close\n  extrude 1",
    "curves: a solid word inside a repeat": "part a\n  profile\n    repeat k 3\n      line k, 0\n      extrude 1",
    "unknown name": "part a\n  profile\n    move 0, 0\n    line wide, 1\n  revolve",
    "bad command": "part a\n  wobble 3",
    "radius too small": "part a\n  profile\n    move 0, 0\n    arc 1, 0 radius 0.1\n  revolve",
    "no solid": "part a\n  profile\n    move 0, 0\n    line 1, 1",
    "v2 unknown edge name": "part a\n  profile\n    move 0, 0\n    line 1, 0\n    line 1, 1\n    line 0, 1\n    close\n  extrude 1\n  bevel lipp 0.1",
    "v2 cut before the booleans": "part a\n  profile\n    move 0, 0\n    line 1, 0\n    line 1, 1\n    close\n  extrude 1\n  bevel cut 0.1",
    "v2 bad detail": "detail -2\npart a\n  profile\n    move 0, 0\n    line 1, 0\n    line 1, 1\n    close\n  extrude 1",
    "v2 let with an unknown name": "let a = nope * 2\npart b\n  profile\n    move 0, 0\n    line a, 0\n    line 1, 1\n    close\n  extrude 1",
    "v2 at missing a number": "part a\n  profile\n    move 0, 0\n    line 1, 0\n    line 1, 1\n    close\n  extrude 1\n  at (1, 2), (3, 4, 5)",
    "v2 a name that is a selector": "part a\n  profile\n    move 0, 0\n    line 1, 0  as top\n    line 1, 1\n    close\n  extrude 1",
    "v3 a round that doesn't fit": "part a\n  profile\n    move 0, 0\n    line 1, 0  round 0.8\n    line 1, 1  round 0.8\n    line 0, 1\n    close\n  extrude 1",
    "v3 a round on an open end": "part a\n  profile\n    move 0, 0  round 0.1\n    line 1, 0\n    line 1, 1\n  revolve",
    "v3 an end round too big": "part a\n  profile\n    move 0, 0\n    line 1, 0\n    line 1, 1\n    line 0, 1\n    close\n  extrude 0.1 round 0.2",
}

_checks = 0
_failed = False


def check(cond, msg):
    global _checks, _failed
    _checks += 1
    print(("  ok: " if cond else "FAIL: ") + msg, flush=True)
    if not cond:
        _failed = True


NODE_SCRIPT = r"""
const fs = require("fs");
const CodeShapes = require(process.argv[2]);
const cases = JSON.parse(fs.readFileSync(process.argv[3], "utf8"));
const out = {};
for (const [key, c] of Object.entries(cases)) {
  try {
    const t0 = process.hrtime.bigint();
    const s = CodeShapes.parse(c.source).build(c.values);
    out[key] = { verts: Array.from(s.verts), polys: s.polygons(), ms: Number(process.hrtime.bigint() - t0) / 1e6 };
  } catch (e) { out[key] = { error: String(e.message), kind: e.constructor.name }; }
}
fs.writeFileSync(process.argv[4], JSON.stringify(out));
"""


def main():
    node = shutil.which("node")
    check(node is not None, f"node is available ({node})")
    if node is None:
        print("\nFAIL")
        return
    cases, expected = {}, {}
    for name, (source, values_list) in SOURCES.items():
        shape = language.parse(source)
        for values in values_list:
            key = f"{name} {json.dumps(values)}"
            solid = shape.build(values)
            cases[key] = {"source": source, "values": values}
            expected[key] = solid
    for name, source in ERRORS.items():
        cases[f"error: {name}"] = {"source": source, "values": {}}
        try:
            language.parse(source).build()
            expected[f"error: {name}"] = "no error"
        except language.ShapeError as exc:
            expected[f"error: {name}"] = str(exc)

    work = tempfile.mkdtemp(prefix="codenodes_shapejs_")
    try:
        script = os.path.join(work, "run.js")
        with open(script, "w", encoding="utf-8") as fh:
            fh.write(NODE_SCRIPT)
        with open(os.path.join(work, "cases.json"), "w", encoding="utf-8") as fh:
            json.dump(cases, fh)
        subprocess.run([node, script, os.path.join(ROOT, "codenodes", "shapes", "shapes.js"),
                        os.path.join(work, "cases.json"), os.path.join(work, "out.json")], check=True)
        with open(os.path.join(work, "out.json"), encoding="utf-8") as fh:
            got = json.load(fh)
    finally:
        shutil.rmtree(work, ignore_errors=True)

    for key, want in expected.items():
        mine = got[key]
        if isinstance(want, str):
            line = want.split(":")[0]
            check("error" in mine and mine["error"].split(":")[0] == line and mine["kind"] == "ShapeError",
                  f"{key}: reported on the same line ({line!r}; js said {mine.get('error', 'nothing')[:60]!r})")
            continue
        if "error" in mine:
            check(False, f"{key}: js failed: {mine['error']}")
            continue
        verts = np.asarray(mine["verts"], np.float64).reshape(-1, 3)
        py_polys = want.polygons()
        same_faces = [tuple(p) for p in mine["polys"]] == py_polys
        scale = max(float(np.abs(want.verts).max()), 1e-6)
        err = float(np.abs(verts - want.verts.astype(np.float64)).max()) if len(verts) == len(want.verts) else float("inf")
        check(len(verts) == len(want.verts) and same_faces and err <= 2e-6 * scale,
              f"{key}: {len(verts)} verts, {len(py_polys)} faces, same order; largest difference "
              f"{err:.1e} ({mine['ms']:.1f} ms in js)")
    csg_parity(node)
    print(("\nFAIL" if _failed else f"\nALL {_checks} CHECKS PASSED"), flush=True)


CSG_SOURCES = {
    "flanged fitting": """
param flange_r 0.08 0.04 0.15
param neck_r   0.035 0.02 0.06
let bolt_r = flange_r * 0.75
part body
  profile
    move 0, 0
    line flange_r, 0
    line flange_r, 0.016   round 0.003
    line neck_r, 0.016     round 0.004
    line neck_r, 0.12
    line neck_r * 1.7, 0.12
    line neck_r * 1.7, 0.136  round 0.002
    line 0, 0.136
    close
  revolve
part bore subtract
  profile
    move 0, -0.01
    line neck_r * 0.7, -0.01
    line neck_r * 0.7, 0.15
    line 0, 0.15
    close
  revolve
part bolts subtract
  profile
    move 0, -0.01
    line 0.0065, -0.01
    line 0.0065, 0.03
    line 0, 0.03
    close
  revolve
  at (bolt_r, 0, 0), (-bolt_r, 0, 0), (0, bolt_r, 0), (0, -bolt_r, 0)
""",
    "L bracket with holes (concave ends)": """
part body
  profile
    move 0, 0
    line 0.08, 0
    line 0.08, 0.006
    line 0.012, 0.006
    arc 0.006, 0.012 radius 0.006 clockwise yes
    line 0.006, 0.05
    line 0, 0.05
    close
  extrude 0.04 axis y
part holes subtract
  profile
    move 0, -0.01
    line 0.003, -0.01
    line 0.003, 0.02
    line 0, 0.02
    close
  revolve
  at (0.055, -0.01, 0), (0.055, -0.03, 0)
part block intersect
  profile
    move -0.01, -0.05
    line 0.07, -0.05
    line 0.07, 0.01
    line -0.01, 0.01
    close
  extrude 0.1 axis z
  translate 0, 0, -0.02
""",
}

with open(os.path.join(ROOT, "examples", "shapes", "column.shape"), encoding="utf-8") as _fh:
    CSG_SOURCES["twisted column (a surface with a bore cut)"] = _fh.read()
with open(os.path.join(ROOT, "examples", "shapes", "stone.shape"), encoding="utf-8") as _fh:
    SOURCES["example: stone (displace by distance, relax)"] = (_fh.read(), [{}, {"rough": 0.012, "grain": 60, "soften": 12, "fade": 0.04}])

CSG_NODE = r"""
import fs from "node:fs";
import { createRequire } from "node:module";
const require = createRequire(import.meta.url);
const CodeShapes = require(process.argv[2]);
const Module = (await import(process.argv[3])).default;
const wasm = await Module(); wasm.setup();
const cases = JSON.parse(fs.readFileSync(process.argv[4], "utf8")), out = {};
for (const [key, src] of Object.entries(cases)) {
  try {
    const r = CodeShapes.combine(CodeShapes.parse(src).buildParts(), wasm);
    const faces = CodeShapes.polygonsOf(r);
    out[key] = { verts: Array.from(r.verts), tris: Array.from(r.tris), parts: Array.from(r.partOfTri), genus: r.genus, volume: r.volume, ms: r.ms,
                 polys: faces.polys, owners: faces.owners };
  } catch (e) { out[key] = { error: String(e.message) }; }
}
fs.writeFileSync(process.argv[5], JSON.stringify(out));
"""


def _area_by_part(verts, tris, parts):
    v = np.asarray(verts, np.float64).reshape(-1, 3)
    t = np.asarray(tris, np.int64).reshape(-1, 3)
    a = 0.5 * np.linalg.norm(np.cross(v[t[:, 1]] - v[t[:, 0]], v[t[:, 2]] - v[t[:, 0]]), axis=1)
    parts = np.asarray(parts)
    return {int(k): float(a[parts == k].sum()) for k in sorted(set(parts.tolist()))}


def csg_parity(node):
    """The same booleans in Python (manifold3d) and in the browser's engine (manifold-3d,
    WebAssembly): the same solid — genus, triangle count, volume, each part's area and the
    bounds. (The two builds can keep different points along a straight edge, or split a
    flat region along different diagonals; the surface is the same.)"""
    from codenodes.shapes import csg
    module = os.environ.get("CODENODES_MANIFOLD_JS") or os.path.join(ROOT, "node_modules", "manifold-3d", "manifold.js")
    if not csg.available() or not os.path.exists(module):
        print("  skipped: boolean parity (needs `pip install manifold3d` and manifold-3d from npm; "
              "set CODENODES_MANIFOLD_JS to its manifold.js)")
        return
    work = tempfile.mkdtemp(prefix="codenodes_csgjs_")
    try:
        with open(os.path.join(work, "run.mjs"), "w", encoding="utf-8") as fh:
            fh.write(CSG_NODE)
        with open(os.path.join(work, "cases.json"), "w", encoding="utf-8") as fh:
            json.dump(CSG_SOURCES, fh)
        subprocess.run([node, os.path.join(work, "run.mjs"), os.path.join(ROOT, "codenodes", "shapes", "shapes.js"),
                        "file://" + os.path.abspath(module), os.path.join(work, "cases.json"),
                        os.path.join(work, "out.json")], check=True)
        with open(os.path.join(work, "out.json"), encoding="utf-8") as fh:
            got = json.load(fh)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    for key, src in CSG_SOURCES.items():
        mine, want = got[key], csg.combine(language.parse(src).build_parts())
        if "error" in mine:
            check(False, f"booleans, {key}: js failed: {mine['error']}")
            continue
        verts = np.asarray(mine["verts"], np.float32).reshape(-1, 3)
        exact = verts.shape == want.verts.shape and np.array_equal(verts, want.verts)
        areas_js = _area_by_part(verts, mine["tris"], mine["parts"])
        areas_py = _area_by_part(want.verts, want.tris, want.part_of_tri)
        same_areas = areas_js.keys() == areas_py.keys() and all(
            abs(areas_js[k] - areas_py[k]) <= 1e-9 * max(areas_py[k], 1e-12) for k in areas_py)
        same_box = np.allclose(verts.min(axis=0), want.verts.min(axis=0), atol=1e-9) and \
            np.allclose(verts.max(axis=0), want.verts.max(axis=0), atol=1e-9)
        check(len(mine["tris"]) // 3 == len(want.tris) and mine["genus"] == want.genus
              and abs(mine["volume"] - want.volume) <= 1e-9 * max(want.volume, 1e-12) and same_areas and same_box,
              f"booleans, {key}: the same solid in python and js — genus {want.genus}, {len(want.tris)} "
              f"triangles, volume, each part's area, bounds"
              f"{' and every vertex bit for bit' if exact else ''} ({mine['ms']:.1f} ms in js, {want.ms:.1f} ms in python)")
        # faces rebuilt from the triangles: the same faces wherever the triangles are the same
        polys, owners = want.polygons()
        sizes = lambda ps, os_: sorted((o, len(p)) for p, o in zip(ps, os_))
        if exact and mine["tris"] == want.tris.reshape(-1).tolist():
            check(mine["polys"] == [list(map(int, p)) for p in polys] and mine["owners"] == owners,
                  f"booleans, {key}: python and js join the triangles into the same {len(polys)} faces")
        else:
            # the triangles differ (another diagonal across a flat face), so a face with a hole
            # in it can be split into different convex pieces; both must still be watertight
            def tight(ps):
                e = {(p[i], p[(i + 1) % len(p)]) for p in ps for i in range(len(p))}
                return all((y, x) in e for x, y in e)
            check(tight(mine["polys"]) and tight(polys) and abs(len(mine["polys"]) - len(polys)) <= 0.1 * len(polys),
                  f"booleans, {key}: python and js both join the triangles into watertight faces "
                  f"({len(polys)} and {len(mine['polys'])}; the triangles differ, so holed faces may split differently)")


main()
