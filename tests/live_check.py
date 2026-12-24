"""Live mode with a real Blender window: progress, checkpoints (file loads from
the add-on's timer), the heartbeat, and reconnecting after Blender restarts.

    python3 tests/live_check.py target/debug/blender-gpu-mcp /Applications/Blender.app/Contents/MacOS/Blender OUT_DIR

Without the second argument it opens the Blender that BLENDER_PATH names. On a
machine with no screen, put `xvfb-run -a` in front.

Opens Blender windows (factory settings, a throwaway HOME, so your own token,
preferences and add-ons are untouched). Standard library only.
"""
# proof: {exe} {ws}
import json, os, shutil, socket, subprocess, sys, time


def _safe_out(p):
    """Refuse to wipe anything but a fresh folder under the temp dir."""
    import tempfile
    p = os.path.realpath(p)
    tmp = os.path.realpath(tempfile.gettempdir())
    ok = p.startswith(tmp + os.sep) or p.startswith("/tmp/") or p.startswith("/private/tmp/")
    if not ok or p in (tmp, "/tmp", "/private/tmp"):
        sys.exit(f"refusing to use {p!r}: pass a new folder under {tmp}")
    return p


exe, blender, out = sys.argv[1], sys.argv[2] if len(sys.argv) > 3 else os.environ["BLENDER_PATH"], _safe_out(sys.argv[-1])
shutil.rmtree(out, ignore_errors=True)
home, ws = os.path.join(out, "home"), os.path.join(out, "ws")
os.makedirs(home)
os.makedirs(ws)
env = dict(os.environ, HOME=home, XDG_CONFIG_HOME=os.path.join(home, ".config"))
subprocess.run([exe, "token"], env=env, check=True)
bridge_dir = subprocess.run([exe, "bridge-path"], env=env, check=True, capture_output=True, text=True).stdout.strip()
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]

START = f"""
import bpy, os, sys
bpy.data.objects["Cube"].name = "Vase"  # work of the artist, in no file
no_room = {os.path.join(ws, "no-room")!r}
sys.path.insert(0, {os.path.dirname(bridge_dir)!r})
from gpu_mcp_bridge import live
from gpu_mcp_bridge import ops
save = ops.save_copy
def full_disk(*args, **more):
    if os.path.exists(no_room):
        raise OSError("No space left on device")
    return save(*args, **more)
ops.save_copy = full_disk
live.start({port}, {ws!r})
print("LIVE BRIDGE UP", flush=True)
"""


def open_blender():
    drawn = ["--gpu-backend", "opengl"] if sys.platform == "linux" else []  # software Vulkan runs out of memory maps, see in_window.py
    b = subprocess.Popen([blender, "--factory-startup", *drawn, "--python-expr", START], env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    for line in b.stdout:
        if "LIVE BRIDGE UP" in line:
            return b
    raise SystemExit("Blender did not start the live bridge")


class Server:
    def __init__(self):
        self.p = subprocess.Popen([exe, "serve", "--toolsets", "core,editable,precision", "--live", "--port", str(port), "--workspace", ws],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env)
        self.n, self.notes = 0, []
        self.rpc("initialize", {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "live", "version": "0"}})

    def rpc(self, method, params=None):
        self.n += 1
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params or {}}) + "\n")
        self.p.stdin.flush()
        while True:
            m = json.loads(self.p.stdout.readline())
            if m.get("id") == self.n:
                return m
            self.notes.append(m)

    def tool(self, tool_name, ok=True, progress=None, **args):
        params = {"name": tool_name, "arguments": args}
        if progress:
            params["_meta"] = {"progressToken": progress}
        r = self.rpc("tools/call", params)["result"]
        text = r["content"][0]["text"]
        if r["isError"] == ok:
            raise SystemExit(f"{tool_name}: expected {'success' if ok else 'error'}, got: {text[:800]}")
        print(f"{'ok ' if ok else 'err'} {tool_name}: {text.splitlines()[0][:150]}")
        return text

    def objects(self):
        return sorted(o["name"] for o in json.loads(self.tool("list_objects").split("\n")[-1])["objects"])


t0 = time.time()
b = open_blender()
s = Server()

# The first change in a Blender that the artist opened: there is a way back, or it is not made.
open(os.path.join(ws, "no-room"), "w").close()
err = s.tool("delete_object", ok=False, name="Vase")
assert "nothing was changed" in err and "No space left" in err and "Vase" in s.objects(), err
err = s.tool("precise_model", ok=False, code="Vase = box(9, 9, 9)", place=True)  # it would take the place of the artist's Vase
assert "nothing was changed" in err, err
s.tool("render", output="renders/first.png", engine="eevee", width=64, height=64, samples=1)  # pictures need no way back
os.remove(os.path.join(ws, "no-room"))
s.tool("delete_object", name="Vase")
assert "Vase" not in s.objects()
s.tool("checkpoint", action="undo")
assert "Vase" in s.objects(), "the first delete in the artist's own Blender could not be undone"

s.tool("reset_scene")
s.tool("add_primitive", kind="cube", name="Crate", size=1)
assert os.path.isfile(os.path.join(ws, ".bgmcp/autosave.blend")), "live mode autosaves a copy"
s.tool("checkpoint", action="save", name="one-crate")
s.tool("add_primitive", kind="uv_sphere", name="Ball", size=0.5, location=[2, 0, 0])
text = s.tool("checkpoint", action="restore", name="one-crate")
assert "_before_restore" in text, text
assert s.objects() == ["Crate"], s.objects()
s.tool("checkpoint", action="restore", name="autosave")  # the copy saved after the restore
assert s.objects() == ["Crate"], s.objects()
err = s.tool("batch", ok=False, atomic=True, steps=[
    {"tool": "add_primitive", "args": {"kind": "cone", "name": "Cone"}},
    {"tool": "transform", "args": {"name": "Nope", "location": [0, 0, 1]}}])
assert "rolled back" in err and s.objects() == ["Crate"], err
s.notes.clear()
s.tool("set_camera", location=[4, -4, 3], target=[0, 0, 0])
s.tool("render", progress="r1", output="renders/live.png", engine="eevee", width=128, height=128, samples=4)
assert any(m.get("method") == "notifications/progress" for m in s.notes), s.notes
with open(os.path.join(ws, ".bgmcp/autosave.blend"), "rb") as f:
    assert b"TEST" not in f.read(4096), "a preview picture was drawn for a save nobody looks at"  # it stops the window, for a minute in a big scene
st = json.load(open(os.path.join(ws, ".preview/status.json")))
assert st["state"] == "done", st

# Blender quits and comes back: the server reconnects and says so; the open
# scene is never replaced on its own.
b.terminate()
b.wait(timeout=60)
b = open_blender()
text = s.tool("list_objects")
assert "Reconnected to the open Blender" in text, text
s.tool("checkpoint", action="restore", name="autosave")
assert "Crate" in s.objects()

# A file saved in the middle of an edit: the edit is finished in the window it opens in, and the server can go on.
HALF = f"""
import bpy, bmesh
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.mesh.primitive_cube_add(); bpy.context.object.name = "Half done"; bpy.ops.object.mode_set(mode="EDIT")
m = bpy.context.object.data; b = bmesh.from_edit_mesh(m); b.verts.ensure_lookup_table()
for v in b.verts: v.co.z += 5
bmesh.update_edit_mesh(m)
bpy.ops.wm.save_as_mainfile(filepath={os.path.join(ws, "half.blend")!r})
"""
subprocess.run([blender, "-b", "--factory-startup", "--python-exit-code", "1", "--python-expr", HALF], env=env, check=True, stdout=subprocess.DEVNULL)
opened = json.loads(s.tool("open_blend", path="half.blend", discard=True))
assert opened["was_open_for_editing"] == ["Half done"], opened
seen = json.loads(s.tool("list_objects"))["objects"]
assert [round(v, 3) for v in seen[0]["location"]] == [0, 0, 0] and "Half done" == seen[0]["name"], seen
s.tool("transform", name="Half done", location=[1, 0, 0])  # and it can be changed after that
s.p.stdin.close()
s.p.wait(timeout=30)
b.terminate()
print(f"LIVE CHECK PASS in {time.time() - t0:.1f} s")
