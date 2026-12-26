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
import struct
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


def _exr_cut(f, size):
    """An EXR ends with the table of where its rows are, written into the place kept for it near the start."""
    flags = struct.unpack("<I", f.read(8)[4:])[0]
    many = bool(flags & 0x1000)

    def word():
        out = b""
        while (c := f.read(1)) not in (b"\0", b""):
            out += c
        return out

    while word():
        while True:
            word()  # the kind of value
            f.seek(struct.unpack("<I", f.read(4))[0], os.SEEK_CUR)
            if not word():
                break
        if not many:
            break
    table = f.tell()
    first = struct.unpack("<Q", f.read(8))[0]
    if not first:
        return True
    n, odd = divmod(first - table, 8)
    if odd or not 0 < n < 1 << 22:
        return False  # not in the order Blender writes
    f.seek(table)
    rows = struct.unpack(f"<{n}Q", f.read(8 * n))
    if not all(rows):
        return True
    head = 4 * many + (16 if flags & 0x200 else 4)
    f.seek(max(rows) + head)
    return not flags & 0x800 and max(rows) + head + 4 + struct.unpack("<I", f.read(4))[0] > size


def _movie_cut(f, size):
    """MP4 and MOV: boxes up to the last byte, one of them the list of pictures, which comes last."""
    at, kinds = 0, set()
    while at < size:
        f.seek(at)
        n, kind = struct.unpack(">I4s", f.read(8))
        if n == 1:
            n = struct.unpack(">Q", f.read(8))[0]
        n = n or size - at
        kinds.add(kind)
        if n < 8 or at + n > size:
            return True
        at += n
    return b"moov" not in kinds


def _matroska_cut(f, size):
    """MKV and WEBM: the length of everything is filled in at the end."""
    at = f.read(4096).find(b"\x18\x53\x80\x67") + 4
    f.seek(at)
    first = f.read(1)[0]
    n = 9 - first.bit_length()
    f.seek(at)
    value = int.from_bytes(f.read(n), "big") & ((1 << 7 * n) - 1)
    return value == (1 << 7 * n) - 1 or at + n + value > size


def _tail(ending):
    def cut(f, size):
        f.seek(max(0, size - len(ending)))
        return f.read() != ending
    return cut


CUT = {".png": _tail(b"\0\0\0\0IEND\xaeB`\x82"), ".jpg": _tail(b"\xff\xd9"), ".jpeg": _tail(b"\xff\xd9"), ".exr": _exr_cut,
       ".webp": lambda f, size: struct.unpack("<I", f.read(8)[4:])[0] + 8 > size,
       ".mp4": _movie_cut, ".mov": _movie_cut, ".mkv": _matroska_cut, ".webm": _matroska_cut}


def cut_off(path):
    """Whether a picture or video that Blender has just written stops too early. A full disk does that, and Blender says nothing."""
    size = os.path.getsize(path)
    look = CUT.get(os.path.splitext(path)[1].lower())
    if not size or not look:
        return not size
    with open(path, "rb") as f:
        try:
            return look(f, size)
        except (struct.error, IndexError):
            return True  # not even its beginning is whole


def trouble(path, more=4 << 20):
    """Why nothing can be written here, or no more than there is, or None."""
    try:
        if os.path.isdir(path):
            return "there is a folder in the place of the picture"
        at = os.path.getsize(path) if os.path.isfile(path) else 0
        with tempfile.TemporaryFile(dir=os.path.dirname(path)) as f:
            f.seek(at)
            f.write(bytes(more))
    except OSError as e:
        return e.strerror or str(e)
    return None


def whole(path):
    """Refuse a file, or a folder of files, that Blender has not written to its end."""
    from . import ops
    for p in [e.path for e in os.scandir(path) if e.is_file()] if os.path.isdir(path) else [path]:
        if cut_off(p):
            raise ops.Stopped(f"The picture could not be written to its end: {trouble(p) or 'the file stops too early'}")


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
            whole(part)
    finally:
        img.filepath_raw = out
