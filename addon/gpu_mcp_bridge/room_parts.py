"""Meshes for what is inside a building: walls between rooms, floors, stairs and furniture, as plain arrays.

Furniture stands on the floor at its origin, its back towards +Y and its front
towards -Y, so each piece can be moved and turned like the real one. No Blender calls."""

import functools
import math

import numpy as np

from . import building_math as B, room_math as R
from .building_parts import UP, Kit, _panel, _rim, _shade
from .editable_math import rand, stream_key

LIME = np.array([0.66, 0.60, 0.49])  # plaster indoors
IRON, BRASS, CLAY = np.array([0.02, 0.02, 0.022]), np.array([0.5, 0.33, 0.1]), np.array([0.30, 0.12, 0.06])
WOODS = ((0.21, 0.105, 0.045), (0.085, 0.040, 0.020), (0.30, 0.175, 0.080), (0.15, 0.058, 0.024))
BOARDS = ((0.24, 0.15, 0.082), (0.15, 0.088, 0.048), (0.19, 0.125, 0.075))  # what floors are made of
CLOTHS = ((0.10, 0.145, 0.085), (0.30, 0.075, 0.035), (0.045, 0.075, 0.15), (0.38, 0.23, 0.06), (0.16, 0.05, 0.065), (0.055, 0.13, 0.135))
LINEN = np.array([0.62, 0.56, 0.45])
COLD = np.array([0.90, 0.96, 1.0])  # the light of a strip lamp


class Rooms(Kit):
    """A kit with what furniture needs: bars with soft edges, and cushions."""

    def bar(self, x0, x1, y0, y1, z0, z1, tint, mat="oak", chamfer=0.12):
        """A straight piece of wood, with its grain and its soft edges along the longest side."""
        x, y, z = (x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2
        w, d, h = x1 - x0, y1 - y0, z1 - z0
        if h >= max(w, d):
            self.beam((x, y, z0), (x, y, z1), w, d, mat, tint, up=np.array([0, 1.0, 0]), chamfer=chamfer)
        elif w >= d:
            self.beam((x0, y, z), (x1, y, z), d, h, mat, tint, chamfer=chamfer)
        else:
            self.beam((x, y0, z), (x, y1, z), w, h, mat, tint, chamfer=chamfer)

    def soft(self, x0, x1, y0, y1, z0, z1, tint, r=0.05, puff=0.02, mat="fabric"):
        """A cushion: a box with round edges, fuller in the middle."""
        lo, hi = np.array([x0, y0, z0]), np.array([x1, y1, z1])
        half = (hi - lo) / 2
        r = min(r, half.min() * 0.98)
        at, faces = _cube(9)
        steps = np.stack([np.array([-h, -h + 0.32 * r, -h + r, (-h + r) / 2, 0, (h - r) / 2, h - r, h - 0.32 * r, h]) for h in half])
        p = np.stack([steps[i][at[:, i]] for i in range(3)], -1)
        core = np.clip(p, -(half - r), half - r)
        out = p - core
        p = core + out / np.maximum(np.linalg.norm(out, axis=1), 1e-9)[:, None] * r
        u = 1 - (p / half) ** 2
        k = int(half.argmin())  # it is fuller across its thin side
        i, j = (q for q in range(3) if q != k)
        p[:, k] += np.sign(p[:, k]) * puff * np.clip(u[:, i], 0, 1) * np.clip(u[:, j], 0, 1)
        self.add(p + (lo + hi) / 2, faces, slot=self.m(mat), tint=tint, smooth=True)

    def tube(self, pts, radii, sides=6, cap=True, **k):
        super().tube(pts, radii, sides, cap, **{"smooth": True, **k})

    def lathe(self, at, zs, rs, sides, mat, tint):
        """A round thing, smooth except where its outline turns sharply."""
        slot = self.m(mat + "_upright" if mat in ("timber", "board", "oak") else mat)
        pts = np.column_stack([rs, zs]).astype(float)
        w = np.arange(sides + 1) * math.tau / sides
        c = np.stack([np.cos(w), np.sin(w), 0 * w], -1)
        rings = np.asarray(at, float) + pts[:, None, :1] * c[None] + pts[:, None, 1:] * UP
        d = np.diff(pts, axis=0)
        d /= np.maximum(np.linalg.norm(d, axis=1), 1e-9)[:, None]
        cut = [0, *(i + 1 for i in range(len(d) - 1) if d[i] @ d[i + 1] < 0.72), len(pts) - 1]
        k = np.arange(sides)
        for a, b in zip(cut, cut[1:]):
            n = b - a + 1
            i, j = (v.ravel() for v in np.meshgrid(np.arange(n - 1), k, indexing="ij"))
            q = (j + 1) % sides
            self.add(rings[a:b + 1, :-1].reshape(-1, 3), np.stack([i * sides + j, i * sides + q, (i + 1) * sides + q, (i + 1) * sides + j], -1), slot=slot, tint=tint, smooth=True)
        self.add(np.vstack([rings[0, :-1], rings[-1, :-1]]), [k[::-1], k + sides], slot=slot, tint=tint)

    def prism(self, poly, x0, x1, mat, tint):
        """A flat shape given in y and z, drawn out along x."""
        n = len(poly)
        area = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(poly, [*poly[1:], poly[0]]))
        poly = poly if area > 0 else poly[::-1]
        co = [(x, y, z) for x in (x0, x1) for y, z in poly]
        s = self.m(mat)
        self.add(co, [range(n)[::-1]], slot=s, tint=tint)
        self.add(co, [range(n, 2 * n)], slot=s, tint=tint)
        self.add(co, [(i, (i + 1) % n, (i + 1) % n + n, i + n) for i in range(n)], slot=s, tint=tint)


@functools.lru_cache(maxsize=4)
def _cube(n):
    """The points on the outside of an n by n by n grid, as grid numbers, and the faces between them."""
    ids, at, faces = {}, [], []

    def of(q):
        if q not in ids:
            ids[q] = len(at)
            at.append(q)
        return ids[q]
    for axis in range(3):
        for end in (0, n - 1):
            for i in range(n - 1):
                for j in range(n - 1):
                    f = []
                    for a, b in ((i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)):
                        q = [a, b]
                        q.insert(axis, end)
                        f.append(of(tuple(q)))
                    faces.append(f if (end > 0) == (axis != 1) else f[::-1])
    return np.array(at), np.array(faces)


def around(rect, hole):
    """The rectangles left of a floor when a hole is cut out of it."""
    x0, y0, x1, y1 = rect
    if hole is None:
        return [rect]
    a, b, c, d = max(hole[0], x0), max(hole[1], y0), min(hole[2], x1), min(hole[3], y1)
    if a >= c or b >= d:
        return [rect]
    return [q for q in ((x0, y0, a, y1), (c, y0, x1, y1), (a, y0, c, b), (a, d, c, y1)) if q[2] - q[0] > 1e-4 and q[3] - q[1] > 1e-4]


def well(p):
    """The hole the stair comes up through."""
    s = p.inside.stair
    return (s.x0, s.y0, s.x1, s.y1) if s else None


# ---------------------------------------------------------------- walls, doors, floors, ceilings

def _tones(p):
    plank = p.s["walls"] == "plank"
    return ("board_upright", p.colors["wall"] * 1.35) if plank else ("lime", LIME)


def _tall(p, st):
    c = p.inside.ceiling(st)
    return p.high if c is None else c


def wall(p, w):
    """A wall between two rooms. Its origin is the middle of its foot, on the side its door is pushed from."""
    k = Rooms()
    mat, tint = _tones(p)
    along = w["face"][1] if w["way"] == "y" else -w["face"][0]
    half = (w["hi"] - w["lo"]) / 2
    holes = []
    if w["door"] is not None:
        at = (w["door"] - (w["lo"] + w["hi"]) / 2) * along
        holes = [(at - R.DOOR[0] / 2, at + R.DOOR[0] / 2, 0.0, R.DOOR[1])]
    _panel(k, (-half, half), (0, _tall(p, w["st"])), R.THICK, holes, mat, tint, tint)
    if p.s["frame"] != "masonry" and p.s["walls"] != "plank":  # a rail and posts in the framing show on both sides
        c = p.colors["wood"]
        for x in (-half + 0.07, half - 0.07):
            k.bar(x - 0.06, x + 0.06, -0.012, R.THICK + 0.012, 0, _tall(p, w["st"]), c, "timber", 0.08)
    return k


def doorway(p, w):
    """The frame of an inside door, with a casing on both sides and a threshold. Its origin is the middle of the doorway."""
    k, half, top, t = Rooms(), R.DOOR[0] / 2, R.DOOR[1], R.THICK / 2
    c = p.colors["trim"] if p.s["frame"] == "masonry" else p.colors["wood"] * 1.25
    for q in (-1, 1):
        k.bar(*sorted((q * half, q * (half - 0.05))), -t - 0.004, t + 0.004, 0, top, c, "timber", 0.05)
        for y in (-1, 1):
            k.bar(*sorted((q * (half - 0.035), q * (half + 0.055))), *sorted((y * t, y * (t + 0.02))), 0, top + 0.055, c, "timber")
    k.bar(-half + 0.05, half - 0.05, -t - 0.004, t + 0.004, top - 0.05, top, c, "timber", 0.05)
    for y in (-1, 1):
        k.bar(-half - 0.07, half + 0.07, *sorted((y * t, y * (t + 0.026))), top - 0.03, top + 0.07, c, "timber")
    k.bar(-half + 0.05, half - 0.05, -t - 0.01, t + 0.01, -0.004, R.FLOOR + 0.004, c * 0.9, "oak", 0.1)
    return k


def leaf(p, w):
    """The leaf of an inside door. Its origin is its hinge."""
    k, q = Rooms(), w["hand"]
    wide, t, z0 = R.DOOR[0] - 0.108, R.DOOR[1] - 0.056, R.FLOOR + 0.008
    c = p.colors["door"] if p.s["walls"] != "lattice" else p.colors["wood"]
    tag = (p.seed, p.id, "inside", w["name"], w["st"])

    def b(x0, x1, y0, y1, z, z1, tint=c, mat="board", chamfer=0.08):
        k.bar(*sorted((q * x0, q * x1)), y0, y1, z, z1, tint, mat, chamfer)
    if p.s["door"] == "panel":
        k.block(*sorted((0.05 * q, q * (wide - 0.05))), -0.008, 0.008, z0 + 0.05, t - 0.05, "board_upright", c)
        for x0, x1 in ((0, 0.1), (wide - 0.1, wide)):
            b(x0, x1, -0.02, 0.02, z0, t)
        for z, z1 in ((z0, z0 + 0.2), (0.86, 1.02), (t - 0.11, t)):
            b(0.1, wide - 0.1, -0.0195, 0.0195, z, z1)
        b(wide / 2 - 0.045, wide / 2 + 0.045, -0.019, 0.019, z0 + 0.2, t - 0.11)
    elif p.s["door"] in ("steel", "hatch"):  # one flat plate with a raised field on both sides
        b(0, wide, -0.016, 0.016, z0, t, chamfer=0.03)
        for y in ((-0.022, -0.016), (0.016, 0.022)):
            for z, z1 in ((z0 + 0.12, 0.88), (1.16, t - 0.12)):
                b(0.1, wide - 0.1, *y, z, z1, c * 1.12, chamfer=0.02)
    else:
        for i in range(5):
            b(wide * i / 5 + (0.003 if i else 0), wide * (i + 1) / 5, -0.014, 0.014, z0, t, _shade(c * 1.3, *tag, i, spread=0.3))
        for z in (z0 + 0.22, 1.02, t - 0.24):
            b(0.05, wide - 0.05, 0.014, 0.034, z - 0.055, z + 0.055, c * 1.1)
        for z in (z0 + 0.22, t - 0.24):
            b(0.0, wide * 0.6, -0.02, -0.014, z - 0.018, z + 0.018, IRON, "gilt")
    metal = BRASS if p.s["door"] == "panel" else IRON
    x = q * (wide - 0.06)
    for y in (-1, 1):
        k.bar(x - 0.016, x + 0.016, *sorted((y * 0.02, y * 0.026)), 0.94, 1.1, metal, "gilt")
        k.bar(x - 0.008, x + 0.008, *sorted((y * 0.026, y * 0.06)), 1.035, 1.051, metal, "gilt")
        k.bar(*sorted((x + q * 0.008, x - q * 0.11)), *sorted((y * 0.05, y * 0.064)), 1.034, 1.052, metal, "gilt")
    return k


def floor(p, r):
    """Boards on the floor of one room, along its longer side, and a skirting round it. Its origin is the middle of the room."""
    k, st = Rooms(), r.st
    x0, y0, x1, y1 = r.rect
    mx, my = (x0 + x1) / 2, (y0 + y1) / 2
    long = x1 - x0 >= y1 - y0
    hole = well(p) if st else None
    tag = (p.seed, p.id, "floor", st, r.name)

    def put(q):  # from the building's frame to that of this floor, whose x runs along the boards
        return (q[0] - mx, q[1] - my, q[2] - mx, q[3] - my) if long else (q[1] - my, mx - q[2], q[3] - my, mx - q[0])
    parts = [put(q) for q in around(r.rect, hole)]
    plates = p.s["frame"] == "ribs"
    stone = plates or r.use in ("barn", "workshop") and st == 0
    tone = np.array([0.24, 0.22, 0.19]) if stone else np.array(BOARDS[stream_key(p.seed, p.id, "boards") % len(BOARDS)])
    for a, b, c, d in parts:
        k.block(a, c, b, d, -0.005, R.FLOOR - 0.004, "oak", tone * 0.25)
        if stone:
            k.sheet(np.array([[(a, b, R.FLOOR), (a, d, R.FLOOR)], [(c, b, R.FLOOR), (c, d, R.FLOOR)]]), "paving", tone)
            continue
        wide = 0.155
        for j in range(math.floor(b / wide), math.ceil(d / wide)):
            v0, v1 = max(j * wide + 0.0015, b), min((j + 1) * wide - 0.0015, d)
            if v1 - v0 < 0.004:
                continue
            off = float(rand(stream_key(*tag, j), 0)) * 2.1
            cuts = [a, *(u for u in np.arange(-12.6 + off, 12.6, 2.1) if a + 0.05 < u < c - 0.05), c]
            for i, (u0, u1) in enumerate(zip(cuts, cuts[1:])):
                t = _shade(tone, *tag, j, round(float(u0), 2), spread=0.42)
                k.sheet(np.array([[(u0 + 0.001, v0, R.FLOOR), (u0 + 0.001, v1, R.FLOOR)], [(u1 - 0.001, v0, R.FLOOR), (u1 - 0.001, v1, R.FLOOR)]]), "oak", t)
    if p.s["walls"] in ("plank", "lattice") or stone and not plates:
        return k
    c = p.colors["trim"] if p.s["frame"] == "masonry" else p.colors["wood"] * 1.3
    gaps = {s: [] for s in B.SIDES}
    for w, _way in r.doors:
        side = ("left" if w["at"] < mx else "right") if w["way"] == "x" else ("front" if w["at"] < my else "back")
        gaps[side].append((w["door"] - R.DOOR[0] / 2 - 0.055, w["door"] + R.DOOR[0] / 2 + 0.055))
    for side, i, plane in (("front", 2, y0), ("back", 2, y1), ("left", 0, x0), ("right", 0, x1)):
        if r.cells[{"front": 2, "back": 3, "left": 0, "right": 1}[side]] not in (0, p.ny if i else p.nx):
            continue
        sgn = 1 if side in ("front", "right") else -1
        for q in range(len(p.side(side, st)[3])):
            o = p.opening(side, st, q)
            if o and o["lo"] < 0.12:
                gaps[side].append((sgn * o["at"] - o["w"] / 2, sgn * o["at"] + o["w"] / 2))
    s, stack = p.inside.stair, p.inside.stack
    if s and r is p.inside.first(st)[0]:
        gaps["back"].append((s.x0, s.x1))
        for side, x, near in (("left", x0, s.x0), ("right", x1, s.x1)):
            if abs(x - near) < 0.1:
                gaps[side].append((s.y0, s.y1))
    if stack:
        gaps["back"].append((stack["x"] - 0.36, stack["x"] + 0.36)) if stack["y"] > y1 - 0.4 else None
        for side, x in (("left", x0), ("right", x1)):
            if abs(abs(stack["x"] - x) - 0.36) < 0.1:
                gaps[side].append((stack["y"] - 0.306, stack["y"] + 0.306))
    for side, cut in gaps.items():
        lo, hi = (x0, x1) if side in ("front", "back") else (y0, y1)
        at = lo
        for a, b in [*sorted((min(a, hi), min(b, hi)) for a, b in cut if b > lo), (hi, hi)]:
            if a - at > 0.03:
                run = (at, y0, a, y0 + 0.016) if side == "front" else (at, y1 - 0.016, a, y1) if side == "back" else (x0, at, x0 + 0.016, a) if side == "left" else (x1 - 0.016, at, x1, a)
                u0, v0, u1, v1 = put(run)
                k.bar(u0, u1, v0, v1, R.FLOOR, R.FLOOR + 0.12, c, "oak", 0.2)
            at = max(at, b)
    return k


def floor_turn(r):
    return 0.0 if r.rect[2] - r.rect[0] >= r.rect[3] - r.rect[1] else 90.0


def ceiling(p, st):
    """Plaster between joists, or a plain one with a cornice in a house of brick or stone. Open where the stair goes up."""
    k, c = Rooms(), p.inside.ceiling(st)
    x0, y0, x1, y1 = p.inside.inner[st]
    hole = well(p) if st < p.storeys - 1 else None
    for a, b, u, v in around((x0, y0, x1, y1), hole):
        k.block(a, u, b, v, c - 0.03, c - 0.003, "lime", LIME * 1.12)
    w = p.colors["wood"]
    if p.s["frame"] == "masonry":
        for r in p.inside.levels[st]:
            a, b, u, v = r.rect
            for run in ((a, b, u, b + 0.07), (a, v - 0.07, u, v), (a, b, a + 0.07, v), (u - 0.07, b, u, v)):
                for q in around(run, hole):
                    k.block(q[0], q[2], q[1], q[3], c - 0.1, c - 0.02, "lime", LIME * 1.2)
    elif p.s["frame"] == "ribs":  # flat ribs where those of the walls stand, and a strip of light along each room
        for x in B.lines(p.nx, p.bay)[0][1:-1]:
            if not x0 + 0.09 < x < x1 - 0.09:  # a storey that stands back is narrower
                continue
            for a, b, u, v in around((x - 0.09, y0, x + 0.09, y1), hole):
                k.block(a, u, b, v, c - 0.05, c - 0.02, "timber", w)
        for r in p.inside.levels[st]:
            a, b, u, v = r.rect
            mx, my, far = (a + u) / 2, (b + v) / 2, max(u - a, v - b) / 2 - 0.35
            if far < 0.2:
                continue
            for q in around((mx - far, my - 0.05, mx + far, my + 0.05) if u - a >= v - b else (mx - 0.05, my - far, mx + 0.05, my + far), hole):
                k.block(q[0] - 0.03, q[2] + 0.03, q[1] - 0.03, q[3] + 0.03, c - 0.065, c - 0.02, "timber", w * 0.6)
                k.block(q[0], q[2], q[1], q[3], c - 0.075, c - 0.06, "bulb" if p.b["lit"] else "glaze", COLD * 0.09 * p.b["lit"] if p.b["lit"] else COLD * 0.7)
    else:
        n = max(2, round((x1 - x0) / 0.62))
        for i in range(1, n):
            x = x0 + (x1 - x0) * i / n
            for a, b, u, v in around((x - 0.05, y0, x + 0.05, y1), hole and (hole[0] - 0.08, hole[1] - 0.1, hole[2] + 0.08, hole[3])):
                if u - a > 0.09:
                    k.bar(x - 0.05, x + 0.05, b, v, c - 0.14, c - 0.02, _shade(w * 1.1, p.seed, "ceiling", st, i), "timber")
    if hole:
        a, b, u, v = hole
        trim = p.colors["trim"] if p.s["frame"] == "masonry" else w
        low, top = c - 0.16, p.high + R.FLOOR + 0.004
        k.bar(a - 0.03, u + 0.03, b - 0.05, b, low, top, trim, "timber", 0.05)
        for x, s in ((a, -1), (u, 1)):
            k.bar(*sorted((x, x + s * 0.03)), b, v, low, top, trim, "timber", 0.05)
    return k


# ---------------------------------------------------------------- stairs and fireplace

def _rail(k, a, b, c, tall=0.88, gap=0.13):
    """A handrail on balusters from a to b, which may slope."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    k.beam(a + UP * tall, b + UP * tall, 0.055, 0.05, "timber", c, chamfer=0.25)
    n = max(1, round(np.linalg.norm((b - a)[:2]) / gap))
    for i in range(1, n):
        q = a + (b - a) * i / n
        k.beam(q, q + UP * tall, 0.026, 0.026, "timber", c, chamfer=0.2)


def _post(k, x, y, z0, z1, c):
    k.bar(x - 0.04, x + 0.04, y - 0.04, y + 0.04, z0, z1, c, "timber")
    k.bar(x - 0.052, x + 0.052, y - 0.052, y + 0.052, z1, z1 + 0.03, c, "timber")


def _free_sides(p, st):
    """Whether the left and the right side of the stair stand away from a wall."""
    s = p.inside.stair
    r = p.inside.first(st)[0]
    return s.x0 - r.rect[0] > 0.14, r.rect[2] - s.x1 > 0.14


def stairs(p, st):
    """The stair from one floor to the next: two flights beside each other and a landing. Its origin is its left front corner."""
    k, s = Rooms(), p.inside.stair
    m, go, rise, w, full = s.n // 2, s.go, s.rise, s.wide, s.x1 - s.x0
    turn, deep = s.turn - s.y0, s.y1 - s.y0
    tone = np.array(BOARDS[stream_key(p.seed, p.id, "boards") % len(BOARDS)])
    c = p.colors["wood"] * 1.1 if p.s["frame"] != "masonry" else np.array([0.13, 0.07, 0.036])
    paint = p.colors["trim"] if p.s["frame"] == "masonry" else c * 1.2
    f = R.FLOOR
    tilt = rise / go
    for x, up in ((0.0, True), (full - w, False)):
        for i in range(m - 1):
            y0 = i * go if up else turn - (i + 1) * go
            z = f + (i + 1 if up else m + i + 1) * rise
            a, b = (y0 - 0.025, y0 + go) if up else (y0, y0 + go + 0.025)
            k.bar(x + 0.02, x + w - 0.02, a, b, z - 0.035, z, _shade(tone, p.seed, "tread", st, up, i, spread=0.25), "oak", 0.2)
            y = y0 if up else y0 + go
            k.block(x + 0.03, x + w - 0.03, *sorted((y, y + (0.018 if up else -0.018))), z - rise, z - 0.034, "wall" if p.s["frame"] == "masonry" else "board", paint)
        y, z = (turn, f + m * rise) if up else (0.0, f + s.n * rise)
        k.block(x + 0.03, x + w - 0.03, *sorted((y, y + (0.018 if up else -0.018))), z - rise, z - 0.02, "wall" if p.s["frame"] == "masonry" else "board", paint)
        below, above = 0.2, 0.05
        if up:
            poly = [(-0.03, 0.0), (below / tilt, 0.0), (turn, f + m * rise - below - rise), (turn, f + m * rise + above - 0.02), (-0.03, f + rise + above)]
            soffit = [(below / tilt, 0.0), (turn, f + (m - 1) * rise - below), (turn, f + (m - 1) * rise - below + 0.03), (below / tilt - 0.05, 0.0)]
        else:
            poly = [(turn, f + m * rise - below), (turn, f + (m + 1) * rise + above), (0.0, f + s.n * rise + 0.004), (0.0, f + (s.n - 1) * rise - below)]
            soffit = [(turn, f + m * rise - below), (turn, f + m * rise - below + 0.03), (0.0, f + (s.n - 1) * rise - below + 0.03), (0.0, f + (s.n - 1) * rise - below)]
        for u in (x, x + w - 0.035):
            k.prism(poly, u, u + 0.035, "board", paint)
        k.prism(soffit, x + 0.03, x + w - 0.03, "lime", LIME)
    z = f + m * rise
    k.block(0, full, turn + 0.022, deep, z - 0.16, z - 0.03, "lime", LIME)
    n = max(2, round((deep - turn) / 0.16))
    for i in range(n):
        k.block(0, full, turn - (0.025 if i == 0 else 0) + (deep - turn) * i / n + 0.001, turn + (deep - turn) * (i + 1) / n - 0.001, z - 0.03, z, "oak", _shade(tone, p.seed, "landing", st, i, spread=0.25))
    k.block(0, full, turn + 0.004, turn + 0.022, z - 0.2, z - 0.031, "board", paint)  # behind the riser, not in one plane with it
    ia, ib = w - 0.02, full - w + 0.02
    mid = full / 2
    _post(k, ia, 0.0, 0.0, f + rise + 0.98, c)
    _post(k, mid, turn + 0.02, z - 0.25, z + 1.12, c)
    _rail(k, (ia, 0.0, f + rise * 0.8), (ia, turn, z - 0.03), c)
    _rail(k, (ib, turn, z + rise * 0.9), (ib, 0.0, f + s.n * rise), c)
    left, right = _free_sides(p, st)
    if left:
        _post(k, 0.02, 0.0, 0.0, f + rise + 0.98, c)
        _rail(k, (0.02, 0.0, f + rise * 0.8), (0.02, turn, z - 0.03), c)
        _rail(k, (0.02, turn, z), (0.02, deep - 0.03, z), c)
    if right:
        _rail(k, (full - 0.02, turn, z + rise * 0.9), (full - 0.02, 0.0, f + s.n * rise), c)
        _rail(k, (full - 0.02, turn, z), (full - 0.02, deep - 0.03, z), c)
    return k


def guard(p, st):
    """The rail that keeps people upstairs from falling down the stair. None where walls do that already."""
    k, s = Rooms(), p.inside.stair
    c = p.colors["wood"] * 1.1 if p.s["frame"] != "masonry" else np.array([0.13, 0.07, 0.036])
    f, full, deep = R.FLOOR, s.x1 - s.x0, s.y1 - s.y0
    last = st == p.storeys - 1
    left, right = _free_sides(p, st)
    ib = full - s.wide + 0.02
    if last:
        _post(k, ib, 0.0, -0.1, f + 1.0, c)
        _rail(k, (0.0, 0.0, f), (ib, 0.0, f), c, 0.92)
    if left and last:
        _post(k, 0.0, 0.0, -0.1, f + 1.0, c)
        _rail(k, (0.0, 0.0, f), (0.0, deep, f), c, 0.92)
    if right:
        _post(k, full, 0.0, -0.1, f + 1.0, c)
        _rail(k, (full, 0.0, f), (full, deep, f), c, 0.92)
    return k if k.co else None


def hearth(p):
    """A fireplace before the chimney: stone jambs, a beam over them, and logs. Its origin is on the floor at the face of the chimney."""
    k, f = Rooms(), R.FLOOR
    c = p.colors["stone"] if p.s["walls"] != "brick" else p.colors["wall"]
    mat = "masonry" if p.s["walls"] != "brick" else "brick"
    lit = p.b["lit"]
    if p.s["frame"] == "ribs":  # no fire in there: a heater with slats, warm behind them when the lights are on
        k.block(-0.72, 0.72, -0.26, 0, 0, 1.13, "timber", p.colors["wood"])
        k.block(-0.6, 0.6, -0.275, -0.26, 0.16, 0.96, "glow" if lit else "timber", np.array([1.0, 0.30, 0.07]) * lit if lit else p.colors["wood"] * 0.3)
        for i in range(9):
            z = 0.18 + i * 0.092
            k.block(-0.62, 0.62, -0.32, -0.265, z, z + 0.055, "timber", p.colors["wood"] * 1.6)
        k.block(-0.76, 0.76, -0.34, 0, 1.13, 1.17, "timber", p.colors["trim"])
        return k
    for q in (-1, 1):
        k.block(*sorted((q * 0.42, q * 0.72)), -0.42, 0, 0, 1.06, mat, c * 1.05)
    k.block(-0.42, 0.42, -0.05, 0, f, 1.0, mat, np.array([0.03, 0.026, 0.023]))
    k.block(-0.42, 0.42, -0.42, -0.05, 0.84, 1.06, mat, c * 0.5)
    k.bar(-0.74, 0.74, -0.45, -0.3, 0.84, 1.07, p.colors["wood"] if p.s["frame"] != "masonry" else c * 1.2, "timber" if p.s["frame"] != "masonry" else "masonry")
    k.bar(-0.8, 0.8, -0.5, 0.0, 1.07, 1.13, np.array(WOODS[0]) * 0.8, "oak")
    k.prism([(0.0, 1.13), (-0.34, 1.13), (-0.04, 1.75), (0.0, 1.75)], -0.36, 0.36, mat if mat == "brick" else "lime", c if mat == "brick" else LIME)
    k.block(-0.42, 0.42, -0.42, -0.05, 0, f + 0.012, "masonry", c * 0.55)
    k.block(-0.72, 0.72, -0.44, -0.42, 0, f + 0.012, "masonry", c * 0.8)
    for q in (-0.2, 0.2):  # fire dogs
        k.bar(q - 0.012, q + 0.012, -0.36, -0.1, 0.11, 0.135, IRON, "gilt")
        k.bar(q - 0.014, q + 0.014, -0.37, -0.345, f, 0.3, IRON, "gilt")
    bark = np.array([0.07, 0.045, 0.03])
    for i, (y, z, a) in enumerate(((-0.28, 0.18, 0.05), (-0.16, 0.18, -0.06), (-0.22, 0.27, 0.12))):
        k.tube([(-0.29, y - a, z), (0.29, y + a, z)], [0.05, 0.045], 9, slot=k.m("timber"), tint=bark * (1 + 0.3 * i))
    if lit:
        for i in range(5):
            x, y, h = -0.2 + 0.1 * i, -0.22 + 0.05 * (i % 2), 0.16 + 0.1 * float(rand(stream_key(p.seed, "fire"), i))
            k.lathe((x, y, 0.3), [0, h * 0.3, h * 0.7, h], [0.03, 0.05, 0.026, 0.002], 8, "shade", np.array([1.0, 0.33, 0.05]) * lit)
        k.block(-0.25, 0.25, -0.34, -0.1, 0.035, 0.07, "shade", np.array([1.0, 0.16, 0.02]) * lit)
    # A pot, a jug and a candlestick on the shelf.
    k.lathe((-0.52, -0.25, 1.13), [0, 0.02, 0.1, 0.17, 0.2], [0.04, 0.055, 0.07, 0.04, 0.05], 16, "glaze", (0.36, 0.33, 0.26))
    k.lathe((0.5, -0.24, 1.13), [0, 0.01, 0.03, 0.16, 0.17], [0.05, 0.05, 0.012, 0.012, 0.02], 12, "gilt", BRASS)
    k.lathe((0.5, -0.24, 1.3), [0, 0.12], [0.011, 0.01], 8, "wall", LINEN)
    return k


# ---------------------------------------------------------------- furniture

class _Look:
    """The colours of the furniture of one room, the same each time for the same building."""

    def __init__(self, p, r, t):
        key = stream_key(p.seed, p.id, r.key)
        house = stream_key(p.seed, p.id, "furniture")
        self.wood = np.array(WOODS[house % len(WOODS)])
        self.dark = self.wood * 0.55
        self.cloth = np.array(CLOTHS[key % len(CLOTHS)])
        self.other = np.array(CLOTHS[(key // 7 + 1 + key) % len(CLOTHS)])
        self.paint = p.colors["door"] * 1.5 + 0.02 if p.s["walls"] == "plaster" and p.b["style"] == "cottage" else self.wood
        self.key, self.size, self.lit, self.t = (p.seed, p.id, r.key, t["id"]), t.get("size"), p.b["lit"], t
        self.flush = p.s["frame"] == "ribs"

    def any(self, n, i=0):
        return rand(stream_key(*self.key, i), np.arange(n))


def _legs(k, x, y, z, w, c, base=0.75):
    """Four legs that get thinner towards the floor."""
    for sx in (-1, 1):
        for sy in (-1, 1):
            a, b = np.array([sx * x, sy * y, z]), np.array([sx * x, sy * y, 0.0])
            q, h, f = w / 2, w / 2 * base, [(0, 1, 2, 3), (7, 6, 5, 4), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)]
            co = [a + [i * q, j * q, 0] for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))] + [b + [i * h, j * h, 0] for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
            k.add(co, f, slot=k.m("oak_upright"), tint=c)


def _top(k, w, d, z, t, c, key, n=None):
    """A table top of a few boards."""
    n = n or max(2, round(d / 0.2))
    for i in range(n):
        k.bar(-w / 2, w / 2, -d / 2 + d * i / n + 0.0008, -d / 2 + d * (i + 1) / n - 0.0008, z - t, z, _shade(c, *key, "top", i, spread=0.2), "oak", 0.1)


def _drawers(k, x0, x1, y, z0, z1, nx, nz, c, knob=BRASS):
    """The fronts of drawers, with knobs, on a face that looks towards -y."""
    for i in range(nx):
        for j in range(nz):
            a, b = x0 + (x1 - x0) * i / nx + 0.008, x0 + (x1 - x0) * (i + 1) / nx - 0.008
            u, v = z0 + (z1 - z0) * j / nz + 0.008, z0 + (z1 - z0) * (j + 1) / nz - 0.008
            k.bar(a, b, y - 0.016, y + 0.004, u, v, c, "oak", 0.25)
            for x in ((a + b) / 2,) if b - a < 0.55 else (a + (b - a) * 0.22, b - (b - a) * 0.22):
                k.tube([(x, y - 0.014, (u + v) / 2), (x, y - 0.026, (u + v) / 2), (x, y - 0.04, (u + v) / 2)], [0.007, 0.008, 0.015], 10, slot=k.m("gilt"), tint=knob)


def _doors(k, x0, x1, y, z0, z1, n, c, knob=BRASS):
    for i in range(n):
        a, b = x0 + (x1 - x0) * i / n + 0.006, x0 + (x1 - x0) * (i + 1) / n - 0.006
        k.block(a + 0.03, b - 0.03, y - 0.006, y + 0.004, z0 + 0.03, z1 - 0.03, "oak_upright", c * 0.88)
        w = 0.065
        for u, v in ((a, a + w), (b - w, b)):
            k.bar(u, v, y - 0.02, y + 0.004, z0 + 0.006, z1 - 0.006, c, "oak")
        for u, v in ((z0 + 0.006, z0 + 0.006 + w), (z1 - 0.006 - w, z1 - 0.006)):
            k.bar(a + w, b - w, y - 0.0195, y + 0.003, u, v, c, "oak")
        x = b - w / 2 if i % 2 == 0 and n > 1 else a + w / 2
        k.tube([(x, y - 0.018, (z0 + z1) / 2), (x, y - 0.03, (z0 + z1) / 2), (x, y - 0.045, (z0 + z1) / 2)], [0.007, 0.008, 0.015], 10, slot=k.m("gilt"), tint=knob)


def _case(k, w, d, z0, z1, c, top=True):
    """Two sides, a bottom, a top and a back."""
    for q in (-1, 1):
        k.bar(*sorted((q * w / 2, q * (w / 2 - 0.028))), -d / 2, d / 2, z0, z1, c, "oak", 0.06)
    for u, v in ((z0, z0 + 0.028), (z1 - 0.028, z1))[:2 if top else 1]:
        k.block(-w / 2 + 0.028, w / 2 - 0.028, -d / 2 + 0.002, d / 2, u, v, "oak", c)
    k.block(-w / 2 + 0.02, w / 2 - 0.02, d / 2 - 0.014, d / 2 - 0.002, z0, z1, "oak_upright", c * 0.7)


def _books(k, x0, x1, y0, y1, z, tall, q, tag):
    r = rand(stream_key(*q.key, "books", tag), np.arange(60)[:, None], np.arange(4)[None])
    x = x0
    for i, (a, b, c, d) in enumerate(r):
        t = 0.018 + 0.03 * a
        if x + t > x1 - 0.02 or i > 6 and c < 0.03:
            break
        h = tall * (0.62 + 0.3 * b)
        tone = np.array(((0.16, 0.035, 0.025), (0.04, 0.07, 0.05), (0.035, 0.05, 0.09), (0.2, 0.13, 0.06), (0.09, 0.05, 0.03), (0.34, 0.28, 0.18))[int(d * 6)])
        k.bar(x, x + t - 0.0015, y0 + 0.03 * c, y1, z, z + h, tone, "fabric", 0.06)
        x += t


def _jar(k, x, y, z, s, tint, mat="glaze", r=0.05):
    k.lathe((x, y, z), np.array([0, 0.01, 0.09, 0.15, 0.17, 0.185]) * s, np.array([0.75, 0.85, 1.0, 0.8, 0.55, 0.6]) * r, 14, mat, tint)


def _plate(k, x, y, z, r=0.115):
    k.lathe((x, y, z), [0, 0.006, 0.018, 0.02], [r * 0.55, r * 0.6, r, r * 0.97], 20, "glaze", (0.6, 0.57, 0.5))


def bed(k, q):
    kind = q.t["kind"]
    W, D, H = R.THINGS[kind][:3]
    c, tall = q.wood, H
    for sx in (-1, 1):
        x = sx * (W / 2 - 0.035)
        k.bar(x - 0.035, x + 0.035, D / 2 - 0.07, D / 2, 0, tall, c, "oak")
        k.bar(x - 0.035, x + 0.035, -D / 2, -D / 2 + 0.07, 0, 0.52, c, "oak")
        k.bar(x - 0.018, x + 0.018, -D / 2 + 0.06, D / 2 - 0.06, 0.2, 0.36, c, "oak")
        for y, z in ((D / 2 - 0.035, tall), (-D / 2 + 0.035, 0.52)):
            k.lathe((x, y, z), [0, 0.012, 0.03, 0.05, 0.062], [0.02, 0.018, 0.034, 0.028, 0.004], 12, "oak", c)
    k.bar(-W / 2 + 0.05, W / 2 - 0.05, D / 2 - 0.05, D / 2 - 0.02, tall - 0.14, tall - 0.03, c, "oak")
    n = max(3, round(W / 0.2))
    for i in range(n):
        x = -W / 2 + 0.07 + (W - 0.14) * (i + 0.5) / n
        k.bar(x - 0.08, x + 0.08, D / 2 - 0.045, D / 2 - 0.025, 0.25, tall - 0.12, _shade(c, *q.key, i), "oak")
    k.bar(-W / 2 + 0.05, W / 2 - 0.05, -D / 2 + 0.02, -D / 2 + 0.05, 0.22, 0.47, c, "oak")
    m = W / 2 - 0.05
    k.soft(-m, m, -D / 2 + 0.06, D / 2 - 0.06, 0.3, 0.5, LINEN * 0.95, 0.06, 0.012)
    k.soft(-m - 0.035, m + 0.035, -D / 2 + 0.065, D / 2 - 0.62, 0.34, 0.565, q.cloth, 0.055, 0.03)  # the cover hangs over the sides
    k.soft(-m - 0.03, m + 0.03, D / 2 - 0.82, D / 2 - 0.54, 0.4, 0.59, LINEN, 0.05, 0.02)
    k.soft(-m - 0.04, m + 0.04, -D / 2 + 0.12, -D / 2 + 0.62, 0.36, 0.605, q.other, 0.05, 0.02)  # a folded blanket at the foot
    for x in (-W / 4, W / 4) if W > 1.2 else (0.0,):
        k.soft(x - 0.31, x + 0.31, D / 2 - 0.5, D / 2 - 0.1, 0.5, 0.63, LINEN * 1.1, 0.06, 0.045)


def nightstand(k, q):
    W, D, H = 0.42, 0.38, 0.5
    _legs(k, W / 2 - 0.025, D / 2 - 0.025, 0.2, 0.04, q.wood)
    _case(k, W, D, 0.18, H - 0.02, q.wood)
    k.bar(-W / 2 - 0.01, W / 2 + 0.01, -D / 2 - 0.01, D / 2, H - 0.022, H, q.wood, "oak", 0.3)
    _drawers(k, -W / 2 + 0.03, W / 2 - 0.03, -D / 2, 0.32, H - 0.03, 1, 1, q.wood)
    k.lathe((0.06, 0.03, H), [0, 0.012, 0.02, 0.1], [0.055, 0.052, 0.012, 0.012], 14, "gilt", BRASS)
    k.lathe((0.06, 0.03, H + 0.09), [0, 0.12], [0.085, 0.05], 18, "shade" if q.lit else "paper", np.array([1.0, 0.62, 0.32]) * q.lit if q.lit else (0.7, 0.62, 0.46))
    k.bar(-0.15, -0.03, -0.12, 0.05, H, H + 0.026, q.other, "fabric", 0.1)


def wardrobe(k, q):
    W, D, H = R.THINGS["wardrobe"][:3]
    c = q.paint
    k.bar(-W / 2, W / 2, -D / 2, D / 2, 0.0, 0.1, c * 0.9, "oak", 0.05)
    _case(k, W - 0.03, D - 0.02, 0.1, H - 0.08, c)
    k.bar(-W / 2, W / 2, -D / 2, D / 2, H - 0.08, H - 0.04, c, "oak", 0.3)
    k.bar(-W / 2 - 0.02, W / 2 + 0.02, -D / 2 - 0.02, D / 2, H - 0.04, H, c, "oak", 0.35)
    _drawers(k, -W / 2 + 0.04, W / 2 - 0.04, -D / 2 + 0.01, 0.12, 0.38, 2, 1, c)
    _doors(k, -W / 2 + 0.04, W / 2 - 0.04, -D / 2 + 0.01, 0.4, H - 0.1, 2, c)


def chest(k, q):
    W, D, H = R.THINGS["chest"][:3]
    c = q.wood
    _legs(k, W / 2 - 0.03, D / 2 - 0.03, 0.12, 0.05, c)
    _case(k, W - 0.02, D - 0.02, 0.1, H - 0.025, c)
    k.bar(-W / 2, W / 2, -D / 2, D / 2, H - 0.028, H, c, "oak", 0.3)
    _drawers(k, -W / 2 + 0.04, W / 2 - 0.04, -D / 2 + 0.01, 0.13, 0.62, 1, 2, c)
    _drawers(k, -W / 2 + 0.04, W / 2 - 0.04, -D / 2 + 0.01, 0.62, H - 0.035, 2, 1, c)
    a = q.any(2)
    _jar(k, -0.25 + 0.1 * a[0], 0.02, H, 1.2, CLOTHS[int(a[1] * 6)], r=0.065)
    k.soft(0.05, 0.38, -0.12, 0.12, H, H + 0.06, LINEN, 0.02, 0.004)


def chair(k, q):
    W, D, H = 0.44, 0.44, R.THINGS["chair"][2]
    c, z = q.wood, 0.45
    for sx in (-1, 1):
        x = sx * (W / 2 - 0.022)
        k.beam((x, -D / 2 + 0.03, 0), (x, -D / 2 + 0.03, z), 0.038, 0.038, "oak", c, chamfer=0.2)
        k.beam((x, D / 2 - 0.03, 0), (x, D / 2 - 0.035, z), 0.038, 0.038, "oak", c, chamfer=0.2)
        k.beam((x, D / 2 - 0.035, z), (x * 0.96, D / 2 + 0.03, H), 0.036, 0.034, "oak", c, chamfer=0.2)
        k.bar(x - 0.01, x + 0.01, -D / 2 + 0.04, D / 2 - 0.04, 0.2, 0.225, c, "oak")
        k.bar(x - 0.011, x + 0.011, -D / 2 + 0.04, D / 2 - 0.04, z - 0.07, z - 0.012, c, "oak")
    for y in (-D / 2 + 0.03, D / 2 - 0.035):
        k.bar(-W / 2 + 0.03, W / 2 - 0.03, y - 0.011, y + 0.011, z - 0.07, z - 0.012, c, "oak")
    k.bar(-W / 2 + 0.03, W / 2 - 0.03, -0.012, 0.012, 0.2, 0.225, c, "oak")
    k.bar(-W / 2 - 0.005, W / 2 + 0.005, -D / 2, D / 2 - 0.05, z - 0.014, z + 0.012, c, "oak", 0.35)
    k.soft(-W / 2 + 0.02, W / 2 - 0.02, -D / 2 + 0.015, D / 2 - 0.07, z + 0.008, z + 0.045, q.cloth, 0.016, 0.012)
    for t in (0.35, 0.62, 0.9):
        y = D / 2 - 0.035 + 0.065 * t
        zz = z + (H - z) * t
        k.beam((-W / 2 + 0.03, y, zz), (W / 2 - 0.03, y, zz), 0.016, 0.075 if t > 0.8 else 0.05, "oak", c, chamfer=0.2)


def table(k, q):
    W, D, H = R.THINGS[q.t["kind"]][:3]
    c = q.wood
    _top(k, W, D, H, 0.034, c, q.key)
    _legs(k, W / 2 - 0.07, D / 2 - 0.07, H - 0.034, 0.07, c)
    for s in (-1, 1):
        k.bar(-W / 2 + 0.09, W / 2 - 0.09, *sorted((s * (D / 2 - 0.06), s * (D / 2 - 0.082))), H - 0.12, H - 0.034, c, "oak")
        k.bar(*sorted((s * (W / 2 - 0.06), s * (W / 2 - 0.082))), -D / 2 + 0.09, D / 2 - 0.09, H - 0.12, H - 0.034, c, "oak")
    k.lathe((0.0, 0.0, H), [0, 0.01, 0.03, 0.075, 0.08], [0.06, 0.065, 0.1, 0.145, 0.14], 22, "glaze", (0.42, 0.38, 0.29))
    for i, (a, b) in enumerate(((-0.05, 0.02), (0.05, 0.035), (0.0, -0.055), (0.01, 0.06))):
        r = 0.04
        k.lathe((a, b, H + 0.045), r * np.array([0, 0.3, 0.9, 1.5, 1.9]), r * np.array([0.35, 0.8, 1.05, 0.8, 0.1]), 12, "glaze", ((0.38, 0.06, 0.03), (0.42, 0.2, 0.04), (0.2, 0.24, 0.05))[i % 3])
    for sx, sy in ((-1, -1), (1, 1), (1, -1), (-1, 1)) if W > 1.2 else ((0, -1), (0, 1)):
        _plate(k, sx * W / 4, sy * (D / 2 - 0.16), H)
        _jar(k, sx * W / 4 + 0.17, sy * (D / 2 - 0.2), H, 0.55, (0.3, 0.27, 0.2), r=0.035)


def tea_table(k, q):
    """The small table of a room where people sit on the floor."""
    W, D, H = R.THINGS["small_table"][0], R.THINGS["small_table"][1], 0.36
    _top(k, W, D, H, 0.04, q.dark * 1.4, q.key)
    _legs(k, W / 2 - 0.06, D / 2 - 0.06, H - 0.04, 0.07, q.dark * 1.4, 1.0)
    k.lathe((0, 0, H), [0, 0.015, 0.06, 0.1, 0.115], [0.05, 0.065, 0.08, 0.055, 0.02], 16, "glaze", (0.05, 0.075, 0.06))
    for i in range(4):
        a = i * math.pi / 2 + 0.7
        k.lathe((0.24 * math.cos(a), 0.24 * math.sin(a), H), [0, 0.01, 0.05, 0.052], [0.02, 0.025, 0.036, 0.034], 14, "glaze", (0.46, 0.43, 0.35))


def low_table(k, q):
    W, D, H = R.THINGS["low_table"][:3]
    _top(k, W, D, H, 0.032, q.wood, q.key)
    _legs(k, W / 2 - 0.05, D / 2 - 0.05, H - 0.032, 0.05, q.wood)
    k.bar(-W / 2 + 0.05, W / 2 - 0.05, -D / 2 + 0.05, D / 2 - 0.05, 0.13, 0.15, q.wood, "oak", 0.2)
    for i, (w, t) in enumerate(((0.24, 0.03), (0.2, 0.024))):
        k.bar(-0.36, -0.36 + w, -0.09, 0.08, H + 0.03 * i, H + 0.03 * i + t, (q.cloth, q.other)[i], "fabric", 0.1)
    _jar(k, 0.22, 0.03, H, 1.1, (0.09, 0.15, 0.15), r=0.06)


def seat(k, q):
    """A sofa or an armchair."""
    kind = q.t["kind"]
    W, D, H = R.THINGS[kind][:3]
    c, n = q.cloth, 2 if kind == "sofa" else 1
    arm = 0.17
    _legs(k, W / 2 - 0.07, D / 2 - 0.08, 0.13, 0.05, q.wood, 0.6)
    k.soft(-W / 2 + 0.02, W / 2 - 0.02, -D / 2 + 0.04, D / 2 - 0.02, 0.11, 0.32, c * 0.9, 0.03, 0.0)
    back = D / 2 - 0.02
    k.soft(-W / 2 + 0.03, W / 2 - 0.03, back - 0.19, back, 0.2, H, c, 0.08, 0.01)
    for s in (-1, 1):
        k.soft(*sorted((s * W / 2, s * (W / 2 - arm))), -D / 2 + 0.02, back - 0.02, 0.13, 0.6 if n == 2 else 0.64, c, 0.075, 0.006)
    inner = W / 2 - arm
    for i in range(n):
        a, b = -inner + 2 * inner * i / n + 0.004, -inner + 2 * inner * (i + 1) / n - 0.004
        k.soft(a, b, -D / 2 + 0.01, back - 0.17, 0.3, 0.46, c * 1.08, 0.05, 0.025)
        k.soft(a + 0.01, b - 0.01, back - 0.33, back - 0.15, 0.44, H - 0.06, c * 1.08, 0.075, 0.03)
    for s in (-1, 1) if n == 2 else ():
        x = s * (inner - 0.2)
        k.soft(x - 0.19, x + 0.19, back - 0.44, back - 0.31, 0.46, 0.8, q.other, 0.06, 0.03)


def bookshelf(k, q):
    W, D, H = R.THINGS["bookshelf"][:3]
    _case(k, W, D, 0.0, H, q.wood)
    k.bar(-W / 2 - 0.015, W / 2 + 0.015, -D / 2 - 0.015, D / 2, H - 0.03, H, q.wood, "oak", 0.3)
    k.bar(-W / 2 + 0.02, W / 2 - 0.02, -D / 2, -D / 2 + 0.02, 0.0, 0.08, q.wood, "oak")
    n = 5
    for i in range(n):
        z = 0.08 + (H - 0.14) * i / n
        k.block(-W / 2 + 0.028, W / 2 - 0.028, -D / 2 + 0.01, D / 2 - 0.01, z - 0.012, z + 0.012, "oak", q.wood)
        full = float(q.any(8, 5)[i])
        _books(k, -W / 2 + 0.035, -W / 2 + 0.035 + (W - 0.07) * (0.62 + 0.38 * full), -D / 2 + 0.06, D / 2 - 0.03, z + 0.012, (H - 0.14) / n - 0.03, q, i)
        if full < 0.5:
            _jar(k, W / 2 - 0.13, 0.0, z + 0.012, 1.0, CLOTHS[(i * 2 + 1) % 6], r=0.055)


def desk(k, q):
    W, D, H = R.THINGS["desk"][:3]
    c = q.wood
    _top(k, W, D, H, 0.03, c, q.key)
    _legs(k, W / 2 - 0.05, D / 2 - 0.05, H - 0.03, 0.05, c)
    k.bar(-W / 2 + 0.06, W / 2 - 0.06, D / 2 - 0.07, D / 2 - 0.05, 0.4, H - 0.03, c, "oak")
    for s in (-1, 1):
        k.bar(*sorted((s * (W / 2 - 0.035), s * (W / 2 - 0.055))), -D / 2 + 0.06, D / 2 - 0.06, H - 0.14, H - 0.03, c, "oak")
    _drawers(k, -W / 2 + 0.07, W / 2 - 0.07, -D / 2 + 0.04, H - 0.14, H - 0.034, 3, 1, c)
    k.bar(-0.17, 0.12, -0.2, 0.0, H, H + 0.004, LINEN * 1.1, "paper", 0.0)
    for i in range(3):
        k.bar(0.3, 0.5, 0.0, 0.15, H + 0.03 * i, H + 0.03 * i + 0.028, CLOTHS[(i + 2) % 6], "fabric", 0.1)
    k.lathe((-0.42, 0.14, H), [0, 0.015, 0.02, 0.3], [0.075, 0.07, 0.012, 0.01], 16, "gilt", BRASS)
    k.lathe((-0.42, 0.14, H + 0.26), [0, 0.13], [0.12, 0.07], 20, "shade" if q.lit else "paper", np.array([1.0, 0.62, 0.32]) * q.lit if q.lit else (0.7, 0.62, 0.46))
    _jar(k, 0.2, 0.17, H, 0.6, (0.2, 0.1, 0.05), r=0.035)


def dresser(k, q):
    W, D, H = R.THINGS["dresser"][:3]
    c, low = q.paint, 0.86
    _case(k, W - 0.03, D - 0.02, 0.06, low - 0.03, c)
    k.bar(-W / 2 + 0.02, W / 2 - 0.02, -D / 2 + 0.03, D / 2, 0.0, 0.07, c * 0.8, "oak")
    k.bar(-W / 2, W / 2, -D / 2, D / 2, low - 0.03, low, q.wood, "oak", 0.3)
    _drawers(k, -W / 2 + 0.04, W / 2 - 0.04, -D / 2 + 0.01, 0.66, low - 0.04, 3, 1, c)
    _doors(k, -W / 2 + 0.04, W / 2 - 0.04, -D / 2 + 0.01, 0.09, 0.65, 3, c)
    y0, y1 = D / 2 - 0.24, D / 2
    for s in (-1, 1):
        k.bar(*sorted((s * (W / 2 - 0.02), s * (W / 2 - 0.045))), y0, y1, low, H - 0.05, c, "oak", 0.06)
    k.block(-W / 2 + 0.03, W / 2 - 0.03, y1 - 0.014, y1 - 0.002, low, H - 0.05, "oak_upright", c * 0.7)
    k.bar(-W / 2, W / 2, y0 - 0.02, y1, H - 0.055, H, c, "oak", 0.3)
    for i, z in enumerate((low + 0.36, low + 0.68)):
        k.block(-W / 2 + 0.045, W / 2 - 0.045, y0 + 0.01, y1 - 0.014, z - 0.011, z + 0.011, "oak", c)
        for j in range(6):
            x = -W / 2 + 0.15 + (W - 0.3) * j / 5
            if (i + j) % 3 < 2:  # plates stand on edge, leaning back
                w = np.arange(20) * math.tau / 20
                for r, y in ((0.105, -0.004), (0.07, 0.002)):
                    k.add([(x + r * math.cos(a), y1 - 0.09 + y + 0.05 * math.sin(a), z + 0.115 + r * math.sin(a)) for a in w], [range(20)], slot=k.m("glaze"), tint=(0.62, 0.59, 0.52) if y > 0 else (0.16, 0.22, 0.33))
            else:
                _jar(k, x, y1 - 0.12, z + 0.011, 0.85, CLOTHS[j % 6], r=0.045)
    for j in range(4):
        _jar(k, -0.42 + 0.24 * j, 0.0, low, 0.8 + 0.25 * (j % 3), ((0.3, 0.12, 0.06), (0.45, 0.41, 0.33), (0.05, 0.1, 0.1))[j % 3], r=0.05 + 0.012 * (j % 2))


def counter(k, q):
    W, D, H = R.THINGS["counter"][:3]
    c = q.paint
    k.bar(-W / 2 + 0.02, W / 2 - 0.02, -D / 2 + 0.07, D / 2, 0, 0.09, c * 0.6, "oak", 0.05)
    _case(k, W - 0.02, D - 0.02, 0.09, H - 0.04, c, top=False)
    _doors(k, -W / 2 + 0.03, W / 2 - 0.03, -D / 2 + 0.01, 0.11, H - 0.21, 3, c)
    _drawers(k, -W / 2 + 0.03, W / 2 - 0.03, -D / 2 + 0.01, H - 0.2, H - 0.045, 3, 1, c)
    sink = (-0.62, -0.12, -0.2, 0.18) if q.t["id"].endswith("counter1") else None
    stone = np.array([0.33, 0.31, 0.27])
    for a, b, u, v in around((-W / 2, -D / 2 - 0.015, W / 2, D / 2), sink and (sink[0], sink[2], sink[1], sink[3])):
        k.block(a, u, b, v, H - 0.04, H, "glaze", stone)
    if sink:
        _sink(k, H, *sink)
    else:
        k.lathe((-0.4, 0.0, H), [0, 0.012, 0.05, 0.1, 0.102], [0.08, 0.09, 0.14, 0.17, 0.165], 22, "glaze", q.other * 1.5)
        _jar(k, -0.68, 0.12, H, 1.5, CLAY, "tile", 0.06)
    k.bar(0.16, 0.5, -0.12, 0.12, H, H + 0.022, q.wood * 1.3, "oak", 0.3)
    k.lathe((0.28, 0.0, H + 0.022), [0, 0.02, 0.06, 0.09, 0.1], [0.07, 0.09, 0.095, 0.06, 0.01], 16, "fabric", (0.36, 0.2, 0.08))
    for j in range(3):
        _jar(k, 0.55 + 0.1 * j, 0.18, H, 1.25 - 0.2 * j, (0.44, 0.4, 0.32), r=0.05 - 0.005 * j)


def _sink(k, H, x0, x1, y0, y1):
    k.block(x0, x1, y0, y1, H - 0.2, H - 0.185, "glaze", (0.6, 0.58, 0.52))
    for a in ((x0, x0 + 0.014, y0, y1), (x1 - 0.014, x1, y0, y1), (x0, x1, y0, y0 + 0.014), (x0, x1, y1 - 0.014, y1)):
        k.block(*a, H - 0.2, H + 0.004, "glaze", (0.6, 0.58, 0.52))
    k.tube([(-0.37, 0.22, H), (-0.37, 0.22, H + 0.2), (-0.37, 0.2, H + 0.25), (-0.37, 0.12, H + 0.27), (-0.37, 0.06, H + 0.24)], [0.014, 0.012, 0.012, 0.012, 0.012], 10, slot=k.m("gilt"), tint=BRASS)


def stove(k, q):
    W, D, H = *R.THINGS["stove"][:2], 0.92  # its pipe goes on up
    c = np.array([0.03, 0.031, 0.034])
    for sx in (-1, 1):
        for sy in (-1, 1):
            k.lathe((sx * (W / 2 - 0.07), sy * (D / 2 - 0.09), 0), [0, 0.02, 0.1, 0.14], [0.03, 0.035, 0.022, 0.04], 10, "gilt", c)
    k.bar(-W / 2 + 0.02, W / 2 - 0.02, -D / 2 + 0.05, D / 2 - 0.03, 0.13, H - 0.07, c, "enamel", 0.05)
    k.bar(-W / 2, W / 2, -D / 2 + 0.02, D / 2 - 0.02, H - 0.07, H - 0.035, c, "enamel", 0.3)
    y = -D / 2 + 0.05
    for a, b, u, v in ((-0.36, 0.06, 0.24, 0.62), (0.1, 0.36, 0.42, 0.62), (0.1, 0.36, 0.22, 0.38), (-0.36, 0.36, 0.68, 0.8)):
        k.bar(a, b, y - 0.018, y + 0.005, u, v, c * 1.6, "enamel", 0.12)
        k.bar(a + 0.05, b - 0.05, y - 0.05, y - 0.036, v - 0.055, v - 0.04, BRASS, "gilt", 0.2)
        for x in (a + 0.06, b - 0.06):
            k.bar(x - 0.006, x + 0.006, y - 0.045, y - 0.015, v - 0.054, v - 0.041, BRASS, "gilt")
    k.bar(-W / 2 + 0.03, W / 2 - 0.03, -D / 2 - 0.0, -D / 2 + 0.018, H - 0.062, H - 0.044, BRASS, "gilt", 0.2)
    for x, yy, r in ((-0.22, -0.08, 0.1), (-0.22, 0.15, 0.08), (0.2, -0.08, 0.1)):
        k.lathe((x, yy, H - 0.035), [0, 0.006], [r, r * 0.97], 20, "enamel", c * 2)
    k.lathe((-0.22, -0.08, H - 0.028), [0, 0.01, 0.13, 0.135, 0.15, 0.17], [0.09, 0.1, 0.1, 0.106, 0.09, 0.015], 20, "gilt", (0.42, 0.17, 0.07))
    k.lathe((0.2, -0.08, H - 0.028), [0, 0.01, 0.09, 0.14, 0.15], [0.09, 0.1, 0.095, 0.05, 0.012], 18, "enamel", (0.16, 0.05, 0.03))
    k.tube([(0.29, -0.08, H + 0.03), (0.34, -0.08, H + 0.09), (0.355, -0.08, H + 0.11)], [0.02, 0.012, 0.01], 8, slot=k.m("enamel"), tint=(0.16, 0.05, 0.03))
    k.lathe((0.22, 0.16, H - 0.035), [0, 0.9], [0.065, 0.065], 16, "enamel", c)  # its pipe bends back into the wall
    k.tube([(0.22, 0.16, H + 0.84), (0.22, 0.2, H + 0.9), (0.22, D / 2, H + 0.9)], [0.065, 0.065, 0.065], 16, slot=k.m("enamel"), tint=c)


def tub(k, q):
    W, D, H = R.THINGS["tub"][:3]
    n, w = 32, np.arange(33) * math.tau / 32
    rings = []
    for z, s in ((0.1, 0.66), (0.14, 0.78), (0.3, 0.9), (0.52, 0.96), (H - 0.02, 1.0), (H, 0.985), (H - 0.015, 0.94), (0.5, 0.9), (0.3, 0.83), (0.19, 0.7), (0.17, 0.3)):
        e = 0.62  # between an ellipse and a box
        c, sn = np.cos(w), np.sin(w)
        rings.append(np.stack([np.sign(c) * np.abs(c) ** e * W / 2 * s, np.sign(sn) * np.abs(sn) ** e * (D / 2 - (1 - s) * 0.25), np.full(n + 1, z)], -1))
    k.sheet(np.stack(rings), "glaze", (0.62, 0.61, 0.57), flip=True)
    k.flags[-1][:] = True
    k.add(rings[0][:-1], [range(n)[::-1]], slot=k.m("glaze"), tint=(0.62, 0.61, 0.57))
    k.add(rings[-1][:-1], [range(n)], slot=k.m("glaze"), tint=(0.62, 0.61, 0.57))
    for sx in (-1, 1):
        for sy in (-1, 1):
            k.tube([(sx * W * 0.3, sy * D * 0.3, 0.2), (sx * W * 0.35, sy * D * 0.38, 0.1), (sx * W * 0.36, sy * D * 0.4, 0.02), (sx * W * 0.37, sy * D * 0.42, 0.0)], [0.035, 0.026, 0.028, 0.03], 10, slot=k.m("gilt"), tint=BRASS)
    x = -W / 2 + 0.12
    for y in (-0.07, 0.07):
        k.tube([(x, y, H - 0.02), (x, y, H + 0.12), (x + 0.02, y, H + 0.15), (x + 0.13, 0.4 * y, H + 0.14)], [0.013] * 4, 8, slot=k.m("gilt"), tint=BRASS)
    k.soft(0.1, 0.42, -D / 2 - 0.012, -D / 2 + 0.07, H - 0.34, H + 0.012, LINEN * 1.1, 0.008, 0.002)


def washstand(k, q):
    W, D, H = R.THINGS["washstand"][:3]
    c = q.wood
    _legs(k, W / 2 - 0.035, D / 2 - 0.035, H - 0.03, 0.05, c)
    k.bar(-W / 2 + 0.03, W / 2 - 0.03, -D / 2 + 0.03, D / 2 - 0.03, 0.18, 0.2, c, "oak", 0.2)
    k.block(-W / 2 + 0.03, W / 2 - 0.03, -D / 2 + 0.025, D / 2 - 0.025, H - 0.18, H - 0.03, "oak", c)
    _drawers(k, -W / 2 + 0.05, W / 2 - 0.05, -D / 2 + 0.025, H - 0.17, H - 0.04, 1, 1, c)
    k.bar(-W / 2, W / 2, -D / 2, D / 2, H - 0.03, H, (0.5, 0.48, 0.44), "glaze", 0.25)
    k.lathe((0, -0.01, H), [0, 0.01, 0.05, 0.11, 0.115, 0.105, 0.05, 0.02], [0.07, 0.08, 0.15, 0.19, 0.185, 0.175, 0.13, 0.05], 26, "glaze", (0.62, 0.61, 0.57))
    k.lathe((0.27, 0.1, H), [0, 0.01, 0.07, 0.15, 0.2, 0.21], [0.045, 0.055, 0.075, 0.05, 0.045, 0.055], 18, "glaze", (0.62, 0.61, 0.57))
    for i in range(3):
        k.soft(-0.24, 0.06, -0.12, 0.12, 0.2 + 0.055 * i, 0.255 + 0.055 * i, (LINEN, q.cloth * 1.6, LINEN * 1.1)[i], 0.02, 0.003)


def stool(k, q):
    k.lathe((0, 0, 0.42), [0, 0.006, 0.034, 0.04], [0.16, 0.175, 0.175, 0.165], 22, "oak", q.wood)
    for i in range(3):
        a = i * math.tau / 3 + 0.5
        k.tube([(0.1 * math.cos(a), 0.1 * math.sin(a), 0.43), (0.165 * math.cos(a), 0.165 * math.sin(a), 0.0)], [0.02, 0.014], 9, slot=k.m("oak_upright"), tint=q.wood)


def bench(k, q):
    W, D, H = R.THINGS["bench"][:3]
    _top(k, W, D, H, 0.035, q.wood, q.key, 2)
    for s in (-1, 1):
        x = s * (W / 2 - 0.14)
        k.bar(x - 0.018, x + 0.018, -D / 2 + 0.03, D / 2 - 0.03, 0, H - 0.035, q.wood, "oak", 0.05)
    k.bar(-W / 2 + 0.15, W / 2 - 0.15, -0.014, 0.014, 0.12, 0.2, q.wood, "oak")
    k.soft(-W / 2 + 0.04, W / 2 - 0.04, -D / 2 + 0.02, D / 2 - 0.02, H - 0.002, H + 0.05, q.cloth, 0.022, 0.008)


def shelf(k, q):
    W, D, H = R.THINGS["shelf"][:3]
    c = q.wood
    for x in (-W / 2 + 0.03, W / 2 - 0.03):
        for y in (-D / 2 + 0.03, D / 2 - 0.03):
            k.bar(x - 0.028, x + 0.028, y - 0.028, y + 0.028, 0, H, c, "oak", 0.1)
    n, r = 4, q.any(40, 2)
    for i in range(n):
        z = 0.14 + i * 0.5
        for j in range(3):
            k.bar(-W / 2, W / 2, -D / 2 + D * j / 3 + 0.003, -D / 2 + D * (j + 1) / 3 - 0.003, z - 0.022, z, _shade(c, *q.key, i, j), "oak", 0.1)
        x, m = -W / 2 + 0.14, i * 9
        while x < W / 2 - 0.12:
            a, b = r[m % 40], r[(m + 1) % 40]
            m += 2
            if a < 0.4:
                s = 1.1 + 0.9 * b
                _jar(k, x, 0.0, z, s, (CLAY, np.array([0.42, 0.38, 0.3]), np.array([0.06, 0.09, 0.08]))[int(b * 2.99)], "tile" if b < 0.33 else "glaze", 0.055 + 0.02 * b)
                x += 0.16
            elif a < 0.72:
                w = 0.22 + 0.1 * b
                if x + w > W / 2 - 0.05:
                    break
                for zz in range(3):  # a slatted box
                    for y in (-0.13, 0.13):
                        k.bar(x - 0.06, x - 0.06 + w, y - 0.007, y + 0.007, z + 0.065 * zz + 0.004, z + 0.065 * zz + 0.06, _shade(c * 1.3, *q.key, m, zz), "oak", 0.1)
                for u in (x - 0.055, x - 0.065 + w):
                    k.block(u - 0.006, u + 0.006, -0.123, 0.123, z, z + 0.19, "oak", c * 1.2)
                k.soft(x - 0.045, x - 0.075 + w, -0.115, 0.115, z + 0.01, z + 0.17 + 0.04 * b, (0.34, 0.25, 0.13), 0.05, 0.02)
                x += w + 0.08
            else:
                k.soft(x - 0.07, x + 0.13, -0.12, 0.12, z, z + 0.2 + 0.06 * b, (0.40, 0.33, 0.21), 0.07, 0.02)
                x += 0.27


def shop_counter(k, q):
    W, D, H = R.THINGS["shop_counter"][:3]
    c = q.wood
    k.bar(-W / 2 + 0.03, W / 2 - 0.03, -D / 2 + 0.06, D / 2 - 0.03, 0, 0.08, c * 0.6, "oak", 0.05)
    _case(k, W - 0.06, D - 0.06, 0.08, H - 0.04, c)
    n = 4
    for i in range(n):
        a, b = -W / 2 + 0.04 + (W - 0.08) * i / n, -W / 2 + 0.04 + (W - 0.08) * (i + 1) / n
        k.block(a + 0.05, b - 0.05, -D / 2 + 0.02, -D / 2 + 0.035, 0.14, H - 0.1, "oak_upright", c * 0.85)
        for u, v in ((a, a + 0.05), (b - 0.05, b)):
            k.bar(u, v, -D / 2 + 0.008, -D / 2 + 0.035, 0.08, H - 0.04, c, "oak")
        for u, v in ((0.08, 0.17), (H - 0.13, H - 0.04)):
            k.bar(a + 0.05, b - 0.05, -D / 2 + 0.009, -D / 2 + 0.035, u, v, c, "oak")
    _top(k, W, D, H, 0.04, c * 1.15, q.key)
    x = -0.45  # scales
    k.lathe((x, 0, H), [0, 0.02, 0.03, 0.34, 0.36], [0.08, 0.075, 0.014, 0.011, 0.02], 14, "gilt", BRASS)
    k.bar(x - 0.2, x + 0.2, -0.008, 0.008, H + 0.32, H + 0.337, BRASS, "gilt")
    for s in (-1, 1):
        for a in range(3):
            t = a * math.tau / 3
            k.beam((x + s * 0.19, 0, H + 0.32), (x + s * 0.19 + 0.08 * math.cos(t), 0.08 * math.sin(t), H + 0.1), 0.004, 0.004, "gilt", BRASS)
        k.lathe((x + s * 0.19, 0, H + 0.08), [0, 0.008, 0.022, 0.024], [0.03, 0.06, 0.088, 0.085], 18, "gilt", BRASS)
    for j in range(3):
        _jar(k, 0.3 + 0.16 * j, 0.1, H, 1.35 - 0.2 * j, (CLAY, np.array([0.42, 0.38, 0.3]), np.array([0.06, 0.09, 0.08]))[j], r=0.065)
    k.bar(0.05, 0.3, -0.18, -0.02, H, H + 0.012, LINEN, "paper", 0.0)


def barrel(k, q):
    H, r = R.THINGS["barrel"][2], 0.29
    zs = np.linspace(0, H, 9)
    rs = r * (0.84 + 0.16 * np.sin(np.pi * zs / H))
    n = 18
    for i in range(n):
        a = np.array([i + 0.02, i + 0.5, i + 0.98]) * math.tau / n
        grid = np.stack([np.column_stack([R_ * np.cos(a), R_ * np.sin(a), np.full(3, z)]) for z, R_ in zip(zs, rs)])
        k.sheet(grid, "oak_upright", _shade(q.wood, *q.key, i, spread=0.35), flip=True)
    k.lathe((0, 0, 0), [0.01, 0.03], [rs[0] - 0.012, rs[0] - 0.012], n, "oak", q.wood * 0.6)
    k.lathe((0, 0, H - 0.05), [0.0, 0.02], [rs[-1] - 0.012, rs[-1] - 0.012], n, "oak", q.wood * 1.1)
    for z in (0.06, 0.24, H - 0.24, H - 0.06):
        R_ = np.interp(z, zs, rs) + 0.004
        k.lathe((0, 0, z - 0.018), [0, 0.036], [R_, R_], 24, "gilt", IRON * 2)


def crate(k, q):
    W, D, H = R.THINGS["crate"][:3]
    for i in range(3):
        z0, z1 = 0.015 + (H - 0.03) * i / 3 + 0.006, 0.015 + (H - 0.03) * (i + 1) / 3 - 0.006
        for s in (-1, 1):
            t = _shade(q.wood * 1.2, *q.key, i, s, spread=0.35)
            k.bar(-W / 2, W / 2, *sorted((s * D / 2, s * (D / 2 - 0.016))), z0, z1, t, "oak", 0.1)
            k.bar(*sorted((s * W / 2, s * (W / 2 - 0.016))), -D / 2 + 0.017, D / 2 - 0.017, z0, z1, t, "oak", 0.1)
    for sx in (-1, 1):
        for sy in (-1, 1):
            k.bar(*sorted((sx * (W / 2 - 0.017), sx * (W / 2 - 0.05))), *sorted((sy * (D / 2 - 0.017), sy * (D / 2 - 0.05))), 0, H - 0.01, q.wood, "oak", 0.1)
    k.block(-W / 2 + 0.017, W / 2 - 0.017, -D / 2 + 0.017, D / 2 - 0.017, 0.015, 0.03, "oak", q.wood)
    r = rand(stream_key(*q.key, "fruit"), np.arange(24)[:, None], np.arange(3)[None])
    k.soft(-W / 2 + 0.02, W / 2 - 0.02, -D / 2 + 0.02, D / 2 - 0.02, 0.05, H - 0.1, (0.3, 0.22, 0.1), 0.03, 0.02, "straw")
    tone = ((0.36, 0.06, 0.03), (0.34, 0.24, 0.12), (0.2, 0.24, 0.05))[int(q.any(1, 9)[0] * 3)]
    for i, (a, b, c) in enumerate(r):
        x, y, s = -W / 2 + 0.09 + (W - 0.18) * ((i % 6) + 0.2 * a) / 5, -D / 2 + 0.09 + (D - 0.18) * (i // 6 + 0.2 * b) / 3, 0.042 + 0.008 * c
        k.lathe((x, y, H - 0.11 + 0.015 * c), s * np.array([0, 0.3, 0.9, 1.5, 1.9]), s * np.array([0.35, 0.8, 1.05, 0.8, 0.1]), 10, "glaze", np.array(tone) * (0.75 + 0.5 * a))


def sacks(k, q):
    for i, (x, y, z, w, d, h, lie) in enumerate(((-0.19, 0.08, 0, 0.38, 0.36, 0.56, 0), (0.2, 0.09, 0, 0.36, 0.34, 0.5, 0), (0.06, -0.17, 0, 0.5, 0.26, 0.2, 1))):
        t = _shade((0.38, 0.30, 0.18), *q.key, i, spread=0.25)
        k.soft(x - w / 2, x + w / 2, y - d / 2, y + d / 2, z, z + h * (0.86 if not lie else 1), t, 0.11 if not lie else 0.09, 0.02)
        if not lie:
            k.lathe((x, y, z + h * 0.83), [0, 0.03, 0.05, 0.1], [0.1, 0.05, 0.045, 0.085], 12, "fabric", t * 1.05)
            k.lathe((x, y, z + h * 0.83 + 0.034), [0, 0.014], [0.055, 0.055], 12, "straw", (0.2, 0.14, 0.07))


def workbench(k, q):
    W, D, H = R.THINGS["workbench"][:3]
    c = q.wood
    _top(k, W, D, H, 0.075, c, q.key, 3)
    for sx in (-1, 1):
        for sy in (-1, 1):
            x, y = sx * (W / 2 - 0.16), sy * (D / 2 - 0.08)
            k.bar(x - 0.05, x + 0.05, y - 0.05, y + 0.05, 0, H - 0.075, c * 0.85, "oak", 0.1)
        k.bar(sx * (W / 2 - 0.16) - 0.03, sx * (W / 2 - 0.16) + 0.03, -D / 2 + 0.12, D / 2 - 0.12, 0.16, 0.26, c * 0.85, "oak")
    for sy in (-1, 1):
        k.bar(-W / 2 + 0.2, W / 2 - 0.2, sy * (D / 2 - 0.08) - 0.025, sy * (D / 2 - 0.08) + 0.025, 0.18, 0.28, c * 0.85, "oak")
    for j in range(4):
        k.bar(-W / 2 + 0.18, W / 2 - 0.18, -D / 2 + 0.11 + 0.125 * j, -D / 2 + 0.23 + 0.125 * j, 0.28, 0.3, _shade(c, *q.key, "low", j), "oak")
    k.bar(-W / 2 + 0.1, -W / 2 + 0.34, -D / 2 - 0.07, -D / 2 - 0.005, H - 0.2, H - 0.002, c * 0.9, "oak", 0.08)  # vice
    k.tube([(-W / 2 + 0.22, -D / 2 - 0.0, H - 0.11), (-W / 2 + 0.22, -D / 2 - 0.13, H - 0.11)], [0.018, 0.018], 10, slot=k.m("gilt"), tint=IRON * 3)
    k.bar(-W / 2 + 0.1, -W / 2 + 0.34, -D / 2 - 0.125, -D / 2 - 0.108, H - 0.118, H - 0.102, c, "oak")
    # a plane, a mallet, a saw and boards being worked on
    k.bar(0.1, 0.36, -0.12, -0.05, H, H + 0.06, c * 0.7, "oak", 0.15)
    k.beam((0.27, -0.085, H + 0.04), (0.31, -0.085, H + 0.14), 0.045, 0.012, "gilt", IRON * 6)
    k.bar(0.5, 0.63, 0.02, 0.1, H, H + 0.08, c * 1.3, "oak", 0.12)
    k.beam((0.565, 0.06, H + 0.04), (0.565, -0.22, H + 0.02), 0.028, 0.028, "oak", c * 1.2, chamfer=0.25)
    k.bar(-0.55, 0.42, 0.1, 0.24, H, H + 0.028, c * 1.7, "oak", 0.06)
    k.bar(-0.5, 0.3, 0.12, 0.25, H + 0.028, H + 0.052, c * 1.5, "oak", 0.06)
    k.add([(-0.5, -0.2, H + 0.004), (0.0, -0.14, H + 0.004), (0.0, -0.1, H + 0.004), (-0.48, -0.06, H + 0.004)], [(0, 1, 2, 3)], slot=k.m("gilt"), tint=(0.3, 0.3, 0.3))
    k.bar(-0.62, -0.49, -0.21, -0.05, H, H + 0.024, c * 0.8, "oak", 0.3)


def hay(k, q):
    r = q.any(12)
    t = np.array([0.36, 0.26, 0.10])
    for i, (x, y, z) in enumerate(((-0.48, -0.24, 0), (0.48, -0.24, 0), (-0.46, 0.25, 0), (0.48, 0.25, 0), (-0.45, 0.22, 0.4), (0.42, 0.2, 0.4))):
        x += 0.03 * (r[i] - 0.5)
        k.soft(x - 0.46, x + 0.46, y - 0.235, y + 0.235, z + 0.002, z + 0.4, t * (0.85 + 0.3 * r[i]), 0.035, 0.012, "straw")
        for u in (-0.2, 0.2):
            k.block(x + u - 0.006, x + u + 0.006, y - 0.248, y + 0.248, z + 0.01, z + 0.415, "straw", (0.12, 0.09, 0.05))


def altar(k, q):
    W, D, H = R.THINGS["altar"][:3]
    red, gold = np.array([0.24, 0.028, 0.015]), np.array([0.6, 0.36, 0.08])
    k.bar(-W / 2, W / 2, -D / 2, D / 2, 0, 0.1, red * 0.7, "timber", 0.05)
    k.block(-W / 2 + 0.05, W / 2 - 0.05, -D / 2 + 0.05, D / 2 - 0.04, 0.1, 0.62, "timber", red)
    for i in range(3):
        a = -W / 2 + 0.08 + (W - 0.16) * i / 3
        b = a + (W - 0.16) / 3
        _rim(k, a + 0.02, b - 0.02, 0.15, 0.57, 0.035, -D / 2 + 0.03, -D / 2 + 0.055, "gilt", gold)
    k.bar(-W / 2 - 0.02, W / 2 + 0.02, -D / 2 - 0.01, D / 2, 0.62, 0.68, red, "timber", 0.2)
    k.block(-0.3, 0.3, -0.12, 0.2, 0.68, 0.76, "timber", red * 0.8)
    # a bronze figure sitting on a round base, seen as a shape and not a likeness of anyone
    k.lathe((0, 0.04, 0.76), [0, 0.01, 0.04, 0.06], [0.13, 0.15, 0.15, 0.12], 24, "gilt", gold)
    k.lathe((0, 0.04, 0.68), np.array([0.0, 0.02, 0.06, 0.1, 0.16, 0.18]) + 0.02, [0.1, 0.12, 0.1, 0.075, 0.03, 0.01], 20, "gilt", gold * 0.9)
    for s in (-1, 1):
        k.lathe((s * 0.5, 0.0, 0.68), [0, 0.01, 0.05, 0.12, 0.16, 0.17], [0.04, 0.045, 0.07, 0.05, 0.035, 0.045], 16, "glaze", (0.05, 0.1, 0.13))
        r = rand(stream_key(*q.key, s), np.arange(9)[:, None], np.arange(3)[None])
        for a, b, c in r:
            d = np.array([(a - 0.5) * 0.24, (b - 0.5) * 0.16, 0.3 + 0.1 * c])
            tip = np.array([s * 0.5, 0, 0.68]) + d * (0.68 if d[2] > 0.3 else 0.6)
            k.tube([(s * 0.5, 0, 0.82), tip], [0.004, 0.003], 5, slot=k.m("straw"), tint=(0.06, 0.12, 0.03))
            k.lathe(tip, [0, 0.012, 0.03, 0.036], [0.008, 0.026, 0.024, 0.006], 9, "fabric", (0.55, 0.12, 0.16) if c < 0.6 else (0.6, 0.45, 0.32))
    k.lathe((0, -0.2, 0.68), [0, 0.01, 0.05, 0.07], [0.05, 0.06, 0.075, 0.065], 18, "gilt", gold * 0.5)


def candles(k, q):
    k.lathe((0, 0, 0), [0, 0.02, 0.05, 0.08, 1.02, 1.05, 1.07], [0.15, 0.15, 0.06, 0.022, 0.018, 0.09, 0.09], 18, "gilt", (0.35, 0.22, 0.06))
    k.lathe((0, 0, 1.07), [0, 0.17, 0.18], [0.032, 0.03, 0.02], 14, "wall", (0.55, 0.05, 0.03))
    if q.lit:
        k.lathe((0, 0, 1.25), [0, 0.012, 0.03, 0.048], [0.003, 0.009, 0.006, 0.0005], 8, "bulb", np.array([1.0, 0.55, 0.16]) * q.lit)


def cushion(k, q):
    k.soft(-0.27, 0.27, -0.27, 0.27, 0.0, 0.085, q.cloth, 0.04, 0.012)
    k.lathe((0, 0, 0.095), [0, 0.008], [0.012, 0.006], 10, "fabric", q.other)


def rug(k, q):
    w, d = q.size or R.THINGS["rug"][:2]
    turn = q.other
    for i, (g, c) in enumerate(((0.0, q.cloth * 0.8), (0.07, LINEN * 0.8), (0.1, turn), (0.2, q.cloth), (0.235, LINEN * 0.7), (0.25, q.cloth * 1.15))):
        a, b, z = w / 2 - g, d / 2 - g, 0.005 + 0.0004 * i
        if min(a, b) > 0.03:
            k.block(-a, a, -b, b, 0.0 if i == 0 else z - 0.0002, z, "fabric", c)
    n = int((w - 0.6) / 0.24)
    for i in range(n):
        x = (i - (n - 1) / 2) * 0.24
        s = min(0.09, d / 2 - 0.3)
        if s > 0.02:
            k.add([(x - s, 0, 0.0074), (x, -s * 1.5, 0.0074), (x + s, 0, 0.0074), (x, s * 1.5, 0.0074)], [(0, 1, 2, 3)], slot=k.m("fabric"), tint=(LINEN * 0.75, turn)[i % 2])
    for s in (-1, 1):
        for i in range(int(d / 0.03)):
            y = -d / 2 + 0.015 + i * 0.03
            k.block(*sorted((s * w / 2, s * (w / 2 + 0.035))), y - 0.004, y + 0.004, 0, 0.003, "fabric", LINEN * 0.8)


def lamp(k, q):
    """Hangs from the ceiling, where its origin is."""
    if q.flush:
        k.lathe((0, 0, -0.085), [0, 0.015, 0.085], [0.17, 0.2, 0.2], 28, "enamel", (0.24, 0.255, 0.275))
        k.lathe((0, 0, -0.092), [0, 0.01], [0.13, 0.14], 24, "bulb" if q.lit else "glaze", COLD * 0.2 * q.lit if q.lit else COLD * 0.7)
        return
    drop = 0.62 if q.t["z"] > 2.75 else max(q.t["z"] - 2.05, 0.2)
    k.lathe((0, 0, -0.03), [0, 0.03], [0.05, 0.055], 14, "gilt", BRASS)
    k.lathe((0, 0, -drop), [0, drop - 0.02], [0.005, 0.005], 6, "gilt", IRON)
    k.lathe((0, 0, -drop - 0.16), [0, 0.012, 0.13, 0.16, 0.18], [0.19, 0.185, 0.07, 0.045, 0.012], 24, "enamel", q.cloth * 0.7)
    k.lathe((0, 0, -drop - 0.15), [-0.03, 0.0, 0.03, 0.06], [0.012, 0.034, 0.034, 0.012], 12, "bulb" if q.lit else "glaze", np.array([1.0, 0.66, 0.38]) * q.lit if q.lit else (0.6, 0.58, 0.5))


MAKE = {"bed": bed, "single_bed": bed, "nightstand": nightstand, "wardrobe": wardrobe, "chest": chest, "chair": chair, "table": table, "small_table": table, "low_table": low_table, "sofa": seat, "armchair": seat, "bookshelf": bookshelf,
        "desk": desk, "dresser": dresser, "counter": counter, "stove": stove, "tub": tub, "washstand": washstand, "stool": stool, "bench": bench, "shelf": shelf, "shop_counter": shop_counter, "barrel": barrel, "crate": crate,
        "sacks": sacks, "workbench": workbench, "hay": hay, "altar": altar, "candles": candles, "cushion": cushion, "rug": rug, "lamp": lamp}


def thing(p, r, t):
    k = Rooms()
    (tea_table if r.use == "tearoom" and t["kind"] == "small_table" else MAKE[t["kind"]])(k, _Look(p, r, t))
    return k


# ---------------------------------------------------------------- everything inside

def parts(p, put):
    """Hands every part inside a building to put(name, make, place, turn)."""
    h = p.inside
    for st, rooms in enumerate(h.levels):
        z, n = p.floor + st * p.high, st + 1
        for r in rooms:
            x0, y0, x1, y1 = r.rect
            put(f"inside.{n}.{r.name}.floor", lambda r=r: floor(p, r), ((x0 + x1) / 2, (y0 + y1) / 2, z), floor_turn(r))
        if h.ceiling(st) is not None:
            put(f"inside.{n}.ceiling", lambda st=st: ceiling(p, st), (0, 0, z))
        if st < p.storeys - 1:
            put(f"inside.{n}.stairs", lambda st=st: stairs(p, st), (h.stair.x0, h.stair.y0, z))
        if st and guard(p, st):
            put(f"inside.{n}.rail", lambda st=st: guard(p, st), (h.stair.x0, h.stair.y0, z))
        for w in (w for w in h.walls if w["st"] == st):
            f, mid = np.array(w["face"]), (w["lo"] + w["hi"]) / 2

            def at(u, off, w=w, f=f):
                q = np.array([w["at"], u] if w["way"] == "x" else [u, w["at"]]) + f * off
                return (*q, z)
            put(f"inside.{n}.{w['name']}.wall", lambda w=w: wall(p, w), at(mid, -R.THICK / 2), w["turn"])
            if w["door"] is None:
                continue
            put(f"inside.{n}.{w['name']}.door", lambda w=w: doorway(p, w), at(w["door"], 0.0), w["turn"])
            a = math.radians(w["turn"])
            u = -w["hand"] * (R.DOOR[0] / 2 - 0.052)
            x, y, _z = at(w["door"], R.THICK / 2 - 0.022)
            put(f"inside.{n}.{w['name']}.leaf1", lambda w=w: leaf(p, w), (x + u * math.cos(a), y + u * math.sin(a), z), w["turn"] + w["hand"] * max(p.b["ajar"], 84.0))
        for r in rooms:
            for t in r.things:
                put(f"inside.{n}.{t['id']}", lambda r=r, t=t: thing(p, r, t), (*t["at"], z + (t["z"] or R.FLOOR)), t["turn"])
    c = h.stack
    if c:
        fx, fy = c["face"]
        put("inside.hearth", lambda: hearth(p), (c["x"] + fx * 0.36, c["y"] + fy * 0.306, p.floor), math.degrees(math.atan2(fx, -fy)))


def solids(p, k, box):
    """The insides of the collision mesh: walls with their doorways, and a ramp for each flight of stairs."""
    h = p.inside
    for w in h.walls:
        z, tall = p.floor + w["st"] * p.high, _tall(p, w["st"])
        t, runs = R.THICK / 2, [(w["lo"], w["hi"], 0.0, tall)]
        if w["door"] is not None:
            a, b = w["door"] - R.DOOR[0] / 2, w["door"] + R.DOOR[0] / 2
            runs = [q for q in ((w["lo"], a, 0.0, tall), (b, w["hi"], 0.0, tall), (a, b, R.DOOR[1], tall)) if q[1] - q[0] > 0.01]
        for u, v, lo, hi in runs:
            box(*((w["at"] - t, w["at"] + t, u, v) if w["way"] == "x" else (u, v, w["at"] - t, w["at"] + t)), z + lo, z + hi)
    s = h.stair
    for st in range(p.storeys - 1) if s else ():
        z, half = p.floor + st * p.high, s.n // 2 * s.rise
        for x, lo, hi, a, b in ((s.x0, 0.0, half, s.y0, s.turn), (s.x1 - s.wide, half, p.high, s.turn, s.y0)):
            pts = [(u, y, z + v) for u in (x, x + s.wide) for y, v in ((a, lo - 0.15), (a, lo), (b, hi), (b, hi - 0.15))]
            f = [(0, 1, 2, 3), (7, 6, 5, 4), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)]
            k.add(pts, f if b < a else [q[::-1] for q in f], slot=k.m("timber"), tint=(0.1, 0.6, 0.2))
        box(s.x0, s.x1, s.turn, s.y1, z + half - 0.15, z + half)
