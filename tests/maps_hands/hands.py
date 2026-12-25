"""Stands in for an artist, and reads files, in plain Blender without the add-on. Run by tests/maps_e2e.py.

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


def points(o):
    co = np.empty(len(o.data.vertices) * 3)
    o.data.vertices.foreach_get("co", co)
    m = np.array(o.matrix_world)
    return co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]


scan = next(o for o in bpy.data.objects if "bgmcp_scan" in o)
if what == "edit":
    # a mound heaped on the ground by hand, and the scan lifted off it
    me = part("ground").data
    for v in me.vertices:
        d = np.hypot(v.co.x + 120, v.co.y - 100)
        if d < 25:
            v.co.z += 6 * (1 - d / 25)
    me.update()
    scan.location.z += 40
    bpy.ops.wm.save_as_mainfile(filepath=dst)
else:
    out = {"ground": np.round(points(part("ground")), 5).tolist(), "road": np.round(points(part("mill.surface")), 5).tolist(), "scan": np.round(points(scan), 5).tolist(),
           "bridge": part("mill.bridge1.deck") is not None}
    with open(dst, "w") as f:
        json.dump(out, f)
