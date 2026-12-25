"""Blender-side proof for the plants of editable worlds: how they are built, and that a tree pruned by hand stays
pruned. Measured from the meshes themselves, never from the tool's reply.

    "$BLENDER_PATH" -b --factory-startup --python-exit-code 1 --python tests/plants.py -- [TestClass ...]
"""
# proof: in-blender
import hashlib
import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import bmesh
import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import editable_plants as F
from gpu_mcp_bridge import ops
from gpu_mcp_bridge import ops_editable as E
from gpu_mcp_bridge import plant_math as G

TMP = tempfile.TemporaryDirectory()
ops.WORKSPACE = str(Path(TMP.name).resolve())
TREES = {"blossom": 5.0, "maple": 8.0, "oak": 10.0, "birch": 10.0, "broadleaf": 7.0, "bush": 1.1, "pine": 9.0}


def nums(prop, key, n, kind=np.float32):
    a = np.empty(n, dtype=kind)
    prop.foreach_get(key, a)
    return a


def coords(o):
    return nums(o.data.vertices, "co", len(o.data.vertices) * 3).reshape(-1, 3)


def attr(o, name, field="value", size=1, kind=np.int32):
    return nums(o.data.attributes[name].data, field, len(o.data.vertices) * size, kind)


def tree_state(o):
    """Everything stored on a tree, in the order of its vertices."""
    me, h = o.data, hashlib.sha256()
    for a in sorted(me.attributes, key=lambda a: a.name):
        if a.name.startswith(".") and a.name not in (".edge_verts", ".corner_vert"):
            continue
        field, size, kind = {"FLOAT": ("value", 1, np.float32), "INT": ("value", 1, np.int32), "FLOAT_VECTOR": ("vector", 3, np.float32), "QUATERNION": ("value", 4, np.float32), "FLOAT2": ("vector", 2, np.float32),
                             "BYTE_COLOR": ("color", 4, np.float32), "FLOAT_COLOR": ("color", 4, np.float32), "BOOLEAN": ("value", 1, bool), "INT32_2D": ("value", 2, np.int32)}[a.data_type]
        h.update(a.name.encode() + nums(a.data, field, len(a.data) * size, kind).tobytes())
    return h.hexdigest(), [m.name for m in me.materials], [m.name for m in o.modifiers]


def shells(made):
    """The separate tubes of the wood: a number for each vertex."""
    n = made["wood"]
    lead = np.arange(n)
    f = made["loops"].reshape(-1, 4)
    while True:
        low = np.minimum.reduce([lead[f[:, k]] for k in range(4)])
        new = lead.copy()
        for k in range(4):
            np.minimum.at(new, f[:, k], low)
        new = new[new]
        if np.array_equal(new, lead):
            return lead
        lead = new


def world(**layer):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    E.MADE.clear()
    change = {"seed": 5, "size": 40, "resolution": 129, "ground": {"relief": 1.0}, "layers": [{"id": "trees", "kind": "blossom", "count": 6, "spacing": 5, "size": 5, **layer}]}
    E.op_world_apply({"world": "Vale", "change": change})


def apply(resolve=None, **kw):
    ask = {"world": "Vale", **({"resolve": resolve} if resolve else {}), **kw}
    plan = E.op_world_plan(ask)
    if plan["conflicts"]:
        raise AssertionError(plan["conflicts"])
    return E.op_world_apply({**ask, "plan": plan["plan"]})


def forget():
    """So many small changes that no undo reaches back to what was before."""
    for k in range(E.HISTORY + 2):
        apply(change={"light": {"elevation": 20 + k / 10}})


def layer(**kw):
    return {"layers": [{"id": "trees", **kw}]}


def tree(i=0):
    return E.entity("Vale", f"trees.{i}")


def blot(o, colour):
    """Paint on every seventh leaf by hand."""
    a = o.data.attributes["shade"].data
    v = np.empty(len(a) * 4, np.float32)
    a.foreach_get("color", v)
    v.reshape(-1, 4)[np.flatnonzero(attr(o, "leaf") > 0)[::7]] = colour
    a.foreach_set("color", v)


def prune(o, number_of_branches=1):
    """Cut the heaviest side branches in edit mode's own way, with every twig and blossom further out along them."""
    c, b, leaf = coords(o), attr(o, "branch"), attr(o, "leaf")
    big = np.argsort(-np.bincount(b[(b > 0) & (leaf == 0)]))[:number_of_branches]
    cut = np.zeros(len(c), bool)
    for k in big:
        mid = c[(b == k) & (leaf == 0)].mean(0)
        cut |= np.linalg.norm(c - mid, axis=1) < 0.9
    cut &= (b != 0) & (c[:, 2] > 1.2)
    gone = {"wood": set(attr(o, "number")[cut & (leaf == 0)].tolist()), "leaves": set(attr(o, "number")[cut & (leaf > 0)].tolist())}
    bm = bmesh.new()
    bm.from_mesh(o.data)
    bm.verts.ensure_lookup_table()
    bmesh.ops.delete(bm, geom=[bm.verts[i] for i in np.flatnonzero(cut)], context="VERTS")
    bm.to_mesh(o.data)
    bm.free()
    return gone


class Growth(unittest.TestCase):
    """The plants themselves."""

    def test_a_leafless_tree_is_one_connected_thing(self):
        for kind, size, seed in [(k, v, 12) for k, v in TREES.items()] + [("blossom", 6.5, 77), ("oak", 14.0, 78)]:
            m = G.plant(kind, size, seed, "winter")
            s = shells(m)
            co, branch, thick = m["co"][:m["wood"]], m["branch"][:m["wood"]], m["thick"][:m["wood"]]
            names, along = np.unique(s), m["bark"][:m["wood"], 2]
            from mathutils.bvhtree import BVHTree
            faces = m["loops"].reshape(-1, 4)
            skin = BVHTree.FromPolygons(co.tolist(), faces.tolist())
            # A tube is joined to another if the middle of its foot lies within that one: no farther from its skin than it is thick there.
            join = {}
            order = np.argsort(s, kind="stable")
            for k, own in zip(names.tolist(), np.split(order, np.searchsorted(s[order], names)[1:])):
                foot = co[own[along[own] <= along[own].min() + 1e-6]].mean(0)
                hits = [(faces[f][0], d) for _c, _n, f, d in skin.find_nearest_range(foot.tolist(), 0.05 * size)]
                join[k] = {int(s[v]) for v, d in hits if s[v] != k and d <= 1.25 * thick[v] + 1e-4}
            ground = {int(k) for k in names if co[s == k][:, 2].min() < 0.02 * size}
            joined, todo = set(ground), True
            while todo:
                more = {k for k, to in join.items() if k not in joined and to & joined}
                joined |= more
                todo = bool(more)
            loose = [k for k in names.tolist() if k not in joined]
            print(f"  {kind}: {len(names)} tubes, {len(loose)} not joined to the ground")
            self.assertEqual(loose, [], kind)

    def test_more_blossom_changes_no_branch_and_no_blossom_that_was_there(self):
        a, b = (G.plant("blossom", 6.5, 40, "spring", bloom=k) for k in (0.5, 2.0))
        n = a["wood"]
        self.assertEqual(n, b["wood"])
        for k in ("co", "branch", "number", "thick", "bark"):
            np.testing.assert_array_equal(a[k][:n], b[k][:n])
        np.testing.assert_array_equal(a["loops"], b["loops"])
        where = {i: k for k, i in enumerate(b["number"].tolist())}
        at = np.array([where[i] for i in a["number"].tolist()])
        np.testing.assert_array_equal(a["co"], b["co"][at])
        np.testing.assert_array_equal(a["branch"], b["branch"][at])
        self.assertGreater((b["leaf"] > 0).sum(), 2 * (a["leaf"] > 0).sum())

    def test_every_leaf_and_blossom_grows_from_a_twig(self):
        from mathutils.bvhtree import BVHTree
        for kind, size in TREES.items():
            m = G.plant(kind, size, 7, "spring")
            n, co = m["wood"], m["co"]
            skin = BVHTree.FromPolygons(co[:n].tolist(), m["loops"].reshape(-1, 4).tolist())
            near = np.array([skin.find_nearest(c)[3] for c in co[n:][::max(1, (len(co) - n) // 6000)].tolist()])
            off = near > 0.01 * size  # in proportion to the tree: 5 cm on one of 5 m
            print(f"  {kind}: farthest leaf {near.max() / size:.4f} of the height from wood")
            self.assertEqual(int(off.sum()), 0, kind)

    def test_seeds_give_different_trees_and_the_same_seed_the_same_one(self):
        for kind, size in TREES.items():
            a, b, c = (G.plant(kind, size, s, "summer") for s in (3, 3, 4))
            self.assertTrue(all(np.array_equal(a[k], b[k]) for k in ("co", "loops", *G.POINT)), kind)
            self.assertFalse(a["co"].shape == c["co"].shape and np.allclose(a["co"], c["co"]), kind)

    def test_the_same_plant_in_another_session_of_blender(self):
        code = ("import sys,hashlib,json;sys.path.insert(0,%r);from gpu_mcp_bridge import plant_math as G;"
                "print('PLANT',json.dumps({k:hashlib.sha256(b''.join(G.plant(k,v,9,'autumn')[a].tobytes() for a in ('co','loops','tint'))).hexdigest() for k,v in %r.items()}))") % (
                    str(Path(__file__).resolve().parents[1] / "addon"), {**TREES, "grass": 0.4, "flower": 0.3, "reed": 1.2, "fern": 0.6, "litter": 0.5, "moss": 0.35, "deadwood": 1.6})
        runs = [subprocess.Popen([bpy.app.binary_path, "-b", "--factory-startup", "--python-expr", code], stdout=subprocess.PIPE, text=True) for _ in range(2)]
        got = [json.loads(next(q for q in r.communicate()[0].splitlines() if q.startswith("PLANT"))[6:]) for r in runs]
        self.assertEqual(got[0], got[1])
        self.assertEqual(len(got[0]), 14)

    def test_age_and_a_bare_trunk(self):
        young, old = (G.plant("oak", 10, 3, "winter", age=a) for a in (0.1, 1.0))
        reach = [np.hypot(*m["co"][:, :2].T).max() for m in (young, old)]
        foot = [np.hypot(*m["co"][(m["branch"] == 0) & (np.abs(m["co"][:, 2] - 1.0) < 0.3)][:, :2].T).max() for m in (young, old)]
        self.assertGreater(reach[1], 1.15 * reach[0])
        self.assertGreater(foot[1], 1.3 * foot[0])
        low, high = (G.plant("oak", 10, 3, "summer", trunk=t) for t in (0.1, 0.5))
        lowest = [np.percentile(m["co"][m["leaf"] > 0][:, 2], 1) for m in (low, high)]
        self.assertGreater(lowest[1], lowest[0] + 2)


class Pruned(unittest.TestCase):
    """What is cut from a tree by hand stays cut."""

    def setUp(self):
        world(bloom=0.5)

    def test_a_pruned_tree_stays_pruned_when_it_blossoms_more(self):
        o = tree()
        paint = o.data.color_attributes["tint"]
        gone = prune(o)
        self.assertGreater(len(gone["wood"]), 100)
        self.assertGreater(len(gone["leaves"]), 100)
        o.vertex_groups.new(name="mine").add([5, 6, 7], 0.5, "REPLACE")
        paint = o.data.color_attributes["tint"]
        paint.data[11].color = (1, 0, 0, 1)
        o.data.vertices[40].co.x += 0.03
        wood = coords(o)[attr(o, "leaf") == 0]
        blossoms = int((attr(o, "leaf") > 0).sum())
        apply(change=layer(bloom=1.5))
        o = tree()
        self.assertEqual(set(attr(o, "number").tolist()) & (gone["wood"] | gone["leaves"]), set())
        np.testing.assert_array_equal(coords(o)[attr(o, "leaf") == 0], wood)
        self.assertGreater((attr(o, "leaf") > 0).sum(), 2 * blossoms)
        self.assertEqual([g.name for g in o.vertex_groups], ["mine"])
        self.assertAlmostEqual(o.data.color_attributes["tint"].data[11].color[0], 1, places=3)
        # No blossom hangs where the branch was cut away.
        c, leaf = coords(o), attr(o, "leaf")
        from mathutils.kdtree import KDTree
        t = KDTree(int((leaf == 0).sum()))
        for i, q in enumerate(c[leaf == 0].tolist()):
            t.insert(q, i)
        t.balance()
        self.assertLess(max(t.find(q)[2] for q in c[leaf > 0][::20].tolist()), 0.1)

    def test_through_the_seasons_and_back(self):
        gone = prune(tree())
        for season in ("summer", "winter", "spring"):
            apply(change={"season": season})
            self.assertEqual(set(attr(tree(), "number").tolist()) & gone["wood"], set(), season)
        self.assertEqual(set(attr(tree(), "number").tolist()) & gone["leaves"], set())

    def test_undo_brings_back_exactly_the_tree_you_pruned(self):
        prune(tree())
        was = [tree_state(tree(i)) for i in range(3)]
        apply(change=layer(bloom=1.5))
        self.assertNotEqual(tree_state(tree())[0], was[0][0])
        apply(undo=True)
        self.assertEqual([tree_state(tree(i))[0] for i in range(3)], [w[0] for w in was])

    def test_leaves_painted_on_a_pruned_tree_are_not_dropped_without_a_word(self):
        prune(tree())
        o = tree()
        a = o.data.attributes["shade"].data
        v = np.empty(len(a) * 4, np.float32)
        a.foreach_get("color", v)
        v.reshape(-1, 4)[np.flatnonzero(attr(o, "leaf") > 0)[::7]] = (0.1, 0.2, 0.9, 1)
        a.foreach_set("color", v)
        plan = E.op_world_plan({"world": "Vale", "change": layer(bloom=1.5)})
        self.assertEqual([c["id"] for c in plan["conflicts"]], ["trees.0:data"])
        was = tree_state(o)
        apply(change=layer(bloom=1.5), resolve={"trees.0:data": "keep"})
        self.assertEqual(tree_state(tree()), was)

    def shapes(self, o):
        """What its leaves look like, near and far."""
        near = F.shapes_in(o)
        look = lambda c: [coords(s).round(5).tolist() for s in sorted(c.objects, key=lambda s: s.name)] if c else None
        far = [x for x in bpy.data.objects if x.get(F.FAR, "").split("/")[1:2] == [o[E.TAG].split("/")[-1]]]
        self.assertEqual(len(far), F.LEVELS - 1)
        self.assertEqual({F.shapes_in(x) for x in far}, {near})
        own, k, _path = F.B.setting(F.leaves_of(o), "Shapes per Level")
        return look(near), own.value if k == "value" else own[k[2:-2]]

    def test_a_painted_tree_that_was_kept_keeps_the_shape_of_its_leaves(self):
        """Blossoms stay blossoms in autumn, and a kept tree is not bare in winter."""
        o = tree()
        first, stores = self.shapes(o), (len(bpy.data.objects), len(bpy.data.meshes), len(bpy.data.collections))
        blot(o, (0.1, 0.2, 0.9, 1))
        for season in ("autumn", "winter", "summer"):
            apply(change={"season": season}, resolve={"trees.0:data": "keep"})
            self.assertEqual(self.shapes(tree()), first, season)
            self.assertNotEqual(self.shapes(tree(1)), first, season)
        apply(undo=True)
        self.assertEqual(self.shapes(tree()), first)
        apply(change={"season": "spring"})
        self.assertEqual(self.shapes(tree()), first)
        self.assertIs(F.shapes_in(tree()), F.shapes_in(tree(1)))
        self.assertEqual((len(bpy.data.objects), len(bpy.data.meshes), len(bpy.data.collections)), stores)
        apply(change={"season": "autumn"}, resolve={"trees.0:data": "keep"})
        apply(change={"season": "summer"}, resolve={"trees.0:data": "take"})
        self.assertIs(F.shapes_in(tree()), F.shapes_in(tree(1)))
        self.assertEqual(len([c.name for c in bpy.data.collections if "kept" in c.name]), 1)  # for the undo
        forget()
        self.assertEqual([c.name for c in bpy.data.collections if "kept" in c.name], [])

    def test_a_kept_leaf_that_is_used_elsewhere_too_stays_there(self):
        for every in (False, True):
            world(bloom=0.5)
            blot(tree(), (0.1, 0.2, 0.9, 1))
            apply(change={"season": "autumn"}, resolve={"trees.0:data": "keep"})
            mine = bpy.data.collections.new("My leaves")
            bpy.context.scene.collection.children.link(mine)
            leaves = list(F.shapes_in(tree()).objects)[:None if every else 1]
            names = [x.name for x in leaves]
            for x in leaves:
                mine.objects.link(x)
            leaves[0].data.vertices[0].co.x += 0.01
            at = coords(leaves[0])
            apply(change={"season": "summer"}, resolve={"trees.0:data": "take"})
            forget()
            self.assertEqual([x.name for x in mine.objects], names)
            np.testing.assert_array_equal(coords(mine.objects[names[0]]), at)
            self.assertEqual([c.name for c in bpy.data.collections if "kept" in c.name], [])

    def test_kept_leaves_that_somebody_instances_stay(self):
        for how in ("instance", "child"):
            world(bloom=0.5)
            blot(tree(), (0.1, 0.2, 0.9, 1))
            apply(change={"season": "autumn"}, resolve={"trees.0:data": "keep"})
            kept = F.shapes_in(tree())
            if how == "instance":
                mine = bpy.data.objects.new("My posy", None)
                mine.instance_type, mine.instance_collection = "COLLECTION", kept
                bpy.context.scene.collection.objects.link(mine)
            else:
                bpy.context.scene.collection.children.link(kept)
            names, name = [x.name for x in kept.objects], kept.name
            for season in ("summer", "autumn", "winter"):
                apply(change={"season": season}, resolve={"trees.0:data": "take"} if season == "summer" else None)
            forget()
            self.assertEqual([x.name for x in bpy.data.collections[name].objects], names, how)

    def test_undo_gives_a_kept_tree_its_kept_leaves_back(self):
        """Painted in spring, kept through autumn, given up in winter, and undone."""
        blot(tree(), (0.1, 0.2, 0.9, 1))
        first, was = self.shapes(tree()), tree_state(tree())
        apply(change={"season": "autumn"}, resolve={"trees.0:data": "keep"})
        F.shapes_in(tree()).objects[0].data.vertices[0].co.x += 0.01  # and a leaf of its own reshaped
        first = self.shapes(tree())
        apply(change={"season": "winter"}, resolve={"trees.0:data": "take"})
        self.assertNotEqual(self.shapes(tree()), first)
        apply(undo=True)
        self.assertEqual(tree_state(tree())[0], was[0])
        self.assertEqual(self.shapes(tree()), first)
        plan = E.op_world_plan({"world": "Vale", "change": {"season": "spring"}})
        self.assertEqual((plan["conflicts"], [n for n in plan["notes"] if "cut" in n]), ([], []))  # and it is known for what it is
        apply(redo=True)
        self.assertNotEqual(self.shapes(tree()), first)
        forget()
        self.assertEqual([c.name for c in bpy.data.collections if "kept" in c.name], [])  # no longer needed by any undo

    def test_undo_gives_the_kept_leaves_back_where_stones_took_the_place(self):
        blot(tree(), (0.1, 0.2, 0.9, 1))
        apply(change={"season": "autumn"}, resolve={"trees.0:data": "keep"})
        F.shapes_in(tree()).objects[0].data.vertices[0].co.x += 0.01
        first, was = self.shapes(tree()), tree_state(tree())
        ask = {"change": layer(kind="rock", look=0, size=0.5)}
        plan = E.op_world_plan({"world": "Vale", **ask})
        apply(**ask, resolve={c["id"]: "take" for c in plan["conflicts"]} | {"trees.0:data": "take"})
        apply(undo=True)
        self.assertEqual(tree_state(tree())[0], was[0])
        self.assertEqual(self.shapes(tree()), first)

    def test_going_back_gives_a_kept_tree_back_as_undo_does(self):
        blot(tree(), (0.1, 0.2, 0.9, 1))
        n = apply(change={"season": "autumn"}, resolve={"trees.0:data": "keep"})["revision"]
        F.shapes_in(tree()).objects[0].data.vertices[0].co.x += 0.01
        first, was = self.shapes(tree()), tree_state(tree())
        for more in (0, 1):  # also over a change that has nothing to do with it
            apply(change={"season": "winter"}, resolve={"trees.0:data": "take"})
            if more:
                apply(change={"light": {"elevation": 33}})
            apply(back_to=n)
            self.assertEqual(tree_state(tree())[0], was[0])
            self.assertEqual(self.shapes(tree()), first)
            apply(undo=True, resolve={"trees.0:data": "take"})  # it is painted, so it asks
            self.assertNotEqual(self.shapes(tree()), first)
            apply(redo=True)
            self.assertEqual((tree_state(tree())[0], self.shapes(tree())), (was[0], first))
            apply(undo=True, resolve={"trees.0:data": "take"})
            for _k in range(more + 1):
                n = apply(undo=True)["revision"]
            self.assertEqual(self.shapes(tree()), first)

    def test_a_leaf_reshaped_after_going_back_does_not_change_what_was_kept(self):
        blot(tree(), (0.1, 0.2, 0.9, 1))
        n = apply(change={"season": "autumn"}, resolve={"trees.0:data": "keep"})["revision"]
        F.shapes_in(tree()).objects[0].data.vertices[0].co.x += 0.01
        first = self.shapes(tree())
        apply(change={"season": "winter"}, resolve={"trees.0:data": "take"})
        apply(back_to=n)
        F.shapes_in(tree()).objects[0].data.vertices[0].co.x += 0.5
        self.assertNotEqual(self.shapes(tree()), first)
        apply(change={"season": "winter"}, resolve={"trees.0:data": "take"})
        apply(back_to=n)
        self.assertEqual(self.shapes(tree()), first)

    def test_paint_on_leaves_you_added_is_not_taken_for_ours(self):
        apply(change={"season": "summer"})
        o = tree()
        bm = bmesh.new()
        bm.from_mesh(o.data)
        bm.verts.ensure_lookup_table()
        for i in np.flatnonzero(attr(o, "leaf") > 0)[:5].tolist():
            v = bmesh.ops.duplicate(bm, geom=[bm.verts[i]])["geom"][0]
            v.co.z += 0.1
            v[bm.verts.layers.color["shade"]] = (0.1, 0.2, 0.9, 1)
            bm.verts.ensure_lookup_table()
        bm.to_mesh(o.data)
        bm.free()
        mine = attr(tree(), "shade", "color", 4, np.float32).reshape(-1, 4)[-1]
        count = lambda: int((np.abs(attr(tree(), "shade", "color", 4, np.float32).reshape(-1, 4) - mine).max(1) < 1e-4).sum())
        self.assertEqual(count(), 5)
        apply(change={"style": {"palette": "moss"}})
        self.assertEqual(count(), 5)
        p = E._work({"world": "Vale", "change": {"season": "autumn"}})
        self.assertEqual(E._painted_by_hand(p, next(q for q in p.parts if q.id == "trees.0"), tree()), ["the colours you painted on it"])

    def test_a_tree_whose_leaf_colours_were_deleted_can_still_be_planned(self):
        gone = prune(tree())
        o = tree()
        o.data.attributes.remove(o.data.attributes["shade"])
        for ask in ({"style": {"palette": "sand"}}, {"season": "summer"}, {"season": "autumn"}):
            apply(change=ask)
            o = tree()
            self.assertFalse(gone["wood"] & set(attr(o, "number")[attr(o, "leaf") == 0].tolist()), ask)
            self.assertGreater(int((attr(o, "leaf") > 0).sum()), 1000)
            np.testing.assert_allclose(attr(o, "shade", "color", 4, np.float32).reshape(-1, 4)[attr(o, "leaf") > 0].mean(0), attr(tree(1), "shade", "color", 4, np.float32).reshape(-1, 4)[attr(tree(1), "leaf") > 0].mean(0), atol=0.05)

    def test_leaf_colours_stored_another_way_are_asked_about(self):
        prune(tree())
        o = tree()
        o.data.attributes.remove(o.data.attributes["shade"])
        o.data.attributes.new("shade", "FLOAT_COLOR", "CORNER")
        plan = E.op_world_plan({"world": "Vale", "change": {"season": "summer"}})
        self.assertEqual([c["id"] for c in plan["conflicts"]], ["trees.0:data"])
        apply(change={"season": "summer"}, resolve={"trees.0:data": "keep"})
        self.assertEqual(tree().data.attributes["shade"].domain, "CORNER")

    def test_faint_paint_on_a_pruned_tree_stays_too(self):
        apply(change={"season": "summer"})
        prune(tree())
        o = tree()
        apply(change={"style": {"palette": "moss"}})
        a = o.data.attributes["shade"].data
        v = np.empty(len(a) * 4, np.float32)
        a.foreach_get("color_srgb", v)  # the 256 steps it is kept in
        v.reshape(-1, 4)[np.flatnonzero(attr(o, "leaf") > 0)[::7], 2] += 1 / 255
        a.foreach_set("color_srgb", v)
        a.foreach_get("color", v)
        r = apply(change={"style": {"palette": "sand"}})
        self.assertTrue(any("painted" in n and "trees 0" in n for n in r["notes"]), r["notes"])
        now = np.empty_like(v)
        tree().data.attributes["shade"].data.foreach_get("color", now)
        np.testing.assert_array_equal(now, v)

    def test_a_step_is_seen_where_the_colour_lies_between_two(self):
        """A made colour almost halfway from one of the 256 steps to the next: only the one Blender rounds it to is ours."""
        v = (np.arange(20, 220) + np.linspace(0.3, 0.7, 200)) / 255  # as the eye sees them
        made = np.ones((200, 4), np.float32)
        made[:, :3] = (((v + 0.055) / 1.055) ** 2.4)[:, None]
        me = bpy.data.meshes.new("Kept")
        me.vertices.add(200)
        a = me.attributes.new("shade", "BYTE_COLOR", "POINT").data
        a.foreach_set("color", made.ravel())
        now, step = np.empty(800, np.float32), np.empty(800, np.float32)
        a.foreach_get("color", now)
        a.foreach_get("color_srgb", step)
        self.assertTrue(F.as_stored(now, made))
        meshes = len(bpy.data.meshes)
        for k in range(200):
            for by in (-1, 1):
                other = step.copy()
                other[k * 4 + 1] += by / 255
                a.foreach_set("color_srgb", other)
                a.foreach_get("color", now)
                self.assertFalse(F.as_stored(now, made), (k, by))
        self.assertEqual(len(bpy.data.meshes), meshes)

    def test_a_painted_tree_that_was_kept_is_still_known_for_what_it_is(self):
        """Kept through autumn and winter it still has its spring leaves, so the next spring has nothing to add to it."""
        o = tree()
        a = o.data.attributes["shade"].data
        v = np.empty(len(a) * 4, np.float32)
        a.foreach_get("color", v)
        v.reshape(-1, 4)[np.flatnonzero(attr(o, "leaf") > 0)[::7]] = (0.1, 0.2, 0.9, 1)
        a.foreach_set("color", v)
        was = tree_state(o)
        for season in ("autumn", "winter"):
            plan = E.op_world_plan({"world": "Vale", "change": {"season": season}})
            self.assertEqual([c["id"] for c in plan["conflicts"]], ["trees.0:data"], season)
            apply(change={"season": season}, resolve={"trees.0:data": "keep"})
            self.assertEqual(tree_state(tree()), was)
        plan = E.op_world_plan({"world": "Vale", "change": {"season": "spring"}})
        self.assertEqual((plan["conflicts"], [n for n in plan["notes"] if "cut" in n]), ([], []))
        apply(change={"season": "spring"})
        self.assertEqual(tree_state(tree()), was)
        apply(change={"season": "summer"}, resolve={"trees.0:data": "take"})
        self.assertLess(abs(int((attr(tree(), "leaf") > 0).sum()) / int((attr(tree(1), "leaf") > 0).sum()) - 1), 0.25)

    def test_leaves_painted_in_a_file_from_before_are_asked_about_too(self):
        root = E._root("Vale")
        book = json.loads(root[E.BOOK])
        for rec in book["parts"].values():
            rec.pop("coats", None)
        root[E.BOOK] = json.dumps(book)
        plan = E.op_world_plan({"world": "Vale", "change": {"season": "autumn"}})
        self.assertEqual(plan["conflicts"], [])
        o = tree()
        a = o.data.attributes["shade"].data
        v = np.empty(len(a) * 4, np.float32)
        a.foreach_get("color", v)
        v.reshape(-1, 4)[np.flatnonzero(attr(o, "leaf") > 0)[::7]] = (0.1, 0.2, 0.9, 1)
        a.foreach_set("color", v)
        plan = E.op_world_plan({"world": "Vale", "change": {"season": "autumn"}})
        self.assertEqual([c["id"] for c in plan["conflicts"]], ["trees.0:data"])
        r = E.op_world_plan({"world": "Vale", "change": {"style": {"palette": "sand"}}})
        self.assertTrue(any("painted" in n and "trees 0" in n for n in r["notes"]), r["notes"])

    def test_paint_that_cannot_be_told_from_ours_is_asked_about(self):
        """A file from before, with a tree that this add-on cannot make again as it was."""
        root = E._root("Vale")
        book = json.loads(root[E.BOOK])
        for rec in book["parts"].values():
            rec.pop("coats", None)
        book["parts"]["trees.0"]["key"] = "older"
        root[E.BOOK] = json.dumps(book)
        blot(tree(), (0.1, 0.2, 0.9, 1))
        plan = E.op_world_plan({"world": "Vale", "change": {"season": "autumn"}})
        self.assertEqual([c["id"] for c in plan["conflicts"]], ["trees.0:data"])

    def test_a_kept_tree_that_is_moved_is_still_known_for_what_it_is(self):
        blot(tree(), (0.1, 0.2, 0.9, 1))
        was = tree_state(tree())
        apply(change={"season": "autumn"}, resolve={"trees.0:data": "keep"})
        tree().location.x += 1
        self.assertEqual(E.op_world_own({"world": "Vale", "action": "reset", "id": "trees.0", "part": "place"})["reset"], ["place"])
        self.assertEqual(tree_state(tree()), was)
        plan = E.op_world_plan({"world": "Vale", "change": {"season": "spring"}})
        self.assertEqual((plan["conflicts"], [n for n in plan["notes"] if "cut" in n]), ([], []))

    def test_new_leaves_on_a_changed_tree_are_not_taken_for_paint(self):
        apply(change={"season": "summer"})
        o = tree()
        o.data.vertices[int(np.flatnonzero(attr(o, "leaf") > 0)[3])].co.x += 0.05
        o.data.update()
        apply(change={"style": {"palette": "moss"}})
        p = E._work({"world": "Vale", "change": {"season": "autumn"}})
        part = next(q for q in p.parts if q.id == "trees.0")
        self.assertEqual(E._painted_by_hand(p, part, tree()), [])
        blot(tree(), (0.1, 0.2, 0.9, 1))
        self.assertEqual(E._painted_by_hand(p, part, tree()), ["the colours you painted on it"])

    def test_a_slightly_darker_palette_shows_on_a_changed_tree_too(self):
        """Two palettes may lie close together in the dark. They are still two."""
        o = tree()
        o.data.vertices[int(np.flatnonzero(attr(o, "leaf") > 0)[3])].co.x += 0.05
        spec = E._book(E._root("Vale"))["spec"]
        was = F.grow(F.recipe(spec, spec["layers"][0], 0))
        self.assertTrue(F.with_cuts(tree().data, was, was)["still"])
        darker = {**was, "shade": was["shade"] * np.float32([0.97, 0.97, 0.97, 1])}
        self.assertLess(np.abs(darker["shade"] - was["shade"]).max(), 0.031)
        self.assertFalse(F.with_cuts(tree().data, was, darker)["still"])

    def test_palettes_that_lie_close_together_are_still_two(self):
        from gpu_mcp_bridge import editable_math as M
        apply(change={"season": "summer", "style": {"palette": "moss"}})
        now = lambda i: attr(tree(i), "shade", "color_srgb", 4, np.float32)
        tree(1).data.color_attributes["tint"].data[11].color = (1, 0, 0, 1)  # bark that is the artist's, so only the leaves are left to us
        was, before = now(1), M.PALETTES["sand"]
        try:
            M.PALETTES["sand"] = {**M.PALETTES["moss"], "plants": tuple(v * 0.99 for v in M.PALETTES["moss"]["plants"])}
            apply(change={"style": {"palette": "sand"}})
            got = now(1)
            self.assertTrue((got != was).any())
            world(bloom=0.5)
            apply(change={"season": "summer", "style": {"palette": "sand"}})
            np.testing.assert_array_equal(got, now(1))
        finally:
            M.PALETTES["sand"] = before

    def test_colours_stored_another_way_come_through_a_change_of_size(self):
        for kind, domain in (("FLOAT_COLOR", "POINT"), ("BYTE_COLOR", "CORNER"), ("FLOAT_COLOR", "CORNER")):
            world(bloom=0.5)
            o = tree()
            o.data.attributes.remove(o.data.attributes["shade"])
            a = o.data.attributes.new("shade", kind, domain)
            v = np.tile(np.array((0.1, 0.2, 0.9, 1), np.float32), len(a.data))
            a.data.foreach_set("color", v)
            a.data.foreach_get("color", v)
            apply(change=layer(size=5.5))
            a = tree().data.attributes["shade"]
            self.assertEqual((a.data_type, a.domain), (kind, domain))
            now = np.empty_like(v)
            a.data.foreach_get("color", now)
            np.testing.assert_array_equal(now, v)
            apply(undo=True)
            self.assertEqual(tree().data.attributes["shade"].domain, domain)

    def test_a_pruned_tree_stays_pruned_in_a_world_with_a_palette(self):
        apply(change={"style": {"palette": "sand"}})
        gone = prune(tree())
        for ask in ({"season": "summer"}, {"style": {"palette": "asphalt"}}, {"season": "autumn"}):
            plan = E.op_world_plan({"world": "Vale", "change": ask})
            self.assertEqual(plan["conflicts"], [])
            self.assertIn("trees.0", plan["update"], ask)
            apply(change=ask)
            o = tree()
            self.assertFalse(gone["wood"] & set(attr(o, "number")[attr(o, "leaf") == 0].tolist()), ask)

    def test_painted_leaves_of_a_pruned_tree_stay_when_only_colours_change(self):
        prune(tree())
        plan = lambda name: E.op_world_plan({"world": "Vale", "change": {"style": {"palette": name}}})
        r = plan("sand")
        self.assertEqual((r["conflicts"], [n for n in r["notes"] if "painted" in n]), ([], []))
        apply(change={"style": {"palette": "sand"}})
        o = tree()
        a = o.data.attributes["shade"].data
        v = np.empty(len(a) * 4, np.float32)
        a.foreach_get("color", v)
        v.reshape(-1, 4)[np.flatnonzero(attr(o, "leaf") > 0)[::7]] = (0.1, 0.2, 0.9, 1)
        a.foreach_set("color", v)
        a.foreach_get("color", v)
        r = plan("moss")
        self.assertEqual(r["conflicts"], [])
        self.assertTrue(any("painted" in n and "trees 0" in n for n in r["notes"]), r["notes"])
        apply(change={"style": {"palette": "moss"}})
        now = np.empty_like(v)
        self.assertEqual(len(tree().data.attributes["shade"].data) * 4, len(v))
        tree().data.attributes["shade"].data.foreach_get("color", now)
        np.testing.assert_array_equal(now, v)

    def test_a_cut_made_after_the_change_survives_its_undo(self):
        apply(change=layer(bloom=1.5))
        gone = prune(tree())
        apply(undo=True)
        self.assertEqual(set(attr(tree(), "number").tolist()) & (gone["wood"] | gone["leaves"]), set())

    def test_another_shape_of_wood_asks_first(self):
        prune(tree())
        got = E.op_world_plan({"world": "Vale", "change": layer(age=0.2)})["conflicts"]
        self.assertEqual([c["id"] for c in got], ["trees.0:shape"])

    def test_a_branch_moved_by_hand_takes_its_blossoms_along(self):
        o = tree()
        b, leaf, number = attr(o, "branch"), attr(o, "leaf"), attr(o, "number")
        twig = int(np.bincount(b[leaf > 0]).argmax())
        c = coords(o)
        on = (b == twig)
        c[on] += (0.0, 0.0, 0.4)
        o.data.vertices.foreach_set("co", c.ravel())
        apply(change=layer(bloom=1.5))
        o = tree()
        b, leaf, c2 = attr(o, "branch"), attr(o, "leaf"), coords(o)
        plain = G.plant(**{**F.recipe(E._book(E._root("Vale"))["spec"], E._book(E._root("Vale"))["spec"]["layers"][0], 0)})
        want = plain["co"][(plain["branch"] == twig) & (plain["leaf"] > 0)]
        self.assertGreater(len(want), int((on & (number > 0)).sum()))
        self.assertAlmostEqual(float(c2[(b == twig) & (leaf > 0)][:, 2].mean() - want[:, 2].mean()), 0.4, places=2)


class Together(unittest.TestCase):
    """Trees in a world: old files, leaves, stand-ins far away, taking one out."""

    def test_a_world_from_before_keeps_its_trees_until_asked(self):
        world(look=0)
        root = E._root("Vale")
        book = E._book(root)
        for x in book["spec"]["layers"]:
            for k in ("look", "age", "trunk"):
                x.pop(k)
        root[E.BOOK] = json.dumps(book)
        self.assertIsNone(F.leaves_of(tree()))
        was = [tree_state(tree(i))[0] for i in range(3)]
        apply(change={"light": {"elevation": 30}, "layers": [{"id": "trees", "spacing": 5.5}]})
        self.assertEqual([tree_state(tree(i))[0] for i in range(3)], was)
        apply(change=layer(look=1))
        self.assertIsNotNone(F.leaves_of(tree()))
        self.assertEqual([m.name for m in tree().data.materials], ["Vale cherry bark"])
        apply(undo=True)
        self.assertEqual([tree_state(tree(i))[0] for i in range(3)], was)

    def test_a_tree_that_would_hide_the_shot_asks_and_its_answer_works(self):
        world(look=0, size=6)
        root = E._root("Vale")
        o = E.entity("Vale", "trees")
        x, y, z = coords(o)[0].tolist()
        cam = bpy.data.objects.new("Shot", bpy.data.cameras.new("Shot"))
        bpy.context.scene.collection.objects.link(cam)
        cam.location, cam.rotation_euler = (x + 0.3, y - 4.6, z + 1.6), (np.pi / 2, 0, 0)
        bpy.context.scene.camera = cam
        bpy.context.view_layer.update()
        before = root[E.BOOK]
        plan = E.op_world_plan({"world": "Vale", "change": layer(look=1)})
        self.assertEqual([c["id"] for c in plan["conflicts"]], ["view:trees"])
        self.assertEqual(root[E.BOOK], before)
        instead = plan["conflicts"][0]["instead"]
        self.assertGreater(instead["layers"][0]["trunk"], G.species("blossom")["clear"])
        self.assertEqual(E.op_world_plan({"world": "Vale", "change": instead})["conflicts"], [])

    def test_an_edited_blossom_changes_every_blossom_and_stays(self):
        world()
        petal = E.entity("Vale", "trees.leaves.00")
        petal.data.vertices[0].co.z += 0.2
        mine = coords(petal)
        apply(change=layer(bloom=2))
        np.testing.assert_array_equal(coords(E.entity("Vale", "trees.leaves.00")), mine)
        got = E.op_world_plan({"world": "Vale", "change": {"season": "summer"}})["conflicts"]
        self.assertEqual([c["id"] for c in got], ["trees.leaves.00:remove"])
        self.assertEqual([r["id"] for r in E.op_world_state({"world": "Vale"})["parts"] if ".leaves." in r["id"]], ["trees.leaves.00"])

    def shown(self, x):
        """Which tree, and how near a version of it, is drawn at each plant when the camera stands at x."""
        cam = bpy.context.scene.camera
        cam.location = (x, 0, 2)
        bpy.context.view_layer.update()
        dg = bpy.context.evaluated_depsgraph_get()
        return sorted(i.object.original.get(F.FAR, "0/0/0")[-1] for i in dg.object_instances if i.is_instance and i.object.original.name.startswith("Vale trees") and i.parent.original.name == "Vale trees")

    def test_trees_far_away_are_drawn_lighter(self):
        world()
        cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
        bpy.context.scene.collection.objects.link(cam)
        bpy.context.scene.camera = cam
        self.assertEqual(self.shown(3000), ["2"] * 6)
        self.assertIn("0", self.shown(coords(E.entity("Vale", "trees"))[0][0]) + self.shown(0))
        far = next(o for o in bpy.data.objects if str(o.get(F.FAR, "")).endswith("trees.0/2"))
        dg = bpy.context.evaluated_depsgraph_get()

        def drawn(o):
            return sum(len(p.vertices) - 2 for p in o.evaluated_get(dg).data.polygons)
        full = drawn(tree())
        print(f"  near {full} triangles, far {drawn(far)}")
        self.assertLess(drawn(far), 0.12 * full)
        self.assertAlmostEqual(full / tree()["bgmcp_drawn"][0], 1, delta=0.01)
        self.assertAlmostEqual(drawn(far) / tree()["bgmcp_drawn"][2], 1, delta=0.05)

    def test_the_stand_ins_follow_the_tree_and_its_settings(self):
        world()
        apply(change=layer(bloom=0.3))
        far = [o for o in bpy.data.objects if F.FAR in o]
        self.assertEqual(len(far), 6)
        self.assertTrue(all(any(o.data == tree(i).data for i in range(3)) for o in far))
        apply(change={"layers": [{"id": "trees", "remove": True}]})
        self.assertEqual([o.name for o in bpy.data.objects if F.FAR in o or ".leaves." in str(o.get(E.TAG, ""))], [])
        self.assertEqual([c.name for c in bpy.data.collections if "leaves" in c.name], [])

    def test_a_tree_taken_out_keeps_its_leaves_when_the_layer_goes(self):
        world()
        name = E.op_world_own({"world": "Vale", "action": "promote", "id": "trees", "near": [0, 0]})["object"]
        apply(change={"season": "autumn"})
        apply(change={"layers": [{"id": "trees", "remove": True}]})
        o = bpy.data.objects[name]
        dg = bpy.context.evaluated_depsgraph_get()
        self.assertGreater(len(o.evaluated_get(dg).data.polygons), 20 * len(o.data.polygons))

    def test_a_failed_change_leaves_nothing_behind(self):
        world()
        before = {k: sorted(x.name for x in getattr(bpy.data, k)) for k in ("objects", "meshes", "collections", "node_groups", "materials")}, [tree_state(tree(i)) for i in range(3)]
        real = F.finish

        def broken(*a):
            real(*a)
            raise RuntimeError("stop")
        F.finish = broken
        try:
            for change in (layer(bloom=2), layer(kind="oak"), {"season": "winter"}, layer(look=0)):
                with self.assertRaises(RuntimeError):
                    apply(change=change)
                self.assertEqual(({k: sorted(x.name for x in getattr(bpy.data, k)) for k in before[0]}, [tree_state(tree(i)) for i in range(3)]), before)
        finally:
            F.finish = real

    def test_every_kind_grows_in_a_world_in_every_season(self):
        world(kind="maple", count=2)
        for kind in E.M.KINDS:
            for season in ("autumn", "winter"):
                apply(change={"season": season, **layer(kind=kind, size=None)})
                self.assertGreater(len(tree().data.polygons), 0, (kind, season))
                self.assertTrue(all(m is not None for m in tree().data.materials))


WOOD = [{"id": "alders", "kind": "birch", "density": 0.02, "spacing": 2, "size": 8, "wild": 1}, {"id": "oaks", "kind": "oak", "density": 0.012, "spacing": 3, "size": 9, "wild": 1},
        {"id": "shrubs", "kind": "bush", "density": 0.05, "spacing": 1.5, "wild": 1}, {"id": "reeds", "kind": "reed", "density": 3, "spacing": 0.3, "shore": [-0.6, 60], "wild": 1},
        {"id": "ferns", "kind": "fern", "density": 0.5, "spacing": 0.6, "wild": 1}, {"id": "grass", "kind": "grass", "density": 1, "spacing": 0.4, "wild": 1},
        {"id": "moss", "kind": "moss", "density": 0.5, "spacing": 0.5, "wild": 1}, {"id": "leaves", "kind": "litter", "density": 1, "spacing": 0.5, "under": "oaks"}]
VALLEY = {"seed": 11, "size": 120, "resolution": 257, "ground": {"relief": 3.0, "feature_size": 40}, "ponds": [{"id": "lake", "at": [0, 0], "radius": 16, "depth": 1.2, "bank": 14, "level": 0.0}], "layers": WOOD}


class Community(unittest.TestCase):
    """Plants that choose their own places. One valley for all, and the same valley with its water higher."""

    @classmethod
    def setUpClass(cls):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        E.op_world_apply({"world": "Vale", "change": VALLEY})
        cls.before, cls.said = cls.look(), E.op_world_state({"world": "Vale"})
        apply(change={"ponds": [{"id": "lake", "radius": 22, "level": 0.35}]})
        cls.after = cls.look()

    @staticmethod
    def look():
        out = {}
        for q in WOOD:
            o = E.entity("Vale", q["id"])
            out[q["id"]] = {"id": attr(o, "id"), "co": coords(o), "grow": attr(o, "grow", kind=np.float32)}
        g = E.entity("Vale", "ground")
        out["shore"] = attr(g, "shore", kind=np.float32).reshape(257, 257)
        return out

    @staticmethod
    def shore(look, co):
        u, v = (np.clip((co[:, k] + 60) / 120 * 256, 0, 255.999) for k in (0, 1))
        i, j = u.astype(int), v.astype(int)
        s, fu, fv = look["shore"], u - i, v - j
        return (s[j, i] * (1 - fu) + s[j, i + 1] * fu) * (1 - fv) + (s[j + 1, i] * (1 - fu) + s[j + 1, i + 1] * fu) * fv

    def test_the_wet_margin_moves_with_the_water(self):
        for look in (self.before, self.after):
            d = self.shore(look, look["reeds"]["co"])
            print(f"  {len(d)} reeds, 9 in 10 within {np.percentile(d, 90):.1f} m of the edge")
            self.assertGreater(len(d), 100)
            self.assertLess(np.percentile(d, 90), 5)
        away = [np.median(np.hypot(*look["reeds"]["co"][:, :2].T)) for look in (self.before, self.after)]
        self.assertGreater(away[1], away[0] + 3)

    def test_higher_water_leaves_less_dry_grass(self):
        a, b = (len(look["grass"]["id"]) for look in (self.before, self.after))
        print(f"  grass {a} before, {b} after")
        self.assertLess(b, 0.97 * a)

    def test_the_far_wood_does_not_notice(self):
        for name in ("alders", "oaks", "shrubs"):
            kept = [{i: c.tobytes() for i, c, d in zip(look[name]["id"].tolist(), look[name]["co"], self.shore(self.after, look[name]["co"])) if d > 32} for look in (self.before, self.after)]
            same = sum(kept[0].get(i) == c for i, c in kept[1].items())
            print(f"  {name}: {same} of {len(kept[0])} far ones the same")
            self.assertGreater(len(kept[0]), 10)
            self.assertGreaterEqual(same, 0.97 * max(len(kept[0]), len(kept[1])))

    def test_grown_crowns_leave_each_other_room(self):
        for look in (self.before, self.after):
            rows = [(look[q["id"]]["co"][:, :2], F.crown_width({**E.M.DEFAULTS["layers"], **q}) * look[q["id"]]["grow"], G.LIKES[q["kind"]]["crowns"]) for q in WOOD[:2]]
            for a, (ca, ra, sa) in enumerate(rows):
                for cb, rb, sb in rows[a:]:
                    d = np.linalg.norm(ca[:, None] - cb[None], axis=2)
                    if ca is cb:
                        np.fill_diagonal(d, np.inf)
                    self.assertGreaterEqual(float((d - (1 - (sa + sb) / 2) * (ra[:, None] + rb[None])).min()), -1e-4)

    def test_what_grows_in_the_shade_grows_in_the_shade(self):
        state = {q["id"]: q.get("grows_in") for q in self.said["parts"]}
        share = {k: state[k].get("under trees", 0) / sum(state[k].values()) for k in ("ferns", "grass", "leaves", "moss")}
        print("  in the shade: " + ", ".join(f"{k} {v:.0%}" for k, v in share.items()))
        self.assertGreater(share["ferns"], 2 * share["grass"])
        look = self.before
        oaks = look["oaks"]
        d = np.linalg.norm(look["leaves"]["co"][:, None, :2] - oaks["co"][None, :, :2], axis=2) / (F.crown_width({**E.M.DEFAULTS["layers"], **WOOD[1]}) * oaks["grow"])
        self.assertLess(d.min(1).max(), 1.25)

    def test_a_tree_moved_by_hand_takes_its_shade_along(self):
        o = E.entity("Vale", "oaks")
        me = o.data
        k = int(np.argmax(np.hypot(*coords(o)[:, :2].T)))
        was = coords(o)[k].copy()
        me.vertices[k].co.x += 6 if was[0] < 0 else -6
        apply(change={"layers": [{"id": "ferns", "spacing": 0.61}, {"id": "leaves", "spacing": 0.51}]})
        now = coords(E.entity("Vale", "oaks"))[k]
        self.assertGreater(np.hypot(*(now - was)[:2]), 5)
        litter = coords(E.entity("Vale", "leaves"))[:, :2]
        self.assertGreater((np.hypot(*(litter - now[:2]).T) < 3).sum(), 0)

    def test_a_layer_that_grows_under_nothing_is_refused(self):
        with self.assertRaisesRegex(Exception, "layer of trees"):
            E.op_world_plan({"world": "Vale", "change": {"layers": [{"id": "leaves", "under": "reeds"}]}})


if __name__ == "__main__":
    names = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    load = unittest.defaultTestLoader
    suite = load.loadTestsFromNames(names, sys.modules[__name__]) if names else load.loadTestsFromModule(sys.modules[__name__])
    if not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful():
        sys.exit(1)
