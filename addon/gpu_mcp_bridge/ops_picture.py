"""Show a picture, numbered frames or a movie on a surface in the scene."""

import os
import re

import bpy

from .ops import OpError, _int, _name, _num, _obj, _path, _scene, _vec
from . import ops as _ops, ops_anim as anim

STILLS = (".png", ".jpg", ".jpeg", ".webp", ".exr", ".tif", ".tiff")
MOVIES = (".mp4", ".mov", ".mkv", ".webm", ".avi")
MAX_FRAMES = 100_000


def _run(path):
    """(first number, how many) of the unbroken run of numbered pictures that starts at path."""
    folder, base = os.path.split(path)
    m = re.match(r"^(.*?)(\d+)(\.[^.]+)$", base)
    if not m:
        raise OpError("play needs numbered pictures, such as shot_0001.png, shot_0002.png: give the first one")
    head, digits, ext = m.groups()
    have = {}
    for f in os.listdir(folder):
        n = re.match(re.escape(head) + r"(\d+)" + re.escape(ext) + "$", f)
        if n and (len(n[1]) == len(digits) or (len(n[1]) > len(digits) and n[1][0] != "0")):
            have[int(n[1])] = f
    first = int(digits)
    count = 0
    root = os.path.realpath(_ops.WORKSPACE) + os.sep
    while first + count in have and count < MAX_FRAMES:
        if not os.path.realpath(os.path.join(folder, have[first + count])).startswith(root):
            raise OpError(f"{have[first + count]} leads outside the workspace")
        count += 1
    after = [n for n in have if n > first + count]
    if after:
        raise OpError(f"frame {first + count} is missing: the pictures run from {first} to {first + count - 1} and start again at {min(after)}. "
                      "Fill the gap, or give frames to stop before it")
    return first, count


def _swap(args):
    """Another file in the place of one picture of an object's material. Mapping, color space and the rest stay."""
    for k in args:
        if k not in ("path", "object", "slot", "replaces"):
            raise OpError(f"{k} does not go with replaces, which only swaps the file and keeps the rest")
    if "object" not in args:
        raise OpError("replaces needs object, the thing whose material has the picture")
    path = _path(args, "path", STILLS, must_exist=True)
    o, old = _obj(_name(args, "object")), _name(args, "replaces")
    slots = list(getattr(o, "material_slots", []))
    if "slot" in args:
        n = _int(args, "slot", 0, 0, 255)
        if n >= len(slots):
            raise OpError(f"{o.name} has {len(slots)} material slots; slots count from 0")
        slots = [slots[n]]
    has = {name for s in slots if s.material for name in _ops._pictures(s.material)}
    if old not in has:
        raise OpError(f"{o.name} has no picture named {old}. " + (f"It has: {', '.join(sorted(has))}" if has else "Its material uses no pictures; leave out replaces to put this one on it"))
    known = set(bpy.data.images)
    img = bpy.data.images.load(path, check_existing=False)
    if not all(img.size):
        for i in set(bpy.data.images) - known:
            bpy.data.images.remove(i)
        raise OpError("Blender cannot read that file as a picture")
    was = bpy.data.images[old]
    img.colorspace_settings.name = was.colorspace_settings.name  # a roughness picture stays numbers, a color stays color
    img.alpha_mode = was.alpha_mode
    out = {"object": o.name, "replaced": old, "picture": img.name, "size": list(img.size), "material": []}
    if tuple(was.size) != tuple(img.size) and was.size[1] and abs(was.size[0] / was.size[1] - img.size[0] / img.size[1]) > 0.01:
        out["note"] = f"the new picture has another shape ({img.size[0]}x{img.size[1]}, it was {was.size[0]}x{was.size[1]}), so it looks stretched where the old one did not"
    done = {}
    for s in slots:
        mat = s.material
        if not mat or old not in _ops._pictures(mat):
            continue
        if mat.name not in done:
            others = _ops._users(lambda x: x != o and any(m.material == mat for m in x.material_slots))
            mine = mat
            if others or mat.library:  # the others keep their picture
                mine = mat.copy()
                mine.name = f"{o.name}_mat"
                out["copied_from"] = mat.name
                if s.link == "DATA" and any(x != o and x.data == o.data for x in bpy.data.objects):
                    s.link = "OBJECT"
            for tree in _own_groups(mine.node_tree):
                for n in tree.nodes:
                    if n.type == "TEX_IMAGE" and n.image == was:
                        n.image = img
            done[mat.name] = mine
        elif s.link == "DATA" and done[mat.name] != mat and any(x != o and x.data == o.data for x in bpy.data.objects):
            s.link = "OBJECT"
        s.material = done[mat.name]
        if s.material.name not in out["material"]:
            out["material"].append(s.material.name)
    return out


def _own_groups(tree):
    """The tree and its groups. A group that is used elsewhere too is copied first, so only this material changes."""
    yield tree
    for n in tree.nodes:
        if n.type == "GROUP" and n.node_tree and any(m.type == "TEX_IMAGE" or m.type == "GROUP" for m in n.node_tree.nodes):
            if n.node_tree.users > 1:
                n.node_tree = n.node_tree.copy()
            yield from _own_groups(n.node_tree)


def op_show_picture(args):
    if "replaces" in args:
        return _swap(args)
    path = _path(args, "path", STILLS + MOVIES, must_exist=True)
    movie = path.lower().endswith(MOVIES)
    play = bool(args.get("play", movie))
    if movie and not play:
        raise OpError("a movie always plays; for one still, use a picture")
    if not play and any(k in args for k in ("start", "frames", "loop")):
        raise OpError("start, frames and loop need play true and numbered pictures, or a movie")
    want = _int(args, "frames", 0, 1, MAX_FRAMES) if "frames" in args else 0
    first, count = 1, 1
    if play and not movie:
        try:
            first, count = _run(path)
        except OpError:
            if not want or not re.search(r"\d+\.[^.]+$", path):
                raise
            first, count = _short_run(path, want)
    start = _int(args, "start", _scene().frame_start, -100_000, 1_000_000)
    glow = _num(args, "glow", 1.0 if play else 0.0, 0, 1000)
    o = None
    if args.get("object") is not None:
        o = _obj(_name(args, "object"))
        if any(k in args for k in ("name", "width", "location", "rotation_deg")):
            raise OpError("name, width, location and rotation_deg are for a new picture; leave them out with object")
        if o.type != "MESH":
            raise OpError(f"{o.name} is not a mesh")
        if not o.data.uv_layers:
            raise OpError(f"{o.name} has no UV map, so the picture has nowhere to lie. Run uv_unwrap first, or leave out object for a new flat picture")
        slot = _int(args, "slot", 0, 0, 255)
        if slot and slot >= len(o.material_slots):
            raise OpError(f"{o.name} has {len(o.material_slots)} material slots; slots count from 0")
    else:
        if "slot" in args:
            raise OpError("slot needs object")
        name = _name(args, "name", required=False) or "Picture"
        if name in bpy.data.objects:
            raise OpError(f"an object named {name} already exists")
        width = _num(args, "width", 1.0, 0.001, 10000)
        loc, rot = _vec(args, "location", [0, 0, 0]), _vec(args, "rotation_deg", [90, 0, 0])

    known = set(bpy.data.images)
    img = bpy.data.images.load(path, check_existing=False)
    try:
        w, h = img.size  # read before it becomes a sequence, which has no size until a frame is shown
        if not w or not h:
            raise OpError("Blender cannot read that file as a picture or movie")
        see_through = not movie and img.channels == 4 and path.lower().endswith((".png", ".webp", ".exr", ".tif", ".tiff"))
        if play and not movie:
            img.source = "SEQUENCE"
        have = img.frame_duration if movie else count
        if want > have:
            raise OpError(f"there are only {have} frames")
        img.colorspace_settings.name = "Linear Rec.709" if path.lower().endswith(".exr") else "sRGB"
    except Exception:
        for i in set(bpy.data.images) - known:
            bpy.data.images.remove(i)
        raise
    count = want or have

    if o is None:
        x, y = width / 2, width * h / w / 2
        me = bpy.data.meshes.new(name)
        me.from_pydata([(-x, -y, 0), (x, -y, 0), (x, y, 0), (-x, y, 0)], [], [(0, 1, 2, 3)])
        me.uv_layers.new(name="UVMap").data.foreach_set("uv", (0, 0, 1, 0, 1, 1, 0, 1))
        o = bpy.data.objects.new(name, me)
        _scene().collection.objects.link(o)
        o.location = loc
        _ops._apply_transform_args(o, {"rotation_deg": rot})
        slot = 0
        size = [round(width, 4), round(2 * y, 4)]
    else:
        size = None

    mat = bpy.data.materials.new(f"{o.name} picture")
    if not mat.node_tree:
        mat.use_nodes = True
    nt = mat.node_tree
    bsdf = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.location = (bsdf.location.x - 320, bsdf.location.y)
    tex.image, tex.extension = img, "EXTEND"
    if play:
        iu = tex.image_user
        iu.frame_duration, iu.frame_start, iu.frame_offset = count, start, first - 1
        iu.use_cyclic, iu.use_auto_refresh = bool(args.get("loop")), True
        if not iu.use_cyclic:
            # Before its start Blender asks for the picture before the first one, which is
            # missing (pink) or a wrong one. Hold the first picture until then.
            for frame, offset in ((start - 1, first), (start, first - 1)):
                iu.frame_offset = offset
                iu.keyframe_insert("frame_offset", frame=frame)
            for f in anim._fcurves(nt, tex.path_from_id("image_user") + ".frame_offset"):
                for k in f.keyframe_points:
                    k.interpolation = "CONSTANT"
    bsdf.inputs["Roughness"].default_value = 0.6
    if glow:  # a screen makes its own light and shows no lamp on it
        bsdf.inputs["Base Color"].default_value = (0, 0, 0, 1)
        nt.links.new(tex.outputs["Color"], bsdf.inputs["Emission Color"])
        bsdf.inputs["Emission Strength"].default_value = glow
    else:
        nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    if see_through:
        nt.links.new(tex.outputs["Alpha"], bsdf.inputs["Alpha"])
    before = None
    if o.material_slots:
        s = o.material_slots[slot]
        before = s.material.name if s.material else None
        if o.data.users > 1:
            s.link = "OBJECT"  # other objects with this mesh keep their look
        s.material = mat
    else:
        o.data.materials.append(None)
        s = o.material_slots[0]
        if o.data.users > 1:
            s.link = "OBJECT"
        s.material = mat
    out = {"object": o.name, "material": mat.name, "kind": "movie" if movie else "frames" if play else "still", "pixels": [w, h], "glow": glow}
    if size:
        out["size"] = size
    if before:
        out["replaced"] = before
    if play:
        out.update(frames=count, plays=[start, start + count - 1], loop=bool(args.get("loop")))
        notes = []
        if movie:
            clip = bpy.data.movieclips.load(path)
            rate = clip.fps
            bpy.data.movieclips.remove(clip)
            now = _scene().render.fps / _scene().render.fps_base
            out["movie_fps"] = round(rate, 3)
            if rate and abs(rate - now) > 0.01:
                notes.append(f"the scene runs at {now:g} frames a second, so the movie plays {now / rate:.2f} times as fast; set_timeline fps {rate:g} plays it at its own speed")
        if not args.get("loop") and start + count - 1 < _scene().frame_end:
            notes.append(f"it holds its last picture after frame {start + count - 1}; loop true repeats it")
        if notes:
            out["note"] = ". ".join(notes)
    return out


def _short_run(path, want):
    folder, base = os.path.split(path)
    head, digits, ext = re.match(r"^(.*?)(\d+)(\.[^.]+)$", base).groups()
    first = int(digits)
    root = os.path.realpath(_ops.WORKSPACE) + os.sep
    for n in range(first, first + want):
        f = os.path.join(folder, f"{head}{n:0{len(digits)}d}{ext}")
        if not os.path.isfile(f) or not os.path.realpath(f).startswith(root):
            raise OpError(f"frame {n} is missing ({os.path.basename(f)})")
    return first, want


OPS = {"show_picture": op_show_picture}
