"""The shape of anything that stands in a scene, also of an empty that shows a linked collection."""
import bpy
import mathutils
import numpy as np

SURFACES = ("MESH", "CURVE", "FONT", "SURFACE", "META")
DEEP = 8


def shows(o):
    """Is this an empty that shows a collection?"""
    return o.type == "EMPTY" and o.instance_type == "COLLECTION" and o.instance_collection is not None


def _members(o, world, dg, deep=0):
    if o.type in SURFACES:
        yield o, world
    elif shows(o) and deep < DEEP:
        c = o.instance_collection
        shift = world @ mathutils.Matrix.Translation(-c.instance_offset)
        for q in c.all_objects:
            if not q.hide_viewport and not q.hide_render:
                yield from _members(q, shift @ q.evaluated_get(dg).matrix_world, dg, deep + 1)


def tris(o):
    """World-space points and triangles of an object or of everything an empty shows. Empty arrays if there is no surface."""
    dg = bpy.context.evaluated_depsgraph_get()
    cos, faces, n = [np.zeros((0, 3))], [np.zeros((0, 3), np.int32)], 0
    for q, world in _members(o, o.matrix_world, dg):
        ev = q.evaluated_get(dg)
        me = ev.to_mesh()
        try:
            if me is None or not me.vertices:
                continue
            co = np.empty(len(me.vertices) * 3, np.float32)
            me.vertices.foreach_get("co", co)
            me.calc_loop_triangles()
            f = np.empty(len(me.loop_triangles) * 3, np.int32)
            me.loop_triangles.foreach_get("vertices", f)
        finally:
            ev.to_mesh_clear()
        m = np.array(world, np.float64)
        cos.append(co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3])
        faces.append(f.reshape(-1, 3) + n)
        n += len(cos[-1])
    return np.vstack(cos), np.vstack(faces)


def count(o):
    """Triangles an object is stored with, or everything an empty shows is drawn with."""
    if o.type == "MESH":
        return sum(max(p.loop_total - 2, 0) for p in o.data.polygons)
    return len(tris(o)[1]) if shows(o) else 0
