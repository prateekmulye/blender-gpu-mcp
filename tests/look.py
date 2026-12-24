"""Blender-side proof for changing a hand-made material without rewriting it: every change is a node of its own in
front of an input, so the artist's nodes are never written, the change can be tuned or taken out by hand, and undo
gives back the same node setup.

    "$BLENDER_PATH" -b --factory-startup --python-exit-code 1 --python tests/look.py -- [TestClass ...]
"""
# proof: in-blender
import hashlib
import sys
import unittest
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import editable as T
from gpu_mcp_bridge import ops
from gpu_mcp_bridge import ops_look as K


def rig():
    """A lantern body whose brass was made by hand: a painted picture through a ramp, noise for the shine, a frame, a reroute and a driven bump."""
    bpy.ops.wm.read_homefile(use_empty=True)
    o = T.box("Lantern", (1, 1, 2), (0, 0, 1))
    m = bpy.data.materials.new("Brass by hand")
    m.use_nodes = True
    t = m.node_tree
    b = next(n for n in t.nodes if n.type == "BSDF_PRINCIPLED")
    im = bpy.data.images.new("Painted patina", 16, 16)
    im.pixels = [((i * 7) % 11) / 11 for i in range(16 * 16 * 4)]
    im.pack()
    pic, ramp, mid = t.nodes.new("ShaderNodeTexImage"), t.nodes.new("ShaderNodeValToRGB"), t.nodes.new("NodeReroute")
    pic.image, pic.label, pic.location = im, "my patina", (-900, 200)
    ramp.color_ramp.elements.new(0.4).color = (.5, .3, .08, 1)
    noise, bump, frame = t.nodes.new("ShaderNodeTexNoise"), t.nodes.new("ShaderNodeBump"), t.nodes.new("NodeFrame")
    noise.parent = bump.parent = frame
    frame.label = "wear"
    for a, z in ((pic.outputs["Color"], ramp.inputs["Fac"]), (ramp.outputs["Color"], mid.inputs[0]), (mid.outputs[0], b.inputs["Base Color"]),
                 (noise.outputs["Fac"], b.inputs["Roughness"]), (noise.outputs["Fac"], bump.inputs["Height"]), (bump.outputs["Normal"], b.inputs["Normal"])):
        t.links.new(a, z)
    b.inputs["Metallic"].default_value = 0.93
    d = bump.inputs["Strength"].driver_add("default_value").driver
    d.type, d.expression = "SCRIPTED", "0.3"
    o.data.materials.append(m)
    bpy.context.view_layer.update()
    return o, m


def nodes(m, mine=False):
    """Everything about a node setup that a person could have set, by its own reader. mine leaves out what the tool put in and joins the ends."""
    t = m.node_tree
    ours = {n.name for n in t.nodes if n.get("bgmcp_look")} if mine else set()
    out = {}
    for n in t.nodes:
        if n.name in ours:
            continue
        row = {p.identifier: str(getattr(n, p.identifier)) for p in n.bl_rna.properties if p.type in ("INT", "FLOAT", "STRING", "ENUM", "BOOLEAN") and not getattr(p, "is_array", False) and p.identifier not in ("select", "is_active_output", "show_options")}
        row["at"], row["parent"] = tuple(n.location), n.parent.name if n.parent else ""
        row["in"] = [(s.identifier, tuple(s.default_value) if s.type in ("RGBA", "VECTOR") else s.default_value) for s in n.inputs if hasattr(s, "default_value") and s.type in ("RGBA", "VECTOR", "VALUE", "INT")]
        if n.type == "VALTORGB":
            row["ramp"] = [(e.position, tuple(e.color)) for e in n.color_ramp.elements]
        if n.type == "TEX_IMAGE":
            row["image"] = n.image.name
        out[n.name] = row

    def source(lk):
        while lk is not None and lk.from_node.name in ours:
            lk = next(iter(lk.from_node.inputs["From"].links), None)
        return (lk.from_node.name, lk.from_socket.identifier) if lk else None
    wires = {(n.name, s.identifier): source(s.links[0]) for n in t.nodes if n.name not in ours for s in n.inputs if s.links}
    a = t.animation_data
    return out, {k: v for k, v in wires.items() if v}, [(d.data_path, d.driver.expression) for d in a.drivers] if a else []


def ask(op="look_apply", ok=True, **a):
    a = {"object": "Lantern", **a}
    try:
        if op == "look_apply" and "plan" not in a:
            a["plan"] = K.OPS["look_plan"]({k: v for k, v in a.items()})["plan"]
        r = K.OPS[op](a)
    except ops.OpError as e:
        if ok:
            raise
        return str(e)
    assert ok, r
    return r


WARM = {"id": "warmer", "input": "Base Color", "tint": [1, .6, .3], "amount": .5}
WORN = {"id": "worn", "input": "Roughness", "times": 1.4, "add": .05}


class Look(unittest.TestCase):
    def setUp(self):
        self.o, self.m = rig()
        self.first = nodes(self.m)

    def node(self, ident):
        return next(n for n in self.m.node_tree.nodes if n.get("bgmcp_look") == ident)


class Adjusts(Look):
    def test_the_artists_nodes_are_not_written(self):
        r = ask(adjust=[WARM, WORN])
        self.assertEqual(sorted(r["added"]), ["warmer", "worn"])
        self.assertEqual(nodes(self.m, mine=True), self.first)
        b = self.m.node_tree.nodes["Principled BSDF"]
        self.assertEqual(b.inputs["Base Color"].links[0].from_node, self.node("warmer"))
        self.assertEqual(self.node("warmer").label, "warmer")

    def test_plan_writes_nothing_and_says_what_feeds_the_input(self):
        before = len(bpy.data.node_groups)
        r = ask("look_plan", adjust=[WARM, WORN])
        self.assertEqual(nodes(self.m), self.first)
        self.assertEqual(len(bpy.data.node_groups), before)
        self.assertNotIn(K.BOOK, self.m)
        self.assertIn("Color Ramp", r["changes"][0]["fed_by"])

    def test_undo_gives_back_the_same_setup_and_leaves_no_groups(self):
        groups = len(bpy.data.node_groups)
        ask(adjust=[WARM, WORN])
        ask(undo=True)
        self.assertEqual(nodes(self.m), self.first)
        self.assertEqual(len(bpy.data.node_groups), groups)
        ask(redo=True)
        self.assertAlmostEqual(self.node("worn").inputs["Times"].default_value, 1.4, 5)

    def test_an_input_nothing_feeds_starts_from_its_own_value(self):
        ask(adjust=[{"id": "dull", "input": "Metallic", "times": .5}])
        self.assertAlmostEqual(self.node("dull").inputs["From"].default_value, .93, 5)
        self.assertAlmostEqual(self.m.node_tree.nodes["Principled BSDF"].inputs["Metallic"].default_value, .93, 5)
        ask(remove=["dull"])
        self.assertEqual(nodes(self.m), self.first)

    def test_two_on_one_input_come_out_in_any_order(self):
        ask(adjust=[WARM])
        ask(adjust=[{"id": "dark", "input": "Base Color", "brightness": .7}])
        ask(remove=["warmer"])
        self.assertEqual(nodes(self.m, mine=True), self.first)
        ask(undo=True)
        self.assertEqual(self.node("dark").inputs["From"].links[0].from_node, self.node("warmer"))
        ask(undo=True)
        ask(undo=True)
        self.assertEqual(nodes(self.m), self.first)

    def test_turning_one_part_down(self):
        r = ask(adjust=[WARM, WORN], without=["worn"])
        self.assertEqual(r["added"], ["warmer"])

    def test_the_same_plan_twice_happens_once(self):
        plan = ask("look_plan", adjust=[WARM])["plan"]
        ask(adjust=[WARM], plan=plan)
        self.assertTrue(ask(adjust=[WARM], plan=plan)["already_applied"])

    def test_an_old_plan_is_refused(self):
        plan = ask("look_plan", adjust=[WARM])["plan"]
        self.m.node_tree.nodes["Color Ramp"].color_ramp.elements[0].position = .1
        self.assertIn("changed since", ask(adjust=[WARM], plan=plan, ok=False))
        self.assertIn("look_plan", ask(adjust=[WARM], plan=None, ok=False))


class Hands(Look):
    def test_a_slider_the_artist_moved_is_kept_and_asked_about(self):
        ask(adjust=[WARM])
        self.node("warmer").inputs["Amount"].default_value = .2
        ask(adjust=[{"id": "warmer", "brightness": 1.3}])  # another slider: nothing to ask
        self.assertAlmostEqual(self.node("warmer").inputs["Amount"].default_value, .2, 5)
        r = ask("look_plan", adjust=[{"id": "warmer", "amount": .9}])
        self.assertEqual([c["id"] for c in r["conflicts"]], ["warmer:amount"])
        self.assertIn("nothing was written", ask(adjust=[{"id": "warmer", "amount": .9}], ok=False))
        ask(adjust=[{"id": "warmer", "amount": .9}], resolve={"warmer:amount": "keep"})
        self.assertAlmostEqual(self.node("warmer").inputs["Amount"].default_value, .2, 5)
        ask(adjust=[{"id": "warmer", "amount": .9}], resolve={"warmer:amount": "take"})
        self.assertAlmostEqual(self.node("warmer").inputs["Amount"].default_value, .9, 5)
        ask(undo=True)
        self.assertAlmostEqual(self.node("warmer").inputs["Amount"].default_value, .2, 5)

    def test_undo_keeps_what_was_done_by_hand_since(self):
        ask(adjust=[WARM])
        ramp = self.m.node_tree.nodes["Color Ramp"].color_ramp.elements[0]
        ramp.color = (.1, .2, .3, 1)
        hand = nodes(self.m, mine=True)
        ask(undo=True)
        self.assertEqual(nodes(self.m), hand)

    def test_a_change_the_artist_tuned_is_not_thrown_away_by_undo(self):
        ask(adjust=[WARM])
        self.node("warmer").inputs["Amount"].default_value = .2
        r = ask("look_plan", undo=True)
        self.assertEqual([c["id"] for c in r["conflicts"]], ["warmer"])
        ask(undo=True, resolve={"warmer": "keep"})
        self.assertAlmostEqual(self.node("warmer").inputs["Amount"].default_value, .2, 5)

    def test_one_the_artist_deleted_does_not_come_back_unasked(self):
        ask(adjust=[WARM, WORN])
        self.m.node_tree.nodes.remove(self.node("warmer"))
        r = ask("look_plan", adjust=[{"id": "warmer", "amount": .9}])
        self.assertEqual([c["id"] for c in r["conflicts"]], ["warmer"])
        ask(adjust=[{"id": "worn", "add": .1}])
        self.assertFalse([n for n in self.m.node_tree.nodes if n.get("bgmcp_look") == "warmer"])

    def test_a_keyed_input_is_left_to_its_keys(self):
        s = self.m.node_tree.nodes["Principled BSDF"].inputs["Metallic"]
        s.keyframe_insert("default_value", frame=1)
        self.assertIn("Change the keys", ask("look_plan", adjust=[{"id": "x", "input": "Metallic", "times": .5}], ok=False))
        s.keyframe_delete("default_value", frame=1)
        s.driver_add("default_value")
        no = ask("look_plan", adjust=[{"id": "x", "input": "Metallic", "times": .5}], ok=False)
        self.assertIn("Change the driver", no)
        self.assertNotIn("keys", no)


class Others(Look):
    def share(self):
        q = T.box("Hinge", (.2, .2, .2), (2, 0, 0))
        q.data.materials.append(self.m)
        return q

    def test_other_objects_with_the_material_are_asked_about(self):
        q = self.share()
        r = ask("look_plan", adjust=[WARM])
        self.assertEqual(r["conflicts"][0]["id"], "shared")
        self.assertIn("Hinge", r["conflicts"][0]["say"])
        ask(adjust=[WARM], resolve={"shared": "own"})
        self.assertEqual(q.material_slots[0].material, self.m)
        self.assertEqual(nodes(self.m), self.first)
        self.assertNotEqual(self.o.material_slots[0].material, self.m)
        ask(undo=True)
        self.assertEqual(self.o.material_slots[0].material, self.m)
        self.assertEqual(len(bpy.data.materials), 1)

    def test_its_own_material_has_its_own_keys(self):
        self.share()
        t = self.m.node_tree
        s = t.nodes["Principled BSDF"].inputs["Metallic"]
        for f, v in ((1, .2), (20, .9)):
            s.default_value = v
            s.keyframe_insert("default_value", frame=f)
        key = t.animation_data.action
        ask(adjust=[WARM], resolve={"shared": "own"})
        mine = self.o.material_slots[0].material.node_tree
        self.assertNotEqual(mine.animation_data.action, key)
        for k in next(K._curves(mine.animation_data.action)).keyframe_points:
            k.co.y = .5
        bpy.context.scene.frame_set(20)
        self.assertAlmostEqual(s.default_value, .9, 5)
        self.assertAlmostEqual(mine.nodes["Principled BSDF"].inputs["Metallic"].default_value, .5, 5)
        ask(undo=True)  # those keys are the artist's work, so the object keeps its own material
        self.assertEqual(self.o.material_slots[0].material.node_tree, mine)
        self.o.material_slots[0].material = self.m
        ask(adjust=[WARM], resolve={"shared": "own"})
        before = len(bpy.data.actions)
        ask(undo=True)
        self.assertEqual(self.o.material_slots[0].material, self.m)
        self.assertEqual(len(bpy.data.actions), before - 1)

    def test_all_of_them_is_asked_once(self):
        self.share()
        ask(adjust=[WARM], resolve={"shared": "all"})
        self.assertFalse(ask("look_plan", adjust=[WORN])["conflicts"])

    def test_a_shared_mesh_gives_only_this_object_its_own(self):
        q = bpy.data.objects.new("Twin", self.o.data)
        bpy.context.scene.collection.objects.link(q)
        ask(adjust=[WARM], resolve={"shared": "own"})
        self.assertEqual(q.material_slots[0].material, self.m)
        self.assertNotEqual(self.o.material_slots[0].material, self.m)
        ask(undo=True)
        self.assertEqual((self.o.material_slots[0].material, self.o.material_slots[0].link), (self.m, "DATA"))

    def test_only_selected(self):
        self.o.select_set(False)
        self.assertIn("not selected", ask("look_plan", adjust=[WARM], only_selected=True, ok=False))

    def test_which_input_and_which_material(self):
        t = self.m.node_tree
        mix, two = t.nodes.new("ShaderNodeMixShader"), t.nodes.new("ShaderNodeBsdfPrincipled")
        out, b = t.nodes["Material Output"], t.nodes["Principled BSDF"]
        two.label = "glass"
        t.links.new(b.outputs[0], mix.inputs[1])
        t.links.new(two.outputs[0], mix.inputs[2])
        t.links.new(mix.outputs[0], out.inputs["Surface"])
        self.assertIn("glass", ask("look_plan", adjust=[WARM], ok=False))
        ask(adjust=[{**WARM, "node": "glass"}])
        self.assertEqual(two.inputs["Base Color"].links[0].from_node, self.node("warmer"))
        self.assertIn("Base Color", ask("look_plan", adjust=[{"id": "q", "input": "Colour of the sea", "node": "glass", "times": 1}], ok=False))
        self.o.data.materials.append(bpy.data.materials.new("Leather"))
        self.assertIn("Leather", ask("look_plan", adjust=[{"id": "worn2", "input": "Roughness", "node": "glass", "times": 1.1}], ok=False))

    def test_wrong_values_write_nothing(self):
        for bad in ({"id": "a", "input": "Roughness", "tint": [1, 0, 0]}, {"id": "a", "input": "Base Color", "times": 2}, {"id": "a", "input": "Base Color", "amount": 3},
                    {"id": "a", "input": "Normal", "times": 2}, {"id": "a b", "input": "Roughness", "times": 2}, {"id": "a", "times": 2}, {"id": "a", "input": "Roughness", "code": "x"},
                    {"id": "a", "input": "Roughness", "times": 2, "where": {"attribute": "nowhere"}}):
            ask("look_plan", adjust=[bad], ok=False)
        self.assertEqual(nodes(self.m), self.first)


class AllOrNothing(Look):
    def test_a_failure_half_way_leaves_the_material_as_it_was(self):
        ask(adjust=[WARM])
        before, book, groups, there = nodes(self.m), self.m[K.BOOK], len(bpy.data.node_groups), len(bpy.data.materials)
        real = K._take_out
        K._take_out = lambda *a, **k: 1 / 0
        try:
            with self.assertRaises(ZeroDivisionError):
                ask(adjust=[WORN], remove=["warmer"])
        finally:
            K._take_out = real
        self.m = self.o.material_slots[0].material
        self.assertEqual((nodes(self.m), self.m[K.BOOK], self.m.name), (before, book, "Brass by hand"))
        self.assertEqual((len(bpy.data.node_groups), len(bpy.data.materials)), (groups, there))

    def test_it_is_all_in_the_file(self):
        ask(adjust=[WARM, WORN])
        self.node("worn").inputs["Times"].default_value = 1.1
        path = str(Path(T.TMP.name) / "hero.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        self.o, self.m = bpy.data.objects["Lantern"], bpy.data.materials["Brass by hand"]
        self.assertEqual(ask("look_plan")["adjustments"]["worn"]["by_hand"], ["times"])
        ask(undo=True, resolve={"worn": "take"})
        self.assertEqual(nodes(self.m), self.first)


class Pictures(Look):
    def shot(self, name):
        s = bpy.context.scene
        s.render.filepath = str(Path(T.TMP.name) / f"{name}.png")
        bpy.ops.render.render(write_still=True)
        im = bpy.data.images.load(s.render.filepath)
        p = list(im.pixels)
        bpy.data.images.remove(im)
        return [sum(p[c::4]) / (len(p) / 4) for c in range(3)]

    def setUp(self):
        super().setUp()
        s = bpy.context.scene
        cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
        s.collection.objects.link(cam)
        cam.location, cam.rotation_euler = (0, -5, 1), (1.5708, 0, 0)
        sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN"))
        sun.rotation_euler, sun.data.energy = (.9, 0, .4), 3
        s.collection.objects.link(sun)
        s.camera = cam
        s.render.resolution_x = s.render.resolution_y = 64
        s.render.engine, s.cycles.samples, s.cycles.seed = "CYCLES", 16, 1
        self.m.node_tree.nodes["Principled BSDF"].inputs["Metallic"].default_value = 0

    def test_an_adjustment_that_does_nothing_changes_no_pixel_and_red_makes_red(self):
        a = self.shot("a")
        ask(adjust=[{"id": "nil", "input": "Base Color", "brightness": 1.0}])
        b = self.shot("b")
        self.assertLess(max(abs(x - y) for x, y in zip(a, b)), 1e-3)
        ask(adjust=[{"id": "red", "input": "Base Color", "tint": [1, 0, 0], "amount": 1}])
        c = self.shot("c")
        self.assertLess(c[2], a[2] * .9)
        self.assertGreater(c[0] - c[2], a[0] - a[2])

    def test_options_are_rendered_and_leave_nothing(self):
        before = (nodes(self.m), sorted(x.name for x in bpy.data.materials), sorted(x.name for x in bpy.data.node_groups), bpy.context.scene.render.engine)
        r = ask("look_options", options=[{"name": "warm", "adjust": [WARM]}, {"name": "dark", "adjust": [{"id": "d", "input": "Base Color", "brightness": .1}]}], engine="cycles", samples=4, width=64, folder="lamp")
        after = (nodes(self.m), sorted(x.name for x in bpy.data.materials), sorted(x.name for x in bpy.data.node_groups), bpy.context.scene.render.engine)
        self.assertEqual(before, after)
        self.assertEqual(self.o.material_slots[0].material, self.m)
        shas = {hashlib.sha256((Path(ops.WORKSPACE) / x["image"]).read_bytes()).hexdigest() for x in r["options"]}
        self.assertEqual(len(shas), 3)
        ask(adjust=[WARM], plan=r["options"][1]["plan"])

    def test_only_where_the_artist_painted(self):
        me = self.o.data
        a = me.color_attributes.new("mask", "FLOAT_COLOR", "CORNER")
        front = {i for f in me.polygons if f.normal.y < -.9 for i in f.loop_indices}
        a.data.foreach_set("color", [v for i in range(len(me.loops)) for v in ((0, 0, 0, 1) if i in front else (1, 1, 1, 1))])
        one = self.shot("a")
        ask(adjust=[{"id": "black", "input": "Base Color", "brightness": 0, "where": {"attribute": "mask"}}])
        self.assertLess(max(abs(x - y) for x, y in zip(one, self.shot("b"))), .002)  # the camera sees the front, which is not painted
        ask(adjust=[{"id": "black", "where": {"attribute": "mask", "invert": True}}])
        self.assertLess(self.shot("c")[0], one[0] - .02)
        ask(undo=True)
        self.assertLess(max(abs(x - y) for x, y in zip(one, self.shot("d"))), .002)

    def test_crevices_edges_and_up_change_a_part_only(self):
        T.box("Shelf", (1.4, .6, .1), (0, -.5, .5))
        self.o.rotation_euler.x = .5
        bpy.context.view_layer.update()
        none = self.shot("a")[0]
        ask(adjust=[{"id": "black", "input": "Base Color", "brightness": 0}])
        full = self.shot("b")[0]
        for on in ("crevices", "edges", "up"):
            ask(adjust=[{"id": "black", "where": {"on": on, **({} if on == "up" else {"size": .3})}}])
            part = self.shot(on)[0]
            print(on, none, part, full)
            self.assertLess(part, none - .001, on)
            self.assertGreater(part, full + .001, on)


if __name__ == "__main__":
    names = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    suite = unittest.defaultTestLoader.loadTestsFromNames(names, sys.modules[__name__]) if names else unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    sys.exit(not unittest.TextTestRunner(verbosity=1).run(suite).wasSuccessful())
