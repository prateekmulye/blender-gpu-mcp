"""Files a scene needs and can't find: pink materials, silent sounds, empty movie clips.

`missing_files` names each one with what uses it, looks for a file of the same name in
the workspace, and with `fix` points the scene to it. It never guesses: two files with
the same name are both reported and neither is taken.
"""

import os

import bpy

from . import ops
from .ops import OpError
from .ops_color import _rel

MOST_FILES = 50_000
SHOWN = 100
KINDS = (("picture", "images"), ("movie clip", "movieclips"), ("sound", "sounds"), ("font", "fonts"), ("volume", "volumes"),
         ("cache", "cache_files"), ("linked file", "libraries"))


def _paths(kind, block):
    """The files on disk that this block reads. Tiles of one picture are separate files."""
    if getattr(block, "packed_file", None) or len(getattr(block, "packed_files", ())) or block.filepath in ("", "<builtin>"):
        return []
    if kind == "picture" and block.source not in ("FILE", "SEQUENCE", "MOVIE", "TILED"):
        return []
    path = os.path.realpath(bpy.path.abspath(block.filepath, library=getattr(block, "library", None)))
    if kind == "picture" and block.source == "TILED":
        return [path.replace("<UDIM>", str(t.number)) for t in block.tiles]
    return [path]


def lost():
    """[(kind, block, [paths that are not there])]"""
    out = []
    for kind, group in KINDS:
        for block in getattr(bpy.data, group):
            gone = [p for p in _paths(kind, block) if not os.path.isfile(p)]
            if gone:
                out.append((kind, block, gone))
    return out


def _files(root, names):
    """name in lower case -> every file of that name under root. Hidden folders are the tool's own."""
    found, seen = {}, 0
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for f in files:
            seen += 1
            if seen > MOST_FILES:
                raise OpError(f"more than {MOST_FILES} files to look through. Give look_in, a smaller folder")
            if f.lower() in names:
                found.setdefault(f.lower(), []).append(os.path.realpath(os.path.join(folder, f)))
    return found


def _match(gone, found):
    """The one place where all the lost files of a block are, or every candidate."""
    folders = None
    for p in gone:
        here = {os.path.dirname(c) for c in found.get(os.path.basename(p).lower(), ())}
        folders = here if folders is None else folders & here
    return sorted(folders or ())


def op_missing_files(args):
    root = os.path.realpath(ops.WORKSPACE)
    where = os.path.realpath(args["look_in"]) if args.get("look_in") else root
    if os.path.commonpath([where, root]) != root or not os.path.isdir(where):
        raise OpError("look_in must be a folder in the workspace")
    gone = lost()
    if not gone:
        return {"missing": [], "note": "every file this scene needs is there"}
    found = _files(where, {os.path.basename(p).lower() for _, _, paths in gone for p in paths})
    users = bpy.data.user_map(subset=[b for _, b, _ in gone])
    rows, fixed = [], 0
    for kind, block, paths in gone:
        row = {"kind": kind, "name": block.name, "file": os.path.basename(paths[0])}
        if len(paths) > 1:
            row["files"] = len(paths)
        row["used_by"] = sorted({u.name for u in users.get(block, ()) if u != block})[:8]
        folders = _match(paths, found)
        real = [os.path.join(f, os.path.basename(block.filepath.replace("\\", "/"))) for f in folders]
        if len(folders) == 1 and args.get("fix") and block.library is None and kind != "linked file":
            before = block.filepath
            block.filepath = real[0]
            if kind == "picture":
                block.reload()
            if any(b is block for _, b, _ in lost()):
                block.filepath = before
                row["note"] = "the file found has another way of writing its name; rename it to match"
            else:
                fixed += 1
                row["now"] = _rel(real[0])
        elif folders:
            row["found"] = [_rel(p) for p in real[:8]]
            if len(folders) > 1:
                row["note"] = "more than one file has this name: give look_in, the folder with the right one"
            elif args.get("fix"):
                row["note"] = "a linked file is not changed here: put the file back where it was, or link it again with asset_link"
        rows.append(row)
    out = {"missing": rows[:SHOWN], "count": len(rows) - fixed}
    if fixed:
        out["fixed"] = fixed
    if len(rows) > SHOWN:
        out["note"] = f"the first {SHOWN} of {len(rows)}"
    elif len(rows) > fixed:
        ready = sum("found" in r and "note" not in r for r in rows)
        out["note"] = (f"{ready} can be put right: call again with fix true" if ready and not args.get("fix")
                       else "copy the files that were not found into the workspace and call again")
    return out


OPS = {"missing_files": op_missing_files}
