"""Runs every operator the tool allows, each in its own copy of Blender, and
records what happened: it worked, it had nothing to do with default settings,
it was refused, or it crashed Blender.

    BLENDER_PATH --background --python tests/operator_sweep.py -- coverage/operators.json [name ...]

Linux and macOS only (it forks). Crashes found here go into OP_CRASHES in
ops_rna.py, so the tool refuses them instead of losing the scene.
"""
import collections, json, os, select, signal, sys, tempfile, time

import bpy

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "addon"))
from gpu_mcp_bridge import ops_rna  # noqa: E402
from gpu_mcp_bridge.ops import OpError  # noqa: E402

os.chdir(tempfile.mkdtemp())
bpy.ops.wm.read_factory_settings(use_empty=True)
O, D = bpy.ops, bpy.data
scene = bpy.context.scene


def named(name):
    bpy.context.object.name = name
    return bpy.context.object


# One of everything, each with something to work on.
O.mesh.primitive_grid_add(x_subdivisions=6, y_subdivisions=6)
mesh = named("Mesh")
mesh.data.uv_layers.active or mesh.data.uv_layers.new()
mesh.data.color_attributes.new("Color", "FLOAT_COLOR", "POINT")
mat = D.materials.new("Mat")
mat.use_nodes = True
mesh.data.materials.append(mat)
mesh.vertex_groups.new(name="Group").add(range(20), 0.5, "REPLACE")
mesh.shape_key_add(name="Basis"), mesh.shape_key_add(name="Smile")
O.mesh.primitive_cube_add(location=(3, 0, 0))
cube = named("Cube")
cube.modifiers.new("Bevel", "BEVEL")
cube.constraints.new("COPY_LOCATION").target = mesh
for f, x in ((1, 0), (10, 2), (20, 1)):
    cube.location.x = x
    cube.keyframe_insert("location", frame=f)
O.mesh.primitive_uv_sphere_add(location=(6, 0, 0))
hairy = named("Hairy")
hairy.modifiers.new("Hair", "PARTICLE_SYSTEM").particle_system.settings.type = "HAIR"
O.rigidbody.object_add()
O.curve.primitive_bezier_curve_add()
named("Curve")
O.surface.primitive_nurbs_surface_sphere_add()
named("Surface")
O.object.text_add()
named("Text")
O.object.metaball_add()
named("Meta")
O.object.add(type="LATTICE")
named("Lattice")
O.object.armature_add()
rig = named("Rig")
O.object.mode_set(mode="EDIT")
O.armature.select_all(action="SELECT")
O.armature.subdivide()
O.object.mode_set(mode="POSE")
for f in (1, 10):
    rig.pose.bones[0].location.x = f / 10
    rig.pose.bones[0].keyframe_insert("location", frame=f)
O.object.mode_set(mode="OBJECT")
O.object.grease_pencil_add(type="STROKE")
named("Drawing")
O.object.pointcloud_random_add()
named("Points")
O.object.select_all(action="DESELECT")
mesh.select_set(True)
bpy.context.view_layer.objects.active = mesh
O.object.curves_empty_hair_add()
named("Fur")
O.object.curves_random_add()
named("Curves")
O.object.camera_add()
scene.camera = named("Camera")
O.object.empty_add()
named("Empty")
# A second action as an NLA strip on the empty.
act = D.objects["Empty"]
act.keyframe_insert("location", frame=1)
strip = act.animation_data.nla_tracks.new().strips.new("Strip", 1, act.animation_data.action)
strip.select = True
seq = scene.sequence_editor_create().strips
for i, color in enumerate(((1, 0, 0), (0, 1, 0))):
    s = seq.new_effect(name=f"Color {i}", type="COLOR", channel=i + 1, frame_start=1, length=20)
    s.color, s.select = color, True
img = D.images.new("Pic", 64, 64)
img.filepath_raw = os.path.abspath("pic_0001.png")
img.file_format = "PNG"
img.save()
clip = D.movieclips.load(img.filepath_raw)
track = clip.tracking.tracks.new(name="Track", frame=1)
track.select = True
mask = D.masks.new("Mask")
spline = mask.layers.new(name="Layer").splines.new()
spline.points.add(3)
for q, co in zip(spline.points, ((0.2, 0.2), (0.8, 0.2), (0.8, 0.8), (0.2, 0.8))):
    q.co, q.select = co, True
scene.timeline_markers.new("Marker", frame=5).select = True
scene.frame_set(3)

# (objects, mode, data) an operator may want, most likely first per category.
M, E = "OBJECT", "EDIT"
SETUPS = {
    "mesh": [("Mesh", E), ("Cube", E)], "uv": [("Mesh", E)], "curve": [("Curve", E), ("Surface", E)], "surface": [("Surface", E)],
    "curves": [("Curves", E), ("Curves", "SCULPT_CURVES"), ("Fur", E)], "sculpt_curves": [("Fur", "SCULPT_CURVES")], "font": [("Text", E), ("Text", M)],
    "mball": [("Meta", E)], "lattice": [("Lattice", E)], "armature": [("Rig", E), ("Rig", "POSE")], "pose": [("Rig", "POSE")], "poselib": [("Rig", "POSE")],
    "pointcloud": [("Points", E)], "particle": [("Hairy", "PARTICLE_EDIT"), ("Hairy", M)], "sculpt": [("Mesh", "SCULPT")],
    "paint": [("Mesh", "WEIGHT_PAINT"), ("Mesh", "VERTEX_PAINT"), ("Mesh", "TEXTURE_PAINT")],
    "grease_pencil": [("Drawing", "EDIT"), ("Drawing", "PAINT_GREASE_PENCIL"), ("Drawing", M), ("Drawing", "SCULPT_GREASE_PENCIL"), ("Drawing", "WEIGHT_GREASE_PENCIL"), ("Drawing", "VERTEX_GREASE_PENCIL")],
    "action": [("Cube", M), ("Drawing", M), ("Rig", "POSE")], "graph": [("Cube", M), ("Rig", "POSE")], "nla": [("Empty", M), ("Cube", M)],
    "anim": [("Cube", M), ("Rig", "POSE"), ("Rig", E)], "marker": [("Cube", M)], "sequencer": [("Cube", M)],
    "clip": [("Camera", M, "movieclips/0")], "mask": [("Cube", M, "masks/Mask")], "node": [("Mesh", M, "materials/Mat/node_tree")],
    "rigidbody": [("Hairy", M), ("Cube", M)], "constraint": [("Cube", M), ("Rig", "POSE")], "material": [("Mesh", M)],
    "transform": [("Mesh", E), ("Cube", M)],
}
DEFAULT = [("Mesh", M), ("Cube", M), ("Curve", M), ("Rig", M), ("Hairy", M), ("Drawing", M), ("Lattice", M), ("Mesh", E), ("Text", M), ("Empty", M), ("Camera", M), ("Curves", M), ("Mesh Cube", M), ("Rig", "POSE")]


def attempt(op, setup, pipe):
    names, mode, *data = setup
    args = {"op": op, "objects": names.split(), "mode": mode, **({"select": "all"} if mode == E else {}), **({"data": data[0]} if data else {})}
    try:
        ops_rna.op_run_op(args)
        word = "works"
    except OpError as e:
        word = ("idle" if "did nothing" in str(e) else "error" if " failed: " in str(e) else "refused") + "|" + str(e)[:160]
    os.write(pipe, word.encode())


def fork(op, setup):
    r, w = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.dup2(os.open(os.devnull, os.O_WRONLY), 1), os.dup2(1, 2)
        try:
            attempt(op, setup, w)
        finally:
            os._exit(0)
    os.close(w)
    ready = select.select([r], [], [], 30)[0]
    said = os.read(r, 400).decode(errors="replace") if ready else ""
    if not ready:
        os.kill(pid, signal.SIGKILL)
    status = os.waitpid(pid, 0)[1]
    os.close(r)
    return said or ("timeout" if not ready else f"crash|signal {os.WTERMSIG(status) if os.WIFSIGNALED(status) else status}")


ORDER = ("works", "crash", "idle", "error", "timeout", "refused")
rest = sys.argv[sys.argv.index("--") + 1:]
out_path, only = os.path.join(ROOT, rest[0]), rest[1:]
found, start = {}, time.time()
for cat in sorted(ops_rna.OP_CATEGORIES):
    for name in dir(getattr(bpy.ops, cat)):
        op = f"{cat}.{name}"
        if (only and op not in only) or not ops_rna._op_allowed(op)[0]:
            continue
        best = "refused"
        for setup in SETUPS.get(cat, []) + (DEFAULT if cat not in SETUPS or cat in ("node", "transform") else []):
            said = fork(op, setup)
            if ORDER.index(said.split("|")[0]) < ORDER.index(best.split("|")[0]) or best == "refused":
                best = said
            if best.split("|")[0] in ("works", "crash"):
                break
        found[op] = best
if only:
    print(json.dumps(found, indent=1))
else:
    count = collections.Counter(v.split("|")[0] for v in found.values())
    json.dump({"allowed": len(found), "counts": count, "operators": found}, open(out_path, "w"), indent=1)
    print(dict(count), f"{time.time() - start:.0f} s")
