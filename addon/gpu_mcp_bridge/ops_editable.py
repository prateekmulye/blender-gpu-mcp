"""Editable worlds: rebuilt from a short description, around whatever an artist
changed by hand.

A world is a collection that carries its description and, for every part it made,
what the generator last produced. Before a change each part is compared three
ways, as version control does with text: what was made last time, what is in the
scene now, and what would be made next. Only the scene differs: an artist edit,
kept. Only the generator differs: updated. Both differ: a conflict, and nothing
is written until it is answered. Nobody has to declare what they touched.

Parts are found by an id stored on them, so names stay free to edit. Existing
objects are updated in place, so parents, constraints, keys and materials that
point at them keep working. No eval, no exec, no network.
"""

import copy
import io
import json
import math
import os
import re
import types
import uuid

import bpy
import mathutils
import numpy as np
from mathutils.bvhtree import BVHTree

from . import editable_math as M
from . import editable_parts as P
from . import editable_plants as F
from . import editable_weather as Y
from . import ops
from . import ops_maps as A
from . import ops_worlds as W
from . import plant_build as B
from . import plant_math as G
from . import river_math
from . import water_looks as L
from . import shapes as S
from .ops import OpError, _choice, _name, _obj, _path, _scene, progress
from .ops_check import SAMPLES, _points, _spread

REF = "bgmcp_known"  # on an artist's object that a world's plants keep away from or grow on
TAG = "bgmcp_part"  # "<world id>/<part id>" on everything a world made
TIED = "bgmcp_tied"  # on a mesh that a linked copy kept when its part got another by an undo
BOOK = "bgmcp_world"
HISTORY = 20
TOUCH = 0.05  # metres between a thing and the ground that still counts as standing on it
HANG = 0.3  # a corner this close above the ground is held with the feet, or new ground could swallow it
COMPOSED = 1000  # a layer of up to this many plants is one an artist frames a shot around, so none is pushed out by a new one
SETTLE = 0.02  # ground may move this much under a thing before we ask
AIR = 0.3  # clear height wanted between water and what crosses it
MAX_ARTIST = 400
SCAN = "bgmcp_scan"  # on an object: it is a scan that only shows what is there, so nothing goes round it
MAX_HELD = 4000
MAX_PLANTS = 2_000_000
SHOT_FRAMES = 25  # how many frames of a moving camera are looked at
KEPT_PLANTS = 200_000  # a larger layer is made again on undo instead of being kept in the file

# key -> (low, high) for numbers, or a kind of value
NUM = {
    "ground": {"relief": (0, 2000), "feature_size": (1, 20000), "ridge": (0, 1), "base": (-5000, 5000)},
    "hills": {"at": "xy", "radius": (0.5, 10000), "height": (-3000, 3000)},
    "pads": {"at": "xy", "radius": (0.1, 5000), "blend": (0.05, 5000), "level": (-5000, 5000)},
    "paths": {"points": "line", "width": (0.2, 100)},
    "ponds": {"at": "xy", "radius": (0.5, 5000), "depth": (0.05, 200), "bank": (0.1, 1000), "level": (-5000, 5000), "ragged": (0, 0.6), "on": "layer", "length": (0.5, 10000), "turn": (-360, 360), "coves": (0, 1), "fine": "xy"},
    "streams": {"points": "line", "width": (0.2, 2000), "depth": (0.05, 200), "bank": (0.1, 1000), "level": "levels", "ragged": (0, 0.6), "survey": "survey"},
    "bridges": {"from": "xy", "to": "xy", "width": (0.4, 60), "rise": (0, 100), "rails": "bool"},
    "layers": {"kind": "kind", "objects": "names", "weights": "weights", "surface": "name", "density": (1e-6, 1000), "count": (1, MAX_PLANTS), "spacing": (0.03, 1000),
               "shore": "range", "slope": "range", "height": "range", "avoid": "avoid", "clear": "clear", "clump": (0.05, 1), "scale": "scale", "align": (0, 1),
               "size": (0.02, 200), "bloom": (0, 4), "look": (0, G.VERSION), "age": (0, 1), "trunk": (0, 0.8), "wild": (0, 1), "under": "layer", "ground": "bool", "off_path": "bool"},
}
LIGHT = {"elevation": (28.0, -5, 90), "direction": (140.0, -360, 360), "strength": (3.5, 0, 100), "warmth": (0.35, 0, 1), "haze": (1.0, 0, 10), "sky": (True,)}  # default, low, high
PALETTES = M.PALETTES
# Light and weather for an hour people have a word for. A mood only fills in light and weather, where all of it can be changed further.
MOODS = {
    "clear_morning": {"light": {"direction": 105, "elevation": 16, "strength": 3.2, "warmth": 0.18, "haze": 0.8, "sky": True}, "weather": None},
    "golden_evening": {"light": {"direction": 250, "elevation": 8, "strength": 3.4, "warmth": 0.85, "haze": 2.2, "sky": True}, "weather": None},
    "dusk_after_rain": {"light": {"direction": 262, "elevation": 5, "strength": 2.4, "warmth": 0.35, "haze": 4, "sky": True}, "weather": {"rain": 0.9, "puddles": 0.85, "wind": 4}},
    "desert_noon": {"light": {"direction": 195, "elevation": 62, "strength": 5, "warmth": 0.22, "haze": 1.4, "sky": True}, "weather": {"wind": 5}},
    "orbit": {"light": {"elevation": 35, "strength": 6, "warmth": 0, "haze": 0, "sky": "space"}, "weather": None},
}
STYLE = ("construction", "palette", "density", "mood")
NONE_OK = {"level", "rise", "kind", "objects", "weights", "surface", "density", "count", "shore", "slope", "height", "clump", "align", "size", "age", "trunk", "under", "on", "length"}


# ---------------------------------------------------------------- reading a description

def _check(key, k, v, label, item=None):
    if key in M.KITS:
        return M.KITS[key].check(k, v, label, item or {})
    want = NUM[key].get(k)
    if want is None:
        raise OpError(f"{label} does not take {k!r}; it takes {', '.join(sorted(NUM[key]))}")
    if v is None and k in NONE_OK:
        return None

    def num(x, lo, hi):
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or not lo <= x <= hi:
            raise OpError(f"{label}.{k} must be a number from {lo:g} to {hi:g}")
        return float(x)
    if isinstance(want, tuple):
        v = num(v, *want)
        return int(v) if k in ("count", "look") else v
    if want == "bool":
        if not isinstance(v, bool):
            raise OpError(f"{label}.{k} must be true or false")
        return v
    if want == "kind":
        if v not in M.KINDS:
            raise OpError(f"{label}.kind must be one of: {', '.join(M.KINDS)}")
        return v
    if want == "name":
        return _name({k: v}, k)
    if want == "layer":
        return _ident(v, f"{label}.{k}")
    if not isinstance(v, list):
        raise OpError(f"{label}.{k} must be a list")
    if want in ("xy", "range", "levels", "scale"):
        if len(v) != 2:
            raise OpError(f"{label}.{k} must be two numbers")
        v = [num(x, 0.001 if want == "scale" else -20000, 20000) for x in v]
        if want in ("range", "scale") and v[0] > v[1]:
            raise OpError(f"{label}.{k} must be [min, max]")
        if want == "levels" and v[0] < v[1]:
            raise OpError(f"{label}.level must be [at the source, at the mouth], and water does not run uphill")
        return v
    if want == "line":
        if not 2 <= len(v) <= 128:
            raise OpError(f"{label}.points must list 2 to 128 places")
        pts = [[num(x, -20000, 20000) for x in p] if isinstance(p, list) and len(p) == 2 else num(None, 0, 0) for p in v]
        if any(math.dist(a, b) < 0.05 for a, b in zip(pts, pts[1:])):
            raise OpError(f"{label}.points repeats a place")
        return pts
    if len(v) > 32:
        raise OpError(f"{label}.{k} takes at most 32")
    if want == "names":
        if not v:
            raise OpError(f"{label}.objects is empty")
        return [_name({"objects": x}, "objects") for x in v]
    if want == "weights":
        return [num(x, 0, 1e6) for x in v]
    out = []
    for x in v:
        if not isinstance(x, dict):
            raise OpError(f"{label}.{k} lists objects")
        if want == "clear":
            if set(x) != {"at", "radius"} or not isinstance(x["at"], list) or len(x["at"]) != 2:
                raise OpError(f"{label}.clear takes at and radius")
            out.append({"at": [num(q, -20000, 20000) for q in x["at"]], "radius": num(x["radius"], 0, 20000)})
        else:
            if set(x) - {"object", "distance"} or "object" not in x:
                raise OpError(f"{label}.avoid takes object and distance")
            out.append({"object": _name(x, "object"), "distance": num(x.get("distance", 0.5), 0, 1000)})
    return out


def _ident(v, label):
    if not isinstance(v, str) or not 1 <= len(v) <= 32 or not all(c.isascii() and (c.isalnum() or c in "_-") for c in v):
        raise OpError(f"{label} needs an id: 1 to 32 letters, digits, _ or -")
    return v


def _changed(old, ask, full=False):
    """The next description: old with ask laid over it. Lists are matched by id. shift and times act on what is there."""
    if not isinstance(ask, dict):
        raise OpError("the description must be an object")
    s = copy.deepcopy(old) if old and not full else M.clean({"hold": old["hold"]} if old else {})
    allowed = {"seed", "season", "light", "size", "resolution", "center", "ground", "hold", "water", "weather", "style", *M.LISTS}
    if set(ask) - allowed:
        raise OpError(f"unknown: {', '.join(sorted(set(ask) - allowed))}. A world takes {', '.join(sorted(allowed))}")
    if "seed" in ask:
        s["seed"] = W._int(ask, "seed", 1, 0, 1_000_000)
    if "season" in ask:
        s["season"] = _choice(ask, "season", "spring", M.SEASONS)
    if ask.get("size") is not None:
        s["size"] = W._num(ask, "size", 0, 4, 16000)
        s["resolution"] = s["resolution"] or 257
    if ask.get("resolution") is not None:
        if ask["resolution"] not in (129, 257, 513, 1025):
            raise OpError("resolution must be 129, 257, 513 or 1025")
        s["resolution"] = ask["resolution"]
    if not s["size"]:
        s["resolution"] = None
    if "water" in ask:
        if not isinstance(ask["water"], dict) or set(ask["water"]) - {"look"}:
            raise OpError("water takes look")
        s["water"] = {"look": W._int(ask["water"], "look", L.VERSION, 0, L.VERSION)}
    elif not old:
        s["water"] = {"look": L.VERSION}
    elif full and old.get("water"):  # the same world described again keeps the water it has
        s["water"] = dict(old["water"])
    if "center" in ask:
        s["center"] = W._pair(ask["center"], "center", -20000, 20000)
    if "style" in ask:
        mood = _style(s, ask["style"])
        if mood:  # what is asked for beside it by name wins
            row = MOODS[mood]
            s["light"] = {**{k: v[0] for k, v in LIGHT.items()}, **(s["light"] or {}), **row["light"]}
            s.pop("weather", None)
            if row["weather"]:
                s["weather"] = Y.changed(None, row["weather"])
    if "light" in ask:
        if ask["light"] is None:
            s["light"] = None
        elif not isinstance(ask["light"], dict) or set(ask["light"]) - set(LIGHT):
            raise OpError(f"light takes {', '.join(LIGHT)}")
        else:
            s["light"] = {**{k: v[0] for k, v in LIGHT.items()}, **(s["light"] or {})}
            for k, v in ask["light"].items():
                if k == "sky":
                    if not isinstance(v, bool) and v != "space":
                        raise OpError('light.sky must be true, false or "space"')
                    s["light"][k] = v
                else:
                    s["light"][k] = W._num(ask["light"], k, 0, *LIGHT[k][1:])
    if "weather" in ask:
        s["weather"] = Y.changed(s.get("weather"), ask["weather"])
        if s["weather"] is None:
            del s["weather"]  # a world without it reads as it did before there was any
    land = ask.get("ground") or {}
    if not isinstance(land, dict):
        raise OpError("ground must be an object")
    for k, v in land.items():
        if k != "map":
            s["ground"][k] = _check("ground", k, v, "ground")
    if not s["ground"].get("erosion"):
        s["ground"].pop("erosion", None)  # a world without it reads as it did before there was any
    A.settle(s, old, land)
    for key in M.LISTS:
        rows = ask.get(key, [])
        if not isinstance(rows, list) or len(rows) > 64:
            raise OpError(f"{key} must list at most 64 items")
        for row in rows:
            if not isinstance(row, dict):
                raise OpError(f"{key} lists objects")
            ident = _ident(row.get("id"), key)
            label = f"{key}[{ident}]"
            at = next((i for i, x in enumerate(s[key]) if x["id"] == ident), None)
            if row.get("remove"):
                if at is None:
                    raise OpError(f"{label} is not in this world")
                s[key].pop(at)
                continue
            if at is None:
                other = next((k for k in M.LISTS if any(x["id"] == ident for x in s[k])), None)
                if other or ident == "ground":
                    raise OpError(f"the id {ident!r} is already used in {other or 'every world'}")
                s[key].append({**copy.deepcopy(M.DEFAULTS[key]), "id": ident})
                was = next((x for x in old[key] if x["id"] == ident), None) if old and key == "layers" else None
                if was is not None:  # the same layer described again keeps the plants it has
                    s[key][-1]["look"] = was.get("look", 0)
                at = len(s[key]) - 1
            item = s[key][at]
            if key in A.LINES:
                A.mixed(key, row, item, label)
                if row.get("survey") is not None:
                    item["survey"] = A.survey(row["survey"], label)
                elif "survey" in row:
                    item.pop("survey", None)
            for k, v in row.items():
                if k not in ("id", "shift", "times", "remove") and not (k == "survey" and key in A.LINES) and not (item.get("survey") and k in A.LINES.get(key, ())):
                    item[k] = _check(key, k, v, label, item)
            if "count" in row and row["count"] is not None and "density" not in row:
                item["density"] = None
            if "density" in row and row["density"] is not None and "count" not in row:
                item["count"] = None
            if "shift" in row:
                dx, dy = W._pair(row["shift"], f"{label}.shift", -20000, 20000)
                places = [k for k in ("at", "from", "to", "points") if k in item]
                if not places:
                    raise OpError(f"{label} has no place to shift")
                for k in places:
                    if item[k] is None and k == "at":
                        raise OpError(f"{label} has no place of its own to shift; give at")
                    if isinstance(item[k], str) or k == "to" and key == "routes" and item[k] is None:
                        continue  # a route that ends at something goes on ending there
                    item[k] = [[a + dx, b + dy] for a, b in item[k]] if k == "points" else [item[k][0] + dx, item[k][1] + dy]
                if "via" in item:
                    item["via"] = [v if isinstance(v, str) else [v[0] + dx, v[1] + dy] for v in item["via"]]
            for k, f in (row.get("times") or {}).items():
                if isinstance(f, bool) or not isinstance(f, (int, float)) or not 0 < f <= 1000:
                    raise OpError(f"{label}.times.{k} must be a number above 0")
                if not isinstance(item.get(k), (int, float)) or isinstance(item.get(k), bool):
                    raise OpError(f"{label}.{k} has no number to multiply; set it first")
                item[k] = _check(key, k, round(item[k] * f) if k == "count" else item[k] * f, label, item)
            if item.get("survey"):
                A.trace(s, key, item, label)
            _whole(key, item, label, s)
    for row in ask.get("hold", []):
        if not isinstance(row, dict) or set(row) - {"object", "margin", "remove"}:
            raise OpError("hold takes object, margin and remove")
        n = _name(row, "object")
        s["hold"] = [h for h in s["hold"] if h["object"] != n] if row.get("remove") or "margin" in row or not any(h["object"] == n for h in s["hold"]) else s["hold"]
        if not row.get("remove") and not any(h["object"] == n for h in s["hold"]):
            s["hold"].append({"object": n, "margin": W._num(row, "margin", 1.5, 0.05, 200), "seen": None, "frozen": None})
    if len(s["hold"]) > 64:
        raise OpError("at most 64 objects can be held")
    for key in A.LINES:
        for item in s[key]:
            if item.get("survey"):
                A.trace(s, key, item, f"{key}[{item['id']}]")  # the map may lie differently now
    before = {p["id"] for p in old["ponds"] if not full or not (old.get("water") or "on" in p)} if old else set()
    for p in s["ponds"]:
        if p["id"] not in before and "on" not in p:  # a new pond on a stream is a wide place in it
            p["on"] = M.stream_through(s, p)
        if p["id"] not in before and p["on"] and "water" not in s:  # one water for both, or the place where they meet shows
            s["water"] = {"look": L.VERSION}
        if p.get("on") is None:
            p.pop("on", None)
        elif not any(r["id"] == p["on"] for r in s["streams"]):
            raise OpError(f"ponds[{p['id']}].on: there is no stream {p['on']!r}; a river from springs ends in a pond, so leave on out there")
        elif M.stream_through(s, p, p["on"]) is None:
            raise OpError(f"ponds[{p['id']}] is not on the stream {p['on']!r}: it must flow into the pond")
    if s["falls"] and not (s.get("water") or {}).get("look"):
        if "water" in ask:
            raise OpError("a waterfall needs water look 1")
        s["water"] = {"look": L.VERSION}
    if not (s.get("water") or {}).get("look") and not (old or {}).get("water"):
        s.pop("water", None)  # as it was described before there was a choice
    s = json.loads(M.canon(s))
    for kit in M.KITS.values():
        if s[kit.name]:
            kit.settle(s)
    return s


def _style(s, ask):
    """Lay a change of style over a description, and say which mood was asked for."""
    if ask is None:
        s.pop("style", None)
        return None
    if not isinstance(ask, dict) or set(ask) - set(STYLE):
        raise OpError(f"style takes {', '.join(STYLE)}")
    now = dict(s.get("style") or {})
    for k, v in ask.items():
        now.pop(k, None)
        if v is None:
            continue
        if k == "density":
            v = W._num(ask, k, 1.0, *M.THICKER)
            if v != 1:
                now[k] = v
            continue
        names = {"palette": PALETTES, "mood": MOODS}.get(k) or M.KITS["buildings"].constructions
        if not isinstance(v, str) or v not in names:
            raise OpError(f"style.{k} must be one of: {', '.join(names)}")
        now[k] = v
    mood = now.pop("mood", None)
    s.pop("style", None)
    if now:  # a world without it reads as it did before there was any
        s["style"] = now
    return mood


def _whole(key, item, label, s):
    if key in M.KITS:
        return M.KITS[key].whole(item, label, s)
    need = {"hills": ["at"], "pads": ["at"], "ponds": ["at"], "paths": ["points"], "streams": ["points"], "bridges": ["from", "to"]}.get(key, [])
    for k in need:
        if item.get(k) is None:
            raise OpError(f"{label} needs {k}")
    if key != "layers" and not s["size"]:
        raise OpError(f"{label} needs ground: give the world a size")
    if key == "bridges" and not 1 <= math.dist(item["from"], item["to"]) <= 500:
        raise OpError(f"{label} must be 1 to 500 m long")
    if key == "layers":
        if (item["kind"] is None) == (item["objects"] is None):
            raise OpError(f"{label} needs kind (something ready made) or objects (your own), not both")
        if item["weights"] is not None and (item["objects"] is None or len(item["weights"]) != len(item["objects"]) or sum(item["weights"]) <= 0):
            raise OpError(f"{label}.weights needs one number per object, not all zero")
        if any(item.get(k) is not None for k in ("age", "trunk")) and not F.is_tree(item):
            raise OpError(f"{label}: age and trunk are for trees ({', '.join(G.TREES)})" + ("" if item["kind"] not in G.TREES else "; this layer still has the plants of an older version, look 1 grows new ones"))
        if item["kind"] in M.NEW_KINDS and not item.get("look"):
            raise OpError(f"{label}: {item['kind']} needs look 1")
        if item["density"] is None and item["count"] is None:
            raise OpError(f"{label} needs density (per square metre) or count")
        if item["surface"] is None and not s["size"]:
            raise OpError(f"{label} needs a surface, or a world with ground (size)")
        if item["surface"] is not None and item["shore"] is not None:
            raise OpError(f"{label}: shore works on the world's own ground, not on {item['surface']}")
        if item["density"] is not None:
            try:
                M.share_for(item["density"], item["spacing"])
            except ValueError as e:
                raise OpError(f"{label}: {e}") from None


# ---------------------------------------------------------------- what is in the scene

def _root(name):
    c = bpy.data.collections.get(name)
    return c if c is not None and c.get(BOOK) else None


def _unknown(spec):
    """Lists in a description that only a newer version of the add-on knows how to make."""
    return [k for k, v in spec.items() if k not in M.DEFAULTS and v and isinstance(v, list) and all(isinstance(x, dict) and "id" in x for x in v)]


def _written(book):
    """The book of a world as it is kept in the file. A version that knows no maps would make up other ground, and one that knows
    no styles would colour it otherwise. One that undoes a step without knowing what the step holds of somebody's own work would lose
    that work. Such a version only stops at lists it does not know."""
    mark = lambda s, mine=False: {**s, **({"maps": [{"id": "map"}]} if s["ground"].get("map") else {}), **({"styles": [{"id": "style"}]} if s.get("style") else {}), **({"kept_by_hand": [{"id": "work"}]} if mine else {})}
    mine = lambda h: h.get("mine") or bool(Y.moved(h.get("weather"))) or any(isinstance(x, dict) and any(x.get(k) for k in ("object", "look", "stays", "shape", "place")) for x in h.get("kept", {}).values())
    over = [any(mine(x) for x in book["history"][i:]) for i in range(len(book["history"]))]  # going back to a step goes over those after it
    return json.dumps({**book, "spec": mark(book["spec"]), "history": [{**h, "spec": mark(h["spec"], m)} for h, m in zip(book["history"], over)],
                       "redo": [{**h, "spec": mark(h["spec"], mine(h))} for h in book["redo"]]})


def _book(root):
    book = json.loads(root[BOOK])
    for s in [book["spec"], *(h["spec"] for h in book["history"] + book["redo"])]:
        s.pop("maps", None), s.pop("styles", None), s.pop("kept_by_hand", None)
    new = _unknown(book["spec"])
    if new:  # going on without them would take them out of the scene
        raise OpError(f"{root.name} was made with a newer version of this add-on: it has {', '.join(new)}, which this one does not know. Nothing was changed. Update the add-on to work on it")
    for s in [book["spec"], *(h["spec"] for h in book["history"] + book["redo"])]:
        for k in M.KITS:
            s.setdefault(k, [])  # a file from before this list was there
    return book


def _carriers(wid):
    """part id -> every object with its mark. More than one means somebody made a copy, and the mark came along."""
    out = {}
    for o in bpy.data.objects:
        if o.mode == "EDIT":  # Blender hides what the mesh holds until the edit is finished
            raise OpError(f"{o.name} is open for editing in Blender. Nothing was changed. Finish there first (Tab over the 3D view), then ask again")
        t = o.get(TAG)
        if isinstance(t, str) and t.startswith(wid + "/") and o.library is None:
            out.setdefault(t[len(wid) + 1:], []).append(o)
    return out


def _first(got):
    """The object the others are copies of, when Blender's own numbering says so: X beside X.001 and X.002."""
    return next((o for o in got if all(q is o or q.name[:-4] == o.name and q.name[-4] == "." and q.name[-3:].isdigit() for q in got)), None)


def is_scan(o, spec):
    """Whether an object only shows a real place, or is about to: nothing of a world goes round it."""
    return SCAN in o or any(r["object"] == o.name for r in spec["scans"])


def _write_tag(o, k, v):
    """Write or take away a property of an object."""
    if v is None:
        if k in o:
            del o[k]
    else:
        o[k] = v


def is_copy(o):
    """Whether Blender's own numbering says that this is a copy of the object a world made: X.001 beside X."""
    first = bpy.data.objects.get(o.name[:-4]) if o.name[-4:-3] == "." and o.name[-3:].isdigit() else None
    return first is not None and TAG in o and first.get(TAG) == o[TAG]


def _find(wid):
    """part id -> the object that is it. More than one only where nothing tells the copy from the first."""
    return {k: [_first(got)] if len(got) > 1 and _first(got) else got for k, got in _carriers(wid).items()}


def _your_copies(wid):
    """part id -> the artist's copies of it, which the world never writes. What a copied layer is made of is not named."""
    out = {k: [o for o in got if o is not _first(got)] for k, got in _carriers(wid).items() if len(got) > 1 and _first(got)}
    return {k: v for k, v in out.items() if k.rpartition(".")[0] not in out}


def _on_top(o, first):
    """Whether a copy is still where it was made, so that everything in it is drawn twice."""
    if o.type != "MESH" or first.type != "MESH" or o.matrix_basis != first.matrix_basis or o.parent is not first.parent or len(o.data.vertices) != len(first.data.vertices):
        return False
    return np.array_equal(_co(o.data), _co(first.data))


def entity(world, part):
    """The object that is this part of a world, whatever it is called now. None if it is gone."""
    root = _root(world)
    if root is None:
        raise OpError(f"there is no editable world named {world!r}")
    got = _find(_book(root)["id"]).get(part, [])
    if len(got) > 1:
        raise OpError(f"{len(got)} objects claim to be {part}: {', '.join(o.name for o in got)}; detach the copy with world_own")
    return got[0] if got else None


_read = {}  # collection name -> (its book as text, world id, part -> what is protected), for the tab in Blender, which asks at every drawing


def part_of(o):
    """(world, part, what is protected) for an object that a world made and still knows, else None."""
    wid, _, ident = str(o.get(TAG, "")).partition("/")
    if not ident:
        return None
    for c in bpy.data.collections:
        text = c.get(BOOK)
        if not text:
            continue
        if c.name not in _read or _read[c.name][0] != text:
            book = json.loads(text)
            _read[c.name] = (text, book["id"], {k: v["protect"] for k, v in book["parts"].items()})
        if _read[c.name][1] == wid and ident in _read[c.name][2]:
            return c.name, ident, _read[c.name][2][ident]
    return None


def objects_of(world, idents):
    """The objects that are these parts of a world now."""
    root = _root(world)
    there = _find(_book(root)["id"]) if root is not None else {}
    return [o for i in dict.fromkeys(idents) for o in there.get(i, [])]


def _get(prop, key, n, kind=np.float32):
    a = np.empty(n, dtype=kind)
    if n:
        prop.foreach_get(key, a)
    return a


def _co(me):
    return _get(me.vertices, "co", len(me.vertices) * 3)


def _rest(me):
    """The shape an object starts from. With shape keys that is the first key: Blender shows nothing of the mesh's own points then."""
    keys = me.shape_keys
    return _co(me) if keys is None else _get(keys.reference_key.data, "co", len(me.vertices) * 3)


def _reshape(me, new):
    """Give a mesh other points. Shape keys go with them, each as far from the first one as it was. Returns the way back."""
    was, rest = _co(me), _rest(me)
    rows = [(b, _get(b.data, "co", len(me.vertices) * 3)) for b in me.shape_keys.key_blocks] if me.shape_keys else []
    me.vertices.foreach_set("co", new)
    for b, co in rows:
        b.data.foreach_set("co", np.where(co == rest, new, (co.astype(np.float64) - rest + new).astype(np.float32)))

    def undo():
        me.vertices.foreach_set("co", was)
        for b, co in rows:
            b.data.foreach_set("co", co)
        me.update()
    return undo


def _keys_now(me):
    keys = me.shape_keys
    return [[b.name, M.digest(_get(b.data, "co", len(b.data) * 3))] for b in keys.key_blocks] if keys else ""


def _faces(me):
    return _get(me.loops, "vertex_index", len(me.loops), np.int32), _get(me.polygons, "loop_total", len(me.polygons), np.int32)


CARRIES = {("value", 1): ("FLOAT", "INT", "INT8", "BOOLEAN"), ("value", 4): ("QUATERNION",), ("vector", 3): ("FLOAT_VECTOR",), ("color", 4): ("FLOAT_COLOR", "BYTE_COLOR"), ("vector", 2): ("FLOAT2",)}


def _carries(me, name, kind, size):
    """Whether a mesh has this data. Data of another kind is somebody else's, whatever its name."""
    a = me.attributes.get(name)
    return a is not None and a.data_type in CARRIES[kind, size]


def _values(me, name, kind, size, dtype=np.float32):
    a = me.attributes.get(name)
    return _get(a.data, kind, len(a.data) * size, dtype) if _carries(me, name, kind, size) else None


def _place_of(o):
    return M.digest(np.array(o.matrix_basis, dtype=np.float32), o.parent.name if o.parent else "")


def _lamp_look(o):
    d = o.data
    return M.digest(np.array([d.energy, *d.color, getattr(d, "angle", 0)], np.float32)) if o.type == "LIGHT" else "not a light"


def _sky_look(w):
    """A fingerprint of a world's nodes and their settings."""
    if w is None:
        return "none"
    nt = w.node_tree
    if nt is None:
        return M.digest(w.name, np.array(w.color, np.float32))
    rows = []
    for n in nt.nodes:
        vals = [np.array(s.default_value, np.float32).round(6).tolist() for s in n.inputs if hasattr(s, "default_value") and s.type in ("VALUE", "RGBA", "VECTOR", "INT")]
        rows.append([n.name, n.bl_idname, vals] + ([round(getattr(n, k), 6) for k in ("sun_elevation", "sun_rotation", "aerosol_density")] if n.bl_idname == "ShaderNodeTexSky" else []))
    return M.digest(w.name, rows, sorted([k.from_node.name, k.from_socket.name, k.to_node.name, k.to_socket.name] for k in nt.links))


def _tree_print(nt, deep=6):
    """Everything set in a tree of nodes, whatever nodes somebody put into it."""
    if nt is None:
        return ""
    flat = lambda v: v if isinstance(v, (str, bool, int)) else round(v, 5) if isinstance(v, float) else v.name if isinstance(v, bpy.types.ID) else [round(float(x), 5) for x in v] if hasattr(v, "__len__") else str(v)
    rows = []
    for n in sorted(nt.nodes, key=lambda n: n.name):
        more = [flat(getattr(n, k)) for k in ("image", "object", "texture") if getattr(n, k, None) is not None]
        if getattr(n, "color_ramp", None):
            more += [[e.position, *e.color] for e in n.color_ramp.elements]
        if getattr(n, "mapping", None) and hasattr(n.mapping, "curves"):
            more += [[(*q.location, q.handle_type) for q in c.points] for c in n.mapping.curves]
        inside = getattr(n, "node_tree", None)
        rows.append([n.name, n.bl_idname, repr({k: v for k, v in _set_otherwise(n).items() if k not in _LAYOUT}), [[x.identifier, flat(x.default_value)] for x in (*n.inputs, *n.outputs) if hasattr(x, "default_value") and x.default_value is not None], repr(more),
                     _tree_print(inside, deep - 1) if inside and deep else ""])
    return M.digest(rows, sorted([k.from_node.name, k.from_socket.identifier, k.to_node.name, k.to_socket.identifier] for k in nt.links), _own_words(nt), _moves(nt))


_LAYOUT = {"width", "height", "hide", "select", "show_options", "show_preview", "show_texture", "use_custom_color", "color", "label", "location_absolute", "warning_propagation"}  # how nodes lie in the editor


def _own_words(x):
    return repr({k: v.to_dict() if hasattr(v, "to_dict") else v.to_list() if hasattr(v, "to_list") else v for k, v in x.items() if not k.startswith("bgmcp") and k != "cycles"})


def _sky_full(w):
    """All of a sky. The short look is what older versions of this add-on compare, and misses most of what can be set."""
    if w is None:
        return ""
    sets = [repr(_set_otherwise(x)) for x in (w, w.mist_settings, w.light_settings, getattr(w, "cycles", None)) if x is not None]
    return M.digest(_tree_print(w.node_tree), sets, _own_words(w), _moves(w))


def _sky_base(w, key):
    """What the book keeps of a sky this world made, and which light it was made for."""
    return {"look": _sky_look(w), "full": _sky_full(w), "for": key}


def _sky_touched(w, base, spec):
    """Whether somebody changed a sky since it was made."""
    if _sky_look(w) != base.get("look"):
        return True
    if "full" in base:
        return _sky_full(w) != base["full"]
    x = bpy.data.worlds.new("as made")  # an older version made it and wrote down little: compare it with the same made now
    try:
        _build_sky(x, spec["light"])
        return _sky_full(w) != _sky_full(x)
    finally:
        bpy.data.worlds.remove(x)


def _plain_sky(w):
    """The even dark grey every new Blender file starts with. Nobody chose it."""
    if w.library or w.animation_data or w.get(TAG) or not w.name.startswith("World"):
        return False
    nt = w.node_tree
    if nt is None:
        return all(abs(c - 0.0509) < 1e-3 for c in w.color)
    if sorted(n.bl_idname for n in nt.nodes) != ["ShaderNodeBackground", "ShaderNodeOutputWorld"]:
        return False
    bg = next(n for n in nt.nodes if n.bl_idname == "ShaderNodeBackground")
    return not bg.inputs["Color"].is_linked and all(abs(c - 0.0509) < 1e-3 for c in bg.inputs["Color"].default_value[:3]) and abs(bg.inputs["Strength"].default_value - 1) < 1e-6


def _now(o, kind):
    """What each side of a part looks like in the scene right now."""
    if kind == "lamp":
        return {"place": M.digest(np.array([*o.location, *o.rotation_euler, *o.scale], np.float32), o.parent.name if o.parent else "", o.rotation_mode), "look": _lamp_look(o)}
    if o.type != "MESH":
        return {"shape": "not a mesh", "place": _place_of(o)}
    me = o.data
    if kind == "layer":
        return {"shape": M.digest(_rest(me), *(_values(me, *a) if me.attributes.get(a[0]) else "gone" for a in LAYER_ATTRS)), "place": _place_of(o)}
    if kind == "ground":
        made, co = _values(me, "made_z", "value", 1), _rest(me)
        same = made is not None and np.array_equal(co[2::3], made)
        return {"shape": "as made" if same else M.digest(co), "place": _place_of(o), "paint": _ground_paint(me)}
    return {"shape": M.digest(_rest(me), *_faces(me)), "place": _place_of(o)}


def _ground_paint(me):
    a, b = _values(me, "ground", "color", 4), _values(me, "made_c", "color", 4)
    return "as made" if a is not None and b is not None and np.array_equal(a, b) else M.digest(a) if a is not None else "gone"


EXTRA = {"depth": ("FLOAT", "value"), "run": ("FLOAT", "value"), "cover": ("FLOAT_COLOR", "color"), "flow": ("FLOAT_VECTOR", "vector"), "foam": ("FLOAT", "value"), "across": ("FLOAT", "value"), "frame": ("FLOAT", "value"), "force": ("FLOAT", "value")}
FIELDS = {"FLOAT": 1, "FLOAT_VECTOR": 3, "FLOAT_COLOR": 4}
TIMES = []  # which of those are tables of where something is at each moment
MOSS = {"spring": (0.055, 0.1, 0.018), "summer": (0.045, 0.085, 0.016), "autumn": (0.13, 0.085, 0.02), "winter": (0.72, 0.77, 0.84)}  # what lies on top of stones
LAYER_ATTRS = (("id", "value", 1, np.int32), ("variant", "value", 1, np.int32), ("grow", "value", 1), ("turn", "value", 4))


def _outline(o):
    """A fingerprint of an artist's object as it stands, to notice when it moves or changes shape."""
    if S.shows(o):
        co, tri = S.tris(o)
        return M.digest(co.astype(np.float32), tri)
    ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    try:
        me = ev.to_mesh()
    except RuntimeError:
        me = None
    try:
        co = _co(me) if me is not None else np.zeros(0, np.float32)
    finally:
        ev.to_mesh_clear()
    return M.digest(co, np.array(o.matrix_world, dtype=np.float32))


def _named(root, name):
    """An artist's object by the name in the description, even after it was renamed."""
    o = root.get("ref " + name) if root is not None else None
    if isinstance(o, str):
        got = [q for q in bpy.data.objects if q.get(REF) == o and q.users_scene]
        o = _first(got) or next((q for q in got if q.name == name), None)
    if isinstance(o, bpy.types.Object) and o.users_scene:
        return o
    o = bpy.data.objects.get(name)
    return o if o is not None and (o.users_scene or root is None or name in _scene().objects) else None


def _remember(root, name, o):
    """Know this object by a mark on it. A pointer would keep it in the file, unseen, after the artist deletes it."""
    if o.library is not None:
        root["ref " + name] = ""  # its name is the library's, and nothing can be written on it
        return None
    fresh = not isinstance(o.get(REF), str)
    if fresh:
        o[REF] = uuid.uuid4().hex[:12]
    root["ref " + name] = o[REF]
    return o if fresh else None


def _need(root, name):
    return _named(root, name) or _obj(name)


def _deleted(root, name):
    """Whether a world knew this object and somebody has deleted it since. A name it never knew is a mistake instead."""
    return root is not None and "ref " + name in root and _named(root, name) is None


@bpy.app.handlers.persistent
def let_go_of_known(*_):
    """Before a file is saved: a world made by an older version held the objects themselves."""
    for root in [c for c in bpy.data.collections if c.get(BOOK) and c.library is None]:
        for k in [k for k in root.keys() if k.startswith("ref ") and isinstance(root[k], bpy.types.Object)]:
            if root[k].users_scene:
                _remember(root, k[4:], root[k])
            else:
                root[k] = ""


bpy.app.handlers.save_pre[:] = [f for f in bpy.app.handlers.save_pre if f.__name__ != "let_go_of_known"] + [let_go_of_known]


# ---------------------------------------------------------------- the ground, now and next

class Land:
    """Height, shore distance, path and slope over the world's square."""

    def __init__(self, spec, z, shore, path):
        self.n, self.size = spec["resolution"], spec["size"]
        self.x0, self.y0 = spec["center"][0] - self.size / 2, spec["center"][1] - self.size / 2
        self.cell = self.size / (self.n - 1)
        self.z, self.shore, self.path = z, shore, path
        self.slope = M.slope_deg(z, self.cell)

    def inside(self, x, y):
        return (x >= self.x0) & (x <= self.x0 + self.size) & (y >= self.y0) & (y <= self.y0 + self.size)

    def at(self, grid, x, y):
        u = np.clip((np.asarray(x, float) - self.x0) / self.cell, 0, self.n - 1)
        v = np.clip((np.asarray(y, float) - self.y0) / self.cell, 0, self.n - 1)
        i, j = np.minimum(u.astype(int), self.n - 2), np.minimum(v.astype(int), self.n - 2)
        fu, fv = u - i, v - j
        return (grid[j, i] * (1 - fu) + grid[j, i + 1] * fu) * (1 - fv) + (grid[j + 1, i] * (1 - fu) + grid[j + 1, i + 1] * fu) * fv

    def normal(self, x, y):
        e = self.cell
        gx = (self.at(self.z, x + e, y) - self.at(self.z, x - e, y)) / (2 * e)
        gy = (self.at(self.z, x, y + e) - self.at(self.z, x, y - e)) / (2 * e)
        n = np.stack([-gx, -gy, np.ones(len(gx))], -1)
        return n / np.linalg.norm(n, axis=1)[:, None]


def _axes(spec):
    t = np.linspace(-spec["size"] / 2, spec["size"] / 2, spec["resolution"])
    return np.meshgrid(t + spec["center"][0], t + spec["center"][1])


def _land_now(o, spec):
    n = spec["resolution"]
    me = o.data
    z = _rest(me)[2::3].astype(np.float64)
    if len(z) != n * n:
        return None
    return Land(spec, z.reshape(n, n) + o.matrix_world.translation.z, *(_values(me, k, "value", 1).astype(np.float64).reshape(n, n) for k in ("shore", "path")))


def _surface_points(o, count=SAMPLES):
    """An object's points in world space, and some spread over its surface. None if it has no surface."""
    if S.shows(o):
        co, tri = S.tris(o)
        return _spread(co, tri, count) if len(co) else None
    try:
        return _points(o.evaluated_get(bpy.context.evaluated_depsgraph_get()), count)
    except RuntimeError:
        return None


def _footprint(o):
    if not S.shows(o):
        return W._footprint_tree(o)
    co, tri = S.tris(o)
    if not len(tri):
        raise OpError(f"{o.name} has no shape to measure distance to")
    flat = np.column_stack([co[:, :2], np.zeros(len(co))])
    return BVHTree.FromPolygons(flat.tolist(), tri.tolist()), co[:, :2].min(0), co[:, :2].max(0)


def _contacts(o, land, hang=TOUCH):
    """Places where an object stands in or on the ground: its low vertices, thinned to one per hand's breadth.

    With hang, also those that hang up to that far over the ground, if anything of it stands there."""
    got = _surface_points(o)
    if got is None:
        return None
    v = np.vstack(got)
    v = v[land.inside(v[:, 0], v[:, 1])]
    if not len(v):
        return None
    ground = land.at(land.z, v[:, 0], v[:, 1])
    gap = v[:, 2] - ground
    if gap.max() <= 0:
        return None
    if not ((gap <= TOUCH) & (gap >= -1.0)).any():
        return None
    on = v[(gap <= hang) & (gap >= -1.0)]
    _, first = np.unique(np.round(on[:, :2] / 0.1).astype(np.int64), axis=0, return_index=True)
    return on[np.sort(first)]


def _freeze(o, spec, land_made, contact):
    """The grid points around an object's feet with the height they have now."""
    x, y = _axes(spec)
    cell = spec["size"] / (spec["resolution"] - 1)
    r = max(0.35, 1.5 * cell)
    lo, hi = contact[:, :2].min(0) - r, contact[:, :2].max(0) + r
    k = np.flatnonzero(((x >= lo[0]) & (x <= hi[0]) & (y >= lo[1]) & (y <= hi[1])).ravel())
    px, py = x.ravel()[k], y.ravel()[k]
    near = np.zeros(len(k), bool)
    for part in np.array_split(contact, len(contact) // 256 + 1):
        near |= (np.hypot(px[:, None] - part[None, :, 0], py[:, None] - part[None, :, 1]) <= r).any(1)
    k = k[near]
    if len(k) > MAX_HELD:
        raise OpError(f"{o.name} stands on too much ground to hold ({len(k)} grid points, at most {MAX_HELD}); use a pad or a coarser resolution")
    return [[float(a), float(b), float(c)] for a, b, c in zip(x.ravel()[k], y.ravel()[k], land_made.ravel()[k])]


# ---------------------------------------------------------------- the plan

# What was made for a plan, kept for the apply that follows it. Every entry is filed under a digest of all it was
# made from, so an old one can never be handed out for something else.
MADE, MADE_SIZE = {}, {}
MADE_BYTES = 600_000_000


def _once(key, make):
    if key in MADE:
        MADE[key] = MADE.pop(key)  # the newest goes last
        return MADE[key]
    made = make()
    MADE[key], MADE_SIZE[key] = made, sum(v.nbytes for v in made.values() if isinstance(v, np.ndarray))  # measured once: a street of houses has thousands of parts
    while len(MADE) > 1 and sum(MADE_SIZE[k] for k in MADE) > MADE_BYTES:
        old = next(iter(MADE))
        del MADE[old], MADE_SIZE[old]
    return made



class Part:
    """One thing the world makes: what it is made from (key), how, and what became of it."""

    def __init__(self, ident, kind, key, make, label):
        self.id, self.kind, self.key, self.make, self.label = ident, kind, key, make, label
        self.made = self.whole = None  # whole: a mesh undo gives back as it was
        self.split = None  # what no longer fits if this part is kept while the rest changes
        self.write = []
        self.coated = set()  # which of its paints were written: only those are ours from then on


class Plan:
    pass


def _artists(root, wid, held, spec):
    """Visible things with a surface that the world did not make, copies of its parts among them."""
    mine = {o for got in _your_copies(wid).values() for o in got}
    sets = {o for c in bpy.data.collections if str(c.get(TAG, "")).startswith(wid + "/set.") for o in c.objects}
    out = [o for o in _scene().objects if (o.type in S.SURFACES or S.shows(o)) and (TAG not in o or o in mine) and o not in held and o not in sets
           and o.visible_get() and "bgmcp_scatter" not in o and "bgmcp_terrain" not in o and not is_scan(o, spec)]
    return out


def _part_way(ask, old, t):
    """The same request, only a share t of the way."""
    def down(v):
        return math.trunc(v * 100) / 100
    out = {}
    for key, rows in ask.items():
        if key not in M.LISTS:
            out[key] = rows
            continue
        out[key] = []
        for row in rows:
            was = next((x for x in old[key] if x["id"] == row["id"]), None)
            new = dict(row)
            if was is None or row.get("remove"):
                if was is None:
                    return None
                out[key].append(new)
                continue
            for k, v in row.items():
                if k == "shift":
                    new[k] = [down(q * t) for q in v]
                elif k == "times":
                    new[k] = {a: round(1 + down((f - 1) * t), 4) for a, f in v.items()}
                elif k in ("points", "at", "from", "to", "width", "depth", "bank", "radius") and was.get(k) is not None:
                    if isinstance(v, str) or isinstance(was[k], str):  # the name of something: there is no half way to that
                        if v != was[k]:
                            return None
                        continue
                    a, b = np.array(was[k], float), np.array(v, float)
                    if a.shape != b.shape:
                        return None
                    new[k] = np.round(a + (b - a) * t, 2).tolist()
            out[key].append(new)
    return out


def _wet_feet(spec, feet, over):
    """Where water would reach the feet of something, or run too close under it. Returns the worst of each."""
    out = {}
    if len(feet):
        d = M.land(spec, feet[:, 0], feet[:, 1])["shore"]
        i = int(d.argmin())
        if d[i] < 0.15:
            out["footing_in_water"] = (float(0.15 - d[i]), feet[i])
    if len(over):
        level = np.full(len(over), -np.inf)
        for w in M.waters(spec):
            d, h = M.shore_of(w, over[:, 0], over[:, 1], 1.0)
            level = np.where(d < 0, np.maximum(level, h), level)
        room = over[:, 2] - level
        i = int(room.argmin())
        if np.isfinite(room[i]) and room[i] < AIR:
            out["too_low_over_water"] = (float(AIR - room[i]), over[i])
    return out


def _solid(o):
    got = _surface_points(o, 400)
    return np.vstack(got) if got is not None else np.zeros((0, 3))


def _bridge_shape(spec, b):
    ends, zs = M.bridge_ends(spec, b)
    t = np.linspace(0.05, 0.95, 40)
    q = ends[0] + (ends[1] - ends[0]) * t[:, None]
    under = P.deck_height(b, ends, zs, t) - 0.3
    e = (ends[1] - ends[0]) / math.dist(*ends)
    s = np.array([-e[1], e[0]]) * b["width"] / 2
    feet = np.vstack([p + k * s for p in ends for k in (-1, 0, 1)])
    return np.column_stack([feet, np.repeat(zs, 3)]), np.column_stack([q, under])


def _work(args, force=()):
    """Everything a change would do, worked out without touching the scene."""
    p = Plan()
    p.world = _name(args, "world")
    if len(p.world) > 40:
        raise OpError("world must be at most 40 characters")
    ways = [k for k in ("spec", "change", "undo", "redo", "back_to") if args.get(k) not in (None, False)]
    if len(ways) > 1:
        raise OpError("give one of change, undo, redo or back_to")
    p.root = root = _root(p.world)
    if args.get("change") is not None and (root is None or args.get("start_over")):
        args = {**args, "spec": args["change"], "change": None}
        ways = ["spec"]
    if root is None:
        if bpy.data.collections.get(p.world):
            raise OpError(f"a collection named {p.world!r} already exists and is not an editable world; pick another name")
        if "spec" not in ways:
            raise OpError(f"there is no editable world named {p.world!r}; make one with change")
    p.book = book = _book(root) if root is not None else None
    old = book["spec"] if book else None
    p.first = copy.deepcopy(book["first"]) if book else {}
    p.blobs = dict(book["blobs"]) if book else {}
    p.promoted = copy.deepcopy(book["promoted"]) if book else {}
    p.wid = book["id"] if book else M.digest("world", p.world, args["spec"])[:12]
    ask = _without(args.get("change") or args.get("spec") or {}, args.get("without"))
    resolve = args.get("resolve") or {}
    if not isinstance(resolve, dict) or len(resolve) > 200:
        raise OpError("resolve maps a conflict's id to one of its choices")
    p.asked_for = {x["id"] for x in ask.get("layers") or [] if isinstance(x, dict) and isinstance(x.get("id"), str)} if isinstance(ask, dict) and isinstance(ask.get("layers") or [], list) else set()
    p.kept, p.step, p.to = {}, None, None  # to: the revision whose hand work comes back with it
    if "redo" in ways:
        if not book["redo"]:
            raise OpError("nothing to redo; a new change after an undo clears what was undone")
        p.step = book["redo"][-1]
        resolve = {**p.step["resolve"], **resolve}
        if p.step.get("to") in {h["revision"] for h in book["history"]}:
            p.to = p.step["to"]
            p.kept = _kept_work(book, p.to)
        spec, p.first = copy.deepcopy(p.step["spec"]), copy.deepcopy(p.step["first"])
    elif "undo" in ways or "back_to" in ways:
        past = {h["revision"]: h for h in book["history"]}
        n = args["back_to"] if "back_to" in ways else max(past, default=None)
        if n is None:
            raise OpError("nothing to undo: this is the world as it was first made. checkpoint with action undo takes back the last step in the scene, whatever it was")
        if n not in past:
            raise OpError(f"no revision {n} to go back to; there is: {', '.join(map(str, sorted(past)))}")
        p.step = past[n]
        p.kept, p.to = _kept_work(book, n), n
        spec, p.first = copy.deepcopy(p.step["spec"]), copy.deepcopy(p.step["first"])
    else:
        spec = _changed(old, ask, full="spec" in ways)
    if p.step is not None and _unknown(spec):
        raise OpError(f"that step was made with a newer version of this add-on: it has {', '.join(_unknown(spec))}, which this one does not know. Nothing was changed. Update the add-on to bring it back")
    p.way, p.resolve = ways[0] if ways else "change", dict(resolve)
    asked = set(resolve) - set(p.step["resolve"] if p.way == "redo" else {})
    for k, v in resolve.items():
        if v == "hold" and k.startswith("on:"):
            spec = _changed(spec, {"hold": [{"object": k[3:]}]})
    p.conflicts, p.notes, p.used, p.views = [], [], set(), []
    p.refs, p.seen = {}, {}  # what the plan is for: objects of the artist's, and the look of others

    def clash(ident, kind, say, choices, about=(), **more):
        got = resolve.get(ident)
        if got is not None and got in choices:
            p.used.add(ident)
            return got
        of, _sep, side = ident.rpartition(":")
        left = p.step.get("left", {}).get(of) if p.way == "undo" else None
        if got is None and left and "take" in choices and there.get(of) and side in ("shape", "place", "data", "paint", "look", "remove") and left == _left(p, there[of][0], known[of]):
            return "take"  # it came back with the step that is undone, and nobody touched it since
        if got is not None:
            raise OpError(f"{ident} can be: {', '.join(choices) or 'only fixed by changing the request'}")
        p.conflicts.append({"id": ident, "kind": kind, "say": say, "about": list(about), "choices": list(choices), **more})
        return None

    p.was = root[BOOK] if book else None
    there = _find(p.wid) if book else {}
    known = book["parts"] if book else {}
    p.formerly = None  # part id -> how this version would have made it for the description before
    p.taken_in = set()  # what the artist kept once and gives back now, as it is
    p.adopt, p.strays, p.gone = {}, [], book.get("gone", {}) if book else {}
    for ident in [i for i in there if i not in known and "#" not in i]:  # copies of a part that has been taken out: the mark came along, the part did not
        p.strays += there.pop(ident)
    if p.strays:
        p.notes.append(f"{', '.join(o.name for o in p.strays[:6])}{' and more' if len(p.strays) > 6 else ''}: copied from what is no longer part of this world, so yours. The world never moves or remakes it")
    for h in book["history"] if book and p.to is not None else ():
        for ident, note in h["kept"].items() if h["revision"] >= p.to else ():
            o = root.get(f"kept {h['revision']}/{ident}/stays") if isinstance(note, dict) and note.get("stays") else None
            if isinstance(o, bpy.types.Object) and o.users_scene and TAG not in o and ident not in there and ident not in p.adopt and ident not in known:
                p.adopt[ident] = o
                known[ident], there[ident] = copy.deepcopy(note["stays"]), [o]
    copies = _your_copies(p.wid) if book else {}
    for ident, mine in copies.items():
        if ident not in there:
            continue
        first = there[ident][0]
        top, tied = [o.name for o in mine if _on_top(o, first)], [o.name for o in mine if o.data is not None and o.data is first.data]
        p.notes.append(f"{', '.join(o.name for o in mine)}: copied from {first.name}, so yours. The world never moves or remakes it"
                       + (f". {', '.join(tied)} shares its shape with the first (a linked copy), so when that shape changes, both change; Object > Relations > Make Single User parts them" if tied else "")
                       + (f". {', '.join(top)} lies exactly on the first, so it is drawn twice in one place; ask the artist if that was meant" if top else ""))
    ground_o = there.get("ground", [None])[0]
    land_old = _land_now(ground_o, old) if ground_o is not None and old and old["size"] and ground_o.type == "MESH" else None

    # --- what stands on the ground and must keep it
    held = {}
    for h in spec["hold"]:
        o = _need(root, h["object"]) if h["frozen"] is None else _named(root, h["object"])
        if o is None:
            p.notes.append(f"{h['object']} is gone, so its ground is no longer held")
            h["gone"] = True
            continue
        held[h["object"]] = o
        p.refs[h["object"]] = o
        seen = _outline(o)
        if h["frozen"] is None or seen != h["seen"]:
            if land_old is None:
                raise OpError("make the ground first, then hold what stands on it")
            feet = _contacts(o, land_old, HANG)
            if feet is None:
                if h["frozen"] is None:
                    raise OpError(f"{o.name} does not touch the ground, so there is nothing to hold; set it down first")
                p.notes.append(f"{o.name} was moved off the ground, so its ground is no longer held")
                h["gone"] = True
                continue
            if h["frozen"] is not None:
                p.notes.append(f"{o.name} was moved or changed; the ground is now held where it stands")
            made = _values(ground_o.data, "made_z", "value", 1).astype(np.float64)
            blob = _freeze(o, spec if spec["resolution"] == old["resolution"] and spec["size"] == old["size"] else old, made, feet)
            h["seen"], h["frozen"] = seen, M.digest(blob)
            p.blobs[h["frozen"]] = blob
    spec["hold"] = [h for h in spec["hold"] if not h.pop("gone", False)]
    p.spec = spec

    A.look(p, old, clash)

    # --- can the water go where it is asked to
    if spec["size"] and (old is None or any(spec[k] != old[k] for k in ("streams", "ponds", "bridges", "ground", "hills", "hold", "seed", "springs", "dams", "falls"))):
        things = []
        for h in spec["hold"]:
            o = held[h["object"]]
            feet = _contacts(o, land_old) if land_old is not None else None
            things.append((o.name, "on:" + h["object"], np.zeros((0, 3)) if feet is None else feet, _solid(o), old))
        for b in spec["bridges"]:
            was = next((x for x in old["bridges"] if x["id"] == b["id"]), None) if old else None
            things.append((b["id"], "water:" + b["id"], *_bridge_shape(spec, b), old if was == b else None))
        for name, ident, feet, over, before in things:
            bad = _wet_feet(spec, feet, over)
            had = _wet_feet(before, feet, over) if before else {}
            for kind, (short, where) in bad.items():
                if kind in had and had[kind][0] >= short - 1e-3:
                    continue
                more = {}
                if old and "change" in ways:
                    lo, hi = 0.0, 1.0
                    for _ in range(12):
                        mid = (lo + hi) / 2
                        part = _part_way(ask, old, mid)
                        if part is None:
                            break
                        try:
                            trial = _changed(old, part)
                        except OpError:
                            hi = mid
                            continue
                        b = next((x for x in trial["bridges"] if x["id"] == name), None)
                        f, v = _bridge_shape(trial, b) if ident.startswith("water:") and b else (feet, over)
                        lo, hi = (lo, mid) if _wet_feet(trial, f, v) else (mid, hi)
                    if lo > 0.02 and part is not None:
                        more["instead"] = _part_way(ask, old, lo)
                        more["share_possible"] = round(lo, 3)
                text = (f"{name}: a footing at ({where[0]:.2f}, {where[1]:.2f}) would stand in the water, {short:.2f} m too close" if kind == "footing_in_water"
                        else f"{name}: only {AIR - short:.2f} m between the water and its underside at ({where[0]:.2f}, {where[1]:.2f}); {AIR} m is wanted")
                clash(f"{ident}:{kind}", kind, text, ["allow"], [name], at=[round(float(v), 3) for v in where], short_by_m=round(short, 3), **more)

    # --- parts, in the order they depend on each other
    parts = []
    base = [M.VERSION, spec["seed"], spec["ground"], spec["hills"]]
    if spec["size"]:
        gkey = M.digest(base, [spec[k] for k in ("size", "resolution", "center", "season", "pads", "paths", "ponds", "streams")],
                        [[b[k] for k in ("id", "from", "to", "width")] for b in spec["bridges"]], [[h["frozen"], h["margin"]] for h in spec["hold"]], *([k, spec[k]] for k in M.KITS if spec[k]), *M.palette(spec))
        parts.append(Part("ground", "ground", gkey, None, "ground"))
        flow = {w["id"]: w for w in M.waters(spec)}
        for r in spec["ponds"] + spec["streams"]:
            seen = river_math.seen(flow[r["id"]], flow.values()) if "points" in r and (spec["dams"] or any(p.get("on") == r["id"] for p in spec["ponds"])) else None
            look = [L.VERSION, M.land_key(spec)] if L.of(spec) else []  # its depth is that of the bed
            hidden = [] if seen is None or seen.all() else [seen]  # by a pond, a lake or the wall that holds it
            parts.append(Part(r["id"] + ".water", "mesh", M.digest(base, r, spec["ponds"], *hidden, *look), lambda r=r, s=seen: P.water(flow[r["id"]], s, spec, list(flow.values())), r["id"] + " water"))
        for b in spec["bridges"]:
            ends, zs = M.bridge_ends(spec, b)
            memo = {}

            def timber(name, b=b, ends=ends, zs=zs, memo=memo):
                if not memo:
                    memo.update(P.bridge(b, ends, zs, spec["seed"]))
                return memo[name]
            for name in ("deck", "frame", *(("rail_left", "rail_right") if b["rails"] else ())):
                parts.append(Part(f"{b['id']}.{name}", "mesh", M.digest(M.VERSION, spec["seed"], b, zs), lambda n=name, f=timber: f(n), f"{b['id']} {name.replace('_', ' ')}"))
    for k, kit in M.KITS.items():
        if spec[k]:
            parts += [Part(ident, "mesh", key, make, label) for ident, key, make, label in kit.parts(spec)]
    if spec["light"]:
        parts.append(Part("light.sun", "lamp", M.digest(M.VERSION, spec["light"], spec["center"], spec["size"]), lambda: _sun(spec), "sun"))
        if spec["light"]["sky"]:
            parts.append(Part("light.sky", "sky", M.digest(M.VERSION, spec["light"]), lambda: {"at": [0, 0, 0]}, "sky"))
    p.leave = leave = _left_alone(args, there, known, parts, spec)
    p.parts = parts
    for part in parts if book else ():
        if part.id in known:
            continue
        if part.id in p.gone and part.id not in force:  # it had been deleted by hand before a change took it out of the description
            known[part.id] = copy.deepcopy(p.gone[part.id])
            continue
        yours = _left_standing(p, part.id) if p.way in ("change", "redo") and part.id not in force else None
        if yours is not None and clash(f"{part.id}:stands", "yours_stands", f"{yours[1].name}, which you kept when it was no longer wanted, stands where this change needs {part.id}. With keep yours is that part again, with take a new one is made beside it", ["keep", "take"], [part.id]) == "keep":
            p.adopt[part.id], known[part.id], there[part.id] = yours[1], yours[0], [yours[1]]
            p.taken_in.add(part.id)
    p.actions = []
    p.force = force

    # --- ground
    land = None
    if spec["size"]:
        g = parts[0]
        rec = known.get("ground")
        o = _one(p, "ground", there, clash)
        if rec and o is None and "ground" not in force and not any(c["id"].startswith("ground:") for c in p.conflicts):
            raise OpError("the world's ground was deleted; bring it back with world_own reset ground, or undo in Blender")
        if o is not None and land_old is None:
            raise OpError(f"{o.name} was remeshed or cut, so its grid is gone. Use world_own detach to keep it as your own object, then reset ground for a new one")
        cur = _now(o, "ground") if o is not None else None
        g.current = cur
        if o is not None and cur["place"] != rec["base"]["place"]:
            raise OpError(f"{o.name} was moved or turned. The rest of the world is measured from it: put it back, or set center in the description")
        same_grid = old and all(old[k] == spec[k] for k in ("size", "resolution", "center"))
        if o is not None and g.key == rec["key"] and "ground" not in force:
            land = land_old
        else:
            progress("shaping the ground")
            x, y = _axes(spec)
            m = _once(M.land_key(spec), lambda: M.land_grid(spec, x, y))
            z = m["z"].ravel()
            for h in spec["hold"]:
                z = M.hold(z, x.ravel(), y.ravel(), p.blobs[h["frozen"]], h["margin"])
            made = z.astype(np.float32)  # what you sculpted is kept as a difference in double precision, so going back gives the same bytes
            n = len(made)
            mine, own_paint, then = np.zeros(n), None, _ground_then(p)
            if o is not None and same_grid and ("ground", "shape") not in force and "ground" not in force:
                me = o.data
                mine = _sculpted(me)
                if then is not None and p.step["resolve"].get("ground:sculpt") == "take":
                    let_go = then["hit"][mine[then["hit"]] == 0]
                    mine[let_go] = then["mine"][np.isin(then["hit"], let_go)]
                if mine.any():
                    dive = (mine != 0) & (m["shore"].ravel() < 0) & (land_old.shore.ravel() >= 0)
                    if dive.any():
                        i = np.flatnonzero(dive)[np.abs(mine[dive]).argmax()]
                        got = clash("ground:sculpt", "sculpt_in_water", f"{int(dive.sum())} points you sculpted would now lie in the water, the most at ({x.ravel()[i]:.1f}, {y.ravel()[i]:.1f})",
                                    ["keep", "take"], ["ground"], at=[float(x.ravel()[i]), float(y.ravel()[i])])
                        if got == "take":
                            mine[dive] = 0
                    p.notes.append(f"{int((mine != 0).sum())} sculpted ground points kept")
            if o is not None and same_grid and "ground" not in force:
                c, was_c = _values(o.data, "ground", "color", 4), _values(o.data, "made_c", "color", 4)
                if c is not None and was_c is not None and not np.array_equal(c, was_c):
                    hit = (c != was_c).reshape(-1, 4).any(1)
                    own_paint = (hit, c.reshape(-1, 4)[hit])
                    p.notes.append(f"{int(hit.sum())} painted ground points kept")
            if o is not None and not same_grid and (cur["shape"] != "as made" or o.data.shape_keys):
                got = clash("ground:shape", "edited", "the ground was sculpted by hand, and another size, center or resolution makes a new grid", ["take"], ["ground"])
            if o is not None and not same_grid and then is not None and then["hit"].max(initial=0) < n and then["paint"].max(initial=0) < n:
                mine[then["hit"]] = then["mine"]  # a new grid had let it go
                if len(then["paint"]):
                    own_paint = (np.isin(np.arange(n), then["paint"]), then["painted"])
            total = (made + mine).astype(np.float32).reshape(m["z"].shape)
            land = Land(spec, total.astype(np.float64), *(m[k].astype(np.float32).astype(np.float64) for k in ("shore", "path")))  # as precise as the mesh keeps it, so a later look finds the same
            col = np.ones((n, 4), np.float32)
            look = _once(M.digest("colour", M.VERSION, spec["seed"], spec["season"], spec["center"], land.z, land.shore, land.path, *M.palette(spec)),
                         lambda: {"c": M.ground_colour(spec, x, y, land.z, land.shore, land.path, land.slope)})
            col[:, :3] = look["c"].reshape(-1, 3)
            slope = land.slope.astype(np.float32).ravel()
            if then is not None and len(then["near"]) and then["near"].max() < n:
                was = np.zeros(n)
                was[then["hit"]] = then["mine"]
                same = ~_around(was != mine, spec["resolution"])[then["near"]]
                col[then["near"][same]], slope[then["near"][same]] = then["colour"][same], then["slope"][same]
            shown = col.copy()
            if own_paint:
                shown[own_paint[0]] = own_paint[1]
            g.made = {"z": total.ravel(), "made_z": made, "mine_z": mine.astype(np.float32), "mine_lo": (mine - mine.astype(np.float32)).astype(np.float32), "made_c": col, "ground": shown, "shore": m["shore"].astype(np.float32).ravel(),
                      "path": m["path"].astype(np.float32).ravel(), "slope": slope}
            if o is None:
                g.write = ["new"]
            else:
                g.write = [k for k, same in (("shape", same_grid and np.array_equal(_rest(o.data)[2::3], g.made["z"]) and np.array_equal(_values(o.data, "shore", "value", 1), g.made["shore"])),
                                             ("paint", same_grid and np.array_equal(_values(o.data, "ground", "color", 4), shown.ravel()))) if not same]
                if not same_grid:
                    g.write = ["new mesh"]
            p.actions.append((g, o))
            if land_old is not None:
                _ask_about_what_stands(p, root, held, land_old, land, clash)
    p.land, p.land_was, p.moved_by_hand = land, land_old, None
    if p.way in ("undo", "back_to") and land is not None and ground_o is not None and spec["layers"]:
        then, own = _ground_then(p), p.actions[0][0].made if p.actions and p.actions[0][0].kind == "ground" else None
        mine = own["mine_z"].astype(np.float64) + own["mine_lo"] if own else _sculpted(ground_o.data)
        p.moved_by_hand = mine != 0
        if then is not None and then["hit"].max(initial=0) < len(mine):
            was = np.zeros(len(mine))
            was[then["hit"]] = then["mine"]
            p.moved_by_hand = mine != was

    for k, kit in M.KITS.items():
        if spec[k] or old and old[k]:
            kit.look(p, old, held, clash)
    if old and L.of(spec) and not L.of(old) and any(old[k] for k in ("ponds", "streams", "springs", "dams")):
        p.notes.append("the water of this world gets the newer look, which you can see into. Changes made by hand to its old water material stay on that material and are not carried over")

    # --- layers
    p.canopy = []
    for layer in spec["layers"]:
        host = next((x for x in spec["layers"] if x["id"] == layer.get("under")), None)
        if layer.get("under") and (host is None or host["kind"] not in G.TREES or host is layer):
            raise OpError(f"layers[{layer['id']}].under must be the id of a layer of trees in this world; it has: {', '.join(x['id'] for x in spec['layers'] if x['kind'] in G.TREES and x is not layer) or 'none'}")
    for layer in F.in_order(spec["layers"]):
        wish, layer = layer, M.as_thick(spec, layer)
        want = (wish["density"] or 0) * ((spec.get("style") or {}).get("density") or 0)
        if want > (layer["density"] or 0) * 1.01 and (old is None or old.get("style") != spec.get("style") and (old.get("style") or {}).get("density") != spec["style"]["density"] or wish not in old["layers"]):
            p.notes.append(f"{layer['id']} stand as thick as they can {layer['spacing']:g} m apart: {layer['density']:.2g} per square metre instead of {want:.2g}. A smaller spacing of the layer makes room for more")
        _layer_parts(p, layer, land, there, known, clash, resolve, force)
        F.stand(p, layer, there)

    for k, kit in M.KITS.items():
        if hasattr(kit, "after") and spec[k]:
            kit.after(p, old, there, clash)

    # --- everything that is a plain mesh or a layer: three-way comparison
    passed = set(p.step.get("passed", [])) if p.way in ("undo", "redo") else set()  # what the change itself did not write
    since = [h for h in book["history"] if h["revision"] >= p.to] if p.way != "undo" and p.to is not None else []  # a way back, or the same done again
    whole = {i for i in known if since and all("wrote" in h and i not in h["wrote"] for h in since)}  # the mesh is the one it was then, whatever was asked for in between
    as_it_was = {i for i in known if since and all("painted" in h and i not in h["painted"] for h in since)}  # its colours too
    for part in p.parts:
        if part.kind == "ground":
            continue
        rec = known.get(part.id)
        if part.kind == "sky":
            _plan_sky(p, part, rec, clash, part.id in force)
            continue
        o = _one(p, part.id, there, clash)
        part.current = _now(o, part.kind) if o is not None and part.kind != "copy" else None
        forced = part.id in force or any(isinstance(f, tuple) and f[0] == part.id for f in force)
        if o is None and rec and not forced:
            if not any(c["id"] == part.id + ":copies" for c in p.conflicts):
                p.notes.append(f"{part.id} was deleted by hand and stays deleted")
            continue
        owed = [] if o is None or not rec or part.kind not in ("mesh", "lamp") else [k for k in (("shape", "place") if part.kind == "mesh" else ("place", "look")) if (_comes_back(p, part.id, k, rec["base"][k]) if part.current[k] == rec["base"][k] else p.way == "undo" and (k in p.step.get("gave", {}).get(part.id, ()) or k == "shape" and (p.step["kept"].get(part.id) or {}).get("behind")))]
        # Kept once for what is on it, it has stood since in the shape an earlier description gave it. A way back gives it the one it had then.
        adrift = (p.way == "back_to" or p.way == "redo" and "to" in p.step) and o is not None and "lies" in (rec or {}) and part.kind == "mesh" and part.id not in whole and part.current["shape"] == rec["lies"] != rec["base"]["shape"]
        owed += ["shape"] * (adrift and "shape" not in owed)
        if "shape" not in owed and part.id in whole and part.id not in as_it_was and o is not None and (_comes_back(p, part.id, "shape", None) or {}).get("shape"):  # only its colours were written since, and what it wore then was kept
            owed.append("shape")
        kept = o is not None and rec and not forced and part.id not in leave and p.kept.get(part.id, {}).get("object")
        if o is not None and rec["key"] == part.key and not forced and not owed and not kept:
            continue
        if part.made is None and part.kind != "copy":
            part.made = _once(part.key + part.id, part.make)
        if kept and _other_object(p, part, o, rec, clash):
            part.instead, o = o, None
        elif kept and rec["key"] == part.key and not owed:
            continue
        if part.kind == "copy":
            part.write = ["new"] if o is None else ["source"]
            p.actions.append((part, o))
            continue
        if o is not None and rec and part.id not in force and (part.id, "shape") not in force:
            _with_cuts(p, part, o, rec, old)
        new = _base(part)
        if o is not None and _as_before(p, part, rec, new, old, o.data):
            part.older, new = rec["base"]["shape"], {**new, "shape": rec["base"]["shape"]}
        if o is not None and "grown" in rec and not forced and new["place"] == rec["base"]["place"] and getattr(_as_grown(p, part, rec, old), "key", None) == part.key:
            p.actions.append((part, o))  # it was kept as it is all along, and that is what is wanted again
            continue
        if part.id in p.taken_in:
            p.actions.append((part, o))
            continue
        if part.id in leave and o is not None:
            if any(new[k] != rec["base"][k] for k in new):
                p.notes.append(f"{part.id} is left as it is, as you asked" + (f". {part.split}" if part.split else ""))
            p.actions.append((part, o))
            continue
        if o is None:
            part.write = ["new"]
            if part.kind in ("mesh", "lamp"):
                part.returns = {k: x for k in (("shape", "place") if part.kind == "mesh" else ("place", "look")) for x in [_comes_back(p, part.id, k, new[k])] if x}
            p.actions.append((part, None))
            continue
        for side in ("place", "look") if part.kind == "lamp" else ("shape", "place"):
            if side == "shape" and part.kind == "mesh" and part.id in whole and new[side] != rec["base"][side] and not forced and side not in owed and not getattr(part, "merged", False):
                part.stood = True
                continue
            if new[side] == rec["base"][side] and not forced and side not in owed or f"{part.id}:{side}" in passed and not (p.way == "undo" and (p.step["kept"].get(part.id) or {}).get(side)):
                continue
            if side == "shape" and getattr(part, "whole", None) is not None:
                part.write.append("give back shape")
                continue
            edited = part.current[side] != rec["base"][side] and not (adrift and side == "shape")
            stayed = side == "shape" and part.current[side] == rec.get("lies")
            back = _comes_back(p, part.id, side, new[side]) if part.kind in ("mesh", "lamp") else None
            if back and back.get("object") and (part.kind == "lamp" or "leaf" in part.made):
                back = None  # the leaves it had are on the tree that was taken out
            if edited and back and side == "shape" and part.kind == "mesh" and isinstance(was := _kept_mesh(p, back), bpy.types.Mesh) and M.digest(_rest(was), *_faces(was)) == part.current[side]:
                edited = False  # the same work, in the colours it had then
            mine = bool({side, "paint"} & set(rec.get("protect", []))) if back and side == "shape" else side in rec.get("protect", [])
            if edited and side == "shape" and getattr(part, "merged", False):
                edited = False  # what was done by hand is already in it
                if part.made.get("still"):
                    continue
                if part.kind == "mesh" and part.current[side] != rec.get("wrote"):
                    back = None  # pruned again since: undo makes the tree again around all of it
            fixed = o.hide_select or side == "place" and any((*o.lock_location, *o.lock_rotation, *o.lock_scale))
            if forced and (part.id in force or (part.id, side) in force):
                if part.current[side] != new[side]:
                    part.write.append(side)
            elif new[side] == rec["base"][side] and side not in owed:
                continue
            elif edited or mine or fixed:
                choices = ["keep", "take"] + (["carry"] if side == "place" and edited and o.parent is None else [])
                got = clash(f"{part.id}:{side}", "edited" if edited else "protected" if mine else "locked",
                            f"{o.name}: its {side} was {'kept as it is when the way it is built changed' if edited and stayed else 'changed by hand' if edited else 'protected' if mine else 'locked in Blender'}, and this change would make it again" + (f". With keep, {part.split}" if part.split and side == "shape" else ""), choices, [part.id])
                if got in ("take", "carry"):
                    part.write.append("carry" if got == "carry" else "give back " + side if back else side)
            else:
                part.write.append("give back " + side if back else side)
            if back and "give back " + side in part.write:
                part.returns = {**getattr(part, "returns", {}), side: back}
        if part.kind == "mesh" and (forced or part.id not in as_it_was):
            _plan_paint(p, part, o, rec, new, clash, passed)
        if "flow" in (part.made or {}) and "shape" not in part.write and _deeper(o, part.made):
            part.write.append("depth")  # the bed under it moved; the surface itself stays as it is
        if "shape" not in part.write and _other_times(o, part.made):
            if part.current["shape"] == new["shape"]:
                part.write.append("times")  # the way is the same, only when each of them is where on it is not
            else:  # the tables belong to the way that would have been made: on another one they point the wrong way
                p.notes.append(f"{part.id} was changed by hand and is kept, so what moves along it keeps its old times too. To take the new ones: world_own reset {part.id}")
        if "fresh" in (part.made or {}):  # new leaves on the mesh as it is: only what was painted on the old ones is lost
            if part.made["painted"] and "shape" in part.write and not forced and clash(f"{part.id}:data", "edited", f"{o.name} gets other leaves, which would drop the colours you painted on them", ["keep", "take"], [part.id]) == "keep":
                part.write.remove("shape")
        elif "shape" in part.write and part.kind == "mesh" and _in_place(o.data, part.made) and o.data.shape_keys:
            p.notes.append(f"{o.name}: your shape keys ({', '.join(b.name for b in o.data.shape_keys.key_blocks[:6])}) are kept, moved along with the new shape")
        elif part.kind == "mesh" and "give back shape" in part.write:
            was = _kept_mesh(p, part.returns["shape"])
            extra = _not_on(p, o.data, was, rec) if isinstance(was, bpy.types.Mesh) else []
            extra += _said_slots(x for x in _own_slots(o) if x not in part.returns["shape"].get("slots", _own_slots(o)))
            if extra and clash(f"{part.id}:data", "edited", f"{o.name} gets back the shape you had given it, which would drop what you added since: {', '.join(extra)}", ["keep", "take"], [part.id]) == "keep":
                part.write.remove("give back shape")
        elif "shape" in part.write and (part.kind == "layer" or part.kind == "mesh" and not _in_place(o.data, part.made)):
            extra = _added(p, o, rec) + [x for x in _painted_by_hand(p, part, o) if not _repainted(o.data, rec)] if part.kind == "mesh" else _artist_data(o.data)
            if extra and not forced:
                got = clash(f"{part.id}:data", "edited", f"{o.name} gets {'its plants placed again' if part.kind == 'layer' else 'another number of vertices'}, which would drop what you added to it: {', '.join(extra)}", ["keep", "take"], [part.id])
                if got == "keep":
                    part.write.remove("shape")
        if {"place", "carry"} & set(part.write) and "at" in rec and part.made.get("at") is not None:
            along, far = [c.name for c in o.children if TAG not in c and c.users_scene], float(np.linalg.norm(np.subtract(part.made["at"], rec["at"])))
            if along:
                p.notes.append(f"{', '.join(along[:5])} hangs on {o.name}, which moves {far:.2f} m or turns, so it goes along")
        p.actions.append((part, o))

    for layer in spec["layers"]:
        if old and p.way == "change" and F.is_tree(layer) and layer["id"] not in force:
            _still_clear(p, layer, ask, there, clash)

    # --- parts that are no longer wanted
    p.remove, p.worth = [], set()
    want = {x.id for x in p.parts}
    for ident, rec in known.items():
        if ident in want:
            continue
        got = there.get(ident, [])
        for o in got[:1]:
            why = _all_worth(p, ident, o, rec)
            choice = "take"
            if ident in (next((h for h in book["history"] if p.way != "undo" and h["revision"] == p.to), p.step or {}).get("adopted") or ()):  # it stood here as yours, and the step that is taken back or done again took it in
                choice = "keep"
            elif why:
                p.worth.add(ident)
                choice = clash(f"{ident}:remove", "removing_your_work", f"{o.name} would be removed, but {why}", ["keep", "take"], [ident])
            elif rec["kind"] == "mesh" and rec.get("maker", 1) != M.MADE_BY:  # it can not be made again as it is, so undo needs the thing itself
                p.worth.add(ident)
            p.remove.append((ident, o, choice))
            p.strays += copies.get(ident, [])
        if not got:
            choice, w = "take", _scene().world
            if ident == "light.sky" and w is not None and _sky_then(p)[0] == "same":  # the step that comes back out took it in as it was
                choice = "keep"
            elif ident == "light.sky" and w is not None and w.get(TAG) == f"{p.wid}/light.sky" and _sky_touched(w, rec["base"], book["spec"]):
                choice = clash("light.sky:remove", "removing_your_work", f"{w.name} would be removed, but you changed it by hand", ["keep", "take"], [ident])
            p.remove.append((ident, None, choice))
    for kit in M.KITS.values():
        if hasattr(kit, "gone"):
            kit.gone(p)
    if "ground" in leave and any(x.id == "ground" and x.write for x, _o in p.actions):
        raise OpError("this change needs to move the ground, which you asked to leave alone")
    unused = asked - p.used - {k for k, v in resolve.items() if v == "hold"}
    if unused:
        p.notes.append(f"resolve named {', '.join(sorted(unused))}, which is not a conflict here")

    # --- a digest of all of it: what was asked, what is there now, what would happen
    p.create = [x.id for x, o in p.actions if "new" in x.write]
    p.update = {x.id: list(x.write) for x, o in p.actions if x.write and "new" not in x.write}
    p.rekey = {x.id: x.key for x, _o in p.actions if not x.write}
    for k, kit in M.KITS.items():
        if hasattr(kit, "marks") and (spec[k] or old and old[k]):  # what its last step will write on a part it does not make
            for ident, what in kit.marks(p, there):
                if ident in leave and ident not in p.create:
                    raise OpError(f"this change needs new {what} in the {ident}, which you asked to leave alone")
                if ident not in p.create:
                    p.update.setdefault(ident, []).append(what)
    state = {i: [[o.name, _now(o, known[i]["kind"]) if i in known and known[i]["kind"] != "copy" else "", _keys_now(o.data) if o.type == "MESH" else "", *_own_slots(o)] for o in got] for i, got in there.items() if "#" not in i}
    shot = [[c.name, f, np.array(m, np.float32).tolist(), round(longer, 5)] for c, f, m, longer in p.views] if any(k.startswith("view:") for k in p.used) else ""
    p.digest = M.digest(M.VERSION, shot, p.wid, book["revision"] if book else 0, spec, p.first, p.promoted, resolve, state, p.create, p.update, sorted(i for i, _o, _c in p.remove),
                        p.conflicts, {**{k: _outline(o) for k, o in sorted(p.refs.items())}, **p.seen}, sorted(leave), p.way, [(p.step or {}).get(k) for k in ("revision", "weather")], [_sky_look(_scene().world), _sky_full(_scene().world) if _scene().world else ""] if spec["light"] or "light.sky" in known else "", *([Y.sliders(p.wid) if p.step else Y.by_hand(p.wid)] if spec.get("weather") or (old or {}).get("weather") else []))
    for part, o in p.actions:
        if part.kind == "mesh" and {"shape", "paint"} & set(part.write) and o is not None and o.data.users > 1 and _in_place(o.data, part.made):
            also = [x.name for x in bpy.data.objects if x.data is o.data and TAG not in x and x.users_scene]
            if also:
                p.notes.append(f"{', '.join(also[:6])} has the same mesh as {o.name}, so it changes too. Object > Relations > Make Single User parts them")
    p.notes += Y.notes(p, old, spec, there)
    again = [x.id for x, o in p.actions if o is not None and x.kind == "mesh" and "shape" in x.write and not hasattr(x, "older") and known[x.id].get("maker", 1) != M.MADE_BY and "fresh" not in (x.made or {})]
    if again:
        p.notes.append(f"{len(again)} part{'s' * (len(again) > 1)} made by an earlier version of this add-on ({', '.join(again[:4])}{' and more' if len(again) > 4 else ''}) will be made again the way this version makes them. Undo brings back exactly what is there now")
    _reasons(p, old)
    p.empty = not (p.create or p.update or p.remove) and book is not None and spec == old and p.first == book["first"] and p.promoted == book["promoted"] and p.way not in ("undo", "redo") and not p.adopt and not Y.differs(p)
    return p


def _painted(made):
    """The colours and materials of a part as its maker gave them. None for what has no colours of its own."""
    return M.digest(made["tint"], made["slot"], made["mats"], *(made[k] for k in ("shade", "cover") if k in made)) if "tint" in made and "depth" not in made else None


def _plan_paint(p, part, o, rec, new, clash, passed):
    """Colours and materials that change while the shape does not. What somebody painted stays, and that is said."""
    made, want = part.made, _painted(part.made)
    if want is None or rec.get("paint") == want or {"shape", "give back shape"} & set(part.write) or new["shape"] != rec["base"]["shape"] and not hasattr(part, "stood") or f"{part.id}:paint" in passed:
        return
    if made.get("still") or "fresh" not in made and not _in_place(o.data, made):
        return
    if not hasattr(part, "stood") and rec.get("wears") and rec["wears"] != rec.get("meant", rec["wears"]) and rec["wears"] != _dress_of(made):
        p.notes.append(f"{o.name} was kept as it is when the way it is built changed, so it takes no part in this one. To make it as described: world_own reset {part.id}")
        return
    if "paint" not in rec and rec.get("maker", 1) != M.MADE_BY and p.book and _made_now(p, part.id, p.book["spec"])[1] == want:
        return  # the change asks for no other colours: those of an earlier version stay
    now = _values(o.data, "tint", "color", 4)
    if made.get("painted"):  # new leaves would take the paint of the old ones with them
        p.notes.append(f"{o.name} keeps the colours you painted on its leaves")
        return
    cut = "fresh" in made  # its wood is no longer what was made, so only its leaves can be told
    ours, wears = cut or _tint_is_ours(p, part, {"tint": now} if now is not None else {}, o.data), _slots(p, part, o.data, made) is not None or _misplaced(p, part, o.data)
    coats = {k: _values(o.data, k, "color", 4) for k in COATS if k in made and _carries(o.data, k, "color", 4)} if not cut else {}
    if any(not _coat_is_ours(p, part, k, v) for k, v in coats.items()):
        p.notes.append(f"{o.name} keeps what you painted over its colours")
    fresh = cut or ("paint" in rec if now is None else not _same_tint(o.data, made, 0 if "paint" in rec else 0.004))  # colours it has already are not written: undo would take them away
    if not ours and fresh:
        p.notes.append(f"{o.name} keeps {'your data called tint, where its own colours were' if _in_its_place(o.data, 'tint') else 'the colours you painted on it'}")
    if not (ours and fresh or wears or any(_coat_is_ours(p, part, k, v) and not _same_coat(k, v, made[k]) for k, v in coats.items())):
        return
    held = "protected" if {"shape", "paint"} & set(rec.get("protect", [])) else "locked" if o.hide_select else None
    if held and clash(f"{part.id}:paint", held, f"{o.name} is {held if held == 'protected' else 'locked in Blender'}, and this change would give it other colours", ["keep", "take"], [part.id]) != "take":
        return
    part.write.append("paint")


def _dress_of(made):
    """Which materials the maker of a part names, and on which faces."""
    return M.digest(list(made["mats"]), np.asarray(made["slot"], np.int32)) if "slot" in made else None


def _slots(p, part, me, made):
    """The materials a part should wear: this world's own as its maker names them, an artist's where they put one. None if it wears them."""
    has, out, more = list(me.materials), [], []
    given = _known(p, part).get("slots", len(has))  # so many were the world's: one behind them was added, and takes the place of none
    for i in range(max(len(has), len(made["mats"]))):
        m = has[i] if i < len(has) else None
        role = _role(p, m)
        own = role is not None
        if i < len(made["mats"]) and (i >= min(len(has), given) or own):
            out.append(m if role == made["mats"][i] else made["mats"][i])
            if i < len(has) and not own:
                more.append(m)
        elif not own:
            out.append(m)
    out += more
    return None if out == has else out


def _misplaced(p, part, me):
    """Whether faces wear another of this world's materials than their maker gives them now, although the list of materials is the same."""
    made, rec = part.made, _known(p, part)
    if "slot" not in made or len(made["slot"]) != len(me.polygons) or "faces" not in rec:
        return False
    at = _faces_worn(me)
    return rec["faces"] == M.digest(at) and not np.array_equal(at, made["slot"])


def stays(p, part, o):
    """Whether the shape of a part stays as it is in the scene, although this change would make another: the artist left it out, or keeps their own."""
    rec = p.book["parts"].get(part.id) if p.book else None
    if o is None or rec is None or {part.id, (part.id, "shape")} & set(p.force):
        return False
    if part.id in p.leave or rec["key"] == part.key:
        return True
    return p.resolve.get(f"{part.id}:shape") == "keep" and ("shape" in rec.get("protect", []) or o.hide_select or _now(o, part.kind)["shape"] != rec["base"]["shape"])


def _as_grown(p, part, rec, old):
    """The plant a part was when it was last written: what a later description says of it, it may never have become."""
    layer = next((x for x in old["layers"] if x["id"] == getattr(part, "grown", None)), None) if old else None
    if layer is None or layer["kind"] is None:
        return None
    held = rec.get("grown")
    held = held[:3] if held and held[3] == rec["key"] else None  # not where an older add-on has made it again since
    how, look, names = held if held else (F.recipe(old, layer, int(part.id.rpartition(".")[2])), layer["look"], M.palette(old))
    was = _in_palette({"style": {"palette": names[0]}} if names else {}, Part(part.id, "mesh", F.key({**layer, "look": look}, how), lambda: F.grow(how), part.label))
    if not held and was.key != rec.get("key"):
        return None
    was.how = [how, look, names]
    return was


def _with_cuts(p, part, o, rec, old):
    """Leave what was pruned pruned: if only the leaves of a tree change, put the new ones on the wood as it is now."""
    layer = next((x for x in old["layers"] if x["id"] == getattr(part, "grown", None)), None) if old else None
    if layer is None or not F.is_tree(layer) or "leaf" not in part.made or part.current.get("shape") == rec["base"].get("shape"):
        return
    was = _as_grown(p, part, rec, old)
    if was is None:
        return
    got = F.with_cuts(o.data, _once(was.key + part.id, was.make), part.made)
    if got is not None:
        part.made, part.merged = got, True
        if got["touched"]:
            p.notes.append(f"{o.name} keeps what you cut or moved")


def _without(ask, names):
    """A request less the parts of it the artist turned down."""
    if not names:
        return ask
    if not isinstance(names, list) or not isinstance(ask, dict):
        raise OpError("without must list ids or settings from the change")
    out = {k: list(v) if k in M.LISTS and isinstance(v, list) else v for k, v in ask.items()}
    for n in names:
        found = out.pop(n, None) is not None if n not in M.LISTS else False
        for k in M.LISTS:
            if k in out:
                rows = [x for x in out[k] if not isinstance(x, dict) or x.get("id") != n]
                found |= len(rows) != len(out[k])
                out[k] = rows
        if not found:
            raise OpError(f"{n!r} is not in this change")
    return out


def _left_alone(args, there, known, parts, spec):
    """Ids of the parts a request must not write."""
    names = args.get("leave") or []
    if not isinstance(names, list) or any(not isinstance(n, str) for n in names):
        raise OpError("leave must list parts or objects")
    every = set(known) | {x.id for x in parts} | {x["id"] for x in spec["layers"]}
    out = set()
    for n in names:
        o = bpy.data.objects.get(n)
        own = {i for i, got in there.items() if o in got} if o is not None else set()
        hit = {i for i in every if i == n or i.startswith(n + ".")} | own
        if not hit:
            raise OpError(f"{n!r} is not a part of this world; it has: {', '.join(sorted(every))}")
        out |= hit
    if args.get("only_selected"):
        out |= {i for i, got in there.items() if i in known and not any(o.name in bpy.context.view_layer.objects and o.select_get() for o in got)}
    return out


def _reasons(p, old):
    """Why each part changes: the things in the request it follows from."""
    p.because = {}
    changed = set()
    if old:
        for k in ("seed", "season", "light", "ground", "hold", "style"):
            if p.spec.get(k) != old.get(k):
                changed.add(k)
        for k in M.LISTS:
            a, b = ({x["id"]: x for x in s[k]} for s in (old, p.spec))
            changed |= {i for i in a.keys() | b.keys() if a.get(i) != b.get(i)}
    else:
        return
    land = {x["id"] for k in ("hills", "pads", "paths", "ponds", "streams", "bridges", *M.KITS) if k != "rings" for s in (old, p.spec) for x in s[k]} | {"seed", "season", "ground", "hold", "style"}
    for i in p.create + list(p.update):
        own = i.split(".")[0]
        if i == "ground":
            why = changed & land
        elif own in changed:
            why = {own}
        else:
            why = {"ground"} if set(p.update.get("ground", [])) - {"openings"} and own != "light" else set()
            why |= changed & {x["id"] for x in p.spec["layers"] if x["kind"] in G.TREES} if any(x["id"] == own and F.wild(x) for x in p.spec["layers"]) else set()
            why |= changed & {"seed", "season", "style"} | {b["id"] for b in p.spec["bridges"] if b["id"] in changed}
        p.because[i] = sorted(why - ({"ground"} if i == "ground" and "ground" not in changed else set()))


# ---------------------------------------------------------------- light

def _sun(spec):
    q = spec["light"]
    e, a, w = math.radians(q["elevation"]), math.radians(q["direction"]), q["warmth"]
    to = mathutils.Vector((math.cos(e) * math.sin(a), math.cos(e) * math.cos(a), math.sin(e)))
    at = mathutils.Vector((*spec["center"], 0)) + to * max(20.0, (spec["size"] or 40) * 0.6)
    return {"set": np.array([*at, *to.to_track_quat("Z", "Y").to_euler(), 1, 1, 1], np.float32), "at": list(at), "look": np.array([q["strength"], 1.0, 0.97 - 0.33 * w, 0.93 - 0.62 * w, math.radians(0.9)], np.float32)}


def _plan_sky(p, part, rec, clash, forced):
    now = _scene().world
    ours = now is not None and now.get(TAG) == f"{p.wid}/light.sky"
    left = next((h for h in p.book["history"] if h["revision"] >= p.to and h["kept"].get(part.id, {}).get("stays")), None) if p.book and p.to is not None and not rec else None
    if left and now is not None and p.root.get(f"kept {left['revision']}/{part.id}/stays") == now:  # the step that comes back out left it here as yours
        part.stays = left["kept"][part.id]["stays"]
        p.actions.append((part, None))
        return
    edited = part.edited = bool(rec) and ours and _sky_touched(now, rec["base"], p.book["spec"])
    whose, want = ("", None) if forced else _sky_then(p)
    gone = p.way == "undo" and now is None and (p.step.get("sky") or {}).get("left") and whose != "theirs" and not forced
    if gone:
        p.notes.append("the sky was taken out by hand and stays out")
    if gone or whose == "same" or whose == "theirs" and want is not None and want == now:
        p.actions.append((part, None))
        return
    if whose == "none" or whose == "theirs" and want is not None:
        yours = now is not None and not _plain_sky(now) and (edited or not ours) and not _sky_as_left(p, now)
        if not yours or clash("light.sky:look", "edited" if ours else "your_sky", f"the scene had {f'your sky {want.name}' if want else 'no sky'} then, and now it has {now.name}, " + ("which was changed by hand" if ours else "which this world did not make"), ["keep", "take"], ["light.sky"]) == "take":
            part.write, part.instead_of = ["give back look"] if rec else ["new"], (want,)
            _makes_way(p, now, yours)
        p.actions.append((part, None))
        return
    back = None if forced else _comes_back(p, part.id, "look", part.key)
    if rec and rec["key"] == part.key and not forced and not (back and not edited or edited and p.way == "undo" and "look" in p.step.get("gave", {}).get(part.id, ())):
        return
    same = rec["base"]["for"] == part.key if rec and "for" in rec["base"] else p.way == "undo" and p.step["resolve"].get("light.sky:look") == "keep"
    if edited and same and not forced and not back:  # you kept it when the light changed, and it was made for the light that is wanted again
        got = "keep"
    elif not forced and now is not None and not _plain_sky(now) and (not ours or edited) and not _sky_as_left(p, now):
        got = clash("light.sky:look", "edited" if ours else "your_sky", f"the scene has the sky {now.name}, " + ("which was changed by hand" if ours else "which this world did not make"), ["keep", "take"], ["light.sky"])
    else:
        got = "take"
    if got == "take":
        part.write = ["give back look"] if rec and back else ["look"] if rec else ["new"]
        part.returns = {"look": back} if back else {}
        _makes_way(p, now, now is not None and (edited or not ours and not _plain_sky(now)) and not _sky_as_left(p, now))
    p.actions.append((part, None))


def _makes_way(p, now, yours):
    if yours and p.way == "undo":
        p.notes.append(f"{now.name}, the sky you {'changed' if now.get(TAG) == f'{p.wid}/light.sky' else 'put there'} since, makes way. It stays in the file as yours, under World in the list of worlds")


def _whose_sky(p, w):
    return "none" if w is None else "ours" if w.get(TAG) == f"{p.wid}/light.sky" else "theirs"


def _sky_then(p):
    """Whose sky stood in the scene that comes back, and that sky where it was yours. "same" where the step that is undone left it alone."""
    if p.way == "redo" and "sky" in p.step and (p.step["sky"]["same"] or p.step["sky"]["whose"] == "none"):  # as it was when the step was undone
        return "same" if p.step["sky"]["same"] else "none", None
    steps = [h for h in p.book["history"] if h["revision"] >= p.to and "sky" in h] if p.book and p.to is not None else []
    if not steps:
        return "", None
    if p.way == "undo" and steps[0]["sky"]["same"]:
        return "same", None
    if steps[0]["sky"]["whose"] != "theirs":
        return steps[0]["sky"]["whose"], None
    kept = next((h for h in steps if (h["kept"].get("light.sky") or {}).get("theirs")), None)
    now = _scene().world
    return "theirs", p.root.get(f"kept {kept['revision']}/light.sky/theirs") if kept else now if _whose_sky(p, now) == "theirs" else None


def _sky_as_left(p, w):
    """Whether the sky is the one that the step which is undone put there, and nobody touched it since."""
    return p.way == "undo" and w is not None and (p.step.get("sky") or {}).get("left") == M.digest(w.name, _sky_full(w))


def _put_sky(p, part):
    """A new sky each time; the scene's old one is put back if anything fails."""
    q, sc = p.spec["light"], _scene()
    old, rec = sc.world, p.book["parts"].get(part.id) if p.book else None
    if p.book and p.way != "undo" and old is not None and (_whose_sky(p, old) == "theirs" or rec and ("give back look" in part.write or part.edited)):
        _keep_sky(p, old, rec)
    if hasattr(part, "instead_of"):  # one of yours is never copied: it is that very one again
        if rec:
            part.known = next((h["kept"]["light.sky"]["ours"] for h in p.book["history"] if p.to is not None and h["revision"] >= p.to and "ours" in (h["kept"].get("light.sky") or {})), rec["base"])
        return _new_sky(p, sc, old, part.instead_of[0], part.edited)
    if part.returns:
        w = _take_back(p, part.returns["look"]["at"] + "sky")
        if isinstance(w, bpy.types.World):
            part.known = part.returns["look"]["ours"]
            return _new_sky(p, sc, old, w, part.edited)
    w = bpy.data.worlds.new(f"{p.world} sky")
    p.born.append(("worlds", w))
    w[TAG] = f"{p.wid}/light.sky"
    _build_sky(w, q)
    return _new_sky(p, sc, old, w, part.edited)


def _build_sky(w, q):
    nt = w.node_tree
    if nt is None:
        w.use_nodes = True
        nt = w.node_tree
    nt.nodes.clear()
    if q["sky"] == "space":
        _stars(nt)
        return
    out, bg, sky = (nt.nodes.new(k) for k in ("ShaderNodeOutputWorld", "ShaderNodeBackground", "ShaderNodeTexSky"))
    kinds = [i.identifier for i in sky.bl_rna.properties["sky_type"].enum_items]
    sky.sky_type = "MULTIPLE_SCATTERING" if "MULTIPLE_SCATTERING" in kinds else kinds[0]
    sky.sun_disc = False  # the lamp is the sun
    sky.sun_elevation, sky.sun_rotation = math.radians(max(q["elevation"], 0.5)), math.radians(q["direction"])
    sky.aerosol_density = q["haze"]
    # The sky model is black below the horizon. Its colour at the horizon goes on down instead.
    at = W._node(nt, "ShaderNodeSeparateXYZ", {"Vector": W._node(nt, "ShaderNodeTexCoord").outputs["Generated"]})
    up = W._node(nt, "ShaderNodeCombineXYZ", {"X": at.outputs["X"], "Y": at.outputs["Y"], "Z": W._math(nt, "MAXIMUM", at.outputs["Z"], 0.015)})
    nt.links.new(up.outputs[0], sky.inputs["Vector"])
    bg.inputs["Strength"].default_value = 0.05 * q["strength"]
    nt.links.new(sky.outputs[0], bg.inputs[0])
    nt.links.new(bg.outputs[0], out.inputs[0])


def _stars(nt):
    """Black, with stars of different brightness, and a very little light so that shadows are not cut out of the picture."""
    out, bg = nt.nodes.new("ShaderNodeOutputWorld"), nt.nodes.new("ShaderNodeBackground")
    at = W._node(nt, "ShaderNodeTexCoord").outputs["Generated"]
    v = W._node(nt, "ShaderNodeTexVoronoi", {"Vector": at, "Scale": 90.0, "Randomness": 1.0})
    each = W._node(nt, "ShaderNodeSeparateXYZ", {"Vector": v.outputs["Color"]})
    size = W._math(nt, "ADD", 0.05, W._math(nt, "MULTIPLY", W._math(nt, "POWER", each.outputs["X"], 6.0), 0.07))
    on = W._math(nt, "MULTIPLY", W._math(nt, "LESS_THAN", v.outputs["Distance"], size), W._math(nt, "GREATER_THAN", each.outputs["Y"], 0.45))
    bright = W._math(nt, "ADD", W._math(nt, "MULTIPLY", on, W._math(nt, "ADD", 0.25, W._math(nt, "MULTIPLY", W._math(nt, "POWER", each.outputs["X"], 4.0), 3.0))), 0.0025)
    tone = W._node(nt, "ShaderNodeCombineXYZ", {"X": W._math(nt, "ADD", 0.8, W._math(nt, "MULTIPLY", each.outputs["Z"], 0.25)), "Y": 0.92, "Z": W._math(nt, "SUBTRACT", 1.1, W._math(nt, "MULTIPLY", each.outputs["Z"], 0.3))})
    nt.links.new(tone.outputs[0], bg.inputs[0])
    nt.links.new(bright, bg.inputs["Strength"])
    nt.links.new(bg.outputs[0], out.inputs[0])


def _keep_sky(p, w, rec):
    """A sky that somebody changed or put there, for the step that brings it back."""
    theirs = _whose_sky(p, w) == "theirs"
    _pin(p, f"kept {p.book['revision']}/light.sky/{'theirs' if theirs else 'sky'}", w)
    p.keep["light.sky"] = {"theirs": True, **({"ours": dict(rec["base"])} if rec else {})} if theirs else {"look": True, "ours": dict(rec["base"]), "on": {"look": rec["key"]}}


def _part_with_sky(p, w):
    """A sky with your work on it is never deleted: it stays in the file as yours."""
    tag, held = w.get(TAG), w.use_fake_user
    p.back.append(lambda: (tag is None or w.__setitem__(TAG, tag), setattr(w, "use_fake_user", held)))
    if tag == f"{p.wid}/light.sky":
        del w[TAG]
    w.use_fake_user = True


def _new_sky(p, sc, old, w, edited=False):
    p.back.append(lambda: setattr(sc, "world", old))
    sc.world = w
    if _whose_sky(p, old) == "ours":
        if edited and p.way == "undo":
            _part_with_sky(p, old)
        else:
            p.drop.append(("worlds", old))
    elif old is not None and p.way == "undo":
        if not old.users:
            _part_with_sky(p, old)
    elif old is not None:  # the last one of yours is what the scene has again when this world gives up its sky
        was = p.root.get("sky before")
        if was != old:
            p.back.append(lambda: p.root.pop("sky before", None) if was is None else p.root.__setitem__("sky before", was))
            p.root["sky before"] = old
            if "light.sky" in p.keep:
                p.keep["light.sky"]["before"] = was is not None
                if was is not None:
                    _pin(p, f"kept {p.book['revision']}/light.sky/before", was)
    if p.way == "undo" and "before" in (p.step["kept"].get("light.sky") or {}):
        _sky_before(p, p.root.get(f"kept {p.step['revision']}/light.sky/before"))
    return w


def _sky_before(p, w):
    was = p.root.get("sky before")
    p.back.append(lambda: p.root.pop("sky before", None) if was is None else p.root.__setitem__("sky before", was))
    if w is not None:
        p.root["sky before"] = w
    elif was is not None:
        del p.root["sky before"]


def _one(p, ident, there, clash):
    got = there.get(ident, [])
    if len(got) > 1:
        clash(ident + ":copies", "copies", f"{len(got)} objects carry the id of {ident}: {', '.join(o.name for o in got)}. Say which is your copy with world_own detach (object)", [], [ident], objects=[o.name for o in got])
        return None
    return got[0] if got else None


def _left_standing(p, ident):
    """The object an artist kept when its part was no longer wanted, with what the book said of it, if it still stands there."""
    found = [(h["revision"], h["kept"][ident]["stays"], f"kept {h['revision']}/{ident}/stays") for h in p.book["history"] if isinstance(h["kept"].get(ident), dict) and h["kept"][ident].get("stays")]
    if ident in p.book.get("yours", {}):  # kept when a step was undone: that step is no longer in the history
        found.append((p.book["yours"][ident]["revision"], p.book["yours"][ident]["stays"], f"yours {ident}"))
    if not found:
        return None
    _revision, stays, key = max(found, key=lambda x: x[0])
    o = p.root.get(key)
    return (copy.deepcopy(stays), o) if isinstance(o, bpy.types.Object) and o.users_scene and TAG not in o else None


def _as_before(p, part, rec, new, old, there_mesh):
    """Whether a part of a file from an earlier version differs only because this version makes it another way, and not
    because the description asks for it. It then keeps its shape and takes the new colours."""
    if part.kind != "mesh" or rec.get("maker", 1) == M.MADE_BY or new["shape"] == rec["base"]["shape"] or not old or "slot" not in part.made or len(part.made["slot"]) != len(getattr(there_mesh, "polygons", ())):
        return False
    return _made_now(p, part.id, old)[0] == new["shape"]


def _made_now(p, ident, old):
    """The shape and the paint this version gives a part for the description before the change. None for what has no maker of its own."""
    if p.formerly is None:
        p.formerly = {ident: make for k, kit in M.KITS.items() if old[k] for ident, _key, make, _label in kit.parts(old)}
    make = p.formerly.get(ident)
    if callable(make):
        made = make()
        make = p.formerly[ident] = _made_as(made)["shape"], _painted(made)
    return make or (None, None)


def _on(p, ident, rec, sides):
    """What a kept piece of work was done on, as this version would make it: that is how it is known when it comes back."""
    out = {k: rec["base"].get(k) for k in sides}
    if rec["kind"] == "mesh" and rec.get("maker", 1) != M.MADE_BY:
        out["shape"] = _made_now(p, ident, p.book["spec"])[0] or out["shape"]
    return out


_NOT_SETTINGS = {"name", "location", "rotation_euler", "rotation_quaternion", "rotation_axis_angle", "scale", "matrix_world", "matrix_local", "matrix_basis", "matrix_parent_inverse", "tag", "active_material_index", "active_shape_key_index",
                 "use_fake_user", "parent_type", "parent_bone", "parent_vertices", "energy", "angle", "dimensions", "is_runtime_data", "use_extra_user", "show_in_editmode", "use_shape_key_edit_mode"}


_usual = {}  # kind of thing -> the settings Blender gives a new one


def _settings(x):
    """The settings of an object that are not as Blender gives them to a new one, by name."""
    kind = x.type if isinstance(x, bpy.types.Object) else "a " + x.type  # an object that lights the scene, and its light
    if kind not in _usual:  # what Blender writes down as the default of a setting is not always what a new object has
        data = bpy.data.lights.new("new", "SUN") if "LIGHT" in kind or kind == "a SUN" else bpy.data.meshes.new("new")
        new = bpy.data.objects.new("new", data)
        _usual[kind] = _set_otherwise(new if isinstance(x, bpy.types.Object) else data)
        bpy.data.objects.remove(new)
        (bpy.data.lights if isinstance(data, bpy.types.Light) else bpy.data.meshes).remove(data)
    now, usual = _set_otherwise(x), _usual[kind]
    return {k: now.get(k) for k in now.keys() | usual.keys() if now.get(k) != usual.get(k)}


def _set_otherwise(x):
    out = {}
    for q in x.bl_rna.properties:
        if q.is_readonly or q.type in ("POINTER", "COLLECTION") or q.identifier in _NOT_SETTINGS or q.identifier.startswith("bl_"):
            continue
        v = getattr(x, q.identifier)
        if getattr(q, "is_array", False):
            v, usual = [round(float(a), 5) for a in np.ravel(v)], [round(float(a), 5) for a in np.ravel(q.default_array)]
        elif q.type == "ENUM" and q.is_enum_flag:
            v, usual = sorted(v), sorted(q.default_flag)
        else:
            v, usual = (round(v, 5), round(q.default, 5)) if q.type == "FLOAT" else (v, q.default)
        if v != usual:
            out[q.identifier] = v
    return out


def _plain(name):
    """A name without the number Blender adds when it is taken."""
    return name[:-4] if name[-4:-3] == "." and name[-3:].isdigit() else name


def _given(p, ident, o, rec):
    """What somebody gave an object beside its shape and place, in words: a name, settings, properties, drivers, a collection of their own."""
    out = []
    if _plain(o.name) != _plain(rec["name"]) if "name" in rec else not o.name.startswith(p.world[:40]):
        out.append(f"the name {o.name}")
    if o.data is not None and "data" in rec and _plain(o.data.name) != _plain(rec["data"]):
        out.append(f"the name {o.data.name} for its data")
    usual = {"hide_render": True, "display_type": "WIRE"} if ident.endswith(".collision") else {}
    now = _settings(o)
    if o.type == "LIGHT":
        now.update({"light " + k: v for k, v in _settings(o.data).items() if k != "color"})
    was = rec.get("set", usual)
    if o.type != "LIGHT" or "set" in rec:
        changed = sorted(k for k in now.keys() | was.keys() if now.get(k) != was.get(k))
        if changed:
            out.append(f"its settings {', '.join(k.replace('_', ' ') for k in changed[:5])}")
    if o.name in bpy.context.view_layer.objects and o.hide_get():
        out.append("that it is hidden")
    props = [k for x in (o, o.data) if x is not None for k in x.keys() if not k.startswith("bgmcp") and k not in ("cycles", "made", "cleared", "births") and k not in x.bl_rna.properties]
    if props:
        out.append(f"the properties {', '.join(props[:5])}")
    homes = [c.name for c in o.users_collection if c is not p.root and not str(c.get(TAG, "")).startswith(p.wid + "/")]
    if homes:
        out.append(f"a place in the collection {', '.join(homes[:5])}")
    moving = [x for x in (o, o.data) if x is not None and x.animation_data is not None and (len(x.animation_data.drivers) or len(x.animation_data.nla_tracks))]
    if moving:
        out.append("drivers or animation strips")
    if o.rigid_body or o.rigid_body_constraint or o.soft_body or o.type == "MESH" and len(o.particle_systems):
        out.append("physics")
    return out


def _shading(me):
    """Which faces are smooth and which edges are kept sharp."""
    out = []
    for k, n in (("sharp_face", len(me.polygons)), ("sharp_edge", len(me.edges))):
        a, v = me.attributes.get(k), np.zeros(n, bool)
        if a is not None and len(a.data) == n:
            a.data.foreach_get("value", v)
        out.append(np.packbits(v))
    return M.digest(*out)


def _aims(p, x, o):
    """Whether something an artist put on a part of the world, a constraint or a modifier, points at another object."""
    def at(y, deep=3):
        for q in y.bl_rna.properties if y is not None else ():
            v = getattr(y, q.identifier, None) if q.type in ("POINTER", "COLLECTION") and q.identifier != "rna_type" else None
            if v == o or deep and v is not None and not isinstance(v, bpy.types.ID) and any(at(i, deep - 1) for i in (v if q.type == "COLLECTION" else [v])):
                return True
        return False
    return any(at(y) for y in (*x.constraints, *(m for m in x.modifiers if not _our_modifier(p, m)))) or x.animation_data is not None and any(t.id == o for d in x.animation_data.drivers for v in d.driver.variables for t in v.targets) or any(v == o for k, v in x.items() if not k.startswith("bgmcp"))


def _pointing(p, again=False):
    """Object of this world -> the names of what an artist made that points at it: a modifier, a camera's focus, a driver, a node, a property."""
    if again or not hasattr(p, "pointing"):
        mine = f"{p.wid}/"
        ours = lambda x: str(x.get(TAG, "")).startswith(mine)
        here = {o for got in _find(p.wid).values() for o in got}
        out, seen = {}, {}
        for o, users in bpy.data.user_map(subset=here).items() if here else ():
            for x in users - {o}:
                if isinstance(x, (bpy.types.Collection, bpy.types.Screen, bpy.types.WindowManager, bpy.types.WorkSpace)) or isinstance(x, bpy.types.Scene) and not any(v == o for v in x.values()):
                    continue
                if isinstance(x, bpy.types.Object):
                    if not x.users_collection or x.parent == o or F.FAR in x or ours(x) and not _aims(p, x, o):
                        continue
                elif isinstance(x, (bpy.types.NodeTree, bpy.types.Material)):
                    if x not in seen:
                        by = bpy.data.user_map(subset=[x])[x] - {x}
                        seen[x] = ours(x) or bool(by) and all(isinstance(y, bpy.types.Object) and ours(y) and _our_group(y, x) for y in by)
                    if seen[x]:
                        continue
                out.setdefault(o, set()).add(x.name)
        p.pointing = {o: sorted(v) for o, v in out.items()}
    return p.pointing


def _our_group(o, group):
    m = o.modifiers.get("World Scatter")
    return m is not None and m.type == "NODES" and m.node_group == group


def _worth_keeping(p, ident, o, rec):
    why = []
    given = _given(p, ident, o, rec) if rec["kind"] in ("mesh", "lamp") else []
    if given:
        why.append(f"you gave it {' and '.join(given)}")
    now = _now(o, rec["kind"]) if rec["kind"] != "copy" else {}
    if any(now[k] != rec["base"].get(k, now[k]) for k in now):
        why.append("you changed it by hand")
    if o.type == "MESH" and o.data.shape_keys:
        why.append("you gave it shape keys")
    if rec.get("protect"):
        why.append("it is protected")
    kids = [c.name for c in o.children]
    if kids:
        why.append(f"{', '.join(kids[:5])} hangs on it")
    if o.animation_data and o.animation_data.action:
        why.append("it is animated")
    users = _pointing(p).get(o)
    if users:
        why.append(f"{', '.join(users[:5])} {'points' if len(users) == 1 else 'point'} at it")
    return " and ".join(why)


def _all_worth(p, ident, o, rec):
    """Everything on a part that would be lost with it, in words."""
    why = _worth_keeping(p, ident, o, rec)
    if o.type == "MESH" and rec["kind"] == "mesh":
        more = [x for x in _added(p, o, rec) if x != "shape keys"] + [f"the modifier {m.name}" for m in o.modifiers if not _our_modifier(p, m)]
        more += [f"the constraint {c.name}" for c in o.constraints]
        why = " and ".join(filter(None, [why, more and f"you added to it: {', '.join(more)}"]))
    return why


_HANGS = ("instance_collection", "rigid_body", "rigid_body_constraint", "field", "collision", "soft_body", "light_linking", "cycles")  # what hangs on an object beside its shape, place and settings
_LOOKED_AT = ("rna_type", "node_warnings", "is_active", "show_expanded", "is_override_data", "is_valid", "point_cache")  # says how it is shown or how it went, not what was asked of it


def _all_of(x, deep=5):
    """Every setting of a modifier, a constraint or what is inside one, with what it points at, by name."""
    if x is None or isinstance(x, bpy.types.ID):
        return x and [type(x).__name__, x.name_full]
    out = []
    for q in x.bl_rna.properties:
        k = q.identifier
        if k in _LOOKED_AT or k.startswith(("open_", "bl_")) or q.is_readonly and q.type not in ("POINTER", "COLLECTION", "ENUM"):
            continue
        v = getattr(x, k, None)  # an input of a group can be listed before it is there
        if q.type in ("POINTER", "COLLECTION"):
            v = None if not deep else _all_of(v, deep - 1) if q.type == "POINTER" else [_all_of(i, deep - 1) for i in v or ()]
        elif getattr(q, "is_array", False):
            v = [str(a) for a in np.ravel(v)]
        out.append([k, sorted(v) if isinstance(v, set) else v if isinstance(v, (list, type(None))) else str(v)])
    return out


def _stands(o, kind):
    """How an object stands with everything on it, to tell later whether somebody touched it. What is left out here is lost
    without a question when the step that brought the object is undone."""
    plain = lambda d: {k: repr(v) for k, v in d.items()}
    own = lambda x: {k: repr(v.to_dict() if hasattr(v, "to_dict") else v.to_list() if hasattr(v, "to_list") else v) for k, v in x.items() if not k.startswith("bgmcp") and k != "cycles"}
    out = [o.name, o.data.name, _now(o, kind), plain(_settings(o)), own(o), own(o.data), _moves(o), _moves(o.data), sorted(c.name for c in o.users_collection), sorted(c.name for c in o.children if c.users_scene),
           o.name in bpy.context.view_layer.objects and o.hide_get(), [_all_of(x) for x in (*o.modifiers, *o.constraints)], [_all_of(getattr(o, k, None)) for k in _HANGS], [(q.link, q.material.name if q.material else "") for q in o.material_slots]]
    if kind == "mesh":
        me, keys = o.data, o.data.shape_keys
        out += [_mesh_print(me), _shading(me), [g.name for g in o.vertex_groups], M.digest(_weights(me)) if o.vertex_groups else "",
                [(b.name, b.value, b.mute, M.digest(np.array([c for q in b.data for c in q.co], np.float32))) for b in keys.key_blocks] if keys else ""]
    return M.digest(*out)


def _left(p, o, rec):
    """The same, what is protected on it and what points at it."""
    return M.digest(_stands(o, rec["kind"]), sorted(rec.get("protect", [])), *_pointing(p).get(o, ()))


def _moves(x):
    """What moves a thing: its keys, drivers and strips, as one short text."""
    a = x.animation_data
    if a is None:
        return ""
    keys = lambda act: [(f.data_path, f.array_index, [(*k.co, *k.handle_left, *k.handle_right, k.interpolation) for k in f.keyframe_points]) for f in _curves(act)] if act else ""
    return M.digest(a.action.name if a.action else "", repr(keys(a.action)), [(d.data_path, d.array_index, d.driver.expression, repr([(v.name, [(t.id.name if t.id else "", t.data_path) for t in v.targets]) for v in d.driver.variables])) for d in a.drivers],
                    [(t.name, t.mute, [(q.name, q.frame_start, q.frame_end, repr(keys(q.action))) for q in t.strips]) for t in a.nla_tracks])


def _other_object(p, part, o, rec, clash):
    """Whether a step back or forward puts another object in the place of the one that stands: one with your work on it that was taken out."""
    if part.kind not in ("mesh", "lamp") or "leaf" in (part.made or {}) or not p.kept.get(part.id, {}).get("object"):
        return False
    note = _comes_back(p, part.id, "object", {k: _base(part).get(k) for k in ("shape", "place")})
    x = p.root.get(note["at"] + "object") if note else None
    if not isinstance(x, bpy.types.Object) or x == o:
        return False
    if p.way == "undo" and note.get("over"):  # the step that is undone put this one here in place of the other
        return note["over"] == _stands(o, part.kind) or clash(f"{part.id}:remove", "removing_your_work", f"{o.name} would make way for the one that stood there before, but you changed it since", ["keep", "take"], [part.id]) == "take"
    return not _all_worth(p, part.id, o, rec)


def _make_way(p, part, o, book):
    """Take the object that stands out of the scene, for the one that comes back in its place."""
    rec = book["parts"].pop(part.id)
    part.over = True
    if p.way != "undo":
        _set_aside(p, part.id, o)
        p.keep[part.id] = _apart(p, part.id, rec)
        return
    homes, tag = list(o.users_collection), o[TAG]
    p.back.append(lambda: (o.__setitem__(TAG, tag), [c.objects.link(o) for c in homes]))
    for c in homes:
        c.objects.unlink(o)
    del o[TAG]
    _let_go(p, part.id, o)


def _let_go(p, ident, o):
    """An object that goes with the step that is undone. Where an older step holds a copy of it, that one is it from now on, for all that points at it."""
    p.drop.append(("objects", o))

    def hand_over():
        keys = [k for k in p.root.keys() if k.startswith("kept ") and k.endswith(f"/{ident}/object") and int(k.split("/")[0][5:]) != p.step["revision"]]
        x = next((x for k in sorted(keys, key=lambda k: -int(k.split("/")[0][5:])) for x in [p.root[k]] if isinstance(x, bpy.types.Object) and x != o and x.get("bgmcp_name") == o.name), None)
        if x is not None:
            for c in list(o.users_collection):
                c.objects.unlink(o)
            o.user_remap(x)
            p.renamed += [(x, x.pop("bgmcp_name")), (x.data, o.data.name)]
    p.last.append(hand_over)


def _own_uv(me):
    """Whether the UV map of the ground is still the plain one its grid was made with."""
    at, uv, co = np.empty(len(me.loops), np.int32), me.uv_layers.get("UVMap"), _rest(me).reshape(-1, 3)[:, :2]
    if uv is None:
        return False
    me.loops.foreach_get("vertex_index", at)
    now = np.empty(len(at) * 2, np.float32)
    uv.uv.foreach_get("vector", now)
    return bool(np.abs(co[at] / max(np.ptp(co[:, 0]), 1e-9) + 0.5 - now.reshape(-1, 2)).max(initial=0) < 1e-4)


def _everyday(me):
    """Data of a mesh with names the world uses that somebody else might well use too."""
    return {k for k in (*EXTRA, *G.POINT) if k in me.attributes}


def _artist_data(me, rec=None):
    ours = {"position", *(a[0] for a in LAYER_ATTRS), "made", "made_z", "mine_z", "mine_lo", "made_c", "ground", "shore", "path", "slope", *(("bgmcp_cave_open", "no_height") if "made_z" in me.attributes else ()), "material_index", "sharp_face", "tint", "cover", *EXTRA, *Y.MARKS, *W.LOD_ATTRS, *((*G.POINT, "UVMap") if me.get("bgmcp_plant") else ("UVMap",) if "made_z" in me.attributes and _own_uv(me) else ()), ".edge_verts", ".corner_vert", ".corner_edge", "sharp_edge"}
    ours -= _everyday(me) - set((rec or {}).get("named", _everyday(me)))  # yours, though the world has data of that name elsewhere
    return [a.name for a in me.attributes if (a.name not in ours or a.name in ("tint", *COATS) and _in_its_place(me, a.name)) and not a.name.startswith(".")] + (["shape keys"] if me.shape_keys else [])


def _travels(o):
    """Where an object goes when its location is animated: its keyed places, or an empty list if it moves in some
    other way. None if it stays where it is. What moves by itself does not stand on the ground under it."""
    moves, q = False, o
    while q is not None:
        act = q.animation_data.action if q.animation_data else None
        curves = [f for f in _curves(act)] if act else []
        if any(f.data_path == "location" for f in curves):
            if q is o and o.parent is None:
                ways = {f.array_index: f for f in curves if f.data_path == "location"}
                times = sorted({k.co.x for f in ways.values() for k in f.keyframe_points})
                times = times[::len(times) // 200 + 1]
                return [[ways[i].evaluate(t) if i in ways else o.location[i] for i in range(3)] for t in times]
            moves = True
        if any(c.type in ("FOLLOW_PATH", "COPY_LOCATION", "CHILD_OF", "ARMATURE") and not c.mute and c.influence > 0 for c in q.constraints) or any(m.type == "ARMATURE" for m in getattr(q, "modifiers", ())):
            moves = True
        q = q.parent
    return [] if moves else None


def _curves(act):
    for layer in act.layers:
        for strip in layer.strips:
            for bag in strip.channelbags:
                yield from bag.fcurves


def _ask_about_what_stands(p, root, held, was, new, clash):
    moved = np.abs(new.z - was.z) > SETTLE / 2 if new.z.shape == was.z.shape else None
    things = _artists(root, p.wid, set(held.values()), p.spec)
    if len(things) > MAX_ARTIST:
        p.notes.append(f"checked the {MAX_ARTIST} largest of {len(things)} other objects for ground that moves under them")
        things = sorted(things, key=lambda o: (-(np.ptp(S.tris(o)[0], axis=0).max(initial=0) if S.shows(o) else max(o.dimensions)), o.name))[:MAX_ARTIST]
    if moved is not None and not moved.any() and not ((new.shore < 0) & (was.shore >= 0)).any():
        return
    for o in (o for got in _your_copies(p.wid).values() for o in got):
        plants = _stand(o)
        if plants is None or not len(plants["co"]):
            continue
        x, y = (plants["co"] @ np.array(o.matrix_world)[:3, :3].T + np.array(o.matrix_world.translation)).T[:2]
        on = was.inside(x, y)
        wet = on & (new.at(new.shore, x, y) < 0) & (was.at(was.shore, x, y) >= 0)
        off = on & ~wet & (np.abs(new.at(new.z, x, y) - was.at(was.z, x, y)) > SETTLE)
        if wet.any() or off.any():
            p.notes.append(f"{o.name} stays where it is, so {int(wet.sum())} of its {len(x)} plants would stand in the water and {int(off.sum())} would hang over the ground or sink into it; ask the artist whether to keep that copy")
    for o in things:
        goes = _travels(o)
        if goes is not None:
            at = np.array(goes, float).reshape(-1, 3)
            at = at[was.inside(at[:, 0], at[:, 1])]
            dry = (was.at(was.shore, at[:, 0], at[:, 1]) < 0) & (new.at(new.shore, at[:, 0], at[:, 1]) >= 0)
            if dry.any():
                p.notes.append(f"{o.name} is animated and was left alone, but {int(dry.sum())} of its {len(at)} keyed places would be no longer over water")
            continue
        feet = _contacts(o, was)
        if feet is None:
            continue
        x, y = feet[:, 0], feet[:, 1]
        d = new.at(new.z, x, y) - was.at(was.z, x, y)
        wet = (new.at(new.shore, x, y) < 0) & (was.at(was.shore, x, y) >= 0)
        i = int(np.abs(d).argmax())
        if abs(d[i]) <= SETTLE and not wet.any():
            continue
        say = f"{o.name} stands on ground that would {'rise' if d[i] > 0 else 'drop'} {abs(d[i]):.2f} m" + (" and go under water" if wet.any() else "")
        clash("on:" + o.name, "ground_moves_under", say + (". " if wet.any() else ". hold keeps the ground under it; ") + "leave lets the ground go and does not move your object",
              ["leave"] if wet.any() else ["hold", "leave"], [o.name], at=[round(float(v), 3) for v in feet[i]], by_m=round(float(d[i]), 3))


# ---------------------------------------------------------------- the way back

def _pack(**arrays):
    out = io.BytesIO()
    np.savez_compressed(out, **arrays)
    return out.getvalue()


def _kept(p, what):
    """What the change that is being taken back kept of a part: the oldest since the revision that comes back."""
    if p.way not in ("undo", "back_to"):
        return None
    for h in p.book["history"]:
        if h["revision"] >= p.step["revision"] and what in h["kept"]:
            return h["revision"], h["kept"][what]
    return None


def _kept_work(book, revision):
    """The hand work on each part that the changes since this revision went over, by side, oldest first. What a later
    one of them kept was made on something else, unless its base is what comes back."""
    out, touched = {}, set()  # touched: whose mesh a step before this one wrote. The first that does so holds the very one that stood there then
    for h in (h for h in book["history"] if h["revision"] >= revision):
        for ident, note in h["kept"].items():
            for side in ("shape", "place", "look", "object"):  # a part that was taken out holds its shape and place too
                if isinstance(note, dict) and (note.get(side) or side != "look" and note.get("object") and "ours" in note) and (h["revision"] == revision or "on" in note):
                    out.setdefault(ident, {}).setdefault(side, []).append({**note, "on": None if h["revision"] == revision or side == "shape" and touched is not None and ident not in touched else note["on"] if side == "object" else note["on"].get(side), "at": f"kept {h['revision']}/{ident}/"})
        touched = touched | set(h["painted"]) if touched is not None and "painted" in h else None  # a file from before says nothing of it
    return out


def _comes_back(p, ident, side, base):
    """The oldest hand work kept of a part that was done on what comes back."""
    return next((x for x in p.kept.get(ident, {}).get(side, ()) if x["on"] in (None, base) or side == "shape" and x.get("older") == base), None)


def _kept_mesh(p, note):
    x = p.root.get(note["at"] + ("object" if note.get("object") else "shape"))
    return x.data if isinstance(x, bpy.types.Object) else x


def _repainted(me, rec):
    """The colours of a mesh that are not as the world left them, as far as the book tells."""
    ours = {"tint": rec.get("tint"), **rec.get("coats", {})}
    now = {k: _values(me, k, "color", 4) for k, v in ours.items() if v and _carries(me, k, "color", 4)}
    return {k: v for k, v in now.items() if M.digest(v) != ours[k]}


def _faces_worn(me):
    at = np.empty(len(me.polygons), np.int32)
    me.polygons.foreach_get("material_index", at)
    return at


def _roles(p):
    """The materials this world made, by what they are for. A copy of one has its mark too, so the world points at its own."""
    if not hasattr(p, "roles"):
        p.roles = {k[4:]: p.root[k] for k in p.root.keys() if k.startswith("mat ")} if p.root is not None else {}
        mine, marked = f"{p.wid}/mat.", {}
        for m in bpy.data.materials:
            if str(m.get(TAG, "")).startswith(mine):
                marked.setdefault(m[TAG][len(mine):], []).append(m)
        # A file from before that: the world's own are those named as it names them, and a copy of one has a number behind that.
        pinned = bool(p.roles)
        first = [m.name.removesuffix(" " + role) for role, ms in marked.items() for m in ms if m.name.endswith(" " + role)]
        world = p.world if p.world in first else max(sorted(set(first)), key=first.count, default=p.world)
        for role, ms in marked.items():
            named = sorted((m for m in ms if re.fullmatch(re.escape(f"{world} {role}") + r"(\.\d+)?", m.name)), key=lambda m: m.name)
            if role not in p.roles and not named and not pinned and len(ms) == 1:  # renamed, and there is no other it could be
                named = ms
            if role not in p.roles and named:
                p.roles[role] = named[0]
    return p.roles


def _role(p, m):
    """What this world made a material for. None for one of yours, also when it is a copy of the world's."""
    role = str(m.get(TAG, "")).partition(f"{p.wid}/mat.")[2] if m is not None else ""
    return role if role and _roles(p).get(role) == m else None


def _foreign(p, mats):
    return [m.name for m in mats if m is not None and _role(p, m) is None]


def _weights(me):
    if not me.attributes.get(".deform_verts") and not any(v.groups for v in me.vertices[:1]) and not any(len(v.groups) for v in me.vertices):
        return []
    return [(v.index, g.group, g.weight) for v in me.vertices for g in v.groups]


def _our_modifier(p, m):
    """Whether the world gave a part this modifier: the leaves of a tree, or a group of its own as for ripples, cars, people and animals."""
    group = m.node_group if m.type == "NODES" else None
    return group is not None and (bool(group.get("bgmcp_leaves")) or str(group.get(TAG, "")).startswith(f"{p.wid}/"))


def _own_slots(o):
    """Which materials hang on the object itself and not on its mesh. Blender drops them with their place when a mesh has fewer."""
    return [[i, q.material.name if q.material else ""] for i, q in enumerate(o.material_slots) if q.link == "OBJECT"]


def _said_slots(slots):
    return [f"the material {n} on the object itself" if n else "the empty place for a material on the object itself" for _i, n in slots]


def _set_slots(p, o, slots):
    """Hang these materials on the object, by place, and no others."""
    was = [(q.link, q.material) for q in o.material_slots]

    def dress(them):
        for q in o.material_slots:
            if q.link == "OBJECT":
                q.material = None
                q.link = "DATA"
        for i, m in them:
            if i < len(o.material_slots):
                o.material_slots[i].link = "OBJECT"
                o.material_slots[i].material = m
    own = [(i, m) for i, (link, m) in enumerate(was) if link == "OBJECT"]
    p.back.append(lambda: dress(own))
    dress(slots)


def _added(p, o, rec):
    """What somebody added to the mesh of a part, in words: all that a new mesh would not have."""
    me = o.data
    out = _artist_data(me, rec) + ["the colours you painted on it"] * bool(_repainted(me, rec))
    mats = _foreign(p, me.materials)
    out += [f"the material {n}" for n in mats] or ["the materials you gave its faces"] * ("faces" in rec and rec["faces"] != M.digest(_faces_worn(me)))
    out += ["the smooth faces and sharp edges you set"] * ("shading" in rec and rec["shading"] != _shading(me))
    return out + ["the weights you gave its points"] * bool(_weights(me)) + _said_slots(_own_slots(o))


def _not_on(p, me, was, rec):
    """What somebody added to a mesh since it took the place of the one that comes back, in words."""
    def value(m, k):
        a = m.attributes[k]
        if not len(a.data):
            return a.data_type, a.domain, []
        field = next(f for f in a.data[0].bl_rna.properties if f.identifier in ("vector", "color", "value"))
        if field.type == "STRING":
            return a.data_type, a.domain, [x.value for x in a.data]
        now = np.empty(len(a.data) * (field.array_length or 1))
        a.data.foreach_get(field.identifier, now)
        return a.data_type, a.domain, now.tolist()

    def bent(m):
        keys = m.shape_keys.key_blocks if m.shape_keys else ()
        out = {}
        for b in keys:
            co, on = np.empty(len(b.data) * 3), np.empty(len(b.data) * 3)
            b.data.foreach_get("co", co)
            b.relative_key.data.foreach_get("co", on)
            out[b.name] = co - on
        return out
    out = []
    for k in _artist_data(me, rec):
        if k == "shape keys":
            a, b = bent(me), bent(was)
            if a.keys() != b.keys() or any(len(v) != len(b[n]) or np.abs(v - b[n]).max(initial=0) > 1e-5 for n, v in a.items()):
                out.append(k)
        elif k not in was.attributes or value(me, k) != value(was, k):
            out.append(k)
    if any(not _carries(was, k, "color", 4) or not np.array_equal(v, _values(was, k, "color", 4)) for k, v in _repainted(me, rec).items()):
        out.append("the colours you painted on it")
    mine = [f"the material {n}" for n in _foreign(p, [m for m in me.materials if m not in list(was.materials)])]
    if not mine and "faces" in rec and rec["faces"] != M.digest(_faces_worn(me)) and not np.array_equal(_faces_worn(me), _faces_worn(was)):
        mine = ["the materials you gave its faces"]
    mine += ["the smooth faces and sharp edges you set"] * ("shading" in rec and rec["shading"] != _shading(me) and _shading(me) != _shading(was))
    return out + mine + ["the weights you gave its points"] * bool(_weights(me) and _weights(me) != _weights(was))


def _take_back(p, key):
    """What was kept, for use again. A step back leaves a copy, because it can be taken back and done again."""
    x = p.root.get(key)
    if x is not None and "bgmcp_name" in x:
        name, was = x["bgmcp_name"], x.name
        other = bpy.data.objects.get(name) if isinstance(x, bpy.types.Object) else None
        if other is not None and not other.users_scene and "bgmcp_name" not in other:  # it is set aside as well, and gets it back when it returns
            other["bgmcp_name"], other.name = name, f"{name} aside"
            p.back.append(lambda: (setattr(other, "name", name), other.pop("bgmcp_name")))
        del x["bgmcp_name"]
        x.name = name
        p.back.append(lambda: (setattr(x, "name", was), x.__setitem__("bgmcp_name", name)))
    if x is not None and p.way != "undo":
        c = x.copy()
        c["bgmcp_name"] = x.name
        if isinstance(x, bpy.types.Object):
            c.data = x.data.copy()
            p.born += [("lights" if x.type == "LIGHT" else "meshes", c.data), ("objects", c)]
        else:
            p.born.append(("worlds" if isinstance(x, bpy.types.World) else "meshes", c))
        p.root[key] = c
        p.back.append(lambda: p.root.__setitem__(key, x))
    return x


def _sculpted(me):
    """How far each point of the ground is from where it was made, exactly."""
    z, made = _rest(me)[2::3], _values(me, "made_z", "value", 1).astype(np.float64)
    d = _values(me, "mine_z", "value", 1).astype(np.float64) + _values(me, "mine_lo", "value", 1)
    return np.where(z == (made + d).astype(np.float32), d, z - made)


def _around(mask, n, wide=2):
    """A mask of grid points grown by a few cells: a slope is read from the points beside it."""
    m = mask.reshape(n, n)
    for _ in range(wide):
        g = m.copy()
        g[1:] |= m[:-1]
        g[:-1] |= m[1:]
        g[:, 1:] |= m[:, :-1]
        g[:, :-1] |= m[:, 1:]
        m = g
    return m.ravel()


def _keep_ground(p):
    """Ground that was sculpted since it was coloured looks different once it is made again. Keep what undo needs to tell."""
    o = next((o for x in p.parts if x.kind == "ground" for o in _find(p.wid).get("ground", [])), None)
    p.keep["ground"] = {"hand": False}
    if o is None or o.type != "MESH" or not o.data.attributes.get("made_z"):
        return
    me, n = o.data, int(p.book["spec"]["resolution"])
    if len(me.vertices) != n * n:
        return
    mine = _sculpted(me)
    colour, made_c = (_values(me, k, "color", 4).reshape(-1, 4) for k in ("ground", "made_c"))
    paint = np.flatnonzero((colour != made_c).any(1))
    if not mine.any() and not len(paint):
        return
    hit, near = np.flatnonzero(mine), np.flatnonzero(_around(mine != 0, n))
    _pin(p, f"kept {p.book['revision']}/ground/hand", _pack(hit=hit, mine=mine[hit], near=near, colour=made_c[near], slope=_values(me, "slope", "value", 1)[near], paint=paint, painted=colour[paint]))
    p.keep["ground"] = {"hand": True}


def _ground_then(p):
    """What _keep_ground kept, or nothing if the ground was as made."""
    got = _kept(p, "ground")
    if got is None or not got[1].get("hand"):
        return None
    raw = p.root.get(f"kept {got[0]}/ground/hand")
    if raw is None:
        return None
    with np.load(io.BytesIO(raw), allow_pickle=False) as z:
        return {k: z[k] for k in z.files}


def _things_near(p, root, layer):
    """A fingerprint of everything outside this world's description that a layer grows around."""
    rows = []
    for name in [a["object"] for a in layer["avoid"]] + ([layer["surface"]] if layer["surface"] else []):
        o = _named(root, name)
        rows.append(_outline(o) if o is not None else "gone")
    own = [root.get(f"own {layer['id']}/{q['id']}") for q in p.promoted.get(layer["id"], [])]
    return M.digest(rows, [np.array(o.matrix_world.translation).round(5).tolist() for o in own if isinstance(o, bpy.types.Object) and o.users_scene])


def _keep_layer(p, ident, o, key):
    """Set a layer's points aside before they are replaced."""
    if len(o.data.vertices) > KEPT_PLANTS:
        p.keep[ident] = {"layer": False}
        return False
    _pin(p, f"kept {p.book['revision']}/{ident}/layer", o.data)
    p.keep[ident] = {"layer": True, "key": key, "near": _things_near(p, p.root, next(x for x in p.book["spec"]["layers"] if x["id"] == ident))}
    return True


def _layer_then(p, part, root, o, make):
    """The plants as they were before the change that is taken back, so that undo does not plant anew on ground that was sculpted since.
    Where the ground was sculpted after the change, they are made for the ground there is now."""
    got = _kept(p, part.id)
    me = root.get(f"kept {got[0]}/{part.id}/layer") if got and got[1].get("layer") else None
    if not isinstance(me, bpy.types.Mesh) or p.spec["hold"] != p.step["spec"]["hold"] or got[1]["near"] != _things_near(p, root, part.layer):
        return None
    m = {"co": _co(me).reshape(-1, 3), "id": _values(me, *LAYER_ATTRS[0]), "variant": _values(me, *LAYER_ATTRS[1]), "grow": _values(me, *LAYER_ATTRS[2]), "turn": _values(me, *LAYER_ATTRS[3]).reshape(-1, 4), "made": _values(me, "made", "value", 1, np.int32)}
    every, cleared = np.array(me["made"], np.int32), np.array(me.get("cleared", []), np.int32)
    moved = p.moved_by_hand if not part.layer["surface"] else None
    if moved is None or not moved.any():
        part.key = got[1]["key"]
        if o is None or _now(o, "layer")["shape"] == p.book["parts"][part.id]["base"]["shape"]:
            part.whole = me
            return {**m, "all": every, "cleared": cleared, "dropped": {}}
    n = p.spec["resolution"]
    asmade = (_stamp(m) == m["made"]) & np.isin(m["id"], every)
    asmade[asmade] = np.isin(np.flatnonzero(asmade), np.flatnonzero(asmade)[np.unique(m["id"][asmade], return_index=True)[1]])
    if moved is not None and moved.any():
        near = _around(moved, n, 1).reshape(n, n)
        land = p.land

        def there(co):
            i, j = (np.clip(((co[:, k] - c) / land.cell).round().astype(int), 0, n - 1) for k, c in ((0, land.x0), (1, land.y0)))
            return near[j, i]
        new = make()
        new = {**new, "made": _stamp(new)}
        a = asmade & ~there(m["co"])
        b = there(new["co"]) & ~np.isin(new["id"], m["id"][a])
        every = np.union1d(np.setdiff1d(every, m["id"][asmade & ~a]), new["id"][b])
        out = {k: np.concatenate([m[k][a], new[k][b]]) for k in m}
    else:
        out = {k: v[asmade] for k, v in m.items()}
    order = np.argsort(out["id"], kind="stable")
    return {**{k: v[order] for k, v in out.items()}, "all": every, "cleared": cleared, "dropped": {}}


# ---------------------------------------------------------------- planting

def _stamp(m):
    """One number per plant for all it was made with, so that one moved by hand can be told from the rest."""
    n = len(m["id"])
    if not n:
        return np.zeros(0, np.int32)
    rows = np.concatenate([np.ascontiguousarray(m[k]).reshape(n, -1).view(np.uint32) for k in ("co", "variant", "grow", "turn")], 1).astype(np.uint64)
    h = np.full(n, 0x9E3779B97F4A7C15, np.uint64)
    for c in rows.T:
        h = (h ^ c) * np.uint64(0xBF58476D1CE4E5B9)
        h ^= h >> np.uint64(29)
    return (h & np.uint64(0x7FFFFFFF)).astype(np.int32)


def _by_hand(o):
    """What was done to single plants of a layer: the ones moved or added, with all they carry, and the ids of those deleted."""
    me = o.data if o is not None and o.type == "MESH" else None
    if me is None or "made" not in me or any(me.attributes.get(a[0]) is None for a in (*LAYER_ATTRS, ("made",))):
        return None
    m = {"co": _co(me).reshape(-1, 3), "id": _values(me, *LAYER_ATTRS[0]), "variant": _values(me, *LAYER_ATTRS[1]), "grow": _values(me, *LAYER_ATTRS[2]), "turn": _values(me, *LAYER_ATTRS[3]).reshape(-1, 4), "made": _values(me, "made", "value", 1, np.int32)}
    made, now = np.array(me["made"], np.int32), _stamp(m)
    mine = now != m["made"]
    known = np.isin(m["id"], made)
    # A plant duplicated in edit mode carries the id of its twin. The one that still is where it was made keeps it.
    order = np.lexsort((np.arange(len(mine)), mine, m["id"]))
    twin = np.zeros(len(mine), bool)
    twin[order[1:]] = m["id"][order[1:]] == m["id"][order[:-1]]
    added = twin | ~known
    pick = np.flatnonzero(mine | added)
    out = {k: v[pick].copy() for k, v in m.items()}
    out["added"] = added[pick]
    bare = out["grow"] <= 0  # a new point has nothing on it yet
    out["grow"][bare], out["turn"][bare] = 1.0, (1, 0, 0, 0)
    taken = set(m["id"].tolist()) | set(made.tolist())
    for k in np.flatnonzero(twin[pick]):
        i = int(out["made"][k]) ^ int(_stamp({q: out[q][k:k + 1] for q in out})[0]) or 1
        while i in taken:
            i = i % 0x7FFFFFFE + 1
        taken.add(i)
        out["id"][k] = i
    out["gone"] = np.setdiff1d(made, m["id"])
    out["cleared"] = np.array(me.get("cleared", []), np.int32)
    out["births"] = dict(np.array(me.get("births", []), int).reshape(-1, 2).tolist())
    order = np.lexsort(m["co"].T)
    out["there"], out["at"], out["sorts"] = m["id"], m["co"], m["variant"][order]
    return out


def _with_yours(p, ident, made, hand, was, land, gap, clash):
    """The layer as it is made now, with the plants that were moved, added or deleted by hand kept that way."""
    if hand is None or not (len(hand["id"]) or len(hand["gone"])):
        return {**made, "all": made.get("all", made["id"])}
    co = hand["co"]
    if len(co) and was is not None and land is not None:
        x, y = co[:, 0], co[:, 1]
        d = land.at(land.z, x, y) - was.at(was.z, x, y)
        wet = (land.at(land.shore, x, y) < 0) & (was.at(was.shore, x, y) >= 0)
        move = (np.abs(d) > SETTLE) | wet
        if move.any():
            i = int(np.abs(d).argmax())
            got = clash(f"{ident}:yours", "ground_moves_under", f"{int(move.sum())} of the {ident} you placed by hand stand{'s' if move.sum() == 1 else ''} on ground that would {'rise' if d[i] > 0 else 'drop'} up to {abs(d[i]):.2f} m"
                        + (f", {int(wet.sum())} would be under water" if wet.any() else "") + ". follow moves them up or down with it; leave keeps them exactly where they are", ["follow", "leave"], [ident], at=[round(float(v), 3) for v in co[i]])
            if got == "follow":
                co = co.copy()
                co[:, 2] += d.astype(np.float32)
    older, births = M.KITS["ecology"].older(p, ident, hand)
    if older is not None:
        hand = {**hand, "grow": older}
    keep = ~np.isin(made["id"], np.concatenate([hand["gone"], hand["id"]]))
    if len(co):  # a new plant keeps its distance from yours
        for k in np.flatnonzero(keep & ~np.isin(made["id"], hand["there"]) & ("made" not in made)):
            keep[k] = np.hypot(co[:, 0] - made["co"][k, 0], co[:, 1] - made["co"][k, 1]).min() >= gap * 0.999
    out = {k: np.concatenate([made[k][keep], co if k == "co" else hand[k]]) for k in ("co", "id", "variant", "grow", "turn")}
    out["made"] = np.concatenate([(made["made"] if "made" in made else _stamp(made))[keep], hand["made"]])
    order = np.argsort(out["id"], kind="stable")
    out = {k: v[order] for k, v in out.items()}
    # Nothing to write if the hand's own changes are all that set the scene apart from what would be made.
    out["still"] = older is None and np.array_equal(out["variant"][np.lexsort(out["co"].T)], hand["sorts"]) and np.array_equal(out["co"][np.lexsort(out["co"].T)], hand["at"][np.lexsort(hand["at"].T)])
    return {**out, "births": births, "dropped": made["dropped"], "cleared": made.get("cleared", hand["cleared"]), "all": np.union1d(made.get("all", made["id"]), hand["gone"])}


HIDES = 0.1  # a single new plant over more of the picture than this is worth a question


def _pose_at(o, frame):
    """Where an object's own keys and those of its parents put it on a frame, without moving the scene there: going to
    another frame would lose what was posed and not keyed. None if something else moves it."""
    if any(not c.mute and c.influence > 0 for c in o.constraints) or o.parent and o.parent_type != "OBJECT" or o.rotation_mode == "AXIS_ANGLE":
        return None
    a = o.animation_data
    if a and (len(a.drivers) or any(not t.mute for t in a.nla_tracks)):
        return None
    now = {"location": list(o.location), "scale": list(o.scale), "rotation_euler": list(o.rotation_euler), "rotation_quaternion": list(o.rotation_quaternion)}
    for f in _curves(a.action) if a and a.action else ():
        if f.data_path in now and not f.mute:
            now[f.data_path][f.array_index] = f.evaluate(frame)
        elif f.data_path.startswith("delta_"):
            return None
    turn = mathutils.Quaternion(now["rotation_quaternion"]).normalized() if o.rotation_mode == "QUATERNION" else mathutils.Euler(now["rotation_euler"], o.rotation_mode)
    m = mathutils.Matrix.LocRotScale(mathutils.Vector(now["location"]) + o.delta_location, turn, now["scale"])
    if o.parent is None:
        return m
    up = _pose_at(o.parent, frame)
    return None if up is None else up @ o.matrix_parent_inverse @ m


def _views(p):
    """The shot as it was framed: (camera, frame, where it is, how much longer its lens is than now). A cut to another
    camera by a marker counts too."""
    sc = _scene()
    if sc.camera is None:
        return []
    cuts = sorted(((m.frame, m.camera) for m in sc.timeline_markers if m.camera), key=lambda x: x[0])
    spans = [(max(f, sc.frame_start), min(cuts[i + 1][0] - 1 if i + 1 < len(cuts) else sc.frame_end, sc.frame_end), c) for i, (f, c) in enumerate(cuts)]
    spans = [q for q in spans if q[0] <= q[1]] or [(sc.frame_start, sc.frame_end, sc.camera)]
    out = [(sc.camera, sc.frame_current, sc.camera.matrix_world.copy(), 1.0)] if sc.camera.type == "CAMERA" else []
    for a, b, cam in spans:
        if cam.type != "CAMERA":
            continue
        moves, q = False, cam
        while q is not None:
            moves |= bool(q.animation_data and (q.animation_data.action or len(q.animation_data.nla_tracks) or len(q.animation_data.drivers)) or len(q.constraints))
            q = q.parent
        lens = cam.data.animation_data.action if cam.data.animation_data else None
        lens = next((f for f in _curves(lens) if f.data_path == "lens"), None) if lens else None
        if not moves and lens is None:
            out.append((cam, a, cam.matrix_world.copy(), 1.0))
            continue
        for frame in sorted({int(round(v)) for v in np.linspace(a, b, min(b - a + 1, SHOT_FRAMES))}):
            at = _pose_at(cam, frame)
            if at is None:
                say = f"{cam.name} is moved by a constraint, a driver or a strip, so only the picture on frame {sc.frame_current} was checked for new plants"
                if say not in p.notes:
                    p.notes.append(say)
                break
            out.append((cam, frame, at, lens.evaluate(frame) / cam.data.lens if lens else 1.0))
    return out


def _in_shot(cam, where, longer, at, wide, tall):
    """The share of the camera's picture each plant could cover: the box around it, cut at the edges of the frame."""
    sc = _scene()
    inv = np.array(where.normalized().inverted())
    corner = np.array([[a, b, c] for a in (-1, 1) for b in (-1, 1) for c in (0, 1)], float)
    q = at[:, None, :] + corner[None] * np.stack([wide, wide, tall], -1)[:, None, :]
    q = q @ inv[:3, :3].T + inv[:3, 3]
    frame = np.array([list(v) for v in cam.data.view_frame(scene=sc)])  # the picture's corners in front of the camera
    lo, hi = frame[:, :2].min(0), frame[:, :2].max(0)
    if cam.data.type != "ORTHO":
        lo, hi = lo / -frame[0, 2] / longer, hi / -frame[0, 2] / longer
        deep = -q[..., 2]
        ahead = deep > cam.data.clip_start
        xy = q[..., :2] / np.maximum(deep, 1e-3)[..., None]
        xy = np.where(ahead[..., None], xy, np.where(q[..., :2] > 0, 1e3, -1e3))  # beside or behind the lens: off to that side
    else:
        ahead, xy = -q[..., 2] > cam.data.clip_start, q[..., :2]
    size = np.maximum(np.minimum(xy.max(1), hi) - np.maximum(xy.min(1), lo), 0)
    return np.where(ahead.any(1), size.prod(1) / (hi - lo).prod(), 0.0)


def _clear_view(p, layer, sources, made, there, clash):
    """Ask before a new plant stands in the shot the artist has framed. What was there before is part of that shot."""
    if p.way == "redo":
        ids = np.setdiff1d(np.array(p.step.get("cleared", {}).get(layer["id"], []), np.int32), there)
        return _left_out(made, ids) if len(ids) else made
    fresh = ~np.isin(made["id"], there)
    if p.book is None or p.way != "change" or not fresh.any():
        return made
    views = p.views = _views(p)
    if not views:
        return made
    if sources:
        flat = [S.tris(o)[0] - np.array(o.matrix_world.translation) if o is not None else [] for o in sources]
        box = np.array([[*np.abs(c[:, :2]).max(0), c[:, 2].max()] if len(c) else [0, 0, 0] for c in flat])
        half, tall = box[:, :2].max(1)[made["variant"]] * made["grow"], np.maximum(box[:, 2], 0.01)[made["variant"]] * made["grow"]
    else:
        size = layer["size"] or M.SIZES[layer["kind"]]
        wide = {k: v["wide"] for k, v in G.SPECIES.items()} if F.new(layer) else {"pine": 0.18}
        half, tall = {"flower": 0.35, "reed": 0.3, **wide}.get(layer["kind"], 0.52) * size * made["grow"], size * made["grow"]
    share, seen = np.zeros(len(fresh)), np.zeros(len(fresh), int)
    for n, (cam, _frame, where, longer) in enumerate(views):
        k = np.flatnonzero(fresh & (np.hypot(*(made["co"][:, :2] - np.array(where.translation)[:2]).T) < 60 * longer * np.maximum(half, tall)))
        if len(k):
            got = _in_shot(cam, where, longer, made["co"][k].astype(float), half[k], tall[k])
            better = got > share[k]
            share[k[better]], seen[k[better]] = got[better], n
    k = np.flatnonzero(share > HIDES)
    if not len(k):
        return made
    cam, frame, *_ = views[seen[k[share[k].argmax()]]]
    share = share[k]
    ids = made["id"][k[np.argsort(-share)]].tolist()
    got = clash(f"view:{layer['id']}", "hides_your_shot", f"{len(k)} new {layer['id']} would stand in the picture of {cam.name}{f' on frame {frame}' if len(views) > 1 else ''}; the largest covers up to {share.max():.0%} of it. clear leaves those out; leave plants them", ["clear", "leave"], [layer["id"], cam.name],
                plants=ids[:50], covers=round(float(share.max()), 3), frame=frame)
    return _left_out(made, ids) if got == "clear" else made


def _left_out(made, ids):
    keep = ~np.isin(made["id"], ids)
    return {**{q: v[keep] if q in ("co", "id", "variant", "grow", "turn", "made") else v for q, v in made.items()}, "cleared": np.union1d(made.get("cleared", np.zeros(0, np.int32)), ids).astype(np.int32), "still": False}


def _still_clear(p, layer, ask, there, clash):
    """Ask before trees that already stand grow over more of the shot than they did."""
    ident = layer["id"]
    at = _stand(there.get(ident, [None])[0])
    if at is None or not len(at["co"]) or any(c["id"] == f"view:{ident}" for c in p.conflicts):
        return
    views = p.views = p.views or _views(p)
    if not views:
        return
    eyes = np.array([where.translation[:2] for _cam, _frame, where, _longer in views])
    longer = max(q[3] for q in views)

    def cover(k, crown):  # a row for each picture of the shot
        half, foot, top = crown
        return np.array([_in_shot(cam, where, more, at["co"][k] + np.array([0, 0, 1.0]) * (foot * at["grow"][k])[:, None], half * at["grow"][k], (top - foot) * at["grow"][k]) for cam, _frame, where, more in views])
    trees = []
    for part, o in p.actions:
        if getattr(part, "grown", None) != ident or o is None or o.type != "MESH" or "shape" not in part.write:
            continue
        k = np.flatnonzero(at["variant"] == int(part.id.rpartition(".")[2]))
        was, now = F.crown_of_mesh(o), F.crown_of(part.made)
        k = k[np.linalg.norm(at["co"][k, None, :2] - eyes[None], axis=2).min(1) < 60 * longer * max(now[0], now[2])]
        if len(k):
            before, after = cover(k, was), cover(k, now)
            i = np.unravel_index((after - before).argmax(), after.shape)
            trees.append((float(after[i] - before[i]), float(after[i]), k, before, was[1] - now[1], int(part.id.rpartition(".")[2]), views[i[0]]))
    over = [t for t in trees if t[0] > HIDES]
    if not over:
        return
    more, worst = {}, max(over, key=lambda t: t[0])
    cam, frame = worst[6][:2]
    if layer["kind"] != "pine":  # would a higher trunk do?
        lift = G.species(layer["kind"], layer.get("age"), layer.get("trunk"))["clear"] + max(0.0, *(t[4] for t in over)) / (layer["size"] or M.SIZES[layer["kind"]])
        for t in (round(lift + d, 2) for d in (0.03, 0.09, 0.15, 0.21)):
            if t > 0.7:
                break
            if all((cover(k, F.crown_of(F.grow({**F.recipe(p.spec, layer, i), "trunk": t}))) - before).max() <= HIDES for _m, _s, k, before, _d, i, _v in over):
                rows = [{**x, "trunk": t} if isinstance(x, dict) and x.get("id") == ident else x for x in ask.get("layers", [])]
                more = {"instead": {**ask, "layers": rows if rows != ask.get("layers", []) else rows + [{"id": ident, "trunk": t}]}}
                break
    say = f"{ident} would cover up to {max(t[1] for t in over):.0%} of the picture of {cam.name}{f' on frame {frame}' if len(views) > 1 else ''} with one tree, {worst[0]:.0%} more than now"
    clash(f"view:{ident}", "hides_your_shot", say + (". A higher trunk keeps the view" if more else ""), ["leave"], [ident, cam.name], covers=round(max(t[1] for t in over), 3), **more)


def _in_palette(spec, part):
    """The same plant in the colours of the world's palette."""
    for name in M.palette(spec):
        make, part.key = part.make, M.digest(part.key, "palette", name)
        part.make = lambda: M.toned(make(), name)
    return part


def _layer_parts(p, layer, land, there, known, clash, resolve, force):
    spec, root = p.spec, p.root
    ident = layer["id"]
    sources = []
    if layer["objects"]:
        for name in layer["objects"]:
            stays = known.get(f"{ident}.{len(sources)}")
            if stays and _deleted(root, name):
                p.notes.append(f"{name}, which {ident} copies, was deleted. The copies stay, made from what it was; give {ident} other objects to change that")
                p.parts.append(Part(f"{ident}.{len(sources)}", "copy", stays["key"], None, f"{ident} {name}"))
                p.parts[-1].source = None
                sources.append(next(iter(there.get(p.parts[-1].id, [])), None))  # its copy stands in for it
                continue
            o = _need(root, name)
            if o.type not in S.SURFACES and not S.shows(o):
                raise OpError(f"{o.name} has no surface to copy")
            p.refs[name] = o
            sources.append(o)
            p.parts.append(Part(f"{ident}.{len(sources) - 1}", "copy", M.digest("copy", name, layer["ground"], _outline_local(o)), None, f"{ident} {name}"))
            p.parts[-1].source = o
        weights = layer["weights"] or [1.0] * len(sources)
    else:
        kind, size = layer["kind"], layer["size"] or M.SIZES[layer["kind"]]
        many = {"blossom": 3, "flower": 4}.get(kind, 3)
        weights = [1.0] * many
        grown = F.new(layer)
        for i in range(many) if grown else ():
            how = F.recipe(spec, layer, i)
            p.parts.append(_in_palette(spec, Part(f"{ident}.{i}", "mesh", F.key(layer, how), lambda h=how: F.grow(h), f"{ident} {i}")))
            p.parts[-1].grown = ident
        if F.is_tree(layer):
            season = spec["season"]
            for name, level, n in F.shape_ids(layer, season):
                p.parts.append(Part(name, "mesh", M.digest("leaf", layer["look"], kind, name.rpartition(".")[2]), lambda a=level, b=n: G.shapes(kind, season)[a][b], f"{ident} leaves {name.rpartition('.')[2]}"))
                p.parts[-1].leaves = ident
        for i in () if grown else range(many):
            seed = M.stream_key(spec["seed"], ident, i) % 1_000_000 // 4 * 4 + i
            key = M.digest(M.VERSION, kind, size, seed, spec["season"] if kind in ("flower", "reed", "blossom", "grass", "broadleaf", "bush", "rock") else "", layer["bloom"] if kind == "blossom" else 1)
            p.parts.append(_in_palette(spec, Part(f"{ident}.{i}", "mesh", key, lambda k=kind, s=size, q=seed: _plant(k, s, q, spec["season"], layer["bloom"]), f"{ident} {i}")))
    for a in layer["avoid"]:
        if _deleted(root, a["object"]):
            p.notes.append(f"{a['object']}, which {ident} keep away from, was deleted, so that rule rests")
        else:
            p.refs[a["object"]] = _need(root, a["object"])
    avoid = [a for a in layer["avoid"] if a["object"] in p.refs]
    surface = None
    if layer["surface"] and known.get(ident) and _deleted(root, layer["surface"]):
        p.notes.append(f"{layer['surface']}, which {ident} grow on, was deleted. So {ident} stay as they are; give the layer another surface, or remove it")
        p.parts.append(Part(ident, "layer", known[ident]["key"], None, ident))
        p.parts[-1].layer, p.parts[-1].count = layer, len(weights)
        return
    if layer["surface"]:
        surface = p.refs[layer["surface"]] = _need(root, layer["surface"])
    gone = p.promoted.get(ident, [])
    live = [(q["id"], root.get(f"own {ident}/{q['id']}") if root is not None else None) for q in gone]
    live = [(i, o) for i, o in live if isinstance(o, bpy.types.Object) and o.users_scene]
    look = {k: v for k, v in layer.items() if k not in ("bloom", "size", "ground", "look", "age", "trunk") and not (k in ("wild", "under") and not v)}
    if layer.get("wild") and F.is_tree(layer):
        look["crown"] = F.crown_width(layer)
    deps = [M.VERSION, spec["seed"], look, sorted(q["id"] for q in gone), [[i, np.array(o.matrix_world.translation).round(5).tolist()] for i, o in live],
            [[_outline(p.refs[a["object"]]), a["distance"]] for a in avoid], [[b[k] for k in ("from", "to", "width")] for b in spec["bridges"]],
            [h["seen"] for h in spec["hold"]], *(kit.stamp(spec) for k, kit in M.KITS.items() if spec[k] and getattr(kit, "plants", True))]
    if surface is not None:
        deps += [_outline(surface), spec["size"]]
    else:
        deps += [M.digest(land.z, land.shore, land.path)]
    years = M.KITS["ecology"].of(spec, ident)
    if (spec.get("style") or {}).get("density") == 0 and layer["count"] is None:
        deps += ["none"]  # not even the few that the thinnest planting has
    if years:
        deps += [M.KITS["ecology"].key(p, years)]
        p.first.pop(ident, None)  # who stands is up to the years, not to who stood before
    else:
        deps += F.canopy_key(p, layer)
    rec = known.get(ident)
    o = there.get(ident, [None])[0]
    key = M.digest(deps, p.first.get(ident))
    part = Part(ident, "layer", key, None, ident)
    part.layer, part.count = layer, len(weights)
    p.parts.append(part)
    if rec and rec["key"] == key and ident not in force and o is not None:
        return
    hand = _by_hand(o) if ident not in force and (ident, "shape") not in force else None
    # What stands keeps its place, and new places only fill what is free: always for an exact number, and for a layer
    # small enough that every plant counts. Grass by the thousand is only a texture and follows the rules alone.
    if p.way not in ("undo", "redo", "back_to"):
        ids = _values(o.data, "id", "value", 1, np.int32) if o is not None else None
        if years:
            pass
        elif ids is not None and (layer["count"] is not None or len(ids) <= COMPOSED):
            blob = sorted(set(ids.tolist()) | (set(hand["gone"].tolist()) if hand else set()))
            p.first[ident] = M.digest(blob)
            p.blobs[p.first[ident]] = blob
        elif layer["count"] is None:
            p.first.pop(ident, None)
    part.key = M.digest(deps, p.first.get(ident))
    progress(f"planting {ident}")
    said = len(p.conflicts)
    first = p.blobs.get(p.first.get(ident))
    raw = _layer_then(p, part, root, o, lambda: _plant_out(p, layer, land, surface, weights, gone, live, first, clash)) if p.way in ("undo", "back_to") else None
    if part.whole is not None:
        part.made, part.merged = raw, False
        return
    if raw is None:
        raw = MADE.get(part.key + ident) or _plant_out(p, layer, land, surface, weights, gone, live, first, clash)
    if "past" in raw:  # what happened in those years, also if the places were known already
        years["past"] = copy.deepcopy(raw["past"])
    if "all" not in raw and len(p.conflicts) == said and not resolve.get(ident + ":fit"):  # one that did not fit has to say so again
        _once(part.key + ident, lambda: raw)
    part.made = _with_yours(p, ident, raw, hand, p.land_was if surface is None else None, land, layer["spacing"], clash)
    part.made["variant"] = part.made["variant"].clip(0, len(weights) - 1)
    part.merged = hand is not None
    part.made = _clear_view(p, layer, sources, part.made, _values(o.data, "id", "value", 1, np.int32) if o is not None and o.type == "MESH" and o.data.attributes.get("id") else np.zeros(0, np.int32), clash)


def _outline_local(o):
    """An object's own shape and turn, without where it stands: a source parked elsewhere is the same source."""
    m = np.array(o.matrix_world.to_3x3(), dtype=np.float32)
    return M.digest(o.instance_collection.name if S.shows(o) else o.data.name, m)


def _places(p, layer, land, surface, gone, live, years=False, share=None):
    """Every place a layer could use, which of them are allowed (ok), and what ruled out the others. With years, the places
    one plant after another may take, before anything that depends on what else stands there."""
    spec = p.spec
    gap = layer["spacing"]
    if surface is not None:
        tree, lo, hi = _surface(surface)
    else:
        lo, hi = (land.x0, land.y0), (land.x0 + land.size, land.y0 + land.size)
    share = share or (M.share_for(layer["density"], gap) if layer["count"] is None and not years else 1.0)
    if (spec.get("style") or {}).get("density") == 0 and layer["count"] is None and not years:
        share = 0.0  # none means none, not the fewest there can be
    may = None
    if surface is None and layer["shore"]:
        def may(x0, y0, x1, y1):
            i0, i1 = (int(np.clip((v - land.x0) / land.cell, 0, land.n - 1)) for v in (x0, x1))
            j0, j1 = (int(np.clip((v - land.y0) / land.cell, 0, land.n - 1)) for v in (y0, y1))
            part = land.shore[j0:j1 + 2, i0:i1 + 2]
            return part.min() <= layer["shore"][1] and part.max() >= layer["shore"][0]
    try:
        c = M.spots(spec, layer, lo, hi, share, may)
    except ValueError as e:
        raise OpError(str(e)) from None
    r = c["rank"]
    ok = np.ones(len(r), bool)
    dropped = {}

    def cut(label, keep):
        nonlocal ok
        n = int(ok.sum())
        ok &= keep
        dropped[label] = n - int(ok.sum())
    x, y = c["x"], c["y"]
    lo_s, hi_s = layer["scale"]
    grow = lo_s + (hi_s - lo_s) * M.rand(c["key"], c["i"], c["j"], c["k"], 3)
    wide = grow * (layer["size"] or M.SIZES["rock"]) * 0.7 if layer["kind"] == "rock" else np.zeros(len(r))  # a stone needs room, not only a place for its middle
    if surface is not None:
        z, nor = np.full(len(x), np.nan), np.zeros((len(x), 3))
        k = np.flatnonzero(ok)
        top = tree["top"]
        for i, a, b in zip(k.tolist(), x[k].tolist(), y[k].tolist()):
            hit, n, _f, _d = tree["bvh"].ray_cast((a, b, top), (0, 0, -1))
            if hit is not None:
                z[i], nor[i] = hit.z, n if n.z >= 0 else -n
        cut("off_the_surface", np.isfinite(z))
    else:
        z, nor = land.at(land.z, x, y), None
        shore = land.at(land.shore, x, y)
        if layer["shore"]:
            cut("shore", (shore >= layer["shore"][0]) & (shore <= layer["shore"][1]))
        else:
            cut("water", shore >= 0.05)
        if layer["off_path"]:
            cut("path", np.max([land.at(land.path, x + a * wide, y + b * wide) for a, b in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1))], 0) < 0.35)
    if layer["height"]:
        cut("height", (z >= layer["height"][0]) & (z <= layer["height"][1]))
    if layer["slope"]:
        deg = land.at(land.slope, x, y) if surface is None else np.degrees(np.arccos(np.clip(nor[:, 2], -1, 1)))
        cut("slope", (deg >= layer["slope"][0]) & (deg <= layer["slope"][1]))
    if layer["clump"] is not None and layer["clump"] < 1:
        patch = M.fbm(x / (gap * 9), y / (gap * 9), c["key"] + 9, 2)
        cut("clump", patch > _above(layer["clump"]))
    if F.wild(layer) and not years:
        good, dark, trunk = F.fit(p, land if surface is None else None, layer, x, y, z, nor)
        if layer["under"]:
            cut("canopy", dark > F.SHADED)
        if layer["wild"]:
            cut("habitat", M.rand(c["key"], c["i"], c["j"], c["k"], 6) < 1 - layer["wild"] * (1 - good))
        if layer["kind"] is not None:
            cut("trunks", trunk > 1.0)
    for q in layer["clear"]:
        cut("clear", np.hypot(x - q["at"][0], y - q["at"][1]) >= q["radius"])
    if surface is None:
        for b in spec["bridges"]:
            line = np.array([b["from"], b["to"]], float)
            d, _ = M.to_line(x, y, line, np.array([0, math.dist(*line)]), b["width"] / 2 + 0.6 + wide.max(initial=0))
            cut("bridge", d > b["width"] / 2 + 0.15 + wide)
        for name, kit in M.KITS.items():
            if spec[name]:
                cut(name, kit.keep_off(spec, x, y, wide, layer["kind"], grow * (layer["size"] or M.SIZES.get(layer["kind"], 0))))
        for h in spec["hold"]:
            k = np.flatnonzero(ok)
            near = np.zeros(len(ok), bool)
            near[k] = W._within(*_footprint(p.refs[h["object"]]), x[k], y[k], 0.12)
            cut("held", ~near)
    for a in [a for a in layer["avoid"] if a["object"] in p.refs]:
        k = np.flatnonzero(ok)
        near = np.zeros(len(ok), bool)
        near[k] = W._within(*_footprint(p.refs[a["object"]]), x[k], y[k], a["distance"])
        cut("avoid", ~near)
    if gone:
        cut("taken_out", ~np.isin(c["id"], [q["id"] for q in gone]))
        for _i, o in live:
            t = o.matrix_world.translation
            cut("near_yours", np.hypot(x - t.x, y - t.y) >= gap * 0.999)
    return c, ok, grow, z, nor, dropped


def _plant_out(p, layer, land, surface, weights, gone, live, first, clash):
    years = M.KITS["ecology"].of(p.spec, layer["id"])
    if years:
        c, keep, grow, z, nor, dropped = M.KITS["ecology"].stand(p, years, layer, land, gone, live)
    else:
        c, keep, grow, z, nor, dropped = _pick(p, layer, land, surface, gone, live, first, clash)
    if len(keep) > MAX_PLANTS:
        raise OpError(f"{layer['id']}: {len(keep)} plants, at most {MAX_PLANTS}")
    x, y = c["x"], c["y"]
    keep = keep[np.argsort(c["id"][keep])]
    i, j, q = c["i"][keep], c["j"][keep], c["k"][keep]
    grow = grow[keep]
    u = [None] + [M.rand(c["key"], i, j, q, n) for n in (4, 5)]
    nor = nor[keep] if nor is not None else land.normal(x[keep], y[keep])
    align = layer["align"] if layer["align"] is not None else 0.8 if layer["kind"] == "rock" else 0.0
    turn = W._quats(nor, u[1] * math.tau, align, 0, None)
    variant = np.searchsorted(np.cumsum(weights) / sum(weights), u[2], side="right").clip(0, len(weights) - 1)
    pos = np.stack([x[keep], y[keep], z[keep] - (0.02 if layer["ground"] and surface is None else 0) * grow], -1)
    return {"co": pos.astype(np.float32), "id": c["id"][keep].astype(np.int32), "variant": variant.astype(np.int32), "grow": grow.astype(np.float32), "turn": turn.astype(np.float32), "dropped": dropped, **({"past": copy.deepcopy(years["past"])} if years else {})}


def _pick(p, layer, land, surface, gone, live, first, clash):
    """The places a layer takes. Places are given away in the order of their ranks, so a few plants on wide land need only the
    lowest ranks: what those give is what all of them would."""
    if layer["count"] is not None and surface is None:
        want = max(layer["count"] - len(gone), 0)
        share = 12 * want * (layer["spacing"] / land.size) ** 2 / M.PER_CELL
        while share < 0.3:
            got = _picked(p, layer, land, surface, gone, live, first, None, share)
            if len(got[1]) >= want and (first is None or np.isin(first, got[0]["id"]).all()):
                return got
            share = max(share * 4, 0.001)
    return _picked(p, layer, land, surface, gone, live, first, clash, None)


def _picked(p, layer, land, surface, gone, live, first, clash, share):
    c, ok, grow, z, nor, dropped = _places(p, layer, land, surface, gone, live, share=share)
    x, y, r, gap = c["x"], c["y"], c["rank"], layer["spacing"]
    k = np.flatnonzero(ok)
    late = ~np.isin(c["id"][k], first) if first is not None else np.zeros(len(k), bool)
    order = np.lexsort((c["id"][k], r[k], late))
    keep = k[M.apart(x[k], y[k], gap, order)] if len(k) else k
    if layer.get("wild") and layer["kind"] in G.TREES and len(keep):
        keep = keep[F.room(p, layer, x[keep], y[keep], grow[keep], np.arange(len(keep)))]
    dropped["spacing"] = len(k) - len(keep)
    want = max(layer["count"] - len(gone), 0) if layer["count"] is not None else None
    if want is not None and len(keep) < want and clash:
        worst = max(dropped, key=dropped.get)
        clash(layer["id"] + ":fit", "does_not_fit", f"only {len(keep)} of {want} {layer['id']} fit; {worst} rules out the most places ({dropped[worst]}). Lower count or loosen {worst}",
              ["fewer"], [layer["id"]], fits=len(keep), ruled_out=dropped)
    if want is not None:
        keep = keep[:want]
    return c, keep, grow, z, nor, dropped


def _above(cover):
    """The noise level that leaves this share of the land above it (the noise is close to a bell curve of width 0.27)."""
    lo, hi = -3.0, 3.0
    for _ in range(40):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if 0.5 * math.erfc(mid / math.sqrt(2)) > cover else (lo, mid)
    return lo * 0.27


def _surface(o):
    co, tri = S.tris(o)
    if not len(tri):
        raise OpError(f"{o.name} has no faces to plant on")
    return {"bvh": BVHTree.FromPolygons(co.tolist(), np.asarray(tri).tolist()), "top": float(co[:, 2].max()) + 1}, co[:, :2].min(0), co[:, :2].max(0)


def _plant(kind, size, seed, season, bloom):
    """One ready-made plant or rock."""
    if kind == "flower":
        return P.flower(size, seed, season)
    if kind == "reed":
        return P.reed(size, seed, season)
    if kind == "blossom":
        return P.tree(size, seed, season, bloom)
    co, faces, mats = W._prop_geometry(kind, size, seed, 1.0 if kind in ("rock", "grass") else 0.35)
    colours = [W.PROP_COLORS[kind]] if kind in ("rock", "grass") else [W.PROP_COLORS["bark"], W.PROP_COLORS[kind]]
    if kind != "rock" and kind != "pine" and season != "summer":
        colours[-1] = {"spring": (0.10, 0.185, 0.035), "autumn": (0.36, 0.16, 0.03), "winter": (0.30, 0.25, 0.17)}[season]
    slots = ["stone"] if kind == "rock" else ["leaf"] if kind == "grass" else ["bark", "leaf"]
    return {"co": np.asarray(co, np.float32), "loops": np.concatenate([np.array(f) for f in faces]).astype(np.int32), "sizes": np.array([len(f) for f in faces], np.int32),
            "slot": np.array(mats, np.int32), "tint": np.array(colours, np.float32)[np.array(mats)], "mats": slots, "smooth": kind == "rock", "at": [0, 0, 0],
            **({"cover": np.tile(np.array([*MOSS[season], 1], np.float32), (len(co), 1))} if kind == "rock" else {})}


# ---------------------------------------------------------------- writing

def _base_in(part):
    """The same for the book: a mesh an earlier version made stays known by the shape it was given then."""
    got = _base(part)
    return {**got, "shape": part.older} if getattr(part, "older", None) else got


def _base(part):
    """What the generator made, in the same form as _now reads it back."""
    if part.kind == "layer":
        m = part.made
        return {"shape": M.digest(m["co"].ravel(), m["id"], m["variant"], m["grow"], m["turn"].ravel()), "place": _place_at((0, 0, 0))}
    if part.kind == "ground":
        return {"shape": "as made", "paint": "as made", "place": _place_at(part.at)}
    if part.kind == "lamp":
        return {"place": M.digest(part.made["set"], "", "XYZ"), "look": M.digest(part.made["look"])}
    return _made_as(part.made)


def _made_as(m):
    """What _now says about a mesh that nobody has touched since it was made."""
    return {"shape": M.digest(m["co"].ravel(), m["loops"], m["sizes"]), "place": _place_at(m["at"], m.get("yaw", 0.0))}


def _pose(at, turn):
    return mathutils.Matrix.LocRotScale(mathutils.Vector(at), mathutils.Euler((0, 0, turn)), None)


def _place_at(at, turn=0.0):
    m = np.eye(4, dtype=np.float32)
    if turn:
        m[:3, :3] = np.array(mathutils.Euler((0, 0, turn)).to_matrix(), np.float32) + 0.0  # Blender's own sums for an object, so it reads back the same; no -0
    m[:3, 3] = at
    return M.digest(m, "")


def _other_times(o, made):
    """Whether something that moves along a way would be elsewhere on it at some moment than the tables in the scene say."""
    keys = [k for k in TIMES if k in (made or {})]
    was = [_values(o.data, k, "vector", 3) for k in keys]
    if not keys or any(v is None or len(v) != made[k].size for k, v in zip(keys, was)):
        return False
    return any(not np.array_equal(v, made[k].ravel()) for k, v in zip(keys, was))


def _in_place(me, made):
    """Whether a new shape goes into the mesh there is, with all that was added to it, or takes a new mesh. Ways of edges alone have no faces to tell them by."""
    return "edges" not in made and _same_faces(me, made)


def _same_faces(me, made):
    a, b = _faces(me)
    return len(me.vertices) == len(made["co"]) and np.array_equal(a, made["loops"]) and np.array_equal(b, made["sizes"])


def _material(p, role):
    """This world's own copy of a material, made once. After that it belongs to whoever edits it."""
    m = _roles(p).get(role)
    if m is None:
        m = bpy.data.materials.new(f"{p.world} {role}")
        p.born.append(("materials", m))
        m[TAG] = f"{p.wid}/mat.{role}"
        MATERIALS[role](m)
        p.roles[role] = m
    return m


def _ground_look(m):
    nt, bsdf = W._nodes(m)
    pos = W._node(nt, "ShaderNodeNewGeometry").outputs["Position"]
    n = W._node(nt, "ShaderNodeTexNoise", {"Vector": pos, "Scale": 5.0, "Detail": 8.0, "Roughness": 0.65})
    shade = W._node(nt, "ShaderNodeMapRange", {"Value": n.outputs[0], "To Min": 0.5, "To Max": 1.5})
    W._colour_times(nt, bsdf, "ground", shade.outputs[0])
    bump = W._node(nt, "ShaderNodeBump", {"Height": n.outputs[0], "Strength": 0.6, "Distance": 0.06})
    nt.links.new(bump.outputs[0], bsdf.inputs["Normal"])
    wet = W._node(nt, "ShaderNodeMapRange", {"Value": W._node(nt, "ShaderNodeAttribute", attribute_name="shore").outputs["Fac"], "From Min": -0.1, "From Max": 0.7, "To Min": 0.32, "To Max": 0.93})
    nt.links.new(wet.outputs[0], bsdf.inputs["Roughness"])


def _water_look(m):
    """Clear at the edge, tinted where it is deep, mirror-like at a low angle. The bed shows through; it is not bent as real refraction would."""
    nt, bsdf = W._nodes(m)
    out = next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL")
    pos = W._node(nt, "ShaderNodeNewGeometry").outputs["Position"]
    big = W._node(nt, "ShaderNodeTexNoise", {"Vector": pos, "Scale": 2.2, "Detail": 3.0, "Distortion": 0.6})
    bump = W._node(nt, "ShaderNodeBump", {"Height": big.outputs[0], "Strength": 0.35, "Distance": 0.05})
    bsdf.inputs["Base Color"].default_value = (0.018, 0.05, 0.04, 1)
    bsdf.inputs["Roughness"].default_value = 0.04
    bsdf.inputs["IOR"].default_value = 1.333
    nt.links.new(bump.outputs[0], bsdf.inputs["Normal"])
    clear = W._node(nt, "ShaderNodeBsdfTransparent", {"Color": (0.72, 0.9, 0.86, 1)})
    deep = W._node(nt, "ShaderNodeAttribute", attribute_name="depth").outputs["Fac"]
    body = W._node(nt, "ShaderNodeMapRange", {"Value": deep, "From Min": 0.0, "From Max": 1.0, "To Min": 0.04, "To Max": 0.5}).outputs[0]
    fres = W._node(nt, "ShaderNodeFresnel", {"IOR": 1.333, "Normal": bump.outputs[0]}).outputs[0]
    mix = W._node(nt, "ShaderNodeMixShader", {0: W._math(nt, "MAXIMUM", body, fres), 1: clear.outputs[0], 2: bsdf.outputs[0]})
    nt.links.new(mix.outputs[0], out.inputs["Surface"])


def _tinted(rough, scale, lo, hi, bump=0.0, stretch=None, through=0.0):
    """A material that multiplies each face's own colour by noise."""
    def make(m):
        nt, bsdf = W._nodes(m)
        at = W._node(nt, "ShaderNodeTexCoord").outputs["Object"]
        if stretch:
            at = W._node(nt, "ShaderNodeMapping", {"Vector": at, "Scale": stretch}).outputs[0]
        n = W._node(nt, "ShaderNodeTexNoise", {"Vector": at, "Scale": scale, "Detail": 7.0, "Roughness": 0.6})
        r = W._node(nt, "ShaderNodeMapRange", {"Value": n.outputs[0], "To Min": lo, "To Max": hi})
        W._colour_times(nt, bsdf, "tint", r.outputs[0])
        bsdf.inputs["Roughness"].default_value = rough
        if bump:
            b = W._node(nt, "ShaderNodeBump", {"Height": n.outputs[0], "Strength": 0.5, "Distance": bump})
            nt.links.new(b.outputs[0], bsdf.inputs["Normal"])
        if through:  # light through thin leaves and petals
            out = next(x for x in nt.nodes if x.type == "OUTPUT_MATERIAL")
            t = W._node(nt, "ShaderNodeBsdfTranslucent", {"Color": W._node(nt, "ShaderNodeAttribute", attribute_name="tint").outputs["Color"]})
            mix = W._node(nt, "ShaderNodeMixShader", {0: through, 1: bsdf.outputs[0], 2: t.outputs[0]})
            nt.links.new(mix.outputs[0], out.inputs["Surface"])
    return make


def _stone_look(m):
    """Bare stone with moss, or snow, on whatever faces up."""
    nt, bsdf = W._nodes(m)
    geo = W._node(nt, "ShaderNodeNewGeometry")
    at = W._node(nt, "ShaderNodeTexCoord").outputs["Object"]
    n = W._node(nt, "ShaderNodeTexNoise", {"Vector": at, "Scale": 6.0, "Detail": 9.0, "Roughness": 0.68})
    big = W._node(nt, "ShaderNodeTexNoise", {"Vector": geo.outputs["Position"], "Scale": 1.7, "Detail": 5.0, "Roughness": 0.6}).outputs[0]
    fleck = W._node(nt, "ShaderNodeMapRange", {"Value": n.outputs[0], "From Min": 0.3, "From Max": 0.7, "To Min": 0.45, "To Max": 1.5}).outputs[0]
    up = W._node(nt, "ShaderNodeSeparateXYZ", {"Vector": geo.outputs["Normal"]}).outputs["Z"]
    grown = W._node(nt, "ShaderNodeMapRange", {"Value": W._math(nt, "ADD", up, W._math(nt, "MULTIPLY", big, 1.5)), "From Min": 1.28, "From Max": 1.55}).outputs[0]
    bare = W._node(nt, "ShaderNodeVectorMath", {0: W._node(nt, "ShaderNodeAttribute", attribute_name="tint").outputs["Color"], "Scale": fleck}, operation="SCALE").outputs[0]
    moss = W._node(nt, "ShaderNodeVectorMath", {0: W._node(nt, "ShaderNodeAttribute", attribute_name="cover").outputs["Color"], "Scale": fleck}, operation="SCALE").outputs[0]
    mix = nt.nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    for a, b in ((grown, mix.inputs[0]), (bare, mix.inputs[6]), (moss, mix.inputs[7])):
        nt.links.new(a, b)
    nt.links.new(mix.outputs[2], bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = 0.85
    bump = W._node(nt, "ShaderNodeBump", {"Height": n.outputs[0], "Strength": 0.6, "Distance": 0.03})
    nt.links.new(bump.outputs[0], bsdf.inputs["Normal"])


MATERIALS = {"ground": _ground_look, "water": _water_look, "water.1": L.clear_water, "fall.1": L.white_water, "mist.1": L.mist_look, "wood": _tinted(0.7, 6.0, 0.55, 1.45, 0.012, (1.0, 7.0, 7.0)), "stone": _stone_look,
             **B.LOOKS, "bark": _tinted(0.9, 9.0, 0.5, 1.5, 0.02), "leaf": _tinted(0.6, 3.0, 0.75, 1.25, 0, None, 0.3), "petal": _tinted(0.6, 3.0, 0.9, 1.08, 0, None, 0.4)}


def _mesh(p, part):
    m = part.made
    me = W._build_mesh(f"{p.world} {part.label}"[:63], m["co"], m["loops"], m["sizes"], smooth=m["smooth"])
    p.born.append(("meshes", me))
    if len(m["mats"]) > 1:
        me.polygons.foreach_set("material_index", m["slot"])
    _paint_mesh(me, m)
    if "uv" in m:
        B.write(me, m)
    if "crease" in m:
        me.set_sharp_from_angle(angle=math.radians(m["crease"]))
    if "edges" in m:
        me.edges.add(len(m["edges"]))
        me.edges.foreach_set("vertices", m["edges"].ravel())
        me.update()
    return me


def _paint_mesh(me, m):
    if m.get("by") == "vertex":
        W._attr(me, "tint", "BYTE_COLOR", "CORNER", B.corners(m), "color")
        me.color_attributes.active_color_name = "tint"
        me.color_attributes.render_color_index = me.color_attributes.find("tint")
    elif "tint" in m and "depth" not in m:
        W._tint(me, m["tint"])
    for k, (kind, field) in EXTRA.items():
        if k in m:
            W._attr(me, k, kind, "POINT", m[k], field)


def _wear(p, part, me):
    """Give a mesh whose faces stay the materials its maker names now. Faces with a material of the artist's keep it."""
    made, want = part.made, _slots(p, part, me, part.made)
    n = len(me.polygons)
    if want is None and _misplaced(p, part, me):
        want = list(me.materials)
    if want is None or n != len(made["slot"]):
        return
    has, at = list(me.materials), np.empty(n, np.int32)
    me.polygons.foreach_get("material_index", at)
    want = [_material(p, m) if isinstance(m, str) else m for m in want]
    want += has[len(want):max((i + 1 for o in bpy.data.objects if o.data is me for i, _n in _own_slots(o)), default=0)]  # a place with a material on the object stays
    rec = _known(p, part)
    if "faces" in rec and rec["faces"] != M.digest(at) and not _foreign(p, has) and at.max(initial=0) < len(want):  # given to them by hand
        slot = at.copy()
    else:
        slot, part.dressed = np.asarray(made["slot"], np.int32).copy(), True
    placed = rec.get("faces") == M.digest(at)  # each face is where the world put it, so one of yours goes where the one it stands for goes
    for i, m in enumerate(has):
        if m is not None and _role(p, m) is None and m in want and not (placed and i < rec.get("slots", 0)):
            slot[at == i] = want.index(m)
    part.placed = np.array_equal(slot, made["slot"])

    own = [(o, [(i, q.material) for i, q in enumerate(o.material_slots) if q.link == "OBJECT"]) for o in bpy.data.objects if o.data is me]  # materials on the object and not on its mesh

    def dress(mats, which):
        me.materials.clear()
        for m in mats:
            me.materials.append(m)
        for o, slots in own:
            for i, m in slots:
                if i < len(o.material_slots):
                    o.material_slots[i].link, o.material_slots[i].material = "OBJECT", m
        me.polygons.foreach_set("material_index", which)
        me.update()
    p.back.append(lambda: dress(has, at))
    dress(want, slot)


def _repaint(p, part, me):
    """New colours on the mesh as it is, where nobody painted over the old ones, and new materials."""
    was = {k: _values(me, k, "color", 4) for k in ("tint", "shade", "cover") if k in part.made and _carries(me, k, "color", 4)}
    p.back.append(lambda: ([me.attributes[k].data.foreach_set("color", v) for k, v in was.items()], "tint" in was or "tint" in me.attributes and me.attributes.remove(me.attributes["tint"]), me.update()))
    if _tint_is_ours(p, part, was, me):
        _paint_mesh(me, {k: v for k, v in part.made.items() if k not in EXTRA})
        part.coated.add("tint")
    for k in COATS:
        if k in was and _coat_is_ours(p, part, k, was[k]):
            me.attributes[k].data.foreach_set("color", np.asarray(part.made[k], np.float32).ravel())
            part.coated.add(k)
    _wear(p, part, me)
    me.update()


def _new_object(p, part, data, home):
    o = bpy.data.objects.new(f"{p.world} {part.label}"[:63], data)
    p.born.append(("objects", o))
    o[TAG] = f"{p.wid}/{part.id}"
    home.objects.link(o)
    return o


def _home(p, part):
    """Which collection a part lives in: the world's own, or a layer's set of things to copy."""
    if hasattr(part, "leaves"):
        return _set_of(p, f"{p.wid}/leaves.{part.leaves}", f"{p.world} {part.leaves} leaves")
    if part.kind == "copy" or (part.id.rpartition(".")[0] in {x["id"] for x in p.spec["layers"]}):
        layer = part.id.rpartition(".")[0]
        return _set_of(p, f"{p.wid}/set.{layer}", f"{p.world} {layer} set")
    aside = next((h for h in (kit.aside(p.spec, part.id) for kit in M.KITS.values() if hasattr(kit, "aside")) if h), None)
    if aside:
        c = _set_of(p, f"{p.wid}/set.{aside}", f"{p.world} {aside} set")
        c.use_fake_user = True  # nothing in the scene shows it, and a file only keeps what is used
        return c
    name = next((h for h in (kit.home(p.spec, part.id) for kit in M.KITS.values()) if h), None)
    if name:
        tag = f"{p.wid}/in.{name}"
        c = next((c for c in p.root.children_recursive if c.get(TAG) == tag), None)
        if c is None:
            c = bpy.data.collections.new(f"{p.world} {name}"[:63])
            p.born.append(("collections", c))
            c[TAG] = tag
            p.root.children.link(c)
        return c
    return p.root


def _set_of(p, tag, name):
    c = next((c for c in bpy.data.collections if c.get(TAG) == tag), None)
    if c is None:
        c = bpy.data.collections.new(name[:63])
        p.born.append(("collections", c))
        c[TAG] = tag
    return c


def _deeper(o, made):
    """Whether water lies over another bed than it was made for. Water with other points than the made one is the artist's own."""
    return o.type == "MESH" and len(o.data.vertices) == len(made["co"]) and not np.array_equal(_values(o.data, "depth", "value", 1).ravel() if _carries(o.data, "depth", "value", 1) else [], made["depth"])


def _put(p, part, o):
    """Write one part. Everything it replaces goes on p.back, so a failure later can be taken back."""
    back = p.back.append
    if part.kind == "ground":
        return _put_ground(p, part, o)
    if part.kind == "layer":
        return _put_layer(p, part, o)
    if part.kind == "copy":
        s = part.source
        co = S.tris(s)[0]
        m = s.matrix_world.to_3x3().to_4x4()
        low = float(co[:, 2].min() - s.matrix_world.translation.z) if part.id.rpartition(".")[0] in {x["id"] for x in p.spec["layers"] if x["ground"]} and len(co) else 0.0
        if o is None:
            o = _new_object(p, part, s.data, _home(p, part))
        else:
            was, data, kind, shown = o.matrix_basis.copy(), o.data, o.instance_type, o.instance_collection
            if (data is None) != (s.data is None):
                raise OpError(f"{s.name} is no longer the kind of thing {part.id} was made from; give the layer another id")
            back(lambda: (setattr(o, "matrix_basis", was), setattr(o, "instance_collection", shown), setattr(o, "instance_type", kind)))
            if data is not None:
                back(lambda: setattr(o, "data", data))
                o.data = s.data
        if S.shows(s):
            o.instance_type, o.instance_collection = "COLLECTION", s.instance_collection
        o.matrix_basis = mathutils.Matrix.Translation((0, 0, -low)) @ m
        return o
    if part.kind == "lamp":
        if o is None:
            kept = _comes_back(p, part.id, "object", {k: _base(part).get(k) for k in ("shape", "place")})
            at = kept["at"] if kept else f"kept {p.to}/{part.id}/"
            was = _take_back(p, at + "object") if p.to is not None else None
            part.returns = {k: x for k, x in getattr(part, "returns", {}).items() if not x.get("object")}  # what was let go before it was taken out
            part.write = [*("give back " + k for k in part.returns)] + ["new"] * (was is None)
            if isinstance(was, bpy.types.Object):  # taken out by a change that is gone over, with your work on it
                p.root.objects.link(was)
                was[TAG] = f"{p.wid}/{part.id}"
                back(lambda was=was: (p.root.objects.unlink(was), was.pop(TAG)))
                o = was
        else:
            _keep_lamp(p, part, o)
        if o is None:
            d = bpy.data.lights.new(f"{p.world} sun", "SUN")
            p.born.append(("lights", d))
            o = _new_object(p, part, d, p.root)
        d, was, look = o.data, (o.rotation_mode, o.location.copy(), o.rotation_euler.copy(), o.scale.copy()), (o.data.energy, tuple(o.data.color), o.data.angle)
        parent = o.parent
        back(lambda: (setattr(d, "energy", look[0]), setattr(d, "color", look[1]), setattr(d, "angle", look[2]), setattr(o, "parent", parent), *(setattr(o, k, v) for k, v in zip(("rotation_mode", "location", "rotation_euler", "scale"), was))))
        if {"new", "place"} & set(part.write):
            o.parent = None
            q = part.made["set"].tolist()
            o.rotation_mode, o.location, o.rotation_euler, o.scale = "XYZ", q[:3], q[3:6], q[6:]
        if {"new", "look"} & set(part.write):
            d.energy, d.color, d.angle = float(part.made["look"][0]), part.made["look"][1:4].tolist(), float(part.made["look"][4])
        if "give back place" in part.write:
            q = part.returns["place"]
            o.parent = p.root.get(q["at"] + "parent")
            o.rotation_mode, o.location, o.rotation_euler, o.scale = q["place"][0], q["place"][1:4], q["place"][4:7], q["place"][7:]
        if "give back look" in part.write:
            q = part.returns["look"]["look"]
            d.energy, d.color, d.angle = q[0], q[1:4], q[4]
        return o
    if o is None:
        kept = _comes_back(p, part.id, "object", {k: _base(part).get(k) for k in ("shape", "place")})
        at = kept["at"] if kept else f"kept {p.to}/{part.id}/"
        was = _take_back(p, at + "object") if p.to is not None else None
        returns = {k: x for k, x in getattr(part, "returns", {}).items() if (x["at"] != at or was is None) and not (x.get("object") and "leaf" in part.made)}  # what was let go before it was taken out
        if isinstance(was, bpy.types.Object):  # removed by the change that is being undone, with your work on it
            _bring_home(p, part, was, kept or p.step["kept"].get(part.id, {}) if p.step else kept or {}, at)
            if kept and kept.get("ours"):
                part.known = copy.deepcopy(kept["ours"])
            _give_back(p, part, was, returns)
            return was
        me = _mesh(p, part)
        for role in part.made["mats"]:
            me.materials.append(_material(p, role))
        o = _new_object(p, part, me, _home(p, part))
        o.location = part.made["at"]
        if part.made.get("yaw"):
            o.rotation_euler = (0, 0, part.made["yaw"])
        if part.made.get("helper"):  # there for a game or a solver, never for the picture
            o.hide_render, o.display_type = True, "WIRE"
        _give_back(p, part, o, returns)
        return o
    _keep_work(p, part, o)
    _give_back(p, part, o, {k: x for k, x in getattr(part, "returns", {}).items() if "give back " + k in part.write})
    if "paint" in part.write and "fresh" not in part.made:
        _repaint(p, part, o.data)
    if "shape" in part.write or "paint" in part.write and "fresh" in part.made:
        me = o.data
        if "fresh" in part.made:  # pruned by hand
            new = F.regrow(me, part.made, me.name)
            p.born.append(("meshes", new))
            back(lambda: setattr(o, "data", me))
            o.data = new
            if not part.made["more"]:  # leaves the artist added keep their own colours
                part.coated.add("shade")
            p.drop.append(("meshes", me))
        elif _in_place(me, part.made):  # same build, other sizes: paint, groups and UVs stay
            fields = {"tint": ("color", 4), "cover": ("color", 4), "depth": ("value", 1), "run": ("value", 1), "flow": ("vector", 3), **({k: a[1:] for k, a in G.POINT.items()} if "leaf" in part.made else {}), **{k: (f, FIELDS[t]) for k, (t, f) in EXTRA.items() if k in part.made}}
            tints = {k: _values(me, k, *a, np.int32 if G.POINT.get(k, "F")[0] == "INT" else np.float32) for k, a in fields.items() if _carries(me, k, *a)}

            shape_back = _reshape(me, part.made["co"].ravel())

            def undo():
                shape_back()
                for k, v in tints.items():
                    me.attributes[k].data.foreach_set(fields[k][0], v)
                me.update()
            back(undo)
            if "depth" in part.made:
                _paint_mesh(me, part.made)
            else:  # your colours stay; what else belongs to its shape changes with it
                own = {k for k in COATS if (not _coat_is_ours(p, part, k, tints[k]) if k in tints else _in_its_place(me, k))} | (set() if _tint_is_ours(p, part, tints, me) else {"tint", "by"})
                _paint_mesh(me, {k: v for k, v in part.made.items() if k not in own})
                part.coated |= {k for k in ("tint", *COATS) if k in tints} - own
                if "leaf" in part.made:
                    B.write(me, {k: v for k, v in part.made.items() if k != "uv" and k not in own})
            _wear(p, part, me)
            me.update()
        else:
            new = _mesh(p, part)
            for role in part.made["mats"]:  # one of yours was asked about, and let go
                new.materials.append(_material(p, role))
            for k in me.keys():
                if k != TIED:
                    new[k] = me[k]
            _set_slots(p, o, [])  # asked about, and let go
            back(lambda: setattr(o, "data", me))
            o.data = _tied(p, part, me, new)
            if o.data == new:
                p.last.append(lambda name=me.name: p.renamed.append((new, name)))
            part.dressed = part.remade = True
            part.coated |= {"tint", *COATS}
            p.drop.append(("meshes", me))
    if "times" in part.write:
        me = o.data
        now = {k: part.made[k] for k in TIMES if k in part.made}
        was = {k: _values(me, k, "vector", 3).reshape(-1, 3).copy() for k in now}
        back(lambda: (_paint_mesh(me, was), me.update()))
        _paint_mesh(me, now)
        me.update()
    if "depth" in part.write:
        me = o.data
        was = {k: _values(me, k, *f).copy() for k, f in (("depth", ("value", 1)), ("flow", ("vector", 3))) if _carries(me, k, *f)}
        back(lambda: [me.attributes[k].data.foreach_set("value" if k == "depth" else "vector", v.ravel()) for k, v in was.items()])
        _paint_mesh(me, {k: part.made[k] for k in ("depth", "flow")})
        me.update()
    if "place" in part.write or "carry" in part.write:
        was, parent = o.matrix_basis.copy(), o.parent
        back(lambda: (setattr(o, "parent", parent), setattr(o, "matrix_basis", was)))
        at, turn = mathutils.Vector(part.made["at"]), part.made.get("yaw", 0.0)
        rec = p.book["parts"][part.id]
        if "carry" in part.write and (turn or rec.get("turn")):
            o.matrix_basis = _pose(at, turn) @ _pose(rec["at"], rec.get("turn", 0.0)).inverted() @ was
        elif "carry" in part.write:
            o.matrix_basis = mathutils.Matrix.Translation(at - mathutils.Vector(rec["at"])) @ was
        else:
            o.parent = None
            o.matrix_basis = mathutils.Matrix.Translation(at)
            if turn:
                mode = o.rotation_mode
                back(lambda: setattr(o, "rotation_mode", mode))
                o.rotation_mode, o.rotation_euler = "XYZ", (0, 0, turn)
    return o


_TURNS = ("rotation_mode", "location", "rotation_euler", "rotation_quaternion", "rotation_axis_angle", "scale", "delta_location", "delta_rotation_euler", "delta_rotation_quaternion", "delta_scale")


def _tied(p, part, me, new):
    """A copy that shares its mesh with a part is left with the old one when a change is undone. The mark says so, and doing
    the change again gives the part that very mesh, where nobody touched it since: then both follow the next change again."""
    if p.way == "undo" and _linked(me):
        p.back.append(lambda was=me.get(TIED): me.pop(TIED, None) if was is None else me.__setitem__(TIED, was))
        me[TIED] = f"{p.wid}/{part.id}/{len(p.book['history'])}"
    elif p.way == "redo":
        same = lambda x: x != new and x.users and x.get(TIED) == f"{p.wid}/{part.id}/{len(p.book['history']) + 1}" and len(x.vertices) == len(new.vertices) and list(x.materials) == list(new.materials) and _mesh_print(x) == _mesh_print(new)
        for x in filter(same, bpy.data.meshes):
            p.drop.append(("meshes", new))
            return x
    return new


def _mesh_print(me):
    """Points, faces, what they wear and every value on them, as one short text."""
    loops, sizes = np.empty(len(me.loops), np.int32), np.empty(len(me.polygons), np.int32)
    me.loops.foreach_get("vertex_index", loops)
    me.polygons.foreach_get("loop_total", sizes)
    out = [loops, sizes, _faces_worn(me)]
    for a in sorted((a for a in me.attributes if len(a.data) and not a.name.startswith(".") and a.name not in Y.MARKS), key=lambda a: a.name):
        field = next(f for f in a.data[0].bl_rna.properties if f.identifier in ("vector", "color", "value"))
        out.append(f"{a.name} {a.data_type} {a.domain}")
        if field.type == "STRING":
            out.append([str(x.value) for x in a.data])
        else:
            v = np.empty(len(a.data) * (field.array_length or 1))
            a.data.foreach_get(field.identifier, v)
            out.append(v)
    return M.digest(*out)


def _give_back(p, part, o, returns):
    """Put the shape and the place that somebody had given a part back on it."""
    if "shape" in returns:
        kept, me = returns["shape"], o.data
        if kept.get("object"):
            mine = _kept_mesh(p, kept).copy()
            p.born.append(("meshes", mine))
        else:
            mine = _take_back(p, kept["at"] + "shape")
        p.back.append(lambda: setattr(o, "data", me))
        o.data = mine
        if "slots" in kept:
            _set_slots(p, o, [(i, p.root.get(f"{kept['at']}slot{i}")) for i, _n in kept["slots"]])
        if p.way != "undo" and _linked(mine) and "ours" in kept and part.id in p.keep:  # a linked copy shows it too, and will change with it
            now = mine.copy()
            p.born.append(("meshes", now))
            _pin(p, f"kept {p.book['revision']}/{part.id}/shown", now)
            p.keep[part.id]["shown"] = kept["at"] + "shape"
        if p.way == "undo" and kept.get("shown") and me.users:  # those copies go on showing it as it was, and it is what the older step kept
            was, store, now = p.root.get(kept["at"] + "shown"), p.root.get(kept["shown"]), {k: _values(me, k, "color", 4) for k in ("tint", *COATS) if _carries(me, k, "color", 4)}
            worn, mats = _faces_worn(me), list(me.materials)

            def dress(them):
                if list(me.materials) != them:
                    me.materials.clear()
                    for m in them:
                        me.materials.append(m)
            p.back.append(lambda: (dress(mats), [me.attributes[k].data.foreach_set("color", v) for k, v in now.items()], me.polygons.foreach_set("material_index", worn), p.root.__setitem__(kept["shown"], store)))
            for k in now:
                if was.attributes.get(k):
                    me.attributes[k].data.foreach_set("color", _values(was, k, "color", 4))
            dress(list(was.materials))
            me.polygons.foreach_set("material_index", _faces_worn(was))
            me.update()
            p.root[kept["shown"]] = me
            if store is not None:
                p.drop.append(("meshes", store))
        if kept.get("together"):  # its linked copies showed the same mesh
            for x in [x for x in bpy.data.objects if x.data == me]:
                p.back.append(lambda x=x: setattr(x, "data", me))
                x.data = mine
        if "older" in kept:
            part.older, part.untouched = kept["older"], True
        if "ours" in kept:  # which of its colours the world gave it
            part.known = {**{k: v for k, v in getattr(part, "known", {}).items() if k not in OURS}, **copy.deepcopy({k: v for k, v in kept["ours"].items() if k in OURS})}
            if p.way != "undo" and "older" not in kept and "behind" not in kept and "tint" in part.made and "depth" not in part.made and "fresh" not in part.made and _in_place(mine, part.made):
                _repaint(p, part, mine)
        if kept.get("leaves"):
            F.give_back_shapes(p, o, p.root.get(kept["at"] + "leaves"), kept["leaves"]["per"])
        p.drop.append(("meshes", me))
    if "place" in returns:
        kept, was, parent = returns["place"], o.matrix_basis.copy(), o.parent
        p.back.append(lambda: (setattr(o, "parent", parent), setattr(o, "matrix_basis", was)))
        x = p.root.get(kept["at"] + "object") if kept.get("object") else None
        o.parent = x.parent if x is not None else p.root.get(kept["at"] + "parent")
        o.matrix_basis = x.matrix_basis.copy() if x is not None else mathutils.Matrix([kept["place"][i:i + 4] for i in range(0, 16, 4)])
        exactly = {k: getattr(x, k) for k in _TURNS} if x is not None else kept.get("exactly") or {}
        before = {k: v if isinstance(v := getattr(o, k), str) else v.copy() if hasattr(v, "copy") else tuple(v) for k in exactly}
        p.back.append(lambda: [setattr(o, k, v) for k, v in before.items()])
        for k, v in exactly.items():
            setattr(o, k, v)


def _keep_lamp(p, part, o):
    """The same for the sun: how somebody had set it."""
    rec, note = p.book["parts"].get(part.id), {}
    if not rec or p.way == "undo" or not part.current or o.type != "LIGHT":
        return
    wrote = lambda k: "give back " + k in part.write or k in part.write and part.current[k] != rec["base"][k]
    if wrote("place"):
        note["place"] = [o.rotation_mode, *o.location, *o.rotation_euler, *o.scale]
        if o.parent:
            _pin(p, f"kept {p.book['revision']}/{part.id}/parent", o.parent)
    if wrote("look"):
        note["look"] = [o.data.energy, *o.data.color, o.data.angle]
    if note:
        p.keep[part.id] = {**note, "on": {k: rec["base"].get(k) for k in ("place", "look")}}


def _keep_work(p, part, o):
    """Before hand work is replaced, with a yes, put it where undo finds it. What a step back replaces as well: its undo
    shall find the part as it was, whatever came back with that step."""
    rec = p.book["parts"].get(part.id)
    if not rec or p.way == "undo" or not part.current:
        return
    note = {}
    at = f"kept {p.book['revision']}/{part.id}/"
    dated = rec.get("maker", 1) != M.MADE_BY and {"shape", "paint"} & set(part.write)  # an earlier version made it, so it can not be made again as it is
    behind = p.way != "change" and "paint" in part.write and part.current["shape"] != rec["base"]["shape"] or part.id in p.astray | set(p.adopt) and {"shape", "paint"} & set(part.write)  # kept as it was when the rest changed: what is asked for does not tell its colours
    linked = _linked(o.data)
    recoloured = linked and dated and "shape" not in part.write  # its copies get the new colours too, and have to come back with it
    shared = "shape" in part.write and linked and "fresh" not in part.made and not _in_place(o.data, part.made)
    if "give back shape" in part.write or shared or dated or behind or "shape" in part.write and (part.current["shape"] != rec["base"]["shape"] or p.resolve.get(f"{part.id}:data") == "take" or not _in_place(o.data, part.made) and _added(p, o, rec)):
        me = o.data
        if not (shared and me.users > 1):  # one that a linked copy shows too is kept itself, so that undo ties them together again
            me = me.copy()
            p.born.append(("meshes", me))
        _pin(p, at + "shape", me)
        note["slots"] = _own_slots(o)
        for i, n in note["slots"]:
            if n:
                _pin(p, f"{at}slot{i}", o.material_slots[i].material)
        note["shape"], note["ours"] = True, copy.deepcopy({k: rec[k] for k in OURS if k in rec})
        if rec.get("maker", 1) != M.MADE_BY:
            note["ours"].update({k: rec[k] for k in ("paint", "meant") if k in rec}, maker=rec.get("maker", 1))
            note["older"] = rec["base"]["shape"]
        if behind:
            note["behind"] = True
        if linked and (behind or recoloured):
            note["together"] = True
        leaves, per = F.note_shapes(o)
        if leaves is not None and "grown" in rec:
            _pin(p, at + "leaves", leaves)
            note["leaves"] = {"grown": rec["grown"], "per": per}
    if "give back place" in part.write or {"place", "carry"} & set(part.write) and (part.id in p.adopt or part.current["place"] != rec["base"]["place"]):
        note["place"] = [float(v) for row in o.matrix_basis for v in row]
        note["exactly"] = {k: v if isinstance(v := getattr(o, k), str) else [float(x) for x in v] for k in _TURNS}  # a matrix gives the numbers back a little off
        if o.parent:
            _pin(p, at + "parent", o.parent)
    if note:
        p.keep[part.id] = {**note, "on": _on(p, part.id, rec, ("shape", "place"))}


def _linked(me):
    """Whether linked copies show the same mesh. A tree further away shows it too, and is no copy of anybody's."""
    return me.users > 1 and sum(x.data is me and F.FAR not in x for x in bpy.data.objects) > 1


def _pin(p, key, what):
    p.root[key] = what
    p.back.append(lambda: p.root.pop(key, None))


def _tint_is_ours(p, part, now, me):
    """Repaint a part's own colour only where nobody painted over it."""
    rec = _known(p, part)
    return rec.get("tint") == M.digest(now["tint"]) if "tint" in now else bool(rec.get("tint")) and "tint" not in me.attributes  # nobody's, where they were deleted


def _in_its_place(me, k):
    """Whether somebody put data of another kind where a colour of the world was."""
    return k in me.attributes and not _carries(me, k, "color", 4)


def _known(p, part):
    """What the book says of the mesh a part has now: with a shape that came back comes what was said of it."""
    return part.known if hasattr(part, "known") else p.book["parts"].get(part.id, {}) if p.book else {}


OURS = ("tint", "coats", "wrote", "faces", "wears", "slots", "shading", "maker", "lies", "named")  # what the book says of the mesh itself, and not of what was asked for
COATS = ("cover", "shade")  # paint beside a part's own colour: what lies on a stone, and the colours of leaves


def _same_coat(k, now, made):
    """Whether a coat is as its maker gave it. Leaves keep theirs in 256 steps, stones as it is."""
    if k == "shade":
        return F.as_stored(now, made)
    want = np.clip(np.asarray(made, np.float32).ravel(), 0, 1)
    return len(now) == len(want) and np.abs(now - want).max(initial=0) < 1e-6


def _coat_is_ours(p, part, k, now):
    """Whether nobody painted over it. A file from before this was written down holds one colour all over a stone, and says nothing of leaves."""
    rec = _known(p, part)
    if k in rec.get("coats", {}):
        return rec["coats"][k] == M.digest(now)
    if k == "shade" and rec:  # what it was made with can be made again
        was = _as_grown(p, part, rec, p.book["spec"])
        made = _once(was.key + part.id, was.make) if was is not None else part.made or {}  # else what it would be made with now: rather ask than paint over it
        return F.as_stored(now, made.get("shade", ()))
    return k != "cover" or not np.ptp(now.reshape(-1, 4), 0).any()


def _painted_by_hand(p, part, o):
    """What somebody painted on a part, in words, as far as the book can tell."""
    rec = p.book["parts"].get(part.id, {}) if p.book else {}
    if part.kind != "mesh" or not rec:
        return []
    now = {k: _values(o.data, k, "color", 4) for k in ("tint", *COATS) if _carries(o.data, k, "color", 4)}
    mine = "tint" in now and rec.get("tint") and rec["tint"] != M.digest(now["tint"]) or any(k in now and k in (part.made or {}) and not _coat_is_ours(p, part, k, now[k]) for k in COATS)
    return ["the colours you painted on it"] if mine else []


def _put_ground(p, part, o):
    m = part.made
    names = {"made_z": ("FLOAT", "value"), "mine_z": ("FLOAT", "value"), "mine_lo": ("FLOAT", "value"), "made_c": ("FLOAT_COLOR", "color"), "ground": ("FLOAT_COLOR", "color"),
             "shore": ("FLOAT", "value"), "path": ("FLOAT", "value"), "slope": ("FLOAT", "value")}
    spec = p.spec
    if o is None or "new mesh" in part.write:
        me = W._grid_mesh(f"{p.world} ground", m["z"].reshape(spec["resolution"], -1), spec["size"])
        p.born.append(("meshes", me))
        for k, (kind, field) in names.items():
            W._attr(me, k, kind, "POINT", m[k], field)
        me.color_attributes.active_color_name = "ground"
        if o is None:
            me.materials.append(_material(p, "ground"))
            o = _new_object(p, part, me, p.root)
        else:
            was, data, meta = o.location.copy(), o.data, dict(o["bgmcp_terrain"])
            for x in data.materials:
                me.materials.append(x)
            p.back.append(lambda: (setattr(o, "data", data), setattr(o, "location", was), o.__setitem__("bgmcp_terrain", meta)))
            o.data = me
            p.drop.append(("meshes", data))
        o.location = part.at
        o["bgmcp_terrain"] = {"resolution": spec["resolution"], "size": spec["size"], "palette": "temperate", "preset": "flat", "seed": spec["seed"]}
        return o
    me = o.data
    was = {k: _values(me, k, f, 4 if t == "FLOAT_COLOR" else 1) for k, (t, f) in names.items()}
    new = _rest(me)
    new[2::3] = m["z"]
    shape_back = _reshape(me, new)

    def undo():
        shape_back()
        for k, v in was.items():
            me.attributes[k].data.foreach_set(names[k][1], v)
        me.update()
    p.back.append(undo)
    for k, (kind, field) in names.items():
        W._attr(me, k, kind, "POINT", m[k], field)
    me.update()
    return o


def _put_layer(p, part, o):
    m = part.made
    if "give back shape" in part.write:
        now = o.data
        p.back.append(lambda: setattr(o, "data", now))
        o.data = part.whole
        p.drop.append(("meshes", now))
        return o
    n = len(m["co"])
    if o is None and part.whole is not None:
        me = part.whole
    else:
        me = _layer_mesh(p, part, m, n)
    if o is None:
        o = _new_object(p, part, me, p.root)
        col = _home(p, Part(part.id + ".0", "copy", "", None, ""))
        # Instances are picked by the order of names in the set: name them so that it stays the order of variants.
        tree = W._layer_tree(o.name, col, 1, 1e8, None)
        p.born.append(("node_groups", tree))
        md = o.modifiers.new("World Scatter", "NODES")
        md.node_group = tree
        o["bgmcp_scatter"] = {"levels": 1, "cull": 1e8, "camera_cull": []}
        o["bgmcp_set"] = col.name
        return o
    if "shape" in part.write:
        old = o.data
        p.back.append(lambda: setattr(o, "data", old))
        if p.way == "undo" or not _keep_layer(p, part.id, o, p.book["parts"][part.id]["key"]):
            p.drop.append(("meshes", old))
        o.data = me
    return o


def _layer_mesh(p, part, m, n):
    me = bpy.data.meshes.new(f"{p.world} {part.label}"[:63])
    p.born.append(("meshes", me))
    me.vertices.add(n)
    me.vertices.foreach_set("co", m["co"].ravel())
    for k, kind in (("id", "INT"), ("variant", "INT"), ("grow", "FLOAT"), ("turn", "QUATERNION")):
        W._attr(me, k, kind, "POINT", m[k])
    W._attr(me, "made", "INT", "POINT", m["made"] if "made" in m else _stamp(m))
    me["made"] = m["all"].tolist()
    if len(m.get("cleared", ())):
        me["cleared"] = m["cleared"].tolist()
    if m.get("births"):
        me["births"] = [int(v) for q in sorted(m["births"].items()) for v in q]
    me.update()
    return me


class _ShowOnly(Exception):
    """Raised to take a preview back."""


def _commit(p, summary, show=None):
    """Write a plan. Either all of it happens or none of it. With show, call that while it stands, then take it all back."""
    p.astray = set(p.book.get("astray", [])) if p.book else set()  # parts that were kept as they were when the rest changed, so the description does not tell how they look
    p.back, p.born, p.drop, p.keep, p.last = [], [], [], {}, []  # last: what to do once nothing can go wrong any more
    fresh = p.root is None
    book = p.book or {"format": 1, "id": p.wid, "revision": 0, "parts": {}, "history": [], "redo": [], "done": []}
    before, sky = p.was, _scene().world
    lit, whose = bool(p.spec["light"] or "light.sky" in book["parts"]), _whose_sky(p, sky)
    passed, wrote, painted, stood, weather = [], [], [], {}, Y.sliders(p.wid)
    cleared = {i: list(o.data["cleared"]) for i, (o, *_more) in _find(p.wid).items() if o.type == "MESH" and "cleared" in o.data} if p.way == "undo" else {}
    try:
        for ident, o in p.adopt.items():
            p.back.append(lambda o=o: o.pop(TAG, None))
            o[TAG] = f"{p.wid}/{ident}"
        for o in p.strays:
            p.back.append(lambda o=o, tag=o[TAG]: o.__setitem__(TAG, tag))
            del o[TAG]
        if p.book is not None and p.way != "undo":
            _keep_ground(p)
        if fresh:
            p.root = bpy.data.collections.new(p.world)
            p.born.append(("collections", p.root))
            _scene().collection.children.link(p.root)
        turning = {q.leaves for q, _o in p.actions if hasattr(q, "leaves") and q.write} | {i.partition(".leaves.")[0] for i, *_more in p.remove if ".leaves." in i}
        for part, o in p.actions:
            part.was = None
            if part.kind == "mesh" and "leaf" in (part.made or {}) and o is not None and part.id in book["parts"] and not (set(part.write) - {"place", "carry", "give back place"} or part.made.get("still")) and book["parts"][part.id]["key"] != part.key:
                part.was = _as_grown(p, part, book["parts"][part.id], p.book["spec"])  # kept as it is: it goes on being what it was
                if part.was is not None and part.was.key != part.key and part.grown in turning:
                    F.keep_shapes(p, o, f"{p.wid}/leaves.{part.id}")
        for part, o in p.actions:
            part.at = (p.spec["center"][0], p.spec["center"][1], 0.0) if part.kind == "ground" else None
            if part.kind in ("mesh", "layer", "lamp") and part.id in book["parts"] and o is not None:
                now, had = _base_in(part), book["parts"][part.id]["base"]
                passed += [f"{part.id}:{k}" for k in now if now[k] != had.get(k) and not {k, "give back " + k, "carry" if k == "place" else k} & set(part.write)]
                if part.kind == "mesh" and book["parts"][part.id].get("paint") not in (None, _painted(part.made)) and not {"paint", "shape"} & set(part.write):
                    passed.append(f"{part.id}:paint")
            if getattr(part, "instead", None) is not None:
                _make_way(p, part, part.instead, book)
            yours = _everyday(o.data) - set(book["parts"].get(part.id, {}).get("named", _everyday(o.data))) if part.kind == "mesh" and part.write and o is not None else set()
            if part.write:
                o = _put_sky(p, part) if part.kind == "sky" else _put(p, part, o)
            if getattr(part, "stays", None):
                w = _scene().world
                p.back.append(lambda w=w: w.pop(TAG, None))
                w[TAG], book["parts"][part.id] = f"{p.wid}/light.sky", copy.deepcopy(part.stays)
            rec = book["parts"].setdefault(part.id, {"kind": part.kind, "protect": []})
            if part.kind == "mesh" and "leaf" in (part.made or {}):
                if part.was is not None and part.was.key != part.key:
                    rec["grown"] = [*part.was.how, part.key]
                elif "give back shape" in part.write and part.returns["shape"].get("leaves"):
                    rec["grown"] = part.returns["shape"]["leaves"]["grown"]
                elif set(part.write) - {"place", "carry", "give back place"} or part.made.get("still") or part.was is not None:
                    rec.pop("grown", None)
            if hasattr(part, "known") and part.kind != "sky":
                for k in OURS:
                    rec.pop(k, None)
                rec.update(part.known)
            written = set(part.write) - ({"new"} if hasattr(part, "known") else set())
            rec["key"] = part.key
            if part.kind != "copy":
                if part.kind != "sky":
                    had = rec.get("base", {}).get("shape")
                    rec["base"] = _base_in(part)
                    if part.kind == "mesh" and not hasattr(part, "known"):
                        if {"new", "shape", "give back shape"} & set(part.write) or rec["base"]["shape"] == rec.get("lies", had):
                            rec.pop("lies", None)
                        else:  # it stays as it is, while what is asked for moves on
                            rec.setdefault("lies", had)
                elif part.write or "base" not in rec:  # one you kept is still the one that was made for the light before
                    rec["base"] = dict(getattr(part, "known", None) or _sky_base(_scene().world, part.key))
                if getattr(part, "merged", False) and part.kind == "mesh" and part.write:
                    rec["wrote"] = _now(o, "mesh")["shape"]
                if part.kind == "mesh":
                    if {"new", "shape", "give back shape", "paint"} & set(part.write):
                        painted.append(part.id)
                    if {"new", "shape", "give back shape"} & set(part.write):
                        wrote.append(part.id)
                    if "new" in written or getattr(part, "remade", False):
                        rec["shading"] = _shading(o.data)
                    if {"new", "shape"} & written:
                        rec["maker"] = M.MADE_BY
                    if part.write and not hasattr(part, "known"):
                        rec["named"] = sorted(_everyday(o.data) - yours)
                    rec["at"] = part.made["at"]
                    if part.made.get("yaw") or "turn" in rec:
                        rec["turn"] = part.made.get("yaw", 0.0)
                    if part.write and "tint" in part.made and "depth" not in part.made and o.data.attributes.get("tint") and {"new", "shape", "paint", "give back shape"} & set(part.write):
                        if {"new", "tint"} & {*written, *part.coated} or "tint" not in rec and _same_tint(o.data, part.made, 0):
                            rec["tint"] = M.digest(_values(o.data, "tint", "color", 4))
                    if part.write:
                        for k in (k for k in COATS if k in part.made and _carries(o.data, k, "color", 4)):
                            v = _values(o.data, k, "color", 4)
                            if {"new", k} & {*written, *part.coated} or k not in rec.get("coats", {}) and _same_coat(k, v, part.made[k]):
                                rec.setdefault("coats", {})[k] = M.digest(v)
                    if hasattr(part, "untouched"):  # as an earlier version left it, which wrote none of this down
                        for k in ("paint", "meant"):
                            rec.pop(k, None)
                            if k in part.known:
                                rec[k] = part.known[k]
                    elif _painted(part.made) is not None:
                        rec["paint"] = _painted(part.made)
                    if "slot" in part.made and "fresh" not in part.made and not hasattr(part, "untouched"):  # what it wears, and what the description would have it wear: not the same for one that was kept
                        rec["meant"] = _dress_of(part.made)
                        if {"new", "shape", "paint"} & written or "wears" not in rec and _slots(p, part, o.data, part.made) is None:
                            rec["wears"], rec["slots"] = rec["meant"], len(part.made["mats"])
                        if ("new" in written or getattr(part, "dressed", False)) and (getattr(part, "placed", False) or not _foreign(p, o.data.materials)):
                            rec["faces"] = M.digest(_faces_worn(o.data))
            else:
                rec["base"] = {}
        lent = F.borrowed(p) if p.remove else set()
        for c in lent:
            p.back.append(lambda c=c, tag=c[TAG]: c.__setitem__(TAG, tag))
            del c[TAG]
        for ident, o, choice in p.remove:
            rec = book["parts"].pop(ident, None)
            if o is None and rec is not None and ident != "light.sky":
                book.setdefault("gone", {})[ident] = rec
            if o is not None and lent and lent.intersection(o.users_collection):  # Blender looks through every collection for this
                choice = "keep"
            if o is not None and choice == "keep":
                note = p.step["kept"].get(ident) if p.way == "undo" else None
                if isinstance(note, dict):  # the step that is undone took it in and changed it
                    _give_back(p, types.SimpleNamespace(id=ident, made={}), o, {k: {**note, "at": f"kept {p.step['revision']}/{ident}/"} for k in ("shape", "place") if note.get(k) and not note.get("object")})
                tag = o[TAG]
                p.back.append(lambda o=o, tag=tag: o.__setitem__(TAG, tag))
                del o[TAG]
                if p.way == "undo" and rec["kind"] in ("mesh", "lamp"):
                    was = p.root.get(f"yours {ident}")
                    p.back.append(lambda k=f"yours {ident}", was=was: p.root.pop(k, None) if was is None else p.root.__setitem__(k, was))
                    p.root[f"yours {ident}"] = o
                    book.setdefault("yours", {})[ident] = {"revision": book["revision"], "stays": rec}
                elif rec["kind"] in ("mesh", "lamp") and p.book is not None:
                    _pin(p, f"kept {p.book['revision']}/{ident}/stays", o)
                    p.keep[ident] = {"stays": rec, "on": {}}
            elif o is not None and rec["kind"] == "layer" and o.type == "MESH" and p.way != "undo":
                _keep_layer(p, ident, o, rec["key"])
                p.drop.append(("objects", o))
            elif o is not None and ident in p.worth and p.way != "undo":
                _set_aside(p, ident, o)
                p.keep[ident] = _apart(p, ident, rec)
            elif o is not None:
                _let_go(p, ident, o) if p.way == "undo" else p.drop.append(("objects", o))
            elif ident == "light.sky":
                sc, old = _scene(), _scene().world
                then, want = _sky_then(p)
                if choice == "keep" and _whose_sky(p, old) == "ours":
                    p.back.append(lambda: old.__setitem__(TAG, f"{p.wid}/light.sky"))
                    del old[TAG]
                    if p.way != "undo" and p.book is not None:
                        _pin(p, f"kept {p.book['revision']}/{ident}/stays", old)
                        p.keep[ident] = {"stays": rec, "on": {}}
                elif choice != "keep" and _whose_sky(p, old) == "ours":
                    edited = _sky_touched(old, rec["base"], p.book["spec"])
                    if edited and p.way != "undo":
                        _keep_sky(p, old, rec)
                    _new_sky(p, sc, old, want if then in ("theirs", "none") else p.root.get("sky before"), edited)
                elif want is not None and want != old and (old is None or _sky_as_left(p, old)):
                    _new_sky(p, sc, old, want)
        F.finish(p, book, _find(p.wid))
        for kit in M.KITS.values():
            if hasattr(kit, "finish"):
                kit.finish(p, _find(p.wid))
        Y.finish(p, _find(p.wid))
        if p.spec["size"]:
            A.finish(p, _find(p.wid).get("ground", [None])[0], _axes(p.spec))
        _pointing(p, again=True)
        here, said = _find(p.wid), {k.rpartition(":")[0] for k, v in p.resolve.items() if v in ("take", "carry")}
        for part, _o in p.actions:
            if p.way != "undo" and part.id in here and part.kind in ("mesh", "lamp") and (part.id in p.keep or hasattr(part, "known") or any(k.startswith("give back ") for k in part.write) or part.write and part.id in said):
                stood[part.id] = _left(p, here[part.id][0], book["parts"][part.id])
            if hasattr(part, "over") and part.id in p.keep:
                p.keep[part.id]["over"] = _stands(here[part.id][0], part.kind)
            if "new" in part.write and not hasattr(part, "known") and part.kind in ("mesh", "lamp"):
                o, rec = here[part.id][0], book["parts"][part.id]
                rec["name"], rec["data"], rec["set"] = o.name, o.data.name, {**_settings(o), **({"light " + k: v for k, v in _settings(o.data).items() if k != "color"} if o.type == "LIGHT" else {})}
        heads = {x["id"] for k in (*M.KITS, "layers", "ponds", "streams", "bridges") for x in (p.book["spec"][k] if p.book else ()) if "id" in x}
        book["gone"] = {i: rec for i, rec in book.get("gone", {}).items() if i not in book["parts"] and (p.way != "change" or i.partition(".")[0] in heads or i.partition(".")[0] not in {x["id"] for k in (*M.KITS, "layers", "ponds", "streams", "bridges") for x in p.spec[k] if "id" in x})}
        gave = {q.id: got for q, _o in p.actions for got in [[k[10:] for k in q.write if k.startswith("give back ")]] if got}  # hand work that came back with this step
        if p.book is not None:
            here = {"spec": p.book["spec"], "first": p.book["first"], "weather": weather, **({"astray": sorted(p.astray)} if p.astray else {})}
            if p.way == "undo":
                gone = book["history"].pop()
                if weather is not None:  # where this undo left the sliders: what is moved after that stays when it is done again
                    weather["put"] = Y.sliders(p.wid)["now"] if p.spec.get("weather") else {}
                book["redo"].append({**here, **({"mine": True} if gave or Y.moved(gone.get("weather")) else {}), "why": gone["why"], "resolve": gone["resolve"], "passed": gone.get("passed", []), "cleared": cleared, **({"sky": {"whose": whose, "same": _scene().world == sky}} if "sky" in gone else {}), **({"to": gone["to"]} if "to" in gone else {})})
            else:
                why = book["redo"].pop()["why"] if p.way == "redo" else summary
                if p.way != "redo":
                    book["redo"] = []
                book["history"] = (book["history"] + [{"revision": book["revision"], **here, "why": why, "resolve": p.resolve, "kept": p.keep, **({"sky": {"whose": whose, "same": _scene().world == sky, "left": M.digest(_scene().world.name, _sky_full(_scene().world)) if _scene().world else ""}} if lit else {}), "passed": passed, "wrote": wrote + [i for i, *_more in p.remove], "painted": painted + [i for i, *_more in p.remove], **({"gave": gave} if gave else {}), **({"left": stood} if stood else {}), **({"adopted": sorted(p.adopt)} if p.adopt else {}), **({"to": p.to} if p.to is not None else {})}])[-HISTORY:]
        if p.step is None:
            fresh_ones = {q.id for q, _o in p.actions if {"new", "shape"} & set(q.write) or "paint" in q.write and f"{q.id}:shape" not in passed and q.id not in p.astray}
            book["astray"] = sorted((p.astray - fresh_ones | {x.rpartition(":")[0] for x in passed if x.endswith((":shape", ":paint"))}) & set(book["parts"]))
        else:
            book["astray"] = sorted({*p.step.get("astray", []), *(k.rpartition(":")[0] for k, v in p.resolve.items() if v == "keep" and k.endswith((":shape", ":paint", ":data")))} & set(book["parts"]))
        book["revision"] += 1
        book["done"] = (book["done"] + [[p.digest, book["revision"]]])[-HISTORY:]
        book["spec"], book["first"], book["promoted"] = p.spec, p.first, p.promoted
        steps = book["history"] + book["redo"]
        used = {h["frozen"] for s in [p.spec, *(x["spec"] for x in steps)] for h in s["hold"]} | {v for f in [p.first, *(x["first"] for x in steps)] for v in f.values()}
        book["blobs"] = {k: v for k, v in p.blobs.items() if k in used}
        A.store(p, [p.spec, *(x["spec"] for x in steps)])
        had, marked = {k: p.root[k] for k in p.root.keys() if k.startswith("ref ")}, []

        def undo_refs():
            for o in marked:
                del o[REF]
            for k in [k for k in p.root.keys() if k.startswith("ref ")]:
                del p.root[k]
            for k, v in had.items():
                p.root[k] = v
        if fresh:
            p.back.append(lambda: [o.pop(REF) for o in marked])
        else:
            p.back.append(undo_refs)
            p.back.append(lambda: p.root.__setitem__(BOOK, before))
        held = {k[4:]: o for k, o in had.items() if isinstance(o, bpy.types.Object)}  # a file from before
        for name, o in {**held, **p.refs}.items():
            if o.users_scene:
                marked += filter(None, [_remember(p.root, name, o)])
            else:
                p.root["ref " + name] = ""  # deleted: the world knows that it was there
        for role, m in _roles(p).items():
            if m is not None and p.root.get(f"mat {role}") != m:
                _pin(p, f"mat {role}", m)
        p.root[BOOK] = _written(book)
        if show is not None:
            for store, x in p.drop:
                if store == "objects":
                    p.back.append(lambda x=x, h=x.hide_render: setattr(x, "hide_render", h))
                    x.hide_render = True
            bpy.context.view_layer.update()
            show()
            raise _ShowOnly
    except BaseException as e:
        for f in reversed(p.back):
            f()
        for store, x in reversed(p.born):
            getattr(bpy.data, store).remove(x)
        bpy.context.view_layer.update()
        if isinstance(e, _ShowOnly):
            return None
        raise
    # From here on only things nothing points at any more are cleared away.
    p.renamed = []
    for f in p.last:
        f()
    alive = {str(h["revision"]) for h in book["history"]}
    for k in [k for k in p.root.keys() if k.startswith("kept ") and k[5:].split("/")[0] not in alive]:
        x = p.root[k]
        del p.root[k]
        if isinstance(x, bpy.types.World) and x.users == 0 and TAG not in x:  # a sky of yours is never thrown away
            x.use_fake_user = True
        elif isinstance(x, (bpy.types.Object, bpy.types.Mesh, bpy.types.World)) and x.users == 0:  # kept leaf shapes go with the next change
            p.drop.append(("objects" if isinstance(x, bpy.types.Object) else "worlds" if isinstance(x, bpy.types.World) else "meshes", x))
    for k in [k for k in p.root.keys() if k.startswith("yours ") and not (p.root[k] and p.root[k].users_scene)]:  # deleted by hand since
        x = p.root[k]
        del p.root[k]
        if x is not None and x.users == 0:
            p.drop.append(("objects", x))
    sets, dead, orphans = set(), [], [x for store, x in p.drop if store != "objects"]
    for x in (x for store, x in p.drop if store == "objects"):
        dead.append(x)
        orphans += [x.data] * isinstance(x.data, bpy.types.Mesh) + [m.node_group for m in [x.modifiers.get("World Scatter")] if m and m.node_group]
        sets |= {c for c in x.users_collection if str(c.get(TAG, "")).startswith((p.wid + "/set.", p.wid + "/leaves.", p.wid + "/in."))}
    bpy.data.batch_remove(dead)  # all at once: one by one Blender goes through the whole file for each
    bpy.data.batch_remove(list({x.as_pointer(): x for x in orphans if x.users == 0}.values()))
    for x, name in p.renamed:
        x.name = name  # free now that what it takes the place of is gone
    if stood and p.renamed:
        here, new = _find(p.wid), [x for x, _name in p.renamed]
        stood.update({i: _left(p, here[i][0], book["parts"][i]) for i in stood if here[i][0].data in new})
        p.root[BOOK] = _written(book)
    shown = {o.instance_collection for o in bpy.data.objects if o.instance_collection} if sets else ()
    for c in sets:
        if not c.objects and not c.children and c not in shown:  # an instance of yours goes on pointing at it, for when it is filled again
            bpy.data.collections.remove(c)
    bpy.context.view_layer.update()
    return book


def _bring_home(p, part, o, note, at):
    """Put an object that was set aside back into the collections it was in, hidden if it was."""
    homes = [c for c in (p.root.get(f"{at}home{i}") for i in range(note.get("homes", 0))) if isinstance(c, bpy.types.Collection) and c.name in bpy.data.collections] or [_home(p, part)]
    for c in homes:
        c.objects.link(o)
    o[TAG] = f"{p.wid}/{part.id}"
    p.back.append(lambda: ([c.objects.unlink(o) for c in homes], o.pop(TAG)))
    if note.get("hidden"):
        bpy.context.view_layer.update()
        o.hide_set(True)
    if "older" in note:
        part.older, part.untouched = note["older"], True


def _apart(p, ident, rec):
    """What a step notes of a part it set aside."""
    return {"object": True, **p.aside, "ours": copy.deepcopy({"maker": rec.get("maker", 1), **{k: rec[k] for k in (*OURS, "grown", "protect", "name", "data", "set", *(("paint", "meant") if rec.get("maker", 1) != M.MADE_BY else ())) if k in rec}}), **({"older": rec["base"].get("shape")} if rec.get("maker", 1) != M.MADE_BY and rec["kind"] == "mesh" else {}), "on": _on(p, ident, rec, ("shape", "place"))}


def _set_aside(p, ident, o):
    """Take an object with hand work on it out of the scene, and keep it for undo."""
    homes, tag = list(o.users_collection), o[TAG]
    p.aside = {"homes": len(homes), **({"hidden": True} if o.name in bpy.context.view_layer.objects and o.hide_get() else {})}
    for i, c in enumerate(homes):
        _pin(p, f"kept {p.book['revision']}/{ident}/home{i}", c)

    def back():
        for c in homes:
            c.objects.link(o)
        o[TAG] = tag
    p.back.append(back)
    _pin(p, f"kept {p.book['revision']}/{ident}/object", o)
    for c in homes:
        c.objects.unlink(o)
    del o[TAG]


def _same_tint(me, made, slack):
    now = _values(me, "tint", "color", 4)
    sizes = made["sizes"]
    want = B.corners(made).ravel() if made.get("by") == "vertex" else np.repeat(np.column_stack([made["tint"], np.ones(len(sizes))]), sizes, axis=0).ravel()
    if not slack:
        return now is not None and F.as_stored(now, want)
    return now is not None and len(now) == len(want) and np.abs(now - np.clip(want, 0, 1)).max(initial=0) < slack  # a mesh holds nothing brighter than white


# ---------------------------------------------------------------- operations

def _short(idents):
    """Part ids, with the many leaf shapes of a layer said once."""
    return list(dict.fromkeys(i.rpartition(".")[0] if ".leaves." in i else i for i in idents))


def _brief(p):
    res = {"world": p.world, "revision": p.book["revision"] if p.book else 0, "plan": p.digest, "create": _short(p.create), "update": {_short([k])[0]: v for k, v in p.update.items()},
           "remove": _short(i for i, _o, _c in p.remove), "conflicts": p.conflicts, "notes": p.notes}
    plants = {}
    for part in p.parts:
        if part.kind == "layer" and part.made is not None:
            row = {"instances": len(part.made["id"])}
            o = (_find(p.wid).get(part.id) or [None])[0] if p.book else None
            if o is not None and o.type == "MESH" and o.data.attributes.get("id"):
                was, one = np.unique(_values(o.data, "id", "value", 1, np.int32), return_index=True)
                will, two = np.unique(part.made["id"], return_index=True)
                same = np.intersect1d(was, will, assume_unique=True)
                a, b = np.isin(was, same), np.isin(will, same)
                still = np.abs(_co(o.data).reshape(-1, 3)[one[a]] - part.made["co"][two[b]]).max(1) < 1e-6 if len(same) else np.zeros(0, bool)
                row.update(added=int(len(will) - len(same)), removed=int(len(was) - len(same)), resettled=int((~still).sum()), untouched=int(still.sum()))
                if row["removed"] and part.id not in p.asked_for and part.layer["shore"]:
                    p.notes.append(f"{part.id} grow by the water, so they follow it: {row['untouched'] + row['resettled']} of {len(was)} stay where they are, {row['removed']} go and {row['added']} new ones come. To keep every one as it is, add {part.id} to leave")
            plants[part.id] = row
    if plants:
        res["plants"] = plants
    if p.because:
        res["because"] = {_short([k])[0]: v for k, v in p.because.items()}
    before, after = _weight(p)
    res["cost"] = {"triangles_before": before, "triangles_after": after}
    if p.conflicts:
        c = p.conflicts[0]
        res["ask"] = c["say"] + (f". Choose for {c['id']}: {', '.join(c['choices'])}" if c["choices"] else "") + (f", or a smaller change that fits: {json.dumps(c['instead'])}" if c.get("instead") else "")
    return res


def _stand(o):
    """Where the plants of a layer are, as far as counting them goes."""
    if o is None or o.type != "MESH" or any(o.data.attributes.get(k) is None for k in ("variant", "grow")):
        return None
    return {"co": _co(o.data).reshape(-1, 3), "variant": _values(o.data, "variant", "value", 1, np.int32), "grow": _values(o.data, "grow", "value", 1)}


def _copies(at, tris, span):
    """Triangles drawn for all plants of a layer, each at the detail it has from the scene's camera. tris: for each variant one number, or one for near, midway and far."""
    if at is None or not tris:
        return 0
    cam = _scene().camera
    level = F.shown(at["co"], at["grow"], span, cam.matrix_world.translation if cam else (0, 0, 0)) if span else np.zeros(len(at["co"]), int)
    table = np.array([list(t) if isinstance(t, (list, tuple)) else [t] * F.LEVELS for t in tris], np.int64)
    return int(table[at["variant"].clip(0, len(table) - 1), level].sum())


def _tris(o):
    if "bgmcp_herd" in o:
        return int(o["bgmcp_herd"])
    if "bgmcp_drawn" in o and F.leaves_of(o):
        return [int(v) for v in o["bgmcp_drawn"]]
    return int(np.maximum(_faces(o.data)[1] - 2, 0).sum()) if o.type == "MESH" else S.count(o)


def _weight(p):
    """Triangles drawn now and after the change, copies counted each time they are drawn."""
    there = _find(p.wid) if p.book else {}
    now, then, span = {i: _tris(got[0]) for i, got in there.items()}, {}, {}
    was = {i.rpartition(".")[0]: got[0]["bgmcp_leaf"][0] for i, got in there.items() if "bgmcp_leaf" in got[0]}
    for part in p.parts:
        m = part.made
        if part.kind == "copy":
            then[part.id] = now.get(part.id, 0) if part.source is None else S.count(part.source)
        elif part.kind == "ground":
            then[part.id] = (p.spec["resolution"] - 1) ** 2 * 2
        elif m is not None and part.write and "drawn" in m:
            then[part.id], span[part.id.rpartition(".")[0]] = m["drawn"].tolist(), float(m["span"])
        elif m is not None and part.write and "sizes" in m:
            then[part.id] = int(np.maximum(m["sizes"] - 2, 0).sum())
        else:
            then[part.id] = now.get(part.id, 0)
    for part in p.parts:
        if part.write and "each" in (part.made or {}):  # one body for each way
            then[part.id] = len(part.made["co"]) // max(int(part.made["each"]), 1) * then.get(part.id.rpartition(".")[0] + ".body", 0)

    def total(t, layers, leaf):
        held = {i for i in t if ".leaves." in i or i.rpartition(".")[0] in layers}
        return sum(v if isinstance(v, int) else v[0] for i, v in t.items() if i not in held) + sum(
            _copies(at, [t[k] for k in sorted((k for k in t if k.rpartition(".")[0] == i), key=lambda k: int(k.rpartition(".")[2]))], leaf.get(i)) for i, at in layers.items())
    old = {i: _stand(there[i][0]) for i in (x["id"] for x in p.book["spec"]["layers"]) if there.get(i)} if p.book else {}
    new = {x.id: x.made if x.made is not None and x.write else _stand(there.get(x.id, [None])[0]) for x in p.parts if x.kind == "layer"}
    return total(now, old, was), total(then, new, {**was, **span})


def _same_camera(args, allowed, make):
    """Render the scene as it is and then each option from the same camera with the same settings. make(row, shoot) builds
    one option, calls shoot while it stands, takes it back and returns what to say about it, with image if it was shot."""
    rows = args.get("options")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 6 or any(not isinstance(q, dict) or set(q) - {"name", *allowed} for q in rows):
        raise OpError(f"options must list 1 to 6 of {{name, {', '.join(sorted(allowed))}}}")
    for q in rows:
        try:
            _ident(q.get("name"), "")
        except OpError:
            raise OpError(f"each option needs a name of 1 to 32 letters, digits, _ or -, because its picture is saved under it. {q.get('name')!r:.60} is not one")
    names = [q["name"] for q in rows]
    if len(set(names)) != len(names) or "now" in names:
        raise OpError("each option needs a name of its own, and now is taken by the scene as it is")
    sc = _scene()
    cam = _obj(_name(args, "camera")) if args.get("camera") else sc.camera
    if cam is None or cam.type != "CAMERA":
        raise OpError("give a camera, or set one for the scene first")
    folder = "options/" + _ident(args.get("folder", "last"), "folder")
    width = W._int(args, "width", 640, 64, 2048)
    engine = _choice(args, "engine", "eevee", ("eevee", "cycles", "workbench"))
    samples = W._int(args, "samples", 24, 1, 1024)
    r, view = sc.render, sc.view_settings
    engines = [e.identifier for e in r.bl_rna.properties["engine"].enum_items] if engine == "eevee" else []
    ident = {"cycles": "CYCLES", "workbench": "BLENDER_WORKBENCH"}.get(engine) or ("BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in engines else "BLENDER_EEVEE")
    paths = {n: _path({"output": os.path.join(ops.WORKSPACE, folder, n + ".png")}, "output", (".png",)) for n in ["now", *names]}
    image = r.image_settings
    png = image.file_format == "PNG"  # writing even the same format again sets a color space that was never chosen
    was = [(q, k, getattr(q, k)) for q, keys in ((r, ("engine", "resolution_x", "resolution_y", "resolution_percentage", "filepath", "use_border")),
                                                 (image, (() if png else ("media_type", "file_format")) + ("color_mode", "color_depth")), (sc, ("camera",))) for k in keys]
    if not png:
        was.append((image.linear_colorspace_settings, "name", image.linear_colorspace_settings.name))
    was += [(sc.cycles, k, getattr(sc.cycles, k) if sc.cycles.is_property_set(k) else None) for k in ("samples", "use_denoising")] if engine == "cycles" else [(sc.eevee, "taa_render_samples", sc.eevee.taa_render_samples)] if engine == "eevee" else []
    tall = max(16, round(width * r.resolution_y * r.pixel_aspect_y / (r.resolution_x * r.pixel_aspect_x)))
    out = []

    def shoot(n):
        r.filepath = paths[n]
        bpy.ops.render.render(write_still=True)
    try:
        r.engine = ident
        r.resolution_x, r.resolution_y, r.resolution_percentage, r.use_border, sc.camera = width, tall, 100, False, cam
        if not png:
            image.media_type, image.file_format = "IMAGE", "PNG"
        image.color_mode, image.color_depth = "RGB", "8"
        if engine == "cycles":
            sc.cycles.samples, sc.cycles.use_denoising = samples, True
        elif engine == "eevee":
            sc.eevee.taa_render_samples = samples
        progress("rendering the scene as it is")
        shoot("now")
        out.append({"name": "now", "image": f"{folder}/now.png"})
        for n, row in zip(names, rows):
            progress(f"rendering {n}")
            res = {"name": n, **make({k: v for k, v in row.items() if k != "name"}, lambda n=n: shoot(n))}
            if res.get("image"):
                res["image"] = f"{folder}/{n}.png"
            out.append(res)
    finally:
        for q, k, v in was:  # in this order: the file format decides which depths there are
            if q == sc.cycles and v is None:
                q.property_unset(k)  # it was never set, and is not now
            elif v != "" or k != "name":
                setattr(q, k, v)
    return {"camera": cam.name, "engine": engine, "options": out}


def op_world_options(args):
    """Render each option from the same camera with the same settings, and leave the scene as it was."""
    world = _name(args, "world")
    if _root(world) is None:
        raise OpError(f"there is no editable world named {world!r}; to compare looks of a material use look_options, and for pictures of any other scene make each change and call render")

    def make(row, shoot):
        p = _work({"world": world, **row})
        res = {k: v for k, v in _brief(p).items() if k in ("plan", "update", "create", "remove", "conflicts", "cost", "ask", "because")}
        if not p.conflicts:
            _commit(p, "option", shoot)
            res["image"] = True
        return res
    return {"world": world, **_same_camera(args, {"change", "without", "resolve", "leave"}, make), "scene_changed": False}


def op_world_plan(args):
    return _brief(_work(args))


def op_world_apply(args):
    want = args.get("plan")
    if want is None:
        ask = args.get("change") or args.get("spec") or {}
        rows = [x for k in M.LISTS for x in (ask.get(k) or []) if isinstance(x, dict)] if isinstance(ask, dict) else []
        if args.get("undo") or args.get("redo") or args.get("back_to") is not None or any("shift" in x or "times" in x for x in rows):
            raise OpError("undo, redo, back_to, shift and times would happen twice if this call were repeated, so each needs a plan: call world_plan with the same request and pass its plan value")
    elif not isinstance(want, str) or not want:
        raise OpError("plan is the text world_plan returned for this same request")
    root = _root(_name(args, "world"))
    if root is not None and want is not None:
        book = _book(root)
        for digest, rev in book["done"]:
            if digest == want:
                return {"world": args["world"], "revision": book["revision"], "already_applied": True, "applied_as": rev}
    p = _work(args)
    if want is not None and p.digest != want:
        raise OpError("the scene or the request has changed since this plan was made, so nothing was written. Call world_plan again and look at what is different")
    if p.conflicts:
        raise OpError("nothing was written; first answer: " + "; ".join(f"{c['id']} ({c['say']}) choices: {', '.join(c['choices']) or 'none'}" for c in p.conflicts[:6]))
    res = _brief(p)
    if p.empty:
        return {**res, "changed": False}
    book = _commit(p, _summary(args))
    return {**res, "revision": book["revision"], "changed": True}


def _summary(args):
    for k in ("undo", "redo", "back_to"):
        if args.get(k) not in (None, False):
            return k
    return M.canon(args.get("change") or "new description")[:200]


def op_world_state(args):
    root = _root(_name(args, "world"))
    if root is None:
        have = [c.name for c in bpy.data.collections if c.get(BOOK)]
        raise OpError(f"there is no editable world named {args['world']!r}; there is: {', '.join(have) or 'none'}")
    book = _book(root)
    there, mine = _find(book["id"]), _your_copies(book["id"])
    ground = there.get("ground", [None])[0]
    ground = _land_now(ground, book["spec"]) if ground is not None and ground.type == "MESH" and book["spec"]["size"] else None
    seen = A.places(book["spec"], ground, args.get("places"), args.get("map_places")) if args.get("places") or args.get("map_places") else {}
    canopy = F.canopy_now(book["spec"], there)
    rows = []
    for ident, rec in book["parts"].items():
        got = there.get(ident, [])
        if ".leaves." in ident and len(got) == 1 and not rec["protect"] and all(v == rec["base"][k] for k, v in _now(got[0], "mesh").items()):
            continue  # the many shapes of leaves are only worth a line once somebody works on them
        row = {"id": ident, "objects": [o.name for o in got], "made_by": "world"}
        if rec["kind"] == "sky":
            sky = next((w for w in bpy.data.worlds if w.get(TAG) == f"{book['id']}/{ident}" and any(sc.world == w for sc in bpy.data.scenes)), None)
            if sky is None:
                row["deleted_by_hand"] = True
            else:
                row["objects"] = [sky.name]
                if _sky_touched(sky, rec["base"], book["spec"]):
                    row["edited"] = ["look"]
            rows.append(row)
            continue
        if ident in mine:
            row["your_copies"] = [{"object": o.name, **({"on_top_of_the_first": True} if _on_top(o, got[0]) else {})} for o in mine[ident]]
        if not got:
            row["deleted_by_hand"] = True
        elif len(got) > 1:
            row["copies"] = True
        else:
            o = got[0]
            if rec["kind"] != "copy":
                now = _now(o, rec["kind"])
                edited = [k for k in now if now[k] != rec["base"][k]]
                if edited:
                    row["edited"] = edited
                extra = _artist_data(o.data, book["parts"].get(ident)) if o.type == "MESH" else []
                if extra:
                    row["added_by_hand"] = extra
            if "at" in rec:
                row["made_at"] = rec["at"]
            if rec["protect"]:
                row["protected"] = rec["protect"]
            if o.animation_data and o.animation_data.action:
                row["animated"] = True
            if o.children:
                row["carries"] = [c.name for c in o.children][:20]
            if rec["kind"] == "layer":
                kids = [i for i in book["parts"] if i.rpartition(".")[0] == ident]
                shared = {(there[i][0].data or there[i][0].instance_collection).name for i in kids if there.get(i)}
                leaves = [there[i][0] for i in book["parts"] if i.startswith(ident + ".leaves.") and there.get(i)]
                stored = sum(S.count(x) for x in [there[i][0] for i in kids if there.get(i)] + leaves)
                span = next((there[i][0]["bgmcp_leaf"][0] for i in kids if there.get(i) and "bgmcp_leaf" in there[i][0]), None)
                if leaves:
                    row["leaf_shapes"] = len(leaves)
                hand = _by_hand(o)
                if hand is not None:
                    row.pop("edited", None)
                    if edited and edited != ["shape"]:
                        row["edited"] = [k for k in edited if k != "shape"]
                    dead = np.setdiff1d(hand["gone"], hand["cleared"])
                    if len(hand["cleared"]):
                        row["left_out_of_the_shot"] = len(hand["cleared"])
                    if len(hand["id"]) or len(dead):
                        row["by_hand"] = {"moved": int((~hand["added"]).sum()), "deleted": len(dead), "added": int(hand["added"].sum())}
                row.update(instances=len(o.data.vertices), prototypes=len(shared), stored_triangles=stored,
                           drawn_triangles=_copies(_stand(o), [_tris(there[f"{ident}.{n}"][0]) if there.get(f"{ident}.{n}") else 0 for n in range(len(kids))], span), taken_out=[q["id"] for q in book["promoted"].get(ident, [])])
                if ground is not None and any(x["id"] == ident and x["surface"] is None for x in book["spec"]["layers"]):
                    at = _stand(o)["co"].astype(float) if "variant" in o.data.attributes and "grow" in o.data.attributes else np.zeros((0, 3))
                    many = np.bincount(F.habitat(ground, [c for c in canopy if c["id"] != ident], *at.T), minlength=len(F.HABITATS)) if len(at) else []
                    row["grows_in"] = {name: int(v) for name, v in zip(F.HABITATS, many) if v}
        rows.append(row)
    told = {k: v for k, v in book["spec"].items() if v not in (None, [])}
    if "routes" in told:  # what was asked for; where they run is measured below
        told["routes"] = [{k: v for k, v in r.items() if k not in ("line", "spans", "asked", "met")} for r in told["routes"]]
    for key, own in ((k, v) for k, v in A.LINES.items() if k in told):
        told[key] = [{**{k: v for k, v in r.items() if k not in own}, "survey": r["survey"]["asked"]} if r.get("survey") else r for r in told[key]]
    if "map" in told["ground"]:  # likewise
        told["ground"] = {**told["ground"], "map": {k: v for k, v in told["ground"]["map"]["asked"].items() if v is not None}}
    more = {k: kit.state(book["spec"]) for k, kit in M.KITS.items() if hasattr(kit, "state") and book["spec"][k]}
    more.update({k: kit.state_of(book["spec"], there) for k, kit in M.KITS.items() if hasattr(kit, "state_of") and book["spec"][k]})
    return {"world": root.name, "id": book["id"], "revision": book["revision"], "description": told, **A.state(book["spec"]), **more, **seen, "parts": rows,
            "history": [{"revision": h["revision"], "then": h["why"]} for h in book["history"]]}


def op_world_own(args):
    world = _name(args, "world")
    root = _root(world)
    if root is None:
        raise OpError(f"there is no editable world named {world!r}")
    action = _choice(args, "action", None, ("protect", "release", "detach", "reset", "promote"))
    book = _book(root)
    side = args.get("part")
    if side is not None and side not in ("shape", "place", "paint"):
        raise OpError("part must be shape, place or paint")
    if action == "detach" and args.get("object"):
        o = _obj(_name(args, "object"))
        if not str(o.get(TAG, "")).startswith(book["id"] + "/"):
            raise OpError(f"{o.name} is not part of {world}")
        ident = o[TAG].split("/", 1)[1]
        del o[TAG]
        F.own_shapes(o)
        left = _find(book["id"]).get(ident, [])
        return {"detached": o.name, "from": ident, "part_is_now": left[0].name if len(left) == 1 else None}
    ident = args.get("id")
    if ident not in book["parts"]:
        raise OpError(f"{world} has no part {ident!r}; it has: {', '.join(book['parts'])}")
    rec = book["parts"][ident]
    if action in ("protect", "release"):
        sides = [side] if side else ["shape", "place"]
        rec["protect"] = sorted(set(rec["protect"]) | set(sides)) if action == "protect" else [s for s in rec["protect"] if side and s != side]
        root[BOOK] = _written(book)
        return {"id": ident, "protected": rec["protect"]}
    if action == "detach":
        o = entity(world, ident)
        if o is None:
            raise OpError(f"{ident} is not in the scene")
        del o[TAG]
        F.own_shapes(o)
        return {"detached": o.name, "from": ident}
    if action == "reset":
        p = _work({"world": world, "change": {}}, force=((ident, side),) if side else (ident,))
        if p.conflicts:
            raise OpError("first answer: " + "; ".join(c["say"] for c in p.conflicts))
        n = _commit(p, f"reset {ident}")
        return {"id": ident, "reset": p.update.get(ident) or ("made again" if ident in p.create else "nothing to reset"), "revision": n["revision"]}
    o = entity(world, ident)
    if rec["kind"] != "layer" or o is None:
        raise OpError(f"promote takes one plant out of a layer; {ident} is not a layer in the scene")
    number = args.get("instance")
    ids = _values(o.data, "id", "value", 1, np.int32)
    if number is None and "near" in args:
        at = W._pair(args["near"], "near", -20000, 20000)
        co = _co(o.data).reshape(-1, 3)
        number = int(ids[np.hypot(co[:, 0] - at[0], co[:, 1] - at[1]).argmin()]) if len(ids) else None
    k = np.flatnonzero(ids == number) if isinstance(number, int) and not isinstance(number, bool) else []
    if not len(k):
        raise OpError(f"{ident} has no plant {number}; give instance (an id) or near ([x, y])")
    pos, variant, grow, turn = W._layer_arrays(o)
    k = int(k[0])
    src = entity(world, f"{ident}.{variant[k]}")
    c = src.copy()
    if src.data is not None:  # a linked asset is shown again, not copied
        c.data = src.data.copy()
    del c[TAG]
    c.name = f"{world} {ident} {number}"[:63]
    c.matrix_basis = mathutils.Matrix.LocRotScale(pos[k], mathutils.Quaternion(turn[k]), [float(grow[k])] * 3) @ src.matrix_basis
    _scene().collection.objects.link(c)
    leaves = F.own_shapes(c)
    root[f"own {ident}/{number}"] = c
    book["promoted"].setdefault(ident, []).append({"id": number})
    keep = root[BOOK]
    root[BOOK] = _written(book)
    bpy.context.view_layer.update()
    try:
        p = _work({"world": world, "change": {}})
        blocking = [q for q in p.conflicts if ident in q["about"]]
        if blocking:
            raise OpError("first answer: " + "; ".join(q["say"] for q in blocking))
        n = _commit(p, f"took {number} out of {ident}")
    except BaseException:
        root[BOOK] = keep
        me = c.data
        del root[f"own {ident}/{number}"]
        bpy.data.objects.remove(c)
        if me is not None:
            bpy.data.meshes.remove(me)
        F.drop_shapes(leaves)
        raise
    return {"object": c.name, "instance": number, "left_in_layer": len(entity(world, ident).data.vertices), "revision": n["revision"]}


OPS = {"world_plan": op_world_plan, "world_options": op_world_options, "world_apply": op_world_apply, "world_state": op_world_state, "world_own": op_world_own}
