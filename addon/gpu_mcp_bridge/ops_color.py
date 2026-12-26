"""View layers, light groups and color management for handing shots to other studios.

Color math uses the OpenColorIO and OpenImageIO libraries that ship inside Blender, with
Blender's own config or another studio's. A config or LUT from outside is data: every file it
names is resolved and must stay in the workspace. Same rules as ops.py otherwise.
"""

import json
import os
import re
import shutil
import tempfile
import time

import bpy
import numpy as np

from . import ops as _ops
from . import outputs
from . import frame_jobs
from .ops import OpError, _choice, _configure_render, _int, _name, _num, _obj, _path, _render_format, _scene, _vec
from .ops_handoff import _Saved
from .ops_interchange import _bundled, _frame_range, _inside, _rel, _root, _ws_file
from .ops_render import PASSES
from .playback import Playback

WORKING = ("Linear Rec.709", "Linear Rec.2020", "ACEScg")
INTEROP = {"ACEScg": "lin_ap1_scene", "ACES2065-1": "lin_ap0_scene", "Linear Rec.709": "lin_rec709_scene", "Linear Rec.2020": "lin_rec2020_scene"}
CODECS = {"zip": "ZIP", "zips": "ZIPS", "piz": "PIZ", "dwaa": "DWAA", "dwab": "DWAB", "pxr24": "PXR24", "none": "NONE"}
DEPTHS = {".exr": ("half", "float"), ".dpx": ("10", "8", "12", "16"), ".tif": ("16", "8", "half", "float"), ".tiff": ("16", "8", "half", "float"),
          ".png": ("16", "8"), ".jpg": ("8",), ".jpeg": ("8",)}
LUTS = (".cube", ".3dl", ".csp", ".spi1d", ".spi3d", ".clf")


# ------------------------------------------------------------- view layers

def _tree(lc):
    yield lc
    for c in lc.children:
        yield from _tree(c)


def _emits(o):
    """True for a mesh with a material that gives off light."""
    for slot in o.material_slots:
        m = slot.material
        for n in m.node_tree.nodes if m and m.node_tree else ():
            if n.type == "EMISSION":
                return True
            if n.type == "BSDF_PRINCIPLED":
                s = n.inputs.get("Emission Strength")
                if s and (s.is_linked or s.default_value > 0):
                    return True
    return False


def _show(layer, include, holdout, indirect):
    """Set what a layer shows. Parents of a chosen collection stay on, so the collection can be seen."""
    root = layer.layer_collection
    if include is not None:
        chosen = include | holdout | indirect

        def walk(lc, inside):
            for c in lc.children:
                here = inside or c.collection.name in chosen
                c.exclude = not (here or any(x.collection.name in chosen for x in _tree(c)))
                walk(c, here)

        walk(root, False)
    for c in _tree(root):
        if c != root and not c.exclude:
            c.holdout = c.collection.name in holdout
            c.indirect_only = c.collection.name in indirect


def _layer_report(vl):
    shown = [c for c in _tree(vl.layer_collection) if c != vl.layer_collection and not c.exclude]
    r = {"name": vl.name, "renders": vl.use, "shows": sorted({c.collection.name for c in shown if not c.holdout and not c.indirect_only}),
         "passes": [k for k, attr in PASSES.items() if getattr(vl, attr, getattr(getattr(vl, "eevee", None), attr, False))]}
    for key, hits in (("holdout", [c for c in shown if c.holdout]), ("indirect_only", [c for c in shown if c.indirect_only])):
        if hits:
            r[key] = sorted({c.collection.name for c in hits})
    for key in ("material_override", "world_override"):
        if getattr(vl, key):
            r[key] = getattr(vl, key).name
    if vl.samples:
        r["samples"] = vl.samples
    if len(vl.aovs):
        r["aovs"] = [a.name for a in vl.aovs]
    if len(vl.lightgroups):
        r["light_groups"] = [g.name for g in vl.lightgroups]
    return r


def _view_report():
    sc = _scene()
    groups = {}
    for o in sc.objects:
        if o.lightgroup:
            groups.setdefault(o.lightgroup, []).append(o.name)
    if sc.world and sc.world.lightgroup:
        groups.setdefault(sc.world.lightgroup, []).append("(world)")
    r = {"layers": [_layer_report(v) for v in sc.view_layers],
         "in_every_layer": sorted(o.name for o in sc.collection.objects if o.type not in ("LIGHT", "CAMERA", "EMPTY", "ARMATURE", "LIGHT_PROBE", "SPEAKER"))[:60],
         "light_groups": {k: sorted(v) for k, v in sorted(groups.items())}}
    lights = {o.name for o in sc.objects if o.type == "LIGHT"}
    dark = [v.name for v in sc.view_layers if v.use and lights and not any(n in v.objects for n in lights)]
    if dark:
        r["warnings"] = [f"{n} has no lights: also include the collection that holds them" for n in dark]
    return r


def op_view_layers(args):
    sc = _scene()
    fills, layers, groups, remove = (args.get(k) or [] for k in ("collections", "layers", "light_groups", "remove"))
    if not (fills or layers or groups or remove):
        return _view_report()
    # Check everything before touching the scene.
    have = {c.name for c in sc.collection.children_recursive}
    moves, moved = [], {}
    for c in fills:
        cname = _name(c)
        if cname not in have and bpy.data.collections.get(cname):
            raise OpError(f"collection {cname} exists but is not in this scene")
        objs = [_obj(_name({"objects": n}, "objects")) for n in c.get("objects") or []]
        for o in objs:
            if moved.setdefault(o.name, cname) != cname:
                raise OpError(f"{o.name} is listed in two collections")
            if o.name not in sc.objects:
                raise OpError(f"{o.name} is not in this scene")
        moves.append((cname, objs))
    known = have | {c for c, _o in moves}
    existing = [v.name for v in sc.view_layers]
    plans, seen = [], set()
    for v in layers:
        lname = _name(v)
        if lname in seen:
            raise OpError(f"layer {lname} is listed twice")
        seen.add(lname)
        sets = {}
        for key in ("include", "holdout", "indirect_only"):
            sets[key] = {_name({key: x}, key) for x in v[key]} if key in v else None
            for x in sets[key] or ():
                if x not in known:
                    raise OpError(f"no collection named {x!r}; there are: {', '.join(sorted(known)) or 'none'}")
        hold, indirect = sets["holdout"] or set(), sets["indirect_only"] or set()
        if hold & indirect:
            raise OpError(f"{sorted(hold & indirect)[0]} cannot be a holdout and indirect_only at once")
        inc = sets["include"]
        if inc is None and lname not in existing:
            inc = set(known)
        if inc is not None and hold - inc:
            raise OpError(f"holdout {sorted(hold - inc)[0]} must also be in include")
        over = {}
        for key, store in (("material_override", bpy.data.materials), ("world_override", bpy.data.worlds)):
            if key in v:
                over[key] = None if v[key] == "None" else store.get(_name(v, key))
                if over[key] is None and v[key] != "None":
                    raise OpError(f"no {key.split('_')[0]} named {v[key]!r}")
        for x in v.get("passes") or []:
            _choice({"passes": x}, "passes", None, tuple(PASSES))
        aovs = [(_name(a), _choice(a, "type", "color", ("color", "value")).upper()) for a in v.get("aovs") or []]
        if len({a for a, _t in aovs}) != len(aovs):
            raise OpError("AOVs need different names")
        samples = _int(v, "samples", 0, 0, 4096)
        plans.append((lname, v, inc, hold, indirect, over, aovs, samples, sets))
    lights, world_group = {}, None
    for g in groups:
        gname = _name(g)
        for n in g.get("lights") or []:
            o = _obj(_name({"lights": n}, "lights"))
            if o.type != "LIGHT" and not (o.type == "MESH" and _emits(o)):
                raise OpError(f"{o.name} is not a light and has no emissive material")
            if lights.setdefault(o.name, gname) != gname:
                raise OpError(f"{o.name} is in two light groups")
        if g.get("world"):
            if world_group or not sc.world:
                raise OpError("the world can be in one light group, and the scene needs a world")
            world_group = gname
    for n in remove:
        if n not in existing or n in seen:
            raise OpError(f"no view layer {n!r} to remove" if n not in existing else f"{n} is both changed and removed")
    if not set(existing) | seen > set(remove):
        raise OpError("a scene needs at least one view layer")

    note = None
    first = existing == ["ViewLayer"] and layers and "ViewLayer" not in seen
    for cname, objs in moves:
        coll = bpy.data.collections.get(cname)
        if not coll:
            coll = bpy.data.collections.new(cname)
            sc.collection.children.link(coll)
        for o in objs:
            for c in list(o.users_collection):
                if c != coll:
                    c.objects.unlink(o)
            if o.name not in coll.objects:
                coll.objects.link(o)
    for lname, v, inc, hold, indirect, over, aovs, samples, sets in plans:
        vl = sc.view_layers.get(lname) or sc.view_layers.new(lname)
        if any(s is not None for s in sets.values()) or inc is not None:
            _show(vl, inc, hold, indirect)
        for key, value in over.items():
            setattr(vl, key, value)
        if "samples" in v:
            vl.samples = samples
        if "passes" in v:
            for k, attr in PASSES.items():
                if hasattr(vl, attr):
                    setattr(vl, attr, k in v["passes"])
        if "aovs" in v:
            while len(vl.aovs):
                vl.active_aov_index = 0
                vl.aovs.remove(vl.aovs[0])
            for a, kind in aovs:
                x = vl.aovs.add()
                x.name, x.type = a, kind
        vl.use = bool(v.get("render", vl.use if lname in existing else True))
    if first:
        sc.view_layers["ViewLayer"].use = False
        note = "ViewLayer still shows everything for editing, but no longer renders"
    for n in remove:
        sc.view_layers.remove(sc.view_layers[n])
    for n, g in lights.items():
        bpy.data.objects[n].lightgroup = g
    if world_group:
        sc.world.lightgroup = world_group
    names = {o.lightgroup for o in sc.objects if o.lightgroup} | ({sc.world.lightgroup} if sc.world and sc.world.lightgroup else set())
    for vl in sc.view_layers:
        for g in sorted(names | {_name(x) for x in groups}):
            if g not in vl.lightgroups:
                vl.lightgroups.add(name=g)
    bpy.context.view_layer.update()
    r = _view_report()
    if note:
        r["note"] = note
    return r


def _keep(sv, owner, *attrs):
    for a in attrs:
        if hasattr(owner, a):
            sv.items.append((owner, a, getattr(owner, a)))


def _exr_parts(path):
    """{channel: 2D array} for every part of an EXR, and its color space id."""
    oiio = _bundled("OpenImageIO")
    f = oiio.ImageInput.open(path)
    if not f:
        raise OpError(f"{_rel(path)} is not a readable image")
    out, i, space = {}, 0, None
    while f.seek_subimage(i, 0):
        s = f.spec()
        space = space or s.get_string_attribute("colorInteropID") or None
        px = np.asarray(f.read_image(i, 0, 0, s.nchannels, oiio.FLOAT)).reshape(s.height, s.width, s.nchannels)
        for c, n in enumerate(s.channelnames):
            out[n] = px[..., c]
        i += 1
    f.close()
    return out, space


@_ops.by_steps
def op_layers_render(args):
    out = _path(args, "output", (".exr",))
    space = _choice(args, "color_space", "ACEScg", tuple(INTEROP))
    codec = _choice(args, "codec", "zip", tuple(CODECS))
    sc = _scene()
    if not sc.camera:
        raise OpError("the scene has no camera")
    names = args.get("layers")
    if names is None:
        layers = [v for v in sc.view_layers if v.use]
    else:
        missing = [n for n in names if n not in sc.view_layers]
        if missing:
            raise OpError(f"no view layer named {missing[0]!r}; there are: {', '.join(v.name for v in sc.view_layers)}")
        layers = [v for v in sc.view_layers if v.name in names]
    if not layers:
        raise OpError("no view layer is set to render")
    frames = range(_frame_range(args, None)[0], _frame_range(args, None)[1] + 1) if "frames" in args else [None]
    stem, split = out[:-4], bool(args.get("split"))
    words = [re.sub(r"[^A-Za-z0-9_.-]", "_", v.name) for v in layers]
    if split and len(set(words)) != len(words):
        raise OpError("two layers would get the same file name; rename one")
    r, fmt, sv = sc.render, sc.render.image_settings, _Saved()
    _keep(sv, r, "engine", "filepath", "resolution_x", "resolution_y", "resolution_percentage", "film_transparent", "use_compositing",
          "use_sequencer", "use_single_layer", "use_file_extension")
    _keep(sv, sc.cycles, "device", "samples", "use_adaptive_sampling", "use_denoising", "denoiser", "denoising_use_gpu")
    _keep(sv, sc.eevee, "taa_render_samples")
    for v in sc.view_layers:
        _keep(sv, v, "use")
    # Colors and format of the format block, innermost last so they go back in a valid order.
    if hasattr(fmt, "linear_colorspace_settings"):
        _keep(sv, fmt.linear_colorspace_settings, "name")
    _keep(sv, fmt, "color_management", "exr_codec", "color_depth", "color_mode", "file_format", "media_type")
    frame, files, t0 = sc.frame_current, [], time.monotonic()
    try:
        engine, device = _configure_render({"denoise": False, **args})
        used = _ops._render_used(sc)
        r.use_compositing = r.use_sequencer = r.use_single_layer = False
        r.use_file_extension = True
        r.film_transparent = bool(args.get("transparent", False))
        _render_format(fmt, "OPEN_EXR_MULTILAYER", "MULTI_LAYER_IMAGE")
        fmt.color_depth, fmt.exr_codec, fmt.color_mode = "32" if args.get("full_float") else "16", CODECS[codec], "RGBA"
        if not hasattr(fmt, "linear_colorspace_settings"):
            raise OpError("this Blender cannot write EXR in a chosen color space; use Blender 5.0 or newer")
        fmt.color_management = "OVERRIDE"
        fmt.linear_colorspace_settings.name = space
        jobs = [([v], f"{stem}_{w}") for v, w in zip(layers, words)] if split else [(layers, stem)]
        where = [(f, chosen, f"{base}.exr" if f is None else f"{base}_{f:04d}.exr") for f in frames for chosen, base in jobs]
        job = frame_jobs.Job(args, [(f, p) for f, _, p in where])
        try:
            kept = len(job.done)
            played = Playback(sc)
            for i, f in enumerate(frames):
                if f in job.done:
                    continue
                frame_jobs.stop_here(len(job.done), len(frames))
                if f is not None:
                    played.to(f)
                for chosen, path in [w[1:] for w in where if w[0] == f]:
                    for v in sc.view_layers:
                        v.use = v in chosen
                    r.filepath = job.waiting(path)
                    try:
                        yield {"write_still": True}, {"at": i + 1, "of": len(frames)}
                    except RuntimeError as e:
                        raise OpError(f"render failed: {str(e)[:300]}")
                    if not os.path.isfile(job.waiting(path)):
                        raise _ops.Stopped(f"Blender wrote no {_rel(path)}: {outputs.trouble(job.waiting(path)) or 'it gives no reason'}")
                    _ops.progress(f"rendered {_rel(path)} (frame {i + 1} of {len(frames)})")
                job.finished(f)
            job.close()
        except _ops.Stopped as e:
            if frames != [None]:
                e.kept = job.said(list(frames), lambda f: f"frames [{f}, {frames[-1]}]", gone=e.gone)
            raise
        finally:
            job.drop()
        files = [p for _, _, p in where]
    finally:
        sv.restore()
        sc.frame_set(frame)
    parts, found = _exr_parts(files[0])
    result = {"files": [_rel(p) for p in files][:200], "written": len(files), "layers": [v.name for v in layers],
              "color_space": next((k for k, v in INTEROP.items() if v == found), found), "engine": engine, **used, "device": device["device"],
              "channels": sorted(parts)[:120], "bytes": sum(os.path.getsize(p) for p in files), "seconds": round(time.monotonic() - t0, 2)}
    if kept:
        result["written"], result["kept"] = len(files) - kept * len(jobs), kept
        result["note"] = f"{kept} frames were finished by the same call before and are unchanged, so they were not rendered again"
    gaps = []
    for v in layers:
        have = [g.name for g in v.lightgroups if f"{v.name}.Combined_{g.name}.R" in parts]
        if have:
            gaps.append(max(float(np.abs(parts[f"{v.name}.Combined.{c}"] - sum(parts[f"{v.name}.Combined_{g}.{c}"] for g in have)).mean()) for c in "RGB"))
    if gaps:
        loose = sorted(o.name for o in sc.objects if o.type == "LIGHT" and not o.lightgroup and not o.hide_render)
        result["light_groups"] = {"error": round(max(gaps), 6), "lights_without_group": loose[:60]}
    elif any(len(v.lightgroups) for v in layers):
        result["light_groups"] = {"error": None, "note": "only Cycles writes light groups"}
    return result


# ------------------------------------------------------------- the scene's color settings

def _now():
    sc = _scene()
    v = sc.view_settings
    return {"display": sc.display_settings.display_device, "view": v.view_transform, "look": v.look, "exposure": round(v.exposure, 4), "gamma": round(v.gamma, 4),
            "white_balance": {"temperature": round(v.white_balance_temperature), "tint": round(v.white_balance_tint, 2)} if getattr(v, "use_white_balance", False) else False}


def _colorspace():
    cs = getattr(bpy.data, "colorspace", None)
    if cs is None or not hasattr(cs, "working_space"):
        raise OpError("this Blender has no working color space setting; use Blender 5.0 or newer")
    return cs


def _enum_error(what, value, e):
    names = re.findall(r"'([^']+)'", str(e).split(" in (", 1)[-1])
    return OpError(f"{what} {value!r} is not available here" + (f"; options: {', '.join(names[:40])}" if names else ""))


def op_color_manage(args):
    sc = _scene()
    v = sc.view_settings
    exposure = _num(args, "exposure", v.exposure, -32, 32)
    gamma = _num(args, "gamma", v.gamma, 0.01, 5)
    wb = args.get("white_balance")
    temp, tint = (_num(wb, "temperature", 6500, 1800, 100000), _num(wb, "tint", 10, -500, 500)) if isinstance(wb, dict) else (0, 0)
    working = _choice(args, "working_space", None, WORKING) if "working_space" in args else None
    if working:
        _colorspace()
    old = (sc.display_settings.display_device, v.view_transform, v.look)
    notes = []

    def put(what, owner, attr, value):
        try:
            setattr(owner, attr, value)
        except TypeError as e:
            raise _enum_error(what, value, e)

    try:
        if "display" in args:
            put("display", sc.display_settings, "display_device", args["display"])
        if "view" in args:
            put("view", v, "view_transform", args["view"])
        elif v.view_transform != old[1]:
            notes.append(f"{old[1]} is not made for this display, so the view is now {v.view_transform}")
        if "look" in args:
            put("look", v, "look", args["look"])
        else:
            try:
                v.look = old[2]
            except TypeError:
                v.look = "None"
                notes.append(f"look {old[2]} does not go with this view, so it is now None")
        if working and working != bpy.data.colorspace.working_space:
            try:
                bpy.ops.wm.set_working_color_space(working_space=working, convert_colors=True)
            except (RuntimeError, TypeError) as e:
                raise OpError(f"working space not changed: {str(e)[:200]}")
            if bpy.data.colorspace.working_space != working:
                raise OpError("working space not changed")
            notes.append("colors in materials, lights and the world were converted")
    except OpError:
        sc.display_settings.display_device = old[0]
        v.view_transform = old[1]
        v.look = old[2]
        raise
    v.exposure, v.gamma = exposure, gamma
    if wb is not None:
        v.use_white_balance = bool(wb)
        if wb:
            v.white_balance_temperature, v.white_balance_tint = temp, tint
    r = {**_now(), "working_space": getattr(getattr(bpy.data, "colorspace", None), "working_space", None)}
    if notes:
        r["notes"] = notes
    return r


# ------------------------------------------------------------- OpenColorIO configs

def _file_transforms(t, ocio):
    if t is None:
        return
    if isinstance(t, ocio.GroupTransform):
        for x in t:
            yield from _file_transforms(x, ocio)
    elif isinstance(t, ocio.FileTransform):
        yield t


def _check_config(cfg, path, ocio):
    """Refuse a config that would read files from outside the workspace."""
    home = os.path.dirname(path)
    searched = [str(x) for x in cfg.getSearchPaths()] or [""]

    def look(text):
        if re.search(r"[$%~]|://|\\", text):
            raise OpError(f"{_rel(path)} takes files from {text!r}, which may be outside the workspace")
        real = os.path.realpath(os.path.join(home, text))
        if not _inside(real):
            raise OpError(f"{_rel(path)} takes files from {text!r}, which is outside the workspace")
        return real

    folders = [look(s) for s in searched]
    d_from, d_to = ocio.COLORSPACE_DIR_FROM_REFERENCE, ocio.COLORSPACE_DIR_TO_REFERENCE
    transforms = [s.getTransform(d) for s in cfg.getColorSpaces(ocio.SEARCH_REFERENCE_SPACE_ALL, ocio.COLORSPACE_ALL) for d in (d_from, d_to)]
    transforms += [v.getTransform(d) for v in cfg.getViewTransforms() for d in (ocio.VIEWTRANSFORM_DIR_FROM_REFERENCE, ocio.VIEWTRANSFORM_DIR_TO_REFERENCE)]
    transforms += [t for x in cfg.getLooks() for t in (x.getTransform(), x.getInverseTransform())]
    transforms += [t for x in cfg.getNamedTransforms(ocio.NAMEDTRANSFORM_ALL) for t in (x.getTransform(ocio.TRANSFORM_DIR_FORWARD), x.getTransform(ocio.TRANSFORM_DIR_INVERSE))]
    for t in transforms:
        for f in _file_transforms(t, ocio):
            look(f.getSrc())
            for folder in folders:
                look(os.path.join(folder, f.getSrc()))


def _config(args):
    """(config, library, True when it is Blender's own)."""
    ocio = _bundled("PyOpenColorIO")
    ocio.ClearAllCaches()  # it remembers LUT files by name, so one written again would be read as the old one
    if args.get("config"):
        path = _path(args, "config", (".ocio",), must_exist=True)
        try:
            cfg = ocio.Config.CreateFromFile(path)
            _check_config(cfg, path, ocio)
            cfg.validate()
        except (ocio.Exception, ocio.ExceptionMissingFile) as e:
            raise OpError(f"{_rel(path)} is not a usable OpenColorIO config: {str(e).replace(_root() + os.sep, '')[:300]}")
        return cfg, ocio, False
    cs = _colorspace()
    cfg = ocio.Config.CreateFromFile(cs.ocio_config_path)
    cfg.setRole("scene_linear", cs.working_space)
    return cfg, ocio, cs.ocio_config_source in ("BLENDER", "FALLBACK")


def _space(cfg, name, key):
    s = cfg.getColorSpace(name) if isinstance(name, str) else None
    if not s:
        near = [n for n in cfg.getColorSpaceNames() if isinstance(name, str) and any(w in n.lower() for w in re.findall(r"[a-z0-9]{3,}", name.lower()))]
        raise OpError(f"{key}: no color space {name!r}" + (f"; close: {', '.join(near[:12])}" if near else "; color_info lists them"))
    return s.getName()


def op_color_info(args):
    cfg, _ocio, _own = _config(args)
    find = str(args.get("find", "")).lower().strip("*")
    names = [n for n in cfg.getColorSpaceNames() if find in n.lower()]
    looks = [n for n in cfg.getLookNames() if find in n.lower()]
    r = {"displays": {d: list(cfg.getViews(d)) for d in cfg.getDisplays()}, "looks": looks[:120], "color_spaces": names[:200]}
    if args.get("config"):
        return {"config": _rel(os.path.realpath(args["config"])), **r}
    cs = _colorspace()
    source = {"BLENDER": "Blender's own", "OCIO": "the OCIO environment variable", "PROJECT": "this show's project folder"}
    return {"config": source.get(cs.ocio_config_source, cs.ocio_config_source.lower()), "now": _now(), "working_space": cs.working_space,
            "working_spaces": list(WORKING), **r}


def _cdl(ocio, c):
    if not isinstance(c, dict) or not c:
        raise OpError("cdl needs slope, offset, power or saturation")
    return ocio.CDLTransform(slope=_vec(c, "slope", [1, 1, 1], 0, 16), offset=_vec(c, "offset", [0, 0, 0], -4, 4),
                             power=_vec(c, "power", [1, 1, 1], 0.05, 16), sat=_num(c, "saturation", 1, 0, 4))


def _lut(ocio, path):
    return ocio.FileTransform(src=path, interpolation=ocio.INTERP_TETRAHEDRAL)


def _viewing(cfg, ocio, src, display, view, look, exposure=0.0, gamma=1.0):
    """From a color space to a finished picture, the way Blender does it."""
    if display not in list(cfg.getDisplays()):
        raise OpError(f"no display {display!r}; options: {', '.join(cfg.getDisplays())}")
    if view not in list(cfg.getViews(display)):
        raise OpError(f"no view {view!r} on {display}; options: {', '.join(cfg.getViews(display))}")
    p = ocio.LegacyViewingPipeline()
    p.setDisplayViewTransform(ocio.DisplayViewTransform(src=src, display=display, view=view))
    if look and look != "None":
        if look not in list(cfg.getLookNames()):
            raise OpError(f"no look {look!r}; options: {', '.join(cfg.getLookNames())}")
        if " - " in look and look.split(" - ")[0] in list(cfg.getViews(display)) and look.split(" - ")[0] != view:
            raise OpError(f"look {look!r} is made for the view {look.split(' - ')[0]}")
        p.setLooksOverrideEnabled(True)
        p.setLooksOverride(look)
    if exposure:
        k = 2.0 ** exposure
        p.setLinearCC(ocio.MatrixTransform([k, 0, 0, 0, 0, k, 0, 0, 0, 0, k, 0, 0, 0, 0, 1]))
    if gamma != 1:
        p.setDisplayCC(ocio.ExponentTransform([1 / gamma] * 3 + [1]))
    return p.getProcessor(cfg, cfg.getCurrentContext()).getDefaultCPUProcessor()


def _apply(ocio, cpu, px):
    """Run a processor over (..., 3) pixels."""
    flat = np.ascontiguousarray(px, dtype=np.float32).reshape(-1, 3).copy()
    cpu.apply(ocio.PackedImageDesc(flat, len(flat), 1, 3))
    return flat.reshape(px.shape)


# ------------------------------------------------------------- images

def _read_image(path, part):
    """(RGB, alpha or None, what the file says about its color, attributes)."""
    oiio = _bundled("OpenImageIO")
    f = oiio.ImageInput.open(path)
    if not f:
        raise OpError(f"{_rel(path)} is not a readable image")
    chans, i, attrs, space = {}, 0, {}, None
    try:
        while f.seek_subimage(i, 0):
            s = f.spec()
            if s.width * s.height > 16384 * 16384:
                raise OpError("images are limited to 16384 x 16384 pixels")
            space = space or s.get_string_attribute("colorInteropID") or None
            names = list(s.channelnames)
            if part is None or any(n.startswith(part + ".") for n in names):
                px = f.read_image(i, 0, 0, s.nchannels, oiio.FLOAT)
                if px is None:
                    raise OpError(f"{_rel(path)} cannot be read: {f.geterror()[:200]}")
                px = np.asarray(px, dtype=np.float32).reshape(s.height, s.width, s.nchannels)
                chans.update({n: px[..., c] for c, n in enumerate(names)})
            attrs = attrs or {a.name: a.value for a in s.extra_attribs}
            i += 1
    finally:
        f.close()
    pre = f"{part}." if part else ""
    if f"{pre}R" not in chans:
        colors = sorted({n[:-2] for n in chans if n.endswith(".R")})
        if part is None and len(colors) == 1:
            pre = colors[0] + "."
        elif part is None and colors:
            raise OpError(f"{_rel(path)} holds several pictures; pick one with part: {', '.join(colors[:40])}")
        elif part is None and len(chans) <= 2 and not any("." in n for n in chans):
            y, *a = chans.values()
            return np.stack([y] * 3, -1), a[0] if a else None, space, attrs
        else:
            raise OpError(f"{_rel(path)} has no color picture {part or ''}".strip())
    rgb = np.stack([chans[pre + c] for c in "RGB"], -1)
    return rgb, chans.get(pre + "A"), space, attrs


def _source_space(cfg, given, said, attrs, ext):
    if given:
        return _space(cfg, given, "from_space"), "you said so"
    if said:
        for s in cfg.getColorSpaces():
            if hasattr(s, "getInteropID") and s.getInteropID() == said:
                return s.getName(), "the file says so"
        if cfg.getColorSpace(said):
            return cfg.getColorSpace(said).getName(), "the file says so"
        raise OpError(f"the file says its color space is {said!r}, which this config does not have; pass from_space")
    if ext == ".dpx":
        raise OpError("a DPX does not say which log space it holds; pass from_space")
    if ext in (".exr", ".hdr"):
        prim = attrs.get("chromaticities")
        if prim is not None:
            known = {"ACEScg": (0.713, 0.293), "ACES2065-1": (0.7347, 0.2653), "Linear Rec.709": (0.64, 0.33), "Linear Rec.2020": (0.708, 0.292)}
            for n, red in known.items():
                if abs(prim[0] - red[0]) < 0.002 and abs(prim[1] - red[1]) < 0.002 and cfg.getColorSpace(n):
                    return n, "from the primaries in the file"
        want, why = "Linear Rec.709", "assumed: the file does not say"
    else:
        want, why = "sRGB", "assumed for this kind of file"
    s = cfg.getColorSpace(want) or (cfg.getColorSpace("scene_linear") if want != "sRGB" else None)
    if not s:
        raise OpError("the file does not say its color space; pass from_space")
    return s.getName(), why


def _write_image(path, rgb, alpha, depth, tag):
    oiio = _bundled("OpenImageIO")
    ext = os.path.splitext(path)[1].lower()
    px = rgb if alpha is None or ext in (".jpg", ".jpeg", ".dpx") else np.concatenate([rgb, alpha[..., None]], -1)
    kind = {"8": "uint8", "10": "uint16", "12": "uint16", "16": "uint16", "half": "half", "float": "float"}[depth]
    spec = oiio.ImageSpec(px.shape[1], px.shape[0], px.shape[2], kind)
    if depth in ("10", "12"):
        spec.attribute("oiio:BitsPerSample", int(depth))
    if tag and ext == ".exr":
        spec.attribute("colorInteropID", tag)
    if ext in (".jpg", ".jpeg"):
        spec.attribute("Compression", "jpeg:95")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = os.path.join(os.path.dirname(path), f".bgmcp-{os.getpid()}{ext}")
    try:
        f = oiio.ImageOutput.create(tmp)
        if not f or not f.open(tmp, spec) or not f.write_image(np.ascontiguousarray(px, dtype=np.float32)) or not f.close():
            raise OpError(f"cannot write {_rel(path)}: {(f.geterror() if f else oiio.geterror())[:200]}")
        outputs.move(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def op_image_convert(args):
    path = _path(args, "path", (".exr", ".tif", ".tiff", ".png", ".jpg", ".jpeg", ".dpx", ".hdr"), must_exist=True)
    out = _path(args, "output", tuple(DEPTHS))
    ext = os.path.splitext(out)[1].lower()
    depth = _choice(args, "depth", DEPTHS[ext][0], DEPTHS[ext])
    to, view = args.get("to_space"), args.get("view")
    if bool(to) == bool(view):
        raise OpError("give to_space (a color space) or view (a finished picture), one of them")
    if view and ("lut" in args or "cdl" in args):
        raise OpError("lut and cdl work in a color space: give to_space instead of view")
    if to and ("display" in args or "look" in args):
        raise OpError("display and look go with view")
    exposure = _num(args, "exposure", 0.0, -32, 32)
    cfg, ocio, _own = _config(args)
    pairs = [(path, out)]
    if args.get("sequence"):
        m = re.fullmatch(r"(.*?)(\d+)(\.[^.]+)", os.path.basename(path))
        if not m:
            raise OpError("the first frame's name must end in a number")
        head, tail = re.fullmatch(r"(.*?)\d*(\.[^.]+)", os.path.basename(out)).groups()
        pairs = []
        for n in sorted(os.listdir(os.path.dirname(path))):
            k = re.fullmatch(re.escape(m[1]) + r"(\d+)" + re.escape(m[3]), n)
            if k and int(k[1]) >= int(m[2]) and len(k[1]) >= len(m[2]):
                pairs.append((os.path.join(os.path.dirname(path), n), os.path.join(os.path.dirname(out), head + k[1] + tail)))
        if len(pairs) > 20000:
            raise OpError("a sequence is limited to 20000 frames")
    sources = {os.path.realpath(a) for a, _b in pairs}
    for a, b in pairs:
        if not _inside(os.path.realpath(a)):
            raise OpError(f"{_rel(a)} is outside the workspace")
        if os.path.realpath(b) in sources:
            raise OpError("output would replace the source; choose another name")
    if to:
        to = _space(cfg, to, "to_space")
    lut = _path(args, "lut", LUTS, must_exist=True) if "lut" in args else None
    cpus = {}

    def processor(src):
        if src not in cpus:
            try:
                if view:
                    cpus[src] = _viewing(cfg, ocio, src, args.get("display", "sRGB"), view, args.get("look"), exposure)
                else:
                    g = ocio.GroupTransform()
                    if exposure:
                        k = 2.0 ** exposure
                        g.appendTransform(ocio.ColorSpaceTransform(src=src, dst="scene_linear"))
                        g.appendTransform(ocio.MatrixTransform([k, 0, 0, 0, 0, k, 0, 0, 0, 0, k, 0, 0, 0, 0, 1]))
                        g.appendTransform(ocio.ColorSpaceTransform(src="scene_linear", dst=to))
                    else:
                        g.appendTransform(ocio.ColorSpaceTransform(src=src, dst=to))
                    if "cdl" in args:
                        g.appendTransform(_cdl(ocio, args["cdl"]))
                    if lut:
                        g.appendTransform(_lut(ocio, lut))
                    cpus[src] = cfg.getProcessor(g).getDefaultCPUProcessor()
            except (ocio.Exception, ocio.ExceptionMissingFile) as e:
                raise OpError(f"OpenColorIO refused: {str(e).replace(_root() + os.sep, '')[:300]}")
        return cpus[src]

    tag = None
    if to and not lut:
        s = cfg.getColorSpace(to)
        tag = INTEROP.get(to) or (s.getInteropID() if hasattr(s, "getInteropID") else None)
    src = why = None
    for i, (a, b) in enumerate(pairs):
        rgb, alpha, said, attrs = _read_image(a, args.get("part"))
        src, why = _source_space(cfg, args.get("from_space"), said, attrs, os.path.splitext(a)[1].lower())
        cpu = processor(src)
        if alpha is not None:  # color math is for plain colors, not ones already multiplied by alpha
            k = np.where(alpha > 1e-6, alpha, 1.0)[..., None]
            rgb = _apply(ocio, cpu, rgb / k) * k
        else:
            rgb = _apply(ocio, cpu, rgb)
        _write_image(b, rgb, alpha, depth, tag)
        if len(pairs) > 1:
            _ops.progress(f"converted {i + 1} of {len(pairs)}")
    r = {"output": _rel(pairs[0][1]), "written": len(pairs), "from": src, "from_because": why, "to": to or f"{args.get('display', 'sRGB')} / {view}",
         "size": [rgb.shape[1], rgb.shape[0]], "depth": depth}
    if len(pairs) > 1:
        r["last"] = _rel(pairs[-1][1])
    if lut:
        r["then_lut"] = _rel(lut)
    return r


# ------------------------------------------------------------- LUTs

def _blender_picture(px, src, display, view, look, exposure, gamma):
    """What Blender itself writes for these colors through a view."""
    sc = _scene()
    v, fmt, sv = sc.view_settings, sc.render.image_settings, _Saved()
    _keep(sv, v, "exposure", "gamma", "look", "view_transform")
    _keep(sv, sc.display_settings, "display_device")
    _keep(sv, sc.render, "dither_intensity")
    _keep(sv, fmt, "color_management", "color_depth", "color_mode", "file_format", "media_type")
    home = tempfile.mkdtemp(prefix=".bgmcp-lut-", dir=_root())
    im = bpy.data.images.new("bgmcp lut check", px.shape[1], px.shape[0], float_buffer=True, is_data=False)
    try:
        im.colorspace_settings.name = src
        rows = np.ones((px.shape[0], px.shape[1], 4), np.float32)
        rows[..., :3] = px[::-1]
        im.pixels.foreach_set(rows.ravel())
        sc.display_settings.display_device = display
        v.view_transform, v.look = view, look or "None"
        v.exposure, v.gamma = exposure, gamma
        sc.render.dither_intensity = 0
        _render_format(fmt, "TIFF")
        fmt.color_mode, fmt.color_depth = "RGB", "16"
        if hasattr(fmt, "color_management"):
            fmt.color_management = "FOLLOW_SCENE"
        out = os.path.join(home, "check.tif")
        im.save_render(out, scene=sc)
        return _read_image(out, None)[0]
    finally:
        bpy.data.images.remove(im)
        sv.restore()
        shutil.rmtree(home, ignore_errors=True)


def op_lut_export(args):
    out = _path(args, "output", (".cube",))
    size = _choice(args, "size", 33, (17, 33, 65))
    sc = _scene()
    v = sc.view_settings
    cfg, ocio, own = _config(args)
    display = args.get("display", sc.display_settings.display_device)
    view = args.get("view", v.view_transform)
    look = args.get("look", v.look if view == v.view_transform else "None")
    use_scene = bool(args.get("scene_exposure", True))
    if use_scene and (getattr(v, "use_white_balance", False) or v.use_curve_mapping):
        raise OpError("the scene's white balance or color curves cannot go in the LUT; turn them off, or pass scene_exposure: false")
    exposure, gamma = (v.exposure, v.gamma) if use_scene else (0.0, 1.0)
    src = _space(cfg, args.get("input_space", "ACEScct"), "input_space")
    if re.match(r"(?i)linear|acescg$|aces2065", src):
        raise OpError(f"{src} is linear, so a LUT would lose the shadows and highlights; use a log space such as ACEScct")
    try:
        cpu = _viewing(cfg, ocio, src, display, view, look, exposure, gamma)
    except (ocio.Exception, ocio.ExceptionMissingFile) as e:
        raise OpError(f"OpenColorIO refused: {str(e)[:300]}")
    t = np.linspace(0, 1, size, dtype=np.float32)
    b, g, r = np.meshgrid(t, t, t, indexing="ij")  # red changes fastest
    table = np.clip(_apply(ocio, cpu, np.stack([r, g, b], -1)), 0, 1).reshape(-1, 3)
    title = re.sub(r'["\r\n]', "", f"{display} / {view}" + (f" / {look}" if look and look != "None" else ""))
    tmp = os.path.join(os.path.dirname(out), f".bgmcp-{os.getpid()}.cube")
    try:
        with open(tmp, "w", encoding="ascii", errors="replace") as f:
            f.write(f'TITLE "{title}"\n# Input: {src}, full range. Output: finished picture for {display}.\n'
                    f"# Exposure {exposure:+g}, gamma {gamma:g}. Made with Blender {bpy.app.version_string}.\nLUT_3D_SIZE {size}\n")
            f.writelines("%.6f %.6f %.6f\n" % tuple(row) for row in table)
        # Read it back and use it on colors it was not made from.
        rng = np.random.default_rng(1)
        px = np.exp(rng.uniform(-6, 2.5, (64, 64, 3))).astype(np.float32)
        linear = "Linear Rec.709" if cfg.getColorSpace("Linear Rec.709") else "scene_linear"
        ocio.ClearAllCaches()
        chain = ocio.GroupTransform([ocio.ColorSpaceTransform(src=linear, dst=src), _lut(ocio, tmp)])
        got = np.clip(_apply(ocio, cfg.getProcessor(chain).getDefaultCPUProcessor(), px), 0, 1)
        if own and not re.search(r"2100|HDR", display):
            against, want = "Blender", _blender_picture(px, linear, display, view, look, exposure, gamma)
        else:
            against = "OpenColorIO"
            want = np.clip(_apply(ocio, _viewing(cfg, ocio, linear, display, view, look, exposure, gamma), px), 0, 1)
        d = np.abs(got - want) * 255
        outputs.move(tmp, out)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    p99 = float(np.quantile(d, 0.99))
    r = {"output": _rel(out), "input_space": src, "display": display, "view": view, "look": look, "exposure": round(exposure, 4), "gamma": round(gamma, 4),
            "size": size, "mean_8bit": round(float(d.mean()), 3), "p99_8bit": round(p99, 2), "worst_8bit": round(float(d.max()), 2),
         "checked_against": against, "bytes": os.path.getsize(out)}
    if p99 > 8:
        r["warning"] = "strong, bright colors differ visibly: this view clips colors in a way a LUT cannot follow in this input space" + ("" if size == 65 else "; size 65 is closer")
    return r


# ------------------------------------------------------------- a show's color folder

def op_color_config(args):
    folder = _path(args, "folder", ())
    show = _name(args)
    if folder == _root():
        raise OpError("folder must be a new folder, not the workspace itself")
    marker = os.path.join(folder, ".blender_project", "project.toml")
    if os.path.isdir(folder) and os.listdir(folder):
        if not args.get("overwrite"):
            raise OpError(f"{_rel(folder)} is not empty; choose a new folder, or pass overwrite to replace its color config")
        if not os.path.isfile(marker):
            raise OpError(f"{_rel(folder)} was not made by color_config, so it is left alone")
    scene = args.get("save_scene")
    if scene is not None:
        scene = _name(args, "save_scene")
        scene += "" if scene.lower().endswith(".blend") else ".blend"
    cfg, ocio, own = _config({})
    if not own:
        raise OpError("this scene already uses another color config; start from a scene with Blender's own")
    source = os.path.dirname(bpy.data.colorspace.ocio_config_path)
    cfg = ocio.Config.CreateFromFile(bpy.data.colorspace.ocio_config_path)
    views, looks, copies = [], [], []
    for g in args.get("grades") or []:
        name = _name(g)
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _.()-]*", name) or " - " in name:
            raise OpError(f"grade name {name!r} must be plain letters, digits, spaces, dots, _ and -")
        kind = _choice(g, "kind", None, ("view", "look"))
        if cfg.getColorSpace(name) or name in list(cfg.getLookNames()) or any(name in list(cfg.getViews(d)) for d in cfg.getDisplays()):
            raise OpError(f"the name {name!r} is taken")
        space = _space(cfg, g.get("space", "ACEScct"), "space")
        if "lut" not in g and "cdl" not in g:
            raise OpError(f"{name} needs a lut or a cdl")
        steps = [_cdl(ocio, g["cdl"])] if "cdl" in g else []
        if "lut" in g:
            real = _ws_file(g["lut"], "lut", LUTS)
            file = f"{len(copies) + 1:02d}_" + re.sub(r"[^A-Za-z0-9_.-]", "_", os.path.basename(real))
            copies.append((real, file))
            steps.append(_lut(ocio, file))
        if kind == "view":
            if "lut" not in g:
                raise OpError(f"{name}: a view needs a LUT that makes the finished picture; a CDL alone is a look")
            display = g.get("display", "sRGB")
            if display not in list(cfg.getDisplays()):
                raise OpError(f"no display {display!r}; options: {', '.join(cfg.getDisplays())}")
            reference = cfg.getRoleColorSpace("aces_interchange") or "ACES2065-1"
            chain = ocio.GroupTransform([ocio.ColorSpaceTransform(src=reference, dst=space), *steps])
            cfg.addColorSpace(ocio.ColorSpace(name=name, family="Views", description=f"{show}: LUT made for {space}", fromReference=chain))
            cfg.addDisplayView(display, name, name)
            if list(cfg.getActiveViews()):
                cfg.addActiveView(name)
            views.append(name)
        else:
            cfg.addLook(ocio.Look(name=name, processSpace=space, transform=ocio.GroupTransform(steps), description=f"{show}: works in {space}"))
            looks.append(name)
    cfg.setDescription(f"{show}. Blender's config with {len(views)} views and {len(looks)} looks added.")
    cfg.setSearchPath("icc:luts:filmic:show")
    os.makedirs(os.path.dirname(folder), exist_ok=True)
    tmp = tempfile.mkdtemp(prefix=".bgmcp-color-", dir=os.path.dirname(folder))
    try:
        home = os.path.join(tmp, "ocio")
        shutil.copytree(source, home)
        os.makedirs(os.path.join(home, "show"))
        for real, file in copies:
            shutil.copyfile(real, os.path.join(home, "show", file))
        path = os.path.join(home, "config.ocio")
        with open(path, "w", encoding="utf-8") as f:
            f.write(cfg.serialize())
        # Read it back from disk and run every new name once.
        try:
            check = ocio.Config.CreateFromFile(path)
            check.validate()
            for g in args.get("grades") or []:
                view = g["name"] if g["kind"] == "view" else "AgX"
                display = g.get("display", "sRGB") if g["kind"] == "view" else "sRGB"
                _viewing(check, ocio, "ACEScg", display, view, g["name"] if g["kind"] == "look" else None)
        except (ocio.Exception, ocio.ExceptionMissingFile) as e:
            raise OpError(f"the config does not work: {str(e).replace(tmp + os.sep, '')[:300]}")
        os.makedirs(os.path.join(tmp, ".blender_project"))
        with open(os.path.join(tmp, ".blender_project", "project.toml"), "w", encoding="utf-8") as f:
            f.write(f'schema_version = 1\nname = {json.dumps(show)}\nocio_config = "{{project_root}}/ocio/config.ocio"\n')
        os.makedirs(folder, exist_ok=True)
        for part in ("ocio", ".blender_project"):
            shutil.rmtree(os.path.join(folder, part), ignore_errors=True)
            os.rename(os.path.join(tmp, part), os.path.join(folder, part))
            outputs.note(os.path.join(folder, part))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    r = {"folder": _rel(folder), "config": _rel(os.path.join(folder, "ocio", "config.ocio")), "views": views, "looks": looks, "valid": True}
    if scene:
        blend = os.path.join(folder, scene)
        bpy.ops.wm.save_as_mainfile(filepath=blend, copy=True, relative_remap=True, check_existing=False)
        outputs.note(blend)
        r["scene"] = _rel(blend)
    return r


OPS = {
    "view_layers": op_view_layers,
    "layers_render": op_layers_render,
    "color_manage": op_color_manage,
    "color_info": op_color_info,
    "image_convert": op_image_convert,
    "lut_export": op_lut_export,
    "color_config": op_color_config,
}
