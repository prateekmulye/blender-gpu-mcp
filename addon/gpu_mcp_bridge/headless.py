"""Headless entry point, started by the blender-gpu-mcp server:

    blender --background --factory-startup --python-exit-code 1 \
        --python headless.py -- --workspace DIR

The token arrives in the BGMCP_TOKEN environment variable (never on the
command line, where other processes could read it). The bridge listens on a
free loopback port and prints "BGMCP_READY <port>" once it is ready.

With --window after DIR (and without --background) the same Blender has a window that
shows the work as it happens. It stays open when the server has gone.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gpu_mcp_bridge import VERSION, bridge  # noqa: E402


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    window = argv[2:] == ["--window"]
    if len(argv) != 2 + window or argv[0] != "--workspace":
        print("usage: headless.py -- --workspace DIR [--window]", file=sys.stderr)
        sys.exit(2)
    workspace = os.path.realpath(argv[1])
    token = os.environ.pop("BGMCP_TOKEN", "")
    if len(token) < 32:
        print("BGMCP_TOKEN missing or too short", file=sys.stderr)
        sys.exit(2)
    if window:
        return show(workspace, token)
    bridge.configure(workspace)
    server = bridge.listen(0)
    print(f"BGMCP_READY {server.getsockname()[1]}", flush=True)
    try:
        bridge.serve_blocking(server, token, VERSION)
    finally:
        server.close()


class _Heard:
    """What Blender and its add-ons print. The server reads it, and the window outlives the server."""

    def __init__(self, out):
        self.out = out

    def write(self, text):
        try:
            return self.out.write(text)
        except (OSError, ValueError):
            return len(text)

    def flush(self):
        try:
            self.out.flush()
        except (OSError, ValueError):
            pass

    def __getattr__(self, name):
        return getattr(self.out, name)


def show(workspace, token):
    import signal

    import bpy
    from gpu_mcp_bridge import live, watch

    if hasattr(signal, "SIGPIPE"):
        signal.signal(signal.SIGPIPE, signal.SIG_IGN)  # the server, which reads our output, may end first
    sys.stdout, sys.stderr = _Heard(sys.stdout), _Heard(sys.stderr)
    view = bpy.context.preferences.view
    view.show_splash = False
    bpy.context.preferences.use_preferences_save = False  # these are not the person's own preferences
    watch.open_view(own=True)
    port = live.start(0, workspace, token)
    print(f"BGMCP_READY {port}", flush=True)


main()
