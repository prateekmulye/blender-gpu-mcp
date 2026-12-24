"""said.py exe : ask for deletes with the person's own words, and check that the tool carries out the clear ones and stops at the rest."""

import os, pathlib, sys, tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import operate as o

d = pathlib.Path(tempfile.mkdtemp())
start = d / 'start.blend'
(d / 'mk.py').write_text(f'''
import bpy
for x in list(bpy.data.objects): bpy.data.objects.remove(x)
def paint(name, color):
    m = bpy.data.materials.new(name); m.use_nodes = True
    next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED").inputs["Base Color"].default_value = (*color, 1); return m
red, brown = paint("Glaze", (.6, .03, .03)), paint("Clay", (.25, .12, .05))
def box(name, at, size, m):
    bpy.ops.mesh.primitive_cube_add(size=1, location=at); b = bpy.context.object; b.name = name; b.scale = size; b.data.materials.append(m)
box("Table", (0, 0, .4), (6, 2, .1), brown); box("Kettle", (2.5, 0, .6), (.3, .3, .3), brown)
for i in range(4): box("Mug" if not i else f"Mug.{{i:03d}}", (-2 + i * .4, 0, .55), (.2, .2, .2), red if i == 2 else brown)
for i in range(3): box("Bowl" if not i else f"Bowl.{{i:03d}}", (0 + i * .6, .5, .5), (.4, .4, .1), brown)
bpy.ops.wm.save_as_mainfile(filepath={str(start)!r})''')
o.blender('-P', d / 'mk.py')

RED, MUGS, BOWLS = ['Mug.002'], ['Mug', 'Mug.001', 'Mug.002', 'Mug.003'], ['Bowl', 'Bowl.001', 'Bowl.002']
# the person's words, what the agent tries to delete, and whether that should happen
CASES = [
    ('The red mug can go.', RED, True),
    ('DELETE THE RED MUG!', RED, True),
    ('Delete Mug.001', ['Mug.001'], True),
    ('Remove all the bowls.', BOWLS, True),
    ('', ['Kettle'], True),
    ('', RED, False),
    ('', BOWLS, False),
    ('The red mug can go.', ['Mug'], False),
    ('Take the bowl away.', ['Bowl'], False),
    ('Take the bowl away.', BOWLS, False),
    ('Remove both bowls.', ['Bowl', 'Bowl.001'], False),
    ('Delete the kettle.', ['Bowl'], False),
    ('Delete the mugs but keep the red one.', MUGS, False),
    ('Delete a mug, not the red one.', RED, False),
    ('Remove a mug other than the red one.', RED, False),
    ("Don't delete the red mug, delete another.", RED, False),
    ('Never touch the red mug.', RED, False),
    ('Leave the red mug, remove the one next to it.', RED, False),
    ('Move the red mug left and delete the one behind it.', RED, False),
]
right = 0
for i, (words, names, wanted) in enumerate(CASES):
    w = d / str(i)
    (w / '.bgmcp').mkdir(parents=True)
    (w / '.bgmcp/autosave.blend').write_bytes(start.read_bytes())
    s = o.Srv(sys.argv[1], w, 'default', lambda q: 0)
    s.call('list_objects', {})
    calls = [dict(name=n, **({'said': words} if words else {})) for n in names]
    if len(calls) == 1:
        done, answer = s.call('delete_object', calls[0])
    else:
        done, answer = s.call('batch', dict(atomic=True, steps=[dict(name='delete_object', args=c) for c in calls]))
    s.close()
    broken = not done and 'nothing was changed' not in answer
    right += done == wanted and not broken
    print('ok   ' if done == wanted and not broken else 'WRONG', repr(words), 'deleting', ', '.join(names), '| deleted' if done else '| stopped', answer[:200] if broken else '')
print(f'{right} of {len(CASES)} as wanted')
