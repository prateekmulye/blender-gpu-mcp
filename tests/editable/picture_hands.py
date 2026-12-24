"""Plain Blender, no add-on: renders frames of a file and lists what is in it, or plays the artist between two edits.

    blender -b --factory-startup -P picture_hands.py -- read IN.blend OUT.npz FRAME...
    blender -b --factory-startup -P picture_hands.py -- work IN.blend OUT.blend
"""
import json
import os
import sys

import bpy
import numpy as np
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

way, src, out, *frames = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.open_mainfile(filepath=src)
sc = bpy.context.scene
if way == "read":
    r = sc.render
    r.engine, r.resolution_x, r.resolution_y, r.resolution_percentage = "CYCLES", 480, 270, 100
    sc.cycles.samples, sc.cycles.use_denoising, sc.cycles.seed, sc.cycles.use_animated_seed = 4, False, 0, False
    r.image_settings.file_format, r.image_settings.color_depth = "OPEN_EXR", "32"
    r.filepath = out + ".exr"
    got = {}
    for f in map(int, frames):
        sc.frame_set(f)
        bpy.ops.render.render(write_still=True)
        im = bpy.data.images.load(r.filepath, check_existing=False)
        im.colorspace_settings.name = "Non-Color"
        a = np.empty(len(im.pixels), np.float32)
        im.pixels.foreach_get(a)
        got[f"f{f}"] = a.reshape(270, 480, 4)[::-1]
        bpy.data.images.remove(im)
        ball = next(o for o in bpy.data.objects if o.name in ("Buoy", "Red buoy"))
        u = world_to_camera_view(sc, sc.camera, ball.matrix_world @ (sum((Vector(c) for c in ball.bound_box), Vector()) / 8))
        got[f"at{f}"] = np.array([u.x * 480, (1 - u.y) * 270])
    os.remove(r.filepath)
    sc.frame_set(1)
    t = sc.compositing_node_group
    scene = {o.name: [[v for q in o.matrix_world for v in q], [m.name for m in o.modifiers], [s.material.name if s.material else None for s in o.material_slots]] for o in bpy.data.objects}
    got["scene"] = np.array(json.dumps(scene, sort_keys=True))
    got["compositor"] = np.array(json.dumps([sorted([n.name, n.bl_idname] for n in t.nodes), sorted([k.from_node.name, k.to_node.name] for k in t.links)] if t else None))
    got["groups"] = np.array(len(bpy.data.node_groups))
    np.savez(out, **got)
else:
    bpy.data.objects["Buoy"].name = "Red buoy"
    bpy.data.objects["Lamp"].location.x += 0.5
    t = sc.compositing_node_group
    t.name = "comp v2"
    for n in t.nodes:
        n.location.x += 40
        if n.label.startswith("Picture fix"):
            n.name = n.label = "leave this on"
    bpy.ops.wm.save_as_mainfile(filepath=out)
