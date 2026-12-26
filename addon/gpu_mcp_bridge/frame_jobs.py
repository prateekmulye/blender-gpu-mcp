"""Render a picture sequence that can be stopped and picked up again.

Every frame is rendered into a hidden folder and moved in when it is complete,
so a stop never leaves half a picture. New sequences fill up frame by frame.
Frames that replace earlier ones wait until all of them are ready.

The server says which step of the session the scene is at (a ticket). The
same call at the same step means the same pictures, so a call that comes again
after a crash or a lost connection renders only the frames that are missing or
damaged. An open Blender gets no ticket and reuses nothing: the artist can
change anything there between two calls, and no list of what to look for is
complete.
"""

import hashlib
import json
import os
import shutil
import tempfile
import time

import bpy

from . import ops, outputs, same_picture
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

    def newest(self, frame):
        """A picture of this frame as it is on the disk now, to be shown, or None."""
        return next((x for f, p in self.paths if f == frame for x in (self.waiting(p), p) if os.path.isfile(x)), None)

    def finished(self, frame):
        """Blender has written this frame. Returns False when it wrote nothing."""
        made = [p for f, p in self.paths if f == frame and os.path.isfile(self.waiting(p))]
        if not made:
            return False
        for p in made:
            outputs.whole(self.waiting(p))
        if self.keep:
            with open(os.path.join(self.dir, "done.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps({"frame": frame, "files": {p: _sha256(self.waiting(p)) for p in made}}) + "\n")
        if not self.replaces:
            for p in made:
                outputs.move(self.waiting(p), p)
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

    def said(self, frames, rest, skips=False, gone=False):
        """What a call that was ended leaves behind, and how to go on. rest: the argument that renders from a frame on. skips: the scene leaves existing pictures alone. gone: another scene is open now."""
        n, left = len(self.done), [f for f in frames if f not in self.done]
        if not n:
            return "No frame was finished, and earlier files are unchanged"
        have = f"{n} of {len(frames)} frames are finished"
        if gone:
            return f"{have}{', but the earlier pictures were not replaced' if self.replaces else ' and in place'}. They show the scene that was open before: open its file first, then make the same call again. Rendering the rest from the scene that is open now would mix two scenes in one sequence"
        if self.keep:
            return f"{have} and kept: the same call renders the others"
        if self.replaces:
            return f"{have}, but new pictures replace earlier ones only when all are there: the earlier ones are unchanged, and the same call renders all again"
        if skips:
            return f"{have} and in place: the same call renders the others"
        go_on = f": to render only the others, make the call with {rest(left[0])}" if left and max(self.done) < left[0] else ""
        return f"{have} and in place. The same call would render them again{go_on}"

    def drop(self):
        if self.lock:
            self.lock.close()
        if not self.keep:
            shutil.rmtree(self.dir, ignore_errors=True)


def stop_here(done, total):
    """Between two frames: end here when the client asked for it or has gone."""
    why = ops.ASKER_GONE and ops.ASKER_GONE()
    if why:
        raise ops.Stopped(f"{why}, with {done} of {total} frames finished")


def render(sc, args, paths, prefix):
    """Render what is missing, by steps (ops.by_steps). Returns (files made now, files kept from the same call before, how many frames those are, what reuse did)."""
    r = sc.render
    job = Job(args, paths)
    frames = sorted({f for f, _ in paths})
    kept = [f for f in frames if f in job.done]
    if not r.use_overwrite:  # the artist asked Blender to leave existing pictures alone
        frames = [f for f in frames if f in job.done or not all(os.path.lexists(p) for g, p in paths if g == f)]
        job.replaces = False
    todo = [f for f in frames if f not in job.done]
    made, overwrite = [], r.use_overwrite  # asked now: the scene may be gone when the render ends
    try:
        old = Reuse(sc, args, job, todo) if args.get("reuse") else None
        ready = len(kept) + (len(old.frames) if old else 0)
        todo = [f for f in todo if f not in job.done]
        played = Playback(sc)

        def shoot(f):
            played.to(f)
            sc.frame_start = sc.frame_end = f
            r.filepath = os.path.join(job.dir, os.path.basename(prefix))
            yield {"animation": True}, {"at": min(len(job.done) + 1, len(frames)), "of": len(frames), "made": lambda: job.newest(f)}

        def keep(f):
            if not job.finished(f):
                why = next((w for g, p in paths if g == f and (w := outputs.trouble(job.waiting(p)))), "it gives no reason")
                raise ops.Stopped(f"Blender wrote no picture for frame {f}: {why}")
            made.append(f)

        for i, f in enumerate(todo):
            stop_here(ready + i, len(frames))
            ops.progress(f"frame {f} ({ready + i + 1} of {len(frames)})")
            yield from shoot(f)
            keep(f)
        if old and old.frames and not (yield from old.check(shoot)):
            for f in old.frames:
                stop_here(len(frames) - len(old.frames), len(frames))
                ops.progress(f"frame {f} again")
                yield from shoot(f)
                keep(f)
            old.frames = []
        job.close()
        if old:
            old.remember(made)
    except ops.Stopped as e:
        e.kept = job.said(frames, lambda f: f"start {f}", skips=not overwrite, gone=e.gone)
        raise
    finally:
        job.drop()
    names = {f: [p for g, p in paths if g == f and p in job.done.get(f, ())] for f in frames}
    return [p for f in made for p in names[f]], [p for f in kept for p in names[f]], len(kept), old.said() if old else None


class Reuse:
    """Take over the pictures of earlier renders that this one would only make again."""

    def __init__(self, sc, args, job, todo):
        self.job, self.frames, self.prints, self.why, self.bad, self.checked = job, [], {}, None, None, None
        r = sc.render
        device = sc.cycles.device if r.engine == "CYCLES" else "GPU"
        try:
            self.prints = same_picture.fingerprints(sc, todo, device, ops.progress)
        except same_picture.Unsure as e:
            self.why = str(e)
            return
        known = same_picture.known()
        for f in todo:
            finals = [p for g, p in job.paths if g == f]
            files = same_picture.still_there(known.get(self.prints[f], ()))
            if files and len(files) == len(finals):
                for a, b in zip(files, finals):
                    shutil.copyfile(a, job.waiting(b))
                if job.finished(f):
                    self.frames.append(f)

    def check(self, shoot):
        """Render one reused frame after all, the one nearest to a new one, and compare."""
        new = [f for f in self.job.done if f not in self.frames]
        f = min(self.frames, key=lambda f: (min((abs(f - g) for g in new), default=0), f))
        job, spots = self.job, []
        for p in job.done[f]:
            spot = job.waiting(p)
            held = os.path.join(job.dir, "held-" + os.path.basename(p))
            source = spot if os.path.isfile(spot) else p
            shutil.copyfile(source, held)
            spots.append((spot, held, source == spot))
        ops.progress(f"rendering frame {f} again to check it")
        yield from shoot(f)
        good = all(same_picture.alike(spot, held) for spot, held, _ in spots)
        for spot, held, waits in spots:
            if waits:
                os.replace(held, spot)
            else:
                os.remove(held)
                os.remove(spot)
        self.checked = f
        if not good:
            self.bad = f
        return good

    def remember(self, made):
        root = outputs._workspace()
        known = {self.prints[f]: [[os.path.relpath(p, root), _sha256(p)] for p in self.job.done[f]]
                          for f in [*made, *self.frames] if f in self.prints}
        if known:
            same_picture.remember(known)

    def said(self):
        if self.why:
            return {"reused": 0, "why": f"every frame was rendered, because {self.why}"}
        if self.bad is not None:
            return {"reused": 0, "why": f"every frame was rendered: frame {self.bad} looked the same to Blender but came out different"}
        if not self.frames:
            return {"reused": 0, "why": "no earlier picture shows the same. These are remembered for the next render"}
        return {"reused": len(self.frames), "frames": _spans(self.frames), "checked": self.checked}


def _spans(frames):
    """[1, 2, 3, 8] as [[1, 3], [8, 8]]."""
    out = []
    for f in sorted(frames):
        if out and f == out[-1][1] + 1:
            out[-1][1] = f
        else:
            out.append([f, f])
    return out
