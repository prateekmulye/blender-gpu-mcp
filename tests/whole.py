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


def motion(x):
    a = x.animation_data
    return None if a is None else [a.action.name if a.action else None, [(d.data_path, d.array_index, d.driver.expression) for d in a.drivers], [t.name for t in a.nla_tracks]]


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
    """The material each face wears, by what it is and not by its place in the list."""
    me = o.data
    at = np.zeros(len(me.polygons), np.int32)
    me.polygons.foreach_get("material_index", at)
    names = [(str(m.get("bgmcp_part", "")).partition("/mat.")[2] or m.name) if m else None for m in (s.material for s in o.material_slots)]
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
    elif o.type == "LIGHT":
        out["lamp"], out["lamp own"] = settings(o.data), own(o.data)
    return out


def scene(**k):
    """Every object that is in the scene, by its part or else its name. A copy goes by its name, whether it still has the mark of its part or not."""
    bpy.context.view_layer.update()
    out, names = {}, {o.name for o in bpy.context.scene.objects}
    for o in bpy.context.scene.objects:
        part = str(o.get("bgmcp_part", "")).partition("/")[2]
        out[part if part and not (bare(o.name) != o.name and bare(o.name) in names and bpy.data.objects[bare(o.name)].get("bgmcp_part") == o["bgmcp_part"]) else "!" + o.name] = whole(o, **k)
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
