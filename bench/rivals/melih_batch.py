"""Largest reliable batch in melihbozkurt10: is the reply ever lost? One fresh Blender per case."""

import sys, time, threading, os
from products import *

kind, n, R, PAUSE = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), float(sys.argv[4])
p = Melih()
p.reset()
res = []


def dog():
    time.sleep(12)
    print('RESULT', kind, n, 'replies', len(res), 'of",R,"then no reply for >5 s', flush=True)
    [k.kill() for k in p.kids]
    p.m.p.kill()
    os._exit(0)


threading.Thread(target=dog, daemon=True).start()
if kind == 'move':
    for c in chunks(range(n), 10):
        p.m.call('batch.execute', operations=[dict(op='object.create', args=dict(type='CUBE', name=f'item{i:04d}')) for i in c])
        time.sleep(0.2)
for r in range(R):
    t = time.time()
    if kind == 'move':
        ops = [dict(op='object.transform', args=dict(object=f'item{i:04d}', location=dict(x=r + i, y=1, z=2))) for i in range(n)]
    else:
        ops = [dict(op='object.create', args=dict(type='CUBE', name=f'r{r}_{i:04d}')) for i in range(n)]
    p.m.call('batch.execute', operations=ops)
    res.append(time.time() - t)
    time.sleep(PAUSE)
print('RESULT', kind, n, 'all replies', [round(x * 1e3) for x in res], flush=True)
[k.kill() for k in p.kids]
p.m.p.kill()
os._exit(0)
