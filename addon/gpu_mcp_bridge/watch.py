"""The live view: one big, clean 3D view that shows the assistant's work as it happens.

It moves to whatever each step changed, puts a box around it, draws where a moved thing came from, and says
in words what is being done. It only looks: it draws over the view and moves the viewpoint. Nothing here writes
to the scene, so a scene built while someone watches is the scene that is built when nobody does.

The server opens Blender with this view in its only window (headless.py). In a Blender that is already open,
the add-on's button puts it in a window of its own, for a second screen.
"""

import json
import math
import os
import re
import time

import blf
import bpy
import gpu
from bpy.app.handlers import persistent
from gpu_extras.batch import batch_for_shader
from mathutils import Matrix, Quaternion, Vector

from . import front, hands, ops

TAG = "bgmcp_live_view"  # on the screen that holds the view: it outlives a file being opened
PACE = 0.15       # seconds between two visible steps, so a batch can be followed
MARK = 3.0        # seconds a box stays
REST = 8.0        # seconds without a change before the view goes back to the whole scene
HANDS = 20.0      # seconds the view is left alone after someone turned it
PICTURE = 10.0    # seconds a finished render is shown
HEAVY = (2_000_000, 150_000_000)  # triangles that are shown without materials: drawn by the processor, or by a graphics card
CRAWL = 1.0       # seconds for one drawing from which on the view jumps, and is drawn only when it has something new
LAG = 0.2         # seconds for one drawing that are too long
MOST = 40         # boxes at once; more changes than this get one box around all
SAMPLE = 400      # objects measured for one change
DOING = {
    "add": "Adding", "apply": "Applying", "assign": "Assigning", "bake": "Baking", "bevel": "Bevelling", "build": "Building",
    "change": "Changing", "create": "Creating", "cut": "Cutting", "delete": "Deleting", "draw": "Drawing", "duplicate": "Copying",
    "edit": "Editing", "export": "Exporting", "import": "Importing", "join": "Joining", "layout": "Laying out", "make": "Making",
    "new": "Making", "paint": "Painting", "place": "Placing", "plan": "Planning", "remove": "Removing", "render": "Rendering",
    "reset": "Clearing", "scatter": "Scattering", "sculpt": "Sculpting", "set": "Setting", "sim": "Simulating", "transform": "Moving",
    "upgrade": "Upgrading", "open": "Opening", "save": "Saving", "clear": "Clearing", "act": "Animating", "animate": "Animating",
}
WHITE, SOFT, GOOD, BUSY, BAD = (1, 1, 1, 1), (1, 1, 1, 0.62), (0.35, 0.86, 0.5, 1), (1, 0.72, 0.2, 1), (1, 0.36, 0.32, 1)
LONG = ("render", "bake", "sim")  # these can freeze the window for a while, so they are always announced first
ENDED = {"failed": " (did not work)", "kept": " (not done, your work was kept)"}

_v = None  # the open live view, or None


class _View:
    def __init__(self, own):
        self.own = own                  # this Blender was started for the live view
        self.steps = []                 # [words, state, names]
        self.count = 0
        self.marks = []                 # [until, color, [(name, corners)], from, to]
        self.where = {}                 # object name -> (middle, radius, corners) when last looked at
        self.now = self.goal = None     # (middle, turn, distance)
        self.wrote = None               # what the view was set to, to notice a hand on it
        self.hands = self.changed = 0.0  # when someone last moved the view, and when something was last built
        self.draws, self.asked = 0, None
        self.next = 0.0                 # no visible step before this
        self.picture = None             # (texture, width, height, until, name)
        self.film = None                # what shows a render while it is made (darkroom.py), in place of the scene
        self.through = False            # looking through the scene's camera
        self.over = None                # "ended" once the assistant has gone
        self.ticked = time.monotonic()
        self.failed = None
        self.due = time.monotonic()     # when the next step was asked for
        self.frame = 0.0                # seconds the last drawing took
        self.cost, self.drawn = 0.0, 0  # the same for the latest one that was really drawn, and which one that was
        self.drew = 0.0                 # when it was
        self.said = None                # what the latest drawing told, where each one takes long
        self.slow = 0                   # how many times in a row drawing alone took too long
        self.plain = False              # simple shading, because this computer is too slow for more
        self.simple = None              # the shading that suits the weight of the scene
        self.spent = 0.0                # seconds that requests took since the last step
        self.refill = False             # the layout was put back for a save
        self.staged = None              # how often it had been drawn when it got its layout
        self.opened = time.monotonic()
        self.tab = None                 # a tab of the side bar to open
        self.calls = 0                  # how often to try yet to bring the window into sight


# ---- where the view is

def _spot():
    """(window, area, region, space) of the live view, or None once it has been closed."""
    for w in bpy.context.window_manager.windows:
        if w.screen.get(TAG):
            for a in sorted(w.screen.areas, key=lambda a: -a.width * a.height):
                if a.type == "VIEW_3D":
                    r = next((r for r in a.regions if r.type == "WINDOW"), None)
                    if r is not None:
                        return w, a, r, a.spaces.active
    return None


def is_open():
    return _v is not None


def is_filming():
    return _v is not None and _v.film is not None


def is_ready():
    """False while a live view is still being laid out."""
    if _v is None or _v.now is not None or _v.failed:
        return True
    return time.monotonic() - _v.opened > (60 if _v.draws else 10)  # a hidden window is never drawn


# ---- measuring

def _box(o):
    """The eight corners of an object in the world, or None when it takes no space."""
    if o.type in ("MESH", "CURVE", "SURFACE", "META", "FONT", "VOLUME", "CURVES", "POINTCLOUD", "GREASEPENCIL", "LATTICE", "ARMATURE"):
        pts = [o.matrix_world @ Vector(c) for c in o.bound_box]
        if all(math.isfinite(x) for p in pts for x in p) and max((p - pts[0]).length for p in pts) > 0:
            return pts
    return None


def _ball(pts):
    lo = Vector(map(min, zip(*pts)))
    hi = Vector(map(max, zip(*pts)))
    return (lo + hi) / 2, (hi - lo).length / 2


def _measure(o):
    pts = _box(o)
    if pts is None:
        return o.matrix_world.translation.copy(), 0.0, None
    return (*_ball(pts), pts)


def _some(names):
    names = sorted(names)
    return names if len(names) <= SAMPLE else names[::len(names) // SAMPLE + 1]


def _around(balls):
    """One ball around many."""
    if not balls:
        return None
    pts = [c + s * Vector((r, r, r)) for c, r in balls for s in (-1, 1)]
    lo, hi = Vector(map(min, zip(*pts))), Vector(map(max, zip(*pts)))
    return (lo + hi) / 2, max((c - (lo + hi) / 2).length + r for c, r in balls)


def _whole():
    """A ball around the scene. A ground or a sky far bigger than everything on it does not count."""
    objs = bpy.context.scene.objects
    solid = [m for m in (_measure(objs[n]) for n in _some(o.name for o in objs if o.visible_get())) if m[1] > 0]
    if not solid:
        return Vector((0, 0, 0)), 3.0
    usual = sorted(m[1] for m in solid)[len(solid) // 2]
    balls = sorted(((m[0], m[1]) for m in solid if m[1] <= 25 * usual), key=lambda b: b[1])
    for _ in range(3):
        if len(balls) < 2 or balls[-1][1] <= 2 * _around(balls[:-1])[1]:
            break
        balls.pop()
    return _around(balls)


def _look_at(ball, region, space, nearest=0.0):
    middle, radius = ball
    half = 36 / space.lens  # what the 3D view shows to each side at distance 1, across the longer side
    half *= min(region.width, region.height) / max(region.width, region.height, 1)
    far = max(radius, nearest, 1e-4) * 1.15 / math.sin(math.atan(half))
    return middle, far


# ---- what a step did

def _words(op, args):
    parts = op.split("_")
    if hands._only_reads(op):
        said = ["Looking at", *([p for p in parts if p not in ("list", "info", "describe", "check", "get")] or ["the scene"])]
    elif parts[0] in DOING:
        said = [DOING[parts[0]], *parts[1:]]
    elif parts[-1] in DOING:
        said = [DOING[parts[-1]], *parts[:-1]]
    else:
        said = ["Working on", *parts]
    names = next((args[k] for k in ("name", "object", "objects", "target", "output", "world", "dragon", "plants", "ground", "light", "path") if args.get(k)), "")
    if isinstance(names, list):
        names = _list([n for n in names if isinstance(n, str)])
    if not isinstance(names, str):
        names = ""
    said = ["file" if s == "blend" else s for s in said]
    return " ".join(said), os.path.basename(names) if names in (args.get("output"), args.get("path")) else names


def _list(names):
    return f"{names[0]} and {len(names) - 1} more" if len(names) > 1 else names[0] if names else ""


def hold(req):
    """Seconds to wait before running a request, so that it is announced first and steps can be followed. 0: run it."""
    v, op = _v, req.get("op") if isinstance(req, dict) else None
    if v is None or not isinstance(op, str) or op in hands.QUIET or v.failed:
        return 0
    now = time.monotonic()
    if v.film and not hands._only_reads(op) and not op.startswith("render"):
        v.film.back()  # the work goes on, so the scene is worth more than the last picture
    if v.asked is None:
        args = req.get("args") if isinstance(req.get("args"), dict) else {}
        words, names = _words(op, args)
        v.steps.append([words, "busy", names])
        del v.steps[:-6]
        v.asked = (now, v.draws)
        if hands._only_reads(op):
            return 0  # nothing will be seen to change, so nothing is worth waiting for
        _redraw()
    if v.film:
        return 0
    since, draws = v.asked
    long = op.startswith(LONG)
    if v.cost > LAG and not long and now - v.drew < max(1.0, 3 * v.cost):
        return 0  # drawing every step would cost more than it shows, but the picture never stays behind for long
    if now < v.next:
        return 0.02
    # A window that is hidden or minimized is not drawn: do not wait for it.
    return 0.01 if v.draws == draws and now - since < (1 if long else 0.25) else 0


def end(req, reply, call, took):
    """Show what the request changed. A fault in the live view must never fail the assistant's work."""
    v = _v
    if v is None or call is None:
        return
    v.asked, v.spent = None, v.spent + took
    op = req.get("op") if isinstance(req, dict) else None
    if op == "session_load" or op in hands.WHOLE:
        v.wrote = None  # a view that jumps with the file was not turned by anyone
    try:
        if isinstance(op, str) and not hands._only_reads(op) and op not in ("ping", "hands", "session_save"):
            _weigh(v)
        if op == "session_load":
            v.where.clear()
            _overview(v)
        elif isinstance(op, str) and op not in hands.QUIET and v.steps:
            _show(v, op, reply, call)
            if reply.get("hands"):
                v.hands = time.monotonic()  # the artist is at work: leave the view to them
    except Exception as e:  # noqa: BLE001 - keep building, stop showing
        v.failed = f"{type(e).__name__}: {e}"
        print("live view stopped:", v.failed, flush=True)


def tell(req, reply, call, took):
    """The same for something the artist started with a button in Blender."""
    if _v is not None:
        words, names = _words(req["op"], req["args"])
        _v.steps.append([words, "busy", names])
        del _v.steps[:-6]
        end(req, reply, call, took)


def offer(tab):
    """Open the side bar at this tab. Only in a Blender that was started for the live view: any other layout is the artist's."""
    if _v is not None and _v.own and tab:
        _v.tab = tab


def _open_tab(v, spot):
    """The side bar knows its tabs only once it was drawn."""
    bar = next((r for r in spot[1].regions if r.type == "UI"), None)
    if bar is None:
        v.tab = None
    elif not spot[3].show_region_ui:
        spot[3].show_region_ui = True
    elif bar.width > 1:
        try:
            bar.active_panel_category = v.tab
            v.tab = None
        except TypeError:
            pass
        bar.tag_redraw()


def point_at(context, objects):
    """Turn the view the artist is in to these objects and mark them for a while. Selects nothing."""
    boxes = [(o.name, m[2] or [m[0] + Vector((x, y, z)) for x in (-0.5, 0.5) for y, z in ((-0.5, -0.5), (-0.5, 0.5), (0.5, 0.5), (0.5, -0.5))]) for o in objects for m in [_measure(o)]]
    lot = (time.monotonic() + 2 * MARK, BUSY, boxes[:MOST], [])
    ball = _around([_ball(c) for _, c in boxes])
    if _mine():
        _v.marks.append(lot)
        _v.hands = _v.changed = 0.0  # no way back to the whole scene until something changes again
        _through(_v, False)
        _go(_v, ball)
        return
    space, region = context.space_data, next((r for r in context.area.regions if r.type == "WINDOW"), None) if context.area else None
    if region is None or space is None or space.type != "VIEW_3D":
        return
    r3 = space.region_3d
    if r3.view_perspective == "CAMERA":
        r3.view_perspective = "PERSP"
    r3.view_location, r3.view_distance = _look_at(ball, region, space)
    _pointed.append((context.area.as_pointer(), lot))
    if not bpy.app.timers.is_registered(_unpoint):
        _pointed_draw.append(bpy.types.SpaceView3D.draw_handler_add(_draw_pointed, (), "WINDOW", "POST_VIEW"))
        bpy.app.timers.register(_unpoint, first_interval=2 * MARK)


_pointed, _pointed_draw = [], []  # marks in an ordinary 3D view, and what draws them


def _draw_pointed():
    area = bpy.context.area.as_pointer()
    marks = [m for a, m in _pointed if a == area]
    if marks:
        _draw_boxes(marks)


def _unpoint():
    _pointed[:] = [(a, m) for a, m in _pointed if m[0] > time.monotonic()]
    for w in bpy.context.window_manager.windows:
        for a in w.screen.areas:
            if a.type == "VIEW_3D":
                a.tag_redraw()
    if _pointed:
        return 0.5
    while _pointed_draw:
        bpy.types.SpaceView3D.draw_handler_remove(_pointed_draw.pop(), "WINDOW")
    return None


def _weigh(v):
    """Materials and shadows are left out before a heavy scene is drawn with them: one such drawing can take minutes."""
    spot = _spot()
    if spot is None or v.plain:
        return
    most = HEAVY[0 if re.search("llvmpipe|softpipe|swrast|software", gpu.platform.renderer_get(), re.I) else 1]
    size, drawn = {}, 0  # Blender's own count leaves out what is scattered
    for i in bpy.context.evaluated_depsgraph_get().object_instances:
        if i.object.type == "MESH":
            m = i.object.data
            key = m.as_pointer()
            if key not in size:
                size[key] = len(m.loops) - 2 * len(m.polygons)
            drawn += size[key]
            if drawn > most:
                break
    want = "SOLID" if drawn > most else "MATERIAL"
    if v.simple != want and spot[3].shading.type in ("SOLID", "MATERIAL"):
        spot[3].shading.type = v.simple = want


def _show(v, op, reply, call):
    scene, step, now = bpy.context.scene, v.steps[-1], time.monotonic()
    if _spot():
        _light(_spot()[3])
    step[1] = "done" if reply.get("ok") else "kept" if "the artist" in str(reply.get("error")) else "failed"
    if hands._only_reads(op) and reply.get("ok"):
        step[1] = "read"
    objs = scene.objects
    after = {o.name for o in objs}
    new, gone = after - call["before"], call["before"] - after
    if call["materials"] and len(objs) <= 5000:
        call["objects"] |= {o.name for o in objs if any(s.material and s.material.name in call["materials"] for s in o.material_slots)}
    touched = {n for n in (call["objects"] | new) & after if objs[n].visible_get()}
    cam = scene.camera.name if scene.camera else None
    if v.film is None:  # else it was seen while it was made
        _picture(v, reply)
    if op.startswith("render") or touched and touched == {cam}:
        _through(v, scene.camera is not None)
    if op.startswith("render") or not touched and not gone:
        return  # a render sets things for itself and puts them back
    v.count += 1
    v.changed, v.next = now, now + PACE
    step[2] = "" if op in hands.WHOLE else _list(sorted(new or touched or gone)) or step[2]
    seen = {n: _measure(objs[n]) for n in _some(touched)}
    old = {n: v.where.pop(n) for n in _some(gone) if n in v.where}
    for lot, color in ((seen, GOOD if new else BUSY), (old, BAD)):
        boxes = [(n, m[2]) for n, m in lot.items() if m[2]]
        if len(boxes) > MOST:
            lo = Vector(map(min, zip(*(p for _, b in boxes for p in b))))
            hi = Vector(map(max, zip(*(p for _, b in boxes for p in b))))
            boxes = [(_list([n for n, _ in boxes]), [Vector((x, y, z)) for x in (lo.x, hi.x) for y, z in ((lo.y, lo.z), (lo.y, hi.z), (hi.y, hi.z), (hi.y, lo.z))])]
        paths = [(v.where[n][0], m[0]) for n, m in lot.items() if n in v.where and lot is seen and (v.where[n][0] - m[0]).length > 1e-4][:MOST]
        if boxes or paths:
            v.marks.append((now + MARK, color, boxes, paths))
    v.where.update(seen)
    lot = {**seen, **old}
    lot = {n: m for n, m in lot.items() if n != cam or len(lot) == 1}
    if v.through and touched - {cam}:
        _through(v, False)
    if lot:
        _go(v, _around([(m[0], m[1]) for m in lot.values()]))


def _picture(v, reply):
    """A finished picture is shown beside the scene. It is read, copied to the screen and let go again."""
    got = reply.get("result")
    for value in got.values() if isinstance(got, dict) else ():
        if isinstance(value, str) and value.lower().endswith((".png", ".jpg", ".jpeg")):
            path = os.path.realpath(os.path.join(ops.WORKSPACE, value))
            if path.startswith(os.path.realpath(ops.WORKSPACE) + os.sep) and os.path.isfile(path) and os.path.getsize(path) < 40 << 20:
                img = bpy.data.images.load(path)
                try:
                    w, h = img.size
                    if w and h and w * h <= 4096 * 4096:
                        import numpy as np
                        px = np.empty(w * h * 4, dtype=np.float32)
                        img.pixels.foreach_get(px)
                        tex = gpu.types.GPUTexture((w, h), format="RGBA16F", data=gpu.types.Buffer("FLOAT", w * h * 4, px))
                        v.picture = (tex, w, h, time.monotonic() + PICTURE, os.path.basename(path))
                finally:
                    bpy.data.images.remove(img)
                return


# ---- moving the viewpoint

def _go(v, ball):
    spot = _spot()
    if spot is None or ball is None:
        return
    whole = _whole()
    middle, far = _look_at(ball, spot[2], spot[3], nearest=min(0.2 * whole[1], 40 * ball[1]) if ball[1] else 0.2 * whole[1])
    v.goal = (middle, far)


def _overview(v):
    spot = _spot()
    if spot is not None:
        v.goal = _look_at(_whole(), spot[2], spot[3])


def _through(v, on):
    spot = _spot()
    if spot is None or on == v.through or time.monotonic() - v.hands < HANDS and v.hands:
        return
    w, a, r, s = spot
    v.through = on
    s.region_3d.view_perspective = "CAMERA" if on else "PERSP"
    if on:
        with bpy.context.temp_override(window=w, area=a, region=r):
            bpy.ops.view3d.view_center_camera()
    v.wrote = None


def _set(space, now):
    r3, (middle, turn, far) = space.region_3d, now
    r3.view_location, r3.view_rotation, r3.view_distance = middle, turn, far
    space.clip_start, space.clip_end = max(far / 2000, 1e-6), max(far * 200, 1000)
    return _read(space)


def _read(space):
    r3 = space.region_3d
    return (*r3.view_location, *r3.view_rotation, r3.view_distance)


def _light(space):
    """The scene's own light once it has some, else a neutral studio."""
    lit = any(o.type == "LIGHT" and o.visible_get() for o in bpy.context.scene.objects)
    s = space.shading
    if s.type == "MATERIAL" and (s.use_scene_lights, s.use_scene_world) != (lit, lit):
        s.use_scene_lights = s.use_scene_world = lit


def _redraw():
    spot = _spot()
    if spot is not None:
        spot[1].tag_redraw()


def _tick():
    v = _v
    if v is None:
        return None
    try:
        # A scene that takes long to draw is drawn less often, so that the work itself is not held up.
        wait = _step(v)
        if wait is not None:
            wait = max(wait, min(2 * v.frame, 2.0))
            v.due = time.monotonic() + wait
        return wait
    except Exception as e:  # noqa: BLE001 - the work goes on without the view following
        v.failed = f"{type(e).__name__}: {e}"
        print("live view stopped:", v.failed, flush=True)
        return None


def _step(v):
    now = time.monotonic()
    dt, v.ticked = min(now - v.ticked, 0.1), now
    if v.film:
        try:
            wait = v.film.step()
        except Exception as e:  # noqa: BLE001 - the picture is lost, not the view
            print("the render goes on without being shown:", f"{type(e).__name__}: {e}", flush=True)
            v.film.back()
            wait = None
        if wait is not None:
            v.changed = v.changed and now  # the marks and the way back to the whole scene wait as well
            return wait
    spot = _spot()
    v.frame, v.spent = max(0.0, now - v.due - v.spent), 0.0  # what came later than asked and was not the assistant's work: Blender was drawing
    if v.draws != v.drawn:
        v.drawn, v.cost = v.draws, v.frame
    crawl = v.cost > CRAWL
    # Reflections and shadows are worth nothing when the picture stutters.
    v.slow = 0 if v.frame < LAG else v.slow + 1
    if v.slow >= 4 and not v.plain and spot is not None:
        v.plain = True
        spot[3].shading.type = "SOLID"
    if spot is None:
        if v.own:  # the artist went back to Blender's full layout: follow in its 3D view, if it has one
            windows = bpy.context.window_manager.windows
            if windows and any(a.type == "VIEW_3D" for a in windows[0].screen.areas):
                windows[0].screen[TAG] = True
            return 0.2
        close()
        return None
    space = spot[3]
    if v.staged is None or v.now is None:
        # Blender crashes when a layout is changed that it has not drawn yet.
        if v.draws <= (v.staged or 0):
            spot[1].tag_redraw()
            return 0.02
        if v.staged is None:
            v.staged = v.draws
            _stage(spot[0])
            if v.own:
                _come(first=not os.path.exists(_note()))
            return 0.02
        v.now = (Vector((0, 0, 0)), Quaternion((0, 0, 1), math.radians(35)) @ Quaternion((1, 0, 0), math.radians(66)), 12.0)
        v.wrote = _set(space, v.now)
        _overview(v)
    v.marks = [m for m in v.marks if m[0] > now]
    if v.picture and v.picture[3] < now:
        v.picture = None
    if v.changed and now - v.changed > REST + (3 * v.cost if crawl else 0):
        v.changed = 0.0
        if not v.through:
            _overview(v)
        _light(space)
    if v.own:
        if v.refill:
            v.refill = False
            _stage(spot[0], v.plain or v.simple == "SOLID")
            return 0.1
        bpy.context.preferences.view.use_save_prompt = hands.ever()
        _keep_company(v, now)
        if v.tab:
            _open_tab(v, spot)
    if not v.through:
        have = _read(space)
        if v.wrote and max(abs(a - b) / max(abs(b), 1e-3, v.wrote[7] * 1e-2) for a, b in zip(have, v.wrote)) > 1e-2 or space.region_3d.view_perspective == "CAMERA":
            v.hands = now
        if v.hands and now - v.hands < HANDS:
            r3 = space.region_3d
            v.now, v.wrote = (r3.view_location.copy(), r3.view_rotation.copy(), r3.view_distance), have
        elif v.goal:
            part = 1 if crawl else 1 - math.exp(-dt * 3.5)
            middle, turn, far = v.now
            v.now = (middle.lerp(v.goal[0], part), turn, math.exp(math.log(far) + (math.log(v.goal[1]) - math.log(far)) * part))
            if (v.now[0] - v.goal[0]).length < 1e-3 * v.goal[1] and abs(v.now[2] / v.goal[1] - 1) < 1e-3:
                v.goal = None
            v.wrote = _set(space, v.now)
    if crawl:
        said = (v.over, len(v.marks), v.picture is None, [tuple(s) for s in v.steps])
        if said != v.said:
            v.said = said
            spot[1].tag_redraw()
        return 0.2
    moving = v.goal and not v.through or v.marks or v.picture or any(s[1] == "busy" for s in v.steps)
    if moving or now % 1 < 0.25:
        spot[1].tag_redraw()
    return 1 / 30 if moving else 0.2


# ---- a window of its own

def _come(first):
    """In front of the artist: the first time on their biggest screen, later where they left it."""
    v = _v
    if v.calls == 0:
        v.calls = 5
    try:
        print("live view:", front.show(move=first), flush=True)
    except Exception as e:  # noqa: BLE001 - it can still be found by hand
        v.calls = 0
        print("live view could not come to the front:", e, flush=True)


def _seen(v):
    """Bringing it forward can fail without a word while another app is in full screen, so look, and try again."""
    v.calls = 0 if front.seen() else v.calls - 1
    if v.calls:
        _come(first=False)


def _note():
    return os.path.join(ops.WORKSPACE, ".bgmcp", "window.json")


def _keep_company(v, now):
    """Remember where the window stands for the next start, and make room when a newer one takes over."""
    from . import live
    if now < getattr(v, "look", 0):
        return
    v.look = now + 1
    if v.calls:
        _seen(v)
    here = bpy.context.window_manager.windows[0]
    if v.over and live.has_client():
        v.over = None  # the next session goes on in this window
        _come(first=False)
    mine = {"pid": os.getpid(), "at": [here.x, here.y, here.width, here.height]}
    try:
        with open(_note(), encoding="utf-8") as f:
            said = json.load(f)
    except (OSError, ValueError):
        said = None
    if live.had_client() and not live.has_client():
        v.over = "ended"
        if said and said.get("pid") != mine["pid"] and not hands.ever():
            bpy.ops.wm.quit_blender()
            return
    elif said != mine:
        os.makedirs(os.path.dirname(_note()), exist_ok=True)
        with open(_note() + ".part", "w", encoding="utf-8") as f:
            json.dump(mine, f)
        os.replace(_note() + ".part", _note())


def _stage(window, plain=False):
    """Give one window to the view. Blender's own Back to Previous, at the top, brings every other editor back."""
    area = max(window.screen.areas, key=lambda a: a.width * a.height)
    if area.type != "VIEW_3D":
        area.type = "VIEW_3D"
    space = area.spaces.active
    space.shading.type = "SOLID" if plain else "MATERIAL"
    space.lens = 50
    space.show_gizmo = space.show_region_toolbar = space.show_region_ui = False
    space.overlay.show_text = space.overlay.show_cursor = False
    _light(space)
    region = next(r for r in area.regions if r.type == "WINDOW")
    if len(window.screen.areas) > 1:
        with bpy.context.temp_override(window=window, area=area, region=region):
            bpy.ops.screen.screen_full_area(use_hide_panels=False)
    window.screen[TAG] = True


@persistent
def _before_save(path, *_):
    """The file that is saved opens as an ordinary Blender, not as this bare view."""
    v = _v
    if v is None or ".bgmcp" in str(path).replace("\\", "/").split("/"):
        return
    if v.film:
        v.film.back()  # or the file would open with the picture's editor
    spot = _spot() if v.own else None
    if spot is None:
        return
    w, a, r, _s = spot
    if w.screen.show_fullscreen:
        with bpy.context.temp_override(window=w, area=a, region=r):
            bpy.ops.screen.back_to_previous()
        v.refill = True


def open_view(own=False):
    global _v
    if _v is not None and not _v.own and all(TAG not in w.screen for w in bpy.context.window_manager.windows):
        close()  # its window was closed a moment ago, which it would notice only at its next step
    if _v is not None:
        return
    if own:
        window = bpy.context.window_manager.windows[0]
    else:
        before = {w.as_pointer() for w in bpy.context.window_manager.windows}
        bpy.ops.wm.window_new()
        window = next(w for w in bpy.context.window_manager.windows if w.as_pointer() not in before)
    _v = _View(own)
    window.screen[TAG] = True
    _v.handles = [bpy.types.SpaceView3D.draw_handler_add(f, (), "WINDOW", k) for f, k in ((_draw_marks, "POST_VIEW"), (_draw_words, "POST_PIXEL"))]
    bpy.app.handlers.save_pre.append(_before_save)
    bpy.app.timers.register(_tick, persistent=True)


def close():
    global _v
    if _v is None:
        return
    if _v.film:
        _v.film.back()
    spot, v, _v = _spot(), _v, None
    for h in v.handles:
        bpy.types.SpaceView3D.draw_handler_remove(h, "WINDOW")
    for lot, f in ((bpy.app.handlers.save_pre, _before_save),):
        if f in lot:
            lot.remove(f)
    if bpy.app.timers.is_registered(_tick):
        bpy.app.timers.unregister(_tick)
    if spot is not None and not v.own:
        with bpy.context.temp_override(window=spot[0]):
            bpy.ops.wm.window_close()
    for w in bpy.context.window_manager.windows:
        if TAG in w.screen:
            del w.screen[TAG]  # or the next view would take this window for its own


# ---- drawing

EDGES = ((0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7), (7, 4), (0, 4), (1, 5), (2, 6), (3, 7))


def _mine():
    return _v is not None and bpy.context.screen is not None and bool(bpy.context.screen.get(TAG))


def _draw_marks():
    if not _mine():
        return
    _v.draws += 1
    _v.drew = time.monotonic()
    if _v.marks:
        _draw_boxes(_v.marks)


def _draw_boxes(marks):
    now, region = time.monotonic(), bpy.context.region
    shader = gpu.shader.from_builtin("POLYLINE_UNIFORM_COLOR")
    shader.bind()
    shader.uniform_float("viewportSize", (region.width, region.height))
    gpu.state.blend_set("ALPHA")
    gpu.state.depth_test_set("NONE")
    thick = max(2.0, region.height / 400)
    for until, color, boxes, paths in marks:
        fade = min(1, max(0, until - now) / 1.2)
        lines = []
        for _, c in boxes:
            for a, b in EDGES:  # only the corners, so the box does not hide what is in it
                lines += [c[a], c[a].lerp(c[b], 0.22), c[b], c[b].lerp(c[a], 0.22)]
        for pts, alpha, wide in ((lines, 1, thick), ([p for path in paths for p in path], 0.8, thick * 0.8)):
            if pts:
                shader.uniform_float("lineWidth", wide)
                shader.uniform_float("color", (*color[:3], alpha * fade))
                batch_for_shader(shader, "LINES", {"pos": pts}).draw(shader)
    gpu.state.blend_set("NONE")


def scale(region):
    """How large words are drawn in a view of this size."""
    return max(region.height / 1080, 0.55)


def _rect(x, y, w, h, color):
    s = gpu.shader.from_builtin("UNIFORM_COLOR")
    s.uniform_float("color", color)
    batch_for_shader(s, "TRI_FAN", {"pos": [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]}).draw(s)


def _dot(x, y, r, color):
    s = gpu.shader.from_builtin("UNIFORM_COLOR")
    s.uniform_float("color", color)
    batch_for_shader(s, "TRI_FAN", {"pos": [(x + r * math.cos(k * math.pi / 12), y + r * math.sin(k * math.pi / 12)) for k in range(24)]}).draw(s)


def _text(x, y, size, color, words, most=None):
    blf.size(0, size)
    if most:
        whole = words
        while words and blf.dimensions(0, words)[0] > most:
            words = words[:-2]
        if words != whole:
            words = words.rstrip() + "..."
    blf.color(0, *color)
    blf.position(0, x, y, 0)
    blf.draw(0, words)
    return blf.dimensions(0, words)[0]


def _draw_words():
    if not _mine():
        return
    v, region, now = _v, bpy.context.region, time.monotonic()
    k = scale(region)
    gpu.state.blend_set("ALPHA")
    pad, line = 30 * k, 34 * k
    old = [s for s in v.steps[:-1]][-4:]
    wide, tall = min(760 * k, region.width - 2 * pad), 92 * k + line * len(old) + (28 * k if old else 0)
    _rect(pad, pad, wide, tall, (0.03, 0.035, 0.045, 0.72))
    x, y = pad + 28 * k, pad + 34 * k
    room = wide - 90 * k
    waiting = hands.busy_words()
    if waiting:
        _dot(x + 9 * k, y + 11 * k, 9 * k, SOFT)
        _text(x + 36 * k, y, 32 * k, WHITE, waiting, room)
    elif v.over:
        _dot(x + 9 * k, y + 11 * k, 9 * k, GOOD)
        _text(x + 36 * k, y, 32 * k, WHITE, "The assistant has finished. You can go on by hand.", room)
    elif v.steps:
        words, state, names = v.steps[-1]
        color = {"busy": BUSY, "kept": BUSY, "failed": BAD}.get(state, GOOD)
        pulse = 1 + 0.25 * math.sin(now * 6) if state == "busy" else 1
        _dot(x + 9 * k, y + 11 * k, 9 * k * pulse, color)
        _text(x + 36 * k, y, 32 * k, WHITE, words + (f": {names}" if names else "") + ENDED.get(state, ""), room)
    else:
        _dot(x + 9 * k, y + 11 * k, 9 * k, SOFT)
        _text(x + 36 * k, y, 32 * k, WHITE, "Waiting for the first step", room)
    y += 62 * k
    for words, state, names in reversed(old):
        _dot(x + 9 * k, y + 7 * k, 5 * k, {"failed": BAD, "kept": BUSY, "read": SOFT}.get(state, GOOD))
        _text(x + 36 * k, y, 21 * k, SOFT, words + (f": {names}" if names else "") + ENDED.get(state, ""), room)
        y += line
    bars = [r for r in bpy.context.area.regions if r.type in ("HEADER", "TOOL_HEADER") and r.height > 1 and region.y < r.y < region.y + region.height]
    top = min([region.height] + [r.y - region.y for r in bars]) - pad - 24 * k
    n = len(bpy.context.scene.objects)
    side = max([0] + [r.width for r in bpy.context.area.regions if r.type == "TOOLS" and r.width > 1])
    pad += side
    _text(pad, top, 24 * k, SOFT, f"{v.count} change{'' if v.count == 1 else 's'}   {n} object{'' if n == 1 else 's'}")
    left = HANDS - (now - v.hands) if v.hands else 0
    if v.failed:
        _text(pad, top - line, 20 * k, BAD, "The live view has stopped following. The work goes on.")
    elif left > 0 and not v.over:
        _text(pad, top - line, 20 * k, SOFT, f"Your hand is on it. Following again in {math.ceil(left)} s")
    pad -= side
    if v.picture:
        tex, w, h, _, name = v.picture
        high = min(region.height * 0.42, region.width * 0.42 * h / w)
        broad = high * w / h
        px, py = region.width - pad - broad - sum(r.width for r in bpy.context.area.regions if r.type == "UI" and r.width > 1), top + 24 * k - high - 34 * k
        _rect(px - 5 * k, py - 40 * k, broad + 10 * k, high + 45 * k, (0.03, 0.035, 0.045, 0.85))
        s = gpu.shader.from_builtin("IMAGE")
        s.uniform_sampler("image", tex)
        batch_for_shader(s, "TRI_FAN", {"pos": [(px, py), (px + broad, py), (px + broad, py + high), (px, py + high)],
                                        "texCoord": [(0, 0), (1, 0), (1, 1), (0, 1)]}).draw(s)
        _text(px + 6 * k, py - 28 * k, 19 * k, SOFT, "Finished picture: " + name, broad)
    gpu.state.blend_set("NONE")
