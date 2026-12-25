"""Kits: save models, pictures, a look, a drawing and a world plan for somebody else, check one that was sent, and use it.

`kit_files` decides what a kit is. Here it meets the scene. A used kit becomes ordinary objects and an ordinary editable
world of the artist's own; the kit's files are kept beside them as they came and are never written again."""

import json
import os
import shutil
import struct
import tempfile
import zipfile
from contextlib import contextmanager, nullcontext

import bpy
import numpy as np

from . import editable_math as M
from . import kit_files as K
from . import ops, ops_gp, ops_sketch, outputs
from . import ops_editable as E
from . import ops_style
from . import style_data as sd
from .ops import OpError, _int, _name, _obj, _scene
from .ops_handoff import _sha256

MARK = "bgmcp_kit"
STORES = ("objects", "collections", "meshes", "materials", "images", "node_groups", "grease_pencils", "grease_pencils_v3", "cameras", "lights", "actions", "armatures",
          "curves", "worlds", "textures", "shape_keys", "scenes", "texts")


# ---------------------------------------------------------------- places

def _root():
    return os.path.join(os.path.realpath(ops.WORKSPACE), "kits")


def _home(name, version):
    path = os.path.join(_root(), name, f"v{version:04d}")
    ops._guard_output_path(os.path.join(path, "kit.json"), os.path.realpath(ops.WORKSPACE))
    if os.path.realpath(path) != path:
        raise OpError("the kits folder may not be a link to another place")
    return path


def _installed():
    out = []
    for name in sorted(os.listdir(_root())) if os.path.isdir(_root()) else []:
        folder = os.path.join(_root(), name)
        for v in sorted(os.listdir(folder)) if K.plain_name(name) and os.path.isdir(folder) else []:
            if len(v) == 5 and v[0] == "v" and v[1:].isdigit() and os.path.isfile(os.path.join(folder, v, "kit.json")):
                out.append((name, int(v[1:]), os.path.join(folder, v)))
    return out


def _source(args):
    """A folder or a zip in the project, or the name of an installed kit, at its newest version."""
    want = args.get("kit")
    if not isinstance(want, str) or not want.strip():
        raise OpError("kit is a folder or .zip in the project, or the name of a kit that is installed")
    mine = [x for x in _installed() if x[0] == want and args.get("version") in (None, x[1])]
    if mine:
        return mine[-1][2]
    root = os.path.realpath(ops.WORKSPACE)
    path = os.path.realpath(want if os.path.isabs(want) else os.path.join(root, want))
    if os.path.commonpath([path, root]) != root or path == root:
        raise OpError("kit is outside the workspace")
    if os.path.isfile(path) and path.lower().endswith(".zip") or os.path.isfile(os.path.join(path, "kit.json")):
        return path
    raise OpError(f"there is no kit at {want!r}: it must be a folder with a kit.json, or that folder as one .zip")


@contextmanager
def _stage():
    """A hidden place on the same disk, so a finished kit moves in with one rename."""
    home = os.path.join(os.path.realpath(ops.WORKSPACE), ".bgmcp")
    os.makedirs(home, exist_ok=True)
    folder = tempfile.mkdtemp(dir=home, prefix="kit-")
    try:
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _read(path, stage, without=()):
    try:
        kit = K.read(path, stage, without)
    except K.KitError as e:
        raise OpError(f"this kit cannot be used: {e}") from None
    for p in kit.usable("image"):
        img = None
        try:
            img = bpy.data.images.load(kit.file(p))
            if not all(img.size):
                raise RuntimeError
            p["pixels"] = list(img.size)
        except RuntimeError:
            kit.stop(f"file:{p['id']}", f"{p['id']}: Blender cannot open this picture")
        finally:
            if img is not None:
                bpy.data.images.remove(img)
    for p in kit.usable("style"):
        try:
            sd.flatten(p["data"]["values"])
            if p["data"].get("schema") != sd.SCHEMA or isinstance(p["data"]["seed"], bool) or not 0 <= int(p["data"]["seed"]) <= 1_000_000:
                raise ValueError("wrong schema or seed")
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            kit.stop(f"file:{p['id']}", f"{p['id']}: the look cannot be used: {str(e)[:160]}")
    for p in kit.usable("sketch"):
        try:
            _board(p["data"])
        except (OpError, KeyError, TypeError, ValueError, AttributeError) as e:
            kit.stop(f"file:{p['id']}", f"{p['id']}: the drawing cannot be used: {str(e)[:160]}")
    return kit


# ---------------------------------------------------------------- what stands in for a part that cannot be used

def _filled(kit, names):
    """The world plan with the kit's own names replaced by the objects they became, and a line for each part left out."""
    world = next(iter(kit.usable("world")), None)
    instead = {}
    if world is None:
        return None, instead
    spec = json.loads(json.dumps(world["data"]))
    rows, gone = [], set()
    for row in spec.get("layers") or []:
        want = row.get("objects") if isinstance(row, dict) else None
        if not isinstance(want, list):
            rows.append(row)
            continue
        ids = [n[1:] for n in want]
        have = [i for i in ids if i in names]
        lost = [i for i in ids if i not in names]
        kind = next((kit.parts[i]["fallback"] for i in lost if kit.parts[i].get("fallback")), None)
        for i in lost:
            instead.setdefault(i, []).append(f"{row.get('id')} is made of the other models" if have else f"{row.get('id')} grows {kind}, the stand-in the maker chose" if kind else f"the layer {row.get('id')} is left out")
        if have:
            row["objects"] = [names[i] for i in have]
            if isinstance(row.get("weights"), list) and len(row["weights"]) == len(ids):
                row["weights"] = [w for w, i in zip(row["weights"], ids) if i in names]
        elif kind:
            row = {k: v for k, v in row.items() if k not in ("objects", "weights")}
            row["kind"] = kind
        else:
            gone.add(row.get("id"))
            continue
        rows.append(row)
    if "layers" in spec:
        spec["layers"] = [{k: v for k, v in r.items() if not (k == "under" and v in gone)} if isinstance(r, dict) else r for r in rows]
    for e in spec.get("ecology") or []:
        if isinstance(e, dict) and isinstance(e.get("layers"), list):
            e["layers"] = [i for i in e["layers"] if i not in gone]
    spec["ecology"] = [e for e in spec.get("ecology") or [] if not (isinstance(e, dict) and e.get("layers") == [])]
    return spec, instead


def _told(kit, names):
    _, instead = _filled(kit, names)
    return [{"id": p["id"], "say": f"{p['id']} {p['why']}", "instead": "; ".join(instead.get(p["id"], [])) or "nothing else needs it"}
            for p in kit.parts.values() if not p["usable"] and p.get("why")]


def _credits(kit):
    return [f"{p['id']}: {', '.join(x for x in (p['license'] or 'no license given', p['author'] and 'by ' + p['author'], p['source']) if x)}" for p in kit.parts.values() if p["usable"]]


def _facts(kit, path):
    m = kit.manifest
    hidden = ("said", "data", "why", "kind", "file")
    return {"name": m["name"], "version": m["version"], "id": kit.id, "title": K.text_of(m.get("title"), 120), "brief": K.text_of(m.get("brief"), 2000), "prompt": K.text_of(m.get("prompt"), 1000),
            "license": K.text_of(m.get("license"), 240), "parts": [{k: v for k, v in p.items() if k not in hidden and v not in ("", None)} for p in kit.parts.values()],
            "stops": kit.stops, "notes": kit.notes}


def op_kit_check(args):
    if args.get("kit") is None:
        rows = []
        for name, version, path in _installed():
            try:
                with open(os.path.join(path, "kit.json"), "rb") as f:
                    m = K.read_json(f.read(K.MAX_TEXT), "kit.json")
            except (K.KitError, OSError):
                m = {}
            rows.append({"name": name, "version": version, "title": K.text_of(m.get("title"), 120), "license": K.text_of(m.get("license"), 240)})
        return {"installed": rows}
    path = _source(args)
    with _stage() as stage:
        kit = _read(path, stage, args.get("without") or ())
        names = {p["id"]: p["id"] for p in kit.usable("model")}
        cost = {}
        if not any(s["id"].startswith("file:") for s in kit.stops):
            try:
                out = _rehearse(kit)
                if out:
                    cost = {k: out[k] for k in ("cost", "notes") if out.get(k)}
            except OpError as e:
                kit.stop("world", f"it cannot be built here: {e}")
        return {**_facts(kit, path), "ready": not kit.stops, "skipped": _told(kit, names), "credits": _credits(kit), **({"world_plan": cost} if cost else {}),
                "next": "kit_use" if not kit.stops else "kit_use with accept, naming what you accept" if all(s["you_may_accept"] for s in kit.stops) else "ask the maker for a whole copy"}


# ---------------------------------------------------------------- using one

@contextmanager
def _all_or_nothing():
    """Take away whatever was added when something fails half way."""
    scene = _scene()
    world = scene.world
    had = {s: {x.as_pointer() for x in getattr(bpy.data, s)} for s in STORES if hasattr(bpy.data, s)}
    picked, active = _picked()
    values = ops.scene_values(scene)
    try:
        yield
    except BaseException:
        scene.world = world
        ops.put_scene_values(scene, values)
        new = [x for s, old in had.items() if s != "shape_keys" for x in getattr(bpy.data, s) if x.as_pointer() not in old]
        bpy.data.batch_remove(new)
        raise
    finally:
        _pick(picked, active)


def _picked():
    objects = bpy.context.view_layer.objects
    return {o.name for o in objects if o is not None and o.select_get()}, objects.active.name if objects.active else None


def _pick(names, active):
    """Put the artist's selection back."""
    layer = bpy.context.view_layer
    layer.update()
    for o in layer.objects:
        if o is not None:
            o.select_set(o.name in names)
    layer.objects.active = layer.objects.get(active) if active else None


def _bring_in(path, home, whole):
    """The objects of one model, in the kit's own collection. `whole` makes one object of them."""
    old = {o.as_pointer() for o in bpy.data.objects}
    colls = {c.as_pointer() for c in bpy.data.collections}
    had = {s: {x.as_pointer() for x in getattr(bpy.data, s)} for s in STORES if hasattr(bpy.data, s)}
    try:
        ops.import_gltf(path)
    except RuntimeError as e:
        raise OpError(f"Blender cannot read the model: {str(e).strip()[:200]}") from None
    new = [o for o in bpy.data.objects if o.as_pointer() not in old]
    for o in new:
        for c in list(o.users_collection):
            c.objects.unlink(o)
        home.objects.link(o)
    # Marks that tools here put on their own work mean nothing on a stranger's, and would be believed.
    fresh = [x for s, ids in had.items() for x in getattr(bpy.data, s) if x.as_pointer() not in ids]
    bones = [b for x in fresh for b in (x.bones if isinstance(x, bpy.types.Armature) else x.pose.bones if isinstance(x, bpy.types.Object) and x.pose else ())]
    for x in (*fresh, *bones):
        for k in [k for k in x.keys() if k.startswith("bgmcp")]:
            del x[k]
    for c in [c for c in bpy.data.collections if c.as_pointer() not in colls and not c.objects and not c.children]:
        bpy.data.collections.remove(c)
    meshes = [o for o in new if o.type == "MESH"]
    if whole and meshes:
        bpy.context.view_layer.update()
        if len(meshes) > 1:
            with bpy.context.temp_override(active_object=meshes[0], object=meshes[0], selected_objects=meshes, selected_editable_objects=meshes):
                bpy.ops.object.join()
        o = meshes[0]
        place = o.matrix_world.copy()
        o.parent, o.matrix_world = None, place
        bpy.data.batch_remove([x for x in home.objects if x.as_pointer() not in old and x != o and not x.get(MARK)])
        new = [o]
    lamps = [o for o in new if o.type in ("LIGHT", "CAMERA")]
    new = [o for o in new if o not in lamps]
    bpy.data.batch_remove(lamps)
    return new


def _board(data):
    """Check a drawing: layer -> strokes for gp_draw."""
    out = {}
    if not isinstance(data.get("layers"), list) or not 1 <= len(data["layers"]) <= 64:
        raise OpError("it needs 1 to 64 layers")
    for layer in data["layers"]:
        name = _name(layer, "name")
        if name in out or not isinstance(layer["strokes"], list) or len(layer["strokes"]) > ops_gp.MAX_STROKES:
            raise OpError(f"the layer {name!r} is there twice or has too many strokes")
        out[name] = [{"shape": "line", "points": s["points"], "cyclic": s.get("closed") is True, "radius": 0.02} for s in layer["strokes"]]
        for s in out[name]:
            pts = s["points"]
            if not isinstance(pts, list) or not 2 <= len(pts) <= ops_gp.MAX_POINTS:
                raise OpError(f"a stroke of {name!r} needs 2 to {ops_gp.MAX_POINTS} points")
            for p in pts:
                if not isinstance(p, list) or len(p) != 2:
                    raise OpError("each point must be [x, y]")
                ops_gp._to_local(p, "top")
    return out


def _free(name):
    n, k = name, 1
    while n in bpy.data.objects:
        k += 1
        n = f"{name} {k}"
    return n


def _draw(kit, p, title):
    board = _board(p["data"])
    name = _free(f"{title} drawing"[:58])
    first = next(iter(board))
    ops_gp.op_gp_new({"name": name, "plane": "top", "layer": first, "color": [0.9, 0.35, 0.05, 1]})
    span = 1.0
    for layer, strokes in board.items():
        span = max([span, *(abs(v) for s in strokes for q in s["points"] for v in q)])
    for layer, strokes in board.items():
        ops_gp._layer(bpy.data.objects[name].data, layer)
        if strokes:
            ops_gp.op_gp_draw({"object": name, "layer": layer, "strokes": [{**s, "radius": min(5.0, 0.004 * span)} for s in strokes]})
    o = bpy.data.objects[name]
    o.hide_render = True
    return name


def _install(kit, stage, path):
    """Keep the kit's files as they came. Gives (folder, whether it was there already)."""
    home = _home(kit.manifest["name"], kit.manifest["version"])
    if os.path.isdir(home):
        try:
            with open(os.path.join(home, "kit.json"), "rb") as f:
                same = K.read_json(f.read(), "kit.json") == kit.manifest
        except (K.KitError, OSError):
            same = False
        if not same:
            raise OpError(f"{kit.manifest['name']} version {kit.manifest['version']} is already installed and is not the same kit. Ask the maker for another version number, or move the installed one away")
        return home, True
    keep = {"kit.json", *(p["file"] for p in kit.parts.values() if p["kind"] in K.ADAPTERS and os.path.isfile(kit.file(p)))}
    with _stage() as clean:
        for name in keep:
            to = os.path.join(clean, "kit", *name.split("/"))
            os.makedirs(os.path.dirname(to), exist_ok=True)
            shutil.copyfile(os.path.join(stage, *name.split("/")), to)
        os.makedirs(os.path.dirname(home), exist_ok=True)
        os.rename(os.path.join(clean, "kit"), home)
    return home, False


def _take_back(home):
    shutil.rmtree(home, ignore_errors=True)
    for d in (os.path.dirname(home), _root()):
        if os.path.isdir(d) and not os.listdir(d):
            os.rmdir(d)


def _models(kit, folder, models, used, title):
    """Bring the models in. Gives (part -> object, parts made of several objects, their collection)."""
    names, extra, box = {}, {}, None
    if models:
        box = bpy.data.collections.new(title)
        _scene().collection.children.link(box)
        box[MARK] = json.dumps({"name": kit.manifest["name"], "version": kit.manifest["version"], "id": kit.id, "credits": _credits(kit)})
    for p in models:
        try:
            got = _bring_in(os.path.join(folder, *p["file"].split("/")), box, p["id"] in used)
        except OpError as e:
            raise OpError(f"{p['id']}: {e}") from None
        if not got:
            raise OpError(f"{p['id']} holds nothing Blender can show")
        if len(got) == 1:
            got[0].name = p["id"]
        else:
            extra[p["id"]] = [o.name for o in got]
        for o in got:
            o[MARK] = p["id"]
        names[p["id"]] = got[0].name
    bpy.context.view_layer.update()
    return names, extra, box


def _wanted(kit, only=None):
    """The world plan of a kit, if it is wanted, and the parts it is made of."""
    plan = next(iter(kit.usable("world", only)), None)
    return plan, {n[1:] for row in plan["data"].get("layers") or [] if isinstance(row, dict) and isinstance(row.get("objects"), list) for n in row["objects"]} if plan else set()


class _Enough(Exception):
    pass


def _rehearse(kit, alone=False):
    """Do everything kit_use would do up to the plan of the world, and take it all away again. Gives that plan.
    `alone` does it in an empty scene, as somebody else would have it."""
    plan, used = _wanted(kit)
    out = {}
    try:
        with _all_or_nothing():
            scene = bpy.data.scenes.new("bgmcp kit") if alone else _scene()
            with bpy.context.temp_override(scene=scene, view_layer=scene.view_layers[0]) if alone else nullcontext():
                names, _, _ = _models(kit, kit.folder, kit.usable("model"), used, "bgmcp kit models")
                if plan:
                    world = "bgmcp kit rehearsal"
                    out = E.op_world_plan({"world": world, "change": _filled(kit, names)[0]})
                    if out["conflicts"]:
                        raise OpError("; ".join(f"{c['id']}: {c['say']}" for c in out["conflicts"][:4]))
            raise _Enough
    except _Enough:
        return out


def op_kit_use(args):
    path = _source(args)
    accept, only = set(args.get("accept") or ()), args.get("parts")
    with _stage() as stage:
        kit = _read(path, stage, args.get("without") or ())
        open_ = [s for s in kit.stops if not (s["you_may_accept"] and s["id"] in accept)]
        if open_:
            raise OpError("nothing was added: " + "; ".join(f"{s['id']}: {s['say']}" + (" (you may accept this)" if s["you_may_accept"] else "") for s in open_[:6]))
        for i in only or ():
            if i not in kit.parts:
                raise OpError(f"the kit has no part {i!r}; it has: {', '.join(kit.parts)}")
        title = (K.text_of(kit.manifest.get("title"), 40) or kit.manifest["name"])
        plan, used = _wanted(kit, only)
        world = (_name(args, "world", required=False) or title) if plan else None
        if world and bpy.data.collections.get(world):
            raise OpError(f"there already is a collection named {world!r}. Give world another name; a kit never writes over a world you have")
        models = [p for p in kit.usable("model") if only is None or p["id"] in only or p["id"] in used]
        home, there = _install(kit, stage, path)
        recipe = None
        try:
            with _all_or_nothing():
                names, extra, box = _models(kit, home, models, used, title if title != world else f"{title} models")
                spec, _ = _filled(kit, names)
                made = None
                if world:
                    bpy.context.view_layer.update()
                    made = E.op_world_apply({"world": world, "change": spec})
                    if box is not None and all(p["id"] in used for p in models):
                        box.hide_viewport = box.hide_render = True  # the world shows its own copies
                board = next(iter(kit.usable("sketch", only)), None)
                sketch = _draw(kit, board, title) if board else None
                style = next(iter(kit.usable("style", only)), None)
                if style:
                    recipe = _keep_recipe(kit, style)
        except BaseException:
            if not there:
                _take_back(home)
            raise
        if not there:
            outputs.note(home)
        folder = os.path.relpath(home, os.path.realpath(ops.WORKSPACE)).replace(os.sep, "/")
        out = {"kit": kit.manifest["name"], "version": kit.manifest["version"], "id": kit.id, "folder": folder, "already_installed": there, "objects": names,
               "images": {p["id"]: f"{folder}/{p['file']}" for p in kit.usable("image", only)}, "skipped": _told(kit, names or {p["id"]: "" for p in kit.usable("model")}),
               "accepted": sorted(accept & {s["id"] for s in kit.stops}), "credits": _credits(kit), "notes": kit.notes}
        if extra:
            out["made_of"] = extra
        if made:
            out["world"] = {k: made[k] for k in ("world", "revision", "create") if k in made}
        if sketch:
            out["sketch"] = sketch
        if recipe:
            out["style"] = recipe
        out["next"] = "; ".join(x for x in ("world_plan to change the world" if world else "", "gp_draw on the drawing, then world_sketch, to lay it out anew" if sketch else "",
                                            "style_apply for the look" if recipe else "") if x) or "the parts are ready to use"
        return out


def _keep_recipe(kit, p):
    """The look as a recipe of the project. One that is there already may have been changed by hand and stays."""
    name = f"{kit.manifest['name']}-v{kit.manifest['version']}"
    if not os.path.isfile(os.path.join(ops_style._folder(name), "recipe.json")):
        ops_style._save({"schema": sd.SCHEMA, "name": name, "revision": 1, "seed": int(p["data"]["seed"]), "values": sd.flatten(p["data"]["values"])})
    return name


# ---------------------------------------------------------------- saving one

def _ids(names):
    out = {}
    for n in names:
        base = "".join(c if c.isascii() and (c.isalnum() or c in "_-") else "_" for c in n)[:40] or "part"
        i, k = base, 1
        while i.lower() in {v.lower() for v in out.values()}:
            k += 1
            i = f"{base}-{k}"
        out[n] = i
    return out


def _plain(m):
    """Whether a file can carry the look of this material."""
    if not m or not m.use_nodes:
        return True
    for n in m.node_tree.nodes:
        if n.type == "BSDF_PRINCIPLED":
            return all(link.from_node.type in ("TEX_IMAGE", "NORMAL_MAP", "SEPARATE_COLOR", "VERTEX_COLOR") for s in n.inputs for link in s.links)
    return False


def _call_it(path, name):
    """Give the one node of a .glb the name of the object it was made from."""
    with open(path, "rb") as f:
        b = f.read()
    n = struct.unpack("<I", b[12:16])[0]
    doc = json.loads(b[20:20 + n])
    doc["nodes"][0]["name"] = name
    text = json.dumps(doc, separators=(",", ":")).encode()
    text += b" " * (-len(text) % 4)
    rest = b[20 + n:]
    with open(path, "wb") as f:
        f.write(struct.pack("<4sIII4s", b"glTF", 2, 20 + len(text) + len(rest), len(text), b"JSON") + text + rest)


def _pack_model(o, path, told):
    """One still copy of an object as it looks now, at the origin, in a file of its own."""
    deps = bpy.context.evaluated_depsgraph_get()
    ev = o.evaluated_get(deps)
    try:
        me = bpy.data.meshes.new_from_object(ev, preserve_all_data_layers=True, depsgraph=deps)
    except RuntimeError:
        raise OpError(f"{o.name} has no surface to pack") from None
    tmp = None
    try:
        if not me.polygons:
            raise OpError(f"{o.name} has no surface to pack")
        for k in list(me.keys()):
            del me[k]
        me.transform(o.matrix_world.to_3x3().to_4x4())
        if o.matrix_world.determinant() < 0:
            me.flip_normals()
        me.name = o.name
        tmp = bpy.data.objects.new("bgmcp kit part", me)
        _scene().collection.objects.link(tmp)
        bpy.context.view_layer.update()
        ops._select_only([tmp])
        bpy.ops.export_scene.gltf(filepath=path, export_format="GLB", use_selection=True, export_apply=False, export_yup=True, export_cameras=False, export_lights=False,
                                  export_animations=False, export_extras=False, **ops._gltf_images("AUTO"))
    finally:
        if tmp is not None:
            bpy.data.objects.remove(tmp)
        bpy.data.meshes.remove(me)
    _call_it(path, o.name)
    if any(m.type == "ARMATURE" for m in o.modifiers) or o.animation_data:
        told.append(f"{o.name} moves or has a rig; the kit holds it as it stands on this frame")
    odd = [s.material.name for s in o.material_slots if s.material and not _plain(s.material)]
    if odd:
        told.append(f"{', '.join(odd[:4])} on {o.name}: a look made by rules is not carried over whole. Bake it to pictures first with bake_textures if it must match")


def _packable(root, told):
    """A world's plan without what belongs to this scene alone, and the objects it copies."""
    spec = json.loads(json.dumps(E._book(root)["spec"]))
    if (spec.get("ground") or {}).get("map"):
        raise OpError(f"{root.name} lies on a real map, and a kit cannot hold a map's file. Save its models instead, with objects")
    if spec.pop("hold", None):
        told.append("which of your objects hold the ground")
    if spec.pop("scans", None):
        told.append("the scans")
    ids = {x["id"] for k in M.LISTS for x in spec.get(k) or []}
    for k in M.LISTS:
        rows = []
        kit = M.KITS.get(k)
        takes = {"id", *(E.NUM[k] if kit is None else (kit.rules or kit.default))}  # the rest is what the world worked out for itself
        for x in spec.get(k) or []:
            label = f"{k}[{x['id']}]"
            x = {a: b for a, b in x.items() if b is not None and a in takes}
            if x.pop("survey", None):
                told.append(f"the survey of {label}; its line is kept")
            if k == "layers" and x.get("surface"):
                told.append(f"{label}, which grows on {x['surface']}")
                ids.discard(x["id"])
                continue
            if x.get("avoid"):
                told += [f"{label} keeps clear of {a['object']}" for a in x["avoid"]]
                x["avoid"] = []
            if k == "rings" and x.pop("object", None):
                told.append(f"what {label} watches")
                if not x.get("drops"):
                    continue
            if isinstance(x.get("on"), list):
                mine = [v for v in x["on"] if not isinstance(v, str) or v in ids]
                if len(mine) < len(x["on"]):
                    told.append(f"your objects in {label}.on")
                if mine:
                    x["on"] = mine
                else:
                    del x["on"]
            lost = [e for e in ("from", "to") if isinstance(x.get(e), str) and x[e] not in ids]
            if lost or any(isinstance(v, str) and v not in ids for v in x.get("via") or ()):
                told.append(f"{label}, which runs to an object of yours")
                ids.discard(x["id"])
                continue
            rows.append(x)
        if rows:
            spec[k] = rows
        else:
            spec.pop(k, None)
    return {k: v for k, v in spec.items() if v is not None}


def op_kit_save(args):
    name, version = _name(args), _int(args, "version", None, 1, 9999)
    if not K.plain_name(name):
        raise OpError("name must be lowercase letters, digits, _ or -, up to 48, and start with a letter")
    given = {k: K.text_of(args.get(k), 240) for k in ("license", "author", "source")}
    if not given["license"]:
        raise OpError("a kit needs a license, for example CC0, CC BY 4.0 or in-house: whoever gets it must know what they may do")
    home = _home(name, version)
    zip_at = os.path.join(_root(), f"{name}-v{version:04d}.zip")
    if os.path.lexists(home) or os.path.lexists(zip_at):
        raise OpError(f"{name} version {version} is there already, and a version is never written over. Give a higher version")
    rights = args.get("rights") or {}
    told, spec, sources = [], None, []
    if args.get("world"):
        root = E._root(_name(args, "world"))
        if root is None:
            raise OpError(f"there is no editable world named {args['world']!r}")
        spec = _packable(root, told)
        for row in spec.get("layers", []):
            sources += [E._need(root, n) for n in row.get("objects") or []]
    named = [_obj(n) for n in args.get("objects") or ()]
    objects = list({o.name: o for o in [*sources, *named]}.values())
    pictures = [ops_style._inside(p, "images", K.ENDS["image"]) for p in args.get("images") or ()]
    preview = ops_style._inside(args["preview"], "preview", K.ENDS["image"]) if args.get("preview") else None
    if preview and preview not in pictures:
        pictures.append(preview)
    keys = [o.name for o in objects] + [ops_style._rel(p) for p in pictures]
    unknown = sorted(set(rights) - set(keys))
    if unknown:
        raise OpError(f"rights names what is not in this kit: {', '.join(unknown[:5])}. It holds: {', '.join(keys[:20]) or 'no models or pictures'}")
    if not (objects or pictures or spec or args.get("style") or args.get("sketch")):
        raise OpError("the kit would be empty: give world, objects, images, style or sketch")
    own = {k: {a: K.text_of(v.get(a), 240) for a in given if K.text_of(v.get(a), 240)} for k, v in rights.items() if isinstance(v, dict)}
    closed = [k for k in [None, *keys] if not K.may_share(own.get(k, {}).get("license") or given["license"])]
    if closed:
        raise OpError(f"the license of {', '.join(k or 'the kit' for k in closed[:5])} does not allow passing it on, so nothing was packed")
    model_ids, parts = _ids([o.name for o in objects]), []
    taken = {i.lower() for i in model_ids.values()}
    picked, active = _picked()
    with _stage() as stage:
        out = os.path.join(stage, "kit")
        os.makedirs(os.path.join(out, "parts"))

        def add(ident, adapter, file, key=None, **more):
            at = os.path.join(out, "parts", file)
            parts.append({"id": ident, "adapter": f"{adapter}/{K.ADAPTERS[adapter]}", "file": f"parts/{file}", "bytes": os.path.getsize(at), "sha256": _sha256(at), **more, **own.get(key, {})})

        def data(ident, adapter, v):
            while ident.lower() in taken:
                ident += "_"
            taken.add(ident.lower())
            with open(os.path.join(out, "parts", f"{ident}.json"), "w", encoding="utf-8") as f:
                json.dump(v, f, indent=1)
            add(ident, adapter, f"{ident}.json")

        try:
            for o in objects:
                i = model_ids[o.name]
                at = os.path.join(out, "parts", f"{i}.glb")
                _pack_model(o, at, told)
                try:
                    got, _ = K.model(at)
                except K.KitError as e:
                    raise OpError(f"{o.name} cannot be packed: {e}") from None
                add(i, "model", f"{i}.glb", o.name, size=got["size"])
        finally:
            _pick(picked, active)
        shown = None
        for p in pictures:
            stem, ext = os.path.splitext(os.path.basename(p))
            i = _ids([stem])[stem]
            while i.lower() in taken:
                i += "_"
            taken.add(i.lower())
            shutil.copyfile(p, os.path.join(out, "parts", i + ext.lower()))
            add(i, "image", i + ext.lower(), ops_style._rel(p))
            shown = i if p == preview else shown
        if spec:
            for row in spec.get("layers", []):
                if row.get("objects"):
                    row["objects"] = ["@" + model_ids[E._need(root, n).name] for n in row["objects"]]
            data("world", "world", spec)
        if args.get("sketch"):
            data("drawing", "sketch", _drawing_of(_name(args, "sketch")))
        if args.get("style"):
            r = ops_style._load(_name(args, "style"))
            data("look", "style", {"schema": sd.SCHEMA, "seed": r["seed"], "values": sd.nest(r["values"])})
        m = {"schema": K.SCHEMA, "name": name, "version": version, "title": K.text_of(args.get("title"), 120) or name, **{k: v for k, v in given.items() if v},
             **{k: K.text_of(args.get(k), n) for k, n in (("brief", 2000), ("prompt", 1000)) if K.text_of(args.get(k), n)}, **({"preview": shown} if shown else {}), "parts": parts}
        with open(os.path.join(out, "kit.json"), "w", encoding="utf-8") as f:
            json.dump(m, f, indent=1, ensure_ascii=False)
        # The kit has to pass the check its next owner will make.
        with _stage() as again:
            kit = _read(out, again)
            if not kit.stops:
                try:
                    _rehearse(kit, alone=True)
                except OpError as e:
                    kit.stop("world", f"without the things of your scene that a kit cannot hold ({'; '.join(told) or 'none'}) it could not be built: {e}")
        lost = _told(kit, {i: i for i in model_ids.values()})
        if kit.stops or lost:
            raise OpError("nothing was saved: " + "; ".join([s["say"] for s in kit.stops[:5]] + [s["say"] for s in lost[:5]]))
        packed = os.path.join(stage, "kit.zip")
        with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as z:
            for p in outputs._files(out):
                z.write(p, f"{name}/{os.path.relpath(p, out).replace(os.sep, '/')}")
        os.makedirs(os.path.dirname(home), exist_ok=True)
        os.rename(out, home)
        outputs.note(home)
        outputs.move(packed, zip_at)
    rel = lambda p: os.path.relpath(p, os.path.realpath(ops.WORKSPACE)).replace(os.sep, "/")
    return {"kit": name, "version": version, "id": kit.id, "folder": rel(home), "zip": rel(zip_at), "bytes": os.path.getsize(zip_at),
            "parts": [{k: p[k] for k in ("id", "adapter", "bytes", "size") if k in p} for p in parts], "left_out": told,
            "next": "send the .zip; the other person puts it in their project and calls kit_check and kit_use"}


def _drawing_of(name):
    o = ops_gp._gp(name)
    rows = []
    for layer, strokes in ops_sketch.lines(o, _scene().frame_current).items():
        out = []
        for p, closed in strokes:
            if np.ptp(p[:, 2]) > 0.5 * np.ptp(p[:, :2], axis=0).max():
                raise OpError(f"{name} is not drawn from above, and a kit holds only drawings of a layout")
            if len(p) > ops_gp.MAX_POINTS:
                p = p[np.linspace(0, len(p) - 1, ops_gp.MAX_POINTS).astype(int)]
            out.append({"points": [[round(float(x), 4), round(float(y), 4)] for x, y in p[:, :2]], "closed": closed})
        rows.append({"name": layer, "strokes": out})
    return {"layers": rows}


OPS = {"kit_check": op_kit_check, "kit_use": op_kit_use, "kit_save": op_kit_save}
