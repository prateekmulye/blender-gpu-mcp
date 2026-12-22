"""The geometry behind the impossible toolset: numpy only, no Blender, so
tests/impossible_math.py can check it with plain Python.

Impossible objects. Unroll an impossible loop (a Penrose triangle, an endless
staircase) and you get an ordinary, infinitely long chain of beams. The loop
looks closed when one turn of the chain moves it along the viewing ray, that
is when turn n+1 is turn n scaled about the eye: x -> E + k (x - E). (For an
orthographic camera it is a shift along the view direction.) Such a map leaves
the image unchanged. So we solve the beam lengths for that condition, keep one
turn, and cut it with a plane through the eye. The cut is then seen exactly
edge on, and the picture does not depend on where the cut is. That last fact
is also the test: `seam` can move, the image cannot.
"""

import math

import numpy as np

AXES = "xyz"


class GeometryError(Exception):
    """The request has no solution. The message says why and what to change."""


def direction(token):
    """'+x' or '-z' to (axis, sign)."""
    if not isinstance(token, str) or len(token) != 2 or token[0] not in "+-" or token[1] not in AXES:
        raise GeometryError("path directions must be +x, -x, +y, -y, +z or -z")
    return AXES.index(token[1]), 1.0 if token[0] == "+" else -1.0


class View:
    """The eye: a point (perspective) or a direction (orthographic)."""

    def __init__(self, eye=None, forward=None):
        self.eye = None if eye is None else np.asarray(eye, float)
        self.forward = None if forward is None else np.asarray(forward, float) / np.linalg.norm(forward)

    def ray(self, p):
        """Unit vector from the eye toward p."""
        if self.eye is None:
            return self.forward
        r = np.asarray(p, float) - self.eye
        n = np.linalg.norm(r)
        if n < 1e-9:
            raise GeometryError("the camera is inside the object")
        return r / n

    def origin(self, p, back=0.0):
        """Where the sight line through p starts."""
        return self.eye if self.eye is not None else np.asarray(p, float) - self.forward * back


class Turn:
    """The map that takes one turn of the chain to the next. Invisible to the eye."""

    def __init__(self, view, start, end):
        self.view = view
        start, end = np.asarray(start, float), np.asarray(end, float)
        if view.eye is None:
            self.k, self.shift = 1.0, end - start
        else:
            r = start - view.eye
            self.k, self.shift = float((end - view.eye) @ r / (r @ r)), None
        self.gap = float(np.linalg.norm(end - start))
        self.miss = float(np.linalg.norm(self(start) - end))  # how far the loop is from closing on screen

    def __call__(self, p, n=1):
        p = np.asarray(p, float)
        if self.view.eye is None:
            return p + self.shift * n
        return self.view.eye + (p - self.view.eye) * self.k ** n


def _axis_lengths(target, signs, want, lo):
    """Lengths closest to `want`, each at least `lo`, with sum(signs * length) = target.
    Returns them and the push that was needed (the multiplier of the constraint)."""
    def total(m):
        return sum(s * max(lo, w + s * m) for s, w in zip(signs, want))

    m = 0.0
    for _ in range(12):  # piecewise linear in m: Newton usually lands in a step or two
        miss = total(m) - target
        if abs(miss) < 1e-14:
            break
        slope = sum(w + s * m > lo for s, w in zip(signs, want))
        if not slope:
            break
        m -= miss / slope
    if abs(total(m) - target) > 1e-12:
        a = b = abs(target) + sum(abs(w) for w in want) + lo * len(want) + 1.0
        a = -a
        for _ in range(100):
            m = (a + b) / 2
            if total(m) < target:
                a = m
            else:
                b = m
    return [max(lo, w + s * m) for s, w in zip(signs, want)], m


def solve_lengths(dirs, want, lo, ray, min_gap):
    """Beam lengths whose sum is a multiple of the sight line. Returns (lengths, multiple)."""
    axes = np.array([a for a, _ in dirs])
    signs = np.array([s for _, s in dirs])
    if len(set(axes)) < 3:
        raise GeometryError("the path must use all three axes")
    low, high = -1e4, 1e4  # allowed multiples of the ray
    for ax in range(3):
        s, r = signs[axes == ax], ray[ax]
        if len(set(s)) == 2:
            continue
        need = float(s[0] * len(s) * lo)  # all one way: at least this far
        if abs(r) < 1e-6:
            raise GeometryError(f"the camera looks square on to the {AXES[ax]} axis; move it off that axis")
        if (need > 0) == (r > 0):
            low = max(low, need / r)
        else:
            high = min(high, need / r)
    if low > high:
        raise GeometryError("this path cannot look closed from this camera: its directions point both along and "
                            "against the view. Flip some signs or move the camera")

    groups = [(np.nonzero(axes == ax)[0], float(ray[ax])) for ax in range(3)]
    groups = [(i, r, [float(x) for x in signs[i]], [float(x) for x in want[i]]) for i, r in groups]

    def solve(t):
        """Lengths for this multiple, their squared distance from `want`, and its slope in t."""
        out, slope = np.empty(len(dirs)), 0.0
        for i, r, s, w in groups:
            out[i], m = _axis_lengths(t * r, s, w, float(lo))
            slope += 2 * m * r
        return out, float(((out - want) ** 2).sum()), slope

    best = None
    for a, b in ((max(low, min_gap), high), (low, min(high, -min_gap))):
        if a > b:
            continue
        if solve(a)[2] >= 0:
            t = a
        elif solve(b)[2] <= 0:
            t = b
        else:
            for _ in range(60):  # the distance is convex in t, so its slope crosses 0 once
                t = (a + b) / 2
                if solve(t)[2] < 0:
                    a = t
                else:
                    b = t
        ln, c, _ = solve(t)
        if best is None or c < best[0]:
            best = (c, ln, t)
    if best is None:
        raise GeometryError("this path cannot look closed from this camera")
    return best[1], best[2]


# -------------------------------------------------------------- beams

SIDES = ((-1, -1), (1, -1), (1, 1), (-1, 1))  # corner order around a beam


class BeamLoop:
    """A closed-looking loop of square beams along the axes.

    Corner i sits where beam i-1 meets beam i. Indexes run over all integers:
    corner i + n is corner i moved by one turn.
    """

    kind = "beams"

    def __init__(self, dirs, size, width, center, view):
        dirs = [direction(d) if isinstance(d, str) else d for d in dirs]
        for (a, _), (b, _) in zip(dirs, dirs[1:] + dirs[:1]):
            if a == b:
                raise GeometryError("neighbouring beams (and the last and first) must turn a corner")
        self.dirs, self.n, self.view = dirs, len(dirs), view
        self.u = np.array([np.eye(3)[a] * s for a, s in dirs])
        center = np.asarray(center, float)
        want = np.full(self.n, float(size))
        c0 = center
        for _ in range(60):
            ray = view.ray(c0)
            ln, _t = solve_lengths(dirs, want, width * 2.2, ray, width * 2.0)
            pts = c0 + np.vstack([np.zeros(3), np.cumsum(self.u * ln[:, None], axis=0)])
            step = center - pts[:-1].mean(axis=0)
            c0 = c0 + step
            if np.linalg.norm(step) < 1e-11 * max(1.0, np.linalg.norm(center)):
                break
        # c0 moved a hair after the last solve: solve once more for it exactly.
        ln, _t = solve_lengths(dirs, want, width * 2.2, view.ray(c0), width * 2.0)
        self.lengths = ln
        pts = c0 + np.vstack([np.zeros(3), np.cumsum(self.u * ln[:, None], axis=0)])
        self.turn = Turn(view, pts[0], pts[-1])
        self.c = pts[:-1]
        grown = np.concatenate([[0.0], np.cumsum(ln)[:-1]]) / ln.sum()
        self.half = 0.5 * width * self.turn.k ** grown
        self.size, self.width = size, width

    def corner(self, i):
        return self.turn(self.c[i % self.n], i // self.n)

    def half_at(self, i):
        return self.half[i % self.n] * self.turn.k ** (i // self.n)

    def _ring(self, i, axis):
        """The four mitred points at corner i, in SIDES order around `axis`."""
        a, b = self.u[(i - 1) % self.n], self.u[i % self.n]
        third = np.abs(np.cross(a, b))
        p, q = [x for x in range(3) if x != axis]
        out = []
        for sp, sq in SIDES:
            for s1 in (1, -1):
                for s2 in (1, -1):
                    o = s1 * (a - b) + s2 * third
                    if round(o[p]) == sp and round(o[q]) == sq:
                        out.append(self.corner(i) + o * self.half_at(i))
        return np.array(out)

    def _edges(self, beam):
        ax = self.dirs[beam % self.n][0]
        return self._ring(beam, ax), self._ring(beam + 1, ax)

    def cut_fractions(self, beam, extra=0.0):
        """Where the plane through the eye crosses the beam's four long edges (0..1)."""
        a, b = self._edges(beam)
        mid = (a.mean(axis=0) + b.mean(axis=0)) / 2
        u, r = self.u[beam % self.n], self.view.ray(mid)
        nrm = u - (u @ r) * r
        if np.linalg.norm(nrm) < 1e-6:
            return np.full(4, np.inf)
        nrm /= np.linalg.norm(nrm)
        return ((mid - a) @ nrm + extra) / ((b - a) @ nrm)

    def seam_margin(self, beam):
        """Above 0 when the cut stays inside the beam."""
        f = self.cut_fractions(beam)
        return float(min(f.min(), 1 - f.max())) if np.all(np.isfinite(f)) else -1.0

    def seams(self):
        """Beams that can hold the cut, best first."""
        good = [(self.seam_margin(i), i) for i in range(self.n)]
        return [i for m, i in sorted(good, reverse=True) if m > 0.02]

    def mesh(self, seam):
        """One turn starting at the cut in beam `seam`: vertices, faces, face axis, and the two cut rings."""
        n = self.n
        a, b = self._edges(seam)
        near_first = self.turn.k > 1 or (self.turn.k == 1 and self.turn.shift @ self.view.ray(self.c[0]) > 0)
        cut = a + (b - a) * self.cut_fractions(seam)[:, None]
        # The far end runs on a little behind the near one, so no background shows through the join.
        tuck = 0.15 * self.width
        first = cut if near_first else a + (b - a) * np.maximum(self.cut_fractions(seam, -tuck), 0.0)[:, None]
        last = a + (b - a) * np.minimum(self.cut_fractions(seam, tuck), 1.0)[:, None] if near_first else cut
        verts, faces, axes = [first], [], []
        count = 4
        prev = [0, 1, 2, 3]
        for i in range(seam + 1, seam + n + 2):
            ax = self.dirs[(i - 1) % n][0]
            if i == seam + n + 1:
                pts = self.turn(last)
            else:
                pts = self._ring(i, ax)
            here = list(range(count, count + 4))
            verts.append(pts)
            count += 4
            p, q = [x for x in range(3) if x != ax]
            for j in range(4):
                m = (j + 1) % 4
                faces.append((prev[j], prev[m], here[m], here[j]))
                axes.append(q if SIDES[j][1] == SIDES[m][1] else p)
            if i <= seam + n:  # renumber the same four points for the next beam
                nxt = self._ring(i, self.dirs[i % n][0])
                prev = [here[int(np.argmin(np.linalg.norm(pts - x, axis=1)))] for x in nxt]
        faces += [(3, 2, 1, 0), tuple(range(count - 4, count))]
        axes += [self.dirs[seam][0]] * 2
        # Corner order runs the other way round for some directions: face everything outward.
        for b in range(n + 1):
            ax, sign = self.dirs[(seam + b) % n]
            if sign * (-1 if ax == 1 else 1) < 0:
                ends = ([4 * n + 4] if b == 0 else []) + ([4 * n + 5] if b == n else [])
                for j in [*range(4 * b, 4 * b + 4), *ends]:
                    faces[j] = faces[j][::-1]
        return np.vstack(verts), faces, axes, (cut, self.turn(cut))

    def path(self, s, seam):
        """The middle of the beams at s turns (0..1) after the cut in beam `seam`, and the local scale."""
        i = seam + 0.5 + (s % 1.0) * self.n
        b, f = int(math.floor(i)), i - math.floor(i)
        return (self.corner(b) * (1 - f) + self.corner(b + 1) * f,
                2 * (self.half_at(b) * (1 - f) + self.half_at(b + 1) * f) / self.width)

    def outline(self):
        return np.vstack([self._edges(i)[0] for i in range(self.n)])


class StairLoop:
    """An endless staircase: every step is up, and the last leads to the first."""

    kind = "stairs"

    def __init__(self, steps, size, width, rise, depth, center, view):
        self.view, self.width, self.rise, self.depth, self.size = view, float(width), float(rise), float(depth), size
        self.count = [int(x) for x in steps]  # treads between corners on each side
        self.n = 4 + sum(self.count)
        self.center = np.asarray(center, float)
        ray = view.ray(self.center)
        if ray[2] > -0.2:
            raise GeometryError("look down on the stairs: raise the camera to at least 12 degrees above them")
        # Unknowns: scale per turn, and how much longer two sides are than their opposites.
        x = np.array([0.0, 0.0, 0.0])
        base = self.center.copy()
        for _ in range(60):
            f0 = self._miss(x, base)
            jac = np.empty((3, 3))
            for j in range(3):
                d = np.zeros(3)
                d[j] = 1e-6
                jac[:, j] = (self._miss(x + d, base) - f0) / 1e-6
            try:
                step = np.linalg.solve(jac, f0)
            except np.linalg.LinAlgError:
                raise GeometryError("the staircase has no solution from this camera") from None
            x = x - step
            tops = self._build(x, base)
            mid = tops[:self.n, :3].mean(axis=0)
            base = base + (self.center - mid)
            if np.abs(step).max() < 1e-12 and np.linalg.norm(self.center - mid) < 1e-11:
                break
        self.cells = self._build(x, base)
        shortest = min(min(c[3], c[4]) for c in self.cells[:self.n])
        if not np.all(np.isfinite(x)) or shortest < 0.15 * self.width:
            raise GeometryError("the staircase would need steps too narrow to build from this camera; "
                                "use a lower rise, a larger size or a higher camera")
        self.turn = Turn(view, self.cells[0, :3], self.cells[self.n, :3])

    def _build(self, x, base):
        """Every step of one turn plus the next: centre of the top, size in x and y, scale."""
        lk, dx, dy = x
        k = math.exp(lk)
        w = self.width
        run = [self.size + dx / 2, self.size + dy / 2, self.size - dx / 2, self.size - dy / 2]
        way = [(1, 0), (0, 1), (-1, 0), (0, -1)]
        out, p, edge = [], np.asarray(base, float), None
        for i in range(self.n + 1):
            s = k ** (i / self.n)
            side, j = self._where(i % self.n)
            corner = j == 0
            along = w if corner else (run[side] - w) / self.count[side]
            d = np.array([*way[side], 0.0])
            sx, sy = (along, w) if way[side][0] else (w, along)
            if i:
                back = np.array([*way[(side - 1) % 4], 0.0]) if corner else d
                p = p + back * (edge + along * s) / 2 + np.array([0, 0, self.rise * s])
            out.append([*p, sx * s, sy * s, s])
            edge = along * s
        return np.array(out)

    def _where(self, i):
        for side in range(4):
            if i <= self.count[side]:
                return side, i
            i -= self.count[side] + 1
        raise AssertionError

    def _miss(self, x, base):
        c = self._build(x, base)
        if self.view.eye is None:
            d = c[self.n, :3] - c[0, :3]
            f = self.view.forward
            side = np.cross(f, [0, 0, 1.0])
            side /= np.linalg.norm(side)
            return np.array([d @ side, d @ np.cross(side, f), x[0]])  # no growth without perspective
        return self.view.eye + (c[0, :3] - self.view.eye) * math.exp(x[0]) - c[self.n, :3]

    def cell(self, i):
        c = self.cells[i % self.n]
        t = i // self.n
        return self.turn(c[:3], t), c[3:5] * self.turn.k ** t, c[5] * self.turn.k ** t

    def _way(self, i):
        """The direction walked to arrive on step i."""
        side, j = self._where(i % self.n)
        side = (side - 1) % 4 if j == 0 else side
        return np.array([(1, 0, 0), (0, 1, 0), (-1, 0, 0), (0, -1, 0)][side], float)

    def seams(self):
        """Steps that may come first. Climbing brings the chain toward the eye, so the
        last step is the near one; it must stand in front of the step that follows it."""
        good = []
        for i in range(self.n):
            r = self.view.ray(self.cell(i)[0])
            good.append((float(self._way(i) @ r), i))
        return [i for m, i in sorted(good, reverse=True) if m > 0.05]

    def mesh(self, seam):
        verts, faces, axes = [], [], []
        for i in range(seam, seam + self.n):
            p, (sx, sy), s = self.cell(i)
            b = len(verts)
            for z in (0.0, -self.depth * s):
                for ax, ay in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                    verts.append(p + np.array([ax * sx / 2, ay * sy / 2, z]))
            faces += [(b, b + 1, b + 2, b + 3), (b + 7, b + 6, b + 5, b + 4), (b + 1, b, b + 4, b + 5),
                      (b + 3, b + 2, b + 6, b + 7), (b + 2, b + 1, b + 5, b + 6), (b, b + 3, b + 7, b + 4)]
            axes += [2, 2, 1, 1, 0, 0]
        first = np.array([self.cell(seam)[0]])
        return np.array(verts), faces, axes, (first, np.array([self.cell(seam + self.n)[0]]))

    def path(self, s, seam):
        """The middle of the tread at s turns (0..1) after step `seam`, with a hop between steps."""
        i = seam + (s % 1.0) * self.n
        b, f = int(math.floor(i)), i - math.floor(i)
        p, _, sp = self.cell(b)
        q, _, sq = self.cell(b + 1)
        return p * (1 - f) + q * f + np.array([0, 0, 1.0]) * 4 * f * (1 - f) * (self.rise + 0.25 * self.width) * sp, \
            sp * (1 - f) + sq * f

    def outline(self):
        v = self.mesh(self.seams()[0])[0]
        return v


# -------------------------------------------------- ambiguous objects

def _shape_poly(name):
    """Corners of a preset shape, counter-clockwise, fitting x in [-1, 1]. y is away from the viewer."""
    t = np.linspace(0, 2 * math.pi, 361)[:-1]
    if name == "circle":
        return np.c_[np.cos(t), np.sin(t)]
    if name == "square":
        return np.array([[-1, -1], [1, -1], [1, 1], [-1, 1]], float)
    if name == "diamond":
        return np.array([[-1, 0], [0, -1], [1, 0], [0, 1]], float)
    if name == "hexagon":
        h = math.sqrt(3) / 2
        return np.array([[-1, 0], [-0.5, -h], [0.5, -h], [1, 0], [0.5, h], [-0.5, h]], float)
    if name == "star":  # four curved points
        return np.c_[np.sign(np.cos(t)) * np.abs(np.cos(t)) ** 3, np.sign(np.sin(t)) * np.abs(np.sin(t)) ** 3]
    if name == "heart":
        x = np.linspace(-1, 1, 201)
        top = 0.35 + 0.65 * np.sqrt(np.maximum(0, 1 - (2 * np.abs(x) - 1) ** 2))
        low = -1.0 + 1.35 * np.abs(x) ** 1.35
        return np.r_[np.c_[x, low], np.c_[x[::-1], top[::-1]]]
    raise GeometryError(f"unknown shape {name}")


SHAPES = ("circle", "square", "diamond", "hexagon", "star", "heart")


def _branches(poly, xs):
    """Lower and upper y of a closed outline at each x. Refuses outlines that fold back."""
    p = np.asarray(poly, float)
    if len(p) < 3:
        raise GeometryError("a shape needs at least 3 points")
    span = p[:, 0].max() - p[:, 0].min()
    if span < 1e-6:
        raise GeometryError("a shape needs some width")
    p = p.copy()
    p[:, 0] = (p[:, 0] - (p[:, 0].max() + p[:, 0].min()) / 2) * 2 / span
    p[:, 1] = p[:, 1] * 2 / span
    q = np.roll(p, -1, axis=0)
    # Going round, x must turn back exactly twice.
    s = np.sign(np.round(q[:, 0] - p[:, 0], 9))
    s = s[s != 0]
    if int((s != np.roll(s, 1)).sum()) != 2:
        raise GeometryError("a shape must cross every left-to-right position exactly twice (no overhangs sideways). "
                            "With a second viewpoint that is not straight across, use convex shapes")
    lo, hi = np.full(len(xs), np.inf), np.full(len(xs), -np.inf)
    for a, b in zip(p, q):
        x0, x1 = min(a[0], b[0]), max(a[0], b[0])
        i = (xs >= x0 - 1e-9) & (xs <= x1 + 1e-9)
        if x1 - x0 < 1e-9:
            ys = np.array([a[1], b[1]])
            lo[i], hi[i] = np.minimum(lo[i], ys.min()), np.maximum(hi[i], ys.max())
        else:
            y = a[1] + (b[1] - a[1]) * np.clip((xs[i] - a[0]) / (b[0] - a[0]), 0, 1)
            lo[i], hi[i] = np.minimum(lo[i], y), np.maximum(hi[i], y)
    return lo, hi


def ambiguous_rim(a, b, radius, eye1, eye2, samples=96, inset=0.0):
    """A closed space curve seen as shape `a` from eye1 and shape `b` from eye2.

    Both shapes are drawn on the plane z = 0. The eyes are at one height, so the
    planes through both eyes cut z = 0 in parallel lines. On each such line we
    take the point of shape a and of shape b: their sight lines lie in one plane,
    and where they cross is the point of the rim. Returns rim, target a, target b.
    """
    eye1, eye2 = np.asarray(eye1, float), np.asarray(eye2, float)
    if abs(eye1[2] - eye2[2]) > 1e-9 or eye1[2] <= 1e-6:
        raise GeometryError("both viewpoints must be at the same height, above the object")
    base = eye2 - eye1
    if np.linalg.norm(base) < 1e-6:
        raise GeometryError("the two viewpoints are the same")
    along = base / np.linalg.norm(base)             # lines of constant position run this way
    across = np.array([along[1], -along[0], 0.0])
    t = -np.cos(np.linspace(0, math.pi, samples))   # denser at the ends, where shapes turn
    alo, ahi = _branches(a, t)
    blo, bhi = _branches(b, t)
    side = 6                                        # points on each closing edge

    def loop(lo, hi):
        w = np.linspace(0, 1, side + 2)[1:-1]
        x = np.r_[t, np.full(side, 1.0), t[::-1], np.full(side, -1.0)]
        y = np.r_[lo, lo[-1] + (hi[-1] - lo[-1]) * w, hi[::-1], hi[0] + (lo[0] - hi[0]) * w]
        return x, y

    r = radius * (1 - inset)
    x, ya = loop(alo, ahi)
    _, yb = loop(blo, bhi)
    pa = across * (x * r)[:, None] + along * (ya * r)[:, None]
    pb = across * (x * r)[:, None] + along * (yb * r)[:, None]
    # Cross the two sight lines inside their common plane: (along, down-slope) coordinates.
    d1, d2 = pa - eye1, pb - eye2
    n = np.cross(d1, d2)
    den = np.einsum("ij,ij->i", n, n)
    if den.min() < 1e-12:
        raise GeometryError("the two viewpoints are too close together for these shapes")
    s = np.einsum("ij,ij->i", np.cross(eye2 - eye1, d2), n) / den
    return eye1 + d1 * s[:, None], pa, pb


def view_error(points, targets, eye):
    """Largest angle between points and their targets, seen from the eye (radians)."""
    a, b = points - eye, targets - eye
    a = a / np.linalg.norm(a, axis=1)[:, None]
    b = b / np.linalg.norm(b, axis=1)[:, None]
    return float(np.linalg.norm(a - b, axis=1).max())


# ------------------------------------------------------ four dimensions

def _perms(v, even_only=False):
    from itertools import permutations
    out = set()
    for p in permutations(range(4)):
        inv = sum(p[i] > p[j] for i in range(4) for j in range(i + 1, 4))
        if even_only and inv % 2:
            continue
        out.add(tuple(v[i] for i in p))
    return out


def _signs(v):
    out = {()}
    for x in v:
        out = {o + (s,) for o in out for s in ((x, -x) if x else (0.0,))}
    return out


def polytope(kind):
    """Vertices (on the unit 3-sphere) and edges of a regular 4D polytope."""
    phi = (1 + math.sqrt(5)) / 2
    pts = set()
    if kind == "5-cell":
        s5 = math.sqrt(5)
        v = [(1, 1, 1, -1 / s5), (1, -1, -1, -1 / s5), (-1, 1, -1, -1 / s5), (-1, -1, 1, -1 / s5), (0, 0, 0, 4 / s5)]
        pts = set(v)
    elif kind == "tesseract":
        pts = _signs((1.0, 1.0, 1.0, 1.0))
    elif kind == "16-cell":
        for p in _perms((1.0, 0.0, 0.0, 0.0)):
            pts |= _signs(p)
    elif kind == "24-cell":
        for p in _perms((1.0, 1.0, 0.0, 0.0)):
            pts |= _signs(p)
    elif kind == "600-cell":
        pts |= _signs((0.5, 0.5, 0.5, 0.5))
        for p in _perms((1.0, 0.0, 0.0, 0.0)):
            pts |= _signs(p)
        for p in _perms((phi / 2, 0.5, 1 / (2 * phi), 0.0), even_only=True):
            pts |= _signs(p)
    elif kind == "120-cell":
        for base, even in (((2, 2, 0, 0), False), ((math.sqrt(5), 1, 1, 1), False), ((phi, phi, phi, phi ** -2), False),
                           ((1 / phi, 1 / phi, 1 / phi, phi ** 2), False), ((phi ** 2, phi ** -2, 1, 0), True),
                           ((math.sqrt(5), 1 / phi, phi, 0), True), ((2, 1, phi, 1 / phi), True)):
            for p in _perms(tuple(float(x) for x in base), even):
                pts |= _signs(p)
    else:
        raise GeometryError(f"unknown 4D shape {kind}")
    v = np.array(sorted({tuple(round(x, 9) + 0.0 for x in p) for p in pts}))
    v /= np.linalg.norm(v, axis=1)[:, None]
    d = np.linalg.norm(v[:, None] - v[None], axis=2)
    near = d[d > 1e-6].min()
    i, j = np.nonzero(np.triu(d < near * 1.0001, 1))
    return v, np.c_[i, j], float(near)


POLYTOPES = ("5-cell", "tesseract", "16-cell", "24-cell", "120-cell", "600-cell")


def hopf_fibers(rings, per_ring, points):
    """Linked circles that fill the 3-sphere: (fiber, point, 4) and the base latitude of each."""
    out, lat = [], []
    t = np.linspace(0, 2 * math.pi, points, endpoint=False)
    for r in range(rings):
        eta = (r + 1) / (rings + 1) * math.pi / 2
        for j in range(per_ring):
            a = 2 * math.pi * (j + 0.5 * (r % 2)) / per_ring
            out.append(np.c_[math.cos(eta) * np.cos(t), math.cos(eta) * np.sin(t),
                             math.sin(eta) * np.cos(t + a), math.sin(eta) * np.sin(t + a)])
            lat.append(r)
    return np.array(out), np.array(lat)


def rotation4(xw, yz):
    """Rotation by xw in the x-w plane and yz in the y-z plane (radians)."""
    m = np.eye(4)
    c, s = math.cos(xw), math.sin(xw)
    m[0, 0], m[0, 3], m[3, 0], m[3, 3] = c, -s, s, c
    c, s = math.cos(yz), math.sin(yz)
    m[1, 1], m[1, 2], m[2, 1], m[2, 2] = c, -s, s, c
    return m


def slice4(v, edges, w):
    """Where our 3D space, sitting at height w in the fourth direction, cuts the edges of a 4D shape: the corners
    of its cross-section, as (n, 3) points."""
    a, b = v[edges[:, 0]], v[edges[:, 1]]
    da, db = a[:, 3] - w, b[:, 3] - w
    cut = da * db < 0
    t = (da[cut] / (da[cut] - db[cut]))[:, None]
    return np.vstack([(a[cut] * (1 - t) + b[cut] * t)[:, :3], v[np.abs(v[:, 3] - w) == 0][:, :3]])


def hypervolume(kind, edge):
    """Textbook 4D content of a regular polytope with this edge length."""
    r5 = math.sqrt(5)
    return edge ** 4 * {"5-cell": r5 / 96, "tesseract": 1.0, "16-cell": 1 / 6, "24-cell": 2.0,
                        "120-cell": 15 / 4 * (105 + 47 * r5), "600-cell": 25 / 4 * (2 + r5)}[kind]


def project4(p, eye_w):
    """Perspective from the 4D eye at (0, 0, 0, eye_w). Returns 3D points and the local scale."""
    s = 1.0 / (eye_w - p[..., 3])
    s = s * math.sqrt(eye_w * eye_w - 1)  # the unit 3-sphere lands on a ball of radius 1
    return p[..., :3] * s[..., None], s


def loop_error(points, turned):
    """How far the turned figure is from the original, as sets of points."""
    worst = 0.0
    for chunk in np.array_split(turned, max(1, len(turned) // 256)):
        worst = max(worst, float(np.linalg.norm(chunk[:, None] - points[None], axis=2).min(axis=1).max()))
    return worst


def tubes(lines, radii, sides, closed, last=None):
    """Tubes round polylines. lines: (m, k, 3), radii: (m, k). `last` is the previous
    frame's normals, carried over so the tube does not twist between frames."""
    m, k, _ = lines.shape
    if closed:
        tan = np.roll(lines, -1, axis=1) - np.roll(lines, 1, axis=1)
    else:
        tan = np.gradient(lines, axis=1) if k > 2 else np.repeat(lines[:, 1:] - lines[:, :1], 2, axis=1)
    tan /= np.maximum(np.linalg.norm(tan, axis=2), 1e-12)[..., None]
    if last is None:
        # Start from the axis least along the line, then carry it along the tube.
        nor = np.empty_like(lines)
        ref = np.eye(3)[np.argmin(np.abs(tan[:, 0]), axis=1)]
        for i in range(k):
            ref = ref - np.einsum("ij,ij->i", ref, tan[:, i])[:, None] * tan[:, i]
            ref /= np.maximum(np.linalg.norm(ref, axis=1), 1e-12)[:, None]
            nor[:, i] = ref
    else:
        nor = last - np.einsum("ijk,ijk->ij", last, tan)[..., None] * tan
        nor /= np.maximum(np.linalg.norm(nor, axis=2), 1e-12)[..., None]
    bi = np.cross(tan, nor)
    a = np.linspace(0, 2 * math.pi, sides, endpoint=False)
    ring = nor[:, :, None] * np.cos(a)[None, None, :, None] + bi[:, :, None] * np.sin(a)[None, None, :, None]
    return (lines[:, :, None] + ring * radii[:, :, None, None]).reshape(-1, 3), nor


def tube_faces(m, k, sides, closed):
    faces = []
    for i in range(m):
        for j in range(k if closed else k - 1):
            a, b = (i * k + j) * sides, (i * k + (j + 1) % k) * sides
            faces += [(a + s, a + (s + 1) % sides, b + (s + 1) % sides, b + s) for s in range(sides)]
        if not closed:
            a = i * k * sides
            faces.append(tuple(a + s for s in reversed(range(sides))))
            a = (i * k + k - 1) * sides
            faces.append(tuple(a + s for s in range(sides)))
    return faces


# ------------------------------------------------------ sphere eversion

def eversion_point(theta, phi, t, q, xi, alpha, lam, n=2, eta=1.0, beta=1.0, omega=2.0):
    """A. Bednorz and W. Bednorz, "Analytic sphere eversion using ruled surfaces"
    (arXiv:1711.10466): the ruled wormhole, closed to a sphere by an inversion."""
    c, s = np.cos(theta), np.sin(theta)
    cn = c ** n
    p = 1 - abs(q * t)
    h = omega * s / cn
    kap = (n - 1) / (2 * n)
    # lam runs from the round sphere (0) to the ruled surface (1). Equations 12 and 15.
    stretch = (1 - lam) / cn + lam
    x = t * stretch * np.cos(phi) + lam * (p * np.sin((n - 1) * phi) - h * np.sin(phi))
    y = t * stretch * np.sin(phi) + lam * (p * np.cos((n - 1) * phi) + h * np.cos(phi))
    z = lam * (h * (np.sin(n * phi) - q * t) - t / n * np.cos(n * phi)) \
        - (1 - lam) * eta ** (1 + kap) * t * abs(t) ** (2 * kap) * s / cn ** 2
    r2 = x * x + y * y
    d = xi + eta * r2
    x1, y1, z1 = x * d ** -kap, y * d ** -kap, z / d
    r2 = x1 * x1 + y1 * y1
    g = 2 * math.sqrt(alpha * beta)
    den = alpha + beta * r2
    if g < 1e-7:
        # The limit of the last inversion as alpha goes to 0.
        return np.stack([x1 / den, y1 / den, -z1], axis=-1)
    e = np.exp(g * z1)
    return np.stack([x1 * e / den, y1 * e / den,
                     ((alpha - beta * r2) / den * e - (alpha - beta) / (alpha + beta)) / g], axis=-1)


def _ease(x):
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


Q = 2.0 / 3.0


def eversion_state(u):
    """Where the eversion is at u in 0..1: sphere, opened, unrolled, turned through itself, and back."""
    v = min(u, 1 - u) * 2          # mirrored in time
    sign = -1.0 if u < 0.5 else 1.0
    a, b, c = 0.22, 0.42, 0.62
    lam = _ease(v / a)
    xi = _ease((v - a) / (b - a))
    q = Q * (1 - _ease((v - b) / (c - b)))
    t = sign / Q * (1.0 if v <= c else 1 - (v - c) / (1 - c))
    return {"t": t, "q": q, "xi": xi, "alpha": xi, "lam": lam}


def eversion_grid(rows, cols):
    """Latitudes (without the poles) and longitudes."""
    th = np.linspace(-math.pi / 2, math.pi / 2, rows + 2)[1:-1]
    ph = np.linspace(0, 2 * math.pi, cols, endpoint=False)
    return np.meshgrid(th, ph, indexing="ij")


def eversion_frame(u, rows, cols):
    """Vertices: a pole, rows x cols, the other pole. Also the smallest stretch (0 would be a crease)."""
    st = eversion_state(u)
    th, ph = eversion_grid(rows, cols)
    body = eversion_point(th, ph, **st)
    e = 1e-3
    tip = [eversion_point(np.full(cols, a), ph[0], **st).mean(axis=0) for a in (-math.pi / 2 + e, math.pi / 2 - e)]
    d = 1e-5
    a = (eversion_point(th + d, ph, **st) - eversion_point(th - d, ph, **st)) / (2 * d)
    b = (eversion_point(th, ph + d, **st) - eversion_point(th, ph - d, **st)) / (2 * d) / np.cos(th)[..., None]
    area = np.linalg.norm(np.cross(a, b), axis=2)
    v = np.vstack([tip[0], body.reshape(-1, 3), tip[1]])
    return v, area


def sphere_faces(rows, cols):
    faces = [(0, 1 + (j + 1) % cols, 1 + j) for j in range(cols)]
    for i in range(rows - 1):
        a, b = 1 + i * cols, 1 + (i + 1) * cols
        faces += [(a + j, a + (j + 1) % cols, b + (j + 1) % cols, b + j) for j in range(cols)]
    a, end = 1 + (rows - 1) * cols, 1 + rows * cols
    faces += [(a + j, a + (j + 1) % cols, end) for j in range(cols)]
    return faces


def signed_volume(v, faces):
    tri = np.array([(f[0], f[i], f[i + 1]) for f in faces for i in range(1, len(f) - 1)])
    return float(np.einsum("ij,ij->i", v[tri[:, 0]], np.cross(v[tri[:, 1]], v[tri[:, 2]])).sum() / 6)


# --------------------------------------------- bending minimal surfaces

def helicatenoid(u, v, a):
    """Catenoid (a = 0) to helicoid (a = pi/2). Every step keeps all lengths on the surface."""
    return np.stack([math.cos(a) * np.cosh(v) * np.cos(u) + math.sin(a) * np.sinh(v) * np.sin(u),
                     math.cos(a) * np.cosh(v) * np.sin(u) - math.sin(a) * np.sinh(v) * np.cos(u),
                     math.cos(a) * v + math.sin(a) * u], axis=-1)
