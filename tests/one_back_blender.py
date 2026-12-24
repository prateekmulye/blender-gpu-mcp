"""One object goes back to what it was, and everything that came later stays.

Run with blender -b --factory-startup --python-exit-code 1 -P tests/one_back_blender.py."""
# proof: in-blender
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import bpy
import mathutils

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import ops, ops_back


def scene():
    """Every object as the module itself sees it, so a test can say that nothing else changed."""
    bpy.context.view_layer.update()
    return {o.name: ops_back._state(o) for o in bpy.context.scene.objects}


class OneBack(unittest.TestCase):
    def setUp(self):
        self.was, self.ws = ops.WORKSPACE, os.path.realpath(tempfile.mkdtemp())
        ops.WORKSPACE = self.ws
        self.addCleanup(shutil.rmtree, self.ws)
        self.addCleanup(setattr, ops, "WORKSPACE", self.was)
        os.makedirs(os.path.join(self.ws, ".bgmcp", "history"))
        self.saves = []
        ops.op_reset_scene({})
        for i, n in enumerate(("Lamp", "Table", "Cup")):
            ops.op_add_primitive({"kind": "cube", "name": n, "location": [i * 2, 0, 0.5]})
            ops.op_set_material({"name": n, "material": n + " paint", "base_color": [0.1 * i, 0.5, 0.5, 1]})
        ops.op_add_light({"kind": "point", "name": "Bulb", "energy": 40, "location": [0, 0, 3]})
        self.save()

    def save(self):
        path = os.path.join(self.ws, ".bgmcp", "history", f"{len(self.saves)}.blend")
        ops.OPS["session_save"]({"path": path})
        self.saves.append(path)

    def do(self, op, **args):
        ops.OPS[op](args)
        self.save()

    def back(self, name, **more):
        got = ops.OPS["object_back"]({"name": name, "saves": self.saves, **more})
        self.assertFalse(bpy.data.libraries, "nothing of the saved scenes stays behind")
        self.assertFalse([x for home in (bpy.data.objects, bpy.data.meshes, bpy.data.materials, bpy.data.actions) for x in home if x.library])
        return got

    def others_stay(self, name, work):
        before = scene()
        got = work()
        after = scene()
        before.pop(name), after.pop(name)
        self.assertEqual(before, after)
        return got

    def test_the_place_comes_back_and_later_work_on_others_stays(self):
        self.do("transform", name="Lamp", location=[5, 5, 5], rotation_deg=[0, 0, 40])
        self.do("transform", name="Cup", location=[9, 9, 9])
        self.do("set_material", name="Table", base_color=[1, 0, 0, 1])
        got = self.others_stay("Lamp", lambda: self.back("Lamp"))
        self.assertEqual(tuple(bpy.data.objects["Lamp"].location), (0, 0, 0.5))
        self.assertEqual(got["put_back"]["location"], [[5, 5, 5], [0, 0, 0.5]])
        self.assertEqual(tuple(bpy.data.objects["Lamp"].rotation_euler), (0, 0, 0))

    def test_later_paint_on_the_same_object_stays_when_only_its_place_goes_back(self):
        self.do("transform", name="Lamp", location=[5, 5, 5])
        self.do("set_material", name="Lamp", base_color=[1, 0, 0, 1])
        self.back("Lamp", what="place")
        o = bpy.data.objects["Lamp"]
        self.assertEqual(tuple(o.location), (0, 0, 0.5))
        self.assertEqual(tuple(o.active_material.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value), (1, 0, 0, 1))

    def test_a_hand_edit_since_then_is_kept_and_named(self):
        self.do("transform", name="Lamp", location=[5, 5, 5], scale=[2, 2, 2])
        bpy.data.objects["Lamp"].location = (7, 7, 7)  # by hand, in no save
        got = self.back("Lamp")
        self.assertEqual((got["changed_since"], list(got["put_back"])), (["location"], ["scale"]))
        self.assertEqual(tuple(bpy.data.objects["Lamp"].location), (7, 7, 7))

    def test_hand_work_in_a_save_of_its_own_is_never_taken_back(self):
        self.do("transform", name="Lamp", location=[5, 5, 5], scale=[2, 2, 2])
        bpy.data.objects["Lamp"].location = (7, 7, 7)
        self.save()
        got = self.back("Lamp", by_hand=[1])  # between the second and the third save
        self.assertEqual((got["changed_since"], list(got["put_back"])), (["location"], ["scale"]))
        self.assertEqual(tuple(bpy.data.objects["Lamp"].location), (7, 7, 7))
        was = scene()
        with self.assertRaisesRegex(ops.OpError, "cannot be told apart"):
            self.back("Lamp", mixed=[1])
        self.assertEqual(scene(), was)

    def test_a_new_material_mixed_further_by_hand_is_not_taken_off(self):
        """Off the object it would have no user, and Blender drops such a material from the next file."""
        lamp = bpy.data.objects["Lamp"]
        self.do("set_material", name="Lamp", material="New", base_color=[1, 0, 0, 1])
        color = bpy.data.materials["New"].node_tree.nodes["Principled BSDF"].inputs["Base Color"]
        color.default_value = (0.1, 0.2, 0.9, 1)
        self.save()
        got = self.back("Lamp", by_hand=[len(self.saves) - 2])
        self.assertEqual((got["put_back"], got["changed_since"], lamp.active_material.name), ({}, ["material New"], "New"))
        # The same when the change before it also gave the lamp another shape, whose mesh brings its own slots.
        ops.op_set_material({"name": "Lamp", "material": "Newer", "base_color": [1, 0, 0, 1]})
        lamp.data.vertices[0].co.x -= 1
        self.save()
        bpy.data.materials["Newer"].node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.1, 0.2, 0.9, 1)
        got = self.back("Lamp")
        self.assertEqual((list(got["put_back"]), got["changed_since"], lamp.active_material.name), (["mesh"], ["material Newer"], "Newer"))

    def test_a_join_is_not_half_undone(self):
        self.do("join", names=["Lamp", "Cup"])
        was = scene()
        with self.assertRaises(ops.OpError) as told:
            self.back("Lamp")
        self.assertIn("Cup disappeared in the same change", str(told.exception))
        self.assertEqual(scene(), was)

    def test_a_parent_that_is_gone_is_not_reported_as_put_back(self):
        lamp, table = bpy.data.objects["Lamp"], bpy.data.objects["Table"]
        lamp.parent, lamp.matrix_parent_inverse = table, table.matrix_world.inverted()
        self.save()
        self.do("delete", name="Table")
        got = self.back("Lamp")
        self.assertEqual((got["put_back"], got["not_put_back"]), ({}, {"parent": "Table is no longer in the scene"}))

    def test_it_says_what_did_change_when_the_named_part_did_not(self):
        self.do("add_modifier", name="Lamp", kind="bevel")
        with self.assertRaisesRegex(ops.OpError, "no earlier look .* Its last change was to its modifiers"):
            self.back("Lamp", what="look")

    def test_paint_light_shape_modifiers_and_motion_come_back(self):
        first = scene()
        def paint(): ops.op_set_material({"name": "Lamp", "base_color": [1, 0, 0, 1], "roughness": 0.9})
        def other(): ops.op_set_material({"name": "Lamp", "material": "New", "base_color": [0, 0, 1, 1]})
        def light(): ops.op_add_light({"name": "Bulb", "energy": 400, "color": [1, 0, 0]})
        def shape(): bpy.data.objects["Lamp"].data.vertices[0].co.x -= 1
        def bevel(): bpy.data.objects["Lamp"].modifiers.new("Bevel", "BEVEL").width = 0.2
        def hide(): bpy.data.objects["Lamp"].hide_render = True
        def move():
            for f in (1, 20):
                ops.OPS["keyframe"]({"name": "Lamp", "frame": f, "location": [f, 0, 0]})
        def parent(): bpy.data.objects["Lamp"].parent = bpy.data.objects["Table"]
        for change in (paint, other, light, shape, bevel, hide, move, parent):
            with self.subTest(change.__name__):
                change()
                self.save()
                self.assertNotEqual(scene(), first)
                name = "Bulb" if change is light else "Lamp"
                got = self.back(name)
                self.assertNotIn("not_put_back", got)
                if change is move:  # the place it had in the frame is no longer held by keys
                    bpy.data.objects["Lamp"].location = (0, 0, 0.5)
                self.assertEqual(scene(), first)
                self.save()

    def test_removed_things_and_changed_keys_come_back(self):
        lamp = bpy.data.objects["Lamp"]
        lamp.modifiers.new("Bevel", "BEVEL").width = 0.2
        lamp.modifiers.new("Copy", "MIRROR").mirror_object = bpy.data.objects["Table"]
        for f in (1, 20):
            ops.OPS["keyframe"]({"name": "Lamp", "frame": f, "rotation_deg": [f, 0, 0]})
        self.save()
        was = ops_back._state(lamp)
        for m in list(lamp.modifiers):
            lamp.modifiers.remove(m)
        ops.OPS["keyframe"]({"name": "Lamp", "frame": 10, "rotation_deg": [80, 0, 0]})
        self.save()
        self.assertNotIn("not_put_back", self.back("Lamp"))
        self.assertEqual([m.name for m in lamp.modifiers], ["Bevel", "Copy"])
        self.assertIs(lamp.modifiers["Copy"].mirror_object, bpy.data.objects["Table"])
        self.assertEqual(ops_back._state(lamp)["motion", "keys"], was["motion", "keys"])

    def test_a_modifier_whose_partner_is_gone_leaves_the_stack_as_it_is(self):
        lamp = bpy.data.objects["Lamp"]
        lamp.modifiers.new("Copy", "MIRROR").mirror_object = bpy.data.objects["Table"]
        self.save()
        lamp.modifiers.remove(lamp.modifiers[0])
        lamp.modifiers.new("Bevel", "BEVEL")
        self.save()
        bpy.data.objects.remove(bpy.data.objects["Table"])
        self.assertIn("Table is no longer in the scene", self.back("Lamp")["not_put_back"]["modifiers"])
        self.assertEqual([m.name for m in lamp.modifiers], ["Bevel"])

    def test_shared_paint_is_left_and_the_reply_says_why(self):
        ops.op_set_material({"name": "Cup", "material": "Lamp paint"})
        self.save()
        ops.op_set_material({"name": "Lamp", "material": "Lamp paint", "base_color": [1, 0, 0, 1]})
        self.save()
        got = self.others_stay("Lamp", lambda: self.back("Lamp"))
        self.assertIn("Cup uses that material too", got["not_put_back"]["material Lamp paint"])

    def test_a_shared_mesh_changes_only_for_the_one_that_was_asked(self):
        bpy.data.objects["Cup"].data = bpy.data.objects["Lamp"].data
        self.save()
        bpy.data.objects["Lamp"].data.vertices[0].co.x -= 1
        self.save()
        self.others_stay("Lamp", lambda: self.back("Lamp"))

    def test_no_earlier_state_changes_nothing(self):
        for name in ("Table", "New"):
            if name == "New":
                self.do("add_primitive", kind="cube", name="New")
            was = scene()
            with self.assertRaisesRegex(ops.OpError, "Nothing was changed"):
                self.back(name)
            self.assertEqual(scene(), was)

    def test_it_works_when_a_kept_save_is_the_open_file(self):
        self.do("transform", name="Lamp", location=[5, 5, 5])
        ops.OPS["session_load"]({"path": self.saves[-1]})
        self.back("Lamp")
        self.assertEqual(tuple(bpy.data.objects["Lamp"].location), (0, 0, 0.5))
        self.assertEqual(sorted(os.listdir(os.path.join(self.ws, ".bgmcp", "history"))), ["0.blend", "1.blend"])


if __name__ == "__main__":
    unittest.main(argv=["one_back"], verbosity=2)
