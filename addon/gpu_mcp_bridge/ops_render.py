"""Rendering and compositing: animation to video or image sequences, render
passes to multilayer EXR, camera lens and depth of field, light rigs, sky and
HDRI worlds, scene-level render settings and compositor effect chains.

Same rules as ops.py: bounded arguments, workspace-only paths, no eval/exec.
"""

import math
import os
import sys
import time
import unicodedata

import bpy
import mathutils

from .ops import OpError, _choice, _configure_render, _int, _name, _num, _obj, _path, _render_format, _render_used, _scene, _sequencer_strips, _vec, _wrote, by_steps
from . import frame_jobs
from .outputs import staged
from .playback import Playback
from .render_scope import Scope

VIDEO_EXT = {".mp4": ("MPEG4", "H264"), ".mkv": ("MKV", "H264"), ".webm": ("WEBM", "WEBM"), ".mov": ("QUICKTIME", "PRORES")}
SEQ_FORMATS = {"png": "PNG", "jpeg": "JPEG", "exr": "OPEN_EXR", "webp": "WEBP"}
PASSES = {
    "z": "use_pass_z", "mist": "use_pass_mist", "normal": "use_pass_normal", "position": "use_pass_position",
    "vector": "use_pass_vector", "uv": "use_pass_uv", "ao": "use_pass_ambient_occlusion", "emit": "use_pass_emit",
    "environment": "use_pass_environment", "shadow": "use_pass_shadow", "object_index": "use_pass_object_index",
    "material_index": "use_pass_material_index", "diffuse_direct": "use_pass_diffuse_direct",
    "diffuse_indirect": "use_pass_diffuse_indirect", "diffuse_color": "use_pass_diffuse_color",
    "glossy_direct": "use_pass_glossy_direct", "glossy_indirect": "use_pass_glossy_indirect",
    "glossy_color": "use_pass_glossy_color", "cryptomatte_object": "use_pass_cryptomatte_object",
    "cryptomatte_material": "use_pass_cryptomatte_material",
}
RIG_PREFIX = "Rig "
COMP_GROUP = "Compositor (bgmcp)"
MAX_FRAMES = 20000


def _kelvin(k):
    """Approximate RGB of a black body (Tanner Helland's fit), 1000-40000 K."""
    t = k / 100.0
    r = 255 if t <= 66 else 329.698727446 * (t - 60) ** -0.1332047592
    g = 99.4708025861 * math.log(t) - 161.1195681661 if t <= 66 else 288.1221695283 * (t - 60) ** -0.0755148492
    b = 255 if t >= 66 else (0 if t <= 19 else 138.5177312231 * math.log(t - 10) - 305.0447927307)
    return [max(0.0, min(1.0, c / 255.0)) for c in (r, g, b)]


# ------------------------------------------------------------- animation

def _distinct_outputs(names):
    seen = set()
    for name in names:
        # Default macOS and Windows volumes can alias case-only variants.
        key = unicodedata.normalize("NFC", name.casefold()) if sys.platform in ("darwin", "win32") else name
        if key in seen:
            raise OpError("frame output paths collide. Choose distinct view suffixes.")
        seen.add(key)


def _frame_paths(r, prefix, file_format, frames):
    # Expand Blender's numbering and suffixes before changing the user's scene.
    # Switching file formats even temporarily can reset their FFmpeg preset.
    with bpy.data.temp_data() as data:
        tmp = data.scenes.new("Frame paths").render
        tmp.filepath = prefix
        tmp.use_file_extension = True
        _render_format(tmp.image_settings, file_format)
        views = [""]
        if r.use_multiview and r.image_settings.views_format == "INDIVIDUAL":
            tmp.use_multiview = True
            tmp.views_format = "MULTIVIEW"
            tmp.image_settings.views_format = "INDIVIDUAL"
            active = r.stereo_views if r.views_format == "STEREO_3D" else r.views
            views = []
            for v in active:
                if v.use:
                    copy = tmp.views.get(v.name) or tmp.views.new(v.name)
                    copy.file_suffix = v.file_suffix
                    views.append(copy.name)
        paths = [(f, tmp.frame_path(frame=f, view=v)) for f in frames for v in views]
    _distinct_outputs(path for _, path in paths)
    for _, path in paths:
        if os.path.islink(path) or _path({"frames": path}, "frames", ()) != path:
            raise OpError("frame output must be a regular path inside the workspace")
    return paths


@by_steps
def op_render_animation(args):
    with Scope(_scene(), args.get("isolated"), args) as scope:
        out = yield from _render_animation(args)
    if scope.changed:
        out["scene_changed"] = True
    return out


def _render_animation(args):
    video = args.get("video")
    frames = args.get("frames")
    if bool(video) == bool(frames):
        raise OpError("give either video (.mp4, .mkv, .webm, .mov) or frames (a path prefix for an image sequence)")
    sc = _scene()
    start = _int(args, "start", sc.frame_start, 0, 1048574)
    end = _int(args, "end", sc.frame_end, 0, 1048574)
    step = _int(args, "step", 1, 1, 100)
    if video and step > 1:
        raise OpError("Video requires step=1 to preserve timing. Use frames for stepped image sequences.")
    if end < start or (end - start) // step + 1 > MAX_FRAMES:
        raise OpError(f"end must be after start, at most {MAX_FRAMES} frames")
    fps = _int(args, "fps", sc.render.fps, 1, 240)
    r = sc.render
    if video:
        out = _path(args, "video", tuple(VIDEO_EXT))
        quality = _choice(args, "quality", "HIGH", ("LOSSLESS", "PERC_LOSSLESS", "HIGH", "MEDIUM", "LOW", "VERYLOW", "LOWEST"))
    else:
        prefix = _path(args, "frames", ())
        kind = _choice(args, "format", "png", tuple(SEQ_FORMATS))
        paths = _frame_paths(r, prefix, SEQ_FORMATS[kind], range(start, end + 1, step))
    engine, device = _configure_render(args, override_strip_engines=bool(args.get("engine")), across_frames=True)
    used = _render_used(sc)
    old = (sc.frame_start, sc.frame_end, sc.frame_step, r.fps, r.filepath, r.use_file_extension)
    was_frame = sc.frame_current
    fmt = r.image_settings
    strips = _sequencer_strips(sc)
    if video:
        container, codec = VIDEO_EXT[os.path.splitext(out)[1].lower()]
        _render_format(fmt, "FFMPEG", "VIDEO")
        r.ffmpeg.format = container
        r.ffmpeg.codec = codec
        has_audio = any(x.type in ("SOUND", "SCENE") and not x.mute for x in strips)
        r.ffmpeg.audio_codec = ("OPUS" if container == "WEBM" else "AAC") if has_audio else "NONE"
        if hasattr(r.ffmpeg, "constant_rate_factor"):
            r.ffmpeg.constant_rate_factor = quality
        fmt.color_mode = "RGBA" if (r.film_transparent and codec in ("WEBM", "PRORES")) else "RGB"
        if codec == "WEBM" and r.film_transparent:
            r.ffmpeg.ffmpeg_preset = "GOOD"
        r.use_file_extension = False
        r.filepath = out
    else:
        _render_format(fmt, SEQ_FORMATS[kind])
        if kind in ("png", "webp", "exr"):
            fmt.color_mode = "RGBA" if r.film_transparent else "RGB"
        r.use_file_extension = True
        r.filepath = prefix
    # Scene strips (an animatic) render with their own scene's engine; the engine asked for applies to them too.
    strip_engines = {}
    if args.get("engine"):
        for x in strips:
            if x.type == "SCENE" and x.scene and x.scene != sc and x.scene.name not in strip_engines:
                strip_engines[x.scene.name] = (x.scene, x.scene.render.engine)
                x.scene.render.engine = r.engine
    t0 = time.monotonic()
    try:
        sc.frame_start, sc.frame_end, sc.frame_step, r.fps = start, end, step, fps
        if video:
            Playback(sc).to(end)
            with staged(out) as part:
                r.filepath = part
                yield {"animation": True}, {"at": 1, "of": end - start + 1}
                _wrote(part, "video")
        else:
            files, kept, kept_frames, reuse = yield from frame_jobs.render(sc, args, paths, prefix)
    except RuntimeError as e:
        raise OpError(f"render failed: {str(e)[:300]}")
    finally:
        sc.frame_start, sc.frame_end, sc.frame_step, r.fps, r.filepath, r.use_file_extension = old
        if sc.frame_current != was_frame:
            sc.frame_set(was_frame)
        for s2, eng in strip_engines.values():
            s2.render.engine = eng
        _render_format(fmt, "PNG")
    secs = round(time.monotonic() - t0, 2)
    n = (end - start) // step + 1
    if video:
        if not os.path.isfile(out):
            raise OpError("no video was written (this Blender may lack FFmpeg)")
        return {"video": out, "frames": n, "fps": fps, "fps_base": r.fps_base, "codec": codec,
                "bytes": os.path.getsize(out), "engine": engine, **used, "device": device["device"], "seconds": secs}
    result = {"frames": n, "files": files[:20], "written": len(files),
              "engine": engine, **used, "device": device["device"], "seconds": secs}
    if reuse:
        result["reuse"] = reuse
        result["files"] = [p for f, p in paths if os.path.isfile(p)][:20]
    if kept:
        result["kept"], result["kept_files"] = kept_frames, kept[:20]
        result["note"] = (f"{kept_frames} frames were finished by the same call before and are unchanged, so they were not rendered again"
                          if files else "the same call has already finished and nothing has changed since, so nothing was rendered again")
    return result


# ------------------------------------------------------------- passes

@by_steps
def op_render_passes(args):
    with Scope(_scene(), args.get("isolated"), args) as scope:
        out = yield from _render_passes(args)
    if scope.changed:
        out["scene_changed"] = True
    return out


def _render_passes(args):
    out = _path(args, "output", (".exr",))
    wanted = args.get("passes")
    if not isinstance(wanted, list) or not 1 <= len(wanted) <= len(PASSES):
        raise OpError(f"passes must list some of: {', '.join(PASSES)}")
    bad = [p for p in wanted if p not in PASSES]
    if bad:
        raise OpError(f"unknown pass {bad[0]!r}; options: {', '.join(PASSES)}")
    if "shadow" in wanted and (args.get("engine", "cycles") == "cycles"):
        raise OpError("Cycles makes no shadow pass in this Blender: ask for shadow with engine eevee, or divide diffuse_direct by diffuse_color, which leaves light and shadow")
    engine, _device = _configure_render(args)
    sc = _scene()
    used = _render_used(sc)
    vl = bpy.context.view_layer
    old = {p: getattr(vl, PASSES[p]) for p in wanted}
    if "mist" in wanted and sc.world:
        sc.world.mist_settings.depth = _num(args, "mist_depth", 25, 0.01, 1e5)
    for p in wanted:
        setattr(vl, PASSES[p], True)
    fmt = sc.render.image_settings
    depth = fmt.color_depth
    _render_format(fmt, "OPEN_EXR_MULTILAYER", "MULTI_LAYER_IMAGE")
    fmt.color_depth = "32" if args.get("full_float") else "16"
    try:
        with staged(out) as part:
            sc.render.filepath = part
            yield {"write_still": True}, {}
            _wrote(part)
    except RuntimeError as e:
        raise OpError(f"render failed: {str(e)[:300]}")
    finally:
        for p, v in old.items():
            setattr(vl, PASSES[p], v)
        _render_format(fmt, "PNG")
        sc.render.filepath = out
        fmt.color_depth = depth if depth in ("8", "16") else "8"  # or every later PNG has 16 bits
    with open(out, "rb") as f:
        head = f.read(65536)
    chans = _exr_channels(head)
    return {"output": out, "engine": engine, **used, "channels": chans[:80], "bytes": os.path.getsize(out)}


def _exr_channels(head):
    """Channel names from every part header of an OpenEXR file (multipart aware)."""
    tag = b"channels\x00chlist\x00"
    names, start = [], 0
    while True:
        i = head.find(tag, start)
        if i < 0:
            break
        j = i + len(tag) + 4
        while j < len(head) and head[j] != 0:
            k = head.find(b"\x00", j)
            if k < 0:
                break
            n = head[j:k].decode("utf-8", "replace")
            if n not in names:
                names.append(n)
            j = k + 1 + 16
        start = j
    return names


# ------------------------------------------------------------- camera and lights

def op_camera_lens(args):
    cam = _obj(_name(args, "camera")) if args.get("camera") else _scene().camera
    if cam is None or cam.type != "CAMERA":
        raise OpError("needs a camera (set_camera first, or name one)")
    c = cam.data
    plan = {}
    if args.get("type") is not None:
        kind = _choice(args, "type", None, ("perspective", "orthographic", "panoramic"))
        plan["type"] = {"perspective": "PERSP", "orthographic": "ORTHO", "panoramic": "PANO"}[kind]
    if "lens_mm" in args:
        plan["lens"] = _num(args, "lens_mm", 50, 1, 5000)
    if "sensor_mm" in args:
        plan["sensor_width"] = _num(args, "sensor_mm", 36, 1, 100)
    if "ortho_scale" in args:
        plan["ortho_scale"] = _num(args, "ortho_scale", 6, 0.001, 1e5)
    if "clip" in args:
        lo, hi = _vec(args, "clip", None, 1e-5, 1e7, n=2)
        if hi <= lo:
            raise OpError("clip end must be beyond clip start")
        plan["clip_start"], plan["clip_end"] = lo, hi
    if "shift" in args:
        plan["shift_x"], plan["shift_y"] = _vec(args, "shift", None, -10, 10, n=2)
    dof = args.get("dof")
    dplan = None
    if dof is not None:
        if dof is False:
            dplan = {"use_dof": False}
        elif isinstance(dof, dict):
            dplan = {"use_dof": True, "aperture_fstop": _num(dof, "fstop", 2.8, 0.1, 128)}
            if dof.get("focus_object"):
                dplan["focus_object"] = _obj(_name(dof, "focus_object"))
            else:
                dplan["focus_object"] = None
                dplan["focus_distance"] = _num(dof, "distance", 10, 0, 1e5)
        else:
            raise OpError("dof must be false or {focus_object | distance, fstop}")
    was = c.type
    for k, v in plan.items():
        setattr(c, k, v)
    if c.type == "PANO" and was != "PANO":  # a fisheye that the artist chose stays one
        c.panorama_type = "EQUIRECTANGULAR"
    for k, v in (dplan or {}).items():
        setattr(c.dof, k, v)
    return {"camera": cam.name, "type": c.type, "lens_mm": round(c.lens, 3), "dof": c.dof.use_dof,
            "fstop": round(c.dof.aperture_fstop, 3) if c.dof.use_dof else None}


RIGS = {
    # name: [(label, azimuth deg, elevation deg, distance factor, energy factor, size factor, kind)]
    "three_point": [("Key", -45, 35, 1.0, 1.0, 1.0, "AREA"), ("Fill", 50, 15, 1.2, 0.35, 1.6, "AREA"),
                    ("Rim", 160, 40, 1.1, 0.8, 0.6, "AREA")],
    "studio": [("Top", 0, 85, 1.0, 1.0, 3.0, "AREA"), ("Left", -90, 20, 1.0, 0.5, 2.0, "AREA"),
               ("Right", 90, 20, 1.0, 0.5, 2.0, "AREA"), ("Back", 180, 30, 1.0, 0.4, 2.0, "AREA")],
    "rim": [("Rim L", 135, 25, 1.0, 1.0, 0.5, "AREA"), ("Rim R", -135, 25, 1.0, 1.0, 0.5, "AREA")],
    "outdoor": [("Sun", -40, 50, 1.0, 1.0, 1.0, "SUN")],
}


def op_light_rig(args):
    preset = _choice(args, "preset", "three_point", tuple(RIGS))
    tname = _name(args, "target", required=False)
    if tname:
        target = _obj(tname)
        center = target.matrix_world.translation.copy()
        dims = target.dimensions
        radius = max(dims) if max(dims) > 0 else 1.0
    else:  # no target: light the scene centre, sized to fit every mesh
        meshes = [o for o in _scene().objects if o.type == "MESH"]
        center = mathutils.Vector((0.0, 0.0, 0.0))
        radius = max([max(o.dimensions) for o in meshes] + [1.0]) / 2
    dist = _num(args, "distance", radius * 2.5, 0.01, 1e4)
    power = _num(args, "power", 1.0, 0, 1000)
    color = _kelvin(_num(args, "kelvin", 5600, 1000, 40000))
    sc = _scene()
    # Store object references on the owning scene. Names and copied lights aren't proof of ownership.
    previous = list(sc.get("bgmcp_rig_lights", {}).values())
    rig = {}
    for label, az, el, df, ef, sf, kind in RIGS[preset]:
        nm = f"{RIG_PREFIX}{label}"
        ld = bpy.data.lights.new(nm, kind)
        ld.color = color
        if kind == "SUN":
            ld.energy = 4.0 * power * ef
            ld.angle = math.radians(1.0)
        else:
            ld.energy = 250.0 * power * ef * (dist / 4.0) ** 2
            ld.shape = "DISK"
            ld.size = radius * sf
        o = bpy.data.objects.new(nm, ld)
        sc.collection.objects.link(o)
        a, e = math.radians(az), math.radians(el)
        d = dist * df
        o.location = center + mathutils.Vector((math.sin(a) * math.cos(e) * d, -math.cos(a) * math.cos(e) * d, math.sin(e) * d))
        o.rotation_euler = (center - o.location).to_track_quat("-Z", "Y").to_euler()
        rig[label] = o
    sc["bgmcp_rig_lights"] = rig
    removed = []
    for o in previous:
        if o and o.type == "LIGHT" and sc.collection.objects.get(o.name) == o:
            removed.append(o.name)
            sc.collection.objects.unlink(o)
            if not o.users:
                data = o.data
                bpy.data.objects.remove(o, do_unlink=False)
                if not data.users:
                    bpy.data.lights.remove(data, do_unlink=False)
    return {"preset": preset, "lights": [o.name for o in rig.values()], "replaced": removed, "kelvin": args.get("kelvin", 5600)}


def op_world_sky(args):
    kind = _choice(args, "kind", "sky", ("sky", "gradient", "hdri", "color"))
    sc = _scene()
    old = sc.world
    img = None
    w = old.copy() if old else bpy.data.worlds.new("World")
    try:
        if kind == "hdri":
            path = _path(args, "image", (".hdr", ".exr", ".png", ".jpg", ".jpeg"), must_exist=True)
            try:
                img = bpy.data.images.load(path, check_existing=False)
            except RuntimeError as exc:
                raise OpError(f"cannot load image: {exc}") from exc
            if not all(img.size):
                raise OpError("cannot decode image")
            img["bgmcp_hdri"] = True
        _build_world(w, args, kind, img)
        w["bgmcp_world"] = True
        sc.world = w
    except Exception:
        bpy.data.worlds.remove(w)
        if img and not img.users:
            bpy.data.images.remove(img, do_unlink=False)
        raise
    if old and old.get("bgmcp_world") and not old.users:
        images = {n.image for n in old.node_tree.nodes if n.bl_idname == "ShaderNodeTexEnvironment" and n.image}
        bpy.data.worlds.remove(old, do_unlink=False)
        for image in images:
            if image.get("bgmcp_hdri") and not image.users:
                bpy.data.images.remove(image, do_unlink=False)
    return {"world": w.name, "kind": kind}


def _build_world(w, args, kind, img):
    if getattr(w, "node_tree", None) is None:
        w.use_nodes = True
    nt = w.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    bg = nt.nodes.new("ShaderNodeBackground")
    # The physical sky is in real-world units: at 1.0 it swamps a scene lit by ordinary lamps.
    bg.inputs["Strength"].default_value = _num(args, "strength", 0.15 if kind == "sky" else 1.0, 0, 1000)
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])
    rot = math.radians(_num(args, "rotation_deg", 0, -3600, 3600))
    if kind == "sky":
        sky = nt.nodes.new("ShaderNodeTexSky")
        types = [i.identifier for i in sky.bl_rna.properties["sky_type"].enum_items]
        sky.sky_type = "MULTIPLE_SCATTERING" if "MULTIPLE_SCATTERING" in types else types[0]
        if hasattr(sky, "sun_elevation"):
            sky.sun_elevation = math.radians(_num(args, "sun_elevation_deg", 35, -10, 90))
            sky.sun_rotation = rot
        if hasattr(sky, "altitude"):
            sky.altitude = _num(args, "altitude_m", 0, 0, 60000)
        for key, attr in (("air", "air_density"), ("dust", "aerosol_density"), ("ozone", "ozone_density")):
            if key in args and hasattr(sky, attr):
                setattr(sky, attr, _num(args, key, 1, 0, 10))
        nt.links.new(sky.outputs["Color"], bg.inputs["Color"])
    elif kind == "gradient":
        top = _vec(args, "top", [0.25, 0.45, 0.85], 0, 100)
        bottom = _vec(args, "bottom", [0.9, 0.9, 0.95], 0, 100)
        tc = nt.nodes.new("ShaderNodeTexCoord")
        sep = nt.nodes.new("ShaderNodeSeparateXYZ")
        ramp = nt.nodes.new("ShaderNodeValToRGB")
        ramp.color_ramp.elements[0].position = 0.5
        ramp.color_ramp.elements[0].color = (*bottom, 1)
        ramp.color_ramp.elements[1].color = (*top, 1)
        mp = nt.nodes.new("ShaderNodeMapRange")
        mp.inputs["From Min"].default_value = -1
        nt.links.new(tc.outputs["Generated"], sep.inputs["Vector"])
        nt.links.new(sep.outputs["Z"], mp.inputs["Value"])
        nt.links.new(mp.outputs["Result"], ramp.inputs["Fac"])
        nt.links.new(ramp.outputs["Color"], bg.inputs["Color"])
    elif kind == "hdri":
        env = nt.nodes.new("ShaderNodeTexEnvironment")
        env.image = img
        tc = nt.nodes.new("ShaderNodeTexCoord")
        mapn = nt.nodes.new("ShaderNodeMapping")
        mapn.inputs["Rotation"].default_value[2] = rot
        nt.links.new(tc.outputs["Generated"], mapn.inputs["Vector"])
        nt.links.new(mapn.outputs["Vector"], env.inputs["Vector"])
        nt.links.new(env.outputs["Color"], bg.inputs["Color"])
    else:
        bg.inputs["Color"].default_value = (*_vec(args, "color", [0.05, 0.05, 0.05], 0, 100), 1)


def op_render_settings(args):
    sc = _scene()
    r = sc.render
    done = []
    if "fps" in args:
        r.fps = _int(args, "fps", 24, 1, 240)
        r.fps_base = 1.0
        done.append("fps")
    if "frame_range" in args:
        a, b = _vec(args, "frame_range", None, 0, 1048574, n=2)
        if b < a:
            raise OpError("frame_range end must not be before start")
        sc.frame_start, sc.frame_end = int(a), int(b)
        done.append("frame_range")
    if "motion_blur" in args:
        mb = args["motion_blur"]
        r.use_motion_blur = bool(mb)
        if isinstance(mb, (int, float)) and not isinstance(mb, bool):
            r.motion_blur_shutter = _num(args, "motion_blur", 0.5, 0.01, 2)
        done.append("motion_blur")
    vs = sc.view_settings
    if "exposure" in args:
        vs.exposure = _num(args, "exposure", 0, -10, 10)
        done.append("exposure")
    if "gamma" in args:
        vs.gamma = _num(args, "gamma", 1, 0.1, 5)
        done.append("gamma")
    if "contrast" in args:
        want = _choice(args, "contrast", None, ("none", "very_low", "low", "medium_low", "base", "medium_high", "high", "very_high", "punchy", "greyscale"))
        names = {"none": None, "punchy": "Punchy", "greyscale": "Greyscale"}
        label = names.get(want, want.replace("_", " ").title() + " Contrast")
        cands = ["None"] if label is None else [f"{vs.view_transform} - {label}", label]
        for cand in cands:
            try:
                vs.look = cand
                break
            except TypeError:
                continue
        else:
            raise OpError(f"the {vs.view_transform} view has no {want} contrast look")
        done.append("contrast")
    if "simplify" in args:
        s = args["simplify"]
        if s is False:
            r.use_simplify = False
        else:
            r.use_simplify = True
            r.simplify_subdivision_render = 2 if s is True else _int({"v": s}, "v", 2, 0, 6)
        done.append("simplify")
    if "bounces" in args:
        sc.cycles.max_bounces = _int(args, "bounces", 12, 0, 1024)
        done.append("bounces")
    if "caustics" in args:
        sc.cycles.caustics_reflective = sc.cycles.caustics_refractive = bool(args["caustics"])
        done.append("caustics")
    if "persistent_data" in args:
        r.use_persistent_data = bool(args["persistent_data"])
        done.append("persistent_data")
    if not done:
        raise OpError("give at least one setting")
    return {"set": done, "fps": r.fps, "frames": [sc.frame_start, sc.frame_end], "view": vs.view_transform, "look": vs.look}


# ------------------------------------------------------------- compositor

GLARES = {"bloom": "Bloom", "streaks": "Streaks", "fog_glow": "Fog Glow", "ghosts": "Ghosts",
          "simple_star": "Simple Star", "sun_beams": "Sun Beams"}
EFFECT_KEYS = {
    "glare": {"type", "threshold", "strength", "size"},
    "exposure": {"value"}, "contrast": {"brightness", "contrast"},
    "hue_sat": {"hue", "saturation", "value"}, "color_balance": {"lift", "gamma", "gain"},
    "vignette": {"strength", "size", "softness"}, "lens": {"distortion", "dispersion"},
    "blur": {"size"}, "sharpen": {"amount"}, "denoise": set(), "tint": {"color", "amount"},
    "mask": {"mask", "invert"}, "keying": {"color"}, "over_clip": {"clip"},
    "cutout": {"cutout", "invert"}, "in_front": {"cutout"},
}


def _set_in(node, name, value):
    s = next((x for x in node.inputs if x.name == name and x.enabled), None) or node.inputs.get(name)
    if s is None:
        raise OpError(f"{node.bl_idname} has no input {name}")
    try:
        s.default_value = value
    except (TypeError, ValueError) as e:
        raise OpError(f"{node.bl_idname}.{name}: {e}")


def _set_compositor(sc, group):
    old = sc.compositing_node_group
    sc.compositing_node_group = group
    if old and old.get("bgmcp_compositor") and not old.users:
        bpy.data.node_groups.remove(old, do_unlink=False)


def _cutout_clips(e, i):
    """The matte clip of a loaded cutout and the footage it was cut from."""
    n = _name(e, "cutout")
    m = bpy.data.movieclips.get(f"{n} matte")
    if m is None or "bgmcp_matte" not in m:
        raise OpError(f"effects[{i}]: no cutout {n!r} is loaded (cutout, then cutout_load)")
    src = bpy.data.movieclips.get(m["bgmcp_matte"]["clip"])
    if src is None:
        raise OpError(f"effects[{i}]: the footage of cutout {n!r} is gone from this scene")
    return m, src


def _live_compositor(mode):
    """Show the compositor's result in every 3D view of the file while you work."""
    n = 0
    for screen in bpy.data.screens:
        for area in screen.areas:
            for space in area.spaces:
                if space.type == "VIEW_3D":
                    space.shading.use_compositor = mode
                    n += 1
    return n


def op_compositor(args):
    effects = args.get("effects")
    sc = _scene()
    if "live" in args and not isinstance(args["live"], bool):
        raise OpError("live must be true or false")
    live = {}
    if "live" in args or effects in (None, [], False):
        live = {"live_views": _live_compositor("ALWAYS")} if args.get("live") else {"live_views": 0 * _live_compositor("DISABLED")}
    from .ops_exact import keep_corrections
    return {**keep_corrections(lambda: _compositor(args, effects, sc)), **live}


def _compositor(args, effects, sc):
    if effects in (None, [], False):
        _set_compositor(sc, None)
        return {"compositor": "off"}
    if not isinstance(effects, list) or len(effects) > 32:
        raise OpError("effects must list up to 32 effects")
    plan = []
    for i, e in enumerate(effects):
        if not isinstance(e, dict) or e.get("effect") not in EFFECT_KEYS:
            raise OpError(f"effects[{i}].effect must be one of: {', '.join(EFFECT_KEYS)}")
        extra = set(e) - EFFECT_KEYS[e["effect"]] - {"effect"}
        if extra:
            raise OpError(f"effects[{i}] ({e['effect']}) does not take {', '.join(sorted(extra))}")
        if e["effect"] == "mask" and bpy.data.masks.get(_name(e, "mask")) is None:
            raise OpError(f"effects[{i}]: no mask named {e['mask']!r}")
        if e["effect"] == "over_clip" and bpy.data.movieclips.get(_name(e, "clip")) is None:
            raise OpError(f"effects[{i}]: no movie clip named {e['clip']!r}")
        if e["effect"] in ("cutout", "in_front"):
            _cutout_clips(e, i)
        if e["effect"] == "keying" and "color" in e:
            _vec(e, "color", None, 0, 1)
        plan.append(e)
    src = args.get("source", "render")
    src_clip = None
    if src != "render":
        if not isinstance(src, dict) or set(src) != {"clip"}:
            raise OpError('source must be "render" or {"clip": name}')
        src_clip = bpy.data.movieclips.get(_name(src, "clip"))
        if src_clip is None:
            raise OpError(f"no movie clip named {src['clip']!r}")
    g = bpy.data.node_groups.new(".bgmcp-comp-build", "CompositorNodeTree")
    try:
        g.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
        if src_clip is not None:
            rl = g.nodes.new("CompositorNodeMovieClip")
            rl.clip = src_clip
        else:
            rl = g.nodes.new("CompositorNodeRLayers")
        out = g.nodes.new("NodeGroupOutput")
        cur = rl.outputs["Image"]
        x = 0
        layers = [v for v in sc.view_layers if v.use] if src_clip is None else []
        if layers:  # a new node reads the first layer, which may be switched off and so stay black
            rl.scene, rl.layer = sc, layers[0].name
        if len(layers) > 1:
            for v in layers:
                v.use_pass_z = True
            depth = rl.outputs["Depth"]
            for i, v in enumerate(layers[1:], 1):
                more = g.nodes.new("CompositorNodeRLayers")
                more.scene, more.layer = sc, v.name
                more.location = (0, -420 * i)
                near = g.nodes.new("CompositorNodeZcombine")
                near.location = (x := x + 260, 0)
                for key, sock in (("A", cur), ("Depth A", depth), ("B", more.outputs["Image"]), ("Depth B", more.outputs["Depth"])):
                    g.links.new(sock, near.inputs[key])
                cur, depth = near.outputs["Result"], near.outputs["Depth"]

        def add(t):
            nonlocal x
            x += 260
            n = g.nodes.new(t)
            n.location = (x, 0)
            return n

        for i, e in enumerate(plan):
            k = e["effect"]
            if k == "glare":
                n = add("CompositorNodeGlare")
                _set_in(n, "Type", GLARES[_choice(e, "type", "bloom", tuple(GLARES))])
                _set_in(n, "Threshold", _num(e, "threshold", 1.0, 0, 1000))
                _set_in(n, "Strength", _num(e, "strength", 1.0, 0, 1))
                _set_in(n, "Size", _num(e, "size", 0.5, 0, 1))
            elif k == "exposure":
                n = add("CompositorNodeExposure")
                _set_in(n, "Exposure", _num(e, "value", 0, -10, 10))
            elif k == "contrast":
                n = add("CompositorNodeBrightContrast")
                _set_in(n, "Brightness", _num(e, "brightness", 0, -100, 100))
                _set_in(n, "Contrast", _num(e, "contrast", 10, -100, 100))
            elif k == "hue_sat":
                n = add("CompositorNodeHueSat")
                _set_in(n, "Hue", _num(e, "hue", 0.5, 0, 1))
                _set_in(n, "Saturation", _num(e, "saturation", 1, 0, 2))
                _set_in(n, "Value", _num(e, "value", 1, 0, 2))
            elif k == "color_balance":
                n = add("CompositorNodeColorBalance")
                for key in ("lift", "gamma", "gain"):
                    if key in e:
                        col = _vec(e, key, None, 0, 2)
                        s = [x2 for x2 in n.inputs if x2.name == key.title() and x2.bl_idname.endswith("Color")]
                        if s:
                            s[0].default_value = (*col, 1)
            elif k == "vignette":
                mask = add("CompositorNodeEllipseMask")
                sz = _num(e, "size", 0.8, 0.05, 2)
                _set_in(mask, "Size", (sz, sz * 0.75))
                blur = add("CompositorNodeBlur")
                px = int(_num(e, "softness", 0.25, 0, 1) * 200)
                _set_in(blur, "Size", (px, px))
                g.links.new(mask.outputs["Mask"], blur.inputs["Image"])
                n = add("ShaderNodeMix")
                n.data_type = "RGBA"
                n.blend_type = "MULTIPLY"
                strength = _num(e, "strength", 0.6, 0, 1)
                fac = [s for s in n.inputs if s.name == "Factor" and s.enabled][0]
                fac.default_value = 1.0
                a = [s for s in n.inputs if s.name == "A" and s.enabled][0]
                b = [s for s in n.inputs if s.name == "B" and s.enabled][0]
                g.links.new(cur, a)
                # Mask 1 inside, 0 outside -> mix to (1 - strength) at the edges.
                ramp = add("CompositorNodeMapRange") if hasattr(bpy.types, "CompositorNodeMapRange") else add("ShaderNodeMapRange")
                _set_in(ramp, "To Min", 1 - strength)
                g.links.new(blur.outputs["Image"], ramp.inputs["Value"])
                g.links.new(ramp.outputs[0], b)
                cur = [s for s in n.outputs if s.enabled][0]
                continue
            elif k == "lens":
                n = add("CompositorNodeLensdist")
                _set_in(n, "Distortion", _num(e, "distortion", -0.02, -0.999, 1))
                _set_in(n, "Dispersion", _num(e, "dispersion", 0.02, 0, 1))
            elif k == "blur":
                n = add("CompositorNodeBlur")
                px = _int(e, "size", 4, 0, 2048)
                _set_in(n, "Size", (px, px))
            elif k == "sharpen":
                n = add("CompositorNodeFilter")
                _set_in(n, "Type", "Box Sharpen")
                _set_in(n, "Factor", _num(e, "amount", 0.5, 0, 1))
            elif k == "denoise":
                n = add("CompositorNodeDenoise")
            elif k == "mask":
                mk = add("CompositorNodeMask")
                mk.mask = bpy.data.masks[e["mask"]]
                alpha = mk.outputs["Mask"]
                if e.get("invert"):
                    inv = add("ShaderNodeMath")
                    inv.operation = "SUBTRACT"
                    inv.inputs[0].default_value = 1.0
                    g.links.new(alpha, inv.inputs[1])
                    alpha = inv.outputs[0]
                n = add("CompositorNodeSetAlpha")
                g.links.new(alpha, n.inputs["Alpha"])
                _set_in(n, "Type", "Replace Alpha")
                g["bgmcp_alpha_out"] = True
            elif k == "keying":
                n = add("CompositorNodeKeying")
                _set_in(n, "Key Color", (*_vec(e, "color", [0, 1, 0], 0, 1), 1))
            elif k in ("cutout", "in_front"):
                matte, footage = _cutout_clips(e, i)
                mt = add("CompositorNodeMovieClip")
                mt.clip = matte
                split = add("CompositorNodeSeparateColor")
                g.links.new(mt.outputs["Image"], split.inputs["Image"])
                alpha = split.outputs[0]
                if e.get("invert"):
                    inv = add("ShaderNodeMath")
                    inv.operation = "SUBTRACT"
                    inv.inputs[0].default_value = 1.0
                    g.links.new(alpha, inv.inputs[1])
                    alpha = inv.outputs[0]
                top = cur
                if k == "in_front":
                    fg = add("CompositorNodeMovieClip")
                    fg.clip = footage
                    top = fg.outputs["Image"]
                n = add("CompositorNodeSetAlpha")
                _set_in(n, "Type", "Apply Mask")
                g.links.new(top, n.inputs["Image"])
                g.links.new(alpha, n.inputs["Alpha"])
                if k == "cutout":
                    g["bgmcp_alpha_out"] = True
                else:
                    over = add("CompositorNodeAlphaOver")
                    g.links.new(cur, over.inputs["Background"])
                    g.links.new(n.outputs["Image"], over.inputs["Foreground"])
                    n = over
                cur = n.outputs["Image"]
                continue
            elif k == "over_clip":
                mc = add("CompositorNodeMovieClip")
                mc.clip = bpy.data.movieclips[e["clip"]]
                n = add("CompositorNodeAlphaOver")
                g.links.new(mc.outputs["Image"], n.inputs["Background"])
                g.links.new(cur, n.inputs["Foreground"])
                cur = n.outputs["Image"]
                g["bgmcp_film_transparent"] = True
                continue
            elif k == "tint":
                n = add("ShaderNodeMix")
                n.data_type = "RGBA"
                n.blend_type = "COLOR"
                [s for s in n.inputs if s.name == "Factor" and s.enabled][0].default_value = _num(e, "amount", 0.3, 0, 1)
                g.links.new(cur, [s for s in n.inputs if s.name == "A" and s.enabled][0])
                [s for s in n.inputs if s.name == "B" and s.enabled][0].default_value = (*_vec(e, "color", [1, 0.6, 0.3], 0, 1), 1)
                cur = [s for s in n.outputs if s.enabled][0]
                continue
            g.links.new(cur, n.inputs["Image"])
            cur = n.outputs["Image"]
        out.location = (x + 260, 0)
        g.links.new(cur, out.inputs[0])
    except Exception:
        bpy.data.node_groups.remove(g)
        raise
    g["bgmcp_compositor"] = True
    _set_compositor(sc, g)
    g.name = COMP_GROUP
    sc.render.use_compositing = True
    return {"compositor": g.name, "effects": [e["effect"] for e in plan], "nodes": len(g.nodes),
            "source": "render" if src_clip is None else src_clip.name, **({"layers": [v.name for v in layers]} if len(layers) > 1 else {})}


OPS = {
    "render_animation": op_render_animation,
    "render_ticket": frame_jobs.op_render_ticket,
    "render_passes": op_render_passes,
    "camera_lens": op_camera_lens,
    "light_rig": op_light_rig,
    "world_sky": op_world_sky,
    "render_settings": op_render_settings,
    "compositor": op_compositor,
}
