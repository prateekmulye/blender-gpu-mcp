"""End-to-end for the editorial toolset: edits out to timeline files and back, frame by frame.

    BLENDER_PATH=... python3 tests/editorial.py target/debug/blender-gpu-mcp OUT_DIR [group ...]

Groups: otio, speeds, edl, animatic, foreign, ntsc, scenes, refuse, subtitles (default: all). Each starts its own server.

Every frame of the test footage carries its own number as black and white bars, so a rendered picture
says which frame it shows. The files are read by small OTIO and EDL readers written here, which share no
code with the add-on. The official readers check them too when this Python has opentimelineio and otio-cmx3600-adapter,
or OTIO_PYTHON names a Python that does. Timecode inside media needs ffmpeg. Otherwise only the standard library.
"""
# proof: {exe} {ws}
import importlib.util, json, math, os, re, shutil, struct, subprocess, sys, wave, zlib
from fractions import Fraction

exe, top = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
ws = p = None
n = 0
W, H = 64, 48


def rpc(method, params=None, notify=False):
    global n
    msg = {"jsonrpc": "2.0", "method": method, "params": params or {}}
    if not notify:
        n += 1
        msg["id"] = n
    p.stdin.write(json.dumps(msg) + "\n")
    p.stdin.flush()
    while not notify:
        m = json.loads(p.stdout.readline())
        if "id" in m:
            return m


def tool(tool_name, ok=True, **args):
    r = rpc("tools/call", {"name": tool_name, "arguments": args})
    if "result" not in r:
        raise SystemExit(f"{tool_name}: {r['error']}")
    r = r["result"]
    text = r["content"][0]["text"]
    if r["isError"] == ok:
        raise SystemExit(f"{tool_name} {args}: expected {'success' if ok else 'error'}, got: {text[:2500]}")
    print(f"{'ok ' if ok else 'err'} {tool_name}: {text.splitlines()[0][:220]}")
    return json.loads(text) if ok else text


def at(path):
    return os.path.join(ws, path)


def start(group):
    global ws, p
    ws = os.path.join(top, group)
    os.makedirs(ws, exist_ok=True)
    p = subprocess.Popen([exe, "serve", "--workspace", ws, "--toolsets", "all"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "editorial", "version": "0"}})
    rpc("notifications/initialized", notify=True)


# ------------------------------------------------------------- footage that says its own frame number

def png(path, rows):
    raw = b"".join(b"\0" + bytes(r) for r in rows)
    chunk = lambda k, d: struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d))  # noqa: E731
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 0, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def pixels(path):
    """An 8-bit PNG as rows of gray values."""
    raw, pos, body = open(path, "rb").read(), 8, b""
    while pos < len(raw):
        size, kind = struct.unpack(">I4s", raw[pos:pos + 8])
        if kind == b"IHDR":
            w, h, depth, color = struct.unpack(">IIBB", raw[pos + 8:pos + 18])
        elif kind == b"IDAT":
            body += raw[pos + 8:pos + 8 + size]
        pos += size + 12
    assert depth == 8, path
    ch = {0: 1, 2: 3, 6: 4}[color]
    data, stride, last, rows = zlib.decompress(body), w * ch, bytearray(w * ch), []
    for y in range(h):
        f, line = data[y * (stride + 1)], bytearray(data[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for i in range(stride):
            a, b, c = (line[i - ch] if i >= ch else 0), last[i], (last[i - ch] if i >= ch else 0)
            near = min((a, b, c), key=lambda v: abs(a + b - c - v))
            line[i] = (line[i] + (0, a, b, (a + b) // 2, near)[f]) & 255
        last = line
        rows.append(line[::ch])
    return rows


def number(rows):
    """(clip letter 1-3, frame) written in a picture, or None where there is no clean one."""
    row = rows[H // 2]
    bits = [row[4 * i + 2] for i in range(16)]
    if any(30 < b < 225 for b in bits) or bits[15] < 225:  # the last bar is always white
        return None
    v = sum((b > 128) << i for i, b in enumerate(bits))
    return v >> 8 & 7, v & 255


def footage(which, count):
    """Numbered pictures shots/<which>/<which>_1001.png and a lossless-enough movie of them."""
    folder = at(f"shots/{which}")
    os.makedirs(folder, exist_ok=True)
    code = "abc".index(which) + 1
    for f in range(count):
        v = f | code << 8 | 1 << 15
        line = [255 if v >> (x // 4) & 1 else 0 for x in range(W)]
        png(f"{folder}/{which}_{1001 + f}.png", [line] * H)


def movies(rate=24, base=1.0, counts=(("a", 120), ("b", 120), ("c", 100))):
    tool("scene_use", name="make", create=True)
    tool("set_props", target="scene/render", props={"fps": rate, "fps_base": base, "resolution_x": W, "resolution_y": H})
    tool("set_props", target="scene/view_settings", props={"view_transform": "Standard"})
    for which, count in counts:
        footage(which, count)
        tool("strip_add", kind="image", sequence=True, path=f"shots/{which}/{which}_1001.png", name=which, start=1)
        tool("render_animation", video=f"media/{which}.mov", start=1, end=count, width=W, height=H, quality="LOSSLESS")
        tool("strip_edit", name=which, remove=True)
    with wave.open(at("media/tone.wav"), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(48000)
        w.writeframes(b"".join(struct.pack("<h", int(9000 * math.sin(i / 12) * (1 + i // 24000 % 2))) for i in range(48000 * 5)))


def stamp(which, timecode):
    """Put a start timecode into a movie, as a camera does."""
    if not shutil.which("ffmpeg"):
        print("SKIP timecode inside media: no ffmpeg")
        return False
    src, tmp = at(f"media/{which}.mov"), at("media/tmp.mov")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", src, "-map", "0:v", "-c", "copy", "-timecode", timecode, tmp], check=True)
    os.replace(tmp, src)
    return True


def film(folder, first, last):
    """Every frame of the active scene's edit as pictures."""
    tool("render_animation", frames=f"{folder}/f_", format="png", start=first, end=last, width=W, height=H)
    return [pixels(at(f"{folder}/f_{f:04d}.png")) for f in range(first, last + 1)]


def apart(a, b):
    return max(abs(x - y) for r, s in zip(a, b) for x, y in zip(r, s))


def same_film(one, two, limit=2):
    assert len(one) == len(two), (len(one), len(two))
    off = [(f, apart(a, b), number(a), number(b)) for f, (a, b) in enumerate(zip(one, two)) if apart(a, b) > limit]
    assert not off, f"{len(off)} of {len(one)} pictures differ: {off[:8]}"
    print(f"    {len(one)} pictures the same")


# ------------------------------------------------------------- readers written for this test only

def secs(t):
    rate = t["rate"]
    rate = Fraction(round(rate) * 1000, 1001) if abs(rate - round(rate)) > 0.001 else Fraction(round(rate))
    return Fraction(t["value"]) / rate


def read_otio(path, fps):
    """{track number: {frame: (file, media frame)}} for picture tracks, frames under a transition left out."""
    doc, out = json.load(open(path)), []
    for track in doc["tracks"]["children"]:
        if track["kind"] != "Video":
            continue
        pos, seen, soft = Fraction(0), {}, set()
        for item in track["children"]:
            kind = item["OTIO_SCHEMA"].split(".")[0]
            if kind == "Transition":
                a, b = pos - secs(item["in_offset"]) * fps, pos + secs(item["out_offset"]) * fps
                soft |= set(range(round(a), round(b)))
                continue
            count = round(secs(item["source_range"]["duration"]) * fps)
            if kind == "Clip":
                ref = item["media_references"][item["active_media_reference_key"]]
                if not ref["OTIO_SCHEMA"].startswith("Generator") and ref["available_range"]:
                    rate = secs({"value": 1, "rate": ref["available_range"]["start_time"]["rate"]}) ** -1
                    name = ref.get("target_url") or ref["target_url_base"] + ref["name_prefix"]
                    begin = (secs(item["source_range"]["start_time"]) - secs(ref["available_range"]["start_time"])) * rate
                    warp = [e["time_scalar"] for e in item["effects"] if e["OTIO_SCHEMA"].startswith(("LinearTimeWarp", "FreezeFrame"))]
                    step = Fraction(warp[0] if warp else 1).limit_denominator(10000) * rate / fps
                    for i in range(count):
                        k = i if step >= 0 else count - 1 - i
                        seen[round(pos) + i] = (name, math.floor(begin + k * abs(step) + Fraction(1, 10000)))
            pos += count
        out.append({f: v for f, v in seen.items() if f not in soft})
    return doc, out


def frames_tc(text, base):
    h, m, s, f = map(int, re.split("[:;]", text))
    return ((h * 60 + m) * 60 + s) * base + f


def read_edl(path, base):
    rows = []
    for line in open(path):
        m = re.match(r"(\d+)\s+(\S+)\s+(\S+)\s+(C|D|W\d+)\s+(\d+)?\s*(\d\d\S+)\s+(\d\d\S+)\s+(\d\d\S+)\s+(\d\d\S+)", line)
        if m:
            rows.append({"n": int(m[1]), "reel": m[2], "ch": m[3], "how": m[4], "long": int(m[5] or 0), "t": [frames_tc(x, base) for x in m.groups()[5:9]]})
        elif line.startswith("M2"):
            rows[-1]["speed"] = float(line.split()[2])
        elif line.startswith("* "):
            rows[-1].setdefault("notes", []).append(line[2:].strip())
    return rows


def official(kind, path):
    """The same file through the official OpenTimelineIO library: the cut as [track, name, start, length, source start]."""
    here = all(importlib.util.find_spec(m) for m in ("opentimelineio", "otio_cmx3600_adapter"))
    python = os.environ.get("OTIO_PYTHON") or (sys.executable if here else None)
    if not python:
        print("SKIP the official OpenTimelineIO reader: pip install opentimelineio otio-cmx3600-adapter")
        return None
    code = """
import json, sys, opentimelineio as otio
t = otio.adapters.read_from_file(sys.argv[1], **({"rate": 24} if sys.argv[2] == "edl" else {}))
out = []
for i, track in enumerate(t.tracks):
    at = 0
    for c in track:
        if isinstance(c, otio.schema.Gap):
            at += c.duration().rescaled_to(24).value
        elif isinstance(c, otio.schema.Clip):
            s = c.trimmed_range()
            at, begin = at + s.duration.rescaled_to(24).value, at
            out.append([track.kind, c.name, begin, s.duration.rescaled_to(24).value, s.start_time.value,
                        [e.time_scalar for e in c.effects if hasattr(e, "time_scalar")]])
        elif isinstance(c, otio.schema.Transition):
            out.append([track.kind, c.transition_type, c.in_offset.value, c.out_offset.value])
print("OUT " + json.dumps(out))
"""
    r = subprocess.run([python, "-c", code, path, kind], capture_output=True, text=True)
    assert "OUT " in r.stdout, r.stderr[-1500:]
    return json.loads(r.stdout.split("OUT ")[1])


# ------------------------------------------------------------- the edit under test

def cut(name, extras=True, fade=6):
    """A cut with what editors use every day. Runs from frame 1 to 200."""
    tool("scene_use", name=name, create=True)
    tool("set_props", target="scene/render", props={"resolution_x": W, "resolution_y": H})
    tool("set_props", target="scene/view_settings", props={"view_transform": "Standard"})
    tool("strip_add", kind="movie", path="media/a.mov", name="A", start=1, channel=1, with_sound=False)
    tool("strip_edit", name="A", trim=[11, 51])
    tool("strip_edit", name="A", start=1, **({"fade_in": fade} if fade else {}))                    # media 10-49 on 1-40
    tool("strip_add", kind="movie", path="media/b.mov", name="B", start=10, channel=2, with_sound=False)
    tool("strip_edit", name="B", trim=[40, 80])                         # media 30-69 on 40-79
    tool("transition", **{"from": "A", "to": "B"}, kind="cross", length=10, name="X")
    tool("strip_add", kind="image", sequence=True, path="shots/c/c_1001.png", name="C", start=80, channel=1)
    tool("strip_edit", name="C", trim=[85, 110])                        # pictures 5-29 on 85-109
    tool("strip_add", kind="movie", path="media/a.mov", name="Rev", start=101, channel=1, with_sound=False)
    tool("strip_edit", name="Rev", trim=[110, 140], reverse=True)
    tool("strip_add", kind="image", path="shots/b/b_1008.png", name="Still", start=150, length=20, channel=1)
    tool("strip_add", kind="sound", path="media/tone.wav", name="Tone", start=1, channel=5)
    tool("strip_edit", name="Tone", trim=[13, 101], volume=0.5, fade_out=12)
    tool("strip_split", name="Tone", frame=60)
    tool("markers", add=[{"name": "Beat", "frame": 60}, {"name": "End", "frame": 150}])
    if extras:
        tool("strip_add", kind="movie", path="media/b.mov", name="Top", start=150, channel=3, with_sound=False)
        tool("strip_edit", name="Top", trim=[160, 201], opacity=0.5, transform={"offset": [6, -4], "scale": [0.5, 0.5], "rotation_deg": 10})
        tool("strip_add", kind="text", text="Hello", name="Title", start=120, length=20, channel=4, font_size=12)


def show(frames):
    """Numbers seen in pictures, as runs: [(first frame, letter, media frame at its start, step)]."""
    return [number(f) for f in frames]


def otio():
    movies()
    coded = stamp("b", "10:00:00:00")
    cut("Cut")
    before = film("before", 1, 200)
    r = tool("edit_export", output="out/cut.otio")
    assert r["read_back"] == {"frames_compared": 200, "frames_different": 0} and "left_out" not in r, r
    assert [t["name"] for t in r["tracks"]] == ["Channel 1", "Channel 3", "Channel 4", "Channel 5"], r  # both sides of the dissolve share a track
    # The numbers in the pictures say the same as the file, read by the reader above.
    doc, tracks = read_otio(at("out/cut.otio"), 24)
    checked = 0
    for f, (path, k) in tracks[0].items():
        if f < 109 or 139 <= f < 159:  # where nothing is on top
            got = number(before[f])
            k = 7 if "b_1008" in path else k
            assert got == ("abc".index(path.rsplit("/", 1)[1][0]) + 1, k), (f, path, k, got)
            checked += 1
    assert checked > 80, checked
    for f in range(109, 119):
        assert number(before[f]) == (1, tracks[0][f][1]), (f, tracks[0][f], number(before[f]))
    clips = {c["name"]: c for t in doc["tracks"]["children"] for c in t["children"] if c["OTIO_SCHEMA"] == "Clip.2"}
    if coded:  # 10:00:00:00 at 24 fps is frame 864000
        assert clips["B"]["source_range"]["start_time"]["value"] == 864000 + 30 + 5, clips["B"]["source_range"]
    assert clips["Rev"]["effects"][-1]["time_scalar"] == -1
    assert clips["A"]["media_references"]["DEFAULT_MEDIA"]["target_url"].startswith("file:///"), clips["A"]["media_references"]
    lib = official("otio", at("out/cut.otio"))
    if lib:
        want = [["Video", "SMPTE_Dissolve", 0, 6], ["Video", "A", 0, 35, 10, []], ["Video", "SMPTE_Dissolve", 5, 5], ["Video", "B", 35, 35, 864035 if coded else 35, []]]
        assert lib[:4] == want, lib[:4]
    # Back in: every picture is the same as before, and the edit stays editable.
    r = tool("edit_import", path="out/cut.otio", scene="Back")
    assert r["built"] == {"frames_compared": 200, "frames_different": 0} and "missing" not in r and r["frames"] == [1, 200] and r["markers"] == 2, r
    same_film(before, film("after", 1, 200))
    kinds = [s["type"] for s in tool("vse_info")["strips"]]
    assert sorted(kinds) == sorted(["movie"] * 4 + ["image"] * 2 + ["cross", "text", "sound", "sound"]), kinds
    assert [(m["name"], m["frame"]) for m in tool("vse_info")["markers"]] == [("Beat", 60), ("End", 150)]
    sound = tool("describe", target="scene/sequence_editor/strips/Tone", props=["volume"])["props"]["volume"]["value"]
    assert abs(sound - 0.5) < 1e-6, sound
    assert tool("edit_check", path="out/cut.otio", scene="Cut")["verdict"] == "pass"
    # A one-frame slip is seen, and where.
    tool("scene_use", name="Cut")
    tool("run_op", op="sequencer.select_all", mode="OBJECT", props={"action": "DESELECT"})
    tool("strip_edit", name="C", trim=[86, 110])
    r = tool("edit_check", path="out/cut.otio")
    assert r["verdict"] == "fail" and r["different_at"] == [[84, 84]] and r["frames_different"] == 1, r


def speeds():
    """A file with speeds, as another editor would write it: each clip asks for frames we can count."""
    movies(counts=(("a", 120), ("b", 120)))
    rate = lambda v: {"OTIO_SCHEMA": "RationalTime.1", "rate": 24.0, "value": v}  # noqa: E731
    span = lambda a, b: {"OTIO_SCHEMA": "TimeRange.1", "start_time": rate(a), "duration": rate(b)}  # noqa: E731
    for kind in ("movie", "pictures"):
        kids, want, pos = [], [], 0
        for i, (speed, begin, count) in enumerate(((2, 10, 30), (0.5, 20, 41), (-1, 40, 25), (-2, 10, 20), (1.25, 3, 60), (0.75, 7, 50), (0, 33, 12), (-0.5, 60, 21), (3.5, 1, 20), (1, 90, 10))):
            name = "ab"[i % 2]
            fx = {"OTIO_SCHEMA": "FreezeFrame.1" if speed == 0 else "LinearTimeWarp.1", "name": "", "effect_name": "", "metadata": {}, "time_scalar": speed}
            ref = {"OTIO_SCHEMA": "ExternalReference.1", "name": "", "metadata": {}, "available_range": None, "target_url": f"C:\\Shows\\Film\\{name}.mov"}
            if kind == "pictures":
                ref = {"OTIO_SCHEMA": "ImageSequenceReference.1", "name": "", "metadata": {}, "available_range": span(0, 120), "target_url_base": f"file:///X:/shots/{name}/", "name_prefix": f"{name}_",
                       "name_suffix": ".png", "start_frame": 1001, "frame_step": 1, "rate": 24.0, "frame_zero_padding": 4, "missing_frame_policy": "error"}
            kids.append({"OTIO_SCHEMA": "Clip.1", "name": f"{name}{i}", "metadata": {}, "source_range": span(begin, count), "effects": [fx] if speed != 1 else [], "markers": [], "media_reference": ref})
            for k in range(count):
                j = k if speed >= 0 else count - 1 - k
                want.append(("ab".index(name) + 1, math.floor(begin + j * abs(speed)), speed == int(speed)))
            pos += count
        track = {"OTIO_SCHEMA": "Track.1", "name": "V1", "kind": "Video", "metadata": {}, "source_range": None, "effects": [], "markers": [], "children": kids}
        with open(at(f"{kind}.otio"), "w") as f:
            json.dump({"OTIO_SCHEMA": "Timeline.1", "name": "Fast and slow", "global_start_time": rate(86400), "metadata": {},
                       "tracks": {"OTIO_SCHEMA": "Stack.1", "name": "", "metadata": {}, "source_range": None, "effects": [], "markers": [], "children": [track]}}, f)
        r = tool("edit_import", path=f"{kind}.otio", scene=kind, media_folder="media" if kind == "movie" else "shots")
        assert r["start_timecode"] == "01:00:00:00" and r["built"]["frames_different"] == 0 and "missing" not in r, r
        near(want, film(f"{kind}_1", 1, pos), kind)
        for ext in ("otio", "edl"):
            r = tool("edit_export", output=f"out/{kind}.{ext}", scene=kind)
            assert r["read_back"]["frames_different"] == 0, r
            tool("edit_import", path=f"out/{kind}.{ext}", scene=f"{kind} {ext}")
            near(want, film(f"{kind}_{ext}", 1, pos), kind)
        _doc, tracks = read_otio(at(f"out/{kind}.otio"), 24)
        assert [tracks[0][f][1] for f in range(pos)] == [w[1] for w in want]


def near(want, frames, kind):
    seen = show(frames)
    off = [(f, w, s) for f, (w, s) in enumerate(zip(want, seen)) if s != w[:2]]
    # At a fractional speed the wanted time falls between two frames. Blender 5.3 shows either one, depending on which it
    # drew before: the same edit drawn backwards gives other pictures. Whole speeds are exact.
    assert all(not w[2] and s and s[0] == w[0] and abs(s[1] - w[1]) == 1 for _f, w, s in off), (kind, len(off), off[:10])
    print(f"    {len(want) - len(off)} of {len(want)} frames at 10 speeds show the exact frame the file asks for, {len(off)} its neighbor")


def eased(before, after):
    """The same film, but for the opening fade: Blender eases it, and an EDL can only say how long it is."""
    same_film(before[6:], after[6:])
    same_film(before[:6], after[:6], 45)


def edl():
    movies()
    coded = stamp("b", "10:00:00:00")
    cut("Cut", extras=False)
    before = film("before", 1, 169)
    r = tool("edit_export", output="out/cut.edl")
    assert r["files"] == ["out/cut.edl"] and r["read_back"]["frames_different"] == 0, r
    rows = read_edl(at("out/cut.edl"), 24)
    hour = 86400
    assert [(x["reel"], x["how"], x["long"], x["t"]) for x in rows[:4]] == [
        ("BL", "C", 0, [0, 0, hour, hour]), ("A", "D", 6, [10, 40, hour, hour + 30]),
        ("A", "C", 0, [40, 40, hour + 30, hour + 30]), ("B", "D", 10, [864030 if coded else 30, 864070 if coded else 70, hour + 30, hour + 70])], rows[:4]
    assert "FROM CLIP NAME: a.mov" in rows[3]["notes"] and "TO CLIP NAME: b.mov" in rows[3]["notes"], rows[3]
    assert next(x for x in rows if x.get("speed"))["speed"] == -24
    r = tool("edit_import", path="out/cut.edl", scene="Back")
    assert r["built"]["frames_different"] == 0 and "missing" not in r, r
    after = film("after", 1, 169)
    eased(before, after)
    # The official reader sees the same cut. (It refuses any EDL that opens with a fade from black, so this one does not.)
    cut("Plain", extras=False, fade=0)
    tool("edit_export", output="out/plain.edl")
    lib = official("edl", at("out/plain.edl"))
    if lib:
        clips = [x for x in lib if x[0] == "Video" and len(x) > 4]
        assert [x[1:5] for x in clips[:3]] == [["a.mov", 0, 30, 10], ["b.mov", 30, 40, 864030 if coded else 30], ["c_[1001-1100].png", 84, 25, 5]], lib
    # Two picture tracks make two files, which come back together.
    tool("scene_use", name="Cut")
    tool("strip_add", kind="movie", path="media/b.mov", name="Top", start=30, channel=3, with_sound=False)
    tool("strip_edit", name="Top", trim=[60, 75])
    tool("strip_add", kind="text", text="Hello", name="Title", start=120, length=20, channel=4)
    both = tool("edit_export", output="out/two.edl")
    assert both["files"] == ["out/two.edl", "out/two_V2.edl"] and [x["strip"] for x in both["left_out"]] == ["Title"], both
    tool("strip_edit", name="Title", mute=True)
    before = film("two", 1, 169)
    r = tool("edit_import", path="out/two.edl", scene="Two")
    assert len(r["files"]) == 2 and [t["kind"] for t in r["tracks"]] == ["video", "video", "audio"], r
    eased(before, film("two_back", 1, 169))
    tool("scene_use", name="Cut")
    tool("strip_edit", name="Top", remove=True)
    tool("edit_export", output="out/two.edl")
    assert not os.path.exists(at("out/two_V2.edl")), "a stale second track would come back on import"


def animatic():
    """Groups, wipes, crossfaded storyboards and a sound mix."""
    movies()
    tool("scene_use", name="Grouped", create=True)
    tool("set_props", target="scene/render", props={"resolution_x": W, "resolution_y": H})
    tool("set_props", target="scene/view_settings", props={"view_transform": "Standard"})
    tool("strip_add", kind="movie", path="media/a.mov", name="A", start=1, channel=1, with_sound=False)
    tool("strip_edit", name="A", trim=[21, 61])
    tool("strip_add", kind="movie", path="media/b.mov", name="B", start=31, channel=2, with_sound=False)
    tool("strip_edit", name="B", trim=[49, 91])
    tool("transition", **{"from": "A", "to": "B"}, kind="wipe", length=12, name="Wipe")
    tool("strip_add", kind="meta", inputs=["A", "B", "Wipe"], name="Group", channel=1)
    tool("strip_edit", name="Group", trim=[26, 81])
    tool("strip_add", kind="sound", path="media/tone.wav", name="Left", start=26, channel=4)
    tool("strip_edit", name="Left", trim=[26, 70], volume=0.25, pan=-0.5)
    tool("strip_add", kind="movie", path="media/c.mov", name="Off", start=26, channel=6, with_sound=False)
    tool("strip_edit", name="Off", mute=True)
    before = film("before", 26, 80)
    tool("set_timeline", frame_start=26, frame_end=80)
    r = tool("edit_export", output="group.otio")
    assert r["read_back"]["frames_different"] == 0 and r["left_out"] == [{"strip": "Off", "why": "muted"}], r
    r = tool("edit_import", path="group.otio", scene="Back", start=26)
    after = film("after", 26, 80)
    same_film(before, after)
    split = [f for f, x in enumerate(after) if x[2][:60] != x[-3][:60] and apart(x[2:3], x[-3:-2]) > 200]
    assert len(split) >= 8 and split[0] >= 23 and split[-1] < 35, split  # two shots in one picture, during the wipe only
    assert "wipe" in [s["type"] for s in tool("vse_info")["strips"]]
    mix = tool("describe", target="scene/sequence_editor/strips/Left", props=["volume", "pan"])["props"]
    assert abs(mix["volume"]["value"] - 0.25) < 1e-4 and abs(mix["pan"]["value"] + 0.5) < 1e-4, mix
    # A storyboard with crossfades: every shot is a 3D scene, all on overlapping channels.
    tool("scene_use", name="Scene")
    tool("add_primitive", kind="cube", name="Box", size=2)
    tool("set_props", target="scene/render", props={"resolution_x": W, "resolution_y": H})
    tool("set_props", target="scene/cycles", props={"samples": 2})
    tool("storyboard", shots=[{"name": n, "length": 20, "location": [6 * i - 6, -12, 3], "target": [0, 0, 0], "caption": n} for i, n in enumerate(("One", "Two", "Three"))],
         animatic="Animatic", crossfade=6)
    tool("scene_use", name="Animatic")
    tool("set_props", target="scene/render", props={"resolution_x": W, "resolution_y": H})
    r = tool("edit_export", output="boards.otio", render_scenes=True, handles=6, engine="cycles")
    assert len(r["rendered"]) == 3 and r["read_back"]["frames_different"] == 0, r
    assert r["tracks"][0]["clips"] == 3 and r["tracks"][0]["transitions"] == 2, r
    lib = official("otio", at("boards.otio"))
    if lib:
        assert [x[1] for x in lib if x[0] == "Video"][:5] == ["One", "SMPTE_Dissolve", "Two", "SMPTE_Dissolve", "Three"], lib
    r = tool("edit_import", path="boards.otio", scene="Boards")
    assert "missing" not in r and r["built"]["frames_different"] == 0, r


def foreign():
    """Files as other programs write them, made by hand from their documented layouts. None was made by the programs themselves."""
    movies()
    coded = stamp("b", "10:00:00:00")
    ten = "10:00:0" if coded else "00:00:0"
    with open(at("client.edl"), "w", newline="\r\n") as f:
        f.write(f"""TITLE:   REEL_1_v03
FCM: NON-DROP FRAME

001  AX       V     C        00:00:00:12 00:00:01:12 01:00:00:00 01:00:01:00
* FROM CLIP NAME:  a.mov
* LOC: 01:00:00:12 RED     CHECK FOCUS
002  AX       AA/V  C        {ten}1:00 {ten}2:00 01:00:01:00 01:00:02:00
* FROM CLIP NAME:  b.mov
003  AX       V     C        {ten}2:00 {ten}2:00 01:00:02:00 01:00:02:00
003  AX       V     D    012 00:00:03:00 00:00:04:00 01:00:02:00 01:00:03:00
EFFECT NAME: CROSS DISSOLVE
* FROM CLIP NAME:  b.mov
* TO CLIP NAME:  a.mov
004  BL       V     C        00:00:00:00 00:00:00:12 01:00:03:00 01:00:03:12
005  GONE_01  V     C        04:00:00:00 04:00:00:12 01:00:03:12 01:00:04:00
* FROM CLIP NAME:  gone_01.mxf
""")
    i = tool("edit_info", path="client.edl", fps=24)
    assert i["title"] == "REEL_1_v03" and i["frames"] == 96 and [m["media"] for m in i["missing"]] == ["gone_01.mxf"], i
    assert i["markers"] == [{"frame": 12, "name": "CHECK FOCUS"}] and len(i["transitions"]) == 1 and i["transitions"][0]["frames"] == [48, 59], i
    assert "missing" in tool("edit_import", ok=False, path="client.edl", allow_missing=False)
    r = tool("edit_import", path="client.edl", scene="Client")
    assert [t["kind"] for t in r["tracks"]] == ["video", "audio", "audio"], r
    seen = show(film("client", 1, 96))
    assert seen[:24] == [(1, 12 + k) for k in range(24)] and seen[24:48] == [(2, 24 + k) for k in range(24)] and seen[60:72] == [(1, 84 + k) for k in range(12)], seen
    # The missing clip keeps its place and its address, and goes back out unchanged.
    tool("edit_export", output="again.edl")
    last = read_edl(at("again.edl"), 24)
    gone = next(x for x in last if x["reel"].startswith("GONE"))
    assert gone["t"] == [345600, 345612, 86400 + 84, 86400 + 96], gone
    # A Resolve-style OTIO: Clip.2, media timecode, plain paths, zoom, opacity, and a nested sequence.
    rate = lambda v: {"OTIO_SCHEMA": "RationalTime.1", "rate": 24.0, "value": v}  # noqa: E731
    span = lambda a, b: {"OTIO_SCHEMA": "TimeRange.1", "start_time": rate(a), "duration": rate(b)}  # noqa: E731
    base = 864000 if coded else 0

    def shot(name, zero, begin, count, effects=()):
        return {"OTIO_SCHEMA": "Clip.2", "name": f"{name}.mov", "metadata": {}, "source_range": span(zero + begin, count), "effects": list(effects), "markers": [], "enabled": True,
                "media_references": {"DEFAULT_MEDIA": {"OTIO_SCHEMA": "ExternalReference.1", "name": f"{name}.mov", "metadata": {}, "available_range": span(zero, 120),
                                                       "available_image_bounds": None, "target_url": f"/Volumes/Show/cam/{name}.mov"}}, "active_media_reference_key": "DEFAULT_MEDIA"}
    fx = lambda title, **v: {"OTIO_SCHEMA": "Effect.1", "name": "", "effect_name": "Resolve Effect", "metadata": {"Resolve_OTIO": {"Effect Name": title, "Enabled": True, "Name": title,  # noqa: E731
         "Parameters": [{"Parameter ID": k, "Parameter Value": x, "Variant Type": "Double", "Key Frames": {}} for k, x in v.items()]}}}
    track = lambda kids: {"OTIO_SCHEMA": "Track.1", "name": "Video 1", "kind": "Video", "metadata": {}, "source_range": None, "effects": [], "markers": [], "enabled": True, "children": kids}  # noqa: E731
    stack = lambda kids, cut=None: {"OTIO_SCHEMA": "Stack.1", "name": "Nest", "metadata": {}, "source_range": cut, "effects": [], "markers": [], "enabled": True, "children": kids}  # noqa: E731
    nest = stack([track([shot("a", 0, 0, 30), shot("b", base, 50, 30)])], span(20, 30))
    looks = [fx("Transform", transformationZoomX=0.5, transformationZoomY=0.5, transformationPan=0.25), fx("Composite", opacity=40.0)]
    doc = {"OTIO_SCHEMA": "Timeline.1", "name": "Resolve cut", "global_start_time": rate(86400), "metadata": {},
           "tracks": stack([track([shot("b", base, 12, 24), nest, shot("a", 0, 70, 10, looks)])])}
    json.dump(doc, open(at("resolve.otio"), "w"))
    r = tool("edit_import", path="resolve.otio", scene="Resolve cut")
    assert r["built"]["frames_different"] == 0 and r["frames"] == [1, 64], r
    seen = show(film("resolve", 1, 54))
    want = [(2, 12 + k) for k in range(24)] + [(1, 20 + k) for k in range(10)] + [(2, 50 + k) for k in range(20)]
    assert seen == want, [(f, a, b) for f, (a, b) in enumerate(zip(seen, want)) if a != b][:8]
    got = tool("describe", target="scene/sequence_editor/strips/a.mov", props=["blend_alpha"])["props"]["blend_alpha"]["value"]
    assert abs(got - 0.4) < 1e-6, got
    got = tool("describe", target="scene/sequence_editor/strips/a.mov/transform", props=["scale_x", "offset_x"])["props"]
    assert abs(got["scale_x"]["value"] - 0.5) < 1e-6 and abs(got["offset_x"]["value"] - 0.25 * W) < 1e-4, got


def ntsc():
    """29.97 with drop-frame timecode, and media of another rate."""
    movies(rate=30, base=1.001, counts=(("a", 120), ("b", 100)))
    tool("scene_use", name="Cut", create=True)
    tool("set_props", target="scene/render", props={"fps": 30, "fps_base": 1.001, "resolution_x": W, "resolution_y": H})
    tool("set_props", target="scene/view_settings", props={"view_transform": "Standard"})
    tool("strip_add", kind="movie", path="media/a.mov", name="A", start=1, channel=1, with_sound=False)
    tool("strip_add", kind="movie", path="media/b.mov", name="B", start=121, channel=1, with_sound=False)
    before = film("before", 1, 220)
    r = tool("edit_export", output="cut.edl", start_timecode="00:59:58;00")
    assert r["fps"] == 29.97 and r["read_back"]["frames_different"] == 0, r
    rows = [x.split() for x in open(at("cut.edl")) if x[:3].isdigit()]
    # 120 frames after 00:59:58;00 is 01:00:02;00: no numbers are dropped at a full ten minutes.
    assert rows[0][-2:] == ["00:59:58;00", "01:00:02;00"] and "FCM: DROP FRAME" in open(at("cut.edl")).read(), rows
    tool("edit_export", output="minute.edl", start_timecode="01:00:58;00")
    rows = [x.split() for x in open(at("minute.edl")) if x[:3].isdigit()]
    assert rows[0][-1] == "01:01:02;02", rows  # one minute in, ;00 and ;01 are skipped
    assert "drop-frame" in tool("edit_info", ok=False, path="cut.edl", fps=24)
    r = tool("edit_import", path="minute.edl", scene="Back", fps=29.97)
    assert r["fps"] == 29.97, r
    same_film(before, film("after", 1, 220))
    r = tool("edit_export", output="cut.otio", scene="Cut")
    assert r["read_back"]["frames_different"] == 0, r
    tool("edit_import", path="cut.otio", scene="Back2")
    same_film(before, film("after2", 1, 220))
    # The same 29.97 media in a 24 fps edit, where Blender shows it frame for frame: 80.08% in any other editor.
    tool("scene_use", name="Mixed", create=True)
    tool("set_props", target="scene/render", props={"fps": 24, "fps_base": 1.0})
    tool("set_props", target="scene/view_settings", props={"view_transform": "Standard"})
    tool("strip_add", kind="movie", path="media/a.mov", name="M", start=1, channel=1, with_sound=False)
    r = tool("edit_export", output="mixed.otio")
    assert r["read_back"]["frames_different"] == 0, r
    doc, tracks = read_otio(at("mixed.otio"), 24)
    warp = doc["tracks"]["children"][0]["children"][0]["effects"][-1]["time_scalar"]
    assert abs(warp - 24 / (30000 / 1001)) < 1e-9 and [tracks[0][f][1] for f in range(120)] == list(range(120)), warp
    before = film("mixed", 1, 120)
    r = tool("edit_import", path="mixed.otio", scene="Mixed back")
    same_film(before, film("mixed_back", 1, 120))


def scenes():
    """3D scenes in the edit are rendered, so another program can open them."""
    tool("add_primitive", kind="cube", name="Mover", size=2)  # beside the Cube of a new Blender file
    tool("keyframe", name="Mover", frame=1, location=[-3, 0, 0])
    tool("keyframe", name="Mover", frame=60, location=[3, 0, 0])
    tool("set_camera", location=[0, -12, 3], target=[0, 0, 0])
    tool("set_timeline", frame_start=1, frame_end=60)
    tool("set_props", target="scene/render", props={"resolution_x": W, "resolution_y": H, "engine": "CYCLES"})
    tool("set_props", target="scene/cycles", props={"samples": 4})
    tool("scene_use", name="Cut", create=True)
    tool("set_props", target="scene/view_settings", props={"view_transform": "Standard"})
    tool("strip_add", kind="scene", scene="Scene", name="CG shot", start=1, channel=1)
    tool("strip_edit", name="CG shot", trim=[21, 41])
    tool("strip_edit", name="CG shot", start=1)
    r = tool("edit_export", output="cut.otio")
    assert "render_scenes" in r["notes"][0] and r["read_back"]["frames_different"] == 0, r
    r = tool("edit_export", output="cut.otio", render_scenes=True, handles=5, engine="cycles")
    assert r["rendered"] == ["cut_media/CG_shot.mov"] and r["read_back"]["frames_different"] == 0, r
    clip = json.load(open(at("cut.otio")))["tracks"]["children"][0]["children"][0]
    ref = clip["media_references"]["DEFAULT_MEDIA"]
    assert ref["available_range"]["duration"]["value"] == 30 and clip["source_range"]["start_time"]["value"] == 5, clip["source_range"]
    tool("render_animation", frames="live/f_", format="png", start=1, end=20, width=W, height=H, engine="cycles")
    live = [pixels(at(f"live/f_{f:04d}.png")) for f in range(1, 21)]
    tool("edit_import", path="cut.otio", scene="Back")
    # ProRes changes pixels a little, so ask which live picture each one is closest to.
    far = lambda a, b: sum(abs(x - y) for r, s in zip(a, b) for x, y in zip(r, s)) / (W * H)  # noqa: E731
    back = film("back", 1, 20)
    assert [min(range(20), key=lambda i: far(live[i], b)) for b in back] == list(range(20)) and max(map(far, live, back)) < 2, [far(a, b) for a, b in zip(live, back)]
    assert apart(live[0], live[4]) > 60, "the test needs a moving picture"
    r = tool("edit_export", output="cut.edl", scene="Cut")
    assert r["reused_renders"] == ["cut_media/CG_shot.mov"], r


def refuse():
    movies(counts=(("a", 60),))
    os.makedirs(os.path.join(top, "outside"), exist_ok=True)
    shutil.copy(at("media/a.mov"), os.path.join(top, "outside", "secret.mov"))
    os.symlink(os.path.join(top, "outside", "secret.mov"), at("media/link.mov"))
    rate = lambda v: {"OTIO_SCHEMA": "RationalTime.1", "rate": 24.0, "value": v}  # noqa: E731
    for name, url in (("abs", os.path.join(top, "outside", "secret.mov")), ("up", "../outside/secret.mov"), ("link", "media/link.mov"), ("url", "file://" + os.path.join(top, "outside", "secret.mov")),
                      ("web", "https://example.com/secret.mov")):
        json.dump({"OTIO_SCHEMA": "Timeline.1", "name": name, "tracks": {"OTIO_SCHEMA": "Stack.1", "children": [{"OTIO_SCHEMA": "Track.1", "kind": "Video", "children": [
            {"OTIO_SCHEMA": "Clip.1", "name": "x", "source_range": {"start_time": rate(0), "duration": rate(10)}, "media_reference": {"OTIO_SCHEMA": "ExternalReference.1", "target_url": url}}]}]}}, open(at(f"{name}.otio"), "w"))
        r = tool("edit_import", path=f"{name}.otio", scene=name)
        assert [m["why"] for m in r["missing"]] == ["not found in the workspace"], (name, r)
        assert {s["type"] for s in tool("vse_info")["strips"]} == {"color"}, name
    for name, text in (("broken", "{"), ("notime", '{"OTIO_SCHEMA":"Clip.1"}'), ("hole", '{"OTIO_SCHEMA":"Timeline.1"}'), ("nan", '{"OTIO_SCHEMA":"Timeline.1","tracks":{"children":[{"OTIO_SCHEMA":"Track.1","kind":"Video","children":[{"OTIO_SCHEMA":"Clip.1","source_range":{"start_time":{"value":NaN,"rate":24},"duration":{"value":1,"rate":24}}}]}]}}')):
        open(at(f"{name}.otio"), "w").write(text)
        assert "OTIO" in tool("edit_info", ok=False, path=f"{name}.otio") or name == "nan"
    open(at("letter.edl"), "w").write("Dear editor,\nplease find the cut attached.\n")
    assert "no events" in tool("edit_import", ok=False, path="letter.edl")
    os.makedirs(at("copy"), exist_ok=True)
    shutil.copy(at("media/a.mov"), at("copy/a.mov"))
    open(at("twice.edl"), "w").write("TITLE: T\n001  AX V C 00:00:00:00 00:00:01:00 01:00:00:00 01:00:01:00\n* FROM CLIP NAME: a.mov\n")
    r = tool("edit_import", path="twice.edl", scene="T1")
    assert "2 files have this name" in r["missing"][0]["why"], r  # it does not guess
    assert "missing" not in tool("edit_import", path="twice.edl", scene="T2", media_folder="copy")
    assert "exists" in tool("edit_import", ok=False, path="twice.edl", scene="T2")
    # What cannot leave is named, not dropped in silence.
    tool("strip_add", kind="adjustment", name="Grade", start=1, length=20, channel=3)
    tool("strip_add", kind="glow", name="Glow", inputs=[tool("vse_info")["strips"][0]["name"]], channel=4)
    r = tool("edit_export", output="odd.otio")
    assert {x["strip"] for x in r["left_out"]} == {"Grade", "Glow"}, r
    r = tool("edit_export", output="d.otio", links="path", media_root="D:/show")
    text = open(at("d.otio")).read()
    assert '"D:/show/copy/a.mov"' in text and ws not in text, text[-1500:]
    tool("edit_export", output="rel/e.otio", links="relative")
    assert '"../copy/a.mov"' in open(at("rel/e.otio")).read()
    assert "timecode" in tool("edit_export", ok=False, output="f.edl", start_timecode="01:00:00:30")
    assert "29.97" in tool("edit_export", ok=False, output="f.edl", drop_frame=True)
    tool("scene_use", name="Empty", create=True)
    assert "no strips" in tool("edit_export", ok=False, output="g.otio")


def subtitles():
    tool("scene_use", name="Subs", create=True)
    tool("set_props", target="scene/render", props={"fps": 24, "fps_base": 1.001, "resolution_x": 320, "resolution_y": 180})  # 23.976
    tool("set_props", target="scene/view_settings", props={"view_transform": "Standard"})
    tool("strip_add", kind="color", color=[0, 0, 0], name="Black", start=1, length=2000, channel=1)
    open(at("in.srt"), "wb").write("\ufeff1\r\n00:00:01,000 --> 00:00:03,500\r\nGood morning, 東京.\r\nÇa va?\r\n\r\n2\r\n00:00:03,500 --> 00:00:05,000\r\n<i>Whispered</i>\r\n\r\n"
                                   "3\r\n00:00:04,000 --> 00:00:06,000\r\n{\\an8}Sign: <b>EXIT</b> & 1 < 2\r\n\r\n4\r\n00:00:09,000 --> 00:00:08,000\r\nBackwards\r\n".encode())
    r = tool("subtitles_import", path="in.srt")
    assert r["subtitles"] == 3 and r["channels"] == [2, 3] and len(r["not_read"]) == 1 and r["notes"] == ["dropped: styling of part of a subtitle"], r
    strips = [s for s in tool("vse_info")["strips"] if s["type"] == "text"]
    # 1 s at 23.976 is frame 23.976, so 24 frames after frame 1.
    assert [s["frames"] for s in strips] == [[25, 85], [85, 121], [97, 145]], strips
    assert strips[0]["text"] == "Good morning, 東京.\nÇa va?" and strips[2]["text"] == "Sign: EXIT & 1 < 2", strips
    top = tool("describe", target="scene/sequence_editor/strips/in 0003", props=["location", "use_italic"])["props"]
    assert top["location"]["value"][1] > 0.6 and tool("describe", target="scene/sequence_editor/strips/in 0002", props=["use_italic"])["props"]["use_italic"]["value"], top
    # The words are in the picture, at the right time and place.
    tool("render_animation", frames="look/f_", format="png", start=24, end=122, width=320, height=180)
    lit = lambda f, half: max(max(r) for r in pixels(at(f"look/f_{f:04d}.png"))[slice(0, 60) if half == "top" else slice(120, 180)])  # noqa: E731
    assert lit(24, "bottom") < 20 and lit(25, "bottom") > 200 and lit(96, "top") < 20 and lit(97, "top") > 200 and lit(121, "bottom") < 20
    r = tool("subtitles_export", output="out.srt")
    assert r["subtitles"] == 3, r
    text = open(at("out.srt"), encoding="utf-8").read()
    assert text.startswith("1\n00:00:01,001 --> 00:00:03,504\nGood morning, 東京.\nÇa va?\n\n2\n") and "<i>Whispered</i>" in text and "{\\an8}Sign" in text, text
    r = tool("subtitles_export", output="out.vtt", offset_seconds=3600)
    text = open(at("out.vtt"), encoding="utf-8").read()
    assert text.startswith("WEBVTT\n\n1\n01:00:01.001 --> 01:00:03.504\n") and "line:5%\nSign: EXIT &amp; 1 &lt; 2" in text, text
    # Both come back on the same frames with the same words.
    want = [(s["frames"], s["text"]) for s in strips]
    for name, more in (("out.srt", {}), ("out.vtt", {"offset_seconds": -3600})):
        tool("scene_use", name=name, create=True)
        tool("set_props", target="scene/render", props={"fps": 24, "fps_base": 1.001})
        tool("subtitles_import", path=name, start=1, **more)
        assert [(s["frames"], s["text"]) for s in tool("vse_info")["strips"]] == want, name
    # A thousand one-to-ninety-frame subtitles at four rates: no frame moves.
    for fps, base in ((24, 1.001), (25, 1.0), (30, 1.001), (60, 1.0)):
        tool("scene_use", name=f"r{fps}{base}", create=True)
        tool("set_props", target="scene/render", props={"fps": fps, "fps_base": base})
        rate, f, spans, rows = Fraction(fps) / Fraction(str(base)), 0, [], []
        for i in range(250):
            a, b = f + i % 7, f + i % 7 + 1 + i * 37 % 90
            spans.append([a, b])
            f = b
            rows.append(f"{i + 1}\n" + " --> ".join("{:02}:{:02}:{:02},{:03}".format(*(lambda ms: (ms // 3600000, ms // 60000 % 60, ms // 1000 % 60, ms % 1000))(math.floor(x / rate * 1000 + Fraction(1, 2)))) for x in (a, b)) + f"\nline {i + 1}\n")
        open(at("many.srt"), "w").write("\n".join(rows))
        tool("subtitles_import", path="many.srt", start=0)
        tool("subtitles_export", output="many_out.srt", start=0)
        assert open(at("many_out.srt")).read() == open(at("many.srt")).read(), fps
        assert [s["frames"] for s in tool("vse_info")["strips"]] == spans[:200], fps
    tool("scene_use", name="Review", create=True)
    tool("strip_add", kind="text", name="Long", text="This single line of dialogue is far too long to read", start=1, length=12, channel=1)
    r = tool("subtitles_export", output="r.srt")
    assert r["to_review"] == 1 and "52 characters" in r["review"][0]["why"] and "per second" in r["review"][0]["why"], r
    open(at("no.vtt"), "w").write("1\n00:00:01.000 --> 00:00:02.000\nhi\n")
    assert "WEBVTT" in tool("subtitles_import", ok=False, path="no.vtt")
    tool("subtitles_import", ok=False, path="../in.srt")


GROUPS = {"otio": otio, "speeds": speeds, "edl": edl, "animatic": animatic, "foreign": foreign, "ntsc": ntsc, "scenes": scenes, "refuse": refuse, "subtitles": subtitles}
for group in sys.argv[3:] or GROUPS:
    print(f"== {group}")
    start(group)
    GROUPS[group]()
    p.stdin.close()
    p.wait(60)
print("EDITORIAL PASS")
