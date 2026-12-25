"""Where a place in space lands in a picture, for every projection view_render makes, and how to say it in a record.

Places are in the space of the camera, as Blender has it: x to the right, y up, and the camera looks along -z. Pictures
are measured in pixels from their upper left corner."""

import math

import numpy as np

SIDES = {  # what is right, what is up, and which way one looks
    "top": ((1, 0, 0), (0, 1, 0), (0, 0, -1)), "bottom": ((1, 0, 0), (0, -1, 0), (0, 0, 1)),
    "front": ((1, 0, 0), (0, 0, 1), (0, 1, 0)), "back": ((-1, 0, 0), (0, 0, 1), (0, -1, 0)),
    "right": ((0, 1, 0), (0, 0, 1), (-1, 0, 0)), "left": ((0, -1, 0), (0, 0, 1), (1, 0, 0)),
}
CELLS = {"top": (0, 1), "left": (1, 0), "front": (1, 1), "right": (1, 2), "back": (1, 3), "bottom": (2, 1)}  # row and column, as drawings are laid out (third angle)
POLES = (math.radians(60), math.radians(75))  # between these heights the eyes of a round view come together


def flat(p, ppm, w, h):
    return np.column_stack([w / 2 + p[:, 0] * ppm, h / 2 - p[:, 1] * ppm])


def lens(p, focal, shift, w, h, eye=0.0, screen=0.0, how="offaxis"):
    """A straight lens. focal is in pixels, shift in pixels of the picture, eye is metres to the right."""
    x, y, z = p[:, 0] - eye, p[:, 1], -p[:, 2]
    move = 0.0
    if eye and how == "offaxis":
        move = eye / screen
    elif eye and how == "toe":
        t = math.atan(eye / screen)  # each eye turns to the middle of the screen
        x, z = x * math.cos(t) + z * math.sin(t), z * math.cos(t) - x * math.sin(t)
    with np.errstate(divide="ignore", invalid="ignore"):
        uv = np.column_stack([w / 2 + (x / z + move) * focal - shift[0], h / 2 - y / z * focal + shift[1]])
    uv[z <= 0] = np.nan
    return uv


def _eyes(p, eye, screen, how, poles):
    """Direction in which one eye of a round view shows a place. The eye looks past the middle, whichever way it turns."""
    lon, flat_, up = np.arctan2(p[:, 0], -p[:, 2]), np.hypot(p[:, 0], p[:, 2]), p[:, 1]
    lat, h = np.arctan2(up, flat_), np.full(len(p), eye)
    a, side = flat_.copy(), np.zeros(len(p))
    for _ in range(60 if eye else 0):
        t = np.hypot(a, up) / screen if how == "offaxis" else 0.0
        side = h * (1 - t)
        a = np.sqrt(np.maximum(flat_**2 - side**2, 1e-18))
        lat = np.arctan2(up, a)
        if poles:
            f = np.clip((np.abs(lat) - POLES[0]) / (POLES[1] - POLES[0]), 0, 1)
            h = eye * np.where(f >= 1, 0, np.cos(f * math.pi / 2))
    return lon - np.arctan2(side, a), lat


def panorama(p, span, w, h, eye=0.0, screen=1.0, how="parallel", poles=False):
    """Longitude to the right and latitude up, both evenly. span is their first and last, in radians."""
    lon, lat = _eyes(p, eye, screen, how, poles)
    a, b, c, d = span
    if b - a > math.tau - 1e-6:
        lon = a + (lon - a) % math.tau
    return np.column_stack([(lon - a) / (b - a) * w, (d - lat) / (d - c) * h])


def fisheye(p, kind, fov, w):
    """A round picture that is as wide as the angle fov."""
    off, turn = np.arctan2(np.hypot(p[:, 0], p[:, 1]), -p[:, 2]), np.arctan2(p[:, 1], p[:, 0])
    r = w / 2 * (off / (fov / 2) if kind == "equidistant" else np.sin(off / 2) / math.sin(fov / 4))
    return np.column_stack([w / 2 + r * np.cos(turn), w / 2 - r * np.sin(turn)])


def level(m):
    """The same place and heading, but upright."""
    ahead, up = -m[:3, 2], m[:3, 1]
    f = ahead[:2] if np.hypot(*ahead[:2]) > 1e-3 else up[:2] * (-1 if ahead[2] > 0 else 1)  # straight down: where the top of the picture is
    f = f / np.hypot(*f) if np.hypot(*f) > 1e-9 else np.array([0.0, 1.0])
    return frame(m[:3, 3], (f[1], -f[0], 0.0), (0.0, 0.0, 1.0))


def frame(at, right, up):
    out = np.eye(4)
    out[:3, 0], out[:3, 1], out[:3, 2], out[:3, 3] = right, up, np.cross(right, up), at
    return out


def looking(at, to):
    """Upright, and the middle of the picture on a place."""
    d = np.subtract(to, at)
    n = np.linalg.norm(d)
    if n < 1e-9:
        raise ValueError("look_at is the place of the camera itself")
    d = d / n
    right = np.cross(d, (0, 0, 1)) if abs(d[2]) < 0.99999 else np.array([1.0, 0, 0])
    right = right / np.linalg.norm(right)
    return frame(at, right, np.cross(right, d))


def sheet(names, box, ppm, gap, least=1):
    """Views side by side as on a drawing: name -> (x, y, w, h) in pixels, and the size of it all. The same edge lies in one line in all of them.
    A view with fewer pixels than least gets paper around it."""
    size = {n: [max(least, math.ceil(round(float(np.dot(np.abs(SIDES[n][k]), box)) * ppm, 6))) for k in (0, 1)] for n in names}
    rows, cols = sorted({CELLS[n][0] for n in names}), sorted({CELLS[n][1] for n in names})
    high = {r: max(size[n][1] for n in names if CELLS[n][0] == r) for r in rows}
    wide = {c: max(size[n][0] for n in names if CELLS[n][1] == c) for c in cols}
    y, x = {}, {}
    at = 0
    for r in rows:
        y[r], at = at, at + high[r] + gap
    h, at = at - gap, 0
    for c in cols:
        x[c], at = at, at + wide[c] + gap
    return {n: (x[CELLS[n][1]], y[CELLS[n][0]], *size[n]) for n in names}, (at - gap, h)


def seam(a):
    """How much the last column differs from the first, beside what the eight columns on either side of it differ by, in steps of 255."""
    a = a[..., :3].astype(float)
    step = float(np.abs(a[:, 0] - a[:, -1]).mean())
    usual = float(np.abs(np.diff(np.concatenate([a[:, -9:], a[:, :9]], 1), axis=1)).mean((0, 2))[[*range(8), *range(9, 17)]].mean())
    return {"step": round(step, 3), "usual": round(usual, 3)}
