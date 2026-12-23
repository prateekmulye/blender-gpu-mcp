"""Independent validator for exported world-space origins on the sloped-quad benchmark.
python3 placement_check.py                 (runs synthetic self-tests only)
python3 placement_check.py points.json     (reads [[x,y,z], ...] for 100 placements)
No Blender imports. Accepts the baseline 4-decimal coordinate output with small rounding tolerance.
"""

import sys, json, math, itertools


def audit(points):
    if type(points) is not list or len(points) != 100:
        raise ValueError('Expected 100 origins')
    eps = 0.0002
    for j, p in enumerate(points):
        if type(p) is not list or len(p) != 3 or not all(type(i) in (int, float) and abs(i) <= 100 and math.isfinite(i) for i in p):
            raise ValueError(f'Bad origin {j}')
        x, y, z = p
        if abs(z - (x * 0.1 + 0.8)) > eps or max(abs(x), abs(y)) > 40 + eps:
            raise ValueError(f'Off surface {j}')
        if z < 0.2 - eps:
            raise ValueError(f'Wet {j}')
        if math.hypot(x, y) < 5 - eps:
            raise ValueError(f'Excluded {j}')
    closest = min(math.dist(a[:2], b[:2]) for a, b in itertools.combinations(points, 2))
    if closest < 1 - eps:
        raise ValueError('Too close')
    return dict(valid=len(points), min_spacing=closest, min_height=min(p[2] for p in points))


if __name__ == '__main__':
    if len(sys.argv) > 1:
        with open(sys.argv[1]) as f:
            print(json.dumps(audit(json.load(f))))
    else:
        ok = [[x, y, 0.1 * x + 0.8] for x in range(6, 16) for y in range(10)]
        assert audit(ok)['valid'] == 100
        for bad in [
            ok[:99],
            ok[:-1] + [ok[0]],
            ok[:-1] + [[0, 0, 0.8]],
            ok[:-1] + [[-7, 0, 0.1]],
            ok[:-1] + [[17, 2, 1]],
            ok[:-1] + [[50, 0, 5.8]],
            ok[:-1] + [[0, float('nan'), 0.8]],
        ]:
            try:
                audit(bad)
            except ValueError:
                continue
            raise RuntimeError('Expected refusal')
        print('Synthetic checker tests passed. Run with exported points to verify a real placement.')
