"""VFX and physics: rigid bodies and constraints, particles and hair, force
fields, cloth, soft bodies, collisions, smoke/fire/liquid, ocean, baking, and
turning simulations into data game engines can play (transform keys, shape
keys, real objects).

Same rules as ops.py: bounded arguments, everything checked before the scene
changes, workspace-only paths, no eval/exec.
"""

import contextlib
import math
import os
import time
from array import array

import bpy
import mathutils

from . import ops
from .ops_anim import _channelbag
from .ops import OpError, _choice, _int, _name, _num, _obj, _scene, _vec
from .playback import Playback

MAX_OBJECTS = 256
MAX_BAKE_FRAMES = 2000
MAX_KEY_SAMPLES = 2_000_000  # frames x vertices for shape-key baking
CACHE_DIR = ".bgmcp-cache"

RB_SHAPES = {"box": "BOX", "sphere": "SPHERE", "capsule": "CAPSULE", "cylinder": "CYLINDER", "cone": "CONE",
             "convex_hull": "CONVEX_HULL", "mesh": "MESH", "compound": "COMPOUND"}
RB_CONSTRAINTS = {"fixed": "FIXED", "point": "POINT", "hinge": "HINGE", "slider": "SLIDER", "piston": "PISTON",
                  "generic": "GENERIC", "spring": "GENERIC_SPRING", "motor": "MOTOR"}
FIELDS = {"wind": "WIND", "force": "FORCE", "vortex": "VORTEX", "turbulence": "TURBULENCE", "drag": "DRAG",
          "harmonic": "HARMONIC", "magnetic": "MAGNET", "charge": "CHARGE", "fluid_flow": "FLUID_FLOW"}
CLOTH_PRESETS = {
    # mass, tension, compression, shear, bending, air
    "cotton": (0.3, 15, 15, 15, 0.5, 1.0),
    "silk": (0.15, 5, 5, 5, 0.05, 1.0),
    "denim": (1.0, 40, 40, 40, 10, 1.0),
    "leather": (0.4, 80, 80, 80, 150, 1.0),
    "rubber": (3.0, 15, 15, 15, 25, 1.0),
}
PARTICLE_RENDER = {"object": "OBJECT", "collection": "COLLECTION", "halo": "HALO", "path": "PATH", "none": "NONE"}


# ------------------------------------------------------------- helpers

def _names(args, key, required=True, n=MAX_OBJECTS):
    v = args.get(key)
    if v is None and not required:
        return []
    if not isinstance(v, list) or not 1 <= len(v) <= n:
        raise OpError(f"{key} must list 1 to {n} object names")
    return [_obj(_name({"n": x}, "n")) for x in v]


def _mesh(name):
    o = _obj(name)
    if o.type != "MESH":
        raise OpError(f"{name} is not a mesh")
    return o


def _ctx(objs):
    o = objs[0]
    return bpy.context.temp_override(active_object=o, object=o, selected_objects=list(objs),
                                     selected_editable_objects=list(objs))


def _check_keys(args, allowed, label):
    extra = set(args) - set(allowed)
    if extra:
        raise OpError(f"{label} does not take {', '.join(sorted(extra))}")


def _mod_of(o, kind):
    return next((m for m in o.modifiers if m.type == kind), None)


def _frames(args, key="frames"):
    sc = _scene()
    if key not in args:
        return sc.frame_start, sc.frame_end
    a, b = _vec(args, key, None, 0, 1048574, n=2)
    a, b = int(a), int(b)
    if b < a or b - a + 1 > MAX_BAKE_FRAMES:
        raise OpError(f"{key} must be [start, end] with at most {MAX_BAKE_FRAMES} frames")
    return a, b


def _cache_root():
    root = os.path.join(os.path.realpath(ops.WORKSPACE), CACHE_DIR)
    os.makedirs(root, exist_ok=True)
    return root


def _point_caches():
    """(owner label, point cache) for every point cache in the scene."""
    sc = _scene()
    out = []
    if sc.rigidbody_world:
        out.append(("rigid_body_world", sc.rigidbody_world.point_cache))
    for o in sc.objects:
        for m in o.modifiers:
            if m.type in ("CLOTH", "SOFT_BODY") and getattr(m, "point_cache", None):
                out.append((f"{o.name}:{m.type.lower()}", m.point_cache))
            elif m.type == "DYNAMIC_PAINT":
                continue
        for ps in o.particle_systems:
            out.append((f"{o.name}:particles:{ps.name}", ps.point_cache))
    return out


def _fluid_domains():
    return [(o, m) for o in _scene().objects for m in o.modifiers if m.type == "FLUID" and m.fluid_type == "DOMAIN"]


# ------------------------------------------------------------- rigid bodies

def op_rigid_body(args):
    objs = _names(args, "objects")
    for o in objs:
        if o.type != "MESH":
            raise OpError(f"{o.name} is not a mesh")
    sc = _scene()
    if args.get("remove"):
        for o in objs:
            if o.rigid_body:
                with _ctx([o]):
                    bpy.ops.rigidbody.object_remove()
        return {"removed": [o.name for o in objs]}
    kind = _choice(args, "type", "active", ("active", "passive")).upper()
    shape = RB_SHAPES[_choice(args, "shape", "convex_hull", tuple(RB_SHAPES))]
    plan = {"collision_shape": shape}
    for key, attr, lo, hi in (("mass", "mass", 0.001, 1e6), ("friction", "friction", 0, 1), ("bounce", "restitution", 0, 1),
                              ("margin", "collision_margin", 0, 1), ("linear_damping", "linear_damping", 0, 1),
                              ("angular_damping", "angular_damping", 0, 1)):
        if key in args:
            plan[attr] = _num(args, key, 0, lo, hi)
    if "kinematic" in args:
        plan["kinematic"] = bool(args["kinematic"])
    if "enabled" in args:
        plan["enabled"] = bool(args["enabled"])
    world = {}
    if "gravity" in args:
        world["gravity"] = _vec(args, "gravity", None, -1000, 1000)
    if "substeps" in args:
        world["substeps"] = _int(args, "substeps", 10, 1, 1000)
    if "solver_iterations" in args:
        world["solver_iterations"] = _int(args, "solver_iterations", 10, 1, 1000)
    a, b = _frames(args) if "frames" in args else (None, None)
    for o in objs:
        if o.rigid_body is None:
            with _ctx([o]):
                bpy.ops.rigidbody.object_add(type=kind)
        rb = o.rigid_body
        rb.type = kind
        for k, v in plan.items():
            setattr(rb, k, v)
    rbw = sc.rigidbody_world
    if "gravity" in world:
        sc.gravity = world["gravity"]
    if "substeps" in world:
        rbw.substeps_per_frame = world["substeps"]
    if "solver_iterations" in world:
        rbw.solver_iterations = world["solver_iterations"]
    if a is not None:
        rbw.point_cache.frame_start, rbw.point_cache.frame_end = a, b
    return {"objects": [o.name for o in objs], "type": kind.lower(), "shape": shape.lower(),
            "world_frames": [rbw.point_cache.frame_start, rbw.point_cache.frame_end]}


def op_rigid_connect(args):
    a = _mesh(_name(args, "a"))
    b = _mesh(_name(args, "b"))
    if a == b:
        raise OpError("a and b must be different objects")
    kind = RB_CONSTRAINTS[_choice(args, "type", "fixed", tuple(RB_CONSTRAINTS))]
    for o in (a, b):
        if o.rigid_body is None:
            raise OpError(f"{o.name} has no rigid body (rigid_body first)")
    loc = _vec(args, "location", list((a.matrix_world.translation + b.matrix_world.translation) / 2))
    rot = [math.radians(x) for x in _vec(args, "rotation_deg", [0, 0, 0], -3600, 3600)]
    brk = _num(args, "break_threshold", 0, 0, 1e9) if "break_threshold" in args else None
    plan = {}
    if kind == "MOTOR":
        plan["motor_ang_target_velocity"] = _num(args, "motor_velocity", 1, -1e4, 1e4)
        plan["use_motor_ang"] = True
        plan["motor_ang_max_impulse"] = _num(args, "motor_impulse", 1, 0, 1e6)
    if kind == "GENERIC_SPRING":
        stiff = _num(args, "spring_stiffness", 10, 0, 1e6)
        for ax in ("x", "y", "z"):
            plan[f"use_spring_{ax}"] = True
            plan[f"spring_stiffness_{ax}"] = stiff
    if kind in ("HINGE",) and "limits_deg" in args:
        lo, hi = _vec(args, "limits_deg", None, -360, 360, n=2)
        plan.update(use_limit_ang_z=True, limit_ang_z_lower=math.radians(lo), limit_ang_z_upper=math.radians(hi))
    name = _name(args, "name", required=False) or f"Joint {a.name}-{b.name}"[:63]
    e = bpy.data.objects.new(name, None)
    e.empty_display_type = "ARROWS"
    e.empty_display_size = 0.3
    _scene().collection.objects.link(e)
    e.location, e.rotation_euler = loc, rot
    with _ctx([e]):
        bpy.ops.rigidbody.constraint_add(type=kind)
    c = e.rigid_body_constraint
    c.object1, c.object2 = a, b
    if brk is not None:
        c.use_breaking, c.breaking_threshold = True, brk
    for k, v in plan.items():
        setattr(c, k, v)
    return {"constraint": e.name, "type": kind.lower(), "a": a.name, "b": b.name, "breakable": brk is not None}


# ------------------------------------------------------------- particles and fields

def op_particles(args):
    o = _mesh(_name(args, "emitter"))
    if args.get("remove"):
        n = _name(args, "name", required=False)
        mods = [m for m in o.modifiers if m.type == "PARTICLE_SYSTEM" and (n is None or m.particle_system.name == n)]
        if not mods:
            raise OpError("no matching particle system")
        for m in mods:
            o.modifiers.remove(m)
        return {"removed": len(mods)}
    kind = _choice(args, "kind", "emitter", ("emitter", "hair"))
    plan = {"type": kind.upper(), "count": _int(args, "count", 1000 if kind == "emitter" else 200, 1, 1_000_000)}
    if kind == "emitter":
        a, b = _vec(args, "emit_frames", [1, 50], 0, 1048574, n=2)
        if b < a:
            raise OpError("emit_frames end must not be before start")
        plan.update(frame_start=a, frame_end=b, lifetime=_num(args, "lifetime", 50, 1, 1e5),
                    lifetime_random=_num(args, "lifetime_random", 0, 0, 1))
    else:
        plan["hair_length"] = _num(args, "hair_length", 0.2, 0.0001, 1000)
        plan["hair_step"] = _int(args, "hair_segments", 5, 2, 50)
    plan["emit_from"] = _choice(args, "emit_from", "face", ("vert", "face", "volume")).upper()
    plan["normal_factor"] = _num(args, "velocity", 1 if kind == "emitter" else 0, -1000, 1000)
    plan["factor_random"] = _num(args, "velocity_random", 0, 0, 1000)
    instanced = args.get("render") in ("object", "collection")
    plan["particle_size"] = _num(args, "size", 1.0 if instanced else 0.05, 0.0001, 1000)
    if instanced and kind == "hair":  # Blender scales hair instances by size x hair length; keep size = copy scale
        plan["particle_size"] = max(0.0001, plan["particle_size"] / plan["hair_length"])
    plan["size_random"] = _num(args, "size_random", 0, 0, 1)
    plan["physics_type"] = {"newton": "NEWTON", "none": "NO", "keyed": "KEYED"}[_choice(args, "physics", "newton", ("newton", "none", "keyed"))]
    gravity = _num(args, "gravity", 1, -100, 100)
    render = PARTICLE_RENDER[_choice(args, "render", "path" if kind == "hair" else "halo", tuple(PARTICLE_RENDER))]
    plan["render_type"] = render
    inst = None
    if render == "OBJECT":
        inst = _obj(_name(args, "instance"))
        if inst == o:
            raise OpError("instance must be another object")
    elif render == "COLLECTION":
        cname = _name(args, "instance")
        inst = bpy.data.collections.get(cname)
        if inst is None:
            raise OpError(f"no collection named {cname!r}")
    if args.get("rotate"):
        plan["use_rotations"] = True
        plan["angular_velocity_mode"] = "RAND"
        plan["angular_velocity_factor"] = _num(args, "spin", 2, 0, 100)
    children = _int(args, "children", 0, 0, 10000)
    seed = _int(args, "seed", 0, 0, 2**31 - 1)
    name = _name(args, "name", required=False) or ("Hair" if kind == "hair" else "Particles")
    m = o.modifiers.new(name, "PARTICLE_SYSTEM")
    ps = m.particle_system
    ps.name = name
    ps.seed = seed
    s = ps.settings
    s.name = f"{o.name} {name}"[:63]
    hair_length = plan.pop("hair_length", None)
    for k, v in plan.items():
        setattr(s, k, v)
    if hair_length is not None:  # hair_length rescales normal_factor, so it goes last (before, hair was zero length)
        s.hair_length = hair_length
    s.effector_weights.gravity = gravity
    if render == "OBJECT":
        s.instance_object = inst
    elif render == "COLLECTION":
        s.instance_collection = inst
    if children:
        s.child_type = "INTERPOLATED"
        s.rendered_child_count = children
        s.child_percent = min(children, 100)
    return {"emitter": o.name, "system": ps.name, "kind": kind, "count": s.count, "render": render.lower()}


def op_force_field(args):
    kind = FIELDS[_choice(args, "kind", "wind", tuple(FIELDS))]
    name = _name(args, "name")
    if bpy.data.objects.get(name):
        raise OpError(f"an object named {name!r} exists")
    loc = _vec(args, "location", [0, 0, 0])
    rot = [math.radians(x) for x in _vec(args, "rotation_deg", [0, 0, 0], -3600, 3600)]
    strength = _num(args, "strength", 1, -1e5, 1e5)
    plan = {}
    if "flow" in args:
        plan["flow"] = _num(args, "flow", 0, 0, 100)
    if "noise" in args:
        plan["noise"] = _num(args, "noise", 0, 0, 10)
    if "size" in args:
        plan["size"] = _num(args, "size", 1, 0, 1000)
    if "falloff_power" in args:
        plan["falloff_power"] = _num(args, "falloff_power", 0, 0, 10)
        plan["falloff_type"] = "SPHERE"
    if "max_distance" in args:
        plan["use_max_distance"] = True
        plan["distance_max"] = _num(args, "max_distance", 10, 0, 1e5)
    shape = _choice(args, "shape", "point", ("point", "plane", "line", "surface"))
    bpy.ops.object.effector_add(type=kind, location=loc, rotation=rot)
    e = bpy.context.active_object
    e.name = name
    f = e.field
    f.strength = strength
    f.shape = shape.upper()
    for k, v in plan.items():
        setattr(f, k, v)
    return {"field": e.name, "kind": kind.lower(), "strength": f.strength}


# ------------------------------------------------------------- cloth, soft body, collision

def _pin_group(o, frac, axis):
    """Vertex group of the top `frac` share of vertices along an axis."""
    i = "xyz".index(axis[-1])
    sign = -1 if axis.startswith("-") else 1
    vals = [sign * (o.matrix_world @ v.co)[i] for v in o.data.vertices]
    lo, hi = min(vals), max(vals)
    cut = hi - (hi - lo) * frac - 1e-6
    vg = o.vertex_groups.get("bgmcp_pin") or o.vertex_groups.new(name="bgmcp_pin")
    vg.remove(list(range(len(o.data.vertices))))
    pins = [k for k, v in enumerate(vals) if v >= cut]
    vg.add(pins, 1.0, "REPLACE")
    return vg.name, len(pins)


def op_cloth(args):
    o = _mesh(_name(args, "object"))
    if args.get("remove"):
        m = _mod_of(o, "CLOTH")
        if m:
            o.modifiers.remove(m)
        return {"removed": bool(m)}
    preset = CLOTH_PRESETS[_choice(args, "preset", "cotton", tuple(CLOTH_PRESETS))]
    quality = _int(args, "quality", 5, 1, 80)
    pin = None
    if "pin_group" in args:
        pin = _name(args, "pin_group")
        if o.vertex_groups.get(pin) is None:
            raise OpError(f"{o.name} has no vertex group {pin!r}")
    pin_top = _num(args, "pin_top", 0, 0, 1) if "pin_top" in args else None
    axis = _choice(args, "pin_axis", "z", ("x", "y", "z", "-x", "-y", "-z"))
    pressure = _num(args, "pressure", 0, -1e4, 1e4) if "pressure" in args else None
    thickness = _num(args, "thickness", 0.015, 0.001, 1)
    self_col = bool(args.get("self_collision", False))
    stiff = _num(args, "stiffness", 1, 0.01, 100)
    m = _mod_of(o, "CLOTH") or o.modifiers.new("Cloth", "CLOTH")
    s = m.settings
    mass, ten, comp, shear, bend, air = preset
    s.mass, s.air_damping, s.quality = mass, air, quality
    s.tension_stiffness, s.compression_stiffness, s.shear_stiffness = ten * stiff, comp * stiff, shear * stiff
    s.bending_stiffness = bend * stiff
    pinned = 0
    if pin_top:
        pin, pinned = _pin_group(o, pin_top, axis)
    if pin:
        s.vertex_group_mass = pin
    if pressure is not None:
        s.use_pressure = True
        s.uniform_pressure_force = pressure
    cs = m.collision_settings
    cs.distance_min = thickness
    cs.use_self_collision = self_col
    return {"object": o.name, "preset": args.get("preset", "cotton"), "pin_group": pin, "pinned": pinned,
            "pressure": pressure, "self_collision": self_col}


def op_soft_body(args):
    o = _mesh(_name(args, "object"))
    if args.get("remove"):
        m = _mod_of(o, "SOFT_BODY")
        if m:
            o.modifiers.remove(m)
        return {"removed": bool(m)}
    plan = {"mass": _num(args, "mass", 1, 0.001, 1e4), "friction": _num(args, "friction", 0.5, 0, 50),
            "pull": _num(args, "stiffness", 0.5, 0, 0.999), "push": _num(args, "stiffness", 0.5, 0, 0.999),
            "bend": _num(args, "bend", 0.5, 0, 10), "use_self_collision": bool(args.get("self_collision", False))}
    goal = args.get("goal", False)
    if goal is not False:
        plan.update(use_goal=True, goal_default=_num(args, "goal", 0.7, 0, 1), goal_spring=_num(args, "goal_spring", 0.5, 0, 0.999))
    else:
        plan["use_goal"] = False
    if _mod_of(o, "SOFT_BODY"):  # a soft body that is there keeps what was not mentioned
        argument = {"pull": "stiffness", "push": "stiffness", "use_self_collision": "self_collision", "use_goal": "goal", "goal_default": "goal"}
        if "goal_spring" in args:
            plan["goal_spring"] = _num(args, "goal_spring", 0.5, 0, 0.999)
        plan = {k: v for k, v in plan.items() if argument.get(k, k) in args}
    else:
        o.modifiers.new("Softbody", "SOFT_BODY")
    sb = o.soft_body
    sb.use_edges = True
    for k, v in plan.items():
        setattr(sb, k, v)
    return {"object": o.name, "goal": sb.use_goal, "mass": sb.mass}


def op_collision(args):
    objs = _names(args, "objects")
    for o in objs:
        if o.type != "MESH":
            raise OpError(f"{o.name} is not a mesh")
    if args.get("remove"):
        n = 0
        for o in objs:
            m = _mod_of(o, "COLLISION")
            if m:
                o.modifiers.remove(m)
                n += 1
        return {"removed": n}
    plan = {}
    for key, attr, lo, hi in (("damping", "damping", 0, 1), ("friction", "cloth_friction", 0, 80),
                              ("thickness", "thickness_outer", 0.001, 1), ("particle_damping", "damping_factor", 0, 1),
                              ("particle_friction", "friction_factor", 0, 1), ("stickiness", "stickiness", 0, 10)):
        if key in args:
            plan[attr] = _num(args, key, 0, lo, hi)
    if "kill_particles" in args:
        plan["use_particle_kill"] = bool(args["kill_particles"])
    for o in objs:
        if _mod_of(o, "COLLISION") is None:
            o.modifiers.new("Collision", "COLLISION")
        for k, v in plan.items():
            setattr(o.collision, k, v)
    return {"objects": [o.name for o in objs]}


# ------------------------------------------------------------- fluids and ocean

FLOW_KEYS = {"object", "kind", "behavior", "temperature", "density", "color", "fuel", "surface_distance", "velocity"}


def op_fluid(args):
    dom = _mesh(_name(args, "domain"))
    kind = _choice(args, "kind", "gas", ("gas", "liquid")).upper()
    res = _int(args, "resolution", 64, 8, 256)
    a, b = _frames(args)
    flows = args.get("flows", [])
    effectors = _names(args, "effectors", required=False)
    if not isinstance(flows, list) or len(flows) > 32:
        raise OpError("flows must list up to 32 flows")
    if not flows and not any(m.type == "FLUID" and m.fluid_type == "FLOW" for o in _scene().objects for m in o.modifiers):
        raise OpError("give at least one flow (an object that emits smoke, fire or liquid)")
    plan = []
    for i, f in enumerate(flows):
        if not isinstance(f, dict):
            raise OpError(f"flows[{i}] must be an object")
        _check_keys(f, FLOW_KEYS, f"flows[{i}]")
        fo = _mesh(_name(f, "object"))
        if fo == dom:
            raise OpError("a flow cannot be the domain")
        fk = _choice(f, "kind", "liquid" if kind == "LIQUID" else "smoke", ("smoke", "fire", "both", "liquid"))
        if (fk == "liquid") != (kind == "LIQUID"):
            raise OpError(f"flows[{i}]: a {kind.lower()} domain needs {'liquid' if kind == 'LIQUID' else 'smoke/fire/both'} flows")
        p = {"flow_type": fk.upper(), "flow_behavior": _choice(f, "behavior", "inflow", ("inflow", "outflow", "geometry")).upper(),
             "surface_distance": _num(f, "surface_distance", 1.5, 0, 10)}
        if fk != "liquid":
            p["temperature"] = _num(f, "temperature", 1, -10, 10)
            p["density"] = _num(f, "density", 1, 0, 10)
            if "color" in f:
                p["smoke_color"] = _vec(f, "color", None, 0, 10)
            if fk in ("fire", "both"):
                p["fuel_amount"] = _num(f, "fuel", 1, 0, 10)
        if "velocity" in f:
            p["use_initial_velocity"] = True
            p["velocity_normal"] = _num(f, "velocity", 0, -100, 100)
        plan.append((fo, p))
    if effectors and dom in effectors:
        raise OpError("the domain cannot be an effector")
    noise = bool(args.get("noise", False))
    dissolve = _num(args, "dissolve", 0, 0, 1000) if "dissolve" in args else None
    if not bpy.app.binary_path:
        # Mantaflow aborts the whole process inside the bpy module (even Quick Smoke does), and a
        # domain is simulated on every scene update, so refuse before adding one.
        raise OpError("fluids need the Blender app: Mantaflow does not run inside the bpy Python module")
    cache = os.path.join(_cache_root(), f"fluid_{dom.name}")
    m = _mod_of(dom, "FLUID") or dom.modifiers.new("Fluid", "FLUID")
    m.fluid_type = "DOMAIN"
    d = m.domain_settings
    d.domain_type = kind
    d.resolution_max = res
    d.cache_type = "ALL"
    d.cache_directory = cache
    d.cache_frame_start, d.cache_frame_end = a, b
    d.use_noise = noise and kind == "GAS"
    if kind == "LIQUID":
        d.use_mesh = True
    if dissolve is not None and kind == "GAS":
        d.use_dissolve_smoke = True
        d.dissolve_speed = int(dissolve)
    dom.display_type = "WIRE"
    for fo, p in plan:
        fm = _mod_of(fo, "FLUID") or fo.modifiers.new("Fluid", "FLUID")
        fm.fluid_type = "FLOW"
        fm.flow_settings.flow_source = "MESH"
        for k, v in p.items():
            setattr(fm.flow_settings, k, v)
    for eo in effectors:
        em = _mod_of(eo, "FLUID") or eo.modifiers.new("Fluid", "FLUID")
        em.fluid_type = "EFFECTOR"
        em.effector_settings.effector_type = "COLLISION"
    return {"domain": dom.name, "kind": kind.lower(), "resolution": res, "frames": [a, b],
            "flows": [fo.name for fo, _ in plan], "effectors": [e.name for e in effectors]}


def op_ocean(args):
    name = _name(args, "object")
    o = bpy.data.objects.get(name)
    old = _mod_of(o, "OCEAN") if o is not None else None
    plan = {"resolution": _int(args, "resolution", 10, 1, 64), "spatial_size": int(_num(args, "size", 20, 0.1, 10000)),
            "wave_scale": _num(args, "wave_scale", 1, 0, 100), "choppiness": _num(args, "choppiness", 1, 0, 10),
            "wind_velocity": _num(args, "wind", 30, 0, 200), "random_seed": _int(args, "seed", 0, 0, 2**31 - 1),
            "spectrum": {"phillips": "PHILLIPS", "pierson_moskowitz": "PIERSON_MOSKOWITZ", "jonswap": "JONSWAP",
                         "texel_marsen_arsloe": "TEXEL_MARSEN_ARSLOE"}[_choice(args, "spectrum", "phillips", ("phillips", "pierson_moskowitz", "jonswap", "texel_marsen_arsloe"))]}
    if old:  # an ocean that is there keeps what was not mentioned
        argument = {"spatial_size": "size", "wind_velocity": "wind", "random_seed": "seed"}
        plan = {k: v for k, v in plan.items() if argument.get(k, k) in args}
    foam = _num(args, "foam", 0, 0, 1) if "foam" in args else None
    a, b = _frames(args)
    speed = _num(args, "speed", 1, 0, 100)
    if o is not None and o.type != "MESH":
        raise OpError(f"{name} is not a mesh")
    if o is None:
        me = bpy.data.meshes.new(name)
        me.from_pydata([(-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0)], [], [(0, 1, 2, 3)])
        o = bpy.data.objects.new(name, me)
        _scene().collection.objects.link(o)
    m = _mod_of(o, "OCEAN") or o.modifiers.new("Ocean", "OCEAN")
    m.geometry_mode = "GENERATE"
    m.size = 1.0
    for k, v in plan.items():
        setattr(m, k, v)
    if foam is not None:
        m.use_foam = True
        m.foam_coverage = foam
        m.foam_layer_name = "foam"
    path = m.path_from_id("time")
    # The sea starts at time 0 on the first frame, wherever the shot begins, and then runs in real seconds.
    r = _scene().render
    second = r.fps / r.fps_base
    ad = o.animation_data
    clock = next((fc for fc in ops._fcurves(ad) if fc.data_path == path and len(fc.keyframe_points) > 1), None) if ad and ad.action else None
    if old and clock:
        (fa, ta), (fb, tb) = clock.keyframe_points[0].co, clock.keyframe_points[-1].co
        if "frames" not in args:
            a, b = int(round(fa)), int(round(fb))
        if "speed" not in args and fb > fa:
            speed = round((tb - ta) * second / (fb - fa), 6)
    seconds = (b - a) / second
    if not (old and clock) or "frames" in args or "speed" in args:
        if clock:
            clock.keyframe_points.clear()
        m.time = 0.0
        o.keyframe_insert(path, frame=a)
        m.time = seconds * speed
        o.keyframe_insert(path, frame=b)
    ad = o.animation_data
    for fc in ops._fcurves(ad):
        if fc.data_path == path:
            for kp in fc.keyframe_points:
                kp.interpolation = "LINEAR"
    return {"object": o.name, "frames": [a, b], "resolution": m.resolution, "size_m": m.spatial_size,
            "sea_seconds": round(seconds * speed, 4)}


# ------------------------------------------------------------- baking

@contextlib.contextmanager
def _told_per_frame(what, last):
    """Blender plays the frames by itself here, so listen in to say how far it is."""
    def tell(sc, *_):
        ops.progress(f"{what} frame {sc.frame_current} of {last}")

    bpy.app.handlers.frame_change_post.append(tell)
    try:
        yield
    finally:
        bpy.app.handlers.frame_change_post.remove(tell)


def op_bake_physics(args):
    a, b = _frames(args)
    if args.get("free"):
        with bpy.context.temp_override(scene=_scene()):
            bpy.ops.ptcache.free_bake_all()
        for o, m in _fluid_domains():
            with _ctx([o]):
                bpy.ops.fluid.free_all()
        return {"freed": True}
    caches = _point_caches()
    domains = _fluid_domains()
    if not caches and not domains:
        raise OpError("nothing to bake: add rigid bodies, particles, cloth, soft bodies or a fluid first")
    if domains and not bpy.app.binary_path:
        raise OpError("fluid baking needs the Blender app: Mantaflow does not run inside the bpy Python module")
    sc = _scene()
    sc.frame_start, sc.frame_end = a, b
    for _label, pc in caches:
        pc.frame_start, pc.frame_end = a, b
    t0 = time.monotonic()
    if caches:
        with bpy.context.temp_override(scene=sc):
            bpy.ops.ptcache.free_bake_all()
            with _told_per_frame("baking", b):
                r = bpy.ops.ptcache.bake_all(bake=True)
        if "FINISHED" not in r:
            raise OpError("baking the simulation caches failed")
    fluids = []
    for o, m in domains:
        d = m.domain_settings
        d.cache_frame_start, d.cache_frame_end = a, b
        with _ctx([o]):
            bpy.ops.fluid.free_all()
            r = bpy.ops.fluid.bake_all()
        if "FINISHED" not in r:
            raise OpError(f"baking fluid domain {o.name} failed")
        fluids.append(o.name)
    secs = round(time.monotonic() - t0, 2)
    sc.frame_set(b)
    report = []
    for o in sc.objects:
        has = o.rigid_body or any(m.type in ("CLOTH", "SOFT_BODY", "FLUID") for m in o.modifiers) or len(o.particle_systems)
        if not has:
            continue
        e = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
        row = {"object": o.name, "location": [round(x, 3) for x in e.matrix_world.translation]}
        if o.type == "MESH" and e.data:
            zs = [(e.matrix_world @ v.co).z for v in e.data.vertices] if len(e.data.vertices) <= 200000 else []
            if zs:
                row["z_range"] = [round(min(zs), 3), round(max(zs), 3)]
            row["vertices"] = len(e.data.vertices)
        for ps in e.particle_systems:
            row.setdefault("particles_alive", 0)
            row["particles_alive"] += sum(1 for p in ps.particles if p.alive_state == "ALIVE")
        report.append(row)
    return {"frames": [a, b], "caches": [c for c, pc in caches], "fluids": fluids, "seconds": secs,
            "at_last_frame": report[:64]}


# ------------------------------------------------------------- simulation -> engine data

def _topology(me):
    # Equal vertex counts alone can't detect a change to edge or face connectivity.
    def indices(items, field, width=1):
        values = array("i", [0]) * (len(items) * width)
        items.foreach_get(field, values)
        return values

    return (len(me.vertices), indices(me.edges, "vertices", 2),
            indices(me.polygons, "loop_start"), indices(me.loops, "vertex_index"))


def op_sim_to_keys(args):
    objs = _names(args, "objects", n=64)
    if len(set(objs)) != len(objs):
        raise OpError("objects must be distinct")
    a, b = _frames(args)
    step = _int(args, "step", 1, 1, 100)
    sc = _scene()
    rigid = [o for o in objs if o.rigid_body and o.rigid_body.type == "ACTIVE"]
    deform = [o for o in objs if o not in rigid]
    frames = range(a, b + 1, step)
    if not 1 <= len(frames) <= MAX_BAKE_FRAMES:
        raise OpError(f"sample 1 to {MAX_BAKE_FRAMES} frames")
    for o in deform:
        if o.type != "MESH":
            raise OpError(f"{o.name} is neither a rigid body nor a mesh")
        if not any(m.type in ("CLOTH", "SOFT_BODY", "OCEAN", "FLUID", "WAVE", "DISPLACE") for m in o.modifiers):
            raise OpError(f"{o.name} has no simulation or deforming modifier to bake")
        # ponytail: a single modifier only. Isolate the evaluated stack before supporting partial bakes.
        if len(o.modifiers) != 1 or not o.modifiers[0].show_viewport:
            raise OpError(f"{o.name}: modifier stack must contain just the enabled simulation to bake")
        if o.data.shape_keys:
            raise OpError(f"{o.name} already has shape keys; bake into a copy")
        ad = o.animation_data
        if o.mode != "OBJECT" or not o.is_editable or not o.data.is_editable:
            raise OpError(f"{o.name}: bake an editable mesh in object mode")
        if o.data.users > 1 + o.data.use_fake_user or (ad and ad.action and ad.action.users > 1 + ad.action.use_fake_user):
            raise OpError(f"{o.name}: make mesh and action single-user before baking")
    result = {}
    rsamples = {o.name: [] for o in rigid}
    samples = {o.name: [] for o in deform}
    bases, topology = {}, {}
    total = 0
    original_frame, subframe = sc.frame_current, sc.frame_subframe
    try:
        Playback(sc).to(a)
        for f in frames:
            sc.frame_set(f)
            dg = bpy.context.evaluated_depsgraph_get()
            for o in rigid:
                rsamples[o.name].append(o.evaluated_get(dg).matrix_world.copy())
            for o in deform:
                e = o.evaluated_get(dg)
                if not e.is_evaluated:
                    raise OpError(f"{o.name}: mesh could not be evaluated in this view layer at frame {f}")
                me = e.data
                if f == a:
                    total += len(frames) * len(me.vertices)
                    if total > MAX_KEY_SAMPLES:
                        raise OpError(f"{o.name}: over {MAX_KEY_SAMPLES} vertex samples; raise step or shorten frames")
                    m = o.modifiers[0]
                    if m.type == "OCEAN" and m.geometry_mode == "GENERATE":
                        bases[o] = bpy.data.meshes.new_from_object(e, preserve_all_data_layers=True, depsgraph=dg)
                    topology[o] = _topology(bases.get(o, o.data))
                if len(me.vertices) != topology[o][0] or _topology(me) != topology[o]:
                    raise OpError(f"{o.name}: mesh topology changed at frame {f}")
                co = array("f", [0]) * (len(me.vertices) * 3)
                me.vertices.foreach_get("co", co)
                samples[o.name].append(co)
    except Exception:
        for me in bases.values():
            bpy.data.meshes.remove(me, do_unlink=False)
        sc.frame_set(original_frame, subframe=subframe)
        raise
    if rigid:
        for o in rigid:
            with _ctx([o]):
                bpy.ops.rigidbody.object_remove()
            o.parent = None
            o.rotation_mode = "XYZ"
            prev = None
            for f, mw in zip(frames, rsamples[o.name]):
                loc, rot, scale = mw.decompose()
                eul = rot.to_euler("XYZ", prev) if prev else rot.to_euler("XYZ")
                prev = eul
                o.location, o.rotation_euler, o.scale = loc, eul, scale
                for path in ("location", "rotation_euler"):
                    o.keyframe_insert(path, frame=f)
        result["rigid_keyed"] = [o.name for o in rigid]
    if deform:
        for o in deform:
            m = o.modifiers[0]
            prefix = m.path_from_id() + "."
            if o in bases:
                o.data = bases[o]
            o.modifiers.remove(m)
            cb = _channelbag(o)
            if cb is not None:
                for fc in [fc for fc in cb.fcurves if fc.data_path.startswith(prefix)]:
                    cb.fcurves.remove(fc)
            basis = o.shape_key_add(name="Basis", from_mix=False)
            for i, (f, co) in enumerate(zip(frames, samples[o.name])):
                k = o.shape_key_add(name=f"f{f:04d}", from_mix=False)
                k.data.foreach_set("co", co)
                for ff, val in ((f - step, 0.0), (f, 1.0), (f + step, 0.0)):
                    if a <= ff <= b or ff == f:
                        k.value = val
                        k.keyframe_insert("value", frame=ff)
            key = o.data.shape_keys
            for fc in ops._fcurves(key.animation_data):
                for kp in fc.keyframe_points:
                    kp.interpolation = "LINEAR"
            key.use_relative = True
            _ = basis
        result["shape_keyed"] = {o.name: len(frames) for o in deform}
    sc.frame_set(a)
    return {"frames": [a, b], "step": step, **result}


def op_particles_to_objects(args):
    o = _obj(_name(args, "emitter"))
    frame = _int(args, "frame", _scene().frame_current, 0, 1048574)
    limit = _int(args, "max", 2000, 1, 20000)
    cname = _name(args, "collection", required=False) or f"{o.name} particles"[:63]
    if bpy.data.collections.get(cname):
        raise OpError(f"a collection named {cname!r} exists")
    if not o.particle_systems:
        raise OpError(f"{o.name} has no particle system")
    sc = _scene()
    sc.frame_set(frame)
    dg = bpy.context.evaluated_depsgraph_get()
    found = []
    for inst in dg.object_instances:
        if inst.is_instance and inst.parent and inst.parent.original == o:
            found.append((inst.object.original, inst.matrix_world.copy()))
            if len(found) > limit:
                raise OpError(f"more than {limit} particle instances; raise max or lower the count")
    if not found:
        raise OpError("no instanced particles at that frame (render must be object or collection, and particles alive)")
    col = bpy.data.collections.new(cname)
    sc.collection.children.link(col)
    for i, (src, mw) in enumerate(found):
        c = src.copy()  # linked duplicate: shares mesh data, cheap in glTF
        c.name = f"{src.name}.p{i:04d}"[:63]
        c.matrix_world = mw
        col.objects.link(c)
    scales = [min(mw.to_scale()) for _src, mw in found]
    return {"collection": col.name, "objects": len(found), "frame": frame,
            "scale_range": [round(min(scales), 4), round(max(scales), 4)]}


def op_physics_info(args):
    sc = _scene()
    rows = []
    for o in sc.objects:
        kinds = []
        if o.rigid_body:
            kinds.append(f"rigid_body:{o.rigid_body.type.lower()}")
        if o.rigid_body_constraint:
            kinds.append(f"rigid_constraint:{o.rigid_body_constraint.type.lower()}")
        if o.field and o.field.type != "NONE":
            kinds.append(f"field:{o.field.type.lower()}")
        for m in o.modifiers:
            if m.type in ("CLOTH", "SOFT_BODY", "COLLISION", "OCEAN", "DYNAMIC_PAINT"):
                kinds.append(m.type.lower())
            elif m.type == "FLUID":
                kinds.append(f"fluid:{m.fluid_type.lower()}")
        for ps in o.particle_systems:
            kinds.append(f"particles:{ps.name}:{ps.settings.type.lower()}:{ps.settings.count}")
        if kinds:
            rows.append({"object": o.name, "physics": kinds})
    caches = [{"owner": n, "baked": pc.is_baked, "frames": [pc.frame_start, pc.frame_end]} for n, pc in _point_caches()]
    rbw = sc.rigidbody_world
    return {"objects": rows[:256], "caches": caches[:256], "gravity": [round(x, 3) for x in sc.gravity],
            "rigid_world": None if rbw is None else {"substeps": rbw.substeps_per_frame, "iterations": rbw.solver_iterations},
            "scene_frames": [sc.frame_start, sc.frame_end]}


OPS = {
    "rigid_body": op_rigid_body,
    "rigid_connect": op_rigid_connect,
    "particles": op_particles,
    "force_field": op_force_field,
    "cloth": op_cloth,
    "soft_body": op_soft_body,
    "collision": op_collision,
    "fluid": op_fluid,
    "ocean": op_ocean,
    "bake_physics": op_bake_physics,
    "sim_to_keys": op_sim_to_keys,
    "particles_to_objects": op_particles_to_objects,
    "physics_info": op_physics_info,
}
