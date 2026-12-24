"""Blender-side proof for a shot built from linked assets: nothing in an asset file is changed or taken for the
shot's own, no edit is reported that Blender would drop on the next open, and an editable world treats a linked
building as something that stands on its ground.

    "$BLENDER_PATH" -b --factory-startup --python-exit-code 1 --python tests/linked.py -- [TestClass ...]
"""
# proof: in-blender
import hashlib
import math
import sys
import unittest
from pathlib import Path

import bpy
import mathutils
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import editable as T
from editable import E, TMP, apply, coords, ground_under, plan, prints, spots
from gpu_mcp_bridge import bridge, ops

ASSET = Path(TMP.name) / "assets" / "shrine.blend"


def call(op, **args):
    return bridge.handle({"id": 1, "op": op, "args": args})


def make_asset(wide=1.0):
    """A small shrine: two posts, a roof and an armature with a banner, in one collection."""
    bpy.ops.wm.read_homefile(use_empty=True)
    c = bpy.data.collections.new("Shrine")
    bpy.context.scene.collection.children.link(c)
    wood = bpy.data.materials.new("Shrine Wood")
    for name, size, at in (("Post L", (.3, .3, 2), (-wide, 0, 1)), ("Post R", (.3, .3, 2), (wide, 0, 1)), ("Roof", (2 * wide + 1, 1.2, .3), (0, 0, 2.15))):
        o = T.box(name, size, at)
        o.data.materials.append(wood)
        for q in o.users_collection:
            q.objects.unlink(o)
        c.objects.link(o)
    ASSET.parent.mkdir(exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(ASSET))


def link():
    with bpy.data.libraries.load(str(ASSET), link=True) as (_, d):
        d.collections = ["Shrine"]
    return d.collections[0]


def place(name, x, y, turn=0.0):
    """A linked asset the usual way: an empty that shows the collection."""
    o = bpy.data.objects.new(name, None)
    o.instance_type, o.instance_collection = "COLLECTION", bpy.data.collections.get("Shrine") or link()
    bpy.context.scene.collection.objects.link(o)
    o.location, o.rotation_euler.z = (x, y, float(ground_under("Vale", x, y))), turn
    bpy.context.view_layer.update()
    return o


def feet(o, wide=1.0):
    return np.array([o.matrix_world @ mathutils.Vector((s * wide + a, b, 0)) for s in (-1, 1) for a in (-.15, .15) for b in (-.15, .15)])


class Shot(T.Base):
    def setUp(self):
        make_asset()
        self.file = hashlib.sha256(ASSET.read_bytes()).hexdigest()
        super().setUp()

    def tearDown(self):
        self.assertEqual(hashlib.sha256(ASSET.read_bytes()).hexdigest(), self.file, "the asset's file was written")
        for o in bpy.data.objects:
            if o.name in ("Post L", "Post R", "Roof"):
                self.assertIsNotNone(o.library or o.override_library, "a linked object was made local")


class Guard(Shot):
    """An edit Blender would throw away is refused, not reported as done."""

    def setUp(self):
        super().setUp()
        bpy.context.scene.collection.children.link(link())
        bpy.context.view_layer.update()

    def test_no_tool_says_it_moved_a_linked_object(self):
        o = bpy.data.objects["Roof"]
        was = o.matrix_basis.copy()
        r = call("transform", name="Roof", location=[0, 0, 9])
        self.assertFalse(r["ok"], r)
        self.assertIn("shrine.blend", r["error"])
        self.assertEqual(bpy.data.objects["Roof"].matrix_basis, was)

    def test_nor_changed_its_material_or_modifiers(self):
        before = prints()
        for op, args in (("add_modifier", {"name": "Roof", "kind": "bevel"}), ("set_material", {"name": "Roof", "base_color": [1, 0, 0, 1]})):
            r = call(op, **args)
            self.assertFalse(r["ok"], (op, r))
            self.assertEqual({}, {k: v for k, v in before.items() if prints().get(k) != v}, op)

    def test_nor_took_it_apart(self):
        r = call("delete", name="Roof")
        self.assertFalse(r["ok"], r)
        self.assertIn("Roof", bpy.data.objects)

    def test_reading_and_copying_still_work(self):
        self.assertTrue(call("list_objects")["ok"])
        box = T.box("Mine", (1, 1, 1), (9, 9, 9))
        r = call("transform", name="Mine", location=[1, 2, 3])
        self.assertTrue(r["ok"], r)
        self.assertEqual(tuple(box.location), (1, 2, 3))

    def test_the_place_of_an_asset_in_the_shot_is_the_shot_s_own(self):
        o = place("Shrine A", 9, 9)
        self.assertTrue(call("transform", name="Shrine A", location=[1, 2, 3])["ok"])
        self.assertEqual(tuple(o.location), (1, 2, 3))

    def test_an_override_can_be_moved(self):
        c = bpy.data.collections["Shrine"]
        c.override_hierarchy_create(bpy.context.scene, bpy.context.view_layer, do_fully_editable=True)
        o = next(o for o in bpy.data.objects if o.name == "Roof" and o.library is None)
        r = call("transform", name="Roof", location=[0, 0, 9])
        self.assertTrue(r["ok"], r)
        self.assertEqual(o.location.z, 9)


class World(Shot):
    """The ground, water and plants of an editable world around a linked building."""

    def test_ground_that_moves_under_a_linked_building_is_asked_about(self):
        o = place("Shrine A", 6, -4, .4)
        ch = {"hills": [{"id": "new", "at": [7, -5], "radius": 7, "height": 1.5}]}
        c = next(c for c in plan(change=ch)["conflicts"] if "Shrine A" in c["about"])
        self.assertEqual((c["id"], c["choices"]), ("on:Shrine A", ["hold", "leave"]))
        f = feet(o)
        gap = f[:, 2] - ground_under("Vale", f[:, 0], f[:, 1])
        apply(change=ch, resolve={c["id"]: "hold"})
        self.assertLess(np.abs(f[:, 2] - ground_under("Vale", f[:, 0], f[:, 1]) - gap).max(), .001)

    def test_plants_keep_away_from_it(self):
        place("Shrine A", 6, -4)
        apply(change={"layers": [{"id": "flowers", "density": 2, "avoid": [{"object": "Shrine A", "distance": .5}]}]})
        at = np.array(list(spots("Vale", "flowers").values()))
        off = np.hypot(np.maximum(np.abs(at[:, 0] - 6) - 1.5, 0), np.maximum(np.abs(at[:, 1] + 4) - .6, 0))  # from the edge of its roof
        self.assertGreater(off.min(), .499)
        self.assertTrue(((np.abs(at[:, 0] - 6) < 4) & (np.abs(at[:, 1] + 4) < 4)).any())

    def test_a_new_version_of_the_asset_is_noticed(self):
        o = place("Shrine A", 6, -4)
        apply(change={"hold": [{"object": "Shrine A"}]})
        self.assertEqual(plan(change={})["update"], {})
        shot = str(Path(TMP.name) / "shot.blend")
        bpy.ops.wm.save_as_mainfile(filepath=shot)
        make_asset(wide=1.6)
        self.file = hashlib.sha256(ASSET.read_bytes()).hexdigest()
        bpy.ops.wm.open_mainfile(filepath=shot)
        self.assertTrue(any("Shrine A was moved or changed" in n for n in plan(change={})["notes"]))
        apply(change={"hills": [{"id": "new", "at": [7, -5], "radius": 7, "height": 1.5}]})
        o = bpy.data.objects["Shrine A"]
        wide = feet(o, 1.6)
        rise = ground_under("Vale", wide[:, 0], wide[:, 1]) - o.location.z
        self.assertLess(np.abs(rise).max(), .6)

    def test_a_linked_asset_can_be_scattered(self):
        place("Shrine A", 6, -4)
        n = len(bpy.data.meshes)
        apply(change={"layers": [{"id": "shrines", "objects": ["Shrine A"], "count": 5, "spacing": 5, "shore": [2, 40]}]})
        at = coords(E.entity("Vale", "shrines"))
        self.assertEqual(len(at), 5)
        dg = bpy.context.evaluated_depsgraph_get()
        roofs = [i.matrix_world.translation.copy() for i in dg.object_instances if i.is_instance and i.object.name == "Roof" and i.parent.name == "Vale shrines"]
        self.assertEqual(len(roofs), 5)
        self.assertLessEqual(len(bpy.data.meshes), n + 1)  # the points; the asset is shown, not copied
        cost = plan(change={"layers": [{"id": "shrines", "count": 6}]})["cost"]
        self.assertEqual(cost["triangles_after"] - cost["triangles_before"], 36)


class MovingCamera(T.Base):
    """The picture of a shot is every frame of it."""

    def test_a_tree_that_gets_in_the_way_later_in_the_shot_is_asked_about(self):
        trees = {"id": "trees", "kind": "broadleaf", "density": 0.02, "spacing": 3, "shore": [2, 40], "size": 5}
        apply(change={"layers": [trees]})
        had = spots("Vale", "trees")
        more = {"layers": [{"id": "trees", "density": 0.05}]}
        apply(change=more)
        got = spots("Vale", "trees")
        new = min(set(got) - set(had), key=lambda k: math.hypot(*got[k][:2]))
        apply(undo=True)
        cam = bpy.data.objects.new("Shot", bpy.data.cameras.new("Shot"))
        rail = bpy.data.objects.new("Rail", None)
        for o in (cam, rail):
            bpy.context.scene.collection.objects.link(o)
        cam.parent = rail
        bpy.context.scene.camera = cam
        sc = bpy.context.scene
        sc.frame_start, sc.frame_end = 1, 100
        cam.rotation_euler = (math.radians(90), 0, math.radians(-90))
        rail.location = mathutils.Vector(got[new]) + mathutils.Vector((-6, 0, 60))
        rail.keyframe_insert("location", frame=1)
        rail.location.z -= 57.5
        rail.keyframe_insert("location", frame=100)
        sc.frame_set(1)
        rail.location.x += .125  # posed, not keyed: looking at the other frames must not lose it
        posed = tuple(rail.location)
        c = next(c for c in plan(change=more)["conflicts"] if c["kind"] == "hides_your_shot")
        self.assertIn(new, c["plants"])
        self.assertGreater(c["frame"], 50)
        self.assertIn(f"frame {c['frame']}", c["say"])
        self.assertEqual((sc.frame_current, tuple(rail.location)), (1, posed))


if __name__ == "__main__":
    unittest.main(argv=["linked"] + (sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []), verbosity=1)
