"""Scans of a real place beside an editable world: laid where they belong on its map, and never taken for a part of it.

A scan is an object of the artist's: a mesh, a cloud of points or Gaussian splats. Its data is never written. The world only
puts it in its place, marks it, so that no road or plant goes round it, and measures how well the ground fits it."""

import json
import math

import bpy
import mathutils
import numpy as np

from . import editable_math as M
from . import map_math as G
from . import ops_editable as E
from .ops import OpError
from .ops_water import _Kit

SCAN = E.SCAN
COUNT = 40_000  # points compared with the ground


def _flat(m):
    return [round(float(v), 9) for r in m for v in r]


def _matrix(v):
    return mathutils.Matrix([v[k:k + 4] for k in (0, 4, 8, 12)])


def _world(o):
    """Where an object without a parent lies, also when Blender has not worked it out again yet."""
    return o.matrix_basis.copy()


def _same(o, v):
    """Whether an object lies where it was put, as far as the numbers of Blender can tell."""
    a, b = (np.reshape(q, (4, 4)) for q in (_flat(_world(o)), v))
    turn = np.abs(a[:3, :3] - b[:3, :3]).max() < 1e-5 * max(1.0, float(np.abs(b[:3, :3]).max()))
    return bool(turn and (np.abs(a[:3, 3] - b[:3, 3]) < 1e-5 + 2 * np.spacing(np.abs(b[:3, 3]).astype(np.float32))).all())


def _root(wid):
    """The collection of a world. Others in the file may come from a newer version, so their books are not judged here."""
    return next((c for c in bpy.data.collections if c.get(E.BOOK) and json.loads(c[E.BOOK])["id"] == wid), None)


def _marked(wid, spec):
    """The scans of one world: id -> object and what is known of it, and id -> names where it cannot be told.

    A copy the artist made of a scan carries its mark, but is not it. The world holds on to the scan itself, whatever names the two get. In a file from before it did, or when only copies are left, the one with the name it had is the scan, or the only one there is, or the one the description names."""
    rows, out, open_ = {}, {}, {}
    root = _root(wid)
    asked = {r["id"]: r["object"] for r in spec["scans"]}
    for o in sorted(E._scene().objects, key=lambda o: o.name):
        if SCAN in o:
            v = json.loads(o[SCAN])
            if v["world"] == wid:
                rows.setdefault(v["id"], []).append((o, v))
    for ident, got in rows.items():
        held = root.get(f"scan {ident}") if root else None
        one = next((q for q in got if q[0] == held), None) or next((q for q in got if q[1]["name"] == q[0].name), None) or (got[0] if len(got) == 1 else next((q for q in got if q[0].name == asked.get(ident)), None))
        if one:
            out[ident] = one
        else:
            open_[ident] = [o.name for o, _v in got]
    return out, open_


def _holder(o, wid):
    """The other world of this scene that has laid this object as its scan, if there is one."""
    if SCAN not in o:
        return None
    v = json.loads(o[SCAN])
    root = _root(v["world"]) if v["world"] != wid else None
    if root is None:
        return None
    have, open_ = _marked(v["world"], E._book(root)["spec"])
    return root.name if v["id"] in open_ or have.get(v["id"], (None,))[0] is o else None


def _shape(o):
    """A fingerprint of a scan as it is and where it lies."""
    d = o.data
    a = np.empty((len(d.vertices) if o.type == "MESH" else len(d.points)) * 3, np.float32)
    if len(a) and o.type == "MESH":
        d.vertices.foreach_get("co", a)
    elif len(a):
        d.attributes["position"].data.foreach_get("vector", a)
    return M.digest(o.name, _flat(_world(o)), a)


def _points(o):
    """Points of a scan in the world's space, spread evenly over its list."""
    d = o.data
    if o.type == "MESH":
        n, co = len(d.vertices), lambda a: d.vertices.foreach_get("co", a)
    else:
        n, co = len(d.points), lambda a: d.attributes["position"].data.foreach_get("vector", a)
    a = np.empty(n * 3, np.float32)
    if n:
        co(a)
    a = a.reshape(-1, 3)[:: max(1, math.ceil(n / COUNT))].astype(float)
    m = np.array(_world(o))
    return a @ m[:3, :3].T + m[:3, 3], float(np.abs(a).max(initial=0))


def _before(p, ident):
    """On the way back to an earlier step: the scan that was taken off or replaced since, as (object or None, what was known of it). None when it still is the one there is."""
    if p.way not in ("undo", "back_to"):
        return None
    for n in sorted(h["revision"] for h in p.book["history"] if h["revision"] >= p.step["revision"]):
        note = p.root.get(f"kept {n}/known/{ident}")
        if note:
            o = p.root.get(f"kept {n}/scan/{ident}")
            return o if o is not None and o.users_scene else None, json.loads(note)
    return None


def _means(p, r, have):
    """The object that a line of the description means. A name is only good for the moment it was given."""
    o, v = have.get(r["id"], (None, None))
    if p.way in ("undo", "back_to"):
        old = _before(p, r["id"])
        if old or o:
            return old[0] if old else o
    return o if o and r["object"] in (o.name, v["asked"]) else bpy.data.objects.get(r["object"])


@bpy.app.handlers.persistent
def let_go_of_scans(*_):
    """Before a file is saved: a scan that the artist threw away must not go along unseen, only because a world held on to it."""
    for root in [c for c in bpy.data.collections if c.get(E.BOOK) and c.library is None]:
        for k in [k for k in root.keys() if k.startswith("scan ") or (k.startswith("kept ") and k.split("/")[1:2] == ["scan"])]:
            if root[k] is None or not root[k].users_scene:
                del root[k]


bpy.app.handlers.save_pre[:] = [f for f in bpy.app.handlers.save_pre if f.__name__ != "let_go_of_scans"] + [let_go_of_scans]


class _Scans(_Kit):
    name = "scans"
    default = {"object": None, "map": None, "height": 0.0, "turn": 0.0, "scale": 1.0}
    rules = {"object": "name", "map": "map", "height": (-20000, 20000), "turn": (-360, 360), "scale": (0.0001, 10000)}

    def check(self, k, v, label, item):
        if k == "object" and v is not None:
            return E._name({k: v}, k)
        if k == "map" and v is not None:
            if not isinstance(v, list) or len(v) != 2:
                raise OpError(f"{label}.map must be two numbers: where the scan's own 0 lies on the map")
            return [self._num(q, -1e8, 1e8, f"{label}.map") for q in v]
        return super().check(k, v, label, item)

    def whole(self, item, label, spec):
        if not spec["ground"].get("map"):
            raise OpError(f"{label} needs ground.map to know where it lies")
        if item["object"] is None:
            raise OpError(f"{label} needs object, the name of a scan you have loaded")
        if item["map"] is None:
            raise OpError(f"{label} needs map: where the scan's own 0 lies on the map, in the map's numbers")
        o = bpy.data.objects.get(item["object"])
        if o is None or o.name not in E._scene().objects:
            if item.get("was") == item["object"]:
                return  # it was there when it was asked for; it may have another name now
            raise OpError(f"{label}: there is no object named {item['object']!r}")
        if E.TAG in o or "bgmcp_scatter" in o or "bgmcp_terrain" in o:
            raise OpError(f"{label}: {o.name} is part of the world itself, not a scan")
        if o.type not in ("MESH", "POINTCLOUD"):
            raise OpError(f"{label}: {o.name} is not a mesh or a cloud of points")
        if o.parent:
            raise OpError(f"{label}: {o.name} is a child of {o.parent.name}; clear its parent first, so that it can have a place of its own")
        if len(o.constraints):
            raise OpError(f"{label}: {o.name} has constraints that hold it somewhere; take them off first")
        item["was"] = item["object"]

    def settle(self, spec):
        seen = {}
        for r in spec["scans"]:
            if not spec["ground"].get("map"):
                raise OpError(f"the scan {r['id']} needs ground.map to know where it lies. Take the scan off first, or keep the map")
            if seen.setdefault(r["object"], r["id"]) != r["id"]:
                raise OpError(f"scans {seen[r['object']]} and {r['id']} are the same object")

    @staticmethod
    def _place(spec, r):
        """How the scan's own space lies in the world."""
        m = spec["ground"]["map"]
        try:
            x, y = (float(v[0]) for v in G.from_file(m, [r["map"][0]], [r["map"][1]]))
        except ValueError as e:
            raise OpError(str(e)) from None
        z = r["height"] * m["metres"] - m["zero"]
        return mathutils.Matrix.Translation((x, y, z)) @ mathutils.Matrix.Rotation(math.radians(r["turn"] - m["turn"]), 4, "Z") @ mathutils.Matrix.Scale(r["scale"], 4)

    def parts(self, spec):
        return []  # nothing of a scan is made by the world

    def look(self, p, old, held, clash):
        was = {r["id"]: r for r in (old or {}).get("scans", [])}
        moved = old is None or p.spec["ground"].get("map") != old["ground"].get("map")
        have, open_ = _marked(p.wid, p.spec)
        want = {r["id"]: r for r in p.spec["scans"]}
        for ident, names in open_.items():
            if want.get(ident) != was.get(ident) or moved:
                first = was.get(ident, want.get(ident, {})).get("object", ident)
                raise OpError(f"{' and '.join(names)} are copies of each other, and neither has the name that the scan {ident} had, so it cannot be told which one it is. Nothing was changed. Give the right one its old name {first} back, or name it as the object of scans {ident}")
        for r in p.spec["scans"]:
            o, new = have[r["id"]][0] if r["id"] in have else None, _means(p, r, have)
            for key, q in ((f"scan {r['id']}", o or new), (f"scan {r['id']} next", new if o and new is not o else None)):
                if q is None or q.type not in ("MESH", "POINTCLOUD"):
                    continue
                p.seen[key] = _shape(q)
                other = _holder(q, p.wid)
                if other:
                    raise OpError(f"{q.name} is a scan of the world {other}, which has laid it where it belongs there. Take it off there first, or give this world a copy of it")
            also = E._scene().objects.get(r["object"])
            if o and new is o and also not in (None, o) and SCAN in also and [json.loads(also[SCAN])[k] for k in ("world", "id")] == [p.wid, r["id"]]:
                p.notes.append(f"the scan {r['id']} is {o.name} now, and {r['object']} is a copy of it. To take the copy instead, give it a name of its own and name that")
            if r == was.get(r["id"]) and not moved:
                continue
            at = self._place(p.spec, r).translation
            o = _means(p, r, have)
            p.notes.append(f"{o.name if o else r['object']} is laid at ({at.x:.2f}, {at.y:.2f}, {at.z:.2f}) as the scan {r['id']}: nothing goes round it, and its own shape is not changed")
            if o is not None and o.type in ("MESH", "POINTCLOUD"):
                far = _points(o)[1]
                if far > 50_000:
                    p.notes.append(f"the points of {o.name} are kept as large numbers, up to {far:.0f}, so they are only good to {np.spacing(np.float32(far)):.2g} m. A scan saved with its points counted from a place nearby is exact")

    def finish(self, p, there):
        """Put every scan where it belongs, and give back those that are not asked for any more. One that was moved by hand since stays."""
        (have, open_), want = _marked(p.wid, p.spec), {r["id"]: r for r in p.spec["scans"]}

        def write(o, m, mark):
            was, note = _world(o), o.get(SCAN)

            def back():
                o.matrix_basis = was
                E._write_tag(o, SCAN, note)
            p.back.append(back)
            if m is not None:
                o.matrix_basis = m
            E._write_tag(o, SCAN, mark)

        def hold(ident, o):
            key = f"scan {ident}"
            was = p.root.get(key)
            if was != o:
                p.back.append(lambda: E._write_tag(p.root, key, was))
                E._write_tag(p.root, key, o)
        for ident in {*have, *open_} - {*want}:
            hold(ident, None)
        means = {ident: _means(p, r, have) for ident, r in want.items()}
        for ident, (o, v) in have.items():
            if means.get(ident) is not o:
                at = _flat(_world(o))
                write(o, _matrix(v["first"]) if _same(o, v["set"]) else None, None)
                if p.book:  # so that undo knows it again, whatever its name is then
                    E._pin(p, f"kept {p.book['revision']}/scan/{ident}", o)
                    E._pin(p, f"kept {p.book['revision']}/known/{ident}", M.canon({"mark": v, "at": at, "left": _flat(_world(o))}))
        for ident, r in want.items():
            if ident in open_:
                continue
            o, v = have.get(ident, (None, None))
            if o is None or means[ident] is not o:
                o, v, old = means[ident], None, _before(p, ident)
                if o is None or o.type not in ("MESH", "POINTCLOUD") or o.parent or E.TAG in o:
                    hold(ident, None)  # so that one the artist deleted does not stay in the file
                    continue
                if old:  # it comes back as it was, and where the artist had it
                    v = old[1]["mark"]
                    write(o, _matrix(old[1]["at"]) if _same(o, old[1]["left"]) else None, M.canon(v))
            first = v["first"] if v else _flat(_world(o))
            m = self._place(p.spec, r) @ _own(first)
            goal = _flat(m)
            if v and np.abs(np.array(goal) - v["goal"]).max() < 1e-7:
                if (v["name"], v["asked"]) != (o.name, r["object"]):  # to know it from a copy that is made later
                    write(o, None, M.canon({**v, "name": o.name, "asked": r["object"]}))
                hold(ident, o)
                continue  # it is not asked to go elsewhere, so it stays where the artist has it
            write(o, m, None)
            hold(ident, o)
            o[SCAN] = M.canon({"world": p.wid, "id": ident, "name": o.name, "asked": r["object"], "first": first, "goal": goal, "set": _flat(_world(o))})

    def state_of(self, spec, there):
        ground = there.get("ground", [None])[0]
        land = E._land_now(ground, spec) if ground is not None and ground.type == "MESH" and spec["size"] else None
        wid = str(ground.get(E.TAG, "")).split("/")[0] if ground is not None else None
        have, open_ = _marked(wid, spec)
        rows = []
        for r in spec["scans"]:
            row = {"id": r["id"], "object": r["object"], "map": r["map"]}
            if r["id"] in open_:
                rows.append({**row, "which": open_[r["id"]]})
                continue
            if r["id"] not in have:
                rows.append({**row, "gone": True})
                continue
            o, v = have[r["id"]]
            row["object"] = o.name
            if not _same(o, v["set"]):
                row["moved_by_hand"] = True
            co, _far = _points(o)
            half = spec["size"] / 2
            on = (np.abs(co[:, :2] - spec["center"]) <= half).all(1)
            row["on_the_ground"] = round(float(on.mean()), 4) if len(co) else 0.0
            if land is not None and on.any():
                d = land.at(land.z, co[on, 0], co[on, 1]) - co[on, 2]
                mid = float(np.median(d))
                row["ground_above_scan_m"] = {"middle": round(mid, 3), "nine_in_ten_within": round(float(np.quantile(np.abs(d), 0.9)), 3), "nine_in_ten_of_the_rest": round(float(np.quantile(np.abs(d - mid), 0.9)), 3)}
            rows.append(row)
        return rows


def _own(first):
    """How a loaded object was turned and sized to stand upright. Where it was put down before does not count."""
    _at, turn, size = _matrix(first).decompose()
    return mathutils.Matrix.LocRotScale(None, turn, size)


M.join("scans", _Scans())
