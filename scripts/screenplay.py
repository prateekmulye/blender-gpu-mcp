#!/usr/bin/env python3
"""Store local Fountain drafts and break down an explicitly approved revision."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile


MAX_DRAFT_BYTES = 1024 * 1024
HEADING = re.compile(r"^(?:(?:INT\.?/EXT|I/E|INT|EXT|EST)(?:\.|\s)|\.[^\W_])", re.IGNORECASE)
SCENE_ID = re.compile(r"^(.+?)\s+#([A-Za-z0-9][A-Za-z0-9.-]{0,31})#$")
SHA256 = re.compile(r"[0-9a-f]{64}")


def revision_path(store, revision):
    if type(revision) is not int or not 1 <= revision <= 9999:
        raise ValueError("Revision must be an integer from 1 to 9999")
    drafts = store / "drafts"
    path = drafts / f"{revision:04d}.fountain"
    if drafts.is_symlink() or path.is_symlink():
        raise ValueError("Draft paths cannot be symlinks")
    return path


def read_bytes(path, limit):
    if not path.is_file():
        raise ValueError(f"Expected a file at {path}")
    with path.open("rb") as handle:
        content = handle.read(limit + 1)
    if not content or len(content) > limit:
        raise ValueError(f"{path.name} must contain between 1 and {limit} bytes")
    return content


def draft_text(data):
    text = data.decode("utf-8-sig")
    if not text.strip() or "\0" in text:
        raise ValueError("Use a non-empty UTF-8 Fountain draft without NUL bytes")
    return text


def write_atomic(path, content, *, create_only):
    path.parent.mkdir(parents=True, exist_ok=True)
    # Same-filesystem staging makes the final pathname visible only after the write.
    with tempfile.TemporaryDirectory(prefix=".screenplay-", dir=path.parent) as temp:
        staged = Path(temp) / path.name
        with staged.open("wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        if create_only:
            try:
                os.link(staged, path)
            except FileExistsError:
                raise ValueError(f"Draft {path.stem} already exists; choose a new revision") from None
        else:
            os.replace(staged, path)


def visible_text(text):
    # Preserve line numbers. Unclosed notes are literal, even before block comments.
    visible = []
    cursor = 0
    opener = re.compile(r"/\*|\[\[")
    while match := opener.search(text, cursor):
        start, body = match.span()
        block = match[0] == "/*"
        close = text.find("*/" if block else "]]", body)
        if close == -1 and not block:
            # No later note can close either. Continue looking for block comments.
            opener = re.compile(r"/\*")
            continue
        end = len(text) if close == -1 else close + 2
        visible.append(text[cursor:start])
        visible.append("\n" * text.count("\n", start, end))
        cursor = end
    visible.append(text[cursor:])
    return "".join(visible)


def scenes_in(text):
    # ponytail: index headings and scene numbers only; use a Fountain parser if full screenplay grammar is needed.
    visible = visible_text(text)
    lines = ["", *visible.splitlines(), ""]
    scenes = {}
    for number in range(1, len(lines) - 1):
        line = lines[number].strip()
        if lines[number - 1].strip() or lines[number + 1].strip() or not HEADING.match(line):
            continue
        tagged = SCENE_ID.fullmatch(line)
        if not tagged:
            raise ValueError(f"Line {number}: end the scene heading with a stable scene ID, for example #COURT-1#")
        heading, scene_id = tagged.groups()
        if scene_id.upper() in scenes:
            raise ValueError(f"Line {number}: Duplicate scene ID #{scene_id}#")
        scenes[scene_id.upper()] = {"id": scene_id, "heading": heading.lstrip(".").strip(), "line": number}
    if not scenes:
        raise ValueError("No scene headings found; separate each numbered heading with blank lines")
    return list(scenes.values())


def approved_draft(store, revision, expected):
    if not isinstance(expected, str) or not SHA256.fullmatch(expected):
        raise ValueError("Supply the exact 64-character SHA-256 from the saved revision")
    data = read_bytes(revision_path(store, revision), MAX_DRAFT_BYTES)
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError("Draft SHA-256 differs from the selected revision; inspect or save a new revision")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True, help="Existing local Blender workspace")
    commands = parser.add_subparsers(dest="command", required=True)
    save = commands.add_parser("save", help="Archive a draft without replacing a revision")
    save.add_argument("revision", type=int)
    save.add_argument("draft", type=Path)
    approve = commands.add_parser("approve", help="Operator approval of one exact archived draft")
    approve.add_argument("revision", type=int)
    approve.add_argument("sha256")
    commands.add_parser("breakdown", help="Print the approved scene manifest as JSON")
    args = parser.parse_args()
    try:
        workspace = args.workspace.resolve(strict=True)
        if not workspace.is_dir():
            raise ValueError("Workspace must be an existing directory")
        store = workspace / "screenplay"
        if store.is_symlink():
            raise ValueError("Screenplay directory cannot be a symlink")
        approval = store / "approved.json"
        if args.command == "save":
            target = revision_path(store, args.revision)
            data = read_bytes(args.draft, MAX_DRAFT_BYTES)
            draft_text(data)
            write_atomic(target, data, create_only=True)
            result = {
                "revision": args.revision, "sha256": hashlib.sha256(data).hexdigest(),
                "path": target.relative_to(workspace).as_posix(),
            }
        else:
            if approval.is_symlink():
                raise ValueError("Approval pointer cannot be a symlink")
            if args.command == "approve":
                data = approved_draft(store, args.revision, args.sha256)
                scenes_in(draft_text(data))
                result = {"revision": args.revision, "sha256": args.sha256}
                write_atomic(approval, (json.dumps(result) + "\n").encode(), create_only=False)
            else:
                if not approval.exists():
                    raise ValueError("No approved screenplay; have the operator approve a saved revision first")
                selected = json.loads(read_bytes(approval, 4096))
                if not isinstance(selected, dict) or set(selected) != {"revision", "sha256"}:
                    raise ValueError("Invalid approval pointer; have the operator approve a saved revision again")
                data = approved_draft(store, selected["revision"], selected["sha256"])
                result = {
                    "script_revision": selected["revision"], "script_sha256": selected["sha256"],
                    "scenes": scenes_in(draft_text(data)),
                }
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, OSError) as error:
        parser.exit(1, f"screenplay: {error}\n")


if __name__ == "__main__":
    main()
