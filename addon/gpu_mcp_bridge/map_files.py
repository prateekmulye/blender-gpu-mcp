"""Reading maps: elevation as GeoTIFF, ESRI ASCII grid or shuttle tile (.hgt), and lines as GeoJSON.

Each reader says what the file itself says and nothing more. What it leaves open, such as what heights are measured
from, stays None, for the artist to be asked."""

import json
import math
import os
import re
import struct
import warnings

import numpy as np

MOST = 256 * 1024 * 1024  # bytes of a text grid
AT_ONCE = 1024 * 1024 * 1024  # bytes of heights unpacked at one time
FOOT, US_FOOT = 0.3048, 1200 / 3937
UNITS = {9001: 1.0, 9002: FOOT, 9003: US_FOOT}
WORDS = {"m": 1.0, "metre": 1.0, "metres": 1.0, "meter": 1.0, "meters": 1.0, "ft": FOOT, "us_ft": US_FOOT}
DATUMS = {5773: "EGM96 height", 3855: "EGM2008 height", 5703: "NAVD88 height", 5714: "mean sea level", 5701: "ODN height", 5783: "DHHN92 height", 7837: "DHHN2016 height",
          5720: "NGF-IGN69 height", 5728: "LN02 height", 5729: "LHN95 height", 5621: "EVRF2007 height", 5730: "EVRF2000 height", 5709: "NAP height", 5710: "Ostend height", 5711: "AHD height", 7839: "NZVD2016 height", 6360: "NAVD88 height (US feet)", 5702: "NGVD29 height (US feet)", 8228: "NAVD88 height (feet)"}
IN_FEET = {6360: US_FOOT, 5702: US_FOOT, 8228: FOOT}


def look(path):
    """What a map says of itself: size, place of its first post, step, system, unit, zero of its heights, gaps, credit."""
    ext = os.path.splitext(path)[1].lower()
    try:
        i = {".tif": _tiff, ".tiff": _tiff, ".asc": _ascii, ".hgt": _shuttle}[ext](path)
    except (struct.error, LookupError, TypeError, ArithmeticError):
        raise ValueError("it is broken: what it says of itself cannot be read") from None
    if not (i["w"] >= 2 and i["h"] >= 2):
        raise ValueError("it has fewer than 2 by 2 heights")
    return {"path": path, "kind": ext, **i}


# ---------------------------------------------------------------- GeoTIFF

SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8, 13: 4, 16: 8, 17: 8, 18: 8}
LETTERS = {1: "B", 3: "H", 4: "I", 6: "b", 8: "h", 9: "i", 11: "f", 12: "d", 13: "I", 16: "Q", 17: "q", 18: "Q"}
WANTED = {256, 257, 258, 277, 339, 33550, 33922, 34264, 34735, 34736, 34737, 42113, 33432, 270}


def _tags(path):
    with open(path, "rb") as f:
        head = f.read(16)
        end = {b"II": "<", b"MM": ">"}.get(head[:2])
        if not end or len(head) < 8:
            raise ValueError("it is not a TIFF")
        big = struct.unpack(end + "H", head[2:4])[0] == 43
        at = struct.unpack(end + "Q", head[8:16])[0] if big else struct.unpack(end + "I", head[4:8])[0]
        size = os.path.getsize(path)
        if not 8 <= at < size:
            raise ValueError("it is broken: its first page lies outside it")
        f.seek(at)
        n = struct.unpack(end + ("Q" if big else "H"), f.read(8 if big else 2))[0]
        if n > 4096:
            raise ValueError("it is broken: too many tags")
        long, room = (20, 8) if big else (12, 4)
        rows, out = f.read(n * long), {}
        if len(rows) != n * long:
            raise ValueError("it ends in the middle of its tags")
        for k in range(n):
            row = rows[k * long:(k + 1) * long]
            tag, kind = struct.unpack(end + "HH", row[:4])
            if tag not in WANTED or kind not in SIZES:
                continue
            count = struct.unpack(end + ("Q" if big else "I"), row[4:4 + room])[0]
            bytes_ = count * SIZES[kind]
            if bytes_ > 1_000_000:
                continue
            if bytes_ <= room:
                raw = row[4 + room:4 + room + bytes_]
            else:
                f.seek(struct.unpack(end + ("Q" if big else "I"), row[4 + room:])[0])
                raw = f.read(bytes_)
            if len(raw) != bytes_:
                raise ValueError("it ends in the middle of its tags")
            out[tag] = raw.split(b"\0")[0].decode("utf-8", "replace").strip() if kind == 2 else struct.unpack(end + LETTERS[kind] * count, raw) if kind in LETTERS else None
    return out


def _tiff(path):
    t = _tags(path)
    try:
        w, h = t[256][0], t[257][0]
    except KeyError:
        raise ValueError("it is broken: it has no size") from None
    if (t.get(277) or (1,))[0] != 1:
        raise ValueError("it has several channels, so it is a picture; a map of heights has one")
    keys, d = {}, t.get(34735) or ()
    for k in range(4, len(d) - 3, 4):
        tag, where, _n, v = d[k:k + 4]
        keys[tag] = v if where == 0 else None
    if t.get(34264):
        m = t[34264]
        if len(m) < 8 or abs(m[1]) > 1e-9 * abs(m[0]) or abs(m[4]) > 1e-9 * abs(m[5]):
            raise ValueError("its rows are turned against north; save it with north up first")
        dx, dy, x0, y0 = m[0], m[5], m[3], m[7]
    elif t.get(33550) and t.get(33922):
        s, p = t[33550], t[33922]
        dx, dy = s[0], -s[1]
        x0, y0 = p[3] - p[0] * dx, p[4] - p[1] * dy
    else:
        dx = 0
    if not dx or not dy or not all(map(math.isfinite, (dx, dy, x0, y0))):
        raise ValueError("it does not say where on earth it lies, so it is a plain picture. terrain_new takes one as heights")
    if keys.get(1025) != 2:  # a cell is an area: its height belongs to its middle
        x0, y0 = x0 + dx / 2, y0 + dy / 2
    code = keys.get(3072) if keys.get(1024) == 1 else keys.get(2048)
    zero = keys.get(4096)
    zero = None if zero in (None, 0, 32767) else zero
    up = UNITS.get(keys.get(4099)) or IN_FEET.get(zero) or (1.0 if zero in DATUMS else None)
    gone = t.get(42113)
    try:
        gone = None if gone in (None, "") else float(gone)
    except ValueError:
        gone = None
    return {"w": w, "h": h, "x0": x0, "y0": y0, "dx": dx, "dy": dy, "crs": f"EPSG:{code}" if code not in (None, 0, 32767) else None, "long": UNITS.get(keys.get(3076)),
            "datum": f"{DATUMS.get(zero, 'vertical system')} (EPSG:{zero})" if zero else None, "unit": up, "nodata": gone, "credit": t.get(33432) or None}


def _tiff_heights(i, j0, j1, i0, i1):
    from .ops_interchange import _bundled
    f = _bundled("OpenImageIO").ImageInput.open(i["path"])
    if not f:
        raise ValueError("its heights cannot be read")
    try:
        s = f.spec()
        if (s.height, s.width) != (i["h"], i["w"]):
            raise ValueError("it is broken: it gives two sizes")
        rows = s.getattribute("tiff:RowsPerStrip") or 1  # a strip is unpacked whole
        wide, high = (i1 - i0 + 2 * s.tile_width, j1 - j0 + 2 * s.tile_height) if s.tile_width else (s.width, max(j1 - j0, min(rows, s.height)))
        if wide * high * s.format.size() > AT_ONCE:
            raise ValueError(f"it is so large that more than {AT_ONCE / 2**30:.0f} GB would be needed at once. Cut out the part that is needed, or save it as a GeoTIFF in tiles")
        if s.tile_width:
            a, b = j0 // s.tile_height * s.tile_height, min(-(-j1 // s.tile_height) * s.tile_height, s.height)
            c, d = i0 // s.tile_width * s.tile_width, min(-(-i1 // s.tile_width) * s.tile_width, s.width)
            z = f.read_tiles(0, 0, c, d, a, b, 0, 1, 0, 1, s.format)
        else:
            a, b, c, d = j0, j1, 0, s.width
            z = f.read_scanlines(0, 0, a, b, 0, 0, 1, s.format)
        if z is None:
            raise ValueError(f"its heights cannot be read: {f.geterror()[:160]}")
        return np.asarray(z).reshape(b - a, d - c)[j0 - a:j1 - a, i0 - c:i1 - c]
    finally:
        f.close()


# ---------------------------------------------------------------- text grids and shuttle tiles

def _ascii(path):
    if os.path.getsize(path) > MOST:
        raise ValueError(f"it is larger than {MOST // 2**20} MB; save it as GeoTIFF")
    head, at = {}, 0
    with open(path, "rb") as f:
        while True:
            at = f.tell()
            q = f.readline(4096).split()
            if len(q) != 2 or not q[0][:1].isalpha():
                break
            head[q[0].decode("ascii", "replace").lower()] = q[1]
    try:
        head = {k: float(v) for k, v in head.items()}
        w, h, step = int(head["ncols"]), int(head["nrows"]), head["cellsize"]
        x0 = head["xllcenter"] if "xllcenter" in head else head["xllcorner"] + step / 2
        y0 = head["yllcenter"] if "yllcenter" in head else head["yllcorner"] + step / 2
        if not (all(map(math.isfinite, (x0, y0, step))) and step > 0):
            raise ValueError
    except (KeyError, ValueError, OverflowError):
        raise ValueError("its first lines must give ncols, nrows, xllcorner, yllcorner and cellsize") from None
    crs, long = _prj(os.path.splitext(path)[0] + ".prj")
    return {"w": w, "h": h, "x0": x0, "y0": y0 + (h - 1) * step, "dx": step, "dy": -step, "crs": crs, "long": long, "datum": None, "unit": None, "nodata": head.get("nodata_value", -9999.0), "credit": None, "skip": at}


def _prj(path):
    """The system a .prj beside the grid names, by its number or by the names ESRI writes."""
    if not os.path.isfile(path) or os.path.getsize(path) > 100_000:
        return None, None
    with open(path, encoding="utf-8", errors="replace") as f:
        t = f.read()
    code = re.findall(r'(?:AUTHORITY|ID)\["EPSG",\s*"?(\d+)"?\]\s*\]\s*$', t.strip())
    if code:
        return f"EPSG:{code[-1]}", None
    name = re.match(r'\s*\w+\["([^"]+)"', t)
    name = name.group(1).lower().replace(" ", "_") if name else ""
    zone = re.search(r"utm_zone_(\d+)([ns])", name)
    if zone:
        for word, north, south, a, b in (("wgs", 32600, 32700, 1, 60), ("etrs", 25800, None, 28, 38), ("nad_1983", 26900, None, 1, 23), ("nad83", 26900, None, 1, 23)):
            base = north if zone.group(2) == "n" else south
            if word in name and base and a <= int(zone.group(1)) <= b:
                return f"EPSG:{base + int(zone.group(1))}", None
    for word, n in (("web_mercator", 3857), ("pseudo-mercator", 3857), ("gcs_wgs_1984", 4326), ("wgs_84", 4326), ("gcs_etrs_1989", 4258), ("gcs_north_american_1983", 4269)):
        if name.startswith(word) or word in name and n == 3857:
            return f"EPSG:{n}", None
    return None, None


def _ascii_heights(i, j0, j1, i0, i1):
    if "all" not in i:  # read once, also when it is taken in pieces
        with open(i["path"], "rb") as f, warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            f.seek(i["skip"])
            try:
                z = np.fromfile(f, np.float64, sep=" ")
                whole = not f.read(4096).strip()
            except ValueError:  # newer numpy stops at a word, older numpy gives what came before it
                z, whole = None, False
        if not whole:
            raise ValueError("something among its heights is not a number")
        if len(z) != i["w"] * i["h"]:
            raise ValueError(f"it has {len(z)} heights instead of {i['w']} by {i['h']}")
        i["all"] = z.reshape(i["h"], i["w"])
    return i["all"][j0:j1, i0:i1]


def _shuttle(path):
    m = re.match(r"([ns])(\d{2})([ew])(\d{3})", os.path.basename(path).lower())
    n = math.isqrt(os.path.getsize(path) // 2)
    if not m or n * n * 2 != os.path.getsize(path) or n < 2:
        raise ValueError("a shuttle tile is named after its corner, such as N45E007.hgt, and is square")
    lat, lon = int(m.group(2)) * (1 if m.group(1) == "n" else -1), int(m.group(4)) * (1 if m.group(3) == "e" else -1)
    return {"w": n, "h": n, "x0": float(lon), "y0": lat + 1.0, "dx": 1 / (n - 1), "dy": -1 / (n - 1), "crs": "EPSG:4326", "long": None, "datum": "EGM96 height (EPSG:5773)", "unit": 1.0, "nodata": -32768.0, "credit": None}


def _shuttle_heights(i, j0, j1, i0, i1):
    return np.memmap(i["path"], ">i2", "r", shape=(i["h"], i["w"]))[j0:j1, i0:i1]


def read(i, j0, j1, i0, i1):
    """The heights of some rows and columns as the file has them, with nan where it has none."""
    raw = {".asc": _ascii_heights, ".hgt": _shuttle_heights}.get(i["kind"], _tiff_heights)(i, j0, j1, i0, i1)
    z = np.array(raw, np.float64)
    if i["nodata"] is not None:
        z[np.isclose(z, i["nodata"], rtol=1e-6, atol=0) if abs(i["nodata"]) > 1e30 else z == i["nodata"]] = np.nan
    z[~np.isfinite(z) | (np.abs(z) > 1e5)] = np.nan  # no place on earth
    return z


# ---------------------------------------------------------------- lines: GeoJSON

BIGGEST = 64 * 1024 * 1024
POINTS = 5000  # points kept of one line


def _system_of(top):
    """The system a file names in the way that was usual before 2016. Without one, GeoJSON is longitude and latitude in WGS 84."""
    crs = top.get("crs")
    if crs is None:
        return None
    try:
        name = str(crs["properties"]["name"]).upper()
    except (TypeError, KeyError):
        raise ValueError("it names its coordinate system in a way that is not known here; give crs") from None
    if name.endswith("CRS84"):
        return "EPSG:4326"
    if "EPSG" in name and name.split(":")[-1].isdigit():
        return "EPSG:" + name.split(":")[-1]
    raise ValueError(f"it is in {name[:80]}, which is not known here; give crs")


def _strands(g):
    if not isinstance(g, dict):
        return []
    if g.get("type") == "LineString":
        return [g.get("coordinates")]
    if g.get("type") == "MultiLineString":
        return list(g.get("coordinates") or [])
    if g.get("type") == "GeometryCollection":
        return [q for x in g.get("geometries") or [] if isinstance(x, dict) and x.get("type") != "GeometryCollection" for q in _strands(x)]
    return []


def _joined(rows):
    """Lines that meet end to end made into one, the longest of what is left first."""
    rows = [np.array(q) for q in rows]
    k = 0
    while k < len(rows):
        near = 1e-9 * max(1.0, float(np.abs(rows[k]).max()))
        for j in range(k + 1, len(rows)):
            a, b = rows[k], rows[j]
            for p, q in ((a, b), (a, b[::-1]), (b, a), (b[::-1], a)):  # the first keeps its direction
                if np.abs(p[-1] - q[0]).max() <= near:
                    rows[k] = np.vstack([p, q[1:]])
                    break
            else:
                continue
            rows.pop(j)
            break
        else:
            k += 1
    return sorted(rows, key=lambda p: -float(np.hypot(*np.diff(p, axis=0).T).sum()))


def line(path, feature=None):
    """One line of a GeoJSON file: {"line", "crs" or None, "name", "pieces"}. feature is its name or id, or its number among the lines, from 1."""
    if os.path.getsize(path) > BIGGEST:
        raise ValueError("it is larger than 64 MB; save only the lines that are needed")
    bad = "it is not GeoJSON with lines that can be read"
    try:
        with open(path, encoding="utf-8-sig") as f:
            top = json.load(f)
        if not isinstance(top, dict):
            raise ValueError
        feats = top["features"] if top.get("type") == "FeatureCollection" else [top] if top.get("type") == "Feature" else [{"geometry": top}]
        rows = []
        for q in feats:
            got = [np.array([[float(v) for v in p[:2]] for p in s]) for s in _strands(q.get("geometry"))]
            if any(s.ndim != 2 or s.shape[1] != 2 or not np.isfinite(s).all() for s in got):
                raise ValueError
            got = [s for s in got if len(s) > 1 and np.ptp(s, axis=0).any()]
            if got:
                names = [str(v) for v in ((q.get("properties") or {}).get("name"), q.get("id"), (q.get("properties") or {}).get("id")) if v not in (None, "")]
                rows.append((names, got))
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError, UnicodeDecodeError):
        raise ValueError(bad) from None
    if not rows:
        raise ValueError("there are no lines in it")
    named = list(dict.fromkeys(names[0][:63] for names, _g in rows if names))
    have = ", ".join(named[:12]) + (" and more" if len(named) > 12 else "") if named else "lines without names"
    if isinstance(feature, int):
        if feature > len(rows):
            raise ValueError(f"it has {len(rows)} lines, so there is no number {feature}")
        rows = [rows[feature - 1]]
    elif feature is not None:
        rows = [q for q in rows if feature in q[0]]
        if not rows:
            raise ValueError(f"it has no line named {feature!r}; it has: {have}")
    elif len({q[0][0] if q[0] else k for k, q in enumerate(rows)}) > 1:
        raise ValueError(f"it has {len(rows)} lines: {have}. Say which with feature, its name or its number from 1")
    whole = _joined([s for _n, got in rows for s in got])
    return {"line": whole[0], "crs": _system_of(top), "name": rows[0][0][0][:200] if rows[0][0] else None, "pieces": len(whole)}
