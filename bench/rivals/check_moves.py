import bpy, sys, json

a = sys.argv[sys.argv.index('--') + 1 :]
want = json.load(open(a[1]))
bpy.ops.wm.open_mainfile(filepath=a[0])
bad = [
    k
    for k, p in want
    if k not in bpy.data.objects or max(abs(x - y) for x, y in zip(bpy.data.objects[k].matrix_world.translation, p)) > 1e-4
]
print('CHECK', json.dumps(dict(wanted=len(want), wrong=len(bad), objects=len(bpy.data.objects))))
