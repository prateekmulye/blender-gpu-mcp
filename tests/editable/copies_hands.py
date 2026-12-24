"""Plain Blender, no add-on: reads where every copy in a file stands, or plays the artist between two edits.

    blender -b --factory-startup -P copies_hands.py -- read IN.blend OUT.json
    blender -b --factory-startup -P copies_hands.py -- work IN.blend OUT.blend
"""
import json
import sys

import bpy

way, src, out = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.open_mainfile(filepath=src)
if way == "read":
    copies = {}
    for i in bpy.context.evaluated_depsgraph_get().object_instances:
        if i.is_instance and i.parent is not None:
            m = i.matrix_world
            copies.setdefault(i.parent.original.name, []).append([i.instance_object.original.name if i.instance_object else "", [v for r in m for v in r][:12]])
    objects = {o.name: {"at": [v for r in o.matrix_world for v in r], "modifiers": [[m.name, m.type] for m in o.modifiers]} for o in bpy.data.objects}
    with open(out, "w") as f:
        json.dump({"copies": copies, "objects": objects}, f)
else:
    o = bpy.data.objects["Stones"]
    o.name = "Boulders"
    for m in o.modifiers:
        if m.name.startswith("One copy"):
            m.name = "my little fix"
    lamp = bpy.data.objects["Lantern"]
    lamp.location.x += 0.25
    bpy.ops.wm.save_as_mainfile(filepath=out)
