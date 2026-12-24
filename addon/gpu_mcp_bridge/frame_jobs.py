"""Render a picture sequence that can be stopped and picked up again.

Every frame is rendered into a hidden folder and moved in when it is complete,
so a stop never leaves half a picture. New sequences fill up frame by frame.
Frames that replace earlier ones wait until all of them are ready.

The server says which step of the session the scene is at (a ticket). The
same call at the same step means the same pictures, so a call that comes again
after a crash or a lost connection renders only the frames that are missing or
damaged. Without a ticket (an open Blender, where the artist can change
anything between two calls) nothing is reused.
"""

import hashlib
import json
import os
import shutil
import tempfile
import time

import bpy

from . import ops, outputs
from .playback import Playback

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None

TICKET = {}  # {"step": number}, set by the server just before the call it belongs to


def op_render_ticket(args):
    TICKET.clear()
    TICKET["step"] = args.get("step")
    return {}


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def _used_files():
    """Pictures, sounds and caches the scene reads from disk: a changed one means new frames."""
    out = []
    for p in sorted({os.path.realpath(p) for p in bpy.utils.blend_paths(absolute=True, packed=False) if p}):
        try:
            s = os.stat(p)
            out.append([p, s.st_size, s.st_mtime_ns])
        except OSError:
            out.append([p, None, None])
    return out


class Job:
    """The frames of one call: where they wait, and which are done."""

    def __init__(self, args, paths):
        self.paths, self.done, self.fresh = paths, {}, True
        self.finals = {p for _, p in paths}
        self.replaces = any(os.path.lexists(p) for p in self.finals)
        step = TICKET.pop("step", None)
        self.dir, self.keep, self.lock = None, step is not None, None
        if not self.keep:
            home = os.path.dirname(paths[0][1])
            self.dir = tempfile.mkdtemp(dir=home, prefix=outputs.STAGE)
            return
        root = os.path.join(outputs._workspace(), ".bgmcp", "frames")
        what = json.dumps([args, step, bpy.app.version_string, _used_files()], sort_keys=True)
        self.dir = os.path.join(root, hashlib.sha256(what.encode()).hexdigest()[:24])
        os.makedirs(root, exist_ok=True)
        self.lock = self._alone(os.path.join(root, "lock"))
        for other in os.scandir(root):  # frames of a scene that has changed since
            if other.is_dir() and other.path != self.dir and self._note(other.path).get("step") != step:
                shutil.rmtree(other.path, ignore_errors=True)
        note = self._note(self.dir)
        if note:
            self.fresh, self.replaces = False, note["replaces"]
            self._read()
        else:
            shutil.rmtree(self.dir, ignore_errors=True)
            os.makedirs(self.dir)
            with open(os.path.join(self.dir, "job.part"), "w", encoding="utf-8") as f:
                json.dump({"step": step, "replaces": self.replaces}, f)
            os.replace(os.path.join(self.dir, "job.part"), os.path.join(self.dir, "job.json"))

    @staticmethod
    def _alone(path):
        """Wait until no other Blender renders frames here. One that lost its server stops after its current frame."""
        if fcntl is None:
            return None
        f = open(path, "w")
        while True:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return f
            except OSError:
                ops.progress("waiting for the interrupted render to finish its current frame")
                time.sleep(0.5)

    @staticmethod
    def _note(folder):
        try:
            with open(os.path.join(folder, "job.json"), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def _read(self):
        """Take back the frames that are still exactly as they were rendered."""
        try:
            with open(os.path.join(self.dir, "done.jsonl"), encoding="utf-8") as f:
                rows = [json.loads(line) for line in f if line.endswith("\n")]
        except (OSError, ValueError):
            return
        for r in rows:
            good = all(p in self.finals and any(os.path.isfile(x) and _sha256(x) == digest for x in (self.waiting(p), p))
                       for p, digest in r["files"].items())
            if good and r["files"]:
                self.done[r["frame"]] = list(r["files"])

    def waiting(self, final):
        return os.path.join(self.dir, os.path.basename(final))

    def finished(self, frame):
        """Blender has written this frame. Returns False when it wrote nothing."""
        made = [p for f, p in self.paths if f == frame and os.path.isfile(self.waiting(p)) and os.path.getsize(self.waiting(p))]
        if not made:
            return False
        if self.keep:
            with open(os.path.join(self.dir, "done.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps({"frame": frame, "files": {p: _sha256(self.waiting(p)) for p in made}}) + "\n")
        if not self.replaces:
            for p in made:
                os.replace(self.waiting(p), p)
        self.done[frame] = made
        return True

    def close(self):
        """Every frame is there: replace the earlier ones together."""
        moves = [(self.waiting(p), p) for made in self.done.values() for p in made if os.path.isfile(self.waiting(p))]
        if moves:
            spare = os.path.join(self.dir, ".spare")
            os.makedirs(spare, exist_ok=True)
            outputs.commit(moves, spare)
            shutil.rmtree(spare, ignore_errors=True)

    def drop(self):
        if self.lock:
            self.lock.close()
        if not self.keep:
            shutil.rmtree(self.dir, ignore_errors=True)


def stop_here(done, total):
    """Between two frames: end here when the client asked for it or has gone."""
    why = ops.ASKER_GONE and ops.ASKER_GONE()
    if why:
        raise ops.OpError(f"{why}, with {done} of {total} frames finished. They are kept: the same call renders the others")


def render(sc, args, paths, prefix):
    """Render what is missing. Returns (files made now, files kept from the same call before, how many frames those are)."""
    r = sc.render
    job = Job(args, paths)
    frames = sorted({f for f, _ in paths})
    kept = [f for f in frames if f in job.done]
    if not r.use_overwrite:  # the artist asked Blender to leave existing pictures alone
        frames = [f for f in frames if f in job.done or not all(os.path.lexists(p) for g, p in paths if g == f)]
        job.replaces = False
    todo = [f for f in frames if f not in job.done]
    made = []
    try:
        played = Playback(sc)
        for i, f in enumerate(todo):
            stop_here(len(kept) + i, len(frames))
            played.to(f)
            ops.progress(f"frame {f} ({len(kept) + i + 1} of {len(frames)})")
            sc.frame_start = sc.frame_end = f
            r.filepath = os.path.join(job.dir, os.path.basename(prefix))
            bpy.ops.render.render(animation=True)
            if job.finished(f):
                made.append(f)
        job.close()
    finally:
        job.drop()
    names = {f: [p for g, p in paths if g == f and p in job.done.get(f, ())] for f in frames}
    return [p for f in made for p in names[f]], [p for f in kept for p in names[f]], len(kept)
