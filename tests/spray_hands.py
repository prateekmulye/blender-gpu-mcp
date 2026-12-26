"""Every setting an artist could change on a vapour of water_spray, found in Blender itself and changed one by one: after each,
the tool must see that the vapour is no longer as it was made. A setting that nobody thought of shows here by its name.
Run by tests/dragon.py:  blender -b --factory-startup -P tests/spray_hands.py -- ADDON_DIR"""
import json
import sys

import bpy

sys.path.insert(0, sys.argv[sys.argv.index("--") + 1])
from gpu_mcp_bridge import ops_spray as V  # noqa: E402

D = bpy.data
bpy.ops.wm.read_factory_settings(use_empty=True)
# not handwork that is lost with a vapour, each with its reason. Written here again on purpose: a longer list in the tool alone fails
FREE = {
    "set by the vapour's own motion on every frame": ["Object.location", "Object.scale", "Object.hide_render", "Object.hide_viewport"],
    "what is selected or open": [
        "Object.active_material_index", "Object.active_shape_key_index", "MeshVertex.select", "MeshEdge.select", "MeshPolygon.select", "Node.select",
        "Material.paint_active_slot", "Material.paint_clone_slot", "ActionSlot.select", "ActionSlot.show_expanded", "FCurve.select", "ActionGroup.select", "ActionGroup.show_expanded", "ActionGroup.show_expanded_graph",
        "Keyframe.select_control_point", "Keyframe.select_left_handle", "Keyframe.select_right_handle"],
    "Blender's own note": ["ID.tag"],
}
# another way to set what is listed already, and some of it (a turn, the place of a node) is handwork: either answer is right
EITHER = {"Object.dimensions", "Object.matrix_world", "Object.matrix_local", "Object.matrix_basis", "Node.location_absolute"}
free = {x for v in FREE.values() for x in v}
# settings that can't be changed on their own here: more of them would mean that this check looks at less than it seems to
KNOWN = {"ActionSlot.target_id_type", "AnimData.action_slot", "AnimData.use_tweak_mode", "FCurve.group", "ID.asset_data", "Material.use_nodes", "Mesh.texspace_location",
         "Mesh.texspace_size", "Mesh.use_paint_bone_selection", "Mesh.uv_layer_clone", "Mesh.uv_layer_clone_index", "Mesh.uv_layer_stencil", "Mesh.uv_layer_stencil_index",
         "Node.bl_height_max", "Node.parent", "NodeSocket.bl_idname", "NodeSocket.link_limit", "NodeSocket.type", "NodeTree.annotation", "NodeTreeInterface.active",
         "Object.active_material_index", "Object.instance_collection", "ShaderNodeOutputMaterial.is_active_output"}
seen, done, missed, stuck = {}, set(), [], []


def made():
    for o in list(D.objects):
        D.objects.remove(o)
    for c in (D.meshes, D.materials, D.actions):
        for x in list(c):
            c.remove(x)
    V.op_water_spray({"name": "P", "splashes": [{"t": 1, "at": [0, 0, 0], "hard": 4, "width": 1, "drops": 5, "haze": 1, "haze_seconds": .3}]})
    return D.objects["P Haze 1"]


def ours(o):
    return V._all_ours(o, D.objects["P"])


def parts(o):
    """name -> a way to find each thing a vapour is made of, one of each kind."""
    act = o.animation_data.action
    strip = act.layers[0].strips[0]
    bag = strip.channelbags[0]
    m = o.data.materials[0]
    out = {"object": o, "mesh": o.data, "vertex": o.data.vertices[3], "edge": o.data.edges[3], "face": o.data.polygons[3], "corner": o.data.loops[3],
           "slot": o.material_slots[0], "motion": o.animation_data, "action": act, "action slot": act.slots[0], "layer": act.layers[0], "strip": strip,
           "channels": bag, "curve": bag.fcurves[0], "key": bag.fcurves[0].keyframe_points[2], "material": m, "nodes": m.node_tree}
    for a in o.data.attributes:
        if not a.name.startswith(".select"):
            out["attribute " + a.name] = a
    for n in m.node_tree.nodes:
        out["node " + n.name] = n
        for i, q in enumerate(n.inputs):
            out[f"node {n.name} input {i}"] = q
        for i, q in enumerate(n.outputs):
            out[f"node {n.name} output {i}"] = q
    for k, x in list(out.items()):                       # what is set in groups of its own: cycles, display, texture space...
        for q in x.bl_rna.properties:
            v = getattr(x, q.identifier, None) if q.type == "POINTER" and q.identifier not in ("rna_type", "original", "id_data") else None
            if v is not None and not isinstance(v, (bpy.types.ID, bpy.types.Node, bpy.types.NodeSocket, bpy.types.ImagePreview, bpy.types.ActionSlot)):
                out[k + " / " + q.identifier] = v
    return out


def names(rna, k):
    """Where in the family of kinds a setting is defined: Node.select, not ShaderNodeMath.select."""
    owner, r = rna.identifier, rna
    while r:
        if k in r.properties:
            owner = r.identifier
        r = r.base
    return f"{owner}.{k}"


def others(x, q):
    """Values to try that are not the present one."""
    v = getattr(x, q.identifier)
    if q.type == "BOOLEAN":
        return [[not v[0], *v[1:]] if getattr(q, "is_array", False) else not v]
    if q.type in ("INT", "FLOAT"):
        def move(y):
            return [z for z in (y + 1, y - 1, y + .25, y - .25) if q.hard_min <= z <= q.hard_max and (q.type == "FLOAT" or z == int(z))]
        if getattr(q, "is_array", False):
            try:
                import numpy as np
                flat = np.array(v)
                got = []
                for z in move(float(flat.flat[0]) if q.type == "FLOAT" else int(flat.flat[0])):
                    w = flat.copy()
                    w.flat[0] = z
                    got.append(w.tolist())
                return got
            except (TypeError, ValueError):
                return []
        return move(v)
    if q.type == "ENUM":
        items = [i.identifier for i in q.enum_items_static] or [i.identifier for i in q.enum_items]
        return [set(items[:1]) ^ v] if q.is_enum_flag else [i for i in items if i != v]
    if q.type == "STRING":
        return [(v if isinstance(v, str) else "") + "x"]
    if q.type == "POINTER":
        kind = q.fixed_type.identifier
        return [y for y in {"Object": [D.objects["Other"]], "Collection": [D.collections["Other"]], "Material": [D.materials["Other"]], "Action": [D.actions["Other"]],
                            "Mesh": [D.meshes["Other"]], "ID": [D.meshes["Other"], D.objects["Other"]]}.get(kind, []) if y != v]
    return []


def extras():
    for c, x in ((D.collections, ()), (D.materials, ()), (D.actions, ()), (D.meshes, ())):
        if "Other" not in c:
            c.new("Other")
    if "Other" not in D.objects:
        bpy.context.scene.collection.objects.link(D.objects.new("Other", None))


def fresh():
    o = made()
    extras()
    assert ours(o), "a new vapour does not count as untouched"
    return o


o = fresh()
for what in list(parts(o)):
    settings = [q.identifier for q in parts(o)[what].bl_rna.properties if q.identifier != "rna_type" and (q.type == "POINTER" or not q.is_readonly)]
    for k in settings:
        x = parts(o).get(what)
        q = x.bl_rna.properties[k]
        full, before = names(x.bl_rna, k), getattr(x, k, None)
        if q.type == "POINTER" and q.is_readonly or (type(x).__name__, k) in done:      # one Math node stands for all of them
            continue
        before = before.copy() if hasattr(before, "copy") and not isinstance(before, bpy.types.ID) else list(before) if getattr(q, "is_array", False) else before
        for v in others(x, q):
            try:
                setattr(x, k, v)
            except (AttributeError, TypeError, ValueError, RuntimeError):
                continue
            now = getattr(x, k)
            if (list(now) if getattr(q, "is_array", False) else now) == before:
                continue
            seen[full] = seen.get(full, 0) + 1
            done.add((type(x).__name__, k))
            try:
                still = ours(D.objects.get("P Haze 1") or o)
            except ReferenceError:
                still = False
            if still != (full in free) and full not in EITHER:
                missed.append(f"{what}: {full} = {v!r} " + ("goes unnoticed" if still else "keeps the vapour, though it is free"))
            try:                                         # back, or a new one if that is not enough
                setattr(x, k, before)
                good = ours(o)
            except (AttributeError, TypeError, ValueError, RuntimeError, ReferenceError):
                good = False
            if not good:
                o = fresh()
            break
        else:
            stuck.append(full)
print("HANDS" + json.dumps({"tried": len(seen), "times": sum(seen.values()), "missed": missed, "stuck": sorted(set(stuck) - set(seen) - KNOWN), "never": sorted(free - set(seen))}))
