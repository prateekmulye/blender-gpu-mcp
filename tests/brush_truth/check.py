"""Compares brush_stroke with real mouse strokes, inside Blender.

    blender -b --factory-startup --python-exit-code 1 --python tests/brush_truth/check.py

strokes.npz holds what Blender 5.3.0 itself did when a simulated mouse dragged
each brush over the same object in the app's window: which points moved, and by
how much. Here the tool makes the same stroke with nothing on screen, and two
numbers compare the two results over all points together:

- size: how much the tool changed, divided by how much the mouse changed (1 is equal)
- direction: 1 when every point went the same way, 0 when unrelated

Brushes the mouse run says nothing useful about are not compared: hair Slide and
the smear of drawing colours (the simulated mouse changed nothing), Clone (ours
takes a source point instead), hair Density (our own spacing rule), and all
brushes that were not recorded.
"""
import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / "addon"))
from gpu_mcp_bridge import ops  # noqa: E402

TRUTH = np.load(HERE / "strokes.npz")
# Known to differ more than the rest: (size from, size to, least direction). The others must fit CLOSE.
CLOSE = (0.8, 1.2, 0.95)
LOOSE = {
    "sculpt/Scrape Multiplane": (0.7, 1.2, 0.8),    # hardly moves a round ball at all
    "sculpt/Push Cloth": (0.7, 1.2, 0.95),
    "sculpt/Grab Planar Cloth": (0.9, 1.4, 0.85),   # cloth that folds differently
    "gp_sculpt/Randomize": (0.8, 1.2, -1),          # random by design; same size only
}
SWEEP = [[x, -math.sqrt(1 - x * x), 0] for x in (-0.5, -0.3, -0.1, 0.1, 0.3, 0.5)]
PULL = [[0, -1, 0], [0, -1, 0.4]]


def ball():
    bpy.ops.mesh.primitive_uv_sphere_add(segments=96, ring_count=48, radius=1)
    o = bpy.context.object
    o.name = "Ball"
    return o


def hair():
    """625 strands of 8 points over the front of a ball, leaning down."""
    bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=1)
    skin = bpy.context.object
    data = bpy.data.hair_curves.new("H")
    o = bpy.data.objects.new("H", data)
    bpy.context.collection.objects.link(o)
    roots = [Vector((x, -math.sqrt(max(0, 1 - x * x - z * z)), z)) for x in np.linspace(-0.6, 0.6, 25) for z in np.linspace(-0.6, 0.6, 25)]
    data.add_curves([8] * len(roots))
    data.set_types(type="CATMULL_ROM")
    lean = Vector((0.03, 0, -0.05))
    p = np.array([[r * (1 + 0.05 * k) + lean * (k * k / 7) for k in range(8)] for r in roots], np.float32)
    data.points.foreach_set("position", p.reshape(-1))
    data.surface, data.surface_uv_map, o.parent = skin, skin.data.uv_layers[0].name, skin
    bpy.context.view_layer.update()
    with bpy.context.temp_override(object=o, active_object=o):
        bpy.ops.curves.snap_curves_to_surface(attach_mode="NEAREST")
    return o


def lines(kind, brush):
    """Five level lines of 41 points, prepared so that the brush has something to change."""
    data = bpy.data.grease_pencils.new("D")
    o = bpy.data.objects.new("D", data)
    bpy.context.collection.objects.link(o)
    ink = bpy.data.materials.new("ink")
    bpy.data.materials.create_gpencil_data(ink)
    data.materials.append(ink)
    d = data.layers.new("Ink").frames.new(1).drawing
    d.add_strokes([41] * 5)
    for stroke, z in zip(d.strokes, (-0.3, -0.15, 0, 0.15, 0.3)):
        for i, (p, x) in enumerate(zip(stroke.points, np.linspace(-1, 1, 41))):
            p.position = (x, 0, z + (0.02 * (i % 2) if brush == "Smooth" else 0))
            p.radius, p.opacity = 0.02, 0.6
            if kind == "gp_vertex" and brush != "Paint":
                p.vertex_color = (1 if x < 0 else 0, 0.5 * (i % 2), 0, 1)
    d.tag_positions_changed()
    if kind == "gp_weight":
        o.vertex_groups.new(name="G")
        if brush != "Paint":
            left = [i for i, p in enumerate(p for s in d.strokes for p in s.points) if p.position[0] < 0]
            d.set_vertex_weights("G", left, [1.0] * len(left), assign_mode="REPLACE")
    return o


def read(o, what):
    bpy.context.view_layer.update()
    if o.type == "MESH":
        v = np.empty(len(o.data.vertices) * 3, np.float32)
        o.data.vertices.foreach_get("co", v)
        return v.reshape(-1, 3)
    if o.type == "CURVES":
        if what == "sizes":
            return np.array([c.points_length for c in o.data.curves])
        a = o.data.attributes.get(".selection" if what == "sel" else "position")
        if a is None:
            return np.zeros((len(o.data.points), 1), np.float32)
        wide = 1 if what == "sel" else 3
        v = np.empty(len(a.data) * wide, np.float32)
        a.data.foreach_get("value" if what == "sel" else "vector", v)
        return v.reshape(-1, wide)
    if what == "w":  # a modifier that moves each point 1 m along Y times its weight shows the weights
        m = o.modifiers.new("x", "GREASE_PENCIL_OFFSET")
        m.vertex_group_name, m.location = "G", (0, 1, 0)
        seen = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
        out = [[p.position[1]] for s in seen.data.layers[0].frames[0].drawing.strokes for p in s.points]
        o.modifiers.remove(m)
        return np.array(out, np.float32) - read(o, "position")[:, 1:2]
    return np.array([np.atleast_1d(np.array(getattr(p, what))) for s in o.data.layers[0].frames[0].drawing.strokes for p in s.points], np.float32)


def main():
    report, bad = {}, []
    for key in sorted({k.rsplit("/", 1)[0] for k in TRUTH.files}):
        kind, brush = key.split("/", 1)
        ops.OPS["reset_scene"]({})
        o = ball() if kind == "sculpt" else hair() if kind == "hair" else lines(kind, brush)
        what = {"gp_vertex": "vertex_color", "gp_weight": "w"}.get(kind, {"Strength": "opacity", "Thickness": "radius", "Select": "sel"}.get(brush, "position"))
        what = "sizes" if key + "/sizes" in TRUTH.files else what
        before = read(o, what)
        path = (PULL if "Grab" in brush else SWEEP) if kind == "sculpt" else [[-0.3, -1.21, 0], [0.3, -1.21, 0.1]] if kind == "hair" else [[-0.5, 0, -0.05], [0, 0, 0], [0.5, 0, 0.05]]
        args = {"object": o.name, "mode": kind, "brush": brush, "radius": 0.2, "strokes": [{"path": path}]}
        if kind != "sculpt":
            args["view"] = "front"
        if kind == "gp_vertex":
            args["color"] = [1, 0, 0]
        ops.OPS["brush_stroke"](args)
        after = read(o, what)
        if what == "sizes":  # hair added, deleted or cut: compare how many points there are in all
            real = TRUTH[key + "/sizes"].astype(int)
            start = int(before.sum())
            size = (int(after.sum()) - start) / (int(real.sum()) - start)
            report[key] = {"size": round(size, 3)}
            if not CLOSE[0] <= size <= CLOSE[1]:
                bad.append(f"{key}: size {size:.3f}")
            continue
        mine = (after - before).astype(float)
        real = np.zeros_like(mine)
        real[TRUTH[key + "/i"]] = TRUTH[key + "/d"]
        if brush == "Grab Silhouette":
            # The mouse went exactly along the surface, where the side it moves is a toss-up, and it
            # got the lower one. The tool takes the side of the pull. The ball is the same on both.
            at = np.round(before, 4) + 0.0
            other = {tuple(v): i for i, v in enumerate(at.tolist())}
            real = real[[other[x, y, -z + 0.0] for x, y, z in at.tolist()]]
        norm = np.linalg.norm
        size, way = norm(mine) / norm(real), float((mine * real).sum() / max(norm(mine) * norm(real), 1e-12))
        report[key] = {"size": round(float(size), 3), "direction": round(way, 3)}
        lo, hi, least = LOOSE.get(key, CLOSE)
        if not (lo <= size <= hi and way >= least):
            bad.append(f"{key}: size {size:.3f}, direction {way:.3f}")
    print("BRUSH_TRUTH " + json.dumps(report))
    if bad:
        raise SystemExit("too far from the real brush:\n" + "\n".join(bad))


main()
