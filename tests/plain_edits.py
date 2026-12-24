"""Small edits an artist asks for in plain words, done to the thing that is there and to nothing else.

    BLENDER_PATH=... python3 tests/plain_edits.py target/debug/blender-gpu-mcp OUT_DIR

Changing a lamp keeps everything about it that was not mentioned; a move can be given as
the camera sees it; many copies come from one call. What the replies say is compared with
what Blender reports afterwards, or with where things land in the picture. Standard library only."""
# proof: {exe} {ws}
import math
import os
import struct
import time

from faults import Server


def near(a, b, by=1e-4):
    return len(a) == len(b) and all(abs(x - y) <= by for x, y in zip(a, b))


def picture(s, file):
    """Width, height and kind of a PNG, read from its own header."""
    with open(os.path.join(s.ws, file), "rb") as f:
        head = f.read(26)
    return (*struct.unpack(">II", head[16:24]), {2: "RGB", 6: "RGBA"}[head[25]])


def main():
    s = Server("plain", "--toolsets", "all")
    call, refused = s.data, (lambda tool, **args: s.tool(tool, ok=False, **args))

    def row(name):
        return next(o for o in call("list_objects", name=name)["objects"] if o["name"] == name)

    # A search that finds nothing says so, because an agent read an empty list as an empty scene.
    call("reset_scene")
    assert call("list_objects")["nothing_note"] == "the scene has no objects"
    for name in ("Red stool", "Stool.001", "Table [old]"):
        call("add_primitive", kind="cube", name=name)
    listed = lambda name: [o["name"] for o in call("list_objects", name=name)["objects"]]
    assert len(listed("*")) == 3 and listed("stool*") == ["Stool.001"] and len(listed("*stool*")) == 2 and listed("table ?old?") == ["Table [old]"]
    assert listed("*ab?e*") == listed("t**]") == ["Table [old]"] and not listed("table ?old") and not listed("?") and not listed("*stool?")
    call("add_primitive", kind="cube", name="a" * 60)  # many stars once kept the search busy for minutes
    began = time.time()
    assert listed("*a" * 20 + "*b") == [] and time.time() - began < 5, time.time() - began
    call("delete_object", name="a" * 60)
    said = call("list_objects", name="chair")["nothing_note"]
    assert 'no name fits "chair", but the scene has 3 objects, such as Red stool' in said, said
    assert "past the end: there are 3" in call("list_objects", offset=9)["nothing_note"]

    # A lamp that is there is changed, not reset and not doubled.
    call("reset_scene")
    call("add_light", kind="area", name="Lamp", energy=30, color=[1, 0.6, 0.3], location=[1, 2, 3], rotation_deg=[10, 20, 30])
    call("set_props", target="objects/Lamp", props={"scale": [2, 2, 2]})
    call("set_props", target="lights/Lamp", props={"size": 1.5})
    before = row("Lamp")
    assert before["light"]["energy"] == 30 and before["light"]["kind"] == "area", before
    got = call("add_light", name="Lamp", energy=15)
    assert got["changed"] == {"energy": [30.0, 15.0]}, got
    after = row("Lamp")
    assert after["light"].pop("energy") == 15 and before["light"].pop("energy") == 30 and after == before, (before, after)
    size = call("describe", target="lights/Lamp", props=["size"])
    assert "1.5" in str(size), size
    got = call("add_light", kind="area", name="Lamp", location=[1, 2, 5])  # its own kind may be said too
    assert set(got["changed"]) == {"location"} and row("Lamp")["light"]["energy"] == 15, got
    assert len(call("list_objects")["objects"]) == 1
    assert "keyed" not in got
    assert "Give what to change" in refused("add_light", name="Lamp")
    assert "Lights here: Lamp" in refused("add_light", name="Lmap", energy=5)

    # Another kind under the same name is another light, and the first one stays.
    got = call("add_light", kind="sun", name="Lamp")
    assert got["name"] == "Lamp.001" and "stays as it was" in got["note"] and row("Lamp")["light"]["energy"] == 15, got

    # A locked lamp keeps its place, and then nothing at all changes.
    call("set_props", target="objects/Lamp", props={"lock_location": [True, True, True]})
    assert "locked" in refused("add_light", name="Lamp", energy=99, location=[9, 9, 9])
    assert row("Lamp")["light"]["energy"] == 15 and near(row("Lamp")["location"], [1, 2, 5])

    # Hidden only in the render: the list says so.
    call("add_primitive", kind="cube", name="Guide", size=1)
    assert "hidden_in" not in row("Guide")
    call("set_props", target="objects/Guide", props={"hide_render": True})
    assert row("Guide")["hidden_in"] == ["render"]

    # Left, away and up as the camera sees it, from every side.
    call("reset_scene")
    call("add_primitive", kind="cube", name="Cup", size=0.5)
    assert "needs a camera" in refused("transform", name="Cup", move_by=[-1, 0, 0], in_view=True)

    def seen():
        return next(x for x in call("scene_check", picture=False)["objects"] if x["name"] == "Cup")

    for at in ([0, -9, 4], [0, 9, 4], [9, 1, 3], [-7, 6, 5], [0.0, 0.0, 12.0]):
        call("transform", name="Cup", location=[0, 0, 0])
        call("set_camera", location=at, target=[0, 0, 0])
        got = call("transform", name="Cup", move_by=[-1, 0, 0], in_view=True)
        x, y, z = got["moved_in_world"]
        assert z == 0 and math.isclose(math.hypot(x, y), 1, abs_tol=1e-3) and near(got["location"], [x, y, z], 1e-3), got
        left = seen()
        call("transform", name="Cup", location=[0, 0, 0])
        mid = seen()
        assert left["box_percent"][0] < mid["box_percent"][0] - 3, (at, left, mid)
        got = call("transform", name="Cup", move_by=[0, -2, 0], in_view=True)
        if at[2] != 12.0:
            assert math.dist(got["location"], at) < math.dist([0, 0, 0], at) - 1.5, (at, got)  # nearer
        call("transform", name="Cup", location=[0, 0, 0])
        assert near(call("transform", name="Cup", move_by=[0, 0, 1], in_view=True)["location"], [0, 0, 1])
    assert "goes with move_by" in refused("transform", name="Cup", in_view=True)

    # Two things that fit the same words: the reply names the other one.
    call("add_primitive", kind="cube", name="Crate left", size=1)
    call("add_primitive", kind="cube", name="Crate right", size=1)
    assert call("transform", name="Crate left", move_by=[0, 0, 1])["similar_names"] == ["Crate right"]
    assert "similar_names" not in call("transform", name="Cup", move_by=[0, 0, 1])

    # Forty houses in two rows, each a little different, from one call.
    call("reset_scene")
    call("add_primitive", kind="plane", name="Ground", size=400)
    call("add_primitive", kind="cube", name="House", size=6, location=[50, 50, 3])
    call("add_primitive", kind="cone", name="Roof", size=6, location=[50, 50, 9])
    call("add_primitive", kind="cylinder", name="Shed", size=3, location=[70, 50, 1.5])
    call("set_props", target="objects/Roof", props={"parent": {"ref": "objects/House"}, "location": [0, 0, 6]})
    asked = {"objects": ["House", "Shed"], "count": 40, "rows": 2, "spacing": [9, 14], "facing": "inward",
             "vary": {"move": 0.5, "turn_deg": 4, "size": 0.1}, "on": "Ground", "name": "Home", "hide_originals": True}
    got = call("place_many", **asked)
    assert got["copies"] == 40 and got["objects"] == 60 and "may_touch" not in got, got
    homes = [o for o in call("list_objects", name="Home", limit=500)["objects"] if not o.get("parent")]
    assert len(homes) == 40, len(homes)
    rows = [[o for o in homes if (o["location"][1] < 0) == low] for low in (True, False)]
    assert [len(r) for r in rows] == [20, 20]
    for r in rows:
        xs = sorted(o["location"][0] for o in r)
        assert all(7.9 < b - a < 10.1 for a, b in zip(xs, xs[1:])), xs
    assert len({round(o["scale"][0], 4) for o in homes}) == 40 and all(0.9 <= o["scale"][0] <= 1.1 for o in homes)
    for o in homes[:4]:
        now = call("transform", name=o["name"], move_by=[0, 0, 0])
        assert abs(now["bottom"]) < 1e-3, now
    assert row("House")["hidden_in"], row("House")
    # Asked again with the same seed it is the same street; each copy is an object of its own.
    call("transform", name=homes[0]["name"], move_by=[0, 0, 5])
    assert abs(row(homes[1]["name"])["location"][2] - homes[1]["location"][2]) < 1e-6
    again = call("place_many", **(asked | {"name": "Twin"}))
    twins = {o["name"][5:]: o for o in call("list_objects", name="Twin", limit=500)["objects"] if not o.get("parent")}
    assert not any("hidden_in" in o for o in twins.values())  # the originals are hidden by now, their copies are not
    assert again["copies"] == 40 and all(near(twins[o["name"][5:]]["location"], o["location"]) for o in homes[1:])
    # A ring looks at its middle, and what cannot be done changes nothing.
    call("add_primitive", kind="cube", name="Chair", size=0.5)
    call("place_many", objects=["Chair"], count=8, radius=2, facing="inward", name="Seat")
    for o in call("list_objects", name="Seat")["objects"]:
        x, y, _ = o["location"]
        turn = math.radians(o["rotation_deg"][2])
        assert abs(math.hypot(x, y) - 2) < 1e-3 and near([math.sin(turn), -math.cos(turn)], [-x / 2, -y / 2], 1e-3), o
    n = len(call("list_objects", limit=500)["objects"])
    assert "not above Ground" in refused("place_many", objects=["Chair"], count=9, spacing=[300, 1], on="Ground")
    assert "cannot fill" in refused("place_many", objects=["Chair"], count=2, rows=3)
    assert "leave out rows" in refused("place_many", objects=["Chair"], count=4, rows=2, radius=3)
    assert len(call("list_objects", limit=500)["objects"]) == n
    assert "may_touch" in call("place_many", objects=["Chair"], count=4, spacing=[0.4, 0.4], name="Tight")

    # The first time a bone is turned, the reply says where its tip goes; Blender's own tip agrees.
    call("reset_scene")
    call("biped_new", name="Mia")
    ways = {"up": (2, 1), "down": (2, -1), "+X": (0, 1), "-X": (0, -1), "+Y": (1, 1), "-Y": (1, -1)}
    bones, seen_ways = ["upper_leg.L", "lower_leg.R", "upper_arm.L", "lower_arm.R", "head", "spine"], 0
    said = {b: text for text, names in call("pose_keys", armature="Mia", keys=[{"frame": 1, "bones": {b: {"rotation_deg": [0, 0, 0]} for b in bones}}])["positive_turns"].items() for b in names}
    assert sorted(said) == sorted(bones), said

    def tip(bone):
        return call("describe", target=f"objects/Mia/pose/bones/{bone}", props=["tail"])["props"]["tail"]["value"]

    for b in bones:
        call("set_timeline", frame=1)
        rest = tip(b)
        for axis, part in ((0, said[b].split(", ")[0]), (2, said[b].split(", ")[1])):
            turn = [0, 0, 0]
            turn[axis] = 20
            got = call("pose_keys", armature="Mia", keys=[{"frame": 10, "bones": {b: {"rotation_deg": turn}}}])
            assert "positive_turns" not in got, got  # said once, not at every key
            call("set_timeline", frame=10)
            went = [y - x for x, y in zip(rest, tip(b))]
            call("set_timeline", frame=1)
            for word in part.split(" to ")[-1].split(" and "):
                i, sign = ways[word]
                assert went[i] * sign > 0.2 * math.hypot(*went), (b, part, went)
                seen_ways += 1
    assert seen_ways >= 12
    wrong = refused("pose_keys", armature="Mia", keys=[{"frame": 1, "bones": {"head": {"rotation": [0, 0, 0]}}}])
    assert "It takes location, rotation_deg, scale" in wrong, wrong
    assert "Mia has hips, spine" in refused("pose_keys", armature="Mia", keys=[{"frame": 1, "bones": {"Spine1": {"rotation_deg": [0, 0, 0]}}}])

    # What was there before is in the reply, and undo hands over the old values of earlier changes.
    call("reset_scene")
    call("add_primitive", kind="cube", name="Crate", size=0.9, location=[0, 0, 0.45])
    call("add_primitive", kind="cube", name="Vase", size=0.2, location=[3, 0, 0.1])
    listed = row("Crate")
    assert near([listed["bottom"], listed["top"]], [0, 0.9]), listed
    call("transform", name="Vase", rotation_deg=[30, 0, 0])
    assert "bottom" not in row("Vase")  # its box can't tell, so nothing is said
    call("transform", name="Vase", rotation_deg=[0, 0, 0])
    got = call("transform", name="Crate", location=[1, 0, 0.45])
    assert got["changed"] == {"location": [[0.0, 0.0, 0.45], [1.0, 0.0, 0.45]]} and "warning" not in got, got
    call("transform", name="Vase", location=[3, 1, 0.1])
    text = s.tool("checkpoint", action="undo")
    assert "Took back" in text and "from and to" in text and "[0,0,0.45]" in text.split("Earlier changes")[1], text
    assert near(row("Vase")["location"], [3, 0, 0.1]) and near(row("Crate")["location"], [1, 0, 0.45])

    # Something that stood somewhere and no longer does is named, with the way back.
    got = call("transform", name="Crate", scale=[2, 1, 1], bottom=0.45)
    assert "it stood on the ground" in got["warning"] and "0.45 m above" in got["warning"] and "bottom 0 " in got["warning"], got
    got = call("transform", name="Crate", bottom=0)
    assert "warning" not in got and got["bottom"] == 0, got
    call("transform", name="Vase", location=[1, 0, 0], on="Crate")
    got = call("transform", name="Vase", scale=[1, 1, 2])
    assert "it stood on Crate" in got["warning"] and "below" in got["warning"], got
    call("transform", name="Vase", on="Crate")

    # A plain move off what carried it is named too, but not one onto something else.
    top = row("Crate")["top"]
    got = call("transform", name="Vase", location=[8, 0, top + 0.3])
    assert "it stood on Crate" in got["warning"], got
    call("add_primitive", kind="cube", name="Shelf", size=1, location=[8, 0, 2.5])
    call("transform", name="Vase", on="Shelf")
    got = call("transform", name="Vase", location=[1, 0, top + (row("Vase")["top"] - row("Vase")["bottom"]) / 2])
    assert "warning" not in got, got

    # What lies inside a thing without being attached stays behind when it is moved, and the reply says so.
    call("add_primitive", kind="cylinder", name="Lantern", size=1, location=[-5, 0, 0.5])
    call("add_light", kind="point", name="Glow", energy=5, location=[-5, 0, 0.5])
    got = call("transform", name="Lantern", move_by=[1, 0, 0])
    assert "Glow was inside Lantern" in got["left_behind"] and "did not move" in got["left_behind"], got
    got = call("transform", name="Glow", move_by=[1, 0, 0])
    assert "left_behind" not in got, got
    got = call("transform", name="Crate", move_by=[0, 0.1, 0])
    assert "left_behind" not in got, got

    # Refused as a whole: scale and place stay as they were when apply cannot be done.
    call("place_many", objects=["Lantern"], count=2, name="Row")
    twin = next(o["name"] for o in call("list_objects")["objects"] if o["name"].startswith("Row"))
    was = row(twin)
    assert "shares its mesh" in refused("transform", name=twin, scale=[3, 3, 3], location=[0, 0, 9], apply=True)
    assert row(twin) == was

    # A key over motion that exists says what the motion had there.
    call("keyframe", name="Vase", frame=1, location=[0, 0, 5])
    call("keyframe", name="Vase", frame=11, location=[10, 0, 5])
    got = call("keyframe", name="Vase", frame=6, location=[2, 0, 5])
    assert got["changed"] == {"location": [[5.0, 0.0, 5.0], [2.0, 0.0, 5.0]]}, got

    # Paint that changes nothing says so.
    call("set_material", name="Crate", material="Red", base_color=[1, 0, 0, 1])
    assert "nothing was changed" in call("set_material", name="Crate", material="Red")["warning"]
    assert "warning" not in call("set_material", name="Vase", material="Red")

    # A render that is not told uses what the artist set, and says what it used.
    scene = "scenes/Scene"
    call("set_props", target=scene + "/render", props={"resolution_x": 192, "resolution_y": 108, "resolution_percentage": 50, "film_transparent": True})
    call("set_props", target=scene + "/cycles", props={"samples": 7})
    call("set_camera", location=[8, -8, 6], target=[0, 0, 0])
    asked = {"samples": 7, "size": [96, 54]}
    for tool, args, file in (("render", {"output": "own.png"}, "own.png"), ("render_animation", {"frames": "own/f_", "start": 1, "end": 1}, "own/f_0001.png")):
        got = call(tool, device="cpu", **args)
        assert {k: got[k] for k in asked} == asked and "scene_changed" not in got, got
        assert picture(s, file) == (96, 54, "RGBA"), file
    got = call("render", device="cpu", output="wide.png", width=48, samples=2, engine="cycles")
    assert got["size"] == [48, 27] and "scene_changed" not in got, got  # one side alone keeps the shape
    got = call("render", device="cpu", output="own.png")
    assert got["size"] == [96, 54], got  # and a small test picture left no trace
    assert got["samples"] == 7, got
    call("set_props", target=scene + "/cycles", props={"samples": 4096})  # Blender's number for a scene nobody has set
    got = call("render", device="cpu", output="own.png")
    assert got["samples"] == 64, got
    assert call("describe", target=scene + "/cycles")["values"]["samples"] == 4096

    # The color of a thing is said in a word, so "the red one" can be found.
    call("reset_scene")
    words = {"red": [0.8, 0.02, 0.02], "dark green": [0.01, 0.08, 0.02], "blue": [0.02, 0.05, 0.8], "yellow": [0.9, 0.7, 0.02],
             "brown": [0.2, 0.08, 0.03], "white": [0.9, 0.9, 0.9], "black": [0.005, 0.005, 0.005], "grey": [0.2, 0.2, 0.2], "orange": [0.9, 0.2, 0.01]}
    for i, (word, rgb) in enumerate(words.items()):
        call("add_primitive", kind="cube", name=word, location=[3 * i, 0, 0])
        call("set_material", name=word, material=word + " paint", base_color=rgb + [1])
    call("add_primitive", kind="cube", name="bare", location=[0, 9, 0])
    for o in call("list_objects")["objects"]:
        assert o.get("color") == (None if o["name"] == "bare" else o["name"]), o

    # What was moved long ago can be put back, and the list says so.
    assert "changed_earlier" not in call("list_objects")
    call("transform", name="blue", location=[6, 5, 0])
    call("transform", name="red", location=[0, 5, 0])
    page = call("list_objects")
    assert page["changed_earlier"] == ['red: transform {"location":[[0,0,0],[0,5,0]]}', 'blue: transform {"location":[[6,0,0],[6,5,0]]}'], page
    assert "undo and object" in page["changed_earlier_note"]
    s.tool("checkpoint", action="undo", object="blue")
    assert near(row("blue")["location"], [6, 0, 0]) and near(row("red")["location"], [0, 5, 0])
    assert [c.split(":")[0] for c in call("list_objects")["changed_earlier"]] == ["red"]
    call("delete_object", name="red")
    call("add_primitive", kind="cube", name="red")
    assert "changed_earlier" not in call("list_objects")

    # One picked color is a color too, and what glows is called by its light.
    call("node_graph", tree="materials/blue paint", nodes=[{"name": "Pick", "type": "ShaderNodeRGB"}], links=[{"from": ["Pick", 0], "to": ["Principled BSDF", "Base Color"]}])
    call("set_material", name="black", material="black paint", emission_color=[0, 1, 0, 1], emission_strength=5)
    assert row("blue")["color"] == "light grey" and row("black")["color"] == "glowing green", (row("blue"), row("black"))

    # Taller is a wish about its size now, whatever scale it has.
    call("reset_scene")
    call("add_primitive", kind="cube", name="Tower", size=1, scale=[7, 7, 7], location=[0, 0, 3.5])
    got = call("transform", name="Tower", resize_by=[1, 1, 1.2])
    assert near(got["size"], [7, 7, 8.4]) and abs(got["bottom"]) < 1e-3 and "size_change" not in got, got
    got = call("transform", name="Tower", scale=[1, 1, 1.2])
    assert "z 0.143" in got["size_change"] and "use resize_by" in got["size_change"], got
    was = call("transform", name="Tower", rotation_deg=[90, 0, 0], scale=[2, 3, 4])["size"]
    got = call("transform", name="Tower", resize_by=[1, 1, 2])  # lying down, up is another of its own sides
    assert near(got["size"], [was[0], was[1], was[2] * 2]), (was, got)
    call("transform", name="Tower", rotation_deg=[0, 0, 30])
    assert "is turned" in refused("transform", name="Tower", resize_by=[2, 1, 1])
    call("transform", name="Tower", resize_by=[2, 2, 1])
    assert "not both" in refused("transform", name="Tower", scale=[1, 1, 1], resize_by=[1, 1, 1])

    # One thing points at another, whatever holds it.
    call("reset_scene")
    call("add_primitive", kind="cone", name="Cannon", size=1, location=[1, 2, 0.5])
    call("add_primitive", kind="cube", name="Gate", size=1, location=[-4, 7, 3])

    def off(name, side, at):
        x, y, z = (math.radians(a) for a in row(name)["rotation_deg"])
        v = side
        v = [v[0], v[1] * math.cos(x) - v[2] * math.sin(x), v[1] * math.sin(x) + v[2] * math.cos(x)]
        v = [v[0] * math.cos(y) + v[2] * math.sin(y), v[1], -v[0] * math.sin(y) + v[2] * math.cos(y)]
        v = [v[0] * math.cos(z) - v[1] * math.sin(z), v[0] * math.sin(z) + v[1] * math.cos(z), v[2]]
        want = [b - a for a, b in zip(row(name)["location"], at)]
        return math.degrees(math.acos(min(1, sum(a * b for a, b in zip(v, want)) / math.dist([0, 0, 0], want))))

    call("transform", name="Cannon", rotation_deg=[10, 0, 25])
    got = call("transform", name="Cannon", point_at="Gate")  # level, as a car turns: it keeps the lean it had
    assert "turned level" in got["faces"] and near(row("Cannon")["rotation_deg"][:2], [10, 0], 1e-3), got
    x, y = row("Cannon")["rotation_deg"][2], math.degrees(math.atan2(5, -5)) + 90
    assert abs((x - y + 180) % 360 - 180) < 0.1, (x, y)
    call("add_primitive", kind="cube", name="Star", size=1, location=[1, 2, 9])
    assert "straight above" in refused("transform", name="Cannon", point_at="Star")
    got = call("transform", name="Cannon", point_at="Gate", tilt=True)
    assert "its -y side faces the middle of Gate" in got["faces"] and "degrees up" in got["faces"], got
    assert off("Cannon", [0, -1, 0], [-4, 7, 3]) < 0.1, row("Cannon")
    call("transform", name="Cannon", point_at="Gate", front="z")
    assert off("Cannon", [0, 0, 1], [-4, 7, 3]) < 0.1, row("Cannon")
    call("set_props", target="objects/Cannon", props={"rotation_mode": "QUATERNION"})  # as imported models have it
    call("transform", name="Cannon", rotation_deg=[0, 0, 90])
    assert near(row("Cannon")["rotation_deg"], [0, 0, 90]), row("Cannon")
    call("set_props", target="objects/Cannon", props={"rotation_mode": "XYZ"})  # Blender converts what really turned it
    assert near(row("Cannon")["rotation_deg"], [0, 0, 90]), ("really turned", row("Cannon"))
    call("transform", name="Cannon", rotation_deg=[0, 0, 0])
    for mode in ("QUATERNION", "AXIS_ANGLE"):
        call("set_props", target="objects/Gate", props={"rotation_mode": mode})
        call("transform", name="Gate", point_at="Cannon", front="x", tilt=True)
        assert off("Gate", [1, 0, 0], [1, 2, 0.5]) < 0.1, (mode, row("Gate"))
    # With no front given the reply says which side it took, and what sits on each end, so a wrong guess shows.
    call("add_primitive", kind="cube", name="Cart", size=1, location=[0, -8, 0], scale=[3, 1, 1], rotation_deg=[0, 0, 40])
    said = call("transform", name="Cart", point_at="Gate")["faces"]
    assert "front was not given, so this took -y" in said and "longest along x" in said, said
    turn = math.radians(row("Cart")["rotation_deg"][2])
    for part, way in (("Lantern", 1.5), ("Hitch", -1.5)):
        call("add_primitive", kind="cube", name=part, size=0.2, location=[way * math.cos(turn), way * math.sin(turn) - 8, 0])
    call("run_op", op="object.parent_set", objects=["Cart", "Lantern", "Hitch"], props={"type": "OBJECT", "keep_transform": True})
    turned = row("Cart")["rotation_deg"]
    said = refused("transform", name="Cart", point_at="Gate")  # a guess would look done
    assert "Its parts: Hitch on its -x side; Lantern on its x side" in said and '"point_at": "Gate", "front": "Hitch"' in said, said
    assert row("Cart")["rotation_deg"] == turned
    assert "front was not given" not in call("transform", name="Cart", point_at="Gate", front="x")["faces"]
    assert "its -x side faces" in call("transform", name="Cart", point_at="Gate", front="Hitch")["faces"]
    lantern, hitch, gate = (row(n).get("world_location", row(n)["location"]) for n in ("Lantern", "Hitch", "Gate"))
    assert math.dist(hitch, gate) < math.dist(lantern, gate) - 2, (hitch, lantern)
    assert "or the name of a part" in refused("transform", name="Cart", point_at="Gate", front="Bow")
    call("add_primitive", kind="cube", name="Seat", size=0.2, location=[0, -8, 1])
    assert "Seat is not a part of Cart" in refused("transform", name="Cart", point_at="Gate", front="Seat")
    call("run_op", op="object.parent_set", objects=["Cart", "Seat"], props={"type": "OBJECT", "keep_transform": True})
    assert "near the middle" in refused("transform", name="Cart", point_at="Gate", front="Seat")
    for way in ("X", "+x"):
        assert "its x side faces" in call("transform", name="Cart", point_at="Gate", front=way)["faces"]
    # A door in the long side of a cart, toward one end: it says that side, though it is further from the middle along the cart.
    call("transform", name="Cart", rotation_deg=[0, 0, 0])
    call("add_primitive", kind="cube", name="Door", size=0.2, location=[1, -7.5, 0])
    call("run_op", op="object.parent_set", objects=["Cart", "Door"], props={"type": "OBJECT", "keep_transform": True})
    assert "its y side faces" in call("transform", name="Cart", point_at="Gate", front="Door")["faces"]
    # A turn that tips over what stood upright says so. An agent had called such a boat aimed.
    call("transform", name="Cart", rotation_deg=[0, 0, 0])
    assert "tipped" not in call("transform", name="Cart", rotation_deg=[0, 0, 141.6])
    got = call("transform", name="Cart", rotation_deg=[141.6, 0, 0])
    assert "now leans 142 degrees" in got["tipped"] and "point_at" in got["tipped"], got
    assert "tipped" not in call("transform", name="Cart", rotation_deg=[90, 0, 0])  # it did not stand before
    assert "now leans 90 degrees" in call("transform", name="Cart", rotation_deg=[0, 0, 0])["tipped"]
    said = s.tool("batch", steps=[{"tool": "transform", "args": {"name": "Cart", "rotation_deg": [60, 0, 0]}}])
    assert "now leans 60 degrees" in said, said
    call("add_primitive", kind="cube", name="Raft", size=1, location=[6, 6, 0], rotation_deg=[0, 0, 35], scale=[3, 1, 1])
    # Inside a turned and stretched parent, and a light, which tips by itself.
    call("add_primitive", kind="cone", name="Mast", size=1, location=[6, 6, 2])
    call("run_op", op="object.parent_set", objects=["Raft", "Mast"], props={"type": "OBJECT", "keep_transform": True})
    call("transform", name="Mast", point_at="Cannon")
    call("transform", name="Mast", point_at="Cannon", tilt=True)
    call("add_primitive", kind="cone", name="Oar", size=1, location=[0, 0, 1])
    call("set_props", target="objects/Oar", props={"parent": {"ref": "objects/Raft"}})  # this one takes on the stretch
    assert "turned level" in call("transform", name="Oar", point_at="Cannon")["faces"]
    call("add_light", name="Spot", kind="spot", location=[0, 0, 6])
    assert "degrees down" in call("transform", name="Spot", point_at="Cannon")["faces"]
    assert off("Spot", [0, 0, -1], [1, 2, 0.5]) < 0.1, row("Spot")
    for frame, turn in ((1, 0), (20, 360)):  # a full turn, on a model that came with quaternions
        call("keyframe", name="Gate", frame=frame, rotation_deg=[0, 0, turn])
    call("set_props", target="scene", props={"frame_current": 5})
    assert 60 < row("Gate")["rotation_deg"][2] < 90, row("Gate")
    got = call("transform", name="Gate", point_at="Cannon")
    assert "Gate's turn is animated" in got["keyed"], got  # so the next frame change undoes it
    assert "scale" not in got["keyed"] and "keyed" not in call("transform", name="Gate", resize_by=[1, 1, 2]), got
    call("keyframe", name="Gate", frame=1, scale=[1, 1, 1])
    assert "Gate's scale is animated" in call("transform", name="Gate", resize_by=[1, 1, 2])["keyed"]
    # The way out names the locks in the way, and leaves the artist's other locks alone.
    call("set_props", target="objects/Cannon", props={"lock_rotation": [True, False, True], "lock_location": [True, True, True]})
    said = refused("transform", name="Cannon", point_at="Raft")
    assert '{"lock_rotation": [true, false, false]}' in said and "lock_location" not in said, said
    call("set_props", target="objects/Cannon", props={"lock_rotation": [False] * 3, "lock_location": [False] * 3})
    assert "Place it first" in refused("transform", name="Cannon", point_at="Gate", move_by=[1, 0, 0])

    # A row on a shelf: whatever goes into something else is named, also when it was moved there, and in a batch.
    call("reset_scene")
    for i in range(4):
        call("add_primitive", kind="cube", name=f"Jar {i + 1}", size=0.2, location=[i * 0.3, 0, 0.1])
    got = call("add_primitive", kind="copy", of="Jar 4", name="C")
    assert "same place as Jar 4" in got["note"], got
    got = call("transform", name="C", location=[0.75, 0, 0.1])
    assert "goes into Jar 3, Jar 4." in got["runs_into"] and "left_behind" not in got, got  # Jar 4 was not inside it, it is its twin
    got = call("transform", name="C", location=[0.3, 0, 0.1])
    assert "goes into Jar 2." in got["runs_into"], got  # exactly on top
    got = call("transform", name="C", location=[1.2, 0, 0.1])
    assert "runs_into" not in got and "left_behind" not in got, got
    out = s.tool("batch", steps=[{"tool": "transform", "args": {"name": "C", "move_by": [-0.2, 0, 0]}},
                                 {"tool": "transform", "args": {"name": "C", "move_by": [0.2, 0, 0]}}])
    said = out if isinstance(out, str) else out["content"][0]["text"]
    assert said.splitlines()[1].startswith("  runs_into: it goes into Jar 4.") and said.splitlines()[2].startswith("1 ok transform"), said
    # Boxes that meet over empty space are no collision.
    got_ring = call("add_primitive", kind="torus", name="Ring", size=1, location=[5, 0, 0.1])
    got = call("transform", name="C", location=[5, 0, 0.1])
    assert "runs_into" not in got, got
    got = call("transform", name="C", location=[5 + got_ring["size"][0] / 2, 0, 0.1])
    assert "goes into Ring." in got["runs_into"], got

    # What is easy to mix up is said by the list, before anything is moved.
    call("reset_scene")
    call("add_primitive", kind="cube", name="Chest", location=[0, 0, 0.5])
    call("add_primitive", kind="uv_sphere", name="Knob", location=[0, -0.6, 0.5], size=0.2)
    call("set_material", name="Chest", material="Oak", base_color=[0.4, 0.2, 0.1, 1])
    call("set_camera", location=[0, 9, 3], target=[0, 0, 0.5])
    page = call("list_objects")
    assert "world -X" in page["picture_note"] and "look_alikes" not in page, page
    # A copy is the thing itself again, in one call.
    got = call("add_primitive", kind="copy", of="Chest", name="Chest 2", location=[3, 0, 0.5])
    assert got["copy_of"] == "Chest" and row("Chest 2")["materials"] == ["Oak"] and near(row("Chest")["location"], [0, 0, 0.5]), got
    assert call("list_objects")["look_alikes"] == ["Chest, Chest 2"]
    assert "runs_into" not in got, got
    got = call("add_primitive", kind="copy", of="Chest", name="Chest 9", location=[2.5, 0, 0.5])  # half inside the last copy
    assert "goes into Chest 2." in got["runs_into"], got
    call("delete_object", name="Chest 9")
    # A color as designers write it, and the trap of sending its numbers as they are.
    assert call("set_material", name="Knob", material="Slate", base_color="#708090")["base_color_on_screen"] == "#708090"
    got = call("set_material", name="Knob", base_color=[0.439, 0.502, 0.565, 1])
    assert got["base_color_on_screen"] == "#b1bcc6" and "send that text" in got["color_note"] and "#708090" in got["color_note"], got
    for plain in ([0.2, 0.4, 0.6, 1], [0.162, 0.216, 0.279, 1], [1, 0, 0, 1], [0.35, 0.18, 0.07, 1]):
        assert "color_note" not in call("set_material", name="Knob", base_color=plain), plain
    got = call("transform", name="Chest 2", move_by=[-1, 0, 0], in_view=True)
    assert near(row("Chest 2")["location"], [4, 0, 0.5]) and got["moved_in_picture"] == "1 m left", got
    said = s.tool("batch", steps=[{"tool": "transform", "args": {"name": "Chest 2", "move_by": [x, 0, 0]}} for x in (-0.5, 0.5)])
    assert "moved_in_picture: 0.5 m right" in said and "moved_in_picture: 0.5 m left" in said, said  # the camera looks the other way
    assert "goes with kind copy" in refused("add_primitive", kind="cube", name="X", of="Chest")
    got = call("optic_material", objects=["Knob"], substance="water")
    assert 1.3 < got["ior"] < 1.4 and len(got["half_gone_after_m"]) == 3, got
    # Its parts come along, and the copy of a hidden template can be seen.
    call("run_op", op="object.parent_set", objects=["Chest", "Knob"], props={"type": "OBJECT", "keep_transform": True})
    call("set_props", target="objects/Chest", props={"hide_render": True})
    got = call("add_primitive", kind="copy", of="Chest", name="Chest 3", location=[-3, 0, 0.5])
    assert got["with_parts"] == 1 and "the copy is not" in got["shown"], got
    assert row("Chest")["hidden_in"] == ["render"] and "hidden_in" not in row("Chest 3") and row("Knob.001")["parent"] == "Chest 3"
    # A key that is given no pose says which pose it took, and a mesh without a UV map says so.
    assert "the pose it has now" in call("keyframe", name="Knob", frame=1)["pose"]
    call("mesh_from_data", name="Sail", vertices=[[0, 0, 0], [1, 0, 0], [0, 0, 1]], faces=[[0, 1, 2]])
    got = call("uv_info", object="Sail")
    assert got["uv"] is None, got
    s.close()
    print("OK")


if __name__ == "__main__":
    main()
