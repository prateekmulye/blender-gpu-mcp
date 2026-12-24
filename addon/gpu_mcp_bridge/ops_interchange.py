"""Studio file exchange: USD and Alembic in and out, shot files that reference
assets, a measured check of a file against the scene, and delivery folders.

USD files are read with the OpenUSD library that ships inside Blender, not with
Blender's importer, so a check here is a second opinion on what was written.

A USD file can point at other files. Every link is resolved and must stay in the
workspace before anything opens it. Same rules as ops.py otherwise: bounded
arguments, workspace-only paths, no eval/exec.
"""

import glob
import hashlib
import json
import math
import os
import re
import shutil
import tempfile
import time
import zipfile

import bpy
import mathutils
import numpy as np
from mathutils.bvhtree import BVHTree

from . import editable_weather
from . import ops as _ops
from . import outputs
from .ops import OpError, _choice, _guard_output_path, _int, _name, _num, _obj, _path, _scene, _select_only, _vec
from .ops_handoff import _Saved, _fps, _sha256
from .outputs import staged
from .playback import Playback

USD_EXT = (".usd", ".usda", ".usdc", ".usdz")
UNITS = {"meters": 1.0, "centimeters": 0.01, "millimeters": 0.001}
MESH_LIKE = ("MESH", "CURVE", "SURFACE", "FONT", "META")
WRITTEN = MESH_LIKE + ("CAMERA", "LIGHT", "ARMATURE", "CURVES", "POINTCLOUD", "VOLUME", "EMPTY")
# Blender's Alembic writer turns text and lights into empties, so they are not offered.
ABC_KINDS = ("MESH", "CURVE", "SURFACE", "META", "CAMERA", "EMPTY", "ARMATURE", "CURVES", "POINTCLOUD")
PRIM_PATH = r"(/[A-Za-z_][A-Za-z0-9_]*)+"
MAX_LINKED = 5000
DELIVERY = "bgmcp.delivery/1"


def _bundled(module):
    """A library Blender ships with but does not put on the path by itself."""
    try:
        bpy.utils.expose_bundled_modules()
        if module == "PyOpenColorIO":
            import PyOpenColorIO as lib
        elif module == "OpenImageIO":
            import OpenImageIO as lib
        else:
            import pxr as lib
    except (AttributeError, ImportError):
        raise OpError(f"this Blender does not include {module}; use Blender 5.0 or newer")
    return lib


def _pxr():
    _bundled("pxr")
    from pxr import Gf, Sdf, Usd, UsdGeom, UsdSkel, UsdUtils
    return Gf, Sdf, Usd, UsdGeom, UsdSkel, UsdUtils


# ------------------------------------------------------------- paths

def _root():
    return os.path.realpath(_ops.WORKSPACE)


def _rel(path):
    return os.path.relpath(path, _root()).replace(os.sep, "/")


def _inside(real):
    root = _root()
    return real == root or real.startswith(root + os.sep)


def _ws_file(rel, key, exts=(), folder=False):
    """A workspace path that arrives inside a list, checked like the server checks the others."""
    if not isinstance(rel, str) or not 1 <= len(rel) <= 240 or "\\" in rel or ":" in rel or rel.startswith("/"):
        raise OpError(f"{key}: paths must be relative, with forward slashes")
    parts = [x for x in rel.split("/") if x]
    if any(x in (".", "..") or x.startswith(".bgmcp") for x in parts):
        raise OpError(f"{key}: path {rel!r} is not allowed")
    real = os.path.realpath(os.path.join(_root(), *parts))
    if not _inside(real):
        raise OpError(f"{key}: {rel} is outside the workspace")
    if exts and not real.lower().endswith(exts):
        raise OpError(f"{key}: {rel} must end with one of: {', '.join(exts)}")
    if not (os.path.isfile(real) or folder and os.path.isdir(real)):
        raise OpError(f"{key}: {rel} does not exist")
    return real


class _Stage:
    """Write next to the final place, then move everything in at once."""

    def __init__(self, out):
        self.out, self.home = out, os.path.dirname(out)
        self.dir = tempfile.mkdtemp(prefix=".bgmcp-export-", dir=self.home)
        self.path = os.path.join(self.dir, os.path.basename(out))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        shutil.rmtree(self.dir, ignore_errors=True)

    def publish(self, overwrite):
        """Move the file and its textures. Returns the textures' final paths."""
        side, clash = [], []
        for folder, _dirs, files in os.walk(self.dir):
            for f in files:
                src = os.path.join(folder, f)
                if src != self.path:
                    dst = os.path.join(self.home, os.path.relpath(src, self.dir))
                    _guard_output_path(os.path.realpath(dst), _root())
                    if os.path.lexists(dst) and (os.path.islink(dst) or _sha256(dst) != _sha256(src)):
                        clash.append(_rel(dst))
                    side.append((src, dst))
        if clash and not overwrite:
            raise OpError(f"{clash[0]} exists with different content; export to another folder, or pass overwrite")
        for src, dst in side + [(self.path, self.out)]:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            outputs.move(src, dst)
        return sorted(d for _s, d in side)


# ------------------------------------------------------------- what a USD file links to

def _link(owner, authored):
    """Resolve one link of a USD file. Raises when it leaves the workspace."""
    text = authored.split(":SDF_FORMAT_ARGS:")[0]
    who = f"{_rel(owner)} links to {authored!r}, which is outside the workspace"
    if "://" in text or "\\" in text or re.match(r"[A-Za-z]:", text) or text.startswith("~"):
        raise OpError(who)
    real = os.path.realpath(os.path.join(os.path.dirname(owner), text.split("[")[0]))
    if not _inside(real):
        raise OpError(who)
    return real


def _why(e):
    """The readable part of an OpenUSD error, without source locations or absolute paths."""
    text = " ".join(str(e).split())
    return text.split(" : '", 1)[-1].replace(_root() + os.sep, "").rstrip("'")[:200]


def _exists(real):
    """The files behind a link. A <UDIM> tile set or a numbered clip set stands for many."""
    if re.search(r"<UDIM>|#", real):
        return sorted(glob.glob(re.sub(r"<UDIM>|%3CUDIM%3E|#+", "*", glob.escape(real).replace("[#]", "#"))))
    return [real] if os.path.isfile(real) else []


def _layer_links(layer, UsdUtils, Sdf):
    """Every path a layer names: layers, references, payloads, asset values and value clips."""
    links = [x for group in UsdUtils.ExtractExternalReferences(layer.identifier) for x in group]

    def clips(path):
        spec = layer.GetPrimAtPath(path) if path.IsPrimPath() else None
        if spec and spec.HasInfo("clips"):
            for one in dict(spec.GetInfo("clips")).values():
                links.extend(str(v) for k, v in dict(one).items() if k == "templateAssetPath")

    layer.Traverse(Sdf.Path.absoluteRootPath, clips)
    return [x for x in links if x]


def _scan_usd(path):
    """(files used, links that lead nowhere). Checks each link before opening what it points to."""
    _Gf, Sdf, _Usd, _UsdGeom, _UsdSkel, UsdUtils = _pxr()
    todo, used, missing = [path], {path}, []
    while todo:
        cur = todo.pop()
        ext = os.path.splitext(cur)[1].lower()
        if ext == ".mtlx":
            text = open(cur, encoding="utf-8", errors="replace").read()
            links = re.findall(r'(?:href|fileprefix)="([^"]+)"', text) + re.findall(r'type="filename"[^>]*?value="([^"]+)"', text)
        elif ext == ".usdz":
            try:
                inner = [n for n in zipfile.ZipFile(cur).namelist() if n.lower().endswith(USD_EXT[:3])]
            except zipfile.BadZipFile:
                raise OpError(f"{_rel(cur)} is not a readable USD file")
            links = []
            for n in inner:
                layer = Sdf.Layer.FindOrOpen(f"{cur}[{n}]")
                # Links inside the package stay inside it; anything else must stay in the workspace.
                links += [x for x in _layer_links(layer, UsdUtils, Sdf) if x.startswith(("/", "..")) or "://" in x] if layer else []
        elif ext in USD_EXT:
            try:
                layer = Sdf.Layer.FindOrOpen(cur)
                if layer:
                    layer.Reload(True)
            except Exception as e:  # noqa: BLE001 - Tf.ErrorException on a damaged file
                raise OpError(f"{_rel(cur)} is not a readable USD file: {_why(e)}")
            if not layer:
                raise OpError(f"{_rel(cur)} is not a readable USD file")
            links = _layer_links(layer, UsdUtils, Sdf)
        else:
            continue
        for x in links:
            real = _link(cur, x)
            found = _exists(real)
            if not found:
                missing.append(x)
            for f in found:
                if not _inside(os.path.realpath(f)):
                    raise OpError(f"{_rel(cur)} links to {x!r}, which is outside the workspace")
                if f not in used:
                    used.add(f)
                    todo.append(f)
            if len(used) > MAX_LINKED:
                raise OpError(f"{_rel(path)} links to more than {MAX_LINKED} files")
    return sorted(used), sorted(set(missing))


def _open_usd(path):
    files, missing = _scan_usd(path)
    Usd = _pxr()[2]
    try:
        st = Usd.Stage.Open(path)
        st.Reload()
    except Exception as e:  # noqa: BLE001
        raise OpError(f"{_rel(path)} cannot be opened: {_why(e)}")
    return st, files, missing


def _problems(st, limit=20):
    """What OpenUSD's own validators say about a stage."""
    try:
        from pxr import UsdValidation
        found = UsdValidation.ValidationContext(UsdValidation.ValidationRegistry().GetOrLoadAllValidators()).Validate(st)
    except (ImportError, AttributeError):
        return ["OpenUSD validators are not in this Blender"]
    out = []
    for e in found:
        text = f"{e.GetName()}: {' '.join(e.GetMessage().split())}".replace(_root() + os.sep, "")
        if text not in out:
            out.append(text[:300])
    return out[:limit]


def _tidy(x):
    return int(x) if float(x).is_integer() else round(float(x), 6)


def _usd_facts(st):
    UsdGeom = _pxr()[3]
    facts = {"up_axis": str(UsdGeom.GetStageUpAxis(st)), "meters_per_unit": round(UsdGeom.GetStageMetersPerUnit(st), 6),
             "fps": _tidy(st.GetTimeCodesPerSecond()),
             "range": [_tidy(st.GetStartTimeCode()), _tidy(st.GetEndTimeCode())] if st.HasAuthoredTimeCodeRange() else None,
             "default_prim": st.GetDefaultPrim().GetName() if st.GetDefaultPrim() else None}
    return facts


# ------------------------------------------------------------- choosing objects

def _shown(o):
    return bpy.context.view_layer.objects.get(o.name) is not None and o.visible_get() and not o.hide_render


def _picked(args, kinds, skeletons=True):
    """Named objects (an error if one cannot be written), or everything visible."""
    names = args.get("objects")
    if names is None:
        objs = [o for o in bpy.context.view_layer.objects if o.type in kinds and _shown(o)]
        if not objs:
            raise OpError("nothing visible to export")
        return objs, [o.name for o in _scene().objects if o.type in kinds and not _shown(o)]
    if not isinstance(names, list) or not names:
        raise OpError("objects must list object names")
    objs = []
    for n in names:
        o = _obj(_name({"objects": n}, "objects"))
        if o.type not in kinds:
            what = {"FONT": "a text object", "GREASEPENCIL": "a grease pencil drawing"}.get(o.type, f"of type {o.type.lower()}")
            raise OpError(f"{o.name} is {what}, which this file format would leave out; convert it to a mesh first")
        if not _shown(o):
            raise OpError(f"{o.name} is hidden, so it would be left out; show it first")
        objs.append(o)
    for o in list(objs):  # a skinned mesh needs its skeleton
        for m in o.modifiers if skeletons else ():
            if m.type == "ARMATURE" and m.object and m.object not in objs and m.object.name in bpy.context.view_layer.objects:
                objs.append(m.object)
    return objs, []


def _left_out(r, args, kinds, hidden):
    """Say what a whole-scene export did not take along."""
    other = [o.name for o in bpy.context.view_layer.objects if o.type not in kinds and _shown(o)] if "objects" not in args else []
    if hidden:
        r["hidden_left_out"] = sorted(hidden)[:60]
    if other:
        r["type_left_out"] = sorted(other)[:60]
    return r


def _frame_range(args, default):
    fr = args.get("frames", default)
    if not isinstance(fr, list) or len(fr) != 2:
        raise OpError("frames must be [first, last]")
    a, b = (_int({"frames": x}, "frames", None, 0, 1048574) for x in fr)
    if b < a or b - a > 100000:
        raise OpError("frames must be [first, last], last not before first")
    return [a, b]


class _Selection:
    """Select objects for an exporter and put the user's selection back."""

    def __init__(self, objs):
        layer = bpy.context.view_layer
        self.active, self.selected = layer.objects.active, [o for o in layer.objects if o.select_get()]
        self.objs = objs

    def __enter__(self):
        _select_only(self.objs)

    def __exit__(self, *exc):
        _select_only(self.selected)
        bpy.context.view_layer.objects.active = self.active


# ------------------------------------------------------------- USD out

def op_usd_export(args):
    out = _path(args, "output", USD_EXT)
    up = _choice(args, "up", "Y", ("Y", "Z"))
    units = _choice(args, "units", "meters", tuple(UNITS))
    materials = _choice(args, "materials", "preview", ("preview", "materialx", "none"))
    subdivision = _choice(args, "subdivision", "best_match", ("best_match", "tessellate", "ignore"))
    lights, cameras = bool(args.get("lights", True)), bool(args.get("cameras", True))
    kinds = tuple(k for k in WRITTEN if (lights or k != "LIGHT") and (cameras or k != "CAMERA"))
    objs, hidden = _picked(args, kinds)
    sc = _scene()
    animated = bool(args.get("animation", False))
    if "frames" in args and not animated:
        raise OpError("frames needs animation: true")
    fr = _frame_range(args, [sc.frame_start, sc.frame_end])
    Usd = _pxr()[2]
    frame = sc.frame_current
    sv = _Saved()
    with _Stage(out) as stage:
        try:
            if animated:
                sv.set(sc, "frame_start", fr[0])
                sv.set(sc, "frame_end", fr[1])
                Playback(sc).to(fr[1])
            with _Selection(objs), editable_weather.dry() as weather:
                bpy.ops.wm.usd_export(
                    filepath=stage.path, check_existing=False, selected_objects_only="objects" in args,
                    export_animation=animated, evaluation_mode="RENDER",
                    convert_orientation=up == "Y", export_global_forward_selection="NEGATIVE_Z", export_global_up_selection="Y",
                    convert_scene_units=units.upper(), export_materials=materials != "none", generate_preview_surface=True,
                    generate_materialx_network=materials == "materialx", export_textures_mode="NEW", overwrite_textures=True,
                    relative_paths=True, export_subdivision=subdivision.upper(), export_lights=lights, export_cameras=cameras,
                    convert_world_material=lights and "objects" not in args, triangulate_meshes=bool(args.get("triangulate", False)),
                    use_instancing=bool(args.get("instancing", False)), export_hair=True, author_blender_name=True,
                    export_custom_properties=bool(args.get("custom_properties", True)))
        except RuntimeError as e:
            raise OpError(f"USD export failed: {str(e)[:300]}")
        finally:
            sv.restore()
            sc.frame_set(frame)
        if not os.path.isfile(stage.path):
            raise OpError("Blender wrote no USD file")
        st = Usd.Stage.Open(stage.path)
        facts, counts = _usd_facts(st), {}
        written = set()
        for p in st.Traverse():
            counts[p.GetTypeName() or "none"] = counts.get(p.GetTypeName() or "none", 0) + 1
            written |= {p.GetName(), _blender_name(p)}
        problems = _problems(st)
        del st
        lost = [o.name for o in objs if o.name not in written and _usd_name(o.name) not in written]
        textures = stage.publish(bool(args.get("overwrite", False)))
    r = {"output": _rel(out), "bytes": os.path.getsize(out), **facts, "animated": animated,
         "objects": sorted(o.name for o in objs)[:60], "object_count": len(objs), "objects_missing": sorted(lost)[:60],
         "prims": counts, "textures": [_rel(t) for t in textures][:60], "problems": problems}
    if weather and materials != "none":
        r["problems"] = [*problems, editable_weather.LEFT_OUT.format(" and ".join(weather), "USD")]
    return _left_out(r, args, kinds, hidden)


def _usd_name(name):
    _bundled("pxr")
    from pxr import Tf
    return Tf.MakeValidIdentifier(name)


def _blender_name(prim):
    a = prim.GetAttribute("userProperties:blender:object_name")
    return a.Get() if a and a.HasAuthoredValue() else None


# ------------------------------------------------------------- imports

IDS = ("objects", "meshes", "cameras", "lights", "armatures", "curves", "hair_curves", "pointclouds", "volumes", "materials", "images",
       "worlds", "actions", "shape_keys", "cache_files", "collections", "node_groups", "texts")


class _Added:
    """Everything an importer adds, so a failed or temporary import leaves nothing behind."""

    def __init__(self):
        self.before = {k: {x.session_uid for x in getattr(bpy.data, k)} for k in IDS if hasattr(bpy.data, k)}

    def new(self, kind):
        return [x for x in getattr(bpy.data, kind) if x.session_uid not in self.before[kind]]

    def undo(self):
        for kind in self.before:
            ids = getattr(bpy.data, kind)
            if hasattr(ids, "remove"):
                for x in self.new(kind):
                    ids.remove(x)
        bpy.context.view_layer.update()


def _layer_of(coll, at=None):
    at = at or bpy.context.view_layer.layer_collection
    if at.collection == coll:
        return at
    return next((x for x in (_layer_of(coll, c) for c in at.children) if x), None)


def _import_into(cname, run):
    """Run an importer with a new collection active. Undone if it fails or brings nothing."""
    sc, layer = _scene(), bpy.context.view_layer
    if bpy.data.collections.get(cname):
        raise OpError(f"a collection named {cname!r} exists; choose another name")
    added = _Added()
    coll = bpy.data.collections.new(cname)
    sc.collection.children.link(coll)
    active, chosen, picked = layer.active_layer_collection, layer.objects.active, [o for o in layer.objects if o.select_get()]
    try:
        layer.active_layer_collection = _layer_of(coll)
        run()
        new = added.new("objects")
        if not new:
            raise OpError("nothing was imported")
        for o in new:
            if o.name not in coll.all_objects:
                coll.objects.link(o)
    except Exception as e:
        added.undo()
        if isinstance(e, RuntimeError):
            raise OpError(f"import failed: {' '.join(str(e).split())[:300]}")
        raise
    finally:
        layer.active_layer_collection = active
        _select_only(picked)
        layer.objects.active = chosen
    return coll, new, added


def _by_type(objs):
    n = {}
    for o in objs:
        n[o.type.lower()] = n.get(o.type.lower(), 0) + 1
    return n


def _collection_name(args, path):
    return _name(args, "collection", required=False) or re.sub(r"[/\\]", "_", os.path.splitext(os.path.basename(path))[0])[:63].lstrip(".") or "Import"


def _set_fps(sc, fps):
    whole = round(fps)
    near = whole if abs(fps - whole) < 1e-3 else math.ceil(fps)
    sc.render.fps, sc.render.fps_base = max(1, near), max(1, near) / fps


def _pick_variants(st, picks):
    """Checked (prim, set, choice) list."""
    if not isinstance(picks, list):
        raise OpError("variants must be a list")
    out = []
    for v in picks:
        prim = st.GetPrimAtPath(_prim_path(v.get("prim")))
        if not prim:
            raise OpError(f"no prim at {v.get('prim')} in the file")
        sets = prim.GetVariantSets()
        if v.get("set") not in sets.GetNames():
            raise OpError(f"{v['prim']} has no variant set {v.get('set')!r}; it has: {', '.join(sets.GetNames()) or 'none'}")
        have = sets.GetVariantSet(v["set"]).GetVariantNames()
        if v.get("choice") not in have:
            raise OpError(f"variant {v.get('choice')!r} is not one of: {', '.join(have)}")
        # A pick can bring in prims that hold the next set, so choose as we go (in memory only).
        st.SetEditTarget(st.GetSessionLayer())
        sets.GetVariantSet(v["set"]).SetVariantSelection(v["choice"])
        out.append((v["prim"], v["set"], v["choice"]))
    return out


def _prim_path(p):
    if not isinstance(p, str) or len(p) > 512 or not re.fullmatch(PRIM_PATH, p):
        raise OpError(f"{p!r} is not a prim path like /root/House (letters, digits and _)")
    return p


def _pick_file(path, st, picks):
    """A small layer over the file that holds the picks, since Blender's importer cannot take them."""
    Sdf, UsdGeom = _pxr()[1], _pxr()[3]
    tag = hashlib.sha256(json.dumps(picks).encode()).hexdigest()[:8]
    wrap = os.path.join(os.path.dirname(path), f"{os.path.splitext(os.path.basename(path))[0]}.pick-{tag}.usda")
    layer = Sdf.Layer.CreateAnonymous(".usda")
    layer.subLayerPaths.append("./" + os.path.basename(path))
    stage = _pxr()[2].Stage.Open(layer)
    UsdGeom.SetStageUpAxis(stage, UsdGeom.GetStageUpAxis(st))
    UsdGeom.SetStageMetersPerUnit(stage, UsdGeom.GetStageMetersPerUnit(st))
    stage.SetTimeCodesPerSecond(st.GetTimeCodesPerSecond())
    if st.HasAuthoredTimeCodeRange():
        stage.SetStartTimeCode(st.GetStartTimeCode())
        stage.SetEndTimeCode(st.GetEndTimeCode())
    if st.GetDefaultPrim():
        layer.defaultPrim = st.GetDefaultPrim().GetName()
    for prim, vset, choice in picks:
        Sdf.CreatePrimInLayer(layer, prim).variantSelections[vset] = choice
    with staged(wrap) as part:
        layer.Export(part)
    return wrap


def op_usd_import(args):
    path = _path(args, "path", USD_EXT, must_exist=True)
    cname = _collection_name(args, path)
    scale = _num(args, "scale", 1.0, 1e-4, 1e4)
    st, _files, missing = _open_usd(path)
    picks = _pick_variants(st, args.get("variants") or [])
    prims = [_prim_path(p) for p in args.get("prims") or []]
    for p in prims:
        if not st.GetPrimAtPath(p):
            raise OpError(f"there is no prim at {p}; usd_info lists them")
    facts = _usd_facts(st)
    source = _pick_file(path, st, picks) if picks else path
    del st
    sc = _scene()
    timed = bool(args.get("set_timeline", False))

    def run():
        bpy.ops.wm.usd_import(
            filepath=source, relative_path=False, scale=scale, set_frame_range=timed, prim_path_mask=",".join(prims),
            import_materials=bool(args.get("materials", True)), import_cameras=bool(args.get("cameras", True)),
            import_lights=bool(args.get("lights", True)), create_world_material=bool(args.get("world", False)),
            import_textures_mode="IMPORT_PACK", import_subdivision=True, create_collection=False, apply_unit_conversion_scale=True)

    try:
        coll, new, added = _import_into(cname, run)
    except Exception:
        if source != path:
            os.remove(source)
        raise
    streaming = [c.name for c in added.new("cache_files")]
    if source != path and not streaming:
        os.remove(source)
    warnings = [f"missing file: {m}" for m in missing[:20]]
    if timed:
        _set_fps(sc, facts["fps"])
        if facts["range"]:
            sc.frame_set(sc.frame_start)
    elif facts["range"] and abs(facts["fps"] - _fps(sc)) > 0.01:
        warnings.append(f"the file runs at {facts['fps']} fps and the scene at {round(_fps(sc), 3)}; motion plays at the scene's speed (set_timeline takes the file's)")
    if streaming:
        warnings.append(f"deforming meshes keep reading {_rel(source)}; leave it in place")
    return {"collection": coll.name, "imported": sorted(o.name for o in new)[:100], "count": len(new), "types": _by_type(new),
            "file_up_axis": facts["up_axis"], "file_meters_per_unit": facts["meters_per_unit"], "file_fps": facts["fps"],
            "file_range": facts["range"], "warnings": warnings}


def op_usd_info(args):
    path = _path(args, "path", USD_EXT, must_exist=True)
    limit = _int(args, "limit", 60, 1, 500)
    st, files, missing = _open_usd(path)
    Usd = _pxr()[2]
    top = st.GetPseudoRoot()
    if args.get("under"):
        top = st.GetPrimAtPath(_prim_path(args["under"]))
        if not top:
            raise OpError(f"there is no prim at {args['under']}")
    counts, prims, variants, total = {}, [], [], 0
    for p in Usd.PrimRange(top):
        if p.IsPseudoRoot():
            continue
        total += 1
        kind = p.GetTypeName() or "none"
        counts[kind] = counts.get(kind, 0) + 1
        if len(prims) < limit:
            prims.append(f"{p.GetPath()} {kind}" + (" (instance)" if p.IsInstance() else ""))
        for s in p.GetVariantSets().GetNames():
            v = p.GetVariantSets().GetVariantSet(s)
            variants.append({"prim": str(p.GetPath()), "set": s, "options": sorted(v.GetVariantNames()), "selected": v.GetVariantSelection()})
    r = {"path": _rel(path), **_usd_facts(st), "types": counts, "prim_count": total, "prims": prims, "variants": variants[:60],
         "files": [_rel(f) for f in files][:100], "file_count": len(files), "missing_files": missing[:60], "problems": _problems(st)}
    return r


# ------------------------------------------------------------- composing USD

def op_usd_compose(args):
    out = _path(args, "output", (".usda", ".usd"))
    layers, refs, vsets = args.get("sublayers") or [], args.get("references") or [], args.get("variants") or []
    if not layers and not refs and not vsets:
        raise OpError("give sublayers, references or variants")
    _Gf, Sdf, Usd, UsdGeom, _UsdSkel, _UsdUtils = _pxr()
    here = os.path.dirname(out)

    def asset(rel, key):
        real = _ws_file(rel, key, USD_EXT)
        files, missing = _scan_usd(real)
        if out in files:
            raise OpError(f"{key}: {rel} already links to {_rel(out)}, so the file would contain itself")
        if missing:
            raise OpError(f"{key}: {rel} links to a missing file: {missing[0]}")
        link = os.path.relpath(real, here).replace(os.sep, "/")
        return real, link if link.startswith("..") else "./" + link

    under = [asset(x, "sublayers") for x in layers]
    first = [Usd.Stage.Open(real) for real, _l in under]
    up = next((str(UsdGeom.GetStageUpAxis(s)) for s in first if s.HasAuthoredMetadata("upAxis")), "Y")
    mpu = next((UsdGeom.GetStageMetersPerUnit(s) for s in first if s.HasAuthoredMetadata("metersPerUnit")), 1.0)
    up = _choice(args, "up", up, ("Y", "Z"))
    if "units" in args:
        mpu = UNITS[_choice(args, "units", None, tuple(UNITS))]
    fps = next((s.GetTimeCodesPerSecond() for s in first if s.HasAuthoredMetadata("timeCodesPerSecond")), _fps(_scene()))
    fps = _num(args, "fps", fps, 1, 240)
    span = next(([s.GetStartTimeCode(), s.GetEndTimeCode()] for s in first if s.HasAuthoredTimeCodeRange()), None)
    if "frames" in args:
        span = _frame_range(args, None)
    for (real, _l), s in zip(under, first):
        units_off = s.HasAuthoredMetadata("metersPerUnit") and abs(UsdGeom.GetStageMetersPerUnit(s) - mpu) > mpu * 1e-6
        if units_off or s.HasAuthoredMetadata("upAxis") and str(UsdGeom.GetStageUpAxis(s)) != up:
            raise OpError(f"{_rel(real)} has other units or another up axis; layers must match (reference it instead)")

    tmp = os.path.join(here, f".bgmcp-{hashlib.sha256(os.urandom(16)).hexdigest()[:12]}.usda")
    converted, st = [], None
    try:
        st = Usd.Stage.CreateNew(tmp)
        root = st.GetRootLayer()
        UsdGeom.SetStageUpAxis(st, up)
        UsdGeom.SetStageMetersPerUnit(st, mpu)
        st.SetTimeCodesPerSecond(fps)
        st.SetFramesPerSecond(fps)
        if span:
            st.SetStartTimeCode(span[0])
            st.SetEndTimeCode(span[1])
        root.subLayerPaths = [link for _r, link in under]

        def source(rel, key):
            real, link = asset(rel, key)
            s = Usd.Stage.Open(real)
            if not s.GetDefaultPrim():
                raise OpError(f"{key}: {rel} has no default prim, so it cannot be referenced")
            return s, link

        taken = set()
        for r in refs:
            at = _prim_path(r.get("prim"))
            if at in taken:
                raise OpError(f"two references want {at}")
            taken.add(at)
            s, link = source(r.get("path"), "references")
            parent = os.path.dirname(at)
            while parent != "/":  # groups above it, unless a layer already defines them
                if not st.GetPrimAtPath(parent):
                    UsdGeom.Xform.Define(st, parent)
                parent = os.path.dirname(parent)
            # The asset sits one level down, so its own transform and ours do not overwrite each other.
            x = UsdGeom.Xform.Define(st, at)
            x.AddTranslateOp().Set(tuple(_vec(r, "location", [0, 0, 0], -1e7, 1e7)))
            if "rotation_deg" in r:
                x.AddRotateXYZOp().Set(tuple(_vec(r, "rotation_deg", None, -36000, 36000)))
            if "scale" in r:
                x.AddScaleOp().Set(tuple(_vec(r, "scale", None, 1e-6, 1e6)))
            theirs, their_up = UsdGeom.GetStageMetersPerUnit(s), str(UsdGeom.GetStageUpAxis(s))
            fix = []
            if their_up != up:
                x.AddRotateXOp(opSuffix="upAxis").Set(90.0 if their_up == "Y" else -90.0)
                fix.append(f"{their_up} up to {up} up")
            if abs(theirs - mpu) > mpu * 1e-6:
                k = theirs / mpu
                x.AddScaleOp(opSuffix="units").Set((k, k, k))
                fix.append(f"units x{k:g}")
            if fix:
                converted.append(f"{at}: {', '.join(fix)}")
            prim = st.DefinePrim(at + "/asset")
            (prim.GetPayloads().AddPayload if r.get("payload") else prim.GetReferences().AddReference)(link)
            picks = r.get("variants") or {}
            if not isinstance(picks, dict) or len(picks) > 16:
                raise OpError("variants must be up to 16 set: choice pairs")
            for vset, choice in picks.items():
                v = prim.GetVariantSets()
                if vset not in v.GetNames() or choice not in v.GetVariantSet(vset).GetVariantNames():
                    raise OpError(f"{r['path']} has no variant {vset}={choice}")
                v.GetVariantSet(vset).SetVariantSelection(choice)
            if r.get("instance"):
                prim.SetInstanceable(True)
        for v in vsets:
            at = _prim_path(v.get("prim"))
            prim = st.GetPrimAtPath(at) or st.DefinePrim(at, "Xform")
            vset = prim.GetVariantSets().AddVariantSet(_usd_word(v.get("set"), "set"))
            names = [_usd_word(o.get("name"), "option") for o in v.get("options") or []]
            if len(set(names)) != len(names) or not names:
                raise OpError("options need different names")
            for word, o in zip(names, v["options"]):
                s, link = source(o.get("path"), "variants")
                if abs(UsdGeom.GetStageMetersPerUnit(s) - mpu) > mpu * 1e-6 or str(UsdGeom.GetStageUpAxis(s)) != up:
                    raise OpError(f"{o['path']} has other units or another up axis than this file; set up and units to match it")
                vset.AddVariant(word)
                vset.SetVariantSelection(word)
                with vset.GetVariantEditContext():
                    prim.GetReferences().AddReference(link)
            if v.get("default", names[0]) not in names:
                raise OpError(f"default must be one of: {', '.join(names)}")
            vset.SetVariantSelection(v.get("default", names[0]))
        tops = [r["prim"] for r in refs] + [v["prim"] for v in vsets]
        if tops:
            root.defaultPrim = tops[0].split("/")[1]
        else:
            root.defaultPrim = next((s.GetDefaultPrim().GetName() for s in first if s.GetDefaultPrim()), "")
            if not root.defaultPrim:
                root.ClearDefaultPrim()
        root.Save()
        broken = [e for e in st.GetCompositionErrors()] if hasattr(st, "GetCompositionErrors") else []
        if broken:
            raise OpError(f"the parts do not fit together: {str(broken[0])[:300]}")
        problems = _problems(st)
        count = sum(1 for _p in Usd.PrimRange.Stage(st, Usd.TraverseInstanceProxies()))
        st = None
        if out.endswith(".usd"):  # the extension that may hold text or binary: keep it readable
            Sdf.Layer.FindOrOpen(tmp).Export(out, args={"format": "usda"})
        else:
            outputs.move(tmp, out)
    finally:
        st = None
        if os.path.exists(tmp):
            os.remove(tmp)
    return {"output": _rel(out), "up_axis": up, "meters_per_unit": round(mpu, 6), "fps": _tidy(fps), "range": [_tidy(x) for x in span] if span else None,
            "sublayers": [_rel(r) for r, _l in under], "references": len(refs), "prim_count": count, "converted": converted[:60], "problems": problems}


def _usd_word(v, key):
    if not isinstance(v, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]{0,62}", v):
        raise OpError(f"{key} {v!r} must be a plain word (letters, digits, _ and -)")
    return v


# ------------------------------------------------------------- Alembic

def op_alembic_export(args):
    out = _path(args, "output", (".abc",))
    objs, hidden = _picked(args, ABC_KINDS, skeletons=False)
    sc = _scene()
    fr = _frame_range(args, [sc.frame_start, sc.frame_end])
    samples = _int(args, "samples_per_frame", 1, 1, 32)
    scale = _num(args, "scale", 1.0, 1e-4, 1e4)
    frame = sc.frame_current
    # A curve with thickness, or a surface, is only complete as a mesh.
    solid = any(o.type == "SURFACE" or o.type == "CURVE" and (o.data.bevel_depth or o.data.extrude or o.data.bevel_object) for o in objs)
    with _Stage(out) as stage:
        try:
            Playback(sc).to(fr[1])
            with _Selection(objs):
                bpy.ops.wm.alembic_export(
                    filepath=stage.path, check_existing=False, as_background_job=False, init_scene_frame_range=False,
                    start=fr[0], end=fr[1], xsamples=samples, gsamples=samples, selected=True, global_scale=scale, curves_as_mesh=solid,
                    uvs=bool(args.get("uvs", True)), normals=bool(args.get("normals", True)), vcolors=bool(args.get("colors", True)),
                    face_sets=bool(args.get("face_sets", False)), triangulate=bool(args.get("triangulate", False)),
                    flatten=bool(args.get("flatten", False)), apply_subdiv=bool(args.get("subdivide", True)), evaluation_mode="RENDER")
        except RuntimeError as e:
            raise OpError(f"Alembic export failed: {str(e)[:300]}")
        finally:
            sc.frame_set(frame)
        if not os.path.isfile(stage.path):
            raise OpError("Blender wrote no Alembic file")
        stage.publish(True)
    r = {"output": _rel(out), "bytes": os.path.getsize(out), "frames": fr, "samples_per_frame": samples, "up_axis": "Y",
         "fps": round(_fps(sc), 4), "objects": sorted(o.name for o in objs)[:60], "object_count": len(objs)}
    return _left_out(r, args, ABC_KINDS, hidden)


def _alembic_in(path, cname, scale, always=False):
    """Import and tell the file's frame range (None when nothing moves), without changing the scene's."""
    sc = _scene()
    old = sc.frame_start, sc.frame_end, sc.frame_current
    with open(path, "rb") as f:
        if f.read(5) not in (b"Ogawa", b"\x89HDF\r"):
            raise OpError(f"{_rel(path)} is not an Alembic file")
    unset = 1048000
    try:
        sc.frame_end = sc.frame_start = unset  # the importer only sets these when the file has motion
        coll, new, added = _import_into(cname, lambda: bpy.ops.wm.alembic_import(
            filepath=path, relative_path=False, as_background_job=False, scale=scale, set_frame_range=True, always_add_cache_reader=always))
        span = [sc.frame_start, sc.frame_end] if sc.frame_start != unset else None
    finally:
        sc.frame_start, sc.frame_end = old[:2]
        sc.frame_set(old[2])
    return coll, new, added, span


def op_alembic_import(args):
    path = _path(args, "path", (".abc",), must_exist=True)
    coll, new, added, span = _alembic_in(path, _collection_name(args, path), _num(args, "scale", 1.0, 1e-4, 1e4))
    sc = _scene()
    if args.get("set_timeline") and span:
        sc.frame_start, sc.frame_end = span
        sc.frame_set(span[0])
    moving = bool(added.new("cache_files"))
    return {"collection": coll.name, "imported": sorted(o.name for o in new)[:100], "count": len(new), "types": _by_type(new), "file_range": span,
            "warnings": [f"moving objects keep reading {_rel(path)}; leave it in place"] if moving else []}


# ------------------------------------------------------------- volumes

SMOKE = {"smoke": ((0.35, 0.35, 0.36), 1.0), "steam": ((0.95, 0.95, 0.97), 0.6), "cloud": ((1, 1, 1), 1.0), "fire": ((0.05, 0.045, 0.04), 1.0)}


def _volume_look(name, look, grids, thickness):
    """A lit volume that reads the file's own density, and its heat when it has any."""
    m = bpy.data.materials.new(name)
    nt = m.node_tree
    for n in [n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"]:
        nt.nodes.remove(n)
    out = next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL")
    v = nt.nodes.new("ShaderNodeVolumePrincipled")
    v.location = (out.location.x - 320, out.location.y)
    color, dense = SMOKE[look]
    v.inputs["Color"].default_value = (*color, 1)
    v.inputs["Density"].default_value = dense * thickness
    v.inputs["Anisotropy"].default_value = 0.35 if look in ("cloud", "steam") else 0.0
    density = "density" if "density" in grids else next((g for g in grids if g not in HEAT), grids[0])
    v.inputs["Density Attribute"].default_value = density
    heat = next((g for g in HEAT if g in grids), None)
    if look == "fire" and heat:
        a = nt.nodes.new("ShaderNodeAttribute")
        a.attribute_name = heat
        a.location = (v.location.x - 700, v.location.y - 300)
        ramp = nt.nodes.new("ShaderNodeValToRGB")
        ramp.location = (v.location.x - 420, v.location.y - 300)
        stops = ramp.color_ramp.elements
        for i, (at, c) in enumerate(((0.1, (0, 0, 0, 1)), (1.0, (1, 0.8, 0.42, 1)), (0.35, (0.8, 0.06, 0.004, 1)), (0.65, (1, 0.32, 0.03, 1)))):
            e = stops[i] if i < 2 else stops.new(at)
            e.position, e.color = at, c
        nt.links.new(a.outputs["Fac"], ramp.inputs[0])
        nt.links.new(ramp.outputs[0], v.inputs["Emission Color"])
        much = nt.nodes.new("ShaderNodeMath")
        much.operation = "MULTIPLY"
        much.inputs[1].default_value = 12.0
        much.location = (v.location.x - 420, v.location.y - 560)
        nt.links.new(a.outputs["Fac"], much.inputs[0])
        nt.links.new(much.outputs[0], v.inputs["Emission Strength"])
    nt.links.new(v.outputs[0], out.inputs["Volume"])
    return m, density, heat


HEAT = ("flame", "flames", "fire", "temperature", "heat")


def op_vdb_import(args):
    path = _path(args, "path", (".vdb",), must_exist=True)
    name = _name(args) if "name" in args else os.path.splitext(os.path.basename(path))[0][:60]
    if name in bpy.data.objects:
        raise OpError(f"an object named {name!r} already exists")
    look = _choice(args, "look", "smoke", tuple(SMOKE))
    scale, thickness = _num(args, "scale", 1.0, 1e-4, 1e4), _num(args, "thickness", 1.0, 0.001, 1000)
    at = _vec(args, "location", [0, 0, 0])
    up = _choice(args, "up", "z", ("z", "y"))
    # A numbered file is one frame of a sequence when its neighbours are there too.
    folder, base = os.path.split(path)
    hit = re.match(r"^(.*?)(\d+)(\.vdb)$", base, re.IGNORECASE)
    numbers = []
    if hit:
        for f in os.listdir(folder):
            m = re.match(r"^" + re.escape(hit[1]) + r"(\d+)\.vdb$", f, re.IGNORECASE)
            if m:
                numbers.append(int(m[1]))
        numbers.sort()
    moving = args.get("sequence", len(numbers) > 1)
    if moving and len(numbers) < 2:
        raise OpError("sequence needs numbered files next to each other, such as smoke_0001.vdb, smoke_0002.vdb")
    vol = bpy.data.volumes.new(name)
    sc = _scene()
    try:
        first = int(hit[2]) if hit else 0
        vol.filepath = path
        if not vol.grids.load():
            raise OpError(f"could not read {_rel(path)}: {vol.grids.error_message[:200] or 'not a VDB file'}")
        grids = [g.name for g in vol.grids]
        if not grids:
            raise OpError(f"{_rel(path)} holds no grids")
        kinds = {g.name: g.data_type.lower() for g in vol.grids}
        if moving:
            vol.filepath = os.path.join(folder, next(f for f in sorted(os.listdir(folder)) if re.match(r"^" + re.escape(hit[1]) + rf"0*{numbers[0]}\.vdb$", f, re.IGNORECASE)))
            vol.is_sequence = True
            vol.frame_duration = numbers[-1] - numbers[0] + 1
            vol.frame_start = _int(args, "start", sc.frame_start, -100_000, 1_000_000)
            vol.frame_offset = numbers[0] - 1
            vol.sequence_mode = {"hold": "EXTEND", "repeat": "REPEAT", "back_and_forth": "PING_PONG", "hide": "CLIP"}[_choice(args, "after", "hold", ("hold", "repeat", "back_and_forth", "hide"))]
        mat, density, heat = _volume_look(f"{name} Volume"[:63], look, grids, thickness / scale)
    except OpError:
        bpy.data.volumes.remove(vol)
        raise
    vol.materials.append(mat)
    o = bpy.data.objects.new(name, vol)
    sc.collection.objects.link(o)
    o.location, o.scale = at, (scale,) * 3
    if up == "y":
        o.rotation_euler = (math.pi / 2, 0, 0)
    bpy.context.view_layer.update()
    notes = [f"the scene keeps reading {_rel(path)}{' and its sequence' if moving else ''}; leave it in place"]
    if look == "fire" and not heat:
        notes.append("the file has no flame or temperature grid, so nothing glows")
    gaps = [n for n in range(numbers[0], numbers[-1] + 1) if n not in set(numbers)] if moving else []
    if gaps:
        notes.append(f"{len(gaps)} frames are missing from the sequence, the first is {gaps[0]}")
    return {"object": name, "grids": kinds, "density_grid": density, "heat_grid": heat if look == "fire" else None, "size_m": [round(v, 3) for v in o.dimensions],
            "sequence": [vol.frame_start, vol.frame_start + vol.frame_duration - 1] if moving else None, "file_frame": first if hit else None, "notes": notes}


# ------------------------------------------------------------- measuring

def _hfov(cam, sc):
    """Horizontal field of view in degrees for the scene's picture shape."""
    x = [abs(v.x / v.z) for v in cam.data.view_frame(scene=sc)] if cam.data.type == "PERSP" else [0]
    return math.degrees(2 * math.atan(max(x)))


def _pose(o, dg):
    """World vertices (or the eye point of a camera) and faces of an evaluated object, in millimeters."""
    e = o.evaluated_get(dg)
    if o.type == "CAMERA":
        return np.array([e.matrix_world.translation]) * 1000, None
    m = e.to_mesh()
    try:
        co = np.empty(len(m.vertices) * 3, dtype=np.float64)
        m.vertices.foreach_get("co", co)
        w = np.array(e.matrix_world)
        return (co.reshape(-1, 3) @ w[:3, :3].T + w[:3, 3]) * 1000, [tuple(p.vertices) for p in m.polygons]
    finally:
        e.to_mesh_clear()


def _distance(a, b):
    """Largest gap between two poses: vertex to vertex when the counts match, else surface to surface."""
    if len(a[0]) == len(b[0]):
        return (float(np.linalg.norm(a[0] - b[0], axis=1).max()) if len(a[0]) else 0.0), "vertices"
    if not a[1] or not b[1]:
        return math.inf, "different counts"
    worst = 0.0
    for one, two in ((a, b), (b, a)):
        tree = BVHTree.FromPolygons([mathutils.Vector(v) for v in two[0]], two[1])
        for v in one[0][::max(1, len(one[0]) // 5000)]:
            worst = max(worst, tree.find_nearest(mathutils.Vector(v))[3])
    return worst, "surface"


def _usd_poses(path, frames):
    """{name: ({frame: pose}, fov {frame: degrees}, live subdivision)} from a USD file, read with OpenUSD."""
    Gf, _Sdf, Usd, UsdGeom, UsdSkel, _UsdUtils = _pxr()
    st, _files, _missing = _open_usd(path)
    facts = _usd_facts(st)
    st.GetSessionLayer().timeCodesPerSecond = st.GetTimeCodesPerSecond()  # or baked poses land on other frames
    st.SetEditTarget(st.GetSessionLayer())  # in memory only
    if any(p.IsA(UsdSkel.Root) for p in st.Traverse()):
        UsdSkel.BakeSkinning(st.Traverse(), Gf.Interval(min(frames), max(frames)))
    turn = np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]]) if facts["up_axis"] == "Y" else np.eye(3)
    k = UsdGeom.GetStageMetersPerUnit(st) * 1000
    out = {}
    for p in Usd.PrimRange.Stage(st, Usd.TraverseInstanceProxies()):
        is_cam = p.IsA(UsdGeom.Camera)
        if not is_cam and not p.IsA(UsdGeom.Mesh):
            continue
        name = _blender_name(p) or _blender_name(p.GetParent()) or p.GetName()
        poses, fov = {}, {}
        for f in frames:
            m = np.array(UsdGeom.XformCache(f).GetLocalToWorldTransform(p))
            if is_cam:
                pts, faces = np.zeros((1, 3)), None
                fov[f] = UsdGeom.Camera(p).GetCamera(f).GetFieldOfView(Gf.Camera.FOVHorizontal)
            else:
                mesh = UsdGeom.Mesh(p)
                pts = np.asarray(mesh.GetPointsAttr().Get(f) if mesh.GetPointsAttr().HasValue() else np.zeros((0, 3)), dtype=np.float64).reshape(-1, 3)
                idx = np.asarray(mesh.GetFaceVertexIndicesAttr().Get(f) or [], dtype=int)
                cuts = np.cumsum(np.asarray(mesh.GetFaceVertexCountsAttr().Get(f) or [], dtype=int))
                faces = [tuple(int(i) for i in x) for x in np.split(idx, cuts[:-1])] if len(cuts) else []
            poses[f] = ((np.c_[pts, np.ones(len(pts))] @ m)[:, :3] * k @ turn.T, faces)
        live = not is_cam and UsdGeom.Mesh(p).GetSubdivisionSchemeAttr().Get() != "none"
        out.setdefault(name, (poses, fov, live))
    return out, facts


def _frames_to_check(args, span):
    fr = args.get("frames")
    if fr is None:
        return sorted({span[0], (span[0] + span[1]) // 2, span[1]})
    if not isinstance(fr, list) or not 1 <= len(fr) <= 12:
        raise OpError("frames must list 1 to 12 frames")
    return sorted({_int({"frames": f}, "frames", None, 0, 1048574) for f in fr})


def op_exchange_check(args):
    path = _path(args, "path", USD_EXT + (".abc",), must_exist=True)
    tol = _num(args, "tolerance_mm", 0.5, 1e-4, 1e4)
    sc = _scene()
    names = args.get("objects")
    if names is not None:
        names = [_obj(_name({"objects": n}, "objects")).name for n in names]
    t0, frame = time.monotonic(), sc.frame_current
    mine = {o.name: o for o in sc.objects if o.type in MESH_LIKE + ("CAMERA",)}
    notes, sv, added = [], _Saved(), None
    try:
        if path.lower().endswith(".abc"):
            reader = "Blender"
            _coll, new, added, span = _alembic_in(path, f"bgmcp check {os.getpid()}", _num(args, "scale", 1.0, 1e-4, 1e4), always=True)
            frames = _frames_to_check(args, span or [frame, frame])
            file = {}
            for o in new:
                if o.type in MESH_LIKE + ("CAMERA",):
                    file[_alembic_name(o, mine)] = ({}, {}, False)
            dg = bpy.context.evaluated_depsgraph_get()
            for f in frames:
                sc.frame_set(f)
                dg.update()
                for o in new:
                    if o.type in MESH_LIKE + ("CAMERA",):
                        rec = file[_alembic_name(o, mine)]
                        rec[0][f] = _pose(o, dg)
                        if o.type == "CAMERA":
                            rec[1][f] = _hfov(o.evaluated_get(dg), sc)
        else:
            if "scale" in args:
                raise OpError("scale is only for Alembic; USD files state their units")
            reader = "OpenUSD"
            span = _usd_range(path) or [frame, frame]
            frames = _frames_to_check(args, span)
            file, facts = _usd_poses(path, frames)
            if len(frames) > 1 and abs(facts["fps"] - _fps(sc)) > 0.01:
                notes.append(f"the file runs at {facts['fps']} fps, the scene at {round(_fps(sc), 3)}")
        lookup = {n: next((file[k] for k in _spellings(n) if k in file), None) for n in mine}
        todo = names if names is not None else [n for n in mine if lookup.get(n)]
        if not todo:
            raise OpError("no object in the file matches a scene object by name")
        rows = {n: {"name": n, "ok": True, "worst_mm": 0.0} for n in todo}
        for n in todo:
            if n not in mine:
                raise OpError(f"{n} is not a mesh or camera")
            if lookup.get(n) and lookup[n][2]:  # the file has the cage: compare with ours
                for m in mine[n].modifiers:
                    if m.type == "SUBSURF":
                        sv.set(m, "show_viewport", False)
        dg = bpy.context.evaluated_depsgraph_get()
        for f in frames:
            sc.frame_set(f)
            dg.update()
            for n, row in rows.items():
                if not lookup.get(n):
                    row.update(ok=False, worst_mm=None, problem="no mesh or camera of that name in the file")
                    continue
                poses, fov, _live = lookup[n]
                d, how = _distance(_pose(mine[n], dg), poses[f])
                if d >= row["worst_mm"]:
                    row.update(worst_mm=d, frame=f)
                row["compared"] = how
                if fov and mine[n].data.type == "PERSP":
                    gap = abs(fov[f] - _hfov(mine[n].evaluated_get(dg), sc))
                    row["fov_error_deg"] = round(max(gap, row.get("fov_error_deg", 0)), 4)
                    if gap > 0.05:
                        row.update(ok=False, problem="field of view differs (check the render size used for the export)")
    finally:
        sv.restore()
        if added:
            added.undo()
        sc.frame_set(frame)
    for row in rows.values():
        if row["worst_mm"] is not None:
            row["ok"] = row["ok"] and row["worst_mm"] <= tol
            row["worst_mm"] = round(row["worst_mm"], 4) if math.isfinite(row["worst_mm"]) else None
    worst = max([r["worst_mm"] for r in rows.values() if r["worst_mm"] is not None], default=None)
    ranked = sorted(rows.values(), key=lambda r: (r["ok"], -(r["worst_mm"] if r["worst_mm"] is not None else math.inf)))
    left = [] if names is not None else sorted(n for n in mine if not lookup.get(n) and _shown(mine[n]))
    if reader == "OpenUSD" and any(mine[n].type == "CURVE" for n in left):
        notes.append("curves stay curves in USD, so they are not measured")
    known = {k for n in mine for k in _spellings(n)}
    return {"path": _rel(path), "verdict": "pass" if all(r["ok"] for r in rows.values()) else "fail", "worst_mm": worst, "tolerance_mm": tol,
            "frames": frames, "read_with": reader, "objects": ranked[:60], "compared": len(rows), "not_in_file": left[:60],
            "only_in_file": sorted(n for n in file if n not in known)[:60], "notes": notes, "seconds": round(time.monotonic() - t0, 2)}


def _usd_range(path):
    st, _f, _m = _open_usd(path)
    r = _usd_facts(st)["range"]
    return [int(math.floor(r[0])), int(math.ceil(r[1]))] if r else None


def _spellings(name):
    """A name as Blender has it, and as Alembic and USD files write it."""
    return [name, re.sub(r"[ .:]", "_", name), re.sub(r"[^A-Za-z0-9_]", "_", name), _usd_name(name)]


def _alembic_name(o, mine):
    """The object's name in the file: Blender renames the copy when the scene has that name already."""
    for x in list(o.modifiers) + list(o.constraints):
        p = getattr(x, "object_path", "")
        if p:
            parts = [q for q in p.split("/") if q]
            return parts[-2] if x.type == "MESH_SEQUENCE_CACHE" and len(parts) > 1 else parts[-1]
    base = re.sub(r"\.\d{3,}$", "", o.name)
    return base if any(base in _spellings(n) for n in mine) else o.name


# ------------------------------------------------------------- deliveries

SPACES = {"lin_ap1_scene": "ACEScg", "lin_ap0_scene": "ACES2065-1", "lin_rec709_scene": "Linear Rec.709", "lin_rec2020_scene": "Linear Rec.2020"}


def _facts(path):
    """What a receiver needs to know about one file."""
    ext = os.path.splitext(path)[1].lower()
    if ext in USD_EXT:
        return {"kind": "usd", "facts": _usd_facts(_open_usd(path)[0])}
    if ext == ".abc":
        return {"kind": "alembic", "facts": {"up_axis": "Y"}}
    if ext in (".exr", ".dpx", ".tif", ".tiff", ".png", ".jpg", ".jpeg", ".hdr"):
        oiio = _bundled("OpenImageIO")
        f = oiio.ImageInput.open(path)
        if not f:
            raise OpError(f"{_rel(path)} is not a readable image")
        s, n, chans = f.spec(), 0, 0
        while f.seek_subimage(n, 0):
            chans += f.spec().nchannels
            n += 1
        f.close()
        return {"kind": "image", "facts": {"size": [s.width, s.height], "channels": chans, "type": str(s.format),
                                           "color_space": s.get_string_attribute("colorInteropID") or s.get_string_attribute("oiio:ColorSpace") or None}}
    if ext == ".cube":
        m = re.search(r"LUT_[13]D_SIZE\s+(\d+)", open(path, encoding="utf-8", errors="replace").read(4096))
        return {"kind": "lut", "facts": {"size": int(m.group(1)) if m else None}}
    return {"kind": "scene" if ext == ".blend" else "file", "facts": {}}


def _listed(args):
    files = []
    for rel in args.get("files") or []:
        real = _ws_file(rel, "files", folder=True)
        if os.path.isdir(real):
            if real == _root() or os.path.commonpath([real, os.path.join(_root(), "deliveries")]) == os.path.join(_root(), "deliveries"):
                raise OpError(f"files: {rel} cannot be delivered as a whole")
            for folder, dirs, names in os.walk(real):
                dirs[:] = sorted(d for d in dirs if not d.startswith("."))
                files += [os.path.join(folder, n) for n in sorted(names) if not n.startswith(".")]
        else:
            files.append(real)
        if len(files) > 20000:
            raise OpError("a delivery holds at most 20000 files")
    for f in files:
        if not _inside(os.path.realpath(f)):
            raise OpError(f"files: {_rel(f)} is outside the workspace")
    if not files:
        raise OpError("files lists nothing to deliver")
    return list(dict.fromkeys(files))


def op_delivery_pack(args):
    name = _name(args)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,62}", name):
        raise OpError("name must be plain letters, digits, spaces, dots, _ and -")
    notes = args.get("notes", "")
    if not isinstance(notes, str) or len(notes) > 4000:
        raise OpError("notes must be text up to 4000 characters")
    files = _listed(args)
    extra = []
    for f in list(files):
        if f.lower().endswith(USD_EXT):
            used, missing = _scan_usd(f)
            if missing:
                raise OpError(f"{_rel(f)} links to a missing file: {missing[0]}")
            extra += [u for u in used if u not in files and u not in extra]
    files += extra
    sc = _scene()
    home = os.path.join(_root(), "deliveries", name)
    _guard_output_path(os.path.realpath(home), _root())
    os.makedirs(home, exist_ok=True)
    cs = getattr(bpy.data, "colorspace", None)
    vs = sc.view_settings
    record = {"schema": DELIVERY, "name": name, "notes": notes, "made_with": f"Blender {bpy.app.version_string}, blender-gpu-mcp",
              "scene": {"fps": _tidy(round(_fps(sc), 4)), "frames": [sc.frame_start, sc.frame_end], "size": [sc.render.resolution_x, sc.render.resolution_y],
                        "working_space": cs.working_space if cs else None, "display": sc.display_settings.display_device,
                        "view": vs.view_transform, "look": vs.look, "exposure": round(vs.exposure, 4), "gamma": round(vs.gamma, 4)}, "files": []}
    tmp = tempfile.mkdtemp(prefix=".staging-", dir=home)
    try:
        for i, f in enumerate(files):
            dst = os.path.join(tmp, os.path.relpath(f, _root()))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(f, dst)
            record["files"].append({"path": _rel(f), "bytes": os.path.getsize(dst), "sha256": _sha256(dst), **_facts(f)})
            if i % 50 == 0:
                _ops.progress(f"packed {i + 1} of {len(files)} files")
        with open(os.path.join(tmp, "delivery.json"), "w", encoding="utf-8") as fh:
            json.dump(record, fh, indent=2)
        with open(os.path.join(tmp, "README.txt"), "w", encoding="utf-8") as fh:
            fh.write(_readme(record))
        os.chmod(tmp, 0o755)
        n = 1 + max([int(m.group(1)) for m in (re.fullmatch(r"v(\d{3,})", d) for d in os.listdir(home)) if m], default=0)
        final = os.path.join(home, f"v{n:03d}")
        os.rename(tmp, final)
        outputs.note(final)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        if not os.listdir(home):
            os.rmdir(home)
        raise
    return {"folder": _rel(final), "version": n, "count": len(files), "bytes": sum(f["bytes"] for f in record["files"]),
            "added": [_rel(f) for f in extra][:60]}


def _readme(r):
    s = r["scene"]
    lines = [f"{r['name']}", "", r["notes"] or "", "",
             f"Frame rate: {s['fps']} fps. Frames: {s['frames'][0]} to {s['frames'][1]}. Picture: {s['size'][0]} x {s['size'][1]}.",
             f"Viewed as: {s['display']} / {s['view']}" + (f" / {s['look']}" if s["look"] != "None" else "") + (f", exposure {s['exposure']:+g}" if s["exposure"] else "") + ".", "", "Files:"]
    seqs = {}
    for f in r["files"]:
        key = re.sub(r"\d+(?=\.[^.]+$)", lambda m: "#" * len(m.group()), f["path"]) if f["kind"] == "image" else f["path"]
        seqs.setdefault(key, []).append(f)
    for key, fs in seqs.items():
        x, about = fs[0]["facts"], ""
        if fs[0]["kind"] == "usd":
            about = f"USD, {x['up_axis']} up, 1 unit = {x['meters_per_unit']:g} m, {x['fps']} fps" + (f", frames {x['range'][0]} to {x['range'][1]}" if x["range"] else "")
        elif fs[0]["kind"] == "alembic":
            about = "Alembic, Y up"
        elif fs[0]["kind"] == "image":
            about = f"{x['size'][0]} x {x['size'][1]}, {x['channels']} channels, {x['type']}, color space {SPACES.get(x['color_space'], x['color_space'] or 'not stated')}" + (f", {len(fs)} frames" if len(fs) > 1 else "")
        elif fs[0]["kind"] == "lut":
            about = f"LUT, {x['size']} points per side; its input space is in the file's comments"
        lines.append(f"  {key}" + (f"  ({about})" if about else ""))
    return "\n".join(lines + ["", "delivery.json lists every file with its SHA-256 checksum.", ""])


def op_delivery_check(args):
    folder = os.path.realpath(args.get("folder") or "")
    if not _inside(folder) or not os.path.isdir(folder):
        raise OpError("folder is not in the workspace")
    try:
        with open(os.path.join(folder, "delivery.json"), encoding="utf-8") as fh:
            record = json.load(fh)
        if record["schema"] != DELIVERY:
            raise ValueError
        files = {f["path"]: (f["bytes"], f["sha256"]) for f in record["files"]}
    except FileNotFoundError:
        raise OpError("there is no delivery.json in that folder")
    except (ValueError, KeyError, TypeError):
        raise OpError("delivery.json is damaged or not one of ours")
    changed, missing = [], []
    for rel, (size, sha) in files.items():
        p = os.path.realpath(os.path.join(folder, str(rel)))
        if os.path.isabs(str(rel)) or not p.startswith(folder + os.sep):
            raise OpError(f"delivery.json lists {rel!r}, which is not allowed")
        if not os.path.isfile(p):
            missing.append(rel)
        elif os.path.getsize(p) != size or _sha256(p) != sha:
            changed.append(rel)
    have = {os.path.relpath(os.path.join(d, f), folder).replace(os.sep, "/") for d, _s, fs in os.walk(folder) for f in fs}
    extra = sorted(have - set(files) - {"delivery.json", "README.txt"})
    return {"folder": _rel(folder), "verdict": "fail" if changed or missing or extra else "pass", "count": len(files),
            "changed": sorted(changed)[:100], "missing": sorted(missing)[:100], "extra": extra[:100], "notes": str(record.get("notes", ""))[:1000]}


OPS = {
    "usd_export": op_usd_export,
    "usd_import": op_usd_import,
    "usd_info": op_usd_info,
    "usd_compose": op_usd_compose,
    "alembic_export": op_alembic_export,
    "alembic_import": op_alembic_import,
    "vdb_import": op_vdb_import,
    "exchange_check": op_exchange_check,
    "delivery_pack": op_delivery_pack,
    "delivery_check": op_delivery_check,
}
