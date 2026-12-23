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
    bpy.ops.wm.save_as_mainfile(filepath=tmp, copy=True, compress=False, check_existing=False)
    os.replace(tmp, out)
    return {"ms": round((time.perf_counter() - t0) * 1000), "bytes": os.path.getsize(out),
            "objects": len(bpy.data.objects)}


def op_session_load(args):
    src = _session_file(args, True)
    t0 = time.perf_counter()
    bpy.ops.wm.open_mainfile(filepath=src, load_ui=False, use_scripts=False)
    return {"ms": round((time.perf_counter() - t0) * 1000), "objects": len(bpy.data.objects),
            "scene": bpy.context.scene.name}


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
}
