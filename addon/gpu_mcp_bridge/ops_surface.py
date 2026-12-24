"""Surfaces: layered procedural materials, baking any material to engine-ready
textures, and painting meshes with images from an image model.

The image round trip: `surface_views` renders control images (depth, normals,
edges, clay) of one mesh from cameras all round it, an image model paints them
outside this server, `surface_project` puts the pictures back on the mesh with
occlusion, colour matching and a two-band blend, and `surface_check` renders
the result from the same cameras and measures how much of each picture survived.

The server never calls a model or the network. Same rules as ops.py: bounded
arguments, workspace-only paths, no eval/exec.
"""

import hashlib
import json
import math
import os
import shutil
import tempfile
import time

import bpy
import mathutils
import numpy as np

from . import ops as _ops
from . import surface_math as sm
from .ops import OpError, _choice, _guard_output_path, _int, _name, _num, _obj, _path, _scene, _select_only, _vec
from .ops_handoff import _edges, _intrinsics, _load_pixels, _render_controls, _Saved, _save_pixels, _sha256, _ssim, CV_FLIP
from .outputs import STAGE, bundle, save_image, staged

IMAGE_EXT = (".png", ".jpg", ".jpeg", ".webp", ".exr", ".tif", ".tiff")
SCHEMA = "bgmcp.surface/1"
MAX_LAYERS = 8

# ---------------------------------------------------------------- presets

# pattern, feature size and relief depth in meters, two linear colours, roughness and its
# variation, metallic; then any extra channel. Sizes are real-world, so objects need real sizes.
_P = lambda pattern, size, depth, a, b, rough, var=0.1, metal=0.0, **k: dict(  # noqa: E731
    pattern=pattern, size=size, depth=depth, color=a, color_b=b, roughness=rough, roughness_var=var, metallic=metal, **k)
PRESETS = {
    "plain": _P("solid", 0.1, 0.0, (0.5, 0.5, 0.5), (0.5, 0.5, 0.5), 0.5, 0.0),
    "steel": _P("noise", 0.05, 0.00005, (0.42, 0.43, 0.45), (0.56, 0.57, 0.58), 0.32, 0.2, 1.0, micro=0.4),
    "brushed_metal": _P("brushed", 0.002, 0.00003, (0.5, 0.5, 0.52), (0.66, 0.66, 0.67), 0.34, 0.2, 1.0),
    "gold": _P("noise", 0.03, 0.00005, (0.9, 0.55, 0.17), (1.0, 0.7, 0.3), 0.2, 0.15, 1.0),
    "copper": _P("noise", 0.03, 0.00005, (0.8, 0.33, 0.2), (0.95, 0.5, 0.35), 0.28, 0.2, 1.0),
    "rust": _P("noise", 0.012, 0.0006, (0.09, 0.022, 0.008), (0.4, 0.13, 0.03), 0.88, 0.15, 0.0, micro=0.8),
    "paint": _P("noise", 0.004, 0.00003, (0.05, 0.16, 0.36), (0.055, 0.17, 0.38), 0.42, 0.08, 0.0),
    "car_paint": _P("speckle", 0.0006, 0.0, (0.35, 0.01, 0.012), (0.6, 0.05, 0.04), 0.4, 0.05, 0.55, coat=1.0),
    "plastic": _P("noise", 0.0015, 0.00002, (0.55, 0.55, 0.55), (0.57, 0.57, 0.57), 0.36, 0.08),
    "rubber": _P("noise", 0.001, 0.00006, (0.018, 0.018, 0.02), (0.03, 0.03, 0.032), 0.78, 0.12),
    "ceramic": _P("noise", 0.08, 0.0001, (0.78, 0.76, 0.72), (0.84, 0.83, 0.8), 0.14, 0.06, 0.0, coat=0.6),
    "concrete": _P("noise", 0.12, 0.0012, (0.26, 0.255, 0.245), (0.44, 0.43, 0.41), 0.86, 0.12, 0.0, micro=0.8),
    "plaster": _P("noise", 0.05, 0.0008, (0.7, 0.67, 0.6), (0.8, 0.77, 0.71), 0.9, 0.08, 0.0, micro=0.5),
    "stone": _P("cracks", 0.35, 0.012, (0.12, 0.115, 0.105), (0.36, 0.34, 0.31), 0.82, 0.15, 0.0, micro=1.0),
    "marble": _P("marble", 0.3, 0.0, (0.86, 0.85, 0.83), (0.2, 0.21, 0.23), 0.16, 0.08, 0.0, coat=0.3),
    "wood": _P("wood", 0.05, 0.0004, (0.34, 0.17, 0.07), (0.13, 0.055, 0.022), 0.52, 0.2),
    "brick": _P("brick", 0.22, 0.006, (0.3, 0.075, 0.04), (0.48, 0.16, 0.09), 0.86, 0.1, 0.0, micro=0.8, joint=(0.4, 0.38, 0.35)),
    "tiles": _P("tiles", 0.15, 0.002, (0.72, 0.76, 0.78), (0.8, 0.83, 0.84), 0.16, 0.06, 0.0, joint=(0.3, 0.29, 0.28)),
    "fabric": _P("weave", 0.002, 0.0004, (0.12, 0.16, 0.3), (0.2, 0.26, 0.44), 0.85, 0.1, 0.0, sheen=0.4),
    "leather": _P("cells", 0.003, 0.0003, (0.1, 0.045, 0.022), (0.17, 0.08, 0.04), 0.5, 0.18, 0.0, micro=0.5),
    "skin": _P("cells", 0.0009, 0.00006, (0.58, 0.3, 0.21), (0.68, 0.38, 0.28), 0.46, 0.14, 0.0, subsurface=0.15),
    "scales": _P("cells", 0.02, 0.002, (0.06, 0.12, 0.05), (0.18, 0.27, 0.1), 0.38, 0.15),
    "sand": _P("ripples", 0.12, 0.008, (0.5, 0.36, 0.2), (0.66, 0.5, 0.31), 0.93, 0.05, 0.0, micro=1.0),
    "dirt": _P("noise", 0.03, 0.002, (0.05, 0.032, 0.018), (0.15, 0.1, 0.06), 0.95, 0.05, 0.0, micro=1.0),
    "dust": _P("noise", 0.02, 0.0002, (0.42, 0.38, 0.32), (0.5, 0.46, 0.4), 0.97, 0.03, 0.0, micro=0.6),
    "moss": _P("cells", 0.008, 0.004, (0.035, 0.075, 0.012), (0.12, 0.2, 0.035), 0.95, 0.05, 0.0, micro=1.0, sheen=0.4),
    "snow": _P("noise", 0.08, 0.006, (0.82, 0.86, 0.92), (0.9, 0.92, 0.95), 0.6, 0.1, 0.0, micro=0.6, subsurface=0.1),
    "ice": _P("cracks", 0.25, 0.001, (0.75, 0.88, 0.95), (0.45, 0.68, 0.82), 0.08, 0.1, 0.0, transmission=0.7),
    "glass": _P("solid", 0.1, 0.0, (0.95, 0.97, 0.97), (0.95, 0.97, 0.97), 0.02, 0.0, 0.0, transmission=1.0),
    "lava": _P("cracks", 0.3, 0.03, (1.0, 0.16, 0.01), (0.015, 0.012, 0.011), 0.85, 0.1, 0.0, micro=1.0,
               emission=(1.0, 0.2, 0.02), emission_strength=8.0, glow="low"),
}
PATTERNS = ("solid", "noise", "cells", "cracks", "marble", "wood", "brick", "tiles", "weave", "brushed", "speckle",
            "ripples", "image")
MASKS = ("all", "noise", "edges", "cavity", "up", "down", "low", "high", "attribute", "image")
EXTRAS = ("coat", "sheen", "transmission", "subsurface")
SOCKETS = {"coat": "Coat Weight", "sheen": "Sheen Weight", "transmission": "Transmission Weight",
           "subsurface": "Subsurface Weight"}


# ---------------------------------------------------------------- helpers

def _root():
    return os.path.realpath(_ops.WORKSPACE)


def _in_ws(rel, label, exts=IMAGE_EXT):
    """A path nested inside a list or object: the server only resolves top-level ones, so do it here."""
    if not isinstance(rel, str) or not 1 <= len(rel) <= 240:
        raise OpError(f"{label} must be a path of 1 to 240 characters")
    parts = rel.split("/")
    if "\\" in rel or ":" in rel or "\0" in rel or any(p in ("", ".", "..") or p.startswith(".bgmcp") for p in parts):
        raise OpError(f"{label}: paths must be relative to the workspace, with forward slashes")
    return _path({label: os.path.join(_root(), *parts)}, label, exts, must_exist=True)


def _mesh(name):
    o = _obj(name)
    if o.type != "MESH":
        raise OpError(f"{name} is not a mesh")
    if not o.data.polygons:
        raise OpError(f"{name} has no faces")
    return o


def _object_mode():
    if bpy.context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")


def _pow2(args, key, default):
    v = _int(args, key, default, 64, 8192)
    if v & (v - 1):
        raise OpError(f"{key} must be a power of two (64 to 8192)")
    return v


def _pack_dir(name, create=False):
    d = os.path.join(_root(), "surface", name)
    real = os.path.realpath(d)
    _guard_output_path(real, _root())
    if real != d:
        raise OpError("the surface folder must not be a link")
    if create:
        os.makedirs(d, exist_ok=True)
    return d


def _load_image(path, color=True):
    img = bpy.data.images.load(path, check_existing=True)
    img.colorspace_settings.name = "sRGB" if color and not path.lower().endswith(".exr") else "Non-Color"
    return img


def _rgb(path):
    """Colours of an image file as linear floats, bottom row first."""
    px = _load_pixels(path)[..., :3]
    return px if path.lower().endswith(".exr") else sm.to_linear(px)


def _principled(mat, who):
    """The Principled BSDF that feeds the active output, and that output."""
    nt = mat.node_tree
    out = nt.get_output_node("CYCLES") if nt else None
    link = out.inputs["Surface"].links[0] if out and out.inputs["Surface"].is_linked else None
    if link is None or link.from_node.type != "BSDF_PRINCIPLED":
        raise OpError(f"material {mat.name!r} on {who} does not end in one Principled BSDF, so its channels cannot be read. "
                      "Use surface_material or set_material, or rewire it with node_graph.")
    return link.from_node, out


def _materials(o):
    used = {p.material_index for p in o.data.polygons} if len(o.material_slots) > 1 else {0}
    mats = []
    for i in sorted(used):
        m = o.material_slots[i].material if i < len(o.material_slots) else None
        if m is None:
            raise OpError(f"{o.name} has faces without a material")
        if m not in mats:
            mats.append(m)
    return mats


class _Graph:
    """Terse node building: values can be sockets (linked) or constants."""

    def __init__(self, nt):
        self.nt = nt
        self.count = 0

    def node(self, kind, inputs=None, label=None, **props):
        n = self.nt.nodes.new(kind)
        for k, v in props.items():
            setattr(n, k, v)
        for k, v in (inputs or {}).items():
            self.put(n.inputs[k], v)
        n.location = (200 * (self.count // 6) - 3000, -220 * (self.count % 6))
        self.count += 1
        if label:
            n.name = n.label = label
        return n

    def put(self, sock, v):
        if isinstance(v, bpy.types.NodeSocket):
            self.nt.links.new(v, sock)
        elif isinstance(v, (tuple, list)) and len(sock.default_value) == 4 and len(v) == 3:
            sock.default_value = (*v, 1.0)
        else:
            sock.default_value = v

    def math(self, op, a, b=0.0, c=0.0, clamp=False):
        n = self.node("ShaderNodeMath", {0: a, 1: b, 2: c}, operation=op)
        n.use_clamp = clamp
        return n.outputs[0]

    def vec(self, op, a, b=(0, 0, 0)):
        return self.node("ShaderNodeVectorMath", {0: a, 1: b}, operation=op).outputs[0]

    def scale(self, a, k):
        n = self.node("ShaderNodeVectorMath", {0: a}, operation="SCALE")
        self.put(n.inputs["Scale"], k)
        return n.outputs[0]

    def range(self, v, lo, hi, a=0.0, b=1.0, smooth=False):
        n = self.node("ShaderNodeMapRange", {"Value": v, "From Min": lo, "From Max": hi, "To Min": a, "To Max": b},
                      interpolation_type="SMOOTHSTEP" if smooth else "LINEAR")
        return n.outputs["Result"]

    def mix(self, fac, a, b):
        if fac == 1.0:
            return b
        return self.math("ADD", self.math("MULTIPLY", a, self.math("SUBTRACT", 1.0, fac)), self.math("MULTIPLY", b, fac))

    def mix_color(self, fac, a, b):
        if fac == 1.0:
            return b
        n = self.node("ShaderNodeMix", data_type="RGBA", blend_type="MIX")
        for i, v in ((0, fac), (6, a), (7, b)):  # the Mix node repeats socket names per type
            self.put(n.inputs[i], v)
        return n.outputs[2]

    def sep(self, v):
        n = self.node("ShaderNodeSeparateXYZ", {"Vector": v})
        return n.outputs["X"], n.outputs["Y"], n.outputs["Z"]

    def join(self, x, y, z=0.0):
        return self.node("ShaderNodeCombineXYZ", {"X": x, "Y": y, "Z": z}).outputs[0]


# ---------------------------------------------------------------- surface_material

COLOR_KEYS = ("color", "color_b", "emission", "joint")
LAYER_KEYS = {"preset", "pattern", "size", "depth", "roughness", "roughness_var", "metallic", "emission_strength", "glow",
              "micro", "mask", "image", "height_image", "roughness_image", "mapping", "evolve", "thickness", "opacity",
              *COLOR_KEYS, *EXTRAS}
MASK_KEYS = {"by", "amount", "softness", "size", "breakup", "invert", "attribute", "image", "grow"}


def _layer(raw, i):
    where = f"layers[{i}]"
    if not isinstance(raw, dict):
        raise OpError(f"{where} must be an object")
    if bad := set(raw) - LAYER_KEYS:
        raise OpError(f"{where} has unknown keys: {', '.join(sorted(bad))}")
    try:
        spec = dict(PRESETS[_choice(raw, "preset", "plain", tuple(PRESETS))])
        if "image" in raw:
            spec.update(pattern="image", size=1.0, color=(1.0, 1.0, 1.0), roughness=0.6, roughness_var=0.0, depth=0.0)
        if "color" in raw and "color_b" not in raw and spec["pattern"] not in ("cracks", "marble", "wood"):
            c = _vec(raw, "color", None, 0, 1)
            spec["color_b"] = tuple(min(1.0, x * 1.2) for x in c)  # keep a little variation around the asked colour
        for k in COLOR_KEYS:
            if k in raw:
                spec[k] = tuple(_vec(raw, k, None, 0, 1))
        spec["pattern"] = _choice(raw, "pattern", spec["pattern"], PATTERNS)
        for k, lo, hi in (("size", 1e-6, 1000), ("depth", 0, 10), ("roughness", 0, 1), ("roughness_var", 0, 1),
                          ("metallic", 0, 1), ("emission_strength", 0, 1000), ("micro", 0, 1), ("evolve", 0, 100),
                          ("thickness", 0, 10), ("opacity", 0, 1), *((e, 0, 1) for e in EXTRAS)):
            spec[k] = _num(raw, k, spec.get(k, 1.0 if k in ("opacity", "emission_strength") else 0.0), lo, hi)
        spec["glow"] = _choice(raw, "glow", spec.get("glow", "all"), ("all", "low", "high"))
        spec["mapping"] = _choice(raw, "mapping", "object", ("object", "uv"))
        for k in ("image", "height_image", "roughness_image"):
            if k in raw:
                spec[k] = _in_ws(raw[k], k)
        if spec["pattern"] == "image" and "image" not in spec:
            raise OpError("pattern image needs an image")
        if spec["pattern"] != "image" and ("height_image" in raw or "roughness_image" in raw):
            raise OpError("height_image and roughness_image need an image")
        m = raw.get("mask", {})
        if not isinstance(m, dict):
            raise OpError("mask must be an object")
        if bad := set(m) - MASK_KEYS:
            raise OpError(f"mask has unknown keys: {', '.join(sorted(bad))}")
        by = _choice(m, "by", "noise" if m else "all", MASKS)
        mask = {"by": by, "amount": _num(m, "amount", 0.5, 0, 1), "softness": _num(m, "softness", 0.08, 0.001, 1),
                "size": _num(m, "size", 0, 0, 1000) if "size" in m else None,
                "breakup": _num(m, "breakup", 0.0 if by in ("all", "noise", "image", "attribute") else 0.4, 0, 1),
                "invert": m.get("invert", False) is True}
        if by == "attribute":
            mask["attribute"] = _name(m, "attribute")
        if by == "image":
            mask["image"] = _in_ws(m.get("image"), "mask.image")
        if "grow" in m:
            g = m["grow"]
            if not isinstance(g, dict) or set(g) - {"frames", "from", "to"}:
                raise OpError("mask.grow takes frames, from and to")
            f = g.get("frames")
            if not (isinstance(f, list) and len(f) == 2 and all(type(x) is int for x in f) and 0 <= f[0] < f[1] <= 1048574):
                raise OpError("mask.grow.frames must be [start, end]")
            mask["grow"] = (f, _num(g, "from", 0.0, 0, 1), _num(g, "to", 1.0, 0, 1))
        spec["mask"] = mask
        return spec
    except OpError as e:
        raise OpError(f"{where}: {e}")


def _key(sock, points):
    """Linear keys on a node value."""
    for frame, v in points:
        sock.default_value = v
        sock.keyframe_insert("default_value", frame=frame)
    ad = sock.id_data.animation_data
    path = sock.path_from_id("default_value")
    for fc in _ops._fcurves(ad):
        if fc.data_path == path:
            for k in fc.keyframe_points:
                k.interpolation = "LINEAR"
    sock.id_data.update_tag()


class _Coords:
    """Shared coordinates: object space in meters, and a flat version picked by the facing axis for 2D patterns."""

    def __init__(self, g, seed):
        self.g = g
        self.seed = seed
        self.tc = g.node("ShaderNodeTexCoord")
        self.object = self.tc.outputs["Object"]
        self._flat = None

    def flat(self):
        if self._flat is None:
            g = self.g
            geo = g.node("ShaderNodeNewGeometry")
            t = g.node("ShaderNodeVectorTransform", {"Vector": geo.outputs["True Normal"]}, vector_type="NORMAL",
                       convert_from="WORLD", convert_to="OBJECT")
            nx, ny, nz = g.sep(g.vec("ABSOLUTE", t.outputs[0]))
            x, y, z = g.sep(self.object)
            side = g.math("GREATER_THAN", nx, g.math("MAXIMUM", ny, nz))       # faces +-X: use Y, Z
            front = g.math("MULTIPLY", g.math("GREATER_THAN", ny, nz), g.math("SUBTRACT", 1.0, side))  # +-Y: X, Z
            top = g.math("SUBTRACT", 1.0, g.math("ADD", side, front))
            u = g.math("ADD", g.math("MULTIPLY", x, g.math("SUBTRACT", 1.0, side)), g.math("MULTIPLY", y, side))
            v = g.math("ADD", g.math("MULTIPLY", z, g.math("SUBTRACT", 1.0, top)), g.math("MULTIPLY", y, top))
            self._flat = g.join(u, v)
        return self._flat

    def at(self, spec, layer, flat=False):
        base = self.tc.outputs["UV"] if spec["mapping"] == "uv" else self.flat() if flat else self.object
        off = self.seed * 7.31 + layer * 13.7
        k = self.g.scale(base, 1.0 / spec["size"])
        return self.g.vec("ADD", k, (off, off * 0.7, 0 if flat else off * 1.3))


def _noise(g, vec, scale=1.0, detail=6.0, rough=0.55, distortion=0.0, w=None):
    n = g.node("ShaderNodeTexNoise", {"Vector": vec}, noise_dimensions="4D" if w is not None else "3D")
    for k, v in (("Scale", scale), ("Detail", detail), ("Roughness", rough), ("Distortion", distortion)):
        n.inputs[k].default_value = v
    if w is not None:
        g.put(n.inputs["W"], w)
    return n


def _voronoi(g, vec, feature="F1", w=None):
    n = g.node("ShaderNodeTexVoronoi", {"Vector": vec, "Scale": 1.0}, feature=feature,
               voronoi_dimensions="4D" if w is not None else "3D")
    if w is not None:
        g.put(n.inputs["W"], w)
    return n


def _pattern(g, co, spec, i, w):
    """One layer's pattern: (blend between its two colours, relief), both about 0-1; joint is mortar or grout."""
    p = spec["pattern"]
    joint = None
    if p == "solid":
        return 0.0, 0.5, None
    if p in ("brick", "tiles"):
        n = g.node("ShaderNodeTexBrick", {"Vector": co.at(spec, i, True), "Color1": (0, 0, 0), "Color2": (1, 1, 1),
                                          "Mortar": (0.5, 0.5, 0.5), "Scale": 1.0, "Brick Width": 1.0,
                                          "Row Height": 0.32 if p == "brick" else 1.0, "Mortar Size": 0.025 if p == "brick" else 0.012,
                                          "Mortar Smooth": 0.3})
        n.offset = 0.5 if p == "brick" else 0.0
        joint = n.outputs["Fac"]
        return n.outputs["Color"], g.math("SUBTRACT", 1.0, joint), joint
    if p == "weave":
        x, y, _ = g.sep(co.at(spec, i, True))
        over = g.math("FLOORED_MODULO", g.math("ADD", g.math("FLOOR", x), g.math("FLOOR", y)), 2.0)
        sx, sy = (g.math("ABSOLUTE", g.math("SINE", g.math("MULTIPLY", v, math.pi))) for v in (x, y))
        h = g.mix(over, sx, sy)
        return h, h, None
    vec = co.at(spec, i)
    if p == "noise":
        f = g.range(_noise(g, vec, detail=8.0, w=w).outputs[0], 0.3, 0.7)
        return f, f, None
    if p == "cells":
        n = _voronoi(g, vec, w=w)
        tint = g.node("ShaderNodeSeparateColor", {"Color": n.outputs["Color"]}).outputs[0]
        d = n.outputs["Distance"]
        dome = g.math("SUBTRACT", 1.0, g.math("MULTIPLY", d, d), clamp=True)
        return g.math("MULTIPLY", dome, g.math("ADD", g.math("MULTIPLY", tint, 0.5), 0.5)), dome, None
    if p == "cracks":
        warp = g.scale(_noise(g, vec, 2.0, 5.0, w=w).outputs[1], 0.35)
        d = _voronoi(g, g.vec("ADD", vec, warp), "DISTANCE_TO_EDGE", w).outputs[0]
        f = g.range(d, 0.0, 0.09, smooth=True)
        return f, f, None
    if p == "speckle":
        d = _voronoi(g, vec, w=w).outputs["Color"]
        f = g.math("POWER", g.node("ShaderNodeSeparateColor", {"Color": d}).outputs[0], 3.0)
        return f, f, None
    if p == "brushed":
        n = _noise(g, g.vec("MULTIPLY", vec, (0.01, 1, 1)), detail=3.0)
        f = g.range(n.outputs[0], 0.3, 0.7)
        return f, f, None
    if p == "wood":
        # Growth rings around the object's X axis, bent by slow noise, with fine fibres along the grain.
        slow = g.vec("MULTIPLY", vec, (0.12, 1, 1))
        ring = g.node("ShaderNodeTexWave", {"Vector": slow, "Scale": 0.35, "Distortion": 5.0, "Detail": 2.0,
                                            "Detail Scale": 0.6}, wave_type="RINGS", rings_direction="X", wave_profile="SAW")
        fibre = g.range(_noise(g, g.vec("MULTIPLY", vec, (0.6, 18, 18)), detail=3.0).outputs[0], 0.3, 0.7)
        f = g.math("ADD", g.math("MULTIPLY", ring.outputs["Fac"], 0.7), g.math("MULTIPLY", fibre, 0.3))
        return f, fibre, None
    # marble, ripples: warped bands
    marble = p == "marble"
    n = g.node("ShaderNodeTexWave", {"Vector": vec, "Scale": 0.5 if marble else 0.32, "Distortion": 9.0 if marble else 2.5,
                                     "Detail": 6.0 if marble else 2.0, "Detail Scale": 1.4 if marble else 0.8},
               bands_direction="DIAGONAL" if marble else "X", wave_profile="SIN")
    f = n.outputs["Fac"]
    if marble:
        f = g.math("POWER", f, 12.0)  # mostly ground colour, thin dark veins
    return f, f, None


def _image_node(g, co, spec, i, path, color):
    n = g.node("ShaderNodeTexImage", image=_load_image(path, color))
    if spec["mapping"] == "uv":
        g.put(n.inputs[0], g.scale(co.tc.outputs["UV"], 1.0 / spec["size"]))
    else:
        n.projection = "BOX"
        n.projection_blend = 0.2
        g.put(n.inputs[0], g.scale(co.object, 1.0 / spec["size"]))
    return n.outputs["Color"]


def _mask(g, co, m, i, diag, scale):
    """Where a layer shows, 0-1. amount 0 shows nothing and 1 everything, whatever the rule."""
    by = m["by"]
    if by == "all":
        return 1.0, None
    size = (m["size"] or diag * (0.12 if by == "noise" else 0.015)) * (scale if m["size"] else 1)
    geo = None
    if by == "noise":
        f = g.range(_noise(g, g.vec("ADD", g.scale(co.object, 1 / size), (i * 5.1 + co.seed, 3.3, 1.7)), detail=7.0).outputs[0], 0.28, 0.72)
    elif by in ("edges", "cavity"):
        ao = g.node("ShaderNodeAmbientOcclusion", {"Distance": size * (1 if by == "edges" else 4)}, samples=8 if by == "cavity" else 2, only_local=True)
        shut = g.math("MULTIPLY", g.math("SUBTRACT", 1.0, ao.outputs["AO"]), 1.8, clamp=True)
        f = shut
        if by == "edges":
            # A bevelled normal turns away from the real one near edges; occlusion rules out inside corners.
            geo = g.node("ShaderNodeNewGeometry")
            bev = g.node("ShaderNodeBevel", {"Radius": size}, samples=16)
            turn = g.node("ShaderNodeVectorMath", {0: geo.outputs["Normal"], 1: bev.outputs[0]}, operation="DISTANCE").outputs["Value"]
            f = g.math("MULTIPLY", g.math("MULTIPLY", turn, 4.0, clamp=True), g.math("SUBTRACT", 1.0, shut))
    elif by in ("up", "down"):
        geo = g.node("ShaderNodeNewGeometry")
        f = g.math("MULTIPLY", g.sep(geo.outputs["Normal"])[2], 1.0 if by == "up" else -1.0, clamp=True)
    elif by in ("low", "high"):
        z = g.sep(co.tc.outputs["Generated"])[2]
        f = z if by == "high" else g.math("SUBTRACT", 1.0, z)
    elif by == "attribute":
        f = g.node("ShaderNodeAttribute", attribute_name=m["attribute"]).outputs["Fac"]
    else:
        f = g.node("ShaderNodeRGBToBW", {0: _image_node(g, co, {"mapping": "uv", "size": 1.0}, i, m["image"], False)}).outputs[0]
    if m["invert"]:
        f = g.math("SUBTRACT", 1.0, f)
    if m["breakup"]:
        n = _noise(g, g.vec("ADD", g.scale(co.object, 1 / (diag * 0.05)), (i * 3.7 + co.seed, 9.1, 4.2)), detail=8.0)
        # Only where the rule already applies a little, so breakup never puts wear on a flat face.
        f = g.math("MULTIPLY", f, g.range(n.outputs[0], 0.35, 0.65, 1 - m["breakup"], 1.0))
    amount = g.node("ShaderNodeValue", label=f"L{i} amount").outputs[0]
    amount.default_value = m["amount"]
    if "grow" in m:
        (a, b), v0, v1 = m["grow"]
        _key(amount, [(a, v0), (b, v1)])
    s = m["softness"]
    t = g.math("ADD", g.math("MULTIPLY", amount, -(1 + 2 * s)), 1 + s)
    return g.range(f, g.math("SUBTRACT", t, s), g.math("ADD", t, s), smooth=True), amount


def op_surface_material(args):
    objs = args.get("objects")
    if not isinstance(objs, list) or not 1 <= len(objs) <= 64:
        raise OpError("objects must list 1 to 64 meshes")
    objs = [_mesh(n) for n in objs]
    name = _name(args, "material")
    raw = args.get("layers")
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_LAYERS:
        raise OpError(f"layers must list 1 to {MAX_LAYERS} layers, bottom first")
    specs = [_layer(r, i) for i, r in enumerate(raw)]
    if specs[0]["mask"]["by"] != "all":
        raise OpError("layers[0] is the base and covers everything, so it takes no mask")
    scale = _num(args, "scale", 1.0, 0.0001, 10000)
    seed = _int(args, "seed", 0, 0, 10000)
    slot = _int(args, "slot", 0, 0, 255)
    displace = args.get("displacement", False) is True
    for o in objs:
        if slot and slot >= len(o.material_slots):
            raise OpError(f"{o.name} has no material slot {slot}")
        for s in specs:
            att = s["mask"].get("attribute")
            if att and att not in o.data.attributes and att not in o.vertex_groups:
                raise OpError(f"{o.name} has no colour attribute or vertex group {att!r}")
            if (s["mapping"] == "uv" or s["mask"]["by"] == "image") and not o.data.uv_layers:
                raise OpError(f"{o.name} has no UV map; unwrap it with uv_unwrap or use mapping object")
    diag = max(max(o.dimensions) for o in objs) or 1.0
    sc = _scene()
    mat = bpy.data.materials.new("bgmcp surface new")
    try:
        mat.use_nodes = True
        nt = mat.node_tree
        nt.nodes.clear()
        g = _Graph(nt)
        co = _Coords(g, seed)
        state = {}
        used = [e for e in EXTRAS if any(s[e] for s in specs)]
        glows = any("emission" in s for s in specs)
        amounts = []
        for i, s in enumerate(specs):
            s["size"] *= scale
            s["depth"] *= scale
            w = None
            if s["evolve"]:
                w = g.node("ShaderNodeValue", label=f"L{i} time").outputs[0]
                a, b = sc.frame_start, max(sc.frame_end, sc.frame_start + 1)
                _key(w, [(a, 0.0), (b, s["evolve"] * (b - a) * sc.render.fps_base / sc.render.fps)])
            if s["pattern"] == "image":
                tint = g.node("ShaderNodeMix", data_type="RGBA", blend_type="MULTIPLY")
                for k, v in ((0, 1.0), (6, _image_node(g, co, s, i, s["image"], True)), (7, s["color"])):
                    g.put(tint.inputs[k], v)
                color = tint.outputs[2]
                f = 0.5
                h = g.node("ShaderNodeRGBToBW", {0: _image_node(g, co, s, i, s["height_image"], False)}).outputs[0] if "height_image" in s else 0.5
            else:
                f, h, joint = _pattern(g, co, s, i, w)
                color = g.mix_color(f, s["color"], s["color_b"])
                if joint is not None and "joint" in s:
                    color = g.mix_color(joint, color, s["joint"])
            rough = g.math("ADD", g.math("MULTIPLY", g.math("SUBTRACT", f, 0.5), s["roughness_var"]), s["roughness"], clamp=True)
            if "roughness_image" in s:
                rough = g.node("ShaderNodeRGBToBW", {0: _image_node(g, co, s, i, s["roughness_image"], False)}).outputs[0]
            height = g.math("MULTIPLY", h, s["depth"])
            if s["micro"]:
                # Grain 30 times finer than the pattern, so close-ups keep detail.
                grain = _noise(g, co.at({**s, "mapping": "object", "size": min(s["size"], 0.2 * scale) / 30}, i), detail=4.0).outputs[0]
                k = g.math("SUBTRACT", grain, 0.5)
                height = g.math("ADD", height, g.math("MULTIPLY", k, s["micro"] * max(s["depth"] * 0.15, s["size"] * 0.001)))
                rough = g.math("ADD", rough, g.math("MULTIPLY", k, 0.25 * s["micro"]), clamp=True)
            layer = {"color": color, "rough": rough, "metal": s["metallic"], "height": height, **{e: s[e] for e in used}}
            if glows:
                e = 0.0
                if "emission" in s:
                    e = 1.0 if s["glow"] == "all" else f if s["glow"] == "high" else g.math("SUBTRACT", 1.0, f)
                    e = g.math("MULTIPLY", e, s["emission_strength"])
                layer["glow"] = g.scale(g.join(*s.get("emission", (0, 0, 0))), e)
            if i == 0:
                state = layer
                continue
            m, amount = _mask(g, co, s["mask"], i, diag, scale)
            if amount is not None:
                amounts.append(f"L{i} amount")
            if s["opacity"] < 1:
                m = g.math("MULTIPLY", m, s["opacity"])
            if s["thickness"]:
                layer["height"] = g.math("ADD", layer["height"], g.math("ADD", state["height"], s["thickness"] * scale))
            for k in state:
                state[k] = (g.mix_color if k in ("color", "glow") else g.mix)(m, state[k], layer[k])
        bsdf = g.node("ShaderNodeBsdfPrincipled", {"Base Color": state["color"], "Roughness": state["rough"],
                                                   "Metallic": state["metal"]}, label="Surface")
        for e in used:
            g.put(bsdf.inputs[SOCKETS[e]], state[e])
        if "coat" in used:
            bsdf.inputs["Coat Roughness"].default_value = 0.05
        if "subsurface" in used:
            bsdf.inputs["Subsurface Scale"].default_value = 0.02 * diag
        if glows:
            g.put(bsdf.inputs["Emission Color"], state["glow"])
            bsdf.inputs["Emission Strength"].default_value = 1.0
        out = g.node("ShaderNodeOutputMaterial", {"Surface": bsdf.outputs[0]})
        relief = any(s["depth"] or s["thickness"] or s["micro"] or "height_image" in s for s in specs)
        if relief and displace:
            d = g.node("ShaderNodeDisplacement", {"Height": state["height"], "Midlevel": 0.0, "Scale": 1.0})
            nt.links.new(d.outputs[0], out.inputs["Displacement"])
            mat.displacement_method = "BOTH"
        elif relief:
            bump = g.node("ShaderNodeBump", {"Height": state["height"], "Distance": 1.0, "Strength": 1.0})
            nt.links.new(bump.outputs[0], bsdf.inputs["Normal"])
    except Exception:
        bpy.data.materials.remove(mat)
        raise
    old = bpy.data.materials.get(name)
    if old is not None:
        old.user_remap(mat)
        bpy.data.materials.remove(old)
    mat.name = name
    for o in objs:
        if o.material_slots:
            o.material_slots[slot].material = mat
        else:
            o.data.materials.append(mat)
    cycles_only = sorted({s["mask"]["by"] for s in specs} & {"edges"})
    return {"material": mat.name, "objects": [o.name for o in objs], "layers": len(specs), "nodes": len(nt.nodes),
            "amount_nodes": amounts, "replaced": old is not None,
            **({"note": "edge wear needs Cycles; bake it with surface_bake for EEVEE and game engines"} if cycles_only else {})}


# ---------------------------------------------------------------- baking

CHANNELS = ("base_color", "orm", "normal", "emission", "ao", "height", "alpha")
FLAT_UV = "Surface Bake"


class _Channel:
    """While active, materials show one input of their Principled BSDF as plain light."""

    def __init__(self, mats, channel, who, reach=1.0):
        self.undo = []
        self.found = False
        # Check every material first: a failure half way must not leave one rewired.
        parts = [(m.node_tree, *_principled(m, who)) for m in mats]
        for nt, bsdf, out in parts:
            surface = out.inputs["Surface"].links[0].from_socket
            em = nt.nodes.new("ShaderNodeEmission")
            made = [em]
            self.undo.append((nt, surface, out, made))
            em.inputs["Strength"].default_value = 1.0
            if channel == "height":
                src = self._height(bsdf, out)
            elif channel == "ao":
                # Baked from the shape alone: Cycles' own AO bake runs the whole material on every ray.
                made.append(nt.nodes.new("ShaderNodeAmbientOcclusion"))
                made[1].samples, made[1].only_local = 16, True
                made[1].inputs["Distance"].default_value = reach
                src = made[1].outputs["AO"]
            else:
                src = bsdf.inputs[{"base_color": "Base Color", "metallic": "Metallic", "roughness": "Roughness",
                                   "emission": "Emission Color", "alpha": "Alpha"}[channel]]
            if channel == "ao":
                nt.links.new(src, em.inputs["Color"])
            elif isinstance(src, bpy.types.NodeSocket):
                self.found |= src.is_linked
                self._feed(nt, src, em.inputs["Color"])
                if channel == "emission":
                    self._feed(nt, bsdf.inputs["Emission Strength"], em.inputs["Strength"])
            else:
                em.inputs["Color"].default_value = (src, src, src, 1)
            nt.links.new(em.outputs[0], out.inputs["Surface"])

    @staticmethod
    def _feed(nt, src, dst):
        if src.is_linked:
            nt.links.new(src.links[0].from_socket, dst)
            return
        v = src.default_value
        if hasattr(dst.default_value, "__len__"):
            v = tuple(v)[:3] if hasattr(v, "__len__") else (v,) * 3
            dst.default_value = (*v, 1.0)
        else:
            dst.default_value = v

    @staticmethod
    def _height(bsdf, out):
        for sock in (out.inputs["Displacement"], bsdf.inputs["Normal"]):
            if sock.is_linked and sock.links[0].from_node.type in ("BUMP", "DISPLACEMENT"):
                return sock.links[0].from_node.inputs["Height"]
        return 0.0

    def restore(self):
        for nt, surface, out, made in self.undo:
            nt.links.new(surface, out.inputs["Surface"])
            for n in made:
                nt.nodes.remove(n)


class _Baker:
    """Bakes float images of one mesh through Cycles and puts the scene back."""

    def __init__(self, o, size, uv, margin, source=None, extrusion=0.02, ray=0.0):
        self.o, self.size, self.uv, self.margin = o, size, uv, margin
        self.source, self.extrusion, self.ray = source, extrusion, ray
        self.sv = _Saved()
        self.targets = []

    def __enter__(self):
        sc = _scene()
        _object_mode()
        vl = bpy.context.view_layer
        self.selected = [x for x in vl.objects if x.select_get()]
        self.active = vl.objects.active
        self.img = bpy.data.images.new("bgmcp bake", self.size, self.size, alpha=True, float_buffer=True, is_data=True)
        try:
            for x in (self.o, self.source):
                if x is not None:
                    if x.name not in vl.objects:
                        raise OpError(f"{x.name} is not in the active view layer")
                    self.sv.set(x, "hide_render", False)
                    self.sv.set(x, "hide_viewport", False)
                    self.sv.set(x, "hide_select", False)
            # Bake to the active UV map: naming one makes Blender look for it on the source mesh too.
            self.sv.set(self.o.data.uv_layers, "active_index", self.o.data.uv_layers.find(self.uv))
            self.sv.set(sc.render, "engine", "CYCLES")
            self.sv.set(sc.cycles, "device", sc.cycles.device)
            _ops.setup_device("auto")
            self.sv.set(sc.cycles, "samples", 1)
            self.sv.set(sc.cycles, "use_adaptive_sampling", False)
            self.sv.set(sc.cycles, "use_denoising", False)
            self.sv.set(sc.cycles, "seed", 0)
            for m in _materials(self.o):
                nt = m.node_tree
                n = nt.nodes.new("ShaderNodeTexImage")
                n.image = self.img
                self.targets.append((nt, n, nt.nodes.active))
                for other in nt.nodes:
                    other.select = other == n
                nt.nodes.active = n
            _select_only([self.o] if self.source is None else [self.source, self.o])
            vl.objects.active = self.o
        except Exception:
            self.__exit__()
            raise
        return self

    def bake(self, kind, samples, alone=False):
        """HxWx4 floats. Texels no face covers stay 0 when margin is 0."""
        sc = _scene()
        sc.cycles.samples = samples
        extra = {}
        if self.source is not None and not alone:
            extra = {"use_selected_to_active": True, "cage_extrusion": self.extrusion, "max_ray_distance": self.ray}
        try:
            bpy.ops.object.bake(type=kind, margin=self.margin, use_clear=True, normal_space="TANGENT",
                                target="IMAGE_TEXTURES", save_mode="INTERNAL", **extra)
        except RuntimeError as e:
            raise OpError(f"bake failed: {str(e).strip().splitlines()[0][:300]}")
        px = np.empty(self.size * self.size * 4, dtype=np.float32)
        self.img.pixels.foreach_get(px)
        return px.reshape(self.size, self.size, 4)

    def __exit__(self, *_):
        for nt, n, active in self.targets:
            nt.nodes.remove(n)
            nt.nodes.active = active
        self.sv.restore()
        bpy.data.images.remove(self.img)
        vl = bpy.context.view_layer
        for x in vl.objects:
            x.select_set(x in self.selected)
        vl.objects.active = self.active


def _unwrap(o, layer):
    """A new packed UV map; the old ones stay as they are. Unwrapped at world scale, so a stretched
    object still gets even texels."""
    lay = o.data.uv_layers.new(name=layer, do_init=False)
    if lay is None:
        raise OpError(f"{o.name} already has the maximum number of UV maps")
    name = lay.name
    selected, active = list(bpy.context.selected_objects), bpy.context.view_layer.objects.active
    _object_mode()
    me = o.data.copy()
    tmp = bpy.data.objects.new("bgmcp unwrap", me)
    try:
        me.transform(o.matrix_world.to_3x3().to_4x4())
        me.uv_layers.active = me.uv_layers[name]
        _scene().collection.objects.link(tmp)
        _select_only([tmp])
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.reveal(select=True)
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.smart_project(angle_limit=math.radians(66), island_margin=0.01)
        bpy.ops.object.mode_set(mode="OBJECT")
        uvs = np.empty(len(me.loops) * 2, dtype=np.float32)
        me.uv_layers[name].data.foreach_get("uv", uvs)
        o.data.uv_layers[name].data.foreach_set("uv", uvs)
        o.data.uv_layers.active = o.data.uv_layers[name]
        o.data.update()
    finally:
        _object_mode()
        bpy.data.objects.remove(tmp)
        bpy.data.meshes.remove(me)
        bpy.context.view_layer.update()  # drops the removed object from the layer's list
        _select_only(selected)
        bpy.context.view_layer.objects.active = active
    return name


def _uv_for(o, args, allow_new=True):
    """The UV map to write into: named, active, or a new unwrap. Overlapping maps are refused."""
    want = args.get("uv")
    if args.get("unwrap", False) is True:
        return _unwrap(o, FLAT_UV), True
    if not o.data.uv_layers:
        if not allow_new:
            raise OpError(f"{o.name} has no UV map")
        return _unwrap(o, FLAT_UV), True
    lay = o.data.uv_layers.get(_name(args, "uv")) if want is not None else o.data.uv_layers.active
    if lay is None:
        raise OpError(f"{o.name} has no UV map {want!r}")
    me = o.data
    uvs = np.empty(len(me.loops) * 2, dtype=np.float32)
    lay.data.foreach_get("uv", uvs)
    uvs = uvs.reshape(-1, 2)
    me.calc_loop_triangles()
    tris = np.empty(len(me.loop_triangles) * 3, dtype=np.int32)
    me.loop_triangles.foreach_get("loops", tris)
    # Automatic unwraps can fold a sliver or two. Refuse only what would show.
    if (shared := sm.overlap_share(uvs[tris].reshape(-1, 3, 2))) > 0.005:
        raise OpError(f"UV map {lay.name!r} overlaps itself on {shared * 100:.0f}% of its area, so two places would share texels. "
                      "Pass unwrap: true for a new map.")
    if not np.isfinite(uvs).all() or uvs.min() < -1e-4 or uvs.max() > 1.0001:
        raise OpError(f"UV map {lay.name!r} leaves the 0-1 square. Pass unwrap: true for a new map.")
    return lay.name, False


def _drop_uv(o, name):
    lay = o.data.uv_layers.get(name)
    if lay is not None:
        o.data.uv_layers.remove(lay)


def _texture(path, rgb, srgb, alpha=None):
    """Save an 8-bit PNG and load it as an image datablock (reusing one already on that path)."""
    a = sm.to_srgb(rgb) if srgb else np.clip(rgb, 0, 1)
    if alpha is None:
        _save_pixels(path, a)
    else:
        h, w = a.shape[:2]
        img = bpy.data.images.new("bgmcp surface tmp", w, h, alpha=True)
        try:
            img.colorspace_settings.name = "Non-Color"
            img.alpha_mode = "CHANNEL_PACKED"
            img.pixels.foreach_set(np.concatenate([a, np.clip(alpha, 0, 1)[..., None]], -1).astype(np.float32).ravel())
            save_image(img, path)
        finally:
            bpy.data.images.remove(img)
    out = bpy.data.images.load(path, check_existing=True)
    out.reload()
    out.colorspace_settings.name = "sRGB" if srgb else "Non-Color"
    return out


def _constant(mats, socket):
    """A setting shared by all materials and not driven by a texture, or None."""
    vals = set()
    for m in mats:
        s = _principled(m, "the mesh")[0].inputs[socket]
        vals.add(None if s.is_linked else round(float(s.default_value), 6))
    return vals.pop() if len(vals) == 1 else None


def _as_they_are(mats):
    """Glass, lamps and see-through parts that are the same all over: a game file carries them as they are, and one
    baked material for the whole mesh would turn them into painted plaster."""
    out = []
    for m in mats:
        q = _principled(m, "the mesh")[0].inputs
        lit = q["Emission Strength"].default_value > 0 and max(q["Emission Color"].default_value[:3]) > 0
        if not any(s.is_linked for s in q) and (q["Transmission Weight"].default_value > 0 or q["Alpha"].default_value < 1 or lit):
            out.append(m)
    return out if len(out) < len(mats) else []


def op_surface_bake(args):
    o = _mesh(_name(args, "object"))
    src_name = _name(args, "from_object", required=False)
    src = _mesh(src_name) if src_name else None
    if src == o:
        raise OpError("from_object must be a different mesh")
    name = _name(args, "name", required=False) or o.name
    size = _pow2(args, "size", 1024)
    samples = _int(args, "samples", 16, 1, 1024)
    ao_samples = _int(args, "ao_samples", 64, 1, 4096)
    maps = args.get("maps", ["base_color", "orm", "normal"])
    if not isinstance(maps, list) or not maps or any(m not in CHANNELS for m in maps):
        raise OpError(f"maps must list some of: {', '.join(CHANNELS)}")
    apply = args.get("apply", True) is not False
    if apply and not {"base_color", "orm", "normal"} <= set(maps):
        raise OpError("apply needs base_color, orm and normal; pass apply: false for single maps")
    extrusion = _num(args, "cage_extrusion", 0.02, 0, 10)
    ray = _num(args, "max_ray_distance", 0.0, 0, 100)
    shown = src or o
    mats = _materials(shown)
    for m in mats:
        _principled(m, shown.name)
    made_slot = False
    if src is not None and not o.material_slots:
        o.data.materials.append(bpy.data.materials.new(f"{o.name} baked"))
        made_slot = True
    _materials(o)
    d = os.path.join(_root(), "textures", name)
    if os.path.realpath(d) != d:
        raise OpError("the texture folder must not be a link")
    os.makedirs(d, exist_ok=True)
    t0 = time.monotonic()
    uv, new_uv = _uv_for(o, args)
    done = {}
    notes = []
    try:
        with _Baker(o, size, uv, 0, src, extrusion, ray) as b:
            def channel(c, n=samples):
                _ops.progress(f"baking {c}")
                ch = _Channel(mats, c, shown.name, max(shown.dimensions))
                try:
                    return b.bake("EMIT", n)[..., :3], ch.found
                finally:
                    ch.restore()

            raw = {}
            if "base_color" in maps:
                raw["base_color"] = channel("base_color")[0]
            if "alpha" in maps:
                raw["alpha"] = channel("alpha")[0][..., 0]
            if "orm" in maps or "ao" in maps:
                raw["ao"] = channel("ao", math.ceil(ao_samples / 16))[0][..., 0]
            if "orm" in maps:
                raw["orm"] = np.stack([raw["ao"], channel("roughness")[0][..., 0], channel("metallic")[0][..., 0]], -1)
            if "normal" in maps:
                _ops.progress("baking normals")
                raw["normal"] = b.bake("NORMAL", samples)[..., :3]
            if "emission" in maps:
                raw["emission"] = channel("emission")[0]
            if "height" in maps:
                raw["height"], found = channel("height")
                raw["height"] = raw["height"][..., 0]
                if not found:
                    notes.append("no material has a height, so the height map is flat")
            covered = b.bake("EMIT", 1, alone=True)[..., 3] > 0.5
        for m, a in raw.items():
            raw[m] = sm.pad_islands(a if a.ndim == 3 else a[..., None], covered)
            if a.ndim == 2:
                raw[m] = raw[m][..., 0]
    except Exception:
        if new_uv:
            _drop_uv(o, uv)
        if made_slot:
            o.data.materials.clear()
        raise
    glow = height_range = None
    images = {}
    for m, a in raw.items():
        path = os.path.join(d, f"{m}.png")
        if m == "ao" and "ao" not in maps or m == "alpha":
            continue
        if m == "emission":
            glow = float(a.max())
            a = a / max(glow, 1e-6)
        elif m == "height":
            lo, hi = float(a[covered].min()), float(a[covered].max())
            height_range = [lo, hi]
            a = np.repeat(((a - lo) / max(hi - lo, 1e-9))[..., None], 3, -1)
        elif m == "ao":
            a = np.repeat(a[..., None], 3, -1)
        images[m] = _texture(path, a, m in ("base_color", "emission"), raw.get("alpha") if m == "base_color" else None)
        done[m] = path
    result = {"object": o.name, "size": size, "uv": uv, "new_uv": new_uv, "textures": done,
              "coverage": round(float(covered.mean()), 4), "seconds": round(time.monotonic() - t0, 2)}
    if glow is not None:
        result["emission_strength"] = round(glow, 4)
    if height_range:
        result["height_range_m"] = [float(f"{v:.6g}") for v in height_range]
    asis = _as_they_are(mats) if apply and src is None else []
    mats = [m for m in mats if m not in asis]
    lost = [k for k, s in SOCKETS.items() if any(_principled(m, "")[0].inputs[s].is_linked for m in mats)]
    if apply:
        mixed = [k for k, s in SOCKETS.items() if k not in lost and _constant(mats, s) is None]
        if mixed:
            notes.append(f"{', '.join(mixed)} differ between the materials, and one baked material can't hold that, so they are left out")
        if "emission" not in maps and any(q["Emission Strength"].is_linked or q["Emission Strength"].default_value > 0 and (q["Emission Color"].is_linked or max(q["Emission Color"].default_value[:3]) > 0)
                                          for q in (_principled(m, "")[0].inputs for m in mats)):
            notes.append("the glow is left out; add emission to maps to keep it")
        mat = _baked_material(f"{name} baked", images, uv, mats, glow, "alpha" in raw)
        wears = [s.material for s in o.material_slots]
        slot = np.empty(len(o.data.polygons), dtype=np.int32)
        o.data.polygons.foreach_get("material_index", slot)
        o.data.materials.clear()
        for m in (mat, *asis):
            o.data.materials.append(m)
        to = np.array([asis.index(m) + 1 if m in asis else 0 for m in wears], dtype=np.int32)
        o.data.polygons.foreach_set("material_index", to[np.clip(slot, 0, len(to) - 1)])
        if asis:
            result["kept"] = [m.name for m in asis]
        o.data.update()
        o.data.uv_layers[uv].active_render = True
        result["material"] = mat.name
    if lost:
        notes.append(f"{', '.join(lost)} vary over the surface and have no baked map, so they are left out")
    if notes:
        result["note"] = "; ".join(notes)
    return result


def _baked_material(name, images, uv, mats, glow, alpha):
    keep = {k: _constant(mats, s) for k, s in SOCKETS.items()}
    ior = _constant(mats, "IOR")
    m = bpy.data.materials.new("bgmcp surface new")
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    g = _Graph(nt)
    at = g.node("ShaderNodeUVMap", uv_map=uv).outputs[0]
    tex = {k: g.node("ShaderNodeTexImage", {0: at}, label=k, image=i) for k, i in images.items() if k != "height"}
    bsdf = g.node("ShaderNodeBsdfPrincipled", {"Base Color": tex["base_color"].outputs["Color"]})
    orm = g.node("ShaderNodeSeparateColor", {"Color": tex["orm"].outputs["Color"]})
    nt.links.new(orm.outputs[1], bsdf.inputs["Roughness"])
    nt.links.new(orm.outputs[2], bsdf.inputs["Metallic"])
    nm = g.node("ShaderNodeNormalMap", {"Color": tex["normal"].outputs["Color"]}, uv_map=uv)
    nt.links.new(nm.outputs[0], bsdf.inputs["Normal"])
    if "emission" in tex and glow:
        nt.links.new(tex["emission"].outputs["Color"], bsdf.inputs["Emission Color"])
        bsdf.inputs["Emission Strength"].default_value = glow
    if alpha:
        nt.links.new(tex["base_color"].outputs["Alpha"], bsdf.inputs["Alpha"])
    for k, v in keep.items():
        if v is not None:
            bsdf.inputs[SOCKETS[k]].default_value = v
    if ior is not None:
        bsdf.inputs["IOR"].default_value = ior
    g.node("ShaderNodeOutputMaterial", {"Surface": bsdf.outputs[0]})
    # The glTF exporter reads occlusion from a node group with this name.
    grp = bpy.data.node_groups.get("glTF Material Output")
    if grp is None:
        grp = bpy.data.node_groups.new("glTF Material Output", "ShaderNodeTree")
        grp.interface.new_socket("Occlusion", in_out="INPUT", socket_type="NodeSocketFloat")
    if "Occlusion" in grp.interface.items_tree:
        n = g.node("ShaderNodeGroup", node_tree=grp)
        nt.links.new(orm.outputs[0], n.inputs["Occlusion"])
    _rename(m, name, mats)
    return m


def _rename(m, name, keep=()):
    """Take over the name of an earlier result, but never touch a material that is still an input."""
    old = bpy.data.materials.get(name)
    if old is not None and old not in keep:
        old.user_remap(m)
        bpy.data.materials.remove(old)
    m.name = name


# ---------------------------------------------------------------- surface_tile

def op_surface_tile(args):
    path = _path(args, "image", IMAGE_EXT, must_exist=True)
    name = _name(args, "name")
    overlap = _num(args, "overlap", 0.2, 0.02, 0.45)
    flat = _num(args, "flatten_light", 0.7, 0, 1)
    size = _pow2(args, "size", 1024)
    tile_m = _num(args, "tile_m", 1.0, 0.0001, 1000)
    depth = _num(args, "depth", tile_m * 0.01, 0, 100)
    rough = _num(args, "roughness", 0.6, 0, 1)
    img = _rgb(path)
    if min(img.shape[:2]) < 64 or max(img.shape[:2]) > 8192:
        raise OpError("the image must be 64 to 8192 pixels on each side")
    n = min(img.shape[:2])
    y, x = (img.shape[0] - n) // 2, (img.shape[1] - n) // 2
    img = img[y:y + n, x:x + n]
    before = sm.seam_ratio(sm.to_srgb(img))
    if flat:
        img = sm.flatten_light(img, flat)
    out = sm.make_tileable(img, overlap)
    k = out.shape[0]
    if k != size:
        # Average down in whole steps first so shrinking does not alias, then sample with wrap-around.
        f = k // size
        if f > 1:
            k2 = k // f * f
            out = sm.bilinear(np.pad(out, ((1, 1), (1, 1), (0, 0)), mode="wrap"),
                              *[(v.ravel() + 0.5) * k / k2 + 1 for v in np.meshgrid(np.arange(k2), np.arange(k2))]).reshape(k2, k2, 3)
            out = out.reshape(k2 // f, f, k2 // f, f, 3).mean((1, 3))
            k = out.shape[0]
        gx, gy = np.meshgrid(np.arange(size), np.arange(size))
        out = sm.bilinear(np.pad(out, ((1, 1), (1, 1), (0, 0)), mode="wrap"), (gx.ravel() + 0.5) * k / size + 1,
                          (gy.ravel() + 0.5) * k / size + 1).reshape(size, size, 3)
    height = sm.height_from_image(out)
    maps = {"base_color": (out, True), "height": (np.repeat(height[..., None], 3, -1), False),
            "normal": (sm.normal_from_height(height * depth, tile_m / size), False),
            "roughness": (np.repeat(np.clip(rough + (0.5 - height) * 0.3, 0, 1)[..., None], 3, -1), False)}
    d = os.path.join(_root(), "textures", name)
    if os.path.realpath(d) != d:
        raise OpError("the texture folder must not be a link")
    os.makedirs(d, exist_ok=True)
    files = {}
    for m, (a, srgb) in maps.items():
        files[m] = os.path.join(d, f"{m}.png")
        _save_pixels(files[m], sm.to_srgb(a) if srgb else a)
        for im in bpy.data.images:
            if im.source == "FILE" and os.path.realpath(bpy.path.abspath(im.filepath)) == files[m]:
                im.reload()
    after = sm.seam_ratio(sm.to_srgb(out))
    return {"textures": files, "size": size, "seam_before": round(before, 3), "seam_after": round(after, 3),
            "seamless": after < 1.5, "depth_m": depth,
            "note": "height, normal and roughness are guessed from brightness, not measured",
            "layer": {"image": os.path.relpath(files["base_color"], _root()).replace(os.sep, "/"),
                      "height_image": os.path.relpath(files["height"], _root()).replace(os.sep, "/"),
                      "roughness_image": os.path.relpath(files["roughness"], _root()).replace(os.sep, "/"),
                      "size": tile_m, "depth": depth}}


# ---------------------------------------------------------------- surface_views

RIGS = {
    "box6": [(0, 0), (90, 0), (180, 0), (270, 0), (0, 90), (0, -90)],
    "ring4": [(0, 10), (90, 10), (180, 10), (270, 10)],
    "ring6": [(k * 60, 10) for k in range(6)],
    "ring8": [(k * 45, 10) for k in range(8)],
    "full10": [*((k * 45, 15) for k in range(8)), (0, 85), (0, -85)],
    "front": [(0, 0)],
}
CONTROLS = ("depth", "normal", "edges", "clay", "mask", "current", "missing")
SIDES = ("front", "front right", "right side", "back right", "back", "back left", "left side", "front left")
MAT_FACING = "bgmcp surface facing"
MAT_WHITE = "bgmcp surface white"
COVERAGE = "coverage.png"


def _fingerprint(o):
    """Shape of the evaluated mesh in its own space: the pack is only valid for this."""
    ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    me = ev.to_mesh()
    try:
        co = np.empty(len(me.vertices) * 3, dtype=np.float32)
        me.vertices.foreach_get("co", co)
        idx = np.empty(len(me.loops), dtype=np.int32)
        me.loops.foreach_get("vertex_index", idx)
        co = co.reshape(-1, 3)
        # Weighted sums over every vertex, not a hash of positions: subdividing the same mesh again
        # moves vertices by float noise, which must not count, while moving one vertex must.
        k = np.arange(co.size, dtype=np.float64)
        shape = {"faces": hashlib.sha256(idx.tobytes()).hexdigest()[:16],
                 "sums": [round(float((np.cos(k * a + 1) * co.ravel()).sum()), 6) for a in (0.7548777, 1.3247180, 2.2360680, 2.6457513)]}
        world = co @ np.array(o.matrix_world.to_3x3()).T + np.array(o.matrix_world.translation)
    finally:
        ev.to_mesh_clear()
    lo, hi = world.min(0), world.max(0)
    center = (lo + hi) / 2
    return shape, center, float(np.linalg.norm(world - center, axis=1).max())


def _emit_material(kind):
    name = MAT_FACING if kind == "facing" else MAT_WHITE
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    g = _Graph(nt)
    v = (1.0, 1.0, 1.0)
    if kind == "facing":
        geo = g.node("ShaderNodeNewGeometry")
        v = g.node("ShaderNodeVectorMath", {0: geo.outputs["Normal"], 1: geo.outputs["Incoming"]}, operation="DISTANCE").outputs["Value"]
    em = g.node("ShaderNodeEmission", {"Color": v, "Strength": 1.0})
    g.node("ShaderNodeOutputMaterial", {"Surface": em.outputs[0]})
    return m


def _render_flat(sc, path, w, h, samples, override=None):
    """Render emission exactly: no light bounces, no view transform, linear 16-bit PNG over black."""
    sv = _Saved()
    r = sc.render
    try:
        sv.set(r, "engine", "CYCLES")
        sv.set(sc.cycles, "device", sc.cycles.device)
        _ops.setup_device("auto")
        for owner, k, v in ((sc.cycles, "samples", samples), (sc.cycles, "use_adaptive_sampling", False),
                            (sc.cycles, "use_denoising", False), (sc.cycles, "seed", 0), (r, "use_motion_blur", False),
                            (r, "film_transparent", True), (r, "use_compositing", False), (r, "use_sequencer", False),
                            (r, "dither_intensity", 0.0), (r, "resolution_x", w), (r, "resolution_y", h),
                            (r, "resolution_percentage", 100), (sc.view_settings, "view_transform", "Raw"),
                            (sc.view_settings, "look", "None"), (sc.view_settings, "exposure", 0.0),
                            (sc.view_settings, "gamma", 1.0)):
            sv.set(owner, k, v)
        im = r.image_settings
        sv.set(im, "color_depth", im.color_depth)
        sv.set(im, "color_mode", im.color_mode)
        if hasattr(im, "media_type"):
            sv.set(im, "media_type", "IMAGE")
        sv.set(im, "file_format", "PNG")
        sv.set(im, "color_mode", "RGB")
        sv.set(im, "color_depth", "16")
        sv.set(bpy.context.view_layer, "material_override", override)
        sv.set(r, "filepath", path)
        bpy.ops.render.render(write_still=True)
    finally:
        sv.restore()


class _Stage:
    """Only the mesh is visible, seen by a throwaway camera."""

    def __init__(self, o, lens):
        self.o, self.lens = o, lens

    def __enter__(self):
        sc = _scene()
        self.sv = _Saved()
        for x in sc.objects:
            self.sv.set(x, "hide_render", x != self.o)
        data = bpy.data.cameras.new("bgmcp surface cam")
        data.lens, data.sensor_width, data.clip_start = self.lens, 36, 1e-4
        data.clip_end = 1e6
        self.cam = bpy.data.objects.new("bgmcp surface cam", data)
        sc.collection.objects.link(self.cam)
        self.sv.set(sc, "camera", self.cam)
        self.sv.set(sc.render, "pixel_aspect_x", 1.0)
        self.sv.set(sc.render, "pixel_aspect_y", 1.0)
        self.sv.set(sc.render, "use_border", False)
        return self

    def look(self, matrix):
        self.cam.matrix_world = matrix
        bpy.context.view_layer.update()

    def __exit__(self, *_):
        self.sv.restore()
        data = self.cam.data
        bpy.data.objects.remove(self.cam)
        bpy.data.cameras.remove(data)


def _view_words(az, el):
    if el > 60:
        return "top view, from above"
    if el < -60:
        return "bottom view, from below"
    side = SIDES[int(((az % 360) + 22.5) // 45) % 8]
    return side + " view" + (", slightly from above" if el > 25 else ", slightly from below" if el < -25 else "")


def _camera_matrix(center, dist, az, el):
    """azimuth 0 looks at the front (-Y side), 90 at the +X side."""
    a, e = math.radians(az), math.radians(max(-89.999, min(89.999, el)))
    away = mathutils.Vector((math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e)))
    m = away.to_track_quat("Z", "Y").to_matrix().to_4x4()
    m.translation = mathutils.Vector(center) + away * dist
    return m


def _sheet(paths, cols, size, out):
    rows = math.ceil(len(paths) / cols)
    a = np.zeros((rows * size, cols * size, 3), dtype=np.float32)
    for k, p in enumerate(paths):
        r, c = divmod(k, cols)
        y = (rows - 1 - r) * size  # first view top left, arrays start at the bottom
        a[y:y + size, c * size:(c + 1) * size] = _load_pixels(p)[..., :3]
    _save_pixels(out, a)


def op_surface_views(args):
    o = _mesh(_name(args, "object"))
    name = _name(args, "name")
    views = args.get("views", "box6")
    if isinstance(views, str):
        rig = RIGS[_choice(args, "views", "box6", tuple(RIGS))]
    else:
        if not isinstance(views, list) or not 1 <= len(views) <= 16:
            raise OpError("views must be a rig name or 1 to 16 [azimuth, elevation] pairs")
        rig = [tuple(_vec({"view": v}, "view", None, -360, 360, 2)) for v in views]
        if any(abs(e) > 90 for _, e in rig):
            raise OpError("elevation must be between -90 and 90")
    size = _int(args, "size", 1024, 128, 4096)
    if size % 8:
        raise OpError("size must be a multiple of 8, which image models need")
    controls = args.get("controls", ["depth", "normal", "edges", "clay"])
    if not isinstance(controls, list) or not controls or any(c not in CONTROLS for c in controls):
        raise OpError(f"controls must list some of: {', '.join(CONTROLS)}")
    lens = _num(args, "lens_mm", 70, 10, 300)
    margin = _num(args, "margin", 1.08, 1, 3)
    sheet = args.get("sheet", True) is not False and len(rig) > 1
    cols = {4: 2, 6: 3, 8: 4}.get(len(rig), math.ceil(math.sqrt(len(rig))))
    if sheet and max(cols, math.ceil(len(rig) / cols)) * size > 8192:
        raise OpError("the sheet would be over 8192 pixels; use a smaller size or sheet: false")
    if "current" in controls:
        for m in _materials(o):
            _principled(m, o.name)
    d = _pack_dir(name, create=True)
    keep = os.path.join(d, COVERAGE)
    sc = _scene()
    frame = sc.frame_current
    shape, center, radius = _fingerprint(o)
    if radius <= 0:
        raise OpError(f"{o.name} has no size")
    half = math.atan(18 / lens)
    dist = radius * margin / math.sin(half)
    out, files, t0 = [], [], time.monotonic()
    want = set(controls)
    with bundle(d, "surface.json") as new:  # all pictures and their list change together
        with _Stage(o, lens) as st:
            near, far = math.inf, 0.0
            for k, (az, el) in enumerate(rig, 1):
                _ops.progress(f"measuring view {k} of {len(rig)}")
                st.look(_camera_matrix(center, dist, az, el))
                p = os.path.join(new, f"view_{k:02d}_range.exr")
                _render_controls(sc, "depth_raw", p, [frame, frame], size, size, 1, 1.0, 2.0, False)
                z = _load_pixels(p)[..., 0]
                z = z[z > 1e-6]
                if z.size:
                    near, far = min(near, float(z.min())), max(far, float(z.max()))
            if far <= 0:
                raise OpError(f"{o.name} is not visible in any view")
            # One range for every view. The farthest point keeps some brightness over the black background.
            near, far = near * 0.999, far + (far - near) * 0.15 + near * 0.002
            for k, (az, el) in enumerate(rig, 1):
                _ops.progress(f"view {k} of {len(rig)}")
                stem = os.path.join(new, f"view_{k:02d}_")
                m = _camera_matrix(center, dist, az, el)
                st.look(m)
                f = [frame, frame]
                if want & {"depth", "edges"}:
                    _render_controls(sc, "depth", stem + "depth.png", f, size, size, 4, near, far, False)
                if want & {"normal", "edges"}:
                    _render_controls(sc, "normal", stem + "normal.png", f, size, size, 4, near, far, False)
                if "edges" in want:
                    e = _edges(stem + "depth.png", stem + "normal.png")
                    _save_pixels(stem + "edges.png", np.repeat(e[..., None], 3, -1).astype(np.float32))
                if "clay" in want:
                    _render_flat(sc, stem + "clay.png", size, size, 8, _emit_material("facing"))
                    a = _load_pixels(stem + "clay.png")[..., :3]
                    _save_pixels(stem + "clay.png", np.where(a > 0, 0.12 + 0.7 * a, 0))
                if "mask" in want:
                    _render_flat(sc, stem + "mask.png", size, size, 8, _emit_material("white"))
                if "current" in want:
                    ch = _Channel(_materials(o), "base_color", o.name)
                    try:
                        _render_flat(sc, stem + "current.png", size, size, 16)
                    finally:
                        ch.restore()
                    _save_pixels(stem + "current.png", sm.to_srgb(_load_pixels(stem + "current.png")[..., :3]))
                if "missing" in want:
                    _render_flat(sc, stem + "missing.png", size, size, 4, _missing_material(keep, d))
                    a = _load_pixels(stem + "missing.png")[..., :1]
                    _save_pixels(stem + "missing.png", np.repeat(a > 0.5, 3, -1).astype(np.float32))
                for c in ("depth", "normal"):  # made only for the edges
                    if c not in want and os.path.isfile(stem + c + ".png"):
                        os.remove(stem + c + ".png")
                rel = o.matrix_world.inverted() @ m
                out.append({"view": k, "azimuth_deg": az, "elevation_deg": el, "words": _view_words(az, el),
                            "camera_in_object": [[float(x) for x in r] for r in rel],
                            "files": {c: os.path.basename(stem + c + ".png") for c in controls}})
                files += [stem + "range.exr", *(stem + c + ".png" for c in controls)]
            intr = _intrinsics(st.cam, size, size)
        sheets = {}
        if sheet:
            for c in controls:
                p = os.path.join(new, f"sheet_{c}.png")
                _sheet([os.path.join(new, v["files"][c]) for v in out], cols, size, p)
                sheets[c] = os.path.basename(p)
                files.append(p)
        doc = {"schema": SCHEMA, "name": name, "object": o.name, "shape": shape, "frame": frame, "size": size, "lens_mm": lens,
               "intrinsics": intr, "radius_m": radius, "object_matrix": [[float(x) for x in r] for r in o.matrix_world],
               "sheet": {"columns": cols, "rows": math.ceil(len(rig) / cols), "files": sheets} if sheet else None,
               "views": out, "files": [{"path": os.path.basename(p), "sha256": _sha256(p)} for p in files]}
        with open(os.path.join(new, "surface.json"), "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=1)
    return {"pack": name, "folder": d, "object": o.name, "views": [{"view": v["view"], "words": v["words"]} for v in out],
            "controls": controls, "size": size, **({"sheets": sorted(sheets.values()), "sheet_grid": [cols, doc["sheet"]["rows"]]} if sheet else {}),
            "seconds": round(time.monotonic() - t0, 2)}


def _missing_material(coverage, d):
    """White where no picture has reached yet."""
    m = _emit_material("white")
    info = _projection(d)
    if info is None or not os.path.isfile(coverage):
        return m
    nt = m.node_tree
    g = _Graph(nt)
    img = bpy.data.images.load(coverage, check_existing=True)
    img.reload()
    img.colorspace_settings.name = "Non-Color"
    t = g.node("ShaderNodeTexImage", {0: g.node("ShaderNodeUVMap", uv_map=info["uv"]).outputs[0]}, image=img)
    em = next(n for n in nt.nodes if n.type == "EMISSION")
    nt.links.new(g.math("SUBTRACT", 1.0, t.outputs["Color"]), em.inputs["Color"])
    return m


def _projection(d):
    p = os.path.join(d, "projection.json")
    if not os.path.isfile(p):
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------- surface_project

def _open_pack(name):
    d = _pack_dir(name)
    p = os.path.join(d, "surface.json")
    if not os.path.isfile(p):
        raise OpError(f"no surface pack {name!r}; make one with surface_views")
    with open(p, encoding="utf-8") as f:
        doc = json.load(f)
    if doc.get("schema") != SCHEMA:
        raise OpError(f"{name} is not a surface pack")
    o = _mesh(doc["object"])
    shape, _, _ = _fingerprint(o)
    was = doc["shape"]
    if shape["faces"] != was["faces"] or max(abs(a - b) for a, b in zip(shape["sums"], was["sums"])) > 1e-3 * doc["radius_m"]:
        raise OpError(f"{o.name} has changed shape since surface_views (edited, or posed on another frame than "
                      f"{doc['frame']}), so the pictures would land in the wrong place. Run surface_views again.")
    return d, doc, o


def _pictures(args, doc):
    """view number -> linear picture, from single images or one sheet."""
    size = doc["size"]
    out, sources = {}, []
    images, sheet = args.get("images"), args.get("sheet")
    if (images is None) == (sheet is None):
        raise OpError("pass either images or sheet")
    if sheet is not None:
        if not doc["sheet"]:
            raise OpError("this pack has no sheet layout")
        path = _path(args, "sheet", IMAGE_EXT, must_exist=True)
        a = _rgb(path)
        cols, rows = doc["sheet"]["columns"], doc["sheet"]["rows"]
        h, w = a.shape[:2]
        if abs((w / cols) / (h / rows) - 1) > 0.02:
            raise OpError(f"the sheet is {w}x{h}, but its {cols}x{rows} grid of square views needs an aspect of {cols}:{rows}")
        for v in doc["views"]:
            r, c = divmod(v["view"] - 1, cols)
            y0, y1 = round((rows - 1 - r) * h / rows), round((rows - r) * h / rows)
            x0, x1 = round(c * w / cols), round((c + 1) * w / cols)
            out[v["view"]] = a[y0:y1, x0:x1]
        return out, [{"sheet": os.path.relpath(path, _root()).replace(os.sep, "/"), "sha256": _sha256(path)}]
    if not isinstance(images, list) or not 1 <= len(images) <= 16:
        raise OpError("images must list 1 to 16 pictures")
    for i, it in enumerate(images):
        if not isinstance(it, dict) or set(it) != {"view", "path"}:
            raise OpError(f"images[{i}] takes view and path")
        k = _int(it, "view", None, 1, len(doc["views"]))
        if k in out:
            raise OpError(f"images[{i}]: view {k} is listed twice")
        path = _in_ws(it["path"], f"images[{i}].path")
        a = _rgb(path)
        h, w = a.shape[:2]
        if min(h, w) < 64 or abs(w / h - 1) > 0.02:
            raise OpError(f"images[{i}] is {w}x{h}; it must be square like the {size}x{size} view it was made from")
        out[k] = a
        sources.append({"view": k, "path": os.path.relpath(path, _root()).replace(os.sep, "/"), "sha256": _sha256(path)})
    return out, sources


def _texel_maps(o, size, uv):
    """Position and normal in object space for every covered texel."""
    keep = [(s, s.material) for s in o.material_slots]
    had = len(keep)
    m = bpy.data.materials.new("bgmcp surface texels")
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    g = _Graph(nt)
    geo = g.node("ShaderNodeNewGeometry")
    pos = g.node("ShaderNodeVectorTransform", {"Vector": geo.outputs["Position"]}, vector_type="POINT", convert_from="WORLD", convert_to="OBJECT")
    nor = g.node("ShaderNodeVectorTransform", {"Vector": geo.outputs["Normal"]}, vector_type="NORMAL", convert_from="WORLD", convert_to="OBJECT")
    em = g.node("ShaderNodeEmission", {"Strength": 1.0})
    g.node("ShaderNodeOutputMaterial", {"Surface": em.outputs[0]})
    try:
        if not had:
            o.data.materials.append(m)
        for s in o.material_slots:
            s.material = m
        with _Baker(o, size, uv, 0) as b:
            # Emission clips below zero, so positions and normals are shifted up before the bake.
            r = 2 * max(max(abs(c) for c in v) for v in o.bound_box) + 1
            nt.links.new(g.vec("ADD", pos.outputs[0], (r, r, r)), em.inputs["Color"])
            p = b.bake("EMIT", 1)
            covered = p[..., 3] > 0.5
            nt.links.new(g.vec("ADD", nor.outputs[0], (2, 2, 2)), em.inputs["Color"])
            n = b.bake("EMIT", 1)
    finally:
        if not had:
            o.data.materials.clear()
        for s, mat in keep:
            s.material = mat
        bpy.data.materials.remove(m)
    n = n[covered][:, :3] - 2
    return covered, p[covered][:, :3].astype(np.float64) - r, n


def _views_of(d, doc, o):
    """Cameras in the pack's world space, with depth and the pixels that are safe to read."""
    om = np.array(doc["object_matrix"])
    res = {}
    for v in doc["views"]:
        world = mathutils.Matrix(om.tolist()) @ mathutils.Matrix(v["camera_in_object"])
        depth = _load_pixels(os.path.join(d, f"view_{v['view']:02d}_range.exr"))[..., 0]
        res[v["view"]] = {"world_to_cv": np.array(CV_FLIP @ world.inverted()), "intr": doc["intrinsics"],
                          "eye": np.array(world.translation), "radius": doc["radius_m"], "depth": depth,
                          "solid": sm.solid(depth, doc["intrinsics"]["fx"], doc["radius_m"])}
    return om, res


def _spread(points, colors, seen):
    """Colour for texels no view saw: the nearest painted places in 3D, so it runs on over UV seams."""
    rng = np.random.default_rng(0)
    have, need = np.flatnonzero(seen), np.flatnonzero(~seen)
    pick = have if have.size <= 20000 else rng.choice(have, 20000, replace=False)
    tree = mathutils.kdtree.KDTree(pick.size)
    for i, k in enumerate(pick):
        tree.insert(points[k], i)
    tree.balance()
    # Query one texel per small 3D cell; its neighbours then blend by their own distance.
    span = np.ptp(points[need], axis=0).max() or 1.0
    cell = np.floor((points[need] - points[need].min(0)) / (span / 48)).astype(np.int64)
    _, first, inv = np.unique(cell @ np.array([1, 4096, 4096 ** 2]), return_index=True, return_inverse=True)
    k = min(12, pick.size)
    near = np.array([[h[1] for h in tree.find_n(points[need[f]], k)] for f in first])
    idx = pick[near][inv.ravel()]
    out = np.empty((need.size, 3), dtype=np.float32)
    for a in range(0, need.size, 200_000):
        s = slice(a, a + 200_000)
        dist = np.linalg.norm(points[idx[s]] - points[need[s]][:, None], axis=2)
        w = 1 / (dist + span * 0.01) ** 2
        out[s] = (colors[idx[s]] * w[..., None]).sum(1) / w.sum(1, keepdims=True)
    return need, out


def op_surface_project(args):
    d, doc, o = _open_pack(_name(args, "pack"))
    size = _pow2(args, "size", 2048)
    sharp = _num(args, "sharpness", 6, 1, 32)
    angle = _num(args, "max_angle_deg", 78, 20, 89)
    edge = _int(args, "edge_px", 3, 0, 64)
    match = _num(args, "color_match", 1.0, 0, 1)
    mode = _choice(args, "mode", "replace", ("replace", "fill"))
    into = args.get("keep_material", False) is True
    rough = _num(args, "roughness", 0.6, 0, 1)
    metal = _num(args, "metallic", 0.0, 0, 1)
    pics, sources = _pictures(args, doc)
    if into:
        mats = _materials(o)
        if len(mats) != 1:
            raise OpError(f"keep_material needs one material on {o.name}, it has {len(mats)}")
        _principled(mats[0], o.name)
    before = _projection(d)
    tex_path, cov_path = os.path.join(d, "base_color.png"), os.path.join(d, COVERAGE)
    if mode == "fill":
        if before is None or not os.path.isfile(tex_path) or not os.path.isfile(cov_path):
            raise OpError("nothing is projected yet, so there is nothing to fill; use mode replace")
        if args.get("unwrap") or "uv" in args or ("size" in args and size != before["size"]):
            raise OpError("mode fill keeps the texture size and UV map of the first projection")
        size, uv, new_uv = before["size"], before["uv"], False
        if uv not in o.data.uv_layers:
            raise OpError(f"{o.name} lost its UV map {uv!r}")
    else:
        uv, new_uv = _uv_for(o, args)
    t0 = time.monotonic()
    try:
        _ops.progress("mapping texels to the surface")
        covered, local, nor = _texel_maps(o, size, uv)
        om, cams = _views_of(d, doc, o)
        pts = local @ om[:3, :3].T + om[:3, 3]
        nor = nor @ np.linalg.inv(om[:3, :3])
        nor /= np.maximum(np.linalg.norm(nor, axis=1, keepdims=True), 1e-9)
        order = sorted(pics)
        lows, highs, weights = [], [], []
        for k in order:
            _ops.progress(f"projecting view {k}")
            v, img = cams[k], pics[k]
            ok = sm.shrink(v["solid"], edge)
            x, y, w = sm.view_weight(pts, nor, v, v["depth"], ok, angle)
            s = img.shape[0] / doc["size"]
            inside = v["depth"] > 1e-6
            if s != 1:
                gx, gy = np.meshgrid(np.arange(img.shape[1]), np.arange(img.shape[0]))
                inside = inside[np.minimum((gy / s).astype(int), doc["size"] - 1), np.minimum((gx / s).astype(int), doc["size"] - 1)]
            low = sm.masked_blur(img, sm.shrink(inside, max(1, round(edge * s))), 12 * s)
            lo = sm.bilinear(low, x * s, y * s)
            lows.append(lo)
            highs.append(sm.bilinear(img, x * s, y * s) - lo)
            weights.append(w)
        gains = np.ones((len(order), 3), dtype=np.float32)
        full = [a + b for a, b in zip(lows, highs)]
        apart = sm.disagreement(full, weights)
        if match and len(order) > 1:
            gains = sm.match_colors(full, weights, match)
        matched = sm.disagreement([c * k for c, k in zip(full, gains)], weights)
        del full
        lows = [a * k for a, k in zip(lows, gains)]
        highs = [a * k for a, k in zip(highs, gains)]
        seen = np.max(weights, axis=0) > 0
        if not seen.any():
            raise OpError(f"none of the given views can see {o.name}")
        colors = sm.blend(lows, highs, weights, sharp)
        if mode == "fill":
            old = sm.to_linear(_load_pixels(tex_path)[covered][:, :3])
            had = _load_pixels(cov_path)[covered][:, 0] > 0.5
            # Match the new pictures to what is already there, then add only what was missing.
            both = had & seen
            if match and both.sum() > 64:
                k = np.exp(np.median(np.log(np.maximum(old[both], 0.01)) - np.log(np.maximum(colors[both], 0.01)), axis=0) * match)
                colors = np.clip(colors * np.clip(k, 0.25, 4), 0, 1)
            colors[had] = old[had]
            fresh = int((seen & ~had).sum())
            seen |= had
        _ops.progress("filling what no view saw")
        if not seen.all():
            need, fill = _spread(pts, colors, seen)
            colors[need] = fill
        tex = np.zeros((size, size, 3), dtype=np.float32)
        tex[covered] = colors
        tex = sm.pad_islands(tex, covered)
        cov = np.zeros((size, size), dtype=bool)
        cov[covered] = seen
        cov = sm.pad_islands(cov[..., None].astype(np.float32), covered) > 0.5
    except Exception:
        if new_uv:
            _drop_uv(o, uv)
        raise
    image = _texture(tex_path, tex, True)
    _texture(cov_path, np.repeat(cov.astype(np.float32), 3, -1), False)
    if into:
        mat = mats[0]
        nt = mat.node_tree
        bsdf = _principled(mat, o.name)[0]
        n = nt.nodes.get("Projected color") or nt.nodes.new("ShaderNodeTexImage")
        at = nt.nodes.get("Projected UV") or nt.nodes.new("ShaderNodeUVMap")
        n.name, at.name = "Projected color", "Projected UV"
        n.image, at.uv_map = image, uv
        nt.links.new(at.outputs[0], n.inputs[0])
        nt.links.new(n.outputs["Color"], bsdf.inputs["Base Color"])
    else:
        mat = bpy.data.materials.new("bgmcp surface new")
        mat.use_nodes = True
        mat.node_tree.nodes.clear()
        g = _Graph(mat.node_tree)
        n = g.node("ShaderNodeTexImage", {0: g.node("ShaderNodeUVMap", uv_map=uv, label="Projected UV").outputs[0]},
                   label="Projected color", image=image)
        b = g.node("ShaderNodeBsdfPrincipled", {"Base Color": n.outputs["Color"], "Roughness": rough, "Metallic": metal})
        g.node("ShaderNodeOutputMaterial", {"Surface": b.outputs[0]})
        _rename(mat, f"{doc['name']} projected")
        o.data.materials.clear()
        o.data.materials.append(mat)
        o.data.polygons.foreach_set("material_index", np.zeros(len(o.data.polygons), dtype=np.int32))
        o.data.update()
    o.data.uv_layers[uv].active_render = True
    best = np.argmax(np.stack(weights), 0)
    any_new = np.max(weights, axis=0) > 0
    rows = [{"view": k, "sees": round(float((w > 0).mean()), 4), "best_for": round(float(((best == i) & any_new).mean()), 4),
             "gain": [round(float(x), 3) for x in gains[i]]} for i, (k, w) in enumerate(zip(order, weights))]
    record = [*(before["sources"] if mode == "fill" else []), *sources]
    info = {"schema": SCHEMA, "uv": uv, "size": size, "mode": mode, "sources": record, "views": rows}
    with staged(os.path.join(d, "projection.json")) as part, open(part, "w", encoding="utf-8") as f:
        json.dump(info, f, indent=1)
    share = float(seen.mean())
    res = {"object": o.name, "material": mat.name, "texture": tex_path, "size": size, "uv": uv, "new_uv": new_uv,
           "painted": round(share, 4), "guessed": round(1 - share, 4), "views": rows,
           "view_difference": None if apart is None else {"before_match": round(apart, 4), "after_match": round(matched, 4)},
           "seconds": round(time.monotonic() - t0, 2)}
    if mode == "fill":
        res["newly_painted"] = round(fresh / max(len(seen), 1), 4)
    if share < 0.9:
        res["note"] = (f"{(1 - share) * 100:.0f}% of the surface was seen by no picture and got a smooth guess. Render more views "
                       "with controls current and missing, inpaint them, and project again with mode fill.")
    return res


# ---------------------------------------------------------------- surface_check

def op_surface_check(args):
    d, doc, o = _open_pack(_name(args, "pack"))
    min_psnr = _num(args, "min_psnr", 24, 5, 60)
    min_ssim = _num(args, "min_ssim", 0.8, 0, 1)
    info = _projection(d)
    if info is None:
        raise OpError("nothing is projected yet; use surface_project first")
    for m in _materials(o):
        _principled(m, o.name)
    size = min(doc["size"], 1024)
    sheets = [s for s in info["sources"] if "sheet" in s]
    a = {"sheet": os.path.join(_root(), *sheets[-1]["sheet"].split("/"))} if sheets else {
        "images": [{"view": s["view"], "path": s["path"]} for s in {s["view"]: s for s in info["sources"]}.values()]}
    for s in info["sources"]:
        p = os.path.join(_root(), *s.get("sheet", s.get("path")).split("/"))
        if not os.path.isfile(p) or _sha256(p) != s["sha256"]:
            raise OpError(f"{s.get('sheet', s.get('path'))} is gone or has changed since it was projected")
    pics, _ = _pictures(a, doc)
    sc = _scene()
    rows = []
    hidden = tempfile.mkdtemp(dir=d, prefix=STAGE)
    tmp = os.path.join(hidden, "check.png")
    try:
        with _Stage(o, doc["lens_mm"]) as st:
            for v in doc["views"]:
                k = v["view"]
                if k not in pics:
                    continue
                _ops.progress(f"checking view {k}")
                st.look(o.matrix_world @ mathutils.Matrix(v["camera_in_object"]))
                _render_flat(sc, tmp, size, size, 1, _emit_material("facing"))
                facing = _load_pixels(tmp)[..., 0]
                ch = _Channel(_materials(o), "base_color", o.name)
                try:
                    _render_flat(sc, tmp, size, size, 16)
                finally:
                    ch.restore()
                got = sm.to_srgb(_load_pixels(tmp)[..., :3])
                pic = pics[k]
                gx, gy = np.meshgrid(np.arange(size), np.arange(size))
                s = pic.shape[0] / size
                if s > 1:
                    pic = sm.blur(pic, s / 2) if s >= 2 else pic
                want = sm.to_srgb(sm.bilinear(pic, (gx.ravel() + 0.5) * s, (gy.ravel() + 0.5) * s)).reshape(size, size, 3)
                # Judge where this view looks at the surface well: that is where its picture should win.
                area = sm.shrink(facing > math.cos(math.radians(40)), 3)
                if area.sum() < 64:
                    rows.append({"view": k, "psnr": None, "ssim": None, "verdict": "skipped, seen at a grazing angle only"})
                    continue
                mse = float(((got - want)[area] ** 2).mean())
                psnr = 99.0 if mse < 1e-10 else -10 * math.log10(mse)
                blank = np.where(area[..., None], got, 0.5), np.where(area[..., None], want, 0.5)
                ssim = _ssim(blank[0] @ sm.LUMA, blank[1] @ sm.LUMA)
                ssim = min(1.0, 1 - (1 - ssim) / max(float(area.mean()), 1e-6))  # the blanked area scores 1; take it out
                good = psnr >= min_psnr and ssim >= min_ssim
                rows.append({"view": k, "psnr": round(psnr, 2), "ssim": round(ssim, 4),
                             "verdict": "pass" if good else "fail"})
    finally:
        shutil.rmtree(hidden, ignore_errors=True)
    cov = _load_pixels(os.path.join(d, COVERAGE))[..., 0] > 0.5
    judged = [r for r in rows if r["psnr"] is not None]
    worst = min(judged, key=lambda r: r["psnr"]) if judged else None
    passed = bool(judged) and all(r["verdict"] == "pass" for r in judged)
    res = {"pack": doc["name"], "object": o.name, "views": rows, "pass": passed, "limits": {"min_psnr": min_psnr, "min_ssim": min_ssim},
           "texture_painted": round(float(cov.mean()), 4)}
    if not passed and worst:
        res["note"] = (f"view {worst['view']} lost the most. If the pictures disagree with each other, generate them as one sheet, "
                       "or raise sharpness so each place takes one picture.")
    with staged(os.path.join(d, "check.json")) as part, open(part, "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    return res


OPS = {
    "surface_material": op_surface_material,
    "surface_bake": op_surface_bake,
    "surface_tile": op_surface_tile,
    "surface_views": op_surface_views,
    "surface_project": op_surface_project,
    "surface_check": op_surface_check,
}
