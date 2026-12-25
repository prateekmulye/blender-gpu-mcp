"""Blender-side proof for real maps in editable worlds: elevation maps as the ground, surveyed roads and streams, and scans.

The files are written here byte by byte, so what they hold is known exactly. Places are compared with numbers worked out
beforehand by PROJ (pyproj 3.7), which is not used by the add-on.

    "$BLENDER_PATH" -b --factory-startup --python-exit-code 1 --python tests/maps.py -- [TestClass ...]
"""
# proof: in-blender
import json
import math
import os
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import map_files as F
from gpu_mcp_bridge import map_math as G
from gpu_mcp_bridge import ops
from gpu_mcp_bridge import ops_editable as E

TMP = tempfile.TemporaryDirectory()
ops.WORKSPACE = str(Path(TMP.name).resolve())
WS = Path(ops.WORKSPACE)
call = lambda op, **a: ops.OPS[op](a)

PROJ = [("EPSG:32632", 7.6586, 45.9763, 396088.266104, 5092288.986978), ("EPSG:32632", 11.9, 60.1, 661232.233993, 6666086.421173), ("EPSG:32632", 6.0, 0.5, 166034.098267, 55341.388216),
        ("EPSG:32756", 151.2153, -33.8568, 334900.569652, 6252288.752888), ("EPSG:25833", 13.4050, 52.5200, 391779.259252, 5820072.159087), ("EPSG:26910", -122.4783, 37.8199, 545915.816214, 4185961.038977),
        ("EPSG:3857", 7.6586, 45.9763, 852551.452189, 5776552.091708)]


def tiff(name, z, scale, corner, crs=32632, datum=5773, nodata=None, point=False, tile=0, credit=None, unit=None, geo=False):
    """A GeoTIFF with north up: corner is the outer corner in the north-west, or the first post with point."""
    z = np.asarray(z)
    kind = {"f": 3, "i": 2, "u": 1}[z.dtype.kind]
    h, w = z.shape
    tags = {256: (4, [w]), 257: (4, [h]), 258: (3, [z.dtype.itemsize * 8]), 259: (3, [8]), 262: (3, [1]), 277: (3, [1]), 339: (3, [kind]),
            33550: (12, [scale, scale, 0.0]), 33922: (12, [0.0, 0.0, 0.0, corner[0], corner[1], 0.0])}
    keys = [(1024, 2 if geo else 1), (1025, 2 if point else 1)]
    if crs:
        keys.append((2048 if geo else 3072, crs))
    if datum:
        keys.append((4096, datum))
    if unit:
        keys.append((4099, unit))
    tags[34735] = (3, [1, 1, 0, len(keys)] + [v for k, c in keys for v in (k, 0, 1, c)])
    if nodata is not None:
        tags[42113] = (2, f"{nodata}\0".encode())
    if credit:
        tags[33432] = (2, credit.encode() + b"\0")
    if tile:
        blocks = [np.pad(z[j:j + tile, i:i + tile], [(0, tile - len(z[j:j + tile])), (0, tile - z[j:j + tile, i:i + tile].shape[1])]) for j in range(0, h, tile) for i in range(0, w, tile)]
        tags[322], tags[323] = (4, [tile]), (4, [tile])
        where, long = 324, 325
    else:
        blocks = [z[j:j + 16] for j in range(0, h, 16)]
        tags[278] = (4, [16])
        where, long = 273, 279
    data = [zlib.compress(np.ascontiguousarray(b).astype(b.dtype.newbyteorder("<")).tobytes()) for b in blocks]
    at = 8 + np.r_[0, np.cumsum([len(d) + len(d) % 2 for d in data])]
    tags[where], tags[long] = (4, [int(v) for v in at[:-1]]), (4, [len(d) for d in data])
    body, extra = b"".join(d + b"\0" * (len(d) % 2) for d in data), b""
    start = int(at[-1])
    first = start + 2 + 12 * len(tags) + 4
    out = struct.pack("<H", len(tags))
    for k in sorted(tags):
        t, v = tags[k]
        raw = v if t == 2 else struct.pack("<" + {3: "H", 4: "I", 12: "d"}[t] * len(v), *v)
        if len(raw) <= 4:
            out += struct.pack("<HHI", k, t, len(v)) + raw.ljust(4, b"\0")
        else:
            out += struct.pack("<HHII", k, t, len(v), first + len(extra))
            extra += raw + b"\0" * (len(raw) % 2)
    (WS / name).write_bytes(struct.pack("<2sHI", b"II", 42, start) + body + out + b"\0\0\0\0" + extra)
    return name


def hill(e, n):
    """A smooth land with a known height everywhere, around E 396000 N 5092000."""
    x, y = np.asarray(e, float) - 396000, np.asarray(n, float) - 5092000
    return 1500 + 40 * np.sin(x / 90) * np.cos(y / 110) + 0.06 * x - 0.03 * y


def posts(w, h, step, west, north):
    """East and north of the middle of every cell."""
    return np.meshgrid(west + (np.arange(w) + 0.5) * step, north - (np.arange(h) + 0.5) * step)


def survey(name="alp.tif", step=5.0, side=200, **k):
    west, north = 396000 - side * step / 2, 5092000 + side * step / 2
    return tiff(name, hill(*posts(side, side, step, west, north)).astype(np.float32), step, (west, north), **k)


class Places(unittest.TestCase):
    def test_places_agree_with_proj_within_a_millimetre(self):
        for code, lon, lat, e, n in PROJ:
            s = G.system(code)
            got = G.from_lonlat(s, np.array([lon]), np.array([lat]))
            self.assertLess(math.dist((got[0][0], got[1][0]), (e, n)), 0.001, code)
            back = G.to_lonlat(s, *got)
            self.assertLess(max(abs(back[0][0] - lon), abs(back[1][0] - lat)), 1e-10, code)

    def test_a_system_it_does_not_know_is_only_used_as_it_is(self):
        s = G.system("EPSG:2056")
        self.assertEqual(s["kind"], "flat")
        with self.assertRaisesRegex(ValueError, "2056"):
            G.to_lonlat(s, np.array([1.0]), np.array([1.0]))

    def test_three_points_give_the_turn_and_say_how_well_they_fit(self):
        here = np.array([[0, 0], [100, 0], [30, 80.0]])
        c, s = math.cos(0.3), math.sin(0.3)
        there = here @ np.array([[c, s], [-s, c]]) + [5000, 7000]
        fit = G.fit(there, here)
        np.testing.assert_allclose(fit["at"], [5000, 7000], atol=1e-8)
        self.assertAlmostEqual(fit["turn"], math.degrees(0.3), 9)
        self.assertLess(max(fit["off"]), 1e-8)
        there[2] += [3, 0]
        self.assertGreater(max(G.fit(there, here)["off"]), 1.0)
        there = here * 1.01 + [5000, 7000]
        self.assertAlmostEqual(G.fit(there, here)["stretch"], 1.01, 9)


class Files(unittest.TestCase):
    def test_a_geotiff_says_where_it_lies(self):
        z = np.arange(35 * 50, dtype=np.float32).reshape(35, 50)
        for tile in (0, 16):
            i = F.look(str(WS / tiff("a.tif", z, 2.0, (1000, 9000), nodata=-9999, credit="(c) Survey", tile=tile)))
            self.assertEqual((i["w"], i["h"], i["crs"], i["datum"], i["unit"], i["credit"], i["nodata"]), (50, 35, "EPSG:32632", "EGM96 height (EPSG:5773)", 1.0, "(c) Survey", -9999))
            self.assertEqual((i["x0"], i["y0"], i["dx"], i["dy"]), (1001, 8999, 2, -2))  # the middle of the first cell
            np.testing.assert_array_equal(F.read(i, 3, 31, 5, 47), z[3:31, 5:47])

    def test_a_post_map_begins_at_its_first_post(self):
        i = F.look(str(WS / tiff("p.tif", np.zeros((20, 20), np.int16), 2.0, (1000, 9000), point=True)))
        self.assertEqual((i["x0"], i["y0"]), (1000, 9000))

    def test_whole_numbers_stay_metres(self):
        z = (np.arange(400).reshape(20, 20) + 1200).astype(np.int16)
        i = F.look(str(WS / tiff("i.tif", z, 2.0, (0, 0))))
        np.testing.assert_array_equal(F.read(i, 0, 20, 0, 20), z)

    def test_feet_are_told(self):
        i = F.look(str(WS / tiff("f.tif", np.zeros((20, 20), np.float32), 2.0, (0, 0), datum=5703, unit=9003)))
        self.assertAlmostEqual(i["unit"], 1200 / 3937, 12)
        self.assertEqual(F.look(str(WS / tiff("f.tif", np.zeros((20, 20), np.float32), 2.0, (0, 0), datum=None)))["datum"], None)

    def test_an_ascii_grid_with_its_prj(self):
        z = np.arange(12.0).reshape(3, 4)
        z[1, 2] = -9999
        head = "ncols 4\nnrows 3\nxllcorner 500\nyllcorner 100\ncellsize 10\nNODATA_value -9999\n"
        (WS / "g.asc").write_text(head + "\n".join(" ".join(map(str, r)) for r in z))
        (WS / "g.prj").write_text('PROJCS["ETRS_1989_UTM_Zone_32N",GEOGCS["GCS_ETRS_1989",DATUM["D_ETRS_1989",SPHEROID["GRS_1980",6378137.0,298.257222101]],PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]],PROJECTION["Transverse_Mercator"],UNIT["Meter",1.0]]')
        i = F.look(str(WS / "g.asc"))
        self.assertEqual((i["crs"], i["x0"], i["y0"], i["dx"], i["dy"], i["datum"]), ("EPSG:25832", 505, 125, 10, -10, None))
        got = F.read(i, 0, 3, 0, 4)
        self.assertTrue(np.isnan(got[1, 2]))
        self.assertEqual((got[0, 0], got[2, 3], np.isnan(got).sum()), (0, 11, 1))

    def test_a_shuttle_tile_is_known_by_its_name(self):
        z = np.full((1201, 1201), 700, ">i2")
        z[0, 0], z[5, 5] = 812, -32768
        (WS / "N45E007.hgt").write_bytes(z.tobytes())
        i = F.look(str(WS / "N45E007.hgt"))
        self.assertEqual((i["crs"], i["x0"], i["y0"], i["dx"]), ("EPSG:4326", 7, 46, 1 / 1200))
        got = F.read(i, 0, 10, 0, 10)
        self.assertEqual((got[0, 0], np.isnan(got).sum(), "EGM96" in i["datum"]), (812, 1, True))

    def test_a_plain_picture_is_refused_in_words(self):
        with self.assertRaisesRegex(ValueError, "does not say where"):
            F.look(str(WS / tiff("a.tif", np.zeros((20, 20), np.float32), 0.0, (0, 0))))
        (WS / "broken.tif").write_bytes(b"II*\0" + b"\xff" * 40)
        with self.assertRaises(ValueError):
            F.look(str(WS / "broken.tif"))


def world(change, **k):
    return call("world_apply", world="Alp", change=change, **k)


def plan(change, **k):
    return call("world_plan", world="Alp", change=change, **k)


def ground():
    o = E.entity("Alp", "ground")
    co = np.empty(len(o.data.vertices) * 3)
    o.data.vertices.foreach_get("co", co)
    return co.reshape(-1, 3)


def told(**k):
    return call("world_state", world="Alp", **k)


HERE = {"seed": 1, "size": 400, "resolution": 129}
MAP = {"file": "alp.tif", "origin": [396000, 5092000]}


class Ground(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        survey()

    def setUp(self):
        call("reset_scene")

    def test_the_ground_is_the_land_on_the_map(self):
        got = world({**HERE, "ground": {"map": MAP}})
        m = told()["map"]
        co = ground()
        real = hill(396000 + co[:, 0], 5092000 + co[:, 1])
        self.assertLess(np.abs(co[:, 2] + m["zero"] - real).max(), 0.03)
        self.assertGreaterEqual(co[:, 2].min(), 0)
        self.assertLess(co[:, 2].min(), 1)
        self.assertEqual((m["crs"], m["heights_from"], m["posts_m"]), ("EPSG:32632", "EGM96 height (EPSG:5773)", 5.0))
        self.assertIn("alp.tif", " ".join(got["notes"]))

    def test_bumps_and_hills_come_on_top_only_when_asked(self):
        world({**HERE, "ground": {"map": MAP}})
        flat = ground()
        world({"hills": [{"id": "h", "at": [0, 0], "radius": 50, "height": 10}]})
        up = ground()[:, 2] - flat[:, 2]
        self.assertAlmostEqual(up.max(), 10, 1)
        self.assertLess(np.abs(up[np.hypot(*flat.T[:2]) > 51]).max(), 1e-4)

    def test_what_heights_are_measured_from_is_asked_before_anything_is_made(self):
        survey("mute.tif", datum=None)
        ask = {**HERE, "ground": {"map": {**MAP, "file": "mute.tif"}}}
        got = plan(ask)
        self.assertEqual([c["id"] for c in got["conflicts"]], ["ground.map:heights"])
        self.assertIn("measured from", got["conflicts"][0]["say"])
        with self.assertRaises(ops.OpError):
            world(ask)
        self.assertIsNone(bpy.data.collections.get("Alp"))
        ask["ground"]["map"]["heights_from"] = "EGM96"
        ask["ground"]["map"]["unit"] = "ft"
        world(ask)
        self.assertEqual((told()["map"]["heights_from"], told()["map"]["unit"]), ("EGM96", "ft"))
        self.assertLess(np.ptp(ground()[:, 2]), 40)
        call("reset_scene")
        ask["ground"]["map"] = {**MAP, "file": "mute.tif"}
        world(ask, resolve={"ground.map:heights": "allow"})
        self.assertIn("not known", told()["map"]["heights_from"])
        self.assertEqual(plan({"hills": [{"id": "h", "at": [0, 0]}]})["conflicts"], [])

    def test_a_map_in_degrees_lies_in_the_right_place(self):
        step, w = 1 / 20000, 160
        s = G.system("EPSG:32632")
        lon, lat = G.to_lonlat(s, np.array([396000.0]), np.array([5092000.0]))
        west, north = lon[0] - step * w / 2, lat[0] + step * w / 2
        e, n = G.from_lonlat(s, *posts(w, w, step, west, north))
        tiff("deg.tif", hill(e, n).astype(np.float32), step, (west, north), crs=4326, geo=True)
        world({**HERE, "size": 300, "ground": {"map": {"file": "deg.tif", "origin": [float(lon[0]), float(lat[0])]}}})
        co, m = ground(), told()["map"]
        self.assertEqual(m["works_in"], "EPSG:32632")
        self.assertLess(np.abs(co[:, 2] + m["zero"] - hill(396000 + co[:, 0], 5092000 + co[:, 1])).max(), 0.05)

    def test_three_known_points_lay_the_map(self):
        c, s = math.cos(0.4), math.sin(0.4)
        there = lambda x, y: [396050 + c * x - s * y, 5091980 + s * x + c * y]
        pts = [{"here": p, "map": there(*p)} for p in ([-100, -80], [120, -60], [10, 130])]
        ask = {**HERE, "ground": {"map": {"file": "alp.tif", "control": pts, "tolerance": 0.05}}}
        world(ask)
        co, m = ground(), told()["map"]
        self.assertLess(np.abs(co[:, 2] + m["zero"] - hill(*there(co[:, 0], co[:, 1]))).max(), 0.03)
        self.assertLess(max(r["off_m"] for r in m["control"]), 0.001)
        pts[1]["map"][0] += 0.6
        with self.assertRaisesRegex(ops.OpError, "tolerance"):
            plan(ask)
        with self.assertRaisesRegex(ops.OpError, "3 "):
            plan({**HERE, "ground": {"map": {"file": "alp.tif", "control": pts[:2]}}})

    def test_places_go_to_the_map_and_back(self):
        world({**HERE, "ground": {"map": {**MAP, "origin": [396010.5, 5091990.25]}}})
        a = told(places=[[12.25, -30.5], [0, 0]])["places"]
        self.assertEqual(a[1]["map"], [396010.5, 5091990.25])
        self.assertAlmostEqual(a[0]["map_height"], float(hill(*a[0]["map"])), 1)
        b = told(map_places=[r["map"] for r in a])["places"]
        np.testing.assert_allclose([r["here"] for r in b], [[12.25, -30.5], [0, 0]], atol=1e-6)
        lon, lat = G.to_lonlat(G.system("EPSG:32632"), *a[0]["map"])
        np.testing.assert_allclose(a[0]["lon_lat"], [lon, lat], atol=1e-8)

    def test_gaps_are_asked_about_filled_softly_and_told(self):
        z = hill(*posts(200, 200, 5.0, 395500, 5092500)).astype(np.float32)
        z[90:104, 95:120] = -32767
        tiff("holes.tif", z, 5.0, (395500, 5092500), nodata=-32767)
        ask = {**HERE, "ground": {"map": {**MAP, "file": "holes.tif"}}}
        c = plan(ask)["conflicts"]
        self.assertEqual([q["id"] for q in c], ["ground.map:gaps"])
        world(ask, resolve={"ground.map:gaps": "allow"})
        co, m = ground(), told()["map"]
        self.assertAlmostEqual(m["no_height"], 70 * 125 / 160000, 1)
        self.assertLess(np.abs(co[:, 2] + m["zero"] - hill(396000 + co[:, 0], 5092000 + co[:, 1])).max(), 45)
        me = E.entity("Alp", "ground").data
        mark = np.array([v.value for v in me.attributes["no_height"].data]) > 0.5
        self.assertAlmostEqual(mark.mean(), m["no_height"], 2)

    def test_the_world_does_not_need_the_file_any_more(self):
        survey("gone.tif")
        world({**HERE, "ground": {"map": {**MAP, "file": "gone.tif"}}})
        was = ground()
        blend = str(WS / "alp.blend")
        bpy.ops.wm.save_as_mainfile(filepath=blend)
        os.remove(WS / "gone.tif")
        G.KEPT.clear()
        bpy.ops.wm.open_mainfile(filepath=blend)
        world({"hills": [{"id": "h", "at": [100, 100], "radius": 30, "height": 5}]})
        now = ground()
        far = np.hypot(now[:, 0] - 100, now[:, 1] - 100) > 31
        np.testing.assert_array_equal(now[far], was[far])
        with self.assertRaisesRegex(ops.OpError, "gone.tif"):
            plan({"size": 800})
        call("world_apply", world="Alp", undo=True, plan=call("world_plan", world="Alp", undo=True)["plan"])
        np.testing.assert_array_equal(ground(), was)

    def test_what_was_sculpted_by_hand_stays(self):
        world({**HERE, "ground": {"map": MAP}})
        me = E.entity("Alp", "ground").data
        i = 129 * 64 + 20
        me.vertices[i].co.z += 3
        me.update()
        z = me.vertices[i].co.z
        world({"ground": {"relief": 0.5, "feature_size": 20}})
        self.assertAlmostEqual(E.entity("Alp", "ground").data.vertices[i].co.z, z, delta=0.6)
        self.assertGreater(E.entity("Alp", "ground").data.vertices[i].co.z, z - 1)

    def test_taking_the_map_away_and_undoing_it(self):
        world({**HERE, "ground": {"relief": 2}})
        made = ground()
        world({"ground": {"map": MAP}})
        land = ground()
        self.assertGreater(np.ptp(land[:, 2]), 30)
        call("world_apply", world="Alp", undo=True, plan=call("world_plan", world="Alp", undo=True)["plan"])
        np.testing.assert_array_equal(ground(), made)
        self.assertNotIn("map", told())
        call("world_apply", world="Alp", redo=True, plan=call("world_plan", world="Alp", redo=True)["plan"])
        np.testing.assert_array_equal(ground(), land)
        world({"ground": {"map": None}})
        self.assertNotIn("map", told())

    def test_wrong_wishes_are_refused_in_words(self):
        no = lambda text, m, **g: self.assertRaisesRegex(ops.OpError, text, plan, {**HERE, "ground": {"map": {**MAP, **m}, **g}})
        no("workspace", {"file": "../x.tif"})
        no("does not exist", {"file": "none.tif"})
        no("must end with", {"file": "a.png"})
        no("does not reach", {"origin": [100, 100]})
        no("EPSG:32632", {"crs": "EPSG:32633"})
        no("does not take", {"wrong": 1})
        no("own valleys", {}, erosion=0.5)
        no("unit", {"unit": "miles"})
        with self.assertRaisesRegex(ops.OpError, "size"):
            plan({"ground": {"map": MAP}})
        survey("where.tif", crs=None)
        no("coordinate system", {"file": "where.tif"})
        world({**HERE, "ground": {"map": {**MAP, "file": "where.tif", "crs": "EPSG:32632"}}})


if __name__ == "__main__":
    unittest.main(argv=["maps", *(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])], verbosity=1)
