"""Files that went missing are found, named with what uses them, and put right without guessing, in real Blender.

    BLENDER_PATH=... python3 tests/lost_files.py target/debug/blender-gpu-mcp OUT_DIR

Two posters and a music strip are made, their files are moved the way people move folders, and
the pictures Blender renders before and after are compared. Standard library only."""
# proof: {exe} {ws}
import os
import shutil
import struct
import wave
import zlib

from faults import Server


def png(path, rgb, side=16):
    row = b"\0" + bytes(rgb) * side
    part = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))  # noqa: E731
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", side, side, 8, 2, 0, 0, 0)) + part(b"IDAT", zlib.compress(row * side)) + part(b"IEND", b""))


def middle(path):
    """Average color of the middle row of an 8-bit RGB PNG without filters worth naming: decoded here, not by Blender."""
    data = open(path, "rb").read()
    w, h, _, kind = struct.unpack(">IIBB", data[16:26])
    n, at, packed = {2: 3, 6: 4}[kind], 8, b""
    while at < len(data):
        size, name = struct.unpack(">I4s", data[at:at + 8])
        packed += data[at + 8:at + 8 + size] if name == b"IDAT" else b""
        at += size + 12
    raw, rows, last = zlib.decompress(packed), [], bytearray(w * n)
    for y in range(h):
        way, line = raw[y * (w * n + 1)], bytearray(raw[y * (w * n + 1) + 1:(y + 1) * (w * n + 1)])
        for x in range(w * n):
            a, b, c = (line[x - n] if x >= n else 0), last[x], (last[x - n] if x >= n else 0)
            p = a + b - c
            paeth = min((a, b, c), key=lambda v: abs(p - v))
            line[x] = (line[x] + (0, a, b, (a + b) // 2, paeth)[way]) & 255
        rows.append(line)
        last = line
    m = rows[h // 2]
    return [sum(m[i::n]) / w for i in range(3)]


def main():
    s = Server("lost", "--toolsets", "all")
    at = lambda *p: os.path.join(s.ws, *p)  # noqa: E731
    s.tool("reset_scene")
    assert s.data("missing_files")["missing"] == []
    png(at("art", "red.png"), (230, 20, 20))
    png(at("art", "blue.png"), (20, 20, 230))
    with wave.open(at("art", "hum.wav"), "wb") as w:
        w.setparams((1, 2, 8000, 0, "NONE", ""))
        w.writeframes(b"\0\1" * 8000)
    s.tool("show_picture", path="art/red.png", name="Red", location=[0, 0, 1], width=4, glow=1)
    s.tool("show_picture", path="art/blue.png", name="Blue", location=[9, 0, 1], width=4, glow=1)
    s.tool("strip_add", kind="sound", name="Hum", path="art/hum.wav", start=1)
    s.tool("set_camera", location=[0, -3, 1], target=[0, 0, 1])
    shot = {"width": 32, "height": 32, "samples": 4, "device": "cpu", "look": "standard"}
    s.tool("render", output="before.png", **shot)
    assert s.data("missing_files")["missing"] == []

    # The folder moves, and a second blue.png turns up somewhere else.
    shutil.move(at("art"), at("project", "pictures"))
    png(at("old", "blue.png"), (20, 230, 20))
    s.tool("checkpoint", action="save", name="moved")
    s.tool("checkpoint", action="restore", name="moved")
    s.tool("render", output="lost.png", **shot)
    red, gone = middle(at("before.png")), middle(at("lost.png"))
    assert red[0] > 200 > 100 > red[2] and gone[2] > 150, (red, gone)  # Blender's pink

    got = s.data("missing_files")
    rows = {r["file"]: r for r in got["missing"]}
    assert set(rows) == {"red.png", "blue.png", "hum.wav"} and got["count"] == 3, got
    assert rows["red.png"]["found"] == ["project/pictures/red.png"] and rows["red.png"]["used_by"], rows
    assert rows["blue.png"]["found"] == ["old/blue.png", "project/pictures/blue.png"], rows
    assert s.data("missing_files") == got  # looking changes nothing

    got = s.data("missing_files", fix=True)
    rows = {r["file"]: r for r in got["missing"]}
    assert (got["fixed"], got["count"]) == (2, 1) and rows["red.png"]["now"] == "project/pictures/red.png", got
    assert "more than one file" in rows["blue.png"]["note"] and "now" not in rows["blue.png"], got  # never a guess
    got = s.data("missing_files", fix=True, look_in="project")
    assert got["fixed"] == 1 and got["missing"][0]["now"] == "project/pictures/blue.png", got
    assert s.data("missing_files")["missing"] == []
    s.tool("render", output="after.png", **shot)
    after = middle(at("after.png"))
    assert all(abs(a - b) < 0.01 for a, b in zip(red, after)), (red, after)
    print(f"red poster: {red} before, {gone} when lost, {after} after the fix")

    os.remove(at("project", "pictures", "red.png"))
    got = s.data("missing_files", fix=True)
    assert "found" not in got["missing"][0] and "copy the files" in got["note"], got
    said = s.tool("missing_files", ok=False, look_in="nowhere")
    assert "nowhere" in said or "look_in" in said, said
    s.close()
    print("OK")


if __name__ == "__main__":
    main()
