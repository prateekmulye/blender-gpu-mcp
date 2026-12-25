"""People on the paths of a world through the server, after an artist gave their figure a tall hat in plain Blender.

    BLENDER_PATH=... python3 tests/people_e2e.py target/debug/blender-gpu-mcp OUT_DIR

The hand edits and the reading of the saved files happen in Blender alone (tests/people_hands/hands.py). Writes
people.json with what it measured. Uses only the standard library.
"""
# proof: {exe} {ws}
import json
import os
import subprocess
import sys
import time

exe, ws = sys.argv[1], os.path.abspath(sys.argv[2])
os.makedirs(ws, exist_ok=True)
script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "people_hands", "hands.py")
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
    rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "people", "version": "1"}})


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
# 1. Two trails that cross, one of them also a road with cars, and a queue.
tool("reset_scene")
tool("world_apply", world="Vale", change={"seed": 4, "size": 80, "resolution": 257, "ground": {"relief": 0.8, "feature_size": 40}, "light": {"elevation": 40, "direction": 200},
                                          "routes": [{"id": "road", "from": [-38, 14], "to": [38, 16], "kind": "paved", "width": 6}, {"id": "walk", "from": [-34, 0], "to": [34, 2], "kind": "trail", "width": 3},
                                                     {"id": "lane", "from": [-4, -34], "to": [2, 34], "kind": "trail", "width": 2.6}],
                                          "traffic": [{"id": "cars", "count": 4, "round": 60}],
                                          "people": [{"id": "folk", "count": 10, "round": 120, "queue": {"at": [12, -3], "to": [20, -4], "count": 4}}]})
got = tool("world_state", world="Vale")["people"][0]
assert got["count"] >= 10 and got["closest_m"] > 0.5 and got["never_move"] == 0 and got["same_steps"] == 0, got
fact["made"] = got
tool("save_blend", output="1-made.blend")
tool("set_camera", location=[14, -14, 4], target=[4, 0, 1], lens_mm=35)
tool("render", output="people.png", engine="cycles", samples=16, width=800, height=450)
stop()
made = read("1-made.blend")

# 2. The artist, without the assistant.
alone("edit", "1-made.blend", "2-artist.blend")
before = read("2-artist.blend")
assert before["hat"] > made["hat"] + 0.2 and before["people"].keys() == made["people"].keys(), (before["hat"], made["hat"])

# 3. A change elsewhere moves nobody. At another speed they still wear the hat.
start()
tool("open_blend", path="2-artist.blend")
tool("world_apply", world="Vale", change={"season": "autumn"})
tool("save_blend", output="3-kept.blend")
kept = read("3-kept.blend")
fact["moved_by_the_change_m"] = max(apart(kept["people"][f], before["people"][f]) for f in kept["people"])
assert fact["moved_by_the_change_m"] < 1e-3 and kept["hat"] == before["hat"], fact
tool("world_apply", world="Vale", change={"people": [{"id": "folk", "speed": 1.0}]})
tool("save_blend", output="4-slower.blend")
assert read("4-slower.blend")["hat"] == before["hat"]

# 4. What cannot be done is said.
assert "nowhere" in tool("world_apply", ok=False, world="Vale", change={"people": [{"id": "folk", "on": ["nowhere"]}]})
assert "cars drive on road" in tool("world_plan", ok=False, world="Vale", change={"people": [{"id": "more", "on": ["road"]}]})
stop()
with open(os.path.join(ws, "people.json"), "w") as f:
    json.dump(fact, f, indent=1)
print("people e2e: OK", json.dumps(fact))
