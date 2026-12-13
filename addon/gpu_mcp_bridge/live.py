"""Live (GUI) mode for the GPU MCP Bridge add-on."""

import json
import os
import queue
import socket
import sys
import threading

import bpy

from . import VERSION, bridge

_state = {"server": None, "thread": None, "stop": None}
_jobs = queue.Queue()


def token_path():
    """Must match blender-gpu-mcp's token path (src/config.rs)."""
    if sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    elif sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.expanduser("~\\AppData\\Roaming")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "blender-gpu-mcp", "token")


def read_token():
    p = token_path()
    try:
        st = os.stat(p)
    except OSError:
        return None
    if sys.platform != "win32" and st.st_mode & 0o077:
        return None  # refuse a token file others can read
    with open(p, encoding="utf-8") as f:
        t = f.read().strip()
    return t if len(t) >= 32 else None


def _pump():
    """Timer on the main thread: run queued requests (bpy is not thread-safe)."""
    try:
        while True:
            req, box, done = _jobs.get_nowait()
            box.append(bridge.handle(req))
            done.set()
    except queue.Empty:
        pass
    return 0.05 if _state["server"] else None


def _client(conn, token, stop):
    reader = bridge.LineReader(conn)
    try:
        if not bridge.authenticate(conn, reader, token, VERSION):
            return
        while not stop.is_set():
            line = reader.readline()
            if line is None:
                return
            try:
                req = json.loads(line)
            except ValueError:
                bridge.send(conn, {"id": None, "ok": False, "error": "invalid JSON"})
                continue
            if isinstance(req, dict) and req.get("op") == "shutdown":
                bridge.send(conn, {"id": req.get("id"), "ok": True, "result": {"bye": True}})
                return
            box, done = [], threading.Event()
            _jobs.put((req, box, done))
            while not done.wait(0.5):
                if stop.is_set():
                    return
            bridge.send(conn, box[0])
    except (OSError, ValueError):
        pass
    finally:
        conn.close()


def _accept_loop(server, token, stop):
    server.settimeout(0.5)
    while not stop.is_set():
        try:
            conn, _ = server.accept()
        except socket.timeout:
            continue
        except OSError:
            return
        conn.settimeout(None)
        _client(conn, token, stop)  # one client at a time


def start(port, workspace):
    token = read_token()
    if not token:
        raise RuntimeError("No valid token. Run `blender-gpu-mcp token` in a terminal first.")
    if not workspace or not os.path.isdir(workspace):
        raise RuntimeError("Pick an existing workspace folder first.")
    bridge.configure(os.path.realpath(workspace))
    server = bridge.listen(port)
    stop = threading.Event()
    t = threading.Thread(target=_accept_loop, args=(server, token, stop), daemon=True)
    _state.update(server=server, thread=t, stop=stop)
    t.start()
    bpy.app.timers.register(_pump, persistent=True)


def stop():
    if _state["stop"]:
        _state["stop"].set()
    if _state["server"]:
        _state["server"].close()
    _state.update(server=None, thread=None, stop=None)


class BgmcpPrefs(bpy.types.AddonPreferences):
    bl_idname = __package__

    port: bpy.props.IntProperty(name="Port", default=9876, min=1024, max=65535)
    workspace: bpy.props.StringProperty(name="Workspace", subtype="DIR_PATH",
                                        default=os.path.expanduser("~/BlenderAssets"))

    def draw(self, context):
        self.layout.prop(self, "port")
        self.layout.prop(self, "workspace")
        self.layout.label(text=f"Token file: {token_path()}")


def _prefs(context):
    return context.preferences.addons[__package__].preferences


class BGMCP_OT_start(bpy.types.Operator):
    bl_idname = "bgmcp.bridge_start"
    bl_label = "Start bridge"

    def execute(self, context):
        p = _prefs(context)
        try:
            start(p.port, bpy.path.abspath(p.workspace))
        except (RuntimeError, OSError) as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        self.report({"INFO"}, f"GPU MCP bridge on 127.0.0.1:{p.port}")
        return {"FINISHED"}


class BGMCP_OT_stop(bpy.types.Operator):
    bl_idname = "bgmcp.bridge_stop"
    bl_label = "Stop bridge"

    def execute(self, context):
        stop()
        return {"FINISHED"}


class BGMCP_PT_panel(bpy.types.Panel):
    bl_label = "GPU MCP Bridge"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "GPU MCP"

    def draw(self, context):
        p = _prefs(context)
        col = self.layout.column()
        col.prop(p, "workspace")
        col.prop(p, "port")
        if _state["server"]:
            col.label(text="Running (127.0.0.1 only)", icon="CHECKMARK")
            col.operator("bgmcp.bridge_stop")
        else:
            col.operator("bgmcp.bridge_start")


CLASSES = (BgmcpPrefs, BGMCP_OT_start, BGMCP_OT_stop, BGMCP_PT_panel)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)


def unregister():
    stop()
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
