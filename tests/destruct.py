"""Destruction through the real MCP server, the way a client uses it: break a
wall, bond it, hit it, record it, add debris, export it to a game engine.

    BLENDER_PATH=... python3 tests/destruct.py target/debug/blender-gpu-mcp OUT_DIR
Standard library only. tests/destruct_blender.py checks the numbers; this checks
schemas, refusals and the exported GLB."""
# proof: {exe} {ws}
import json, os, shutil, struct, subprocess, sys, tempfile

exe, ws = sys.argv[1], os.path.realpath(sys.argv[2])
if not ws.startswith((os.path.realpath(tempfile.gettempdir()) + os.sep, "/tmp/", "/private/tmp/")):
    sys.exit(f"refusing to use {ws!r}: pass a new folder under the temp dir")
shutil.rmtree(ws, ignore_errors=True)
os.makedirs(ws)


class Server:
    def __init__(self):
        self.p = subprocess.Popen([exe, "serve", "--workspace", ws, "--no-resume", "--toolsets", "core,destruct,vfx"],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.n = 0
        self.rpc("initialize", {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "destruct-check", "version": "0"}})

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
    return json.loads(b[20:20 + n]), b[28 + n:]


def floats(g, data, i):
    a = g["accessors"][i]
    v = g["bufferViews"][a["bufferView"]]
    n = a["count"] * {"SCALAR": 1, "VEC3": 3, "VEC4": 4}[a["type"]]
    return struct.unpack_from(f"<{n}f", data, v.get("byteOffset", 0) + a.get("byteOffset", 0))


s = Server()
s("reset_scene")
s("add_primitive", kind="plane", name="Floor", size=30)
s("rigid_body", objects=["Floor"], type="passive", shape="mesh")
s("add_primitive", kind="cube", name="Wall", size=1, location=[0, 0, 0.75], scale=[2, 0.2, 1.5])

made = s("fracture", object="Wall", pattern="impact", pieces=50, at=[[0, 0, 0.9]], material="concrete", inner_color=[0.6, 0.6, 0.55])
assert made["pieces"] == 50 and made["volume_error"] < 1e-3, made
s("fracture", ok=False, object="Wall")  # already broken
s("fracture", ok=False, object="Wall", pattern="lasers")
s("fracture", ok=False, object="Wall", pieces=50000)
s("fracture", ok=False, object="Floor")  # an open sheet
finer = s("fracture", group="Wall pieces", refine_at=[0, 0, 0.9], refine_radius=0.2, pieces=3)
assert finer["pieces"] > 50, finer

bonded = s("fracture_bond", group="Wall pieces", anchor=["-z"])
assert bonded["bonds"] > finer["pieces"] and bonded["anchored"] > 0, bonded
s("fracture_bond", ok=False, group="Nope")
s("fracture_bond", ok=False, group="Wall pieces", anchor=["down"])

s("impact_debris", ok=False, group="Wall pieces")  # nothing recorded yet
s("strike", at=[0, -0.1, 0.9], **{"from": [0, -5, 1.2]}, speed=14, frame=12, name="Ball")
s("strike", ok=False, at=[0, 0, 0.9])
s("strike", ok=False, kind="blast", group="Wall pieces", at=[90, 0, 0])

s("destruct_bake", ok=False, frames=[40, 1])
s("destruct_bake", ok=False, frames=[1, 9000])
tried = s("destruct_bake", frames=[1, 40], keys=False)
assert tried["bonds_torn"] > 10 and tried["moved"] > 5 and 11 <= tried["first_motion"] <= 14, tried
baked = s("destruct_bake", frames=[1, 40])
assert (baked["moved"], baked["bonds_torn"], baked["hits"]) == (tried["moved"], tried["bonds_torn"], tried["hits"]), (tried, baked)
s("destruct_bake", ok=False, frames=[1, 40])  # already keyed

# A few chips can leave the floor's edge.
debris = s("impact_debris", group="Wall pieces", chips=300, dust=40)
assert debris["chips_come_to_rest"] >= 290 and debris["from_tears"] == baked["bonds_torn"], debris
s("impact_debris", ok=False, group="Wall pieces", chips=0, dust=0)

s("add_primitive", kind="cylinder", name="Post", size=1, scale=[0.4, 0.4, 1.5], location=[3, 0, 0.75])
s("fracture", object="Post", pieces=20, material="plaster")
s("crumble", ok=False, group="Post pieces", at=[0, 0, 0], direction=[0, 0, 1])
fell = s("crumble", group="Post pieces", direction=[0, 0, -1], frame=5, speed=3)
assert fell["crumbling"] == 20 and fell["last_frame"] > 10, fell
again = s("destruct_bake", frames=[1, 40])
assert again["pieces"] == 20 and again["moved"] >= 18, again  # the wall keeps the keys it has

info = s("destruct_info")
groups = {g["group"]: g for g in info["groups"]}
assert groups["Wall pieces"]["keyed_frames"] == [1, 40] and set(groups) == {"Wall pieces", "Post pieces"}, info
assert info["debris"] == ["Wall pieces debris"], info
s("destruct_info", ok=False, verbose=True)

s("impact_debris", group="Wall pieces", remove=True)
for whole in ("Wall", "Post"):
    s("delete_object", name=whole)  # an engine does not know they are hidden
s("export_model", output="models/ruin.glb", animations=True, budget="desktop")
g, data = glb(f"{ws}/models/ruin.glb")
assert not {"Wall", "Post"} & {n["name"] for n in g["nodes"]}, "a whole original is in the export"
moved = 0
for a in g["animations"]:
    for c in a["channels"]:
        if c["target"]["path"] == "translation" and g["nodes"][c["target"]["node"]]["name"].startswith("Wall."):
            v = floats(g, data, a["samplers"][c["sampler"]]["output"])
            moved += max(abs(v[-3 + k] - v[k]) for k in range(3)) > 0.01
assert moved >= baked["moved"], (moved, baked)
print("glb: pieces that move", moved)
s("save_blend", output="ruin.blend")
s("fracture", group="Post pieces", remove=True)
s.p.stdin.close()
s.p.wait(timeout=60)
print("DESTRUCT OK")
