"""Blender-side proof for the Assistant tab: the artist says yes, no, or yes without one part, inside Blender.

The buttons are Blender operators, pressed here with bpy.ops as a mouse click would. What the scene holds is
measured from the scene, never from what a button says.

    "$BLENDER_PATH" -b --factory-startup --python-exit-code 1 --python tests/answers.py -- [TestClass ...]
"""
# proof: in-blender
import sys
import tempfile
import unittest
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import answers as A
from gpu_mcp_bridge import bridge, hands, ops
from gpu_mcp_bridge import ops_editable as E

TMP = tempfile.TemporaryDirectory()
ops.WORKSPACE = str(Path(TMP.name).resolve())
A.register()

SPEC = {"seed": 7, "size": 40, "resolution": 129, "ground": {"relief": 2.0, "feature_size": 30},
        "streams": [{"id": "brook", "points": [[2, 20], [0, 6], [-2, -20]], "width": 2.5, "depth": 0.6, "bank": 2.5}],
        "bridges": [{"id": "bridge", "from": [-5, 8], "to": [6, 8], "width": 1.6}],
        "layers": [{"id": "stones", "kind": "rock", "density": 0.1, "spacing": 0.9}]}
WIDER = {"bridges": [{"id": "bridge", "width": 2.4}]}
BOTH = {"bridges": [{"id": "bridge", "width": 2.4}], "layers": [{"id": "stones", "density": 0.2}]}


def ask(op, **args):
    """A request of the assistant, as the open window serves it."""
    req = {"id": 1, "op": op, "args": args}
    why = hands.begin(req)
    reply = {"id": 1, "ok": False, "error": why} if why else bridge.handle(req)
    hands.end(req, reply)
    A.heard(req, reply)
    return reply


def do(op, **args):
    r = ask(op, **args)
    assert r["ok"], r
    return r["result"]


def press(name, **args):
    """The words Blender shows, and whether the button did it."""
    try:
        done = getattr(bpy.ops.bgmcp, name)(**args) == {"FINISHED"}
    except RuntimeError as e:  # Blender turns an operator's error report into this
        return False, str(e)
    return done, A.said()


def width():
    """Across the bridge, from its own points."""
    o = E.entity("Vale", "bridge.deck")
    ys = [v.co.y for v in o.data.vertices]
    return max(ys) - min(ys)


def stones():
    return len(E.entity("Vale", "stones").data.vertices)


def state():
    s = bpy.context.scene
    return ([(o.name, tuple(o.location), o.select_get()) for o in s.objects], bpy.context.view_layer.objects.active, s.frame_current, len(bpy.data.objects))


class Base(unittest.TestCase):
    def setUp(self):
        hands.stop()
        bpy.ops.wm.read_factory_settings(use_empty=True)
        hands.start(True)
        A.clear()
        do("world_apply", world="Vale", spec=SPEC)
        A.clear()


class Yes(Base):
    def test_a_proposal_waits_and_yes_makes_it(self):
        was, before = width(), state()
        plan = do("world_plan", world="Vale", change=WIDER)["plan"]
        self.assertTrue(A.waiting())
        self.assertEqual(state(), before)
        ok, words = press("yes")
        self.assertTrue(ok, words)
        self.assertGreater(width(), was + 0.6)
        self.assertIsNone(A.waiting())
        # The assistant hears it once, and its own copy of the same step does nothing twice.
        r = ask("world_apply", world="Vale", change=WIDER, plan=plan)
        self.assertTrue(r["result"].get("already_applied"), r)
        self.assertIn("said yes", r["hands"])
        self.assertNotIn("hands", ask("world_state", world="Vale"))

    def test_the_panel_says_what_will_change_in_plain_words(self):
        do("world_plan", world="Vale", change=BOTH)
        text = "\n".join(A.lines())
        self.assertIn("bridge", text)
        self.assertRegex(text, r"stones: \d+ new")
        self.assertRegex(text, r"triangles")
        self.assertIn("Vale", text)

    def test_yes_keeps_selection_and_active_object(self):
        o = E.entity("Vale", "stones")
        for q in bpy.context.selected_objects:
            q.select_set(False)
        o.select_set(True)
        bpy.context.view_layer.objects.active = o
        do("world_plan", world="Vale", change=WIDER)
        self.assertTrue(press("yes")[0])
        self.assertEqual([q.name for q in bpy.context.selected_objects], [o.name])
        self.assertEqual(bpy.context.view_layer.objects.active, o)

    def test_no_changes_nothing_and_is_told(self):
        do("world_plan", world="Vale", change=WIDER)
        before = state()
        self.assertTrue(press("no")[0])
        self.assertIsNone(A.waiting())
        self.assertEqual(state(), before)
        self.assertIn("said no", ask("world_state", world="Vale")["hands"])

    def test_one_part_can_be_left_out(self):
        was, many = width(), stones()
        do("world_plan", world="Vale", change=BOTH)
        self.assertEqual(A.items(), ["bridge", "stones"])
        ok, words = press("leave_out", part="bridge")
        self.assertTrue(ok, words)
        self.assertEqual((width(), stones()), (was, many))
        self.assertTrue(press("yes")[0])
        self.assertAlmostEqual(width(), was, 4)
        self.assertGreater(stones(), many)
        r = ask("world_state", world="Vale")
        self.assertRegex(r["hands"], "said yes.*without bridge")

    def test_a_part_left_out_can_be_taken_in_again(self):
        was = width()
        do("world_plan", world="Vale", change=BOTH)
        press("leave_out", part="bridge")
        self.assertTrue(press("leave_out", part="bridge", back=True)[0])
        press("yes")
        self.assertGreater(width(), was + 0.6)

    def test_leaving_out_the_last_part_is_a_no(self):
        do("world_plan", world="Vale", change=WIDER)
        press("leave_out", part="bridge")
        self.assertIsNone(A.waiting())

    def test_what_the_assistant_left_out_stays_out(self):
        was, wide = width(), {"streams": [{"id": "brook", "width": 3.5}]}
        many = stones()
        do("world_plan", world="Vale", change={**BOTH, **wide}, without=["bridge"])
        self.assertEqual(A.waiting()["out"], ["bridge"])
        self.assertTrue(press("leave_out", part="brook")[0], A.said())
        self.assertTrue(press("yes")[0], A.said())
        self.assertAlmostEqual(width(), was, 4)
        self.assertGreater(stones(), many)

    def test_a_change_that_is_no_part_stays_when_every_part_is_left_out(self):
        was = width()
        do("world_plan", world="Vale", change={**WIDER, "ground": {"relief": 3.0, "feature_size": 30}})
        press("leave_out", part="bridge")
        self.assertTrue(A.waiting(), A.said())
        self.assertTrue(press("yes")[0], A.said())
        self.assertAlmostEqual(width(), was, 4)
        self.assertEqual(do("world_state", world="Vale")["description"]["ground"]["relief"], 3.0)


class Stale(Base):
    def test_a_scene_that_changed_since_asks_again(self):
        do("world_plan", world="Vale", change=WIDER)
        o = E.entity("Vale", "bridge.deck")
        o.location.z += 0.5
        bpy.context.view_layer.update()
        was = width()
        ok, words = press("yes")
        self.assertFalse(ok)
        self.assertIn("changed since", words)
        self.assertEqual(width(), was)
        self.assertTrue(A.waiting())  # and what it would do now is there to look at

    def test_another_file_takes_the_proposal_away(self):
        do("world_plan", world="Vale", change=WIDER)
        path = str(Path(ops.WORKSPACE) / "other.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path, copy=True)
        bpy.ops.wm.open_mainfile(filepath=path)
        self.assertIsNone(A.waiting())
        ok, words = press("yes")
        self.assertFalse(ok)

    def test_an_applied_plan_is_not_offered_any_more(self):
        plan = do("world_plan", world="Vale", change=WIDER)["plan"]
        do("world_apply", world="Vale", change=WIDER, plan=plan)
        self.assertIsNone(A.waiting())

    def test_a_plan_without_a_change_is_not_offered(self):
        do("world_plan", world="Vale", change={"bridges": [{"id": "bridge", "width": 1.6}]})
        self.assertIsNone(A.waiting())

    def test_an_open_shape_is_left_open(self):
        do("world_plan", world="Vale", change=WIDER)
        o = E.entity("Vale", "stones")
        bpy.context.view_layer.objects.active = o
        bpy.ops.object.mode_set(mode="EDIT")
        ok, words = press("yes")
        self.assertFalse(ok)
        self.assertEqual(o.mode, "EDIT")
        self.assertIn("Tab", words)
        self.assertTrue(A.waiting())
        bpy.ops.object.mode_set(mode="OBJECT")


class Questions(Base):
    def edited(self):
        o = E.entity("Vale", "bridge.deck")
        for v in o.data.vertices:
            if v.co.z > max(q.co.z for q in o.data.vertices) - 0.05:
                v.co.z += 0.4
        o.data.update()
        return o

    def test_a_question_is_answered_with_a_button(self):
        o = self.edited()
        top = max(v.co.z for v in o.data.vertices)
        p = do("world_plan", world="Vale", change=WIDER)
        self.assertEqual([c["id"] for c in p["conflicts"]], [c["id"] for c in A.waiting()["result"]["conflicts"]])
        ok, words = press("yes")
        self.assertFalse(ok)
        self.assertIn("question", words)
        self.assertAlmostEqual(max(v.co.z for v in o.data.vertices), top, 5)
        self.assertTrue(press("answer", question=p["conflicts"][0]["id"], choice="take")[0])
        self.assertEqual(A.waiting()["result"]["conflicts"], [])
        self.assertTrue(press("yes")[0])
        self.assertLess(max(v.co.z for v in E.entity("Vale", "bridge.deck").data.vertices), top - 0.2)
        self.assertIn("take", ask("world_state", world="Vale")["hands"])

    def test_keep_keeps_the_hand_work(self):
        o = self.edited()
        was = [tuple(v.co) for v in o.data.vertices]
        p = do("world_plan", world="Vale", change=BOTH)
        press("answer", question=p["conflicts"][0]["id"], choice="keep")
        self.assertTrue(press("yes")[0], A.said())
        self.assertEqual([tuple(v.co) for v in E.entity("Vale", "bridge.deck").data.vertices], was)


class Back(Base):
    def test_take_back_undoes_only_that_change(self):
        was = width()
        do("world_plan", world="Vale", change=WIDER)
        press("yes")
        lamp = bpy.data.objects.new("My lamp", bpy.data.lights.new("My lamp", "POINT"))
        bpy.context.scene.collection.objects.link(lamp)
        self.assertIn("bridge", A.last())
        ok, words = press("take_back")
        self.assertTrue(ok, words)
        self.assertAlmostEqual(width(), was, 4)
        self.assertIn("My lamp", bpy.data.objects)
        self.assertIn("took back", ask("world_state", world="Vale")["hands"])
        self.assertTrue(press("make_again")[0])
        self.assertGreater(width(), was + 0.6)

    def test_what_the_assistant_applied_can_be_taken_back_too(self):
        was = width()
        do("world_apply", world="Vale", change=WIDER)
        self.assertTrue(press("take_back")[0])
        self.assertAlmostEqual(width(), was, 4)

    def test_hand_work_on_it_brings_a_question_first(self):
        do("world_apply", world="Vale", change=WIDER)
        o = E.entity("Vale", "bridge.deck")
        for v in o.data.vertices:
            v.co.z += 0.3 * (v.co.x > 0)
        o.data.update()
        was = [tuple(v.co) for v in o.data.vertices]
        press("take_back")
        self.assertEqual([tuple(v.co) for v in E.entity("Vale", "bridge.deck").data.vertices], was)
        self.assertTrue(A.waiting()["result"]["conflicts"])


    def test_it_never_takes_back_another_change_than_the_one_it_names(self):
        do("world_apply", world="Vale", change=WIDER)
        E.op_world_apply({"world": "Vale", "change": {"layers": [{"id": "stones", "density": 0.2}]}})  # not through the bridge
        many = stones()
        ok, words = press("take_back")
        self.assertFalse(ok)
        self.assertIn("is not the last change any more", words)
        self.assertEqual(stones(), many)
        self.assertEqual(A.last(), "")


class Mine(Base):
    def pick(self, part):
        o = E.entity("Vale", part)
        bpy.context.view_layer.objects.active = o
        return o

    def test_leave_this_to_me_protects_and_can_be_given_back(self):
        self.pick("bridge.deck")
        self.assertEqual(A.whose()[:2], ("Vale", "bridge.deck"))
        self.assertTrue(press("mine", action="protect")[0])
        self.assertTrue(do("world_plan", world="Vale", change=WIDER)["conflicts"])
        self.assertTrue(press("mine", action="release")[0])
        self.assertFalse(do("world_plan", world="Vale", change=WIDER)["conflicts"])

    def test_adopt_takes_it_out_of_the_world(self):
        o = self.pick("bridge.deck")
        name = o.name
        self.assertTrue(press("mine", action="detach")[0])
        self.assertIsNone(A.whose())
        self.assertIn(name, bpy.data.objects)

    def copy(self):
        first = self.pick("bridge.deck")
        o = first.copy()
        o.data = first.data.copy()
        bpy.context.scene.collection.objects.link(o)
        o.location.x += 9
        bpy.context.view_layer.objects.active = o
        return first, o

    def test_a_copy_is_made_theirs_and_the_first_stays_in_the_world(self):
        first, o = self.copy()
        ok, words = press("mine", action="detach")
        self.assertTrue(ok, words)
        self.assertNotIn(E.TAG, o)
        self.assertEqual(E.entity("Vale", "bridge.deck"), first)

    def test_a_copy_does_not_change_who_the_first_belongs_to(self):
        first, o = self.copy()
        ok, words = press("mine", action="protect")
        self.assertFalse(ok)
        self.assertIn("copy", words)
        bpy.context.view_layer.objects.active = first
        self.assertFalse(A.whose()[2])

    def test_an_object_of_their_own_has_no_buttons(self):
        me = bpy.data.objects.new("Own", None)
        bpy.context.scene.collection.objects.link(me)
        bpy.context.view_layer.objects.active = me
        self.assertIsNone(A.whose())


class Others(Base):
    """The same tab for a change of a material and for an exact edit."""

    def test_a_material_change(self):
        o = E.entity("Vale", "bridge.deck")
        look = do("look_plan", object=o.name)
        inputs = next(iter(look["inputs"].values()))
        socket = next(k for k, v in inputs.items() if isinstance(v, float) and v > 0)
        do("look_plan", object=o.name, adjust=[{"id": "wetter", "input": socket, "times": 0.5}])
        self.assertTrue(A.waiting(), socket)
        self.assertIn(o.name, "\n".join(A.lines()))
        q, = A.waiting()["result"]["conflicts"]  # the posts of the bridge have this material too
        self.assertTrue(press("answer", question=q["id"], choice=q["choices"][0])[0])
        self.assertTrue(press("yes")[0], A.said())
        self.assertIn("wetter", str(do("look_plan", object=o.name)["adjustments"]))
        self.assertTrue(press("take_back")[0], A.said())
        self.assertIn("had not seen it", ask("look_plan", object=o.name)["error"])  # told once, then it goes on
        self.assertNotIn("wetter", str(do("look_plan", object=o.name)["adjustments"]))

    def own(self):
        """A material change on an object that then has its own copy of the material, and the name it had."""
        o = E.entity("Vale", "bridge.deck")
        name = o.active_material.name
        inputs = next(iter(do("look_plan", object=o.name)["inputs"].values()))
        socket = next(k for k, v in inputs.items() if isinstance(v, float) and v > 0)
        q, = do("look_plan", object=o.name, material=name, adjust=[{"id": "wetter", "input": socket, "times": 0.5}])["conflicts"]
        self.assertTrue(press("answer", question=q["id"], choice="own")[0], (A.said(), q))
        self.assertTrue(press("yes")[0], A.said())
        self.assertNotEqual(o.active_material.name, name)
        return o, name

    def test_a_change_that_gave_an_object_its_own_material_can_be_taken_back(self):
        o, name = self.own()
        ok, words = press("take_back")
        self.assertTrue(ok, words)
        self.assertEqual(o.active_material.name, name)

    def test_take_back_never_reaches_into_another_material(self):
        o = E.entity("Vale", "bridge.deck")
        inputs = next(iter(do("look_plan", object=o.name)["inputs"].values()))
        socket = next(k for k, v in inputs.items() if isinstance(v, float) and v > 0)
        change = [{"id": "wetter", "input": socket, "times": 0.5}]
        mats = []
        for name in ("Oak", "Pine"):
            m = o.active_material.copy()
            m.name = name
            mats.append(m)
        for m in reversed(mats):  # Oak last, so the button is about Oak
            o.active_material = m
            ask("list_objects")
            ask("look_plan", object=o.name)  # it hears of the hand work once
            do("look_apply", object=o.name, adjust=change, plan=do("look_plan", object=o.name, adjust=change)["plan"])
        o.active_material = mats[1]
        ok, words = press("take_back")
        self.assertFalse(ok, words)
        o.active_material = mats[1]
        self.assertIn("wetter", str(E.ops.OPS["look_plan"]({"object": o.name})["adjustments"]))

    def test_an_exact_edit(self):
        bpy.ops.mesh.primitive_cube_add(location=(0, 0, 9))
        o = bpy.context.object
        o.name = "Box"
        o.data.name = "Box"
        hands.stop()
        hands.start(True)
        was = o.data.vertices[3].co.copy()
        ask("list_objects")
        do("exact_plan", id="tip", target="objects/Box/data/vertices/3", move={"by": [0, 0, 0.25], "unit": "m"})
        self.assertTrue(press("yes")[0], A.said())
        self.assertAlmostEqual((o.data.vertices[3].co - was).length, 0.25, 5)
        self.assertTrue(press("take_back")[0], A.said())
        self.assertAlmostEqual((o.data.vertices[3].co - was).length, 0, 5)


if __name__ == "__main__":
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    unittest.main(argv=["answers", *argv], verbosity=2)
