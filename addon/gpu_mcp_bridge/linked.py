"""Data linked from other .blend files. Blender lets a script change it, shows the change, and drops it when the file
is opened again. So after every call the linked data is compared with how it was: a call that changed it is refused
and the library is read again, which puts it back."""
import os
import zlib

import bpy
import numpy as np

MAX_POINTS = 5_000_000  # above this only the number of points of the linked meshes is compared


def _curved(x):
    """Animated or driven values change with the frame, not by a call."""
    a = x.animation_data
    return a is not None and (a.action is not None or len(a.drivers) > 0 or len(a.nla_tracks) > 0)


def _nodes(tree):
    return [(n.name, n.mute, [tuple(s.default_value) if s.type in ("RGBA", "VECTOR") else s.default_value for s in n.inputs if s.type in ("VALUE", "INT", "BOOLEAN", "RGBA", "VECTOR")]) for n in tree.nodes] + [len(tree.links)]


def _mesh(me, points):
    n = len(me.vertices)
    if not points:
        return n
    a = np.empty(n * 3, np.float32)
    me.vertices.foreach_get("co", a)
    return n, zlib.crc32(a)


def look():
    """session id -> what a linked thing looks like, or None in a file without any."""
    if not bpy.data.libraries:
        return None
    out = {}
    for o in bpy.data.objects:
        if o.library is None:
            continue
        row = [o.data.name if o.data else "", o.parent.name if o.parent else "", o.hide_render, o.hide_viewport, [(m.name, m.type, m.show_viewport, m.show_render) for m in o.modifiers],
               [(c.name, c.type, c.mute, c.influence) for c in o.constraints], [s.material.name if s.material else "" for s in o.material_slots], sorted(o.keys())]
        if not _curved(o):
            row.append([tuple(v) for v in o.matrix_basis])
            if o.pose:
                row.append([[tuple(v) for v in b.matrix_basis] for b in o.pose.bones])
        out[o.session_uid] = (o.name, o.library, row, [c.session_uid for c in o.users_collection if c.library])
    if not out:
        return None
    meshes = [m for m in bpy.data.meshes if m.library]
    points = sum(len(m.vertices) for m in meshes) <= MAX_POINTS
    for m in meshes:
        out[m.session_uid] = (m.name, m.library, _mesh(m, points), None)
    for store, make in ((bpy.data.materials, lambda m: _nodes(m.node_tree) if m.node_tree else tuple(m.diffuse_color)), (bpy.data.lights, lambda x: (x.energy, tuple(x.color), x.type)), (bpy.data.cameras, lambda x: (x.lens, x.type, x.shift_x, x.shift_y))):
        for x in store:
            if x.library and not _curved(x) and not (getattr(x, "node_tree", None) and _curved(x.node_tree)):
                out[x.session_uid] = (x.name, x.library, make(x), None)
    return out


def changed(before):
    """Names of linked things a call changed, by library. Reads those libraries again, which undoes it."""
    if not before:
        return {}
    now = look() or {}
    homes = {c.session_uid for c in bpy.data.collections if c.library}
    out = {}
    if not any(k in now for k in before) and not homes:
        return {}  # another file was opened, or the shot no longer uses the asset
    for k, (name, lib, row, inside) in before.items():
        if k in now:
            if now[k][2] == row:
                continue
        elif not inside or not homes.intersection(inside):
            continue
        out.setdefault(lib, []).append(name)
    found = {}
    for lib, names in out.items():
        found[os.path.basename(lib.filepath)] = sorted(names)
        lib.reload()
    if found and bpy.context.view_layer is not None:
        bpy.context.view_layer.update()
    return found


def refusal(found):
    what = "; ".join(f"{', '.join(names[:5])}{' and more' if len(names) > 5 else ''} from {lib}" for lib, names in found.items())
    return (f"{what}: linked from another file, so Blender would drop this change when the shot is opened again. The linked data was put back. "
            "Change it in its own file, move the empty that shows it, or make a library override of it first")
