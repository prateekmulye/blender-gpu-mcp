"""Count what Blender really draws: objects, copies, triangles and how far they reach.

Everything comes from the evaluated scene, so copies made by any Geometry Nodes
group, collection, parent or particle system count, however deeply they nest.
Copies are multiplied, never walked one by one. What can't be counted is listed
with the reason: an unknown is never reported as zero.
"""

import bpy
import numpy as np

DRAWN = {"MESH", "CURVE", "SURFACE", "META", "FONT", "CURVES", "POINTCLOUD", "GREASEPENCIL", "VOLUME"}
CHUNK = 500_000
DEEP = 32  # nested groups followed before giving up


class Content:
    """What one thing adds each time it is drawn."""
    __slots__ = ("own", "own_tris", "copies", "tris", "depth", "lo", "hi", "parts")

    def __init__(self):
        self.own = False      # has geometry of its own
        self.own_tris = 0     # triangles of that geometry
        self.copies = 0       # copies drawn inside it
        self.tris = 0         # triangles, copies included
        self.depth = 0        # levels of copies within copies
        self.lo, self.hi = np.full(3, np.inf), np.full(3, -np.inf)
        self.parts = {}       # distinct meshes: key -> triangles

    @property
    def pieces(self):
        return self.copies + (1 if self.own else 0)

    @property
    def sized(self):
        return bool(np.isfinite(self.lo).all())

    def cover(self, lo, hi):
        self.lo, self.hi = np.minimum(self.lo, lo), np.maximum(self.hi, hi)


def _box(lo, hi, m):
    """The box around a box after a 4 x 4 transform."""
    mid, half = (lo + hi) / 2, (hi - lo) / 2
    at = m[:3, :3] @ mid + m[:3, 3]
    out = np.abs(m[:3, :3]) @ half
    return at - out, at + out


def _boxes(lo, hi, m):
    """The box around many moved copies of a box (m: n x 4 x 4, columns first as Blender stores them)."""
    mid, half = (lo + hi) / 2, (hi - lo) / 2
    low, high = np.full(3, np.inf), np.full(3, -np.inf)
    for i in range(0, len(m), CHUNK):
        t = m[i:i + CHUNK].astype(np.float64)
        at = np.einsum("nji,j->ni", t[:, :3, :3], mid) + t[:, 3, :3]
        out = np.einsum("nji,j->ni", np.abs(t[:, :3, :3]), half)
        low, high = np.minimum(low, (at - out).min(0)), np.maximum(high, (at + out).max(0))
    return low, high


def _points_box(data):
    co = np.empty(len(data) * 3, dtype=np.float32)
    data.foreach_get("vector" if hasattr(data[0], "vector") else "co", co)
    co = co.reshape(-1, 3).astype(np.float64)
    return co.min(0), co.max(0)


class Census:
    def __init__(self, deps=None):
        self.deps = deps or bpy.context.evaluated_depsgraph_get()
        self.seen = {}
        self.keep = []      # evaluated sets must outlive their pointers
        self.unknown = []   # {"object", "what", "why"}

    def missing(self, name, what, why):
        row = {"object": name, "what": what, "why": why}
        if row not in self.unknown:
            self.unknown.append(row)

    # ---- geometry

    def _set(self, g, key, name, depth):
        """A geometry set: its own geometry, then every group of copies in it."""
        c = Content()
        if depth > DEEP:
            self.missing(name, "copies", f"groups nested more than {DEEP} deep")
            return c
        self.keep.append(g)
        me = g.mesh
        if me is not None and len(me.vertices):
            c.own = True
            tris = len(me.loops) - 2 * len(me.polygons)
            c.tris += tris
            c.own_tris = tris
            if tris:
                c.parts[key or ("mesh", me.as_pointer())] = tris
            c.cover(*_points_box(me.vertices))
        for kind in ("curves", "pointcloud"):
            d = getattr(g, kind)
            if d is not None and len(d.points):
                c.own = True
                c.cover(*_points_box(d.attributes["position"].data))
                self.missing(name, "triangles", "hair and points are drawn without triangles, so they are not in the triangle counts")
        for kind in ("volume", "grease_pencil"):
            if getattr(g, kind) is not None:
                c.own = True
                self.missing(name, "triangles and bounds", f"{kind.replace('_', ' ')} is drawn without triangles")
        cloud = g.instances_pointcloud()
        n = len(cloud.points) if cloud is not None else 0
        if not n:
            return c
        refs = g.instance_references()
        which = np.empty(n, dtype=np.int32)
        cloud.attributes[".reference_index"].data.foreach_get("value", which)
        m = np.empty(n * 16, dtype=np.float32)
        cloud.attributes["instance_transform"].data.foreach_get("value", m)
        m = m.reshape(n, 4, 4)
        good = (which >= 0) & (which < len(refs))
        count = np.bincount(which[good], minlength=len(refs))
        deepest = 0
        for i, ref in enumerate(refs):
            times = int(count[i])
            if not times:
                continue
            inner = self._ref(ref, name, depth + 1)
            c.copies += times * inner.pieces
            c.tris += times * inner.tris
            c.parts.update(inner.parts)
            deepest = max(deepest, inner.depth)
            if inner.sized:
                c.cover(*_boxes(inner.lo, inner.hi, m if times == n else m[which == i]))
        # One copy and nothing else is only a wrapper, not a level.
        c.depth = deepest + (0 if n == 1 and not c.own else 1)
        return c

    def _ref(self, ref, name, depth):
        key = ref.as_pointer() if hasattr(ref, "as_pointer") else None
        if key is not None and key in self.seen:
            return self.seen[key]
        if isinstance(ref, bpy.types.Object):
            c = self.object(ref, depth)
        elif isinstance(ref, bpy.types.Collection):
            c = self.collection(ref, depth)
        else:
            c = self._set(ref, None, name, depth)
        if key is not None:
            self.seen[key] = c
        return c

    def collection(self, col, depth=0):
        """Everything a copy of a collection draws, around the collection's own origin."""
        c = Content()
        if depth > DEEP:
            self.missing(col.name, "copies", f"groups nested more than {DEEP} deep")
            return c
        shift = np.eye(4)
        shift[:3, 3] = -np.array(col.instance_offset)
        for o in col.all_objects:
            if o.hide_render or made_by_parent(o):
                continue
            inner = self.object(o, depth + 1)
            c.copies += inner.pieces
            c.tris += inner.tris
            c.parts.update(inner.parts)
            c.depth = max(c.depth, inner.depth)
            if inner.sized:
                c.cover(*_box(inner.lo, inner.hi, shift @ np.array(o.matrix_world, dtype=np.float64)))
        return c

    def object(self, o, depth=0):
        """What one object draws, in its own space."""
        real = o.original if o.is_evaluated else o
        if ("object", real) not in self.seen:
            self.seen["object", real] = self._object(o, real, depth)
        return self.seen["object", real]

    def _object(self, o, real, depth):
        ev = o if o.is_evaluated else o.evaluated_get(self.deps)
        if o.type == "EMPTY":
            c = Content()
            if o.instance_type == "COLLECTION" and o.instance_collection:
                inner = self.collection(o.instance_collection, depth + 1)
                c.copies, c.tris, c.depth, c.parts = inner.copies, inner.tris, inner.depth + 1, dict(inner.parts)
                c.lo, c.hi = inner.lo, inner.hi
            return c
        if o.type not in DRAWN:
            return Content()
        shared = ("data", real.data.name_full) if real.type == "MESH" and not real.modifiers and not real.data.shape_keys else ("object", real.name_full)
        try:
            g = ev.evaluated_geometry()
        except (RuntimeError, TypeError, ValueError):
            self.missing(real.name, "everything", "it is switched off in the viewport but not in renders, so Blender has not worked it out"
                         if real.hide_viewport or real.hide_get() else "Blender has not worked out its shape")
            return Content()
        c = self._set(g, shared, real.name, depth)
        if not shows_itself(real) and c.own:
            c.tris -= c.own_tris
            c.own_tris = 0
            c.own = False
            c.parts.pop(shared, None)
        self._differs(real)
        return c

    def _differs(self, o):
        """Settings that make a render draw something other than what is measured here."""
        for md in o.modifiers:
            if md.show_render != md.show_viewport:
                self.missing(o.name, "render detail", f"modifier {md.name!r} is on in {'renders' if md.show_render else 'the viewport'} only; measured as the viewport has it")
            elif not md.show_render:
                continue
            elif md.type in ("SUBSURF", "MULTIRES") and md.levels != md.render_levels:
                self.missing(o.name, "render detail", f"{md.name!r} has {md.levels} levels in the viewport and {md.render_levels} in renders; measured with {md.levels}")
            elif md.type == "NODES" and md.node_group and _asks_viewport(md.node_group, set()):
                self.missing(o.name, "render detail", f"{md.name!r} makes something else in renders than in the viewport; measured as the viewport has it")
            elif md.type == "PARTICLE_SYSTEM":
                s = md.particle_system.settings
                if s.render_type in ("OBJECT", "COLLECTION") and s.display_percentage < 100:
                    self.missing(o.name, "copies", f"the viewport makes {s.display_percentage}% of its particles; a render makes them all")
                elif s.render_type not in ("OBJECT", "COLLECTION", "NONE"):
                    self.missing(o.name, "triangles", f"particles drawn as {s.render_type.lower()} are not in the triangle counts")


def _asks_viewport(tree, seen):
    if tree in seen:
        return False
    seen.add(tree)
    return any(n.bl_idname == "GeometryNodeIsViewport" or (n.type == "GROUP" and n.node_tree and _asks_viewport(n.node_tree, seen)) for n in tree.nodes)


def shows_itself(o):
    """Whether an object that makes copies is drawn as well."""
    if o.instance_type != "NONE" or o.particle_systems:
        return o.show_instancer_for_render
    return True


def made_by_parent(o):
    """Copied by its parent's points or faces, and then not drawn where it stands."""
    return o.parent is not None and o.parent.instance_type in ("VERTS", "FACES")
