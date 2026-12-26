"""Stands in for an artist, and reads files, in plain Blender without the add-on. Run by tests/world_styles_e2e.py.

    blender -b --factory-startup -P hands.py -- edit|read IN.blend OUT
"""
import hashlib
import json
import sys

import bpy
import numpy as np

def keys(o):
    """Every keyed value: what moves, when, where to, and how it eases."""
    act = o.animation_data.action if o.animation_data else None
    bags = [b for layer in act.layers for strip in layer.strips for b in strip.channelbags] if act else []
    return [[f.data_path, f.array_index, [[*k.co, *k.handle_left, *k.handle_right, k.interpolation] for k in f.keyframe_points]] for b in bags for f in b.fcurves]


what, src, dst = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.open_mainfile(filepath=src)
tag = lambda o: o.get("bgmcp_part", "").split("/")[-1]


def points(o):
    co = np.empty(len(o.data.vertices) * 3, np.float32)
    o.data.vertices.foreach_get("co", co)
    return co


if what == "edit":
    # a prop of the artist's own in the street, keyed so that it turns, and a bench that is pushed aside
    bpy.ops.mesh.primitive_torus_add(location=(1.5, 0.5, 2.0), major_radius=0.6)
    hero = bpy.context.object
    hero.name = "Hero"
    hero.keyframe_insert("rotation_euler", frame=1)
    hero.rotation_euler.z = 3
    hero.keyframe_insert("rotation_euler", frame=50)
    thing = next(o for o in bpy.data.objects if tag(o).startswith("row.lamp") or tag(o).startswith("row.bench"))
    thing.location.x += 0.4
    thing["moved_here"] = 1
    bpy.ops.wm.save_as_mainfile(filepath=dst)
else:
    out = {"parts": {}, "ground": None, "images": len([i for i in bpy.data.images if i.source == "FILE"])}
    for o in bpy.data.objects:
        if o.type == "MESH" and (tag(o) or o.name == "Hero"):
            low, high = np.array([o.matrix_world @ v.co for v in o.data.vertices] or [(0, 0, 0)]).min(0), np.array([o.matrix_world @ v.co for v in o.data.vertices] or [(0, 0, 0)]).max(0)
            at = np.array([o.matrix_world @ v.co for v in o.data.vertices] or [(0, 0, 0)])
            foot = at[at[:, 2] < low[2] + 2]  # below any upper floor
            out["parts"][tag(o) or o.name] = {"foot": [*foot.min(0).round(4).tolist()[:2], *foot.max(0).round(4).tolist()[:2]], "at": list(o.location), "low": low.round(4).tolist(), "high": high.round(4).tolist(), "points": hashlib.sha256(points(o).tobytes()).hexdigest(),
                                              "materials": sorted(m.name for m in o.data.materials if m), "moved": bool(o.get("moved_here")), "keys": keys(o)}
    with open(dst, "w") as f:
        json.dump(out, f)
