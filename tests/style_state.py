"""Does taking a style off bring the scene back exactly? Runs inside Blender.

    blender -b --factory-startup --python-exit-code 1 -P tests/style_state.py

Dumps every readable property of every data-block, puts each look on a deliberately
awkward scene (hidden lights, own compositor, shared and empty material slots, linked
duplicates, animation with its own modifiers), takes it off, and compares the dumps.
Also: applying twice equals once, and one style straight over another equals a fresh one.
"""
# proof: in-blender
import json
import os
import sys
import tempfile
import warnings

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import style_scenes as scenes  # noqa: E402
import bpy  # noqa: E402
from gpu_mcp_bridge import ops, ops_style as st, style_data as sd  # noqa: E402

ops.WORKSPACE = tempfile.mkdtemp()
warnings.simplefilter("ignore", DeprecationWarning)
# Counters and pointers that move by themselves, not things a user can set.
SKIP = {"rna_type", "users", "is_evaluated", "original", "session_uid", "is_updated", "is_updated_data", "bl_rna", "depsgraph", "view_center", "id_data",
        "is_missing", "storage_type", "preview", "tag", "is_embedded_data", "library_weak_reference", "name_full"}
KINDS = ("scenes", "objects", "materials", "worlds", "lights", "cameras", "meshes", "node_groups", "actions", "images", "textures", "collections", "armatures", "curves", "linestyles")


def plain(v, depth):
    if isinstance(v, (int, float, str, bool, type(None))):
        return v
    if isinstance(v, bpy.types.ID):
        return f"<{v.bl_rna.identifier} {v.name}>" if depth else walk(v, depth + 1)
    if isinstance(v, bpy.types.bpy_struct):
        return walk(v, depth + 1) if depth < 7 else "..."
    if isinstance(v, (set, frozenset)):
        return sorted(v)
    try:
        items = list(v)
    except TypeError:
        return str(type(v))
    if len(items) > 400:   # vertices and loops: styles never touch them, a count is enough
        return len(items)
    return [plain(x, depth + 1) for x in items]


def walk(x, depth=0):
    out = {}
    for p in x.bl_rna.properties:
        k = p.identifier
        if k in SKIP or (p.type == "POINTER" and p.is_readonly and k in ("active", "node_preview")):
            continue
        try:
            v = getattr(x, k)
        except (AttributeError, RuntimeError, ReferenceError):
            continue
        if isinstance(x, bpy.types.NodeLink) and isinstance(v, bpy.types.bpy_struct):
            v = v.name
        elif isinstance(x, bpy.types.NodeSocket) and k in ("node", "links"):
            continue
        out[k] = plain(v, depth)
    if hasattr(x, "keys") and isinstance(x, bpy.types.ID):
        out["own"] = {k: str(x[k]) for k in x.keys()}
    return out


def dump():
    bpy.context.view_layer.update()
    d = {}
    for kind in KINDS:
        for x in getattr(bpy.data, kind, ()):
            d[f"{kind}/{x.name}"] = json.loads(json.dumps(walk(x), default=str))
    for sc in bpy.data.scenes:
        tree = getattr(sc, "compositing_node_group", None)
        d["compositor"] = tree.name if tree else None
    return d


def diff(a, b, at=""):
    if isinstance(a, dict) and isinstance(b, dict):
        return [x for k in sorted(set(a) | set(b)) for x in diff(a.get(k, "<absent>"), b.get(k, "<absent>"), f"{at}/{k}")]
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return [x for i, (p, q) in enumerate(zip(a, b)) for x in diff(p, q, f"{at}[{i}]")]
    return [] if a == b else [f"{at}: {str(a)[:60]} -> {str(b)[:60]}"]


scenes.build("toys")
sc = bpy.context.scene
hero = bpy.data.objects["Hero"]
hero.data.materials.append(None)                                  # an empty slot
twin = hero.copy()                                                # shares mesh and material
twin.location.x += 4
sc.collection.objects.link(twin)
twin.material_slots[0].link = "OBJECT"
twin.material_slots[0].material = bpy.data.materials.new("Own")
bare = bpy.data.objects.new("Bare", bpy.data.meshes.new("Bare"))   # no material at all
bare.data.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
sc.collection.objects.link(bare)
hidden = bpy.data.objects.new("Hidden", bpy.data.lights.new("Hidden", "POINT"))
hidden.hide_render = True
sc.collection.objects.link(hidden)
for f, z in ((1, 1.0), (12, 2.0), (24, 1.0)):
    hero.location.z = z
    hero.keyframe_insert("location", index=2, frame=f)
sc.camera.data.lens = 41
sc.camera.data.dof.use_dof = True
sc.camera.keyframe_insert("location", frame=1)
sc.render.film_transparent = True
sc.view_settings.exposure = 0.25
group = bpy.data.node_groups.new("Mine", "CompositorNodeTree")
group.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
rl, out = group.nodes.new("CompositorNodeRLayers"), group.nodes.new("NodeGroupOutput")
group.links.new(rl.outputs[0], out.inputs[0])
sc.compositing_node_group = group

before = dump()
print(f"{len(before)} data-blocks, {len(json.dumps(before)) // 1000} thousand characters of settings")
assert dump() == before, diff(before, dump())[:5]
extra = {"camera.fstop": 2.8, "motion.hold": 2, "motion.boil": True, "motion.blur": 0.5, "motion.fps": 12}
for look in sd.LOOKS:
    v = sd.build(look=look, changes=extra)
    st._apply(sc, v, 3)
    once = dump()
    assert diff(before, once), look
    st._apply(sc, v, 3)
    assert not diff(once, dump()), (look, "twice", diff(once, dump())[:8])
    st._clear(sc)
    left = diff(before, dump())
    assert not left, (look, len(left), left[:12])
    print(look, "came off without a trace")
names = list(sd.LOOKS)
for a, b in zip(names, names[1:] + names[:1]):
    st._apply(sc, sd.build(look=b), 3)
    fresh = dump()
    st._apply(sc, sd.build(look=a, changes=extra), 3)
    st._apply(sc, sd.build(look=b), 3)
    assert not diff(fresh, dump()), (a, "then", b, diff(fresh, dump())[:8])
st._clear(sc)
assert not diff(before, dump())
print("STYLE STATE PASS")
