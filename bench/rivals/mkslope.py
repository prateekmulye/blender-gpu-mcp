import bpy, sys

bpy.ops.wm.read_factory_settings(use_empty=True)
m = bpy.data.meshes.new('Slope')
m.from_pydata([[-40, -40, -3.2], [40, -40, 4.8], [40, 40, 4.8], [-40, 40, -3.2]], [], [[0, 1, 2, 3]])
bpy.context.scene.collection.objects.link(bpy.data.objects.new('Slope', m))
bpy.ops.mesh.primitive_ico_sphere_add(radius=0.3, location=(0, 0, -30))
bpy.context.object.name = 'Stone'
bpy.context.object.data.name = 'Stone'
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1])
