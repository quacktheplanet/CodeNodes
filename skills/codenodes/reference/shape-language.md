# The shape language

Maths turned into a model that is *constructed* rather than sampled. Declare sliders, describe a 2D
profile, then spin or push it:

```
param height  0.34  0.10 0.80
param radius  0.14  0.03 0.40

part shade
  profile
    move  radius * 0.38, height
    curve x = radius * (0.38 + 0.62 * t)  y = height - height * 0.22 * t
  revolve
```

Every number can be maths, so the whole object is one formula. Because the mesh is built rather
than marched, **edges land exactly where the maths puts them, corners stay sharp, the quads follow
the form, and the UVs mean something**: good for lamps, bottles, columns, walls, brackets, housings
and anything turned or extruded. Add › Mesh › **Code Shape**, or `api.code_to_shape(source)`.

| command | what it does |
|---|---|
| `param name default min max` | a slider |
| `let name = maths` | a worked-out value (not a slider), usable anywhere after it |
| `detail draft\|normal\|fine\|classic\|<metres>` | how finely curves are cut when no count is given (default `normal`) |
| `part name [add\|subtract\|intersect]` | a piece, and how it combines with the others |
| `profile [keep]` › `move` `line` `arc` `curve` `close` `shell` | a 2D outline; `shell` gives an open one thickness |
| … `as name` after a profile point | names the edge loop that corner traces, so a bevel can pick it |
| … `round r` / `chamfer d` after a profile point | rounds or cuts that corner in the outline itself (see below) |
| `path` › `move` `line` `curve` `helix` | a 3D route to carry a profile along |
| `revolve` `extrude` `sweep` `loft` | turn the profile(s) into a solid; `extrude depth round r` also rounds both end outlines |
| `translate` `rotate` `scale` `array` | place and repeat it: `translate 0, 0, 1` or just `translate z 1`, `rotate x 90`, `scale 2` (even) or `scale z 2` |
| `at (x, y, z), (x, y, z) …` | a copy at each position (bolt holes, feet, vents) |
| `mirror x` / `mirror x y` | add the mirror image across those axes |
| `bevel [names…] width [segments n] [angle a]` | round edges: all sharp ones, or only those the names pick |
| `finish` | a last block: `bevel` (as many as you like), `smooth`, `normals weighted\|smooth` |

Functions: `sin cos tan asin acos atan atan2 sqrt abs sign floor ceil round exp log pow min max mod
hypot clamp mix smoothstep radians degrees fract step noise voronoi`, plus `pi`, `tau`, `e`, and `t`
inside a `curve`.

`noise(x[, y[, z]])` is smooth value noise in 0..1 and `voronoi(x[, y[, z]])` the distance to the
nearest cell point; both are the same definitions ExpressNode uses, so a `curve` with
`0.05 + 0.004 * noise(t * 12)` gives the same knurl, wear or rock face in Blender, in Python and in
the browser, number for number.

## Rounds and chamfers

Put `round r` or `chamfer d` after a profile point to round or cut that corner:

```
part plate
  profile
    move -0.05, -0.03   round 0.008
    line  0.05, -0.03   round 0.008
    line  0.05,  0.03   chamfer 0.006
    line -0.05,  0.03   round 0.008
    close
  extrude 0.012 round 0.003
```

The corner is rounded in the 2D outline before it is spun, pushed or swept, so the fillet is an
exact arc tangent to both sides, made of clean quads, and identical in Blender and in the
browser (bevels under `finish` are Blender's and only show there). A round's count comes from
`detail` and stays put as sliders move. A round too big for its sides is an error naming the
line; two rounds that use up a whole side between them make a full round (a slot's ends).
`extrude … round r` rounds the outline of both ends (`r` at most half the depth; not with
`taper`).

## Leave the counts out

Write `revolve`, `arc … radius r` and `curve …` **without** `segments`/`steps` and the builder
works the count out from `detail`: the most a facet may stray from the true curve (`normal` is
0.1% of the shape's size; `fine` 0.03%, `draft` 0.3%; or give metres, `detail 0.0001`). Small
holes get few segments and big rims get many, curves get points only where they bend, and
straight runs get none. Counts are worked out once at the sliders' defaults and kept, so moving a
slider never changes a part's topology (booleans between parts can still cut differently). A count you do write is kept exactly (`detail classic` brings
back the old fixed 48 / 12 / 24). Points lying on a straight line between their neighbours are
dropped (they would only add rings); `profile keep` keeps them.

## Picking edges to bevel

`bevel` under `finish` runs after the parts are combined. With no names it rounds every sharp
edge, as it always has. Names narrow it down (several names must all match):

| name | edges |
|---|---|
| a name given with `as` | the loop that profile corner traces (`line 0.08, 0.016  as lip`) |
| a part's name | every sharp edge touching that part: `bolts` = the bolt holes, `body top` = the body's top edges |
| `cut` | the rims a subtract or intersect left behind |
| `join` | the seams where adding parts meet |
| `cap` | the outline of flat ends of adding parts (extrude, sweep, loft, part turn) |
| `vertical` `horizontal` | sharp edges along / across Z |
| `top` `bottom` | sharp edges around faces looking up / down |
| `convex` `concave` | outside / inside corners |

```
finish
  bevel lip 0.002 segments 3
  bevel cut 0.0008
  bevel body top 0.001
```

A misspelt name is an error that lists the names that exist. A part's own `bevel` (before the
booleans) can use everything except `cut` and `join`.

## What comes out

Flat ends are one face each (a quad or an n-gon, never a fan of triangles), and they have UVs.
Faces a boolean splits but leaves flat are merged back. Normals are face-area weighted by
default, so big flat faces stay flat next to bevels and holes (`normals smooth` turns it off).
Named edges are boolean edge attributes `cn_tag_<name>`, and every face carries `cn_part`, so
they can be selected by hand (Select ▸ By Attribute). A build happens off to the side and only
replaces the model once it has worked, so a mistake leaves the last good model in place.

Every build reports a one-line readout, e.g.

```
V=1,752 F=1,360 (quads 1,300 · ngons 60) closed · genus 7 · 1 piece · 0.00063 m³ · 0.16×0.16×0.136 m
```

**Genus is the number of holes right through**: a flange with a bore and six bolt holes reads 7;
if it doesn't, a cut went wrong. Warnings name parts that float free, cuts that remove nothing
and parts hidden inside others (they only cost time and geometry).

`subtract` lets one part cut another (a hole drilled through a block), `sweep` along a `helix`
makes springs and screw threads (a path that ends where it starts, such as a full turn with no
pitch, joins into a ring with no end caps), and `loft` blends one profile into another, keeping
corners and lining the profiles up so it doesn't twist. **Profile as Curve** draws the outlines
as a real curve object, which is far easier to judge by eye than a column of numbers.

## Booleans anywhere

`subtract` and `intersect` work without Blender too. In Python, `codenodes.shapes.csg.combine(
parse(source).build_parts())` cuts the parts with Manifold (`pip install manifold3d`) and reports
genus, volume and area; `.polygons()` joins the triangles back into the faces they were cut from
(quads and n-gons, watertight) and `csg.obj_text(result, parts)` writes them as OBJ. The live
page cuts parts in the browser with the same engine as WebAssembly (`manifold-3d`), so the page
shows the real model: same genus, triangle count, volume and area as Python.

## In Geometry Nodes

**Shape to Nodes** (the Code Shape panel, `api.shape_to_nodes(name)`, MCP `shape_to_nodes`) turns
a shape into an ordinary Geometry Nodes modifier: each `param` becomes a modifier input with its
range, the maths becomes Math nodes, and stock nodes build the mesh every time Blender evaluates
it, so the file opens, edits, animates and renders without CodeNodes, and the object can be
instanced and scattered like any other. It is the same mesh the add-on builds (same vertices,
faces and volume; rounds, arcs, curves, `noise()`/`voronoi()`, part turns, arrays and mirrors
included): the kernel fixes the topology at the sliders' defaults, as it already does, and the
nodes compute every position from the sliders. Booleans use Mesh Boolean's exact solver, as the
add-on does; the add-on also merges flat faces a boolean split, which nodes can't, so the
node version of a cut shape has some more faces. A plain `finish › bevel` becomes a Bevel
modifier after the node one. Paths (`sweep`, `helix`), `loft`, `shell` and bevels that pick
edges by name have no node version yet; converting says which line.

## The live page

`web.shape_page(path, source)` writes one HTML file that rebuilds the model as its sliders move.
**Edit the model** opens the source: it rebuilds as you type, sliders follow the `param` lines
(keeping values you have set), and a mistake shows its line while the last good model stays on
screen. **OBJ** downloads what is on screen as quads and n-gons, one object per part, Y up.

It is a language CodeNodes parses itself, not Python, so a description from anywhere is safe to
build.

For the full list of commands and functions, call the `guide` tool with kind "shape".
