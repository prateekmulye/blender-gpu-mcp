"""Read a saved shot with Blender alone and write what is linked, overridden, keyed and seen in it as JSON.

    blender -b --factory-startup --python-exit-code 1 -P tests/editable/film_read.py -- SHOT.blend OUT.json

Shares no code with the server, the add-on or the test that calls it.
"""
import hashlib
import json
import os
import sys

import bpy
import numpy as np

src, out = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.open_mainfile(filepath=src, use_scripts=False)
assert "gpu_mcp_bridge" not in sys.modules
D, sc = bpy.data, bpy.context.scene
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


def curves(x):
    act = x.animation_data and x.animation_data.action
    return act and [(f.data_path, f.array_index, [tuple(k.co) for k in f.keyframe_points]) for la in act.layers for s in la.strips for b in s.channelbags for f in b.fcurves]


def tris(objects):
    dg = bpy.context.evaluated_depsgraph_get()
    n = 0
    for o in objects:
        ev = o.evaluated_get(dg)
        me = ev.to_mesh()
        me.calc_loop_triangles()
        n += len(me.loop_triangles)
        ev.to_mesh_clear()
    return n


row = {"libraries": {b.name: {"path": b.filepath, "found": os.path.isfile(bpy.path.abspath(b.filepath)), "missing": sum(x.is_missing for x in b.users_id)} for b in D.libraries}}
row["linked"] = {o.name: os.path.basename(o.library.filepath) for o in D.objects if o.library}
row["overrides"] = {o.name: {"of": o.override_library.reference.name, "from": os.path.basename(o.override_library.reference.library.filepath), "changed": sorted(p.rna_path for p in o.override_library.properties), "keys": sha(curves(o)) if curves(o) else None} for o in D.objects if o.override_library}
row["instances"] = {o.name: {"shows": o.instance_collection.name, "from": os.path.basename(o.instance_collection.library.filepath) if o.instance_collection.library else None, "place": sha(np.array(o.matrix_basis, np.float32)), "at": list(o.matrix_world.translation)} for o in sc.objects if o.instance_collection}
row["camera"] = {"name": sc.camera.name, "keys": sha(curves(sc.camera), curves(sc.camera.data))}
row["frames"] = [sc.frame_start, sc.frame_end, sc.frame_current]
row["world"] = {o.name: sha(grab(o.data.vertices, "co", len(o.data.vertices) * 3), *[grab(a.data, "color", len(a.data) * 4) for a in o.data.attributes if a.data_type == "FLOAT_COLOR"]) for o in sc.objects if o.type == "MESH" and not o.library and not o.override_library}
row["plants"] = {o.name: {str(i): [round(float(q), 4) for q in p] for i, p in zip(grab(o.data.attributes["id"].data, "value", len(o.data.vertices), np.int32).tolist(), grab(o.data.vertices, "co", len(o.data.vertices) * 3).reshape(-1, 3))} for o in sc.objects if o.type == "MESH" and "id" in o.data.attributes and len(o.data.vertices) < 4000}

# How far the lowest points of each shrine are from the ground right under them.
g = next(o for o in sc.objects if o.name.endswith("ground"))
dg = bpy.context.evaluated_depsgraph_get()
row["stands"] = {}
for name in row["instances"]:
    e = D.objects[name]
    base = next(o for o in e.instance_collection.all_objects if o.name == "Plinth")
    gaps = []
    for v in base.data.vertices:
        if v.co.z < 0:
            p = g.matrix_world.inverted() @ (e.matrix_world @ base.matrix_world @ v.co)
            hit, at, *_ = g.ray_cast((p.x, p.y, 500), (0, 0, -1), depsgraph=dg)
            gaps.append(round(p.z - at.z, 4))
    row["stands"][name] = gaps

# What each frame shows: the share of the picture taken by things from each asset file.
paint = D.materials.new("number")
nt = paint.node_tree
nt.nodes.clear()
info, glow, end = (nt.nodes.new(k) for k in ("ShaderNodeObjectInfo", "ShaderNodeEmission", "ShaderNodeOutputMaterial"))
nt.links.new(info.outputs["Object Index"], glow.inputs["Strength"])
nt.links.new(glow.outputs[0], end.inputs[0])
glow.inputs["Color"].default_value = (1, 1, 1, 1)
kinds = ["shrine.blend", "crane.blend"]
for o in D.objects:
    lib = o.library or (o.override_library and o.override_library.reference.library)
    o.pass_index = kinds.index(os.path.basename(lib.filepath)) + 1 if lib else 0
for v in sc.view_layers:
    v.material_override = paint
sc.world = None
r, wide, tall = sc.render, 320, 180
r.engine, sc.cycles.device, sc.cycles.samples, sc.cycles.use_denoising, sc.cycles.pixel_filter_type = "CYCLES", "CPU", 1, False, "BOX"
sc.cycles.max_bounces, r.filter_size, r.resolution_x, r.resolution_y, r.resolution_percentage = 0, 0.01, wide, tall, 100
r.image_settings.file_format, r.image_settings.color_depth = "OPEN_EXR", "32"
row["seen"] = {}
for f in (1, 33, 65, 97):
    sc.frame_set(f)
    r.filepath = f"{out}.{f}.exr"
    bpy.ops.render.render(write_still=True)
    im = D.images.load(r.filepath)
    im.colorspace_settings.name = "Non-Color"
    px = np.empty(wide * tall * 4, np.float32)
    im.pixels.foreach_get(px)
    n = np.bincount(px[::4].round().astype(int).clip(0), minlength=3)
    row["seen"][str(f)] = {k: round(float(n[i + 1]) / wide / tall, 5) for i, k in enumerate(kinds)}
    os.remove(r.filepath)
with open(out, "w") as f:
    json.dump(row, f)
print("READ OK")
