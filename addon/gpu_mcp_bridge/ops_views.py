"""Pictures an ordinary camera does not make: plans to scale, round views, fisheye, and pictures for two eyes.

Each is taken with a camera of its own that is gone afterwards, so nothing in the scene changes. The reply says how the
picture was projected and where asked places are in it, worked out by view_math and not read from the picture."""

import json
import math
import os
import tempfile
import time

import bpy
import mathutils
import numpy as np

from . import view_math as V
from .ops import BOUNDED_TYPES, OpError, _choice, _configure_render, _int, _mesh_stats, _num, _obj, _path, _render_used, _scene, _vec, _write_preview, by_steps
from .ops_handoff import _Saved
from .ops_interchange import _bundled
from .outputs import STAGE, commit, trouble, whole
from .render_scope import Scope

LEAST, MOST = 16, 8192  # pixels on one side of one picture
SHEET = 100_000_000  # pixels of all of it
NAME = ".bgmcp-view"
KINDS = ("plan", "panorama", "fisheye", "stereo", "stereo_panorama")
OWN = {  # settings that only mean something for some kinds
    "from": ("plan",), "objects": ("plan",), "center": ("plan",), "size": ("plan",), "cut": ("plan",), "px_per_m": ("plan",), "scale": ("plan",), "dpi": ("plan",), "light": ("plan",),
    "fov_deg": ("fisheye",), "lens": ("fisheye",), "longitude": ("panorama", "stereo_panorama"), "latitude": ("panorama", "stereo_panorama"),
    "level": ("panorama", "fisheye", "stereo_panorama"), "camera": KINDS[1:], "at": KINDS[1:], "look_at": KINDS[1:],
    "eyes": KINDS[3:], "eye_distance": KINDS[3:], "screen_distance": KINDS[3:], "layout": KINDS[3:], "merge_poles": ("stereo_panorama",),
}
EVEN = 0.35  # light from all around on a drawing


def _place(v, what):
    """A place: the middle of an object, or three numbers."""
    if isinstance(v, str):
        o = _obj(v)
        if o.type != "MESH" and o.type not in BOUNDED_TYPES:
            return np.array(o.matrix_world.translation, float), o.name
        s = _mesh_stats([o], bounds_only=True)
        return (np.array(s["bounds_min"]) + s["bounds_max"]) / 2, o.name
    p = np.array(_vec({what: v}, what, None, -1e7, 1e7), float)
    return p, [round(float(q), 6) for q in p]


def _side(args, key, default):
    v = args.get(key, default)
    if isinstance(v, bool) or not isinstance(v, int) or not LEAST <= v <= MOST:
        raise OpError(f"{key} must be a whole number from {LEAST} to {MOST}")
    return v


# ---------------------------------------------------------------- what is to be made: each picture with its camera

def _plan(args, scene):
    names = args.get("from") or ["top"]
    if not isinstance(names, list) or any(n not in V.SIDES for n in names) or len(set(names)) != len(names):
        raise OpError(f"from lists views once each: {', '.join(V.SIDES)}")
    cut = _num(args, "cut", 0, -1e6, 1e6) if args.get("cut") is not None else None
    if cut is not None and len(names) > 1:
        raise OpError("cut goes with one view, because it is a height for top and a distance for the others. Make one picture for each")
    drawn = [o for o in scene.objects if (o.type == "MESH" or o.type in BOUNDED_TYPES) and not o.hide_render]
    if (args.get("center") is None) != (args.get("size") is None):
        raise OpError("center and size go together: the middle and the [x, y, z] size of the box to show")
    if args.get("center") is not None:
        mid, box = np.array(_vec(args, "center", None, -1e6, 1e6)), np.array(_vec(args, "size", None, 0.001, 1e6))
    else:
        some = [_obj(n) for n in args["objects"]] if args.get("objects") else drawn
        if not some:
            raise OpError("there is nothing to draw. Give center and size, or objects")
        s = _mesh_stats(some, bounds_only=True)
        lo, hi = np.array(s["bounds_min"]), np.array(s["bounds_max"])
        mid, box = (lo + hi) / 2, np.maximum((hi - lo) * 1.1, 0.01)
    dpi = _num(args, "dpi", 300, 30, 2400)
    ways = [k for k in ("scale", "px_per_m", "width") if args.get(k) is not None]
    if len(ways) > 1 or "height" in args:
        raise OpError("give one of scale, px_per_m or width; the rest follows from the size of what is shown")
    one, _ = V.sheet(names, box, 1e4, 0)
    across = V.sheet(names, box, 1e4, 0)[1][0] / 1e4
    if args.get("scale") is not None:
        ppm = dpi / 0.0254 / _num(args, "scale", 100, 0.001, 1e7)
    elif args.get("px_per_m") is not None:
        ppm = _num(args, "px_per_m", 100, 1e-5, 1e6)
    else:
        ppm = _side(args, "width", 1600) / across
    gap = round(0.04 * max(max(q[2:]) for q in one.values()) / 1e4 * ppm)
    rects, whole = V.sheet(names, box, ppm, gap, LEAST)
    worst = max(max(max(q[2:]) for q in rects.values()) / MOST, math.sqrt(whole[0] * whole[1] / SHEET))
    if worst > 1:
        least = dpi / 0.0254 / (ppm / worst)
        step = 10 ** max(0, math.floor(math.log10(least)) - 1)
        raise OpError(f"this drawing would be {whole[0]} by {whole[1]} pixels, which is too much for one picture. At {dpi:g} dpi scale 1:{math.ceil(least * 1.01 / step) * step} still fits; or show a smaller part with center and size, or give fewer dpi")
    every = _mesh_stats(drawn, bounds_only=True) if drawn else None
    out = []
    for n in names:
        right, up, ahead = (np.array(v, float) for v in V.SIDES[n])
        k = int(np.argmax(np.abs(ahead)))
        toward = float(ahead[k])
        near, far = float(mid[k] - toward * box[k] / 2), float(mid[k] + toward * box[k] / 2)  # what stands before the box is left out, what is behind it shows
        if every:
            far = max(far, every["bounds_max"][k]) if toward > 0 else min(far, every["bounds_min"][k])
        start = max(1.0, abs(far - near) * 0.01)
        front = cut if cut is not None else near
        at = mid.copy()
        at[k] = front - toward * start
        x, y, w, h = rects[n]
        out.append({"name": n, "rect": [x, y, w, h], "matrix": V.frame(at, right, up), "clip": (start, start + max(abs(far - front), 1.0) * 1.01 + start),
                    "project": lambda p, w=w, h=h: V.flat(p, ppm, w, h), "set": {"type": "ORTHO", "ortho_scale": max(w, h) / ppm},
                    "start": start - 1e-6 * abs(start), "lens": {"projection": "orthographic", "pixels_per_meter": ppm}})
    more = {"px_per_m": ppm, "size_m": [round(float(v), 6) for v in box], "center": [round(float(v), 6) for v in mid]}
    if args.get("scale") is not None:
        more.update(scale=f"1:{args['scale']:g}", dpi=dpi, paper_mm=[round(v / dpi * 25.4, 2) for v in whole])
    return out, whole, more, dpi if args.get("scale") is not None else None


def _base(args, scene, kind):
    """The camera to look from: its place and turn, and its lens when it has one."""
    cam = None
    if args.get("at") is not None:
        if args.get("camera"):
            raise OpError("give camera or at, not both")
        at = np.array(_vec(args, "at", None, -1e7, 1e7), float)
        m = V.frame(at, (1, 0, 0), (0, 0, 1))
    else:
        cam = _obj(args["camera"]) if args.get("camera") else scene.camera
        if cam is None or cam.type != "CAMERA":
            raise OpError("there is no camera to look from. Give at, a place [x, y, z], or name a camera")
        cam = cam.evaluated_get(bpy.context.evaluated_depsgraph_get())
        m = np.array(cam.matrix_world.normalized(), float)
        at = m[:3, 3]
    if args.get("look_at") is not None:
        try:
            m = V.looking(at, _place(args["look_at"], "look_at")[0])
        except ValueError as e:
            raise OpError(str(e)) from None
    return cam, m


def _lens_of(cam, w, h):
    """Focal length and shift of a camera, in pixels of a picture."""
    d = cam.data
    fit = d.sensor_fit if d.sensor_fit != "AUTO" else "HORIZONTAL" if w >= h else "VERTICAL"
    long = w if fit == "HORIZONTAL" else h
    sensor = d.sensor_height if d.sensor_fit == "VERTICAL" else d.sensor_width
    return d.lens / sensor * long, (d.shift_x * long, d.shift_y * long)


def _hit(scene, m):
    """How far away the thing in the middle of the picture is."""
    ahead = -m[:3, 2]
    ok, at, *_ = scene.ray_cast(bpy.context.evaluated_depsgraph_get(), mathutils.Vector(m[:3, 3] + ahead * 0.01), mathutils.Vector(ahead))
    return float(np.dot(np.array(at) - m[:3, 3], ahead)) if ok else None


def _round(args, scene, kind):
    cam, m = _base(args, scene, kind)
    if args.get("level", kind != "fisheye") and kind != "stereo":
        m = V.level(m)
    two, more, notes = kind.startswith("stereo"), {}, []
    if two:
        how = _choice(args, "eyes", "offaxis" if kind == "stereo" else "parallel", ("offaxis", "parallel", "toe") if kind == "stereo" else ("offaxis", "parallel"))
        apart = _num(args, "eye_distance", 0.065, 1e-6, 1000)
        screen = _num(args, "screen_distance", 10, 0.001, 1e6) if args.get("screen_distance") is not None else _hit(scene, m) or 10.0
        layout = _choice(args, "layout", "side_by_side" if kind == "stereo" else "top_bottom", ("side_by_side", "cross_eyed", "top_bottom", "anaglyph"))
        more = {"eyes": how, "eye_distance": round(apart, 9), "layout": layout}
        if how != "parallel":
            more["screen_distance"] = round(screen, 6)
    if kind == "stereo":
        if cam is not None and cam.data.type != "PERSP":
            raise OpError(f"{cam.name} is {'panoramic' if cam.data.type == 'PANO' else 'not a perspective camera'}, and stereo needs a perspective one. For a round view use kind stereo_panorama")
        r = scene.render
        shape = r.resolution_y * r.pixel_aspect_y / (r.resolution_x * r.pixel_aspect_x)
        w = _side(args, "width", min(MOST, max(16, r.resolution_x)))
        h = _side(args, "height", min(MOST, max(16, round(w * shape))))
        lens = {"lens": 50.0, "sensor_width": 36.0, "sensor_height": 24.0, "sensor_fit": "AUTO", "shift_x": 0.0, "shift_y": 0.0}
        if cam is not None:
            lens = {k: getattr(cam.data, k) for k in lens}
            f, shift = _lens_of(cam, w, h)
            if lens["sensor_fit"] == "VERTICAL":
                lens["sensor_width"] = lens["sensor_height"]  # Blender moves the eyes by the width of the sensor even when the height counts
        else:
            f, shift = 50 / 36 * max(w, h), (0.0, 0.0)
        put = {"type": "PERSP", **lens}
        project = lambda p, eye: V.lens(p, f, shift, w, h, eye, screen, how)
        says = {"projection": "perspective", "focal_pixels": f, "shift_pixels": list(shift)}
        if how == "offaxis":
            more["far_shift_percent"] = round(100 * apart / screen * f / w, 4)
            if more["far_shift_percent"] > 3:
                notes.append(f"far things lie {more['far_shift_percent']:.1f}% of the width apart, and eyes tire above about 3%. Make eye_distance smaller or screen_distance larger")
        elif how == "toe":
            notes.append("eyes that turn inwards (toe) see the edges at different heights, which tires; offaxis does not")
    elif kind == "fisheye":
        w = h = _side(args, "width", 1024)
        if args.get("height", w) != w:
            raise OpError("a fisheye picture is round, so it is as high as it is wide: give width only")
        fov, own = math.radians(_num(args, "fov_deg", 180, 10, 360)), _choice(args, "lens", "equidistant", ("equidistant", "equisolid"))
        put = {"type": "PANO", "panorama_type": f"FISHEYE_{own.upper()}", "fisheye_fov": fov, "sensor_width": 36.0, "sensor_fit": "AUTO", "shift_x": 0.0, "shift_y": 0.0}
        says = {"projection": f"{own} fisheye", "fov_deg": round(math.degrees(fov), 6)}
        if own == "equisolid":
            put["fisheye_lens"] = 36 / (4 * math.sin(fov / 4))
            says["pixels_times_sine_of_half_the_angle"] = w / 2 / math.sin(fov / 4)
        else:
            says["pixels_per_radian"] = w / fov
        project = lambda p, eye: V.fisheye(p, own, fov, w)
    else:
        a, b = _vec(args, "longitude", [-180, 180], -180, 180, n=2)
        c, d = _vec(args, "latitude", [-90, 90], -90, 90, n=2)
        if b - a < 1 or d - c < 1:
            raise OpError("longitude and latitude go from the smaller to the larger number, at least 1 degree")
        w = _side(args, "width", 2048)
        h = _side(args, "height", max(16, round(w * (d - c) / (b - a))))
        span = [math.radians(v) for v in (a, b, c, d)]
        put = {"type": "PANO", "panorama_type": "EQUIRECTANGULAR", "longitude_min": span[0], "longitude_max": span[1], "latitude_min": span[2], "latitude_max": span[3], "shift_x": 0.0, "shift_y": 0.0}
        says = {"projection": "equirectangular", "longitude_deg": [a, b], "latitude_deg": [c, d]}
        poles = two and args.get("merge_poles", True)
        if two:
            says["eyes_meet_between_deg"] = [round(math.degrees(v), 3) for v in V.POLES] if poles else None
            put["poles"] = poles
        project = lambda p, eye: V.panorama(p, span, w, h, eye, screen if two else 1.0, how if two else "parallel", poles)
    clip = (cam.data.clip_start, cam.data.clip_end) if cam is not None else (0.01, 100000.0)
    one = {"matrix": m, "clip": clip, "start": None, "set": put, "lens": says, "focus": cam if kind == "stereo" else None}
    if not two:
        return [{**one, "name": kind, "rect": [0, 0, w, h], "project": lambda p: project(p, 0.0)}], (w, h), more, None, notes
    first = {"side_by_side": {"left": (0, 0), "right": (w, 0)}, "cross_eyed": {"left": (w, 0), "right": (0, 0)}, "top_bottom": {"left": (0, 0), "right": (0, h)}, "anaglyph": {"left": (0, 0), "right": (0, 0)}}[layout]
    put["stereo"] = {"interocular_distance": apart, "convergence_distance": screen, "convergence_mode": how.upper(), "pivot": "CENTER"}
    whole = {"top_bottom": (w, 2 * h), "anaglyph": (w, h)}.get(layout, (2 * w, h))
    return [{**one, "name": e, "rect": [*first[e], w, h], "offset_m": s * apart / 2, "project": lambda p, s=s: project(p, s * apart / 2)} for e, s in (("left", -1), ("right", 1))], whole, more, None, notes


# ---------------------------------------------------------------- taking the pictures

def _read(path, w, h):
    if os.path.isfile(path):
        whole(path)
    f = _bundled("OpenImageIO").ImageInput.open(path) if os.path.isfile(path) else None
    if not f:
        why = trouble(path)
        raise OpError(f"Blender wrote no picture{': ' + why if why else ''}. Any earlier file is unchanged")
    try:
        s = f.spec()
        a = np.asarray(f.read_image("uint8"), np.uint8).reshape(s.height, s.width, s.nchannels)
    finally:
        f.close()
    if a.shape[:2] != (h, w):
        raise OpError(f"Blender made a picture of {a.shape[1]} by {a.shape[0]} pixels instead of {w} by {h}")
    return a


def _write(path, a, dpi):
    oiio = _bundled("OpenImageIO")
    s = oiio.ImageSpec(a.shape[1], a.shape[0], a.shape[2], "uint8")
    s.attribute("oiio:ColorSpace", "sRGB")
    s.attribute("oiio:UnassociatedAlpha", 1)
    if dpi:
        s.attribute("XResolution", float(dpi))
        s.attribute("YResolution", float(dpi))
        s.attribute("ResolutionUnit", "in")
    f = oiio.ImageOutput.create(path)
    if not f or not f.open(path, s) or not f.write_image(a) or not f.close():
        why = trouble(path)
        raise OpError(f"the picture could not be written{': ' + why if why else ''}. Any earlier file is unchanged")
    whole(path)


def _even(sv, scene, made, m):
    """The light of a drawing: from the viewer and a little from the upper left, through walls and roofs, and nothing of the scene's own."""
    for o in scene.objects:
        if o.type == "LIGHT" and not o.hide_render:
            sv.set(o, "hide_render", True)
    d = bpy.data.lights.new(NAME, "SUN")
    made.append((bpy.data.lights, d))
    d.energy, d.use_shadow = 2.2, False
    o = bpy.data.objects.new(NAME, d)
    made.append((bpy.data.objects, o))
    scene.collection.objects.link(o)
    o.matrix_world = mathutils.Matrix(m.tolist()) @ mathutils.Euler((math.radians(-25), math.radians(-20), 0)).to_matrix().to_4x4()
    w = bpy.data.worlds.new(NAME)
    made.append((bpy.data.worlds, w))
    w.use_nodes = True
    w.node_tree.nodes["Background"].inputs[0].default_value = (1, 1, 1, 1)
    w.node_tree.nodes["Background"].inputs[1].default_value = EVEN
    sv.set(scene, "world", w)
    v = scene.view_settings
    v.exposure, v.gamma = 0.0, 1.0


def _take(args, scene, views, folder, two, drawing):
    """Every picture as rows of bytes, and what the renderer used. By steps (ops.by_steps)."""
    sv, made, out = _Saved(), [], []
    try:
        d = bpy.data.cameras.new(NAME)
        made.append((bpy.data.cameras, d))
        cam = bpy.data.objects.new(NAME, d)
        made.append((bpy.data.objects, cam))
        scene.collection.objects.link(cam)
        for mark in [k for k in scene.timeline_markers if k.camera]:
            sv.set(mark, "camera", None)  # a cut to another camera would be made again inside the render
        sv.set(scene, "camera", cam)
        r = scene.render
        if two:
            for k, tail in (("left", "_L"), ("right", "_R")):
                sv.set(r.views[k], "use", True)
                sv.set(r.views[k], "file_suffix", tail)
        lot = views[:1] if two else views
        for n, v in enumerate(lot):
            w, h = v["rect"][2:]
            put = dict(v["set"])
            eyes, poles = put.pop("stereo", None), put.pop("poles", None)
            d.type = put.pop("type")
            for k, value in put.items():
                setattr(d, k, value)
            d.clip_start, d.clip_end = v["clip"]
            focus = v.get("focus")
            if focus is not None and focus.data.dof.use_dof:
                d.dof.use_dof = True
                for k in ("focus_distance", "aperture_fstop", "aperture_blades", "aperture_rotation", "aperture_ratio"):
                    setattr(d.dof, k, getattr(focus.data.dof, k))
                if focus.data.dof.focus_object is not None:
                    d.dof.focus_object = focus.data.dof.focus_object.original
                    d.dof.focus_subtarget = focus.data.dof.focus_subtarget
            cam.matrix_world = mathutils.Matrix(v["matrix"].tolist())
            if drawing:
                while made[2:]:
                    store, x = made.pop()
                    if store is bpy.data.worlds:
                        scene.world = None
                    store.remove(x)
                _even(sv, scene, made, v["matrix"])
            r.use_border = r.use_sequencer = r.use_compositing = r.use_motion_blur = False  # first, because a compositor changes what is set up next
            engine, device = _configure_render({**args, "width": min(w, 4096), "height": min(h, 4096), "transparent": True if drawing or args.get("transparent") else args.get("transparent", r.film_transparent)}, use_sequencer=False)
            r.resolution_x, r.resolution_y, r.pixel_aspect_x, r.pixel_aspect_y = w, h, 1.0, 1.0
            r.use_file_extension = True
            r.image_settings.color_depth = "8"
            r.use_multiview = two
            if two:
                r.views_format = "STEREO_3D"
                r.image_settings.views_format = "INDIVIDUAL"
                for k, value in eyes.items():
                    setattr(d.stereo, k, value)
                d.stereo.use_spherical_stereo = d.type == "PANO"
                if poles is not None:
                    d.stereo.use_pole_merge = poles
                    d.stereo.pole_merge_angle_from, d.stereo.pole_merge_angle_to = V.POLES
            r.filepath = os.path.join(folder, f"{n}.png")
            yield {"write_still": True}, {"at": n + 1, "of": len(lot)}
            out += [_read(os.path.join(folder, f"{n}{tail}.png"), w, h) for tail in (("_L", "_R") if two else ("",))]
        return out, engine, device, _render_used(scene)
    finally:
        sv.restore()
        for store, x in reversed(made):
            store.remove(x)


def _joined(shots, views, whole, layout, paper):
    if layout == "anaglyph":
        a = shots[0].copy()
        a[..., 1:3] = shots[1][..., 1:3]
        if a.shape[2] == 4:
            a[..., 3] = np.maximum(shots[0][..., 3], shots[1][..., 3])
        return a
    n = max(s.shape[2] for s in shots)
    a = np.zeros((whole[1], whole[0], n), np.uint8)
    for s, v in zip(shots, views):
        x, y, w, h = v["rect"]
        a[y:y + h, x:x + w, :s.shape[2]] = s
    if paper and n == 4:
        k = a[..., 3:].astype(np.uint16)
        a = ((a[..., :3] * k + 255 * (255 - k) + 127) // 255).astype(np.uint8)
    return a


def _found(p, name, v, whole_round):
    """One place in one picture."""
    q = (p - v["matrix"][:3, 3]) @ v["matrix"][:3, :3]
    x, y, w, h = v["rect"]
    u = v["project"](q[None])[0]
    if not np.isfinite(u).all():
        return {"px": None, "inside": False}
    inside = 0 <= u[0] <= w and 0 <= u[1] <= h
    if whole_round:
        inside = inside and math.dist(u, (w / 2, w / 2)) <= w / 2
    row = {"px": [round(float(u[0] + x), 3), round(float(u[1] + y), 3)], "inside": bool(inside)}
    if v["start"] is not None and -q[2] < v["start"]:
        row["cut_away"] = True
    return row


@by_steps
def op_view_render(args):
    out = _path(args, "output", (".png",))
    record = _path(args, "record", (".json",)) if args.get("record") else None
    kind = _choice(args, "kind", None, KINDS)
    for k, kinds in OWN.items():
        if args.get(k) is not None and kind not in kinds:
            raise OpError(f"{k} means nothing for {kind}; it is for {' and '.join(kinds)}")
    if kind == "plan" and args.get("camera"):
        raise OpError("a plan needs no camera; from says which side to look from")
    engine = _choice(args, "engine", "cycles", ("cycles", "eevee", "workbench"))
    if engine == "workbench" and kind not in ("plan", "stereo"):
        raise OpError(f"workbench has no {kind.replace('_', ' ')}: it would draw an ordinary view. Use cycles or eevee")
    if engine == "eevee" and kind == "stereo_panorama":
        raise OpError("eevee makes a round view for both eyes from two fixed places, so depth is wrong to the sides and swapped behind. Use engine cycles")
    scene = _scene()
    bpy.context.view_layer.update()
    notes = []
    if kind == "plan":
        views, whole, more, dpi = _plan(args, scene)
    else:
        views, whole, more, dpi, notes = _round(args, scene, kind)
    if whole[0] * whole[1] > SHEET:
        raise OpError(f"{whole[0]} by {whole[1]} pixels is too much for one picture; give a smaller width")
    asked = args.get("points") or []
    if not isinstance(asked, list) or len(asked) > 64:
        raise OpError("points lists up to 64 names or places")
    places = [_place(p, "points") for p in asked]
    drawing = kind == "plan" and _choice(args, "light", "even", ("even", "scene")) == "even"
    two, layout = kind.startswith("stereo"), more.get("layout")
    if drawing and "look" not in args:
        args = {**args, "look": "standard"}
    if scene.render.use_compositing and getattr(scene, "compositing_node_group", None) is not None:
        notes.append("the scene's compositor is left out, because its effects would show at the edges of every view")
    t0 = time.monotonic()
    with Scope(scene, True, args), tempfile.TemporaryDirectory(dir=os.path.dirname(out), prefix=".bgmcp-frames-") as folder:
        shots, engine, device, used = yield from _take(args, scene, views, folder, two, drawing)
    bpy.context.view_layer.update()
    a = _joined(shots, views, whole, layout, kind == "plan" and not args.get("transparent"))
    rows = []
    for p, name in places:
        got = [_found(p, name, v, kind == "fisheye") for v in views]
        row = {"of": name}
        if two:
            row.update(left=got[0], right=got[1])
            if got[0]["px"] and got[1]["px"]:
                shift = (got[1]["px"][0] - views[1]["rect"][0]) - (got[0]["px"][0] - views[0]["rect"][0])
                w = views[0]["rect"][2]
                if kind == "stereo_panorama" and more.get("eyes") and views[0]["lens"]["longitude_deg"] == [-180, 180]:
                    shift = (shift + w / 2) % w - w / 2
                row["shift_px"] = round(shift, 3)
        elif kind == "plan":
            row["views"] = [{"view": v["name"], **g} for v, g in zip(views, got)]
        else:
            row.update(got[0], distance_m=round(float(np.linalg.norm(p - views[0]["matrix"][:3, 3])), 6))
        rows.append(row)
    result = {"output": out, "kind": kind, "size": list(whole), "engine": engine, "device": device, **{k: v for k, v in used.items() if k != "size"}, **more,
              "views": [{"name": v["name"], "rect": v["rect"], "lens": v["lens"], **({"offset_m": v["offset_m"]} if two else {})} for v in views]}
    if kind == "panorama" and views[0]["lens"]["longitude_deg"] == [-180, 180]:
        result["seam"] = V.seam(a)
    if rows:
        result["points"] = rows
    said = None
    if record:
        said = {k: v for k, v in result.items() if k not in ("output", "device")}
        said.update(file=os.path.basename(out), blender=bpy.app.version_string, frame=scene.frame_current,
                    pixels="from the upper left corner", camera_space="x right, y up, the camera looks along -z",
                    views=[{**row, "camera_to_world": v["matrix"].tolist(), "clip_m": list(v["clip"])} for row, v in zip(result["views"], views)])
        result["record"] = record
    with tempfile.TemporaryDirectory(dir=os.path.dirname(out), prefix=STAGE) as folder:
        moves = [(os.path.join(folder, "picture.png"), out)]
        _write(moves[0][0], a, dpi)
        if said:
            moves.append((os.path.join(folder, "record.json"), record))
            with open(moves[1][0], "w", encoding="utf-8") as f:
                json.dump(said, f, indent=1)
        commit(moves, folder)  # both or neither: an old record beside a new picture would tell wrong places
    if args.get("preview"):
        result["preview"] = _write_preview(out, _path(args, "preview", (".png",)), _int(args, "preview_size", 768, 32, 1024))
    result["seconds"] = round(time.monotonic() - t0, 3)
    if notes:
        result["note"] = ". ".join(notes)
    return result


OPS = {"view_render": op_view_render}
