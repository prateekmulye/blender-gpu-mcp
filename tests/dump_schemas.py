"""Write every tool's input schema (all toolsets on) to a JSON file, for skills_check.py --schemas,
and each tool's toolset to OUT with .toolsets.json in place of .json, for agent_tools.py --check.

    BLENDER_PATH=... python3 tests/dump_schemas.py target/debug/blender-gpu-mcp OUT.json
"""
import json
import subprocess
import sys
import tempfile

exe, out = sys.argv[1], sys.argv[2]


def list_tools(toolsets):
    """tools/list with only these toolsets on; with "core", also the names of every toolset."""
    with tempfile.TemporaryDirectory() as ws:
        p = subprocess.Popen([exe, "serve", "--workspace", ws, "--toolsets", toolsets],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

        def rpc(i, method, params):
            p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": params}) + "\n")
            p.stdin.flush()
            while True:
                m = json.loads(p.stdout.readline())
                if m.get("id") == i:
                    return m

        rpc(1, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "dump", "version": "0"}})
        tools = rpc(2, "tools/list", {})["result"]["tools"]
        names = None
        if toolsets == "core":
            reply = rpc(3, "tools/call", {"name": "toolsets", "arguments": {}})["result"]["content"][0]["text"]
            names = [t["name"] for t in json.loads(reply)["toolsets"]]
        p.stdin.close()
        p.wait(timeout=30)
        return tools, names


tools, _ = list_tools("all")
json.dump(tools, open(out, "w"), indent=1)
print(f"{len(tools)} tool schemas -> {out}")

core, sets = list_tools("core")
owner = {t["name"]: "core" for t in core}
for ts in sets:
    if ts != "core":
        for t in list_tools(ts)[0]:
            owner.setdefault(t["name"], ts)
side = (out[:-5] if out.endswith(".json") else out) + ".toolsets.json"
json.dump(owner, open(side, "w"), indent=1, sort_keys=True)
print(f"{len(owner)} tool toolsets -> {side}")
