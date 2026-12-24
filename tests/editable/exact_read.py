"""Every stored number of every curve and mesh, and where every object stands, read without the add-on.

    blender -b --factory-startup --python-exit-code 1 -P tests/editable/exact_read.py -- IN.blend OUT.json
"""
import json
import sys

import bpy

src, out = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.open_mainfile(filepath=src)
got = {}
for o in bpy.data.objects:
    row = {"data": o.data.name if o.data else None, "world": [list(r) for r in o.matrix_world], "basis": [list(r) for r in o.matrix_basis]}
    if o.type == "CURVE":
        row["points"] = [{k: list(v) if hasattr(v, "__len__") and not isinstance(v, str) else v for k, v in ((k, getattr(p, k)) for k in
                          ("co", "handle_left", "handle_right", "handle_left_type", "handle_right_type", "radius", "tilt"))} for s in o.data.splines for p in s.bezier_points]
    elif o.type == "MESH":
        row["points"] = [list(v.co) for v in o.data.vertices]
    got[o.name] = row
with open(out, "w") as f:
    json.dump(got, f)
