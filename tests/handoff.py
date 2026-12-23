"""End-to-end for the handoff toolset: pack out, plate in, continuity check.

    BLENDER_PATH=... python3 tests/handoff.py target/debug/blender-gpu-mcp OUT_DIR

Builds a small set with a figure skeleton and a camera push-in, writes a
standard pack with control sequences, then plays two plates back through
plate_ingest and continuity_check: the pack's own beauty video (must pass and
reuse the Blender camera) and a render from a different camera (must fail).
Uses only the standard library.
"""
# proof: {exe} {ws}
import hashlib, json, os, shutil, subprocess, sys

exe, ws = sys.argv[1], os.path.abspath(sys.argv[2])
os.makedirs(ws, exist_ok=True)
p = subprocess.Popen([exe, "serve", "--workspace", ws, "--toolsets", "all"], stdin=subprocess.PIPE,
                     stdout=subprocess.PIPE, text=True)
n = 0


def rpc(method, params=None, notify=False):
    global n
    msg = {"jsonrpc": "2.0", "method": method, "params": params or {}}
    if not notify:
        n += 1
        msg["id"] = n
    p.stdin.write(json.dumps(msg) + "\n")
    p.stdin.flush()
    if notify:
        return None
    while True:
        m = json.loads(p.stdout.readline())
        if "id" in m:
            return m


def tool(tool_name, ok=True, **args):
    name = tool_name
    r = rpc("tools/call", {"name": name, "arguments": args})["result"]
    text = r["content"][0]["text"]
    if r["isError"] == ok:
        raise SystemExit(f"{name}: expected {'success' if ok else 'error'}, got: {text[:800]}")
    print(f"{'ok ' if ok else 'err'} {name}: {text.splitlines()[0][:160]}")
    return json.loads(text) if ok else text


rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "handoff", "version": "0"}})
rpc("notifications/initialized", notify=True)
names = [t["name"] for t in rpc("tools/list")["result"]["tools"]]
assert {"handoff_pack", "plate_ingest", "continuity_check"} <= set(names), names

# Renumbering overlaps in both directions. Decode each PNG against the two
# independently rendered stills so duplicate frames or reversed order fail.
tool("reset_scene")
tool("set_camera", location=[0, -8, 0], target=[0, 0, 0], lens_mm=35)
tool("add_primitive", kind="cube", name="Marker", size=2)
tool("keyframe", name="Marker", frame=0, location=[-2, 0, 0])
tool("keyframe", name="Marker", frame=4, location=[2, 0, 0])
for start in (0, 2):
    shot = f"Shift{start}"
    tool("handoff_pack", shot=shot, frames=[start, start + 2], tier="draft", engine="workbench",
         width=256, height=144, sequence=True, controls=["beauty"])
    for i in (1, 2, 3):
        image = f"handoff/{shot}/beauty/beauty_{i:04d}.png"
        for tag, expected in (("start", 1), ("end", 3)):
            result = tool("continuity_check", shot=shot, image=image, against=tag)
            assert (result["frames"][tag]["ssim"] == 1) == (i == expected), (image, tag, result)

tool("reset_scene")
tool("set_timeline", fps=24, frame_start=1, frame_end=24)
tool("add_primitive", kind="plane", name="Ground", size=12)
tool("set_material", name="Ground", base_color=[0.35, 0.4, 0.3, 1], roughness=0.9)
for i, (x, y, s) in enumerate([(-2, 1.5, 1.2), (2.2, 2, 1.6), (0.8, -1.2, 0.7), (-1.2, -0.5, 0.5)]):
    tool("add_primitive", kind="cube", name=f"Block{i}", size=s, location=[x, y, s / 2])
    tool("set_material", name=f"Block{i}", base_color=[0.7, 0.3 + 0.1 * i, 0.2, 1])
tool("add_primitive", kind="uv_sphere", name="Ball", size=0.8, location=[0.2, 0.6, 0.4])
tool("armature_new", name="Figure", location=[0, 0.4, 0], bones=[
    {"name": "hips", "head": [0, 0, 0.9], "tail": [0, 0, 1.1]},
    {"name": "chest", "head": [0, 0, 1.1], "tail": [0, 0, 1.45], "parent": "hips", "connect": True},
    {"name": "head", "head": [0, 0, 1.5], "tail": [0, 0, 1.75], "parent": "chest"},
    {"name": "arm.L", "head": [0.18, 0, 1.4], "tail": [0.55, 0, 1.15], "parent": "chest"},
    {"name": "arm.R", "head": [-0.18, 0, 1.4], "tail": [-0.55, 0, 1.15], "parent": "chest"},
    {"name": "leg.L", "head": [0.1, 0, 0.9], "tail": [0.12, 0, 0.05], "parent": "hips"},
    {"name": "leg.R", "head": [-0.1, 0, 0.9], "tail": [-0.12, 0, 0.05], "parent": "hips"},
])
tool("add_light", kind="sun", name="Sun", energy=3)
tool("set_world", color=[0.5, 0.6, 0.8], strength=0.6)
tool("set_camera", location=[0, -9, 2.2], target=[0, 0.4, 0.9], lens_mm=35)
tool("keyframe", name="Camera", frame=1, location=[0, -9, 2.2])
tool("keyframe", name="Camera", frame=24, location=[0, -6.5, 1.9])
tool("set_props", target="scene/render", props={"resolution_x": 1280, "resolution_y": 720})
# A fog box around the set (lighting-and-color recipe) must not turn solid in the control passes.
tool("add_primitive", kind="cube", name="Fog", size=1, location=[0, 0, 3], scale=[40, 40, 12])
tool("node_graph", tree="materials/Fog", create=True, clear=True,
     nodes=[{"name": "Volume", "type": "ShaderNodeVolumePrincipled", "inputs": {"Density": 0.005}},
            {"name": "Out", "type": "ShaderNodeOutputMaterial"}],
     links=[{"from": ["Volume", "Volume"], "to": ["Out", "Volume"]}])
tool("set_props", target="objects/Fog", props={"active_material": {"ref": "materials/Fog"}})

# Out: a standard pack with sequences and an OpenPose mapping.
pack = tool("handoff_pack", shot="S01", tier="draft", engine="workbench", sequence=True,
            controls=["beauty", "clay", "depth", "normal", "edges", "pose", "camera"],
            openpose_map={"neck": "Figure/chest:tail", "nose": "Figure/head:tail", "r_shoulder": "Figure/arm.R",
                          "r_wrist": "Figure/arm.R:tail", "l_shoulder": "Figure/arm.L", "l_wrist": "Figure/arm.L:tail",
                          "r_hip": "Figure/leg.R", "r_ankle": "Figure/leg.R:tail", "l_hip": "Figure/leg.L",
                          "l_ankle": "Figure/leg.L:tail"})
assert pack["size"] == [960, 540], pack
# The scene is left as it was: size, engine, file format and bit depth.
after = tool("describe", target="scene/render")
assert after["values"]["resolution_x"] == 1280 and after["values"]["engine"] != "CYCLES", after["values"]
fog = tool("describe", target="objects/Fog")
assert fog["values"]["hide_render"] is False, fog["values"]
assert "push in" in pack["camera_move"], pack
assert pack["pose"]["bones"] == 7 and pack["pose"]["visible_at_start"] >= 6, pack
d = os.path.join(ws, "handoff", "S01")
m = json.load(open(os.path.join(d, "handoff.json")))
assert m["schema"] == "bgmcp.handoff/1" and m["duration_s"] == 1.0, m
for f in m["files"]:
    path = os.path.join(ws, f["path"])
    assert hashlib.sha256(open(path, "rb").read()).hexdigest() == f["sha256"], f
kinds = {f["kind"] for f in m["files"]}
assert {"beauty", "clay", "depth", "normal", "edges", "pose", "pose_json", "camera_json", "beauty_video",
        "depth_video", "normal_video", "edges_video", "pose_video"} <= kinds, kinds
assert len(os.listdir(os.path.join(d, "depth"))) == 24, os.listdir(os.path.join(d, "depth"))
cam = json.load(open(os.path.join(d, "camera.json")))
k = cam["frames"][0]["intrinsics"]
assert abs(k["fx"] - 35 / 36 * 960) < 0.01 and k["cx"] == 480 and k["cy"] == 270, k
pose = json.load(open(os.path.join(d, "pose.json")))
kp = pose["frames"][0]["people"][0]["pose_keypoints_2d"]
assert len(kp) == 54 and kp[1 * 3 + 2] == 1.0, kp  # neck visible
assert pose["frames"][0]["joints"]["Figure/head"]["tail"][1] < pose["frames"][0]["joints"]["Figure/leg.L"]["tail"][1]

assert pack["depth_m"][0] > 3, pack  # the fog box and the ground behind the camera do not set the near plane
print(f"pack: {len(m['files'])} files, depth {pack['depth_m']} m, move: {pack['camera_move']}")

# In, matching plate: the pack's own beauty video stands in for a faithful generation.
src = os.path.join(d, "beauty.mp4")
os.makedirs(os.path.join(ws, "gen"), exist_ok=True)
with open(src, "rb") as a, open(os.path.join(ws, "gen", "S01_good.mp4"), "wb") as b:
    b.write(a.read())
ing = tool("plate_ingest", path="gen/S01_good.mp4", name="S01_good", shot="S01")
assert ing["frames"] == 24 and ing["vs_pack"]["ok"], ing
good = tool("continuity_check", shot="S01", clip="S01_good")
assert good["verdict"] == "pass", json.dumps(good, indent=1)
assert good["recommendation"].startswith("use_blender_camera"), good
assert good["frames"]["start"]["structure_kept"] > 0.8, good

# In, drifted plate: same set from another camera (what a model that ignored the previs gives back).
tool("set_camera", location=[6, -5, 4], target=[0, 1, 0.5], lens_mm=24)
tool("render_animation", video="gen/S01_bad.mp4", engine="workbench", start=1, end=24, width=960, height=540)
tool("plate_ingest", path="gen/S01_bad.mp4", name="S01_bad", shot="S01", conform=False)
bad = tool("continuity_check", shot="S01", clip="S01_bad")
assert bad["verdict"] == "fail", json.dumps(bad, indent=1)
assert bad["recommendation"].startswith("solve_camera"), bad
assert bad["frames"]["start"]["structure_kept"] < 0.5, bad
print("structure kept: good", good["frames"]["start"]["structure_kept"], "bad", bad["frames"]["start"]["structure_kept"])

# clip_load with fps used to fail (MovieClip.fps is read-only); the scene takes it now.
tool("clip_load", path="plates/S01_good/S01_good_0001.png", name="fps_check", fps=25)
assert tool("describe", target="scene/render")["values"]["fps"] == 25

# Cinema tier at a tiny size: Cycles beauty and the metric depth EXR.
cin = tool("handoff_pack", shot="S03", tier="cinema", width=320, height=180, samples=4, frames=[1, 2],
           controls=["beauty", "depth", "camera"])
mc = json.load(open(os.path.join(ws, "handoff", "S03", "handoff.json")))
assert any(f["kind"] == "depth_metric" for f in mc["files"]) and cin["size"] == [320, 180], mc["files"]

# A 24/1.001 shot must keep its rate through both encoding and conforming a returned plate.
def check_video(shot, kind):
    path = os.path.join(ws, "handoff", shot, kind + ".mp4")
    stream, = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames", "-show_entries",
        "stream=avg_frame_rate,nb_read_frames", "-of", "json", path]))["streams"]
    print(shot, kind, stream)
    assert stream["avg_frame_rate"] == "24000/1001" and int(stream["nb_read_frames"]) == 3, stream


tool("set_props", target="scene/render", props={"fps": 24, "fps_base": 1.001})
kinds = ["beauty", "depth", "normal", "edges", "pose"]
tool("handoff_pack", shot="Fractional", frames=[1, 3], tier="draft", width=320, height=180,
     engine="workbench", sequence=True, controls=kinds)
manifest = json.load(open(os.path.join(ws, "handoff", "Fractional", "handoff.json")))
assert manifest["fps"] == 23.976 and manifest["duration_s"] == 0.1251, manifest
if shutil.which("ffprobe"):
    for kind in kinds:
        check_video("Fractional", kind)
else:
    print("SKIP decoded video rate and frame count (ffprobe unavailable)")
tool("render_settings", fps=30)
source = "handoff/Fractional/beauty.mp4"
plate = tool("plate_ingest", path=source, name="Fractional", shot="Fractional")
assert plate["fps"] == 23.976 and plate["frames"] == 3 and plate["vs_pack"]["ok"], plate
assert sorted(os.listdir(os.path.join(ws, "plates", "Fractional"))) == [
    "Fractional_0001.png", "Fractional_0002.png", "Fractional_0003.png"]
rate = tool("describe", target="scene/render")["values"]
assert (rate["fps"], rate["fps_base"]) == (24, 1.001), rate
if shutil.which("ffprobe"):
    # The rounded RNA display can hide a base just below 1.001 that encodes at 24/1.
    tool("handoff_pack", shot="Conformed", tier="draft", engine="workbench", sequence=True, controls=["beauty"],
         width=320, height=180)
    check_video("Conformed", "beauty")
tool("render_settings", fps=30)
tool("plate_ingest", path=source, name="KeepRate", conform=False)
rate = tool("describe", target="scene/render")["values"]
assert (rate["fps"], rate["fps_base"]) == (30, 1.0), rate
fmt = tool("continuity_check", shot="S01", clip="KeepRate")["format"]
assert fmt["fps"] == [24, 23.976] and not fmt["fps_ok"], fmt

# A small product with repeated ports and printed marks on a plain desk. Lens shift moves the picture by
# a known amount, so the measured shift has a right answer. The old measurement said 49% for no shift.
tool("reset_scene")
tool("add_primitive", kind="plane", name="Desk", size=14)
tool("set_material", name="Desk", base_color=[0.4, 0.25, 0.12, 1], roughness=0.6)
tool("add_primitive", kind="cube", name="Bar", size=1, location=[0, 0, 0.15], scale=[0.8, 2.1, 0.3])
tool("add_modifier", name="Bar", kind="bevel", width=0.06, segments=4)
tool("set_material", name="Bar", base_color=[0.02, 0.02, 0.02, 1], roughness=0.2)
for i in range(7):
    y = -0.75 + 0.24 * i
    for part, size, x, z, color in (("Shell", [0.34, 0.13, 0.05], 0.15, 0.31, [0.02, 0.02, 0.02, 1]),
                                    ("Port", [0.26, 0.05, 0.07], 0.15, 0.315, [0.1, 0.3, 0.8, 1])):
        tool("add_primitive", kind="cube", name=f"{part}{i}", size=1, location=[x, y, z], scale=size)
        tool("set_material", name=f"{part}{i}", base_color=color, roughness=0.3)
tool("add_light", kind="sun", name="Sun", energy=3, rotation_deg=[35, 20, 0])
tool("set_world", color=[0.7, 0.8, 0.9], strength=0.5)
tool("set_camera", location=[1.95, -6.6, 6.0], target=[0, 0, 0.1], lens_mm=45)
tool("handoff_pack", shot="Ports", frames=[1, 2], tier="draft", engine="workbench", width=1360, height=768,
     controls=["beauty", "depth", "normal", "edges"])
# What a video model adds: print around and beside the ports that the geometry controls never showed.
for i in range(7):
    y = -0.75 + 0.24 * i
    for part, size, x in (("Rim", [0.42, 0.18, 0.004], 0.15), ("Print", [0.05, 0.1, 0.004], -0.2),
                          ("Line", [0.12, 0.015, 0.004], -0.1)):
        tool("add_primitive", kind="cube", name=f"{part}{i}", size=1, location=[x, y, 0.3], scale=size)
        tool("set_material", name=f"{part}{i}", base_color=[0.9, 0.9, 0.9, 1], roughness=0.4)


def shifted(name, sx, sy):
    """Check a render moved by (sx, sy) of the frame, right and up. Returns the report and the worst error."""
    tool("camera_lens", camera="Camera", shift=[-sx, -sy * 768 / 1360])
    tool("render", output=f"gen/{name}.png", width=1360, height=768, engine="cycles", samples=8)
    r = tool("continuity_check", shot="Ports", image=f"gen/{name}.png", against="start")
    got = r["frames"]["start"]["framing_shift"]
    print(f"{name}: true shift {[sx, sy]}, measured {got}, {r['verdict']}")
    return r, max(abs(got[0] - sx), abs(got[1] - sy))


still, still_error = shifted("ports_still", 0, 0)
moved = [shifted(f"ports_moved{i}", sx, sy) for i, (sx, sy) in enumerate([(0.08, 0), (0, -0.1), (-0.12, 0.08)])]
# The same product on a desk whose grain has stronger edges than the product.
tool("node_graph", tree="materials/Wood", create=True, clear=True,
     nodes=[{"name": "Grain", "type": "ShaderNodeTexWave", "inputs": {"Scale": 20, "Distortion": 3, "Detail": 4}},
            {"name": "Wood", "type": "ShaderNodeMixRGB",
             "inputs": {"Color1": [0.5, 0.3, 0.14, 1], "Color2": [0.12, 0.06, 0.03, 1]}},
            {"name": "Surface", "type": "ShaderNodeBsdfPrincipled"},
            {"name": "Out", "type": "ShaderNodeOutputMaterial"}],
     links=[{"from": ["Grain", "Fac"], "to": ["Wood", "Fac"]}, {"from": ["Wood", "Color"], "to": ["Surface", "Base Color"]},
            {"from": ["Surface", "BSDF"], "to": ["Out", "Surface"]}])
tool("set_props", target="objects/Desk", props={"active_material": {"ref": "materials/Wood"}})
grain = [shifted("grain_still", 0, 0), shifted("grain_moved", 0.08, -0.04)]
worst_shift_error = max([still_error] + [e for _, e in moved + grain])
assert worst_shift_error <= 0.02, worst_shift_error  # the checker warns at 0.03; one step of its grid is 0.007
assert still["verdict"] == "pass", json.dumps(still, indent=1)
assert all(r["verdict"] == "fail" for r, _ in moved), json.dumps([r for r, _ in moved], indent=1)

# Refusals.
tool("handoff_pack", ok=False, shot="../x")
tool("handoff_pack", ok=False, shot="S02", controls=["python"])
tool("plate_ingest", ok=False, path="../etc/passwd.mp4", name="x")
tool("continuity_check", ok=False, shot="NoSuchShot", clip="S01_good")
p.stdin.close()
p.wait(timeout=60)
print("HANDOFF PASS")
