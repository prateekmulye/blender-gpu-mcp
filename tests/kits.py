"""Blender-side proof for kits: a folder of models, pictures, a look, a drawing and a world plan that somebody else can use.

A kit is made in one project and used in another, empty one. Then it is damaged in every way we could think of, and each
time the scene and the project have to stay as they were.

    "$BLENDER_PATH" -b --factory-startup --python-exit-code 1 --python tests/kits.py -- [TestClass ...]
"""
# proof: in-blender
import hashlib
import json
import math
import os
import shutil
import struct
import sys
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import ops, ops_kits

TMP = tempfile.TemporaryDirectory()
ROOT = Path(TMP.name).resolve()
ops.WORKSPACE = str(ROOT / "maker")
(ROOT / "maker").mkdir()
call = lambda op, **a: ops.OPS[op](a)
RIGHTS = {"license": "CC0", "author": "Ann", "source": "made for this test"}
WORLD = {"size": 60, "resolution": 129, "seed": 4, "ground": {"relief": 1.0},
         "paths": [{"id": "way", "points": [[-25, 0], [0, 4], [25, 0]]}],
         "ponds": [{"id": "pool", "at": [10, 15], "radius": 6}],
         "layers": [{"id": "posts", "objects": ["Post"], "count": 20, "spacing": 2}, {"id": "stones", "kind": "rock", "count": 12}]}


def empty(where):
    """A new, separate project: another folder and an empty file."""
    call("reset_scene")
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    bpy.ops.outliner.orphans_purge(do_recursive=True)
    ops.WORKSPACE = str(ROOT / where)
    Path(ops.WORKSPACE).mkdir(exist_ok=True)
    return Path(ops.WORKSPACE)


def picture(path, w=8, h=8):
    raw = b"".join(b"\x00" + bytes([200, 40, 40] * w) for _ in range(h))
    chunk = lambda k, b: struct.pack(">I", len(b)) + k + b + struct.pack(">I", zlib.crc32(k + b))
    Path(path).write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def post(name="Post", size=(0.4, 0.4, 2.0)):
    bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 0, size[2] / 2))
    o = bpy.context.object
    o.name, o.scale = name, size
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    m = bpy.data.materials.new("Red paint")
    m.use_nodes = True
    m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.8, 0.1, 0.1, 1)
    o.data.materials.append(m)
    return o


def make(ws, name="posts", **more):
    """The maker's side: a scene with a world of their own model, a drawing and a picture, saved as a kit."""
    post()
    call("world_apply", world="Yard", change=WORLD)
    call("gp_new", name="Board", plane="top", layer="path:way")
    call("gp_draw", object="Board", layer="path:way", strokes=[{"shape": "line", "points": [[-25, 0], [0, 4], [25, 0]]}])
    call("gp_draw", object="Board", layer="pond:pool", strokes=[{"shape": "ellipse", "center": [10, 15], "size": [12, 12]}])
    picture(ws / "tile.png")
    return call("kit_save", **{**dict(name=name, version=1, title="Yard of posts", brief="A yard with red posts.", prompt="Make the yard twice as wide.",
                                      world="Yard", sketch="Board", images=["tile.png"], **RIGHTS), **more})


def plan(world):
    """The description a world is made from, as it stands in the file."""
    return json.loads(bpy.data.collections[world]["bgmcp_world"])["spec"]


def scene_look():
    return sorted((k, x.name) for k in ("objects", "collections", "meshes", "materials", "images", "grease_pencils") for x in getattr(bpy.data, k))


def files(ws):
    return sorted(str(p.relative_to(ws)) for p in ws.rglob("*") if ".bgmcp" not in str(p.relative_to(ws)))


def tree(folder):
    return {str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest() for p in Path(folder).rglob("*") if p.is_file()}


class Case(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """One good kit, made once."""
        ws = empty("maker")
        if not (ws / "kits/posts/v0001").is_dir():
            Case.saved, Case.plan = make(ws), plan("Yard")
        Case.master = ws / "kits/posts/v0001"

    def setUp(self):
        self.ws = empty(f"user-{self.id().split('.')[-1]}")
        self.kit = self.ws / "inbox"
        shutil.copytree(Case.master, self.kit)

    def edit(self, f, sign=True):
        """Change the kit as a careless or hostile maker would, with checksums that fit again."""
        m = json.loads((self.kit / "kit.json").read_text())
        f(m)
        for p in m["parts"]:
            at = self.kit / p["file"] if isinstance(p.get("file"), str) else None
            if sign and at and at.is_file():
                p["sha256"], p["bytes"] = hashlib.sha256(at.read_bytes()).hexdigest(), at.stat().st_size
        (self.kit / "kit.json").write_text(json.dumps(m))

    def part(self, m, adapter):
        return next(p for p in m["parts"] if p["adapter"].startswith(adapter))

    def refused(self, word, **more):
        """Nothing in the scene and nothing in the project may change."""
        before, had = scene_look(), files(self.ws)
        with self.assertRaises(ops.OpError) as e:
            call("kit_use", **{"kit": "inbox", "world": "Mine", **more})
        self.assertIn(word, str(e.exception))
        self.assertEqual(scene_look(), before)
        self.assertEqual(files(self.ws), had)
        return str(e.exception)

    def stops(self):
        return {s["id"]: s for s in call("kit_check", kit="inbox")["stops"]}


class Good(Case):
    def test_somebody_else_gets_the_same_world_in_an_empty_project(self):
        got = call("kit_check", kit="inbox")
        self.assertTrue(got["ready"], got)
        self.assertEqual((got["name"], got["version"], got["license"]), ("posts", 1, "CC0"))
        self.assertEqual(got["prompt"], "Make the yard twice as wide.")
        used = call("kit_use", kit="inbox", world="Mine")
        state = call("world_state", world="Mine")
        self.assertEqual({r["id"] for r in state["parts"]} >= {"ground", "pool.water", "posts", "stones"}, True, state["parts"])
        self.assertEqual({k: v for k, v in plan("Mine").items() if k != "layers"}, {k: v for k, v in Case.plan.items() if k != "layers"})
        self.assertEqual(used["skipped"], [])
        self.assertTrue(any("Ann" in c and "CC0" in c for c in used["credits"]), used["credits"])
        self.assertTrue((self.ws / "kits/posts/v0001/kit.json").is_file())

    def test_a_world_with_nearly_everything_comes_out_the_same(self):
        def placed():
            d = bpy.context.evaluated_depsgraph_get()
            return sorted(tuple(round(float(c), 3) for row in i.matrix_world for c in row) for i in d.object_instances if i.is_instance)
        ground = lambda: np.array([v.co[:] for v in bpy.data.objects["Big ground"].data.vertices])
        empty("big")
        post("Kiste \u00f6")
        call("world_apply", world="Big", change={
            "size": 300, "resolution": 257, "seed": 3, "season": "autumn", "ground": {"relief": 10, "erosion": 0.4}, "weather": {"rain": 0.4, "wind": 5},
            "hills": [{"id": "h", "at": [-80, 80], "radius": 60, "height": 28}], "ponds": [{"id": "pool", "at": [70, -70], "radius": 18}],
            "routes": [{"id": "road", "from": [-140, -20], "to": [140, -30], "kind": "gravel", "width": 6}, {"id": "trail", "from": [-120, -60], "to": [100, 100], "width": 2.5}],
            "buildings": [{"id": "hut", "style": "cottage", "at": [0, 40]}], "caves": [{"id": "cave", "from": [-80, 30], "to": [-80, 85]}],
            "traffic": [{"id": "cars", "count": 4}], "people": [{"id": "folk", "count": 5}],
            "animals": [{"id": "fish", "kind": "fish", "count": 3, "at": [70, -70]}, {"id": "birds", "kind": "bird", "count": 2, "at": [0, 0], "on": [[10, 10], [-30, 20], [25, -15]]}],
            "layers": [{"id": "mix", "objects": ["Kiste \u00f6"], "count": 40, "spacing": 3}, {"id": "wood", "kind": "oak", "count": 60, "spacing": 4}, {"id": "low", "kind": "fern", "count": 60, "under": "wood"}],
            "ecology": [{"id": "grow", "year": 20}]})
        was, there, land = plan("Big"), placed(), ground()
        saved = call("kit_save", name="big", version=1, title="Big", world="Big", **RIGHTS)
        shutil.copy(ROOT / "big" / saved["zip"], self.ws / "big.zip")
        empty(self.ws.name)
        used = call("kit_use", kit="big.zip", world="Big")
        now = plan("Big")
        now["layers"][0]["objects"] = was["layers"][0]["objects"]  # the model's name is plain letters now
        self.assertEqual((now, used["skipped"]), (was, []))
        self.assertGreater(len(there), 200)
        self.assertEqual(placed(), there)
        np.testing.assert_array_equal(ground(), land)

    def test_the_model_keeps_its_size_color_and_place_on_the_ground(self):
        used = call("kit_use", kit="inbox", world="Mine")
        o = bpy.data.objects[next(iter(used["objects"].values()))]
        np.testing.assert_allclose(o.dimensions, (0.4, 0.4, 2.0), atol=1e-4)
        color = o.data.materials[0].node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value
        np.testing.assert_allclose(color[:3], (0.8, 0.1, 0.1), atol=0.01)
        self.assertFalse(any(k.startswith("bgmcp_part") for k in o.keys()))

    def test_the_kit_stays_as_it_was_whatever_is_done_to_the_world(self):
        before = tree(self.kit)
        call("kit_use", kit="inbox", world="Mine")
        installed = tree(self.ws / "kits/posts/v0001")
        o = next(o for o in bpy.data.objects if o.name.startswith("Post"))
        o.data.vertices[0].co.x += 1
        call("world_apply", world="Mine", change={"paths": [{"id": "way", "width": 3}]})
        bpy.ops.wm.save_as_mainfile(filepath=str(self.ws / "mine.blend"))
        self.assertEqual(tree(self.kit), before)
        self.assertEqual(tree(self.ws / "kits/posts/v0001"), installed)
        shutil.rmtree(self.kit)
        shutil.rmtree(self.ws / "kits")
        bpy.ops.wm.open_mainfile(filepath=str(self.ws / "mine.blend"))
        call("world_apply", world="Mine", change={"paths": [{"id": "way", "width": 2}]})

    def test_a_redrawn_panel_lays_the_world_out_again(self):
        used = call("kit_use", kit="inbox", world="Mine")
        board = used["sketch"]
        call("gp_draw", object=board, layer="path:way", replace=True, strokes=[{"shape": "line", "points": [[-25, -10], [0, -14], [25, -10]]}])
        got = call("world_sketch", sketch=board, world="Mine")
        call("world_apply", world="Mine", change=got["change"])
        spec = plan("Mine")
        way = next(p for p in spec["paths"] if p["id"] == "way")
        self.assertLess(max(y for _, y in way["points"]), -9)

    def test_one_zip_file_works_as_well_as_the_folder(self):
        with zipfile.ZipFile(self.ws / "gift.zip", "w") as z:
            for p in self.kit.rglob("*"):
                z.write(p, "posts/" + str(p.relative_to(self.kit)))
        self.assertTrue(call("kit_check", kit="gift.zip")["ready"])
        call("kit_use", kit="gift.zip", world="Mine")
        self.assertIsNotNone(bpy.data.collections.get("Mine"))

    def test_saving_makes_that_zip_too(self):
        z = ROOT / "maker" / Case.saved["zip"]
        shutil.copy(z, self.ws / "posts.zip")
        self.assertEqual(call("kit_check", kit="posts.zip")["id"], call("kit_check", kit="inbox")["id"])

    def test_only_the_parts_asked_for_are_added(self):
        used = call("kit_use", kit="inbox", parts=["Post"])
        self.assertIsNone(bpy.data.collections.get("Mine"))
        self.assertEqual(list(used["objects"]), ["Post"])

    def test_a_second_use_says_it_is_there_and_makes_another_world(self):
        call("kit_use", kit="inbox", world="Mine")
        used = call("kit_use", kit="posts", world="Other")
        self.assertTrue(used["already_installed"])
        self.assertIsNotNone(bpy.data.collections.get("Other"))

    def test_checking_changes_nothing(self):
        before, had = scene_look(), files(self.ws)
        call("kit_check", kit="inbox")
        self.assertEqual((scene_look(), files(self.ws)), (before, had))

    def test_installed_kits_are_listed(self):
        self.assertEqual(call("kit_check")["installed"], [])
        call("kit_use", kit="inbox", world="Mine")
        self.assertEqual([(k["name"], k["version"]) for k in call("kit_check")["installed"]], [("posts", 1)])

    def test_a_look_comes_along_as_a_recipe(self):
        ws = empty("looks")
        call("style_recipe", name="warm", look="cel")
        call("kit_save", name="look", version=1, title="Warm", style="warm", **RIGHTS)
        shutil.copytree(ws / "kits/look/v0001", self.ws / "look")
        empty(self.ws.name)
        used = call("kit_use", kit="look")
        call("set_camera", location=[0, -8, 3], look_at=[0, 0, 0])
        call("style_apply", recipe=used["style"])


class Unknown(Case):
    def test_an_unknown_kind_of_part_is_left_out_and_never_run(self):
        def f(m):
            (self.kit / "go.py").write_text("raise SystemExit('ran')")
            m["parts"].append({"id": "helper", "adapter": "python/1", "file": "go.py", **RIGHTS})
        self.edit(f)
        used = call("kit_use", kit="inbox", world="Mine")
        self.assertEqual([s["id"] for s in used["skipped"]], ["helper"])
        self.assertIn("python/1", used["skipped"][0]["say"])
        self.assertFalse(list(self.ws.glob("kits/**/*.py")))

    def test_a_newer_version_of_a_known_kind_is_left_out_too(self):
        self.edit(lambda m: self.part(m, "image").update(adapter="image/9"))
        self.assertEqual([s["id"] for s in call("kit_use", kit="inbox", world="Mine")["skipped"]], ["tile"])

    def test_a_model_that_needs_a_missing_plugin_gets_its_stand_in(self):
        def f(m):
            p = self.part(m, "model")
            p["fallback"] = "birch"
            at = self.kit / p["file"]
            doc, rest = glb(at)
            doc["extensionsRequired"] = doc["extensionsUsed"] = ["ACME_magic"]
            write_glb(at, doc, rest)
        self.edit(f)
        used = call("kit_use", kit="inbox", world="Mine")
        self.assertIn("ACME_magic", used["skipped"][0]["say"])
        self.assertIn("birch", used["skipped"][0]["instead"])
        layer = next(x for x in plan("Mine")["layers"] if x["id"] == "posts")
        self.assertEqual((layer["kind"], layer["objects"]), ("birch", None))

    def test_without_a_stand_in_only_that_layer_is_missing(self):
        used = call("kit_use", kit="inbox", world="Mine", without=["model"])
        self.assertEqual([x["id"] for x in plan("Mine")["layers"]], ["stones"])
        self.assertIn("posts", used["skipped"][0]["instead"])

    def test_turning_a_kind_off_leaves_earlier_worlds_alone(self):
        call("kit_use", kit="inbox", world="First")
        before = call("world_state", world="First")
        call("kit_use", kit="inbox", world="Second", without=["model"])
        self.assertEqual(call("world_state", world="First"), before)
        call("world_apply", world="First", change={"layers": [{"id": "posts", "count": 25}]})

    def test_a_kit_of_a_newer_format_is_refused(self):
        self.edit(lambda m: m.update(schema="bgmcp.kit/2"))
        self.refused("newer")

    def test_fields_nobody_knows_are_told_and_ignored(self):
        self.edit(lambda m: m.update(on_install="rm -rf /"))
        self.assertTrue(any("on_install" in n for n in call("kit_check", kit="inbox")["notes"]))


def glb(path):
    b = Path(path).read_bytes()
    n = struct.unpack("<I", b[12:16])[0]
    return json.loads(b[20:20 + n]), b[20 + n:]


def write_glb(path, doc, rest):
    j = json.dumps(doc).encode()
    j += b" " * (-len(j) % 4)
    Path(path).write_bytes(struct.pack("<4sII", b"glTF", 2, 20 + len(j) + len(rest)) + struct.pack("<I4s", len(j), b"JSON") + j + rest)


class Broken(Case):
    def test_a_missing_file(self):
        next((self.kit / "parts").glob("*.png")).unlink()
        self.assertIn("missing", self.refused("tile"))

    def test_a_changed_file(self):
        at = next((self.kit / "parts").glob("*.png"))
        picture(at, 9, 9)
        self.assertIn("not the file", self.refused("tile"))

    def test_a_cut_off_picture(self):
        at = next((self.kit / "parts").glob("*.png"))
        at.write_bytes(at.read_bytes()[:-20])
        self.edit(lambda m: None)
        self.refused("cut off")

    def test_a_picture_that_is_something_else(self):
        next((self.kit / "parts").glob("*.png")).write_bytes(b"#!/bin/sh\necho hello\n" * 20)
        self.edit(lambda m: None)
        self.refused("not a picture")

    def test_a_world_plan_whose_lists_are_no_lists(self):
        for k, v in (("paths", 3.5), ("layers", True), ("ponds", {"id": "pool"}), ("layers", [{"id": ["posts"], "objects": ["@gone"]}]), ("ponds", ["pool"])):
            with self.subTest(k):
                at = self.kit / self.part(json.loads((self.kit / "kit.json").read_text()), "world")["file"]
                whole = at.read_text()
                at.write_text(json.dumps({**json.loads(whole), k: v}))
                self.edit(lambda m: None)
                self.refused(f"{k} must be a list")
                at.write_text(whole)

    def test_a_model_without_any_size(self):
        def f(m):
            p = self.part(m, "model")
            doc, rest = glb(self.kit / p["file"])
            for n in doc["nodes"]:
                n.pop("matrix", None)
                n["scale"] = [0, 0, 0]
            write_glb(self.kit / p["file"], doc, rest)
        self.edit(f)
        self.refused("no size")

    def test_a_zip_whose_table_points_before_its_start(self):
        z = bytearray((ROOT / "maker" / Case.saved["zip"]).read_bytes())
        i = z.rfind(b"PK\x01\x02", 0, z.find(b"kit.json", z.find(b"PK\x01\x02")))
        for off in (0xFFFFFFFE, 0x7FFFFFFF, len(z) - 3):
            with self.subTest(off):
                z[i + 42:i + 46] = struct.pack("<I", off)
                (self.ws / "bad.zip").write_bytes(z)
                self.refused("kit.json", kit="bad.zip")
        end = z.rfind(b"PK\x05\x06")
        z[end + 16:end + 20] = struct.pack("<I", struct.unpack_from("<I", z, end + 16)[0] + 9000)
        z[i + 42:i + 46] = struct.pack("<I", 0)
        (self.ws / "bad.zip").write_bytes(z)
        self.refused("zip", kit="bad.zip")

    def test_a_title_with_signs_nobody_can_see(self):
        self.edit(lambda m: m.update(title="Yard\x00 of\n\u202eposts", brief="One.\nTwo."))
        got = call("kit_check", kit="inbox")
        self.assertEqual((got["title"], got["brief"]), ("Yard of posts", "One.\nTwo."))
        self.assertIn("Yard of posts", bpy.data.collections if call("kit_use", kit="inbox") else ())

    def test_letters_that_are_no_letters(self):
        """Half a sign cannot be sent to the assistant, so it has to stop here and not break the answer."""
        self.edit(lambda m: m.update(license="CC0 \ud800"))
        self.refused("kit.json cannot be read")

    def test_a_model_that_reaches_for_another_file(self):
        def f(m):
            at = self.kit / self.part(m, "model")["file"]
            doc, rest = glb(at)
            doc["images"] = [{"uri": "../../secret.png"}]
            write_glb(at, doc, rest)
        self.edit(f)
        self.refused("outside")

    def test_a_model_writes_nothing_on_the_scene_and_brings_none_of_our_marks(self):
        """A model file can carry values for the scene it is opened in, and marks that other tools here would believe."""
        def f(m):
            at = self.kit / self.part(m, "model")["file"]
            doc, rest = glb(at)
            doc["scenes"][0]["extras"] = {"bgmcp_forces": "a storm", "client": "a stranger", "more": 1}
            for x in (*doc["nodes"], *doc["meshes"], *doc["materials"]):
                x["extras"] = {"bgmcp_looks": "[1]", "bgmcp_part": "World/ground", "shelf": 3}
            write_glb(at, doc, rest)
        self.edit(f)
        scene = bpy.context.scene
        scene["bgmcp_forces"], scene["client"] = "a breeze", "the artist"
        had = dict(scene.items())
        self.assertTrue(call("kit_check", kit="inbox")["ready"])
        self.assertEqual(dict(scene.items()), had)
        before = {x.as_pointer() for s in (bpy.data.objects, bpy.data.meshes, bpy.data.materials) for x in s}
        r = call("kit_use", kit="inbox", world="Mine")
        self.assertEqual(dict(scene.items()), had)
        o = bpy.data.objects[r["objects"]["Post"]]
        self.assertEqual(o["shelf"], 3)
        self.assertFalse({"bgmcp_looks", "bgmcp_part"} & {k for x in (o, o.data, *o.data.materials) for k in x.keys()})
        self.assertNotIn(o.data.materials[0].as_pointer(), before)

    def test_what_fails_half_way_puts_changed_scene_values_back(self):
        scene = bpy.context.scene
        scene["note"], scene["list"], scene["deep"], scene["gone"] = "mine", [1.5, 2.5], {"a": {"b": [1, 2]}, "c": "x"}, 4
        plain = lambda: {k: v.to_dict() if hasattr(v, "to_dict") else v.to_list() if hasattr(v, "to_list") else v for k, v in scene.items()}
        had = plain()
        with self.assertRaises(ZeroDivisionError), ops_kits._all_or_nothing():
            scene["note"], scene["list"], scene["new"] = 7, [0.0], 1
            scene["deep"]["a"]["b"] = [9, 9]
            del scene["gone"]
            1 / 0
        self.assertEqual(plain(), had)

    def test_import_model_leaves_the_values_of_the_scene_alone(self):
        at = self.ws / "stranger.glb"
        shutil.copy(self.kit / self.part(json.loads((self.kit / "kit.json").read_text()), "model")["file"], at)
        doc, rest = glb(at)
        doc["scenes"][0]["extras"] = {"bgmcp_forces": "a storm", "client": "a stranger"}
        write_glb(at, doc, rest)
        scene = bpy.context.scene
        scene["bgmcp_forces"] = "a breeze"
        had = dict(scene.items())
        self.assertTrue(call("import_model", path=str(at.resolve()))["imported"])
        self.assertEqual(dict(scene.items()), had)

    def test_a_model_whose_parts_go_round_in_a_circle(self):
        def f(m):
            at = self.kit / self.part(m, "model")["file"]
            doc, rest = glb(at)
            doc["nodes"] = [{**doc["nodes"][0], "children": [1]}, {"children": [0]}]
            write_glb(at, doc, rest)
        self.edit(f)
        self.refused("circle")

    def test_a_model_that_claims_more_points_than_it_has(self):
        def f(m):
            at = self.kit / self.part(m, "model")["file"]
            doc, rest = glb(at)
            doc["accessors"][0]["count"] = 10 ** 12
            write_glb(at, doc, rest)
        self.edit(f)
        self.refused("damaged")

    def test_paths_that_leave_the_kit(self):
        for bad in ("../tile.png", "/etc/passwd", "parts\\tile.png", "C:tile.png", "parts/../../x.png", "", None, 7):
            with self.subTest(bad):
                self.edit(lambda m: self.part(m, "image").update(file=bad))
                self.refused("file")

    def test_a_link_to_a_file_outside(self):
        (self.ws / "secret.png").write_bytes(b"x")
        at = next((self.kit / "parts").glob("*.png"))
        at.unlink()
        at.symlink_to(self.ws / "secret.png")
        self.refused("link")

    def test_zips_that_lie(self):
        good = {str(p.relative_to(self.kit)): p.read_bytes() for p in self.kit.rglob("*") if p.is_file()}
        for name, more in {"up": {"../out.txt": b"x"}, "deep": {"/abs.txt": b"x"}, "bomb": {"parts/zeros.bin": bytes(300_000_000)}}.items():
            with self.subTest(name):
                with zipfile.ZipFile(self.ws / "bad.zip", "w", zipfile.ZIP_DEFLATED) as z:
                    for k, v in {**good, **more}.items():
                        z.writestr(k, v)
                self.refused("zip", kit="bad.zip")

    def test_a_manifest_that_is_not_one(self):
        for text in ("", "[]", "{", '{"schema":"bgmcp.kit/1"}', '{"schema":"bgmcp.kit/1","name":"a","version":1,"parts":7}', "[" * 100_000):
            with self.subTest(text[:40]):
                (self.kit / "kit.json").write_text(text)
                self.refused("kit.json")

    def test_a_world_plan_that_cannot_be_built_leaves_nothing_behind(self):
        def f(m):
            at = self.kit / self.part(m, "world")["file"]
            d = json.loads(at.read_text())
            d["paths"][0]["width"] = 5000
            at.write_text(json.dumps(d))
        self.edit(f)
        self.refused("width")

    def test_a_world_plan_may_not_name_things_of_your_scene(self):
        post("Bench")
        for key, row in (("layers", {"id": "stones", "kind": "rock", "count": 3, "avoid": [{"object": "Bench"}]}), ("layers", {"id": "posts", "objects": ["Bench"], "count": 3}),
                         ("hold", {"object": "Bench"})):
            with self.subTest(key):
                def f(m):
                    at = self.kit / self.part(m, "world")["file"]
                    d = json.loads(at.read_text())
                    d[key] = [row]
                    at.write_text(json.dumps(d))
                self.edit(f)
                self.refused("Bench")


class Asks(Case):
    """What only the artist can decide. Each can be accepted by name."""

    def accepted(self, ident):
        self.assertIn(ident, self.stops())
        self.refused(ident)
        call("kit_use", kit="inbox", world="Mine", accept=[ident])

    def test_no_license(self):
        self.edit(lambda m: self.part(m, "model").pop("license", None) and None or m.pop("license"))
        self.assertIn("license", self.refused("license:"))

    def test_a_part_that_may_not_be_passed_on(self):
        self.edit(lambda m: self.part(m, "image").update(license="All rights reserved"))
        self.accepted("license:tile")

    def test_a_model_in_the_wrong_unit(self):
        self.edit(lambda m: self.part(m, "model").update(size=[40, 40, 200]))
        self.assertIn("100 times", self.stops()["size:Post"]["say"])
        self.accepted("size:Post")

    def test_a_kit_that_costs_money(self):
        self.edit(lambda m: m.update(cost={"amount": 12, "currency": "USD", "for": "the tile"}))
        self.assertIn("12 USD", self.stops()["cost"]["say"])
        self.accepted("cost")

    def test_accepting_one_thing_does_not_accept_another(self):
        self.edit(lambda m: (self.part(m, "image").update(license="All rights reserved"), m.update(cost={"amount": 1, "currency": "USD"})))
        self.refused("cost", accept=["license:tile"])

    def test_damage_cannot_be_accepted(self):
        next((self.kit / "parts").glob("*.png")).unlink()
        stop = self.stops()["file:tile"]
        self.assertFalse(stop["you_may_accept"])
        self.refused("missing", accept=["file:tile"])

    def test_another_kit_with_the_same_name_and_version(self):
        call("kit_use", kit="inbox", parts=["tile"])
        self.edit(lambda m: m.update(brief="Changed."))
        self.refused("version")

    def test_a_world_with_that_name_is_there(self):
        call("world_apply", world="Mine", change={"size": 30, "resolution": 129})
        self.refused("Mine")


class Save(Case):
    def setUp(self):
        self.ws = empty(f"user-{self.id().split('.')[-1]}")

    def test_a_version_is_never_overwritten(self):
        make(self.ws)
        before = tree(self.ws / "kits")
        with self.assertRaisesRegex(ops.OpError, "version"):
            call("kit_save", name="posts", version=1, title="Again", objects=["Post"], **RIGHTS)
        self.assertEqual(tree(self.ws / "kits"), before)

    def test_no_license_no_kit(self):
        post()
        with self.assertRaisesRegex(ops.OpError, "license"):
            call("kit_save", name="a", version=1, title="A", objects=["Post"], author="Ann")
        self.assertFalse((self.ws / "kits").exists())

    def test_what_may_not_be_passed_on_is_not_packed(self):
        post()
        with self.assertRaisesRegex(ops.OpError, "Post"):
            call("kit_save", name="a", version=1, title="A", objects=["Post"], rights={"Post": {"license": "All rights reserved"}}, **RIGHTS)

    def test_the_scene_stays_as_it_was(self):
        o = post()
        o.location, o.hide_viewport = (5, 6, 1), True
        look = scene_look(), tuple(o.location), o.hide_viewport, [x.name for x in bpy.context.selected_objects]
        call("kit_save", name="a", version=1, title="A", objects=["Post"], **RIGHTS)
        self.assertEqual((scene_look(), tuple(o.location), o.hide_viewport, [x.name for x in bpy.context.selected_objects]), look)

    def test_what_a_kit_cannot_hold_is_told(self):
        post("Bench")
        post()
        call("world_apply", world="Yard", change={**WORLD, "layers": [{**WORLD["layers"][0], "avoid": [{"object": "Bench", "distance": 3}]}]})
        got = call("kit_save", name="a", version=1, title="A", world="Yard", **RIGHTS)
        self.assertTrue(any("Bench" in n for n in got["left_out"]), got)
        self.assertTrue(call("kit_check", kit="a")["ready"])

    def test_a_wood_keeps_its_age_and_its_clearings(self):
        asked = {"id": "grow", "year": 12, "start": "bare", "seeds": 2.0, "clear": [{"year": 5, "at": [0, 0], "radius": 6}]}
        call("world_apply", world="Yard", change={**WORLD, "layers": [{"id": "wood", "kind": "oak", "count": 12, "spacing": 3}], "ecology": [asked]})
        was = plan("Yard")["ecology"]
        call("kit_save", name="a", version=1, title="A", world="Yard", **RIGHTS)
        call("kit_use", kit="a", world="Second")
        self.assertEqual({k: plan("Second")["ecology"][0][k] for k in asked}, asked)
        self.assertEqual([y["stand"] for y in plan("Second")["ecology"][0]["past"]], [y["stand"] for y in was[0]["past"]])

    def test_no_path_of_the_makers_computer_is_in_it(self):
        make(self.ws)
        for p in (self.ws / "kits/posts/v0001").rglob("*"):
            if p.is_file():
                self.assertNotIn(str(ROOT).encode(), p.read_bytes(), p)


class Sketch(unittest.TestCase):
    def setUp(self):
        self.ws = empty(f"user-{self.id().split('.')[-1]}")

    def board(self, **layers):
        for k, strokes in layers.items():
            name = k.replace("__", ":")
            if "Plan" not in bpy.data.objects:
                call("gp_new", name="Plan", plane="top", layer=name)
            call("gp_draw", object="Plan", layer=name, strokes=strokes)

    def test_each_layer_becomes_what_its_name_says(self):
        self.board(path__way=[{"shape": "line", "points": [[-20, 0], [20, 0]]}], stream__brook=[{"shape": "line", "points": [[0, 25], [0, -25]]}],
                   pond__pool=[{"shape": "ellipse", "center": [12, 12], "size": [16, 8]}], hill__top=[{"shape": "ellipse", "center": [-15, 15], "size": [14, 14]}],
                   pad__yard=[{"shape": "rect", "center": [-15, -15], "size": [8, 8]}], bridge__plank=[{"shape": "line", "points": [[-5, 0], [5, 0]]}])
        c = call("world_sketch", sketch="Plan")["change"]
        self.assertEqual({k: [x["id"] for x in v] for k, v in c.items() if isinstance(v, list) and k != "center"},
                         {"paths": ["way"], "streams": ["brook"], "ponds": ["pool"], "hills": ["top"], "pads": ["yard"], "bridges": ["plank"]})
        pool = c["ponds"][0]
        np.testing.assert_allclose((*pool["at"], pool["length"], pool["radius"] * 2), (12, 12, 16, 8), atol=0.25)
        self.assertLess(abs(math.sin(math.radians(pool["turn"]))), 0.02)
        call("world_apply", world="New", change={**c, "size": 60, "resolution": 129})

    def test_a_turned_and_scaled_board_is_read_where_it_lies(self):
        self.board(path__way=[{"shape": "line", "points": [[-1, 0], [1, 0]]}])
        o = bpy.data.objects["Plan"]
        o.scale, o.rotation_euler, o.location = (10, 10, 10), (0, 0, math.pi / 2), (3, 4, 9)
        p = call("world_sketch", sketch="Plan")["change"]["paths"][0]["points"]
        np.testing.assert_allclose((p[0], p[-1]), ((3, -6), (3, 14)), atol=1e-3)

    def test_a_wobbly_line_keeps_its_shape_with_few_points(self):
        t = np.linspace(0, 1, 900)
        self.board(path__way=[{"shape": "line", "points": [[float(40 * a - 20), float(6 * math.sin(7 * a))] for a in t]}])
        p = np.array(call("world_sketch", sketch="Plan")["change"]["paths"][0]["points"])
        self.assertLessEqual(len(p), 64)
        self.assertLess(np.abs(np.interp(40 * t - 20, p[:, 0], p[:, 1]) - 6 * np.sin(7 * t)).max(), 0.15)

    def test_only_what_was_redrawn_changes(self):
        call("world_apply", world="W", change={"size": 60, "resolution": 129, "paths": [{"id": "way", "points": [[-20, 0], [20, 0]], "width": 2.5}], "ponds": [{"id": "pool", "at": [0, 15], "radius": 5, "depth": 2}]})
        self.board(path__way=[{"shape": "line", "points": [[-20, 0], [20, 0]]}], pond__pool=[{"shape": "ellipse", "center": [10, 15], "size": [10, 10]}])
        got = call("world_sketch", sketch="Plan", world="W")
        self.assertEqual(list(got["change"]), ["ponds"])
        call("world_apply", world="W", change=got["change"])
        spec = plan("W")
        self.assertEqual((spec["ponds"][0]["depth"], spec["paths"][0]["width"]), (2, 2.5))
        self.assertEqual(call("world_sketch", sketch="Plan", world="W")["change"], {})

    def test_an_emptied_layer_takes_the_thing_away_and_one_never_drawn_does_not(self):
        call("world_apply", world="W", change={"size": 60, "resolution": 129, "paths": [{"id": "way", "points": [[-20, 0], [20, 0]]}, {"id": "other", "points": [[-20, 9], [20, 9]]}]})
        self.board(path__way=[{"shape": "line", "points": [[-20, 0], [20, 0]]}])
        d = bpy.data.objects["Plan"].data.layers["path:way"].frames[0].drawing
        d.remove_strokes()
        self.assertEqual(call("world_sketch", sketch="Plan", world="W")["change"], {"paths": [{"id": "way", "remove": True}]})

    def test_layers_with_other_names_are_told_and_left(self):
        self.board(Notes=[{"shape": "line", "points": [[0, 0], [1, 1]]}], path__way=[{"shape": "line", "points": [[-20, 0], [20, 0]]}])
        got = call("world_sketch", sketch="Plan")
        self.assertTrue(any("Notes" in n for n in got["notes"]))
        self.assertEqual(list(got["change"]), ["paths"])

    def test_a_drawing_that_stands_upright_is_refused(self):
        call("gp_new", name="Wall", plane="front", layer="path:way")
        call("gp_draw", object="Wall", layer="path:way", strokes=[{"shape": "line", "points": [[0, 0], [5, 5]]}])
        with self.assertRaisesRegex(ops.OpError, "from above"):
            call("world_sketch", sketch="Wall")


if __name__ == "__main__":
    only = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    r = unittest.main(argv=["kits", *only], exit=False, verbosity=1).result
    sys.exit(0 if r.wasSuccessful() else 1)
