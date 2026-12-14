# Changelog

All notable changes to blender-gpu-mcp. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]: 0.1.0, the first public release

### Added

- One native Rust MCP server for Blender 5.3 (the only tested version; the server refuses anything older than 4.2), built Apple Silicon first as a universal macOS binary, with Cycles on Metal by default and OptiX, CUDA, HIP or oneAPI elsewhere (only Metal and CPU have been run).
- 101 typed tools in 12 toolsets: core (build, materials, render, sprite atlases, glTF export with manifests and budgets), Grease Pencil, sculpt, modeling, UV, animation, render (video, passes, lens, light rigs, sky, compositor), VFX (rigid bodies, cloth, particles, fields, ocean, sims to keys), tracking (feature tracker, libmv camera solve, masks, keying), video (sequencer, storyboards, animatics), handoff (two-way bridge to AI video models) and advanced (type-checked access to Blender's data without Python).
- Token savers: `batch` (up to 64 calls per round trip), toolsets switched on only when needed, compact replies and small render previews.
- Claude skills (recipes) for every Blender workspace, linted against the real tool schemas.
- The **bgmcp** Claude Code plugin (0.4.0): 30 skills (8 of them slash commands) and 23 specialist agents for film and game studio work, installable from this repository's marketplace.
- `/bgmcp:studio`, one guided entry point: four questions (what, tradition and look, starting point, deliverable) or a custom prompt, a shared production brief (`production/brief.md` plus the `project` tool), then routing to the agents with approval stops.
- 20 new agents beside story-director, cinematographer and shot-critic: screenwriter, performance-director, action-director, layout-artist, storyboard-artist, production-designer, modeler, sculptor, lookdev-artist, rigger, character-animator, stylization-artist, lighting-artist, compositor-colorist, vfx-supervisor, matchmove-artist, editor, ai-video-supervisor, level-designer and technical-artist, covering every Blender workspace except Scripting. Each has its own `tools:` allowlist (both plugin and hand-added MCP names), written and checked by `scripts/agent_tools.py`.
- Craft skills grounded in cited public sources: acting-methods (Stanislavski, Adler, Chekhov, Hooks), action-design (Chan's principles via Tony Zhou, Stahelski interviews), animation-styles (12 principles, comic-book, painterly, anime, stop-motion, with recipes verified in Blender 5.3), film-traditions (Hollywood, Indian popular cinema, anime, art-house, animated feature), plus cinematography's dp-methods and shot-vocabulary references, Murch's Rule of Six in edit-and-animatic, image layering and relighting models in ai-video-handoff, and a `move.why` field in the shot list. Methods only: the skills and agents refuse to imitate real people's likeness, voice or name.
- The `handoff` toolset: `handoff_pack` writes a shot's conditioning pack (start and end frames, clay, inverse depth, normals, structure edges, OpenPose-style pose, per-frame camera intrinsics and extrinsics, control videos, SHA-256 manifest) at four quality tiers; `plate_ingest` brings a generated clip back as frames and a movie clip; `continuity_check` measures drift and recommends reusing the Blender camera or solving one. Tested end to end in `tests/handoff.py`.
- A plugin hook that asks before any paid generation call from a connected provider, and a model reference for the ai-video-handoff skill (Veo, Seedance, Kling, Luma, Runway, LTX, Wan VACE, Cosmos Transfer).
- Sessions that survive crashes and restarts: journal and autosave in `.bgmcp/`, automatic resume with journal replay, a heartbeat, `checkpoint` restore points, all-or-nothing `batch` (`atomic`), the `project` tool for the brief, characters, shots and decisions, and progress notifications plus `.preview/status.json` for long renders.
- `serve --http`: optional Streamable HTTP transport on 127.0.0.1 (bearer token, Host and Origin checks, SSE progress) so one Blender session outlives client restarts and can be shared; stdio stays the default.
- Website with llms.txt, sitemap and structured data; crates.io and MCP registry metadata.

### Security

- No raw Python, shell or operator-by-name escape: closed schemas checked in Rust and again in Blender, one workspace folder for every path, loopback only with a 256-bit token, no telemetry and no network client (enforced by `scripts/check.sh`).
- The generic `run_op` tool refuses operators that write presets, use the system clipboard, load assets from other files, run collection exporters or importers, or bake caches to disk, and settings that hold file paths, scripts, driver expressions or shader code.
