"""One copy out of a scatter, changed alone.

A copy made by Geometry Nodes has no data of its own, and its number changes whenever the scatter does. So it is
known by the place it stands at, in the numbers of the object that carries it. The change is one modifier behind the
scatter, with sliders an artist can use: it acts on what stands at that place and nothing else. When the scatter is
changed and nothing stands there any more, it does nothing. Copies are never turned into real objects.
No eval, no exec, no network.
"""

import bpy
import numpy as np

from .ops import OpError

TREE = "One copy"
MADE = "bgmcp_one_copy"
NEUTRAL = {"Move": [0.0, 0.0, 0.0], "Turn": [0.0, 0.0, 0.0], "Size": [1.0, 1.0, 1.0], "Hide": False}
SOCKETS = (("Place", "NodeSocketVector", "Where the copy stands in the scatter, before this change"), ("Reach", "NodeSocketFloat", "How far from Place counts as that copy"),
           ("Move", "NodeSocketVector", "In the units and axes of this object"), ("Turn", "NodeSocketRotation", "About the copy's own axes"),
           ("Size", "NodeSocketVector", "Along the copy's own axes"), ("Hide", "NodeSocketBool", "Take the copy away"))


def rows(o):
    """(matrices of the copies an object carries, 16 numbers each with the place at 12 to 14; what each one shows), or None."""
    if o is None or not any(m.type == "NODES" and m.show_viewport for m in o.modifiers):
        return None
    ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    whole = ev.evaluated_geometry()  # the points below are gone when this is
    copies = whole.instances_pointcloud()
    if copies is None or not len(copies.points) or "instance_transform" not in copies.attributes:
        return None
    a = np.empty(len(copies.points) * 16, np.float32)
    copies.attributes["instance_transform"].data.foreach_get("value", a)
    kind = np.zeros(len(copies.points), np.int32)
    if ".reference_index" in copies.attributes:
        copies.attributes[".reference_index"].data.foreach_get("value", kind)
    names = [getattr(r, "name", "") or "a shape" for r in whole.instance_references()]
    return a.reshape(-1, 16), kind, names


def _slack(place):
    return max(64 * float(np.spacing(np.float32(np.abs(place).max()))), 1e-6)


def at(o, place, all_rows=None):
    """The number of the one copy that stands at a place now, or None. Refuses when several do."""
    got = all_rows or rows(o)
    if got is None:
        return None
    far = np.linalg.norm(got[0][:, 12:15].astype(float) - np.array(place, float), axis=1)
    hits = np.nonzero(far <= _slack(np.array(place, float)))[0]
    if len(hits) > 1:
        raise OpError(f"{len(hits)} copies of {o.name} stand at the same place, so one of them can't be changed alone. Change the scatter, or move them apart there")
    return int(hits[0]) if len(hits) else None


def reach(o, k, a):
    """Far enough for the rounding of another computer, and never as far as the next copy."""
    far = np.linalg.norm(a[:, 12:15].astype(float) - a[k, 12:15].astype(float), axis=1)
    far[k] = np.inf
    near = float(far.min()) if len(far) > 1 else np.inf
    return float(np.float32(min(_slack(a[k, 12:15]), near / 4)))


def address(o, place):
    return f"objects/{o.name}/copies/at:" + ",".join(f"{float(v):.9g}" for v in place)


def read(target):
    """(object name, place) of the address of a copy, or None for any other address."""
    if not isinstance(target, str) or not target.startswith("objects/") or "/copies/at:" not in target:
        return None
    name, _x, place = target[8:].rpartition("/copies/at:")
    try:
        v = [float(x) for x in place.split(",")]
    except ValueError:
        v = []
    if len(v) != 3 or not np.isfinite(v).all():
        raise OpError(f"{target} is not the address of a copy. exact_find with copies true gives one")
    return name, v


class Copy:
    """A copy, with what the rest of exact edits asks of a thing."""
    pts = side = bend = None
    bezier, way, i, place = False, 1, 0, "location"

    def __init__(self, o, k, got):
        self.obj = self.root = self.item = o
        self.k, self.row, self.shows = k, got[0][k].copy(), got[2][got[1][k]] if got[1][k] < len(got[2]) else "a shape"
        self.sub = ["one copy", *map(float, self.row[12:15])]

    @property
    def address(self):
        return address(self.obj, self.row[12:15])

    def matrix(self):
        """Where the copy stands in the world."""
        m = np.array(self.obj.evaluated_get(bpy.context.evaluated_depsgraph_get()).matrix_world, float)
        return m @ self.row.reshape(4, 4).T.astype(float)

    def get(self, _rel, name):
        return [float(v) for v in self.row[12:15]] if name == "location" else None

    def refresh(self):
        pass


def find(o, place, what):
    got = rows(o)
    if got is None:
        raise OpError(f"{o.name} carries no copies made by Geometry Nodes now. Copies made by particles or by instancing on faces can't be changed one by one here, and copies that were made real are points of a mesh")
    k = at(o, place, got)
    if k is None:
        far = np.linalg.norm(got[0][:, 12:15].astype(float) - np.array(place, float), axis=1)
        near = int(far.argmin())
        raise OpError(f"{what}: no copy of {o.name} stands at that place any more, because the scatter was changed. The nearest one now is {address(o, got[0][near, 12:15])}, "
                      f"{far[near]:.4g} away in the object's own units. If that one is meant, use its address")
    return Copy(o, k, got)


# ---------------------------------------------------------------- the modifier

def _tree():
    for t in bpy.data.node_groups:
        if t.get(MADE) == 1 and t.library is None and [i.name for i in t.interface.items_tree if i.in_out == "INPUT"][1:] == [s[0] for s in SOCKETS]:
            return t
    t = bpy.data.node_groups.new(TREE, "GeometryNodeTree")
    t[MADE] = 1
    t.is_modifier = True
    t.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    t.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    for name, kind, says in SOCKETS:
        s = t.interface.new_socket(name, in_out="INPUT", socket_type=kind, description=says)
        if name == "Size":
            s.default_value = (1, 1, 1)

    def node(kind, x, y=0, **k):
        n = t.nodes.new(kind)
        n.location = (x, y)
        for a, b in k.items():
            setattr(n, a, b)
        return n
    link, gi, go = t.links.new, node("NodeGroupInput", -900), node("NodeGroupOutput", 700)
    far = node("ShaderNodeVectorMath", -600, -250, operation="DISTANCE")
    link(node("GeometryNodeInputPosition", -900, -350).outputs[0], far.inputs[0])
    link(gi.outputs["Place"], far.inputs[1])
    here = node("FunctionNodeCompare", -400, -250, data_type="FLOAT", operation="LESS_EQUAL")
    link(far.outputs["Value"], here.inputs[0])
    link(gi.outputs["Reach"], here.inputs[1])
    turn, size, move = node("GeometryNodeRotateInstances", -150), node("GeometryNodeScaleInstances", 50), node("GeometryNodeTranslateInstances", 250)
    link(gi.outputs["Turn"], turn.inputs["Rotation"])
    link(gi.outputs["Size"], size.inputs["Scale"])
    link(gi.outputs["Move"], move.inputs["Translation"])
    for n in (turn, size):
        n.inputs["Local Space"].default_value = True
    move.inputs["Local Space"].default_value = False
    gone = node("GeometryNodeDeleteGeometry", 450, domain="INSTANCE")
    both = node("FunctionNodeBooleanMath", -150, -350, operation="AND")
    link(here.outputs["Result"], both.inputs[0])
    link(gi.outputs["Hide"], both.inputs[1])
    # Which copy it is gets decided once, before anything moves.
    held = node("GeometryNodeCaptureAttribute", -350, 50, domain="INSTANCE")
    held.capture_items.new("BOOLEAN", "Here")
    held.capture_items.new("BOOLEAN", "Gone")
    link(gi.outputs["Geometry"], held.inputs[0])
    link(here.outputs["Result"], held.inputs[1])
    link(both.outputs[0], held.inputs[2])
    link(held.outputs[0], turn.inputs[0])
    link(turn.outputs[0], size.inputs[0])
    link(size.outputs[0], move.inputs[0])
    link(move.outputs[0], gone.inputs[0])
    link(gone.outputs[0], go.inputs[0])
    for n in (turn, size, move):
        link(held.outputs[1], n.inputs["Selection"])
    link(held.outputs[2], gone.inputs["Selection"])
    return t


def _hold(mod, name):
    key = next(i.identifier for i in mod.node_group.interface.items_tree if i.item_type == "SOCKET" and i.in_out == "INPUT" and i.name == name)
    return getattr(mod.properties.inputs, key)


def give(mod, **values):
    for k, v in values.items():
        _hold(mod, k).value = v
    mod.id_data.update_tag()
    bpy.context.view_layer.update()


def held(mod):
    out = {}
    for k in NEUTRAL:
        v = _hold(mod, k).value
        out[k] = bool(v) if k == "Hide" else [float(x) for x in v]
    return out


def add(o, name, place, far):
    mod = o.modifiers.new(f"One copy: {name}", "NODES")
    mod.node_group = _tree()
    mod.show_expanded = False
    give(mod, Place=[float(v) for v in place], Reach=far, **NEUTRAL)
    return mod


def modifier(o, place):
    """The modifier of an edit, by what it holds and not by its name."""
    for m in o.modifiers:
        if m.type == "NODES" and m.node_group is not None and m.node_group.get(MADE) == 1:
            if np.array_equal(np.array(_hold(m, "Place").value, np.float32), np.array(place, np.float32)):
                return m
    return None


def drop(mod):
    o, t = mod.id_data, mod.node_group
    o.modifiers.remove(mod)
    if t.users == 0:
        bpy.data.node_groups.remove(t)
    bpy.context.view_layer.update()


def wanders(o, place):
    """True when the copy stands somewhere else at the start or the end of the shot, so a place can't name it."""
    seen, todo = set(), [m.node_group for m in o.modifiers if m.type == "NODES" and m.node_group is not None]
    moves = any(d is not None and d.animation_data is not None for d in (o, o.data))
    while todo and not moves:
        t = todo.pop()
        if t in seen:
            continue
        seen.add(t)
        moves = t.animation_data is not None
        for n in t.nodes:
            if n.bl_idname in ("GeometryNodeInputSceneTime", "GeometryNodeSimulationOutput"):
                moves = True
            if getattr(n, "node_tree", None) is not None:
                todo.append(n.node_tree)
    if not moves:
        return False
    sc = bpy.context.scene
    was = (sc.frame_current, sc.frame_subframe)
    try:
        for f in {sc.frame_start, sc.frame_end}:
            sc.frame_set(f)
            if at(o, place) is None:
                return True
        return False
    finally:
        sc.frame_set(was[0], subframe=was[1])
