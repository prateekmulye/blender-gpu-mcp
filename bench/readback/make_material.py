"""blender -b --factory-startup -P make_material.py -- out.blend : a hand-made material shared by two objects, with the things a tool is likely to break."""

import bpy, sys

bpy.ops.wm.read_factory_settings(use_empty=True)
S = bpy.context.scene


def new(n, loc, mat):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=16, location=loc)
    o = bpy.context.object
    o.name = n
    o.data.materials.append(mat)
    return o


g = bpy.data.node_groups.new('Artist Grain', 'ShaderNodeTree')
g.interface.new_socket('Fac', in_out='OUTPUT', socket_type='NodeSocketFloat')
k = g.interface.new_socket('Size', in_out='INPUT', socket_type='NodeSocketFloat')
k.default_value = 6
a, b, c = g.nodes.new('NodeGroupInput'), g.nodes.new('NodeGroupOutput'), g.nodes.new('ShaderNodeTexNoise')
g.links.new(a.outputs[0], c.inputs['Scale'])
g.links.new(c.outputs[0], b.inputs[0])
m = bpy.data.materials.new('Glazed Clay')
m.use_nodes = True
t = m.node_tree
N = t.nodes
L = t.links
p = next(n for n in N if n.type == 'BSDF_PRINCIPLED')
out = next(n for n in N if n.type == 'OUTPUT_MATERIAL')
q = N.new('ShaderNodeGroup')
q.node_tree = g
q.inputs[0].default_value = 9
r = N.new('ShaderNodeValToRGB')
r.color_ramp.elements[0].color = (0.35, 0.08, 0.03, 1)
r.color_ramp.elements[1].color = (0.1, 0.3, 0.5, 1)
e = r.color_ramp.elements.new(0.45)
e.color = (0.7, 0.5, 0.2, 1)
hs = N.new('ShaderNodeHueSaturation')
hs.mute = True
hs.inputs['Saturation'].default_value = 2
cu = N.new('ShaderNodeRGBCurve')
cu.mapping.curves[3].points.new(0.4, 0.6)
L.new(q.outputs[0], r.inputs[0])
L.new(r.outputs[0], hs.inputs['Color'])
L.new(hs.outputs[0], cu.inputs['Color'])
L.new(cu.outputs[0], p.inputs['Base Color'])
bu = N.new('ShaderNodeBump')
bu.inputs['Strength'].default_value = 0.3
L.new(q.outputs[0], bu.inputs['Height'])
L.new(bu.outputs[0], p.inputs['Normal'])
# a clear coat mixed over it: the main shader is not wired straight to the output
gl = N.new('ShaderNodeBsdfGlossy')
gl.inputs['Roughness'].default_value = 0.08
mx = N.new('ShaderNodeMixShader')
mx.inputs[0].default_value = 0.15
L.new(p.outputs[0], mx.inputs[1])
L.new(gl.outputs[0], mx.inputs[2])
L.new(mx.outputs[0], out.inputs[0])
f = N.new('NodeFrame')
f.label = 'do not touch'
q.parent = f
p.inputs['Roughness'].default_value = 0.4
d = p.inputs['Roughness'].driver_add('default_value').driver
d.type = 'SCRIPTED'
v = d.variables.new()
v.name = 'z'
v.type = 'SINGLE_PROP'
v.targets[0].id_type = 'SCENE'
v.targets[0].id = S
v.targets[0].data_path = '["wear"]'
S['wear'] = 0.35
d.expression = 'z'
p.inputs['Metallic'].default_value = 0
p.inputs['Metallic'].keyframe_insert('default_value', frame=1)
p.inputs['Metallic'].default_value = 0.5
p.inputs['Metallic'].keyframe_insert('default_value', frame=40)
m.diffuse_color = (0.5, 0.2, 0.1, 1)
m['note'] = 'kiln 3'
A = new('Jug', (0, 0, 1), m)
B = new('Bowl', (2.4, 0, 1), m)
l = bpy.data.lights.new('Key', 'AREA')
l.energy = 600
l.size = 3
o = bpy.data.objects.new('Key', l)
o.location = (2, -4, 5)
o.rotation_euler = (0.7, 0, 0.3)
S.collection.objects.link(o)
c = bpy.data.cameras.new('Cam')
o = bpy.data.objects.new('Cam', c)
o.location = (1.2, -8, 1.2)
o.rotation_euler = (1.55, 0, 0)
S.collection.objects.link(o)
S.camera = o
S.frame_set(20)
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1])
