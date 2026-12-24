"""Cut a subject out of footage with a segmentation model on the user's own machine.

`cutout` writes a job: which frames, and where the subject is. The model runs in
scripts/localcut.py, a separate program, because this add-on starts no programs
and opens no connections. `cutout_load` takes the mattes that come back, checks
every file against its hash, says which frames look wrong, and turns them into a
movie clip for the compositor and, if asked, into mask outlines an artist can edit.

Same rules as ops.py: bounded arguments, workspace-only paths, no eval/exec.
"""

import hashlib
import json
import math
import os
import re
import time

import bpy
import numpy as np

from . import ops as _ops
from . import outputs
from .ops import OpError, _choice, _guard_output_path, _int, _name, _scene, _vec, progress
from .ops_track import _clip, _gray, _sequence_files, mask_space
from .outputs import save_image

SCHEMA = "bgmcp.cutout/1"
MAX_FRAMES = 2000
ALIVE_S = 180  # a helper that is busy with one slow frame says nothing for a while


def _root():
    return os.path.realpath(_ops.WORKSPACE)


def _folder(name, create=False):
    d = os.path.realpath(os.path.join(_root(), "cutouts", name))
    _guard_output_path(d, _root())
    if create:
        os.makedirs(d, exist_ok=True)
    return d


def _read(path):
    try:
        with open(path) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _job(name):
    job = _read(os.path.join(_folder(name), "job.json"))
    if job is None or job.get("schema") != SCHEMA:
        raise OpError(f"no cutout named {name!r} (cutout first)")
    return job


def grow(m, r):
    """Widen the True part of a picture by r pixels, with a square brush."""
    for axis in (0, 1):
        pad = [(r + 1, r) if a == axis else (0, 0) for a in (0, 1)]
        c = np.cumsum(np.pad(m.astype(np.int32), pad), axis=axis)
        n = m.shape[axis]
        m = np.take(c, np.arange(2 * r + 1, n + 2 * r + 1), axis) - np.take(c, np.arange(n), axis) > 0
    return m


def matte(name, frame, shape):
    """One loaded matte as cover from 0 to 1, bottom row first."""
    clip = bpy.data.movieclips.get(f"{name} matte")
    if clip is None or "bgmcp_matte" not in clip:
        raise OpError(f"no cutout {name!r} is loaded (cutout, then cutout_load)")
    first = clip["bgmcp_matte"]["first"]
    files = _sequence_files(clip)
    if not 0 <= frame - first < len(files):
        raise OpError(f"cutout {name!r} covers clip frames {first} to {first + len(files) - 1}, not {frame}")
    a = _gray(files[frame - first])
    if a.shape != shape:
        raise OpError(f"cutout {name!r} has another picture size than this clip")
    return a


def _keep(name, frame, size, hint):
    """What is already right on a frame being repaired: a box around it and a point deep inside.

    The model starts a hinted frame from nothing, so a click on what to leave
    out means little unless it also hears what to keep. None when the clicks are
    somewhere else entirely: then the subject was lost, and only they count.
    """
    w, h = size
    try:
        on = matte(name, frame, (h, w)) > 0.5
    except OpError:
        return None
    if on.sum() < 16:
        return None
    ys, xs = np.nonzero(on)
    box = [xs.min() / w, ys.min() / h, (xs.max() + 1) / w, (ys.max() + 1) / h]
    slack = [0.25 * (box[2] - box[0]), 0.25 * (box[3] - box[1])]
    points = hint.get("points", [])
    if any(not (box[0] - slack[0] <= x <= box[2] + slack[0] and box[1] - slack[1] <= y <= box[3] + slack[1]) for x, y in points):
        return None
    box = [min([box[0], *(x for x, _y in points)]), min([box[1], *(y for _x, y in points)]), max([box[2], *(x for x, _y in points)]), max([box[3], *(y for _x, y in points)])]
    up, across = np.mgrid[:h, :w]
    room = on.copy()
    for x, y in hint.get("avoid", []):
        room &= np.hypot(across - x * w, up - y * h) > 0.25 * math.sqrt(on.sum())
    while room.any():  # peel it until only the middle is left
        deep, room = room, ~grow(~room, 1)
    if not (on & deep).any():
        return None
    ys, xs = np.nonzero(deep)
    i = len(ys) // 2
    return {"box": [round(float(v), 5) for v in box], "keep": [[round((xs[i] + 0.5) / w, 5), round((ys[i] + 0.5) / h, 5)]]}


def _helper():
    """What the watching helper last said, or None when none is running."""
    h = _read(os.path.join(_root(), "cutouts", "helper.json"))
    if h is None or not isinstance(h.get("time"), (int, float)) or abs(time.time() - h["time"]) > ALIVE_S:
        return None
    return h


# ------------------------------------------------------------- the job

def op_cutout(args):
    name = _name(args, "name")
    if not re.fullmatch(r"[A-Za-z0-9 _-][A-Za-z0-9 _.-]{0,50}", name):
        raise OpError("cutout names use letters, digits, space, _ . - (max 51)")
    old = _read(os.path.join(_folder(name), "job.json"))
    fix = bool(args.get("fix", False))
    if fix and old is None:
        raise OpError(f"no cutout named {name!r} to fix")
    if fix and args.get("clip") not in (None, old["clip"]):
        raise OpError(f"cutout {name!r} was made from clip {old['clip']!r}")
    if old is not None and not fix and not args.get("replace"):
        raise OpError(f"a cutout named {name!r} exists: fix true adds this hint to it, replace true starts over")
    c = _clip(old["clip"] if fix else _name(args, "clip"))
    files = _sequence_files(c)
    if fix:
        a, b = old["first_frame"], old["first_frame"] + len(old["frames"]) - 1
    else:
        a, b = (int(v) for v in _vec(args, "frames", [1, len(files)], 1, len(files), n=2))
        if b < a or b - a + 1 > MAX_FRAMES:
            raise OpError(f"frames must be [start, end] clip frames, at most {MAX_FRAMES}")
    hint = {"frame": _int(args, "frame", a, a, b)}
    for key in ("points", "avoid"):
        if args.get(key):
            hint[key] = [_vec({"p": q}, "p", None, 0, 1, n=2) for q in args[key]]
    if "box" in args:
        box = _vec(args, "box", None, 0, 1, n=4)
        if box[2] <= box[0] or box[3] <= box[1]:
            raise OpError("box must be [left, bottom, right, top], with right past left and top past bottom")
        hint["box"] = box
    words = args.get("words")
    if words is not None:
        if fix:
            raise OpError("fix takes points, avoid or box: words only find the subject at the start")
        if not isinstance(words, str) or not 1 <= len(words.strip()) <= 120:
            raise OpError("words must be 1 to 120 characters, for example \"red car\"")
        if "points" in hint or "box" in hint:
            raise OpError("give words, or points and box, not both")
        hint["words"] = words.strip()
    if not {"points", "box", "words"} & set(hint) and not (fix and "avoid" in hint):
        raise OpError("say where the subject is: points on it, a box around it, or words for it")
    root = _root()
    rel = []
    for f in files[a - 1: b]:
        real = os.path.realpath(f)
        if os.path.commonpath([real, root]) != root:
            raise OpError("the footage is outside the workspace: copy it in and clip_load it from there")
        rel.append(os.path.relpath(real, root).replace(os.sep, "/"))
    prompts = [p for p in old["prompts"] if p["frame"] != hint["frame"]] if fix else []
    same = next((p for p in old["prompts"] if p["frame"] == hint["frame"]), None) if fix else None
    if same:  # hints on one frame add up
        for key in ("points", "avoid"):
            if same.get(key) or hint.get(key):
                hint[key] = [*same.get(key, []), *hint.get(key, [])]
        hint = {**same, **hint}
    if fix and "words" not in hint and "box" not in args:
        kept = _keep(name, hint["frame"], c.size, hint)
        if kept:
            hint.update(kept)
        elif not {"points", "box"} & set(hint):
            raise OpError("avoid only says what to leave out: cutout_load the finished cutout first, so what is right on that frame is kept, or give a point on the subject too")
    prompts = sorted([*prompts, hint], key=lambda p: p["frame"])
    if len(prompts) > 64:
        raise OpError("a cutout takes hints on at most 64 frames")
    job = {"schema": SCHEMA, "name": name, "clip": c.name, "size": list(c.size), "first_frame": a, "frames": rel,
           "edges": _choice(args, "edges", old["edges"] if fix else "soft", ("hard", "soft", "fine")), "prompts": prompts}
    job["id"] = hashlib.sha256(json.dumps([job, time.time()], sort_keys=True).encode()).hexdigest()[:16]
    path = os.path.join(_folder(name, create=True), "job.json")
    with open(path + ".part", "w") as f:
        json.dump(job, f, indent=1)
    outputs.move(path + ".part", path)
    out = {"cutout": name, "clip": c.name, "frames": [a, b], "hints_on_frames": [p["frame"] for p in prompts], "edges": job["edges"], "job": path}
    if _helper():
        out["next"] = "the helper is running and will do this now: call cutout_load, which waits for it"
    else:
        out["next"] = "no helper is running. On the user's machine, run the command, then call cutout_load"
        out["command"] = f'python3 scripts/localcut.py "{name}" --workspace "{root}"'
        out["first_time"] = "it needs torch and transformers, and --download once to fetch SAM 2.1 (184 MB, free, Apache 2.0)"
    return out


# ------------------------------------------------------------- the result

def _outlines(a):
    """Closed outlines where cover crosses one half: [(points in pixels, signed area)], positive outside, negative holes."""
    p = np.pad(a, 1)  # a subject that runs off the picture still closes
    s = p > 0.5
    code = s[:-1, :-1] * 1 + s[:-1, 1:] * 2 + s[1:, 1:] * 4 + s[1:, :-1] * 8
    # For each kind of cell: which side the outline comes in by, and which it leaves by (0 bottom, 1 right, 2 top, 3 left), cover on the left.
    steps = {1: [(0, 3)], 2: [(1, 0)], 3: [(1, 3)], 4: [(2, 1)], 5: [(0, 1), (2, 3)], 6: [(2, 0)], 7: [(2, 3)],
             8: [(3, 2)], 9: [(0, 2)], 10: [(3, 0), (1, 2)], 11: [(1, 2)], 12: [(3, 1)], 13: [(0, 1)], 14: [(3, 0)]}
    todo = {}
    for y, x in zip(*np.nonzero((code > 0) & (code < 15))):
        for enter, leave in steps[int(code[y, x])]:
            todo[(int(y), int(x), enter)] = leave

    def at(y, x, side):
        (y0, x0), (y1, x1) = {0: ((y, x), (y, x + 1)), 1: ((y, x + 1), (y + 1, x + 1)), 2: ((y + 1, x), (y + 1, x + 1)), 3: ((y, x), (y + 1, x))}[side]
        u, v = float(p[y0, x0]), float(p[y1, x1])
        k = (0.5 - u) / (v - u) if u != v else 0.5
        return x0 + k * (x1 - x0) - 1, y0 + k * (y1 - y0) - 1

    move = {0: (-1, 0, 2), 1: (0, 1, 3), 2: (1, 0, 0), 3: (0, -1, 1)}
    rings = []
    while todo:
        (y, x, enter), leave = next(iter(todo.items()))
        ring = []
        while (y, x, enter) in todo:
            leave = todo.pop((y, x, enter))
            ring.append(at(y, x, leave))
            dy, dx, enter = move[leave]
            y, x = y + dy, x + dx
        if len(ring) >= 3:
            q = np.array(ring)
            r = np.roll(q, -1, 0)
            rings.append((q, float((q[:, 0] * r[:, 1] - r[:, 0] * q[:, 1]).sum() / 2)))
    return rings


def _even(ring, n):
    """n points evenly spaced along a closed outline."""
    q = np.vstack([ring, ring[:1]])
    d = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(q, axis=0).T))])
    t = np.linspace(0, d[-1], n, endpoint=False)
    return np.stack([np.interp(t, d, q[:, 0]), np.interp(t, d, q[:, 1])], 1)


def _line_up(ring, before):
    """Start the ring where it best matches the one before, so points keep their place on the subject."""
    a, b = ring - ring.mean(0), before - before.mean(0)
    # sum |a[i+k] - b[i]|^2 is smallest where the circular correlation is largest
    fa, fb = np.fft.fft(a[:, 0] + 1j * a[:, 1]), np.fft.fft(b[:, 0] + 1j * b[:, 1])
    k = int(np.argmax(np.fft.ifft(fa * np.conj(fb)).real))
    return np.roll(ring, -k, 0)


def _mask_from(name, clip, mattes, points, every, size):
    """An editable mask: one layer per piece of outline, with its shape keyed over time."""
    w, h = size
    squeeze = np.array(mask_space(w, h))
    least = max(12.0, w * h * 1e-4)
    frames = sorted(mattes)
    keyed = [f for i, f in enumerate(frames) if i % every == 0 or f == frames[-1]]
    pieces = []  # {"hole", "shape": {frame: ring}}
    skipped = 0
    for f in keyed:
        rings = []
        for ring, area in _outlines(mattes[f]):
            if abs(area) < least:
                skipped += 1
                continue
            rings.append((ring, area))
        rings.sort(key=lambda r: -abs(r[1]))
        free = [p for p in pieces if p["last"] is not None]
        for ring, area in rings:
            mid, reach = ring.mean(0), math.sqrt(abs(area))
            near = [(np.hypot(*(mid - p["last"].mean(0))), i) for i, p in enumerate(free) if p["hole"] == (area < 0)]
            best = min(near, default=None)
            if best is not None and best[0] < max(20, 0.8 * reach):
                p = free.pop(best[1])
            else:
                if len(pieces) >= 48:
                    skipped += 1
                    continue
                p = {"hole": area < 0, "shape": {}, "last": None}
                pieces.append(p)
            even = _even(ring, points)
            p["last"] = even if p["last"] is None else _line_up(even, p["last"])
            p["shape"][f] = p["last"]
        for p in free:
            p["last"] = None  # gone: if it comes back it is a new piece
    if not pieces:
        raise OpError("the mattes are empty: there is nothing to outline")
    pieces.sort(key=lambda p: p["hole"])  # holes are cut after everything solid is drawn
    m = bpy.data.masks.new(name)
    sc = _scene()
    offset, now = clip.frame_start - 1, sc.frame_current
    rows = []
    for i, p in enumerate(pieces):
        layer = m.layers.new(name=f"{'hole' if p['hole'] else 'shape'}.{i:02d}")
        layer.blend = "MERGE_SUBTRACT" if p["hole"] else "MERGE_ADD"
        sp = layer.splines.new()
        sp.use_cyclic = sp.use_fill = True
        sp.points.add(points - 1)
        rows.append((layer, sp, p["shape"]))
    win = bpy.context.window_manager.windows[0]
    area = max(win.screen.areas, key=lambda ar: ar.width * ar.height)
    old = area.type
    try:
        area.type = "CLIP_EDITOR"
        space = area.spaces.active
        space.clip, space.mode, space.mask = clip, "MASK", m
        region = next(r for r in area.regions if r.type == "WINDOW")
        for f in keyed:
            sc.frame_set(f + offset)
            for layer, sp, shape in rows:
                known = min(shape, key=lambda g: (abs(g - f), g))
                ring = shape[known]
                # Handles that aim along the outline, a third of the way to each neighbour.
                along = (np.roll(ring, -1, 0) - np.roll(ring, 1, 0)) / 6
                spots = [((r + 0.5) / (w, h) - 0.5) * squeeze + 0.5 for r in (ring, ring - along, ring + along)]
                for pt, co, left, right in zip(sp.points, *spots):
                    pt.handle_type = "FREE"
                    pt.co, pt.handle_left, pt.handle_right = co, left, right
            with bpy.context.temp_override(window=win, area=area, region=region, space_data=space, edit_mask=m, scene=sc):
                for layer, _sp, shape in rows:
                    m.active_layer_index = list(m.layers).index(layer)
                    bpy.ops.mask.select_all(action="SELECT")
                bpy.ops.mask.shape_key_insert()
        space.mode = "TRACKING"
    finally:
        area.type = old
        sc.frame_set(now)
    for layer, _sp, shape in rows:  # a piece that is not there on a frame is switched off
        if len(shape) == len(keyed):
            continue
        for f in keyed:
            on = f in shape
            layer.alpha = 1.0 if on else 0.0
            layer.keyframe_insert("alpha", frame=f + offset)
    if m.animation_data and m.animation_data.action:
        for curve in _curves(m.animation_data):
            for k in curve.keyframe_points:
                k.interpolation = "CONSTANT"
    m.frame_start, m.frame_end = frames[0] + offset, frames[-1] + offset
    return {"mask": m.name, "layers": len(rows), "points_each": points, "keyed_frames": len(keyed), "specks_left_out": skipped}


def _curves(anim):
    for layer in anim.action.layers:
        for strip in layer.strips:
            for bag in strip.channelbags:
                yield from bag.fcurves


def _sheet(path, files, mattes, frames):
    """A contact sheet: the subject as filmed, everything cut away in flat magenta."""
    tiles = []
    for f in frames:
        img = bpy.data.images.load(files[f - 1], check_existing=False)
        try:
            w, h = img.size
            px = np.empty(w * h * 4, dtype=np.float32)
            img.pixels.foreach_get(px)
        finally:
            bpy.data.images.remove(img)
        a = mattes[f][..., None]
        rgb = px.reshape(h, w, 4)[..., :3]
        k = max(1, round(w / 426))
        tiles.append((rgb * a + np.array([0.9, 0.1, 0.8]) * (0.75 + 0.25 * rgb.mean(2, keepdims=True)) * (1 - a))[::k, ::k])
    while len(tiles) % 3:
        tiles.append(np.zeros_like(tiles[0]))
    rows = [np.hstack(tiles[i: i + 3]) for i in range(0, len(tiles), 3)]
    pic = np.vstack(rows[::-1])  # Blender counts rows from the bottom
    out = bpy.data.images.new(".bgmcp cutout check", pic.shape[1], pic.shape[0])
    try:
        out.pixels.foreach_set(np.dstack([pic, np.ones(pic.shape[:2])]).astype(np.float32).ravel())
        save_image(out, path)
    finally:
        bpy.data.images.remove(out)


def op_cutout_load(args):
    name = _name(args, "name")
    job, folder = _job(name), _folder(name)
    until = time.monotonic() + _int(args, "wait_s", 45, 0, 3000)
    while True:
        failed = _read(os.path.join(folder, "failed.json"))
        if failed and failed.get("job") == job["id"]:
            raise OpError(f"the model could not do it: {str(failed.get('why'))[:300]}")
        res = _read(os.path.join(folder, "result.json"))
        if res and res.get("job") == job["id"] and res.get("schema") == SCHEMA:
            break
        busy = _helper()
        if busy is None:
            raise OpError(f"no mattes for {name!r} yet and no helper is running. On the user's machine: python3 scripts/localcut.py \"{name}\" --workspace \"{_root()}\"")
        if time.monotonic() >= until:
            return {"cutout": name, "state": "working", "helper": busy.get("doing") or "about to start", "next": "call cutout_load again"}
        progress(busy.get("doing") or f"waiting for {name}")
        time.sleep(0.5)
    c = _clip(job["clip"])
    files = _sequence_files(c)
    a, n = job["first_frame"], len(job["frames"])
    w, h = job["size"]
    rows = res.get("frames")
    if not isinstance(rows, list) or [r.get("frame") for r in rows if isinstance(r, dict)] != list(range(a, a + n)):
        raise OpError(f"the result does not hold one matte for each of the {n} frames: run the helper again")
    mattes, notes = {}, {}
    for r in rows:
        f = r["frame"]
        path = os.path.realpath(os.path.join(folder, f"matte_{f:04d}.png"))
        if os.path.dirname(path) != folder or not os.path.isfile(path):
            raise OpError(f"matte_{f:04d}.png is missing: run the helper again")
        with open(path, "rb") as fh:
            if hashlib.sha256(fh.read()).hexdigest() != r.get("sha256"):
                raise OpError(f"matte_{f:04d}.png changed after the model wrote it: run the helper again")
        m = _gray(path)
        if m.shape != (h, w):
            raise OpError(f"matte_{f:04d}.png is {m.shape[1]}x{m.shape[0]}, the footage is {w}x{h}")
        mattes[f] = m
        if f % 20 == 0:
            progress(f"checked {f - a + 1} of {n} mattes")
    # What an artist would look for when flipping through the mattes.
    solid = {f: m > 0.5 for f, m in mattes.items()}
    area = {f: float(s.mean()) for f, s in solid.items()}
    for f in range(a, a + n):
        if area[f] == 0:
            notes[f] = "nothing cut out"
        elif area[f] > 0.95:
            notes[f] = "nearly the whole picture"
        elif f > a and area[f - 1] > 0:
            ratio = area[f] / area[f - 1]
            both = float((solid[f] & solid[f - 1]).sum()) / max(1, int((solid[f] | solid[f - 1]).sum()))
            if not 0.7 < ratio < 1.43:
                notes[f] = f"size jumps to {round(100 * ratio)}% of the frame before"
            elif both < 0.4:
                notes[f] = "jumps to another place"
    clip_name = f"{name} matte"
    old = bpy.data.movieclips.get(clip_name)
    if old is not None:
        if "bgmcp_matte" not in old:
            raise OpError(f"a movie clip named {clip_name!r} exists that is not a cutout")
        old.name = ".old matte"
    mc = bpy.data.movieclips.load(os.path.join(folder, f"matte_{a:04d}.png"), check_existing=False)
    mc.name = clip_name
    mc.colorspace_settings.name = "Non-Color"  # cover is a number, not a colour: sRGB would thin every soft edge
    mc.frame_start = c.frame_start + a - 1
    mc["bgmcp_matte"] = {"first": a, "clip": c.name, "job": job["id"]}
    if old is not None:
        old.user_remap(mc)  # the compositor keeps working on the new mattes
        bpy.data.movieclips.remove(old)
    pick = sorted({a, a + n - 1, *list(notes)[:4], *(a + round(k * (n - 1) / 5) for k in range(6))})[:9]
    sheet = os.path.join(folder, "check.png")
    _sheet(sheet, files, mattes, pick)
    out = {"cutout": name, "matte_clip": mc.name, "frames": [a, a + n - 1], "model": str(res.get("model"))[:120], "seconds": res.get("seconds"),
           "area_percent": [round(100 * min(area.values()), 2), round(100 * max(area.values()), 2)],
           "look_at": [{"frame": f, "why": notes[f]} for f in sorted(notes)[:40]], "picture": sheet, "picture_frames": pick}
    if args.get("outline"):
        mname = _name(args, "outline")
        if bpy.data.masks.get(mname):
            if not args.get("replace"):
                raise OpError(f"a mask named {mname!r} exists (replace: true to rebuild it)")
            bpy.data.masks.remove(bpy.data.masks[mname])
        out["outline"] = _mask_from(mname, c, mattes, _int(args, "outline_points", 64, 8, 256), _int(args, "key_every", 1, 1, 50), (w, h))
    out["next"] = "compositor effect cutout keeps only the subject; in_front puts the filmed subject over your render" if not notes else \
        "look at picture on the frames listed; if they are wrong, cutout with fix true and a point on the subject (or avoid) on that frame"
    return out


OPS = {"cutout": op_cutout, "cutout_load": op_cutout_load}
