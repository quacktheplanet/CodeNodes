# Web pages

Three ways to put CodeNodes work on a web page: GPU code nodes running live in the browser, a
Geometry Nodes scene with baked sliders, and Code Shapes that rebuild in the browser.

## GPU code nodes, live in the browser

Select an object with GPU particle chains, GPU Surfaces or mesh chains and click **Export Live Web Page** in the sidebar: you get a
page that runs those chains in the browser (WebGL2), the same code that runs in your viewport, with each
node's sliders as page controls. Serve the folder (`python -m http.server`) and open it.

## A Geometry Nodes scene, with sliders

`agent.web_page` writes a scene as one self-contained page (three.js, orbit controls) with a slider
for any modifier input, and it runs headless:

```python
agent.web_page("level.html", title="Canyon Crossing", sliders=[
    {"object": "Courtyard", "input": "Doorways", "values": [0, 1, 2, 3, 4]},
    {"object": "Trail", "input": "Gap Depth", "values": [1.2, 4, 20], "unit": "m"}])
```

Geometry Nodes can't run in a browser, so every slider position is built in Blender first and
exported as glTF. Each slider is tried at every value to find what it *really* changes, and sliders
that change the same objects are baked as combinations, so the page never shows a mix that couldn't
exist. [`examples/web_demo.py`](../examples/web_demo.py) turns the level above into a 5.8 MB page with
four sliders, and [`examples/web_simple.py`](../examples/web_simple.py) makes a small one.

## Code Shapes, rebuilt in the browser

A shape is written in the small [Code Shapes](code-shapes.md) language, so the browser
can build it itself: `agent.web_shape` (MCP `web_shape`) writes a page carrying the shape's text and
a JavaScript copy of the builder, and every slider rebuilds the mesh as it moves, at any value.
Nothing is baked, and the page is about 110 KB. The lamp rebuilds in 5–10 ms. **Edit the model**
opens the source on the page itself: it rebuilds as you type, the sliders follow the `param` lines,
and a mistake shows its line while the last good model stays up. **OBJ** downloads what is on
screen as quads and n-gons.

```python
agent.make("shape", TEMPLATE, name="Lamp")
agent.web_shape("lamp.html", object="Lamp", colors={"shade": [0.9, 0.55, 0.2]})
```

![The lamp template as a live page](shape_page.jpg)

The JavaScript build of the language comes with Code Shapes, and its tests hold it to the Python:
every command, at several slider values, gives the same vertices to float32 precision and the same
faces in the same order. Parts that cut other parts (`subtract`, `intersect`)
are cut in the browser by [Manifold](https://github.com/elalish/manifold) compiled to WebAssembly
(`manifold-3d`, about 600 KB, loaded from jsdelivr only when a shape has cuts), the same engine
the Python build uses, and the two give the same genus, triangle count, volume and area. Rounds and chamfers are in the profiles, so they show; bevels picked under
`finish` are Blender's and are left off.

## Showcases

The `web/` folder has a few standalone graphics showcases (a raymarched citadel, a procedural planet,
a million-particle simulation, a raster flythrough, a mesh editor) made alongside CodeNodes; open
them in a browser with WebGL2. Two of them load three.js from a CDN, so they need an internet
connection.
