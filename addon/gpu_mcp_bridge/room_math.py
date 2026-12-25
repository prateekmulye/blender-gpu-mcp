"""What is inside a building: rooms on its bays, doors that join them, a stair that
stacks from floor to floor, and where each piece of furniture stands.

Only numbers, no Blender calls and no shapes, in the building's own frame (front
towards -Y, ground at 0). Walls between rooms stand on bay lines, so they meet
the outer walls between windows. Every room is joined by a door to the room that
is nearer to the way in, so all of them can be reached. A piece of furniture is
only put where doors, stairs and windows stay clear and a person can still walk
from every door of the room to the front of every piece."""

import math

import numpy as np

from . import building_math as B

THICK = 0.1  # walls between rooms
DOOR = (0.98, 2.06)  # a door between rooms, with its frame
BODY = 0.25  # half the width of someone walking
FLOOR = 0.02  # the boards on top of the bare floor
INSIDES = ("none", "rooms", "furnished")

# Furniture: width along the wall, depth, height, room to leave in front, and where it likes to stand.
# wall: against one; light: against a wall, by a window if it is low enough; middle: free in the room.
THINGS = {
    "bed": (1.5, 2.08, 0.9, 0.0, "wall"), "single_bed": (0.98, 2.04, 0.7, 0.0, "wall"), "nightstand": (0.42, 0.38, 0.72, 0.0, "beside"), "wardrobe": (1.15, 0.58, 1.98, 0.65, "wall"),
    "chest": (0.96, 0.46, 0.86, 0.6, "wall"), "chair": (0.46, 0.5, 0.94, 0.0, "round"), "table": (1.5, 0.84, 0.76, 0.0, "middle"), "small_table": (0.86, 0.8, 0.75, 0.0, "middle"),
    "low_table": (1.0, 0.58, 0.42, 0.0, "front"), "sofa": (1.75, 0.84, 0.86, 0.5, "wall"), "armchair": (0.8, 0.82, 0.98, 0.5, "wall"), "bookshelf": (1.0, 0.32, 1.95, 0.6, "wall"), "desk": (1.2, 0.62, 0.77, 0.75, "light"),
    "dresser": (1.3, 0.44, 1.92, 0.65, "wall"), "counter": (1.7, 0.6, 0.9, 0.75, "light"), "stove": (0.84, 0.62, 1.85, 0.75, "wall"), "tub": (1.6, 0.74, 0.6, 0.5, "wall"), "washstand": (0.76, 0.46, 0.84, 0.6, "light"),
    "stool": (0.36, 0.36, 0.46, 0.0, "wall"), "bench": (1.2, 0.36, 0.46, 0.5, "wall"), "shelf": (1.3, 0.4, 1.8, 0.65, "wall"), "shop_counter": (1.7, 0.6, 0.98, 0.7, "middle"), "barrel": (0.62, 0.62, 0.88, 0.0, "wall"),
    "crate": (0.62, 0.5, 0.44, 0.0, "wall"), "sacks": (0.8, 0.6, 0.6, 0.0, "wall"), "workbench": (1.9, 0.72, 0.9, 0.8, "light"), "hay": (1.9, 1.0, 1.1, 0.0, "wall"), "altar": (1.7, 0.66, 0.88, 0.9, "back"),
    "candles": (0.36, 0.36, 1.3, 0.0, "flank"), "cushion": (0.56, 0.56, 0.1, 0.0, "rows"), "rug": (1.8, 1.2, 0.007, 0.0, "under"), "lamp": (0.4, 0.4, 0.0, 0.0, "hang"),
}
# What a room holds, the most needed first; what does not fit is left out. a>b puts b with a, x2 asks for two, a/b takes b where a does not fit.
USES = {
    "hall": ("chest", "bench", "lamp"), "landing": ("chest", "lamp"), "living": ("sofa", "sofa>rug", "sofa>low_table", "armchair", "bookshelf", "chest", "armchair", "lamp"),
    "kitchen": ("stove", "counter", "dresser", "table/small_table", "table>chair x4", "counter", "lamp"), "great_room": ("table/small_table", "table>chair x4", "counter", "dresser", "armchair", "sofa", "chest", "lamp"),
    "dining": ("table/small_table", "table>rug", "table>chair x4", "dresser", "chest", "lamp"), "bedroom": ("bed", "bed>nightstand", "wardrobe", "bed>rug", "chest", "bed>nightstand", "desk", "desk>chair x1", "lamp"),
    "small_bedroom": ("single_bed", "single_bed>nightstand", "wardrobe", "desk", "desk>chair x1", "single_bed>rug", "lamp"), "bath": ("tub", "washstand", "stool", "lamp"),
    "closet": ("wardrobe", "chest"), "study": ("desk", "desk>chair x1", "bookshelf", "bookshelf", "armchair", "lamp"), "pantry": ("shelf", "barrel", "sacks", "shelf", "crate"),
    "shop": ("shop_counter", "shelf", "shelf", "shelf", "barrel", "crate", "sacks", "lamp"), "workshop": ("workbench", "shelf", "workbench", "barrel", "crate", "stool", "crate"), "store": ("shelf", "crate", "barrel", "sacks", "shelf", "crate", "barrel"),
    "barn": ("hay", "hay", "hay", "crate", "barrel", "sacks", "barrel"), "shrine": ("altar", "altar>candles", "altar>cushion x6", "chest"), "tearoom": ("small_table", "small_table>cushion x4", "dresser", "chest"), "empty": (),
}
WHOLE = {"temple": "shrine", "pagoda": "shrine", "teahouse": "tearoom", "barn": "barn", "shed": "store"}  # these stay one room on each floor
OPEN_ROOF = ("temple", "teahouse", "barn", "shed", "workshop")  # no ceiling under the roof of these


def leaf_foot(w):
    """The hinge of the leaf in a wall between two rooms, and which way the wall runs, in radians."""
    a, u = math.radians(w["turn"]), -w["hand"] * (DOOR[0] / 2 - 0.052)
    x, y = (w["at"], w["door"]) if w["way"] == "x" else (w["door"], w["at"])
    off = THICK / 2 - 0.022
    return x + w["face"][0] * off + u * math.cos(a), y + w["face"][1] * off + u * math.sin(a), a


class Stair:
    """Two flights side by side with a landing between them. It begins and ends at the same place, so one floor's stands on the next."""

    def __init__(self, x0, x1, y0, y1, n, go, wide, high):
        self.x0, self.x1, self.y0, self.y1, self.n, self.go, self.wide, self.high = x0, x1, y0, y1, n, go, wide, high
        self.rise, self.turn = high / n, y0 + (n // 2 - 1) * go  # where the landing begins

    def path(self):
        """The middle of every tread and of the landing, going up: x, y, height."""
        m, a, b = self.n // 2, self.x0 + self.wide / 2, self.x1 - self.wide / 2
        up = [(a, self.y0 + (i + 0.5) * self.go, (i + 1) * self.rise) for i in range(m - 1)]
        mid = [(x, (self.turn + self.y1) / 2, m * self.rise) for x in (a, b)]
        return up + mid + [(b, self.turn - (i + 0.5) * self.go, (m + i + 1) * self.rise) for i in range(m - 1)]


class Room:
    def __init__(self, st, name, cells, rect):
        self.st, self.name, self.cells, self.rect = st, name, cells, rect  # rect: x0, y0, x1, y1 between the faces of its walls
        self.use, self.doors, self.things, self.left_out, self.steps = None, [], [], [], 0

    @property
    def area(self):
        x0, y0, x1, y1 = self.rect
        return (x1 - x0) * (y1 - y0)

    @property
    def key(self):
        return f"{self.st + 1}.{self.name}"


class Inside:
    def __init__(self, p):
        self.p, self.style = p, p.b["style"]
        if p.s["walls"] == "open":
            raise ValueError(f"a {self.style} with open walls has no inside")
        t = max(p.thick, 0.1)
        self.inner = [(-a + t, -c + t, a - t, c - t) for a, c in (p.half(st) for st in range(p.storeys))]
        x0, y0, x1, y1 = self.inner[-1] if p.inset > 0 else self.inner[0]
        if min(x1 - x0, y1 - y0) < 1.7:
            raise ValueError(f"it is too narrow for rooms: {min(x1 - x0, y1 - y0):.1f} m between its walls and 1.7 m needed. Give it more or wider bays")
        ks = p.side("front", 0)[3]
        self.core = ks.index(p.door_bay) if p.door_bay in ks else len(ks) // 2
        self.whole = WHOLE.get(self.style)
        self.twin = p.twin.inside if p.twin else None  # built another way the rooms stay the same rooms, only their walls are thicker
        self.stair = self._stair(x0, y0, x1, y1) if p.storeys > 1 else None
        self.levels = [self._rooms(st) for st in range(p.storeys)]
        self.stack = self._stack()
        self.walls = [w for st in range(p.storeys) for w in self._walls(st)]
        self._name_uses()
        if p.b.get("inside") == "furnished":
            for r in self.rooms():
                _Furnish(self, r)

    def rooms(self):
        return [r for level in self.levels for r in level]

    # ------------------------------------------------ what goes through every floor

    def _stair(self, x0, y0, x1, y1):
        p = self.p
        lines = p.side("front", 0)[2]
        a = max(lines[self.core] + THICK / 2, x0)
        b = min(lines[self.core + 1] - THICK / 2, x1)
        wide = min((b - a - 0.1) / 2, 1.05)
        n = 2 * math.ceil(p.high / 0.19 / 2 - 1e-9)
        for go in (0.25, 0.23, 0.21):
            deep = (n // 2 - 1) * go + max(min(wide, 0.95), 0.75)
            if wide >= 0.74 and y1 - deep - y0 >= 1.0:
                return Stair(a, a + 2 * wide + 0.1, y1 - deep, y1, n, go, wide, p.high)
        need = (n // 2 - 1) * 0.21 + 0.75 + 1.0
        raise ValueError(f"its stair needs a bay of {1.58 + THICK + 0.05:.1f} m and {need:.1f} m from front to back between the walls; there is {b - a:.1f} m and {y1 - y0:.1f} m. "
                         f"Give it bays [{p.nx}, {max(p.ny + 1, math.ceil((need + 2 * max(p.thick, 0.1)) / p.bay))}], a wider bay, or one storey")

    def _stack(self):
        """Where the chimney stands once there are rooms: against a wall, with its fireplace towards the room."""
        p = self.p
        if self.twin:
            c = self.twin.stack
            if c is None:
                return None
            x0, _y0, x1, y1 = self.inner[0]
            at = {(0, -1): {"y": y1 - 0.306}, (1, 0): {"x": x0 + 0.36}, (-1, 0): {"x": x1 - 0.36}}[c["face"]]
            return {**c, **at}
        form = dict(p.roofs()).get("roof")
        if not p.s["chimney"] or form is None:
            return None
        x0, y0, x1, y1 = self.inner[0]
        ax, ay = 0.36, 0.306
        if form.across:
            x = p.side("front", 0)[2]
            at = x[self.core + 1] + THICK / 2 + 0.78 if self.core + 1 < p.nx else x[self.core] - THICK / 2 - 0.78  # room for its fireplace beside the wall
            return {"x": float(at), "y": y1 - ay, "face": (0, -1)}
        cut = p.ny % 2 == 0 and any(r.cells[2] == p.ny // 2 and r.cells[1] == p.nx for r in self.levels[0])
        y = min(0.83 if cut else 0.35, y1 - 0.78)  # its fireplace, 1.6 m wide, clear of a wall across the middle
        s = self.stair
        if s and s.x1 > x1 - 1.7 and s.x0 > x0 + 1.7:  # the stair has the right wall
            cut = p.ny % 2 == 0 and any(r.cells[2] == p.ny // 2 and r.cells[0] == 0 for r in self.levels[0])
            return {"x": x0 + ax, "y": min(0.83 if cut else 0.35, y1 - 0.78), "face": (1, 0)}
        if s and s.x1 > x1 - 1.7:  # one room wide: before the foot of the stair
            y = min(y, s.y0 - 0.9 - 0.72)
        return {"x": x1 - ax, "y": y, "face": (-1, 0)}

    def hides(self, side, st, x0, x1):
        """True where the stair or the chimney stands behind a stretch of outer wall, given along that wall."""
        s, c = self.stair, self.stack
        if s and side == "back" and -s.x1 < x1 and -s.x0 > x0:
            return True
        if c and side == "back" and c["face"] == (0, -1):
            return -c["x"] - 0.36 < x1 and -c["x"] + 0.36 > x0
        ix0, _iy0, ix1, _iy1 = self.inner[st]
        if s and (side == "right" and ix1 - s.x1 < 0.4 and s.y0 < x1 and s.y1 > x0 or side == "left" and s.x0 - ix0 < 0.4 and s.y0 < -x0 and s.y1 > -x1):
            return True
        if c and side == "right" and c["face"] == (-1, 0):
            return c["y"] - 0.31 < x1 and c["y"] + 0.31 > x0
        if c and side == "left" and c["face"] == (1, 0):
            return c["y"] - 0.31 < -x0 and c["y"] + 0.31 > -x1
        return False

    def leaves_by(self, side, st):
        """Where the open leaves of inside doors stand close behind an outer wall, along that wall."""
        turn, far = math.radians(-B.TURN[side]), self.p.side(side, st)[1]
        for w in self.walls:
            if w["st"] != st or w["door"] is None:
                continue
            x, y, a = leaf_foot(w)
            b = a + math.radians(w["hand"] * max(self.p.b["ajar"], 84.0))
            s = -w["hand"]
            ends = np.array([(x, y), (x - s * DOOR[0] * math.cos(b), y - s * DOOR[0] * math.sin(b))])
            u = ends @ [math.cos(turn), -math.sin(turn)]
            v = ends @ [math.sin(turn), math.cos(turn)] + far  # metres in from the face of the wall
            if v.min() < self.p.thick + 0.3:
                yield float(u.min()) - 0.04, float(u.max()) + 0.04

    # ------------------------------------------------ rooms

    def lines(self, st):
        p, (x0, y0, x1, y1) = self.p, self.inner[st]
        a, c = p.half(st)
        xs, ys = B.lines(p.nx, p.bay, a)[0].copy(), B.lines(p.ny, p.bay, c)[0].copy()
        xs[0], xs[-1], ys[0], ys[-1] = x0, x1, y0, y1
        return xs, ys

    def _rooms(self, st):
        p, core = self.p, self.core
        xs, ys = self.lines(st)
        if self.twin:
            areas = [r.cells for r in self.twin.levels[st]]
        elif self.whole or p.nx == 1:
            areas = [(0, p.nx, 0, p.ny)]
        else:
            left, right = (0, core, 0, p.ny), (core + 1, p.nx, 0, p.ny)
            join = None
            if st == 0 and self.style == "shop":
                join = "left" if core else "right"
            elif self.style == "workshop" and st == 0 or p.storeys == 1:
                join = "right" if core + 1 < p.nx else "left"
            mid = (core, core + 1, 0, p.ny)
            if join == "left":
                mid, left = (0, core + 1, 0, p.ny), None
            elif join == "right":
                mid, right = (core, p.nx, 0, p.ny), None
            most = 40.0 if self.style in ("workshop", "shop") and st == 0 else 24.0 if st == 0 and self.style != "apartment" else 19.0
            areas = [mid]
            for a in (left, right):
                if a and a[1] > a[0]:
                    areas += self._split(a, xs, ys, most)
        out = []
        for c0, c1, r0, r1 in areas:
            near = min(range(c0, c1), key=lambda c: abs(c - core))
            h = THICK / 2
            rect = (xs[c0] + (h if c0 else 0), ys[r0] + (h if r0 else 0), xs[c1] - (h if c1 < p.nx else 0), ys[r1] - (h if r1 < p.ny else 0))
            out.append(Room(st, f"{near - p.nx // 2}_{r0}", (c0, c1, r0, r1), tuple(float(v) for v in rect)))
        return out

    def _split(self, a, xs, ys, most):
        """Cut a stretch of floor along bay lines until each piece is a room."""
        c0, c1, r0, r1 = a
        w, d = xs[c1] - xs[c0], ys[r1] - ys[r0]
        long = max(w, d) / max(min(w, d), 0.1)
        if w * d <= most and long < 2.3 or c1 - c0 == 1 and r1 - r0 == 1:
            return [a]
        if d >= w and r1 - r0 > 1 or c1 - c0 == 1:
            m = r0 + (r1 - r0 + 1) // 2
            return self._split((c0, c1, r0, m), xs, ys, most) + self._split((c0, c1, m, r1), xs, ys, most)
        m = c0 + (c1 - c0 + 1) // 2 if c0 > self.core else c1 - (c1 - c0 + 1) // 2
        return self._split((c0, m, r0, r1), xs, ys, most) + self._split((m, c1, r0, r1), xs, ys, most)

    def first(self, st):
        """The room one arrives in on a floor, and where."""
        s = self.stair
        if st:
            at = (s.x1 - s.wide / 2, s.y0 - 0.35)
        else:
            i = self.core
            h = self.p.opening("front", 0, i)
            at = (h["at"] if h else (self.p.side("front", 0)[2][i] + self.p.side("front", 0)[2][i + 1]) / 2, self.inner[0][1] + 0.4)
        c = self.core
        return next(r for r in self.levels[st] if r.cells[0] <= c < r.cells[1] and r.cells[2] == 0), at

    def _walls(self, st):
        rooms, out = self.levels[st], []
        shared = []
        for i, a in enumerate(rooms):
            for b in rooms[i + 1:]:
                (a0, a1, a2, a3), (b0, b1, b2, b3) = a.cells, b.cells
                xs, ys = self.lines(st)
                r0, r1, c0, c1 = max(a2, b2), min(a3, b3), max(a0, b0), min(a1, b1)
                if (a1 == b0 or b1 == a0) and r1 > r0:
                    shared.append((a, b, "x", a1 if a1 == b0 else b1, r0, r1, float(xs[a1 if a1 == b0 else b1]), float(ys[r0]), float(ys[r1])))
                elif (a3 == b2 or b3 == a2) and c1 > c0:
                    shared.append((a, b, "y", a3 if a3 == b2 else b3, c0, c1, float(ys[a3 if a3 == b2 else b3]), float(xs[c0]), float(xs[c1])))
        # Doors: outwards from where one arrives, each room by its longest wall with a room already reached.
        first, _at = self.first(st)
        done, doors = {first.name}, {}
        ring, step = [first], 0
        while ring:
            step += 1
            found = {}
            for n, (a, b, way, _l, _i, _j, at, lo, hi) in enumerate(shared):
                for u, v in ((a, b), (b, a)):
                    if u in ring and v.name not in done:
                        s0, s1 = lo + THICK, hi - THICK
                        if self.stair and way == "x" and self.stair.x0 - 0.95 < at < self.stair.x1 + 0.95:  # nobody gets round beside it
                            s1 = min(s1, self.stair.y0 - 0.02)
                        if self.stack and way == "x":  # its leaf needs room before the fireplace
                            y, deep, half = self.stack["y"], *((0.86, 0.8) if st == 0 else (0.4, 0.4))
                            if abs(at - self.stack["x"]) < deep + 1.0 and s0 < y + half and s1 > y - half:
                                s0, s1 = max(((s0, y - half), (y + half, s1)), key=lambda q: q[1] - q[0])
                        if s1 - s0 >= DOOR[0] + 0.04 and (v.name not in found or s1 - s0 > found[v.name][1] + 1e-6):
                            found[v.name] = (n, s1 - s0, u, v, s0, s1)
            for n, _l, u, v, s0, s1 in found.values():
                # By the end that is nearer the stair or the middle of the house, where people come from.
                late = shared[n][2] == "x" and u is first or shared[n][2] == "y" and (s0 + s1) / 2 < (self.p.side("front", 0)[2][self.core] + self.p.side("front", 0)[2][self.core + 1]) / 2
                doors[n] = (u, v, s1 - DOOR[0] / 2 - 0.05 if late else s0 + DOOR[0] / 2 + 0.05, late)
                v.steps = step
            ring = [v for _n, _l, _u, v, _a, _b in found.values()]
            done |= {v.name for v in ring}
        lost = [r.name for r in rooms if r.name not in done]
        if lost:
            raise ValueError(f"room {st + 1}.{lost[0]} could not be given a door; use other bays")
        for n, (a, b, way, line, i, j, at, lo, hi) in enumerate(shared):
            # A wall that runs into another one stops at its face; where two cross, the one from front to back goes through.
            ends = []
            for k, v, sgn in ((i, lo, 1), (j, hi, -1)):
                edge = k == 0 or k == (self.p.ny if way == "x" else self.p.nx)
                through = any(w[2] != way and w[3] == k and w[4] < line < w[5] or w[2] != way and w[3] == k and (w[4] == line or w[5] == line) and way == "y" for w in shared)
                ends.append(v + (sgn * THICK / 2 if through and not edge else 0))
            u, v, door, late = doors.get(n, (a, b, None, False))
            du, dv = ((u.rect[0] + u.rect[2]) / 2, (u.rect[1] + u.rect[3]) / 2), ((v.rect[0] + v.rect[2]) / 2, (v.rect[1] + v.rect[3]) / 2)
            face = (1.0 if dv[0] > du[0] else -1.0, 0.0) if way == "x" else (0.0, 1.0 if dv[1] > du[1] else -1.0)
            w = {"st": st, "a": u, "b": v, "way": way, "at": at, "lo": ends[0], "hi": ends[1], "door": door, "face": face, "turn": math.degrees(math.atan2(-face[0], face[1])),
                 "name": f"{u.name}_to_{v.name}"}
            if door is not None:
                # Local x runs along (face[1], -face[0]); the hinge is at the end with the nearer corner.
                w["hand"] = -1 if (late if (face[1] if way == "y" else -face[0]) > 0 else not late) else 1
                u.doors.append((w, -1))
                v.doors.append((w, 1))
            out.append(w)
        return out

    def _name_uses(self):
        p = self.p
        if self.twin:
            for r, was in zip(self.rooms(), self.twin.rooms()):
                r.use = was.use
            return
        given = dict(p.b.get("rooms") or {})
        for st, rooms in enumerate(self.levels):
            first = self.first(st)[0]
            rest = sorted((r for r in rooms if r is not first), key=lambda r: (-round(r.area, 2), r.name))
            if self.whole:
                first.use = self.whole
            elif self.style == "shop" and st == 0:
                first.use = "shop"
                for r, u in zip(rest, ("kitchen", "store", "pantry")):
                    r.use = u
            elif self.style == "workshop" and st == 0:
                first.use = "workshop"
            elif self.stair is None:
                first.use = "great_room" if first.area > 11 else "living"
                for r, u in zip(rest, ("bedroom", "small_bedroom", "bath")):
                    r.use = u
            elif p.nx == 1:
                first.use = ("living", "bedroom")[st > 0]
            elif self.style == "apartment":
                first.use = "hall" if st == 0 else "landing"
                for half in (1, -1):  # one flat on each side of the stairs
                    mine = [r for r in rest if (r.cells[0] > self.core) == (half > 0)]
                    mine.sort(key=lambda r: (r.steps, -round(r.area, 2), r.name))
                    ends = [r for r in mine[1:] if len(r.doors) == 1]
                    if mine:
                        mine[0].use = "living"
                    if ends:
                        min(ends, key=lambda r: r.area).use = "bath"
                    left = [r for r in mine if r.use is None]
                    for r, u in zip(left, ("kitchen", "bedroom", "small_bedroom", "study")):
                        r.use = u
            elif st == 0:
                first.use = "hall"
                warm = next((r for r in rest if self.stack and r.rect[0] - 0.1 < self.stack["x"] < r.rect[2] + 0.1 and r.rect[1] - 0.1 < self.stack["y"] < r.rect[3] + 0.1), None)
                if warm and len(rest) > 1:
                    warm.use = "kitchen"
                for r, u in zip([r for r in rest if r.use is None and r.area > 8], ("living", *(() if warm and len(rest) > 1 else ("kitchen",)), "dining", "study")):
                    r.use = u
            else:
                first.use = "landing"
                ends = [r for r in rest if len(r.doors) == 1]
                small = min(ends, key=lambda r: (round(r.area, 2), r.name)) if ends else None
                if small and st == 1 and len(rest) > 1 and (small.area < 9 or len(rest) > 2):
                    small.use = "bath"
                for r, u in zip([r for r in rest if r.use is None and r.area > 5.5], ("bedroom", "small_bedroom", "study")):
                    r.use = u
            for r in rooms:
                if r.use is None:
                    r.use = ("pantry" if st == 0 else "closet" if r.area < 5.5 else "small_bedroom") if r.area < 9 else "store" if self.style in ("shop", "workshop") else "study"
                if r.use == "bedroom" and r.area < 8.5:
                    r.use = "small_bedroom"
                r.use = given.pop(r.key, r.use)
        if given:
            raise ValueError(f"there is no room {sorted(given)[0]}; its rooms are {', '.join(f'{r.key} ({r.use})' for r in self.rooms())}")

    def ceiling(self, st):
        """Height of the ceiling above a floor. None where one looks up into the roof."""
        p = self.p
        if st == p.storeys - 1 and self.style in OPEN_ROOF and p.s["roof"] != "flat":
            return None
        return p.high - 0.14 if st < p.storeys - 1 else p.high - 0.05


def _over(a, b, by=1e-6):
    return a[0] < b[2] - by and a[2] > b[0] + by and a[1] < b[3] - by and a[3] > b[1] + by


class _Furnish:
    """Puts the furniture of one room in its place, one piece after the other."""

    def __init__(self, inside, r):
        self.h, self.p, self.r = inside, inside.p, r
        x0, y0, x1, y1 = r.rect
        self.gap = 0.1 if self.p.s["frame"] == "columns" else 0.035
        self.solid, self.clear, self.points, self.windows = [], [], [], {s: [] for s in B.SIDES}
        self.ports, self.light = [], []
        for w, way in r.doors:
            f = np.array(w["face"]) * way
            c = np.array([w["at"], w["door"]] if w["way"] == "x" else [w["door"], w["at"]])
            self._port(c, f, DOOR[0] / 2 + 0.03, 0.95)
        for side in B.SIDES:
            half, far, _x, ks = self.p.side(side, r.st)
            a = math.radians(B.TURN[side])
            for i in range(len(ks)):
                o = self.p.opening(side, r.st, i)
                if o is None:
                    continue
                x, y = o["at"], -far
                at = np.array([x * math.cos(a) - y * math.sin(a), x * math.sin(a) + y * math.cos(a)])
                f = np.array([-math.sin(a), math.cos(a)])
                on = at + f * (self.p.thick + 0.3)
                if not (x0 - 0.05 < on[0] < x1 + 0.05 and y0 - 0.05 < on[1] < y1 + 0.05):
                    continue
                if o["kind"] == "window":
                    u = at[0] if f[1] else at[1]
                    self.windows[side].append((u - o["w"] / 2 - 0.05, u + o["w"] / 2 + 0.05, o["lo"]))
                    far_, s = at + f * (self.p.thick + 0.55), np.array([abs(f[1]), abs(f[0])]) * o["w"] * 0.4
                    self.light.append(((*(np.minimum(at, far_) - s), *(np.maximum(at, far_) + s)), o["lo"]))
                else:
                    long = o["w"] / 2 if o["kit"] == "lattice" else 0.75 if o["kit"] in ("barn", "open") else o["w"]
                    self._port(at + f * self.p.thick, f, o["w"] / 2, max(long + 0.05, 0.9))
        s, c = inside.stair, inside.stack
        if s and r is inside.first(r.st)[0]:
            self.solid.append((s.x0, s.y0, s.x1, s.y1))
            self.clear.append((s.x0 - 0.1, s.y0 - 0.85, s.x1 + 0.1, s.y0))
            self.points.append(np.array([s.x0 + s.wide / 2, s.y0 - 0.3]))
            if r.st:
                self.points.append(np.array([s.x1 - s.wide / 2, s.y0 - 0.3]))
        if c and _over((c["x"] - 0.4, c["y"] - 0.35, c["x"] + 0.4, c["y"] + 0.35), r.rect):
            fx, fy = c["face"]
            self.solid.append((c["x"] - 0.37, c["y"] - 0.32, c["x"] + 0.37, c["y"] + 0.32))
            if r.st == 0:
                m = np.array([c["x"] + fx * 0.36, c["y"] + fy * 0.306])
                self.solid.append(tuple(np.concatenate([np.minimum(m - [abs(fy) * 0.72, abs(fx) * 0.72], m + [fx * 0.45, fy * 0.45] - np.array([abs(fy) * 0.72, abs(fx) * 0.72])), np.maximum(m + [abs(fy) * 0.72, abs(fx) * 0.72], m + [fx * 0.45, fy * 0.45] + np.array([abs(fy) * 0.72, abs(fx) * 0.72]))])))
                far = m + np.array([fx, fy]) * 1.2
                self.clear.append((min(m[0], far[0]) - abs(fy) * 0.6, min(m[1], far[1]) - abs(fx) * 0.6, max(m[0], far[0]) + abs(fy) * 0.6, max(m[1], far[1]) + abs(fx) * 0.6))
        self.count, self.where, self.firm = {}, {}, len(self.points)
        for want in USES[r.use]:
            what, _, n = want.partition(" x")
            host, _, kind = what.rpartition(">")
            got = self._with(host, kind, int(n or 1)) if host else any(self._put(q) for q in kind.split("/"))
            if not got and self.where.get(host, True):
                r.left_out.append(kind.split("/")[0])

    def _port(self, at, f, half, deep):
        """A doorway: nothing may stand in it or where its leaf swings."""
        s = np.array([abs(f[1]), abs(f[0])]) * half
        far = at + f * deep
        self.clear.append((*(np.minimum(at, far) - s), *(np.maximum(at, far) + s)))
        self.points.append(at + f * 0.4)
        self.ports.append(at)

    def _add(self, kind, at, turn, rect, front=None, z=0.0):
        n = self.count[kind] = self.count.get(kind, 0) + 1
        t = {"id": f"{self.r.name}.{kind}{n}", "kind": kind, "at": (round(float(at[0]), 4), round(float(at[1]), 4)), "turn": float(turn), "z": z, "rect": tuple(float(v) for v in rect)}
        self.r.things.append(t)
        self.where.setdefault(kind, []).append(t)
        if THINGS[kind][2] > 0.03:
            self.solid.append(t["rect"])
        if front is not None:
            self.points.append(np.asarray(front))
        return t

    def _free(self, rect, front=None, but=()):
        x0, y0, x1, y1 = self.r.rect
        if rect[0] < x0 - 1e-6 or rect[1] < y0 - 1e-6 or rect[2] > x1 + 1e-6 or rect[3] > y1 + 1e-6:
            return False
        if any(_over(rect, q) for q in self.solid) or any(_over(rect, q) for q in self.clear if q not in but):
            return False
        return front is None or not any(_over(front, q) for q in self.solid) and front[0] > x0 - 0.05 and front[1] > y0 - 0.05 and front[2] < x1 + 0.05 and front[3] < y1 + 0.05

    def _walks(self, rect, more=()):
        """With this piece in place, can someone still get from every door to every other and to the front of every piece?"""
        x0, y0, x1, y1 = self.r.rect
        s = 0.1
        gx, gy = np.arange(x0 + BODY, x1 - BODY + 1e-6, s), np.arange(y0 + BODY, y1 - BODY + 1e-6, s)
        if not len(gx) or not len(gy):
            return False
        ok = np.ones((len(gx), len(gy)), bool)
        b = BODY - 0.02
        for q in [*self.solid, rect]:
            ok[np.ix_((gx > q[0] - b) & (gx < q[2] + b), (gy > q[1] - b) & (gy < q[3] + b))] = False
        must = self.firm  # doors and stairs have to be reached at their very place
        pts = [*self.points, *more]
        if not pts:
            return bool(ok.any())
        cells = []
        for i, u in enumerate(pts):
            d = np.hypot(gx[:, None] - u[0], gy[None] - u[1])
            d[~ok] = np.inf
            c = np.unravel_index(d.argmin(), d.shape)
            if not d[c] <= (0.2 if i < must else 0.45):
                return False
            cells.append(c)
        seen = np.zeros_like(ok)
        seen[cells[0]] = True
        n = 0
        while (m := int(seen.sum())) != n:
            n = m
            for _ in range(4):
                g = seen.copy()
                g[1:] |= seen[:-1]
                g[:-1] |= seen[1:]
                g[:, 1:] |= seen[:, :-1]
                g[:, :-1] |= seen[:, 1:]
                seen = g & ok
        return all(seen[c] for c in cells)

    def _put(self, kind):
        w, d, h, front, likes = THINGS[kind]
        if likes == "hang":
            top = self.h.ceiling(self.r.st)
            if top is None or top < 2.35:
                return False
            t = self.where.get("table") or self.where.get("small_table")
            at = np.array(t[0]["at"]) if t else self._middle()
            self._add(kind, at, 0, (at[0] - 0.2, at[1] - 0.2, at[0] + 0.2, at[1] + 0.2), z=top)
            self.solid.pop() if THINGS[kind][2] > 0.03 else None
            return True
        if likes == "middle":
            return self._free_standing(kind)
        x0, y0, x1, y1 = self.r.rect
        ways = {"front": (0, 1, y0, x0, x1), "right": (-1, 0, x1, y0, y1), "back": (0, -1, y1, x0, x1), "left": (1, 0, x0, y0, y1)}
        best = []
        for side, (fx, fy, plane, lo, hi) in ways.items():
            us = np.arange(lo + self.gap + w / 2, hi - self.gap - w / 2 + 1e-6, 0.1)
            if not len(us):
                continue
            us = np.append(us, hi - self.gap - w / 2)
            for u in us:
                off = plane + (fx + fy) * self.gap
                rect = (u - w / 2, min(off, off + fy * d), u + w / 2, max(off, off + fy * d)) if fy else (min(off, off + fx * d), u - w / 2, max(off, off + fx * d), u + w / 2)
                fr = None
                if front:
                    e = off + (fx + fy) * d
                    fr = (u - w * 0.4, min(e, e + fy * front), u + w * 0.4, max(e, e + fy * front)) if fy else (min(e, e + fx * front), u - w * 0.4, max(e, e + fx * front), u + w * 0.4)
                under = [q for q in self.windows[side] if q[0] < u + w / 2 and q[1] > u - w / 2]
                if any(h > q[2] - 0.02 for q in under) or not self._free(rect, fr) or any(h > q[1] and _over(rect, q[0]) for q in self.light):
                    continue
                mid = np.array([(rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2])
                far = min((float(np.hypot(*(mid - q))) for q in self.ports), default=2.0)
                # Neat rooms have their pieces in corners and side by side.
                edges = [u - w / 2 - lo, hi - u - w / 2]
                for q in self.solid:
                    a, b, near = (q[0], q[2], min(abs(q[1] - plane), abs(q[3] - plane))) if fy else (q[1], q[3], min(abs(q[0] - plane), abs(q[2] - plane)))
                    if near < 0.3:
                        edges += [abs(u - w / 2 - b), abs(a - u - w / 2)]
                score = 0.45 * min(far, 3.5) - 0.8 * min(min(edges), 1.0) + (0.9 * bool(under) if likes == "light" else 0.35 * (not under) if h > 1.2 else 0)
                if likes == "back":
                    score = 2.0 * (side == "back") + 0.5 * min(far, 6.0) - 0.9 * abs(u - (lo + hi) / 2) / max(hi - lo, 1)
                if kind == "bed":
                    score = 0.35 * min(far, 3.0) - 0.9 * abs(u - (lo + hi) / 2) / max(hi - lo, 1) + 0.3 * (not under)
                turn = {"front": 180.0, "right": 270.0, "back": 0.0, "left": 90.0}[side]
                best.append((-round(score, 4), side, float(u), rect, turn, (fx, fy)))
        best.sort(key=lambda q: q[:3])
        for _s, _side, _u, rect, turn, (fx, fy) in best[:40]:
            mid = np.array([(rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2])
            at = mid + np.array([fx, fy]) * (d / 2 + 0.32) if front else None
            if self._walks(rect, [at] if front else ()):
                self._add(kind, mid, turn, rect, at)
                if front:
                    t = self.where[kind][-1]
                    e = np.array([fx, fy], float)
                    p, q = mid + e * d / 2, mid + e * (d / 2 + front)
                    s = np.array([abs(fy), abs(fx)]) * w * 0.4
                    t["front"] = (*(np.minimum(p, q) - s), *(np.maximum(p, q) + s))
                    self.clear.append(t["front"])
                return True
        return False

    def _middle(self):
        x0, y0, x1, y1 = self.r.rect
        s = self.h.stair
        if s and self.r is self.h.first(self.r.st)[0]:
            if s.x0 - x0 < 1 and x1 - s.x1 < 1:
                y1 = s.y0
            elif x1 - s.x1 >= s.x0 - x0:
                x0 = s.x1
            else:
                x1 = s.x0
        return np.array([(x0 + x1) / 2, (y0 + y1) / 2])

    def _free_standing(self, kind):
        w, d, _h, _f, _l = THINGS[kind]
        m = self._middle()
        x0, y0, x1, y1 = self.r.rect
        best = []
        for turn in (0.0, 90.0):
            a, b = (w, d) if not turn else (d, w)
            for x in np.arange(x0 + a / 2 + 0.05, x1 - a / 2, 0.15):
                for y in np.arange(y0 + b / 2 + 0.05, y1 - b / 2, 0.15):
                    best.append((round(math.hypot(x - m[0], y - m[1]), 3), turn, float(x), float(y), a, b))
        # Best with room for chairs on every side, then on two of them.
        rings = ((0.42, 0.42), (0.0, 0.42), (0.42, 0.0)) if kind != "shop_counter" else ((0.0, 0.0),)
        spot = [None] * len(rings)
        for _s, turn, x, y, a, b in sorted(best)[:400]:
            rect = (x - a / 2, y - b / 2, x + a / 2, y + b / 2)
            if not self._free(rect):
                continue
            for i, (gx, gy) in enumerate(rings):
                grown = (rect[0] - gx, rect[1] - gy, rect[2] + gx, rect[3] + gy)
                if spot[i] is None and not any(_over(grown, q) for q in self.solid) and self._walks(grown):
                    spot[i] = ((x, y), turn, rect)
            if spot[0]:
                break
        got = next((s for s in spot if s), None)
        if got:
            self._add(kind, *got)
        return bool(got)

    def _with(self, host, kind, n):
        """Pieces that belong to another: chairs round a table, a nightstand by a bed, a rug under it."""
        if host == "table" and not self.where.get(host):
            host = "small_table"
        if not self.where.get(host):
            return False
        t = self.where[host][-1]
        w, d, _h, _f, _l = THINGS[kind]
        W, D = THINGS[host][:2]
        a = math.radians(t["turn"])
        cos, sin = math.cos(a), math.sin(a)

        def spot(x, y, more, kind=kind):  # in the host's frame, its back towards +y
            at = (t["at"][0] + x * cos - y * sin, t["at"][1] + x * sin + y * cos)
            turn = (t["turn"] + more) % 360
            a, b = (w, d) if round(turn / 90) % 2 == 0 else (d, w)
            return at, turn, (at[0] - a / 2, at[1] - b / 2, at[0] + a / 2, at[1] + b / 2)
        if kind == "chair" and host == "desk":
            rows = [spot(0, -D / 2 - 0.12, 180)]
        elif kind == "chair":
            q = D / 2 + 0.13
            rows = [spot(-W / 4, -q, 180), spot(W / 4, q, 0), spot(W / 4, -q, 180), spot(-W / 4, q, 0)] if W > 1.2 else [spot(0, -q, 180), spot(0, q, 0), spot(-W / 2 - 0.13, 0, 90), spot(W / 2 + 0.13, 0, 270)]
        elif kind == "nightstand":
            y = D / 2 - d / 2
            rows = [spot(s * (W / 2 + w / 2 + 0.04), y, 0) for s in (-1, 1)]
        elif kind == "rug":
            rows = [spot(0, {"bed": -D / 2 + 0.15, "single_bed": -D / 2 + 0.1, "sofa": -D / 2 - 0.62}.get(host, 0.0), 0)]
        elif kind == "low_table":
            rows = [spot(0, -D / 2 - 0.8, 0)]
        elif kind == "candles":
            rows = [spot(s * (W / 2 + 0.3), 0.05, 0) for s in (-1, 1)]
            n = 2
        elif host == "altar":
            rows = [spot(x, -D / 2 - 1.3 - 0.85 * j, 180) for j in range(3) for x in (-0.5, 0.5)]
        else:  # cushions round a low table
            rows = [spot(0, -D / 2 - 0.36, 180), spot(0, D / 2 + 0.36, 0), spot(-W / 2 - 0.36, 0, 90), spot(W / 2 + 0.36, 0, 270)]
        own = (t.get("front"), )
        done = 0
        for at, turn, rect in rows:
            if done == n:
                break
            if kind == "rug":
                x0, y0, x1, y1 = self.r.rect
                rect = (max(rect[0], x0 + 0.05), max(rect[1], y0 + 0.05), min(rect[2], x1 - 0.05), min(rect[3], y1 - 0.05))
                a, b = rect[2] - rect[0], rect[3] - rect[1]
                if min(a, b) < 0.8 or any(_over(rect, q) for q in self.clear[:len(self.ports)]) or any(_over(rect, q) for q in self.solid if q != t["rect"]):
                    continue
                self._add(kind, ((rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2), 0.0, rect)["size"] = (round(a, 3), round(b, 3))
                done += 1
                continue
            keep = self.solid
            if kind == "chair":  # it tucks in under its table
                self.solid = [q for q in keep if q != t["rect"]]
            ok = self._free(rect, but=own)
            self.solid = keep
            if ok and self._walks(rect):
                self._add(kind, at, turn, rect)
                done += 1
        return done > 0
