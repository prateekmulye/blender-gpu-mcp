"""draft_check says how far a draft is from the finished picture. Is that true?

    BLENDER_PATH=... python3 tests/draft_quality.py target/debug/blender-gpu-mcp OUT_DIR

The error is worked out again here from the EXR files, by a reader of our own, and compared
with a much deeper reference; the settings it advises are rendered and measured. Standard library only."""
# proof: {exe} {ws}
import json
import math
import os
import struct
import zlib
from array import array

from faults import Server


def picture(path):
    """(width, height) and all red, then green, then blue values of a 32-bit float, ZIP-packed scanline EXR."""
    raw = open(path, "rb").read()
    assert raw[:4] == b"\x76\x2f\x31\x01" and raw[5] & 2 == 0, "not a plain EXR"
    at, head = 8, {}
    while raw[at]:
        name, kind = raw[at:].split(b"\0", 2)[:2]
        at += len(name) + len(kind) + 2
        n = struct.unpack_from("<i", raw, at)[0]
        head[name.decode()] = raw[at + 4:at + 4 + n]
        at += 4 + n
    names, rest = [], head["channels"]
    while rest[0]:
        name, rest = rest.split(b"\0", 1)
        assert struct.unpack_from("<i", rest)[0] == 2, "not 32-bit float"
        names, rest = names + [name.decode()], rest[16:]
    x0, y0, x1, y1 = struct.unpack("<4i", head["dataWindow"])
    w, h, planes = x1 - x0 + 1, y1 - y0 + 1, {n: array("f") for n in names}
    assert head["compression"] == b"\x03"
    for start in struct.unpack_from(f"<{(h + 15) // 16}Q", raw, at + 1):
        y, n = struct.unpack_from("<2i", raw, start)
        lines = min(16, h - (y - y0))
        want, data = 4 * w * lines * len(names), raw[start + 8:start + 8 + n]
        if n < want:  # packed: differences between neighbors, with every other byte in the second half
            part = bytearray(zlib.decompress(data))
            for i in range(1, len(part)):
                part[i] = (part[i - 1] + part[i] - 128) & 255
            data = bytearray(want)
            data[0::2], data[1::2] = part[:(want + 1) // 2], part[(want + 1) // 2:]
        for line in range(lines):
            for c, name in enumerate(names):
                planes[name].frombytes(data[4 * w * (line * len(names) + c):][:4 * w])
    return (w, h), [v for c in "RGB" for v in planes[c]]


def rms(a, b=None):
    return math.sqrt(sum((x - (b[i] if b else 0)) ** 2 for i, x in enumerate(a)) / len(a))


def main():
    s = Server("draft", "--toolsets", "all")
    call = s.data
    call("reset_scene")
    call("add_primitive", kind="plane", name="Floor", size=20)
    call("add_primitive", kind="monkey", name="Head", size=2, location=[0, 0, 1])
    call("add_light", kind="area", name="Key", energy=300, location=[3, -3, 5])
    call("set_world", color=[0.2, 0.3, 0.5], strength=0.5)
    call("set_camera", location=[0, -6, 2], target=[0, 0, 1])
    small = {"width": 96, "height": 64, "device": "cpu"}
    asked = ["engine", "resolution_x", "resolution_y", "filepath", "use_compositing"]
    before = (call("describe", target="scene/render", props=asked)["props"], call("describe", target="scene/cycles", props=["seed", "samples", "use_denoising", "use_adaptive_sampling"])["props"])

    got = call("draft_check", drafts=[{"samples": 8}, {"samples": 32}, {"samples": 8, "denoise": True}, {"samples": 32, "scale": 0.5}],
               reference_samples=256, frames=[1], output="check", max_error_percent=3, shot_frames=240, **small)
    rows = got["drafts"]
    folder = os.path.join(s.ws, "check")
    assert json.load(open(os.path.join(folder, "report.json")))["drafts"] == rows
    _, one = picture(os.path.join(folder, "reference_1_0.exr"))
    _, two = picture(os.path.join(folder, "reference_1_1.exr"))
    ref = [(a + b) / 2 for a, b in zip(one, two)]
    level, noise = rms(ref), rms(one, two) / 2
    assert abs(100 * noise / level - got["reference"]["own_noise_percent"]) < 0.01, (noise / level, got["reference"])
    for i in (0, 1, 2):
        size, px = picture(os.path.join(folder, f"draft{i + 1}_1.exr"))
        mine = 100 * math.sqrt(max(rms(px, ref) ** 2 - noise**2, 0)) / level
        print(f"draft {i + 1}: {rows[i]['error_percent']}% said, {mine:.3f}% worked out here")
        assert abs(mine - rows[i]["error_percent"]) < 0.01, (i, mine, rows[i])
    assert picture(os.path.join(folder, "draft4_1.exr"))[0] == (48, 32)
    assert rows[0]["error_percent"] > 1.6 * rows[1]["error_percent"], rows  # four times the samples: about half the error
    assert rows[0]["worst_area_percent"] > rows[0]["error_percent"] and "flicker_percent" not in rows[0]
    assert rows[1]["shot_minutes"] == round(rows[1]["seconds_per_frame"] * 4, 2)

    # A shallow reference gives the same answer as one 16 times deeper, because its own noise is taken off.
    deep = call("draft_check", drafts=[{"samples": 8}], reference_samples=4096, **small)
    rough = call("draft_check", drafts=[{"samples": 8}], reference_samples=64, **small)
    a, b = deep["drafts"][0]["error_percent"], rough["drafts"][0]["error_percent"]
    raw = math.hypot(b, rough["reference"]["own_noise_percent"])
    print(f"error of 8 samples: {a}% against 4096 samples, {b}% against 64, {raw:.3f}% if the reference's noise stayed in")
    assert abs(b - a) < 0.08 * a and abs(b - a) < abs(raw - a), (a, b, raw)

    # The number of samples it advises does keep the limit.
    advised = rows[1].get("samples_estimate", 32)
    kept = call("draft_check", drafts=[{"samples": advised}, {"samples": 2}], reference_samples=max(512, 4 * advised), max_error_percent=3, **small)
    assert kept["drafts"][0]["error_ok"] and not kept["drafts"][1]["error_ok"] and kept["cheapest_that_fits"] == 1, kept
    none = call("draft_check", drafts=[{"samples": 2}], reference_samples=64, max_error_percent=0.01, max_seconds=0.0001, **small)
    assert none["cheapest_that_fits"] is None and not none["drafts"][0]["seconds_ok"], none

    # Flicker: a moving object under fixed noise, two neighboring frames.
    call("keyframe", name="Head", frame=1, location=[0, 0, 1])
    call("keyframe", name="Head", frame=2, location=[0.3, 0, 1])
    pair = call("draft_check", drafts=[{"samples": 4}, {"samples": 32}], frames=[1, 2], reference_samples=256, **small)["drafts"]
    assert pair[0]["flicker_percent"] > pair[1]["flicker_percent"] > 0, pair

    after = (call("describe", target="scene/render", props=asked)["props"], call("describe", target="scene/cycles", props=["seed", "samples", "use_denoising", "use_adaptive_sampling"])["props"])
    assert after == before, (before, after)
    assert "says little" in s.tool("draft_check", ok=False, drafts=[{"samples": 128}], reference_samples=256, **small)
    call("delete_object", name="Key")
    call("set_world", color=[0, 0, 0], strength=0)
    assert "completely black" in s.tool("draft_check", ok=False, drafts=[{"samples": 2}], reference_samples=16, output="dark", **small)
    assert not os.path.exists(os.path.join(s.ws, "dark"))
    s.close()
    print("OK")


if __name__ == "__main__":
    main()
