"""Live (GUI) mode for the Bevel Bridge add-on."""

from functools import partial
import json
import os
import queue
import socket
import sys
import threading

import bpy

from . import VERSION, bridge

_state = {"server": None}


def token_path():
    """Must match Bevel's token path (src/config.rs)."""
    if sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    elif sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.expanduser("~\\AppData\\Roaming")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    new, old = (os.path.join(base, app, "token") for app in ("bevel", "blender-gpu-mcp"))
    # A token made before the rename stays where it is, so both sides keep finding the same one.
    return old if os.path.isfile(old) and not os.path.isfile(new) else new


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


def _pump(jobs, stop):
    """Timer on the main thread: run queued requests (bpy is not thread-safe)."""
    while not stop.is_set():
        try:
            req, box, done, conn = jobs.get_nowait()
        except queue.Empty:
            return 0.05
        box.append(bridge.handle(req, conn))
        done.set()
    return None


def _client(conn, token, session):
    stop = session["stop"]
    reader = bridge.LineReader(conn)
    try:
        if stop.is_set() or not bridge.authenticate(conn, reader, token, VERSION):
            return
        while not stop.is_set():
            line = reader.readline()
            if line is None or stop.is_set():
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
            session["jobs"].put((req, box, done, conn))
            while not done.wait(0.5):
                if stop.is_set():
                    return
            if not stop.is_set():
                bridge.send(conn, box[0])
    except (OSError, ValueError):
        pass
    finally:
        conn.close()


def _accept_loop(session, token):
    server, stop = session["server"], session["stop"]
    while not stop.is_set():
        try:
            conn, _ = server.accept()
        except socket.timeout:
            continue
        except OSError:
            return
        conn.settimeout(None)
        session["client"] = conn
        _client(conn, token, session)  # one client at a time
        session["client"] = None


def start(port, workspace):
    global _state
    if _state["server"]:
        raise RuntimeError("The bridge is already running.")
    token = read_token()
    if not token:
        raise RuntimeError("No valid token. Run `bevel token` in a terminal first.")
    if not workspace or not os.path.isdir(workspace):
        raise RuntimeError("Pick an existing workspace folder first.")
    bridge.configure(os.path.realpath(workspace))
    server = bridge.listen(port)
    server.settimeout(0.5)
    # A late client or timer must never see a later session's queue.
    _state = {"server": server, "jobs": queue.Queue(), "stop": threading.Event()}
    pump = partial(_pump, _state["jobs"], _state["stop"])
    t = threading.Thread(target=_accept_loop, args=(_state, token), daemon=True)
    _state.update(thread=t, pump=pump)
    try:
        bpy.app.timers.register(pump, persistent=True)
        t.start()
    except Exception:
        stop()
        raise


def stop():
    global _state
    if not _state["server"]:
        return
    session, _state = _state, {"server": None}
    session["stop"].set()
    session["server"].close()
    conn = session.get("client")
    if conn:
        try:
            conn.shutdown(socket.SHUT_RDWR)  # wake a blocked read, including authentication
        except OSError:
            pass  # already disconnected
    if bpy.app.timers.is_registered(session["pump"]):
        bpy.app.timers.unregister(session["pump"])
    try:
        while True:
            _, _, done, _ = session["jobs"].get_nowait()
            done.set()
    except queue.Empty:
        pass


class BevelPrefs(bpy.types.AddonPreferences):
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


class BEVEL_OT_start(bpy.types.Operator):
    bl_idname = "bevel.bridge_start"
    bl_label = "Start bridge"

    def execute(self, context):
        p = _prefs(context)
        try:
            start(p.port, bpy.path.abspath(p.workspace))
        except (RuntimeError, OSError) as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        self.report({"INFO"}, f"Bevel bridge on 127.0.0.1:{p.port}")
        return {"FINISHED"}


class BEVEL_OT_stop(bpy.types.Operator):
    bl_idname = "bevel.bridge_stop"
    bl_label = "Stop bridge"

    def execute(self, context):
        stop()
        return {"FINISHED"}


class BEVEL_PT_panel(bpy.types.Panel):
    bl_label = "Bevel Bridge"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Bevel"

    def draw(self, context):
        p = _prefs(context)
        col = self.layout.column()
        col.prop(p, "workspace")
        col.prop(p, "port")
        if _state["server"]:
            col.label(text="Running (127.0.0.1 only)", icon="CHECKMARK")
            col.operator("bevel.bridge_stop")
        else:
            col.operator("bevel.bridge_start")


CLASSES = (BevelPrefs, BEVEL_OT_start, BEVEL_OT_stop, BEVEL_PT_panel)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)


def unregister():
    stop()
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
