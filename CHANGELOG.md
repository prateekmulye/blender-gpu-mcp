# Changelog

All notable changes to blender-gpu-mcp. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]: 0.1.0, the first public release

### Added

- One native Rust MCP server for Blender 5.3 (the only tested version; the server refuses anything older than 4.2), built Apple Silicon first as a universal macOS binary, with Cycles on Metal by default and OptiX, CUDA, HIP or oneAPI elsewhere (only Metal and CPU have been run).
- 108 typed tools in 14 toolsets: core (build, materials, render, sprite atlases, glTF export with manifests and budgets), Grease Pencil, sculpt, modeling, UV, animation, render (video, passes, lens, light rigs, sky, compositor), VFX (rigid bodies, cloth, particles, fields, ocean, sims to keys), tracking (feature tracker, libmv camera solve, masks, keying), video (sequencer, storyboards, animatics), handoff (two-way bridge to AI video models), studio (versioned asset and shot publishes), impossible (geometry that cannot exist, solved and measured) and advanced (type-checked access to Blender's data without Python).
- Works with small models: `serve --compact` lists six tools that reach all the others (`find_tools` searches in plain words, `run_tool` runs by name); argument slips with one possible meaning are fixed and reported; `on` stands an object on the ground or on another object; `scene_check` measures framing, overlaps and light for models without vision; every skill and role is served as MCP prompts, resources and the `guide` tool.
- `bench/models.py`: 20 jobs, each graded by measuring the Blender scene, for any model behind an OpenAI-compatible API.
- A proof ledger (`scripts/proof.py`): every tool has a recorded success in real Blender inside a passing suite, or a written reason why not.
- Token savers: `batch` (up to 64 calls per round trip), toolsets switched on only when needed, compact replies and small render previews.
- Claude skills (recipes) for every Blender workspace, linted against the real tool schemas.
- The **bgmcp** Claude Code plugin: 26 skills (7 of them slash commands) and 3 agents for film and game studio work, installable from this repository's marketplace.
- The `surface` toolset (6 tools): layered procedural materials, texture baking, seamless tiles, and painting a mesh with image-model pictures from many views, with `scripts/localpaint.py` for local open models, the `surface-and-texture` skill and the texture-artist agent. Tested in `tests/surface.py`, `tests/surface_math.py` and `tests/localpaint_check.py`.
- The `handoff` toolset: `handoff_pack` writes a shot's conditioning pack (start and end frames, clay, inverse depth, normals, structure edges, OpenPose-style pose, per-frame camera intrinsics and extrinsics, control videos, SHA-256 manifest) at four quality tiers; `plate_ingest` brings a generated clip back as frames and a movie clip; `continuity_check` measures drift and recommends reusing the Blender camera or solving one. Tested end to end in `tests/handoff.py`.
- The `impossible` toolset: Penrose loops and endless staircases solved for a still or moving camera, actors that travel them, a chosen place for the join so a subject can stand inside the loop, mirror objects, 4D polytopes and the Hopf fibration, exact 3D slices of 4D shapes (`hyper_slice`), motion as a solid with time as a direction in space (`time_solid`), sphere eversion, portals that rigged characters can cross, and `impossible_check`, which measures each illusion in pixels. `handoff_pack` warns when depth or edges would reveal one. Tested in `tests/impossible_math.py` and `tests/impossible.py`.
- The `motion` toolset (12 tools) and the character-motion skill: BVH and FBX motion capture, retargeting between rigs, walk, run, sneak, march, tired and idle cycles, foot locking, loops and clip reuse, facial controls, blinks and lip sync from a recording. Tested in `tests/motion_math.py`, `tests/motion_blender.py` and `tests/motion.py`.
- The `crowds` toolset (5 tools) and the crowd-animation skill: ready animals, casts baked from clips with per-agent colors, walking crowds, herds and flocks of up to 5000 that avoid each other, obstacles, steep ground and threats, and full characters taken from a crowd for close-ups. Tested in `tests/crowd_math.py`, `tests/crowd_blender.py` and `tests/crowds.py`.
- `gait_cycle` no longer bends knees backwards while a leg swings forward.
- The `worlds` toolset (13 tools) and the world-building skill: eroded terrain, landforms, graded roads, cities, props, rule-based scatter of up to 5 million instances with camera-driven level of detail, and tiles and heightmaps for game engines.
- `export_model` now includes named objects that are hidden in the viewport; they used to be left out without a message.
- The `interchange` toolset (16 tools) and the studio-interchange skill: USD and Alembic in and out, shot files that reference assets, a measured check of a file against the scene, view layers and light groups to multilayer EXR, ACES and OpenColorIO color, LUTs and CDLs, and checked delivery folders.
- The `destruct` toolset (7 tools) and the destruction skill: fracture into chunks, impact, glass, splinter and brick patterns, bonds that break at a real load, crumbling fronts, projectiles and blasts, simulation to keys, and debris and dust from the recorded impacts. Tested in `tests/destruct_blender.py` and `tests/destruct.py`.
- The `micro` toolset (16 tools) and the micro-worlds skill: cells, tissue, dividing embryos, viruses, DNA, crystals and atoms, snowflakes, fibres, neurons and vessels, reaction-diffusion patterns, swarms, five microscope looks and constant-rate zooms. `tests/micro.py` measures the shapes and motions against published values.
- `scripts/localgen.py`: generate a shot's plate from its handoff pack with an open-weights model on your own machine (LTX-2.5 through `ltx-2-mlx` on Apple Silicon, or any ComfyUI workflow), verified against the pack's SHA-256 and trimmed to the pack's length, with a sidecar of model, prompt, seed and command. Checked in `tests/localgen_check.py` with a fake runner and a fake ComfyUI.
- A plugin hook that asks before any paid generation call from a connected provider, and a model reference for the ai-video-handoff skill (Veo, Seedance, Kling, Luma, Runway, LTX, Wan VACE, Cosmos Transfer).
- Sessions that survive crashes and restarts: journal and autosave in `.bgmcp/`, automatic resume with journal replay, a heartbeat, `checkpoint` restore points, all-or-nothing `batch` (`atomic`), the `project` tool for the brief, characters, shots and decisions, and progress notifications plus `.preview/status.json` for long renders.
- `serve --http`: optional Streamable HTTP transport on 127.0.0.1 (bearer token, Host and Origin checks, SSE progress) so one Blender session outlives client restarts and can be shared; stdio stays the default.
- Website with llms.txt, sitemap and structured data; crates.io and MCP registry metadata.

### Fixed

- Object bounds and positions read right after a move are current. Before, `mesh_info` and tools that place things could use where the object had been.
- Deleting a physics joint or body after the simulation has played no longer crashes Blender.

- Mesh health reaches the model in every geometry reply, batches included: `boolean`, `mesh_info` and `export_model` return `warnings` (not watertight, zero-area triangles after triangulation, inward normals), and `batch` prints them as `WARNING:` lines. Watertightness is judged on triangles, as engines see them.
- The `precision` toolset: hard-surface and CAD parts built inside the server in milliseconds, without starting Blender. `precise_model` (Sculta-Pipe scripts: exact booleans, bevels, shells, hole patterns, revolve, sweeps; strict rollback, lint, instant preview, optional placement), `precise_inspect`, `precise_tx`, `precise_export` (`.glb .obj .stl .3mf .step .svg .png`) and `precise_place` (parts into Blender as meshes, keeping materials on re-place). The kernel is an in-tree fork of Sculta (GPL-3.0-or-later, `crates/NOTICE.md`); its `.blend` export no longer starts processes and script loads are confined to the workspace. 12/12 on Sculta's hard-surface benchmark at about 5 ms per part. Skill `hard-surface-precision`; end-to-end test `tests/precise_check.py`.
- Tool lookups use definitions built once, which removes about 3 ms of overhead from every call.
- `boolean` cleans its result by default (`clean`): coincident vertices merge and zero-area slivers dissolve within 1e-6, so a mesh that looks watertight in Blender is also watertight in the exported GLB.

### Fixed

- After `delete_object`, the next tool that changed the selection (`transform` with apply, `export_model`, `convert`, `join_objects`) failed with "'NoneType' object has no attribute 'select_set'".
### Security

- No raw Python, shell or operator-by-name escape: closed schemas checked in Rust and again in Blender, one workspace folder for every path, loopback only with a 256-bit token, no telemetry and no network client (enforced by `scripts/check.sh`).
- The generic `run_op` tool refuses operators that write presets, use the system clipboard, load assets from other files, run collection exporters or importers, or bake caches to disk, and settings that hold file paths, scripts, driver expressions or shader code.
