"""A level designer's work on a small game level, in Blender without the add-on.

    blender -b --factory-startup --python-exit-code 1 -P tests/editable/level_hands.py -- WORLD.blend LEVEL.blend

Crates with a painted picture on them, a ramp, a spawn point, a trigger and a patrol path, each with the custom
properties the game reads, plus a gate whose door swings.
"""
import math
import sys

import bpy
import mathutils
import numpy as np

src, out = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.open_mainfile(filepath=src, use_scripts=False)
D, sc = bpy.data, bpy.context.scene
ground = next(o for o in sc.objects if o.name.endswith("ground"))
level = D.collections.new("Gameplay")
sc.collection.children.link(level)


def height(x, y):
    hit, at, *_ = ground.ray_cast(ground.matrix_world.inverted() @ mathutils.Vector((x, y, 500)), (0, 0, -1), depsgraph=bpy.context.evaluated_depsgraph_get())
    assert hit
    return (ground.matrix_world @ at).z


def add(name, data, x, y, up=0.0, turn=0.0, **props):
    o = D.objects.new(name, data)
    level.objects.link(o)
    o.location, o.rotation_euler.z = (x, y, height(x, y) + up), math.radians(turn)
    for k, v in props.items():
        o[k] = v
    return o


def box(name, a, b, h):
    me = D.meshes.new(name)
    v = [(i * a / 2, j * b / 2, k * h / 2) for k in (-1, 1) for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    me.from_pydata(v, [], [(3, 2, 1, 0), (4, 5, 6, 7), *[(i, (i + 1) % 4, 4 + (i + 1) % 4, 4 + i) for i in range(4)]])
    uv = me.uv_layers.new(name="UVMap")
    uv.data.foreach_set("uv", np.tile([0, 0, 1, 0, 1, 1, 0, 1], 6).astype(np.float32))
    return me


im = D.images.new("Crate Paint", 64, 64)
px = np.ones((64, 64, 4), np.float32)
px[..., :3] = (.5, .3, .13)
px[::16, :, :3] = px[:, :3, :3] = px[:, -3:, :3] = (.2, .1, .04)
px[24:40, 24:40, :3] = (.8, .1, .05)
im.pixels.foreach_set(px.ravel())
im.pack()
wood = D.materials.new("Crate")
b = wood.node_tree.nodes["Principled BSDF"]
t = wood.node_tree.nodes.new("ShaderNodeTexImage")
t.image = im
wood.node_tree.links.new(t.outputs[0], b.inputs["Base Color"])
b.inputs["Roughness"].default_value = .8
steel = D.materials.new("Steel")
steel.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (.28, .3, .33, 1)
steel.node_tree.nodes["Principled BSDF"].inputs["Metallic"].default_value = 1

marble = D.materials.new("Marble")  # a colour made by nodes, which no game file can carry
n = marble.node_tree.nodes.new("ShaderNodeTexNoise")
marble.node_tree.links.new(n.outputs["Color"], marble.node_tree.nodes["Principled BSDF"].inputs["Base Color"])
crate = box("Crate", 1, 1, 1)
crate.materials.append(wood)
for i, (x, y, r) in enumerate(((6.5, -2.5, 10), (7.8, -2.2, 34), (4.4, -9, 71)), 1):
    add(f"Crate_{i:02d}", crate, x, y, .48, r, collider="box", hp=40 + i)
ramp = box("Ramp", 2.4, 5, .25)
ramp.materials.append(steel)
add("Ramp", ramp, 9.5, 5, .7, 20, collider="convex").rotation_euler.x = math.radians(14)
for name, x, y, turn, team in (("SPAWN_Player", 8, -7, 30, 1), ("SPAWN_Enemy", -10, 9, 200, 2)):
    add(name, None, x, y, .1, turn, spawn="player" if team == 1 else "enemy", team=team)
zone = box("Zone", 3, 3, 2)
z = add("TRIGGER_Exit", zone, -9, -8, 1, 0, trigger="exit", next_level="cave")
z.display_type = "WIRE"
posts = box("Gate Post", .3, .3, 2.6)
posts.materials.append(steel)
door = box("Gate Door", 1.8, .08, 2)
door.materials.append(wood)
for v in door.vertices:
    v.co.x += .9
left = add("Gate_Left", posts, -7, 3, 1.25, 0, collider="box")
add("Gate_Right", posts, -4.9, 3, 1.25, 0, collider="box")
cap = box("Cap", .5, .5, .5)
cap.materials.append(marble)
add("Milestone", cap, 11, -3, .2, 15)
d = D.objects.new("Gate_Door", door)
level.objects.link(d)
d.parent, d.location = left, (.16, 0, -.1)
d["opens"] = "TRIGGER_Exit"
for f, a in ((1, 0), (25, 95)):
    d.rotation_euler.z = math.radians(a)
    d.keyframe_insert("rotation_euler", frame=f)
ground["collider"] = "trimesh"
ground["surface"] = "grass"
sc.frame_start, sc.frame_end = 1, 25
sc.frame_set(1)
cam = D.objects.new("Overview", D.cameras.new("Overview"))
sc.collection.objects.link(cam)
cam.location = (17, -22, 14)
cam.rotation_euler = (mathutils.Vector((0, 0, 0)) - cam.location).to_track_quat("-Z", "Y").to_euler()
sc.camera = cam
bpy.ops.wm.save_as_mainfile(filepath=out)
print("LEVEL OK")
