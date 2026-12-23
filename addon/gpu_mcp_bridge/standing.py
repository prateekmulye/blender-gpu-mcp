"""Plants of a layer as objects of their own, for the time a file is written.

A layer keeps its plants as points that geometry nodes turn into copies. Game formats have no such thing, so the
exporter leaves out every one of them without a word. Here each plant becomes a node that shares its plant's mesh and
is named after its number, which stays the same when the layer changes: a game can refer to one tree by name."""
import bpy
import mathutils
import numpy as np

MOST = 2000  # plants of one layer; an engine draws more than that better with its own grass


def _sources(o):
    """The collection a layer picks its plants from, in the order of their numbers."""
    for md in o.modifiers:
        if md.type == "NODES" and md.node_group and md.show_viewport:
            for nd in md.node_group.nodes:
                s = nd.inputs.get("Collection") if nd.bl_idname == "GeometryNodeCollectionInfo" else None
                if s is not None and s.default_value is not None:
                    return sorted(s.default_value.objects, key=lambda q: q.name)
    return []


def _base(m):
    """The node a material's colour comes from, and where it goes in. (None, None) if it is one plain colour."""
    if m is not None and m.node_tree:
        for nd in m.node_tree.nodes:
            if nd.type == "BSDF_PRINCIPLED" and nd.inputs["Base Color"].is_linked:
                return nd.inputs["Base Color"].links[0].from_node, nd.inputs["Base Color"]
    return None, None


def _for_games(me, born, looks):
    """Stones mix bare rock and moss by which way a face looks, which no game format can say: a mesh with that mix as
    its colour. Any other mesh is given back as it is."""
    m = me.materials[0] if len(me.materials) == 1 else None
    have = me.color_attributes
    source, _ = _base(m)
    if source is None or source.type != "MIX" or source.blend_type != "MIX" or not {"tint", "cover"} <= set(have.keys()):
        return me
    corner = np.empty(len(me.loops), np.int32)
    me.loops.foreach_get("vertex_index", corner)

    def colour(name):
        a = np.empty(len(have[name].data) * 4, np.float32)
        have[name].data.foreach_get("color", a)
        return a.reshape(-1, 4)[corner] if have[name].domain == "POINT" else a.reshape(-1, 4)
    up = np.empty(len(corner) * 3, np.float32)
    me.corner_normals.foreach_get("vector", up)
    grown = np.clip((up[2::3] - 0.53) / 0.27, 0, 1)[:, None]  # where the material's own mix lies, without its noise
    mixed = colour("tint") * (1 - grown) + colour("cover") * grown
    c = me.copy()
    born.append(c)
    c.name = f"{me.name} for games"
    for k in ("tint", "cover"):
        c.color_attributes.remove(c.color_attributes[k])
    c.color_attributes.new("tint", "FLOAT_COLOR", "CORNER").data.foreach_set("color", mixed.ravel())
    c.color_attributes.active_color_name = "tint"
    if m.name not in looks:
        look = looks[m.name] = m.copy()
        born.append(look)
        look.name = f"{m.name} for games"
        nt = look.node_tree
        tint = nt.nodes.new("ShaderNodeVertexColor")
        tint.layer_name = "tint"
        nt.links.new(tint.outputs[0], _base(look)[1])
    c.materials[0] = looks[m.name]
    return c


def _white(objects, doc):
    """Materials whose colour the file could not carry."""
    lost = []
    there = {m.get("name"): m.get("pbrMetallicRoughness", {}) for m in doc.get("materials", [])}
    for m in dict.fromkeys(s.material for o in objects for s in o.material_slots):
        source, _ = _base(m)
        if source is None or m.name not in there or {"baseColorTexture", "baseColorFactor"} & set(there[m.name]):
            continue
        if source.type not in ("ATTRIBUTE", "VERTEX_COLOR", "TEX_IMAGE", "RGB") and not (source.type == "MIX" and source.blend_type == "MULTIPLY"):
            lost.append(m.name)
    return lost


def _layers(names):
    sc = bpy.context.scene
    return [o for o in sc.objects if o.type == "MESH" and o.get("bgmcp_scatter") is not None and "variant" in o.data.attributes
            and (o.name in names if names else o.visible_get())]


def _stand(o, born, arrays, looks):
    """Put every plant of a layer into the scene as an object."""
    levels = int(o["bgmcp_scatter"]["levels"])
    src = _sources(o)
    pos, variant, grow, turn = arrays(o)
    ids = np.arange(len(pos), dtype=np.int32)
    if "id" in o.data.attributes:
        o.data.attributes["id"].data.foreach_get("value", ids)
    dg, shape, out = bpy.context.evaluated_depsgraph_get(), {}, []
    back = o.matrix_world.inverted()
    for i, k in enumerate(variant.tolist()):
        s = src[k * levels]
        if "bgmcp_leaf" in s:  # a near tree has a million leaf faces; a game gets the one that is drawn far away
            s = src[k * levels + levels - 1]
        if s.type != "MESH":
            c = s.copy()  # a linked asset is shown again
        else:
            if s.name not in shape:
                me = s.data
                if s.modifiers:
                    me = bpy.data.meshes.new_from_object(s.evaluated_get(dg), preserve_all_data_layers=True, depsgraph=dg)
                    me.name = s.name
                    born.append(me)
                shape[s.name] = _for_games(me, born, looks)
            c = bpy.data.objects.new("plant", shape[s.name])
        born.append(c)
        c.name = f"{o.name[:48]} {ids[i]}"
        bpy.context.scene.collection.objects.link(c)
        c.parent = o
        c.matrix_parent_inverse.identity()
        c.matrix_basis = back @ mathutils.Matrix.LocRotScale(pos[i], mathutils.Quaternion(turn[i]), [float(grow[i])] * 3) @ s.matrix_basis
        out.append(c)
    return out


def with_plants(op, arrays, read):
    """The same export, with the plants of every layer in it. A layer too dense for that is named in the answer, and so
    is a material that comes out white."""
    def run(args):
        names = args.get("objects") or None
        born, plants, left, mine, looks = [], {}, {}, {}, {}
        try:
            for o in _layers(names):
                n = len(o.data.vertices)
                if n > MOST or not n or not _sources(o):
                    if n:
                        left[o.name] = n
                    continue
                made = [c.name for c in _stand(o, born, arrays, looks)]
                plants[o.name] = n
                mine.update((k, o.name) for k in made)
                if names:
                    names = names + made
            bpy.context.view_layer.update()
            got = op({**args, "objects": names} if names else args)
            sc = bpy.context.scene
            white = _white([o for o in sc.objects if not names or o.name in names], read(got["output"])[0])
        finally:
            for x in reversed(born):
                (bpy.data.objects if isinstance(x, bpy.types.Object) else bpy.data.meshes if isinstance(x, bpy.types.Mesh) else bpy.data.materials).remove(x)
        if plants:
            got["stats"]["objects"] = [n for n in got["stats"]["objects"] if n not in mine]
            got["stats"]["plants"] = plants
            said = [w.split(": ", 1) for w in got.get("warnings", [])]
            got["warnings"] = list(dict.fromkeys(": ".join([mine.get(w[0], w[0]), *w[1:]]) for w in said))  # once for a layer, not for every tree
            if not got["warnings"]:
                del got["warnings"]
        if left:
            got["stats"]["left_out"] = left
            got["warnings"] = got.get("warnings", []) + [f"{k} is not in the file: {n} plants, and an export carries up to {MOST} of a layer. Let the engine plant it, or make it sparser" for k, n in left.items()]
        if white:
            got["warnings"] = got.get("warnings", []) + [f"{k} comes out white: its colour is worked out by nodes, which a game file cannot carry. surface_bake turns it into a picture" for k in white]
        return got
    return run
