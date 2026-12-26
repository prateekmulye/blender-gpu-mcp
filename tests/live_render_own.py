#!/usr/bin/env python3
"""Renders in a Blender that the artist opened, with the add-on and without the live view: their screen stays as it is.

    BLENDER_PATH=... python3 tests/live_render_own.py target/release/blender-gpu-mcp

For Linux, on a screen of its own, with libXtst for the Esc. Standard library only.
"""
# proof: {exe}
import os
import socket
import subprocess
import sys
import time

from desk import BLENDER, Desk, old_esc, press, screen

ESC = 0xFF1B
SCENE = [{"tool": "add_primitive", "args": {"name": "Head", "kind": "monkey", "location": [0, 0, 1.2]}},
         {"tool": "add_light", "args": {"name": "Lamp", "kind": "area", "location": [4, -4, 6], "energy": 800}},
         {"tool": "set_camera", "args": {"location": [5, -6, 3.5], "look_at": [0, 0, 1]}}]
SMALL = {"engine": "cycles", "width": 160, "height": 90, "samples": 20}
SCREENS = """
wm, view = bpy.context.window_manager, bpy.context.preferences.view
said = [[[w.workspace.name, w.screen.name, w.screen.show_fullscreen, [[a.type, a.x, a.y, a.width, a.height] for a in w.screen.areas]] for w in wm.windows],
        sorted(x.name for x in bpy.data.screens), view.render_display_type, bpy.context.scene.render.use_lock_interface]
"""
START = """
import sys
sys.path.insert(0, {addon!r})
from gpu_mcp_bridge import live
bpy.context.preferences.view.show_splash = False
bpy.app.timers.register(lambda: live.start({port}, {ws!r}) and None, first_interval=1)
"""
T0 = time.time()


class Own(Desk):
    """The artist opens Blender, and the assistant's server joins it."""

    def __init__(self, exe):
        super().__init__(exe)
        self.ws.mkdir()
        subprocess.run([self.exe, "token"], env=self.env, check=True, stdout=subprocess.DEVNULL)
        addon = subprocess.run([self.exe, "bridge-path"], env=self.env, check=True, capture_output=True, text=True).stdout.strip()
        with socket.socket() as q:
            q.bind(("127.0.0.1", 0))
            self.port = q.getsockname()[1]
        both = self.desk / "both.py"
        both.write_text((self.desk / "artist.py").read_text() + START.format(addon=os.path.dirname(addon), port=self.port, ws=str(self.ws)))
        self.log = open(self.top / "log", "w")
        self.blender = subprocess.Popen([BLENDER, "--gpu-backend", "opengl", "--factory-startup", "--python", str(both)], env=self.env, stdout=self.log, stderr=self.log)
        until(self.open, 60)

    def open(self):
        with socket.socket() as q:
            return q.connect_ex(("127.0.0.1", self.port)) == 0

    def server(self):
        return super().server("--live", "--port", str(self.port))

    def close(self):
        self.blender.kill()
        self.blender.wait()
        super().close()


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


shown = screen()
d = Own(sys.argv[1])
ws, artist = d.ws, d.artist
try:
    s = d.server()
    s.do("batch", steps=SCENE)
    for kind in ("WINDOW", "SCREEN", "AREA", "NONE"):
        artist(f"bpy.context.preferences.view.render_display_type = {kind!r}")
        was = artist(SCREENS)
        now = {}
        s.do("render", output=f"{kind}.png", **SMALL)
        now["a picture"] = artist(SCREENS)
        s.do("render_animation", frames=f"{kind}/f_", start=1, end=3, **SMALL)
        now["a sequence"] = artist(SCREENS)
        s.do("handoff_pack", shot=kind, frames=[1, 2], controls=["beauty", "clay"], **{**SMALL, "width": 256, "height": 144, "samples": 2})
        now["a pack"] = artist(SCREENS)
        s.send("tools/call", name="render", arguments={"output": f"{kind}-esc.png", **{**SMALL, "width": 640, "height": 360, "samples": 4000}})
        until(lambda: artist("said = bpy.app.is_job_running('RENDER')"))
        time.sleep(1.5)
        during = artist(SCREENS)[:2]
        press(ESC)
        r = s.answer()["result"]
        check(f"Esc stops a render ({kind})", r["isError"] and "with Esc" in r["content"][0]["text"] and not (ws / f"{kind}-esc.png").exists(), r)
        now["an Esc"] = artist(SCREENS)
        artist("import sys\nD = sys.modules['gpu_mcp_bridge.darkroom']\nD.kept, D._start = D._start, None")
        s.no("render", output=f"{kind}-bad.png", **SMALL)
        artist("import sys\nD = sys.modules['gpu_mcp_bridge.darkroom']\nD._start = D.kept")
        now["an error"] = artist(SCREENS)
        time.sleep(1)
        now["a while"] = artist(SCREENS)
        check(f"windows, areas, screens and settings are as before, whatever Blender is set to do with a render ({kind})", during == was[:2] and all(x == was for x in now.values()), (was, during, {k: v for k, v in now.items() if v != was}))

    # The line at the bottom says what goes on and how to stop it. Blender gives no way to read it, so listen to who writes it.
    artist("""
import sys
Shot = sys.modules['gpu_mcp_bridge.darkroom'].Shot
kept, bpy.app.driver_namespace['words'] = Shot.say, []
def say(self):
    kept(self)
    bpy.app.driver_namespace['words'].append(self.said)
Shot.say = say
""")
    s.do("render_animation", frames="said/f_", start=1, end=3, **SMALL)
    words = artist("said = bpy.app.driver_namespace['words']")
    check("the line at the bottom of Blender says that a render runs and how to stop it", words and all(w.endswith("Esc: stop") for w in words) and any("picture 1 of 3" in w for w in words), words[:5])

    wrong = old_esc(s, {**SMALL, "samples": 60}, [("render", {"output": "old.png"}), ("render_animation", {"frames": "old/f_", "start": 1, "end": 4}), ("handoff_pack", {"shot": "old", "frames": [1, 2], "controls": ["beauty", "clay"], "width": 256, "height": 144})])
    check("an Esc from before a render does not stop it, also not while the mouse moves", not wrong, wrong)
    artist("bpy.ops.wm.window_new()")
    wrong = old_esc(s, {**SMALL, "samples": 60}, [("render_animation", {"frames": "two/f_", "start": 1, "end": 4})])
    check("nor with two windows", not wrong, wrong)

    # The artist stops the bridge in the middle of a render, and starts it again at once.
    s.send("tools/call", name="render", arguments={"output": "cut.png", **{**SMALL, "width": 640, "height": 360, "samples": 4000}})
    until(lambda: artist("said = bpy.app.is_job_running('RENDER')"))
    again = f"""
import sys
live = sys.modules['gpu_mcp_bridge.live']
try:
    said = live.start({d.port}, {str(ws)!r}) and 'started'
except RuntimeError as e:
    said = str(e)
"""
    said = artist("import sys\nsys.modules['gpu_mcp_bridge.live'].stop()\n" + again)
    check("the bridge does not start again while the last render is still ending", "still ending" in said, said)
    check("and does as soon as it has ended, which is soon", until(lambda: artist(again) == "started", 10) and not artist("said = bpy.app.is_job_running('RENDER')") and not (ws / "cut.png").exists())
    check("the scene has its own settings then are as before", artist(SCREENS)[2:] == ["NONE", False], artist(SCREENS))
    s.p.kill()
    s.p.wait()
    s = d.server()
    s.do("render", output="after.png", **SMALL)
    s.quit()
finally:
    d.close()
    if shown:
        shown.terminate()
