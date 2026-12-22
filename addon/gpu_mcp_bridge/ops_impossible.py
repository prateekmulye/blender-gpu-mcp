"""Impossible geometry as fixed operations: objects that cannot exist, shapes
that change in a mirror, four dimensions, a sphere turned inside out and
portals. The mathematics is in impossible_math.py; this file turns it into
meshes, keys and materials, and measures the result.

Same rules as ops.py: named functions, bounded arguments, no eval or exec, and
every check runs before the scene changes.
"""

import json
import math

import bpy
import mathutils
import numpy as np
from bpy_extras.object_utils import world_to_camera_view
from mathutils.bvhtree import BVHTree

from . import impossible_math as im
from . import ops
from .ops import OpError, _choice, _int, _name, _num, _obj, _scene, _vec

TAG = "bgmcp_impossible"
MAX_FRAMES = 1000
MAX_SAMPLES = 4_000_000  # frames x vertices kept as shape keys
MAX_VERTS = 200_000
KINDS = ("triangle", "square", "stairs", "path")
TONES = ([0.93, 0.62, 0.22], [0.16, 0.42, 0.62], [0.96, 0.93, 0.86])  # x, y and z faces


def _solve(fn, frame=None):
    """Run a solver and turn its refusal into a user-facing error."""
    try:
        return fn()
    except im.GeometryError as e:
        raise OpError(f"frame {frame}: {e}" if frame is not None else str(e)) from None


def _new_name(args, key="name"):
    n = _name(args, key)
    if n in bpy.data.objects:
        raise OpError(f"an object named {n!r} already exists")
    return n


def _frames(args, required=False):
    fr = args.get("frames")
    if fr is None:
        if required:
            sc = _scene()
            fr = [sc.frame_start, sc.frame_end]
        else:
            return None
    if not (isinstance(fr, list) and len(fr) == 2 and all(isinstance(x, int) and not isinstance(x, bool) for x in fr)
            and 0 <= fr[0] < fr[1] <= 1048574):
        raise OpError("frames must be [start, end] with end > start >= 0")
    if fr[1] - fr[0] + 1 > MAX_FRAMES:
        raise OpError(f"at most {MAX_FRAMES} frames")
    return fr


def _colors(args, key, default, n):
    v = args.get(key, default)
    if not isinstance(v, (list, tuple)) or len(v) != n:
        raise OpError(f"{key} must be a list of {n} colors")
    return [_vec({"c": c}, "c", None, 0, 1) for c in v]


def _camera():
    cam = _scene().camera
    if cam is None or cam.type != "CAMERA":
        raise OpError("the illusion is solved for the scene camera: call set_camera first")
    if cam.data.type not in ("PERSP", "ORTHO"):
        raise OpError("the camera must be perspective or orthographic")
    return cam


class _AtFrames:
    """Step through frames and come back to where the scene was."""

    def __enter__(self):
        sc = _scene()
        self.at = sc.frame_current, sc.frame_subframe
        return sc.frame_set

    def __exit__(self, *_):
        _scene().frame_set(self.at[0], subframe=self.at[1])


def _view(cam):
    """The evaluated camera as [mode, x, y, z]: an eye point or a direction."""
    mw = cam.evaluated_get(bpy.context.evaluated_depsgraph_get()).matrix_world
    if cam.data.type == "ORTHO":
        return ["ortho", *(-mw.col[2].to_3d().normalized())]
    return ["eye", *mw.translation]


def _as_view(v):
    return im.View(forward=v[1:]) if v[0] == "ortho" else im.View(eye=v[1:])


# ---------------------------------------------------------- building

def _mesh_object(name, verts, faces, location, face_slots=None, smooth=False):
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(map(float, v)) for v in verts], [], [tuple(int(i) for i in f) for f in faces])
    if face_slots is not None:
        me.polygons.foreach_set("material_index", np.asarray(face_slots, dtype=np.int32))
    me.polygons.foreach_set("use_smooth", np.full(len(me.polygons), smooth, dtype=bool))
    me.update()
    o = bpy.data.objects.new(name, me)
    o.location = location
    _scene().collection.objects.link(o)
    return o


def _keys_linear(idb):
    for fc in ops._fcurves(idb.animation_data):
        for kp in fc.keyframe_points:
            kp.interpolation = "LINEAR"


def _bake_shapes(o, start, shapes):
    """One shape key per frame. Between frames they blend, so motion blur works."""
    end = start + len(shapes) - 1
    o.shape_key_add(name="Basis", from_mix=False)
    for i, co in enumerate(shapes):
        f = start + i
        k = o.shape_key_add(name=f"f{f:04d}", from_mix=False)
        k.data.foreach_set("co", np.asarray(co, dtype=np.float32).ravel())
        for ff, val in ((f - 1, 0.0), (f, 1.0), (f + 1, 0.0)):
            if start <= ff <= end:
                k.value = val
                k.keyframe_insert("value", frame=ff)
    _keys_linear(o.data.shape_keys)


def _budget(verts, frames):
    if verts > MAX_VERTS:
        raise OpError(f"{verts:,} vertices; the limit is {MAX_VERTS:,}. Lower detail")
    if verts * frames > MAX_SAMPLES:
        raise OpError(f"{verts:,} vertices over {frames} frames is over the limit of {MAX_SAMPLES:,} samples. "
                      f"Use at most {MAX_SAMPLES // verts} frames or lower detail")


def _material(name):
    m = bpy.data.materials.new(name)
    try:
        if not m.use_nodes:
            m.use_nodes = True
    except AttributeError:
        pass
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    return m, nt, out


def _solid(name, color, flat):
    m, nt, out = _material(name)
    if flat:
        n = nt.nodes.new("ShaderNodeEmission")
        n.inputs["Color"].default_value = (*color, 1)
    else:
        n = nt.nodes.new("ShaderNodeBsdfPrincipled")
        n.inputs["Base Color"].default_value = (*color, 1)
        n.inputs["Roughness"].default_value = 0.6
    nt.links.new(n.outputs[0], out.inputs["Surface"])
    m.diffuse_color = (*color, 1)
    return m


def _two_sided(name, outside, inside):
    m, nt, out = _material(name)
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    mix = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(geo.outputs["Backfacing"], mix.inputs[0])
    for i, c in ((1, outside), (2, inside)):
        n = nt.nodes.new("ShaderNodeBsdfPrincipled")
        n.inputs["Base Color"].default_value = (*c, 1)
        n.inputs["Roughness"].default_value = 0.35
        nt.links.new(n.outputs[0], mix.inputs[i])
    nt.links.new(mix.outputs[0], out.inputs["Surface"])
    m.diffuse_color = (*outside, 1)
    return m


# ------------------------------------------------- impossible objects

def _loop(spec, view):
    """The solved loop for one camera position."""
    v, c = _as_view(view), spec["location"]
    if spec["kind"] == "stairs":
        return im.StairLoop(spec["steps"], spec["size"], spec["width"], spec["rise"], spec["depth"], c, v)
    return im.BeamLoop(spec["path"], spec["size"], spec["width"], c, v)


def _auto_path(kind, view, center):
    r = _as_view(view).ray(center)
    s = ["+" if x > 0 else "-" for x in r]
    flip = {"+": "-", "-": "+"}
    if kind == "triangle":
        return [s[0] + "x", s[1] + "y", s[2] + "z"]
    return [s[0] + "x", s[2] + "z", flip[s[0]] + "x", s[1] + "y"]


def _picture(lp, seam, n=72):
    """What the eye sees with the cut at `seam`: which part and which side, per ray."""
    verts, faces, axes, _ = lp.mesh(seam)
    per = 6 if lp.kind == "stairs" else 4
    label = [((seam + i // per) % lp.n) * 3 + axes[i] for i in range(len(faces))]
    if lp.kind == "beams":
        label[-2:] = [-2, -2]  # the cut faces: never visible when the cut is right
    tree = BVHTree.FromPolygons([tuple(v) for v in verts], faces)
    pts = lp.outline()
    mid = pts.mean(axis=0)
    f = lp.view.ray(mid)
    right = np.cross(f, [0, 0, 1.0]) if abs(f[2]) < 0.999 else np.array([1.0, 0, 0])
    right /= np.linalg.norm(right)
    up = np.cross(right, f)
    # The outline on the plane through the middle, facing the eye.
    if lp.view.eye is None:
        flat = pts - np.outer((pts - mid) @ f, f)
    else:
        d = pts - lp.view.eye
        flat = lp.view.eye + d * (((mid - lp.view.eye) @ f) / (d @ f))[:, None]
    a, b = (flat - mid) @ right, (flat - mid) @ up
    back = 10 * float(np.linalg.norm(pts - mid, axis=1).max()) + 10
    out = np.full((n, n), -1)
    # Off-centre sampling keeps rays away from exact edges.
    for i, x in enumerate(np.linspace(a.min(), a.max(), n) + 1.7e-4 * np.ptp(a)):
        for j, y in enumerate(np.linspace(b.min(), b.max(), n) + 2.3e-4 * np.ptp(b)):
            p = mid + right * x + up * y
            hit = tree.ray_cast(mathutils.Vector(lp.view.origin(p, back)), mathutils.Vector(lp.view.ray(p)))
            if hit[2] is not None:
                out[i, j] = label[hit[2]]
    return out


def _mismatch(a, b):
    seen = (a != -1) | (b != -1)
    return float((a != b)[seen].mean()) if seen.any() else 1.0


def _pick_seams(loops, frames, want=None):
    """Two places for the cut that work in every frame, and how much the picture differs between them."""
    common = [i for i in loops[0].seams() if all(i in lp.seams() for lp in loops[1:])]
    if len(common) < 2:
        raise OpError("no place to hide the join works for every camera position; use fewer frames, thinner beams or a "
                      "camera that sees all three axes")
    if want is not None and want not in common:
        raise OpError(f"the join cannot hide in part {want + 1} for this camera; these parts work: {sorted(i + 1 for i in common)}")
    n = loops[0].n

    def apart(i, j):
        return min((i - j) % n, (j - i) % n)

    probe = [0] if len(loops) == 1 else [0, len(loops) - 1]
    best = None
    pictures = {}

    def look(s, k):
        if (s, k) not in pictures:
            pictures[s, k] = _picture(loops[k], s)
        return pictures[s, k]

    first = common[0] if want is None else want
    for second in sorted((i for i in common if i != first), key=lambda j: -apart(first, j))[:4]:
        m = max(_mismatch(look(first, k), look(second, k)) for k in probe)
        if best is None or m < best[2] - 1e-9:
            best = (first, second, m)
        if m == 0:
            break
    if best[2] > 0.02:
        raise OpError(f"the parts of this object overlap on screen in a way no viewer would accept ({best[2]:.0%} of it "
                      "changes with the join). Use thinner beams, another path or another camera angle")
    return best


def _companion(name, suffix):
    """A name for an object that goes with another; never the same name, however long that is."""
    out = name[: 63 - len(suffix)] + suffix
    return out if out != name else name[: 62 - len(suffix)] + suffix  # a full-length name that ends in the suffix


def _spec_of(o):
    raw = o.get(TAG)
    if not isinstance(raw, str):
        raise OpError(f"{o.name} was not made by impossible_object or ambiguous_object")
    try:
        return json.loads(raw)
    except ValueError:
        raise OpError(f"{o.name} has damaged illusion data; build it again") from None


def _build_loop(name, spec, loops, seam, mats):
    loc = np.array(spec["location"])
    verts, faces, axes, _ = loops[0].mesh(seam)
    o = _mesh_object(name, verts - loc, faces, spec["location"], axes)
    for m in mats:
        o.data.materials.append(m)
    if spec["frames"]:
        _bake_shapes(o, spec["frames"][0], [lp.mesh(seam)[0] - loc for lp in loops])
    return o


def op_impossible_object(args):
    name = _new_name(args)
    kind = _choice(args, "kind", "triangle", KINDS)
    cam = _camera()
    size = _num(args, "size", 2.0, 0.01, 1000)
    loc = _vec(args, "location", [0, 0, 0])
    frames = _frames(args)
    flat = _choice(args, "shading", "flat", ("flat", "lit")) == "flat"
    colors = _colors(args, "colors", TONES, 3)
    spec = {"type": "loop", "kind": kind, "size": size, "location": loc, "frames": frames}
    if kind == "stairs":
        steps = args.get("steps", [2, 3, 2, 3])
        if not isinstance(steps, list) or len(steps) != 4 or any(
                not isinstance(x, int) or isinstance(x, bool) or not 0 <= x <= 32 for x in steps):
            raise OpError("steps must be four whole numbers from 0 to 32 (steps between the corners, side by side)")
        spec["steps"] = steps
        spec["width"] = _num(args, "width", size * 0.24, size * 0.02, size * 0.45)
        spec["rise"] = _num(args, "rise", size * 0.045, size * 0.002, size * 0.3)
        spec["depth"] = _num(args, "depth", size * 0.4, spec["rise"], size * 10)
    else:
        spec["width"] = _num(args, "width", size * 0.2, size * 0.005, size * 0.4)
    if kind == "path":
        path = args.get("path")
        if not isinstance(path, list) or not 3 <= len(path) <= 24:
            raise OpError("path needs 3 to 24 directions such as \"+x\"")
        spec["path"] = path
    elif "path" in args:
        raise OpError("path goes with kind path")
    views = []
    with _AtFrames() as at:
        for f in range(frames[0], frames[1] + 1) if frames else [None]:
            if f is not None:
                at(f)
            views.append(_view(cam))
    if kind in ("triangle", "square"):
        spec["path"] = _auto_path(kind, views[0], loc)
    spec["views"] = [[v[0], *(round(x, 9) for x in v[1:])] for v in views]
    loops = [_solve(lambda v=v: _loop(spec, v), frames[0] + i if frames else None) for i, v in enumerate(spec["views"])]
    if "join" in args:
        _int(args, "join", 1, 1, loops[0].n)
    seam, other, differ = _pick_seams(loops, frames, args["join"] - 1 if "join" in args else None)
    _budget(len(loops[0].mesh(seam)[0]), len(loops))
    spec["seams"] = [seam, other]
    mats = [_solid(f"{name} {a}"[:63], c, flat) for a, c in zip("xyz", colors)]
    o = _build_loop(name, spec, loops, seam, mats)
    o[TAG] = json.dumps(spec)
    lp = loops[0]
    out = {"name": o.name, "kind": kind, "vertices": len(o.data.vertices),
           "real_gap_m": round(lp.turn.gap, 4), "picture_changes_with_join": round(differ, 5),
           "solved_frames": len(loops), "join_in_part": seam + 1}
    if lp.kind == "beams":
        out["path"] = spec["path"]
        out["beam_lengths_m"] = [round(float(x), 4) for x in lp.lengths]
    else:
        out["steps_per_lap"] = lp.n
        out["climb_per_lap_m"] = round(float(lp.cell(lp.n)[0][2] - lp.cell(0)[0][2]), 4)
    out["note"] = ("keep the camera where it is (zoom and pan are free)" if not frames else
                   f"follows the camera over frames {frames[0]}-{frames[1]}; build again if the camera move changes") + \
        ". Verify with impossible_check after changes"
    return out


def op_impossible_travel(args):
    o = _obj(_name(args, "object"))
    actor = _obj(_name(args, "actor"))
    spec = _spec_of(o)
    if spec.get("type") != "loop":
        raise OpError(f"{o.name} is not a loop from impossible_object")
    if actor == o or actor.type != "MESH":
        raise OpError("actor must be another mesh object")
    if actor.parent is not None:
        raise OpError("actor must not have a parent")
    frames = _frames(args, required=True)
    laps = _int(args, "laps", 1, -100, 100)
    if laps == 0:
        raise OpError("laps must not be 0")
    offset = _num(args, "start", 0.0, 0, 1)
    twin_name = _companion(o.name, " B")
    if twin_name in bpy.data.objects:
        raise OpError(f"{o.name} already carries an actor (object {twin_name!r} exists)")
    _unmoved(o, spec)
    ad = actor.animation_data
    if ad and (any(fc.data_path in ("location", "scale") for fc in [*ops._fcurves(ad), *ad.drivers]) or len(ad.nla_tracks)):
        raise OpError(f"{actor.name} already has location or scale animation (or NLA strips), which this would replace; use a copy of it")
    total = frames[1] - frames[0] + 1
    if spec["frames"]:
        a, b = spec["frames"]
        if frames[0] < a or frames[1] > b:
            raise OpError(f"{o.name} is solved for frames {a}-{b}; keep the travel inside them")
        loops = [_loop(spec, spec["views"][f - a]) for f in range(frames[0], frames[1] + 1)]
    else:
        loops = [_loop(spec, spec["views"][0])] * total
    s1, s2 = spec["seams"]
    n = loops[0].n
    stairs = loops[0].kind == "stairs"
    base = np.array(actor.scale)
    turned = actor.matrix_basis.to_3x3()  # rotation and scale
    low = min((turned @ mathutils.Vector(c)).z for c in actor.bound_box) if stairs else 0.0
    # The picture does not depend on where the join is, so the join can stay away from
    # the actor: two copies with different joins, and only one shown at a time.
    keys, shown, tight = [], [], []
    radius = 0.5 * max(actor.dimensions)
    ends = {}

    def place(lp, seam, f):
        """The actor in the copy cut at `seam`, and its distance to either end of the cut."""
        if (id(lp), seam) not in ends:
            ends[id(lp), seam] = [x.mean(axis=0) for x in lp.mesh(seam)[3]]
        p, s = lp.path(f, seam)
        return p, s, min(float(np.linalg.norm(p - x)) for x in ends[id(lp), seam])

    for i, lp in enumerate(loops):
        g = offset + laps * i / total
        one, two = place(lp, s1, g % 1.0), place(lp, s2, (g + (s1 - s2) / n) % 1.0)
        use_a = one[2] >= two[2]
        p, s, room = one if use_a else two
        if not stairs and room < radius * s:
            tight.append(frames[0] + i)
        keys.append((p - np.array([0, 0, low * s]), base * s))
        shown.append(use_a)
    mats = [m for m in o.data.materials]
    all_loops = [_loop(spec, v) for v in spec["views"]]
    twin = _build_loop(twin_name, spec, all_loops, s2, mats)
    twin["bgmcp_twin_of"] = o.name
    if ad and ad.action and ad.action.users > 1:
        ad.action = ad.action.copy()  # other objects keep theirs as it is
    for i, (p, s) in enumerate(keys):
        f = frames[0] + i
        actor.location, actor.scale = p, s
        actor.keyframe_insert("location", frame=f)
        actor.keyframe_insert("scale", frame=f)
        if i == 0 or shown[i] != shown[i - 1]:
            for obj, hide in ((o, not shown[i]), (twin, shown[i])):
                obj.hide_render = obj.hide_viewport = hide
                obj.keyframe_insert("hide_render", frame=f)
                obj.keyframe_insert("hide_viewport", frame=f)
    jumps = {frames[0] + i for i in range(1, len(shown)) if shown[i] != shown[i - 1]}
    for fc in ops._fcurves(actor.animation_data):
        if fc.data_path not in ("location", "scale"):
            continue
        for kp in fc.keyframe_points:  # never blend across a jump between copies
            kp.interpolation = "CONSTANT" if round(kp.co.x) + 1 in jumps else "LINEAR"
    _scene().frame_set(_scene().frame_current)
    first, last = keys[0][0], keys[-1][0]
    out = {"actor": actor.name, "object": o.name, "twin": twin.name, "frames": frames, "laps": laps,
           "join_switches": len(jumps), "always_climbs": stairs and laps > 0, "loops_seamlessly": not spec["frames"],
           "first": [round(float(x), 4) for x in first], "last": [round(float(x), 4) for x in last]}
    if tight:
        out["note"] = (f"{actor.name} is wide for this loop: it touches a join on {len(tight)} frames (first {tight[0]}). "
                       "Use a smaller actor or longer beams")
    return out


def _unmoved(o, spec):
    want = mathutils.Matrix.Translation(spec["location"])
    mw = o.evaluated_get(bpy.context.evaluated_depsgraph_get()).matrix_world
    if max(abs(mw[i][j] - want[i][j]) for i in range(4) for j in range(4)) > 1e-4:
        raise OpError(f"{o.name} was moved, rotated or scaled after it was solved; build it again at the new location")


def _off_outline(pts, line):
    """The largest distance of the points from a closed line, in the picture."""
    a, d = line, np.roll(line, -1, axis=0) - line
    t = ((pts[:, None] - a) * d).sum(axis=2) / np.maximum((d * d).sum(axis=1), 1e-12)
    near = a + np.clip(t, 0, 1)[..., None] * d
    return float(np.linalg.norm(pts[:, None] - near, axis=2).min(axis=1).max())


def _world_verts(o):
    """The vertices as they are now, with shape keys, edits and modifiers, and the number of faces."""
    ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    me = ev.to_mesh()
    v = np.empty(len(me.vertices) * 3, dtype=np.float32)
    me.vertices.foreach_get("co", v)
    faces = len(me.polygons)
    ev.to_mesh_clear()
    mw = np.array(ev.matrix_world)
    return v.reshape(-1, 3).astype(float) @ mw[:3, :3].T + mw[:3, 3], faces


def _bent(sc, cam, o, want, faces, size):
    """How far the mesh that is really there is from the solved one, in pixels, and its vertices."""
    have, count = _world_verts(o)
    if len(want) != len(have) or count != faces:
        raise _changed(o)
    off = np.linalg.norm(want - have, axis=1) > 1e-5 * size
    if not off.any():
        return 0.0, have
    return float(np.linalg.norm(_pixels(sc, cam, want[off]) - _pixels(sc, cam, have[off]), axis=1).max()), have


def _changed(o):
    return OpError(f"the mesh of {o.name} was changed after it was solved, so the illusion cannot be measured; build it again")


def _pixels(sc, cam, pts):
    w = sc.render.resolution_x * sc.render.resolution_percentage / 100
    h = sc.render.resolution_y * sc.render.resolution_percentage / 100
    out = []
    for p in pts:
        c = world_to_camera_view(sc, cam, mathutils.Vector(p))
        out.append((c.x * w, c.y * h))
    return np.array(out)


def op_impossible_check(args):
    o = _obj(_name(args, "object"))
    spec = _spec_of(o)
    cam = _camera()
    sc = _scene()
    limit = _num(args, "max_px", 0.5, 0.001, 100)
    frames = _frames(args) or spec.get("frames")
    todo = list(range(frames[0], frames[1] + 1)) if frames else [sc.frame_current]
    worst, at_frame, pictures = 0.0, todo[0], []
    notes = []
    if cam.data.dof.use_dof:
        notes.append("depth of field is on: the two ends of the join blur differently. Turn it off (camera_lens dof false)")
    if spec["type"] == "loop":
        _unmoved(o, spec)
        probe = set(todo[:: max(1, len(todo) // 3)])
        twin = next((x for x in sc.objects if x.get("bgmcp_twin_of") == o.name), None)
        unseen = 0
        with _AtFrames() as at:
            for f in todo:
                at(f)
                i = min(max(f - spec["frames"][0], 0), len(spec["views"]) - 1) if spec["frames"] else 0
                lp = _loop(spec, spec["views"][i])
                near, far = lp.mesh(spec["seams"][0])[3]
                e = float(np.linalg.norm(_pixels(sc, cam, near) - _pixels(sc, cam, far), axis=1).max())
                # The solution holds; now the mesh that is really there. While something travels
                # the loop, that is one copy or the other.
                real, seam = (twin, spec["seams"][1]) if twin and o.hide_viewport else (o, spec["seams"][0])
                if real.hide_viewport:
                    unseen += 1
                else:
                    want, faces = lp.mesh(seam)[:2]
                    e = max(e, _bent(sc, cam, real, want, len(faces), spec["size"])[0])
                if e > worst:
                    worst, at_frame = e, f
                if f in probe:
                    pictures.append(_mismatch(_picture(lp, spec["seams"][0]), _picture(lp, spec["seams"][1])))
        if unseen:
            notes.append(f"{o.name} is hidden on {unseen} of these frames, so its mesh was not measured there")
        gap = lp.turn.gap
        lit = any(n.type != "EMISSION" for m in o.data.materials if m for n in m.node_tree.nodes if n.type.startswith(("BSDF", "EMISSION")))
        if lit:
            notes.append("lit shading: shadows and nearby lights can show the join. Use a sun or world light without shadows, or shading flat")
        notes.append(f"depth maps show the real {gap:.2f} m gap: guide AI video models with frames and normals, not depth or the edges drawn from it")
        out = {"object": o.name, "real_gap_m": round(gap, 4), "picture_changes_with_join": round(max(pictures), 5)}
    else:
        eyes = [np.array(e) for e in spec["eyes"]]
        with _AtFrames() as at:
            rim, *targets = _rim(spec)
            solid, keep = _tube(spec, rim)
            n, seen = int(keep.sum()), []
            for f in todo:
                at(f)
                v = _view(cam)
                pos = np.array(v[1:]) if v[0] == "eye" else np.array(spec["center"]) - np.array(v[1:]) * 1e4
                which = int(np.linalg.norm(pos - eyes[1]) < np.linalg.norm(pos - eyes[0]))
                # The whole solid has to be as it was made, wherever it is now, and its rim on the outline.
                mw = np.array(o.evaluated_get(bpy.context.evaluated_depsgraph_get()).matrix_world)
                bent, have = _bent(sc, cam, o, solid @ mw[:3, :3].T + mw[:3, 3], 4 * n, spec["radius"] * 2)
                target = targets[which][keep] + np.array(spec["center"])
                e = max(bent, _off_outline(_pixels(sc, cam, have[:n]), _pixels(sc, cam, target)))
                if e > worst:
                    worst, at_frame = e, f
                if spec["shapes"][which] not in seen:
                    seen.append(spec["shapes"][which])
        out = {"object": o.name, "seen_from_camera": " then ".join(seen)}
    ok = worst <= limit and (not pictures or max(pictures) <= 0.02)
    out.update(verdict="holds" if ok else "broken", worst_error_px=round(worst, 4), worst_frame=at_frame,
               frames_checked=len(todo))
    if not ok:
        notes.insert(0, "the camera or the object is not as it was solved; delete the object and build it again"
                     + (" with frames covering the move" if spec["type"] == "loop" else ""))
    out["notes"] = notes
    return out


# -------------------------------------------------- ambiguous objects

def _outline(args, key, pts_key, default):
    pts = args.get(pts_key)
    if pts is None:
        shape = _choice(args, key, default, im.SHAPES)
        return shape, im._shape_poly(shape)
    if key in args:
        raise OpError(f"give {key} or {pts_key}, not both")
    if not isinstance(pts, list) or not 3 <= len(pts) <= 512:
        raise OpError(f"{pts_key} needs 3 to 512 points")
    return "custom", np.array([_vec({"p": p}, "p", None, -1e4, 1e4, n=2) for p in pts])


def _rotated(poly, a):
    c, s = math.cos(a), math.sin(a)
    return poly @ np.array([[c, s], [-s, c]])


def _rim(spec, inset=0.0):
    c = np.array(spec["center"])
    return im.ambiguous_rim(np.array(spec["polys"][0]), np.array(spec["polys"][1]), spec["radius"],
                            np.array(spec["eyes"][0]) - c, np.array(spec["eyes"][1]) - c, spec["samples"], inset)


def _distinct(rim, size):
    """Rim points that are not on top of the one before."""
    return np.linalg.norm(rim - np.roll(rim, 1, axis=0), axis=1) > size * 1e-6


def _tube(spec, rim):
    """The vertices of the solid under a rim, as four rings, and which rim points it uses."""
    keep = _distinct(rim, spec["radius"] * 2)
    inner = _rim(spec, spec["wall"] / spec["radius"])[0]
    drop = np.array([0, 0, spec["height"]])
    return np.vstack([rim[keep], inner[keep], inner[keep] - drop, rim[keep] - drop]), keep


def op_ambiguous_object(args):
    name = _new_name(args)
    front, pa = _outline(args, "shape", "shape_points", "circle")
    back, pb = _outline(args, "second_shape", "second_points", "square")
    size = _num(args, "size", 2.0, 0.01, 1000)
    height = _num(args, "height", size * 0.6, size * 0.01, size * 10)
    wall = _num(args, "thickness", size * 0.03, size * 0.002, size * 0.2)
    loc = _vec(args, "location", [0, 0, 0])
    color = _vec(args, "color", [0.85, 0.35, 0.2], 0, 1)
    azimuth = args.get("second_azimuth_deg")
    if azimuth is not None:
        azimuth = _num(args, "second_azimuth_deg", None, 20, 340)
        if "mirror_distance" in args:
            raise OpError("give mirror_distance or second_azimuth_deg, not both")
    reach = _num(args, "mirror_distance", size * 1.0, size * 0.55, size * 100)
    mname = _companion(name, " Mirror")
    if azimuth is None and mname in bpy.data.objects:
        raise OpError(f"an object named {mname!r} already exists")
    v = _view(_camera())
    center = np.array(loc)
    # The rim floats around a level plane. Its height above the base depends on how far
    # it dips, which depends on the plane: a few rounds settle it.
    plane = height
    for _ in range(12):
        c = center + [0, 0, plane]
        eye = np.array(v[1:]) if v[0] == "eye" else c - np.array(v[1:]) * 1e4
        flat = (c - eye) * [1, 1, 0]
        if np.linalg.norm(flat) < 1e-3 * np.linalg.norm(c - eye) or eye[2] - c[2] < 0.15 * np.linalg.norm(c - eye):
            raise OpError("place the camera 15 to 80 degrees above the object, looking down at it")
        away = flat / np.linalg.norm(flat)
        if azimuth is None:
            eye2 = eye + away * 2 * float((c + away * reach - eye) @ away)
        else:
            ca, sa = math.cos(math.radians(azimuth)), math.sin(math.radians(azimuth))
            x, y, z = eye - c
            eye2 = np.array([c[0] + ca * x - sa * y, c[1] + sa * x + ca * y, eye[2]])
        along = (eye2 - eye) / np.linalg.norm(eye2 - eye)
        turn = math.atan2(float(away[0] * along[1] - away[1] * along[0]), float(away @ along))
        # Shapes are given as each viewer sees them, "up" being away from that viewer.
        poly1 = _rotated(pa, -turn)
        if azimuth is None:
            poly2 = pb * [1, -1]
        else:
            away2 = (c - eye2) * [1, 1, 0]
            away2 = away2 / np.linalg.norm(away2)
            poly2 = _rotated(pb, -math.atan2(float(away2[0] * along[1] - away2[1] * along[0]), float(away2 @ along)))
        spec = {"type": "ambiguous", "shapes": [front, back], "radius": size / 2, "samples": 96, "wall": wall, "height": height,
                "polys": [poly1.tolist(), poly2.tolist()], "center": c.tolist(), "eyes": [eye.tolist(), eye2.tolist()]}
        rim, ta, tb = _solve(lambda: _rim(spec))
        want = height - float(rim[:, 2].min())
        if abs(want - plane) < 1e-9:
            break
        plane = want
    verts, keep = _solve(lambda: _tube(spec, rim))
    relief = float(np.ptp(rim[:, 2]))
    n = int(keep.sum())
    faces = [(r * n + j, r * n + (j + 1) % n, ((r + 1) % 4) * n + (j + 1) % n, ((r + 1) % 4) * n + j)
             for r in range(4) for j in range(n)]
    o = _mesh_object(name, verts, faces, c.tolist())
    if im.signed_volume(verts, faces) < 0:
        o.data.flip_normals()
    o.data.materials.append(_solid(f"{name} mat"[:63], color, False))
    o[TAG] = json.dumps(spec)
    out = {"name": o.name, "from_camera": front, "relief_m": round(relief, 4), "vertices": len(verts)}
    if azimuth is None:
        out["in_mirror"] = back
        half = size * 1.3
        tall = plane + relief + size * 0.9
        right = np.array([away[1], -away[0], 0.0])
        at = center + away * reach
        q = [at - right * half, at + right * half, at + right * half + [0, 0, tall], at - right * half + [0, 0, tall]]
        mir = _mesh_object(mname, np.array(q) - center, [(0, 1, 2, 3)], loc)
        m, nt, mo = _material(mname)
        g = nt.nodes.new("ShaderNodeBsdfAnisotropic")
        g.inputs["Roughness"].default_value = 0.0
        g.inputs["Color"].default_value = (0.92, 0.94, 0.95, 1)
        nt.links.new(g.outputs[0], mo.inputs["Surface"])
        mir.data.materials.append(m)
        out["mirror"] = mir.name
        out["note"] = "render with cycles so the mirror reflects; turn the object 180 degrees about z and the two shapes very nearly swap"
    else:
        out["from_second_view"] = back
        out["second_camera"] = [round(float(x), 4) for x in eye2]
    ec = np.array(spec["eyes"]) - c
    out["shape_error_deg"] = round(math.degrees(max(im.view_error(rim, ta, ec[0]), im.view_error(rim, tb, ec[1]))), 7)
    return out


# ------------------------------------------------------ four dimensions

def _ico(level):
    t = (1 + math.sqrt(5)) / 2
    v = np.array([(-1, t, 0), (1, t, 0), (-1, -t, 0), (1, -t, 0), (0, -1, t), (0, 1, t), (0, -1, -t), (0, 1, -t),
                  (t, 0, -1), (t, 0, 1), (-t, 0, -1), (-t, 0, 1)], float)
    f = [(0, 11, 5), (0, 5, 1), (0, 1, 7), (0, 7, 10), (0, 10, 11), (1, 5, 9), (5, 11, 4), (11, 10, 2), (10, 7, 6),
         (7, 1, 8), (3, 9, 4), (3, 4, 2), (3, 2, 6), (3, 6, 8), (3, 8, 9), (4, 9, 5), (2, 4, 11), (6, 2, 10), (8, 6, 7), (9, 8, 1)]
    for _ in range(level):
        v, mid, nf = list(v), {}, []

        def half(a, b):
            k = (min(a, b), max(a, b))
            if k not in mid:
                mid[k] = len(v)
                v.append((v[a] + v[b]) / 2)
            return mid[k]
        for a, b, c in f:
            x, y, z = half(a, b), half(b, c), half(c, a)
            nf += [(a, x, z), (b, y, x), (c, z, y), (x, y, z)]
        v, f = np.array(v), nf
    return v / np.linalg.norm(v, axis=1)[:, None], f


def _hue(h):
    c = mathutils.Color()
    c.hsv = (h % 1.0, 0.75, 0.95)
    return c.from_srgb_to_scene_linear()[:]


def op_hyper_object(args):
    name = _new_name(args)
    kind = _choice(args, "kind", "tesseract", im.POLYTOPES + ("hopf",))
    size = _num(args, "size", 2.0, 0.01, 1000)
    loc = _vec(args, "location", [0, 0, 0])
    thick = _num(args, "thickness", 0.03, 0.001, 0.3)
    eye_w = _num(args, "eye_w", 1.6 if kind != "hopf" else 1.25, 1.05, 100)
    txw, tyz = _num(args, "turns_xw", 1.0, -100, 100), _num(args, "turns_yz", 0.0, -100, 100)
    frames = _frames(args)
    curved = bool(args.get("curved", False))
    total = frames[1] - frames[0] + 1 if frames else 1
    small = kind in ("5-cell", "tesseract", "16-cell", "24-cell")
    joints = None
    if kind == "hopf":
        rings = _int(args, "rings", 3, 1, 8)
        per = _int(args, "fibers", 12, 2, 48)
        lines, lat = im.hopf_fibers(rings, per, 48)
        sides, closed = 6, True
        cloud = lines.reshape(-1, 4)
        hue = [(i % per) / per for i in range(len(lines))]
        edge = None
    else:
        if "rings" in args or "fibers" in args:
            raise OpError("rings and fibers go with kind hopf")
        v, e, edge = im.polytope(kind)
        w = np.linspace(0, 1, (9 if small else 5) if curved else 2)
        lines = v[e[:, 0]][:, None] * (1 - w)[None, :, None] + v[e[:, 1]][:, None] * w[None, :, None]
        if curved:  # great arcs on the 3-sphere
            lines /= np.linalg.norm(lines, axis=2)[..., None]
        sides, closed = (8 if small else 5), False
        cloud = v
        joints = _ico(2 if small and total <= 400 else (1 if small else 0))
        # How far the middle of an edge is from the y-z plane. Quarter turns keep it, so the colors loop with the shape.
        mid = lines.mean(axis=1)
        away = mid[:, 0] ** 2 + mid[:, 3] ** 2
        hue = 0.55 + 0.35 * away / away.max()
    m, k, _ = lines.shape
    count = m * k * sides + (len(cloud) * len(joints[0]) if joints else 0)
    _budget(count, total)

    def shape(i, last):
        r = im.rotation4(2 * math.pi * txw * i / total, 2 * math.pi * tyz * i / total)
        p, s = im.project4(lines @ r.T, eye_w)
        pts, nor = im.tubes(p * size / 2, s * thick * size / 2, sides, closed, last)
        if joints:
            c, cs = im.project4(cloud @ r.T, eye_w)
            balls = c[:, None] * size / 2 + joints[0][None] * (cs * thick * size / 2 * 1.6)[:, None, None]
            pts = np.vstack([pts, balls.reshape(-1, 3)])
        return pts, nor

    faces = im.tube_faces(m, k, sides, closed)
    if joints:
        off = m * k * sides
        for i in range(len(cloud)):
            b = off + i * len(joints[0])
            faces += [(a + b, c + b, d + b) for a, c, d in joints[1]]
    shapes, last = [], None
    for i in range(total):
        pts, last = shape(i, last)
        shapes.append(pts)
    whole = im.rotation4(2 * math.pi * txw, 2 * math.pi * tyz).T
    if kind == "hopf":  # each circle has its own color, so it must land on itself
        back = max(im.loop_error(x, x @ whole) for x in lines)
    else:
        back = im.loop_error(cloud, cloud @ whole)
    o = _mesh_object(name, shapes[0], faces, loc, smooth=True)
    col = np.ones((count, 4), dtype=np.float32)
    tone = np.array([_hue(h) for h in hue])
    col[: m * k * sides, :3] = np.repeat(tone, k * sides, axis=0)
    if joints:
        col[m * k * sides:, :3] = 0.9
    ca = o.data.color_attributes.new("Color", "FLOAT_COLOR", "POINT")
    ca.data.foreach_set("color", col.ravel())
    mat, nt, mo = _material(f"{name} mat"[:63])
    bs = nt.nodes.new("ShaderNodeBsdfPrincipled")
    at = nt.nodes.new("ShaderNodeVertexColor")
    at.layer_name = "Color"
    bs.inputs["Roughness"].default_value = 0.3
    bs.inputs["Emission Strength"].default_value = _num(args, "glow", 0.25, 0, 100)
    nt.links.new(at.outputs["Color"], bs.inputs["Base Color"])
    nt.links.new(at.outputs["Color"], bs.inputs["Emission Color"])
    nt.links.new(bs.outputs[0], mo.inputs["Surface"])
    o.data.materials.append(mat)
    if frames:
        _bake_shapes(o, frames[0], shapes)
    out = {"name": o.name, "kind": kind, "vertices": count, "frames": frames}
    if edge is not None:
        out.update(points_4d=len(cloud), edges_4d=m, edge_length_4d=round(edge, 6))
    else:
        out["fibers"] = m
    if frames:
        out.update(loops_seamlessly=back < 1e-6, loop_error=round(back, 6))
        if back >= 1e-6:
            out["note"] = "the last frame does not lead back to the first: use whole turns" + \
                (" (quarter turns also loop for this shape)" if kind in ("tesseract", "16-cell", "24-cell") else "")
    return out


# ------------------------------------------------------- surface morphs

def op_surface_morph(args):
    name = _new_name(args)
    kind = _choice(args, "kind", "sphere_eversion", ("sphere_eversion", "catenoid_helicoid"))
    size = _num(args, "size", 2.0, 0.01, 1000)
    loc = _vec(args, "location", [0, 0, 0])
    frames = _frames(args, required=True)
    rows = _int(args, "detail", 48, 16, 160)
    bands = _int(args, "windows", 0, 0, 24)
    outside = _vec(args, "outside_color", [0.95, 0.5, 0.12], 0, 1)
    inside = _vec(args, "inside_color", [0.1, 0.3, 0.75], 0, 1)
    there_and_back = bool(args.get("loop", False))
    total = frames[1] - frames[0] + 1

    def progress(i):
        u = i / total if there_and_back else i / (total - 1)
        return (1 - abs(2 * u - 1)) if there_and_back else u

    out = {"name": name, "kind": kind, "frames": frames}
    if kind == "sphere_eversion":
        cols = 2 * rows
        if bands:
            cols = max(2, round(cols / (2 * bands))) * 2 * bands
        _budget(rows * cols + 2, total)
        whole = im.sphere_faces(rows, cols)
        faces = whole
        if bands:
            w = cols // (2 * bands)
            body = [f for f in whole if len(f) == 4]
            faces = [f for i, f in enumerate(body) if (i % cols) // w % 2 == 0 or not rows * 0.12 < i // cols < rows * 0.88]
            faces += [f for f in whole if len(f) == 3]
        seen = np.unique(np.fromiter((i for f in faces for i in f), dtype=np.int64))
        shapes, crease, vol = [], math.inf, []
        for i in range(total):
            v, area = im.eversion_frame(progress(i), rows, cols)
            # It swells and drifts while it turns: hold the part that shows still, at one size.
            v = v - (v[seen].max(axis=0) + v[seen].min(axis=0)) / 2
            r = float(np.linalg.norm(v[seen], axis=1).max())
            v = v / r * size / 2
            crease = min(crease, float(area.min() / r ** 2))
            shapes.append(v)
            if i in (0, total // 2 if there_and_back else total - 1):
                vol.append(im.signed_volume(v, whole))
        if not all(np.isfinite(s).all() for s in shapes) or crease <= 0:
            raise OpError("the surface broke down at this detail; try another detail value")
        if vol[0] < 0:
            faces = [tuple(reversed(f)) for f in faces]
            vol = [-x for x in vol]
        out.update(volume_start=round(vol[0], 4), volume_end=round(vol[1], 4), turned_inside_out=vol[0] * vol[1] < 0,
                   least_stretch=round(crease, 5), crease_free=True)
        out["proof"] = "signed volume changes sign while the surface element never reaches 0 (no crease, no tear)"
    else:
        if bands:
            raise OpError("windows goes with sphere_eversion")
        cols = 3 * rows
        _budget(rows * (cols + 1), total)
        u, v = np.meshgrid(np.linspace(-math.pi, math.pi, cols + 1), np.linspace(-1.1, 1.1, rows), indexing="ij")
        faces = [(i * rows + j, (i + 1) * rows + j, (i + 1) * rows + j + 1, i * rows + j + 1)
                 for i in range(cols) for j in range(rows - 1)]
        shapes, lengths = [], []
        for i in range(total):
            p = im.helicatenoid(u, v, im._ease(progress(i)) * math.pi / 2)
            d1 = np.linalg.norm(np.diff(p, axis=0), axis=2)
            d2 = np.linalg.norm(np.diff(p, axis=1), axis=2)
            lengths.append(np.r_[d1.ravel(), d2.ravel()])
            shapes.append(p.reshape(-1, 3) * size / 2 / math.pi)
        stretch = max(float(np.abs(x / lengths[0] - 1).max()) for x in lengths)
        out.update(largest_stretch=round(stretch, 6))
        out["proof"] = "every edge of the mesh keeps its length while the surface bends"
    o = _mesh_object(name, shapes[0], faces, loc, smooth=True)
    o.data.materials.append(_two_sided(f"{name} mat"[:63], outside, inside))
    _bake_shapes(o, frames[0], shapes)
    out.update(vertices=len(o.data.vertices), loops_seamlessly=there_and_back)
    return out


# --------------------------------------------------------------- portals

PORTAL = "bgmcp_portal"


def _frame_at(loc, facing):
    """A frame at loc whose z points along facing and whose y points up."""
    z = mathutils.Vector(facing)
    if z.length < 1e-6:
        raise OpError("a facing direction must not be zero")
    z.normalize()
    up = mathutils.Vector((0, 0, 1)) if abs(z.z) < 0.999 else mathutils.Vector((0, 1, 0))
    x = up.cross(z).normalized()
    m = mathutils.Matrix((x, z.cross(x), z)).transposed().to_4x4()
    m.translation = loc
    return m


def _portal_material(name, mat):
    """Sends a ray that hits the front of one portal out of the other: position and direction by `mat`."""
    m, nt, out = _material(name)
    nodes, link = nt.nodes, nt.links.new
    geo = nodes.new("ShaderNodeNewGeometry")
    port = nodes.new("ShaderNodeBsdfRayPortal")
    turn = mat.to_3x3().normalized()

    def times(src, rows, add):
        comb = nodes.new("ShaderNodeCombineXYZ")
        for i in range(3):
            d = nodes.new("ShaderNodeVectorMath")
            d.operation = "DOT_PRODUCT"
            link(src, d.inputs[0])
            d.inputs[1].default_value = rows[i][:3]
            s = nodes.new("ShaderNodeMath")
            s.inputs[1].default_value = add[i]
            link(d.outputs["Value"], s.inputs[0])
            link(s.outputs[0], comb.inputs[i])
        return comb.outputs[0]

    link(times(geo.outputs["Position"], mat, mat.translation), port.inputs["Position"])
    # Incoming points back to the viewer, so the ray travels along minus Incoming.
    link(times(geo.outputs["Incoming"], [[-x for x in r] for r in turn], (0, 0, 0)), port.inputs["Direction"])
    back = nodes.new("ShaderNodeBsdfDiffuse")
    back.inputs["Color"].default_value = (0.02, 0.02, 0.02, 1)
    mix = nodes.new("ShaderNodeMixShader")
    link(geo.outputs["Backfacing"], mix.inputs[0])
    link(port.outputs[0], mix.inputs[1])
    link(back.outputs[0], mix.inputs[2])
    link(mix.outputs[0], out.inputs["Surface"])
    return m


def _portal_map(a, b, scale):
    """Into the front of a, out of the front of b."""
    return b @ mathutils.Matrix.Diagonal((-scale, scale, -scale, 1)) @ a.inverted()


def op_portal_pair(args):
    name = _name(args)
    names = [_companion(name, f" {x}") for x in ("A", "B", "A Rim", "B Rim")]
    if any(n in bpy.data.objects for n in names):
        raise OpError(f"a portal named {name!r} already exists")
    if "ShaderNodeBsdfRayPortal" not in dir(bpy.types):
        raise OpError("portals need Blender 4.2 or newer")
    w, h = _num(args, "width", 1.4, 0.01, 1000), _num(args, "height", 2.4, 0.01, 1000)
    scale = _num(args, "b_scale", 1.0, 0.01, 100)
    shape = _choice(args, "shape", "rectangle", ("rectangle", "ellipse"))
    rim = _num(args, "rim", 0.06, 0, 10)
    glow = _num(args, "rim_glow", 0.0, 0, 1000)
    ends = []
    for k in "ab":
        ends.append(_frame_at(_vec(args, f"{k}_location", None), _vec(args, f"{k}_facing", None, -1e4, 1e4)))
    colors = [_vec(args, "a_color", [0.1, 0.35, 0.9], 0, 1), _vec(args, "b_color", [0.95, 0.4, 0.08], 0, 1)]
    if shape == "rectangle":
        loop = np.array([(-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)])
    else:
        t = np.linspace(0, 2 * math.pi, 64, endpoint=False)
        loop = np.c_[np.cos(t) * w / 2, np.sin(t) * h / 2]
    n = len(loop)
    out = {"name": name, "scale": scale, "portals": []}
    for i, (here, there, s) in enumerate(((ends[0], ends[1], scale), (ends[1], ends[0], 1 / scale))):
        size = scale if i else 1.0
        o = _mesh_object(names[i], np.c_[loop * size, np.zeros(n)], [tuple(range(n))], (0, 0, 0))
        o.matrix_world = here
        m = _portal_map(here, there, s)
        # Rays leave a hair in front of the far side, or they would hit it again.
        lift = mathutils.Matrix.Translation(there.col[2].to_3d() * max(w, h) * size * s * 1e-4)
        o.data.materials.append(_portal_material(names[i], lift @ m))
        o[PORTAL] = json.dumps([list(r) for r in m])
        o.visible_shadow = False
        out["portals"].append(o.name)
        if rim:
            r = rim * size
            grow = loop * size * (1 + 2 * r / (np.array([w, h]) * size))
            flat = np.vstack([np.c_[loop * size, np.full(n, z)] if q == 0 else np.c_[grow, np.full(n, z)]
                              for q, z in ((0, r / 2), (1, r / 2), (1, -r / 2), (0, -r / 2))])
            faces = [(a * n + j, a * n + (j + 1) % n, ((a + 1) % 4) * n + (j + 1) % n, ((a + 1) % 4) * n + j)
                     for a in range(4) for j in range(n)]
            if im.signed_volume(flat, faces) < 0:
                faces = [tuple(reversed(f)) for f in faces]
            ro = _mesh_object(names[2 + i], flat, faces, (0, 0, 0))
            ro.matrix_world = here
            mt = _solid(names[2 + i], colors[i], False)
            if glow:
                b = next(x for x in mt.node_tree.nodes if x.type == "BSDF_PRINCIPLED")
                b.inputs["Emission Color"].default_value = (*colors[i], 1)
                b.inputs["Emission Strength"].default_value = glow
            ro.data.materials.append(mt)
            out["portals"].append(ro.name)
    sc = _scene()
    if hasattr(sc, "cycles"):
        if sc.cycles.transparent_max_bounces < 32:
            sc.cycles.transparent_max_bounces = 32
    out["note"] = "render with cycles (EEVEE has no ray portals). Each side shows the view from the other; the back is black. " \
                  "Do not move the portals: delete them and build again"
    return out


def op_portal_send(args):
    actor = _obj(_name(args, "object"))
    side = _obj(_name(args, "portal"))
    raw = side.get(PORTAL)
    if not isinstance(raw, str):
        raise OpError(f"{side.name} is not a portal side made by portal_pair")
    if actor.type != "MESH" or actor == side:
        raise OpError("object must be a mesh that is not the portal")
    name = _companion(actor.name, f" through {side.name}"[:40])
    if name in bpy.data.objects:
        raise OpError(f"{name!r} already exists")
    frames = _frames(args, required=True)
    m = mathutils.Matrix(json.loads(raw))
    normal = side.matrix_world.to_3x3() @ mathutils.Vector((0, 0, 1))
    track, dist = [], []
    with _AtFrames() as at:
        for f in range(frames[0], frames[1] + 1):
            at(f)
            mw = actor.evaluated_get(bpy.context.evaluated_depsgraph_get()).matrix_world.copy()
            track.append(m @ mw)
            dist.append(float((mw.translation - side.matrix_world.translation) @ normal))
    crossing = next((frames[0] + i for i in range(1, len(dist)) if dist[i - 1] > 0 >= dist[i]), None)
    if crossing is None:
        raise OpError(f"{actor.name} never crosses the front of {side.name} in frames {frames[0]}-{frames[1]}; animate it first")
    c = actor.copy()  # shares the mesh
    c.name = name
    c.animation_data_clear()
    c.parent = None
    c.constraints.clear()
    c.matrix_parent_inverse.identity()
    c.rotation_mode = "QUATERNION"
    _scene().collection.objects.link(c)
    last = None
    for i, mw in enumerate(track):
        p, q, s = mw.decompose()
        if last is not None and q.dot(last) < 0:
            q.negate()
        last = q
        c.location, c.rotation_quaternion, c.scale = p, q, s
        for path in ("location", "rotation_quaternion", "scale"):
            c.keyframe_insert(path, frame=frames[0] + i)
    _keys_linear(c)
    return {"object": actor.name, "arrives_as": c.name, "crosses_at_frame": crossing, "frames": frames,
            "note": "the half behind each portal is hidden only when a wall or the portal itself covers it"}


OPS = {
    "impossible_object": op_impossible_object,
    "impossible_travel": op_impossible_travel,
    "impossible_check": op_impossible_check,
    "ambiguous_object": op_ambiguous_object,
    "hyper_object": op_hyper_object,
    "surface_morph": op_surface_morph,
    "portal_pair": op_portal_pair,
    "portal_send": op_portal_send,
}
