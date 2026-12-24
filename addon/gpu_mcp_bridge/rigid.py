"""Shape and motion of one rigid thing from points tracked in a picture. Plain numpy.

A thing that fills a small part of the frame has weak perspective, where the
usual two-view start often lands on a wrong answer that still fits: a flattened
shape, or its mirror image turning the other way. So this starts from many
guesses (a two-fold affine factorisation, and flat shapes at many tilts),
refines each one by bundle adjustment on a few frames, keeps the best, and
grows it over the rest of the shot. It also reports how well the runner-up of a
different shape fits, because then the footage itself cannot tell them apart.

The camera looks down -Z with +Y up, as in Blender. Picture points are
(right, up) from the centre of the picture, divided by the focal length.
"""

import math

import numpy as np


def _exp(w):
    """Rotation matrices from rotation vectors, shape (n, 3) -> (n, 3, 3)."""
    a = np.linalg.norm(w, axis=1)
    k = w / np.maximum(a, 1e-12)[:, None]
    K = np.zeros((len(w), 3, 3))
    K[:, 0, 1], K[:, 0, 2], K[:, 1, 2] = -k[:, 2], k[:, 1], -k[:, 0]
    K -= K.transpose(0, 2, 1)
    s, c = np.sin(a)[:, None, None], np.cos(a)[:, None, None]
    return np.eye(3) + s * K + (1 - c) * (K @ K)


def look(R, t, X):
    """Where points land: (frames, points, 2), and how far in front of the camera they are."""
    C = np.einsum("fij,pj->fpi", R, X) + t[:, None]
    d = np.maximum(-C[..., 2], 1e-6)
    return C[..., :2] / d[..., None], C, d


def _errors(R, t, X, obs, seen, f):
    uv, C, d = look(R, t, X)
    return np.where(seen[..., None], (uv - obs) * f, 0.0), C, d


def _huber(r, k):
    n = np.linalg.norm(r, axis=-1)
    return np.minimum(1.0, k / np.maximum(n, 1e-12)), np.where(n <= k, 0.5 * n * n, k * (n - 0.5 * k)).sum()


def adjust(R, t, X, obs, seen, f, rounds=20, k=1.0, poses_only=False, flat=False):
    """Bundle adjustment: move every pose and every point until the points land where they were seen.

    flat keeps the points on the thing's own XY plane."""
    R, t, X = R.copy(), t.copy(), X.copy()
    F, P = len(R), len(X)
    lam = 1e-3
    r, C, d = _errors(R, t, X, obs, seen, f)
    w, cost = _huber(r, k)
    for _ in range(rounds):
        # d(u, v) / d(point in the camera's own axes)
        J = np.zeros((F, P, 2, 3))
        J[..., 0, 0] = J[..., 1, 1] = 1 / d
        J[..., 0, 2], J[..., 1, 2] = C[..., 0] / d ** 2, C[..., 1] / d ** 2
        J *= f * (np.sqrt(w) * seen)[..., None, None]
        e = r * np.sqrt(w)[..., None]
        Q = C - t[:, None]  # the turned point, before the shift
        Jr = np.zeros((F, P, 2, 6))
        Jr[..., 0:3] = np.cross(Q[:, :, None, :], J)  # turning about the camera's axes
        Jr[..., 3:] = J
        A = np.einsum("fpki,fpkj->fij", Jr, Jr)
        a = np.einsum("fpki,fpk->fi", Jr, e)
        A += lam * (np.einsum("fii->fi", A)[:, :, None] * np.eye(6)) + 1e-9 * np.eye(6)
        if poses_only:
            dp = -np.linalg.solve(A, a[..., None])[..., 0]
            dx = np.zeros((P, 3))
        else:
            Jx = np.einsum("fpki,fij->fpkj", J, R)
            if flat:
                Jx[..., 2] = 0
            B = np.einsum("fpki,fpkj->pij", Jx, Jx)
            b = np.einsum("fpki,fpk->pi", Jx, e)
            B += lam * (np.einsum("pii->pi", B)[:, :, None] * np.eye(3)) + 1e-9 * np.eye(3)
            Bi = np.linalg.inv(B)
            W = np.einsum("fpki,fpkj->fpij", Jr, Jx)
            WB = np.einsum("fpij,pjk->fpik", W, Bi)
            S = -np.einsum("fpik,gpjk->figj", WB, W).reshape(6 * F, 6 * F)
            for i in range(F):
                S[6 * i: 6 * i + 6, 6 * i: 6 * i + 6] += A[i]
            rhs = a - np.einsum("fpij,pj->fi", WB, b)
            try:
                dp = -np.linalg.solve(S, rhs.ravel()).reshape(F, 6)
            except np.linalg.LinAlgError:
                lam *= 10
                continue
            dx = -np.einsum("pij,pj->pi", Bi, b + np.einsum("fpij,fi->pj", W, dp))
        R2, t2, X2 = _exp(dp[:, :3]) @ R, t + dp[:, 3:], X + dx
        r2, C2, d2 = _errors(R2, t2, X2, obs, seen, f)
        w2, cost2 = _huber(r2, k)
        if np.isfinite(cost2) and cost2 < cost:
            small = cost - cost2 < 1e-5 * cost
            R, t, X, r, C, d, w, cost = R2, t2, X2, r2, C2, d2, w2, cost2
            lam = max(lam / 5, 1e-9)
            if small:
                break
        else:
            lam *= 6
            if lam > 1e6:
                break
    return R, t, X, cost


def rms(R, t, X, obs, seen, f):
    r, _c, _d = _errors(R, t, X, obs, seen, f)
    return float(np.sqrt((r ** 2).sum() / max(1, seen.sum())))


def _normal(R, t, X):
    """Middle of the points at the origin, 1 unit from the camera on the first frame: one answer per shape."""
    mid = X.mean(0)
    X = X - mid
    t = t + np.einsum("fij,j->fi", R, mid)
    s = max(1e-9, -t[0, 2])
    return R, t / s, X / s


def _affine(obs):
    """Tomasi and Kanade's factorisation: both mirror answers, or none when the points move as if flat."""
    F, P = obs.shape[:2]
    mid = obs.mean(1)
    W = np.concatenate([(obs - mid[:, None])[..., 0], (obs - mid[:, None])[..., 1]])
    U, s, Vt = np.linalg.svd(W, full_matrices=False)
    if len(s) < 3 or s[2] < 1e-9:
        return []
    M, S = U[:, :3] * np.sqrt(s[:3]), np.sqrt(s[:3])[:, None] * Vt[:3]

    def row(a, b):
        return np.stack([a[:, 0] * b[:, 0], a[:, 1] * b[:, 1], a[:, 2] * b[:, 2], a[:, 0] * b[:, 1] + a[:, 1] * b[:, 0],
                         a[:, 0] * b[:, 2] + a[:, 2] * b[:, 0], a[:, 1] * b[:, 2] + a[:, 2] * b[:, 1]], 1)

    i, j = M[:F], M[F:]
    G = np.vstack([row(i, j), row(i, i) - row(j, j), row(i[:1], i[:1]) * F])
    q = np.linalg.lstsq(G, np.concatenate([np.zeros(2 * F), [F]]), rcond=None)[0]
    L = np.array([[q[0], q[3], q[4]], [q[3], q[1], q[5]], [q[4], q[5], q[2]]])
    val, vec = np.linalg.eigh(L)
    A = vec * np.sqrt(np.maximum(val, 1e-4 * max(val.max(), 1e-12)))
    i, j, X = i @ A, j @ A, np.linalg.solve(A, S).T
    size = (np.linalg.norm(i, axis=1) + np.linalg.norm(j, axis=1)) / 2
    out = []
    for flip in (1.0, -1.0):
        T = np.diag([1, 1, flip])
        R = np.zeros((F, 3, 3))
        for n in range(F):
            a, b = i[n] @ T / size[n], j[n] @ T / size[n]
            u, _s, v = np.linalg.svd(np.stack([a, b, np.cross(a, b)]))
            R[n] = u @ np.diag([1, 1, np.linalg.det(u @ v)]) @ v
        t = np.concatenate([mid, -np.ones((F, 1))], 1) / size[:, None]
        out.append((R, t, X @ T))
    return out


def _tilts(obs):
    """Flat shapes facing the camera at many angles: signs, screens, and anything the factorisation cannot start."""
    first = obs[0]
    mid = first.mean(0)
    F = len(obs)
    for lean in (0.35, 0.8):
        for turn in range(6):
            a = turn * math.pi / 3
            slope = math.tan(lean) * np.array([math.cos(a), math.sin(a)])
            depth = 1 / np.maximum(0.2, 1 - (first - mid) @ slope)
            X = np.concatenate([first * depth[:, None], -depth[:, None]], 1)
            c = X.mean(0)
            _u, _s, axes = np.linalg.svd(X - c, full_matrices=False)
            axes[2] = np.cross(axes[0], axes[1])
            flat = (X - c) @ axes.T
            flat[:, 2] = 0
            yield np.repeat(axes.T[None], F, 0), np.repeat(c[None], F, 0), flat


def _core(seen, most_frames=12, most_points=40):
    """A run of frames that many points are seen all through: (frames, points)."""
    F = len(seen)
    best = (0, None, None)
    for length in sorted({F, *(max(8, round(F * k)) for k in (0.75, 0.5, 0.35, 0.25))}):
        if length > F:
            continue
        for a in range(0, F - length + 1, max(1, length // 6)):
            full = seen[a: a + length].all(0)
            n = int(full.sum())
            # Turning shows in long runs, shape in many points.
            score = min(n, 24) * length ** 1.2 if n >= 8 else 0
            if score > best[0]:
                best = (score, (a, a + length), np.nonzero(full)[0])
    if best[1] is None:
        return None
    (a, b), points = best[1], best[2]
    if len(points) > most_points:
        points = points[np.linspace(0, len(points) - 1, most_points).round().astype(int)]
    return np.unique(np.linspace(a, b - 1, most_frames).round().astype(int)), points


def _turn(R):
    """How far the thing turns between the first and the last frame, seen from the camera, as a rotation vector."""
    D = R[-1] @ R[0].T
    v = np.array([D[2, 1] - D[1, 2], D[0, 2] - D[2, 0], D[1, 0] - D[0, 1]]) / 2
    n = np.linalg.norm(v)
    return v / max(n, 1e-12) * math.atan2(n, (np.trace(D) - 1) / 2)


def _each(R, t, X, obs, seen, f):
    """How far each point misses, over the frames it was seen on."""
    r, _c, _d = _errors(R, t, X, obs, seen, f)
    return np.sqrt((r ** 2).sum(-1).sum(0) / np.maximum(1, seen.sum(0)))


def _limit(each, worst):
    """The miss above which a point is not moving with the others."""
    mid = float(np.median(each))
    return max(2 * mid, min(worst, max(0.35, 4 * mid)))


def _answers(o, v, f, rounds):
    """Every guess, refined: (error, R, t, X, is it flat), best first."""
    tries = []
    for flat, starts in ((False, _affine(o)), (True, _tilts(o))):
        for R, t, X in starts:
            for n in range(1, len(o)) if flat else ():  # a tilt has no poses yet: walk it through the frames
                a, b, _x, _c = adjust(R[n - 1: n], t[n - 1: n], X, o[n: n + 1], v[n: n + 1], f, 8, 3.0, True)
                R[n], t[n] = a[0], b[0]
            R, t, X, cost = adjust(R, t, X, o, v, f, rounds, 0.5, flat=flat)
            for thick in (False, True) if flat else (True,):
                if flat and thick:
                    R, t, X, cost = adjust(R, t, X, o, v, f, rounds, 0.5)
                if (look(R, t, X)[2] > 1e-3).all() and np.isfinite(cost):
                    r, a, x = _normal(R, t, X)
                    tries.append((rms(r, a, x, o, v, f), r, a, x, not thick))
    tries.sort(key=lambda a: a[0])
    # A thick shape has more freedom, so it always fits a little better. Believe it only if it fits clearly better.
    plain = next((a for a in tries if a[4]), None)
    if plain and plain[0] < 1.12 * tries[0][0] + 0.01:
        tries = [plain] + [a for a in tries if a[4] and a is not plain] + [a for a in tries if not a[4]]
    return tries


def solve(obs, seen, f, worst=1.5):
    """obs (frames, points, 2), seen (frames, points), f in pixels.

    Returns None when too little was seen, else a dict: frames and points that
    were solved, R, t, X (scale: first frame is 1 unit away), rms in pixels,
    dropped points, and rival: the error of the best answer of another shape.
    """
    F, P = seen.shape
    core = _core(seen)
    if core is None:
        return None
    fr, pt = core
    # Points that slid onto something else pull every guess the wrong way: find them, start again without them.
    # The guess to trust for that is the one most points agree with, not the one with the least error overall.
    for _round in range(4):
        o, v = obs[np.ix_(fr, pt)], seen[np.ix_(fr, pt)]
        tries = _answers(o, v, f, 15)
        if not tries:
            return None
        misses = [_each(*a[1:4], o, v, f) for a in tries]
        each = min(misses, key=lambda e: float(np.median(e)))
        good = each <= _limit(each, worst)
        if good.all() or good.sum() < 8:
            break
        pt = pt[good]
    tries = _answers(obs[np.ix_(fr, pt)], seen[np.ix_(fr, pt)], f, 40)
    if not tries:
        return None
    e0, R0, t0, X0, flat = tries[0]
    # Another shape or another turning is a rival; the same answer found twice is not.
    rival = next((a[0] for a in tries[1:] if a[4] == flat and np.linalg.norm(_turn(a[1]) - _turn(R0)) > 0.25 * max(0.05, np.linalg.norm(_turn(R0)))), None)
    # Grow outwards from the core, one frame at a time.
    allR, allt = np.repeat(np.eye(3)[None], F, 0), np.zeros((F, 3))
    allX, known = np.zeros((P, 3)), np.zeros(P, bool)
    done = np.zeros(F, bool)
    allR[fr], allt[fr], done[fr] = R0, t0, True
    allX[pt], known[pt] = X0, True
    order = sorted(set(range(F)) - set(fr.tolist()), key=lambda n: int(np.abs(fr - n).min()))
    for step, n in enumerate(order):
        use = known & seen[n]
        if use.sum() < 5:
            continue
        have = np.nonzero(done)[0]
        near = have[np.argmin(np.abs(have - n))]
        a, b, _x, _c = adjust(allR[near][None], allt[near][None], allX[use], obs[n: n + 1, use], seen[n: n + 1, use], f, 25, 1.0, True)
        if rms(a, b, allX[use], obs[n: n + 1, use], seen[n: n + 1, use], f) > 6 * worst:
            continue
        allR[n], allt[n], done[n] = a[0], b[0], True
        new = np.nonzero(~known & (seen & done[:, None]).sum(0).__ge__(6))[0]
        if len(new) and (step % 4 == 0 or step == len(order) - 1):
            _triangulate(allR, allt, allX, known, done, obs, seen, new, f, worst, flat)
        if step % 12 == 11:
            _polish(allR, allt, allX, known, done, obs, seen, f, 6, flat)
    new = np.nonzero(~known & ((seen & done[:, None]).sum(0) >= 4))[0]
    if len(new):
        _triangulate(allR, allt, allX, known, done, obs, seen, new, f, worst, flat)
    # Points that move on their own bend the answer: drop the worst, settle, look again.
    dropped = []
    for _round in range(5):
        _polish(allR, allt, allX, known, done, obs, seen, f, 15, flat)
        each = _each(allR, allt, allX, obs, seen & done[:, None], f)
        bad = np.nonzero(known & (each > _limit(each[known], worst)))[0]
        if not len(bad) or known.sum() - len(bad) < 6:
            break
        known[bad] = False
        dropped += bad.tolist()
    # A frame that no longer has points of its own is not solved.
    done &= (seen & known[None]).sum(1) >= 5
    frames, points = np.nonzero(done)[0], np.nonzero(known)[0]
    if len(frames) < 2 or len(points) < 6:
        return None
    R, t, X = _normal(allR[frames], allt[frames], allX[points])
    left = [p for p in range(P) if not known[p] and p not in dropped]
    return {"frames": frames, "points": points, "R": R, "t": t, "X": X, "rms": rms(R, t, X, obs[np.ix_(frames, points)], seen[np.ix_(frames, points)], f),
            "dropped": dropped, "unused": left, "core_rms": e0, "rival": rival, "flat": flat}


def _triangulate(R, t, X, known, done, obs, seen, which, f, worst, flat):
    for p in which:
        fr = np.nonzero(done & seen[:, p])[0]
        uv = obs[fr, p]
        # u * depth = x and v * depth = y, linear in the point
        A = np.concatenate([R[fr, 0] + uv[:, :1] * R[fr, 2], R[fr, 1] + uv[:, 1:] * R[fr, 2]])
        b = -np.concatenate([t[fr, 0] + uv[:, 0] * t[fr, 2], t[fr, 1] + uv[:, 1] * t[fr, 2]])
        A = A[:, :2] if flat else A
        x, _r, rank, _s = np.linalg.lstsq(A, b, rcond=1e-6)
        x = np.append(x, 0.0) if flat else x
        if rank < A.shape[1]:
            continue
        got, _c, d = look(R[fr], t[fr], x[None])
        if (d > 1e-3).all() and np.sqrt((((got[:, 0] - uv) * f) ** 2).sum(1).mean()) < 3 * worst:
            X[p], known[p] = x, True


def _polish(R, t, X, known, done, obs, seen, f, rounds, flat, most=60):
    """Settle everything together. Long shots settle on some frames first, then place the rest."""
    fr, pt = np.nonzero(done)[0], np.nonzero(known)[0]
    key = fr if len(fr) <= most else fr[np.unique(np.linspace(0, len(fr) - 1, most).round().astype(int))]
    a, b, x, _c = adjust(R[key], t[key], X[pt], obs[np.ix_(key, pt)], seen[np.ix_(key, pt)], f, rounds, flat=flat)
    R[key], t[key], X[pt] = a, b, x
    rest = np.setdiff1d(fr, key)
    for n in rest:
        a, b, _x, _c = adjust(R[n: n + 1], t[n: n + 1], X[pt], obs[n: n + 1][:, pt], seen[n: n + 1][:, pt], f, 10, 1.0, True)
        R[n], t[n] = a[0], b[0]
