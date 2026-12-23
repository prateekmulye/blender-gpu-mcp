"""Plain Blender, no server: the same moves in a script. blender -b --factory-startup -P control.py -- n rounds out"""

import bpy, sys, time, json, statistics as S

n, R, out = int(sys.argv[-3]), int(sys.argv[-2]), sys.argv[-1]
bpy.ops.wm.read_factory_settings(use_empty=True)
for i in range(n):
    bpy.ops.mesh.primitive_cube_add(size=0.1)
    bpy.context.object.name = f'item{i:04d}'
rows = []
for r in range(R + 1):
    for m in ('one', 'batch'):
        t = time.perf_counter()
        for i in range(n):
            bpy.data.objects[f'item{i:04d}'].location = (i * 0.25 + r, i * 0.5 + (m == 'one'), 1)
            if m == 'one':
                bpy.context.view_layer.update()
        bpy.context.view_layer.update()
        dt = time.perf_counter() - t
        rows.append(dict(product='plain_blender', n=n, round=r, mode=m, seconds=dt))
json.dump(rows, open(out, 'w'))
for m in ('one', 'batch'):
    z = [x['seconds'] for x in rows if x['mode'] == m and x['round']]
    print(f"CTRL n={n} {m} median {S.median(z)*1e3:.2f} ms")
