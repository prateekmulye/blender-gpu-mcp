"""Character motion through the real MCP server, the way a client uses it:
make a character, walk it, bring in motion capture, talk, render, export.

    BLENDER_PATH=... python3 tests/motion.py target/debug/blender-gpu-mcp OUT_DIR
Standard library only. tests/motion_blender.py checks the numbers; this checks
schemas, file limits, refusals and the exported GLB."""
# proof: {exe} {ws}
import json, math, os, shutil, struct, subprocess, sys, tempfile, wave

exe, ws = sys.argv[1], os.path.realpath(sys.argv[2])
if not ws.startswith((os.path.realpath(tempfile.gettempdir()) + os.sep, "/tmp/", "/private/tmp/")):
    sys.exit(f"refusing to use {ws!r}: pass a new folder under the temp dir")
shutil.rmtree(ws, ignore_errors=True)
os.makedirs(f"{ws}/mocap")
os.makedirs(f"{ws}/audio")


class Server:
    def __init__(self):
        self.p = subprocess.Popen([exe, "serve", "--workspace", ws, "--no-resume", "--toolsets", "core,motion,animation,render"],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.n = 0
        self.rpc("initialize", {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "motion-check", "version": "0"}})

    def rpc(self, method, params):
        self.n += 1
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params}) + "\n")
        self.p.stdin.flush()
        while True:
            m = json.loads(self.p.stdout.readline())
            if m.get("id") == self.n:
                return m

    def __call__(self, tool, ok=True, **args):
        r = self.rpc("tools/call", {"name": tool, "arguments": args})
        r = r.get("result") or {"isError": True, "content": [{"text": json.dumps(r["error"])}]}
        text = r["content"][0]["text"]
        print(f"{'err' if r['isError'] else 'ok '} {tool}: {text.splitlines()[0][:170]}")
        assert r["isError"] != ok, f"{tool}: expected {'success' if ok else 'a refusal'}: {text[:600]}"
        try:
            return json.loads(text)
        except ValueError:
            return text


def stick_bvh(path, frames=60):
    """A tiny centimeter skeleton in mid-walk, with common joint names."""
    leg = lambda s, x: (f"JOINT {s}UpLeg {{ OFFSET {x} -4 0 CHANNELS 3 Zrotation Xrotation Yrotation JOINT {s}Leg {{ OFFSET 0 -42 0.5 CHANNELS 3 Zrotation Xrotation Yrotation "
                        f"JOINT {s}Foot {{ OFFSET 0 -41 -1 CHANNELS 3 Zrotation Xrotation Yrotation End Site {{ OFFSET 0 -7 13 }} }} }} }} ")
    arm = lambda s, x: (f"JOINT {s}Arm {{ OFFSET {17 * x} 18 0 CHANNELS 3 Zrotation Xrotation Yrotation JOINT {s}ForeArm {{ OFFSET {28 * x} 0 0 CHANNELS 3 Zrotation Xrotation Yrotation "
                        f"End Site {{ OFFSET {25 * x} 0 0 }} }} }} ")
    text = ("HIERARCHY ROOT Hips { OFFSET 0 0 0 CHANNELS 6 Xposition Yposition Zposition Zrotation Xrotation Yrotation " + leg("Left", 9) + leg("Right", -9)
            + "JOINT Spine { OFFSET 0 28 0 CHANNELS 3 Zrotation Xrotation Yrotation " + arm("Left", 1) + arm("Right", -1)
            + "JOINT Head { OFFSET 0 28 0 CHANNELS 3 Zrotation Xrotation Yrotation End Site { OFFSET 0 20 0 } } } }")
    for word in ("ROOT", "JOINT", "OFFSET", "CHANNELS", "End", "{", "}"):
        text = text.replace(f" {word}", f"\n{word}")
    rows = []
    for i in range(frames):
        a = 28 * math.sin(i / 30 * 2 * math.pi)
        b = [max(0, 30 * math.sin(i / 30 * 2 * math.pi + s)) for s in (1.2, 1.2 + math.pi)]
        rows.append([0, 92, i * 4] + [0, 0, 0] + [0, -a, 0, 0, b[0], 0, 0, 0, 0] + [0, a, 0, 0, b[1], 0, 0, 0, 0] + [0, 0, 0] + [-70, 0, 0, 0, 0, 0] + [70, 0, 0, 0, 0, 0] + [0, 0, 0])
    with open(path, "w") as f:
        f.write(text + f"\nMOTION\nFrames: {frames}\nFrame Time: 0.0333333\n" + "\n".join(" ".join(f"{v:.4f}" for v in r) for r in rows) + "\n")


def voice(path, rate=16000):
    """Two buzzy vowels with a gap: enough for the mouth to open twice."""
    x = []
    for on, f in ((0, 0), (1, 700), (0, 0), (1, 350), (0, 0)):
        for i in range(int(rate * 0.3)):
            t = i / rate
            x.append(on * 0.5 * math.exp(-(t * 120 % 1) * 6) * math.sin(2 * math.pi * f * t))
    with wave.open(path, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes(struct.pack(f"<{len(x)}h", *(int(v * 32000) for v in x)))


def glb(path):
    b = open(path, "rb").read()
    n = struct.unpack("<I", b[12:16])[0]
    return json.loads(b[20:20 + n]), b[28 + n:]


stick_bvh(f"{ws}/mocap/walk.bvh")
voice(f"{ws}/audio/line.wav")
s = Server()
s("reset_scene")
s("biped_new", name="Ann", height=1.7)
s("biped_new", ok=False, name="Ann")
walk = s("gait_cycle", armature="Ann", style="walk", name="Walk")
assert walk["loop"] and walk["slide_cm"] < 0.1, walk
s("gait_cycle", ok=False, armature="Ann", style="moonwalk")
s("gait_cycle", armature="Ann", style="walk", name="Loaded", carry={"kg": 12, "where": "back"}, push={"left": 0.05})
s("gait_cycle", ok=False, armature="Ann", carry={"kg": 500})
s("gait_cycle", ok=False, armature="Ann", carry={"where": "back"})
s("gait_cycle", ok=False, armature="Ann", speed=99)
played = s("clip_use", armature="Ann", clip="Walk", start=1, repeat=2)
assert played["travel_m"] > 1

s("biped_new", name="Eve", height=1.6, location=[5, 0, 0])
route = s("walk_path", armature="Eve", points=[[5, -3], [7, -5]], name="Route")
assert route["slide_cm"] < 0.1, route
s("walk_path", ok=False, armature="Eve", points=[[5, 0]])
s("walk_path", ok=False, armature="Eve", points=[[5, -3]], speed=9, style="walk")
s("clip_use", armature="Eve", clip="Route", start=1)
look = s("look_at", armature="Eve", start=1, end=100, targets=[{"at": [9, -6, 1.5]}, {"frame": 60, "ahead": True}])
assert look["eyes"] == "bones" and look["off_target_deg"] < 2, look
s("look_at", ok=False, armature="Eve", start=1, end=100, targets=[{"at": [5, 9, 1.5]}])
s("look_at", ok=False, armature="Eve", targets=[{"frame": 1}])
s("delete_object", name="Eve")
s("delete_object", name="EveBody")
s("delete_object", name="EveHead")

got = s("motion_import", path="mocap/walk.bvh", onto="Ann", name="Mocap")
assert got["armature"] == "Ann" and got["units"] == "centimeters", got
assert got["arm_direction_error_deg"] < 1 and "no planted feet" in got["warnings"][0], got  # these legs swing in the air
s("motion_import", ok=False, path="../outside.bvh")
s("motion_import", ok=False, path="/etc/passwd")
s("motion_import", ok=False, path="audio/line.wav")
s("rig_map", armature="Ann")
s("rig_map", ok=False, armature="Ann", map={"wing": "hips"})
loop = s("clip_edit", armature="Ann", clip="Mocap", loop="auto", in_place=True, name="Loop")
assert loop["loop"] and loop["in_place"], loop
info = s("motion_info", clip="Loop", armature="Ann")
assert info["measured"]["seam_deg"] < 0.1, info
s("foot_lock", ok=False, armature="Ann", clip="Nope")
s("motion_info", ok=False, clip="Nope")
s("clip_edit", ok=False, armature="Ann", clip="Mocap")
s("clip_use", ok=False, armature="Ann", clip="Mocap", repeat=3)

s("biped_new", name="Tall", height=2.2, build=1.3, location=[2, 0, 0], heading_deg=90, body=False)
s("gait_cycle", armature="Ann", style="walk", in_place=False, name="WalkGo")
moved = s("clip_retarget", clip="WalkGo", source="Ann", target="Tall", name="TallGo")
assert moved["slide_cm"]["after"] < 0.1 and moved["arm_direction_error_deg"] < 1, moved
s("clip_retarget", ok=False, clip="WalkGo", source="Ann", target="Ann")
locked = s("foot_lock", armature="Tall", clip="TallGo", name="TallLocked")
assert locked["slide_cm"]["after"] < 0.1, locked
s("delete_object", name="Tall")
assert {c["clip"] for c in s("motion_info")["clips"]} >= {"Walk", "Mocap", "Loop"}

spoken = s("lip_sync", object="AnnHead", audio="audio/line.wav", start=1)
assert "jaw_open" in spoken["moved"] and spoken["sound"], spoken
s("lip_sync", ok=False, object="AnnHead", audio="mocap/walk.bvh")
s("lip_sync", ok=False, object="AnnBody", audio="audio/line.wav")
s("face_keys", object="AnnHead", keys=[{"frame": 1, "expression": "neutral"}, {"frame": 20, "expression": "happy"}], blinks={"start": 1, "end": 48, "every_seconds": 1})
s("face_keys", ok=False, object="AnnHead", keys=[{"frame": 1, "controls": {"jaw_open": 3}}])

s("add_primitive", kind="uv_sphere", name="Mask", location=[0, 0, 5], segments=64)
made = s("face_setup", object="Mask", landmarks={"mouth": [0, -0.95, 4.7], "mouth_width": 0.5})
assert "jaw_open" in json.dumps(made), made
s("face_setup", ok=False, object="Mask", landmarks={"mouth": [0, -1, 4.7]})
s("delete_object", name="Mask")

s("export_model", output="models/walker.glb", animations=True)
g, data = glb(f"{ws}/models/walker.glb")
assert g["skins"] and any(p.get("targets") for m in g["meshes"] for p in m["primitives"]), "the GLB lost its skin or face shapes"
moving = {c["target"]["path"] for a in g["animations"] for c in a["channels"]}
assert {"rotation", "translation", "weights"} <= moving, moving
print("glb:", [a["name"] for a in g["animations"]], sorted(moving))
s("save_blend", output="ann.blend")
s.p.stdin.close()
s.p.wait(timeout=60)
print("MOTION OK")
