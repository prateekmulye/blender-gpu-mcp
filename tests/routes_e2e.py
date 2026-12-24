"""A road from the edge of the land to a hamlet over a river, and a trail to a house, through the server, after an artist
rolled a boulder onto the road and lifted a rail of its bridge in plain Blender.

    BLENDER_PATH=... python3 tests/routes_e2e.py target/debug/blender-gpu-mcp OUT_DIR

The hand edits and the reading of the saved files happen in Blender alone (tests/routes_hands/hands.py), where the road is
walked over the meshes. Writes routes.json with what it measured. Uses only the standard library.
"""
# proof: {exe} {ws}
import json
import os
import subprocess
import sys
import time

exe, ws = sys.argv[1], os.path.abspath(sys.argv[2])
os.makedirs(ws, exist_ok=True)
script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "routes_hands", "hands.py")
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
    server = subprocess.Popen([exe, "serve", "--workspace", ws, "--toolsets", "editable,buildings"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "routes", "version": "1"}})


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

# 1. Hills, a river and a house. One line asks for a road over the river and a trail from it to the front door.
tool("world_apply", world="Vale", change={"seed": 4, "size": 160, "resolution": 513, "ground": {"relief": 11, "feature_size": 55}, "light": {"elevation": 35},
                                          "streams": [{"id": "brook", "points": [[4, 80], [0, 25], [5, -20], [0, -80]], "width": 4, "depth": 0.8}],
                                          "buildings": [{"id": "house", "style": "cottage", "at": [48, 30]}]})
change(routes=[{"id": "road", "from": [-78, 20], "to": [78, -20], "kind": "gravel", "width": 3.5}, {"id": "trail", "from": "house", "to": "road"}])
ways = {r["id"]: r for r in tool("world_state", world="Vale")["routes"]}
assert len(ways["road"]["bridges"]) == 1 and not ways["trail"]["bridges"], ways
tool("save_blend", output="0-made.blend")
stop()
made = read("0-made.blend")
assert made["steepest"] < 0.125 and made["least_ground_below_m"] > 0, made
assert made["ends"] == [[-78.0, 20.0], [78.0, -20.0]], made["ends"]
fact["made"] = {k: made[k] for k in ("length_m", "steepest", "least_ground_below_m")}

# 2. The artist rolls a boulder onto the road and lifts a rail.
alone("edit", "0-made.blend", "1-artist.blend")
before = read("1-artist.blend")
assert before["from_boulder_m"] < 0.2 and before["rail"][2] > made["rail"][2] + 0.1, before

# 3. The next change, about something else, sends the road round the boulder and says why. Boulder and rail stay.
start()
tool("open_blend", path="1-artist.blend")
want, answer = {"season": "autumn"}, {"on:Boulder": "hold"}  # the bed of the old road is filled again, but not under the boulder
plan = tool("world_plan", world="Vale", change=want)
assert [c["id"] for c in plan["conflicts"]] == ["on:Boulder"], plan["conflicts"]
plan = tool("world_plan", world="Vale", change=want, resolve=answer)
assert not plan["conflicts"], plan["conflicts"]
assert any("road goes another way now" in n and "Boulder" in n for n in plan["notes"]), plan["notes"]
tool("world_apply", world="Vale", change=want, resolve=answer, plan=plan["plan"])
tool("save_blend", output="2-round.blend")
after = read("2-round.blend")
assert after["from_boulder_m"] > 3.2, after
assert after["steepest"] < 0.125 and after["least_ground_below_m"] > 0, after
assert (after["boulder"], after["rail"]) == (before["boulder"], before["rail"]), "hand work changed"
fact["round"] = {k: after[k] for k in ("length_m", "steepest", "from_boulder_m")}

# 4. What cannot be done is said, with what would do.
asked = {c["id"]: c for c in change(routes=[{"id": "road", "grade": 0.02, "dig": 0.5}])["conflicts"]}
assert asked["route:road"]["least_grade"] > 0.02 and "road.bridge1.rail_left:remove" in asked, asked  # nor would the lifted rail go unasked
asked = {c["id"]: c for c in change(routes=[{"id": "road", "to": [0.5, 20]}])["conflicts"]}
assert "in the water" in asked["route:road"]["say"], asked
tool("world_plan", ok=False, world="Vale", change={"routes": [{"id": "road", "line": [[0, 0], [1, 1]]}]})

# 5. A picture, and the way back.
tool("set_camera", location=[10, -120, 70], target=[5, 5, 0], lens_mm=32)
tool("render", output="routes.png", engine="cycles", samples=16, width=960, height=540)
tool("world_apply", world="Vale", undo=True, plan=tool("world_plan", world="Vale", undo=True)["plan"])
tool("save_blend", output="3-undone.blend")
back = read("3-undone.blend")
back["names"].remove("Camera")  # the picture's, not the world's
assert all(back[k] == before[k] for k in ("boulder", "rail", "length_m", "steepest", "names")), "undo left something behind"
stop()
with open(os.path.join(ws, "routes.json"), "w") as f:
    json.dump(fact, f, indent=1)
print("routes e2e: OK", json.dumps(fact))
