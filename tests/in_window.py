#!/usr/bin/env python3
"""Stands in for the server in any suite that starts it, and puts an open Blender window behind it.

    BLENDER_PATH=... BGMCP_EXE=target/release/blender-gpu-mcp xvfb-run -a python3 tests/release_gate.py tests/in_window.py OUT_DIR

The suite's calls are then done live, in the window an artist would look at. When a suite kills the server and starts
another, the window stays open with what is in it, as it would for an artist. It closes when a server ends normally.
The window has factory settings and a throwaway home folder, so nobody's preferences or token are touched.
Standard library only, for Linux.
"""
import ctypes
import hashlib
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time

# The software Vulkan driver (lavapipe) keeps about 240 memory maps per redraw, also in a Blender without the add-on, and
# Linux ends the program at 65,530: after about 270 changes. OpenGL keeps none.
DRAWN = ["--gpu-backend", "opengl"]
exe, args = os.path.abspath(os.environ["BGMCP_EXE"]), sys.argv[1:]
ws = os.path.abspath(args[args.index("--workspace") + 1])
os.makedirs(ws, exist_ok=True)
home = os.path.join(tempfile.gettempdir(), "bgmcp-window-" + hashlib.sha256(ws.encode()).hexdigest()[:12])
env = dict(os.environ, HOME=home, XDG_CONFIG_HOME=os.path.join(home, ".config"))
note, log = os.path.join(home, "window.json"), os.path.join(home, "window.log")


def alive(pid):
    try:
        with open(f"/proc/{pid}/cmdline") as f:
            return "WINDOW UP" in f.read()
    except OSError:
        return False


was = json.load(open(note)) if os.path.exists(note) else None
if was and alive(was["pid"]):
    pid, port = was["pid"], was["port"]
else:
    shutil.rmtree(home, ignore_errors=True)
    os.makedirs(home)
    subprocess.run([exe, "token"], env=env, check=True, stdout=subprocess.DEVNULL)
    bridge = subprocess.run([exe, "bridge-path"], env=env, check=True, capture_output=True, text=True).stdout.strip()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    up = f"import sys; sys.path.insert(0, {os.path.dirname(bridge)!r}); from gpu_mcp_bridge import live; live.start({port}, {ws!r}); print('WINDOW UP', flush=True)"
    with open(log, "w") as f:
        window = subprocess.Popen([os.environ["BLENDER_PATH"], "--factory-startup", *DRAWN, "--python-expr", up], env=env, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT)
    pid = window.pid
    with open(note, "w") as f:
        json.dump({"pid": pid, "port": port}, f)
    while "WINDOW UP\n" not in open(log).read():
        if window.poll() is not None:
            sys.exit("the Blender window did not open: " + open(log).read()[-800:])
        time.sleep(.1)

# The server ends with this script, also when a suite kills this script.
code = subprocess.run([exe, args[0], "--live", "--port", str(port), *args[1:]], env=env,
                      preexec_fn=lambda: ctypes.CDLL(None).prctl(1, signal.SIGKILL)).returncode
if alive(pid):
    os.kill(pid, signal.SIGTERM)
else:
    sys.stderr.write("the Blender window closed by itself: " + open(log).read()[-2500:])
    code = code or 1
sys.exit(code)
