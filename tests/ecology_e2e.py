"""A wood over the years through the server, after an artist moved one of its trees in plain Blender and felled another.

    BLENDER_PATH=... python3 tests/ecology_e2e.py target/debug/blender-gpu-mcp OUT_DIR

The hand edits and the reading of the saved files happen in Blender alone (tests/ecology_hands/hands.py). Writes
ecology.json with what it measured. Uses only the standard library.
"""
# proof: {exe} {ws}
import json
import os
import subprocess
import sys
import time

exe, ws = sys.argv[1], os.path.abspath(sys.argv[2])
os.makedirs(ws, exist_ok=True)
script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ecology_hands", "hands.py")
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
    rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "ecology", "version": "1"}})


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


fact = {}
start()
tool("reset_scene")

# 1. Bare land, thirty years on.
tool("world_apply", world="Vale", change={"seed": 4, "size": 80, "resolution": 129, "ground": {"relief": 2, "feature_size": 40},
                                          "layers": [{"id": "oaks", "kind": "oak", "density": 0.012, "spacing": 5}, {"id": "birches", "kind": "birch", "density": 0.03, "spacing": 3}],
                                          "ecology": [{"id": "wood", "start": "bare", "year": 30}]})
tool("save_blend", output="1-made.blend")
stop()
made = read("1-made.blend")
assert len(made["birches"]) > 40 and len(made["oaks"]) > 3, {k: len(v) for k, v in made.items()}

# 2. The artist, without the assistant: one birch moved, one felled.
alone("edit", "1-made.blend", "2-artist.blend")
before = read("2-artist.blend")
moved = next(k for k in made["birches"] if k in before["birches"] and before["birches"][k][:2] != made["birches"][k][:2])
felled = next(k for k in made["birches"] if k not in before["birches"])

# 3. Fifteen years later, in the file as the artist left it. Then a clearing far from the tree that was moved.
start()
tool("open_blend", path="2-artist.blend")
tool("world_apply", world="Vale", change={"ecology": [{"id": "wood", "year": 45}]})
tool("save_blend", output="3-later.blend")
later = read("3-later.blend")
a, b = before["birches"][moved], later["birches"][moved]
fact["moved_tree_off_by_m"], fact["moved_tree_grew"] = max(abs(a[i] - b[i]) for i in (0, 1)), b[2] / a[2]
fact["felled_came_back"] = felled in later["birches"]
fact["stand"] = {k: [len(q[k]) for q in (made, before, later)] for k in ("oaks", "birches")}
assert fact["moved_tree_off_by_m"] < 1e-4 and fact["moved_tree_grew"] > 1.05 and not fact["felled_came_back"], fact
told = tool("world_state", world="Vale")["ecology"][0]
assert told["years"][-1]["year"] == 45 and any("not checked against measured woods" in q for q in told["assumes"]), told
at = [-25 if a[0] > 0 else 25, -25 if a[1] > 0 else 25]
tool("world_apply", world="Vale", change={"ecology": [{"id": "wood", "clear": [{"year": 45, "at": at, "radius": 12}]}]})
tool("save_blend", output="4-cleared.blend")
cleared = read("4-cleared.blend")
inside = [k for q in cleared.values() for k, v in q.items() if (v[0] - at[0]) ** 2 + (v[1] - at[1]) ** 2 < 11.9 ** 2]
fact["left_in_the_clearing"] = len(inside)
assert not inside and moved in cleared["birches"], fact
tool("world_apply", world="Vale", change={"ecology": [{"id": "wood", "layers": ["nowhere"]}]}, ok=False)
tool("set_camera", location=[45, -55, 24], target=[0, 0, 3], lens_mm=32)
tool("render", output="ecology.png", engine="cycles", samples=8, width=480, height=270)
stop()
with open(os.path.join(ws, "ecology.json"), "w") as f:
    json.dump(fact, f, indent=1)
print("ecology e2e: OK", json.dumps(fact))
