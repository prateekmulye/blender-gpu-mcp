"""Can Blender's own library overrides carry artist edits over a regenerated layer?
stage gen A|B: write generated library; stage edit: link+override, edit by hand; stage check: reopen after regeneration."""

import bpy, sys, json, random, os

a = sys.argv[sys.argv.index('--') + 1 :]
stage = a[0]
D = a[1]
lib = D + '/gen.blend'
art = D + '/art.blend'


def pts(water):
    r = random.Random(1)
    out = []
    for i in range(140):
        x, y = r.uniform(-40, 40), r.uniform(-40, 40)
        z = 0.1 * x + 0.8
        if z >= water:
            out.append((f'Stone.{i:03d}', (x, y, z)))
    return out


if stage == 'gen':
    water, size = float(a[2]), float(a[3])
    bpy.ops.wm.read_factory_settings(use_empty=True)
    c = bpy.data.collections.new('Bank')
    bpy.context.scene.collection.children.link(c)
    bpy.ops.mesh.primitive_ico_sphere_add(radius=size)
    src = bpy.context.object
    m = src.data
    m.name = 'StoneMesh'
    bpy.data.objects.remove(src)
    mat = bpy.data.materials.new('Rock')
    m.materials.append(mat)
    for n, p in pts(water):
        o = bpy.data.objects.new(n, m)
        o.location = p
        c.objects.link(o)
    bpy.ops.wm.save_as_mainfile(filepath=lib)
    print('RES', json.dumps(dict(stage='gen', water=water, objects=len(c.objects))))
elif stage == 'edit':
    bpy.ops.wm.read_factory_settings(use_empty=True)
    s = bpy.context.scene
    with bpy.data.libraries.load(lib, link=True) as (f, t):
        t.collections = ['Bank']
    L = bpy.data.collections['Bank']
    s.collection.children.link(L)
    L.override_hierarchy_create(s, bpy.context.view_layer, do_fully_editable=True)
    ob = {o.name: o for o in s.objects if o.library is None and o.override_library}
    names = sorted(ob, key=lambda n: -ob[n].location.x)
    moved = ob[names[0]]
    moved.location = (30, 30, 9)
    moved.rotation_euler = (0, 0, 1)
    red = bpy.data.materials.new('ArtistRed')
    painted = ob[names[1]]
    painted.material_slots[0].link = 'OBJECT'
    painted.material_slots[0].material = red
    keyed = ob[names[2]]
    keyed.keyframe_insert('location', frame=1)
    keyed.location.z += 3
    keyed.keyframe_insert('location', frame=20)
    low = ob[min(ob, key=lambda n: ob[n].location.x)]
    low.location.z += 2  # edited stone that the waterline will remove
    gone = ob[names[3]]
    gname = gone.name
    gone.hide_viewport = True
    gone.hide_render = True
    lamp = bpy.data.objects.new('ArtistLantern', None)
    lamp.location = (1, 2, 3)
    s.collection.objects.link(lamp)
    json.dump(dict(moved=moved.name, painted=painted.name, keyed=keyed.name, low=low.name, hidden=gname), open(D + '/edits.json', 'w'))
    bpy.ops.wm.save_as_mainfile(filepath=art)
    print('RES', json.dumps(dict(stage='edit', objects=len(ob), edited=[moved.name, painted.name, keyed.name, low.name, gname])))
else:
    E = json.load(open(D + '/edits.json'))
    bpy.ops.wm.open_mainfile(filepath=art)
    O = bpy.data.objects
    g = lambda k: next((o for o in O if o.name == E[k] and o.library is None), None)
    local = [o for o in O if o.library is None and o.name.startswith('Stone')]
    r = dict(
        stage='check',
        local_stones=len(local),
        linked=len([o for o in O if o.library]),
        dims=[round(v, 3) for v in (g('hidden').dimensions if g('hidden') else [])],
    )
    r['moved_kept'] = bool(g('moved')) and [round(v, 2) for v in g('moved').location] == [30, 30, 9]
    r['paint_kept'] = bool(g('painted')) and g('painted').material_slots[0].material.name == 'ArtistRed'
    k = g('keyed')
    r['keys_kept'] = bool(k and k.animation_data and k.animation_data.action)
    r['hidden_kept'] = bool(g('hidden')) and g('hidden').hide_render
    l = g('low')
    r['edited_stone_whose_source_is_gone'] = (
        'present at %s, in scene=%s, missing_ref=%s'
        % (
            [round(v, 2) for v in l.location],
            l.name in bpy.context.scene.objects,
            l.override_library is None or l.override_library.reference is None or l.override_library.reference.is_missing,
        )
        if l
        else 'deleted'
    )
    r['lantern'] = 'ArtistLantern' in O
    print('RES', json.dumps(r))
