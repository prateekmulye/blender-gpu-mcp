"""How alike two pictures look, whatever they show, and the search that moves
recipe settings toward a reference. Plain numpy, no Blender.

A picture becomes a fingerprint: numbers for eight parts of its look. Two
fingerprints are compared part by part. A gap of 1 is the typical gap between two
unrelated looks (measured, see SCALE), and closeness = 0.5 ** gap: 100% is the
same, 50% is as far apart as two different looks usually are.

What it does not see: what is in the picture, whether shapes are drawn well, or
whether the picture is good. It is a ruler for the look, not a judge of taste.
"""

import numpy as np

SIDE = 224   # every picture is measured at SIDE*SIDE pixels, whatever its shape
PARTS = ("tone", "color", "line", "detail", "shading", "stroke", "balance", "backdrop")
MEANS = {
    "tone": "how dark and light are spread", "color": "hues, saturation, and the tint of shadows and highlights",
    "line": "thin dark or light lines", "detail": "how much fine, medium and coarse detail",
    "shading": "soft gradients against flat areas with hard steps", "stroke": "directional marks and grain",
    "balance": "where the light falls: left, right, top, bottom, corners",
    "backdrop": "colour behind everything, from the top edge down to where it ends",
}
# Median distance between two different looks of the same scene, measured by
# tests/style_calibrate.py over nine looks and three scenes. Dividing by it makes a gap of 1
# mean the same thing for every part.
SCALE = {"tone": 0.529, "color": 0.639, "line": 0.883, "detail": 1.836, "shading": 2.201, "stroke": 0.938, "balance": 0.191, "backdrop": 0.462}
WEIGHT = {"tone": 1.0, "color": 1.0, "line": 0.8, "detail": 0.8, "shading": 0.8, "stroke": 0.6, "balance": 0.4, "backdrop": 0.6}


# ---------------------------------------------------------------- pictures

def shrink(img, side=SIDE):
    """Area-average to about side*side pixels, keeping the shape. Never enlarges past the source."""
    h, w = img.shape[:2]
    k = side / np.sqrt(h * w)
    nh, nw = max(8, int(round(h * k))), max(8, int(round(w * k)))
    return _axis(_axis(img.astype(np.float64), nh, 0), nw, 1)


def _axis(a, n, axis):
    a = np.moveaxis(a, axis, 0)
    m = a.shape[0]
    if m == n:
        return np.moveaxis(a, 0, axis)
    if n > m:   # enlarge: straight lines between pixel centres
        at = np.clip((np.arange(n) + 0.5) * m / n - 0.5, 0, m - 1)
        lo = np.floor(at).astype(int)
        hi = np.minimum(lo + 1, m - 1)
        f = (at - lo).reshape(-1, *([1] * (a.ndim - 1)))
        return np.moveaxis(a[lo] * (1 - f) + a[hi] * f, 0, axis)
    total = np.concatenate([np.zeros((1, *a.shape[1:])), np.cumsum(a, axis=0)])
    edge = np.linspace(0, m, n + 1)
    lo = np.minimum(np.floor(edge).astype(int), m - 1)
    f = (edge - lo).reshape(-1, *([1] * (a.ndim - 1)))
    at = total[lo] * (1 - f) + total[lo + 1] * f
    return np.moveaxis(np.diff(at, axis=0) * n / m, 0, axis)


def lab(rgb):
    """sRGB 0-1 to CIE Lab (D65)."""
    c = np.clip(np.asarray(rgb, dtype=np.float64), 0, 1)
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    xyz = c @ np.array([[0.4124564, 0.2126729, 0.0193339], [0.3575761, 0.7151522, 0.1191920], [0.1804375, 0.0721750, 0.9503041]])
    t = xyz / np.array([0.95047, 1.0, 1.08883])
    f = np.where(t > 0.008856, np.cbrt(t), 7.787 * t + 16 / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1)


def _soft(a, r):
    """Blur by three box passes: close to a Gaussian of sigma r."""
    n = max(1, int(round(r)))
    for axis in (0, 1):
        for _ in range(3):
            p = np.pad(a, [(n, n) if i == axis else (0, 0) for i in range(a.ndim)], mode="edge")
            s = np.cumsum(p, axis=axis)
            s = np.concatenate([np.zeros_like(np.take(s, [0], axis)), s], axis)
            k = 2 * n + 1
            a = (np.take(s, range(k, s.shape[axis]), axis) - np.take(s, range(0, s.shape[axis] - k), axis)) / k
    return a


def _rank(a, r, op):
    """Largest or smallest value within r pixels, square window."""
    for axis in (0, 1):
        p = np.pad(a, [(r, r) if i == axis else (0, 0) for i in range(2)], mode="edge")
        a = op.reduce([np.take(p, range(i, i + a.shape[axis]), axis) for i in range(2 * r + 1)])
    return a


# ---------------------------------------------------------------- fingerprint

def fingerprint(img):
    """Part name -> vector. The distance between two vectors is how different that part looks."""
    small = shrink(img)
    c = lab(small)
    L, a, b = c[..., 0], c[..., 1], c[..., 2]
    q = np.linspace(0.02, 0.98, 17)
    tone = np.quantile(L, q) / 100

    # Colour: the shape of the cloud of hues, seen from eight sides, then the tint of the
    # darkest, middle and lightest third of the picture.
    angle = np.arange(8) * np.pi / 8
    cloud = [np.quantile(a * np.cos(t) + b * np.sin(t), np.linspace(0.05, 0.95, 9)) / 100 for t in angle]
    order = np.argsort(L, axis=None, kind="stable")
    tints = [[a.ravel()[part].mean() / 100, b.ravel()[part].mean() / 100] for part in np.array_split(order, 3)]
    color = np.concatenate([np.ravel(cloud) / np.sqrt(8), np.ravel(tints) * 1.2])

    # Lines: what closes up when the picture is thickened and thinned again (dark lines), and
    # the opposite for light lines, at two widths.
    line = []
    for r in (1, 3):
        dark = _rank(_rank(L, r, np.maximum), r, np.minimum) - L
        light = L - _rank(_rank(L, r, np.minimum), r, np.maximum)
        for x in (dark, light):
            line += [x.mean() / 6, np.quantile(x, 0.9) / 25, np.quantile(x, 0.98) / 50]

    # Detail: strength of each size of detail, on a log scale like the eye.
    detail, last = [], L
    for r in (1, 2, 4, 8, 16):
        s = _soft(L, r)
        detail.append(np.log2(np.abs(last - s).mean() + 0.15))
        last = s

    gy, gx = np.gradient(L)
    slope = np.hypot(gx, gy)
    ql = np.quantile(slope, [0.1, 0.25, 0.4, 0.55, 0.7, 0.85, 0.95, 0.99])
    shading = np.concatenate([np.log2(ql + 0.12) / 2, [(slope < 0.35).mean() * 2]])

    # Strokes: do neighbouring slopes agree on a direction, and what is left in flat areas.
    jxx, jyy, jxy = _soft(gx * gx, 3), _soft(gy * gy, 3), _soft(gx * gy, 3)
    power = jxx + jyy
    agree = np.sqrt((jxx - jyy) ** 2 + 4 * jxy ** 2) / (power + 0.3)
    fine = np.abs(L - _soft(L, 1))
    calm = slope <= np.quantile(slope, 0.5)
    stroke = np.concatenate([np.quantile(agree, [0.2, 0.4, 0.6, 0.8]), [np.log2(fine[calm].mean() + 0.05) / 2]])

    h, w = L.shape
    m = L.mean()
    y, x = np.mgrid[0:h, 0:w]
    corner = np.hypot((x + 0.5) / w - 0.5, (y + 0.5) / h - 0.5)
    balance = np.array([L[:, : w // 2].mean() - L[:, w - w // 2:].mean(), L[: h // 2].mean() - L[h - h // 2:].mean(),
                        L[corner > 0.5].mean() - m, L[corner < 0.25].mean() - m]) / 50
    behind = backdrop(img)
    back = lab(np.array([behind["top"], behind["bottom"]])).ravel() / 100
    parts = dict(zip(PARTS, (tone, color, np.array(line), np.array(detail), shading, stroke, balance, back)))
    return {k: np.asarray(v, dtype=np.float64) for k, v in parts.items()}


def average(prints):
    return {k: np.mean([p[k] for p in prints], axis=0) for k in PARTS}


def gaps(a, b):
    return {k: float(np.linalg.norm(a[k] - b[k]) / SCALE[k]) for k in PARTS}


def total(gap, weight=None):
    w = weight or WEIGHT
    return float(np.sqrt(sum(w[k] * gap[k] ** 2 for k in PARTS) / sum(w[k] for k in PARTS)))


def closeness(gap):
    return 0.5 ** gap


def residual(a, b, weight=None):
    """One vector whose length is total(gaps(a, b))."""
    w = weight or WEIGHT
    s = sum(w[k] for k in PARTS)
    return np.concatenate([(a[k] - b[k]) / SCALE[k] * np.sqrt(w[k] / s) for k in PARTS])


def report(a, b, weight=None):
    """a compared with the reference b, in numbers and in words a model without eyes can use."""
    g = gaps(a, b)
    t = total(g, weight)
    return {"closeness": round(100 * closeness(t), 1),
            "parts": {k: round(100 * closeness(g[k]), 1) for k in PARTS}, "differences": explain(a, b, g)}


def explain(a, b, g):
    """The largest gaps first, each as a plain sentence with the settings that move it."""
    out = []
    t = a["tone"] - b["tone"]
    spread = lambda p: p["tone"][-2] - p["tone"][1]  # noqa: E731
    if abs(t.mean()) > 0.03:
        out.append((abs(t.mean()) * 10, f"{'Too bright' if t.mean() > 0 else 'Too dark'} by {abs(t.mean()) * 100:.0f} of 100 lightness steps: "
                    f"{'lower' if t.mean() > 0 else 'raise'} grade.exposure or light.key."))
    c = spread(a) - spread(b)
    if abs(c) > 0.05:
        out.append((abs(c) * 6, f"{'Too much' if c > 0 else 'Too little'} contrast: {'lower' if c > 0 else 'raise'} grade.contrast"
                    f"{', or raise light.fill' if c > 0 else ', or lower light.fill'}."))
    ta, tb = a["color"][-6:].reshape(3, 2) / 0.012, b["color"][-6:].reshape(3, 2) / 0.012
    for i, zone in ((0, "Shadows"), (2, "Highlights")):
        d = ta[i] - tb[i]
        key = "grade.shadow_" if i == 0 else "grade."
        if abs(d[1]) > 4:
            out.append((abs(d[1]) / 12, f"{zone} too {'yellow' if d[1] > 0 else 'blue'}: {'lower' if d[1] > 0 else 'raise'} {key}warmth."))
        if abs(d[0]) > 4:
            out.append((abs(d[0]) / 14, f"{zone} too {'pink' if d[0] > 0 else 'green'}: {'lower' if d[0] > 0 else 'raise'} {key}tint."))
    wide = lambda p: np.mean([r[-1] - r[0] for r in p["color"][:-6].reshape(8, 9)]) * np.sqrt(8) * 100  # noqa: E731
    d = wide(a) - wide(b)
    if abs(d) > 4:
        out.append((abs(d) / 15, f"{'Too many strong' if d > 0 else 'Too few'} different colours: {'lower' if d > 0 else 'raise'} material.saturation, or use material.palette."))
    ln = a["line"] - b["line"]
    for i, kind in ((0, "dark"), (3, "light")):
        d = ln[i:i + 3].mean() + ln[i + 6:i + 9].mean()
        if abs(d) > 0.12:
            out.append((abs(d) * 3, f"{'Too many' if d > 0 else 'Too few'} thin {kind} lines: {'lower' if d > 0 else 'raise'} line.amount or line.width."))
    dt = a["detail"] - b["detail"]
    for i, what, key in ((slice(0, 2), "fine", "lens.grain, texture.amount, or lower lens.soften"), (slice(2, 5), "broad", "paint.size, material.bump or light.softness")):
        d = dt[i].mean()
        if abs(d) > 0.35:
            out.append((abs(d), f"{'Too much' if d > 0 else 'Too little'} {what} detail ({2 ** abs(d):.1f} times): change {key}."))
    d = a["shading"][-1] / 2 - b["shading"][-1] / 2
    if abs(d) > 0.08:
        out.append((abs(d) * 4, f"{'Too flat' if d > 0 else 'Not flat enough'}: {abs(d) * 100:.0f}% {'more' if d > 0 else 'less'} of the picture is one even tone. Change cel.steps, cel.softness or texture.amount."))
    bal = (a["balance"] - b["balance"]) * 50
    if abs(bal[0]) > 5:
        out.append((abs(bal[0]) / 12, f"The {'left' if bal[0] > 0 else 'right'} side is too bright: turn light.azimuth."))
    if abs(bal[2]) > 5:
        out.append((abs(bal[2]) / 12, f"Corners too {'bright: raise' if bal[2] > 0 else 'dark: lower'} lens.vignette."))
    d = (a["backdrop"] - b["backdrop"]).reshape(2, 3) * 100
    for i, key in ((0, "top"), (1, "bottom")):
        far = float(np.linalg.norm(d[i]))
        if far > 10:
            words = [w for x, w in ((d[i][0], "bright" if d[i][0] > 0 else "dark"), (d[i][1], "pink" if d[i][1] > 0 else "green"), (d[i][2], "yellow" if d[i][2] > 0 else "blue")) if abs(x) > 0.5 * far]
            out.append((far / 20, f"Backdrop {key} is too {' and too '.join(words) or 'different'}: change background.{key}."))
    return [s for _, s in sorted(out, key=lambda x: -x[0])[:6]]


# ---------------------------------------------------------------- reading a reference

def tones(img):
    """Mean colour of the darkest, middle and lightest part, for tones.dark/mid/light."""
    s = shrink(img, 128).reshape(-1, 3)
    order = np.argsort(lab(s)[:, 0], kind="stable")
    n = len(order)
    pick = lambda lo, hi: [round(float(x), 4) for x in np.clip(s[order[int(lo * n):max(int(hi * n), int(lo * n) + 1)]].mean(0), 0, 1)]  # noqa: E731
    return {"dark": pick(0.0, 0.12), "mid": pick(0.4, 0.6), "light": pick(0.88, 1.0)}


def backdrop(img):
    """Colour of what is behind everything, at the top edge and where it ends (rows run bottom up).

    Things in the picture can touch the top edge, so the backdrop is the largest group of
    like colours along that edge, followed down each column until the colour breaks."""
    s = np.clip(_soft(shrink(img, 96), 1), 0, 1)[::-1]
    c = lab(s)
    n = max(2, len(s) // 16)
    row = c[:n].mean(0)
    alike = np.sqrt(((row[:, None] - row[None]) ** 2).sum(-1)) < 9
    mine = alike[int(np.argmax(alike.sum(1)))]
    step, ends = 4, []
    for x in np.flatnonzero(mine):
        jump = np.sqrt(((c[step:, x] - c[:-step, x]) ** 2).sum(-1)) > 11
        end = int(np.argmax(jump)) + 1 if jump.any() else len(s)
        ends.append(s[max(0, end - 3):end, x].mean(0))
    say = lambda a: [round(float(v), 4) for v in a]  # noqa: E731
    return {"top": say(np.median(s[:n, mine].reshape(-1, 3), axis=0)), "bottom": say(np.median(ends, axis=0))}


def palette(img, k=6):
    """k colours that stand for the picture, largest area first. Same picture, same colours."""
    s = np.clip(shrink(img, 96).reshape(-1, 3), 0, 1)
    c = lab(s)
    centers = [c[np.argmin(((c - np.median(c, axis=0)) ** 2).sum(1))]]
    for _ in range(k - 1):   # each next centre is the pixel farthest from the ones so far
        d = np.min([((c - m) ** 2).sum(1) for m in centers], axis=0)
        centers.append(c[int(np.argmax(d))])
    centers = np.array(centers)
    for _ in range(25):
        who = np.argmin(((c[:, None] - centers[None]) ** 2).sum(-1), axis=1)
        new = np.array([c[who == i].mean(0) if (who == i).any() else centers[i] for i in range(k)])
        if np.allclose(new, centers, atol=1e-6):
            break
        centers = new
    size = np.bincount(who, minlength=k)
    order = sorted(range(k), key=lambda i: (-size[i], i))
    return [{"color": [round(float(x), 4) for x in s[who == i].mean(0)], "share": round(float(size[i] / len(c)), 3)} for i in order if size[i]]


# ---------------------------------------------------------------- motion

def held_frames(frames, limit=0.4):
    """How long each pose is held in a clip: the most common run of (nearly) identical frames.

    frames: small HxWx3 pictures in order. Returns (hold, share of frames that repeat)."""
    # The pixels that change most decide, so something small moving in a still picture counts.
    diff = [float(np.quantile(np.abs(lab(b) - lab(a)).max(-1), 0.995)) for a, b in zip(frames, frames[1:])]
    if not diff or max(diff) < limit:
        return None, 1.0
    cut = max(limit, 0.12 * float(np.quantile(diff, 0.9)))
    runs, n = [], 1
    for d in diff:
        if d < cut:
            n += 1
        else:
            runs.append(n)
            n = 1
    inner = runs[1:] or runs   # the first run can start in the middle of a hold
    values, counts = np.unique(inner, return_counts=True)
    return int(values[np.argmax(counts)]), round(sum(d < cut for d in diff) / len(diff), 3)


# ---------------------------------------------------------------- search

def search(ask, x0, target, limit, small=0.004, rounds=99):
    """Move x (each value 0 to 1) so that |ask(x)| gets small. No randomness.

    ask(x) renders and returns the residual vector, or None once the budget is spent.
    Damped least squares: slopes come from one extra render per setting, are updated from
    every step that helps, and are measured again when progress stalls, at most rounds times."""
    x = np.clip(np.asarray(x0, dtype=np.float64), 0, 1)
    r = ask(x)
    if r is None or not len(x):
        return x, r, "nothing to adjust" if r is not None else "limit"
    best = float(np.linalg.norm(r))
    J, fresh, lam, slow, before = None, False, 0.03, 0, None
    tries, mark = 0, best   # steps since the last gain worth having
    while True:
        if best <= target:
            return x, r, "target"
        if limit() < 2:
            return x, r, "limit"
        if J is None:
            if before is not None and before - best < 2 * small:
                return x, r, "no better setting nearby"
            if not rounds:
                return x, r, "no better setting nearby"
            rounds -= 1
            before = best
            J = np.zeros((len(r), len(x)))
            for i in range(len(x)):
                step = 0.09 if x[i] <= 0.55 else -0.09
                y = x.copy()
                y[i] += step
                ry = ask(y)
                if ry is None:
                    return x, r, "limit"
                J[:, i] = (ry - r) / step
                if float(np.linalg.norm(ry)) < best * 0.9:   # a lucky probe is progress too
                    x, r, best = y, ry, float(np.linalg.norm(ry))
            fresh, tries, mark = True, 0, best
        won = False
        for _ in range(5):
            free = np.ones(len(x), bool)
            for _ in range(3):   # settings at the end of their range drop out of the step
                A = J[:, free].T @ J[:, free]
                d = np.zeros(len(x))
                d[free] = -np.linalg.solve(A + lam * (np.diag(np.diag(A)) + 0.02 * np.eye(len(A)) * max(A.max(), 1e-9)), J[:, free].T @ r)
                out = ((x <= 0) & (d < 0)) | ((x >= 1) & (d > 0))
                if not (out & free).any() or not (free & ~out).any():
                    break
                free &= ~out
            y = np.clip(x + np.clip(d, -0.35, 0.35), 0, 1)
            if np.abs(y - x).max() < 1e-4:
                break
            ry = ask(y)
            if ry is None:
                return x, r, "limit"
            n = float(np.linalg.norm(ry))
            tries += 1
            if n < mark - 2 * small:
                tries, mark = 0, n
            s = y - x
            J = J + np.outer(ry - r - J @ s, s) / float(s @ s)
            if n < best:
                gain, x, r, best, won = best - n, y, ry, n, True
                lam = max(lam / 3, 1e-4)
                slow = slow + 1 if gain < small else 0
                break
            if tries >= 8:
                break
            fresh = False if n > 1.5 * best else fresh
            lam *= 5
        if won and slow < 2 and tries < 8:
            fresh = False
            continue
        if fresh and not won:
            return x, r, "no better setting nearby"
        J, lam, slow = None, 0.03, 0
        if limit() < len(x) + 2:
            return x, r, "limit"
