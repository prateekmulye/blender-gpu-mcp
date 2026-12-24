"""Long picture sequences and sets of files that are stopped on purpose, then picked up, in real Blender.

    BLENDER_PATH=... python3 tests/continues.py target/debug/blender-gpu-mcp OUT_DIR [part ...]

Parts: frames (stopped in the middle, continued, compared with a render that was never stopped),
falls (the same with cloth and rigid bodies, where every frame needs the ones before it), replace
(earlier pictures stay whole until all new ones are ready), orphan (only the server stops),
layers (EXR layers), sets (stopped after every single move of a set of files). Linux and macOS."""
# proof: {exe} {ws}
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from threading import Thread

import faults
from faults import ROOT, Server, top

LAST = 14
PROBE = """
import bpy, sys, json, glob, numpy as np
a, b, ext = sys.argv[sys.argv.index('--') + 1:]
def px(p):
    
    if ext == 'exr':  # Blender gives no pixels for a file with many layers: read it directly
        import OpenImageIO as oiio
        f = oiio.ImageInput.open(p); names = f.spec().channelnames
        at = [names.index(next(n for n in names if n.endswith('Combined.' + c))) for c in 'RGB']
        return np.asarray(f.read_image(0, 0, 0, len(names), 'float'))[..., at]
    i = bpy.data.images.load(p); v = np.empty(i.size[0] * i.size[1] * 4, 'f'); i.pixels.foreach_get(v)
    bpy.data.images.remove(i)
    return v
A, B = sorted(glob.glob(a + '*.' + ext)), sorted(glob.glob(b + '*.' + ext))
print('PROBE' + json.dumps({'counts': [len(A), len(B)], 'worst': max(float(abs(px(x) - px(y)).max()) for x, y in zip(A, B)),
                            'moves': float(abs(px(A[0]) - px(A[-1])).max())}))
"""


def compare(a, b, ext="png"):
    script = os.path.join(top, "probe.py")
    open(script, "w").write(PROBE)
    out = subprocess.run([os.environ["BLENDER_PATH"], "-b", "--factory-startup", "--python-exit-code", "1", "-P", script, "--", a, b, ext],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(next(line for line in out.splitlines() if line.startswith("PROBE"))[5:])


def digests(folder, ext=".png"):
    return {f: hashlib.sha256(open(os.path.join(folder, f), "rb").read()).hexdigest() for f in sorted(os.listdir(folder)) if f.endswith(ext)}


def scene(s, falls=False):
    s.tool("reset_scene")
    s.tool("add_primitive", kind="cube", name="Box", location=[0, 0, 3], size=1)
    s.tool("add_primitive", kind="plane", name="Ground", size=12)
    s.tool("add_light", kind="sun", name="Sun", energy=3)
    s.tool("set_material", name="Box", color="#c04020")
    if falls:
        s.tool("rigid_body", name="Box", type="active")
        s.tool("rigid_body", name="Ground", type="passive")
        s.tool("add_primitive", kind="plane", name="Sheet", location=[2.5, 0, 3], size=2)
        s.tool("mesh_edit", object="Sheet", steps=[{"op": "subdivide", "cuts": 8}])
        s.tool("cloth", name="Sheet")
    else:
        s.tool("keyframe", name="Box", frame=1, location=[-3, 0, 1])
        s.tool("keyframe", name="Box", frame=LAST, location=[3, 0, 1])
    s.tool("set_camera", location=[0, -14, 5], target=[0, 0, 1.5])


CALL = {"frames": "out/f_", "start": 1, "end": LAST, "width": 320, "height": 200, "samples": 24, "engine": "cycles", "device": "cpu"}


def stop_when(s, ready, stop, tool="render_animation", instead=None, **call):
    """Start the render, wait until enough frames are finished, then stop it."""
    t = Thread(target=lambda: s.try_tool(tool, **(instead or {**CALL, **call})))
    t.start()
    end = time.time() + 120
    while not ready() and time.time() < end:
        time.sleep(0.02)
    assert ready(), "the render never got that far"
    stop()
    t.join(timeout=60)


def pictures(s, folder="out"):
    d = os.path.join(s.ws, folder)
    return len([f for f in os.listdir(d) if f.endswith(".png")]) if os.path.isdir(d) else 0


def continued(ws, falls):
    s = Server(ws, "--toolsets", "all")
    scene(s, falls)
    os.makedirs(os.path.join(s.ws, "whole"))
    os.makedirs(os.path.join(s.ws, "out"))
    s.tool("render_animation", **{**CALL, "frames": "whole/f_"})
    s.tool("transform", name="Sun", move_by=[0, 0, 1])  # a sun's place does not show: only the step is new
    stop_when(s, lambda: pictures(s) >= 5, s.kill)
    before = digests(os.path.join(s.ws, "out"))
    assert 5 <= len(before) < LAST, before
    s = Server(ws, "--toolsets", "all")
    text = s.tool("render_animation", **CALL)
    assert "only the missing frames are rendered" in text, text[:600]
    r = json.loads(text[text.index("{"):])
    after = digests(os.path.join(s.ws, "out"))
    print(f"{ws}: stopped after {len(before)} of {LAST} frames, then {r['written']} rendered and {r['kept']} kept")
    assert (r["kept"], r["written"]) == (len(before), LAST - len(before)), r
    assert {f: after[f] for f in before} == before
    seen = compare(os.path.join(s.ws, "whole/f_"), os.path.join(s.ws, "out/f_"))
    print(f"{ws}: {seen}")
    assert seen["counts"] == [LAST, LAST] and seen["moves"] > 0.2
    assert seen["worst"] <= 1 / 255 + 1e-6, seen
    return s


def frames():
    s = continued("frames", False)
    again = s.data("render_animation", **CALL)
    assert (again["written"], again["kept"]) == (0, LAST), again
    with open(os.path.join(s.ws, "out/f_0003.png"), "r+b") as f:
        f.truncate(900)
    again = s.data("render_animation", **CALL)
    assert (again["written"], again["kept"]) == (1, LAST - 1), again
    s.tool("transform", name="Box", scale=[1, 1, 2])
    again = s.data("render_animation", **CALL)
    assert again["written"] == LAST and "kept" not in again, again
    s.close()
    left = [f for f in os.listdir(os.path.join(s.ws, "out")) if not f.endswith(".png")]
    assert left == [], left


def falls():
    continued("falls", True).close()
    # Physics nobody has played yet must also move in a video.
    s = Server("film", "--toolsets", "all")
    scene(s, True)
    s.tool("render_animation", **{**{k: v for k, v in CALL.items() if k != "frames"}, "video": "fall.mp4", "samples": 1})
    s.tool("plate_ingest", path="fall.mp4", name="fall")
    seen = compare(os.path.join(s.ws, "plates/fall/fall_"), os.path.join(s.ws, "plates/fall/fall_"))
    print(f"video: {seen}")
    assert seen["counts"] == [LAST, LAST] and seen["moves"] > 0.2, seen
    s.close()


def replace():
    s = Server("replace", "--toolsets", "all")
    scene(s)
    os.makedirs(os.path.join(s.ws, "out"))
    s.tool("render_animation", **CALL)
    old = digests(os.path.join(s.ws, "out"))
    s.tool("set_material", name="Box", color="#2040c0")

    def waiting():
        root = os.path.join(s.ws, ".bgmcp/frames")
        return sum(len(open(os.path.join(root, d, "done.jsonl")).readlines()) for d in os.listdir(root)
                   if os.path.isfile(os.path.join(root, d, "done.jsonl"))
                   and json.load(open(os.path.join(root, d, "job.json")))["replaces"]) >= 4
    stop_when(s, waiting, s.kill)
    assert digests(os.path.join(s.ws, "out")) == old
    s = Server("replace", "--toolsets", "all")
    r = s.data("render_animation", **CALL)
    new = digests(os.path.join(s.ws, "out"))
    print(f"replace: the {len(old)} earlier pictures were untouched after the stop; then {r['kept']} kept and {r['written']} rendered")
    assert r["kept"] >= 4 and r["kept"] + r["written"] == LAST
    assert all(new[f] != old[f] for f in old)
    s.close()


def orphan():
    """The AI app closes and takes the server with it, but Blender is still rendering."""
    s = Server("orphan", "--toolsets", "all")
    scene(s)
    os.makedirs(os.path.join(s.ws, "out"))
    blender = s.blender()

    def only_the_server():
        s.p.send_signal(signal.SIGKILL)
        s.p.wait()
    stop_when(s, lambda: pictures(s) >= 3, only_the_server)
    s = Server("orphan", "--toolsets", "all")
    r = s.data("render_animation", **CALL)
    print(f"orphan: {r['kept']} kept, {r['written']} rendered")
    assert 3 <= r["kept"] < LAST and r["kept"] + r["written"] == LAST, r
    assert not os.path.exists(f"/proc/{blender}") or open(f"/proc/{blender}/stat").read().split()[2] == "Z", "the old Blender is still there"
    s.close()


def layers():
    """Layer pictures (EXR) for compositing, stopped in the middle and continued."""
    call = {"output": "out/f.exr", "frames": [1, LAST], "width": 320, "height": 200, "samples": 24, "engine": "cycles", "device": "cpu"}
    s = Server("layers", "--toolsets", "all")
    scene(s, True)
    s.tool("layers_render", **{**call, "output": "whole/f.exr"})
    s.tool("transform", name="Sun", move_by=[0, 0, 1])  # a sun's place does not show: only the step is new
    os.makedirs(os.path.join(s.ws, "out"), exist_ok=True)
    out = os.path.join(s.ws, "out")
    stop_when(s, lambda: len([f for f in os.listdir(out) if f.endswith(".exr")]) >= 5, s.kill, tool="layers_render", instead=call)
    before = digests(out, ".exr")
    assert 5 <= len(before) < LAST, before
    s = Server("layers", "--toolsets", "all")
    r = s.data("layers_render", **call)
    after = digests(out, ".exr")
    print(f"layers: stopped after {len(before)} of {LAST} frames, then {r['written']} rendered and {r['kept']} kept")
    assert (r["kept"], r["written"], len(after)) == (len(before), LAST - len(before), LAST), r
    assert {f: after[f] for f in before} == before
    seen = compare(os.path.join(s.ws, "whole/f_"), os.path.join(out, "f_"), "exr")
    print(f"layers: {seen}")
    assert seen["counts"] == [LAST, LAST] and seen["moves"] > 0.2 and seen["worst"] <= 1e-3, seen
    assert sorted(os.listdir(out)) == sorted(after), os.listdir(out)
    s.close()


MOVER = """
import os, sys
sys.path.insert(0, sys.argv[1])
import types
pkg = types.ModuleType("bridge"); pkg.__path__ = [sys.argv[1]]; sys.modules["bridge"] = pkg
from bridge import outputs
ws, stop = sys.argv[2], int(sys.argv[3])
outputs._workspace = lambda: ws
real, moved = os.replace, []
def replace(a, b):
    if not b.endswith(".json") or not ".bgmcp" in b:
        if len(moved) == stop:
            os._exit(9)
        moved.append(b)
    real(a, b)
os.replace = replace
with outputs.bundle(os.path.join(ws, "pack"), "list.json") as stage:
    os.mkdir(os.path.join(stage, "tex"))
    for f in ("a.bin", "tex/b.png", "c.png", "list.json"):
        open(os.path.join(stage, f), "w").write("new " + f)
"""


def sets():
    names = ("a.bin", "tex/b.png", "c.png", "list.json")
    script = os.path.join(top, "mover.py")
    open(script, "w").write(MOVER)
    for stop in range(len(names) + 1):
        ws = os.path.join(top, f"sets{stop}")
        os.makedirs(os.path.join(ws, "pack/tex"))
        for f in names[:3]:
            open(os.path.join(ws, "pack", f), "w").write("old " + f)
        open(os.path.join(ws, "pack/mine.txt"), "w").write("mine")
        code = subprocess.run([sys.executable, "-I", script, os.path.join(ROOT, "addon/gpu_mcp_bridge"), ws, str(stop)]).returncode
        assert code == (9 if stop < len(names) else 0), code
        s = Server(f"sets{stop}")
        said = s.tool("list_workspace")
        s.close()
        now = {f: open(os.path.join(ws, "pack", f)).read() for f in names}
        assert now == {f: "new " + f for f in names}, (stop, now)
        assert open(os.path.join(ws, "pack/mine.txt")).read() == "mine"
        assert sorted(os.listdir(os.path.join(ws, "pack"))) == ["a.bin", "c.png", "list.json", "mine.txt", "tex"]
        assert ("the set is complete" in said) == (stop < len(names)), said[:400]
    print(f"sets: stopped before each of {len(names)} moves, and the next start completed the set every time")


ALL = {"frames": frames, "falls": falls, "replace": replace, "orphan": orphan, "layers": layers, "sets": sets}
if __name__ == "__main__":
    for name in faults.parts or ALL:
        ALL[name]()
        shutil.rmtree(os.path.join(top, name), ignore_errors=True)
    print("CONTINUES OK")
