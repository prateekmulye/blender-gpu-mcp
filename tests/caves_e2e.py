"""A tunnel through a hill, through the server, after an artist heaped earth at its mouth and pulled out a ledge inside in
plain Blender.

    BLENDER_PATH=... python3 tests/caves_e2e.py target/debug/blender-gpu-mcp OUT_DIR

The hand edits and the reading of the saved files happen in Blender alone (tests/caves_hands/hands.py). Writes caves.json
with what it measured. Uses only the standard library.
"""
# proof: {exe} {ws}
import json
import os
import subprocess
import sys
import time

exe, ws = sys.argv[1], os.path.abspath(sys.argv[2])
os.makedirs(ws, exist_ok=True)
script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "caves_hands", "hands.py")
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
    rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "caves", "version": "1"}})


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

# 1. A hill, and a tunnel through it. The ground opens at both ends and nothing gapes.
bore = {"id": "bore", "from": [-36, 4], "to": [35, -9], "width": 6, "height": 4.2, "through": True}
tool("world_apply", world="Vale", change={"seed": 4, "size": 120, "resolution": 257, "ground": {"relief": 2, "feature_size": 45}, "light": {"elevation": 35, "direction": 290},
                                          "hills": [{"id": "hill", "at": [0, 0], "radius": 42, "height": 20}]})
tool("save_blend", output="0-hill.blend")
plan = tool("world_plan", world="Vale", change={"caves": [bore]})
assert not plan["conflicts"] and "bore.rock" in plan["create"], plan
tool("world_apply", world="Vale", change={"caves": [bore]}, plan=plan["plan"])
got = tool("world_state", world="Vale")["caves"][0]
assert len(got["mouths"]) == 2 and got["rock_above_m"] > 0.5, got
tool("save_blend", output="1-bore.blend")
tool("set_camera", location=[-46, -4, 5.5], target=[-26, 3, 3.5], lens_mm=30)
tool("render", output="caves.png", engine="cycles", samples=16, width=800, height=450)
stop()
hill, made = read("0-hill.blend"), read("1-bore.blend")
assert made["torn"] == 0 and made["hidden"] > 10 and made["points"] == hill["points"], made
fact["made"] = {**got, "faces_opened": made["hidden"]}

# 2. The artist, without the assistant.
alone("edit", "1-bore.blend", "2-artist.blend")
before = read("2-artist.blend")
assert before["ledge"][2] > made["ledge"][2] + 0.3 and before["ground_z"] > made["ground_z"], before

# 3. The heaped earth and the ledge both stay. The rock at the mouth would have to follow the earth, so the plan asks.
start()
tool("open_blend", path="2-artist.blend")
want = {"light": {"elevation": 20}}
plan = tool("world_plan", world="Vale", change=want)
ask = [c["id"] for c in plan["conflicts"]]
assert ask == ["bore.rock:shape"], plan["conflicts"]
answer = {ask[0]: "keep"}
plan = tool("world_plan", world="Vale", change=want, resolve=answer)
assert not plan["conflicts"], plan["conflicts"]
tool("world_apply", world="Vale", change=want, resolve=answer, plan=plan["plan"])
tool("save_blend", output="3-kept.blend")
kept = read("3-kept.blend")
assert kept["ledge"] == before["ledge"] and abs(kept["ground_z"] - before["ground_z"]) < 0.01, kept

# 4. What cannot be done is said, with the place.
asked = {c["id"]: c for c in tool("world_plan", world="Vale", change={"caves": [{"id": "bore", "height": 19}]})["conflicts"]}
assert any(c["kind"] in ("no_hillside", "thin_roof") and "at" in c for c in asked.values()), asked
tool("world_plan", ok=False, world="Vale", change={"caves": [{"id": "bore", "line": [[0, 0], [1, 1]]}]})
tool("world_apply", ok=False, world="Vale", change={"caves": [{"id": "bore", "rough": 7}]})
stop()
with open(os.path.join(ws, "caves.json"), "w") as f:
    json.dump(fact, f, indent=1)
print("caves e2e: OK", json.dumps(fact))
