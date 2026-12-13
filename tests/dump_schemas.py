"""Write every tool's input schema (all toolsets on) to a JSON file, for skills_check.py --schemas.

    BLENDER_PATH=... python3 tests/dump_schemas.py target/debug/blender-gpu-mcp OUT.json
"""
import json
import subprocess
import sys
import tempfile

exe, out = sys.argv[1], sys.argv[2]
with tempfile.TemporaryDirectory() as ws:
    p = subprocess.Popen([exe, "serve", "--workspace", ws, "--toolsets", "all"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

    def rpc(i, method, params):
        p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": params}) + "\n")
        p.stdin.flush()
        while True:
            m = json.loads(p.stdout.readline())
            if m.get("id") == i:
                return m

    rpc(1, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "dump", "version": "0"}})
    tools = rpc(2, "tools/list", {})["result"]["tools"]
    p.stdin.close()
    p.wait(timeout=30)
json.dump(tools, open(out, "w"), indent=1)
print(f"{len(tools)} tool schemas -> {out}")
