"""One hero object whose material was made by hand: an AI adjusts the look, the artist goes on working, the AI adjusts again.

    BLENDER_PATH=... python3 tests/hero_e2e.py target/debug/blender-gpu-mcp OUT_DIR

  a look artist makes a brass lantern > the AI shows two looks from the same camera > one is accepted, a part of it is
  turned down, and the key that wears the same brass keeps it > the artist tunes the AI's slider, recolors a ramp, paints and
  dents > the AI changes the look again and has to ask > undo > redo > everything taken out.

Steps by hand are a script in a Blender without the add-on (tests/editable/hero_hands.py), and so is the reader
(hero_read.py). The artist here is that script: this shows what survives, not that an artist likes it.
"""
# proof: {exe} {ws}
import json
import os
import sys

exe, ws = sys.argv[1], os.path.abspath(sys.argv[2])
os.makedirs(ws, exist_ok=True)
here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(here, "editable"))
import drive
from drive import alone, start, stop, tool

drive.exe, drive.ws = exe, ws
O = {"object": "Lantern", "material": "Old Brass"}
WARM = [{"id": "warmer", "input": "Base Color", "tint": [1, .74, .5], "brightness": 1.35, "amount": .8}, {"id": "duller", "input": "Roughness", "times": 1.5}]
GREEN = [{"id": "verdigris", "input": "Base Color", "tint": [.25, .85, .7], "brightness": 1.6, "saturation": .7, "where": {"on": "crevices", "size": .15}},
         {"id": "crust", "input": "Metallic", "times": .35, "where": {"on": "crevices", "size": .15}}]


def path(name):
    return os.path.join(ws, name)


def read(name, picture=False):
    alone("hero_read.py", path(name + ".blend"), path(name + ".json"), *([path(name + ".png")] if picture else []))
    with open(path(name + ".json")) as f:
        return json.load(f)


def own(f, m):
    return {k: f["materials"][m][k] for k in ("nodes", "wires", "drivers")}


def change(who, **ask):
    plan = tool("look_plan", **who, **ask)
    return plan, tool("look_apply", **who, plan=plan["plan"], **ask)


alone("hero_hands.py", "make", "-", path("0-hero.blend"))
zero = read("0-hero")

start("core,editable,surface")
tool("open_blend", path="0-hero.blend")
known = tool("look_plan", **O)
fact = {"made_by": "a script standing in for a look artist", "what_feeds_it": known["inputs"]["Principled BSDF"]["Base Color"]}
assert "brass tones" in fact["what_feeds_it"], known["inputs"]
shown = tool("look_options", **O, options=[{"name": "warm", "adjust": WARM, "resolve": {"shared": "own"}}, {"name": "verdigris", "adjust": GREEN, "resolve": {"shared": "own"}}],
             engine="cycles", samples=24, width=384, folder="lantern")
assert len({open(path(o["image"]), "rb").read() for o in shown["options"]}) == 3
tool("save_blend", output="1-shown.blend")
ask = tool("look_plan", **O, adjust=WARM, without=["duller"])
fact["question"] = ask["ask"]
assert ask["also_on"] == ["Old Key"] and [c["id"] for c in ask["conflicts"]] == ["shared"], ask
tool("look_apply", ok=False, **O, adjust=WARM, without=["duller"], plan=ask["plan"])
_, done = change(O, adjust=WARM, without=["duller"], resolve={"shared": "own"})
mine = {"object": "Lantern", "material": done["material"]}
B = done["material"]
tool("save_blend", output="2-warm.blend")
stop()

one, two = read("1-shown"), read("2-warm")
assert one == zero, "showing options changed the file"
assert own(two, B) == own(zero, "Old Brass"), "a node of the artist was written"
assert list(two["materials"][B]["added"]) == ["warmer"], "the part that was turned down is there"
assert two["objects"]["Old Key"] == zero["objects"]["Old Key"] and two["materials"]["Old Brass"]["nodes"] == zero["materials"]["Old Brass"]["nodes"] and not two["materials"]["Old Brass"]["added"], "the key changed"
assert all(two["objects"][k] == zero["objects"][k] for k in zero["objects"] if k != "Lantern")

alone("hero_hands.py", "tune", path("2-warm.blend"), path("3-tuned.blend"))
start("core,editable,surface")
tool("open_blend", path="3-tuned.blend")
seen = tool("look_plan", **mine)["adjustments"]["warmer"]
assert seen["by_hand"] == ["amount"], seen
more = [*GREEN, {"id": "warmer", "amount": 1, "brightness": 1.5}]
ask = tool("look_plan", **mine, adjust=more)
assert [c["id"] for c in ask["conflicts"]] == ["warmer:amount"], ask["conflicts"]
fact["second_question"] = ask["ask"]
change(mine, adjust=more, resolve={"warmer:amount": "keep"})
tool("save_blend", output="4-verdigris.blend")
r = tool("export_model", output="lantern.glb", budget="desktop")
fact["export_says"] = r["warnings"]
assert any(w.startswith(f"{B} has another colour in the file") for w in r["warnings"]) and any(w.startswith(f"{B} loses its roughness and metallic") for w in r["warnings"]), r["warnings"]
with open(path("lantern.glb"), "rb") as f:
    assert b"bgmcp_looks" not in f.read(), "notes for undo went into the game file"
bake = tool("surface_bake", object="Lantern", name="lantern", size=1024, samples=4, ao_samples=16, unwrap=True)
assert bake["kept"] == ["Smoked Glass", "Flame"], bake
tool("export_model", output="lantern-baked.glb", budget="desktop", objects=["Lantern"])
assert "colour" not in drive.said, drive.said
with open(path("lantern-baked.glb"), "rb") as f:
    b = f.read()
made = {m["name"]: m for m in json.loads(b[20:20 + int.from_bytes(b[12:16], "little")])["materials"]}
assert "baseColorTexture" in made[bake["material"]]["pbrMetallicRoughness"] and "metallicRoughnessTexture" in made[bake["material"]]["pbrMetallicRoughness"], made
assert made["Smoked Glass"]["extensions"]["KHR_materials_transmission"]["transmissionFactor"] == 1 and made["Flame"]["emissiveFactor"][0] > .9, made
tool("save_blend", output="8-baked.blend")
tool("open_blend", path="4-verdigris.blend")
change(mine, undo=True)
tool("save_blend", output="5-undone.blend")
change(mine, redo=True)
tool("save_blend", output="6-redone.blend")
change(mine, remove=["warmer", "verdigris", "crust"])
tool("save_blend", output="7-bare.blend")
stop()

three, four, five, six, seven = read("3-tuned", True), read("4-verdigris", True), read("5-undone", True), read("6-redone", True), read("7-bare")
assert own(four, B) == own(three, B) != own(zero, "Old Brass"), "the artist's latest nodes were not kept"
assert four["objects"] == three["objects"], "paint, dent, light, camera or place changed"
assert four["materials"][B]["added"]["warmer"]["sliders"]["Amount"] == .3 and four["materials"][B]["added"]["warmer"]["sliders"]["Brightness"] == 1.5
assert four["pixels"] != three["pixels"]
assert five["pixels"] == three["pixels"], "after undo the picture is another one"
assert {k: five["materials"][B][k] for k in ("nodes", "wires", "added")} == {k: three["materials"][B][k] for k in ("nodes", "wires", "added")} and five["groups"] == three["groups"]
assert six["pixels"] == four["pixels"], "redo gives another picture"
assert own(seven, B) == own(three, B) and not seven["groups"] and not seven["materials"][B]["added"], "taking everything out left something"
read("8-baked", True)
alone("psnr.py", path("4-verdigris.png"), path("8-baked.png"), path("diff.json"))
with open(path("diff.json")) as f:
    fact["baked_against_nodes_psnr_db"] = json.load(f)["psnr"]
assert fact["baked_against_nodes_psnr_db"] > 30, "the baked lantern looks like another one"
fact["survived"] = {"nodes": len(own(three, B)["nodes"]), "wires": len(own(three, B)["wires"]), "painted_points": three["objects"]["Lantern"]["grime"][0], "objects": len(three["objects"])}
fact["groups_after_taking_all_out"] = seven["groups"]
with open(path("hero.json"), "w") as f:
    json.dump(fact, f, indent=1)
print(json.dumps(fact, indent=1))
print("ALL OK")
