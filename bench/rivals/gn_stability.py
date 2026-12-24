"""Native Geometry Nodes control: how much of a scatter survives an edit?"""

import bpy, json, sys, numpy as np, math

OUT = sys.argv[sys.argv.index('--') + 1]


def surface(n=40, bump=False, extra=False):
    # 80x80 m slope z=.1x+.8, n x n quads
    xs = list(np.linspace(-40, 40, n + 1))
    if extra:
        xs.insert(3, (xs[2] + xs[3]) / 2)  # one extra edge loop at the far (dry-less) side
    ys = list(np.linspace(-40, 40, n + 1))
    v = [(x, y, 0.1 * x + 0.8 + (1.5 * math.exp(-((x - 20) ** 2 + (y - 20) ** 2) / 18) if bump else 0)) for x in xs for y in ys]
    w = len(ys)
    f = [(i * w + j, (i + 1) * w + j, (i + 1) * w + j + 1, i * w + j + 1) for i in range(len(xs) - 1) for j in range(w - 1)]
    m = bpy.data.meshes.new('S')
    m.from_pydata(v, [], f)
    o = bpy.data.objects.new('S', m)
    bpy.context.scene.collection.objects.link(o)
    return o


def tree(mode, density, water):
    t = bpy.data.node_groups.new('T', 'GeometryNodeTree')
    t.interface.new_socket('Geometry', in_out='INPUT', socket_type='NodeSocketGeometry')
    t.interface.new_socket('Geometry', in_out='OUTPUT', socket_type='NodeSocketGeometry')
    N = t.nodes.new
    L = t.links.new
    i = N('NodeGroupInput')
    o = N('NodeGroupOutput')
    d = N('GeometryNodeDistributePointsOnFaces')
    d.distribute_method = mode
    d.inputs['Seed'].default_value = 4215
    if mode == 'POISSON':
        d.inputs['Distance Min'].default_value = 1.0
        d.inputs['Density Max'].default_value = density
    else:
        d.inputs['Density'].default_value = density
    # rules AFTER distribution, so points are tested one by one
    p = N('GeometryNodeInputPosition')
    s = N('ShaderNodeSeparateXYZ')
    L(p.outputs[0], s.inputs[0])
    c = N('FunctionNodeCompare')
    c.data_type = 'FLOAT'
    c.operation = 'LESS_THAN'
    L(s.outputs['Z'], c.inputs[0])
    c.inputs[1].default_value = water
    cb = N('ShaderNodeCombineXYZ')
    L(s.outputs['X'], cb.inputs[0])
    L(s.outputs['Y'], cb.inputs[1])
    ln = N('ShaderNodeVectorMath')
    ln.operation = 'LENGTH'
    L(cb.outputs[0], ln.inputs[0])
    c2 = N('FunctionNodeCompare')
    c2.data_type = 'FLOAT'
    c2.operation = 'LESS_THAN'
    L(ln.outputs['Value'], c2.inputs[0])
    c2.inputs[1].default_value = 5
    b = N('FunctionNodeBooleanMath')
    b.operation = 'OR'
    L(c.outputs[0], b.inputs[0])
    L(c2.outputs[0], b.inputs[1])
    g = N('GeometryNodeDeleteGeometry')
    g.domain = 'POINT'
    L(i.outputs[0], d.inputs['Mesh'])
    L(d.outputs['Points'], g.inputs['Geometry'])
    L(b.outputs[0], g.inputs['Selection'])
    v = N('GeometryNodePointsToVertices')
    L(g.outputs[0], v.inputs[0])
    L(v.outputs[0], o.inputs[0])
    return t


def points(mode, density, water, **k):
    o = surface(**k)
    m = o.modifiers.new('g', 'NODES')
    m.node_group = tree(mode, density, water)
    e = o.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
    n = len(e.vertices)
    co = np.empty(n * 3, np.float32)
    e.vertices.foreach_get('co', co)
    ids = np.empty(n, np.int32)
    e.attributes['id'].data.foreach_get('value', ids)
    bpy.data.objects.remove(o)
    return co.reshape(-1, 3), ids


res = []
for mode in ('RANDOM', 'POISSON'):
    base_d = 0.05 if mode == 'RANDOM' else 0.2
    P, I = points(mode, base_d, 0.2)
    dist = np.inf
    if len(P) > 1:
        D = np.hypot(P[:, None, 0] - P[None, :, 0], P[:, None, 1] - P[None, :, 1])
        np.fill_diagonal(D, 9e9)
        dist = float(D.min())
    base = {i: p for i, p in zip(I, P)}
    for name, kw, rule in [
        ('repeat', {}, None),
        ('waterline up 0.5 m', dict(water=0.7), lambda p: p[2] >= 0.7),
        ('density +50%', dict(density=base_d * 1.5), None),
        ('surface bump, same topology', dict(bump=True), None),
        ('one edge loop added at far side', dict(extra=True), lambda p: p[0] > -30),
    ]:
        a = dict(mode=mode, density=base_d, water=0.2)
        a.update(kw)
        Q, J = points(**a)
        new = {i: q for i, q in zip(J, Q)}
        keep = [i for i in base if rule is None or rule(base[i])]
        same = [i for i in keep if i in new and np.hypot(*(new[i][:2] - base[i][:2])) < 1e-3]
        res.append(
            dict(
                mode=mode,
                edit=name,
                before=len(P),
                after=len(Q),
                dup_ids=len(J) - len(new),
                should_survive=len(keep),
                survived_id_and_xy=len(same),
                pct=round(100 * len(same) / max(1, len(keep)), 1),
                min_spacing_before=round(dist, 3),
            )
        )
        print(res[-1])
json.dump(res, open(OUT, 'w'), indent=1)
