# Changelog

All notable changes to blender-gpu-mcp. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]: 0.1.0, the first public release

### Added

- One native Rust MCP server for Blender 5.3 (the only tested version; the server refuses anything older than 4.2), built Apple Silicon first as a universal macOS binary, with Cycles on Metal by default and OptiX, CUDA, HIP or oneAPI elsewhere (only Metal and CPU have been run).
- 115 typed tools in 15 toolsets: core (build, materials, render, sprite atlases, glTF export with manifests and budgets), Grease Pencil, sculpt, brushes (Blender's own brushes for sculpting, painting, hair and Grease Pencil), modeling, UV, animation, render (video, passes, lens, light rigs, sky, compositor), VFX (rigid bodies, cloth, particles, fields, ocean, sims to keys), tracking (feature tracker, libmv camera solve, masks, keying), video (sequencer, storyboards, animatics), handoff (two-way bridge to AI video models) and advanced (type-checked access to Blender's data without Python).
- The `brushes` toolset: `brush_stroke` runs every Blender brush type along world points with nothing on screen, `brush_shape` does box, lasso, polygon and line masks, trims and cuts, and `paint_canvas`, `udim_layout`, `uv_brush`, `sculpt_filter` and `brush_info` cover pictures, layers, UDIM tiles and UVs. 50 brushes are compared with strokes recorded from a mouse.
- `describe` returns chosen settings for every item of a list at once.
- Works with small models: `serve --compact` lists six tools that reach all the others (`find_tools` searches in plain words, `run_tool` runs by name); argument slips with one possible meaning are fixed and reported; `on` stands an object on the ground or on another object; `scene_check` measures framing, overlaps and light for models without vision; every skill and role is served as MCP prompts, resources and the `guide` tool.
- `bench/models.py`: 20 jobs, each graded by measuring the Blender scene, for any model behind an OpenAI-compatible API.
- A proof ledger (`scripts/proof.py`): every tool has a recorded success in real Blender inside a passing suite, or a written reason why not.
- A coverage map of every Blender workspace ([`docs/COVERAGE.md`](docs/COVERAGE.md)), counted from Blender's own lists and from tests that measure each task.
- `run_op` reaches the graph, dope sheet, NLA, UV, video, clip, mask and node editors with nothing on screen (`data`, `editor`).
- Video: meta, glow, blur, speed, blend, compositor and multicam strips; curves, mask, equaliser, pitch and echo modifiers.
- Token savers: `batch` (up to 64 calls per round trip), toolsets switched on only when needed, compact replies and small render previews.
- Claude skills (recipes) for every Blender workspace, linted against the real tool schemas.
- The **bgmcp** Claude Code plugin: 26 skills (7 of them slash commands) and 3 agents for film and game studio work, installable from this repository's marketplace.
- The `handoff` toolset: `handoff_pack` writes a shot's conditioning pack (start and end frames, clay, inverse depth, normals, structure edges, OpenPose-style pose, per-frame camera intrinsics and extrinsics, control videos, SHA-256 manifest) at four quality tiers; `plate_ingest` brings a generated clip back as frames and a movie clip; `continuity_check` measures drift and recommends reusing the Blender camera or solving one. Tested end to end in `tests/handoff.py`.
- A plugin hook that asks before any paid generation call from a connected provider, and a model reference for the ai-video-handoff skill (Veo, Seedance, Kling, Luma, Runway, LTX, Wan VACE, Cosmos Transfer).
- Sessions that survive crashes and restarts: journal and autosave in `.bgmcp/`, automatic resume with journal replay, a heartbeat, `checkpoint` restore points, all-or-nothing `batch` (`atomic`), the `project` tool for the brief, characters, shots and decisions, and progress notifications plus `.preview/status.json` for long renders.
- `serve --http`: optional Streamable HTTP transport on 127.0.0.1 (bearer token, Host and Origin checks, SSE progress) so one Blender session outlives client restarts and can be shared; stdio stays the default.
- Website with llms.txt, sitemap and structured data; crates.io and MCP registry metadata.

### Fixed

- `sculpt_prepare` left the old UV map stretched over the rebuilt mesh, so paint could land in two places. It now removes the map and says so.
- Object bounds and positions read right after a move are current. Before, `mesh_info` and tools that place things could use where the object had been.
- `loop_cut` cuts the whole ring from one edge. Before, it said it worked and changed nothing.
- `mesh_edit` picks edges by region and at random. Before, it picked none.
- A Follow Path constraint moves the object as soon as it is added.
- `run_op`: Grease Pencil edit mode works, `duplicate_move` moves the copy and not the original, a refused step gives its real reason, and sculpt and paint operators no longer crash in the background.
- Points, splines and other lists without names can be addressed by number.
- Deleting a physics joint or body after the simulation has played no longer crashes Blender.

### Security

- No raw Python, shell or operator-by-name escape: closed schemas checked in Rust and again in Blender, one workspace folder for every path, loopback only with a 256-bit token, no telemetry and no network client (enforced by `scripts/check.sh`).
- The generic `run_op` tool refuses operators that write presets, use the system clipboard, load assets from other files, run collection exporters or importers, or bake caches to disk, and settings that hold file paths, scripts, driver expressions or shader code.
