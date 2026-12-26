"""A render is watched while it is made.

In a window an operation does not render by itself: it stops and says what it wants rendered (ops.by_steps), Blender
renders that beside its own work, and the operation goes on when the picture is there. Meanwhile the live view shows the
picture as it goes from rough to sharp, the pictures of a sequence that are finished, and how long it will still take.
It is the same render with the same settings, so the file is the same as without a window.

While Blender renders, the rest of its window is locked: the scene has the settings of the render then, and an edit would
end up in some of the pictures. The picture can be moved and zoomed, and Esc stops the render.
"""

import os
import re
import time

import bpy
import gpu
import numpy as np
from gpu_extras.batch import batch_for_shader

from . import answers, ops, outputs, watch

STAYS = 8.0   # seconds the finished picture stays, unless the work goes on before
LOOKS = 0.5   # seconds between two drawings of the words: drawing takes from the render
TELLS = 10.0  # seconds between two words to whoever waits for the render
STRIP = 12    # finished pictures shown at once
SMALL = 240   # pixels across, for one of them
ASKS = 0.3    # seconds between two looks whether the render should end
CLEARED = 5.0  # seconds Blender may take to clear a finished render away
QUICK = 0.3   # a picture of a sequence that takes less is gone before anyone has looked at it
LATE = 0.2    # seconds after the last picture in which keys pressed during it may still come in,
ROUNDS = 3    # and rounds of Blender's own loop
HARMLESS = ("MOUSEMOVE", "INBETWEEN_MOUSEMOVE", "WINDOW_DEACTIVATE", "NONE")  # the mouse may move
SOON = 0.5    # seconds a picture waits for its turn between the keys before it begins without
BURST = 0.4   # so the next ones are made without being shown, for as many seconds
HANDLERS = ("render_stats", "render_post", "render_complete", "render_cancel")
STOPPED = "The render was stopped in Blender by the artist, with Esc"
UNSAID = "The render was stopped in Blender, most likely by the artist with Esc: Blender gives no reason, and the place for the picture can be written to"
CLOSED = "The window that Blender rendered in was closed, and that ended the render"
OPENED = "Another file was opened in Blender before the render was finished"
SHOWN = os.environ.get("BGMCP_SHOW_RENDERS") != "0"  # also a checkbox in the Assistant tab


class Shot:
    """One call of Blender's own render, beside its other work. Made ready here, and begun by `start`."""

    def __init__(self, ask, note):
        self.ask, self.note, self.began, self.cancelled = ask, note, time.monotonic(), False
        self.started, self.fault = False, None
        self.stats, self.made, self.over, self.more = "", 0, None, 0
        self.whole = "animation" in ask and "made" not in note  # one call makes all pictures; otherwise there is one for each
        self.said, self.lines = "", []  # in the line at the bottom of Blender, and of which workspaces
        self.seen = None  # (when, how much of the picture) when its first samples were there
        self.scene = bpy.data.scenes[ask["scene"]]
        self.window = _window().as_pointer()
        self.view = bpy.context.preferences.view
        self.was = [(self.scene.render, "use_lock_interface", self.scene.render.use_lock_interface), (self.view, "render_display_type", self.view.render_display_type)]
        self.hear = [(getattr(bpy.app.handlers, n), getattr(self, "_" + n)) for n in HANDLERS]
        for lot, f in self.hear:
            lot.append(f)
        try:
            self.scene.render.use_lock_interface = True
            # The live view shows it. Without one, what the artist has set for their own renders would take an area, or the
            # whole screen, or open a window for every picture, and nobody could put all that back.
            self.view.render_display_type = "NONE"
            self.say()
        except Exception:
            self.end()
            raise

    def start(self):
        self.started, self.began = True, time.monotonic()
        try:
            _start(self.ask)
        except Exception as e:  # noqa: BLE001 - the operation is told
            self.fault = e

    # Blender calls these from the thread that renders, so they only write something down.
    def _render_stats(self, words, *_):
        if isinstance(words, str):
            self.stats = words
            if not self.seen and (part := self.part()):
                self.seen = time.monotonic(), part

    def _render_post(self, *_):
        self.made += 1
        self.stats, self.seen = "", None

    def _render_complete(self, *_):
        self.over = time.monotonic()

    def _render_cancel(self, *_):
        self.cancelled, self.over = True, time.monotonic()

    def running(self):
        """Blender only clears a render away while the window it began in is there: do not wait for that for ever."""
        return self.fault is None and bpy.app.is_job_running("RENDER") and not (self.over and time.monotonic() - self.over > CLEARED)

    def say(self):
        """Without the live view: in the line at the bottom of Blender, that it renders and how to stop it."""
        if watch.is_open():
            return
        at, part = self.at(), self.part()
        words = "The assistant is rendering " + (f"picture {at[0]} of {at[1]}" if at else "a picture") + (f", {100 * part:.0f}%" if part else "") + ".  Esc: stop"
        if words != self.said:
            self.said = words
            self.lines = [w.workspace for w in bpy.context.window_manager.windows]
            for x in self.lines:
                x.status_text_set(words)

    def closed(self):
        """The window it began in is gone, and Blender ends a render with it."""
        return all(w.as_pointer() != self.window for w in bpy.context.window_manager.windows)

    def deaf(self):
        for lot, f in self.hear:
            if f in lot:
                lot.remove(f)

    def end(self):
        self.deaf()
        for x in self.lines:
            try:
                x.status_text_set(None)
            except ReferenceError:
                pass
        for thing, name, value in self.was:
            try:
                setattr(thing, name, value)
            except (ReferenceError, AttributeError):
                pass  # another file was opened

    def at(self):
        """(number of this picture, of how many), or None for a single one."""
        of = self.note.get("of", 1)
        return (min(self.note["at"] + self.made, of), of) if of > 1 else None

    def part(self):
        """How much of the picture is there, 0 to 1."""
        m = re.search(r"[Ss]ample (\d+)/(\d+)|(\d+) ?/ ?(\d+) samples", self.stats)
        if not m:
            return 0.0
        a, b = (int(x) for x in m.groups() if x)
        return min(a / max(b, 1), 1.0)


def _fault(scene):
    """Why the picture can't be written, or None. Blender ends a render for that or for Esc, and tells nobody which it was."""
    try:
        return outputs.trouble(bpy.path.abspath(scene.render.frame_path(frame=scene.frame_current)))
    except RuntimeError:
        return None


def _window():
    """A window for the render to belong to: not the live view, which can be closed at any time, if there is another."""
    windows = bpy.context.window_manager.windows
    return next((w for w in windows if not w.screen.get(watch.TAG)), windows[0])


def _start(ask):
    """The window only lends itself: it may show another scene, which must not be the one that is rendered."""
    with bpy.context.temp_override(window=_window(), scene=bpy.data.scenes[ask["scene"]]):  # Blender 5.3 crashes with a view layer here
        if "RUNNING_MODAL" not in bpy.ops.render.render("INVOKE_DEFAULT", **ask):
            raise RuntimeError("Blender did not start the render")


class Halt:
    """Ends the render that is under way. Blender offers no call for it, but it drops one render when that of another
    scene begins: here one of an empty scene, 16 pixels wide, which is over at once."""

    def __init__(self):
        self.made = []
        try:
            scene = self._add(bpy.data.scenes)
            camera = self._add(bpy.data.objects, self._add(bpy.data.cameras))
            scene.collection.objects.link(camera)
            scene.camera, r = camera, scene.render
            r.engine, r.resolution_x, r.resolution_y, r.use_lock_interface = "BLENDER_WORKBENCH", 16, 16, True
            _start({"scene": scene.name})
        except Exception:
            self.clear()
            raise

    def _add(self, store, *more):
        x = store.new("bgmcp end of a render", *more)
        self.made.append((store, x))
        return x

    def clear(self):
        for store, x in self.made:
            try:
                store.remove(x)
            except (ReferenceError, RuntimeError):
                pass
        self.made = []


class Ear:
    """Hears Esc for one request, from when the live view says that it comes."""

    def __init__(self):
        self.heard = None   # when Esc was pressed
        self.rounds = ROUNDS - 1 if can() else 0  # until all that was pressed before has come in
        self.others = set() # windows whose last key, some time since then, was not an Esc

    def listen(self, window, event):
        """A render keeps Esc to itself, also in the moment when its picture is done and Blender has not cleared it away
        yet. Then nobody hears it, but Blender still knows the last key. It knows it for as long as no other comes, so an
        Esc there means nothing by itself: it is a new one only if another key was the last one since the work began.

        Only timers can be compared. They name the last key but one, press and release each counted: ESC, PRESS is an Esc
        that was let go, and X, RELEASE says that some key is held down now, which may be an Esc from before. A mouse move
        names the last one, so the two differ without any key."""
        if self.heard:
            return
        w = window.as_pointer()
        if event.type == "ESC" and event.value == "PRESS":
            self.heard = time.monotonic()
        elif event.type.startswith("TIMER"):
            if event.type_prev != "ESC" and event.value_prev != "RELEASE":
                self.others.add(w)
            elif event.type_prev == "ESC" and event.value_prev == "PRESS" and w in self.others:
                self.heard = time.monotonic()


class BGMCP_OT_listen(bpy.types.Operator):
    """Hears Esc during the whole work, and keeps every other key and click from the scene. Blender locks its window only while a picture is rendered, so between two pictures they would come through. Blender itself listens only while one picture is rendered, and forgets an Esc when the next one begins. While it renders, it keeps the key to itself."""
    bl_idname = "bgmcp.listen"
    bl_label = "Listen for Esc"
    bl_options = {"INTERNAL"}

    ear = None    # who is listening now
    free = True   # nothing pressed during the last work is still on its way
    work = 0      # goes up with each one who listens
    turn = 0      # the newest listener goes first, so each picture gets one and the earlier ones end
    ready = None  # begins the picture that waits for its turn

    def invoke(self, context, _event):
        self.mine, self.timer = type(self).turn, None
        context.window_manager.modal_handler_add(self)
        if self.mine > 1:  # the one before it ends at the next event, which may be long in coming while the mouse is still
            self.timer = context.window_manager.event_timer_add(0.05, window=context.window)
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        cls = BGMCP_OT_listen
        if self.timer and event.type == "TIMER":
            context.window_manager.event_timer_remove(self.timer)
            self.timer = None
        if cls.ear is not None:
            cls.ear.listen(context.window, event)
        if self.mine != cls.turn:
            return {"FINISHED", "PASS_THROUGH"}  # to the newest one
        if cls.ready and event.type.startswith("TIMER") and context.window == context.window_manager.windows[-1]:
            begin, cls.ready = cls.ready, None
            begin()
            return {"PASS_THROUGH"}
        if cls.ear is None and cls.free:
            film = watch._v and watch._v.film
            return film.touched(context.window, event) if film and film.ended else {"FINISHED", "PASS_THROUGH"}
        return {"PASS_THROUGH"} if event.type in HARMLESS or event.type.startswith("TIMER") else {"RUNNING_MODAL"}


def _listen(ear):
    BGMCP_OT_listen.ear, BGMCP_OT_listen.free = ear, False
    BGMCP_OT_listen.work += 1
    BGMCP_OT_listen.turn += 1
    for w in bpy.context.window_manager.windows:
        with bpy.context.temp_override(window=w):
            bpy.ops.bgmcp.listen("INVOKE_DEFAULT")


class Turn:
    """Begins a picture where Blender hands out keys, once all that came in before have been heard.

    In each round of its loop Blender first collects the keys, then runs timers, then hands the keys out. A render that
    begins in a timer locks the window and forgets an Esc that was collected just before, so nobody would hear it. The
    windows get their keys one after the other, and each its timer events after its keys."""

    def __init__(self, shot, ear):
        self.shot, self.ear, self.since = shot, ear, time.monotonic()
        wm = bpy.context.window_manager
        self.timers = {w.as_pointer(): wm.event_timer_add(0.001, window=w) for w in wm.windows}
        BGMCP_OT_listen.ready = self.begin

    def begin(self):
        if not self.ear.heard:
            self.shot.start()

    def late(self):
        """No listener is there, or a menu is open that gets everything."""
        return time.monotonic() - self.since > SOON

    def end(self):
        BGMCP_OT_listen.ready = None
        wm = bpy.context.window_manager
        for w in wm.windows:  # a window that was closed took its timer with it
            if w.as_pointer() in self.timers:
                wm.event_timer_remove(self.timers[w.as_pointer()])


def expect(req):
    """A request is about to run. If it renders, listen from now on: the live view already says so. True while keys that
    were pressed before may still come in. The operation starts only after that: between its first step and the render
    nothing may change the scene, and a timeline that plays would."""
    op = req.get("op") if isinstance(req, dict) else None
    if BGMCP_OT_listen.ear is None and isinstance(op, str) and hasattr(ops.OPS.get(op), "steps") and not bpy.app.background:
        try:
            _hear(Ear())
        except Exception as e:  # noqa: BLE001 - it renders all the same
            print("keys are not held back during the render:", f"{type(e).__name__}: {e}", flush=True)
        return bool(BGMCP_OT_listen.ear and BGMCP_OT_listen.ear.rounds)
    ear = BGMCP_OT_listen.ear
    if ear is None or not ear.rounds:
        return False
    ear.rounds -= 1
    return ear.rounds > 0


def _hear(ear):
    """Listen before a first picture. A listener that nothing has reached since the last work still stands first."""
    if all(any(m.bl_idname == "BGMCP_OT_listen" for m in w.modal_operators) for w in bpy.context.window_manager.windows) and not watch.is_filming():
        BGMCP_OT_listen.ear, BGMCP_OT_listen.free = ear, False
        BGMCP_OT_listen.work += 1
    else:
        _listen(ear)


def hush():
    """The work is over. Keys that were pressed during it may still wait behind whatever runs next, so what counts is
    not the clock alone but that Blender has gone through its events twice: once to collect them, once to hand them out."""
    if BGMCP_OT_listen.ear is None:
        return
    BGMCP_OT_listen.ear = None
    work, until, left = BGMCP_OT_listen.work, time.monotonic() + LATE, ROUNDS

    def tick():
        nonlocal left
        if BGMCP_OT_listen.work != work:
            return None  # the next work listens already
        left -= 1
        if left > 0 or time.monotonic() < until:
            return 0.0
        BGMCP_OT_listen.free = True
        return None

    bpy.app.timers.register(tick, persistent=True)


class Work:
    """A request that may stop for renders. `turn` runs it on until its answer is there or a render is under way.

    Whatever goes wrong with a render or with showing it ends up in the operation, which cleans up and answers."""

    def __init__(self, steps):
        self.steps, self.shot, self.film, self.shown = steps, None, None, False
        self.wait = None    # the picture's turn to begin
        self.ear = BGMCP_OT_listen.ear or Ear()
        self.why = self.halt = None  # the render is to end before it is done
        self.told = self.asked = time.monotonic()
        self.played = [w.as_pointer() for w in bpy.context.window_manager.windows if w.screen.is_animation_playing] if not bpy.app.background else []
        self.fast = 0.0     # until then pictures are made without being shown
        self.scene = None   # what the operation works on, whatever the windows show by now

    def turn(self):
        """The answer, or None while a render is running."""
        go, given = self.steps.send, None
        if self.wait and not self._begun():
            return None
        if self.shot:
            if self.shot.running():
                self._end_early()
                self._tell()
                self._screen(self.shot.say)
                return None
            shot, self.shot = self.shot, None
            shot.end()
            if self.halt:
                self.halt.clear()
                self.halt = None
            if self._lost():
                self.why = ops.Stopped(OPENED, gone=True)
            elif shot.closed():  # Blender says that it is complete, but the picture is as rough as it was just then
                self.why = self.why or ops.Stopped(CLOSED, ask=True)
            elif shot.cancelled:
                self._ended()
            elif shot.fault:
                self.why = shot.fault
            if self.why:
                go, given = self.steps.throw, self.why
            else:
                now = time.monotonic()
                self.fast = now + BURST if (shot.over or now) - shot.began < QUICK else 0.0
        while True:
            try:
                ask, note = self._go(go, given)
            except StopIteration as e:
                return self._over(e.value)
            except Exception as e:  # noqa: BLE001 - whoever asked gets an answer in any case
                return self._over({"id": None, "ok": False, "error": f"{type(e).__name__}: {e}"})
            go, given = self.steps.send, None
            try:
                if self.ear.heard:
                    raise ops.Stopped(STOPPED, ask=True)
                ask = {"scene": self.scene.name, **ask}
                if can() and not ("made" in note and time.monotonic() < self.fast):
                    self.shot = Shot(ask, note)
                    self._pause()
                    self._screen(self._show)
                    self.wait = Turn(self.shot, self.ear)
                    return None
                self._at_once(ask, note)
            except Exception as e:  # noqa: BLE001 - the operation cleans up and says what happened
                go, given = self.steps.throw, e

    def _begun(self):
        """Is the picture under way, or can it no longer begin?"""
        if self._lost():
            self.wait = None  # its timer went with the other file
            BGMCP_OT_listen.ready = None
            return True
        if not self.shot.started and not self.ear.heard:
            if not self.wait.late():
                return False
            self.shot.start()
        self.wait.end()
        self.wait = None
        if not self.shot.started:
            self.why = ops.Stopped(STOPPED, ask=True)
        elif self.shot.running():
            self._screen(_listen, self.ear)
        return True

    def _go(self, go, given):
        """One step of the operation, in the scene it began in: a window may show another one after a render."""
        if self.scene is None:
            self.scene = bpy.context.scene
            return go(given)
        if self._lost() or bpy.context.scene == self.scene:
            return go(given)
        with bpy.context.temp_override(scene=self.scene):
            return go(given)

    def _lost(self):
        """Another file was opened, so the scene is no more."""
        try:
            return not self.scene.name
        except ReferenceError:
            return True

    def _ended(self):
        """Blender gave the render up."""
        fault = None if self.why or self.ear.heard else _fault(self.scene)
        self.why = self.why or (ops.Stopped(f"The picture could not be written: {fault}") if fault else ops.Stopped(STOPPED if self.ear.heard else UNSAID, ask=True))

    def _at_once(self, ask, note):
        """Without being shown, while everything else waits."""
        began = time.monotonic()
        if self.film and self.film.shot:
            self.film.passed(note)
        with bpy.context.temp_override(scene=self.scene):
            done = bpy.ops.render.render(**ask)
        if "FINISHED" not in done:
            self._ended()
            raise self.why
        if time.monotonic() - began > QUICK:
            self.fast = 0.0

    def _end_early(self):
        now = time.monotonic()
        if self.halt or now - self.asked < ASKS:
            return
        self.asked, tried = now, self.why
        if tried:
            why = tried  # it could not be ended a moment ago
        elif self.ear.heard:
            # Blender ends the render at an Esc by itself, but not if it came just before this picture began.
            why = ops.Stopped(STOPPED, ask=True) if now - self.ear.heard > ASKS else None
        elif "made" in self.shot.note:
            why = None  # the picture is finished, and the sequence ends after it (frame_jobs.stop_here)
        else:
            why = ops.ASKER_GONE and ops.ASKER_GONE()
            why = why and ops.Stopped(f"{why}, before the render was finished")
        if why:
            self.why = why
            self.shot.deaf()
            try:
                self.halt = Halt()
            except Exception as e:  # noqa: BLE001 - tried again in a moment
                if not tried:
                    print("the render could not be ended yet:", e, flush=True)

    def _screen(self, do, *args):
        """Showing a render must never stop it."""
        try:
            do(*args)
        except Exception as e:  # noqa: BLE001
            print("the render goes on without being shown:", f"{type(e).__name__}: {e}", flush=True)
            if self.film:
                self.film.back()

    def _show(self):
        if not self.shown:
            self.shown, self.film = True, show()
        if self.film and not self.film.gone:  # whoever closes it does not get it back with every picture
            self.film.next(self.shot)

    def _over(self, reply):
        if self.why and self.scene is not None and self._lost() and not reply.get("ok"):
            reply["error"] = str(self.why)  # not that the cleanup found nothing to clean
        hush()
        if self.film and not self.film.gone:
            self._screen(*(self.film.back,) if self.why and not self.ear.heard else (self.film.done, reply))  # nobody waits for an answer
        self._screen(self._play)
        return reply

    def _pause(self):
        """Blender stops a timeline that plays when a render begins. Until then it would move the scene on."""
        for w in bpy.context.window_manager.windows:
            if w.screen.is_animation_playing:
                with bpy.context.temp_override(window=w):
                    bpy.ops.screen.animation_cancel(restore_frame=False)

    def _play(self):
        """The timeline goes on."""
        for w in bpy.context.window_manager.windows:
            if w.as_pointer() in self.played and not any(x.screen.is_animation_playing for x in bpy.context.window_manager.windows):
                area = max(w.screen.areas, key=lambda a: (a.type == "VIEW_3D", a.width * a.height))
                with bpy.context.temp_override(window=w, area=area, region=next(r for r in area.regions if r.type == "WINDOW")):
                    bpy.ops.screen.animation_play()

    def _tell(self):
        """So that whoever waits knows it goes on, however long one picture takes."""
        now = time.monotonic()
        if now - self.told > TELLS:
            self.told = now
            at, part = self.shot.at(), self.shot.part()
            ops.progress((f"picture {at[0]} of {at[1]}, " if at else "") + (f"{100 * part:.0f}% of the picture" if part else f"rendering for {now - self.shot.began:.0f} s"))


def can():
    """In the background, or while the artist renders something, Blender has nothing to show it in."""
    return SHOWN and not bpy.app.background and bool(bpy.context.window_manager.windows) and not bpy.app.is_job_running("RENDER")


class BGMCP_PT_renders(bpy.types.Panel):
    bl_label = "Renders"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = answers.TAB
    bl_order = 8
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        self.layout.prop(context.window_manager, "bgmcp_show_renders")


CLASSES = (BGMCP_OT_listen, BGMCP_PT_renders)


def _set_shown(_wm, on):
    global SHOWN
    SHOWN = on
    film = watch._v and watch._v.film
    if not on and film and film.ended:
        film.back()


def register():
    if BGMCP_OT_listen.is_registered:
        return
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.WindowManager.bgmcp_show_renders = bpy.props.BoolProperty(
        name="Show them while they are made", get=lambda _wm: SHOWN, set=_set_shown, options={"SKIP_SAVE"},
        description="Without this a render is done sooner, and the window stands still until then")


def unregister():
    if BGMCP_OT_listen.is_registered:
        del bpy.types.WindowManager.bgmcp_show_renders
        for c in reversed(CLASSES):
            bpy.utils.unregister_class(c)


# ---- on the screen

def show():
    """The picture takes the place of the scene in the live view. None without one."""
    if watch._v is None or watch._v.failed:
        return None
    if watch._v.film is None:
        spot = watch._spot()
        if spot is None:
            return None
        watch._v.film = Film(watch._v, spot)
    else:
        watch._v.film.again()
    return watch._v.film


def _span(seconds):
    if seconds < 90:
        return f"{max(1, round(seconds))} s"
    minutes = round(seconds / 60)
    return f"{minutes} min" if minutes < 90 else f"{minutes // 60} h {minutes % 60} min"


BARE = ("show_region_header", "show_region_toolbar", "show_region_ui", "show_gizmo")
LOOKING = ("WHEELUPMOUSE", "WHEELDOWNMOUSE", "WHEELLEFTMOUSE", "WHEELRIGHTMOUSE", "WHEELINMOUSE", "WHEELOUTMOUSE", "MIDDLEMOUSE", "TRACKPADPAN", "TRACKPADZOOM", "MOUSEROTATE", "MOUSESMARTZOOM",
           "LEFT_CTRL", "RIGHT_CTRL", "LEFT_SHIFT", "RIGHT_SHIFT", "LEFT_ALT", "RIGHT_ALT", "OSKEY")  # moving the picture
OWED = []     # pictures whose place is not on the screen now: the scene comes back there once it is


def _where(space):
    """(window, area) that shows this editor now, or None."""
    for w in bpy.context.window_manager.windows:
        for a in w.screen.areas:
            if a.type == "IMAGE_EDITOR" and a.spaces.active.as_pointer() == space:
                return w, a
    return None


def _hidden(space):
    return any(a.type == "IMAGE_EDITOR" and a.spaces.active.as_pointer() == space for s in bpy.data.screens for a in s.areas)


def _restore(space, was):
    """The 3D view in the place of a picture. Blender can change only an area that is on the screen."""
    place = _where(space)
    if place is None:
        return False
    editor = place[1].spaces.active
    for own, k, v in was:
        setattr(editor if own else editor.overlay, k, v)  # for when the artist opens a picture there
    place[1].type = "VIEW_3D"
    return True


def _settle():
    OWED[:] = [x for x in OWED if not _restore(*x) and _hidden(x[0])]
    return 0.1 if OWED else None


class Film:
    def __init__(self, view, spot):
        self.view, self.gone, self.handle = view, False, None
        self.again()
        area = spot[1]
        area.type = "IMAGE_EDITOR"
        space = area.spaces.active
        # Kept as a number and looked up each time: a window that was closed leaves nothing behind that could be asked.
        # Not the area: Blender puts what is in it into another one when a large view goes back to its place.
        self.space = space.as_pointer()
        self.was = [(space, k, getattr(space, k)) for k in BARE] + [(space.overlay, "show_overlays", space.overlay.show_overlays)]
        self.was = [(x == space, k, v) for x, k, v in self.was]
        space.show_region_header = space.show_region_toolbar = space.show_region_ui = space.show_gizmo = False
        space.overlay.show_overlays = False
        self.handle = bpy.types.SpaceImageEditor.draw_handler_add(self._draw, (), "WINDOW", "POST_PIXEL")

    def again(self):
        """For the first render, and for one that comes while an earlier picture is still shown."""
        self.shot, self.began, self.took = None, time.monotonic(), []
        self.strip, self.seen, self.ended, self.last = [], None, None, None
        self.fits, self.draws, self.drew = None, 0, 0.0

    def _place(self):
        """(window, area) while the picture is shown there, else None: the artist closed it or took it for something else."""
        return _where(self.space)

    def touched(self, window, event):
        """The picture is finished and the artist does something: the scene comes back first, whatever it is. A click on a
        workspace or on Back to Previous takes the picture's area off the screen, and Blender changes only what it shows.
        Over the picture nobody sees what a key or click would do to the scene, so there it only brings the scene back."""
        place = self._place()
        if self.gone or place is None:
            return {"FINISHED", "PASS_THROUGH"}
        a = place[1]
        over = window == place[0] and a.x <= event.mouse_x < a.x + a.width and a.y <= event.mouse_y < a.y + a.height
        if event.value != "PRESS" or event.type in HARMLESS or event.type.startswith("TIMER") or window != place[0] or over and event.type in LOOKING:
            return {"PASS_THROUGH"}
        self.back()
        return {"RUNNING_MODAL"} if over else {"FINISHED", "PASS_THROUGH"}

    def next(self, shot):
        place = self._place()
        if place is None:
            return self.back()
        now = time.monotonic()
        if self.shot and self.shot.at():
            self.took.append((now - self.shot.began) / (1 + self.shot.more))
        # Pictures that come faster than they can be looked at are not all read again.
        if len(self.strip) < 2 or now - self.last > 0.5:
            self._keep()
        self.shot = shot
        place[1].spaces.active.image = bpy.data.images.get("Render Result")

    def passed(self, note):
        """A picture is made without being shown."""
        self.shot.note, self.shot.made = note, 0
        self.shot.more += 1

    def _keep(self):
        """The picture that was finished last joins the row."""
        made = self.shot and self.shot.note.get("made")
        path = made and made()
        small = path and _small(path)
        if small:
            self.last = time.monotonic()
            self.strip = (self.strip + [small])[-STRIP:]

    def done(self, reply):
        good = isinstance(reply, dict) and reply.get("ok")
        if good:
            self._keep()
        got = reply.get("result") if good else None
        file = next((got[k] for k in ("output", "video") if isinstance(got.get(k), str)), "") if isinstance(got, dict) else ""
        self.ended, self.drew = time.monotonic(), 0.0
        of = self.shot.note.get("of", 1) if self.shot else 1
        self.words = ("Finished" + (f": {of} pictures" if of > 1 and not file else f": {os.path.basename(file)}" if file else "") if good else "Stopped before it was finished", good)

    def step(self):
        """Called by the live view's timer. Seconds until the next time, or None once the scene is back."""
        now = time.monotonic()
        if self.ended and now - self.ended > STAYS:
            self.back()
            return None
        place = self._place()
        if place is None:
            self.back()
            return None
        self._fit(*place)
        if now - self.drew > LOOKS:
            self.drew = now
            place[1].tag_redraw()
        return 0.1

    def _fit(self, window, area):
        """The whole picture above the words, once it is known how large it is. After that it stays where the artist puts it."""
        region = next(r for r in area.regions if r.type == "WINDOW")
        r = self.shot.scene.render if self.shot and not self.ended else None
        if r is None or not self.draws:
            return
        size = [n * r.resolution_percentage / 100 for n in (r.resolution_x, r.resolution_y)]
        want = (*size, region.width, region.height, "made" in self.shot.note)
        if want == self.fits:
            return
        self.fits = want
        k = watch.scale(region)
        low = self._low(k)
        zoom = min(region.width / size[0], (region.height - low) / size[1]) * 0.96
        with bpy.context.temp_override(window=window, area=area, region=region):
            bpy.ops.image.view_all()
            bpy.ops.image.view_zoom_ratio(ratio=zoom)
            bpy.ops.image.view_pan(offset=(0, -low / 2 / zoom))

    def _low(self, k):
        return (250 if self.shot and "made" in self.shot.note else 110) * k

    def back(self):
        """The scene again."""
        self.gone, self.strip, self.view.film = True, [], None
        if self.handle:
            bpy.types.SpaceImageEditor.draw_handler_remove(self.handle, "WINDOW")
            self.handle = None
        if not _restore(self.space, self.was) and _hidden(self.space):
            if not OWED:
                bpy.app.timers.register(_settle, first_interval=0.1, persistent=True)
            OWED.append((self.space, self.was))

    def left(self):
        """Seconds until everything is done, or None as long as nobody can tell."""
        shot, now = self.shot, time.monotonic()
        at, part, gone = shot.at(), shot.part(), now - shot.began
        if at and shot.made and shot.whole:
            each = gone / (shot.made + part)
            return each * (at[1] - shot.made - part)
        if at and self.took:
            recent = self.took[-10:]
            each = sum(recent) / len(recent)
            return (0 if shot.made else max(each - gone, 0)) + each * (at[1] - shot.note["at"])
        if at and shot.made:
            return gone * (at[1] - shot.note["at"])
        # Before the first samples Blender loads the scene, which says nothing about how fast it renders.
        if not shot.seen or part - shot.seen[1] < 0.03:
            return None
        speed = (part - shot.seen[1]) / (now - shot.seen[0])
        rest = (1 - part) / speed
        return rest + (gone + rest) * (at[1] - at[0] if at else 0)

    def _rough(self):
        """Cycles stops early where a picture is clean, so the first one is mostly done long before its samples say so."""
        c = getattr(self.shot.scene, "cycles", None)
        first = not self.took and not self.shot.made
        return "at most " if first and self.shot.scene.render.engine == "CYCLES" and c and c.use_adaptive_sampling else ""

    def _draw(self):
        if self.gone or not self.shot or bpy.context.space_data.as_pointer() != self.space:
            return
        self.draws += 1
        w, region = watch, bpy.context.region
        k, wide = watch.scale(region), region.width
        low, pad = self._low(k), 30 * k
        gpu.state.blend_set("ALPHA")
        w._rect(0, 0, wide, low, (0.03, 0.035, 0.045, 0.94))
        w._rect(0, region.height - 30 * bpy.context.preferences.system.ui_scale, wide, 30 * bpy.context.preferences.system.ui_scale, (0.03, 0.035, 0.045, 1))
        at, part = self.shot.at(), self.shot.part()
        if self.ended:
            words, good = self.words
            whole, color, side = 1.0 if good else 0.0, w.GOOD if good else w.BAD, f"took {_span(self.ended - self.began)}"
        else:
            words = f"Rendering picture {at[0]} of {at[1]}" if at else "Rendering the picture"
            whole = (at[0] - 1 + part) / at[1] if at else part
            left = self.left()
            side = ("Getting the scene ready" if not part and not at else "Cleaning up the grain" if "enois" in self.shot.stats and part > 0.99
                    else f"{self._rough()}about {_span(left)} left" if left is not None else "")
            color = w.BUSY
        if whole or not self.ended:
            w._rect(0, low, wide, 5 * k, (1, 1, 1, 0.15))
            w._rect(0, low, wide * whole, 5 * k, color)
        y = low - 62 * k
        w._dot(pad + 9 * k, y + 11 * k, 9 * k, color)
        x = pad + 36 * k + w._text(pad + 36 * k, y, 32 * k, w.WHITE, words, wide * 0.6)
        w._text(x + 30 * k, y, 24 * k, w.SOFT, side + ("" if self.ended else f"{'   ' if side else ''}{100 * part:.0f}% of this picture" if part and at else f"   {100 * part:.0f}%" if part else ""), wide - x - pad)
        w._text(pad + 36 * k, y - 30 * k, 18 * k, w.SOFT, "Esc stops it" if self.ended is None else "Click to see the scene again")
        if "made" in self.shot.note:
            x, high = pad, 126 * k
            for tex, a, b in reversed(self.strip):  # the newest first
                broad = high * a / b
                if x + broad > wide - pad:
                    break
                _picture(tex, x, 18 * k, broad, high)
                x += broad + 10 * k
            if not self.strip and not self.ended:
                w._text(pad + 36 * k, 70 * k, 20 * k, w.SOFT, "Finished pictures appear here")
        gpu.state.blend_set("NONE")


def _picture(tex, x, y, wide, high):
    s = gpu.shader.from_builtin("IMAGE")
    s.uniform_sampler("image", tex)
    batch_for_shader(s, "TRI_FAN", {"pos": [(x, y), (x + wide, y), (x + wide, y + high), (x, y + high)], "texCoord": [(0, 0), (1, 0), (1, 1), (0, 1)]}).draw(s)


def _small(path):
    """(texture, width, height) of a finished picture, read without putting it into the artist's file."""
    import imbuf
    try:
        img = imbuf.load(path)
        a, b = img.size
        size = (SMALL, max(1, round(SMALL * b / a)))
        img.resize(size)
        with img.with_buffer() as buf:
            px = np.array(buf)
        img.free()
    except (OSError, ValueError, RuntimeError, AttributeError):
        return None
    plain = px.dtype == np.uint8
    px = px.astype(np.float32) / 255 if plain else np.clip(px, 0, 1) ** (1 / 2.2)
    out = np.ones((size[1], size[0], 4), dtype=np.float32)
    n = px.shape[2] if px.ndim == 3 else 1
    out[..., :3] = px[..., :3] if n >= 3 else px.reshape(size[1], size[0], n)[..., :1]
    return gpu.types.GPUTexture(size, format="RGBA16F", data=gpu.types.Buffer("FLOAT", out.size, out.ravel())), *size
