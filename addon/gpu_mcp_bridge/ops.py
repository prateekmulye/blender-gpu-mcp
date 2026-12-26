"""Fixed, validated Blender operations for the GPU MCP bridge.

Every operation here is a named function with bounded arguments. There is no
eval, exec or arbitrary Python, and every file path must sit inside the
workspace root the bridge was started with. The Rust server validates the
same arguments first; these checks are the second line.
"""

from itertools import islice
import colorsys
import functools
import json
import math
import os
import re
import sys
import tempfile
import time

import bpy
import mathutils
import numpy as np
from mathutils.bvhtree import BVHTree

from . import gltf_measure, outputs
from .outputs import save_image, staged
from .playback import Playback
from .render_scope import Scope

WORKSPACE = None  # set by bridge.configure()
PROGRESS = None  # set by the bridge while a request runs: sends a progress line
ASKER_GONE = None  # set by the bridge while a request runs: true once whoever asked has disconnected


def progress(message):
    """Tell the server a long operation moved on. Never fails the operation."""
    if PROGRESS is not None:
        try:
            PROGRESS(str(message)[:200])
        except (OSError, ValueError):
            pass


def finish(steps):
    """Do every render that an operation asks for right here, and return what the operation returns."""
    try:
        ask, _ = next(steps)
        while True:
            try:
                bpy.ops.render.render(**ask)
            except RuntimeError as e:
                ask, _ = steps.throw(e)
            else:
                ask, _ = next(steps)
    except StopIteration as e:
        return e.value


def by_steps(work):
    """For an operation that yields what it wants rendered: (arguments for Blender's render, {"at", "of", "made": a call for the path of the finished picture} in a sequence).

    Called as usual it renders at once and returns its result. In a window the bridge takes `steps` instead and lets
    Blender render beside its own work, so that the picture is seen while it is made: see darkroom.py."""
    @functools.wraps(work)
    def whole(*args, **kwargs):
        return finish(work(*args, **kwargs))
    whole.steps = work
    return whole


PRIMITIVES = ("cube", "uv_sphere", "ico_sphere", "cylinder", "cone", "torus", "plane", "monkey")
MODIFIERS = ("bevel", "subdivision", "solidify", "array", "mirror", "decimate", "weld", "triangulate")
LIGHTS = ("sun", "point", "area", "spot")
IMPORT_EXT = (".glb", ".gltf", ".obj", ".fbx", ".stl", ".ply", ".spz")
DIRECTIONS = {
    1: ["s"],
    4: ["s", "w", "n", "e"],
    8: ["s", "sw", "w", "nw", "n", "ne", "e", "se"],
}
MAX_RES = 4096
BOUNDED_TYPES = ("GREASEPENCIL", "CURVE", "CURVES", "SURFACE", "FONT")
MAX_SPRITE = 1024


class OpError(Exception):
    """A user-facing error: bad arguments or a missing object."""


class Stopped(OpError):
    """A render that was ended before it was done. An operation that leaves something of it on the disk says so in `kept`."""
    kept = "Nothing was written, and earlier files are unchanged"

    def __init__(self, why, ask=False, gone=False):
        super().__init__(why)
        self.why, self.ask, self.gone = why, ask, gone  # gone: the scene it was about is no longer open

    def __str__(self):
        return f"{self.why}. {self.kept}" + (". Ask the artist before you render again" if self.ask else "")


# ---------------------------------------------------------------- helpers

def _num(args, key, default, lo, hi):
    v = args.get(key, default)
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise OpError(f"{key} must be a number")
    v = float(v)
    if not math.isfinite(v) or v < lo or v > hi:
        raise OpError(f"{key} must be between {lo} and {hi}")
    return v


def _int(args, key, default, lo, hi):
    v = args.get(key, default)
    if isinstance(v, bool) or not isinstance(v, int):
        raise OpError(f"{key} must be a whole number")
    if v < lo or v > hi:
        raise OpError(f"{key} must be between {lo} and {hi}")
    return v


def _vec(args, key, default, lo=-1e4, hi=1e4, n=3):
    v = args.get(key, default)
    if not isinstance(v, (list, tuple)) or len(v) != n:
        raise OpError(f"{key} must be a list of {n} numbers")
    out = []
    for x in v:
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or x < lo or x > hi:
            raise OpError(f"{key} values must be numbers between {lo} and {hi}")
        out.append(float(x))
    return out


def _choice(args, key, default, options):
    v = args.get(key, default)
    if v not in options:
        raise OpError(f"{key} must be one of: {', '.join(options)}")
    return v


def _name(args, key="name", required=True):
    v = args.get(key)
    if v is None and not required:
        return None
    if not isinstance(v, str) or not (1 <= len(v) <= 63):
        raise OpError(f"{key} must be 1 to 63 characters")
    if any(c in v for c in "/\\\x00") or v.startswith("."):
        raise OpError(f"{key} has characters that are not allowed")
    return v


def _guard_output_path(real, root):
    if os.path.commonpath([real, root]) != root:
        raise OpError("output path is outside the workspace")
    if os.path.relpath(real, root).split(os.sep)[0].rstrip(" .").lower() == "studio":
        raise OpError("studio paths are reserved for publish tools")


def _path(args, key, exts, must_exist=False):
    """Absolute path from the Rust server, re-checked against the workspace."""
    p = args.get(key)
    if not isinstance(p, str) or not p:
        raise OpError(f"{key} is required")
    real = os.path.realpath(p)
    root = os.path.realpath(WORKSPACE)
    if os.path.commonpath([real, root]) != root:
        raise OpError(f"{key} is outside the workspace")
    if exts and not real.lower().endswith(exts):
        raise OpError(f"{key} must end with one of: {', '.join(exts)}")
    if must_exist and not os.path.isfile(real):
        raise OpError(f"{key} does not exist")
    if not must_exist:
        _guard_output_path(real, root)
        os.makedirs(os.path.dirname(real), exist_ok=True)
    return real


def _obj(name):
    o = bpy.data.objects.get(name)
    if o is None:
        have = [x.name for x in islice(_scene().objects, 12)]
        more = len(_scene().objects) - len(have)
        raise OpError(f"no object named {name!r}. The scene has: {', '.join(have) or 'nothing'}{f' and {more} more' if more else ''}")
    return o


def _scene():
    return bpy.context.scene


def _engine_ids():
    items = bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items
    ids = [i.identifier for i in items]
    ids += [e.bl_idname for e in bpy.types.RenderEngine.__subclasses__() if getattr(e, "bl_idname", None)]
    return sorted(set(ids))


def _eevee_id():
    ids = _engine_ids()
    for cand in ("BLENDER_EEVEE", "BLENDER_EEVEE_NEXT"):
        if cand in ids:
            return cand
    return None


def mesh_health(me):
    """Topology of a mesh as engines will see it: after triangulation, not only Blender's polygons.

    An n-gon can look manifold to Blender and still triangulate into zero-area slivers
    (for example around two coincident vertices left by a boolean), which breaks
    watertightness in the exported file. Returns the counts and plain-language warnings.
    """
    import bmesh
    bm = bmesh.new()
    bm.from_mesh(me)
    try:
        non_manifold = sum(1 for e in bm.edges if not e.is_manifold)
        vol = bm.calc_volume(signed=True) if non_manifold == 0 and bm.faces else None
    finally:
        bm.free()
    me.calc_loop_triangles()
    co = np.zeros(len(me.vertices) * 3, "f")
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    diag2 = float(((co.max(axis=0) - co.min(axis=0)) ** 2).sum()) if len(co) else 0.0
    area = np.zeros(len(me.loop_triangles), "f")
    me.loop_triangles.foreach_get("area", area)
    # Small for the whole mesh is not enough: a tiny part beside a huge one has honest small
    # triangles. A bad one is also a sliver for its own size, or too small for float positions.
    tri = np.zeros(len(me.loop_triangles) * 3, "i")
    me.loop_triangles.foreach_get("vertices", tri)
    corner = co[tri.reshape(-1, 3)].astype("d")
    edge2 = ((corner - np.roll(corner, 1, axis=1)) ** 2).sum(axis=2).max(axis=1)
    float_step = 2.4e-7 * float(np.abs(co).max()) if len(co) else 0.0
    sliver = (area <= 1e-3 * edge2) | (edge2 <= float_step ** 2)
    degenerate = int(((area <= 1e-12 * (diag2 or 1.0)) & sliver).sum())
    outward = None if vol is None else vol > 0
    warnings = []
    if non_manifold:
        warnings.append(f"not watertight: {non_manifold} non-manifold or open edges")
    if degenerate:
        warnings.append(f"{degenerate} zero-area triangles after triangulation: exported files will not be "
                        "watertight (clean them with boolean clean, or mesh_edit merge then dissolve)")
    if outward is False:
        warnings.append("normals point inward: flip with mesh_edit normals (how outside)")
    return {"watertight": non_manifold == 0 and degenerate == 0, "non_manifold_edges": non_manifold,
            "degenerate_triangles": degenerate, "normals_outward": outward, "warnings": warnings}


def _world(o):
    """Where an object really is. Blender leaves hidden things out when it works places out, so for them
    matrix_world is old after a move and empty after a file is opened."""
    o = o.original
    if not o.hide_viewport and o.visible_get() or o.constraints or o.parent and o.parent_type != "OBJECT":
        return o.matrix_world
    return _world(o.parent) @ o.matrix_parent_inverse @ o.matrix_basis if o.parent else o.matrix_basis.copy()


def _mesh_stats(objs, mesh_types=("MESH",), *, bounds_only=False):
    deps = bpy.context.evaluated_depsgraph_get()
    verts = 0
    lo = [math.inf] * 3
    hi = [-math.inf] * 3
    for o in objs:
        if o.type not in mesh_types and o.type not in BOUNDED_TYPES:
            continue  # lights, cameras and empties have no drawable size
        ev, place = o.evaluated_get(deps), _world(o)
        if bounds_only or o.type not in mesh_types:
            # Framing needs only the evaluated box, not every triangle in every pose.
            for c in ev.bound_box:
                w = place @ mathutils.Vector(c)
                for i in range(3):
                    lo[i] = min(lo[i], w[i])
                    hi[i] = max(hi[i], w[i])
            continue
        m = ev.to_mesh()
        try:
            verts += len(m.vertices)
            for v in m.vertices:
                w = place @ v.co
                for i in range(3):
                    lo[i] = min(lo[i], w[i])
                    hi[i] = max(hi[i], w[i])
        finally:
            ev.to_mesh_clear()
    if not all(math.isfinite(x) for x in lo + hi):
        lo = hi = [0.0, 0.0, 0.0]
    return {"vertices": verts, "bounds_min": lo, "bounds_max": hi}


def _read_export(out):
    """Read the staged glTF document and measure its images, including packed maps."""
    import imbuf
    import json
    from pathlib import Path
    import struct

    model = Path(out)
    with model.open("rb") as f:
        if model.suffix.lower() == ".gltf":
            doc = json.load(f)
            # Only resolve URIs matching a regular sibling, even for escaped names.
            files = {p.as_uri().rsplit("/", 1)[1]: p for p in model.parent.iterdir()
                     if not p.is_symlink() and p.is_file()}
            images = doc.get("images", [])
            for item in doc.get("buffers", []) + images:
                if item.get("uri") not in files:
                    raise OpError("missing or unsafe glTF resource")
            return doc, [list(imbuf.load(str(files[item["uri"]])).size) for item in images]

        # Blender emits one JSON chunk and a BIN chunk containing the embedded image views.
        length, = struct.unpack("<12xI4x", f.read(20))
        doc = json.loads(f.read(length))
        start = f.tell() + 8
        sizes = []
        for image in doc.get("images", []):
            view = doc["bufferViews"][image["bufferView"]]
            f.seek(start + view.get("byteOffset", 0))
            blob = f.read(view["byteLength"])
            if hasattr(imbuf, "load_from_buffer"):
                sizes.append(list(imbuf.load_from_buffer(blob).size))
            else:  # Older Blender versions can only open images by path.
                import tempfile
                with tempfile.TemporaryDirectory(dir=model.parent) as folder:
                    path = Path(folder) / "image"
                    path.write_bytes(blob)
                    sizes.append(list(imbuf.load(str(path)).size))
        return doc, sizes


def _mesh_objects(names=None):
    if names:
        return [_obj(n) for n in names]
    return [o for o in _scene().objects if o.type in ("MESH", "GREASEPENCIL")]


# ---------------------------------------------------------------- GPU

def _cycles_preferences(required=True):
    addon = bpy.context.preferences.addons.get("cycles")
    prefs = addon.preferences if addon is not None else None
    if prefs is None and required:
        # Even CPU rendering requires Cycles preferences in Blender's native renderer.
        raise OpError("Cycles add-on preferences unavailable")
    return prefs


def setup_device(prefer="auto"):
    """Pick the fastest Cycles device: Metal on Apple Silicon, then OptiX, CUDA, HIP, oneAPI."""
    prefs = _cycles_preferences()
    scene = _scene()
    if prefer == "cpu":
        scene.cycles.device = "CPU"
        return {"device": "CPU", "backend": "CPU", "gpus": []}
    order = ["METAL"] if sys.platform == "darwin" else ["OPTIX", "CUDA", "HIP", "ONEAPI"]
    for backend in order:
        try:
            prefs.compute_device_type = backend
        except TypeError:
            continue  # backend not compiled into this Blender
        try:
            prefs.get_devices()
        except Exception:  # noqa: BLE001 - driver problems must not crash the bridge
            continue
        gpus = [d for d in prefs.devices if d.type == backend]
        if not gpus:
            continue
        for d in prefs.devices:
            d.use = d.type == backend
        scene.cycles.device = "GPU"
        return {"device": "GPU", "backend": backend, "gpus": [d.name for d in gpus]}
    if prefer == "gpu":
        raise OpError("no supported GPU found (Metal, OptiX, CUDA, HIP or oneAPI)")
    scene.cycles.device = "CPU"
    return {"device": "CPU", "backend": "CPU", "gpus": [], "note": "no GPU backend available, using CPU"}


def _splat_importers():
    # The PLY operator also exists on builds that can only import meshes.
    kind = bpy.types.PointCloud.bl_rna.properties.get("type")
    if kind is None or "GAUSSIAN_SPLAT" not in kind.enum_items:
        return {}
    available = dir(bpy.ops.wm)
    return {ext: op for ext, op in ((".ply", "ply_import"), (".spz", "spz_import")) if op in available}


def _features():
    return {
        "gaussian_splat_import": [f"wm.{op}" for op in _splat_importers().values()],
        "eevee_engine": _eevee_id(),
        "engines": _engine_ids(),
    }


# ---------------------------------------------------------------- ops

def op_status(args):
    v = bpy.app.version
    return {
        "blender": bpy.app.version_string,
        "version": list(v),
        "background": bpy.app.background,
        "platform": sys.platform,
        "workspace": WORKSPACE,
        "features": _features(),
        "objects": len(bpy.data.objects),
    }


def op_gpu_info(args):
    info = setup_device(_choice(args, "prefer", "auto", ("auto", "gpu", "cpu")))
    return info


def op_reset_scene(args):
    if bpy.app.background:
        bpy.ops.wm.read_factory_settings(use_empty=True)
    else:  # an open window: its layout, add-ons and preferences are the person's, and this bridge may be one of the add-ons
        bpy.ops.wm.read_homefile(use_empty=True, load_ui=False)  # use_factory_startup would replace the layout after all
    scene = _scene()
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 1.0
    world = bpy.data.worlds.new("World")
    scene.world = world
    return {"ok": True}


def _picture_nodes(mat):
    """Every picture node of a material, also inside its groups."""
    trees, seen = [mat.node_tree] if mat.node_tree else [], set()
    while trees:
        tree = trees.pop()
        if tree.name in seen:
            continue
        seen.add(tree.name)
        for n in tree.nodes:
            if n.type == "TEX_IMAGE" and n.image:
                yield n
            elif n.type == "GROUP" and n.node_tree:
                trees.append(n.node_tree)


def _pictures(mat):
    """The pictures a material uses: {name in Blender: file, or where it is kept}."""
    out = {}
    for n in _picture_nodes(mat):
        img = n.image
        path = bpy.path.abspath(img.filepath) if img.filepath else ""
        inside = os.path.relpath(path, WORKSPACE) if path and WORKSPACE else ""
        out[img.name] = inside if inside and not inside.startswith("..") else os.path.basename(path) or "painted or packed in the blend file"
    return out


def _color_word(rgb):
    """What a person would call a linear color as the screen shows it."""
    r, g, b = mathutils.Color([min(max(c, 0), 1) for c in rgb[:3]]).from_scene_linear_to_srgb()
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    h *= 360
    if v < 0.15:
        return "black"
    if s < 0.12:
        return "white" if v > 0.92 else "light grey" if v > 0.65 else "grey" if v > 0.35 else "dark grey"
    if 10 <= h < 45 and v < 0.75:
        return "brown" if v > 0.35 else "dark brown"
    if s < 0.45 and v > 0.7 and (h < 15 or h >= 330):
        return "pink"
    if 10 <= h < 60 and s < 0.4:
        return "beige"
    word = next(w for top, w in ((15, "red"), (42, "orange"), (68, "yellow"), (165, "green"), (195, "turquoise"), (255, "blue"), (290, "purple"), (345, "pink"), (361, "red")) if h < top)
    return ("light " if s < 0.5 and v > 0.8 else "dark " if v < 0.5 else "") + word


def _mat_color(mat):
    """The color of a material in a word, or None when a picture or other nodes decide it."""
    if not mat.node_tree:
        return _color_word(mat.diffuse_color)
    for kind, name in (("BSDF_PRINCIPLED", "Base Color"), ("BSDF_DIFFUSE", "Color"), ("EMISSION", "Color"), ("BSDF_GLASS", "Color")):
        node = next((n for n in mat.node_tree.nodes if n.type == kind), None)
        if node:
            glow, power = node.inputs.get("Emission Color"), node.inputs.get("Emission Strength")
            base = _plain_color(node.inputs[name])
            if glow and power and not power.is_linked:
                light = _plain_color(glow)
                most = max(light[:3]) * power.default_value if light else 0
                if most > 0.05 and (base is None or most > max(base[:3])):  # what glows hides what is under it
                    return "glowing " + _color_word([c / max(light[:3]) for c in light[:3]])
            return base and _color_word(base)
    return None


def _plain_color(socket):
    """The one color of an input, or None when a picture or other nodes make it."""
    if not socket.is_linked:
        return tuple(socket.default_value)
    n = socket.links[0].from_node
    return tuple(n.outputs[0].default_value) if n.type == "RGB" else None


def _motion(o):
    """Where the keys of an object are, in short: {"frames": [first, last], "keys": how many frames have one, "of": [...]}, or None."""
    from .ops_anim import _fcurves
    data = o.data
    frames, of = set(), []
    strips = False
    for idb in (o, data, getattr(data, "shape_keys", None)):
        ad = getattr(idb, "animation_data", None)
        if not ad:
            continue
        for f in _fcurves(idb):
            co = np.empty(len(f.keyframe_points) * 2, "f")
            f.keyframe_points.foreach_get("co", co)
            frames.update(np.round(co[::2], 3).tolist())
            if f.data_path not in of:
                of.append(f.data_path)
        strips = strips or any(t.strips for t in ad.nla_tracks)
    if not frames and not strips:
        return None
    out = {"frames": [min(frames), max(frames)], "keys": len(frames), "of": of[:6]} if frames else {}
    if strips:
        out["strips"] = True
    return out


def _world(o):
    """Where an object is in the world. Blender does not refresh hidden objects, and after opening a file it
    has not placed them at all, so theirs is worked out from their own numbers and their parents'."""
    chain = [o]
    while chain[-1].parent:
        chain.append(chain[-1].parent)
    if all(x.visible_get() for x in chain) or any(x.constraints or x.rigid_body or x.parent and x.parent_type != "OBJECT" for x in chain):
        return o.matrix_world.copy()
    m = chain[-1].matrix_basis.copy()
    for x in reversed(chain[:-1]):
        m = m @ x.matrix_parent_inverse @ x.matrix_basis
    return m


def _ends(o):
    """The world height of its lowest and highest point, or None where its box can't tell exactly."""
    if o.type not in SOLID or not any(o.dimensions):
        return None
    up = _world(o)[2]
    if sum(abs(v) > 1e-6 for v in up[:3]) > 1:  # leaning: the corners of its box reach further than it does
        return None
    z = [up[0] * c[0] + up[1] * c[1] + up[2] * c[2] + up[3] for c in o.bound_box]
    return round(min(z), 4), round(max(z), 4)


def _like(pattern, name):
    """Whether the whole name fits a pattern with * and ?. Not a regular expression: ten stars could keep one busy for hours."""
    p = n = 0
    star = back = None
    while n < len(name):
        if p < len(pattern) and pattern[p] == "*":
            star, back, p = p, n, p + 1
        elif p < len(pattern) and pattern[p] in ("?", name[n]):
            p, n = p + 1, n + 1
        elif star is None:
            return False
        else:  # the last star takes one letter more
            back += 1
            p, n = star + 1, back
    return not pattern[p:].strip("*")


def op_list_objects(args):
    offset = _int(args, "offset", 0, 0, 2_147_483_647)
    limit = _int(args, "limit", 100, 1, 500)
    objects = _scene().objects
    wanted = _name(args, "name", None)
    if wanted:
        # Part of a name. With * or ? the whole name, unless a name really holds them.
        fits = [o for o in objects if wanted.lower() in o.name.lower()]
        if not fits and re.search(r"[*?]", wanted):
            fits = [o for o in objects if _like(wanted.lower(), o.name.lower())]
        objects = fits
    out, pictures, colors, moving = [], {}, {}, False
    for o in islice(objects, offset, offset + limit):
        out.append({
            "name": o.name,
            "type": o.type,
            "location": list(o.location),
            "rotation_deg": [math.degrees(a) for a in _turn(o)],
            "scale": list(o.scale),
            "materials": [s.material.name for s in getattr(o, "material_slots", []) if s.material],
            "modifiers": [m.type for m in getattr(o, "modifiers", [])],
        })
        if o.type == "LIGHT":
            out[-1]["light"] = _light_values(o.data)
        elif o.type == "CAMERA":
            out[-1]["camera"] = {"lens_mm": o.data.lens, "in_use": o == _scene().camera}
        for s in getattr(o, "material_slots", []):
            if s.material and s.material.name not in colors:
                colors[s.material.name] = _mat_color(s.material)
        seen = list(dict.fromkeys(c for s in getattr(o, "material_slots", []) if s.material and (c := colors[s.material.name])))
        if seen:
            out[-1]["color"] = ", ".join(seen[:4])
        ends = _ends(o)
        if ends:
            out[-1]["bottom"], out[-1]["top"] = ends
        hidden = [where for where, off in (("render", o.hide_render), ("viewport", o.hide_viewport or o.hide_get())) if off]
        if hidden:
            out[-1]["hidden_in"] = hidden
        locked = _locked(o)
        if locked:
            out[-1]["locked"] = locked
        motion = _motion(o)
        if motion:
            out[-1]["animated"], moving = motion, True
        shown = {n: f for s in getattr(o, "material_slots", []) if s.material for n, f in pictures.setdefault(s.material.name, _pictures(s.material)).items()}
        if shown:
            out[-1]["pictures"] = shown
        if o.parent:  # then location and scale are the parent's measure, not the world's
            out[-1].update(parent=o.parent.name, world_location=list(_world(o).translation))
            if o.type in SOLID:
                m = _world(o)
                box = np.array([m @ mathutils.Vector(c) for c in o.bound_box])
                out[-1]["world_size"] = [float(v) for v in np.ptp(box, axis=0)]
    page = {"objects": out}
    if moving:
        page["animated_note"] = "anim_info with object lists every key. To make motion that exists slower, later or shorter, use edit_keys, after toolsets {\"enable\":[\"edit_keys\"]}"
    mixed = _look_alikes(objects) if offset == 0 else []
    if mixed:
        page["look_alikes"] = mixed
        page["look_alikes_note"] = "each line is objects that the same words could mean. If the request fits more than one, does not say which and does not mean all, ask before you change any"
    right = _picture_right()
    if right:
        page["picture_note"] = (f"the camera does not look along +Y: right in its picture is world {right}, left is the opposite. "
                                "For left, right, nearer or farther as someone sees it, use transform with move_by and in_view true")
    if offset + len(out) < len(objects):
        page["next_offset"] = offset + len(out)
    if not out:  # an empty list alone reads as an empty scene
        every = _scene().objects
        page["nothing_note"] = ("the scene has no objects" if not every else
                                f'no name fits "{wanted}", but the scene has {len(every)} objects, such as {_some([o.name for o in islice(every, 6)], ", ")}. Leave name out to list them' if wanted and not objects else
                                f"offset {offset} is past the end: there are {len(objects)}")
    return page


def _words(name):
    return tuple(w for w in re.split(r"[\W\d_]+", name.lower()) if w)


def _look_alikes(objects):
    """Groups of objects of one type that the same words could mean, the ones with fewest members first."""
    groups = {}
    for o in objects:
        words = _words(o.name)
        if words:
            groups.setdefault((o.type, words), []).append(o.name)
            for i in range(len(words) if len(words) > 1 else 0):
                groups.setdefault((o.type, words[:i] + (None,) + words[i + 1:]), []).append(o.name)
    # Names that share all but one word are often the parts of one thing when there are many of them.
    found = [names for (_, words), names in groups.items() if len(names) > 1 and (None not in words or len(names) <= 4)]
    out, told = [], []
    for names in sorted(found, key=lambda n: (-len(n), n)):
        if not any(set(names) <= t for t in told):
            told.append(set(names))
            out.append(names)
    return [", ".join(n[:4]) + (f" and {len(n) - 4} more" if len(n) > 4 else "") for n in sorted(out, key=lambda n: (len(n), n))[:6]]


def _picture_right():
    """The world direction that is right in the camera's picture, in words. None without a camera, or when it is close to +X, as most expect."""
    cam = _scene().camera
    if cam is None:
        return None
    way = _world(cam).to_3x3().normalized().col[0]
    if way.x > 0.87:  # within 30 degrees
        return None
    for i, axis in enumerate("XYZ"):
        if abs(way[i]) > 0.96:
            return ("+" if way[i] > 0 else "-") + axis
    return str([round(v, 2) for v in way])


_BUILDING = r"(?i)(house|temple|cottage|barn|shop|stall|pagoda|workshop|building)"


def op_add_primitive(args):
    kind = _choice(args, "kind", "cube", (*PRIMITIVES, "copy"))
    name = _name(args)
    if kind == "copy":
        return _copy_of(args, name)
    if "of" in args:
        raise OpError(f"of names what to copy, so it goes with kind copy. For a new {kind}, leave of out")
    taken = name in bpy.data.objects
    size = _num(args, "size", 1.0, 0.001, 1000)
    loc = _vec(args, "location", [0, 0, 0])
    seg = _int(args, "segments", 32, 3, 256)
    m = bpy.ops.mesh
    if kind == "cube":
        m.primitive_cube_add(size=size, location=loc)
    elif kind == "uv_sphere":
        m.primitive_uv_sphere_add(radius=size / 2, segments=seg, ring_count=max(3, seg // 2), location=loc)
    elif kind == "ico_sphere":
        m.primitive_ico_sphere_add(radius=size / 2, subdivisions=min(6, max(1, seg // 16)), location=loc)
    elif kind == "cylinder":
        m.primitive_cylinder_add(radius=size / 2, depth=size, vertices=seg, location=loc)
    elif kind == "cone":
        m.primitive_cone_add(radius1=size / 2, depth=size, vertices=seg, location=loc)
    elif kind == "torus":
        m.primitive_torus_add(major_radius=size / 2, minor_radius=size / 8, major_segments=seg,
                              minor_segments=max(3, seg // 2), location=loc)
    elif kind == "plane":
        m.primitive_plane_add(size=size, location=loc)
    elif kind == "monkey":
        m.primitive_monkey_add(size=size, location=loc)
    o = bpy.context.active_object
    o.name = name
    o.data.name = name
    _apply_transform_args(o, args)
    try:
        out = _placed(o, args, new=True)
        if taken:
            out["note"] = (f"{name} already existed, so this is a second object called {o.name}, made new and not copied. Use transform to change {name}, "
                           "kind copy for a true copy of it, or delete_object to take this one out")
        elif COPY_WORDS & set(_words(name)):
            meant = [x.name for x in _scene().objects if x != o and _words(x.name) and set(_words(x.name)) == set(_words(name)) - COPY_WORDS]
            if meant:
                out["note"] = f"this is a new {kind}, not a copy of {meant[0]}. For a true copy: delete_object {o.name}, then add_primitive with kind copy and of {meant[0]}"
        if re.search(_BUILDING, name):
            out["tip"] = "a building made of boxes is hard to change. building_make makes a whole house, temple, stall or shop from one line, and town_make a market or village. find_tools shows both"
        return out
    except OpError:
        bpy.data.objects.remove(o, do_unlink=True)
        raise


COPY_WORDS = {"copy", "copied", "duplicate", "clone", "second", "another", "new"}


def _copy_of(args, name):
    """A true copy of any object, as Blender's own Duplicate makes it: its own mesh, the same materials, with everything parented to it."""
    if "of" not in args:
        raise OpError("kind copy needs of: the name of the object to copy")
    if "size" in args or "segments" in args:
        raise OpError("size and segments shape a new primitive. Give a copy its size with scale")
    source = _obj(_name(args, "of"))
    layer = bpy.context.view_layer
    family = [source] + [c for c in source.children_recursive if c.name in layer.objects]
    taken = name in bpy.data.objects
    if source.name not in layer.objects:
        raise OpError(f"{source.name} is in a collection that is switched off, so it cannot be copied. Nothing was changed")
    picked, active = [x for x in layer.objects if x.select_get()], layer.objects.active
    before, hidden = set(bpy.data.objects), [(x, x.hide_viewport, x.hide_get(), x.hide_select) for x in family]
    made = []
    try:
        for x in family:  # Blender copies only what can be selected
            x.hide_viewport = x.hide_select = False
            x.hide_set(False)
        _select_only(family)
        if all(x.select_get() for x in family):
            bpy.ops.object.duplicate(linked=False)
            made = [x for x in bpy.data.objects if x not in before]
    finally:
        for x, off, eye, fixed in hidden:
            x.hide_set(eye)
            x.hide_viewport, x.hide_select = off, fixed
    try:
        tops = [x for x in made if x.parent not in made]
        if len(made) != len(family) or len(tops) != 1:
            raise OpError(f"{source.name} is in a hidden collection, so Blender cannot copy it. Show the collection first. Nothing was changed")
        o = tops[0]
        o.name = name
        if o.data and o.data.users == 1:
            o.data.name = name
        was = o.location.copy()
        _apply_transform_args(o, args)
        out = _placed(o, args)
        _move_keys(o, o.location - was)
    except OpError:
        for x in made:
            bpy.data.objects.remove(x, do_unlink=True)
        raise
    finally:
        _select_only([x for x in picked if x.name in layer.objects])
        layer.objects.active = active
    out["copy_of"] = source.name
    if len(made) > 1:
        out["with_parts"] = len(made) - 1
    if source.hide_render or source.hide_viewport:
        o.hide_render = o.hide_viewport = False
        out["shown"] = f"{source.name} is hidden and the copy is not"
    hits = {} if (o.location - was).length < 1e-6 else _runs_into(o)
    if hits:
        out["runs_into"] = _said_into(hits) + ". At the end of a row, measure from the last one, not from the one that was copied"
    if (o.location - was).length < 1e-6:
        out["note"] = f"it is in the same place as {source.name}. Move it with transform, for example move_by with in_view"
    elif taken:
        out["note"] = f"{name} was taken, so the copy is called {o.name}"
    return out


def _move_keys(o, by):
    """An animated place comes back at the next frame, so its keys move along."""
    from .ops_anim import _fcurves
    action = o.animation_data and o.animation_data.action
    if not by.length or not action or action.users > 1:
        return
    for f in _fcurves(o):
        if f.data_path == "location":
            for k in f.keyframe_points:
                k.co.y += by[f.array_index]
                k.handle_left.y += by[f.array_index]
                k.handle_right.y += by[f.array_index]
            f.update()


# Which of its numbers Blender turns an object by. The others are ignored, and imported models use quaternions.
TURNS_BY = {"QUATERNION": "rotation_quaternion", "AXIS_ANGLE": "rotation_axis_angle"}


def _turn(o):
    """How it is turned, as the angles a person reads, whatever it turns by."""
    if o.rotation_mode == "QUATERNION":
        return o.rotation_quaternion.to_euler("XYZ")
    if o.rotation_mode == "AXIS_ANGLE":
        angle, *axis = o.rotation_axis_angle
        return mathutils.Matrix.Rotation(angle, 3, axis if any(axis) else (0, 1, 0)).to_euler("XYZ")
    return o.rotation_euler


def _set_turn(o, angles):
    """Turn it to these angles, in the numbers it turns by."""
    o.rotation_euler = angles
    if o.rotation_mode in TURNS_BY:
        q = mathutils.Euler(angles, "XYZ").to_quaternion()
        o.rotation_quaternion = q
        o.rotation_axis_angle = (q.angle, *q.axis)


def _apply_transform_args(o, args):
    if "location" in args:
        o.location = _vec(args, "location", None)
    if "rotation_deg" in args:
        _set_turn(o, [math.radians(a) for a in _vec(args, "rotation_deg", None, -3600, 3600)])
    if "scale" in args:
        o.scale = _vec(args, "scale", None, 0.0001, 1000)


LOCKS = (("location", "lock_location"), ("rotation_euler", "lock_rotation"), ("scale", "lock_scale"))


def _locked(o):
    """What the artist has locked against moving, in words: ["location x", "scale"]."""
    out = []
    for path, lock in LOCKS:
        on = [axis for axis, v in zip("xyz", getattr(o, lock)) if v]
        word = path.split("_")[0]
        out += [word] if len(on) == 3 else [f"{word} {axis}" for axis in on]
    return out


def _pose_of(o):
    own = TURNS_BY.get(o.rotation_mode, "rotation_euler")
    return {"location": tuple(o.location), "rotation_euler": tuple(_turn(o)), "scale": tuple(o.scale), "turn": (o.rotation_mode, own, tuple(getattr(o, own)))}


def _put_pose(o, was):
    mode, own, turn = was["turn"]
    o.location, o.scale, o.rotation_mode = was["location"], was["scale"], mode
    setattr(o, own, turn)


def _said(pose):
    """A pose in the words of the arguments."""
    return {"location": list(pose["location"]), "rotation_deg": [math.degrees(a) for a in pose["rotation_euler"]], "scale": list(pose["scale"])}


def _stood_on(o, args):
    """(what, height) that carries it before a change: the ground, or in a small scene the object under it."""
    if "on" in args or not any(k in args for k in ("location", "rotation_deg", "scale", "resize_by", "bottom")):
        return None  # move_by says itself how far up it goes
    ends = None if o.parent or o.constraints else _ends(o)
    if ends is None:
        return None
    if abs(ends[0]) <= 0.01:
        return "the ground", 0.0
    x = _under(o, ends[0])
    return x and (x.name, _ends(x)[1])


MANY = 300  # looking at every object for each of a thousand moves would cost seconds


def _sides(x):
    m = _world(x)
    c = [m @ mathutils.Vector(p) for p in x.bound_box]
    return [(min(v[i] for v in c), max(v[i] for v in c)) for i in range(3)]


def _under(o, height):
    """The object whose top is at this height and that o is over, in a small scene."""
    objects = _scene().objects
    if len(objects) > MANY:
        return None
    bpy.context.view_layer.update()
    mine = _sides(o)[:2]
    for x in objects:
        its = _ends(x) if x != o and not x.hide_render else None
        if its and abs(its[1] - height) <= 0.01 and all(a[0] < b[1] and b[0] < a[1] for a, b in zip(mine, _sides(x))):
            return x
    return None


def _inside(o):
    """Loose objects within its bounds, such as the bulb in a lamp: they stay behind when it is moved."""
    objects = _scene().objects
    if len(objects) > MANY or _ends(o) is None:
        return []
    bpy.context.view_layer.update()
    box, own, out = _sides(o), set(o.children_recursive), []
    for x in objects:
        if x == o or x in own or x.parent or x.constraints or x.type == "CAMERA":
            continue
        if not all(a[0] <= v <= a[1] for a, v in zip(box, x.location)):
            continue
        its = _sides(x) if _ends(x) else [(v, v) for v in _world(x).translation]
        if x.type == o.type and _same_box(box, its):
            continue  # its twin: a copy that was not moved yet, or what it was copied from
        if all(a[0] - 1e-4 <= b[0] and b[1] <= a[1] + 1e-4 for a, b in zip(box, its)):
            out.append(x)
    return out


def _same_box(a, b):
    return all(abs(p - q) <= 1e-3 for x, y in zip(a, b) for p, q in zip(x, y))


def _surface(o):
    """The finished surface in world space, to test against another. None if it has none, or is too heavy to look at after every move."""
    ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    me = ev.to_mesh()
    try:
        if me is None or not me.polygons or len(me.vertices) > 20_000:
            return None
        me.calc_loop_triangles()
        co, tri = np.empty(len(me.vertices) * 3, "f"), np.empty(len(me.loop_triangles) * 3, "i")
        me.vertices.foreach_get("co", co)
        me.loop_triangles.foreach_get("vertices", tri)
    finally:
        ev.to_mesh_clear()
    m = np.array(ev.matrix_world if o.visible_get() else _world(o))
    return BVHTree.FromPolygons((co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]).tolist(), tri.reshape(-1, 3).tolist())


def _holds(tree, point):
    """Whether a closed surface has this point inside: a ray from it leaves through an odd number of faces."""
    way, at, crossed = mathutils.Vector((0.3713, 0.2291, 0.8998)).normalized(), mathutils.Vector(point), 0
    while crossed < 200:
        hit = tree.ray_cast(at, way)[0]
        if hit is None:
            break
        crossed += 1
        at = hit + way * 1e-5
    return crossed % 2 == 1


def _runs_into(o):
    """Things that o goes into, by more than a millimeter, and whether that was seen on their surfaces or only on their boxes.
    What holds it whole, such as a room, is left out."""
    objects = _scene().objects
    if len(objects) > MANY or o.type not in SOLID or not any(o.dimensions):
        return {}
    bpy.context.view_layer.update()
    box, own, tree, out = _sides(o), {o, *o.children_recursive}, None, {}
    for x in objects:
        if x in own or x.type not in SOLID or x.hide_render or not any(x.dimensions):
            continue
        its = _sides(x)
        both = [(max(a[0], b[0]), min(a[1], b[1])) for a, b in zip(box, its)]
        if any(hi - lo <= 1e-3 for lo, hi in both):
            continue
        same = _same_box(box, its)
        if not same and all(b[0] <= a[0] and a[1] <= b[1] for a, b in zip(box, its)):
            continue
        sure = same
        if not same:  # their boxes meet, and that can be empty space: beside a round thing, or in the middle of a ring
            tree, other = tree or _surface(o), _surface(x)
            middle = [(lo + hi) / 2 for lo, hi in both]
            sure = bool(tree and other)
            if sure and not tree.overlap(other) and not (_holds(tree, middle) and _holds(other, middle)):
                continue
        out[x.name] = sure
    return out


def _said_into(met):
    hits = list(met)
    return f"{'it' if all(met.values()) else 'its box'} goes into {', '.join(hits[:4])}" + (f" and {len(hits) - 4} more" if len(hits) > 4 else "") + ". Unless that is meant, move it"


def _respect_locks(o, was):
    """An artist's lock holds for tools too. Refuses, with everything back, when a locked number changed."""
    now = _pose_of(o)
    moved = [f"{path.split('_')[0]} {axis}" for path, lock in LOCKS
             for axis, on, a, b in zip("xyz", getattr(o, lock), was[path], now[path]) if on and abs(a - b) > 1e-5]
    if moved:
        free = {}  # the locks in the way, and nothing else the artist locked
        for path, lock in LOCKS:
            stops = [f"{path.split('_')[0]} {axis}" in moved for axis in "xyz"]
            if any(stops):
                free[lock] = [bool(v) and not s for v, s in zip(getattr(o, lock), stops)]
        _put_pose(o, was)
        raise OpError(f"{o.name} has {', '.join(moved)} locked in Blender, usually so that nobody moves it by accident. Nothing was changed. "
                      f"Ask before unlocking. To unlock: set_props with target objects/{o.name} and props {json.dumps(free)}")


SOLID = ("MESH", "CURVE", "SURFACE", "META", "FONT")


def _world_verts(o):
    """The finished surface's points in world space, or None if it has none."""
    if o.type not in SOLID:
        return None
    ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    me = ev.to_mesh()
    try:
        if me is None or not me.vertices:
            return None
        co = np.empty(len(me.vertices) * 3, "f")
        me.vertices.foreach_get("co", co)
    finally:
        ev.to_mesh_clear()
    m = np.array(ev.matrix_world if o.visible_get() else _world(o))
    return co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]


def _surface_below(target, x, y, top):
    """Height of the target's highest surface point at x, y, or None."""
    ev = target.evaluated_get(bpy.context.evaluated_depsgraph_get())
    world = _world(target)
    inv = world.inverted_safe()
    start = inv @ mathutils.Vector((x, y, top + 1))
    way = (inv.to_3x3() @ mathutils.Vector((0, 0, -1))).normalized()
    hit, where, _, _ = ev.ray_cast(start, way)
    return (world @ where).z if hit else None


def _stands_alone(o):
    """Nothing else decides where this mesh is or what it looks like, so its own numbers are the finished ones."""
    me = o.data
    return (o.type == "MESH" and not (o.parent or o.constraints or o.modifiers or o.animation_data or o.rigid_body)
            and not (me.shape_keys or me.animation_data or me.is_editmode)
            and not any(o.delta_location) and not any(o.delta_rotation_euler) and tuple(o.delta_scale) == (1, 1, 1)
            and tuple(o.delta_rotation_quaternion) == (1, 0, 0, 0))


def _own_verts(o):
    """_world_verts of a mesh that stands alone, without making Blender refresh the whole scene."""
    me = o.data
    if not me.vertices:
        return None
    co = np.empty(len(me.vertices) * 3, "f")
    me.vertices.foreach_get("co", co)
    m = np.array(o.matrix_basis)
    return co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]


def _shift(o, move):
    """Move it by meters in the world, whatever its parent's turn and scale."""
    way = mathutils.Vector(move)
    if o.parent or o.parent_type == "BONE":
        to_world = (_world(o) @ o.matrix_basis.inverted_safe()).to_3x3()
        way = to_world.inverted_safe() @ way
    o.location = o.location + way


def _survives(o, at, move, out):
    """Far from its origin Blender rounds places to coarse steps. Refuse a move that would be lost, and measure one that is bent."""
    held = np.float32(at + move).astype(float) - np.float32(at).astype(float)
    lost = float(np.linalg.norm(held - move) / np.linalg.norm(move))
    if lost <= 0.01:
        return
    step = float(np.spacing(np.float32(np.abs(at).max())))
    far = f"{o.name} is {np.linalg.norm(at):,.0f} m from Blender's origin, where places are kept in steps of {step * 1000:.3g} mm"
    if lost > 0.5:
        raise OpError(f"{far}, so a move of {np.linalg.norm(move) * 1000:.3g} mm would be lost. Nothing was changed. "
                      "The space toolset keeps exact positions at any distance: space_place puts the object in a place, space_origin brings that place to the origin")
    out["moved_by_measured"] = [float(v) for v in held]
    out["precision"] = far + ". Use the space toolset for exact moves there"


def _placed(o, args, new=False):
    """Set the object down if `on`, `bottom` or `move_by` asks for it, and say where it ended up."""
    alone = "on" not in args and _stands_alone(o)
    if not alone:
        bpy.context.view_layer.update()
    pts = _own_verts(o) if alone else _world_verts(o)  # a refresh costs 2 ms in a scene of a thousand
    start = None if alone else _world(o).translation.copy()
    out = {"name": o.name}
    if "on" in args:
        if pts is None:
            raise OpError(f"{o.name} has no surface, so it cannot stand on anything")
        lo, hi = pts.min(axis=0), pts.max(axis=0)
        mid, move = (lo + hi) / 2, np.zeros(3)
        floor = 0.0
        if args["on"] != "ground":
            target = _obj(args["on"])
            base = _world_verts(target) if target.type == "MESH" else None
            if target is o or base is None:
                raise OpError(f"on must be \"ground\" or another mesh object, not {target.name}")
            tlo, thi = base.min(axis=0), base.max(axis=0)
            floor = _surface_below(target, mid[0], mid[1], thi[2])
            if floor is None or new and "location" not in args:
                if "location" in args:
                    raise OpError(f"location is not above {target.name}, which spans x {tlo[0]:.2f} to {thi[0]:.2f} and "
                                  f"y {tlo[1]:.2f} to {thi[1]:.2f}. Leave location out to use its middle")
                move[:2] = ((tlo + thi) / 2 - mid)[:2]
                floor = _surface_below(target, mid[0] + move[0], mid[1] + move[1], thi[2])
                if floor is None:
                    raise OpError(f"{target.name} has no surface at its middle. Give a location above it")
        move[2] = floor - lo[2]
        out["on"] = args["on"]
    elif "bottom" in args:
        if pts is None:
            raise OpError(f"{o.name} has no surface, so it has no bottom. Use move_by")
        move = np.array([0, 0, _num(args, "bottom", 0, -10000, 10000) - pts[:, 2].min()])
    else:
        move = np.array(_vec(args, "move_by", [0, 0, 0]), float)
    if move.any():
        if "move_by" in args:
            _survives(o, np.array(o.location if alone else start, float), move, out)
        _shift(o, move)
        if pts is not None:
            pts = pts + move
        if not alone:
            bpy.context.view_layer.update()
            went = _world(o).translation - start
            if (went - mathutils.Vector(move)).length > 1e-3 + 1e-4 * mathutils.Vector(move).length:
                holds = [c.name for c in o.constraints if c.enabled] or ["a driver, a key or its parent"]
                out["held"] = f"{o.name} moved {[round(v, 4) for v in went]} and not {[round(float(v), 4) for v in move]}: {', '.join(holds)} decides where it is"
                pts = _world_verts(o)
    out["location"] = list(o.location)
    if o.parent:
        out["parent"] = o.parent.name
        out["world_location"] = list(_world(o).translation)
        out["note"] = (f"location is measured from {o.parent.name}; world_location, size, bottom and top are in the world. "
                       "move_by and bottom work in the world")
    if pts is not None:
        lo, hi = pts.min(axis=0), pts.max(axis=0)
        out["size"] = [float(v) for v in hi - lo]
        out["bottom"], out["top"] = float(lo[2]), float(hi[2])
    return out


def reads_scene(op, args):
    """False when this call neither reads nor builds on anything Blender works out later."""
    if op != "transform" or any(args.get(k) for k in ("on", "apply", "resize_by", "point_at")):
        return True
    o = bpy.data.objects.get(args["name"]) if isinstance(args.get("name"), str) else None
    return o is None or not _stands_alone(o)


def _from_view(step):
    """[right in the picture, away from the camera, up] as a move in the world. Right and away stay level, so nothing leaves the ground."""
    cam = _scene().camera
    if cam is None:
        raise OpError("in_view needs a camera. Place one with set_camera, or leave in_view out and use the world's x, y, z")
    bpy.context.view_layer.update()
    turn = cam.matrix_world.to_3x3().normalized()
    away = -turn.col[2]
    if math.hypot(away.x, away.y) < 0.1:  # looking straight down or up: away is the top of the picture
        away = turn.col[1] * (1 if away.z < 0 else -1)
    away = mathutils.Vector((away.x, away.y, 0)).normalized()
    right = mathutils.Vector((away.y, -away.x, 0))
    return list(right * step[0] + away * step[1] + mathutils.Vector((0, 0, step[2])))


def _in_picture(o, before):
    """Which way its place moved as the camera sees it, or None. People say left and mean the picture; the world's x may point the other way."""
    cam = _scene().camera
    move = o.location - mathutils.Vector(before)
    if cam is None or cam == o or o.constraints or move.length < 1e-6:
        return None
    if o.parent:
        if o.parent_type != "OBJECT":
            return None
        move = (_world(o.parent) @ o.matrix_parent_inverse).to_3x3() @ move
    side, up, back = _world(cam).to_3x3().normalized().transposed() @ move
    ways = ((side, "right", "left"), (up, "up", "down"), (back, "toward the camera", "away from the camera"))
    return ", ".join(f"{abs(v):.3g} m {plus if v > 0 else minus}" for v, plus, minus in ways if abs(v) > 0.02 * move.length)


def _resize(o, by):
    """Times its size now, along the world's x, y and z, whatever scale and turn it has."""
    if min(by) < 0.0001:
        raise OpError("resize_by needs numbers above 0: 1 keeps a direction, 1.2 makes it 20 percent longer")
    bpy.context.view_layer.update()
    turn = _world(o).to_3x3().normalized()
    own = turn.inverted() @ mathutils.Matrix.Diagonal(by) @ turn  # the same stretch along its own axes
    if any(abs(own[i][j]) > 1e-3 * max(by) for i in range(3) for j in range(3) if i != j):
        raise OpError(f"{o.name} is turned, so its own sides do not run along the world's x, y and z, and stretching it that way would skew it. Nothing was changed. "
                      "Give x and y the same number, or use scale, which works along its own sides")
    o.scale = [o.scale[i] * own[i][i] for i in range(3)]


FRONTS = {"x": "X", "-x": "-X", "y": "Y", "-y": "-Y", "z": "Z", "-z": "-Z"}


def _point_at(o, args):
    """Turn it so that one of its sides faces the middle of another object. What stands or floats turns level, as a car
    would; cameras, lights and a top or bottom side tip toward it, and so does anything with tilt."""
    target = _obj(_name(args, "point_at"))
    if target == o:
        raise OpError("point_at names the object to point at, not the one that turns")
    front = args.get("front", "-z" if o.type in ("CAMERA", "LIGHT") else "-y")
    front = _front_of(o, front)
    parts = "front" not in args and o.type not in ("CAMERA", "LIGHT") and _side_of(o, o.children_recursive[:200])[0]
    if parts:  # a side taken by guess was read as done, and left things 90 degrees off
        raise OpError(f"front was not given, and {o.name} has parts that tell its sides apart, so nothing was changed. {_tell_sides(o)}Send it again with front set to the part "
                      f'at its front, for example {{"name": {json.dumps(o.name)}, "point_at": {json.dumps(target.name)}, "front": {json.dumps(next(iter(parts)).name)}}}, or to a side. -y is the usual one when nothing tells')
    tilt = bool(args.get("tilt", front.endswith("z")))
    axis = mathutils.Vector([(-1 if front[0] == "-" else 1) * (a == front[-1]) for a in "xyz"])
    carried = (_world(o.parent) @ o.matrix_parent_inverse).to_3x3() if o.parent else mathutils.Matrix.Identity(3)
    if abs(carried.normalized().determinant()) < 1e-6:
        raise OpError(f"{o.parent.name}, which carries {o.name}, is squashed flat, so {o.name} can't be pointed. Nothing was changed")
    carried *= 1 / carried.col[0].length  # only directions matter, and a tiny parent would not invert
    above = carried.normalized().to_quaternion().to_matrix()
    order = "XYZ" if o.rotation_mode in TURNS_BY else o.rotation_mode

    def side():
        bpy.context.view_layer.update()
        return (_world(o).to_3x3().normalized() @ axis).normalized()

    now = side()
    aim = _middle(target) - _world(o).translation
    if aim.length < 1e-6:
        raise OpError(f"{o.name} is in the middle of {target.name}, so there is no direction to point. Nothing was changed")
    rise = math.degrees(math.asin(max(-1, min(1, aim.normalized().z))))
    if tilt:
        want = aim.to_track_quat(FRONTS[front], "Y" if front.endswith("z") else "Z").to_matrix()
        toward = aim.normalized()
    else:
        if abs(rise) > 89.9 or abs(now.z) > 0.999:
            raise OpError(f"{'its ' + front + ' side looks straight up or down' if abs(now.z) > 0.999 else target.name + ' is straight above or below it'}, "
                          "so a level turn can't face it. Give tilt true to tip it, or another front. Nothing was changed")
        want = mathutils.Matrix.Rotation(math.atan2(aim.y, aim.x) - math.atan2(now.y, now.x), 3, "Z") @ above @ _turn(o).to_matrix()
        flat = aim.xy.normalized() * now.xy.length
        toward = mathutils.Vector((flat.x, flat.y, now.z))
    local = above.inverted() @ want
    # A stretched parent bends directions, so correct for it. Otherwise this turns nothing.
    local = (local @ axis).rotation_difference(carried.inverted() @ toward).to_matrix() @ local
    _set_turn(o, local.to_euler(order))
    off = math.degrees(side().angle(toward))
    if off > 0.1:
        raise OpError(f"something else decides how {o.name} is turned (a constraint, for example), so it can't be pointed this way. Nothing was changed")
    said = f"its {front} side faces the middle of {target.name}"
    if abs(rise) > 0.5:
        way = f"{abs(rise):.3g} degrees {'up' if rise > 0 else 'down'}"
        said += f", {way}" if tilt else f". It turned level, and the middle is {way} from it. tilt true tips it that way too"
    if "front" in args or o.type in ("CAMERA", "LIGHT"):
        return said
    return (said + f". front was not given, so this took {front} for its front. {_tell_sides(o)}If the person named another front, don't work out an angle: "
            f'send this again with front set to that side or to the name of the part there, for example {{"name": {json.dumps(o.name)}, "point_at": {json.dumps(target.name)}, "front": "x"}}')


def _upright(o):
    """The side of its own that points up, when one does to within 5 degrees. It may be any side: an imported model can stand on its y."""
    bpy.context.view_layer.update()
    turn = _world(o).to_3x3().normalized()
    for i in range(3):
        for sign in (1, -1):
            side = mathutils.Vector([sign * (i == k) for k in range(3)])
            if (turn @ side).z > math.cos(math.radians(5)):
                return side
    return None


def _side_of(o, parts):
    """For each part, how far out it sits along x and y of the thing, in shares of the thing's half size there. And that size."""
    grown = _world(o).to_scale()
    real = lambda v: mathutils.Vector([a * abs(b) for a, b in zip(v, grown)])  # along its own sides, in its real size
    box = [real(c) for c in o.bound_box]
    size = [max(c[i] for c in box) - min(c[i] for c in box) for i in range(3)]
    half = [max(size[i], max(size[:2]) / 20, 1e-6) / 2 for i in (0, 1)]  # a sheet has no thickness to take shares of
    middle, back = sum(box, mathutils.Vector()) / 8, _world(o).inverted_safe()
    out = {}
    for c in parts:
        at = real(back @ _middle(c)) - middle
        at = [at[k] / half[k] for k in (0, 1)]
        i = 0 if abs(at[0]) > abs(at[1]) else 1
        if abs(at[i]) > 0.5:  # else it sits near the middle and tells nothing
            out[c] = ("-" if at[i] < 0 else "") + "xy"[i], abs(at[1 - i]) > 0.8 * abs(at[i])
    return out, size


def _front_of(o, front):
    """The side a call means by front: an axis, or the name of the part that sits there."""
    part = bpy.data.objects.get(front)
    side = front.lower().lstrip("+")  # X and +x are x, unless a part is called that
    if side in FRONTS and (part is None or front == side):
        return side
    if part is None or part == o:
        raise OpError(f"front must be one of {', '.join(FRONTS)}, or the name of a part of it. {_tell_sides(o)}Nothing was changed")
    if part not in o.children_recursive:
        raise OpError(f"{front} is not a part of {o.name}: it would stay behind when {o.name} turns, so it can't say which side is the front. {_tell_sides(o)}Nothing was changed")
    side, corner = _side_of(o, [part])[0].get(part, (None, False))
    if side is None or corner:
        raise OpError(f"{front} sits {'at a corner' if corner else 'near the middle'} of {o.name}, so it doesn't say which side is the front. Give front as x, -x, y or -y. Nothing was changed")
    return side


def _tell_sides(o):
    """In words: what tells the sides of a thing apart, so that its front can be named. Its parts, else its length."""
    found, size = _side_of(o, o.children_recursive[:200])
    sides = {}
    for c, (side, _) in found.items():
        sides.setdefault(side, []).append(c.name)
    if sides:
        return "Its parts: " + "; ".join(f"{_some(names, ', ')} on its {side} side" for side, names in sorted(sides.items())) + ". "
    i = 0 if size[0] > size[1] else 1
    return f"It is longest along {'xy'[i]}. " if size[i] > 1.2 * size[1 - i] else ""


def _middle(x):
    if x.type not in SOLID:
        return _world(x).translation.copy()
    return mathutils.Vector([(lo + hi) / 2 for lo, hi in _sides(x)])


def op_transform(args):
    o = _obj(_name(args))
    if "scale" in args and "resize_by" in args:
        raise OpError("give scale (the scale it ends up with) or resize_by (times its size now), not both")
    if "point_at" in args and any(k in args for k in ("on", "bottom", "move_by", "rotation_deg")):
        raise OpError("point_at goes alone or with location. Place it first, then point it in a second call")
    if ("front" in args or "tilt" in args) and "point_at" not in args:
        raise OpError("front and tilt go with point_at")
    if sum(k in args for k in ("on", "bottom", "move_by")) > 1:
        raise OpError("give one of on, bottom and move_by")
    if "move_by" in args and "location" in args:
        raise OpError("give location (where it ends up) or move_by (how far it goes), not both")
    if args.get("in_view"):
        if "move_by" not in args:
            raise OpError("in_view goes with move_by: x is right in the picture, y is away from the camera, z is up")
        args = args | {"move_by": _from_view(_vec(args, "move_by", None))}
    if args.get("apply") and o.data and o.data.users > 1:
        raise OpError(f"{o.name} shares its {'mesh' if o.type == 'MESH' else 'shape'} with {next((x.name for x in bpy.data.objects if x != o and x.data == o.data), 'something else')}, "
                      "so apply would change that too. Nothing was changed. Leave apply out, or make a copy of its own first: add_primitive with kind copy")
    was, stood = _pose_of(o), _stood_on(o, args)
    upright = _upright(o) if "rotation_deg" in args and o.type not in ("CAMERA", "LIGHT") else None
    moves = any(k in args for k in ("location", "move_by", "bottom", "on"))
    inside, met = (_inside(o), _runs_into(o)) if moves else ([], {})
    met = [n for n in met if not _same_box(_sides(o), _sides(bpy.data.objects[n]))]  # a copy on top of its twin is not where it belongs
    had = faces = None
    if "scale" in args and o.type in SOLID and max(abs(v - 1) for v in was["scale"]) > 0.01:
        bpy.context.view_layer.update()
        had = _sides(o)
    try:
        _apply_transform_args(o, args)
        if "resize_by" in args:
            _resize(o, _vec(args, "resize_by", None, -10000, 10000))
            if stood and not any(k in args for k in ("location", "bottom", "on", "move_by")):
                args = args | {"bottom": stood[1]}  # taller means up, not down into the floor
        if "point_at" in args:
            faces = _point_at(o, args)
        out = _placed(o, args)  # may refuse, so before anything is baked into the mesh
        _respect_locks(o, was)
    except OpError:
        _put_pose(o, was)
        raise
    out["changed"] = _changes(_said(was), _said(_pose_of(o)))
    if faces:
        out["faces"] = faces
    if upright:
        bpy.context.view_layer.update()
        lean = math.degrees((_world(o).to_3x3().normalized() @ upright).angle(mathutils.Vector((0, 0, 1)), 0))
        if lean > 30:
            out["tipped"] = (f"the side of it that was up now leans {lean:.3g} degrees. The numbers in rotation_deg turn it about x, y and z: only z turns it on the spot. "
                             "If it was meant to face something, undo this and use point_at with the name of that thing")
    if had and "scale" in out["changed"] and "rotation_deg" not in args:
        bpy.context.view_layer.update()
        now = _sides(o)
        times = ", ".join(f"{axis} {(b[1] - b[0]) / (a[1] - a[0]):.3g}" for axis, a, b in zip("xyz", had, now) if a[1] - a[0] > 1e-6)
        out["size_change"] = (f"scale replaced the scale it had ({', '.join(f'{v:.4g}' for v in was['scale'])}), so its size is now this many times what it was: {times}. "
                              "If you meant times its size, undo this and use resize_by")
    seen = _in_picture(o, was["location"])
    if seen:
        out["moved_in_picture"] = seen
    if stood and "bottom" in out:
        gap = out["bottom"] - stood[1]
        if abs(gap) > 0.01 and not (set(args) <= {"name", "location"} and _under(o, out["bottom"])):  # put on something else
            out["warning"] = (f"it stood on {stood[0]}, and its lowest point is now {abs(gap):.3g} m {'above' if gap > 0 else 'below'} that. "
                              f"If that was not the wish, transform with bottom {round(stood[1], 4):g} puts it back down. bottom is its lowest point, not its middle")
    if args.get("apply"):
        baked = max(map(abs, _turn(o))) > 1e-6 or max(abs(v - 1) for v in o.scale) > 1e-6
        _select_only([o])
        bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
        if baked:
            out["applied"] = "the mesh itself was rewritten: its points now hold the turn and scale, and rotation is 0 and scale 1. A change stays without apply, so leave it out unless the mesh itself should change"
    if inside and "location" in out["changed"]:
        names = [x.name for x in inside]
        out["left_behind"] = (f"{', '.join(names[:4])}{f' and {len(names) - 4} more' if len(names) > 4 else ''} was inside {o.name}, is not attached to it and did not move. "
                              "If it belongs to it, move it by the same amount")
    if moves and "location" in out["changed"]:
        hits = {n: sure for n, sure in _runs_into(o).items() if n not in met}
        if hits:
            out["runs_into"] = _said_into(hits)
    if args.get("in_view"):
        out["moved_in_world"] = [round(v, 4) for v in args["move_by"]]
    alike = _alike(o.name)
    if alike:
        out["similar_names"] = alike[:4]
    from .ops_anim import _fcurves
    paths = {f.data_path for f in _fcurves(o)}
    back = [word for word, path, gave in (("place", "location", ("location", "move_by", "bottom", "on")),
                                          ("turn", TURNS_BY.get(o.rotation_mode, "rotation_euler"), ("rotation_deg", "point_at")),
                                          ("scale", "scale", ("scale", "resize_by"))) if path in paths and any(k in args for k in gave)]
    if back:
        out["keyed"] = f"{o.name}'s {' and '.join(back)} {'is' if len(back) == 1 else 'are'} animated, so the next frame change puts it back on its keys. Change them with keyframe or edit_keys"
    return out


def _select_only(objs):
    for x in bpy.context.view_layer.objects:
        if x is not None:  # stale entry of an object removed earlier in this request
            x.select_set(False)
    for o in objs:
        o.select_set(True)
    if objs:
        bpy.context.view_layer.objects.active = objs[0]


def _alike(name):
    """Other objects a person could mean by the same words: Crate.001 for Crate, Lamp left for Lamp right."""
    mine, out = _words(name), []
    for o in _scene().objects:
        its = _words(o.name)
        if o.name != name and mine and len(its) == len(mine) and sum(a != b for a, b in zip(mine, its)) <= (len(mine) > 1):
            out.append(o.name)
    return out


# Words that tell one of a pair from the other. House roof and House door are two things, Lamp left and Lamp right are easily mixed up.
SIDES = set("a b c d left right front back rear top bottom upper lower inner outer middle center north south east west near far first second third one two three "
            "l r fl fr bl br rl rr lf rf lb rb lh rh "
            "old new small big large tall short long wide thin thick little tiny huge red green blue yellow white black brown grey gray orange purple pink dark light".split())


MANY_WORDS = set("all both every each two three four them these those pair copies duplicates".split())
ANY_WORDS = {"any", "either", "whichever"}
HUES = set("red orange yellow green turquoise blue purple pink brown beige black white grey".split())
# With one of these a sentence can name a thing without meaning it: "not the red one", "the one next to the red one".
RULES_OUT = set("""not no don dont doesn isn never nothing except excluding without but besides instead rather than other others another
    else rest leave keep save spare stay stays touch move swap replace paint recolor turn make put bring change rename hide copy
    next beside behind near nearest closest under beneath below above over between around opposite against after before""".split())
# Words around a name that say nothing about which one is meant.
PLAIN_WORDS = set("""a an the this that it its is s t i m they are re ve ll be been he she we you me my our your one ones thing things object objects of from in on out away off
    up and to for please can could would will want need just now then so also get got go goes gone rid take taking remove removed
    removing delete deleted deleting erase drop throw scrap lose clear scene picture here there anymore longer way colored coloured
    color colour called named has have had must should only let lets hey hi ok okay thanks thank quickly quick simply ugly horrible stupid
    silly""".split())
GOING = set("go goes gone going take taken remove removed delete deleted erase lose drop throw scrap clear vanish disappear".split())
UNWANTED = r"\b(?:don.?t|do not|no longer|not)\s+(?:really\s+)?(?:want|need|like)\b"
# After a question these are an answer that the server can't check itself: a yes, a place or a size.
ANSWERS = (SIDES - HUES - set("first old new gray dark light".split())) | set("""yes yeah yep yup sure correct exactly confirmed front rear closer closest farther farthest leftmost rightmost
    big bigger biggest small smaller smallest large larger largest little tall taller tallest short shorter shortest tiny huge wide wider widest
    narrow thin thinner thinnest thick thicker thickest long longest high higher highest low lowest""".split())
WITH_A_PART = r"\bwith\s+(?:(?:a|an|the|its)\s+)?([^\W\d_]+)\s+[^\W\d_]+\b"
CROWD = 100  # more look-alikes than this are a crowd, and one out of it was picked on purpose


def _paint_word(o):
    return next((c for s in getattr(o, "material_slots", []) if s.material and (c := _mat_color(s.material))), "")


def _all_paint(o):
    """The words for every color it wears."""
    return set().union(*(_tokens(_mat_color(s.material) or "") for s in getattr(o, "material_slots", []) if s.material))


def _tokens(text):
    return {str(int(w)) if w.isdigit() else {"gray": "grey"}.get(w, w) for w in re.findall(r"[^\W\d_]+|\d+", text.lower())}


def _unsettled(said, before, group, mine):
    """Why a person's words don't settle that these of a group are the ones to delete, or None when they do.

    before: their words that were turned down already. Only a yes, a place or a size that is new in the words is an answer.
    """
    plain = re.sub(UNWANTED, " ", said.lower())  # "I don't want the red one": it may go. "I don't want it to go": it may not
    text = said.lower() if _tokens(plain) & GOING else plain
    known = {o: _tokens(o.name) | _tokens(_paint_word(o)) for o in group}
    # "The stool with the red seat" tells it by its color, unless another of them has that color somewhere too.
    for part in re.finditer(WITH_A_PART, text):
        hue = _tokens(part[1])
        if hue <= HUES and sum(hue <= _all_paint(o) for o in group) == 1:
            text = text.replace(part[0], " " + part[1] + " ")
    words = _tokens(text)
    every, shared = set.union(*known.values()), set.intersection(*known.values())
    told = f'. "{said[:80]}" '
    if words & RULES_OUT - every:
        return told + "also says what to keep, what else to do, or where it is"
    several = {w for w in words if w.endswith("s") and w not in every and (w[:-1] in every or w[:-2] in every)}
    many, any_one = bool(words & MANY_WORDS or several), bool(words & ANY_WORDS)
    if len(mine) > 1 and (any_one or not many):
        return told + f"sounds like one thing, and this would delete {len(mine)}. If they said all, said must hold that too: copy their whole sentence"
    telling = words & (every - shared) | words & HUES
    fits = [o for o in group if telling <= known[o]]
    new = (words & ANSWERS) - PLAIN_WORDS - shared - _tokens(before) if before.strip() else set()
    unread = sorted(words - PLAIN_WORDS - MANY_WORDS - ANY_WORDS - several - every)
    if set(fits) == set(mine):
        if unread and not new:
            return told + (f"fits only {_some([o.name for o in mine], ' and ')}, but the server can't read: {', '.join(unread[:4])}. "
                           "If that only describes it, ask the person yes or no whether it goes")
        return None
    if any_one and set(mine) <= set(fits):
        return None
    if many and set(mine) < set(fits):
        return told + f"means all {len(fits)} of them. If so, send a delete for each in one batch, all with this said: {', '.join(o.name for o in fits)}"
    if not (telling or many or new) and unread:
        return told + (f"fits {_some([o.name for o in fits], ' and ')} by name and color, and the server can't read: {', '.join(unread[:4])}. "
                       f"If that means {mine[0].name}, ask the person yes or no whether it goes")
    if telling or many or not new:
        return told + f"fits {_some([o.name for o in fits], ' and ') or 'none of them'}"
    return None  # their answer to the question is a place or a size, which only a look can check


def _some(names, between):
    return between.join(names[:6]) + (f" and {len(names) - 6} more" if len(names) > 6 else "")


def _doubt(group, deleting, before):
    """Why it is not clear that these are the ones to delete. None when the person's words settle it."""
    going = [o for o in group if o.name in deleting]
    for said in dict.fromkeys(deleting[o.name] for o in going):
        if not said.strip():
            return ""
        mine = [o for o in going if deleting[o.name] == said]
        why = _unsettled(said, " ".join(before.get(o.name, "") for o in mine), group, mine)
        if why:
            return why
    return None


def op_which_one(args):
    """For the server, before a change: things that the same words could mean another of. All of them, or those with these names."""
    names, found = args.get("names"), {}
    if names is not None and not (isinstance(names, list) and all(isinstance(n, str) for n in names)):
        raise OpError("names must list names")
    for o in _scene().objects:
        words = _words(o.name)
        same = tuple(w for w in words if w not in SIDES)
        if same:
            found.setdefault((o.type, same), []).append(o)
        if same and len(words) > 1 and words[-1] not in SIDES:  # Old oak, Young oak: the last word says what it is
            found.setdefault((o.type, None, words[1:]), []).append(o)
    groups = [g for g in found.values() if 2 <= len(g) <= CROWD]
    # More than four are a row, and for a change that can be seen and undone the one named will do.
    few = [g for g in groups if len(g) <= 4]
    if names is None:
        each = lambda gs: sorted({o.name for g in gs for o in g})
        return {"names": each(few), "deletable": each(groups)}
    names, deleting, before = set(names), args.get("deleting") or {}, args.get("before") or {}
    gone = lambda g: any(o.name in deleting for o in g)
    pairs = []
    for g in sorted(groups, key=len, reverse=True):
        if (gone(g) or len(g) <= 4 and any(o.name in names for o in g)) and not any(set(g) <= set(p) for p in pairs):
            pairs.append(g)
    told = {"groups": [], "asked": [], "doubted": [], "judged": False}
    for g in pairs:
        if gone(g):
            why = _doubt(g, deleting, before)
        else:
            why = None if all(o.name in names for o in g) else ""  # all of them are meant
        if why is None:
            continue
        paint = lambda o: _paint_word(o) and _paint_word(o) + ", "
        shown = sorted(g, key=lambda o: len(g) > 6 and o.name not in names)  # a list that is cut still shows those the call names
        told["groups"].append(why[2:] if "but the server can't read" in why else "It could be " + _some([f"{o.name} ({paint(o)}at {', '.join(f'{v:.3g}' for v in _world(o).translation)})" for o in shown], " or ") + why)
        told["doubted" if gone(g) else "asked"] += [o.name for o in g]
        told["judged"] |= bool(why)
    told["groups"] = told["groups"][:4]
    return told


def op_delete(args):
    o = _obj(_name(args))
    name, kind = o.name, o.type
    loose = [c.name for c in o.children]
    stem = name.rstrip("0123456789._- ").lower()
    if o.rigid_body or o.rigid_body_constraint:
        # Removing the data directly leaves the played physics world pointing at freed
        # memory: broken positions, then a crash. The operator detaches it first,
        # but not with use_global=True, which crashes the same way.
        with bpy.context.temp_override(selected_objects=[o], active_object=o, object=o):
            bpy.ops.object.delete(confirm=False)
    o = bpy.data.objects.get(name)
    if o is not None:  # no physics, or not in this scene
        bpy.data.objects.remove(o, do_unlink=True)
    # Drop the stale view-layer entry now, or the next selection change sees None.
    bpy.context.view_layer.update()
    # Two objects may fit what was asked. Say which one went, and what is left that sounds like it.
    out = {"deleted": True, "name": name, "type": kind, "undo": 'checkpoint {"action":"undo"} brings it back'}
    similar = [x.name for x in _scene().objects if stem and stem in x.name.lower()]
    similar += [n for n in _alike(name) if n not in similar]
    if similar:
        out["similar_names_left"] = similar[:12]
    if loose:
        out["children_left"] = loose[:12]
        out["note"] = "its children stayed, and without their parent they may have moved: check them"
    return out


def op_join(args):
    names = args.get("names")
    if not isinstance(names, list) or not (2 <= len(names) <= 256):
        raise OpError("names must list 2 to 256 objects")
    objs = [_obj(_name({"n": n}, "n")) for n in names]
    if any(o.type != "MESH" for o in objs):
        raise OpError("only mesh objects can be joined")
    _select_only(objs)
    bpy.ops.object.join()
    o = bpy.context.active_object
    new = _name(args, "into", required=False)
    if new:
        o.name = new
    return {"name": o.name}


def op_shade(args):
    o = _obj(_name(args))
    mode = _choice(args, "mode", "smooth", ("smooth", "flat", "auto"))
    _select_only([o])
    if mode == "flat":
        bpy.ops.object.shade_flat()
    elif mode == "smooth":
        bpy.ops.object.shade_smooth()
    else:
        angle = math.radians(_num(args, "angle_deg", 30, 0, 180))
        bpy.ops.object.shade_auto_smooth(angle=angle)
    return {"name": o.name, "mode": mode}


def _users(match):
    """Names of the objects in any scene for which match holds."""
    return sorted(o.name for o in bpy.data.objects if o.users_scene and match(o))


def _dark(mat):
    """True when a glow color alone would not show, because its strength is 0."""
    node = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None) if mat and mat.node_tree else None
    sock = node and node.inputs.get("Emission Strength")
    return not sock or not sock.is_linked and sock.default_value == 0


def op_set_material(args):
    o = _obj(_name(args))
    if o.type not in ("MESH", "CURVE", "SURFACE", "META", "FONT"):
        raise OpError("object cannot hold materials")
    slot = o.material_slots[0] if o.material_slots else None
    mname = _name(args, "material", required=False)
    copied = None
    if mname:
        mat = bpy.data.materials.get(mname)
    elif slot and slot.material:  # no name: this object's own material, changed and not replaced
        mat = slot.material
        mname = mat.name
        elsewhere = _users(lambda x: x != o and any(m.material == mat for m in x.material_slots))
        if mat.library or elsewhere and not (args.get("shared") and all(bpy.data.objects[n].data == o.data for n in elsewhere)):
            copied = mat
    else:
        mname = f"{o.name}_mat"
        mat = bpy.data.materials.get(mname)
    if mat and not any(n.type == "BSDF_PRINCIPLED" for n in (mat.node_tree.nodes if mat.node_tree else [])) and mat.use_nodes:
        raise OpError(f"{mat.name} is built without a Principled BSDF, so these settings mean nothing to it. "
                      "Give material a new name to replace it on this object, or change its nodes with node_graph")
    # Read everything first: a refused call changes nothing. A material that
    # exists keeps what this call does not mention.
    new = {} if mat else {"base_color": [0.8, 0.8, 0.8, 1.0], "metallic": 0.0, "roughness": 0.5, "alpha": 1.0}
    want = []
    for key, sockets, lo, hi in (
        ("base_color", ("Base Color",), 0, 1),
        ("metallic", ("Metallic",), 0, 1),
        ("roughness", ("Roughness",), 0, 1),
        ("emission_color", ("Emission Color", "Emission"), 0, 1),
        ("emission_strength", ("Emission Strength",), 0, 1000),
        ("alpha", ("Alpha",), 0, 1),
        ("transmission", ("Transmission Weight", "Transmission"), 0, 1),
        # Newer Principled BSDF inputs (Blender 5.x), set only where this build has them.
        ("dispersion", ("Transmission Dispersion Scale", "Dispersion"), 0, 1),
        ("thin_wall", ("Thin Wall",), 0, 1),
        ("diffuse_roughness", ("Diffuse Roughness",), 0, 1),
        ("thin_film_thickness", ("Thin Film Thickness",), 0, 100000),
        ("coat", ("Coat Weight",), 0, 1),
        ("sheen", ("Sheen Weight",), 0, 1),
    ):
        if key in args or key in new:
            read = _vec(args, key, new.get(key), lo, hi, n=4) if key.endswith("color") else _num(args, key, new.get(key), lo, hi)
            want.append((key, sockets, read))
        elif key == "emission_strength" and "emission_color" in args and _dark(mat):
            want.append((key, sockets, 1.0))
    mesh_users = _users(lambda x: x.data == o.data and x != o)
    shared = args.get("shared", False)
    if shared and slot and slot.link == "OBJECT":
        raise OpError(f"{o.name} has paint of its own, which hides the paint of the shared mesh: leave out shared")
    if copied and want:
        mat = copied.copy()
        mat.name = f"{o.name}_mat"
    looks_like = _users(lambda x: x != o and any(m.material == mat for m in x.material_slots)) if mat and want else []
    existed = mat is not None
    if mat is None:
        mat = bpy.data.materials.new(mname)
    try:
        if not mat.use_nodes:
            mat.use_nodes = True
    except AttributeError:
        pass  # Blender 5.x: materials always use nodes
    bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is None:
        bsdf = mat.node_tree.nodes.new("ShaderNodeBsdfPrincipled")
    applied, before, after, held = [], {}, {}, []
    for key, sockets, value in want:
        sock = next((bsdf.inputs[n] for n in sockets if n in bsdf.inputs), None)
        if sock is None:
            continue
        read = (lambda: list(sock.default_value)) if key.endswith("color") else lambda: sock.default_value
        before[key] = read()
        sock.default_value = bool(value) if isinstance(sock.default_value, bool) else value
        after[key] = read()
        if sock.is_linked:
            node = sock.links[0].from_node
            held.append(f"{key} comes from the picture {node.image.name}" if node.type == "TEX_IMAGE" and node.image else f"{key} comes from {node.name}")
        if key in args or not existed and key in ("base_color", "metallic", "roughness"):
            applied.append("emission" if key == "emission_color" else key)
    if args.get("alpha", 1.0) < 1.0:
        for attr, val in (("surface_render_method", "BLENDED"), ("blend_method", "BLEND")):
            if hasattr(mat, attr):
                try:
                    setattr(mat, attr, val)
                    break
                except TypeError:
                    continue
    out = {"material": mat.name, "applied": [a for a in applied if a not in ("alpha", "emission_strength")]}
    if "base_color" in args:
        # The numbers are linear, and people judge colors as screens show them: 0.4 is not dark.
        srgb = mathutils.Color(args["base_color"][:3]).from_scene_linear_to_srgb()
        out["base_color_on_screen"] = "#" + "".join(f"{round(min(max(c, 0), 1) * 255):02x}" for c in srgb)
        web = args["base_color"][:3]
        places = [len(f"{v:.6f}".rstrip("0").partition(".")[2]) for v in web]
        # 0.439, 0.502, 0.565: each a whole number out of 255, as closely as it was written.
        if sum(n > 2 for n in places) > 1 and all(n < 2 or abs(v * 255 - round(v * 255)) <= 128 * 10.0 ** -n + 1e-6 for v, n in zip(web, places)):
            meant = "#" + "".join(f"{round(v * 255):02x}" for v in web)
            out["color_note"] = f"these numbers look like {meant} divided by 255, but they count as linear, so it shows as {out['base_color_on_screen']}. If {meant} was meant, send that text as base_color"
    if existed:
        out["changed"] = _changes(before, after)
        if not want and slot and slot.material == mat:
            out["warning"] = f"nothing was changed: {o.name} already had {mat.name}, and no setting was given. Give one, such as base_color or roughness"
    if held:
        out["held"] = "; ".join(held) + ": the number is set but does not show until that link is removed (node_graph)"
    shown = _pictures(mat) if existed else {}
    if shown:
        out["pictures"] = shown
        out["pictures_note"] = "show_picture with object, path and replaces swaps one for another file"
    if copied and want:
        out["copied_from"] = copied.name
        out["note"] = f"{copied.name} is used elsewhere, so this object got a changed copy. To change it everywhere, give material {copied.name}"
    if len(o.material_slots) > 1:
        out["other_slots"] = [m.material.name if m.material else None for m in o.material_slots[1:]]
    if slot is None:
        o.data.materials.append(None if mesh_users and not shared else mat)
        slot = o.material_slots[0]
    if mesh_users and not shared:
        # Objects that share this mesh keep their paint: this one gets its own.
        slot.link = "OBJECT"
        out["own_paint"] = "this object shares its mesh, so only it was painted; shared true paints them all"
    slot.material = mat
    also = sorted(set(looks_like) | set(mesh_users if shared else []))
    if also:
        out["also_changed"] = also[:100]
        if len(also) > 100:
            out["also_changed_more"] = len(also) - 100
    return out


def op_add_modifier(args):
    o = _obj(_name(args))
    if o.type != "MESH":
        raise OpError("modifiers need a mesh object")
    before = {m.name for m in o.modifiers}
    try:
        return _add_modifier(o, args)
    except Exception:
        for m in [m for m in o.modifiers if m.name not in before]:
            o.modifiers.remove(m)  # a rejected call leaves nothing behind
        raise


def _add_modifier(o, args):
    kind = _choice(args, "kind", None, MODIFIERS)
    if kind == "bevel":
        m = o.modifiers.new("Bevel", "BEVEL")
        m.width = _num(args, "width", 0.02, 0, 10)
        m.segments = _int(args, "segments", 2, 1, 16)
    elif kind == "subdivision":
        m = o.modifiers.new("Subdivision", "SUBSURF")
        m.levels = _int(args, "levels", 1, 0, 4)
        m.render_levels = m.levels
    elif kind == "solidify":
        m = o.modifiers.new("Solidify", "SOLIDIFY")
        m.thickness = _num(args, "thickness", 0.05, -10, 10)
    elif kind == "array":
        m = o.modifiers.new("Array", "ARRAY")
        m.count = _int(args, "count", 2, 1, 256)
        m.relative_offset_displace = _vec(args, "offset", [1, 0, 0], -100, 100)
    elif kind == "mirror":
        m = o.modifiers.new("Mirror", "MIRROR")
        axis = _choice(args, "axis", "x", ("x", "y", "z"))
        m.use_axis = [axis == "x", axis == "y", axis == "z"]
    elif kind == "decimate":
        m = o.modifiers.new("Decimate", "DECIMATE")
        m.ratio = _num(args, "ratio", 0.5, 0.01, 1)
    elif kind == "weld":
        m = o.modifiers.new("Weld", "WELD")
        m.merge_threshold = _num(args, "distance", 0.001, 0, 1)
    else:
        m = o.modifiers.new("Triangulate", "TRIANGULATE")
    if args.get("apply"):
        _select_only([o])
        bpy.ops.object.modifier_apply(modifier=m.name)
    return {"name": o.name, "modifier": kind, "applied": bool(args.get("apply"))}


def _light_values(d):
    """A light's own settings, under the names add_light takes. A sun is measured in W/m2, the others in W."""
    return {"kind": d.type.lower(), "energy": d.energy, "color": list(d.color)}


def _change_light(o, args):
    """Change a light that exists: only what is given, and say from what to what."""
    from .ops_anim import _fcurves
    d = o.data
    if not set(args) - {"name", "kind"}:
        raise OpError(f"{o.name} already exists: {_light_values(d)}. Give what to change (energy, color, location or rotation_deg), or a new name for another light")
    energy = _num(args, "energy", 0, 0, 1e6) if "energy" in args else None
    color = _vec(args, "color", None, 0, 1) if "color" in args else None
    was, before = _pose_of(o), _light_values(d) | {"location": list(o.location), "rotation_deg": [math.degrees(a) for a in _turn(o)]}
    try:
        _apply_transform_args(o, args)
        _respect_locks(o, was)
    except OpError:
        _put_pose(o, was)
        raise
    if energy is not None:
        d.energy = energy
    if color is not None:
        d.color = color
    after = _light_values(d) | {"location": list(o.location), "rotation_deg": [math.degrees(a) for a in _turn(o)]}
    out = {"name": o.name, "existed": True, "changed": _changes(before, after), "note": f"{o.name} was already here and was changed. For another light, use a new name"}
    others = _users(lambda x: x is not o and x.data is d)
    if others and (energy is not None or color is not None):
        out["also_changed"] = others
    keyed = [n for n, path, on in (("energy", "energy", d), ("color", "color", d), ("location", "location", o), ("rotation_deg", TURNS_BY.get(o.rotation_mode, "rotation_euler"), o))
             if n in args and any(f.data_path == path for f in _fcurves(on))]
    if keyed:
        out["keyed"] = f"{', '.join(keyed)} of {o.name} is animated, so the next frame change puts it back on its keys. Change them with edit_keys"
    return out


def op_add_light(args):
    """A light that exists is changed, never reset or doubled, unless another kind is asked for."""
    name = _name(args)
    old = bpy.data.objects.get(name)
    here = old is not None and old.type == "LIGHT" and old.name in _scene().objects
    if here and args.get("kind", old.data.type.lower()) == old.data.type.lower():
        return _change_light(old, args)
    if "kind" not in args:
        lights = [o.name for o in _scene().objects if o.type == "LIGHT"]
        raise OpError(f"there is no light called {name}. Lights here: {', '.join(lights[:12]) or 'none'}. To add one, give its kind: {', '.join(LIGHTS)}")
    kind = _choice(args, "kind", None, LIGHTS)
    data = bpy.data.lights.new(name, kind.upper())
    data.energy = _num(args, "energy", 3.0 if kind == "sun" else 500.0, 0, 1e6)
    data.color = _vec(args, "color", [1, 1, 1], 0, 1)
    o = bpy.data.objects.new(name, data)
    _scene().collection.objects.link(o)
    o.location = _vec(args, "location", [4, -4, 6])
    o.rotation_euler = [math.radians(a) for a in _vec(args, "rotation_deg", [45, 0, 45], -3600, 3600)]
    out = {"name": o.name, "energy": data.energy}
    if here:
        out["note"] = (f"{name} is a {old.data.type.lower()} light and stays as it was, so this is a second light called {o.name}. "
                       f"To turn {name} itself into a {kind}, delete {o.name} and use set_props with target lights/{old.data.name} and props {{\"type\": \"{kind.upper()}\"}}")
    elif old is not None:
        out["note"] = f"{name} was taken by something else, so this light is called {o.name}"
    return out


def _look_at(cam, target):
    from mathutils import Vector
    direction = Vector(target) - cam.location
    _set_turn(cam, direction.to_track_quat("-Z", "Y").to_euler())


def _changes(before, after):
    """What an edit changed, as {setting: [from, to]}."""
    def same(a, b):
        if isinstance(a, (list, tuple)):
            return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
        return abs(a - b) <= 1e-5 * max(1, abs(a)) if isinstance(a, float) else a == b

    def tidy(v):
        return [tidy(x) for x in v] if isinstance(v, (list, tuple)) else round(v, 5) if isinstance(v, float) else v
    return {k: [tidy(before[k]), tidy(after[k])] for k in after if not same(before[k], after[k])}


def _camera_state(cam):
    bpy.context.view_layer.update()
    d = cam.data
    return {"projection": "orthographic" if d.type == "ORTHO" else d.type.lower().replace("persp", "perspective").replace("pano", "panoramic"),
            "location": list(cam.matrix_world.translation), "rotation_deg": [math.degrees(a) for a in cam.matrix_world.to_euler()],
            "lens_mm": d.lens, "ortho_scale": d.ortho_scale}


def op_set_camera(args):
    """Defaults are for a camera this call makes. On one that exists, what is not given stays."""
    scene = _scene()
    cam = scene.camera
    new = cam is None
    proj = _choice(args, "projection", "perspective" if new else None, ("perspective", "orthographic")) if new or "projection" in args else None
    lens = _num(args, "lens_mm", 50, 1, 5000) if new or "lens_mm" in args else None
    width = _num(args, "ortho_scale", 4.0, 0.01, 10000) if new or "ortho_scale" in args else None
    place = _vec(args, "location", [6, -6, 4]) if new or "location" in args else None
    target = _vec(args, "target", [0, 0, 0.5]) if new or "target" in args else None
    if new:
        cam = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
        scene.collection.objects.link(cam)
        scene.camera = cam
        cam.data.clip_end = 10000
    elif not args:
        raise OpError("give at least one of projection, location, target, lens_mm, ortho_scale")
    was, pose, lens_was = _camera_state(cam), _pose_of(cam), (cam.data.type, cam.data.lens, cam.data.ortho_scale)
    if proj:
        cam.data.type = "ORTHO" if proj == "orthographic" else "PERSP"
    if lens is not None:
        cam.data.lens = lens
    if width is not None:
        cam.data.ortho_scale = width
    alone = not (cam.parent or cam.constraints or cam.animation_data)
    if place is not None or target is not None:
        if alone:
            if place is not None:
                cam.location = place
            if target is not None:
                _look_at(cam, target)
        else:  # in the world, whatever its parent does
            world = cam.matrix_world.copy()
            if place is not None:
                world.translation = place
            if target is not None:
                turn = (mathutils.Vector(target) - world.translation).to_track_quat("-Z", "Y")
                world = mathutils.Matrix.LocRotScale(world.translation, turn, world.to_scale())
            cam.matrix_world = world
    try:
        _respect_locks(cam, pose)
    except OpError:
        cam.data.type, cam.data.lens, cam.data.ortho_scale = lens_was
        raise
    now = _camera_state(cam)
    out = {"camera": cam.name, "projection": now["projection"]}
    if new:
        return out
    out["changed"] = _changes(was, now)
    if place is not None and (mathutils.Vector(now["location"]) - mathutils.Vector(place)).length > 1e-3:
        out["held"] = f"{', '.join(c.name for c in cam.constraints) or 'something else'} decides where {cam.name} is, so it did not go to {place}"
    from .ops_anim import _fcurves
    keyed = {f.data_path for f in _fcurves(cam)} & {"location" if place is not None else "", TURNS_BY.get(cam.rotation_mode, "rotation_euler") if target is not None else ""}
    if keyed:
        out["keyed"] = f"{cam.name} is animated, so the next frame change puts it back on its keys. Change them with keyframe or edit_keys"
    if place is not None and target is None:
        out["note"] = "it still points the way it did; give target to aim it"
    lens_unused = lens is not None and now["projection"] == "orthographic" or width is not None and now["projection"] != "orthographic"
    if lens_unused:
        out["note"] = f"{cam.name} is {now['projection']}, so {'lens_mm' if lens is not None else 'ortho_scale'} does not show until projection changes"
    return out


def op_set_world(args):
    """Defaults are for a world without a background. On one that has it, what is not given stays."""
    scene = _scene()
    color = _vec(args, "color", [0.05, 0.05, 0.08], 0, 1)
    strength = _num(args, "strength", 1.0, 0, 100)
    world = scene.world or bpy.data.worlds.new("World")
    scene.world = world
    try:
        if not world.use_nodes:
            world.use_nodes = True
    except AttributeError:
        pass
    outs = [n for n in world.node_tree.nodes if n.type == "OUTPUT_WORLD"]
    out_node = next((n for n in outs if n.is_active_output), None) or next(iter(outs), None)
    bg = next((l.from_node for n in ([out_node] if out_node else []) for l in n.inputs[0].links if l.from_node.type == "BACKGROUND"), None) \
        or next((n for n in world.node_tree.nodes if n.type == "BACKGROUND"), None)
    new = bg is None
    if new:
        bg = world.node_tree.nodes.new("ShaderNodeBackground")
        out_node = out_node or world.node_tree.nodes.new("ShaderNodeOutputWorld")
        world.node_tree.links.new(bg.outputs[0], out_node.inputs[0])
    elif not args:
        raise OpError("give color, strength or both")

    def state():
        return {"color": list(bg.inputs["Color"].default_value)[:3], "strength": bg.inputs["Strength"].default_value}
    was = state()
    if new or "color" in args:
        bg.inputs["Color"].default_value = color + [1.0]
    if new or "strength" in args:
        bg.inputs["Strength"].default_value = strength
    out = {"world": world.name}
    if new:
        return out
    out["changed"] = _changes(was, state())
    fed = [k for k, sock in (("color", "Color"), ("strength", "Strength")) if k in args and bg.inputs[sock].is_linked]
    if fed:
        out["held"] = f"{' and '.join(fed)} comes from {bg.inputs[fed[0].capitalize()].links[0].from_node.name} in the world's nodes, so this number does not show. set_world changes plain backgrounds; use sky or node_graph for this one"
    others = [s.name for s in bpy.data.scenes if s.world == world and s != scene]
    if others:
        out["also_changed"] = [f"scene {n}" for n in others]
    return out


def _import_splat(path, ext):
    op = _splat_importers().get(ext)
    if op is None:
        raise OpError(f"this Blender has no Gaussian splat importer for {ext}")
    # PLY auto-detects splats and can succeed with a mesh. Roll back only the new IDs.
    objects = set(bpy.data.objects)
    meshes = set(bpy.data.meshes)
    clouds = set(bpy.data.pointclouds)
    layer = bpy.context.view_layer
    active = layer.objects.active
    selected = {o for o in layer.objects if o.select_get()}
    try:
        result = getattr(bpy.ops.wm, op)(filepath=path)
        added = set(bpy.data.objects) - objects
        if "FINISHED" not in result or len(added) != 1:
            raise OpError(f"{ext} import did not produce a Gaussian splat")
        obj, = added
        if obj.type != "POINTCLOUD" or obj.data.type != "GAUSSIAN_SPLAT" or not obj.data.points:
            raise OpError(f"{ext} file does not contain a Gaussian splat")
        return {"imported": [obj.name]}
    except Exception:
        for ids, before in ((bpy.data.objects, objects), (bpy.data.meshes, meshes), (bpy.data.pointclouds, clouds)):
            for item in set(ids) - before:
                ids.remove(item, do_unlink=True)
        layer.update()  # Drop stale entries for removed objects before restoring selection.
        for o in layer.objects:
            o.select_set(o in selected)
        layer.objects.active = active
        raise


def import_gltf(path):
    """Bring in a glTF model. A file can hold values for the scene itself, and Blender would write them over the open scene's own."""
    scene = _scene()
    had = scene_values(scene)
    off = {"import_scene_extras": False} if "import_scene_extras" in bpy.ops.import_scene.gltf.get_rna_type().properties else {}
    try:
        return bpy.ops.import_scene.gltf(filepath=path, **off)
    finally:
        if not off:  # an older importer has no such choice
            put_scene_values(scene, had)


def scene_values(scene):
    """The custom values of a scene as plain data, to compare and to put back."""
    return {k: v.to_dict() if hasattr(v, "to_dict") else v.to_list() if hasattr(v, "to_list") else v for k, v in scene.items()}


def put_scene_values(scene, had):
    """Make the custom values of a scene what they were. One that did not change is not written."""
    now = scene_values(scene)
    for k in set(now) - set(had):
        del scene[k]
    for k, v in had.items():
        if k not in now or type(now[k]) is not type(v) or now[k] != v:
            scene[k] = v


def op_import_model(args):
    path = _path(args, "path", IMPORT_EXT, must_exist=True)
    ext = os.path.splitext(path)[1].lower()
    if ext == ".spz" or (ext == ".ply" and args.get("as_splat")):
        return _import_splat(path, ext)
    before = set(bpy.data.objects.keys())
    if ext in (".glb", ".gltf"):
        import_gltf(path)
    elif ext == ".obj":
        bpy.ops.wm.obj_import(filepath=path)
    elif ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=path)
    elif ext == ".stl":
        bpy.ops.wm.stl_import(filepath=path)
    elif ext == ".ply":
        bpy.ops.wm.ply_import(filepath=path)
    new = sorted(set(bpy.data.objects.keys()) - before)
    return {"imported": new}


def _render_format(fmt, file_format, media_type="IMAGE"):
    if hasattr(fmt, "media_type"):
        fmt.media_type = media_type
    fmt.file_format = file_format


def _sequencer_strips(scene):
    editor = scene.sequence_editor
    if editor is None:
        return ()
    return editor.strips_all if hasattr(editor, "strips_all") else editor.sequences_all


def _compositor_scene_inputs(scene):
    if not scene.render.use_compositing:
        return
    tree = getattr(scene, "compositing_node_group", None) or getattr(scene, "node_tree", None)
    pending = [tree] if tree else []
    seen = set()
    while pending:
        tree = pending.pop()
        if tree in seen:
            continue
        seen.add(tree)
        for node in tree.nodes:
            if node.mute:
                continue
            if node.type == "R_LAYERS" and node.scene:
                yield node.scene
            elif node.type == "GROUP" and node.node_tree:
                pending.append(node.node_tree)


def _require_render_input_cycles_preferences(scene, use_sequencer, override_strip_engines, across_frames):
    """Scene strips and Render Layers nodes can render with another scene's engine."""
    if _cycles_preferences(required=False) is not None:
        return
    overrides = {scene}
    if override_strip_engines:
        overrides.update(strip.scene for strip in _sequencer_strips(scene) if strip.type == "SCENE")

    for target in _compositor_scene_inputs(scene):
        if target not in overrides and target.render.engine == "CYCLES":
            _cycles_preferences()

    seen = set()
    pending = [scene] if use_sequencer and scene.render.use_sequencer else []
    while pending:
        source = pending.pop()
        if source in seen:
            continue
        seen.add(source)
        for strip in _sequencer_strips(source):
            if strip.type != "SCENE" or strip.scene is None or (strip.mute and not across_frames):
                continue
            target = strip.scene
            sequence_input = (strip.scene_input == "SEQUENCER" if hasattr(strip, "scene_input")
                              else getattr(strip, "use_sequence", False))
            # Sequence input and mute can change at a later render frame.
            if sequence_input or across_frames:
                pending.append(target)
            if (not sequence_input or across_frames) and target not in overrides and target.render.engine == "CYCLES":
                _cycles_preferences()


def _picture_size(args, r):
    """What was asked for, else the scene's own size. One side alone keeps the scene's shape."""
    own = [max(16, int(n * r.resolution_percentage / 100)) for n in (r.resolution_x, r.resolution_y)]
    width, height = (_int(args, k, None, 16, MAX_RES) if k in args else None for k in ("width", "height"))
    if width and not height:
        height = min(MAX_RES, max(16, round(width * own[1] / own[0])))
    elif height and not width:
        width = min(MAX_RES, max(16, round(height * own[0] / own[1])))
    return width or own[0], height or own[1]


# Blender's own number for a scene nobody has set. Minutes per picture on a processor, so it is not taken as a wish.
UNTOUCHED_SAMPLES = 4096


def _render_used(scene):
    """The size and samples of the render that was just set up, for the reply."""
    r, used = scene.render, {}
    used["size"] = [int(n * r.resolution_percentage / 100) for n in (r.resolution_x, r.resolution_y)]
    if r.engine == "CYCLES":
        used["samples"] = scene.cycles.samples
    elif "EEVEE" in r.engine and hasattr(scene.eevee, "taa_render_samples"):
        used["samples"] = scene.eevee.taa_render_samples
    return used


def _configure_render(args, *, use_sequencer=True, override_strip_engines=False, across_frames=False):
    scene = _scene()
    engine = _choice(args, "engine", "cycles", ("cycles", "eevee", "workbench"))
    width, height = _picture_size(args, scene.render)
    device = {"device": "CPU", "backend": "n/a", "gpus": []}
    if engine == "cycles":
        device = setup_device(_choice(args, "device", "auto", ("auto", "gpu", "cpu")))
    else:
        _require_render_input_cycles_preferences(scene, use_sequencer, override_strip_engines, across_frames)
    r = scene.render
    r.resolution_x, r.resolution_y = width, height
    r.resolution_percentage = 100
    comp = getattr(scene, "compositing_node_group", None) if r.use_compositing else None
    alpha_out = bool(args.get("transparent", r.film_transparent)) or bool(comp is not None and comp.get("bgmcp_alpha_out"))
    r.film_transparent = alpha_out or bool(comp is not None and comp.get("bgmcp_film_transparent"))
    _render_format(r.image_settings, "PNG")
    r.image_settings.color_mode = "RGBA" if alpha_out else "RGB"
    if engine == "cycles":
        r.engine = "CYCLES"
        c = scene.cycles
        c.samples = _int(args, "samples", 64 if c.samples == UNTOUCHED_SAMPLES else c.samples, 1, 4096)
        c.use_denoising = bool(args.get("denoise", c.use_denoising))
        if c.use_denoising:
            if hasattr(c, "denoiser"):
                c.denoiser = "OPENIMAGEDENOISE"
            if hasattr(c, "denoising_use_gpu"):
                c.denoising_use_gpu = device["device"] == "GPU"
    elif engine == "eevee":
        eid = _eevee_id()
        if not eid:
            raise OpError("EEVEE is not available in this Blender")
        r.engine = eid
        ee = scene.eevee
        if hasattr(ee, "taa_render_samples"):
            ee.taa_render_samples = _int(args, "samples", ee.taa_render_samples, 1, 4096)
        device = {"device": "GPU", "backend": "EEVEE", "gpus": []}
    else:
        r.engine = "BLENDER_WORKBENCH"
    if "look" in args:
        look = _choice(args, "look", "agx", tuple(LOOKS))
        try:
            scene.view_settings.view_transform = LOOKS[look]
        except TypeError:
            raise OpError(f"this Blender has no {LOOKS[look]} view transform")
    if scene.camera is None:
        op_set_camera({})
    return engine, device


# Color views: "standard" keeps flat 2D colors exact; "agx" is Blender's default.
LOOKS = {"standard": "Standard", "agx": "AgX", "filmic": "Filmic", "neutral": "Khronos PBR Neutral"}


@by_steps
def op_render(args):
    out = _path(args, "output", (".png",))
    scene = _scene()
    with Scope(scene, args.get("isolated"), args) as scope:
        engine, device = _configure_render(args)
        t0 = time.monotonic()
        with staged(out) as part:
            scene.render.filepath = part
            yield {"write_still": True}, {}
            _wrote(part)
        if args.get("isolated") is False:
            scene.render.filepath = out
        result = {"output": out, "engine": engine, **_render_used(scene), "device": device, "seconds": round(time.monotonic() - t0, 3)}
        if args.get("preview"):
            result["preview"] = _write_preview(out, _path(args, "preview", (".png",)), _int(args, "preview_size", 384, 32, 1024))
    if scope.changed:
        result["scene_changed"] = True
    view = scene.view_settings.view_transform
    if "look" in args and LOOKS[args["look"]] != view:
        result["look_note"] = f"Only this picture used the {LOOKS[args['look']]} view. The scene, and so a movie, uses {view}. To change it for good: color_manage"
    return result


def _wrote(part, what="picture"):
    folder = os.path.dirname(part)
    if not os.path.isdir(folder) or not any(e.is_file() and e.stat().st_size for e in os.scandir(folder)):
        why = outputs.trouble(part)
        raise OpError(f"no {what} was written{': ' + why if why else ''}. Any earlier file is unchanged")
    outputs.whole(folder)


def _write_preview(src, dst, size):
    """Downscaled copy of a render, so a model sees it for a fraction of the tokens."""
    img = bpy.data.images.load(src, check_existing=False)
    try:
        w, h = img.size
        k = min(1.0, size / max(w, h, 1))
        nw, nh = max(1, round(w * k)), max(1, round(h * k))
        if (nw, nh) != (w, h):
            img.scale(nw, nh)
        save_image(img, dst)
    except Stopped as e:
        e.kept = f"The picture itself is finished: {src}. Only the small preview of it is missing"
        raise
    finally:
        bpy.data.images.remove(img)
    return dst


def _sprite_framing(scene, objs, frames, excluded):
    # Follow the group, but keep one scale for every pose and viewing angle.
    centers, extent = [], 0.0
    for frame in frames:
        scene.frame_set(frame)
        for o in excluded:
            if not o.hide_render:
                raise OpError(f"animated visibility makes excluded object {o.name!r} visible at frame {frame}")
        st = _mesh_stats(objs, bounds_only=True)
        lo, hi = st["bounds_min"], st["bounds_max"]
        centers.append(mathutils.Vector([(a + b) / 2 for a, b in zip(lo, hi)]))
        extent = max(extent, math.dist(lo, hi))
    return centers, extent or 1.0


def op_render_sprites(args):
    """Render an object from 1, 4 or 8 directions over a frame range into one atlas."""
    out = _path(args, "output", (".png",))
    names = args.get("objects") or None
    objs = _mesh_objects(names)
    if not objs:
        raise OpError("no mesh objects to render")
    ndir = _int(args, "directions", 1, 1, 8)
    if ndir not in DIRECTIONS:
        raise OpError("directions must be 1, 4 or 8")
    size = _int(args, "frame_size", 128, 16, MAX_SPRITE)
    f0 = _int(args, "frame_start", _scene().frame_current, -100000, 100000)
    f1 = _int(args, "frame_end", f0, f0, f0 + 255)
    step = _int(args, "frame_step", 1, 1, 100)
    elevation = math.radians(_num(args, "elevation_deg", 30, 0, 90))
    anim = _name(args, "animation", required=False) or "idle"
    frames = list(range(f0, f1 + 1, step))
    if len(frames) * ndir > 1024:
        raise OpError("too many sprites: frames x directions must be 1024 or fewer")

    margin = _num(args, "margin", 1.1, 1.0, 3.0)
    scene = _scene()
    r = scene.render
    prev_cam, frame, subframe = scene.camera, scene.frame_current, scene.frame_subframe
    cuts = [(m, m.camera) for m in scene.timeline_markers if m.camera]
    # Cycles RNA enum callbacks need preferences even when merely read.
    cycles_settings = getattr(scene, "cycles", None) if _cycles_preferences(required=False) else None
    settings = [
        (r, "engine resolution_x resolution_y resolution_percentage film_transparent filepath use_persistent_data use_sequencer"),
        (r, "pixel_aspect_x pixel_aspect_y use_border use_multiview use_motion_blur"),
        (r.image_settings, "media_type file_format"),
        # Blender 4.2 reapplies the video preset when restoring FFMPEG with audio off.
        (getattr(r, "ffmpeg", None), "format codec video_bitrate minrate maxrate muxrate gopsize buffersize "
                                     "packetsize constant_rate_factor ffmpeg_preset"),
        (r.image_settings, "color_mode color_depth"),
        (scene.view_settings, "view_transform look"),
        (getattr(scene, "eevee", None), "taa_render_samples"),
        (cycles_settings, "device samples use_adaptive_sampling use_denoising denoiser denoising_use_gpu"),
    ]
    saved = [(o, k, getattr(o, k)) for o, keys in settings for k in keys.split() if hasattr(o, k)]
    # A camera of our own: the scene camera may be parented (turntable), keyed or
    # perspective, and the user's shot must not change.
    cam = bpy.data.objects.new(".bgmcp-sprite-cam", bpy.data.cameras.new(".bgmcp-sprite-cam"))
    scene.collection.objects.link(cam)
    # Only the chosen objects go in the sheet: hide every other visible thing
    # for the render and put it back afterwards, even on failure.
    keep = {o.name for o in objs}
    excluded = [o for o in scene.objects if o.type in VISIBLE_TYPES and o.name not in keep]
    hidden = [o for o in excluded if not o.hide_render]
    try:
        # Blender reapplies shot cuts even after frame_set, inside the render.
        for marker, _ in cuts:
            marker.camera = None
        scene.camera = cam
        engine, device = _configure_render(dict(args, width=size, height=size, transparent=True), use_sequencer=False, across_frames=True)
        r.use_persistent_data = True  # reuse the Cycles scene across frames
        r.use_sequencer = False
        r.pixel_aspect_x = r.pixel_aspect_y = 1.0
        r.use_border = r.use_multiview = False
        r.use_motion_blur = False  # the sprite camera tracks poses at the sampled frames only
        for o in hidden:
            o.hide_render = True
        Playback(scene).to(max(frames))
        centers, extent = _sprite_framing(scene, objs, frames, excluded)
        cam.data.type = "ORTHO"
        cam.data.ortho_scale = extent * margin
        dist = extent * 4 + 1
        cam.data.clip_end = max(1000.0, dist * 4)
        with tempfile.TemporaryDirectory(dir=os.path.dirname(out), prefix=".bgmcp-frames-") as tmpdir:
            return _render_sheet(scene, cam, out, tmpdir, frames, ndir, size,
                                 elevation, anim, centers, dist, engine, device)
    finally:
        for o in hidden:
            o.hide_render = False
        for marker, camera in cuts:
            marker.camera = camera
        scene.frame_set(frame, subframe=subframe)
        scene.camera = prev_cam
        data = cam.data
        bpy.data.objects.remove(cam)
        bpy.data.cameras.remove(data)
        for o, k, value in saved:
            if getattr(o, k) != value:
                setattr(o, k, value)


VISIBLE_TYPES = {"MESH", "CURVE", "CURVES", "SURFACE", "META", "FONT", "GREASEPENCIL",
                 "GPENCIL", "VOLUME", "POINTCLOUD"}


def _render_sheet(scene, cam, out, tmpdir, frames, ndir, size, elevation, anim,
                  centers, dist, engine, device):
    import numpy as np

    cols, rows = len(frames), ndir
    atlas = np.zeros((rows * size, cols * size, 4), dtype=np.float32)
    names_out = {}
    t0 = time.monotonic()
    for ri, dname in enumerate(DIRECTIONS[ndir]):
        az = math.radians(-90 + ri * (360 / ndir))  # "s" looks from -Y toward +Y
        offset = dist * mathutils.Vector((math.cos(elevation) * math.cos(az),
                                         math.cos(elevation) * math.sin(az), math.sin(elevation)))
        key = f"{anim}_{dname}"
        names_out[key] = []
        for ci, f in enumerate(frames):
            scene.frame_set(f)
            cam.location = centers[ci] + offset
            _look_at(cam, centers[ci])
            fp = os.path.join(tmpdir, f"{key}_{ci:03d}.png")
            scene.render.filepath = fp
            bpy.ops.render.render(write_still=True)
            img = bpy.data.images.load(fp, check_existing=False)
            try:
                px = np.empty(size * size * 4, dtype=np.float32)
                img.pixels.foreach_get(px)
            finally:
                bpy.data.images.remove(img)
            os.remove(fp)
            px = px.reshape(size, size, 4)  # bottom-up rows, like Blender
            y0 = (rows - 1 - ri) * size  # atlas stored bottom-up too
            atlas[y0:y0 + size, ci * size:(ci + 1) * size] = px
            names_out[key].append({"name": f"{key}_{ci:03d}", "x": ci * size, "y": ri * size,
                                   "w": size, "h": size, "frame": f})
    W, H = cols * size, rows * size
    img = bpy.data.images.new("bgmcp_atlas", W, H, alpha=True, float_buffer=False)
    try:
        img.pixels.foreach_set(atlas.ravel())
        save_image(img, out)
    finally:
        bpy.data.images.remove(img)
    return {
        "output": out, "width": W, "height": H, "frame_size": size,
        "fps": scene.render.fps, "animations": names_out, "engine": engine,
        "device": device, "seconds": round(time.monotonic() - t0, 3),
    }


COLLIDERS = ("none", "convex", "trimesh", "box")


def _uses_normal_map(objs):
    for o in objs:
        for slot in getattr(o, "material_slots", []):
            m = slot.material
            if m and m.use_nodes and any(n.type == "NORMAL_MAP" for n in m.node_tree.nodes):
                return True
    return False


def _gltf_images(tex):
    if tex not in ("AUTO", "WEBP"):
        return {"export_image_format": tex}

    # Blender's WEBP mode requires the extension. Add WebP alongside a core image instead.
    props = bpy.ops.export_scene.gltf.get_rna_type().properties
    options = {"export_image_format": "AUTO"}
    if "export_compressed_images_fallback" in props:
        options["export_compressed_images_fallback"] = True
    elif "export_image_webp_fallback" in props:  # Blender 4.2
        options["export_image_webp_fallback"] = True
    if tex == "AUTO":
        return options

    if "WEBP" not in bpy.types.Image.bl_rna.properties["file_format"].enum_items:
        raise OpError("this Blender build cannot encode WebP images")
    codec = props.get("export_compressed_images_type")
    if ("export_compressed_images_fallback" in options and "export_image_add_compressed_images" in props
            and codec is not None and "WEBP" in codec.enum_items):
        options.update(export_image_add_compressed_images=True, export_compressed_images_type="WEBP")
    elif "export_image_webp_fallback" in options and "export_image_add_webp" in props:
        options["export_image_add_webp"] = True
    else:
        raise OpError("this glTF exporter cannot add WebP with a PNG or JPEG fallback")
    return options


def _posed_skins(objs):
    """Corners of every skinned mesh as it stands now, copies included, in glTF axes.

    The file keeps the rest pose and the bones' motion apart, so its own numbers miss the bend."""
    deps = bpy.context.evaluated_depsgraph_get()
    wanted, out = set(objs), []
    for inst in deps.object_instances:
        o = inst.object.original
        if o.type != "MESH" or not any(m.type == "ARMATURE" and m.object for m in o.modifiers):
            continue
        if o not in wanted and not (inst.is_instance and inst.parent and inst.parent.original in wanted):
            continue
        me = inst.object.to_mesh()
        try:
            co = np.empty(len(me.vertices) * 3, dtype=np.float32)
            me.vertices.foreach_get("co", co)
        finally:
            inst.object.to_mesh_clear()
        if not len(co):
            continue
        m = np.array(inst.matrix_world)
        p = co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]
        lo, hi = p.min(0), p.max(0)
        # Blender is +Z up; glTF is +Y up with +Z forward: (x, y, z) -> (x, z, -y).
        out.append(([lo[0], lo[2], -hi[1]], [hi[0], hi[2], -lo[1]]))
    return {"boxes": out, "frame": _scene().frame_current}


def op_export_gltf(args):
    from . import editable_weather
    out = _path(args, "output", (".glb", ".gltf"))
    names = args.get("objects") or None
    objs = _mesh_objects(names) if names else [o for o in _scene().objects]
    # A skinned mesh needs its armature in the file.
    for o in list(objs):
        for md in getattr(o, "modifiers", []):
            if md.type == "ARMATURE" and md.object is not None and md.object not in objs:
                objs.append(md.object)
    collider = _choice(args, "collider", "none", COLLIDERS)
    anims = bool(args.get("animations", True))
    tex = _choice(args, "texture_format", "AUTO", ("AUTO", "JPEG", "WEBP", "NONE"))
    images = _gltf_images(tex)
    meshes = [o for o in objs if o.type == "MESH"]
    # Engine-neutral hints as glTF node extras: three.js reads them as
    # userData, Bevy as GltfExtras, Godot as node metadata.
    tagged = []
    for o in meshes:
        tagged.append((o, o.get("collider")))
        if collider != "none":
            o["collider"] = collider
    # Game engines get the skeleton, not an animator's control bones beside it.
    controls = any(o.type == "ARMATURE" and any("bgmcp_control" in b for b in o.data.bones) for o in objs)
    # Blender can't select a hidden object, so a named one (a level of detail, say) would be left out without a word.
    hidden = [(o, o.hide_viewport, o.hide_get()) for o in objs if names and (o.hide_viewport or o.hide_get())]
    for o, _, _ in hidden:
        o.hide_viewport = False
        o.hide_set(False)
    try:
        _select_only(objs)
        with editable_weather.dry() as weather:
            bpy.ops.export_scene.gltf(
                filepath=out,
                export_format="GLB" if out.lower().endswith(".glb") else "GLTF_SEPARATE",
                use_selection=bool(names),
                export_apply=True,
                export_yup=True,
                export_cameras=bool(args.get("cameras", False)),
                export_lights=bool(args.get("lights", False)),
                export_animations=anims,
                export_anim_single_armature=not any("bgmcp_agent" in o for o in objs),  # a crowd character brings only its own path
                export_extras=True,
                export_def_bones=controls,
                **images,
                export_keep_originals=False,
                export_texture_dir="",
                export_draco_mesh_compression_enable=False,
                # Normal-mapped meshes ship tangents so every engine shades them alike.
                export_tangents=_uses_normal_map(objs),
            )
    finally:
        for o, viewport, eye in hidden:
            o.hide_set(eye)
            o.hide_viewport = viewport
        for o, old in tagged:
            if old is None:
                o.pop("collider", None)
            else:
                o["collider"] = old
    doc, textures = _read_export(out)
    emitted = {node.get("name") for node in doc.get("nodes", []) if "mesh" in node}
    names_in = {node.get("name") for node in doc.get("nodes", [])}
    stats = gltf_measure.measure(out, doc, _posed_skins(objs) if doc.get("skins") else None)
    keep = {"ARMATURE"} | ({"CAMERA"} if args.get("cameras") else set()) | ({"LIGHT"} if args.get("lights") else set())
    stats["objects"] = [o.name for o in objs if o.name in emitted or o.type in keep
                        or (o.instance_type == "COLLECTION" and o.instance_collection and o.name in names_in)]
    stats["textures"] = textures
    stats["materials"] = len(doc.get("materials", []))
    # The parts of a placed collection are checked too, once each, however many copies there are.
    parts = [p for o in objs if o.instance_type == "COLLECTION" and o.instance_collection for p in o.instance_collection.all_objects]
    geometry = [o for o in dict.fromkeys([*objs, *parts]) if o.name in emitted and o.type == "MESH"]
    # Check what was written: evaluated meshes (modifiers applied), as triangles.
    warnings = []
    deps = bpy.context.evaluated_depsgraph_get()
    for o in geometry:
        ev = o.evaluated_get(deps)
        me = ev.to_mesh()
        try:
            warnings += [f"{o.name}: {w}" for w in mesh_health(me)["warnings"]]
        finally:
            ev.to_mesh_clear()
    out_doc = {"output": out, "stats": stats, "collider": collider}
    if args.get("animations", True):
        loose = [o.name for o in objs if o.rigid_body and o.rigid_body.type == "ACTIVE" and not o.rigid_body.kinematic
                 or any(m.type in {"CLOTH", "SOFT_BODY"} for m in o.modifiers)]
        if loose:
            warnings.append(f"{', '.join(loose[:10])}: moved by physics, which glTF cannot hold, so it stands still in this file. "
                            "Turn it into keys with sim_to_keys, then export again")
    if weather:
        warnings.append(editable_weather.LEFT_OUT.format(" and ".join(weather), "glTF"))
    if warnings:
        out_doc["warnings"] = warnings
    return out_doc


def op_keyframe(args):
    """Key an object's transform at a frame (for glTF animation clips and sprite frames)."""
    o = _obj(_name(args))
    frame = _int(args, "frame", 1, 0, 100000)
    keyed, paths = [], set()
    before = {}
    moving = {f.data_path for f in _fcurves(o.animation_data)} if o.animation_data and o.animation_data.action else set()
    was, turn = _pose_of(o), TURNS_BY.get(o.rotation_mode, "rotation_euler")
    if turn != "rotation_euler" and "rotation_deg" in args and turn not in moving:
        angles = tuple(_turn(o))
        o.rotation_mode, o.rotation_euler, turn = "XYZ", angles, "rotation_euler"  # angles can hold a full turn, quaternions can't
    every = (("location", "location"), ("rotation_deg", turn), ("scale", "scale"))
    for key, path in every:
        curves = {f.array_index: f for f in _fcurves(o.animation_data) if f.data_path == path} if key in args and o.animation_data and o.animation_data.action else {}
        if curves:  # where its motion had it at this frame
            v = [curves[i].evaluate(frame) if i in curves else a for i, a in enumerate(getattr(o, path))]
            if path == "rotation_quaternion":
                v = mathutils.Quaternion(v).normalized().to_euler("XYZ")
            elif path == "rotation_axis_angle":
                v = mathutils.Matrix.Rotation(v[0], 3, v[1:] if any(v[1:]) else (0, 1, 0)).to_euler("XYZ")
            before[key] = [math.degrees(a) for a in v] if key == "rotation_deg" else v
    if any(getattr(o, lock)[i] for _, lock in LOCKS for i in range(3)):
        _apply_transform_args(o, args)
        _respect_locks(o, was)
    for key, path in every:
        if key in args:
            _apply_transform_args(o, {key: args[key]})
            o.keyframe_insert(data_path=path, frame=frame)
            keyed.append(key)
            paths.add(path)
    held = not keyed
    if held:
        # As pressing I in Blender: the pose it has now, on what already moves or else on everything.
        for key, path in [k for k in every if k[1] in moving] or every:
            o.keyframe_insert(data_path=path, frame=frame)
            keyed.append(key)
            paths.add(path)
    interp = _choice(args, "interpolation", "LINEAR", ("LINEAR", "BEZIER", "CONSTANT"))
    ad = o.animation_data
    if ad and ad.action:
        for fc in _fcurves(ad):
            if fc.data_path not in paths:
                continue  # other motion at this frame keeps its own style
            for kp in fc.keyframe_points:
                if abs(kp.co[0] - frame) < 1e-4:
                    kp.interpolation = interp
    out = {"name": o.name, "frame": frame, "keyed": keyed}
    if before:
        now = _said(_pose_of(o))
        out["changed"] = _changes(before, {k: now[k] for k in before})
    if held:
        out["pose"] = f"no place, turn or size was given, so this keys the pose it has now, at scene frame {_scene().frame_current}"
    others = sorted({round(k.co[0], 3) for f in _fcurves(o.animation_data) if f.data_path in paths for k in f.keyframe_points} - {float(frame)})
    if others:
        out["other_keys"] = others[:40]
        out["note"] = "this key joins the ones at other_keys, which stay. To make motion that exists slower, later or shorter, use edit_keys, after toolsets {\"enable\":[\"edit_keys\"]}"
    return out


def _fcurves(ad):
    """F-curves of an action, for both legacy and layered (Blender 4.4+) actions."""
    act = ad.action
    if hasattr(act, "fcurves") and len(getattr(act, "fcurves", [])):
        return list(act.fcurves)
    out = []
    for layer in getattr(act, "layers", []):
        for strip in layer.strips:
            slot = getattr(ad, "action_slot", None)
            if hasattr(strip, "channelbag") and slot is not None:
                bag = strip.channelbag(slot)
                if bag:
                    out.extend(bag.fcurves)
    return out


def op_set_timeline(args):
    scene = _scene()
    if not args:
        raise OpError("give at least one of frame_start, frame_end, fps, frame")
    # What is not mentioned stays as it is. Only a frame left outside a new range moves, to its start.
    start = _int(args, "frame_start", scene.frame_start, 0, 100000)
    end = _int(args, "frame_end", scene.frame_end, start, start + 10000)
    fps = _int(args, "fps", scene.render.fps, 1, 240)
    frame = _int(args, "frame", start if ("frame_start" in args or "frame_end" in args) and not start <= scene.frame_current <= end else scene.frame_current, -1048574, 1048574)
    was = scene.frame_current
    scene.frame_start, scene.frame_end = start, end
    if "fps" in args:
        scene.render.fps, scene.render.fps_base = fps, 1.0
    scene.frame_set(frame)
    played = Playback(scene).to(frame) if frame != was else None
    out = {"frame_start": start, "frame_end": end, "fps": round(fps / scene.render.fps_base, 3), "frame": scene.frame_current}
    if "frame" not in args and was != frame:
        out["note"] = f"frame {was} is outside the new range, so the scene went to frame {frame}"
    if played is not None:
        out["physics"] = f"played from frame {played} to {frame}, so it is where it should be"
    return out


def save_copy(path, **how):
    """Save a copy without the small picture of the scene that Blender draws first when a window is open. In a big
    scene that picture takes far longer than the save, and the window stands still for it."""
    files = bpy.context.preferences.filepaths
    was, files.file_preview_type = files.file_preview_type, "NONE"
    try:
        bpy.ops.wm.save_as_mainfile(filepath=path, copy=True, **how)
    finally:
        files.file_preview_type = was


def op_save_blend(args):
    out = _path(args, "output", (".blend",))
    save_copy(out, compress=True)
    outputs.note(out)
    return {"output": out}


OPS = {
    "status": op_status,
    "gpu_info": op_gpu_info,
    "reset_scene": op_reset_scene,
    "list_objects": op_list_objects,
    "add_primitive": op_add_primitive,
    "transform": op_transform,
    "delete": op_delete,
    "join": op_join,
    "shade": op_shade,
    "set_material": op_set_material,
    "add_modifier": op_add_modifier,
    "add_light": op_add_light,
    "set_camera": op_set_camera,
    "set_world": op_set_world,
    "import_model": op_import_model,
    "render": op_render,
    "render_sprites": op_render_sprites,
    "export_gltf": op_export_gltf,
    "save_blend": op_save_blend,
    "keyframe": op_keyframe,
    "set_timeline": op_set_timeline,
    "which_one": op_which_one,
}

from . import ops_anim, ops_back, ops_brush, ops_brush_canvas, ops_brush_shape, ops_check, ops_color, ops_editorial, ops_cutout, ops_gp, ops_handoff, ops_impossible, ops_interchange, ops_micro, ops_model, ops_render, ops_rna, ops_sculpt, ops_session, ops_studio, ops_surface, ops_style, ops_subtitles, ops_track, ops_upgrade, ops_uv, ops_vfx, ops_video, ops_worlds, standing  # noqa: E402  (they need the helpers above)

OPS.update(ops_brush.OPS)
OPS.update(ops_brush_canvas.OPS)
OPS.update(ops_brush_shape.OPS)
OPS.update(ops_check.OPS)
OPS.update(ops_gp.OPS)
OPS.update(ops_sculpt.OPS)
OPS.update(ops_rna.OPS)
OPS.update(ops_anim.OPS)
OPS.update(ops_model.OPS)
OPS.update(ops_uv.OPS)
OPS.update(ops_render.OPS)
OPS.update(ops_vfx.OPS)
OPS.update(ops_track.OPS)
OPS.update(ops_cutout.OPS)
OPS.update(ops_video.OPS)
OPS.update(ops_editorial.OPS)
OPS.update(ops_subtitles.OPS)
OPS.update(ops_handoff.OPS)
OPS.update(ops_impossible.OPS)
OPS.update(ops_interchange.OPS)
OPS.update(ops_color.OPS)
OPS.update(ops_session.OPS)
OPS.update(ops_back.OPS)
OPS.update(ops_studio.OPS)
OPS.update(ops_upgrade.OPS)

from . import ops_drive, ops_face, ops_gaze, ops_human, ops_motion, ops_rig  # noqa: E402

OPS.update(ops_motion.OPS)
OPS.update(ops_face.OPS)

from . import ops_creature, ops_crowd  # noqa: E402

OPS.update({**ops_creature.OPS, **ops_crowd.OPS})
OPS.update(ops_worlds.OPS)
OPS["export_gltf"] = standing.with_plants(op_export_gltf, ops_worlds._layer_arrays, _read_export)

from . import ops_editable  # noqa: E402
from . import ops_exact  # noqa: E402
from . import ops_look  # noqa: E402

OPS.update(ops_editable.OPS)
OPS.update(ops_look.OPS)
OPS.update(ops_exact.OPS)

from . import ops_water  # noqa: E402  before buildings, so that a list of them reads the water first

from . import ops_building  # noqa: E402
from . import ops_caves  # noqa: E402,F401  before roads, which may run up to a cave
from . import ops_routes  # noqa: E402,F401  last of the lists, because a route goes round everything the others make
from . import ops_traffic  # noqa: E402,F401  after the roads it runs on
from . import ops_people  # noqa: E402,F401  after the cars they look out for
from . import ops_ecology  # noqa: E402,F401
from . import ops_scans  # noqa: E402,F401
from . import ops_views  # noqa: E402
from . import ops_fauna  # noqa: E402,F401  after everything that stands still, because animals keep clear of all of it

OPS.update(ops_building.OPS)
OPS.update(ops_water.OPS)
OPS.update(ops_views.OPS)

from . import ops_kits, ops_sketch  # noqa: E402  after every list a world plan can hold

OPS.update({**ops_kits.OPS, **ops_sketch.OPS})

from . import ops_space  # noqa: E402

OPS.update(ops_space.OPS)

from . import ops_framing, ops_layout, ops_review, ops_tree  # noqa: E402

for _m in (ops_tree, ops_layout, ops_framing, ops_review):
    OPS.update(_m.OPS)
OPS.update(ops_surface.OPS)

from . import ops_destruct  # noqa: E402

OPS.update(ops_destruct.OPS)
OPS.update(ops_micro.OPS)
OPS.update(ops_human.OPS)
OPS.update(ops_gaze.OPS)

from . import ops_fluids, ops_fluidsim  # noqa: E402

OPS.update(ops_fluids.OPS)
OPS.update(ops_fluidsim.OPS)
OPS.update(ops_style.OPS)

from . import ops_matter  # noqa: E402

OPS.update(ops_matter.OPS)

from . import ops_vehicle  # noqa: E402

OPS.update(ops_vehicle.OPS)

from . import ops_dragon, ops_mountains, ops_shots, ops_spray  # noqa: E402

for _m in (ops_dragon, ops_mountains, ops_shots, ops_spray):
    OPS.update(_m.OPS)

from . import ops_budget, ops_copies, ops_garment, ops_keys, ops_lost, ops_marks, ops_picture, ops_signal  # noqa: E402

for _m in (ops_budget, ops_copies, ops_garment, ops_keys, ops_lost, ops_marks, ops_picture, ops_signal):
    OPS.update(_m.OPS)
OPS.update(ops_drive.OPS)
OPS.update(ops_rig.OPS)
