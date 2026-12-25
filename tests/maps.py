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

    def test_a_state_plane_is_not_taken_for_a_utm_zone(self):
        for code in ("EPSG:26929", "EPSG:26960", "EPSG:25801", "EPSG:25860"):
            self.assertEqual(G.system(code)["kind"], "flat", code)
        self.assertEqual([G.system(c)["kind"] for c in ("EPSG:26901", "EPSG:26923", "EPSG:25828", "EPSG:25838")], ["utm"] * 4)
        self.assertEqual(G.zone_at(G.system("EPSG:4269"), 173.0, 52.9)["code"], 32659)  # the last of the Aleutians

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

    def test_an_ascii_grid_of_a_usual_size_is_read(self):
        z = hill(*posts(150, 150, 5.0, 395500, 5092500))
        (WS / "big.asc").write_text("ncols 150\nnrows 150\nxllcorner 395500\nyllcorner 5091750\ncellsize 5\n" + "\n".join(" ".join(f"{v:.3f}" for v in r) for r in z))
        np.testing.assert_allclose(F.read(F.look(str(WS / "big.asc")), 0, 150, 0, 150), z, atol=0.001)

    def test_damaged_files_are_refused_in_words(self):
        survey("whole.tif")
        whole = (WS / "whole.tif").read_bytes()
        at = struct.unpack("<I", whole[4:8])[0]
        n = struct.unpack("<H", whole[at:at + 2])[0]
        rows = {struct.unpack("<H", whole[at + 2 + 12 * k:at + 4 + 12 * k])[0]: at + 2 + 12 * k for k in range(n)}

        def tif(name, *puts):
            b = bytearray(whole)
            for i, v in puts:
                b[i:i + len(v)] = v
            (WS / name).write_bytes(b)
        tif("empty.tif", (rows[256] + 4, struct.pack("<I", 0)))  # a width that says it has no value
        tif("end.tif", (4, struct.pack("<I", len(whole) - 1)))  # its tags begin at its last byte
        tif("wide.tif", (rows[256] + 8, struct.pack("<I", 2_000_000_000)), (rows[257] + 8, struct.pack("<I", 2_000_000_000)))
        head = "ncols {}\nnrows 3\nxllcorner {}\nyllcorner 0\ncellsize {}\n1 2 3\n"
        for name, v in (("a.asc", ("1e999", 0, 5)), ("b.asc", ("3", "nan", 5)), ("c.asc", ("3", 0, 0)), ("d.asc", ("3", 0, "inf"))):
            (WS / name).write_text(head.format(*v))
        for name in ("empty.tif", "end.tif", "wide.tif", "a.asc", "b.asc", "c.asc", "d.asc"):
            with self.assertRaises(ValueError, msg=name) as e:
                i = F.look(str(WS / name))
                F.read(i, 0, 3, 0, 3)
            self.assertIs(type(e.exception), ValueError, name)

    def test_a_word_among_the_heights_is_told_in_words(self):
        for name, rows in (("word.asc", "1 2 3\n4 five 6\n7 8 9\n"), ("last.asc", "1 2 3\n4 5 6\n7 8 9 end\n")):
            (WS / name).write_text("ncols 3\nnrows 3\nxllcorner 0\nyllcorner 0\ncellsize 5\n" + rows)
            with self.assertRaisesRegex(ValueError, "not a number"):
                F.read(F.look(str(WS / name)), 0, 3, 0, 3)

    def test_a_map_that_needs_too_much_memory_is_not_opened(self):
        z = np.zeros((64, 64), np.float32)
        tiff("tile.tif", z, 5.0, (395500, 5092500), tile=64)
        i = F.look(str(WS / "tile.tif"))
        most, F.AT_ONCE = F.AT_ONCE, 1000
        try:
            with self.assertRaisesRegex(ValueError, "at once"):
                F.read(i, 0, 2, 0, 2)
        finally:
            F.AT_ONCE = most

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


def step(**k):
    """Undo and the like, which need a plan first."""
    return call("world_apply", world="Alp", plan=call("world_plan", world="Alp", **k)["plan"], **k)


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
        self.assertRaisesRegex(ops.OpError, "tolerance", plan, ask)
        with self.assertRaisesRegex(ops.OpError, "3 "):
            plan({**HERE, "ground": {"map": {"file": "alp.tif", "control": pts[:2]}}})

    def test_places_go_to_the_map_and_back(self):
        world({**HERE, "ground": {"map": {**MAP, "origin": [396010.5, 5091990.25]}}})
        a = told(places=[[12.25, -30.5], [0, 0]])["places"]
        self.assertEqual(a[1]["map"], [396010.5, 5091990.25])
        self.assertAlmostEqual(a[0]["map_height"], float(hill(*a[0]["map"])), 1)
        b = told(map_places=[r["map"] for r in a])["places"]
        np.testing.assert_allclose([r["here"] for r in b], [[12.25, -30.5], [0, 0]], rtol=0, atol=1e-6)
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

    def test_a_fine_map_is_not_needed_again_for_other_changes(self):
        tiff("fine.tif", hill(*posts(500, 500, 1.0, 395750, 5092250)).astype(np.float32), 1.0, (395750, 5092250))
        world({"seed": 1, "size": 400, "resolution": 129, "ground": {"map": {**MAP, "file": "fine.tif"}}})
        was = ground()
        os.remove(WS / "fine.tif")
        world({"hills": [{"id": "h", "at": [100, 100], "radius": 30, "height": 5}]})
        far = np.hypot(was[:, 0] - 100, was[:, 1] - 100) > 31
        np.testing.assert_array_equal(ground()[far], was[far])
        world({"ground": {"relief": 1.0, "feature_size": 20}})
        self.assertGreater(np.abs(ground()[far] - was[far])[:, 2].max(), 0.2)
        world({"size": 300})

    def test_a_gap_that_comes_in_when_the_ground_moves_is_asked_about(self):
        z = hill(*posts(500, 500, 1.0, 395750, 5092250)).astype(np.float32)
        z[:, 452:456] = -32767  # 2 m beside the ground
        tiff("beside.tif", z, 1.0, (395750, 5092250), nodata=-32767)
        world({"seed": 1, "size": 400, "resolution": 513, "ground": {"map": {**MAP, "file": "beside.tif"}}})
        self.assertEqual(told()["map"]["no_height"], 0)
        self.assertEqual([c["id"] for c in plan({"center": [5, 0]})["conflicts"]], ["ground.map:gaps"])

    def test_the_prj_beside_a_grid_counts_as_a_part_of_it(self):
        e, n = posts(120, 120, 5.0, 395700, 5092300)
        (WS / "g2.asc").write_text("ncols 120\nnrows 120\nxllcorner 395700\nyllcorner 5091700\ncellsize 5\n" + "\n".join(" ".join(f"{v:.2f}" for v in r) for r in hill(e, n)))
        put = lambda zone: (WS / "g2.prj").write_text(f'PROJCS["ETRS_1989_UTM_Zone_{zone}N",GEOGCS["x"]]')
        put(32)
        world({**HERE, "size": 200, "ground": {"map": {**MAP, "file": "g2.asc", "heights_from": "EGM96", "unit": "m"}}})
        put(33)
        with self.assertRaisesRegex(ops.OpError, "has changed"):
            world({"size": 500})
        with tempfile.TemporaryDirectory() as far:
            (Path(far) / "x.prj").write_text('PROJCS["ETRS_1989_UTM_Zone_32N",GEOGCS["x"]]')
            os.remove(WS / "g2.prj")
            os.symlink(Path(far) / "x.prj", WS / "g2.prj")
            with self.assertRaisesRegex(ops.OpError, "outside the workspace"):
                world({"ground": {"map": {"file": "g2.asc"}}})
            os.remove(WS / "g2.prj")

    def test_an_older_version_sees_that_it_cannot_make_this_world(self):
        world({**HERE, "ground": {"map": MAP}})
        book = json.loads(bpy.data.collections["Alp"][E.BOOK])
        self.assertEqual(E._unknown(book["spec"]), ["maps"])  # what an older version refuses to go on with
        self.assertNotIn("maps", told()["description"])
        world({"ground": {"map": None}})
        self.assertEqual(E._unknown(json.loads(bpy.data.collections["Alp"][E.BOOK])["spec"]), [])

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


def away(p, line):
    """How far places are from a line of straight pieces, by this file's own sum."""
    p, line = np.asarray(p, float).reshape(-1, 2), np.asarray(line, float)
    a, e = line[:-1], np.diff(line, axis=0)
    t = np.clip(((p[:, None] - a) * e).sum(2) / (e * e).sum(1), 0, 1)
    return np.hypot(*np.moveaxis(p[:, None] - a - t[..., None] * e, 2, 0)).min(1)


def lines(name, rows, crs=None, degrees=True):
    """A GeoJSON file of lines given east and north in UTM 32: rows are (properties, points) or (properties, list of lines)."""
    utm = G.system("EPSG:32632")
    there = lambda p: [[float(v[0]) for v in G.to_lonlat(utm, [q[0]], [q[1]])] if degrees else [float(q[0]), float(q[1])] for q in p]
    feats = [{"type": "Feature", "properties": k, "geometry": {"type": "MultiLineString", "coordinates": [there(q) for q in p]} if np.ndim(p[0][0]) else {"type": "LineString", "coordinates": there(p)}} for k, p in rows]
    (WS / name).write_text(json.dumps({"type": "FeatureCollection", "features": feats, **({"crs": {"type": "name", "properties": {"name": crs}}} if crs else {})}))
    return name


def way(key, ident):
    book = E._book(next(c for c in bpy.data.collections if c.get(E.BOOK)))
    if key == "routes":
        from gpu_mcp_bridge import route_math
        return route_math.found(book["spec"])[ident]["line"]
    return E.M.curve(next(r for r in book["spec"][key] if r["id"] == ident)["points"], 0.5)[0]


def row(key, ident):
    return next(r for r in told()[key] if r["id"] == ident)


ROAD = np.array([[-190, -60], [-120, -52], [-60, -10], [0, 5], [55, 60], [120, 66], [185, 90]], float)
BROOK = np.array([[-20, 190], [-32, 90], [-28, 20], [-38, -70], [-20, -190]], float)
UP = np.array([396000, 5092000.0])


class Lines(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        survey()

    def setUp(self):
        call("reset_scene")

    def test_a_surveyed_road_lies_on_its_line_after_three_known_points(self):
        c, s = math.cos(0.4), math.sin(0.4)
        there = lambda p: np.asarray(p) @ np.array([[c, s], [-s, c]]) + UP + [50, -20]
        pts = [{"here": p, "map": there(p).tolist()} for p in ([-100, -80], [120, -60], [10, 130])]
        lines("roads.geojson", [({"name": "Mill Road"}, there(ROAD))])
        world({**HERE, "ground": {"map": {"file": "alp.tif", "control": pts, "tolerance": 0.05}}, "routes": [{"id": "mill", "survey": {"file": "roads.geojson"}, "kind": "gravel", "width": 4}]})
        got, r = way("routes", "mill"), row("routes", "mill")
        off = max(away(got, ROAD).max(), away(ROAD, got).max())
        self.assertLess(off, 1.0)  # only its corners are rounded
        self.assertLess(away(got[[0, -1]], ROAD[[0, -1]]).max(), 0.01)
        self.assertAlmostEqual(r["survey"]["off_m"], off, 1)
        self.assertEqual((r["survey"]["file"], r["survey"]["name"]), ("roads.geojson", "Mill Road"))
        o = E.entity("Alp", "mill.surface")
        co = np.array([o.matrix_world @ v.co for v in o.data.vertices])
        self.assertLess(away(co[:, :2], ROAD).max(), 3.6)
        top = co[away(co[:, :2], ROAD) < 1]
        e = there(top[:, :2])
        self.assertLess(np.abs(top[:, 2] + told()["map"]["zero"] - hill(*e.T)).max(), 3)

    def test_a_road_drawn_over_a_stream_gets_a_bridge_there(self):
        lines("both.geojson", [({"name": "Mill Road"}, ROAD + UP), ({"name": "Brook"}, BROOK + UP)])
        world({**HERE, "ground": {"map": MAP}, "streams": [{"id": "brook", "survey": {"file": "both.geojson", "feature": "Brook"}, "width": 3}],
               "routes": [{"id": "mill", "survey": {"file": "both.geojson", "feature": "Mill Road"}, "kind": "gravel", "width": 4}]})
        r = row("routes", "mill")
        self.assertEqual(len(r["bridges"]), 1)
        a, b = np.array(r["bridges"][0]["from"]), np.array(r["bridges"][0]["to"])
        self.assertLess(away((a + b) / 2, BROOK)[0], 3)
        self.assertIsNotNone(E.entity("Alp", "mill.bridge1.deck"))
        self.assertLess(away(way("routes", "mill"), ROAD).max(), 1.5)

    def test_a_stream_follows_its_line_and_runs_down_it(self):
        for flip in (False, True):
            call("reset_scene")
            lines("brook.geojson", [({"name": "Brook"}, (BROOK[::-1] if flip else BROOK) + UP)])
            got = world({**HERE, "ground": {"map": MAP}, "streams": [{"id": "brook", "survey": {"file": "brook.geojson"}, "width": 3}]})
            line = way("streams", "brook")
            self.assertLess(max(away(line, BROOK).max(), away(BROOK, line).max()), 0.6)
            z = hill(*(line[[0, -1]] + UP).T)
            self.assertGreater(z[0], z[1])
            self.assertEqual("other way" in " ".join(got["notes"]), hill(*(BROOK[0] + UP)) < hill(*(BROOK[-1] + UP)) if not flip else hill(*(BROOK[-1] + UP)) < hill(*(BROOK[0] + UP)))

    def test_pieces_of_one_name_are_joined(self):
        lines("cut.geojson", [({"name": "Mill Road"}, ROAD[3:] + UP), ({"name": "Lane"}, BROOK + UP), ({"name": "Mill Road"}, ROAD[:4][::-1] + UP)])
        world({**HERE, "ground": {"map": MAP}, "routes": [{"id": "mill", "survey": {"file": "cut.geojson", "feature": "Mill Road"}, "width": 3}]})
        self.assertLess(away(ROAD, way("routes", "mill")).max(), 1)
        lines("multi.geojson", [({"name": "Mill Road"}, [ROAD[:4] + UP, ROAD[3:] + UP])])
        world({"routes": [{"id": "mill", "survey": {"file": "multi.geojson"}}]})
        self.assertLess(away(ROAD, way("routes", "mill")).max(), 1)

    def test_a_file_with_more_than_one_line_asks_which(self):
        lines("many.geojson", [({"name": "Mill Road"}, ROAD + UP), ({"name": "Lane"}, BROOK + UP), ({}, BROOK + UP)])
        no = lambda text, **v: self.assertRaisesRegex(ops.OpError, text, plan, {**HERE, "ground": {"map": MAP}, "routes": [{"id": "mill", "survey": {"file": "many.geojson", **v}}]})
        no("Mill Road, Lane")
        no("Mill Road, Lane", feature="High Street")
        no("3 lines", feature=4)
        world({**HERE, "ground": {"map": MAP}, "routes": [{"id": "mill", "survey": {"file": "many.geojson", "feature": 1}}]})
        self.assertLess(away(ROAD, way("routes", "mill")).max(), 1)

    def test_a_road_goes_with_the_map_when_that_is_laid_anew(self):
        lines("one.geojson", [({"name": "Mill Road"}, ROAD + UP)])
        world({**HERE, "ground": {"map": MAP}, "routes": [{"id": "mill", "survey": {"file": "one.geojson"}, "width": 3}]})
        os.remove(WS / "one.geojson")
        world({"ground": {"map": {"origin": [396012, 5091993]}}})
        self.assertLess(away(way("routes", "mill"), ROAD - [12, -7]).max(), 1)
        world({"routes": [{"id": "mill", "width": 4}]})  # and does not need its file any more
        self.assertLess(away(way("routes", "mill"), ROAD - [12, -7]).max(), 1.2)

    def test_a_road_that_leaves_the_ground_is_cut_at_its_edge_and_that_is_told(self):
        far = np.vstack([ROAD, [[190, 300], [-150, 300], [-150, 150]]])
        lines("far.geojson", [({"name": "Mill Road"}, far + UP)])
        got = world({**HERE, "ground": {"map": MAP}, "routes": [{"id": "mill", "survey": {"file": "far.geojson"}, "width": 3}]})
        line = way("routes", "mill")
        self.assertAlmostEqual(np.abs(line).max(), 200, 0)
        self.assertLessEqual(np.abs(line).max(), 200)
        self.assertIn("leaves the ground", " ".join(got["notes"]))
        self.assertLess(away(line, far).max(), 1)
        lines("off.geojson", [({"name": "Mill Road"}, ROAD + UP + [5000, 0])])
        with self.assertRaisesRegex(ops.OpError, "does not cross the ground"):
            world({"routes": [{"id": "mill", "survey": {"file": "off.geojson"}}]})

    def test_a_road_over_steep_land_keeps_to_its_line_and_tells_how_steep_it_is(self):
        z = hill(*posts(200, 200, 5.0, 395500, 5092500)) * 1.0
        e, n = posts(200, 200, 5.0, 395500, 5092500)
        tiff("steep.tif", (z + 0.35 * (e - 396000)).astype(np.float32), 5.0, (395500, 5092500))
        lines("one.geojson", [({"name": "Mill Road"}, ROAD + UP)])
        got = world({**HERE, "ground": {"map": {**MAP, "file": "steep.tif"}}, "routes": [{"id": "mill", "survey": {"file": "one.geojson"}, "width": 4, "kind": "gravel"}]})
        r = row("routes", "mill")
        self.assertLess(away(way("routes", "mill"), ROAD).max(), 1)
        self.assertGreater(r["steepest"], 0.2)
        self.assertLess(max(r["deepest_cut_m"], r["highest_bank_m"]), 3.1)
        self.assertRegex(" ".join(got["notes"]), "mill .*steep")
        c = plan({"routes": [{"id": "mill", "grade": 0.08}]})["conflicts"]
        self.assertEqual([q["id"] for q in c], ["route:mill"])
        self.assertIn("dig", c[0]["say"])

    def test_the_banks_of_a_road_on_a_steep_slope_meet_the_land(self):
        e, n = posts(200, 200, 5.0, 395500, 5092500)
        x, y = e - 396000, n - 5092000
        land = lambda x, y: 0.9 * x - 13 * np.exp(-(y / 25) ** 2)
        tiff("side.tif", (1500 + land(x, y)).astype(np.float32), 5.0, (395500, 5092500))
        lines("side.geojson", [({"name": "Mill Road"}, np.array([[0, -150], [0, 150.0]]) + UP)])
        ask = {**HERE, "resolution": 513, "ground": {"map": {**MAP, "file": "side.tif"}}, "routes": [{"id": "mill", "survey": {"file": "side.geojson"}, "width": 4, "kind": "gravel", "grade": 0.08, "dig": 9}]}
        world(ask)
        co = ground().reshape(513, 513, 3)
        z, x, y = co[..., 2], co[..., 0], co[..., 1]
        self.assertGreater((z - z.mean() - land(x, y) + land(x, y).mean())[np.abs(x) < 1].max(), 4)
        step = np.abs(np.diff(z, axis=1)) / np.diff(x, axis=1)
        self.assertLess(step[np.abs(x[:, 1:]) > 6].max(), 0.9 + 2.2)

    def test_something_put_on_a_surveyed_road_later_is_told(self):
        lines("one.geojson", [({"name": "Mill Road"}, ROAD + UP)])
        world({**HERE, "ground": {"map": MAP}, "routes": [{"id": "mill", "survey": {"file": "one.geojson"}, "width": 3}]})
        got = way("routes", "mill")
        i = len(got) // 2
        co = ground()
        bpy.ops.mesh.primitive_cube_add(size=4, location=(*got[i], co[np.hypot(*(co[:, :2] - got[i]).T).argmin(), 2] + 1))
        bpy.context.object.name = "Barn"
        self.assertIn("Barn stands on the line of mill", " ".join(plan({"hills": [{"id": "h", "at": [-150, 150], "radius": 20, "height": 2}]})["notes"]))

    def test_wide_water_is_not_bridged_beyond_the_longest_bridge(self):
        lines("both.geojson", [({"name": "Mill Road"}, ROAD + UP), ({"name": "Brook"}, BROOK + UP)])
        ask = {**HERE, "ground": {"map": MAP}, "streams": [{"id": "brook", "survey": {"file": "both.geojson", "feature": "Brook"}, "width": 14, "bank": 6}],
               "routes": [{"id": "mill", "survey": {"file": "both.geojson", "feature": "Mill Road"}, "width": 4, "longest_bridge": 10}]}
        c = plan(ask)["conflicts"]
        self.assertEqual([q["id"] for q in c], ["route:mill"])
        self.assertIn("longest_bridge", c[0]["say"])

    def test_a_surveyed_line_and_ends_of_ones_own_do_not_mix(self):
        lines("one.geojson", [({"name": "Mill Road"}, ROAD + UP)])
        base = {**HERE, "ground": {"map": MAP}}
        no = lambda text, r, key="routes", b=base: self.assertRaisesRegex(ops.OpError, text, plan, {**b, key: [{"id": "mill", "survey": {"file": "one.geojson"}, **r}]})
        no("leave out from", {"from": [0, 0]})
        no("leave out points", {"points": [[0, 0], [5, 5]]}, "streams")
        no("needs ground.map", {}, b={**HERE})
        world({**base, "routes": [{"id": "mill", "survey": {"file": "one.geojson"}, "width": 3}]})
        for r in ({"to": [0, 0]}, {"shift": [3, 0]}):
            with self.assertRaisesRegex(ops.OpError, "survey"):
                plan({"routes": [{"id": "mill", **r}]})
        with self.assertRaisesRegex(ops.OpError, "mill"):
            plan({"ground": {"map": None}})
        world({"routes": [{"id": "mill", "survey": None, "to": [0, 100]}]})
        self.assertLess(math.dist(way("routes", "mill")[-1], [0, 100]), 0.1)
        self.assertNotIn("survey", row("routes", "mill"))

    def test_the_description_can_be_given_back_as_it_was_told(self):
        lines("one.geojson", [({"name": "Mill Road"}, ROAD + UP)])
        world({**HERE, "ground": {"map": MAP}, "routes": [{"id": "mill", "survey": {"file": "one.geojson"}, "width": 3}]})
        was, said = way("routes", "mill"), told()["description"]
        self.assertEqual(said["routes"][0]["survey"], {"file": "one.geojson"})
        call("reset_scene")
        world({k: v for k, v in said.items() if v is not None})
        np.testing.assert_array_equal(way("routes", "mill"), was)

    def test_the_system_of_a_file_is_kept_to_or_asked_for(self):
        base = {**HERE, "ground": {"map": MAP}}
        r = lambda f, **k: {**base, "routes": [{"id": "mill", "survey": {"file": f, **k}, "width": 3}]}
        lines("old.geojson", [({}, ROAD + UP)], crs="urn:ogc:def:crs:EPSG::32632", degrees=False)
        world(r("old.geojson"))
        self.assertLess(away(way("routes", "mill"), ROAD).max(), 1)
        lines("mute.geojson", [({}, ROAD + UP)], degrees=False)
        with self.assertRaisesRegex(ops.OpError, "not degrees.*crs"):
            plan(r("mute.geojson"))
        world(r("mute.geojson", crs="EPSG:32632"))
        self.assertLess(away(way("routes", "mill"), ROAD).max(), 1)

    def test_a_broken_file_is_refused_in_words(self):
        no = lambda f, text: self.assertRaisesRegex(ops.OpError, text, plan, {**HERE, "ground": {"map": MAP}, "routes": [{"id": "mill", "survey": {"file": f}}]})
        for name, body, text in (("a.geojson", "{", "not GeoJSON"), ("b.geojson", "[" * 200000, "not GeoJSON"), ("c.geojson", '{"type": "Point", "coordinates": [1, 2]}', "no lines"),
                                 ("d.geojson", '{"type": "LineString", "coordinates": [[1, "x"], [2, 3]]}', "not GeoJSON"), ("e.geojson", '{"type": "LineString", "coordinates": [[1, NaN], [2, 3]]}', "not GeoJSON")):
            (WS / name).write_text(body)
            no(name, text)
        no("../x.geojson", "workspace")
        no("a.txt", "must end with")


def scan(name="Drone", lift=0.5, side=60, corner=(30, 20)):
    """A scanned piece of the same land, 60 m wide, as its own mesh: its points count from a corner given on the map."""
    t = np.linspace(0, side, 41)
    x, y = (q.ravel() for q in np.meshgrid(t, t))
    co = np.column_stack([x, y, hill(x + UP[0] + corner[0], y + UP[1] + corner[1]) + lift - 1500])
    i = (np.arange(40)[:, None] * 41 + np.arange(40)).ravel()
    me = bpy.data.meshes.new(name)
    me.from_pydata(co.tolist(), [], np.column_stack([i, i + 1, i + 42, i + 41]).tolist())
    o = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(o)
    bpy.context.view_layer.update()
    return o


def points_of(o):
    bpy.context.view_layer.update()
    m, co = np.array(o.matrix_world), np.empty(len(o.data.vertices) * 3)
    o.data.vertices.foreach_get("co", co)
    return co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]


AT = {"id": "drone", "object": "Drone", "map": [396030, 5092020], "height": 1500}


class Scans(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        survey()

    def setUp(self):
        call("reset_scene")

    def test_a_scan_lies_at_its_place_on_the_map_and_stays_what_it_was(self):
        o = scan()
        was = [v.co[:] for v in o.data.vertices]
        c, s = math.cos(0.4), math.sin(0.4)
        there = lambda p: np.asarray(p) @ np.array([[c, s], [-s, c]]) + UP + [50, -20]
        pts = [{"here": p, "map": there(p).tolist()} for p in ([-100, -80], [120, -60], [10, 130])]
        world({**HERE, "ground": {"map": {"file": "alp.tif", "control": pts}}, "scans": [AT]})
        got, m = points_of(o), told()["map"]
        e = there(got[:, :2])
        self.assertLess(np.abs(e.min(0) - UP - [30, 20]).max(), 0.02)
        self.assertLess(np.abs(got[:, 2] + m["zero"] - 0.5 - hill(*e.T)).max(), 0.02)
        self.assertEqual([v.co[:] for v in o.data.vertices], was)
        r = row("scans", "drone")
        self.assertAlmostEqual(r["ground_above_scan_m"]["middle"], -0.5, 1)
        self.assertLess(r["ground_above_scan_m"]["nine_in_ten_within"], 0.7)

    def test_nothing_of_the_world_takes_a_scan_for_something_to_go_round(self):
        lines("one.geojson", [({"name": "Mill Road"}, ROAD + UP)])
        base = {**HERE, "ground": {"map": MAP}, "routes": [{"id": "mill", "from": [20, 0], "to": [110, 100], "width": 3, "grade": 0.6}, {"id": "lane", "survey": {"file": "one.geojson"}, "width": 3}],
                "layers": [{"id": "grass", "kind": "bush", "density": 0.02}]}
        world(base)
        want, land = way("routes", "mill"), ground()
        many = lambda: next(r for r in told()["parts"] if r["id"] == "grass").get("count")
        n = many()
        call("reset_scene")
        scan(lift=1.5)
        got = world({**base, "scans": [AT]})
        np.testing.assert_array_equal(way("routes", "mill"), want)
        np.testing.assert_array_equal(ground(), land)
        self.assertEqual(many(), n)
        self.assertEqual([q for q in got["notes"] if "Drone" in q and "is laid at" not in q], [])
        self.assertEqual(plan({"hills": [{"id": "h", "at": [60, 50], "radius": 40, "height": 6}]})["conflicts"], [])

    def test_a_scan_moved_by_hand_stays_until_it_is_asked_for_again(self):
        o = scan()
        o.location = (7, 8, 9)
        bpy.context.view_layer.update()
        world({**HERE, "ground": {"map": MAP}})
        world({"scans": [AT]})
        put = points_of(o)
        o.location.z += 2
        got = world({"hills": [{"id": "h", "at": [0, 0], "radius": 20, "height": 1}]})
        np.testing.assert_allclose(points_of(o), put + [0, 0, 2], atol=1e-4)
        self.assertTrue(row("scans", "drone")["moved_by_hand"])
        world({"scans": [{"id": "drone", "height": 1501}]})
        np.testing.assert_allclose(points_of(o), put + [0, 0, 1], atol=1e-3)

    def test_undo_and_taking_it_off_give_it_back_as_it_was(self):
        o = scan()
        o.location = (7, 8, 9)
        bpy.context.view_layer.update()
        first = np.array(o.matrix_world)
        world({**HERE, "ground": {"map": MAP}})
        world({"scans": [AT]})
        put = np.array(o.matrix_world)
        call("world_apply", world="Alp", undo=True, plan=call("world_plan", world="Alp", undo=True)["plan"])
        bpy.context.view_layer.update()
        np.testing.assert_allclose(np.array(o.matrix_world), first, atol=1e-6)
        self.assertEqual([k for k in o.keys() if k.startswith("bgmcp")], [])
        call("world_apply", world="Alp", redo=True, plan=call("world_plan", world="Alp", redo=True)["plan"])
        bpy.context.view_layer.update()
        np.testing.assert_allclose(np.array(o.matrix_world), put, atol=1e-6)
        o.name = "Renamed"
        world({"scans": [{"id": "drone", "remove": True}]})
        bpy.context.view_layer.update()
        np.testing.assert_allclose(np.array(o.matrix_world), first, atol=1e-6)

    def test_a_cloud_of_points_is_compared_too(self):
        o = scan()
        bpy.context.view_layer.objects.active = o
        o.select_set(True)
        bpy.ops.object.convert(target="POINTCLOUD")
        o = bpy.context.view_layer.objects.active
        self.assertEqual(o.type, "POINTCLOUD")
        world({**HERE, "ground": {"map": MAP}, "scans": [{**AT, "object": o.name}]})
        self.assertAlmostEqual(row("scans", "drone")["ground_above_scan_m"]["middle"], -0.5, 1)

    def test_a_small_move_far_from_the_middle_is_seen(self):
        o = scan()
        world({**HERE, "ground": {"map": MAP}, "scans": [{**AT, "map": [396030 + 12000, 5092020]}]})
        o.location.x += 0.05
        bpy.context.view_layer.update()
        self.assertTrue(row("scans", "drone")["moved_by_hand"])
        x = o.location.x
        world({"scans": [{"id": "drone", "remove": True}]})
        self.assertEqual(o.location.x, x)

    def test_a_scan_and_its_copy_are_not_mixed_up(self):
        o = scan()
        world({**HERE, "ground": {"map": MAP}, "scans": [AT]})
        q, z = o.copy(), o.copy()
        for k, c in enumerate((q, z)):
            bpy.context.scene.collection.objects.link(c)
            c.location.x += 80 * (k + 1)
        o.name, q.name, z.name = "Old", "Alpha", "Zulu"
        bpy.context.view_layer.update()
        self.assertEqual(row("scans", "drone")["object"], "Old")
        bpy.data.objects.remove(o)  # now only copies are left
        self.assertEqual(sorted(row("scans", "drone")["which"]), ["Alpha", "Zulu"])
        with self.assertRaisesRegex(ops.OpError, "Alpha and Zulu"):
            plan({"scans": [{"id": "drone", "height": 1501}]})
        was = points_of(q)
        world({"scans": [{"id": "drone", "object": "Zulu", "height": 1501}]})
        np.testing.assert_array_equal(points_of(q), was)
        self.assertEqual(row("scans", "drone")["object"], "Zulu")

    def test_a_copy_that_took_the_name_of_the_scan_is_still_the_copy(self):
        o = scan()
        world({**HERE, "ground": {"map": MAP}, "scans": [AT]})
        q = o.copy()
        bpy.context.scene.collection.objects.link(q)
        q.location.x += 80
        o.name = "Zulu"
        q.name = "Drone"
        bpy.context.view_layer.update()
        self.assertEqual(q.name, "Drone")
        self.assertEqual(row("scans", "drone")["object"], "Zulu")
        path = str(Path(ops.WORKSPACE) / "swapped.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        o, q = bpy.data.objects["Zulu"], bpy.data.objects["Drone"]
        was = points_of(q)
        high = points_of(o)[:, 2]
        world({"scans": [{"id": "drone", "height": 1501}]})
        np.testing.assert_array_equal(points_of(q), was)
        np.testing.assert_allclose(points_of(o)[:, 2] - high, 1501 - AT["height"], atol=1e-3)
        self.assertIn("Drone is a copy of it", " ".join(plan({"scans": [{"id": "drone", "object": "Drone"}]})["notes"]))
        q.name = "Alpha"
        world({"scans": [{"id": "drone", "object": "Alpha"}]})  # the artist wants the copy to be the scan now
        self.assertEqual(row("scans", "drone")["object"], "Alpha")

    def test_undo_brings_the_first_scan_back_whatever_it_is_called_now(self):
        o = scan()
        world({**HERE, "ground": {"map": MAP}, "scans": [AT]})
        q = o.copy()
        bpy.context.scene.collection.objects.link(q)
        q.name, o.name = "Alpha", "Zulu"
        o.location.x += 3  # by hand
        bpy.context.view_layer.update()
        here, there = points_of(o), points_of(q)
        for back in ({"undo": True}, {"back_to": None}):
            seen = told()["revision"]
            world({"scans": [{"id": "drone", "object": "Alpha", "height": 1510}]})
            self.assertEqual(row("scans", "drone")["object"], "Alpha")
            world({"hills": [{"id": "h", "at": [-100, 0], "radius": 20, "height": 1}]})
            if "undo" in back:
                step(undo=True)
                step(undo=True)
            else:
                step(back_to=seen)
            self.assertEqual(row("scans", "drone")["object"], "Zulu")
            self.assertTrue(row("scans", "drone")["moved_by_hand"])
            np.testing.assert_allclose(points_of(o), here, atol=1e-4)
            np.testing.assert_allclose(points_of(q), there, atol=1e-4)
        world({"scans": [{"id": "drone", "remove": True}]})
        q.name = "Drone"
        step(undo=True)
        self.assertEqual(row("scans", "drone")["object"], "Zulu")
        np.testing.assert_allclose(points_of(o), here, atol=1e-4)

    def test_undo_of_a_new_name_for_the_same_scan(self):
        o = scan()
        world({**HERE, "ground": {"map": MAP}, "scans": [AT]})
        o.name = "Zulu"
        was = points_of(o)
        world({"scans": [{"id": "drone", "object": "Zulu"}]})
        step(undo=True)
        self.assertEqual(row("scans", "drone")["object"], "Zulu")
        np.testing.assert_array_equal(points_of(o), was)

    def test_a_scan_the_artist_threw_away_does_not_stay_in_the_file(self):
        o = scan()
        world({**HERE, "ground": {"map": MAP}, "scans": [AT]})
        q = scan("Second")
        world({"scans": [{"id": "drone", "object": "Second"}]})  # undo knows the first one now
        for x in (o, q):
            for c in list(x.users_collection):
                c.objects.unlink(x)
        path = str(Path(ops.WORKSPACE) / "thrown.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        self.assertEqual([x.name for x in bpy.data.objects if x.name in ("Drone", "Second")], [])
        self.assertTrue(row("scans", "drone")["gone"])

    def test_a_world_from_a_newer_version_does_not_stop_another_one(self):
        scan()
        world({**HERE, "ground": {"map": MAP}, "scans": [AT]})
        c = bpy.data.collections.new("Aaa")
        bpy.context.scene.collection.children.link(c)
        book = json.loads(next(k for k in bpy.data.collections if k.get(E.BOOK))[E.BOOK])
        book["id"], book["spec"]["moons"] = "new", [{"id": "m"}]
        c[E.BOOK] = json.dumps(book)
        self.assertEqual(row("scans", "drone")["object"], "Drone")

    def test_two_worlds_do_not_share_a_scan(self):
        scan()
        world({**HERE, "ground": {"map": MAP}, "scans": [AT]})
        with self.assertRaisesRegex(ops.OpError, "Alp"):
            call("world_plan", world="Other", change={**HERE, "ground": {"map": MAP}, "scans": [AT]})

    def test_a_plan_is_for_the_scan_that_was_seen(self):
        scan()
        world({**HERE, "ground": {"map": MAP}})
        ask = {"scans": [AT]}
        seen = plan(ask)["plan"]
        bpy.data.objects.remove(bpy.data.objects["Drone"])
        scan(lift=5)
        with self.assertRaisesRegex(ops.OpError, "plan"):
            world(ask, plan=seen)

    def test_wrong_scans_are_refused_in_words(self):
        o = scan()
        no = lambda text, r, b={"ground": {"map": MAP}}: self.assertRaisesRegex(ops.OpError, text, plan, {**HERE, **b, "scans": [{**AT, **r}]})
        no("no object", {"object": "Nothing"})
        no("ground.map", {}, {})
        no("needs map", {"map": None})
        no("scale", {"scale": 0})
        o.parent = bpy.data.objects.new("Boss", None)
        no("child of Boss", {})
        o.parent = None
        world({**HERE, "ground": {"map": MAP}})
        with self.assertRaisesRegex(ops.OpError, "part of the world"):
            plan({"scans": [{**AT, "object": E.entity("Alp", "ground").name}]})
        world({"scans": [AT]})
        with self.assertRaisesRegex(ops.OpError, "scan"):
            plan({"ground": {"map": None}})
        bpy.data.objects.remove(o)
        self.assertTrue(row("scans", "drone")["gone"])
        world({"hills": [{"id": "h", "at": [0, 0], "radius": 20, "height": 1}]})


if __name__ == "__main__":
    unittest.main(argv=["maps", *(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])], verbosity=1)
