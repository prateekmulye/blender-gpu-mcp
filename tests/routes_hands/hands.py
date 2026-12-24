"""Stands in for an artist, and reads files, in plain Blender without the add-on. Run by tests/routes_e2e.py.

    blender -b --factory-startup -P hands.py -- edit|read IN.blend OUT
"""
import json
import math
import sys

import bpy
import numpy as np
from mathutils.bvhtree import BVHTree

what, src, dst = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.open_mainfile(filepath=src)
PART = "bgmcp_part"


def part(name):
    return next((o for o in bpy.data.objects if o.get(PART, "").endswith("/" + name)), None)


def points(o):
    co = np.empty(len(o.data.vertices) * 3, np.float32)
    o.data.vertices.foreach_get("co", co)
    m = np.array(o.matrix_world)
    return co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]


def tree(objects):
    co, f, n = [], [], 0
    for o in objects:
        p = points(o)
        co.append(p)
        f += [[n + v for v in q.vertices] for q in o.data.polygons]
        n += len(p)
    return BVHTree.FromPolygons(np.vstack(co).tolist(), f)


def middle(o):
    """The middle of a road, from its own mesh: seven points across, all along."""
    return points(o).reshape(-1, 7, 3)[:, 3]


if what == "edit":
    # a boulder rolls onto the road a third of the way along, and one rail of the bridge is pushed out by hand
    mid = middle(part("road.surface"))
    at = mid[len(mid) // 6]
    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=3, radius=1.6, location=(float(at[0]), float(at[1]), float(at[2]) + 0.8))
    bpy.context.object.name = "Boulder"
    rail = part("road.bridge1.rail_left")
    rail.location.z += 0.12
    bpy.ops.wm.save_as_mainfile(filepath=dst)
else:
    out = {"names": sorted(o.name for o in bpy.data.objects)}
    boulder = bpy.data.objects.get("Boulder")
    out["boulder"] = [round(v, 5) for v in boulder.location] if boulder else None
    rail = part("road.bridge1.rail_left")
    out["rail"] = [round(v, 5) for v in rail.location] if rail else None
    road = part("road.surface")
    if road:
        mid = middle(road)
        walked = [o for o in bpy.data.objects if o.get(PART, "").endswith((".surface", ".deck", "/ground"))]
        floor, ground = tree(walked), tree([part("ground")])
        gap = np.hypot(*(mid[1:, :2] - mid[:-1, :2]).T)
        line = [mid[0, :2]]
        for a, b, d in zip(mid[:-1], mid[1:], gap):  # over the bridge the road has no mesh of its own
            line += [a[:2] + (b[:2] - a[:2]) * f for f in np.linspace(0, 1, max(2, int(d / 0.5) + 1))[1:]]
        line = np.array(line)
        z = []
        for x, y in line:
            hits = [floor.ray_cast((x + e, y + f, 900), (0, 0, -1))[0] for e, f in ((-0.03, 0), (0.03, 0), (0, 0.03), (0, -0.03))]
            z.append(max(h.z for h in hits if h is not None))
        s, z = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(line, axis=0).T))]), np.array(z)
        t = np.arange(0, s[-1], 0.5)
        h = np.interp(t, s, z)
        out["length_m"] = round(float(s[-1]), 1)
        out["steepest"] = round(float(np.abs(h[4:] - h[:-4]).max() / 2), 4)
        out["ends"] = [line[0].round(2).tolist(), line[-1].round(2).tolist()]
        out["least_ground_below_m"] = round(float(min(p[2] - ground.ray_cast((float(p[0]), float(p[1]), 900), (0, 0, -1))[0].z for p in mid[1:-1])), 4)
        if boulder:
            out["from_boulder_m"] = round(float(np.hypot(*(line - np.array(boulder.location)[:2]).T).min()), 2)
    with open(dst, "w") as f:
        json.dump(out, f)
