"""Two-way handoff between Blender and AI image and video models.

Out: `handoff_pack` renders a shot's conditioning pack (beauty and clay
frames, inverse-depth, camera-space normals, structure edges, a 2D skeleton
from armatures, exact camera intrinsics and extrinsics per frame, and a camera
move written as words) into handoff/<shot>/ with a SHA-256 manifest. Every
number comes from the scene, so nothing about the shot is guessed.

In: `plate_ingest` brings a generated clip back as a numbered frame sequence
and a movie clip (ready for tracking and the compositor), and
`continuity_check` measures how far the generation drifted from the pack:
format, framing shift, structure kept, colour drift. It recommends reusing
the Blender camera when the structure held, or solving the camera otherwise.

The server never calls a model or the network. Generation happens elsewhere,
through whatever tool the user chooses and pays for.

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
from bpy_extras.object_utils import world_to_camera_view

from .ops import OpError, _choice, _guard_output_path, _int, _name, _num, _obj, _path, _scene
from . import ops as _ops
from . import outputs
from .outputs import bundle, save_image, staged
from .playback import Playback
from .render_scope import Scope

SCHEMA = "bgmcp.handoff/1"
CONTROLS = ("beauty", "clay", "depth", "normal", "edges", "pose", "camera")
VIDEO_EXT = (".mp4", ".mov", ".mkv", ".webm", ".avi")
# Quality tiers: longest side in pixels, beauty engine and samples, control samples,
# which controls by default, and the largest frame count for control sequences.
TIERS = {
    "draft": {"long": 960, "engine": "eevee", "samples": 16, "csamples": 1,
              "controls": ("beauty", "depth", "pose", "camera"), "max_seq": 240},
    "standard": {"long": 1280, "engine": "eevee", "samples": 64, "csamples": 2,
                 "controls": ("beauty", "clay", "depth", "edges", "pose", "camera"), "max_seq": 480},
    "hero": {"long": 1920, "engine": "cycles", "samples": 128, "csamples": 4,
             "controls": CONTROLS, "max_seq": 960},
    "cinema": {"long": 3840, "engine": "cycles", "samples": 512, "csamples": 8,
               "controls": CONTROLS, "max_seq": 2000},
}
# OpenPose BODY_18 (COCO) keypoints, the limb pairs drawn between them and their colours.
OPENPOSE = ("nose", "neck", "r_shoulder", "r_elbow", "r_wrist", "l_shoulder", "l_elbow", "l_wrist",
            "r_hip", "r_knee", "r_ankle", "l_hip", "l_knee", "l_ankle", "r_eye", "l_eye", "r_ear", "l_ear")
OPENPOSE_LIMBS = ((1, 2), (1, 5), (2, 3), (3, 4), (5, 6), (6, 7), (1, 8), (8, 9), (9, 10), (1, 11),
                  (11, 12), (12, 13), (1, 0), (0, 14), (14, 16), (0, 15), (15, 17))
OPENPOSE_COLORS = ((255, 0, 0), (255, 85, 0), (255, 170, 0), (255, 255, 0), (170, 255, 0), (85, 255, 0),
                   (0, 255, 0), (0, 255, 85), (0, 255, 170), (0, 255, 255), (0, 170, 255), (0, 85, 255),
                   (0, 0, 255), (85, 0, 255), (170, 0, 255), (255, 0, 255), (255, 0, 170))
MAT_DEPTH = "bgmcp handoff depth"
MAT_NORMAL = "bgmcp handoff normal"
MAT_DEPTH_RAW = "bgmcp handoff depth raw"


# ---------------------------------------------------------------- helpers

def _root():
    return os.path.realpath(_ops.WORKSPACE)


def _shot_dir(shot, create=True):
    d = os.path.join(_root(), "handoff", shot)
    if os.path.commonpath([os.path.realpath(d), _root()]) != _root():
        raise OpError("shot folder is outside the workspace")
    if create:
        _guard_output_path(os.path.realpath(d), _root())
        os.makedirs(d, exist_ok=True)
    return d


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _fps(sc):
    return sc.render.fps / (sc.render.fps_base or 1.0)


class _Saved:
    """Remember attributes and restore them in reverse order, even after an error."""

    def __init__(self):
        self.items = []

    def set(self, owner, attr, value):
        self.items.append((owner, attr, getattr(owner, attr)))
        setattr(owner, attr, value)

    def restore(self):
        # Some values only fit once another is back (PNG bit depth after the file format),
        # so retry what failed until nothing more changes.
        todo = list(reversed(self.items))
        while todo:
            failed = []
            for owner, attr, value in todo:
                try:
                    setattr(owner, attr, value)
                except (AttributeError, TypeError, ReferenceError):
                    failed.append((owner, attr, value))
            if len(failed) == len(todo):
                break
            todo = failed
        self.items.clear()


def _volume_only(o):
    """Meshes whose materials only shade a volume (fog boxes) would turn solid under an override."""
    mats = [s.material for s in o.material_slots if s.material]
    if not mats:
        return False
    for m in mats:
        if not m.use_nodes or not m.node_tree:
            return False
        outs = [n for n in m.node_tree.nodes if n.type == "OUTPUT_MATERIAL"]
        if not outs or any(n.inputs["Surface"].is_linked or not n.inputs["Volume"].is_linked for n in outs):
            return False
    return True


def _control_material(kind, near, far):
    """Emission material that writes inverse depth, raw depth or camera-space normals."""
    name = {"depth": MAT_DEPTH, "normal": MAT_NORMAL, "depth_raw": MAT_DEPTH_RAW}[kind]
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Strength"].default_value = 1.0
    nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
    if kind in ("depth", "depth_raw"):
        cam = nt.nodes.new("ShaderNodeCameraData")
        if kind == "depth_raw":
            nt.links.new(cam.outputs["View Z Depth"], em.inputs["Color"])
        else:
            inv = nt.nodes.new("ShaderNodeMath")
            inv.operation = "DIVIDE"
            inv.inputs[0].default_value = 1.0
            nt.links.new(cam.outputs["View Z Depth"], inv.inputs[1])
            mr = nt.nodes.new("ShaderNodeMapRange")
            mr.clamp = True
            mr.inputs["From Min"].default_value = 1.0 / far
            mr.inputs["From Max"].default_value = 1.0 / near
            mr.inputs["To Min"].default_value = 0.0
            mr.inputs["To Max"].default_value = 1.0
            nt.links.new(inv.outputs[0], mr.inputs["Value"])
            nt.links.new(mr.outputs["Result"], em.inputs["Color"])
    else:
        geo = nt.nodes.new("ShaderNodeNewGeometry")
        vt = nt.nodes.new("ShaderNodeVectorTransform")
        vt.vector_type = "NORMAL"
        vt.convert_from = "WORLD"
        vt.convert_to = "CAMERA"
        nt.links.new(geo.outputs["Normal"], vt.inputs["Vector"])
        ma = nt.nodes.new("ShaderNodeVectorMath")
        ma.operation = "MULTIPLY_ADD"
        ma.inputs[1].default_value = (0.5, 0.5, -0.5)  # Blender camera space looks down -Z; flip so facing = +Z (blue)
        ma.inputs[2].default_value = (0.5, 0.5, 0.5)
        nt.links.new(vt.outputs["Vector"], ma.inputs[0])
        nt.links.new(ma.outputs["Vector"], em.inputs["Color"])
    return m


def _mesh_depth_range(sc, cam, frames):
    """Nearest and farthest view depth of mesh bounding-box corners in front of the camera, over the shot."""
    lo, hi = math.inf, 0.0
    objs = [o for o in sc.objects if o.type == "MESH" and not o.hide_render and not _volume_only(o)]
    samples = sorted({frames[0], frames[1], *[round(frames[0] + (frames[1] - frames[0]) * k / 8) for k in range(9)]})
    for f in samples:
        sc.frame_set(f)
        inv = cam.matrix_world.inverted()
        for o in objs:
            for c in o.bound_box:
                z = -(inv @ (o.matrix_world @ mathutils.Vector(c))).z
                if z > 1e-4:
                    lo, hi = min(lo, z), max(hi, z)
    if not math.isfinite(lo):
        raise OpError("no mesh is in front of the camera")
    near = max(lo, cam.data.clip_start)
    far = min(max(hi, near * 1.01), cam.data.clip_end)
    return near, far


def _visible_depth_range(sc, cam, frames, w, h, d):
    """Depth range of what the camera actually sees over the shot (0.5th-99.5th percentile of
    metric depth at start, middle and end, rendered small), so normalized depth uses the full range."""
    vals = []
    tmp = os.path.join(d, ".depth_probe.exr")
    sw, sh = max(64, w // 4), max(64, h // 4)
    try:
        for f in sorted({frames[0], (frames[0] + frames[1]) // 2, frames[1]}):
            _render_controls(sc, "depth_raw", tmp, [f, f], sw, sh, 1, 1.0, 2.0, False)
            z = _load_pixels(tmp)[..., 0]
            vals.append(z[(z > 1e-5) & np.isfinite(z)])
    finally:
        if os.path.isfile(tmp):
            os.remove(tmp)
    z = np.concatenate(vals) if vals else np.zeros(0)
    if z.size < 16:
        return _mesh_depth_range(sc, cam, frames)
    near = max(float(np.quantile(z, 0.005)) * 0.98, cam.data.clip_start)
    far = min(max(float(np.quantile(z, 0.995)) * 1.02, near * 1.01), cam.data.clip_end)
    return near, far


def _intrinsics(cam, w, h):
    d = cam.data
    fit = d.sensor_fit
    if fit == "AUTO":
        fit = "HORIZONTAL" if w >= h else "VERTICAL"
        sensor = d.sensor_width
    else:
        sensor = d.sensor_width if fit == "HORIZONTAL" else d.sensor_height
    if d.type != "PERSP":
        return {"model": d.type.lower(), "ortho_scale": round(d.ortho_scale, 6)}
    span = w if fit == "HORIZONTAL" else h
    f_px = d.lens / sensor * span
    big = max(w, h)
    return {"model": "pinhole", "fx": round(f_px, 4), "fy": round(f_px, 4),
            "cx": round(w / 2 - d.shift_x * big, 4), "cy": round(h / 2 + d.shift_y * big, 4),
            "focal_mm": round(d.lens, 4), "sensor_mm": round(sensor, 4), "sensor_fit": fit.lower(),
            "hfov_deg": round(math.degrees(2 * math.atan(w / (2 * f_px))), 4),
            "vfov_deg": round(math.degrees(2 * math.atan(h / (2 * f_px))), 4)}


def _mat(m):
    return [[round(m[i][j], 6) for j in range(4)] for i in range(4)]


CV_FLIP = mathutils.Matrix(((1, 0, 0, 0), (0, -1, 0, 0), (0, 0, -1, 0), (0, 0, 0, 1)))


def _camera_track(sc, cam, frames, w, h):
    per = []
    for f in range(frames[0], frames[1] + 1):
        sc.frame_set(f)
        c2w = cam.matrix_world.copy()
        per.append({"frame": f, "intrinsics": _intrinsics(cam, w, h),
                    "blender_c2w": _mat(c2w), "opencv_w2c": _mat((c2w @ CV_FLIP).inverted())})
    return per


def _speed(v, slow, fast):
    return "slow" if v < slow else ("fast" if v > fast else "steady")


def _describe_move(sc, cam, frames, depth_mid):
    """The camera move in words with exact magnitudes, from the start and end poses."""
    fps = _fps(sc)
    secs = max((frames[1] - frames[0]) / fps, 1e-6)
    sc.frame_set(frames[0])
    m0, lens0 = cam.matrix_world.copy(), cam.data.lens
    sc.frame_set(frames[1])
    m1, lens1 = cam.matrix_world.copy(), cam.data.lens
    d = m0.inverted().to_3x3() @ (m1.translation - m0.translation)  # in the start camera's frame
    scale = max(depth_mid, 1e-3)
    parts, facts = [], {}
    for axis, val, pos, neg in ((2, -d.z, "push in", "pull out"), (0, d.x, "truck right", "truck left"),
                                (1, d.y, "pedestal up", "pedestal down")):
        if abs(val) > 0.02 * scale:
            words = pos if val > 0 else neg
            parts.append(f"{_speed(abs(val) / scale / secs, 0.1, 0.3)} {words} ({abs(val):.2f} m)")
            facts[words.replace(" ", "_")] = round(abs(val), 4)
    f0, f1 = m0.to_3x3() @ mathutils.Vector((0, 0, -1)), m1.to_3x3() @ mathutils.Vector((0, 0, -1))
    yaw = math.degrees(math.atan2(f1.y, f1.x) - math.atan2(f0.y, f0.x))
    yaw = (yaw + 180) % 360 - 180
    pitch = math.degrees(math.asin(max(-1, min(1, f1.z))) - math.asin(max(-1, min(1, f0.z))))
    roll = math.degrees((m0.to_3x3().inverted() @ m1.to_3x3()).to_euler().z)
    for val, pos, neg, key in ((yaw, "pan left", "pan right", "pan"), (pitch, "tilt up", "tilt down", "tilt"),
                               (roll, "roll left", "roll right", "roll")):
        if abs(val) > 1.0:
            parts.append(f"{_speed(abs(val) / secs, 10, 30)} {pos if val > 0 else neg} ({abs(val):.0f} deg)")
            facts[key + "_deg"] = round(val, 3)
    if abs(lens1 - lens0) > 0.5:
        parts.append(f"zoom {'in' if lens1 > lens0 else 'out'} ({lens0:.0f} to {lens1:.0f} mm)")
        facts["zoom_mm"] = [round(lens0, 3), round(lens1, 3)]
    text = ", ".join(parts) if parts else "locked-off (static) camera"
    lens = f"{lens0:.0f} mm" if abs(lens1 - lens0) <= 0.5 else f"{lens0:.0f}-{lens1:.0f} mm"
    return {"text": text, "lens": lens, "seconds": round(secs, 3), "facts": facts}


def _load_pixels(path, non_color=True):
    img = bpy.data.images.load(path, check_existing=False)
    try:
        if non_color:
            img.colorspace_settings.name = "Non-Color"
        w, h = img.size
        px = np.empty(w * h * 4, dtype=np.float32)
        img.pixels.foreach_get(px)
    finally:
        bpy.data.images.remove(img)
    return px.reshape(h, w, 4)


def _save_pixels(path, rgb):
    """Save an HxWx3 float array (0-1, bottom row first like Blender) as an 8-bit PNG."""
    h, w = rgb.shape[:2]
    img = bpy.data.images.new("bgmcp handoff tmp", w, h, alpha=False)
    try:
        img.colorspace_settings.name = "Non-Color"
        px = np.ones((h, w, 4), dtype=np.float32)
        px[..., :3] = np.clip(rgb, 0, 1)
        img.pixels.foreach_set(px.ravel())
        save_image(img, path)
    finally:
        bpy.data.images.remove(img)


def _sobel(a):
    p = np.pad(a, 1, mode="edge")
    gx = (p[:-2, 2:] + 2 * p[1:-1, 2:] + p[2:, 2:]) - (p[:-2, :-2] + 2 * p[1:-1, :-2] + p[2:, :-2])
    gy = (p[2:, :-2] + 2 * p[2:, 1:-1] + p[2:, 2:]) - (p[:-2, :-2] + 2 * p[:-2, 1:-1] + p[:-2, 2:])
    return np.hypot(gx, gy)


def _edges(depth_png, normal_png):
    """Structure lines where depth jumps or the surface turns more than ~25 degrees."""
    d = _load_pixels(depth_png)[..., 0]
    e = _sobel(d) > 0.04
    if normal_png and os.path.isfile(normal_png):
        n = _load_pixels(normal_png)[..., :3] * 2 - 1
        p = np.pad(n, ((1, 1), (1, 1), (0, 0)), mode="edge")
        dots = np.minimum((p[1:-1, 2:] * n).sum(-1), (p[2:, 1:-1] * n).sum(-1))
        bg = (np.abs(n).sum(-1) < 1e-3)
        e |= (dots < 0.9) & ~bg
    return e


def _draw_segment(canvas, a, b, color, r):
    h, w = canvas.shape[:2]
    n = int(max(abs(b[0] - a[0]), abs(b[1] - a[1]))) + 1
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
    disc = (xx * xx + yy * yy) <= r * r
    for t in np.linspace(0, 1, n):
        x, y = int(round(a[0] + (b[0] - a[0]) * t)), int(round(a[1] + (b[1] - a[1]) * t))
        x0, x1, y0, y1 = max(0, x - r), min(w, x + r + 1), max(0, y - r), min(h, y + r + 1)
        if x0 >= x1 or y0 >= y1:
            continue
        m = disc[y0 - (y - r):y1 - (y - r), x0 - (x - r):x1 - (x - r)]
        canvas[y0:y1, x0:x1][m] = color


def _project(sc, cam, co, w, h):
    v = world_to_camera_view(sc, cam, co)
    return [round(v.x * w, 2), round((1 - v.y) * h, 2), round(v.z, 4),
            bool(v.z > 0 and 0 <= v.x <= 1 and 0 <= v.y <= 1)]


def _pose_frame(sc, cam, arms, w, h, op_map):
    joints = {}
    for arm in arms:
        for pb in arm.pose.bones:
            mw = arm.matrix_world
            joints[f"{arm.name}/{pb.name}"] = {"head": _project(sc, cam, mw @ pb.head, w, h),
                                               "tail": _project(sc, cam, mw @ pb.tail, w, h)}
    people = []
    if op_map:
        flat = []
        for key in OPENPOSE:
            ref = op_map.get(key)
            j = None
            if ref:
                bone, _, end = ref.rpartition(":") if ref.endswith((":head", ":tail")) else (ref, "", "head")
                j = joints.get(bone, {}).get(end or "head")
            flat += [j[0], j[1], 1.0] if j and j[3] else [0.0, 0.0, 0.0]
        people.append({"pose_keypoints_2d": flat})
    return joints, people


def _pose_image(arms, joints, people, w, h, path):
    canvas = np.zeros((h, w, 3), dtype=np.uint8)
    r = max(2, round(max(w, h) / 320))
    if people:
        k = people[0]["pose_keypoints_2d"]
        pts = [(k[3 * i], k[3 * i + 1], k[3 * i + 2]) for i in range(len(OPENPOSE))]
        for (i, j), col in zip(OPENPOSE_LIMBS, OPENPOSE_COLORS):
            if pts[i][2] and pts[j][2]:
                _draw_segment(canvas, pts[i], pts[j], [c * 0.6 for c in col], r + 1)
        for i, p in enumerate(pts):
            if p[2]:
                _draw_segment(canvas, p, p, OPENPOSE_COLORS[i % len(OPENPOSE_COLORS)], r + 2)
    else:
        names = sorted(joints)
        for i, key in enumerate(names):
            j = joints[key]
            if j["head"][3] or j["tail"][3]:
                hue = (i * 0.61803) % 1.0
                col = [255 * c for c in _hsv(hue, 0.9, 1.0)]
                _draw_segment(canvas, j["head"], j["tail"], col, r)
    _save_pixels(path, canvas[::-1].astype(np.float32) / 255.0)


def _hsv(hh, s, v):
    i = int(hh * 6) % 6
    f = hh * 6 - int(hh * 6)
    p, q, t = v * (1 - s), v * (1 - f * s), v * (1 - (1 - f) * s)
    return [(v, t, p), (q, v, p), (p, v, t), (p, q, v), (t, p, v), (v, p, q)][i]


def _encode_video(pattern_first, count, rate, out):
    """Image sequence to H.264 MP4 with Blender's own FFmpeg, in a temporary scene."""
    tmp = bpy.data.scenes.new("bgmcp handoff encode")
    try:
        first = bpy.data.images.load(pattern_first, check_existing=False)
        w, h = first.size
        bpy.data.images.remove(first)
        tmp.render.resolution_x, tmp.render.resolution_y = w + (w % 2), h + (h % 2)
        tmp.render.resolution_percentage = 100
        tmp.render.fps, tmp.render.fps_base = rate
        sed = tmp.sequence_editor_create()
        folder = os.path.dirname(pattern_first)
        s = sed.strips.new_image(name="seq", filepath=pattern_first, channel=1, frame_start=1)
        base = os.path.basename(pattern_first)
        stem = base[:-len("0001.png")]
        for i in range(2, count + 1):
            s.elements.append(f"{stem}{i:04d}.png")
        s.colorspace_settings.name = "Non-Color" if "beauty" not in stem else s.colorspace_settings.name
        tmp.frame_start, tmp.frame_end = 1, count
        r = tmp.render
        if hasattr(r.image_settings, "media_type"):
            r.image_settings.media_type = "VIDEO"
        r.image_settings.file_format = "FFMPEG"
        r.ffmpeg.format = "MPEG4"
        r.ffmpeg.codec = "H264"
        r.ffmpeg.constant_rate_factor = "HIGH"
        r.ffmpeg.audio_codec = "NONE"
        tmp.view_settings.view_transform = "Standard"
        r.filepath = out
        r.use_file_extension = False
        win = bpy.context.window_manager.windows[0] if bpy.context.window_manager.windows else None
        if win:
            old = win.scene
            win.scene = tmp
            try:
                bpy.ops.render.render(animation=True, scene=tmp.name)
            finally:
                win.scene = old
        else:
            bpy.ops.render.render(animation=True, scene=tmp.name)
        del folder
    finally:
        bpy.data.scenes.remove(tmp)
    return out


@_ops.by_steps
def _render_controls(sc, kind, prefix, frames, w, h, samples, near, far, animation):
    """Render depth, raw depth or normals with a material override (Cycles, raw view, no dither)."""
    vl = bpy.context.view_layer
    sv = _Saved()
    try:
        r = sc.render
        sv.set(r, "engine", "CYCLES")
        _ops.setup_device("auto")
        sv.set(sc.cycles, "samples", samples)
        sv.set(sc.cycles, "use_adaptive_sampling", False)
        sv.set(sc.cycles, "use_denoising", False)
        sv.set(sc.cycles, "seed", 0)
        sv.set(r, "use_motion_blur", False)
        sv.set(r, "film_transparent", True)
        sv.set(r, "use_compositing", False)
        sv.set(r, "dither_intensity", 0.0)
        sv.set(r, "resolution_x", w)
        sv.set(r, "resolution_y", h)
        sv.set(r, "resolution_percentage", 100)
        sv.set(sc.view_settings, "view_transform", "Raw")
        sv.set(sc.view_settings, "look", "None")
        sv.set(sc.view_settings, "exposure", 0.0)
        sv.set(sc.view_settings, "gamma", 1.0)
        sv.set(sc.camera.data.dof, "use_dof", False)
        im = r.image_settings
        # Record depth and mode before the format changes them, so they are restored last.
        sv.set(im, "color_depth", im.color_depth)
        sv.set(im, "color_mode", im.color_mode)
        if hasattr(im, "media_type"):
            sv.set(im, "media_type", "IMAGE")
        if kind == "depth_raw":
            sv.set(im, "file_format", "OPEN_EXR")
            sv.set(im, "color_mode", "BW")
            sv.set(im, "color_depth", "32")
        else:
            sv.set(im, "file_format", "PNG")
            sv.set(im, "color_mode", "BW" if kind == "depth" else "RGB")
            sv.set(im, "color_depth", "16")
        for o in sc.objects:
            if o.type == "MESH" and not o.hide_render and _volume_only(o):
                sv.set(o, "hide_render", True)
        sv.set(vl, "material_override", _control_material(kind, near, far))
        if animation:
            sv.set(sc, "frame_start", frames[0])
            sv.set(sc, "frame_end", frames[1])
            sv.set(sc, "frame_step", 1)
            sv.set(r, "use_file_extension", True)
            sv.set(r, "filepath", prefix)
            Playback(sc).to(frames[1])
            yield {"animation": True}, {"at": 1, "of": frames[1] - frames[0] + 1}
            outputs.whole(os.path.dirname(prefix))
        else:
            sc.frame_set(frames[0])
            Playback(sc).to(frames[0])
            sv.set(r, "filepath", prefix)
            yield {"write_still": True}, {}
            outputs.whole(os.path.dirname(prefix))
    finally:
        sv.restore()


@_ops.by_steps
def _render_still(sc, path, frame, args):
    sc.frame_set(frame)
    Playback(sc).to(frame)
    sc.render.filepath = path
    _ops._configure_render(args)
    yield {"write_still": True}, {}
    outputs.whole(os.path.dirname(path))


# ---------------------------------------------------------------- handoff_pack

@_ops.by_steps
def op_handoff_pack(args):
    home = _shot_dir(_name(args, "shot"))
    try:
        # The list of files (handoff.json) arrives last, so a pack is complete once its list is there.
        with bundle(home, "handoff.json") as d:
            return (yield from _handoff_pack.steps(args, d, home))
    except BaseException:
        if not os.listdir(home):
            os.rmdir(home)
        raise


@_ops.by_steps
def _handoff_pack(args, d, home):
    sc = _scene()
    shot = _name(args, "shot")
    tier_name = _choice(args, "tier", "standard", tuple(TIERS))
    tier = TIERS[tier_name]
    cam = _obj(args["camera"]) if args.get("camera") else sc.camera
    if cam is None or cam.type != "CAMERA":
        raise OpError("give a camera (or set the scene camera)")
    fr = args.get("frames") or [sc.frame_start, sc.frame_end]
    if not (isinstance(fr, list) and len(fr) == 2 and all(isinstance(x, int) and not isinstance(x, bool) for x in fr)):
        raise OpError("frames must be [start, end]")
    frames = [fr[0], fr[1]]
    if frames[0] < 0 or frames[1] < frames[0]:
        raise OpError("frames must be [start, end] with end >= start >= 0")
    controls = args.get("controls") or list(tier["controls"])
    if not isinstance(controls, list) or any(c not in CONTROLS for c in controls):
        raise OpError(f"controls must be a list of: {', '.join(CONTROLS)}")
    seq = bool(args.get("sequence", False))
    nframes = frames[1] - frames[0] + 1
    if seq and nframes > tier["max_seq"]:
        raise OpError(f"{tier_name} sequences are at most {tier['max_seq']} frames; split the shot or pick a higher tier")
    # Resolution: the scene's aspect, longest side from the tier, unless given.
    aspect = sc.render.resolution_x / max(sc.render.resolution_y, 1)
    if "width" in args or "height" in args:
        w = _int(args, "width", sc.render.resolution_x, 64, _ops.MAX_RES)
        h = _int(args, "height", round(w / aspect), 64, _ops.MAX_RES)
    else:
        long = tier["long"]
        w, h = (long, round(long / aspect)) if aspect >= 1 else (round(long * aspect), long)
    w, h = w - (w % 2), h - (h % 2)
    engine = _choice(args, "engine", tier["engine"], ("cycles", "eevee", "workbench"))
    samples = _int(args, "samples", tier["samples"], 1, 4096)
    look = args.get("look")
    t0 = time.monotonic()
    files = []

    def add(path, kind, **extra):
        files.append({"path": os.path.relpath(os.path.join(home, os.path.relpath(path, d)), _root()), "kind": kind, "bytes": os.path.getsize(path),
                      "sha256": _sha256(path), **extra})

    old_cam, old_frame = sc.camera, sc.frame_current
    sv, scope = _Saved(), Scope(sc, isolated=True)
    try:
        sv.set(sc, "camera", cam)
        near, far = _visible_depth_range(sc, cam, frames, w, h, d)
        near = _num(args, "depth_near", near, 1e-4, 1e6)
        far = _num(args, "depth_far", far, near * 1.0001, 1e7)
        base = {"width": w, "height": h, "engine": engine, "samples": samples}
        if look:
            base["look"] = look
        r = sc.render
        rate = r.fps, r.fps_base
        sv.set(r, "resolution_x", r.resolution_x)
        sv.set(r, "resolution_y", r.resolution_y)
        sv.set(r, "engine", r.engine)
        sv.set(r, "filepath", r.filepath)
        if "beauty" in controls:
            for tag, f in (("start", frames[0]), ("end", frames[1])):
                p = os.path.join(d, f"beauty_{tag}.png")
                yield from _render_still.steps(sc, p, f, base)
                add(p, "beauty", frame=f)
            if seq:
                sv.set(sc, "frame_start", frames[0])
                sv.set(sc, "frame_end", frames[1])
                sv.set(sc, "frame_step", 1)
                _ops._configure_render(base, across_frames=True)
                pre = os.path.join(d, "beauty", "beauty_")
                os.makedirs(os.path.dirname(pre), exist_ok=True)
                r.filepath = pre
                r.use_file_extension = True
                Playback(sc).to(frames[1])
                yield {"animation": True}, {"at": 1, "of": nframes}
                outputs.whole(os.path.dirname(pre))
                _renumber(os.path.dirname(pre), "beauty_", frames)
                vid = _encode_video(os.path.join(d, "beauty", "beauty_0001.png"), nframes, rate,
                                    os.path.join(d, "beauty.mp4"))
                add(vid, "beauty_video", frames=nframes)
        if "clay" in controls:
            for tag, f in (("start", frames[0]), ("end", frames[1])):
                p = os.path.join(d, f"clay_{tag}.png")
                yield from _render_still.steps(sc, p, f, {"width": w, "height": h, "engine": "workbench"})
                add(p, "clay", frame=f)
        csamp = _int(args, "control_samples", tier["csamples"], 1, 64)
        want_depth = any(c in controls for c in ("depth", "edges"))
        want_normal = any(c in controls for c in ("normal", "edges"))
        for tag, f in (("start", frames[0]), ("end", frames[1])):
            if want_depth:
                p = os.path.join(d, f"depth_{tag}.png")
                yield from _render_controls.steps(sc, "depth", p, [f, f], w, h, csamp, near, far, False)
                if "depth" in controls:
                    add(p, "depth", frame=f, encoding="inverse_depth_16bit")
            if want_normal:
                p = os.path.join(d, f"normal_{tag}.png")
                yield from _render_controls.steps(sc, "normal", p, [f, f], w, h, csamp, near, far, False)
                if "normal" in controls:
                    add(p, "normal", frame=f, encoding="camera_space_opengl")
            if "edges" in controls:
                e = _edges(os.path.join(d, f"depth_{tag}.png"), os.path.join(d, f"normal_{tag}.png"))
                p = os.path.join(d, f"edges_{tag}.png")
                _save_pixels(p, np.repeat(e[..., None].astype(np.float32), 3, axis=2))
                add(p, "edges", frame=f)
        if tier_name == "cinema" and "depth" in controls:
            p = os.path.join(d, "depth_start.exr")
            yield from _render_controls.steps(sc, "depth_raw", p, [frames[0]] * 2, w, h, csamp, near, far, False)
            add(p, "depth_metric", frame=frames[0], encoding="view_z_meters_float32")
        if seq and (want_depth or want_normal):
            for kind in ("depth", "normal"):
                if kind == "depth" and not want_depth or kind == "normal" and not want_normal:
                    continue
                pre = os.path.join(d, kind, f"{kind}_")
                os.makedirs(os.path.dirname(pre), exist_ok=True)
                yield from _render_controls.steps(sc, kind, pre, frames, w, h, csamp, near, far, True)
                _renumber(os.path.dirname(pre), f"{kind}_", frames)
                if kind in controls:
                    vid = _encode_video(pre + "0001.png", nframes, rate, os.path.join(d, f"{kind}.mp4"))
                    add(vid, f"{kind}_video", frames=nframes)
            if "edges" in controls:
                os.makedirs(os.path.join(d, "edges"), exist_ok=True)
                for i in range(1, nframes + 1):
                    e = _edges(os.path.join(d, "depth", f"depth_{i:04d}.png"),
                               os.path.join(d, "normal", f"normal_{i:04d}.png"))
                    _save_pixels(os.path.join(d, "edges", f"edges_{i:04d}.png"),
                                 np.repeat(e[..., None].astype(np.float32), 3, axis=2))
                vid = _encode_video(os.path.join(d, "edges", "edges_0001.png"), nframes, rate,
                                    os.path.join(d, "edges.mp4"))
                add(vid, "edges_video", frames=nframes)
        pose_summary = None
        arms = [o for o in sc.objects if o.type == "ARMATURE" and not o.hide_render]
        if "pose" in controls and arms:
            op_map = args.get("openpose_map") or {}
            if not isinstance(op_map, dict) or any(k not in OPENPOSE or not isinstance(v, str) or len(v) > 160
                                                   for k, v in op_map.items()):
                raise OpError(f"openpose_map keys must be from: {', '.join(OPENPOSE)}; values 'Armature/bone[:head|:tail]'")
            track = []
            pose_frames = range(frames[0], frames[1] + 1) if seq else (frames[0], frames[1])
            if seq:
                os.makedirs(os.path.join(d, "pose"), exist_ok=True)
            for i, f in enumerate(pose_frames, start=1):
                sc.frame_set(f)
                joints, people = _pose_frame(sc, cam, arms, w, h, op_map)
                track.append({"frame": f, "joints": joints, **({"people": people} if people else {})})
                if seq:
                    _pose_image(arms, joints, people, w, h, os.path.join(d, "pose", f"pose_{i:04d}.png"))
                if f in (frames[0], frames[1]):
                    tag = "start" if f == frames[0] else "end"
                    p = os.path.join(d, f"pose_{tag}.png")
                    _pose_image(arms, joints, people, w, h, p)
                    add(p, "pose", frame=f, style="openpose_body18" if people else "bones")
            p = os.path.join(d, "pose.json")
            with open(p, "w") as fh:
                json.dump({"format": "bgmcp.pose/1", "width": w, "height": h,
                           "coords": "pixels, origin top left; [x, y, depth, visible]",
                           "openpose_keys": list(OPENPOSE) if op_map else None, "frames": track}, fh,
                          separators=(",", ":"))
            add(p, "pose_json")
            if seq:
                vid = _encode_video(os.path.join(d, "pose", "pose_0001.png"), len(track), rate,
                                    os.path.join(d, "pose.mp4"))
                add(vid, "pose_video", frames=len(track))
            visible = sum(1 for j in track[0]["joints"].values() if j["head"][3])
            pose_summary = {"armatures": [a.name for a in arms], "bones": len(track[0]["joints"]),
                            "visible_at_start": visible, "openpose": bool(op_map)}
        move = _describe_move(sc, cam, frames, (near + far) / 2)
        if "camera" in controls:
            p = os.path.join(d, "camera.json")
            with open(p, "w") as fh:
                json.dump({"format": "bgmcp.camera/1", "width": w, "height": h, "fps": _fps(sc),
                           "conventions": {"blender_c2w": "camera looks down -Z, +Y up, meters, Z-up world",
                                           "opencv_w2c": "x right, y down, z forward"},
                           "move": move, "frames": _camera_track(sc, cam, frames, w, h)}, fh, separators=(",", ":"))
            add(p, "camera_json")
    finally:
        sv.restore()
        sc.camera = old_cam
        sc.frame_set(old_frame)
        scope.restore()  # samples, noise removal, look: they were for this pack
    warning = _loop_warning(sc, controls)
    fps = _fps(sc)
    manifest = {
        "schema": SCHEMA, "shot": shot, "tier": tier_name, "camera": cam.name, "frames": frames,
        "fps": round(fps, 4), "duration_s": round(nframes / fps, 4), "width": w, "height": h,
        "aspect": round(w / h, 4), "sequence": seq,
        "depth": {"near_m": round(near, 4), "far_m": round(far, 4),
                  "encoding": "16-bit PNG, inverse depth normalized: 1 = near, 0 = far or background"},
        "normal": {"encoding": "camera space, RGB = (x right, y up, z toward camera) * 0.5 + 0.5; background black"},
        "prompt_facts": {"camera_move": move["text"], "lens": move["lens"], "seconds": move["seconds"],
                         "aspect": f"{w / h:.2f}:1"},
        "blender": bpy.app.version_string, "files": files,
    }
    if warning:
        manifest["warning"] = warning
    mp = os.path.join(d, "handoff.json")
    with open(mp, "w") as fh:
        json.dump(manifest, fh, indent=1)
    out = {"manifest": os.path.join(home, "handoff.json"), "tier": tier_name, "size": [w, h], "frames": frames, "files": len(files),
           "depth_m": [round(near, 3), round(far, 3)], "camera_move": move["text"], "lens": move["lens"],
           "seconds": round(time.monotonic() - t0, 2)}
    if pose_summary:
        out["pose"] = pose_summary
    if warning:
        out["warning"] = warning
    return out


def _loop_warning(sc, controls):
    """Depth, and edges drawn from it, show an AI video model that an impossible loop is really open."""
    leaks = [c for c in ("depth", "edges") if c in controls]
    # While something travels a loop, it and its twin take turns being hidden: either one shows it.
    shown = {o.get("bgmcp_twin_of", o.name) for o in sc.objects if not o.hide_render or (
        o.animation_data and any(fc.data_path == "hide_render" for fc in _ops._fcurves(o.animation_data)))}
    loops = [o.name for o in sc.objects if '"type": "loop"' in str(o.get("bgmcp_impossible", "")) and o.name in shown]
    if not loops or not leaks:
        return None
    return (f"{', '.join(loops)[:120]}: an impossible object that only closes in the picture. {' and '.join(leaks).capitalize()} show "
            "its real, broken shape. Guide the model with beauty and normal instead")


def _renumber(folder, prefix, frames):
    """Blender names frames by scene frame number; renumber them 0001.. so every pack reads the same."""
    moves = []
    for i, f in enumerate(range(frames[0], frames[1] + 1), start=1):
        src = os.path.join(folder, f"{prefix}{f:04d}.png")
        if not os.path.isfile(src):
            raise OpError(f"missing rendered frame {os.path.basename(src)}")
        if f != i:
            moves.append((src, os.path.join(folder, f"{prefix}{i:04d}.png")))
    # Moving 0000 to 0001 would overwrite the next source. Shift up from the end.
    if frames[0] == 0:
        moves.reverse()
    for src, dst in moves:
        outputs.move(src, dst)


# ---------------------------------------------------------------- plate_ingest

def op_plate_ingest(args):
    path = _path(args, "path", VIDEO_EXT, must_exist=True)
    name = _name(args, "name")
    if bpy.data.movieclips.get(name):
        raise OpError(f"a movie clip named {name!r} exists")
    probe = bpy.data.movieclips.load(path, check_existing=False)
    try:
        frames, (w, h) = probe.frame_duration, tuple(probe.size)
        fps = probe.fps
    finally:
        bpy.data.movieclips.remove(probe)
    if frames < 1 or w < 1:
        raise OpError("the video has no frames Blender can read")
    if frames > 3000:
        raise OpError("plates are at most 3000 frames (125 s at 24 fps)")
    if not math.isfinite(fps) or fps <= 0:
        raise OpError("Blender could not read the video frame rate")
    nominal = max(1, round(fps))
    base = nominal / fps
    # MovieClip.fps is single precision. A base just below 1.001 encodes at 24 instead of 23.976.
    if math.isclose(base, 1.001, rel_tol=1e-7):
        base = 1.001
    folder = os.path.join(_root(), "plates", name)
    _guard_output_path(os.path.realpath(folder), _root())
    os.makedirs(folder, exist_ok=True)
    tmp = bpy.data.scenes.new("bgmcp plate extract")
    try:
        tmp.render.resolution_x, tmp.render.resolution_y = w, h
        tmp.render.resolution_percentage = 100
        tmp.render.fps, tmp.render.fps_base = nominal, base
        sed = tmp.sequence_editor_create()
        sed.strips.new_movie(name="plate", filepath=path, channel=1, frame_start=1)
        tmp.frame_start, tmp.frame_end = 1, frames
        tmp.view_settings.view_transform = "Standard"
        r = tmp.render
        if hasattr(r.image_settings, "media_type"):
            r.image_settings.media_type = "IMAGE"
        r.image_settings.file_format = "PNG"
        r.image_settings.color_mode = "RGB"
        r.use_file_extension = True
        win = bpy.context.window_manager.windows[0] if bpy.context.window_manager.windows else None
        old = win.scene if win else None
        if win:
            win.scene = tmp
        try:
            with bundle(folder) as stage:
                r.filepath = os.path.join(stage, f"{name}_")
                bpy.ops.render.render(animation=True, scene=tmp.name)
        finally:
            if win:
                win.scene = old
    finally:
        bpy.data.scenes.remove(tmp)
    first = os.path.join(folder, f"{name}_0001.png")
    if not os.path.isfile(first):
        raise OpError("frame extraction wrote nothing")
    clip = bpy.data.movieclips.load(first, check_existing=False)
    clip.name = name
    clip.frame_start = 1
    clip["bgmcp_source_fps"] = fps  # The PNG sequence has no intrinsic frame rate.
    result = {"clip": clip.name, "frames": frames, "fps": round(fps, 4), "size": [w, h],
              "duration_s": round(frames / fps, 3), "sequence": first}
    if args.get("shot"):
        mf = os.path.join(_shot_dir(_name(args, "shot"), create=False), "handoff.json")
        if not os.path.isfile(mf):
            raise OpError("no handoff pack for that shot (handoff_pack first)")
        with open(mf) as fh:
            m = json.load(fh)
        result["vs_pack"] = _format_diff(m, frames, fps, w, h)
    if args.get("conform", True):
        sc = _scene()
        sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = w, h, 100
        sc.frame_start, sc.frame_end = 1, frames
        sc.render.fps, sc.render.fps_base = nominal, base
        sc.active_clip = clip
        result["conformed_scene"] = True
    return result


def _format_diff(m, frames, fps, w, h):
    aspect = w / h
    out = {"aspect": [round(m["aspect"], 4), round(aspect, 4)],
           "aspect_ok": abs(aspect - m["aspect"]) / m["aspect"] <= 0.01,
           "fps": [m["fps"], round(fps, 4)], "fps_ok": abs(fps - m["fps"]) < 0.01,
           "duration_s": [m["duration_s"], round(frames / fps, 3)],
           "duration_ok": abs(frames / fps - m["duration_s"]) <= 0.25}
    out["ok"] = out["aspect_ok"] and out["fps_ok"] and out["duration_ok"]
    return out


# ---------------------------------------------------------------- continuity_check

def _gray_small(path, width=256):
    img = bpy.data.images.load(path, check_existing=False)
    try:
        w, h = img.size
        nw, nh = width, max(8, round(width * h / max(w, 1)))
        img.scale(nw, nh)
        px = np.empty(nw * nh * 4, dtype=np.float32)
        img.pixels.foreach_get(px)
    finally:
        bpy.data.images.remove(img)
    px = px.reshape(nh, nw, 4)[..., :3]
    return px, 0.299 * px[..., 0] + 0.587 * px[..., 1] + 0.114 * px[..., 2]


def _resize_bool(mask, shape):
    h, w = mask.shape
    ys = (np.arange(shape[0]) * h / shape[0]).astype(int)
    xs = (np.arange(shape[1]) * w / shape[1]).astype(int)
    # Any edge in the source block counts, so thin lines survive downscaling.
    out = np.zeros(shape, dtype=bool)
    ky, kx = max(1, h // shape[0]), max(1, w // shape[1])
    for dy in range(ky):
        for dx in range(kx):
            out |= mask[np.minimum(ys + dy, h - 1)][:, np.minimum(xs + dx, w - 1)]
    return out


def _dilate(m, r):
    out = m.copy()
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            out |= np.roll(np.roll(m, dy, 0), dx, 1)
    return out


def _ssim(a, b):
    from .ops_track import _box
    c1, c2 = 0.01 ** 2, 0.03 ** 2
    ma, mb = _box(a, 3), _box(b, 3)
    va, vb = _box(a * a, 3) - ma * ma, _box(b * b, 3) - mb * mb
    cov = _box(a * b, 3) - ma * mb
    s = ((2 * ma * mb + c1) * (2 * cov + c2)) / ((ma * ma + mb * mb + c1) * (va + vb + c2))
    return float(s.mean())


def _directions(a):
    """Edge direction per pixel as (cos 2t, sin 2t), scaled by edge strength. Doubling the angle makes
    both sides of a thin line agree, and dark-on-light match light-on-dark."""
    from .ops_track import _box
    gy, gx = np.gradient(_box(a.astype(np.float32), 1))
    power = gx * gx + gy * gy
    strength = np.sqrt(power)
    # The strongest 12% count fully, so a relit or recoloured plate still compares.
    strength = np.minimum(strength / (np.quantile(strength, 0.88) + 1e-6), 1)
    return strength * (gx * gx - gy * gy) / (power + 1e-9), strength * 2 * gx * gy / (power + 1e-9)


def _shift(ref, plate):
    """Translation of plate relative to ref, in fractions of the frame, up to half a frame each way.

    Tries every shift and keeps the one where most of ref's edges meet a plate edge running the same
    way. Phase correlation weighs all frequencies alike, so on a small product over a plain desk its
    peak was noise."""
    h, w = ref.shape
    r, p = _directions(ref), _directions(plate)

    def spectrum(a):
        return np.fft.rfft2(a, (2 * h, 2 * w))  # zero padding: edges must not wrap around the frame

    def by_shift(f):
        full = np.roll(np.fft.irfft2(f, (2 * h, 2 * w)), (h // 2, w // 2), (0, 1))
        return full[:2 * (h // 2) + 1, :2 * (w // 2) + 1]

    match = by_shift(sum(spectrum(a).conj() * spectrum(b) for a, b in zip(r, p)))
    weight = r[0] ** 2 + r[1] ** 2
    total = float(weight.sum())
    if total <= 0:
        return 0.0, 0.0
    in_view = by_shift(spectrum(weight).conj() * spectrum(np.ones((h, w))))
    # At least half of ref's edges must stay in frame. The root keeps a few lucky edges from winning.
    score = np.where(in_view >= 0.5 * total, match / np.sqrt(np.maximum(in_view, 1e-6)), -np.inf)
    y, x = np.unravel_index(int(score.argmax()), score.shape)
    return (x - w // 2) / w, (y - h // 2) / h


def _compare(ref_beauty, ref_edges, plate):
    p_rgb, p_l = _gray_small(plate)
    out = {}
    if ref_edges and os.path.isfile(ref_edges):
        ref = _load_pixels(ref_edges)[..., 0] > 0.5
        ref = _resize_bool(ref, p_l.shape)
        g = _sobel(p_l)
        plate_e = g > np.quantile(g, 0.88)
        near = _dilate(plate_e, 2)
        recall = float((ref & near).sum() / max(ref.sum(), 1))
        chance = float(near.mean())  # what a random edge map would score
        out["structure_kept"] = round(max(0.0, (recall - chance) / max(1 - chance, 1e-6)), 4)
        dx, dy = _shift(ref, p_l)
        out["framing_shift"] = [round(dx, 4), round(dy, 4)]
    if ref_beauty and os.path.isfile(ref_beauty):
        b_rgb, b_l = _gray_small(ref_beauty)
        if b_l.shape == p_l.shape:
            out["ssim"] = round(_ssim(b_l, p_l), 4)
            out["color_shift"] = round(float(np.abs(b_rgb.mean((0, 1)) - p_rgb.mean((0, 1))).mean()), 4)
            out["contrast_ratio"] = round(float((p_l.std() + 1e-6) / (b_l.std() + 1e-6)), 4)
            if "framing_shift" not in out:
                dx, dy = _shift(b_l, p_l)
                out["framing_shift"] = [round(dx, 4), round(dy, 4)]
    return out


def op_continuity_check(args):
    shot = _name(args, "shot")
    d = _shot_dir(shot, create=False)
    mf = os.path.join(d, "handoff.json")
    if not os.path.isfile(mf):
        raise OpError("no handoff pack for that shot (handoff_pack first)")
    with open(mf) as fh:
        m = json.load(fh)
    min_structure = _num(args, "min_structure", 0.6 if m.get("tier") in ("hero", "cinema") else 0.5, 0, 1)
    max_shift = _num(args, "max_shift", 0.03, 0, 0.5)
    max_color = _num(args, "max_color_shift", 0.15, 0, 1)
    pairs = []
    if args.get("clip"):
        from .ops_track import _clip, _sequence_files
        clip = _clip(_name(args, "clip"))
        files = _sequence_files(clip)
        if not files:
            raise OpError("the clip has no frames")
        pairs = [("start", files[0]), ("end", files[-1])]
        if m.get("sequence") and os.path.isdir(os.path.join(d, "edges")):
            n = len(files)
            for k in (1, 2, 3):
                i = round((n - 1) * k / 4)
                pairs.append((f"f{i + 1:04d}", files[i]))
        fps = clip.get("bgmcp_source_fps", clip.fps or m["fps"])
        fmt = _format_diff(m, clip.frame_duration, fps, clip.size[0], clip.size[1])
    elif args.get("image"):
        pairs = [(_choice(args, "against", "start", ("start", "end")), _path(args, "image", (".png", ".jpg", ".jpeg", ".webp"), must_exist=True))]
        fmt = None
    else:
        raise OpError("give clip (from plate_ingest) or image")
    results = {}
    verdicts = []
    for tag, plate in pairs:
        if tag in ("start", "end"):
            ref_b, ref_e = os.path.join(d, f"beauty_{tag}.png"), os.path.join(d, f"edges_{tag}.png")
        else:
            ref_b, ref_e = None, os.path.join(d, "edges", f"edges_{tag[1:]}.png")
        if not os.path.isfile(ref_e):
            ref_e = None
            if os.path.isfile(os.path.join(d, f"depth_{tag}.png")):
                tmp = os.path.join(d, f".edges_{tag}.png")
                e = _edges(os.path.join(d, f"depth_{tag}.png"), os.path.join(d, f"normal_{tag}.png"))
                _save_pixels(tmp, np.repeat(e[..., None].astype(np.float32), 3, axis=2))
                ref_e = tmp
        r = _compare(ref_b if ref_b and os.path.isfile(ref_b) else None, ref_e, plate)
        v = "pass"
        if "structure_kept" in r:
            if r["structure_kept"] < min_structure - 0.15:
                v = "fail"
            elif r["structure_kept"] < min_structure:
                v = "warn"
        if "framing_shift" in r:
            s = max(abs(r["framing_shift"][0]), abs(r["framing_shift"][1]))
            if s > max_shift * 2:
                v = "fail"
            elif s > max_shift and v == "pass":
                v = "warn"
        if r.get("color_shift", 0) > max_color and v == "pass":
            v = "warn"
        r["verdict"] = v
        results[tag] = r
        verdicts.append(v)
    overall = "fail" if "fail" in verdicts else ("warn" if "warn" in verdicts else "pass")
    if fmt and not fmt["ok"] and overall == "pass":
        overall = "warn"
    structure_ok = all(r.get("structure_kept", 0) >= min_structure for r in results.values())
    shift_ok = all(max(map(abs, r.get("framing_shift", [0, 0]))) <= max_shift for r in results.values())
    rec = ("use_blender_camera: the plate kept the previs structure and framing, so composite CG with the "
           "shot camera (camera.json) and skip solving") if structure_ok and shift_ok and (not fmt or fmt["ok"]) else (
           "solve_camera: the plate drifted from the previs; track_features on the plate, then solve_camera, "
           "or regenerate only the failing part")
    report = {"shot": shot, "verdict": overall, "thresholds": {"min_structure": min_structure, "max_shift": max_shift,
                                                               "max_color_shift": max_color},
              "frames": results, "recommendation": rec}
    if fmt:
        report["format"] = fmt
    name = _name(args, "clip", required=False) or "image"
    rp = os.path.join(d, f"check_{name}.json")
    _guard_output_path(os.path.realpath(rp), _root())
    with staged(rp) as part, open(part, "w") as fh:
        json.dump(report, fh, indent=1)
    report["report"] = rp
    return report


OPS = {
    "handoff_pack": op_handoff_pack,
    "plate_ingest": op_plate_ingest,
    "continuity_check": op_continuity_check,
}
