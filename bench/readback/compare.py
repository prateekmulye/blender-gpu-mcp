"""compare.py a.json b.json : every difference between two files written by read_scene.py. Blender is not needed."""

import json
import sys


def diff(a, b, path=''):
    if type(a) is not type(b):
        return [(path, a, b)]
    if isinstance(a, dict):
        out = []
        for k in sorted({*a, *b}):
            if k in a and k in b:
                out += diff(a[k], b[k], f'{path}/{k}')
            else:
                out.append((f'{path}/{k}', 'gone' if k in a else 'new', ''))
        return out
    if a == b:
        return []
    if path.endswith('/at') and isinstance(a, list):
        x, y = {tuple(p) for p in a}, {tuple(p) for p in b}
        return [(path, f'same {len(x & y)}, gone {len(x - y)}, new {len(y - x)}', '')]
    return [(path, str(a)[:140], str(b)[:140])]


for row in diff(*(json.load(open(p)) for p in sys.argv[1:3])):
    print(*row)
