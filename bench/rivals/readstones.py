"""Independent reader, plain Blender: every visible stone (object or instance) with its world position. -- file out"""

import bpy, sys, json

f, o = sys.argv[-2:]
bpy.ops.wm.open_mainfile(filepath=f)
bpy.context.view_layer.update()
dg = bpy.context.evaluated_depsgraph_get()
r = []
for i in dg.object_instances:
    ob = i.instance_object if i.is_instance else i.object
    if ob is None or ob.type != 'MESH':
        continue
    m = i.matrix_world
    p = m.translation
    d = ob.original.data.name if ob.original.data else ''
    if p.z < -20 or not (i.is_instance or ob.name.startswith('Stone') or d.startswith('Stone') or 'stone' in ob.name.lower()):
        continue
    r.append(
        dict(
            name=ob.name,
            instance=bool(i.is_instance),
            at=[round(v, 5) for v in p],
            up=[round(v, 4) for v in (m.to_3x3().normalized() @ __import__('mathutils').Vector((0, 0, 1)))],
        )
    )
json.dump(r, open(o, 'w'))
