"""Buildings and small towns through the server: a temple goes from three to five bays after an artist worked on it, and a farm keeps a moved chair.

    BLENDER_PATH=... python3 tests/buildings_e2e.py target/debug/blender-gpu-mcp OUT_DIR

The hand edits and the reading of the saved files happen in Blender alone (tests/building_hands/hands.py).
Writes buildings.json with what it measured. Uses only the standard library.
"""
# proof: {exe} {ws}
import json
import os
import subprocess
import sys
import time

exe, ws = sys.argv[1], os.path.abspath(sys.argv[2])
os.makedirs(ws, exist_ok=True)
script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "building_hands", "hands.py")
n, server, longest = 0, None, 0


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
    server = subprocess.Popen([exe, "serve", "--workspace", ws, "--toolsets", "buildings,editable"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "buildings", "version": "1"}})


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


def make(tool_name, **args):
    """A request as a small model sends it. The longest one is kept."""
    global longest
    longest = max(longest, len(json.dumps(args)))
    return tool(tool_name, **args)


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

# 1. A temple of three bays and a farm, each from one short line.
temple = make("building_make", id="temple", style="temple", at=[0, 0], bays=3)
farm = make("town_make", id="farm", layout="courtyard", look="farm", at=[60, 0])
tool("save_blend", output="0-made.blend")
stop()

# 2. The artist hangs a lantern, paints a post and moves a chair, in their own Blender.
alone("hands", "0-made.blend", "1-artist.blend")
before = read("1-artist.blend")

# 3. Two more bays.
start()
opened = tool("open_blend", path="1-artist.blend")
assert opened["worlds_you_can_edit"] == ["World"], opened
seen = make("building_make", id="temple", bays=5, preview=True)
assert not seen["changed"] and not seen["conflicts"], seen
grown = make("building_make", id="temple", bays=5)
assert grown["changed"] and grown["bays"][0] == 5, grown
check = tool("building_check", id="temple")
assert check["ok"], check["problems"]
tool("save_blend", output="2-five-bays.blend")
after = read("2-five-bays.blend")
kept = [q for q in before["objects"] if after["objects"].get(q) == before["objects"][q]]
fact["kept_objects"] = [len(kept), len(before["objects"])]
for mine in ("My lantern", "World temple post 1 0 -1", "World farm chair1"):
    assert mine in kept, f"{mine} changed"
assert before["front_posts"] == 4 and after["front_posts"] == 6, after["front_posts"]
assert after["uneven_m"] < 0.001, after["bay_gaps_m"]
for bay, names in after["met"].items():
    assert all(q and q.split()[-1].rstrip("12") in ("window", "door", "leaf") for q in names), (bay, names)
assert after["eave_rise_m"] > 0.3, "the eaves are not curved"
low, high = after["tiles_over_frame_m"]
assert high - low < 0.12, f"the tiles leave the eave: {low} to {high} m"
fact.update({k: after[k] for k in ("bay_gaps_m", "uneven_m", "eave_rise_m", "tiles_over_frame_m")})

# 4. Undo and redo are exact.
tool("world_apply", world="World", undo=True, plan=tool("world_plan", world="World", undo=True)["plan"])
tool("save_blend", output="3-undone.blend")
assert read("3-undone.blend")["objects"] == before["objects"], "undo left something behind"
tool("world_apply", world="World", redo=True, plan=tool("world_plan", world="World", redo=True)["plan"])
tool("save_blend", output="4-redone.blend")
assert read("4-redone.blend")["objects"] == after["objects"], "redo differs"

# 5. A workshop from the same rules, its barn doors swung, then a crate in their way.
shop = make("building_make", id="workshop", style="workshop", at=[0, 34], bays=4)
check = tool("building_check", id="workshop")
assert check["ok"] and check["doors"] == "all 2 leaves open to 90 degrees", check
x, y, z = check["sockets"]["door"]
tool("add_primitive", kind="cube", name="Crate", size=0.8, location=[x + 1.0, y - 0.9, z + 0.4])
check = tool("building_check", id="workshop")
assert not check["ok"] and any("Crate" in json.dumps(p) for p in check["problems"]), check
fact["door_stopped_at_deg"] = min(check["doors"].values())
tool("delete_object", name="Crate")

# 6. The three layouts the plan asks for: apartments, a market and the farm. Every door is reached on foot.
make("town_make", id="flats", layout="apartments", at=[-90, 0])
make("town_make", id="market", layout="market", look="old_town", at=[0, 130], houses=8)
walked = {}
for town in ("farm", "flats", "market"):
    check = tool("building_check", id=town)
    assert check["ok"] and not check["walk"]["not_reached"], check
    walked[town] = check["walk"]["reached"]
tool("add_primitive", kind="cube", name="Lost barrel", size=0.6, location=[0, 122, 4])
check = tool("building_check", id="market")
assert [p["about"] for p in check["problems"] if p["kind"] == "unsupported"] == ["Lost barrel"], check["problems"]
tool("delete_object", name="Lost barrel")
fact["metres_walked"] = walked

# 7. One lot becomes a shop. The chair the artist moved stays.
one = make("town_make", id="farm", lots={"3": {"style": "shop"}})
assert one["lots"]["3"] == "shop", one
tool("save_blend", output="5-all.blend")
last = read("5-all.blend")
assert last["objects"]["World farm chair1"] == before["objects"]["World farm chair1"], "the chair moved"
assert last["objects"]["My lantern"] == before["objects"]["My lantern"], "the lantern moved"

# 8. What is refused, and that a refusal changes nothing.
assert "temple" in tool("building_check", ok=False, id="castle")
tool("building_make", ok=False, id="temple", bays=99)
tool("building_make", ok=False, id="temple", style="castle")
tool("town_make", ok=False, id="town", layout="spiral")
tool("building_make", ok=False, id="annex", style="shed", join="castle.right")
tool("town_make", ok=False, id="farm", lots={"1": {"style": "castle"}})
asked = tool("building_make", id="hut", style="shed", at=[0, 0])
assert not asked["changed"] and asked["conflicts"], asked
tool("save_blend", output="6-after-refusals.blend")
assert read("6-after-refusals.blend")["objects"] == last["objects"], "a refused request changed the scene"

# A model that starts to stack boxes is told of the better way. Other boxes get no such advice.
assert "building_make" in tool("add_primitive", kind="cube", name="House 1", size=1, location=[200, 0, 0.5])["tip"]
assert "tip" not in tool("add_primitive", kind="cube", name="Plinth", size=1, location=[204, 0, 0.5])

# A house in a town answers to the name its parts carry in the scene.
one = tool("building_make", id="market.3", style="shop", storeys=3)
assert one["changed"] and one["house"] == "market.3" and one["lots"]["3"] == "shop" and all(i.startswith("market.3") for i in one["updated"]), one
assert "no town here has a house market.77" in tool("building_make", ok=False, id="market.77", style="shop")

# In a batch each step is one line. A request that wrote nothing, and a fault the check found, still have to show there.
tool("add_primitive", kind="cube", name="Lost barrel", size=0.6, location=[0, 122, 4])
said = rpc("tools/call", {"name": "batch", "arguments": {"steps": [{"tool": "building_make", "args": {"id": "hut", "style": "shed", "at": [0, 0]}}, {"tool": "building_check", "args": {"id": "market"}}]}})["result"]["content"][0]["text"]
assert "nothing was written" in said and "Lost barrel" in said, said
tool("delete_object", name="Lost barrel")

# 9. Indoors. A furnished house in a new scene, and one chair moved by an artist in their own Blender.
tool("reset_scene")
home = make("building_make", id="home", style="house", at=[0, 0], inside="furnished")
assert len(home["rooms"]) == 6 and set(home["rooms"].values()) >= {"kitchen", "living", "bedroom"}, home
tool("save_blend", output="7-home.blend")
stop()
alone("indoors", "7-home.blend", "8-chair.blend")
alone("list", "8-chair.blend", "8.json")
start()
tool("open_blend", path="8-chair.blend")
assert make("building_make", id="home", lit=0.7)["changed"]
assert make("building_make", id="home", rooms={"1.-1_0": "study"})["rooms"]["1.-1_0"] == "study"
asked = make("building_make", id="home", bay=2.9)
assert not asked["changed"] and len(asked["conflicts"]) == 1, asked
assert make("building_make", id="home", bay=2.9, resolve={asked["conflicts"][0]["id"]: "keep"})["changed"]
tool("save_blend", output="9-changed.blend")
alone("list", "9-changed.blend", "9.json")
then, now = (json.load(open(os.path.join(ws, q))) for q in ("8.json", "9.json"))
assert len(then["moved"]) == 1 and now["objects"][then["moved"][0]] == then["objects"][then["moved"][0]], "the chair moved"
check = tool("building_check", id="home")
assert set(check["indoors"]["home"]["rooms"]) == set(home["rooms"]), check
fact["home_metres_to_each_room"] = check["indoors"]["home"]["rooms"]
tool("add_primitive", kind="cube", name="Big crate", size=1.2, location=[0, -1.2, 1.0])
said = tool("building_check", id="home")
assert "not_reached" in said["indoors"]["home"] or any("Big crate" in json.dumps(p) for p in said["problems"]), said

# 10. The three layouts again with rooms: from the way in to every front door, and from there to every room.
fact["rooms_reached"] = {}
for ident, layout in (("flats", "apartments"), ("market", "market"), ("farm", "courtyard")):
    tool("reset_scene")
    make("town_make", id=ident, layout=layout)
    town = make("town_make", id=ident, inside="furnished")
    assert town["changed"], town
    check = tool("building_check", id=ident)
    assert check["ok"] and not check["walk"]["not_reached"], check
    rooms = check["indoors"]
    fact["rooms_reached"][layout] = int(rooms.split()[1]) if isinstance(rooms, str) else sum(len(q["rooms"]) for q in rooms.values())
# Buildings that stand alone are walked to one by one, and each walk is told.
tool("reset_scene")
for ident, x in (("one", -15), ("two", 15)):
    make("building_make", id=ident, at=[x, 0], style="house")
check = tool("building_check")
assert check["buildings"] == 2 and isinstance(check["walk"], list) and len(check["walk"]) == 2, check
assert min(fact["rooms_reached"].values()) >= 5 and fact["rooms_reached"]["apartments"] >= 100, fact["rooms_reached"]

# 11. A picture.
tool("reset_scene")
make("building_make", id="temple", style="temple", at=[0, 0], bays=5)
tool("set_camera", location=[-15, -23, 6.5], target=[0, 0, 3.6], lens_mm=35)
tool("add_light", kind="sun", name="Sun", energy=3, rotation_deg=[50, 0, -35])
tool("render", output="temple.png", width=640, height=400, samples=8, engine="cycles")
stop()
fact["longest_request_characters"] = longest
assert longest < 120, longest
with open(os.path.join(ws, "buildings.json"), "w") as f:
    json.dump(fact, f, indent=1)
print(json.dumps(fact))
print("buildings: ok")
