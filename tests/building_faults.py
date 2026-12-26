"""Looks at a whole building as a person would who walks round it and flies over
it: what comes up through the roof, where two faces lie on each other and flicker
or render black, and whether one can walk in at the door. Used by the tests."""
import math

import mathutils
import numpy as np

from gpu_mcp_bridge import building_math as B
from gpu_mcp_bridge import building_parts as P

ROOF = (".tiles", ".ridge", "chimney", "roof.flat")


class Body:
    """All parts of a building as one body, in the frame of the building."""

    def __init__(self, seed=1, **row):
        self.plan = p = B.Plan({**B.DEFAULTS, "id": "a", "construction": None, "palette": None, **row}, seed)
        co, faces, self.of, self.look, self.names = [], [], [], [], []
        n = 0
        for name, make, at, turn in P.parts(p):
            if name == "collision":
                continue
            m = make().done()
            t = math.radians(turn)
            r = np.array([[math.cos(t), -math.sin(t), 0], [math.sin(t), math.cos(t), 0], [0, 0, 1]])
            v = np.asarray(m["co"], float) @ r.T + at
            ends = np.cumsum(m["sizes"])
            for f, (a, b) in enumerate(zip(ends - m["sizes"], ends)):
                faces.append([int(i) + n for i in m["loops"][a:b]])
                self.of.append(len(self.names))
                self.look.append((m["mats"][m["slot"][f]], tuple(np.round(m["tint"][f], 4))))
            self.names.append(name)
            co.append(v)
            n += len(v)
        self.tell = None
        self.co, self.faces = np.vstack(co), faces
        self.tree = mathutils.bvhtree.BVHTree.FromPolygons(self.co.tolist(), faces)

    def part(self, f):
        return self.names[self.of[f]]

    def through_the_roof(self, step=0.08):
        """What stands above the tiles and is no roof: the part, and how far it comes out."""
        lo, hi = self.co.min(0), self.co.max(0)
        down, out = mathutils.Vector((0, 0, -1)), {}
        for x in np.arange(lo[0] + 0.013, hi[0], step):
            for y in np.arange(lo[1] + 0.017, hi[1], step):
                at, first = mathutils.Vector((x, y, hi[2] + 1)), None
                for _ in range(6):
                    p, _n, f, _d = self.tree.ray_cast(at, down)
                    if p is None:
                        break
                    name = self.part(f)
                    if first is None:
                        if name.endswith(ROOF):
                            break
                        first = name, p.z
                    elif name.endswith(".tiles"):
                        if first[1] - p.z < 1.5:
                            out[first[0]] = max(out.get(first[0], 0), first[1] - p.z)
                        break
                    at = p + down * 1e-4
        return out

    def doubled(self, least=4e-4, same=False):
        """Faces of another look (or with same of any look) that lie in one plane where one can see them: the two parts, and how much of it there is."""
        out = {}
        for f, face in enumerate(self.faces):
            v = self.co[face]
            for i in range(1, len(face) - 1):
                n = np.cross(v[i] - v[0], v[i + 1] - v[0])
                area = np.linalg.norm(n) / 2
                if area < least:
                    continue
                n = mathutils.Vector(n / area / 2)
                for w in ((1, 1, 1), (6, 1, 1), (1, 6, 1), (1, 1, 6)):
                    c = mathutils.Vector((np.array(w) @ v[[0, i, i + 1]]) / sum(w))
                    for _p, m, g, _d in self.tree.find_nearest_range(c, 4e-4):
                        if g <= f or not same and self.look[g] == self.look[f] or m.dot(n) < 0.9999:
                            continue
                        side = n.orthogonal()
                        if any(self.tree.ray_cast(c + n * 1e-3, (n + side * a + n.cross(side) * b).normalized())[0] is None for a, b in ((0, 0), (0.8, 0), (-0.8, 0), (0, 0.8), (0, -0.8), (2.5, 0), (-2.5, 0), (0, 2.5), (0, -2.5))):
                            k = tuple(sorted((self.part(f), self.part(g))))
                            out[k] = out.get(k, 0) + area / 4
                            if self.tell is not None:
                                self.tell.append((k, self.look[f][0], self.look[g][0], tuple(round(x, 2) for x in n), tuple(round(x, 3) for x in c), area / 4))
        return {k: round(a, 4) for k, a in out.items() if a > 2e-3}

    def inside_out(self, step=0.06):
        """Faces that show their back to somebody outside, as black or missing patches: the part, and how much is seen."""
        lo, hi = self.co.min(0), self.co.max(0)
        mid, r, out = (lo + hi) / 2, float(np.linalg.norm(hi - lo)) / 2 + 1, {}
        for turn in range(0, 360, 45):
            for up in (0.1, 0.7):
                a = math.radians(turn + 20)
                d = mathutils.Vector((-math.sin(a) * math.cos(up), math.cos(a) * math.cos(up), -math.sin(up)))
                side = mathutils.Vector((math.cos(a), math.sin(a), 0))
                for u in np.arange(-r, r, step * 3):
                    for v in np.arange(-r, r, step * 3):
                        eye = mathutils.Vector(mid) - d * r * 1.5 + side * u + side.cross(d) * v
                        p, n, f, _d = self.tree.ray_cast(eye, d)
                        if p is not None and n.dot(d) > 0.02:
                            beside = self.tree.ray_cast(eye + side * 4e-3, d)  # between two walls that meet a ray may slip through, and nobody sees that
                            if beside[0] is None or beside[1].dot(d) <= 0.02:
                                continue
                            k = self.part(f), self.look[f][0]
                            out[k] = out.get(k, 0) + 1
        return out
