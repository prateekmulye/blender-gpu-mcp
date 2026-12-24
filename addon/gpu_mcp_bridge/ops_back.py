"""Take back the last change of one object and keep everything that came later.

The session keeps saved scenes in the workspace's private .bgmcp folder. This looks
through them for the newest change of one object and gives back only what that change
touched, and only where nobody has changed it again since: later work wins, whoever
did it. Same rules as ops.py: bounded arguments, checks before changes."""

import hashlib
import os
import shutil

import bpy
import numpy as np

from .ops import OpError, _choice, _name, _obj, _scene
from .ops_anim import _fcurves
from .ops_session import _session_file

WHAT = ("any", "place", "look", "shape", "settings", "motion")
PLACE = ("location", "scale", "delta_location", "delta_rotation_euler", "delta_rotation_quaternion", "delta_scale")
TURN = ("rotation_mode", "rotation_euler", "rotation_quaternion", "rotation_axis_angle")
HOME = {"OBJECT": "objects", "MATERIAL": "materials", "COLLECTION": "collections", "NODETREE": "node_groups", "TEXTURE": "textures",
        "IMAGE": "images", "CURVE": "curves", "MESH": "meshes", "ACTION": "actions"}
SKIP = {"name", "is_active", "show_expanded", "session_uid", "use_fake_user", "tag", "is_override_data", "select", "active_material_index"}


def _plain(v):
    if isinstance(v, bpy.types.ID):
        return (v.id_type, v.name)
    if isinstance(v, (str, bytes, int, float, bool)) or v is None:
        return v
    if isinstance(v, (set, frozenset)):
        return tuple(sorted(v))
    return tuple(_plain(x) for x in v)


def _simple(x):
    """The settings of one thing that are numbers, words, switches or other things of the scene."""
    out = {}
    for p in x.bl_rna.properties:
        if p.identifier in SKIP or p.is_readonly or p.type == "COLLECTION":
            continue
        try:
            v = getattr(x, p.identifier)
            if p.type != "POINTER" or v is None or isinstance(v, bpy.types.ID):
                out[p.identifier] = _plain(v)
        except (AttributeError, TypeError):
            continue  # a setting this Blender does not let anyone read here
    return out


def _put(x, name, value):
    if isinstance(value, tuple) and len(value) == 2 and value[0] in HOME and isinstance(value[1], str):
        value = _local(HOME[value[0]], value[1])
    now = getattr(x, name)
    setattr(x, name, set(value) if isinstance(now, (set, frozenset)) else value)


def _mesh(me):
    """A fingerprint of a mesh: points, faces, UVs and every other layer."""
    h = hashlib.blake2b(digest_size=16)
    for a in sorted(me.attributes, key=lambda a: a.name):
        # Selections and hidden parts are not the shape.
        if a.name.startswith((".select", ".hide", ".uv_select")):
            continue
        h.update(repr((a.name, a.domain, a.data_type, len(a.data))).encode())
        for field, kind in (("value", None), ("vector", "f"), ("color", "f")):
            if len(a.data) and hasattr(a.data[0], field):
                v = getattr(a.data[0], field)
                if isinstance(v, (str, bytes)):
                    h.update(repr([x.value for x in a.data]).encode())
                    break
                wide = len(v) if hasattr(v, "__len__") else 1
                many = [len(v[0])] if wide > 1 and hasattr(v[0], "__len__") else []
                buf = np.empty(len(a.data) * wide * (many[0] if many else 1), kind or ("f" if many or isinstance(v if wide == 1 else v[0], float) else "i"))
                a.data.foreach_get(field, buf)
                h.update(buf.tobytes())
                break
    starts = np.empty(len(me.polygons), "i")
    me.polygons.foreach_get("loop_start", starts)
    h.update(starts.tobytes())
    for k in me.shape_keys.key_blocks if me.shape_keys else ():
        co = np.empty(len(k.data) * 3, "f")
        k.data.foreach_get("co", co)
        h.update(repr((k.name, k.value, k.mute)).encode() + co.tobytes())
    return h.hexdigest()


def _nodes(mat):
    """{(node, input or setting): value} of a material, or None for one without nodes."""
    if not mat.node_tree:
        return None
    out = {}
    for n in mat.node_tree.nodes:
        out[n.name, "", ""] = n.bl_idname
        out |= {(n.name, "setting", k): v for k, v in _simple(n).items() if k not in ("location", "location_absolute", "width", "height", "hide", "parent", "label", "color", "use_custom_color")}
        out |= {(n.name, "input", s.identifier): _plain(s.default_value) for s in n.inputs if hasattr(s, "default_value")}
    out["links"] = tuple(sorted((l.from_node.name, l.from_socket.identifier, l.to_node.name, l.to_socket.identifier) for l in mat.node_tree.links))
    return out


def _motion(o):
    return tuple((f.data_path, f.array_index, tuple((*k.co, k.interpolation, *k.handle_left, *k.handle_right) for k in f.keyframe_points),
                  tuple(m.type for m in f.modifiers)) for f in sorted(_fcurves(o), key=lambda f: (f.data_path, f.array_index)))


def _state(o):
    """{(kind, setting): value}: everything about an object that a change can touch."""
    keyed = {f.data_path for f in _fcurves(o)}
    out = {("place", p): _plain(getattr(o, p)) for p in PLACE if p not in keyed}
    if not keyed & set(TURN):
        out["place", "rotation"] = tuple(_plain(getattr(o, p)) for p in TURN)
    out["place", "parent"] = (o.parent and o.parent.name, o.parent_type, o.parent_bone, tuple(map(tuple, o.matrix_parent_inverse)))
    out["settings", "hide_render"], out["settings", "hide_viewport"] = o.hide_render, o.hide_viewport
    out["look", "materials"] = tuple((s.link, s.material and s.material.name) for s in o.material_slots)
    for s in o.material_slots:
        if s.material:
            out["look", "material " + s.material.name] = _nodes(s.material)
    if o.type == "MESH":
        out["shape", "mesh"] = _mesh(o.data)
    elif o.data:
        out |= {("settings", k): v for k, v in _simple(o.data).items()}
    out["shape", "modifiers"] = tuple((m.name, m.type, tuple(_simple(m).items())) for m in o.modifiers)
    out["settings", "constraints"] = tuple((c.name, c.type, tuple(_simple(c).items())) for c in o.constraints)
    out["motion", "keys"] = _motion(o)
    return out


def _stack(holder, wanted, modifiers):
    """Make a list of modifiers or constraints what it was."""
    names = [w[0] for w in wanted]
    for x in [x for x in holder if x.name not in names or x.type != next(w[1] for w in wanted if w[0] == x.name)]:
        holder.remove(x)
    for i, (name, kind, settings) in enumerate(wanted):
        x = holder.get(name)
        if x is None:
            x = holder.new(name, kind) if modifiers else holder.new(kind)
            x.name = name
        holder.move(list(holder).index(x), i)
        now = _simple(x)
        for k, v in settings:
            if now.get(k) != v:
                _put(x, k, v)


def _own_data(o, old):
    """A local copy of what the object was made of, with the scene's own materials."""
    new = old.data.copy()
    for i, m in enumerate(old.data.materials):
        new.materials[i] = next((x for x in bpy.data.materials if m and x.name == m.name and not x.library), None)
    was, name = o.data, o.data.name
    o.data = new
    if was.users == 0:
        bpy.data.meshes.remove(was)
    new.name = name


def _give_back(o, old, key, value):
    """Set one part of the object to what it was. `old` is the object in the saved scene."""
    kind, what = key
    if key == ("place", "rotation"):
        for p, v in zip(TURN, value):
            setattr(o, p, v)
    elif key == ("place", "parent"):
        name, how, bone, inverse = value
        parent = _local("objects", name)
        o.parent, o.parent_type, o.parent_bone, o.matrix_parent_inverse = parent, how, bone, inverse
    elif kind == "place" or what in ("hide_render", "hide_viewport"):
        setattr(o, what, value)
    elif what == "materials":
        if len(value) != len(o.material_slots):
            raise OpError("it had another number of material slots")
        mine = [(link, _local("materials", name)) for link, name in value]
        for slot, (link, mat) in zip(o.material_slots, mine):
            slot.link, slot.material = link, mat
    elif kind == "look":
        mat = _local("materials", what[len("material "):])
        others = [x.name for x in _scene().objects if x != o and any(s.material == mat for s in x.material_slots)]
        if others:
            raise OpError(f"{others[0]} uses that material too, so it would change as well. Use set_material")
        now = _nodes(mat)
        if value is None or now is None or set(now) != set(value) or now["links"] != value["links"]:
            raise OpError("its nodes were rebuilt")
        for at, v in value.items():
            if at != "links" and at[1] and now[at] != v:
                node = mat.node_tree.nodes[at[0]]
                _put(node, at[2], v) if at[1] == "setting" else _put(next(s for s in node.inputs if s.identifier == at[2]), "default_value", v)
    elif what == "mesh":
        _own_data(o, old)
    elif what in ("modifiers", "constraints"):
        holder = getattr(o, what)
        is_now = _state(o)[key]
        try:
            _stack(holder, value, what == "modifiers")
        except Exception:
            _stack(holder, is_now, what == "modifiers")  # all of it or nothing
            raise
    elif kind == "motion":
        if not value:
            o.animation_data.action = None
            return
        action = old.animation_data.action.copy()
        ad = o.animation_data or o.animation_data_create()
        ad.action = action
        ad.action_slot = next(s for s in action.slots if s.identifier == old.animation_data.action_slot.identifier)
    else:
        _put(o.data, what, value)


def _local(home, name):
    if name is None:
        return None
    found = next((x for x in getattr(bpy.data, home) if x.name == name and not x.library), None)
    if found is None:
        raise OpError(f"{name} is no longer in the scene")
    return found


class _Saved:
    """One object as a saved scene holds it, linked in for the moment it is looked at."""

    def __init__(self, path, name):
        self.known, self.twin = {x.session_uid for x in bpy.data.libraries}, None
        if bpy.data.filepath and os.path.realpath(bpy.data.filepath) == path:  # after an undo this very file is the open one, and Blender will not link from it
            self.twin = path = path[:-len(".blend")] + ".look.blend"
            shutil.copyfile(bpy.data.filepath, path)
        with bpy.data.libraries.load(path, link=True) as (there, here):
            here.objects = [n for n in there.objects if n == name]
            self.names = set(there.objects)
        self.object = here.objects[0] if here.objects else None
        self.state = _state(self.object) if self.object else None

    def close(self):
        self.object = None
        for lib in [x for x in bpy.data.libraries if x.session_uid not in self.known]:
            bpy.data.libraries.remove(lib)
        if self.twin:
            os.remove(self.twin)
            self.twin = None


def _wear(o, slots):
    """Give an object these materials: [(link, material)]."""
    worn = o.data.materials
    while len(worn) > len(slots):
        worn.pop()
    while len(worn) < len(slots):
        worn.append(None)
    for slot, (link, mat) in zip(o.material_slots, slots):
        slot.link, slot.material = link, mat


def _short(v):
    if isinstance(v, float):
        return round(v, 5)
    if isinstance(v, tuple):
        return [_short(x) for x in v]
    return v


def _words(key, old, new):
    """[from, to] for a number or a word, and only the fact for what is too long to read."""
    if key == ("place", "parent"):
        return [old[0], new[0]]
    if key[0] in ("motion", "shape") or key[1] == "constraints" or key[1].startswith("material "):
        return "as it was"
    if key[1] == "rotation":
        i = 2 if new[0] == "QUATERNION" else 3 if new[0] == "AXIS_ANGLE" else 1
        return [_short(old[i]), _short(new[i])]
    return [_short(old), _short(new)]


def op_object_back(args):
    o = _obj(_name(args))
    what = _choice(args, "what", "any", WHAT)
    files = args.get("saves")
    if not isinstance(files, list) or not 1 <= len(files) <= 128:
        raise OpError("saves must list 1 to 128 saved scenes, oldest first")
    paths = [_session_file({"path": f}, True) for f in files]
    by_hand, mixed = ({i for i in args.get(k, []) if isinstance(i, int)} for k in ("by_hand", "mixed"))
    now = _state(o)
    after, before, newer = _Saved(paths[-1], o.name), None, set()
    try:
        for i in range(len(paths) - 2, -1, -1):
            before = _Saved(paths[i], o.name)
            if args.get("look") is True and after.state is not None and before.state is None:
                return {"name": o.name, "save": i, "made": True}  # made and changed with no save in between: the server can fill that in
            if after.state is None or before.state is None:
                raise OpError(f"no earlier {'state' if what == 'any' else what} of {o.name} is kept: it was made after the save before that. Nothing was changed")
            keys = [k for k in after.state.keys() | before.state.keys() if what in ("any", k[0]) and after.state.get(k) != before.state.get(k)
                    and k in before.state and k in now]
            if not newer:
                newer = {k[1] for k in after.state if k in before.state and after.state[k] != before.state[k]}
            if keys and i in mixed:
                raise OpError(f"{o.name} was changed by hand and by a tool with no save in between, so the two cannot be told apart. Nothing was changed. "
                              "Ask what it should be, and set that")
            if keys and i not in by_hand:  # hand work is the artist's: it is kept, and an earlier change is looked for
                break
            after.close()
            after, before = before, None
        else:
            raise OpError(f"{o.name} has no earlier {'state' if what == 'any' else what} among the kept saves. Nothing was changed"
                          + (f". Its last change was to its {', '.join(sorted(newer))}" if newer and what != "any" else ""))
        gone = sorted(n for n in before.names - after.names if n not in bpy.data.objects or bpy.data.objects[n].library)
        if ("shape", "mesh") in keys and gone:
            raise OpError(f"{', '.join(gone[:4])} disappeared in the same change, as when objects are joined, and undo of one object cannot bring that back. "
                          "Nothing was changed. If it was the last change, undo without object brings all of it back")
        if args.get("look") is True:
            return {"name": o.name, "save": i}
        back, since, left = {}, [], {}
        slots = [(s.link, s.material) for s in o.material_slots]
        # A material that would come off, and that was worked on since: nothing else may use it, and then the next save drops it.
        off = [m.name for _, m in slots if m and m.name not in [n for _, n in before.state["look", "materials"]]]
        mixed_since = [k for k in (("look", "material " + n) for n in off) if k in after.state and now[k] != after.state[k]]
        # The mesh comes first: it brings its material slots along. Motion comes last: it decides the place.
        for k in sorted(keys, key=lambda k: (k != ("shape", "mesh"), k[0] == "motion", k)):
            if now[k] == before.state[k]:
                continue
            if now[k] != after.state.get(k) or k == ("look", "materials") and mixed_since:
                since += [m[1] for m in mixed_since] if k == ("look", "materials") and mixed_since else [k[1]]
                if k == ("look", "materials") and [(s.link, s.material) for s in o.material_slots] != slots:
                    _wear(o, slots)  # the earlier mesh brought its own along
                continue
            try:
                _give_back(o, before.object, k, before.state[k])
                back[k[1]] = _words(k, now[k], before.state[k])
            except (OpError, AttributeError, TypeError, ValueError, StopIteration) as e:
                left[k[1]] = str(e)[:200]
        bpy.context.view_layer.update()
        out = {"name": o.name, "save": i, "put_back": back}
        if since:
            out["changed_since"] = sorted(since)
        if left:
            out["not_put_back"] = left
        return out
    finally:
        after.close()
        if before:
            before.close()


OPS = {"object_back": op_object_back}
