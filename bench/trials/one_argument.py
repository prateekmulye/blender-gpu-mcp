"""one_argument.py exe : change one thing on an artist-made scene with a single argument, then list everything else that changed (read by plain Blender)."""

import sys, json, pathlib, tempfile

sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
import operate as o

d = pathlib.Path(tempfile.mkdtemp())
(d / 'w/.bgmcp').mkdir(parents=True)
(d / 'mk.py').write_text(f'''
import bpy
S=bpy.context.scene; S.frame_start=10; S.frame_end=90; S.render.fps=25; S.frame_current=33
w=bpy.data.worlds.new("Dusk"); S.world=w; w.use_nodes=True; b=[n for n in w.node_tree.nodes if n.type=="BACKGROUND"][0]; b.inputs[0].default_value=(.3,.1,.05,1); b.inputs[1].default_value=.4
for x in list(bpy.data.objects): bpy.data.objects.remove(x)
l=bpy.data.lights.new("Key","AREA"); l.energy=70; l.color=(1,.6,.3); l.size=3; q=bpy.data.objects.new("Key",l); q.location=(4,1,3); S.collection.objects.link(q)
m=bpy.data.materials.new("Skin"); m.use_nodes=True; p=[n for n in m.node_tree.nodes if n.type=="BSDF_PRINCIPLED"][0]; p.inputs["Metallic"].default_value=.7; p.inputs["Roughness"].default_value=.15; p.inputs["Base Color"].default_value=(.2,.4,.6,1)
me=bpy.data.meshes.new("T"); me.from_pydata([(0,0,0),(1,0,0),(0,1,0)],[],[(0,1,2)]); me.materials.append(m); S.collection.objects.link(bpy.data.objects.new("Tri",me))
bpy.ops.wm.save_as_mainfile(filepath={str(d/'w/.bgmcp/autosave.blend')!r})''')
(d / 'rd.py').write_text('''
import bpy,sys,json
bpy.ops.wm.open_mainfile(filepath=sys.argv[-1]); S=bpy.context.scene; r=dict(range=[S.frame_start,S.frame_end],fps=S.render.fps,cur=S.frame_current,world=S.world.name if S.world else None)
if S.world:
    for n in S.world.node_tree.nodes:
        if n.type=="BACKGROUND": r["bg"]=[round(x,3) for x in n.inputs[0].default_value]+[round(n.inputs[1].default_value,3)]
for x in bpy.data.objects:
    if x.type=="LIGHT": r[x.name]=[x.data.type,round(x.data.energy,2),[round(v,2) for v in x.data.color],[round(v,2) for v in x.location],round(getattr(x.data,"size",0),2)]
    elif x.type=="MESH":
        k=x.material_slots[0].material; p=[n for n in k.node_tree.nodes if n.type=="BSDF_PRINCIPLED"][0]; r[x.name]=[k.name]+[[round(v,2) for v in p.inputs["Base Color"].default_value],round(p.inputs["Metallic"].default_value,2),round(p.inputs["Roughness"].default_value,2)]
print("READ"+json.dumps(r))''')
o.blender('-P', d / 'mk.py')
src = (d / 'w/.bgmcp/autosave.blend').read_bytes()
rd = lambda f: json.loads([l for l in o.blender('-P', d / 'rd.py', '--', f).stdout.splitlines() if l.startswith('READ')][0][4:])
base = rd(d / 'w/.bgmcp/autosave.blend')
print('base', base)
for i, (n, a) in enumerate(
    [
        ('set_world', dict(strength=0.8)),
        ('set_world', dict(color=[0, 0, 0.2])),
        ('set_timeline', dict(frame_end=120)),
        ('add_light', dict(name='Key', kind='area', energy=50)),
        ('set_material', dict(name='Tri', roughness=0.5)),
    ]
):
    w = d / f'w{i}'
    (w / '.bgmcp').mkdir(parents=True)
    (w / '.bgmcp/autosave.blend').write_bytes(src)
    s = o.Srv(sys.argv[1], w, 'default', lambda q: 0)
    s.call('list_objects', {})
    ok, t = s.call(n, a)
    s.call('save_blend', dict(output='o.blend'))
    s.close()
    x = rd(w / 'o.blend')
    print(n, a, ok, t[:200].replace('\n', ' '), 'CHANGED', {k: (base.get(k), x.get(k)) for k in {*x, *base} if x.get(k) != base.get(k)})
