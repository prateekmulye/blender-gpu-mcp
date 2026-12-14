"""Check the documented studio roles against a real MCP server catalog.

Run with: python3 tests/studio_roles.py target/debug/blender-gpu-mcp
The checks do not start the live Blender bridge or require a model API key.
"""
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile


root = Path(__file__).resolve().parents[1]
binary = Path(sys.argv[1]).resolve()
expected = {
    "production-coordinator": {"project", "list_workspace"},
    "finishing": {
        "blender_status", "describe", "list_workspace", "scene_use", "set_timeline",
        "vse_info", "strip_add", "strip_edit", "strip_split", "transition", "markers",
        "render_animation", "render_passes", "save_blend",
    },
    "studio-qc": {"blender_status", "describe", "list_workspace", "vse_info"},
}
for role, allowed in expected.items():
    profile = json.loads((root / f"docs/studio/{role}.json").read_text())
    servers = profile["mcpServers"]
    assert set(servers) == {"blender-studio"}, (role, set(servers))
    server = servers["blender-studio"]
    assert server["type"] == "stdio"
    assert server["command"] == "${BGMCP_SERVER:-blender-gpu-mcp}"
    agent = (root / f"agents/{role}.md").read_text()
    fields = dict(line.split(":", 1) for line in agent.split("---", 2)[1].strip().splitlines())
    assert fields["name"].strip() == role
    agent_tools = set(re.split(r",\s*", fields["tools"].strip()))
    assert agent_tools == {"Read", "Glob", "Grep"} | {f"mcp__blender-studio__{name}" for name in allowed}

    with tempfile.TemporaryDirectory() as workspace:
        variables = {"${BGMCP_WORKSPACE}": workspace, "${BGMCP_PORT:-9876}": "9876"}
        args = [variables.get(arg, arg) for arg in server["args"]]
        requests = [
            ("initialize", {"protocolVersion": "2025-11-25", "capabilities": {},
                            "clientInfo": {"name": "studio-role-test", "version": "1"}}),
            ("tools/list", {}),
        ]
        forbidden_tools = ["toolsets", "batch", "shot_publish", "asset_publish"]
        if role == "studio-qc":
            forbidden_tools += ["project", "render_animation", "save_blend", "strip_edit"]
        requests.extend(("tools/call", {"name": name, "arguments": {}}) for name in forbidden_tools)
        payload = "".join(
            json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": params}) + "\n"
            for i, (method, params) in enumerate(requests)
        )
        run = subprocess.run([binary, *args], input=payload, check=True,
                             text=True, capture_output=True, timeout=30)
        replies = {row["id"]: row["result"] for line in run.stdout.splitlines()
                   if "id" in (row := json.loads(line))}
        assert replies[0]["capabilities"]["tools"]["listChanged"] is False, role
        tools = {tool["name"]: tool for tool in replies[1]["tools"]}
        assert set(tools) == allowed, (role, set(tools) ^ allowed)
        if role == "studio-qc":
            assert all(tool["annotations"]["readOnlyHint"] for tool in tools.values()), tools
        for index, name in enumerate(forbidden_tools, 2):
            result = replies[index]
            assert result["isError"] and "outside this session's fixed --tools list" in result["content"][0]["text"], (
                role, name, result
            )
        print(f"{role}: exact catalog ({len(tools)} tools), {len(forbidden_tools)} direct calls denied")
