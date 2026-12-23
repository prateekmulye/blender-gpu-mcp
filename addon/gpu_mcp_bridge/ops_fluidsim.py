"""Liquids that pour and splash, and smoke, steam, fire and blasts, simulated
and measured in one call.

Liquids use liquid_math, whose particles are never created or destroyed:
Mantaflow's liquid grew to several times what was poured. Gases use Mantaflow.

Same rules as ops.py: bounded arguments, everything checked before the scene
changes, workspace-only paths, no eval/exec. One scene unit is one meter.
Mantaflow aborts inside the bpy Python module, so gases need the Blender app.
"""

import json
import math
import os
import shutil
import struct

import bmesh
import bpy
import mathutils
import numpy as np
from mathutils.bvhtree import BVHTree

from . import liquid_math, ops_fluids
from .ops import OpError, _choice, _int, _name, _num, _obj, _scene, _vec, progress
from .ops_fluids import Graph, _closed, _drop_material, _linear, _tree
from .ops_vfx import _cache_root, _check_keys, _ctx, _frames, _names
from .outputs import staged

LIQUIDS = {  # look, kg/m3, Pa s at room temperature
    "water": ("water", 998, 0.001), "sea_water": ("sea_water", 1025, 0.0011), "alcohol": ("alcohol", 789, 0.0012),
    "milk": ("milk", 1030, 0.002), "oil": ("oil", 915, 0.08), "mercury": ("mercury", 13534, 0.0015), "honey": (None, 1420, 10.0),
}
GASES = {
    # flow type, heat, soot color, share of light scattered on, frames to fade, fuel, push outward m/s
    "smoke": ("SMOKE", 1.0, (0.35, 0.35, 0.36), 0, 0.0, 0.0),
    "steam": ("SMOKE", 1.5, (0.99, 0.99, 0.99), 30, 0.0, 0.0),
    "fire": ("FIRE", 1.5, (0.12, 0.11, 0.1), 40, 1.0, 0.0),
    "explosion": ("BOTH", 4.0, (0.2, 0.17, 0.14), 0, 8.0, 14.0),
}
POUR_KEYS = ("at", "direction", "radius", "speed", "frames")
MAX_DROPS, MAX_BYTES, MAX_FOAM = 800_000, 2_000_000_000, 300_000
MAX_CELL_FRAMES = 1_500_000_000


def _need_app():
    if not bpy.app.binary_path:
        raise OpError("this needs the Blender app: Mantaflow does not run inside the bpy Python module. liquid_sim, water_surface and fog do")


def _solid_box(name, size, at):
    """A closed box standing on at, in real size."""
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1)
    for v in bm.verts:
        v.co = (v.co.x * size[0], v.co.y * size[1], (v.co.z + 0.5) * size[2])
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new(name, me)
    o.location = at
    _scene().collection.objects.link(o)
    return o


def _helper(name, me, col, matrix):
    o = bpy.data.objects.new(name, me)
    col.objects.link(o)
    o.matrix_world = matrix
    o.hide_render = True
    o.display_type = "WIRE"
    return o


def _copy_mesh(o):
    e = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    return bpy.data.meshes.new_from_object(e)


def _mesh_volume(me, m=None):
    bm = bmesh.new()
    bm.from_mesh(me)
    if m:
        bm.transform(m)
    v = bm.calc_volume(signed=True)
    bm.free()
    return abs(v)


def _flow(o, **settings):
    m = o.modifiers.new("Fluid", "FLUID")
    m.fluid_type = "FLOW"
    s = m.flow_settings
    s.flow_source = "MESH"
    for k, v in settings.items():
        setattr(s, k, v)
    return s


def _on_between(settings, a, b, start, end):
    """Key an inflow so it runs only from a to b."""
    if a <= start and b >= end:
        return
    path = settings.path_from_id("use_inflow")
    o = settings.id_data
    for f, v in ((start, a <= start), (a, True), (b + 1, False)):
        settings.use_inflow = v
        o.keyframe_insert(path, frame=f)


def _forget(o):
    """Take a simulation apart and give the objects it borrowed back."""
    info = json.loads(o["bgmcp_fluidsim"])
    for n in info["solids"]:
        s = bpy.data.objects.get(n)
        for m in [m for m in s.modifiers if m.name == info["tag"]] if s else ():
            s.modifiers.remove(m)
    for n, hidden in info["hidden"].items():
        if bpy.data.objects.get(n):
            bpy.data.objects[n].hide_render = hidden
    for n in info["collections"]:
        c = bpy.data.collections.get(n)
        if not c:
            continue
        if n != info["collections"][-1]:  # the second one only lists borrowed solids
            for h in list(c.objects):
                if h.name in info["solids"]:
                    c.objects.unlink(h)  # borrowed
                    continue
                me, act = h.data, h.animation_data and h.animation_data.action
                mats = list(getattr(me, "materials", None) or ())
                bpy.data.objects.remove(h)
                if act and act.users == 0:
                    bpy.data.actions.remove(act)
                if isinstance(me, bpy.types.Mesh) and me.users == 0:
                    bpy.data.meshes.remove(me)
                for m in mats:
                    _drop_material(m)
        bpy.data.collections.remove(c)
    for o in [bpy.data.objects.get(info.get("foam", "")), o]:
        if not o:
            continue
        me, mats = o.data, [m for m in o.data.materials if m]
        nodes = [m.node_group for m in o.modifiers if m.type == "NODES" and m.node_group]
        bpy.data.objects.remove(o)
        for n in nodes:
            if n.users == 0:
                bpy.data.node_groups.remove(n)
        if me.users == 0:
            bpy.data.meshes.remove(me)
        for m in mats:
            _drop_material(m)
    path = os.path.join(_cache_root(), os.path.basename(info["cache"]))
    if os.path.basename(path).startswith("sim_") and os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)


def _old(name, kind):
    o = bpy.data.objects.get(name)
    if o and json.loads(o.get("bgmcp_fluidsim", "{}")).get("kind") != kind:
        raise OpError(f"{name} exists and is not {'a liquid' if kind == 'liquid' else 'a gas'} made by this tool")
    return o


def _domain(name, kind, size, loc, res, a, b, solids, tag):
    o = _solid_box(name, size, loc)
    sc = _scene()
    parts = bpy.data.collections.new(f"{name} sources"[:63])
    walls = bpy.data.collections.new(f"{name} solids"[:63])
    sc.collection.children.link(parts)
    m = o.modifiers.new("Fluid", "FLUID")
    m.fluid_type = "DOMAIN"
    d = m.domain_settings
    d.domain_type = kind
    d.resolution_max = res
    d.cache_type = "ALL"
    d.cache_directory = os.path.join(_cache_root(), f"sim_{name}")
    d.cache_frame_start, d.cache_frame_end = a, b
    d.fluid_group, d.effector_group = parts, walls
    d.timesteps_max = 8
    for s in solids:
        walls.objects.link(s)
        e = s.modifiers.new(tag, "FLUID")
        e.fluid_type = "EFFECTOR"
        e.effector_settings.effector_type = "COLLISION"
        moves = s.animation_data or s.parent or s.constraints or len(s.modifiers) > 1
        e.effector_settings.subframes = 2 if moves else 0
        if not _closed(s):
            e.effector_settings.use_plane_init = True
            e.effector_settings.surface_distance = 0.5
    return o, d, parts, walls


def _bake(o, what):
    progress(f"simulating {what}")
    with _ctx([o]):
        bpy.ops.fluid.free_all()
        r = bpy.ops.fluid.bake_all()
    if "FINISHED" not in r:
        raise OpError(f"simulating {what} failed; the disk may be full")


def _shared(args, size, res0, name):
    tag = f"Fluid {name}"[:63]
    size = _vec(args, "size", size, 0.01, 1000)
    loc = _vec(args, "location", [0, 0, 0])
    res = _int(args, "resolution", res0, 16, 256)
    a, b = _frames(args)
    solids = _names(args, "solids", required=False, n=64)
    for s in solids:
        if s.type != "MESH":
            raise OpError(f"{s.name} is not a mesh")
        if any(m.type == "FLUID" and m.name != tag for m in s.modifiers):
            raise OpError(f"{s.name} already takes part in another fluid; remove that one first")
    if len(set(solids)) != len(solids):
        raise OpError("each solid can be listed once")
    cell = max(size) / res
    if min(size) < 8 * cell:
        raise OpError("the shortest side has fewer than 8 cells: raise resolution or make the box less long")
    if np.prod([s / cell for s in size]) * (b - a + 1) > MAX_CELL_FRAMES:
        raise OpError("too large: lower resolution or frames")
    if abs(_scene().unit_settings.scale_length - 1) > 1e-6:
        raise OpError("this needs a scene where 1 unit is 1 meter")
    return size, loc, res, a, b, solids, cell


def _honey():
    mat = bpy.data.materials.new("Honey")
    mat.use_raytrace_refraction = True
    t = _tree(mat)
    t.nodes.clear()
    g = Graph(t)
    s = g.node("ShaderNodeBsdfPrincipled", {"Base Color": (1, 1, 1), "Roughness": 0.0, "IOR": 1.49, "Transmission Weight": 1.0})
    v = g.node("ShaderNodeVolumeCoefficients", {"Absorption Coefficients": (4.0, 22.0, 160.0), "Scatter Coefficients": (0, 0, 0)})
    out = g.node("ShaderNodeOutputMaterial", {"Surface": s.outputs[0], "Volume": v.outputs[0]})
    del out
    return mat


# ------------------------------------------------------------- liquid

class _Solid:
    """A mesh in the way, read at any moment between two frames."""

    def __init__(self, o):
        self.o, self.closed = o, _closed(o)
        self.now = self.next = None
        self.shape = None

    def read(self, dg):
        e = self.o.evaluated_get(dg)
        me = e.to_mesh()
        co = np.empty(len(me.vertices) * 3, np.float32)
        me.vertices.foreach_get("co", co)
        m = np.array(e.matrix_world)
        co = co.reshape(-1, 3).astype(float) @ m[:3, :3].T + m[:3, 3]
        me.calc_loop_triangles()
        tris = np.empty(len(me.loop_triangles) * 3, np.int32)
        me.loop_triangles.foreach_get("vertices", tris)
        e.to_mesh_clear()
        same = self.next is not None and len(self.next) == len(co)
        self.now, self.next = (self.next if same else co), co
        self.tris = tris.reshape(-1, 3)
        self.still = np.abs(self.next - self.now).max() < 1e-7

    def fastest(self, dt):
        return float(np.abs(self.next - self.now).max() / dt)

    def field(self, t, dt, corner, sim):
        """Distance and velocity at the cell centers near it: (block, distance, velocity, cut faces)."""
        if self.still and self.shape is not None and self.shape[4] is self.now:
            return self.shape[:4]
        co = self.now + t * (self.next - self.now) - corner
        band = 2.0 * sim.h
        lo = np.maximum(np.floor((co.min(0) - band) / sim.h).astype(int), 0)
        hi = np.minimum(np.ceil((co.max(0) + band) / sim.h).astype(int), sim.n)
        if (hi <= lo).any():
            return None
        block = tuple(slice(a, b) for a, b in zip(lo, hi))
        tree = BVHTree.FromPolygons(co.tolist(), self.tris.tolist())
        axes = [(np.arange(a, b) + 0.5) * sim.h for a, b in zip(lo, hi)]
        inside = _inside(tree, axes, co[:, 2].min(), co[:, 2].max()) if self.closed else np.zeros([len(a) for a in axes], bool)
        pts = np.stack(np.meshgrid(*axes, indexing="ij"), -1).reshape(-1, 3)
        d, near, at = np.full(len(pts), band), np.zeros(len(pts), np.int64), pts.copy()
        for i, p in enumerate(pts.tolist()):
            q, _, k, dist = tree.find_nearest(p, band)
            if k is not None:
                d[i], near[i], at[i] = dist, k, q
        d = np.where(inside.ravel(), -d, d if self.closed else d - 0.75 * sim.h)
        if self.still:
            v = np.zeros((len(pts), 3))
        else:
            tri = self.tris[near]
            a, b, c = co[tri[:, 0]], co[tri[:, 1]], co[tri[:, 2]]
            u, w, r = b - a, c - a, at - a
            uu, uw, ww, ru, rw = [(p * q).sum(1) for p, q in ((u, u), (u, w), (w, w), (r, u), (r, w))]
            det = np.maximum(uu * ww - uw * uw, 1e-18)
            s, q = np.clip((ww * ru - uw * rw) / det, 0, 1), np.clip((uu * rw - uw * ru) / det, 0, 1)
            move = (self.next - self.now) / dt
            v = move[tri[:, 0]] * (1 - s - q)[:, None] + move[tri[:, 1]] * s[:, None] + move[tri[:, 2]] * q[:, None]
        shape = [len(a) for a in axes]
        d = d.reshape(shape)
        # Faces a thin wall crosses while both cell centers are clear of it.
        thin = []
        for a in range(3):
            low, high = liquid_math.LOW[a], liquid_math.HIGH[a]
            cut = np.zeros(d[low].shape, bool)
            step = mathutils.Vector([float(k == a) for k in range(3)])
            maybe = (d[low] > 0) & (d[high] > 0) & (d[low] + d[high] < 1.5 * sim.h)
            for i in np.argwhere(maybe):
                cut[tuple(i)] = tree.ray_cast([axes[k][i[k]] for k in range(3)], step, sim.h)[0] is not None
            thin.append(cut)
        self.tree = tree
        self.leaky = not self.closed or any(c.any() for c in thin) or bool(liquid_math.thin_cells(d, sim.h).any())
        self.shape = (block, d, v.reshape(shape + [3]), thin, self.now)
        return self.shape[:4]


def _guard(sim, solids, speed):
    """Stop particles at walls too thin for the grid to see: none may end a step on the other side."""
    trees = [s.tree for s in solids if getattr(s, "leaky", False)]
    if not trees:
        return None
    phi = sim.phi

    def check(old, new, v, dt):
        at = np.clip((new / sim.h).astype(int), 0, np.array(sim.n) - 1)
        near = np.nonzero(phi[at[:, 0], at[:, 1], at[:, 2]] < 1.5 * sim.h)[0]
        cell = at[near]
        carried = old[near] + dt * np.stack([c[cell[:, 0], cell[:, 1], cell[:, 2]] for c in speed], 1)
        for i, a, b in zip(near.tolist(), carried.tolist(), new[near].tolist()):
            a = mathutils.Vector(a)
            way = mathutils.Vector(b) - a
            far = way.length
            if far < 1e-9:
                continue
            for tree in trees:
                q, n, _, _ = tree.ray_cast(a, way, far + 0.02 * sim.h)
                if q is None:
                    continue
                if n.dot(way) > 0:
                    n = -n
                new[i] = q + 0.02 * sim.h * n
                into = float(np.dot(v[i], n))
                if into < 0:
                    v[i] -= into * np.array(n)
                break
        return new, v
    return check


def _inside(tree, axes, low, high):
    """Which points of a grid are inside a closed mesh."""
    gx, gy = (g.ravel() for g in np.meshgrid(axes[0], axes[1], indexing="ij"))
    out = np.zeros((len(gx), len(axes[2])), bool)
    rows = ops_fluids._columns(tree, mathutils.Matrix(), gx, gy, float(low), float(high))
    for i, a, b in rows[:, :3]:
        out[int(i)] |= (axes[2] >= a) & (axes[2] <= b)
    return out.reshape(len(axes[0]), len(axes[1]), len(axes[2]))


def _set_solids(sim, solids, t, dt, corner):
    if not solids:
        return
    phi, speed = np.full(sim.n, 2 * sim.h), [np.zeros(sim.n) for _ in range(3)]
    thin = [np.zeros(phi[liquid_math.LOW[a]].shape, bool) for a in range(3)]
    for s in solids:
        f = s.field(t, dt, corner, sim)
        if not f:
            continue
        block, d, v, cut = f
        near = d < phi[block]
        phi[block] = np.where(near, d, phi[block])
        for k in range(3):
            speed[k][block] = np.where(near, v[..., k], speed[k][block])
            b = list(block)
            b[k] = slice(block[k].start, block[k].stop - 1)
            thin[k][tuple(b)] |= cut[k]
    sim.solid(phi, speed, thin)
    sim.guard = _guard(sim, solids, speed)


def _surface_nodes(name, h, mat, size, closed):
    """Particles to a skin that encloses the volume they stand for; loose ones become drops of theirs."""
    t = bpy.data.node_groups.new(name, "GeometryNodeTree")
    t.is_modifier = True
    t.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    t.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    g = Graph(t)
    src = g.node("NodeGroupInput")
    frame = g.node("GeometryNodeInputSceneTime").outputs["Frame"]
    born = g.node("GeometryNodeInputNamedAttribute", {"Name": "born"}, data_type="FLOAT").outputs["Attribute"]
    gone = g.node("GeometryNodeInputNamedAttribute", {"Name": "gone"}, data_type="FLOAT").outputs["Attribute"]
    here = g.math("MULTIPLY", g.math("GREATER_THAN", frame, g.math("SUBTRACT", born, 0.001)), g.math("LESS_THAN", frame, gone))
    pts = g.node("GeometryNodeMeshToPoints", {"Mesh": src.outputs[0], "Selection": here, "Radius": 0.9 * h}).outputs[0]
    # Grow each point to 0.9 cells so neighbors merge, then take 0.65 back.
    fat = g.node("GeometryNodePointsToSDFGrid", {"Points": pts, "Radius": 0.9 * h, "Voxel Size": 0.5 * h}).outputs[0]
    fat = g.node("GeometryNodeGridToMesh", {"Grid": fat}).outputs[0]
    true = g.node("GeometryNodeMeshToSDFGrid", {"Mesh": fat, "Voxel Size": 0.5 * h, "Band Width": 4}).outputs[0]
    true = g.node("GeometryNodeSDFGridMean", {"Grid": true, "Width": 1, "Iterations": 2}).outputs[0]
    skin = g.node("GeometryNodeGridToMesh", {"Grid": true, "Threshold": -0.65 * h}).outputs[0]
    deep = g.node("GeometryNodeSampleGrid", {"Grid": true}).outputs[0]
    loose = g.node("FunctionNodeCompare", {"A": deep, "B": -0.65 * h}, data_type="FLOAT", operation="GREATER_THAN").outputs[0]
    ball = g.node("GeometryNodeMeshIcoSphere", {"Radius": (3 / (4 * math.pi * 8)) ** (1 / 3) * h * 1.03, "Subdivisions": 2}).outputs[0]
    drops = g.node("GeometryNodeInstanceOnPoints", {"Points": pts, "Selection": loose, "Instance": ball}).outputs[0]
    drops = g.node("GeometryNodeRealizeInstances", {"Geometry": drops}).outputs[0]
    join = g.node("GeometryNodeJoinGeometry")
    t.links.new(drops, join.inputs[0])
    # Particles stop short of the box; liquid lies flat against it.
    at = g.node("ShaderNodeSeparateXYZ", {"Vector": g.node("GeometryNodeInputPosition").outputs[0]}).outputs
    side = []
    for k in (0, 1):
        edge = size[k] / 2
        near = g.math("GREATER_THAN", g.math("ABSOLUTE", at[k]), edge - 0.45 * h) if closed else 0.0
        flat = g.math("MULTIPLY", g.math("SIGN", at[k]), edge)
        side.append(g.math("ADD", g.math("MULTIPLY", at[k], g.math("SUBTRACT", 1.0, near)), g.math("MULTIPLY", flat, near)))
    side.append(g.math("MULTIPLY", at[2], g.math("GREATER_THAN", at[2], 0.45 * h)))
    skin = g.node("GeometryNodeSetPosition", {"Geometry": skin, "Position": g.node("ShaderNodeCombineXYZ", {0: side[0], 1: side[1], 2: side[2]}).outputs[0]}).outputs[0]
    t.links.new(skin, join.inputs[0])
    out = g.node("GeometryNodeSetShadeSmooth", {0: join.outputs[0]}).outputs[0]
    out = g.node("GeometryNodeSetMaterial", {"Geometry": out, "Material": mat}).outputs[0]
    g.node("NodeGroupOutput", {0: out})
    return t


def _foam_look(name):
    """White from every side, a little see-through at the edges, like a heap of tiny bubbles."""
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    b = next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    b.inputs["Base Color"].default_value = (0.93, 0.96, 0.98, 1)
    b.inputs["Roughness"].default_value = 0.6
    b.inputs["Emission Color"].default_value = (0.9, 0.95, 1, 1)
    b.inputs["Emission Strength"].default_value = 0.08  # light that would scatter from grain to grain
    return mat


def _foam_nodes(name, mat):
    """Points that exist from born to gone, each with its own size."""
    t = bpy.data.node_groups.new(name, "GeometryNodeTree")
    t.is_modifier = True
    t.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    t.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    g = Graph(t)
    src = g.node("NodeGroupInput")
    frame = g.node("GeometryNodeInputSceneTime").outputs["Frame"]
    born, gone, size = (g.node("GeometryNodeInputNamedAttribute", {"Name": k}, data_type="FLOAT").outputs["Attribute"] for k in ("born", "gone", "size"))
    here = g.math("MULTIPLY", g.math("GREATER_THAN", frame, g.math("SUBTRACT", born, 0.001)), g.math("LESS_THAN", frame, gone))
    # They shrink away over their last five frames.
    left = g.math("MINIMUM", g.math("DIVIDE", g.math("SUBTRACT", gone, frame), 5.0), 1.0)
    pts = g.node("GeometryNodeMeshToPoints", {"Mesh": src.outputs[0], "Selection": here, "Radius": g.math("MULTIPLY", size, left)}).outputs[0]
    g.node("NodeGroupOutput", {0: g.node("GeometryNodeSetMaterial", {"Geometry": pts, "Material": mat}).outputs[0]})
    return t


def _particle_object(name, path, frames, total, a, b, base, loc, gone):
    """A mesh with one vertex per particle ever born, moved by a cache on disk; born and gone say when each one shows."""
    place, first = np.zeros((total, 3), np.float32), np.full(total, b + 1.0, np.float32)
    # Particles wait where they will first be seen, so blur between frames has nothing to smear.
    for f, (ids, x) in zip(range(b, a - 1, -1), reversed(frames)):
        place[ids], first[ids] = x - base, f
    with staged(path) as part, open(part, "wb") as out:
        out.write(struct.pack("<12siiffi", b"POINTCACHE2\0", 1, total, float(a), 1.0, len(frames)))
        for ids, x in frames:
            place[ids] = x - base
            out.write(place.astype("<f4").tobytes())
    last = np.full(total, 1e6, np.float32)
    if gone:
        last[list(gone)] = list(gone.values())
    me = bpy.data.meshes.new(name)
    me.vertices.add(total)
    for key, data in (("born", first), ("gone", last)):
        me.attributes.new(key, "FLOAT", "POINT").data.foreach_set("value", data)
    o = bpy.data.objects.new(name, me)
    o.location = loc
    _scene().collection.objects.link(o)
    m = o.modifiers.new("Particles", "MESH_CACHE")
    m.cache_format, m.filepath, m.frame_start, m.interpolation = "PC2", path, a, "LINEAR"
    return o


def op_liquid(args):
    name = _name(args, required=False) or "Liquid"
    old = _old(name, "liquid")
    if args.get("remove"):
        if not old:
            raise OpError(f"no liquid named {name}")
        _forget(old)
        return {"removed": name}
    size, loc, res, a, b, solids, cell = _shared(args, [2, 2, 2], 48, name)
    kind = _choice(args, "liquid", "water", tuple(LIQUIDS))
    look, density, thick = LIQUIDS[kind]
    thick = _num(args, "viscosity", thick, 0, 10000)
    fill = _names(args, "fill", required=False, n=32)
    walls = _choice(args, "walls", "closed", ("closed", "open"))
    foamy = _num(args, "foam", 0, 0, 1)
    foam_s = _num(args, "foam_seconds", 1.5, 0.1, 60)
    pours = args.get("pours", [])
    if not isinstance(pours, list) or len(pours) > 16:
        raise OpError("pours must list up to 16")
    if not fill and not pours:
        raise OpError("give fill (objects that are liquid at the start) or pours (streams), or both")
    cells = [max(4, int(round(s / cell))) for s in size]
    size = [c * cell for c in cells]
    lo = np.array(loc) - (size[0] / 2, size[1] / 2, 0)
    hi = lo + size
    for o in fill:
        if o.type != "MESH" or not _closed(o):
            raise OpError(f"{o.name} is not a closed solid, so it cannot be filled")
        if o in solids:
            raise OpError(f"{o.name} is in both fill and solids")
    if old and old in fill + solids:
        raise OpError("the liquid cannot be its own source")
    sc = _scene()
    dt = sc.render.fps_base / sc.render.fps
    each = cell ** 3 / liquid_math.PER_CELL
    plan, count = [], 0
    for i, p in enumerate(pours):
        if not isinstance(p, dict):
            raise OpError(f"pours[{i}] must be an object")
        _check_keys(p, POUR_KEYS, f"pours[{i}]")
        at = _vec(p, "at", None)
        way = mathutils.Vector(_vec(p, "direction", [0, 0, -1], -1, 1))
        r = _num(p, "radius", 0.05, 0.001, 100)
        v = _num(p, "speed", 1, 0.05, 50)
        fa, fb = _frames(p) if "frames" in p else (a, b)
        if way.length < 1e-6:
            raise OpError(f"pours[{i}]: direction is zero")
        if r < cell:
            raise OpError(f"pours[{i}]: a stream needs a radius of at least one cell, {cell:.3g} m here. Raise resolution, make the box smaller or the stream thicker")
        if (np.array(at) - r < lo).any() or (np.array(at) + r > hi).any():
            raise OpError(f"pours[{i}]: the start of the stream must be inside the box")
        if fa > b or fb < a:
            raise OpError(f"pours[{i}]: frames are outside the simulation")
        way.normalize()
        side = way.orthogonal().normalized()
        plan.append((np.array(at) - lo, way, side, way.cross(side), r, v, max(fa, a), min(fb, b)))
        count += math.pi * r * r * v * dt * (min(fb, b) - max(fa, a) + 1) / each
    now = sc.frame_current
    try:
        sc.frame_set(a)
        dg = bpy.context.evaluated_depsgraph_get()
        shapes = [(_copy_mesh(f), f.matrix_world.copy()) for f in fill]
        want = [_mesh_volume(me, m) for me, m in shapes]
        count += sum(want) / each
        if count > MAX_DROPS:
            raise OpError(f"{count:,.0f} particles, over {MAX_DROPS:,}: lower resolution or use less liquid")
        if count * (b - a + 1) * 12 > MAX_BYTES:
            raise OpError("the result would take over 2 GB of disk: lower resolution or frames")
        g = np.array(sc.gravity) if sc.use_gravity else np.zeros(3)
        nu = thick / density
        sim = liquid_math.Liquid(cells, cell, walls == "open", g, nu if nu > 2e-5 else 0.0)
        white = liquid_math.Whitewater(sim, foamy, foam_s, MAX_FOAM) if foamy else None
        things = [_Solid(s) for s in solids]
        for s in things:
            s.read(dg)
        _set_solids(sim, things, 0, dt, lo)
        for (me, m), f in zip(shapes, fill):
            me.transform(m)
            me.transform(mathutils.Matrix.Translation(-mathutils.Vector(lo)))
            sim.add(*_lattice(sim, me, f.name))
    finally:
        for me in {me for me, _ in shapes} if "shapes" in locals() else ():
            bpy.data.meshes.remove(me)
        sc.frame_set(now)

    rows, frames, poured = [], [], 0.0
    ledger = {a: (sim.born, 0)}
    frames.append((sim.id.copy(), sim.x.astype(np.float32)))
    gone, white_frames, white_gone, white_kinds = {}, [], {}, {}
    if white:
        white_frames.append((white.id.copy(), white.x.astype(np.float32)))
    try:
        for f in range(a, b):
            if (f - a) % 4 == 0:
                progress(f"liquid: frame {f} of {b}")
            if things:
                sc.frame_set(f + 1)
                dg = bpy.context.evaluated_depsgraph_get()
                for s in things:
                    s.read(dg)
            on = [(k, p) for k, p in enumerate(plan) if p[6] <= f <= p[7]]
            n = sim.pace(dt, max([p[5] for _, p in on] + [s.fastest(dt) for s in things] + [0]))
            before, was_white = sim.id, white.id if white else None
            for i in range(n):
                if i or not all(s.still for s in things):
                    _set_solids(sim, things, (i + 1) / n, dt, lo)
                elif things and f == a:
                    _set_solids(sim, things, 0, dt, lo)
                for k, (at, way, side, up, r, v, *_) in on:
                    sim.pour(k, at, way, side, up, r, v, dt / n)
                sim.step(dt / n)
                if white:
                    white.step(dt / n)
            for k in np.setdiff1d(before, sim.id):
                gone[int(k)] = f + 1
            frames.append((sim.id.copy(), sim.x.astype(np.float32)))
            ledger[f + 1] = (sim.born, sim.left)
            if white:
                for k in np.setdiff1d(was_white, white.id):
                    white_gone[int(k)] = f + 1
                white_frames.append((white.id.copy(), white.x.astype(np.float32)))
                white_kinds[f + 1] = np.bincount(white.kinds(), minlength=4)[1:].tolist() if len(white.x) else [0, 0, 0]
                if white.born * (b - a + 1) * 12 > MAX_BYTES:
                    raise OpError("the foam would take over 2 GB of disk: lower foam, foam_seconds, resolution or frames")
    finally:
        sc.frame_set(now)
    if not sim.born:
        raise OpError("no liquid came out: pour longer or faster, or raise resolution")

    if old:
        _forget(old)
    folder = os.path.join(_cache_root(), f"sim_{name}")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "liquid.pc2")
    base = np.array([size[0] / 2, size[1] / 2, 0])
    total = sim.born
    o = _particle_object(name, path, frames, total, a, b, base, loc, gone)
    me = o.data
    info = {"kind": "liquid", "liquid": kind, "frames": [a, b], "cell_m": round(cell, 5), "solids": [], "hidden": {f.name: f.hide_render for f in fill},
            "collections": [], "cache": f"sim_{name}", "tag": "", "density": density, "particles": total}
    o["bgmcp_fluidsim"] = json.dumps(info)
    for f in fill:
        f.hide_render = True
    if look:
        # The look tool wants a closed solid, which particles only become in the modifier.
        cube = _solid_box(f"{name} look"[:63], (1, 1, 1), loc)
        ops_fluids.op_optic_material({"objects": [cube.name], "substance": look})
        me.materials.append(cube.data.materials[0])
        solid = cube.data
        bpy.data.objects.remove(cube)
        bpy.data.meshes.remove(solid)
    else:
        me.materials.append(_honey())
    o.modifiers.new("Surface", "NODES").node_group = _surface_nodes(name, cell, me.materials[0], size, walls == "closed")
    if white and white.born:
        # Ids of those born and lost inside one frame never show; they stay hidden.
        extra = f"{name} Foam"[:63]
        w = _particle_object(extra, os.path.join(folder, "foam.pc2"), white_frames, white.born, a, b, base, loc, white_gone)
        size_of = np.random.default_rng(3).lognormal(0, 0.45, white.born) * 0.07 * cell
        w.data.attributes.new("size", "FLOAT", "POINT").data.foreach_set("value", np.minimum(size_of, 0.25 * cell).astype(np.float32))
        w.data.materials.append(_foam_look(extra))
        w.modifiers.new("Points", "NODES").node_group = _foam_nodes(extra, w.data.materials[0])
        info["foam"] = w.name
    given = lambda f: sum(want) + sum(math.pi * p[4] ** 2 * p[5] * dt * max(0, min(f, p[7] + 1) - p[6]) for p in plan)
    for f in sorted({int(round(x)) for x in np.linspace(a, b, 7)}):
        sc.frame_set(f)
        e = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
        born, left = ledger[f]
        rows.append({"frame": f, "liters_put_in": round(given(f) * 1000, 3), "liters_in_box": round((born - left) * each * 1000, 3),
                     "liters_left_box": round(left * each * 1000, 3), "liters_shown": round(_mesh_volume(e.data) * 1000, 3) if len(e.data.polygons) else 0.0,
                     "highest": round(float(frames[f - a][1][:, 2].max()) + loc[2], 3) if len(frames[f - a][0]) else None})
        if white:
            rows[-1].update(zip(("spray", "foam", "bubbles"), white_kinds.get(f, [0, 0, 0])))
    sc.frame_set(now)
    info["measured"] = rows
    o["bgmcp_fluidsim"] = json.dumps(info)
    r = {"liquid": name, "kind": kind, "frames": [a, b], "cell_m": round(cell, 5), "particles": total, "measured": rows}
    if white:
        r["foam"] = {"object": info.get("foam"), "most_at_once": max(len(i) for i, _ in white_frames)}
        if not white.born:
            r["foam"]["why"] = "this liquid never moved fast enough to turn white"
    if sim.left:
        r["note"] = f"{sim.left * each * 1000:.3g} liters left the box; make size larger or walls closed to keep them"
    return r


def _lattice(sim, me, name):
    """Eight points a cell inside a closed mesh, nudged so they do not stand in rows."""
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    h = sim.h / 2
    lo = np.maximum(np.floor(co.min(0) / h).astype(int), 0)
    hi = np.minimum(np.ceil(co.max(0) / h).astype(int), np.array(sim.n) * 2)
    if (hi <= lo).any():
        raise OpError(f"{name} is outside the box")
    axes = [(np.arange(a, b) + 0.5) * h for a, b in zip(lo, hi)]
    me.calc_loop_triangles()
    tree = BVHTree.FromPolygons(co.tolist(), [tuple(t.vertices) for t in me.loop_triangles])
    inside = _inside(tree, axes, co[:, 2].min(), co[:, 2].max())
    x = np.stack(np.meshgrid(*axes, indexing="ij"), -1)[inside]
    if sim.phi is not None and len(x):
        c = np.clip((x / sim.h).astype(int), 0, np.array(sim.n) - 1)
        x = x[sim.phi[c[:, 0], c[:, 1], c[:, 2]] > 0]
    if not len(x):
        raise OpError(f"{name} holds no liquid: it is thinner than a cell or inside a solid")
    return x + sim.rng.uniform(-0.2, 0.2, x.shape) * sim.h, np.zeros(3)


# ------------------------------------------------------------- gas

def _gas_look(mat, kind, thick, color, width):
    t = _tree(mat)
    t.nodes.clear()
    g = Graph(t)
    dens = g.node("ShaderNodeAttribute", attribute_name="density").outputs["Fac"]
    per_m = g.math("MULTIPLY", dens, thick)
    vol = g.node("ShaderNodeVolumeCoefficients", {
        "Scatter Coefficients": g.vmath("SCALE", tuple(color), scale=per_m),
        "Absorption Coefficients": g.vmath("SCALE", tuple(1 - c for c in color), scale=per_m), "Anisotropy": 0.4}, phase="HENYEY_GREENSTEIN")
    if GASES[kind][0] != "SMOKE":
        flame = g.node("ShaderNodeAttribute", attribute_name="flame").outputs["Fac"]
        hot = g.math("MINIMUM", flame, 1.0)
        black = g.node("ShaderNodeBlackbody", {"Temperature": g.math("MULTIPLY_ADD", hot, 900.0, 1100.0)})
        glow = g.math("MULTIPLY", g.math("POWER", hot, 2.5), (0.9 if kind == "fire" else 3.0) / width)
        g.put(vol.inputs["Emission Coefficients"], g.vmath("SCALE", black.outputs[0], scale=glow))
    g.node("ShaderNodeOutputMaterial", {"Volume": vol.outputs[0]})


def _grid(o, key):
    e = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    d = next(m for m in e.modifiers if m.type == "FLUID").domain_settings
    n = tuple(d.domain_resolution)
    g = getattr(d, key)
    if len(g) != n[0] * n[1] * n[2] or not len(g):
        return None
    a = np.empty(len(g), np.float32)
    g.foreach_get(a)
    return a.reshape(n[2], n[1], n[0]).transpose(2, 1, 0)


def op_gas(args):
    name = _name(args, required=False) or "Gas"
    old = _old(name, "gas")
    if args.get("remove"):
        if not old:
            raise OpError(f"no gas named {name}")
        _forget(old)
        return {"removed": name}
    size, loc, res, a, b, solids, cell = _shared(args, [2, 2, 4], 96, name)
    kind = _choice(args, "kind", "smoke", tuple(GASES))
    flow, heat, color, fade, fuel, push = GASES[kind]
    src = _names(args, "sources", required=False, n=16)
    if bool(src) == ("at" in args):
        raise OpError("give either sources (meshes that give off the gas) or at (a point), not both")
    r = _num(args, "radius", 0.15, 0.001, 100)
    lo = np.array(loc) - (size[0] / 2, size[1] / 2, 0)
    hi = lo + size
    if "at" in args:
        at = _vec(args, "at", None)
        if (np.array(at) - r < lo).any() or (np.array(at) + r > hi).any():
            raise OpError("the source must be inside the box")
        if r < 1.5 * cell:
            raise OpError(f"a source needs a radius of 1.5 cells, {1.5 * cell:.3g} m here")
    elif "radius" in args:
        raise OpError("radius goes with at")
    for o in src:
        if o.type != "MESH":
            raise OpError(f"{o.name} is not a mesh")
        if any(m.type == "FLUID" and m.name != f"Fluid {name}"[:63] for m in o.modifiers) or o in solids:
            raise OpError(f"{o.name} already takes part in a fluid or is listed as a solid")
    fa, fb = _frames(args, "emit_frames") if "emit_frames" in args else (a, a + 5 if kind == "explosion" else b)
    if fa > b or fb < a:
        raise OpError("emit_frames are outside the simulation")
    heat = _num(args, "heat", heat, -5, 10)
    thick = _num(args, "thickness", 1, 0.01, 100)
    fade = _num(args, "fade_seconds", 0, 0, 600) * _scene().render.fps if "fade_seconds" in args else fade
    color = _vec(args, "color", color, 0, 1)
    swirl = _num(args, "swirl", 0.15, 0, 4)
    wind = mathutils.Vector(_vec(args, "wind", ops_fluids._scene_wind(), -100, 100))
    detail = bool(args.get("detail", False))
    _need_app()

    if old:
        _forget(old)
    sc = _scene()
    tag = f"Fluid {name}"[:63]
    now = sc.frame_current
    sc.frame_set(a)
    o, d, parts, wall_col = _domain(name, "GAS", size, loc, res, a, b, solids, tag)
    info = {"kind": "gas", "tag": tag, "gas": kind, "frames": [a, b], "cell_m": round(cell, 5), "solids": [s.name for s in solids + src],
            "hidden": {}, "collections": [parts.name, wall_col.name], "cache": f"sim_{name}"}
    o["bgmcp_fluidsim"] = json.dumps(info)
    try:
        flows = []
        if src:
            for s in src:
                parts.objects.link(s)
                m = s.modifiers.new(tag, "FLUID")
                m.fluid_type = "FLOW"
                flows.append(m.flow_settings)
            width = max(max(s.dimensions) for s in src)
        else:
            me = bpy.data.meshes.new(f"{name} source")
            bm = bmesh.new()
            bmesh.ops.create_icosphere(bm, subdivisions=3, radius=r)
            bm.to_mesh(me)
            bm.free()
            flows.append(_flow(_helper(f"{name} source"[:63], me, parts, mathutils.Matrix.Translation(at))))
            width = 2 * r
        for s in flows:
            s.flow_source, s.flow_type, s.flow_behavior = "MESH", flow, "INFLOW"
            s.temperature, s.density, s.surface_distance = heat, 1.0, 0.5
            if fuel:
                s.fuel_amount = fuel
            if push:
                s.use_initial_velocity, s.velocity_normal = True, push
            _on_between(s, fa, fb, a, b)
        for side in ("front", "back", "left", "right", "top", "bottom"):
            setattr(d, f"use_collision_border_{side}", side == "bottom")
        d.vorticity = swirl
        if kind == "explosion":
            d.burning_rate, d.flame_smoke, d.flame_vorticity, d.flame_max_temp = 1.2, 2.0, 1.0, 4.0
        if fade:
            d.use_dissolve_smoke, d.dissolve_speed, d.use_dissolve_smoke_log = True, max(1, int(round(fade))), True
        d.use_noise = detail
        blows = any(x.field and x.field.type == "WIND" for x in sc.objects)
        if wind.length > 1e-6 and not blows:
            w = bpy.data.objects.new(f"{name} wind"[:63], None)
            parts.objects.link(w)
            w.rotation_mode = "QUATERNION"
            w.rotation_quaternion = mathutils.Vector((0, 0, 1)).rotation_difference(wind)
            w.location = np.array(loc) - np.array(wind.normalized()) * max(size)
            with _ctx([w]):
                bpy.ops.object.forcefield_toggle()
            w.field.type, w.field.strength, w.field.flow = "WIND", wind.length, 1.0
        mat = bpy.data.materials.new(name)
        # One source width of fresh gas lets through e^-4, about 2% of the light.
        _gas_look(mat, kind, 4.0 / width * thick, color, width)
        o.data.materials.append(mat)
        o.display_type = "WIRE"
        _bake(o, name)
        seen, edge = [], False
        for f in sorted({int(round(x)) for x in np.linspace(a, b, 7)}):
            sc.frame_set(f)
            q = _grid(o, "density_grid")
            fl = _grid(o, "flame_grid") if fuel else None
            row = {"frame": f}
            for key, grid in (("gas", q), ("flame", fl)):
                if grid is None or grid.max() < 0.01:
                    continue
                on = np.argwhere(grid > 0.05 * grid.max())
                row[f"{key}_top"] = round(float(lo[2] + (on[:, 2].max() + 1) / grid.shape[2] * size[2]), 3)
                w = grid.sum()
                row[f"{key}_center"] = [round(float(lo[k] + size[k] * ((grid.sum(tuple(j for j in range(3) if j != k)) * (np.arange(grid.shape[k]) + 0.5)).sum() / w / grid.shape[k])), 3) for k in range(3)]
                edge |= key == "gas" and bool(max(grid[0].max(), grid[-1].max(), grid[:, 0].max(), grid[:, -1].max(), grid[:, :, -1].max()) > 0.1)
            seen.append(row)
    except Exception:
        _forget(o)
        sc.frame_set(now)
        raise
    sc.frame_set(now)
    # Smoke is lit by light that bounced inside it; fire lights things around it.
    c = sc.cycles
    c.volume_bounces, c.max_bounces = max(c.volume_bounces, 4), max(c.max_bounces, 8)
    info["measured"] = seen
    o["bgmcp_fluidsim"] = json.dumps(info)
    out = {"gas": name, "kind": kind, "frames": [a, b], "cell_m": round(cell, 5), "measured": seen}
    if not any("gas_top" in x or "flame_top" in x for x in seen):
        out["warning"] = "no gas appeared: is the source inside the box, and closed?"
    elif edge:
        out["warning"] = "gas reaches the edge of the box and is cut off there: make size larger if that shows"
    return out


OPS = {"liquid_sim": ops_fluids.rebuilt(op_liquid, "Liquid"), "gas_sim": ops_fluids.rebuilt(op_gas, "Gas", ("at", "sources"))}
