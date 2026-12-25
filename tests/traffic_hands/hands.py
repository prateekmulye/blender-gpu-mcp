"""Stands in for an artist, and reads files, in plain Blender without the add-on. Run by tests/traffic_e2e.py.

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
    """The middle of each car on the road as Blender draws it at a frame."""
    bpy.context.scene.frame_set(frame)
    e = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    me = e.to_mesh()
    co, who = np.empty(len(me.vertices) * 3), np.empty(len(me.vertices), np.int32)
    me.vertices.foreach_get("co", co)
    me.attributes["who"].data.foreach_get("value", who)
    e.to_mesh_clear()
    return [np.round(co.reshape(-1, 3)[who == w].mean(0), 4).tolist() for w in np.unique(who)]


body = part("cars.body").data
if what == "edit":
    # the roof is pulled up in edit mode
    high = max(v.co.z for v in body.vertices)
    for v in body.vertices:
        if v.co.z > high - 0.1:
            v.co.z += 0.3
    body.update()
    bpy.ops.wm.save_as_mainfile(filepath=dst)
else:
    out = {"cars": {str(f): drawn(part("cars.ways"), f) for f in (700, 24, 333)}, "roof": max(v.co.z for v in body.vertices)}  # not in order
    with open(dst, "w") as f:
        json.dump(out, f)
