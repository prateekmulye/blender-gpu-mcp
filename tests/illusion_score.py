"""Does an impossible shot still work after an AI video model has restyled it?

    python3 tests/illusion_score.py score SOURCE_FRAMES CLIP.mp4 --out report_dir
    python3 tests/illusion_score.py controls SOURCE_FRAMES --out report_dir

SOURCE_FRAMES is a folder of flat-shaded PNG frames from Blender (impossible_object with
shading flat). One tone per direction means the frames are their own answer key: every
pixel says which face it belongs to. The score asks if the restyled frame still has the
same faces meeting in the same places, whatever they are made of now.

Per frame, after removing any overall shift, zoom or stretch (which cannot break an illusion):
  reshaped    largest patch that looks like a different face or the background, in beam widths squared
  shifted     how far a stretch of face border has moved from its place, in beam widths
  joints_ok   share of the corners where three or more faces meet that kept their arrangement
  ball_off    distance of the travelling ball from where it should be, in ball widths
  unreadable  share of face borders where the restyle left no visible difference to measure

A person in the shot goes in as masks (--guest). They may be any shape inside their outline;
what counts is that the right parts of the object still pass in front of and behind them.

`controls` runs the score on restyles made here, some harmless and some deliberately broken,
so the limits below are checked and not guessed. Needs numpy, opencv and scipy.
"""
import argparse
import json
import os
import sys

import cv2
import numpy as np
from scipy import ndimage

SIZE = 384            # the score is taken at this height
RESHAPED = 0.04       # a patch over this many beam widths squared is a changed shape
SHIFTED = 0.06        # beam widths a stretch of border may move
JOINT_BAD = 0.25      # a joint is lost when this share of its surroundings is wrong
BALL_OFF = 0.75       # ball widths
HOLD_FRAMES = 0.95    # share of frames that must pass
BALL = 9
GUEST = 8             # a stand-in for a person, who may be any shape and color


# ------------------------------------------------------------ the answer key

def read_source(folder, step=1):
    names = sorted(f for f in os.listdir(folder) if f.endswith(".png"))[::step]
    if not names:
        raise SystemExit(f"no PNG frames in {folder}")
    return [cv2.imread(os.path.join(folder, n)) for n in names]


def palette(frames):
    """The flat tones: background first, then each face tone, largest first."""
    px = np.concatenate([f[::3, ::3].reshape(-1, 3) for f in frames[:: max(1, len(frames) // 6)]])
    code = px.astype(np.int64) @ [65536, 256, 1]
    vals, n = np.unique(code, return_counts=True)
    tones = []
    for v in vals[np.argsort(-n)]:
        c = np.array([v >> 16, (v >> 8) & 255, v & 255], float)
        if all(np.abs(c - t).max() > 12 for t in tones):
            tones.append(c)
        if len(tones) == 4:
            break
    corner = frames[0][2, 2].astype(float)
    tones.sort(key=lambda t: np.abs(t - corner).max())
    return np.array(tones)


def label(frame, tones, person=None):
    """Face index per pixel. Blended edge pixels go to the nearest clean one."""
    d = np.abs(frame[:, :, None].astype(np.int16) - tones[None, None].astype(np.int16)).max(-1)
    lab = np.where(d.min(-1) <= 5, d.argmin(-1), -1)
    odd = cv2.morphologyEx((lab < 0).astype(np.uint8), cv2.MORPH_OPEN, np.ones((9, 9), np.uint8))
    n, cc, st, _ = cv2.connectedComponentsWithStats(odd)
    if n > 1:
        i = 1 + int(np.argmax(st[1:, 4]))
        if st[i, 4] > 150:
            hull = cv2.dilate((cc == i).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
            lab[hull & (lab < 0)] = BALL
    near = ndimage.distance_transform_edt(lab < 0, return_distances=False, return_indices=True)
    lab = lab[tuple(near)].astype(np.uint8)
    if person is not None:
        lab[person[:, :, 0] > 127] = GUEST
    return lab


def shrink(lab):
    h, w = lab.shape
    return cv2.resize(lab, (round(w * SIZE / h), SIZE), interpolation=cv2.INTER_NEAREST)


def borders(lab):
    e = np.zeros(lab.shape, bool)
    e[:, 1:] |= lab[:, 1:] != lab[:, :-1]
    e[1:] |= lab[1:] != lab[:-1]
    return e


def joints(lab):
    """Places where three or more faces meet. The paradox is in how these are arranged."""
    k = np.ones((5, 5), np.uint8)
    count = sum(cv2.dilate((lab == c).astype(np.uint8), k) for c in np.unique(lab) if c < GUEST)
    m = (count >= 3) & (cv2.dilate((lab >= GUEST).astype(np.uint8), np.ones((9, 9), np.uint8)) == 0)
    n, _, _, cen = cv2.connectedComponentsWithStats(m.astype(np.uint8))
    return cen[1:]


def beam_width(lab):
    solid = (lab != 0) & (lab < GUEST)
    return 2 * float(cv2.distanceTransform(np.pad(solid, 1).astype(np.uint8), cv2.DIST_L2, 5).max())


# ------------------------------------------------------------- the score

def _soft_edges(e):
    e = cv2.GaussianBlur(e.astype(np.float32), (0, 0), 4)
    return e / (e.max() + 1e-6)


def edges_of(img):
    lab = cv2.cvtColor(cv2.GaussianBlur(img, (0, 0), 1.5), cv2.COLOR_BGR2LAB).astype(np.float32)
    g = sum(cv2.Sobel(lab[..., i], cv2.CV_32F, 1, 0) ** 2 + cv2.Sobel(lab[..., i], cv2.CV_32F, 0, 1) ** 2 for i in range(3)) ** 0.5
    return np.minimum(g / (np.percentile(g, 97) + 1e-6), 1)


def align(img, lab, start=None):
    """Overall move, zoom and stretch that carries the answer key onto the picture."""
    warp = np.eye(2, 3, dtype=np.float32) if start is None else start.copy()
    a, b = _soft_edges(borders(lab)), _soft_edges(edges_of(img))
    try:
        _, warp = cv2.findTransformECC(a, b, warp, cv2.MOTION_AFFINE, (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 60, 1e-4), None, 5)
    except cv2.error:
        return np.eye(2, 3, dtype=np.float32), False
    return warp, True


def judged_near_guest(lab, bw, seen, under):
    """Where a restyled person still leaves something to judge. Hair and shoulders may go past the
    stand-in, so beside it only the beams that cross in front of it count, and on it only a beam
    that shows in the very place where it is hidden (under: the object without the person)."""
    guest = (lab == GUEST).astype(np.uint8)
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * round(bw * 0.9) + 1,) * 2)
    beam = (lab > 0) & (lab < GUEST)
    crossing = beam & (cv2.morphologyEx(np.pad(guest, 60, mode="edge"), cv2.MORPH_CLOSE, k)[60:-60, 60:-60] > 0)
    beside = cv2.dilate(guest, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * round(bw * 0.6) + 1,) * 2)) > 0
    r = max(2, round(bw * 0.15))  # wider than a gold line on a face
    through = cv2.morphologyEx(((seen > 0) & (seen == under) & (guest > 0)).astype(np.uint8), cv2.MORPH_OPEN,
                               cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1,) * 2)) > 0
    return crossing | (beam & ~beside) | ((lab == 0) & (seen > 0) & (seen < GUEST)) | through


def score_frame(img, lab, bw, warp, under=None):
    h, w = lab.shape
    img = cv2.warpAffine(img, warp, (w, h), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REFLECT)
    col = cv2.cvtColor(cv2.medianBlur(img, 5), cv2.COLOR_BGR2LAB).astype(np.float32)
    col = cv2.GaussianBlur(col, (0, 0), 1.2)
    classes = [c for c in np.unique(lab) if (lab == c).sum() > 60]
    q, sig = 4, max(6.0, 0.6 * bw) / 4  # local color of each face, taken at quarter size
    small = lambda x: cv2.resize(x, (w // q, h // q), interpolation=cv2.INTER_AREA)
    dist, seen, model = [], [], {}
    for c in classes:
        core = cv2.erode((lab == c).astype(np.uint8), np.ones((5, 5), np.uint8)).astype(np.float32)
        wgt = cv2.GaussianBlur(small(core), (0, 0), sig)
        mean = cv2.GaussianBlur(small(col * core[..., None]), (0, 0), sig) / (wgt[..., None] + 1e-6)
        mean = cv2.resize(mean, (w, h), interpolation=cv2.INTER_LINEAR)
        res = (col - mean)[core > 0]
        var = np.minimum(np.median(np.abs(res), axis=0) * 1.48, 25) ** 2 + 9 if len(res) else np.full(3, 100.0)
        wgt = cv2.resize(wgt, (w, h))
        d = ((col - mean) ** 2 / var).sum(-1) + np.log(var).sum()
        d[wgt < 0.004] = 1e6  # this face is nowhere near
        dist.append(d)
        model[c] = mean, var
    dist = np.array(dist)
    own = np.zeros((h, w), np.float32)
    for i, c in enumerate(classes):
        own[lab == c] = dist[i][lab == c]
    e = borders(lab)
    band = cv2.dilate(e.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    wrong = (dist.min(0) + 4 < own) & ~band
    if GUEST in classes:
        wrong &= judged_near_guest(lab, bw, np.array(classes)[dist.argmin(0)], under)
    r = max(1, round(bw * 0.05))
    disc = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    wrong = cv2.morphologyEx(wrong.astype(np.uint8), cv2.MORPH_OPEN, disc)
    # Only on or right beside the object: what the sky does is not our business.
    solid = (lab != 0).astype(np.uint8)
    near = cv2.dilate(solid, np.ones((2 * round(bw * 0.2) + 1,) * 2, np.uint8))
    wrong &= near
    n, cc, st, cen = cv2.connectedComponentsWithStats(wrong)
    big = float(st[1:, 4].max() / bw ** 2) if n > 1 else 0.0
    where = cen[1 + int(np.argmax(st[1:, 4]))].round().tolist() if n > 1 else None
    # Each expected border should have a real one in the same place. Averaged along a short stretch.
    seen = borders(np.array(classes, np.uint8)[cv2.medianBlur(dist.argmin(0).astype(np.uint8), 5)])
    away = np.minimum(cv2.distanceTransform((~seen).astype(np.uint8), cv2.DIST_L2, 5), bw) * e
    if GUEST in classes:  # the outline of a person is theirs to choose
        away[cv2.dilate((lab == GUEST).astype(np.uint8), np.ones((2 * round(bw * 0.6) + 1,) * 2, np.uint8)) > 0] = 0
    s = 0.2 * bw
    run = cv2.GaussianBlur(e.astype(np.float32), (0, 0), s)
    away = cv2.GaussianBlur(away.astype(np.float32), (0, 0), s) / (run + 1e-6)
    moved = float(away[e & (run > 0.3 * run.max())].max() / bw)
    # Borders with no visible difference on either side cannot be judged.
    ys, xs = np.nonzero(e)
    hidden = []
    for y, x in zip(ys[::5], xs[::5]):
        here = [c for c in np.unique(lab[max(0, y - 2):y + 3, max(0, x - 2):x + 3]) if c in model]
        if len(here) >= 2:
            (ma, va), (mb, vb) = model[here[0]], model[here[1]]
            hidden.append(float((((ma[y, x] - mb[y, x]) ** 2) / (va + vb)).sum()) < 2.0)
    yy, xx = np.mgrid[:h, :w]
    lost, js = 0, joints(lab)
    for x, y in js:
        at = ((xx - x) ** 2 + (yy - y) ** 2 < (0.35 * bw) ** 2) & ~band
        lost += wrong[at].mean() > JOINT_BAD if at.any() else 0
    out = {"reshaped": round(big, 4), "shifted": round(moved, 4), "joints_ok": round(1 - lost / max(1, len(js)), 4),
           "unreadable": round(float(np.mean(hidden)) if hidden else 1.0, 4), "at": where}
    if BALL in classes:
        i, m = classes.index(BALL), lab == BALL
        size = 2 * (m.sum() / np.pi) ** 0.5
        want = np.array([xx[m].mean(), yy[m].mean()])
        mean, var = model[BALL]
        c0 = np.median(col[cv2.erode(m.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0], axis=0)
        others = np.delete(dist, i, 0).min(0)
        is_ball = (((col - c0) ** 2 / (var + 60)).sum(-1) + 4 < others) & (near > 0)
        got = cv2.morphologyEx(is_ball.astype(np.uint8), cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
        n, cc, st, cen = cv2.connectedComponentsWithStats(got)
        ok = [cen[j] for j in range(1, n) if st[j, 4] > 0.2 * m.sum()]
        out["ball_off"] = round(float(min((np.linalg.norm(c - want) for c in ok), default=9 * size) / size), 3)
    out["pass"] = bool(out["reshaped"] <= RESHAPED and out["shifted"] <= SHIFTED and out["joints_ok"] == 1 and out.get("ball_off", 0) <= BALL_OFF)
    return out, wrong


def score(clip, labs, bw, unders=None):
    """clip and labs are matched by time, so a clip with another frame rate still lines up."""
    rows, warp, masks = [], None, []
    pick = np.linspace(0, len(clip) - 1, len(labs)).round().astype(int)
    for i, lab, under in zip(pick, labs, unders or [None] * len(labs)):
        img = cv2.resize(clip[i], lab.shape[::-1], interpolation=cv2.INTER_AREA)
        warp, found = align(img, lab, warp)
        row, wrong = score_frame(img, lab, bw, warp, under)
        row["aligned"] = found
        rows.append(row)
        masks.append((img, wrong, warp))
        if not found:
            warp = None
    good = np.mean([r["pass"] for r in rows])
    out = {"verdict": "holds" if good >= HOLD_FRAMES else "broken", "frames_passed": round(float(good), 3), "frames": len(rows),
           "worst_reshaped": max(r["reshaped"] for r in rows), "median_reshaped": round(float(np.median([r["reshaped"] for r in rows])), 4),
           "worst_shifted": max(r["shifted"] for r in rows),
           "joints_ok": round(float(np.mean([r["joints_ok"] for r in rows])), 3),
           "unreadable": round(float(np.mean([r["unreadable"] for r in rows])), 3)}
    if "ball_off" in rows[0]:
        out["worst_ball_off"] = max(r.get("ball_off", 0) for r in rows)
    if out["unreadable"] > 0.25:
        out["verdict"] = "cannot tell" if out["verdict"] == "holds" else out["verdict"]
    return out, rows, masks


# ----------------------------------------------------------- controls

def _noise(shape, scale, seed):
    r = np.random.default_rng(seed)
    h, w = shape
    n = sum(cv2.resize(r.standard_normal((max(2, int(h / s)), max(2, int(w / s)))).astype(np.float32), (w, h), interpolation=cv2.INTER_CUBIC) * a
            for s, a in ((scale, 1), (scale / 3, 0.5), (scale / 9, 0.3)))
    return n / n.std()


LOOKS = {"stone": ([(60, 50, 45), (150, 158, 165), (95, 102, 110), (205, 212, 218)], 14),
         "wood": ([(120, 140, 120), (45, 85, 140), (30, 55, 95), (95, 150, 205)], 12),
         "ice at dusk": ([(90, 50, 60), (220, 180, 140), (170, 120, 90), (245, 230, 215)], 9),
         "veined marble": ([(70, 60, 55), (190, 196, 200), (130, 136, 142), (232, 236, 238)], 20),
         "dull clay": ([(150, 160, 165), (95, 110, 135), (75, 90, 112), (120, 138, 165)], 5)}


def paint(lab, look, seed, i):
    """A stand-in for a restyle: new colors, texture, uneven light, soft edges and grain."""
    tones, rough = LOOKS[look]
    h, w = lab.shape
    lut = np.zeros((256, 3), np.float32)
    for c, t in enumerate(tones):
        lut[c] = t
    lut[BALL] = (40, 40, 210)
    lut[GUEST] = (62, 48, 44)
    img = lut[lab]
    if (lab == GUEST).any():  # a dark coat, a face and gold lines on it
        ys, xs = np.nonzero(lab == GUEST)
        top, mid = ys.min(), xs[ys < ys.min() + 0.25 * h].mean()
        yy, xx = np.mgrid[:h, :w]
        face = (lab == GUEST) & (yy > top + 0.07 * h) & (yy < top + 0.33 * h)
        img[face] = (95, 125, 178)
        lines = np.zeros((h, w), np.uint8)
        for k in range(5):
            cv2.line(lines, (int(mid - 25 + 9 * k), int(top + 0.08 * h)), (int(mid - 5 + 6 * k), int(top + 0.3 * h)), 1, 1)
        img[(lines > 0) & face] = (90, 170, 225)
    tex = _noise((h, w), 40, seed)[..., None] * rough
    yy, xx = np.mgrid[:h, :w].astype(np.float32)
    light = 1 + 0.18 * np.sin(xx / w * 3 + seed + i * 0.02) * np.cos(yy / h * 2.5 + seed)
    img = (img + tex) * light[..., None]
    img = cv2.GaussianBlur(img, (0, 0), 1.0) + np.random.default_rng(seed * 1000 + i).normal(0, 4, (h, w, 1))
    return np.clip(img, 0, 255).astype(np.uint8)


def _joint_track(labs, bw):
    """One corner of the object's outline followed through the clip."""
    first = joints(labs[0])
    solid = np.argwhere(labs[0] > 0).mean(0)[::-1]
    p = first[int(np.argmax(np.linalg.norm(first - solid, axis=1)))]
    track = []
    for lab in labs:
        j = joints(lab)
        if len(j):
            q = j[int(np.argmin(np.linalg.norm(j - p, axis=1)))]
            if np.linalg.norm(q - p) < bw * 0.6:
                p = q
        track.append(p.copy())
    return track


def broken(kind, labs, bw, unders=None):
    """Answer keys edited the way a model breaks an illusion. Applied over the middle of the clip."""
    out, n = [], len(labs)
    track = _joint_track(labs, bw)
    for i, lab in enumerate(labs):
        lab = lab.copy()
        h, w = lab.shape
        if n * 0.3 <= i < n * 0.7 or kind.startswith("ball"):
            x, y = track[i]
            c = np.argwhere(lab > 0).mean(0)[::-1]
            if kind == "gap":        # the join opens and the background shows
                v = (c - [x, y]) / (np.linalg.norm(c - [x, y]) + 1e-6)
                m = np.zeros((h, w), np.uint8)
                at = np.array([x, y]) + v * bw * 0.3
                cv2.circle(m, tuple(int(a) for a in at), int(bw * 0.33), 1, -1)
                lab[m > 0] = 0
            elif kind == "corner redrawn":  # one face runs over its neighbour: a normal corner
                yy, xx = np.mgrid[:h, :w]
                m = ((xx - x) ** 2 + (yy - y) ** 2 < (0.6 * bw) ** 2) & (lab > 0) & (lab < GUEST)
                v, k = np.unique(lab[m], return_counts=True)
                lab[m] = v[np.argmax(k)]
            elif kind == "bent":     # the shape melts near one corner
                yy, xx = np.mgrid[:h, :w].astype(np.float32)
                g = np.exp(-((xx - x) ** 2 + (yy - y) ** 2) / (2 * (0.9 * bw) ** 2)) * bw * 0.6
                lab = cv2.remap(lab, (xx + g).astype(np.float32), (yy - g).astype(np.float32), cv2.INTER_NEAREST, borderMode=cv2.BORDER_REPLICATE)
            elif kind == "passes behind":  # the beam in front of the person goes behind them
                k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * round(bw * 0.9) + 1,) * 2)
                g = cv2.morphologyEx(np.pad((lab == GUEST).astype(np.uint8), 60, mode="edge"), cv2.MORPH_CLOSE, k)[60:-60, 60:-60]
                lab[g > 0] = GUEST
            elif kind == "passes in front":  # the beam behind the head comes in front of it
                m = (lab == GUEST) & (unders[i] > 0)
                lab[m] = unders[i][m]
            elif kind == "ball stalls":
                lab[lab == BALL] = 3
                lab[labs[0] == BALL] = BALL
        out.append(lab)
    return out


def controls(labs, bw, unders=None):
    ball, guest = (any((l == c).any() for l in labs) for c in (BALL, GUEST))
    todo = [(f"harmless: {k}", labs, k, None) for k in LOOKS]
    todo.append(("harmless: stone, drifting camera", labs, "stone", "drift"))
    todo.append(("harmless: wood, squeezed video", labs, "wood", "codec"))
    for k in ["gap", "corner redrawn", "bent"] + (["ball stalls"] if ball else []) + (["passes behind", "passes in front"] if guest else []):
        for look in ("stone", "wood", "dull clay"):
            todo.append((f"broken: {k}, {look}", broken(k, labs, bw, unders), look, None))
    return todo


def fake_clip(keys, look, extra):
    out = []
    for i, l in enumerate(keys):
        img = paint(l, look, 7, i)
        h, w = l.shape
        if extra == "drift":
            t = i / max(1, len(keys) - 1)
            img = cv2.warpAffine(img, np.float32([[1 + 0.05 * t, 0.01 * t, -9 * t], [0, 1 + 0.04 * t, 7 * t]]), (w, h), borderMode=cv2.BORDER_REFLECT)
        elif extra == "codec":
            img = cv2.imdecode(cv2.imencode(".jpg", cv2.resize(img, (w * 2 // 3, h * 2 // 3)), [1, 35])[1], 1)
        out.append(img)
    return out


# ---------------------------------------------------------------- report

def read_clip(path):
    cap, out = cv2.VideoCapture(path), []
    while True:
        ok, f = cap.read()
        if not ok:
            break
        out.append(f)
    if not out:
        raise SystemExit(f"cannot read {path}")
    return out


def sheet(path, frames, rows, masks, count=6):
    """Frames with the changed places marked, so a person can judge the verdict."""
    at = np.linspace(0, len(rows) - 1, count).round().astype(int)
    at[count // 2] = int(np.argmax([r["reshaped"] for r in rows]))
    tiles = []
    for i in sorted(set(at.tolist())):
        img, wrong, warp = masks[i]
        h, w = wrong.shape
        img = cv2.warpAffine(img, warp, (w, h), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REFLECT)
        line = cv2.findContours(cv2.dilate(wrong, np.ones((3, 3), np.uint8)), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0]
        cv2.drawContours(img, line, -1, (255, 0, 255), 2)
        r = rows[i]
        cv2.putText(img, f"{i} {'ok' if r['pass'] else 'BROKEN'} {r['reshaped']:.2f}", (6, 20), 0, 0.55, (255, 255, 255), 3)
        cv2.putText(img, f"{i} {'ok' if r['pass'] else 'BROKEN'} {r['reshaped']:.2f}", (6, 20), 0, 0.55, (0, 0, 0), 1)
        tiles.append(img)
    cv2.imwrite(path, np.hstack(tiles))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=("score", "controls"))
    ap.add_argument("source")
    ap.add_argument("clip", nargs="?")
    ap.add_argument("--out", default="illusion_report")
    ap.add_argument("--step", type=int, default=2, help="score every Nth source frame")
    ap.add_argument("--guest", metavar="MASKS", help="folder of masks, one per source frame, white where a person or "
                    "sculpture is in front of the object; SOURCE_FRAMES then show the object alone")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    src = read_source(a.source, a.step)
    tones = palette(src)
    people = read_source(a.guest, a.step) if a.guest else [None] * len(src)
    if len(people) != len(src):
        raise SystemExit(f"{len(src)} source frames but {len(people)} masks")
    labs = [shrink(label(f, tones, m)) for f, m in zip(src, people)]
    unders = [shrink(label(f, tones)) for f in src] if a.guest else None
    bw = float(np.median([beam_width(l) for l in labs]))
    if a.mode == "score":
        out, rows, masks = score(read_clip(a.clip), labs, bw, unders)
        stem = os.path.splitext(os.path.basename(a.clip))[0]
        sheet(os.path.join(a.out, stem + ".png"), None, rows, masks)
        json.dump({**out, "per_frame": rows}, open(os.path.join(a.out, stem + ".json"), "w"), indent=1)
        print(json.dumps(out))
        return
    wrong = 0
    for name, keys, look, extra in controls(labs, bw, unders):
        out, rows, masks = score(fake_clip(keys, look, extra), labs, bw, unders)
        want = "holds" if name.startswith("harmless") else "broken"
        wrong += out["verdict"] != want
        sheet(os.path.join(a.out, name.replace(": ", "_").replace(", ", "_").replace(" ", "-") + ".png"), None, rows, masks)
        print(f"{'ok ' if out['verdict'] == want else 'BAD'} {name:40} {json.dumps(out)}", flush=True)
    print(f"{wrong} controls judged wrongly" if wrong else "every control judged correctly")
    sys.exit(bool(wrong))


if __name__ == "__main__":
    main()
