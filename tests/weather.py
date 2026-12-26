"""Blender-side proof for the weather of editable worlds: rain that wets what lies open first and leaves the ground under a roof dry,
snow above a line, wind that bends the plants and the water one way, and none of it moving or remaking anything.
What is checked is read from the scene, from the evaluated plants and from renders.

    "$BLENDER_PATH" -b --factory-startup --python-exit-code 1 --python tests/weather.py -- [TestClass ...]
"""
# proof: in-blender
import hashlib
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import ops
from gpu_mcp_bridge import ops_editable as E

TMP = tempfile.TemporaryDirectory()
ops.WORKSPACE = str(Path(TMP.name).resolve())
call = lambda op, **a: ops.OPS[op](a)
CELL = 40 / 128
SPEC = {"seed": 4, "size": 40, "resolution": 129, "ground": {"relief": 0.0}, "streams": [{"id": "brook", "points": [[-19, 12], [0, 13], [19, 12]], "width": 2, "depth": 0.4}],
        "bridges": [{"id": "bridge", "from": [0, 9], "to": [0, 17]}], "paths": [{"id": "path", "points": [[-15, -15], [0, -14], [0, 9]], "width": 1.5}],
        "layers": [{"id": "tree", "kind": "maple", "count": 5, "spacing": 5, "size": 5, "shore": [3, 40]}, {"id": "grass", "kind": "grass", "density": 3, "spacing": 0.3},
                   {"id": "rock", "kind": "rock", "count": 12, "spacing": 1}]}


def part(name):
    return E.entity("Vale", name)


def points(o):
    a = np.empty(len(o.data.vertices) * 3, np.float32)
    o.data.vertices.foreach_get("co", a)
    m = np.array(o.matrix_world)
    return a.reshape(-1, 3).astype(float) @ m[:3, :3].T + m[:3, 3]


def attr(o, name):
    v = np.empty(len(o.data.attributes[name].data), np.float32)
    o.data.attributes[name].data.foreach_get("value", v)
    return v


def ids(name):
    a = part(name).data.attributes["id"].data
    v = np.empty(len(a), np.int32)
    a.foreach_get("value", v)
    return v


def shapes():
    """Everything that has a shape or a place, as one mark per object."""
    return {o.name: hashlib.sha256(np.array(o.matrix_basis, np.float32).tobytes() + points(o).tobytes()).hexdigest() for o in bpy.data.objects if o.type == "MESH"}


def looks():
    """Every material's nodes, values and wires."""
    out = {}
    for m in bpy.data.materials:
        nt = m.node_tree
        out[m.name] = (sorted((n.name, n.bl_idname, *(str(tuple(s.default_value) if hasattr(s.default_value, "__len__") else s.default_value) for s in n.inputs if hasattr(s, "default_value"))) for n in nt.nodes),
                       sorted((k.from_node.name, k.from_socket.identifier, k.to_node.name, k.to_socket.identifier) for k in nt.links))
    return out


def start(**more):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    call("world_apply", world="Vale", change={**SPEC, **more})


def change(**what):
    p = call("world_plan", world="Vale", change=what)
    return call("world_apply", world="Vale", change=what, plan=p["plan"])


def undo():
    p = call("world_plan", world="Vale", undo=True)
    return call("world_apply", world="Vale", undo=True, plan=p["plan"])


def roof(z=3.0, half=3.0, at=(-9, -4)):
    """A roof an artist put there: one flat sheet on nothing."""
    me = bpy.data.meshes.new("Roof")
    me.from_pydata([(at[0] + x * half, at[1] + y * half, z) for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1))], [], [(0, 1, 2, 3)])
    o = bpy.data.objects.new("Roof", me)
    bpy.context.scene.collection.objects.link(o)
    bpy.context.view_layer.update()
    return o


def leans(name, frame):
    """Foot of every plant and the way its stem points, as it is drawn on a frame."""
    bpy.context.scene.frame_set(frame)
    dg = bpy.context.evaluated_depsgraph_get()
    rows = [(np.array(i.matrix_world)[:3, 3], np.array(i.matrix_world)[:3, 2]) for i in dg.object_instances if i.is_instance and i.parent and i.parent.original == part(name)]
    foot, up = (np.array(x) for x in zip(*rows))
    return foot, up / np.linalg.norm(up, axis=1)[:, None]


def colour_from_above(at, half=2.0, px=24, z=2.5, side=False):
    """The surface colour and the roughness-free look of a square of land, straight from Cycles' colour pass: no light in it."""
    sc = bpy.context.scene
    cam = bpy.data.objects.get("Above") or bpy.data.objects.new("Above", bpy.data.cameras.new("Above"))
    if cam.name not in sc.collection.objects:
        sc.collection.objects.link(cam)
    cam.data.type, cam.data.ortho_scale, cam.data.clip_start = "ORTHO", half * 2, 0.01
    cam.location, sc.camera = (*at, z), cam
    cam.rotation_euler = (math.pi / 2, 0, 0) if side else (0, 0, 0)
    cam.data.clip_end = 3 if side else 100
    r = sc.render
    r.engine, sc.cycles.samples, sc.cycles.use_denoising, r.resolution_x, r.resolution_y, r.resolution_percentage = "CYCLES", 8, False, px, px, 100
    bpy.context.view_layer.use_pass_diffuse_color = True
    r.image_settings.media_type = "MULTI_LAYER_IMAGE"
    r.image_settings.file_format = "OPEN_EXR_MULTILAYER"
    r.filepath = str(Path(TMP.name) / "above.exr")
    hidden = [part("grass"), part("rock"), *([] if side else [part("tree")])]
    for o in hidden:
        o.hide_render = True
    bpy.ops.render.render(write_still=True)
    for o in hidden:
        o.hide_render = False
    import OpenImageIO as oiio
    f = oiio.ImageInput.open(r.filepath)
    spec, i = f.spec(), 0
    while spec.nchannels and not any("DiffCol" in c or "Diffuse Color" in c for c in spec.channelnames):
        i += 1
        assert f.seek_subimage(i, 0), "no colour pass"
        spec = f.spec()
    a = np.asarray(f.read_image("float")).reshape(px, px, -1)
    pick = [k for k, c in enumerate(spec.channelnames) if ("DiffCol" in c or "Diffuse Color" in c) and c.split(".")[-1] in "RGB"]
    f.close()
    return a[..., pick].reshape(-1, 3).mean(0)


class Rain(unittest.TestCase):
    def test_a_roof_keeps_its_ground_dry(self):
        start()
        roof()
        change(weather={"rain": 0.5})
        g = part("ground")
        co, dry = points(g), attr(g, "sheltered")
        x, y = co[:, 0] + 9, co[:, 1] + 4
        inside, outside = np.maximum(abs(x), abs(y)) < 3 - 0.75, np.maximum(abs(x), abs(y)) > 3 + 0.75
        away = np.hypot(co[:, 0], co[:, 1] - 13) > 7  # the bridge is a roof too
        self.assertGreater(inside.sum(), 150)
        self.assertEqual((float(dry[inside].min()), float(dry[outside & away].max())), (1.0, 0.0))

    def test_wind_drives_rain_under_the_roof(self):
        start()
        roof()
        change(weather={"rain": 0.5, "wind": 9.0, "wind_from": 270.0})  # from the west: drops fall 9 m a second and drift 9
        g = part("ground")
        co, dry = points(g), attr(g, "sheltered")
        row = (abs(co[:, 1] + 4) < 1.5) & (dry > 0.5) & (abs(co[:, 0] + 9) < 12)
        middle = float(co[row, 0].mean())
        self.assertAlmostEqual(middle, -9 + 3.0, delta=CELL)

    def test_what_lies_open_gets_wet_first(self):
        start()
        roof()
        open_, under = (9, -8), (-9, -4)
        was = colour_from_above(open_), colour_from_above(under, 1.5)
        change(weather={"rain": 0.3})
        some = colour_from_above(open_), colour_from_above(under, 1.5)
        change(weather={"rain": 1.0})
        full = colour_from_above(open_), colour_from_above(under, 1.5)
        self.assertLess(some[0].sum(), was[0].sum() * 0.9)
        self.assertLess(full[0].sum(), some[0].sum())
        np.testing.assert_allclose(some[1], was[1], rtol=0.03)
        np.testing.assert_allclose(full[1], was[1], rtol=0.03)

    def test_nothing_moves_and_undo_gives_the_same_nodes(self):
        start()
        before, nodes, groups = shapes(), looks(), len(bpy.data.node_groups)
        got = change(weather={"rain": 1, "snow": 0.4, "wind": 8})
        self.assertEqual(shapes(), before)
        self.assertEqual((got["create"], got["update"], got["remove"]), ([], {}, []))
        self.assertNotEqual(looks(), nodes)
        undo()
        self.assertEqual((shapes(), looks()), (before, nodes))
        self.assertEqual(len(bpy.data.node_groups), groups)
        self.assertIsNone(part("ground").data.attributes.get("sheltered"))

    def test_clear_weather_takes_it_all_out(self):
        start()
        nodes = looks()
        change(weather={"rain": 1, "wind": 8})
        change(weather=None)
        self.assertEqual(looks(), nodes)
        self.assertNotIn("weather", call("world_state", world="Vale")["description"])

    def test_paint_put_on_a_part_by_hand_gets_wet_and_comes_back(self):
        start()
        red = bpy.data.materials.new("My red")
        red.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.6, 0.02, 0.02, 1)
        part("bridge.deck").data.materials[0] = red
        blue = red.copy()
        blue.name = "My blue"
        part("bridge.frame").data.materials[0] = blue
        roof().data.materials.append(blue)  # and also on something the world does not own
        nodes = looks()
        got = call("world_plan", world="Vale", change={"weather": {"rain": 1}})
        self.assertIn("My blue is also on Roof", " ".join(got["notes"]))
        change(weather={"rain": 1})
        wet = looks()
        self.assertNotEqual(wet["My red"], nodes["My red"])
        self.assertEqual(wet["My blue"], nodes["My blue"])
        change(weather=None)
        self.assertEqual(looks(), nodes)

    def test_a_slider_moved_by_hand_stays(self):
        start()
        change(weather={"rain": 0.5})
        tree = next(n for n in bpy.data.node_groups if n.name == "Vale weather")
        tree.nodes["Rain"].outputs[0].default_value = 0.8
        got = call("world_plan", world="Vale", change={"weather": {"wind": 4}})
        self.assertIn("Rain was set to 0.8 by hand", " ".join(got["notes"]))
        change(weather={"wind": 4})
        self.assertAlmostEqual(tree.nodes["Rain"].outputs[0].default_value, 0.8, 5)
        change(weather={"rain": 0.2})  # asked for by name
        self.assertAlmostEqual(tree.nodes["Rain"].outputs[0].default_value, 0.2, 5)

    def test_undo_gives_back_the_slider_as_you_had_set_it(self):
        """Also where the change took the weather away, and where only a mood asked for another one."""
        rain = lambda: next(n for n in bpy.data.node_groups if n.name == "Vale weather").nodes["Rain"].outputs[0]
        for ask in ({"weather": {"rain": 0.2}}, {"weather": None}, {"style": {"mood": "dusk_after_rain"}}):
            start()
            change(weather={"rain": 0.5})
            rain().default_value = 0.83
            change(**ask)
            there = [n for n in bpy.data.node_groups if n.name == "Vale weather"]
            self.assertFalse(there and abs(rain().default_value - 0.83) < 1e-3, ask)  # the change went over it
            call("world_apply", world="Vale", undo=True, plan=call("world_plan", world="Vale", undo=True)["plan"])
            self.assertAlmostEqual(rain().default_value, 0.83, 5, ask)
            change(weather={"wind": 4})  # and it is still known as yours
            self.assertAlmostEqual(rain().default_value, 0.83, 5, ask)
            call("world_apply", world="Vale", undo=True, plan=call("world_plan", world="Vale", undo=True)["plan"])
            self.assertAlmostEqual(rain().default_value, 0.83, 5, ask)

    def test_going_back_gives_the_slider_back_and_keeps_what_you_set_since(self):
        rain = lambda: next(n for n in bpy.data.node_groups if n.name == "Vale weather").nodes["Rain"].outputs[0]
        go = lambda **a: call("world_apply", world="Vale", **a, plan=call("world_plan", world="Vale", **a)["plan"])
        for ask in ({"weather": {"rain": 0.2}}, {"weather": None}, {"style": {"mood": "dusk_after_rain"}}):
            for since in (None, 0.61):
                for way in ("undo", "back_to"):
                    start()
                    n = change(weather={"rain": 0.5})["revision"]
                    rain().default_value = 0.83
                    change(**ask)
                    if since:
                        if ask == {"weather": None}:
                            continue
                        rain().default_value = since
                    back = {"undo": True} if way == "undo" else {"back_to": n}
                    say = " ".join(call("world_plan", world="Vale", **back)["notes"])
                    self.assertNotIn("as you ask now", say)
                    go(**back)
                    self.assertAlmostEqual(rain().default_value, since or 0.83, 5, (ask, since, way))
                    change(weather={"wind": 4})
                    self.assertAlmostEqual(rain().default_value, since or 0.83, 5, (ask, since, way))

    def test_every_step_brings_the_sliders_as_they_stood(self):
        """Back over several changes, undone, done again, and undone once more."""
        rain = lambda: next(n for n in bpy.data.node_groups if n.name == "Vale weather").nodes["Rain"].outputs[0]
        go = lambda **a: call("world_apply", world="Vale", **a, plan=call("world_plan", world="Vale", **a)["plan"])
        start()
        n = change(weather={"rain": 0.5})["revision"]
        rain().default_value = 0.83
        change(weather={"wind": 3})  # it does not touch the rain
        change(style={"mood": "dusk_after_rain"})
        wet = rain().default_value
        self.assertNotAlmostEqual(wet, 0.83, 2)
        go(back_to=n)
        self.assertAlmostEqual(rain().default_value, 0.83, 5)
        go(undo=True)
        self.assertAlmostEqual(rain().default_value, wet, 5)
        go(redo=True)
        self.assertAlmostEqual(rain().default_value, 0.83, 5)
        rain().default_value = 0.61  # and what is set after that stays, whichever way it goes
        go(undo=True)
        self.assertAlmostEqual(rain().default_value, 0.61, 5)
        go(redo=True)
        self.assertAlmostEqual(rain().default_value, 0.61, 5)

    def test_what_you_set_after_a_change_outlives_every_undo(self):
        """It was no part of any change, so no step back takes it, however many there are, and none forward."""
        rain = lambda: next(n for n in bpy.data.node_groups if n.name == "Vale weather").nodes["Rain"].outputs[0]
        go = lambda **a: call("world_apply", world="Vale", **a, plan=call("world_plan", world="Vale", **a)["plan"])
        for between in (False, True):
            start()
            change(weather={"rain": 0.5})
            change(weather={"wind": 3})
            change(weather={"rain": 0.2})
            rain().default_value = 0.61
            go(undo=True)
            if between:  # a change that has nothing to do with it, taken back too
                change(weather={"wind": 5})
                go(undo=True)
            self.assertAlmostEqual(rain().default_value, 0.61, 5, between)
            go(undo=True)
            self.assertAlmostEqual(rain().default_value, 0.61, 5, between)
            go(redo=True)
            self.assertAlmostEqual(rain().default_value, 0.61, 5, between)

    def test_what_you_set_between_two_undos_stays_through_both_redos(self):
        rain = lambda: next(n for n in bpy.data.node_groups if n.name == "Vale weather").nodes["Rain"].outputs[0]
        go = lambda **a: call("world_apply", world="Vale", **a, plan=call("world_plan", world="Vale", **a)["plan"])
        start()
        change(weather={"rain": 0.5})
        rain().default_value = 0.83
        change(weather={"wind": 3})
        change(weather={"rain": 0.2})
        go(undo=True)
        go(redo=True)
        self.assertAlmostEqual(rain().default_value, 0.2, 5)
        go(undo=True)
        self.assertAlmostEqual(rain().default_value, 0.83, 5)
        rain().default_value = 0.9
        go(undo=True)
        self.assertAlmostEqual(rain().default_value, 0.9, 5)
        go(redo=True)
        go(redo=True)
        self.assertAlmostEqual(rain().default_value, 0.9, 5)

    def test_going_back_where_only_a_slider_differs(self):
        rain = lambda: next(n for n in bpy.data.node_groups if n.name == "Vale weather").nodes["Rain"].outputs[0]
        go = lambda **a: call("world_apply", world="Vale", **a, plan=call("world_plan", world="Vale", **a)["plan"])
        start()
        n = change(weather={"rain": 0.5})["revision"]
        rain().default_value = 0.83
        change(weather={"rain": 0.2})
        change(weather={"rain": 0.5})
        self.assertAlmostEqual(rain().default_value, 0.5, 5)
        self.assertTrue(go(back_to=n)["changed"])
        self.assertAlmostEqual(rain().default_value, 0.83, 5)
        self.assertFalse(go(back_to=n)["changed"])  # there is nothing left to bring back
        self.assertTrue(go(undo=True)["changed"])
        self.assertAlmostEqual(rain().default_value, 0.5, 5)
        go(undo=True)
        self.assertAlmostEqual(rain().default_value, 0.2, 5)

    def test_going_back_over_several_changes_is_the_same_as_undoing_each(self):
        """What you set yourself after the revision was no part of any change since, so no way back takes it."""
        rain = lambda: next(n for n in bpy.data.node_groups if n.name == "Vale weather").nodes["Rain"].outputs[0]
        go = lambda **a: call("world_apply", world="Vale", **a, plan=call("world_plan", world="Vale", **a)["plan"])
        for last in ({"wind": 8}, {"rain": 0.3}, {"snow": 0.2, "wind": 1}):
            got = {}
            for way in ("undo", "back_to"):
                start()
                n = change(weather={"rain": 0.5})["revision"]
                change(weather={"wind": 5})
                rain().default_value = 0.83
                change(weather=last)
                if way == "undo":
                    go(undo=True), go(undo=True)
                else:
                    go(back_to=n)
                got[way] = rain().default_value
            self.assertAlmostEqual(got["undo"], 0.83, 5, last)
            self.assertAlmostEqual(got["back_to"], 0.83, 5, last)

    def test_a_slider_set_twice_between_changes_goes_back_step_by_step(self):
        """The first undo brings one of your values back, which is not a value you set after it: the second goes over it."""
        rain = lambda: next(n for n in bpy.data.node_groups if n.name == "Vale weather").nodes["Rain"].outputs[0]
        go = lambda **a: call("world_apply", world="Vale", **a, plan=call("world_plan", world="Vale", **a)["plan"])
        for between in (False, True):
            got = {}
            for way in ("undo", "back_to"):
                start()
                n = change(weather={"rain": 0.5})["revision"]
                rain().default_value = 0.83
                change(weather={"rain": 0.3})
                rain().default_value = 0.61
                if between:  # it has nothing to do with the rain
                    change(weather={"wind": 4})
                change(weather={"rain": 0.1})
                if way == "undo":
                    for _k in range(2 + between):
                        self.assertNotAlmostEqual(rain().default_value, 0.83, 5)
                        go(undo=True)
                else:
                    go(back_to=n)
                got[way] = round(rain().default_value, 5)
            self.assertEqual(got, {"undo": 0.83, "back_to": 0.83}, between)

    def test_a_value_set_on_the_same_description_later_is_not_the_one_that_was_there(self):
        """0.5, then 0.1, then 0.5 again: what you set on the second 0.5 is no part of the first."""
        rain = lambda: next(n for n in bpy.data.node_groups if n.name == "Vale weather").nodes["Rain"].outputs[0]
        go = lambda **a: call("world_apply", world="Vale", **a, plan=call("world_plan", world="Vale", **a)["plan"])
        got = {}
        for way in ("undo", "back_to"):
            start()
            n = change(weather={"rain": 0.5})["revision"]
            change(weather={"rain": 0.1})
            rain().default_value = 0.78
            change(weather={"rain": 0.5})
            rain().default_value = 0.14
            change(weather={"rain": 0.1})
            for step in [{"undo": True}] * 3 if way == "undo" else [{"back_to": n}]:
                go(**step)
            got[way] = round(rain().default_value, 5)
        self.assertEqual(got, {"undo": 0.5, "back_to": 0.5})

    def test_a_value_set_again_by_hand_after_an_undo_is_a_new_one(self):
        """It has the same number as one that an undo brought back earlier, and stays all the same."""
        rain = lambda: next(n for n in bpy.data.node_groups if n.name == "Vale weather").nodes["Rain"].outputs[0]
        undo = lambda: call("world_apply", world="Vale", undo=True, plan=call("world_plan", world="Vale", undo=True)["plan"])
        start()
        change(weather={"rain": 0.5})
        change(weather={"rain": 0.25})
        rain().default_value = 0.75
        change(weather={"rain": 0.125})
        undo()
        change(weather={"wind": 4})
        rain().default_value = 0.875
        undo()
        self.assertEqual(rain().default_value, 0.875)
        rain().default_value = 0.75
        undo()
        self.assertEqual(rain().default_value, 0.75)

    def test_a_plan_to_undo_says_what_the_slider_becomes(self):
        rain = lambda: next(n for n in bpy.data.node_groups if n.name == "Vale weather").nodes["Rain"].outputs[0]
        go = lambda **a: call("world_apply", world="Vale", **a, plan=call("world_plan", world="Vale", **a)["plan"])
        start()
        change(weather={"rain": 0.5})
        rain().default_value = 0.83
        change(weather={"rain": 0.3})
        rain().default_value = 0.61
        change(weather={"rain": 0.1})
        go(undo=True)
        said = " ".join(call("world_plan", world="Vale", undo=True)["notes"])
        self.assertIn("Rain was set to 0.61 by hand in the weather, and goes back to 0.83", said)
        go(undo=True)
        self.assertAlmostEqual(rain().default_value, 0.83, 5)
        change(weather={"wind": 4})
        rain().default_value = 0.7
        self.assertIn("Rain was set to 0.7 by hand in the weather, and stays", " ".join(call("world_plan", world="Vale", undo=True)["notes"]))

    def test_an_older_version_does_not_undo_what_it_would_lose(self):
        """It knows nothing of sliders set by hand, so its undo would drop the value. It stops at lists it does not know."""
        rain = lambda: next(n for n in bpy.data.node_groups if n.name == "Vale weather").nodes["Rain"].outputs[0]
        book = lambda: json.loads(bpy.data.collections["Vale"][E.BOOK])
        start()
        change(weather={"rain": 0.5})
        change(weather={"wind": 3})
        self.assertEqual([E._unknown(h["spec"]) for h in book()["history"]], [[], []])  # nothing by hand: any version may
        rain().default_value = 0.83
        change(weather={"rain": 0.2})
        self.assertEqual([E._unknown(h["spec"]) for h in book()["history"]], [["kept_by_hand"]] * 3)  # going back to an earlier one would go over it as well
        self.assertEqual(E._unknown(book()["spec"]), [])  # it may still go on from here
        call("world_apply", world="Vale", undo=True, plan=call("world_plan", world="Vale", undo=True)["plan"])
        self.assertAlmostEqual(rain().default_value, 0.83, 5)
        rain().default_value = 0.6
        call("world_apply", world="Vale", undo=True, plan=call("world_plan", world="Vale", undo=True)["plan"])
        self.assertEqual(E._unknown(book()["redo"][-1]["spec"]), ["kept_by_hand"])
        self.assertNotIn("kept_by_hand", json.dumps(E._book(E._root("Vale"))))

    def test_a_plan_to_go_back_knows_the_slider_to_the_last_digit(self):
        rain = lambda: next(n for n in bpy.data.node_groups if n.name == "Vale weather").nodes["Rain"].outputs[0]
        start()
        n = change(weather={"rain": 0.5})["revision"]
        rain().default_value = 0.83
        change(weather={"rain": 0.2})
        plan = call("world_plan", world="Vale", back_to=n)["plan"]
        rain().default_value = 0.200002
        with self.assertRaises(ops.OpError):
            call("world_apply", world="Vale", back_to=n, plan=plan)

    def test_weather_that_undo_takes_away_comes_back_as_you_had_set_it(self):
        rain = lambda: next(n for n in bpy.data.node_groups if n.name == "Vale weather").nodes["Rain"].outputs[0]
        go = lambda **a: call("world_apply", world="Vale", **a, plan=call("world_plan", world="Vale", **a)["plan"])
        start()
        change(style={"mood": "dusk_after_rain"})
        rain().default_value = 0.83
        go(undo=True)
        self.assertFalse([x for x in bpy.data.node_groups if x.name == "Vale weather"])
        go(redo=True)
        self.assertAlmostEqual(rain().default_value, 0.83, 5)
        change(weather={"wind": 4})  # and it is still known as yours
        self.assertAlmostEqual(rain().default_value, 0.83, 5)

    def test_a_plan_to_go_back_holds_for_that_revision_only(self):
        rain = lambda: next(n for n in bpy.data.node_groups if n.name == "Vale weather").nodes["Rain"].outputs[0]
        start()
        change(weather={"rain": 0.5})
        at = []
        for mine in (0.83, 0.31):
            rain().default_value = mine
            at.append(change(weather={"rain": 0.2})["revision"] - 1)
            if mine == 0.83:
                change(weather={"rain": 0.5})
        one, other = (call("world_plan", world="Vale", back_to=n)["plan"] for n in at)
        self.assertNotEqual(one, other)
        with self.assertRaises(ops.OpError):
            call("world_apply", world="Vale", back_to=at[1], plan=one)
        call("world_apply", world="Vale", back_to=at[0], plan=one)
        self.assertAlmostEqual(rain().default_value, 0.83, 5)


class Snow(unittest.TestCase):
    def test_snow_lies_above_its_line_only(self):
        start(ground={"relief": 0.0}, hills=[{"id": "hill", "at": [10, -8], "radius": 9, "height": 8}])
        top, foot = (10, -8), (-10, -8)
        was = colour_from_above(foot)
        change(weather={"snow_line": 4.0})
        np.testing.assert_allclose(colour_from_above(foot), was, rtol=0.02)
        self.assertGreater(points(part("ground"))[:, 2].max(), 6)
        self.assertGreater(colour_from_above(top, z=20).min(), 0.6)

    def test_snow_does_not_stick_to_an_upright_trunk(self):
        start()
        foot = points(part("tree"))[0]
        see = dict(half=0.06, z=float(foot[2]) + 0.9, side=True)
        at = (float(foot[0]), float(foot[1]) - 1.5)
        was = colour_from_above(at, **see)
        self.assertGreater(was.sum(), 0.02)  # the camera does look at bark
        change(weather={"snow": 1.0})
        np.testing.assert_allclose(colour_from_above(at, **see), was, atol=0.03)

    def test_no_snow_under_a_roof(self):
        start()
        roof()
        was = colour_from_above((-9, -4), 1.5)
        change(weather={"snow": 1.0})
        np.testing.assert_allclose(colour_from_above((-9, -4), 1.5), was, rtol=0.03)
        self.assertGreater(colour_from_above((9, -8)).min(), 0.6)


class Wind(unittest.TestCase):
    def test_plants_bend_one_way_and_keep_their_feet(self):
        start()
        still = {k: leans(k, 1) for k in ("grass", "tree", "rock")}
        change(weather={"wind": 10.0, "wind_from": 270.0})  # blows to the east
        for name, least in (("grass", 4.0), ("tree", 0.2)):
            a, b = leans(name, 1), leans(name, 13)
            np.testing.assert_allclose(a[0], still[name][0], atol=1e-5)
            np.testing.assert_allclose(b[0], still[name][0], atol=1e-5)
            tilt = np.degrees(a[1] - still[name][1])
            self.assertGreater(tilt[:, 0].mean(), least, name)
            self.assertLess(abs(tilt[:, 1].mean()), 0.25 * tilt[:, 0].mean(), name)
            self.assertGreater(np.abs(a[1] - b[1]).max(), 1e-3, name)  # it moves
        np.testing.assert_array_equal(leans("rock", 13)[1], still["rock"][1])

    def test_calm_air_moves_nothing(self):
        start()
        change(weather={"rain": 0.5})
        a, b = leans("grass", 1), leans("grass", 40)
        np.testing.assert_array_equal(a[1], b[1])

    def test_the_same_frame_is_the_same_wind(self):
        start()
        change(weather={"wind": 10.0})
        a = leans("grass", 30)
        leans("grass", 77)
        np.testing.assert_array_equal(leans("grass", 30)[1], a[1])

    def test_ripples_run_with_the_wind(self):
        start()
        m = next(m for m in bpy.data.materials if m.get(E.TAG, "").endswith("/mat.water.1"))
        change(weather={"wind": 10.0, "wind_from": 270.0})
        tree = next(n for n in bpy.data.node_groups if n.name == "Vale weather")
        used = [n for n in m.node_tree.nodes if n.type == "GROUP" and n.node_tree == tree]
        self.assertEqual(len(used), 1)
        self.assertEqual({k.from_socket.name for n in used for s in n.outputs for k in s.links}, {"Ripples", "Drift"})


def surfaces(path):
    """The materials and the colours of points in a GLB."""
    raw = Path(path).read_bytes()
    n = int.from_bytes(raw[12:16], "little")
    doc, data = json.loads(raw[20:20 + n]), raw[28 + n:]
    out = {}
    for m in doc["meshes"]:
        for q in m["primitives"]:
            c = q["attributes"].get("COLOR_0")
            v = doc["bufferViews"][doc["accessors"][c]["bufferView"]] if c is not None else None
            out[m["name"]] = (doc["materials"][q["material"]], v and hashlib.sha256(data[v.get("byteOffset", 0):v.get("byteOffset", 0) + v["byteLength"]]).hexdigest())
    return out


class Hands(unittest.TestCase):
    def test_what_is_shaped_and_painted_by_hand_in_the_rain_stays(self):
        start()
        change(weather={"rain": 1, "wind": 6})
        g, deck = part("ground").data, part("bridge.deck")
        co = points(part("ground"))
        at = int(np.argmin(np.hypot(co[:, 0] - 9, co[:, 1] + 8)))
        g.vertices[at].co.z += 0.7
        paint = g.color_attributes.active_color
        paint.data[at].color = (1, 0, 0, 1)
        deck.location.z += 0.05
        mine = (float(g.vertices[at].co.z), tuple(paint.data[at].color), float(deck.location.z))
        for what in ({"rain": 0.2, "snow": 1}, {"wind": 0}, None):
            change(weather=what)
            g, deck = part("ground").data, part("bridge.deck")
            self.assertEqual((float(g.vertices[at].co.z), tuple(g.color_attributes.active_color.data[at].color), float(deck.location.z)), mine)
        change(season="autumn")
        g = part("ground").data
        self.assertEqual((float(g.vertices[at].co.z), tuple(g.color_attributes.active_color.data[at].color)), mine[:2])

    def test_weather_is_never_taken_for_a_change_by_hand(self):
        start()
        dry = call("world_state", world="Vale")["parts"]
        change(weather={"rain": 1, "snow": 0.5, "wind": 12})
        self.assertEqual(call("world_state", world="Vale")["parts"], dry)

    def test_undo_after_closing_and_opening_the_file(self):
        start()
        nodes = looks()
        change(weather={"rain": 1, "wind": 12})
        path = str(Path(TMP.name) / "wet.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path, use_scripts=False)
        a, b = leans("grass", 1), leans("grass", 13)
        self.assertGreater(np.abs(a[1] - b[1]).max(), 1e-3)
        tree = next(n for n in bpy.data.node_groups if n.name == "Vale weather")
        bpy.context.scene.frame_set(13)
        deps = bpy.context.evaluated_depsgraph_get()
        self.assertEqual(tree.evaluated_get(deps).nodes["Frame"].outputs[0].default_value, 13)  # the driver runs with scripts off
        undo()
        self.assertEqual(looks(), nodes)
        self.assertEqual([n.name for n in bpy.data.node_groups if "weather" in n.name or n.name.endswith(" wind")], [])

    def test_wind_reaches_plants_that_change_with_distance(self):
        start(layers=[{"id": "tree", "kind": "maple", "count": 60, "spacing": 3, "size": 5, "shore": [3, 40]}])
        change(weather={"wind": 12})
        trees = [n for n in part("tree").modifiers["World Scatter"].node_group.nodes if n.bl_idname == "GeometryNodeInstanceOnPoints"]
        self.assertTrue(trees)
        for n in trees:
            self.assertEqual(n.inputs["Rotation"].links[0].from_node.name, "Wind")


class Export(unittest.TestCase):
    def test_a_game_file_keeps_its_colours_and_says_the_weather_is_left_out(self):
        start()
        names = [part(k).name for k in ("ground", "bridge.deck")]
        call("export_gltf", output=str(Path(ops.WORKSPACE) / "dry.glb"), objects=names)
        change(weather={"rain": 1, "snow": 0.5, "wind": 5})
        wet = looks()
        got = call("export_gltf", output=str(Path(ops.WORKSPACE) / "wet.glb"), objects=names)
        self.assertEqual(surfaces(Path(TMP.name) / "wet.glb"), surfaces(Path(TMP.name) / "dry.glb"))
        self.assertIsNotNone(surfaces(Path(TMP.name) / "wet.glb")[part("ground").data.name][1])
        self.assertIn("weather of Vale is left out", " ".join(got["warnings"]))
        self.assertEqual(looks(), wet)


class Seasons(unittest.TestCase):
    def test_a_season_keeps_every_plant_path_and_bridge(self):
        start()
        plants = {k: (np.sort(ids(k)), points(part(k))) for k in ("tree", "grass", "rock")}
        built = {k: v for k, v in shapes().items() if "bridge" in k or "ground" in k}
        self.assertGreater(len(built), 2)
        for season in ("summer", "autumn", "winter"):
            change(season=season)
            for k, (i, co) in plants.items():
                np.testing.assert_array_equal(np.sort(ids(k)), i)
                np.testing.assert_array_equal(points(part(k)), co)
            self.assertEqual({k: v for k, v in shapes().items() if k in built}, built)

    def test_weather_outlives_a_season_and_new_parts_get_it(self):
        start()
        change(weather={"rain": 1})
        change(season="autumn", bridges=[{"id": "second", "from": [8, 9], "to": [8, 17]}])
        self.assertIsNotNone(part("second.deck").data.attributes.get("sheltered"))
        g = part("ground")
        co, dry = points(g), attr(g, "sheltered")
        under = (abs(co[:, 0] - 8) < 0.4) & (abs(co[:, 1] - 13) < 1)
        self.assertGreater(dry[under].min(), 0.5)


if __name__ == "__main__":
    unittest.main(argv=["weather", *(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])], verbosity=2)
