"""Two pairs of hands in one open Blender: the assistant works in the window, and a script plays the artist.

    BLENDER_PATH=... python3 tests/live_hands.py target/debug/blender-gpu-mcp

The server opens Blender with a window, as it does by default. The artist's part runs inside that Blender,
outside the bridge, through Blender's own operators and simulated mouse and keyboard events. It stands in for a
person: nobody has tried this by hand here. Without a screen it needs Xvfb. Uses its own HOME.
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
from desk import BLENDER as blender
from desk import Desk, screen

shown = screen()
d = Desk(sys.argv[1])
ws, desk, env, artist, pids, Server = d.ws, d.desk, d.env, d.artist, d.pids, d.server


def check(what, ok, got=""):
    print(f"{time.time() - T0:4.0f} s " + ("ok   " if ok else "FAIL ") + what + ("" if ok else f": {got}"), flush=True)
    if not ok:
        raise SystemExit(1)


T0 = time.time()
HAND = "By hand in Blender, the artist"
MOVE = "bpy.data.objects['{}'].location = {}"
try:
    s = Server()
    # Nothing by hand: nothing is said, whatever the assistant does.
    quiet = [s.do("reset_scene"),
             s.do("add_primitive", kind="cube", name="House", size=2, location=[0, 0, 1]),
             s.do("add_primitive", kind="cylinder", name="Post", size=1, location=[4, 0, 0.5]),
             s.do("set_material", name="House", base_color=[0.8, 0.1, 0.1, 1]),
             s.do("batch", steps=[{"tool": "add_primitive", "args": {"kind": "cube", "name": f"Step{i}", "size": 1, "location": [i, 5, 0]}} for i in range(3)]),
             s.do("add_light", name="Sun", kind="sun", location=[4, -4, 8]),
             s.do("set_camera", location=[12, -12, 7], target=[0, 0, 1]),
             s.do("render", output="one.png", engine="cycles", width=160, height=90, samples=1)]
    time.sleep(1.5)
    quiet += [s.do("list_objects"), s.do("transform", name="Step2", location=[2, 6, 0]), s.do("list_objects")]
    check("nothing is said about hands when nobody touched the scene", not any(HAND in t for t in quiet), [t[:300] for t in quiet if HAND in t])

    # The artist's change is told in words, with the next reply, once.
    artist(MOVE.format("House", (3, 1, 1)))
    t = s.do("list_objects")
    check("a moved object is told in words", HAND in t and "House: location [0.0,0.0,1.0] to [3.0,1.0,1.0]" in t, t[:300])
    check("and only once", HAND not in s.do("list_objects"))
    artist("bpy.data.materials[0].node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (0, 0, 1, 1)\n"
           "bpy.data.objects.remove(bpy.data.objects['Step0'])\n"
           "with bpy.context.temp_override(**view()):\n    bpy.ops.mesh.primitive_cone_add(location=(7, 7, 0))")
    t = s.do("list_objects")
    check("color, removing and adding are told", all(x in t for x in ("base color", "removed Step0", "added Cone")), t[:500])

    # Their work wins over a step that was thought out before it.
    artist(MOVE.format("Post", (4, 4, 0.5)))
    t = s.no("transform", name="Post", location=[0, 0, 0.5])
    check("a step on what they changed unseen is refused, and says what changed", "Not done" in t and "Post: location" in t, t)
    check("their change stands", s.place("Post") == [4, 4, 0.5], s.place("Post"))
    # After a pause the server first asks whether Blender is still there. That must not make it forget their change.
    s.do("transform", name="Post", location=[0, 3, 0.5])
    artist(MOVE.format("Post", (4, 3, 0.5)))
    time.sleep(21)  # IDLE_PING_SECS in src/session.rs
    t = s.no("transform", name="Post", location=[0, 0, 0.5])
    check("also after a pause", "Post: location" in t and s.place("Post") == [4, 3, 0.5], t)
    s.do("transform", name="Post", location=[0, 2, 0.5])
    time.sleep(1.2)
    s.do("transform", name="Step1", location=[1, 6, 0])
    saves = {f.name for f in (ws / ".bgmcp/history").glob("*.blend")}
    artist(MOVE.format("Post", (5, 5, 0.5)))
    t = s.do("transform", name="House", location=[1, 1, 1])
    check("a step on something else goes on, and tells", HAND in t and "Post" in t, t[:300])
    left = {f.name for f in (ws / ".bgmcp/history").glob("*.blend")}
    check("the earlier saves are still there to go back to", saves and saves <= left, (saves, left))

    # Undo takes back the assistant's step and keeps theirs.
    t = s.do("checkpoint", action="undo")
    check("undo takes back only the assistant's step", s.place("House") == [3, 1, 1] and s.place("Post") == [5, 5, 0.5], t)
    s.do("checkpoint", action="redo")
    check("redo brings it back", s.place("House") == [1, 1, 1] and s.place("Post") == [5, 5, 0.5])
    artist(MOVE.format("Post", (6, 6, 0.5)))
    t = s.no("checkpoint", action="undo")
    check("undo is refused when it would drop their work", "by hand" in t and s.place("Post") == [6, 6, 0.5], t)
    s.do("transform", name="House", location=[2, 2, 1])
    s.do("checkpoint", action="undo")
    t = s.no("checkpoint", action="undo")
    check("also when a later step was taken back first", "by hand" in t and s.place("Post") == [6, 6, 0.5], t)
    before = len(artist("said = [o.name for o in bpy.data.objects]"))
    artist(MOVE.format("Post", (7, 7, 0.5)))
    s.no("batch", atomic=True, steps=[{"tool": "add_primitive", "args": {"kind": "cube", "name": "Lost", "size": 1}}, {"tool": "transform", "args": {"name": "Nope", "location": [0, 0, 0]}}])
    check("an all-or-nothing batch that fails keeps their work", s.place("Post") == [7, 7, 0.5] and s.place("Lost") is None, before)

    # One thing goes back to before the assistant's change, and hand work on it stays: done before, after and between.
    def lamp():
        return artist("o = bpy.data.objects['Lamp']; said = [[round(v, 3) for v in o.location], [round(v, 3) for v in o.scale], [round(m.width, 3) for m in o.modifiers]]")

    def saved(tool, **args):
        time.sleep(1.2)  # quick changes are saved together, and then they can only go back together
        return s.do(tool, **args)

    saved("add_primitive", kind="cube", name="Lamp", location=[0, -5, 1])
    artist(MOVE.format("Lamp", (1, -5, 1)))
    s.no("transform", name="Lamp", scale=[2, 2, 2])
    saved("transform", name="Lamp", scale=[2, 2, 2])
    saved("transform", name="House", location=[3, 2, 1])
    t = saved("checkpoint", action="undo", object="Lamp")
    check("one thing goes back, and hand work from before stays", lamp() == [[1, -5, 1], [1, 1, 1], []] and s.place("House") == [3, 2, 1], (t, lamp()))
    saved("transform", name="Lamp", scale=[3, 3, 3])
    time.sleep(1.2)
    artist(MOVE.format("Lamp", (5, -5, 1)))
    t = s.no("checkpoint", action="undo", object="Lamp")
    check("hand work on it that was not seen is told first", "Lamp: location" in t and lamp() == [[5, -5, 1], [3, 3, 3], []], t)
    t = s.do("checkpoint", action="undo", object="Lamp")
    check("then it goes back, and hand work from after stays", lamp() == [[5, -5, 1], [1, 1, 1], []], (t, lamp()))
    saved("transform", name="Lamp", location=[6, -5, 1])
    time.sleep(1.2)
    artist(MOVE.format("Lamp", (7, -5, 1)))
    s.do("list_objects")
    saved("transform", name="Lamp", location=[8, -5, 1])
    t = saved("checkpoint", action="undo", object="Lamp")
    check("the same setting goes back to what the artist made it", lamp()[0] == [7, -5, 1], (t, lamp()))
    t = s.no("checkpoint", action="undo", object="Lamp")
    check("and not behind it", "changed again after that" in t and lamp()[0] == [7, -5, 1], t)
    saved("add_modifier", name="Lamp", kind="bevel")
    time.sleep(1.2)
    artist("bpy.data.objects['Lamp'].modifiers[0].width = 0.33")
    s.do("list_objects")
    saved("transform", name="House", location=[3, 3, 1])
    t = s.no("checkpoint", action="undo", object="Lamp")
    check("a modifier they tuned is left alone", "modifiers" in t and lamp()[2] == [0.33], (t, lamp()))

    # In the middle of a gesture the assistant waits.
    artist("v = view()\nkey('MOUSEMOVE', 'NOTHING')")
    artist("with bpy.context.temp_override(**view()):\n    o = bpy.data.objects['Cone']\n    bpy.context.view_layer.objects.active = o\n    o.select_set(True)\n    bpy.ops.transform.translate('INVOKE_DEFAULT')")
    check("the artist is dragging", artist("said = len(bpy.context.window_manager.windows[0].modal_operators)") > 0)
    at = time.time()
    s.do("list_objects")
    check("reading goes on meanwhile", time.time() - at < 5, time.time() - at)
    s.send("tools/call", name="transform", arguments={"name": "House", "location": [0, 0, 3]})
    time.sleep(2)
    check("a change waits", artist("said = list(bpy.data.objects['House'].location)") != [0, 0, 3])
    artist("key('RET')")
    r = s.answer()["result"]
    check("and is made once they let go", not r["isError"] and s.place("House") == [0, 0, 3], r["content"][0]["text"][:300])

    # With a shape open for editing it waits for a while and then says so.
    artist("with bpy.context.temp_override(**view()):\n    bpy.context.view_layer.objects.active = bpy.data.objects['Post']\n    bpy.ops.object.mode_set(mode='EDIT')\n"
           "    bpy.ops.mesh.select_all(action='SELECT')\n    bpy.ops.transform.resize(value=(2, 2, 2))")
    t = s.no("transform", name="House", location=[0, 0, 4])
    check("with a shape open for editing it is refused in words", "Post open in Edit Mode" in t, t)
    check("and the mode is left alone", artist("said = bpy.context.object.mode") == "EDIT")
    artist("with bpy.context.temp_override(**view()):\n    bpy.ops.object.mode_set(mode='OBJECT')")
    t = s.do("list_objects")
    check("the edited shape is told", "Post: its shape was edited" in t or "Post" in t and HAND in t, t[:300])

    # Left open and forgotten: it is closed after a while, with their work in it, and they are told.
    artist("import sys\nsys.modules['gpu_mcp_bridge.hands'].AWAY = 1\nwith bpy.context.temp_override(**view()):\n    bpy.ops.object.mode_set(mode='EDIT')\n    bpy.ops.transform.resize(value=(2, 2, 2))")
    time.sleep(1.5)
    t = s.do("transform", name="House", location=[0, 0, 5])
    check("a shape left open and forgotten is closed with their work in it", "left Post open in Edit Mode" in t and artist("said = [bpy.context.object.mode, round(bpy.data.objects['Post'].dimensions.x)]") == ["OBJECT", 4], t[:300])

    # The saved file is an ordinary Blender file.
    s.do("save_blend", output="out/scene.blend")
    time.sleep(1)
    look = "import bpy; s = bpy.context.window_manager.windows[0].screen if bpy.context.window_manager.windows else bpy.data.screens['Layout']; print('AREAS', len(s.areas), s.show_fullscreen)"
    out = subprocess.run([blender, "--background", "--factory-startup", str(ws / "out/scene.blend"), "--python-expr", look], capture_output=True, text=True, env=env).stdout
    check("the saved file opens with Blender's usual layout", "AREAS 4 False" in out, out[-400:])
    check("and the big view is back", artist("said = len(bpy.context.window_manager.windows[0].screen.areas)") == 1)

    # The window outlives the assistant, and the next session goes on in it with what was done by hand between.
    first = pids()
    s.quit()
    time.sleep(1.5)
    check("the window stays when the assistant leaves", pids() == first and len(first) == 1, (first, pids()))
    artist(MOVE.format("Cone", (9, 9, 0)))
    s = Server()
    t = s.do("list_objects")
    check("the next session goes on in the same window", "still open" in t and pids() == first, (t[:300], pids()))
    check("with what was done in between", "Cone: location" in t and s.place("Cone") == [9, 9, 0], t[:500])
    s.do("transform", name="House", location=[1, 0, 1])
    time.sleep(1.5)
    check("and no longer says that the assistant has finished", artist("import sys\nsaid = sys.modules['gpu_mcp_bridge.watch']._v.over") is None)
    check("and the view goes on following", artist("import sys\nw = sys.modules['gpu_mcp_bridge.watch']\nprint('nobody may be listening any more')\nsaid = [bpy.app.timers.is_registered(w._tick), w._v.failed]") == [True, None])

    artist("import bpy, sys\nw = sys.modules['gpu_mcp_bridge.watch']\nw._v.hands = 0\nif bpy.context.scene.camera is None:\n    c = bpy.data.objects.new('Eye', bpy.data.cameras.new('Eye'))\n    bpy.context.scene.collection.objects.link(c)\n    bpy.context.scene.camera = c\nw._through(w._v, True)")
    check("the view is the camera's", artist("import sys\nsaid = sys.modules['gpu_mcp_bridge.watch']._spot()[3].region_3d.view_perspective") == "CAMERA")
    artist("import bpy, sys\nsys.modules['gpu_mcp_bridge.watch'].point_at(bpy.context, [bpy.data.objects['Cone']])")
    # Measured to the middle of what is seen: the artist's edit above moved points of the cone away from its origin.
    seen = ("import bpy, sys\nfrom mathutils import Vector\no = bpy.data.objects['Cone']\nr = sys.modules['gpu_mcp_bridge.watch']._spot()[3].region_3d\n"
            "said = [r.view_perspective, (r.view_location - o.matrix_world @ (sum((Vector(c) for c in o.bound_box), Vector()) / 8)).length]")
    shown_at, far = time.time(), ["", 99]
    while time.time() - shown_at < 20 and not (far[0] == "PERSP" and far[1] < 0.5):  # it glides, and slowly where drawing is slow
        time.sleep(0.5)
        far = artist(seen)
    check("Show me where leaves the camera and goes there", far[0] == "PERSP" and far[1] < 0.5, far)
    time.sleep(max(0, shown_at + 12 - time.time()))  # the view goes back to the whole scene 8 seconds after a change, and House had just moved
    far = artist(seen)
    check("and stays there, though something had changed just before", far[0] == "PERSP" and far[1] < 0.5, far)
    s.do("list_objects")

    # Blender can be busy for long, drawing a heavy scene or doing what the artist asked. It used to be closed after 60 seconds.
    (desk / "part.py").write_text("import time\ntime.sleep(75)")
    os.replace(desk / "part.py", desk / "job.py")
    time.sleep(1)
    s.do("transform", name="House", location=[1, 0, 2])
    check("a window that is busy for more than a minute is waited for, not closed", pids() == first and s.place("House") == [1, 0, 2] and s.place("Cone") == [9, 9, 0], pids())
    while not (desk / "done.json").exists():
        time.sleep(0.1)
    (desk / "done.json").unlink()
    look = "import sys\nw = sys.modules['gpu_mcp_bridge.watch']\n"
    artist(look + "w._v.plain = False\nw.HEAVY = (1, 1)")
    s.do("transform", name="House", location=[1, 0, 1])
    check("a heavy scene is drawn without materials", artist(look + "said = w._spot()[3].shading.type") == "SOLID")
    artist(look + "w.HEAVY = (10 ** 9, 10 ** 9)")
    s.do("transform", name="House", location=[1, 0, 1.5])
    check("and with them again once it is light", artist(look + "said = w._spot()[3].shading.type") == "MATERIAL")
    s.do("transform", name="House", location=[1, 0, 1])

    ask = look + "import time\nv = w._v\nv.cost, v.drew, v.next = 0.5, time.monotonic() - {}, 0\nsaid = w.hold(dict(op='transform', args={{}})) > 0\nv.asked = None\nv.steps.pop()"
    check("quick steps in a slow scene are not all drawn", artist(ask.format(0.1)) is False)
    check("but one is when the picture is a while behind", artist(ask.format(5)) is True)

    # The server is killed, not closed.
    s.p.send_signal(signal.SIGKILL)
    s.p.wait()
    s = Server()
    s.do("list_objects")
    check("also after the server was killed", pids() == first and s.place("House") == [1, 0, 1] and s.place("Cone") == [9, 9, 0], pids())

    # Blender itself dies: the scene comes back, with their last seen work.
    os.kill(first[0], signal.SIGKILL)
    time.sleep(0.5)
    t = s.do("list_objects")
    check("after Blender died the scene comes back in a new window", s.place("Cone") == [9, 9, 0] and len(pids()) == 1 and pids() != first, t[:400])
    s.quit()
    print("all passed")
finally:
    d.close()
    if shown:
        shown.terminate()
