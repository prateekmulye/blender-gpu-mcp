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

from . import ops, watch

STAYS = 8.0   # seconds the finished picture stays, unless the work goes on before
LOOKS = 0.5   # seconds between two drawings of the words: drawing takes from the render
TELLS = 10.0  # seconds between two words to whoever waits for the render
STRIP = 12    # finished pictures shown at once
SMALL = 240   # pixels across, for one of them
HANDLERS = ("render_stats", "render_post", "render_cancel")
STOPPED = "The render was stopped in Blender before it was finished: by the artist with Esc, or by an error that Blender shows there. Ask the artist before you render again"


class Shot:
    """One call of Blender's own render, beside its other work."""

    def __init__(self, ask, note):
        self.note, self.began, self.cancelled = note, time.monotonic(), False
        self.stats, self.made = "", 0
        self.scene = bpy.data.scenes[ask["scene"]] if "scene" in ask else bpy.context.window.scene if bpy.context.window else bpy.context.scene
        self.view = bpy.context.preferences.view
        self.was = self.scene.render.use_lock_interface, self.view.render_display_type
        self.hear = [(getattr(bpy.app.handlers, n), getattr(self, "_" + n)) for n in HANDLERS]
        for lot, f in self.hear:
            lot.append(f)
        try:
            self.scene.render.use_lock_interface = True
            if watch.is_open():
                self.view.render_display_type = "NONE"  # the live view shows it; elsewhere it opens as the artist has set it
            with bpy.context.temp_override(window=bpy.context.window or bpy.context.window_manager.windows[0]):
                if "RUNNING_MODAL" not in bpy.ops.render.render("INVOKE_DEFAULT", **ask):
                    raise RuntimeError("Blender did not start the render")
        except Exception:
            self.end()
            raise

    # Blender calls these from the thread that renders, so they only write something down.
    def _render_stats(self, words, *_):
        if isinstance(words, str):
            self.stats = words

    def _render_post(self, *_):
        self.made += 1
        self.stats = ""

    def _render_cancel(self, *_):
        self.cancelled = True

    def running(self):
        return bpy.app.is_job_running("RENDER")

    def end(self):
        for lot, f in self.hear:
            if f in lot:
                lot.remove(f)
        try:
            self.scene.render.use_lock_interface, self.view.render_display_type = self.was
        except ReferenceError:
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


class Work:
    """A request that may stop for renders. `turn` runs it on until its answer is there or a render is under way."""

    def __init__(self, steps):
        self.steps, self.shot, self.film = steps, None, None
        self.told = time.monotonic()

    def turn(self):
        """The answer, or None while a render is running."""
        go, given = self.steps.send, None
        if self.shot:
            if self.shot.running():
                self._tell()
                return None
            self.shot.end()
            if self.shot.cancelled:
                go, given = self.steps.throw, ops.OpError(STOPPED)
            self.shot = None
        while True:
            try:
                ask, note = go(given)
                if can():
                    self.shot = Shot(ask, note)
                    self.film = self.film or show()
                    if self.film:
                        self.film.next(self.shot)
                    return None
                bpy.ops.render.render(**ask)
                go, given = self.steps.send, None
            except StopIteration as e:
                if self.film:
                    self.film.done(e.value)
                return e.value
            except RuntimeError as e:
                go, given = self.steps.throw, e

    def _tell(self):
        """So that whoever waits knows it goes on, however long one picture takes."""
        now = time.monotonic()
        if now - self.told > TELLS:
            self.told = now
            at, part = self.shot.at(), self.shot.part()
            ops.progress((f"picture {at[0]} of {at[1]}, " if at else "") + (f"{100 * part:.0f}% of the picture" if part else f"rendering for {now - self.shot.began:.0f} s"))


def can():
    """In the background, or while the artist renders something, Blender has nothing to show it in."""
    return not bpy.app.background and bool(bpy.context.window_manager.windows) and not bpy.app.is_job_running("RENDER")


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


class Film:
    def __init__(self, view, spot):
        self.view, self.window, self.area = view, spot[0], spot[1]
        self.again()
        self.area.type = "IMAGE_EDITOR"
        space = self.area.spaces.active
        space.show_region_header = space.show_region_toolbar = space.show_region_ui = space.show_gizmo = False
        space.overlay.show_overlays = False
        self.handle = bpy.types.SpaceImageEditor.draw_handler_add(self._draw, (), "WINDOW", "POST_PIXEL")

    def again(self):
        """For the first render, and for one that comes while an earlier picture is still shown."""
        self.shot, self.began, self.took = None, time.monotonic(), []
        self.strip, self.seen, self.ended, self.last = [], None, None, None
        self.fits, self.draws, self.drew = None, 0, 0.0

    def next(self, shot):
        now = time.monotonic()
        if self.shot and self.shot.at():
            self.took.append(now - self.shot.began)
        self.shot = shot
        made = shot.note.get("made")
        # Pictures that come faster than they can be looked at are not all read again.
        if made and (len(self.strip) < 2 or now - self.last > 0.5):
            self.last = now
            self.strip = (self.strip + [t for t in [_small(made)] if t])[-STRIP:]
        self.area.spaces.active.image = bpy.data.images.get("Render Result")

    def done(self, reply):
        good = isinstance(reply, dict) and reply.get("ok")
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
        try:
            here = self.area.type == "IMAGE_EDITOR"
        except ReferenceError:
            here = False
        if not here:  # the artist took the window for something else
            self.back()
            return None
        self._fit()
        if now - self.drew > LOOKS:
            self.drew = now
            self.area.tag_redraw()
        return 0.1

    def _fit(self):
        """The whole picture above the words, once it is known how large it is. After that it stays where the artist puts it."""
        region = next(r for r in self.area.regions if r.type == "WINDOW")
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
        with bpy.context.temp_override(window=self.window, area=self.area, region=region):
            bpy.ops.image.view_all()
            bpy.ops.image.view_zoom_ratio(ratio=zoom)
            bpy.ops.image.view_pan(offset=(0, -low / 2 / zoom))

    def _low(self, k):
        return (250 if self.shot and "made" in self.shot.note else 110) * k

    def back(self):
        """The scene again."""
        if self.handle:
            bpy.types.SpaceImageEditor.draw_handler_remove(self.handle, "WINDOW")
            self.handle = None
        self.view.film = None
        try:
            if self.area.type == "IMAGE_EDITOR":
                self.area.type = "VIEW_3D"
        except ReferenceError:
            pass
        self.strip = []

    def left(self):
        """Seconds until everything is done, or None as long as nobody can tell."""
        shot, now = self.shot, time.monotonic()
        at, part, gone = shot.at(), shot.part(), now - shot.began
        if at and shot.made:  # one call that makes the whole sequence
            each = gone / (shot.made + part)
            return each * (at[1] - shot.made - part)
        if at and self.took:
            recent = self.took[-10:]
            each = sum(recent) / len(recent)
            return max(each - gone, 0) + each * (at[1] - at[0])
        if part < 0.05:
            return None
        return gone / part * ((at[1] - at[0] if at else 0) + 1 - part)

    def _draw(self):
        if bpy.context.area != self.area or not self.shot:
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
                    else f"about {_span(left)} left" if left is not None else "")
            color = w.BUSY
        if whole or not self.ended:
            w._rect(0, low, wide, 5 * k, (1, 1, 1, 0.15))
            w._rect(0, low, wide * whole, 5 * k, color)
        y = low - 62 * k
        w._dot(pad + 9 * k, y + 11 * k, 9 * k, color)
        x = pad + 36 * k + w._text(pad + 36 * k, y, 32 * k, w.WHITE, words, wide * 0.6)
        w._text(x + 30 * k, y, 24 * k, w.SOFT, side + ("" if self.ended else f"{'   ' if side else ''}{100 * part:.0f}% of this picture" if part and at else f"   {100 * part:.0f}%" if part else ""), wide - x - pad)
        if self.ended is None:
            w._text(pad + 36 * k, y - 30 * k, 18 * k, w.SOFT, "Esc stops it")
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
