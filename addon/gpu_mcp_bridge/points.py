"""Which point is this, now that somebody has edited the shape?

Blender gives the points of a curve, a mesh or a lattice numbers, not names. Reversing a curve, deleting a point or
sorting a mesh hands the numbers out again, so a number read a minute ago can mean another point. A point is remembered
here by where it is and which points are next to it, and looked for again by both. When that does not settle it, the
answer is a list of candidates and never a guess.
"""

import re

import bpy
import numpy as np

STEPS = (-2, -1, 1, 2)
MOST_RING = 64  # neighbours of one mesh point that are remembered
MOST_TRIED = 2000
MOST_POINTS = 5_000_000
AUTOMATIC = {"AUTO", "AUTO_CLAMPED", "VECTOR"}  # handles Blender places itself


def tail(address):
    """The last part of an address, the one that names a point."""
    return re.search(r"(?:splines/(\d+)/(?:bezier_points|points)|vertices|points)/(\d+)(?:/(handle_left|handle_right))?$", address)


def supported(data):
    return isinstance(data, (bpy.types.Curve, bpy.types.Mesh, bpy.types.Lattice, bpy.types.Curves)) and not isinstance(data, bpy.types.TextCurve)


def _get(items, prop, width):
    a = np.empty((len(items), width), np.float32)
    if len(items):
        items.foreach_get(prop, a.ravel())
    return a


class Points:
    """The points of one shape as it is stored, before any modifier."""

    def __init__(self, data):
        self.data = data
        self.lines = None  # (first, count, cyclic) of each spline, or None where points have no order
        if isinstance(data, bpy.types.Curve):
            self.kind, rows, parts, at = "curve", [], [], 0
            for s in data.splines:
                pts = s.bezier_points if s.type == "BEZIER" else s.points
                rows.append((at, len(pts), s.use_cyclic_u))
                parts.append(_get(pts, "co", 3 if s.type == "BEZIER" else 4)[:, :3])
                at += len(pts)
            self.lines, self.co = rows, np.concatenate(parts) if parts else np.empty((0, 3), np.float32)
        elif isinstance(data, bpy.types.Curves):
            self.kind, self.co = "hair", _get(data.points, "position", 3)
            self.lines = [(c.first_point_index, c.points_length, False) for c in data.curves]
        elif isinstance(data, bpy.types.Lattice):
            self.kind, self.co = "lattice", _get(data.points, "co_deform", 3)
        else:
            self.kind, self.co = "mesh", _get(data.vertices, "co", 3)
        self._firsts = np.array([r[0] for r in self.lines]) if self.lines else None
        self._edges = None

    def __len__(self):
        return len(self.co)

    # ---- addresses

    def line_of(self, i):
        return int(np.searchsorted(self._firsts, i, "right")) - 1

    def address(self, i):
        """The end of an address: splines/0/bezier_points/2, vertices/7 or points/7."""
        if self.kind == "curve":
            s = self.line_of(i)
            return f"splines/{s}/{'bezier_points' if self.data.splines[s].type == 'BEZIER' else 'points'}/{i - self.lines[s][0]}"
        return f"{'vertices' if self.kind == 'mesh' else 'points'}/{i}"

    def index(self, line, i):
        return i if line is None else self.lines[line][0] + i

    def item(self, i):
        if self.kind == "curve":
            s = self.line_of(i)
            spline = self.data.splines[s]
            return (spline.bezier_points if spline.type == "BEZIER" else spline.points)[i - self.lines[s][0]]
        return (self.data.vertices if self.kind == "mesh" else self.data.points)[i]

    # ---- neighbours

    def step(self, i, k):
        """The point k places further along the same spline, or None past its end."""
        first, n, cyclic = self.lines[self.line_of(i)]
        j = i - first + k
        if cyclic and n > 1:
            j %= n
        return first + j if 0 <= j < n else None

    def edges(self):
        if self._edges is None:
            if self.kind == "mesh":
                e = np.empty((len(self.data.edges), 2), np.int32)
                self.data.edges.foreach_get("vertices", e.ravel())
            else:
                g = np.arange(len(self.co)).reshape(self.data.points_w, self.data.points_v, self.data.points_u)
                e = np.concatenate([np.stack([g.take(range(g.shape[a] - 1), a).ravel(), g.take(range(1, g.shape[a]), a).ravel()], 1) for a in range(3)])
            self._edges = e
        return self._edges

    def ring(self, i):
        e = self.edges()
        rows = e[(e == i).any(axis=1)]
        return np.unique(rows[rows != i])

    # ---- remembering and finding

    def sign(self, i):
        """What to remember about a point. Plain JSON."""
        out = {"kind": self.kind, "n": len(self), "at": self.address(i), "i": int(i), "co": self.co[i].tolist()}
        if self.lines is None:
            out["ring"] = self.co[self.ring(i)[:MOST_RING]].tolist()
            return out
        out["near"] = [None if j is None else self.co[j].tolist() for j in (self.step(i, k) for k in STEPS)]
        item = self.item(i)
        if hasattr(item, "handle_left"):
            out["hands"] = [list(item.handle_left), list(item.handle_right)]
        return out

    def _is(self, co):
        return (self.co == np.array(co, np.float32)).all(axis=1)

    def find(self, sig):
        """(index or None, direction, candidates). Direction is -1 when the spline now runs the other way. With no index,
        candidates holds the points that could be meant, and is empty when none could."""
        if sig["kind"] != self.kind or not len(self):
            return None, 1, []
        return self._find_line(sig) if self.lines is not None else self._find_ring(sig)

    def _find_line(self, sig):
        here = self._is(sig["co"])
        near = [None if c is None else self._is(c) for c in sig["near"]]
        tries = set(np.nonzero(here)[0].tolist())
        for q in near:
            if q is not None:
                for j in np.nonzero(q)[0][:MOST_TRIED].tolist():
                    tries |= {s for s in (self.step(j, k) for k in STEPS) if s is not None}
        if len(tries) > MOST_TRIED:
            return None, 1, sorted(np.nonzero(here)[0].tolist())[:8]
        rows, lonely = [], []
        for i in tries:
            best = None
            for way in (1, -1):
                score, same, wrong = 3.0 * here[i], 0, 0
                for k, q in zip(STEPS, near):
                    j, close = self.step(i, way * k), abs(k) == 1
                    fits = j is None if q is None else j is not None and bool(q[j])
                    score += (2 if close else 1) * (0.5 if q is None else 1) * fits
                    same += fits and q is not None
                    wrong += close and not fits
                if here[i] and "hands" in sig:
                    item = self.item(i)
                    score += 0.5 * ([list(item.handle_left), list(item.handle_right)][::way] == sig["hands"])
                if best is None or score > best[0]:
                    best = (score, way, same, wrong)
            score, way, same, wrong = best
            if here[i]:
                # A point in the same place with nothing else in common may be another cable's end at the same plug.
                known = same or sum(c is not None for c in sig["near"]) == 0 or (i == sig["i"] and len(self) == sig["n"]) or self._beside(i, near)
                (rows if known else lonely).append((score, i, way))
            elif same and not wrong:  # it was moved, and stands between the same neighbours
                rows.append((score, i, way))
        return self._pick(rows, lonely, sig)

    def _beside(self, i, near):
        """True when an old neighbour is still close by, as after somebody added points in between."""
        return any(q is not None and j is not None and q[j] for q in near for j in (self.step(i, k) for k in range(-4, 5) if k))

    def _find_ring(self, sig):
        rows, lonely, old = [], [], {tuple(np.array(c, np.float32).tolist()) for c in sig["ring"]}
        for i in np.nonzero(self._is(sig["co"]))[0][:MOST_TRIED].tolist():
            same = len(old & {tuple(c) for c in self.co[self.ring(i)].tolist()})
            known = same or not old or (i == sig["i"] and len(self) == sig["n"])
            (rows if known else lonely).append((3.0 + same, i, 1))
        if not rows and not lonely and old:
            spots = [np.nonzero(self._is(c))[0] for c in old]
            if all(len(s) for s in spots):  # it was moved: whoever is joined to every one of the same neighbours
                left = None
                for s in spots:
                    e = self.edges()
                    e = e[np.isin(e, s).any(axis=1)]
                    joined = set(e.ravel().tolist())
                    left = joined if left is None else left & joined
                ring = set(np.concatenate(spots).tolist())
                rows = [(1.0, i, 1) for i in left - ring if len(self.ring(i)) == len(old)]
        return self._pick(rows, lonely, sig)

    def _pick(self, rows, lonely, sig):
        rows.sort(key=lambda r: (-r[0], r[1]))
        if rows and (len(rows) == 1 or rows[0][0] - rows[1][0] > 0.4):
            return rows[0][1], rows[0][2], []
        if rows:
            same = [r for r in rows if rows[0][0] - r[0] <= 0.4]
            if len(self) == sig["n"] and self.sign(sig["i"]) == sig:  # nothing at all happened around it
                return sig["i"], 1, []
            return None, 1, [r[1] for r in same[:8]]
        if lonely:
            return None, 1, [r[1] for r in lonely[:8]]
        # Every point moved. The number is the only thing left, and a number is not enough.
        return None, 1, [sig["i"]] if len(self) == sig["n"] else []


def read(address, data):
    """(line, index in it, handle or None) from the end of an address, or None when it does not name a point."""
    m = tail(address)
    if not m or not supported(data) or (m[1] is None) == isinstance(data, bpy.types.Curve):
        return None
    return (None if m[1] is None else int(m[1])), int(m[2]), m[3]


def exact(x):
    """The shortest number that is stored as exactly this one. Blender keeps 32 bits, Python shows 64."""
    x = float(x)
    if not np.isfinite(x) or float(np.float32(x)) != x:
        return x if np.isfinite(x) else None
    for digits in range(1, 9):
        s = float(f"{x:.{digits}g}")
        if np.float32(s) == np.float32(x):
            return s
    return float(f"{x:.9g}")


def recalculated(before, after):
    """Which points had their automatic handles placed again, from two copies of the handles."""
    return [i for i in np.nonzero((before != after).any(axis=1))[0].tolist()]


def handles(data):
    """Both handles of every point of a curve in one array, zeros where a spline has none."""
    parts = []
    for s in data.splines:
        if s.type == "BEZIER":
            parts.append(np.concatenate([_get(s.bezier_points, "handle_left", 3), _get(s.bezier_points, "handle_right", 3)], 1))
        else:
            parts.append(np.zeros((len(s.points), 6), np.float32))
    return np.concatenate(parts) if parts else np.zeros((0, 6), np.float32)
