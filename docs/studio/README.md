# Studio pilot roles

Use one role per Claude Code session. The agent definitions live in the bgmcp plugin. These optional profiles set a fixed server-side MCP tool list even if a client calls a tool that was never advertised.

| Role | Workspace and writes | Handoff and approval |
| --- | --- | --- |
| Production coordinator | Production notes workspace. `project` can change its project notes. Only the coordinator updates those notes during the pilot. | Sends shot assignments, exact dependency versions, due points and blockers to the producer. A human accepts assignments and pins. |
| Finishing | Private working copy in desktop Blender. Stage new candidate files outside `studio/`. | Gives QC the editable project, review video, master pass paths and render settings. The operator approves the render scope and the producer approves delivery after QC. |
| Studio QC | Disposable review copy in desktop Blender. The agent gets only inspection tools and returns its report in chat. | Sends evidence links and pass, fail or unverified by check to the producer and finishing artist. A human accepts or rejects delivery. |

## Start a role

1. Install the bgmcp plugin or load the checkout with `--plugin-dir`. Use an absolute folder path for `BGMCP_WORKSPACE`. Set `BGMCP_SERVER` to the candidate binary's absolute path if it is not the `blender-gpu-mcp` on your PATH.
2. For finishing and QC, open the approved input's working or review copy in desktop Blender. Start the GPU MCP Bridge in that same workspace with its default port, or set `BGMCP_PORT` to the port you chose in Blender. Use separate Blender instances, workspaces and ports for simultaneous live sessions. The coordinator uses the local project notebook and needs no live bridge.
3. Launch only the matching config and agent. Start in the role's workspace so its local file reads start there. Replace the role in both positions to switch roles.

```bash
repo=/absolute/path/to/blender-gpu-mcp
export BGMCP_WORKSPACE=/absolute/path/to/review-copy
role=studio-qc
cd "$BGMCP_WORKSPACE"
claude --plugin-dir "$repo" --strict-mcp-config \
  --mcp-config "$repo/docs/studio/$role.json" --agent "bgmcp:$role"
```

The built-in operational tools do not stand in for OS permissions. Keep authoritative publishes in operator-controlled storage, use a private checkout or copy per role, and never give an agent an open editable original. QC has no project, shell, file-write, render or publish tool in this profile. The MCP process still uses local `.bgmcp/` and `.preview/` scratch state. Supply hash, codec and EXR decoder receipts from your delivery checks for QC to inspect. Confirm the client loaded only the chosen profile with `/mcp`.

See the [Claude Code CLI options](https://code.claude.com/docs/en/cli-reference) for strict MCP configuration and [plugin agent loading](https://code.claude.com/docs/en/sub-agents) for how the role definitions are discovered.
