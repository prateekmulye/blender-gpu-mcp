"""A correction of the picture and of nothing else: brighter, darker, more or less colour, or a tint inside a soft circle.

It is one node at the end of the compositor, with sliders an artist can use. Outside its circle the mask is zero, so
those pixels keep their numbers. Given a thing in the scene to follow, its circle is keyed to where that thing is in
the picture. Nothing in the scene moves. No eval, no exec, no network.
"""

import bpy
import numpy as np

from .ops import OpError

TREE = "Picture fix"
MADE = "bgmcp_picture_fix"
SOCKETS = (("Center", "NodeSocketVector", (.5, .5, 0), "Place in the picture: 0 to 1 from the left and from the bottom"), ("Radius", "NodeSocketFloat", .1, "Of the picture's width"),
           ("Softness", "NodeSocketFloat", .5, "How much of the radius fades out"), ("Exposure", "NodeSocketFloat", 0.0, "In stops"), ("Saturation", "NodeSocketFloat", 1.0, "1 leaves the colour as it is"),
           ("Tint", "NodeSocketColor", (1, 1, 1, 1), "White leaves the colour as it is"))


def _tree():
    for t in bpy.data.node_groups:
        if t.get(MADE) == 1 and t.library is None and [i.name for i in t.interface.items_tree if i.in_out == "INPUT"][1:] == [s[0] for s in SOCKETS]:
            return t
    t = bpy.data.node_groups.new(TREE, "CompositorNodeTree")
    t[MADE] = 1
    t.interface.new_socket("Image", in_out="INPUT", socket_type="NodeSocketColor")
    t.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    for name, kind, start, says in SOCKETS:
        t.interface.new_socket(name, in_out="INPUT", socket_type=kind, description=says).default_value = start

    def node(kind, x, y=0, **k):
        n = t.nodes.new(kind)
        n.location = (x, y)
        for a, b in k.items():
            setattr(n, a, b)
        return n
    link, gi, go = t.links.new, node("NodeGroupInput", -1100), node("NodeGroupOutput", 700)
    # The distance from the middle of the circle, in widths of the picture.
    at, info = node("CompositorNodeImageCoordinates", -850, -250), node("CompositorNodeImageInfo", -850, -450)
    link(gi.outputs["Image"], at.inputs[0])
    link(gi.outputs["Image"], info.inputs[0])
    middle, off, size, far = (node("ShaderNodeVectorMath", x, y, operation=op) for x, y, op in ((-650, -450, "MULTIPLY"), (-450, -300, "SUBTRACT"), (-650, -650, "DOT_PRODUCT"), (-250, -300, "LENGTH")))
    link(gi.outputs["Center"], middle.inputs[0])
    link(info.outputs["Dimensions"], middle.inputs[1])
    link(at.outputs["Pixel"], off.inputs[0])
    link(middle.outputs[0], off.inputs[1])
    link(info.outputs["Dimensions"], size.inputs[0])
    size.inputs[1].default_value = (1, 0, 0)
    link(off.outputs[0], far.inputs[0])
    reach, inner, keep = node("ShaderNodeMath", -450, -550, operation="MULTIPLY"), node("ShaderNodeMath", -250, -600, operation="MULTIPLY"), node("ShaderNodeMath", -450, -750, operation="SUBTRACT")
    link(gi.outputs["Radius"], reach.inputs[0])
    link(size.outputs["Value"], reach.inputs[1])
    keep.inputs[0].default_value = 0.9999  # a hard edge still needs two different ends
    link(gi.outputs["Softness"], keep.inputs[1])
    keep.use_clamp = True
    link(reach.outputs[0], inner.inputs[0])
    link(keep.outputs[0], inner.inputs[1])
    mask = node("ShaderNodeMapRange", -50, -400, interpolation_type="SMOOTHSTEP")
    link(far.outputs["Value"], mask.inputs["Value"])
    link(inner.outputs[0], mask.inputs["From Min"])
    link(reach.outputs[0], mask.inputs["From Max"])
    mask.inputs["To Min"].default_value, mask.inputs["To Max"].default_value = 1, 0
    light, colour, tint, both = node("CompositorNodeExposure", -450, 100), node("CompositorNodeHueSat", -250, 100), node("ShaderNodeMix", 0, 100, data_type="RGBA", blend_type="MULTIPLY"), node("ShaderNodeMix", 400, data_type="RGBA")
    link(gi.outputs["Image"], light.inputs["Image"])
    link(gi.outputs["Exposure"], light.inputs["Exposure"])
    link(light.outputs[0], colour.inputs["Image"])
    link(gi.outputs["Saturation"], colour.inputs["Saturation"])

    def on(n, name, out=False):
        return next(s for s in (n.outputs if out else n.inputs) if s.name == name and s.enabled)
    on(tint, "Factor").default_value = 1
    link(colour.outputs[0], on(tint, "A"))
    link(gi.outputs["Tint"], on(tint, "B"))
    link(mask.outputs["Result"], on(both, "Factor"))
    link(gi.outputs["Image"], on(both, "A"))
    link(on(tint, "Result", True), on(both, "B"))
    link(on(both, "Result", True), go.inputs[0])
    return t


def _end(tree):
    """The socket the finished picture goes into."""
    outs = [n for n in tree.nodes if n.bl_idname == "NodeGroupOutput"]
    n = next((n for n in outs if n.is_active_output), outs[0] if outs else None)
    return next((s for s in n.inputs if s.type == "RGBA"), None) if n else None


def node_of(sc, ident):
    """The node of a correction: in the scene's compositor, or in one that a style has put its own around."""
    now = sc.compositing_node_group
    for t in [now, *(t for t in bpy.data.node_groups if t.bl_idname == "CompositorNodeTree" and t != now)]:
        for n in t.nodes if t is not None else ():
            if n.get(MADE) == ident:
                return n
    return None


def values(node):
    out = {}
    for name, kind, *_x in SOCKETS:
        v = node.inputs[name].default_value
        out[name] = [float(x) for x in v][:3] if kind != "NodeSocketFloat" else float(v)
    return out


def put(sc, ident, look, track):
    """Hang the node in front of the end of the compositor. track: frame -> (center, radius). Returns the node."""
    t = sc.compositing_node_group
    if t is None:
        t = bpy.data.node_groups.new("Picture", "CompositorNodeTree")
        t["bgmcp_picture_only"] = True
        t.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
        rl, go = t.nodes.new("CompositorNodeRLayers"), t.nodes.new("NodeGroupOutput")
        go.location = (900, 0)
        rl.scene, rl.layer = sc, next((v.name for v in sc.view_layers if v.use), sc.view_layers[0].name)
        t.links.new(rl.outputs["Image"], go.inputs[0])
        sc.compositing_node_group = t
    if t.library is not None:
        raise OpError(f"the compositor {t.name} is linked from another file, so nothing can be added to it here")
    end = _end(t)
    if end is None or not end.is_linked:
        raise OpError(f"the compositor {t.name} gives no picture, so there is nothing to correct. Look at its group output")
    before = end.links[0].from_socket
    n = t.nodes.new("CompositorNodeGroup")
    n.node_tree, n.name, n.label = _tree(), f"{TREE}: {ident}", f"{TREE}: {ident}"
    n[MADE] = ident
    n.location, n.width = (end.node.location.x - 60, end.node.location.y - 260), 200
    t.links.new(before, n.inputs["Image"])
    t.links.new(n.outputs[0], end)
    for k, v in look.items():
        n.inputs[k].default_value = (*v, 1) if k == "Tint" else v
    hang(n, track)
    bpy.context.view_layer.update()
    return n


def hang(n, track):
    """Key the circle to a track, and leave it where it belongs in this frame."""
    frames, now = sorted(track), bpy.context.scene.frame_current
    first = track[frames[0]]
    still = all(track[f] == first for f in frames)
    for f in frames[:1] if still else frames:
        n.inputs["Center"].default_value, n.inputs["Radius"].default_value = (*track[f][0], 0), track[f][1]
        if not still:
            n.inputs["Center"].keyframe_insert("default_value", frame=f)
            n.inputs["Radius"].keyframe_insert("default_value", frame=f)
    if not still and now in track:
        n.inputs["Center"].default_value, n.inputs["Radius"].default_value = (*track[now][0], 0), track[now][1]


def path(node, frames):
    """frame -> (center, radius) as the node has it now, with any keys that were moved by hand."""
    c, r = node.inputs["Center"], node.inputs["Radius"]
    keyed = {(q.data_path, q.array_index): q for _b, q in curves(node.id_data, node)}

    def at(s, i, f, now):
        q = keyed.get((s.path_from_id("default_value"), i))
        return float(np.float32(q.evaluate(f))) if q is not None else float(now)
    return {f: ((at(c, 0, f, c.default_value[0]), at(c, 1, f, c.default_value[1])), at(r, 0, f, r.default_value)) for f in frames}


def copies(sc, ident):
    """How many nodes carry this correction: an artist can duplicate one."""
    return sum(n.get(MADE) == ident for t in [sc.compositing_node_group] if t is not None for n in t.nodes)


def curves(tree, node):
    """(the list that holds it, F-curve) of every key on a node."""
    a = tree.animation_data
    if a is None or a.action is None:
        return []
    head, out = f'nodes["{bpy.utils.escape_identifier(node.name)}"]', []
    for layer in a.action.layers:
        for strip in layer.strips:
            for bag in strip.channelbags:
                out += [(bag.fcurves, c) for c in bag.fcurves if c.data_path.startswith(head)]
    return out


def take(sc, node):
    """Take the node out and join what was on both sides of it. A compositor made only for this goes too."""
    t = node.id_data
    source = node.inputs["Image"].links[0].from_socket if node.inputs["Image"].is_linked else None
    ends = [k.to_socket for k in node.outputs[0].links]
    for bag, c in curves(t, node):
        bag.remove(c)
    a, group = t.animation_data, node.node_tree
    if a is not None and a.action is not None and not any(s.channelbags and any(len(b.fcurves) for b in s.channelbags) for x in a.action.layers for s in x.strips):
        act = a.action
        t.animation_data_clear()
        if act.users == 0:
            bpy.data.actions.remove(act)
    t.nodes.remove(node)
    if source is not None:
        for e in ends:
            t.links.new(source, e)
    if group is not None and group.users == 0:
        bpy.data.node_groups.remove(group)
    if t.get("bgmcp_picture_only") and {n.bl_idname for n in t.nodes} == {"CompositorNodeRLayers", "NodeGroupOutput"} and len(t.nodes) == 2:
        if sc.compositing_node_group == t:
            sc.compositing_node_group = None
        if t.users == 0:
            bpy.data.node_groups.remove(t)
    bpy.context.view_layer.update()


def shape(sc):
    """What the compositor is made of, for telling that it was changed."""
    t = sc.compositing_node_group
    if t is None:
        return None
    return [t.name, sorted([n.name, n.bl_idname, n.mute] for n in t.nodes), sorted([k.from_node.name, k.from_socket.identifier, k.to_node.name, k.to_socket.identifier] for k in t.links)]
