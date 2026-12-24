"""How close is the generated walk to recorded people?

The recordings are not in this repository. To repeat the comparison:

1. Open https://data.mendeley.com/datasets/svx74xcrjr/3 and choose "Download all
   files" (717 MB). It is "A public dataset of overground walking kinetics and
   full-body kinematics in healthy adult individuals", CC BY 4.0.
2. Unpack that archive into an empty folder. Leave Gait_rawdata_c3d.zip zipped.
3. Run (about a minute on four cores):
     blender -b --factory-startup --python-exit-code 1 -P tests/recorded_walk.py -- FOLDER
   Add --group tune for the people the walk was tuned on, or --json FILE to keep
   the numbers. It fails if the walk is further from people than LIMITS allows.

Every person gives one average stride. A walk is then made for the same leg
length and speed, and measured in Blender with the same formulas. The score of a
joint is the walk's rms distance from a person divided by the median distance of
the other people from that person: 1 means as close as another person is.

People with odd numbers were used to tune the walk; the default group is the
even ones. Numpy and bpy only; nothing is written next to the recordings."""
import argparse
import io
import json
import os
import struct
import sys
import zipfile
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
K = 100  # samples per stride
FPS = 60
# Highest score that passes, by joint (both sides averaged)
LIMITS = {"hip": 1.25, "knee": 1.45, "ankle": 1.5, "shoulder": 1.1, "elbow": 1.25, "hips_yaw": 1.1, "hips_roll": 1.1,
          "chest_yaw": 1.1, "chest_roll": 1.2, "head_yaw": 1.1, "head_roll": 1.1}
TYPOS = {"R THIGH  1": "R THIGH 1", "R WIRST LAT": "R WRIST LAT", "R WRITS MED": "R WRIST MED", "L WIRST MED": "L WRIST MED"}
# de Leva 1996: share of mass, from, to, and how far along the center lies
MASS = {"head": (.0694, "head", None, .5), "chest": (.1596, "chest", "neck", .5), "belly": (.1633, "spine", "chest", .5),
        "pelvis": (.1117, "hips", None, 0)}
for _s in "LR":
    MASS.update({f"ua{_s}": (.0271, f"upper_arm.{_s}", f"lower_arm.{_s}", .5772), f"la{_s}": (.0162, f"lower_arm.{_s}", f"hand.{_s}", .4574),
                 f"h{_s}": (.0061, f"hand.{_s}", None, .5), f"ul{_s}": (.1416, f"upper_leg.{_s}", f"lower_leg.{_s}", .4095),
                 f"ll{_s}": (.0433, f"lower_leg.{_s}", f"foot.{_s}", .4459), f"f{_s}": (.0137, f"foot.{_s}", f"toe.{_s}", .5)})


# ------------------------------------------------------------- reading the recordings

def read_c3d(b):
    """Markers in meters by name (nan where unseen), frames a second, and the push of the two force plates in newtons."""
    head = b[0]
    if b[1] != 0x50 or b[(head - 1) * 512 + 3] != 84:
        raise ValueError("not a C3D file with Intel numbers")
    count, analog, first, last = struct.unpack("<4H", b[2:10])
    scale, = struct.unpack("<f", b[12:16])
    start, per_frame = struct.unpack("<2H", b[16:20])
    fps, = struct.unpack("<f", b[20:24])
    p, groups, found = (head - 1) * 512 + 4, {}, {}
    while True:
        size, group = struct.unpack("<bb", b[p:p + 2])
        size = abs(size)
        if size == 0:
            break
        name, q = b[p + 2:p + 2 + size].decode("latin1").upper(), p + 2 + size
        skip, = struct.unpack("<h", b[q:q + 2])
        if group < 0:
            groups[-group] = name
        else:
            kind, dims = struct.unpack("<b", b[q + 2:q + 3])[0], list(b[q + 4:q + 4 + b[q + 3]])
            at, n = q + 4 + len(dims), int(np.prod(dims)) if dims else 1
            raw = b[at:at + n * abs(kind)]
            if kind == -1:
                w = dims[0] if dims else 1
                value = [raw[i * w:(i + 1) * w].decode("latin1").strip() for i in range(n // max(w, 1))]
            else:
                value = np.frombuffer(raw, {1: "i1", 2: "<i2", 4: "<f4"}[kind])
            found[(group, name)] = value
        if skip == 0:
            break
        p = q + skip
    par = {(groups.get(g), n): v for (g, n), v in found.items()}
    frames, real = last - first + 1, scale < 0
    width = 4 * count + analog
    a = np.frombuffer(b, "<f4" if real else "<i2", frames * width, (start - 1) * 512).reshape(frames, width)
    x = a[:, :4 * count].reshape(frames, count, 4).astype(float)
    unseen = (x[..., 3] < 0) | (np.abs(x[..., :3]).sum(-1) == 0)
    x = x[..., :3] * (1 if real else scale)
    x[unseen] = np.nan
    if "mm" in "".join(par.get(("POINT", "UNITS"), [])):
        x = x / 1000
    lines = analog // per_frame
    volts = a[:, 4 * count:].reshape(-1, lines) * np.array(par[("ANALOG", "SCALE")][:lines]) * par[("ANALOG", "GEN_SCALE")][0]
    push = np.abs(np.stack([volts[:, 4:8].sum(1), volts[:, 12:16].sum(1)], 1))[::per_frame]
    return {TYPOS.get(n, n): x[:, i] for i, n in enumerate(par[("POINT", "LABELS")][:count])}, fps, push


def fill(x, fps):
    """Bridge gaps of up to 80 ms; give up on a marker with longer ones."""
    seen = ~np.isnan(x[:, 0])
    gap = worst = 0
    for s in seen:
        gap = 0 if s else gap + 1
        worst = max(worst, gap)
    if seen.mean() < 0.9 or worst > 0.08 * fps:
        return None
    t = np.arange(len(x))
    return np.stack([np.interp(t, t[seen], x[seen, i]) for i in range(3)], -1)


def smooth(x, fps, cut=8.0):
    """Butterworth low-pass, forward and back so that nothing shifts in time."""
    c = 1 / np.tan(np.pi * cut / 0.802 / fps)
    k = np.sqrt(2) * c
    d = 1 + k + c * c
    b, a = np.array([1, 2, 1]) / d, np.array([2 * (1 - c * c), 1 - k + c * c]) / d

    def once(y):
        z = np.empty_like(y)
        z[:2] = y[:2]
        for i in range(2, len(y)):
            z[i] = b[0] * y[i] + b[1] * y[i - 1] + b[2] * y[i - 2] - a[0] * z[i - 1] - a[1] * z[i - 2]
        return z
    n = 40
    y = np.concatenate([2 * x[0] - x[n:0:-1], x, 2 * x[-1] - x[-2:-n - 2:-1]])
    return once(once(y)[::-1])[::-1][n:-n]


# ------------------------------------------------------------- from markers to joints

def facing(d):
    """The turn that makes direction d point along -Y."""
    a = -np.pi / 2 - np.arctan2(d[1], d[0])
    c, s = np.cos(a), np.sin(a)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


def mirror(M):
    swap = {"L": "R", "R": "L"}
    return {(swap[n[0]] + n[1:] if n[:2] in ("L ", "R ") else n): v * [-1, 1, 1] for n, v in M.items()}


def fit(rest, seen):
    """Turns and shifts that carry rest markers (m, 3) onto seen ones (frames, m, 3)."""
    a, b = rest.mean(0), seen.mean(1)
    U, _, Vt = np.linalg.svd(np.einsum("mi,fmj->fij", rest - a, seen - b[:, None]))
    d = np.sign(np.linalg.det(np.einsum("fji,fkj->fik", Vt, U)))
    Vt = Vt.copy()
    Vt[:, 2] *= d[:, None]
    R = np.einsum("fji,fkj->fik", Vt, U)
    return R, b - np.einsum("fij,j->fi", R, a)


def joints(M, S):
    """Joint places P, bone ends T and turns R from markers M, given the standing markers S."""
    def part(*names):
        names = [n for n in names if n in M and n in S]
        if len(names) < 3:
            raise KeyError(names)
        return fit(np.array([S[n] for n in names]), np.stack([M[n] for n in names], 1))
    on = lambda T, p: np.einsum("fij,j->fi", T[0], p) + T[1]
    mid = lambda X, a, b: (X[a] + X[b]) / 2
    pelvis, chest = part("R ILIAC", "SACRUM", "L ILIAC"), part("C7", "R BACK", "L BACK", "STERNUM")
    head = part("HEAD ANT", "R HEAD", "L HEAD")
    P, R, T = {}, {"hips": pelvis[0], "chest": chest[0], "head": head[0]}, {}
    gl, gr = S["L GTROCH"], S["R GTROCH"]
    for s, a, b in (("L", gl, gr), ("R", gr, gl)):
        thigh, shank = (part(*[f"{s} {n} {i}" for i in (1, 2, 3, 4)]) for n in ("THIGH", "SHANK"))
        foot = part(f"{s} HEEL", f"{s} FOOT LAT", f"{s} FOOT MED")
        knee = mid(S, f"{s} KNEE LAT", f"{s} KNEE MED")
        P[f"upper_leg.{s}"] = on(pelvis, a + 0.25 * (b - a))
        P[f"lower_leg.{s}"] = (on(thigh, knee) + on(shank, knee)) / 2
        P[f"foot.{s}"] = on(shank, mid(S, f"{s} ANKLE LAT", f"{s} ANKLE MED"))
        P[f"toe.{s}"], P[f"heel.{s}"], R[f"foot.{s}"] = mid(M, f"{s} FOOT LAT", f"{s} FOOT MED"), M[f"{s} HEEL"], foot[0]
        P[f"upper_arm.{s}"] = on(chest, S[f"{s} ACROMION"] - [0, 0, 0.04])
        P[f"lower_arm.{s}"], P[f"hand.{s}"] = mid(M, f"{s} ELBOW LAT", f"{s} ELBOW MED"), mid(M, f"{s} WRIST LAT", f"{s} WRIST MED")
        T[f"hand.{s}"] = M[f"{s} HAND"] + (M[f"{s} HAND"] - P[f"hand.{s}"]) * 0.5
    P["hips"] = T["hips"] = on(pelvis, (gl + gr) / 2 + [0, 0, 0.02])
    P["neck"] = P["head"] = on(chest, S["C7"] + [0, -0.05, 0])
    P["spine"], P["chest"] = (P["hips"] + k * (P["neck"] - P["hips"]) for k in (0.25, 0.55))
    T["head"] = on(head, np.mean([S[n] for n in ("HEAD ANT", "R HEAD", "L HEAD")], 0) + [0, 0, 0.06])
    return P, T, R


def center(P, T):
    total = sum(m for m, *_ in MASS.values())
    return sum(m * (P[a] + k * ((P[b] if b else T[a]) - P[a])) for m, a, b, k in MASS.values()) / total


# ------------------------------------------------------------- the same angles for people and for the walk

def measures(P, T, R):
    pitch = lambda v: np.degrees(np.arctan2(-v[..., 1], -v[..., 2]))
    unit = lambda v: v / np.linalg.norm(v, axis=-1, keepdims=True)
    yaw = lambda m: np.degrees(np.arctan2(m[..., 1, 0], m[..., 0, 0]))
    roll = lambda m: np.degrees(np.arctan2(m[..., 2, 0], np.hypot(m[..., 0, 0], m[..., 1, 0])))
    a = np.radians(yaw(R["hips"]))
    c, z, o = np.cos(a), np.sin(a), 0 * a
    level = np.stack([np.stack([c, z, o], -1), np.stack([-z, c, o], -1), np.stack([o, o, o + 1], -1)], 1)
    p, untip, out = {n: np.einsum("fij,fj->fi", level, v) for n, v in P.items()}, np.swapaxes(level @ R["hips"], -1, -2), {}
    for s in "LR":
        thigh, shank = p[f"lower_leg.{s}"] - p[f"upper_leg.{s}"], p[f"foot.{s}"] - p[f"lower_leg.{s}"]
        f = level @ R[f"foot.{s}"]
        upper, lower = p[f"lower_arm.{s}"] - p[f"upper_arm.{s}"], p[f"hand.{s}"] - p[f"lower_arm.{s}"]
        out[f"hip.{s}"] = pitch(np.einsum("fij,fj->fi", untip, thigh))
        out[f"knee.{s}"] = pitch(thigh) - pitch(shank)
        out[f"ankle.{s}"] = -np.degrees(np.arctan2(f[..., 2, 1], f[..., 1, 1])) - pitch(shank)
        out[f"shoulder.{s}"] = pitch(np.einsum("fji,fj->fi", level @ R["chest"], upper))
        out[f"elbow.{s}"] = np.degrees(np.arccos(np.clip((unit(upper) * unit(lower)).sum(-1), -1, 1)))
    for n in ("hips", "chest", "head"):
        out[f"{n}_yaw"], out[f"{n}_roll"] = yaw(R[n]), roll(R[n])
    com = center(P, T)
    out["body rise"] = 100 * (com[:, 2] - com[:, 2].mean())
    out["ankle height"] = 100 * P["foot.L"][:, 2]
    return out


def person(job):
    """One average stride of one person, or None and the reason."""
    path, sid, mass = job
    with zipfile.ZipFile(path) as z:
        names = sorted(n for n in z.namelist() if os.path.basename(n).startswith(f"S{sid:02d}_") and n.lower().endswith(".c3d"))
        takes = {n: read_c3d(z.read(n)) for n in names}
    rest = None
    for n, (M, _, _) in takes.items():
        if "tatic" in n:
            S = {k: np.nanmean(v, 0) for k, v in M.items() if not np.isnan(v).all()}
            if all(k in S for k in ("R KNEE LAT", "L KNEE LAT", "L ANKLE MED", "R ANKLE MED")):
                rest = S
                break
    if rest is None:
        return sid, None, "no complete standing trial"
    side = rest["L ILIAC"] - rest["R ILIAC"]
    Q = facing([side[1], -side[0]])
    rest, rows, pushes = {n: Q @ v for n, v in rest.items()}, [], []
    P, _, _ = joints({n: np.stack([v] * 2) for n, v in rest.items()}, rest)
    far = lambda a, b: np.linalg.norm(P[a] - P[b], axis=-1)[0]
    leg = np.mean([far(f"upper_leg.{s}", f"lower_leg.{s}") + far(f"lower_leg.{s}", f"foot.{s}") for s in "LR"])
    for n, (M, fps, push) in takes.items():
        if "ait" not in n:
            continue
        for x in push.T:  # whole steps on one plate
            on = x > 20
            if on.any():
                a, b = int(np.argmax(on)), len(on) - int(np.argmax(on[::-1]))
                if a >= 15 and b <= len(on) - 15 and 0.4 < (b - a) / fps < 1.1 and 0.8 < x.max() / (mass * 9.81) < 1.7:
                    pushes.append(np.interp(np.linspace(a, b, 50), np.arange(len(x)), x) / (mass * 9.81))
        M = {k: smooth(v, fps) for k, v in ((k, fill(v, fps)) for k, v in M.items()) if v is not None}
        if "SACRUM" not in M:
            continue
        Q = facing(M["SACRUM"][-1] - M["SACRUM"][0])
        M = {k: v @ Q.T for k, v in M.items()}
        for A, B in ((M, rest), (mirror(M), mirror(rest))):  # each side takes its turn as the left
            try:
                P, T, R = joints(A, B)
            except KeyError:
                continue
            peaks = lambda x: [i for i in range(12, len(x) - 12) if x[i] == x[i - 12:i + 13].max() and x[i] > 0.1]
            # the force plates put touch-down 24 ms after the heel is furthest ahead, toe-off 28 ms before the toe is furthest back
            hits = [h + int(round(0.024 * fps)) for h in peaks(-(P["heel.L"] - A["SACRUM"])[:, 1])]
            offs = [h - int(round(0.028 * fps)) for h in peaks((P["toe.L"] - A["SACRUM"])[:, 1])]
            got, com = measures(P, T, R), center(P, T)
            for a, b in zip(hits, hits[1:]):
                if b >= len(com) or not 0.7 < (b - a) / fps < 1.7:
                    continue
                g = np.linspace(a, b, K + 1)[:-1]
                row = {k: np.interp(g, np.arange(len(v)), v) for k, v in got.items()}
                row["body rise"] = row["body rise"] - row["body rise"].mean()
                off = [i for i in offs if a < i < b]
                row["seconds"], row["speed"] = (b - a) / fps, (com[a] - com[b])[1] / (b - a) * fps
                row["stance"] = (off[0] - a) / (b - a) if off else np.nan
                rows.append(row)
    if not rows:
        return sid, None, "no complete stride"
    usual = np.median([r["speed"] for r in rows])
    rows = [r for r in rows if abs(r["speed"] - usual) < 0.1 * usual]
    mean = {k: np.nanmean([r[k] for r in rows], 0) for k in rows[0]}
    return sid, {**mean, "leg": leg, "push": np.mean(pushes, 0) if pushes else None}, len(rows)


# ------------------------------------------------------------- the generated walk

def walk(leg, speed):
    import bpy
    import human_reference as hr
    from gpu_mcp_bridge import ops
    ops.OPS["biped_new"](dict(name="Walker", height=leg / 0.4802, face=False, body=False, fingers=False))
    rig = bpy.data.objects["Walker"]
    c = ops.OPS["gait_cycle"](dict(armature="Walker", style="walk", speed=speed))
    n = c["cycle_frames"]
    P, T, R = hr.record(rig, range(1, n + 1))
    got = measures(P, T, R)
    lift = hr.wrap2(hr.center(P, T), 1 / FPS)[:, 2] / hr.G + 1
    bpy.data.objects.remove(rig)
    row = {k: np.interp(np.arange(K) / K * n, np.arange(n + 1), np.append(v, v[0])) for k, v in got.items()}
    return {**row, "seconds": n / FPS, "stance": c["planted_share"], "peak": lift.max(), "dip": lift.min()}


def main():
    args = argparse.ArgumentParser()
    args.add_argument("folder")
    args.add_argument("--group", choices=("check", "tune"), default="check")
    args.add_argument("--json")
    a = args.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:])
    where = {n: os.path.join(d, n) for d, _, names in os.walk(a.folder) for n in names}
    missing = [n for n in ("Gait_rawdata_c3d.zip", "Gait_subject_info.csv") if n not in where]
    if missing:
        sys.exit(f"{', '.join(missing)} not found in {a.folder}; see the steps at the top of this file")
    with io.open(where["Gait_subject_info.csv"], encoding="latin1") as f:
        info = {int(r[0][1:]): float(r[3]) for r in (line.strip().split(";") for line in f.readlines()[1:]) if len(r) > 3}
    jobs = [(where["Gait_rawdata_c3d.zip"], sid, kg) for sid, kg in info.items() if sid % 2 == (a.group == "tune")]
    with ProcessPoolExecutor(min(os.cpu_count() or 1, 4), mp_context=get_context("fork")) as pool:
        results = list(pool.map(person, jobs))
    for sid, got, why in results:
        if got is None:
            print(f"left out person {sid}: {why}")
    people = [got for _, got, _ in results if got is not None]

    sys.path[:0] = [os.path.join(HERE, "..", "addon"), HERE]
    import bpy
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.scene.render.fps = FPS
    walks = [walk(p["leg"], float(p["speed"])) for p in people]

    n, rms = len(people), lambda x, y: float(np.sqrt(np.mean((x - y) ** 2)))
    report = {"group": a.group, "people": n, "scores": {}, "range": {}}
    parts = {}
    for k in walks[0]:
        if np.ndim(walks[0][k]) == 1:
            parts.setdefault(k[:-2] if k[-2:] in (".L", ".R") else k, []).append(k)
    print(f"\n{n} people, group '{a.group}', {np.mean([p['speed'] for p in people]):.2f} m/s on average")
    print(f"{'':14}{'score':>6}  {'people':>7} {'walk':>7}   (range over a stride; degrees or cm)")
    for part, keys in parts.items():
        scores = []
        for k in keys:
            others = [np.median([rms(p[k], q[k]) for q in people if q is not p]) for p in people]
            scores.append(np.median([rms(w[k], p[k]) for w, p in zip(walks, people)]) / np.median(others))
        span = [float(np.mean([np.ptp(x[k]) for x in xs for k in keys])) for xs in (people, walks)]
        report["scores"][part], report["range"][part] = round(float(np.mean(scores)), 2), [round(x, 1) for x in span]
        print(f"{part:14}{np.mean(scores):6.2f}  {span[0]:7.1f} {span[1]:7.1f}")
    for k, unit in (("seconds", "s per stride"), ("stance", "of the stride on the ground")):
        both = [float(np.nanmean([x[k] for x in xs])) for xs in (people, walks)]
        report[k] = [round(x, 3) for x in both]
        print(f"{unit}: people {both[0]:.3f}, walk {both[1]:.3f}")
    pushes = [p["push"] for p in people if p["push"] is not None]
    feet = [np.mean([f(x) for x in pushes]) for f in (lambda x: x[:22].max(), lambda x: x[15:35].min(), lambda x: x[28:].max())]
    report["force"] = {"one foot, people": [round(float(x), 2) for x in feet],
                       "both feet, walk": [round(float(np.mean([w[k] for w in walks])), 2) for k in ("dip", "peak")]}
    print(f"push of one foot, people ({len(pushes)}): {feet[0]:.2f}, then {feet[1]:.2f}, then {feet[2]:.2f} body weights")
    print("push of both feet, walk: from {:.2f} to {:.2f} body weights".format(*report["force"]["both feet, walk"]))
    if a.json:
        with open(a.json, "w") as f:
            json.dump(report, f, indent=1)
            f.write("\n")
    over = {k: v for k, v in report["scores"].items() if v > LIMITS.get(k, np.inf)}
    if over:
        sys.exit(f"further from people than allowed: {over}")
    print("RECORDED WALK OK")


if __name__ == "__main__":
    main()
