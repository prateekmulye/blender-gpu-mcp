"""Blender-side proof for styles that can be swapped: how a place is built, its colours, how thick the plants stand, and its
light and weather are four separate choices, and none of them may move what the artist laid out or did by hand.

Everything is measured from the scene with this file's own sums, not from a tool's reply.

    "$BLENDER_PATH" -b --factory-startup --python-exit-code 1 --python tests/world_styles.py -- [TestClass ...]
"""
# proof: in-blender
import collections
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

import bpy
import mathutils
import mathutils.bvhtree
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from building_faults import Body
from gpu_mcp_bridge import building_math as B
from gpu_mcp_bridge import editable_math as M
from gpu_mcp_bridge import ops
from gpu_mcp_bridge import ops_building  # noqa: F401  (adds buildings and towns to a world)
from gpu_mcp_bridge import ops_editable as E
from gpu_mcp_bridge import town_math as T

TMP = tempfile.TemporaryDirectory()
ops.WORKSPACE = str(Path(TMP.name).resolve())
call = lambda op, **a: ops.OPS[op](a)


def apply(**a):
    """Plan it, and do it unless there is something to answer first."""
    p = call("world_plan", world="World", **a)
    return {**p, "changed": False} if p["conflicts"] else call("world_apply", world="World", **a, plan=p["plan"])


make = lambda **d: apply(spec=d)
change = lambda **d: apply(change=d)
LAND = {"size": 70, "resolution": 129, "seed": 5, "ground": {"relief": 3, "feature_size": 30}, "paths": [{"id": "way", "points": [[-30, -14], [0, -11], [30, -15]]}]}


def part(name):
    return E.entity("World", name)


def ours():
    """Every part of the world that has a mesh, by its id."""
    return {o[E.TAG].split("/")[-1]: o for o in bpy.data.objects if E.TAG in o and o.type == "MESH" and "/set." not in o[E.TAG]}


def suns():
    """Every lamp that stands in the scene as the sun of a world. ours() knows meshes only."""
    return [o.name for o in bpy.context.scene.objects if o.type == "LIGHT" and str(o.get(E.TAG, "")).endswith("/light.sun")]


def co(o):
    a = np.empty(len(o.data.vertices) * 3, np.float32)
    o.data.vertices.foreach_get("co", a)
    m = np.array(o.matrix_world)
    return a.reshape(-1, 3).astype(float) @ m[:3, :3].T + m[:3, 3]


def field(o, name, size=4, of="color"):
    a = o.data.attributes[name]
    v = np.empty(len(a.data) * size, np.float32)
    a.data.foreach_get(of, v)
    return v.reshape(-1, size) if size > 1 else v


def paint(o):
    return field(o, "tint")[:, :3]


def roles(o):
    return {m.get(E.TAG, m.name).split("/mat.")[-1] for m in o.data.materials if m}


def look_of(o):
    h = hashlib.sha256(np.array(o.matrix_world, np.float32).tobytes() + co(o).tobytes())
    for a in sorted(o.data.attributes, key=lambda a: a.name):
        if a.data_type in ("FLOAT_COLOR", "BYTE_COLOR"):
            h.update(a.name.encode() + field(o, a.name).tobytes())
    h.update(repr([m.name if m else None for m in o.data.materials]).encode())
    return h.hexdigest()


def everything():
    return {i: look_of(o) for i, o in ours().items()}


def prop(name="Hero", at=(4, -8, 1)):
    bpy.ops.mesh.primitive_monkey_add(location=at)
    o = bpy.context.object
    o.name = name
    return o


class Case(unittest.TestCase):
    def setUp(self):
        call("reset_scene")
        for o in list(bpy.data.objects):
            bpy.data.objects.remove(o)
        bpy.ops.outliner.orphans_purge(do_recursive=True)


class Paint(Case):
    """A change that only touches colours or materials has to reach the scene, and stop at what somebody painted."""

    def home(self, **more):
        call("building_make", id="a", at=[0, 0], style="house", **more)

    def test_a_new_colour_reaches_the_wall_and_goes_back(self):
        self.home()
        before, was = everything(), paint(part("a.front.1.wall")).mean(0)
        r = call("building_make", id="a", colors={"wall": "#2050c0"})
        now = paint(part("a.front.1.wall")).mean(0)
        self.assertGreater(now[2], 3 * now[0])
        self.assertLess(was[2], was[0])
        self.assertIn("a.front.1.wall", " ".join(map(str, r["updated"])))
        apply(undo=True)
        self.assertEqual(everything(), before)

    def test_a_colour_brighter_than_paint_can_be_is_still_ours(self):
        """Light and shade on a very bright colour go past white. What the mesh then holds is not what somebody painted."""
        make(**{**LAND, "seed": 400766, "buildings": [{"id": "b0", "style": "workshop", "at": [0, 8], "walls": "brick", "inside": "furnished", "colors": {"wall": "#8dee4e"}}]})
        before = everything()
        change(style={"construction": "stone"})
        r = change(style={"construction": None})
        self.assertEqual([n for n in r["notes"] if "painted" in n], [])
        self.assertEqual(everything(), before)

    def test_a_wall_painted_by_hand_stays_painted(self):
        self.home()
        o = part("a.front.1.wall")
        n = len(o.data.attributes["tint"].data)
        o.data.attributes["tint"].data.foreach_set("color", np.tile(np.array([0.9, 0.1, 0.9, 1], np.float32), n))
        mine = paint(o).copy()
        r = call("building_make", id="a", colors={"wall": "#2050c0"})
        np.testing.assert_array_equal(paint(part("a.front.1.wall")), mine)
        self.assertGreater(paint(part("a.back.1.wall")).mean(0)[2], 0.3)
        self.assertTrue(any("painted" in n and "wall" in n for n in r["notes"]), r["notes"])

    def test_another_material_on_the_same_shape_arrives(self):
        self.home(walls="stone")
        call("building_make", id="a", walls="brick")
        self.assertIn("brick", roles(part("a.left.1.wall")))
        self.assertNotIn("masonry", roles(part("a.left.1.wall")))

    def test_a_material_of_your_own_stays(self):
        self.home()
        mine = bpy.data.materials.new("Mine")
        part("a.front.1.wall").data.materials[0] = mine
        call("building_make", id="a", colors={"wall": "#2050c0"})
        self.assertEqual(part("a.front.1.wall").data.materials[0], mine)

    def test_leave_and_protect_hold_for_paint_too(self):
        self.home()
        was = look_of(part("a.front.1.wall"))
        r = apply(change={"buildings": [{"id": "a", "colors": {"wall": "#2050c0"}}]}, leave=["a.front.1.wall"])
        self.assertTrue(r["changed"], r)
        self.assertEqual(look_of(part("a.front.1.wall")), was)
        back = look_of(part("a.back.1.wall"))
        call("world_own", world="World", id="a.back.1.wall", action="protect")
        ask = {"buildings": [{"id": "a", "colors": {"wall": "#c02020"}}]}
        r = change(**ask)
        self.assertFalse(r["changed"], r)
        self.assertEqual([c["about"] for c in r["conflicts"]], [["a.back.1.wall"]])
        r = apply(change=ask, resolve={r["conflicts"][0]["id"]: "keep"})
        self.assertTrue(r["changed"], r)
        self.assertEqual(look_of(part("a.back.1.wall")), back)

    def test_a_season_reaches_every_plant(self):
        make(**LAND, season="summer", layers=[{"id": "oaks", "kind": "oak", "count": 4}, {"id": "turf", "kind": "grass", "density": 0.2}])
        green = field(part("oaks.0"), "shade")[field(part("oaks.0"), "leaf", 1, "value") > 0][:, :3].mean(0)
        change(season="autumn")
        o = part("oaks.0")
        gold = field(o, "shade")[field(o, "leaf", 1, "value") > 0][:, :3].mean(0)
        self.assertGreater(green[1], green[0])
        self.assertGreater(gold[0], gold[1])


    def test_moss_painted_by_hand_stays_and_the_stone_under_it_still_follows(self):
        """A stone has two paints: its own colour and what lies on it. Each is somebody's own or ours for itself."""
        for mine, other in (("cover", "tint"), ("tint", "cover")):
            with self.subTest(mine):
                self.setUp()
                make(**LAND, season="summer", style={"palette": "moss"}, layers=[{"id": "stones", "kind": "rock", "count": 12}])
                o = part("stones.0")
                was = field(o, other).copy()
                v = field(o, mine)
                v[: len(v) // 3] = (0.8, 0.1, 0.6, 1)
                o.data.attributes[mine].data.foreach_set("color", v.ravel())
                v = field(o, mine).copy()
                r = change(season="winter", style={"palette": "asphalt"})
                np.testing.assert_array_equal(field(part("stones.0"), mine), v)
                self.assertGreater(np.abs(field(part("stones.0"), other) - was).max(), 0.02)
                self.assertTrue(any("painted" in n and "stones" in n for n in r["notes"]), r["notes"])
                change(layers=[{"id": "stones", "size": 1.7}])
                self.assertGreater(((np.abs(field(part("stones.0"), mine)[:, :3] - (0.8, 0.1, 0.6)) < 0.01).all(1)).sum(), len(v) // 4)

    def test_a_leaf_colour_painted_by_hand_stays(self):
        make(**LAND, season="summer", layers=[{"id": "oaks", "kind": "oak", "count": 4}])
        o = part("oaks.0")
        v = field(o, "shade")
        v[::5] = (0.8, 0.1, 0.6, 1)
        o.data.attributes["shade"].data.foreach_set("color", v.ravel())
        v = field(o, "shade").copy()
        ask = {"season": "autumn"}  # fewer leaves, and others
        r = change(**ask)
        self.assertFalse(r["changed"], r)
        (c,) = r["conflicts"]
        self.assertIn("painted", c["say"])
        np.testing.assert_array_equal(field(part("oaks.0"), "shade"), v)
        apply(change=ask, resolve={c["id"]: "keep"})
        np.testing.assert_array_equal(field(part("oaks.0"), "shade"), v)
        self.assertGreater(field(part("oaks.1"), "shade")[field(part("oaks.1"), "leaf", 1, "value") > 0][:, 0].mean(), 0.9 * field(part("oaks.1"), "shade")[field(part("oaks.1"), "leaf", 1, "value") > 0][:, 1].mean())

    def test_paint_very_close_to_the_made_colour_is_still_yours(self):
        """A light touch may come near what the next season would have brought. It is somebody's all the same."""
        for off in (0.01, 0):  # and also when it is just that colour
            make(**LAND, season="spring", layers=[{"id": "stones", "kind": "rock", "count": 12}])
            o = part("stones.0")
            v = field(o, "cover")
            v[:, :3] = E.MOSS["summer"]
            v[:, 2] += off
            o.data.attributes["cover"].data.foreach_set("color", v.ravel())
            v = field(o, "cover").copy()
            for ask in ({"season": "summer", "style": {"palette": "asphalt"}}, {"season": "summer", "style": {"palette": None}}, {"season": "winter"}, {"season": "autumn", "style": {"palette": "sand"}}):
                change(**ask)
                np.testing.assert_array_equal(field(part("stones.0"), "cover"), v, str((off, ask)))

    def test_a_wall_painted_nearly_as_it_was_is_still_yours(self):
        self.home(colors={"wall": "#808080"})
        o = part("a.front.1.wall")
        v = field(o, "tint")
        v[:, 0] += 0.012
        o.data.attributes["tint"].data.foreach_set("color", v.ravel())
        v = field(o, "tint").copy()
        for c in ("#838383", "#828080", "#2050c0"):
            call("building_make", id="a", colors={"wall": c}, walls="brick" if c == "#828080" else "plaster")
            np.testing.assert_array_equal(field(part("a.front.1.wall"), "tint"), v, c)

    def test_undo_of_a_style_leaves_no_paint_behind_that_counts_as_yours(self):
        make(**LAND, season="spring", layers=[{"id": "stones", "kind": "rock", "count": 12}, {"id": "oaks", "kind": "oak", "count": 4}])
        change(style={"palette": "sand"}, season="summer")
        apply(undo=True)
        r = change(style={"palette": "asphalt"}, season="winter")
        self.assertTrue(r["changed"], r)
        self.assertEqual([n for n in r["notes"] if "paint" in n], [])

    def test_a_wall_painted_by_hand_is_not_made_again_without_a_word(self):
        self.home()
        o = part("a.front.1.wall")
        n = len(o.data.attributes["tint"].data)
        o.data.attributes["tint"].data.foreach_set("color", np.tile(np.array([0.9, 0.1, 0.9, 1], np.float32), n))
        r = apply(change={"buildings": [{"id": "a", "bay": 3.7, "bays": [5, 3]}]})
        self.assertFalse(r["changed"], r)
        self.assertEqual([c["about"] for c in r["conflicts"]], [["a.front.1.wall"]])


class Construction(Case):
    """Built another way: the same rooms, bays, doors and windows in the same places on the same ground."""
    TOWN = {**LAND, "size": 110, "towns": [{"id": "town", "at": [0, 8], "layout": "street", "houses": 6}], "buildings": [{"id": "shrine", "style": "temple", "at": [-38, -30]}, {"id": "mill", "style": "workshop", "at": [36, -34], "turn": 20}]}

    def lots(self):
        spec = E._book(bpy.data.collections["World"])["spec"]
        return {q["id"]: (q["at"], q["turn"], q["level"], q["plan"].plot(), (q["plan"].nx, q["plan"].ny, q["plan"].bay, q["plan"].storeys, q["plan"].high, q["plan"].inset, q["plan"].floor), [q["plan"].half(i) for i in range(q["plan"].storeys)], self.doorways(q["plan"])) for q in T.site(spec).lots}

    def doorways(self, plan):
        """Every outer door: its bay, middle, width and height."""
        rows = [(side, st, plan.opening(side, st, i)) for st in range(plan.storeys) for side in ("front", "back", "left", "right") for i in range(len(plan.side(side, st)[3]))]
        return [(side, st, h["k"], *(round(float(h[k]), 6) for k in ("at", "w", "hi"))) for side, st, h in rows if h and h["kind"] == "door"]

    def holes(self):
        """Where every door and window stands, measured on the mesh: the middle of its box along the wall."""
        out = {}
        for i, o in ours().items():
            if i.endswith((".door", ".window", ".openings")):
                p = co(o)
                out[i] = ((p.min(0) + p.max(0)) / 2)[:2]
        return out

    def test_every_construction_keeps_the_plan(self):
        hero = prop()
        make(**self.TOWN)
        ground, lots, holes, own = co(part("ground")).tobytes(), self.lots(), self.holes(), look_of(hero)
        way = field(part("ground"), "path", 1, "value").copy()
        self.assertGreater(len(holes), 15)
        for name in B.CONSTRUCTIONS:
            r = change(style={"construction": name})
            self.assertTrue(r["changed"], (name, r))
            self.assertEqual(co(part("ground")).tobytes(), ground, name)
            np.testing.assert_array_equal(field(part("ground"), "path", 1, "value"), way)
            if name in ("stone", "adobe"):  # only a frame can carry an upper floor that hangs over: it stands flush there
                for k, (at, turn, level, _, built, _, doors) in self.lots().items():
                    self.assertEqual((at, turn, level, built[:5], built[6], doors), (*lots[k][:3], lots[k][4][:5], lots[k][4][6], lots[k][6]), (name, k))
                    self.assertEqual(built[5], max(lots[k][4][5], 0), (name, k))
            else:
                self.assertEqual(self.lots(), lots, name)
            now = self.holes()
            self.assertEqual({k for k in now if not k.startswith("town")}, {k for k in holes if not k.startswith("town")}, name)
            for k in now:
                if not k.startswith("town"):  # a town's openings are one mesh to a house, and its hoods and shutters differ
                    self.assertLess(np.abs(now[k] - holes[k]).max(), 0.45, (name, k))
            self.assertEqual(look_of(hero), own)
            self.assertEqual({o.name for o in bpy.data.objects if E.TAG not in o}, {"Hero"})

    def test_thick_walls_leave_every_window_and_door_open(self):
        make(**{**LAND, "buildings": [{"id": "tower", "style": "pagoda", "at": [0, 8]}, {"id": "tight", "style": "house", "at": [-22, 12], "bays": [3, 2], "bay": 1.5, "storeys": 2}]})
        for name in B.CONSTRUCTIONS:
            change(style={"construction": name})
            r = call("building_check", world="World")
            self.assertEqual([p["say"] for p in r["problems"]], [], name)

    def test_two_constructions_are_really_different(self):
        make(**{**LAND, "buildings": [{"id": "a", "style": "house", "at": [0, 5]}]})
        seen = {}
        for name in B.CONSTRUCTIONS:
            change(style={"construction": name})
            seen[name] = {r for i, o in ours().items() if i.startswith("a.") for r in roles(o)}
        self.assertEqual(len({frozenset(v) for v in seen.values()}), len(seen), seen)
        self.assertIn("adobe", seen["adobe"])
        self.assertIn("panel", seen["hull"])
        self.assertIn("sheet", seen["industrial"])
        self.assertFalse(seen["hull"] & {"timber", "timber_upright", "board", "board_upright", "straw", "masonry", "tile"}, seen["hull"])

    def test_back_to_none_and_undo_give_the_same_bytes(self):
        make(**{**LAND, "buildings": [{"id": "a", "style": "cottage", "at": [0, 5], "inside": "furnished"}]})
        before = everything()
        change(style={"construction": "hull"})
        self.assertNotEqual(everything(), before)
        change(style={"construction": None})
        self.assertEqual(everything(), before)
        change(style={"construction": "adobe"})
        swapped = everything()
        apply(undo=True)
        self.assertEqual(everything(), before)
        apply(redo=True)
        self.assertEqual(everything(), swapped)

    def test_what_the_artist_said_wins(self):
        make(**{**LAND, "buildings": [{"id": "a", "style": "house", "at": [-12, 5], "cover": "thatch", "colors": {"wall": "#2050c0"}}, {"id": "hero", "style": "house", "at": [12, 5], "construction": "own"}]})
        hero = {i: v for i, v in everything().items() if i.startswith("hero.")}
        change(style={"construction": "joinery", "palette": "sand"})
        self.assertIn("straw", roles(part("a.roof.tiles")))
        wall = paint(part("a.front.1.wall")).mean(0)
        self.assertGreater(wall[2], 2 * wall[0])
        self.assertEqual({i: v for i, v in everything().items() if i.startswith("hero.")}, hero)

    def test_one_building_or_town_can_be_built_its_own_way(self):
        make(**{**LAND, "size": 110, "style": {"construction": "adobe"}, "buildings": [{"id": "a", "style": "house", "at": [-30, 25]}, {"id": "b", "style": "house", "at": [30, 25], "construction": "hull"}],
                "towns": [{"id": "t", "at": [0, -8], "layout": "street", "houses": 3, "construction": "timber_frame", "lots": {"2": {"construction": "joinery"}}}]})
        has = lambda pre: {r for i, o in ours().items() if i.startswith(pre) for r in roles(o)}
        self.assertIn("adobe", has("a."))
        self.assertIn("panel", has("b."))
        self.assertNotIn("adobe", has("b.") | has("t."))
        ways = {q["id"]: q["plan"].s["door"] for q in T.site(E._book(bpy.data.collections["World"])["spec"]).lots if q["town"]}
        self.assertEqual(ways["t.2"], "lattice")
        self.assertNotIn("lattice", [v for k, v in ways.items() if k != "t.2"])
        self.assertIn("gilt", has("t.2."))  # the ends of its ridge, which no other house here has

    def test_a_way_of_its_own_is_given_back_with_null(self):
        make(**{**LAND, "size": 110, "style": {"construction": "adobe"}, "towns": [{"id": "t", "at": [0, -8], "layout": "street", "houses": 3}]})
        call("building_make", world="World", id="a", style="house", at=[-30, 25])
        was = everything()
        for house in ("a", "t.2"):
            self.assertTrue(call("building_make", world="World", id=house, construction="hull")["changed"], house)
            self.assertNotEqual(everything(), was, house)
            self.assertTrue(call("building_make", world="World", id=house, construction=None)["changed"], house)
            self.assertEqual(everything(), was, house)
        call("town_make", world="World", id="t", construction="stone")
        self.assertNotEqual(everything(), was)
        call("town_make", world="World", id="t", construction=None)
        self.assertEqual(everything(), was)

    def test_a_hand_changed_part_is_kept_or_asked_about(self):
        make(**{**LAND, "buildings": [{"id": "a", "style": "house", "at": [0, 5]}]})
        leaf = part("a.front.1.0.leaf1")
        leaf.rotation_euler.z += 0.7
        bpy.context.view_layer.update()
        was = np.array(leaf.matrix_world).round(6)
        beam = part("a.front.1.timbers")
        beam.location.z += 0.4
        bpy.context.view_layer.update()
        ask = {"style": {"construction": "adobe"}}
        r = change(**ask)
        self.assertFalse(r["changed"])
        self.assertEqual([c["about"][0] for c in r["conflicts"]], ["a.front.1.timbers"])
        name = beam.name
        r = apply(change=ask, resolve={r["conflicts"][0]["id"]: "keep"})
        self.assertTrue(r["changed"], r)
        self.assertIn(name, bpy.data.objects)
        self.assertTrue(np.allclose(np.array(part("a.front.1.0.leaf1").matrix_world).round(6)[:3, :3], was[:3, :3], atol=1e-5))

    def test_rooms_stay_the_same_rooms(self):
        make(**{**LAND, "buildings": [{"id": "a", "style": "house", "at": [0, 5], "inside": "furnished"}]})
        spec = lambda: E._book(bpy.data.collections["World"])["spec"]
        rooms = lambda: [(r.name, r.use, r.cells) for r in T.site(spec()).lots[0]["plan"].inside.rooms()]
        was = rooms()
        for name in B.CONSTRUCTIONS:
            r = change(style={"construction": name})
            self.assertTrue(r["changed"], (name, r))
            self.assertEqual(rooms(), was, name)
            r = call("building_check", id="a")
            self.assertTrue(r["ok"], (name, r))

    def test_smaller_rooms_and_lost_windows_are_said(self):
        """Thick walls take from the rooms. That is no secret: the reply gives the floor area before and after, and names each window there is no space for."""
        make(**{**LAND, "buildings": [{"id": "a", "style": "house", "at": [-14, 8], "inside": "rooms"}, {"id": "b", "style": "house", "at": [14, 8], "bays": [3, 3], "bay": 2.0, "storeys": 3, "inset": 0.6}]})
        plans = lambda: {q["id"]: q["plan"] for q in T.site(E._book(bpy.data.collections["World"])["spec"]).lots}
        windows = lambda p: {(side, st, h["k"]) for st in range(p.storeys) for side in ("front", "back", "left", "right") for i in range(len(p.side(side, st)[3])) if (h := p.opening(side, st, i)) and h["kind"] == "window"}
        area = lambda p: sum(r.area for r in p.inside.rooms())
        was, less = plans(), 0
        for name in B.CONSTRUCTIONS:
            with self.subTest(name):
                notes = change(style={"construction": name})["notes"]
                now = plans()
                said = [n for n in notes if "rooms get smaller" in n]
                if area(now["a"]) < area(was["a"]) * 0.99:
                    self.assertIn(f"a from {area(was['a']):.0f} to {area(now['a']):.0f} m2", said[0])
                else:
                    self.assertEqual(said, [])
                gone = {(i, *w) for i in was for w in windows(was[i]) - windows(now[i])}
                told = " ".join(n for n in notes if "no space for a window" in n)
                self.assertEqual(gone, {g for g in gone if f"{g[0]} {g[1]}.{g[2] + 1}.{g[3]}" in told})
                self.assertEqual(bool(gone), bool(told))
                less += len(gone)
                apply(undo=True)
                self.assertEqual(windows(plans()["a"]), windows(was["a"]))
        self.assertGreater(less, 0)

    def test_a_construction_that_does_nothing_says_so(self):
        r = call("building_make", id="s", style="stall", at=[0, 5], construction="stone")
        self.assertIn("s: has open walls", " ".join(r["notes"]))
        r = call("building_make", id="t", style="temple", at=[20, 5], construction="joinery")
        self.assertIn("t: its style is built this way already", " ".join(r["notes"]))
        r = call("building_make", id="u", style="house", at=[-20, 5], construction="stone")
        self.assertNotIn("construction", " ".join(r["notes"]))

    def test_a_town_of_hulls_has_no_wood_or_cobbles(self):
        """Its square, stalls, benches and barrels are of metal as well, in the same places, and what was there comes back."""
        make(**{**LAND, "size": 110, "towns": [{"id": "t", "at": [0, 8], "layout": "market", "houses": 4}]})
        before, places = everything(), {i: tuple(o.location) for i, o in ours().items() if i.startswith("t.")}
        worn = lambda: {r for i, o in ours().items() if i.startswith("t.") for r in roles(o)}
        self.assertLessEqual({"paving", "board", "timber"}, worn())
        change(style={"construction": "hull"})
        self.assertFalse(worn() & {"timber", "timber_upright", "board", "board_upright", "straw", "masonry", "tile", "paving"}, worn())
        things = {i for i in places if len(i.split(".")) == 2 and not i.split(".")[1][0].isdigit()}
        self.assertGreater(len(things), 5)
        self.assertEqual({i: tuple(ours()[i].location) for i in things}, {i: places[i] for i in things})
        change(style={"construction": None})
        self.assertEqual(everything(), before)

    def test_stone_and_metal_houses_of_a_town_keep_the_hue_of_stone_and_metal(self):
        for name in ("stone", "industrial", "hull"):
            self.setUp()
            make(**{**LAND, "size": 160, "style": {"construction": name}, "towns": [{"id": "t", "at": [0, 0], "layout": "street", "houses": 12}]})
            site = T.site(E._book(bpy.data.collections["World"])["spec"])
            own = np.array(B.CONSTRUCTIONS[name]["colors"]["wall"])
            walls = [q["plan"].colors["wall"] / own for q in site.lots if q["plan"].way]
            self.assertGreater(len(walls), 6)
            for w in walls:
                self.assertLess(np.ptp(w) / w.mean(), 0.06, (name, w))

    def test_a_hull_is_no_cottage_inside(self):
        """The rooms and their things stay where they are, but there are no beams, boards, fire or flower pots on a chimney."""
        make(**{**LAND, "buildings": [{"id": "a", "style": "house", "at": [0, 5], "bays": [4, 3], "storeys": 1, "inside": "furnished", "lit": 1.0}]})
        name = "a.inside.1.ceiling"
        built = lambda: {i for i in ours() if i.endswith((".wall", ".floor", ".door", ".leaf1", ".ceiling", ".stairs", ".hearth"))}
        under = lambda: np.ptp(co(part(name))[:, 2])
        beams, inside = under(), built()
        change(style={"construction": "hull"})
        self.assertEqual(built(), inside)
        self.assertGreater(beams, 0.1)
        self.assertLess(under(), 0.1)
        self.assertIn("bulb", roles(part(name)), "light strips")
        self.assertNotIn("shade", roles(part("a.inside.hearth")), "a flame")
        self.assertEqual(roles(part("a.chimney")), {"panel"})
        floors = [o for i, o in ours().items() if i.endswith(".floor") and ".inside." in i]
        self.assertGreater(len(floors), 2)
        for o in floors:
            n = len(o.data.polygons)
            self.assertLess(n, np.prod(o.dimensions[:2]) * 2 + 60, "plates are large, boards are many")

    def test_metal_covers_every_part_of_a_roof(self):
        """A half-hipped roof is wider above than at the top of its lower slope. Look straight down on all of it."""
        for how, metal in (("industrial", "sheet"), ("hull", "panel")):
            with self.subTest(how):
                self.setUp()
                call("building_make", id="a", at=[0, 0], style="temple", construction=how, roof="hipgable")
                corners, faces = [], []
                for i, o in ours().items():
                    if i == "a.roof.tiles":
                        p, slot = co(o), next(n for n, m in enumerate(o.data.materials) if m and m.get(E.TAG, "").endswith(f"/mat.{metal}"))
                        faces += [[len(corners) + v for v in f.vertices] for f in o.data.polygons if f.material_index == slot]
                        corners += p.tolist()
                metal_only = mathutils.bvhtree.BVHTree.FromPolygons(corners, faces)
                used = np.array(corners)[sorted({v for f in faces for v in f})]
                (x0, y0, _), (x1, y1, top) = used.min(0), used.max(0)
                bare = [(x, y) for x in np.linspace(x0 + 0.1, x1 - 0.1, 90) for y in np.linspace(y0 + 0.1, y1 - 0.1, 61) if metal_only.ray_cast((x, y, top + 5), (0, 0, -1))[0] is None]
                self.assertLess(len(bare), 0.005 * 90 * 61, bare[::40])

    def test_ribs_end_at_the_walls_of_a_narrower_storey(self):
        call("building_make", id="a", at=[0, 0], style="pagoda", bays=[6, 6], bay=2.5, storeys=2, inset=3, inside="rooms", construction="hull")
        q = part("a.inside.2.ceiling")
        wall = np.vstack([co(o) for i, o in ours().items() if i.startswith("a.") and ".2.wall" in i])
        self.assertLessEqual(np.abs(co(q)[:, :2]).max(0)[0], np.abs(wall[:, :2]).max(0)[0])
        self.assertLessEqual(np.abs(co(q)[:, :2]).max(0)[1], np.abs(wall[:, :2]).max(0)[1])

    def test_a_stall_stays_a_stall(self):
        make(**{**LAND, "buildings": [{"id": "s", "style": "stall", "at": [0, 5]}]})
        was = set(ours())
        change(style={"construction": "adobe"})
        self.assertEqual(set(ours()), was)

    def test_a_doorway_that_thick_walls_make_narrower_is_named(self):
        wide = lambda: {i.partition(".")[0]: round(float(np.ptp(co(o)[:, 0])), 2) for i, o in ours().items() if i.endswith(".front.1.door")}
        make(**{**LAND, "buildings": [{"id": "tea", "style": "teahouse", "at": [0, 5], "bays": [2, 2]}, {"id": "home", "style": "house", "at": [20, 5]}]})
        says = " ".join(call("world_plan", world="World", change={"style": {"construction": "stone"}})["notes"])
        self.assertRegex(says, r"doorways? get narrower: tea front from 1\.82 to 1\.61 m")
        self.assertNotIn("home front", says)  # that one keeps its size
        self.assertNotIn("narrower", " ".join(call("world_plan", world="World", change={"style": {"construction": "joinery"}})["notes"]))

    def test_a_doorway_that_gets_wider_is_not_called_narrower(self):
        """Compared with the building as it stood, and not with the one its style would have without any construction."""
        make(**{**LAND, "buildings": [{"id": "w", "style": "workshop", "at": [0, 5], "bays": [2, 2]}], "style": {"construction": "stone"}})
        wide = lambda: max(float(np.ptp(co(o)[:, 0])) for i, o in ours().items() if i.startswith("w.front.1.") and i.endswith(".door"))
        before = wide()
        notes = change(style={"construction": "industrial"})["notes"]
        self.assertGreater(wide(), before)
        self.assertNotIn("narrower", " ".join(notes))

    def test_a_centimetre_too_narrow_is_refused_too(self):
        """The reply leaves out what is under 2 cm. The refusal does not."""
        make(**{**LAND, "buildings": [{"id": "a", "style": "house", "at": [0, 5], "bays": [3, 2], "bay": 1.6, "storeys": 2, "inset": 0.415, "door": "lattice", "openings": {"front.2.-1": "door"}}]})
        plan = T.site(E._book(bpy.data.collections["World"])["spec"]).lots[0]["plan"]
        wide = plan.opening("front", 1, 0)
        self.assertEqual(wide["kind"], "door")
        self.assertTrue(0.8 < wide["w"] < 0.815, wide["w"])
        before = everything()
        with self.assertRaisesRegex(ops.OpError, r"doorway.*0\.(79|80) m"):
            change(style={"construction": "hull"})
        self.assertEqual(everything(), before)

    def test_furniture_that_is_taken_out_is_named(self):
        make(**{**LAND, "buildings": [{"id": "a", "style": "cottage", "at": [0, 5], "inside": "furnished"}]})
        things = lambda: {i for i in ours() if ".inside." in i}
        before = things()
        notes = " ".join(change(style={"construction": "stone"})["notes"])
        gone = {i for i in before - things() if any(k in i for k in ("sofa", "chest", "rug", "nightstand", "bed", "chair", "table", "shelf", "wardrobe"))}
        self.assertTrue(gone)
        said = notes.partition("furniture, which is taken out: ")[2]
        self.assertTrue(all(i in said for i in gone) if len(gone) <= 6 else f"and {len(gone) - 6} more" in said, (gone, notes))

    def test_furniture_that_was_kept_is_not_said_to_be_taken_out(self):
        make(**{**LAND, "buildings": [{"id": "a", "style": "cottage", "at": [0, 5], "inside": "furnished"}]})
        style = {"style": {"construction": "stone"}}
        gone = [k for k in call("world_plan", world="World", change=style)["notes"] if "taken out: " in k][0].partition("taken out: ")[2].split(", ")
        o = part(gone[0])
        o["note"] = "keep me"
        got = answer("keep", change=style)
        self.assertIn(gone[0] + ":remove", got["asked"])
        self.assertIn(o.name, bpy.context.scene.objects)
        self.assertNotIn(gone[0], " ".join(n for n in got["notes"] if "taken out: " in n))

    def test_furniture_that_goes_is_named_though_an_answer_nobody_asked_for_says_keep(self):
        make(**{**LAND, "buildings": [{"id": "a", "style": "cottage", "at": [0, 5], "inside": "furnished"}]})
        style = {"style": {"construction": "stone"}}
        said = lambda got: [k for k in got["notes"] if "taken out: " in k][0]
        want = said(call("world_plan", world="World", change=style))
        first = want.partition("taken out: ")[2].split(", ")[0]
        got = call("world_plan", world="World", change=style, resolve={f"{first}:remove": "keep"})
        self.assertIn("is not a conflict here", " ".join(got["notes"]))
        self.assertIn(first, got["remove"])
        self.assertEqual(said(got), want)

    def test_a_porthole_sits_in_a_plain_plate(self):
        """The seams of the wall's metal would not meet those of a plate of its own."""
        make(**{**LAND, "buildings": [{"id": "a", "style": "house", "at": [0, 5]}], "style": {"construction": "hull"}})
        panes = [o for i, o in ours().items() if i.startswith("a.") and i.endswith(".window")]
        self.assertGreater(len(panes), 4)
        self.assertEqual([o.name for o in panes if "panel" in roles(o)], [])

    def test_a_file_for_other_programs_says_what_it_cannot_hold(self):
        make(**{**LAND, "buildings": [{"id": "a", "style": "house", "at": [0, 5]}], "style": {"construction": "stone"}})
        names = [o.name for i, o in ours().items() if i.startswith("a.front")]
        said = " ".join(call("export_gltf", output=str(Path(ops.WORKSPACE) / "a.glb"), objects=names)["warnings"])
        self.assertIn("surface_bake", said)
        self.assertIn("bricks, joints and seams", said)
        self.assertNotIn("bricks, joints", " ".join(call("export_gltf", output=str(Path(ops.WORKSPACE) / "g.glb"), objects=[part("ground").name])["warnings"]))

    def test_no_doorway_gets_too_narrow_to_walk_through(self):
        make(**{**LAND, "buildings": [{"id": "hut", "style": "house", "at": [0, 5], "bays": [1, 2], "bay": 1.6}]})
        before = everything()
        with self.assertRaises(ops.OpError) as e:
            change(style={"construction": "stone"})
        self.assertRegex(str(e.exception), r"buildings\[hut\].*doorway.*0\.58 m.*construction \"own\"")
        self.assertEqual(everything(), before)

    def test_too_narrow_for_thick_walls_is_said_and_the_advice_works(self):
        make(**{**LAND, "buildings": [{"id": "a", "style": "shed", "at": [0, 5], "bays": [2, 1], "bay": 2.0, "inside": "rooms"}]})
        before = everything()
        with self.assertRaises(ops.OpError) as e:
            change(style={"construction": "adobe"})
        self.assertIn("a", str(e.exception))
        self.assertIn('construction "own"', str(e.exception))
        self.assertEqual(everything(), before)
        self.assertTrue(change(style={"construction": "adobe"}, buildings=[{"id": "a", "construction": "own"}])["changed"])
        self.assertEqual({i: v for i, v in everything().items() if i.startswith("a.")}, {i: v for i, v in before.items() if i.startswith("a.")})


class Bodies(unittest.TestCase):
    """Every style built every way, looked at from outside as one body: nothing through the roof, no two faces in one
    plane, none that shows its back, and the outer doors as wide and high as they were."""

    def look(self, styles):
        for s in styles:
            for way in (None, *B.CONSTRUCTIONS):
                with self.subTest(style=s, construction=way):
                    b = Body(style=s, construction=way)
                    self.assertEqual({k: v for k, v in b.through_the_roof().items() if v > 0.03 and not k.endswith(".frame")}, {}, "through the roof")  # boards along the verge stand up beside the tiles
                    self.assertEqual({k: v for k, v in b.doubled(same=True).items() if v > 0.07 and "bracket" not in k}, {}, "in one plane")
                    back = {k: v for k, v in b.inside_out().items() if not k[0].endswith((".tiles", ".frame", ".ridge")) or v > 90}
                    self.assertLess(sum(back.values()), 12, back)

    def test_a_sign_hangs_under_the_roof_of_a_porch(self):
        for way in (None, *B.CONSTRUCTIONS):
            for more in ({}, {"storeys": 2}, {"height": 2.3}, {"plinth": 0}):
                with self.subTest(way=way, more=more):
                    b = Body(style="shop", construction=way, porch="front", **more)
                    self.assertIn("sign", b.names)
                    self.assertEqual({k: v for k, v in b.through_the_roof(0.04).items() if k == "sign"}, {})
                    at = b.co[sorted({i for f, face in enumerate(b.faces) if b.part(f) == "sign" for i in face})]
                    self.assertGreater(at[:, 2].min() - b.plan.floor, 1.0 if "height" in more else 1.3)  # a low house has a low porch

    def test_a_small_hull_keeps_its_end_walls_under_its_roof(self):
        for s in ("workshop", "house", "shop"):
            for bay in (1.4, 1.6, 1.71, 1.85, 2.0, 2.6):
                for bays in ([3, 1], [1, 1], [2, 2]):
                    with self.subTest(style=s, bay=bay, bays=bays):
                        b = Body(style=s, construction="hull", bay=bay, bays=bays)
                        self.assertEqual({k: round(v, 3) for k, v in b.through_the_roof(0.05).items() if v > 0.03 and not k.endswith(".frame")}, {})

    def test_an_end_that_comes_off_its_beam_is_seen(self):
        """The check itself: one face alone hangs in the air as well, unless it is a leaf in a box of flowers."""
        b = Body(style="cottage", construction="timber_frame")
        self.assertEqual(b.loose(), [])
        alone = [fs[0] for fs in b.pieces() if len(fs) == 1]
        leaves = [f for f in alone if b.leaf(f)]
        ends = [f for f in alone if not b.leaf(f) and b.part(f).endswith(".timbers")]
        self.assertTrue(leaves and ends)
        b.co[b.faces[ends[0]]] += (0, 0, 9)
        self.assertEqual(len(b.loose()), 1)

    def test_temples_and_houses(self):
        self.look(("temple", "cottage", "barn", "shed"))

    def test_towers_and_shops(self):
        self.look(("pagoda", "teahouse", "townhouse"))

    def test_large_ones(self):
        self.look(("house", "workshop", "shop", "apartment"))

    def test_no_piece_hangs_in_the_air(self):
        for s in B.STYLES:
            for way in (None, *B.CONSTRUCTIONS):
                for more in ({}, {"storeys": 2, "inset": 0.5}):
                    with self.subTest(style=s, construction=way, **more):
                        self.assertEqual(Body(style=s, construction=way, **more).loose(), [])

    def test_where_a_storey_steps_in_no_two_faces_lie_in_one_plane(self):
        for s in ("house", "cottage", "workshop", "townhouse"):
            for way in (None, *B.CONSTRUCTIONS):
                for inset in (0.3, 0.6):
                    with self.subTest(style=s, construction=way, inset=inset):
                        b = Body(style=s, construction=way, storeys=2, inset=inset)
                        self.assertEqual({k: v for k, v in b.doubled(same=True).items() if v > 0.07}, {})
                        back = {k: v for k, v in b.inside_out().items() if not k[0].endswith((".tiles", ".frame", ".ridge")) and k[1] != "wall" or v > 90}  # the flowers on a sill are single leaves
                        self.assertLess(sum(back.values()), 12, back)

    def test_walls_that_carry_themselves_do_not_hang_over(self):
        for way in ("stone", "adobe"):
            self.assertEqual(Body(style="house", construction=way).plan.inset, 0, way)
            self.assertEqual(Body(style="house", construction=way, inset=-0.2).plan.inset, -0.2, way)  # asked for by name
        self.assertEqual(Body(style="house", construction="timber_frame").plan.inset, -0.28)

    def test_the_corners_of_a_hull_are_closed(self):
        for s in ("house", "temple"):
            b = Body(style=s, construction="hull")
            for st in range(b.plan.storeys):
                a, c = b.plan.half(st)
                for x, y in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
                    d = mathutils.Vector((-x, -y, 0)).normalized()
                    at = mathutils.Vector((x * a, y * c, b.plan.floor + (st + 0.5) * b.plan.high))
                    hit = b.tree.ray_cast(at - d * 0.6, d)
                    self.assertGreater((hit[0] - at).dot(-d), 0.1, (s, st, x, y))


class Palette(Case):
    PLACE = {**LAND, "buildings": [{"id": "a", "style": "house", "at": [0, 8]}], "layers": [{"id": "oaks", "kind": "oak", "count": 4}, {"id": "cherry", "kind": "blossom", "count": 2}, {"id": "turf", "kind": "grass", "density": 0.3}, {"id": "stones", "kind": "rock", "count": 9}]}

    def test_only_colours_change(self):
        make(**self.PLACE)
        before, shape = everything(), {i: co(o).tobytes() for i, o in ours().items()}
        ground, grass = field(part("ground"), "ground")[:, :3].mean(0), paint(part("turf.0")).mean(0)
        petals = field(part("cherry.0"), "shade").copy()
        for name in E.PALETTES:
            change(style={"palette": name})
            self.assertEqual({i: co(o).tobytes() for i, o in ours().items()}, shape, name)
            self.assertGreater(np.abs(field(part("ground"), "ground")[:, :3].mean(0) - ground).max(), 0.01, name)
            pink = petals[:, 0] > petals[:, 1] * 1.15
            np.testing.assert_allclose(field(part("cherry.0"), "shade")[pink], petals[pink], atol=1e-6)
        change(style={"palette": "sand"})
        dry = paint(part("turf.0")).mean(0)
        self.assertGreater(dry[0] / dry[1], 1.2 * grass[0] / grass[1])
        dust = field(part("stones.0"), "cover")[:, :3].mean(0)
        self.assertGreater(dust[0], dust[1] * 1.2, "sand lies on the stones, not moss")
        change(style=None)
        self.assertEqual(everything(), before)

    def test_a_path_can_be_seen_in_every_palette(self):
        make(**self.PLACE)
        for name in E.PALETTES:
            change(style={"palette": name})
            c, way = field(part("ground"), "ground")[:, :3], field(part("ground"), "path", 1, "value")
            bright = lambda rows: float((c[rows].mean(0) @ [0.2126, 0.7152, 0.0722]))
            on, off = bright(way > 0.95), bright(way < 0.05)
            self.assertGreater(max(on / off, off / on), 1.4, name)

    def test_painted_ground_stays_painted(self):
        make(**self.PLACE)
        o = part("ground")
        c = field(o, "ground")
        c[1000:1100] = (1, 0, 1, 1)
        o.data.attributes["ground"].data.foreach_set("color", c.ravel())
        change(style={"palette": "asphalt"})
        now = field(part("ground"), "ground")
        np.testing.assert_allclose(now[1000:1100], c[1000:1100], atol=1e-6)
        self.assertGreater(np.abs(now[2000:3000] - c[2000:3000]).max(), 0.02)


class Density(Case):
    PLACE = {**LAND, "layers": [{"id": "turf", "kind": "grass", "density": 0.3}, {"id": "ferns", "kind": "fern", "density": 0.05, "spacing": 1.5}, {"id": "oaks", "kind": "oak", "count": 5}]}

    def standing(self, name):
        o = part(name)
        ids = np.empty(len(o.data.vertices), np.int32)  # too large for a float to tell apart
        o.data.attributes["id"].data.foreach_get("value", ids)
        return dict(zip(ids.tolist(), co(o).round(4).tolist())) if len(o.data.vertices) else {}

    def test_thicker_than_plants_can_stand_is_said(self):
        make(**self.PLACE)
        self.assertNotIn("as thick as", " ".join(change(style={"density": 1.2})["notes"]))
        make(**{**LAND, "layers": [{"id": "ferns", "kind": "fern", "density": 0.2, "spacing": 1.5}]})
        says = " ".join(change(style={"density": 3})["notes"])
        self.assertRegex(says, r"ferns .*as thick as .*1\.5 m")
        self.assertRegex(says, r"0\.\d+ .*instead of 0\.6")
        self.assertIn("as thick as", " ".join(change(style={"density": 4})["notes"]))
        self.assertNotIn("as thick as", " ".join(change(style={"palette": "sand"})["notes"]))

    def test_fewer_are_some_of_the_same(self):
        make(**self.PLACE)
        full = {k: self.standing(k) for k in ("turf", "ferns", "oaks")}
        change(style={"density": 0.4})
        few = {k: self.standing(k) for k in full}
        self.assertEqual(len(few["oaks"]), round(0.4 * len(full["oaks"])))  # a layer given by number is thinned by number
        self.assertLessEqual(few["oaks"].items(), full["oaks"].items())
        for k in ("turf", "ferns"):
            self.assertTrue(0.25 * len(full[k]) < len(few[k]) < 0.55 * len(full[k]), (k, len(few[k]), len(full[k])))
            self.assertLessEqual(few[k].items(), full[k].items())
        change(style={"density": 1})
        self.assertEqual({k: self.standing(k) for k in full}, full)
        self.assertNotIn("style", E._book(bpy.data.collections["World"])["spec"])

    def test_none_is_another_wish_than_almost_none(self):
        """Both are too few to tell apart by the number, so the layer has to be looked at again."""
        make(**self.PLACE)
        key = lambda i: E._book(bpy.data.collections["World"])["parts"][i]["key"]
        change(style={"density": 1e-9})
        few = key("turf")
        change(style={"density": 0})
        self.assertNotEqual(key("turf"), few)

    def test_none_and_more(self):
        make(**self.PLACE)
        n = len(self.standing("turf"))
        change(style={"density": 1.5})
        self.assertGreater(len(self.standing("turf")), 1.2 * n)
        change(style={"density": 0})
        self.assertEqual((len(self.standing("turf")), len(self.standing("oaks"))), (0, 0))

    def test_no_plants_means_none_also_where_few_were_asked_for(self):
        """One candidate of this land has a rank so low that the smallest density still takes it."""
        make(size=16000, resolution=129, seed=2, ground={"relief": 0}, layers=[{"id": "turf", "kind": "grass", "density": 1e-6, "spacing": 500}], style={"density": 0})
        self.assertEqual(len(self.standing("turf")), 0)
        change(style=None)
        self.assertGreater(len(self.standing("turf")), 20)

    def test_no_plants_means_none_also_in_a_wood_with_years(self):
        wood = {"layers": [{"id": "pines", "kind": "pine", "density": 0.03, "spacing": 3}], "ecology": [{"id": "wood", "year": 60, "start": "bare", "seeds": 10}]}
        make(**LAND, **wood)
        before = everything()
        self.assertGreater(len(self.standing("pines")), 10)
        r = change(style={"density": 0})
        self.assertEqual(len(self.standing("pines")), 0)
        self.assertTrue(r["changed"])
        change(style={"density": None})
        self.assertEqual(everything(), before)

    def test_a_moved_tree_grows_older_after_the_density_changed(self):
        """What the wood looked like is remembered while Blender is open, and may not be taken for that of another density."""
        make(**LAND, layers=[{"id": "pines", "kind": "pine", "density": 0.03, "spacing": 3}], ecology=[{"id": "wood", "year": 40, "start": "grown"}], style={"density": 0.3})
        kept = []
        for f in (0.3, 2.0):
            change(style={"density": f})
            part("pines").data.vertices[0].co.x += 0.6
            E.MADE.clear()
            change(ecology=[{"id": "wood", "year": 60}])
            change(ecology=[{"id": "wood", "year": 40}])
            kept.append({k for k, v in E.MADE.items() if set(v) == {"id", "born"}})
        self.assertTrue(kept[0] and kept[1])
        self.assertEqual(kept[0] & kept[1], set())

    def test_a_plant_moved_by_hand_stays(self):
        make(**self.PLACE)
        change(style={"density": 0.5})
        o = part("ferns")
        i = o.data.attributes["id"].data[3].value
        o.data.vertices[3].co.x += 0.9
        mine = self.standing("ferns")[i]
        change(style={"density": 1.0})
        self.assertAlmostEqual(self.standing("ferns")[i][0], mine[0], 3)


class Mood(Case):
    PLACE = {**LAND, "buildings": [{"id": "a", "style": "house", "at": [0, 8]}]}

    def test_a_mood_sets_light_and_weather_and_nothing_else(self):
        make(**self.PLACE)
        before = everything()
        spec = lambda: E._book(bpy.data.collections["World"])["spec"]
        for name, row in E.MOODS.items():
            r = change(style={"mood": name})
            self.assertTrue(r["changed"], (name, r))
            self.assertEqual({k: spec()["light"][k] for k in row["light"]}, {k: v if isinstance(v, (bool, str)) else float(v) for k, v in row["light"].items()})
            self.assertEqual("weather" in spec(), bool(row["weather"]), name)
            strip = lambda d: {i: v for i, v in d.items() if i != "light.sun"}
            self.assertEqual(strip(everything()), strip(before))
            self.assertIsNotNone(part("light.sun"))
        self.assertNotIn("style", spec())  # light and weather are where they always are, to be changed further

    def test_a_plan_for_a_mood_does_not_hold_after_a_slider_of_the_weather_was_moved(self):
        """A dry mood takes the weather away, and with it what somebody set by hand, so the plan has to say it and be about that."""
        make(**self.PLACE, weather={"rain": 0.5})
        ask = {"style": {"mood": "golden_evening"}}
        p = call("world_plan", world="World", change=ask)
        slider = next(g for g in bpy.data.node_groups if str(g.get(E.TAG, "")).endswith("/weather")).nodes["Rain"].outputs[0]
        slider.default_value = 0.9
        with self.assertRaises(ops.OpError):
            call("world_apply", world="World", change=ask, plan=p["plan"])
        p = call("world_plan", world="World", change=ask)
        self.assertTrue(any("Rain" in n and "0.9" in n and "by hand" in n for n in p["notes"]), p["notes"])
        call("world_apply", world="World", change=ask, plan=p["plan"])

    def test_an_add_on_from_before_styles_stops_at_a_styled_world(self):
        """It only knows a newer world by a list it has never heard of; otherwise it would colour the ground its own way."""
        make(**LAND)
        old = lambda: [k for k, v in json.loads(bpy.data.collections["World"][E.BOOK])["spec"].items() if k not in M.DEFAULTS and v and isinstance(v, list) and all(isinstance(x, dict) and "id" in x for x in v)]
        self.assertEqual(old(), [])
        change(style={"palette": "sand"})
        self.assertEqual(old(), ["styles"])
        self.assertNotIn("styles", call("world_state", world="World")["description"])
        change(style=None)
        self.assertEqual(old(), [])

    def test_what_is_said_beside_it_wins(self):
        make(**self.PLACE, style={"mood": "dusk_after_rain"}, light={"elevation": 33}, weather={"wind": 12})
        spec = E._book(bpy.data.collections["World"])["spec"]
        self.assertEqual((spec["light"]["elevation"], spec["weather"]["wind"], spec["weather"]["rain"]), (33.0, 12.0, float(E.MOODS["dusk_after_rain"]["weather"]["rain"])))

    def test_morning_and_evening_are_two_different_lights(self):
        """The morning is higher, whiter and stronger, so nobody takes one for the other."""
        make(**self.PLACE)
        sun = lambda: (part("light.sun").data.energy, part("light.sun").data.color[2] / part("light.sun").data.color[0], (part("light.sun").matrix_world.to_3x3() @ mathutils.Vector((0, 0, 1))).z, *(part("light.sun").matrix_world.to_3x3() @ mathutils.Vector((0, 0, 1))).to_2d().normalized())
        change(style={"mood": "clear_morning"})
        morning = sun()
        change(style={"mood": "golden_evening"})
        evening = sun()
        self.assertGreater(morning[1], 1.3 * evening[1])
        self.assertGreater(morning[2], 1.3 * evening[2])
        self.assertGreater(morning[3], 0.8)
        self.assertLess(evening[3], -0.8)  # it rises in the east and sets in the west, with north along Y
        change(style={"mood": "desert_noon"})
        self.assertLess(sun()[4], -0.3)  # and stands in the south at noon
        change(style={"mood": "golden_evening"}, light={"direction": 100})
        self.assertGreater(sun()[3], 0.8)

    def test_orbit_is_a_black_sky_with_stars(self):
        make(buildings=[{"id": "lab", "style": "workshop", "at": [0, 0], "inside": "furnished"}], style={"construction": "hull", "palette": "station", "mood": "orbit"})
        s = bpy.context.scene
        for o in ours().values():
            o.hide_render = True
        bpy.data.objects.remove(prop())
        cam = bpy.data.objects.new("Eye", bpy.data.cameras.new("Eye"))
        s.collection.objects.link(cam)
        s.camera, cam.rotation_euler = cam, (1.9, 0, 0.4)
        s.render.engine, s.cycles.samples, s.render.resolution_x, s.render.resolution_y, s.view_settings.view_transform = "CYCLES", 4, 480, 270, "Raw"
        s.render.image_settings.file_format, s.render.filepath = "PNG", str(Path(TMP.name) / "sky.png")
        s.render.film_transparent = False
        bpy.ops.render.render(write_still=True)
        img = bpy.data.images.load(s.render.filepath)
        v = np.array(img.pixels[:], np.float32).reshape(-1, 4)[:, :3].max(1)
        self.assertLess(np.median(v), 0.01)
        self.assertGreater((v > 0.1).sum(), 20)
        self.assertLess((v > 0.1).mean(), 0.05)


class Whole(Case):
    def test_four_places_from_new_words_and_seeds(self):
        """No name of a place is known to the tool: four descriptions, each with two seeds, and each swapped to the style of the next."""
        looks = [{"construction": "joinery", "palette": "moss", "density": 1.3, "mood": "clear_morning"}, {"construction": "industrial", "palette": "asphalt", "density": 0.2, "mood": "dusk_after_rain"},
                 {"construction": "adobe", "palette": "sand", "density": 0.3, "mood": "desert_noon"}, {"construction": "hull", "palette": "station", "density": 0, "mood": "orbit"}]
        for seed in (77, 4021):
            for n, look in enumerate(looks):
                self.setUp()
                hero = prop(at=(3, -9, 5))
                make(**{**LAND, "seed": seed, "buildings": [{"id": "main", "style": "teahouse", "at": [0, 6]}, {"id": "side", "style": "workshop", "at": [18, 6], "turn": -20}], "layers": [{"id": "turf", "kind": "grass", "density": 0.2}, {"id": "stones", "kind": "rock", "count": 8}]}, style=look)
                ground, own = co(part("ground")).tobytes(), look_of(hero)
                r = change(style=looks[(n + 1) % 4])
                self.assertTrue(r["changed"], r)
                self.assertEqual((co(part("ground")).tobytes(), look_of(hero)), (ground, own))

    def test_each_choice_is_checked(self):
        make(**LAND)
        for bad in ({"construction": "lego"}, {"palette": "neon"}, {"mood": "party"}, {"density": -1}, {"density": 9}, {"density": True}, {"colour": "red"}, "adobe", [1], {"construction": ["adobe"]}):
            with self.assertRaises(ops.OpError, msg=bad):
                change(style=bad)
        with self.assertRaises(ops.OpError):
            call("building_make", world="World", id="x", at=[0, 0], construction="lego")

    def test_a_choice_can_be_left_out_of_a_change(self):
        make(**{**LAND, "buildings": [{"id": "a", "style": "house", "at": [0, 8]}]})
        r = call("world_plan", world="World", change={"style": {"construction": "adobe"}, "season": "winter"})
        self.assertTrue(any(k.startswith("a.") for k in [*r["create"], *r["update"]]))
        apply(change={"style": {"construction": "adobe"}, "season": "winter"}, without=["style"])
        spec = E._book(bpy.data.collections["World"])["spec"]
        self.assertEqual((spec["season"], "style" in spec), ("winter", False))

    def test_a_new_ground_carries_nothing_of_yours(self):
        make(**LAND)
        r = call("world_state", world="World")
        self.assertNotIn("added_by_hand", str(r), r)
        part("ground").data.uv_layers["UVMap"].uv[5].vector = (0.123, 0.9)
        self.assertIn("UVMap", str(call("world_state", world="World")))


def answer(said, **a):
    """Do it and give every question the same answer. What was asked is returned too."""
    say = {}
    for _k in range(5):
        p = call("world_plan", world="World", **a, resolve=say)
        if not p["conflicts"]:
            break
        say.update({c["id"]: said if said in c["choices"] else c["choices"][0] for c in p["conflicts"]})
    return {**call("world_apply", world="World", **a, resolve=say, plan=p["plan"]), "asked": say}


def standing(name):
    """All that an artist can have done to one part, read from what stands in the scene under its name."""
    got = [o for o in bpy.context.scene.objects if o.name.split(".0")[0] == name]
    out = []
    for o in got:
        me = o.data
        face = np.empty(len(me.polygons), np.int32)
        me.polygons.foreach_get("material_index", face)
        mark = lambda x: hashlib.sha256(repr(x).encode()).hexdigest()[:8]
        out.append({"shape": mark(co(o).round(5).tolist()), "colours": mark(field(o, "tint").tolist()), "faces": mark([o.material_slots[i].material.name for i in face]),
                    "own": [x.value for a in me.attributes if a.name == "rust" for x in a.data][:4], "weights": mark([[(g.group, round(g.weight, 4)) for g in v.groups] for v in me.vertices]),
                    "modifiers": [m.name for m in o.modifiers], "keys": [k.name for k in me.shape_keys.key_blocks] if me.shape_keys else [], "place": mark(np.array(o.matrix_world).round(5).tolist())})
    return out


def _dab(o):
    a = o.data.attributes["tint"]
    v = field(o, "tint")
    v[::3] = (0.9, 0.1, 0.9, 1)
    a.data.foreach_set("color", v.ravel())


def _dress(o):
    o.data.materials.append(bpy.data.materials.new("Mine"))
    for f in list(o.data.polygons)[:6]:
        f.material_index = len(o.data.materials) - 1


def _keys(o):
    o.shape_key_add(name="Basis")
    o.shape_key_add(name="Bulge").data[2].co.z += 0.2


HANDS = {"paint": _dab, "material": _dress, "data": lambda o: o.data.attributes.new("rust", "FLOAT", "POINT").data[2].__setattr__("value", 0.7),
         "weights": lambda o: o.vertex_groups.new(name="Damp").add([0, 2, 4], 0.7, "REPLACE"), "modifier": lambda o: o.modifiers.new("Soft", "BEVEL"), "keys": _keys,
         "vertex": lambda o: o.data.vertices[3].co.__setattr__("z", o.data.vertices[3].co.z + 0.07), "move": lambda o: o.location.__setattr__("x", o.location.x + 0.13),
         "protection": lambda o: E.op_world_own({"world": "World", "action": "protect", "id": o[E.TAG].split("/")[-1]})}
HOUSE = {"size": 40, "resolution": 129, "seed": 3, "ground": {"relief": 1}, "light": {"elevation": 30}, "buildings": [{"id": "a", "at": [0, 0], "style": "house"}], "style": {"construction": "timber_frame"}}


class Hands(unittest.TestCase):
    """What somebody did to a building outlives a swap, or is asked about, and every way back brings it back whole."""

    def start(self):
        bpy.ops.wm.read_homefile(use_empty=True)
        return answer("take", spec=HOUSE)["revision"]

    def shield(self, ident):
        return E._book(E._root("World"))["parts"][ident].get("protect", [])

    def walk(self, kinds):
        # a wall that gets another shape, tiles that are taken away, and a wall that only gets another colour
        cases = {"another": ("a.front.1.wall", {"style": {"construction": "adobe"}}), "gone": ("a.roof.tiles", {"style": {"construction": "adobe"}}),
                 "colour": ("a.front.1.wall", {"buildings": [{"id": "a", "colors": {"wall": "#2050c0"}}]})}
        for case, (ident, ask) in cases.items():
            for kind in kinds:
                do = HANDS[kind]
                for said in ("keep", "take"):
                    with self.subTest(case=case, kind=kind, said=said):
                        n = self.start()
                        o = part(ident)
                        name = o.name
                        do(o)
                        bpy.context.view_layer.update()
                        before, shield = standing(name), self.shield(ident)
                        got = answer(said, change=ask)
                        there = standing(name)
                        if case == "gone" or case == "another" and kind not in ("move", "modifier"):
                            self.assertTrue([k for k in got["asked"] if k.startswith(ident + ":")], "nobody was asked")
                        if said == "keep" and case != "colour" and got["asked"]:
                            self.assertEqual(there, before)
                        for way, want in (({"undo": True}, before), ({"redo": True}, there), ({"back_to": n}, before), ({"undo": True}, there), ({"undo": True}, before)):
                            if "back_to" in way:  # the step before the change has the number it got from the undo
                                way = {"back_to": n}
                            step = answer(said, **way)
                            n = step["revision"] if "undo" in way else n
                            now = standing(name)
                            self.assertEqual(now, want, way)
                        self.assertEqual(len(now), 1)
                        self.assertEqual(self.shield(ident), shield)

    def test_paint_materials_and_data_through_every_kind_of_change(self):
        self.walk(["paint", "material", "data"])

    def test_weights_modifiers_and_shape_keys_through_every_kind_of_change(self):
        self.walk(["weights", "modifier", "keys"])

    def test_shape_place_and_protection_through_every_kind_of_change(self):
        self.walk(["vertex", "move", "protection"])

    def test_a_wall_you_kept_does_not_turn_to_brick_later(self):
        """It was asked about once and stays what it is, also when a colour changes after that."""
        self.start()
        o = part("a.front.1.wall")
        o.data.vertices[3].co.z += 0.07
        before = roles(o)
        answer("keep", change={"buildings": [{"id": "a", "walls": "brick"}]})
        self.assertEqual(roles(o), before)
        got = answer("take", change={"buildings": [{"id": "a", "colors": {"wall": "#2050c0"}}]})
        self.assertEqual(roles(o), before)
        self.assertIn("kept", " ".join(x for x in got["notes"] if o.name in x))
        for _k in range(2):
            answer("take", undo=True)
            self.assertEqual(roles(part("a.front.1.wall")), before)
        answer("take", change={"buildings": [{"id": "a", "colors": {"wall": "#2050c0"}}]})  # it is what it is described as again, so it takes part again
        self.assertEqual(roles(part("a.front.1.wall")), before)

    def test_a_mood_gives_the_sun_and_sky_back_as_you_had_set_them(self):
        for said_mood in ("orbit", "golden_evening"):
            n = self.start()
            sun, sky = part("light.sun"), bpy.context.scene.world
            sun.data.energy = 9
            sun.rotation_euler.x += 0.2
            next(x for x in sky.node_tree.nodes if x.type == "BACKGROUND").inputs["Strength"].default_value = 0.4
            look = lambda: (part("light.sun").data.energy, tuple(part("light.sun").data.color), tuple(part("light.sun").rotation_euler), E._sky_look(bpy.context.scene.world).split()[0] and [
                round(x.inputs["Strength"].default_value, 5) for x in bpy.context.scene.world.node_tree.nodes if x.type == "BACKGROUND"])
            before = look()
            answer("take", change={"style": {"mood": said_mood}})
            after = look()
            self.assertNotEqual(after, before)
            for way in ({"undo": True}, {"redo": True}, {"undo": True}):
                answer("take", **way)
                self.assertEqual(look(), after if "redo" in way else before, (said_mood, way))
            n = E._book(E._root("World"))["revision"]
            answer("take", change={"style": {"mood": said_mood}})
            answer("take", back_to=n)
            self.assertEqual(look(), before)

    def test_a_sun_that_was_taken_away_comes_back_as_you_had_set_it(self):
        """Also where other changes came before or after the one that took it, and where a mood had gone over it first."""
        look = lambda: (part("light.sun").data.energy, tuple(part("light.sun").data.color), tuple(part("light.sun").location), tuple(part("light.sun").rotation_euler))
        for steps in ([{"light": None}], [{"style": {"mood": "orbit"}}, {"light": None}], [{"weather": {"wind": 3}}, {"light": None}], [{"light": None}, {"weather": {"wind": 3}}], [{"style": {"mood": "orbit"}}, {"weather": {"wind": 3}}, {"light": None}]):
            with self.subTest([list(x) for x in steps]):
                self.start()
                change(style={"mood": "golden_evening"})
                sun = part("light.sun")
                sun.data.energy, sun.location.z = 9, sun.location.z + 3
                sun.rotation_euler.x += 0.2
                before, n = look(), E._book(E._root("World"))["revision"]
                self.assertEqual(suns(), [sun.name])
                for x in steps:
                    answer("take", change=x)
                self.assertEqual(suns(), [])
                answer("take", back_to=n)
                self.assertEqual(look(), before)
                answer("take", undo=True)
                self.assertEqual(suns(), [])
                answer("take", redo=True)
                self.assertEqual(look(), before)

    def test_an_older_version_does_not_undo_a_step_that_holds_your_work(self):
        book = lambda: json.loads(E._root("World")[E.BOOK])
        self.start()
        change(weather={"wind": 2})
        self.assertNotIn("kept_by_hand", json.dumps(book()))
        part("light.sun").data.energy = 9
        answer("take", change={"light": None})
        self.assertIn("kept_by_hand", E._unknown(book()["history"][-1]["spec"]))
        self.assertNotIn("kept_by_hand", book()["spec"])

    def test_your_own_object_with_the_same_mesh_is_named(self):
        self.start()
        o = part("a.front.1.wall")
        mine = bpy.data.objects.new("My wall", o.data)
        bpy.context.scene.collection.objects.link(mine)
        p = call("world_plan", world="World", change={"buildings": [{"id": "a", "colors": {"wall": "#2050c0"}}]})
        self.assertTrue([x for x in p["notes"] if "My wall" in x], p["notes"])

    def test_what_nobody_touched_goes_without_a_question(self):
        """Ripples, leaves, wind, cars, people and fish hang on modifiers of the world itself. Those are not the artist's."""
        ops.OPS["reset_scene"]({})
        make(**{**LAND, "size": 120, "ground": {"relief": 1}, "paths": [], "buildings": [{"id": "a", "style": "house", "at": [0, 0]}]})
        change(ponds=[{"id": "tarn", "at": [30, 0], "radius": 9, "depth": 1.6}], streams=[{"id": "brook", "points": [[-50, -24], [50, -24]], "width": 3}], rings=[{"id": "stone", "drops": [[0, -24, 10, 1]]}], weather={"wind": 6, "rain": 0.5}, routes=[{"id": "lane", "kind": "paved", "width": 7, "from": [-50, 24], "to": [50, 24]}, {"id": "walk", "kind": "trail", "width": 2, "from": [-50, 40], "to": [50, 40]}],
               layers=[{"id": "oaks", "kind": "oak", "count": 2}, {"id": "turf", "kind": "grass", "density": 0.2}])
        r = change(traffic=[{"id": "cars", "count": 1, "on": ["lane"]}], people=[{"id": "folk", "count": 2, "on": ["walk"]}], animals=[{"id": "koi", "kind": "fish", "count": 2, "size": 0.4}])
        self.assertEqual(r["conflicts"], [])
        self.assertLessEqual({"brook", "lane", "oaks", "turf", "cars", "folk", "koi"}, {i.split(".")[0] for i in ours()})
        for ident, kind in (("cars", "traffic"), ("folk", "people"), ("koi", "animals"), ("tarn", "ponds"), ("oaks", "layers"), ("turf", "layers"), ("stone", "rings"), ("brook", "streams"), ("lane", "routes"), ("walk", "routes"), ("a", "buildings")):
            with self.subTest(ident):
                self.assertEqual(change(**{kind: [{"id": ident, "remove": True}]})["conflicts"], [])
                self.assertNotIn(ident, {i.split(".")[0] for i in ours()})

    def test_colours_that_were_deleted_come_back_with_the_next(self):
        self.start()
        o = part("a.front.1.wall")
        o.data.attributes.remove(o.data.attributes["tint"])
        answer("take", change={"buildings": [{"id": "a", "colors": {"wall": "#2050c0"}}]})
        self.assertIn("tint", o.data.attributes)


if __name__ == "__main__":
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    out = unittest.main(argv=["world_styles", *args], verbosity=2, exit=False)
    sys.exit(not out.result.wasSuccessful())
