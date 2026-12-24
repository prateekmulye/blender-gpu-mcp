"""Styles: a look as a saved recipe that gives the same picture every time, and a
loop that moves the recipe toward reference pictures and measures how close it got.

- `style_recipe` writes styles/<name>/recipe.json from a look, words, references
  and exact settings. `style_apply` puts it on the scene; clearing brings back
  the scene as it was, so applying twice equals applying once.
- `style_measure` compares pictures by look, not by content (style_math.py).
- `style_match` renders small, measures, adjusts and stops at a target or a
  limit. Every render is logged with its settings and a hash of its pixels, so
  `style_replay` can repeat any step and say whether the pixels are identical.
- `style_brief` turns a recipe into words, colours, a seed and guide files for an
  image or video model. The server itself never calls a model or the network.

The drawn part of a look (flat shading, lines, brush, paper, grade) is built in
the compositor from render passes, so it works on any material and any mesh.
Same rules as ops.py: bounded arguments, workspace-only paths, no eval/exec.
"""

import hashlib
import json
import math
import os
import time

import bpy
import mathutils
import numpy as np

from . import ops as _ops
from . import outputs
from . import style_data as sd
from . import style_math as sm
from .ops import OpError, _choice, _configure_render, _fcurves, _guard_output_path, _int, _name, _num, _obj, _render_format, _scene
from .ops_handoff import _load_pixels, _save_pixels, _Saved, _sha256
from .ops_render import _kelvin
from .outputs import staged

IMAGE_EXT = (".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp")
OF = "bgmcp_style_of"          # styled copy -> the original datablock
MINE = "bgmcp_style_made"      # datablocks made only for the style
STATE = "bgmcp_style"          # what style_apply changed on the scene
MOD = "bgmcp style hold"
MATCH_PIXELS = 208             # sqrt(width * height) of the small renders in the loop


def _lin(c):
    return [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c]


def _enc(c):
    """sRGB colour to the power-2.2 space the grade works in."""
    return [x ** (1 / 2.2) for x in _lin(c)]


# ---------------------------------------------------------------- files

def _inside(rel, key, exts):
    if not isinstance(rel, str) or not rel or os.path.isabs(rel):
        raise OpError(f"{key} must be a path relative to the workspace")
    root = os.path.realpath(_ops.WORKSPACE)
    real = os.path.realpath(os.path.join(root, rel))
    if os.path.commonpath([real, root]) != root:
        raise OpError(f"{key} is outside the workspace")
    if not real.lower().endswith(exts):
        raise OpError(f"{key} must end with one of: {', '.join(exts)}")
    if not os.path.isfile(real):
        raise OpError(f"{key}: {rel} does not exist")
    return real


def _rel(path):
    return os.path.relpath(path, os.path.realpath(_ops.WORKSPACE)).replace(os.sep, "/")


def _folder(name, *more, create=False):
    root = os.path.realpath(_ops.WORKSPACE)
    path = os.path.realpath(os.path.join(root, "styles", name, *more))
    _guard_output_path(path, root)
    if create:
        os.makedirs(path, exist_ok=True)
    return path


def _write_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
        f.write("\n")
    outputs.move(tmp, path)


def _load(name):
    path = os.path.join(_folder(name), "recipe.json")
    try:
        with open(path, encoding="utf-8") as f:
            r = json.load(f)
        values = sd.flatten(r["values"])
        seed = r["seed"]
        if r.get("schema") != sd.SCHEMA or isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed <= 1000000:
            raise sd.RecipeError("wrong schema or seed")
    except FileNotFoundError:
        raise OpError(f"no recipe named {name!r}. Make one with style_recipe.")
    except (ValueError, KeyError, TypeError) as e:
        raise OpError(f"styles/{name}/recipe.json cannot be used: {e}")
    r["values"] = values
    return r


def _save(r):
    folder = _folder(r["name"], create=True)
    out = {**r, "values": sd.nest(r["values"]), "id": sd.digest(r["values"], r["seed"])}
    _write_json(os.path.join(folder, "recipe.json"), out)
    hist = os.path.join(folder, "history")
    os.makedirs(hist, exist_ok=True)
    _write_json(os.path.join(hist, f"{r['revision']:04d}.json"), out)
    return out["id"]


def _picture(path):
    """HxWx3 floats as displayed, bottom row first. Transparent parts count as white."""
    try:
        px = _load_pixels(path)
    except RuntimeError as e:
        raise OpError(f"cannot read {_rel(path)}: {str(e)[:120]}")
    if min(px.shape[:2]) < 16:
        raise OpError(f"{_rel(path)} is too small or not a picture")
    a = px[..., 3:4]
    return np.clip(px[..., :3] * a + (1 - a), 0, 1)


def _references(args, key="references", required=True):
    refs = args.get(key) or []
    if not isinstance(refs, list) or len(refs) > 12 or (required and not refs):
        raise OpError(f"{key} must list 1 to 12 pictures")
    paths = [_inside(p, f"{key}[{i}]", IMAGE_EXT) for i, p in enumerate(refs)]
    return [{"path": _rel(p), "sha256": _sha256(p)} for p in paths], [_picture(p) for p in paths]


# ---------------------------------------------------------------- compositor graph

class _Graph:
    """A few math helpers over a compositor tree, so the recipe reads like formulas."""

    def __init__(self, tree):
        self.t, self.x = tree, 0

    def node(self, kind, **attrs):
        n = self.t.nodes.new(kind)
        self.x += 40
        n.location = (self.x, -(self.x % 400))
        for k, v in attrs.items():
            setattr(n, k, v)
        return n

    def put(self, socket, v):
        if isinstance(v, bpy.types.NodeSocket):
            self.t.links.new(v, socket)
        elif isinstance(v, (tuple, list)):
            socket.default_value = (*v, 1) if len(v) == 3 and len(socket.default_value) == 4 else tuple(v)
        else:
            socket.default_value = v

    def math(self, op, *v, clamp=False):
        n = self.node("ShaderNodeMath", operation=op, use_clamp=clamp)
        for s, x in zip(n.inputs, v):
            self.put(s, x)
        return n.outputs[0]

    def vec(self, op, *v):
        n = self.node("ShaderNodeVectorMath", operation=op)
        for i, x in enumerate(v):
            self.put(n.inputs[i], x)
        return n.outputs["Value" if op in ("DOT_PRODUCT", "LENGTH", "DISTANCE") else "Vector"]

    def scale(self, a, s):
        n = self.node("ShaderNodeVectorMath", operation="SCALE")
        self.put(n.inputs[0], a)
        self.put(n.inputs["Scale"], s)
        return n.outputs["Vector"]

    def combine(self, x, y, z=0.0):
        n = self.node("ShaderNodeCombineXYZ")
        for s, v in zip(n.inputs, (x, y, z)):
            self.put(s, v)
        return n.outputs[0]

    def split(self, v):
        n = self.node("ShaderNodeSeparateXYZ")
        self.put(n.inputs[0], v)
        return n.outputs[0], n.outputs[1], n.outputs[2]

    def lum(self, c):
        return self.vec("DOT_PRODUCT", c, (0.2126, 0.7152, 0.0722))

    def smooth(self, v, lo, hi):
        n = self.node("ShaderNodeMapRange", interpolation_type="SMOOTHSTEP")
        self.put(n.inputs["Value"], v)
        self.put(n.inputs["From Min"], lo)
        self.put(n.inputs["From Max"], hi)
        return n.outputs[0]

    def mix(self, fac, a, b):
        """a at 0, b at 1, for colours and vectors."""
        return self.vec("ADD", self.scale(a, self.math("SUBTRACT", 1.0, fac)), self.scale(b, fac))

    def power(self, c, g):
        n = self.node("ShaderNodeGamma")
        self.put(n.inputs[0], self.vec("MAXIMUM", c, (0, 0, 0)))
        n.inputs[1].default_value = g
        return n.outputs[0]

    def noise(self, coord, scale, detail=2.0, color=False):
        n = self.node("ShaderNodeTexNoise", noise_dimensions="3D")
        self.put(n.inputs["Vector"], coord)
        self.put(n.inputs["Scale"], scale)
        n.inputs["Detail"].default_value = detail
        return n.outputs["Color" if color else 0]

    def shift(self, img, x, y):
        """The picture moved by part of a pixel. A constant move snaps to whole pixels in the
        compositor, so the offset is given per pixel (self.zero is a picture of zeros)."""
        return self.displace(img, self.vec("ADD", self.zero, self.combine(x, y)))

    def displace(self, img, by):
        n = self.node("CompositorNodeDisplace")
        self.put(n.inputs["Image"], img)
        self.put(n.inputs["Displacement"], by)
        n.inputs["Extension X"].default_value = n.inputs["Extension Y"].default_value = "Extend"
        return n.outputs[0]

    def blur(self, img, px):
        n = self.node("CompositorNodeBlur")
        self.put(n.inputs["Image"], img)
        self.put(n.inputs["Size"], self.combine(px, px))
        return n.outputs[0]


def _passes(v):
    want = set()
    if v["cel.steps"] or v["line.amount"] and v["line.color_edge"]:
        want |= {"diffuse_color", "glossy_color", "transmission_color"}
    if v["line.amount"]:
        want |= {"z", "normal"}
    return want


def _build_compositor(sc, vl, v, seed, source_group):
    """The drawn part of the recipe as one node tree, or None when the recipe leaves the render alone."""
    grade = any(v[k] != sd.SETTINGS[k]["default"] for k in sd.SETTINGS if k.startswith("grade.") and k not in ("grade.view", "texture.kind"))
    drawn = v["cel.steps"] or v["line.amount"] or v["paint.amount"] or v["paint.wobble"] or v["texture.amount"] \
        or v["screen.kind"] != "none" and v["screen.amount"]
    lens = v["lens.bloom"] or v["lens.vignette"] or v["lens.grain"] or v["lens.soften"]
    if not (grade or drawn or lens or v["tones.amount"]):
        return None
    tree = bpy.data.node_groups.new("Look (bgmcp)", "CompositorNodeTree")
    tree[MINE] = True
    try:
        tree.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
        g = _Graph(tree)
        rl = g.node("CompositorNodeRLayers", scene=sc, layer=vl.name)
        img = rl.outputs["Image"]
        # Everything is sized from the picture's height, read inside the graph, so one
        # recipe serves every resolution.
        info = g.node("CompositorNodeImageInfo")
        g.put(info.inputs[0], img)
        W, H, _ = g.split(info.outputs["Resolution"] if "Resolution" in info.outputs else info.outputs["Dimensions"])
        coords = g.node("CompositorNodeImageCoordinates")
        g.put(coords.inputs[0], img)
        page = g.scale(coords.outputs["Pixel"], g.math("DIVIDE", 1.0, H))   # height = 1
        g.zero = g.scale(page, 0.0)
        frame = g.node("ShaderNodeValue", name="Style frame", label="Style frame").outputs[0]
        still = g.combine(0.137 * (seed % 997), 0.311 * (seed % 991), 0.0)
        # New paper for each held pose when the drawing boils, one sheet for the shot otherwise.
        redraw = g.combine(0.0, 0.0, g.math("MULTIPLY", frame, 7.31 if v["motion.boil"] else 0.0))
        sheet = g.vec("ADD", g.vec("ADD", page, still), redraw)
        px = lambda k: g.math("MULTIPLY", H, v[k] / 1000.0)  # noqa: E731

        albedo = None
        if "diffuse_color" in _passes(v):
            parts = [rl.outputs.get(n) for n in ("Diffuse Color", "Glossy Color", "Specular Color", "Transmission Color")]
            parts = [p for p in parts if p]
            albedo = parts[0]
            for p in parts[1:]:
                albedo = g.vec("ADD", albedo, p)
        cur = img
        if v["cel.steps"]:
            cur = _cel(g, cur, albedo, v)
        lines = _lines(g, rl, albedo, v, px("line.width")) if v["line.amount"] else None
        if v["paint.wobble"]:
            cur = g.displace(cur, _wobble(g, sheet, px("paint.wobble"), 1000.0 / (3.5 * v["paint.size"]), 0.0))
        if v["paint.amount"] and v["paint.variety"]:
            # Every dab gets its own lightness and tint; the brush filter then turns them into strokes.
            dab = g.noise(g.vec("ADD", g.vec("MULTIPLY", sheet, (0.55, 1.6, 1.0)), (5.3, 1.1, 0.0)), 1000.0 / (1.6 * v["paint.size"]), 1.0, color=True)
            dab = g.vec("SUBTRACT", dab, (0.5, 0.5, 0.5))
            mono = g.lum(dab)
            k = 3.0 * v["paint.variety"]
            cur = g.vec("MULTIPLY", cur, g.vec("MAXIMUM", g.vec("ADD", g.scale(g.combine(mono, mono, mono), k), g.vec("MULTIPLY_ADD", dab, (0.45 * k,) * 3, (1, 1, 1))), (0, 0, 0)))
        if v["paint.amount"]:
            k = g.node("CompositorNodeKuwahara")
            g.put(k.inputs["Image"], cur)
            g.put(k.inputs["Size"], g.math("MULTIPLY", px("paint.size"), 0.5))
            k.inputs["Type"].default_value = "Anisotropic"
            k.inputs["Uniformity"].default_value = 3
            k.inputs["Sharpness"].default_value = v["paint.sharpness"]
            cur = k.outputs[0] if v["paint.amount"] >= 1 else g.mix(v["paint.amount"], cur, k.outputs[0])
        if v["screen.kind"] != "none" and v["screen.amount"]:
            cur = _screen(g, cur, page, H, v)
        if lines is not None:
            if v["line.wobble"]:
                lines = g.displace(lines, _wobble(g, sheet, px("line.wobble"), 26.0, 3.7))
            cur = g.mix(g.math("MULTIPLY", lines, v["line.amount"], clamp=True), cur, tuple(_lin(v["line.color"])))
        if v["texture.amount"]:
            cells = 1000.0 / v["texture.size"]
            n = g.noise(sheet, cells * 0.5, 5.0)
            if v["texture.kind"] == "canvas":
                x, y, _ = g.split(g.scale(page, math.pi * cells))
                weave = g.math("MULTIPLY", g.math("SINE", x), g.math("SINE", y))
                n = g.math("ADD", g.math("MULTIPLY", n, 0.6), g.math("MULTIPLY_ADD", weave, 0.16, 0.2))
            cur = g.scale(cur, g.math("MAXIMUM", g.math("MULTIPLY_ADD", g.math("SUBTRACT", n, 0.5), 2.2 * v["texture.amount"], 1.0), 0.0))
        if v["lens.soften"]:
            cur = g.blur(cur, px("lens.soften"))
        if v["lens.bloom"]:
            b = g.node("CompositorNodeGlare")
            g.put(b.inputs["Image"], cur)
            for key, x in (("Type", "Bloom"), ("Quality", "High"), ("Threshold", 0.7), ("Smoothness", 0.5), ("Strength", v["lens.bloom"]), ("Size", 0.6)):
                b.inputs[key].default_value = x
            cur = b.outputs["Image"]
        if grade or v["tones.amount"] or v["lens.vignette"] or v["lens.grain"]:
            cur = _grade(g, cur, coords.outputs["Normalized"], page, frame, H, seed, v)
        out = g.node("NodeGroupOutput")
        g.put(out.inputs[0], cur)
    except Exception:
        bpy.data.node_groups.remove(tree)
        raise
    # The number of the current pose, as a plain animation curve (no driver, no script).
    val = tree.nodes["Style frame"].outputs[0]
    val.default_value = 0.0
    val.keyframe_insert("default_value", frame=0)
    for fc in _fcurves(tree.animation_data):
        while fc.modifiers:
            fc.modifiers.remove(fc.modifiers[0])
        gen = fc.modifiers.new("GENERATOR")
        gen.coefficients = (0.0, 1.0)
        _hold(fc, v["motion.hold"], sc.frame_start)
    if source_group is not None:
        tree[OF] = source_group
    return tree


def _wobble(g, sheet, px, scale, offset):
    n = g.noise(g.vec("ADD", sheet, (offset, offset, 0.0)), scale, 1.5, color=True)
    return g.vec("MULTIPLY", g.scale(g.vec("SUBTRACT", n, (0.5, 0.5, 0.5)), g.math("MULTIPLY", px, 4.0)), (1, 1, 0))


def _cel(g, img, albedo, v):
    """Light on each surface = picture / surface colour. Cut it into steps, keep the hue."""
    base = g.lum(albedo)
    ratio = g.math("DIVIDE", g.lum(img), g.math("MAXIMUM", base, 0.004))
    n = v["cel.steps"]
    u = g.math("MULTIPLY", g.math("DIVIDE", ratio, v["cel.level"], clamp=True), n * 0.9999)
    k = g.math("FLOOR", u)
    ramp = g.smooth(g.math("SUBTRACT", u, k), 1.0 - max(0.02, v["cel.softness"]), 1.0)
    level = g.math("DIVIDE", g.math("ADD", k, ramp), n - 1.0, clamp=True)
    target = g.math("MULTIPLY_ADD", level, 1.0 - v["cel.shadow"], v["cel.shadow"])
    hue = g.scale(img, g.math("DIVIDE", 1.0, g.math("MAXIMUM", ratio, 0.004)))
    lit = g.mix(g.smooth(ratio, 0.02, 0.12), albedo, hue)
    return g.mix(g.smooth(base, 0.002, 0.006), img, g.scale(lit, target))


def _lines(g, rl, albedo, v, width):
    """Lines from depth, normals and surface colour. Inverse depth is straight across any flat
    surface, so its second difference is zero there and only real gaps draw a line."""
    half = g.math("MULTIPLY", g.math("MAXIMUM", width, 0.8), 0.5)
    diag = g.math("MULTIPLY", half, 0.7071)
    inv = g.math("DIVIDE", 1.0, g.math("MAXIMUM", rl.outputs["Depth"], 1e-4))
    normal, found = rl.outputs["Normal"], None
    neg = lambda s: g.math("MULTIPLY", s, -1.0)  # noqa: E731
    for x, y in ((half, 0.0), (0.0, half), (diag, diag), (diag, neg(diag))):
        mx = neg(x) if not isinstance(x, float) else 0.0
        my = neg(y) if not isinstance(y, float) else 0.0
        both = lambda s, x=x, y=y, mx=mx, my=my: (g.shift(s, x, y), g.shift(s, mx, my))  # noqa: E731
        hits = []
        if v["line.outline"]:
            a, b = both(inv)
            bend = g.math("ABSOLUTE", g.math("SUBTRACT", g.math("ADD", a, b), g.math("MULTIPLY", inv, 2.0)))
            top = g.math("MAXIMUM", g.math("MAXIMUM", a, b), g.math("MAXIMUM", inv, 1e-7))
            # A depth sample lands anywhere inside its pixel. On a slanted floor that alone bends
            # the line a little, by at most one pixel of slope, which does not count.
            slope = g.math("MULTIPLY", g.math("ABSOLUTE", g.math("SUBTRACT", a, b)), g.math("MINIMUM", g.math("DIVIDE", 0.6, half), 0.6))
            hits.append(g.math("MULTIPLY", g.smooth(g.math("DIVIDE", g.math("SUBTRACT", bend, slope), top), 0.006, 0.02), v["line.outline"]))
        if v["line.crease"]:
            a, b = both(normal)
            hits.append(g.math("MULTIPLY", g.smooth(g.vec("DISTANCE", a, b), 0.45, 0.8), v["line.crease"]))
        if v["line.color_edge"]:
            a, b = both(g.power(albedo, 1 / 2.2))
            hits.append(g.math("MULTIPLY", g.smooth(g.vec("DISTANCE", a, b), 0.08, 0.2), v["line.color_edge"]))
        for h in hits:
            found = h if found is None else g.math("MAXIMUM", found, h)
    if found is None:
        raise OpError("line.amount needs line.outline, line.crease or line.color_edge above 0")
    # Lines thinner than a pixel get fainter instead, as they would in a large picture scaled down.
    return g.math("MULTIPLY", g.blur(found, 1.0), g.math("MINIMUM", g.math("DIVIDE", width, 0.8), 1.0))


def _screen(g, img, page, H, v):
    e = g.lum(g.power(img, 1 / 2.2))
    dark = g.math("SUBTRACT", 1.0, e, clamp=True)
    k = 2000.0 * math.pi / v["screen.size"]
    c, s = math.cos(math.radians(45)), math.sin(math.radians(45))
    a = g.math("COSINE", g.math("MULTIPLY", g.vec("DOT_PRODUCT", page, (c, s, 0)), k))
    b = g.math("COSINE", g.math("MULTIPLY", g.vec("DOT_PRODUCT", page, (-s, c, 0)), k))
    if v["screen.kind"] == "dots":
        p = g.math("MULTIPLY_ADD", g.math("ADD", a, b), 0.25, 0.5)
        ink = g.smooth(g.math("SUBTRACT", g.math("ADD", p, dark), 1.0), -0.12, 0.12)
        x = g.math("SUBTRACT", dark, 0.5)
        mean = g.math("ADD", g.math("MULTIPLY_ADD", x, 1.18, 0.5), g.math("MULTIPLY", g.math("MULTIPLY", x, x), g.math("MULTIPLY", x, -0.72)))
    else:
        one = g.smooth(g.math("SUBTRACT", g.math("ADD", g.math("MULTIPLY_ADD", a, 0.5, 0.5), dark), 1.05), -0.2, 0.2)
        two = g.smooth(g.math("SUBTRACT", g.math("ADD", g.math("MULTIPLY_ADD", b, 0.5, 0.5), dark), 1.5), -0.2, 0.2)
        ink = g.math("MAXIMUM", one, two)
        share = lambda less: g.math("DIVIDE", g.math("ARCCOSINE", g.math("SUBTRACT", 1.0, g.math(  # noqa: E731
            "MULTIPLY", g.math("SUBTRACT", dark, less, clamp=True), 2.0))), math.pi)
        mean = g.math("SUBTRACT", 1.0, g.math("MULTIPLY", g.math("SUBTRACT", 1.0, share(0.05)), g.math("SUBTRACT", 1.0, share(0.5))))
    # Below about three pixels a pattern turns into moire. Fade to its average there, which is
    # what a large picture looks like when it is scaled down.
    ink = g.mix(g.smooth(g.math("MULTIPLY", H, v["screen.size"] / 1000.0), 2.2, 3.2), g.combine(mean, mean, mean), g.combine(ink, ink, ink))
    ink = g.split(ink)[0]
    return g.scale(img, g.math("MULTIPLY_ADD", ink, -0.9 * v["screen.amount"], 1.0))


WARM, TINT = (0.34, 0.03, -0.42), (0.2, -0.24, 0.2)


def _grade(g, img, norm, page, frame, H, seed, v):
    e = g.power(img, 1 / 2.2)
    if v["grade.exposure"]:
        e = g.scale(e, 2 ** (v["grade.exposure"] / 2.2))
    if v["grade.contrast"] != 1:
        e = g.vec("MULTIPLY_ADD", e, (v["grade.contrast"],) * 3, (0.45 * (1 - v["grade.contrast"]),) * 3)
        e = g.vec("MAXIMUM", e, (0, 0, 0))
    if v["grade.saturation"] != 1:
        L = g.lum(e)
        e = g.vec("MAXIMUM", g.mix(v["grade.saturation"], g.combine(L, L, L), e), (0, 0, 0))
    if v["tones.amount"]:
        L = g.lum(e)
        dark, mid, light = (tuple(_enc(v[f"tones.{t}"])) for t in ("dark", "mid", "light"))
        low = g.mix(g.math("MULTIPLY", L, 2.0, clamp=True), dark, mid)
        three = g.mix(g.math("MULTIPLY_ADD", L, 2.0, -1.0, clamp=True), low, light)
        e = g.mix(v["tones.amount"], e, three)
    w, t = v["grade.warmth"], v["grade.tint"]
    if w or t:
        e = g.vec("MULTIPLY", e, tuple(1 + w * a + t * b for a, b in zip(WARM, TINT)))
    if v["grade.black"]:
        e = g.vec("MULTIPLY_ADD", e, (1 - v["grade.black"],) * 3, (v["grade.black"],) * 3)
    w, t = v["grade.shadow_warmth"], v["grade.shadow_tint"]
    if w or t:
        shade = g.math("SUBTRACT", 1.0, g.lum(e), clamp=True)
        e = g.vec("ADD", e, g.scale(tuple(0.6 * (w * a + t * b) for a, b in zip(WARM, TINT)), g.math("MULTIPLY", shade, shade)))
    if v["lens.vignette"]:
        r = g.vec("LENGTH", g.vec("MULTIPLY_ADD", norm, (1, 1, 0), (-0.5, -0.5, 0)))
        e = g.scale(e, g.math("MULTIPLY_ADD", g.smooth(r, 0.25, 0.8), -v["lens.vignette"], 1.0))
    if v["lens.grain"]:
        grain = g.math("MULTIPLY", H, v["lens.grain_size"] / 1000.0)
        cell = g.math("MAXIMUM", grain, 1.0)
        at = g.vec("FLOOR", g.scale(page, g.math("DIVIDE", H, cell)))
        n = g.node("ShaderNodeTexWhiteNoise", noise_dimensions="4D")
        g.put(n.inputs["Vector"], at)
        g.put(n.inputs["W"], g.math("MULTIPLY_ADD", frame, 1.618, float(seed % 9973)))
        d = g.math("MULTIPLY", g.math("SUBTRACT", n.outputs[0], 0.5),
                   g.math("MULTIPLY", g.math("MINIMUM", grain, 1.0), 0.45 * v["lens.grain"]))   # grains smaller than a pixel average out
        e = g.vec("ADD", e, g.combine(d, d, d))
    return g.power(e, 2.2)


# ---------------------------------------------------------------- scene parts

def _hold(fc, step, start):
    if step > 1:
        m = fc.modifiers.new("STEPPED")
        m.frame_step = step
        m.frame_offset = start
        m.name = MOD


def _rig(sc, v, made):
    # yaw: where the camera stands, seen from the subject. Looking straight down there is no
    # such direction, so the bottom of the picture stands in for it.
    turn = sc.camera.matrix_world.to_3x3()
    back = turn @ mathutils.Vector((0, 0, 1))
    if back.to_2d().length < 0.05:
        back = turn @ mathutils.Vector((0, -1, 0))
    yaw = math.atan2(back.x, back.y)
    key = v["light.key"]
    k = 5600 * 2 ** (-1.3 * v["light.warmth"]) if v["light.warmth"] > 0 else 5600 * 2 ** (-2.0 * v["light.warmth"])
    warm = [a / b for a, b in zip(_lin(_kelvin(k)), _lin(_kelvin(5600)))]
    top = max(warm)
    warm = [c / top for c in warm]
    az, el = v["light.azimuth"], v["light.elevation"]
    for label, a, e, power, size, color in (
            ("Key", az, el, key, v["light.softness"], warm),
            ("Fill", az + (100 if az <= 0 else -100), 20, key * v["light.fill"], 90, (1, 1, 1)),
            ("Rim", az + 180, 35, key * v["light.rim"], 6, (1, 1, 1))):
        if power <= 0:
            continue
        ld = bpy.data.lights.new(f"Look {label}", "SUN")
        ld.energy, ld.angle, ld.color = power, math.radians(max(size, 0.0)), color
        o = bpy.data.objects.new(f"Look {label}", ld)
        o[MINE] = True
        sc.collection.objects.link(o)
        # Negative azimuth is camera left: standing at the camera, left is clockwise seen from above.
        t, up = yaw - math.radians(a), math.radians(e)
        o.rotation_euler = mathutils.Vector((math.sin(t) * math.cos(up), math.cos(t) * math.cos(up), math.sin(up))).to_track_quat("Z", "Y").to_euler()
        made.append(o.name)


def _style_world(sc, v):
    rig, grad = v["light.mode"] == "rig", v["background.mode"] == "gradient"
    if not rig and not grad:
        return
    old = sc.world
    w = old.copy() if old else bpy.data.worlds.new("World")
    w.name = "Look World"
    w[MINE] = True
    if old:
        w[OF] = old
    if getattr(w, "node_tree", None) is None:
        w.use_nodes = True
    nt = w.node_tree
    out = next((n for n in nt.nodes if n.bl_idname == "ShaderNodeOutputWorld" and n.is_active_output), None) or nt.nodes.new("ShaderNodeOutputWorld")
    source = out.inputs["Surface"].links[0].from_socket if out.inputs["Surface"].links else None
    if rig or source is None:
        bg = nt.nodes.new("ShaderNodeBackground")
        bg.inputs["Color"].default_value = (1, 1, 1, 1)
        bg.inputs["Strength"].default_value = v["light.ambient"] if rig else 0.0
        light = bg.outputs[0]
        for link in list(out.inputs["Volume"].links) if rig else ():
            nt.links.remove(link)
    else:
        light = source
    seen = source or light
    if grad:
        tc = nt.nodes.new("ShaderNodeTexCoord")
        sep = nt.nodes.new("ShaderNodeSeparateXYZ")
        nt.links.new(tc.outputs["Window"], sep.inputs[0])
        mix = nt.nodes.new("ShaderNodeMix")
        mix.data_type = "RGBA"
        a, b, f = mix.inputs[6], mix.inputs[7], mix.inputs[0]
        a.default_value, b.default_value = (*_lin(v["background.bottom"]), 1), (*_lin(v["background.top"]), 1)
        nt.links.new(sep.outputs["Y"], f)
        bg = nt.nodes.new("ShaderNodeBackground")
        nt.links.new(mix.outputs[2], bg.inputs["Color"])
        seen = bg.outputs[0]
    lp = nt.nodes.new("ShaderNodeLightPath")
    ms = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(lp.outputs["Is Camera Ray"], ms.inputs[0])
    nt.links.new(light, ms.inputs[1])
    nt.links.new(seen, ms.inputs[2])
    nt.links.new(ms.outputs[0], out.inputs["Surface"])
    sc.world = w


def _material_active(v):
    return any(v[k] != sd.SETTINGS[k]["default"] for k in
               ("material.color_mix", "material.saturation", "material.roughness_mix", "material.metal", "material.bump",
                "material.subsurface")) or (v["material.palette"] and v["material.palette_mix"])


def _surfaces(sc):
    return [o for o in sc.objects if o.type in ("MESH", "CURVE", "SURFACE", "META", "FONT") and not o.hide_render]


def _scene_size(sc):
    size = sorted(max(o.dimensions) for o in _surfaces(sc)) or [1.0]
    return size[len(size) // 2] or 1.0   # the middle object, so a huge ground plane does not count


def _style_materials(sc, v, seed):
    if not _material_active(v):
        return 0, 0
    copies, skipped = {}, 0
    unit = _scene_size(sc)
    slots = []
    for o in _surfaces(sc):
        if not o.material_slots:
            if o.data.library or o.library:
                skipped += 1
                continue
            o.data.materials.append(None)
            o.data[MINE + "_slot"] = True
        for s in o.material_slots:
            slots.append(s)
    originals = sorted({s.material.name for s in slots if s.material})
    colors = {n: _principled_color(bpy.data.materials[n]) for n in originals}
    picks = _palette_picks(colors, v["material.palette"]) if v["material.palette"] else {}
    for s in slots:
        m = s.material
        if m is not None and m.get(MINE):
            continue
        key = m.name if m else None
        if key not in copies:
            copies[key] = _style_material(m, v, unit, seed, picks.get(key))
            if copies[key] is None:
                skipped += 1
        if copies[key] is not None:
            s.material = copies[key]
    return sum(c is not None for c in copies.values()), skipped


def _principled(m):
    if m is None or getattr(m, "node_tree", None) is None:
        return []
    return [n for n in m.node_tree.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled"]


def _principled_color(m):
    p = _principled(m)
    return list(p[0].inputs["Base Color"].default_value)[:3] if p else [0.8, 0.8, 0.8]


def _palette_picks(colors, palette):
    """Each material takes the closest palette colour that is not already crowded."""
    room = {i: -(-max(len(colors), 1) // len(palette)) for i in range(len(palette))}
    lab = sm.lab(np.array([[palette]], dtype=np.float64).reshape(1, -1, 3))[0]
    todo = []
    for name, c in colors.items():
        s = [12.92 * x if x <= 0.0031308 else 1.055 * min(x, 1) ** (1 / 2.4) - 0.055 for x in c]
        mine = sm.lab(np.array([[s]], dtype=np.float64))[0, 0]
        for i, p in enumerate(lab):
            todo.append((round(float(np.linalg.norm(mine - p)), 6), name, i))
    picks = {}
    for _, name, i in sorted(todo):
        if name not in picks and room[i] > 0:
            picks[name] = palette[i]
            room[i] -= 1
    return picks


def _style_material(m, v, unit, seed, pick):
    if m is None:
        c = bpy.data.materials.new("Look plain")
        if getattr(c, "node_tree", None) is None:
            c.use_nodes = True
        if not _principled(c):
            p = c.node_tree.nodes.new("ShaderNodeBsdfPrincipled")
            out = next((n for n in c.node_tree.nodes if n.bl_idname == "ShaderNodeOutputMaterial"), None) or c.node_tree.nodes.new("ShaderNodeOutputMaterial")
            c.node_tree.links.new(p.outputs[0], out.inputs["Surface"])
    else:
        if not _principled(m):
            return None
        c = m.copy()
        c.name = f"Look {m.name}"[:63]
        c[OF] = m
    c[MINE] = True
    nt = c.node_tree

    def blend(sock, fac, value):
        """socket = mix(what it had, value, fac), also when it is fed by a texture."""
        if fac <= 0:
            return
        if not sock.links:
            d = sock.default_value
            sock.default_value = [a + (b - a) * fac for a, b in zip(d, value)] if hasattr(d, "__len__") else d + (value - d) * fac
            return
        mix = nt.nodes.new("ShaderNodeMix")
        color = hasattr(sock.default_value, "__len__")
        mix.data_type = "RGBA" if color else "FLOAT"
        a, b, out = (mix.inputs[6], mix.inputs[7], mix.outputs[2]) if color else (mix.inputs[2], mix.inputs[3], mix.outputs[0])
        mix.inputs[0].default_value = fac
        nt.links.new(sock.links[0].from_socket, a)
        b.default_value = value
        nt.links.new(out, sock)

    for p in _principled(c):
        col = p.inputs["Base Color"]
        if v["material.saturation"] != 1:
            hs = nt.nodes.new("ShaderNodeHueSaturation")
            hs.inputs["Saturation"].default_value = v["material.saturation"]
            if col.links:
                nt.links.new(col.links[0].from_socket, hs.inputs["Color"])
            else:
                hs.inputs["Color"].default_value = col.default_value
            nt.links.new(hs.outputs[0], col)
        if pick is not None:
            blend(col, v["material.palette_mix"], (*_lin(pick), 1))
        blend(col, v["material.color_mix"], (*_lin(v["material.color"]), 1))
        blend(p.inputs["Roughness"], v["material.roughness_mix"], v["material.roughness"])
        blend(p.inputs["Metallic"], 1 - v["material.metal"], 0.0)
        if v["material.metal"] == 0 and v["material.roughness_mix"] == 1 and v["material.roughness"] >= 0.9:
            # Fully drawn looks: no mirror reflections and no glass, only colour and light.
            blend(p.inputs["Coat Weight"], 1.0, 0.0)
            blend(p.inputs["Transmission Weight"], 1.0, 0.0)
        if v["material.subsurface"]:
            blend(p.inputs["Subsurface Weight"], 1.0, v["material.subsurface"])
            p.inputs["Subsurface Scale"].default_value = 0.08 * unit
        if v["material.bump"]:
            size = v["material.bump_size"] / 1000.0 * unit
            tc = nt.nodes.new("ShaderNodeTexCoord")
            off = nt.nodes.new("ShaderNodeVectorMath")
            nt.links.new(tc.outputs["Object"], off.inputs[0])
            off.inputs[1].default_value = (seed % 97 * size, seed % 89 * size, seed % 83 * size)
            big, small = nt.nodes.new("ShaderNodeTexNoise"), nt.nodes.new("ShaderNodeTexNoise")
            for n, s, d in ((big, 1.0, 1.0), (small, 9.0, 3.0)):
                nt.links.new(off.outputs[0], n.inputs["Vector"])
                n.inputs["Scale"].default_value = s / size
                n.inputs["Detail"].default_value = d
            add = nt.nodes.new("ShaderNodeMath")
            add.operation = "MULTIPLY_ADD"
            nt.links.new(small.outputs[0], add.inputs[0])
            add.inputs[1].default_value = 0.09
            nt.links.new(big.outputs[0], add.inputs[2])
            bump = nt.nodes.new("ShaderNodeBump")
            bump.inputs["Strength"].default_value = v["material.bump"]
            bump.inputs["Distance"].default_value = 0.8 * size
            nt.links.new(add.outputs[0], bump.inputs["Height"])
            if p.inputs["Normal"].links:
                nt.links.new(p.inputs["Normal"].links[0].from_socket, bump.inputs["Normal"])
            nt.links.new(bump.outputs[0], p.inputs["Normal"])
    return c


def _actions(sc, cameras):
    """Every (action, slot) that moves something in the scene."""
    seen, out = set(), []

    def add(ad):
        if ad and ad.action:
            for fc in _fcurves(ad):
                if fc.as_pointer() not in seen:
                    seen.add(fc.as_pointer())
                    out.append(fc)

    for o in sc.objects:
        if o.type == "CAMERA" and not cameras:
            continue
        add(o.animation_data)
        if o.data is not None:
            add(getattr(o.data, "animation_data", None))
            add(getattr(getattr(o.data, "shape_keys", None), "animation_data", None))
        for s in o.material_slots:
            if s.material:
                add(s.material.animation_data)
                add(getattr(s.material.node_tree, "animation_data", None))
    return out


def _clear(sc):
    """Undo style_apply completely. Safe to call when nothing is applied."""
    had = STATE in sc
    for m in list(bpy.data.materials):
        if not m.get(MINE):
            continue
        original = m.get(OF)
        for o in bpy.data.objects:
            for s in getattr(o, "material_slots", ()):
                if s.material == m:
                    s.material = original
        bpy.data.materials.remove(m)
    for coll in (bpy.data.meshes, bpy.data.curves, bpy.data.metaballs):
        for d in coll:
            if d.get(MINE + "_slot"):
                del d[MINE + "_slot"]
                if len(d.materials) == 1 and d.materials[0] is None:
                    d.materials.clear()
    for o in list(sc.objects):
        if o.get(MINE):
            data = o.data
            bpy.data.objects.remove(o)
            if data and not data.users:
                bpy.data.lights.remove(data)
        elif "bgmcp_style_hid" in o:
            o.hide_render = False
            del o["bgmcp_style_hid"]
    w = sc.world
    if w and w.get(MINE):
        sc.world = w.get(OF)
        bpy.data.worlds.remove(w)
    group = sc.compositing_node_group
    if group and group.get(MINE):
        sc.compositing_node_group = group.get(OF)
        act = group.animation_data.action if group.animation_data else None   # drives moving grain and paper
        bpy.data.node_groups.remove(group)
        if act and not act.users:
            bpy.data.actions.remove(act)
    for act in bpy.data.actions:
        for layer in act.layers:
            for strip in layer.strips:
                for bag in getattr(strip, "channelbags", ()):
                    for fc in bag.fcurves:
                        for m in [m for m in fc.modifiers if m.name == MOD]:
                            fc.modifiers.remove(m)
    if had:
        s = json.loads(sc[STATE])
        vs = sc.view_settings
        for attr, val in s["view"]:
            setattr(vs, attr, val)
        for attr, val in s["render"]:
            setattr(sc.render, attr, val)
        vl = sc.view_layers.get(s["layer"])
        for attr, val in s["passes"] if vl else ():
            setattr(vl, attr, val)
        cam = bpy.data.objects.get(s["camera"]["name"]) if s.get("camera") else None
        if cam:
            c = s["camera"]
            cam.data.lens, cam.data.dof.use_dof = c["lens"], c["use_dof"]
            cam.data.dof.aperture_fstop, cam.data.dof.focus_distance = c["fstop"], c["distance"]
            cam.data.dof.focus_object = bpy.data.objects.get(c["focus"]) if c["focus"] else None
            cam.location = c["location"]
        del sc[STATE]
    return had


def _subject_depth(sc, cam, subject):
    view = cam.matrix_world.normalized().inverted()
    objs = [_obj(subject)] if subject else [o for o in _surfaces(sc) if max(o.dimensions) > 0]
    best = None
    for o in objs:
        c = sum((o.matrix_world @ mathutils.Vector(b) for b in o.bound_box), mathutils.Vector()) / 8
        p = view @ c
        if p.z < 0:
            off = math.hypot(p.x, p.y) / -p.z
            if best is None or off < best[0]:
                best = (off, -p.z)
    return best[1] if best else None


def _apply(sc, v, seed, subject=None):
    _clear(sc)
    vl = bpy.context.view_layer
    vs, r = sc.view_settings, sc.render
    notes = []
    passes = [_ops_pass(p) for p in sorted(_passes(v))]
    state = {"view": [[a, getattr(vs, a)] for a in ("view_transform", "look", "exposure", "gamma")],
             "render": [[a, getattr(r, a)] for a in ("use_motion_blur", "motion_blur_shutter", "fps", "fps_base", "use_compositing", "film_transparent")],
             "layer": vl.name, "passes": [[a, getattr(vl, a)] for a in passes]}
    cam = sc.camera
    if cam is None:
        raise OpError("the scene needs a camera first (set_camera)")
    if cam.type == "CAMERA":
        d = cam.data
        state["camera"] = {"name": cam.name, "lens": d.lens, "use_dof": d.dof.use_dof, "fstop": d.dof.aperture_fstop,
                           "distance": d.dof.focus_distance, "focus": d.dof.focus_object.name if d.dof.focus_object else None,
                           "location": list(cam.location)}
    sc[STATE] = json.dumps(state)
    try:
        view = {"agx": "AgX", "standard": "Standard", "filmic": "Filmic"}[v["grade.view"]]
        try:
            vs.view_transform = view
            vs.look = "None"
        except TypeError:
            raise OpError(f"this Blender has no {view} view")
        vs.exposure, vs.gamma = 0.0, 1.0
        if v["light.mode"] == "rig":
            for o in sc.objects:
                if o.type == "LIGHT" and not o.hide_render:
                    o.hide_render = True
                    o["bgmcp_style_hid"] = True
        made = []
        if v["camera.lens_mm"] or v["camera.fstop"]:
            depth = _subject_depth(sc, cam, subject)
            if depth is None:
                notes.append("camera settings skipped: nothing stands in front of the camera")
            else:
                if v["camera.lens_mm"]:
                    if cam.data.type != "PERSP" or cam.parent or cam.constraints or (cam.animation_data and cam.animation_data.action):
                        notes.append("camera.lens_mm skipped: it needs a perspective camera without its own motion, parent or constraints")
                    else:
                        new = depth * v["camera.lens_mm"] / cam.data.lens
                        cam.location = cam.location + cam.matrix_world.to_3x3().normalized() @ mathutils.Vector((0, 0, new - depth))
                        cam.data.lens, depth = v["camera.lens_mm"], new
                        bpy.context.view_layer.update()
                if v["camera.fstop"]:
                    cam.data.dof.use_dof = True
                    cam.data.dof.focus_object = None
                    cam.data.dof.focus_distance, cam.data.dof.aperture_fstop = depth, v["camera.fstop"]
        if v["light.mode"] == "rig":
            _rig(sc, v, made)
        _style_world(sc, v)
        if v["background.mode"] == "gradient":
            r.film_transparent = False
        styled, skipped = _style_materials(sc, v, seed)
        if skipped:
            notes.append(f"{skipped} material(s) kept as they are: no Principled BSDF to restyle")
        for a in passes:
            setattr(vl, a, True)
        old = sc.compositing_node_group
        group = _build_compositor(sc, vl, v, seed, old)
        if group is not None:
            if old is not None:
                notes.append("the scene's own compositor is set aside while the style is on")
            sc.compositing_node_group = group
            r.use_compositing = True
        if v["motion.blur"] >= 0:
            r.use_motion_blur = v["motion.blur"] > 0
            if v["motion.blur"] > 0:
                r.motion_blur_shutter = v["motion.blur"]
        if v["motion.fps"]:
            r.fps, r.fps_base = v["motion.fps"], 1.0
        held = 0
        if v["motion.hold"] > 1:
            for fc in _actions(sc, v["motion.hold_camera"]):
                _hold(fc, v["motion.hold"], sc.frame_start)
                held += 1
            if any(o.modifiers and any(m.type in ("CLOTH", "SOFT_BODY", "FLUID", "PARTICLE_SYSTEM") for m in o.modifiers) or o.rigid_body for o in sc.objects):
                notes.append("simulations are not held by motion.hold: turn them into keys first (sim_to_keys)")
        # Edits to node trees and curves must reach the renderer.
        sc.frame_set(sc.frame_current, subframe=sc.frame_subframe)
    except Exception:
        _clear(sc)
        raise
    return {"lights": made, "materials": styled, "held_curves": held, "notes": notes}


def _ops_pass(p):
    return {"z": "use_pass_z", "normal": "use_pass_normal", "diffuse_color": "use_pass_diffuse_color",
            "glossy_color": "use_pass_glossy_color", "transmission_color": "use_pass_transmission_color"}[p]


# ---------------------------------------------------------------- small renders

RENDER_ATTRS = ("engine resolution_x resolution_y resolution_percentage film_transparent filepath use_border "
                "use_file_extension use_multiview use_persistent_data use_sequencer pixel_aspect_x pixel_aspect_y")
CYCLES_ATTRS = ("device samples use_adaptive_sampling adaptive_threshold use_denoising denoiser denoising_use_gpu seed "
                "use_animated_seed")


def _snapshot(sc):
    keep = _Saved()
    for owner, attrs in ((sc.render, RENDER_ATTRS), (sc.render.image_settings, "media_type file_format color_mode color_depth"),
                         (getattr(sc, "cycles", None), CYCLES_ATTRS), (getattr(sc, "eevee", None), "taa_render_samples")):
        for a in attrs.split():
            if owner is not None and hasattr(owner, a):
                keep.items.append((owner, a, getattr(owner, a)))
    return keep


def _size_for(sc, v=None):
    """Size of a small render. Print dots and hatching need twice the pixels to be drawn at all."""
    side = MATCH_PIXELS * (2 if v and v["screen.kind"] != "none" and v["screen.amount"] else 1)
    k = side / math.sqrt(sc.render.resolution_x * sc.render.resolution_y)
    return max(32, round(sc.render.resolution_x * k)), max(32, round(sc.render.resolution_y * k))


def _shoot(sc, path, size, samples, seed, engine="cycles", device="auto"):
    """One small render with a fixed noise seed. Returns the picture as displayed."""
    _configure_render({"engine": engine, "device": device, "width": size[0], "height": size[1], "samples": samples})
    r = sc.render
    r.use_border = r.use_multiview = r.use_sequencer = False
    r.pixel_aspect_x = r.pixel_aspect_y = 1.0
    r.use_file_extension = True
    if engine == "cycles":
        sc.cycles.seed, sc.cycles.use_animated_seed = seed, False
        sc.cycles.use_adaptive_sampling = False
    _render_format(r.image_settings, "PNG")
    r.image_settings.color_mode, r.image_settings.color_depth = "RGB", "8"
    try:
        with staged(path) as part:
            r.filepath = part
            bpy.ops.render.render(write_still=True)
    except RuntimeError as e:
        raise OpError(f"render failed: {str(e)[:300]}")
    return _load_pixels(path)[..., :3]


def _pixel_id(px):
    """Hash of the pixels, not of the file: PNG files carry dates."""
    b = np.rint(px * 255).astype(np.uint8)
    return hashlib.sha256(repr(b.shape).encode() + b.tobytes()).hexdigest()[:16]


def _where():
    return {"blender": bpy.app.version_string, "platform": bpy.app.build_platform.decode(errors="replace")}


# ---------------------------------------------------------------- tools

def _seed_from(values, picture, keep=()):
    """Read what can be read straight from a reference: background, tones and palette."""
    back, tone = sm.backdrop(picture), sm.tones(picture)
    found = {"background.top": back["top"], "background.bottom": back["bottom"], "tones.dark": tone["dark"],
             "tones.mid": tone["mid"], "tones.light": tone["light"],
             "material.palette": [p["color"] for p in sm.palette(picture)]}
    return sd.build(base=values, changes={k: x for k, x in found.items() if k not in keep})


def op_style_recipe(args):
    name = _name(args, "name")
    path = os.path.join(_folder(name), "recipe.json")
    old = _load(name) if os.path.isfile(path) else None
    source = _name(args, "from", required=False)
    changes = args.get("set") or {}
    if not isinstance(changes, dict):
        raise OpError("set must be an object like {\"line.width\": 6}")
    refs, pics = _references(args, required=False)
    if "restore" in args:
        if old is None or set(args) - {"name", "restore"}:
            raise OpError("restore takes the name of an existing recipe and a revision, nothing else")
        rev = _int(args, "restore", 1, 1, 9999)
        try:
            with open(os.path.join(_folder(name), "history", f"{rev:04d}.json"), encoding="utf-8") as f:
                past = json.load(f)
            values, seed = sd.flatten(past["values"]), past["seed"]
        except (OSError, ValueError, KeyError):
            raise OpError(f"{name} has no revision {rev} (latest: {old['revision']})")
        refs = past.get("references", [])
    else:
        base = _load(source) if source else old
        try:
            values = sd.build(base=base["values"] if base else None, look=args.get("look"), words=args.get("words"))
            if pics:
                values = _seed_from(values, pics[0])
            values = sd.build(base=values, changes=changes)
        except sd.RecipeError as e:
            raise OpError(str(e))
        seed = _int(args, "seed", base["seed"] if base else 1, 0, 1000000)
        refs = refs or (base.get("references", []) if base else [])
    r = {"schema": sd.SCHEMA, "name": name, "revision": old["revision"] + 1 if old else 1, "seed": seed,
         "look": args.get("look") or ((old or {}).get("look")), "references": refs, "values": values}
    if old and sd.digest(old["values"], old["seed"]) == sd.digest(values, seed) and old.get("references", []) == refs:
        return {"recipe": name, "revision": old["revision"], "id": sd.digest(values, seed), "changed": {}, "note": "nothing changed"}
    rid = _save(r)
    base = old["values"] if old else sd.defaults()
    return {"recipe": name, "file": f"styles/{name}/recipe.json", "revision": r["revision"], "id": rid, "seed": seed,
            "changed": {k: b for k, (_a, b) in sd.differences(base, values).items()}, "in_words": sd.prompt(values),
            "next": "style_apply puts it on the scene; style_match moves it toward references"}


def op_style_apply(args):
    sc = _scene()
    if args.get("clear"):
        if args.get("recipe"):
            raise OpError("give either recipe or clear, not both")
        return {"cleared": _clear(sc)}
    r = _load(_name(args, "recipe"))
    done = _apply(sc, r["values"], r["seed"], _name(args, "subject", required=False))
    sc["bgmcp_style_name"] = r["name"]
    return {"recipe": r["name"], "revision": r["revision"], "id": sd.digest(r["values"], r["seed"]), **done,
            "next": "render as usual (leave out look, it would override grade.view); style_apply {\"clear\":true} brings the scene back"}


def _sequence(rel):
    root = os.path.realpath(_ops.WORKSPACE)
    folder = os.path.realpath(os.path.join(root, rel))
    if os.path.commonpath([folder, root]) != root or not os.path.isdir(folder):
        raise OpError(f"sequence: no folder {rel} in the workspace")
    names = sorted(n for n in os.listdir(folder) if n.lower().endswith(IMAGE_EXT))
    if not 2 <= len(names) <= 480:
        raise OpError("sequence needs a folder with 2 to 480 pictures, in name order")
    return [_inside(_rel(os.path.join(folder, n)), "sequence", IMAGE_EXT) for n in names]


def op_style_measure(args):
    images, seq = args.get("images"), args.get("sequence")
    if images and seq:
        raise OpError("give images or sequence, not both")
    against, refs = None, []
    if args.get("references"):
        refs, pics = _references(args)
        against = sm.average([sm.fingerprint(p) for p in pics])
    elif args.get("recipe"):
        r = _load(_name(args, "recipe"))
        if not r.get("references"):
            raise OpError(f"recipe {r['name']!r} has no references to measure against. Give references here or to style_recipe.")
        refs = r["references"]
        against = _recipe_target(r)[0]
    out, shown, motion = {}, [], None
    if seq:
        files = _sequence(seq)
        small = []
        for i, f in enumerate(files):
            small.append(sm.shrink(_picture(f), 64))
            if i % 24 == 0:
                _ops.progress(f"reading frame {i + 1} of {len(files)}")
        hold, repeats = sm.held_frames(small)
        motion = {"frames": len(files), "hold": hold, "repeated_share": repeats,
                  "says": "nothing moves" if hold is None else "new picture every frame" if hold == 1 else f"each pose is held {hold} frames: motion.hold {hold}"}
        pick = sorted({round(i * (len(files) - 1) / 11) for i in range(12)})
        shown = [(_rel(files[i]), _picture(files[i])) for i in pick]
    elif images:
        rows, pics = _references(args, "images")
        shown = [(row["path"], p) for row, p in zip(rows, pics)]
    else:
        if against is None:
            raise OpError("give images or sequence to describe, or references or recipe to compare the scene with")
        sc = _scene()
        if sc.camera is None:
            raise OpError("the scene needs a camera first (set_camera)")
        keep = _snapshot(sc)
        path = os.path.join(_folder("_measure", create=True), "scene.png")
        try:
            shown = [("the scene now", _shoot(sc, path, _size_for(sc), 16, 1))]
        finally:
            keep.restore()
        out["render"] = _rel(path)
    prints = [sm.fingerprint(p) for _, p in shown]
    if against is None:
        first = shown[0][1]
        out["pictures"] = [{"image": n, "tones": sm.tones(p), "background": sm.backdrop(p), "palette": sm.palette(p)} for n, p in shown[:4]]
        if len(prints) > 1:
            out["alike"] = [round(100 * sm.closeness(sm.total(sm.gaps(a, prints[0]))), 1) for a in prints]
        near = _nearest_words(first)
        out["words"] = near
    else:
        rep = sm.report(sm.average(prints), against)
        out.update(rep)
        if len(prints) > 1 and not seq:
            out["each"] = {n: round(100 * sm.closeness(sm.total(sm.gaps(p, against))), 1) for (n, _), p in zip(shown, prints)}
        out["references"] = [x["path"] for x in refs]
        out["scale"] = "100 = same look, 50 = as different as two unrelated looks usually are"
    if motion:
        out["motion"] = motion
    return out


def _nearest_words(picture):
    """What a picture looks like in plain words, for a model that cannot see it."""
    c = sm.lab(sm.shrink(picture, 128))
    L, a, b = c[..., 0], c[..., 1], c[..., 2]
    sat = float(np.hypot(a, b).mean())
    out = ["dark" if L.mean() < 35 else "bright" if L.mean() > 68 else "medium brightness"]
    spread = float(np.quantile(L, 0.95) - np.quantile(L, 0.05))
    out.append("high contrast" if spread > 75 else "low contrast" if spread < 40 else "medium contrast")
    out.append("no colour" if sat < 4 else "muted colours" if sat < 16 else "strong colours" if sat > 38 else "natural colours")
    if sat >= 4:
        out.append("warm" if b.mean() > 6 else "cool" if b.mean() < -4 else "neutral balance")
    f = sm.fingerprint(picture)
    flat = f["shading"][-1] / 2
    out.append(f"{flat * 100:.0f}% of it is one even tone")
    return out


def _recipe_target(r):
    pics = []
    for x in r["references"]:
        p = _inside(x["path"], "reference", IMAGE_EXT)
        if _sha256(p) != x["sha256"]:
            raise OpError(f"reference {x['path']} changed since the recipe was made. Give it to style_recipe again.")
        pics.append(_picture(p))
    prints = [sm.fingerprint(p) for p in pics]
    return sm.average(prints), prints, pics


CLOSE_CALL = 8   # points of closeness between the best two starting looks


class _Limit(Exception):
    pass


def op_style_match(args):
    name = _name(args, "recipe")
    sc = _scene()
    if sc.camera is None:
        raise OpError("the scene needs a camera first (set_camera)")
    exists = os.path.isfile(os.path.join(_folder(name), "recipe.json"))
    old = _load(name) if exists else None
    if args.get("references"):
        refs, _ = _references(args)
    elif old and old.get("references"):
        refs = old["references"]
    else:
        raise OpError("style_match needs references: 1 to 12 pictures of the look you want")
    target_print, prints, pics = _recipe_target({"references": refs})
    # Several references never agree completely. Their own spread is the closest anyone can get.
    spread = [sm.total(sm.gaps(p, target_print)) for p in prints] if len(prints) > 1 else []
    groups = args.get("adjust") or list(sd.GROUPS)
    if not isinstance(groups, list) or any(x not in sd.GROUPS for x in groups):
        raise OpError(f"adjust must list some of: {', '.join(sd.GROUPS)}")
    goal = _num(args, "target", 80, 1, 100)
    limit = _int(args, "max_renders", 160, 3, 600)
    samples = _int(args, "samples", 8, 1, 256)
    engine = _choice(args, "engine", "cycles", ("cycles", "eevee"))
    device = _choice(args, "device", "auto", ("auto", "gpu", "cpu"))
    subject = _name(args, "subject", required=False)
    frame = _int(args, "frame", sc.frame_current, 0, 1048574)
    look = args.get("look")
    if look is not None and look not in sd.LOOKS:
        raise OpError(f"look must be one of: {', '.join(sd.LOOKS)}")
    seed = _int(args, "seed", old["seed"] if old else 1, 0, 1000000)
    fixed = args.get("set") or {}
    try:
        sd.build(changes=fixed)
        if look:
            starts = [(look, sd.build(look=look, changes=fixed))]
        elif old and not args.get("references"):
            starts = [("the recipe", sd.build(base=old["values"], changes=fixed))]
        else:
            starts = [(k, sd.build(look=k, changes=fixed)) for k in sd.LOOKS]
    except sd.RecipeError as e:
        raise OpError(str(e))
    if look or not old or args.get("references"):
        starts = [(k, _open_colors(_seed_from(v, pics[0], keep=fixed), groups, fixed)) for k, v in starts]

    size = _size_for(sc)
    keep, was_frame = _snapshot(sc), sc.frame_current
    before_style = sc.get("bgmcp_style_name") if STATE in sc else None
    _clear(sc)
    tmp = os.path.join(_folder(name, "match", create=True), "before.png")
    t0 = time.monotonic()
    try:
        sc.frame_set(frame)
        sc.render.use_persistent_data = False
        before = _shoot(sc, tmp, size, samples, seed, engine, device)
        plan = {"references": [x["sha256"] for x in refs], "starts": [[k, sd.digest(v, seed)] for k, v in starts], "adjust": sorted(groups),
                "fixed": fixed, "target": goal, "max_renders": limit, "samples": samples, "engine": engine, "seed": seed, "frame": frame,
                "size": list(size), "subject": subject, "before": _pixel_id(before), "ruler": sm.SCALE, **_where()}
        run = hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()[:10]
        folder = _folder(name, "match", run, create=True)
        outputs.move(tmp, os.path.join(folder, "before.png"))
        done = os.path.join(folder, "result.json")
        if os.path.isfile(done) and not args.get("fresh"):
            with open(done, encoding="utf-8") as f:
                result = json.load(f)
            values = sd.flatten(result["values"])
            again = {"reused": True, "note": "same scene, references and settings as an earlier run: its result is used. fresh:true runs it again."}
        else:
            result, values = _match_loop(sc, folder, plan, starts, target_print, goal, limit, groups, fixed, seed, subject, samples,
                                         engine, device, before, pics, spread)
            again = {}
        sc.frame_set(was_frame)
        _apply(sc, values, seed, subject)
    except Exception:
        _clear(sc)
        if before_style and os.path.isfile(os.path.join(_folder(before_style), "recipe.json")):
            r = _load(before_style)
            _apply(sc, r["values"], r["seed"], subject)
        raise
    finally:
        keep.restore()
        if sc.frame_current != was_frame:
            sc.frame_set(was_frame)
    if old is None or sd.digest(old["values"], old["seed"]) != sd.digest(values, seed) or old.get("references") != refs:
        r = {"schema": sd.SCHEMA, "name": name, "revision": old["revision"] + 1 if old else 1, "seed": seed, "look": result["start"],
             "references": refs, "match": {"run": run, "closeness": result["closeness"]}, "values": values}
        _save(r)
        revision = r["revision"]
    else:
        revision = old["revision"]
    sc["bgmcp_style_name"] = name
    slim = {k: x for k, x in result.items() if k not in ("values", "plan")}
    return {"recipe": name, "revision": revision, "run": run, **slim, **again, "seconds": round(time.monotonic() - t0, 1),
            "folder": _rel(folder), "scale": "100 = same look, 50 = as different as two unrelated looks usually are"}


def _open_colors(v, groups, fixed):
    """Start with some of the reference's palette on the materials, unless the look repaints them anyway."""
    if "material" in groups and "material.palette_mix" not in fixed and v["material.color_mix"] < 0.5:
        return sd.build(base=v, changes={"material.palette_mix": 0.5})
    return v


def _match_loop(sc, folder, plan, starts, want, goal, limit, groups, fixed, seed, subject, samples, engine, device, before, pics, spread):
    count, best, seen, log = 0, None, {}, []
    first = sm.report(sm.fingerprint(before), want)
    goal_gap = -math.log2(goal / 100.0)

    def shot(values, what):
        """Render these values once. Returns (gap, residual, fingerprint, picture)."""
        nonlocal count, best
        rid = sd.digest(values, seed)
        if rid in seen:
            return seen[rid]
        if count >= limit:
            raise _Limit
        count += 1
        _apply(sc, values, seed, subject)
        size = _size_for(sc, values)
        px = _shoot(sc, os.path.join(folder, f"step_{count:03d}.png"), size, samples, seed, engine, device)
        fp = sm.fingerprint(px)
        gap = sm.total(sm.gaps(fp, want))
        c = round(100 * sm.closeness(gap), 2)
        log.append(json.dumps({"step": count, "what": what, "closeness": c, "pixels": _pixel_id(px), "size": list(size), "id": rid, "values": sd.nest(values)}) + "\n")
        seen[rid] = (gap, sm.residual(fp, want), fp, px)
        if best is None or gap < best[0]:
            best = (gap, values, count, fp, px)
        _ops.progress(f"render {count} of at most {limit}: {what}, {c:.0f}% (best {100 * sm.closeness(best[0]):.0f}%, target {goal:.0f}%)")
        return seen[rid]

    ranked, why = [], "limit"
    try:
        for k, v in starts:
            ranked.append([shot(v, f"start {k}")[0], k, v])
        ranked.sort(key=lambda x: x[0])
        for i, (gap, k, v) in enumerate(ranked[:3]):
            ranked[i] = _with_background(shot, k, v, gap, pics[0], groups, fixed)
        ranked.sort(key=lambda x: x[0])
        # A close runner-up gets a fair try: which look can come closest only shows after tuning.
        c = [100 * sm.closeness(x[0]) for x in ranked]
        race = ranked[:2] if len(ranked) > 1 and c[0] - c[1] < CLOSE_CALL and limit >= 100 else ranked[:1]
        left = lambda: limit - count - (9 if limit >= 40 else 0)  # noqa: E731   the last renders set backdrop and choices again
        keys = lambda v: [x for x in sd.tunable(v, groups) if x not in fixed]  # noqa: E731
        for gap, k, v in race:
            v = _try_choices(shot, v, groups, fixed, goal_gap)
            why = _descend(shot, k, v, keys(v), goal_gap, left)
            if best[0] <= goal_gap:
                break
        while best[0] > goal_gap:
            was, v = best[0], best[1]
            k = next((k for _g, k, x in ranked if _same_kind(x, v)), "best")
            v = _with_background(shot, k, v, was, pics[0], groups, fixed)[2]
            v = _try_choices(shot, v, groups, fixed, goal_gap)
            if best[0] <= goal_gap or left() < len(keys(v)) + 4:
                break
            why = _descend(shot, k, v, keys(v), goal_gap, left)
            if was - best[0] < 0.008:
                break
        why = "target" if best[0] <= goal_gap else why
    except _Limit:
        why = "limit"
    with staged(os.path.join(folder, "steps.jsonl")) as part, open(part, "w", encoding="utf-8") as f:
        f.writelines(log)
    gap, values, step, fp, px = best
    rep = sm.report(fp, want)
    _save_pixels(os.path.join(folder, "sheet.png"), _sheet([pics[0], before, px]))
    ceiling = round(100 * sm.closeness(float(np.mean(spread))), 1) if spread else None
    stopped = {"target": "target reached", "limit": "render limit reached"}.get(why, why)
    result = {"closeness": rep["closeness"], "target": goal, "reached": rep["closeness"] >= goal - 0.05, "stopped": stopped,
              "before": first["closeness"], "start": next((k for _g, k, v in ranked if _same_kind(v, values)), starts[0][0]),
              "parts": rep["parts"], "falls_short": rep["differences"], "renders": count, "best_step": step,
              "sheet": _rel(os.path.join(folder, "sheet.png")), "sheet_shows": "reference, scene before, result"}
    if ceiling is not None:
        result["references_agree"] = ceiling
    _write_json(os.path.join(folder, "result.json"), {**result, "values": sd.nest(values), "plan": plan})
    return result, values


def _same_kind(a, b):
    return all(a[k] == b[k] for k, s in sd.SETTINGS.items() if s["kind"] in ("choice", "boolean") and k not in ("grade.view", "texture.kind")) and a["material.color"] == b["material.color"]


def _with_background(shot, k, v, gap, picture, groups, fixed):
    """The colour view and the grade change the background colour. Correct it by what came out."""
    if "background" not in groups or v["background.mode"] != "gradient":
        return [gap, k, v]
    want = sm.backdrop(picture)
    for _ in range(3):
        got = sm.backdrop(shot(v, "background")[3])
        new = {}
        for part in ("top", "bottom"):
            key = f"background.{part}"
            if key not in fixed:
                new[key] = [min(1.0, max(0.0, x + 0.9 * (w - g))) for x, w, g in zip(v[key], want[part], got[part])]
        if not new or max(abs(a - b) for key in new for a, b in zip(new[key], v[key])) < 0.01:
            break
        tried = sd.build(base=v, changes=new)
        g = shot(tried, f"background for {k}")[0]
        if g >= gap:
            break
        gap, v = g, tried
    return [gap, k, v]


def _descend(shot, k, start, keys, goal_gap, left):
    lo = np.array([sd.SETTINGS[x]["tune"][0] for x in keys])
    hi = np.array([sd.SETTINGS[x]["tune"][1] for x in keys])
    # A start value outside the usual range keeps its place: widen the range to hold it.
    x0 = np.array([start[x] for x in keys], dtype=np.float64)
    lo, hi = np.minimum(lo, x0), np.maximum(hi, x0)
    last = [x0]

    def ask(x):
        values = sd.build(base=start, changes={key: sd.clamp(key, float(a + (b - a) * t)) for key, a, b, t in zip(keys, lo, hi, x)})
        moved = [key for key, a, b in zip(keys, last[0], x) if abs(a - b) > 1e-9]
        what = f"{k}: try {moved[0]}" if len(moved) == 1 else f"{k}: step"
        if left() < 1:
            return None
        try:
            r = shot(values, what)[1]
        except _Limit:
            return None
        if len(moved) != 1:
            last[0] = x.copy()
        return r

    return sm.search(ask, (x0 - lo) / (hi - lo), goal_gap, left, rounds=1)[2]


def _try_choices(shot, v, groups, fixed, goal_gap):
    """Settings that are not a slider: number of light steps, print pattern, colour view. Returns the best."""
    tries = []
    if "shading" in groups and v["cel.steps"]:
        tries += [("cel.steps", v["cel.steps"] + d) for d in (-1, 1) if 2 <= v["cel.steps"] + d <= 8]
    if "brush" in groups and v["texture.amount"] > 0.05:
        tries.append(("texture.kind", "canvas" if v["texture.kind"] == "paper" else "paper"))
    if "color" in groups:
        tries.append(("grade.view", "standard" if v["grade.view"] == "agx" else "agx"))
    gap = shot(v, "choices")[0]
    for key, x in tries:
        if key not in fixed and gap > goal_gap:
            other = sd.build(base=v, changes={key: x})
            g = shot(other, f"choice {key}")[0]
            if g < gap:
                gap, v = g, other
    return v


def _sheet(pictures, height=360, gap=8):
    row = []
    for p in pictures:
        h, w = p.shape[:2]
        w2 = max(8, round(w * height / h))
        row += [np.clip(sm._axis(sm._axis(p.astype(np.float64), height, 0), w2, 1), 0, 1), np.ones((height, gap, 3))]
    return np.concatenate(row[:-1], axis=1)


def _run_folder(name, run):
    base = _folder(name, "match")
    if run is None:
        r = _load(name)
        run = (r.get("match") or {}).get("run")
        if run is None:
            raise OpError(f"{name} has no match run to replay. Run style_match first.")
    folder = _folder(name, "match", run)
    if os.path.dirname(folder) != base or not os.path.isfile(os.path.join(folder, "result.json")):
        raise OpError(f"{name} has no finished run {run!r}")
    return run, folder


def op_style_replay(args):
    name = _name(args, "recipe")
    run, folder = _run_folder(name, _name(args, "run", required=False))
    with open(os.path.join(folder, "result.json"), encoding="utf-8") as f:
        result = json.load(f)
    with open(os.path.join(folder, "steps.jsonl"), encoding="utf-8") as f:
        steps = [json.loads(line) for line in f]
    plan = result["plan"]
    want = args.get("steps", "best")
    if want == "best":
        chosen = [s for s in steps if s["step"] == result["best_step"]]
    elif want == "all":
        chosen = steps
    elif isinstance(want, list) and want and all(isinstance(x, int) and 1 <= x <= len(steps) for x in want):
        chosen = [steps[x - 1] for x in want]
    else:
        raise OpError(f'steps must be "best", "all" or a list of step numbers from 1 to {len(steps)}')
    sc = _scene()
    if sc.camera is None:
        raise OpError("the scene needs a camera first (set_camera)")
    keep, was_frame = _snapshot(sc), sc.frame_current
    out = _folder(name, "match", run, "replay", create=True)
    rows, worst = [], 0
    try:
        _clear(sc)
        sc.frame_set(plan["frame"])
        shoot = lambda file, size: _shoot(sc, os.path.join(out, file), size, plan["samples"], plan["seed"], plan["engine"], args.get("device", "auto"))  # noqa: E731
        same_scene = _pixel_id(shoot("before.png", plan["size"])) == plan["before"]
        for i, s in enumerate(chosen):
            _ops.progress(f"replaying step {s['step']} ({i + 1} of {len(chosen)})")
            _apply(sc, sd.flatten(s["values"]), plan["seed"], plan["subject"])
            px = shoot(f"step_{s['step']:03d}.png", s["size"])
            old = _load_pixels(os.path.join(folder, f"step_{s['step']:03d}.png"))[..., :3]
            diff = int(np.rint(np.abs(px - old).max() * 255)) if px.shape == old.shape else 255
            worst = max(worst, diff)
            rows.append({"step": s["step"], "identical": _pixel_id(px) == s["pixels"], "largest_difference": diff,
                         "alike": round(100 * sm.closeness(sm.total(sm.gaps(sm.fingerprint(px), sm.fingerprint(old)))), 1)})
        sc.frame_set(was_frame)
        _apply(sc, sd.flatten(result["values"]), plan["seed"], plan["subject"])
        sc["bgmcp_style_name"] = name
    finally:
        keep.restore()
        if sc.frame_current != was_frame:
            sc.frame_set(was_frame)
    same = sum(r["identical"] for r in rows)
    here = _where()
    notes = []
    if not same_scene:
        notes.append("the scene without the style already renders differently: the scene changed, or this is another machine or Blender version")
    if any(plan.get(k) != x for k, x in here.items()):
        notes.append(f"the run was made with {plan.get('blender')} on {plan.get('platform')}, this is {here['blender']} on {here['platform']}")
    return {"recipe": name, "run": run, "replayed": len(rows), "identical": same, "largest_difference": worst, "same_scene": same_scene,
            "steps": [r for r in rows if not r["identical"]][:20] or rows[:5], "notes": notes, "left_on_scene": "the run's best recipe"}


AVOID = {"photo": "illustration, drawing, cartoon", "drawn": "photo, photorealistic, 3d render, soft gradients", "any": "text, watermark, signature, frame"}


def op_style_brief(args):
    r = _load(_name(args, "recipe"))
    v = r["values"]
    what = args.get("subject_text", "")
    if not isinstance(what, str) or len(what) > 600:
        raise OpError("subject_text must be at most 600 characters")
    look = sd.prompt(v)
    drawn = v["cel.steps"] or v["line.amount"] > 0.2 or v["paint.amount"] > 0.3 or v["screen.kind"] != "none"
    colors = v["material.palette"] or [v["tones.dark"], v["tones.mid"], v["tones.light"], v["background.top"], v["background.bottom"]]
    brief = {"schema": "bgmcp.style-brief/1", "recipe": r["name"], "revision": r["revision"], "id": sd.digest(v, r["seed"]), "seed": r["seed"],
             "prompt": ", ".join(x for x in (what.strip().rstrip(".,"), look) if x), "style_words": look,
             "avoid": f"{AVOID['drawn' if drawn else 'photo']}, {AVOID['any']}",
             "palette": ["#" + "".join(f"{round(x * 255):02x}" for x in c) for c in colors],
             "motion": {"hold": v["motion.hold"], "boil": v["motion.boil"], "says": "smooth motion" if v["motion.hold"] == 1 else f"animated on {'twos' if v['motion.hold'] == 2 else 'threes' if v['motion.hold'] == 3 else str(v['motion.hold']) + 's'}"},
             "references": r.get("references", [])}
    folder = _folder(r["name"], "brief", create=True)
    if args.get("frame", True):
        sc = _scene()
        if sc.camera is None:
            raise OpError("the scene needs a camera first (set_camera), or pass frame:false for words only")
        was, current = STATE in sc, sc.get("bgmcp_style_name")
        keep = _snapshot(sc)
        size = [_int(args, "width", 1024, 64, 4096), _int(args, "height", 576, 64, 4096)]
        try:
            _apply(sc, v, r["seed"], None)
            _shoot(sc, os.path.join(folder, "frame.png"), size, _int(args, "samples", 32, 1, 1024), r["seed"], device=args.get("device", "auto"))
        finally:
            _clear(sc)
            if was and current:
                try:
                    prev = _load(current)
                    _apply(sc, prev["values"], prev["seed"], None)
                except OpError:
                    pass
            keep.restore()
        brief["start_frame"] = {"path": _rel(os.path.join(folder, "frame.png")), "sha256": _sha256(os.path.join(folder, "frame.png")), "size": size}
    _write_json(os.path.join(folder, "brief.json"), brief)
    check = {"images": ["gen/your-picture.png"], **({"recipe": r["name"]} if brief["references"] else {"references": [brief.get("start_frame", {}).get("path", "path/to/reference.png")]})}
    return {**brief, "file": _rel(os.path.join(folder, "brief.json")),
            "next": f"Give the prompt, the seed and start_frame to your image or video model, save the result in the workspace, then style_measure {json.dumps(check)}"}


def op_style_info(args):
    name = _name(args, "recipe", required=False)
    if name:
        r = _load(name)
        plain = sd.defaults()
        return {"recipe": name, "revision": r["revision"], "id": sd.digest(r["values"], r["seed"]), "seed": r["seed"], "look": r.get("look"),
                "in_words": sd.prompt(r["values"]), "references": [x["path"] for x in r.get("references", [])], "match": r.get("match"),
                "changed_from_plain": {k: b for k, (_a, b) in sd.differences(plain, r["values"]).items()}}
    section = args.get("section")
    if section is not None:
        if section not in sd.SECTIONS:
            raise OpError(f"section must be one of: {', '.join(sd.SECTIONS)}")
        rows = {}
        for k, s in sd.SETTINGS.items():
            if k.startswith(section + "."):
                span = f"{s['min']} to {s['max']}" if "min" in s else " | ".join(s["options"]) if "options" in s else s["kind"]
                rows[k] = f"{span}, default {json.dumps(s['default'])}: {s['says']}"
        return {"section": section, "settings": rows}
    root = os.path.join(os.path.realpath(_ops.WORKSPACE), "styles")
    saved = sorted(n for n in os.listdir(root) if os.path.isfile(os.path.join(root, n, "recipe.json"))) if os.path.isdir(root) else []
    sc = _scene()
    return {"saved": saved[:100], "on_scene": sc.get("bgmcp_style_name") if STATE in sc else None,
            "looks": {k: sd.prompt(sd.build(look=k)) for k in sd.LOOKS}, "words": list(sd.WORDS), "sections": list(sd.SECTIONS),
            "measured_parts": sm.MEANS, "not_measured": "camera lens, focus and motion settings (motion.hold is read by style_measure from a sequence)"}


OPS = {
    "style_recipe": op_style_recipe,
    "style_apply": op_style_apply,
    "style_measure": op_style_measure,
    "style_match": op_style_match,
    "style_replay": op_style_replay,
    "style_brief": op_style_brief,
    "style_info": op_style_info,
}
