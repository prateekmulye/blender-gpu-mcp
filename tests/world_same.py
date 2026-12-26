"""Blender-side proof that a style leaves nothing behind and loses nothing: a building changed to another way of building is
the one that would have been built that way, and every way back gives the whole scene again, with all that was done by hand.

"The same" is not what the tool says. tests/whole.py reads every object of the scene in full: points, faces, which face wears
which material, UVs, attributes, weights, modifiers, own properties, names, collections, settings, motion.

    "$BLENDER_PATH" -b --factory-startup --python-exit-code 1 --python tests/world_same.py -- [TestClass ...]
"""
# proof: in-blender
import random
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import whole as H
import world_styles as W
from building_faults import Body
from gpu_mcp_bridge import building_math as B
from gpu_mcp_bridge import building_parts as P
from gpu_mcp_bridge import editable_math as M
from gpu_mcp_bridge import ops
from gpu_mcp_bridge import ops_building as OB
from gpu_mcp_bridge import ops_editable as E

call, part, answer, ours = W.call, W.part, W.answer, W.ours
WAYS = list(B.CONSTRUCTIONS)
LAND = {"size": 40, "resolution": 129, "seed": 3, "ground": {"relief": 0}}
built = lambda way: {"style": {"construction": way} if way else None}


def new(**spec):
    bpy.ops.wm.read_homefile(use_empty=True)
    return answer("take", spec={**LAND, **spec})


class Case(unittest.TestCase):
    maxDiff = None

    def same(self, want, what="", **k):
        self.assertEqual(H.differs(want, H.scene(**k)), [], what)


class Built(Case):
    """A changed building against one freshly built, for every style and every way of building."""

    def test_changed_is_what_would_have_been_built(self):
        seen = set()
        for i, style in enumerate(B.STYLES):
            for way in (WAYS[i % 6], WAYS[(i + 3) % 6]):
                row = {"id": "a", "at": [0, 0], "style": style, **({"inside": "furnished"} if way == WAYS[i % 6] and style not in ("stall", "shed", "pagoda") else {})}
                with self.subTest(style=style, way=way, inside=row.get("inside")):
                    new(buildings=[row], **built(way))
                    fresh = H.scene(names=False)
                    new(buildings=[row])
                    plain = H.scene(names=False)
                    answer("take", change=built(way))
                    self.same(fresh, "changed is not built", names=False)
                    now, other = H.scene(), WAYS[(WAYS.index(way) + 1) % 6]
                    answer("take", change=built(other))
                    answer("take", undo=True)
                    self.same(now, f"undo of {other}")
                    answer("take", change=built(None))
                    self.same(plain, "the first way again", names=False)
                    seen.add((style, way))
        self.assertEqual((len({s for s, _w in seen}), len({w for _s, w in seen})), (len(B.STYLES), 6))

    def test_a_house_repainted_wrongly_is_seen(self):
        """The check itself: one face with another material of the same list is a difference."""
        new(buildings=[{"id": "a", "at": [0, 0], "style": "house"}])
        was = H.scene()
        face = part("a.base").data.polygons[0]
        face.material_index = (face.material_index + 1) % len(part("a.base").data.materials)
        self.assertEqual(H.differs(was, H.scene()), ["a.base: worn"])


    def test_the_check_sees_what_is_hard_to_see(self):
        """A key that is gone, a value in a material, and either of two copies with names of their own."""
        def seen(do):
            was = H.scene()
            do()
            return H.differs(was, H.scene())
        new(buildings=[{"id": "a", "at": [0, 0], "style": "house"}])
        o = part("a.base")
        _keyed(o)
        curve = next(c for c in E._curves(o.animation_data.action) if c.array_index == 0)
        self.assertEqual(seen(lambda: curve.keyframe_points.remove(curve.keyframe_points[-1])), ["a.base: motion"])
        m = o.data.materials[0]
        value = next(i for n in m.node_tree.nodes for i in n.inputs if i.type == "VALUE")
        self.assertIn("a.base: looks", " ".join(seen(lambda: setattr(value, "default_value", value.default_value / 2 + 0.1))))
        _copy(o)
        twins = [x for x in bpy.data.objects if x.get(E.TAG) == o[E.TAG]]
        self.assertEqual(len(twins), 2)
        twins[0].name, twins[1].name = "Original", "Copied"
        for x in twins:
            self.assertEqual(len(seen(lambda x=x: setattr(x.data.vertices[0].co, "z", 5))), 1, x.name)


def _link(c):
    bpy.context.scene.collection.objects.link(c)
    return c


def _own_collection(o, only=False):
    c = bpy.data.collections.new("Hero set")
    bpy.context.scene.collection.children.link(c)
    for old in list(o.users_collection) if only else []:
        old.objects.unlink(o)
    c.objects.link(o)


def _smooth(o):
    o.data.polygons.foreach_set("use_smooth", [True] * len(o.data.polygons))
    o.data.update()


def _keyed(o):
    o.keyframe_insert("location", frame=1)
    o.location.x += 1
    o.keyframe_insert("location", frame=9)
    bpy.context.scene.frame_set(1)


def _limit(o):
    c = o.constraints.new("LIMIT_LOCATION")
    c.use_min_x, c.min_x = True, -99


def _slot(o):
    o.material_slots[0].link = "OBJECT"
    o.material_slots[0].material = bpy.data.materials.new("Slot mine")


def _own_material(o, name="Blue wall"):
    """What Blender's "make single user" does, and then another colour: the copy has every mark of the first."""
    m = o.material_slots[0].material.copy()
    m.name, m.diffuse_color = name or m.name, (1, 0, 0, 1)
    next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED").inputs["Roughness"].default_value = 0.111
    o.data.materials[0] = m


def _copy(o, linked=False):
    c = o.copy()
    c.data = o.data if linked else o.data.copy()
    _link(c).location.x += 9


HANDS = {
    **W.HANDS,
    "own property": lambda o: o.__setitem__("note", "keep me"), "own property of the mesh": lambda o: o.data.__setitem__("note", "keep me"),
    "name": lambda o: setattr(o, "name", "My piece"), "name of the mesh": lambda o: setattr(o.data, "name", "My mesh"),
    "collection": _own_collection, "moved to a collection": lambda o: _own_collection(o, True), "driver": lambda o: setattr(o.driver_add("pass_index").driver, "expression", "frame"),
    "not rendered": lambda o: setattr(o, "hide_render", True), "not shown": lambda o: setattr(o, "hide_viewport", True), "eye": lambda o: o.hide_set(True),
    "not selectable": lambda o: setattr(o, "hide_select", True), "lock": lambda o: setattr(o, "lock_location", (True, False, False)),
    "object colour": lambda o: setattr(o, "color", (1, 0, 0, 1)), "smooth": _smooth, "pass": lambda o: setattr(o, "pass_index", 5), "no shadow": lambda o: setattr(o, "visible_shadow", False),
    "wire": lambda o: setattr(o, "display_type", "WIRE"), "child": lambda o: setattr(_link(bpy.data.objects.new("Lamp hook", None)), "parent", o),
    "parent": lambda o: setattr(o, "parent", _link(bpy.data.objects.new("Rig", None))), "uv": lambda o: setattr(o.data.uv_layers.new(name="Mine").uv[2], "vector", (0.3, 0.4)),
    "crease": lambda o: setattr(o.data.attributes.new("crease_edge", "FLOAT", "EDGE").data[3], "value", 0.8), "seam": lambda o: setattr(o.data.edges[4], "use_seam", True),
    "sharp": lambda o: setattr(o.data.edges[4], "use_edge_sharp", not o.data.edges[4].use_edge_sharp), "keyframes": _keyed, "constraint": _limit, "slot material": _slot,
    "data named as the world names its own": lambda o: [setattr(o.data.attributes.new(k, "FLOAT", "POINT").data[2], "value", 0.7) for k in ("wear", "flow", "depth", "legs")],
    "own copy of a material": _own_material, "own copy with its name": lambda o: _own_material(o, None),
    "scale": lambda o: setattr(o, "scale", (1.1, 1, 1)), "turn": lambda o: setattr(o.rotation_euler, "z", 0.1), "delta": lambda o: setattr(o, "delta_location", (0, 0, 0.2)),
    "copy": _copy, "linked copy": lambda o: _copy(o, True), "delete": lambda o: bpy.data.objects.remove(o)}
TWO = {"buildings": [{"id": "a", "at": [0, 0], "style": "house"}, {"id": "t", "at": [14, 0], "style": "temple"}], "style": {"construction": "timber_frame"}}
CASES = {"goes away": ("a.roof.tiles", built("adobe")), "another shape": ("a.front.1.wall", built("adobe")), "another colour": ("a.front.1.wall", {"buildings": [{"id": "a", "colors": {"wall": "#2050c0"}}]}),
         "other materials": ("t.front.frieze", built("hull")), "another palette": ("a.front.1.wall", {"style": {"palette": "sand"}})}


class Byhand(Case):
    """Everything an artist can do to a part, on parts that go away, change shape or change colour, and then every way back and forth."""

    def walk(self, kinds, turn):
        for i, kind in enumerate(kinds):
            for case in [list(CASES)[(i + turn) % 5]] + (["goes away"] if (i + turn) % 5 else []):
                said = "take" if i % 4 == 3 else "keep"
                ident, ask = CASES[case]
                with self.subTest(kind=kind, case=case, said=said):
                    new(**TWO)
                    HANDS[kind](part(ident))
                    bpy.context.view_layer.update()
                    before = H.scene()
                    it = part(ident) if kind != "delete" else None
                    hand = H.whole(it) if it else None
                    asked = [k for k in answer(said, change=ask)["asked"] if k.startswith(ident + ":")]
                    after = H.scene()
                    if asked and said == "keep" and case == "goes away":
                        stays = H.whole(it)
                        self.assertEqual([k for k in stays if stays[k] != hand[k]], [], "it was kept, but not as it was")
                        self.assertIn(it.name, bpy.context.scene.objects)
                    if case == "goes away" and kind not in ("delete", "copy", "linked copy"):
                        self.assertTrue(asked, "it went away and nobody was asked")
                    for way, want in (({"undo": True}, before), ({"redo": True}, after), ({"back_to": 0}, before), ({"undo": True}, after), ({"undo": True}, before)):
                        if "back_to" in way:
                            way = {"back_to": E._book(E._root("World"))["history"][0]["revision"]}
                        answer(said, **way)
                        self.same(want, way)
                    if kind == "delete":
                        answer("take", change=built("stone"))
                        answer("take", change=built("timber_frame"))
                        self.assertNotIn(ident, ours(), "what was taken away stays away")

    def test_the_first_half(self):
        self.walk(list(HANDS)[: len(HANDS) // 2], 0)

    def test_the_second_half(self):
        self.walk(list(HANDS)[len(HANDS) // 2:], 2)

    def test_a_copy_of_a_part_that_goes_away_is_never_taken_for_it(self):
        for linked in (False, True):
            new(**TWO)
            _copy(part("a.roof.tiles"), linked)
            s = [H.scene()]
            for way in ("adobe", "stone", "hull"):
                answer("keep", change=built(way))
                s.append(H.scene())
            for want in s[-2::-1]:
                answer("keep", undo=True)
                self.same(want)

    def test_a_part_you_kept_stays_as_it_is_through_two_styles_and_back(self):
        new(buildings=[{"id": "t", "at": [0, 0], "style": "temple"}])
        o = part("t.front.frieze")
        o.data.vertices[0].co.z += 0.1
        mine, s = H.whole(o)["worn"], [H.scene()]
        for way in ("stone", "hull", None):
            answer("keep", change=built(way))
            self.assertEqual(H.whole(part("t.front.frieze"))["worn"], mine, way)
            s.append(H.scene())
        for i in (2, 1, 0):
            answer("keep", undo=True)
            self.same(s[i], f"undo to {i}")
        for i in (1, 2, 3):
            answer("keep", redo=True)
            self.same(s[i], f"redo to {i}")

    def test_a_material_added_behind_the_others_takes_the_place_of_none(self):
        """Another way of building has fewer materials on the door. Going back, each face wears its own again."""
        new(buildings=[{"id": "a", "at": [0, 0], "style": "cottage"}], **built("joinery"))
        o = part("a.front.1.0.door")
        self.assertEqual(len(o.data.materials), 2)
        W.HANDS["material"](o)
        before = H.wears(o)
        rev = E._book(E._root("World"))["revision"]
        answer("keep", change={"style": {"palette": "moss"}})
        answer("keep", back_to=rev)
        answer("keep", change=built("industrial"))
        self.assertLess(len({x for x in H.wears(part("a.front.1.0.door"))}), 3)
        answer("keep", undo=True)
        self.assertEqual(H.wears(part("a.front.1.0.door")), before)

    def test_a_linked_copy_follows_again_when_both_steps_are_done_again(self):
        new(buildings=[{"id": "a", "at": [0, 0], "style": "cottage"}], **built("stone"))
        answer("take", change=built("hull"))
        _copy(part("a.roof.frame"), linked=True)
        s = [H.scene()]
        answer("keep", change={"buildings": [{"id": "a", "colors": {"wall": "#c05020", "wood": "#101010"}}]})
        s.append(H.scene())
        for want in (s[0], None):
            answer("keep", undo=True)
            if want:
                self.same(want)
        for want in s:
            answer("keep", redo=True)
            self.same(want)

    def test_what_is_added_after_going_back_is_asked_about_or_stays(self):
        """Going back brought a part of yours. What you add to it then is new, also where only a full look can tell."""
        for ident, ask in (("a.front.1.wall", built("adobe")), ("a.roof.tiles", built("adobe")), ("a.front.1.wall", {"buildings": [{"id": "a", "bay": 2.1}]})):
            for kind in [k for k in HANDS if k not in ("delete", "copy", "linked copy", "protection")]:
                with self.subTest(ident=ident, kind=kind, ask=ask):
                    new(**TWO)
                    part(ident).data.vertices[0].co.z += 0.1
                    answer("take", change=ask)
                    answer("take", back_to=E._book(E._root("World"))["history"][0]["revision"])
                    o = part(ident)
                    was = H.whole(o)
                    HANDS[kind](o)
                    bpy.context.view_layer.update()
                    with_it = H.whole(o)
                    added = {k: with_it[k] for k in with_it if with_it[k] != was.get(k)}
                    self.assertTrue(added)
                    if not [k for k in answer("keep", undo=True)["asked"] if k.startswith(ident + ":")]:
                        now = H.whole(part(ident)) if ident in ours() else {}
                        self.assertEqual({k: now.get(k) for k in added}, added, "lost without a question")

    def test_what_you_change_on_your_own_constraints_and_modifiers_is_noticed(self):
        """They were there when the part came back; another target, another input or another point of a curve is new all the same."""
        def dress(o):
            for n in ("One", "Two"):
                _link(bpy.data.objects.new(n, None))
            one = bpy.data.objects["One"]
            c = o.constraints.new("COPY_LOCATION")
            c.target, c.influence = one, 0
            o.constraints.new("ARMATURE").targets.new().target = _link(bpy.data.objects.new("Rig", bpy.data.armatures.new("Rig")))
            o.modifiers.new("Mirror", "MIRROR").mirror_object = one
            o.modifiers.new("Hook", "HOOK").falloff_type = "CURVE"
            o.modifiers.new("Bend", "SIMPLE_DEFORM").angle = 0
            o.modifiers.new("Collision", "COLLISION")
            nt = bpy.data.node_groups.new("Mine", "GeometryNodeTree")
            for way in ("INPUT", "OUTPUT"):
                nt.interface.new_socket("Geometry", in_out=way, socket_type="NodeSocketGeometry")
            nt.interface.new_socket("Much", in_out="INPUT", socket_type="NodeSocketFloat")
            nt.links.new(nt.nodes.new("NodeGroupInput").outputs[0], nt.nodes.new("NodeGroupOutput").inputs[0])
            o.modifiers.new("Nodes", "NODES").node_group = nt

        def much(o):
            m = o.modifiers["Nodes"]
            getattr(m.properties.inputs, next(i.identifier for i in m.node_group.interface.items_tree if i.name == "Much")).value = 0.5
        changes = {"target": lambda o: setattr(o.constraints[0], "target", bpy.data.objects["Two"]), "weight of a bone": lambda o: setattr(o.constraints[1].targets[0], "weight", 0.3),
                   "mirror": lambda o: setattr(o.modifiers["Mirror"], "mirror_object", bpy.data.objects["Two"]), "nodes": much,
                   "curve": lambda o: setattr(o.modifiers["Hook"].falloff_curve.curves[0].points[0], "location", (0, 0.4)), "angle": lambda o: setattr(o.modifiers["Bend"], "angle", 0.2),
                   "what bounces off it": lambda o: setattr(o.collision, "damping", 0.7), "nothing": lambda o: None}
        for kind, change in changes.items():
            with self.subTest(kind=kind):
                new(**TWO)
                dress(part("a.roof.tiles"))
                bpy.context.view_layer.update()
                answer("take", change=built("adobe"))
                answer("take", back_to=E._book(E._root("World"))["history"][0]["revision"])
                change(part("a.roof.tiles"))
                bpy.context.view_layer.update()
                asked = [k for k in answer("keep", undo=True)["asked"] if k.startswith("a.roof.tiles:")]
                self.assertEqual(bool(asked), kind != "nothing")

    def test_what_you_kept_when_a_step_was_undone_is_taken_in_again(self):
        adobe = built("adobe")
        for again in ({"redo": True}, {"change": adobe}):
            with self.subTest(again=again):
                new(buildings=[{"id": "a", "at": [0, 0], "style": "cottage"}], style={"construction": "timber_frame"})
                answer("take", change=adobe)
                HANDS["material"](part("a.roof.flat"))
                bpy.context.view_layer.update()
                before = H.scene()
                self.assertEqual(answer("keep", undo=True)["asked"], {"a.roof.flat:remove": "keep"})
                self.assertIn("World a roof flat", bpy.data.objects)
                self.assertEqual(answer("keep", **again)["asked"], {"a.roof.flat:stands": "keep"})
                self.same(before, again)

    def test_an_instance_of_a_building_shows_it_again_when_it_comes_back(self):
        new(**TWO)
        house = part("a.front.1.wall").users_collection[0]
        mine = _link(bpy.data.objects.new("My second house", None))
        mine.instance_type, mine.instance_collection = "COLLECTION", house
        said = answer("keep", change={"buildings": [{"id": "a", "remove": True}]})
        self.assertTrue(said["changed"])
        answer("keep", undo=True)
        self.assertIsNotNone(mine.instance_collection)
        self.assertIn(part("a.front.1.wall").name, mine.instance_collection.all_objects)

    def test_data_with_the_world_s_name_and_another_kind_stops_nothing(self):
        steps = {"a.front.1.wall": [{"buildings": [{"id": "a", "colors": {"wall": "#2050c0"}}]}, {"buildings": [{"id": "a", "height": 3.1}]}, built("stone"), built("industrial")],
                 "stones.0": [{"season": "winter"}, {"style": {"palette": "asphalt"}}, {"layers": [{"id": "stones", "size": 1.7}]}]}
        for ident, asks in steps.items():
            with self.subTest(ident=ident):
                new(**TWO, season="summer", layers=[{"id": "stones", "kind": "rock", "count": 12}])
                me, there = part(ident).data, set()
                for k in ("wear", "flow", "depth", "run", "cover", "shade", "wet", "moss"):
                    if k not in me.attributes:
                        there.add(k)
                        me.attributes.new(k, "FLOAT_VECTOR" if k in ("depth", "run", "wear", "wet", "moss") else "FLOAT", "POINT")
                self.assertTrue(there)
                before = H.scene()
                for ask in asks:
                    self.assertTrue(answer("keep", change=ask)["changed"], ask)
                for _ in asks:
                    answer("keep", undo=True)
                self.same(before, "undone")

    def test_your_data_in_the_place_of_a_colour_of_the_world_stays(self):
        """Its colour deleted, and data of another kind put there under the same name: that is yours, and no colour that was only deleted."""
        def mine(me, k):
            me.attributes.remove(me.attributes[k])
            me.attributes.new(k, "FLOAT_VECTOR", "POINT").data.foreach_set("vector", np.arange(len(me.vertices) * 3, dtype=np.float32))

        steps = [("a.front.1.wall", "tint", ask) for ask in ({"buildings": [{"id": "a", "colors": {"wall": "#2050c0"}}]}, {"buildings": [{"id": "a", "height": 3.1}]}, built("stone"), built("industrial"))]
        steps += [("stones.0", k, ask) for k in ("tint", "cover") for ask in ({"season": "winter"}, {"style": {"palette": "asphalt"}}, {"layers": [{"id": "stones", "size": 1.7}]})]
        for ident, k, ask in steps:
            with self.subTest(ident=ident, data=k, ask=ask):
                new(**TWO, season="summer", layers=[{"id": "stones", "kind": "rock", "count": 12}])
                mine(part(ident).data, k)
                before, had = H.scene(), H.whole(part(ident))["attribute " + k]
                self.assertTrue(answer("keep", change=ask)["changed"])
                self.assertEqual(H.whole(part(ident)).get("attribute " + k), had)
                answer("keep", undo=True)
                self.same(before, "undone")

    def test_going_back_done_again_asks_no_more_than_the_first_time(self):
        new(buildings=[{"id": "a", "at": [0, 0], "style": "cottage"}], style={"construction": "timber_frame"})
        first = E._book(E._root("World"))["revision"]
        answer("keep", change=built("industrial"))
        HANDS["material"](part("a.front.1.wall"))
        self.assertEqual(answer("keep", change=built("stone"))["asked"], {"a.front.1.wall:data": "keep"})
        self.assertEqual(answer("keep", back_to=first)["asked"], {})
        after = H.scene()
        answer("keep", undo=True)
        self.assertEqual(answer("keep", redo=True)["asked"], {})
        self.same(after, "done again")

    def test_two_roofs_in_one_place_are_asked_about(self):
        new(buildings=[{"id": "a", "at": [0, 0], "style": "cottage"}])
        part("a.roof.tiles").location.z += 0.4
        bpy.context.view_layer.update()
        answer("keep", change=built("adobe"))
        found = call("world_plan", world="World", change=built("timber_frame"))["conflicts"]
        self.assertEqual([(c["id"], c["kind"]) for c in found if c["id"].endswith(":stands")], [("a.roof.tiles:stands", "yours_stands")])


    def test_your_copy_of_a_material_stays_on_your_part_and_goes_nowhere_else(self):
        """Also when nothing else wears the first one, and the file was saved and opened in between."""
        for name in ("Blue wall", None, "AAA"):
            for said in ("keep", "take"):
                for opened in (False, True):
                    with self.subTest(name=name, said=said, opened=opened):
                        new(buildings=[{"id": "a", "at": [0, 0], "style": "house"}, {"id": "b", "at": [12, 0], "style": "cottage"}])
                        o = part("a.front.1.wall")
                        _own_material(o, name)
                        mine, look = o.data.materials[0].name, H.look(o.data.materials[0])
                        on = lambda: [i for i, x in sorted(ours().items()) if x.type == "MESH" and mine in {q.material.name for q in x.material_slots if q.material}]
                        self.assertEqual(on(), ["a.front.1.wall"])
                        s = [H.scene()]
                        got = answer(said, change=built("adobe"))
                        self.assertIn("a.front.1.wall:data", got["asked"])
                        self.assertEqual(on(), ["a.front.1.wall"] if said == "keep" else [])
                        s.append(H.scene())
                        for way, want in (("undo", s[0]), ("redo", s[1]), ("undo", s[0])):
                            if opened:
                                reopen()
                            answer(said, **{way: True})
                            self.same(want, way)
                        self.assertEqual((on(), H.look(bpy.data.materials[mine])), (["a.front.1.wall"], look))

    def test_the_materials_of_the_world_may_be_changed_and_renamed(self):
        """Work on the material itself, and not on a copy, is for all that wear it, and the world goes on using it."""
        for kind, do in (("changed", lambda m: setattr(m, "diffuse_color", (1, 0, 0, 1))), ("renamed", lambda m: setattr(m, "name", "Old stucco"))):
            with self.subTest(kind=kind):
                new(**TWO)
                m = part("a.front.1.wall").data.materials[0]
                do(m)
                s = [H.scene()]
                for ask in ({"style": {"palette": "sand"}}, built("adobe")):
                    self.assertEqual([k for k in answer("keep", change=ask)["asked"] if k.startswith("a.")], [])
                    s.append(H.scene())
                for want in s[1::-1]:
                    answer("keep", undo=True)
                    self.same(want)
                self.assertEqual(part("a.front.1.wall").data.materials[0], m)

    def test_after_a_yes_undo_asks_about_nothing_you_did_not_do(self):
        for kind in HANDS:
            for ident, ask in (("a.gable.right", built("hull")), ("a.roof.tiles", built("hull"))):
                with self.subTest(kind=kind, ident=ident):
                    new(**TWO)
                    HANDS[kind](part(ident))
                    bpy.context.view_layer.update()
                    before = H.scene()
                    answer("take", change=ask)
                    moved = [k for k in answer("keep", undo=True)["asked"] if k.startswith(ident + ":")]
                    self.assertEqual(moved, [])
                    self.same(before)

    def test_going_back_several_steps_is_the_same_as_undoing_each(self):
        for kind in ("paint", "weights", "vertex", "material", "own copy of a material"):
            for ident in ("a.roof.frame", "a.front.1.wall", "a.roof.tiles"):
                with self.subTest(kind=kind, ident=ident):
                    new(buildings=[{"id": "a", "at": [0, 0], "style": "cottage"}], style={"construction": "timber_frame"})
                    HANDS[kind](part(ident))
                    bpy.context.view_layer.update()
                    first, rev = H.scene(), E._book(E._root("World"))["revision"]
                    for style in ({"construction": "stone"}, {"palette": "sand"}, {"construction": "industrial"}, None):
                        answer("keep", change={"style": style})
                    last = H.scene()
                    answer("keep", back_to=rev)
                    self.same(first, "back_to")
                    answer("keep", undo=True)
                    self.same(last, "undo of it")

    def test_a_question_names_what_was_done(self):
        new(buildings=[{"id": "a", "at": [0, 0], "style": "cottage"}], style={"construction": "timber_frame"})
        W.HANDS["paint"](part("a.roof.frame"))
        for style in ({"construction": "stone"}, {"construction": "industrial"}, None):
            for c in call("world_plan", world="World", change={"style": style})["conflicts"]:
                self.assertNotIn("shape was changed by hand", c["say"], c["id"])
            answer("keep", change={"style": style})


def reopen():
    with tempfile.TemporaryDirectory() as d:
        f = str(Path(d, "world.blend"))
        bpy.ops.wm.save_as_mainfile(filepath=f)
        bpy.ops.wm.open_mainfile(filepath=f)


def _node(k):
    return next(n for n in bpy.context.scene.world.node_tree.nodes if n.type == k)


SKIES = {**{k: lambda k=k, v=v: setattr(_node("TEX_SKY"), k, v) for k, v in (("ozone_density", 6), ("air_density", 3), ("aerosol_density", 4), ("sun_disc", True), ("sun_intensity", 0.4), ("sun_size", 0.1), ("altitude", 900), ("sun_elevation", 1.1))},
         "own property": lambda: bpy.context.scene.world.__setitem__("note", "mine"), "strength": lambda: setattr(_node("BACKGROUND").inputs[1], "default_value", 0.9),
         "node": lambda: setattr(bpy.context.scene.world.node_tree.nodes.new("ShaderNodeRGB"), "name", "Mine"), "colour": lambda: setattr(bpy.context.scene.world, "color", (1, 0, 0)),
         "mist": lambda: setattr(bpy.context.scene.world.mist_settings, "depth", 77), "keyframes": lambda: _node("BACKGROUND").inputs[1].keyframe_insert("default_value", frame=1),
         "importance": lambda: setattr(bpy.context.scene.world.cycles, "sampling_method", "NONE"), "ramp": lambda: setattr(bpy.context.scene.world.node_tree.nodes.new("ShaderNodeValToRGB").color_ramp.elements[0], "position", 0.3)}
DAY = {"light": {"elevation": 30}, "layers": [], "buildings": []}


class Sky(Case):
    """The sky of the world, once somebody has worked on it."""

    def test_every_change_to_it_is_asked_about_and_comes_back(self):
        for kind, do in SKIES.items():
            for said in ("keep", "take"):
                for ask in ({"style": {"mood": "golden_evening"}}, {"light": {"haze": 3}}, {"light": None}):
                    with self.subTest(kind=kind, said=said, ask=ask):
                        new(**DAY)
                        do()
                        mine, s = H.scene()["the sky"], [H.scene()]
                        got = answer(said, change=ask)
                        self.assertTrue([k for k in got["asked"] if k.startswith("light.sky:")], "nobody was asked")
                        s.append(H.scene())
                        if said == "keep":
                            self.assertEqual(s[1]["the sky"], mine)
                        for way, want in (("undo", s[0]), ("redo", s[1]), ("undo", s[0]), ("redo", s[1])):
                            answer(said, **{way: True})
                            self.same(want, way)

    def test_a_sky_you_kept_outlives_everything(self):
        new(**DAY)
        SKIES["node"]()
        SKIES["own property"]()
        w = bpy.context.scene.world
        rev = E._book(E._root("World"))["revision"]
        for mood in ("golden_evening", "desert_noon", "orbit"):
            answer("keep", change={"style": {"mood": mood}})
            self.assertEqual(bpy.context.scene.world, w)
        for way in ({"undo": True}, {"undo": True}, {"redo": True}, {"back_to": rev}, {"undo": True}):
            reopen()
            answer("keep", **way)
            self.assertEqual((bpy.context.scene.world.get("note"), "Mine" in bpy.context.scene.world.node_tree.nodes), ("mine", True), way)

    def test_a_sky_changed_after_a_step_is_never_deleted(self):
        """Undo asks about it. With a yes it makes way, stays in the file, and is named."""
        new(**DAY)
        answer("take", change={"style": {"mood": "golden_evening"}})
        SKIES["node"]()
        bpy.context.scene.world["note"] = "mine"
        got = answer("take", undo=True)
        self.assertIn("light.sky:look", got["asked"])
        reopen()
        left = [w.name for w in bpy.data.worlds if w.get("note") == "mine"]
        self.assertEqual(len(left), 1)
        self.assertTrue([n for n in got["notes"] if left[0] in n], got["notes"])

    def test_nobody_is_asked_about_a_sky_nobody_touched(self):
        new(**DAY)
        for way in (*({"change": {"style": {"mood": m}}} for m in ("golden_evening", "orbit")), {"undo": True}, {"undo": True}, {"redo": True}):
            reopen()
            self.assertEqual(answer("keep", **way)["asked"], {}, way)


class Unpinned(Case):
    """A file from before a world pointed at its materials: they are told by their marks and names."""

    def old_file(self, *names):
        new(**TWO)
        m = part("a.front.1.wall").data.materials[0]
        role = m[E.TAG].partition("/mat.")[2]
        for k in [k for k in E._root("World").keys() if k.startswith("mat ")]:
            del E._root("World")[k]
        m.name = names[0]
        for n in names[1:]:
            m.copy().name = n
        answer("keep", change={"buildings": [{"id": "c", "at": [12, -8], "style": "house"}]})
        worn = {x for i, o in ours().items() if i.startswith("c.") and o.type == "MESH" for x in o.data.materials if x is not None and str(x.get(E.TAG, "")).endswith("/mat." + role)}
        self.assertEqual(len(worn), 1)
        return m, worn.pop()

    def test_a_renamed_material_goes_on_being_the_one_of_the_world(self):
        m, worn = self.old_file("Old stucco")
        self.assertEqual(worn, m)

    def test_of_two_that_may_both_be_a_copy_none_is_taken(self):
        m, worn = self.old_file("Old stucco", "New stucco")
        self.assertNotIn(worn.name, ("Old stucco", "New stucco"))


class Earlier(Case):
    """A file whose buildings were made by an earlier version, which gave other points for the same words."""

    def setUp(self):
        real = OB._made

        def older(*a, **k):
            m = real(*a, **k)
            co = np.array(m["co"], np.float32).reshape(-1, 3)
            co[:, 2] *= 1.02
            return {**m, "co": co}

        self.build(older)

    def build(self, older):
        E.MADE.clear()
        with mock.patch.object(M, "MADE_BY", 1), mock.patch.object(OB, "_made", older):
            new(buildings=[{"id": "a", "at": [0, 0], "style": "house"}])
        E.MADE.clear()
        self.first = H.scene()

    def points(self):
        return {i: H.whole(o)["points"] for i, o in ours().items()}

    def test_colours_alone_move_no_point(self):
        was = self.points()
        answer("keep", change={"style": {"palette": "moss"}})
        self.assertEqual(self.points(), was)
        self.assertTrue(H.differs(self.first, H.scene()))
        answer("keep", undo=True)
        self.same(self.first)

    def test_a_part_with_other_faces_is_made_again_and_named(self):
        """Its new colours can't be put on its old faces one by one. No other part moves."""
        frame, real = len(part("a.roof.frame").data.polygons), OB._made

        def older(kit, *a, **k):
            if sum(len(x) for x in kit.slot) == frame:  # one more piece of wood, as this version no longer makes it
                kit.box((0, 0, 9), (0.1, 0, 0), (0, 0.1, 0), (0, 0, 0.1))
            return real(kit, *a, **k)

        self.build(older)
        self.assertEqual(len(part("a.roof.frame").data.polygons), frame + 6)
        was = self.points()
        got = answer("keep", change={"style": {"palette": "moss"}})
        now = self.points()
        self.assertEqual([i for i in was if now[i] != was[i]], ["a.roof.frame"])
        self.assertIn("1 part made by an earlier version of this add-on (a.roof.frame) will be made again", " ".join(got["notes"]))
        answer("keep", undo=True)
        self.same(self.first)

    def test_a_linked_copy_comes_back_with_its_colours_and_its_tie(self):
        for steps in ([{"style": {"palette": "moss"}}], [{"buildings": [{"id": "a", "colors": {"wall": "#2050c0"}}]}], [{"style": {"palette": "moss"}}, {"style": {"palette": "sand"}}]):
            for kind in ("linked copy", "both"):
                with self.subTest(steps=len(steps), kind=kind):
                    self.setUp()
                    for ident in ("a.back.1.wall", "a.roof.frame", "a.left.1.wall"):
                        HANDS["linked copy"](part(ident))
                        if kind == "both":
                            W.HANDS["paint"](part(ident))
                    bpy.context.view_layer.update()
                    s = [H.scene()]
                    tied = lambda: {o.name: sorted(x.name for x in bpy.context.scene.objects if x.data is o.data) for o in bpy.context.scene.objects if o.type == "MESH" and o.data.users > 1}
                    ties = [tied()]
                    for ask in steps:
                        answer("keep", change=ask)
                        s.append(H.scene())
                    for want in s[-2::-1]:
                        answer("keep", undo=True)
                        self.same(want)
                    self.assertEqual(tied(), ties[0])

    def test_another_way_of_building_says_so_and_undo_gives_the_old_file_back(self):
        got = answer("keep", change=built("adobe"))
        self.assertIn("earlier version", " ".join(got["notes"]))
        after = H.scene()
        for way, want in (({"undo": True}, self.first), ({"redo": True}, after), ({"undo": True}, self.first)):
            answer("keep", **way)
            self.same(want, way)


class Inside(Case):
    """Seen from within the rooms, and with the porches and roofs that the default form does not have."""

    @staticmethod
    def hanging(b):
        """Parts of the shell that come into a room below its ceiling, and how far they hang down."""
        p, out = b.plan, {}
        for st in range(p.storeys):
            high = p.inside.ceiling(st)
            if high is None:
                continue
            z, (x0, y0, x1, y1) = p.floor + st * p.high, p.inside.inner[st]
            for i, name in enumerate(b.names):
                if name.startswith("inside") or any(x in name for x in ("door", "window", "leaf", "chimney")):
                    continue
                edges = np.array(sorted({(f[j - 1], f[j]) for n, f in enumerate(b.faces) if b.of[n] == i for j in range(len(f))}))
                t = np.linspace(0, 1, 12)[:, None, None]  # a beam can cross the room with both its ends outside
                v = (b.co[edges[:, 0]] * (1 - t) + b.co[edges[:, 1]] * t).reshape(-1, 3)
                hit = v[(v[:, 0] > x0 + 0.02) & (v[:, 0] < x1 - 0.02) & (v[:, 1] > y0 + 0.02) & (v[:, 1] < y1 - 0.02) & (v[:, 2] > z - 0.1) & (v[:, 2] < z + high - 0.04)]
                if len(hit) and hit[:, 2].min() > z + 0.5:  # what stands on the floor, as the posts of a pagoda, may be there
                    out[name, st] = round(float(z + high - hit[:, 2].min()), 2)
        return out

    def test_no_rafter_hangs_in_a_room(self):
        seen = 0
        for style in B.STYLES:
            for way in (None, *WAYS):
                try:
                    b = Body(style=style, construction=way, inside="rooms")
                except ValueError:
                    continue  # too small for rooms with walls like these, which is refused with words
                with self.subTest(style=style, way=way):
                    self.assertEqual(self.hanging(b), {})
                seen += 1
        self.assertGreater(seen, 50)

    def test_porches_and_other_roofs_are_whole(self):
        for style in ("cottage", "house"):
            for way in (None, "stone", "hull"):
                for form in ({"porch": "front", "roof": "shed"}, {"porch": "front", "roof": "flat"}, {"roof": "hip"}, {"roof": "hipgable", "inside": "rooms"}):
                    with self.subTest(style=style, way=way, **form):
                        b = Body(style=style, construction=way, **form)
                        self.assertEqual({k: v for k, v in b.through_the_roof(0.16).items() if v > 0.03 and not k.endswith(".frame")}, {}, "through the roof")
                        back = {k: v for k, v in b.inside_out(0.12).items() if v > 3 and not k[0].endswith((".tiles", ".ridge", ".frame"))}  # under an edge one sees the tiles from below
                        self.assertEqual(back, {}, "shows its back")


    def test_the_ends_of_a_porch_never_lie_in_one_plane_with_those_of_the_roof(self):
        """Two boards in one plane flicker, or render black where they cross."""
        for style in ("cottage", "house", "townhouse", "shop"):
            for way in (None, *WAYS):
                for roof in (None, "shed"):
                    p = B.Plan({**B.DEFAULTS, "id": "a", "construction": way, "palette": None, "style": style, "porch": "front", "roof": roof}, 1)
                    made = {name: np.asarray(make().done()["co"], float)[:, 0].max() for name, make, _at, _turn in P.parts(p) if name in ("roof.frame", "porch_roof.frame")}
                    if len(made) == 2:
                        with self.subTest(style=style, way=way, roof=roof):
                            self.assertGreater(abs(made["roof.frame"] - made["porch_roof.frame"]), 0.02)


class Histories(Case):
    """Steps drawn at random: work by hand, styles, colours, undo, redo and going back, each compared with the scene that stood there before."""

    def history(self, seed):
        r = random.Random(seed)
        new(buildings=[{"id": "a", "at": [0, 0], "style": "cottage"}], style={"construction": "timber_frame"})
        lost = lambda got: [k for k in got["asked"] if k.rpartition(":")[2] in ("remove", "data", "shape", "place", "paint", "stands")]
        for _step in range(7):
            did, past = r.choice(["change", "change", "change", "undo", "back"]), E._book(E._root("World"))["history"]
            if r.random() < 0.4:
                HANDS[r.choice(list(HANDS))](part(r.choice([i for i in sorted(ours()) if "." in i])))
                bpy.context.view_layer.update()
            said, before = r.choice(["keep", "keep", "take"]), H.scene()
            if did == "change":
                got = answer(said, change=r.choice([built(r.choice([*WAYS, None])), {"style": {"palette": r.choice(["moss", "asphalt", "sand", "station", None])}}, {"buildings": [{"id": "a", "colors": {"wall": r.choice(["#2050c0", "#c05020"])}}]}]))
                back, forth = {"undo": True}, {"redo": True}
            elif did == "back" and len(past) > 1:
                got, back, forth = answer(said, back_to=r.choice(past)["revision"]), {"undo": True}, {"redo": True}
            elif past:
                got, back, forth = answer(said, undo=True), {"redo": True}, {"undo": True}
            else:
                continue
            if not got["changed"]:
                self.same(before, "nothing changed")
                continue
            after = H.scene()
            for way, want in ((back, before), (forth, after)):
                answer(said, **way)
                if want is after or not (said == "take" and lost(got)):  # work that was given up does not come back with a step that never knew it
                    self.same(want, (did, said, way))

    def test_every_step_can_be_walked_back_and_forth(self):
        for seed in range(12):
            with self.subTest(seed=seed):
                self.history(seed)


if __name__ == "__main__":
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    out = unittest.main(argv=["world_same", *args], verbosity=2, exit=False)
    sys.exit(not out.result.wasSuccessful())
