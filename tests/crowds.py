"""Crowds through the real MCP server, the way a client uses them: animals, a
cast, a street, a herd, a flock, a close-up, a render, an export.

    BLENDER_PATH=... python3 tests/crowds.py target/debug/blender-gpu-mcp OUT_DIR
Standard library only. tests/crowd_blender.py checks the numbers; this checks
schemas, refusals, a real render and the exported GLB."""
# proof: {exe} {ws}
import json, os, shutil, struct, subprocess, sys, tempfile

exe, ws = sys.argv[1], os.path.realpath(sys.argv[2])
if not ws.startswith((os.path.realpath(tempfile.gettempdir()) + os.sep, "/tmp/", "/private/tmp/")):
    sys.exit(f"refusing to use {ws!r}: pass a new folder under the temp dir")
shutil.rmtree(ws, ignore_errors=True)
os.makedirs(ws)


class Server:
    def __init__(self):
        self.p = subprocess.Popen([exe, "serve", "--workspace", ws, "--no-resume", "--toolsets", "core,crowds,motion,animation,render"],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.n = 0
        self.rpc("initialize", {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "crowd-check", "version": "0"}})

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


def glb(path):
    b = open(path, "rb").read()
    n = struct.unpack("<I", b[12:16])[0]
    return json.loads(b[20:20 + n])


s = Server()
s("reset_scene")
s("render_settings", frame_range=[1, 96], fps=24)

deer = s("creature_new", kind="quadruped", name="Deer", size=1.1, location=[50, 0, 0], color=[0.35, 0.2, 0.1, 1])
assert [c["clip"] for c in deer["clips"]] == ["DeerGraze", "DeerWalk", "DeerTrot", "DeerGallop"], deer
s("creature_new", kind="bird", name="Gull", location=[53, 0, 0])
s("creature_new", ok=False, kind="bird", name="Gull")
s("creature_new", ok=False, kind="dragon", name="Smaug")
s("creature_new", ok=False, kind="fish", name="Cod", size=900)

s("biped_new", name="Ann", height=1.7, location=[56, 0, 0], face=False)
people = s("crowd_cast", name="People", members=[{"object": "Ann"}], poses=32,
           colors=[{"material": "AnnTop", "choices": [[0.8, 0.1, 0.1, 1], [0.1, 0.3, 0.8, 1]]}])
assert people["members"][0]["stands_still"] and len(people["members"][0]["clips"]) >= 5, people
s("crowd_cast", name="Animals", members=[{"object": "Deer"}], poses=32)
s("crowd_cast", name="Gulls", members=[{"object": "Gull", "clips": ["GullFlap", "GullGlide"]}], poses=32)
s("crowd_cast", ok=False, name="People", members=[{"object": "Ann"}])
s("crowd_cast", ok=False, name="More", members=[{"object": "Nobody"}])
s("crowd_cast", ok=False, name="More", members=[{"object": "Ann", "clips": ["DeerWalk"]}])
s("crowd_cast", ok=False, name="More", members=[{"object": "Ann"}], poses=4)

s("add_primitive", kind="cube", name="Kiosk", location=[0, 0, 1], size=2)
street = dict(name="Street", cast="People", obstacles=["Kiosk"], seed=2, groups=[
    {"count": 12, "start": {"center": [-7, 0, 0], "radius": 4}, "route": [[8, 0, 0]]},
    {"count": 12, "start": {"center": [7, 0, 0], "size": [6, 8, 0]}, "route": [[-8, 0, 0]], "speed": 1.4}])
made = s("crowd_new", **street)
assert made["agents"] == 24 and made["frames"] == [1, 96] and made["frames_with_contact"] == 0 and made["closest_gap_cm"] > 0, made
s("crowd_new", ok=False, **street)
again = s("crowd_new", replace=True, **street)
assert again == made, "the same seed made another crowd"
s("crowd_new", ok=False, name="Bad", cast="Nobody", groups=street["groups"])
s("crowd_new", ok=False, name="Bad", cast="People", groups=[{"count": 9000, "start": {"radius": 5}}])
s("crowd_new", ok=False, name="Bad", cast="People", groups=[{"count": 300, "start": {"radius": 2}}])
s("crowd_new", ok=False, name="Bad", cast="People", kind="mob", groups=street["groups"])
s("crowd_new", ok=False, name="Bad", cast="People", groups=[{"count": 5, "start": {"radius": 5}, "path": [[1, 0, 0]]}])

s("add_primitive", kind="cube", name="Wolf", location=[-9, 40, 0.5], size=1)
herd = s("crowd_new", name="Herd", cast="Animals", kind="herd", threats=[{"object": "Wolf", "radius": 9}], groups=[{"count": 10, "start": {"center": [0, 40, 0], "radius": 6}}])
assert herd["alarmed_share"] > 0.2 and herd["frames_with_contact"] == 0, herd
flock = s("crowd_new", name="Flock", cast="Gulls", kind="flock", tune={"cohesion": 1.5}, groups=[{"count": 60, "start": {"center": [-20, 80, 12], "radius": 6}, "route": [[40, 80, 12]]}])
assert flock["frames_with_contact"] == 0 and flock["speed_mps"]["mean"] > 3, flock

all_ = s("crowd_info")
assert {c["crowd"] for c in all_["crowds"]} == {"Street", "Herd", "Flock"} and len(all_["casts"]) == 3, all_
one = s("crowd_info", crowd="Street", near={"point": [0, -4, 0], "frame": 48, "count": 2})
assert len(one["near"]) == 2 and one["closest_gap_cm"] == made["closest_gap_cm"], one
s("crowd_info", ok=False, crowd="Kiosk")
s("crowd_info", ok=False, crowd="Street", near={"count": 3})

hero = one["near"][0]["agent"]
s("crowd_promote", ok=False, crowd="Street")
s("crowd_promote", ok=False, crowd="Street", agents=[99])
close = s("crowd_promote", crowd="Street", agents=[hero], prefix="Hero")
assert close["promoted"][0]["foot_slide_cm"] < 0.1, close
s("crowd_promote", ok=False, crowd="Street", agents=[hero])
assert s("crowd_info", crowd="Street")["promoted"] == [hero]

s("set_camera", location=[0, -16, 6], target=[0, 0, 1])
s("add_light", kind="sun", name="Sun", energy=3)
s("render", output="renders/street.png", engine="workbench", width=320, height=180)
assert os.path.getsize(f"{ws}/renders/street.png") > 8000, "the render is empty"

s("export_model", output="models/hero.glb", objects=[f"Hero{hero}", *close["promoted"][0]["meshes"]], animations=True)
g = glb(f"{ws}/models/hero.glb")
assert g["skins"] and [a["name"] for a in g["animations"]] == [f"Hero{hero}Path"] and len(g["animations"][0]["channels"]) > 20, "the character must bring its own path and no other clip"
print("crowds: all checks passed")
