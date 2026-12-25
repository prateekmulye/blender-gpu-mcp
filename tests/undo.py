"""Undo and redo from the default tools, in real Blender: exact, honest and safe when stopped.

    BLENDER_PATH=... python3 tests/undo.py target/debug/blender-gpu-mcp OUT_DIR [part ...]

Parts: exact (every kind of change taken back and brought again, each scene compared with the one saved
at that step), says (what undo and restore tell, and when they refuse), one (a single object goes back), which (asks
which of two similar things is meant), large (scenes that are not saved
after every call), stopped (everything killed at random moments of an undo). Linux and macOS."""
# proof: {exe} {ws}
import json
import os
import re
import random
import shutil
import subprocess
import sys
import time
from threading import Timer

import faults
from faults import Server, top

DIGEST = r"""
import bpy, sys, json, hashlib
import numpy as np

def value(v):
    if isinstance(v, float): return round(v, 5)
    if isinstance(v, (int, str, bool)) or v is None: return v
    if isinstance(v, bpy.types.ID): return v.name
    if isinstance(v, (set, frozenset)): return sorted(v)
    if hasattr(v, "__len__") and not isinstance(v, bpy.types.bpy_struct):
        try: return [value(x) for x in v][:16]
        except Exception: return None
    return None

def settings(x):
    return {p.identifier: value(getattr(x, p.identifier)) for p in x.bl_rna.properties
            if p.type not in ("COLLECTION", "POINTER") and p.identifier not in ("filepath", "session_uid", "is_updated", "is_updated_data")}

def digest():
    out = {}
    sc = bpy.context.scene
    out["scene"] = [settings(sc), settings(sc.render), settings(sc.view_settings), sc.camera and sc.camera.name]
    for o in bpy.data.objects:
        row = [settings(o), o.data and settings(o.data), [m and m.name for m in getattr(o.data, "materials", [])] if o.data else None,
               [settings(m) for m in o.modifiers]]
        if o.type == "MESH":
            v = np.empty(len(o.data.vertices) * 3, "f"); o.data.vertices.foreach_get("co", v)
            row.append(hashlib.sha256(np.round(v, 5).tobytes()).hexdigest())
        out["object " + o.name] = row
    for a in bpy.data.actions:
        out["action " + a.name] = [[tuple(round(c, 4) for c in k.co) for k in f.keyframe_points]
                                   for l in a.layers for s in l.strips for b in s.channelbags for f in b.fcurves]
    for m in [*bpy.data.materials, *bpy.data.worlds]:
        if not m.users:
            continue  # Blender itself drops what nothing uses when a file is opened again
        out["look " + m.name] = [[n.name, [value(getattr(i, "default_value", None)) for i in n.inputs]] for n in (m.node_tree.nodes if m.node_tree else [])]
    return out

out, *files = sys.argv[sys.argv.index("--") + 1:]
rows = []
for f in files:
    bpy.ops.wm.open_mainfile(filepath=f, load_ui=False)
    rows.append(digest())
json.dump(rows, open(out, "w"), sort_keys=True, default=str)
"""


def digests(files):
    script = os.path.join(top, "digest.py")
    open(script, "w").write(DIGEST)
    out = os.path.join(top, "digests.json")
    subprocess.run([os.environ["BLENDER_PATH"], "-b", "--factory-startup", "--python-exit-code", "1", "-P", script, "--", out, *files],
                   stdout=subprocess.DEVNULL, check=True)
    return json.load(open(out))


def differs(a, b):
    return sorted(k for k in a.keys() | b.keys() if a.get(k) != b.get(k))


CHANGES = [
    ("add_primitive", {"kind": "cube", "name": "Crate", "location": [0, 0, 1]}),
    ("add_primitive", {"kind": "uv_sphere", "name": "Lamp", "location": [3, 0, 1]}),
    ("set_material", {"name": "Crate", "material": "Paint", "base_color": [0.8, 0.1, 0.1, 1]}),
    ("transform", {"name": "Crate", "move_by": [1, 2, 0]}),
    ("keyframe", {"name": "Lamp", "frame": 10, "location": [3, 0, 4]}),
    ("batch", {"steps": [{"tool": "transform", "args": {"name": "Lamp", "scale": [2, 2, 2]}},
                         {"tool": "set_material", "args": {"name": "Lamp", "material": "Glow", "base_color": [1, 1, 0, 1]}},
                         {"tool": "add_primitive", "args": {"kind": "cone", "name": "Roof"}}]}),
    ("set_world", {"color": [0.1, 0.2, 0.4], "strength": 2}),
    ("mesh_edit", {"object": "Crate", "steps": [{"op": "subdivide", "cuts": 2}]}),
    ("set_timeline", {"frame_start": 5, "frame_end": 90}),
    ("delete_object", {"name": "Lamp"}),
    ("set_camera", {"location": [8, -8, 5], "target": [0, 0, 0], "lens_mm": 85}),
]


def exact():
    s = Server("exact", "--toolsets", "all")
    s.tool("reset_scene")
    n = 0

    def keep():
        nonlocal n
        n += 1
        s.tool("save_blend", output=f"at/{n:03d}.blend")
        return os.path.join(s.ws, f"at/{n:03d}.blend")
    did, undid, redid = [keep()], [], []
    for tool, args in CHANGES:
        s.tool(tool, **args)
        did.append(keep())
    for tool, _ in reversed(CHANGES):
        said = s.tool("checkpoint", action="undo")
        assert said.startswith("Took back ") and f" {tool} " in said.split("{")[0] + " " or tool == "batch", (tool, said)
        undid.append(keep())
    for _ in CHANGES:
        assert s.tool("checkpoint", action="redo").startswith("Brought back ")
        redid.append(keep())
    s.close()
    rows = digests([*did, *undid, *redid])
    a, b, c = rows[:len(did)], rows[len(did):len(did) + len(undid)], rows[-len(redid):]
    steps = [len(differs(x, y)) for x, y in zip(a, a[1:])]
    assert all(steps), steps  # every change shows in what is compared
    wrong = [(CHANGES[-1 - i][0], differs(x, y)) for i, (x, y) in enumerate(zip(b, a[-2::-1])) if x != y]
    wrong += [("redo " + CHANGES[i][0], differs(x, y)) for i, (x, y) in enumerate(zip(c, a[1:])) if x != y]
    print(f"exact: {len(CHANGES)} kinds of change taken back and brought again; scenes that differ from the saved one: {wrong}")
    assert wrong == []


def says():
    s = Server("says", "--toolsets", "all")
    assert "nothing to undo" in s.tool("checkpoint", action="undo", ok=False)
    s.tool("add_primitive", kind="cube", name="Crate", location=[0, 0, 0])
    # What a test agent did: restore the automatic save to undo a move that it already holds.
    s.tool("batch", steps=[{"tool": "transform", "args": {"name": "Crate", "move_by": [5, 0, 0]}}])  # a batch is saved at once
    said = s.tool("checkpoint", action="restore", name="autosave")
    assert "NOTHING CHANGED" in said and '"undo"' in said, said
    assert s.data("list_objects", limit=9)["objects"][-1]["location"][0] == 5
    said = s.tool("checkpoint", action="undo")
    assert "restore" in said, said  # the restore was a step of its own
    said = s.tool("checkpoint", action="undo")
    assert "transform Crate" in said and "move_by" in said, said
    assert next(o for o in s.data("list_objects", limit=9)["objects"] if o["name"] == "Crate")["location"][0] == 0
    # A new change ends redo.
    s.tool("transform", name="Crate", move_by=[0, 1, 0])
    assert "nothing to redo" in s.tool("checkpoint", action="redo", ok=False)
    # A picture is not a change; undo takes the move, not the render.
    s.tool("render", output="a.png", width=32, height=32, samples=1)
    said = s.tool("checkpoint", action="undo")
    assert "transform Crate" in said and "a.png" in said and "still on disk" in said, said
    assert os.path.isfile(os.path.join(s.ws, "a.png"))
    # A named point says what going back to it takes away.
    s.tool("checkpoint", action="save", name="before")
    s.tool("add_primitive", kind="cone", name="Roof")
    said = s.tool("checkpoint", action="restore", name="before")
    assert "Taken back" in said and "add_primitive" in said and "Roof" in said, said
    said = s.tool("checkpoint", action="undo")
    assert "Roof" in s.names(), said
    assert "inside a batch" in s.tool("batch", ok=False, steps=[{"tool": "checkpoint", "args": {"action": "undo"}}])
    # As a test agent sent it: other words for tool and args, and a save without a name.
    said = s.tool("batch", atomic=True, steps=[{"type": "checkpoint", "params": {"action": "save", "note": "Before raising"}},
                                               {"type": "transform", "params": {"name": "Crate", "move_by": [0, 0, 1]}}])
    print(f"says: a batch as an agent wrote it: {said}")
    own = re.search(r"saved checkpoint (step-\d+)", said)[1]
    s.tool("checkpoint", action="restore", name=own)
    assert next(o for o in s.data("list_objects", limit=9)["objects"] if o["name"] == "Crate")["location"][2] == 0
    s.tool("checkpoint", action="undo")
    s.tool("checkpoint", action="undo")
    # The next session can still undo what this one did.
    s.tool("transform", name="Crate", scale=[3, 3, 3])
    s.close()
    s = Server("says", "--toolsets", "all")
    assert "transform Crate" in s.tool("checkpoint", action="undo")
    assert next(o for o in s.data("list_objects", limit=9)["objects"] if o["name"] == "Crate")["scale"][0] == 1
    s.close()
    print("says: the reply names what went back, and a restore that changes nothing says so")


def one():
    """One object goes back and the rest stays, also twice in a row, after undo and after a restart."""
    s = Server("one", "--toolsets", "all")
    at = lambda name: next(o for o in s.data("list_objects", limit=9)["objects"] if o["name"] == name)
    s.tool("add_primitive", kind="cube", name="Lamp", location=[0, 0, 1])
    s.tool("add_primitive", kind="cube", name="Cup", location=[3, 0, 1])
    s.tool("transform", name="Lamp", location=[1, 0, 1])
    s.tool("transform", name="Lamp", location=[2, 0, 1])
    s.tool("transform", name="Cup", location=[9, 9, 9])
    s.tool("set_material", name="Lamp", material="Red", base_color=[1, 0, 0, 1])
    before = at("Cup")
    said = s.tool("checkpoint", action="undo", object="Lamp", part="place")
    assert at("Lamp")["location"] == [1, 0, 1] and at("Lamp")["materials"] == ["Red"] and at("Cup") == before, said
    assert "from [2.0,0.0,1.0] to [1.0,0.0,1.0]" in said and "Everything else stays" in said, said
    s.tool("checkpoint", action="undo", object="Lamp", part="place")  # once more goes further back, not forward again
    assert at("Lamp")["location"] == [0, 0, 1] and at("Cup") == before
    assert "of Lamp alone" in s.tool("checkpoint", action="undo")  # and going back can itself be undone
    assert at("Lamp")["location"] == [1, 0, 1] and at("Cup") == before
    s.tool("checkpoint", action="redo")
    assert at("Lamp")["location"] == [0, 0, 1]
    s.tool("transform", name="Lamp", location=[5, 5, 5])
    s.tool("checkpoint", action="undo", object="Lamp", part="place")
    s.kill()
    s = Server("one", "--toolsets", "all")
    assert at("Lamp")["location"] == [0, 0, 1] and at("Lamp")["materials"] == ["Red"] and at("Cup") == before
    # A new thing with the name of an old one has no earlier state.
    s.tool("transform", name="Cup", location=[8, 8, 8])
    s.tool("delete_object", name="Cup")
    s.tool("add_primitive", kind="cube", name="Cup", location=[1, 1, 1])
    s.tool("transform", name="Lamp", location=[0, 0, 2])
    assert "Nothing was changed" in s.tool("checkpoint", ok=False, action="undo", object="Cup")
    assert at("Cup")["location"] == [1, 1, 1]
    was = s.data("list_objects", limit=9)
    for bad in ({"object": "Nobody"}, {"object": "Lamp", "part": "motion"}, {"part": "place"}):
        s.tool("checkpoint", ok=False, action="undo", **bad)
    s.tool("checkpoint", ok=False, action="redo", object="Lamp")
    assert s.data("list_objects", limit=9) == was
    # Made and moved so quickly that there was no save in between.
    s.tool("add_primitive", kind="cube", name="Quick", location=[9, 0, 0])
    s.tool("transform", name="Quick", location=[9, 9, 0])
    s.tool("checkpoint", action="undo", object="Quick")
    assert s.data("list_objects", name="Quick")["objects"][0]["location"] == [9, 0, 0]
    assert "no earlier state" in s.tool("checkpoint", ok=False, action="undo", object="Quick")
    s.close()
    print("one: one object went back twice, the rest stayed, and it held after a kill")


def which():
    """A thing from before this session that the same words could mean another of: asked once, and nothing is changed."""
    s = Server("which", "--toolsets", "all")
    for i, n in enumerate(("Lamp left", "Lamp right", "House roof", "House door", "Old oak", "Young oak", "leg_L", "leg_R")):
        s.tool("add_primitive", kind="cube", name=n, location=[i * 3, 0, 0.5])
    s.tool("set_material", name="Lamp left", material="Paint", base_color=[0.8, 0.02, 0.02, 1])
    s.tool("transform", name="Lamp left", location=[0, 1, 0.5])  # made here, so it is clear
    s.close()
    s = Server("which", "--toolsets", "all")
    was = s.data("list_objects", limit=9)
    s.tool("transform", name="House roof", location=[6, 0, 0.5])  # a roof is no door
    for name, other in (("Young oak", "Old oak"), ("leg_R", "leg_L")):
        assert other in s.tool("delete_object", ok=False, name=name)
    said = s.tool("transform", ok=False, name="Lamp right", location=[3, 1, 0.5])
    assert "Lamp left (red, at 0, 1, 0.5) or Lamp right (at 3, 0, 0.5)" in said and "ask which" in said, said
    assert s.data("list_objects", limit=9) == was
    s.tool("transform", name="Lamp right", location=[3, 1, 0.5])
    s.tool("transform", name="Lamp left", location=[0, 2, 0.5])
    s.close()
    s = Server("which", "--toolsets", "all")
    said = s.tool("batch", ok=False, steps=[{"tool": "set_material", "args": {"name": "Lamp left", "material": "Red"}}])
    assert "Lamp left" in said and "did not finish" not in said, said
    s.close()
    s = Server("which", "--toolsets", "all")  # all of them are meant, so there is nothing to ask
    s.tool("batch", steps=[{"tool": "transform", "args": {"name": n, "move_by": [0, 0, 1]}} for n in ("Lamp left", "Lamp right")])
    s.close()
    # Deleting a whole group is asked about, and the person's own words can settle it.
    s = Server("which", "--toolsets", "all")
    for i, (n, color) in enumerate((("Barrel", "#cc0000"), ("Barrel.001", "#0033aa"), ("Barrel.002", "#0033aa"))):
        s.tool("add_primitive", kind="cube", name=n, location=[i * 3, 9, 0.5])
        s.tool("set_material", name=n, material=f"M{i}", base_color=color)
    s.close()
    barrels = ("Barrel", "Barrel.001", "Barrel.002")

    def take(names, said=None):
        """In a session of its own, because it asks once. What is left of the barrels, and the answer."""
        s = Server("which", "--toolsets", "all")
        steps = [{"tool": "delete_object", "args": {"name": n} | ({"said": said} if said else {})} for n in names]
        good, text = s.try_tool("batch", steps=steps, atomic=True) if len(steps) > 1 else s.try_tool("delete_object", **steps[0]["args"])
        left = [n for n in s.names() if n in barrels]
        if good:
            s.tool("checkpoint", action="undo")
        s.close()
        assert good == (len(left) < 3), (good, left, text)
        return len(left), text

    def twice(steps, asks, tool="batch", again=True, first=None):
        """In a session of its own: whether it asks first, that nothing is changed then, and whether sending it again goes through."""
        s = Server("which", "--toolsets", "all")
        if first:
            s.tool("batch", steps=first)
        was = s.data("list_objects", limit=50)
        args = {"steps": steps, "atomic": True} if tool == "batch" else steps
        good, text = s.try_tool(tool, **args)
        assert good != asks, text
        if asks:
            assert ("nothing was changed" in text or "cannot contain another batch" in text) and s.data("list_objects", limit=50) == was, text
            assert s.try_tool(tool, **args)[0] == again
        assert (s.data("list_objects", limit=50) != was) == (again or not asks)
        if again or not asks:
            s.tool("checkpoint", action="undo")
        s.close()

    gone = lambda n: {"tool": "delete_object", "args": {"name": n}}
    up = lambda n: {"tool": "transform", "args": {"name": n, "move_by": [0, 0, 1]}}
    pots = ("Pot left", "Pot right")
    s = Server("which", "--toolsets", "all")
    for i, n in enumerate((*pots, "Mug", "Mug.001", "Mug.002", "Mug.003", *(f"Crate.{n:03}" for n in range(6)))):
        s.tool("add_primitive", kind="cube", name=n, location=[i * 3, 20, 0.5])
    for i in range(2):
        s.tool("add_light", name=f"Bulb {i + 1}", kind="point", location=[i, 0, 5], energy=100)
    s.close()
    mugs = ("Mug", "Mug.001", "Mug.002", "Mug.003")
    for group in (pots, barrels, mugs):  # two, three and four of them
        twice([gone(n) for n in group], asks=True, again=False)
        twice([up(n) for n in group], asks=False)
        twice([up(n) for n in group] + [gone(n) for n in group], asks=True, again=False)
        for later in (group[:1], group):  # moving all of them said nothing about which one may go
            twice([gone(n) for n in later], asks=True, again=False, first=[up(n) for n in group])
    twice([gone(f"Crate.{n:03}") for n in range(6)], asks=True, again=False)  # a longer row too
    twice([gone("Crate.003")], asks=True, again=False)
    # However the step is spelled: its slips are mended and run_tool is opened before the question is weighed, not after.
    one, inside = "Crate.003", lambda tool, args: {"tool": "run_tool", "args": {"tool": tool, "args": args}}
    for step in ({"tool": "delete_object", "args": {"object": one}}, {"delete_object": {"object_name": one}}, {"action": "delete_object", "object": one},
                 inside("delete_object", {"object": one}), inside("run_op", {"op": "object.delete", "objects": [one]})):
        twice([step], asks=True, again=False)
        twice({"tool": "batch", "args": {"steps": [step]}}, asks=True, again=False, tool="run_tool")
    twice([inside("join_objects", {"names": list(barrels[:2]), "into": "Barrel"})], asks=True)
    twice([{"tool": "transform", "args": {"object": "Barrel", "move_by": [0, 0, 1]}}], asks=True)
    twice([{"tool": "run_tool", "args": {"tool_name": "batch", "args": {"steps": [gone(one)]}}}], asks=True, again=False)
    twice([{"tool": "delete_object", "args": {"object": one, "said": "crate 3"}}], asks=False)
    twice([gone("Crate.003") | {"args": {"name": "Crate.003", "said": "crate 3"}}], asks=False)
    twice([{"tool": "add_light", "args": {"name": f"Bulb {i}", "energy": 50}} for i in (1, 2)], asks=False)
    twice([up("Barrel"), up("Barrel.001"), gone("Barrel.002")], asks=True, again=False)  # moves beside a delete excuse nothing
    twice({"names": list(barrels[:2]), "into": "Barrel"}, asks=True, tool="join_objects")
    twice({"names": list(barrels), "into": "Barrel"}, asks=False, tool="join_objects")  # all of them: nothing is lost to a mix-up
    twice({"op": "object.delete", "objects": list(barrels)}, asks=True, again=False, tool="run_op")
    assert take(barrels)[0] == 3  # a batch over the whole group is no answer to "take the barrel away"
    left, said = take(barrels, "the barrel")
    assert left == 3 and "sounds like one thing" in said and "Ask them, and do not choose" in said, said
    left, said = take(["Barrel"], "the barrel")
    assert left == 3 and "fits Barrel and Barrel.001 and Barrel.002" in said, said
    assert take(["Barrel"], "that red barrel")[0] == 2
    left, said = take(["Barrel"], "the blue barrel")
    assert left == 3 and "fits Barrel.001 and Barrel.002" in said, said
    assert take(["Barrel.001", "Barrel.002"], "both blue barrels")[0] == 1
    assert take(["Barrel.002"], "barrel 2")[0] == 2
    # Words that name it without meaning it are never read as a yes.
    for said in ("Delete one, not the red one.", "Remove one other than the red one.", "Don't delete the red one, delete another.", "Never touch the red one.",
                 "Leave the red one, remove the one next to it.", "Move the red one left and delete the one behind it.", "Paint the red one blue",
                 "the barrel standing by the red one", "the green barrel", "I don't want the red barrel to go"):
        assert take(["Barrel"], said)[0] == 3, said
    for said in ("I don't want the red barrel anymore", "Hey, can you get rid of that ugly red barrel? Thanks!"):  # clear, so no question
        assert take(["Barrel"], said)[0] == 2, said
    assert take(["Barrel.001"], "either of the blue barrels")[0] == 2

    def talk(*tries):
        """In one session: what each of these words gets for the first barrel, until it goes."""
        s = Server("which", "--toolsets", "all")
        got = [s.try_tool("delete_object", name="Barrel", **({"said": said} if said else {}))[0] for said in tries]
        if got[-1]:
            s.tool("checkpoint", action="undo")
        s.close()
        return got

    # The same words again, or the same in other plain words, are no answer. A place, a name or a yes is.
    assert talk("the barrel", "the barrel", "please remove the barrel", "the green barrel", "all of them", "the left one") == [False] * 5 + [True]
    assert talk("take the rusty red barrel out", "take the rusty red barrel out", "yes") == [False, False, True]
    assert talk("the barrel", "the red one") == [False, True]
    # Another unknown word is no answer either, whatever came before.
    assert talk("the barrel", "take the old barrel away", "get rid of the wooden barrel", "take the barrel away first", "yes, the old one") == [False] * 4 + [True]
    assert talk("take the rusty red barrel out", "take the shiny red barrel out", "yes") == [False, False, True]
    assert talk(None, "take the old barrel away", "yes") == [False, False, True]  # a call without words was no question to the person
    assert take(["Barrel"], "the barrel with the red lid")[0] == 2
    # Words for all of them and a call for one: the answer says how to send it, and that goes through.
    s = Server("which", "--toolsets", "all")
    said = s.tool("delete_object", ok=False, name="Barrel", said="all the barrels")
    assert "means all 3 of them" in said and "in one batch, all with this said: Barrel, Barrel.001, Barrel.002" in said, said
    s.tool("batch", steps=[{"tool": "delete_object", "args": {"name": n, "said": "all the barrels"}} for n in barrels], atomic=True)
    s.tool("checkpoint", action="undo")
    s.close()
    assert "copy their whole sentence" in take(barrels, "barrel")[1]
    said = take(["Barrel"], "the rusty red barrel")[1]
    assert "fits only Barrel, but the server can't read: rusty" in said and "yes or no" in said, said
    s = Server("which", "--toolsets", "all")  # two wear red somewhere, so "with a red lid" could be either
    s.tool("add_primitive", kind="cube", name="Barrel.002 trim", location=[6, 9, 2])
    s.tool("set_material", name="Barrel.002 trim", material="M0")
    s.tool("join_objects", ok=False, names=["Barrel.002", "Barrel.002 trim"], into="Barrel.002")
    s.tool("join_objects", names=["Barrel.002", "Barrel.002 trim"], into="Barrel.002")
    s.close()
    left, said = take(["Barrel"], "the barrel with the red lid")
    assert left == 3 and "can't read: lid" in said, said
    assert take(barrels, "all the barrels")[0] == 0 and take(barrels, "the barrels")[0] == 0
    print("which: asked once about two lamps, two oaks and two legs, never about a roof and a door, and nothing was changed before the answer")


def reopened():
    """The artist worked on the same object in a saved copy: the assistant's change goes back, theirs stays."""
    s = Server("reopened", "--toolsets", "all")
    for i, n in enumerate(("Bell", "Cup", "Post")):
        s.tool("add_primitive", kind="cube", name=n, location=[i * 3, 0, 0.5])
    s.tool("transform", name="Post", location=[6, 4, 0.5])
    s.tool("save_blend", output="mine.blend")
    file = s.ws / "mine.blend" if hasattr(s.ws, "joinpath") else os.path.join(s.ws, "mine.blend")
    by_hand = f"""import bpy
o = bpy.data.objects["Post"]
o.scale = (2, 2, 2)
o.data.vertices[0].co.x -= 0.5
bpy.ops.wm.save_as_mainfile(filepath={str(file)!r})"""
    subprocess.run([os.environ.get("BLENDER_PATH", "blender"), "-b", "--factory-startup", str(file), "--python-exit-code", "1", "--python-expr", by_hand], check=True, capture_output=True)
    s.tool("open_blend", path="mine.blend")
    said = s.tool("checkpoint", action="undo", object="Post")
    post = next(o for o in s.data("list_objects", name="Post")["objects"])
    assert [round(v, 3) for v in post["location"]] == [6, 0, 0.5] and post["scale"] == [2, 2, 2], (said, post)
    s.close()
    print("reopened: the place went back, and the size and shape the artist gave it in their own file stayed")


def large():
    """A save that takes long is not made after every call: undo repeats the steps since the last one."""
    s = Server("large", "--toolsets", "all")
    s.tool("add_primitive", kind="uv_sphere", name="Rock")
    s.tool("mesh_edit", object="Rock", steps=[{"op": "subdivide", "cuts": 9}])
    s.tool("add_primitive", kind="cube", name="Crate")
    for i in range(12):
        s.tool("transform", name="Crate", location=[i, 0, 0])
    kept = [int(f.split(".")[0]) for f in os.listdir(os.path.join(s.ws, ".bgmcp/history"))]
    for i in range(10, 4, -1):
        t = time.time()
        s.tool("checkpoint", action="undo")
        took = time.time() - t
        at = next(o for o in s.data("list_objects", limit=9)["objects"] if o["name"] == "Crate")["location"][0]
        assert at == i, (at, i)
    s.close()
    print(f"large: 6 of 12 moves taken back from {len(kept)} saves; the last undo took {took:.2f} s")


def stopped():
    outcomes = {"before": 0, "after": 0}
    rnd = random.Random(7)
    for run in range(12):
        s = Server("stopped", "--toolsets", "all")
        if run == 0:
            s.tool("reset_scene")
            s.tool("add_primitive", kind="cube", name="Crate", location=[0, 0, 0])
        s.tool("transform", name="Crate", location=[run + 1, 0, 0])
        s.tool("transform", name="Crate", location=[run + 1, 9, 0])
        timer = Timer(rnd.uniform(0.0, 0.12), s.kill)
        timer.start()
        s.try_tool("checkpoint", action="undo")
        timer.join()
        s = Server("stopped", "--toolsets", "all")
        at = next(o for o in s.data("list_objects", limit=9)["objects"] if o["name"] == "Crate")["location"]
        assert at in ([run + 1, 9, 0], [run + 1, 0, 0]), (run, at)
        outcomes["before" if at[1] else "after"] += 1
        # And the way on is clear: whatever it was, the change can be undone from here.
        if at[1]:
            s.tool("checkpoint", action="undo")
            assert next(o for o in s.data("list_objects", limit=9)["objects"] if o["name"] == "Crate")["location"] == [run + 1, 0, 0]
        s.close()
    print(f"stopped: 12 undos killed; the scene was whole each time: {outcomes}")


ALL = {"exact": exact, "says": says, "one": one, "which": which, "reopened": reopened, "large": large, "stopped": stopped}
if __name__ == "__main__":
    for name in faults.parts or ALL:
        ALL[name]()
        shutil.rmtree(os.path.join(top, name), ignore_errors=True)
    print("UNDO OK")
