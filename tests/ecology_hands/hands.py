"""Stands in for an artist, and reads files, in plain Blender without the add-on. Run by tests/ecology_e2e.py.

    blender -b --factory-startup -P hands.py -- edit|read IN.blend OUT
"""
import json
import sys

import bmesh
import bpy

what, src, dst = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.open_mainfile(filepath=src)


def part(name):
    return next((o for o in bpy.data.objects if o.get("bgmcp_part", "").endswith("/" + name)), None)


if what == "edit":
    o = part("birches")
    bm = bmesh.new()
    bm.from_mesh(o.data)
    bm.verts.ensure_lookup_table()
    grow = bm.verts.layers.float["grow"]
    young = sorted(bm.verts, key=lambda v: v[grow])
    young[0].co.x += 1.5 if young[0].co.x < 0 else -1.5
    bmesh.ops.delete(bm, geom=[young[-1]], context="VERTS")
    bm.to_mesh(o.data)
    bm.free()
    bpy.ops.wm.save_as_mainfile(filepath=dst)
else:
    out = {}
    for name in ("oaks", "birches"):
        me = part(name).data
        out[name] = {str(i.value): [round(v.co.x, 5), round(v.co.y, 5), round(g.value, 5)] for v, i, g in zip(me.vertices, me.attributes["id"].data, me.attributes["grow"].data)}
    with open(dst, "w") as f:
        json.dump(out, f)
