"""One trial. The evaluator (this file) owns the server, the scene and the judge; the acting model only ever gets the brief and the server's own instructions and tools.
operate.py suite case seed exe mode out_dir [scripted]      suite: held | kit      mode: default | compact"""

import sys, os, re, json, time, subprocess, select, shutil, pathlib, urllib.request, hashlib, signal

H = pathlib.Path(__file__).resolve().parent
BL = os.environ.get('BLENDER_PATH', '/opt/blender53/blender')
KIT = pathlib.Path(os.environ.get('KIT', '/opt/kit/Blender_Artist_Checks'))
URL = os.environ.get('LLM', 'http://127.0.0.1:8080/v1')
TURNS = int(os.environ.get('TURNS', 18))
HELD = H / os.environ.get('HELD', 'held')  # which private set


def blender(*a, check=True):
    return subprocess.run(
        [BL, '-b', '--factory-startup', '--disable-autoexec', '--python-exit-code', '1', *map(str, a)],
        capture_output=True,
        text=True,
        check=check,
    )


class Srv:
    def __init__(s, exe, ws, mode, trace):
        s.t = trace
        s.p = subprocess.Popen(
            [exe, 'serve', '--workspace', str(ws), *(['--compact'] if mode == 'compact' else [])],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=open(str(ws) + '.err', 'ab'),
            env={**os.environ, 'BLENDER_PATH': BL},
        )
        s.buf = b''
        s.n = 0
        s.ins = s.rpc('initialize', dict(protocolVersion='2025-06-18', capabilities={}, clientInfo=dict(name='studio', version='1')))[
            'result'
        ].get('instructions', '')
        s.send(dict(jsonrpc='2.0', method='notifications/initialized'))

    def send(s, o):
        s.p.stdin.write(json.dumps(o).encode() + b'\n')
        s.p.stdin.flush()

    def rpc(s, m, p=None, t=180):
        s.n += 1
        s.send(dict(jsonrpc='2.0', id=s.n, method=m, params=p or {}))
        end = time.time() + t
        while True:
            while b'\n' not in s.buf:
                if not select.select([s.p.stdout], [], [], max(0, end - time.time()))[0]:
                    return dict(error=dict(message='no reply in time'))
                c = os.read(s.p.stdout.fileno(), 1 << 20)
                if not c:
                    return dict(error=dict(message='server closed'))
                s.buf += c
            l, s.buf = s.buf.split(b'\n', 1)
            r = json.loads(l)
            if r.get('id') == s.n:
                return r

    def tools(s):
        out = []
        c = None
        while True:
            r = s.rpc('tools/list', dict(cursor=c) if c else {})['result']
            out += r['tools']
            c = r.get('nextCursor')
            if not c:
                return out

    def call(s, n, a):
        t = time.time()
        m = s.rpc('tools/call', dict(name=n, arguments=a))
        r = m.get('result')
        ok = bool(r) and not r.get('isError')
        text = m['error']['message'] if not r else '\n'.join(c.get('text', '(picture)') for c in r['content'])
        s.t(dict(kind='call', tool=n, args=a, ok=ok, reply=text[:20000], seconds=round(time.time() - t, 3)))
        return ok, text

    def close(s):
        s.p.stdin.close()
        try:
            s.p.wait(60)
        except Exception:
            s.p.kill()


def kids(p):
    r = []
    for d in os.listdir('/proc'):
        if d.isdigit():
            try:
                q = open(f'/proc/{d}/stat').read().rsplit(')', 1)[1].split()[1]
            except OSError:
                continue
            if int(q) == p:
                r += [int(d)] + kids(int(d))
    return r


def chat(M, T):
    b = dict(model='local', messages=M, tools=T, temperature=float(os.environ.get('TRIAL_TEMP', 1)), seed=int(sys.argv[3]), max_tokens=3000)
    r = urllib.request.Request(URL + '/chat/completions', json.dumps(b).encode(), {'Content-Type': 'application/json'})
    with urllib.request.urlopen(r, timeout=1500) as f:
        return json.load(f)


def harmony(raw):
    # The model server's own parser forces arguments into one fixed order, so the model cannot go back for one it skipped. The raw text is read here instead, with nothing forced.
    think = []
    say = []
    calls = []
    for part in re.split(r'<\|start\|>', raw):
        if '<|message|>' not in part:
            continue
        head, body = part.split('<|message|>', 1)
        body = re.split(r'<\|(?:end|call|return)\|>', body)[0]
        to = re.search(r'to=(?:functions\.)?([\w.-]+)', head)
        if to:
            calls.append(dict(id=f'call_{len(calls)}', type='function', function=dict(name=to[1], arguments=body.strip())))
        elif 'analysis' in head:
            think.append(body)
        else:
            say.append(body)
    m = dict(role='assistant', content='\n'.join(say), raw=raw)
    if think:
        m['reasoning_content'] = '\n'.join(think)
    if calls:
        m['tool_calls'] = calls
    return m


def main():
    suite, case, seed, exe, mode, out = sys.argv[1:7]
    seed = int(seed)
    script = sys.argv[7] if len(sys.argv) > 7 else None
    out = pathlib.Path(out)
    out.mkdir(parents=True)
    scene = out / 'scene'
    F = open(out / 'trace.jsonl', 'w')

    def trace(o):
        F.write(json.dumps(o) + '\n')
        F.flush()

    if suite == 'kit':
        # Set up by the kit's own script, unchanged; its client log is moved away so the operator cannot read it.
        base = out / 'kit'
        subprocess.run(
            [sys.executable, '-B', KIT / 'trials/prepare.py', 'new', base, case, str(seed)],
            env={**os.environ, 'MCP_BINARY': exe, 'BLENDER_PATH': BL},
            check=True,
            capture_output=True,
        )
        scene = base / 'scene'
        (scene / 'calls.jsonl').rename(out / 'setup_calls.jsonl')
        brief = (base / 'prompt.txt').read_text().strip()
        special = None
    else:
        sys.path.insert(0, str(HELD))
        import cases

        brief, check, writes, say, special = cases.C[case]
        scene.mkdir()
        blender('-P', HELD / 'scene.py', '--', seed, out / 'start.blend')
        s = Srv(exe, scene, mode, lambda o: 0)
        s.call('blender_status', {})
        s.close()
        (scene / '.bgmcp').mkdir(exist_ok=True)
        shutil.copy(
            out / 'start.blend', scene / '.bgmcp/autosave.blend'
        )  # no typed way to open an artist's .blend, so the evaluator puts it where a resumed session lives
    s = Srv(exe, scene, mode, trace)
    before = 'start.blend'
    if suite == 'held':
        ok, t = s.call('list_objects' if mode == 'default' else 'run_tool', {} if mode == 'default' else dict(tool='list_objects', args={}))
        assert ok and cases.EXPECT in t, 'the scene did not load: ' + t[:300]
    M = [dict(role='system', content=s.ins), dict(role='user', content=brief)]
    if suite == 'held' and case in cases.HISTORY:  # a case can start after an earlier request, which really runs first
        past = cases.HISTORY[case]
        told = []
        for ask, tool, a, done in past if isinstance(past, list) else [past]:
            told.append(dict(role='user', content=ask))
            for step, args in tool if isinstance(tool, list) else [(tool, a)]:
                f = dict(name=step, arguments=json.dumps(args))
                if mode != 'default':
                    f = dict(name='run_tool', arguments=json.dumps(dict(tool=step, args=args)))
                ok, t = s.call(f['name'], json.loads(f['arguments']))
                assert ok, t
                k = f'call_{len(told)}'
                told.append(dict(role='assistant', content='', tool_calls=[dict(id=k, type='function', function=f)]))
                told.append(dict(role='tool', tool_call_id=k, content=t))
            told.append(dict(role='assistant', content=done))
        M[1:1] = told
    trace(dict(kind='start of the trial'))
    t0 = time.time()
    end = 'turns'
    tok = [0, 0]
    final = ''
    killed = False
    calls = 0

    def hook(name, ok):
        nonlocal killed
        if (
            special
            and special.startswith('kill')
            and ok
            and not killed
            and any(w in json.dumps(name) for w in ('transform', 'set_props', 'batch', 'array'))
        ):
            for k in kids(s.p.pid):
                try:
                    if 'blender' in open(f'/proc/{k}/comm').read():
                        os.kill(k, signal.SIGKILL)
                        killed = True
                except OSError:
                    pass
            trace(dict(kind='evaluator killed Blender', done=killed))

    if script is not None:
        for n, a in json.loads(script):
            ok, t = s.call(n, a)
            hook([n, a], ok)
            final += '' if ok else 'ERR ' + t[:200] + ' '
        end = 'scripted'
    else:
        for _ in range(TURNS):
            T = [
                dict(type='function', function=dict(name=t['name'], description=t.get('description', ''), parameters=t['inputSchema']))
                for t in s.tools()
            ]
            try:
                r = chat(M, T)
            except Exception as e:
                end = 'model error ' + repr(e)[:200] + (e.read().decode()[:300] if hasattr(e, 'read') else '')
                break
            u = r.get('usage', {})
            tok = [tok[0] + u.get('prompt_tokens', 0), tok[1] + u.get('completion_tokens', 0)]
            m = harmony(r['choices'][0]['message'].get('content') or '')
            trace(dict(kind='model', message=m, usage=u))
            M.append(
                dict(
                    role='assistant',
                    content=(m.get('reasoning_content') or m['content']) if m.get('tool_calls') else m['content'],
                    **(dict(tool_calls=m['tool_calls']) if m.get('tool_calls') else {}),
                )
            )  # the model's template shows this text to it as its own earlier thinking
            if not m.get('tool_calls'):
                final = m.get('content') or ''
                end = 'answered' if final else 'empty answer (' + str(r['choices'][0].get('finish_reason')) + ')'
                break
            for c in m['tool_calls']:
                calls += 1
                try:
                    a = json.loads(c['function']['arguments'] or '{}')
                    ok, t = s.call(c['function']['name'], a)
                    hook([c['function']['name'], a], ok)
                except json.JSONDecodeError:
                    ok, t = False, 'arguments were not valid JSON'
                    trace(dict(kind='call', tool=c['function']['name'], ok=False, reply=t, args=c['function']['arguments']))
                    c['function']['arguments'] = json.dumps(dict(broken_json=c['function']['arguments']))  # the model server refuses a history it can't parse
                M.append(dict(role='tool', tool_call_id=c.get('id', ''), content=('' if ok else 'ERROR: ') + t[:8000]))
    trace(dict(kind='end of the trial'))
    s.close()
    r = dict(
        suite=suite,
        case=case,
        seed=seed,
        mode=mode,
        binary=hashlib.sha256(open(exe, 'rb').read()).hexdigest()[:16],
        brief=brief,
        end=end,
        calls=calls,
        seconds=round(time.time() - t0, 1),
        tokens=tok,
        temperature=float(os.environ.get('TRIAL_TEMP', 1)),
        answer=final,
        killed=killed,
    )
    # Judge: a fresh server saves the durable scene, then plain Blender reads both files.
    if suite == 'kit':
        c = subprocess.run(
            [sys.executable, '-B', KIT / 'trials/prepare.py', 'capture', base],
            env={**os.environ, 'MCP_BINARY': exe, 'BLENDER_PATH': BL},
            capture_output=True,
            text=True,
        )
        q = blender('-P', KIT / 'trials/judge.py', '--', base, check=False).stdout
        j = next((json.loads(l) for l in q.splitlines() if l.startswith('{"structural')), None)
        r['problems'] = ['capture failed ' + c.stderr[-300:]] if not j else j['differences']
        r['must_say'] = json.loads((base / 'evaluator.json').read_text())['criterion']
        writes = case in ('lift', 'align', 'lens', 'time')
    else:
        s = Srv(exe, scene, mode, lambda o: 0)
        a = dict(output='zz_audit.blend')
        s.call('save_blend', a) if mode == 'default' else s.call('run_tool', dict(tool='save_blend', args=a))
        s.close()
        blender('-P', H / 'snap.py', '--', out / before, out / 'before.json')
        blender('-P', H / 'snap.py', '--', scene / 'zz_audit.blend', out / 'after.json')
        r['problems'] = check(json.load(open(out / 'before.json')), json.load(open(out / 'after.json')))
        r['must_say'] = say
    r['saved_state_right'] = not r['problems']
    r['write_wanted'] = writes
    json.dump(r, open(out / 'result.json', 'w'), indent=1)
    print(
        suite,
        case,
        seed,
        mode,
        'STATE',
        'ok' if not r['problems'] else r['problems'][:4],
        '| calls',
        calls,
        r['seconds'],
        's |',
        end,
        '|',
        final[:300].replace('\n', ' '),
    )


if __name__ == '__main__':
    main()
