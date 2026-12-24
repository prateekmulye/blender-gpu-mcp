"""What an artist does to a temple and a farm in Blender, and what a reader finds in the saved file. No server, no add-on.

    blender -b --factory-startup --python-exit-code 1 -P tests/building_hands/hands.py -- hands IN.blend OUT.blend
    blender -b --factory-startup --python-exit-code 1 -P tests/building_hands/hands.py -- read FILE.blend OUT.json

A script stands in for hands, not for an artist's judgement. The reader shares no code with the product: it measures
where the posts stand and shoots its own rays through the front openings.
"""
import hashlib
import json
import sys

import bpy
import numpy as np
from mathutils import Matrix, Vector

what, src, out = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.open_mainfile(filepath=src, use_scripts=False)
assert "gpu_mcp_bridge" not in sys.modules
D, sc = bpy.data, bpy.context.scene


def corners(o):
    n = len(o.data.vertices)
    a = np.empty(n * 3, np.float32)
    o.data.vertices.foreach_get("co", a)
    m = np.array(o.matrix_world)
    return a.reshape(-1, 3).astype(float) @ m[:3, :3].T + m[:3, 3]


def print_of(o):
    a = np.empty(len(o.data.vertices) * 3, np.float32)
    o.data.vertices.foreach_get("co", a)
    return hashlib.sha256(a.tobytes() + np.array(o.matrix_world, np.float32).tobytes() + repr([m and m.name for m in o.data.materials]).encode()).hexdigest()[:20]


def hands():
    red = D.materials.new("My lacquer")
    red.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.02, 0.12, 0.3, 1)
    # A lantern of one's own, hung beside the door and parented to the wall it hangs from.
    door, wall = sc.objects["World temple front 1 0 door"], sc.objects["World temple front 1 wall"]
    v = [(x, y, z) for z in (-0.25, 0.25) for x, y in ((-0.15, -0.15), (0.15, -0.15), (0.15, 0.15), (-0.15, 0.15))]
    v += [(x, y, z) for z in (0.25, 1.95) for x, y in ((-0.01, -0.01), (0.01, -0.01), (0.01, 0.01), (-0.01, 0.01))]  # the cord, up into the eave
    me = D.meshes.new("My lantern")
    me.from_pydata(v, [], [tuple(q + k for q in f) for k in (0, 8) for f in ((3, 2, 1, 0), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7))])
    me.materials.append(red)
    o = D.objects.new("My lantern", me)
    sc.collection.objects.link(o)
    o.parent, o.matrix_parent_inverse = wall, wall.matrix_world.inverted()
    o.matrix_world = Matrix.Translation(door.matrix_world.translation + Vector((0, -0.75, 2.4)))
    # One post in another paint.
    post = sc.objects["World temple post 1 0 -1"]
    for i in range(len(post.data.materials)):
        post.data.materials[i] = red
    # A chair in the farm yard pushed back and turned.
    chair = sc.objects["World farm chair1"]
    chair.matrix_world = Matrix.Translation((0.7, -0.4, 0)) @ chair.matrix_world @ Matrix.Rotation(0.6, 4, "Z")
    bpy.context.view_layer.update()
    bpy.ops.wm.save_as_mainfile(filepath=out)


def read():
    dg = bpy.context.evaluated_depsgraph_get()
    posts = {o.name: [round(float(c), 4) for c in o.matrix_world.translation] for o in sc.objects if o.name.startswith("World temple post")}
    front = min(p[1] for p in posts.values())
    xs = sorted(p[0] for p in posts.values() if abs(p[1] - front) < 1e-3)
    gaps = np.diff(xs)
    # Between every two front posts, three rays at breast height from outside: the first thing met must be the bay's own window or door.
    met = {}
    base = max(corners(sc.objects["World temple base"])[:, 2])
    for i in range(len(xs) - 1):
        for f in (0.35, 0.46, 0.65):  # not the slit where two door leaves meet
            hit, at, _n, _i, o, _m = sc.ray_cast(dg, Vector((xs[i] + (xs[i + 1] - xs[i]) * f, front - 1.2, base + 1.45)), Vector((0, 1, 0)), distance=3)
            met.setdefault(str(i), []).append(o.name if hit else None)
    # The lowest edge of the front eave, every 0.25 m: the row of tiles has to follow the timber under it.
    def edge(name):
        c = corners(sc.objects[name])
        c = c[c[:, 1] < front - 1.0]
        slot = np.round(c[:, 0] / 0.25).astype(int)
        return {int(k): float(c[slot == k][:, 2].min()) for k in np.unique(slot)}
    tiles, frame = edge("World temple roof tiles"), edge("World temple roof frame")
    both = sorted(set(tiles) & set(frame))
    over = [tiles[k] - frame[k] for k in both]
    mid = min(both, key=abs)
    return {"posts": len(posts), "front_posts": len(xs), "bay_gaps_m": [round(float(g), 4) for g in gaps], "uneven_m": round(float(np.ptp(gaps)), 5), "met": met,
            "eave_rise_m": round(tiles[both[-1]] - tiles[mid], 3), "tiles_over_frame_m": [round(min(over), 3), round(max(over), 3)],
            "objects": {o.name: print_of(o) for o in sc.objects if o.type == "MESH"}}


def indoors():
    """The chair at the bedroom desk is pulled out and turned."""
    chair = next(o for o in sc.objects if o.name.startswith("World home inside 2") and o.name.endswith("chair1"))
    chair.matrix_world = Matrix.Translation((0.25, 0.1, 0)) @ chair.matrix_world @ Matrix.Rotation(0.5, 4, "Z")
    chair["seen"] = "moved"
    bpy.context.view_layer.update()
    bpy.ops.wm.save_as_mainfile(filepath=out)


if what == "hands":
    hands()
elif what == "indoors":
    indoors()
elif what == "list":
    with open(out, "w") as f:
        json.dump({"moved": [o.name for o in sc.objects if o.get("seen") == "moved"], "objects": {o.name: print_of(o) for o in sc.objects if o.type == "MESH"}}, f)
else:
    with open(out, "w") as f:
        json.dump(read(), f, indent=1)
