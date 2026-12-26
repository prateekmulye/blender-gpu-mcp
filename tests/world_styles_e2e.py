"""A street that changes its style through the server, after an artist put a prop of their own in it and pushed a lamp aside
in plain Blender: the way it is built, its colours, how much grows and its hour change, the layout does not.

    BLENDER_PATH=... python3 tests/world_styles_e2e.py target/debug/blender-gpu-mcp OUT_DIR

The hand edits and the reading of the saved files happen in Blender alone (tests/world_styles_hands/hands.py). Writes
world_styles.json with what it measured. Uses only the standard library.
"""
# proof: {exe} {ws}
import json
import os
import subprocess
import sys
import time

exe, ws = sys.argv[1], os.path.abspath(sys.argv[2])
os.makedirs(ws, exist_ok=True)
script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "world_styles_hands", "hands.py")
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
    rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "styles", "version": "1"}})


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
        return json.load(f)["parts"]


def change(**want):
    plan = tool("world_plan", world="Row", change=want)
    assert not plan["conflicts"], plan["conflicts"]
    return tool("world_apply", world="Row", change=want, plan=plan["plan"])


# 1. A street in the style of a wet city, then an artist without the assistant.
start()
tool("reset_scene")
tool("world_apply", world="Row", change={"seed": 21, "size": 90, "resolution": 129, "ground": {"relief": 1.5, "feature_size": 40}, "style": {"construction": "industrial", "palette": "asphalt", "density": 0.4, "mood": "dusk_after_rain"},
                                         "paths": [{"id": "lane", "points": [[-40, -30], [0, -26], [40, -31]], "width": 2}],
                                         "layers": [{"id": "grass", "kind": "grass", "density": 1, "spacing": 0.5}, {"id": "stones", "kind": "rock", "density": 0.02, "spacing": 2}]})
tool("town_make", world="Row", id="row", layout="street", houses=4, at=[0, 0])
tool("save_blend", output="1-city.blend")
stop()
alone("edit", "1-city.blend", "2-artist.blend")
city = read("2-artist.blend")
assert "Hero" in city and city["Hero"]["keys"] and sum(p["moved"] for p in city.values()) == 1, sorted(city)

# 2. The same street as a desert town. Look at all four choices in the saved file, in plain Blender.
start()
tool("open_blend", path="2-artist.blend")
change(style={"construction": "adobe", "palette": "sand", "density": 0.2, "mood": "desert_noon"})
tool("set_camera", location=[-30, -34, 13], target=[4, 2, 2], lens_mm=30)
tool("render", output="styles.png", engine="cycles", samples=16, width=800, height=450)
tool("save_blend", output="3-desert.blend")
desert = read("3-desert.blend")
moved = next(k for k, p in city.items() if p["moved"])
assert desert["Hero"] == city["Hero"], desert["Hero"]
assert desert[moved]["at"] == city[moved]["at"] and desert[moved]["moved"], desert[moved]
assert desert["ground"]["points"] == city["ground"]["points"]
houses = [k for k in city if k.startswith("row.") and k.endswith(".body")]
assert len(houses) == 4 and set(city) == set(desert), sorted(set(city) ^ set(desert))
wider = max(s * (b - a) for k in houses for end, s in (("low", -1), ("high", 1)) for a, b in zip(city[k][end], desert[k][end]))
assert wider < 0.1, wider  # upper floors that hung over stand flush in clay, so the whole can only get narrower
off = max(abs(a - b) for k in houses for a, b in zip(city[k]["foot"], desert[k]["foot"]))
assert off < 0.1, off  # beams and mouldings of one construction stand further out of the same walls than those of another
door = max(abs(a - b) for k in city if ".leaf" in k for a, b in zip(city[k]["at"], desert[k]["at"]))
assert door < 0.03, door
assert all(not set(city[k]["materials"]) <= set(desert[k]["materials"]) for k in houses)

# 3. A single house keeps its own look, what is said beside a mood wins, and a wrong word is told with the right ones.
tool("building_make", world="Row", id="row.2", construction="own")
change(style={"mood": "golden_evening"}, light={"direction": 200})
told = tool("world_plan", ok=False, world="Row", change={"style": {"palette": "neon"}})
assert "asphalt" in told and "sand" in told, told
tool("world_plan", ok=False, world="Row", change={"style": {"scene": "desert"}})
tool("world_plan", ok=False, world="Row", change={"style": {"density": 40}})

# 4. Back to the first style: the street is what it was, to the last point.
tool("building_make", world="Row", id="row.2", construction=None)
change(style={"construction": "industrial", "palette": "asphalt", "density": 0.4, "mood": "dusk_after_rain"})
tool("save_blend", output="4-back.blend")
back = read("4-back.blend")
other = [k for k in city.keys() | back.keys() if back.get(k) != city.get(k)]
assert not other, (other[:10], len(other))
stop()
fact = {"parts": len(city), "houses": len(houses), "houses_moved_m": off, "doors_moved_m": door, "back_the_same": len(city) - len(other)}
with open(os.path.join(ws, "world_styles.json"), "w") as f:
    json.dump(fact, f, indent=1)
print("world styles e2e: OK", json.dumps(fact))
