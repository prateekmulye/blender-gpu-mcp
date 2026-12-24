"""An address that was read is held to what it named then.

`objects/Cable/data/splines/0/bezier_points/1` is a place in a list. After an artist reverses the curve, renames the
object or sorts the modifiers, it names something else, and a write to it lands on the wrong thing without any error.
`remember` keeps what an address named when it was last read or written, and `check` refuses the write when that thing
is somewhere else now, or can't be told apart any more. An address nobody read is not held to anything.
"""

from collections import OrderedDict

import bpy

from . import points
from .ops import OpError

MOST = 4096
_SEEN = OrderedDict()
PLACES = ("co", "position", "frame", "time")


def key(address):
    return "/".join(map(str, address)) if isinstance(address, list) else "/".join(s for s in address.split("/") if s)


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


def _look(address, passed):
    """What an address names: the datablocks and list items it passes, and the point it ends at."""
    out, data = {"steps": []}, None
    for n, (coll, seg, item) in enumerate(passed):
        if isinstance(item, bpy.types.ID):
            data = item
            out["steps"].append([n, "id", item.session_uid, item.name])
        elif isinstance(coll, bpy.types.bpy_prop_collection) and isinstance(seg, int):
            name = getattr(item, "name", None)
            out["steps"].append([n, "name", name] if isinstance(name, str) and name else [n, "place", _place(item)])
    spot = points.read(address, data) if data is not None else None
    if spot:
        pts = points.Points(data)
        out["point"] = pts.sign(pts.index(*spot[:2]))
        # The numbers of a spline are covered by the point itself, which is looked for by more than its place.
        out["steps"] = [s for s in out["steps"] if s[1] != "place"]
    return out


def remember(address, passed):
    if len(passed) > 0:
        k = key(address)
        _SEEN.pop(k, None)
        _SEEN[k] = _look(k, passed)
        while len(_SEEN) > MOST:
            _SEEN.popitem(last=False)


def forget(address=None):
    if address is None:
        _SEEN.clear()
    else:
        _SEEN.pop(key(address), None)


def _refuse(k, say):
    raise OpError(f"{k}: {say}. Nothing was changed. Read it again with describe before writing to it")


def check(address, passed):
    """Raise when the address was read earlier and names something else now."""
    k = key(address)
    old = _SEEN.get(k)
    if old is None:
        return
    now = _look(k, passed)
    if now == old:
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
        i, way, maybe = pts.find(old["point"])
        spot = points.read(k, data)
        here = pts.index(*spot[:2])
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
