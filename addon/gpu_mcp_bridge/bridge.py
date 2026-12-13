"""Loopback-only, token-authenticated request handling for the GPU MCP bridge.

Wire format: one JSON object per line (UTF-8, at most MAX_LINE bytes).
The first line from the client must be {"auth": "<token>"}. After that each
line is {"id": int, "op": str, "args": {...}} and each answer is
{"id": int, "ok": bool, "result"|"error": ...}.

No network access other than the loopback socket. No telemetry.
"""

import hmac
import json
import socket
import traceback

from . import ops

PROTOCOL = 1
MAX_LINE = 1 << 20  # 1 MiB
HOST = "127.0.0.1"


def configure(workspace):
    ops.WORKSPACE = workspace


def check_token(expected, given):
    if not isinstance(given, str) or not expected:
        return False
    return hmac.compare_digest(expected.encode(), given.encode())


def handle(req):
    """Run one request on the calling (main) thread. Never raises."""
    rid = req.get("id") if isinstance(req, dict) else None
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
        return {"id": rid, "ok": True, "result": fn(args)}
    except ops.OpError as e:
        return {"id": rid, "ok": False, "error": str(e)}
    except Exception as e:  # noqa: BLE001 - report, keep serving
        return {"id": rid, "ok": False, "error": f"{type(e).__name__}: {e}",
                "trace": traceback.format_exc(limit=4)}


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
            if len(self.buf) > MAX_LINE:
                raise ValueError("line too long")
            chunk = self.conn.recv(65536)
            if not chunk:
                return None
            self.buf += chunk
        line, self.buf = self.buf.split(b"\n", 1)
        if len(line) > MAX_LINE:
            raise ValueError("line too long")
        return line


def send(conn, obj):
    conn.sendall(json.dumps(obj, separators=(",", ":")).encode() + b"\n")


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
                send(conn, handle(req))
        except (OSError, ValueError):
            pass
        finally:
            conn.close()
        return  # headless sessions serve one client, then exit
