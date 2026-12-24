"""Cars on the roads of a world through the server, after an artist gave their body a roof box in plain Blender.

    BLENDER_PATH=... python3 tests/traffic_e2e.py target/debug/blender-gpu-mcp OUT_DIR

The hand edits and the reading of the saved files happen in Blender alone (tests/traffic_hands/hands.py). Writes
traffic.json with what it measured. Uses only the standard library.
"""
# proof: {exe} {ws}
import json
import os
import subprocess
import sys
import time

exe, ws = sys.argv[1], os.path.abspath(sys.argv[2])
os.makedirs(ws, exist_ok=True)
script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "traffic_hands", "hands.py")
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
    rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "traffic", "version": "1"}})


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


def apart(a, b):
    return max(abs(x - y) for p, q in zip(a, b) for x, y in zip(p, q))


fact = {}
start()
tool("reset_scene")

# 1. Two roads that cross, with lights, over a brook.
tool("world_apply", world="Vale", change={"seed": 4, "size": 140, "resolution": 257, "ground": {"relief": 1.5, "feature_size": 60}, "light": {"elevation": 40, "direction": 200},
                                          "streams": [{"id": "brook", "points": [[-30, 70], [-28, 0], [-30, -70]], "width": 6}],
                                          "routes": [{"id": "main", "from": [-66, -3], "to": [66, 5], "kind": "paved", "width": 6.5}, {"id": "side", "from": [4, -66], "to": [-4, 66], "kind": "paved", "width": 6}],
                                          "traffic": [{"id": "cars", "count": 12, "signals": True}]})
got = tool("world_state", world="Vale")["traffic"][0]
assert got["count"] >= 8 and got["arrive"] == got["count"] and got["closest_m"] > 0.3 and got["ran_a_red_light"] == 0, got
fact["made"] = got
tool("save_blend", output="1-made.blend")
tool("set_camera", location=[20, -24, 12], target=[0, 0, 0.5], lens_mm=35)
tool("render", output="traffic.png", engine="cycles", samples=16, width=800, height=450)
stop()
made = read("1-made.blend")

# 2. The artist, without the assistant.
alone("edit", "1-made.blend", "2-artist.blend")
before = read("2-artist.blend")
assert before["roof"] > made["roof"] + 0.2 and before["cars"].keys() == made["cars"].keys(), (before["roof"], made["roof"])

# 3. A change elsewhere moves no car. More cars drive with the artist's body.
start()
tool("open_blend", path="2-artist.blend")
tool("world_apply", world="Vale", change={"season": "autumn"})
tool("save_blend", output="3-kept.blend")
kept = read("3-kept.blend")
fact["moved_by_the_change_m"] = max(apart(kept["cars"][f], before["cars"][f]) for f in kept["cars"])
assert fact["moved_by_the_change_m"] < 1e-3 and kept["roof"] == before["roof"], fact
tool("world_apply", world="Vale", change={"traffic": [{"id": "cars", "speed": 8}]})
tool("save_blend", output="4-slower.blend")
assert read("4-slower.blend")["roof"] == before["roof"]

# 4. What cannot be done is said.
assert "nowhere" in tool("world_apply", ok=False, world="Vale", change={"traffic": [{"id": "cars", "on": ["nowhere"]}]})
tool("world_plan", ok=False, world="Vale", change={"traffic": [{"id": "more", "on": ["main"]}]})
stop()
with open(os.path.join(ws, "traffic.json"), "w") as f:
    json.dump(fact, f, indent=1)
print("traffic e2e: OK", json.dumps(fact))
