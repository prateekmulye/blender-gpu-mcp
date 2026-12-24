"""blender -b --factory-startup -P read_material.py -- before.blend after.blend ... : every material setting and a render, compared with the first file."""

import bpy, sys, os
import numpy as np


def val(v):
    try:
        return [round(float(x), 5) for x in v]
    except TypeError:
        return round(v, 5) if isinstance(v, float) else str(v)


def tree(t):
    R = {}
    for n in t.nodes:
        q = dict(
            type=n.bl_idname,
            mute=n.mute,
            label=n.label,
            parent=n.parent.name if n.parent else None,
            loc=val(n.location),
            ins={i.identifier: (val(i.default_value) if hasattr(i, 'default_value') else None) for i in n.inputs},
        )
        if n.type == 'VALTORGB':
            q['ramp'] = [(round(e.position, 4), val(e.color)) for e in n.color_ramp.elements]
        if n.type == 'CURVE_RGB':
            q['curve'] = [[val(p.location) for p in c.points] for c in n.mapping.curves]
        if n.type == 'GROUP':
            q['group'] = n.node_tree.name
        R[n.name] = q
    R['links'] = sorted((l.from_node.name, l.from_socket.identifier, l.to_node.name, l.to_socket.identifier) for l in t.links)
    return R


def anim(x):
    d = x.animation_data
    if not d:
        return None
    r = dict(
        drivers=[
            (f.data_path, f.driver.expression, [(v.name, v.targets[0].id.name, v.targets[0].data_path) for v in f.driver.variables])
            for f in d.drivers
        ],
        action=d.action.name if d.action else None,
    )
    if d.action:
        r['keys'] = [
            (c.data_path, [val(k.co) for k in c.keyframe_points])
            for l in d.action.layers
            for s in l.strips
            for b in s.channelbags
            for c in b.fcurves
        ]
    return r


F = {}
for f in sys.argv[sys.argv.index('--') + 1 :]:
    bpy.ops.wm.open_mainfile(filepath=f, use_scripts=False)
    S = bpy.context.scene
    R = dict(
        mats={
            m.name: dict(
                tree=tree(m.node_tree),
                anim=anim(m.node_tree),
                users=m.users,
                diffuse=val(m.diffuse_color),
                props={k: str(m[k])[:200] for k in m.keys() if not k.startswith('bgmcp')},
            )
            for m in bpy.data.materials
            if m.node_tree
        },
        groups={g.name: tree(g) for g in bpy.data.node_groups},
        objs={
            o.name: [val(o.matrix_world.translation), [s.material.name if s.material else None for s in o.material_slots]]
            for o in S.objects
        },
        frame=S.frame_current,
        engine=S.render.engine,
    )
    S.render.engine = 'CYCLES'
    S.cycles.samples = 16
    S.cycles.seed = 1
    S.cycles.use_denoising = False
    S.render.resolution_x = 320
    S.render.resolution_y = 160
    S.render.resolution_percentage = 100
    S.view_settings.view_transform = 'Standard'
    S.render.filepath = os.path.splitext(os.path.abspath(f))[0] + '.png'
    bpy.ops.render.render(write_still=True)
    i = bpy.data.images.load(S.render.filepath)
    a = np.empty(320 * 160 * 4, 'f')
    i.pixels.foreach_get(a)
    R['px'] = a.reshape(160, 320, 4)[::-1, :, :3]
    F[f] = R


def d(a, b, p=''):
    if isinstance(a, dict) and isinstance(b, dict):
        return [
            q
            for k in sorted({*a, *b})
            for q in (d(a[k], b[k], p + '/' + k) if k in a and k in b else [(p + '/' + k, 'GONE' if k in a else 'NEW')])
        ]
    return [] if a == b else [(p, str(a)[:160], str(b)[:160])]


K = list(F)
base = F[K[0]]
for f in K[1:]:
    q = F[f]
    x = dict(q)
    y = dict(base)
    u, v = x.pop('px'), y.pop('px')
    D = np.abs(u - v)
    print(
        'RD ==',
        K[0],
        f,
        'left half (Jug) mean diff',
        round(float(D[:, :160].mean()), 5),
        'right half (Bowl)',
        round(float(D[:, 160:].mean()), 5),
    )
    for z in d(y, x):
        print('RD   ', *map(str, z))
