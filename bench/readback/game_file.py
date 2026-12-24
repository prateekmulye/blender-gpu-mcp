"""blender -b --factory-startup -P game_file.py -- scene.blend model.glb : list what differs between a scene and the game file made from it.

Both are read by plain Blender, the .glb through its own glTF importer. Color layers are always listed because glTF renames them.
With several clips the importer puts all but one object's motion on hidden tracks, so check animations in the clip list.
"""

import bpy, sys

blend, glb = sys.argv[sys.argv.index('--') + 1 :]
bpy.ops.wm.open_mainfile(filepath=blend, use_scripts=False)


def dump():
    dg = bpy.context.evaluated_depsgraph_get()
    R = {}
    for o in bpy.context.scene.objects:
        q = dict(
            type=o.type,
            at=[round(v, 4) for v in o.matrix_world.translation],
            keys=[k.name for k in o.data.shape_keys.key_blocks] if o.type == 'MESH' and o.data.shape_keys else [],
            anim=bool(o.animation_data and o.animation_data.action),
            hidden=o.hide_render,
        )
        if o.type in ('MESH', 'CURVE'):
            e = o.evaluated_get(dg)
            m = e.to_mesh()
            if m and len(m.vertices):
                m.calc_loop_triangles()
                w = [o.matrix_world @ v.co for v in m.vertices]
                q.update(
                    tris=len(m.loop_triangles),
                    lo=[round(min(v[i] for v in w), 3) for i in range(3)],
                    hi=[round(max(v[i] for v in w), 3) for i in range(3)],
                    area=round(sum(t.area for t in m.loop_triangles), 2),
                    mats=[k.material.name if k.material else None for k in o.material_slots],
                    cols=[a.name for a in m.color_attributes],
                    uv=len(m.uv_layers),
                )
            e.to_mesh_clear()
        R[o.name] = q
    M = {}
    for m in bpy.data.materials:
        p = [n for n in (m.node_tree.nodes if m.node_tree else []) if n.type == 'BSDF_PRINCIPLED']
        if p:
            b = p[0].inputs
            M[m.name] = {
                k: (
                    [round(x, 3) for x in b[k].default_value] if k == 'Base Color' else round(b[k].default_value, 3),
                    b[k].links[0].from_node.type if b[k].links else None,
                )
                for k in ('Base Color', 'Metallic', 'Roughness', 'Alpha')
            }
    return dict(obj=R, mat=M, actions=sorted(a.name for a in bpy.data.actions))


A = dump()
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)
bpy.context.view_layer.update()
B = dump()
a, b = A['obj'], B['obj']
print('READ only in the scene:', {k: v['type'] for k, v in a.items() if k not in b})
print('READ only in the file:', len([k for k in b if k not in a]), [k for k in b if k not in a][:8])
print('READ clips the same:', A['actions'] == B['actions'], B['actions'])
for k in a:
    if k in b:
        q = {
            x: (a[k].get(x), b[k].get(x)) for x in ('at', 'tris', 'lo', 'hi', 'area', 'keys', 'mats', 'cols') if a[k].get(x) != b[k].get(x)
        }
        if q:
            print('READ', k, q)
for k, v in A['mat'].items():
    if v != B['mat'].get(k):
        print('READ material', k, v, '->', B['mat'].get(k))
