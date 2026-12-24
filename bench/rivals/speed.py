"""python3 speed.py product n rounds out.json : same moves one by one and in the product's own largest batch."""

import sys, json, time, subprocess
from products import *

k, n, R, out = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
p = ALL[k]()
rows = []
T = time.perf_counter
p.reset()
p.cubes(n)
names = [f'item{i:04d}' for i in range(n)]
for r in range(R + 1):
    for mode in (('one', 'batch') if r % 2 == 0 else ('batch', 'one')):
        kp = [(q, [round(i * 0.25 + r, 3), round(i * 0.5 + (mode == 'one'), 3), 1.0]) for i, q in enumerate(names)]
        s0, g0 = p.m.sent, p.m.got
        t = T()
        lat = []
        if mode == 'one':
            for q, v in kp:
                a = T()
                p.move1(q, v)
                lat.append(T() - a)
        else:
            p.moveN(kp)
        dt = T() - t
        a = T()
        f = p.save(f'{mode}{r}')
        sv = T() - a
        json.dump(kp, open(p.ws + f'/want{mode}{r}.json', 'w'))
        lat.sort()
        rows.append(
            dict(
                product=k,
                n=n,
                round=r,
                mode=mode,
                seconds=dt,
                save_seconds=sv,
                request_bytes=p.m.sent - s0,
                response_bytes=p.m.got - g0,
                p50_ms=lat and lat[len(lat) // 2] * 1e3,
                p95_ms=lat and lat[int(len(lat) * 0.95)] * 1e3,
                file=f,
                want=p.ws + f'/want{mode}{r}.json',
            )
        )
p.close()
# Independent check: reopen the last saved file of each mode in a fresh Blender.
for m in ('one', 'batch'):
    q = [x for x in rows if x['mode'] == m][-1]
    o = subprocess.run(
        [BL, '-b', '--factory-startup', '-P', HERE + '/check_moves.py', '--', q['file'], q['want']], capture_output=True, text=True
    ).stdout
    q['check'] = next((json.loads(l[6:]) for l in o.splitlines() if l.startswith('CHECK')), o[-300:])
json.dump([{a: b for a, b in x.items() if a not in ('file', 'want')} for x in rows], open(out, 'w'))
import statistics as S

for m in ('one', 'batch'):
    z = [x['seconds'] for x in rows if x['mode'] == m and x['round']]
    print(
        f"{k:16} n={n:5} {m:6} median {S.median(z)*1e3:9.1f} ms  range {min(z)*1e3:.1f}-{max(z)*1e3:.1f}  check {[x['check'] for x in rows if x['mode']==m][-1] if 0 else [x for x in rows if x['mode']==m][-1]['check']}"
    )
