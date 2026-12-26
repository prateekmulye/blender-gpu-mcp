"""Live (GUI) mode for the GPU MCP Bridge add-on."""

from functools import partial
import json
import os
import queue
import socket
import sys
import threading
import time
import traceback

import bpy

from . import VERSION, answers, bridge, darkroom, hands, ops, watch

LINGER = 0.005  # seconds

_state = {"server": None}
_ending = []  # what the last session was still doing when it was stopped: a render that is about to end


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


def _pump(*session):
    """A fault in one round must not end the timer, or nobody would ever get an answer again."""
    try:
        return _round(*session)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        darkroom.hush()
        return 0.1


def _round(jobs, stop, held, doing):
    """Timer on the main thread: run queued requests (bpy is not thread-safe). `doing` is one that waits for a render."""
    more = False
    hands.glance()
    if doing:
        if not _turn(doing):
            return 0.02
        more = True
    while not stop.is_set():
        try:
            if not held:
                # One call of the assistant is a few requests (look, change, save). Staying here for a moment
                # answers them together, instead of drawing the whole window between each two.
                held.append(jobs.get(timeout=LINGER) if more else jobs.get_nowait())
        except queue.Empty:
            return 0.004 if time.monotonic() - _state.get("last", 0) < 0.5 else 0.01
        if not watch.is_ready():
            return 0.03
        # The artist comes first, and the live view says what comes next before it happens.
        wait = hands.wait(held[0][0])
        if not wait:
            early = darkroom.expect(held[0][0])
            wait = watch.hold(held[0][0])
            if early and not wait:
                return 0.0
        if wait:
            return wait
        req, box, done, conn = held.pop()
        began = time.monotonic()
        why = hands.begin(req)
        doing.append((req, box, done, darkroom.Work(_refused(req, why) if why else bridge.steps(req, conn)), began))
        if not _turn(doing):
            return 0.02
        more = True
        if bpy.context.window is None and not bpy.app.background:
            return 0  # a file was opened: only a new round of Blender's own loop has a window again
    return None


def _refused(req, why):
    return {"id": req.get("id"), "ok": False, "error": why}
    yield  # an answer like any other, without a render


def _turn(doing):
    """Run the request on. True once it was answered, False while Blender renders something for it."""
    req, box, done, work, began = doing[0]
    began = began if work.shot is None else time.monotonic()  # Blender's own work went on during a render
    reply = work.turn()
    if reply is None:
        return False
    doing.clear()
    if reply.get("id") is None and isinstance(req, dict):
        reply["id"] = req.get("id")
    try:
        call = hands.end(req, reply)
        answers.heard(req, reply)
        watch.end(req, reply, call, time.monotonic() - began)
    finally:
        _state["last"] = time.monotonic()
        box.append(reply)
        done.set()
    return True


def _note():
    """Tells a server that starts later in the same workspace that this Blender is open."""
    return os.path.join(ops.WORKSPACE, ".bgmcp", "open.json")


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
        session["served"] = True
        _client(conn, token, session)  # one client at a time
        session["client"] = None


def has_client():
    return _state.get("client") is not None


def had_client():
    return bool(_state.get("served"))


def start(port, workspace, token=None):
    """Serve this Blender. A server that started it itself gives its own token. Returns the port."""
    global _state
    if _state["server"]:
        raise RuntimeError("The bridge is already running.")
    if _ending:
        raise RuntimeError("The last render is still ending. Esc in Blender's window ends it at once. Then try again.")
    own, token = token is not None, token or read_token()
    if not token:
        raise RuntimeError("No valid token. Run `blender-gpu-mcp token` in a terminal first.")
    if not workspace or not os.path.isdir(workspace):
        raise RuntimeError("Pick an existing workspace folder first.")
    bridge.configure(os.path.realpath(workspace))
    server = bridge.listen(port)
    server.settimeout(0.5)
    # A late client or timer must never see a later session's queue.
    _state = {"server": server, "jobs": queue.Queue(), "stop": threading.Event()}
    doing = []
    pump = partial(_pump, _state["jobs"], _state["stop"], [], doing)
    t = threading.Thread(target=_accept_loop, args=(_state, token), daemon=True)
    _state.update(thread=t, pump=pump, doing=doing)
    try:
        bpy.app.timers.register(pump, persistent=True)
        t.start()
        hands.start(own)
        answers.register()
        darkroom.register()
        os.makedirs(os.path.dirname(_note()), exist_ok=True)
        with open(_note(), "w", encoding="utf-8") as f:
            json.dump({"port": server.getsockname()[1], "own": own, "code": os.path.dirname(os.path.realpath(__file__))}, f)
    except Exception:
        stop()
        raise
    return server.getsockname()[1]


def stop():
    global _state, _ending
    if not _state["server"]:
        return
    session, _state = _state, {"server": None}
    session["stop"].set()
    _ending = session["doing"]
    if not session["doing"]:
        darkroom.hush()
    session["server"].close()
    hands.stop()
    if ops.WORKSPACE and os.path.exists(_note()):
        os.remove(_note())
    conn = session.get("client")
    if conn:
        try:
            conn.shutdown(socket.SHUT_RDWR)  # wake a blocked read, including authentication
        except OSError:
            pass  # already disconnected
    # A render that is under way ends first, and the scene gets its own settings back. Then the timer ends by itself.
    if not session["doing"] and bpy.app.timers.is_registered(session["pump"]):
        bpy.app.timers.unregister(session["pump"])
    try:
        while True:
            _, _, done, _ = session["jobs"].get_nowait()
            done.set()
    except queue.Empty:
        pass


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


class BGMCP_OT_live_view(bpy.types.Operator):
    bl_idname = "bgmcp.live_view"
    bl_label = "Open live view"
    bl_description = "A window for a second screen that follows what the assistant builds"

    def execute(self, context):
        if watch.is_open():
            watch.close()
        else:
            watch.open_view()
        return {"FINISHED"}


class BGMCP_PT_panel(bpy.types.Panel):
    bl_label = "GPU MCP Bridge"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = answers.TAB
    bl_order = 9

    def draw(self, context):
        p = _prefs(context)
        col = self.layout.column()
        col.prop(p, "workspace")
        col.prop(p, "port")
        if _state["server"]:
            col.label(text="Running (127.0.0.1 only)", icon="CHECKMARK")
            col.operator("bgmcp.live_view", text="Close live view" if watch.is_open() else "Open live view", icon="HIDE_OFF")
            col.operator("bgmcp.bridge_stop")
        else:
            col.operator("bgmcp.bridge_start")


CLASSES = (BgmcpPrefs, BGMCP_OT_start, BGMCP_OT_stop, BGMCP_OT_live_view, BGMCP_PT_panel)


def register():
    answers.register()
    darkroom.register()
    for c in CLASSES:
        bpy.utils.register_class(c)


def unregister():
    watch.close()
    stop()
    darkroom.unregister()
    answers.unregister()
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
