# Web pages

CodeNodes can put three kinds of work on a web page. Each uses a different method, because each
kind of work can do a different amount in a browser.

| What you have | What the page does | Method |
|---|---|---|
| GPU code nodes | runs the same code live in the browser | the code is compiled for WebGL2 |
| A Geometry Nodes scene | switches between versions as sliders move | every slider position is built in Blender first |
| A Code Shape | rebuilds the model as sliders move, at any value | the page carries the language itself |

A fourth kind is not a page but code for your own page or game: an ordinary Geometry Nodes tree
written as JavaScript that rebuilds it at any value. See [nodes-to-code.md](nodes-to-code.md).

## GPU code nodes, live in the browser

1. Select an object with GPU particle chains, GPU Surfaces or mesh chains.
2. In the sidebar, click **Export Live Web Page**.
3. Serve the folder it wrote (`python -m http.server`) and open it.

From Python or an assistant: `agent.web_live("out/index.html", object="Fireflies")`.

The page runs the same code that runs in your viewport, with each node's sliders as page
controls. It needs a browser with WebGL2.

## A Geometry Nodes scene, with sliders

`agent.web_page` writes a scene as one self-contained page, with orbit controls and a slider for
any modifier input you choose. It works in background Blender.

```python
agent.web_page("level.html", title="Canyon Crossing", sliders=[
    {"object": "Courtyard", "input": "Doorways", "values": [0, 1, 2, 3, 4]},
    {"object": "Trail", "input": "Gap Depth", "values": [1.2, 4, 20], "unit": "m"}])
```

Geometry Nodes can't run in a browser, so every slider position is built in Blender first and
exported as glTF. Two things keep the page honest:

- Each slider is tried at every value to find which objects it *really* changes.
- Sliders that change the same objects are baked as combinations, so the page never shows a mix
  that couldn't exist in Blender.

Examples: [`examples/web_demo.py`](../examples/web_demo.py) turns a whole level into a 5.8 MB
page with four sliders. [`examples/web_simple.py`](../examples/web_simple.py) makes a small one.

## Code Shapes, rebuilt in the browser

A [Code Shape](code-shapes.md) is written in a small language, and that language also runs in
JavaScript. So the page can build the model itself.

```python
agent.make("shape", TEMPLATE, name="Lamp")
agent.web_shape("lamp.html", object="Lamp", colors={"shade": [0.9, 0.55, 0.2]})
```

`agent.web_shape` (the MCP tool `web_shape`) writes a page that carries the shape's text and the
JavaScript build of the language. Nothing is baked. Every slider rebuilds the mesh as it moves,
at any value. The page is about 150 KB, and the lamp rebuilds in 5 to 10 ms.

![The lamp template as a live page](shape_page.jpg)

On the page:

- **Edit the model** opens the source. The model rebuilds as you type, and the sliders follow
  the `param` lines. A mistake shows its line while the last good model stays on screen.
- **OBJ** downloads what is on screen, as quads and n-gons.

Two things to know:

- **The browser and Blender build the same mesh.** The JavaScript build is held to the Python
  one by Code Shapes' own tests: the same vertices and the same faces in the same order. Parts
  that cut other parts are cut by [Manifold](https://github.com/elalish/manifold), loaded from
  the jsdelivr CDN only when a shape has cuts or bevels.
- **Bevels are built by the page, not by Blender.** The page cuts and fills them with the
  boolean engine, as the standalone Code Shapes package does, picking edges by every name the
  language has (`cap` and names given with `as` included). Along an edge the result is the
  same as Blender's. Square corners come out as a round patch on both, though the two patches
  are cut into triangles differently. Where three bevelled edges meet at other angles,
  Blender makes a small patch and the page shows the three cuts crossing.

## Showcases

The [`web/`](../web/) folder has a few standalone graphics pages made alongside CodeNodes: a
raymarched citadel, a procedural planet, a million-particle simulation, a raster flythrough and
a mesh editor. Open them in a browser with WebGL2. Two of them load three.js from a CDN, so they
need an internet connection.
