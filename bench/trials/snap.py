"""Evaluator's own reader, plain Blender: python-free of any server. -- a.blend out.json"""

import bpy, sys, json, hashlib
from mathutils import Vector


def curves(o):
    ad = o.animation_data
    if not ad or not ad.action:
        return None
    r = {}
    for l in ad.action.layers:
        for st in l.strips:
            b = st.channelbag(ad.action_slot)
            for c in (b.fcurves if b else []):
                r[f'{c.data_path}[{c.array_index}]'] = [[round(k.co[0], 4), round(k.co[1], 5), k.interpolation] for k in c.keyframe_points]
    return r


def paint(m):
    if not m:
        return None
    r = dict(name=m.name)
    for n in (m.node_tree.nodes if m.node_tree else []):
        if n.type == 'BSDF_PRINCIPLED':
            r.update(
                color=[round(v, 4) for v in n.inputs['Base Color'].default_value],
                linked=n.inputs['Base Color'].is_linked,
                rough=round(n.inputs['Roughness'].default_value, 4),
            )
        if n.type == 'TEX_IMAGE':
            r['image'] = n.image.filepath.replace('\\', '/').split('/')[-1] if n.image else None
    return r


f, o = sys.argv[-2:]
bpy.ops.wm.open_mainfile(filepath=f, load_ui=False, use_scripts=False)
s = bpy.context.scene
s.frame_set(s.frame_start)
bpy.context.view_layer.update()
R = {}
for x in s.objects:
    bb = [x.matrix_world @ Vector(c) for c in x.bound_box]
    r = R[x.name] = dict(
        type=x.type,
        world=[round(v, 5) for row in x.matrix_world for v in row],
        parent=x.parent.name if x.parent else None,
        hide=[x.hide_viewport, x.hide_render],
        lock=list(x.lock_location),
        anim=curves(x),
        collections=sorted(c.name for c in x.users_collection),
        modifiers=[m.type for m in x.modifiers],
        constraints=[c.type for c in x.constraints],
    )
    if x.type == 'MESH':
        r.update(
            lo=[round(min(b[i] for b in bb), 5) for i in range(3)],
            hi=[round(max(b[i] for b in bb), 5) for i in range(3)],
            mesh=hashlib.sha1(
                repr([[round(c, 5) for c in v.co] for v in x.data.vertices] + [list(p.vertices) for p in x.data.polygons]).encode()
            ).hexdigest()[:12],
            paint=[paint(m.material) for m in x.material_slots],
        )
    if x.type == 'CAMERA':
        r.update(lens=round(x.data.lens, 4), clip=[x.data.clip_start, x.data.clip_end])
    if x.type == 'LIGHT':
        r.update(energy=round(x.data.energy, 4), color=[round(v, 4) for v in x.data.color])
json.dump(
    dict(
        objects=R,
        camera=s.camera.name if s.camera else None,
        range=[s.frame_start, s.frame_end],
        fps=s.render.fps,
        size=[s.render.resolution_x, s.render.resolution_y],
        engine=s.render.engine,
    ),
    open(o, 'w'),
    indent=0,
)
