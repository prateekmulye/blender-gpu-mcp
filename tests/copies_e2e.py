"""One stone out of two thousand, through the real server: found under a pixel, looked at, moved, saved, worked on by
hand, opened again and put back. A script in plain Blender reads every copy and plays the artist.

    BLENDER_PATH=/path/to/blender python3 tests/copies_e2e.py target/release/blender-gpu-mcp /tmp/new-folder
"""
# proof: {exe} {ws}
import json
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "editable"))
import drive
from drive import alone, start, stop, tool

exe, ws = sys.argv[1], os.path.abspath(sys.argv[2])
drive.exe, drive.ws = exe, ws
os.makedirs(ws, exist_ok=True)
fact = {}


def path(name):
    return os.path.join(ws, name)


def read(name):
    alone("copies_hands.py", "read", path(name + ".blend"), path(name + ".json"))
    with open(path(name + ".json")) as f:
        return json.load(f)


def changed(a, b, name="Stones", now="Stones"):
    """The numbers of the copies that are not the same, with nothing added or lost."""
    a, b = a["copies"][name], b["copies"][now]
    assert len(a) == len(b), (len(a), len(b))
    return [i for i, (x, y) in enumerate(zip(a, b)) if x != y]


start("core,worlds,editable")
tool("set_camera", location=[0, -30, 14], target=[0, 0, 1], lens_mm=40)
tool("terrain_new", name="Land", preset="hills", size=80, resolution=129, seed=4)
for i in range(2):
    tool("prop_new", name=f"stone {i}", kind="rock", seed=i + 1, location=[0, 0, -500])
tool("prop_new", name="Lantern", kind="lamp", seed=1, location=[0, 0, 12])
tool("scatter", name="Stones", surface="Land", objects=["stone 0", "stone 1"], count=2000, seed=3)
tool("save_blend", output="0-made.blend")
zero = read("0-made")
fact["copies"] = len(zero["copies"]["Stones"])
assert fact["copies"] > 1000, fact

# The stone in the middle of the picture.
look = {"camera": "Camera"}
found = None
for dy in range(0, 400, 25):
    r = tool("exact_find", copies=True, object="Stones", pixel=[960, 540 + dy], **look)
    if r["sure"] and r["copies"][0].get("under_the_pixel"):
        found = r
        break
assert found, "no stone under any of the pixels"
stone = found["target"]
at = found["copies"][0]["at"]
fact["found"] = found["copies"][0]
which = min(range(fact["copies"]), key=lambda i: math.dist(at, [zero["copies"]["Stones"][i][1][k] for k in (3, 7, 11)]))

# Look first: pictures and a plan leave the file as it is.
wish = {"id": "stone", "target": stone, "move": {"by": [0, 0, 50], "unit": "cm", "space": "world"}, "set": {"size": 2}}
shown = tool("exact_options", id="stone", target=stone, folder="stone", engine="cycles", samples=16, close_up_mm=6000,
             options=[{"name": "up", "move": wish["move"], "set": {"size": 2}}, {"name": "gone", "set": {"hide": True}}], **look)
assert len({open(path(o["image"]), "rb").read() for o in shown["options"]}) == 3, "the pictures look the same"
plan = tool("exact_plan", **wish)
assert plan["also"]["copies"] == {"changed": 1, "of": fact["copies"]}, plan
tool("save_blend", output="1-shown.blend")
assert read("1-shown") == zero, "looking changed the file"

done = tool("exact_apply", **wish, plan=plan["plan"])
assert done["changed"]
tool("save_blend", output="2-moved.blend")
two = read("2-moved")
assert changed(zero, two) == [which], "another stone changed"
a, b = zero["copies"]["Stones"][which][1], two["copies"]["Stones"][which][1]
fact["moved_mm"] = [(b[k] - a[k]) * 1000 for k in (3, 7, 11)]
assert max(abs(x - y) for x, y in zip(fact["moved_mm"], (0, 0, 500))) < .01, fact
assert {k: v["at"] for k, v in two["objects"].items()} == {k: v["at"] for k, v in zero["objects"].items()}, "an object moved"

# The artist renames things and moves the lantern. Another session takes the edit out.
stop()
alone("copies_hands.py", "work", path("2-moved.blend"), path("3-worked.blend"))
start("core,worlds,editable")
tool("open_blend", path="3-worked.blend")
listed = tool("exact_plan")["edits"]
assert [(e["id"], e["state"]) for e in listed] == [("stone", "in the scene")] and listed[0]["target"].startswith("objects/Boulders/copies/"), listed
tool("export_model", output="stones.glb", budget="desktop")
plan = tool("exact_plan", undo="stone")
tool("exact_apply", undo="stone", plan=plan["plan"])
tool("save_blend", output="4-out.blend")
four, three = read("4-out"), read("3-worked")
assert changed(zero, four, now="Boulders") == [], "the scatter is not what it was"
assert four["objects"]["Lantern"] == three["objects"]["Lantern"] != zero["objects"]["Lantern"], "the hand work was lost"
assert len(four["objects"]["Boulders"]["modifiers"]) == len(zero["objects"]["Stones"]["modifiers"]), "a modifier stayed behind"
stop()
print(json.dumps(fact, indent=1))
print("ALL OK")
