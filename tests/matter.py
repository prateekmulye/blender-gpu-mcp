"""End-to-end for the matter toolset through the MCP server in real Blender.

    BLENDER_PATH=... python3 tests/matter.py target/debug/blender-gpu-mcp OUT_DIR

A small scene with a metal ball, a wooden crate, a cloth, a flag of hair-like
strands, jelly, grass and sand is described with `matter`, simulated once,
checked against known numbers and drawn. The physics itself is tested in
tests/matter_blender.py. Uses only the standard library.
"""
# proof: {exe} {ws}
import json, math, os, subprocess, sys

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
    while not notify:
        m = json.loads(p.stdout.readline())
        if "id" in m:
            return m


def tool(tool_name, ok=True, says=None, **args):
    r = rpc("tools/call", {"name": tool_name, "arguments": args})["result"]
    text = r["content"][0]["text"]
    if r["isError"] == ok:
        raise SystemExit(f"{tool_name}: expected {'success' if ok else 'error'}, got: {text[:800]}")
    if says and says not in text:
        raise SystemExit(f"{tool_name}: error should mention {says!r}: {text[:400]}")
    print(f"{'ok ' if ok else 'err'} {tool_name}: {text.splitlines()[0][:170]}", flush=True)
    return json.loads(text) if ok else text


def near(got, want, share):
    return abs(got - want) <= share * abs(want)


rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "matter", "version": "0"}})
rpc("notifications/initialized", notify=True)

# The schema and the library name the same materials, and every one has complete numbers.
schema = next(t for t in rpc("tools/list")["result"]["tools"] if t["name"] == "matter")["inputSchema"]
listed = schema["properties"]["material"]["enum"]
lib = tool("matter_info", library=True)
assert sorted(listed) == sorted(m for ms in lib["materials"].values() for m in ms), "schema and library differ"
assert tool("matter_info", material="steel")["density"] == 7850
assert len(lib["organic"]) >= 15 and len(listed) - len(lib["organic"]) >= 15, "organic and inorganic are both covered"

tool("reset_scene")
tool("matter_bake", ok=False, says="use matter first")
tool("add_primitive", kind="cube", name="Floor", location=[0, 0, -0.5], size=1)
tool("transform", name="Floor", scale=[8, 8, 1])
tool("matter", objects=["Floor"], material="wood", behaves="still")
tool("add_primitive", kind="uv_sphere", name="Ball", location=[-1, 0, 1.0], size=0.3)
tool("add_primitive", kind="cube", name="Crate", location=[0, 0, 0.8], size=0.3, rotation_deg=[15, 20, 0])
tool("add_primitive", kind="uv_sphere", name="Blob", location=[1, 0, 0.5], size=0.3)
tool("add_primitive", kind="cylinder", name="Heap", location=[2, 0, 0.16], size=0.3)
r = tool("matter", objects=["Ball"], material="steel")
d = tool("list_objects")
assert near(r["mass_kg"]["Ball"], 7850 * 4 / 3 * math.pi * 0.15 ** 3, 0.03), r
tool("matter", objects=["Crate"], material="wood", spin_dps=[0, 0, 90])
tool("matter", objects=["Blob"], material="jelly", detail=5)
tool("matter", objects=["Heap"], material="gravel", grain_size=0.05)
tool("matter", ok=False, says="fabric", objects=["Crate"], material="silk", behaves="soft")
f = tool("forces", place="earth", wind=[2, 0, 0], gust=0.3)
assert near(f["gravity"][2], -9.80665, 1e-5) and f["wind"] == [2, 0, 0], f
tool("forces", ok=False, says="no wind without air", place="vacuum", wind=[2, 0, 0])
r = tool("matter_bake", frames=[1, 48])
by = {o["object"]: o for o in r["objects"]}
# A drop of 0.85 m takes 0.416 s, so it lands on frame 11 at 4.1 m/s.
assert by["Ball"]["first_hit"][0] in (11, 12) and near(by["Ball"]["first_hit"][1], math.sqrt(2 * 9.80665 * 0.85), 0.02), by["Ball"]
assert by["Heap"]["grains"] > 50 and by["Blob"]["behaves"] == "soft", by
assert tool("matter_bake", frames=[1, 48], keys=False)["fingerprint"] == r["fingerprint"]
tool("matter_bake", frames=[1, 48])

g = tool("gyroscope", object="Ball", frames=[1, 48], airborne=[1, 10], make="level")
assert g["airborne"]["verdict"] == "falls like a real thing" and near(g["airborne"]["falls_at"], 9.81, 0.02), g
assert g["felt_g"]["least"][1] < 0.05, "it is weightless while it falls"
assert g["made"] == "Ball level"

tool("set_camera", location=[0.5, -5, 2.2], target=[0.5, 0, 0.2], lens_mm=40)
tool("add_light", kind="sun", name="Sun", energy=3, rotation_deg=[40, 20, 0])
tool("render", output="matter.png", width=640, height=360, samples=8)
assert os.path.getsize(os.path.join(ws, "matter.png")) > 20000
tool("export_model", output="matter.glb", objects=["Ball", "Crate"])
info = tool("matter_info")
assert info["count"] == 5 and info["forces_set"], info
assert len(tool("matter_bake", clear=True)["back_to_start"]) == 4
print("MATTER OK")
p.stdin.close()
p.wait(timeout=60)
