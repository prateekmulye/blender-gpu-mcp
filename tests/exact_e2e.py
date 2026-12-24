"""The last point of one antenna on one of four ships is moved by a millimetre, through the server.

    BLENDER_PATH=... python3 tests/exact_e2e.py target/debug/blender-gpu-mcp OUT_DIR

  an artist makes four ships, turned and scaled > the AI finds the tip, from its pixel at frame 148 > shows two versions
  close up > plans one > the artist reverses that antenna and renames it > the old plan is refused, and finds the tip
  again > it is applied, twice, and moves once > the server is killed and comes back > the file is saved > the artist
  drags the very same point, bends the antenna, moves a ship and reuses the old name > in a new session only the
  millimetre comes out.

Steps by hand are a script in a Blender without the add-on (tests/editable/exact_hands.py), and so is the reader
(exact_read.py). The artist here is that script: this shows what survives, not that an artist likes it.
"""
# proof: {exe} {ws}
import json
import math
import os
import sys

exe, ws = sys.argv[1], os.path.abspath(sys.argv[2])
os.makedirs(ws, exist_ok=True)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "editable"))
import drive
from drive import alone, start, stop, tool

drive.exe, drive.ws = exe, ws
fact = {"made_by": "a script standing in for an artist"}


def path(name):
    return os.path.join(ws, name)


def read(name):
    return drive.read(name + ".blend", "exact_read.py")


def world(o, co):
    m = o["world"]
    return [sum(m[r][c] * co[c] for c in range(3)) + m[r][3] for r in range(3)]


def step(a, b):
    return [y - x for x, y in zip(a, b)]


def without(scene, *names):
    return {k: v for k, v in scene.items() if k not in names}


alone("exact_hands.py", "make", "-", path("0-ships.blend"))
zero = read("0-ships")
start("core,advanced,editable")
tool("open_blend", path="0-ships.blend")

# Which point is meant.
tip = "objects/Antenna 2/data/splines/0/bezier_points/3"
r = tool("exact_find", object="Antenna 2", which="last", camera="Camera", frame=148)
assert r["sure"] and r["points"][0]["target"] == tip, r
pixel = r["points"][0]["pixel"]
r = tool("exact_find", pixel=pixel, camera="Camera", frame=148)
assert r["sure"] and r["points"][0]["target"] == tip, r
fact["found_at_pixel"] = pixel
r = tool("exact_find", object="Antenna 2", which="ends")
assert not r["sure"] and len(r["points"]) == 2, r
asked = tool("exact_options", show=[p["target"] for p in r["points"]], folder="which", engine="cycles", samples=16)
assert [p["target"] for p in asked["points"]] == [p["target"] for p in r["points"]] and asked["ask"].count("Which one") == 1, asked
assert sorted(os.listdir(path("options/which"))) == ["1.png", "2.png", "all.png", "sheet.png"] and os.listdir(path("options")) == ["which"], "a picture is missing or was left behind"

# See it first.
wish = {"id": "tip", "target": tip, "move": {"by": [1, 0, 0], "unit": "mm", "axes_of": "Ship 2"}, "frame": 148}
shown = tool("exact_options", id="tip", target=tip, frame=148, folder="tip", engine="cycles", samples=16, close_up_mm=60,
             options=[{"name": "one", "move": wish["move"]}, {"name": "ten", "move": {**wish["move"], "by": [10, 0, 0]}}])
assert len({open(path(o["image"]), "rb").read() for o in shown["options"]}) == 3, "the pictures look the same"
plan = tool("exact_plan", **wish)
fact["plan"] = plan
assert "Ship 2 is scaled, so in its own units that is 0.8 mm" in plan["meaning"], plan["meaning"]
assert abs(plan["stored"]["stored_mm"] - 1) < .001 and plan["also"]["handles_placed_again"] and not plan["conflicts"], plan
tool("save_blend", output="1-shown.blend")
assert read("1-shown") == zero, "looking changed the file"

# The artist works on, and the plan is old.
alone("exact_hands.py", "turn", path("1-shown.blend"), path("2-turned.blend"))
two = read("2-turned")
tool("open_blend", path="2-turned.blend")
said = tool("exact_apply", ok=False, **wish, plan=plan["plan"])
fact["refusal"] = said
new = "objects/Comms mast/data/splines/0/bezier_points/0"
assert "nothing was written" in said and new in said, said
tool("save_blend", output="3-refused.blend")
assert read("3-refused") == two, "a refused edit changed the file"

# The new request it offers, sent twice.
ask = json.loads(said[said.index("exact_apply with ") + 17:].splitlines()[0])
assert ask["target"] == new, ask
done = tool("exact_apply", **ask)
again = tool("exact_apply", **ask)
assert done["changed"] and again == {**again, "already_applied": True, "changed": False}, again
drive.server.kill()
drive.server.wait()
start("core,advanced,editable")
tool("list_objects")
tool("save_blend", output="4-moved.blend")
four = read("4-moved")
hull = [row[0] for row in zero["Ship 2"]["world"][:3]]
long = math.hypot(*hull)
moved = step(world(two["Comms mast"], two["Comms mast"]["points"][0]["co"]), world(four["Comms mast"], four["Comms mast"]["points"][0]["co"]))
off = max(abs(a - b / long * .001) for a, b in zip(moved, hull)) * 1000
fact["moved_mm"], fact["off_by_mm"] = math.hypot(*moved) * 1000, off
assert off < .001, (moved, hull)
assert without(four, "Comms mast") == without(two, "Comms mast"), "another object changed"
rest = lambda s: [{k: v for k, v in p.items() if not k.startswith("handle_")} for p in s["Comms mast"]["points"][1:]]
assert rest(four) == rest(two), "another point changed"
assert four["Comms mast"]["points"][2:] == two["Comms mast"]["points"][2:], "a handle further along changed"

# The artist goes on with the file; the edit is taken out in another session.
stop()
alone("exact_hands.py", "work", path("4-moved.blend"), path("5-worked.blend"))
five = read("5-worked")
start("core,advanced,editable")
tool("open_blend", path="5-worked.blend")
listed = tool("exact_plan")["edits"]
assert [(e["id"], e["target"], e["state"]) for e in listed] == [("tip", new, "in the scene")], listed
# The address read in the first session, before the artist gave the name to another object.
said = tool("set_props", ok=False, target=tip, props={"radius": 2})
assert "Antenna 1" in said and "nothing was changed" in said, said  # four antennas: which one is asked first
said = tool("set_props", ok=False, target=tip, props={"radius": 2})
assert "Comms mast" in said and "Nothing was changed" in said, said
plan = tool("exact_plan", undo="tip")
tool("exact_apply", undo="tip", plan=plan["plan"])
tool("save_blend", output="6-out.blend")
six = read("6-out")
assert without(six, "Comms mast") == without(five, "Comms mast"), "another object changed"
want = [c + d for c, d in zip(two["Comms mast"]["points"][0]["co"], (0, .05, 0))]
off = max(abs(a - b) for a, b in zip(six["Comms mast"]["points"][0]["co"], want))
fact["left_after_undo_mm"] = off * 1000
assert off < 3e-7, "the artist's drag did not stay as it was"
assert rest(six) == rest(five), "another point changed"

# Numbers in a scene file are not cargo for a game.
tool("export_model", output="ships.glb", budget="desktop")
with open(path("ships.glb"), "rb") as f:
    assert b"bgmcp_exact" not in f.read(), "notes went into the game file"

# Settings: what an address named when it was read.
tool("describe", target="objects/Antenna 4/data/splines/0/bezier_points/1", props=["radius"])
tool("set_props", target="objects/Antenna 4", props={"name": "Spare"})
tool("set_props", target="objects/Antenna 3", props={"name": "Antenna 4"})
said = tool("set_props", ok=False, target="objects/Antenna 4/data/splines/0/bezier_points/1", props={"radius": 2})
assert "objects/Spare/" in said, said
r = tool("exact_plan", id="far", target="objects/Ship 1", move={"by": [1, 0, 0], "unit": "mm", "space": "world"})
said = tool("set_props", ok=False, target="objects/Ship 1", props={"location": [1000000, 0, 0]})
assert "Ship 2" in said and "nothing was changed" in said, said  # and of four ships
tool("set_props", target="objects/Ship 1", props={"location": [1000000, 0, 0]})
said = tool("exact_plan", ok=False, id="far", target="objects/Ship 1", move={"by": [1, 0, 0], "unit": "mm", "space": "world"})
assert "62.5 mm" in said and "Nothing was changed" in said, said
fact["far_away"] = said
tool("exact_mark", name="plug", target=new)
assert tool("exact_plan", id="p", target="mark:plug", add={"radius": .1})["target"] == new
stop()
with open(path("exact.json"), "w") as f:
    json.dump(fact, f, indent=1)
print(json.dumps(fact, indent=1))
print("ALL OK")
