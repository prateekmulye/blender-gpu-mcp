# 0001: One live session between Claude and Blender

Status: accepted (13 Dec 2026). Scope: blender-gpu-mcp server, bridge add-on.

## The problem

Long creative work (a short film: brief, characters, shots, animation, lighting,
renders) runs over hundreds of tool calls and often several Claude sessions.
Before this change, three things broke the thread:

1. **Blender lost the scene.** If headless Blender crashed or a call timed
   out, the server restarted it on the next call with an empty scene ("the
   scene was lost").
2. **A client restart lost the scene.** Closing Claude Code (or a crash of the
   MCP client) ended the server process, and with it the headless Blender.
3. **The model lost the big picture.** The screenplay, shot list, characters
   and decisions lived only in the conversation, so after compaction or a new
   session the model had to guess, which is where "ridiculous mistakes" come
   from.

## What we looked at

- **Transport (stdio vs Streamable HTTP).** stdio is a pipe that lives exactly
  as long as the client process; it does not drop on its own. Streamable HTTP
  lets a server outlive the client and serve several clients. But the MCP
  2026-07-28 revision removed protocol-level sessions (`Mcp-Session-Id`),
  SSE resumability and the GET stream: servers that need state across calls
  must keep it themselves and name it explicitly. So no transport gives us a
  session for free; the state has to be ours either way.
  Sources: [changelog](https://modelcontextprotocol.io/specification/2026-07-28/changelog),
  [Streamable HTTP](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http).
- **Client timeouts.** Claude clients cut long tool calls; progress
  notifications are the standard way to show a long call is alive (support for
  resetting the timeout on progress differs by client).
- **Other Blender MCPs** keep one socket to a GUI add-on and run model-written
  Python; a crash or a bad script loses work, and nothing is journaled.

## Decision

Make the **workspace the session**, independent of transport:

| Piece | Where | What it gives |
|---|---|---|
| Journal | `.bgmcp/journal.jsonl` | Every successful scene-changing call (typed tool + arguments, never code), in order. |
| Autosave | `.bgmcp/autosave.blend` | Scene after the latest change. Saved after every call while saves are fast; a scene that saves slowly waits 20x its save time, and the journal covers the gap. Written to a temp file then renamed. |
| Resume | server | Headless Blender gone (crash, kill, client restart): the next call loads the autosave and replays the journal steps after it (render and export steps are skipped), then runs. A call that lost Blender within 5 s is retried once on the restored scene; timeouts are not retried. `--no-resume` starts empty. |
| Heartbeat | server ↔ bridge | After 20 s idle, a `ping` checks the socket before a call is sent into it. |
| Checkpoints | `.bgmcp/checkpoints/` | `checkpoint` save / restore / list / delete. In live mode a restore first saves `_before_restore`. |
| Atomic batch | `batch` `atomic:true` | Restore point before, roll back if any step fails. |
| Project notes | `.bgmcp/project.json` | `project` tool: brief, characters, locations, shots, assets (status, camera, frames, objects, output), decisions, to-dos, plus recent steps and restore points, in a few hundred tokens. The server instructions tell the model to read it first. |
| Progress | MCP + file | Bridge sends progress lines (every finished render frame, every batch step); the server forwards them as `notifications/progress` when the client sends a `progressToken`, and writes `.preview/status.json` for live panes. |
| Toolsets | `.bgmcp/state.json` | Enabled toolsets come back after a restart. |

Everything stays deterministic and typed: replay runs the same validated tools,
never Python. `.bgmcp/` is outside what tool paths can name. Checkpoints load
with `use_scripts=False` and only from `.bgmcp/`. Loopback and token rules are
unchanged.

**Live mode** (the add-on in your open Blender) autosaves a copy too, but never
reloads your open file by itself: after a reconnect the reply says so and
points to `checkpoint restore autosave`.

**Two transports, one session ("redundant").** stdio stays the default.
`serve --http` serves Streamable HTTP at `http://127.0.0.1:9877/mcp` so the
server (and its Blender) outlives Claude Code restarts and several clients can
share it; calls are serialized. It follows the 2025-11-25 shape without the
parts 2026-07-28 removed (no `Mcp-Session-Id`, no GET stream, no
resumability): POST only, one request per connection, `tools/call` answered
as SSE (progress, then the result) when the client accepts it. Security:
127.0.0.1 only, Host and Origin must name the loopback server (DNS
rebinding), bearer token from the 0600 token file compared in constant time,
16 KiB header and 4 MiB body limits, at most 16 connections. All toolsets are
listed in HTTP mode because the client may not hear `tools/list_changed`.

## Next

- `server/discover` and per-request `_meta` for 2026-07-28-only clients, once
  Claude clients ship them.
- The bgmcp-live pane can show `.preview/status.json` progress.
