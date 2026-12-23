"""How well a real segmentation model cuts subjects out through this server, against the true edges.

    BLENDER_PATH=... python3 bench/cutouts.py --exe target/debug/blender-gpu-mcp \\
        --python ~/venv/bin/python --model facebook/sam2.1-hiera-small --out bench/results/cutouts.json

Films the shots of tests/footage_shots.py, asks for each cut-out with `cutout`,
lets scripts/localcut.py --watch do the jobs with the real model, brings them in
with `cutout_load`, and compares every matte with the truth. --python is an
interpreter with torch and transformers (or set CUTOUT_PYTHON); the models have to be on the machine
already (or pass --download). Set FOOTAGE to a folder of shots filmed before to
skip the filming. This script itself uses the standard library only.
"""
# proof: --exe {exe}
import argparse, json, os, platform, shutil, subprocess, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
from footage_shots import Server, film, miss, overlap, png, truth

# name: shot, frames of the shot, hint, edges, least overlap a frame may have
JOBS = {
    "crate, locked camera": ("locked", 24, None, {"points": [[0.3, 0.5]]}, "soft", 0.95),
    "crate, moving camera": ("moving", 24, None, {"points": [[0.41, 0.45]]}, "soft", 0.95),
    "head passing behind a pole": ("crossing", 40, None, {"points": [[0.3, 0.5]]}, "soft", 0.9),
    "head, hard edges": ("crossing", 40, [1, 12], {"points": [[0.3, 0.5]]}, "hard", 0.9),
    "head, fine edges": ("crossing", 40, [1, 12], {"points": [[0.3, 0.5]]}, "fine", 0.9),
    "crate, found by words": ("locked", 24, [1, 6], {"words": "orange cube"}, "soft", 0.9),
    "head, found by words": ("crossing", 40, [1, 6], {"words": "monkey head on the left"}, "soft", 0.5),
    # The same again, then one click on what should not be there (its shadow on the floor), as a person would repair it.
    "head, found by words, one click to repair": ("crossing", 40, [1, 6], {"words": "monkey head on the left", "repair": {"frame": 1, "avoid": [[0.256, 0.344]]}}, "soft", 0.9),
}


def edge_miss(got, real, reach=4):
    """Mean difference within a few pixels of the true edge, where cut-outs go wrong."""
    h, w, on = len(real), len(real[0]), [[v > 0.5 for v in r] for r in real]
    near = set()
    for y in range(h):
        for x in range(w):
            if (x + 1 < w and on[y][x] != on[y][x + 1]) or (y + 1 < h and on[y][x] != on[y + 1][x]):
                near.update((j, i) for j in range(max(0, y - reach), min(h, y + reach + 1)) for i in range(max(0, x - reach), min(w, x + reach + 1)))
    return sum(abs(got[y][x] - real[y][x]) for y, x in near) / max(1, len(near))


def fetch(T, helper, name):
    """The finished cut-out, once the helper is done with it."""
    while True:
        ok, text = T.raw("cutout_load", {"name": name, "wait_s": 60})
        if ok and '"working"' not in text:
            return json.JSONDecoder().raw_decode(text)[0]
        if not ok and "no helper is running" not in text:
            raise SystemExit(f"{name}: {text}")
        if helper.poll() is not None:
            raise SystemExit("the helper stopped")
        time.sleep(1)


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--exe", required=True)
    a.add_argument("--python", default=os.environ.get("CUTOUT_PYTHON", sys.executable))
    for key in ("--model", "--words-model", "--edge-model", "--device", "--out"):
        a.add_argument(key)
    a.add_argument("--download", action="store_true")
    a.add_argument("--only", help="only jobs whose name holds this text; --out keeps the others")
    args = a.parse_args()
    ws = Path(tempfile.mkdtemp(prefix="bgmcp-cutouts-"))
    jobs = {k: v for k, v in JOBS.items() if not args.only or args.only in k}
    if os.environ.get("FOOTAGE"):
        for shot in {j[0] for j in jobs.values()}:
            shutil.copytree(Path(os.environ["FOOTAGE"]) / shot, ws / shot)
    T = Server(args.exe, ws, "--no-resume")
    for shot, length in {(j[0], j[1]) for j in jobs.values()}:
        film(T, shot, frames=length)
    command = [args.python, str(ROOT / "scripts/localcut.py"), "--watch", "--workspace", str(ws)]
    for key in ("model", "words_model", "edge_model", "device"):
        if getattr(args, key):
            command += [f"--{key.replace('_', '-')}", getattr(args, key)]
    helper = subprocess.Popen(command + ["--download"] * args.download)
    rows, bad = [], []
    try:
        for i, (what, (shot, _n, frames, hint, edges, least)) in enumerate(jobs.items()):
            T("reset_scene")
            T("clip_load", path=f"{shot}/f_0001.png", name="Shot")
            ask = {k: v for k, v in hint.items() if k != "repair"}
            T("cutout", name=f"job{i}", clip="Shot", edges=edges, **ask, **({"frames": frames} if frames else {}))
            got = fetch(T, helper, f"job{i}")
            if "repair" in hint:
                T("cutout", name=f"job{i}", fix=True, **hint["repair"])
                got = fetch(T, helper, f"job{i}")
            done = json.loads((ws / f"cutouts/job{i}/result.json").read_text())
            same, off, edge = {}, [], []
            for r in done["frames"]:
                matte = [[v / 255 for v in line] for line in png(ws / f"cutouts/job{i}" / r["file"])[3]]
                real = truth(T, shot, r["frame"])
                same[r["frame"]] = overlap(matte, real)
                off.append(miss(matte, real))
                edge.append(edge_miss(matte, real))
            worst = min(same, key=same.get)
            row = {"job": what, "hint": hint, "edges": edges, "frames": len(same), "overlap_mean": round(sum(same.values()) / len(same), 4), "overlap_worst": round(same[worst], 4),
                   "worst_frame": worst, "alpha_error": round(sum(off) / len(off), 5), "edge_error": round(sum(edge) / len(edge), 4), "seconds_per_frame": round(done["seconds"] / len(same), 2),
                   "tool_said_look_at": [r["frame"] for r in got["look_at"]]}
            rows.append(row)
            print(json.dumps(row), flush=True)
            if same[worst] < least:
                bad.append(f"{what}: overlap {same[worst]:.3f} on frame {worst}, wanted {least}")
    finally:
        helper.terminate()
        helper.wait(20)
        T.close()
    if args.out:
        # Models by name, not by where they sit on this machine.
        used = {k: Path(getattr(args, k) or d).name for k, d in (("model", "sam2.1-hiera-small"), ("words_model", "grounding-dino-tiny"), ("edge_model", "vitmatte-small-composition-1k"))}
        if args.only and Path(args.out).exists():
            fresh = {r["job"]: r for r in rows}
            kept = {r["job"]: r for r in json.loads(Path(args.out).read_text())["jobs"]}
            rows = [{**kept, **fresh}[k] for k in JOBS if k in kept or k in fresh]
        Path(args.out).write_text(json.dumps({**used, "device": done["device"], "machine": f"{platform.system()} {platform.machine()}, {os.cpu_count()} CPU cores", "size": [480, 270], "jobs": rows}, indent=1) + "\n")
    # Worst single frame. A click finds the subject; words may need one more click.
    clicked = [r["overlap_worst"] for r in rows if "words" not in r["hint"]]
    assert min(clicked, default=1) >= 0.9, clicked
    repaired = [r["overlap_worst"] for r in rows if "repair" in r["hint"]]
    assert min(repaired, default=1) >= 0.9, repaired
    assert not bad, bad
    print("cutouts: every job kept its overlap with the truth")


if __name__ == "__main__":
    main()
