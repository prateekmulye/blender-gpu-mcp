"""hand_edits.py -- in.blend out.blend : the second set of hand edits, on the moor scene of the editable worlds proof. Written without seeing the builder's own hand script."""

import bpy, sys, math

src, dst = sys.argv[-2:]
bpy.ops.wm.open_mainfile(filepath=src)
O = bpy.data.objects
S = bpy.context.scene
r = O['Moor crossing rail right']
r.name = 'My handrail'
for i in (3, 4, 5):
    r.data.vertices[i].co.z += 0.2
k = O['Moor crossing deck']
m = bpy.data.materials.new('Moss')
m.use_nodes = True
[n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'][0].inputs[0].default_value = (0.1, 0.35, 0.08, 1)
k.data.materials.append(m)
for p in list(k.data.polygons)[:12]:
    p.material_index = 1
f = O['Moor crossing frame']
f.shape_key_add(name='Basis')
sk = f.shape_key_add(name='Sag')
[setattr(sk.data[i], 'co', sk.data[i].co.copy() + __import__('mathutils').Vector((0, 0, -0.1))) for i in range(40)]
sk.value = 0.6
bpy.ops.mesh.primitive_cube_add(size=0.2, location=(0, 0, 0))
c = bpy.context.object
c.name = 'Mug'
c.parent = k
c.location = (1.25, 5.3, 0.35)
g = O['Moor ground']
n = 0
for v in g.data.vertices:
    d = math.hypot(v.co.x - 15, v.co.y - 15)
    if d < 4:
        v.co.z += 1.2 * (1 - d / 4) ** 2
        n += 1
a = g.data.attributes['ground']
for v in g.data.vertices:
    if math.hypot(v.co.x + 15, v.co.y - 15) < 2:
        a.data[v.index].color = (0.8, 0.1, 0.1, 1)
t = O['Moor birches 1']
for v in t.data.vertices:
    v.co.z *= 1.15
[x for x in bpy.data.materials['Moor leaf'].node_tree.nodes if x.type == 'BSDF_PRINCIPLED'][0].inputs['Roughness'].default_value = 0.91
st = O['Moor stones']
far = [v.index for v in st.data.vertices if v.co.x > 12][:6]
st.data.vertices[far[0]].co.x += 1
print(
    'T moved stone id',
    st.data.attributes['id'].data[far[0]].value,
    'deleted ids',
    [st.data.attributes['id'].data[i].value for i in far[1:]],
)
import bmesh

b = bmesh.new()
b.from_mesh(st.data)
b.verts.ensure_lookup_table()
bmesh.ops.delete(b, geom=[b.verts[i] for i in far[1:]], context='VERTS')
b.to_mesh(st.data)
b.free()
su = O['Moor sun']
su.rotation_euler.z += 0.7
su.data.energy *= 1.7
l = O['Moor crossing rail left']
q = l.modifiers.new('Soft', 'BEVEL')
q.width = 0.01
nc = bpy.data.collections.new('Hero props')
S.collection.children.link(nc)
nc.objects.link(k)
bpy.data.collections['Moor'].objects.unlink(k)
O['Moor tussocks'].hide_render = True
O['Moor beck water'].location.z = -0.05
S.frame_end = 333
S['artist note'] = 'keep the mug'
bpy.ops.wm.save_as_mainfile(filepath=dst)
