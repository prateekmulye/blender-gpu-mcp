"""Footage work measured against the truth: cut-outs, object tracking, camera tracking past a moving subject.

    BLENDER_PATH=... python3 tests/footage.py target/debug/blender-gpu-mcp [locked moving crossing]

The footage is filmed by the server from scenes whose motion and edges are
known (tests/footage_shots.py). No model runs here: the true mattes stand in
for it, so these numbers are about the tools. bench/cutouts.py measures a real
model. Standard library only.
"""
# proof: {exe}
import json, math, os, shutil, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from footage_shots import Server, film, miss, overlap, png, stand_in, true_pose, truth, wear, write_gray

FRAMES = 24
LENS = {"focal_mm": 35, "sensor_mm": 36}
W, H = 480, 270


def start(shot, frames=FRAMES):
    ws = tempfile.mkdtemp(prefix=f"bgmcp-footage-{shot}-")
    if os.environ.get("FOOTAGE"):  # frames filmed by an earlier run: <folder>/<shot>/
        shutil.copytree(Path(os.environ["FOOTAGE"]) / shot, Path(ws) / shot)
    T = Server(sys.argv[1], ws, "--no-resume")
    s = film(T, shot, (W, H), frames=frames)
    T("reset_scene")
    T("clip_load", path=f"{shot}/f_0001.png", name="Shot")
    T("add_light", kind="sun", name="Sun", energy=3)
    T("render", output="look.png", look="standard", engine="cycles", samples=1, width=16, height=16)  # footage keeps its own colours
    return T, s


def cut(T, shot, **load):
    T("cutout", name="subject", clip="Shot", points=[[0.3, 0.5]])
    stand_in(T, "subject", shot)
    return T("cutout_load", name="subject", **load)


def matrix(T, obj, frame):
    T("set_props", target="scene", props={"frame_current": frame})
    m = T("describe", target=f"objects/{obj}", props=["matrix_world"])["props"]["matrix_world"]["value"]
    return m if isinstance(m[0], list) else [m[i: i + 4] for i in range(0, 16, 4)]


def times(A, B):
    return [[sum(A[i][k] * B[k][j] for k in range(len(B))) for j in range(len(B[0]))] for i in range(len(A))]


def solid(R, p):
    return [[*R[0], p[0]], [*R[1], p[1]], [*R[2], p[2]], [0, 0, 0, 1]]


def undo(M):
    """The inverse of a turn and a shift (any even scale is taken out first)."""
    k = math.sqrt(sum(M[i][0] ** 2 for i in range(3)))
    R = [[M[j][i] / k for j in range(3)] for i in range(3)]
    return solid(R, [-sum(R[i][j] * M[j][3] for j in range(3)) for i in range(3)])


def angle(A, B):
    tr = sum(A[i][j] * B[i][j] for i in range(3) for j in range(3))
    return math.degrees(math.acos(max(-1, min(1, (tr - 1) / 2))))


def camera_at(s, frame):
    """The filming camera. It was aimed once, at the start, and only slides after that."""
    eye, aim = s["camera"][0][1], (0, 4, 0.2)
    back = [a - b for a, b in zip(eye, aim)]
    n = math.hypot(*back)
    z = [v / n for v in back]
    x = [-z[1], z[0], 0]
    n = math.hypot(*x)
    x = [v / n for v in x]
    y = [z[1] * x[2] - z[2] * x[1], z[2] * x[0] - z[0] * x[2], z[0] * x[1] - z[1] * x[0]]
    place = eye
    if len(s["camera"]) > 1:
        (f0, a), (f1, b) = s["camera"]
        place = [p + (q - p) * (frame - f0) / (f1 - f0) for p, q in zip(a, b)]
    return solid([[x[i], y[i], z[i]] for i in range(3)], place)


def alpha(T, prefix, frame):
    w, h, ch, rows = png(T.ws / f"{prefix}{frame:04d}.png")
    assert (w, h, ch) == (W, H, 4), (w, h, ch)
    return [[v / 255 for v in r[3::4]] for r in rows]


def comp(T, prefix, effects, source="render", a=1, b=FRAMES, step=1):
    T("compositor", source=source, effects=effects)
    T("render_animation", frames=prefix, format="png", start=a, end=b, step=step, engine="cycles", samples=1, width=W, height=H)


def follow(T, s, ghost_from, frames):
    """Worst error of the followed object: (share of its distance, degrees). Measured in front of the camera."""
    worst = (0, 0)
    for f in frames:
        seen = times(undo(matrix(T, "Camera", f)), matrix(T, "Ghost", f))
        real = times(undo(camera_at(s, f)), solid(*true_pose(s, f)))
        off = math.dist([seen[i][3] for i in range(3)], [real[i][3] for i in range(3)]) / -real[2][3]
        turn = angle(seen, real)
        worst = max(worst[0], off), max(worst[1], turn)
    return 100 * worst[0], worst[1]


def locked():
    T, s = start("locked")
    # What cannot work is refused, with the way out.
    T.refused("cutout", "say where the subject is", name="subject", clip="Shot")
    T.refused("cutout", "not both", name="subject", clip="Shot", words="crate", points=[[0.3, 0.5]])
    T.refused("cutout", "no movie clip", name="subject", clip="Nope", points=[[0.3, 0.5]])
    T.refused("cutout", "to fix", name="subject", clip="Shot", points=[[0.3, 0.5]], fix=True)
    T.refused("cutout", "box must be", name="subject", clip="Shot", box=[0.6, 0.1, 0.2, 0.9])
    T.refused("cutout", name="../out", clip="Shot", points=[[0.3, 0.5]])
    T.refused("cutout_load", "cutout first", name="subject")
    T.refused("track_features", "is loaded", clip="Shot", inside="subject")
    job = T("cutout", name="subject", clip="Shot", points=[[0.3, 0.5]])
    assert "localcut.py" in job["command"] and job["frames"] == [1, FRAMES], job
    T.refused("cutout", "exists", name="subject", clip="Shot", points=[[0.3, 0.5]])
    T.refused("cutout_load", "no helper is running", name="subject")
    # While the helper works, the answer says so instead of failing.
    helper = T.ws / "cutouts" / "helper.json"
    helper.write_text(json.dumps({"time": time.time(), "doing": "subject: 10 of 24 frames"}))
    assert T("cutout_load", name="subject", wait_s=1)["state"] == "working"
    failed = T.ws / "cutouts" / "subject" / "failed.json"
    failed.write_text(json.dumps({"job": json.loads((failed.parent / "job.json").read_text())["id"], "why": "found nothing"}))
    T.refused("cutout_load", "found nothing", name="subject")
    failed.unlink(), helper.unlink()
    # A matte that changed after the model wrote it is not trusted, and neither is an answer to an older question.
    stand_in(T, "subject", "locked")
    write_gray(T.ws / "cutouts/subject/matte_0005.png", W, H, [bytes(W)] * H)
    T.refused("cutout_load", "changed after", name="subject")
    T.refused("cutout", "avoid only says", name="subject", fix=True, frame=5, avoid=[[0.9, 0.9]])
    fixed = T("cutout", name="subject", fix=True, frame=5, points=[[0.4, 0.5]], avoid=[[0.9, 0.9]])
    assert fixed["hints_on_frames"] == [1, 5], fixed
    T.refused("cutout_load", "no helper is running", name="subject")
    # A frame that lost the subject is named.
    stand_in(T, "subject", "locked", lambda f, rows: [bytes(W)] * H if f == 9 else rows)
    odd = T("cutout_load", name="subject")
    assert odd["look_at"][0] == {"frame": 9, "why": "nothing cut out"} and len(odd["look_at"]) == 1, odd
    stand_in(T, "subject", "locked")
    got = T("cutout_load", name="subject", outline="Roto", key_every=4)
    assert got["look_at"] == [] and (T.ws / "cutouts/subject/check.png").exists(), got
    assert got["outline"]["layers"] == 1 and got["outline"]["keyed_frames"] == 7, got
    # A click on what to leave out also tells the model what was right, and a click elsewhere starts that frame over.
    keep = T.ws / "cutouts" / "subject" / "job.json"
    before, real = keep.read_text(), truth(T, "locked", 12)
    T("cutout", name="subject", fix=True, frame=12, avoid=[[0.9, 0.1]])
    hint = next(p for p in json.loads(keep.read_text())["prompts"] if p["frame"] == 12)
    rows, cols = [y for y in range(H) if max(real[y]) > 0.5], [x for x in range(W) if any(r[x] > 0.5 for r in real)]
    want = [cols[0] / W, 1 - (rows[-1] + 1) / H, (cols[-1] + 1) / W, 1 - rows[0] / H]
    assert all(abs(a - b) < 0.006 for a, b in zip(hint["box"], want)), (hint, want)
    [[u, v]] = hint["keep"]
    assert abs(u - (want[0] + want[2]) / 2) < 0.03 and abs(v - (want[1] + want[3]) / 2) < 0.05, (hint, want)
    T("cutout", name="subject", fix=True, frame=20, points=[[0.05, 0.05]])
    assert "keep" not in next(p for p in json.loads(keep.read_text())["prompts"] if p["frame"] == 20)
    keep.write_text(before)
    # The matte comes out of the compositor as it went in: soft edges keep their softness.
    comp(T, "c/cut_", [{"effect": "cutout", "cutout": "subject"}], {"clip": "Shot"}, 3, 21, 9)
    errs = [miss(alpha(T, "c/cut_", f), truth(T, "locked", f)) for f in (3, 12, 21)]
    print("cutout effect, mean alpha error:", [round(e, 5) for e in errs])
    assert max(errs) < 0.001, errs
    # The outline an artist can edit fits on keyed frames and between them.
    comp(T, "c/roto_", [{"effect": "mask", "mask": "Roto"}], {"clip": "Shot"}, 1, 23, 2)
    fits = {f: overlap(alpha(T, "c/roto_", f), truth(T, "locked", f)) for f in (1, 3, 5, 11, 15, 21, 23)}
    print("outline against truth (overlap):", {f: round(v, 4) for f, v in fits.items()})
    assert min(fits.values()) > 0.97, fits
    # Shapes land where the frame says on a wide picture, circles stay round, and a followed track carries its shape.
    T("set_props", target="scene/render", props={"resolution_x": W, "resolution_y": H})
    T("set_props", target="scene", props={"frame_current": 1})
    T("track_features", clip="Shot", object="Marks", count=12, inside="subject")
    mark = max(T("track_info", clip="Shot", object="Marks")["details"], key=lambda r: r["frames"][1] - r["frames"][0])
    assert mark["frames"] == [1, FRAMES], mark
    T("mask", name="Box", shapes=[{"kind": "rect", "center": [0.25, 0.75], "size": [0.2, 0.3]}])
    T("mask", name="Dot", shapes=[{"kind": "circle", "center": mark["start"], "radius": 0.05, "follow": {"clip": "Shot", "object": "Marks", "track": mark["track"]}}])
    comp(T, "c/box_", [{"effect": "mask", "mask": "Box"}], {"clip": "Shot"}, 1, 1)
    comp(T, "c/dot_", [{"effect": "mask", "mask": "Dot"}], {"clip": "Shot"}, 1, FRAMES, FRAMES - 1)
    for got, want in ((alpha(T, "c/box_", 1), (0.15, 0.35, 0.6, 0.9)),
                      *((alpha(T, "c/dot_", f), (u - 0.05, u + 0.05, v - 0.05 * W / H, v + 0.05 * W / H)) for f, (u, v) in ((1, mark["start"]), (FRAMES, mark["end"])))):
        up = [y for y, r in enumerate(got) if max(r) > 0.5]
        across = [x for x in range(W) if any(r[x] > 0.5 for r in got)]
        found = (across[0] / W, (across[-1] + 1) / W, 1 - (up[-1] + 1) / H, 1 - up[0] / H)
        assert all(abs(a - b) < 0.012 for a, b in zip(found, want)), ("mask in the wrong place", found, want)
    # CG goes between the wall and the subject.
    T("set_camera", location=[0, -5, 0.6], target=[0, 4, 0.2], lens_mm=35)
    T("add_primitive", kind="plane", name="Card", size=40, location=[0, 3, 0], rotation_deg=[90, 0, 0])
    T("node_graph", tree="materials/Green", create=True, clear=True, nodes=[{"name": "Glow", "type": "ShaderNodeEmission", "inputs": {"Color": [0, 1, 0, 1]}}, {"name": "Out", "type": "ShaderNodeOutputMaterial"}],
      links=[{"from": ["Glow", 0], "to": ["Out", 0]}])
    wear(T, "Card", "Green")
    T("compositor", effects=[{"effect": "over_clip", "clip": "Shot"}, {"effect": "in_front", "cutout": "subject"}])
    T("set_props", target="scene", props={"frame_current": 12})
    T("render", output="c/behind_0012.png", engine="cycles", samples=1, denoise=False, width=W, height=H)
    _w, _h, ch, pic = png(T.ws / "c/behind_0012.png")
    _w, _h, fch, foot = png(T.ws / "locked/f_0012.png")
    real = truth(T, "locked", 12)
    on = [abs(pic[y][x * ch + k] - foot[y][x * fch + k]) for y in range(H) for x in range(W) if real[y][x] > 0.999 for k in range(3)]
    off = [abs(pic[y][x * ch + k] - (0, 255, 0)[k]) for y in range(H) for x in range(W) if real[y][x] < 0.001 for k in range(3)]
    print(f"CG behind the subject: subject differs by {max(on)} of 255 at most, CG by {max(off)}")
    assert len(on) > 5000 and max(on) <= 2 and max(off) <= 2, (len(on), max(on), max(off))
    T.refused("compositor", "is loaded", effects=[{"effect": "in_front", "cutout": "nope"}])
    T("compositor", effects=[])
    T("delete_object", name="Card")
    # Follow the crate: where it is and how it turns, against the keyframes it was filmed with.
    T.refused("solve_object", "no tracked object", clip="Shot", object="Crate", **LENS)
    T("track_features", clip="Shot", object="Few", count=4, inside="subject")
    T.refused("solve_object", "at least 8 tracks", clip="Shot", object="Few", **LENS)
    tr = T("track_features", clip="Shot", object="Crate", count=60, inside="subject", refill=True, pattern_size=15, search_size=51)
    info = T("track_info", clip="Shot", object="Crate")
    assert info["tracks"] == tr["tracks"] and "Crate" in info["objects"] and T("track_info", clip="Shot")["tracks"] == 0, info
    T.refused("solve_object", "give focal_mm", clip="Shot", object="Crate")
    T.refused("solve_object", "not both", clip="Shot", object="Crate", distance_m=5, size={"tracks": ["a", "b"], "meters": 1}, **LENS)
    T.refused("solve_object", "no track", clip="Shot", object="Crate", size={"tracks": ["a", "b"], "meters": 1}, **LENS)
    R, p = true_pose(s, 1)
    T("add_primitive", kind="cube", name="Ghost", size=1.3, location=p, rotation_deg=list(s["keys"][0][2]))
    near = times(undo(camera_at(s, 1)), solid(R, p))
    got = T("solve_object", clip="Shot", object="Crate", attach=["Ghost"], distance_m=-near[2][3] - 0.55, **LENS)
    off, turn = follow(T, s, p, range(1, FRAMES + 1, 3))
    print(f"locked camera: {got['tracks_used']} points, miss {got['fit_px']} px; worst place error {off:.2f}% of the distance, worst turning error {turn:.2f} deg")
    assert got["fit_px"] < 0.3 and off < 2 and turn < 1.5 and got["keys"] == FRAMES, (got, off, turn)
    T.refused("solve_object", "exists", clip="Shot", object="Crate", **LENS)
    # A known length sets the scale as well as a known distance does.
    a, b = (t for t in [r["track"] for r in info["details"] if r["track"] not in got["dropped"]][:2])
    again = T("solve_object", clip="Shot", object="Crate", empty="Second", size={"tracks": [a, b], "meters": 0.5}, **LENS)
    twice = T("solve_object", clip="Shot", object="Crate", empty="Third", size={"tracks": [a, b], "meters": 1.0}, **LENS)
    assert abs(twice["size_m"] / again["size_m"] - 2) < 0.01, (again, twice)
    emp = T("track_to_empty", clip="Shot", object="Crate", track=a, distance=5)
    assert emp["keys"] >= 6, emp
    T("clean_tracks", clip="Shot", object="Crate", min_frames=8)
    T.close()


def moving():
    T, s = start("moving")
    cut(T, "moving")
    # The camera is solved from the background only: the crate's own motion is kept out by its cut-out.
    T("track_features", clip="Shot", count=110, outside="subject", refill=True)
    cam = T("solve_camera", clip="Shot", **LENS)
    assert cam["solve_error_px"] < 0.8 and cam["cameras"] == FRAMES, cam
    # Real scale: how far the camera travelled is known.
    a, b = matrix(T, "Camera", 1), matrix(T, "Camera", FRAMES)
    solved = math.dist([a[i][3] for i in range(3)], [b[i][3] for i in range(3)])
    real = math.dist(s["camera"][0][1], s["camera"][1][1])
    T("track_features", clip="Shot", object="Crate", count=60, inside="subject", refill=True, pattern_size=15, search_size=51)
    R, p = true_pose(s, 1)
    in_view = times(undo(camera_at(s, 1)), solid(R, p))
    k = solved / real  # scene units for each real meter
    small = [[*r[:3], r[3] * k] for r in in_view[:3]] + [[0, 0, 0, 1]]
    here = matrix(T, "Camera", 1)
    n = math.sqrt(sum(here[i][0] ** 2 for i in range(3)))
    put = times([[*(v / n for v in r[:3]), r[3]] for r in here[:3]] + [[0, 0, 0, 1]], small)
    T("add_primitive", kind="cube", name="Ghost", size=0.2)
    T("set_props", target="objects/Ghost", props={"matrix_world": put})
    assert abs(matrix(T, "Ghost", 1)[0][3] - put[0][3]) < 1e-3, put  # rows go in as rows
    got = T("solve_object", clip="Shot", object="Crate", attach=["Ghost"], distance_m=(-in_view[2][3] - 0.55) * k)
    # The turning and the path in the scene, with the camera's own motion taken away.
    first, far, turn, path = matrix(T, "Ghost", 1), 0, 0, 0
    for f in range(1, FRAMES + 1, 4):
        now, (Q, q) = matrix(T, "Ghost", f), true_pose(s, f)
        spun, wanted = angle(now, first), angle(Q, R)
        turn = max(turn, abs(spun - wanted))
        gone, should = math.dist([now[i][3] for i in range(3)], [first[i][3] for i in range(3)]) / k, math.dist(q, p)
        path = max(path, abs(gone - should))
    print(f"moving camera: camera miss {cam['solve_error_px']} px, object miss {got['fit_px']} px; worst turning error {turn:.2f} deg, worst path error {path:.3f} m of {math.dist(true_pose(s, FRAMES)[1], p):.2f} m")
    assert got["fit_px"] < 0.5 and turn < 2 and path < 0.15, (got, turn, path)
    T.refused("solve_object", "already solved", clip="Shot", object="Crate", empty="X", focal_mm=35)
    T.close()


def crossing():
    T, s = start("crossing", 40)
    got = cut(T, "crossing", outline="Roto", outline_points=96)
    assert got["outline"]["layers"] >= 2, got  # the pole cuts the head in two
    comp(T, "c/roto_", [{"effect": "mask", "mask": "Roto"}], {"clip": "Shot"}, 1, 40, 3)
    fits = {f: overlap(alpha(T, "c/roto_", f), truth(T, "crossing", f)) for f in range(1, 41, 3)}
    print("outline behind a pole (overlap):", {f: round(v, 3) for f, v in fits.items()})
    assert min(fits.values()) > 0.98, fits
    # Points let go at the pole instead of sticking to it, so the head is followed from where it comes out.
    T("track_features", clip="Shot", object="Head", count=80, inside="subject", refill=True, pattern_size=15, search_size=61)
    sol = T("solve_object", clip="Shot", object="Head", distance_m=6, **LENS)
    a, b = sol["frames"]
    real = angle(true_pose(s, a)[0], true_pose(s, b)[0])
    print(f"head behind a pole, motion blur: frames {a} to {b}, {sol['tracks_used']} points, miss {sol['fit_px']} px, turned {sol['turned_deg']} deg (really {real:.1f})")
    assert b - a >= 14 and sol["fit_px"] < 0.6 and abs(sol["turned_deg"] - real) < 4, (sol, real)
    assert any("have no solve" in w for w in sol["warnings"]), sol  # and it says which part it could not follow
    T.close()


for part in sys.argv[2:] or ("locked", "moving", "crossing"):
    {"locked": locked, "moving": moving, "crossing": crossing}[part]()
print("footage: all checks passed")
