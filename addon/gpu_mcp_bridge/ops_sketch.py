"""Read a drawing made from above as the layout of an editable world.

Each layer of the drawing is one thing, and its name says what: `path:way`, `pond:pool`, `hill:top`. Redrawing a layer moves
that thing and nothing else, because the answer is an ordinary change for world_plan and world_apply. Nothing is written here."""

import math

import bpy
import numpy as np

from . import editable_math as M
from .ops import OpError, _int, _name, _scene
from .ops_gp import _gp

THINGS = {"path": "paths", "stream": "streams", "route": "routes", "road": "routes", "bridge": "bridges", "pond": "ponds", "hill": "hills", "pad": "pads"}
MOST = 64


def _drawing(layer, frame):
    if hasattr(layer, "get_frame_at"):
        f = layer.get_frame_at(frame)
    else:
        f = max((f for f in layer.frames if f.frame_number <= frame), key=lambda f: f.frame_number, default=None)
    return f.drawing if f else None


def lines(o, frame):
    """layer name -> its strokes as (points in the world, closed)."""
    out = {}
    for layer in o.data.layers:
        d = _drawing(layer, frame)
        m = np.array(o.matrix_world @ layer.matrix_local)
        rows = []
        for s in d.strokes if d else ():
            p = np.array([q.position for q in s.points], float).reshape(-1, 3)
            p = p @ m[:3, :3].T + m[:3, 3]
            if len(p) > 1 and np.ptp(p, axis=0).max() > 1e-6:
                rows.append((p, bool(s.cyclic)))
        out[layer.name] = rows
    return out


def _off(p, a, b):
    """How far each point is from the stretch a to b."""
    d = b - a
    n = float(d @ d)
    t = np.clip((p - a) @ d / n, 0, 1) if n else np.zeros(len(p))
    return np.hypot(*(p - a - t[:, None] * d).T)


def _far(p, line):
    return np.min([_off(p, a, b) for a, b in zip(line, line[1:])], axis=0)


def _thin(p, tol):
    keep, todo = {0, len(p) - 1}, [(0, len(p) - 1)]
    while todo:
        a, b = todo.pop()
        if b - a > 1:
            d = _off(p[a + 1:b], p[a], p[b])
            k = int(d.argmax())
            if d[k] > tol:
                keep.add(a + 1 + k)
                todo += [(a, a + 1 + k), (a + 1 + k, b)]
    return p[sorted(keep)]


def line(p):
    """The same line with as few points as still show its shape."""
    span = float(np.ptp(p, axis=0).max())
    tol = max(0.01, 0.002 * span)
    q = _thin(p, tol)
    while len(q) > MOST:
        tol *= 1.5
        q = _thin(p, tol)
    keep = [q[0]]
    for x in q[1:]:
        if math.dist(x, keep[-1]) >= 0.06:
            keep.append(x)
    return np.array(keep)


def shape(p):
    """Middle, half sides and turn (degrees) of a closed outline."""
    q = np.vstack([p, p[:1]])
    seg = np.hypot(*np.diff(q, axis=0).T)
    at = np.concatenate([[0], np.cumsum(seg)])
    s = np.linspace(0, at[-1], 257)[:-1]
    e = np.column_stack([np.interp(s, at, q[:, k]) for k in (0, 1)])
    x, y = e.T
    c = x * np.roll(y, -1) - np.roll(x, -1) * y
    area = c.sum() / 2
    if abs(area) < 1e-6:
        return None
    mid = np.array([((x + np.roll(x, -1)) * c).sum(), ((y + np.roll(y, -1)) * c).sum()]) / (6 * area)
    _, v = np.linalg.eigh(np.cov((e - mid).T))
    a, b = (np.ptp(e @ v[:, k]) / 2 for k in (1, 0))
    turn = math.degrees(math.atan2(v[1, 1], v[0, 1]))
    if a < b:
        a, b, turn = b, a, turn + 90
    return mid, a, b, (turn + 90) % 180 - 90, math.sqrt(abs(area) / math.pi)


def _pair(v):
    return [round(float(x), 3) for x in v]


def _near(a, b, tol):
    return a is not None and b is not None and math.dist(a, b) <= tol


def _row(kind, p, closed, was):
    """What a stroke says about its thing, or None when it already is so."""
    if kind in ("paths", "streams", "routes", "bridges"):
        q = line(np.vstack([p, p[:1]]) if closed else p)
        if len(q) < 2:
            raise OpError("the line is shorter than 6 cm")
        tol = max(0.05, 0.004 * float(np.ptp(q, axis=0).max()))
        if kind in ("paths", "streams"):
            old = np.array(was["points"], float) if was and was.get("points") else None
            if old is not None and math.dist(old[0], q[0]) <= tol and math.dist(old[-1], q[-1]) <= tol and _far(q, old).max() <= tol and _far(old, q).max() <= tol:
                return None
            return {"points": [_pair(x) for x in q]}
        row = {"from": _pair(q[0]), "to": _pair(q[-1])}
        if kind == "routes":
            row["via"] = [_pair(x) for x in line(p)[1:-1]][:: max(1, math.ceil((len(q) - 2) / 16))]
        if was and all(isinstance(was.get(k), list) and _near(was[k], row[k], tol) for k in ("from", "to")) and (kind == "bridges" or len(was["via"]) == len(row["via"]) and all(isinstance(a, list) and _near(a, b, tol) for a, b in zip(was["via"], row["via"]))):
            return None
        return row
    got = shape(p)
    if got is None:
        raise OpError("the outline has no inside")
    mid, a, b, turn, even = got
    tol = max(0.05, 0.02 * a)
    row = {"at": _pair(mid)}
    if kind == "ponds" and a > 1.15 * b:
        row.update(radius=round(b, 3), length=round(2 * a, 3), turn=round(turn, 1))
    else:
        row["radius"] = round(even, 3)
        if kind == "ponds" and was and was.get("length"):
            row["length"] = None
    if was and _near(was["at"], row["at"], tol) and abs(was["radius"] - row["radius"]) <= tol and abs((was.get("length") or 0) - (row.get("length") or 0)) <= 2 * tol \
            and ("turn" not in row or abs((was.get("turn", 0) - row["turn"] + 90) % 180 - 90) <= 3):
        return None
    if kind == "hills" and not was:
        row["height"] = round(0.35 * even, 2)
    return row


def op_world_sketch(args):
    from . import ops_editable as E
    o = _gp(_name(args, "sketch"))
    bpy.context.view_layer.update()  # a board that was just moved lies where it was until then
    world = _name(args, "world", required=False)
    root = E._root(world) if world else None
    if world and root is None:
        raise OpError(f"there is no editable world named {world!r}. Leave world out to lay out a new one from the drawing")
    spec = E._book(root)["spec"] if root else {}
    drawn = lines(o, _int(args, "frame", _scene().frame_current, -100000, 1000000))
    change, notes, spans = {}, [], []
    for name, strokes in drawn.items():
        word, _, ident = name.partition(":")
        kind, ident = THINGS.get(word.strip().lower()), ident.strip()
        if kind is None:
            notes.append(f"the layer {name!r} was left alone: a layer that lays something out is named {', '.join(THINGS)} with an id, such as path:way")
            continue
        E._ident(ident or "", f"the layer {name!r}")
        have = {x["id"]: x for x in spec.get(kind) or []}
        ids = [ident if k == 0 else f"{ident}-{k + 1}" for k in range(len(strokes))]
        rows = []
        for i, (p, closed) in zip(ids, strokes):
            flat = p[:, :2]
            if np.ptp(p[:, 2]) > 0.5 * np.ptp(flat, axis=0).max():
                raise OpError(f"{o.name} is not drawn from above: {name!r} stands upright. Make the drawing with gp_new and plane top")
            try:
                row = _row(kind, flat, closed, have.get(i))
            except OpError as e:
                raise OpError(f"{name!r}: {e}") from None
            if row:
                rows.append({"id": i, **row})
            spans.append(flat)
        rows += [{"id": i, "remove": True} for i in have if (i == ident or i.startswith(ident + "-") and i[len(ident) + 1:].isdigit()) and i not in ids]
        if rows:
            change[kind] = change.get(kind, []) + rows
    out = {"sketch": o.name, "change": change, "notes": notes}
    if root is None and spans:
        q = np.vstack(spans)
        lo, hi = q.min(0), q.max(0)
        out["new_world"] = {"size": round(max(4.0, 1.3 * float((hi - lo).max())), 1), "center": _pair((lo + hi) / 2)}
        out["next"] = "world_plan with a new world's name and change: these lists together with new_world"
    else:
        out["next"] = "world_plan with this change" if change else "nothing: the world already is as drawn"
    return out


OPS = {"world_sketch": op_world_sketch}
