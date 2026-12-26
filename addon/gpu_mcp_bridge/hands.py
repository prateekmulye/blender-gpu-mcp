"""What the artist does by hand in the open window, told to the assistant in words.

Blender itself says which things changed between two requests. They are compared with how they were when the
assistant last looked, and the difference goes along with the next reply: no picture is needed to notice that
the lamp was moved. The artist's work wins:

- while the artist is in the middle of something, a request waits, and after a while is refused;
- a request that names something the artist changed since is refused once, with what changed;
- so is the first request that would change something after the window was turned to another scene.

All scenes of the file are compared, not only the one in the window: what was done in one just before the window was
turned to another is told as well.
"""

import json
import time

import bpy
import numpy as np
from bpy.app.handlers import persistent

from .ops import _fcurves

QUIET = {"ping", "session_save", "render_ticket", "session_load", "hands", "which_one"}  # the server's own, not the assistant's
WHOLE = {"reset_scene", "open_blend"}  # these replace everything
READS = ("list", "describe", "find", "get", "inspect")
READ_ENDS = ("info", "status", "check", "state", "report", "list")
PATIENCE = 20.0  # seconds a request waits for the artist to finish
AWAY = 60.0      # seconds without a change after which an object left open for editing is closed
SAID = 8         # changes told one by one

_h = None


class _Hands:
    def __init__(self, unsaved):
        self.mark = None        # the save that this scene is, apart from work done by hand since
        self.names = set()      # what the artist changed since the last autosave
        self.unseen = set()     # and what of it the assistant has not been told
        self.call = None        # what the running request touched
        self.maybe = set()      # session_uid of objects and materials that something outside a request touched
        self.shaped = set()     # shapes that changed without their object's own numbers changing
        self.keyed = set()      # actions that Blender reported, maybe because their keys changed
        self.keys = {}          # the keys of every action, to tell
        self.points = {}        # the same for shapes that an animation moves by their shape keys
        self.frames = {}        # the frame of each scene when everything was compared
        self.unsaved = unsaved  # the artist changed the scene since the last autosave
        self.slipped = unsaved  # and the server has not written it down as a step
        self.ever = False       # or at any time
        self.last = 0.0
        self.waits = None       # since when a request waits for the artist
        self.news = []
        self.things = {}
        self.sets = {}          # the settings of each scene
        self.picked = []
        self.at = None          # the scene the window showed at the last request,
        self.work = None        # the one the assistant works in,
        self.asked = None       # and the one it was refused for, until it says that it means it
        self.shown = None       # the one the window showed a moment ago,
        self.strayed = False    # and whether it was turned since everything was compared, maybe only for a while
        self.look()

    def look(self):
        self.things = {u: _row(o, s) for u, (o, s) in _objects().items()}
        self.things.update({m.session_uid: _row(m) for m in bpy.data.materials})
        self.at = self.work = self.shown = _here()
        self.asked, self.strayed = None, False
        self.sets, self.picked = {s.session_uid: _settings(s) for s in bpy.data.scenes}, _picked()
        self.settle()

    def settle(self):
        """All that changed is known now."""
        self.maybe.clear()
        for a in bpy.data.actions:
            if a.session_uid in self.keyed or a.session_uid not in self.keys:
                self.keys[a.session_uid] = _keys(a)
        self.keyed.clear()
        for m in bpy.data.meshes:
            if _moves(m.shape_keys) and (m.session_uid in self.shaped or m.session_uid not in self.points):
                self.points[m.session_uid] = _points(m)
        self.shaped.clear()
        self.frames = {s.session_uid: s.frame_current_final for s in bpy.data.scenes}


def _here():
    s = bpy.context.scene
    return s.session_uid, s.name


def glance():
    """Called all the time between requests. Blender doesn't report what was changed last in a scene that the window
    was then turned away from, not even when it is turned back, so after that everything is compared."""
    h = _h
    if h is not None and bpy.context.scene is not None and bpy.context.scene.session_uid != h.shown[0]:
        h.shown, h.strayed = _here(), True


def _objects():
    """The objects of all scenes with their scene, which is the one in the window for those that are in several."""
    here = bpy.context.scene
    out = {o.session_uid: (o, s) for s in bpy.data.scenes if s != here for o in s.objects}
    out.update({o.session_uid: (o, here) for o in here.objects})
    return out


def _hidden(o, scene):
    layer = bpy.context.view_layer if scene == bpy.context.scene else scene.view_layers[0]
    return o.hide_get(view_layer=layer) if o.name in layer.objects else True


def _only_reads(op):
    parts = op.split("_")
    return parts[0] in READS or parts[-1] in READ_ENDS


def _nums(v):
    return [round(float(x), 3) + 0.0 for x in v]


def _row(i, scene=None):
    """What is worth telling about a thing, by the word used for it. scene: of an object."""
    if isinstance(i, bpy.types.Material):
        out = {"kind": "material", "name": i.name}
        node = next((n for n in i.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None) if i.node_tree else None
        if node:
            out["base color"] = _nums(node.inputs["Base Color"].default_value)
            out.update({k: round(node.inputs[k.capitalize()].default_value, 3) for k in ("roughness", "metallic")})
        return out
    d = i.data
    turn = i.matrix_basis.to_euler() if i.rotation_mode in ("QUATERNION", "AXIS_ANGLE") else i.rotation_euler
    shift = i.delta_rotation_quaternion.to_euler() if i.rotation_mode == "QUATERNION" else i.delta_rotation_euler
    out = {"kind": "object", "name": i.name, "location": _nums(i.location), "rotation": _nums(x * 57.29578 for x in turn),
           "scale": _nums(i.scale), "delta location": _nums(i.delta_location), "delta rotation": _nums(x * 57.29578 for x in shift),
           "delta scale": _nums(i.delta_scale), "parent": i.parent.name if i.parent else None, "hidden": _hidden(i, scene),
           "modifiers": [m.name for m in i.modifiers], "materials": [s.material.name if s.material else None for s in i.material_slots]}
    if i.type == "MESH":
        out["points"] = len(d.vertices)
    elif i.type == "LIGHT":
        out.update({"energy": round(d.energy, 3), "color": _nums(d.color)})
    elif i.type == "CAMERA":
        out["lens"] = round(d.lens, 2)
    return out


PATHS = {"location": ("location",), "rotation": ("rotation_euler", "rotation_quaternion", "rotation_axis_angle"), "scale": ("scale",),
         "delta location": ("delta_location",), "delta rotation": ("delta_rotation_euler", "delta_rotation_quaternion"), "delta scale": ("delta_scale",)}
PLACES = {"render": "render.", "color": "view_settings.", "scene": "", "eevee": "eevee.", "cycles": "cycles."}


def _keys(action):
    """All keys of an action, to see later whether somebody changed them."""
    out = []
    for f in (f for layer in action.layers for strip in layer.strips for bag in strip.channelbags for f in bag.fcurves):
        n = len(f.keyframe_points)
        co, how = np.empty(n * 2, np.float32), np.empty(n, np.int32)
        for part in ("co", "handle_left", "handle_right"):
            f.keyframe_points.foreach_get(part, co)
            out.append(hash(co.tobytes()))
        f.keyframe_points.foreach_get("interpolation", how)
        out.append((f.data_path, f.array_index, f.mute, f.extrapolation, len(f.modifiers), hash(how.tobytes())))
    return hash(tuple(out))


def _strips(strips):
    for s in strips:
        yield s
        yield from _strips(s.strips)


def _played(ad, paths, frames):
    """What an animation gives the numbers at these paths in these frames: {(path, index): values}, with None instead
    of the values where layers are mixed, or a driver decides, and this can't be worked out here."""
    out = {}

    def add(curves, at):
        for f in curves:
            key = (f.data_path, f.array_index)
            if f.data_path in paths and not f.mute and not f.is_empty and not (f.group and f.group.mute):
                yield key, at and [f.evaluate(t) for t in at]

    if ad is None:
        return out
    changed = _h.keyed if _h else ()  # what the artist does to the keys is their work, also in another frame
    solo = any(t.is_solo for t in ad.nla_tracks)
    for track in ad.nla_tracks if ad.use_nla else ():
        for s in () if track.mute or solo and not track.is_solo else _strips(track.strips):
            if s.mute or s.action is None or s.action.session_uid in changed:
                continue
            at = None
            if s in track.strips[:] and s.blend_type == "REPLACE" and not (
                    s.use_animated_influence or s.use_animated_time or s.use_auto_blend or s.blend_in or s.blend_out or s.use_reverse
                    or s.repeat != 1) and all(s.frame_start <= t <= s.frame_end for t in frames):
                at = [s.action_frame_start + (t - s.frame_start) / s.scale for t in frames]
            for key, values in add(_fcurves(s), at):
                out[key] = None if key in out else values
    if ad.action is not None and ad.action.session_uid not in changed:
        alone = ad.action_blend_type == "REPLACE" and ad.action_influence == 1 and not ad.use_tweak_mode
        out.update(add(_fcurves(ad), frames if alone else None))
    out.update(((d.data_path, d.array_index), None) for d in ad.drivers if d.data_path in paths and not d.mute)
    return out


def _animated(places, was, now, scenes):
    """This value changed because another frame is shown: nobody did it by hand. places: [(what has the value, its path)],
    scenes: the ones it may be shown in."""
    frames = [s.frame_current_final for s in scenes]
    parts = set()  # of the value, that an animation sets
    for thing, path in places:
        for (path, i), values in _played(thing.animation_data, (path,), frames).items():
            v = thing.path_resolve(path)
            v = v[i] if hasattr(v, "__len__") and not isinstance(v, str) else v
            if values is not None and not isinstance(v, str):
                near = max(1e-3, abs(v) * 1e-6) if isinstance(v, float) else 1
                if all(abs(v - x) > near for x in values):
                    return False
            parts.add((path, i))
    if not parts or not isinstance(now, list) or any(p.endswith(("_quaternion", "_axis_angle")) for p, _ in parts):
        return bool(parts)
    # The others have to be as they were.
    return all(a == b for i, (a, b) in enumerate(zip(was, now)) if all(k != i for _, k in parts))


def _places(i, word):
    """Where Blender keeps what _row tells by this word."""
    if isinstance(i, bpy.types.Material):
        node = next((n for n in i.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None) if i.node_tree else None
        at = node.inputs.get(word.title()) if node else None
        return [(i.node_tree, at.path_from_id("default_value"))] if at else []
    return [(i, p) for p in PATHS.get(word, ())] or ([(i.data, word)] if word in ("energy", "color", "lens") else [])


def _moves(i):
    ad = getattr(i, "animation_data", None)
    return ad is not None and (ad.action is not None or len(ad.drivers) or len(ad.nla_tracks))


def _points(mesh):
    """The shape of a mesh and of all its shape keys, apart from how much an animation shows of each."""
    keys, out = mesh.shape_keys, []
    for points in [mesh.vertices] + [k.data for k in keys.key_blocks]:
        co = np.empty(len(points) * 3, np.float32)
        points.foreach_get("co", co)
        out.append(hash(co.tobytes()))
    for k in keys.key_blocks:
        out.append((k.name, None if _animated([(keys, k.path_from_id("value"))], k.value, k.value, bpy.data.scenes) else round(k.value, 3)))
    return hash(tuple(out))


def _plays(data):
    """In another frame Blender reports a shape, a light or a camera as changed when only its animation played."""
    if isinstance(data, bpy.types.Mesh):
        return _moves(data.shape_keys) and _h.points.get(data.session_uid) == _points(data)
    return _moves(data)


def _moving(scenes):
    """The objects and materials that may look different in another frame of these scenes."""
    if not scenes:
        return set()
    return ({o.session_uid for s in scenes for o in s.objects if _moves(o) or _moves(o.data)}
            | {m.session_uid for m in bpy.data.materials if _moves(m.node_tree)})


def _cut(scene):
    """The camera that the markers of the timeline choose for this frame."""
    cuts = sorted((m.frame, m.camera.name) for m in scene.timeline_markers if m.camera)
    return ([c for f, c in cuts if f <= scene.frame_current] or [cuts[0][1]])[-1] if cuts else None


def _settings(s):
    """Scene settings an artist changes in the Properties editor."""
    out = {}
    for where, thing in (("render", s.render), ("color", s.view_settings), ("scene", s), ("eevee", s.eevee), ("cycles", getattr(s, "cycles", None))):
        if thing is None:
            continue
        for p in thing.bl_rna.properties:
            if p.type in ("FLOAT", "INT", "BOOLEAN", "ENUM", "STRING") and not p.is_readonly and p.identifier not in ("frame_current", "frame_float", "name") and not getattr(p, "is_array", False):
                v = getattr(thing, p.identifier)
                out[f"{where} {p.identifier}"] = sorted(v) if isinstance(v, set) else v
    out["scene camera"] = s.camera.name if s.camera else None
    out["scene world"] = s.world.name if s.world else None
    return out


def _set_by_animation(s, word, v):
    where, name = word.split(" ", 1)
    return name != "world" and _animated([(s, PLACES[where] + name)], v, v, [s])


def _picked():
    return sorted(o.name for o in bpy.context.view_layer.objects if o is not None and o.select_get())


def busy():
    """What the artist is in the middle of, or None."""
    for w in bpy.context.window_manager.windows:
        for m in w.modal_operators:
            if m.bl_idname == "RENDER_OT_render" and not bpy.app.is_job_running("RENDER"):
                continue  # Blender drops it at the next event
            if m.bl_idname not in ("SCREEN_OT_animation_play", "WM_OT_window_new", "BGMCP_OT_listen"):
                return m.bl_label or m.bl_idname
    return None


def _editing():
    o = bpy.context.view_layer.objects.active if bpy.context.view_layer else None
    return o if o is not None and o.mode != "OBJECT" else None


def busy_words():
    """For the live view, while a request waits for the artist."""
    return "The AI waits until you have finished" if _h is not None and _h.waits else None


@persistent
def _on_change(scene, graph):
    h = _h
    if h is None:
        return
    for u in graph.updates:
        i = u.id.original
        if isinstance(i, bpy.types.Action):
            h.keyed.add(i.session_uid)
        if h.call is not None:
            if isinstance(i, bpy.types.Object) and (u.is_updated_geometry or u.is_updated_transform):
                h.call["objects"].add(i.name)
            elif isinstance(i, bpy.types.Mesh):
                h.shaped.add(i.session_uid)
            elif isinstance(i, bpy.types.Material):
                h.call["materials"].add(i.name)
        elif isinstance(i, (bpy.types.Object, bpy.types.Material)):
            h.maybe.add(i.session_uid)
        elif not isinstance(i, (bpy.types.Scene, bpy.types.Collection, bpy.types.WindowManager, bpy.types.Screen)):
            h.unsaved = h.slipped = h.ever = True
            h.last = time.monotonic()
            if isinstance(i, (bpy.types.Mesh, bpy.types.Curve, bpy.types.Light, bpy.types.Camera)):
                h.maybe |= {o.session_uid for o in scene.objects if o.data == i}
                h.shaped.add(i.session_uid)
        # Selecting something also reports the scene: _settings tells whether anything in it changed.


def _short(v):
    return json.dumps(v, ensure_ascii=False, separators=(",", ":"))[:80]


def _news():
    """What changed by hand since the assistant last looked: [(words, names it is about)]."""
    h, out = _h, []
    found, shown = _objects(), bpy.context.scene
    here = {**{u: o for u, (o, _) in found.items()}, **{m.session_uid: m for m in bpy.data.materials}}

    def look(uid):
        """What it is like now, and where it is if that is not in the window."""
        scene = found[uid][1] if uid in found else None
        return _row(here[uid], scene), f" in the scene {scene.name!r}" if scene not in (None, shown) else ""

    for uid in [u for u in h.things if u not in here]:
        was = h.things.pop(uid)
        if was["kind"] == "object":
            out.append((f"removed {was['name']}", {was["name"]}))
    for uid in here.keys() - h.things.keys():
        now, where = look(uid)
        h.things[uid] = now
        if now["kind"] == "object":
            out.append((f"added {now['name']}{where} at {_short(now['location'])}", {now["name"]}))
    glance()
    # In another frame an animation has set its values anew, and Blender doesn't report which.
    moved = [s for s in bpy.data.scenes if h.strayed or h.frames.get(s.session_uid) != s.frame_current_final]
    h.keyed -= {a.session_uid for a in bpy.data.actions if a.session_uid in h.keyed and h.keys.get(a.session_uid) == _keys(a)}
    h.maybe |= here.keys() if h.strayed else _moving(moved)
    h.strayed = False
    homes = {}  # the scenes that an object is in
    for s in bpy.data.scenes if moved else ():
        for o in s.objects:
            homes.setdefault(o.session_uid, []).append(s)
    for uid in h.maybe & here.keys():
        was, (now, where) = h.things[uid], look(uid)
        h.things[uid] = now
        scenes = homes.get(uid, bpy.data.scenes)
        played = any(s in moved for s in scenes)
        changed = [k for k in now if was.get(k) != now[k] and not (played and _animated(_places(here[uid], k), was.get(k), now[k], scenes))]
        parts = [f"{k} {_short(was.get(k))} to {_short(now[k])}" for k in changed]
        data = getattr(here[uid], "data", None)
        if not changed and data is not None and data.session_uid in h.shaped and not (played and _plays(data)):
            parts = ["its shape was edited"]
        if parts:
            out.append((f"{was['name']}{where}: {', '.join(parts)}", {was["name"], now["name"]}))
    for s in bpy.data.scenes:
        was, now = h.sets.get(s.session_uid), _settings(s)
        parts = [f"{k} {_short(was.get(k))} to {_short(v)}" for k, v in now.items() if was.get(k) != v and not (
            s in moved and (v == _cut(s) if k == "scene camera" else _set_by_animation(s, k, v)))] if was is not None else []
        if parts:
            out.append((("" if s == shown else f"in the scene {s.name!r} ") + ", ".join(parts[:4]), set()))
        h.sets[s.session_uid] = now
    h.settle()
    if out:
        h.unsaved = h.slipped = h.ever = True
        h.last = time.monotonic()
    return out


def _turned():
    """The window shows another scene than at the last request."""
    h, was = _h, _h.at
    h.at = _here()
    return h.at[0] != was[0]


def _elsewhere():
    """In words, that the window does not show the scene the assistant works in. None if it does or that one is gone."""
    h, now = _h, _here()
    if now[0] != h.work[0] and any(s.session_uid == h.work[0] for s in bpy.data.scenes):
        return f"Blender now shows the scene {now[1]!r}, not {h.work[1]!r} where you were working"
    h.work, h.asked = now, None
    return None


def works_here():
    """The assistant chose the scene that the window shows."""
    if _h is not None:
        _h.at = _h.work = _h.shown = _here()
        _h.asked = None


def _collect():
    h, new = _h, _news()
    more = len(new) - SAID
    h.news += [w for w, _ in new[:SAID]] + ([f"and {more} more changes"] if more > 0 else [])
    if _here()[0] != h.at[0]:  # the window was turned to another scene, which is a change like any other
        h.unsaved = h.slipped = h.ever = True
        h.last = time.monotonic()
    for _, names in new:
        h.names |= names
        h.unseen |= names


def _named(args, names):
    if isinstance(args, dict):
        return any(_named(v, names) for v in args.values())
    if isinstance(args, list):
        return any(_named(v, names) for v in args)
    return isinstance(args, str) and (args in names or any(p in names for p in args.split("/")))


def _parts(req):
    op = req.get("op") if isinstance(req, dict) else None
    args = req.get("args") if isinstance(req, dict) else None
    return op if isinstance(op, str) else "", args if isinstance(args, dict) else {}


def wait(req):
    """Seconds to wait because the artist is in the middle of something. 0: go on."""
    h, (op, _) = _h, _parts(req)
    if h is None or not op or op in QUIET or _only_reads(op):
        return 0
    now = time.monotonic()
    o = _editing()
    if busy() is None and (o is None or h.last and now - h.last > AWAY):
        h.waits = None
        return 0
    h.waits = h.waits or now
    return 0.1 if now - h.waits < PATIENCE else 0


def begin(req):
    """Before a request runs. Returns why it must not, or None."""
    h, (op, args) = _h, _parts(req)
    if h is None:
        return None
    bpy.context.view_layer.update()  # what was not worked out yet was done outside this request
    why = None
    if op == "session_save":
        _collect()  # work done by hand just now is in this save, and the server has to know
    if op and op not in QUIET:
        _collect()
        picked = _picked()
        if picked != h.picked and picked:
            h.news.append("selected " + ", ".join(picked[:5]) + (f" and {len(picked) - 5} more" if len(picked) > 5 else ""))
        h.picked = picked
        turned, elsewhere, here = _turned(), _elsewhere(), _here()
        if elsewhere and _only_reads(op):
            h.news += [f"turned the window: {elsewhere}"] if turned else []
        elif elsewhere and op not in WHOLE and op != "scene_use" and h.asked != here[0]:
            h.asked = here[0]
            why = f"Not done: {elsewhere}. Nothing was changed. Ask the artist which one they mean. To work in {here[1]!r}, send this again. To go back, use scene_use"
        elif not _only_reads(op):
            if not elsewhere or op != "scene_use":  # that one says so itself, once it found the scene
                h.work, h.asked = here, None
            doing, o = busy(), _editing()
            if doing:
                why = f"Not done: the artist is in the middle of {doing}. Nothing was changed. Reading still works. Try again in a moment"
            elif o is not None and h.waits:
                why = f"Not done: the artist has {o.name} open in {o.mode.replace('_', ' ').title()} Mode. Nothing was changed. Reading still works. Try again later, or ask them to finish"
            elif o is not None:
                mode = o.mode.replace("_", " ").title()
                with bpy.context.temp_override(window=bpy.context.window_manager.windows[0]):  # after a file is opened none is the current one
                    bpy.ops.object.mode_set(mode="OBJECT")
                h.news.append(f"left {o.name} open in {mode} Mode and has been away for a while. It was closed for this step, with their work kept. Tell them")
            else:
                if h.unseen and (op in WHOLE or _named(args, h.unseen)):
                    why = "Not done: the artist changed something here by hand and you had not seen it. Nothing was changed. Keep their work unless they ask otherwise. If this step still fits, send it again"
        h.waits = None
    h.call = _call()
    return why


def _call():
    """What a request touches, and what there was before it: the names in the scene, and everything in all scenes."""
    return {"objects": set(), "materials": set(), "before": {o.name for o in bpy.context.scene.objects}, "all": set(_objects())}


def _learn(call):
    """Take what an operation touched as known. Returns the names of it."""
    h, now = _h, _objects()
    gone = {h.things[u]["name"] for u in call["all"] - now.keys() if u in h.things}
    for u in call["all"] - now.keys():
        h.things.pop(u, None)
    touched = set(call["objects"])
    moving = _moving([s for s in bpy.data.scenes if h.frames.get(s.session_uid) != s.frame_current_final])
    for u, (o, scene) in now.items():
        if u not in call["all"] or u not in h.things or h.things[u]["name"] != o.name:
            touched.add(o.name)
        if o.name in touched or u in moving:
            h.things[u] = _row(o, scene)
    for m in bpy.data.materials:
        if m.name in call["materials"] or m.session_uid in moving or m.session_uid not in h.things:
            h.things[m.session_uid] = _row(m)
    h.picked = _picked()
    h.sets = {s.session_uid: _settings(s) for s in bpy.data.scenes}
    h.settle()
    return touched | gone | call["materials"]


def say(words):
    """Something the artist decided in Blender, for the assistant's next reply."""
    if _h is not None:
        _h.news.append(words)


def theirs(run, words, seen):
    """An operation the artist started with a button in Blender. It is told in one line instead of as many changes by
    hand, and is saved as the artist's own step. seen: the assistant asked for it, so it may go on from there."""
    h, call = _h, _call()
    if h is None:
        return run(), call
    bpy.context.view_layer.update()
    _collect()  # what was done by hand before it is told as such
    h.call = call
    reply = run()
    bpy.context.view_layer.update()
    h.call = None
    names = _learn(call)
    if reply["ok"]:
        h.news.append(words)
        h.names |= names
        h.unseen |= set() if seen else names
        h.unsaved = h.slipped = h.ever = True
        h.last = time.monotonic()
    return reply, call


def end(req, reply):
    """After a request. Puts what the artist did into the reply, and returns what the request touched."""
    h, (op, args) = _h, _parts(req)
    if h is None:
        return None
    bpy.context.view_layer.update()
    call, h.call = h.call, None
    if op in WHOLE or op == "session_load":
        h.look()
        if op == "session_load":
            h.unsaved, h.slipped, h.mark, h.names = False, False, args.get("mark") or None, set()
        else:
            h.ever, h.mark = False, None
        h.unseen, h.news = set(), []
    elif op not in QUIET:  # the server's own requests change nothing, and must not make this forget what was done by hand
        _learn(call)
        if op == "scene_use" and not reply.get("ok"):
            h.asked = None  # it wanted to go somewhere, so what comes next is not a yes to the scene in the window
    if op == "session_save":
        if reply.get("ok") and args.get("autosave"):
            reply["result"]["by_hand"] = h.slipped
            h.unsaved, h.slipped, h.mark, h.names = False, False, args["autosave"], set()
    elif h.news and op not in QUIET:
        reply["hands"], h.news = "By hand in Blender, the artist: " + "; ".join(h.news), []
        h.unseen = set()
    return call


def status(args):
    """For the server: is there work done by hand since the last autosave, on what, and which save this scene is.
    With `noted` the server writes it down as a step of its own, so the save that follows holds nothing unexplained."""
    if _h is None:
        return {"by_hand": True, "names": [], "mark": None}  # nobody can tell
    _collect()
    if args.get("noted") is True:
        _h.slipped = False
    return {"by_hand": _h.unsaved, "names": sorted(_h.names)[:50], "mark": _h.mark}


def ever():
    return _h is None or _h.ever


def start(own):
    """In a Blender that the artist opened, the scene is theirs from the start."""
    global _h
    if _h is None:
        _h = _Hands(unsaved=not own)
        bpy.app.handlers.depsgraph_update_post.append(_on_change)


def stop():
    global _h
    _h = None
    if _on_change in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_change)

