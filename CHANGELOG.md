# Changelog

All notable changes to blender-gpu-mcp. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]: 0.1.0, the first public release

### Added

- One native Rust MCP server for Blender 5.3 (the only tested version; the server refuses anything older than 4.2), built Apple Silicon first as a universal macOS binary, with Cycles on Metal by default and OptiX, CUDA, HIP or oneAPI elsewhere (only Metal and CPU have been run).
- 101 typed tools in 12 toolsets: core (build, materials, render, sprite atlases, glTF export with manifests and budgets), Grease Pencil, sculpt, modeling, UV, animation, render (video, passes, lens, light rigs, sky, compositor), VFX (rigid bodies, cloth, particles, fields, ocean, sims to keys), tracking (feature tracker, libmv camera solve, masks, keying), video (sequencer, storyboards, animatics), handoff (two-way bridge to AI video models) and advanced (type-checked access to Blender's data without Python).
- Token savers: `batch` (up to 64 calls per round trip), toolsets switched on only when needed, compact replies and small render previews.
- Claude skills (recipes) for every Blender workspace, linted against the real tool schemas.
- The **bgmcp** Claude Code plugin: 25 skills (7 of them slash commands) and 3 agents for film and game studio work, installable from this repository's marketplace.
- The `handoff` toolset: `handoff_pack` writes a shot's conditioning pack (start and end frames, clay, inverse depth, normals, structure edges, OpenPose-style pose, per-frame camera intrinsics and extrinsics, control videos, SHA-256 manifest) at four quality tiers; `plate_ingest` brings a generated clip back as frames and a movie clip; `continuity_check` measures drift and recommends reusing the Blender camera or solving one. Tested end to end in `tests/handoff.py`.
- A plugin hook that asks before any paid generation call from a connected provider, and a model reference for the ai-video-handoff skill (Veo, Seedance, Kling, Luma, Runway, LTX, Wan VACE, Cosmos Transfer).
- Sessions that survive crashes and restarts: journal and autosave in `.bgmcp/`, automatic resume with journal replay, a heartbeat, `checkpoint` restore points, all-or-nothing `batch` (`atomic`), the `project` tool for the brief, characters, shots and decisions, and progress notifications plus `.preview/status.json` for long renders.
- `serve --http`: optional Streamable HTTP transport on 127.0.0.1 (bearer token, Host and Origin checks, SSE progress) so one Blender session outlives client restarts and can be shared; stdio stays the default.
- Website with llms.txt, sitemap and structured data; crates.io and MCP registry metadata.

- Mesh health reaches the model in every geometry reply, batches included: `boolean`, `mesh_info` and `export_model` return `warnings` (not watertight, zero-area triangles after triangulation, inward normals), and `batch` prints them as `WARNING:` lines. Watertightness is judged on triangles, as engines see them.
- The `precision` toolset: hard-surface and CAD parts built inside the server in milliseconds, without starting Blender. `precise_model` (Sculta-Pipe scripts: exact booleans, bevels, shells, hole patterns, revolve, sweeps; strict rollback, lint, instant preview, optional placement), `precise_inspect`, `precise_tx`, `precise_export` (`.glb .obj .stl .3mf .step .svg .png`) and `precise_place` (parts into Blender as meshes, keeping materials on re-place). The kernel is an in-tree fork of Sculta (GPL-3.0-or-later, `crates/NOTICE.md`); its `.blend` export no longer starts processes and script loads are confined to the workspace. 12/12 on Sculta's hard-surface benchmark at about 5 ms per part. Skill `hard-surface-precision`; end-to-end test `tests/precise_check.py`.
- Tool lookups use definitions built once, which removes about 3 ms of overhead from every call.
- `boolean` cleans its result by default (`clean`): coincident vertices merge and zero-area slivers dissolve within 1e-6, so a mesh that looks watertight in Blender is also watertight in the exported GLB.

### Fixed

- After `delete_object`, the next tool that changed the selection (`transform` with apply, `export_model`, `convert`, `join_objects`) failed with "'NoneType' object has no attribute 'select_set'".
### Security

- No raw Python, shell or operator-by-name escape: closed schemas checked in Rust and again in Blender, one workspace folder for every path, loopback only with a 256-bit token, no telemetry and no network client (enforced by `scripts/check.sh`).
- The generic `run_op` tool refuses operators that write presets, use the system clipboard, load assets from other files, run collection exporters or importers, or bake caches to disk, and settings that hold file paths, scripts, driver expressions or shader code.
