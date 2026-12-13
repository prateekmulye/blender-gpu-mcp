"""Headless entry point, started by the blender-gpu-mcp server:

    blender --background --factory-startup --python-exit-code 1 \
        --python headless.py -- --workspace DIR

The token arrives in the BGMCP_TOKEN environment variable (never on the
command line, where other processes could read it). The bridge listens on a
free loopback port and prints "BGMCP_READY <port>" once it is ready.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gpu_mcp_bridge import VERSION, bridge  # noqa: E402


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if len(argv) != 2 or argv[0] != "--workspace":
        print("usage: headless.py -- --workspace DIR", file=sys.stderr)
        sys.exit(2)
    workspace = os.path.realpath(argv[1])
    token = os.environ.pop("BGMCP_TOKEN", "")
    if len(token) < 32:
        print("BGMCP_TOKEN missing or too short", file=sys.stderr)
        sys.exit(2)
    bridge.configure(workspace)
    server = bridge.listen(0)
    print(f"BGMCP_READY {server.getsockname()[1]}", flush=True)
    try:
        bridge.serve_blocking(server, token, VERSION)
    finally:
        server.close()


main()
