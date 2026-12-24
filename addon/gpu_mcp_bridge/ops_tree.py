"""Layout toolset, part one: how the scene is put together.

scene_tree answers questions about hierarchy, collections, view layers, copies and
shared data in one compact reply. scene_group changes parents and collections
without moving anything: only the link and its offset are written, so an object's
own location, rotation, scale, keys and drivers stay as the artist left them.
"""

import json

import bpy
import mathutils

from . import layout_geo as G
from .ops import OpError, _choice, _int, _name, _obj, _scene

ISOLATED = "bgmcp_isolated"


# ---------------------------------------------------------------- reading

def _layer(name):
    if name is None:
        return bpy.context.view_layer
    v = _scene().view_layers.get(name)
    if v is None:
        raise OpError(f"no view layer {name!r}; there are {', '.join(x.name for x in _scene().view_layers)}")
    return v


def _paths(layer):
    """For each collection of a view layer, why it is not seen: [(collection, reasons for the render, reasons for the screen)]."""
    out = []

    def walk(lc, render, screen):
        c = lc.collection
        if lc.exclude:
            why = f"collection {c.name} is excluded from view layer {layer.name}"
            render, screen = [*render, why], [*screen, why]
        if c.hide_render:
            render = [*render, f"collection {c.name} is off for renders"]
        if c.hide_viewport:
            screen = [*screen, f"collection {c.name} is off in viewports"]
        if lc.hide_viewport:
            screen = [*screen, f"collection {c.name} is hidden in view layer {layer.name}"]
        out.append((c, render, screen, lc))
        for k in lc.children:
            walk(k, render, screen)
    walk(layer.layer_collection, [], [])
    return out


class View:
    """What a view layer shows, and why it does not show the rest."""

    def __init__(self, layer):
        self.layer, self.of = layer, {}
        for c, render, screen, _lc in _paths(layer):
            for o in c.objects:
                self.of.setdefault(o.name, []).append((render, screen))

    def why(self, o):
        """(reasons it is not rendered, reasons it is not on screen). An object is seen if any of its collections is."""
        paths = self.of.get(o.name, [])
        render = [] if any(not p[0] for p in paths) else [w for p in paths for w in p[0]] or [f"not in view layer {self.layer.name}"]
        screen = [] if any(not p[1] for p in paths) else [w for p in paths for w in p[1]] or [f"not in view layer {self.layer.name}"]
        if o.hide_render:
            render = [*render, "the object is off for renders"]
        if o.hide_viewport:
            screen = [*screen, "the object is off in viewports"]
        try:
            if o.hide_get(view_layer=self.layer):
                screen = [*screen, f"the object is hidden in view layer {self.layer.name}"]
        except RuntimeError:  # not in this layer
            pass
        return list(dict.fromkeys(render)), list(dict.fromkeys(screen))


def _sharers(o):
    if o.data is None or o.data.users < 2:
        return []
    return [x.name for x in bpy.data.objects if x.data == o.data and x != o]


def _nested(o, find, view, limit):
    """Objects inside the collection an instancer shows, however deep: they are in no list of the scene's objects."""
    out = []

    def walk(inst, matrix, trail, why):
        c = inst.instance_collection
        if c is None or len(trail) > 16:
            return
        base = matrix @ mathutils.Matrix.Translation(-c.instance_offset)
        if c.hide_render:
            why = [*why, f"collection {c.name} is off for renders"]
        for x in c.all_objects:
            if len(out) >= limit:
                return
            at = base @ x.matrix_world
            hidden = [*why, *([f"{x.name} is off for renders"] if x.hide_render else [])]
            if G.matches(x.name, find):
                row = {"name": x.name, "type": x.type, "inside": trail, "collection": c.name, "world_location": G.r3(at.translation)}
                if hidden:
                    row["not_rendered"] = hidden
                out.append(row)
            if x.instance_type == "COLLECTION":
                walk(x, at, [*trail, x.name], hidden)
    walk(o, o.matrix_world, [o.name], view.why(o)[0])
    return out


def _row(o, view, scene, detail):
    row = {"name": o.name, "type": o.type}
    if o.parent:
        row["parent"] = o.parent.name
        if o.parent_type == "BONE":
            row["parent_bone"] = o.parent_bone
    if o.children:
        row["children"] = len(o.children)
    row["collections"] = [c.name for c in o.users_collection]
    row["world_location"] = G.r3(o.matrix_world.translation)
    if any(o.dimensions):
        row["size_m"] = G.r3(v * scene.unit_settings.scale_length for v in o.dimensions)
    render, screen = view.why(o)
    if render:
        row["not_rendered"] = render
    if screen:
        row["not_on_screen"] = screen
    if o.instance_type == "COLLECTION" and o.instance_collection:
        row["shows_collection"] = o.instance_collection.name
    shared = _sharers(o)
    if shared:
        row["shares_data_with"] = shared[:10]
        if len(shared) > 10:
            row["shares_data_with_more"] = len(shared) - 10
    if o.library:
        row["linked_from"] = bpy.path.basename(o.library.filepath)
    if o.override_library:
        row["local_override_of"] = o.override_library.reference.name if o.override_library.reference else "missing"
    if G.moves(o):
        row["animated"] = True
    if any(o.lock_location) or any(o.lock_rotation) or any(o.lock_scale):
        row["locked"] = [k for k in ("location", "rotation", "scale") if any(getattr(o, "lock_" + k))]
    if detail:
        loc, rot, scale = o.matrix_world.decompose()
        row["world_rotation_deg"] = [round(v * 57.29577951308232, 3) for v in rot.to_euler("XYZ")]
        row["world_scale"] = G.r3(scale, 4)
        row["own_location"] = G.r3(o.location)
        if o.type in G.SOLID:
            t = G.Thing(o.name, o, o.evaluated_get(bpy.context.evaluated_depsgraph_get()).matrix_world)
            if t.geo:
                lo, hi = t.box
                row["world_box"] = [G.r3(lo), G.r3(hi)]
                row["origin_from_base_middle"] = G.r3(o.matrix_world.translation - mathutils.Vector(((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2])))
        if o.constraints:
            row["constraints"] = [c.type for c in o.constraints if not c.mute]
        if o.modifiers:
            row["modifiers"] = [m.type for m in o.modifiers]
    return row


ONLY = {
    "hidden": lambda o, v: any(v.why(o)),
    "shared": lambda o, v: bool(_sharers(o)),
    "instancers": lambda o, v: o.instance_type != "NONE",
    "linked": lambda o, v: bool(o.library or o.override_library),
    "top": lambda o, v: o.parent is None,
    "animated": lambda o, v: G.moves(o),
}


def op_scene_tree(args):
    scene = _scene()
    bpy.context.view_layer.update()
    view = View(_layer(args.get("view_layer")))
    offset, limit = _int(args, "offset", 0, 0, 2_147_483_647), _int(args, "limit", 60, 1, 500)
    pool = list(scene.objects)
    if args.get("under"):
        top = args["under"]
        if top in scene.objects:
            pool = G.family(scene.objects[top])
        elif top in bpy.data.collections:
            pool = [o for o in bpy.data.collections[top].all_objects]
        else:
            raise OpError(f"under: no object or collection called {top!r}")
    find = args.get("find")
    find = [find if "*" in find else f"*{find}*"] if find else None
    types = args.get("types")
    only = args.get("only") or []
    for k in only:
        if k not in ONLY:
            raise OpError(f"only takes {', '.join(ONLY)}")
    rows = [o for o in pool if (not find or G.matches(o.name, find)) and (not types or o.type in types) and all(ONLY[k](o, view) for k in only)]
    unit = scene.unit_settings
    out = {"units": {"system": unit.system.lower(), "metres_per_unit": round(unit.scale_length, 6)}, "view_layer": view.layer.name,
           "objects_in_scene": len(scene.objects), "found": len(rows),
           "objects": [_row(o, view, scene, bool(args.get("detail"))) for o in rows[offset:offset + limit]]}
    if offset + limit < len(rows):
        out["next_offset"] = offset + limit
    if find:
        inside = []
        for o in pool:
            if o.instance_type == "COLLECTION" and len(inside) < limit:
                inside += _nested(o, find, view, limit - len(inside))
        if inside:
            out["inside_instances"] = inside
    if not find and not types and not only and not offset:
        top = args.get("under")
        top = bpy.data.collections[top] if top and top not in scene.objects else scene.collection
        out["collections"] = [_coll(c, scene) for c in [top, *top.children_recursive][:200]]
        out["view_layers"] = [{"name": v.name, "renders": v.use, "excludes": [c.name for c, _r, _s, lc in _paths(v) if lc.exclude],
                               **({"isolated": True} if ISOLATED in v else {})} for v in scene.view_layers]
    return out


def _coll(c, scene):
    row = {"name": c.name, "objects": len(c.objects)}
    if c.children:
        row["children"] = [k.name for k in c.children]
    if c.hide_render:
        row["off_for_renders"] = True
    if c.library:
        row["linked_from"] = bpy.path.basename(c.library.filepath)
    return row


# ---------------------------------------------------------------- changing

def _hang(parent, bone):
    """The space a child of this parent (or of its bone) lives in."""
    if not bone:
        return parent.matrix_world.copy()
    b = parent.pose.bones[bone]
    return parent.matrix_world @ b.matrix @ mathutils.Matrix.Translation((0, b.length, 0))


def _own(o):
    if o.library or not o.is_editable:
        raise OpError(f"{o.name} is linked from another file and cannot be changed here")
    return o


def _far(a, b):
    return max(abs(a[i][j] - b[i][j]) for i in range(4) for j in range(4))


def _reparent(objs, parent, bone):
    """Change parents and nothing else. Returns rows; puts every link back if anything moved."""
    if parent is not None:
        if bone:
            if parent.type != "ARMATURE" or bone not in parent.pose.bones:
                raise OpError(f"{parent.name} has no bone {bone!r}")
        if abs(_hang(parent, bone).determinant()) < 1e-12:
            raise OpError(f"{parent.name} has a scale of 0, so nothing can hang from it without collapsing")
    for o in objs:
        _own(o)
        if parent is not None and (parent == o or parent in o.children_recursive):
            raise OpError(f"{parent.name} hangs from {o.name}, so {o.name} cannot hang from it too")
    own = [{k: getattr(o, k)[:] for k in ("location", "rotation_euler", "rotation_quaternion", "rotation_axis_angle", "scale")} for o in objs]
    was = [(o, o.parent, o.parent_type, o.parent_bone, o.matrix_parent_inverse.copy(), o.matrix_world.copy()) for o in objs]
    try:
        for o, old, kind, old_bone, inv, world in was:
            # Where the object's own values are measured from. Keeping that keeps its keys and drivers right too.
            if old is None:
                base = mathutils.Matrix.Identity(4)
            elif kind in ("OBJECT", "BONE"):
                base = _hang(old, old_bone if kind == "BONE" else None) @ inv
            elif not o.constraints and abs(o.matrix_basis.determinant()) > 1e-12:
                base = world @ o.matrix_basis.inverted()
            else:
                raise OpError(f"{o.name} hangs from {old.name} by {kind.lower()} and has constraints; undo that link in Blender first")
            o.parent = parent
            if parent is None:
                # No parent, no offset to hold it: the object's own values have to carry the place.
                if _far(base, mathutils.Matrix.Identity(4)) > 1e-7:
                    if G.keyed(o):
                        raise OpError(f"{o.name} has keys measured from {old.name}. Without a parent they would play somewhere else. Give it another parent, such as an empty, to keep them")
                    o.matrix_basis = base @ o.matrix_basis
            else:
                o.parent_type = "BONE" if bone else "OBJECT"
                if bone:
                    o.parent_bone = bone
                o.matrix_parent_inverse = _hang(parent, bone).inverted() @ base
        bpy.context.view_layer.update()
        rows = []
        for o, old, *_x, world in was:
            size = max(1.0, *(abs(v) for v in world.translation))
            off = _far(o.matrix_world, world)
            if off > 2e-5 * size:
                raise OpError(f"{o.name} would move by {off:.4g} m. A leaning or squashed parent cannot be taken off exactly; apply its scale first, or use another parent")
            rows.append({"name": o.name, "was_under": old.name if old else None, "now_under": parent.name if parent else None, "moved_m": round(off, 9)})
        return rows
    except (OpError, ValueError, RuntimeError):
        for (o, old, kind, old_bone, inv, _world), values in zip(was, own):
            o.parent, o.parent_type = old, kind
            if old_bone:
                o.parent_bone = old_bone
            o.matrix_parent_inverse = inv
            for k, v in values.items():
                setattr(o, k, v)
        bpy.context.view_layer.update()
        raise


def _other_frames(objs, before, scene):
    """Reparenting holds at this frame. If the new or old parent is animated, say where it does not hold elsewhere."""
    now, out = (scene.frame_current, scene.frame_subframe), []
    try:
        for f, mats in before.items():
            scene.frame_set(f)
            for o, m in zip(objs, mats):
                off = (o.matrix_world.translation - m.translation).length
                if off > 1e-3:
                    out.append({"name": o.name, "frame": f, "off_by_m": round(off, 3)})
    finally:
        scene.frame_set(now[0], subframe=now[1])
    return out


def _poses(objs, scene):
    now, out = (scene.frame_current, scene.frame_subframe), {}
    try:
        for f in sorted({scene.frame_start, (scene.frame_start + scene.frame_end) // 2, scene.frame_end}):
            scene.frame_set(f)
            out[f] = [o.matrix_world.copy() for o in objs]
    finally:
        scene.frame_set(now[0], subframe=now[1])
    return out


def _isolate(objs, layer):
    """Show only these in one view layer. Whole collections are excluded; other layers are not touched."""
    if ISOLATED in layer:
        raise OpError(f"view layer {layer.name} is already isolated; call show_all first")
    want = set(objs)
    book, mixed = {"exclude": [], "hide": []}, set()

    def walk(lc):
        inside = set(lc.collection.all_objects)
        if lc.exclude:
            return
        if not inside & want:
            lc.exclude = True
            book["exclude"].append(_trail(layer, lc))
            return
        for o in set(lc.collection.objects) - want:
            mixed.add(o)
        for k in lc.children:
            walk(k)
    walk(layer.layer_collection)
    for o in sorted(mixed, key=lambda o: o.name):
        if not o.hide_get(view_layer=layer):
            o.hide_set(True, view_layer=layer)
            book["hide"].append(o.name)
    layer[ISOLATED] = json.dumps(book)
    return {"excluded_collections": [t[-1] for t in book["exclude"]], "hidden_on_screen": len(book["hide"]),
            "still_rendered": sorted(o.name for o in mixed if not o.hide_render and o.type not in ("CAMERA", "EMPTY"))[:50]}


def _trail(layer, target):
    """Names from the top down to a layer collection: the same collection can be in two places."""
    def walk(lc, trail):
        for k in lc.children:
            if k == target:
                return [*trail, k.name]
            got = walk(k, [*trail, k.name])
            if got:
                return got
        return None
    return walk(layer.layer_collection, []) or []


def _show_all(layer):
    if ISOLATED not in layer:
        raise OpError(f"view layer {layer.name} is not isolated")
    book = json.loads(layer[ISOLATED])
    for trail in book["exclude"]:
        lc = layer.layer_collection
        for n in trail:
            lc = lc.children.get(n) if lc else None
        if lc:
            lc.exclude = False
    for n in book["hide"]:
        o = bpy.data.objects.get(n)
        if o and n in layer.objects:
            o.hide_set(False, view_layer=layer)
    del layer[ISOLATED]
    return {"collections": len(book["exclude"]), "objects": len(book["hide"])}


def op_scene_group(args):
    scene = _scene()
    action = _choice(args, "action", None, ("parent", "unparent", "collect", "uncollect", "isolate", "show_all"))
    layer = _layer(args.get("view_layer"))
    if action == "show_all":
        return {"view_layer": layer.name, "shown_again": _show_all(layer)}
    if not args.get("objects"):
        raise OpError(f"{action} needs objects")
    objs = G.named(args["objects"])
    if action in ("parent", "unparent"):
        parent = None
        if action == "parent":
            if not args.get("to"):
                raise OpError("parent needs to: the object to hang them from")
            parent = _obj(args["to"])
            objs = [o for o in objs if o != parent] if any("*" in p for p in args["objects"]) else objs
        bpy.context.view_layer.update()
        chain = [parent, *(o.parent for o in objs)]
        moving = [o for o in {x.name: x for x in chain if x}.values() if G.moves(o)]
        before = _poses(objs, scene) if moving else {}
        out = {"changed": _reparent(objs, parent, args.get("bone")), "frame": scene.frame_current}
        made = [o.name for o in objs if "bgmcp_part" in o]
        if made:
            out["editable_world"] = f"{', '.join(made[:5])} belong to an editable world; it now counts their place as changed by hand and asks before moving them"
        if moving:
            off = _other_frames(objs, before, scene)
            if off:
                out["moves_differently_at"] = off[:20]
                out["note"] = "An animated parent carries its children, so these are in another place on other frames than before"
        return out
    if action == "isolate":
        return {"view_layer": layer.name, "showing": len(objs), **_isolate(objs, layer)}
    if not args.get("to"):
        raise OpError(f"{action} needs to: a collection")
    name = _name(args, "to")
    c = bpy.data.collections.get(name)
    if c is None:
        if action == "uncollect":
            raise OpError(f"no collection called {name!r}")
        c = bpy.data.collections.new(name)
        scene.collection.children.link(c)
    if c.library:
        raise OpError(f"collection {name} is linked from another file and cannot be changed here")
    if action == "uncollect":
        only = [o.name for o in objs if o.name in c.objects and len(o.users_collection) == 1]
        if only:
            raise OpError(f"{', '.join(only[:5])} is only in {name} and would leave the scene. Put it in another collection first")
        gone = [o.name for o in objs if o.name in c.objects]
        for n in gone:
            c.objects.unlink(c.objects[n])
        return {"collection": name, "removed": gone}
    move = bool(args.get("move"))
    done = []
    for o in objs:
        if o.name not in c.objects:
            c.objects.link(o)
            done.append(o.name)
        if move:
            for x in list(o.users_collection):
                if x != c and not x.library:
                    x.objects.unlink(o)
    return {"collection": name, "added": done, "also_in": {o.name: [x.name for x in o.users_collection if x != c] for o in objs[:50] if len(o.users_collection) > 1}}


OPS = {"scene_tree": op_scene_tree, "scene_group": op_scene_group}
