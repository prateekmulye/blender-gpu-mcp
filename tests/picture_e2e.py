"""A correction of the picture alone, through the real server: a passing buoy is made brighter in its shot. Blender without
the add-on renders the files before and after, and compares every pixel of several frames.

    BLENDER_PATH=/path/to/blender python3 tests/picture_e2e.py target/release/blender-gpu-mcp /tmp/new-folder
"""
# proof: {exe} {ws}
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "editable"))
import drive
from drive import alone, start, stop, tool

exe, ws = sys.argv[1], os.path.abspath(sys.argv[2])
drive.exe, drive.ws = exe, ws
os.makedirs(ws, exist_ok=True)
FRAMES, fact = (1, 13, 24), {}


def path(name):
    return os.path.join(ws, name)


def read(name):
    alone("picture_hands.py", "read", path(name + ".blend"), path(name + ".npz"), *map(str, FRAMES))
    with np.load(path(name + ".npz")) as z:
        return {k: z[k] for k in z.files}


def differs(a, b, f):
    return (a[f"f{f}"] != b[f"f{f}"]).any(axis=2)


def ring(at, r):
    yy, xx = np.mgrid[:270, :480]
    return np.hypot(xx + .5 - at[0], yy + .5 - at[1]) < r


start("core,worlds,render,animation,editable")
tool("set_camera", location=[0, -14, 5], target=[0, 0, 1], lens_mm=40)
tool("terrain_new", name="Land", preset="hills", size=60, resolution=129, seed=4)
tool("prop_new", name="Buoy", kind="rock", seed=1, location=[-3, -2, 3])
tool("prop_new", name="Lamp", kind="lamp", seed=1, location=[4, 0, 2])
tool("set_timeline", frame_start=1, frame_end=24)
for f, x in ((1, -3), (24, 3)):
    drive.rpc("tools/call", {"name": "keyframe", "arguments": {"object": "Buoy", "frame": f, "location": [x, -2, 3]}})
tool("compositor", effects=[{"effect": "vignette"}])
tool("set_timeline", frame=1)
tool("save_blend", output="0-made.blend")
zero = read("0-made")

# The first plan says that nothing in the scene moves, and what else is in the circle.
wish = {"id": "buoy", "target": "objects/Buoy", "picture": {"exposure": 1, "saturation": 1.3, "radius_mm": 900}}
shown = tool("exact_options", id="buoy", target="objects/Buoy", folder="buoy", engine="cycles", samples=8,
             options=[{"name": "brighter", "picture": wish["picture"]}, {"name": "darker", "picture": {"exposure": -1, "radius_mm": 900}}])
assert len({open(path(o["image"]), "rb").read() for o in shown["options"]}) == 3, "the pictures look the same"
plan = tool("exact_plan", **wish)
assert "only the picture" in plan["meaning"] and "Land" in plan["also"]["picture"]["shows"], plan
assert plan["plan"] == shown["options"][1]["plan"], "the plan shown in the picture is another one"
fact["plan"] = plan["also"]["picture"]
tool("save_blend", output="1-shown.blend")
one = read("1-shown")
assert not any(differs(zero, one, f).any() for f in FRAMES) and one["compositor"] == zero["compositor"] and one["groups"] == zero["groups"], "looking changed the file"

done = tool("exact_apply", **wish, plan=plan["plan"])
assert done["changed"]
tool("save_blend", output="2-fixed.blend")
two = read("2-fixed")
assert two["scene"] == zero["scene"], "something in the scene changed"
wide = fact["plan"]["radius_px"] * 480 / 1920 + 1
fact["changed_pixels"] = {}
for f in FRAMES:
    d = differs(zero, two, f)
    at = zero[f"at{f}"]
    assert d.sum() > 300 and not (d & ~ring(at, wide * 1.3)).any(), (f, int(d.sum()))
    fact["changed_pixels"][f] = [int(d.sum()), d.size]
moved = np.linalg.norm(zero["at24"] - zero["at1"])
fact["the_buoy_crossed_pixels"] = float(moved)
assert moved > 100, fact

# Another look for the whole picture keeps the correction. Then the artist renames things and moves the lamp.
kept = tool("compositor", effects=[{"effect": "vignette"}, {"effect": "tint", "amount": .1}])
assert kept["kept"] == ["the picture correction buoy"], kept
tool("compositor", effects=[{"effect": "vignette"}])
tool("save_blend", output="3-again.blend")
three = read("3-again")
assert not any(differs(two, three, f).any() for f in FRAMES), "the correction is not what it was after the compositor was built anew"
stop()
alone("picture_hands.py", "work", path("3-again.blend"), path("4-worked.blend"))
start("core,worlds,render,animation,editable")
tool("open_blend", path="4-worked.blend")
listed = tool("exact_plan")["edits"]
assert [(e["id"], e["state"], e.get("problem")) for e in listed] == [("buoy", "in the scene", None)], listed
plan = tool("exact_plan", undo="buoy")
tool("exact_apply", undo="buoy", plan=plan["plan"])
tool("save_blend", output="5-out.blend")
five = read("5-out")
assert five["compositor"] == zero["compositor"] and five["groups"] == zero["groups"], "the compositor is not what it was"
# The same hand work on the file that never had the correction shows what must be left.
alone("picture_hands.py", "work", path("0-made.blend"), path("6-control.blend"))
six = read("6-control")
assert not any(differs(five, six, f).any() for f in FRAMES), "something of the correction stayed in the picture"
assert five["scene"] == six["scene"], "the scene is not what the hand work made"
assert json.loads(str(five["scene"]))["Lamp"] != json.loads(str(zero["scene"]))["Lamp"], "the hand work was lost"
stop()
print(json.dumps(fact, indent=1))
print("ALL OK")
