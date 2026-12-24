import bpy, sys

bpy.ops.wm.read_factory_settings(use_empty=True)
for i in range(int(sys.argv[-2])):
    bpy.ops.mesh.primitive_cube_add(size=0.1)
    bpy.context.object.name = f'item{i:04d}'
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1])
