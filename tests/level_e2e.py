"""A game level that must export again correctly after an AI has changed the world around the gameplay.

    BLENDER_PATH=... python3 tests/level_e2e.py target/debug/blender-gpu-mcp OUT_DIR

  a world made > a level designer adds crates, spawns, a trigger and a gate by hand > export > the AI moves the creek
  and adds trees > export to the same name > undo > export > a layer too dense for a game > a budget that is broken.

The files are read twice: by a small glTF reader here, and by three.js in a browser (needs Node 20 or later; the first
run downloads three.js). Writes level.json. Steps by hand are a script in a Blender without the add-on.
"""
# proof: {exe} {ws}
import hashlib
import json
import math
import os
import re
import struct
import subprocess
import sys

exe, ws = sys.argv[1], os.path.abspath(sys.argv[2])
os.makedirs(ws, exist_ok=True)
here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(here, "editable"))
import drive
from drive import alone, asked, change, start, stop, tool

drive.exe, drive.ws = exe, ws
W = "Outpost"
WORLD = {"seed": 31, "size": 48, "resolution": 129, "season": "summer", "ground": {"relief": 2.5, "feature_size": 18},
         "hills": [{"id": "knoll", "at": [14, 14], "radius": 12, "height": 4}],
         "streams": [{"id": "creek", "points": [[2, 24], [-1, 8], [1, -6], [-2, -24]], "width": 2.4, "depth": 0.5, "bank": 2}],
         "layers": [{"id": "oaks", "kind": "broadleaf", "density": 0.02, "spacing": 4.5, "shore": [2.5, 30], "size": 5},
                    {"id": "stones", "kind": "rock", "density": 0.5, "spacing": 0.8, "shore": [-0.3, 0.8], "scale": [0.4, 1.2]}]}
PLANT = re.compile(rf"{W} (oaks|stones) \d+")


def glb(name):
    """Every node of a GLB with a digest of all it is made of. Its own reader: no Blender, no library."""
    with open(os.path.join(ws, name), "rb") as f:
        b = f.read()
    assert b[:4] == b"glTF" and struct.unpack("<I", b[8:12])[0] == len(b)
    n = struct.unpack("<I", b[12:16])[0]
    d, raw = json.loads(b[20:20 + n]), b[28 + n:]

    def bytes_of(view):
        v = d["bufferViews"][view]
        return raw[v.get("byteOffset", 0):v.get("byteOffset", 0) + v["byteLength"]]

    def plain(x, key=""):
        """The same thing with every index replaced by what it points to, so two files can be compared."""
        if isinstance(x, dict):
            return {k: plain(v, k) for k, v in sorted(x.items())}
        if isinstance(x, list):
            return [plain(v, key) for v in x]
        if isinstance(x, int) and key in ("POSITION", "NORMAL", "TEXCOORD_0", "COLOR_0", "TANGENT", "indices", "input", "output"):
            a = d["accessors"][x]
            return [hashlib.sha256(bytes_of(a["bufferView"])).hexdigest(), a["count"], a["type"], a["componentType"]]
        if isinstance(x, int) and key == "material":
            return plain(d["materials"][x])
        if isinstance(x, int) and key == "index":
            return hashlib.sha256(bytes_of(d["images"][d["textures"][x]["source"]]["bufferView"])).hexdigest()
        return x
    nodes, names = d["nodes"], [q["name"] for q in d["nodes"]]
    assert len(set(names)) == len(names), "two nodes share a name"
    parent = {c: q["name"] for q in nodes for c in q.get("children", [])}
    out = {}
    for i, q in enumerate(nodes):
        out[q["name"]] = {"parent": parent.get(i), "place": [q.get(k) for k in ("translation", "rotation", "scale")], "extras": q.get("extras"),
                          "mesh": q.get("mesh"), "shape": plain(d["meshes"][q["mesh"]]["primitives"]) if "mesh" in q and not PLANT.fullmatch(q["name"]) else None}
    clips = {a["name"]: [[names[c["target"]["node"]], c["target"]["path"], plain(a["samplers"][c["sampler"]])] for c in a["channels"]] for a in d.get("animations", [])}
    stone = [p["attributes"] for m in d["meshes"] if m["name"].startswith(f"{W} stones") for p in m["primitives"]]
    first = [d["accessors"][p["COLOR_0"]] for p in stone]
    kind = {5121: ("B", 255), 5123: ("H", 65535), 5126: ("f", 1)}
    colours = [[v / kind[a["componentType"]][1] for v in struct.unpack_from("<3" + kind[a["componentType"]][0], bytes_of(a["bufferView"]))] for a in first]
    return {"stone": colours, "nodes": out, "clips": clips, "sha": hashlib.sha256(b).hexdigest(), "bytes": len(b)}


def export(name, **more):
    r = tool("export_model", output=name + ".glb", budget="desktop", **more)["asset"]["stats"]
    return glb(name + ".glb"), r


def by_hand(f):
    return {k: v for k, v in f["nodes"].items() if not k.startswith(W)}


def plants(f, layer):
    return {k: v["place"] for k, v in f["nodes"].items() if k.startswith(f"{W} {layer} ")}


start("core,editable")
tool("reset_scene")
change(W, change=WORLD)
tool("save_blend", output="0-world.blend")
stop()
alone("level_hands.py", os.path.join(ws, "0-world.blend"), os.path.join(ws, "1-level.blend"))

start("core,editable")
tool("open_blend", path="1-level.blend")
one, stats = export("level-1")
assert stats["plants"] == {f"{W} oaks": len(plants(one, "oaks")), f"{W} stones": len(plants(one, "stones"))} and len(plants(one, "oaks")) > 30, stats
assert "Marble comes out white" in drive.said and drive.said.count("comes out white") == 1, drive.said
assert all(max(c) < .5 for c in one["stone"]), one["stone"]  # grey rock and green moss, not the white of a colour that was lost
again, _ = export("level-1b")
assert again["sha"] == one["sha"], "the same level gives another file"
assert stats["materials"] == 8, stats["materials"]
fact = {"made_by": "a script standing in for a level designer", "plants": stats["plants"], "nodes_by_hand": len(by_hand(one)), "bytes": one["bytes"], "different_plant_meshes": len({v["mesh"] for k, v in one["nodes"].items() if PLANT.fullmatch(k)})}
before = {o["name"] for o in tool("list_objects")["objects"]}

plan, _ = change(W, change={"streams": [{"id": "creek", "shift": [1.2, 0]}], "layers": [{"id": "oaks", "density": 0.026}]})
fact["questions"] = list(asked)
assert any("Crate_03 stands on ground" in q for q in asked), asked
two, _ = export("level-2")
assert {o["name"] for o in tool("list_objects")["objects"]} == before, "the export left something in the scene"
assert by_hand(two) == by_hand(one) and two["clips"] == one["clips"], "the gameplay is not the same"
assert two["nodes"][f"{W} ground"]["shape"] != one["nodes"][f"{W} ground"]["shape"] and two["nodes"][f"{W} ground"]["extras"] == one["nodes"][f"{W} ground"]["extras"]
a, b = plants(one, "oaks"), plants(two, "oaks")
kept = [k for k in a if k in b]
assert len(kept) > .85 * len(a) and len(b) > len(a) + 4, (len(a), len(b), len(kept))
moved = [k for k in kept if math.dist(a[k][0][::2], b[k][0][::2]) > 1e-4 or a[k][1:] != b[k][1:]]
assert not moved, moved
fact["oaks"] = {"before": len(a), "after": len(b), "same_name_and_place": len(kept)}

change(W, undo=True)
back, _ = export("level-3")
assert back["sha"] == one["sha"], "after undo the export is another file"

# What does not fit in a game is said, and never replaces a good file.
change(W, change={"layers": [{"id": "grass", "kind": "grass", "density": 6, "spacing": 0.3, "shore": [0.4, 12]}]})
r = tool("export_model", output="level-4.glb", budget="desktop")
assert list(r["asset"]["stats"]["left_out"]) == [f"{W} grass"] and "grass is not in the file" in drive.said, drive.said
tool("export_model", ok=False, output="level-1.glb", budget="phone", strict=True)
assert glb("level-1.glb")["sha"] == one["sha"], "a refused export replaced the good file"
stop()

web = os.path.join(here, "web-check")
if not os.path.isdir(os.path.join(web, "node_modules", "three")):
    subprocess.run(["npm", "ci", "--silent"], cwd=web, check=True)
subprocess.run(["node", "level.mjs", ws, os.path.join(ws, "three.json"), "level-1.glb", "level-2.glb"], cwd=web, check=True)
with open(os.path.join(ws, "three.json")) as f:
    first, second = json.load(f).values()
assert first["errors"] == second["errors"] == 0, (first["messages"], second["messages"])
assert first["moving"] == second["moving"] == ["Gate_DoorAction"]
spawns = [k for k in first["nodes"] if k.startswith("SPAWN")]
assert len(first["nodes"]) == len(second["nodes"]) == 10 and len(spawns) == 2, list(first["nodes"])
gap = {k: abs(first["nodes"][k]["over_ground"] - second["nodes"][k]["over_ground"]) for k in first["nodes"] if not k.endswith("ground")}
fact["in_three_js"] = {"triangles": [first["triangles"], second["triangles"]], "ground_moved_under_gameplay_m": max(gap.values())}
assert max(gap.values()) < .01, gap
with open(os.path.join(ws, "level.json"), "w") as f:
    json.dump(fact, f, indent=1)
print(json.dumps(fact, indent=1))
print("ALL OK")
