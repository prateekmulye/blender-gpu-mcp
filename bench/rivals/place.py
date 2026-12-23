"""python3 place.py product seed out.json
1 place 100 stones on the handoff's slope: height >= 0.2, 5 m from the origin, 1 m apart. Checked by the handoff's own validator.
2 raise the water to 0.7 with everything else the same: how many stones that were still legal stayed where they were?
3 by hand (the product's own tools) move one stone, tip one over, delete one; raise the water again to 0.7: which edits survive?"""

import sys, json, math, subprocess, time
from products import *
from placement_check import audit

V = [[-40, -40, -3.2], [40, -40, 4.8], [40, 40, 4.8], [-40, 40, -3.2]]
HERE = [0, 0, -30]


class PO(Ours):
    objs = True

    def scene(s):
        s.reset()
        s.m.call('toolsets', enable=['worlds', 'geometry'] if False else ['worlds'])
        s.need('mesh_from_data', name='Slope', vertices=V, faces=[[0, 1, 2, 3]])
        s.need('add_primitive', name='Stone', kind='ico_sphere', size=0.6, location=HERE)
        s.need(
            'mesh_from_data',
            name='Keepout',
            vertices=[
                [5 * math.cos(i * math.tau / 64) / math.cos(math.pi / 64), 5 * math.sin(i * math.tau / 64) / math.cos(math.pi / 64), -29]
                for i in range(64)
            ],
            faces=[list(range(64))],
        )

    def need(s, n, **a):
        try:
            return s.m.call(n, **a)
        except RuntimeError as e:
            if 'toolset' not in str(e).lower():
                raise
            import re

            s.m.call(
                'toolsets',
                enable=[
                    re.search(r"(\w+) toolset|toolset[^\w]+(\w+)", str(e)).group(1) or re.search(r"toolset[^\w]+(\w+)", str(e)).group(1)
                ],
            )
            return s.m.call(n, **a)

    def place(s, h, seed, again=False):
        s.m.call(
            'scatter',
            name='Rocks',
            surface='Slope',
            objects=['Stone'],
            count=100,
            min_distance=1,
            height=[h, 100],
            avoid=[dict(object='Keepout', distance=0)],
            scale=[1, 1],
            sink=0.3,
            seed=seed,
            replace=again,
        )  # sink: it rests the base on the ground, the contract asks for the origin

    def to_objects(s):
        s.m.call('scatter_to_objects', layer='Rocks')

    def move(s, n, p):
        s.m.call('transform', name=n, location=p)

    def tip(s, n):
        s.m.call('transform', name=n, rotation_deg=[90, 0, 0])

    def drop(s, n):
        s.m.call('delete_object', name=n)

    regen_note = 'scatter replace=true, then scatter_to_objects into a new collection'

    def regen(s, h, seed):
        s.place(h, seed, True)
        s.m.call('scatter_to_objects', layer='Rocks', collection='Rocks again')


class PE(El4):
    objs = False
    regen_note = 'no replace option: scatter again into a new collection (old copies stay)'

    def scene(s):
        s.m.call('object', action='create', kind='ico_sphere', name='Stone', location=HERE, options=dict(radius=0.3))
        s.m.call(
            'exec',
            code=f"""import bpy,math
def mk(n,v,z=None):
    m=bpy.data.meshes.new(n); m.from_pydata(v,[],[list(range(len(v)))]); o=bpy.data.objects.new(n,m); bpy.context.scene.collection.objects.link(o)
mk('Slope',{V!r}); mk('Keepout',[(5*math.cos(i*math.tau/64)/math.cos(math.pi/64),5*math.sin(i*math.tau/64)/math.cos(math.pi/64),-29) for i in range(64)])
for h in (.2,.7): x=(h-.8)*10; mk('Wet%g'%h,[(-41,-41,-29),(x,-41,-29),(x,41,-29),(-41,41,-29)])""",
        )

    # It has no height rule; on a plane slope an exclusion shape under the waterline says the same thing.
    def place(s, h, seed, coll='Rocks'):
        s.m.call(
            'object',
            action='scatter',
            objects=['Stone'],
            surface=['Slope'],
            exclude=['Keepout', 'Wet%g' % h],
            count=100,
            min_spacing=1,
            seed=seed,
            collection=coll,
        )

    def clear(s):
        s.m.call('exec', code="import bpy\nfor o in list(bpy.data.collections['Rocks'].objects): bpy.data.objects.remove(o)")

    def move(s, n, p):
        s.m.call('object', action='transform', objects=[n], location=p)

    def tip(s, n):
        s.m.call('object', action='transform', objects=[n], rotation=[90, 0, 0])

    def drop(s, n):
        s.m.call('object', action='delete', objects=[n])

    def regen(s, h, seed):
        s.place(h, seed, 'Rocks again')


class PD(Djeada):
    objs = False
    regen_note = "on_exists='replace'"

    def scene(s):
        s.reset()
        s.py(
            f"""import bpy
m=bpy.data.meshes.new('Slope'); m.from_pydata({V!r},[],[[0,1,2,3]]); bpy.context.scene.collection.objects.link(bpy.data.objects.new('Slope',m))
bpy.ops.mesh.primitive_ico_sphere_add(radius=.3,location=(0,0,-30)); bpy.context.object.name='Stone'; bpy.context.object.data.name='Stone'"""
        )

    def place(s, h, seed, again=False):
        s.recipe(
            'scatter-on-surface',
            surface='Slope',
            species=[dict(source='Stone', scale=[1, 1])],
            count=100,
            min_spacing=1,
            water_level=h,
            water_margin=0,
            exclude=[dict(circle=[0, 0, 5])],
            seed=seed,
            name='Rocks',
            on_exists='replace' if again else 'error',
        )

    def move(s, n, p):
        s.m.call('blender_object_translate', name=n, location=p)

    def tip(s, n):
        s.py(f"import bpy\nbpy.data.objects[{n!r}].rotation_euler=(1.5707963,0,0)")

    def drop(s, n):
        s.py(f"import bpy\nbpy.data.objects.remove(bpy.data.objects[{n!r}])")

    def regen(s, h, seed):
        s.place(h, seed, True)


class PM(Melih):
    """Its scatter has density and spacing but no count, height or keep-out, so only the rules it offers are asked for."""

    objs = False
    only_place = True

    def scene(s):
        s.reset()
        f = s.ws + '/start.blend'
        subprocess.run(
            [BL, '-b', '--factory-startup', '-P', os.path.dirname(os.path.abspath(__file__)) + '/mkslope.py', '--', f],
            stdout=subprocess.DEVNULL,
            check=True,
        )
        s.kids[-1].kill()
        s.m.close()
        os.remove(s.ws + '/ready')
        s.start(f)
        s.m.call('tools.categories.enable', categories=['geometry_nodes']) if False else None

    def place(s, h, seed, again=False):
        s.m.call('geometry_nodes.scatter', surface='Slope', source=dict(object='Stone'), density=100 / 6432, minimum_distance=1, seed=seed)


class POAny(PO):
    build = os.environ.get('OURS', 'c341b40')


P = dict(ours=POAny, ours_c341b40=PO, el4cteo=PE, djeada=PD, melihbozkurt10=PM)


def read(p, tag):
    f = p.save(tag)
    o = f'{p.ws}/{tag}.json'
    subprocess.run(
        [BL, '-b', '--factory-startup', '-P', os.path.dirname(os.path.abspath(__file__)) + '/readstones.py', '--', f, o],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=True,
    )
    return json.load(open(o))


def why(S, h):
    q = [s['at'] for s in S]
    bad = dict(
        count=len(q),
        too_low=sum(a[2] < h - 2e-4 for a in q),
        keep_out=sum(math.hypot(a[0], a[1]) < 5 - 2e-4 for a in q),
        too_close=sum(min([math.dist(a[:2], b[:2]) for j, b in enumerate(q) if j != i] or [9]) < 1 - 2e-4 for i, a in enumerate(q)),
    )
    try:
        v = audit(q)
        bad['handoff_validator'] = 'pass' if h == 0.2 else ('pass' if not bad['too_low'] else 'fail')
    except ValueError as e:
        bad['handoff_validator'] = str(e)
    return bad


def has(S, a, e=2e-3):
    return any(math.dist(a, s['at']) < e for s in S)


if __name__ == '__main__':
    k, seed, out = sys.argv[1], int(sys.argv[2]), sys.argv[3]
    r = dict(product=k, seed=seed)
    p = P[k]()
    T = time.perf_counter
    p.scene()
    t = T()
    p.place(0.2, seed)
    r['place_ms'] = (T() - t) * 1e3
    A = read(p, 'a')
    r['first'] = why(A, 0.2)
    if not getattr(p, 'only_place', 0):
        if k == 'el4cteo':
            p.clear()
        t = T()
        p.place(0.7, seed, **({} if k == 'el4cteo' else dict(again=True)))
        r['replace_ms'] = (T() - t) * 1e3
        B = read(p, 'b')
        r['raised'] = why(B, 0.7)
        legal = [s['at'] for s in A if s['at'][2] >= 0.7]
        r['still_legal'] = len(legal)
        r['stayed'] = sum(has(B, a) for a in legal)
        p.close()
        p = P[k]()
        p.scene()
        p.place(0.2, seed)
        if p.objs:
            p.to_objects()
        A = [s for s in read(p, 'c') if not s['instance']]
        far = sorted(A, key=lambda s: -s['at'][2])
        m, t_, d = far[0], far[1], far[2]
        to = [m['at'][0] - 0.5, m['at'][1], m['at'][2] + 2]
        p.move(m['name'], to)
        p.tip(t_['name'])
        p.drop(d['name'])
        r['edited'] = len(read(p, 'd'))
        try:
            p.regen(0.7, seed)
            r['regen'] = 'ok'
        except RuntimeError as e:
            r['regen'] = str(e)[:300]
        E = read(p, 'e')
        r['after'] = dict(
            total=len(E),
            moved_kept=has(E, to),
            moved_original_back=has(E, m['at']),
            tipped_kept=any(math.dist(t_['at'], s['at']) < 2e-3 and abs(s['up'][2]) < 0.1 for s in E),
            deleted_came_back=has(E, d['at']),
            too_low=sum(s['at'][2] < 0.7 - 2e-4 for s in E),
        )
        r['regen_note'] = p.regen_note
    p.close()
    json.dump(r, open(out, 'w'))
    print(json.dumps(r))
