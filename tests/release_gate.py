"""What stops a release: a silent write to the wrong thing, a lost hand edit, a hidden overrun, an old frame passed off as new.

    BLENDER_PATH=... python3 tests/release_gate.py target/debug/blender-gpu-mcp OUT_DIR

Each part sets a trap in a file made without the add-on, asks the server through MCP, and lets a Blender without the
add-on say what is in the saved file. A refusal with nothing written passes. A success that isn't what was asked, or an
answer that hides a miss, fails. The hands are scripts standing in for an artist.
"""
# proof: {exe} {ws}
import json
import os
import subprocess
import sys
import textwrap

exe, ws = sys.argv[1], os.path.abspath(sys.argv[2])
os.makedirs(ws, exist_ok=True)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "editable"))
import drive
from drive import start, stop, tool

drive.exe, drive.ws = exe, ws


def hand(code, src=None, out=None):
    """Run lines in plain Blender on src, save as out, and return what the lines leave in `say`."""
    path = os.path.join(ws, "hand.py")
    with open(path, "w") as f:
        f.write("import bpy, json\nfrom mathutils import Vector\nD = bpy.data\nsay = None\n")
        f.write(f"bpy.ops.wm.open_mainfile(filepath={os.path.join(ws, src)!r})\n" if src else "bpy.ops.wm.read_factory_settings(use_empty=True)\n")
        f.write(textwrap.dedent(code) + "\nbpy.context.view_layer.update()\n")
        if out:
            f.write(f"bpy.context.preferences.filepaths.save_version = 0\nbpy.ops.wm.save_as_mainfile(filepath={os.path.join(ws, out)!r})\n")
        f.write("print('SAY' + json.dumps(say))\n")
    r = subprocess.run([os.environ["BLENDER_PATH"], "-b", "--factory-startup", "--python-exit-code", "1", "-P", path], capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, (r.stdout + r.stderr)[-2500:]
    return json.loads(next(x for x in r.stdout.splitlines() if x.startswith("SAY"))[3:])


# Every curve by where its points are in the world, so names and numbering don't matter.
CURVES = """
say = {o["who"]: sorted([round(x, 7) for x in o.matrix_world @ p.co] for s in o.data.splines for p in s.bezier_points) for o in D.objects if o.type == "CURVE"}
"""


def points(blend):
    return hand(CURVES, blend)


def saved(name):
    tool("save_blend", output=name)
    return name


# ------------------------------------------------------------------ the scene: two whips that look alike, a rock, a floor
hand("""
def whip(name, x):
    c = D.curves.new(name, "CURVE"); c.dimensions = "3D"
    s = c.splines.new("BEZIER"); s.bezier_points.add(3)
    for i, p in enumerate(s.bezier_points):
        p.co = (0, 0, i); p.handle_left = (0, -.2, i - .3); p.handle_right = (0, .2, i + .3)
    o = D.objects.new(name, c); o["who"] = name; o.location.x = x; o.rotation_euler.y = .3; o.scale = (1.5,) * 3
    bpy.context.scene.collection.objects.link(o)
whip("Port whip", -2); whip("Star whip", 2)
bpy.ops.mesh.primitive_plane_add(size=20); bpy.context.object.name = "Floor"
bpy.ops.mesh.primitive_ico_sphere_add(radius=.2, location=(0, 30, 0)); bpy.context.object.name = "Rock"
bpy.ops.mesh.primitive_cube_add(location=(6, 0, 1)); o = bpy.context.object; o.name = "Hull"
m = D.materials.new("Paint"); m.use_nodes = True; o.data.materials.append(m)
bpy.ops.object.camera_add(location=(0, -20, 6), rotation=(1.3, 0, 0)); bpy.context.scene.camera = bpy.context.object
""", out="start.blend")

# ------------------------------------------------------------------ 1. never silently the wrong thing
start("exact,editable,worlds,advanced,render")
tool("open_blend", path="start.blend")
tip = next(p for p in tool("exact_find", object="Port whip", which="last")["points"])
wish = dict(id="tip", target=tip["target"], move={"by": [10, 0, 0], "unit": "mm", "space": "world"})
plan = tool("exact_plan", **wish)["plan"]
traps = {
    "the two swapped names": 'a, b = D.objects["Port whip"], D.objects["Star whip"]; a.name = "x"; b.name = "Port whip"; a.name = "Star whip"',
    "the curve was reversed": """
        o = D.objects["Port whip"]; bpy.context.view_layer.objects.active = o; o.select_set(True)
        bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.curve.select_all(action="SELECT"); bpy.ops.curve.switch_direction(); bpy.ops.object.mode_set(mode="OBJECT")""",
    "a point was added before it": """
        p = D.objects["Port whip"].data.splines[0].bezier_points; p.add(1); at = [q.co.copy() for q in p]
        for q, z in zip(p, (0, .5, 1, 2, 3)): q.co = (0, 0, z)""",
    "it was deleted and the other took its name": 'D.objects.remove(D.objects["Port whip"]); D.objects["Star whip"].name = "Port whip"',
}
for i, (what, code) in enumerate(traps.items()):
    hand(textwrap.dedent(code), "start.blend", f"trap{i}.blend")
    before = points(f"trap{i}.blend")
    tool("open_blend", path=f"trap{i}.blend")
    said = tool("exact_apply", ok=False, **wish, plan=plan)
    assert "nothing was written" in said, (what, said)
    assert points(saved(f"trap{i}-after.blend")) == before, what  # a plan made for another state writes nothing
tool("open_blend", path="start.blend")
before = points("start.blend")
for gone in ("objects/Port whip/data/splines/0/bezier_points/4", "objects/Port whip/data/splines/1/bezier_points/0", "objects/Port wip"):
    tool("set_props", ok=False, target=gone, props={"co": [0, 0, 9]} if "points" in gone else {"location": [0, 0, 9]})
assert points(saved("wrong-address.blend")) == before  # an address that is not there is refused, not moved to a neighbour

# An edit to one copy of an even grid. Pushed along by exactly one step, a neighbour stands where that copy stood.
hand("""
m = D.meshes.new("Grid"); m.from_pydata([(.5 * (i % 10), .5 * (i // 10), 0) for i in range(100)], [], []); o = D.objects.new("Grid", m); bpy.context.scene.collection.objects.link(o)
t = D.node_groups.new("Grid", "GeometryNodeTree")
for way in ("INPUT", "OUTPUT"): t.interface.new_socket("Geometry", in_out=way, socket_type="NodeSocketGeometry")
a, z, on, rock = (t.nodes.new(k) for k in ("NodeGroupInput", "NodeGroupOutput", "GeometryNodeInstanceOnPoints", "GeometryNodeObjectInfo"))
rock.inputs["Object"].default_value = D.objects["Rock"]
for x, y in ((a.outputs[0], on.inputs["Points"]), (rock.outputs["Geometry"], on.inputs["Instance"]), (on.outputs[0], z.inputs[0])): t.links.new(x, y)
o.modifiers.new("Copies", "NODES").node_group = t
""", "start.blend", "grid.blend")
BIG = """
dg = bpy.context.evaluated_depsgraph_get()
say = [round(v, 4) for i in dg.object_instances if i.is_instance and i.matrix_world.to_scale().x > 1.5 for v in i.matrix_world.translation]
"""
tool("open_blend", path="grid.blend")
one = tool("exact_find", object="Grid", copies=True, near=[2, 2, 0], within_mm=1)["target"]
ask = dict(id="big", target=one, set={"size": 2})
tool("exact_apply", **ask, plan=tool("exact_plan", **ask)["plan"])
assert hand(BIG, saved("grid-big.blend"))[:2] == [2, 2]
hand('for v in D.objects["Grid"].data.vertices: v.co.x += .5', "grid-big.blend", "grid-pushed.blend")
assert hand(BIG, "grid-pushed.blend") in ([], [2.5, 2, 0])  # on the copy itself or on none, also with the server away
told = tool("open_blend", path="grid-pushed.blend")
assert hand(BIG, "grid-pushed.blend") or told.get("exact_edits_that_lost_their_place"), told  # and if on none, it is said

# ------------------------------------------------------------------ 2. never lose what a hand did
HANDS = """
say = {"dragged": list(max(D.objects["Port whip"].data.splines[0].bezier_points, key=lambda p: p.co.z).co), "moved": list(D.objects["Star whip"].location),
       "rough": next(n for n in D.materials["Paint"].node_tree.nodes if n.type == "BSDF_PRINCIPLED").inputs["Roughness"].default_value,
       "hull": list(D.objects["Hull"].location)}
"""
plan = tool("exact_plan", **wish)
tool("exact_apply", **wish, plan=plan["plan"])
red = dict(object="Hull", adjust=[{"id": "redder", "input": "Base Color", "tint": [1, .3, .2], "amount": .6}])
tool("look_apply", **red, plan=tool("look_plan", **red)["plan"])
saved("made.blend")
hand("""
max(D.objects["Port whip"].data.splines[0].bezier_points, key=lambda p: p.co.z).co.y += .25
D.objects["Star whip"].location.z += .5; D.objects["Hull"].location.y += 3
next(n for n in D.materials["Paint"].node_tree.nodes if n.type == "BSDF_PRINCIPLED").inputs["Roughness"].default_value = .125
""", "made.blend", "mine.blend")
mine = hand(HANDS, "mine.blend")
tool("open_blend", path="mine.blend")
tool("look_apply", object="Hull", undo=True, plan=tool("look_plan", object="Hull", undo=True)["plan"])
tool("exact_apply", undo="tip", plan=tool("exact_plan", undo="tip")["plan"])
left = hand(HANDS, saved("taken-out.blend"))
start_tip = max(hand(HANDS, "start.blend")["dragged"][2:])
assert {k: left[k] for k in ("moved", "rough", "hull")} == {k: mine[k] for k in ("moved", "rough", "hull")}, (mine, left)
assert abs(left["dragged"][0]) < 1e-6 and abs(left["dragged"][1] - .25) < 1e-6 and abs(left["dragged"][2] - start_tip) < 1e-6, left  # only the assistant's part of that point went

# ------------------------------------------------------------------ 3. never hide an overrun
tool("open_blend", path="start.blend")
said = tool("scatter", ok=False, name="Stones", objects=["Rock"], surface="Floor", count=5, max=3)
COPIES = """
dg = bpy.context.evaluated_depsgraph_get(); say = sum(i.is_instance for i in dg.object_instances)
"""
assert "over max 3" in said and hand(COPIES, saved("over.blend")) == 0, said
tool("scatter", name="Stones", objects=["Rock"], surface="Floor", count=300)
hand("""
g = D.node_groups.new("Ring", "GeometryNodeTree"); g.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
c, i, b, o = (g.nodes.new(t) for t in ("GeometryNodeMeshCircle", "GeometryNodeInstanceOnPoints", "GeometryNodeMeshCube", "NodeGroupOutput"))
c.inputs["Vertices"].default_value = 1000; c.inputs["Radius"].default_value = 9
g.links.new(c.outputs[0], i.inputs["Points"]); g.links.new(b.outputs[0], i.inputs["Instance"]); g.links.new(i.outputs[0], o.inputs[0])
r = D.objects.new("Belt", D.meshes.new("Belt")); bpy.context.scene.collection.objects.link(r); r.modifiers.new("Copies", "NODES").node_group = g
""", saved("stones.blend"), "belt.blend")
tool("open_blend", path="belt.blend")
counted, drawn = tool("world_report")["instances"], hand(COPIES, "belt.blend")
assert counted == drawn == 1300, (counted, drawn)  # copies made by anybody's nodes are in the count

# ------------------------------------------------------------------ 4. never pass off an old frame as a new one
# One thing in the shot follows another by a driver, so a key on the empty shows only in the hull, two steps away.
hand("""
o, e = D.objects["Hull"], D.objects.new("Pull", None); bpy.context.scene.collection.objects.link(e)
o.location = (0, 0, 1); L = D.lights.new("Sun", "SUN"); L.energy = 4; s = D.objects.new("Sun", L); s.rotation_euler = (.6, .3, 0); bpy.context.scene.collection.objects.link(s)
v = o.driver_add("location", 0).driver; v.type = "SUM"; q = v.variables.new(); q.targets[0].id = e; q.targets[0].data_path = "location.x"
for f in range(1, 7): e.location.x = f * .1; e.keyframe_insert("location", index=0, frame=f)
for c in e.animation_data.action.layers[0].strips[0].channelbags[0].fcurves:
    for k in c.keyframe_points: k.interpolation = "LINEAR"
""", "start.blend", "shot.blend")
FILM = dict(start=1, end=6, width=96, height=60, samples=4, device="cpu", engine="cycles")
PIXELS = """
import numpy as np, hashlib
say = []
for f in range(1, 7):
    i = D.images.load(f"%s{f:04d}.png"); v = np.empty(len(i.pixels), np.float32); i.pixels.foreach_get(v); say.append(hashlib.sha256(v.tobytes()).hexdigest()[:16])
"""
tool("open_blend", path="shot.blend")
tool("render_animation", frames="film/old_", reuse=True, **FILM)
hand("""
c = D.objects["Pull"].animation_data.action.layers[0].strips[0].channelbags[0].fcurves[0]
c.keyframe_points[3].co.y = 1.6
""", "shot.blend", "shot-mine.blend")
tool("open_blend", path="shot-mine.blend")
said = tool("render_animation", frames="film/new_", reuse=True, **FILM)
tool("render_animation", frames="film/full_", **FILM)
old, new, full = (hand(PIXELS % os.path.join(ws, "film", k), "start.blend") for k in ("old_", "new_", "full_"))
assert old[3] != full[3] and said["reuse"]["reused"] > 0, said  # the change shows, and something was reused
assert new == full, (said["reuse"], new, full)  # every frame is what a full render gives
stop()
json.dump({"traps": list(traps), "hand": mine, "after": left, "copies": counted, "reuse": said["reuse"]}, open(os.path.join(ws, "gate.json"), "w"), indent=1)
print("release gate: ok")
