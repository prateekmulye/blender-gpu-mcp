"""Layout and animation departments of a small film, in Blender without the add-on.

    blender -b --factory-startup --python-exit-code 1 -P tests/editable/film_hands.py -- WORLD.blend SHOT.blend ASSET_DIR

A shrine is linked twice as an instance, a crane is linked and gets a library override with keys on its bones and its
flight, and the camera moves and zooms over 97 frames. All links are relative.
"""
import math
import os
import sys

import bpy
import mathutils

src, out, assets = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.open_mainfile(filepath=src, use_scripts=False)
bpy.ops.wm.save_as_mainfile(filepath=out)
D, sc = bpy.data, bpy.context.scene
sc.frame_start, sc.frame_end = 1, 97
ground = next(o for o in sc.objects if o.name.endswith("ground"))


def link(name):
    with D.libraries.load(os.path.join(assets, name.lower() + ".blend"), link=True, relative=True) as (_, d):
        d.collections = [name]
    return d.collections[0]


def height(x, y):
    hit, at, *_ = ground.ray_cast(ground.matrix_world.inverted() @ mathutils.Vector((x, y, 500)), (0, 0, -1), depsgraph=bpy.context.evaluated_depsgraph_get())
    assert hit
    return (ground.matrix_world @ at).z


shrine = link("Shrine")
for name, x, y, turn, size in (("Shrine Main", 8.2, 6, -62, 1), ("Shrine Small", -9, 15, 50, .55)):
    o = D.objects.new(name, None)
    o.instance_type, o.instance_collection = "COLLECTION", shrine
    sc.collection.objects.link(o)
    o.location, o.rotation_euler.z, o.scale = (x, y, height(x, y) + .02), math.radians(turn), (size,) * 3

crane = link("Crane")
sc.collection.children.link(crane)
crane.override_hierarchy_create(sc, bpy.context.view_layer, do_fully_editable=True)
if crane.name in [c.name for c in sc.collection.children if c.library]:
    sc.collection.children.unlink(crane)
rig = next(o for o in D.objects if o.type == "ARMATURE" and o.override_library)
for f in range(1, 98, 6):
    t = (f - 1) / 96
    rig.location, rig.rotation_euler = (-7 + 13 * t, 1 + 5 * t, 6.4 + .5 * math.sin(t * 9)), (0, 0, math.radians(112))
    rig.keyframe_insert("location", frame=f)
    rig.keyframe_insert("rotation_euler", frame=f)
    for side, s in (("L", 1), ("R", -1)):
        for bone, far in (("wing", .55), ("tip", .4)):
            b = rig.pose.bones[f"{bone}.{side}"]
            b.rotation_mode = "XYZ"
            b.rotation_euler = (0, 0, 0)
            b.rotation_euler.x = far * math.sin(t * math.tau * 4 - (bone == "tip") * .8)
            b.keyframe_insert("rotation_euler", frame=f)

cam = D.objects.new("Shot Camera", D.cameras.new("Shot Camera"))
sc.collection.objects.link(cam)
sc.camera = cam
for f, at, to, lens in ((1, (-13, -15, 3.2), (2, 5, 2.6), 30), (97, (-3.5, -9, 2.4), (6, 6, 2.6), 36)):
    cam.location = (*at[:2], height(*at[:2]) + at[2])
    cam.rotation_euler = (mathutils.Vector((*to[:2], height(*to[:2]) + to[2])) - cam.location).to_track_quat("-Z", "Y").to_euler()
    cam.data.lens = lens
    cam.keyframe_insert("location", frame=f)
    cam.keyframe_insert("rotation_euler", frame=f)
    cam.data.keyframe_insert("lens", frame=f)
sc.frame_set(1)
bpy.ops.file.make_paths_relative()
bpy.ops.wm.save_mainfile()
print("SHOT OK")
