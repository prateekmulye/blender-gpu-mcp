"""Rings on water where something touches it.

A list of touches (where, at which frame, how hard) is one small object of loose points. Every water surface of the world has
a modifier that turns those points into spreading rings for whatever frame is shown, so no frame needs the ones before it, and
the points and their numbers can be edited by hand. The touches are given, or read from the way an object moves."""
import math

import bpy
import numpy as np

from . import editable_math as M
from . import ops_editable as E
from . import ops_worlds as W
from .ops import OpError

NAME = "Rings on water"
HOME = "rings on water"  # no item can have this name, for it has spaces
MOST = 256
LIFE = 9.0  # seconds until a ring is gone


def level_at(flow, x, y):
    """The height of the water at places, -inf on dry land."""
    top = np.full(len(x), -np.inf)
    for w in flow:
        if w["kind"] != "none":
            d, level = M.shore_of(w, x, y, 1.0)
            top = np.where(d < 0, np.maximum(top, level), top)
    return top


class _Still:
    """The scene at other frames, and then exactly as it was, also where something was moved without a key."""

    def __enter__(self):
        self.sc = E._scene()
        self.at = self.sc.frame_current, self.sc.frame_subframe
        self.was = []
        for o in self.sc.objects:
            if o.animation_data is not None or o.constraints or o.rigid_body is not None:
                self.was.append((o, o.matrix_basis.copy()))
            if o.pose is not None:
                self.was += [(b, b.matrix_basis.copy()) for b in o.pose.bones]
        return self

    def __exit__(self, *_):
        self.sc.frame_set(self.at[0], subframe=self.at[1])
        for o, m in self.was:
            if o.matrix_basis != m:
                o.matrix_basis = m


def watch(spec, name, frames):
    """The touches of an object: where parts of it go through the surface, and along its way while it moves in it."""
    o = bpy.data.objects.get(name)
    if o is None:
        raise OpError(f"there is no object named {name!r} to watch for rings")
    flow = M.waters(spec)
    sc = E._scene()
    first, last = frames or (sc.frame_start, sc.frame_end)
    if last - first > 5000:
        raise OpError("rings watches at most 5000 frames; give frames [first, last]")
    fps = sc.render.fps / sc.render.fps_base
    out, busy, was, before = [], {}, None, None
    with _Still():
        for f in range(int(first), int(last) + 1):
            sc.frame_set(f)
            dg = bpy.context.evaluated_depsgraph_get()
            e = o.evaluated_get(dg)
            me = e.to_mesh() if o.type in ("MESH", "CURVE", "SURFACE", "FONT", "META") else None
            if me is None or not len(me.vertices):
                co = np.array([e.matrix_world.translation], float)
            else:
                co = np.empty(len(me.vertices) * 3, np.float32)
                me.vertices.foreach_get("co", co)
                m = np.array(e.matrix_world)
                co = co.reshape(-1, 3)[::max(1, len(me.vertices) // 3000)].astype(float) @ m[:3, :3].T + m[:3, 3]
            if me is not None:
                e.to_mesh_clear()
            over = co[:, 2] - level_at(flow, co[:, 0], co[:, 1])
            if was is not None and len(was) == len(over):
                move = (co - before) * fps
                through = np.isfinite(over) & np.isfinite(was) & ((over < 0) != (was < 0))
                hard = np.abs(move[:, 2])
                slide = np.hypot(move[:, 0], move[:, 1])
                wade = np.isfinite(over) & (np.abs(over) < 0.06) & (slide > 0.25)
                for kind, hit, force, rest in (("through", through, 0.25 + hard / 4, 0.25), ("wade", wade, 0.12 + slide / 12, 0.35)):
                    k = np.flatnonzero(hit)
                    if not len(k):
                        continue
                    cell = np.floor(co[k, :2] / 0.7).astype(int)
                    _, which = np.unique(cell, axis=0, return_inverse=True)
                    for c in range(which.max() + 1):
                        mine = k[which.ravel() == c]
                        at = co[mine, :2].mean(0)
                        key = tuple(np.floor(at / 0.7).astype(int))
                        if any(f - busy.get((k2, key[0] + a, key[1] + b), -1e9) < rest * fps for k2 in {"through", kind} for a in (-1, 0, 1) for b in (-1, 0, 1)):
                            continue
                        busy[(kind, *key)] = f
                        out.append([round(float(at[0]), 3), round(float(at[1]), 3), f, round(float(np.clip(force[mine].max(), 0.1, 1.5)), 3)])
            was, before = over, co
    return sorted(sorted(out, key=lambda q: -q[3])[:MOST], key=lambda q: (q[2], q[0], q[1])), len(out)


def carrier(spec, row):
    """The points of one list of touches, each on the water's surface."""
    d = np.array(row["drops"], float).reshape(-1, 4)
    top = level_at(M.waters(spec), d[:, 0], d[:, 1])
    wet = np.isfinite(top)
    d, top = d[wet], top[wet]
    at = [round(float(v), 3) for v in (*(d[:, :2].mean(0) if len(d) else spec["center"]), top.max() if len(d) else 0)]
    return {"co": (np.column_stack([d[:, :2], top]) - at).astype(np.float32).reshape(-1, 3), "loops": np.zeros(0, np.int32), "sizes": np.zeros(0, np.int32), "slot": np.zeros(0, np.int32),
            "mats": [], "smooth": False, "at": at, "frame": d[:, 2].astype(np.float32), "force": (d[:, 3] * row["strength"]).astype(np.float32)}


def _tree(name, fps, col):
    nt = bpy.data.node_groups.new(name, "GeometryNodeTree")
    nt.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    for label, value, hi in (("Height", 0.07, 5.0), ("Speed", 0.8, 50.0), ("Ring spacing", 0.7, 50.0), ("Fades after", 1.6, 60.0)):
        s = nt.interface.new_socket(label, in_out="INPUT", socket_type="NodeSocketFloat")
        s.default_value, s.min_value, s.max_value = value, 0.0 if label == "Height" else 0.01, hi
    nt.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    gin, gout = nt.nodes.new("NodeGroupInput"), nt.nodes.new("NodeGroupOutput")
    node = lambda kind, inputs=None, **props: W._node(nt, kind, inputs, **props)
    sum_ = lambda op, a, b=None, c=None: W._math(nt, op, a, b, c)

    def attr(n):
        nd = node("GeometryNodeInputNamedAttribute", {"Name": n}, data_type="FLOAT")
        return next(s for s in nd.outputs if s.enabled and s.name == "Attribute")
    info = node("GeometryNodeCollectionInfo", {"Collection": col}, transform_space="RELATIVE")
    points = node("GeometryNodeRealizeInstances", {"Geometry": info.outputs[0]}).outputs[0]
    now = sum_("DIVIDE", node("GeometryNodeInputSceneTime").outputs["Frame"], fps)
    age = sum_("SUBTRACT", now, sum_("DIVIDE", attr("frame"), fps))
    gone = sum_("MAXIMUM", sum_("LESS_THAN", age, 0.0), sum_("GREATER_THAN", age, LIFE))
    alive = node("GeometryNodeDeleteGeometry", {"Geometry": points, "Selection": gone}, domain="POINT").outputs[0]
    many = node("GeometryNodeAttributeDomainSize", {"Geometry": alive}, component="MESH").outputs["Point Count"]
    start, end = nt.nodes.new("GeometryNodeRepeatInput"), nt.nodes.new("GeometryNodeRepeatOutput")
    start.pair_with_output(end)
    end.repeat_items.clear()
    end.repeat_items.new("FLOAT", "Sum")
    nt.links.new(many, start.inputs["Iterations"])
    here = node("GeometryNodeInputPosition").outputs[0]

    def of(value, kind):
        nd = node("GeometryNodeSampleIndex", {"Geometry": alive, "Index": start.outputs["Iteration"]}, data_type=kind, domain="POINT")
        nt.links.new(value, next(s for s in nd.inputs if s.enabled and s.name == "Value"))
        return next(s for s in nd.outputs if s.enabled)
    off = node("ShaderNodeVectorMath", {0: here, 1: of(here, "FLOAT_VECTOR")}, operation="SUBTRACT").outputs[0]
    flat = node("ShaderNodeVectorMath", {0: off, 1: (1, 1, 0)}, operation="MULTIPLY").outputs[0]
    far = node("ShaderNodeVectorMath", {0: flat}, operation="LENGTH").outputs["Value"]
    old = of(age, "FLOAT")
    back = sum_("SUBTRACT", far, sum_("MULTIPLY", old, gin.outputs["Speed"]))  # metres ahead of the first ring
    wide = sum_("MULTIPLY", gin.outputs["Ring spacing"], sum_("ADD", 0.6, sum_("MULTIPLY", old, 0.45)))
    train = sum_("DIVIDE", sum_("ADD", back, wide), wide)
    shape = sum_("EXPONENT", sum_("MULTIPLY", sum_("MULTIPLY", train, train), -1.0))
    wave = sum_("COSINE", sum_("MULTIPLY", sum_("DIVIDE", back, gin.outputs["Ring spacing"]), math.tau))
    fade = sum_("EXPONENT", sum_("DIVIDE", sum_("MULTIPLY", old, -1.0), gin.outputs["Fades after"]))
    wake = sum_("MINIMUM", sum_("MULTIPLY", old, 5.0), 1.0)
    one = sum_("MULTIPLY", sum_("MULTIPLY", sum_("MULTIPLY", shape, wave), sum_("MULTIPLY", fade, wake)), of(attr("force"), "FLOAT"))
    nt.links.new(sum_("ADD", start.outputs["Sum"], one), end.inputs["Sum"])
    edge = sum_("MINIMUM", sum_("MULTIPLY", attr("depth"), 5.0), 1.0)  # still at the shore, so the water never leaves its bank
    lift = node("ShaderNodeCombineXYZ", {2: sum_("MULTIPLY", sum_("MULTIPLY", end.outputs["Sum"], edge), gin.outputs["Height"])}).outputs[0]
    nt.links.new(node("GeometryNodeSetPosition", {"Geometry": gin.outputs[0], "Offset": lift}).outputs[0], gout.inputs[0])
    return nt


def fit(p, there, surfaces):
    """After a change: every water surface has the modifier while there are rings, and none when there are not. One that was taken off by hand stays off."""
    rows = [f"{r['id']}.touches" for r in p.spec["rings"]]
    have = [there[i][0] for i in rows if len(there.get(i, ())) == 1]
    tag = f"{p.wid}/in.{HOME}"
    col = next((c for c in bpy.data.collections if c.get(E.TAG) == tag), None)
    waters = [there[i][0] for i in surfaces if len(there.get(i, ())) == 1 and there[i][0].type == "MESH"]
    mine = lambda o: next((m for m in o.modifiers if m.type == "NODES" and m.node_group is not None and m.node_group.get(E.TAG) == tag), None)
    if not have:
        for o in waters:
            m = mine(o)
            if m is not None or "bgmcp_rings" in o:
                _off(p, o, m)
        return
    tree = next((t for t in bpy.data.node_groups if t.get(E.TAG) == tag), None)
    if tree is None:
        sc = E._scene()
        tree = _tree(f"{p.world} rings"[:63], sc.render.fps / sc.render.fps_base, col)
        p.born.append(("node_groups", tree))
        tree[E.TAG] = tag
    for o in waters:
        if mine(o) is None and "bgmcp_rings" not in o:
            m = o.modifiers.new(NAME, "NODES")
            m.node_group = tree
            o["bgmcp_rings"] = 1
            p.back.append(lambda o=o, m=m: (o.modifiers.remove(m), o.__delitem__("bgmcp_rings")))


def _off(p, o, m):
    if m is not None:
        keep = {s.identifier: getattr(m.properties.inputs, s.identifier).value for s in m.node_group.interface.items_tree if s.item_type == "SOCKET" and s.in_out == "INPUT" and s.socket_type == "NodeSocketFloat"}
        tree, name, place = m.node_group, m.name, list(o.modifiers).index(m)
        o.modifiers.remove(m)

        def again():
            n = o.modifiers.new(name, "NODES")
            n.node_group = tree
            for k, v in keep.items():
                getattr(n.properties.inputs, k).value = v
            o.modifiers.move(len(o.modifiers) - 1, place)
        p.back.append(again)
    if "bgmcp_rings" in o:
        del o["bgmcp_rings"]
        p.back.append(lambda: o.__setitem__("bgmcp_rings", 1))
