"""read_scene.py -- a.blend out.json : write down what an artist could notice in a .blend: places, shapes, paint, keys, materials, pictures, plants. Plain Blender, no add-on."""

import bpy, sys, json, hashlib, numpy as np

f, o = sys.argv[-2:]
bpy.ops.wm.open_mainfile(filepath=f, load_ui=False, use_scripts=False)
S = bpy.context.scene
S.frame_set(S.frame_start)
H = lambda b: hashlib.sha1(b).hexdigest()[:10]


def props(x, skip=()):
    r = {}
    for p in x.bl_rna.properties:
        if p.identifier in skip or p.type in ('POINTER', 'COLLECTION') or p.is_readonly:
            continue
        try:
            v = getattr(x, p.identifier)
        except Exception:
            continue
        if p.type == 'FLOAT':
            v = [round(float(q), 5) for q in np.array(v).ravel()] if getattr(p, 'is_array', 0) else round(v, 5)
        elif getattr(p, 'is_array', 0):
            v = list(v)
        r[p.identifier] = str(v)
    return r


def gin(m):
    if m.type != 'NODES' or not m.properties:
        return {}
    r = {'group': m.node_group and m.node_group.name}
    for p in m.properties.inputs.bl_rna.properties:
        if p.identifier in ('rna_type', 'name'):
            continue
        v = getattr(m.properties.inputs, p.identifier)
        v = getattr(v, 'value', None)
        r[p.identifier] = v.name if hasattr(v, 'name') else str(list(v) if hasattr(v, '__len__') and not isinstance(v, str) else v)
    return r


def tree(t):
    if not t:
        return None
    r = {}
    for n in t.nodes:
        q = [n.bl_idname]
        for i in n.inputs:
            if hasattr(i, 'default_value'):
                v = i.default_value
                q.append(
                    str([round(float(c), 5) for c in v])
                    if hasattr(v, '__len__') and not isinstance(v, str)
                    else (v.name if hasattr(v, 'name') else str(round(v, 5) if isinstance(v, float) else v))
                )
        if n.type in ('TEX_IMAGE', 'IMAGE_TEXTURE') and getattr(n, 'image', None):
            q.append(n.image.name)
        r[n.name] = q
    r['links'] = sorted(f'{l.from_node.name}.{l.from_socket.identifier}>{l.to_node.name}.{l.to_socket.identifier}' for l in t.links)
    return r


def attrs(d):
    r = {}
    for a in d.attributes:
        if a.name.startswith('.'):
            continue
        t = a.data_type
        k = {
            'FLOAT': ('value', 1, 'f4'),
            'INT': ('value', 1, 'i4'),
            'BOOLEAN': ('value', 1, '?'),
            'FLOAT_VECTOR': ('vector', 3, 'f4'),
            'FLOAT2': ('vector', 2, 'f4'),
            'FLOAT_COLOR': ('color', 4, 'f4'),
            'BYTE_COLOR': ('color', 4, 'f4'),
            'QUATERNION': ('value', 4, 'f4'),
        }.get(t)
        if not k:
            r[a.name] = t
            continue
        b = np.zeros(len(a.data) * k[1], k[2])
        a.data.foreach_get(k[0], b)
        r[a.name] = [t, len(a.data), H(b.tobytes())]
    return r


R = {}
for x in S.objects:
    r = dict(
        place=[round(v, 5) for q in x.matrix_world for v in q],
        custom={k: (x[k].to_dict() if hasattr(x[k], "to_dict") else str(x[k])[:200]) for k in x.keys()},
        coll=sorted(c.name for c in x.users_collection),
        slots=[(s.link, s.material.name if s.material else None) for s in x.material_slots],
        hide=[x.hide_viewport, x.hide_render],
        mods=[[m.type, m.name, props(m, ('execution_time',)), gin(m)] for m in x.modifiers],
    )
    if x.data:
        r['data'] = x.data.name
        r['dprops'] = props(x.data)
    if x.type == 'MESH':
        r['attrs'] = attrs(x.data)
        b = np.zeros(len(x.data.loops), 'i4')
        x.data.loops.foreach_get('vertex_index', b)
        r['shapekeys'] = (
            [[k.name, k.value, H(repr([[round(c, 4) for c in p.co] for p in k.data]).encode())] for k in x.data.shape_keys.key_blocks]
            if x.data.shape_keys
            else None
        )
        r['facemats'] = {i: sum(p.material_index == i for p in x.data.polygons) for i in {p.material_index for p in x.data.polygons}}
        r['cons'] = [c.type for c in x.constraints]
        r['parent'] = x.parent and x.parent.name
        r['faces'] = H(b.tobytes())
    if x.animation_data and x.animation_data.action:
        r['keys'] = {
            f'{c.data_path}[{c.array_index}]': [[tuple(np.round(k.co, 4)), k.interpolation] for k in c.keyframe_points].__repr__()
            for l in x.animation_data.action.layers
            for st in l.strips
            for cb in st.channelbags
            for c in cb.fcurves
        }
    R['obj ' + x.name] = r
for m in bpy.data.materials:
    R['mat ' + m.name] = dict(tree=tree(m.node_tree), users=m.users)
for g in bpy.data.node_groups:
    R['group ' + g.name] = dict(tree=tree(g))
for i in bpy.data.images:
    try:
        b = np.zeros(len(i.pixels), 'f4')
        i.pixels.foreach_get(b)
        R['image ' + i.name] = dict(size=list(i.size), pix=H(b.tobytes()), packed=bool(i.packed_file), file=i.filepath)
    except Exception as e:
        R['image ' + i.name] = str(e)
if S.world:
    R['world'] = dict(name=S.world.name, tree=tree(S.world.node_tree))
R['scene'] = dict(
    cam=S.camera and S.camera.name,
    p=props(S),
    r=props(S.render, ('filepath',)),
    libs=[l.filepath for l in bpy.data.libraries],
    missing=[i.name for i in bpy.data.images if i.source == 'FILE' and not i.packed_file and not i.has_data],
    texts=[t.name for t in bpy.data.texts],
    custom={k: H(str(S[k]).encode()) for k in S.keys()},
)
D = bpy.context.evaluated_depsgraph_get()
n = {}
for q in D.object_instances:
    if q.is_instance:
        k = 'inst ' + q.parent.name + ' <- ' + (q.object.data.name if q.object.data else q.object.name)
        n.setdefault(k, []).append(
            tuple(round(v, 3) for v in q.matrix_world.translation)
            + tuple(round(v, 3) for v in q.matrix_world.to_euler())
            + (round(q.matrix_world.to_scale()[0], 3),)
        )
for k, v in n.items():
    R[k] = dict(count=len(v), at=sorted(v) if len(v) < 3000 else H(repr(sorted(v)).encode()))
json.dump(R, open(o, 'w'), default=str)
