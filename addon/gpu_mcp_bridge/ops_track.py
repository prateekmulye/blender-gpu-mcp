"""Motion tracking and masking: load footage as a movie clip, detect and track
features (our own numpy tracker, so it works headless), clean weak tracks,
turn a track into a moving empty, solve the camera (Blender's
libmv, run through a borrowed Clip Editor area) or a moving object (rigid.py),
and draw masks that can follow tracks. Masks, footage and keying are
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

from . import rigid, track_quality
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


def _corners(g, count, margin, min_dist, allowed=None, taken=()):
    """The strongest corners, apart from each other and from the points already taken."""
    gy, gx = np.gradient(g)
    sxx, syy, sxy = _box(gx * gx, 2), _box(gy * gy, 2), _box(gx * gy, 2)
    r = sxx * syy - sxy * sxy - 0.05 * (sxx + syy) ** 2
    h, w = g.shape
    r[:margin, :] = r[-margin:, :] = r[:, :margin] = r[:, -margin:] = -np.inf
    if allowed is not None:
        r[~allowed] = -np.inf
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
        if all((x - px) ** 2 + (y - py) ** 2 >= min_dist ** 2 for px, py in (*picked, *taken)):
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


def _sample(g, x, y):
    """Brightness between pixels (bilinear). None when any of it lies off the picture."""
    h, w = g.shape
    x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)
    if x0.min() < 0 or y0.min() < 0 or x0.max() >= w - 1 or y0.max() >= h - 1:
        return None
    u, v = x - x0, y - y0
    return (g[y0, x0] * (1 - u) + g[y0, x0 + 1] * u) * (1 - v) + (g[y0 + 1, x0] * (1 - u) + g[y0 + 1, x0 + 1] * u) * v


class _Patch:
    """What one point looked like when it was last learned, and how that patch has stretched since.

    Matching each frame to the one before adds up small slips. Matching to the
    learned patch, let turn, stretch and lean, does not. It is learned again
    only when the thing has turned so far that the old look no longer fits.
    """

    def __init__(self, g, pos, p):
        r = p // 2
        self.dy, self.dx = (a.ravel().astype(np.float64) for a in np.mgrid[-r: r + 1, -r: r + 1])
        self.soft = np.exp(-(self.dx ** 2 + self.dy ** 2) / (2 * (0.6 * r) ** 2))
        self.learn(g, pos)

    def learn(self, g, pos):
        self.look = _sample(g, pos[0] + self.dx, pos[1] + self.dy)
        self.A = np.eye(2)
        return self.look is not None

    def find(self, g, gx, gy, guess):
        """(position, correlation) of the patch near a guess, or None."""
        if self.look is None:
            return None
        A, x, y = self.A.copy(), float(guess[0]), float(guess[1])
        w = self.soft
        t = self.look - np.average(self.look, weights=w)
        tn = math.sqrt((w * t * t).sum())
        if tn < 1e-5:
            return None
        for _ in range(20):
            px, py = x + A[0, 0] * self.dx + A[0, 1] * self.dy, y + A[1, 0] * self.dx + A[1, 1] * self.dy
            now = _sample(g, px, py)
            if now is None:
                return None
            ix, iy = _sample(gx, px, py), _sample(gy, px, py)
            n = now - np.average(now, weights=w)
            nn = math.sqrt((w * n * n).sum())
            if nn < 1e-6:
                return None
            gain = tn / nn
            J = np.stack([ix, iy, ix * self.dx, ix * self.dy, iy * self.dx, iy * self.dy], 1) * gain
            J -= np.average(J, axis=0, weights=w)
            H = (J * w[:, None]).T @ J
            H[np.arange(6), np.arange(6)] *= 1.0001
            try:
                step = np.linalg.solve(H, (J * w[:, None]).T @ (t - n * gain))
            except np.linalg.LinAlgError:
                return None
            x, y = x + step[0], y + step[1]
            A += [[step[2], step[3]], [step[4], step[5]]]
            if abs(step[0]) + abs(step[1]) < 0.003:
                break
        if math.hypot(x - guess[0], y - guess[1]) > 3 or not 0.3 < np.linalg.det(A) < 3:
            return None
        self.A = A
        return (x, y), float((w * t * n).sum() / (tn * nn))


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


def _group(clip, name, create=False):
    """The tracks and the solve of one moving object, or of the camera."""
    objs = clip.tracking.objects
    if name is None or name == "Camera":
        return next(o for o in objs if o.is_camera)
    o = objs.get(name)
    if o is None:
        if not create:
            raise OpError(f"{clip.name} has no tracked object {name!r} (track_features with object first)")
        o = objs.new(name)
        objs.active = _group(clip, None)
    return o


def _where(args, w, h):
    """frame -> which pixels may hold a point (True), from region, inside and outside. None when all may."""
    region = _vec(args, "region", None, 0, 1, n=4) if "region" in args else None
    if region and (region[2] <= region[0] or region[3] <= region[1]):
        raise OpError("region must be [left, bottom, right, top], with right past left and top past bottom")
    inside, outside = (_name(args, k, required=False) for k in ("inside", "outside"))
    if not (region or inside or outside):
        return None, False
    from .ops_cutout import grow, matte
    box = None
    if region:
        box = np.zeros((h, w), dtype=bool)
        box[int(region[1] * h): int(math.ceil(region[3] * h)), int(region[0] * w): int(math.ceil(region[2] * w))] = True

    def at(frame, first):
        ok = np.ones((h, w), dtype=bool)
        if inside:  # keep off the very edge: a pattern there is half background
            ok &= ~grow(matte(inside, frame, (h, w)) < 0.5, 3)
        if outside:
            ok &= ~grow(matte(outside, frame, (h, w)) > 0.5, 3)
        if box is not None and first:  # the region says where to start; points may leave it
            ok &= box
        return ok

    return at, bool(inside or outside)


def _hull(points, w, h):
    """The pixels inside the outline around some points."""
    pts = sorted(set(points))
    if len(pts) < 3:
        return np.zeros((h, w), dtype=bool)

    def half(seq):
        out = []
        for q in seq:
            while len(out) > 1 and (out[-1][0] - out[-2][0]) * (q[1] - out[-2][1]) <= (out[-1][1] - out[-2][1]) * (q[0] - out[-2][0]):
                out.pop()
            out.append(q)
        return out[:-1]

    ring = half(pts) + half(pts[::-1])
    yy, xx = np.mgrid[0:h, 0:w]
    ok = np.ones((h, w), dtype=bool)
    for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]):
        ok &= (x1 - x0) * (yy - y0) - (y1 - y0) * (xx - x0) >= 0
    return ok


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
    oname = _name(args, "object", required=False)
    refill = bool(args.get("refill", False))
    first = _gray(files[a - 1])
    h, w = first.shape
    margin = s // 2 + 1
    where, moving = _where(args, w, h)
    apart = max(p, min(w, h) // 25)
    if where is not None and pts is None:
        apart = max(7, p // 2)  # a small subject needs its points closer together
    if pts is not None:
        if not isinstance(pts, list) or not 1 <= len(pts) <= MAX_TRACKS:
            raise OpError(f"points must list 1 to {MAX_TRACKS} [u, v] positions (0-1, from bottom left)")
        seeds = [tuple(x * dim - 0.5 for x, dim in zip(_vec({"p": q}, "p", None, 0, 1, n=2), (w, h))) for q in pts]
    else:
        seeds = _corners(first, count, margin, apart, where(a, True) if where else None)
        if not seeds:
            raise OpError("no trackable features found there: flat or blank footage, or the wrong place")

    def start(x, y, f):
        return {"pos": (float(x), float(y)), "vel": (0.0, 0.0), "path": {f: (float(x), float(y))}, "corr": [], "alive": True, "patch": None}

    tracks = [start(x, y, a) for x, y in seeds]
    added = 0
    prev = first
    for f in range(a + 1, b + 1):
        cur = _gray(files[f - 1])
        if cur.shape != (h, w):
            raise OpError(f"frame {f} has a different size")
        ok = where(f, False) if moving else None
        gy, gx = np.gradient(cur)
        for t in tracks:
            if not t["alive"]:
                continue
            r = _ncc_step(prev, cur, t["pos"], t["vel"], p, s)
            if r is None or r[1] < min_corr:
                t["alive"] = False
                continue
            (nx, ny), corr = r
            if t["patch"] is None:
                t["patch"] = _Patch(prev, t["pos"], p)
            fine = t["patch"].find(cur, gx, gy, (nx, ny))
            if fine is None or fine[1] < 0.93:  # it looks different now: learn it again from the frame before
                t["patch"].learn(prev, t["pos"])
                fine = t["patch"].find(cur, gx, gy, (nx, ny))
            if fine is not None and fine[1] >= min_corr:
                (nx, ny), corr = fine
            if ok is not None and not ok[min(h - 1, max(0, round(ny))), min(w - 1, max(0, round(nx)))]:
                t["alive"] = False  # slid off the subject, or something passed in front
                continue
            t["vel"] = (nx - t["pos"][0], ny - t["pos"][1])
            t["pos"] = (nx, ny)
            t["path"][f] = (nx, ny)
            t["corr"].append(corr)
        live = [t["pos"] for t in tracks if t["alive"]]
        if refill and f <= b - 8 and len(live) < 0.8 * len(seeds) and len(tracks) < MAX_TRACKS:
            room = ok if ok is not None else _hull(live, w, h) if where or oname else None
            fresh = _corners(cur, min(len(seeds) - len(live), MAX_TRACKS - len(tracks)), margin, apart, room, live)
            tracks += [start(x, y, f) for x, y in fresh]
            added += len(fresh)
        prev = cur
    tr = _group(c, oname, create=True)
    made = []
    existing = {t.name for t in tr.tracks}
    for i, t in enumerate(tracks):
        name = f"{prefix}.{i:03d}"
        while name in existing:
            name += "_"
        existing.add(name)
        frames = sorted(t["path"])
        mt = tr.tracks.new(name=name, frame=frames[0])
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
    out = {"clip": c.name, "tracks": len(made), "tracked_to_end": full, "frames": [a, b], "size": [w, h],
           "details": made[:40]}
    if oname:
        out["object"] = tr.name
    if refill:
        out["added_later"] = added
    return out


def op_clean_tracks(args):
    c = _clip(_name(args, "clip"))
    min_frames = _int(args, "min_frames", 10, 2, MAX_TRACK_FRAMES)
    disabled = []
    group = _group(c, _name(args, "object", required=False))
    for t in group.tracks:
        live = [m for m in t.markers if not m.mute]
        if len(live) < min_frames and not t.hide:
            for m in t.markers:
                m.mute = True
            t.hide = True
            disabled.append(t.name)
    kept = sum(1 for t in group.tracks if not t.hide)
    return {"clip": c.name, "disabled": len(disabled), "kept": kept, "names": disabled[:40]}


def op_track_info(args):
    c = _clip(_name(args, "clip"))
    rows = []
    group = _group(c, _name(args, "object", required=False))
    for t in group.tracks:
        live = [m for m in t.markers if not m.mute]
        if not live:
            continue
        rows.append({"track": t.name, "frames": [live[0].frame, live[-1].frame], "markers": len(live),
                     "start": [round(x, 4) for x in live[0].co], "end": [round(x, 4) for x in live[-1].co],
                     "error": round(t.average_error, 3) if t.has_bundle else None})
    rec = group.reconstruction
    return {"clip": c.name, "frames": c.frame_duration, "size": list(c.size), "tracks": len(rows),
            "objects": [o.name for o in c.tracking.objects],
            "solved": rec.is_valid, "solve_error": round(rec.average_error, 3) if rec.is_valid else None,
            "details": rows[:60]}


def op_track_to_empty(args):
    c = _clip(_name(args, "clip"))
    tname = _name(args, "track")
    t = _group(c, _name(args, "object", required=False)).tracks.get(tname)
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


def _clip_ops(c, group, work):
    """Call work() where Blender's clip operators find this clip and these tracks."""
    wm = bpy.context.window_manager
    win = wm.windows[0] if wm and len(wm.windows) else None
    if win is None:
        raise OpError("solving runs Blender's libmv solver, which needs a Blender window manager")
    area = max(win.screen.areas, key=lambda ar: ar.width * ar.height)
    old = area.type
    try:
        c.tracking.objects.active = group
        area.type = "CLIP_EDITOR"
        space = area.spaces.active
        space.clip, space.mode = c, "TRACKING"
        region = next(r for r in area.regions if r.type == "WINDOW")
        with bpy.context.temp_override(window=win, area=area, region=region, space_data=space, edit_movieclip=c):
            return work()
    finally:
        area.type = old
        c.tracking.objects.active = _group(c, None)


def _solve(c, group, keys, tripod=False):
    """Run libmv on the camera's tracks."""
    c.tracking.settings.use_keyframe_selection = not keys and not tripod
    c.tracking.settings.use_tripod_solver = tripod
    if keys:
        group.keyframe_a, group.keyframe_b = int(keys[0]), int(keys[1])
    try:
        _clip_ops(c, group, bpy.ops.clip.solve_camera)
    except RuntimeError as e:
        raise OpError(f"the solve failed: {str(e).replace('Error: ', '')[:200]}; track more features over more frames, with parallax")
    if not group.reconstruction.is_valid:
        raise OpError("the solve failed: track more features, over more frames, with parallax")


def _long_tracks(group, least=10):
    return [t for t in group.tracks if not t.hide and sum(1 for m in t.markers if not m.mute) >= least]


def _drop_misses(group, limit):
    """Switch off the tracks that miss by more than limit pixels, worst first, a quarter at most per round.
    Every frame keeps at least 10 tracks, so a solve can't look good by looking at nothing."""
    live = [t for t in group.tracks if not t.hide]
    seen = {t.name: {m.frame for m in t.markers if not m.mute} for t in live}
    count = {}
    for frames in seen.values():
        for f in frames:
            count[f] = count.get(f, 0) + 1
    bad = sorted((t for t in live if t.has_bundle and t.average_error > limit), key=lambda t: -t.average_error)
    dropped = 0
    for t in bad[: max(1, len(live) // 4)]:
        if any(count[f] <= 10 for f in seen[t.name]):
            continue
        for f in seen[t.name]:
            count[f] -= 1
        for m in t.markers:
            m.mute = True
        t.hide = True
        dropped += 1
    return dropped


def _observed(c, tracks):
    """Marker places in pixels from the middle of the picture: frames x tracks x 2, and the first frame."""
    w, h = c.size
    live = [[m for m in t.markers if not m.mute] for t in tracks]
    first = min(m.frame for ms in live for m in ms)
    total = max(m.frame for ms in live for m in ms) - first + 1
    if total > MAX_TRACK_FRAMES:
        raise OpError(f"solving takes up to {MAX_TRACK_FRAMES} frames")
    obs, seen = np.zeros((total, len(tracks), 2)), np.zeros((total, len(tracks)), dtype=bool)
    for i, ms in enumerate(live):
        for m in ms:
            obs[m.frame - first, i] = ((m.co[0] - 0.5) * w, (m.co[1] - 0.5) * h)
            seen[m.frame - first, i] = True
    return obs, seen, first


def _keys(args):
    return _vec(args, "keyframes", None, 1, 1048574, n=2) if "keyframes" in args else None


def _overlay(c, obs, seen, first, frame, errors, out):
    """The tracks drawn over one frame: each path so far, green where the solve fits and red where it misses."""
    files = _sequence_files(c)
    grey = _gray(files[min(max(frame - 1, 0), len(files) - 1)])
    h, w = grey.shape
    px = np.empty((h, w, 4), dtype=np.float32)
    px[..., :3], px[..., 3] = grey[..., None] * 0.7, 1.0
    mid = np.array([c.size[0] / 2, c.size[1] / 2])
    at = frame - first
    for i, err in enumerate(errors):
        color = (0.1, 0.9, 0.2) if err is not None and err <= 2 else (1.0, 0.15, 0.1) if err is not None else (1.0, 0.8, 0.1)
        path = obs[:, i][seen[:, i]] + mid
        for a, b in zip(path[:-1], path[1:]):
            n = int(max(abs(b - a).max(), 1)) + 1
            line = np.linspace(a, b, min(n, 4000)).round().astype(int)
            ok = (line[:, 0] >= 0) & (line[:, 0] < w) & (line[:, 1] >= 0) & (line[:, 1] < h)
            px[line[ok, 1], line[ok, 0], :3] = color
        if seen[at, i]:
            x, y = (obs[at, i] + mid).round().astype(int)
            px[max(y - 2, 0):max(y + 3, 0), max(x - 2, 0):max(x + 3, 0), :3] = color
    img = bpy.data.images.new("track overlay", w, h)
    try:
        img.pixels.foreach_set(px.ravel())
        img.file_format = "PNG"
        img.save(filepath=out)
    finally:
        bpy.data.images.remove(img)


def op_solve_camera(args):
    c = _clip(_name(args, "clip"))
    focal = _num(args, "focal_mm", 0, 1, 5000) if "focal_mm" in args else None
    sensor = _num(args, "sensor_mm", 36, 1, 100) if "sensor_mm" in args else None
    keys = _keys(args)
    tripod = bool(args.get("tripod", False))
    if tripod and keys:
        raise OpError("tripod takes no keyframes: a camera that only turns has no pair with parallax")
    overlay = _path(args, "overlay", (".png",)) if "overlay" in args else None
    if overlay:
        _sequence_files(c)
    group = _group(c, None)
    usable = _long_tracks(group)
    if len(usable) < 8:
        raise OpError(f"solving needs at least 8 tracks over 10+ frames; {len(usable)} found (track_features first)")
    cam = c.tracking.camera
    # Judge the footage before touching the clip: a solve of a shot without parallax fits perfectly and means nothing.
    obs, seen, first_frame = _observed(c, usable)
    f_px = (focal or cam.focal_length) / (sensor or cam.sensor_width) * c.size[0]
    seen_as = track_quality.measure(obs, seen, f_px, tuple(c.size), focal is not None)
    pair = [n + first_frame for n in seen_as["pair"]] if seen_as["pair"] else None
    facts = {"parallax_px": round(seen_as["parallax_px"], 2), "parallax_frames": pair, "points_shared": seen_as["shared"], "track_noise_px": round(seen_as["noise_px"], 2),
             "tracks": len(usable), "median_track_frames": seen_as["median_track_frames"],
             "fewest_points_in_a_frame": seen_as["fewest_points"], "picture_covered": round(seen_as["spread"], 2)}
    if overlay:
        _overlay(c, obs, seen, first_frame, (pair or [first_frame])[-1], [None] * len(usable), overlay)
    if not tripod and seen_as["parallax_px"] < seen_as["least_px"]:
        if pair is None:
            raise OpError("no two frames share 8 tracks, so nothing ties the shot together: track_features with refill true and a higher count")
        raise OpError(f"too little parallax to solve: apart from turning or zooming, points move only {facts['parallax_px']} px against each other (at best, between frames {pair[0]} and {pair[1]}), and {seen_as['least_px']:.1f} is the least that tells near from far with tracks this steady. "
                      "Any distance would fit, so a low error would mean nothing. If the camera stood still and only turned, pass tripod true. Otherwise use a longer stretch in which the camera travels, or check focal_mm")
    if sensor:
        cam.sensor_width = sensor
    if focal:
        cam.focal_length = focal
    limit = _num(args, "max_track_error_px", 0, 0.1, 100) if "max_track_error_px" in args else None
    _solve(c, group, keys, tripod)
    first, dropped = group.reconstruction.average_error, 0
    if limit is not None:
        for _ in range(8):
            more = _drop_misses(group, limit)
            if not more:
                break
            dropped += more
            _solve(c, group, keys, tripod)
    rec = group.reconstruction
    cameras, wanted = len(rec.cameras), seen_as["frames"]
    if cameras < max(3, wanted / 2):
        error = rec.average_error
        _clip_ops(c, group, bpy.ops.clip.clear_solution)
        raise OpError(f"only {cameras} of {wanted} tracked frames could be solved, so the {error:.2f} px error says nothing about the shot. "
                      f"The fewest points in a frame is {facts['fewest_points_in_a_frame']} and half the tracks last {facts['median_track_frames']} frames or less: track_features with refill true and a higher count, or leave out keyframes")
    if overlay:
        _overlay(c, obs, seen, first_frame, (pair or [first_frame])[-1], [t.average_error if t.has_bundle else None for t in usable], overlay)
    if args.get("setup_scene", True):
        _clip_ops(c, group, bpy.ops.clip.setup_tracking_scene)
    out = {"clip": c.name, "solve_error_px": round(rec.average_error, 3), "cameras": cameras,
           "frames_tracked": wanted, "focal_mm": round(cam.focal_length, 2), "footage": facts}
    if overlay:
        out["overlay"] = os.path.basename(overlay)
    if limit is not None:
        out.update(first_error_px=round(first, 3), dropped_tracks=dropped, kept_tracks=len(_long_tracks(group)))
    notes = []
    if rec.average_error > 1:
        notes.append("the solve misses by more than 1 pixel, so CG will slide. " +
                     ("Pass max_track_error_px 2 to leave out bad tracks. " if limit is None else "Leaving out bad tracks was not enough. ") +
                     "Track more features (count 150, refill true), or use a shot with more detail and more camera travel")
    if cameras < wanted:
        notes.append(f"{wanted - cameras} of {wanted} tracked frames have no camera")
    if notes:
        out["warning"] = "; ".join(notes)
    return out


def op_solve_object(args):
    """The place and turning of a moving thing in the footage, as a keyed empty.

    rigid.py finds shape and motion in front of the camera; the scene camera then
    says where in the scene that is. Blender's own object solve is not used: on
    small things it settles on answers that fit the points and are wrong.
    """
    c = _clip(_name(args, "clip"))
    oname = _name(args, "object")
    group = _group(c, oname)
    if group.is_camera:
        raise OpError("solve_object is for a moving object; use solve_camera for the camera")
    ename = _name(args, "empty", required=False) or f"{oname} motion"[:63]
    if bpy.data.objects.get(ename):
        raise OpError(f"an object named {ename!r} exists")
    if "size" in args and "distance_m" in args:
        raise OpError("give size or distance_m, not both: each one sets the scale")
    size = args.get("size")
    if size is not None:
        if not isinstance(size, dict) or set(size) != {"tracks", "meters"} or not isinstance(size["tracks"], list) or len(size["tracks"]) != 2 or size["tracks"][0] == size["tracks"][1]:
            raise OpError("size must be {tracks: [two different track names], meters: the real distance between them}")
        meters = _num(size, "meters", None, 1e-4, 1e5)
        for t in size["tracks"]:
            if not isinstance(t, str) or group.tracks.get(t) is None:
                raise OpError(f"{oname} has no track {t!r}")
    dist = _num(args, "distance_m", 5, 1e-3, 1e5)
    worst = _num(args, "max_error_px", 1.5, 0.1, 100)
    riders = [_obj(n) for n in args.get("attach", [])]
    sc = _scene()
    cam_ob = sc.camera
    solved = _group(c, None).reconstruction.is_valid
    lens = c.tracking.camera
    if "focal_mm" in args:
        if solved:
            raise OpError("the camera is already solved with its own focal length: leave focal_mm out")
        lens.focal_length = _num(args, "focal_mm", 0, 1, 5000)
        lens.sensor_width = _num(args, "sensor_mm", 36, 1, 100)
    elif not solved:
        raise OpError("give focal_mm (and sensor_mm): the lens that filmed this. A phone's main camera is about 26 with sensor_mm 36. Or solve_camera first if the camera moved")
    if solved and (cam_ob is None or not any(k.type == "CAMERA_SOLVER" for k in cam_ob.constraints)):
        raise OpError("the clip's camera is solved but the scene camera does not follow it: solve_camera with setup_scene true first")
    usable = _long_tracks(group, 6)
    if len(usable) < 8:
        raise OpError(f"solving {oname} needs at least 8 tracks over 6+ frames; {len(usable)} found. Track more points on it: track_features with object, count and refill true")
    usable = usable[:MAX_TRACKS]
    w, h = c.size
    f_px = lens.focal_length / lens.sensor_width * w
    first = min(m.frame for t in usable for m in t.markers if not m.mute)
    total = max(m.frame for t in usable for m in t.markers if not m.mute) - first + 1
    if not 2 <= total <= MAX_TRACK_FRAMES:
        raise OpError(f"solve_object takes 2 to {MAX_TRACK_FRAMES} frames")
    obs, seen = np.zeros((total, len(usable), 2)), np.zeros((total, len(usable)), dtype=bool)
    for i, t in enumerate(usable):
        for m in t.markers:
            if not m.mute:
                obs[m.frame - first, i] = ((m.co[0] - 0.5) * w / f_px, (m.co[1] - 0.5) * h / f_px)
                seen[m.frame - first, i] = True
    got = rigid.solve(obs, seen, f_px, worst)
    if got is None:
        raise OpError(f"the points on {oname} do not move like one rigid thing: track more of them, over more frames, and only on the thing itself")
    dropped = [usable[i].name for i in got["dropped"]]
    points = {usable[i].name: mathutils.Vector(x) for i, x in zip(got["points"], got["X"])}
    if size is not None:
        a, b = (points.get(t) for t in size["tracks"])
        if a is None or b is None:
            raise OpError("one of the size tracks was dropped as unreliable: pick two others from track_info")
        scale = meters / (a - b).length
    else:
        scale = dist  # the solve puts the middle of the points 1 unit in front of the first camera
    for name in dropped:  # leave them in the clip, switched off
        t = group.tracks[name]
        t.hide = True
        for m in t.markers:
            m.mute = True
    if cam_ob is None:
        cam_ob = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
        cam_ob.rotation_euler = (math.pi / 2, 0, 0)
        sc.collection.objects.link(cam_ob)
        sc.camera = cam_ob
    if not solved:
        cam_ob.data.type = "PERSP"
        cam_ob.data.sensor_fit = "HORIZONTAL"
        cam_ob.data.sensor_width, cam_ob.data.lens = lens.sensor_width, lens.focal_length
    offset, now = c.frame_start - 1, sc.frame_current
    poses = {}
    for i, n in enumerate(got["frames"]):
        f = first + int(n)
        sc.frame_set(f + offset)
        eye = cam_ob.evaluated_get(bpy.context.evaluated_depsgraph_get()).matrix_world.normalized()
        seen_as = mathutils.Matrix(got["R"][i].tolist()).to_4x4()
        seen_as.translation = got["t"][i] * scale
        poses[f] = eye @ seen_as
    ref = min(poses)
    # The empty sits in the middle of the tracked points, square to the world on the first frame.
    home = poses[ref].to_3x3().inverted().to_4x4()
    reach = max(p.length for p in points.values()) * scale
    e = bpy.data.objects.new(ename, None)
    e.empty_display_type = "ARROWS"
    e.empty_display_size = 1.5 * reach
    e.rotation_mode = "QUATERNION"
    sc.collection.objects.link(e)
    last = None
    for f in sorted(poses):
        loc, quat, _s = (poses[f] @ home).decompose()
        if last is not None and quat.dot(last) < 0:
            quat.negate()
        last = quat
        e.location, e.rotation_quaternion = loc, quat
        e.keyframe_insert("location", frame=f + offset)
        e.keyframe_insert("rotation_quaternion", frame=f + offset)
    sc.frame_set(ref + offset)
    for o in riders:
        keep = o.matrix_world.copy()
        o.parent = e
        o.matrix_parent_inverse = e.matrix_world.inverted()
        o.matrix_world = keep
    # Check through the scene camera itself: do the solved points land on the tracked ones?
    from bpy_extras.object_utils import world_to_camera_view
    old = (sc.render.resolution_x, sc.render.resolution_y)
    off = []
    try:
        sc.render.resolution_x, sc.render.resolution_y = w, h
        inv = home.inverted()
        for f in sorted(poses)[:: max(1, len(poses) // 20)]:
            sc.frame_set(f + offset)
            for n, pt in points.items():
                m = group.tracks[n].markers.find_frame(f)
                if m and not m.mute:
                    uv = world_to_camera_view(sc, cam_ob, e.matrix_world @ (inv @ (pt * scale)))
                    off.append(math.hypot((uv.x - m.co[0]) * w, (uv.y - m.co[1]) * h))
    finally:
        sc.render.resolution_x, sc.render.resolution_y = old
        sc.frame_set(now)
    frames = sorted(poses)
    fit = float(np.mean(off))
    a, b = poses[frames[0]] @ home, poses[frames[-1]] @ home
    turn = math.degrees((b.to_quaternion() @ a.to_quaternion().inverted()).angle)
    out = {"clip": c.name, "object": oname, "empty": e.name, "keys": len(frames), "frames": [frames[0] + offset, frames[-1] + offset],
           "tracks_used": len(points), "dropped": dropped[:40], "solve_error_px": round(got["rms"], 3), "flat": bool(got["flat"]), "fit_px": round(fit, 3),
           "moved_m": [round(v, 4) for v in b.translation - a.translation], "turned_deg": round(min(turn, 360 - turn), 2),
           "size_m": round(2 * reach, 4), "attached": [o.name for o in riders], "warnings": []}
    if fit > 2:
        out["warnings"].append("the solved points miss the tracked ones: check the focal length, and that the tracks are all on one rigid thing")
    if got["rival"] is not None and got["rival"] < 1.3 * got["core_rms"] + 0.02:
        out["warnings"].append("another shape turning another way fits these points almost as well: the thing is small, far or barely turns. Track more points or a longer stretch, and check the turning by eye")
    if any(abs(getattr(lens, k)) > 1e-6 for k in ("k1", "k2", "k3")):
        out["warnings"].append("the clip has lens distortion set, which this solve does not remove: undistort the footage first")
    gone = c.frame_duration - len(frames)
    if gone > 0:
        out["warnings"].append(f"{gone} of the clip's {c.frame_duration} frames have no solve. track_features with refill true covers more; if the thing was hidden for a while, track each stretch as its own object with frames")
    if size is None and "distance_m" not in args:
        out["warnings"].append("true size is unknown from one camera: assumed 5 m from the camera. It lines up in the picture, but give size or distance_m before anything else in the scene has to touch it")
    return out


# ------------------------------------------------------------- masks

SHAPE_KEYS = {"kind", "center", "radius", "size", "points", "mode", "invert", "follow"}


def mask_space(w, h):
    """How far across and up a mask is squeezed: Blender draws masks in a square as wide as the longer side."""
    return (1.0, h / w) if w >= h else (w / h, 1.0)


def op_mask(args):
    name = _name(args, "name")
    shapes = args.get("shapes")
    if not isinstance(shapes, list) or not 1 <= len(shapes) <= 64:
        raise OpError("shapes must list 1 to 64 shapes")
    sc = _scene()
    plan = []
    for i, sh in enumerate(shapes):
        if not isinstance(sh, dict):
            raise OpError(f"shapes[{i}] must be an object")
        extra = set(sh) - SHAPE_KEYS
        if extra:
            raise OpError(f"shapes[{i}] does not take {', '.join(sorted(extra))}")
        kind = _choice(sh, "kind", "circle", ("circle", "rect", "polygon"))
        follow, frame = None, (sc.render.resolution_x, sc.render.resolution_y)
        if "follow" in sh:
            fo = sh["follow"]
            if not isinstance(fo, dict) or set(fo) - {"clip", "track", "object"}:
                raise OpError(f"shapes[{i}].follow must be {{clip, track}}, plus object for a tracked object")
            fc = _clip(_name(fo, "clip"))
            ft = _name(fo, "track")
            group = _group(fc, _name(fo, "object", required=False))
            if group.tracks.get(ft) is None:
                raise OpError(f"{fc.name} has no track {ft!r}")
            follow, frame = (fc, ft, group.name), tuple(fc.size)
        ax, ay = mask_space(*frame)
        if kind == "polygon":
            raw = sh.get("points")
            if not isinstance(raw, list) or not 3 <= len(raw) <= 512:
                raise OpError(f"shapes[{i}].points must list 3 to 512 [u, v] points")
            pts = [tuple(_vec({"p": q}, "p", None, -2, 3, n=2)) for q in raw]
        else:
            cx, cy = _vec(sh, "center", [0.5, 0.5], -2, 3, n=2)
            if kind == "circle":
                r = _num(sh, "radius", 0.25, 0.001, 5)  # of the longer side, so that it stays round
                rx, ry = r / ax, r / ay
                pts = [(cx + rx, cy), (cx, cy + ry), (cx - rx, cy), (cx, cy - ry)]
            else:
                sw, shh = _vec(sh, "size", [0.5, 0.5], 0.001, 5, n=2)
                pts = [(cx - sw / 2, cy - shh / 2), (cx + sw / 2, cy - shh / 2), (cx + sw / 2, cy + shh / 2), (cx - sw / 2, cy + shh / 2)]
        pts = [((x - 0.5) * ax + 0.5, (y - 0.5) * ay + 0.5) for x, y in pts]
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
            if follow:  # Blender then measures from where the track is on the current frame
                pt.parent.id_type = "MOVIECLIP"
                pt.parent.id = follow[0]
                pt.parent.type = "POINT_TRACK"
                pt.parent.parent = follow[2]
                pt.parent.sub_parent = follow[1]
        if follow:  # with nothing keyed, Blender works the mask out once and it stands still through a whole animation
            layer.keyframe_insert("alpha", frame=sc.frame_current)
        if kind == "circle":
            k = 0.5523  # bezier circle handle length
            for j, pt in enumerate(sp.points):
                (x, y), (cx, cy) = pt.co, ((pts[0][0] + pts[2][0]) / 2, (pts[1][1] + pts[3][1]) / 2)
                tx, ty = -(y - cy), (x - cx)
                pt.handle_type = "ALIGNED"
                pt.handle_left = (x - tx * k, y - ty * k)
                pt.handle_right = (x + tx * k, y + ty * k)
    m.frame_start, m.frame_end = sc.frame_start, sc.frame_end
    return {"mask": m.name, "layers": len(m.layers), "points": sum(len(s.points) for ly in m.layers for s in ly.splines)}


OPS = {
    "clip_load": op_clip_load,
    "track_features": op_track_features,
    "clean_tracks": op_clean_tracks,
    "track_info": op_track_info,
    "track_to_empty": op_track_to_empty,
    "solve_camera": op_solve_camera,
    "solve_object": op_solve_object,
    "mask": op_mask,
}
