"""An address that was read is held to what it named then.

`objects/Cable/data/splines/0/bezier_points/1` is a place in a list. After an artist reverses the curve, renames the
object or sorts the modifiers, it names something else, and a write to it lands on the wrong thing without any error.
`remember` keeps what an address named when it was last read or written, and `check` refuses the write when that thing
is somewhere else now, or can't be told apart any more. An address nobody read is not held to anything.

It is kept in the workspace too, because the assistant's side of a conversation outlives Blender: the artist closes
everything, works on the file, and the next session still says bezier_points/1. Blender numbers its data anew each time
a file is opened, so an object is told from another by what it looks like then: its data, its shape and its place.
"""

import json
import os
import zlib
from collections import OrderedDict

import bpy
import numpy as np

from . import ops, points
from .ops import OpError

MOST = 4096
LISTED = 1024  # how many rows of a list that was read are remembered
SAMPLES = 64
_SEEN = OrderedDict()
_ROOTS = {}  # every address in _SEEN -> (kind, name) of the thing it starts from
_ABSENT = {"things": set(), "sizes": {}}  # remembered things that the open file does not have, and how long the lists were then
_FILE = {"path": None, "lines": 0}
PLACES = ("co", "position", "frame", "time")


def key(address):
    segs = [str(s) for s in address] if isinstance(address, list) else [s for s in address.split("/") if s]
    if segs and segs[0] != "scene" and not isinstance(getattr(bpy.data, segs[0], None), bpy.types.bpy_prop_collection):
        segs.insert(0, "objects")  # Ball can only mean objects/Ball
    return "/".join(segs)


def _where(coll, item):
    for n, q in enumerate(coll):
        if q == item:
            return n
    return None


def _place(item):
    rna = getattr(item, "bl_rna", None)
    for k in PLACES if rna is not None else ():
        if k in rna.properties:
            v = getattr(item, k)
            return [k, list(v) if hasattr(v, "__len__") else v]
    return None


# ---- what tells one thing from another when its number is new

def _settings(item):
    out = []
    for p in item.bl_rna.properties:
        if p.type in ("FLOAT", "INT", "BOOLEAN", "ENUM", "STRING") and not p.is_readonly and p.identifier not in ("name", "tag", "use_fake_user") and "select" not in p.identifier:
            v = getattr(item, p.identifier)
            out.append([p.identifier, sorted(v) if isinstance(v, set) else [str(x) for x in v] if hasattr(v, "__len__") and not isinstance(v, str) else str(v)])
    tree = getattr(item, "node_tree", None)
    return zlib.crc32(json.dumps([out, [n.name for n in tree.nodes] if tree else None]).encode())


def _shape(data):
    """A few points spread over a shape, and how many it has. Costs the same for any size."""
    if not points.supported(data):
        return _settings(data)
    lists = [s.bezier_points if s.type == "BEZIER" else s.points for s in data.splines] if isinstance(data, bpy.types.Curve) else [data.vertices if isinstance(data, bpy.types.Mesh) else data.points]
    sizes, some = [len(q) for q in lists], []
    for q in lists[:SAMPLES]:
        for i in sorted({int(i) for i in np.linspace(0, len(q) - 1, max(2, SAMPLES // len(lists[:SAMPLES])))} if len(q) else ()):
            v = q[i]
            some.append(list(getattr(v, "co_deform", None) or v.co if hasattr(v, "co") else v.position))
    return zlib.crc32(json.dumps([len(sizes), sizes[:SAMPLES], some]).encode())


def _print(item):
    if not isinstance(item, bpy.types.Object):
        return {"type": item.bl_rna.identifier, "settings": _shape(item)}
    out = {"type": item.type, "pose": zlib.crc32(json.dumps([item.parent and item.parent.name, [list(r) for r in item.matrix_basis]]).encode())}
    return {**out, "data": item.data.name, "shape": _shape(item.data)} if item.data is not None else out


def _alike(a, b):
    """How many things two prints share, or -1 for things of another kind."""
    return -1 if a["type"] != b["type"] else sum(a[k] == b.get(k) for k in a if k != "type")


def _instead(item, old, root):
    """(True, the one that was read) when item is probably not what was read under its name before the file was opened again."""
    now = _print(item)
    if now == old:
        return False, None
    score, best = _alike(old, now), None
    for q in root if isinstance(root, bpy.types.bpy_prop_collection) else ():
        if q != item and isinstance(q, bpy.types.ID):
            n = _alike(old, _print(q))
            if n > score:
                score, best = n, q
    return best is not None or score < 0 or score == 0 and len(old) > 2, best


def _look(address, passed):
    """What an address names: the datablocks and list items it passes, and the point it ends at."""
    out, data = {"steps": []}, None
    for n, (coll, seg, item) in enumerate(passed):
        if isinstance(item, bpy.types.ID):
            data = item
            out["steps"].append([n, "id", item.session_uid, item.name, _print(item) if n == 0 else None])
        elif isinstance(coll, bpy.types.bpy_prop_collection) and isinstance(seg, int):
            name = getattr(item, "name", None)
            out["steps"].append([n, "name", name] if isinstance(name, str) and name else [n, "place", _place(item)])
    spot = points.read(address, data) if data is not None else None
    if spot:
        pts = points.Points(data)
        out["point"] = pts.sign(pts.index(*spot[:2]))
        # The numbers of a spline are covered by the point itself, which is looked for by more than its place.
        out["steps"] = [s for s in out["steps"] if s[1] != "place"]
    if passed and isinstance(passed[-1][2], bpy.types.bpy_prop_collection):
        out["list"] = _listed(address, passed[-1][2], data)
        if data is not None and points.read(f"{address}/0", data):
            out["n"] = len(points.Points(data))
    return json.loads(json.dumps(out))  # as it will be read back


def _listed(address, coll, data):
    """The rows of a list, so that a row of it can be held to what it was when only the list was read."""
    if not len(coll):
        return []
    if data is not None and points.read(f"{address}/0", data):
        pts, spot = points.Points(data), points.read(f"{address}/0", data)
        first = pts.index(spot[0], 0)
        return pts.co[first:first + min(len(coll), LISTED)].tolist()
    names = [getattr(q, "name", None) for q in coll[:LISTED]]
    return names if all(isinstance(n, str) and n for n in names) else []


def _row(k):
    """What a list that was read says about one of its rows, in the form remember keeps."""
    side = points.TAIL.search(k)
    bare = k.removesuffix("/" + side[3]) if side and side[3] else k
    head, _, i = bare.rpartition("/")
    old = _SEEN.get(head)
    if not old or not i.isdigit() or int(i) >= len(old.get("list", ())):
        return None
    i, rows = int(i), old["list"]
    out = {"steps": list(old["steps"])}
    if isinstance(rows[i], str):
        out["steps"].append([len(k.split("/")) - 1 - old["ahead"], "name", rows[i]])
        return out
    out["steps"] = [s for s in out["steps"] if s[1] != "place"]
    out["point"] = {"list": True, "n": old["n"], "i": i, "co": rows[i], "near": [rows[i + s] if 0 <= i + s < len(rows) else None for s in points.STEPS]}
    return out


# ---- keeping it

def _path():
    home = os.path.join(ops.WORKSPACE, ".bgmcp") if ops.WORKSPACE else None
    return os.path.join(home, "seen.jsonl") if home and os.path.isdir(home) else None


def _load():
    p = _path()
    if p is None or p == _FILE["path"]:
        return
    _FILE.update(path=p, lines=0)
    old = OrderedDict()
    try:
        with open(p, encoding="utf-8") as f:
            for line in f:
                _FILE["lines"] += 1
                try:
                    k, v = json.loads(line)
                except ValueError:  # a line cut short by a crash
                    continue
                old.pop(k, None)
                if v is not None:
                    for s in v["steps"]:
                        if s[1] == "id":
                            s[2] = None  # numbers of a Blender that is gone
                    old[k] = v
    except OSError:
        return
    for k, v in old.items():
        _SEEN.setdefault(k, v)
        _ROOTS[k] = _root(k)


def _keep(k, v):
    if _FILE["path"] is None:
        return
    try:
        if _FILE["lines"] > 2 * MOST:
            with open(_FILE["path"] + ".part", "w", encoding="utf-8") as f:
                f.writelines(json.dumps(row) + "\n" for row in _SEEN.items())
            os.replace(_FILE["path"] + ".part", _FILE["path"])
            _FILE["lines"] = len(_SEEN)
        else:
            with open(_FILE["path"], "a", encoding="utf-8") as f:
                f.write(json.dumps([k, v]) + "\n")
            _FILE["lines"] += 1
    except OSError:  # a full disk must not stop the work; the memory of this session still holds
        pass


def remember(address, passed):
    if len(passed) > 0:
        _load()
        k = key(address)
        _SEEN.pop(k, None)
        _SEEN[k] = {**_look(k, passed), "ahead": len(k.split("/")) - len(passed)}
        _ROOTS[k] = _root(k)
        while len(_SEEN) > MOST:
            _ROOTS.pop(_SEEN.popitem(last=False)[0], None)
        _keep(k, _SEEN[k])


def forget(address=None):
    if address is None:
        _SEEN.clear()
        _ROOTS.clear()
    elif _SEEN.pop(key(address), None) is not None:
        _ROOTS.pop(key(address), None)
        _keep(key(address), None)


def _root(k):
    head, _, rest = k.partition("/")
    return head, rest.split("/")[0]


def _names(kind):
    """Looking one name up walks the whole list in Blender, so many are looked up in a set."""
    return {d.name for d in getattr(bpy.data, kind)}


def _sizes():
    return {h: len(getattr(bpy.data, h)) for h in {r[0] for r in _ROOTS.values()} if isinstance(getattr(bpy.data, h, None), bpy.types.bpy_prop_collection)}


def missing(anew=False):
    """The remembered things that are not in the open file. Worked out again only when something was taken away, or with anew."""
    _load()
    now, old = _sizes(), _ABSENT["sizes"]
    if anew or any(n < old.get(h, n + 1) for h, n in now.items()):
        names = {h: _names(h) for h in now}
        _ABSENT["things"] = {r for r in set(_ROOTS.values()) if r[1] and r[0] in names and r[1] not in names[r[0]]}
    _ABSENT["sizes"] = now
    return _ABSENT["things"]


def made(were):
    """The assistant itself just made a thing under a remembered name, so what was read about an older one says nothing about it."""
    now = _sizes()
    names = {h: _names(h) for h in {r[0] for r in were} if h in now and now[h] > _ABSENT["sizes"].get(h, 0)}
    new = {r for r in were if r[1] in names.get(r[0], ())}
    if not new:
        return
    alive = {d.session_uid for h in {r[0] for r in new} for d in getattr(bpy.data, h)}
    for k in [k for k in _SEEN if _ROOTS[k] in new]:
        if not any(s[1] == "id" and s[2] in alive for s in _SEEN[k]["steps"]):
            forget(k)
    _ABSENT["things"] = _ABSENT["things"] - new


def _refuse(k, say):
    raise OpError(f"{k}: {say}. Nothing was changed. Read it again with describe before writing to it")


def _from_list(sig, pts, here):
    """A row of a list knows its place and, on a curve, the rows next to it."""
    out = {"kind": pts.kind, "n": sig["n"], "at": "", "i": here, "co": sig["co"]}
    return {**out, "near": sig["near"]} if pts.lines is not None else {**out, "ring": []}


def check(address, passed):
    """Raise when the address was read earlier and names something else now."""
    _load()
    k = key(address)
    old = _SEEN.get(k) or _row(k)
    if old is None:
        return
    now = _look(k, passed)
    if now == {a: b for a, b in old.items() if a != "ahead"}:
        return
    segs = k.split("/")
    first = len(segs) - len(passed)
    names = {s[0]: s for s in now["steps"]}
    for s in old["steps"]:
        n, q = s[0], names.get(s[0])
        if q is None or q[1] != s[1]:
            _refuse(k, "it names another kind of thing than when you read it")
        if s[1] == "id" and q[2] != s[2]:
            root = passed[n][0]
            still = next((d for d in root if d.session_uid == s[2]), None) if isinstance(root, bpy.types.bpy_prop_collection) else None
            if still is not None:
                _refuse(k, f"that is another {q[3]!r} now. The one you read is called {still.name!r} now: {'/'.join([*segs[:first + n], still.name, *segs[first + n + 1:]])}")
            if n == 0 and s[4]:  # the file was opened again since
                other, best = _instead(passed[0][2], s[4], root)
                if best is not None:
                    _refuse(k, f"the file was worked on since you read this, and {q[3]!r} is probably another one now. {best.name!r} looks like the one you read: {'/'.join([*segs[:first], best.name, *segs[first + 1:]])}")
                if other:
                    _refuse(k, f"the file was worked on since you read this, and nothing about {q[3]!r} is as it was, so it may be another one")
        if s[1] == "name" and q[2] != s[2]:
            coll = passed[n][0]
            at = next((i for i, d in enumerate(coll) if d.name == s[2]), None)
            if at is not None:
                _refuse(k, f"{segs[first + n]} is {q[2]!r} now. The one you read, {s[2]!r}, is at {'/'.join([*segs[:first + n], str(at), *segs[first + n + 1:]])} now")
        if s[1] == "place" and q[2] != s[2] and s[2] is not None:
            at = next((i for i, d in enumerate(passed[n][0]) if _place(d) == s[2]), None)
            if at is not None:
                _refuse(k, f"the list was put in another order. The one you read is at {'/'.join([*segs[:first + n], str(at), *segs[first + n + 1:]])} now")
    if "point" in old and "point" in now:
        data = next(v for _c, _s, v in reversed(passed) if isinstance(v, bpy.types.ID))
        pts = points.Points(data)
        spot = points.read(k, data)
        here = pts.index(*spot[:2])
        sig = old["point"]
        if sig.get("list"):
            sig = _from_list(sig, pts, here)
        i, way, maybe = pts.find(sig)
        head = k[:-len(points.TAIL.search(k)[0])]
        side = spot[2]
        if i is None:
            if maybe:
                _refuse(k, f"the shape was changed and this may not be the point you read. It could be {', '.join(head + pts.address(j) for j in maybe)}")
            _refuse(k, "the point you read is not there any more")
        if side and way < 0:
            side = "handle_left" if side == "handle_right" else "handle_right"
        if i != here or side != spot[2]:
            _refuse(k, f"the points were numbered again{', because the spline runs the other way' if way < 0 else ''}. The one you read is {head}{pts.address(i)}{'/' + side if side else ''} now")
