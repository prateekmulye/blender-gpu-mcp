"""Does the camera solve work on real filmed footage? Four handheld shots, against motion capture.

    pip install numpy mcap
    BLENDER_PATH=... python3 tests/real_footage.py target/debug/blender-gpu-mcp [DOWNLOADS]

The footage is the TUM RGB-D benchmark (Sturm et al., "A Benchmark for the Evaluation of RGB-D SLAM
Systems", IROS 2012, CC BY 4.0), in the copy at huggingface.co/datasets/Voxel51/TUM-RGBD. A Kinect was
carried through a room at 640x480, with rolling shutter and motion blur, while eight cameras measured
where it was. The first run downloads three recordings, 450 MB, and checks their SHA-256. Needs ffmpeg.

Each shot is 90 frames in a row. The first two were used while improving the solver. The last two were
picked afterwards, solved once with the same settings, and are reported as they came out. One of them, a
shiny cabinet on a bare floor, has too little to track and fails: it stays in, and the tool has to say so.

A solve has no size of its own, so its path is turned, moved and scaled onto the measured one first, as
the benchmark's own tool does. Pixel error alone can be made small by dropping tracks. The path can't.
"""
# proof: {exe}
import bisect, hashlib, json, os, shutil, struct, subprocess, sys, tempfile, urllib.request
from pathlib import Path

import numpy as np
from mcap.reader import make_reader

sys.path.insert(0, str(Path(__file__).resolve().parent))
from footage_shots import Server

SOURCE = "https://huggingface.co/datasets/Voxel51/TUM-RGBD/resolve/f21e73c5bf0d91fc66f3c5759c9d438e52ab24a6/data/freiburg3/"
FILES = {"fr3_structure_texture_far": "244dda8c764600678f4c07712798e6e933ccdf4ba1bc3c457c61ffae998f1541",
         "fr3_long_office_household": "fa4db15fad089f727fbc5973e471b07fec8f576a9595490b09f1d106169a7e99",
         "fr3_cabinet": "76be0dc964c05315310b2cfe22863411dc8b9c7478e350e54723cb41889c57a0"}
SHOTS = [("poster corner", "fr3_structure_texture_far", 10), ("office desk", "fr3_long_office_household", 10),
         ("office chair", "fr3_long_office_household", 40), ("bare floor", "fr3_cabinet", 10)]  # name, recording, seconds in
FRAMES = 90
FOCAL, CENTER = 535.4, (320.1, 247.6)  # pixels, published with the benchmark
store = Path(sys.argv[2] if len(sys.argv) > 2 else os.environ.get("REAL_FOOTAGE") or Path.home() / ".cache" / "blender-gpu-mcp-tests")


def recording(name):
    path = store / f"{name}.mcap"
    if not path.exists():
        store.mkdir(parents=True, exist_ok=True)
        print("downloading", name, flush=True)
        part = path.with_suffix(".part")
        with urllib.request.urlopen(f"{SOURCE}{name}.fo.mcap", timeout=60) as r, open(part, "wb") as f:
            shutil.copyfileobj(r, f)
        part.replace(path)
    with open(path, "rb") as f:
        assert hashlib.file_digest(f, "sha256").hexdigest() == FILES[name], f"{path} is not the published file; delete it"
    return path


def fields(b):
    """Field number -> value of one protobuf message (the last one of each)."""
    out, i = {}, 0

    def varint():
        nonlocal i
        v = shift = 0
        while True:
            c = b[i]
            i += 1
            v |= (c & 127) << shift
            shift += 7
            if c < 128:
                return v

    while i < len(b):
        key = varint()
        kind = key & 7
        if kind == 0:
            out[key >> 3] = varint()
            continue
        n = {1: 8, 5: 4}.get(kind) or varint()
        out[key >> 3] = struct.unpack("<d", b[i:i + 8])[0] if kind == 1 else b[i:i + n]
        i += n
    return out


def shot(name, seconds, folder):
    """Writes the shot's frames and returns where the camera was on each, in meters."""
    video, times, path = [], [], []
    with open(recording(name), "rb") as f:
        for _, channel, m in make_reader(f).iter_messages(topics=["/rgb", "/ground-truth"]):
            d = fields(m.data)
            if channel.topic == "/rgb":
                video.append(d[3])
                times.append(m.log_time)
            else:
                at = fields(fields(d[3])[1])
                path.append((m.log_time, [at.get(k, 0.0) for k in (1, 2, 3)]))
    first = bisect.bisect_left(times, times[0] + seconds * 10**9)
    folder.mkdir()
    (folder / "all.h264").write_bytes(b"".join(video))
    subprocess.run(["ffmpeg", "-v", "fatal", "-i", folder / "all.h264", "-vf", f"select=between(n\\,{first}\\,{first + FRAMES - 1})",
                    "-fps_mode", "passthrough", folder / "f_%04d.png"], check=True)
    (folder / "all.h264").unlink()
    assert len(list(folder.glob("f_*.png"))) == FRAMES
    clock = [t for t, _ in path]
    return np.array([[np.interp(t, clock, [p[k] for _, p in path]) for k in range(3)] for t in times[first:first + FRAMES]])


def path_error(solved, real):
    """How far each solved place is from the real one, in meters, after the best turn, shift and scale (Umeyama 1991)."""
    a, b = solved - solved.mean(0), real - real.mean(0)
    u, s, v = np.linalg.svd(b.T @ a)
    keep = np.diag([1, 1, np.sign(np.linalg.det(u @ v))])
    scale = np.trace(np.diag(s) @ keep) / (a ** 2).sum()
    return np.linalg.norm(b - scale * a @ (u @ keep @ v).T, axis=1)


ws = Path(tempfile.mkdtemp(prefix="bgmcp-real-footage-"))
results = {}
for i, (name, source, seconds) in enumerate(SHOTS):
    real = shot(source, seconds, ws / f"shot{i}")
    T = Server(sys.argv[1], ws, "--no-resume")
    T("clip_load", path=f"shot{i}/f_0001.png", name="Shot")
    T("set_props", target="movieclips/Shot/tracking/camera", props={"principal_point_pixels": [CENTER[0] + 0.5, 480 - CENTER[1] - 0.5]})
    found = T("track_features", clip="Shot", count=150, refill=True)
    got = T("solve_camera", clip="Shot", focal_mm=FOCAL / 640 * 36, sensor_mm=36, max_track_error_px=2)
    place = []
    for f in range(1, FRAMES + 1):
        T("set_props", target="scene", props={"frame_current": f})
        m = np.array(T("describe", target="objects/Camera", props=["matrix_world"])["props"]["matrix_world"]["value"]).reshape(4, 4)
        place.append(m[:3, 3])
    T.close()
    off = path_error(np.array(place), real)
    travel = np.linalg.norm(np.diff(real, axis=0), axis=1).sum()
    results[name] = {**got, "worst_mm": 1000 * off.max()}
    print(f"{name}: {got['solve_error_px']} px ({got['first_error_px']} before {got['dropped_tracks']} of {found['tracks']} tracks were dropped), {got['cameras']} of {FRAMES} frames solved; "
          f"path off by {1000 * np.sqrt((off ** 2).mean()):.1f} mm on average, {1000 * off.max():.1f} mm at worst, over {travel:.2f} m", flush=True)

for name in ("poster corner", "office desk", "office chair"):
    got = results[name]
    assert got["cameras"] == FRAMES, (name, got)
    assert got["solve_error_px"] < 1, (name, got)
    assert got["worst_mm"] < 50, (name, got)
missed = results["bare floor"]
assert missed["solve_error_px"] > 1 and "warning" in missed, ("the bare floor used to miss and say so", missed)
shutil.rmtree(ws)
print("REAL FOOTAGE PASS: 3 of 4 shots under 1 pixel, and the fourth is reported as a miss")
