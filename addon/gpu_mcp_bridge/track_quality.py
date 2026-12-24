"""What a set of tracks can and cannot tell about a moving camera (numpy only).

A solver can fit footage perfectly and still be wrong. If the camera only turns
or zooms, or hardly moves, nothing in the picture says how far away things are,
and any depth fits. So before a solve this measures parallax: how far points
move between two frames in a way that no turn and no zoom of the camera explains.
"""

import numpy as np

SHARED = 8  # points two frames must share to be compared
REFS, OTHERS = 6, 10  # frames compared, spread over the shot
LEAST_PARALLAX = 1.5  # pixels
FOCALS = (0.5, 0.7, 1.0, 1.4, 2.0)  # tried when the lens is not known


def _rays(p, f):
    """Directions through points p (n x 2) for each lens in f: lenses x n x 3."""
    v = np.empty((len(f), len(p), 3))
    v[..., :2], v[..., 2] = p, f[:, None]
    return v / np.linalg.norm(v, axis=2, keepdims=True)


def _turned(a, b, f, zooms):
    """For each zoom: misses in pixels after the best turn of the camera from a to b."""
    ra, lens = _rays(a, np.array([float(f)]))[0], f * zooms
    rb = _rays(b, lens)
    keep = np.ones((len(zooms), len(a)))
    for _ in range(2):  # the worst fifth may be bad tracks: they do not steer the fit
        u, _s, vt = np.linalg.svd(np.einsum("ni,zn,znj->zij", ra, keep, rb))
        flip = np.sign(np.linalg.det(u @ vt))
        u[:, :, 2] *= flip[:, None]
        q = ra @ (u @ vt)
        z = np.where(q[..., 2] > 1e-6, q[..., 2], np.nan)
        miss = np.nan_to_num(np.linalg.norm(q[..., :2] / z[..., None] * lens[:, None, None] - b, axis=2), nan=1e6)
        keep = (miss <= np.percentile(miss, 80, axis=1)[:, None]).astype(float)
    return miss


def _unexplained(a, b, focals):
    """The 80th percentile, in pixels, of what the best turn and zoom leave over."""
    best = np.inf
    for f in focals:
        mid, reach = 0.0, 0.7
        for _ in range(4):
            tries = np.linspace(mid - reach, mid + reach, 9)
            score = np.percentile(_turned(a, b, f, np.exp(tries)), 80, axis=1)
            mid, best = tries[score.argmin()], min(best, float(score.min()))
            reach /= 4
    return best


def _noise(obs, seen):
    """How much the points jitter, in pixels: smooth motion has no second difference, and shake moves all points alike."""
    all3 = seen[:-2] & seen[1:-1] & seen[2:]
    if not all3.any():
        return 0.0
    d = np.where(all3[..., None], obs[:-2] - 2 * obs[1:-1] + obs[2:], np.nan)[all3.any(1)]
    d -= np.nanmedian(d, axis=1, keepdims=True)
    return float(np.nanmedian(np.abs(d)) / (0.6745 * 6 ** 0.5))


def measure(obs, seen, f_px, size, lens_known=True):
    """obs: frames x tracks x 2, pixels from the picture's middle. seen: which of them exist."""
    w, h = size
    frames = np.flatnonzero(seen.sum(1) >= SHARED)
    out = {"parallax_px": 0.0, "pair": None, "shared": 0, "frames": len(frames), "noise_px": _noise(obs, seen)}
    # Jitter alone reaches about 3 times its own size here, so real parallax has to stand clear of that.
    out["least_px"] = max(LEAST_PARALLAX, 5 * out["noise_px"])
    if len(frames) >= 2:
        focals = [f_px] if lens_known else [f_px * k for k in FOCALS]
        some = lambda n: np.unique(frames[np.linspace(0, len(frames) - 1, n).round().astype(int)])
        done = set()
        for a in some(REFS):
            for b in some(OTHERS):
                pair = (min(a, b), max(a, b))
                both = seen[a] & seen[b]
                if a == b or pair in done or both.sum() < SHARED:
                    continue
                done.add(pair)
                score = _unexplained(obs[pair[0]][both], obs[pair[1]][both], focals)
                if score > out["parallax_px"]:
                    out.update(parallax_px=score, pair=[int(pair[0]), int(pair[1])], shared=int(both.sum()))
    # Spread: how many of 4 x 4 boxes of the picture ever hold a point.
    pts = obs[seen] + np.array([w / 2, h / 2])
    cells = np.clip((pts / np.array([w, h]) * 4).astype(int), 0, 3)
    out["spread"] = len({tuple(c) for c in cells}) / 16
    out["median_track_frames"] = int(np.median(seen.sum(0))) if seen.shape[1] else 0
    out["fewest_points"] = int(seen[seen.any(1)].sum(1).min()) if seen.any() else 0
    return out
