"""A render is seen while it is made: the picture gets sharper in the open window, which goes on working meanwhile.

    BLENDER_PATH=... python3 tests/live_render.py target/debug/blender-gpu-mcp

The artist's part is a script inside that Blender (desk.py), as in live_hands.py. Needs ImageMagick (`import`), and without a screen Xvfb. Linux only.
"""
# proof: {exe}
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from desk import BLENDER, Desk, press, screen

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
SETTINGS = """
c = bpy.context.scene
r = c.render
said = [r.resolution_x, r.resolution_y, r.engine, r.filepath, r.use_lock_interface, c.cycles.samples, c.frame_start, c.frame_end, bpy.context.preferences.view.render_display_type, len(bpy.data.scenes)]
"""
TAGGED = "w = next(w for w in bpy.context.window_manager.windows if w.screen.get('bgmcp_live_view'))\n"
WATCH = "import sys\nwatch = sys.modules['gpu_mcp_bridge.watch']\n"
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
    press(0xFF1B)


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
    draws = "import sys\nsaid = [sys.modules['gpu_mcp_bridge.watch']._v.draws, sys.modules['gpu_mcp_bridge.watch']._v.through]"
    s.do("set_camera", location=[5, -6, 3.5], look_at=[0, 0, 1])
    time.sleep(8)
    was = artist(draws)
    time.sleep(5)
    now = artist(draws)
    check("a window that looks through the camera rests when nothing happens", now[1] and now[0] - was[0] < 15, (was, now))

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

    # Blender ends in the middle of a sequence. Nothing shows whether the artist changes something before the call comes again, so nothing is taken over.
    begin("render_animation", frames="long/f_", **seq)
    until(lambda g: len(pictures("long")) >= 2 and g["runs"])
    for pid in d.pids():
        os.kill(pid, signal.SIGKILL)
    ok, t = answer()
    kept = pictures("long")
    check("a Blender that ends in the middle is noticed", not ok and 2 <= len(kept) < 8, (t, kept))
    before = {p: (ws / "long" / p).stat().st_mtime_ns for p in kept}
    s.do("list_objects")
    artist("bpy.data.objects['Head'].hide_render = True\nsaid = 1")
    t = s.do("render_animation", frames="long/f_", **seq)
    got = json.loads(t.split("\n")[-1])
    check("after a crash and a change by hand no older picture is taken over", got["written"] == len(pictures("long")) == 8 and "kept" not in got and all((ws / "long" / p).stat().st_mtime_ns > was for p, was in before.items()), (t, got))
    artist("bpy.data.objects['Head'].hide_render = False\nsaid = 1")
    small = {**seq, "end": 5, "width": 240, "height": 136}

    # Quick pictures: an Esc between two of them counts as well.
    quick = {"start": 1, "end": 80, "engine": "workbench", "width": 320, "height": 180}
    kept = []
    for i in range(5):
        begin("render_animation", frames=f"quick{i}/f_", **quick)
        while s.grows(lambda: len(pictures(f"quick{i}")), 2):
            time.sleep(0.01)
        time.sleep(0.13 * i)
        press_escape()
        ok, t = answer()
        kept.append((ok, len(pictures(f"quick{i}"))))
    check("one Esc is enough, also when pictures follow each other fast", all(not ok and 2 <= n < 80 for ok, n in kept), kept)

    # Whatever happens to the window, the render goes on, is answered and leaves the artist's settings.
    mine = artist(SETTINGS)
    tiny = {**small, "end": 6, "samples": 20}
    for n, (what, code) in enumerate((
            ("the live view is turned into another editor", TAGGED + "max(w.screen.areas, key=lambda a: a.width * a.height).type = 'VIEW_3D'"),
            ("showing it fails", "import sys\nF = sys.modules['gpu_mcp_bridge.darkroom'].Film\nF.was, F.next = F.next, None"),
            ("the window with the live view is closed", TAGGED + "with bpy.context.temp_override(window=w):\n    bpy.ops.wm.window_close()"))):
        if "closed" in what:
            artist("import sys\nF = sys.modules['gpu_mcp_bridge.darkroom'].Film\nF.next = F.was\n" + WATCH + "watch.close()\nwatch.open_view()  # in a window of its own, as from the add-on's button")
            time.sleep(1)
        begin("render_animation", frames=f"lost{n}/f_", **tiny)
        got = until(lambda g: len(pictures(f"lost{n}")) >= 2 and g["runs"])
        assert got["runs"] and 2 <= len(pictures(f"lost{n}")) < 6, f"no render to disturb: {got}"
        artist(code)
        ok, t = answer()
        now = artist(SETTINGS)
        check(f"a sequence is finished and the scene keeps its settings when {what}", ok and len(pictures(f"lost{n}")) == 6 and now == mine and s.place("Head") == [0, 0, 1.2], (t, mine, now))

    artist(WATCH + "watch.close()\nwatch.open_view()")
    time.sleep(1)
    again = artist(TAGGED + "with bpy.context.temp_override(window=w):\n    bpy.ops.wm.window_close()\n" + WATCH + "watch.open_view(own=True)\nsaid = watch._v.own")  # as the server opens it
    check("the view can be opened again at once after its window was closed", again)
    time.sleep(1)
    s.do("render", output="shown.png", engine="cycles", width=64, height=64, samples=4)
    seen = look()["kind"]
    s.do("save_blend", output="shown.blend")
    out = subprocess.run([BLENDER, "-b", str(ws / "shown.blend"), "--python-expr", "import bpy\nprint('AREAS', len(bpy.context.window_manager.windows[0].screen.areas), bpy.context.window_manager.windows[0].screen.name)"], capture_output=True, text=True).stdout
    check("a file saved while the finished picture is shown opens with Blender's usual layout", seen == "IMAGE_EDITOR" and "AREAS 4 Layout\n" in out, (seen, out[-300:]))

    s.do("render_animation", frames="row/f_", **{**seq, "end": 4})
    row = artist(WATCH + "said = len(watch._v.film.strip)")
    check("the row of finished pictures holds the last one too", row == 4, row)

    # A picture that can't be written: Blender ends the render as it does at an Esc.
    begin("render_animation", frames="full/f_", **seq)
    until(lambda g: len(pictures("full")) >= 2 and g["runs"])
    for g in ws.rglob("*"):
        if g.is_dir() and g.name.startswith(".bgmcp-render-"):
            for i in range(len(pictures("full")) + 1, 9):
                (g / f"f_{i:04}.png").mkdir(exist_ok=True)
    ok, t = answer()
    check("a picture that can't be written is not taken for an Esc", not ok and "could not be written" in t and "Esc" not in t, t)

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
    begin("render_animation", video="long.mp4", **{**seq, "end": 200})
    until(lambda g: g["runs"] and g.get("light", 0) > 0.2)
    s.p.kill()
    s.p.wait()
    gone = time.time()
    got = until(lambda g: not g["runs"] and g["kind"] == "VIEW_3D", 60)
    check("a video ends at once when the assistant leaves, and no half of it stays", got["kind"] == "VIEW_3D" and time.time() - gone < 15 and not (ws / "long.mp4").exists() and artist(SETTINGS) == mine, (got, time.time() - gone))

    # Not shown, and without a window.
    seen, first = (ws / "seen.png").read_bytes(), d
    d = Desk(sys.argv[1])
    first.close()
    d.env["BGMCP_SHOW_RENDERS"] = "0"
    s = d.server()
    s.do("batch", steps=SCENE)
    s.do("render", output="plain.png", **{**STILL, "samples": 8})
    check("showing renders can be turned off", d.artist(LOOK)["kind"] == "VIEW_3D")
    s.quit()
    d.close()
    d = Desk(sys.argv[1])
    s = d.server("--headless")
    s.do("batch", steps=SCENE)
    s.do("render", output="unseen.png", **STILL)
    s.quit()
    check("the file is the same as without a window", _pixels(seen) == _pixels((d.ws / "unseen.png").read_bytes()))
finally:
    d.close()
    if shown:
        shown.terminate()
