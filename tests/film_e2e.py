"""A film shot built from linked assets, worked on by an AI through the server while other departments keep theirs.

    BLENDER_PATH=... python3 tests/film_e2e.py target/debug/blender-gpu-mcp OUT_DIR

  assets authored in files of their own > shot laid out and animated by hand > two versions from the moving camera >
  one accepted > undo and redo > a tool asked to change a linked roof refuses > the asset department publishes a new
  shrine > the shot picks it up and the ground is held under its wider steps.

Steps by hand are scripts in a Blender without the add-on, and a separate reader opens every saved file.
Writes film.json. Uses only the standard library.
"""
# proof: {exe} {ws}
import hashlib
import json
import os
import sys

exe, ws = sys.argv[1], os.path.abspath(sys.argv[2])
os.makedirs(ws, exist_ok=True)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "editable"))
import drive
from drive import alone, answers, asked, change, start, stop, tool

drive.exe, drive.ws = exe, ws
W = "Glen"
WORLD = {"seed": 23, "size": 80, "resolution": 257, "season": "spring", "ground": {"relief": 4, "feature_size": 26},
         "hills": [{"id": "back", "at": [14, 34], "radius": 26, "height": 10}, {"id": "side", "at": [-32, 12], "radius": 20, "height": 7}],
         "streams": [{"id": "burn", "points": [[6, 40], [1, 24], [3, 10], [-1, 0], [1, -14], [-3, -40]], "width": 2.8, "depth": 0.6, "bank": 3}],
         "light": {"elevation": 24, "direction": 215, "strength": 3, "warmth": 0.4},
         "layers": [{"id": "cherry", "kind": "blossom", "density": 0.012, "spacing": 5, "shore": [3.5, 40], "size": 5.5, "trunk": 0.5},
                    {"id": "stones", "kind": "rock", "density": 1.1, "spacing": 0.55, "shore": [-0.4, 0.8], "scale": [0.35, 1.4]},
                    {"id": "grass", "kind": "grass", "density": 6, "spacing": 0.25, "shore": [0.3, 16], "scale": [0.4, 0.9]}]}
MOVE = {"streams": [{"id": "burn", "shift": [1.1, 0]}], "layers": [{"id": "cherry", "density": 0.022}]}


def files():
    return {f: hashlib.sha256(open(os.path.join(ws, "assets", f), "rb").read()).hexdigest() for f in ("shrine.blend", "crane.blend")}


def read(blend):
    return drive.read(blend, "film_read.py")


def theirs(a, b):
    """Every other department's work is the same in both files."""
    for k in ("libraries", "linked", "overrides", "instances", "camera", "frames"):
        assert a[k] == b[k], (k, a[k], b[k])


fact = {"made_by": "scripts standing in for four departments"}
alone("assets.py", os.path.join(ws, "assets"))
start()
tool("reset_scene")
change(W, change=WORLD)
tool("save_blend", output="0-world.blend")
stop()
alone("film_hands.py", os.path.join(ws, "0-world.blend"), os.path.join(ws, "1-shot.blend"), os.path.join(ws, "assets"))
owned, shot = files(), read("1-shot.blend")
assert all(q["path"].startswith("//") and q["found"] for q in shot["libraries"].values()) and len(shot["libraries"]) == 2, shot["libraries"]
assert shot["overrides"]["Crane Rig"]["keys"] and all(v["shrine.blend"] > .01 for v in shot["seen"].values()), shot["seen"]

# Two versions from the shot's own camera, then one of them. The ground stays under both shrines, and every frame stays clear.
start()
tool("open_blend", path="1-shot.blend")
rows = [{"name": "a-little", "change": {"streams": [{"id": "burn", "shift": [0.6, 0]}]}}, {"name": "closer", "change": MOVE}]
for q in rows:
    q["resolve"] = answers(tool("world_plan", world=W, change=q["change"])["conflicts"])
asked.clear()
shown = tool("world_options", world=W, folder="options", width=480, engine="cycles", samples=8, options=rows)
assert shown["camera"] == "Shot Camera" and len({open(os.path.join(ws, o["image"]), "rb").read() for o in shown["options"]}) == 3
plan, _ = change(W, change=MOVE)
fact["questions"], fact["trees"], fact["notes"] = sorted(asked), plan["plants"]["cherry"], plan["notes"]
assert any("Shrine Main stands on ground" in q for q in asked), asked
tool("save_blend", output="2-closer.blend")
after = read("2-closer.blend")
theirs(shot, after)
assert files() == owned, "an asset file was written"
assert after["stands"] == shot["stands"] and after["world"] != shot["world"], (shot["stands"], after["stands"])
key = min(shot["plants"]["Glen cherry"].items(), key=lambda q: abs(q[1][0] + 6.75) + abs(q[1][1] + 8.58))  # the big tree the shot opens on
assert after["plants"]["Glen cherry"].get(key[0]) == key[1], "the tree the shot is framed around is gone"
fact["shrine_share_of_picture"] = {f: [shot["seen"][f]["shrine.blend"], after["seen"][f]["shrine.blend"]] for f in shot["seen"]}
assert all(b > .8 * a for a, b in fact["shrine_share_of_picture"].values()), fact["shrine_share_of_picture"]
fact["crane_share_of_picture"] = {f: [shot["seen"][f]["crane.blend"], after["seen"][f]["crane.blend"]] for f in shot["seen"]}

# Undo gives the shot back, redo the change.
assert not change(W, undo=True)[0]["resolve"]
tool("save_blend", output="3-undone.blend")
undone = read("3-undone.blend")
theirs(shot, undone)
assert undone["world"] == shot["world"] and undone["plants"] == shot["plants"], "undo left something behind"
change(W, redo=True)

# A linked roof is not this shot's to move. The refusal says so, and the scene is as it was.
said = tool("transform", ok=False, name="Roof", location=[0, 0, 9])
assert "shrine.blend" in said and "library override" in said, said
tool("save_blend", output="4-redone.blend")
again = read("4-redone.blend")
theirs(shot, again)
assert again["world"] == after["world"] and again["plants"] == after["plants"], "redo is not what it was"
stop()

# The asset department publishes a new shrine under the same name. The shot picks it up; the world notices its wider steps.
alone("assets.py", os.path.join(ws, "assets"), "shrine-2")
new = files()
assert new["shrine.blend"] != owned["shrine.blend"] and new["crane.blend"] == owned["crane.blend"]
start()
tool("open_blend", path="4-redone.blend")
plan, _ = change(W, change={})
fact["new_asset_notes"] = plan["notes"]
assert any("Shrine Main was moved or changed" in q for q in plan["notes"]), plan["notes"]
change(W, change={"streams": [{"id": "burn", "shift": [0.3, 0]}]})
tool("save_blend", output="5-new-shrine.blend")
last = read("5-new-shrine.blend")
stop()
assert files() == new
assert "Finials" in last["linked"] and last["overrides"] == shot["overrides"] and last["camera"] == shot["camera"] and last["instances"] == shot["instances"]
gap = {k: max(abs(a - b) for a, b in zip(last["stands"][k][:4], again["stands"][k][:4])) for k in last["stands"]}
fact["ground_moved_under_shrines_m"] = gap
assert max(gap.values()) < .002, gap
with open(os.path.join(ws, "film.json"), "w") as f:
    json.dump(fact, f, indent=1)
print(json.dumps(fact, indent=1))
print("ALL OK")
