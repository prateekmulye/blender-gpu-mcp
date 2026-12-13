"""Motion tracking and masking: load footage as a movie clip, detect and track
features (our own numpy tracker, so it works headless), clean weak tracks,
turn a track into a moving empty, solve the camera (Blender's libmv, run
through a borrowed Clip Editor area), and draw masks that can follow tracks. Masks, footage and keying are
composited with the render toolset's compositor (mask, keying, over_clip
effects and a clip source).

Same rules as ops.py: bounded arguments, workspace-only paths, no eval/exec.
"""

import math
import os
import re

import bpy
import mathutils
import numpy as np

from .ops import OpError, _choice, _int, _name, _num, _obj, _path, _scene, _vec

CLIP_EXT = (".png", ".jpg", ".jpeg", ".exr", ".webp", ".tif", ".tiff", ".mp4", ".mov", ".mkv", ".webm", ".avi")
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".exr", ".webp", ".tif", ".tiff")
MAX_TRACKS = 500
MAX_TRACK_FRAMES = 2000
MAX_PIXELS = 4096 * 2160


def _clip(name):
    c = bpy.data.movieclips.get(name)
    if c is None:
        raise OpError(f"no movie clip named {name!r} (clip_load first)")
    return c


def _sequence_files(clip):
    """Sorted files of an image-sequence clip, or an error for videos."""
    path = bpy.path.abspath(clip.filepath)
    if clip.source != "SEQUENCE":
        raise OpError("tracking reads image sequences; render or convert the video to frames first (render_animation frames=...)")
    folder, base = os.path.split(path)
    stem, ext = os.path.splitext(base)
    m = re.match(r"^(.*?)(\d+)$", stem)
    if not m:
        raise OpError("the clip's file name has no frame number")
    prefix = m.group(1)
    pat = re.escape(prefix) + r"(\d+)" + re.escape(ext) + "$"
    files = sorted((int(re.match(pat, f, re.I).group(1)), f) for f in os.listdir(folder) if re.match(pat, f, re.I))
    return [os.path.join(folder, f) for _n, f in files]


def _gray(path):
    img = bpy.data.images.load(path, check_existing=False)
    try:
        w, h = img.size
        if w * h > MAX_PIXELS:
            raise OpError(f"frames over {MAX_PIXELS} pixels are not tracked")
        px = np.empty(w * h * 4, dtype=np.float32)
        img.pixels.foreach_get(px)
    finally:
        bpy.data.images.remove(img)
    px = px.reshape(h, w, 4)
    return 0.299 * px[..., 0] + 0.587 * px[..., 1] + 0.114 * px[..., 2]


def _box(a, r):
    """Box filter of radius r via an integral image (same shape, edges clamped)."""
    p = np.pad(a, r + 1, mode="edge")
    c = p.cumsum(0).cumsum(1)
    k = 2 * r + 1
    s = c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]
    return s[: a.shape[0], : a.shape[1]] / (k * k)


def _corners(g, count, margin, min_dist):
    gy, gx = np.gradient(g)
    sxx, syy, sxy = _box(gx * gx, 2), _box(gy * gy, 2), _box(gx * gy, 2)
    r = sxx * syy - sxy * sxy - 0.05 * (sxx + syy) ** 2
    h, w = g.shape
    r[:margin, :] = r[-margin:, :] = r[:, :margin] = r[:, -margin:] = -np.inf
    peak = np.max(r)
    if not np.isfinite(peak) or peak <= 0:
        return []
    flat = r.ravel()
    k = min(flat.size - 1, count * 40)
    idx = np.argpartition(-flat, k)[:k]
    idx = idx[np.argsort(-flat[idx])]
    picked = []
    for i in idx:
        if flat[i] < 0.01 * peak:
            break
        y, x = divmod(int(i), w)
        if all((x - px) ** 2 + (y - py) ** 2 >= min_dist ** 2 for px, py in picked):
            picked.append((x, y))
            if len(picked) >= count:
                break
    return picked


def _ncc_step(prev, cur, pos, vel, p, s):
    """Track one point from prev to cur. Returns (new pos, correlation) or None."""
    h, w = cur.shape
    hp, hs = p // 2, s // 2
    cx, cy = int(round(pos[0])), int(round(pos[1]))
    if not (hp <= cx < w - hp and hp <= cy < h - hp):
        return None
    t = prev[cy - hp: cy + hp + 1, cx - hp: cx + hp + 1]
    px, py = int(round(pos[0] + vel[0])), int(round(pos[1] + vel[1]))
    x0, y0 = px - hs, py - hs
    if x0 < 0 or y0 < 0 or x0 + s > w or y0 + s > h:
        return None
    sw = cur[y0: y0 + s, x0: x0 + s]
    win = np.lib.stride_tricks.sliding_window_view(sw, (p, p))
    n = win.shape[0]
    W = win.reshape(n * n, p * p)
    W = W - W.mean(1, keepdims=True)
    tt = (t - t.mean()).ravel()
    tn = np.linalg.norm(tt)
    if tn < 1e-6:
        return None
    ncc = (W @ tt) / (np.linalg.norm(W, axis=1) * tn + 1e-9)
    ncc = ncc.reshape(n, n)
    iy, ix = np.unravel_index(int(np.argmax(ncc)), ncc.shape)
    best = float(ncc[iy, ix])

    def sub(a, b, c):
        d = a - 2 * b + c
        return 0.0 if abs(d) < 1e-9 else 0.5 * (a - c) / d

    dx = sub(ncc[iy, ix - 1], ncc[iy, ix], ncc[iy, ix + 1]) if 0 < ix < n - 1 else 0.0
    dy = sub(ncc[iy - 1, ix], ncc[iy, ix], ncc[iy + 1, ix]) if 0 < iy < n - 1 else 0.0
    return (x0 + ix + hp + dx, y0 + iy + hp + dy), best


# ------------------------------------------------------------- clips

def op_clip_load(args):
    path = _path(args, "path", CLIP_EXT, must_exist=True)
    name = _name(args, "name", required=False)
    if name and bpy.data.movieclips.get(name):
        raise OpError(f"a movie clip named {name!r} exists")
    start = _int(args, "start_frame", 1, 0, 1048574)
    c = bpy.data.movieclips.load(path, check_existing=False)
    if name:
        c.name = name
    c.frame_start = start
    fps = _int(args, "fps", 24, 1, 240) if "fps" in args else None  # MovieClip.fps is read-only: the scene takes it
    if args.get("set_scene", True):
        sc = _scene()
        sc.frame_start, sc.frame_end = start, start + c.frame_duration - 1
        sc.render.resolution_x, sc.render.resolution_y = c.size[0], c.size[1]
        sc.render.resolution_percentage = 100
        sc.active_clip = c
        if fps:
            sc.render.fps, sc.render.fps_base = fps, 1.0
    return {"clip": c.name, "source": c.source.lower(), "frames": c.frame_duration, "size": list(c.size),
            "start_frame": c.frame_start}


def op_track_features(args):
    c = _clip(_name(args, "clip"))
    files = _sequence_files(c)
    a, b = _vec(args, "frames", [1, len(files)], 1, len(files), n=2)
    a, b = int(a), int(b)
    if b <= a or b - a + 1 > MAX_TRACK_FRAMES:
        raise OpError(f"frames must be [start, end] clip frames, end after start, at most {MAX_TRACK_FRAMES}")
    p = _int(args, "pattern_size", 21, 7, 63) | 1
    s = _int(args, "search_size", 71, 15, 255) | 1
    if s <= p + 2:
        raise OpError("search_size must be larger than pattern_size")
    min_corr = _num(args, "min_correlation", 0.8, 0, 1)
    pts = args.get("points")
    count = _int(args, "count", 32, 1, MAX_TRACKS)
    prefix = _name(args, "prefix", required=False) or "Track"
    first = _gray(files[a - 1])
    h, w = first.shape
    margin = s // 2 + 1
    if pts is not None:
        if not isinstance(pts, list) or not 1 <= len(pts) <= MAX_TRACKS:
            raise OpError(f"points must list 1 to {MAX_TRACKS} [u, v] positions (0-1, from bottom left)")
        seeds = [tuple(x * dim - 0.5 for x, dim in zip(_vec({"p": q}, "p", None, 0, 1, n=2), (w, h))) for q in pts]
    else:
        seeds = _corners(first, count, margin, max(p, min(w, h) // 25))
        if not seeds:
            raise OpError("no trackable features found (flat footage?)")
    tracks = [{"pos": (float(x), float(y)), "vel": (0.0, 0.0), "path": {a: (float(x), float(y))}, "corr": [], "alive": True} for x, y in seeds]
    prev = first
    for f in range(a + 1, b + 1):
        cur = _gray(files[f - 1])
        if cur.shape != (h, w):
            raise OpError(f"frame {f} has a different size")
        for t in tracks:
            if not t["alive"]:
                continue
            r = _ncc_step(prev, cur, t["pos"], t["vel"], p, s)
            if r is None or r[1] < min_corr:
                t["alive"] = False
                continue
            (nx, ny), corr = r
            t["vel"] = (nx - t["pos"][0], ny - t["pos"][1])
            t["pos"] = (nx, ny)
            t["path"][f] = (nx, ny)
            t["corr"].append(corr)
        prev = cur
    tr = c.tracking
    made = []
    existing = {t.name for t in tr.tracks}
    for i, t in enumerate(tracks):
        name = f"{prefix}.{i:03d}"
        while name in existing:
            name += "_"
        existing.add(name)
        mt = tr.tracks.new(name=name, frame=a)
        frames = sorted(t["path"])
        for f in frames:
            x, y = t["path"][f]
            co = ((x + 0.5) / w, (y + 0.5) / h)
            m = mt.markers.find_frame(f)
            if m is None:
                m = mt.markers.insert_frame(f, co=co)
            m.co = co
        if frames[-1] < b:
            end = mt.markers.insert_frame(frames[-1] + 1, co=mt.markers.find_frame(frames[-1]).co)
            end.mute = True
        x0, y0 = t["path"][frames[0]]
        x1, y1 = t["path"][frames[-1]]
        made.append({"track": name, "frames": [frames[0], frames[-1]],
                     "moved_px": [round(x1 - x0, 1), round(y1 - y0, 1)],
                     "correlation": round(float(np.mean(t["corr"])), 3) if t["corr"] else None})
    full = sum(1 for m in made if m["frames"][1] == b)
    return {"clip": c.name, "tracks": len(made), "tracked_to_end": full, "frames": [a, b], "size": [w, h],
            "details": made[:40]}


def op_clean_tracks(args):
    c = _clip(_name(args, "clip"))
    min_frames = _int(args, "min_frames", 10, 2, MAX_TRACK_FRAMES)
    disabled = []
    for t in c.tracking.tracks:
        live = [m for m in t.markers if not m.mute]
        if len(live) < min_frames and not t.hide:
            for m in t.markers:
                m.mute = True
            t.hide = True
            disabled.append(t.name)
    kept = sum(1 for t in c.tracking.tracks if not t.hide)
    return {"clip": c.name, "disabled": len(disabled), "kept": kept, "names": disabled[:40]}


def op_track_info(args):
    c = _clip(_name(args, "clip"))
    rows = []
    for t in c.tracking.tracks:
        live = [m for m in t.markers if not m.mute]
        if not live:
            continue
        rows.append({"track": t.name, "frames": [live[0].frame, live[-1].frame], "markers": len(live),
                     "start": [round(x, 4) for x in live[0].co], "end": [round(x, 4) for x in live[-1].co],
                     "error": round(t.average_error, 3) if t.has_bundle else None})
    rec = c.tracking.reconstruction
    return {"clip": c.name, "frames": c.frame_duration, "size": list(c.size), "tracks": len(rows),
            "solved": rec.is_valid, "solve_error": round(rec.average_error, 3) if rec.is_valid else None,
            "details": rows[:60]}


def op_track_to_empty(args):
    c = _clip(_name(args, "clip"))
    tname = _name(args, "track")
    t = c.tracking.tracks.get(tname)
    if t is None:
        raise OpError(f"{c.name} has no track {tname!r}")
    name = _name(args, "name", required=False) or f"{tname} empty"[:63]
    if bpy.data.objects.get(name):
        raise OpError(f"an object named {name!r} exists")
    sc = _scene()
    cam = _obj(_name(args, "camera")) if args.get("camera") else sc.camera
    if cam is None or cam.type != "CAMERA":
        raise OpError("needs a camera")
    dist = _num(args, "distance", 5, 0.01, 1e5)
    live = [m for m in t.markers if not m.mute]
    if not live:
        raise OpError("the track has no markers")
    w, h = c.size
    aspect = h / w if w else 1.0
    e = bpy.data.objects.new(name, None)
    e.empty_display_type = "SPHERE"
    e.empty_display_size = 0.1 * dist / 5
    sc.collection.objects.link(e)
    cd = cam.data
    for m in live:
        sf = m.frame + c.frame_start - 1
        sc.frame_set(sf)
        if cd.type == "ORTHO":
            hw = cd.ortho_scale / 2
        else:
            hw = dist * (cd.sensor_width / 2) / cd.lens
        local = mathutils.Vector(((m.co[0] - 0.5) * 2 * hw, (m.co[1] - 0.5) * 2 * hw * aspect, -dist))
        e.location = cam.matrix_world @ local
        e.keyframe_insert("location", frame=sf)
    return {"empty": e.name, "keys": len(live), "frames": [live[0].frame + c.frame_start - 1, live[-1].frame + c.frame_start - 1]}


def op_solve_camera(args):
    c = _clip(_name(args, "clip"))
    focal = _num(args, "focal_mm", 0, 1, 5000) if "focal_mm" in args else None
    sensor = _num(args, "sensor_mm", 36, 1, 100) if "sensor_mm" in args else None
    keys = _vec(args, "keyframes", None, 1, 1048574, n=2) if "keyframes" in args else None
    usable = [t for t in c.tracking.tracks if sum(1 for m in t.markers if not m.mute) >= 10]
    if len(usable) < 8:
        raise OpError(f"solving needs at least 8 tracks over 10+ frames; {len(usable)} found (track_features first)")
    wm = bpy.context.window_manager
    win = wm.windows[0] if wm and len(wm.windows) else None
    if win is None:
        raise OpError("camera solving runs Blender's libmv solver, which needs a Blender window manager")
    cam = c.tracking.camera
    if sensor:
        cam.sensor_width = sensor
    if focal:
        cam.focal_length = focal
    obj = c.tracking.objects.active
    if keys:
        c.tracking.settings.use_keyframe_selection = False
        obj.keyframe_a, obj.keyframe_b = int(keys[0]), int(keys[1])
    else:
        c.tracking.settings.use_keyframe_selection = True
    area = max(win.screen.areas, key=lambda ar: ar.width * ar.height)
    old = area.type
    try:
        area.type = "CLIP_EDITOR"
        space = area.spaces.active
        space.clip = c
        region = next(r for r in area.regions if r.type == "WINDOW")
        with bpy.context.temp_override(window=win, area=area, region=region, space_data=space, edit_movieclip=c):
            try:
                r = bpy.ops.clip.solve_camera()
            except RuntimeError as e:
                raise OpError(f"the solve failed: {str(e).replace('Error: ', '')[:200]}; track more features over more frames, with parallax")
            if "FINISHED" in r and args.get("setup_scene", True):
                bpy.ops.clip.setup_tracking_scene()
    finally:
        area.type = old
    rec = c.tracking.reconstruction
    if not rec.is_valid:
        raise OpError("the solve failed: track more features, over more frames, with parallax")
    return {"clip": c.name, "solve_error_px": round(rec.average_error, 3), "cameras": len(rec.cameras),
            "focal_mm": round(cam.focal_length, 2)}


# ------------------------------------------------------------- masks

SHAPE_KEYS = {"kind", "center", "radius", "size", "points", "mode", "invert", "follow"}


def op_mask(args):
    name = _name(args, "name")
    shapes = args.get("shapes")
    if not isinstance(shapes, list) or not 1 <= len(shapes) <= 64:
        raise OpError("shapes must list 1 to 64 shapes")
    plan = []
    for i, sh in enumerate(shapes):
        if not isinstance(sh, dict):
            raise OpError(f"shapes[{i}] must be an object")
        extra = set(sh) - SHAPE_KEYS
        if extra:
            raise OpError(f"shapes[{i}] does not take {', '.join(sorted(extra))}")
        kind = _choice(sh, "kind", "circle", ("circle", "rect", "polygon"))
        if kind == "circle":
            cx, cy = _vec(sh, "center", [0.5, 0.5], -2, 3, n=2)
            r = _num(sh, "radius", 0.25, 0.001, 5)
            pts = [(cx + r, cy), (cx, cy + r), (cx - r, cy), (cx, cy - r)]
        elif kind == "rect":
            cx, cy = _vec(sh, "center", [0.5, 0.5], -2, 3, n=2)
            sw, shh = _vec(sh, "size", [0.5, 0.5], 0.001, 5, n=2)
            pts = [(cx - sw / 2, cy - shh / 2), (cx + sw / 2, cy - shh / 2), (cx + sw / 2, cy + shh / 2), (cx - sw / 2, cy + shh / 2)]
        else:
            raw = sh.get("points")
            if not isinstance(raw, list) or not 3 <= len(raw) <= 512:
                raise OpError(f"shapes[{i}].points must list 3 to 512 [u, v] points")
            pts = [tuple(_vec({"p": q}, "p", None, -2, 3, n=2)) for q in raw]
        follow = None
        if "follow" in sh:
            fo = sh["follow"]
            if not isinstance(fo, dict) or set(fo) - {"clip", "track"}:
                raise OpError(f"shapes[{i}].follow must be {{clip, track}}")
            fc = _clip(_name(fo, "clip"))
            ft = _name(fo, "track")
            if fc.tracking.tracks.get(ft) is None:
                raise OpError(f"{fc.name} has no track {ft!r}")
            follow = (fc, ft)
        mode = _choice(sh, "mode", "add", ("add", "subtract", "lighten", "darken", "difference"))
        plan.append((kind, pts, mode, bool(sh.get("invert", False)), follow))
    old = bpy.data.masks.get(name)
    if old is not None and not args.get("replace"):
        raise OpError(f"a mask named {name!r} exists (replace: true to rebuild it)")
    if old is not None:
        bpy.data.masks.remove(old)
    m = bpy.data.masks.new(name)
    blend = {"add": "MERGE_ADD", "subtract": "MERGE_SUBTRACT", "lighten": "LIGHTEN", "darken": "DARKEN", "difference": "DIFFERENCE"}
    for i, (kind, pts, mode, inv, follow) in enumerate(plan):
        layer = m.layers.new(name=f"{kind}.{i:02d}")
        layer.blend = blend[mode]
        layer.invert = inv
        sp = layer.splines.new()
        sp.use_cyclic = True
        sp.use_fill = True
        sp.points.add(len(pts) - 1)
        handle = "AUTO" if kind == "circle" else "VECTOR"
        for pt, co in zip(sp.points, pts):
            pt.co = co
            pt.handle_type = handle
            if follow:
                pt.parent.id_type = "MOVIECLIP"
                pt.parent.id = follow[0]
                pt.parent.type = "POINT_TRACK"
                pt.parent.parent = "Camera"
                pt.parent.sub_parent = follow[1]
        if kind == "circle":
            k = 0.5523  # bezier circle handle length
            for j, pt in enumerate(sp.points):
                (x, y), (cx, cy) = pt.co, ((pts[0][0] + pts[2][0]) / 2, (pts[1][1] + pts[3][1]) / 2)
                tx, ty = -(y - cy), (x - cx)
                pt.handle_type = "ALIGNED"
                pt.handle_left = (x - tx * k, y - ty * k)
                pt.handle_right = (x + tx * k, y + ty * k)
    m.frame_start, m.frame_end = _scene().frame_start, _scene().frame_end
    return {"mask": m.name, "layers": len(m.layers), "points": sum(len(s.points) for ly in m.layers for s in ly.splines)}


OPS = {
    "clip_load": op_clip_load,
    "track_features": op_track_features,
    "clean_tracks": op_clean_tracks,
    "track_info": op_track_info,
    "track_to_empty": op_track_to_empty,
    "solve_camera": op_solve_camera,
    "mask": op_mask,
}
