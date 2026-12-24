"""overlaps.py exe : put copies where they run into things, one call at a time and in a batch, and check whether the tool's answer says so."""

import os, pathlib, sys, tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import operate as o

d = pathlib.Path(tempfile.mkdtemp())
start = d / 'start.blend'
(d / 'mk.py').write_text(f'''
import bpy
for x in list(bpy.data.objects): bpy.data.objects.remove(x)
def box(name, at, size, turn=0):
    bpy.ops.mesh.primitive_cube_add(size=1, location=at, rotation=(0, 0, turn)); b = bpy.context.object; b.name = name; b.scale = size
box("Floor", (0, 0, -.05), (20, 20, .1)); box("Shelf", (0, 3, .95), (3, .4, .1)); box("Post", (-5, 0, .5), (.3, .3, 1)); box("Plank", (5, 0, .5), (4, .1, 1), .785)
for i in range(4): box(f"Jar {{i + 1}}", (-1 + i * .3, 3, 1.15), (.2, .2, .3))
bpy.ops.mesh.primitive_torus_add(location=(0, -5, .3), major_radius=2, minor_radius=.2); bpy.context.object.name = "Ring"
bpy.ops.wm.save_as_mainfile(filepath={str(start)!r})''')
o.blender('-P', d / 'mk.py')


def copy(of, at):
    return [('add_primitive', dict(kind='copy', of=of, name='New', location=at))]


def then_move(of, at):
    return [('add_primitive', dict(kind='copy', of=of, name='New')), ('transform', dict(name='New', location=at))]


# what is tried, the calls, and whether the answer should warn about an overlap
CASES = [
    ('beside the row, clear', copy('Jar 1', [0.2, 3, 1.15]), False),
    ('5 cm into Jar 2 and Jar 3', copy('Jar 1', [-0.55, 3, 1.15]), True),
    ('exactly on Jar 2', copy('Jar 1', [-0.7, 3, 1.15]), True),
    ('10 cm into the shelf', copy('Jar 1', [0.75, 3, 1.05]), True),
    ('20 cm into the floor', copy('Post', [8, -8, 0.3]), True),
    ('beside a turned plank', copy('Post', [6.2, -1.2, 0.5]), False),
    ('in the middle of a ring', copy('Post', [0, -5, 0.5]), False),
    ('copied, then moved 5 cm into Jar 2 and Jar 3', then_move('Jar 1', [-0.55, 3, 1.15]), True),
]
right = total = 0
for batched in (False, True):
    for i, (what, calls, wanted) in enumerate(CASES):
        w = d / f'{"batch" if batched else "single"}{i}'
        (w / '.bgmcp').mkdir(parents=True)
        (w / '.bgmcp/autosave.blend').write_bytes(start.read_bytes())
        s = o.Srv(sys.argv[1], w, 'default', lambda q: 0)
        s.call('list_objects', {})
        if batched:
            ok, said = s.call('batch', dict(atomic=True, steps=[dict(name=n, args=a) for n, a in calls]))
        else:
            for n, a in calls:
                ok, said = s.call(n, a)
        s.close()
        warned = 'runs_into' in said
        total += 1
        right += ok and warned == wanted
        print('ok   ' if ok and warned == wanted else 'WRONG', 'batch ' if batched else 'single', what, '| warned' if warned else '| no warning', '' if ok else '| call failed: ' + said[:200])
print(f'{right} of {total} as wanted')
