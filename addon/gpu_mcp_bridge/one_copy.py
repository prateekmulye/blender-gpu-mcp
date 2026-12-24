"""One copy out of a scatter, changed alone.

A copy made by Geometry Nodes has no data of its own, and its number changes whenever the scatter does. So it is
known by two things: the place it stands at, in the numbers of the object that carries it, and the number Blender
gives it. The change is one modifier behind the scatter, with sliders an artist can use. It acts on the one copy that
has the number and stands at the place, or slid from it far less than the way to any neighbour. When place and number
point to different copies, nothing tells a scatter that was numbered again from a grid that was pushed along by one
step, so the edit rests and says so. Copies are never turned into real objects.
No eval, no exec, no network.
"""

import re
import time

import bpy
import numpy as np

from .ops import OpError

TREE = "One copy"
MADE, MAKE = "bgmcp_one_copy", "bgmcp_one_copy_make"  # the second one tells which version of the nodes it is
NEUTRAL = {"Move": [0.0, 0.0, 0.0], "Turn": [0.0, 0.0, 0.0], "Size": [1.0, 1.0, 1.0], "Hide": False}
PHYSICS = {"CLOTH", "SOFT_BODY", "FLUID", "OCEAN", "PARTICLE_SYSTEM", "PARTICLE_INSTANCE", "DYNAMIC_PAINT", "MESH_SEQUENCE_CACHE", "WAVE", "COLLISION"}
SOCKETS = (("Place", "NodeSocketVector", "Where the copy stands in the scatter, before this change"), ("Reach", "NodeSocketFloat", "How far from Place counts as that copy"),
           ("Number", "NodeSocketInt", "The number Blender gives that copy"), ("Follow", "NodeSocketFloat", "How far a copy with that number may have slid from Place"),
           ("Move", "NodeSocketVector", "In the units and axes of this object"), ("Turn", "NodeSocketRotation", "About the copy's own axes"),
           ("Size", "NodeSocketVector", "Along the copy's own axes"), ("Hide", "NodeSocketBool", "Take the copy away"))


def rows(o):
    """(matrices of the copies an object carries, 16 numbers each with the place at 12 to 14; what each one shows; the names
    of what can be shown; the number Blender knows each one by), or None."""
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
    who = np.arange(len(copies.points), dtype=np.int32)
    if "id" in copies.attributes and copies.attributes["id"].data_type == "INT":
        copies.attributes["id"].data.foreach_get("value", who)
    return a.reshape(-1, 16), kind, names, who


def _slack(place):
    return max(64 * float(np.spacing(np.float32(np.abs(place).max()))), 1e-6)


def stands(got, place):
    """Whether any copy stands at a place."""
    return bool((np.linalg.norm(got[0][:, 12:15].astype(float) - np.array(place, float), axis=1) <= _slack(np.array(place, float))).any())


def at(o, place, all_rows=None, who=None, follow=0.0):
    """The index of the one copy that stands at a place now, or None. With who it must have that number, and may have slid a little.
    Refuses when several fit."""
    got = all_rows or rows(o)
    if got is None:
        return None
    far = np.linalg.norm(got[0][:, 12:15].astype(float) - np.array(place, float), axis=1)
    hits = np.nonzero(far <= _slack(np.array(place, float)))[0]
    if who is not None:
        hits = hits[got[3][hits] == who] if len(hits) else np.nonzero((got[3] == who) & (far <= follow))[0]
    if len(hits) > 1:
        raise OpError(f"{len(hits)} copies of {o.name} stand at the same place, so one of them can't be changed alone. Change the scatter, or move them apart there")
    return int(hits[0]) if len(hits) else None


def follow(o, k, a):
    """How far a copy may slide and still be told from its neighbours."""
    far = np.linalg.norm(a[:, 12:15].astype(float) - a[k, 12:15].astype(float), axis=1)
    far[k] = np.inf
    near = float(far.min()) if len(far) > 1 else np.inf
    return float(np.float32(near / 4)) if np.isfinite(near) else 0.0


def reach(o, k, a):
    """Far enough for the rounding of another computer, and never as far as the next copy."""
    far = np.linalg.norm(a[:, 12:15].astype(float) - a[k, 12:15].astype(float), axis=1)
    far[k] = np.inf
    near = float(far.min()) if len(far) > 1 else np.inf
    return float(np.float32(min(_slack(a[k, 12:15]), near / 4)))


def address(o, place, who=None):
    return f"objects/{o.name}/copies/{'' if who is None else f'{int(who)}/'}at:" + ",".join(f"{float(v):.9g}" for v in place)


def read(target):
    """(object name, place, number or None) of the address of a copy, or None for any other address."""
    got = re.fullmatch(r"objects/(.+)/copies/(?:(-?\d{1,10})/)?at:(.*)", target, re.S) if isinstance(target, str) else None
    if got is None:
        return None
    name, who, place = got.groups()
    try:
        v = [float(x) for x in place.split(",")]
    except ValueError:
        v = []
    if len(v) != 3 or not np.isfinite(v).all():
        raise OpError(f"{target} is not the address of a copy. exact_find with copies true gives one")
    return name, v, None if who is None else int(who)


class Copy:
    """A copy, with what the rest of exact edits asks of a thing."""
    pts = side = bend = None
    bezier, way, i, place = False, 1, 0, "location"

    def __init__(self, o, k, got):
        self.obj = self.root = self.item = o
        self.k, self.row, self.shows = k, got[0][k].copy(), got[2][got[1][k]] if got[1][k] < len(got[2]) else "a shape"
        self.who = int(got[3][k])
        self.sub = ["one copy", *map(float, self.row[12:15])]

    @property
    def address(self):
        return address(self.obj, self.row[12:15], self.who)

    def matrix(self):
        """Where the copy stands in the world."""
        m = np.array(self.obj.evaluated_get(bpy.context.evaluated_depsgraph_get()).matrix_world, float)
        return m @ self.row.reshape(4, 4).T.astype(float)

    def get(self, _rel, name):
        return [float(v) for v in self.row[12:15]] if name == "location" else None

    def refresh(self):
        pass


def find(o, place, what, who=None, follow=0.0):
    got = rows(o)
    if got is None:
        raise OpError(f"{o.name} carries no copies made by Geometry Nodes now. Copies made by particles or by instancing on faces can't be changed one by one here, and copies that were made real are points of a mesh")
    k = at(o, place, got, who, follow)
    if k is None:
        far = np.linalg.norm(got[0][:, 12:15].astype(float) - np.array(place, float), axis=1)
        near = int(far.argmin())
        if far[near] <= _slack(np.array(place, float)):
            same = np.nonzero(got[3] == who)[0]
            j = int(same[far[same].argmin()]) if len(same) else None
            raise OpError(f"{what}: the scatter of {o.name} was changed, and the copy at that place has another number now, so it may be a neighbour that moved there. The one there is {address(o, got[0][near, 12:15], got[3][near])}. "
                          + (f"The one with the old number, {who}, is {address(o, got[0][j, 12:15], who)}" if j is not None else f"No copy has the old number, {who}, any more") + ". Use the address of the one that is meant")
        raise OpError(f"{what}: no copy of {o.name} stands at that place any more, because the scatter was changed. The nearest one now is {address(o, got[0][near, 12:15], got[3][near])}, "
                      f"{far[near]:.4g} away in the object's own units. If that one is meant, use its address")
    return Copy(o, k, got)


# ---------------------------------------------------------------- the modifier

def _tree():
    for t in bpy.data.node_groups:
        if t.get(MADE) == 1 and t.get(MAKE) == 3 and t.library is None and [i.name for i in t.interface.items_tree if i.in_out == "INPUT"][1:] == [s[0] for s in SOCKETS]:
            return t
    t = bpy.data.node_groups.new(TREE, "GeometryNodeTree")
    t[MADE], t[MAKE] = 1, 3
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
    # It is the copy that has the number and stands at the place. One that slid a little counts too, but only while
    # nothing stands at the place itself. Should two fit after all, none is touched.
    who, close, some, most, none = node("FunctionNodeCompare", -650, -550, data_type="INT", operation="EQUAL"), node("FunctionNodeCompare", -400, -450, data_type="FLOAT", operation="LESS_EQUAL"), \
        node("GeometryNodeAttributeStatistic", -650, -750, domain="INSTANCE"), node("FunctionNodeCompare", -450, -750, data_type="FLOAT", operation="LESS_THAN"), node("FunctionNodeBooleanMath", -250, -550, operation="AND")
    number = node("GeometryNodeInputID", -900, -550)
    ints = [s for s in who.inputs if s.enabled]
    link(number.outputs[0], ints[0])
    link(gi.outputs["Number"], ints[1])
    link(far.outputs["Value"], close.inputs[0])
    link(gi.outputs["Follow"], close.inputs[1])
    link(gi.outputs["Geometry"], some.inputs["Geometry"])
    link(here.outputs["Result"], next(s for s in some.inputs if s.enabled and s.name == "Attribute"))
    link(next(s for s in some.outputs if s.enabled and s.name == "Max"), most.inputs[0])
    most.inputs[1].default_value = 0.5
    link(who.outputs["Result"], none.inputs[0])
    link(close.outputs["Result"], none.inputs[1])
    slid, there, fits, it = node("FunctionNodeBooleanMath", -100, -550, operation="AND"), node("FunctionNodeBooleanMath", -250, -250, operation="AND"), node("FunctionNodeBooleanMath", -100, -250, operation="OR"), \
        node("FunctionNodeBooleanMath", 250, -350, operation="AND")
    count, one = node("GeometryNodeAttributeStatistic", 50, -650, domain="INSTANCE"), node("FunctionNodeCompare", 250, -650, data_type="FLOAT", operation="LESS_THAN")
    link(none.outputs[0], slid.inputs[0])
    link(most.outputs["Result"], slid.inputs[1])
    link(here.outputs["Result"], there.inputs[0])
    link(who.outputs["Result"], there.inputs[1])
    link(there.outputs[0], fits.inputs[0])
    link(slid.outputs[0], fits.inputs[1])
    link(gi.outputs["Geometry"], count.inputs["Geometry"])
    link(fits.outputs[0], next(s for s in count.inputs if s.enabled and s.name == "Attribute"))
    link(next(s for s in count.outputs if s.enabled and s.name == "Sum"), one.inputs[0])
    one.inputs[1].default_value = 1.5
    link(fits.outputs[0], it.inputs[0])
    link(one.outputs["Result"], it.inputs[1])
    turn, size, move = node("GeometryNodeRotateInstances", -150), node("GeometryNodeScaleInstances", 50), node("GeometryNodeTranslateInstances", 250)
    link(gi.outputs["Turn"], turn.inputs["Rotation"])
    link(gi.outputs["Size"], size.inputs["Scale"])
    link(gi.outputs["Move"], move.inputs["Translation"])
    for n in (turn, size):
        n.inputs["Local Space"].default_value = True
    move.inputs["Local Space"].default_value = False
    gone = node("GeometryNodeDeleteGeometry", 450, domain="INSTANCE")
    both = node("FunctionNodeBooleanMath", -150, -350, operation="AND")
    link(it.outputs[0], both.inputs[0])
    link(gi.outputs["Hide"], both.inputs[1])
    # Which copy it is gets decided once, before anything moves.
    held = node("GeometryNodeCaptureAttribute", -350, 50, domain="INSTANCE")
    held.capture_items.new("BOOLEAN", "Here")
    held.capture_items.new("BOOLEAN", "Gone")
    # Blender gives each copy its random colour by its number. Written down first, it stays when a copy goes away.
    pin = node("GeometryNodeStoreNamedAttribute", -550, 100, domain="INSTANCE", data_type="INT")
    pin.inputs["Name"].default_value = "id"
    link(number.outputs[0], next(s for s in pin.inputs if s.enabled and s.name == "Value"))
    link(gi.outputs["Geometry"], pin.inputs[0])
    either = node("GeometryNodeSwitch", -450, 200, input_type="GEOMETRY")
    ways = [s for s in either.inputs if s.enabled]  # the switch, without and with
    link(gi.outputs["Hide"], ways[0])
    link(gi.outputs["Geometry"], ways[1])
    link(pin.outputs[0], ways[2])
    link(next(s for s in either.outputs if s.enabled), held.inputs[0])
    link(it.outputs[0], held.inputs[1])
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


def stand(mod):
    """Which copy the modifier is about."""
    return {k: [float(x) for x in v] if k == "Place" else v for k in ("Place", "Reach", "Number", "Follow") for v in [_hold(mod, k).value]}


def add(o, name, who):
    mod = o.modifiers.new(f"One copy: {name}", "NODES")
    mod.node_group = _tree()
    mod.show_expanded = False
    give(mod, **who, **NEUTRAL)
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


def wanders(o, place, who, follow):
    """(The first frame of the shot in which the copy stands somewhere else, whether every frame was looked at), or (None, True).
    Blender itself says whether the scatter is worked out anew for another frame: shape keys, rigs, moving ground,
    drivers and time in the nodes all show there."""
    sc = bpy.context.scene
    was, first = (sc.frame_current, sc.frame_subframe), sc.frame_start
    frames = [f for f in range(first, sc.frame_end + 1) if f != was[0]]
    if not frames or not any(d.animation_data is not None for pool in (bpy.data.objects, bpy.data.meshes, bpy.data.curves, bpy.data.shape_keys, bpy.data.node_groups, bpy.data.armatures, bpy.data.materials, bpy.data.lattices, bpy.data.scenes) for d in pool) \
            and not any(n.bl_idname in ("GeometryNodeInputSceneTime", "GeometryNodeSimulationOutput", "GeometryNodeImageTexture") for t in bpy.data.node_groups if t.bl_idname == "GeometryNodeTree" for n in t.nodes) \
            and not any(m.type in PHYSICS for q in bpy.data.objects for m in q.modifiers) and not any(q.rigid_body for q in bpy.data.objects):
        return None, True
    anew = []

    def look(_sc, dg):
        anew.extend(u for u in (dg.updates if dg is not None else ()) if u.is_updated_geometry and u.id.original == o)
    bpy.app.handlers.frame_change_post.append(look)
    begun = time.monotonic()
    try:
        # The ends and the middle first, so that most movement is found at once.
        for n, f in enumerate(dict.fromkeys([frames[-1], frames[0], frames[len(frames) // 2], *frames])):
            sc.frame_set(f)
            if not anew:
                return None, True
            if at(o, place, None, who, follow) is None:
                return f, True
            if n >= 2 and time.monotonic() - begun > 20:
                return None, False
        return None, True
    finally:
        bpy.app.handlers.frame_change_post.remove(look)
        sc.frame_set(was[0], subframe=was[1])
