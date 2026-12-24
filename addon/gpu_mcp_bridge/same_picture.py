"""Find the pictures of an earlier render that a change left alone.

Working out from an edit which frames it touches means knowing how keys,
handles, drivers, constraints, modifiers and nodes act on each other. This asks
Blender instead: it evaluates every frame the way a render does and takes a
fingerprint of what the renderer is handed (shapes, places, materials, lights,
camera, settings, compositor). Two renders of the same frame number with the
same fingerprint are the same picture.

The fingerprint holds more than a renderer needs, so some frames are rendered
again for nothing. Whatever it can't see into (physics, movies, motion blur
and others, see `_refuse`) switches reuse off for the whole call, with the
reason. frame_jobs.py also renders one reused frame again and compares.
"""

import hashlib
import json
import os

import bpy
import numpy as np

from . import outputs

REVISION = 2  # raise it when this file or the way pictures are rendered changes
MAX_INSTANCES = 50_000
MAX_KNOWN = 50_000  # pictures remembered per workspace

# Never part of a picture: bookkeeping, the interface, and how a value came to be (its result is read instead).
SKIP = {"rna_type", "session_uid", "users", "original", "preview", "asset_data", "animation_data", "is_evaluated", "is_updated", "is_updated_data",
        "tag", "use_fake_user", "use_extra_user", "id_data", "library", "library_weak_reference", "override_library", "is_editable", "is_runtime_data",
        "is_library_indirect", "is_missing", "is_embedded_data", "bl_icon", "bl_rna", "internal_links"}
SKIP_IN = {
    "Scene": {"objects", "collection", "tool_settings", "sequence_editor", "sequencer_colorspace_settings", "keying_sets", "keying_sets_all",
              "timeline_markers", "cursor", "rigidbody_world", "grease_pencil", "annotation", "transform_orientation_slots", "frame_current", "frame_current_final",
              "frame_float", "frame_start", "frame_end", "frame_step", "frame_preview_start", "frame_preview_end", "frame_subframe", "unit_settings",
              "safe_areas", "display", "background_set", "active_clip", "is_nla_tweakmode", "use_preview_range", "gravity", "use_gravity"},
    "RenderSettings": {"filepath", "engine", "use_compositing", "use_sequencer", "stamp_note_text", "is_movie_format", "file_extension", "bake",
                       "use_lock_interface", "use_overwrite", "use_placeholder", "use_persistent_data", "threads", "threads_mode"},
    "ViewLayer": {"objects", "active_layer_collection", "depsgraph", "freestyle_settings"},
    "LayerCollection": {"collection"},
    "Object": {"modifiers", "constraints", "children", "children_recursive", "parent", "pose", "particle_systems", "users_collection", "users_scene",
               "vertex_groups", "active_shape_key", "proxy", "data", "motion_path", "animation_visualization", "field", "collision", "soft_body",
               "rigid_body", "rigid_body_constraint", "active_shape_key_index", "active_material_index", "active_material", "select", "select_set", "hide_select",
               "image_user", "shader_effects", "mode"},
}
PLACES = {"select", "location_absolute", "width_hidden", "dimensions", "show_options", "show_preview", "show_texture", "warning_propagation"}  # of a node in its editor
ARRAYS = {"vertices", "edges", "loops", "polygons", "loop_triangles", "loop_triangle_polygons", "corner_normals", "vertex_normals", "polygon_normals",
          "attributes", "color_attributes", "uv_layers", "vertex_colors", "skin_vertices", "shape_keys", "points", "curves", "position_data",
          "curve_offset_data", "normals"}
FOLLOW = (bpy.types.Material, bpy.types.World, bpy.types.Light, bpy.types.Camera, bpy.types.NodeTree, bpy.types.Texture, bpy.types.Curve)
SHAPES = {"MESH", "CURVE", "SURFACE", "FONT", "META", "CURVES", "POINTCLOUD"}
PLAIN = {"LIGHT", "CAMERA", "EMPTY", "ARMATURE", "LATTICE", "SPEAKER"}
KINDS = {"FLOAT": ("value", 1, "f"), "INT": ("value", 1, "i"), "BOOLEAN": ("value", 1, "?"), "INT8": ("value", 1, "i"), "FLOAT_VECTOR": ("vector", 3, "f"),
         "FLOAT2": ("vector", 2, "f"), "FLOAT_COLOR": ("color", 4, "f"), "BYTE_COLOR": ("color", 4, "f"), "QUATERNION": ("value", 4, "f"),
         "INT16_2D": ("value", 2, "i"), "INT32_2D": ("value", 2, "i"), "FLOAT4X4": ("value", 16, "f")}


class Unsure(Exception):
    """Something the fingerprint can't see into. The text says what."""


_files = {}  # (path, size, time) -> sha256, so a texture is read once


def file_hash(path):
    s = os.stat(path)
    key = (path, s.st_size, s.st_mtime_ns)
    if key not in _files:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            while chunk := f.read(1 << 20):
                h.update(chunk)
        _files[key] = h.hexdigest()
    return _files[key]


class Walk:
    def __init__(self, frame):
        self.h, self.seen, self.packed = hashlib.sha256(repr(frame).encode()), {}, {}

    def put(self, *what):
        self.h.update(repr(what).encode())

    def array(self, items, prop, width, kind):
        a = np.empty(len(items) * width, {"f": np.float32, "i": np.int32, "?": np.bool_}[kind])
        items.foreach_get(prop, a)
        self.put(prop, a.shape)
        self.h.update(a.tobytes())

    # ------------------------------------------------------------- settings

    def struct(self, s):
        """Every property of a struct. Values it shares with one already read become a reference to it."""
        kind = s.bl_rna.identifier
        key = (s.as_pointer(), kind)
        if key in self.seen:
            self.put("again", self.seen[key])
            return
        self.seen[key] = len(self.seen)
        self.put("{", kind)
        skip = SKIP_IN.get(kind, ())
        node = isinstance(s, (bpy.types.Node, bpy.types.NodeSocket, bpy.types.NodeLink))
        for p in s.bl_rna.properties:
            name = p.identifier
            if name in SKIP or name in skip or (node and (name in PLACES or name == "location")):
                continue
            if name == "linear_colorspace_settings" and s.color_management != "OVERRIDE":
                continue  # not in use, and Blender complains when it is read
            try:
                v = getattr(s, name)
            except (AttributeError, RuntimeError, ValueError, TypeError) as e:
                self.put(name, type(e).__name__)
                continue
            self.put(name)
            if p.type == "POINTER":
                self.pointer(v, p)
            elif p.type == "COLLECTION":
                self.put(len(v))
                for x in v:
                    self.pointer(x, p)
            elif getattr(p, "is_array", False):
                self.put([x if isinstance(x, (int, float, bool)) else tuple(x) for x in v])
            else:
                if p.type == "STRING" and p.subtype in {"FILE_PATH", "DIR_PATH"} and v and kind != "Image":
                    raise Unsure(f"{kind} {getattr(s, 'name', '')} reads a file")
                self.put(sorted(v) if isinstance(v, set) else v)
        self.custom(s)
        self.put("}")

    def custom(self, s):
        """Properties an artist added. Shaders can read them."""
        try:
            items = sorted(s.items())
        except (TypeError, AttributeError):
            return
        for k, v in items:
            self.put(k, v.to_dict() if hasattr(v, "to_dict") else v.to_list() if hasattr(v, "to_list") else v)

    def pointer(self, v, _p):
        if v is None:
            self.put(None)
        elif isinstance(v, bpy.types.Image):
            self.image(v)
        elif isinstance(v, FOLLOW):
            self.struct(v)
        elif isinstance(v, bpy.types.Object):  # used for its place, such as a focus point or texture coordinates
            self.put(v.name_full, [tuple(r) for r in v.matrix_world])
        elif isinstance(v, bpy.types.Collection):  # light linking
            self.put(v.name_full, [o.name_full for o in v.all_objects], [(x.light_linking.link_state,) for x in v.collection_objects])
        elif isinstance(v, bpy.types.ID):
            raise Unsure(f"it uses {v.bl_rna.name.lower()} {v.name}")
        else:
            if v.bl_rna.identifier in {"ShaderNodeScript", "CompositorNodeRLayers"}:
                other = getattr(v, "scene", None)
                if other is None or other.name != bpy.context.scene.name:
                    raise Unsure("it has a script node" if v.bl_rna.identifier == "ShaderNodeScript" else "its compositor uses another scene")
                self.put(v.name, v.layer, v.mute, [o.enabled for o in v.outputs])
                self.seen[(v.as_pointer(), v.bl_rna.identifier)] = len(self.seen)
                return
            self.struct(v)

    def image(self, i):
        key = (i.as_pointer(), "Image")
        if key in self.seen:
            self.put("again", self.seen[key])
            return
        self.seen[key] = len(self.seen)
        if i.source not in {"FILE", "GENERATED"}:
            raise Unsure(f"picture {i.name} is {'a movie' if i.source == 'MOVIE' else 'a sequence or made of tiles'}")
        if i.is_dirty:
            raise Unsure(f"picture {i.name} has changes that are not saved")
        self.put(i.name_full, i.source, i.colorspace_settings.name, i.alpha_mode, i.use_view_as_render, tuple(i.size))
        if i.packed_file:
            self.put(hashlib.sha256(i.packed_file.data).hexdigest())
        elif i.source == "GENERATED":
            self.put(i.generated_type, tuple(i.generated_color), i.use_generated_float)
        else:
            path = bpy.path.abspath(i.filepath, library=i.library)
            self.put(file_hash(path) if os.path.isfile(path) else "no file")

    # ------------------------------------------------------------- shapes

    def attributes(self, data):
        for a in sorted(data.attributes, key=lambda a: a.name):
            self.put(a.name, a.domain, a.data_type, len(a.data))
            if a.data_type not in KINDS:
                raise Unsure(f"{data.name} has {a.data_type.lower()} data")
            self.array(a.data, *KINDS[a.data_type])

    def shape(self, o, depsgraph):
        made = o.type not in {"MESH", "CURVES", "POINTCLOUD"}
        data = o.to_mesh(preserve_all_data_layers=True, depsgraph=depsgraph) if made else o.data
        try:
            if data is None:
                self.put("no shape")
                return
            if not made:  # one made here is gone right after, and the next may get its place in memory
                key = (data.as_pointer(), "shape")
                if key in self.seen:
                    self.put("again", self.seen[key])
                    return
                self.seen[key] = len(self.seen)
            for p in data.bl_rna.properties:
                if p.identifier not in SKIP | ARRAYS | {"materials"} and p.type not in {"COLLECTION", "POINTER"}:
                    v = getattr(data, p.identifier)
                    self.put(p.identifier, list(v) if getattr(p, "is_array", False) else sorted(v) if isinstance(v, set) else v)
            self.custom(data)
            for m in data.materials:
                self.pointer(m, None)
            self.attributes(data)
            if isinstance(data, bpy.types.Mesh):
                self.array(data.vertices, "co", 3, "f")
                self.array(data.vertices, "undeformed_co", 3, "f")
                self.array(data.loops, "vertex_index", 1, "i")
                self.array(data.polygons, "loop_start", 1, "i")
                self.array(data.corner_normals, "vector", 3, "f")
                self.put([(u.name, u.active_render) for u in data.uv_layers], data.color_attributes.render_color_index)
            elif o.type == "CURVES":
                self.array(data.curve_offset_data, "value", 1, "i")
        finally:
            if made:
                o.to_mesh_clear()

    def objects(self, depsgraph):
        n = 0
        for inst in depsgraph.object_instances:
            n += 1
            if n > MAX_INSTANCES:
                raise Unsure(f"it has more than {MAX_INSTANCES:,} objects and copies")
            o = inst.object
            self.put(o.name_full, inst.is_instance, tuple(x for r in inst.matrix_world for x in r), tuple(inst.persistent_id), inst.random_id,
                     inst.show_self, inst.show_particles, tuple(inst.uv), tuple(inst.orco), inst.parent.name_full if inst.parent else None)
            key = (o.as_pointer(), "Object")
            if key in self.seen:
                self.put("again", self.seen[key])
                continue
            if o.type not in SHAPES | PLAIN:
                raise Unsure(f"{o.name} is a {o.type.lower().replace('_', ' ')}")
            if o.particle_systems:
                raise Unsure(f"{o.name} has particles")
            self.struct(o)
            for m in o.modifiers:
                if m.type in {"SUBSURF", "MULTIRES"}:  # Cycles can divide the surface itself
                    self.struct(m)
            if o.type in SHAPES:
                self.shape(o, depsgraph)
            else:
                self.pointer(o.data if o.type in {"LIGHT", "CAMERA"} else None, None)


class Reader(bpy.types.RenderEngine):
    """Stands in for the renderer, because only a renderer is shown the scene as it will be rendered."""
    bl_idname = "BGMCP_FINGERPRINT"
    bl_label = "Fingerprint"
    bl_use_preview = False
    walk = error = None

    def render(self, depsgraph):
        w = Reader.walk
        if w is None or Reader.error:
            return
        try:
            w.put("layer", depsgraph.view_layer_eval.name)
            w.struct(depsgraph.scene_eval)
            w.objects(depsgraph)
        except Exception as e:  # noqa: BLE001 - raised again outside the render
            Reader.error = e


def _refuse(sc):
    """Things that reach a picture by a way the fingerprint does not follow."""
    from .playback import Playback
    r = sc.render
    if r.engine != "CYCLES":
        return "this is only tested with Cycles so far"
    for on, what in ((r.use_motion_blur, "motion blur is on"), (r.use_stamp, "text is stamped on the pictures"), (r.use_freestyle, "Freestyle lines are on"),
                     (r.use_multiview, "it is a stereo render"), (sc.rigidbody_world, "the scene has rigid bodies"),
                     (r.use_sequencer and sc.sequence_editor and len(sc.sequence_editor.strips), "it renders the video sequencer")):
        if on:
            return what
    if Playback(sc).start is not None:
        return "the scene has physics"
    act = sc.animation_data and sc.animation_data.action
    if act and any(c.data_path in {"render.use_compositing", "render.use_sequencer", "render.use_motion_blur"}
                   for layer in act.layers for s in layer.strips for b in s.channelbags for c in b.fcurves):
        return "a render setting itself is animated"
    return None


def fingerprints(sc, frames, device, tell):
    """{frame: fingerprint}. Raises Unsure when some part of the scene can't be followed."""
    why = _refuse(sc)
    if why:
        raise Unsure(why)
    r = sc.render
    was = (r.engine, r.use_compositing, r.use_sequencer, sc.frame_current)
    head = json.dumps([REVISION, bpy.app.version_string, bpy.app.build_hash.decode(errors="replace"), device, *was[:3]], sort_keys=True)
    out = {}
    bpy.utils.register_class(Reader)
    try:
        r.engine, r.use_compositing, r.use_sequencer = Reader.bl_idname, False, False
        for i, f in enumerate(frames):
            tell(f"comparing frame {f} with earlier renders ({i + 1} of {len(frames)})")
            Reader.walk, Reader.error = Walk([head, f]), None
            sc.frame_set(f)
            bpy.ops.render.render()
            if Reader.error:
                raise Reader.error
            out[f] = Reader.walk.h.hexdigest()
    finally:
        Reader.walk = Reader.error = None
        r.engine, r.use_compositing, r.use_sequencer = was[:3]
        bpy.utils.unregister_class(Reader)
        sc.frame_set(was[3])
    return out


# ------------------------------------------------------------- what was rendered before

def _ledger():
    return os.path.join(outputs._workspace(), ".bgmcp", "pictures.json")


def known():
    try:
        with open(_ledger(), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def remember(new):
    d = known()
    for k in new:  # to the end: the oldest go first
        d.pop(k, None)
    d.update(new)
    for k in list(d)[:max(0, len(d) - MAX_KNOWN)]:
        del d[k]
    path = _ledger()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with outputs.staged(path) as part, open(part, "w", encoding="utf-8") as f:
        json.dump(d, f)


def still_there(files):
    """The remembered pictures of one frame, if every one is exactly as it was written."""
    root = outputs._workspace()
    out = []
    for rel, digest in files:
        path = os.path.join(root, rel)
        if os.path.islink(path) or not os.path.isfile(path) or os.path.realpath(path) != path or file_hash(path) != digest:
            return None
        out.append(path)
    return out


def pixels(path):
    import OpenImageIO as oiio
    b = oiio.ImageBuf(path)
    return np.nan_to_num(np.asarray(b.get_pixels(oiio.FLOAT)))


def alike(a, b):
    """At most one step of 8 bits apart: Cycles is not always the same to the last bit."""
    x, y = pixels(a), pixels(b)
    return x.shape == y.shape and bool(np.all(np.abs(x - y) <= np.maximum(1.01 / 255, 1e-3 * np.abs(x))))
