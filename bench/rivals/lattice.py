"""Alternative to a mesh-based scatter: candidates come from a world grid and a hash, not from the mesh.
Greedy acceptance in hash order gives a Poisson-disk set. No Blender needed."""

import hashlib, math, json, random


def h(*k):
    return int.from_bytes(hashlib.blake2b(repr(k).encode(), digest_size=8).digest(), 'big') / 2**64


def scatter(ok, seed, r=1.0, L=40, per=3, count=None):
    cell = r
    n = int(L / cell)
    C = []
    for i in range(-n, n):
        for j in range(-n, n):
            for k in range(per):
                x = (i + h(seed, i, j, k, 'x')) * cell
                y = (j + h(seed, i, j, k, 'y')) * cell
                if ok(x, y):
                    C.append((h(seed, i, j, k, 'rank'), (i, j, k), x, y))
    C.sort()
    grid = {}
    out = []
    for rank, key, x, y in C:
        a, b = math.floor(x / r), math.floor(y / r)
        if any((x - p) ** 2 + (y - q) ** 2 < r * r for u in (-1, 0, 1) for v in (-1, 0, 1) for p, q in grid.get((a + u, b + v), ())):
            continue
        grid.setdefault((a, b), []).append((x, y))
        out.append((key, x, y, rank))
        if count and len(out) == count:
            break
    return {k: (x, y) for k, x, y, _ in out}


def rules(water=0.2, hole=None):
    return lambda x, y: 0.1 * x + 0.8 >= water and math.hypot(x, y) >= 5 and not (hole and math.hypot(x - hole[0], y - hole[1]) < hole[2])


R = []
for seed in (4215, 7, 99):
    for count in (None, 100):
        base = scatter(rules(), seed, count=count)
        for name, new_ok, still in [
            ('repeat', rules(), lambda p: True),
            ('waterline up 0.5 m', rules(0.7), lambda p: 0.1 * p[0] + 0.8 >= 0.7),
            ('waterline down 0.5 m', rules(-0.3), lambda p: True),
            ('new 4 m keep-out', rules(hole=(20, 20, 4)), lambda p: math.hypot(p[0] - 20, p[1] - 20) >= 4),
        ]:
            new = scatter(new_ok, seed, count=count)
            keep = [k for k, p in base.items() if still(p)]
            s = sum(k in new for k in keep)
            R.append(
                dict(
                    seed=seed,
                    count=count,
                    edit=name,
                    before=len(base),
                    after=len(new),
                    should_survive=len(keep),
                    pct=round(100 * s / len(keep), 1),
                )
            )
            print(R[-1])
json.dump(R, open('lattice.json', 'w'), indent=1)
