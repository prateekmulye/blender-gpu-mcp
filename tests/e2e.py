"""End-to-end: drive `blender-gpu-mcp serve` over MCP stdio and make a model and a sprite atlas.

    BLENDER_PATH=... python3 tests/e2e.py target/debug/blender-gpu-mcp OUT_DIR
(In CI/containers BLENDER_PATH can be tests/fake-blender.sh with BPY_PYTHON set.)
Uses only the standard library.
"""
import json, os, subprocess, sys

exe, ws = sys.argv[1], os.path.abspath(sys.argv[2])
os.makedirs(ws, exist_ok=True)
p = subprocess.Popen([exe, "serve", "--workspace", ws], stdin=subprocess.PIPE,
                     stdout=subprocess.PIPE, text=True)
n = 0
def rpc(method, params=None, notify=False):
    global n
    msg = {"jsonrpc": "2.0", "method": method, "params": params or {}}
    if not notify:
        n += 1; msg["id"] = n
    p.stdin.write(json.dumps(msg) + "\n"); p.stdin.flush()
    if notify:
        return None
    return json.loads(p.stdout.readline())

def tool(tool_name, ok=True, **args):
    name = tool_name
    r = rpc("tools/call", {"name": name, "arguments": args})["result"]
    text = r["content"][0]["text"]
    if r["isError"] == ok:
        raise SystemExit(f"{name}: expected {'success' if ok else 'error'}, got: {text[:500]}")
    print(f"{'ok ' if ok else 'err'} {name}: {text.splitlines()[0][:120]}")
    return r

def data(r):
    """Replies are compact JSON text (structuredContent only with --structured)."""
    assert "structuredContent" not in r, "structuredContent should be off by default"
    return json.loads(r["content"][0]["text"])

init = rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "e2e", "version": "0"}})
assert init["result"]["protocolVersion"] == "2025-06-18", init
assert init["result"]["capabilities"]["tools"]["listChanged"] is True, init
rpc("notifications/initialized", notify=True)
names = [t["name"] for t in rpc("tools/list")["result"]["tools"]]
assert "export_model" in names and "render_sprites" in names, names
assert not any("python" in x or "exec" in x for x in names), names

assert "batch" in names and "toolsets" in names, names
listed = len(json.dumps(rpc("tools/list")["result"]))
print(f"tools/list is {listed} bytes")

st = data(tool("blender_status"))
assert st["server"]["telemetry"] is False and st["server"]["raw_python"] is False
tool("reset_scene")
tool("add_primitive", kind="cube", name="Crate", size=1, location=[0, 0, 0.5])
tool("add_modifier", name="Crate", kind="bevel", width=0.06, segments=3)
tool("set_material", name="Crate", base_color=[0.75, 0.45, 0.15, 1], roughness=0.7)
tool("add_primitive", kind="ico_sphere", name="Gem", size=0.45, location=[0, 0, 1.3])
tool("set_material", name="Gem", base_color=[0.2, 0.7, 1, 1], emission_color=[0.2, 0.7, 1, 1],
     emission_strength=3, transmission=0.5, dispersion=0.3, thin_film_thickness=300)
tool("shade", name="Gem", mode="smooth")
# one round trip for three scene steps
b = tool("batch", steps=[
    {"tool": "add_light", "args": {"kind": "sun", "name": "Sun", "energy": 3}},
    {"tool": "set_world", "args": {"color": [0.08, 0.08, 0.12], "strength": 0.7}},
    {"tool": "set_camera", "args": {"location": [3.5, -3.5, 2.6], "target": [0, 0, 0.7]}},
])
assert b["content"][0]["text"].count("\n") >= 2, b
# a failing step stops the batch and the batch reports an error
bad = tool("batch", ok=False, steps=[{"tool": "transform", "args": {"name": "Nope"}}, {"tool": "reset_scene"}])
assert "reset_scene" not in bad["content"][0]["text"] or "skipped" in bad["content"][0]["text"], bad
tool("batch", ok=False, steps=[{"tool": "batch", "args": {"steps": [{"tool": "gpu_info"}]}}])
# floats come back rounded: no 0.30000001192092896 noise
lo = tool("list_objects")["content"][0]["text"]
assert "0000001" not in lo and "9999999" not in lo, lo[:400]
ts = tool("toolsets")["content"][0]["text"]
assert "core" in ts, ts
tool("toolsets", ok=False, enable=["no_such_set"])
tool("set_timeline", frame_start=1, frame_end=24, fps=12)
tool("keyframe", name="Gem", frame=1, rotation_deg=[0, 0, 0], location=[0, 0, 1.3])
tool("keyframe", name="Gem", frame=13, rotation_deg=[0, 0, 180], location=[0, 0, 1.6])
tool("keyframe", name="Gem", frame=24, rotation_deg=[0, 0, 345], location=[0, 0, 1.3])
r = tool("render", output="renders/crate.png", engine="cycles", samples=16, width=320, height=320, return_image=True, preview_size=96)
assert r["content"][1]["type"] == "image"
import base64, struct
png = base64.b64decode(r["content"][1]["data"])
w, h = struct.unpack(">II", png[16:24])
assert (w, h) == (96, 96), (w, h)
assert not os.listdir(os.path.join(ws, ".bgmcp-previews")), "preview not cleaned up"
assert data(r)["output"] == "renders/crate.png", r
tool("export_model", output="models/crate.glb", collider="convex", budget="phone")
tool("render_sprites", output="sprites/crate.png", directions=8, frame_size=64, samples=4, animation="spin", frame_start=1, frame_end=24, frame_step=6)

# sandbox: these must all fail
tool("export_model", ok=False, output="../escape.glb")
tool("export_model", ok=False, output="/tmp/escape.glb")
tool("render", ok=False, output="renders/x.png", width=100000)
tool("add_primitive", ok=False, kind="cube", name="X", python="import os")
tool("import_model", ok=False, path="models/missing.glb")
r = rpc("tools/call", {"name": "run_python", "arguments": {"code": "1"}})
assert "error" in r, r

tool("save_blend", output="crate.blend")
ls = data(tool("list_workspace"))["files"]
paths = sorted(f["path"] for f in ls)
print("\n".join(paths))
for need in ["models/crate.glb", "models/crate.asset.json", "sprites/crate.png", "sprites/crate.json", "sprites/crate.asset.json"]:
    assert need in paths, need
assert not any(x.startswith(".bgmcp") for x in paths), paths
tool("render", ok=False, output=".bgmcp-previews/x.png")
p.stdin.close(); p.wait(timeout=60)

# --structured brings back structuredContent; --toolsets limits the list
p = subprocess.Popen([exe, "serve", "--workspace", ws, "--structured"], stdin=subprocess.PIPE,
                     stdout=subprocess.PIPE, text=True)
rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "e2e", "version": "0"}})
r = rpc("tools/call", {"name": "list_workspace", "arguments": {}})["result"]
assert "structuredContent" in r, r
p.stdin.close(); p.wait(timeout=60)
print("E2E PASS")
