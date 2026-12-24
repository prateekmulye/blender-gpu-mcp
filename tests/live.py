"""Run the live bridge in a disposable Blender profile, ticking its real timers manually.

    BLENDER_PATH=... python3 tests/live.py target/debug/blender-gpu-mcp
"""
# proof: {exe}
from itertools import count
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading
import time

if "--" not in sys.argv:
    with tempfile.TemporaryDirectory() as home:
        env = dict(os.environ, HOME=home, USERPROFILE=home, APPDATA=home, XDG_CONFIG_HOME=home,
                   BLENDER_USER_CONFIG=home, BLENDER_USER_EXTENSIONS=home)
        exe = str(Path(sys.argv[1]).resolve())
        subprocess.run([exe, "token"], env=env, check=True)
        app = "/Applications/Blender.app/Contents/MacOS/Blender"
        blender = env.get("BLENDER_PATH") or (app if Path(app).is_file() else "blender")
        subprocess.run([blender, "--background", "--factory-startup",
                        "--disable-autoexec", "--python-exit-code", "1", "--python", __file__,
                        "--", exe, str(Path(home) / "workspace")], env=env, check=True, timeout=45)
    sys.exit()

import bpy
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addon"))
from gpu_mcp_bridge import live

exe, ws = sys.argv[-2:]
assert bpy.app.background and Path(live.token_path()).resolve().is_relative_to(Path(ws).resolve().parent)
Path(ws).mkdir()
live.start(0, ws)
port = live._state["server"].getsockname()[1]
p = subprocess.Popen([exe, "serve", "--live", "--port", str(port), "--workspace", ws, "--toolsets", "all"],
                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
replies = queue.Queue()
ids = count(1)


def read_replies():
    for line in p.stdout:
        replies.put(json.loads(line)["result"])


def send(tool, **args):
    msg = {"jsonrpc": "2.0", "id": next(ids), "method": "tools/call", "params": {"name": tool, "arguments": args}}
    p.stdin.write(json.dumps(msg) + "\n")
    p.stdin.flush()


def call(tool, **args):
    send(tool, **args)
    return pump_reply()


def pump_reply():
    for _ in range(500):
        live._state["pump"]()
        try:
            return replies.get(timeout=0.01)
        except queue.Empty:
            pass
    raise AssertionError("no reply from the server")


def wait_for_job():
    for _ in range(500):
        if not live._state["jobs"].empty():
            return
        time.sleep(0.01)
    raise AssertionError("no live job queued")


def wait_for_op(op):
    """Answer what the server asks first, then leave this one waiting."""
    for _ in range(500):
        jobs = list(live._state["jobs"].queue)
        if any(j[0]["op"] == op for j in jobs):
            return
        if jobs:
            live._state["pump"]()
        time.sleep(0.01)
    raise AssertionError(f"no {op} queued")


def inventory():
    return set(bpy.context.scene.objects.keys())


threading.Thread(target=read_replies, daemon=True).start()
try:
    p.stdin.write('{"jsonrpc":"2.0","id":0,"method":"initialize","params":{"protocolVersion":"2025-11-25",'
                  '"capabilities":{},"clientInfo":{"name":"live-test","version":"1"}}}\n')
    p.stdin.flush()
    assert "list_objects" in replies.get(timeout=3)["instructions"]
    p.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
    assert not call("add_primitive", name="BeforeStop", kind="cube")["isError"]
    before = inventory()
    assert "BeforeStop" in before
    old_pump, listener = live._state["pump"], live._state["thread"]
    old_jobs = live._state["jobs"]
    assert bpy.app.timers.is_registered(old_pump)
    send("add_primitive", name="Queued", kind="cube")
    wait_for_job()
    live.stop()
    listener.join(3)
    assert not listener.is_alive()
    assert old_pump() is None and inventory() == before, inventory()
    assert old_jobs.empty() and not bpy.app.timers.is_registered(old_pump)
    reply = replies.get(timeout=3)
    message = reply["content"][0]["text"]
    assert reply["isError"] and "uncertain" in message and "restart" not in message and "lost" not in message, message

    live.start(port, ws)
    assert live._state["jobs"] is not old_jobs
    assert live._state["pump"]() and inventory() == before
    send("add_primitive", name="AfterRestart", kind="cube")
    wait_for_job()
    assert old_pump() is None and inventory() == before
    live._state["pump"]()
    assert not pump_reply()["isError"] and inventory() == before | {"AfterRestart"}
    before = inventory()
    # Interrupt both an established connection and the first dispatch on a fresh one.
    for prefix in ([], [{"tool": "list_workspace"}]):
        cubes = [{"tool": "add_primitive", "args": {"name": f"Item{i}", "kind": "cube"}} for i in range(24)]
        send("batch", stop_on_error=False, steps=prefix + cubes)
        wait_for_op("add_primitive")
        live.stop()
        live.start(port, ws)
        reply = pump_reply()
        text = reply["content"][0]["text"]
        assert inventory() == before, (inventory() - before, text)
        assert reply["isError"] and text.endswith("stopped") and "uncertain" in text, text
        if prefix:  # reconnecting comes first, with what is not known about the call before
            told, text = text.split("\n0 ok list_workspace\n", 1)
            text = "0 ok list_workspace\n" + text
            assert "Not known whether this call finished: batch. " in told and "Reconnected to the open Blender" in told, told
        assert len(text.splitlines()) == len(prefix) + 2 and f"{len(prefix)} ERR add_primitive" in text, text
    # Cut off while it still connects, before the first step: the answer says that it never began.
    send("batch", stop_on_error=False, steps=[{"tool": "add_primitive", "args": {"name": "Never", "kind": "cube"}}])
    wait_for_job()
    assert live._state["jobs"].queue[0][0]["op"] == "ping"
    live.stop()
    live.start(port, ws)
    reply = pump_reply()
    text = reply["content"][0]["text"]
    assert reply["isError"] and "This call was not started. " in text and inventory() == before, text
    listener = live._state["thread"]
    live.stop()
    listener.join(3)
    send("batch", stop_on_error=False, steps=[{"tool": "list_objects"}, {"tool": "list_workspace"}])
    reply = replies.get(timeout=3)
    assert reply["isError"] and "list_workspace" not in reply["content"][0]["text"], reply
    live.start(port, ws)
    # An ordinary step error still permits continuation on the same connection.
    result = call("batch", stop_on_error=False, steps=[
        {"tool": "transform", "args": {"name": "Absent"}}, {"tool": "list_objects"}])
    assert not result["isError"] and "1 ok list_objects" in result["content"][0]["text"], result
    for stop in (False, True):
        result = call("batch", stop_on_error=stop, steps=[
            {"tool": "add_primitive", "args": {"name": "First", "kind": "cube"}},
            {"tool": "batch", "args": {"steps": [{"tool": "list_objects"}]}},
            {"tool": "add_primitive", "args": {"name": "Last", "kind": "cube"}},
        ])
        assert result["isError"] and inventory() == before, (stop, result, inventory())
    scene = bpy.context.scene
    scene.cycles.device = "GPU"
    assert not call("gp_new", name="Sketch")["isError"]
    image = bpy.data.images.new("Frame", width=8, height=8)
    image.filepath_raw = str(Path(ws) / "frame.png")
    image.file_format = "PNG"
    image.save()
    clip = bpy.data.movieclips.load(image.filepath_raw)
    before = inventory()
    for name, args in {
        "blender_status": {}, "list_objects": {}, "list_workspace": {}, "vse_info": {},
        "describe": {"target": "scene/cycles", "props": ["device"]},
        "mesh_info": {"object": "BeforeStop"}, "uv_info": {"object": "BeforeStop"},
        "physics_info": {}, "track_info": {"clip": clip.name}, "anim_info": {},
        "gp_info": {"object": "Sketch"},
    }.items():
        result = call(name, **args)
        assert not result["isError"], (name, result)
        if name == "describe":
            assert json.loads(result["content"][0]["text"])["props"]["device"]["value"] == "GPU"
        assert scene.cycles.device == "GPU" and inventory() == before, name
    assert not call("gpu_info", prefer="cpu")["isError"] and scene.cycles.device == "CPU"
    listener = live._state["thread"]
    live.stop()
    listener.join(3)
    assert not listener.is_alive(), "Stop left the idle client connected"
finally:
    live.stop()
    p.stdin.close()
    assert p.wait(timeout=5) == 0
print("live Stop, restart, nested batches, read-only inventory and device selection checked")
