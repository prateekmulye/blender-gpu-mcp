"""The brushes toolset: same result every time, clear refusals, nothing left
behind, and strokes that match a real mouse in Blender's window.

    BLENDER_PATH=... python3 tests/brushes.py target/debug/blender-gpu-mcp

What each brush does is measured in tests/workspaces.py. The comparison with
recorded mouse strokes runs in Blender: tests/brush_truth/check.py.
Standard library only.
"""
# proof: {exe}
import json, math, os, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ws = Path(tempfile.mkdtemp(prefix="bgmcp-brushes-"))
truth = subprocess.Popen([os.environ["BLENDER_PATH"], "-b", "--factory-startup", "--python-exit-code", "1", "--python", str(ROOT / "tests" / "brush_truth" / "check.py")],
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
p = subprocess.Popen([sys.argv[1], "serve", "--workspace", str(ws), "--toolsets", "all"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
n = 0


def call(name, /, **args):
    global n
    n += 1
    p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": n, "method": "tools/call", "params": {"name": name, "arguments": args}}) + "\n")
    p.stdin.flush()
    while True:
        m = json.loads(p.stdout.readline())
        if m.get("id") == n:
            break
    text = m["result"]["content"][0]["text"]
    assert "Blender restarted" not in text and "Blender closed" not in text, f"{name} {args}: {text[:300]}"
    return not m["result"]["isError"], text


def T(name, /, **args):
    ok, text = call(name, **args)
    assert ok, f"{name} {args}: {text}"
    return json.JSONDecoder().raw_decode(text)[0] if text.startswith("{") else text


def refused(word, name, /, **args):
    ok, text = call(name, **args)
    assert not ok and word in text, f"{name} {args} should be refused with {word!r}: {text[:300]}"


def column(target, prop):
    return T("describe", target=target, props=[prop])["values"][prop]


def everything():
    """What the scene holds, to see that a stroke leaves nothing behind."""
    return {kind: sorted(T("describe", target=kind)["items"]) for kind in ("objects", "meshes", "brushes", "textures", "images", "materials")}


SWEEP = [[-0.3, -1, 0], [0.3, -1, 0]]


def ball():
    T("reset_scene")
    T("add_primitive", kind="uv_sphere", name="Ball", size=2, segments=48)


# The same strokes give the same mesh: within half a millimeter on a ball two meters wide.
# The path is slanted on purpose. Along a line of edges on a perfectly even mesh, Blender now and then takes
# the face on the other side, and points then move by millimeters, or by centimeters with a wide grab.
SLANT = [[-0.3, -1, 0], [0.3, -1, 0.05]]
# Blender's cloth, Snake Hook and Density brushes are the exception. They vary even with one thread, so the tool says so.
def again(*brushes, times=2):
    seen = []
    for _ in range(times):
        ball()
        for brush in brushes:
            r = T("brush_stroke", object="Ball", mode="sculpt", brush=brush, radius=0.3, strokes=[{"path": SLANT}])
        seen.append(column("meshes/Ball/vertices", "co"))
    return max(math.dist(a, b) for other in seen[1:] for a, b in zip(seen[0], other)), r


apart, r = again("Draw", "Clay Strips", "Crease Sharp", "Pose", times=10)
assert apart < 0.0005, f"a repeated stroke gave another result: {apart}"
assert "note" not in r, r
for brush in ("Drag Cloth", "Snake Hook"):
    apart, r = again(brush)
    assert apart < 0.01, f"a repeated {brush} stroke came out {apart} m apart"
    assert "slightly differently each time" in r["note"], r

# Nothing is left behind, textures and brush copies included.
ball()
T("paint_canvas", object="Ball", image="Skin", width=64)
before = everything()
T("brush_stroke", object="Ball", mode="sculpt", brush="Draw", strokes=[{"path": SWEEP}])
T("brush_stroke", object="Ball", mode="image", brush="Paint Hard", color=[1, 0, 0], strokes=[{"path": SWEEP}], texture={"pattern": "clouds"})
T("brush_shape", object="Ball", action="mask", points=[[0, 0, 0], [2, 0, 2]])
after = everything()
library = set(after["brushes"]) - set(before["brushes"])
assert not any("bgmcp" in b for b in library), library
assert {k: v for k, v in after.items() if k != "brushes"} == {k: v for k, v in before.items() if k != "brushes"}, (before, after)
assert T("describe", target="scene/tool_settings/image_paint", props=["use_stencil_layer"])["props"]["use_stencil_layer"]["value"] is False

# An object that is moved, turned and scaled takes the stroke where the points say, and stays put.
ball()
T("transform", name="Ball", location=[3, 1, 2], rotation_deg=[0, 0, 90], scale=[2, 2, 2])
was = T("describe", target="objects/Ball", props=["matrix_world"])["props"]["matrix_world"]["value"]
rest = column("meshes/Ball/vertices", "co")
T("brush_stroke", object="Ball", mode="sculpt", brush="Draw", radius=0.6, strength=1, strokes=[{"path": [[5, 1, 2]]}])
moved = [i for i, (a, b) in enumerate(zip(rest, column("meshes/Ball/vertices", "co"))) if a != b]
assert moved and all(math.dist(rest[i], (0, -1, 0)) < 0.35 for i in moved), "the dab landed elsewhere"
assert T("describe", target="objects/Ball", props=["matrix_world"])["props"]["matrix_world"]["value"] == was

# A stroke that misses says so, and a bad one changes nothing at all.
ball()
rest = column("meshes/Ball/vertices", "co")
r = T("brush_stroke", object="Ball", mode="sculpt", brush="Draw", snap=False, radius=0.1, strokes=[{"path": [[5, 5, 5]]}])
assert "nothing changed" in r["warning"], r
refused("no_such", "brush_stroke", object="Ball", mode="sculpt", strokes=[{"path": SWEEP}, {"path": SWEEP, "settings": {"no_such": 1}}])
assert column("meshes/Ball/vertices", "co") == rest, "a refused call left its first stroke behind"

# A rebuilt mesh gets a new UV map to paint on. The old one, stretched over the new faces, put one stroke in two places.
assert "removed" in T("sculpt_prepare", name="Ball", method="voxel", voxel_size=0.1)["note"]
assert "unwrapped" in T("paint_canvas", object="Ball", image="Fresh", width=256)["note"]
uv = T("uv_info", name="Ball")
assert uv["overlapping"] is False, uv
ball()

# Refusals, one or more for every tool.
refused("must be one of", "brush_stroke", object="Ball", mode="paint", strokes=[{"path": SWEEP}])
refused("brush", "brush_stroke", object="Ball", mode="sculpt", brush="Chainsaw", strokes=[{"path": SWEEP}])
refused("hair object", "brush_stroke", object="Ball", mode="hair", strokes=[{"path": SWEEP}])
refused("picture", "brush_stroke", object="Ball", mode="image", strokes=[{"path": SWEEP}])
refused("file", "brush_stroke", object="Ball", mode="sculpt", brush="Draw", strokes=[{"path": SWEEP}], texture={"pattern": "image", "image": "Gone", "file": "/etc/passwd"})
refused("one number per path point", "brush_stroke", object="Ball", mode="sculpt", strokes=[{"path": SWEEP, "pressure": [1]}])
refused("exactly 2 points", "brush_shape", object="Ball", action="mask", shape="box", points=[[0, 0, 0], [1, 0, 1], [2, 0, 2]])
refused("Grease Pencil", "brush_shape", object="Ball", action="erase", points=[[0, 0, 0], [1, 0, 1]])
refused("vertex colours", "sculpt_filter", object="Ball", filter="color")
refused("100", "udim_layout", objects=["Ball"], tiles=101)
refused("islands", "udim_layout", objects=["Ball"], tiles=50)
refused("256 megapixels", "paint_canvas", object="Ball", image="Huge", width=16384, tiles=20)
refused("", "paint_canvas", action="save", image="Huge", output="../out.png")
refused("base", "paint_canvas", action="layer", object="Ball", image="Top")
refused("at least 2 points", "uv_brush", object="Ball", brush="grab", path=[[0.5, 0.5]])
refused("must be one of", "brush_info", mode="crayon")

# brush_info lists every brush and the settings it can take.
modes = T("brush_info")["modes"]
assert len(modes) == 9 and len(modes["sculpt"]) > 60, {k: len(v) for k, v in modes.items()}
pose = T("brush_info", mode="sculpt", brush="Pose", find="pose")["settings"]
assert "pose_deform_type" in pose and pose["pose_ik_segments"]["range"] == [1, 20], pose
T("brush_stroke", object="Ball", mode="sculpt", brush="Pose", settings={"pose_deform_type": "SQUASH_STRETCH"}, strokes=[{"path": SWEEP}])

# Paint lives in the scene file: it is still there after saving, a fresh scene and loading the restore point.
ball()
T("paint_canvas", object="Ball", image="Skin", width=64, color=[0, 0, 0])
T("brush_stroke", object="Ball", mode="image", brush="Fill", color=[1, 0, 0], strokes=[{"path": [[0, -1, 0]]}])
T("checkpoint", action="save", name="painted")
T("reset_scene")
T("checkpoint", action="restore", name="painted")
pixel = T("paint_canvas", action="save", image="Skin", output="skin.png")["files"]
kept = T("brush_stroke", object="Ball", mode="image", image="Skin", brush="Fill", color=[1, 0, 0], strokes=[{"path": [[0, -1, 0]]}])
assert "nothing changed" in kept.get("warning", ""), f"the red paint was lost: {kept}"

p.stdin.close()
p.wait(30)
out = truth.communicate(timeout=300)[0]
line = next((x for x in out.splitlines() if x.startswith("BRUSH_TRUTH ")), None)
assert truth.returncode == 0 and line, out[-3000:]
near_mouse = json.loads(line[12:])
assert len(near_mouse) >= 48
within = sum(abs(r["size"] - 1) <= 0.1 for r in near_mouse.values())
assert within >= 40, f"README says 40 of 50: {within}"
print(f"ok: {len(near_mouse)} brushes compared with real mouse strokes, {within} within 10% in size")
