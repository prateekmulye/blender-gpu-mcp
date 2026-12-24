"""Rivers, erosion, dams, a waterfall and rings through the server, added after an artist worked on the banks in plain Blender.

    BLENDER_PATH=... python3 tests/water_e2e.py target/debug/blender-gpu-mcp OUT_DIR

The hand edits and the reading of the saved files happen in Blender alone (tests/water_hands/hands.py).
Writes water.json with what it measured. Uses only the standard library.
"""
# proof: {exe} {ws}
import json
import os
import subprocess
import sys
import time

exe, ws = sys.argv[1], os.path.abspath(sys.argv[2])
os.makedirs(ws, exist_ok=True)
script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "water_hands", "hands.py")
n, server = 0, None


def rpc(method, params):
    global n
    n += 1
    server.stdin.write(json.dumps({"jsonrpc": "2.0", "id": n, "method": method, "params": params}) + "\n")
    server.stdin.flush()
    while True:
        m = json.loads(server.stdout.readline())
        if m.get("id") == n:
            return m


def start():
    global server
    server = subprocess.Popen([exe, "serve", "--workspace", ws, "--toolsets", "editable"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "water", "version": "1"}})


def stop():
    server.stdin.close()
    server.wait(60)


def tool(tool_name, ok=True, **args):
    t = time.perf_counter()
    r = rpc("tools/call", {"name": tool_name, "arguments": args})["result"]
    text = r["content"][0]["text"]
    if bool(r.get("isError")) == ok:
        raise SystemExit(f"{tool_name}: expected {'success' if ok else 'a refusal'}, got: {text[:1500]}")
    print(f"{'ok ' if ok else 'err'} {tool_name} {time.perf_counter() - t:.1f} s: {text.splitlines()[0][:150]}", flush=True)
    return json.loads(text[text.index("{"):]) if ok else text


def alone(what, src, dst):
    r = subprocess.run([os.environ["BLENDER_PATH"], "-b", "--factory-startup", "--python-exit-code", "1", "-P", script, "--", what, os.path.join(ws, src), os.path.join(ws, dst)], capture_output=True, text=True, timeout=600)
    if r.returncode:
        raise SystemExit(f"{what} {src}: {(r.stdout + r.stderr)[-2500:]}")


def read(blend):
    alone("read", blend, blend + ".json")
    with open(os.path.join(ws, blend + ".json")) as f:
        return json.load(f)


def change(**want):
    p = tool("world_plan", world="Vale", change=want)
    if p["conflicts"]:
        return p
    return tool("world_apply", world="Vale", change=want, plan=p["plan"])


fact = {}
start()
tool("reset_scene")

# 1. Eroded land with two rivers that found their own way, and a pond.
tool("world_apply", world="Vale", change={"seed": 4, "size": 200, "resolution": 513, "ground": {"relief": 22, "feature_size": 80, "erosion": 0.7}, "light": {"elevation": 35},
                                          "springs": [{"id": "river", "width": 3.5, "depth": 0.7}, {"id": "beck", "width": 2.2, "depth": 0.5}], "ponds": [{"id": "tarn", "at": [60, 40], "radius": 9}]})
check = tool("water_check", world="Vale", **{"from": [[-60, 0], [60, -60], [60, 40]]})
assert check["ok"] and check["unexplained_sinks"] == 0, check
assert [w["through"][:1] for w in check["water_from"]] == [["beck"], ["river"], ["tarn"]], check["water_from"]
tool("save_blend", output="0-made.blend")
stop()
made = read("0-made.blend")
for name, r in made["rivers"].items():
    assert r["most_climb_m"] <= 0 and r["falls_m"] > 3 and r["bed_highest_m"] < 0, (name, r)
fact["rivers"] = made["rivers"]

# 2. The artist raises a bank and puts a boulder by the water, in their own Blender.
alone("edit", "0-made.blend", "1-artist.blend")
before = read("1-artist.blend")

# 3. A dam where it holds most, then a higher one, then one that is far too high.
start()
tool("open_blend", path="1-artist.blend")
change(dams=[{"id": "dam", "height": 3}])
low = tool("water_check", world="Vale")
change(dams=[{"id": "dam", "height": 5}])
high = tool("water_check", world="Vale")
assert low["ok"] and high["ok"], (low["problems"], high["problems"])
fact["lake"] = {k: [low["dams"][0][k], high["dams"][0][k]] for k in ("level", "lake_m2", "volume_m3")}
assert high["dams"][0]["volume_m3"] > 1.5 * low["dams"][0]["volume_m3"], fact["lake"]
tool("save_blend", output="2-dam.blend")
after = read("2-dam.blend")
assert after["ground"] == before["ground"], "the dam moved ground"
assert (after["bank_z"], after["boulder"]) == (before["bank_z"], before["boulder"]), "hand work changed"
for name in ("river.water", "tarn.water"):  # the dammed beck itself now stops at its lake
    assert after["objects"][name] == before["objects"][name], name
asked = change(dams=[{"id": "dam", "height": 60}])
assert asked["conflicts"][0]["kind"] == "lake_runs_out", asked
fact["tallest_m"] = asked["conflicts"][0]["tallest_m"]
assert not change(**asked["conflicts"][0]["instead"]).get("conflicts")
assert tool("water_check", world="Vale")["ok"]
tool("world_apply", world="Vale", undo=True, plan=tool("world_plan", world="Vale", undo=True)["plan"])

# 4. A waterfall in the other river, and rings where a stone drops into the pond. Read again without the add-on.
change(falls=[{"id": "force", "at": after["halfway"]["river.water"], "height": 3}], rings=[{"id": "splash", "drops": [[60, 40, 10, 1.0]]}])
wet = tool("water_check", world="Vale")
assert wet["ok"] and abs(wet["falls"][0]["height_m"] - 3) < 0.05, wet
tool("save_blend", output="4-fall.blend")
fallen = read("4-fall.blend")
assert fallen["steepest_drop_m"]["river.water"] > 2.8 and "tarn.water" in fallen["rings_on"], fallen
assert (fallen["bank_z"], fallen["boulder"]) == (before["bank_z"], before["boulder"]), "the fall changed hand work"
assert fallen["objects"]["beck.water"] == after["objects"]["beck.water"], "the other river changed"
fact["fall"] = wet["falls"][0]

# 5. Rain, snow and wind through the server, and away again. Nothing in the file moves.
change(weather={"rain": 1, "snow_line": 8, "wind": 9, "wind_from": 200})
tool("save_blend", output="5-rain.blend")
rained = read("5-rain.blend")
assert {k: v for k, v in rained.items() if k != "blend"} == {k: v for k, v in fallen.items() if k != "blend"}, "weather moved something"
change(weather=None)
assert "weather" not in tool("world_state", world="Vale")["description"]
for _ in range(2):
    tool("world_apply", world="Vale", undo=True, plan=tool("world_plan", world="Vale", undo=True)["plan"])

# 6. A picture, and the way back.
tool("set_camera", location=[0, -190, 130], target=[0, 0, 0], lens_mm=35)
tool("render", output="dam.png", engine="cycles", samples=16, width=640, height=400)
for _ in range(3):
    tool("world_apply", world="Vale", undo=True, plan=tool("world_plan", world="Vale", undo=True)["plan"])
tool("save_blend", output="3-undone.blend")
assert read("3-undone.blend")["objects"] == before["objects"], "undo left something behind"
stop()
with open(os.path.join(ws, "water.json"), "w") as f:
    json.dump(fact, f, indent=1)
print("water e2e: OK", json.dumps(fact))
