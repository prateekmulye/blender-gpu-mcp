"""Session durability: checkpoint files the server uses to keep a scene
alive across Blender restarts, a liveness ping, and render progress.

Checkpoints only live in the workspace's private .bgmcp folder, which tool
paths can never name. Loading never runs scripts stored in the file.
Same rules as ops.py: bounded arguments, workspace-only paths, no eval/exec.
"""

import os
import time

import bpy

from . import ops
from .ops import OpError, _path


def _session_file(args, must_exist):
    p = _path(args, "path", (".blend",), must_exist=must_exist)
    root = os.path.join(os.path.realpath(ops.WORKSPACE), ".bgmcp")
    if os.path.commonpath([p, root]) != root:
        raise OpError("session files live in the workspace's .bgmcp folder")
    return p


def op_session_save(args):
    """Save a copy of the open scene. Written to a temp file and renamed, so a
    crash during the save never leaves a half-written checkpoint."""
    out = _session_file(args, False)
    tmp = out[:-len(".blend")] + ".part.blend"
    t0 = time.perf_counter()
    ops.save_copy(tmp, compress=False, check_existing=False)
    os.replace(tmp, out)
    return {"ms": round((time.perf_counter() - t0) * 1000), "bytes": os.path.getsize(out),
            "objects": len(bpy.data.objects)}


def _finish_edits():
    """Leave Edit Mode and the like, as Tab would: a file can be saved in the middle, and Blender then hides what the mesh holds."""
    names, windows = [], bpy.context.window_manager.windows
    # Right after a file is opened from the timer of an open Blender, no window is the current one.
    with bpy.context.temp_override(**({"window": windows[0]} if bpy.context.window is None and len(windows) else {})):
        layer = bpy.context.view_layer
        was = layer.objects.active
        for o in [o for o in layer.objects if o.mode != "OBJECT"]:
            names.append(o.name)
            layer.objects.active = o
            bpy.ops.object.mode_set(mode="OBJECT")
        if names:
            layer.objects.active = was
    return names


def op_session_load(args):
    src = _session_file(args, True)
    t0 = time.perf_counter()
    bpy.ops.wm.open_mainfile(filepath=src, load_ui=False, use_scripts=False)
    _finish_edits()
    return {"ms": round((time.perf_counter() - t0) * 1000), "objects": len(bpy.data.objects),
            "scene": bpy.context.scene.name}


def op_open_blend(args):
    """Open an artist's file as it is."""
    src = _path(args, "path", (".blend",), must_exist=True)
    from . import hands
    if not bpy.app.background and bpy.data.is_dirty and hands.ever() and not args.get("discard"):
        raise OpError("the open scene has unsaved work. Save it first, or pass discard to drop it")
    try:
        bpy.ops.wm.open_mainfile(filepath=src, load_ui=False, use_scripts=False)
    except RuntimeError as e:
        raise OpError(f"Blender cannot open this file: {str(e).strip()[:200]}") from None
    left = _finish_edits()
    missing = sorted({lib.name for lib in bpy.data.libraries if not os.path.isfile(bpy.path.abspath(lib.filepath))})
    lost = sorted({i.name for i in bpy.data.images if i.source == "FILE" and not i.packed_file and i.filepath and not os.path.isfile(bpy.path.abspath(i.filepath, library=i.library))})
    from .ops_exact import op_exact_plan
    rest = [{k: e[k] for k in ("id", "about", "problem", "request") if k in e} for e in op_exact_plan({})["edits"] if e.get("problem") and e["state"] == "in the scene" and "is hidden by the edit" not in e["problem"]]
    return {**({"exact_edits_that_lost_their_place": rest} if rest else {}), "scene": bpy.context.scene.name, "objects": len(bpy.context.scene.objects), "camera": bpy.context.scene.camera.name if bpy.context.scene.camera else None,
            **({"was_open_for_editing": left} if left else {}), "worlds_you_can_edit": [c.name for c in bpy.data.collections if c.get("bgmcp_world")], "missing_linked_files": missing, "missing_images": lost}


def op_hands(args):
    """For the server, before it changes the scene or goes back to an earlier save."""
    import bpy
    from . import hands
    return {**hands.status(args), "objects": len(bpy.context.scene.objects)}


def op_ping(args):
    return {"pong": True}


@bpy.app.handlers.persistent
def _on_render(scene, *_):
    ops.progress(f"rendered frame {scene.frame_current}")


def install_handlers():
    """Report every finished render (stills, sprite frames, animation frames)."""
    posts = bpy.app.handlers.render_post
    if not any(getattr(h, "__name__", "") == "_on_render" for h in posts):
        posts.append(_on_render)


OPS = {
    "session_save": op_session_save,
    "session_load": op_session_load,
    "ping": op_ping,
    "hands": op_hands,
    "open_blend": op_open_blend,
}
