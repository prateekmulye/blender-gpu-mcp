"""Array math for the surface toolset: colour transfer, tiling, height to
normal, camera projection, colour matching between views and blending.

Pure numpy, no bpy, so tests/surface_math.py runs it without Blender. Images
are float32 HxWxC with the bottom row first, as Blender stores them.
"""

import numpy as np

LUMA = np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)


def to_linear(c):
    c = np.clip(c, 0, 1)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4).astype(np.float32)


def to_srgb(c):
    c = np.clip(c, 0, 1)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055).astype(np.float32)


# ---------------------------------------------------------------- filters

def _box1(a, r, axis, wrap):
    n = a.shape[axis]
    pad = [(0, 0)] * a.ndim
    pad[axis] = (r + 1, r)
    p = np.pad(a, pad, mode="wrap" if wrap else "edge").astype(np.float64)
    c = np.cumsum(p, axis=axis)
    hi = np.take(c, np.arange(2 * r + 1, 2 * r + 1 + n), axis=axis)
    lo = np.take(c, np.arange(0, n), axis=axis)
    return ((hi - lo) / (2 * r + 1)).astype(np.float32)


def blur(a, r, wrap=False):
    """Close to a Gaussian of standard deviation r: three box passes per axis."""
    r = int(max(1, min(round(r), min(a.shape[:2]) // 2 - 1)))
    for _ in range(3):
        a = _box1(_box1(a, r, 0, wrap), r, 1, wrap)
    return a


def masked_blur(a, mask, r):
    """Blur that ignores pixels outside the mask, so a background never bleeds in."""
    m = mask.astype(np.float32)[..., None]
    w = blur(m, r)
    return np.where(w > 1e-4, blur(a * m, r) / np.maximum(w, 1e-4), a).astype(np.float32)


def shrink(mask, r):
    """Erode a mask by r pixels (square window). Outside the picture counts as outside."""
    if r <= 0:
        return mask
    p = np.pad(mask, r, constant_values=False).astype(np.float32)
    full = _box1(_box1(p, r, 0, False), r, 1, False) > 1 - 0.5 / (2 * r + 1) ** 2
    return full[r:-r, r:-r]


# ---------------------------------------------------------------- tiling

def make_tileable(img, overlap):
    """Cut the last `overlap` share of each axis and cross-fade it into the start.

    The fade keeps the contrast: averaging two unrelated patches would halve
    their variance, so the difference from the mean is scaled back up.
    """
    for axis in (0, 1):
        a = np.moveaxis(img, axis, 0)
        n = a.shape[0]
        k = max(2, int(round(n * overlap)))
        mean = a.mean(axis=(0, 1), keepdims=True)
        w = ((np.arange(k) + 0.5) / k).astype(np.float32)
        w = (w * w * (3 - 2 * w)).reshape(-1, *([1] * (a.ndim - 1)))
        head, tail = a[:k] - mean, a[n - k:] - mean
        fade = (w * head + (1 - w) * tail) / np.sqrt(w * w + (1 - w) ** 2)
        img = np.moveaxis(np.concatenate([fade + mean, a[k:n - k]]), 0, axis)
    return np.clip(img, 0, 1).astype(np.float32)


def seam_ratio(img):
    """Colour step across the wrap-around edge over the usual step near it. About 1 is seamless."""
    out = []
    for axis in (0, 1):
        a = np.moveaxis(img, axis, 0)
        near = np.abs(np.diff(np.concatenate([a[-9:], a[:9]]), axis=0)).mean(axis=tuple(range(1, a.ndim)))
        out.append(float(near[8] / max(np.delete(near, 8).mean(), 1e-6)))
    return max(out)


def flatten_light(img, amount):
    """Divide out slow brightness changes (a lamp or vignette in the photo), in linear light."""
    lum = img @ LUMA
    slow = blur(lum[..., None], min(img.shape[:2]) / 6)[..., 0]
    gain = (lum.mean() / np.maximum(slow, 1e-3)) ** amount
    return np.clip(img * gain[..., None], 0, 1).astype(np.float32)


def height_from_image(img):
    """A guess at relief: bright is high, slow changes ignored. 0-1."""
    lum = to_srgb(img @ LUMA)[..., None]
    n = min(img.shape[:2])
    h = 0.6 * (lum - blur(lum, n / 32, True)) + 0.4 * (blur(lum, n / 128, True) - blur(lum, n / 8, True))
    h = h[..., 0]
    lo, hi = np.quantile(h, 0.005), np.quantile(h, 0.995)
    return np.clip((h - lo) / max(hi - lo, 1e-6), 0, 1).astype(np.float32)


def normal_from_height(h_m, texel_m):
    """Tangent-space normals (OpenGL, +Y up) from a tiling height field in meters."""
    du = (np.roll(h_m, -1, 1) - np.roll(h_m, 1, 1)) / (2 * texel_m)
    dv = (np.roll(h_m, -1, 0) - np.roll(h_m, 1, 0)) / (2 * texel_m)
    n = np.stack([-du, -dv, np.ones_like(du)], -1)
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    return (n * 0.5 + 0.5).astype(np.float32)


def overlap_share(tris, samples=2000):
    """Share of the UV area that more than one triangle covers, from random points on Nx3x2 triangles."""
    a, b, c = (tris[:, i].astype(np.float64) for i in range(3))
    area = np.abs((b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0]))
    if not np.isfinite(area).all() or area.sum() <= 0:
        return 0.0
    rng = np.random.default_rng(0)
    t = rng.choice(len(area), samples, p=area / area.sum())
    r1, r2 = np.sqrt(rng.random(samples))[:, None], rng.random(samples)[:, None]
    pts = (1 - r1) * a[t] + r1 * (1 - r2) * b[t] + r1 * r2 * c[t]
    lo, hi = tris.min(1), tris.max(1)
    shared = 0
    for q in pts:
        k = np.flatnonzero((lo[:, 0] <= q[0]) & (hi[:, 0] >= q[0]) & (lo[:, 1] <= q[1]) & (hi[:, 1] >= q[1]))
        p, e = tris[k].astype(np.float64), np.roll(tris[k], -1, 1).astype(np.float64)
        s = (e[..., 0] - p[..., 0]) * (q[1] - p[..., 1]) - (e[..., 1] - p[..., 1]) * (q[0] - p[..., 0])
        shared += int(((s > 0).all(1) | (s < 0).all(1)).sum() > 1)
    return shared / samples


# ---------------------------------------------------------------- views

def bilinear(img, x, y):
    """Sample at continuous pixel positions (pixel centres at .5), clamped at the border."""
    h, w = img.shape[:2]
    x = np.clip(x - 0.5, 0, w - 1)
    y = np.clip(y - 0.5, 0, h - 1)
    x0, y0 = np.floor(x).astype(np.int64), np.floor(y).astype(np.int64)
    x1, y1 = np.minimum(x0 + 1, w - 1), np.minimum(y0 + 1, h - 1)
    fx, fy = (x - x0).astype(np.float32), (y - y0).astype(np.float32)
    if img.ndim == 3:
        fx, fy = fx[:, None], fy[:, None]
    return (img[y0, x0] * (1 - fx) + img[y0, x1] * fx) * (1 - fy) + (img[y1, x0] * (1 - fx) + img[y1, x1] * fx) * fy


def to_view(points, world_to_cv, intr, w, h):
    """Points to (x, y from the bottom, depth) for an OpenCV-style camera."""
    c = points @ world_to_cv[:3, :3].T + world_to_cv[:3, 3]
    z = c[:, 2]
    s = 1 / np.maximum(z, 1e-9)
    return intr["fx"] * c[:, 0] * s + intr["cx"], h - (intr["fy"] * c[:, 1] * s + intr["cy"]), z


def solid(depth, focal, radius):
    """Pixels on one continuous surface: neither background nor beside a depth jump."""
    inside = depth > 1e-6
    p = np.pad(depth, 1, mode="edge")
    n = np.stack([p[1:-1, 2:], p[1:-1, :-2], p[2:, 1:-1], p[:-2, 1:-1]])
    # Second difference: zero on any slanted plane, large at a silhouette.
    bend = np.maximum(np.abs(n[0] + n[1] - 2 * depth), np.abs(n[2] + n[3] - 2 * depth))
    return inside & (n > 1e-6).all(0) & (bend < 0.03 * radius + 4 * depth / focal)


def view_weight(points, normals, view, depth, ok, max_angle_deg):
    """How well one view sees each point: (x, y, cosine), cosine 0 where hidden, grazing or at an edge."""
    h, w = depth.shape
    x, y, z = to_view(points, view["world_to_cv"], view["intr"], w, h)
    to_eye = view["eye"] - points
    dist = np.linalg.norm(to_eye, axis=1)
    cos = (normals * to_eye).sum(1) / np.maximum(dist, 1e-9)
    inside = (z > 0) & (x >= 1) & (x <= w - 1) & (y >= 1) & (y <= h - 1)
    ix = np.clip(x.astype(np.int64), 0, w - 1)
    iy = np.clip(y.astype(np.int64), 0, h - 1)
    d = depth[iy, ix]
    tan = np.sqrt(np.maximum(1 - cos * cos, 0)) / np.maximum(cos, 0.1)
    slack = 0.004 * view["radius"] + 2 * (z / view["intr"]["fx"]) * (1 + tan)
    seen = inside & ok[iy, ix] & (z <= d + slack) & (cos > np.cos(np.radians(max_angle_deg)))
    return x, y, np.where(seen, cos, 0).astype(np.float32)


def match_colors(colors, weights, strength=1.0):
    """One gain per view and channel that makes overlapping views agree (least squares on logs).

    The average log gain is held at zero, so the overall colour stays. Exposure shifts every
    shared texel by the same factor. When the factors scatter, the views show different designs,
    not different exposure, and the correction is pulled back towards none.
    """
    n = len(colors)
    logs = [np.log(np.maximum(c, 0.01)) for c in colors]
    a, b = [], []
    for i in range(n):
        for j in range(i + 1, n):
            both = (weights[i] > 0.2) & (weights[j] > 0.2)
            count = int(both.sum())
            if count < 32:
                continue
            k = np.sqrt(count)
            row = np.zeros(n)
            row[i], row[j] = k, -k
            a.append(row)
            diff = logs[j][both] - logs[i][both]
            mid = np.median(diff, axis=0)
            scatter = np.median(np.abs(diff - mid), axis=0)
            b.append(k * mid / (1 + (scatter / 0.2) ** 2))
    if not a:
        return np.ones((n, 3), dtype=np.float32)
    scale = max(np.abs(r).max() for r in a)
    a.append(np.full(n, scale))
    b.append(np.zeros(3))
    for i in range(n):  # a weak pull to 1 keeps views without overlap where they are
        row = np.zeros(n)
        row[i] = scale * 0.02
        a.append(row)
        b.append(np.zeros(3))
    g, *_ = np.linalg.lstsq(np.array(a), np.array(b), rcond=None)
    return np.clip(np.exp(g * strength), 0.5, 2).astype(np.float32)


def disagreement(colors, weights):
    """Mean colour difference (sRGB, 0-1) where two views see the same spot, or None without overlap."""
    total, count = 0.0, 0
    for i in range(len(colors)):
        for j in range(i + 1, len(colors)):
            both = (weights[i] > 0.2) & (weights[j] > 0.2)
            if both.any():
                total += float(np.abs(to_srgb(colors[i][both]) - to_srgb(colors[j][both])).mean(1).sum())
                count += int(both.sum())
    return total / count if count else None


def blend(lows, highs, weights, sharpness):
    """Two-band blend. Broad colour fades softly between views; fine detail comes almost
    entirely from the best view, so slightly misaligned views do not smear each other."""
    w = np.stack(weights)
    top = np.maximum(w.max(0), 1e-9)
    soft = (w / top) ** max(1.0, sharpness / 4)
    hard = (w / top) ** (sharpness * 4)
    out = np.zeros_like(lows[0])
    for bands, k in ((lows, soft), (highs, hard)):
        k = k / np.maximum(k.sum(0), 1e-9)
        for c, x in zip(bands, k):
            out += c * x[:, None]
    return np.clip(out, 0, 1)


def pad_islands(img, mask):
    """Spread island colours into the empty texels around them (pull-push pyramid), so mipmaps
    and filtering never pick up black."""
    c, m = img * mask[..., None], mask.astype(np.float32)
    levels = [(c, m)]
    while min(c.shape[:2]) > 1:
        h, w = c.shape[0] // 2 * 2, c.shape[1] // 2 * 2
        c = c[:h, :w].reshape(h // 2, 2, w // 2, 2, -1).sum((1, 3))
        m = m[:h, :w].reshape(h // 2, 2, w // 2, 2).sum((1, 3))
        s = np.maximum(m, 1)[..., None]
        c, m = c / s, np.minimum(m, 1)
        levels.append((c, m))
    c = levels[-1][0]
    for fine, fm in reversed(levels[:-1]):
        up = c.repeat(2, 0).repeat(2, 1)
        up = np.pad(up, ((0, fine.shape[0] - up.shape[0]), (0, fine.shape[1] - up.shape[1]), (0, 0)), mode="edge")
        c = np.where(fm[..., None] > 0, fine, up)
    return c.astype(np.float32)
