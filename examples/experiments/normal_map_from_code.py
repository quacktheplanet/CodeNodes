"""Experiment: a normal map straight from Code Shape code. No high-poly mesh, no cage, no rays,
no Blender.

    python examples/experiments/normal_map_from_code.py out_dir

The idea being tested (see docs/design.md). In a traditional bake the low-poly and high-poly
models are two unrelated meshes, so a baker shoots rays from one to find the other, and a cage
steers the rays. In a Code Shape both come from the same code: the surface is a function of
(u, v), the detail is a function of position. So the detailed surface's normal at any texel can
simply be worked out from those functions.

It writes three .glb files from one shape: the low-poly mesh, the same mesh with the baked
normal map (tangents included), and the real displaced geometry for comparison. This is a
proof of the idea, not the feature: it handles one `surface` with one detail function.
"""
import importlib.util
import json
import os
import struct
import sys
import zlib

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
pkg = importlib.util.module_from_spec(importlib.util.spec_from_loader("codenodes", loader=None, is_package=True))
pkg.__path__ = [os.path.join(ROOT, "codenodes")]
sys.modules.setdefault("codenodes", pkg)
from codenodes.shapes import expr, language, solids  # noqa: E402

SOURCE = """
param rough 0.006 0 0.012
param grain 70 8 120
def pebble(u, v) = (0.05 * sin(v * pi) * cos(u * tau), 0.038 * sin(v * pi) * sin(u * tau), 0.032 - 0.032 * cos(v * pi))
def detail(x, y, z) = rough * (noise(x * grain, y * grain, z * grain) - 0.5) + 0.3 * rough * (noise(x * grain * 3, y * grain * 3, z * grain * 3) - 0.5)

part high
  surface pebble around 512 along 256
  displace detail(x, y, z)
"""
LOW = (32, 16)            # quads around and along on the low-poly mesh
MAP = (1024, 512)         # texels
SUPER = 2                 # the functions are sampled this many times finer, then averaged


def unit(a):
    return a / np.maximum(np.linalg.norm(a, axis=-1, keepdims=True), 1e-30)


class Skin:
    """The shape's functions, evaluated by the Code Shape kernel's own evaluator."""

    def __init__(self, source):
        self.shape = language.parse(source)
        self.scope = self.shape.values()

    def base(self, u, v):
        names = dict(self.scope, u=u, v=v)
        return np.stack([np.broadcast_to(expr.evaluate(f"(pebble(u, v))[{k}]", names), u.shape) for k in range(3)], -1)

    def frame(self, u, v, e=1e-4):
        """Position, outward normal and the directions of growing u and v on the base surface."""
        vc = np.clip(v, 2 * e, 1 - 2 * e)                 # the poles have no u direction
        p = self.base(u, v)
        du = self.base(u + e, vc) - self.base(u - e, vc)
        dv = self.base(u, vc + e) - self.base(u, vc - e)
        n = unit(np.cross(du, dv))
        return p, n, du, dv

    def height(self, p):
        names = dict(self.scope, x=p[..., 0], y=p[..., 1], z=p[..., 2])
        return np.broadcast_to(expr.evaluate("detail(x, y, z)", names), p.shape[:-1])


def low_mesh(skin):
    """A (n_v + 1) x (n_u + 1) grid: the seam column is doubled, as any UV seam must be."""
    nu, nv = LOW
    u, v = np.meshgrid(np.arange(nu + 1) / nu, np.arange(nv + 1) / nv)
    p, n, du, dv = skin.frame(u, v)
    outward = np.sign(np.sum(n * (p - p.reshape(-1, 3).mean(0)), -1).mean())
    n = n * outward
    t = unit(du - n * np.sum(n * du, -1, keepdims=True))
    # the normal map's green points up the image, which is toward smaller v here
    w = np.sign(np.sum(np.cross(n, t) * -dv, -1).mean())
    idx = np.arange((nu + 1) * (nv + 1)).reshape(nv + 1, nu + 1)
    a, b, c, d = idx[:-1, :-1], idx[:-1, 1:], idx[1:, 1:], idx[1:, :-1]
    tris = np.concatenate([np.stack([a, b, c], -1).reshape(-1, 3), np.stack([a, c, d], -1).reshape(-1, 3)])
    if outward < 0:
        tris = tris[:, ::-1]
    return {"p": p, "n": n, "t": t, "w": w, "uv": np.stack([u, v], -1), "tris": tris, "outward": outward}


def bake(skin, low):
    """For every texel: the detailed surface's normal, written in the low mesh's tangent frame
    as a renderer will interpolate it there."""
    W, H = MAP[0] * SUPER, MAP[1] * SUPER
    u, v = np.meshgrid((np.arange(W) + 0.5) / W, (np.arange(H) + 0.5) / H)
    p, n, _du, _dv = skin.frame(u, v)
    n = n * low["outward"]
    s = p + n * skin.height(p)[..., None]                 # the detailed surface, point by point
    su = np.roll(s, -1, axis=1) - np.roll(s, 1, axis=1)   # u wraps round
    sv = np.gradient(s, axis=0)
    true_normal = unit(np.cross(su, sv)) * low["outward"]
    # the low mesh's frame at this texel: its triangle's corners, blended as a renderer does
    nu, nv = LOW
    i = np.minimum((u * nu).astype(int), nu - 1)
    j = np.minimum((v * nv).astype(int), nv - 1)
    a, b = u * nu - i, v * nv - j
    first = (a >= b)[..., None]

    def blend(field):
        f00, f10, f11, f01 = field[j, i], field[j, i + 1], field[j + 1, i + 1], field[j + 1, i]
        a_, b_ = a[..., None], b[..., None]
        return np.where(first, f00 * (1 - a_) + f10 * (a_ - b_) + f11 * b_, f00 * (1 - b_) + f11 * a_ + f01 * (b_ - a_))
    N = unit(blend(low["n"]))
    T = unit(blend(low["t"]))
    T = unit(T - N * np.sum(N * T, -1, keepdims=True))
    B = np.cross(N, T) * low["w"]
    ts = np.stack([np.sum(true_normal * T, -1), np.sum(true_normal * B, -1), np.sum(true_normal * N, -1)], -1)
    ts = ts.reshape(MAP[1], SUPER, MAP[0], SUPER, 3).mean(axis=(1, 3))      # average down: anti-aliased
    return np.clip(np.round((unit(ts) * 0.5 + 0.5) * 255), 0, 255).astype(np.uint8)


def png(rgb):
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
    h, w = rgb.shape[:2]
    raw = b"".join(b"\x00" + rgb[r].tobytes() for r in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def glb(path, positions, normals, tris, uvs=None, tangents=None, normal_png=None):
    """A minimal binary glTF 2.0 writer: one mesh, one material, an optional normal texture."""
    blobs, views, accessors = [], [], []

    def add(data, target=None):
        offset = sum(len(b) for b in blobs)
        views.append({"buffer": 0, "byteOffset": offset, "byteLength": len(data), **({"target": target} if target else {})})
        blobs.append(data + b"\x00" * (-len(data) % 4))
        return len(views) - 1

    def accessor(array, kind, component, target, bounds=False):
        array = np.ascontiguousarray(array)
        entry = {"bufferView": add(array.tobytes(), target), "componentType": component, "count": len(array), "type": kind}
        if bounds:
            entry["min"], entry["max"] = array.min(0).tolist(), array.max(0).tolist()
        accessors.append(entry)
        return len(accessors) - 1
    def y_up(a):                      # Code Shapes are z-up; glTF is y-up
        a = np.asarray(a, np.float64)
        return np.concatenate([a[:, [0]], a[:, [2]], -a[:, [1]], a[:, 3:]], 1)
    attributes = {"POSITION": accessor(y_up(positions).astype(np.float32), "VEC3", 5126, 34962, True),
                  "NORMAL": accessor(y_up(normals).astype(np.float32), "VEC3", 5126, 34962)}
    if uvs is not None:
        attributes["TEXCOORD_0"] = accessor(uvs.astype(np.float32), "VEC2", 5126, 34962)
    if tangents is not None:
        attributes["TANGENT"] = accessor(y_up(tangents).astype(np.float32), "VEC4", 5126, 34962)
    indices = accessor(tris.astype(np.uint32).reshape(-1), "SCALAR", 5125, 34963)
    material = {"pbrMetallicRoughness": {"baseColorFactor": [0.62, 0.6, 0.57, 1], "metallicFactor": 0, "roughnessFactor": 0.55}}
    doc = {"asset": {"version": "2.0", "generator": "Code Shapes experiment"}, "scene": 0, "scenes": [{"nodes": [0]}],
           "nodes": [{"mesh": 0}], "materials": [material],
           "meshes": [{"primitives": [{"attributes": attributes, "indices": indices, "material": 0}]}]}
    if normal_png is not None:
        doc["images"] = [{"bufferView": add(normal_png), "mimeType": "image/png"}]
        doc["samplers"] = [{"magFilter": 9729, "minFilter": 9987, "wrapS": 10497, "wrapT": 33071}]
        doc["textures"] = [{"source": 0, "sampler": 0}]
        material["normalTexture"] = {"index": 0}
    doc["bufferViews"], doc["accessors"] = views, accessors
    binary = b"".join(blobs)
    doc["buffers"] = [{"byteLength": len(binary)}]
    text = json.dumps(doc, separators=(",", ":")).encode()
    text += b" " * (-len(text) % 4)
    with open(path, "wb") as fh:
        fh.write(struct.pack("<4sII", b"glTF", 2, 28 + len(text) + len(binary)))
        fh.write(struct.pack("<I4s", len(text), b"JSON") + text)
        fh.write(struct.pack("<I4s", len(binary), b"BIN\x00") + binary)
    return os.path.getsize(path)


def main(out):
    import time
    os.makedirs(out, exist_ok=True)
    skin = Skin(SOURCE)
    low = low_mesh(skin)
    flat = lambda a: a.reshape(-1, a.shape[-1])
    tangents = np.concatenate([flat(low["t"]), np.full((flat(low["t"]).shape[0], 1), low["w"])], 1)
    start = time.time()
    image = bake(skin, low)
    seconds = time.time() - start
    with open(os.path.join(out, "normal.png"), "wb") as fh:
        fh.write(png(image))
    sizes = {
        "low": glb(os.path.join(out, "low.glb"), flat(low["p"]), flat(low["n"]), low["tris"]),
        "low + map": glb(os.path.join(out, "low_with_normal_map.glb"), flat(low["p"]), flat(low["n"]), low["tris"],
                         flat(low["uv"]), tangents, png(image)),
    }
    # the real thing, for comparison: the kernel builds the displaced geometry
    high = skin.shape.build_parts()[0].solid
    verts = np.asarray(high.verts, np.float64)
    tris = []
    for poly in high.polygons():
        tris += [(poly[0], poly[k], poly[k + 1]) for k in range(1, len(poly) - 1)]
    sizes["high"] = glb(os.path.join(out, "high.glb"), verts, solids.vertex_normals(high), np.asarray(tris))
    print(f"baked {MAP[0]} x {MAP[1]} texels from the code in {seconds:.1f} s (numpy, one core)")
    print(f"low-poly: {len(low['tris'])} triangles; high-poly: {len(tris)} triangles")
    for name, size in sizes.items():
        print(f"  {name:10s} {size / 1024:8.0f} KB")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "normal_map_out")
