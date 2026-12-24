"""Stands in for an artist, and reads files, in plain Blender without the add-on. Run by tests/caves_e2e.py.

    blender -b --factory-startup -P hands.py -- edit|read IN.blend OUT
"""
import json
import sys

import bpy
import numpy as np
from mathutils.kdtree import KDTree

what, src, dst = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.open_mainfile(filepath=src)


def part(name):
    return next((o for o in bpy.data.objects if o.get("bgmcp_part", "").endswith("/" + name)), None)


def raw(o):
    co = np.empty(len(o.data.vertices) * 3, np.float32)
    o.data.vertices.foreach_get("co", co)
    return co.reshape(-1, 3)


def torn(objects, half):
    """Edges with a face on one side only in what would be drawn, away from the rim of the map."""
    count, where, near = {}, [], None
    for o in objects:  # the ground first; a point of the rock within a tenth of a millimetre of one of its points is that point
        e = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
        me = e.to_mesh()
        ids = []
        for v in me.vertices:
            p = o.matrix_world @ v.co
            hit = near.find(p) if near else (None, 0, 1)
            ids.append(hit[1] if hit[2] < 1e-4 else len(where))
            if hit[2] >= 1e-4:
                where.append(p)
        for f in me.polygons:
            q = [ids[i] for i in f.vertices]
            for a, b in zip(q, q[1:] + q[:1]):
                if a != b:
                    count[min(a, b), max(a, b)] = count.get((min(a, b), max(a, b)), 0) + 1
        e.to_mesh_clear()
        near = KDTree(len(where))
        for i, p in enumerate(where):
            near.insert(p, i)
        near.balance()
    return sum(n != 2 and not all(max(abs(where[i].x), abs(where[i].y)) > half - 1e-3 for i in e) for e, n in count.items())


ground, rock = part("ground"), part("bore.rock")
if what == "edit":
    # earth is heaped beside the mouth with a sculpting brush's kind of bump, and one ledge inside is pulled out
    co, rim = raw(ground), raw(rock) + np.array(rock.location)
    mouth = rim[np.abs(rim[:, 0]).argmax()]
    co[:, 2] += 0.7 * np.exp(-((co[:, :2] - mouth[:2]) ** 2).sum(1) / 5)
    ground.data.vertices.foreach_set("co", co.ravel())
    ground.data.update()
    v = rock.data.vertices[len(rock.data.vertices) // 3]
    v.co.z += 0.35
    rock.data.update()
    bpy.ops.wm.save_as_mainfile(filepath=dst)
else:
    out = {"torn": torn([o for o in (ground, rock) if o], ground.dimensions.x / 2), "ground_z": float(np.abs(raw(ground)[:, 2]).sum()), "points": len(ground.data.vertices),
           "ledge": list(rock.data.vertices[len(rock.data.vertices) // 3].co) if rock else None, "modifiers": [m.name for m in ground.modifiers]}
    out["hidden"] = len(ground.data.polygons) - len(ground.evaluated_get(bpy.context.evaluated_depsgraph_get()).data.polygons)
    with open(dst, "w") as f:
        json.dump(out, f)
