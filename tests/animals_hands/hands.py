"""Stands in for an artist, and reads files, in plain Blender without the add-on. Run by tests/animals_e2e.py.

    blender -b --factory-startup -P hands.py -- edit|read IN.blend OUT
"""
import json
import sys

import bpy
import numpy as np

what, src, dst = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.open_mainfile(filepath=src)


def part(name):
    return next((o for o in bpy.data.objects if o.get("bgmcp_part", "").endswith("/" + name)), None)


def drawn(o, frame):
    """Points of each animal as Blender draws them at a frame."""
    bpy.context.scene.frame_set(frame)
    e = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    me = e.to_mesh()
    co, who = np.empty(len(me.vertices) * 3), np.empty(len(me.vertices), np.int32)
    me.vertices.foreach_get("co", co)
    me.attributes["who"].data.foreach_get("value", who)
    e.to_mesh_clear()
    return co.reshape(-1, 3)[np.argsort(who, kind="stable")].reshape(int(who.max()) + 1, -1, 3)


if what == "edit":
    # in edit mode the first fish's way is pulled down a little, and the birds' body gets a longer beak
    o = part("koi.ways")
    each = len(o.data.vertices) // 8
    for v in o.data.vertices[:each]:
        v.co.z -= 0.08
    o.data.update()
    b = part("birds.body")
    tip = min(b.data.vertices, key=lambda v: v.co.y)
    tip.co.y -= 0.05
    b.data.update()
    bpy.ops.wm.save_as_mainfile(filepath=dst)
else:
    frames = [700, 24, 333]  # not in order
    out = {}
    for name in ("koi", "birds"):
        o = part(name + ".ways")
        out[name] = {str(f): np.round(drawn(o, f).mean(1), 4).tolist() for f in frames}
    out["beak"] = min(v.co.y for v in part("birds.body").data.vertices)
    with open(dst, "w") as f:
        json.dump(out, f)
