"""Loopback-only, token-authenticated request handling for the GPU MCP bridge.

Wire format: one JSON object per line (UTF-8, at most MAX_LINE bytes including LF).
The first line from the client must be {"auth": "<token>"}. After that each
line is {"id": int, "op": str, "args": {...}} and each answer is
{"id": int, "ok": bool, "result"|"error": ...}. While a long operation runs
the bridge may send {"id": int, "progress": str} lines before the answer.

No network access other than the loopback socket. No telemetry.
"""

import hmac
import json
import os
import select
import socket
import traceback

import bpy

from . import linked, ops, outputs, seen

PROTOCOL = 1
MAX_LINE = 1 << 20  # 1 MiB
HOST = "127.0.0.1"
OPENS = ("open_blend", "session_load")  # what is in the file then was not made by this call


def configure(workspace):
    ops.WORKSPACE = workspace
    from . import ops_session
    ops_session.install_handlers()


def check_token(expected, given):
    if not isinstance(given, str) or not expected:
        return False
    return hmac.compare_digest(expected.encode(), given.encode())


def handle(req, conn=None):
    """Run one request on the calling (main) thread. Never raises."""
    return ops.finish(steps(req, conn))


def steps(req, conn=None):
    """The same by steps (ops.by_steps): stops wherever the request wants something rendered.

    With conn, progress lines for this request go to that client."""
    rid = req.get("id") if isinstance(req, dict) else None
    if conn is not None:
        ops.PROGRESS = lambda msg: send(conn, {"id": rid, "progress": msg})
        ops.ASKER_GONE = lambda: _halted(conn)
    outputs.WROTE.clear()
    out = yield from _answer(rid, req)
    if outputs.WROTE:
        out["wrote"] = outputs.wrote()
    return out


def _answer(rid, req):
    try:
        if not isinstance(req, dict):
            raise ops.OpError("request must be an object")
        op = req.get("op")
        args = req.get("args") or {}
        if not isinstance(args, dict):
            raise ops.OpError("args must be an object")
        fn = ops.OPS.get(op)
        if fn is None:
            raise ops.OpError(f"unknown operation {op!r}")
        # Blender updates world positions lazily: without this, an operation right
        # after a move reads (and builds on) where the object was before. Calls that
        # read nothing of the kind leave it to the next one that does: in a scene of
        # a thousand objects each refresh takes 2 ms.
        if bpy.context.view_layer is not None and ops.reads_scene(op, args):
            bpy.context.view_layer.update()
        before, absent = linked.look(), seen.missing()
        result = fn(args) if not hasattr(fn, "steps") else (yield from fn.steps(args))
        if op in OPENS:
            seen.missing(anew=True)
        elif absent:
            seen.made(absent)
        lost = linked.changed(before)
        if lost:
            raise ops.OpError(linked.refusal(lost))
        return {"id": rid, "ok": True, "result": result}
    except ops.OpError as e:
        return {"id": rid, "ok": False, "error": str(e), **({"stopped": True} if getattr(e, "ask", False) else {})}
    except Exception as e:  # noqa: BLE001 - report, keep serving
        return {"id": rid, "ok": False, "error": f"{type(e).__name__}: {e}",
                "trace": traceback.format_exc(limit=4)}
    finally:
        ops.PROGRESS = ops.ASKER_GONE = None


def _halted(conn):
    """Why the work should end at the next safe point, or None."""
    if os.path.exists(os.path.join(ops.WORKSPACE, ".bgmcp", "stop")):
        return "stopped as asked"
    return "whoever asked for this has disconnected" if _closed(conn) else None


def _closed(conn):
    """True when the other end has hung up. Reads nothing."""
    try:
        return bool(select.select([conn], [], [], 0)[0]) and conn.recv(1, socket.MSG_PEEK) == b""
    except (OSError, ValueError):
        return True


def listen(port):
    """Bind the loopback socket. Port 0 picks a free port."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind((HOST, port))
    s.listen(1)
    return s


class LineReader:
    def __init__(self, conn):
        self.conn = conn
        self.buf = b""

    def readline(self):
        while b"\n" not in self.buf:
            if len(self.buf) >= MAX_LINE:
                raise ValueError("line too long")
            chunk = self.conn.recv(min(65536, MAX_LINE - len(self.buf)))
            if not chunk:
                return None
            self.buf += chunk
        line, self.buf = self.buf.split(b"\n", 1)
        return line


def _line(obj):
    return json.dumps(obj, separators=(",", ":"), allow_nan=False).encode() + b"\n"


def send(conn, obj):
    try:
        line = _line(obj)
    except (TypeError, ValueError, RecursionError):
        error = "Blender reply could not be encoded as JSON."
    else:
        if len(line) <= MAX_LINE:
            conn.sendall(line)
            return
        error = "Blender reply exceeds 1 MiB."
    # Never echo an oversized or invalid ID in the fallback.
    rid = obj.get("id")
    if type(rid) is not int or not 0 <= rid < 1 << 64:
        rid = None
    conn.sendall(_line({"id": rid, "ok": False, "error": error +
                        " Changes may already have been applied. Inspect the scene before retrying."}))


def authenticate(conn, reader, token, version):
    line = reader.readline()
    if line is None:
        return False
    try:
        msg = json.loads(line)
    except ValueError:
        msg = {}
    if not check_token(token, msg.get("auth") if isinstance(msg, dict) else None):
        send(conn, {"ok": False, "error": "unauthorized"})
        return False
    send(conn, {"ok": True, "hello": {"protocol": PROTOCOL, "bridge": version,
                                      "blender": ops.bpy.app.version_string}})
    return True


def serve_blocking(server, token, version):
    """Headless mode: one client at a time on the main thread, until it disconnects."""
    while True:
        conn, _ = server.accept()
        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        reader = LineReader(conn)
        try:
            if not authenticate(conn, reader, token, version):
                continue
            while True:
                line = reader.readline()
                if line is None:
                    break
                try:
                    req = json.loads(line)
                except ValueError:
                    send(conn, {"id": None, "ok": False, "error": "invalid JSON"})
                    continue
                if isinstance(req, dict) and req.get("op") == "shutdown":
                    send(conn, {"id": req.get("id"), "ok": True, "result": {"bye": True}})
                    return
                send(conn, handle(req, conn))
        except (OSError, ValueError):
            pass
        finally:
            conn.close()
        return  # headless sessions serve one client, then exit
