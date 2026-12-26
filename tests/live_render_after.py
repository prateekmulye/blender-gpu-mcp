#!/usr/bin/env python3
"""Around a render in the open window: a timeline that plays when it begins, and what the artist does right after it.

    BLENDER_PATH=... python3 tests/live_render_after.py target/release/blender-gpu-mcp

For Linux, on a screen of its own, with libXtst for the clicks. Standard library only.
"""
# proof: {exe}
import json
import sys
import time

from desk import Desk, click, press, screen

SCENE = [{"tool": "add_primitive", "args": {"name": "Floor", "kind": "plane", "size": 20}},
         {"tool": "add_primitive", "args": {"name": "Head", "kind": "monkey", "location": [0, 0, 1.2]}},
         {"tool": "add_light", "args": {"name": "Lamp", "kind": "area", "location": [4, -4, 6], "energy": 800}},
         {"tool": "set_camera", "args": {"location": [5, -6, 3.5], "look_at": [0, 0, 1]}}]
FAST = {"engine": "workbench", "width": 240, "height": 140}
LONG = {"engine": "cycles", "width": 640, "height": 360, "samples": 3000}
KINDS = "said = sorted((a.type, a.spaces.active.show_region_header) for w in bpy.context.window_manager.windows for a in w.screen.areas)"
USUAL = [["DOPESHEET_EDITOR", True], ["OUTLINER", True], ["PROPERTIES", True], ["VIEW_3D", True]]
PLAYS = "said = any(w.screen.is_animation_playing for w in bpy.context.window_manager.windows)"
AWAY = """
w = bpy.context.window_manager.windows[0]
a = w.screen.areas[0]
with bpy.context.temp_override(window=w, area=a, region=a.regions[-1]):
    bpy.ops.screen.back_to_previous()
"""
LARGE = """
with bpy.context.temp_override(**view()):
    bpy.ops.screen.screen_full_area(use_hide_panels=False)
"""
ALIKE = """
import numpy as np, OpenImageIO as oiio
a, b = (np.nan_to_num(np.asarray(oiio.ImageBuf(p).get_pixels(oiio.FLOAT))) for p in %r)
said = float(np.abs(a - b).max()) if a.shape == b.shape else 9.0
"""
shown = screen()
d = Desk(sys.argv[1])
d.start.write_text(d.start.read_text().replace("--enable-event-simulate ", ""))
ws, artist, T0 = d.ws, d.artist, time.time()


def check(what, ok, got=""):
    print(f"{time.time() - T0:4.0f} s " + ("ok   " if ok else "FAIL ") + what + ("" if ok else f": {got}"), flush=True)
    if not ok:
        raise SystemExit(1)


def until(test, most=30):
    end = time.time() + most
    while not test():
        if time.time() > end:
            return False
        time.sleep(0.05)
    return True


def picture():
    """A render has just ended and its picture is still shown."""
    s.do("render", output="p.png", **FAST)
    time.sleep(0.8)
    kinds = [k for k, _ in artist(KINDS)]
    check("the picture is still shown when the artist goes on", "IMAGE_EDITOR" in kinds, kinds)


def top(x_from, x_to, gone):
    """Click along the top edge until it did something."""
    for x in range(x_from, x_to, 40):
        click(x, 12)
        time.sleep(0.3)
        if gone():
            return
    raise SystemExit("nothing to click on at the top")


try:
    s = d.server()
    s.do("batch", steps=SCENE)

    # The first click on the picture only brings the scene back: nothing in it is selected or changed by it.
    picks = "said = sorted(o.name for o in bpy.context.selected_objects)"
    artist("for o in bpy.context.view_layer.objects:\n    o.select_set(o.name == 'Head')")
    picture()
    click(640, 300)
    time.sleep(0.5)
    check("a click on the picture brings the scene back and does nothing else", artist(KINDS) == [["VIEW_3D", True]] and artist(picks) == ["Head"], (artist(KINDS), artist(picks)))
    picture()
    press(0xFFFF, (640, 300))
    time.sleep(0.5)
    check("and so does a key pressed over it", artist(KINDS) == [["VIEW_3D", True]] and s.place("Head"), artist(KINDS))

    # Real clicks at the top of the window while the picture is still shown.
    picture()
    top(100, 1000, lambda: len(artist(KINDS)) > 1)
    check("a click on Back to Previous right after a render brings the 3D view back", artist(KINDS) == USUAL, artist(KINDS))
    picture()
    top(420, 1000, lambda: artist("said = bpy.context.window_manager.windows[0].workspace.name") != "Layout")
    time.sleep(0.5)
    artist("bpy.context.window_manager.windows[0].workspace = bpy.data.workspaces['Layout']")
    time.sleep(0.7)
    check("and so does a click on another workspace", artist(KINDS) == USUAL, artist(KINDS))

    # The same by scripts, which no key or click announces.
    artist(LARGE)
    time.sleep(0.5)
    picture()
    artist(AWAY)
    check("the 3D view comes back too when a script leaves the large view", until(lambda: artist(KINDS) == USUAL, 12), artist(KINDS))
    picture()
    artist("bpy.context.window_manager.windows[0].workspace = bpy.data.workspaces['Sculpting']")
    time.sleep(9)
    artist("bpy.context.window_manager.windows[0].workspace = bpy.data.workspaces['Layout']")
    check("or shows another workspace for a while", until(lambda: artist(KINDS) == USUAL, 3), artist(KINDS))
    picture()
    s.do("save_blend", output="w.blend")
    artist(f"with bpy.context.temp_override(window=bpy.context.window_manager.windows[0]):\n    bpy.ops.wm.open_mainfile(filepath={str(ws / 'w.blend')!r})")
    time.sleep(1)
    check("a file saved while the picture is shown opens with the 3D view", ["VIEW_3D", True] in artist(KINDS) and "IMAGE_EDITOR" not in [k for k, _ in artist(KINDS)], artist(KINDS))

    # The timeline plays when the assistant asks for a picture.
    artist("""
c, h = bpy.context.scene, bpy.data.objects['Head']
for f, x in ((1, -3), (40, 3)):
    h.location.x = x
    h.keyframe_insert('location', frame=f)
c.frame_end = 40
c.frame_set(10)
c.cycles.samples, c.view_settings.look = 77, 'None'
""")
    s.do("list_objects")
    # The tools that go to a moment by themselves. The others take the one that the timeline shows just then.
    calls = [("render_animation", "{}/a_0001.png", {"frames": "{}/a_", "start": 1, "end": 2, **FAST}), ("layers_render", "{}/l_0001.exr", {"output": "{}/l.exr", "frames": [1, 2], **FAST}),
             ("handoff_pack", "handoff/{}/clay_start.png", {"shot": "{}", "frames": [1, 40], "width": 256, "height": 144, "engine": "cycles", "samples": 2, "controls": ["beauty", "clay"]})]
    go = lambda to, tool, args: s.do(tool, **{k: v.format(to) if isinstance(v, str) else v for k, v in args.items()})
    for tool, _, args in calls:
        go("still", tool, args)
    for tool, file, args in calls:
        until(lambda: artist("said = view() is not None"), 12)
        artist("if not any(w.screen.is_animation_playing for w in bpy.context.window_manager.windows):\n    with bpy.context.temp_override(**view()):\n        bpy.ops.screen.animation_play()")
        time.sleep(0.5)
        playing = artist(PLAYS)
        go("plays", tool, args)
        off = artist(ALIKE % ([str(ws / file.format(x)) for x in ("still", "plays")],))
        check(f"with the timeline playing, the first picture is the same ({tool})", playing and off == 0, (playing, off))
        check(f"and it plays on afterwards ({tool})", artist(PLAYS))
    kept = artist("said = [bpy.context.scene.cycles.samples, bpy.context.scene.render.engine]")
    check("a pack for a video model leaves the scene its own samples", kept[0] == 77, kept)

    # The time left, as the view works it out at each drawing of a sequence.
    artist("""
import sys, time
film, bpy.app.driver_namespace['left'] = sys.modules['gpu_mcp_bridge.darkroom'].Film, []
was = bpy.app.driver_namespace['was'] = film.left
def left(self):
    out = was(self)
    bpy.app.driver_namespace['left'].append((time.monotonic(), self.shot.note['at'], out))
    return out
film.left = left
""")
    s.do("render_animation", frames="left/f_", start=1, end=6, engine="cycles", width=320, height=180, samples=150)
    told = artist("import sys\nsys.modules['gpu_mcp_bridge.darkroom'].Film.left = bpy.app.driver_namespace['was']\nsaid = bpy.app.driver_namespace['left']")
    begins = [min(at for at, n, _ in told if n == k) for k in range(1, 7)] + [told[-1][0]]
    longest = max(b - a for a, b in zip(begins, begins[1:]))
    over = [(n, round(left, 1)) for _, n, left in told if n > 1 and left > (7 - n) * longest + 0.5]
    check("the time left is never more than the pictures still to come can take", len(told) > 20 and not over, (round(longest, 1), over[:9]))

    # The render belongs to the artist's second window, and they close it.
    artist("with bpy.context.temp_override(window=bpy.context.window_manager.windows[0]):\n    bpy.ops.screen.animation_cancel()\n    bpy.ops.wm.window_new()")
    time.sleep(1)
    s.send("tools/call", name="render", arguments={"output": "c.png", **LONG})
    until(lambda: artist("said = bpy.app.is_job_running('RENDER')"))
    time.sleep(1)
    artist("with bpy.context.temp_override(window=bpy.context.window_manager.windows[-1]):\n    bpy.ops.wm.window_close()")
    r = s.answer()["result"]
    check("when its window is closed the reply says so", r["isError"] and "window that Blender rendered in was closed" in r["content"][0]["text"] and not (ws / "c.png").exists(), r)

    # A job that the artist stops is stopped, not failed.
    job = json.loads(s.do("job", action="start", tool="render", args={"output": "job.png", **LONG}))["job"]
    until(lambda: artist("said = bpy.app.is_job_running('RENDER')"))
    time.sleep(1)
    press(0xFF1B)
    t = s.do("job", action="wait", job=job)
    check("a job whose render the artist stopped counts as stopped, and they are asked first", json.loads(t)["state"] == "stopped" and "ask the artist first" in json.loads(t)["next"], t)

    # Blender missed the Esc, and the first two tries to end its render fail.
    s.send("tools/call", name="render", arguments={"output": "stuck.png", **LONG})
    until(lambda: artist("said = bpy.app.is_job_running('RENDER')"))
    time.sleep(1)
    artist("""
import sys, time
D = sys.modules['gpu_mcp_bridge.darkroom']
real, left = D.Halt, [1, 2]
def halt():
    if left:
        left.pop()
        raise RuntimeError('not now')
    D.Halt = real
    return real()
D.Halt = halt
D.BGMCP_OT_listen.ear.heard = time.monotonic()
""")
    asked = time.time()
    r = s.answer()["result"]
    check("a render that could not be ended at once is ended a moment later", r["isError"] and "with Esc" in r["content"][0]["text"] and time.time() - asked < 15, (time.time() - asked, r))

    # The picture is there, and the disk is full when its preview is written.
    artist("import sys\nO = sys.modules['gpu_mcp_bridge.outputs']\nO.real = O.cut_off\nO.cut_off = lambda p: 'preview' in p or O.real(p)")
    said, t = s.try_("render", output="big.png", return_image=True, **FAST)
    artist("import sys\nO = sys.modules['gpu_mcp_bridge.outputs']\nO.cut_off = O.real")
    check("when only the preview fails the reply says that the picture is finished", not said and "itself is finished" in t and "Nothing was written" not in t and (ws / "big.png").exists(), t)

    # The artist turns the window to another scene: nothing was removed, and the assistant does not go on in it unasked.
    artist("bpy.context.window_manager.windows[0].scene = bpy.data.scenes.new('Other')")
    said, t = s.try_("render", output="other.png", **FAST)
    check("after the window was turned to another scene a render is refused once, by name", not said and "'Other'" in t and "'Scene'" in t and "removed" not in t and not (ws / "other.png").exists(), t)
    s.do("scene_use", name="Scene")
    t = s.do("render", output="back.png", **FAST)
    check("and the assistant can go back", "By hand" not in t and artist("said = bpy.context.scene.name") == "Scene", t)
    artist("bpy.context.window_manager.windows[0].scene = bpy.data.scenes['Other']")
    s.no("add_primitive", name="There", kind="cube")
    s.do("add_primitive", name="There", kind="cube")
    check("or go on there when it asks again", artist("said = [o.name for o in bpy.data.scenes['Other'].objects]") == ["There"])
    s.do("scene_use", name="Scene")

    # Another frame moves what is animated, and that is nobody's work.
    s.do("keyframe", name="Head", frame=1, location=[0, 0, 1.2])
    s.do("keyframe", name="Head", frame=40, location=[3, 0, 1.2])
    artist("bpy.context.scene.frame_set(20)")
    first = s.do("list_objects")
    artist("bpy.context.scene.frame_set(30)\nbpy.context.window_manager.windows[0].scene = bpy.data.scenes['Other']")
    time.sleep(0.5)
    artist("bpy.context.window_manager.windows[0].scene = bpy.data.scenes['Scene']")
    turned = s.do("list_objects")
    check("what an animation moves in another frame is not told as work done by hand", "By hand" not in first + turned, (first[:300], turned[:300]))
    artist("bpy.context.scene.frame_set(10)\nbpy.context.view_layer.update()\nbpy.data.objects['Head'].location.y = 5")
    t = s.do("list_objects")
    check("but a move by hand there is", "Head: location" in t and "5.0" in t.split("\n")[0], t[:300])

    artist("""
o = bpy.data.objects['Floor']
f = o.driver_add('location', 0)
f.driver.expression = 'frame / 10'
for n, y in ((1, 0), (40, 3)):
    o.rotation_euler.y = y
    o.keyframe_insert('rotation_euler', index=1, frame=n)
bpy.context.scene.frame_set(10)
""")
    s.do("list_objects")
    artist("bpy.context.scene.frame_set(38)")
    t = s.do("list_objects")
    check("nor what drives or turns only a part of a value", "By hand" not in t, t[:300])
    artist("bpy.context.scene.frame_set(12)\nbpy.data.objects['Floor'].location.y = 4")
    said, t = s.try_("transform", name="Floor", location=[0, 0, 0])
    check("a move by hand beside a value that a driver sets is told", not said and "Floor: location" in t and "4.0" in t, t[:300])

    turn = "bpy.context.window_manager.windows[0].scene = bpy.data.scenes['{}']"
    # The assistant has looked in the new frame, and then something else about the object is changed or only touched.
    artist("bpy.context.scene.frame_set(5)")
    t = s.do("list_objects")
    artist("bpy.data.objects['Head'].scale.x = 1.5")
    more = s.do("list_objects")
    check("what is changed by hand on an animated object is told alone, without what the animation did", "By hand" not in t and "Head: scale" in more and "location" not in more.split("\n")[0], (t[:200], more[:300]))
    artist("bpy.context.scene.frame_set(25)")
    s.do("list_objects")
    artist("bpy.data.objects['Head'].update_tag(refresh={'OBJECT'})\nbpy.data.objects['Head'].animation_data.action.update_tag()")
    said, t = s.try_("transform", name="Head", scale=[1, 1, 1])
    check("touching an animated object without changing it stops nothing", said and "By hand" not in t, t[:300])
    artist("bpy.context.scene.frame_set(8)\no = bpy.data.objects['Head']\no.location.z = 6\no.keyframe_insert('location', frame=8)")
    t = s.do("list_objects")
    check("a key that is set by hand in another frame is told", "Head: location" in t and "6.0" in t.split("\n")[0], t[:300])

    # Strips, a muted curve, a material, the exposure and cuts between cameras play as well.
    artist("""
c = bpy.context.scene
def cube(n):
    o = bpy.data.objects.new(n, bpy.data.objects['Floor'].data.copy())
    c.collection.objects.link(o)
    return o
def move(o, i, a, b):
    for n, v in ((1, a), (40, b)):
        o.location[i] = v
        o.keyframe_insert('location', index=i, frame=n)
o = cube('Strip')
move(o, 0, 0, 5)
a, o.animation_data.action = o.animation_data.action, None
o.animation_data.nla_tracks.new().strips.new('s', 1, a)
o = cube('Face')
o.shape_key_add(name='rest')
k = o.shape_key_add(name='smile')
k.data[0].co.z = 2
for n, v in ((1, 0), (40, 1)):
    k.value = v
    k.keyframe_insert('value', frame=n)
o = cube('Muted')
move(o, 0, 0, 9)
move(o, 1, 0, 9)
o.animation_data.action.layers[0].strips[0].channelbags[0].fcurves[0].mute = True
o.location.x = 1
m = bpy.data.materials.new('Glow')
m.use_nodes = True
rough = next(n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED').inputs['Roughness']
k = bpy.data.objects.new('Second', bpy.data.cameras.new('Second'))
c.collection.objects.link(k)
c.timeline_markers.new('a', frame=1).camera = c.camera
c.timeline_markers.new('b', frame=20).camera = k
for n, v in ((1, 0), (40, 1)):
    rough.default_value = c.view_settings.exposure = v
    rough.keyframe_insert('default_value', frame=n)
    c.keyframe_insert('view_settings.exposure', frame=n)
c.frame_set(10)
""")
    s.do("list_objects")
    artist("bpy.context.scene.frame_set(30)\nbpy.data.objects['Face'].data.update_tag()")
    plain = s.do("list_objects")
    artist("bpy.context.scene.frame_set(15)\n" + turn.format("Other"))
    time.sleep(0.5)
    artist(turn.format("Scene"))
    turned = s.do("list_objects")
    check("nor what strips, materials, the exposure and cuts between cameras play", "By hand" not in plain + turned, (plain[:400], turned[:400]))
    artist("""
c = bpy.context.scene
c.frame_set(35)
bpy.context.view_layer.update()
bpy.data.objects['Strip'].location.x = 7.5
bpy.data.objects['Muted'].location.x = 6.5
bpy.data.objects['Strip'].delta_scale.z = 2.5
next(n for n in bpy.data.materials['Glow'].node_tree.nodes if n.type == 'BSDF_PRINCIPLED').inputs['Roughness'].default_value = 0.123
c.view_settings.exposure = 3.5
""")
    t = s.do("list_objects").split("\n")[0]
    check("and what is changed by hand on top of each of them is told", all(w in t for w in ("Strip: location", "7.5", "delta scale", "2.5", "Muted: location", "6.5", "Glow: roughness", "0.123", "color exposure", "3.5")) and "camera" not in t, t[:600])

    artist("bpy.context.scene.frame_set(20)\nm = bpy.data.objects['Face'].data\nm.shape_keys.key_blocks['smile'].data[1].co.z = 3\nm.update()\nm.update_tag()")
    t = s.do("list_objects")
    check("so is a shape that is edited by hand while its shape keys play", "Face: its shape was edited" in t, t[:300])

    # Settings in a scene that the window did not show until then, and a scene that is not there.
    artist("bpy.context.scene.timeline_markers.clear()\nbpy.data.scenes.new('Third')")
    s.do("list_objects")
    artist(turn.format("Third") + "\nbpy.context.window_manager.windows[0].scene.render.resolution_x = 777")
    t = s.do("list_objects")
    check("a setting changed by hand in a scene that was never shown before is told", "resolution_x" in t and "777" in t, t[:300])
    s.no("scene_use", name="Nowhere")
    said, t = s.try_("add_primitive", name="Lost", kind="cube")
    check("after a scene was not found the assistant is still asked which one it means", not said and "'Third'" in t and artist("said = 'Lost' not in bpy.data.objects"), t)
    s.no("scene_use", name="Nowhere")
    said, t = s.try_("add_primitive", name="Lost", kind="cube")
    check("also when it tried to go back after it was asked", not said and "'Third'" in t and artist("said = 'Lost' not in bpy.data.objects"), t)
    s.do("scene_use", name="Scene")

    # What they did just before they turned the window is told, and so is what they did in the scene that is not shown.
    artist("bpy.data.objects['Lamp'].location.z = 7.5\n" + turn.format("Other"))
    said, t = s.try_("transform", name="Lamp", location=[4, -4, 2])
    check("work done by hand just before the window was turned is told", not said and "Lamp in the scene 'Scene'" in t and "7.5" in t and s.try_("scene_use", name="Scene")[0], t)
    artist("bpy.data.objects['Lamp'].location.z = 8.5\n" + turn.format("Other"))
    time.sleep(0.5)
    artist(turn.format("Scene"))
    said, t = s.try_("transform", name="Lamp", location=[4, -4, 2])
    check("also when they turned it back before the assistant looked", not said and "8.5" in t and "Blender now shows" not in t, t)
    artist("bpy.data.objects['Lamp'].location.z = 9.5\n" + turn.format("Other"))
    t = s.do("list_objects")
    artist(turn.format("Scene"))
    said, more = s.try_("transform", name="Lamp", location=[4, -4, 3])
    check("and when it only read in the other scene, which is not called the one it works in", "9.5" in t and said, (t, more))

    # Another file is opened in the middle of a sequence.
    s.send("tools/call", name="render_animation", arguments={"frames": "file/f_", "start": 1, "end": 30, "engine": "cycles", "width": 320, "height": 180, "samples": 20})
    until(lambda: len(list((ws / "file").glob("*.png"))) >= 2)
    artist("with bpy.context.temp_override(window=bpy.context.window_manager.windows[0]):\n    bpy.ops.wm.read_homefile()")
    r = s.answer()["result"]
    t = r["content"][0]["text"]
    check("after another file was opened no reply says how to render the rest", r["isError"] and "open its file first" in t and "start" not in t, t)
    s.quit()
finally:
    d.close()
    if shown:
        shown.terminate()
