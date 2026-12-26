"""Everything there is to say about an object, so that a test sees whatever was lost or changed. Not a suite of its own."""
import hashlib
import re

import bpy
import numpy as np

SKIP = {"rna_type", "name", "matrix_world", "matrix_local", "matrix_basis", "matrix_parent_inverse", "bound_box", "dimensions", "is_updated", "is_updated_data", "tag", "session_uid", "active_material", "active_material_index", "active_shape_key_index",
        "select", "users", "is_evaluated", "original", "location", "rotation_euler", "rotation_quaternion", "rotation_axis_angle", "delta_location", "delta_rotation_euler", "delta_rotation_quaternion", "delta_scale", "scale", "is_active", "show_expanded", "is_override_data", "persistent_uid", "execution_time"}
OURS = ("bgmcp",)


def short(v):
    return hashlib.sha256(v if isinstance(v, bytes) else repr(v).encode()).hexdigest()[:12]


def bare(name):
    return re.sub(r"\.\d{3}$", "", name)


def settings(x, skip=()):
    """Every plain setting of anything in Blender, by name."""
    out = {}
    for q in x.bl_rna.properties:
        k = q.identifier
        if k in SKIP or k in skip or k.startswith("bl_") or q.type == "COLLECTION" or q.is_readonly and q.type != "POINTER":
            continue
        try:
            v = getattr(x, k)
        except Exception:
            continue
        if q.type == "POINTER":
            if isinstance(v, bpy.types.ID) and k != "data":
                out[k] = v.name
        elif getattr(q, "is_array", False):
            out[k] = [round(float(a), 5) for a in np.ravel([list(r) if hasattr(r, "__len__") else r for r in v])]
        else:
            out[k] = round(v, 6) if isinstance(v, float) else sorted(v) if isinstance(v, set) else v
    return out


def own(x):
    return {k: short(repr(v.to_dict() if hasattr(v, "to_dict") else v.to_list() if hasattr(v, "to_list") else v)) for k, v in x.items() if not k.startswith(OURS) and k != "cycles"}


def curves(act):
    """Every key of an action, whichever way this Blender files them."""
    own = [act.fcurves] if hasattr(act, "fcurves") else [b.fcurves for a in act.layers for s in a.strips for b in s.channelbags]
    return [(f.data_path, f.array_index, f.extrapolation, [(k.interpolation, *(round(v, 5) for p in (k.co, k.handle_left, k.handle_right) for v in p)) for k in f.keyframe_points]) for fs in own for f in fs]


def motion(x):
    a = x.animation_data
    if a is None:
        return None
    strips = [(t.name, t.mute, [(s.name, s.frame_start, s.frame_end, s.blend_type, short(curves(s.action)) if s.action else None) for s in t.strips]) for t in a.nla_tracks]
    drivers = [(d.data_path, d.array_index, d.driver.type, d.driver.expression, [(v.name, v.type, [(t.id.name if t.id else None, t.data_path, t.transform_type) for t in v.targets]) for v in d.driver.variables]) for d in a.drivers]
    return [a.action.name if a.action else None, short(curves(a.action)) if a.action else None, drivers, strips]


def look(m, deep=True):
    """What a material or a sky is made of: its nodes, their values and their links."""
    t = m if isinstance(m, bpy.types.NodeTree) else m.node_tree
    out = [settings(m, ("node_tree",))] if t is not m else []
    if t is None:
        return short(out)
    val = lambda i: None if not hasattr(i, "default_value") else i.default_value.name if isinstance(i.default_value, bpy.types.ID) else [round(v, 5) for v in i.default_value] if hasattr(i.default_value, "__len__") and not isinstance(i.default_value, str) else round(i.default_value, 5) if isinstance(i.default_value, float) else str(i.default_value)
    for n in sorted(t.nodes, key=lambda n: n.name):
        inside = getattr(n, "node_tree", None)
        ramp = getattr(n, "color_ramp", None)
        out.append((n.name, n.type, {k: v for k, v in settings(n, ("location_absolute", "width", "height", "node_tree", "parent", "internal_links", "color_ramp")).items()}, [(i.name, val(i)) for i in n.inputs], [val(i) for i in n.outputs],
                    look(inside, False) if inside and deep else None, [(round(e.position, 5), [round(c, 5) for c in e.color]) for e in ramp.elements] if ramp else None))
    return short([out, sorted((q.from_node.name, q.from_socket.identifier, q.to_node.name, q.to_socket.identifier) for q in t.links)])


def _values(a):
    n = len(a.data)
    if not n:
        return []
    field = next(f for f in a.data[0].bl_rna.properties if f.identifier in ("vector", "color", "value"))
    if field.type == "STRING":
        return [x.value for x in a.data]
    v = np.empty(n * (field.array_length or 1), np.float32)
    a.data.foreach_get(field.identifier, v)
    return v.tobytes()


def wears(o):
    """The material each face wears, by its name and not by its place in the list. A copy of one has all its marks, and another name."""
    me = o.data
    at = np.zeros(len(me.polygons), np.int32)
    me.polygons.foreach_get("material_index", at)
    names = [m.name if m else None for m in (s.material for s in o.material_slots)]
    return [names[i] if i < len(names) else None for i in at.tolist()]


def mesh(o):
    me, out = o.data, {}
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", co)
    loops, sizes = np.empty(len(me.loops), np.int32), np.empty(len(me.polygons), np.int32)
    me.loops.foreach_get("vertex_index", loops)
    me.polygons.foreach_get("loop_total", sizes)
    out["points"], out["faces"] = short(co.tobytes()), short(loops.tobytes() + sizes.tobytes())
    out["worn"] = short(wears(o))
    out["looks"] = short(sorted({(s.material.name, look(s.material)) for s in o.material_slots if s.material}))
    for a in me.attributes:
        if a.name not in ("position", "material_index", ".edge_verts", ".corner_vert", ".corner_edge") and not a.name.startswith((".select", ".uv_select", ".hide")):
            out["attribute " + a.name] = short(repr((a.data_type, a.domain, _values(a))))
    out["weights"] = short([(g.name, sorted((v.index, round(w.weight, 5)) for v in me.vertices for w in v.groups if w.group == g.index)) for g in o.vertex_groups]) if o.vertex_groups else None
    if me.shape_keys:
        out["keys"] = short([(b.name, b.value, [round(c, 5) for p in b.data for c in p.co]) for b in me.shape_keys.key_blocks])
    for k, v in settings(me, ("shape_keys", "is_editmode", "auto_texspace", "texspace_location", "texspace_size")).items():
        out["mesh." + k] = v
    out["mesh own"], out["mesh name"] = own(me), bare(me.name)
    return out


def whole(o, names=True):
    """All of an object. Without names: what it is, and not what it is called or where it is filed."""
    out = {"place": short(np.array(o.matrix_basis, np.float32).tobytes() + repr((o.rotation_mode, [round(v, 5) for v in (*o.delta_location, *o.delta_rotation_euler, *o.delta_scale)])).encode()), **settings(o, () if names else ("parent",))}
    out["own"], out["motion"], out["hidden here"] = own(o), motion(o), o.hide_get() if o.name in bpy.context.view_layer.objects else None
    out["modifiers"] = [(m.name, m.type, settings(m), m.node_group.name if m.type == "NODES" and m.node_group else None) for m in o.modifiers] if names else [(bare(m.name), m.type) for m in o.modifiers]
    out["constraints"] = [(c.name, c.type, settings(c)) for c in o.constraints]
    if names:
        out["name"], out["filed"], out["hangs on it"] = o.name, sorted(c.name for c in o.users_collection), sorted(c.name for c in o.children if c.users_scene)
    if o.type == "MESH":
        out.update(mesh(o))
        out["slots"] = [(q.link, q.material.name if q.material else None) for q in o.material_slots] if names else None
    elif o.type == "CAMERA":
        out["camera"], out["focus"], out["camera own"], out["camera motion"] = settings(o.data), settings(o.data.dof), own(o.data), motion(o.data)
    elif o.type == "LIGHT":
        out["lamp"], out["lamp own"] = settings(o.data), own(o.data)
    return out


def scene(**k):
    """Every object that is in the scene, by its part or else its name. A copy goes by its name, whether it still has the mark of its part or not."""
    bpy.context.view_layer.update()
    here = list(bpy.context.scene.objects)
    parts = {}
    for o in here:
        parts.setdefault(str(o.get("bgmcp_part", "")).partition("/")[2], []).append(o)
    out = {}
    for part, same in parts.items():
        names = {o.name for o in same}
        first = [o for o in same if not (bare(o.name) != o.name and bare(o.name) in names)]  # the others are called after it
        for o in same:
            out[part if part and [o] == first else "!" + o.name] = whole(o, **k)
    w = bpy.context.scene.world
    out["the sky"] = {"name": bare(w.name), "look": look(w), "own": own(w), "motion": motion(w), "settings": settings(w)} if w else {}
    if k.get("names", True):  # what else somebody made: other scenes, and groups of nodes with what they point at
        for s in bpy.data.scenes:
            if s != bpy.context.scene:
                out[f"scene {s.name}"] = {o.name: whole(o, **k) for o in s.collection.all_objects}
        for t in bpy.data.node_groups:
            if not any(x.startswith(OURS) for x in t.keys()):
                out[f"nodes {t.name}"] = {"look": look(t, False)}
    return out


def differs(a, b, most=12):
    """What is not the same between two scenes, in words."""
    out = []
    for i in sorted(a.keys() | b.keys()):
        if i not in a or i not in b:
            out.append(f"{i} is {'new' if i not in a else 'gone'}")
        elif a[i] != b[i]:
            x, y = a[i], b[i]
            out.append(f"{i}: " + ", ".join(k for k in sorted(x.keys() | y.keys()) if x.get(k) != y.get(k)))
    return out[:most] + [f"and {len(out) - most} more"] * (len(out) > most)
