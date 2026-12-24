"""Publish shared Blender collections and shots without replacing a version."""

import json
from pathlib import Path
import os
import re
import tempfile

import bpy

from . import ops, outputs
from .ops import OpError, _int, _name, _scene
from .ops_handoff import _sha256


def _studio():
    return Path(ops.WORKSPACE).resolve() / "studio"


def _version_dir(kind, args):
    name = _name(args)
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,47}", name) or re.fullmatch(
            r"con|prn|aux|nul|(?:com|lpt)[0-9]", name):
        raise OpError("name must be a portable lowercase identifier (up to 48 characters)")
    version = _int(args, "version", None, 1, 9999)
    root = _studio()
    target = root / (kind + "s") / name / f"v{version:04d}"
    _canonical(target)
    return target, {"schema": "bgmcp.studio/1", "kind": kind, "name": name, "version": version}


def _canonical(path):
    if path.resolve() != path or path.is_symlink():
        raise OpError("studio paths cannot use symbolic links or aliases")
    return path


def _entry(path):
    return {"path": path.relative_to(_studio().parent).as_posix(),
            "bytes": path.stat().st_size, "sha256": _sha256(path)}


def _publish(target, record, write_blend):
    if target.exists():
        raise OpError(f"{record['kind']} publish already exists")
    target.parent.mkdir(parents=True, exist_ok=True)
    kind = record["kind"]
    # The sibling stage sits at the final directory depth for Blender link remapping.
    with tempfile.TemporaryDirectory(prefix=".staging-", dir=target.parent) as tmp:
        stage = Path(tmp)
        blend = stage / f"{kind}.blend"
        write_blend(blend)
        record["blend"] = {**_entry(blend), "path": (target / blend.name).relative_to(_studio().parent).as_posix()}
        (stage / "publish.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        try:
            # Another publisher can only install a nonempty directory. Both POSIX
            # and Windows refuse to rename over that directory, even in a race.
            stage.rename(target)
        except OSError as exc:
            if target.exists():
                raise OpError(f"{kind} publish already exists") from exc
            raise
    outputs.note(str(target))
    return record


def _asset(name, version):
    target, required = _version_dir("asset", dict(name=name, version=version))
    blend = _canonical(target / "asset.blend")
    manifest = _canonical(target / "publish.json")
    if not manifest.is_file() or not blend.is_file():
        raise OpError("asset version is not published")
    try:
        record = json.loads(manifest.read_text(encoding="utf-8"))
        collection = _name(record, "collection")
        if any(record[key] != value for key, value in required.items()) or record["blend"] != _entry(blend):
            raise ValueError("manifest or .blend checksum mismatch")
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        raise OpError(f"invalid asset publish: {exc}") from exc
    rights = {"rights": record["rights"]} if isinstance(record.get("rights"), dict) else {}
    return blend, {**required, "blend": record["blend"], "collection": collection, **rights}


def _external_paths():
    # Blender's factory startup keeps an installed Essentials brush reference in UI state.
    essentials = Path(bpy.utils.system_resource("DATAFILES")) / "assets" / "brushes"
    paths = {Path(path).resolve() for path in bpy.utils.blend_paths(absolute=True, packed=False) if path}
    return {p for p in paths if not (p.parent == essentials.resolve() and p.name.startswith("essentials_brushes-"))}


def op_asset_publish(args):
    target, record = _version_dir("asset", args)
    if bpy.data.libraries or _external_paths():
        raise OpError("asset publishes require a self-contained authoring file; pack media and remove links")
    if args.get("rights"):
        record["rights"] = {k: str(args["rights"][k])[:240] for k in ("license", "author", "source") if args["rights"].get(k)}
        if not record["rights"].get("license"):
            raise OpError("rights needs a license, for example CC0, CC BY 4.0, or in-house")
    collection_name = _name(args, "collection", required=False)
    wrapper = collection_name is None
    if wrapper:
        collection = bpy.data.collections.new(record["name"])
    else:
        collection = bpy.data.collections.get(collection_name)
        if collection is None:
            raise OpError(f"no local collection named {collection_name!r}")
    try:
        if wrapper:
            for child in _scene().collection.children:
                collection.children.link(child)
            for obj in _scene().collection.objects:
                collection.objects.link(obj)
        if not collection.all_objects:
            raise OpError("asset collection is empty")
        record["collection"] = collection.name
        return _publish(target, record, lambda path: bpy.data.libraries.write(
            str(path), {collection}, fake_user=True, compress=True))
    finally:
        if wrapper:
            bpy.data.collections.remove(collection)


def op_asset_link(args):
    blend, record = _asset(_name(args), _int(args, "version", None, 1, 9999))
    collection_name = record["collection"]
    with bpy.data.libraries.load(str(blend), link=True) as (source, data):
        if collection_name not in source.collections:
            raise OpError("asset collection is missing from the library")
        data.collections = [collection_name]
    collection, = data.collections
    if collection is None:
        raise OpError("Blender could not link the asset collection")
    children = _scene().collection.children
    if collection not in tuple(children) and not any(
            child.override_library and child.override_library.reference == collection for child in children):
        children.link(collection)
    return record


def op_asset_override(args):
    blend, record = _asset(_name(args), _int(args, "version", None, 1, 9999))
    scene = _scene()
    children = scene.collection.children

    def matches(collection):
        return (collection.library is not None and collection.name == record["collection"]
                and Path(os.path.abspath(bpy.path.abspath(collection.library.filepath))) == blend)

    linked = [child for child in children if matches(child)]
    overrides = [child for child in children if child.override_library is not None
                 and matches(child.override_library.reference)]
    if len(linked) > 1 or len(overrides) > 1:
        raise OpError("asset has multiple matching collection roots in this scene")
    if overrides:
        root, = overrides
    elif linked:
        source, = linked
        if not any(obj.type == "ARMATURE" for obj in source.all_objects):
            raise OpError("linked asset collection has no armatures")
        root = source.override_hierarchy_create(scene, bpy.context.view_layer, reference=source,
                                                do_fully_editable=True)
        if root is None:
            raise OpError("Blender could not create an editable asset override")
    else:
        raise OpError("link the asset in the active scene before creating an override")

    armatures = sorted(obj.name for obj in root.all_objects
                       if obj.type == "ARMATURE" and obj.library is None
                       and obj.override_library is not None and not obj.override_library.is_system_override)
    if not armatures:
        raise OpError("asset override has no editable armatures")

    # ponytail: one direct scene root per pin. Add instance selection if shots need multiple copies.
    # Blender keeps the linked root in the scene when it creates the override.
    for source in linked:
        if source in tuple(children):
            children.unlink(source)
    return {"asset": record, "collection": root.name, "armatures": armatures}


def _setup(scene):
    """What must agree between the shots of a sequence."""
    unit, view, cam = scene.unit_settings, scene.view_settings, scene.camera
    return {"fps": round(scene.render.fps / scene.render.fps_base, 4), "units": {"system": unit.system, "meters": round(unit.scale_length, 6)},
            "size": [scene.render.resolution_x, scene.render.resolution_y], "engine": scene.render.engine,
            "color": {"display": scene.display_settings.display_device, "view": view.view_transform, "look": view.look, "exposure": round(view.exposure, 4)},
            "camera": None if cam is None else {"name": cam.name, "lens_mm": round(cam.data.lens, 4), "sensor_mm": round(cam.data.sensor_width, 4)}}


def op_shot_publish(args):
    target, record = _version_dir("shot", args)
    pins = {}
    library_paths = []
    for library in bpy.data.libraries:
        path = Path(os.path.abspath(bpy.path.abspath(library.filepath)))
        try:
            asset_name, version, filename = path.relative_to(_studio() / "assets").parts
            if filename != "asset.blend" or not re.fullmatch(r"v[0-9]{4}", version):
                raise ValueError
        except ValueError as exc:
            raise OpError("shot libraries must be pinned studio asset publishes") from exc
        blend, pin = _asset(asset_name, int(version[1:]))
        pins[blend] = pin
        library_paths.append((library, library.filepath, blend))
    if _external_paths() - pins.keys():
        raise OpError("shot has unpacked external dependencies; pack media before publishing")
    scene = _scene()
    trees = [getattr(s, "node_tree", None) or getattr(s, "compositing_node_group", None)
             for s in bpy.data.scenes]
    trees.extend(tree for tree in bpy.data.node_groups if tree.bl_idname == "CompositorNodeTree")
    if any(node.type == "OUTPUT_FILE" for tree in trees if tree for node in tree.nodes):
        raise OpError("shot publishes cannot use unmanaged compositor file outputs")
    record["assets"] = [pins[blend] for blend in sorted(pins)]
    record["frames"] = [scene.frame_start, scene.frame_end]
    record["setup"] = _setup(scene)

    def write_blend(path):
        # Blender's remap preserves absolute links in saved author files.
        try:
            for library, _, blend in library_paths:
                library.filepath = bpy.path.relpath(str(blend), start=str(path.parent))
            bpy.ops.wm.save_as_mainfile(filepath=str(path), copy=True, compress=True,
                                       check_existing=False, relative_remap=False)
        finally:
            for library, original, _ in library_paths:
                library.filepath = original

    return _publish(target, record, write_blend)


OPS = {
    "asset_publish": op_asset_publish,
    "asset_link": op_asset_link,
    "asset_override": op_asset_override,
    "shot_publish": op_shot_publish,
}
