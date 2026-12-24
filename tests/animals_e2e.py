"""Fish and birds through the server, after an artist bent one fish's way and gave the birds a longer beak in plain Blender.

    BLENDER_PATH=... python3 tests/animals_e2e.py target/debug/blender-gpu-mcp OUT_DIR

The hand edits and the reading of the saved files happen in Blender alone (tests/animals_hands/hands.py). Writes
animals.json with what it measured. Uses only the standard library.
"""
# proof: {exe} {ws}
import json
import os
import subprocess
import sys
import time

exe, ws = sys.argv[1], os.path.abspath(sys.argv[2])
os.makedirs(ws, exist_ok=True)
script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "animals_hands", "hands.py")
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
    rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "animals", "version": "1"}})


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

# 1. A pond with a bridge, fish in it and birds on its rails.
tool("world_apply", world="Vale", change={"seed": 4, "size": 60, "resolution": 257, "ground": {"relief": 1, "feature_size": 40}, "light": {"elevation": 35, "direction": 200},
                                          "ponds": [{"id": "pond", "at": [0, 0], "radius": 9, "depth": 1.6}], "bridges": [{"id": "bridge", "from": [-13, 4], "to": [13, 4], "width": 1.8}],
                                          "animals": [{"id": "koi", "kind": "fish", "count": 8, "size": 0.6}, {"id": "birds", "kind": "bird", "count": 3, "size": 0.5, "on": ["bridge"]}]})
got = {r["id"]: r for r in tool("world_state", world="Vale")["animals"]}
assert got["koi"]["count"] == 8 and got["birds"]["count"] == 3 and got["koi"]["closest_m"] > 0.1, got
fact["made"] = got
tool("save_blend", output="1-made.blend")
tool("set_camera", location=[11, -13, 6], target=[0, 0, 0.8], lens_mm=35)
tool("render", output="animals.png", engine="cycles", samples=16, width=800, height=450)
stop()
made = read("1-made.blend")

# 2. The artist, without the assistant.
alone("edit", "1-made.blend", "2-artist.blend")
before = read("2-artist.blend")
assert before["koi"]["24"][0][2] < made["koi"]["24"][0][2] - 0.07 and before["koi"]["24"][1:] == made["koi"]["24"][1:], before
assert before["beak"] < made["beak"] - 0.04, before

# 3. The season changes: every pose is as the artist left it. A new speed for the fish would undo the bent way, so the plan asks.
start()
tool("open_blend", path="2-artist.blend")
tool("world_apply", world="Vale", change={"season": "autumn"})
plan = tool("world_plan", world="Vale", change={"animals": [{"id": "koi", "speed": 0.8}]})
assert [c["id"] for c in plan["conflicts"]] == ["koi.ways:shape"], plan["conflicts"]
tool("save_blend", output="3-kept.blend")
kept = read("3-kept.blend")
fact["moved_by_the_change_m"] = max(apart(kept[k][f], before[k][f]) for k in ("koi", "birds") for f in ("24", "333", "700"))
assert fact["moved_by_the_change_m"] < 1e-3 and kept["beak"] == before["beak"], fact

# 4. What cannot be done is said.
tool("world_apply", ok=False, world="Vale", change={"animals": [{"id": "koi", "kind": "dragonfly"}]})
tool("world_plan", ok=False, world="Vale", change={"animals": [{"id": "birds", "on": ["Nothing"]}]})
stop()
with open(os.path.join(ws, "animals.json"), "w") as f:
    json.dump(fact, f, indent=1)
print("animals e2e: OK", json.dumps(fact))
