"""Water, fog, wet ground, caustics and substances through the real MCP server.

    BLENDER_PATH=... python3 tests/fluids.py target/debug/blender-gpu-mcp OUT_DIR
Standard library only. tests/fluids_blender.py checks the numbers; this checks
schemas, refusals, saving and the exported GLB."""
# proof: {exe} {ws}
import json, os, shutil, struct, subprocess, sys, tempfile

exe, ws = sys.argv[1], os.path.realpath(sys.argv[2])
if not ws.startswith((os.path.realpath(tempfile.gettempdir()) + os.sep, "/tmp/", "/private/tmp/")):
    sys.exit(f"refusing to use {ws!r}: pass a new folder under the temp dir")
shutil.rmtree(ws, ignore_errors=True)
os.makedirs(ws)
p = subprocess.Popen([exe, "serve", "--workspace", ws, "--no-resume", "--toolsets", "core,fluids"],
                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
n = 0


def rpc(method, params):
    global n
    n += 1
    p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": n, "method": method, "params": params}) + "\n")
    p.stdin.flush()
    while True:
        m = json.loads(p.stdout.readline())
        if m.get("id") == n:
            return m


def s(tool, ok=True, **args):
    r = rpc("tools/call", {"name": tool, "arguments": args})
    r = r.get("result") or {"isError": True, "content": [{"text": json.dumps(r["error"])}]}
    text = r["content"][0]["text"]
    print(f"{'err' if r['isError'] else 'ok '} {tool}: {text.splitlines()[0][:170]}")
    assert r["isError"] != ok, f"{tool}: expected {'success' if ok else 'a refusal'}: {text[:600]}"
    try:
        return json.loads(text)
    except ValueError:
        return text


rpc("initialize", {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "fluids-check", "version": "0"}})
s("reset_scene")
s("set_timeline", frame_start=1, frame_end=24, fps=24)
s("add_primitive", kind="uv_sphere", name="Ball", size=0.4, location=[-0.5, 0, 0.5])
s("keyframe", name="Ball", frame=1, location=[-0.5, 0, 0.5])
s("keyframe", name="Ball", frame=16, location=[-0.5, 0, -0.3])
s("add_primitive", kind="cube", name="Crate", size=0.3, location=[0.7, 0, 0.1])
s("add_primitive", kind="plane", name="Ground", size=20, location=[0, 0, -1])
s("set_material", name="Ground", base_color=[0.5, 0.45, 0.4, 1])
water = s("water_surface", size=[3, 2], depth=1, frames=[1, 24], resolution=32, bodies=["Ball"],
          floats=[{"object": "Crate", "density": 500}], store="keys")
assert 0.004 < water["level_change"] < 0.012 and abs(water["floats"]["Crate"]["share_under"] - 0.5) < 0.5, water
s("water_surface", ok=False, size=[3, 2], bodies=["Nope"])
s("water_surface", ok=False, size=[3, 2], resolution=9999)
s("water_surface", ok=False, size=[3, 2], floats=[{"object": "Crate", "density": 5000}])
s("water_surface", ok=False, size=[3, 2], store="disk")
s("export_model", output="models/pool.glb", objects=["Water", "Ball", "Crate"], animations=True, budget="desktop")
b = open(f"{ws}/models/pool.glb", "rb").read()
g = json.loads(b[20:20 + struct.unpack("<I", b[12:16])[0]])
moving = {(g["nodes"][c["target"]["node"]]["name"], c["target"]["path"]) for a in g["animations"] for c in a["channels"]}
assert ("Water", "weights") in moving and ("Crate", "translation") in moving, moving

s("optic_material", objects=["Ball"], substance="gold", roughness=0.1)
s("optic_material", ok=False, objects=["Ball"], substance="jelly")
s("optic_material", ok=False, objects=["Ground"], substance="glass")
s("wet_surface", objects=["Ground"], puddles=0.4, puddles_end=0, wetness_end=0.2, frames=[1, 24])
s("wet_surface", ok=False, objects=["Ground"], wetness=2)
s("caustics", ok=False, through=["Water"], onto=["Ground"])  # no light yet
s("add_light", name="Lamp", kind="spot", energy=5000, location=[0, 0, 20])
s("caustics", through=["Water"], onto=["Ground"])
s("fog", visibility_m=30, size=[20, 20, 5], location=[0, 0, -1], patchy=0.5, ground_layer_m=2)
s("fog", ok=False, name="No distance given")
s("fog", ok=False, visibility_m=0)
info = s("fluids_info")
assert info["waters"][0]["water"] == "Water" and not info["waters"][0]["cache_missing"], info
assert info["wet"] == ["Ground"] and info["substances"] == {"Ball": "gold", "Water": "water"}, info
assert info["caustics"] == {"through": ["Water"], "onto": ["Ground"], "lights": ["Lamp"]} and info["fogs"][0]["visibility_m"] == 30, info
s("liquid_sim", size=[0.3, 0.3, 0.4], resolution=20, frames=[1, 6], pours=[{"at": [0, 0, 0.3], "radius": 0.03, "speed": 1}], liquid="milk")
s("liquid_sim", ok=False, name="Nothing pours", size=[0.3, 0.3, 0.4])
s("liquid_sim", ok=False, fill=["Ball"], liquid="lava")
sim = s("fluids_info")["sims"][0]
assert sim["kind"] == "milk" and abs(sim["measured"][-1]["liters_in_box"] - sim["measured"][-1]["liters_put_in"]) < 0.005, sim
s("liquid_sim", remove=True)
fake = "fake-blender" in os.environ.get("BLENDER_PATH", "")
gas = s("gas_sim", ok=not fake, kind="smoke", at=[0, 0, 0.3], size=[1, 1, 2], resolution=24, frames=[1, 5])
s("gas_sim", ok=False, name="No source", kind="smoke")
if fake:
    assert "Blender app" in gas, gas
else:
    s("gas_sim", remove=True)
s("fluids_info", ok=False, verbose=True)
s("save_blend", output="pool.blend")
s("wet_surface", objects=["Ground"], remove=True)
s("caustics", through=["Water"], onto=["Ground"], remove=True)
s("water_surface", remove=True)
left = s("fluids_info")
assert not left["waters"] and not left["wet"] and not left["caustics"]["through"], left
p.stdin.close()
p.wait(timeout=60)
print("FLUIDS SERVER OK")
