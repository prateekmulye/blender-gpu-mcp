"""Keep a render from damaging the scene or an earlier picture.

A render has to change the engine, size, samples, device, output path, format,
passes and sometimes the camera. `Scope` remembers all of them first. If the
render fails they all go back. If it works, the settings the caller gave stay, as the
render tools promise, and the ones a render only filled in with a default go
back: asking for a wider picture must not cost the artist their sample count.
An isolated render puts everything back.

`staged` renders into a hidden folder beside the target and moves the result
into place only when it is complete, so a failed render never leaves a half
file where a good one was.
"""

import os
import shutil
import tempfile
import time
import warnings
from contextlib import contextmanager

import bpy

STAGE = ".bgmcp-render-"
STALE_SECONDS = 86400


# What a render fills in when it is not told: (arguments, group of settings, setting).
# None of the arguments given means the scene keeps its own value.
FILLED_IN = (
    (("width",), "render", "resolution_x"),
    (("height",), "render", "resolution_y"),
    (("width", "height"), "render", "resolution_percentage"),
    (("engine",), "render", "engine"),
    (("transparent",), "render", "film_transparent"),
    (("transparent",), "image", "color_mode"),
    (("samples",), "eevee", "taa_render_samples"),
    (("samples",), "cycles", "samples"),
    ((), "cycles", "use_adaptive_sampling"),
    (("denoise",), "cycles", "use_denoising"),
    (("denoise",), "cycles", "denoiser"),
    (("denoise",), "cycles", "denoising_use_gpu"),
    (("device",), "cycles", "device"),
)


def _plain(value):
    try:
        return tuple(_plain(v) for v in value) if not isinstance(value, (str, bytes, set)) and hasattr(value, "__len__") else value
    except TypeError:
        return value


def _owners(scene, layer):
    """Every group of settings a render may touch, containers before what depends on them."""
    r = scene.render
    # Reading Cycles settings without its preferences crashes Blender.
    cycles = bpy.context.preferences.addons.get("cycles")
    yield "scene", scene, ("frame_start", "frame_end", "frame_step", "use_nodes")
    yield "image", r.image_settings, None
    yield "video", getattr(r, "ffmpeg", None), None
    yield "render", r, None
    yield "view", scene.view_settings, None
    yield "display", scene.display_settings, None
    yield "eevee", getattr(scene, "eevee", None), None
    if cycles is not None:
        yield "cycles", getattr(scene, "cycles", None), None
        yield "layer cycles", getattr(layer, "cycles", None), None
    yield "layer", layer, None
    yield "layer eevee", getattr(layer, "eevee", None), None
    if scene.world is not None:
        yield "mist", scene.world.mist_settings, None


def _read(owner, only):
    out = {}
    for p in owner.bl_rna.properties:
        if p.is_readonly or p.type in ("POINTER", "COLLECTION") or (only and p.identifier not in only):
            continue
        try:
            out[p.identifier] = _plain(getattr(owner, p.identifier))
        except (AttributeError, RuntimeError, TypeError):
            continue
    return out


class Scope:
    """`with Scope(scene, isolated) as s:` around everything from the first setting to the finished file."""

    def __init__(self, scene, isolated=False, given=()):
        self.scene, self.isolated, self.changed = scene, isolated, False
        self.filled_in = {(group, key) for names, group, key in FILLED_IN if not any(n in given for n in names)}
        self.layer = bpy.context.view_layer
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            self.saved = [(name, owner, only, _read(owner, only)) for name, owner, only in _owners(scene, self.layer) if owner is not None]
        self.camera = scene.camera
        self.frame = (scene.frame_current, scene.frame_subframe)
        addon = bpy.context.preferences.addons.get("cycles")
        self.prefs = addon.preferences if addon is not None else None
        self.devices = None
        if self.prefs is not None:
            self.devices = (self.prefs.compute_device_type, {(d.type, d.id): d.use for d in self.prefs.devices})

    def __enter__(self):
        return self

    def __exit__(self, kind, error, trace):
        if kind is not None or self.isolated:
            self.restore()
        else:
            self._put_back([(name, owner, only, {k: v for k, v in old.items() if (name, k) in self.filled_in})
                            for name, owner, only, old in self.saved])
            self.changed = self.scene.camera != self.camera or any(
                # Where the last picture went says nothing about the scene.
                key != "filepath" and now.get(key) != value
                for _, owner, only, old in self.saved for now in (_read(owner, only),) for key, value in old.items())
        return False

    @staticmethod
    def _put_back(saved):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            # Some values only fit once another is back (bit depth after file format), and
            # setting a container resets its codec, so go round until nothing differs.
            for _ in range(5):
                wrong = 0
                for _name, owner, only, old in saved:
                    now = _read(owner, only)
                    for key, value in old.items():
                        if now.get(key) == value:
                            continue
                        wrong += 1
                        try:
                            setattr(owner, key, value)
                        except (AttributeError, RuntimeError, TypeError, ValueError):
                            pass
                if not wrong:
                    break

    def restore(self):
        scene = self.scene
        if scene.camera != self.camera:
            made = scene.camera
            scene.camera = self.camera
            if self.camera is None and made is not None:  # the only camera a render adds is the missing one
                data = made.data
                bpy.data.objects.remove(made, do_unlink=True)
                if data is not None and data.users == 0:
                    bpy.data.cameras.remove(data)
        self._put_back(self.saved)
        if (scene.frame_current, scene.frame_subframe) != self.frame:
            scene.frame_set(self.frame[0], subframe=self.frame[1])
        if self.devices is not None:
            backend, used = self.devices
            if self.prefs.compute_device_type != backend:
                self.prefs.compute_device_type = backend
            for d in self.prefs.devices:
                before = used.get((d.type, d.id))
                if before is not None and d.use != before:
                    d.use = before


@contextmanager
def staged(out):
    """Give a path to write instead of `out`. Every finished file (stereo makes two) then moves beside `out`."""
    folder, name = os.path.split(out)
    for old in os.scandir(folder):  # left by a Blender that was killed while rendering
        if old.name.startswith(STAGE) and old.is_dir(follow_symlinks=False) and time.time() - old.stat().st_mtime > STALE_SECONDS:
            shutil.rmtree(old.path, ignore_errors=True)
    stage = tempfile.mkdtemp(dir=folder, prefix=STAGE)
    try:
        yield os.path.join(stage, name)
        for f in sorted(os.listdir(stage)) if os.path.isdir(stage) else ():
            os.replace(os.path.join(stage, f), os.path.join(folder, f))
    finally:
        shutil.rmtree(stage, ignore_errors=True)
