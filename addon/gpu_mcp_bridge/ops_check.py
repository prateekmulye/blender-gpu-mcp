"""scene_check: what a render would show, in words and numbers.

For models that cannot look at pictures, and for tests: where each object
lands in the frame, how much of it is hidden, what floats or cuts into
something else, and how bright the picture is. Measured from the evaluated
scene, never guessed. Changes nothing that is saved (with `frame`, a pose that was
never keyed on an animated object snaps to its keys, as when scrubbing).
"""

import os
import tempfile

import bpy
import numpy as np
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector
from mathutils.bvhtree import BVHTree

from .census import Census, made_by_parent
from .ops import OpError, _int, _name, _obj, _scene, setup_device
from .ops_handoff import _Saved

SOLID = {"MESH", "CURVE", "SURFACE", "META", "FONT"}
MAX_OBJECTS = 200  # measured per call; the rest are counted
NAMED = 10  # left-out objects given by name
MAX_PAIRS_POLYS = 200_000  # skip cut-through tests on heavier meshes
SAMPLES = 160
GAP = 0.02  # metres: closer than this is resting


def _points(o_eval, count=SAMPLES):
    """All vertices, and points spread evenly over the surface by area, in world space."""
    me = o_eval.to_mesh()
    try:
        if me is None or not me.vertices:
            return None
        co = np.empty(len(me.vertices) * 3, dtype=np.float32)
        me.vertices.foreach_get("co", co)
        mat = np.array(o_eval.matrix_world, dtype=np.float64)
        verts = co.reshape(-1, 3) @ mat[:3, :3].T + mat[:3, 3]
        me.calc_loop_triangles()
        tris = np.empty(len(me.loop_triangles) * 3, dtype=np.int32)
        me.loop_triangles.foreach_get("vertices", tris)
    finally:
        o_eval.to_mesh_clear()
    return _spread(verts, tris, count)


def _spread(verts, tris, count):
    """All points of a surface, and count more spread evenly over it by area."""
    if not len(tris):
        return verts, verts[:: max(1, len(verts) // count)]
    a, b, c = (verts[tris.reshape(-1, 3)[:, i]] for i in range(3))
    area = np.linalg.norm(np.cross(b - a, c - a), axis=1)
    if area.sum() <= 0:
        return verts, verts[:: max(1, len(verts) // count)]
    # Fixed low-discrepancy points: the same scene always measures the same.
    k = np.arange(count) + 0.5
    pick = np.minimum(np.searchsorted(np.cumsum(area) / area.sum(), k / count), len(area) - 1)
    u, v = (k * 0.7548776662466927) % 1, (k * 0.5698402909980532) % 1
    over = u + v > 1
    u[over], v[over] = 1 - u[over], 1 - v[over]
    return verts, a[pick] + (b - a)[pick] * u[:, None] + (c - a)[pick] * v[:, None]


def _copies(o_eval, count=SAMPLES):
    """The middles of an even pick of the copies an object makes, in world space, and how many it makes."""
    try:
        made = o_eval.evaluated_geometry()  # owns the cloud
        cloud = made.instances_pointcloud()
    except (RuntimeError, TypeError, ValueError):
        return None, 0
    n = len(cloud.points) if cloud is not None else 0
    if not n:
        return None, 0
    m = np.empty(n * 16, dtype=np.float32)
    cloud.attributes["instance_transform"].data.foreach_get("value", m)
    at = m.reshape(n, 4, 4)[np.linspace(0, n - 1, min(n, count)).round().astype(int), 3, :3].astype(np.float64)
    mat = np.array(o_eval.matrix_world, dtype=np.float64)
    return at @ mat[:3, :3].T + mat[:3, 3], n


def _copies_row(scene, cam, at, total):
    """Copies are checked by their middles only: enough to say whether they are in the picture."""
    row = {"instances": total, "checked": len(at)}
    if cam:
        clip = (cam.data.clip_start, cam.data.clip_end)
        row["in_frame"] = round(sum(_in_frame(world_to_camera_view(scene, cam, Vector(p)), clip) for p in at) / len(at), 2)
    return row


def _place(x, y):
    col = "left" if x < 1 / 3 else "right" if x > 2 / 3 else "centre"
    row = "top" if y > 2 / 3 else "bottom" if y < 1 / 3 else "middle"
    return "centre" if (col, row) == ("centre", "middle") else f"{row} {col}"


def _in_frame(p, clip):
    return 0 <= p.x <= 1 and 0 <= p.y <= 1 and clip[0] <= p.z <= clip[1]


def _look(scene, deps, cam, o, pts, verts):
    """Where one object lands in the camera's frame."""
    pts = [Vector(p) for p in pts]
    clip = (cam.data.clip_start, cam.data.clip_end)
    seen = [(world_to_camera_view(scene, cam, p), p) for p in pts]
    inside = [(c, p) for c, p in seen if _in_frame(c, clip)]
    r = {"in_frame": round(len(inside) / len(seen), 2)}
    if not inside:
        ahead = any(c.z > 0 for c, _ in seen)
        r["where"] = "outside the frame" if ahead else "behind the camera"
        return r
    edge = [world_to_camera_view(scene, cam, Vector(v)) for v in verts[:: max(1, len(verts) // 1000)]]
    edge = [c for c in edge if _in_frame(c, clip)] + [c for c, _ in inside]
    xs, ys = [c.x for c in edge], [c.y for c in edge]
    r["where"] = _place((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)
    # Left, top, right, bottom in percent of the picture, as an artist reads it.
    r["box_percent"] = [round(100 * v) for v in (min(xs), 1 - max(ys), max(xs), 1 - min(ys))]
    r["distance_m"] = round(sum(c.z for c, _ in inside) / len(inside), 2)
    eye = cam.matrix_world.translation
    ortho = cam.data.type == "ORTHO"
    back = cam.matrix_world.to_quaternion() @ Vector((0, 0, 1))
    free, blockers = 0, {}
    for c, p in inside:
        start = p + back * (c.z - clip[0]) if ortho else eye
        way = p - start
        hit, at, _n, _i, other, _m = scene.ray_cast(deps, start, way.normalized(), distance=way.length * 0.9995)
        other = other and other.original
        # The object's own near side does not hide it.
        if not hit or other == o:
            free += 1
        else:
            blockers[other.name] = blockers.get(other.name, 0) + 1
    r["hidden"] = round(1 - free / len(inside), 2)
    if r["hidden"] >= 0.05:
        r["hidden_by"] = [n for n, _ in sorted(blockers.items(), key=lambda kv: -kv[1])[:3]]
    return r


def _support(scene, deps, o, verts):
    """Distance from the lowest points down to whatever is below."""
    low = float(verts[:, 2].min())
    size = float((verts.max(axis=0) - verts.min(axis=0)).max())
    feet = verts[verts[:, 2] <= low + 0.02 * size + 1e-4]
    feet = feet[np.lexsort((feet[:, 1], feet[:, 0]))]
    best = None
    for x, y, _z in [*feet[:: max(1, len(feet) // 6)], feet.mean(axis=0)]:
        start = Vector((x, y, low + 0.02 * size + 0.001))
        for _ in range(8):  # step past the object itself
            hit, at, _n, _i, other, _m = scene.ray_cast(deps, start, Vector((0, 0, -1)))
            if not hit:
                break
            if other.original != o:
                gap = low - at.z
                if best is None or gap < best[0]:
                    best = (gap, other.original.name)
                break
            start = at - Vector((0, 0, 1e-4))
    return low, best


def _bounds(verts):
    return verts.min(axis=0).tolist(), verts.max(axis=0).tolist()


def _tree(o_eval):
    me = o_eval.to_mesh()
    try:
        if me is None or not me.polygons or len(me.polygons) > MAX_PAIRS_POLYS:
            return None
        return BVHTree.FromPolygons([o_eval.matrix_world @ v.co for v in me.vertices],
                                    [tuple(p.vertices) for p in me.polygons])
    finally:
        o_eval.to_mesh_clear()


def _cuts(solids, evals, points):
    """Pairs whose surfaces cross deeper than a touch."""
    out, trees = [], {}
    boxes = {o: _bounds(points[o][0]) for o in solids}
    for i, a in enumerate(solids):
        for b in solids[i + 1:]:
            (alo, ahi), (blo, bhi) = boxes[a], boxes[b]
            deep = min(min(ahi[k], bhi[k]) - max(alo[k], blo[k]) for k in range(3))
            flat = min(max(ahi[k] - alo[k] for k in range(3)), max(bhi[k] - blo[k] for k in range(3)))
            if deep < -1e-6 or flat == 0:
                continue
            for o in (a, b):
                if o not in trees:
                    trees[o] = _tree(evals[o])
            if trees[a] is None or trees[b] is None or not trees[a].overlap(trees[b]):
                continue
            # A plane has no depth of its own, so measure the part below it.
            depth = deep
            for thin, other in ((a, b), (b, a)):
                lo, hi = boxes[thin]
                for k in range(3):
                    if hi[k] - lo[k] < 1e-5:
                        olo, ohi = boxes[other]
                        depth = min(lo[k] - olo[k], ohi[k] - lo[k])
            if depth > GAP / 2:
                out.append({"objects": [a.name, b.name], "depth_m": round(depth, 3)})
    out.sort(key=lambda c: -c["depth_m"])
    return out


def _emits(o):
    for s in o.material_slots:
        for n in (s.material.node_tree.nodes if s.material and s.material.node_tree else []):
            if n.type == "EMISSION":
                return True
            if n.type == "BSDF_PRINCIPLED" and n.inputs["Emission Strength"].default_value > 0 \
                    and (n.inputs["Emission Color"].is_linked or max(n.inputs["Emission Color"].default_value[:3]) > 0):
                return True
    return False


def _world_light(scene):
    w = scene.world
    if w is None or not w.node_tree:
        return False
    for n in w.node_tree.nodes:
        if n.type == "BACKGROUND" and n.inputs["Strength"].default_value > 0 \
                and (n.inputs["Color"].is_linked or max(n.inputs["Color"].default_value[:3]) > 0.001):
            return True
    return False


def _picture(scene):
    """A quick low-resolution render through the scene's own view transform, measured."""
    r = scene.render
    sv = _Saved()
    fd, path = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    try:
        k = 192 / max(r.resolution_x, r.resolution_y)
        sv.set(r, "resolution_x", max(16, round(r.resolution_x * k)))
        sv.set(r, "resolution_y", max(16, round(r.resolution_y * k)))
        sv.set(r, "resolution_percentage", 100)
        sv.set(r, "filepath", path)
        sv.set(r, "engine", "CYCLES")
        sv.set(r, "use_motion_blur", False)
        if hasattr(r.image_settings, "media_type"):
            sv.set(r.image_settings, "media_type", "IMAGE")
        sv.set(r.image_settings, "file_format", "PNG")
        sv.set(r.image_settings, "color_mode", "RGB")
        sv.set(scene.cycles, "device", scene.cycles.device)
        setup_device("auto")
        sv.set(scene.cycles, "samples", 16)
        sv.set(scene.cycles, "use_denoising", True)
        bpy.ops.render.render(write_still=True)
        img = bpy.data.images.load(path, check_existing=False)
        try:
            w, h = img.size
            px = np.empty(w * h * 4, dtype=np.float32)
            img.pixels.foreach_get(px)
        finally:
            bpy.data.images.remove(img)
    finally:
        sv.restore()
        os.unlink(path)
    rgb = px.reshape(h, w, 4)[::-1, :, :3]
    lum = rgb @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    thirds = [[round(float(c.mean()), 2) for c in np.array_split(row, 3, axis=1)] for row in np.array_split(lum, 3)]
    return {
        "brightness": round(float(lum.mean()), 3),
        "contrast": round(float(lum.std()), 3),
        "black_share": round(float((lum < 0.02).mean()), 3),
        "blown_share": round(float((lum > 0.98).mean()), 3),
        "average_color": [round(float(v), 2) for v in rgb.mean(axis=(0, 1))],
        "brightness_by_thirds": thirds,
    }


def op_scene_check(args):
    scene = _scene()
    if "frame" in args:
        frame = _int(args, "frame", 1, -100000, 110000)
    else:
        frame = scene.frame_current
    subject = _obj(_name(args, "subject")) if args.get("subject") else None
    if subject and subject.type not in SOLID:
        raise OpError(f"subject {subject.name!r} has no surface to look at")
    before = (scene.frame_current, scene.frame_subframe)
    if frame != scene.frame_current:
        scene.frame_set(frame)
    try:
        return _check(scene, frame, subject, args.get("picture", True))
    finally:
        if frame != before[0]:
            scene.frame_set(before[0], subframe=before[1])


def _check(scene, frame, subject, picture):
    deps = bpy.context.evaluated_depsgraph_get()
    cam = scene.camera
    warn = []
    drawn = [o for o in scene.objects if (o.type in SOLID or (o.type == "EMPTY" and o.instance_type == "COLLECTION")) and not o.hide_render and not made_by_parent(o)]
    shown = [o for o in drawn if o.type in SOLID and o.visible_get()]
    if subject and subject not in shown:
        warn.append(f"{subject.name} is hidden from renders")
    shown.sort(key=lambda o: (o != subject, -max(o.dimensions, default=0)))
    left_out = [(o.name, f"only the largest {MAX_OBJECTS} are measured") for o in shown[MAX_OBJECTS:]]
    left_out += [(o.name, "hidden in the viewport but on in renders") for o in drawn if o.type in SOLID and not o.visible_get()]
    census = Census(deps)
    evals, points, crowds = {}, {}, []
    for o in shown[:MAX_OBJECTS]:
        evals[o] = o.evaluated_get(deps)
        pts = _points(evals[o])
        if pts is not None:
            points[o] = pts
        at, direct = _copies(evals[o])
        if direct:
            crowds.append({"made_by": o.name, **_copies_row(scene, cam, at, census.object(o).copies)})
        elif pts is None:
            left_out.append((o.name, "it has no surface to measure"))
    for o in drawn:
        if o.type == "EMPTY":
            n = census.object(o).copies
            if n:
                crowds.append({"made_by": o.name, "instances": n, "checked": 0})
    solids = list(points)
    rows = []
    for o in solids:
        lo, hi = _bounds(points[o][0])
        row = {"name": o.name, "size_m": [round(b - a, 3) for a, b in zip(lo, hi)]}
        if cam:
            row.update(_look(scene, deps, cam, o, points[o][1], points[o][0]))
        low, under = _support(scene, deps, o, points[o][0])
        row["bottom_z"] = round(low, 3)
        if under and under[0] > GAP:
            row["gap_below_m"], row["above"] = round(under[0], 3), under[1]
        elif under and under[0] >= -GAP:
            row["rests_on"] = under[1]
        if not any(s.material for s in o.material_slots):
            row["material"] = "none"
        rows.append(row)
    if cam is None:
        warn.append("no camera: add one with set_camera")
    elif not rows and not crowds:
        warn.append("nothing to see: no visible objects with a surface")
    else:
        if not any(r.get("in_frame", 0) > 0 for r in rows + crowds) and all(c["checked"] for c in crowds):
            warn.append("no object is in the frame: aim the camera with set_camera")
        for o, r in zip(solids, rows):
            lo, hi = _bounds(points[o][0])
            if all(a < c < b for a, b, c in zip(lo, hi, cam.matrix_world.translation)) and min(r["size_m"]) > 0:
                warn.append(f"the camera is inside the bounds of {o.name}")
            if o == subject:
                if r["in_frame"] == 0:
                    warn.append(f"{o.name} is {r['where']}")
                elif r["in_frame"] < 0.9:
                    warn.append(f"{o.name} is cut off: {round(100 * r['in_frame'])}% of it is in the frame")
                if r.get("hidden", 0) > 0.3:
                    warn.append(f"{o.name} is {round(100 * r['hidden'])}% hidden behind {', '.join(r['hidden_by'])}")
                box = r.get("box_percent")
                if box and max(box[2] - box[0], box[3] - box[1]) < 10:
                    warn.append(f"{o.name} is tiny in the frame: move closer or use a longer lens")
    lamps = [o for o in scene.objects if o.type == "LIGHT" and not o.hide_render and o.data.energy > 0]
    if not lamps and not _world_light(scene) and not any(_emits(o) for o in solids):
        warn.append("nothing lights the scene: add_light, light_rig or world_sky")
    cuts = _cuts(solids, evals, points)
    out = {"frame": frame, "objects": rows, "cutting_into_each_other": cuts[:20], "lights": len(lamps)}
    if crowds:
        crowds.sort(key=lambda c: -c["instances"])
        out["copies"] = crowds[:NAMED]
        if len(crowds) > NAMED:
            out["copies_not_listed"] = len(crowds) - NAMED
    if left_out:
        every = len(solids) + len(left_out)
        out["not_measured"] = len(left_out)
        out["measured_share"] = round(len(solids) / every, 3)
        out["left_out"] = [{"name": n, "why": why} for n, why in left_out[:NAMED]]
        warn.append(f"{len(left_out)} of {every} objects were not measured, so nothing here speaks for them"
                    + ("; name one as subject to check it" if len(shown) > MAX_OBJECTS else ""))
    if cam:
        out["camera"] = {"name": cam.name, "location": [round(v, 3) for v in cam.matrix_world.translation],
                         "picture_size": [scene.render.resolution_x, scene.render.resolution_y]}
        if cam.data.type == "PERSP":
            out["camera"]["lens_mm"] = round(cam.data.lens, 1)
        if picture and (rows or crowds):
            p = out["picture"] = _picture(scene)
            if p["brightness"] < 0.04:
                warn.append("the picture is almost black: add or raise lights")
            elif p["blown_share"] > 0.25:
                warn.append(f"{round(100 * p['blown_share'])}% of the picture is pure white: lower the lights")
            if p["contrast"] < 0.02:
                warn.append("the picture is one flat tone: nothing stands out")
    out["warnings"] = warn
    return out


OPS = {"scene_check": op_scene_check}
