"""Write files so that nobody ever finds half of one, or half of a set.

Everything is built in a hidden folder beside the target and moved in when it
is complete. One file moves with a single rename. For a set, a note with every
move is written first, to `.bgmcp/moving/`. If the computer stops between two
moves, the server finds the note at its next start and makes the moves that
are left (src/moving.rs). If a move fails, the earlier files go back.
"""

import json
import os
import secrets
import shutil
import tempfile
import time
from contextlib import contextmanager

STAGE = ".bgmcp-render-"
STAGES = (STAGE, ".bgmcp-export-", ".bgmcp-frames-")
STALE_SECONDS = 86400
WROTE = []  # what this call has put in its final place, for the receipt


def _workspace():
    from . import ops
    return os.path.realpath(ops.WORKSPACE)


def _sync(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    except OSError:
        pass  # Windows cannot sync a file that is open for reading
    finally:
        os.close(fd)


def _write_note(moves):
    root = _workspace()
    folder = os.path.join(root, ".bgmcp", "moving")
    os.makedirs(folder, exist_ok=True)
    rel = [{"from": os.path.relpath(a, root).replace(os.sep, "/"), "to": os.path.relpath(b, root).replace(os.sep, "/"), "bytes": os.path.getsize(a)}
           for a, b in moves]
    path = os.path.join(folder, secrets.token_hex(16))
    with open(path + ".part", "w", encoding="utf-8") as f:
        json.dump({"moves": rel}, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(path + ".part", path + ".json")
    return path + ".json"


def _keep_old(path, kept):
    if not os.path.lexists(path):
        return None
    try:
        os.link(path, kept, follow_symlinks=False)
    except (OSError, NotImplementedError):  # some disks have no hard links
        shutil.copy2(path, kept)
    return kept


def move(a, b):
    """Put one finished file in its final place."""
    os.replace(a, b)
    WROTE.append(b)


def note(path):
    """A file, or a folder of files, that Blender itself has finished."""
    WROTE.extend(_files(path) if os.path.isdir(path) else [path])


def wrote():
    """The files of this call that are still there: [path in the workspace, bytes]."""
    root = _workspace()
    out = {}
    for path in WROTE:
        rel = os.path.relpath(os.path.realpath(path), root).replace(os.sep, "/")
        if not rel.startswith("..") and not any(p.startswith(".bgmcp") for p in rel.split("/")) and os.path.isfile(path):
            out[rel] = os.path.getsize(path)
    return [[k, v] for k, v in out.items()]


def commit(moves, spare):
    """Move finished files into place, in this order. `spare` is a hidden folder for the ones they replace."""
    for a, _ in moves:
        _sync(a)
    note = _write_note(moves) if len(moves) > 1 else None
    done = []
    try:
        for i, (a, b) in enumerate(moves):
            os.makedirs(os.path.dirname(b), exist_ok=True)
            kept = _keep_old(b, os.path.join(spare, f".bgmcp-old-{i}"))
            os.replace(a, b)
            done.append((b, kept))
    except OSError:
        for b, kept in reversed(done):
            if kept:
                os.replace(kept, b)
            else:
                os.remove(b)
        raise
    else:
        WROTE.extend(b for _, b in moves)
    finally:
        if note:
            os.remove(note)


def _clear_old(folder):
    """Remove what a stopped Blender left here more than a day ago."""
    for old in os.scandir(folder):
        if old.name.startswith(STAGES) and old.is_dir(follow_symlinks=False) and time.time() - old.stat().st_mtime > STALE_SECONDS:
            shutil.rmtree(old.path, ignore_errors=True)


def _files(stage):
    return sorted(os.path.join(d, f) for d, _, names in os.walk(stage) for f in names)


@contextmanager
def bundle(folder, last=None):
    """Give a hidden folder to fill. All of it then moves into `folder`, the file named `last` at the end."""
    _clear_old(folder)
    stage = tempfile.mkdtemp(dir=folder, prefix=STAGE)
    try:
        yield stage
        if not os.path.isdir(stage):
            return
        made = sorted(_files(stage), key=lambda p: p == os.path.join(stage, last or ""))
        spare = os.path.join(stage, ".spare")
        os.mkdir(spare)
        commit([(p, os.path.join(folder, os.path.relpath(p, stage))) for p in made], spare)
    finally:
        shutil.rmtree(stage, ignore_errors=True)


@contextmanager
def staged(out):
    """Give a path to write instead of `out`. Every finished file (stereo makes two) then moves beside `out`."""
    folder, name = os.path.split(out)
    if any(part.startswith(".bgmcp") for part in folder.split(os.sep)):
        yield out  # already in a hidden folder
        return
    with bundle(folder, name) as stage:
        yield os.path.join(stage, name)


def save_image(img, out, file_format="PNG"):
    """Save an image datablock. It keeps pointing at `out`."""
    img.file_format = file_format
    try:
        with staged(out) as part:
            img.filepath_raw = part
            img.save()
    finally:
        img.filepath_raw = out
