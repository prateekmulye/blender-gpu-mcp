"""One exact edit that can be looked at first, refused, and taken back alone later.

An edit is a note on one thing: a control point, a handle, a mesh or lattice point, the place of an object, or any
setting. The plan makes the change, measures everything it does, and puts every bit back. Applying it checks that
nothing it depends on has changed, writes, and reads back what Blender stored. The note stays in the .blend with the
tag of the object (not only its name) and a memory of the point (not its number), so it can be taken out after a
rename, a reversal, a save and any amount of work by hand. No eval, no exec, no network.
"""

import json
import math
import os
from collections import OrderedDict

import bpy
import mathutils
import numpy as np

from . import one_copy, ops, ops_rna, picture_fix, points, seen
from .editable_math import digest
from .ops import OpError, _choice, _int, _name, _num, _obj, _pose_of, _respect_locks
from .ops_editable import _curves, _ident, _same_camera

BOOK = "bgmcp_exact"
TAG = "bgmcp_exact_id"  # on what an edit is about, so that the note finds it under any name without holding on to it
MOST = 200
TO_METRES = {"um": 1e-6, "mm": 1e-3, "cm": 1e-2, "m": 1.0}
SPACES = ("object", "world", "parent", "camera")
SURFACE = 2_000_000  # points of a finished surface that are compared
WATCHED = 64  # other objects that are compared before and after
_PLANS = OrderedDict()  # plans made in this session, to find their target again when it moved
_HELD = {}  # (scene, tag) -> what carries it, by the number Blender gives it until the file is closed, and its name


def _short(v):
    return f"{v:.4g}"


def _f32(v):
    return [float(np.float32(x)) for x in v]


def _shown(v):
    return [points.exact(x) for x in v] if isinstance(v, (list, tuple)) else points.exact(v) if isinstance(v, float) else v


# ---------------------------------------------------------------- what an edit is about

class Spot:
    """The one thing an edit writes, however it was named."""

    def __init__(self, root, sub, obj=None, pts=None, i=None, side=None, way=1):
        self.root, self.sub, self.obj, self.pts, self.i, self.side, self.way = root, sub, obj, pts, i, side, way
        self.bend = None  # what a step in the stored numbers becomes in the world, when modifiers such as a rig turn it on the way
        if pts is not None:
            self.bezier = hasattr(self.item, "handle_left")
            self.place = side or ("co" if pts.kind in ("curve", "mesh") else "co_deform" if pts.kind == "lattice" else "position")
        else:
            self.held, self.bezier = ops_rna._walk(root, sub, self.label_of(root, sub)), False
            self.place = "location" if isinstance(self.item, bpy.types.Object) else None

    @property
    def item(self):
        """Looked up every time: Blender moves the points of a mesh or of hair to another place in memory when it draws them."""
        return self.held if self.pts is None else self.pts.item(self.i)

    @staticmethod
    def label_of(root, sub):
        head = "scene" if root == bpy.context.scene else f"{ops_rna._root_of(root)}/{root.name}"
        return "/".join([head, *map(str, sub)])

    @property
    def address(self):
        if self.pts is None:
            return self.label_of(self.root, self.sub)
        head = f"objects/{self.obj.name}/data" if self.obj else self.label_of(self.pts.data, [])
        return f"{head}/{self.pts.address(self.i)}{'/' + self.field(self.side) if self.side else ''}"

    def at(self, rel):
        """The point rel places along the spline, counted the way it ran when the edit was made."""
        if not rel:
            return self.item
        j = self.pts.step(self.i, rel * self.way)
        return None if j is None else self.pts.item(j)

    def field(self, name):
        """A left handle is the right one after the spline is reversed."""
        if self.way > 0 or not name.startswith("handle_"):
            return name
        return name.replace("left", "@").replace("right", "left").replace("@", "right")

    def get(self, rel, name):
        item = self.at(rel)
        if item is None:
            return None
        v = getattr(item, self.field(name))
        if isinstance(v, (str, bool, int)) or v is None:
            return v
        if isinstance(v, float):
            return -v if name == "tilt" and self.way < 0 else v
        v = [list(r) if hasattr(r, "__len__") else r for r in v]
        return v[:3] if name == "co" else v

    def put(self, rel, name, v):
        item = self.at(rel)
        if item is None:
            return
        name = self.field(name)
        if name == "tilt" and self.way < 0:
            v = -v
        if name == "co" and len(item.co) == 4:
            v = [*v, item.co[3]]
        setattr(item, name, v)

    def tell(self):
        """Blender only notices some of these writes when it is told."""
        if self.pts is not None:
            if self.pts.kind == "mesh":
                self.pts.data.update()
            self.pts.data.update_tag()
        elif isinstance(self.root, bpy.types.ID):
            self.root.update_tag()
        bpy.context.view_layer.update()

    def refresh(self):
        if self.pts is not None:
            self.pts = points.Points(self.pts.data)


def _users(data):
    return [o for o in bpy.data.objects if o.data == data]


def _spot(target):
    """Resolve an address or mark:<name>. A numbered address that was read earlier is held to what it was then."""
    if isinstance(target, str) and target.startswith("mark:"):
        return _marked(target[5:])
    copy = one_copy.read(target)
    if copy:
        return one_copy.find(_obj(copy[0]), copy[1], target, copy[2])
    passed = []
    if not isinstance(target, str):
        raise OpError("target must be an address such as objects/Cable/data/splines/0/bezier_points/2 (exact_find gives one) or mark:<name>")
    side = None
    if target.endswith(("/handle_left", "/handle_right")):
        target, side = target.rsplit("/", 1)
    item = ops_rna._resolve(target, passed)
    seen.check(target, passed)
    if isinstance(item, bpy.types.bpy_prop_collection) or not hasattr(item, "bl_rna"):
        raise OpError(f"{target} is a list or a plain value; name one item, such as objects/Cable/data/splines/0/bezier_points/2")
    root, sub, obj = bpy.context.scene, [], None
    for coll, seg, v in passed:
        if isinstance(v, bpy.types.ID) and not v.is_embedded_data:
            root, sub = v, []
            if isinstance(v, bpy.types.Object):
                obj = v
        else:
            sub.append(seg)
    spot = points.read(target, root)
    if spot is None:
        if side:
            raise OpError(f"{target} has no handles")
        return Spot(root, sub)
    if obj is None or obj.data != root:
        mine = _users(root)
        obj = mine[0] if mine else None
    pts = points.Points(root)
    out = Spot(root, sub, obj, pts, pts.index(*spot[:2]), side)
    if side and not out.bezier:
        raise OpError(f"{target} is not a bezier point, so it has no handles")
    return out


# ---------------------------------------------------------------- the notes in the file

def _books():
    now = bpy.context.scene
    return [now, *[s for s in bpy.data.scenes if s != now]]


def _entries(kind):
    """name -> (scene, stored group) for notes or marks in every scene, this one first."""
    out = {}
    for s in _books():
        book = s.get(BOOK)
        if book is not None and kind in book:
            for k in book[kind].keys():
                out.setdefault(k, (s, book[kind][k]))
    return out


def _bearers(ref, s):
    """What carries the tag of a reference. In a full copy of a scene that is the copy, not the first one."""
    every = [q for q in getattr(bpy.data, ref["kind"]) if q.get(TAG) == ref["tag"] and not _gone(q)]
    here = [q for q in every if s in q.users_scene] if ref["kind"] == "objects" else every
    return here or every, bool(here) and any(q.name == ref["name"] and q not in here for q in every)


def _find(ref, s):
    """(what a note is about, []) under any name, (None, []) when it is gone, or (None, those it could be)."""
    pool = getattr(bpy.data, ref["kind"])
    if not ref["tag"]:  # linked from another file, where nothing can be written on it
        return pool.get((ref["name"], ref["library"]) if ref["library"] else ref["name"]), []
    key = (s.session_uid, ref["tag"])
    held = _HELD.get(key)
    if held:
        q = pool.get(held[1])
        if q is None or q.session_uid != held[0]:
            q = next((q for q in pool if q.session_uid == held[0]), None)
            if q is not None:
                _HELD[key] = (q.session_uid, q.name)
        return q, []
    could, moved = _bearers(ref, s)
    # A duplicate carries the tag too. Blender numbers its name, and that one is the artist's own.
    stem = ref["name"][:-4] if ref["name"][-4:-3] == "." and ref["name"][-3:].isdigit() else ref["name"]
    if not moved:
        could = [q for q in could if q.name == ref["name"] or not (q.name.startswith(stem + ".") and q.name[len(stem) + 1:].isdigit())]
    if len(could) != 1:
        return None, could
    _HELD[key] = (could[0].session_uid, could[0].name)
    return could[0], []


def _hold(idb, s, ref=None):
    """How a note refers to something: by a tag on it and its name. A pointer would keep it in the file after an artist deleted it."""
    kind = next(k for k in ops_rna.ROOTS if any(q == idb for q in [getattr(bpy.data, k).get((idb.name, idb.library.filepath if idb.library else None))]))
    if idb.library is not None or idb.override_library is not None:
        return {"kind": kind, "name": idb.name, "tag": None, "library": idb.library.filepath if idb.library else None}
    tag = idb.get(TAG)
    if tag is None or not (ref and ref["tag"] == tag) and _others_tag(idb, tag):
        tag = idb[TAG] = os.urandom(6).hex()
    if ref and ref["tag"] == tag or not _others_tag(idb, tag, True):
        _HELD[s.session_uid, tag] = (idb.session_uid, idb.name)
    return {"kind": kind, "name": idb.name, "tag": tag, "library": None}


def _others_tag(idb, tag, unsure=False):
    """True when a note with this tag is about something else, so idb only got it as a duplicate. unsure asks if that can't be told."""
    for kind in ("notes", "marks"):
        for sc, g in _entries(kind).values():
            n = json.loads(g["json"])
            for ref in (n.get("ref"), n.get("was_ref")):
                if ref and ref["tag"] == tag:
                    q, could = _find(ref, sc)
                    if bool(could) if unsure else not could and q != idb:
                        return True
    return False


def _load(entry):
    s, g = entry
    note = json.loads(g["json"])
    note["could"] = []
    if note.get("in_scene"):
        note["root"] = s
    elif note.get("ref"):
        note["root"], note["could"] = _find(note["ref"], s)
    else:
        note["root"] = g.get("root")  # as it was written before there were tags
    note["was"] = _find(note["was_ref"], s)[0] if note.get("was_ref") else g.get("was")
    note["scene"] = s
    return note


def _save(kind, name, note):
    s = note.pop("scene", None) or bpy.context.scene
    root, was, _could = note.pop("root"), note.pop("was", None), note.pop("could", None)
    note["in_scene"] = root == s
    if root is not None and root != s:
        note["ref"] = _hold(root, s, note.get("ref"))
    note["was_ref"] = _hold(was, s, note.get("was_ref")) if was is not None else None
    if BOOK not in s:
        s[BOOK] = {}
    if kind not in s[BOOK]:
        s[BOOK][kind] = {}
    s[BOOK][kind][name] = {"json": json.dumps(note)}


@bpy.app.handlers.persistent
def let_go(*_):
    """Before a file is saved: a note from an older version lets go of what it points at, and a duplicate made while
    the add-on looked on loses the tag it took along, because later nobody could tell the two apart."""
    tags = {}
    for kind in ("notes", "marks"):
        for k, (s, g) in _entries(kind).items():
            n = _load((s, g))
            if g.get("root") is not None or g.get("was") is not None:
                _save(kind, k, n)
                n = _load(_entries(kind)[k])
            for q, ref in ((n["root"], n.get("ref")), (n["was"], n.get("was_ref"))):
                if q is not None and ref and ref["tag"]:
                    tags.setdefault((ref["kind"], ref["tag"]), set()).add(q)
    for pool in {k for k, _t in tags}:
        for q in getattr(bpy.data, pool):
            mine = tags.get((pool, q.get(TAG)))
            if mine and q not in mine and q.library is None and (pool != "objects" or any(set(q.users_scene) & set(m.users_scene) for m in mine)):
                del q[TAG]


bpy.app.handlers.save_pre[:] = [f for f in bpy.app.handlers.save_pre if f.__name__ != "let_go"] + [let_go]


def _drop(kind, name):
    refs = []
    for s in _books():
        book = s.get(BOOK)
        if book is not None and kind in book and name in book[kind]:
            n = json.loads(book[kind][name]["json"])
            refs += [r for r in (n.get("ref"), n.get("was_ref")) if r]
            del book[kind][name]
            if not len(book[kind]):
                del book[kind]
            if not len(book):
                del s[BOOK]
    used = {r["tag"] for q in ("notes", "marks") for _s, g in _entries(q).values() for n in [json.loads(g["json"])] for r in (n.get("ref"), n.get("was_ref")) if r}
    for r in refs:
        if r["tag"] and r["tag"] not in used:
            for q in getattr(bpy.data, r["kind"]):
                if q.get(TAG) == r["tag"] and q.library is None:
                    del q[TAG]


def _gone(root):
    return root is None or isinstance(root, bpy.types.Object) and not root.users_scene


def _which(note, what, answer=None):
    """A question when a duplicate made without the add-on can't be told from the thing itself. The answer settles it."""
    could = note.get("could")
    if not could:
        return None
    head = [f"{note['ref']['kind']}/{q.name}" for q in could]
    if note.get("sig") is not None:
        choices = []
        for q, h in zip(could, head):
            pts = points.Points(q.data) if isinstance(q, bpy.types.Object) and points.supported(q.data) else None
            i, _way, maybe = pts.find(note["sig"]) if pts else (None, 1, [])
            choices += [f"{h}/data/{pts.address(j)}" for j in ([i] if i is not None else maybe)]
    else:
        choices = head
    if answer is not None:
        k = next((k for k, h in enumerate(head) if isinstance(answer, str) and (answer + "/").startswith(h + "/")), None)
        if k is None:
            raise OpError(f"where must be one of {', '.join(choices or head)}")
        note["root"], note["could"] = could[k], []
        return None
    return {"id": "where", "say": f"{' and '.join(q.name for q in could)} are duplicates of each other, made and renamed without this tool, and {what} could be about any of them. Tell which one is meant", "choices": choices or head}


def _again(note, what, answer=None):
    """(Spot, None) for the thing a note or mark is about, wherever it is now, or (None, a conflict that asks)."""
    ask = _which(note, what, answer)
    if ask:
        return None, ask
    if answer is not None and note.get("sig") is None:
        answer = None
    root = note["root"]
    if _gone(root) and not note.get("picture"):
        raise OpError(f"{what}: {note['called']} was deleted, so there is nothing left to change")
    if note.get("picture"):
        if note["state"] == "in" and picture_fix.node_of(note["scene"], note["id"]) is None:
            raise OpError(f"{what}: its node is not in the compositor any more, so it corrects nothing")
        return _Picture(note["scene"], note["called"]), None
    if note.get("copy"):
        place, who = note["copy"]["landed"] if note.get("state") == "in" else note["copy"]["place"], note["copy"].get("who")
        if place is None:
            got = one_copy.rows(root)
            if got is not None and who is not None and ((got[3] == who).any() or one_copy.stands(got, note["copy"]["place"])):
                raise OpError(f"{what}: the copy of {root.name} that it hid is there again, because the scatter was changed. Find it with exact_find and give exact_plan the same request with its address")
            raise OpError(f"{what}: this copy of {root.name} is hidden by the edit. undo brings it back")
        return one_copy.find(root, place, what, who, note["copy"].get("follow", 0.0)), None
    sig = note.get("sig")
    if sig is None:
        try:
            return Spot(root, note["sub"]), None
        except OpError:
            raise OpError(f"{what}: {note['called']} is not there any more. It was deleted or renamed inside {root.name}")
    if not isinstance(root, bpy.types.Object) or not points.supported(root.data):
        raise OpError(f"{what}: {root.name} is not the kind of shape it was")
    pts = points.Points(root.data)
    head = f"objects/{root.name}/data/"
    if answer is not None:
        spot = points.read(answer, root.data) if isinstance(answer, str) and answer.startswith(head) else None
        if spot is None:
            raise OpError(f"where must be the address of a point on {root.name}, such as {head}{pts.address(0)}")
        ops_rna._resolve(answer)
        return Spot(root.data, [], root, pts, pts.index(*spot[:2]), note.get("side")), None
    i, way, maybe = pts.find(sig)
    if i is not None:
        return Spot(root.data, [], root, pts, i, note.get("side"), way), None
    if not maybe:
        raise OpError(f"{what}: the point it was about is not on {root.name} any more, or everything around it changed. "
                      "Find it again with exact_find and give its address")
    choices = [head + pts.address(j) for j in maybe]
    return None, {"id": "where", "say": f"{root.name} was reshaped, and {what} could be about {'any of these points' if len(maybe) > 1 else 'this point, but nothing near it is where it was'}. Which one is it?",
                  "choices": choices}


def _marked(name, answer=None):
    e = _entries("marks").get(name)
    if e is None:
        raise OpError(f"there is no mark {name!r}. The file has: {', '.join(_entries('marks')) or 'none'}")
    spot, ask = _again(_load(e), f"mark {name}", answer)
    if ask:
        raise OpError(f"{ask['say']} {', '.join(ask['choices'])}. Set the mark again with exact_mark")
    return spot


# ---------------------------------------------------------------- directions and lengths

def _matrix(o):
    return np.array(o.evaluated_get(bpy.context.evaluated_depsgraph_get()).matrix_world, float)


def _axes(m, label):
    long = np.linalg.norm(m[:3, :3], axis=0)
    if not np.isfinite(m).all() or long.min() < 1e-12:
        raise OpError(f"{label} is scaled to nothing along one axis, so it has no direction there")
    return m[:3, :3] / long, long


BENDS = {"ARMATURE", "CAST", "CORRECTIVE_SMOOTH", "CURVE", "DISPLACE", "HOOK", "LAPLACIANDEFORM", "LAPLACIANSMOOTH", "LATTICE", "MESH_DEFORM", "SHRINKWRAP",
         "SIMPLE_DEFORM", "SMOOTH", "SURFACE_DEFORM", "WARP", "WAVE"}


def _benders(o):
    return [m for m in o.modifiers if m.show_viewport and m.type in BENDS] if o is not None and o.type == "MESH" else []


def _posed(o, only=None):
    """Where the stored points of a mesh are seen in the world, once a rig, a hook or another bending modifier has moved them, or
    None when nothing bends it. Modifiers that make other points are switched off for the look. only: one point."""
    if not _benders(o):
        return None
    off = [m for m in o.modifiers if m.show_viewport and m.type not in BENDS]
    try:
        for m in off:
            m.show_viewport = False
        if off:
            bpy.context.view_layer.update()
        ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
        me, m = ev.data, np.array(ev.matrix_world, float)
        if len(me.vertices) != len(o.data.vertices):
            return None
        if only is not None:
            return m[:3, :3] @ np.array(me.vertices[only].co, float) + m[:3, 3]
        co = np.empty(len(me.vertices) * 3, np.float32)
        me.vertices.foreach_get("co", co)
        return co.reshape(-1, 3).astype(float) @ m[:3, :3].T + m[:3, 3]
    finally:
        for m in off:
            m.show_viewport = True
        if off:
            bpy.context.view_layer.update()


def _find_bend(p, spot, step):
    """Measure what the modifiers make of a step at this point, by taking three small ones and putting the point back."""
    at = _posed(spot.obj, spot.i) if spot.pts is not None and spot.pts.kind == "mesh" else None
    if at is None:
        bent = [m.name for m in spot.obj.modifiers if m.show_viewport and m.type in BENDS] if spot.pts is not None and spot.pts.kind != "mesh" and spot.obj else []
        if bent:
            p.notes.append(f"{', '.join(bent)} bends {spot.obj.name} after its points are stored. The move is measured before that, so what is seen can go another way")
        return
    raw, co, plain = Raw(spot), np.array(spot.get(0, "co"), float), _carrier(spot)
    h = float(max(np.abs(step).max(), 1e-3 * max(spot.obj.dimensions), 64 * np.spacing(np.float32(np.abs(co).max()))))
    cols = []
    try:
        for k in range(3):
            to = _f32(co + h * np.eye(3)[k])
            spot.put(0, "co", to)
            spot.tell()
            cols.append((_posed(spot.obj, spot.i) - at) / (to[k] - co[k]))
    finally:
        raw.give(spot, [])
        spot.refresh()
    bend = np.array(cols).T
    if np.allclose(bend, plain, rtol=0, atol=1e-3 * np.abs(plain).max()):
        return
    names = ", ".join(m.name for m in _benders(spot.obj))
    if not np.isfinite(bend).all() or np.linalg.cond(bend) > 1e4:
        p.notes.append(f"{names} holds this point where it is seen, so the move is measured in the stored shape, before that")
        return
    spot.bend = bend
    p.notes.append(f"{names} bends {spot.obj.name} after its points are stored. The move is measured where the point is seen in this frame; in another pose it goes along with the body")


def _carrier(spot):
    """The matrix that turns a step in the stored numbers into a step in the world."""
    if spot.bend is not None:
        return spot.bend
    if spot.pts is not None:
        return _matrix(spot.obj)[:3, :3] if spot.obj else np.eye(3)
    if isinstance(spot, one_copy.Copy):
        return _matrix(spot.obj)[:3, :3]
    o = spot.item
    m = np.eye(3)
    if o.parent is not None:
        # What Blender puts in front of location: the parent (or its bone, or its vertices) as it stands now.
        own = np.array(o.matrix_basis, float)[:3, :3]
        if abs(np.linalg.det(own)) < 1e-18:
            raise OpError(f"{o.name} is scaled to nothing, so its place in its parent can't be worked out")
        m = np.array(o.matrix_parent_inverse, float)[:3, :3]
        local = np.array(o.matrix_local, float)[:3, :3]
        front = local @ np.linalg.inv(own)
        if o.parent_type == "OBJECT":
            m = _matrix(o.parent)[:3, :3] @ m
        else:
            m = _matrix(o.parent)[:3, :3] @ front
    return m


def _wish(ask, spot):
    """The step in stored numbers that a move means, the step in the world, and the meaning in words."""
    move = ask["move"]
    if not isinstance(move, dict) or set(move) - {"by", "to", "unit", "space", "axes_of", "own_units", "camera"} or ("by" in move) == ("to" in move):
        raise OpError("move is {\"by\": [x, y, z], \"unit\": \"mm\"} with space and axes_of if you need them, or {\"to\": [x, y, z], \"unit\": \"m\", \"space\": \"world\"}")
    if spot.place is None:
        raise OpError(f"{spot.address} has no place to move. Use set or add for its settings")
    if spot.pts is not None and spot.obj is None and move.get("space", "object") != "object":
        raise OpError(f"no object in the scene wears {spot.pts.data.name}, so only space object has a meaning")
    v = np.array(ops._vec(move, "by" if "by" in move else "to", None, -1e9, 1e9))
    unit = move.get("unit")
    if unit not in TO_METRES:
        raise OpError(f"say the unit of the move: {', '.join(TO_METRES)}")
    us = bpy.context.scene.unit_settings
    per = TO_METRES[unit] / (us.scale_length if us.system != "NONE" else 1.0)
    space = _choice(move, "space", "world" if "to" in move else "object", SPACES)
    m = _carrier(spot)
    if abs(np.linalg.det(m / max(np.abs(m).max(), 1e-300))) < 1e-15:
        raise OpError(f"{spot.obj.name if spot.obj else spot.address} is squashed flat, so a move in the world has no single meaning in it")
    if "to" in move:
        if space not in ("world", "object") or "axes_of" in move or move.get("own_units"):
            raise OpError("a move to a place takes space world, or object for the shape's own coordinates")
        now = np.array(spot.get(0, spot.place), float)
        goal = v * per
        if space == "world":
            if spot.bend is not None:
                goal = now + np.linalg.solve(m, goal - _place(spot))
            elif spot.pts is not None:
                whole = _matrix(spot.obj)
                goal = np.linalg.solve(m, goal - whole[:3, 3])
            else:
                goal = now + np.linalg.solve(m, goal - _place(spot))
        step = goal - now
        return step, m @ step, f"to {', '.join(_short(x) for x in v)} {unit} in {'the world' if space == 'world' else 'the coordinates of the shape itself'}"
    who = None
    if "axes_of" in move:
        if space != "object":
            raise OpError("axes_of goes with space object")
        who = _obj(_name(move, "axes_of"))
    elif space == "object":
        who = spot.obj if spot.pts is not None else spot.item
    elif space == "parent":
        who = (spot.obj if spot.pts is not None else spot.item).parent
        if who is None:
            raise OpError(f"{spot.obj.name if spot.obj else spot.item.name} has no parent")
    elif space == "camera":
        who = _camera(move)
    if who is None:
        turn, long, name = np.eye(3), np.ones(3), "the world"
    elif space == "object" and "axes_of" not in move and isinstance(spot, one_copy.Copy):
        (turn, long), name = _axes(spot.matrix(), "the copy"), "the copy"
    else:
        turn, long = _axes(_matrix(who), who.name)
        name = who.name
    if move.get("own_units"):
        if space == "camera":
            raise OpError("own_units is for an object's axes, not a camera's")
        v = v * long
    world = turn @ (v * per)
    size = np.linalg.norm(world) / per
    along = [a for a, x in zip("XYZ", v) if x]
    words = (f"{_short(size)} {unit} measured in the world, along the {' and '.join(along) or 'X'} {'axes' if len(along) > 1 else 'axis'} of {name}")
    if space == "camera":
        words += " (X right, Y up, Z towards the camera)"
    if who is not None and space != "camera" and not np.allclose(long, 1, atol=1e-6):
        mine = np.linalg.norm(v / long)
        words += f". {name} is scaled, so in its own units that is {_short(mine)} {unit}"
        if not move.get("own_units"):
            words += ". For the same number in its own units instead, add own_units"
    return np.linalg.solve(m, world), world, words


# ---------------------------------------------------------------- the rows of an edit

def _value_rows(ask, spot):
    rows, asked = [], {}
    target = spot.item
    props = target.bl_rna.properties
    for way in ("set", "add"):
        want = ask.get(way) or {}
        if not isinstance(want, dict) or len(want) > 32:
            raise OpError(f"{way} is an object of up to 32 setting: value")
        for k, v in want.items():
            p = props.get(k)
            if p is None or k == "rna_type":
                raise OpError(f"{spot.address} has no setting named {k!r}")
            if k in asked:
                raise OpError(f"{k} is given twice")
            if p.type in ("POINTER", "COLLECTION") or p.type == "ENUM" and p.is_enum_flag:
                raise OpError(f"{k} is a link or a list. Use set_props for it")
            if spot.pts is not None and (k == spot.place or k.startswith("handle_") and not k.endswith("_type")):
                raise OpError(f"{k} is a place. Use move for it")
            now = spot.get(0, k)
            if way == "add":
                a, b = ops_rna._numbers(now), ops_rna._numbers(v)
                if p.type not in ("FLOAT", "INT") or a is None or b is None or len(a) != len(b):
                    raise OpError(f"add needs a number for {k}, or a list as long as its own")
                v = [x + y for x, y in zip(a, b)]
                v = v if isinstance(now, list) else v[0]
                v = v if p.type == "FLOAT" else [int(x) for x in v] if isinstance(v, list) else int(v)
            v = ops_rna._convert(p, v, f"{spot.address}.{k}")
            if isinstance(v, mathutils.Matrix):
                v = [list(r) for r in v]
            asked[k] = v
            if "rotation_mode" in asked and any("rotation_" in q and q != "rotation_mode" for q in asked):
                raise OpError("rotation_mode decides which numbers turn it. Change it in an edit of its own, then turn it")
            ops_rna._turns(target, {k: v}, spot.address)
            rows.append({"rel": 0, "field": k, "how": "add" if way == "add" else "set", "to": v})
    return rows, asked


def _move_rows(ask, spot, step, conflicts, resolve):
    """Every number a move writes: the point, the handles that go with it, and types that must change first."""
    rows = []
    policy = _choice(ask, "handles", "follow", ("follow", "stay"))
    near = _choice(ask, "neighbours", "show", ("show", "pin", "refuse"))

    def types(rel, to):
        for h in ("handle_left_type", "handle_right_type"):
            if spot.get(rel, h) != to:
                rows.append({"rel": rel, "field": h, "how": "set", "to": to})
    if not spot.bezier:
        if "handles" in ask or near != "show":
            raise OpError("handles and neighbours are for points of bezier curves")
        return [{"rel": 0, "field": spot.place, "how": "move", "by": step.tolist()}], policy, near
    kinds = {h: spot.get(0, h + "_type") for h in ("handle_left", "handle_right")}
    if spot.side:
        if "handles" in ask or near != "show":
            raise OpError("handles and neighbours are for moving a point, not a handle")
        side = spot.side
        if kinds[side] in points.AUTOMATIC:
            got = resolve.get("handle")
            if got is None:
                conflicts.append({"id": "handle", "say": f"Blender places this handle itself ({kinds[side].lower()}), so a move would be undone at once. free moves it alone, aligned keeps the curve smooth and turns the handle on the other side with it",
                                  "choices": ["free", "aligned"]})
                return [], policy, near
            types(0, _choice(resolve, "handle", None, ("free", "aligned")).upper())
        rows.append({"rel": 0, "field": side, "how": "move", "by": step.tolist()})
        return rows, policy, near
    if near == "pin":
        for rel in (-1, 0, 1):
            if spot.at(rel) is not None and ({spot.get(rel, "handle_left_type"), spot.get(rel, "handle_right_type")} & points.AUTOMATIC):
                types(rel, "FREE")
        kinds = dict.fromkeys(kinds, "FREE") if set(kinds.values()) & points.AUTOMATIC else kinds
    if policy == "stay" and set(kinds.values()) & points.AUTOMATIC:
        raise OpError("the handles of this point are automatic: Blender places them again when the point moves, so they can't stay. Use neighbours pin to turn them into fixed ones first, or handles follow")
    rows.append({"rel": 0, "field": "co", "how": "move", "by": step.tolist()})
    if policy == "follow":
        rows += [{"rel": 0, "field": h, "how": "move", "by": step.tolist()} for h, k in kinds.items() if k not in points.AUTOMATIC]
    return rows, policy, near


def _around(spot):
    """The handles that Blender may place again when this point changes, as stored now."""
    if not spot.bezier:
        return {}
    return {(rel, h): spot.get(rel, h) for rel in (-1, 0, 1) if spot.at(rel) is not None for h in ("handle_left", "handle_right")}


def _write(spot, rows):
    """Write rows (each with before and after), then read back. Blender re-aligns handles while numbers change, so
    the types go first, the point next, and the fixed handles last."""
    order = {"handle_left_type": 0, "handle_right_type": 0, "co": 1}
    for r in sorted(rows, key=lambda r: order.get(r["field"], 2)):
        spot.put(r["rel"], r["field"], r["after"])
    for r in rows:  # aligning rounds a handle a little, so it gets its own numbers last
        if r["field"] in ("handle_left", "handle_right") and _near(spot.get(r["rel"], r["field"]), r["after"]):
            _lay(spot, r["rel"], r["field"], r["after"])
    if spot.pts is not None:
        spot.refresh()


class Raw:
    """Every stored number an edit could touch, so that a try can be taken back to the bit."""

    def __init__(self, spot):
        self.spot, self.rows = spot, []
        if spot.pts is not None and spot.pts.kind == "curve":
            for s in spot.pts.data.splines:
                pts = s.bezier_points if s.type == "BEZIER" else s.points
                names = [("handle_left_type", 1, np.int32), ("handle_right_type", 1, np.int32), ("co", 3, np.float32), ("handle_left", 3, np.float32),
                         ("handle_right", 3, np.float32)] if s.type == "BEZIER" else [("co", 4, np.float32)]
                self.rows.append((pts, [(n, w, t) for n, w, t in [*names, ("radius", 1, np.float32), ("tilt", 1, np.float32)]]))
        elif spot.pts is not None:
            self.rows.append((spot.pts.data.vertices if spot.pts.kind == "mesh" else spot.pts.data.points, [(spot.place, 3, np.float32)]))
        self.was = self.take()

    def take(self):
        out = []
        for pts, names in self.rows:
            for n, w, t in names:
                a = np.empty(len(pts) * w, t)
                pts.foreach_get(n, a)
                out.append(a)
        return out

    def give(self, spot, rows):
        """Put everything back and make sure of it."""
        for r in rows:
            if spot.pts is None or r["field"] not in ("co", "handle_left", "handle_right", "handle_left_type", "handle_right_type"):
                spot.put(r["rel"], r["field"], r["before"])
        n = 0
        for pts, names in self.rows:
            for name, _w, _t in names:
                pts.foreach_set(name, self.was[n])
                n += 1
        spot.tell()
        if any(a.tobytes() != b.tobytes() for a, b in zip(self.was, self.take())) or any(spot.get(r["rel"], r["field"]) != r["before"] for r in rows):
            raise OpError(f"{spot.address} could not be put back exactly after a try. Go back to a checkpoint and report this")


# ---------------------------------------------------------------- measuring

def _surface(o):
    """The finished surface in the world, or None."""
    if o is None or o.type not in ops.SOLID:
        return None
    ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    me = ev.to_mesh()
    try:
        if me is None or len(me.vertices) > SURFACE:
            return None
        co = np.empty(len(me.vertices) * 3, np.float32)
        me.vertices.foreach_get("co", co)
    finally:
        ev.to_mesh_clear()
    m = np.array(ev.matrix_world, float)
    return co.reshape(-1, 3).astype(float) @ m[:3, :3].T + m[:3, 3]


def _print_of(o):
    """Everything another object shows: where it stands, its surface, and the copies it carries."""
    dg = bpy.context.evaluated_depsgraph_get()
    ev = o.evaluated_get(dg)
    parts = [np.array(ev.matrix_world, np.float32)]
    s = _surface(o)
    if s is not None:
        parts.append(s)
    c = _copies(o)
    if c is not None:
        parts.append(c)
    return digest(*parts)


def _copies(o):
    """The matrices of the copies an object carries, one row each, or None."""
    if o is None or not any(m.type == "NODES" for m in o.modifiers):
        return None
    ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    whole = ev.evaluated_geometry()  # the points below are gone when this is
    copies = whole.instances_pointcloud()
    if copies is None or "instance_transform" not in copies.attributes:
        return None
    a = np.empty(len(copies.points) * 16, np.float32)
    copies.attributes["instance_transform"].data.foreach_get("value", a)
    return a.reshape(-1, 16)


def _touched(spot):
    """Names of the objects Blender worked out again after a change."""
    names = set()

    def note(_scene, dg):
        for u in dg.updates:
            if isinstance(u.id, bpy.types.Object) and (u.is_updated_geometry or u.is_updated_transform):
                names.add(u.id.name)
    note = bpy.app.handlers.persistent(note)
    bpy.app.handlers.depsgraph_update_post.append(note)
    try:
        spot.tell()
    finally:
        bpy.app.handlers.depsgraph_update_post.remove(note)
    return names


def _camera(args):
    cam = _obj(_name(args, "camera")) if args.get("camera") else bpy.context.scene.camera
    if cam is None or cam.type != "CAMERA":
        raise OpError("give a camera, or set one for the scene first")
    return cam


def _project(cam, at):
    """(x, y in pixels from the top left, depth) of a place in the world."""
    from bpy_extras.object_utils import world_to_camera_view
    r = bpy.context.scene.render
    u = world_to_camera_view(bpy.context.scene, cam, mathutils.Vector(at))
    k = r.resolution_percentage / 100
    return u.x * r.resolution_x * k, (1 - u.y) * r.resolution_y * k, u.z


def _place(spot):
    """Where the thing is in the world, or None for a setting."""
    if spot.place is None:
        return None
    if isinstance(spot, one_copy.Copy):
        return spot.matrix()[:3, 3]
    if spot.pts is None:
        return _matrix(spot.item)[:3, 3]
    if spot.obj is None:
        return None
    seen_at = _posed(spot.obj, spot.i) if spot.pts.kind == "mesh" else None
    if seen_at is not None:
        return seen_at
    m = _matrix(spot.obj)
    return m[:3, :3] @ np.array(spot.get(0, spot.place), float) + m[:3, 3]


def _screen(spot, world, cam):
    at = _place(spot)
    if at is None or cam is None:
        return None
    x, y, z = _project(cam, at)
    out = {"camera": cam.name, "frame": bpy.context.scene.frame_current, "at": [round(x, 1), round(y, 1)]}
    r, k = bpy.context.scene.render, bpy.context.scene.render.resolution_percentage / 100
    if z <= 0 or not (0 <= x <= r.resolution_x * k and 0 <= y <= r.resolution_y * k):
        out["in_picture"] = False
        return out
    long = np.linalg.norm(world)
    if long:
        # A tiny step is lost in the projection's own rounding, so a longer one is measured and scaled down.
        far = max(1.0, z * 0.001 / long)
        x2, y2, _z = _project(cam, at + world * far)
        out["moves_pixels"] = float(f"{math.hypot(x2 - x, y2 - y) / far:.3g}")
    return out


# ---------------------------------------------------------------- planning

class Plan:
    pass


def _editable(spot, conflicts, resolve):
    """Refuse what would not last, and ask when the shape is shared."""
    o, data = spot.obj, spot.pts.data if spot.pts is not None else None
    for idb in (o, data, spot.root):
        if idb is not None and idb.library is not None:
            raise OpError(f"{idb.name} is linked from another file, so a change here would be lost. Change it there, or make a library override of it first")
    if data is None:
        if isinstance(spot.item, bpy.types.Object) and spot.item.mode != "OBJECT":
            raise OpError(f"{spot.item.name} is in {spot.item.mode.replace('_', ' ').title()} mode. Leave it first")
        return
    for q in _users(data):
        if q.mode != "OBJECT":
            raise OpError(f"{q.name} is open in {q.mode.replace('_', ' ').title()} mode, and Blender would write over a change made now. Leave that mode first")
    if getattr(data, "shape_keys", None) is not None and spot.place != "co_deform" or spot.place == "co_deform" and data.shape_keys is not None:
        raise OpError(f"{data.name} has shape keys, and those decide where its points are. This does not edit shape keys yet: use shape_key or sculpting on the key you mean")
    others = [q.name for q in _users(data) if q != o]
    if others and o is not None:
        got = resolve.get("shared")
        if got is None:
            conflicts.append({"id": "shared", "say": f"{o.name} shares its shape with {', '.join(others[:6])}{f' and {len(others) - 6} more' if len(others) > 6 else ''}. all changes every one of them, own gives {o.name} a copy of its own first",
                              "choices": ["all", "own"]})
        elif got not in ("all", "own"):
            raise OpError("shared: choose all or own")


def _animated(spot, rows):
    idb = spot.pts.data if spot.pts is not None else spot.item.id_data
    a = getattr(idb, "animation_data", None)
    if a is None:
        return
    acts = [x for x in [a.action, *(s.action for t in a.nla_tracks for s in t.strips)] if x]
    paths = {c.data_path for x in acts for c in _curves(x)} | {d.data_path for d in a.drivers}
    for r in rows if paths else ():
        item = spot.at(r["rel"])
        try:
            path = item.path_from_id(spot.field(r["field"]))
        except (ValueError, AttributeError):
            continue
        if path in paths:
            raise OpError(f"{r['field']} of {spot.address} has keys or a driver, which would put it back at the next frame. Change those with edit_keys, keyframe or driver tools instead")


FIELDS = {"id", "target", "move", "set", "add", "handles", "neighbours", "tolerance_mm", "keep", "frame", "camera", "resolve", "undo", "redo", "picture"}


def _loose():
    """What was changed by hand and not keyed, though it has keys: going to another frame would put it back to them."""
    sc = bpy.context.scene
    now, loose = sc.frame_current_final, []
    for pool in (bpy.data.objects, bpy.data.cameras, bpy.data.lights, bpy.data.materials, bpy.data.shape_keys, bpy.data.armatures, bpy.data.curves, bpy.data.worlds, bpy.data.node_groups, bpy.data.scenes):
        for q in pool:
            ad = getattr(q, "animation_data", None)
            if ad is None or ad.action is None or q.library is not None or len(ad.nla_tracks) or ad.action_influence != 1:
                continue
            for c in ops._fcurves(ad):
                if c.mute or not c.is_valid:
                    continue
                try:
                    v = q.path_resolve(c.data_path)
                    v = v[c.array_index] if hasattr(v, "__getitem__") and not isinstance(v, str) else v
                except (ValueError, IndexError, TypeError):
                    continue
                if isinstance(v, float) and abs(v - c.evaluate(now)) > 2e-6 * max(1.0, abs(v)):
                    loose.append(f"{q.name} ({c.data_path})")
                    break
    return loose


def _go(f):
    """Go to another frame, but never at the cost of a pose that was not keyed."""
    sc = bpy.context.scene
    if f == sc.frame_current and not sc.frame_subframe:
        return
    loose = _loose()
    if loose:
        raise OpError(f"{', '.join(loose[:5])} {'was' if len(loose) == 1 else 'were'} changed by hand and not keyed, and going to another frame would throw that away. Key it first, or stay in frame {sc.frame_current} (no frame, and follow false for a correction of the picture)")
    sc.frame_set(f)


def _work(args, shoot=None, commit=False):
    """Everything about an edit: found, tried, measured and put back. With commit, left in place when nothing is wrong."""
    unknown = set(args) - FIELDS - {"plan"}
    if unknown:
        raise OpError(f"unknown: {', '.join(sorted(unknown))}. An edit takes {', '.join(sorted(FIELDS))}")
    sc = bpy.context.scene
    was = (sc.frame_current, sc.frame_subframe)
    if args.get("frame") is not None:
        _go(_int(args, "frame", None, -1048574, 1048574))
    try:
        return _tried(args, shoot, commit)
    finally:
        if (sc.frame_current, sc.frame_subframe) != was:
            sc.frame_set(was[0], subframe=was[1])


def _tried(args, shoot, commit):
    p = Plan()
    p.notes, p.conflicts, p.also, resolve = [], [], {}, args.get("resolve") or {}
    if not isinstance(resolve, dict) or len(resolve) > 32:
        raise OpError("resolve is an object of conflict id: choice")
    ways = [k for k in ("undo", "redo") if args.get(k)]
    p.way = ways[0] if ways else "change"
    p.meaning = p.world = p.old = None
    if ways:
        if len(ways) > 1 or set(args) - {"undo", "redo", "resolve", "plan", "camera", "frame"}:
            raise OpError("undo and redo each go alone, with the id of the edit")
        p.id = _ident(args[p.way], p.way)
        if _of_picture(p.id):
            return _picture_tried(p, args, resolve, shoot, commit)
        if _of_copy(p.id):
            return _copy_tried(p, args, resolve, shoot, commit)
        _take_back(p, resolve)
    else:
        p.id = _ident(args.get("id"), "an edit")
        if args.get("picture") is not None:
            return _picture_tried(p, args, resolve, shoot, commit)
        if _of_picture(p.id, "in"):
            raise OpError(f"{p.id} corrects only the picture. Give picture for another version of it, or an edit of the scene an id of its own")
        if _about_copy(args.get("target")) or not args.get("target") and _of_copy(p.id, "in"):
            return _copy_tried(p, args, resolve, shoot, commit)
        _new_rows(p, args, resolve)
    spot = p.spot
    if spot is None:  # it has to be asked which point is meant
        p.rows, p.digest, p.stored, p.screen, p.copy = [], digest(p.conflicts, args.get("resolve")), None, None, None
        return p
    if p.rows:
        _editable(spot, p.conflicts, resolve)
        _animated(spot, p.rows)
    known = {c["id"] for c in p.conflicts} | {"shared", "handle", "where", "surface"} | {k for k in resolve if k.startswith(("keep:", "value:"))}
    if set(resolve) - known:
        raise OpError(f"resolve answers {', '.join(sorted(set(resolve) - known))}, which was not asked")
    p.keep = _kept(args)
    cam = _camera(args) if args.get("camera") else bpy.context.scene.camera
    p.copy = None
    p.parts = _state(p, args, cam)
    p.digest = digest(json.dumps({k: args.get(k) for k in sorted(FIELDS)}, sort_keys=True), p.parts)
    _measure(p, args, cam, resolve, shoot, commit)
    if not commit:  # what was measured is part of the promise: something further away can change it too
        p.parts["what happens to the finished surface"] = json.dumps({k: p.also.get(k) for k in ("surface", "copies", "other_objects")})
        p.digest = digest(p.digest, p.parts["what happens to the finished surface"])
    return p


def _unit():
    us = bpy.context.scene.unit_settings
    return json.dumps([us.system != "NONE", us.scale_length])  # what turns millimetres into Blender's own numbers


def _settings(q):
    """The settings of a modifier or a shape that can change what is seen."""
    out = []
    for r in q.bl_rna.properties:
        k = r.identifier
        if r.is_readonly or r.type == "COLLECTION" or k == "is_active" or k.startswith(("texspace", "use_auto_texspace", "show_")) and k not in ("show_viewport", "show_render"):
            continue
        v = getattr(q, k)
        out.append([k, v.name_full if isinstance(v, bpy.types.ID) else str(v) if r.type == "POINTER" and v is None else None if r.type == "POINTER" else sorted(v) if isinstance(v, set) else ops_rna._numbers(v) if getattr(r, "is_array", False) else v])
    if isinstance(q, bpy.types.NodesModifier) and q.node_group:
        for r in q.properties.inputs.bl_rna.properties:
            v = getattr(getattr(q.properties.inputs, r.identifier), "value", None) if r.type == "POINTER" and r.identifier != "rna_type" else None
            out.append([r.identifier, v.name_full if isinstance(v, bpy.types.ID) else ops_rna._numbers(v) if ops_rna._numbers(v) is not None else str(v)])
    return out


def _leans_on(o, but=None):
    """The modifiers and the thickness behind the surface that a plan was measured on."""
    out = {"the modifiers": digest(json.dumps([_settings(m) for m in o.modifiers if m != but], default=str))}
    if isinstance(o.data, bpy.types.Curve):
        out["the thickness and detail of the shape"] = digest(json.dumps(_settings(o.data), default=str))
    return out


def _state(p, args, cam):
    """What the plan depends on, piece by piece, so that a stale plan can say what is different."""
    spot, out = p.spot, {"how big a unit is": _unit()}
    if spot.obj is not None:
        out.update(_leans_on(spot.obj))
    if spot.pts is not None:
        out[f"the shape of {spot.obj.name if spot.obj else spot.pts.data.name}"] = digest(*Raw(spot).was, [[s.type, s.use_cyclic_u, s.order_u, s.use_endpoint_u] for s in spot.pts.data.splines] if spot.pts.kind == "curve" else 0, sorted(o.name_full for o in _users(spot.pts.data) if o != spot.obj))  # names last when the file is opened again
        out["which point it is"] = f"{spot.pts.address(spot.i)} {spot.side}"
    else:
        out[f"the settings of {spot.address}"] = digest(json.dumps([spot.get(0, r["field"]) for r in p.rows], default=str), spot.address)
    if p.world is not None:
        move = args["move"]
        out["where the object stands"] = digest(_carrier(spot), _place(spot) if _place(spot) is not None else 0)
        if move.get("axes_of"):
            out[f"how {move['axes_of']} is turned"] = digest(_matrix(_obj(move["axes_of"]))[:3, :3])
    if cam is not None and (args.get("camera") or (args.get("move") or {}).get("space") == "camera"):
        c = cam.data
        out["the camera"] = digest(cam.name, _matrix(cam), [c.type, c.lens, c.ortho_scale, c.shift_x, c.shift_y, c.sensor_width])
    note = _entries("notes").get(p.id)
    note = json.loads(note[1]["json"]) if note else None
    out[f"the edit {p.id}"] = json.dumps(note and [note["state"], note["rows"], len(note["plans"])])
    return out


def _new_rows(p, args, resolve):
    if not any(args.get(k) for k in ("move", "set", "add")):
        raise OpError("say what to change: move, set or add")
    old = _entries("notes").get(p.id)
    p.old = _load(old) if old else None
    p.sent = p.old["plans"] if p.old else []
    if p.old and p.old["state"] != "in":
        p.old = None  # taken out, so the id is free again
    if p.old:
        spot, ask = _again(p.old, f"edit {p.id}", resolve.get("where"))
        if ask:
            p.spot = None
            p.conflicts.append(ask)
            return
        if args.get("target"):
            other = _spot(args["target"])
            if other.address != spot.address:
                raise OpError(f"{p.id} is about {spot.address} already. Give an edit of something else an id of its own")
    else:
        spot = _spot(args.get("target"))
    p.spot = spot
    rows, p.asked = _value_rows(args, spot)
    step = None
    if args.get("move"):
        if spot.pts is not None and isinstance(args["move"], dict) and not args["move"].get("own_units") and not ("to" in args["move"] and args["move"].get("space") == "object"):
            step = _wish(args, spot)[0]  # says what is wrong with the request before anything is tried
            _find_bend(p, spot, step)
        step, p.world, p.meaning = _wish(args, spot)
        more, _policy, _near = _move_rows(args, spot, step, p.conflicts, resolve)
        rows += more
    elif "handles" in args or "neighbours" in args:
        raise OpError("handles and neighbours go with move")
    p.step = step
    for r in rows:
        r["before"] = spot.get(r["rel"], r["field"])
        r["after"] = _f32(np.array(r["before"], float) + r.pop("by")) if r["how"] == "move" else r.pop("to")
        r["base"] = r["before"]
    if p.old:
        _instead(p, rows, resolve)
    p.rows = rows


def _instead(p, rows, resolve):
    """The same id again is another version of the same edit: it counts from where things were before the first one."""
    spot = p.spot
    for q in p.old["rows"]:
        now = spot.get(q["rel"], q["field"])
        r = next((r for r in rows if (r["rel"], r["field"]) == (q["rel"], q["field"])), None)
        if q["how"] in ("move", "add"):
            start = q["before"] if now == q["after"] else _less(now, q["after"], q["before"])
        elif now != q["after"]:
            got = resolve.get(f"value:{q['field']}")
            if r is not None and got is None:
                p.conflicts.append({"id": f"value:{q['field']}", "say": f"{q['field']} was set to {_shown(now)} by hand since {p.id} made it {_shown(q['after'])}", "choices": ["keep", "take"]})
            if r is not None and got == "keep":
                rows.remove(r)
            if r is None or got != "take":
                continue
            start = q["before"]
        else:
            start = q["before"]
        if r is None:
            r = {"rel": q["rel"], "field": q["field"], "how": q["how"], "before": now, "after": start}
            rows.append(r)
        elif q["how"] in ("move", "add") and r["how"] == q["how"]:
            by = np.array(ops_rna._numbers(r["after"])) - np.array(ops_rna._numbers(r["before"]))
            if r["how"] == "move":
                by = np.array(p.step)
            new = np.array(ops_rna._numbers(start)) + by
            r["after"] = _like(new.tolist(), now)
        r["base"] = start
    p.notes.append(f"{p.id} is there already. This version replaces it and counts from how things were before it")


def _like(flat, v):
    """Numbers in the shape and precision of v."""
    if isinstance(v, bool) or isinstance(v, str):
        return v
    if isinstance(v, int):
        return round(flat[0])
    if isinstance(v, float):
        return float(np.float32(flat[0]))
    return [round(a) if isinstance(b, int) else float(np.float32(a)) for a, b in zip(flat, v)] if not (v and isinstance(v[0], list)) else \
        [[float(np.float32(x)) for x in flat[n * len(v[0]):(n + 1) * len(v[0])]] for n in range(len(v))]


def _less(now, after, before):
    a, b, c = (np.array(ops_rna._numbers(x), float) for x in (now, after, before))
    return _like((a - b + c).tolist(), now)


def _take_back(p, resolve):
    """Rows that take one edit out (or put it in again) and leave everything done since."""
    e = _entries("notes").get(p.id)
    if e is None:
        raise OpError(f"there is no edit {p.id!r} in this file. It has: {', '.join(_entries('notes')) or 'none'}")
    p.old = note = _load(e)
    p.rows, p.asked, p.step = [], {}, None
    if (note["state"] == "in") != (p.way == "undo"):
        raise OpError(f"{p.id} is {'in the scene' if note['state'] == 'in' else 'taken out'} already, so there is nothing to {p.way}")
    p.spot, ask = _again(note, f"edit {p.id}", resolve.get("where"))
    if ask:
        p.conflicts.append(ask)
        return
    a, b = ("after", "before") if p.way == "undo" else ("before", "after")
    clean = True
    for q in note["rows"]:
        now = p.spot.get(q["rel"], q["field"])
        if now is None:
            p.notes.append(f"a neighbour of the point was deleted by hand, so its {q['field']} stays gone")
            clean = False
            continue
        if now == q[a]:
            to = q[b]
        elif q["how"] in ("move", "add"):
            to = _less(now, q[a], q[b])
            clean = False
            p.notes.append(f"{q['field']} was changed since. That stays, and only this edit's own part is {'taken off' if p.way == 'undo' else 'added'}")
        else:
            clean = False
            p.notes.append(f"{q['field']} was set to {_shown(now)} since, and stays")
            continue
        if to != now:
            p.rows.append({"rel": q["rel"], "field": q["field"], "how": q["how"], "before": now, "after": to, "base": to})
    p.around = note.get("around", []) if clean else []
    p.notes = list(dict.fromkeys(p.notes))


# ---------------------------------------------------------------- the picture alone

class _Picture:
    """What a correction of the picture is about: the picture. Nothing in the scene."""
    pts = side = obj = place = None

    def __init__(self, sc, called):
        self.root = self.item = sc
        self.address, self.sub = called, ["picture"]


def _of_picture(ident, state=None):
    e = _entries("notes").get(ident)
    n = json.loads(e[1]["json"]) if e else {}
    return bool(n.get("picture")) and state in (None, n["state"])


LOOK = {"exposure": "Exposure", "saturation": "Saturation", "tint": "Tint", "softness": "Softness"}


def _picture_look(want):
    if not isinstance(want, dict) or set(want) - {*LOOK, "pixel", "radius_px", "radius_mm", "follow"}:
        raise OpError("picture takes exposure (stops), saturation, tint ([r, g, b]), softness (0 to 1), radius_px or radius_mm, pixel ([x, y], when there is no target) and follow")
    if not set(want) & {"exposure", "saturation", "tint"}:
        raise OpError("say what to correct in the picture: exposure, saturation or tint")
    look = {"Exposure": _num(want, "exposure", 0.0, -10, 10), "Saturation": _num(want, "saturation", 1.0, 0, 2), "Softness": _num(want, "softness", 0.5, 0, 1), "Tint": ops._vec(want, "tint", [1, 1, 1], 0, 4)}
    if "radius_px" in want and "radius_mm" in want:
        raise OpError("give radius_px or radius_mm, not both")
    return {k: float(np.float32(v)) if isinstance(v, (int, float)) else _f32(v) for k, v in look.items()}


def _middle(spot):
    """(The place a circle goes around, half the size of the thing or None): the middle of what is seen of an object, and not its origin, which is often at its foot."""
    o = spot.item
    if spot.pts is None and isinstance(o, bpy.types.Object) and not isinstance(spot, one_copy.Copy) and o.type in {"MESH", "CURVE", "SURFACE", "FONT", "META", "CURVES", "POINTCLOUD", "VOLUME", "GREASEPENCIL"}:
        box = np.array(o.evaluated_get(bpy.context.evaluated_depsgraph_get()).bound_box, float)
        low, high = box.min(axis=0), box.max(axis=0)
        if (high >= low).all() and np.isfinite(box).all() and np.abs(box).max() < 1e9 and (high - low).max() > 0:
            m = _matrix(o)
            return m[:3, :3] @ ((low + high) / 2) + m[:3, 3], float(np.linalg.norm(m[:3, :3] @ np.diag((high - low) / 2), axis=0).max())
    return np.array(_place(spot), float), None


def _track(args, want, given):
    """frame -> (middle of the circle, radius), both as parts of the picture, and the frames where the target is out of sight."""
    sc, r = bpy.context.scene, bpy.context.scene.render
    k = r.resolution_percentage / 100
    w, h, now = r.resolution_x * k, r.resolution_y * k, sc.frame_current
    if not args.get("target"):
        if "pixel" not in want:
            raise OpError("say where: target (a point or an object to follow) or pixel in picture")
        if "radius_mm" in want or want.get("follow"):
            raise OpError("radius_mm and follow need a target in the scene")
        x, y = ops._vec(want, "pixel", None, 0, 65536, 2)
        if x > w or y > h:
            raise OpError(f"pixel is outside the picture, which is {w:g} by {h:g}")
        return {now: ((x / w, 1 - y / h), _num(want, "radius_px", 40, 0.5, 65536) / w)}, {}, None
    if "pixel" in want:
        raise OpError("give a target or a pixel, not both")
    spot = _spot(args["target"])
    if spot.place is None:
        raise OpError(f"{spot.address} has no place in the picture. Give a point or an object")
    us = sc.unit_settings
    real = _num(want, "radius_mm", None, 1e-6, 1e9) / 1000 / (us.scale_length if us.system != "NONE" else 1.0) if "radius_mm" in want else None

    def look():
        cam = given if args.get("camera") else sc.camera  # a shot can cut from one camera to another
        if cam is None or cam.type != "CAMERA":
            raise OpError(f"no camera looks at the scene in frame {sc.frame_current}")
        spot.refresh()
        at = _middle(spot)[0]
        x, y, z = _project(cam, at)
        if z < cam.data.clip_start:
            return x, y, 0.0, 1.0, None
        right = np.array(cam.evaluated_get(bpy.context.evaluated_depsgraph_get()).matrix_world.normalized(), float)[:3, 0]
        per = math.hypot(*(a - b for a, b in zip(_project(cam, at + right * 0.01 * max(z, 1e-6))[:2], (x, y)))) / (0.01 * max(z, 1e-6))  # pixels for one unit at this depth
        hid = _hidden(cam, at, spot.obj or spot.item, isinstance(spot, one_copy.Copy))
        if spot.pts is None and hid == getattr(spot.item, "name", None):
            hid = None  # its middle is inside it, and its own front is what is seen
        return x, y, z, per, hid
    x, y, z, per, hid = look()
    if z <= 0:
        raise OpError(f"{spot.address} is behind {given.name} or right at it in this frame, so it can't be seen. Give a frame where it is seen")
    if real is None:
        size = _middle(spot)[1] if "radius_px" not in want else None
        real = 1.4 * size if size else _num(want, "radius_px", 40, 0.5, 65536) / per  # around all of an object, with room for the soft edge
    away = {}

    def row(f, x, y, z, per, hid):
        if hid:
            away[f] = hid
        elif z <= 0 or not (0 <= x <= w and 0 <= y <= h):
            away[f] = "outside the picture"
        return ((x / w, 1 - y / h), min(real * per / w, 4.0)) if z > 0 else ((-9.0, -9.0), 1e-6)
    out = {now: row(now, x, y, z, per, hid)}
    if want.get("follow", True):
        frames = range(sc.frame_start, sc.frame_end + 1)
        if frames and list(frames) != [now]:
            _go(frames[0] if frames[0] != now else frames[-1])
        if len(frames) > 3000:
            raise OpError(f"the shot has {len(frames)} frames, and 3000 is the most to follow. Set the frame range of the shot, or follow false")
        for f in frames:
            if f != now:
                if f != sc.frame_current:
                    sc.frame_set(f)
                out[f] = row(f, *look())
        sc.frame_set(now)
    return {f: (tuple(float(np.float32(v)) for v in c), float(np.float32(q))) for f, (c, q) in out.items()}, away, spot


def _slipped(note):
    """What to say when the thing a correction follows is not where its circle is any more, in this frame."""
    sc = note["scene"]
    keys = {int(f): v for f, v in note["picture"]["track"].items()}
    about, f = note["picture"].get("about"), sc.frame_current
    if about is None or sc != bpy.context.scene or len(keys) > 1 and f not in keys:
        return None
    if len(keys) == 1 and note["asked"]["picture"].get("follow", True) is False and f not in keys:
        return None
    if note.get("could"):
        return _which(note, "this")["say"]
    if _gone(note["root"]):
        return "what it follows was deleted, and the circle stays where it was"
    try:
        spot, ask = _again({**{k: v for k, v in note.items() if k != "picture"}, **about}, note["id"])
        cam = _camera({k: v for k, v in note["asked"].items() if k == "camera"})
        if ask or spot.place is None:
            return "it is not sure any more what it follows. Give exact_plan the same picture with the target again"
        x, y, _z = _project(cam, _middle(spot)[0])
    except OpError as e:
        return f"what it follows can't be found, and the circle stays where it was: {e}"
    r = sc.render
    w, h = r.resolution_x * r.resolution_percentage / 100, r.resolution_y * r.resolution_percentage / 100
    at = keys.get(f) or next(iter(keys.values()))
    off = math.hypot(x - at[0] * w, y - (1 - at[1]) * h)
    return f"what it follows is {off:.1f} pixels from the middle of the circle in frame {f}, because it, the camera or the picture's shape changed since. Give exact_plan the same picture again to follow it" if off > 0.5 and at[0] > -8 else None


def _spans(frames):
    out = []
    for f in sorted(frames):
        if out and out[-1][1] == f - 1:
            out[-1][1] = f
        else:
            out.append([f, f])
    return ", ".join(f"{a}-{b}" if b > a else str(a) for a, b in out[:8]) + (" and more" if len(out) > 8 else "")


def _under(cam, at, wide):
    """What is seen inside a circle of the picture, by a few lines of sight."""
    r = bpy.context.scene.render
    k = r.resolution_percentage / 100
    w, h, names = r.resolution_x * k, r.resolution_y * k, {}
    for n in range(64):
        far, turn = wide * w * math.sqrt((n + .5) / 64), n * 2.399963
        x, y = at[0] * w + far * math.cos(turn), (1 - at[1]) * h + far * math.sin(turn)
        if 0 <= x < w and 0 <= y < h:
            hit = _hit(*_ray(cam, x, y))
            name = hit["object"].name if hit else "the background"
            names[name] = names.get(name, 0) + 1
    return [q for q, _n in sorted(names.items(), key=lambda q: -q[1])]


def _picture_tried(p, args, resolve, shoot, commit):
    e = _entries("notes").get(p.id)
    note = _load(e) if e else None
    sc = bpy.context.scene
    p.sent, p.old, p.copy, p.rows, p.around_new, p.others_were = note["plans"] if note else [], note, None, [], [], {}
    p.stored = p.screen = p.step = None
    if p.way == "change":
        extra = set(args) & {"move", "set", "add", "handles", "neighbours", "tolerance_mm", "keep"}
        if extra:
            raise OpError(f"picture corrects only the picture, and {', '.join(sorted(extra))} is about the scene. Make two edits, each with its own id")
        if note and note["state"] == "in" and not note.get("picture"):
            raise OpError(f"{p.id} changes the scene already. Give a correction of the picture an id of its own")
        if note and note["state"] != "in":
            note = p.old = None
    elif (note["state"] == "in") != (p.way == "undo"):
        raise OpError(f"{p.id} is {'in the scene' if note['state'] == 'in' else 'taken out'} already, so there is nothing to {p.way}")
    if set(resolve) - {"by_hand"}:
        raise OpError(f"resolve answers {', '.join(sorted(set(resolve) - {'by_hand'}))}, which was not asked")
    where, cam = note["scene"] if note else sc, None
    if where != sc:
        raise OpError(f"{p.id} is in the scene {where.name}. Open that scene first")
    node = picture_fix.node_of(sc, p.id)
    held = picture_fix.values(node) if node else None
    away, spot, new, track = {}, None, None, None
    if p.way == "change":
        want = args["picture"]
        new = _picture_look(want)
        cam = _camera(args)
        if args.get("camera") and cam != sc.camera and not shoot:
            p.notes.append(f"the circle fits pictures from {cam.name}, and {sc.camera.name if sc.camera else 'no camera'} is the camera of the scene now")
        track, away, spot = _track(args, want, cam)
    elif p.way == "redo":
        new, track = note["picture"]["look"], _kept_track(note)
    kept = _kept_track(note) if note else None
    there = picture_fix.path(node, kept) if node is not None and note else None
    touched = []
    if there is not None:
        touched = [k for k, v in note["picture"]["look"].items() if (_f32(held[k]) != _f32(v) if isinstance(v, list) else np.float32(held[k]) != np.float32(v))]
        if any(abs(a - b) > 1e-5 for f in kept for a, b in zip((*there[f][0], there[f][1]), (*kept[f][0], kept[f][1]))):
            touched.append("circle")
        if node.mute:
            touched.append("on and off switch")
    if touched:
        if resolve.get("by_hand") is None:
            p.conflicts.append({"id": "by_hand", "say": f"the {', '.join(touched)} of {node.name} {'was' if len(touched) == 1 else 'were'} changed by hand since. {'remove takes the whole correction out' if p.way == 'undo' else 'replace sets them to this version'}",
                                "choices": ["remove" if p.way == "undo" else "replace"]})
        elif resolve["by_hand"] != ("remove" if p.way == "undo" else "replace"):
            raise OpError(f"by_hand: the only answer is {'remove' if p.way == 'undo' else 'replace'}. Otherwise leave it as it is")
    called = (f"the picture around {spot.address}" if spot else f"the picture at pixel {args['picture'].get('pixel')}") if p.way == "change" else note["called"]
    p.spot = _Picture(sc, called)
    names = {v: k for k, v in LOOK.items()}
    old = {**{"Exposure": 0.0, "Saturation": 1.0, "Tint": [1.0, 1.0, 1.0]}, **{k: v for k, v in (held or {}).items() if k in ("Exposure", "Saturation", "Tint")}}
    target = new or {"Exposure": 0.0, "Saturation": 1.0, "Tint": [1.0, 1.0, 1.0]}
    p.rows = [{"rel": 0, "field": names[k], "how": "picture", "before": old[k], "after": target[k]} for k in old if old[k] != target[k]]
    now = sc.frame_current
    same = node is not None and note and new == note["picture"]["look"] and _still(track) == _still(kept) and not touched
    p.empty = p.way == "change" and bool(same)
    p.meaning = "corrects only the picture. Nothing in the scene is moved or changed"
    if picture_fix.copies(sc, p.id) > 1:
        p.notes.append("its node was duplicated by hand in the compositor. The duplicate is left alone, and still corrects the picture")
    if p.way == "undo" and node is None:
        p.notes.append("its node was deleted from the compositor already, so the picture stays as it is")
    r = sc.render
    if track:
        (x, y), wide = track.get(now) or track[min(track)]
        w, h = r.resolution_x * r.resolution_percentage / 100, r.resolution_y * r.resolution_percentage / 100
        yy, xx = np.mgrid[:int(h), :int(w)]
        inside = int((((xx + .5 - x * w) ** 2 + (yy + .5 - y * h) ** 2) < (wide * w) ** 2).sum())
        p.also["picture"] = {"circle_at": [round(x * w, 1), round((1 - y) * h, 1)], "radius_px": round(wide * w, 1), "in_a_picture_of": [int(w), int(h)], "pixels": inside, "outside": "pixels more than one pixel outside the circle keep their value"}
        moving = len(track) > 1 and any(v != track[min(track)] for v in track.values())
        p.also["picture"]["follows"] = f"the target in frames {min(track)}-{max(track)}" if moving else "stays in one place"
        wides = [q * w for c, q in track.values() if c[0] > -8]
        if wides and max(wides) - min(wides) > 0.5:
            p.also["picture"]["follows"] += f", and grows with it: the radius goes from {min(wides):.1f} to {max(wides):.1f} pixels"
        if cam:
            seen_there = _under(cam, (x, y), wide)
            p.also["picture"]["shows"] = seen_there[:12]
            if len(seen_there) > 1:
                p.notes.append(f"everything inside the circle is corrected, also {', '.join(seen_there[1:6])}. A smaller radius touches less")
        if inside == 0:
            p.notes.append("the circle is outside the picture in this frame")
        others = [s.name for s in bpy.data.scenes if s != sc and sc.compositing_node_group is not None and s.compositing_node_group == sc.compositing_node_group]
        if others:
            p.notes.append(f"{', '.join(others[:5])} {'uses' if len(others) == 1 else 'use'} the same compositor, so this is seen there too")
        if not r.use_compositing:
            p.notes.append("the compositor is switched off for renders, so this will not be seen until use_compositing is on")
    for why in sorted(set(away.values())):
        p.notes.append(f"the target is {'outside the picture' if why == 'outside the picture' else 'hidden by ' + why} in frames {_spans(f for f, v in away.items() if v == why)}" + ("" if why == "outside the picture" else ", and what hides it is corrected there"))
    p.parts = {"how big a unit is": _unit(), "the compositor": json.dumps(picture_fix.shape(sc)), "where the target is in the picture": digest(json.dumps(sorted(track.items()) if track else 0)),
               "the picture's size": [r.resolution_x, r.resolution_y, r.resolution_percentage], "the sliders of this correction": json.dumps([{k: held[k] for k in LOOK.values()}, sorted(there.items()), node.mute] if there is not None else None), f"the edit {p.id}": json.dumps(note and [note["state"], note["picture"]["look"], len(note["plans"])])}
    p.digest = digest(json.dumps({k: args.get(k) for k in sorted(FIELDS)}, sort_keys=True), p.parts)
    if p.way != "undo" and r.use_border and r.use_crop_to_border:
        raise OpError("the render is cropped to a border, and a circle would land in another place. Switch use_crop_to_border off first")
    if p.empty or p.conflicts and not shoot or not (shoot or commit):
        return p
    before = picture_fix.shape(sc)
    if commit and not p.conflicts:
        if node is not None:
            picture_fix.take(sc, node)
        if p.way != "undo":
            picture_fix.put(sc, p.id, new, track)
    elif shoot:
        off = node.mute if node is not None else None
        made = None
        try:
            if node is not None:
                node.mute = True
            made = picture_fix.put(sc, p.id, new, track)
            shoot()
        finally:
            if made is not None:
                picture_fix.take(sc, made)
            if node is not None:
                node.mute = off
            if picture_fix.shape(sc) != before:
                raise OpError("the compositor could not be put back exactly after a try. Go back to a checkpoint and report this")
    p.about, p.root = (note["picture"].get("about"), note["root"]) if p.way != "change" else (None, None)
    if spot is not None:
        p.root = spot.obj if spot.pts is not None and spot.obj else spot.root
        p.about = {"sub": spot.sub, "side": spot.side, "sig": spot.pts.sign(spot.i) if spot.pts is not None else None, "called": spot.address,
                   **({"copy": {"place": spot.sub[1:], "landed": spot.sub[1:], "who": spot.who, "follow": 0.0}} if isinstance(spot, one_copy.Copy) else {})}
    p.picture = {"about": p.about, "look": new or note["picture"]["look"], "track": {str(f): [*c, q] for f, (c, q) in track.items()} if track else note["picture"]["track"]}
    p.picture["track"] = {str(f): [*c, q] for f, (c, q) in _still({int(f): (tuple(v[:2]), v[2]) for f, v in p.picture["track"].items()}).items()}
    return p


def _kept_track(note):
    return {int(f): (tuple(v[:2]), v[2]) for f, v in note["picture"]["track"].items()}


def _still(track):
    """A circle that never moves is one row."""
    first = min(track)
    return {first: track[first]} if all(v == track[first] for v in track.values()) else track


def _picture_record(p, args, plan):
    note = p.old
    if p.way == "change":
        note = {"rows": [], "meaning": p.meaning, "asked": {k: v for k, v in args.items() if k not in ("plan", "resolve")}, "called": p.spot.address, "side": None, "sub": ["picture"], "id": p.id,
                "root": p.root if p.root is not None else bpy.context.scene, "scene": note["scene"] if note else None, "was": None, "around": [], "plans": p.sent}
    note["state"] = "out" if p.way == "undo" else "in"
    note["picture"] = p.picture
    note["plans"] = [*note["plans"], plan][-40:]
    _save("notes", p.id, note)


def keep_corrections(change):
    """Run something that builds the compositor anew, and hang the corrections of the picture back at its end."""
    sc = bpy.context.scene
    held = []
    for k, e in _entries("notes").items():
        n = _load(e)
        node = picture_fix.node_of(sc, k) if n.get("picture") and n["state"] == "in" and n["scene"] == sc else None
        if node is not None and node.id_data == sc.compositing_node_group:
            look = picture_fix.values(node)
            held.append((k, {q: look[q] for q in LOOK.values()}, picture_fix.path(node, _kept_track(n)), node.mute))
    res = change()
    for k, look, track, off in held:
        if picture_fix.node_of(sc, k) is None:
            picture_fix.put(sc, k, look, track).mute = off
    if held:
        res["kept"] = [f"the picture correction {q[0]}" for q in held]
    return res


# ---------------------------------------------------------------- one copy of a scatter

def _of_copy(ident, state=None):
    e = _entries("notes").get(ident)
    n = json.loads(e[1]["json"]) if e else {}
    return bool(n.get("copy")) and state in (None, n["state"])


def _about_copy(target):
    if isinstance(target, str) and target.startswith("mark:"):
        e = _entries("marks").get(target[5:])
        return bool(e and json.loads(e[1]["json"]).get("copy"))
    return one_copy.read(target) is not None


def _copy_wish(args):
    """What set asks of a copy, as the sliders of its modifier."""
    want, out = args.get("set") or {}, {}
    if args.get("add"):
        raise OpError("a copy takes move, and set with turn, size or hide. add is for settings")
    if "handles" in args or "neighbours" in args:
        raise OpError("handles and neighbours are for points of bezier curves")
    if not isinstance(want, dict) or set(want) - {"turn", "size", "hide"}:
        raise OpError("a copy has no settings of its own. set takes turn ([x, y, z] in degrees about its own axes), size (a factor, or one for each axis) and hide (true)")
    if "turn" in want:
        out["Turn"] = [math.radians(v) for v in ops._vec(want, "turn", None, -36000, 36000)]
    if "size" in want:
        out["Size"] = [_num(want, "size", None, 1e-6, 1e6)] * 3 if isinstance(want["size"], (int, float)) and not isinstance(want["size"], bool) else ops._vec(want, "size", None, 1e-6, 1e6)
    if "hide" in want:
        if not isinstance(want["hide"], bool):
            raise OpError("hide is true or false")
        out["Hide"] = want["hide"]
    if not out and not args.get("move"):
        raise OpError("say what to change: move, or set with turn, size or hide")
    return out


def _same_values(a, b):
    return all(a[k] == b[k] if k == "Hide" else np.array_equal(np.array(a[k], np.float32), np.array(b[k], np.float32)) for k in b)


def _copy_tried(p, args, resolve, shoot, commit):
    """The same steps as for a point: try it on the modifier, measure every copy, and take the modifier away again."""
    e = _entries("notes").get(p.id)
    note = _load(e) if e else None
    p.sent, p.old, p.copy, p.rows, p.asked, p.around_new, p.others_were = note["plans"] if note else [], note, None, [], {}, [], {}
    p.stored = p.screen = p.step = p.stands = None
    wish = _copy_wish(args) if p.way == "change" else {}
    if p.way != "change" and (note["state"] == "in") != (p.way == "undo"):
        raise OpError(f"{p.id} is {'in the scene' if note['state'] == 'in' else 'taken out'} already, so there is nothing to {p.way}")
    if p.way == "change" and note and note["state"] != "in":
        note = p.old = None
    ask = _which(note, f"edit {p.id}", resolve.get("where")) if note is not None else None
    if ask:
        raise OpError(f"{ask['say']}: give resolve where {' or '.join(ask['choices'])}")
    if note is not None and _gone(note["root"]):
        raise OpError(f"edit {p.id}: {note['called']} was deleted, so there is nothing left to change")
    asked = _spot(args["target"]) if args.get("target") else None
    o = note["root"] if note else asked.obj
    if asked is not None and note and asked.obj != o:
        raise OpError(f"{p.id} is about {note['called']} already. Give an edit of something else an id of its own")
    for idb in (o, o.data):
        if idb is not None and idb.library is not None:
            raise OpError(f"{idb.name} is linked from another file, so a change here would be lost. Change it there, or make a library override of it first")
    if o.mode != "OBJECT":
        raise OpError(f"{o.name} is in {o.mode.replace('_', ' ').title()} mode. Leave it first")
    if set(resolve) - {"by_hand", "where"} - {k for k in resolve if k.startswith("keep:")}:
        raise OpError(f"resolve answers {', '.join(sorted(set(resolve) - {'by_hand'}))}, which was not asked")
    cam, kept = _camera(args) if args.get("camera") else bpy.context.scene.camera, _kept(args)
    mod = one_copy.modifier(o, note["copy"]["place"]) if note else None
    held = one_copy.held(mod) if mod else None
    ours = note["copy"]["values"] if note else None
    if p.way == "undo" and mod is None:
        p.notes.append("its modifier was deleted by hand already, so the scene stays as it is")
    if held is not None and not _same_values(held, ours):
        if p.way == "undo":
            p.notes.append("the sliders of this edit were changed by hand since. That stays, and only this edit's own part is taken off")
        elif resolve.get("by_hand") not in (None, "replace"):
            raise OpError("by_hand: the only answer is replace. Otherwise change the sliders of its modifier")
        elif resolve.get("by_hand") is None:
            p.conflicts.append({"id": "by_hand", "say": f"the sliders of {mod.name} were changed by hand since. replace sets them to this version", "choices": ["replace"]})
    start = one_copy.rows(o)
    if note is None:
        for k, e in _entries("notes").items():
            n = _load(e)
            if n.get("copy") and n["state"] == "in" and n["root"] == o and n["copy"]["landed"] and one_copy.at(o, n["copy"]["landed"], start, n["copy"].get("who"), n["copy"].get("follow", 0.0)) == asked.k:
                raise OpError(f"{k} is about this copy already. Use that id for another version of it")
    had, done, first, stood = mod is not None, False, None, one_copy.stand(mod) if mod else None
    try:
        if p.way == "undo":
            place, first = note["copy"]["place"], start
            if asked is None and mod is None:
                p.spot, p.rows = _CopyGone(o, place), []
                new = None
            else:
                new = {k: one_copy.NEUTRAL[k] if _same_values({k: held[k]}, {k: ours[k]}) else _less(held[k], ours[k], one_copy.NEUTRAL[k]) if k == "Move" else held[k] for k in held}
                p.spot = _CopyGone(o, place)
        else:
            if mod is not None:  # another version counts from how things were before the first one
                one_copy.give(mod, **one_copy.NEUTRAL)
            first = one_copy.rows(o) if mod is not None else start
            place = note["copy"]["place"] if note else [float(v) for v in asked.row[12:15]]
            whose = (note["copy"].get("who"), note["copy"].get("follow", 0.0)) if note else (asked.who, 0.0)
            if asked is not None and note and one_copy.at(o, place, first, *whose) is None:  # it lost its copy, and is given one again
                p.notes.append(f"the copy it was about is not at its place any more. The edit is attached to the one at {asked.address.rpartition(':')[2]}")
                place, whose = [float(v) for v in asked.row[12:15]], (asked.who, 0.0)
            p.spot = one_copy.find(o, place, f"edit {p.id}" if note else args["target"], *whose)
            if asked is not None and note and asked.k != p.spot.k:
                raise OpError(f"{p.id} is about {note['called']} already. Give an edit of something else an id of its own")
            if p.way == "redo":
                new = ours
            else:
                new = {**one_copy.NEUTRAL, **wish}
                if args.get("move"):
                    p.step, p.world, p.meaning = _wish(args, p.spot)
                    new["Move"] = _f32(p.step)
            p.who, p.follow = p.spot.who, one_copy.follow(o, p.spot.k, first[0])
            place = [float(v) for v in p.spot.row[12:15]]  # where it stands now, when it slid a little since
            loose = _loose()
            if loose:
                p.notes.append(f"not looked at whether this copy moves during the shot, because {', '.join(loose[:3])} was changed by hand and not keyed, and going through the frames would lose that")
            else:
                moved, all_seen = one_copy.wanders(o, place, p.who, p.follow)
                if moved is not None:
                    raise OpError(f"this copy of {o.name} moves during the shot: in frame {moved} it is not where it is now, so the edit would jump. Something under or in the scatter is animated. Change the scatter's own points instead")
                if not all_seen:
                    p.notes.append("the scatter changes from frame to frame and is slow to work out, so only some frames were looked at. Check that the copy stays in its place in the others")
        p.asked = {k.lower(): v for k, v in (args.get("set") or {}).items()} if p.way == "change" else {}
        far = one_copy.reach(o, p.spot.k, first[0]) if p.way != "undo" else None
        stands = {"Place": place, "Reach": far, "Number": p.who, "Follow": p.follow} if p.way != "undo" else {}
        p.values = new

        def show(k, v):
            return [round(math.degrees(x), 5) for x in v] if k == "Turn" else v
        p.rows = [{"rel": 0, "field": {"Move": "move", "Turn": "turn", "Size": "size", "Hide": "hide"}[k], "how": "copy", "before": show(k, (held or one_copy.NEUTRAL)[k]), "after": show(k, new[k])}
                  for k in (new or {}) if new[k] != (held or one_copy.NEUTRAL)[k]]
        p.parts = {f"the scatter of {o.name}": digest(*start[:2], start[3]) if start else "none", "where the object stands": digest(_matrix(o)), **_leans_on(o, mod), "how big a unit is": _unit(),
                   "the sliders of this edit": json.dumps(held), f"the edit {p.id}": json.dumps(note and [note["state"], ours, len(note["plans"])]), "which copy it is": [round(float(v), 9) for v in place]}
        move = args.get("move") or {}
        if move.get("axes_of"):
            p.parts[f"how {move['axes_of']} is turned"] = digest(_matrix(_obj(move["axes_of"]))[:3, :3])
        if cam is not None and (args.get("camera") or move.get("space") == "camera"):
            p.parts["the camera"] = digest(cam.name, _matrix(cam), [cam.data.type, cam.data.lens, cam.data.ortho_scale])
        p.digest = digest(json.dumps({k: args.get(k) for k in sorted(FIELDS)}, sort_keys=True), p.parts)
        p.empty = not p.rows and (stood is None or p.way == "undo" or (stood["Place"], stood["Number"]) == (place, p.who))
        if p.way == "change" and args.get("move"):
            row = {"how": "move", "field": "location", "before": p.spot.get(0, "location"), "after": _f32(np.array(p.spot.get(0, "location")) + np.array(new["Move"]))}
            rows, p.rows = p.rows, [row]
            try:
                _lost(p, args)
            finally:
                p.rows, p.empty = rows, not rows and (stood is None or (stood["Place"], stood["Number"]) == (place, p.who))
        if p.way != "undo" and not new["Hide"]:
            p.screen = _screen(p.spot, p.world if p.world is not None else np.zeros(3), cam)
        if p.empty or p.conflicts and not shoot:
            return p
        was = {k: _kept_now(q) for k, q in kept.items()}
        k = getattr(p.spot, "k", None)
        if mod is None:
            mod = one_copy.add(o, p.id, stands or {"Place": place, "Reach": note["copy"]["reach"], "Number": note["copy"].get("who", 0), "Follow": note["copy"].get("follow", 0.0)})
        one_copy.give(mod, **stands, **new)
        now = one_copy.rows(o)
        _copy_compare(p, o, first, now, k, new)
        for name, q in kept.items():
            if _kept_now(q) != was[name] and resolve.get(f"keep:{name}") != "allow":
                p.conflicts.append({"id": f"keep:{name}", "say": f"{name} would change too, and you asked to keep it", "choices": ["allow"]})
        if shoot:
            shoot()
        done = commit and not p.conflicts
        if done:
            p.landed = None if new["Hide"] or k is None else [float(v) for v in now[0][k, 12:15]]
            p.first_place = [float(v) for v in place]
            p.stands = {"place": p.first_place, "reach": far, "who": p.who, "follow": p.follow} if stands else None
            if p.way == "undo" and _same_values(new, one_copy.NEUTRAL):
                one_copy.drop(mod)
        return p
    finally:
        if not done:
            left = mod if had else next((m for m in o.modifiers if m == mod), None) if mod else None
            if had:
                if not _same_values(one_copy.held(mod), held) or one_copy.stand(mod) != stood:
                    one_copy.give(mod, **stood, **held)
            elif left is not None:
                one_copy.drop(left)
            back = one_copy.rows(o)
            if (back is None) != (start is None) or start is not None and any(a.tobytes() != b.tobytes() for a, b in zip(start[:2], back[:2])):
                raise OpError(f"the copies of {o.name} could not be put back exactly after a try. Go back to a checkpoint and report this")


class _CopyGone:
    """The thing an undo is about: its copy may be hidden, or the scatter may be another one by now."""
    pts = side = None
    place = None

    def __init__(self, o, place):
        self.obj = self.root = self.item = o
        self.address, self.sub = one_copy.address(o, place), ["one copy", *map(float, place)]


def _copy_compare(p, o, first, now, k, new):
    """Every copy before and after. Only the one that was asked for may differ."""
    if p.way == "undo":
        if first is not None and now is not None and len(first[0]) == len(now[0]):
            hit = (first[0] != now[0]).any(axis=1)
            p.also["copies"] = {"changed": int(hit.sum()), "of": len(now[0])}
            if not hit.any():
                p.notes.append("nothing in the picture changes: the scatter was changed since, and this edit had no copy left to act on")
        elif now is not None:
            p.also["copies"] = {"back": len(now[0]) - (len(first[0]) if first else 0), "of": len(now[0])}
        return
    a, b = first[0], now[0] if now is not None else np.empty((0, 16), np.float32)
    rest = np.delete(a, k, 0)
    others = b if new["Hide"] else np.delete(b, k, 0) if len(b) == len(a) else None
    if others is None or len(rest) != len(others) or rest.tobytes() != others.tobytes():
        raise OpError("other copies would change too, so nothing was changed. A modifier behind the scatter works on the copies together: put it before the scatter, or change the scatter itself")
    p.also["copies"] = {"changed": 1, "of": len(a)}
    if p.world is not None and not new["Hide"]:
        m = _matrix(o)[:3, :3]
        got = m @ (b[k, 12:15].astype(float) - a[k, 12:15].astype(float))
        if np.linalg.norm(got - p.world) > max(1e-6, 0.02 * np.linalg.norm(p.world)):
            p.notes.append(f"in the world the copy moves {_short(float(np.linalg.norm(got)) * 1000)} mm, not {_short(float(np.linalg.norm(p.world)) * 1000)} mm")


def _copy_record(p, args, plan):
    spot, note = p.spot, p.old
    if p.way == "change":
        note = {"state": "in", "rows": [], "meaning": p.meaning or ", ".join(f"{k} {_shown(v)}" for k, v in p.asked.items()), "asked": {k: v for k, v in args.items() if k not in ("plan", "resolve")},
                "called": spot.address, "side": None, "sub": spot.sub, "root": spot.obj, "scene": note["scene"] if note else None, "was": None, "around": [],
                "copy": {"values": p.values}, "plans": p.sent}
    if p.stands:
        note["copy"].update(p.stands)
    before = [p.first_place] if p.way != "undo" else []
    before += [p.old["copy"]["landed"]] if p.old and p.old["copy"].get("landed") else []
    note["state"] = "out" if p.way == "undo" else "in"
    note["plans"] = [*note["plans"], plan][-40:]
    note["copy"]["landed"] = p.landed if p.way != "undo" else note["copy"].get("landed")
    after = note["copy"]["place"] if p.way == "undo" else p.landed
    _save("notes", p.id, note)
    for k, e in _entries("marks").items():  # a mark on this copy goes along with it
        n = _load(e)
        if n.get("copy") and n["root"] == spot.obj and after and any(np.array_equal(np.array(n["copy"]["place"], np.float32), np.array(b, np.float32)) for b in before):
            n["copy"]["place"] = after
            _save("marks", k, n)


def _kept(args):
    want = args.get("keep") or []
    if not isinstance(want, list) or len(want) > 64 or not all(isinstance(w, str) for w in want):
        raise OpError("keep is a list of up to 64 object names, addresses or mark:<name>")
    out = {}
    for w in want:
        if "/" not in w and not w.startswith("mark:"):
            out[w] = _obj(w)
        else:
            out[w] = _spot(w)
    return out


def _kept_now(q):
    if isinstance(q, bpy.types.Object):
        return _print_of(q)
    if isinstance(q, one_copy.Copy):
        got = one_copy.rows(q.obj)
        k = one_copy.at(q.obj, q.sub[1:], got) if got else None
        return digest(got[0][k]) if k is not None else "gone"
    q.refresh()
    if q.pts is None:
        return digest(json.dumps({x.identifier: ops_rna._value(q.item, x, ops_rna._exact) for x in ops_rna._props(q.item)}, default=str))
    names = ["co", "handle_left", "handle_right", "handle_left_type", "handle_right_type", "radius", "tilt"]
    return digest(json.dumps([q.get(0, n) for n in names if hasattr(q.item, n)] + [q.get(0, q.place)]))


def _measure(p, args, cam, resolve, shoot, commit):
    """Make the change, look at what it did, and put it back unless it is meant to stay."""
    spot = p.spot
    p.stored, p.screen = None, _screen(spot, p.world if p.world is not None else np.zeros(3), cam) if spot.place else None
    p.empty, p.around_new = all(r["before"] == r["after"] for r in p.rows), []
    p.others_were = _others(p) if commit else {}
    own = resolve.get("shared") == "own" and spot.pts is not None and len(_users(spot.pts.data)) > 1 and p.rows
    _lost(p, args)
    if p.empty or p.conflicts and not shoot:
        return
    if own:  # the copy is made for the try too, so the others are never touched
        first = spot.pts.data
        p.copy = first.copy()
        spot.obj.data = p.copy
        spot.pts = points.Points(p.copy)
        spot.root = p.copy
    raw, around, pose = Raw(spot), _around(spot), _pose_of(spot.item) if spot.place == "location" else None
    surface, copies, kept = _surface(spot.obj), _copies(spot.obj), {k: _kept_now(q) for k, q in p.keep.items()}
    hands = points.handles(spot.pts.data) if spot.pts is not None and spot.pts.kind == "curve" else None
    start = spot.pts.co.copy() if spot.pts is not None else None
    world_was = _place(spot)
    done = False
    try:
        _write(spot, p.rows)
        if p.way != "change":
            _put_handles_back(p)
        touched = _touched(spot)
        if pose:
            _respect_locks(spot.item, pose)
        for r in p.rows:
            got = spot.get(r["rel"], r["field"])
            if got != r["after"] and not _near(got, r["after"]):
                raise OpError(f"{r['field']} of {spot.address} stays {_shown(got)} when it is set to {_shown(r['after'])}. Something in Blender holds it, so nothing was changed")
            r["after"] = got
        if start is not None:
            moved = [i for i in np.nonzero((start != spot.pts.co).any(axis=1))[0].tolist() if i != spot.i]
            if moved:
                raise OpError(f"other points moved too ({', '.join(spot.pts.address(i) for i in moved[:6])}), so nothing was changed")
        p.around_new = [[rel, h, v, spot.get(rel, h)] for (rel, h), v in around.items() if spot.get(rel, h) != v and not any((r["rel"], r["field"]) == (rel, h) for r in p.rows)]
        if hands is not None:
            again = points.recalculated(hands, points.handles(spot.pts.data))
            fixed = {spot.pts.step(spot.i, r["rel"] * spot.way) if r["rel"] else spot.i for r in p.rows if r["field"] in ("handle_left", "handle_right")}
            again = [i for i in again if i not in fixed or p.around_new and i != spot.i]
            if again:
                p.also["handles_placed_again"] = [spot.pts.address(i) for i in again[:12]]
                if args.get("neighbours") == "refuse" and [i for i in again if i != spot.i]:
                    raise OpError(f"this would bend the curve at {', '.join(spot.pts.address(i) for i in again if i != spot.i)} too, because their handles are automatic. "
                                  "neighbours pin turns those handles into fixed ones first; neighbours show lets them move")
        _compare(p, spot, surface, copies, world_was, resolve)
        for k, q in p.keep.items():
            if _kept_now(q) != kept[k]:
                got = resolve.get(f"keep:{k}")
                if got is None:
                    p.conflicts.append({"id": f"keep:{k}", "say": f"{k} would change too, and you asked to keep it", "choices": ["allow"]})
                elif got != "allow":
                    raise OpError(f"keep:{k}: the only answer is allow. Otherwise make a smaller edit")
        others = sorted(n for n in touched if n in bpy.data.objects and bpy.data.objects[n] != (spot.obj or spot.item))
        after = {n: _print_of(bpy.data.objects[n]) for n in others[:WATCHED]}
        if shoot:
            shoot()
        done = commit and not p.conflicts
        if done and p.way == "change" and own:
            p.first = first
    finally:
        if not done:
            raw.give(spot, p.rows)
            spot.refresh()  # a try must not be what is remembered about the point
            if own:
                spot.obj.data = first
                bpy.data.batch_remove([p.copy])
                p.copy = None
                spot.pts = points.Points(first)
                spot.root = first
                bpy.context.view_layer.update()
    if not done:
        changed = [n for n in after if _print_of(bpy.data.objects[n]) != after[n]]
        if changed:
            p.also["other_objects"] = changed[:20]
        if len(others) > WATCHED:
            p.also["not_compared"] = f"{len(others) - WATCHED} more objects were worked out again by Blender and not compared"


def _others(p):
    """Where the points of other notes and marks on this shape are, before one of their neighbours moves."""
    out = {}
    if p.spot.pts is not None and p.spot.obj is not None:
        for kind in ("notes", "marks"):
            for k, e in _entries(kind).items():
                n = _load(e)
                if n.get("sig") is not None and n["root"] == p.spot.obj and (kind, k) != ("notes", p.id):
                    i, way, _maybe = p.spot.pts.find(n["sig"])
                    if i is not None:
                        out[kind, k] = (i, way)
    return out


def _near(a, b):
    x, y = ops_rna._numbers(a), ops_rna._numbers(b)
    return x is not None and y is not None and len(x) == len(y) and all(abs(i - j) <= max(1e-9, 5e-7 * max(map(abs, y))) for i, j in zip(x, y))


def _put_handles_back(p):
    """After an undo Blender has placed the automatic handles again. Where nobody touched them they get their old bits."""
    side = 2 if p.way == "undo" else 3
    rows = []
    for row in p.around:
        now = p.spot.get(row[0], row[1])
        if now is not None and _near(now, row[side]) and now != row[side]:
            rows.append(row)
    for row in rows:
        _lay(p.spot, row[0], row[1], row[side])


def _lay(spot, rel, name, v):
    """Write a handle without Blender working out the ones around it."""
    j = spot.pts.step(spot.i, rel * spot.way)
    s = spot.pts.line_of(j)
    pts = spot.pts.data.splines[s].bezier_points
    a = np.empty(len(pts) * 3, np.float32)
    pts.foreach_get(spot.field(name), a)
    k = j - spot.pts.lines[s][0]
    a[k * 3:k * 3 + 3] = v
    pts.foreach_set(spot.field(name), a)


def _lost(p, args):
    """Refuse a change that the stored numbers can't hold."""
    row = next((r for r in p.rows if r["how"] == "move" and r["field"] == p.spot.place), None)
    if p.world is not None and row is not None:
        m = _carrier(p.spot)
        got = m @ (np.array(row["after"], float) - np.array(row.get("base", row["before"]), float))
        off = float(np.linalg.norm(got - p.world))
        size = float(np.linalg.norm(p.world))
        us = bpy.context.scene.unit_settings
        metres = us.scale_length if us.system != "NONE" else 1.0
        most = _num(args, "tolerance_mm", None, 1e-6, 1e6) / 1000 / metres if args.get("tolerance_mm") is not None else max(1e-9, size * 0.01)
        p.stored = {"asked_mm": float(f"{size * metres * 1000:.7g}"), "stored_mm": float(f"{np.linalg.norm(got) * metres * 1000:.7g}"), "off_by_mm": float(f"{off * metres * 1000:.3g}")}
        if off > most:
            co = np.array(row["before"], float)
            step = float(np.spacing(np.float32(np.abs(co).max()))) * metres * 1000
            what = "nothing would happen" if not np.any(got) else f"it would become {_short(p.stored['stored_mm'])} mm"
            help_ = "Bring the scatter closer to its object's own origin" if isinstance(p.spot, one_copy.Copy) else "Move the shape's own points instead of the whole object, or bring the scene closer to its origin" if p.spot.place == "location" else \
                "Bring the shape's points closer to the object's own origin first"
            raise OpError(f"{_short(p.stored['asked_mm'])} mm can't be stored here: this far from zero Blender's numbers go in steps of {_short(step)} mm, so {what}. {help_}. Nothing was changed")
        if size and p.way == "change":
            at = _place(p.spot)
            if at is not None and p.spot.pts is not None:
                step = float(np.spacing(np.float32(np.abs(at).max())))
                if step > 0.2 * size:
                    p.notes.append(f"{p.spot.obj.name} stands so far from the world's origin that Blender draws it in steps of {_short(step * metres * 1000)} mm. The move is stored right in the shape but will not be seen right. Bring the scene closer to its origin")
    for r in p.rows:
        k = r["field"]
        if p.way != "change" or r["how"] not in ("set", "add") or _shown(r["before"]) == r["after"] or p.spot.at(r["rel"]).bl_rna.properties[k].type != "FLOAT":
            continue
        a, b = ops_rna._numbers(r["after"]), ops_rna._numbers(r["before"])
        c = _f32(a)
        gap, move = max(abs(x - y) for x, y in zip(a, c)), max(abs(x - y) for x, y in zip(a, b))
        if gap > 0.01 * move:
            raise OpError(f"{k} is {_shown(r['before'])}, and Blender can't store a change this small there: it would become {_shown(_like(c, r['before']))}. Nothing was changed")
        r["after"] = _like(c, r["before"])
    p.empty = all(r["before"] == r["after"] for r in p.rows)


def _compare(p, spot, surface, copies, world_was, resolve):
    if copies is not None:
        c = _copies(spot.obj)
        if c is None or len(c) != len(copies):
            p.also["copies"] = f"{0 if c is None else len(c)} copies stand on it instead of {len(copies)}"
        else:
            p.also["copies"] = {"changed": int((c != copies).any(axis=1).sum()), "of": len(c)}
    now = _surface(spot.obj)
    if surface is not None and now is not None:
        if len(surface) != len(now):
            p.also["surface"] = f"the finished surface has {len(now)} points instead of {len(surface)}"
        elif len(now):
            far = np.linalg.norm(now - surface, axis=1)
            most = float(far.max())
            p.also["surface"] = {"points_moved": int((far > 0).sum()), "of": len(now), "most_mm": float(f"{most * 1000:.4g}")}
            if most == 0 and p.world is not None:
                p.notes.append("the finished surface does not change: a modifier or a constraint hides this edit")
            asked = float(np.linalg.norm(p.world)) if p.world is not None and p.way == "change" else 0
            if asked and most > 2 * asked:
                say = f"the surface moves up to {_short(most * 1000)} mm for a move of {_short(asked * 1000)} mm" + (", because a tube turns about its own length when its path bends" if spot.pts is not None and spot.pts.kind == "curve" else "")
                if most <= 5 * asked or resolve.get("surface") == "allow":
                    p.notes.append(say)
                elif "surface" in resolve:
                    raise OpError("surface: the only answer is allow. Otherwise move the point another way, or give its neighbours fixed handles")
                else:
                    p.conflicts.append({"id": "surface", "say": say + ". Look at it with exact_options first", "choices": ["allow"]})
    if spot.bend is not None and p.world is not None and world_was is not None:
        got = _place(spot) - world_was
        if np.linalg.norm(got - p.world) > max(1e-6, 0.02 * np.linalg.norm(p.world)):
            p.notes.append(f"where it is seen, the point lands {_short(float(np.linalg.norm(got - p.world)) * 1000)} mm beside what was asked: the modifiers do not bend evenly here")
    if spot.place == "location" and p.world is not None and world_was is not None:
        got = _place(spot) - world_was
        if np.linalg.norm(got - p.world) > max(1e-6, 0.05 * np.linalg.norm(p.world)) + float(np.spacing(np.float32(np.abs(world_was).max()))):
            p.notes.append(f"in the world it moves {_short(float(np.linalg.norm(got)) * 1000)} mm, not {_short(float(np.linalg.norm(p.world)) * 1000)} mm: a constraint or the animation of its parent holds it")


def _frames(p):
    if _has_picture(p):
        sc = bpy.context.scene
        return {"from": sc.frame_start, "to": sc.frame_end, "why": "only the compositor changes: frames that were rendered with their layers kept can be composited again without rendering the scene"}
    sc = bpy.context.scene
    return {"from": sc.frame_start, "to": sc.frame_end, "why": "the edit is the same in every frame, so each one that shows it changes. Its shadow and reflection can change others too"}


def _brief(p):
    res = {"id": p.id, "do": p.way, "target": p.spot.address if p.spot else None, "plan": p.digest}
    if p.meaning:
        res["meaning"] = p.meaning
    res["changes"] = [{"what": r["field"] if not r["rel"] else f"{r['field']} of the point {'before' if r['rel'] < 0 else 'after'}", "from": _shown(r["before"]), "to": _shown(r["after"])} for r in p.rows if r["before"] != r["after"]]
    if p.stored and p.way == "change":
        res["stored"] = p.stored
    if p.also:
        res["also"] = p.also
    if p.screen:
        res["screen"] = p.screen
    if res["changes"]:
        res["frames"] = _frames(p)
    res["conflicts"], res["notes"] = p.conflicts, p.notes
    if p.conflicts:
        res["ask"] = "Nothing is written until each conflict has an answer in resolve: " + "; ".join(f"{c['id']}: {' or '.join(c['choices'])}" for c in p.conflicts)
        if any(c["id"] == "where" for c in p.conflicts):
            res["ask"] += ". exact_options with show and those addresses makes one numbered picture of them to ask with"
    return res


# ---------------------------------------------------------------- tools

def _listed():
    out = []
    for k, e in _entries("notes").items():
        n = _load(e)
        row = {"id": k, "state": "in the scene" if n["state"] == "in" else "taken out", "about": n["called"], "meaning": n.get("meaning")}
        try:
            spot, ask = _again(n, k)
            row["target"] = spot.address if spot else ask["choices"]
            if ask:
                row["problem"] = ask["say"]
            if n.get("picture") and n["state"] == "in":
                away = _slipped(n)
                if away:
                    row["problem"] = away
        except OpError as err:
            row["target"], row["problem"] = None, str(err)
            if n.get("copy") and n["state"] == "in" and n["copy"]["landed"]:
                row["problem"] += ". Until then the edit does nothing. To attach it to that copy, give exact_plan the same request again with that address"
                row["request"] = {k: v for k, v in n["asked"].items() if k != "target"}
        out.append({a: b for a, b in row.items() if b is not None or a == "target"})
    marks = []
    for k in _entries("marks"):
        try:
            marks.append({"mark": k, "target": _marked(k).address})
        except OpError as err:
            marks.append({"mark": k, "target": None, "problem": str(err)})
    return {"edits": out, "marks": marks}


def op_exact_plan(args):
    if not args:
        return _listed()
    p = _work({k: v for k, v in args.items() if k != "plan"})
    _keep_plan(p, args)
    return {**_brief(p), "scene_changed": False}


def _keep_plan(p, args):
    if p.spot is not None and _has_picture(p):
        _PLANS[p.digest] = {"args": {k: v for k, v in args.items() if k != "plan"}, "parts": p.parts, "picture": True}
    elif p.spot is not None:
        _PLANS[p.digest] = {"args": {k: v for k, v in args.items() if k != "plan"}, "parts": p.parts, "side": p.spot.side, "uid": (p.spot.obj or p.spot.root).session_uid,
                            "sig": p.spot.pts.sign(p.spot.i) if p.spot.pts is not None else None, "sub": p.spot.sub, "called": p.spot.address, "body": _body(p.spot.obj or p.spot.root)}
    while len(_PLANS) > 256:
        _PLANS.popitem(last=False)


def _body(root):
    """What tells one object from another like it when its name is gone."""
    if not isinstance(root, bpy.types.Object):
        return [root.name]
    return [root.type, root.parent.name if root.parent else None, [list(r) for r in root.matrix_basis]]


def _alike(old):
    """The things in a file that was opened again that could be the one a plan was about."""
    kind = old["called"].split("/")[0]
    pool = [q for q in (getattr(bpy.data, kind) if kind in ops_rna.ROOTS else [bpy.context.scene]) if not _gone(q)]
    if old["sig"] is None:
        name = old["called"].split("/")[1:2]
        same = [q for q in pool if _body(q) == old["body"]]
        return [q for q in same if [q.name] == name] or same
    out, looked, total = [], {}, 0
    for q in pool:
        if not isinstance(q, bpy.types.Object) or not points.supported(q.data):
            continue
        if q.data not in looked:
            pts = points.Points(q.data)
            total += len(pts)
            if total > points.MOST_POINTS:
                break
            i, _way, maybe = pts.find(old["sig"])
            here = i is not None or any((pts.co[j] == np.array(old["sig"]["co"], np.float32)).all() for j in maybe)
            looked[q.data] = here
        if looked[q.data]:
            out.append(q)
    return [q for q in out if _body(q) == old["body"]] or out


def _another(p, want):
    """True when a twin took the name since the plan was made: the same shape in the same place, but not the thing that was shown."""
    old = _PLANS.get(want)
    root = p.spot and (p.spot.obj or p.spot.root)
    return bool(old and "uid" in old and root and root.session_uid != old["uid"] and any(q.session_uid == old["uid"] for name in ops_rna.ROOTS for q in getattr(bpy.data, name)))


def _stale(want, args):
    """The plan no longer fits. Say what is different, find the target again, and show what the same wish would do now."""
    old = _PLANS.get(want)
    base = "nothing was written: this plan is stale. "
    if old is None:
        return base + "The scene or the request has changed since it was made, or Blender was started again. Call exact_plan again and look at what is different"
    if {k: v for k, v in args.items() if k != "plan"} != old["args"]:
        return base + "The request is not the one the plan was made for. Call exact_plan with the new request"
    if old.get("picture"):
        try:
            p = _work(dict(old["args"]))
        except OpError as e:
            return base + str(e)
        return base + f"Different since: {', '.join(k for k in p.parts if p.parts[k] != old['parts'].get(k)) or 'nothing that was measured'}. Look at exact_plan again before you apply it"
    root = next((q for name in ops_rna.ROOTS for q in getattr(bpy.data, name) if q.session_uid == old["uid"]), None)
    if root is None:  # another file was opened, or this one again: every number Blender gives a thing is new then
        same = _alike(old)
        if len(same) > 1:
            return base + f"{old['called']} could be any of these now: {', '.join(q.name for q in same[:8])}. Call exact_plan again with the one that is meant"
        root = same[0] if same else None
    if root is None:
        return base + f"{old['called']} is not there any more"
    ask = dict(old["args"])
    named = "target" in ask and not str(ask["target"]).startswith("mark:")
    if named and old["sig"] is not None:
        try:
            spot, which = _again({"root": root, "sig": old["sig"], "side": old["side"], "called": old["called"]}, "the plan")
        except OpError as e:
            return base + str(e)
        if which:
            return base + f"{which['say']} {', '.join(which['choices'])}"
        ask["target"] = spot.address
    elif named and "/copies/" in old["called"]:
        ask["target"] = old["called"] if one_copy.read(old["called"]) and old["called"].startswith(f"objects/{root.name}/") else one_copy.address(root, old["sub"][1:])
    elif named:
        ask["target"] = Spot(root, old["sub"]).address
    if named:
        seen.forget(ask["target"].removesuffix("/handle_left").removesuffix("/handle_right"))
    try:
        p = _work(ask)
    except OpError as e:
        return base + f"The same wish can't be done now: {e}"
    _keep_plan(p, ask)
    new = p.parts
    # A renamed object has the same parts under another name, so they are compared by their order too.
    diff = [k for k in new if new[k] not in old["parts"].values()]
    renamed = old["called"].split("/")[1:2] != p.spot.address.split("/")[1:2]
    if renamed:
        diff.append(f"the name, which is {(p.spot.obj or p.spot.root).name} now")
    b = _brief(p)
    fresh = {k: b[k] for k in ("target", "plan", "changes", "also", "screen", "conflicts") if b.get(k)}
    return base + f"Different now: {', '.join(diff) or 'the scene'}. " + (f"The target was found again as {ask['target']}. " if ask.get("target") and ask["target"] != old["args"].get("target") else "") + \
        f"The same wish would now do this: {json.dumps(fresh)}. Show it, and if it is still wanted call exact_apply with {json.dumps({**ask, 'plan': p.digest})}"


def _has_picture(p):
    return isinstance(p.spot, _Picture)


def op_exact_apply(args):
    want = args.get("plan")
    if not isinstance(want, str) or not want:
        raise OpError("call exact_plan with the same request first and pass its plan value")
    for k, e in _entries("notes").items():
        n = json.loads(e[1]["json"])
        if want in n["plans"]:
            return {"id": k, "already_applied": True, "changed": False, "state": "in the scene" if n["state"] == "in" else "taken out"}
    ask = {k: v for k, v in args.items() if k != "plan"}
    try:
        p = _work(ask)
    except OpError:
        if want in _PLANS and ask == _PLANS[want]["args"]:
            raise OpError(_stale(want, ask))
        raise
    if p.digest != want or _another(p, want):
        raise OpError(_stale(want, ask))
    if p.conflicts:
        raise OpError("nothing was written; first answer: " + "; ".join(f"{c['id']} ({c['say']}) choices: {', '.join(c['choices'])}" for c in p.conflicts[:6]))
    res = _brief(p)
    if p.empty and p.way == "change":
        return {**res, "changed": False, "notes": [*p.notes, "it is like this already"]}
    if len(_entries("notes")) >= MOST and p.old is None:
        raise OpError(f"the file holds {MOST} edits already. Forget old ones with exact_mark")
    q = _work(ask, commit=True)
    (_picture_record if _has_picture(q) else _copy_record if hasattr(q, "values") else _record)(q, args, want)
    if not _has_picture(q):
        seen.forget(q.spot.address)
    return {**res, "notes": list(dict.fromkeys([*res["notes"], *q.notes])), "changed": True}


def _turn(note, rows=()):
    """Say a note the way the spline runs now that it was reversed: left is right, before is after, and tilt is counted the other way."""
    flip = {"handle_left": "handle_right", "handle_right": "handle_left", "handle_left_type": "handle_right_type", "handle_right_type": "handle_left_type"}
    for q in [*note.get("rows", []), *rows]:
        q["rel"], q["field"] = -q["rel"], flip.get(q["field"], q["field"])
        if q["field"] == "tilt":
            for k in ("before", "after", "base"):
                if k in q:
                    q[k] = -q[k]
    note["around"] = [[-a, flip[h], b, c] for a, h, b, c in note.get("around", [])]
    note["side"] = flip.get(note.get("side"))


def _record(p, args, plan):
    spot, old = p.spot, p.old
    for (kind, k), (i, way) in p.others_were.items():
        if way < 0:
            n = _load(_entries(kind)[k])
            _turn(n)
            _save(kind, k, n)
    if spot.way < 0:
        turned = {"side": spot.side, "around": p.around_new}
        _turn(turned, p.rows)
        if old:
            _turn(old)
        spot.way, spot.side, p.around_new = 1, turned["side"], turned["around"]
    if p.way != "change":
        note = old
        note["state"] = "out" if p.way == "undo" else "in"
        note["plans"] = [*note["plans"], plan][-40:]
        were = [dict(q) for q in note["rows"]]
        changed = {(r["rel"], r["field"]): r for r in p.rows}
        for q in note["rows"]:
            r = changed.get((q["rel"], q["field"]))
            if r is not None:
                q["after" if p.way == "undo" else "before"], q["before" if p.way == "undo" else "after"] = r["before"], r["after"]
        _follow_on(p, note, were)
        if p.way == "undo" and note.get("was") is not None:
            _give_back(p, note)
    else:
        rows = []
        for r in p.rows:
            rows.append({"rel": r["rel"], "field": r["field"], "how": r["how"], "before": r.get("base", r["before"]), "after": r["after"]})
        if old:
            have = {(r["rel"], r["field"]) for r in rows}
            rows += [q for q in old["rows"] if (q["rel"], q["field"]) not in have]
            rows = [r for r in rows if r["before"] != r["after"]]
        note = {"state": "in", "rows": rows, "plans": [*p.sent, plan][-40:], "meaning": p.meaning or ", ".join(f"{k} {_shown(v)}" for k, v in p.asked.items()),
                "asked": {k: v for k, v in args.items() if k not in ("plan", "resolve")}, "called": spot.address, "side": spot.side, "sub": spot.sub,
                "root": spot.obj if spot.pts is not None and spot.obj else spot.root, "scene": old["scene"] if old else None,
                "was": getattr(p, "first", None) or (old["was"] if old else None), "around": [] if old else p.around_new}
    if spot.pts is not None:
        spot.refresh()
        note["sig"] = spot.pts.sign(spot.i)
    _save("notes", p.id, note)
    _sign_the_rest(p)


def _sign_the_rest(p):
    """Other notes and marks on this shape remember the point next to them, which this edit just moved."""
    if p.spot.pts is None or p.spot.obj is None:
        return
    for kind in ("notes", "marks"):
        for k, e in _entries(kind).items():
            n = _load(e)
            if n.get("sig") is None or n["root"] != p.spot.obj or kind == "notes" and k == p.id:
                continue
            i, _way = p.others_were.get((kind, k), (None, 1))
            if i is not None:
                n["sig"] = p.spot.pts.sign(i)
                _save(kind, k, n)


def _follow_on(p, note, rows):
    """A later edit of the same number started from this one's result (rows, as they were). It starts from what is there now."""
    a, b = ("after", "before") if p.way == "undo" else ("before", "after")
    wrote = {(r["rel"], r["field"]): r for r in p.rows}
    for k, e in _entries("notes").items():
        n = _load(e)
        if k == p.id or n["state"] != "in" or n["root"] != note["root"] or n["sub"] != note["sub"]:
            continue
        if n.get("sig") is not None and p.others_were.get(("notes", k), (None,))[0] != p.spot.i:
            continue
        hit = False
        for q in n["rows"]:
            for r in rows:
                if (q["rel"], q["field"]) != (r["rel"], r["field"]):
                    continue
                if q["before"] == r[a]:
                    q["before"], hit = r[b], True
                w = wrote.get((r["rel"], r["field"]))
                if w is not None and q["after"] == w["before"]:
                    q["after"], hit = w["after"], True
        if hit:
            _save("notes", k, n)


def _give_back(p, note):
    """An edit that gave an object its own copy of a shared shape: when the copy is the same again, share again."""
    o, first = p.spot.obj, note["was"]
    mine = [k for k, e in _entries("notes").items() if k != p.id and _load(e)["root"] == o and _load(e)["state"] == "in" and _load(e).get("sig")]
    if p.spot.pts.data == first:
        return
    if mine:
        p.notes.append(f"{o.name} keeps its own copy of the shape, because {', '.join(mine[:6])} changed it too")
        return
    a = Raw(p.spot).was
    b = Raw(Spot(first, [], None, points.Points(first), 0)).was if len(points.Points(first)) == len(p.spot.pts) else None
    if b is None or len(a) != len(b) or any(x.tobytes() != y.tobytes() for x, y in zip(a, b)):
        p.notes.append(f"{o.name} was reshaped since, so it keeps its own copy of the shape")
        return
    p.notes.append(f"{o.name} shares its shape with {', '.join(q.name for q in _users(first)[:6]) or first.name} again")
    copy = p.spot.pts.data
    o.data = first
    if copy.users == 0:
        bpy.data.batch_remove([copy])
    p.spot.pts = points.Points(first)
    p.spot.root = first
    note["was"] = None


def _apart(spot):
    return one_copy.follow(spot.obj, spot.k, one_copy.rows(spot.obj)[0])


def op_exact_mark(args):
    """Name a thing in the file, so that it can be found after any change by hand."""
    name = _ident(args.get("name"), "a mark")
    if args.get("remove"):
        if name in _entries("marks"):
            _drop("marks", name)
            return {"mark": name, "removed": True}
        if name in _entries("notes"):
            state = json.loads(_entries("notes")[name][1]["json"])["state"]
            _drop("notes", name)
            return {"edit": name, "forgotten": True, "notes": ["its change stays in the scene and can't be taken back by itself any more"] if state == "in" else []}
        raise OpError(f"there is no mark or edit {name!r}")
    if len(_entries("marks")) >= MOST:
        raise OpError(f"the file holds {MOST} marks already")
    spot = _spot(args.get("target"))
    if spot.root == bpy.context.scene and not spot.sub:
        raise OpError("mark something inside the scene, not the scene itself")
    old = _entries("marks").get(name)
    _save("marks", name, {"called": spot.address, "side": spot.side, "sub": spot.sub, "sig": spot.pts.sign(spot.i) if spot.pts is not None else None,
                          "root": spot.obj if spot.pts is not None and spot.obj else spot.root, "scene": _load(old)["scene"] if old else None,
                          **({"copy": {"place": spot.sub[1:], "who": spot.who, "follow": _apart(spot)}} if isinstance(spot, one_copy.Copy) else {})})
    return {"mark": name, "target": spot.address, "use_as": f"mark:{name}"}


# ---------------------------------------------------------------- finding

def _ray(cam, x, y):
    """Origin and direction in the world of the line of sight through a pixel."""
    sc, r = bpy.context.scene, bpy.context.scene.render
    k = r.resolution_percentage / 100
    u, v = x / (r.resolution_x * k), 1 - y / (r.resolution_y * k)
    a, b, _c, d = cam.data.view_frame(scene=sc)  # top right, bottom right, bottom left, top left
    at = d + (a - d) * u + (b - a) * (1 - v)
    m = cam.evaluated_get(bpy.context.evaluated_depsgraph_get()).matrix_world.normalized()
    if cam.data.type == "ORTHO":
        return m @ mathutils.Vector((at.x, at.y, 0)), (m.to_3x3() @ mathutils.Vector((0, 0, -1))).normalized()
    return m.translation, (m.to_3x3() @ at).normalized()


def _unrendered(o):
    return o.hide_render or bool(o.users_collection) and all(c.hide_render for c in o.users_collection)


def _hit(origin, way, far=1e9):
    """The first thing a render shows along a line of sight."""
    for _ in range(64):  # past guides and stand-ins that only the viewport shows
        ok, at, _n, _i, o, m = bpy.context.scene.ray_cast(bpy.context.evaluated_depsgraph_get(), origin, way, distance=far)
        if not ok:
            return None
        o = o.original
        if not _unrendered(o) or (m.translation - o.matrix_world.translation).length > 1e-6:  # its copies can be rendered all the same
            break
        gone = (at - origin).length + max(1e-5, at.length * 1e-6)
        origin, far = origin + way * gone, far - gone
        if far <= 0:
            return None
    else:
        return None
    return {"at": at, "object": o, "matrix": m, "copy": (m.translation - o.matrix_world.translation).length > 1e-6 or not np.allclose(np.array(m), np.array(o.matrix_world), atol=1e-5)}


def _hidden(cam, at, o, copy=False):
    """The object that stands in front of a place, seen from a camera."""
    m = cam.evaluated_get(bpy.context.evaluated_depsgraph_get()).matrix_world
    at = mathutils.Vector(at)
    if cam.data.type == "ORTHO":
        way = (m.to_3x3() @ mathutils.Vector((0, 0, -1))).normalized()
        origin = at - way * max(0.0, (at - m.translation).dot(way))
    else:
        origin = m.translation
        way = (at - origin).normalized()
    far = (at - origin).length
    h = _hit(origin, way, max(0.0, far - max(1e-5, far * 1e-6)))
    if copy and h is not None and (h["matrix"].translation - at).length < max(1e-5, at.length * 1e-6):
        return None  # the middle of a copy is inside the copy itself
    if h is None or h["object"] == o and o.type != "MESH":  # a control point is inside its own tube
        return None
    return h["object"].name


def _says(o, pts, i):
    if pts.lines is None:
        return "corner of the lattice cage" if pts.kind == "lattice" else "mesh point"
    s = pts.line_of(i)
    first, n, cyclic = pts.lines[s]
    k = i - first
    which = "the only point" if n == 1 else f"point {k + 1} of {n}" if cyclic or 0 < k < n - 1 else "first point, an open end" if k == 0 else "last point, an open end"
    return which + (f" of spline {s + 1} of {len(pts.lines)}" if len(pts.lines) > 1 else "")


def _made_by(o):
    """Why what you see on an object is not its own points."""
    mods = [m.name for m in o.modifiers if m.show_render and m.type not in ("ARMATURE", "HOOK")]
    return f"modifiers change what you see: {', '.join(mods[:6])}" if mods else None


def op_exact_find(args):
    """Points that a description could mean, each with an address, and whether only one fits."""
    unknown = set(args) - {"object", "which", "near", "within_mm", "pixel", "within_pixels", "camera", "frame", "spline", "limit", "copies"}
    if unknown:
        raise OpError(f"unknown: {', '.join(sorted(unknown))}")
    sc = bpy.context.scene
    was = (sc.frame_current, sc.frame_subframe)
    if args.get("frame") is not None:
        _go(_int(args, "frame", None, -1048574, 1048574))
    try:
        return _found(args)
    finally:
        if (sc.frame_current, sc.frame_subframe) != was:
            sc.frame_set(was[0], subframe=was[1])


def _found_copies(args):
    """Copies of a scatter near a place or under a pixel, each with an address that says where it stands."""
    if set(args) & {"which", "spline"}:
        raise OpError("copies goes with near or pixel. which and spline are for points")
    near, pixel, limit = args.get("near"), args.get("pixel"), _int(args, "limit", 6, 1, 50)
    if (near is None) == (pixel is None):
        raise OpError("say which copy: near (a place in the world) or pixel (a place in the picture)")
    cam = _camera(args) if pixel is not None or args.get("camera") else None
    pool = [_obj(_name(args, "object"))] if args.get("object") else [o for o in bpy.context.view_layer.objects if o is not None and o.visible_get()]
    have = [(o, got) for o in pool for got in [one_copy.rows(o)] if got]
    if not have:
        raise OpError(f"{pool[0].name if args.get('object') else 'nothing in the scene'} carries {'no ' if args.get('object') else ''}copies made by Geometry Nodes. Linked duplicates are objects of their own: use objects/<name>")
    hit, x, y = None, 0, 0
    if pixel is not None:
        x, y = ops._vec(args, "pixel", None, 0, 65536, 2)
        hit = _hit(*_ray(cam, x, y))
    out, direct = [], None
    for o, got in have:
        m = _matrix(o)
        world = got[0][:, 12:15].astype(float) @ m[:3, :3].T + m[:3, 3]
        far = _pixels(cam, world, x, y) if pixel is not None else np.linalg.norm(world - np.array(ops._vec(args, "near", None, -1e9, 1e9)), axis=1)
        if hit is not None and hit["copy"]:  # what is seen there is the copy, however far its middle is from the pixel
            gap = np.linalg.norm(world - np.array(hit["matrix"], float)[:3, 3], axis=1)
            j = int(gap.argmin())
            if gap[j] <= max(1e-5, 128 * float(np.spacing(np.float32(np.abs(world[j]).max())))) and (direct is None or gap[j] < direct[0]):
                direct = (float(gap[j]), o, j)
        for j in np.argsort(far, kind="stable")[:limit].tolist():
            if np.isfinite(far[j]):
                out.append((float(far[j]), o, got, j, world[j]))
    most = _num(args, "within_pixels", 12.0, 0.1, 10000) if pixel is not None else _num(args, "within_mm", 1000.0, 1e-6, 1e9) / 1000
    if direct is not None:
        got = next(g for o, g in have if o == direct[1])
        m = _matrix(direct[1])
        out = [q for q in out if (q[1], q[3]) != direct[1:]] + [(-1.0, direct[1], got, direct[2], m[:3, :3] @ got[0][direct[2], 12:15].astype(float) + m[:3, 3])]
    out = sorted((q for q in out if q[0] <= most), key=lambda q: q[0])[:limit]
    rows = []
    for far, o, got, j, world in out:
        row = {"target": one_copy.address(o, got[0][j, 12:15], got[3][j]), "is": f"one of {len(got[0])} copies on {o.name}, showing {one_copy.Copy(o, j, got).shows}", "at": [round(v, 6) for v in world.tolist()]}
        if near is not None:
            row["mm_away"] = float(f"{far * 1000:.4g}")
        if cam:
            row["pixel"] = [round(v, 1) for v in _project(cam, world)[:2]]
        if far == -1:
            row["under_the_pixel"] = True
        elif pixel is not None:
            row["pixels_away"] = round(far, 2)
        rows.append(row)
    sure = bool(rows) and (direct is not None or hit is None and (len(out) == 1 or out[1][0] > max(out[0][0] * 3, most * 0.35)))
    res = {"found": len(rows), "sure": sure, "copies": rows, "notes": ["an address names the place and the number of the copy, so a scatter that is changed makes it stale instead of wrong"] if rows else []}
    if sure:
        res["target"] = rows[0]["target"]
    else:
        res["ask"] = f"{len(rows)} copies fit. Show them with exact_options (show: their targets), which makes one numbered picture and the question to ask" if rows else "no copy fits. Look wider (within_pixels, within_mm)"
    return res


def _found(args):
    if args.get("copies"):
        return _found_copies(args)
    limit = _int(args, "limit", 6, 1, 50)
    which = _choice(args, "which", "any", ("any", "ends", "first", "last", "selected"))
    near, pixel = args.get("near"), args.get("pixel")
    if near is not None and pixel is not None:
        raise OpError("give near or pixel, not both")
    if near is None and pixel is None and which == "any":
        raise OpError("say which point: which (ends, first, last, selected), near (a place in the world) or pixel (a place in the picture)")
    notes, cam, hit = [], None, None
    if pixel is not None or args.get("camera"):
        cam = _camera(args)
    if args.get("object"):
        pool = [_obj(_name(args, "object"))]
        if not points.supported(pool[0].data):
            raise OpError(f"{pool[0].name} has no points of its own. Its place is the address objects/{pool[0].name}")
    else:
        pool = [o for o in bpy.context.view_layer.objects if o is not None and o.visible_get() and points.supported(o.data)]
    if pixel is not None:
        x, y = ops._vec(args, "pixel", None, 0, 65536, 2)
        hit = _hit(*_ray(cam, x, y))
    rows, total = [], 0
    for o in pool:
        if o.mode == "EDIT":
            o.update_from_editmode()
        pts = points.Points(o.data)
        total += len(pts)
        if total > points.MOST_POINTS:
            raise OpError(f"more than {points.MOST_POINTS:,} points to look through. Name the object")
        if not len(pts):
            continue
        pick = np.ones(len(pts), bool)
        if which in ("ends", "first", "last"):
            if pts.lines is None:
                if args.get("object"):
                    raise OpError(f"{o.name} is a {pts.kind}, whose points have no first, last or ends. Use near, pixel or selected")
                continue
            pick[:] = False
            for first, n, cyclic in pts.lines:
                if n and not cyclic:
                    pick[[q for q, w in ((first, "first"), (first + n - 1, "last")) if which in ("ends", w)]] = True
        elif which == "selected":
            pick = _selected(o, pts)
        if args.get("spline") is not None:
            if pts.lines is None:
                raise OpError(f"{o.name} has no splines")
            k = _int(args, "spline", None, 0, len(pts.lines) - 1)
            keep = np.zeros(len(pts), bool)
            keep[pts.lines[k][0]:pts.lines[k][0] + pts.lines[k][1]] = True
            pick &= keep
        at = np.nonzero(pick)[0]
        if not len(at):
            continue
        m = _matrix(o)
        posed = _posed(o) if o.mode != "EDIT" else None
        world = posed[at] if posed is not None else pts.co[at].astype(float) @ m[:3, :3].T + m[:3, 3]
        if near is not None:
            far = np.linalg.norm(world - np.array(ops._vec(args, "near", None, -1e9, 1e9)), axis=1)
        elif pixel is not None:
            far = _pixels(cam, world, x, y)
        else:
            far = np.zeros(len(at))
        for q in np.argsort(far, kind="stable")[:limit * 4].tolist():
            if np.isfinite(far[q]):
                rows.append((float(far[q]), o, pts, int(at[q]), world[q]))
    rows.sort(key=lambda r: r[0])
    reach = None
    if near is not None:
        reach = _num(args, "within_mm", 1000.0, 1e-6, 1e9) / 1000
    elif pixel is not None:
        reach = _num(args, "within_pixels", 12.0, 0.1, 10000)
    if reach is not None:
        rows = [r for r in rows if r[0] <= reach]
    out, plain = [], []
    for far, o, pts, i, world in rows[:max(limit * 3, 24) if cam else limit]:
        address = f"objects/{o.name}/data/{pts.address(i)}"
        row = {"target": address, "is": _says(o, pts, i), "at": [round(v, 6) for v in world.tolist()]}
        if near is not None:
            row["mm_away"] = float(f"{far * 1000:.4g}")
        if cam:
            px = _project(cam, world)
            row["pixel"] = [round(px[0], 1), round(px[1], 1)]
            if pixel is not None:
                row["pixels_away"] = round(far, 2)
            r, k = bpy.context.scene.render, bpy.context.scene.render.resolution_percentage / 100
            if px[2] <= 0 or not (0 <= px[0] <= r.resolution_x * k and 0 <= px[1] <= r.resolution_y * k):
                row["in_picture"] = False
            hid = _hidden(cam, world, o)
            if hid:
                row["hidden_by"] = hid
        if len(_users(o.data)) > 1:
            row["shared_with"] = [q.name for q in _users(o.data) if q != o][:6]
        why = _made_by(o)
        if why:
            row["note"] = why
        out.append(row)
        if "hidden_by" not in row:
            plain.append((far, row))
        passed = []
        ops_rna._resolve(address, passed)
        seen.remember(address, passed)
    out.sort(key=lambda r: "hidden_by" in r)
    out = out[:limit]
    # One answer only when it is clearly the nearest of those in sight.
    sure = len(plain) == 1 or len(plain) > 1 and reach is not None and plain[1][0] > max(plain[0][0] * 3, reach * 0.35)
    res = {"found": len(rows), "sure": bool(sure), "points": out, "notes": notes}
    if hit is not None:
        res["surface"] = {"object": hit["object"].name, "at": [round(v, 6) for v in hit["at"]]}
        if hit["copy"]:
            res["surface"]["copy"] = True
            notes.append(f"what is seen there is a copy of {hit['object'].name}, made by a scatter, an array or Geometry Nodes. Changing {hit['object'].name} changes every copy. "
                         "To change only that one, call this again with copies true and use the address it gives (world_own promote for a plant of an editable world)")
    if pixel is not None:
        notes.append("a pixel is not a point of a shape: these are the points nearest to it in the picture. To correct only the picture there, give exact_plan picture with this pixel instead of a move")
    if sure:
        res["target"] = plain[0][1]["target"]
    elif out:
        res["ask"] = f"{len(plain) or len(rows)} points fit{'' if plain else ', all hidden from this camera'}. Show them with exact_options (show: their targets), which makes one numbered picture and the question to ask"
    else:
        res["ask"] = "no point fits. Look wider (within_pixels, within_mm) or name the object"
    return res


def _pixels(cam, world, x, y):
    """Distance in the picture of many places at once. Behind the camera is infinitely far."""
    r, c = bpy.context.scene.render, cam.data
    k = r.resolution_percentage / 100
    m = np.linalg.inv(np.array(cam.evaluated_get(bpy.context.evaluated_depsgraph_get()).matrix_world.normalized(), float))
    local = world @ m[:3, :3].T + m[:3, 3]
    a, b, _q, d = [np.array(v, float) for v in c.view_frame(scene=bpy.context.scene)]
    z = -local[:, 2]
    with np.errstate(divide="ignore", invalid="ignore"):
        s = np.ones(len(z)) if c.type == "ORTHO" else -a[2] / z
        u, v = (local[:, 0] * s - d[0]) / (a[0] - d[0]), (local[:, 1] * s - b[1]) / (a[1] - b[1])
        far = np.hypot(u * r.resolution_x * k - x, (1 - v) * r.resolution_y * k - y)
    far[~(z > 0)] = np.inf
    return far


def _selected(o, pts):
    out = np.zeros(len(pts), bool)
    if pts.kind == "curve":
        for (first, n, _c), s in zip(pts.lines, o.data.splines):
            items, name = (s.bezier_points, "select_control_point") if s.type == "BEZIER" else (s.points, "select")
            a = np.zeros(n, bool)
            items.foreach_get(name, a)
            out[first:first + n] = a
    elif pts.kind == "hair":
        a = o.data.attributes.get(".selection")
        if a is not None and a.domain == "POINT":
            a.data.foreach_get("value", out)
    else:
        (o.data.vertices if pts.kind == "mesh" else o.data.points).foreach_get("select", out)
    return out


# ---------------------------------------------------------------- pictures

def _close_up(cam, at, wide):
    """A camera at the same place that looks at one spot through a longer lens, so what hides what stays true."""
    c, sc = cam.data.copy(), bpy.context.scene
    c.animation_data_clear()  # a render goes to the frame again, and keys would put the lens of the first camera back
    o = bpy.data.objects.new("bgmcp close-up", c)
    sc.collection.objects.link(o)
    m = cam.evaluated_get(bpy.context.evaluated_depsgraph_get()).matrix_world.normalized()
    at = mathutils.Vector(at)
    c.shift_x = c.shift_y = 0
    if c.type == "ORTHO":
        off = m.inverted() @ at
        o.matrix_world = mathutils.Matrix.Translation(m.to_3x3() @ mathutils.Vector((off.x, off.y, 0))) @ m
        c.ortho_scale = wide
    else:
        way = at - m.translation
        turn = (m.to_3x3() @ mathutils.Vector((0, 0, -1))).rotation_difference(way)
        o.matrix_world = mathutils.Matrix.LocRotScale(m.translation, turn @ m.to_quaternion(), None)
        lens = c.lens
        size = c.sensor_height if c.sensor_fit == "VERTICAL" else c.sensor_width
        c.type = "PERSP"
        c.lens = min(max(size * way.length / wide, 1), 1e6)
        c.dof.aperture_fstop = min(max(c.dof.aperture_fstop * c.lens / lens, 0.1), 1e6)  # the same opening, so the same blur
        c.clip_start = min(c.clip_start, max(way.length * 0.01, 1e-4))
    bpy.context.view_layer.update()
    return o


DIGITS = {"1": "010110010010111", "2": "110001010100111", "3": "110001010001110", "4": "101101111001001", "5": "111100110001110", "6": "011100110101010"}


def _loaded(path):
    im = bpy.data.images.load(path, check_existing=False)
    try:
        w, h = im.size
        a = np.empty(w * h * im.channels, np.float32)
        im.pixels.foreach_get(a)
        return np.dstack([a.reshape(h, w, im.channels)[..., :3], np.ones((h, w), np.float32)])
    finally:
        bpy.data.images.remove(im)


def _saved(a, path):
    im = bpy.data.images.new("bgmcp marks", a.shape[1], a.shape[0], alpha=True)
    try:
        im.pixels.foreach_set(a.astype(np.float32).ravel())
        im.file_format, im.filepath_raw = "PNG", path
        im.save()
    finally:
        bpy.data.images.remove(im)


def _stamp(a, x, y, number, main=True, taken=None):
    """A ring around a place, counted from the bottom left, and its number beside it on a dark plate. A plate keeps clear
    of the boxes in taken, with a line to its ring when it has to go further away, and is added to them."""
    h, w = a.shape[:2]
    yy, xx = np.mgrid[:h, :w]
    far, r = np.hypot(xx + .5 - x, yy + .5 - y), min(w, h) * (0.12 if main else 0.05)
    line = max(1.5, h / 200) * (1 if main else 0.7)
    a[np.abs(far - r - line * 1.6) < line * 0.6] = [0, 0, 0, 1]
    a[np.abs(far - r) < line] = [1, 0.35, 0, 1] if main else [1, 1, 1, 1]
    k = max(3, round(h / (45 if main else 80)))  # one dot of the number
    wide, tall = 5 * k, 7 * k
    taken = [] if taken is None else taken
    best = None
    for far_out in range(12):
        for turn in (45, -45, 135, -135, 0, 180, 90, -90):
            c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
            out = r + 2 * line + far_out * tall * 0.6
            left, low = int(x + c * (out + wide / 2) - wide / 2), int(y + s * (out + tall / 2) - tall / 2)
            left, low = min(max(left, 0), max(w - wide, 0)), min(max(low, 0), max(h - tall, 0))
            over = sum(max(0, min(left + wide, q[2]) - max(left, q[0])) * max(0, min(low + tall, q[3]) - max(low, q[1])) for q in taken)
            if best is None or over < best[0]:
                best = over, left, low, far_out
        if best[0] == 0:
            break
    _over, left, low, far_out = best
    if far_out:
        mx, my = left + wide / 2, low + tall / 2
        long = max(math.hypot(mx - x, my - y), 1e-6)
        for t in np.arange(r, long, 0.5):
            px, py = int(x + (mx - x) * t / long), int(y + (my - y) * t / long)
            a[max(py, 0):py + 2, max(px, 0):px + 2] = [1, 1, 1, 1]
    taken.append((left - 1, low - 1, left + wide + 1, low + tall + 1))
    a[low:low + tall, left:left + wide] = [0.03, 0.03, 0.03, 1]
    for n, dot in enumerate(DIGITS[str(number)]):
        if dot == "1":
            top, side = low + tall - k * (n // 3 + 2), left + k * (n % 3 + 1)
            a[top:top + k, side:side + k] = [1, 0.75, 0.2, 1] if main else [1, 1, 1, 1]


def _sheet(pictures):
    """All of them side by side, at most three in a row, so that one picture goes with the question."""
    h, w = pictures[0].shape[:2]
    across, gap = min(3, len(pictures)), 6
    down = -(-len(pictures) // across)
    out = np.ones((down * (h + gap) - gap, across * (w + gap) - gap, 4), np.float32)
    for n, a in enumerate(pictures):
        top, left = (down - 1 - n // across) * (h + gap), (n % across) * (w + gap)
        out[top:top + h, left:left + w] = a
    return out


def op_exact_options(args):
    """Close-up pictures: the points that could be meant, or versions of an edit next to the scene as it is."""
    unknown = set(args) - {"show", "options", "camera", "frame", "close_up_mm", "folder", "engine", "width", "samples", "id", "target"}
    if unknown:
        raise OpError(f"unknown: {', '.join(sorted(unknown))}")
    show, rows = args.get("show"), args.get("options")
    if (show is None) == (rows is None):
        raise OpError("give show (addresses to look at) or options (versions of an edit)")
    if show is not None and (not isinstance(show, list) or not 1 <= len(show) <= 6):
        raise OpError("show is a list of 1 to 6 addresses")
    sc, was = bpy.context.scene, (bpy.context.scene.frame_current, bpy.context.scene.frame_subframe)
    if args.get("frame") is not None:
        _go(_int(args, "frame", None, -1048574, 1048574))
    cam, near = _camera(args), None
    look = {k: args[k] for k in ("folder", "engine", "width", "samples") if k in args}
    look.setdefault("width", 480)
    try:
        if show is not None:
            return _show(show, cam, args, look)
        base = {k: args[k] for k in ("id", "target", "camera", "frame") if k in args}
        spot = None
        picture = isinstance(rows, list) and any(isinstance(q, dict) and "picture" in q for q in rows)  # the whole picture is shown then: a closer camera would have another one
        if picture and not all(isinstance(q, dict) and "picture" in q for q in rows):
            raise OpError("show corrections of the picture and edits of the scene in two calls: they need different cameras")
        try:
            spot = None if picture and not args.get("target") else _spot(args["target"]) if args.get("target") else _again(_load(_entries("notes")[args["id"]]), args["id"])[0]
        except KeyError:
            raise OpError("give the target of the edit")
        at = _place(spot) if spot else None
        if at is None and spot is not None and isinstance(spot.root, bpy.types.Object):
            at = _matrix(spot.root)[:3, 3]
        if at is None:
            wide = None
        else:
            moves = [np.linalg.norm(np.array(ops._vec(r["move"], "by", None, -1e9, 1e9))) * TO_METRES.get(r["move"].get("unit"), 0) for r in rows if isinstance(r, dict) and isinstance(r.get("move"), dict) and "by" in r["move"]] if isinstance(rows, list) else []
            wide = _num(args, "close_up_mm", min(max([20 * m * 1000 for m in moves] + [20.0]), 1e6), 0.01, 1e7) / 1000
            near = _close_up(cam, at, wide) if not picture else None

        def full_size(work):
            """A correction of the picture is planned for the picture's own size, and only its trial is rendered small."""
            r, keys = sc.render, ("resolution_x", "resolution_y", "resolution_percentage")

            def put(to):
                now = [getattr(r, k) for k in keys]
                for k, v in zip(keys, to):
                    setattr(r, k, v)
                return now

            def small(f):
                put(little)
                try:
                    f()
                finally:
                    put(size)
            little = put(size)
            try:
                return work(small)
            finally:
                put(little)
        size = [sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage]

        def make(row, shoot):
            p = _work({**base, **row}, shoot=shoot) if not picture else full_size(lambda small: _work({**base, **row}, shoot=lambda: small(shoot)))
            _keep_plan(p, {**base, **row})
            b = _brief(p)
            drawn = not p.empty and p.spot is not None
            return {k: b[k] for k in ("plan", "changes", "stored", "also", "conflicts", "ask", "notes") if b.get(k)} | ({"image": True} if drawn else {})
        res = _same_camera({**look, "options": rows, "camera": (near or cam).name}, {"move", "set", "add", "handles", "neighbours", "keep", "resolve", "tolerance_mm", "picture"}, make)
        res["camera"] = cam.name
        if near:
            res["close_up_mm"] = round(wide * 1000, 3)
        return {"target": spot.address if spot else None, "frame": sc.frame_current, **res, "scene_changed": False}
    finally:
        _throw(near)
        if (sc.frame_current, sc.frame_subframe) != was:
            sc.frame_set(was[0], subframe=was[1])


def _throw(o):
    if o is not None:
        data = o.data
        bpy.data.objects.remove(o)
        bpy.data.cameras.remove(data)


def _named(s):
    """What a person calls the thing at an address."""
    if isinstance(s, one_copy.Copy):
        return f"a copy of {s.shows} in {s.obj.name}"
    if s.pts is None or s.obj is None:
        return s.address
    side = {"handle_left": "the left handle of ", "handle_right": "the right handle of "}.get(s.field(s.side), "") if s.side else ""
    return f"{side}{_says(s.obj, s.pts, s.i)} of {s.obj.name}"


WHERE = (("on the left", "in the middle from left to right", "on the right", "leftmost", "from the left", "rightmost"),
         ("at the bottom", "halfway up", "at the top", "lowest", "from the bottom", "highest"),
         ("in front", "halfway back", "at the back", "nearest", "nearest", "farthest"))


def _whereabouts(cam, places):
    """Where each of several places is among the others, in words that no two share, as the camera sees them. None for places that can't be told apart."""
    if len(places) < 2:
        return [None] * len(places)
    m = np.linalg.inv(np.array(cam.evaluated_get(bpy.context.evaluated_depsgraph_get()).matrix_world.normalized(), float))
    q = np.array([m[:3, :3] @ at + m[:3, 3] for at in places])
    q[:, 2] *= -1
    if cam.data.type != "ORTHO" and (q[:, 2] > 0).all():
        q[:, :2] *= (q[:, 2].mean() / q[:, 2])[:, None]  # left in the picture, also for one that is further away
    size = float(np.ptp(q, axis=0).max())
    words = []
    for part in (0.15, 0.05, 0.01):  # places nearly level with each other count as level, unless that is all there is
        levels = []
        for k in range(3):
            order, level = np.argsort(q[:, k], kind="stable"), np.zeros(len(q), int)
            for a, b in zip(order, order[1:]):
                level[b] = level[a] + (q[b, k] - q[a, k] > max(part * size, 1e-9))
            levels.append(level)
        for axes in ((0,), (1,), (2,), (0, 1), (0, 2), (1, 2), (0, 1, 2)):
            words = [tuple(int(levels[k][n]) for k in axes) for n in range(len(q))]
            if len(set(words)) == len(words):
                break
        else:
            continue
        break

    def say(k, n):
        top, i, (low, mid, high, first, count, last) = int(levels[k].max()), int(levels[k][n]), WHERE[k]
        if top < 3:
            return None if top == 0 else (low, high)[i] if top == 1 else (low, mid, high)[i]
        return first if i == 0 else last if i == top else f"{('second', 'third', 'fourth', 'fifth')[i - 1]} {count}"
    return [", ".join(w for k in axes for w in [say(k, n)] if w) if words.count(words[n]) == 1 else None for n in range(len(q))]


def _show(show, cam, args, look):
    """A numbered picture of each candidate, one of where they all are, and the question to ask beside them."""
    if len(set(show)) != len(show):
        raise OpError("the same address is in show twice")
    spots = [_spot(s) for s in show]
    places = [_place(s) for s in spots]
    if any(q is None for q in places):
        raise OpError("only things with a place can be shown")
    places = [np.array(q, float) for q in places]
    r, folder = bpy.context.scene.render, _ident(args.get("folder", "last"), "folder")
    full = r.resolution_x * r.resolution_percentage / 100, r.resolution_y * r.resolution_percentage / 100
    home = os.path.join(ops.WORKSPACE, "options", folder)
    os.makedirs(home, exist_ok=True)

    def take(view, name):
        """The picture from a camera, and where each candidate is in it, as parts of its width and height from the bottom left."""
        there = [(x / full[0], 1 - y / full[1]) if z > 0 and 0 <= x <= full[0] and 0 <= y <= full[1] else None for x, y, z in (_project(view, at) for at in places)]
        spare = f"{folder[:28]}-tmp"
        _same_camera({**look, "folder": spare, "options": [{"name": "point"}], "camera": view.name}, set(), lambda row, shoot: {})
        made = os.path.join(ops.WORKSPACE, "options", spare, "now.png")
        a = _loaded(made)
        os.remove(made)
        os.rmdir(os.path.dirname(made))
        return a, there

    def draw(a, there, main, name):
        h, w = a.shape[:2]
        r = min(w, h) * 0.05
        taken = [(q[0] * w - r, q[1] * h - r, q[0] * w + r, q[1] * h + r) for q in there if q is not None]
        for n in sorted(range(len(places)), key=lambda n: n in main):  # the one that is meant is drawn last, on top
            if there[n] is not None:
                _stamp(a, there[n][0] * w, there[n][1] * h, n + 1, n in main, taken)
        _saved(a, os.path.join(home, name))
        return a
    out, sheet, question, notes = [], [], [], []
    words = _whereabouts(cam, places)
    for n, (s, at) in enumerate(zip(spots, places)):
        # As wide as it takes to see the nearest other candidate too.
        gap = min((float(np.linalg.norm(at - b)) for m, b in enumerate(places) if m != n), default=0.1)
        wide = _num(args, "close_up_mm", float(np.clip(gap * 3000, 20, 1e6)), 0.01, 1e7) / 1000
        same = [m + 1 for m, b in enumerate(places) if m != n and np.linalg.norm(at - b) < wide / 400]
        if same and same[0] > n + 1:
            notes.append(f"{n + 1} and {', '.join(map(str, same))} are at the same place in the picture, so a picture can't tell them apart. Say what each one is")
        near = _close_up(cam, at, wide)
        try:
            a, there = take(near, n)
        finally:
            _throw(near)
        sheet.append(draw(a, there, {n}, f"{n + 1}.png"))
        row = {"number": n + 1, "target": s.address, "is": _named(s), "image": f"options/{folder}/{n + 1}.png", "close_up_mm": round(wide * 1000, 3)}
        if words[n]:
            row["where"] = words[n]
        hid = _hidden(cam, at, s.obj or s.item, isinstance(s, one_copy.Copy))
        if s.pts is None and hid == getattr(s.item, "name", None) and not isinstance(s, one_copy.Copy):
            hid = None  # its middle is inside it
        if hid:
            row["hidden_by"] = hid
        question.append(f"{n + 1}: {row['is']}" + (f", {words[n]}" if words[n] else "") + (f", behind {hid} from here" if hid else ""))
        out.append(row)
    a, there = take(cam, "all")
    away = [n + 1 for n, q in enumerate(there) if q is None]
    if away:
        notes.append(f"{', '.join(map(str, away))} {'is' if len(away) == 1 else 'are'} outside the picture of {cam.name}")
    h, w = a.shape[:2]
    inside = [(n, q[0] * w, q[1] * h) for n, q in enumerate(there) if q is not None]
    crowded = any(math.hypot(b[1] - c[1], b[2] - c[2]) < 0.12 * min(w, h) for i, b in enumerate(inside) for c in inside[:i])
    draw(a, there, set(), "all.png")
    first, group = [a], None
    if crowded:  # their rings run into each other there, so the group is shown by itself too
        at = np.mean([places[n] for n, _x, _y in inside], axis=0)
        x, y, z = _project(cam, at)
        side = np.array(cam.evaluated_get(bpy.context.evaluated_depsgraph_get()).matrix_world.normalized(), float)[:3, 0]
        one = math.hypot(*(p - q for p, q in zip(_project(cam, at + side * 0.01 * max(z, 1e-6))[:2], (x, y)))) / (0.01 * max(z, 1e-6))  # pixels for one unit there
        away_x = max(abs(there[n][0] * full[0] - x) for n, _x, _y in inside)
        away_y = max(abs((1 - there[n][1]) * full[1] - y) for n, _x, _y in inside) * full[0] / full[1]
        wide = 2.8 * max(away_x, away_y) / one
        if wide < 0.6 * full[0] / one and wide > 1e-4:
            near = _close_up(cam, at, wide)
            try:
                b, there = take(near, "group")
            finally:
                _throw(near)
            first.append(draw(b, there, set(), "group.png"))
            group = f"options/{folder}/group.png"
    if group is None and os.path.isfile(os.path.join(home, "group.png")):
        os.remove(os.path.join(home, "group.png"))  # of an earlier question in this folder
    _saved(_sheet([*first, *sheet]), os.path.join(home, "sheet.png"))
    return {"camera": cam.name, "sheet": f"options/{folder}/sheet.png", "all": f"options/{folder}/all.png", **({"group": group} if group else {}), "points": out, "notes": notes,
            "ask": f"Show the sheet and ask once: Which one do you mean{f', seen from {cam.name}' if any(words) else ''}? {'; '.join(question)}. Then use the target with that number", "scene_changed": False}


OPS = {"exact_find": op_exact_find, "exact_plan": op_exact_plan, "exact_apply": op_exact_apply, "exact_options": op_exact_options, "exact_mark": op_exact_mark}
