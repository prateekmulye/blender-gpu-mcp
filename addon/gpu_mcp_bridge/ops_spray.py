"""Drops of water thrown up where something meets the water, and water that runs off what leaves it.
Every drop's whole flight is worked out once, so any frame can be shown or rendered on its own."""

import math
import re
import uuid

import bpy
import numpy as np

from .ops import OpError, _int, _name, _num, _obj, _scene, _vec
from .ops_micro import _set_input
from .ops_shots import _Places

G = 9.81
MOST = 320_000
FOOT = 0.2            # of its width: how far above the water vapour is whole
THICK = 0.6           # of vapour with haze 1: white, and the drops still show through it
ID = "bgmcp_spray_id"  # on a spray and on what it made: the same in both, whatever they are called later
BORN = "bgmcp_spray_born"  # on a vapour and all its parts, given once and never changed: copies share it, other vapours do not
PLACE = "bgmcp_place"      # on a collection or scene with vapour in it: a name can change
OFF_GROUND = .1       # m: a plant further from the ground than this hangs in the air or is buried


def _group():
    g = bpy.data.node_groups.get("Water Spray")
    if g:
        return g
    g = bpy.data.node_groups.new("Water Spray", "GeometryNodeTree")
    I = g.interface
    I.new_socket("Drops", in_out="INPUT", socket_type="NodeSocketGeometry")
    for n, v in (("Frames a second", 24.0), ("Water level", 0.0), ("Size", 1.0)):
        I.new_socket(n, in_out="INPUT", socket_type="NodeSocketFloat").default_value = v
    I.new_socket("Material", in_out="INPUT", socket_type="NodeSocketMaterial")
    I.new_socket("Drops", in_out="OUTPUT", socket_type="NodeSocketGeometry")

    def n(kind, ins=None, **kw):
        q = g.nodes.new(kind)
        for k, v in kw.items():
            setattr(q, k, v)
        for k, v in (ins or {}).items():
            if hasattr(v, "is_output"):
                g.links.new(v, q.inputs[k])
            else:
                q.inputs[k].default_value = v
        return q

    def m(op, a, b=0.0):
        return n("ShaderNodeMath", {0: a, 1: b}, operation=op).outputs[0]

    def v(op, a, b):
        return n("ShaderNodeVectorMath", {0: a, ("Scale" if op == "SCALE" else 1): b}, operation=op).outputs[0]

    def named(name, kind="FLOAT"):
        return n("GeometryNodeInputNamedAttribute", {"Name": name}, data_type=kind).outputs[0]
    i = n("NodeGroupInput").outputs
    frame = n("GeometryNodeInputSceneTime").outputs["Frame"]
    age = m("DIVIDE", m("SUBTRACT", frame, named("born")), i["Frames a second"])
    # small drops are slowed by the air, large ones hardly
    drag = named("drag")
    u = m("DIVIDE", m("SUBTRACT", 1.0, m("EXPONENT", m("MULTIPLY", m("MULTIPLY", age, drag), -1.0))), drag)
    fall = m("MULTIPLY", m("DIVIDE", m("SUBTRACT", age, u), drag), -G)
    speed = named("speed", "FLOAT_VECTOR")
    move = v("ADD", v("SCALE", speed, u), n("ShaderNodeCombineXYZ", {2: fall}).outputs[0])
    left = m("EXPONENT", m("MULTIPLY", m("MULTIPLY", age, drag), -1.0))
    now = v("ADD", v("SCALE", speed, left), n("ShaderNodeCombineXYZ", {2: m("MULTIPLY", m("DIVIDE", m("SUBTRACT", 1.0, left), drag), -G)}).outputs[0])
    kept = n("GeometryNodeStoreNamedAttribute", {"Geometry": i["Drops"], "Name": "going", "Value": now}, data_type="FLOAT_VECTOR", domain="POINT").outputs[0]
    put = n("GeometryNodeSetPosition", {"Geometry": kept, "Offset": move}).outputs[0]
    z = n("ShaderNodeSeparateXYZ", {0: n("GeometryNodeInputPosition").outputs[0]}).outputs[2]
    gone = n("FunctionNodeBooleanMath", {0: n("FunctionNodeCompare", {0: age, 1: 0.0}, operation="LESS_THAN").outputs[0],
                                         1: n("FunctionNodeCompare", {0: z, 1: i["Water level"]}, operation="LESS_THAN").outputs[0]}, operation="OR").outputs[0]
    left_ = n("GeometryNodeDeleteGeometry", {"Geometry": put, "Selection": gone}, domain="POINT").outputs[0]
    ball = n("GeometryNodeMeshIcoSphere", {"Radius": 1.0, "Subdivisions": 1}).outputs[0]
    ball = n("GeometryNodeSetShadeSmooth", {0: ball}).outputs[0]
    ball = n("GeometryNodeSetMaterial", {"Geometry": ball, "Material": i["Material"]}).outputs[0]
    going = named("going", "FLOAT_VECTOR")
    turn = n("FunctionNodeAlignRotationToVector", {"Vector": going}, axis="Z").outputs[0]
    size = m("MULTIPLY", named("size"), i["Size"])
    long_ = m("ADD", 1.0, m("MINIMUM", m("MULTIPLY", n("ShaderNodeVectorMath", {0: going}, operation="LENGTH").outputs["Value"], .12), 1.6))
    scale = v("SCALE", n("ShaderNodeCombineXYZ", {0: 1.0, 1: 1.0, 2: long_}).outputs[0], size)
    out = n("GeometryNodeInstanceOnPoints", {"Points": n("GeometryNodeMeshToPoints", {0: left_}).outputs[0], "Instance": ball, "Rotation": turn, "Scale": scale}).outputs[0]
    n("NodeGroupOutput", {0: out})
    return g


def _drop_look():
    m = bpy.data.materials.get("Water Drops")
    if m:
        return m
    m = bpy.data.materials.new("Water Drops")
    if hasattr(m, "use_nodes") and not m.node_tree:
        m.use_nodes = True
    p = next(q for q in m.node_tree.nodes if q.type == "BSDF_PRINCIPLED")
    p.inputs["Base Color"].default_value = (.93, .97, 1, 1)
    p.inputs["Roughness"].default_value = .04
    p.inputs["IOR"].default_value = 1.33
    p.inputs["Transmission Weight"].default_value = .35     # torn water is full of air: whiter than glass
    m.diffuse_color = (.85, .93, 1, 1)
    return m


def _vapour(name):
    """White vapour inside a dome of radius 1: dense low in the middle, torn at its edge, thinned by the object's own `thick`.
    `foot` is how far above its flat bottom it is whole, as a part of its height."""
    m = bpy.data.materials.new(name)
    if not m.node_tree:
        m.use_nodes = True
    t = m.node_tree
    t.nodes.clear()

    def n(kind, ins=None, **kw):
        q = t.nodes.new(kind)
        for k, v in kw.items():
            setattr(q, k, v)
        for k, v in (ins or {}).items():
            if hasattr(v, "is_output"):
                t.links.new(v, q.inputs[k])
            else:
                q.inputs[k].default_value = v
        return q

    def f(op, a, b=0.0):
        return n("ShaderNodeMath", {0: a, 1: b}, operation=op).outputs[0]

    def prop(k):
        return n("ShaderNodeAttribute", attribute_type="OBJECT", attribute_name=k).outputs["Fac"]
    p = n("ShaderNodeTexCoord").outputs["Object"]
    far = n("ShaderNodeVectorMath", {0: p}, operation="LENGTH").outputs["Value"]
    torn = n("ShaderNodeTexNoise", {"Vector": p, "W": f("MULTIPLY", prop("age"), .35), "Scale": 2.6, "Detail": 6.0, "Roughness": .62, "Distortion": .4}, noise_dimensions="4D").outputs[0]
    low = n("ShaderNodeMapRange", {0: n("ShaderNodeSeparateXYZ", {0: p}).outputs[2], 1: 0.0, 2: prop("foot"), 3: 0.0, 4: 1.0}, interpolation_type="SMOOTHSTEP").outputs[0]
    # the noise eats into it from outside and never reaches the dome itself, or its round edge shows
    field = f("SUBTRACT", f("ADD", .62, f("MULTIPLY", f("SUBTRACT", torn, .5), 1.5)), far)
    edge = n("ShaderNodeMapRange", {0: far, 1: .98, 2: .7, 3: 0.0, 4: 1.0}, interpolation_type="SMOOTHSTEP").outputs[0]
    body = f("MULTIPLY", n("ShaderNodeMapRange", {0: field, 1: -.12, 2: .5, 3: 0.0, 4: 1.0}, interpolation_type="SMOOTHSTEP").outputs[0], f("MULTIPLY", edge, low))
    white = n("ShaderNodeVolumeScatter", {"Color": (.96, .98, 1, 1), "Density": f("MULTIPLY", body, prop("thick")), "Anisotropy": .25}).outputs[0]
    # light thrown on from drop to drop inside a cloud makes it white; a render that follows light only once leaves it grey
    own = n("ShaderNodeEmission", {0: (.84, .93, 1, 1), 1: f("MULTIPLY", f("MULTIPLY", body, prop("thick")), prop("light"))}).outputs[0]
    n("ShaderNodeOutputMaterial", {1: n("ShaderNodeAddShader", {0: white, 1: own}).outputs[0]})
    return m


def _marked(x, key, part):
    x[ID], x["bgmcp_spray_part"], x["bgmcp_spray_name"] = key, part, x.name
    return x


def _bare(name):
    """A name without the number Blender puts behind it when the name is taken."""
    return re.sub(r"\.\d{3,}$", "", name)


def _parts(o):
    """All that one vapour is made of, besides the object: its shape, its motion, its materials."""
    act = o.animation_data and o.animation_data.action
    return [x for x in (o.data, act, *{q.material for q in o.material_slots if q.material}) if x]


def _own_vapour(ob):
    """splash number -> the vapour this spray made, and the names of what has its mark but may be somebody's copy.
    Copies carry the mark too, and names can be swapped, so among several nobody is picked: only what is alone counts."""
    key, here = ob.get(ID), set(ob.users_scene)
    if not key:
        return {}, []
    marked = [o for o in bpy.data.objects if o.get(ID) == key and o is not ob]
    kin = [o for o in marked if not o.library]
    near = [o for o in kin if here & set(o.users_scene)]
    clouds = [o for o in near if not o.get("bgmcp_spray")]
    rival = len(clouds) < len(near)               # a copy of the spray beside it
    twin = any(o.get("bgmcp_spray") and o not in near for o in kin)   # the whole scene was copied
    own, unsure = {}, []
    for o in clouds:
        part, act = int(o.get("bgmcp_spray_part", -1)), o.animation_data and o.animation_data.action
        alone = not rival and sum(q.get("bgmcp_spray_part") == part for q in clouds) == 1 and not o.override_library and o.type == "MESH"
        # one that is left may still be a copy whose first was deleted: the first has its name, or plays the action it was given
        named = any(x and x.name == x.get("bgmcp_spray_name") for x in (o, act)) or twin and _bare(o.name) == _bare(o.get("bgmcp_spray_name", ""))
        if alone and named:
            own[part] = o
        else:
            unsure.append(o.name)
    if not twin and not rival:                    # moved out of the scene by hand
        unsure += [o.name for o in kin if o not in near]
    linked = [o for o in marked if o.library and here & set(o.users_scene)]
    if not any(o.get("bgmcp_spray") for o in linked):
        unsure += [o.name for o in linked]
    if twin or rival or unsure:
        ob[ID] = uuid.uuid4().hex                 # from now on a spray of its own, and the others are nobody's
        for o in own.values():
            o[ID] = ob[ID]
            for x in [o, *_parts(o)] if twin else ():
                if x.users == 1 or x is o:
                    x["bgmcp_spray_name"] = x.name if _bare(x.name) == _bare(x.get("bgmcp_spray_name", "")) else ""
            if twin and [_bare(n) for n in _places(o)] == [_bare(n) for n in o.get("bgmcp_spray_in", ())]:
                o["bgmcp_spray_in"] = _places(o)      # each scene has its own from here on
    return own, sorted(unsure)


OURS = {ID, "bgmcp_spray_part", "bgmcp_spray_name", "bgmcp_spray_seal", "bgmcp_spray_in", "bgmcp_spray_light", BORN, "age", "thick", "foot"}
# All that is not compared, name by name: what the vapour's own motion sets, what follows from other settings, and what is only
# selected or open. Whatever is not here counts as handwork, also what a later Blender adds: then vapour stays that could have gone.
SKIP = {
    "ID": {"name", "name_full", "preview", "original", "tag"},             # the name is compared with the one it was given
    "Object": {"location", "scale", "hide_render", "hide_viewport", "dimensions", "matrix_world", "matrix_local", "matrix_basis",
               "active_material", "active_material_index", "active_shape_key", "active_shape_key_index"},
    "Mesh": {"loop_triangles", "loop_triangle_polygons", "vertex_normals", "polygon_normals", "corner_normals"},
    "MeshVertex": {"select"}, "MeshEdge": {"select"}, "MeshPolygon": {"select"},
    "Material": {"paint_active_slot", "paint_clone_slot"},
    "NodeTree": {"nodes_active"}, "Node": {"select", "location_absolute"},
    "Action": {"fcurves", "groups", "curve_frame_range"},                  # what its layers hold, once more
    "ActionSlot": {"select", "show_expanded", "active"}, "ActionGroup": {"channels", "select", "show_expanded", "show_expanded_graph"},
    "FCurve": {"select", "group"}, "FModifier": {"active", "show_expanded"},
    "Keyframe": {"select_control_point", "select_left_handle", "select_right_handle"},
    "AnimData": {"action_suitable_slots"}, "NlaTrack": {"select"}, "NlaStrip": {"select"},
}
SELECTED = {".select_vert", ".select_edge", ".select_poly"}
NUMBERS = {"FLOAT": "f", "INT": "i", "BOOLEAN": "?", "ENUM": "i"}


def _skipped(rna):
    out, r = {"rna_type"}, rna
    while r:
        out |= SKIP.get(r.identifier, set())
        r = r.base
    return out


def _value(x, q):
    v = getattr(x, q.identifier)
    if getattr(q, "is_array", False):
        return [float(y) for y in np.ravel(np.array(v))]
    return v if q.type == "FLOAT" else sorted(v) if isinstance(v, set) else str(v)


def _all_of(c, seen):
    """Every member of a collection. Numbers are read for all members at once: a long motion has a hundred thousand of them."""
    c = [a for a in c if not (isinstance(a, bpy.types.Attribute) and a.name in SELECTED)] if any(isinstance(a, bpy.types.Attribute) for a in c[:1]) else c
    n = len(c)
    if not n:
        return 0
    if n < 8 or isinstance(c, list) or len({type(x) for x in c}) > 1 or isinstance(c[0], (bpy.types.ID, bpy.types.Node, bpy.types.NodeSocket)):
        return [_walk(x, seen) for x in c]
    rna, out, rest = c[0].bl_rna, [n], []
    skip = _skipped(rna)
    for q in rna.properties:
        k = q.identifier
        if k in skip or q.is_readonly and q.type not in ("POINTER", "COLLECTION"):
            continue
        if q.type in NUMBERS and not (q.type == "ENUM" and q.is_enum_flag) and (rna.identifier, k) != ("MeshPolygon", "vertices"):   # not all have as many
            size = len(np.ravel(np.array(getattr(c[0], k)))) if getattr(q, "is_array", False) else 1
            got = np.empty(n * size, NUMBERS[q.type])
            c.foreach_get(k, got)
            out.append((k, (got + 0.0 if q.type == "FLOAT" else got).tobytes()))
        else:
            rest.append(q)
    return out + [[_member(x, q, seen) for x in c] for q in rest]


def _called(v):
    """A data-block another one refers to, by its name. What was made here is given by what it is, as copies and sprays get new names;
    it is compared on its own, and whose it is in _all_ours."""
    return (type(v).__name__, v["bgmcp_spray_part"]) if "bgmcp_spray_part" in v else v.name_full


def _member(x, q, seen):
    if q.type == "COLLECTION":
        return _all_of(getattr(x, q.identifier), seen)
    if q.type != "POINTER":
        return _value(x, q)
    v = getattr(x, q.identifier)
    if v is None or isinstance(v, bpy.types.ID) and not v.is_embedded_data:
        return v and _called(v)
    if isinstance(v, (bpy.types.Node, bpy.types.NodeSocket)):
        return v.name, getattr(v, "identifier", "")
    return _walk(v, seen)


def _walk(x, seen=()):
    """All settings of anything in Blender and of its parts, as plain values. Other data-blocks are given by their name."""
    if isinstance(x, bpy.types.ID) and seen and not x.is_embedded_data:
        return _called(x)
    me = (type(x).__name__, x.as_pointer())
    if me in seen:                                 # a part that points back to what it is in
        return "above"
    seen, skip = (*seen, me), _skipped(x.bl_rna)
    out = [(q.identifier, _member(x, q, seen)) for q in x.bl_rna.properties
           if q.identifier not in skip and (q.type in ("POINTER", "COLLECTION") or not q.is_readonly)]
    try:
        own = [(k, str(x[k])) for k in sorted(x.keys()) if k not in OURS]
    except TypeError:                              # not everything can hold notes
        own = []
    return type(x).__name__, out, own


def _seal(x):
    import hashlib
    return hashlib.sha1(repr(_walk(x)).encode()).hexdigest()


def _untouched(x):
    """Made here, and not one setting, name or value on it changed since."""
    return not x.library and x.name == x.get("bgmcp_spray_name") and x.get("bgmcp_spray_seal") == _seal(x)


def _places(o, stamp=False):
    """Where an object is seen, each as kind, mark and name: its collections, the scenes those are in, and how many objects show
    them once more. With stamp, places that have no mark get one."""
    roots = {s.collection: s for s in bpy.data.scenes}
    around = {c for c in bpy.data.collections if o.name in c.all_objects and c.all_objects[o.name] == o}
    out = []
    for kind, x in [("in", roots.get(c) or c) for c in o.users_collection] + [("seen in", s) for s in o.users_scene]:
        if stamp and not x.library and PLACE not in x:
            x[PLACE] = uuid.uuid4().hex
        out.append(f"{kind}|{x.get(PLACE, '')}|{x.name_full}")
    return [*sorted(out), str(sum(q.instance_type == "COLLECTION" and q.instance_collection in around for q in bpy.data.objects))]


def _as_put(o):
    """Whether it is where it was put. A place may have been renamed; where several have the same mark, as in copies, its name decides."""
    marks = [x.get(PLACE) for c in (bpy.data.scenes, bpy.data.collections) for x in c]

    def plain(places):
        return sorted(p.rsplit("|", 1)[0] if p.count("|") > 1 and marks.count(p.split("|")[1]) == 1 else p for p in places)
    return plain(_places(o)) == plain(o.get("bgmcp_spray_in", ()))


def _by_hand(o):
    """What its new motion is about to set and no motion or driver of its own sets now, with the values it has."""
    ad, held = o.animation_data, set()
    act = ad and ad.action
    for c in [c for y in act.layers for z in y.strips for b in z.channelbags if b.slot == ad.action_slot for c in b.fcurves] if act else ():
        if not (c.mute or c.group and c.group.mute) and (c.keyframe_points or c.sampled_points or c.modifiers):
            held.add((c.data_path, c.array_index))
    held |= {(c.data_path, c.array_index) for c in (ad.drivers if ad else ())}
    out = {k: [round(x, 4) for x in getattr(o, k)] for k in ("location", "scale") if any((k, i) not in held for i in range(3))}
    if ('["thick"]', 0) not in held:
        out["thick"] = round(float(o.get("thick", 0)), 5)
    for k in ("hide_render", "hide_viewport"):
        if (k, 0) not in held:
            out[k] = getattr(o, k)
    if "bgmcp_spray_light" in o and o.get("light") != o["bgmcp_spray_light"]:
        out["light"] = o.get("light")
    return [{"vapour": o.name, **out}] if out else []


def _all_ours(o, spray):
    """Whether a vapour can go without anything of an artist's going with it: it and all it is made of are as they were
    made, it is where it was put and nowhere else, and nothing in the file refers to it: no child, no constraint, no driver,
    no setting of a scene."""
    at = {*o.users_scene, *(c for c in o.users_collection if not c.is_embedded_data)}      # a scene counts for a collection in it, too
    who = bpy.data.user_map(subset={o})[o]
    whole = all(_untouched(x) and x.get(BORN) == o.get(BORN) and x.get("bgmcp_spray_part") == o.get("bgmcp_spray_part") for x in (o, *_parts(o)))
    return (whole and o.parent == spray and _as_put(o)
            and who <= at | {o} and o.users == len(o.users_collection))


def _clear_vapour(o):
    """Take away one vapour that is all ours."""
    parts = _parts(o)
    bpy.data.objects.remove(o)
    for x in sorted(parts, key=lambda x: isinstance(x, bpy.types.Material)):     # a mesh lets go of its materials first
        if not x.users:
            {"Mesh": bpy.data.meshes, "Action": bpy.data.actions, "Material": bpy.data.materials}[type(x).__name__].remove(x)


def _haze(e):
    """The settings of a splash's vapour, or None. Read before anything is changed."""
    amount = _num(e, "haze", 0, 0, 20)
    got = {"amount": amount, "seconds": _num(e, "haze_seconds", 5, .2, 600), "light": _num(e, "haze_light", 0.0, 0, 1000)}
    if not amount:
        return None
    if e.get("object") or e.get("seconds") or e.get("kind") == "drip" or e.get("at") is None:
        raise OpError("haze needs a single splash with at: it hangs where something hard hit the water")
    return got


def _hang(ob, name, e, i, a, level, start, fps, set_, parent, key):
    """The vapour one hard splash leaves: it bursts up with the drops, then hangs, spreads, drifts and thins out.
    ob is the vapour this splash had before: it keeps its name, its paint and all else an artist did to it but its motion."""
    fresh = ob is None or _untouched(ob)
    lost = []
    hard, wide, seconds = _num(e, "hard", 1.0, .01, 50), _num(e, "width", .5, .001, 200), set_["seconds"]
    if ob is None:
        k, rings = 32, 9
        up = np.linspace(0, math.pi / 2, rings)[:-1]
        P = [(math.cos(u) * math.cos(w), math.cos(u) * math.sin(w), math.sin(u)) for u in up for w in np.arange(k) * 2 * math.pi / k] + [(0, 0, 1)]
        top = len(P) - 1
        F = [(r * k + j, r * k + (j + 1) % k, (r + 1) * k + (j + 1) % k, (r + 1) * k + j) for r in range(rings - 2) for j in range(k)]
        F += [((rings - 2) * k + j, (rings - 2) * k + (j + 1) % k, top) for j in range(k)] + [tuple(range(k - 1, -1, -1))]
        me = _marked(bpy.data.meshes.new(f"{name} Haze {i + 1}"), key, i)
        me.from_pydata(P, [], F)
        look = _marked(_vapour(me.name), key, i)
        me.materials.append(look)
        for x in (me, look):
            x["bgmcp_spray_seal"] = _seal(x)
        ob = bpy.data.objects.new(f"{name} Haze {i + 1}", me)
        for c in parent.users_collection:
            c.objects.link(ob)
        _marked(ob, key, i)
        ob["bgmcp_spray_in"] = _places(ob, stamp=True)
        ob.parent = parent                              # a spray that is moved takes its vapour with it
        me[BORN] = look[BORN] = ob[BORN] = uuid.uuid4().hex
    else:
        lost = _by_hand(ob)
    ob[ID], ob["bgmcp_spray_light"] = key, set_["light"]
    ob["age"], ob["thick"], ob["light"], ob["foot"] = 0.0, 0.0, set_["light"], .1
    frames = np.arange(start + int(round(a * fps)), start + int(math.ceil((a + seconds) * fps)) + 1)
    t = (frames - start) / fps - a
    u = np.clip(t / seconds, 0, 1)
    burst = 1 - np.exp(-np.maximum(t, 0) / .38)
    across = wide * (1.0 + 1.5 * burst + 1.3 * u)
    # its flat bottom stays above the waves: where they cut through it, their outline showed
    high = (.25 * hard ** .8 + .3 * wide) * 4.2 * (.08 + .92 * burst) * (1 - .45 * u)
    at = np.asarray(_vec(e, "at", None), float)
    thick = set_["amount"] * THICK / wide * np.clip(t / .12, 0, 1) * (1 - u * u) ** 1.5
    foot = np.clip(FOOT * wide / high, .005, .12)       # a length, not a share of its height: a high one would float
    from .ops_motion import _curve, _new_action
    ad = ob.animation_data or ob.animation_data_create()
    before = ad.action
    act, slot, bag = _new_action(f"{ob.name} Move", "OBJECT", ob.name)
    for (path, k), v in {("location", 0): at[0] + .25 * t, ("location", 1): at[1] + .1 * t, ("location", 2): np.full(len(t), level + .06 * wide),
                         ("scale", 0): across, ("scale", 1): across, ("scale", 2): high,
                         ('["age"]', 0): t, ('["thick"]', 0): thick, ('["foot"]', 0): foot}.items():
        _curve(bag, path, k, "Move", frames, np.asarray(v, float))
    ad.action, ad.action_slot = act, slot
    for hide, fr in ((True, frames[0] - 1), (False, frames[0]), (True, frames[-1])):
        ob.hide_render = ob.hide_viewport = hide
        ob.keyframe_insert("hide_render", frame=int(fr)); ob.keyframe_insert("hide_viewport", frame=int(fr))
    kept = []
    if before and not before.users - before.use_fake_user:
        if _untouched(before):
            bpy.data.actions.remove(before)
        else:
            before.use_fake_user = True                 # nobody uses it now, so Blender would drop it on saving
            kept = [before.name]
    if f"{ob.name} Move" not in bpy.data.actions:
        act.name = f"{ob.name} Move"
    for x in (act, ob) if fresh else (act,):
        _marked(x, key, i)
        x[BORN] = ob.get(BORN, "")
        x["bgmcp_spray_seal"] = _seal(x)
    return {"haze": ob.name, "frames": [int(frames[0]), int(frames[-1])]}, kept, lost


def _for_vapour(scenes, hazes):
    """Set up the scenes a vapour is in, so that it renders white, and say what was changed and what their engine makes of it."""
    more, raised = {}, []
    if any(h and not h["light"] for h in hazes):
        # light thrown on from drop to drop is what makes a cloud white; followed only once it renders as smoke
        for s in scenes:
            if hasattr(s, "cycles") and s.cycles.volume_bounces < 4:
                s.cycles.volume_bounces = 4
                raised.append(s.name)
    if raised:
        more["render"] = f"volume bounces raised to 4 in {', '.join(raised)}: with fewer Cycles draws vapour as dark smoke, haze_light above 0 does without"
    quick = [s.name for s in scenes if "EEVEE" in s.render.engine]
    if quick:
        more["eevee"] = f"{', '.join(quick)} renders with EEVEE, which draws vapour thinner and leaves it out of the water's mirror image; haze 5 with haze_light 0.5 reads well there"
    return more


def _landed(P, V, k, level):
    """Seconds until each drop is back in the water. A drop's height only curves down, so it crosses the water once."""
    lo, hi = np.zeros(len(P)), np.full(len(P), 1.0)

    def z(t):
        u = (1 - np.exp(-t * k)) / k
        return P[:, 2] + V[:, 2] * u - G * (t - u) / k - level
    for _ in range(12):
        hi = np.where(z(hi) > 0, hi * 2, hi)
    for _ in range(24):
        mid = (lo + hi) / 2
        above = z(mid) > 0
        lo, hi = np.where(above, mid, lo), np.where(above, hi, mid)
    return hi


def op_water_spray(args):
    scene = _scene()
    fps = scene.render.fps / scene.render.fps_base
    start = _int(args, "frame_start", scene.frame_start, -100000, 1000000)
    name = _name({"name": args.get("name") or "Spray"}, "name")
    same = [o for o in bpy.data.objects if o.name == name]       # a linked object can have the same name as one of this file
    old = next((o for o in same if not o.library), same[0] if same else None)
    if old and not (args.get("replace") and old.get("bgmcp_spray")):
        raise OpError(f"an object named {name} already exists" + ("" if args.get("replace") else "; replace makes this spray again"))
    if old and (old.library or old.override_library):
        lib = (old.library or old.override_library.reference.library).name
        raise OpError(f"{name} is linked from {lib}, and Blender drops what is changed here; change it in {lib}, or give another name to make a new spray")
    away = bool(old and old.users_scene and scene not in old.users_scene)
    if away:                                                    # it keeps the time of the scene it is in
        scene = old.users_scene[0]
        fps = scene.render.fps / scene.render.fps_base
        start = _int(args, "frame_start", scene.frame_start, -100000, 1000000)
        if any(e.get("object") for e in args.get("splashes") or []):
            raise OpError(f"{name} is in the scene {scene.name}, which is not the open one: what it follows can only be read there. Open that scene first")
    level = _num(args, "water_level", 0.0, -1e4, 1e4)
    events = args.get("splashes") or []
    if not events:
        raise OpError("give at least one splash")
    hazes = [_haze(e) for e in events]
    seed = _int(args, "seed", 1, 0, 2147483647)
    rng, cap = np.random.default_rng(seed), np.random.default_rng([seed, 1])
    span = [(float(e["t"]), float(e["t"]) + _num(e, "seconds", 0.0, 0, 600)) for e in events]
    f0 = int(math.floor(min(a for a, _ in span) * fps)) - 3
    count = int(math.ceil(max(b for _, b in span) * fps)) + 4 - f0
    follow = _Places(scene, start + f0, count, fps)
    for e in events:
        if e.get("object"):
            follow.want(e)
    follow.read()
    tt = (np.arange(count) + f0) / fps
    P, V, B, S, D, made = [], [], [], [], [], []
    for e, (a, b) in zip(events, span):
        hard, wide = _num(e, "hard", 1.0, .01, 50), _num(e, "width", .5, .001, 200)
        n = _int(e, "drops", int(min(20000, 2600 * hard * max(1.0, (b - a) * 1.5))), 1, 50000)
        t = a + (b - a) * rng.random(n) + (.07 * rng.random(n) if b == a else 0)
        if e.get("object"):
            q = follow.get(e, 0)
            at = np.stack([np.interp(t, tt, q[:, j]) for j in range(3)], 1) + np.asarray(_vec(e, "offset", (0, 0, 0)), float)
            drift = np.stack([np.interp(t, tt, np.gradient(q[:, j], 1 / fps)) for j in range(3)], 1)
        else:
            at = np.tile(np.asarray(_vec(e, "at", None), float), (n, 1)); drift = np.zeros((n, 3))
        near = e.get("only_below")                          # wakes and drips stop once it is high above the water
        ang, r = 2 * np.pi * rng.random(n), np.sqrt(rng.random(n))
        ring = np.stack([np.cos(ang), np.sin(ang), 0 * ang], 1)
        kind = e.get("kind", "splash")
        if kind == "drip":                                  # falls off: carried by what it fell from
            p = at + rng.normal(size=(n, 3)) * wide * .5
            v = drift * _num(e, "carry", .75, 0, 1) + rng.normal(size=(n, 3)) * .35 * hard
        else:                                               # a crown: steep and fast near the edge, lower outside
            rim = wide * (.55 + .5 * r)
            p = at + ring * rim[:, None]; p[:, 2] = level + .01
            up = 3.4 * hard ** .5 * (.25 + .75 * rng.random(n) ** 1.6)
            out = up * (.22 + .38 * rng.random(n))
            clump = 1 + .45 * np.sin(ang * 5 + 3 * rng.random()) * rng.random(n)     # fingers, not an even ring
            v = ring * out[:, None] + np.array([0, 0, 1.0]) * (up * clump)[:, None] + drift * [.35, .35, 0]
        size = _num(e, "drop_size", .0075, .0005, 5) * np.exp(rng.normal(size=n) * .55) * (1 if kind == "drip" else hard ** .3)
        drag = np.clip(.008 / size, .15, 6)
        if kind != "drip" or e.get("largest") is not None:  # its own dice, so that all other drops stay as they are;
                                                            # a drop made smaller still flies with the water it was torn from
            most = _num(e, "largest", 0, .0005, 5) if e.get("largest") is not None else 2 * _num(e, "drop_size", .0075, .0005, 5) * hard ** .2
            if size.max() > most:
                size = np.where(size > most, most * (.45 + .55 * cap.random(n)), size)
        keep = np.ones(n, bool) if near is None else at[:, 2] < level + float(near)
        P.append(p[keep]); V.append(v[keep]); B.append((t * fps + start)[keep]); S.append(size[keep]); D.append(drag[keep])
        made.append({"t": round(a, 2), "drops": int(keep.sum()), "drop_mm": [round(float(x) * 1000, 1) for x in (np.median(size[keep]), size[keep].max())] if keep.any() else []})
    P, V, B, S, D = (np.concatenate(x) for x in (P, V, B, S, D))
    if len(P) > MOST:
        raise OpError(f"{len(P)} drops are too many; at most {MOST}")
    if not len(P):
        raise OpError("no drops: nothing was near the water at those times")
    me = bpy.data.meshes.new(name)
    me.from_pydata(P.tolist(), [], [])
    for k, x, kind in (("born", B, "FLOAT"), ("size", S, "FLOAT"), ("drag", D, "FLOAT"), ("speed", V, "FLOAT_VECTOR")):
        me.attributes.new(k, kind, "POINT").data.foreach_set("vector" if kind == "FLOAT_VECTOR" else "value", x.astype("f").ravel())
    mat = _drop_look()
    if old:
        ob, was = old, old.data
        ob.data = me
        if not was.users:
            bpy.data.meshes.remove(was)
        for m in [m for m in ob.modifiers if m.name == "Water Spray"]:
            ob.modifiers.remove(m)
    else:
        ob = bpy.data.objects.new(name, me)
    if not ob.users_collection:
        scene.collection.objects.link(ob)
    ob["bgmcp_spray"] = True
    me.materials.append(mat)
    mod = ob.modifiers.new("Water Spray", "NODES")
    mod.node_group = _group()
    ids = {s.name: s.identifier for s in mod.node_group.interface.items_tree if s.in_out == "INPUT"}
    for k, x in (("Frames a second", float(fps)), ("Water level", level - .02), ("Material", mat)):
        _set_input(mod, ids[k], x)
    mine, unsure = _own_vapour(ob)
    key = ob[ID] = ob.get(ID) or uuid.uuid4().hex
    ob["bgmcp_spray_part"], ob["bgmcp_spray_name"] = -1, ob.name
    kept, left, lost = [], [], []
    for i, (e, (a, _), h) in enumerate(zip(events, span, hazes)):
        if h:
            got, stays, gone = _hang(mine.pop(i, None), name, e, i, a, level, start, fps, h, ob, key)
            made[i].update(got); kept += stays; lost += gone
    for o in mine.values():                             # vapour of a splash that has none any more
        if _all_ours(o, ob):
            _clear_vapour(o)
        else:
            left.append(o.name)
    more = {}
    if any(hazes):
        more.update(_for_vapour(ob.users_scene, hazes))
    if kept:
        more["kept"] = kept
        more["note"] = "motion changed by hand on vapour that was made again: kept in the file, not in use"
    if lost:
        more["replaced"] = lost
        more["replaced_note"] = "no motion of its own set these when the vapour was made again; its new motion sets them now, and these are the values they had"
    if left or unsure:
        more["not_touched"] = left + unsure
        more["not_touched_note"] = "vapour left as it is, because it was changed by hand or a copy makes it unclear whose it is; look whether it is still wanted, delete_object takes it away"
    if away:
        more["scene"] = scene.name
    bpy.context.view_layer.update()
    last = B + _landed(P, V, D, level - .02) * fps
    return {"spray": name, "drops": len(P), "splashes": made, "frames": [int(math.ceil(B.min())), int(last.max())], **more}


def op_plants_clear(args):
    """Take away the loose points of one plant mesh that stand under water or under another surface.
    With a ground, what counts is whether the ground at that place is under the surface: plants an
    artist pasted keep their height when a lake is dug below them, and would hang over the water."""
    ob, over = _obj(args.get("plants")), _obj(args.get("under"))
    ground = _obj(args["ground"]) if args.get("ground") else None
    if any(o.type != "MESH" for o in (ob, over, ground) if o):
        raise OpError("plants, under and ground must be meshes")
    if args.get("settle") and not ground:
        raise OpError("settle needs ground: what the plants are set down on")
    if len(ob.data.edges) or len(ob.data.polygons):
        raise OpError(f"{ob.name} is a shape, not a layer of plants; nothing was changed")
    if ob.data.users > 1:
        raise OpError(f"{ob.name} shares its plants with another object, which would lose them too; make it a real copy first")
    import bmesh
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    bpy.context.view_layer.update()
    deps = bpy.context.evaluated_depsgraph_get()

    def tree_of(o):
        e = o.evaluated_get(deps)
        shape = e.to_mesh()
        bm = bmesh.new(); bm.from_mesh(shape); bm.transform(o.matrix_world)
        tree = BVHTree.FromBMesh(bm); bm.free(); e.to_mesh_clear()
        return tree

    roof, soil = tree_of(over), tree_of(ground) if ground else None
    M = ob.matrix_world
    up, down, hi = Vector((0, 0, 1)), Vector((0, 0, -1)), 1e5
    gone, no_ground, loose = [], 0, []
    for q in ob.data.vertices:
        c = M @ q.co
        if soil:
            stood = c
            c = soil.ray_cast(Vector((c.x, c.y, hi)), down)[0]
            if c is None:
                no_ground += 1
                continue
            if abs(stood.z - c.z) > OFF_GROUND and not roof.ray_cast(c + up * 1e-3, up)[0]:
                loose.append((q.index, c))
        if roof.ray_cast(c + up * 1e-3, up)[0]:
            gone.append(q.index)
    total = len(ob.data.vertices)
    if args.get("settle") and not args.get("only_count"):
        back = M.inverted()
        for i, c in loose:
            ob.data.vertices[i].co = back @ c
        ob.data.update()
    if gone and not args.get("only_count"):
        bm = bmesh.new(); bm.from_mesh(ob.data); bm.verts.ensure_lookup_table()
        bmesh.ops.delete(bm, geom=[bm.verts[i] for i in gone], context="VERTS")
        bm.to_mesh(ob.data); bm.free(); ob.data.update()
    return {"plants": ob.name, "cleared" if not args.get("only_count") else "would_clear": len(gone), "left": total - len(gone),
            **({("would_settle" if args.get("only_count") else "settled") if args.get("settle") else "off_the_ground": len(loose)} if soil else {}),
            **({"note": f"{no_ground} plants stand beside {ground.name} and stay"} if no_ground else {})}


OPS = {"water_spray": op_water_spray, "plants_clear": op_plants_clear}
