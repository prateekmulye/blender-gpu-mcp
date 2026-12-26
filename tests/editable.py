"""Blender-side proof for the editable toolset: a world is rebuilt around what an
artist did to it. Everything is measured from the scene itself with this file's
own fingerprint, never from the tool's reply.

    "$BLENDER_PATH" -b --factory-startup --python-exit-code 1 --python tests/editable.py -- [TestClass ...]
"""
# proof: in-blender
import copy
import hashlib
import itertools
import math
import sys
import tempfile
import unittest
from pathlib import Path

import bmesh
import bpy
import mathutils
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import ops
from gpu_mcp_bridge import ops_editable as E
from gpu_mcp_bridge import editable_math as M

TMP = tempfile.TemporaryDirectory()
ops.WORKSPACE = str(Path(TMP.name).resolve())

SPEC = {
    "seed": 7, "size": 48, "resolution": 129,
    "ground": {"relief": 3.0, "feature_size": 30},
    "streams": [{"id": "brook", "points": [[2, 24], [0, 8], [1, -6], [-2, -24]], "width": 3.0, "depth": 0.7, "bank": 2.5}],
    "bridges": [{"id": "bridge", "from": [-4.5, 13], "to": [6.0, 13], "width": 1.6}],
    "layers": [{"id": "flowers", "kind": "flower", "density": 0.5, "spacing": 0.5, "shore": [0.3, 9]},
               {"id": "stones", "kind": "rock", "density": 0.12, "spacing": 0.9, "shore": [-0.5, 1.5]}],
}


# ------------------------------------------------ this file's own measurements

def nums(prop, key, n, kind=np.float32):
    a = np.empty(n, dtype=kind)
    prop.foreach_get(key, a)
    return a


def coords(o):
    return nums(o.data.vertices, "co", len(o.data.vertices) * 3).reshape(-1, 3)


def sha(*parts):
    h = hashlib.sha256()
    for p in parts:
        h.update(p.tobytes() if isinstance(p, np.ndarray) else repr(p).encode())
    return h.hexdigest()


def shader(mat):
    if mat is None or mat.node_tree is None:
        return None
    rows = []
    for n in mat.node_tree.nodes:
        rows.append((n.name, n.bl_idname, [tuple(s.default_value) if hasattr(s.default_value, "__len__") and not isinstance(s.default_value, str)
                                           else str(s.default_value) for s in n.inputs if hasattr(s, "default_value")]))
    return rows, sorted((k.from_node.name, k.from_socket.identifier, k.to_node.name, k.to_socket.identifier) for k in mat.node_tree.links)


def curves(o):
    a = o.animation_data and o.animation_data.action
    if not a:
        return None
    out = []
    for layer in a.layers:
        for strip in layer.strips:
            for bag in strip.channelbags:
                for f in bag.fcurves:
                    out.append((f.data_path, f.array_index, [(tuple(k.co), k.interpolation) for k in f.keyframe_points]))
    return out


def prints():
    """name -> fingerprint of everything an artist could care about."""
    bpy.context.view_layer.update()
    out = {}
    for o in bpy.data.objects:
        row = [np.array(o.matrix_world, dtype=np.float32), o.parent and o.parent.name, curves(o), [s.material and s.material.name for s in o.material_slots]]
        if o.type == "MESH":
            row.append(coords(o))
            for a in o.data.attributes:
                if a.name in ("mine_z", "mine_lo"):  # the tool's own note of how far a point was sculpted, not something to see
                    continue
                key = {"FLOAT_VECTOR": "vector", "FLOAT_COLOR": "color", "BYTE_COLOR": "color", "FLOAT2": "vector"}.get(a.data_type, "value")
                size = {"vector": 3 if a.data_type == "FLOAT_VECTOR" else 2, "color": 4}.get(key, 4 if a.data_type == "QUATERNION" else 1)
                if a.data_type in ("FLOAT", "INT", "FLOAT_VECTOR", "FLOAT_COLOR", "BYTE_COLOR", "FLOAT2", "QUATERNION"):
                    row += [a.name, nums(a.data, key, len(a.data) * size, np.int32 if a.data_type == "INT" else np.float32)]
        out["object " + o.name] = sha(*row)
    for m in bpy.data.materials:
        out["material " + m.name] = sha(shader(m))
    return out


def counts():
    """How much is in the file, less the meshes a world holds on to so that undo can give them back."""
    shown = {o.data for o in bpy.data.objects}
    kept = sum(m.users > 0 and m not in shown for m in bpy.data.meshes)
    n = {k: sum(x.name != "Render Result" for x in getattr(bpy.data, k)) for k in ("objects", "meshes", "materials", "node_groups", "collections", "curves", "actions", "worlds", "lights", "images")}
    return {**n, "meshes": n["meshes"] - kept}


def ground_under(world, x, y):
    o = E.entity(world, "ground")
    n = int(o["bgmcp_terrain"]["resolution"])
    z = coords(o)[:, 2].reshape(n, n)
    size = float(o["bgmcp_terrain"]["size"])
    u = (np.asarray(x, float) - o.location.x + size / 2) / size * (n - 1)
    v = (np.asarray(y, float) - o.location.y + size / 2) / size * (n - 1)
    i, j = np.clip(u.astype(int), 0, n - 2), np.clip(v.astype(int), 0, n - 2)
    fu, fv = u - i, v - j
    return (z[j, i] * (1 - fu) + z[j, i + 1] * fu) * (1 - fv) + (z[j + 1, i] * (1 - fu) + z[j + 1, i + 1] * fu) * fv


def box(name, size, at):
    bpy.ops.mesh.primitive_cube_add(size=1, location=at)
    o = bpy.context.object
    o.name = name
    o.scale = size
    bpy.context.view_layer.update()
    return o


def artist_bridge(world="Vale", y=-6.0, half=3.6):
    """What an artist might model by hand: one mesh, two footings on the banks and a deck between."""
    za, zb = (float(ground_under(world, x, y)) for x in (1 - half, 1 + half))
    deck = max(za, zb) + 1.0
    v, f = [], []
    for (x0, x1, z0, z1) in ((1 - half - .3, 1 - half + .3, za - .05, deck), (1 + half - .3, 1 + half + .3, zb - .05, deck), (1 - half - .6, 1 + half + .6, deck, deck + .15)):
        k = len(v)
        v += [(x, yy, z) for z in (z0, z1) for x, yy in ((x0, y - .6), (x1, y - .6), (x1, y + .6), (x0, y + .6))]
        f += [(k + 3, k + 2, k + 1, k), (k + 4, k + 5, k + 6, k + 7)] + [(k + i, k + (i + 1) % 4, k + 4 + (i + 1) % 4, k + 4 + i) for i in range(4)]
    me = bpy.data.meshes.new("Old Bridge")
    me.from_pydata(v, [], f)
    o = bpy.data.objects.new("Old Bridge", me)
    m = bpy.data.materials.new("Painted Beam")
    o.data.materials.append(m)
    bpy.context.scene.collection.objects.link(o)
    bpy.context.view_layer.update()
    return o


def plan(**a):
    return E.op_world_plan({"world": "Vale", **a})


def apply(**a):
    """Plan, then apply exactly that plan."""
    p = plan(**a)
    return E.op_world_apply({"world": "Vale", "plan": p["plan"], **a})


class Base(unittest.TestCase):
    spec = SPEC

    def setUp(self):
        bpy.ops.wm.read_homefile(use_empty=True)
        if self.spec:
            apply(spec=copy.deepcopy(self.spec))

    def refused(self, text, fn, **a):
        before, n = prints(), counts()
        with self.assertRaises(ops.OpError) as e:
            fn(**a)
        self.assertIn(text, str(e.exception))
        self.assertEqual((before, n), (prints(), counts()), "a refusal changed the scene")
        return str(e.exception)


class Repeat(Base):
    def test_same_world_is_no_edit(self):
        before, n = prints(), counts()
        p = plan(spec=copy.deepcopy(SPEC))
        self.assertEqual((p["create"], p["update"], p["remove"], p["conflicts"]), ([], {}, [], []))
        apply(spec=copy.deepcopy(SPEC))
        self.assertEqual((before, n), (prints(), counts()))

    def test_planning_changes_nothing(self):
        before, n = prints(), counts()
        p = plan(change={"streams": [{"id": "brook", "shift": [-1, 0]}]})
        self.assertIn("ground", p["update"])
        self.assertEqual((before, n), (prints(), counts()))

    def test_same_seed_same_world(self):
        a = prints()
        bpy.ops.wm.read_homefile(use_empty=True)
        apply(spec=copy.deepcopy(SPEC))
        self.assertEqual(a, prints())

    def test_retry_does_not_repeat_the_change(self):
        ch = {"streams": [{"id": "brook", "shift": [-1, 0]}]}
        p = plan(change=ch)
        a = E.op_world_apply({"world": "Vale", "plan": p["plan"], "change": ch})
        once = prints()
        b = E.op_world_apply({"world": "Vale", "plan": p["plan"], "change": ch})
        self.assertTrue(b["already_applied"])
        self.assertEqual((a["revision"], once), (b["revision"], prints()))


class Direct(Base):
    """world_apply on its own, for what can safely be sent twice."""

    def test_a_setting_can_be_sent_without_a_plan_and_twice(self):
        ch = {"bridges": [{"id": "bridge", "width": 2.0}]}
        r = E.op_world_apply({"world": "Vale", "change": ch})
        self.assertTrue(r["changed"])
        before = prints()
        again = E.op_world_apply({"world": "Vale", "change": ch})
        self.assertFalse(again["changed"])
        self.assertEqual((before, r["revision"]), (prints(), again["revision"]))

    def test_a_relative_edit_or_undo_needs_a_plan(self):
        for a in ({"change": {"streams": [{"id": "brook", "shift": [0.5, 0]}]}}, {"change": {"bridges": [{"id": "bridge", "times": {"width": 1.1}}]}}, {"undo": True}):
            self.refused("needs a plan", lambda **k: E.op_world_apply({"world": "Vale", **k}), **a)


LIGHT = {"elevation": 20, "direction": 130, "strength": 3.0, "warmth": 0.4}


class Director(Base):
    """The artist decides: part of a proposal, one step back, nothing lost."""

    def test_accept_the_bridge_and_reject_its_light(self):
        apply(change={"light": LIGHT})
        sun = E.entity("Vale", "light.sun")
        look = (sun.data.energy, tuple(sun.data.color), np.array(sun.matrix_world, dtype=np.float32).tobytes())
        deck = np.ptp(coords(E.entity("Vale", "bridge.deck"))[:, 1])
        ch = {"bridges": [{"id": "bridge", "times": {"width": 1.4}}], "light": {"elevation": 5, "warmth": 1.0}}
        self.assertEqual(plan(change=ch)["update"]["light.sun"], ["place", "look"])
        apply(change=ch, without=["light"])
        self.assertEqual(look, (sun.data.energy, tuple(sun.data.color), np.array(sun.matrix_world, dtype=np.float32).tobytes()))
        self.assertAlmostEqual(np.ptp(coords(E.entity("Vale", "bridge.deck"))[:, 1]) / deck, 1.4, places=3)
        self.refused("not in this change", plan, change=ch, without=["moon"])

    def test_hand_set_sun_is_asked_about(self):
        apply(change={"light": LIGHT})
        E.entity("Vale", "light.sun").data.energy = 9
        self.assertEqual(plan(change={"streams": [{"id": "brook", "shift": [0.3, 0]}]})["conflicts"], [])
        self.assertEqual([c["id"] for c in plan(change={"light": {"strength": 4}})["conflicts"]], ["light.sun:look"])

    def test_the_scene_sky_you_made_is_asked_about(self):
        mine = bpy.data.worlds.new("My Sky")
        bpy.context.scene.world = mine
        p = plan(change={"light": LIGHT})
        self.assertEqual([c["id"] for c in p["conflicts"]], ["light.sky:look"])
        apply(change={"light": LIGHT}, resolve={"light.sky:look": "keep"})
        self.assertEqual(bpy.context.scene.world, mine)

    def test_undo_and_redo_touch_only_the_last_change(self):
        rail = E.entity("Vale", "bridge.rail_left")
        apply(change={"bridges": [{"id": "bridge", "times": {"width": 1.2}}]})
        rail.location.z += 0.12
        first = prints()
        apply(change={"streams": [{"id": "brook", "shift": [-0.6, 0]}], "layers": [{"id": "flowers", "times": {"density": 1.5}}]})
        second = prints()
        self.assertNotEqual(first, second)
        apply(undo=True)
        self.assertEqual(first, prints())
        apply(redo=True)
        self.assertEqual(second, prints())
        apply(undo=True)
        apply(undo=True)
        self.assertAlmostEqual(np.ptp(coords(E.entity("Vale", "bridge.deck"))[:, 1]), 1.6, delta=0.06)
        self.assertEqual(first["object Vale bridge rail left"] == prints()["object Vale bridge rail left"], False)
        self.assertAlmostEqual(rail.location.z, 0.12 + next(x for x in E.op_world_state({"world": "Vale"})["parts"] if x["id"] == "bridge.rail_left")["made_at"][2], places=5)
        self.refused("nothing to undo", plan, undo=True)
        apply(redo=True)
        apply(change={"season": "autumn"})
        self.refused("nothing to redo", plan, redo=True)

    def test_undo_gives_back_work_you_let_go(self):
        deck = E.entity("Vale", "bridge.deck")
        deck.data.vertices[3].co.z += 0.5
        deck.location.y += 0.2
        before = prints()
        ch = {"bridges": [{"id": "bridge", "times": {"width": 1.2}, "shift": [0, 0.5]}]}
        apply(change=ch, resolve={"bridge.deck:shape": "take", "bridge.deck:place": "take"})
        self.assertNotEqual(before["object Vale bridge deck"], prints()["object Vale bridge deck"])
        apply(undo=True)
        self.assertEqual(before["object Vale bridge deck"], prints()["object Vale bridge deck"])
        ch = {"bridges": [{"id": "bridge", "remove": True}]}
        apply(change=ch, resolve={"bridge.deck:remove": "take"})
        self.assertNotIn("Vale bridge deck", bpy.context.scene.objects)
        apply(undo=True)
        self.assertEqual(before, prints())

    def test_going_back_gives_back_work_you_let_go_every_time(self):
        """As undo does, over a change that has nothing to do with it too, and again after it was undone or reshaped."""
        deck = E.entity("Vale", "bridge.deck")
        deck.data.vertices[3].co.z += 0.5
        deck.location.y += 0.2
        look = lambda: E.entity("Vale", "bridge.deck") and prints()["object Vale bridge deck"]
        before, n = look(), plan(change={})["revision"]
        for ch in ({"times": {"width": 1.2}, "shift": [0, 0.5]}, {"remove": True}):
            say = {"change": {"bridges": [{"id": "bridge", **ch}]}}
            apply(**say, resolve={c["id"]: "take" for c in plan(**say)["conflicts"]})
            apply(change={"light": {"elevation": 33}})
            for _k in range(2):
                self.assertNotEqual(look(), before)
                apply(back_to=n)
                self.assertEqual(look(), before)
                apply(undo=True, resolve={c["id"]: "take" for c in plan(undo=True)["conflicts"]})
                self.assertNotEqual(look(), before)
                apply(redo=True)
                self.assertEqual(look(), before)
                E.entity("Vale", "bridge.deck").data.vertices[5].co.z += 0.3  # the next time it is as it was then, not as it is now
                apply(**say, resolve={c["id"]: "take" for c in plan(**say)["conflicts"]})
            apply(back_to=n)

    def let_go(self, **more):
        """A deck shaped by hand, made wider with a yes. Returns the step to go back to and the shape it had there."""
        E.entity("Vale", "bridge.deck").data.vertices[3].co.z += 0.5
        n = plan(change={})["revision"]
        mine = coords(E.entity("Vale", "bridge.deck"))
        apply(change={"bridges": [{"id": "bridge", "times": {"width": 1.2}}], **more}, resolve={"bridge.deck:shape": "take"})
        return n, mine

    def test_a_step_back_asks_before_it_drops_what_you_added_since(self):
        """The shape that comes back is a mesh of its own. Paint and data put on the present one are not on it."""
        def paint(me):
            v = nums(me.attributes["tint"].data, "color", len(me.loops) * 4)
            v[:16] = 0.9
            me.attributes["tint"].data.foreach_set("color", v)

        def rust(me):
            me.attributes.new("rust", "FLOAT", "POINT").data[2].value = 0.7

        def dress(me):
            me.materials[0] = bpy.data.materials.new("Mine")
        for add in (paint, rust, dress):
            for way in ("undo", "back_to"):
                self.setUp()
                n, mine = self.let_go()
                deck = E.entity("Vale", "bridge.deck")
                add(deck.data)
                before = prints()["object Vale bridge deck"]
                ask = {"undo": True} if way == "undo" else {"back_to": n}
                self.assertEqual([c["id"] for c in plan(**ask)["conflicts"]], ["bridge.deck:data"], (add.__name__, way))
                apply(**ask, resolve={"bridge.deck:data": "keep"})
                self.assertEqual(prints()["object Vale bridge deck"], before)
                self.setUp()
                n, mine = self.let_go()
                deck = E.entity("Vale", "bridge.deck")
                add(deck.data)
                before = prints()["object Vale bridge deck"]
                ask = {"undo": True} if way == "undo" else {"back_to": n}
                apply(**ask, resolve={"bridge.deck:data": "take"})
                np.testing.assert_array_equal(coords(deck), mine)
                if way == "back_to":  # and what you let go is there again when that is undone
                    apply(undo=True, resolve={c["id"]: "take" for c in plan(undo=True)["conflicts"]})
                    self.assertEqual(prints()["object Vale bridge deck"], before)

    def test_what_you_added_before_the_change_is_no_reason_to_ask(self):
        me = E.entity("Vale", "bridge.deck").data
        me.attributes.new("rust", "FLOAT", "POINT").data[2].value = 0.7
        v = nums(me.attributes["tint"].data, "color", len(me.loops) * 4)
        v[:16] = 0.9
        me.attributes["tint"].data.foreach_set("color", v)
        n, mine = self.let_go()
        self.assertEqual(plan(back_to=n)["conflicts"], [])
        apply(back_to=n)
        np.testing.assert_array_equal(coords(E.entity("Vale", "bridge.deck")), mine)

    def test_a_step_back_asks_about_protected_and_locked_parts(self):
        for kind in ("protected", "locked"):
            for way in ("undo", "back_to"):
                self.setUp()
                n, mine = self.let_go()
                deck = E.entity("Vale", "bridge.deck")
                if kind == "protected":
                    E.op_world_own({"world": "Vale", "action": "protect", "id": "bridge.deck"})
                else:
                    deck.hide_select = True
                before = coords(deck)
                ask = {"undo": True} if way == "undo" else {"back_to": n}
                self.assertEqual([(c["id"], c["kind"]) for c in plan(**ask)["conflicts"]], [("bridge.deck:shape", kind)])
                apply(**ask, resolve={"bridge.deck:shape": "take"})
                self.assertFalse(np.array_equal(before, coords(deck)))
                np.testing.assert_array_equal(coords(deck), mine)  # what comes back is your shape, not a plain one

    def test_going_back_finds_work_that_a_later_change_let_go_of_the_same_shape(self):
        """Shaped once at another width and once at this one: only the second belongs to what comes back."""
        n = plan(change={})["revision"]
        wide = {"bridges": [{"id": "bridge", "times": {"width": 1.2}}]}
        apply(change=wide)
        E.entity("Vale", "bridge.deck").data.vertices[3].co.z += 0.5  # on the wide one
        apply(change={"bridges": [{"id": "bridge", "width": 1.6}]}, resolve={"bridge.deck:shape": "take"})
        E.entity("Vale", "bridge.deck").data.vertices[5].co.z += 0.3  # on the one that comes back
        mine = coords(E.entity("Vale", "bridge.deck"))
        apply(change=wide, resolve={"bridge.deck:shape": "take"})
        apply(back_to=n)
        np.testing.assert_array_equal(coords(E.entity("Vale", "bridge.deck")), mine)

    def test_going_back_to_the_same_description_gives_your_work_back(self):
        n, mine = self.let_go()
        apply(change={"bridges": [{"id": "bridge", "width": 1.6}]})
        self.assertFalse(np.array_equal(coords(E.entity("Vale", "bridge.deck")), mine))
        self.assertTrue(apply(back_to=n)["changed"])
        np.testing.assert_array_equal(coords(E.entity("Vale", "bridge.deck")), mine)
        self.assertFalse(apply(back_to=n)["changed"])
        self.assertTrue(apply(undo=True, resolve={c["id"]: "take" for c in plan(undo=True)["conflicts"]})["changed"])
        self.assertFalse(np.array_equal(coords(E.entity("Vale", "bridge.deck")), mine))

    def test_a_removed_part_with_paint_on_it_is_asked_about_and_comes_back(self):
        """Paint and data are work too, also where the shape is as it was made. And it is still known as yours."""
        deck = E.entity("Vale", "bridge.deck")
        v = nums(deck.data.attributes["tint"].data, "color", len(deck.data.loops) * 4)
        v[:16] = 0.9
        deck.data.attributes["tint"].data.foreach_set("color", v)
        deck.data.attributes.new("rust", "FLOAT", "POINT").data[2].value = 0.7
        E.op_world_own({"world": "Vale", "action": "protect", "id": "bridge.rail_left"})
        before = prints()
        ch = {"bridges": [{"id": "bridge", "remove": True}]}
        self.assertEqual({c["id"] for c in plan(change=ch)["conflicts"]}, {"bridge.rail_left:remove", "bridge.deck:remove"})
        apply(change=ch, resolve={"bridge.deck:remove": "take", "bridge.rail_left:remove": "take"})
        apply(undo=True)
        self.assertEqual(before, prints())
        book = E._book(E._root("Vale"))
        self.assertEqual(book["parts"]["bridge.rail_left"]["protect"], ["place", "shape"])
        self.assertTrue(E._repainted(E.entity("Vale", "bridge.deck").data, book["parts"]["bridge.deck"]))

    def test_your_shape_comes_back_on_a_part_that_was_taken_out_since(self):
        n, mine = self.let_go()
        apply(change={"bridges": [{"id": "bridge", "remove": True}]})
        apply(back_to=n)
        np.testing.assert_array_equal(coords(E.entity("Vale", "bridge.deck")), mine)

    def test_your_place_comes_back_where_only_the_shape_differs(self):
        deck = E.entity("Vale", "bridge.deck")
        deck.location.y += 0.2
        n, y = plan(change={})["revision"], deck.location.y
        for ch in ({"width": 1.3, "shift": [0, 0.5]}, {"width": 1.9, "shift": [0, -0.5]}):
            ask = {"change": {"bridges": [{"id": "bridge", **ch}]}}
            apply(**ask, resolve={c["id"]: "take" for c in plan(**ask)["conflicts"]})
        self.assertNotAlmostEqual(deck.location.y, y, 4)
        apply(back_to=n)
        self.assertAlmostEqual(E.entity("Vale", "bridge.deck").location.y, y, 5)

    def test_any_history_can_be_walked_back(self):
        """Hand work, changes, undo and going back in random order: each step finds the bridge as it stood."""
        def look():
            o = next((x for x in bpy.context.scene.objects if x.get(E.TAG, "").endswith("/bridge.deck")), None)
            return None if o is None else sha(coords(o), nums(o.data.attributes["tint"].data, "color", 4 * len(o.data.loops)), np.array(o.matrix_basis, np.float32))

        def go(**a):
            said = {}
            for _k in range(4):
                said.update({c["id"]: "take" for c in plan(**a, resolve=said)["conflicts"]})
            return apply(**a, resolve=said)
        for seed in range(6):
            r = np.random.default_rng(seed)
            bpy.ops.wm.read_homefile(use_empty=True)
            apply(spec={**copy.deepcopy(SPEC), "size": 24, "layers": [], "bridges": [{"id": "bridge", "from": [-4, 6], "to": [5, 6], "width": 1.0}]})
            seen, width = {}, 1.0
            for step in range(6):
                o = next((x for x in bpy.context.scene.objects if x.get(E.TAG, "").endswith("/bridge.deck")), None)
                if o is not None:  # always another width, so that what is done by hand belongs to this step alone
                    if r.random() < 0.7:
                        o.data.vertices[int(r.integers(20))].co.z += 0.1 + step / 100
                    if r.random() < 0.5:
                        o.location.y += 0.13
                bpy.context.view_layer.update()
                seen[plan(change={})["revision"]] = look()
                width += 0.1
                go(change={"bridges": [{"id": "bridge", "remove": True} if o is not None and r.random() < 0.3 else {"id": "bridge", "from": [-4, 6.1 + step / 10], "to": [5, 6], "width": width}]})
            for n in r.permutation(list(seen)).tolist():
                before = look()
                if go(back_to=n)["changed"]:
                    self.assertEqual(look(), seen[n], (seed, n))
                    go(undo=True)
                    self.assertEqual(look(), before, (seed, n))

    def test_a_shape_that_came_back_still_takes_new_colours(self):
        """Its colours were the world's own then, so they are not taken for paint because another palette was tried since."""
        stone = lambda: E.entity("Vale", "stones.0")
        tint = lambda: nums(stone().data.attributes["tint"].data, "color", 4 * len(stone().data.loops))
        stone().data.vertices[3].co.z += 0.1
        n, mine, was = plan(change={})["revision"], coords(stone()), tint()
        ask = {"change": {"layers": [{"id": "stones", "size": 0.9}], "style": {"palette": "sand"}}}
        apply(**ask, resolve={c["id"]: "take" for c in plan(**ask)["conflicts"]})
        self.assertFalse(np.array_equal(was, tint()))
        apply(back_to=n)
        np.testing.assert_array_equal(coords(stone()), mine)
        np.testing.assert_array_equal(tint(), was)
        got = apply(change={"style": {"palette": "sand"}})
        self.assertEqual([x for x in got["notes"] if "painted" in x], [])
        self.assertFalse(np.array_equal(was, tint()))

    def test_locked_and_excluded_parts_stay(self):
        a, b = E.entity("Vale", "bridge.rail_left"), E.entity("Vale", "bridge.rail_right")
        a.hide_select = True
        ch = {"bridges": [{"id": "bridge", "times": {"width": 1.2}}]}
        self.assertEqual([(c["id"], c["kind"]) for c in plan(change=ch)["conflicts"]], [("bridge.rail_left:shape", "locked")])
        a.hide_select = False
        had = coords(b)
        r = apply(change=ch, leave=["bridge.rail_right"])
        self.assertNotIn("bridge.rail_right", r["update"])
        self.assertTrue(np.array_equal(had, coords(b)))
        self.refused("ground", plan, change={"streams": [{"id": "brook", "shift": [1, 0]}]}, leave=["ground"])

    def test_a_new_file_s_plain_grey_is_nobody_s_sky(self):
        bpy.ops.wm.read_homefile(use_empty=True)
        w = bpy.data.worlds.new("World")
        bpy.context.scene.world = w
        ask = {"world": "New", "change": {"size": 20, "resolution": 129, "light": {"elevation": 30}}}
        self.assertEqual(E.op_world_plan(ask)["conflicts"], [])
        next(n for n in w.node_tree.nodes if n.type == "BACKGROUND").inputs["Color"].default_value = (.2, .1, .3, 1)
        self.assertEqual([c["kind"] for c in E.op_world_plan(ask)["conflicts"]], ["your_sky"])

    def test_options_are_shown_and_leave_no_trace(self):
        box("Lantern", (.3, .3, .6), (5, 5, 3))
        cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
        bpy.context.scene.collection.objects.link(cam)
        cam.location = (0, -4, 14)
        cam.rotation_euler = (math.radians(50), 0, 0)
        bpy.context.scene.camera = cam
        before, had, view = prints(), counts(), (bpy.context.scene.render.engine, bpy.context.scene.render.resolution_x, bpy.context.scene.render.filepath)
        r = E.op_world_options({"world": "Vale", "options": [{"name": "narrow", "change": {"bridges": [{"id": "bridge", "times": {"width": 0.7}}]}},
                                                            {"name": "wide", "change": {"bridges": [{"id": "bridge", "times": {"width": 1.6}}]}}], "width": 160, "engine": "workbench"})
        self.assertEqual((before, had, view), (prints(), counts(), (bpy.context.scene.render.engine, bpy.context.scene.render.resolution_x, bpy.context.scene.render.filepath)))
        self.assertEqual([o["name"] for o in r["options"]], ["now", "narrow", "wide"])
        pics = []
        for o in r["options"]:
            im = bpy.data.images.load(str(Path(ops.WORKSPACE) / o["image"]))
            pics.append(np.array(im.pixels[:]))
            bpy.data.images.remove(im)
        self.assertGreater(min(np.abs(pics[i] - pics[j]).max() for i, j in ((0, 1), (1, 2), (0, 2))), 0.1)
        ch = {"bridges": [{"id": "bridge", "times": {"width": 1.6}}]}
        self.assertTrue(E.op_world_apply({"world": "Vale", "change": ch, "plan": r["options"][2]["plan"]})["changed"])

    def test_a_swimming_fish_does_not_stand_on_the_bed(self):
        c = (0.0, 8.0)  # on the stream's line
        bed = float(ground_under("Vale", c[0], c[1]))
        fish = box("Koi", (.5, .15, .15), (c[0], c[1], bed + .06))
        post = box("Post", (.1, .1, 1.2), (c[0], c[1] + 3, float(ground_under("Vale", c[0], c[1] + 3)) + .5))
        ch = {"streams": [{"id": "brook", "shift": [-4, 0]}]}
        self.assertEqual({q["id"] for q in plan(change=ch)["conflicts"] if q["id"][:3] == "on:"}, {"on:Koi", "on:Post"})
        for f, y in ((1, 0), (40, .8)):
            fish.location.y = c[1] + y
            fish.keyframe_insert("location", frame=f)
        p = plan(change=ch)
        self.assertEqual({q["id"] for q in p["conflicts"] if q["id"][:3] == "on:"}, {"on:Post"})
        self.assertTrue(any("Koi" in q and "no longer over water" in q for q in p["notes"]), p["notes"])
        self.assertEqual([q for q in plan(change={"streams": [{"id": "brook", "shift": [.1, 0]}]})["notes"] if "Koi" in q], [])

    def test_a_new_tree_in_front_of_the_camera_is_asked_about(self):
        trees = {"id": "trees", "kind": "broadleaf", "density": 0.02, "spacing": 3, "shore": [2, 40], "size": 5}
        apply(change={"layers": [trees]})
        had = spots("Vale", "trees")
        more = {"layers": [{"id": "trees", "density": 0.05}]}
        apply(change=more)
        got = spots("Vale", "trees")
        new = min(set(got) - set(had), key=lambda k: math.hypot(*got[k][:2]))
        apply(undo=True)
        cam = bpy.data.objects.new("Shot", bpy.data.cameras.new("Shot"))
        bpy.context.scene.collection.objects.link(cam)
        bpy.context.scene.camera = cam
        cam.location = mathutils.Vector(got[new]) + mathutils.Vector((-6, 0, 2.5))
        cam.rotation_euler = (math.radians(90), 0, math.radians(-90))
        bpy.context.view_layer.update()
        c, = plan(change=more)["conflicts"]
        self.assertEqual((c["id"], c["kind"], c["choices"]), ("view:trees", "hides_your_shot", ["clear", "leave"]))
        self.assertIn(new, c["plants"])
        self.assertGreater(c["covers"], .3)
        apply(change=more, resolve={"view:trees": "clear"})
        now = spots("Vale", "trees")
        self.assertEqual(set(now), set(got) - set(c["plants"]))
        apply(change={"streams": [{"id": "brook", "shift": [.2, 0]}]})  # not planted again by a later change
        self.assertNotIn(new, spots("Vale", "trees"))
        self.assertNotIn("by_hand", next(r for r in E.op_world_state({"world": "Vale"})["parts"] if r["id"] == "trees"))
        apply(undo=True)
        apply(undo=True)
        self.assertEqual(set(spots("Vale", "trees")), set(had))
        apply(redo=True)  # and the answer about the picture is not forgotten
        self.assertEqual(spots("Vale", "trees").keys(), now.keys())
        apply(undo=True)
        apply(change={"layers": [{"id": "trees", "density": 0.005}]})  # a tree taken away by a change comes back with undo, in the picture or not
        gone = np.array([had[k] for k in set(had) - set(spots("Vale", "trees"))])[0]
        cam.location = mathutils.Vector(gone) + mathutils.Vector((-6, 0, 2.5))
        bpy.context.view_layer.update()
        self.assertEqual(plan(undo=True)["conflicts"], [])
        apply(undo=True)
        self.assertEqual(set(spots("Vale", "trees")), set(had))
        cam.location = mathutils.Vector(got[new]) + mathutils.Vector((-6, 0, 2.5))
        cam.rotation_euler.z = math.radians(90)
        bpy.context.view_layer.update()
        self.assertFalse([q for q in plan(change=more)["conflicts"] if new in q["plants"]])

    def test_the_plan_says_why_and_what_it_costs(self):
        p = plan(change={"streams": [{"id": "brook", "shift": [-0.6, 0]}]})
        self.assertEqual(p["because"]["ground"], ["brook"])
        self.assertEqual(p["because"]["flowers"], ["ground"])
        self.assertGreater(p["cost"]["triangles_after"], 1000)
        self.assertGreater(p["cost"]["triangles_before"], 1000)


class Bank(Base):
    """The first milestone: the bank is regenerated around an artist's bridge."""

    def setUp(self):
        super().setUp()
        self.bridge = artist_bridge()
        apply(change={"hold": [{"object": "Old Bridge"}]})
        self.lamp = box("Lantern", (.3, .3, .8), (12, -12, float(ground_under("Vale", 12, -12)) + .4))
        self.koi = box("Koi", (.5, .15, .15), (0, 0, 5))
        self.koi.location.x = 0
        self.koi.keyframe_insert("location", frame=1)
        self.koi.location.x = 3
        self.koi.keyframe_insert("location", frame=49)
        self.mine = ("object Old Bridge", "object Lantern", "object Koi", "material Painted Beam")

    def gaps(self):
        c = np.array([self.bridge.matrix_world @ v.co for v in self.bridge.data.vertices])
        feet = c[[0, 1, 2, 3, 8, 9, 10, 11]]
        return feet[:, 2] - ground_under("Vale", feet[:, 0], feet[:, 1])

    def test_bank_moves_and_the_bridge_does_not(self):
        g = E.entity("Vale", "ground")
        before, land, gaps = prints(), coords(g).copy(), self.gaps()
        water = coords(E.entity("Vale", "brook.water")).copy()
        n = counts()
        apply(change={"streams": [{"id": "brook", "shift": [-0.8, 0]}]})
        after = prints()
        for k in self.mine:
            self.assertEqual(before[k], after[k], k)
        self.assertEqual(n, counts())
        self.assertLess(np.abs(self.gaps() - gaps).max(), 0.001)
        now = coords(g)
        far = np.abs(land[:, 0]) > 16
        self.assertGreater(far.sum(), 3000)
        self.assertTrue(np.array_equal(land[far], now[far]))
        self.assertGreater(np.abs(land[:, 2] - now[:, 2]).max(), 0.3)
        moved = coords(E.entity("Vale", "brook.water")) - water
        self.assertAlmostEqual(float(np.median(moved[:, 0])), -0.8, places=2)

    def test_undo_gives_every_byte_back(self):
        before = prints()
        apply(change={"streams": [{"id": "brook", "shift": [-0.8, 0]}]})
        self.assertNotEqual(before, prints())
        apply(undo=True)
        self.assertEqual(before, prints())

    def test_a_stream_into_the_footing_is_refused_with_a_way_out(self):
        ch = {"streams": [{"id": "brook", "shift": [-3, 0]}]}
        p = plan(change=ch)
        c = next(c for c in p["conflicts"] if "Old Bridge" in c["about"])
        self.assertEqual(c["kind"], "footing_in_water")
        self.assertLess(math.dist(c["at"][:2], (1 - 3.6, -6)), 1.2)
        self.assertGreater(c["short_by_m"], 0.1)
        self.refused("Old Bridge", lambda **a: E.op_world_apply({"world": "Vale", "plan": p["plan"], **a}), change=ch)
        self.assertTrue(-3 < c["instead"]["streams"][0]["shift"][0] < -0.3)
        q = plan(change=c["instead"])
        self.assertEqual(q["conflicts"], [])

    def test_work_resting_on_ground_that_would_move_is_asked_about(self):
        x, y = -2.6, 2.0
        lamp = box("Moon Lamp", (.3, .3, .6), (x, y, float(ground_under("Vale", x, y)) + .3))
        ch = {"streams": [{"id": "brook", "shift": [-0.8, 0]}]}
        p = plan(change=ch)
        c = [c for c in p["conflicts"] if "Moon Lamp" in c["about"]]
        self.assertEqual(len(c), 1)
        self.assertIn("hold", c[0]["choices"])
        apply(change=ch, resolve={c[0]["id"]: "leave"})
        self.assertGreater(abs(float(ground_under("Vale", x, y)) - (lamp.location.z - .3)), 0.02)
        apply(undo=True)
        apply(change={"streams": [{"id": "brook", "shift": [-0.4, 0]}]}, resolve={c[0]["id"]: "hold"})
        self.assertLess(abs(float(ground_under("Vale", x, y)) - (lamp.location.z - .3)), 0.02)

    def test_hold_covers_a_corner_that_hangs_over_a_slope(self):
        q = np.array([[x, y] for x in (-5.0, -3.4) for y in (4.0, 5.6)])
        z = ground_under("Vale", q[:, 0], q[:, 1])
        slab = box("Slab", (1.6, 1.6, .4), (-4.2, 4.8, float(z.max()) + .19))
        gap = lambda: slab.location.z - .2 - ground_under("Vale", q[:, 0], q[:, 1])
        before = gap()
        self.assertTrue(((before > .08) & (before < .25)).any(), before)
        apply(change={"hold": [{"object": "Slab"}]})
        apply(change={"streams": [{"id": "brook", "shift": [-0.8, 0]}]})
        self.assertLess(np.abs(gap() - before)[before < .25].max(), 0.002)

    def test_ground_follows_a_bridge_the_artist_moves(self):
        self.bridge.location.y += 1.5
        self.bridge.location.z += 0.02
        bpy.context.view_layer.update()
        p = plan(change={})
        self.assertTrue(any("Old Bridge" in s for s in p["notes"]), p)


class Hands(Base):
    """Edits made by hand to generated things."""

    def test_an_edit_after_planning_makes_the_plan_stale(self):
        ch = {"bridges": [{"id": "bridge", "times": {"width": 1.2}}]}
        p = plan(change=ch)
        E.entity("Vale", "ground").data.vertices[5].co.z += 0.5
        self.refused("changed since", lambda **a: E.op_world_apply({"world": "Vale", "plan": p["plan"], **a}), change=ch)

    def test_wider_bridge_keeps_paint_material_and_keys(self):
        deck = E.entity("Vale", "bridge.deck")
        w = coords(deck)[:, :2]
        paint = deck.data.attributes.new("moss", "FLOAT", "POINT")
        paint.data.foreach_set("value", np.linspace(0, 1, len(deck.data.vertices), dtype=np.float32))
        moss = nums(paint.data, "value", len(paint.data)).copy()
        mat = deck.material_slots[0].material
        b = next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
        b.inputs["Roughness"].default_value = 0.123
        deck.keyframe_insert("hide_render", frame=1)
        keys, look = curves(deck), shader(mat)
        apply(change={"bridges": [{"id": "bridge", "times": {"width": 1.2}}]})
        now = coords(deck)
        self.assertAlmostEqual(np.ptp(now[:, 1]) / np.ptp(w[:, 1]), 1.2, places=3)
        self.assertAlmostEqual(float(np.ptp(now[:, 0])), float(np.ptp(w[:, 0])), places=3)
        self.assertEqual((keys, look), (curves(deck), shader(deck.material_slots[0].material)))
        self.assertTrue(np.array_equal(moss, nums(deck.data.attributes["moss"].data, "value", len(moss))))

    def test_reshaped_deck_asks_before_it_is_rebuilt(self):
        deck = E.entity("Vale", "bridge.deck")
        wide = float(np.ptp(coords(deck)[:, 1]))
        deck.data.vertices[0].co.z += 0.4
        mine = coords(deck).copy()
        ch = {"bridges": [{"id": "bridge", "times": {"width": 1.2}}]}
        p = plan(change=ch)
        self.assertEqual([c["id"] for c in p["conflicts"]], ["bridge.deck:shape"])
        self.refused("bridge.deck:shape", lambda **a: E.op_world_apply({"world": "Vale", "plan": p["plan"], **a}), change=ch)
        apply(change=ch, resolve={"bridge.deck:shape": "keep"})
        self.assertTrue(np.array_equal(mine, coords(deck)))
        self.assertEqual(plan(change={})["conflicts"], [])
        E.op_world_own({"world": "Vale", "action": "reset", "id": "bridge.deck", "part": "shape"})
        self.assertAlmostEqual(float(np.ptp(coords(E.entity("Vale", "bridge.deck"))[:, 1])), wide * 1.2, places=3)

    def test_sculpted_ground_and_paint_survive(self):
        g = E.entity("Vale", "ground")
        z = coords(g)
        hump = np.flatnonzero(np.hypot(z[:, 0] - 5, z[:, 1] - 2) < 1.5)
        for i in hump.tolist():
            g.data.vertices[i].co.z += 0.8
            g.data.attributes["ground"].data[i].color = (1, 0, 0, 1)
        before = coords(g).copy()
        whole = prints()
        apply(change={"streams": [{"id": "brook", "shift": [0.5, 0]}]})
        now = coords(g)
        apply_free = now[hump, 2] - before[hump, 2]
        self.assertLess(np.abs(apply_free).max(), 0.6)
        made = nums(g.data.attributes["made_z"].data, "value", len(now))
        self.assertLess(np.abs(now[hump, 2] - made[hump] - 0.8).max(), 1e-5)
        red = nums(g.data.attributes["ground"].data, "color", len(now) * 4).reshape(-1, 4)[hump]
        self.assertTrue((red == [1, 0, 0, 1]).all())
        apply(undo=True)
        self.assertTrue(np.array_equal(before, coords(g)))
        self.assertEqual({k: v for k, v in whole.items() if "Vale " not in k}, {k: v for k, v in prints().items() if "Vale " not in k})

    def test_a_part_the_artist_deleted_stays_deleted(self):
        bpy.data.objects.remove(E.entity("Vale", "bridge.rail_left"))
        apply(change={"bridges": [{"id": "bridge", "times": {"width": 1.2}}]})
        self.assertIsNone(E.entity("Vale", "bridge.rail_left"))
        E.op_world_own({"world": "Vale", "action": "reset", "id": "bridge.rail_left"})
        self.assertIsNotNone(E.entity("Vale", "bridge.rail_left"))

    def test_protected_part_is_not_touched_without_a_yes(self):
        E.op_world_own({"world": "Vale", "action": "protect", "id": "bridge.deck"})
        p = plan(change={"bridges": [{"id": "bridge", "times": {"width": 1.2}}]})
        self.assertEqual([c["kind"] for c in p["conflicts"]], ["protected"])

    def test_removing_a_bridge_with_a_lantern_on_it_asks(self):
        lamp = box("Lantern", (.2, .2, .4), (0, 13, 9))
        lamp.parent = E.entity("Vale", "bridge.deck")
        p = plan(change={"bridges": [{"id": "bridge", "remove": True}]})
        c = next(c for c in p["conflicts"] if c["id"] == "bridge.deck:remove")
        self.assertIn("Lantern", c["say"])
        apply(change={"bridges": [{"id": "bridge", "remove": True}]}, resolve={c["id"]: "keep"})
        self.assertEqual(lamp.parent.name, "Vale bridge deck")
        self.assertIsNone(E.entity("Vale", "bridge.deck"))
        self.assertIsNone(E.entity("Vale", "bridge.rail_left"))


class Identity(Base):
    def test_rename_save_reopen(self):
        E.entity("Vale", "bridge.deck").name = "Granddad's crossing"
        lamp = box("Lantern", (.2, .2, .4), (20, 20, 9))
        path = str(Path(TMP.name) / "moved" / "world.blend")
        Path(path).parent.mkdir(exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=path)
        before = prints()
        bpy.ops.wm.read_homefile(use_empty=True)
        bpy.ops.wm.open_mainfile(filepath=path)
        self.assertEqual(before, prints())
        self.assertEqual(E.entity("Vale", "bridge.deck").name, "Granddad's crossing")
        self.assertEqual(plan(change={})["update"], {})
        apply(change={"bridges": [{"id": "bridge", "times": {"width": 1.2}}]})
        self.assertEqual(E.entity("Vale", "bridge.deck").name, "Granddad's crossing")
        self.assertNotIn("Lantern", str(E.op_world_state({"world": "Vale"})["parts"]))

    def test_an_object_the_artist_deletes_leaves_the_file(self):
        """The world remembers what the plants keep away from. That must not keep a deleted object in the file, unseen."""
        crate = box("Crate", (.5, .5, .5), (8, 8, 2))
        apply(change={"layers": [{"id": "flowers", "avoid": [{"object": "Crate", "distance": 1}]}]})
        self.assertEqual(crate.users, 1)
        crate.name = "Granddad's crate"
        self.assertEqual(plan(change={})["conflicts"], [])  # still known by another name
        twin = crate.copy()
        bpy.context.scene.collection.objects.link(twin)
        root = E._root("Vale")
        self.assertIs(E._named(root, "Crate"), crate)
        # a file from before: the world held the object itself
        root["ref Crate"] = crate
        self.assertIs(E._named(root, "Crate"), crate)
        apply(change={"layers": [{"id": "flowers", "times": {"density": 0.5}}]})
        self.assertEqual(crate.users, 1)
        with bpy.context.temp_override(selected_objects=[crate, twin]):
            bpy.ops.object.delete()
        path = str(Path(TMP.name) / "deleted.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        self.assertEqual([o.name for o in bpy.data.objects if "crate" in o.name.lower()], [])

    def test_a_rule_about_a_deleted_object_rests(self):
        """The artist deletes what plants keep away from, copy or grow on. The world must go on, and say what rests."""
        box("Crate", (.5, .5, .5), (8, 8, 2))
        box("Pot", (.1, .1, .1), (30, 30, 0))
        slab = box("Slab", (3, 3, .2), (30, 0, 3))
        apply(change={"layers": [{"id": "flowers", "avoid": [{"object": "Crate", "distance": 1}]},
                                 {"id": "pots", "objects": ["Pot"], "density": .2, "spacing": 1},
                                 {"id": "moss", "kind": "grass", "density": 2, "spacing": .3, "surface": "Slab"}]})
        pots, moss = coords(E.entity("Vale", "pots")).copy(), coords(E.entity("Vale", "moss")).copy()
        self.assertTrue(len(pots) and len(moss))
        root = E._root("Vale")
        root["ref Crate"] = bpy.data.objects["Crate"]  # as an older version held it
        for n in ("Crate", "Pot", "Slab"):
            with bpy.context.temp_override(selected_objects=[bpy.data.objects[n]]):
                bpy.ops.object.delete()
        path = str(Path(TMP.name) / "rests.blend")
        for _ in range(2):  # opened and saved only: the older note lets go too
            bpy.ops.wm.save_as_mainfile(filepath=path)
            bpy.ops.wm.open_mainfile(filepath=path)
        self.assertEqual([o.name for o in bpy.data.objects if o.name in ("Crate", "Pot", "Slab")], [])
        p = plan(change={"season": "autumn"})
        self.assertEqual(p["conflicts"], [])
        for n, layer in (("Crate", "flowers"), ("Pot", "pots"), ("Slab", "moss")):
            self.assertTrue(any(n in t and layer in t for t in p["notes"]), (n, p["notes"]))
        apply(change={"season": "autumn"})
        self.assertTrue(np.array_equal(coords(E.entity("Vale", "pots")), pots))
        self.assertTrue(np.array_equal(coords(E.entity("Vale", "moss")), moss))
        self.assertEqual(plan(change={})["update"], {})
        self.refused("Nothing here", lambda **a: plan(**a), change={"layers": [{"id": "flowers", "avoid": [{"object": "Nothing here", "distance": 1}]}]})
        apply(change={"layers": [{"id": "flowers", "avoid": []}, {"id": "moss", "remove": True}, {"id": "pots", "remove": True}]})
        self.assertFalse(any("rests" in t for t in plan(change={}).get("notes", [])))

    def test_a_copy_that_cannot_be_told_apart_is_asked_about(self):
        deck = E.entity("Vale", "bridge.deck")
        twin = deck.copy()
        twin.data = deck.data.copy()
        twin.name = "Second crossing"
        bpy.context.scene.collection.objects.link(twin)
        ch = {"bridges": [{"id": "bridge", "times": {"width": 1.2}}]}
        p = plan(change=ch)
        self.assertEqual(p["conflicts"][0]["kind"], "copies")
        self.refused("bridge.deck", lambda **a: E.op_world_apply({"world": "Vale", "plan": p["plan"], **a}), change=ch)
        E.op_world_own({"world": "Vale", "action": "detach", "object": twin.name})
        mine = coords(twin).copy()
        apply(change=ch)
        self.assertTrue(np.array_equal(mine, coords(twin)))

    def test_a_copy_blender_numbered_is_the_artists(self):
        """Duplicating is one key press. It must not stop the work with a question."""
        deck = E.entity("Vale", "bridge.deck")
        for shared in (False, True):  # Shift D, and Alt D, which shares the mesh
            twin = deck.copy()
            if not shared:
                twin.data = deck.data.copy()
            bpy.context.scene.collection.objects.link(twin)
            twin.location.x += 3
            self.assertRegex(twin.name, r"\.\d{3}$")
        twins = [o for o in bpy.data.objects if o.name.startswith(deck.name + ".")]
        self.assertEqual(len(twins), 2)
        before, was = [(coords(o).copy(), np.array(o.matrix_basis)) for o in twins], np.ptp(coords(deck)[:, 1])
        ch = {"bridges": [{"id": "bridge", "times": {"width": 1.2}}]}
        p = plan(change=ch)
        self.assertEqual(p["conflicts"], [])
        self.assertTrue(any(twins[0].name in n and "yours" in n for n in p["notes"]), p["notes"])
        row = next(r for r in E.op_world_state({"world": "Vale"})["parts"] if r["id"] == "bridge.deck")
        self.assertEqual((row["objects"], [c["object"] for c in row["your_copies"]]), ([deck.name], [o.name for o in twins]))
        self.assertFalse(any(c.get("on_top_of_the_first") for c in row["your_copies"]))
        apply(change=ch)
        self.assertGreater(np.ptp(coords(E.entity("Vale", "bridge.deck"))[:, 1]), was * 1.1)
        self.assertTrue(any("shares its shape" in n and twins[1].name in n for n in p["notes"]), p["notes"])
        self.assertTrue(np.array_equal(before[0][0], coords(twins[0])))
        self.assertIs(twins[1].data, E.entity("Vale", "bridge.deck").data, "a linked copy stays linked")
        for o, (_co, at) in zip(twins, before):
            self.assertTrue(np.array_equal(at, np.array(o.matrix_basis)), o.name)

    def test_a_pasted_layer_is_one_copy_and_said_to_lie_on_the_first(self):
        """Ctrl C and Ctrl V bring the plants and the shapes they are made of, all with the marks of the world."""
        path = str(Path(TMP.name) / "clipboard.blend")
        bpy.data.libraries.write(path, {E.entity("Vale", "flowers")})
        with bpy.data.libraries.load(path) as (a, b):
            b.objects = ["Vale flowers"]
        twin = b.objects[0]
        bpy.context.scene.collection.objects.link(twin)
        self.assertEqual(twin.name, "Vale flowers.001")
        mine = coords(twin).copy()
        p = plan(change={"layers": [{"id": "flowers", "density": 0.8}]})
        self.assertEqual(p["conflicts"], [])
        self.assertEqual(sum("yours" in n for n in p["notes"]), 1, p["notes"])
        self.assertTrue(any("exactly on" in n for n in p["notes"]), p["notes"])
        rows = {r["id"]: r for r in E.op_world_state({"world": "Vale"})["parts"]}
        self.assertEqual(rows["flowers"]["your_copies"], [{"object": twin.name, "on_top_of_the_first": True}])
        n = len(E.entity("Vale", "flowers").data.vertices)
        apply(change={"layers": [{"id": "flowers", "density": 0.8}]})
        self.assertNotEqual(len(E.entity("Vale", "flowers").data.vertices), n)
        self.assertTrue(np.array_equal(mine, coords(twin)))

    def test_a_copy_is_told_what_happens_under_it(self):
        """A copy of a part carries the mark of the world, and still counts as something the artist put down."""
        flowers = E.entity("Vale", "flowers")
        twin = flowers.copy()
        twin.data = flowers.data.copy()
        bpy.context.scene.collection.objects.link(twin)
        stone = E.entity("Vale", "bridge.deck")
        step = stone.copy()
        step.data = stone.data.copy()
        step.name = stone.name + ".001"
        bpy.context.scene.collection.objects.link(step)
        step.scale = (.03, .1, 1)
        step.location = (0, 0, 0)
        bpy.context.view_layer.update()
        low = np.array([step.matrix_world @ mathutils.Vector(c) for c in step.bound_box])
        step.location = (3.0 - low[:, 0].mean(), -6 - low[:, 1].mean(), float(ground_under("Vale", 3.0, -6)) - low[:, 2].min() - .02)
        bpy.context.view_layer.update()
        ch = {"streams": [{"id": "brook", "times": {"width": 1.6}}]}
        at = coords(twin)
        there = ground_under("Vale", at[:, 0], at[:, 1])
        p = plan(change=ch)
        asked = {c["id"] for c in p["conflicts"]}
        self.assertIn("on:" + step.name, asked)
        said = next(n for n in p["notes"] if twin.name in n and "plants" in n)
        answer = {c["id"]: "leave" for c in p["conflicts"]}
        apply(change=ch, resolve=answer)
        self.assertTrue(np.array_equal(at, coords(twin)))
        ground = E.entity("Vale", "ground")
        shore = nums(ground.data.attributes["shore"].data, "value", len(ground.data.vertices)).reshape(129, 129)
        cell = 48 / 128
        near = shore[np.round((at[:, 1] + 24) / cell).astype(int), np.round((at[:, 0] + 24) / cell).astype(int)]
        now = ground_under("Vale", at[:, 0], at[:, 1])
        wet = int((near < 0).sum())
        self.assertGreater(wet, 10)
        n = [int(w) for w in said.split() if w.isdigit()]
        self.assertEqual(n[1], len(at))
        self.assertLess(abs(n[0] - wet), max(4, .15 * wet), said)  # read between grid points there, at the nearest one here
        self.assertGreater(float(np.abs(now - there).max()), .1)

    def test_ground_left_open_for_editing(self):
        """A file saved in Edit Mode opens with nothing lost; in a running Blender the artist is asked to finish first."""
        from gpu_mcp_bridge import ops_session
        ground = E.entity("Vale", "ground")
        bpy.context.view_layer.objects.active = ground
        ground.select_set(True)
        bpy.ops.object.mode_set(mode="EDIT")
        bm = bmesh.from_edit_mesh(ground.data)
        bm.verts.ensure_lookup_table()
        bm.verts[70].co.z += .4
        high = bm.verts[70].co.z
        bmesh.update_edit_mesh(ground.data)
        for call in (lambda: plan(change={}), lambda: E.op_world_state({"world": "Vale"})):
            with self.assertRaises(ops.OpError) as e:
                call()
            self.assertIn("Vale ground is open for editing", str(e.exception))
            self.assertEqual(ground.mode, "EDIT")
        path = str(Path(ops.WORKSPACE) / "left-open.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        r = ops_session.op_open_blend({"path": path, "discard": True})
        self.assertEqual(r["was_open_for_editing"], ["Vale ground"])
        ground = E.entity("Vale", "ground")
        self.assertEqual(ground.mode, "OBJECT")
        self.assertAlmostEqual(ground.data.vertices[70].co.z, high, 6)
        row = next(r for r in E.op_world_state({"world": "Vale"})["parts"] if r["id"] == "ground")
        self.assertIn("shape", row["edited"])
        self.assertEqual(plan(change={})["conflicts"], [])

    def test_a_failure_halfway_leaves_the_scene_as_it_was(self):
        real, n = E._put, [0]

        def breaks(*a):
            n[0] += 1
            if n[0] == 3:
                raise RuntimeError("disk full")
            return real(*a)
        ch = {"streams": [{"id": "brook", "shift": [-0.8, 0]}], "bridges": [{"id": "bridge", "times": {"width": 1.2}}]}
        before, had = prints(), counts()
        E._put = breaks
        try:
            with self.assertRaises(RuntimeError):
                apply(change=ch)
        finally:
            E._put = real
        self.assertEqual(n[0], 3)
        self.assertEqual((before, had), (prints(), counts()))
        apply(change=ch)


def slope(name="Slope"):
    me = bpy.data.meshes.new(name)
    me.from_pydata([(-40, -40, -3.2), (40, -40, 4.8), (40, 40, 4.8), (-40, 40, -3.2)], [], [(0, 1, 2, 3)])
    o = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(o)
    bpy.context.view_layer.update()
    return o


def values(o, name, kind=np.int32):
    return nums(o.data.attributes[name].data, "value", len(o.data.vertices), kind)


def spots(world, layer):
    """id -> world position, as Blender evaluates the instances."""
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    o = E.entity(world, layer)
    at = np.array([list(i.matrix_world.translation) for i in dg.object_instances if i.is_instance and i.parent and i.parent.original == o])
    ids = nums(o.data.attributes["id"].data, "value", len(o.data.vertices), np.int32)
    assert len(at) == len(ids), (len(at), len(ids))
    return dict(zip(ids.tolist(), at))


class Plants(Base):
    """One plant moved, one deleted and one added by hand, then the layer is made again."""

    def setUp(self):
        super().setUp()
        self.o = E.entity("Vale", "flowers")
        ids, at = values(self.o, "id"), coords(self.o)
        mid = np.argsort(np.hypot(at[:, 0] - 8, at[:, 1] - 10))  # dry ground, away from the bridge
        self.moved, self.gone, self.twin = (int(ids[k]) for k in mid[:3])
        bm = bmesh.new()
        bm.from_mesh(self.o.data)
        bm.verts.ensure_lookup_table()
        v, dead, src = (bm.verts[int(k)] for k in mid[:3])
        v.co.x += .3
        self.at = tuple(np.float32(v.co))
        new = bm.verts.new(src.co + mathutils.Vector((0, .4, 0)), src)
        self.extra = tuple(np.float32(new.co))
        bm.verts.remove(dead)
        bm.to_mesh(self.o.data)
        bm.free()

    def check(self):
        got = spots("Vale", "flowers")
        ids = values(self.o, "id")
        self.assertEqual(len(set(ids.tolist())), len(ids))
        self.assertEqual(tuple(np.float32(got[self.moved])), self.at)
        self.assertNotIn(self.gone, got)
        self.assertIn(self.twin, got)
        self.assertEqual(sum(tuple(np.float32(v)) == self.extra for v in got.values()), 1)
        return got

    def test_all_three_survive_and_the_rest_follows(self):
        self.assertEqual(E.op_world_state({"world": "Vale"})["parts"][[r["id"] for r in E.op_world_state({"world": "Vale"})["parts"]].index("flowers")]["by_hand"], {"moved": 1, "deleted": 1, "added": 1})
        self.assertEqual(plan(change={})["update"], {})
        was = coords(self.o).tolist()
        apply(change={"streams": [{"id": "brook", "shift": [-.5, 0]}], "layers": [{"id": "flowers", "times": {"density": 1.5}}]})
        got = self.check()
        self.assertGreater(len(got), 1.2 * len(was))
        apply(change={"streams": [{"id": "brook", "shift": [-.4, 0]}]})  # and again: what was done by hand is not forgotten
        self.check()
        apply(undo=True)
        apply(undo=True)  # every point as it was left by hand
        self.assertEqual(sorted(was), sorted(coords(self.o).tolist()))

    def test_ground_that_moves_under_it_is_asked_about(self):
        self.above = self.at[2] - ground_under("Vale", *self.at[:2])
        ch = {"hills": [{"id": "new", "at": list(map(float, self.at[:2])), "radius": 8, "height": 2}]}
        p = plan(change=ch)
        self.assertEqual([c["id"] for c in p["conflicts"]], ["flowers:yours"])
        self.assertIn("follow", p["conflicts"][0]["choices"])
        apply(change=ch, resolve={"flowers:yours": "follow"})
        z = spots("Vale", "flowers")[self.moved]
        self.assertLess(abs(z[2] - ground_under("Vale", z[0], z[1]) - self.above), 2e-3)
        self.assertGreater(z[2], self.at[2] + 1)

    def test_reset_makes_them_all_again(self):
        E.op_world_own({"world": "Vale", "action": "reset", "id": "flowers"})
        self.assertIn(self.gone, spots("Vale", "flowers"))

    def test_an_exact_number_does_not_replace_what_was_deleted(self):
        E.op_world_own({"world": "Vale", "action": "reset", "id": "flowers"})
        apply(change={"layers": [{"id": "flowers", "count": 60}]})
        o = E.entity("Vale", "flowers")
        gone = int(values(o, "id")[7])
        bm = bmesh.new()
        bm.from_mesh(o.data)
        bm.verts.ensure_lookup_table()
        bm.verts.remove(bm.verts[7])
        bm.to_mesh(o.data)
        bm.free()
        apply(change={"streams": [{"id": "brook", "shift": [-.3, 0]}]})
        got = spots("Vale", "flowers")
        self.assertEqual(len(got), 59)
        self.assertNotIn(gone, got)


    def test_a_tree_that_may_stay_is_not_pushed_out_by_a_new_one(self):
        apply(change={"layers": [{"id": "elm", "kind": "broadleaf", "density": 0.03, "spacing": 4, "clear": [{"at": [x, y], "radius": 5} for x in (-13, 13) for y in (-13, 0, 13)]}]})
        elms = lambda: {i: v.tolist() for i, v in spots("Vale", "elm").items()}
        was = elms()
        self.assertGreater(len(was), 30)
        apply(change={"layers": [{"id": "elm", "clear": []}]})
        now = elms()
        self.assertGreater(len(now), len(was) + 4)
        self.assertEqual([i for i in was if i not in now], [])
        q = np.array(list(now.values()))[:, :2]
        d = np.hypot(*(q[:, None] - q[None]).T) + np.eye(len(q)) * 99
        self.assertGreater(d.min(), 3.99)
        self.assertEqual(plan(change={})["update"], {})
        apply(undo=True)
        self.assertEqual(elms(), was)
        apply(redo=True)
        self.assertEqual(elms(), now)


class Back(Base):
    """Undo after hand work: what the change did goes back exactly, and nothing else is asked or lost."""

    BANK = {"streams": [{"id": "brook", "shift": [-0.6, 0]}]}

    def bump(self, x, y, high=0.8, wide=2.0):
        g = E.entity("Vale", "ground")
        at = coords(g)
        for i in np.flatnonzero(np.hypot(at[:, 0] - x, at[:, 1] - y) < wide).tolist():
            g.data.vertices[i].co.z += high

    def push(self, layer, x, y, by=.3):
        o = E.entity("Vale", layer)
        at = coords(o)
        i = int(np.hypot(at[:, 0] - x, at[:, 1] - y).argmin())
        o.data.vertices[i].co.x += by
        return int(values(o, "id")[i]), tuple(np.float32(o.data.vertices[i].co))

    def test_exact_after_sculpting_and_moving_a_plant(self):
        self.bump(5, 4)
        self.push("flowers", 8, 10)
        before = prints()
        apply(change=self.BANK)
        self.assertNotEqual(before, prints())
        path = str(Path(TMP.name) / "between.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        apply(undo=True)
        self.assertEqual({k for k, v in prints().items() if before.get(k) != v}, set())
        after = apply(redo=True)
        self.assertEqual(after["conflicts"], [])
        apply(undo=True)
        self.assertEqual({k for k, v in prints().items() if before.get(k) != v}, set())

    def test_a_change_after_an_undo_is_the_change_it_would_have_been(self):
        self.bump(5, 4)
        self.push("flowers", 8, 10)
        other = {"streams": [{"id": "brook", "shift": [0.5, 0]}]}
        path = str(Path(TMP.name) / "before.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        apply(change=other)
        want = prints()
        bpy.ops.wm.open_mainfile(filepath=path)
        apply(change=self.BANK)
        apply(undo=True)
        apply(change=other)
        self.assertEqual({k for k, v in prints().items() if want.get(k) != v}, set())

    def test_exact_after_a_thing_the_plants_avoid_was_moved(self):
        crate = box("Crate", (1, 1, 1), (8, 10, 2))
        apply(change={"layers": [{"id": "flowers", "avoid": [{"object": "Crate", "distance": 1}]}]})
        crate.location.x = 6
        before = prints()
        apply(change=self.BANK)
        apply(undo=True)
        self.assertEqual({k for k, v in prints().items() if before.get(k) != v}, set())

    def test_hand_work_done_after_the_change_stays(self):
        self.bump(5, 4)
        old = spots("Vale", "flowers")
        apply(change=self.BANK)
        self.bump(9, -9)
        who, where = self.push("flowers", 12, 12)
        g = coords(E.entity("Vale", "ground"))
        apply(undo=True)
        now = coords(E.entity("Vale", "ground"))
        made = nums(E.entity("Vale", "ground").data.attributes["made_z"].data, "value", len(now))
        for x, y in ((5, 4), (9, -9)):
            in_it = np.hypot(g[:, 0] - x, g[:, 1] - y) < 1.9
            self.assertLess(np.abs(now[in_it, 2] - made[in_it] - .8).max(), 1e-5)
        got = spots("Vale", "flowers")
        self.assertEqual(tuple(np.float32(got[who])), where)
        far = {i for i, v in old.items() if math.hypot(v[0] - 9, v[1] + 9) > 3 and i != who}
        self.assertGreater(len(far), 100)
        self.assertEqual({i for i in far if tuple(got.get(i, ())) != tuple(old[i])}, set())

    def test_exact_after_a_layer_was_removed(self):
        self.bump(5, 4)
        self.push("flowers", 8, 10)
        before = prints()
        p = plan(change={"layers": [{"id": "flowers", "remove": True}]})
        apply(change={"layers": [{"id": "flowers", "remove": True}]}, resolve={c["id"]: "take" for c in p["conflicts"]})
        self.assertIsNone(E.entity("Vale", "flowers"))
        apply(undo=True)
        self.assertEqual({k for k, v in prints().items() if before.get(k) != v}, set())

    def test_sculpting_let_go_for_a_new_grid_comes_back(self):
        self.bump(5, 4)
        before = coords(E.entity("Vale", "ground")).copy()
        apply(change={"resolution": 257}, resolve={"ground:shape": "take"})
        apply(undo=True)
        self.assertTrue(np.array_equal(before, coords(E.entity("Vale", "ground"))))

    def test_a_part_you_kept_is_not_asked_about_again(self):
        rail = E.entity("Vale", "bridge.rail_left")
        for v in rail.data.vertices[:4]:
            v.co.z += .2
        mine, wide = coords(rail).copy(), {"bridges": [{"id": "bridge", "times": {"width": 1.2}}]}
        apply(change=wide, resolve={"bridge.rail_left:shape": "keep", "bridge.rail_left:place": "keep"} if any(c["id"].endswith("place") for c in plan(change=wide)["conflicts"]) else {"bridge.rail_left:shape": "keep"})
        for way in ("undo", "redo", "undo"):
            self.assertEqual(plan(**{way: True})["conflicts"], [], way)
            apply(**{way: True})
            self.assertTrue(np.array_equal(mine, coords(rail)), way)

    def test_a_part_left_alone_stays_so_through_undo_and_redo(self):
        rail = E.entity("Vale", "bridge.rail_left")
        mine = coords(rail).copy()
        apply(change={"bridges": [{"id": "bridge", "times": {"width": 1.2}}]}, leave=["bridge.rail_left"])
        for way in ("undo", "redo", "undo"):
            self.assertEqual(plan(**{way: True})["conflicts"], [], way)
            apply(**{way: True})
            self.assertTrue(np.array_equal(mine, coords(rail)), way)


class ShapeKeys(Base):
    """Shape keys an artist adds to a generated part."""

    WIDE = {"bridges": [{"id": "bridge", "times": {"width": 1.2}}]}

    def seen(self, o):
        bpy.context.view_layer.update()
        ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
        me = ev.to_mesh()
        out = nums(me.vertices, "co", len(me.vertices) * 3).reshape(-1, 3).copy()
        ev.to_mesh_clear()
        return out

    def test_the_part_you_see_gets_the_new_width_and_keeps_the_key(self):
        o = E.entity("Vale", "bridge.frame")
        o.shape_key_add(name="Basis")
        sag = o.shape_key_add(name="Sag", from_mix=False)
        for i in range(0, len(o.data.vertices), 3):
            sag.data[i].co.z -= .25
        sag.value = 1
        sag.keyframe_insert("value", frame=1)
        row = next(r for r in E.op_world_state({"world": "Vale"})["parts"] if r["id"] == "bridge.frame")
        self.assertEqual(row["added_by_hand"], ["shape keys"])
        was = self.seen(o)
        p = plan(change=self.WIDE)
        self.assertEqual(p["conflicts"], [])
        self.assertTrue(any("shape key" in n and o.name in n for n in p["notes"]), p["notes"])
        apply(change=self.WIDE)
        now = self.seen(o)
        flat = coords(o)
        self.assertGreater(float(np.ptp(now[:, 1])), 1.1 * float(np.ptp(was[:, 1])))
        self.assertLess(np.abs((now - flat)[::3, 2] + .25).max(), 1e-5)
        self.assertLess(np.abs(np.delete(now - flat, np.s_[::3], 0)).max(), 1e-6)
        self.assertEqual(sag.value, 1)
        self.assertTrue(o.data.shape_keys.animation_data.action)
        apply(undo=True)
        self.assertLess(np.abs(self.seen(o) - was).max(), 1e-6)

    def test_a_key_changed_after_planning_makes_the_plan_stale(self):
        o = E.entity("Vale", "bridge.frame")
        o.shape_key_add(name="Basis")
        sag = o.shape_key_add(name="Sag", from_mix=False)
        p = plan(change=self.WIDE)
        sag.data[0].co.z -= 1
        with self.assertRaises(ops.OpError):
            E.op_world_apply({"world": "Vale", "plan": p["plan"], "change": self.WIDE})

    def test_a_changed_basis_is_asked_about(self):
        o = E.entity("Vale", "bridge.frame")
        basis = o.shape_key_add(name="Basis")
        basis.data[0].co.z -= 1
        self.assertIn("bridge.frame:shape", [c["id"] for c in plan(change=self.WIDE)["conflicts"]])

    def test_something_added_to_the_points_of_a_layer_is_asked_about(self):
        o = E.entity("Vale", "flowers")
        o.data.attributes.new("mood", "FLOAT", "POINT")
        self.assertIn("flowers:data", [c["id"] for c in plan(change={"streams": [{"id": "brook", "shift": [-0.6, 0]}]})["conflicts"]])


class Telling(Base):
    """What the tool says about the scene is what is in it."""

    def test_the_sky_is_there_until_somebody_takes_it_out(self):
        apply(change={"light": {"elevation": 30, "sky": True}})

        def row():
            return next(r for r in E.op_world_state({"world": "Vale"})["parts"] if r["id"] == "light.sky")
        self.assertNotIn("deleted_by_hand", row())
        self.assertNotIn("edited", row())
        self.assertEqual(row()["objects"], [bpy.context.scene.world.name])
        bpy.context.scene.world = None
        self.assertTrue(row()["deleted_by_hand"])

    def test_the_plan_says_how_many_stones_follow_the_bank(self):
        at = spots("Vale", "stones")
        ch = {"streams": [{"id": "brook", "shift": [-0.8, 0]}], "layers": [{"id": "flowers", "times": {"density": 1.2}}]}
        note = next(n for n in plan(change=ch)["notes"] if n.startswith("stones"))
        apply(change=ch)
        now = spots("Vale", "stones")
        stay = sum(i in now and np.abs(np.array(now[i])[:2] - np.array(v)[:2]).max() < 1e-6 for i, v in at.items())
        self.assertLess(stay, len(at))
        self.assertIn(f"{stay} of {len(at)}", note)


class Placement(Base):
    spec = None

    def setUp(self):
        super().setUp()
        slope()
        bpy.ops.mesh.primitive_ico_sphere_add(radius=.3, location=(0, 0, -30))
        bpy.context.object.name = "Stone"
        self.layer = {"id": "stones", "objects": ["Stone"], "surface": "Slope", "count": 100, "spacing": 1.0, "height": [0.2, 1000],
                      "clear": [{"at": [0, 0], "radius": 5}], "scale": [1, 1], "ground": False}

    def world(self, seed=4215, **a):
        apply(spec={"seed": seed, "layers": [{**self.layer, **a}]})
        return spots("Vale", "stones")

    def test_hundred_stones_on_the_handoff_slope(self):
        got = self.world()
        p = np.array(list(got.values()))
        self.assertEqual(len(p), 100)
        self.assertLess(np.abs(p[:, 2] - (p[:, 0] * .1 + .8)).max(), 2e-4)
        self.assertGreaterEqual(p[:, 2].min(), 0.2 - 2e-4)
        self.assertGreaterEqual(np.hypot(p[:, 0], p[:, 1]).min(), 5 - 2e-4)
        near = min(math.dist(a[:2], b[:2]) for a, b in itertools.combinations(p.tolist(), 2))
        self.assertGreaterEqual(near, 1 - 2e-4)
        bpy.ops.wm.read_homefile(use_empty=True)
        self.setUp()
        again = self.world()
        self.assertEqual({k: v.tolist() for k, v in got.items()}, {k: v.tolist() for k, v in again.items()})

    def test_another_seed_moves_them(self):
        a = self.world()
        b = self.world(seed=4216)
        self.assertNotEqual(sorted(map(tuple, a.values())), sorted(map(tuple, b.values())))

    def test_fewer_keeps_the_ones_that_stay(self):
        many = self.world()
        few = self.world(count=40)
        self.assertEqual(len(few), 40)
        self.assertTrue(all(np.array_equal(many[k], v) for k, v in few.items()))

    def test_a_turned_and_raised_slope(self):
        o = bpy.data.objects["Slope"]
        o.matrix_world = mathutils.Matrix.Translation((30, -12, 6)) @ mathutils.Matrix.Rotation(math.radians(40), 4, "Z")
        bpy.context.view_layer.update()
        got = self.world(clear=[])
        inv = o.matrix_world.inverted()
        local = np.array([inv @ mathutils.Vector(p) for p in got.values()])
        self.assertEqual(len(local), 100)
        self.assertLess(np.abs(local[:, 2] - (local[:, 0] * .1 + .8)).max(), 3e-4)

    def test_too_many_says_how_many_fit(self):
        p = plan(spec={"seed": 1, "layers": [{**self.layer, "count": 5000, "spacing": 3.0}]})
        c = p["conflicts"][0]
        self.assertEqual(c["kind"], "does_not_fit")
        self.assertIn("spacing", c["say"])
        self.assertTrue(100 < c["fits"] < 700)

    def test_missing_source_and_surface(self):
        self.refused("no object named", plan, spec={"seed": 1, "layers": [{**self.layer, "surface": "Nowhere"}]})
        self.refused("no object named", plan, spec={"seed": 1, "layers": [{**self.layer, "objects": ["Nothing"]}]})

    def test_one_of_a_thousand_becomes_an_object(self):
        got = self.world(count=1000, height=[-100, 100], clear=[])
        pick = sorted(got)[500]
        r = E.op_world_own({"world": "Vale", "action": "promote", "id": "stones", "instance": pick})
        o = bpy.data.objects[r["object"]]
        self.assertLess((o.matrix_world.translation - mathutils.Vector(got[pick])).length, 1e-4)
        rest = spots("Vale", "stones")
        self.assertEqual(set(rest), set(got) - {pick})
        self.assertTrue(all(np.array_equal(got[k], v) for k, v in rest.items()))
        o.data.vertices[0].co.z += 1
        self.assertNotEqual(o.data, bpy.data.objects["Stone"].data)
        o.location.x += 0.1
        bpy.context.view_layer.update()
        mine = sha(np.array(o.matrix_world, dtype=np.float32), coords(o))
        less = self.world(count=600, height=[-100, 100], clear=[])
        self.assertNotIn(pick, less)
        self.assertEqual(mine, sha(np.array(o.matrix_world, dtype=np.float32), coords(o)))
        s = E.op_world_state({"world": "Vale"})
        row = next(x for x in s["parts"] if x["id"] == "stones")
        self.assertEqual((row["instances"], row["prototypes"]), (len(less), 1))


class Fields(unittest.TestCase):
    """The land without Blender's help."""

    def test_two_tiles_meet(self):
        spec = M.clean({**SPEC, "streams": [{"id": "brook", "points": [[-40, 6], [0, 0], [40, -5]], "width": 3}]})
        ax = np.linspace(-24, 24, 193)
        a = M.land(spec, *np.meshgrid(ax - 24, ax))
        b = M.land(spec, *np.meshgrid(ax + 24, ax))
        self.assertLess(np.abs(a["z"][:, -1] - b["z"][:, 0]).max(), 0.001)
        self.assertLess(np.abs(a["shore"][:, -1] - b["shore"][:, 0]).max(), 0.001)

    def test_shore_is_metres_from_the_water(self):
        spec = M.clean({"seed": 1, "size": 40, "ground": {"relief": 0}, "ponds": [{"id": "p", "at": [0, 0], "radius": 6, "depth": 1, "ragged": 0}]})
        x = np.array([[0.0, 6, 9, 15]])
        self.assertLess(np.abs(M.land(spec, x, x * 0)["shore"] - [[-6, 0, 3, 9]]).max(), 0.01)

    def test_water_runs_down(self):
        spec = M.clean(SPEC)
        for w in M.waters(spec):
            self.assertLessEqual(float(np.diff(w["level"]).max()), 0)


if __name__ == "__main__":
    unittest.main(argv=["editable"] + (sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []), verbosity=1)
