"""Where buildings stand: single ones, and the lots, streets and squares of a small town.

A town is a few numbers. They become streets, lots in order from the middle
outwards and things to use between them, so that adding houses leaves the ones
that are there in their place. Every lot is a level bed of its own, close in
height to the street it opens on, which is what makes a town fit a slope. No
Blender calls here."""

import copy
import math

import numpy as np

from . import building_math as B
from . import editable_math as M

VERSION = 1  # raise when the same description would give another town
LAYOUTS = ("street", "crossroads", "market", "courtyard", "apartments")
# Zoning: what stands at the middle, what along the way out, what at the edge.
LOOKS = {
    "village": (("shop", "house"), ("house", "cottage", "house", "workshop"), ("cottage", "barn", "cottage")),
    "old_town": (("shop", "townhouse"), ("townhouse", "house", "shop"), ("house", "townhouse", "workshop")),
    "temple_town": (("temple", "teahouse"), ("teahouse", "teahouse", "workshop"), ("teahouse", "shed")),
    "farm": (("house",), ("barn", "workshop"), ("shed", "cottage")),
}
RULES = {
    "layout": LAYOUTS, "look": tuple(LOOKS), "styles": "styles", "at": "xy", "turn": (-360, 360), "houses": (1, 60), "street": (2.0, 20.0), "bend": (0, 1), "gap": (0, 30), "setback": (0.6, 20),
    "square": (10, 120), "stalls": (0, 24), "things": "bool", "lit": (0, 1), "lots": "lots", "detail": ("full", "light"),
    "inside": B.RULES["inside"], "construction": B.RULES["construction"],
}
DEFAULTS = {"layout": "street", "look": "village", "styles": None, "turn": 0.0, "houses": None, "street": None, "bend": 0.4, "gap": None, "setback": None, "square": None, "stalls": None, "things": True,
            "lit": 0.0, "lots": [], "detail": "light", "inside": None}
OWN = {  # what each layout starts from: houses, street width, gap between lots, setback, width of the square
    "street": (10, 5.0, 2.2, 1.6, 0), "crossroads": (12, 5.0, 2.0, 1.4, 0), "market": (14, 4.6, 0.8, 1.0, 26), "courtyard": (3, 3.4, 1.5, 1.2, 17), "apartments": (3, 4.0, 3.0, 2.2, 20),
}
PLOT = 0.3  # a plant keeps this far from a lot


def _rand(*names):
    return float(M.rand(M.stream_key(*names), 0))


def turned(x, y, deg):
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return x * c - y * s, x * s + y * c


def facing(dx, dy):
    """The turn that makes a front, which looks towards -Y, look along (dx, dy)."""
    return math.degrees(math.atan2(dx, -dy))


def room(plan):
    """The plot of a building with what its eaves reach over at the sides, so neighbours' roofs stay apart."""
    x0, y0, x1, y1 = plan.plot()
    wide = max([x1] + [(f.C if f.across else f.A) + 0.1 for _n, f in plan.roofs() if f.kind not in ("lean",)])
    return -wide, y0, wide, y1


def dressed(b, look):
    """A building in the style its world is built in, unless it has a way of its own. The same as before where there is nothing to lay over it."""
    b = dict(b)
    own = b.pop("construction", None)
    look = look or {}
    if own != "own":
        b.update({k: v for k, v in (("construction", own or look.get("construction")), ("palette", look.get("palette"))) if v})
    return b


def corners(rect, at, turn):
    x0, y0, x1, y1 = rect
    x, y = turned(np.array([x0, x1, x1, x0], float), np.array([y0, y0, y1, y1], float), turn)
    return np.column_stack([x + at[0], y + at[1]])


def overlap(p, q, slack=0.02):
    """How deep two rectangles, given by their corners, lie in each other. 0 if they do not."""
    deep = np.inf
    for r in (p, q):
        for i in (0, 1):
            n = r[i + 1] - r[i]
            n = np.array([-n[1], n[0]]) / max(np.hypot(*n), 1e-9)
            a, b = p @ n, q @ n
            deep = min(deep, min(a.max(), b.max()) - max(a.min(), b.min()))
    return float(deep) if deep > slack else 0.0


# ---------------------------------------------------------------- a town in its own frame

class Town:
    """Streets, the square, lots and things of one town, measured from its middle with the way in at -Y."""

    def __init__(self, t, seed, look=None):
        self.t, self.seed, self.look = t, seed, look
        n, street, gap, back, square = OWN[t["layout"]]
        self.count = int(t["houses"] or n)
        self.width, self.gap, self.back = (float(own if t[k] is None else t[k]) for k, own in (("street", street), ("gap", gap), ("setback", back)))
        self.side = float(t["square"] or square)
        self.streets, self.square, self.lots, self.things, self.fences, self.boxes = [], None, [], [], [], []
        self.over = {o["lot"]: o for o in t["lots"]}
        getattr(self, "_" + t["layout"])()
        if t["things"]:
            self._by_the_houses()

    # ------------------------------------------------ lots

    def house(self, n, rank, style=None, **more):
        """The description of lot n: a style for its place in the town, varied within the rules, then what was asked for this lot."""
        t, key = self.t, (self.seed, t_id(self.t), "lot", n)
        zone = LOOKS[t["look"]][min(rank, 2)]
        if style is None:
            pick = t["styles"] or zone
            style = pick[int(_rand(*key, "style") * len(pick)) % len(pick)]
            if t["look"] == "temple_town" and not t["styles"] and rank == 0:
                style = "temple" if n == "1" else "teahouse"
        b = {**copy.deepcopy(B.DEFAULTS), "id": f"{t_id(t)}.{n}", "style": style, "lit": t["lit"], "detail": t["detail"], "inside": t.get("inside") if style != "stall" else None, **more}
        s = B.style(style)
        r = [_rand(*key, "vary", i) for i in range(6)]
        if b["bays"] is None and style in ("house", "cottage", "townhouse", "shop", "workshop", "barn"):
            b["bays"] = [max(2, s["bays"][0] + (1 if r[0] > 0.72 else -1 if r[0] < 0.16 and style != "shop" else 0)), None]
        if b["storeys"] is None and style in ("townhouse", "house"):
            b["storeys"] = max(1, s["storeys"] + (-1 if r[1] < 0.3 else 1 if r[1] > 0.93 else 0))
        b["height"] = round(s["height"] * (0.96 + 0.1 * r[2]), 3)
        b["pitch"] = round(s["pitch"] * (0.94 + 0.12 * r[3]), 2)
        if style == "cottage":  # one can walk out under its low eaves without stooping
            b["height"] = max(b["height"], round(1.98 + s["eave"] * math.tan(math.radians(b["pitch"])), 3))
        own = self.over.get(n, {})
        if own.get("style") not in (None, "none", style):
            b = {**copy.deepcopy(B.DEFAULTS), "id": b["id"], "style": own["style"], "lit": t["lit"], "detail": t["detail"], "inside": t.get("inside") if own["style"] != "stall" else None}
        walls = (1.0, 0.86, 1.1) if r[4] < 0.33 else (1.0, 0.97, 0.88) if r[4] < 0.66 else (0.86, 0.95, 1.0)
        c = B.style(b["style"])["colors"]
        b["colors"] = {"wall": [round(min(v * w * (0.86 + 0.26 * r[5]), 1), 4) for v, w in zip(c["wall"], walls)], "roof": [round(v * w * (0.72 + 0.5 * _rand(*key, "roof")), 4) for v, w in zip(c["roof"], (1.0, 1.0 + 0.5 * _rand(*key, "hue"), 1.0 + 0.6 * _rand(*key, "hue")))]}
        first = B.Plan(b, self.seed)
        for k, v in own.items():
            if k not in ("lot", "style", "construction") and v is not None:
                b[k] = {**b["colors"], **v} if k == "colors" else v
        plan = plain = B.Plan(b, self.seed)
        way = own.get("construction") or t.get("construction")
        dress = dressed({**b, "construction": way}, self.look)
        if dress.get("construction") or dress.get("palette"):
            like = plain.s
            row = B.way(dress, like)
            c = B.colours(dress, B.style(b["style"]), row)
            if row and row["walls"] in ("stone", "brick", "panel"):  # plaster is painted in many colours; stone, brick and metal hardly differ in hue
                walls = tuple(1 + (w - 1) * 0.15 for w in walls)
            tone = 0.72 + 0.5 * _rand(*key, "roof")
            hue = 0.2 * _rand(*key, "hue") if row else 0.55 * _rand(*key, "hue")  # metal and glazed tile vary less than fired clay
            dress["colors"] = {"wall": [round(min(v * w * (0.86 + 0.26 * r[5]), 1), 4) for v, w in zip(c["wall"], walls)], "roof": [round(min(v * w * tone, 1), 4) for v, w in zip(c["roof"], (1.0, 1.0 + hue, 1.0 + hue))], **(own.get("colors") or {})}
            if row:
                for k in ("pitch", "eave"):  # a wider eave would push the neighbours apart
                    if own.get(k) is None:
                        dress[k] = None
                if own.get("eave") is None:
                    dress["eave"] = round(min(B.Plan(dress, self.seed).s["eave"], like["eave"]), 4)
                if own.get("pitch") is None and "pitch" in row:
                    dress["pitch"] = round(row["pitch"] * (0.94 + 0.12 * r[3]), 2)
            plan = B.Plan(dress, self.seed, plain if row else None)
        plan.empty = own.get("style") == "none"
        a, c = room(first), room(plain)
        plan.needs = (min(a[0], c[0]), min(a[1], c[1]), max(a[2], c[2]), max(a[3], c[3]))  # a changed house does not pull its neighbours in
        return plan

    def put(self, n, plan, at, turn, foot=None):
        self.boxes.append(corners(plan.needs, at, turn))
        if not plan.empty:
            self.lots.append({"n": n, "plan": plan, "at": (float(at[0]), float(at[1])), "turn": float(turn), "foot": foot})

    def free(self, plan, at, turn, room=0.0):
        r = plan.needs
        c = corners((r[0] - room, r[1], r[2] + room, r[3]), at, turn)
        return not any(overlap(c, q) for q in self.boxes) and not any(overlap(c, q) for q in self.kept())

    def kept(self):
        """Rectangles that no lot may stand on: the square and the streets."""
        out = [corners(self.square, (0, 0), 0)] if self.square else []
        for s in self.streets:
            for a, b in zip(s["line"], s["line"][1:]):
                n = math.dist(a, b)
                out.append(corners((-s["width"] / 2 - 0.3, 0, s["width"] / 2 + 0.3, n), a, math.degrees(math.atan2(-(b[0] - a[0]), b[1] - a[1]))))
        return out

    def along(self, where, rows, limit=None):
        """Fill rows of lots along lines. where(row, s) gives a point on the street's edge and the way out from it; a row is
        (name, start, way) and grows from its start, so more houses never move the ones there are."""
        ends = {r[0]: r[1] for r in rows}
        n = done = 0
        full = set()
        while done < self.count and len(full) < len(rows):
            name, _start, way = rows[n % len(rows)]
            n += 1
            if name in full:
                continue
            ident = str(done + 1)
            plan = self.house(ident, 0 if done < len(rows) // 2 else 1 if done < len(rows) * 2.5 else 2)
            wide, shift = plan.needs[2] - plan.needs[0], self.gap * (0.7 + 0.6 * _rand(self.seed, t_id(self.t), "gap", ident))
            s = ends[name] + way * (wide / 2 + shift)
            for _ in range(80):
                (x, y), (nx, ny) = where(name, s)
                back = self.back + 0.5 * _rand(self.seed, t_id(self.t), "back", ident) - plan.needs[1]
                at, turn = (x + nx * back, y + ny * back), facing(-nx, -ny)
                if limit and abs(s) + wide / 2 > limit(name):
                    full.add(name)
                    break
                if self.free(plan, at, turn):
                    self.put(ident, plan, at, turn, (x - nx * self.width / 2, y - ny * self.width / 2))
                    ends[name] = s + way * wide / 2
                    done += 1
                    break
                s += way * 0.5
            else:
                full.add(name)
        return ends

    # ------------------------------------------------ layouts

    def _street(self):
        bend, w = self.t["bend"], self.width / 2

        def line(s):
            y = bend * 5.0 * math.sin(s / 21.0)
            k = bend * 5.0 / 21.0 * math.cos(s / 21.0)
            n = math.hypot(1, k)
            return (s, y), (-k / n, 1 / n)

        def where(name, s):
            (x, y), (nx, ny) = line(s)
            q = 1 if name[0] == "n" else -1
            return (x + nx * q * w, y + ny * q * w), (nx * q, ny * q)
        off = self.gap * 1.5
        ends = self.along(where, [("n+", 0.0, 1), ("s+", off, 1), ("n-", 0.0, -1), ("s-", off, -1)])
        lo, hi = min(ends["n-"], ends["s-"]) - 5, max(ends["n+"], ends["s+"]) + 5
        s = np.linspace(lo, hi, max(3, int((hi - lo) / 3)))
        self.streets.append({"id": "street", "line": [line(v)[0] for v in s.tolist()], "width": self.width})
        for i, v in enumerate(np.arange(math.ceil(lo / 13) * 13 + 4, hi - 3, 13).tolist()):
            q = 1 if i % 2 else -1
            (x, y), (nx, ny) = line(v)
            self.add("lamp", f"lamp{round(v / 13)}", (x + nx * q * (w + 0.35), y + ny * q * (w + 0.35)), facing(-nx * q, -ny * q))

    def _crossroads(self):
        w = self.width / 2
        rows = [(a + b, w + 0.4, 1) for a, b in (("e", "n"), ("n", "w"), ("w", "s"), ("s", "e"), ("e", "s"), ("n", "e"), ("w", "n"), ("s", "w"))]
        way = {"e": (1, 0), "n": (0, 1), "w": (-1, 0), "s": (0, -1)}

        def where(name, s):
            (ax, ay), (nx, ny) = way[name[0]], way[name[1]]
            return (ax * s + nx * w, ay * s + ny * w), (nx, ny)
        reach = 200.0
        self.streets = [{"id": "street", "line": [(-reach, 0), (reach, 0)], "width": self.width}, {"id": "lane", "line": [(0, -reach), (0, reach)], "width": self.width}]
        ends = self.along(where, rows)
        far = {a: max(v for k, v in ends.items() if k[0] == a) + 5 for a in "ensw"}
        self.streets[0]["line"] = [(-far["w"], 0), (0, 0), (far["e"], 0)]
        self.streets[1]["line"] = [(0, -far["s"]), (0, 0), (0, far["n"])]
        for i, (x, y) in enumerate(((1, 1), (-1, 1), (-1, -1), (1, -1))):
            self.add("lamp", f"lamp{i + 1}", (x * (w + 0.3), y * (w + 0.3)), facing(-x, -y))

    def _market(self):
        h, w = self.side / 2, self.width / 2
        self.square = (-h, -h, h, h)
        out = 16.0
        self.streets = [{"id": "street", "line": [(0, -h - out), (0, -h)], "width": self.width}, {"id": "lane", "line": [(0, h), (0, h + out)], "width": self.width}]
        side = {"s": ((0, -h), (0, -1), (1, 0)), "n": ((0, h), (0, 1), (1, 0)), "e": ((h, 0), (1, 0), (0, 1)), "w": ((-h, 0), (-1, 0), (0, 1))}

        def where(name, s):
            (x, y), n, (ux, uy) = side[name[0]]
            return (x + ux * s, y + uy * s), n
        self.along(where, [("n+", w + 0.3, 1), ("n-", -w - 0.3, -1), ("e+", 0.0, 1), ("w+", 0.0, 1), ("e-", 0.0, -1), ("w-", 0.0, -1), ("s+", w + 0.3, 1), ("s-", -w - 0.3, -1)],
                   limit=lambda name: h + (14 if name[0] in "ns" else 1.5))
        self.add("well", "well", (0, 0), 0)
        most = self.t["stalls"]
        rows, per = (0.27, -0.27), max(1, int((self.side - 5) / 5.4))
        n = 0
        colors = ((0.50, 0.075, 0.045), (0.05, 0.16, 0.26), (0.45, 0.27, 0.05), (0.07, 0.20, 0.09), (0.32, 0.07, 0.16))
        for y in rows:
            for i in range(per):
                n += 1
                if most is not None and n > most:
                    break
                x = (i - (per - 1) / 2) * 5.4
                plan = self.house(f"stall{n}", 0, "stall")
                plan.b["colors"] = {"roof": list(colors[int(_rand(self.seed, t_id(self.t), "stall", n) * 5) % 5])}
                plan = B.Plan(plan.b, self.seed)
                plan.empty, plan.needs = self.over.get(f"stall{n}", {}).get("style") == "none", room(plan)
                self.put(f"stall{n}", plan, (x, y * self.side), 0 if y > 0 else 180)
        for i, (x, y) in enumerate(((1, 1), (-1, 1), (-1, -1), (1, -1))):
            self.add("lamp", f"lamp{i + 1}", (x * (h - 1.0), y * (h - 1.0)), facing(-x, -y))
            self.add("bench", f"bench{i + 1}", (x * 3.2, y * 1.6), 0 if y > 0 else 180)

    def _courtyard(self):
        h = self.side / 2
        roles = [("1", None if self.t["styles"] else "house", (0, h), (0, 1)), ("2", None if self.t["styles"] else "barn", (-h, 0.5), (-1, 0)), ("3", None if self.t["styles"] else "workshop", (h, 0.5), (1, 0)),
                 ("4", None if self.t["styles"] else "shed", (-h * 0.72, -h), (0, -1)), ("5", None if self.t["styles"] else "cottage", (h * 0.8, -h), (0, -1))]
        self.square = (-h, -h, h, h)
        for n, style, (x, y), (nx, ny) in roles[:self.count]:
            plan = self.house(n, 0, style)
            back = 0.35 - plan.needs[1]
            at, turn = (x + nx * back, y + ny * back), facing(-nx, -ny)
            for _ in range(60):
                if self.free(plan, at, turn):
                    break
                at = (at[0] + (0.4 if x > 0 else -0.4), at[1])
            self.put(n, plan, at, turn)
        self.streets = [{"id": "street", "line": [(0, -h - 14), (0, -h)], "width": self.width}]
        g = self.width / 2 + 0.1
        # A fence closes what the buildings leave open; the gate stays clear.
        lots = {q["n"]: corners(q["plan"].needs, q["at"], q["turn"]) for q in self.lots}
        left, right = (float(lots[k][:, 0].min()) if k in lots else d for k, d in (("4", 0.0), ("5", 0.0)))
        for name, a, b in (("fence1", (-h, -h), (-g, -h)), ("fence2", (g, -h), (h, -h)), ("fence3", (-h, h), (-h, None)), ("fence4", (h, h), (h, None)), ("fence5", (-h, -h), (-h, None)), ("fence6", (h, -h), (h, None))):
            if b[1] is None:
                q = lots.get("2" if a[0] < 0 else "3")
                b = (a[0], (float(q[:, 1].max()) + 0.1 if a[1] > 0 else float(q[:, 1].min()) - 0.1) if q is not None else 0.0)
                if (b[1] - a[1]) * (1 if a[1] < 0 else -1) < 0.8:
                    continue
            hit = lots.get("4" if name == "fence1" else "5" if name == "fence2" else "")
            if hit is not None:
                a, b = (a, b) if name == "fence2" else (b, a)  # from the gate to the building
                b = (float(hit[:, 0].min()) - 0.1 if name == "fence2" else float(hit[:, 0].max()) + 0.1, -h)
                if (b[0] - a[0]) * (1 if name == "fence2" else -1) < 0.6:
                    continue
            self.fences.append({"id": name, "from": a, "to": b})
        self.add("gate", "gate", (0, -h), 0, wide=2 * g)
        self.add("well", "well", (-h * 0.3, -h * 0.15), 0)
        self.add("table", "table", (h * 0.42, h * 0.52), 8)
        self.add("chair", "chair1", (h * 0.42 - 0.2, h * 0.52 - 0.72), 190)
        self.add("chair", "chair2", (h * 0.42 + 0.3, h * 0.52 + 0.74), 4)
        self.add("bench", "bench", (-h * 0.42, h - 0.42), 0)
        self.add("trough", "trough", (-h + 0.95, -h * 0.55), 90)
        self.add("woodpile", "woodpile", (h - 0.6, -h * 0.62), 270)
        self.add("cart", "cart", (h * 0.42, -h * 0.52), 28)
        self.add("lamp", "lamp1", (g + 0.5, -h + 0.55), 180)

    def _apartments(self):
        h = self.side / 2
        self.square = (-h, -h, h, h)
        many = [("1", (-h, 0), (-1, 0)), ("2", (h, 0), (1, 0)), ("3", (0, h), (0, 1))]
        for n, (x, y), (nx, ny) in many[:self.count]:
            plan = self.house(n, 0, None if self.t["styles"] else "apartment", bays=[6, 3], storeys=4 if n != "3" else 5)
            back = self.back - plan.needs[1]
            self.put(n, plan, (x + nx * back, y + ny * back + (0 if n != "3" else 0)), facing(-nx, -ny))
        self.streets = [{"id": "street", "line": [(0, -h - 14), (0, -h)], "width": self.width}]
        for i, (x, y) in enumerate(((-1, -1), (1, -1), (-1, 1), (1, 1))):
            self.add("planter", f"planter{i + 1}", (x * h * 0.42, y * h * 0.36), 0)
            self.add("bench", f"bench{i + 1}", (x * h * 0.42, y * (h * 0.36 - 1.75)), 180 if y > 0 else 0)
            self.add("lamp", f"lamp{i + 1}", (x * (h - 0.8), y * (h - 0.8)), facing(-x, -y))

    # ------------------------------------------------ things

    def add(self, kind, ident, at, turn, **more):
        if self.t["things"] or kind == "gate":
            self.things.append({"id": ident, "kind": kind, "at": (float(at[0]), float(at[1])), "turn": float(turn), **more})

    def _by_the_houses(self):
        """What people leave beside their doors, against the front wall and clear of the way in."""
        what = {"shop": ("crates", "barrels"), "workshop": ("woodpile", "barrels"), "barn": ("barrels", "crates"), "cottage": ("bench", "barrels"), "house": ("bench", "barrels"), "teahouse": (), "temple": ()}
        for q in self.lots:
            p = q["plan"]
            kinds = what.get(p.b["style"], ())
            if self.t["layout"] == "courtyard" or not kinds or p.porch or _rand(self.seed, p.id, "things") < 0.3:
                continue
            kind = kinds[int(_rand(self.seed, p.id, "which") * len(kinds)) % len(kinds)]
            side = 1 if p.door_bay <= 0 else -1
            x, y = side * (p.w / 2 - 0.95), -p.d / 2 - 0.12 - {"bench": 0.36, "woodpile": 0.4}.get(kind, 0.5)
            st = p.steps()
            if st and abs(x - st["at"]) < st["w"] / 2 + 1.0:
                continue
            dx, dy = turned(x, y, q["turn"])
            self.add(kind, f"{q['n']}.{kind}", (q["at"][0] + dx, q["at"][1] + dy), q["turn"])


def t_id(t):
    return t["id"]


# ---------------------------------------------------------------- everything with its place in the world

class Bed:
    """Ground kept level: a rectangle, or a strip along a line that rises with it."""

    def __init__(self, blend, rect=None, at=(0, 0), turn=0.0, level=0.0, line=None, s=None, levels=None, half=0.0, trodden=None):
        self.blend, self.rect, self.at, self.turn, self.level = blend, rect, at, turn, level
        self.line, self.s, self.levels, self.half, self.trodden = line, s, levels, half, trodden

    def far(self, x, y, reach):
        """Distance outside it, 0 within, and its level at the nearest place."""
        if self.line is not None:
            d, at = M.to_line(x, y, self.line, self.s, reach + self.half)
            return np.maximum(d - self.half, 0), np.interp(at, self.s, self.levels), d
        u, v = turned(x - self.at[0], y - self.at[1], -self.turn)
        x0, y0, x1, y1 = self.rect
        d = np.hypot(np.maximum(np.maximum(x0 - u, u - x1), 0), np.maximum(np.maximum(y0 - v, v - y1), 0))
        return d, np.full(np.shape(x), self.level), d


class Site:
    """Every building of a world where it stands, single ones and those of its towns, with the beds they need."""

    def __init__(self, spec):
        self.spec, self.ground = spec, bool(spec["size"])
        self.lots, self.towns, self.beds = [], [], []  # lots: id, plan, at, turn, level, town
        self.cell = spec["size"] / (spec["resolution"] - 1) if self.ground else 0.0
        for t in spec["towns"]:
            self._town(t)
        self._singles()

    def height(self, x, y):
        return M.dry(self.spec, np.asarray(x, float).ravel(), np.asarray(y, float).ravel()).reshape(np.shape(x)) if self.ground else np.zeros(np.shape(x))

    def over(self, rect, at, turn):
        """Heights of the untouched ground over a rectangle."""
        u, v = np.meshgrid(np.linspace(rect[0], rect[2], 7), np.linspace(rect[1], rect[3], 7))
        x, y = turned(u, v, turn)
        return self.height(x + at[0], y + at[1])

    def bed(self, rect, at, turn, level, z):
        if not self.ground:
            return
        m = self.cell * 1.5
        blend = float(np.clip(1.6 * np.abs(z - level).max(), 1.5, 9.0))
        self.beds.append(Bed(blend, (rect[0] - m, rect[1] - m, rect[2] + m, rect[3] + m), at, turn, level))

    def lot(self, ident, plan, at, turn, level, town=None, near=None, room=1.0):
        z = self.over(plan.plot(), at, turn)
        if level is None:
            level = float(self.over((-3, -3, 3, 3), at, turn).mean()) if self.ground else 0.0  # the same however large it grows
            if near is not None:
                level = float(np.clip(level, near - 0.18 * room, near + 0.18 * room))  # a slope you can walk up
        level = round(float(level), 3)
        self.bed(plan.plot(), at, turn, level, z)
        self.lots.append({"id": ident, "plan": plan, "at": (round(float(at[0]), 6), round(float(at[1]), 6)), "turn": round(float(turn), 6), "level": level, "town": town})

    def _town(self, t):
        town = Town(t, self.spec["seed"], self.spec.get("style"))

        def out(p):
            x, y = turned(np.asarray(p, float)[..., 0], np.asarray(p, float)[..., 1], t["turn"])
            return np.stack([x + t["at"][0], y + t["at"][1]], -1)
        row = {"t": t, "town": town, "streets": [], "square": None, "out": out}
        level = None
        if town.square:
            z = self.over(town.square, t["at"], t["turn"])
            level = round(float(np.mean(z)), 3)
            self.bed(town.square, t["at"], t["turn"], level, z)
            row["square"] = level
        for st in town.streets:
            line, s = M.curve(out(st["line"]), 1.0)
            z = self.broad(line)
            if level is not None:  # it runs level into the square
                end = -1 if math.dist(st["line"][-1], (0, 0)) < math.dist(st["line"][0], (0, 0)) else 0
                far = np.abs(s - s[end])
                z = level + (z - level) * M.smooth(0, max(s[-1] * 0.8, 1e-6), far)
            z = np.round(z, 3)
            row["streets"].append({**st, "line": line, "s": s, "z": z})
            if self.ground:
                self.beds.append(Bed(2.5, line=line, s=s, levels=z, half=st["width"] / 2 + self.cell, trodden=st["width"]))
        self.towns.append(row)
        for q in town.lots:
            at = out(q["at"])
            near, room = level, town.back
            if near is None:
                near = float(self.broad(out(q["foot"])[None])[0])
            if q["n"].startswith("stall"):
                near, room = level, 0.0
            self.lot(f"{t['id']}.{q['n']}", q["plan"], at.tolist(), q["turn"] + t["turn"], None, town=t["id"], near=near, room=room)

    def broad(self, pts):
        """The lie of the land at some places, without its bumps. It depends on nothing but the place, so a longer street does not move the houses it has."""
        w = np.arange(12) * math.tau / 12
        off = np.vstack([[(0, 0)], *(np.column_stack([np.cos(w), np.sin(w)]) * r for r in (3.0, 6.0, 9.0))])
        p = np.asarray(pts, float)[:, None] + off
        return self.height(p[..., 0], p[..., 1]).mean(1)

    def _singles(self):
        rows = {b["id"]: b for b in self.spec["buildings"]}
        done, busy = {}, []

        def place(ident):
            if ident in done:
                return done[ident]
            if ident in busy:
                raise ValueError(f"{' and '.join(busy)} are joined to each other in a ring")
            busy.append(ident)
            b = rows[ident]
            plan = B.Plan(dressed(b, self.spec.get("style")), self.spec["seed"])
            if b["join"]:
                at, turn, level = self._joined(b, plan, place)
            else:
                at, turn, level = b["at"], b["turn"], b["level"]
                if b["toward"]:
                    turn = facing(b["toward"][0] - at[0], b["toward"][1] - at[1])
            busy.pop()
            self.lot(ident, plan, at, turn, level)
            done[ident] = self.lots[-1]
            return done[ident]
        for i in rows:
            place(i)

    def _joined(self, b, plan, place):
        """Stand against a socket: the end of a bridge, or a side of another building."""
        other, _, socket = b["join"].rpartition(".")
        bridge = next((x for x in self.spec["bridges"] if x["id"] == other), None)
        if bridge is not None:
            if socket not in ("from", "to"):
                raise ValueError(f"a bridge joins at {other}.from or {other}.to")
            p, z = M.bridge_ends(self.spec, bridge)
            i = 0 if socket == "from" else 1
            way = (p[i] - p[1 - i]) / math.dist(*p)
            at = p[i] + way * (0.6 - plan.plot()[1])
            return at.tolist(), facing(*(-way)), float(z[i]) if b["level"] is None else b["level"]
        town = other.split(".")[0]
        q = next((x for x in self.lots if x["id"] == other), None) or (place(other) if any(x["id"] == other for x in self.spec["buildings"]) else None)
        if q is None:
            raise ValueError(f"there is no building or bridge {other!r} to join" + (f" in {town}" if town != other else ""))
        if socket not in ("left", "right", "back"):
            raise ValueError(f"a building joins another at {other}.left, {other}.right or {other}.back")
        host = q["plan"]
        x, y, turn = {"right": (host.w / 2 + plan.w / 2, 0, 0), "left": (-host.w / 2 - plan.w / 2, 0, 0), "back": (0, host.d / 2 + plan.w / 2, 90)}[socket]
        if socket != "back":
            y = -(host.d - plan.d) / 2  # fronts in one line
        dx, dy = turned(x, y, q["turn"])
        return [q["at"][0] + dx, q["at"][1] + dy], q["turn"] + turn, q["level"]


_LAST = {}


def site(spec):
    """The site of a description, kept while the same one is asked for again."""
    full = {**spec, "buildings": spec.get("buildings") or [], "towns": spec.get("towns") or []}
    key = M.digest(VERSION, {k: full[k] for k in ("seed", "size", "resolution", "ground", "hills", "pads", "bridges", "buildings", "towns")}, {k: v for k, v in (spec.get("style") or {}).items() if k in ("construction", "palette")})
    if key not in _LAST:
        got = Site(full)
        while len(_LAST) >= 6:
            _LAST.pop(next(iter(_LAST)))
        _LAST[key] = got
    return _LAST[key]


def lay(spec):
    """What shapes the ground for buildings: each bed level, and between beds an even slope from one to the next."""
    s = site(spec)
    if not s.beds:
        return None

    def shape(x, y, z, path):
        num, den, ease, within, level = (np.zeros(len(x)) for _ in range(5))
        for b in s.beds:
            d, h, mid = b.far(x, y, b.blend)
            near = d < b.blend
            w = np.where(near, 1 / np.maximum(d, 1e-3) ** 2, 0)
            num += w * np.where(near, h, 0)
            den += w
            ease = np.maximum(ease, np.where(near, 1 - M.smooth(0, b.blend, d), 0))
            flat = d <= 0
            within += flat
            level += np.where(flat, h, 0)
            if b.trodden:
                half = b.trodden / 2
                worn = 1 - M.smooth(half * 0.8, half * 1.12, mid + 0.35 * M.noise(x * 0.9, y * 0.9, 77))
                path = np.maximum(path, np.where(np.isfinite(worn), worn, 0))
        out = np.where(den > 0, z + (num / np.maximum(den, 1e-12) - z) * ease, z)
        return np.where(within > 0, level / np.maximum(within, 1), out), path
    return shape


def footprints(spec):
    """Corners of every lot and square, and the streets as (line, s, half width)."""
    s = site(spec)
    lots = [(q["id"], corners(q["plan"].plot(), q["at"], q["turn"])) for q in s.lots]
    lots += [(r["t"]["id"], corners(r["town"].square, r["t"]["at"], r["t"]["turn"])) for r in s.towns if r["town"].square]
    return lots, [(st["line"], st["s"], st["width"] / 2) for r in s.towns for st in r["streets"]]


def keep_off(spec, x, y, wide, crown=0.0):
    """True where a plant may stand. wide is its half width on the ground, crown its half width overhead: a tree may lean over a street, not into a house."""
    ok = np.ones(len(x), bool)
    lots, streets = footprints(spec)
    houses = {q["id"] for q in site(spec).lots}
    for i, c in lots:
        a, b = c[1] - c[0], c[3] - c[0]
        n, m = np.hypot(*a), np.hypot(*b)
        u, v = (x - c[0, 0]) * a[0] / n + (y - c[0, 1]) * a[1] / n, (x - c[0, 0]) * b[0] / m + (y - c[0, 1]) * b[1] / m
        d = np.hypot(np.maximum(np.maximum(-u, u - n), 0), np.maximum(np.maximum(-v, v - m), 0))
        ok &= d > PLOT + np.maximum(wide, crown if i in houses else 0)
    for line, s, half in streets:
        d, _ = M.to_line(x, y, line, s, half + 1 + float(np.max(wide, initial=0)))
        ok &= d > half + wide
    return ok
