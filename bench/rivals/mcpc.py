"""Small stdio MCP client used for every product, so the client side is identical."""

import json, select, subprocess, time, os, threading


class Mcp:
    def __init__(s, cmd, env=None, cwd=None, log='/dev/null'):
        s.p = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=open(log, 'ab'), env={**os.environ, **(env or {})}, cwd=cwd
        )
        s.buf = b''
        s.fd = s.p.stdout.fileno()
        s.n = 0
        s.sent = s.got = 0
        s.init = s.req('initialize', dict(protocolVersion='2025-06-18', capabilities={}, clientInfo=dict(name='bench', version='1')))
        s.raw(dict(jsonrpc='2.0', method='notifications/initialized'))

    def raw(s, o):
        b = json.dumps(o, separators=(',', ':')).encode() + b'\n'
        s.sent += len(b)
        s.p.stdin.write(b)
        s.p.stdin.flush()

    def line(s, end, m):
        while b'\n' not in s.buf:
            if not select.select([s.fd], [], [], max(0, end - time.time()))[0]:
                raise TimeoutError(f'no reply in 20 s to {m}')
            c = os.read(s.fd, 1 << 20)
            if not c:
                return b''
            s.buf += c
        l, s.buf = s.buf.split(b'\n', 1)
        return l + b'\n'

    def req(s, m, p=None):
        s.n += 1
        i = s.n
        s.raw(dict(jsonrpc='2.0', id=i, method=m, params=p or {}))
        end = time.time() + 20
        while True:
            l = s.line(end, m)
            if not l:
                raise RuntimeError('server closed')
            s.got += len(l)
            r = json.loads(l)
            if r.get('id') == i and ('result' in r or 'error' in r):
                break
        if 'error' in r:
            raise RuntimeError(str(r['error'])[:600])
        return r['result']

    def tools(s):
        out = []
        c = None
        while True:
            r = s.req('tools/list', dict(cursor=c) if c else {})
            out += r['tools']
            c = r.get('nextCursor')
            if not c:
                return out

    def call(s, name, /, **a):
        r = s.req('tools/call', dict(name=name, arguments=a))
        t = '\n'.join(c.get('text', '') for c in r.get('content', []) if c.get('type') == 'text')
        if r.get('isError'):
            raise RuntimeError(f'{name}: {t[:600]}')
        return t

    def close(s):
        try:
            s.p.stdin.close()
            s.p.wait(15)
        except Exception:
            s.p.kill()
