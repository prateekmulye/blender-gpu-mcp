"""Layout toolset, part three: what each camera sees of the things that matter.

One small picture is rendered in which every pixel holds the names of the objects
in it and how much of the pixel each one fills, so a half-transparent veil counts
as half a veil and a scene of a hundred thousand plants costs one render. The
outline each landmark would have with nothing in the way is measured with rays.
The difference between the two is what hides it, by name.
"""

import json
import math
import os
import tempfile

import bpy
import mathutils
import numpy as np

from . import layout_geo as G
from . import ops_tree
from .ops import OpError, _int, _path, _scene, progress, setup_device
from .ops_color import _bundled
from .ops_handoff import _Saved

MASK = 96  # width of the outlines kept in a layout file
BOX = 3.0  # percent of the picture


def quiet(sv, scene, cam, wide, tall):
    """Settings every measuring or review render shares. All go back afterwards."""
    r = scene.render
    sv.set(scene, "camera", cam)
    for k, v in (("resolution_x", wide), ("resolution_y", tall), ("resolution_percentage", 100), ("use_border", False), ("use_compositing", False),
                 ("use_sequencer", False), ("use_single_layer", True), ("use_motion_blur", False), ("use_multiview", False), ("use_overwrite", True), ("filepath", r.filepath)):
        sv.set(r, k, v)
    i = r.image_settings
    for k in ("exr_codec", "color_depth", "color_mode", "file_format", "media_type"):
        if hasattr(i, k):
            sv.items.append((i, k, getattr(i, k)))
    if cam.data.dof:
        sv.set(cam.data.dof, "use_dof", False)


def cycles(sv, scene, samples, bounces=0):
    c = scene.cycles
    sv.set(scene.render, "engine", "CYCLES")
    sv.set(c, "device", c.device)
    setup_device("auto")
    for k, v in (("samples", samples), ("use_adaptive_sampling", False), ("use_denoising", False), ("max_bounces", bounces), ("transparent_max_bounces", 32), ("seed", 0), ("use_animated_seed", False)):
        sv.set(c, k, v)


def size_of(scene, wide):
    """A small picture of the same shape as the scene's."""
    r = scene.render
    shape = r.resolution_x * r.pixel_aspect_x / (r.resolution_y * r.pixel_aspect_y)
    return (wide, max(16, round(wide / shape))) if shape >= 1 else (max(16, round(wide * shape)), wide)


def numbers(scene, cam, wide, tall):
    """(depth, [(name, share of each pixel)]) as this camera sees the scene. Row 0 is the top."""
    vl, sv = bpy.context.view_layer, _Saved()
    fd, path = tempfile.mkstemp(suffix=".exr")
    os.close(fd)
    try:
        quiet(sv, scene, cam, wide, tall)
        sv.set(scene.render, "pixel_aspect_x", 1.0)
        sv.set(scene.render, "pixel_aspect_y", 1.0)
        cycles(sv, scene, 32)
        # Every sample goes through the middle of its pixel, where the rays go too.
        sv.set(scene.cycles, "pixel_filter_type", "BOX")
        sv.set(scene.cycles, "filter_width", 0.01)
        for k, v in (("use_pass_cryptomatte_object", True), ("pass_cryptomatte_depth", 8), ("use_pass_z", True), ("pass_alpha_threshold", 0.0), ("material_override", None)):
            sv.set(vl, k, v)
        i = scene.render.image_settings
        if hasattr(i, "media_type"):
            i.media_type = "MULTI_LAYER_IMAGE"
        i.file_format = "OPEN_EXR_MULTILAYER"
        i.color_depth = "32"
        scene.render.filepath = path
        bpy.ops.render.render(write_still=True)
        return _read(path)
    finally:
        sv.restore()
        if os.path.exists(path):
            os.unlink(path)


def _read(path):
    oiio = _bundled("OpenImageIO")
    f = oiio.ImageInput.open(path)
    if f is None:
        raise OpError("Blender wrote no picture to measure")
    depth, ranks, names = None, [], {}
    try:
        k = 0
        while f.seek_subimage(k, 0):
            s = f.spec()
            for a in s.extra_attribs:
                if a.name.startswith("cryptomatte/") and a.name.endswith("/manifest"):
                    names.update({int(v, 16): n for n, v in json.loads(a.value).items()})
            chan = [c.split(".")[-2] if "." in c else c for c in s.channelnames]
            if "Depth" in chan or any(c.startswith("CryptoObject") for c in chan):
                px = np.asarray(f.read_image(k, 0, 0, s.nchannels, "float"), np.float32).reshape(s.height, s.width, s.nchannels)
                for j, c in enumerate(chan):
                    if c == "Depth":
                        depth = px[:, :, j].copy()
                for j in range(0, len(chan) - 1, 2):
                    if chan[j].startswith("CryptoObject"):
                        ranks.append((px[:, :, j].copy().view(np.uint32), px[:, :, j + 1]))
            k += 1
    finally:
        f.close()
    if depth is None or not ranks:
        raise OpError("this Blender did not write the depth and object passes")
    share = {}
    for ident, w in ranks:
        for v in np.unique(ident[w > 0]):
            m = (ident == v) & (w > 0)
            n = names.get(int(v), f"#{int(v):08x}")
            if n not in share:
                share[n] = np.zeros(depth.shape, np.float32)
            share[n][m] += w[m]
    return depth, share


class Lens:
    """A camera as rays: one through the middle of every pixel, inside the frame or beyond it."""

    def __init__(self, scene, cam):
        self.cam = cam
        if cam.data.type == "PANO":
            raise OpError(f"{cam.name} is panoramic; only perspective and orthographic cameras can be checked")
        self.m = np.array(cam.evaluated_get(bpy.context.evaluated_depsgraph_get()).matrix_world.normalized(), np.float64)
        f = np.array([list(v) for v in cam.data.view_frame(scene=scene)])
        self.ortho = cam.data.type == "ORTHO"
        if not self.ortho:
            f = f / -f[:, 2:3]
        self.lo, self.hi = f[:, :2].min(0), f[:, :2].max(0)
        self.near, self.far = cam.data.clip_start, cam.data.clip_end

    def project(self, co):
        """(x from the left, y from the top, depth), 0 to 1 inside the frame."""
        p = (co - self.m[:3, 3]) @ self.m[:3, :3]
        deep = -p[:, 2]
        xy = p[:, :2] if self.ortho else p[:, :2] / np.maximum(deep, 1e-6)[:, None]
        uv = (xy - self.lo) / (self.hi - self.lo)
        return np.stack([uv[:, 0], 1 - uv[:, 1], deep], 1)

    def rays(self, u, v):
        xy = self.lo + np.stack([u, 1 - v], 1) * (self.hi - self.lo)
        if self.ortho:
            at = np.column_stack([xy, np.zeros(len(u))])
            way = np.tile([0.0, 0.0, -1.0], (len(u), 1))
        else:
            at = np.zeros((len(u), 3))
            way = np.column_stack([xy, -np.ones(len(u))])
        return at @ self.m[:3, :3].T + self.m[:3, 3], way @ self.m[:3, :3].T

    def hit(self, tree, u, v):
        """Depth of the first face of a surface along each ray, inf where it is missed."""
        at, way = self.rays(u, v)
        long = np.linalg.norm(way, axis=1)
        out = np.full(len(u), np.inf)
        V = mathutils.Vector
        for i in range(len(u)):
            got = tree.ray_cast(V(at[i]), V(way[i]))[3]
            if got is not None:
                out[i] = got / long[i]
        return out


class Landmark:
    def __init__(self, label, objs, shown):
        self.label, self.objs = label, objs
        names = {o.name for o in objs}
        self.things = [t for t in shown if t.name in names or t.copy_of in names]
        self.ids = {t.source.name if t.copy_of else t.name for t in self.things}
        self.tree = self.co = None
        if self.things:
            u = G.Union(self.things)
            self.tree, self.co = u.tree, u.co


def _landmark(name, shown):
    objs = []
    for o in G.named([name], "landmarks"):
        objs += [x for x in G.family(o) if x not in objs]
    return Landmark(name, objs, shown)


def _see_through(names):
    """Objects made of glass or water: a render shows what is behind them, bent."""
    out = set()
    for n in names:
        o = bpy.data.objects.get(n)
        mats = [s.material for s in o.material_slots if s.material and s.material.node_tree] if o else []
        for m in mats:
            for k in m.node_tree.nodes:
                if k.type in ("BSDF_GLASS", "BSDF_REFRACTION") or k.type == "BSDF_PRINCIPLED" and k.inputs["Transmission Weight"].default_value > 0.5:
                    out.add(n)
    return out


def _side(q):
    """In words, where something outside the frame is, and how far off in percent of the picture."""
    lo, hi = q[:, :2].min(0), q[:, :2].max(0)
    out = []
    for k, before, after in ((0, "left", "right"), (1, "above", "below")):
        if hi[k] <= 0:
            out.append((before, -hi[k]))
        elif lo[k] >= 1:
            out.append((after, lo[k] - 1))
    return {w: round(100 * float(d), 1) for w, d in out}


def _look(lens, mark, depth, share, final, view):
    """One landmark in one picture."""
    tall, wide = depth.shape
    row = {"landmark": mark.label}
    if not mark.things:
        why = []
        for o in mark.objs[:20]:
            why += [w for w in view.why(o)[0] if w not in why]
        return {**row, "status": "not_rendered", "why": why[:5] or ["it has no surface"]}, None
    q = lens.project(mark.co)
    ahead = q[:, 2] > 0
    if not ahead.any():
        return {**row, "status": "behind_camera", "distance_m": round(float(-q[:, 2].max()), 2)}, None
    # Triangles that pass the lens have no honest outline, so the search stops a little outside the frame.
    lo = np.clip(q[ahead, :2].min(0), -2, 3) if ahead.all() else np.array([-2.0, -2.0])
    hi = np.clip(q[ahead, :2].max(0), -2, 3) if ahead.all() else np.array([3.0, 3.0])
    n = 56
    gu, gv = np.meshgrid(lo[0] + (np.arange(n) + 0.5) / n * (hi[0] - lo[0]), lo[1] + (np.arange(n) + 0.5) / n * (hi[1] - lo[1]))
    gu, gv = gu.ravel(), gv.ravel()
    got = np.isfinite(lens.hit(mark.tree, gu, gv))
    within = (gu >= 0) & (gu <= 1) & (gv >= 0) & (gv <= 1)
    a, b = np.maximum(lo, 0) * [wide, tall], np.minimum(hi, 1) * [wide, tall]
    xs, ys = np.arange(max(0, int(a[0])), min(wide, int(math.ceil(b[0])))), np.arange(max(0, int(a[1])), min(tall, int(math.ceil(b[1]))))
    out = np.full(depth.shape, np.inf)
    if len(xs) and len(ys):
        px, py = np.meshgrid(xs, ys)
        out[py.ravel(), px.ravel()] = lens.hit(mark.tree, (px.ravel() + 0.5) / wide, (py.ravel() + 0.5) / tall)
    own = np.isfinite(out)
    row["in_frame"] = round(float((got & within).sum() / got.sum()), 3) if got.any() else float(own.any())
    if not own.any():
        if got.any() and (got & within).any():
            return {**row, "status": "too_small", "say": "less than a pixel of the picture that was measured"}, None
        return {**row, "status": "out_of_frame", "in_frame": 0.0, "off": _side(q[ahead]), "distance_m": round(float(np.median(q[ahead, 2])), 2)}, None
    near, far = own & (out < lens.near), own & (out > lens.far)
    mine = sum((share[n] for n in mark.ids if n in share), np.zeros(depth.shape, np.float32))
    front = own & (depth < np.where(own, out * 0.996 - 0.02, 0)) & ~near & ~far
    glass = _see_through(n for n in share if n not in mark.ids and (share[n][front] > 0).any())
    hides, total = {}, np.zeros(depth.shape, np.float32)
    for n, w in share.items():
        if n not in mark.ids and (w[front] > 0).any():
            w = np.where(front, w, 0)
            total += w
            hides[n] = w
    # Holes in a leaf or a fence: nothing of it there, and nothing in front of it either.
    real = own & (front | (mine > 0) | near | far)
    count = max(1, int(real.sum()))
    seen = np.where(front, mine / np.maximum(mine + total, 1e-6), 1.0) * (real & ~near & ~far)
    hidden = {n: float((w / np.maximum(mine + total, 1e-6))[front].sum()) / count for n, w in hides.items()}
    through = sum(v for n, v in hidden.items() if n in glass)
    row["visible"] = round(float(seen.sum()) / count, 3)
    if through > 0.01:
        row["behind_glass"] = round(through, 3)
    if hidden and 1 - row["visible"] - through > 0.02:
        row["hidden_by"] = [{"object": n, "share": round(v, 3), "distance_m": round(float(np.median(depth[front & (hides[n] > 0.01)])), 2), **({"see_through": True} if n in glass else {}),
                             **({"partly_transparent": True} if 0.02 < float(np.median(hides[n][hides[n] > 0.01])) < 0.97 and n not in glass else {})}
                            for n, v in sorted(hidden.items(), key=lambda kv: -kv[1])[:4] if v > 0.01]
    yy, xx = np.nonzero(own)
    box = [100 * xx.min() / wide, 100 * yy.min() / tall, 100 * (xx.max() + 1) / wide, 100 * (yy.max() + 1) / tall]
    row["box_percent"] = [round(float(v), 1) for v in box]
    row["share_of_picture"] = round(float(seen.sum()) / depth.size, 4)
    row["pixels"] = [round((box[2] - box[0]) / 100 * final[0]), round((box[3] - box[1]) / 100 * final[1])]
    mid = float(np.median(out[own]))
    row["distance_m"] = [round(float(out[own].min()), 2), round(float(out[own].max()), 2)]
    span = (lens.hi - lens.lo)[0] * (1 if lens.ortho else mid)
    row["mm_per_pixel"] = round(1000 * float(span) / final[0], 2)
    cut = {k: round(float(m.sum()) / count, 3) for k, m in (("near", near), ("far", far)) if m.any()}
    if cut:
        row["clipped"] = {**cut, "clip_m": [round(lens.near, 4), round(lens.far, 2)]}
    faults = []
    if sum(cut.values()) > 0.02:
        faults.append("clipped")
    if row["visible"] + through < 0.05 and sum(cut.values()) < 0.9:
        faults.append("hidden")
    elif row["visible"] + through < 0.75 and row.get("hidden_by"):
        faults.append("partly_hidden")
    if row["in_frame"] < 0.92:
        faults.append("cut_off")
    if max(row["pixels"]) < 24:
        faults.append("too_small")
    row["status"] = faults[0] if faults else "clear"
    if len(faults) > 1:
        row["also"] = faults[1:]
    return row, (np.where(real & ~near & ~far, seen, 0) > 0.25, mid)


# ---------------------------------------------------------------- a layout to hold to

def _small(mask):
    """An outline as rows of hex, 96 wide at most."""
    k = max(1, math.ceil(mask.shape[1] / MASK))
    h, w = mask.shape[0] // k * k, mask.shape[1] // k * k
    m = mask[:h, :w].reshape(h // k, k, w // k, k).mean((1, 3)) >= 0.5
    return {"wide": m.shape[1], "rows": [np.packbits(r).tobytes().hex() for r in m]}


def _big(d):
    return np.array([np.unpackbits(np.frombuffer(bytes.fromhex(r), np.uint8))[: d["wide"]] for r in d["rows"]], bool)


def _against(row, mask, ref):
    """What changed between a kept outline and this one."""
    if ref.get("mask") is None:
        return [] if mask is None else [f"was {ref['status']}, now {row['status']}"]
    if mask is None:
        return [f"was {ref['status']}, now {row['status']}"]
    out = []
    a, b = _big(ref["mask"]), _big(_small(mask[0]))
    if a.shape != b.shape:
        return ["the picture has another shape than the kept layout"]
    both = float((a & b).sum() / max(1, (a | b).sum()))
    row["overlap_with_layout"] = round(both, 3)
    mid = lambda bx: ((bx[0] + bx[2]) / 2, (bx[1] + bx[3]) / 2)  # noqa: E731
    (x, y), (p, q) = mid(row["box_percent"]), mid(ref["box_percent"])
    if max(abs(x - p), abs(y - q)) > BOX:
        out.append(f"moved {x - p:+.1f}% across and {y - q:+.1f}% down the picture")
    grew = math.sqrt(max(1e-9, row["share_of_picture"]) / max(1e-9, ref["share_of_picture"]))
    lost = ref["visible"] - row["visible"]
    if abs(lost) > 0.1:
        by = ", ".join(h["object"] for h in row.get("hidden_by", [])[:2])
        out.append(f"{ref['visible']:.0%} of it was visible, now {row['visible']:.0%}" + (f", behind {by}" if by and lost > 0 else ""))
    elif not 0.87 < grew < 1.15:
        out.append(f"{grew:.2f} times the size in the picture")
    if abs(mask[1] / ref["depth"] - 1) > 0.1:
        out.append(f"was {ref['depth']:.2f} m away, now {mask[1]:.2f} m")
    if both < 0.6 and not out:
        out.append("has another outline")
    return out


def _wanted(row, want):
    out = []
    if "visible" in want:
        v = row.get("visible", 0.0) * row.get("in_frame", 0.0)
        if v < want["visible"]:
            out.append(f"{v:.0%} of it can be seen, wanted {want['visible']:.0%}")
    if "box_percent" in want:
        b, w = row.get("box_percent"), want["box_percent"]
        if b is None:
            out.append("it is not in the picture")
        elif b[0] < w[0] - 0.5 or b[1] < w[1] - 0.5 or b[2] > w[2] + 0.5 or b[3] > w[3] + 0.5:
            out.append(f"it fills {b}, wanted inside {w}")
    if "share_of_picture" in want and row.get("share_of_picture", 0) < want["share_of_picture"]:
        out.append(f"it fills {row.get('share_of_picture', 0):.1%} of the picture, wanted {want['share_of_picture']:.1%}")
    return out


def cameras(args, scene):
    got = args.get("cameras")
    if not got:
        if scene.camera is None:
            raise OpError("the scene has no camera: add one with set_camera")
        return [scene.camera]
    out = [o for o in (scene.objects if got == ["*"] else G.named(got, "cameras")) if o.type == "CAMERA"]
    if not out:
        raise OpError("cameras: none of those is a camera")
    return out


def op_frame_check(args):
    scene = _scene()
    cams = cameras(args, scene)
    frames = args.get("frames") or [scene.frame_current]
    if len(cams) * len(frames) > 48:
        raise OpError(f"{len(cams)} cameras on {len(frames)} frames is more than 48 pictures; ask for fewer")
    wide, tall = size_of(scene, _int(args, "width", 384, 64, 1024))
    r = scene.render
    final = (r.resolution_x * r.resolution_percentage / 100, r.resolution_y * r.resolution_percentage / 100)
    save = _path(args, "save", (".json",)) if args.get("save") else None
    ref = None
    if args.get("compare"):
        with open(_path(args, "compare", (".json",), must_exist=True), encoding="utf-8") as f:
            ref = json.load(f)
        if not isinstance(ref, dict) or ref.get("kind") != "bgmcp-layout":
            raise OpError("compare: that file is not a layout saved by frame_check")
    wants = {w["landmark"]: w for w in args.get("expect") or []}
    names = list(dict.fromkeys([*(args.get("landmarks") or []), *wants, *(n for p in (ref or {}).get("pictures", []) for n in p["landmarks"])]))
    for n in names:
        if ref is None or n in (args.get("landmarks") or []) or n in wants:
            G.named([n], "landmarks")
    now = (scene.frame_current, scene.frame_subframe)
    pictures, keep, bad = [], [], []
    try:
        for f in frames:
            if (scene.frame_current, scene.frame_subframe) != (f, 0.0):
                scene.frame_set(f)
            view = ops_tree.View(bpy.context.view_layer)
            shown = None
            for cam in cams:
                progress(f"{cam.name}, frame {f}")
                depth, share = numbers(scene, cam, wide, tall)
                lens = Lens(scene, cam)
                order = sorted(share, key=lambda n: -float(share[n].sum()))
                if shown is None:
                    shown = G.things()[0]
                    marks = {}
                rows, kept = [], {}
                for n in names or [n for n in order if n in scene.objects][:8]:
                    if n not in marks:
                        try:
                            marks[n] = _landmark(n, shown)
                        except OpError:
                            marks[n] = None  # in the kept layout, gone from the scene
                    if marks[n] is None:
                        row, mask = {"landmark": n, "status": "missing", "why": ["it is no longer in the scene"]}, None
                    else:
                        row, mask = _look(lens, marks[n], depth, share, final, view)
                    fails = _wanted(row, wants[n]) if n in wants else []
                    old = next((p["landmarks"].get(n) for p in (ref or {}).get("pictures", []) if p["camera"] == cam.name and p["frame"] == f), None)
                    if old:
                        fails += _against(row, mask, old)
                    if fails:
                        row["not_as_wanted"] = fails
                    rows.append(row)
                    kept[n] = {k: row[k] for k in ("status", "box_percent", "visible", "in_frame", "share_of_picture") if k in row}
                    kept[n].update(mask=_small(mask[0]) if mask else None, depth=round(mask[1], 4) if mask else None)
                    if fails or not wants.get(n) and not old and row["status"] != "clear":
                        bad.append({"camera": cam.name, "frame": f, "landmark": n, "status": row["status"], **({"say": "; ".join(fails)} if fails else {})})
                pictures.append({"camera": cam.name, "frame": f, "landmarks": rows,
                                 "largest_in_picture": [{"object": n, "share": round(float(share[n].sum()) / depth.size, 3)} for n in order[:6]]})
                keep.append({"camera": cam.name, "frame": f, "landmarks": kept})
        floats = _floating(names, args)
    finally:
        if (scene.frame_current, scene.frame_subframe) != now:
            scene.frame_set(now[0], subframe=now[1])
    if ref:
        done = {(p["camera"], p["frame"]) for p in pictures}
        missing = [f"{p['camera']} at frame {p['frame']}" for p in ref["pictures"] if (p["camera"], p["frame"]) not in done]
    out = {"ok": not bad and not floats.get("floating"), "measured_at": [wide, tall], "picture_size": [round(v) for v in final], "problems": bad[:60], "pictures": pictures, **floats}
    if ref and missing:
        out["not_compared"] = missing[:20]
    if save:
        with open(save, "w", encoding="utf-8") as f:
            json.dump({"kind": "bgmcp-layout", "version": 1, "size": [wide, tall], "pictures": keep}, f)
        out["saved"] = save
    return out


def _floating(names, args):
    """A camera cannot tell a stone in the air from one on the ground, so ask the scene."""
    if not names or args.get("contact") is False:
        return {}
    from . import ops_layout
    objs = [n for n in names if any(x.type in G.SOLID and not x.hide_render for o in _maybe(n) for x in G.family(o))]
    if not objs:
        return {}
    family = [x.name for n in objs for o in _maybe(n) for x in G.family(o)]
    try:
        got = ops_layout.op_layout_check({"objects": family, "checks": ["floating"]})
    except OpError as e:
        return {"contact_not_checked": str(e)}
    rows = [r for r in got["problems"] if r["kind"] == "floating"]
    return {"floating": rows} if rows else {}


def _maybe(name):
    try:
        return G.named([name])
    except OpError:
        return []


OPS = {"frame_check": op_frame_check}
