"""One adapter per product. Every adapter offers the same verbs; none reads another's internals."""

import os, sys, json, time, subprocess, tempfile, socket, pathlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from mcpc import Mcp

BL = os.environ.get('BLENDER_PATH', '/opt/blender53/blender')
C = os.environ.get('COMP', '/opt/comp')


def port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    p = s.getsockname()[1]
    s.close()
    return p


def chunks(x, n):
    return [x[i : i + n] for i in range(0, len(x), n)]


class Base:
    note = ''
    log = None

    def __init__(s):
        s.ws = tempfile.mkdtemp(prefix='bench-')
        s.kids = []
        s.log = s.ws + '/server.log'
        s.start()

    def kid(s, cmd, env=None):
        s.kids.append(
            subprocess.Popen(cmd, stdout=open(s.ws + '/blender.log', 'ab'), stderr=subprocess.STDOUT, env={**os.environ, **(env or {})})
        )

    def wait(s, f, t=60):
        end = time.time() + t
        while time.time() < end:
            try:
                if f():
                    return
            except Exception:
                pass
            time.sleep(0.1)
        raise RuntimeError('not ready: ' + open(s.ws + '/blender.log').read()[-800:])

    def close(s):
        s.m.close()
        for k in s.kids:
            k.kill()
            k.wait()


class Ours(Base):
    build = 'c341b40'
    batch = 50

    def start(s):
        s.m = Mcp([f'{C}/ours/{s.build}', 'serve', '--workspace', s.ws], log=s.log)
        s.m.call('blender_status')

    def reset(s):
        s.m.call('reset_scene')

    def cubes(s, n):
        for c in chunks(range(n), 50):
            s.m.call('batch', steps=[dict(tool='add_primitive', args=dict(name=f'item{i:04d}', kind='cube', size=0.1)) for i in c])

    def move1(s, k, p):
        s.m.call('transform', name=k, location=p)

    def moveN(s, kp):
        for c in chunks(kp, s.batch):
            s.m.call('batch', steps=[dict(tool='transform', args=dict(name=k, location=p)) for k, p in c])

    def save(s, tag):
        s.m.call('save_blend', output=tag + '.blend')
        return f'{s.ws}/{tag}.blend'


class OursOld(Ours):
    build = '80999d7'


class OursAny(Ours):
    build = os.environ.get('OURS', 'c341b40')  # any other build of ours: OURS=<commit>


class El4(Base):
    def start(s):
        s.m = Mcp(
            [f'{C}/el4cteo/target/release/rust-blender-mcp', '--blender', BL, '--factory-startup', '--exec', 'full'],
            env=dict(BMCP_BRIDGE_DIR='', XDG_RUNTIME_DIR=s.ws, HOME=s.ws),
            log=s.log,
        )
        s.m.call('session', action='launch', headless=True, factory_startup=True)
        s.reset()

    def reset(s):
        s.m.call('file', action='new', empty=True, discard_changes=True)

    def cubes(s, n):
        for c in chunks(range(n), 200):
            s.m.call(
                'batch',
                steps=[dict(op='object', args=dict(action='create', kind='cube', name=f'item{i:04d}', options=dict(size=0.1))) for i in c],
            )

    def move1(s, k, p):
        s.m.call('object', action='transform', objects=[k], location=p)

    def moveN(s, kp):
        for c in chunks(kp, 200):
            s.m.call('batch', steps=[dict(op='object', args=dict(action='transform', objects=[k], location=p)) for k, p in c])

    def save(s, tag):
        p = f'{s.ws}/{tag}.blend'
        s.m.call('file', action='save_copy', path=p)
        return p


class Melih(Base):
    def start(s, file=None):
        p = str(port())
        r = s.ws + '/ready'
        s.m = Mcp(
            [f'{C}/melihbozkurt10/target/release/blender-mcp'],
            env=dict(BLENDER_MCP_PORT=p, BLENDER_MCP_WORKSPACE=s.ws, BLENDER_MCP_EAGER_TOOLS='1', BLENDER_MCP_LOG='error'),
            log=s.log,
        )
        s.kid(
            [
                BL,
                '--background',
                '--factory-startup',
                *([file] if file else []),
                '--python',
                f'{C}/melihbozkurt10/scripts/run_bridge.py',
                '--',
                '--port',
                p,
                '--seconds',
                '3000',
                '--ready-file',
                r,
            ]
        )
        s.wait(lambda: os.path.exists(r))
        s.m.call('blender.status')

    def names(s):
        out = []
        c = None
        while True:
            t = json.loads(s.m.call('object.list', limit=1000, **(dict(cursor=c) if c else {})))
            L = t.get('objects') or t.get('items') or t.get('data', {}).get('objects', [])
            out += [o['name'] for o in L]
            c = t.get('next_cursor')
            if not c or not L or len(L) < 1000:
                return out

    def reset(s):
        for c in chunks(s.names(), 100):
            s.m.call('batch.execute', operations=[dict(op='object.delete', args=dict(objects=c))])

    def cubes(s, n):
        # Creating about 60+ objects through this server loses a reply (melih_batch.py), so the untimed setup scene is made by plain Blender and its bridge is started on that file.
        f = s.ws + '/start.blend'
        subprocess.run([BL, '-b', '--factory-startup', '-P', HERE + '/mkcubes.py', '--', str(n), f], stdout=subprocess.DEVNULL, check=True)
        s.kids[-1].kill()
        s.m.close()
        os.remove(s.ws + '/ready')
        s.start(f)

    def move1(s, k, p):
        s.m.call('object.transform', object=k, location=dict(x=p[0], y=p[1], z=p[2]))

    def moveN(s, kp):
        for c in chunks(kp, s.B):
            s.m.call(
                'batch.execute',
                operations=[dict(op='object.transform', args=dict(object=k, location=dict(x=p[0], y=p[1], z=p[2]))) for k, p in c],
            )

    B = 50  # 100 loses the reply here: see melih_batch.py

    def save(s, tag):
        s.m.call('file.save', destination=dict(root='project', path=tag + '.blend'))
        return str(next(pathlib.Path(s.ws).rglob(tag + '.blend')))


class Djeada(Base):
    def start(s):
        p = str(port())
        tok = s.ws + '/token'
        e = dict(BLENDER_MCP_PORT=p, BLENDER_MCP_TOKEN='bench-token-0123456789abcdef0123456789abcdef', HARNESS_LIFETIME='3000', HOME=s.ws)
        s.kid([BL, '--background', '--factory-startup', '--python', f'{C}/djeada/tests/integration/blender_bridge_harness.py'], e)
        s.wait(lambda: 'BRIDGE_READY' in open(s.ws + '/blender.log').read())
        s.m = Mcp(
            [f'{C}/djeada/.v/bin/python', '-m', 'blender_mcp_server'], env=dict(e, PYTHONPATH=f'{C}/djeada/src:{C}/djeada'), log=s.log
        )
        s.m.call('blender_status')

    def py(s, code, **a):
        return s.m.call('blender_python_exec', code=code, args=a)

    def recipe(s, r, **a):
        return s.m.call('blender_recipe_run', recipe=r, arguments=a)

    def reset(s):
        s.py(
            'import bpy\nfor o in list(bpy.data.objects): bpy.data.objects.remove(o)\nfor c in list(bpy.data.collections): bpy.data.collections.remove(c)'
        )

    def cubes(s, n):
        s.at = {}
        for c in chunks(range(n), 32):
            s.m.call(
                'blender_scene_execute_batch',
                commands=[dict(command='object.create_mesh', params=dict(type='cube', name=f'item{i:04d}', size=0.1)) for i in c],
            )

    def move1(s, k, p):
        s.m.call('blender_object_translate', name=k, location=p)

    def moveN(s, kp):
        for c in chunks(kp, s.B):
            s.m.call(
                'blender_scene_execute_batch', commands=[dict(command='object.translate', params=dict(name=k, location=p)) for k, p in c]
            )

    B = 32

    def save(s, tag):
        p = f'{s.ws}/{tag}.blend'
        s.m.call('blender_project_save', filepath=p, overwrite=True)
        return p


class Frugal(Base):
    def start(s):
        d = s.ws + '/connection.json'
        s.kid(
            [
                BL,
                '--background',
                '--factory-startup',
                '--python',
                f'{C}/mohakmalviya/scripts/blender_host.py',
                '--',
                '--connection',
                d,
                '--output',
                s.ws + '/out',
                '--stop',
                s.ws + '/stop',
            ]
        )
        s.wait(lambda: os.path.exists(d))
        s.m = Mcp(
            [f'{C}/mohakmalviya/.v/bin/python', '-c', 'from compact_mcp.server import main;main()'],
            env=dict(PYTHONPATH=f'{C}/mohakmalviya/src', BLENDER_COMPACT_CONNECTION=d),
            log=s.log,
        )

    def ex(s, steps):
        r = s.m.call('execute', steps=steps)
        if '"ok":true' not in r.replace(' ', '').lower():
            raise RuntimeError(r[:500])
        return r

    def reset(s):
        s.ex([dict(op='python', code='for o in list(bpy.data.objects): bpy.data.objects.remove(o)')])

    def cubes(s, n):
        for c in chunks(range(n), 100):
            s.ex([dict(op='primitive', name=f'item{i:04d}', kind='cube', scale=[0.05] * 3) for i in c])

    def move1(s, k, p):
        s.ex([dict(op='transform', name=k, location=p)])

    def moveN(s, kp):
        for c in chunks(kp, 100):
            s.ex([dict(op='transform', name=k, location=p) for k, p in c])

    def save(s, tag):
        p = f'{s.ws}/{tag}.blend'
        s.ex([dict(op='python', code=f'bpy.ops.wm.save_as_mainfile(filepath={p!r},copy=True)')])
        return p


class FrugalPy(Frugal):
    """Model-written Python through one call: the 'just let it script' control, over MCP."""

    def moveN(s, kp):
        s.ex(
            [
                dict(
                    op='python',
                    params=dict(m=kp),
                    code='for k,p in params["m"]: bpy.data.objects[k].location=p\nbpy.context.view_layer.update()',
                )
            ]
        )


ALL = dict(
    ours=OursAny,
    ours_c341b40=Ours,
    ours_80999d7=OursOld,
    el4cteo=El4,
    melihbozkurt10=Melih,
    djeada=Djeada,
    frugal=Frugal,
    frugal_python=FrugalPy,
)
