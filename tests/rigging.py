"""Character rigging through the real MCP server, the way a client uses it:
rig a character, pose it, put a walk on the controls and change it, drive a door,
keep a pose, and export for a game.

    BLENDER_PATH=... python3 tests/rigging.py target/debug/blender-gpu-mcp OUT_DIR
Standard library only. tests/rig_blender.py checks the numbers; this checks
schemas, file limits, refusals and what a client is told."""
# proof: {exe} {ws}
import json, os, shutil, struct, subprocess, sys, tempfile

exe, ws = sys.argv[1], os.path.realpath(sys.argv[2])
if not ws.startswith((os.path.realpath(tempfile.gettempdir()) + os.sep, "/tmp/", "/private/tmp/")):
    sys.exit(f"refusing to use {ws!r}: pass a new folder under the temp dir")
shutil.rmtree(ws, ignore_errors=True)
os.makedirs(ws)


class Server:
    def __init__(self):
        self.p = subprocess.Popen([exe, "serve", "--workspace", ws, "--no-resume", "--toolsets", "core,advanced,animation,motion,rigging"],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.n = 0
        self.rpc("initialize", {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "rigging-check", "version": "0"}})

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
            return json.JSONDecoder().raw_decode(text)[0]
        except ValueError:
            return text


s = Server()
s("reset_scene")
s("biped_new", name="Ann", height=1.7)
built = s("control_rig", armature="Ann")
assert built["rest_moved_mm"] < 0.05 and len(built["limbs"]) == 4, built
s("control_rig", ok=False, armature="Ann")
s("control_rig", ok=False, armature="Nobody")

# pose by name
posed = s("control_keys", armature="Ann", keys=[
    {"frame": 1, "controls": {"body": {"move": [0, 0, 0]}, "hand.R": {"at": [-0.3, -0.35, 1.0]}}},
    {"frame": 20, "controls": {"body": {"move": [0, 0, -0.15]}, "hand.R": {"at": [-0.2, -0.4, 1.35]}, "fingers.R": {"set": {"fist": 0.9}}, "head": {"turn_deg": [0, 25, 0]}}}])
assert posed["frames"] == [1, 20] and "stopped_by_joint_limits" not in posed, posed
info = s("rig_info", armature="Ann")
assert info["limbs"]["arm.R"] == "ik" and {c["control"] for c in info["controls"]} >= {"hand.L", "foot.R", "body", "look"}, info["limbs"]
s("control_keys", ok=False, armature="Ann", keys=[{"frame": 1, "controls": {"tail": {"at": [0, 0, 0]}}}])
s("control_keys", ok=False, armature="Ann", keys=[{"frame": 1, "controls": {"hand.L": {"fly": 1}}}])
s("control_keys", ok=False, armature="Ann", keys=[])
switched = s("rig_switch", armature="Ann", limbs=["arm.R"], to="fk", frame=20)
assert switched["body_moved_mm"] < 0.5, switched
s("rig_switch", armature="Ann", control="hand.R", space="chest", frame=25)
s("rig_switch", ok=False, armature="Ann", limbs=["arm.R"])

# a pose for later
s("pose_library", action="save", armature="Ann", name="Punch", frame=20)
s("pose_library", action="export", export_to="poses/punch.json")
assert os.path.exists(f"{ws}/poses/punch.json")
s("pose_library", ok=False, action="export", export_to="../outside.json")
s("pose_library", ok=False, action="import", import_from="/etc/passwd")
s("pose_library", ok=False, action="import", import_from="poses/punch.json")  # the name is taken
s("pose_library", action="delete", name="Punch")
s("pose_library", action="import", import_from="poses/punch.json")
s("pose_library", action="apply", armature="Ann", name="Punch", mirror=True, frame=40)
assert s("pose_library", action="list")["total"] == 1

# a walk on the controls, changed by hand, and back
s("gait_cycle", armature="Ann", style="walk", name="Walk")
moved = s("rig_transfer", armature="Ann", to="controls", clip="Walk", name="WalkControls")
assert moved["largest_difference"]["mm"] < 1, moved
s("control_keys", armature="Ann", on_top=True, keys=[{"frame": 1, "controls": {"head": {"turn_deg": [0, 30, 0]}}}])
clip = s("rig_transfer", armature="Ann", to="clip", name="WalkLookingLeft")
assert clip["slide_cm"] < 0.1 and clip["in_place"] and clip["loop"], clip
s("rig_transfer", ok=False, armature="Ann", to="controls", clip="Missing")
s("clip_use", armature="Ann", clip="WalkLookingLeft", start=1, repeat=2)

# a door that opens as someone comes near, with data for the game
s("add_primitive", kind="cube", name="Door", size=1, location=[3, 0, 0.5])
s("add_primitive", kind="cube", name="Guest", size=0.5, location=[3, -6, 0.25])
s("custom_props", target="objects/Door", set=[{"name": "locked", "value": False}, {"name": "health", "value": 80, "min": 0, "max": 100}])
s("custom_props", ok=False, target="objects/Door", set=[{"name": "health", "value": 800, "min": 0, "max": 100}])
s("custom_props", ok=False, target="objects/Door", set=[{"name": "location", "value": 1}])
door = {"target": "objects/Door", "prop": "rotation_euler", "index": 2, "from": [{"distance": ["Door", "Guest"]}], "map": [[1, 90], [4, 0]]}
assert abs(s("driver", **door)["now"]) < 1e-3
s("driver", ok=False, **door)
s("driver", ok=False, target="objects/Door", prop="location", index=0, **{"from": [{"object": "Door", "channel": "LOC_Y"}]})
s("driver", ok=False, target="objects/Door", prop="scale", index=0, formula="1+1", **{"from": [{"object": "Guest", "channel": "LOC_Y"}]})
s("transform", name="Guest", location=[3, -1, 0.5])
again = s("driver", **door, replace=True)
assert abs(again["now"] - 90) < 0.1, again
s("export_model", output="models/scene.glb")
raw = open(f"{ws}/models/scene.glb", "rb").read()
doc = json.loads(raw[20:20 + struct.unpack("<I", raw[12:16])[0]])
nodes = {n["name"]: n for n in doc["nodes"]}
assert nodes["Door"]["extras"]["health"] == 80 and not [n for n in nodes if n.startswith(("c_", "m_"))], nodes["Door"]

assert s("control_rig", armature="Ann", remove=True)["removed_bones"] > 100
s("rig_info", ok=False, armature="Ann")
wolf = s("rigify_rig", name="Wolf", kind="wolf", height=0.9, location=[-3, 0, 0])
assert wolf["bones"] > 200 and "torso" in wolf["controls"], wolf["bones"]
s("rigify_rig", ok=False, name="Wolf")
s("rigify_rig", ok=False, name="Dragon", kind="dragon")
s.p.stdin.close()
s.p.wait(30)
print("RIGGING OK")
