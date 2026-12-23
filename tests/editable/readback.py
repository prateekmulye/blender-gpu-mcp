"""Read a saved .blend with Blender alone and write what is in it as JSON.

    blender -b --factory-startup --python-exit-code 1 -P tests/editable/readback.py -- FILE.blend OUT.json

Shares no code with the server, the add-on or the test that calls it.
"""
import hashlib
import json
import sys

import bpy
import numpy as np

src, out = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.open_mainfile(filepath=src, use_scripts=False)
assert "gpu_mcp_bridge" not in sys.modules
bpy.context.view_layer.update()


def sha(*parts):
    h = hashlib.sha256()
    for p in parts:
        h.update(p.tobytes() if isinstance(p, np.ndarray) else repr(p).encode())
    return h.hexdigest()[:20]


def grab(data, key, n, kind=np.float32):
    a = np.empty(n, kind)
    data.foreach_get(key, a)
    return a


def across(c):
    """How wide a long thing is, seen from above: its extent at right angles to its longest direction."""
    flat = c[:, :2].astype(np.float64) - c[:, :2].mean(0)
    way = np.linalg.eigh(flat.T @ flat)[1][:, 0]
    return round(float(np.ptp(flat @ way)), 4)


def curves(o):
    act = o.animation_data and o.animation_data.action
    return act and [(f.data_path, f.array_index, [tuple(k.co) for k in f.keyframe_points]) for la in act.layers for s in la.strips for b in s.channelbags for f in b.fcurves]


def nodes(m):
    if m is None or m.node_tree is None:
        return None
    vals = [[n.bl_idname, [list(s.default_value) if hasattr(s.default_value, "__len__") and not isinstance(s.default_value, str) else str(s.default_value) for s in n.inputs if hasattr(s, "default_value")]] for n in m.node_tree.nodes]
    return sha(vals, sorted((k.from_node.name, k.from_socket.identifier, k.to_node.name, k.to_socket.identifier) for k in m.node_tree.links))


sc, objects, plants = bpy.context.scene, {}, {}
dg = bpy.context.evaluated_depsgraph_get()
drawn = {}
for i in dg.object_instances:
    if i.is_instance and i.parent:
        drawn[i.parent.original.name] = drawn.get(i.parent.original.name, 0) + 1
for o in sc.objects:
    # The place itself, not world space: world space is worked out again on load, and rounds.
    row = {"type": o.type, "place": sha(np.array(o.matrix_basis, np.float32), o.parent and o.parent.name), "at": [round(v, 4) for v in o.matrix_world.translation], "keys": sha(curves(o)) if curves(o) else None,
           "materials": {s.material.name: nodes(s.material) for s in o.material_slots if s.material}}
    if o.type == "MESH":
        n = len(o.data.vertices)
        co = grab(o.data.vertices, "co", n * 3)
        row.update(vertices=n, shape=sha(co), across=across(co.reshape(-1, 3)) if n > 2 else 0,
                   paint={a.name: sha(grab(a.data, "color", len(a.data) * 4)) for a in o.data.attributes if a.data_type in ("FLOAT_COLOR", "BYTE_COLOR")})
        if "id" in o.data.attributes:
            ids = grab(o.data.attributes["id"].data, "value", n, np.int32)
            c = co.reshape(-1, 3)
            plants[o.name] = {"drawn": drawn.get(o.name, 0), "ids_unique": len(set(ids.tolist())) == n, "at": {str(k): p for k, p in zip(ids.tolist(), c.round(4).tolist())} if n < 6000 else None}
    elif o.type == "LIGHT":
        row["light"] = sha(o.data.energy, tuple(o.data.color), o.data.type)
    elif o.type == "CAMERA":
        row["lens"] = o.data.lens
    objects[o.name] = row
tags = [o["bgmcp_part"] for o in bpy.data.objects if "bgmcp_part" in o]
sizes = {f.name: None for f in bpy.data.libraries}
json.dump({"objects": objects, "plants": plants, "camera": sc.camera and sc.camera.name, "ids_repeated": len(tags) - len(set(tags)), "sky": sc.world and sc.world.name, "libraries": sizes,
           "stored": {o.name: len(o.data.vertices) for o in bpy.data.objects if o.type == "MESH" and o.name not in objects},
           "counts": {k: len(getattr(bpy.data, k)) for k in ("objects", "meshes", "materials", "node_groups", "worlds")}}, open(out, "w"))
print("READ OK", len(objects))
