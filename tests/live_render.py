"""A render is seen while it is made: the picture gets sharper in the open window, which goes on working meanwhile.

    BLENDER_PATH=... python3 tests/live_render.py target/debug/blender-gpu-mcp

The artist's part is a script inside that Blender (desk.py), as in live_hands.py. Needs ImageMagick (`import`), and without a screen Xvfb. Linux only.
"""
# proof: {exe}
import ctypes
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from desk import Desk, screen

shown = screen()
d = Desk(sys.argv[1])
d.start.write_text(d.start.read_text().replace("--enable-event-simulate ", ""))  # with it Blender hears no real key
ws, artist = d.ws, d.artist
T0 = time.time()
SCENE = [{"tool": "add_primitive", "args": {"name": "Floor", "kind": "plane", "size": 20}},
         {"tool": "add_primitive", "args": {"name": "Head", "kind": "monkey", "location": [0, 0, 1.2]}},
         {"tool": "add_light", "args": {"name": "Lamp", "kind": "area", "location": [4, -4, 6], "energy": 800}},
         {"tool": "set_camera", "args": {"location": [5, -6, 3.5], "look_at": [0, 0, 1]}},
         {"tool": "keyframe", "args": {"name": "Head", "frame": 1, "rotation_deg": [0, 0, 0]}},
         {"tool": "keyframe", "args": {"name": "Head", "frame": 8, "rotation_deg": [0, 0, 90]}}]
STILL = {"engine": "cycles", "width": 640, "height": 360, "samples": 160, "denoise": False}
LOOK = """
w = bpy.context.window_manager.windows[0]
a = max(w.screen.areas, key=lambda a: a.width * a.height)
said = dict(kind=a.type, runs=bpy.app.is_job_running('RENDER'), locked=bpy.context.scene.render.use_lock_interface, samples=bpy.context.scene.cycles.samples)
"""


def look():
    """What the artist's window is, and what a camera in front of the screen would see in the middle of it."""
    got = artist(LOOK)
    if got["runs"]:
        shot = subprocess.run(["import", "-window", "root", "-colorspace", "gray", "-depth", "8", "pgm:-"], check=True, capture_output=True).stdout
        _, wide, high, _, px = shot.split(maxsplit=4)
        wide, high = int(wide), int(high)
        px = px[-wide * high:]
        rows = [px[y * wide + wide * 3 // 10:y * wide + wide * 7 // 10] for y in range(high // 4, high // 2, 3)]
        n = sum(map(len, rows))
        got["light"], got["grain"] = sum(map(sum, rows)) / n / 255, sum(abs(a - b) for r in rows for a, b in zip(r, r[1:])) / n
    return got


def press_escape():
    """A real key press: Blender looks for Esc where keys come in, and a simulated event does not pass there."""
    x, xt = ctypes.CDLL("libX11.so.6"), ctypes.CDLL("libXtst.so.6")
    x.XOpenDisplay.restype = ctypes.c_void_p
    x.XKeysymToKeycode.argtypes, xt.XTestFakeKeyEvent.argtypes = [ctypes.c_void_p, ctypes.c_ulong], [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
    x.XCloseDisplay.argtypes = [ctypes.c_void_p]
    on = x.XOpenDisplay(None)
    code = x.XKeysymToKeycode(on, 0xFF1B)
    for down in (1, 0):
        xt.XTestFakeKeyEvent(on, code, down, 0)
    x.XCloseDisplay(on)


def check(what, ok, got=""):
    print(f"{time.time() - T0:4.0f} s " + ("ok   " if ok else "FAIL ") + what + ("" if ok else f": {got}"), flush=True)
    if not ok:
        raise SystemExit(1)


def until(test, most=60):
    """What the artist sees as soon as `test` holds for it."""
    end = time.time() + most
    while True:
        got = look()
        if test(got) or time.time() > end:
            return got
        time.sleep(0.1)


def begin(tool, **args):
    s.send("tools/call", name=tool, arguments=args)


def answer():
    r = s.answer()["result"]
    return not r["isError"], r["content"][0]["text"]


def _pixels(png):
    """The compressed picture without the notes beside it, which hold the date."""
    out, at = [], 8
    while at < len(png):
        size = int.from_bytes(png[at:at + 4], "big")
        if png[at + 4:at + 8] in (b"IHDR", b"IDAT"):
            out.append(png[at + 8:at + 8 + size])
        at += size + 12
    return b"".join(out)


def pictures(folder):
    return sorted(p.name for p in (ws / folder).glob("*.png"))


try:
    s = d.server()
    s.do("batch", steps=SCENE)
    before = look()
    begin("render", output="seen.png", **STILL)
    early = until(lambda g: g["runs"] and g.get("light", 0) > 0.2)
    time.sleep(3)
    late = look()
    check("the picture is on the screen while it is made", early["runs"] and early["light"] > 0.2 and before["kind"] == "VIEW_3D", (before, early))
    check("and it gets sharper", late["runs"] and late["grain"] < 0.8 * early["grain"], (early, late))
    check("the scene can't be changed by hand meanwhile", late["locked"], late)
    ok, t = answer()
    after = look()
    check("the answer comes when it is finished", ok and json.loads(t.split("\n")[-1])["samples"] == 160 and not after["runs"], t)
    check("the finished picture stays for a moment", after["kind"] == "IMAGE_EDITOR", after)
    check("the scene has its own settings again", (after["locked"], after["samples"]) == (before["locked"], before["samples"]), (before, after))
    check("and comes back by itself", until(lambda g: g["kind"] == "VIEW_3D", 15)["kind"] == "VIEW_3D")

    # A sequence, stopped by hand in the third picture.
    seq = {"start": 1, "end": 8, "engine": "cycles", "width": 480, "height": 270, "samples": 60}
    begin("render_animation", frames="film/f_", **seq)
    until(lambda g: len(pictures("film")) >= 2 and g["runs"])
    press_escape()
    ok, t = answer()
    check("Esc stops a render, and the assistant is told", not ok and "stopped in Blender" in t and "Ask the artist" in t, t)
    kept = pictures("film")
    check("the finished pictures are kept", 2 <= len(kept) < 8, kept)
    s.do("transform", name="Lamp", location=[3, -4, 6])
    got = look()
    check("the work goes on in the scene", got["kind"] == "VIEW_3D" and not got["locked"], got)

    # Blender ends in the middle of a sequence: the same call goes on with the pictures that are missing.
    begin("render_animation", frames="long/f_", **seq)
    until(lambda g: len(pictures("long")) >= 2 and g["runs"])
    for pid in d.pids():
        os.kill(pid, signal.SIGKILL)
    ok, t = answer()
    kept = pictures("long")
    check("a Blender that ends in the middle is noticed", not ok and 2 <= len(kept) < 8, (t, kept))
    got = json.loads(s.do("render_animation", frames="long/f_", **seq).split("\n")[-1])
    check("the same call makes only the missing pictures", got.get("kept") == len(kept) and len(pictures("long")) == 8, got)

    # The same again, but the artist changes the light before the call is repeated.
    small = {**seq, "end": 5, "width": 240, "height": 136}
    begin("render_animation", frames="lit/f_", **small)
    until(lambda g: len(pictures("lit")) >= 2 and g["runs"])
    for pid in d.pids():
        os.kill(pid, signal.SIGKILL)
    answer()
    s.do("list_objects")
    artist("bpy.data.lights['Lamp'].energy = 200\nsaid = 1")
    got = json.loads(s.do("render_animation", frames="lit/f_", **small).split("\n")[-1])
    check("no older picture is taken over after a change by hand", not got.get("kept") and len(pictures("lit")) == 5, got)

    # The assistant leaves in the middle: the window finishes the picture and is free again.
    begin("render_animation", frames="left/f_", **seq)
    until(lambda g: len(pictures("left")) >= 1 and g["runs"])
    s.p.kill()
    s.p.wait()
    got = until(lambda g: not g["runs"] and g["kind"] == "VIEW_3D", 60)
    check("when the assistant leaves, the render ends after the current picture and the scene comes back",
          got["kind"] == "VIEW_3D" and not got["locked"] and len(pictures("left")) < 8, (got, pictures("left")))
    s = d.server()
    check("the next session goes on in the same window", s.place("Head") == [0, 0, 1.2] and len(d.pids()) == 1)
    begin("render_animation", video="film.mp4", **seq)
    got = until(lambda g: g["runs"] and g.get("light", 0) > 0.2)
    ok, t = answer()
    check("a video is seen while it is made", got["runs"] and got["light"] > 0.2 and ok and (ws / "film.mp4").stat().st_size > 1000, (got, t))
    s.quit()

    # The same picture without a window.
    seen, first = (ws / "seen.png").read_bytes(), d
    d = Desk(sys.argv[1])
    first.close()
    s = d.server("--headless")
    s.do("batch", steps=SCENE)
    s.do("render", output="unseen.png", **STILL)
    s.quit()
    check("the file is the same as without a window", _pixels(seen) == _pixels((d.ws / "unseen.png").read_bytes()))
finally:
    d.close()
    if shown:
        shown.terminate()
