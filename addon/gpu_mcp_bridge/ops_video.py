"""Video editing and storyboarding: scenes, sequencer strips (movies, image
sequences, sound, scenes with camera override, colour, text, adjustment,
clips, masks), trimming, splitting, fades, transforms, colour modifiers,
transitions, timeline markers, storyboards (a camera per shot bound to
markers) and animatics (shots as scene strips with captions). Export with
the render toolset's render_animation (audio is muxed in automatically).

Same rules as ops.py: bounded arguments, workspace-only paths, no eval/exec.
"""

import math
import os
import re

import bpy

from . import hands
from .ops import OpError, _choice, _int, _look_at, _name, _num, _obj, _path, _scene, _vec

MOVIE_EXT = (".mp4", ".mov", ".mkv", ".webm", ".avi")
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".exr", ".webp", ".tif", ".tiff")
SOUND_EXT = (".wav", ".mp3", ".ogg", ".flac", ".aac", ".m4a")
MAX_CHANNEL = 128
MAX_FRAME = 1048574
BLENDS = {"replace": "REPLACE", "alpha_over": "ALPHA_OVER", "alpha_under": "ALPHA_UNDER", "add": "ADD",
          "subtract": "SUBTRACT", "multiply": "MULTIPLY", "screen": "SCREEN", "overlay": "OVERLAY",
          "darken": "DARKEN", "lighten": "LIGHTEN", "difference": "DIFFERENCE", "cross": "CROSS"}
MODIFIERS = {
    "bright_contrast": ("BRIGHT_CONTRAST", {"bright": ("bright", -100, 100), "contrast": ("contrast", -100, 100)}),
    "color_balance": ("COLOR_BALANCE", {}),
    "white_balance": ("WHITE_BALANCE", {}),
    "tonemap": ("TONEMAP", {"key": ("key", 0, 1), "gamma": ("gamma", 0.001, 3)}),
    "hue_correct": ("HUE_CORRECT", {}),
    "curves": ("CURVES", {}),
    "mask": ("MASK", {}),
    "compositor": ("COMPOSITOR", {}),
    "sound_equalizer": ("SOUND_EQUALIZER", {}),
    "pitch": ("PITCH", {"semitones": ("semitones", -12, 12), "cents": ("cents", -100, 100)}),
    "echo": ("ECHO", {"delay": ("delay", 0, 10), "feedback": ("feedback", 0, 1), "mix": ("mix", 0, 1)}),
}
COLOR_MODIFIERS = ("bright_contrast", "color_balance", "white_balance", "tonemap", "hue_correct", "curves", "mask", "compositor")
CURVE_KEYS = {"curves": {"red": 0, "green": 1, "blue": 2, "all": 3}, "hue_correct": {"hue": 0, "saturation": 1, "value": 2}}
MORE_KEYS = {"color_balance": ("lift", "gamma", "gain", "multiply"), "white_balance": ("white",), **CURVE_KEYS}
# Effect strips and how many strips each one works on.
EFFECTS = {"glow": 1, "blur": 1, "speed": 1, "alpha_over": 2, "alpha_under": 2, "add": 2, "subtract": 2, "multiply": 2,
           "color_mix": 2, "compositor": 2, "multicam": 0}
EFFECT_TYPES = {"blur": "GAUSSIAN_BLUR", "color_mix": "COLORMIX"}


def _sed(scene=None):
    sc = scene or _scene()
    return sc.sequence_editor or sc.sequence_editor_create()


def _modifier_plan(m, i):
    """The parts of a color modifier that are not single numbers, checked."""
    kind, plan = m["type"], {}
    for k in ("lift", "gamma", "gain"):
        if kind == "color_balance" and k in m:
            plan[k] = _vec(m, k, None, 0, 2)
    if kind == "color_balance" and "multiply" in m:
        plan["multiply"] = _num(m, "multiply", 1, 0, 20)
    if kind == "white_balance" and "white" in m:
        plan["white"] = _vec(m, "white", None, 0.001, 1)
    for k, at in CURVE_KEYS.get(kind, {}).items():
        if k not in m:
            continue
        pts = m[k]
        if not isinstance(pts, list) or not 2 <= len(pts) <= 32 or not all(isinstance(p, list) and len(p) == 2 for p in pts):
            raise OpError(f"modifiers[{i}].{k} must list 2 to 32 points [in, out]")
        pts = [_vec({"point": p}, "point", None, 0, 1, n=2) for p in pts]
        if any(b[0] - a[0] < 1e-3 for a, b in zip(pts, pts[1:])):
            raise OpError(f"modifiers[{i}].{k}: points must go from left to right")
        plan[at] = pts
    if "mask" in m:
        plan["mask"] = bpy.data.masks.get(_name(m, "mask"))
        if plan["mask"] is None:
            raise OpError(f"modifiers[{i}]: no mask named {m['mask']!r}")
    return plan


def _modifier_apply(m, plan):
    for k, v in plan.items():
        if k == "mask":
            m.input_mask_type, m.input_mask_id = "ID", v
        elif k == "multiply":
            m.color_multiply = v
        elif k == "white":
            m.white_value = v
        elif isinstance(k, str):
            m.color_balance.correction_method = "LIFT_GAMMA_GAIN"
            setattr(m.color_balance, k, v)
        else:
            points = m.curve_mapping.curves[k].points
            while len(points) > 2:
                points.remove(points[1])
            for p, at in zip(list(points), (v[0], v[-1])):
                p.location = at
            for at in v[1:-1]:
                points.new(*at)
            m.curve_mapping.update()


def _strip(name, scene=None):
    sc = scene or _scene()
    s = sc.sequence_editor.strips_all.get(name) if sc.sequence_editor else None
    if s is None:
        raise OpError(f"no strip named {name!r} in scene {sc.name!r}")
    return s


def _frame(args, key, default=None):
    return _int(args, key, default, 0, MAX_FRAME)


def _summary(s):
    row = {"name": s.name, "type": s.type.lower(), "channel": s.channel, "frames": [s.left_handle, s.right_handle]}
    if s.mute:
        row["mute"] = True
    if s.type == "MOVIE":
        row["source"] = bpy.path.abspath(s.filepath)
    elif s.type == "SOUND" and s.sound:
        row["source"] = bpy.path.abspath(s.sound.filepath)
    elif s.type == "SCENE" and s.scene:
        row["scene"] = s.scene.name
        if s.scene_camera:
            row["camera"] = s.scene_camera.name
    elif s.type == "TEXT":
        row["text"] = s.text[:60]
    return row


# ------------------------------------------------------------- scenes

def op_scene_use(args):
    name = _name(args, "name")
    sc = bpy.data.scenes.get(name)
    cur = _scene()
    if sc is None:
        if not args.get("create"):
            raise OpError(f"no scene named {name!r} (create: true to make one)")
        sc = bpy.data.scenes.new(name)
        r, cr = sc.render, cur.render
        r.resolution_x, r.resolution_y, r.fps = cr.resolution_x, cr.resolution_y, cr.fps
        sc.frame_start, sc.frame_end = cur.frame_start, cur.frame_end
    wm = bpy.context.window_manager
    if not wm or not len(wm.windows):
        raise OpError("no window to switch scenes in")
    wm.windows[0].scene = sc
    hands.works_here()
    return {"scene": sc.name, "scenes": [s.name for s in bpy.data.scenes][:32],
            "frames": [sc.frame_start, sc.frame_end], "size": [sc.render.resolution_x, sc.render.resolution_y]}


# ------------------------------------------------------------- strips

TEXT_ALIGN = {"left": "LEFT", "center": "CENTER", "right": "RIGHT"}


def op_strip_add(args):
    kind = _choice(args, "kind", None, ("movie", "image", "sound", "scene", "color", "text", "adjustment", "clip", "mask", "meta", *EFFECTS))
    inputs = args.get("inputs", [])
    if not isinstance(inputs, list) or len(inputs) > 64 or (inputs and kind != "meta" and kind not in EFFECTS):
        raise OpError("inputs lists the strips an effect or a meta strip works on")
    inputs = [_strip(i) for i in inputs]
    if kind in EFFECTS and len(inputs) != EFFECTS[kind] and not (kind == "compositor" and len(inputs) < 2):
        raise OpError(f"{kind} works on {EFFECTS[kind]} strip(s): name them in inputs")
    if kind == "meta" and not inputs:
        raise OpError("name the strips to group in inputs")
    sed = _sed()
    name = _name(args, "name")
    if sed.strips_all.get(name):
        raise OpError(f"a strip named {name!r} exists")
    ch = _int(args, "channel", 1, 1, MAX_CHANNEL)
    start = _frame(args, "start", _scene().frame_start)
    length = _int(args, "length", 48, 1, MAX_FRAME) if "length" in args or kind in ("color", "text", "adjustment") else None
    st = sed.strips
    if kind in ("movie", "image", "sound"):
        exts = {"movie": MOVIE_EXT, "image": IMAGE_EXT, "sound": SOUND_EXT}[kind]
        path = _path(args, "path", exts, must_exist=True)
        if kind == "movie":
            s = st.new_movie(name=name, filepath=path, channel=ch, frame_start=start)
            if args.get("with_sound", True):
                try:
                    snd = st.new_sound(name=f"{name} audio"[:63], filepath=path, channel=min(ch + 1, MAX_CHANNEL), frame_start=start)
                    if snd.duration <= 1:
                        st.remove(snd)
                except RuntimeError:
                    pass  # no audio stream
        elif kind == "sound":
            s = st.new_sound(name=name, filepath=path, channel=ch, frame_start=start)
            if "volume" in args:
                s.volume = _num(args, "volume", 1, 0, 100)
        else:
            s = st.new_image(name=name, filepath=path, channel=ch, frame_start=start)
            if args.get("sequence"):
                folder, base = os.path.split(path)
                stem, ext = os.path.splitext(base)
                m = re.match(r"^(.*?)(\d+)$", stem)
                if not m:
                    st.remove(s)
                    raise OpError("sequence: the file name needs a frame number (shot_0001.png)")
                pat = re.escape(m.group(1)) + r"(\d+)" + re.escape(ext) + "$"
                rest = sorted((int(re.match(pat, f, re.I).group(1)), f) for f in os.listdir(folder)
                              if re.match(pat, f, re.I) and f != base)
                for _n, f in rest[:20000]:
                    s.elements.append(f)
            elif length:
                s.right_handle = s.left_handle + length
    elif kind == "scene":
        scn = bpy.data.scenes.get(_name(args, "scene"))
        if scn is None or scn == _scene():
            raise OpError("scene must name another scene")
        cam = None
        if args.get("camera"):
            cam = _obj(_name(args, "camera"))
            if cam.type != "CAMERA":
                raise OpError(f"{cam.name} is not a camera")
        s = st.new_scene(name=name, scene=scn, channel=ch, frame_start=start)
        if cam:
            s.scene_camera = cam
        if "scene_frames" in args:
            a, b = _vec(args, "scene_frames", None, 0, MAX_FRAME, n=2)
            if b < a:
                raise OpError("scene_frames end must not be before start")
            s.frame_offset_start = int(a) - scn.frame_start
            s.frame_offset_end = max(0, scn.frame_end - int(b))
            s.frame_start = start - s.frame_offset_start
    elif kind == "clip":
        clip = bpy.data.movieclips.get(_name(args, "clip"))
        if clip is None:
            raise OpError("no such movie clip")
        s = st.new_clip(name=name, clip=clip, channel=ch, frame_start=start)
    elif kind == "mask":
        mask = bpy.data.masks.get(_name(args, "mask"))
        if mask is None:
            raise OpError("no such mask")
        s = st.new_mask(name=name, mask=mask, channel=ch, frame_start=start)
    elif kind == "meta":
        s = st.new_meta(name=name, channel=ch, frame_start=min(i.left_handle for i in inputs))
        for i in inputs:
            if i.name not in s.strips:  # Blender brings strips joined by a transition along together
                i.move_to_meta(s)
        s.right_handle = max(i.right_handle for i in s.strips)  # a new group is one frame long until told otherwise
    elif kind in EFFECTS:
        s = st.new_effect(name=name, type=EFFECT_TYPES.get(kind, kind.upper()), channel=ch, frame_start=start, length=length or 48,
                          **{f"input{n + 1}": i for n, i in enumerate(inputs)})
    else:
        etype = {"color": "COLOR", "text": "TEXT", "adjustment": "ADJUSTMENT"}[kind]
        plan = {}
        if kind == "color":
            plan["color"] = _vec(args, "color", [0, 0, 0], 0, 1)
        if kind == "text":
            txt = args.get("text")
            if not isinstance(txt, str) or not 1 <= len(txt) <= 2000:
                raise OpError("text must be 1 to 2000 characters")
            plan["text"] = txt
            plan["font_size"] = _num(args, "font_size", 60, 1, 2000)
            plan["location"] = _vec(args, "location", [0.5, 0.1], -1, 2, n=2)
            plan["alignment_x"] = TEXT_ALIGN[_choice(args, "align", "center", tuple(TEXT_ALIGN))]
            plan["anchor_x"] = plan["alignment_x"]
            if "text_color" in args:
                plan["color"] = (*_vec(args, "text_color", None, 0, 1), 1)
            if "wrap_width" in args:
                plan["wrap_width"] = _num(args, "wrap_width", 1, 0, 1)
            for flag in ("outline", "shadow", "box", "bold"):
                if args.get(flag):
                    plan[f"use_{flag}"] = True
        s = st.new_effect(name=name, type=etype, channel=ch, frame_start=start, length=length)
        for k, v in plan.items():
            setattr(s, k, v)
        if kind == "color":
            s.blend_type = "REPLACE"
        else:
            s.blend_type = "ALPHA_OVER"
    if length and kind in ("movie", "scene", "clip", "mask", "sound"):
        s.right_handle = s.left_handle + (min(length, s.right_handle - s.left_handle) if kind != "scene" else length)
    _fit_scene(args)
    return _summary(s)


def _fit_scene(args):
    if args.get("fit_scene", True):
        sc = _scene()
        strips = list(sc.sequence_editor.strips_all) if sc.sequence_editor else []
        if strips:
            sc.frame_start = min(s.left_handle for s in strips)
            sc.frame_end = max(s.right_handle for s in strips) - 1


def _fade(s, frames, inward):
    prop = "volume" if s.type == "SOUND" else "blend_alpha"
    full = getattr(s, prop)
    a, b = (s.left_handle, s.left_handle + frames) if inward else (s.right_handle - frames, s.right_handle)
    for f, v in ((a, 0.0 if inward else full), (b, full if inward else 0.0)):
        setattr(s, prop, v)
        s.keyframe_insert(prop, frame=f)
    setattr(s, prop, full)


def op_strip_edit(args):
    s = _strip(_name(args, "name"))
    if args.get("remove"):
        n = s.name
        _scene().sequence_editor.strips.remove(s)
        _fit_scene(args)
        return {"removed": n}
    plan = []
    if "channel" in args:
        plan.append(("channel", _int(args, "channel", 1, 1, MAX_CHANNEL)))
    if "start" in args:
        plan.append(("start", _frame(args, "start")))
    if "trim" in args:
        a, b = _vec(args, "trim", None, 0, MAX_FRAME, n=2)
        if b <= a:
            raise OpError("trim must be [first frame, frame after last] inside the strip")
        plan.append(("trim", (int(a), int(b))))
    if "mute" in args:
        plan.append(("mute", bool(args["mute"])))
    if "opacity" in args:
        plan.append(("blend_alpha", _num(args, "opacity", 1, 0, 1)))
    if "blend" in args:
        plan.append(("blend_type", BLENDS[_choice(args, "blend", None, tuple(BLENDS))]))
    if "volume" in args:
        if s.type not in ("SOUND", "SCENE"):
            raise OpError("volume is for sound and scene strips")
        plan.append(("volume", _num(args, "volume", 1, 0, 100)))
    if "pan" in args:
        if s.type != "SOUND":
            raise OpError("pan is for sound strips")
        plan.append(("pan", _num(args, "pan", 0, -2, 2)))
    if "reverse" in args:
        plan.append(("use_reverse_frames", bool(args["reverse"])))
    if "saturation" in args:
        plan.append(("color_saturation", _num(args, "saturation", 1, 0, 20)))
    if "multiply" in args:
        plan.append(("color_multiply", _num(args, "multiply", 1, 0, 20)))
    tr = None
    if "transform" in args:
        t = args["transform"]
        if not isinstance(t, dict) or set(t) - {"offset", "scale", "rotation_deg"}:
            raise OpError("transform takes offset [x, y] px, scale [x, y], rotation_deg")
        tr = {}
        if "offset" in t:
            tr["offset_x"], tr["offset_y"] = _vec(t, "offset", None, -100000, 100000, n=2)
        if "scale" in t:
            tr["scale_x"], tr["scale_y"] = _vec(t, "scale", None, 0, 100, n=2)
        if "rotation_deg" in t:
            tr["rotation"] = math.radians(_num(t, "rotation_deg", 0, -3600, 3600))
    fade_in = _int(args, "fade_in", 0, 0, 100000) if "fade_in" in args else None
    fade_out = _int(args, "fade_out", 0, 0, 100000) if "fade_out" in args else None
    mods = args.get("modifiers")
    mplan = []
    if mods is not None:
        if not isinstance(mods, list) or len(mods) > 16:
            raise OpError("modifiers must list up to 16 modifiers")
        for i, m in enumerate(mods):
            if not isinstance(m, dict) or m.get("type") not in MODIFIERS:
                raise OpError(f"modifiers[{i}].type must be one of: {', '.join(MODIFIERS)}")
            mtype, keys = MODIFIERS[m["type"]]
            extra = set(m) - set(keys) - {"type"} - set(MORE_KEYS.get(m["type"], ())) - ({"mask"} if m["type"] in COLOR_MODIFIERS else set())
            if extra:
                raise OpError(f"modifiers[{i}] ({m['type']}) does not take {', '.join(sorted(extra))}")
            mplan.append((mtype, {attr: _num(m, k, 0, lo, hi) for k, (attr, lo, hi) in keys.items() if k in m}, _modifier_plan(m, i)))
    if not plan and tr is None and fade_in is None and fade_out is None and mods is None:
        raise OpError("give at least one change")
    for k, v in plan:
        if k == "start":
            s.frame_start = v - (s.left_handle - s.frame_start)
        elif k == "trim":
            a, b = v
            if not (s.frame_start <= a < b <= s.frame_start + s.frame_duration) and s.type not in ("COLOR", "TEXT", "ADJUSTMENT"):
                raise OpError(f"trim must lie inside the strip's content {s.frame_start}-{s.frame_start + s.frame_duration}")
            s.left_handle, s.right_handle = a, b
        else:
            setattr(s, k, v)
    if tr:
        for k, v in tr.items():
            setattr(s.transform, k, v)
    if mods is not None:
        for m in list(s.modifiers):
            s.modifiers.remove(m)
        for i, (mtype, vals, more) in enumerate(mplan):
            m = _sound_modifier(s, mtype) if s.type == "SOUND" else s.modifiers.new(name=f"{mtype.lower()}.{i}", type=mtype)
            for k, v in vals.items():
                setattr(m, k, v)
            _modifier_apply(m, more)
    if fade_in:
        _fade(s, fade_in, True)
    if fade_out:
        _fade(s, fade_out, False)
    _fit_scene(args)
    return _summary(s)


def _sound_modifier(s, mtype):
    """Blender 5.3 only adds these through the editor's own operator."""
    from .ops_rna import _editor
    op = "sequencer.strip_modifier_add"
    ed, before = _sed(), [(x, x.select) for x in _sed().strips_all]
    for x, _ in before:
        x.select = x == s
    ed.active_strip = s
    try:
        with _editor(op, None, None) as ctx, bpy.context.temp_override(**(ctx or {})):
            bpy.ops.sequencer.strip_modifier_add(type=mtype)
    except (RuntimeError, TypeError) as e:
        raise OpError(f"{s.name} is a sound: it takes sound_equalizer, pitch or echo ({str(e).strip()[:120]})")
    finally:
        for x, was in before:
            x.select = was
    return s.modifiers[-1]


def op_strip_split(args):
    s = _strip(_name(args, "name"))
    f = _frame(args, "frame")
    if not s.left_handle < f < s.right_handle:
        raise OpError(f"frame must be inside the strip ({s.left_handle + 1}-{s.right_handle - 1})")
    method = _choice(args, "method", "soft", ("soft", "hard")).upper()
    right = s.split(frame=f, split_method=method)
    if right is None:
        raise OpError("Blender could not split that strip")
    return {"left": _summary(s), "right": _summary(right)}


def op_transition(args):
    a = _strip(_name(args, "from"))
    b = _strip(_name(args, "to"))
    if a == b:
        raise OpError("from and to must differ")
    kind = _choice(args, "kind", "cross", ("cross", "gamma_cross", "wipe")).upper()
    length = _int(args, "length", 12, 1, 10000)
    overlap = a.right_handle - b.left_handle
    if overlap < length:
        if not args.get("make_overlap", True):
            raise OpError(f"the strips overlap by {max(0, overlap)} frames; {length} needed")
        shift = length - overlap
        if b.channel == a.channel:
            b.channel = min(a.channel + 1, MAX_CHANNEL)
        b.frame_start -= shift
    sed = _scene().sequence_editor
    ch = min(max(a.channel, b.channel) + 1, MAX_CHANNEL)
    taken = {s.channel for s in sed.strips_all if s.left_handle < b.left_handle + length and s.right_handle > b.left_handle}
    while ch in taken and ch < MAX_CHANNEL:
        ch += 1
    name = _name(args, "name", required=False) or f"{kind.title()} {a.name}>{b.name}"[:63]
    e = sed.strips.new_effect(name=name, type=kind, channel=ch, frame_start=b.left_handle, length=length, input1=a, input2=b)
    if kind == "WIPE":
        e.transition_type = _choice(args, "wipe_type", "single", ("single", "double", "iris", "clock")).upper()
    _fit_scene(args)
    return {"transition": e.name, "kind": kind.lower(), "frames": [e.left_handle, e.right_handle], "to_start": b.left_handle}


def op_vse_info(args):
    sc = bpy.data.scenes.get(_name(args, "scene")) if args.get("scene") else _scene()
    if sc is None:
        raise OpError("no such scene")
    strips = sorted(sc.sequence_editor.strips_all, key=lambda s: (s.left_handle, s.channel)) if sc.sequence_editor else []
    markers = sorted(sc.timeline_markers, key=lambda m: m.frame)
    return {"scene": sc.name, "frames": [sc.frame_start, sc.frame_end], "fps": sc.render.fps,
            "strips": [_summary(s) for s in strips][:200],
            "markers": [{"name": m.name, "frame": m.frame, **({"camera": m.camera.name} if m.camera else {})} for m in markers][:200]}


# ------------------------------------------------------------- markers and storyboards

def op_markers(args):
    sc = _scene()
    adds = args.get("add", [])
    if not isinstance(adds, list) or len(adds) > 512:
        raise OpError("add must list up to 512 markers")
    plan = []
    for i, m in enumerate(adds):
        if not isinstance(m, dict) or set(m) - {"name", "frame", "camera"}:
            raise OpError(f"add[{i}] takes name, frame, camera")
        cam = None
        if m.get("camera"):
            cam = _obj(_name(m, "camera"))
            if cam.type != "CAMERA":
                raise OpError(f"{cam.name} is not a camera")
        plan.append((_name(m, "name"), _frame(m, "frame"), cam))
    if args.get("clear"):
        sc.timeline_markers.clear()
    for n in args.get("remove", []) or []:
        mk = sc.timeline_markers.get(n)
        if mk:
            sc.timeline_markers.remove(mk)
    for n, f, cam in plan:
        mk = sc.timeline_markers.new(n, frame=f)
        mk.camera = cam
    return {"markers": [{"name": m.name, "frame": m.frame, **({"camera": m.camera.name} if m.camera else {})}
                        for m in sorted(sc.timeline_markers, key=lambda m: m.frame)][:200]}


SHOT_KEYS = {"name", "length", "location", "target", "lens_mm", "caption"}


def op_storyboard(args):
    sc = _scene()
    shots = args.get("shots")
    if not isinstance(shots, list) or not 1 <= len(shots) <= 200:
        raise OpError("shots must list 1 to 200 shots")
    start = _frame(args, "start", 1)
    plan = []
    f = start
    names = set()
    for i, sh in enumerate(shots):
        if not isinstance(sh, dict):
            raise OpError(f"shots[{i}] must be an object")
        extra = set(sh) - SHOT_KEYS
        if extra:
            raise OpError(f"shots[{i}] does not take {', '.join(sorted(extra))}")
        n = _name(sh, "name")
        if n in names:
            raise OpError(f"shot name {n!r} is used twice")
        names.add(n)
        ln = _int(sh, "length", 48, 1, 100000)
        loc = _vec(sh, "location", [0, -8, 2])
        tgt = _vec(sh, "target", [0, 0, 1])
        lens = _num(sh, "lens_mm", 50, 1, 5000)
        cap = sh.get("caption")
        if cap is not None and (not isinstance(cap, str) or len(cap) > 500):
            raise OpError(f"shots[{i}].caption must be up to 500 characters")
        plan.append((n, f, ln, loc, tgt, lens, cap))
        f += ln
    anim = _name(args, "animatic", required=False)
    if anim and anim == sc.name:
        raise OpError("animatic must be a different scene name")
    cross = _int(args, "crossfade", 0, 0, 1000)
    made = []
    for n, f0, ln, loc, tgt, lens, cap in plan:
        cname = f"{n} cam"[:63]
        cam = bpy.data.objects.get(cname)
        if cam is None or cam.type != "CAMERA":
            cam = bpy.data.objects.new(cname, bpy.data.cameras.new(cname))
            sc.collection.objects.link(cam)
        cam.data.lens = lens
        cam.location = loc
        _look_at(cam, tgt)
        mk = sc.timeline_markers.get(n) or sc.timeline_markers.new(n, frame=f0)
        mk.frame, mk.camera = f0, cam
        made.append({"shot": n, "frames": [f0, f0 + ln - 1], "camera": cam.name})
    sc.frame_start, sc.frame_end = start, f - 1
    sc.camera = bpy.data.objects[made[0]["camera"]]
    out = {"scene": sc.name, "frames": [start, f - 1], "shots": made}
    if anim:
        a = bpy.data.scenes.get(anim)
        if a is not None:
            if a.sequence_editor:
                for s in list(a.sequence_editor.strips):
                    a.sequence_editor.strips.remove(s)
        else:
            a = bpy.data.scenes.new(anim)
        a.render.resolution_x, a.render.resolution_y, a.render.fps = sc.render.resolution_x, sc.render.resolution_y, sc.render.fps
        st = _sed(a).strips
        pos = start
        prev = None
        for k, (n, f0, ln, _l, _t, _lens, cap) in enumerate(plan):
            ch = 1 + (k % 2) if cross else 1
            s = st.new_scene(name=n, scene=sc, channel=ch, frame_start=pos - (f0 - sc.frame_start))
            s.scene_camera = bpy.data.objects[made[k]["camera"]]
            s.left_handle, s.right_handle = pos, pos + ln + (cross if k < len(plan) - 1 else 0)
            if cross and prev is not None:
                st.new_effect(name=f"X {prev.name}>{n}"[:63], type="CROSS", channel=3, frame_start=pos, length=cross, input1=prev, input2=s)
            if cap:
                t = st.new_effect(name=f"{n} caption"[:63], type="TEXT", channel=4, frame_start=pos, length=ln)
                t.text, t.font_size, t.location, t.use_box, t.blend_type = cap, max(16, a.render.resolution_y // 14), (0.5, 0.06), True, "ALPHA_OVER"
                # Anchor the box by its bottom centre and wrap, so long captions grow upward instead of off the frame.
                t.anchor_x, t.anchor_y, t.alignment_x, t.wrap_width = "CENTER", "BOTTOM", "CENTER", 0.9
            prev = s
            pos += ln
        a.frame_start, a.frame_end = start, pos - 1 + (0 if not cross else 0)
        out["animatic"] = a.name
        out["animatic_frames"] = [a.frame_start, a.frame_end]
    return out


OPS = {
    "scene_use": op_scene_use,
    "strip_add": op_strip_add,
    "strip_edit": op_strip_edit,
    "strip_split": op_strip_split,
    "transition": op_transition,
    "vse_info": op_vse_info,
    "markers": op_markers,
    "storyboard": op_storyboard,
}
