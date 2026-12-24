"""Whole-scene undo in a file an artist made: exact, also after saving over that file.

    BLENDER_PATH=... python3 tests/undo_opened.py target/debug/blender-gpu-mcp OUT_DIR

The file is made in a Blender without the add-on. It holds a dense rock (so the scene is not saved after every
call), an object linked from another file and a material made by hand.
"""
# proof: {exe} {ws}
import json
import os
import subprocess

import faults
from faults import Server, top
from undo import differs, digests

HANDS = r"""
import bpy, os, sys
ws = sys.argv[sys.argv.index("--") + 1]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.mesh.primitive_cone_add(); bpy.context.object.name = "Lamp"
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(ws, "lamp.blend"))
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.mesh.primitive_grid_add(x_subdivisions=400, y_subdivisions=400, size=4, location=(0, 0, -3)); bpy.context.object.name = "Rock"
bpy.ops.mesh.primitive_cube_add(location=(0, 0, 1)); o = bpy.context.object; o.name = "Crate"
m = bpy.data.materials.new("Old Brass"); m.use_nodes = True; t = m.node_tree
n = t.nodes.new("ShaderNodeTexNoise"); t.links.new(n.outputs["Color"], t.nodes["Principled BSDF"].inputs["Base Color"])
o.data.materials.append(m)
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(ws, "artist.blend"))
with bpy.data.libraries.load(os.path.join(ws, "lamp.blend"), link=True, relative=True) as (a, b): b.objects = ["Lamp"]
bpy.context.collection.objects.link(b.objects[0])
bpy.ops.wm.save_mainfile()
"""
LOOK = {"object": "Crate", "adjust": [{"id": "warm", "input": "Base Color", "tint": [1, .7, .4]}]}
VALE = {"world": "Vale", "change": {"seed": 4, "size": 20, "layers": [{"id": "stones", "kind": "rock", "density": .02}]}}

s = Server("opened", "--toolsets", "all")
script = os.path.join(top, "hands.py")
with open(script, "w") as f:
    f.write(HANDS)
subprocess.run([os.environ["BLENDER_PATH"], "-b", "--factory-startup", "--python-exit-code", "1", "-P", script, "--", s.ws], stdout=subprocess.DEVNULL, check=True)
did, undid, redid = [], [], []


def keep(rows, name):
    s.tool("save_blend", output=f"at/{name}.blend")
    rows.append(os.path.join(s.ws, f"at/{name}.blend"))


def planned(tool, ask):
    plan = s.data(tool + "_plan", **ask)["plan"]
    return s.tool(tool + "_apply", **ask, plan=plan)


s.tool("add_primitive", kind="cube", name="Before")  # saved, so the opened file is not the first thing kept
s.tool("open_blend", path="artist.blend")
for i in (0, 1, 2):
    s.tool("transform", name="Crate", location=[i, 0, 1])
    keep(did, f"moved{i}")
s.tool("save_blend", output="artist.blend")  # the artist asks to save over the file that was opened
planned("look", LOOK)
keep(did, "look")
planned("world", VALE)
keep(did, "world")
said = []
for i in range(4):
    said.append(s.tool("checkpoint", action="undo"))
    keep(undid, f"undo{i}")
for i in range(4):
    s.tool("checkpoint", action="redo")
    keep(redid, f"redo{i}")
rows = digests([*did, *undid, *redid])
a, b, c = rows[:5], rows[5:9], rows[9:]
assert all(differs(x, y) for x, y in zip(a, a[1:]))  # every change shows in what is compared
wrong = [differs(x, y) for x, y in zip([*b, *c], [*a[-2::-1], *a[1:]])]
print("scenes that differ from the one saved at that step:", wrong)
assert not any(wrong), wrong
assert all("object Lamp" in r for r in rows)  # the linked object is there in every one

# The reply names the undo that keeps later work, for the two tools that have one.
print(said[0][:700])
assert "world_apply" in said[0].split("redo")[1] and "look_apply" in said[1].split("redo")[1], said[:2]
assert "_apply" not in said[2], said[2]

# The world's own undo still works after all that, and keeps what came later. The making of it is not its to undo.
refused = s.tool("world_plan", world="Vale", undo=True, ok=False)
assert "checkpoint" in refused, refused
same = s.data("world_plan", world="Vale", change={})
assert not same["create"] and not same["update"] and not same["remove"] and not same["conflicts"], same
MORE = {"world": "Vale", "change": {"layers": [{"id": "bushes", "kind": "bush", "density": .02}]}}
planned("world", MORE)
s.tool("transform", name="Crate", location=[5, 5, 1])
planned("world", {"world": "Vale", "undo": True})
world = {x["id"] for x in s.data("world_state", world="Vale")["parts"]}
at = {o["name"]: o["location"] for o in s.data("list_objects", limit=500)["objects"]}
print("after the world's own undo:", at["Crate"], sorted(world))
assert at["Crate"] == [5, 5, 1] and any("stones" in w for w in world) and not any("bushes" in w for w in world)
s.close()
print("UNDO OPENED OK")
