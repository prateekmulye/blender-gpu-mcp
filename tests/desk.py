"""An open Blender with two pairs of hands: the assistant's server, and a script that plays the artist.

    from desk import Desk
    d = Desk(exe); s = d.server(); d.artist("said = len(bpy.data.objects)"); d.close()

The artist's part runs inside that Blender, outside the bridge, through Blender's own operators and simulated mouse
and keyboard events. Each desk has its own HOME, workspace and Blender. Without a screen it needs Xvfb.
"""
import ctypes
import json
import os
from pathlib import Path
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

APP = "/Applications/Blender.app/Contents/MacOS/Blender"
BLENDER = os.environ.get("BLENDER_PATH") or (APP if Path(APP).is_file() else "blender")
HANDS = """
import bpy, json, os, traceback
DESK = %r
def view():
    for w in bpy.context.window_manager.windows:
        for a in w.screen.areas:
            if a.type == 'VIEW_3D':
                return dict(window=w, area=a, region=next(r for r in a.regions if r.type == 'WINDOW'))
def key(kind, value='PRESS', **k):
    v = view(); r = v['region']
    v['window'].event_simulate(kind, value, x=k.get('x', r.x + r.width // 2), y=k.get('y', r.y + r.height // 2))
def tick():
    job = os.path.join(DESK, 'job.py')
    if os.path.exists(job):
        code = open(job).read(); os.remove(job); g = dict(bpy=bpy, view=view, key=key, said=None)
        try:
            exec(code, g); out = dict(ok=True, said=g['said'])
        except Exception:
            out = dict(ok=False, said=traceback.format_exc())
        with open(os.path.join(DESK, 'part'), 'w') as f:
            json.dump(out, f)
        os.replace(os.path.join(DESK, 'part'), os.path.join(DESK, 'done.json'))
    return 0.05
bpy.app.timers.register(tick, persistent=True)
"""


def screen(size="1280x720"):
    """A virtual screen for the Blenders that follow, or None where there is a real one."""
    if sys.platform != "linux" or os.environ.get("DISPLAY"):
        return None
    if not shutil.which("Xvfb"):
        sys.exit("needs a screen or Xvfb")
    p = subprocess.Popen(["Xvfb", "-displayfd", "1", "-screen", "0", f"{size}x24", "-nolisten", "tcp"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    os.environ["DISPLAY"] = ":" + p.stdout.readline().strip()
    return p


def press(key, at=None):
    """A real key press, by its X name's number, with the mouse at a place of the screen. Blender looks for Esc where keys come in, and a simulated event does not pass there."""
    x, xt, handle = ctypes.CDLL("libX11.so.6"), ctypes.CDLL("libXtst.so.6"), ctypes.c_void_p
    x.XOpenDisplay.restype = handle
    x.XKeysymToKeycode.argtypes, x.XCloseDisplay.argtypes = [handle, ctypes.c_ulong], [handle]
    xt.XTestFakeKeyEvent.argtypes = [handle, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
    xt.XTestFakeMotionEvent.argtypes = [handle, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
    on = x.XOpenDisplay(None)
    if at:
        xt.XTestFakeMotionEvent(on, -1, *at, 0)
    code = x.XKeysymToKeycode(on, key)
    for down in (1, 0):
        xt.XTestFakeKeyEvent(on, code, down, 0)
    x.XCloseDisplay(on)


class Moving:
    """While it lasts the mouse moves about, as a hand on it does."""

    def __init__(self, every=0.05, times=None):
        self.every, self.times, self.over = every, times, threading.Event()
        self.hand = threading.Thread(target=self._move, daemon=True)

    def _move(self):
        x, xt, handle = ctypes.CDLL("libX11.so.6"), ctypes.CDLL("libXtst.so.6"), ctypes.c_void_p
        x.XOpenDisplay.restype, x.XCloseDisplay.argtypes, x.XFlush.argtypes = handle, [handle], [handle]
        xt.XTestFakeMotionEvent.argtypes = [handle, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
        on, n = x.XOpenDisplay(None), 0
        while not self.over.wait(self.every) and n != self.times:
            n += 1
            xt.XTestFakeMotionEvent(on, -1, 500 + 10 * (n % 12), 300 + 5 * (n % 7), 0)
            x.XFlush(on)
        x.XCloseDisplay(on)

    def __enter__(self):
        self.hand.start()

    def __exit__(self, *_):
        self.over.set()
        self.hand.join()


def old_esc(s, small, again):
    """Real keys: an Esc from before must not stop a render, whatever the mouse does. Returns the replies that say otherwise."""
    wrong = []
    for name, moving in (("still", Moving(times=0)), ("moving", Moving()), ("one move", Moving(every=1.0, times=1)), ("slow", Moving(every=0.3))):
        press(0x67, (500, 300))  # G, and the move is taken back
        time.sleep(0.3)
        press(0xFF1B, (520, 310))
        time.sleep(1)
        with moving:
            for tool, args in again:
                ok, t = s.try_(tool, **{**small, **args})
                if not ok:
                    wrong.append((name, tool, t[:300]))
    return wrong


def click(x_at, y_at):
    """A real click of the left button at a place of the screen."""
    x, xt, handle = ctypes.CDLL("libX11.so.6"), ctypes.CDLL("libXtst.so.6"), ctypes.c_void_p
    x.XOpenDisplay.restype, x.XCloseDisplay.argtypes = handle, [handle]
    xt.XTestFakeMotionEvent.argtypes = [handle, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
    xt.XTestFakeButtonEvent.argtypes = [handle, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
    on = x.XOpenDisplay(None)
    xt.XTestFakeMotionEvent(on, -1, int(x_at), int(y_at), 0)
    for down in (1, 0):
        xt.XTestFakeButtonEvent(on, 1, down, 0)
    x.XCloseDisplay(on)


class Server:
    def __init__(self, desk, exe, *more):
        self.p = subprocess.Popen([exe, "serve", "--blender", str(desk.start), "--workspace", str(desk.ws), "--toolsets", "all", *more],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=desk.env)
        self.n, self.early, self.since = 0, None, None
        self.rpc("initialize", protocolVersion="2025-11-25", capabilities={}, clientInfo={"name": "hands", "version": "0"})

    def send(self, method, **params):
        self.n += 1
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params}) + "\n")
        self.p.stdin.flush()

    def over(self):
        """The reply that is already there, or None. `answer` still returns it."""
        if self.early is None and select.select([self.p.stdout], [], [], 0)[0]:
            line = self.p.stdout.readline()
            assert line, "the server closed"
            m = json.loads(line)
            self.early = m if m.get("id") == self.n else None
        return self.early

    def grows(self, count, many, most=120):
        """True as long as fewer than `many` pictures are there. Fails with the reply if no more will come."""
        reply, n, self.since = self.over(), count(), self.since or time.time()  # in this order: the last pictures come before the reply
        if n >= many:
            self.since = None
            return False
        assert reply is None and time.time() - self.since < most, f"only {n} of {many} pictures: {reply}"
        return True

    def answer(self):
        if self.early is not None:
            m, self.early = self.early, None
            return m
        while True:
            line = self.p.stdout.readline()
            assert line, "the server closed"
            m = json.loads(line)
            if m.get("id") == self.n:
                return m

    def rpc(self, method, **params):
        self.send(method, **params)
        return self.answer()

    def try_(self, tool, /, **args):
        r = self.rpc("tools/call", name=tool, arguments=args)["result"]
        return not r["isError"], r["content"][0]["text"]

    def do(self, tool, /, **args):
        ok, text = self.try_(tool, **args)
        assert ok, f"{tool}: {text}"
        return text

    def no(self, tool, /, **args):
        ok, text = self.try_(tool, **args)
        assert not ok, f"{tool} should be refused: {text}"
        return text

    def place(self, name):
        return next((o["location"] for o in json.loads(self.do("list_objects").split("\n")[-1])["objects"] if o["name"] == name), None)

    def quit(self):
        self.p.stdin.close()
        self.p.wait(60)


class Desk:
    def __init__(self, exe):
        self.exe, self.top = str(Path(exe).resolve()), Path(tempfile.mkdtemp(prefix="live-hands-"))
        self.ws, self.desk = self.top / "ws", self.top / "desk"
        self.desk.mkdir()
        self.env = {k: v for k, v in os.environ.items() if k != "BGMCP_HEADLESS"}
        self.env.update(HOME=str(self.top), XDG_CONFIG_HOME=str(self.top / "config"))
        (self.desk / "artist.py").write_text(HANDS % str(self.desk))
        self.start = self.desk / "blender"
        drawn = "--gpu-backend opengl " if sys.platform == "linux" else ""  # software Vulkan crashes Blender after a while, see in_window.py
        self.start.write_text(f'#!/bin/sh\nexec "{BLENDER}" {drawn}--enable-event-simulate --factory-startup --python "{self.desk}/artist.py" "$@"\n')
        self.start.chmod(0o755)

    def server(self, *more):
        return Server(self, self.exe, *more)

    def artist(self, code):
        (self.desk / "part.py").write_text(code)
        os.replace(self.desk / "part.py", self.desk / "job.py")
        done, until = self.desk / "done.json", time.time() + 60
        while not done.exists():
            assert time.time() < until, f"the artist's step did not run: {code}"
            time.sleep(0.02)
        out = json.loads(done.read_text())
        done.unlink()
        assert out["ok"], out["said"]
        return out["said"]

    def pids(self):
        out = subprocess.run(["ps", "-eo", "pid,args"], capture_output=True, text=True).stdout
        return [int(x.split()[0]) for x in out.splitlines() if str(self.ws) in x and "headless.py" in x]

    def close(self):
        for pid in self.pids():
            os.kill(pid, signal.SIGKILL)
        shutil.rmtree(self.top, ignore_errors=True)
