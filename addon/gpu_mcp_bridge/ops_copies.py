"""Many copies of a thing in one call: rows, a grid or a ring, each a little different.

The copies are ordinary objects that share their meshes with the original, so
an artist can move, change or delete any one of them. For more than a few
thousand, `scatter` makes instances instead. Same rules as ops.py: everything
is checked before the scene changes, no eval or exec.
"""

import math
import random

import bpy
import mathutils

from .ops import OpError, _choice, _int, _name, _num, _obj, _scene, _vec, progress

MOST_COPIES = 5000
MOST_OBJECTS = 20000


def _family(top):
    """An object and everything parented to it, parents first."""
    out, todo = [], [top]
    while todo:
        o = todo.pop(0)
        out.append(o)
        todo.extend(sorted((c for c in o.children if c.name in bpy.context.view_layer.objects), key=lambda c: c.name))
    return out


def _box(family):
    """World bounds of what can be seen of it."""
    dg = bpy.context.evaluated_depsgraph_get()
    pts = []
    for o in family:
        ev = o.evaluated_get(dg)
        if o.type in {"MESH", "CURVE", "SURFACE", "FONT", "META", "CURVES", "POINTCLOUD"}:
            pts += [ev.matrix_world @ mathutils.Vector(c) for c in ev.bound_box]
    pts = pts or [o.matrix_world.translation for o in family]
    return mathutils.Vector(map(min, zip(*pts))), mathutils.Vector(map(max, zip(*pts)))


def _spots(args, count, size):
    """(x, y, heading) of each copy around the middle, and what the layout is called."""
    if "radius" in args:
        if "rows" in args or "spacing" in args:
            raise OpError("radius makes a ring; leave out rows and spacing")
        r = _num(args, "radius", 0, 0.001, 1e5)
        turn = [2 * math.pi * i / count for i in range(count)]
        inward = _choice(args, "facing", "same", ("same", "inward", "outward"))
        face = {"same": lambda a: 0.0, "inward": lambda a: a - math.pi / 2, "outward": lambda a: a + math.pi / 2}[inward]
        return [(r * math.cos(a), r * math.sin(a), face(a)) for a in turn], 2 * r * math.sin(math.pi / count) if count > 1 else math.inf
    rows = _int(args, "rows", 1, 1, 1000)
    if rows > count:
        raise OpError(f"{count} copies cannot fill {rows} rows")
    gap = args.get("spacing", [round(size[0] * 1.3, 3) or 1.0, round(size[1] * 1.6, 3) or 1.0])
    if not isinstance(gap, list) or len(gap) != 2 or any(isinstance(g, bool) or not isinstance(g, (int, float)) or not 0.001 <= g <= 1e4 for g in gap):
        raise OpError("spacing is [meters between neighbors in a row, meters between rows], each 0.001 to 10000")
    facing = _choice(args, "facing", "same", ("same", "inward", "outward"))
    out = []
    for i in range(count):
        # Rows are filled evenly: 7 in 2 rows is 4 and 3.
        row = i % rows
        here = count // rows + (row < count % rows)
        y = (row - (rows - 1) / 2) * gap[1]
        front = {"same": False, "inward": y < 0, "outward": y > 0}[facing]  # a thing faces -Y
        out.append(((i // rows - (here - 1) / 2) * gap[0], y, math.pi if front else 0.0))
    return out, min(gap[0] if count > rows else math.inf, gap[1] if rows > 1 else math.inf)


def _aim(copies):
    """Modifiers and constraints of a copy follow the copied parts, not the originals."""
    for new in copies.values():
        for holder in (*new.modifiers, *new.constraints):
            for p in holder.bl_rna.properties:
                if p.type == "POINTER" and not p.is_readonly and getattr(holder, p.identifier, None) in copies:
                    setattr(holder, p.identifier, copies[getattr(holder, p.identifier)])


def op_place_many(args):
    names = args.get("objects")
    if not isinstance(names, list) or not 1 <= len(names) <= 32:
        raise OpError("objects must name 1 to 32 objects to copy")
    tops = [_obj(n) for n in names]
    if len(set(tops)) != len(tops):
        raise OpError("objects names the same one twice")
    count = _int(args, "count", None, 1, MOST_COPIES)
    families = [_family(t) for t in tops]
    total = sum(len(families[i % len(tops)]) for i in range(count))
    if total > MOST_OBJECTS:
        raise OpError(f"that would be {total} objects, more than {MOST_OBJECTS}. Join the parts of each thing first, or use scatter, which makes instances")
    boxes = [_box(f) for f in families]
    size = [max(b[1][i] - b[0][i] for b in boxes) for i in range(3)]
    spots, nearest = _spots(args, count, size)
    at = mathutils.Vector(_vec(args, "center", [0, 0, 0], -1e6, 1e6))
    heading = math.radians(_num(args, "heading_deg", 0, -360, 360))
    vary = args.get("vary", {})
    if not isinstance(vary, dict) or set(vary) - {"move", "turn_deg", "size"}:
        raise OpError("vary takes move, turn_deg and size")
    shift, turn, grow = _num(vary, "move", 0, 0, 1e4), math.radians(_num(vary, "turn_deg", 0, 0, 180)), _num(vary, "size", 0, 0, 0.9)
    seed = _int(args, "seed", 1, 0, 1_000_000)
    label = _name(args, "name", required=False) or tops[0].name
    if len(label) > 50:
        raise OpError("name can have 50 characters at most")
    ground = _obj(args["on"]) if "on" in args else None
    if ground and ground.type != "MESH":
        raise OpError(f"{ground.name} is not a mesh to stand on")
    if ground and any(ground in f for f in families):
        raise OpError(f"{ground.name} is one of the things to copy")
    rng = random.Random(seed)
    order = [i % len(tops) for i in range(count)]
    rng.shuffle(order)

    plan, missed = [], 0
    dg = bpy.context.evaluated_depsgraph_get()
    floor = ground.evaluated_get(dg) if ground else None
    into = floor.matrix_world.inverted_safe() if floor else None
    spin = mathutils.Matrix.Rotation(heading, 3, "Z")
    for i, (x, y, face) in enumerate(spots):
        # The same numbers are drawn for every copy, so one setting never changes what another did.
        d = [rng.uniform(-1, 1) for _ in range(4)]
        p = at + spin @ mathutils.Vector((x + d[0] * shift, y + d[1] * shift, 0))
        if floor:
            top = into @ mathutils.Vector((p.x, p.y, 1e5))
            down = (into.to_3x3() @ mathutils.Vector((0, 0, -1))).normalized()
            hit, spot, _, _ = floor.ray_cast(top, down)
            if hit:
                p.z = (floor.matrix_world @ spot).z
            else:
                missed += 1
        plan.append((order[i], p, heading + face + d[2] * turn, 1 + d[3] * grow))
    if missed:
        raise OpError(f"{missed} of {count} places are not above {ground.name}. Move center, or make the layout smaller")

    home = bpy.data.collections.new(_name(args, "collection", required=False) or label)
    _scene().collection.children.link(home)
    made = []
    for i, (which, p, angle, scale) in enumerate(plan):
        lo, hi = boxes[which]
        foot = mathutils.Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, lo.z))
        family = families[which]
        copies = {}
        for o in family:
            new = o.copy()
            new.name = f"{label} {i + 1:03d}" if o is family[0] else f"{label} {i + 1:03d} {o.name}"[:63]
            home.objects.link(new)
            copies[o] = new
            if family[0].hide_render:  # a hidden original is a template: what comes from it is meant to be seen
                new.hide_render = False
            if family[0].hide_viewport:
                new.hide_viewport = False
        for o in family[1:]:
            copies[o].parent = copies[o.parent]
            copies[o].matrix_parent_inverse = o.matrix_parent_inverse.copy()
        _aim(copies)
        first = copies[family[0]]
        first.parent = None
        first.animation_data_clear()  # its keys would pull every copy to one place
        first.matrix_world = (mathutils.Matrix.Translation(p) @ mathutils.Matrix.Rotation(angle, 4, "Z") @ mathutils.Matrix.Scale(scale, 4)
                              @ mathutils.Matrix.Translation(-foot) @ family[0].matrix_world)
        made.append(first.name)
        if i % 500 == 499:
            progress(f"{i + 1} of {count} copies")
    out = {"collection": home.name, "copies": count, "objects": total, "names": [made[0], made[-1]], "size": [round(s, 3) for s in size],
           "shared": "the copies use the same meshes and materials: change one mesh and all change", "seed": seed}
    wide = max(size[:2]) * (1 + grow) + 2 * shift
    if nearest < wide:
        out["may_touch"] = f"the closest neighbors stand {nearest:.3g} m apart and a copy can take {wide:.3g} m: look, or give more room"
    if args.get("hide_originals"):
        for f in families:
            for o in f:
                o.hide_render = True
                o.hide_set(True)
        out["hidden"] = [t.name for t in tops]
    return out


OPS = {"place_many": op_place_many}
