"""The rules of a building: a description of a few numbers becomes bays, walls,
openings, roof faces and steps, all measured from the middle of the front.

No Blender calls and no shapes here, only where things are and how large. A
style is a row of numbers and kit names, never a branch in the code, so a temple
and a workshop come out of the same rules. Bays are numbered from the middle
(-1, 0, 1), so making a building longer adds bays at its ends and the ones that
were there keep their number and, from odd to odd or even to even, their place.
"""

import math

import numpy as np

SIDES = ("front", "right", "back", "left")
TURN = {"front": 0.0, "right": 90.0, "back": 180.0, "left": 270.0}
ROOFS = ("gable", "hip", "hipgable", "shed", "flat")
COVERS = ("barrel", "plain", "shingle", "thatch", "cloth", "sheet", "plate")
INFILLS = ("lattice", "plaster", "plank", "brick", "stone", "open", "adobe", "panel")
DOORS = ("lattice", "plank", "panel", "barn", "steel", "hatch")
WINDOWS = ("lattice", "casement", "shutter", "sash", "shop", "grid", "deep", "porthole")
WALK = 0.8  # metres: a doorway narrower than this is hard to walk through
THICKNESS = {"plaster": 0.2, "brick": 0.34, "stone": 0.4, "plank": 0.09, "lattice": 0.12, "open": 0.0, "adobe": 0.32, "panel": 0.16}
PORCHES = ("none", "front", "around")
KINDS = ("door", "window", "blank", "open")

RED, INK = (0.36, 0.036, 0.018), (0.045, 0.026, 0.018)
BASE = {
    "bays": [3, 2], "bay": 2.6, "storeys": 1, "height": 2.7, "plinth": 0.35, "roof": "gable", "ridge": "along", "pitch": 42.0, "eave": 0.45, "curve": 0.0, "lift": 0.0,
    "cover": "plain", "walls": "plaster", "frame": "timber", "post": 0.16, "door": "plank", "window": "casement", "glazed": 0.7, "porch": "none", "porch_depth": 1.5,
    "inset": 0.0, "skirts": False, "chimney": False, "shutters": False, "rails": False, "brackets": False, "ladder": False, "sign": False,
    "colors": {"wood": (0.085, 0.045, 0.024), "wall": (0.62, 0.53, 0.40), "roof": (0.20, 0.072, 0.040), "door": (0.10, 0.052, 0.026), "stone": (0.26, 0.235, 0.20), "trim": (0.085, 0.045, 0.024)},
}
STYLES = {
    "temple": {"bays": [3, 3], "bay": 3.0, "height": 3.5, "plinth": 1.1, "roof": "hipgable", "pitch": 31.0, "eave": 2.3, "curve": 0.42, "lift": 0.75, "cover": "barrel", "walls": "lattice",
               "frame": "columns", "post": 0.36, "door": "lattice", "window": "lattice", "glazed": 1.0, "porch": "around", "porch_depth": 1.6, "rails": True, "brackets": True,
               "colors": {"wood": RED, "wall": (0.72, 0.60, 0.40), "roof": (0.034, 0.046, 0.068), "door": INK, "stone": (0.33, 0.31, 0.28), "trim": (0.62, 0.36, 0.07)}},
    "pagoda": {"like": "temple", "bays": [3, 3], "bay": 2.4, "storeys": 3, "height": 3.1, "inset": 0.75, "skirts": True, "roof": "hip", "eave": 1.9},
    "teahouse": {"like": "temple", "bays": [3, 2], "bay": 2.2, "height": 2.6, "plinth": 0.45, "roof": "hipgable", "eave": 1.1, "curve": 0.25, "lift": 0.2, "post": 0.16, "frame": "timber", "brackets": False,
                 "porch": "around", "porch_depth": 0.9, "rails": False, "colors": {"wood": (0.10, 0.058, 0.032), "wall": (0.60, 0.53, 0.41), "roof": (0.075, 0.072, 0.072), "door": INK, "stone": (0.25, 0.24, 0.22), "trim": (0.10, 0.058, 0.032)}},
    "workshop": {"bays": [4, 2], "bay": 2.8, "height": 3.1, "plinth": 0.3, "pitch": 36.0, "eave": 0.6, "cover": "shingle", "walls": "plank", "post": 0.2, "door": "barn", "window": "shutter", "glazed": 0.6,
                 "chimney": True, "sign": True, "colors": {"wood": (0.105, 0.062, 0.036), "wall": (0.20, 0.125, 0.072), "roof": (0.135, 0.098, 0.068), "door": (0.17, 0.095, 0.05), "stone": (0.25, 0.235, 0.21), "trim": (0.13, 0.075, 0.042)}},
    "cottage": {"bays": [3, 2], "bay": 2.5, "height": 2.5, "pitch": 46.0, "eave": 0.5, "cover": "thatch", "chimney": True, "shutters": True,
                "colors": {"wood": (0.085, 0.045, 0.024), "wall": (0.68, 0.59, 0.45), "roof": (0.27, 0.185, 0.085), "door": (0.045, 0.12, 0.13), "stone": (0.27, 0.25, 0.215), "trim": (0.045, 0.12, 0.13)}},
    "house": {"bays": [3, 2], "bay": 2.5, "storeys": 2, "height": 2.65, "pitch": 48.0, "inset": -0.28, "chimney": True},
    "townhouse": {"bays": [3, 3], "bay": 2.3, "storeys": 3, "height": 3.0, "plinth": 0.5, "roof": "hip", "pitch": 38.0, "eave": 0.4, "walls": "brick", "frame": "masonry", "door": "panel", "window": "sash",
                  "glazed": 1.0, "chimney": True, "colors": {"wood": (0.55, 0.51, 0.43), "wall": (0.235, 0.09, 0.056), "roof": (0.075, 0.078, 0.088), "door": (0.02, 0.055, 0.045), "stone": (0.42, 0.38, 0.31), "trim": (0.55, 0.51, 0.43)}},
    "shop": {"like": "house", "bays": [3, 2], "bay": 2.4, "window": "casement", "shopfront": True, "sign": True, "ridge": "across"},
    "barn": {"bays": [4, 3], "bay": 3.0, "height": 3.6, "plinth": 0.25, "pitch": 44.0, "eave": 0.45, "cover": "plain", "walls": "plank", "post": 0.22, "door": "barn", "window": "shutter", "glazed": 0.25,
             "colors": {"wood": (0.09, 0.05, 0.03), "wall": (0.165, 0.10, 0.06), "roof": (0.19, 0.075, 0.045), "door": (0.13, 0.075, 0.042), "stone": (0.26, 0.24, 0.21), "trim": (0.09, 0.05, 0.03)}},
    "shed": {"like": "barn", "bays": [2, 1], "bay": 2.4, "height": 2.2, "roof": "shed", "pitch": 16.0, "cover": "shingle", "door": "plank"},
    "stall": {"bays": [2, 1], "bay": 1.7, "height": 2.1, "plinth": 0.0, "roof": "gable", "pitch": 24.0, "eave": 0.4, "cover": "cloth", "walls": "open", "post": 0.09, "glazed": 0.0,
              "colors": {"wood": (0.16, 0.095, 0.052), "wall": (0.5, 0.45, 0.35), "roof": (0.50, 0.075, 0.045), "door": INK, "stone": (0.3, 0.28, 0.25), "trim": (0.72, 0.65, 0.52)}},
    "apartment": {"like": "townhouse", "bays": [6, 4], "bay": 2.6, "storeys": 4, "roof": "flat", "walls": "stone", "chimney": False,
                  "colors": {"wood": (0.50, 0.45, 0.36), "wall": (0.50, 0.42, 0.31), "roof": (0.12, 0.12, 0.125), "door": (0.05, 0.03, 0.02), "stone": (0.36, 0.32, 0.26), "trim": (0.56, 0.50, 0.41)}},
}
# Ways of building. Each is laid over a style and changes what it is made of and what fills its bays, never its plan:
# bays, storeys, heights, floors, porches, chimneys and which bay holds a door or a window stay those of the style.
# door: the usual one and one for a wide opening. kin: styles that are built this way already. finish: what the
# materials of a style become, as (name) or (name, colour), where a colour replaces the hue and keeps light and dark.
WHITE = (0.60, 0.61, 0.62)
CONSTRUCTIONS = {
    "joinery": {"walls": "lattice", "frame": "timber", "post": 0.16, "roof": "hipgable", "pitch": 34.0, "eave": 1.0, "curve": 0.25, "lift": 0.2, "cover": "barrel", "door": ("lattice", "lattice"), "window": "lattice",
                "shutters": False, "shopfront": False, "kin": ("temple", "pagoda", "teahouse"),
                "colors": {"wood": (0.10, 0.058, 0.032), "wall": (0.60, 0.53, 0.41), "roof": (0.075, 0.072, 0.072), "door": INK, "stone": (0.25, 0.24, 0.22), "trim": (0.10, 0.058, 0.032)}},
    "timber_frame": {"walls": "plaster", "frame": "timber", "post": 0.16, "pitch": 46.0, "eave": 0.45, "curve": 0.0, "lift": 0.0, "cover": "plain", "door": ("plank", "barn"), "window": "casement",
                     "kin": ("house", "cottage", "shop"), "colors": BASE["colors"]},
    "stone": {"walls": "stone", "frame": "masonry", "post": 0.16, "pitch": 44.0, "eave": 0.3, "curve": 0.0, "lift": 0.0, "cover": "shingle", "door": ("plank", "barn"), "window": "casement", "shutters": False, "finish": {"wall": "masonry"},
              "colors": {"wood": (0.075, 0.045, 0.028), "wall": (0.33, 0.30, 0.25), "roof": (0.085, 0.09, 0.10), "door": (0.10, 0.035, 0.025), "stone": (0.27, 0.25, 0.215), "trim": (0.42, 0.385, 0.32)}},
    "industrial": {"walls": "brick", "frame": "steel", "post": 0.18, "pitch": 24.0, "eave": 0.25, "curve": 0.0, "lift": 0.0, "cover": "sheet", "door": ("steel", "barn"), "window": "grid", "shutters": False, "shopfront": False,
                   "finish": {"timber": "enamel", "timber_upright": "enamel", "board": "enamel", "board_upright": "enamel", "tile": "sheet", "straw": "sheet", "wall": "brick"},
                   "colors": {"wood": (0.030, 0.040, 0.045), "wall": (0.20, 0.080, 0.052), "roof": (0.20, 0.21, 0.21), "door": (0.035, 0.085, 0.080), "stone": (0.27, 0.265, 0.25), "trim": (0.045, 0.055, 0.06)}},
    "adobe": {"walls": "adobe", "frame": "plain", "post": 0.2, "roof": "flat", "eave": 0.2, "cover": "plain", "door": ("plank", "barn"), "window": "deep", "skirts": False, "shutters": False, "shopfront": False,
              "finish": {"wall": "adobe", "brick": "adobe", "masonry": "adobe", "straw": "tile"},
              "colors": {"wood": (0.13, 0.078, 0.045), "wall": (0.50, 0.285, 0.155), "roof": (0.36, 0.17, 0.09), "door": (0.045, 0.17, 0.19), "stone": (0.42, 0.27, 0.165), "trim": (0.47, 0.27, 0.15)}},
    "hull": {"walls": "panel", "frame": "ribs", "post": 0.2, "roof": "gable", "pitch": 22.0, "eave": 0.18, "curve": -0.9, "lift": 0.0, "cover": "plate", "door": ("hatch", "hatch"), "window": "porthole", "shutters": False, "shopfront": False,
             "finish": {"timber": "enamel", "timber_upright": "enamel", "board": "enamel", "board_upright": "enamel", "oak": ("enamel", WHITE), "oak_upright": ("enamel", WHITE), "masonry": "panel", "brick": "panel", "wall": "panel",
                        "lime": ("panel", WHITE), "tile": "panel", "straw": "panel", "paving": ("panel", (0.20, 0.21, 0.225)), "paper": ("enamel", WHITE)},
             "colors": {"wood": (0.24, 0.255, 0.275), "wall": (0.58, 0.60, 0.62), "roof": (0.44, 0.46, 0.48), "door": (0.60, 0.235, 0.035), "stone": (0.17, 0.18, 0.195), "trim": (0.66, 0.38, 0.05)}},
}
# What a description may set: a range, or the names it can be.
RULES = {
    "style": tuple(STYLES), "bays": "bays", "bay": (1.2, 8), "storeys": (1, 12), "height": (2.0, 8), "plinth": (0, 4), "roof": ROOFS, "ridge": ("along", "across"), "pitch": (3, 70), "eave": (0.05, 5),
    "curve": (0, 0.7), "lift": (0, 3), "cover": COVERS, "walls": INFILLS, "door": DOORS, "window": WINDOWS, "glazed": (0, 1), "porch": PORCHES, "porch_depth": (0.6, 6), "inset": (-0.8, 3),
    "chimney": "bool", "lit": (0, 1), "ajar": (0, 110), "openings": "openings", "colors": "colors", "at": "xy", "turn": (-360, 360), "toward": "xy", "join": "join",
    "level": (-5000, 5000), "collision": "bool", "detail": ("full", "light"),
    "inside": ("none", "rooms", "furnished"), "rooms": "rooms", "construction": (*CONSTRUCTIONS, "own"),
}
DEFAULTS = {k: None for k in RULES if k != "construction"} | {"style": "house", "turn": 0.0, "lit": 0.0, "ajar": 0.0, "openings": [], "detail": "full"}


def style(name):
    s = dict(STYLES[name])
    up = style(s.pop("like")) if "like" in s else BASE
    return {**up, **s, "colors": {**up["colors"], **s.get("colors", {})}}


def way(b, like):
    """The way of building that changes this one, or None where there is none, or it is built that way already."""
    row = CONSTRUCTIONS.get(b.get("construction"))
    return None if row is None or like["walls"] == "open" or b["style"] in row.get("kin", ()) else row


def dress(name):
    """What the things of a town and its open stalls become where the houses are built this way: the same shapes, but no wood or cobbles in a hull."""
    row = CONSTRUCTIONS.get(name, {})
    hue = {"timber": "wood", "timber_upright": "wood", "board": "wood", "board_upright": "wood", "masonry": "stone"}
    out = {k: v if isinstance(v, tuple) else (v, row["colors"][hue[k]]) for k, v in row.get("finish", {}).items() if isinstance(v, tuple) or k in hue}
    return {**out, "straw": ("cloth", row["colors"]["trim"])} if name == "hull" else out  # a load under a tarpaulin instead of hay


def colours(b, like, row=None):
    """The colours of a building before anybody chose one: those of its style or its way of building, in the palette of its world."""
    out = {**like["colors"], **(row or {}).get("colors", {})}
    if b.get("palette"):
        from .editable_math import PALETTES
        tone = PALETTES[b["palette"]]["buildings"]
        out = {k: tuple(min(v * t, 1.0) for v, t in zip(c, tone.get(k, (1, 1, 1)))) for k, c in out.items()}
    return out


def _built(like, b, row):
    """A style built another way. What was asked for this building by name wins."""
    s = dict(like)
    for k, v in row.items():
        if k not in ("colors", "finish", "door", "kin", "roof", "eave") and b.get(k) is None:
            s[k] = v
    if b.get("door") is None:
        s["door"] = row["door"][like["door"] == "barn"]
    if b.get("roof") is None and "roof" in row and (like["roof"] not in ("flat", "shed") or row["roof"] == "flat"):
        s["roof"] = row["roof"]
    if s["frame"] in ("masonry", "plain") and b.get("inset") is None:  # only a frame can carry a storey that hangs over the one below
        s["inset"] = max(s["inset"], 0.0)
    if s["roof"] == "shed":  # one slope over the whole depth: steep or bent it would tower
        for k in ("pitch", "curve", "lift"):
            s[k] = like[k] if b.get(k) is None else s[k]
    if b.get("eave") is None:  # as wide as leaves room to walk out under it
        s["eave"] = min(row["eave"], max((float(s["height"]) - 2.12) / math.tan(math.radians(float(s["pitch"]))), 0.15))
    return s


def lines(n, bay, half=None):
    """Where the bays of a side begin and end, and the number of each bay counted from the middle."""
    x = (np.arange(n + 1) - n / 2) * bay
    if half is not None:
        x = np.clip(x, -half, half)
        x[0], x[-1] = -half, half
    return x, [i - n // 2 for i in range(n)]


class Plan:
    """A building worked out: every number its parts are made from, in its own frame (front towards -Y, ground at 0)."""

    def __init__(self, b, seed=1, twin=None):
        s = style(b["style"])
        for k, v in b.items():
            if v is not None and k in s and k != "colors":
                s[k] = v
        row = way(b, s)
        self.way, self.twin = b["construction"] if row else None, None
        if row:  # the same building without it says what every bay holds and how the rooms are cut
            self.twin = twin or Plan({**b, "construction": None, "inside": "rooms" if b.get("inside") == "furnished" else b.get("inside")}, seed)
            tones, s = colours(b, s, row), _built(s, b, row)
        else:
            tones = colours(b, s)
        self.s, self.b, self.id, self.seed = s, b, b["id"], seed
        self.finish = dict(row.get("finish", {})) if row else dress(b.get("construction")) if s["walls"] == "open" else {}
        if not row and (b["colors"] or {}).get("wood"):  # a colour you chose is the colour it gets
            self.finish = {k: v[0] if k.startswith(("timber", "board")) else v for k, v in self.finish.items()}
        for k, names in (("walls", {"plaster": ("wall",), "lattice": ("wall",), "brick": ("brick",), "stone": ("masonry",), "plank": ("board", "board_upright")}), ("cover", {"thatch": ("straw",), "barrel": ("tile",), "plain": ("tile",), "shingle": ("tile",)})):
            for name in names.get(b.get(k), ()):
                self.finish.pop(name, None)  # asked for by name, so it stays what it is
        self.colors = {k: np.array(v, float) for k, v in {**tones, **(b["colors"] or {})}.items()}
        self.full = b["detail"] != "light"
        self.nx, self.ny = (int(v or own) for v, own in zip(s["bays"], style(b["style"])["bays"]))
        self.bay, self.storeys, self.high, self.floor = float(s["bay"]), int(s["storeys"]), float(s["height"]), float(s["plinth"])
        self.w, self.d = self.nx * self.bay, self.ny * self.bay
        self.thick = THICKNESS[s["walls"]]
        # An upper storey may step in or out, but never to nothing.
        most = (min(self.w, self.d) / 2 - 0.9) / max(self.storeys - 1, 1)
        self.inset = min(float(s["inset"]), max(most, 0.0))
        self.porch = s["porch_depth"] if s["porch"] != "none" else 0.0
        self.stack = 1.05 if s["brackets"] else 0.0  # brackets lift the roof off the wall
        self.plate = self.floor + self.storeys * self.high + self.stack
        self.door_bay = self._door_bay()
        self.ledges = self.inset > 0 and not s["skirts"]  # what an upper storey that steps in leaves open
        self.inside = None
        if b.get("inside") in ("rooms", "furnished"):
            from .room_math import Inside
            self.inside = Inside(self)
        elif b.get("rooms"):
            raise ValueError("rooms says what rooms are used for; set inside to rooms or furnished as well")
        tight = [(side, b) for side, a, b in self.tighter(least=0.0) if b < WALK <= a] if row else []
        if tight:
            raise ValueError(f"the doorway at its {tight[0][0]} would be only {tight[0][1]:.2f} m wide")

    def tighter(self, before=None, least=0.02):
        """The outer doors that are narrower than in the same building before, or without its way of building: which, and how wide then and now."""
        before = before or self.twin
        if not before:
            return []
        holes = lambda q: {(side, st, h["k"]): h["w"] for side in ("front", "back", "left", "right") for st in range(q.storeys) for i in range(len(q.side(side, st)[3])) for h in [q.opening(side, st, i)] if h and h["kind"] == "door"}
        old, new = holes(before), holes(self)
        return [(k[0], float(w), float(new[k])) for k, w in old.items() if k in new and new[k] < w - least]

    def half(self, storey):
        """Half the width and half the depth of a storey (0 is the ground floor)."""
        return self.w / 2 - self.inset * storey, self.d / 2 - self.inset * storey

    def side(self, name, storey):
        """A wall: half its length, how far it is from the middle, its bay lines and their numbers."""
        a, c = self.half(storey)
        n, half, out = (self.nx, a, c) if name in ("front", "back") else (self.ny, c, a)
        x, k = lines(n, self.bay, half)
        return half, out, x, k

    def differs(self, old):
        """What this way of building takes from the rooms and windows of the same building before: the floor area then and now, and the bays that lost their window."""
        area = lambda p: sum(r.area for r in p.inside.rooms()) if p.inside else 0.0
        lost = []
        if (self.nx, self.ny, self.storeys) == (old.nx, old.ny, old.storeys):
            for st in range(self.storeys):
                for side in ("front", "back", "left", "right"):
                    for i, k in enumerate(self.side(side, st)[3]):
                        a = old.opening(side, st, i)
                        if a and a["kind"] == "window" and self.kind(side, st, k) == "window" and self.opening(side, st, i) is None:
                            lost.append(f"{side}.{st + 1}.{k}")
        return area(old), area(self), lost

    def _door_bay(self):
        for o in self.b["openings"]:
            side, st, k = o["bay"].split(".")  # front.1.-1 is the ground floor, one bay left of the middle
            if side == "front" and st == "1" and o["kind"] == "door":
                return int(k)
        return 0

    def kind(self, side, storey, k):
        """What fills a bay: a door, a window, nothing but wall, or nothing at all."""
        if self.twin:
            return self.twin.kind(side, storey, k)
        for o in self.b["openings"]:
            if o["bay"] == f"{side}.{storey + 1}.{k}":
                return o["kind"]
        s = self.s
        if s["walls"] == "open":
            return "open"
        if self.inside and not (storey == 0 and side == "front" and k == self.door_bay):  # no window behind the stair or the chimney
            _h, _o, x, ks = self.side(side, storey)
            i = ks.index(k)
            mid = (x[i] + x[i + 1]) / 2
            if self.inside.hides(side, storey, mid - 0.6, mid + 0.6):
                return "blank"
        if storey == 0 and side == "front" and k == self.door_bay:
            return "door"
        if s["walls"] == "lattice":
            return "window" if side in ("front", "back") or k == 0 else "blank"
        if side == "front":
            return "window" if s["glazed"] > 0.2 else "blank"
        # The same bay of every storey agrees, so windows stand above each other.
        r = _chance(self.seed, self.id, side, k)
        return "window" if r < s["glazed"] * (0.75 if side == "back" else 0.6) else "blank"

    def opening(self, side, storey, i):
        """The hole in bay i of a wall: centre, width, bottom and top above the floor, and what fills it. None for a blank bay."""
        half, _out, x, ks = self.side(side, storey)
        k, wide = ks[i], x[i + 1] - x[i]
        kind = self.kind(side, storey, k)
        if kind == "blank":
            return None
        clear = wide - max(self.s["post"], 0.12) - 0.16
        top = self.high - 0.42
        if kind == "open":
            return {"k": k, "kind": kind, "at": (x[i] + x[i + 1]) / 2, "w": clear + 0.16, "lo": 0.0, "hi": self.high - 0.2, "kit": "open"}
        kit = self.s[kind]
        if kind == "door":
            w, h = {"lattice": (clear - (0.6 * self.s["post"] if self.s["frame"] == "columns" else 0.06), self.high - 0.75), "barn": (min(clear, 3.2), min(self.high - 0.5, 3.0)), "plank": (min(clear, 1.02), 2.08), "panel": (min(clear, 1.15), min(2.55, self.high - 0.45)),
                    "steel": (min(clear, 1.05), 2.12), "hatch": (min(clear, 1.08), 2.1)}[kit]
            lo, hi = 0.0, min(h, top)
            if kit == "barn" and storey == 0:  # its leaves swing out, so they have to clear the eave
                hi = min([hi, *(form.low - self.floor - 0.24 for _n, form in self.roofs() if self.storeys == 1 or _n != "roof")])
        elif self.s.get("shopfront") and storey == 0 and side == "front":
            kit, w, lo, hi = "shop", clear * 0.96, 0.62, min(2.1, top)
        else:
            w, lo, hi = {"lattice": (clear, 0.55 if side == "front" else 0.9, self.high - 0.75), "casement": (min(clear, 1.15), 0.92, 2.12), "shutter": (min(clear, 1.05), 1.0, 2.05),
                         "sash": (min(clear, 1.08), 0.72, min(2.5, top)), "shop": (clear * 0.96, 0.62, min(2.2, top)),
                         "grid": (min(clear * 0.92, 1.9), 0.95, min(2.6, top)), "deep": (min(clear, 0.78), 1.1, 1.98), "porthole": (min(clear, 0.86), 1.05, 1.91)}[kit]
        was = self.twin.opening(side, storey, i) if self.twin else None
        if was and kind == "door":  # one walks through the same doorway, whatever it is made of
            w, hi, top = min(was["w"], clear), was["hi"], was["hi"]
        hi = min(hi, top)
        lo = min(lo, hi - 0.4)
        at, w = (x[i] + x[i + 1]) / 2, max(w, 0.45)
        if self.way:  # its walls may be thicker than those of the style, and the next wall must not stand behind a hole at the corner
            free = half - self.thick - 0.03
            room = min(x[i + 1], free) - max(x[i], -free)
            if kind == "window" and room < 0.45:  # it would stand in its neighbour's place
                return None
            w = min(w, max(room - max(self.s["post"], 0.12), 0.45))
            at = float(np.clip(at, -free + w / 2, free - w / 2))
            for u0, u1 in self.inside.leaves_by(side, storey) if self.inside and kind == "window" else ():
                if u0 < at + w / 2 + 0.04 and u1 > at - w / 2 - 0.04:  # no wider than leaves the open door of a room beside it
                    w = max(2 * max(u0 - at, at - u1) - 0.08, 0.45)
        return {"k": k, "kind": kind, "at": at, "w": w, "lo": lo, "hi": hi, "kit": kit}

    # ------------------------------------------------ roofs

    def roofs(self):
        """Every roof with its name: the main one on top, skirts round the storeys below it, and one over a porch."""
        s, out = self.s, []
        if s["roof"] != "flat":
            a, c = self.half(self.storeys - 1)
            across = s["ridge"] == "across" if s["roof"] in ("gable", "shed") else c > a
            if across and s["roof"] == "shed":
                across = False
            out.append(("roof", Form(s["roof"], *((c, a) if across else (a, c)), s["eave"], self.plate, s["pitch"], s["curve"], s["lift"], across, self.thick)))
        if s["skirts"]:
            for st in range(self.storeys - 1):
                a, c = self.half(st)
                out.append((f"roof{st + 1}", Form("skirt", a, c, s["eave"], self.floor + (st + 1) * self.high + 0.14, s["pitch"] * 0.8, s["curve"], s["lift"], False, self.thick, run=s["eave"] + self.inset)))
        if s["porch"] == "front" and not s["skirts"]:
            a, c = self.half(0)
            top = self.floor + min(self.high - 0.1, 2.9)
            side = 0.3 if s["roof"] == "flat" or abs(s["eave"] - 0.3) > 0.04 else 0.25  # never in one plane with the edge of the roof above
            out.append(("porch_roof", Form("lean", a, c, self.porch + 0.35, top, 16.0, 0.0, 0.0, False, self.thick, run=self.porch + 0.35, side=side)))
        return out

    # ------------------------------------------------ the ground it takes

    def platform(self):
        """Half sizes of the raised floor outside the walls: left and right, front, back."""
        out = 0.12 if self.floor else 0.0
        if self.s["porch"] == "around":
            return self.w / 2 + self.porch, self.d / 2 + self.porch, self.d / 2 + self.porch
        return self.w / 2 + out, self.d / 2 + max(out, self.porch if self.s["porch"] == "front" else 0), self.d / 2 + out

    def steps(self):
        """The flight up to the front door: middle, width, number of steps, their depth and how far out it begins. None on the flat."""
        n = math.ceil(self.floor / 0.18 - 1e-9)
        if n < 1 or self.kind("front", 0, self.door_bay) not in ("door", "open"):
            return None
        _h, _o, x, ks = self.side("front", 0)
        i = ks.index(self.door_bay) if self.door_bay in ks else len(ks) // 2
        hole = self.opening("front", 0, i)
        wide = max(hole["w"] + 0.5, self.bay * 0.98 if self.s["rails"] else 0)
        return {"at": hole["at"], "w": wide, "n": n, "go": 0.32, "out": self.platform()[1]}

    def plot(self):
        """The rectangle of ground kept level: x0, y0, x1, y1 in the building's own frame."""
        a, f, k = self.platform()
        st = self.steps()
        return (-a - 0.5, -f - 0.5 - (st["n"] * st["go"] if st else 0), a + 0.5, k + 0.5)


def _chance(*names):
    from .editable_math import rand, stream_key
    return float(rand(stream_key(*names), 0))


class Form:
    """A roof as faces. Every face runs from its eave inwards: q along the eave from its middle, d metres in.

    Height depends only on d and on how far it is to the end of the eave, so two faces that meet on a hip line
    agree there, curved or not. The ridge runs along x; across turns the whole roof by a quarter."""

    def __init__(self, kind, a, c, eave, plate, pitch, curve, lift, across, wall, run=None, side=0.3):
        self.kind, self.a, self.c, self.eave, self.across = kind, a, c, eave, across
        self.A, self.C = a + eave, c + eave
        self.run = run or (2 * self.C if kind == "shed" else self.C)
        self.slope, self.curve, self.lift, self.reach = math.tan(math.radians(pitch)), curve, lift, max(1.5, min(self.A, self.C) * 0.75)
        if kind == "lean":
            self.C = c + self.run
            self.slope = min(self.slope, 0.55)
        self.low = plate - (self.rise(self.run) if kind in ("lean",) else self.rise(eave))
        g = eave + min(0.28 * (self.C - eave), 1.6)  # where a hipped gable turns from hip to gable
        A, C = self.A, self.C
        self.turn_in = g
        if kind == "hip" and A >= C:
            self.faces = [Face(0, A, C, [(0, C, A, A - C)]), Face(1, C, A, [(0, C, C, 0)]), Face(2, A, C, [(0, C, A, A - C)]), Face(3, C, A, [(0, C, C, 0)])]
        elif kind == "hipgable":
            v = 0.4
            self.gable_at = A - g
            self.faces = [Face(0, A, C, [(0, g, A, A - g), (g, C, A - g + v, A - g + v)]), Face(1, C, A, [(0, g, C, C - g)]), Face(2, A, C, [(0, g, A, A - g), (g, C, A - g + v, A - g + v)]), Face(3, C, A, [(0, g, C, C - g)])]
        elif kind == "skirt":
            r = self.run
            self.faces = [Face(i, h, o, [(0, r, h, h - r)]) for i, h, o in ((0, A, C), (1, C, A), (2, A, C), (3, C, A))]
        elif kind in ("shed", "lean"):
            over = eave if kind == "shed" else side
            self.faces = [Face(0, a + over, C, [(0, self.run, a + over, a + over)])]
        else:  # gable
            self.faces = [Face(0, A, C, [(0, C, A, A)]), Face(2, A, C, [(0, C, A, A)])]

    def rise(self, d):
        return self.slope * ((1 - self.curve) * d + self.curve * d * d / self.run)

    def z(self, d, end):
        """Height d metres in from the eave, where the eave ends after another `end` metres."""
        up = self.lift * np.clip(1 - np.asarray(end, float) / self.reach, 0, 1) ** 2.4 * np.clip(1 - np.asarray(d, float) / self.run, 0, 1) ** 2
        return self.low + self.rise(np.asarray(d, float)) + up

    def point(self, f, q, d, off=0.0):
        """Places on face f, lifted by off."""
        q, d = np.broadcast_arrays(np.asarray(q, float), np.asarray(d, float))
        z = self.z(d, f.half - np.abs(q)) + off
        x, y = ((q, -f.out + d), (f.out - d, q), (-q, f.out - d), (-f.out + d, -q))[f.n]
        if self.across:
            x, y = -y, x
        return np.stack([x, y, np.broadcast_to(z, x.shape)], -1)

    def top(self):
        return self.low + self.rise(self.run)

    def under(self, x, y):
        """Height of the roof above a place in plan, for whatever has to end under it."""
        if self.across:
            x, y = y, -x
        x, y = np.abs(np.asarray(x, float)), np.asarray(y, float)
        if self.kind in ("shed", "lean"):
            return self.z(y + self.C, self.A - x)
        y = np.abs(y)
        fx, fy = self.A - x, self.C - y
        if self.kind == "gable":
            return self.z(fy, fx)
        if self.kind == "hipgable":
            fx = np.where(fx >= self.turn_in - 0.4, np.inf, fx)
        d = np.minimum(np.minimum(fx, fy), self.run)
        return self.z(d, np.where(fx < fy, fy, fx))


class Face:
    def __init__(self, n, half, out, bands):
        self.n, self.half, self.out, self.bands = n, half, out, bands  # band: from d, to d, half width at each

    def width(self, d):
        """Half the width of the face d metres in."""
        d = np.asarray(d, float)
        w = np.zeros(d.shape)
        for d0, d1, w0, w1 in self.bands:
            w = np.where((d >= d0 - 1e-9), w0 + (w1 - w0) * np.clip((d - d0) / (d1 - d0), 0, 1), w)
        return np.where(d <= self.bands[-1][1] + 1e-9, w, 0)

    def depth(self, q):
        """How far in the face goes at q along its eave."""
        q = np.abs(np.asarray(q, float))
        out, open_ = np.zeros(q.shape), np.ones(q.shape, bool)
        for d0, d1, w0, w1 in self.bands:
            here = open_ & (q <= w0 + 1e-9)
            t = np.clip((w0 - q) / max(w0 - w1, 1e-9), 0, 1) if w0 > w1 else np.ones(q.shape)
            out = np.where(here, d0 + (d1 - d0) * t, out)
            open_ = here & (t >= 1 - 1e-9)
        return out

    @property
    def deep(self):
        return self.bands[-1][1]
