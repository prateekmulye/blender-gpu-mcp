"""Reads a saved world with rivers in plain Blender, and works on it as an artist would. The add-on is not loaded.

    blender -b --python tests/water_hands/hands.py -- (read | edit) IN.blend OUT"""
import hashlib
import json
import math
import sys

import bpy
import numpy as np

what, src, dst = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.open_mainfile(filepath=src)


def co(o):
    a = np.empty(len(o.data.vertices) * 3, np.float32)
    o.data.vertices.foreach_get("co", a)
    m = np.array(o.matrix_world)
    return a.reshape(-1, 3).astype(float) @ m[:3, :3].T + m[:3, 3]


def middle(o):
    """The middle of a river's surface from its source on. Each row across it carries one length along it, `run`."""
    c, run, shown = co(o), np.empty(len(o.data.vertices), np.float32), np.zeros(len(o.data.vertices), bool)
    o.data.attributes["run"].data.foreach_get("value", run)
    shown[[v for p in o.data.polygons for v in p.vertices]] = True
    rows = [c[(run == r) & shown] for r in np.unique(run)]
    return np.array([q[np.hypot(*(q[:, :2] - q[:, :2].mean(0)).T).argmin()] for q in rows if len(q)])


things = {o["bgmcp_part"].split("/")[1]: o for o in bpy.data.objects if isinstance(o.get("bgmcp_part"), str) and o.type == "MESH"}
g = co(things["ground"])
n = math.isqrt(len(g))
if what == "edit":
    river = middle(things["beck.water"])
    at = river[len(river) // 2]
    k = int(np.hypot(*(g[:, :2] - at[:2] - (5, 0)).T).argmin())
    things["ground"].data.vertices[k].co.z += 0.8
    bpy.context.scene["bank"] = k
    bpy.ops.mesh.primitive_uv_sphere_add(radius=0.5, location=(*g[k + 2, :2], g[k + 2, 2] + 0.5))
    bpy.context.object.name = "Boulder"
    bpy.ops.wm.save_as_mainfile(filepath=dst)
else:
    out = {"objects": {k: hashlib.sha256(co(o).tobytes()).hexdigest() for k, o in things.items()}, "ground": hashlib.sha256(g.tobytes()).hexdigest(), "rivers": {}}
    for k, o in things.items():
        if k in ("river.water", "beck.water"):
            mid = middle(o)
            out.setdefault("halfway", {})[k] = mid[len(mid) // 2, :2].tolist()
            i = np.clip(np.round((mid[:, 0] - g[0, 0]) / (g[1, 0] - g[0, 0])).astype(int), 0, n - 1)
            j = np.clip(np.round((mid[:, 1] - g[0, 1]) / (g[1, 0] - g[0, 0])).astype(int), 0, n - 1)
            out["rivers"][k] = {"most_climb_m": float(np.diff(mid[:, 2]).max()), "falls_m": float(mid[0, 2] - mid[-1, 2]), "bed_highest_m": float((g[j * n + i, 2] - mid[:, 2])[2:-2].max())}
    out["steepest_drop_m"] = {k: float(-np.diff(middle(things[k])[:, 2]).min()) for k in out["rivers"]}
    out["rings_on"] = sorted(k for k, o in things.items() if any(m.type == "NODES" and m.name == "Rings on water" for m in o.modifiers))
    k = bpy.context.scene.get("bank")
    if k is not None:
        out["bank_z"] = things["ground"].data.vertices[k].co.z
        out["boulder"] = [round(v, 6) for v in bpy.data.objects["Boulder"].location]
    json.dump(out, open(dst, "w"))
