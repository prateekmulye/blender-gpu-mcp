#!/usr/bin/env python3
"""What a render in the open window must never do: take the wrong scene, let an edit in between two pictures, leave half
a picture, or promise something that is not on the disk.

    BLENDER_PATH=... python3 tests/live_render_safe.py target/release/blender-gpu-mcp

For Linux, on a screen of its own, with libXtst for the keys. Standard library only.
"""
# proof: {exe}
import hashlib
import json
import resource
import sys
import time

from desk import Desk, Moving, old_esc, press, screen

ESC, DELETE, SHIFT = 0xFF1B, 0xFFFF, 0xFFE1
SCENE = [{"tool": "add_primitive", "args": {"name": "Floor", "kind": "plane", "size": 20}},
         {"tool": "add_primitive", "args": {"name": "Head", "kind": "monkey", "location": [0, 0, 1.2]}},
         {"tool": "add_light", "args": {"name": "Lamp", "kind": "area", "location": [4, -4, 6], "energy": 800}},
         {"tool": "set_camera", "args": {"location": [5, -6, 3.5], "look_at": [0, 0, 1]}}]
SEQ = {"start": 1, "end": 8, "engine": "cycles", "width": 320, "height": 180, "samples": 20}
STILL = {"engine": "cycles", "width": 640, "height": 360, "samples": 4}
QUICK = {"start": 1, "end": 30, "engine": "workbench", "width": 320, "height": 180}
OTHER = """
o = bpy.data.scenes.new('Other')
o.frame_start, o.frame_end, o.render.filepath, o.render.engine = 1, 5, %r, 'BLENDER_WORKBENCH'
o.render.resolution_x = o.render.resolution_y = 64
o.camera = bpy.data.objects.new('Eye', bpy.data.cameras.new('Eye'))
o.collection.objects.link(o.camera)
with bpy.context.temp_override(window=bpy.context.window_manager.windows[0]):
    bpy.ops.wm.window_new_main()
bpy.context.window_manager.windows[-1].scene = o
said = [w.scene.name for w in bpy.context.window_manager.windows]
"""
KINDS = "said = [a.type for w in bpy.context.window_manager.windows for a in w.screen.areas]"
shown = screen()
d = Desk(sys.argv[1])
d.start.write_text(d.start.read_text().replace("--enable-event-simulate ", ""))  # with it Blender hears no real key
ws, artist, T0 = d.ws, d.artist, time.time()


def check(what, ok, got=""):
    print(f"{time.time() - T0:4.0f} s " + ("ok   " if ok else "FAIL ") + what + ("" if ok else f": {got}"), flush=True)
    if not ok:
        raise SystemExit(1)


def begin(tool, **args):
    s.send("tools/call", name=tool, arguments=args)


def answer():
    r = s.answer()["result"]
    return not r["isError"], r["content"][0]["text"]


def files(folder):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((ws / folder).glob("*.png"))}


def until(test, most=60):
    end = time.time() + most
    while not test():
        assert time.time() < end, "it did not get that far"
        time.sleep(0.02)


def pressing(folder, many):
    """Delete again and again until so many pictures are there. Returns how often."""
    n = 0
    while s.grows(lambda: len(files(folder)), many):
        press(DELETE, at)
        n += 1
        time.sleep(0.02)
    return n


def hidden():
    return list(ws.glob("new/.bgmcp-render-*/f_*.png"))


def rendering():
    return artist("said = bpy.app.is_job_running('RENDER')")


try:
    s = d.server()
    s.do("batch", steps=SCENE)

    # Keys that come in while pictures follow each other, over the list of objects, where Delete deletes.
    # The artist goes back from the large view to Blender's usual layout.
    artist("""
w = bpy.context.window_manager.windows[0]
a = w.screen.areas[0]
with bpy.context.temp_override(window=w, area=a, region=a.regions[-1]):
    bpy.ops.screen.back_to_previous()
""")
    time.sleep(1)
    at = artist("""
for o in bpy.context.view_layer.objects:
    o.select_set(o.name == 'Head')
bpy.context.view_layer.objects.active = bpy.data.objects['Head']
said = [(w.x, w.y, w.width, w.height, a.x + a.width // 2, a.y + a.height // 2) for w in bpy.context.window_manager.windows for a in w.screen.areas if a.type == 'OUTLINER'][-1]
""")
    at = at[0] + at[4], 720 - at[1] - at[5]
    s.do("list_objects")
    for name, how in (("quick", QUICK), ("slow", {**SEQ, "end": 6, "samples": 4})):
        begin("render_animation", frames=f"{name}/f_", **how)
        until(lambda: files(name))
        pressed = pressing(name, how["end"] - 1)
        ok, t = answer()
        check(f"a key pressed again and again during a sequence deletes nothing ({name} pictures)", ok and pressed > 5 and s.place("Head"), (t, pressed))
    # The next step of a batch begins at once and holds Blender up, so the last keys come in after it.
    for i, n in enumerate((24, 25, 26)):
        begin("batch", steps=[{"tool": "render_animation", "args": {"frames": f"batch{i}/f_", **QUICK, "end": n}},
                              {"tool": "prop_new", "args": {"kind": "rock", "name": f"Rock{i}", "location": [0, 0, -50 - 5 * i]}}])
        until(lambda: files(f"batch{i}"))
        pressing(f"batch{i}", n - 1)
        ok, t = answer()
        time.sleep(1)
        check(f"nor when another step follows at once (batch {i + 1})", ok and s.place("Head") and s.place(f"Rock{i}"), t)
    time.sleep(1)
    press(DELETE, at)
    time.sleep(1)
    check("the same key works again afterwards", s.place("Head") is None)
    s.do("add_primitive", name="Head", kind="monkey", location=[0, 0, 1.2])

    # Stopped by hand: what is said about the pictures is what is on the disk.
    slow = {**SEQ, "samples": 60}
    begin("render_animation", frames="new/f_", **slow)
    until(lambda: len(files("new")) >= 3)
    press(ESC)
    ok, t = answer()
    had = files("new")
    check("after an Esc the reply counts the pictures in the folder and names the start for the rest",
          not ok and f"{len(had)} of 8 frames are finished and in place" in t and f"with start {len(had) + 1}" in t and "Ask the artist" in t, (t, len(had)))
    s.do("render_animation", frames="new/f_", **{**slow, "start": len(had) + 1})
    now = files("new")
    check("a call from that start makes only the others", len(now) == 8 and all(now[k] == v for k, v in had.items()), now)
    s.do("transform", name="Lamp", location=[3, -4, 6])
    press(SHIFT)  # the last key was an Esc, and between two pictures Blender can't tell a second one from it
    begin("render_animation", frames="new/f_", **slow)
    until(lambda: len(hidden()) >= 3)
    press(ESC)
    ok, t = answer()
    check("an Esc over earlier pictures leaves them all, and the reply says so", not ok and "the earlier ones are unchanged" in t and files("new") == now, t)

    # Blender needs a moment to clear a finished picture away, and keeps an Esc pressed then to itself.
    went = []
    for i in range(8):
        press(SHIFT)
        begin("render_animation", frames="new/f_", **{**slow, "samples": 30})
        until(lambda: len(hidden()) >= 1 + i % 3)
        time.sleep(0.02 * (i % 4))
        press(ESC)
        went.append(answer())
    check("an Esc just as one picture ends and the next begins stops the sequence", all(not ok and "with Esc" in t for ok, t in went) and files("new") == now, went)

    # That Esc is still the last key, and the artist now wants the picture after all.
    small = {"engine": "cycles", "width": 160, "height": 90, "samples": 60}
    with Moving():
        ok, t = s.try_("render_animation", frames="again/f_", start=1, end=4, **small)
    check("after an Esc the same render can be made while the mouse moves", ok and len(files("again")) == 4, t)
    wrong = old_esc(s, small, [("render", {"output": "old.png"}), ("render_animation", {"frames": "old/f_", "start": 1, "end": 4}), ("handoff_pack", {"shot": "old", "frames": [1, 2], "controls": ["beauty", "clay"], "width": 256, "height": 144})])
    check("an Esc from before a render does not stop it, also not while the mouse moves", not wrong, wrong)
    with Moving():
        begin("render_animation", frames="new/f_", **slow)
        until(lambda: len(hidden()) >= 2)
        press(ESC)
        ok, t = answer()
    check("an Esc stops a sequence while the mouse moves", not ok and "with Esc" in t and files("new") == now, t)
    begin("render_animation", video="film.mp4", **slow)
    until(rendering)
    time.sleep(2)
    press(ESC)
    ok, t = answer()
    check("an Esc in a video leaves nothing, and the reply says so", not ok and "Nothing was written" in t and not (ws / "film.mp4").exists(), t)
    begin("handoff_pack", shot="S1", frames=[1, 40], width=320, height=192, samples=100, engine="cycles")
    until(rendering)
    time.sleep(2)
    press(ESC)
    ok, t = answer()
    left = [p for p in (ws / "handoff" / "S1").rglob("*") if p.is_file()]
    check("an Esc in a pack for a video model leaves nothing, and the reply says so", not ok and "Nothing was written" in t and not left, (t, left))

    begin("layers_render", output="layers/l.exr", frames=[1, 6], engine="cycles", width=480, height=270, samples=60)
    until(lambda: len(list((ws / "layers").glob("l_*.exr"))) >= 2)
    press(ESC)
    ok, t = answer()
    had = len(list((ws / "layers").glob("l_*.exr")))
    check("after an Esc in layers the reply names the frames for the rest", not ok and f"{had} of 6 frames are finished and in place" in t and f"with frames [{had + 1}, 6]" in t, (t, had))
    for tool, out, more in (("view_render", "view.png", {"kind": "panorama", "width": 2048, "samples": 300}), ("render_passes", "passes.exr", {"passes": ["z"], "width": 640, "height": 360, "samples": 400})):
        begin(tool, output=out, engine="cycles", **more)
        until(rendering)
        time.sleep(1.5)
        press(ESC)
        ok, t = answer()
        check(f"an Esc in {tool} leaves nothing, and the reply says so", not ok and "Nothing was written" in t and not (ws / out).exists(), t)

    # Esc while Blender still gets the scene ready: the view already says that a render comes.
    artist(f"""
import pathlib, sys, time
ops = sys.modules['gpu_mcp_bridge.ops']
ready = ops._configure_render
def slow(*args, **more):
    pathlib.Path({str(ws / 'getting-ready')!r}).touch()
    time.sleep(1)
    return ready(*args, **more)
ops._configure_render = slow
bpy.app.driver_namespace['ready'] = ready
""")
    begin("render", output="early.png", **{**STILL, "samples": 2000})
    until((ws / "getting-ready").exists)
    time.sleep(0.4)
    press(ESC)
    ok, t = answer()
    check("an Esc before the first picture begins counts", not ok and "with Esc" in t and "Nothing was written" in t and not (ws / "early.png").exists(), t)
    artist("import sys\nsys.modules['gpu_mcp_bridge.ops']._configure_render = bpy.app.driver_namespace.pop('ready')")

    # A disk that is full after 60,000 bytes. Blender writes what fits and says nothing.
    s.do("render", output="good.png", **STILL)
    s.do("render_animation", frames="good/f_", start=1, end=3, **STILL)
    good, three = (ws / "good.png").read_bytes(), files("good")
    for pid in d.pids():
        resource.prlimit(pid, resource.RLIMIT_FSIZE, (60000, resource.RLIM_INFINITY))
    for tool, args in (("render", {"output": "good.png", **STILL}), ("render_animation", {"frames": "good/f_", "start": 1, "end": 3, **STILL}),
                       ("render_passes", {"output": "full.exr", "passes": ["z"], **STILL}), ("layers_render", {"output": "full.exr", **STILL}),
                       ("view_render", {"output": "good.png", "kind": "panorama", "width": 1024, "engine": "cycles", "samples": 2})):
        ok, t = s.try_(tool, **args)
        check(f"a picture that a full disk cut off replaces nothing, and the reply says why ({tool})", not ok and "File too large" in t and (ws / "good.png").read_bytes() == good and files("good") == three and not (ws / "full.exr").exists(), t)
    for pid in d.pids():
        resource.prlimit(pid, resource.RLIMIT_FSIZE, (resource.RLIM_INFINITY, resource.RLIM_INFINITY))

    # The artist has a second window with another scene, and pictures of it.
    mine = [ws / f"mine_{i:04}.png" for i in range(1, 6)]
    for p in mine:
        p.write_text("precious")
    until(lambda: "IMAGE_EDITOR" not in artist(KINDS))  # a new window is a copy of this one, with the last picture if that is still shown
    seen = artist(OTHER % str(ws / "mine_"))
    time.sleep(1)
    s.do("render", output="still.png", engine="workbench", width=320, height=180)
    out = json.loads(s.do("render_animation", frames="two/f_", **SEQ).split("\n")[-1])
    s.do("render_animation", video="two.mp4", **{**SEQ, "end": 3})
    check("with another scene in a second window, the assistant's own scene is rendered", sorted(seen) == ["Other", "Scene"] and out["written"] == len(files("two")) == 8 and (ws / "still.png").exists() and (ws / "two.mp4").exists(), (seen, out))
    begin("render_animation", frames="turned/f_", **{**QUICK, "end": 60})
    until(lambda: len(files("turned")) >= 3)
    artist("for w in bpy.context.window_manager.windows:\n    w.scene = bpy.data.scenes['Other']")
    ok, t = answer()
    check("a window that is turned to another scene in the middle changes nothing", ok and len(files("turned")) == 60, t)
    check("no picture of the other scene is written over", all(p.read_text() == "precious" for p in mine))
    artist("for w in bpy.context.window_manager.windows:\n    w.scene = bpy.data.scenes['Scene']")

    # The checkbox in the Assistant tab.
    artist("bpy.context.window_manager.bgmcp_show_renders = False")
    s.do("render", output="unseen.png", engine="workbench", width=64, height=64)
    kinds = artist(KINDS)
    artist("bpy.context.window_manager.bgmcp_show_renders = True")
    check("the checkbox turns the showing off", "IMAGE_EDITOR" not in kinds and (ws / "unseen.png").exists(), kinds)

    # Another file is opened while a picture is half done.
    s.do("save_blend", output="w.blend")
    begin("render", output="half.png", engine="cycles", width=640, height=360, samples=600, denoise=False)
    until(rendering)
    time.sleep(1)
    artist(f"with bpy.context.temp_override(window=bpy.context.window_manager.windows[0]):\n    bpy.ops.wm.open_mainfile(filepath={str(ws / 'w.blend')!r})")
    ok, t = answer()
    check("a render that another file cut short leaves no half picture and says why", not ok and "Another file was opened" in t and not (ws / "half.png").exists(), t)
    s.do("render", output="after.png", engine="workbench", width=64, height=64)
    check("and the next render works", (ws / "after.png").exists())
    s.quit()
finally:
    d.close()
    if shown:
        shown.terminate()
