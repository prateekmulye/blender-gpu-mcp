"""An elevation map of a real place as the ground of an editable world.

The world keeps the heights it uses inside the .blend, so it stays editable without the map's file. What the file leaves
open, such as what its heights are measured from, is asked before anything is made."""

import json
import math
import os
import zlib

import bpy
import numpy as np

from . import editable_math as M
from . import map_files as F
from . import map_math as G
from . import ops
from .ops import OpError

EXTS = (".tif", ".tiff", ".asc", ".hgt")
POSTS = 4_200_000  # heights kept for one world; a finer map is averaged
KEY = "map "  # on a world's collection: the heights of a map
ASKED = {"file": None, "origin": None, "turn": 0.0, "control": None, "tolerance": 1.0, "crs": None, "map_unit": None, "heights_from": None, "unit": None, "zero": None, "credit": None}
OF_FILE = ("origin", "turn", "control", "crs", "map_unit", "heights_from", "unit", "zero", "credit")
_SEEN = {}


# ---------------------------------------------------------------- what is asked for

def _num(v, lo, hi, label):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not lo <= v <= hi:
        raise OpError(f"{label} must be a number from {lo:g} to {hi:g}")
    return float(v)


def _pair(v, most, label):
    if not isinstance(v, list) or len(v) != 2:
        raise OpError(f"{label} must be two numbers")
    return [_num(q, -most, most, label) for q in v]


def _asked(old, ask):
    label = "ground.map"
    if not isinstance(ask, dict) or set(ask) - set(ASKED):
        raise OpError(f"{label} does not take {', '.join(sorted(set(ask) - set(ASKED))) if isinstance(ask, dict) else 'this'}; it takes {', '.join(ASKED)}")
    out = {**ASKED, **(old or {})}
    if ask.get("file") not in (None, out["file"]):
        out.update({k: ASKED[k] for k in OF_FILE})  # those belonged to the other map
    if ask.get("control") is not None:
        out.update(origin=None, turn=0.0)
    elif ask.get("origin") is not None or ask.get("turn") is not None:
        out["control"] = None
    for k, v in ask.items():
        if v is None:
            out[k] = ASKED[k] if k != "file" else out[k]
        elif k in ("file", "crs", "heights_from", "credit"):
            if not isinstance(v, str) or not 1 <= len(v) <= (500 if k == "credit" else 200):
                raise OpError(f"{label}.{k} must be a short text")
            out[k] = v
        elif k in ("unit", "map_unit"):
            if v not in ("m", "ft", "us_ft"):
                raise OpError(f"{label}.{k} is the unit: m, ft or us_ft")
            out[k] = v
        elif k == "origin":
            out[k] = _pair(v, 1e8, f"{label}.origin")
        elif k == "turn":
            out[k] = _num(v, -360, 360, f"{label}.turn")
        elif k == "tolerance":
            out[k] = _num(v, 0.0001, 1000, f"{label}.tolerance")
        elif k == "zero":
            out[k] = _num(v, -12000, 9000, f"{label}.zero")
        else:
            if not isinstance(v, list) or not 3 <= len(v) <= 64 or not all(isinstance(q, dict) and set(q) == {"here", "map"} for q in v):
                raise OpError(f"{label}.control lists 3 to 64 known points, each with here ([x, y] in the world) and map ([east, north], or [longitude, latitude] on a map in degrees)")
            out[k] = [{"here": _pair(q["here"], 20000, f"{label}.control.here"), "map": _pair(q["map"], 1e8, f"{label}.control.map")} for q in v]
    if out["control"] and (ask.get("origin") is not None or ask.get("turn") is not None):
        raise OpError(f"{label}: control says where the map lies, so leave out origin and turn")
    if not out["file"]:
        raise OpError(f"{label} needs a file")
    return out


def settle(s, old, ask):
    """Lay the ground's map under the world: read what is needed of its file, or keep what is there."""
    was = s["ground"].get("map")
    if "map" in ask and ask["map"] is None:
        s["ground"].pop("map", None)
        return
    if was is None and "map" not in ask:
        return
    if not s["size"]:
        raise OpError("ground.map needs a size: the side of the square of land to take from the map")
    if s["ground"].get("erosion"):
        raise OpError("erosion is for land that is made up; the map has its own valleys. Leave one of them out")
    given = ask.get("map") or {}
    asked = _asked(was and was["asked"], given)
    if was and "file" not in given and asked == was["asked"] and _covers(was, s):
        if _measure(was, s)[2].all():
            raise OpError(f"{asked['file']} has no heights there: nothing of it lies under the ground. Give another center")
        return
    if not was and "relief" not in ask:
        s["ground"]["relief"] = 0.0
    try:
        s["ground"]["map"] = _laid(s, asked, was if was and was["asked"]["file"] == asked["file"] else None, "file" in given)
    except ValueError as e:
        raise OpError(f"{asked['file']}: {e}") from None


def _edge(s):
    """Places all along the rim of the ground."""
    t = np.linspace(-0.5, 0.5, 33) * s["size"]
    h = s["size"] / 2
    x, y = np.concatenate([t, t, t * 0 - h, t * 0 + h]), np.concatenate([t * 0 - h, t * 0 + h, t, t])
    return x + s["center"][0], y + s["center"][1]


def _covers(m, s):
    """Whether what is kept of a map holds all the file has for this ground."""
    u, v = G.cells(m, *_edge(s))
    w, h = m["shape"][1], m["shape"][0]
    a, b, c, d = m["whole"]  # which sides of what is kept are sides of the file
    if not ((a or u.min() >= 1) and (b or u.max() <= w - 2) and (c or v.min() >= 1) and (d or v.max() <= h - 2)):
        return False
    if m["averaged"] == 1 or _shrink(np.ptp(u) * m["averaged"], np.ptp(v) * m["averaged"]) >= m["averaged"]:
        return True
    try:  # a smaller ground could show more of the file, if it is still there
        _file(m["asked"]["file"])
    except OpError:
        return True
    return False


def _shrink(wide, high):
    """How many heights of a file, in a row, become one for a ground that covers so many."""
    more = 2 * max(4, 0.06 * max(wide, high)) + 1
    return max(1, math.ceil(math.sqrt((wide + more) * (high + more) / POSTS)))


def _measure(m, s):
    """Places all over the ground, and which of them the map has no height for; the map keeps how much of it that is."""
    t = np.linspace(-0.5, 0.5, 257) * s["size"]
    x, y = (q.ravel() for q in np.meshgrid(t + s["center"][0], t + s["center"][1]))
    none = G.unmeasured(m, x, y)
    m["no_height"] = round(float(none.mean()), 6)
    return x, y, none


def _file(rel, label="ground.map.file", exts=EXTS):
    path = rel if os.path.isabs(rel) else os.path.join(ops.WORKSPACE, rel)
    return ops._path({label: path}, label, exts, must_exist=True)


def _sum(path):
    st = os.stat(path)
    key = (path, st.st_mtime_ns, st.st_size)
    if key not in _SEEN:
        import hashlib
        with open(path, "rb") as f:
            _SEEN[key] = hashlib.file_digest(f, "sha256").hexdigest()[:24]
    return _SEEN[key]


def _sum_map(path):
    """The sum of a map and of the .prj beside it, which says where it lies."""
    prj = os.path.splitext(path)[0] + ".prj"
    if not path.lower().endswith(".asc") or not os.path.isfile(prj):
        return _sum(path)
    return M.digest(_sum(path), _sum(_file(prj, "the .prj beside ground.map.file", (".prj",))))[:24]


def _laid(s, asked, was, named):
    try:
        path = _file(asked["file"])
    except OpError as e:
        if was is None or named:
            raise
        raise OpError(f"this needs more of the map than the world has kept, and {asked['file']} cannot be read: {e}. Put the file back, or stay within the land that is there") from None
    total = _sum_map(path)
    if was and not named and was["sum"] != total:
        raise OpError(f"{asked['file']} has changed since the world was made from it. Name ground.map.file again to take the new one, or put the old one back")
    key = M.digest("laid", total, asked, s["size"], s["resolution"], s["center"], was and [was["zero"], was["asked"]["zero"]])
    if key in _SEEN and _SEEN[key]["grid"] in G.KEPT:
        return json.loads(json.dumps(_SEEN[key]))
    i = F.look(path)
    if asked["crs"]:
        crs = f"EPSG:{G.system(asked['crs'])['code']}"
        if i["crs"] and crs != i["crs"]:
            raise OpError(f"{asked['file']} says that it is in {i['crs']}, not {crs}. Leave crs out, or correct the file")
    elif i["crs"]:
        crs = i["crs"]
    else:
        raise OpError(f"{asked['file']} does not say its coordinate system. Give crs, such as EPSG:32632; whoever made the map knows it")
    own = G.system(crs)
    if own["kind"] == "flat" and abs(i["dx"]) < 0.1 and abs(i["x0"]) <= 360 and abs(i["y0"]) <= 90:
        raise OpError(f"{asked['file']} is in degrees of {crs}, which is not known here. Save it in EPSG:4326 or in a UTM zone")
    long = 1.0 if own["kind"] != "flat" else F.WORDS[asked["map_unit"]] if asked["map_unit"] else i["long"] or 1.0
    m = {"asked": asked, "sum": total, "crs": crs, "long": long, "turn": asked["turn"], "at": [0.0, 0.0], "control": None}
    middle = [i["x0"] + (i["w"] - 1) / 2 * i["dx"], i["y0"] + (i["h"] - 1) / 2 * i["dy"]]
    first = asked["control"][0]["map"] if asked["control"] else asked["origin"] or middle
    if own["kind"] in ("degrees", "web"):
        lon, lat = (float(v[0]) for v in G.to_lonlat(own, [first[0]], [first[1]]))
        if not (abs(lon) <= 360 and abs(lat) <= 90):
            raise OpError(f"{asked['file']} is in degrees: give places as [longitude, latitude]")
        works = G.zone_at(own, lon, lat)
    else:
        works = own
    m["works_in"] = f"EPSG:{works['code']}"
    onto = lambda p: [float(v[0]) * long for v in G.between(own, works, [p[0]], [p[1]])]
    if asked["control"]:
        here = [q["here"] for q in asked["control"]]
        if np.linalg.svd(np.array(here) - np.mean(here, 0), compute_uv=False)[1] < 0.02 * max(math.dist(a, b) for a in here for b in here) or len({tuple(q) for q in here}) < 3:
            raise OpError("ground.map.control needs 3 points that do not lie on one line")
        fit = G.fit([onto(q["map"]) for q in asked["control"]], here)
        m.update(at=fit["at"], turn=fit["turn"], control=[round(v, 6) for v in fit["off"]], stretch=round(fit["stretch"], 8))
        k = int(np.argmax(fit["off"]))
        if fit["off"][k] > asked["tolerance"]:
            raise OpError(f"the known points do not fit the map within the tolerance of {asked['tolerance']:g} m: point {k + 1}, here {here[k]}, is {fit['off'][k]:.3f} m off, and the distances between the points are {fit['stretch']:.5f} times as long on the map. "
                          "Check that point and the units, or give a larger tolerance")
    else:
        at = onto(first)
        if not asked["origin"]:  # the middle of the map lies in the middle of the ground
            c, d = G._spin(m["turn"])
            x, y = s["center"]
            at = [round(at[0]) - (c * x - d * y), round(at[1]) - (d * x + c * y)]
        m["at"] = at
    m["metres"] = F.WORDS[asked["unit"]] if asked["unit"] else i["unit"] or 1.0
    m["open"] = [k for k, v in (("heights", i["datum"] or asked["heights_from"]), ("height_unit", i["unit"] or asked["unit"]), ("map_unit", own["kind"] != "flat" or i["long"] or asked["map_unit"])) if not v]
    m["datum"], m["credit"], m["zero"] = asked["heights_from"] or i["datum"], asked["credit"] or i["credit"], 0.0
    raw = _window(i, m, s)
    m["shape"], m["grid"] = list(raw.shape), M.digest(raw)
    G.keep(m["grid"], raw)
    x, y, none = _measure(m, s)
    if none.all():
        raise OpError(_beyond(i, m, s))
    if asked["zero"] is not None:
        m["zero"] = asked["zero"]
    elif was and was["asked"]["zero"] is None:
        m["zero"] = was["zero"]  # the world does not jump when it grows
    else:
        m["zero"] = float(math.floor(G.height(m, x[~none], y[~none]).min()))
    _SEEN[key] = m
    return json.loads(json.dumps(m))


def _beyond(i, m, s):
    a, b = [i["x0"], i["y0"]], [i["x0"] + (i["w"] - 1) * i["dx"], i["y0"] + (i["h"] - 1) * i["dy"]]
    e, n = (float(v[0]) for v in G.to_file(m, [s["center"][0]], [s["center"][1]]))
    return f"the map has no heights there: it does not reach the ground, whose middle lies at [{e:.6g}, {n:.7g}] on it. It goes from [{min(a[0], b[0]):.6g}, {min(a[1], b[1]):.7g}] to [{max(a[0], b[0]):.6g}, {max(a[1], b[1]):.7g}] in {m['crs']}. Give another origin"


def _window(i, m, s):
    """The part of a map that lies under the ground, and a little around it, as float32 with nan in its gaps."""
    m["cells"] = [i["x0"], i["y0"], i["dx"], i["dy"]]
    u, v = G.cells(m, *_edge(s))
    most = max(4, 0.06 * max(np.ptp(u), np.ptp(v)))
    a, b, c, d = (int(k) for k in (max(0, math.floor(u.min() - most)), min(i["w"], math.ceil(u.max() + most) + 1), max(0, math.floor(v.min() - most)), min(i["h"], math.ceil(v.max() + most) + 1)))
    if b - a < 2 or d - c < 2:
        raise OpError(_beyond(i, m, s))
    k = max(1, math.ceil(math.sqrt((b - a) * (d - c) / POSTS)))
    m["whole"] = [a == 0, b == i["w"], c == 0, d == i["h"]]
    b, d = a + (b - a) // k * k, c + (d - c) // k * k
    if k == 1:
        raw = F.read(i, c, d, a, b)
    else:
        rows, step = [], max(1, 512 // k) * k
        for j in range(c, d, step):
            z = F.read(i, j, min(j + step, d), a, b)
            z = z.reshape(len(z) // k, k, (b - a) // k, k)
            have = ~np.isnan(z)
            n = have.sum((1, 3))
            rows.append(np.where(n * 2 >= k * k, np.where(have, z, 0).sum((1, 3)) / np.maximum(n, 1), np.nan))
        raw = np.vstack(rows)
    off = (k - 1) / 2
    m["cells"] = [i["x0"] + (a + off) * i["dx"], i["y0"] + (c + off) * i["dy"], i["dx"] * k, i["dy"] * k]
    x, y = np.array([0.0, 1.0]) * m["cells"][2] + m["cells"][0], np.array([0.0, 1.0]) * m["cells"][3] + m["cells"][1]
    mid = (np.full(2, m["cells"][0] + m["cells"][2] * raw.shape[1] / 2), np.full(2, m["cells"][1] + m["cells"][3] * raw.shape[0] / 2))
    own, works = G.system(m["crs"]), G.system(m["works_in"])
    p, q = np.column_stack(G.between(own, works, x, mid[1])), np.column_stack(G.between(own, works, mid[0], y))
    m["posts"] = [round(math.dist(*p) * m["long"], 4), round(math.dist(*q) * m["long"], 4)]
    m["averaged"], m["side"] = k, max(m["posts"])
    raw = raw.astype(np.float32)
    raw[np.isnan(raw)] = np.nan  # one kind of nan, so the digest is that of the heights
    return raw


# ---------------------------------------------------------------- roads and streams from a map

LINES = {"routes": ("from", "to", "via"), "streams": ("points",)}  # what a survey takes the place of


def survey(v, label):
    """Read a surveyed line. What is needed of it is kept, so its file may go afterwards."""
    if not isinstance(v, dict) or set(v) - {"file", "feature", "crs"} or not isinstance(v.get("file"), str) or not 1 <= len(v["file"]) <= 200:
        raise OpError(f"{label}.survey takes file, a GeoJSON file, and if needed feature and crs")
    asked = {k: q for k, q in v.items() if q is not None}
    f = asked.get("feature")
    if f is not None and not (isinstance(f, str) and 1 <= len(f) <= 200 or isinstance(f, int) and not isinstance(f, bool) and 1 <= f <= 1_000_000):
        raise OpError(f"{label}.survey.feature is the name of a line in the file, or its number from 1")
    path = _file(asked["file"], f"{label}.survey.file", (".geojson", ".json"))
    key = M.digest("line", _sum(path), asked)
    try:
        own = asked.get("crs") and f"EPSG:{G.system(asked['crs'])['code']}"
        if key not in _SEEN:
            got = F.line(path, f)
            if own and got["crs"] and own != got["crs"]:
                raise ValueError(f"it says that it is in {got['crs']}, not {own}. Leave crs out, or correct the file")
            crs, p = own or got["crs"] or "EPSG:4326", got["line"]
            degrees = G.system(crs)["kind"] == "degrees"
            if degrees and (np.abs(p) > [360, 90]).any():
                raise ValueError("its places are not degrees, though GeoJSON without a system is in degrees. Give crs, such as EPSG:32632; whoever made the file knows it")
            most = 2e-7 if degrees else 0.02
            line = G.thin(p, most)
            while len(line) > F.POINTS:
                most *= 1.5
                line = G.thin(p, most)
            _SEEN[key] = {"asked": asked, "crs": crs, "name": got["name"], "pieces": got["pieces"], "line": [[round(float(a), 10 if degrees else 4) for a in q] for q in line]}
    except ValueError as e:
        raise OpError(f"{asked['file']}: {e}") from None
    return json.loads(json.dumps(_SEEN[key]))


def mixed(key, row, item, label):
    """A line that comes from a survey has no places of its own."""
    own = [k for k in LINES[key] if row.get(k) not in (None, [])]
    if row.get("survey") is not None and own:
        raise OpError(f"{label}: survey says where it goes, so leave out {', '.join(own)}")
    if "survey" not in row and item.get("survey") and (own or "shift" in row):
        raise OpError(f"{label} lies where its survey says. Give survey null first to lead it elsewhere, or lay the map differently with ground.map")


def trace(s, key, item, label):
    """Lay a surveyed line on the ground."""
    m, v = s["ground"].get("map"), item["survey"]
    if not m:
        raise OpError(f"{label} has a survey, and that needs ground.map to know where it lies. Give the ground a map, or survey null")
    try:
        whole = G.laid(m, v)
    except ValueError as e:
        raise OpError(f"{v['asked']['file']}: {e}") from None
    here = G.inside(whole, s["center"], s["size"] / 2) if np.isfinite(whole).all() else []
    if not here:
        lo, hi = np.nanmin(whole, 0), np.nanmax(whole, 0)
        raise OpError(f"{label}: the line in {v['asked']['file']} does not cross the ground. It would lie between ({lo[0]:.0f}, {lo[1]:.0f}) and ({hi[0]:.0f}, {hi[1]:.0f}), and the ground reaches {s['size'] / 2:g} m from {s['center']}")
    p = max(here, key=G.long)
    v["here"], v["cut"] = [round(G.long(p), 2), round(G.long(whole), 2)], len(here)
    if key == "routes":
        a, b = np.round(p[[0, -1]], 4).tolist()
        item.update({"from": a, "to": b, "via": []})
        return
    z = M._bare({**s, "streams": [], "ponds": []}, *p[[0, -1]].T)
    v["turned"] = bool(z[0] < z[1] - 0.3)
    p = p[::-1] if v["turned"] else p
    item["points"], v["off"] = _through(p, float(np.clip(0.1 * item["width"], 0.1, 1.0)))


def _through(p, most):
    """Few points for a smooth line that keeps within most of a surveyed one, or as near as 400 points allow."""
    s = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(p, axis=0).T))])
    at = lambda t: np.column_stack([np.interp(t, s, p[:, k]) for k in (0, 1)])
    kept = G.thin(p, most / 2)
    t = np.unique(np.concatenate([[0, s[-1]], [s[int(np.hypot(*(p - q).T).argmin())] for q in kept]])) if len(kept) <= 200 else np.linspace(0, s[-1], 200)
    while True:
        pts = at(t)
        line, _s = M.curve(pts, max(most, s[-1] / 4000))
        d = G.off(line, p)
        if d.max() <= most or len(t) >= 400:
            break
        far = np.unique(np.searchsorted(t, np.interp(np.linspace(0, 1, len(line))[d > most], np.linspace(0, 1, len(t)), t)).clip(1, len(t) - 1))
        gaps = np.unique(np.concatenate([far, (far + 1).clip(1, len(t) - 1), (far - 1).clip(1, len(t) - 1)]))
        gaps = gaps[t[gaps] - t[gaps - 1] > most][:400 - len(t)]
        if not len(gaps):
            break
        t = np.unique(np.concatenate([t, (t[gaps] + t[gaps - 1]) / 2]))
    return np.round(pts, 4).tolist(), round(float(max(d.max(), G.off(p, line).max())), 3)


def _told_line(ident, v, was, notes):
    """What to say about a line that is new."""
    if was and all(was.get(k) == v.get(k) for k in ("asked", "here", "cut", "turned")):
        return
    if v["pieces"] > 1:
        notes.append(f"{ident}: its line in {v['asked']['file']} is in {v['pieces']} pieces that do not meet; only the longest is used")
    if v["here"][0] < v["here"][1] - 0.5:
        notes.append(f"{ident} leaves the ground: {v['here'][0]:.0f} m of its {v['here'][1]:.0f} m are here" + (f", the longest of {v['cut']} pieces" if v["cut"] > 1 else ""))
    if v.get("turned"):
        notes.append(f"{ident} runs the other way than it is drawn in {v['asked']['file']}, because the land falls that way")


# ---------------------------------------------------------------- what is asked of the artist, and told

def look(p, old, clash):
    """Questions about a map that is new to the world."""
    m = p.spec["ground"].get("map")
    was = old["ground"].get("map") if old else None
    for key in LINES:
        for r in p.spec[key]:
            if r.get("survey"):
                _told_line(r["id"], r["survey"], next((q.get("survey") for q in (old or {}).get(key, []) if q["id"] == r["id"]), None), p.notes)
    if not m or p.way not in ("change", "spec"):
        return
    name = os.path.basename(m["asked"]["file"])
    same = was and all(was[k] == m[k] for k in ("sum", "asked"))
    if not same:
        if "heights" in m["open"]:
            clash("ground.map:heights", "not_said", f"{name} does not say what its heights are measured from" + (", nor in which unit (metres are assumed)" if "height_unit" in m["open"] else "") + ". Two maps with another zero can differ by tens of metres. Give ground.map.heights_from, such as \"EGM96\" or \"NAVD88\""
                  + (", and unit" if "height_unit" in m["open"] else "") + "; whoever made the map knows. allow goes on without knowing", ["allow"], ["ground"])
        elif "height_unit" in m["open"]:
            p.notes.append(f"{name} does not say the unit of its heights; metres are assumed. Give ground.map.unit if they are feet")
        if "map_unit" in m["open"]:
            clash("ground.map:unit", "not_said", f"{name} does not say in which unit its places are; metres are assumed. Some systems of the United States count in feet. Give ground.map.map_unit: m, ft or us_ft", ["allow"], ["ground"])
    if m["no_height"] > 0 and not (was and was["no_height"] >= m["no_height"] - (0.01 if was["no_height"] else 0) and was["sum"] == m["sum"]):
        clash("ground.map:gaps", "no_heights", f"{name} has no heights for {max(m['no_height'], 0.0001):.2%} of the ground, because it has gaps or ends there. allow closes them softly from their edges and marks them on the ground (no_height)", ["allow"], ["ground"])
    if not same:
        n, cell = m["posts"], p.spec["size"] / (p.spec["resolution"] - 1)
        p.notes.append(f"the ground is that of {name}: {m['crs']}, {_datum(m)}; {m['zero']:g} m there is 0 here")
        if m["averaged"] > 1:
            p.notes.append(f"the map is finer than a world can keep: {m['averaged']} by {m['averaged']} of its heights are averaged into one, one every {max(n):.3g} m")
        if cell > 1.5 * max(n):
            p.notes.append(f"the ground has a point every {cell:.3g} m and the map a height every {max(n):.3g} m: a higher resolution or a smaller size shows more of it")
        elif cell < 0.2 * min(n):
            p.notes.append(f"the map has a height only every {max(n):.3g} m, so nothing smaller is real; relief with a small feature_size adds made-up detail")


def _datum(m):
    return f"heights from {m['datum']}" if m["datum"] else "it is not known what its heights are measured from"


def _back(root, k, v):
    if v is None:
        if k in root:
            del root[k]
    else:
        root[k] = v


def store(p, specs):
    """Put the heights of every map the world or its history uses into the file."""
    want = {s["ground"]["map"]["grid"]: s["ground"]["map"] for s in specs if s["ground"].get("map")}
    have = {k[len(KEY):] for k in p.root.keys() if k.startswith(KEY)}
    for grid in want.keys() - have:
        raw = G.kept(want[grid])["raw"]
        head = json.dumps(raw.shape).encode()
        b = np.frombuffer(raw.astype("<f4").tobytes(), np.uint8).reshape(-1, 4).T.tobytes()  # the like bytes of all heights together pack better
        p.root[KEY + grid] = head + b"\n" + zlib.compress(b, 4)
        p.back.append(lambda k=KEY + grid: _back(p.root, k, None))
    for grid in have - want.keys():
        was = p.root[KEY + grid]
        p.back.append(lambda k=KEY + grid, v=was: _back(p.root, k, v))
        del p.root[KEY + grid]


def _fetch(grid):
    for c in bpy.data.collections:
        v = c.get(KEY + grid)
        if isinstance(v, bytes):
            head, _, b = v.partition(b"\n")
            shape = json.loads(head)
            return np.frombuffer(np.frombuffer(zlib.decompress(b), np.uint8).reshape(4, -1).T.tobytes(), "<f4").astype(np.float32).reshape(shape)
    return None


G.FETCH[:] = [_fetch]


def finish(p, o, axes):
    """Mark on the ground where the map had no heights."""
    if o is None or o.type != "MESH":
        return
    m, a = p.spec["ground"].get("map"), o.data.attributes.get("no_height")
    was = None
    if a is not None:
        was = np.empty(len(a.data), np.float32)
        a.data.foreach_get("value", was)
    new = G.unmeasured(m, *(q.ravel() for q in axes)).astype(np.float32) if m and m["no_height"] else None
    if new is not None and len(new) != len(o.data.vertices) or (new is None) == (was is None) and (new is None or np.array_equal(new, was)):
        return

    def write(v):
        a = o.data.attributes.get("no_height")
        if v is None:
            if a is not None:
                o.data.attributes.remove(a)
            return
        a = a or o.data.attributes.new("no_height", "FLOAT", "POINT")
        a.data.foreach_set("value", v)
    write(new)
    p.back.append(lambda: write(was) if was is None or len(was) == len(o.data.vertices) else None)


def state(spec):
    m = spec["ground"].get("map")
    if not m:
        return {}
    a = m["asked"]
    row = {"file": a["file"], "crs": m["crs"], "works_in": m["works_in"], "heights_from": m["datum"] or "not known", "unit": next((k for k in ("m", "ft", "us_ft") if abs(F.WORDS[k] - m["metres"]) < 1e-12), "m"),
           "zero": m["zero"], "origin": _place(m, *G.to_file(m, [0.0], [0.0])), "turn": round(m["turn"], 6), "posts_m": max(m["posts"]), "no_height": m["no_height"], "credit": m["credit"]}
    if m["averaged"] > 1:
        row["averaged"] = m["averaged"]
    if m["control"]:
        row["control"] = [{**q, "off_m": v} for q, v in zip(a["control"], m["control"])]
        row["tolerance"], row["stretch"] = a["tolerance"], m["stretch"]
    flow = [{"id": r["id"], **said(r["survey"])} for r in spec["streams"] if r.get("survey")]
    if flow:
        row["streams"] = flow
    return {"map": row}


def said(v):
    return {"file": v["asked"]["file"], "name": v["name"], "off_m": v.get("off"), "length_here_m": v["here"][0]}


def _place(m, e, n):
    k = 9 if G.system(m["crs"])["kind"] == "degrees" else 4
    return [round(float(e[0]), k), round(float(n[0]), k)]


def places(spec, land, here, there):
    """The same places in the world and on its map, asked from either side."""
    m = spec["ground"].get("map")
    if not m:
        raise OpError("this world does not lie on a map; give ground.map a file first")
    rows = []
    own = G.system(m["crs"])
    for v, back in [(v, False) for v in here or []] + [(v, True) for v in there or []]:
        v = _pair(v, 1e8, "places")
        try:
            if back:
                at = [float(q[0]) for q in G.from_file(m, [v[0]], [v[1]])]
            else:
                at = v
            row = {"here": [round(q, 6) for q in at], "map": v if back else _place(m, *G.to_file(m, [at[0]], [at[1]]))}
            if own["kind"] != "flat":
                row["lon_lat"] = [round(float(q[0]), 9) for q in G.to_lonlat(own, *([q] for q in row["map"]))]
        except (ValueError, FloatingPointError) as e:
            raise OpError(str(e)) from None
        x, y = np.array([at[0]]), np.array([at[1]])
        half = spec["size"] / 2 + 1e-6
        if max(abs(a - c) for a, c in zip(at, spec["center"])) > half:
            row["on_the_ground"] = False
        elif G.unmeasured(m, x, y)[0]:
            row["map_height"] = None
        else:
            row["map_height"] = round((float(G.height(m, x, y)[0]) + m["zero"]) / m["metres"], 3)
        if land is not None and "on_the_ground" not in row:
            row["ground_z"] = round(float(land.at(land.z, x, y)[0]), 3)
        rows.append(row)
    return {"places": rows}
