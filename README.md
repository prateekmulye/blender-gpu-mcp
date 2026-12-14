# blender-gpu-mcp

**A fast, safe MCP server for Blender, built Apple Silicon first.** ([Website](https://prateekmulye.github.io/blender-gpu-mcp/)) One native Rust binary lets Claude (or any MCP client) model, render and export game-ready assets in Blender 5.3, with Cycles running on the Metal GPU of your M-series Mac.

- **Apple Silicon first.** Ships as one universal macOS binary (arm64 + x86_64) built with `lipo`. No Python environment, Node runtime or Rosetta to install. Linux builds and passes the same test suite (on the `bpy` wheel); Windows builds from the same code but has not been tested.
- **GPU rendering by default.** Cycles uses **Metal** on Apple Silicon, then OptiX, CUDA, HIP or oneAPI elsewhere, with GPU denoising (OpenImageDenoise on Metal). It falls back to CPU only when no GPU backend exists, and says so. Tested on Metal (Apple M5 Pro) and on CPU; the other GPU backends use the same Blender setting but have not been run.
- **Blender 5.3 features.** Gaussian splat import (`.spz`, splat `.ply`), and the newer Principled BSDF inputs: thin wall, transmission dispersion, thin film and diffuse roughness. Built and tested on Blender 5.3. The server starts on 4.2 or newer, but most toolsets use 5.x APIs and have only been tested on 5.3.
- **Safe by design.** No raw Python tool, loopback only with a 256-bit token, no telemetry, every path confined to one workspace folder. See [SECURITY.md](SECURITY.md).
- **Game-ready output.** GLB that the test suite loads in three.js and Bevy (+Y up, meters, no Draco, no required extensions; Godot should load it but is not tested yet), and sprite atlases for Phaser and Bevy. Every export comes with a manifest with checksums, stats and a performance budget verdict.
- **Release tooling ready.** `--locked` builds, `SHA256SUMS` for every archive, and an installer that refuses files that don't match. No binary release is published yet: install from source (below).

## Quick start

You need [Blender 5.3](https://www.blender.org/download/) and [Rust](https://rustup.rs) 1.80 or newer.

```bash
cargo install --git https://github.com/prateekmulye/blender-gpu-mcp --locked
blender-gpu-mcp doctor        # finds Blender and reports the GPU backend (METAL on Apple Silicon)
claude mcp add blender-gpu-mcp -- blender-gpu-mcp serve --workspace ~/BlenderAssets
```

Then ask Claude something like *"make a low-poly wooden crate, render it on the GPU and export a GLB for three.js"*. Everything it makes lands in `~/BlenderAssets`. Other MCP clients (Claude Desktop, Cursor and others) run the same `blender-gpu-mcp serve` command over stdio.

## See it work

Every image below came from real tool calls to this server, driven by [`tests/showcase.py`](tests/showcase.py), with no hand edits in Blender. They were rendered on a Linux CPU container (no GPU). The same script on an Apple M5 Pro with Blender 5.3 finished in 46 s: the 1280x720 Cycles product render took 2.8 s on Metal, and the 48- and 60-frame EEVEE videos took 5.1 s and 3.5 s. Re-run them with `BLENDER_PATH=... python3 tests/showcase.py target/release/blender-gpu-mcp ./ws`.

| | |
|---|---|
| ![Product shot](docs/images/product.jpg) | ![Turntable](docs/images/turntable.gif) |
| **Product shot.** A batch of 11 steps builds the scene, then `light_rig` (three point), `world_sky`, `camera_lens` (depth of field), `compositor` (bloom and vignette) and a Cycles `render` | **Turntable.** `turntable` plus `render_animation` writes an H.264 MP4 |
| ![Physics](docs/images/physics.gif) | ![Sculpt](docs/images/sculpt.jpg) |
| **Physics for games.** Rigid bodies and a silk cloth, `bake_physics`, then `sim_to_keys` bakes them to keyframes and shape keys, so the GLB plays in three.js and Bevy with no physics engine | **Sculpt to game asset.** `sculpt_stroke` (grab, draw, inflate, crease, smooth with X symmetry), `sculpt_detail`, then `sculpt_lowpoly` makes the 1,200-triangle phone version on the right |
| ![Grease Pencil](docs/images/grease-pencil.png) | ![Sprite atlas](docs/images/sprite-atlas-8dir.png) |
| **2D animation.** Grease Pencil layers, fill materials and a noise modifier, rendered with exact flat colors | **3D to sprites.** `render_sprites` with 8 directions at 30 degrees writes this atlas, Phaser atlas JSON and a Bevy grid manifest |

![Tracking footage](docs/images/tracking-frame.png)

**Motion tracking.** A frame of the parallax footage from the end-to-end test. `track_features` tracks it and `solve_camera` (libmv) recovers the camera with a 1.71 px average error, all headless.

**What it costs in tokens.** By default the server lists 26 tools. Turning on all 11 optional toolsets lists 101 tools. Enabling only `handoff` adds 3 tools (5 KB). Enable only what a task needs. One Blender 5.3.0 replay of the physics showcase used 17 calls and about 10.8 KB of tool request and reply JSON, excluding discovery. Hardware timings and client token counts vary.

## Why another Blender MCP?

Before writing this we reviewed the existing servers. One had no Apple Silicon build, and its installer loaded an unverified native library into Blender's process. Another sent telemetry by default and let the model run any Python inside Blender. Both are serious risks on a developer machine. This server keeps the model to a fixed list of bounded operations, and it treats the Mac GPU as the main target, not an afterthought.

## How it compares

Checked 13 December 2026. Star counts and features change, so follow the sources. The other tools do things this one deliberately doesn't (run any Python, fetch assets, call AI generators), so pick by what you need.

| | **blender-gpu-mcp** | [MCP for Blender](https://github.com/ahujasid/blender-mcp) (ahujasid, ~37k stars) | [Blender Lab MCP](https://www.blender.org/?p=96198) (official Claude connector) | [rust-blender-mcp](https://github.com/EL4CTEO/rust-blender-mcp) | [StraySpark Blender MCP](https://www.strayspark.studio/blog/official-blender-mcp-server-comparison-2026) (commercial) |
|---|---|---|---|---|---|
| Runs model-written Python | **Never.** 101 typed tools with bounded inputs | Yes, `execute_blender_code`. Optional `BLENDER_MCP_SAFE_MODE=1` screens scripts | Yes. blender.org says it runs generated code with no guards and suggests a VM | Yes, `exec` (default `guarded`, or `off` or `full`) beside 21 typed tools | Off by default, can be granted |
| Socket auth | 256-bit token, loopback only | README: "no authentication or encryption" | Not stated | Token handshake on a local socket | Optional bearer token |
| Telemetry | None, enforced by a policy check in `scripts/check.sh` | A minimal anonymous usage record by default (content only if you opt in); `DISABLE_TELEMETRY=true` turns it off | Not stated | Not described | None (vendor claim) |
| File sandbox | One workspace, checked in Rust and again in Blender | Not described ([CVE-2026-66004](https://cve.report/CVE-2026-66004), a path traversal in the Poly Haven download tool, fixed in July 2026) | Not stated | Not described | Read and write path jails on by default (vendor claim) |
| Apple Silicon | Universal binary, Cycles on Metal by default | Python, runs where Blender runs | Blender 5.1+ | darwin-arm64 npm package since early December 2026 | macOS untested (vendor page) |
| Game-engine export | GLB + manifest (SHA-256, budget verdict), sprite atlases for Phaser and Bevy, tested in three.js, Phaser and Bevy | Through Python | Through Python | Through Python | Not checked |
| Asset libraries, AI generation | No network code by design. The `handoff` toolset prepares packs for any video model and measures what comes back | Poly Haven, Sketchfab and 3D generators | No | No | Generation providers off until enabled |
| Price | Free, GPL-3.0-or-later | Free, GPL-3.0 (optional paid features) | Free | Free, Apache-2.0 | $79.99 / $249.99 |

**Where this server is behind.** It can't do anything outside its typed tools, so a one-off trick that a few lines of Python would handle may need a new tool. It has no asset-store integration and never calls a generator itself (you run generations in your own tool and bring them back). It is new, with few users, and its live add-on mode has had less testing than headless mode. Only Blender 5.3 on macOS (Metal) and Linux (CPU) has been tested. Fluid (Mantaflow) simulation needs a full Blender install, because it crashes inside the `bpy` Python module.

**AI generation inside Blender, compared.** These tools generate media from Blender; this server instead hands exact Blender data to whatever generator you use and checks the result.

| | **blender-gpu-mcp `handoff`** | [Higgsfield Blender add-on](https://higgsfield.ai/blog/higgsfield-blender-plugin) | [Reshoot](https://superhivemarket.com/products/reshoot) | [ComfyUI-BlenderAI-node](https://github.com/AIGODLIKE/ComfyUI-BlenderAI-node) |
|---|---|---|---|---|
| What leaves Blender | Start/end frames, clay, inverse depth, normals, structure edges, OpenPose skeleton, per-frame camera intrinsics and extrinsics, control videos, SHA-256 manifest | Scene as the starting point for cloud generation; phone-driven camera | Beauty, mist depth, world normals, albedo, selection mask to your local ComfyUI | Whatever your ComfyUI graph reads |
| What comes back | The clip as frames and a movie clip, plus a measured continuity report (structure kept, framing shift, colour, format) and a camera recommendation | Meshes, rigs, images and flat videos into the scene | Images, and short Wan 2.2 videos, in the Image Editor | Images |
| Where generation runs | Your choice (any provider or local model); the server has no network code | Higgsfield cloud, credits | Your GPU (16 GB VRAM for motion) | Your GPU |
| Price | Free, GPL-3.0-or-later | Higgsfield credits | $39 | Free |

Checked 13 December 2026 from each vendor's page.

## Two-way bridge to AI video models

The `handoff` toolset connects Blender previs to image and video models (Higgsfield, Seedance, Veo, Kling, Runway, Luma, and open models such as LTX, Wan VACE and Cosmos Transfer) in both directions, without the server ever touching the network:

- **`handoff_pack`** renders a shot's conditioning pack into `handoff/<shot>/`: start and end frames, clay frames, 16-bit inverse depth, camera-space normals, structure edges, an OpenPose-style skeleton from armatures, the exact camera per frame (intrinsics, OpenCV and Blender extrinsics) and, with `sequence`, control videos. `handoff.json` lists every file with its SHA-256 and gives the camera move in words with magnitudes ("steady push in (2.52 m)") for the prompt. Quality tiers `draft`, `standard`, `hero` and `cinema` go from 960 px EEVEE to 4K Cycles with metric depth.
- **`plate_ingest`** brings the generated clip back as numbered frames and a movie clip, conforms the scene, and compares aspect, fps and duration with the pack.
- **`continuity_check`** measures drift: how much of the previs structure the plate kept (chance-corrected), framing shift, SSIM and colour against the beauty frame. It returns pass, warn or fail and recommends reusing the Blender camera for compositing, or solving one.

In the test suite (`tests/handoff.py`), a faithful plate keeps 0.94 of the structure and passes; the same set filmed from another camera keeps 0.27 and fails. The [`ai-video-handoff`](skills/ai-video-handoff/SKILL.md) skill and its [model reference](skills/ai-video-handoff/reference.md) say which files each model takes, and the plugin's hook asks before any paid generation call.

## How it works

```
MCP client (Claude Code, Claude Desktop, Cursor, ...)
   │ stdio (default) or Streamable HTTP on 127.0.0.1, JSON-RPC
blender-gpu-mcp (Rust): schema checks, workspace sandbox, budgets, manifests,
   │                     journal + autosave + resume, project notes (.bgmcp/)
   │ 127.0.0.1 socket + 256-bit token
Blender 5.3 (headless, or your open Blender with the GPU MCP Bridge add-on)
   └─ fixed list of named operations (no eval, no exec)
```

**Headless mode** (default) starts Blender in the background on the first tool call, with `--factory-startup --disable-autoexec`, so your startup scripts and add-ons never run. The bridge script is embedded in the binary and re-verified by SHA-256 before every start.

**Live mode** (`--live`) talks to the GPU MCP Bridge add-on inside an open Blender, so you can watch the scene being built.

### Sessions that survive crashes and restarts

The workspace is the session, so long work does not start over ([design](design/0001-live-session.md)):

- **Autosave and resume.** After each change the scene is saved to `.bgmcp/autosave.blend` and the call is added to a journal. If Blender crashes, a call loses it, or Claude Code restarts, the next call loads the autosave, replays the journal steps after it and carries on. If pending edits cannot all be replayed, the request stops and keeps the saved state intact. A fixed tool list may refuse a pending edit. Reopen with the needed tools to retry. `--no-resume` starts from an empty scene.
- **`project`.** The brief, characters, locations, shots and assets (with status, camera, frames and outputs), decisions and to-dos, plus the latest steps and restore points, in a few hundred tokens. The model reads it at the start instead of guessing.
- **`checkpoint`.** Named restore points: save, restore, list, delete. `batch` with `atomic: true` attempts to restore the scene on a step failure. Files already written by batch steps remain. If the live connection changes during the batch, inspect the open scene before restoring anything.
- **Progress.** Renders report each finished frame and batches each step, as MCP `notifications/progress` and in `.preview/status.json` for live panes.
- **Stdio or HTTP.** Stdio is the default. `serve --http` (port 9877, or `--http-port N`) serves Streamable HTTP at `http://127.0.0.1:9877/mcp` instead, so one Blender session outlives Claude Code restarts and can be shared by several clients (calls run one at a time). It listens on 127.0.0.1 only, checks Host and Origin, and needs the token file as a bearer token; long calls stream their progress over SSE. All toolsets are on in HTTP mode.

```bash
blender-gpu-mcp token     # once
blender-gpu-mcp serve --http --workspace ~/BlenderAssets &
claude mcp add --transport http blender-gpu-mcp http://127.0.0.1:9877/mcp \
  --header "Authorization: Bearer $(cat ~/Library/Application\ Support/blender-gpu-mcp/token)"
```

## Install on a Mac

Requirements: an Apple Silicon Mac (Intel Macs work, but Blender's Metal backend only supports Apple GPUs, so they render on the CPU) and [Blender](https://www.blender.org/download/) 5.3 in `/Applications`.

The [Quick start](#quick-start) builds from source with `cargo install`. Once a release is published, you can install a prebuilt universal binary from its folder (archive plus `SHA256SUMS`) instead:

```bash
scripts/install.sh ~/Downloads/blender-gpu-mcp-0.1.0          # checks SHA-256, installs ~/.local/bin/blender-gpu-mcp
scripts/install.sh ~/Downloads/blender-gpu-mcp-0.1.0 --addon  # also installs the live-mode add-on and a token
blender-gpu-mcp doctor                                        # expect: device GPU, backend METAL, your Apple GPU
```

**The first GPU render is slow.** On a first run Blender compiles its Metal shaders, which can take a few minutes (on an M5 Pro the first full test run took about 4 minutes, the next one 22 seconds). Run `blender-gpu-mcp doctor` and one small render once after installing so an MCP client does not time out on its first real render.

From source (Rust 1.80+): `scripts/release.sh` builds the universal binary and checksums into `dist/`, or `cargo build --release --locked` for your own machine only.

For versioned Fountain screenplays, run `python3 scripts/screenplay.py --help` from the extracted release archive or the source checkout. The script runs with Python 3 and uses its standard library.

Add it to Claude Code:

```bash
claude mcp add blender-gpu-mcp -- ~/.local/bin/blender-gpu-mcp serve --workspace ~/BlenderAssets
```

Options: `--blender PATH` (or `BLENDER_PATH`), `--workspace DIR` (or `BGMCP_WORKSPACE`, default `~/BlenderAssets`), `--live [--port 9876]`, `--http [--http-port 9877]`, `--no-resume`, `--toolsets core,...` (or `all`) to choose which toolsets are listed at start, and `--structured` to add MCP `structuredContent` to replies.

### Built to spend few tokens

- **Short replies.** Results are compact JSON text, floats rounded to 4 decimals, paths shown relative to the workspace. `structuredContent` (which repeats the same data) is off unless you pass `--structured`.
- **`batch`.** Up to 64 tool calls in one round trip, one short line per step, stopping at the first error unless `stop_on_error` is false.
- **`toolsets`.** Only enabled toolsets appear in `tools/list`. New areas (Grease Pencil, sculpting, VFX, video editing) ship as toolsets you switch on when you need them; the server sends `notifications/tools/list_changed` when the list changes.
- **Small previews.** `render` with `return_image` shows the model a downscaled copy (`preview_size`, default 384 px on the longest side) while the full-size PNG stays in the workspace.

## Tools

| Tool | What it does |
|---|---|
| `blender_status`, `gpu_info`, `list_objects`, `list_workspace` | Read-only checks (`gpu_info` shows which GPU backend Cycles will use) |
| `reset_scene`, `add_primitive`, `transform`, `delete_object`, `join_objects`, `shade` | Build geometry |
| `set_material` | Principled BSDF that exports to glTF PBR, plus the 5.x inputs where available |
| `add_modifier` | Bevel, subdivision, solidify, array, mirror, decimate, weld, triangulate (bounded) |
| `add_light`, `set_camera`, `set_world` | Lighting and framing |
| `keyframe`, `set_timeline` | Transform animation, exported as a glTF animation clip |
| `import_model` | `.glb .gltf .obj .fbx .stl .ply`, and Gaussian splats on 5.3 |
| `render` | PNG with Cycles (GPU), EEVEE or Workbench; `return_image` lets the model see it |
| `render_sprites` | 1, 4 or 8 directions × frames into one transparent atlas |
| `export_model` | GLB or glTF, with a manifest and a budget check |
| `save_blend` | Save a `.blend` copy |
| `batch`, `toolsets` | Many calls in one round trip (`atomic` rolls back on failure); turn toolsets on or off |
| `project`, `checkpoint` | The big picture (brief, characters, shots, decisions, recent steps) kept across restarts; named restore points |

**`grease_pencil` toolset** (2D drawing and animation; enable with `toolsets {"enable":["grease_pencil"]}`):

| Tool | What it does |
|---|---|
| `gp_new` | A drawing object on the front (X/Z) or top (X/Y) plane, with a line material; unlit flat colors by default |
| `gp_draw` | Up to 256 strokes per call: polylines (with per-point taper), rectangles, ellipses, polygons and arcs, with fills |
| `gp_material`, `gp_layer` | Line and fill colors; layer opacity, blend mode, tint, order |
| `gp_frames` | Copy, move, delete or clear keyframes for frame-by-frame animation |
| `gp_modifier` | Thickness, smooth, noise, build (draw-on), outline, dash, simplify, subdivide, tint, offset, array, mirror, line art |
| `gp_info` | Layers, keyframes and stroke counts |

**`sculpt` toolset** (enable with `toolsets {"enable":["sculpt"]}`):

| Tool | What it does |
|---|---|
| `sculpt_prepare` | Voxel remesh, subdivide or quadriflow to a sculptable density (refused up front past 2 million vertices) |
| `sculpt_stroke` | Up to 64 strokes per call with draw, clay, inflate, smooth, flatten, pinch, crease and grab brushes, falloff curves and X/Y/Z symmetry |
| `sculpt_detail` | Procedural surface detail (clouds, voronoi, noise, marble, stucci, wood) |
| `sculpt_lowpoly` | A low-poly copy at a triangle budget for games |
| `bake_normals` | Bakes the sculpt into a normal map for the low-poly copy and wires it into its material; the GLB carries the map and tangents |

Blender's own sculpt brushes need an interactive viewport, so they cannot run headless. These brushes are a small vertex engine that behaves the same headless and live.

**`modeling` toolset** (enable with `toolsets {"enable":["modeling"]}`):

| Tool | What it does |
|---|---|
| `mesh_edit` | Up to 64 edit steps in one call: select by rule (facing a direction, inside a box, sharp edges, boundary, non-manifold, material, random, indices; grow/shrink), then extrude, inset, bevel, subdivide, loop cut, spin, bisect, merge, dissolve, delete, bridge, fill, triangulate, quads, poke, solidify, normals, smooth, mark seams/sharp, duplicate, transform, assign material, separate. Each step reports vertex and face counts; the mesh is restored if any step fails |
| `mesh_from_data` | A mesh from computed vertices and faces (up to 200,000 vertices), checked and validated |
| `curve_new` | Bezier, poly or NURBS curves through points, as tubes or ribbons |
| `text_new` | 3D text with size, depth, bevel and alignment |
| `convert` | Curves, text and metaballs to meshes, and back |
| `boolean` | Difference, union or intersect (exact, float or manifold solver), applied, cutter hidden |
| `mesh_info` | Counts, n-gons, non-manifold and boundary edges, loose vertices, watertight, outward normals, seams, UV maps, bounds |

**`uv` toolset**:

| Tool | What it does |
|---|---|
| `uv_unwrap` | Smart, angle based, conformal, minimum stretch, cube, cylinder, sphere or lightmap unwrap; seams from sharp edges; packing; one texel density across objects. Reports islands, coverage, overlap, out-of-bounds share and texel density |
| `uv_info` | The same numbers for any mesh |
| `uv_checker` | A colour-grid checker for judging stretch in renders, and back to the real materials |

**`animation` toolset** (enable with `toolsets {"enable":["animation"]}`):

| Tool | What it does |
|---|---|
| `armature_new` | A skeleton from a bone list in one call (heads, tails, parents, roll, deform) |
| `rig_bind` | Skins meshes with automatic (heat), envelope or empty weights and reports weighted vertices per bone and any left unweighted |
| `pose_keys` | Up to 512 bone poses per call, with interpolation, easing and looping |
| `animate` | Keys any animatable setting by address: object transforms, light energy, material inputs, shape key values, camera lens, modifier settings |
| `shape_key` | A morph target from a box or vertex group (move or scale, soft falloff) |
| `nla_strip` | Lays actions out as NLA strips (repeat, scale, blend) |
| `bake_anim` | Bakes constraints, IK and NLA into plain keys that game engines can play |
| `turntable` | A seamless 360 degree camera orbit around an object |
| `anim_info` | Actions, channels, NLA tracks, bones, shape keys and constraints |

`export_model` brings a skinned mesh's armature along automatically. The GLB carries the skin, the actions as separate clips and the morph targets. The test suite plays every clip in three.js and checks that it moves the model, and checks that Bevy loads the skin and the clips.

**`render` toolset** (enable with `toolsets {"enable":["render"]}`):

| Tool | What it does |
|---|---|
| `render_animation` | Render a timeline or sequencer edit with sound to H.264 MP4/MKV, VP9 WebM or ProRes MOV, or write a PNG/JPEG/EXR/WebP image sequence. Range and nominal integer fps apply to this render only. The video reply includes the scene divisor `fps_base`. The configured rate is `fps / fps_base`, including when `fps` is overridden. Video requires `step=1`. Larger steps sample image sequences only. |
| `render_passes` | One frame with depth, mist, normal, position, vector, UV, AO, emission, shadow, light components, index and cryptomatte passes in a multilayer EXR; returns the channel list |
| `camera_lens` | Perspective, orthographic or panoramic; focal length, sensor, clipping, shift and depth of field, checked before anything changes |
| `light_rig` | Three-point, studio, rim or outdoor lighting aimed at a subject, sized to it, with a colour temperature; a new rig replaces the old one |
| `world_sky` | Physical sky, two-colour gradient, HDRI from the workspace or a flat colour, with strength and rotation |
| `render_settings` | fps, frame range, motion blur, exposure, gamma, AgX/Filmic contrast looks, simplify, bounces, caustics, persistent data |
| `compositor` | An effect chain on every render: glare/bloom, exposure, contrast, hue/saturation, colour balance, vignette, lens distortion, blur, sharpen, denoise, tint, mask cut-outs, green-screen keying, render over footage; starts from the render or a movie clip |

**`vfx` toolset** (enable with `toolsets {"enable":["vfx"]}`):

| Tool | What it does |
|---|---|
| `rigid_body` | Active or passive rigid bodies with shape, mass, friction, bounce and damping, plus world gravity, substeps and frame range |
| `rigid_connect` | Fixed (breakable), point, hinge with limits, slider, piston, generic, spring or motor joints |
| `particles` | Emitters (count, lifetime, velocity, gravity, spin; halos, paths, object or collection instances) and hair with children |
| `force_field` | Wind, force, vortex, turbulence, drag, harmonic, magnetic, charge and fluid-flow fields |
| `cloth` | Fabric presets (cotton, silk, denim, leather, rubber), pinning by group or by the top of the mesh, pressure, self collision |
| `soft_body` | Jelly and wobble with mass, stiffness, bend, friction and shape memory |
| `collision` | Lets meshes block cloth, soft bodies and particles |
| `fluid` | Mantaflow smoke, fire or liquid: domain, flows, obstacles, resolution; the cache stays in the workspace |
| `ocean` | An animated ocean surface with spectrum, choppiness, wind and foam |
| `bake_physics` | Bakes every simulation over a frame range and reports where things ended up |
| `sim_to_keys` | Rigid bodies become location/rotation keys, and cloth, soft body and ocean become per-frame shape keys (glTF morph targets), so engines can play them |
| `particles_to_objects` | Freezes instanced particles into linked copies for export (scattered rocks, debris) |
| `physics_info` | Which objects carry which physics, cache states, gravity |

The test suite drops crates, drapes a pinned banner, bakes both to keys and morph targets, exports a GLB and plays it in three.js and Bevy. Fluids need the Blender app: Mantaflow aborts inside the `bpy` Python module (even Blender's own Quick Smoke does), so there `fluid` refuses before changing anything.

**`tracking` toolset** (enable with `toolsets {"enable":["tracking"]}`):

| Tool | What it does |
|---|---|
| `clip_load` | Footage from the workspace (image sequence or video) as a movie clip; matches the scene's frame range and resolution |
| `track_features` | Detects corners or follows given points through an image sequence with normalized cross-correlation, sub-pixel refinement and motion prediction; writes Blender tracks and reports how far each moved |
| `clean_tracks` | Disables short tracks so the solver ignores them |
| `track_info` | Tracks, frame ranges, positions and the solve error |
| `track_to_empty` | A moving empty that follows a track in front of the camera, to attach CG to the footage |
| `solve_camera` | Blender's libmv camera solve from the tracks, then a scene set up to match (camera follows the solve) |
| `mask` | Rotoscoping masks from circles, rectangles and polygons, added or subtracted, optionally following a track |

The tracker is our own numpy code, so it runs headless and reports exactly what it found. The camera solve uses Blender's libmv through a borrowed Clip Editor area. In the test suite it solves a 24-frame parallax shot rendered by the tool itself, with about 1.7 px reprojection error. The compositor gained `mask`, `keying` (green screen) and `over_clip` (render over footage) effects, and can start from a clip instead of the render.

**`video` toolset**: Video Editing and Storyboarding (enable with `toolsets {"enable":["video"]}`):

| Tool | What it does |
|---|---|
| `scene_use` | Switches to another scene, or creates one, to cut an edit or animatic in its own scene |
| `strip_add` | Movie (with its audio), image or image sequence, sound, another scene through a chosen camera, colour, text, adjustment layer, movie clip or mask |
| `strip_edit` | Move, trim, mute, opacity, blend mode, volume, pan, reverse, saturation, transform, fades, colour modifiers, remove |
| `strip_split` | Cuts a strip at a frame (soft or hard) |
| `transition` | Cross dissolve, gamma cross or wipe, making the overlap for you |
| `vse_info` | The edit at a glance: strips by time and markers |
| `markers` | Timeline markers; a marker with a camera cuts to it |
| `storyboard` | A camera per shot bound to markers, plus an animatic scene with each shot as a strip, captions and crossfades |

`render_animation` exports the edit with sound (AAC, or Opus for WebM). For a faster video draft, reduce the resolution and keep every frame so the picture stays in sync. When FFmpeg is available, the test suite decodes an MP4 and checks that two flashes line up with their tones.

**`advanced` toolset**: the rest of Blender, type-checked, still without raw Python (enable with `toolsets {"enable":["advanced"]}`):

| Tool | What it does |
|---|---|
| `describe` | Reads any setting on an addressed target (`scene/render`, `objects/Cube/modifiers/Bevel`, `materials/Red/node_tree/nodes/...`), with types, ranges and enum options on request; lists modifier, constraint, node, socket and operator types; shows a node's sockets or an operator's settings |
| `set_props` | Sets any settings on a target, all or nothing, checked against Blender's own types, ranges and enum names; links data with `{"ref":"objects/Name"}` |
| `modifier` | Any of Blender's modifiers with settings; Geometry Nodes with a node group and named inputs; removed again if a setting is wrong |
| `constraint` | Any object or bone constraint with settings |
| `node_graph` | Builds or edits shader, geometry, compositor and texture node graphs and group sockets in one call; built on a copy and swapped in only when every node and link works |
| `run_op` | Runs an allowlisted Blender operator (mesh, uv, curve, armature, pose, anim, sculpt, paint, particle, physics, sequencer, clip, mask, node, transform, ...) in the right mode on the objects you name; meshes are restored if it fails |

What it refuses, by design: settings that hold file paths, driver expressions or scripts; text, library, preference and window-manager data; node types that run scripts (OSL) or read or write files; operators for files, scripts, add-ons, preferences, the UI and drivers; whole-number settings past Blender's normal range unless `beyond_soft` is set (huge segment or level counts can exhaust memory). Only Blender's typed data (RNA) is reachable, never Python attributes or functions.

Render drawings with `render` (pass `look: "standard"` for exact flat colors) or turn them into a sprite sheet with `render_sprites` (`directions: 1`, `elevation_deg: 0`).

## Claude Code plugin: a film and game studio

This repository is also a Claude Code plugin, **bgmcp**, and its own marketplace. It bundles the server config, 30 skills (8 of them slash commands) and 23 specialist agents, one per film or game craft and one or more per Blender workspace, each with its own tool allowlist. Start with **`/bgmcp:studio`**: it asks what you are making, the tradition and look, where you are starting and what you want out (or reads your own prompt), writes the brief, and runs the work through the agents with approval stops.

```text
/plugin install bgmcp --marketplace prateekmulye/blender-gpu-mcp
```

On Claude Code older than 2.1.275, run `/plugin marketplace add prateekmulye/blender-gpu-mcp` and then `/plugin install bgmcp@prateekmulye`.

It also installs a hook that asks you before any paid generation call (video, image, audio, 3D, upscale or GPU rental) from a connected provider such as Higgsfield, so credits are never spent without your yes. It asks for your Blender workspace folder and the server binary (default `blender-gpu-mcp` on your PATH). If you added the server by hand with `claude mcp add`, remove that entry so the tools are not listed twice. The skills also work without the plugin: copy a folder from [`skills/`](skills/) into `~/.claude/skills/`.

![Previs frames from /bgmcp:previs](docs/images/studio-previs.jpg)

**From an idea to hero frames, by tool calls only.** [`tests/studio_showcase.py`](tests/studio_showcase.py) runs the same steps the skills teach: a shot list, a hill set with scattered rocks, a blocked-out character with a turnaround sheet, golden-hour light with a fog box and a grade, four shot cameras with real lenses, moves, Track To aims and lens shift for thirds, then start and end frames, clay frames, depth and normal passes and an animatic MP4. It also gray-boxes a game arena and exports it with colliders. These are previs blockouts (cylinder body, sphere head) at draft size, proof that the pipeline runs end to end, not final art. The full-size run takes about 15 seconds on an M5 Pro (Blender 5.3, Metal).

| ![Turnaround](docs/images/studio-turnaround.jpg) | ![Level gray-box](docs/images/studio-level.jpg) |
|---|---|
| **Turnaround sheet** for consistent characters across shots and AI generations | **`/bgmcp:level`** gray-box with player metrics, landmark and cover, exported as GLB with trimesh colliders |

### Commands

| Command | What it does |
|---|---|
| `/bgmcp:studio [what you want]` | The guided entry point: four questions (or your own prompt), a production brief, then the right agents in the right order |
| `/bgmcp:film [idea]` | The whole film pipeline, pausing for your approval after the shot list, the previs and the hero frames |
| `/bgmcp:shotlist [idea] [runtime]` | Logline, beat sheet and a `shotlist.json` with sizes, lenses, camera positions, moves, light, sound and prompts |
| `/bgmcp:previs [shotlist.json]` | Sets, characters, one camera per shot, moves, composition, an animatic MP4 and a critic's review |
| `/bgmcp:hero-frames [shots] [tier]` | A `handoff_pack` per shot (start and end frames, clay, depth, normals, edges, pose, exact camera) and `prompts.md` built from each pack's camera facts |
| `/bgmcp:shot [description]` | One finished CG shot: set, light, camera move, effects, look frame, final render |
| `/bgmcp:level [brief] [budget]` | A playable gray-box level with metrics, review renders and a GLB with colliders |
| `/bgmcp:festival-check [file] [contest]` | Runtime, resolution, aspect, codec and audio checks, plus the rules a file can't prove |

### Agents

Each agent preloads the skills of its craft and sees only the tools of its craft (`scripts/agent_tools.py` writes and checks every allowlist). They learn from published methods of working filmmakers, actors and animators, with sources in each skill's `reference.md`, and never imitate a real person's likeness, voice or name.

Start agents through `/bgmcp:studio`, which switches on each agent's toolsets before starting it. If you start an agent yourself, first enable the toolsets in its row of [`skills/studio/SKILL.md`](skills/studio/SKILL.md): an agent only sees tools that were on when it started.

| Agent | Role |
|---|---|
| `story-director` | Shapes the story: logline, world rule, beat sheet with timings, runtime plan and shotlist.json in the film-pipeline format, and critiques a story against festival judging criteria. |
| `screenwriter` | Writes and rewrites screenplay pages in Fountain from a beat sheet: scenes with given circumstances, objectives and subtext, dialogue that plays as action, song lyrics placeholders and action lines a layout artist can stage. |
| `performance-director` | Directs performance like an acting coach for CG and AI-video characters: writes an acting sheet per shot (given circumstances, objective, obstacle, action verbs per beat, psychological gesture, thinking hold) from Stanislavski, Stella Adler, Michael Chekhov and Ed Hooks methods, and reviews blocked animation against it. |
| `action-director` | Designs fights, chases and stunts: an action brief with a story job, start disadvantage, turns and earned finish, a top-view choreography map, stuntvis blocking with stand-in rigs in Blender and coverage that keeps geography readable. Grounded in Jackie Chan's principles as analysed by Tony Zhou and Chad Stahelski's published interviews. |
| `layout-artist` | Does layout for each shot like an animated-feature layout department: places and animates shot cameras with real lenses, stages characters and props for the camera, sets shot lengths and builds the layout animatic, adding or removing shots where staging demands. |
| `cinematographer` | Director of photography for previs and final shots: lens and format choice (including large-format and IMAX-style framing), camera moves with a story reason, composition, motivated light, haze and grade, from published methods of working DPs (van Hoytema, Deakins, Lubezki, Senthil Kumar) and animated-feature layout. |
| `storyboard-artist` | Draws storyboards and 2D animatics in Blender with Grease Pencil over or beside 3D blockouts: thumbnails, panels per shot with arrows for camera and character moves, captions, and a timed board animatic in the Video Sequencer. |
| `production-designer` | Designs and builds the world: locations, sets, set dressing, architecture, terrain and scatter, period and cultural research, palette per location, and procedural kits with geometry nodes. |
| `modeler` | Models hard-surface and stylised props, vehicles, buildings and set pieces by rule: clean topology, bevels, booleans, curves and text, mesh health checks, UV unwrap and texel density, and export to glTF with a budget. |
| `sculptor` | Sculpts organic characters, creatures and natural forms: remesh, primary to tertiary forms with brush strokes, a low-poly copy, UVs and a normal-map bake for engine use. |
| `lookdev-artist` | Develops materials and the look of assets: physically based materials, painted or stylised shading, node-based materials, texture checks and turntables under neutral and shot lighting, so characters and props look the same in every shot. |
| `rigger` | Builds rigs that animators can act with: armatures with sensible bone names, automatic weights checked on extreme poses, constraints and IK where needed, and face shape keys (brows, blinks, mouth shapes) named for the acting sheets. |
| `character-animator` | Animates characters, creatures and props from acting sheets and action briefs: blocking in stepped keys, splining, offsets and arcs, face keys, cycles and NLA layering, in the timing style of the look (on ones, twos or threes). |
| `stylization-artist` | Turns CG into a chosen non-photoreal style and keeps it consistent: stepped timing rules, Grease Pencil line art over 3D, no-blur and print-offset effects in the compositor, painted-texture rules and 2D effect layers, for comic-book, painterly, anime or stop-motion looks. |
| `lighting-artist` | Lights shots for mood and continuity: key, fill, rim and practicals motivated by the set, sky and sun, haze, exposure and light linking to separate subjects, with per-shot light keyed to the story. |
| `compositor-colorist` | Composites and grades: render passes, glare, lens and vignette, keying, masks, renders over footage, and a consistent grade per sequence in Blender's compositor. |
| `vfx-supervisor` | Plans and builds effects: rigid-body destruction, cloth, soft bodies, particles, smoke and fire, liquids and oceans, force fields, bakes and sims converted to keyframes, lit and rendered to sit in the shot. |
| `matchmove-artist` | Puts CG into live footage or AI-generated plates: loads the clip, tracks features, cleans tracks, solves the camera, builds masks, ingests AI video as image sequences and checks continuity against the Blender camera. |
| `editor` | Cuts the film in Blender's Video Sequencer: assembles shots and animatics, trims, splits, transitions, markers and music timing, using Walter Murch's Rule of Six (emotion, story, rhythm first) and the tradition's editing grammar (continuity cutting, song cutting to music, the interval). |
| `ai-video-supervisor` | Bridges Blender and AI video and image models: builds conditioning packs (beauty, clay, depth, normal, edges, pose, camera) at the right quality tier, writes model-specific prompts from the shot list and acting sheets, recommends models (and image layering or relighting models for compositing), quotes cost and asks before any paid generation, then brings clips back and checks continuity. |
| `level-designer` | Designs playable spaces: gray-box levels at player scale, sightlines, landmarks and critical path, cover and verticality, lighting for wayfinding, and GLB export with a budget. |
| `technical-artist` | Gets assets from Blender into game engines and pipelines: glTF exports with budgets, LODs and low-poly bakes, sprite atlases for Phaser and Bevy, baked animation and sims, asset library publishing and performance checks. |
| `shot-critic` | Reviews rendered frames, contact sheets and animatics like a director of photography, editor and festival juror, against the brief's tradition and look, and returns a ranked fix list. |

| Blender workspace | Agents |
|---|---|
| Layout | layout-artist, production-designer, level-designer |
| Modeling, UV Editing | modeler |
| Sculpting | sculptor |
| Shading, Texture Paint | lookdev-artist |
| Animation | rigger, character-animator, action-director (stuntvis) |
| Rendering | lighting-artist, cinematographer |
| Compositing | compositor-colorist, stylization-artist |
| Geometry Nodes, Physics | production-designer, vfx-supervisor |
| 2D Animation, Storyboarding | storyboard-artist |
| Motion Tracking, Masking | matchmove-artist |
| Video Editing | editor |
| Scripting | none, by design: there is no raw Python |

### Built on what wins

The film skills follow what the winners of the 2026 Higgsfield Global Film Festival did (5,000 films, $1M in prizes): one simple visual premise, character and set designs locked before shooting and reused as references, a naming system for every asset, and fixing only the broken frames of a shot. Blender adds what prompt-only pipelines lack: one set seen from every camera, real lenses and blocking, and start and end frames that match across cuts, all before a single paid generation. Sources and the 2026 rules are in [`skills/film-pipeline/reference.md`](skills/film-pipeline/reference.md). Contest rules change per edition, so the skills tell Claude to read the current rules and to ask before spending any credits.

### All skills

| Skill | When Claude uses it |
|---|---|
| [`acting-methods`](skills/acting-methods/SKILL.md) | Use when a character has to act - a scene, a reaction, a look, a gesture - in previs, animation or an AI-video prompt. Turns the published methods of Stanislavski (given circumstances, objectives, the through-line), Stella Adler (imagination, actions over feelings), Michael Chekhov (psychological gesture) and Ed Hooks (acting for animators) into an acting sheet per shot, then into pose_keys, shape_key and animate calls. Not for timing basics (animation-acting) or fight choreography (action-design). |
| [`action-design`](skills/action-design/SKILL.md) | Use when designing a fight, chase, stunt or any action sequence for film, animation or a game cinematic. Geography first, a top-view choreography map, stuntvis blocking with simple rigs in Blender, then camera coverage that keeps the action readable. Built on published principles (Jackie Chan's action comedy as analysed by Tony Zhou, Chad Stahelski's interviews on John Wick). Not for physics destruction (film-vfx) or acting beats in a dialogue scene (acting-methods). |
| [`ai-video-handoff`](skills/ai-video-handoff/SKILL.md) | Use when Blender previs must feed an AI image or video model (Higgsfield, Seedance, Veo, Kling, Runway, Luma, LTX, Wan VACE, Cosmos Transfer and similar) or when a generated clip comes back into Blender - handoff_pack renders the conditioning pack (start/end frames, depth, normals, edges, pose, exact camera, control videos) at a quality tier, plate_ingest brings the clip in, continuity_check measures drift and says whether to reuse the Blender camera. Also covers spending rules. Not for fully rendered CG shots (cinematography plus film-vfx). |
| [`animation-acting`](skills/animation-acting/SKILL.md) | Use when animating anything that should feel alive - characters, creatures, props, vehicles or cameras - for film or games. Timing and spacing, easing, anticipation and overshoot, arcs, holds, cycles and layered actions, mapped to animate, pose_keys, shape_key, nla_strip and bake_anim settings. Not for physics simulations (film-vfx, physics-for-games) or camera framing (cinematography). |
| [`animation-styles`](skills/animation-styles/SKILL.md) | Use when a film or game should not look like default CG - a comic-book graphic look, a painterly look, anime-style limited animation or a stop-motion feel. Gives the published thinking behind each family (the 12 principles, Spider-Verse's twos and ink lines, Arcane's painted textures and 2D effects) and verified blender-gpu-mcp recipes - stepped keys on twos, Grease Pencil line art over 3D, no motion blur, colour misregistration in the compositor. Not for timing basics (animation-acting) or colour grading (lighting-and-color). |
| [`blender-gpu-mcp`](skills/blender-gpu-mcp/SKILL.md) | Use first whenever you drive Blender through the blender-gpu-mcp server. Covers toolsets, token-saving habits, the workspace sandbox, budgets, common pitfalls and which skill or /bgmcp command to load for a film, game or asset task. |
| [`characters-and-consistency`](skills/characters-and-consistency/SKILL.md) | Use when designing, blocking out, sculpting, rigging or posing a character for a film or game, and when making character turnaround and expression sheets that keep a character identical across every shot and every AI video generation. Covers proportions, silhouette, naming, turnarounds, shape-key expressions and rigs. For a game-ready sculpt to engine pipeline load sculpt-to-game-character as well. |
| [`cinematography`](skills/cinematography/SKILL.md) | Use whenever you place, aim, move or frame a camera for a film shot, previs, trailer or cinematic game scene. Shot sizes, lens choice by feel, composition (thirds, headroom, lead room), the 180-degree rule, camera moves (push, crane, orbit, dolly zoom, handheld) and depth of field, each mapped to exact blender-gpu-mcp calls. Not for sprite or turntable cameras (render_sprites and turntable handle those). |
| [`edit-and-animatic`](skills/edit-and-animatic/SKILL.md) | Storyboard a sequence with a camera per shot, build an animatic with captions and crossfades, and cut a video edit with footage, music, titles, fades and transitions. Exports an MP4 with sound. |
| [`environment-and-sets`](skills/environment-and-sets/SKILL.md) | Use when building a location, set, landscape or interior for a film shot or a game scene - terrain, buildings, scattered rocks and trees, sky backdrops, depth layers and set dressing - at real-world scale with the camera in mind. Not for a single prop (game-prop) or a playable level layout (game-level-design), though both reuse these steps. |
| [`film-pipeline`](skills/film-pipeline/SKILL.md) | Use for any short film, trailer, music video, AI film contest entry (Higgsfield and similar) or animated story. The master plan from idea to delivered video, what contest winners did, the shot-list format every other film skill reads, and which skill or command handles each stage. Not for a single still or product shot (product-turntable) or game assets (game-prop, game-level-design). |
| [`film-traditions`](skills/film-traditions/SKILL.md) | Use when the user names a filmmaking tradition or market - Hollywood studio style, Indian popular cinema (Hindi, Telugu, Tamil and other industries, with song sequences, the interval and hero framing), anime, European art-house, or an animated-feature look - and the story, shot list, edit and look should follow that tradition's grammar. Gives the structure and visual rules of each, with sources, and what each means for the shot list and previs. Not a style-of-animation guide (animation-styles) or a genre guide. |
| [`film-vfx`](skills/film-vfx/SKILL.md) | Use for cinematic effects rendered in Blender - fire, smoke, explosions, destruction, debris, dust, rain, snow, sparks, magic glows, ocean and splashes - with the shot, scale and render cost in mind. Maps each effect to vfx and render toolset calls. Not for CG in live footage (vfx-shot) or game-ready baked physics (physics-for-games). |
| [`game-level-design`](skills/game-level-design/SKILL.md) | Use when designing a playable game space - arena, platformer course, dungeon, town, racing track or puzzle room - from gray-box to an engine-ready GLB with colliders for three.js, Phaser or Bevy. Player metrics, landmarks, sightlines, cover, flow, modular grid pieces and export. Not for a single prop (game-prop), a 2D sprite (sprite-animation-2d) or a non-playable film set (environment-and-sets). |
| [`game-prop`](skills/game-prop/SKILL.md) | Model, unwrap, texture and export a game-ready prop (crate, barrel, weapon, furniture, building piece) as a GLB that loads in three.js and Bevy within a phone, web or desktop budget. |
| [`lighting-and-color`](skills/lighting-and-color/SKILL.md) | Use when lighting a shot or scene for mood (golden hour, night, noir, horror, sci-fi, overcast, interior practicals), adding atmosphere and haze, and grading the image (contrast look, exposure, bloom, colour balance, vignette). Maps each mood to exact world_sky, add_light, light_rig, node_graph, render_settings and compositor calls. Not for product studio lighting alone (product-turntable covers that). |
| [`physics-for-games`](skills/physics-for-games/SKILL.md) | Simulate rigid-body destruction, falling props, cloth flags or capes, soft bodies and oceans in Blender, bake them, and convert them into keyframes and morph targets that three.js and Bevy play without a physics engine. |
| [`procedural-environment`](skills/procedural-environment/SKILL.md) | Build terrain, scattered foliage or rocks and kitbashed structures with Geometry Nodes, modifiers and particle scattering, then freeze them into exportable meshes for game levels. |
| [`product-turntable`](skills/product-turntable/SKILL.md) | Light, frame and render a product, prop or character as a polished still or a seamless turntable video (MP4/WebM), with studio lights, sky or HDRI, depth of field and a compositor finish. |
| [`sculpt-to-game-character`](skills/sculpt-to-game-character/SKILL.md) | Sculpt a character or creature, make a game-ready low-poly copy with a baked normal map, rig and skin it, key a few animation clips and export a skinned GLB that plays in three.js and Bevy. |
| [`sprite-animation-2d`](skills/sprite-animation-2d/SKILL.md) | Draw and animate 2D characters or effects frame by frame with Grease Pencil and export a transparent sprite atlas with Phaser JSON and a Bevy grid, or render 3D models to 4/8-direction sprites. |
| [`vfx-shot`](skills/vfx-shot/SKILL.md) | Put CG into live footage. Load the shot, track features, solve the camera, place and light CG on the solved scene, and composite the render over the plate with masks or green-screen keying. |

Every example in every skill is checked against the server's real tool schemas by `tests/skills_check.py --schemas` (run by `scripts/check.sh --e2e`), so a skill can't teach Claude an argument the server would refuse.

## What an export gives each engine

`export_model` writes `crate.glb` and `crate.asset.json`. The manifest (`bgmcp.asset/1`) holds SHA-256 checksums, triangle and material counts, bounds in glTF space, a budget verdict (`phone`, `web` or `desktop`), and `review: "pending"`, so your game can require a person's approval before shipping an asset.

- **three.js**: `new GLTFLoader().load('crate.glb', ...)`. Collider hints arrive in `object.userData.collider`; keyframes arrive as `gltf.animations`.
- **Bevy**: `asset_server.load(GltfAssetLabel::Scene(0).from_asset("crate.glb"))`. Hints arrive as `GltfExtras`.
- **Godot** (not tested yet): drop the `.glb` into the project. Hints should arrive as node metadata.

**Renders show more than glTF can carry.** Base color, metallic, roughness, emission, alpha and transmission export. Dispersion, thin film, thin wall, coat and sheen only show in Blender renders and sprite atlases; the GLB leaves them out, so game engines will not show them.

`render_sprites` writes `hero.png` (atlas), `hero.json` (Phaser JSON-hash atlas) and `hero.asset.json` with the grid and per-animation frame ranges:

- **Phaser**: `this.load.atlas('hero', 'hero.png', 'hero.json')`, then build animations from `sprite.animations.<name>.frames`.
- **Bevy**: `TextureAtlasLayout::from_grid(UVec2::splat(frame_size), columns, rows, None, None)`, with animation indices `grid_first..=grid_last`.

## Studio asset and shot publishes

Enable the opt-in `studio` toolset with `--toolsets studio` or `toolsets {"enable":["studio"]}`.

1. Author a collection using local data. Pack supported external media in Blender before publishing. Call `asset_publish {"name":"beacon","version":1,"collection":"Signal Beacon"}`. Omit `collection` to publish the active scene's collection tree.
2. Open or create a shot and call `asset_link {"name":"beacon","version":1}`. The linked collection comes from that version's verified library. A subsequent asset publish uses a new version number. Existing shots keep their explicit pins.
3. Call `shot_publish {"name":"establish","version":1}` to save the current Blender file and record the frame range and the exact pinned assets. Blender stores relative library paths. To revise it in desktop Blender, open the publish, use **Save As** to create an authoring copy outside `studio/` with **Remap Relative** on, then edit and publish a new shot version.
4. Reopen or submit the shot's `shot.blend` from the same project layout. To move it to a clean machine, copy the entire `studio/` tree. Check the file sizes and SHA-256 hashes in `publish.json` before rendering. Write render outputs outside `studio/`. Give render workers a read-only mount for the publish tree.

Asset publishes contain `studio/assets/<name>/vNNNN/asset.blend`. Shot publishes contain `studio/shots/<name>/vNNNN/shot.blend`. Each version also contains a `publish.json` manifest. Names are lowercase portable identifiers, beginning with a letter. Version numbers run from 1 through 9999. A completed publish cannot be replaced through the publish tools. Use trusted authoring files and storage with controlled access. Filesystem administrators can still change files directly. The pilot supports self-contained media and pinned asset libraries. Unpacked file references, unmanaged compositor file outputs, and non-studio libraries fail publish validation. Keep external simulations, add-on resources and farm output paths managed separately. Publish calls run outside scene-rollback batches and are skipped during journal replay.

### Artist handoff for Texture Paint

In desktop Blender, save the edited image in the Image Editor before packing it. Pack the image, save an authoring copy outside `studio/`, and call `asset_publish` from that copy. If Texture Paint leaves a linked Essentials brush in the authoring copy, the studio publisher can reject that library. In Blender 5.3.0, Outliner purge can remove the brush while leaving its Library entry even after save and reopen. The desktop check below removes the Library entry with Blender Python only after verifying it is the stock Essentials brush library and contains only unused brushes. Keep that cleanup confined to a disposable authoring copy and preserve its material and image dependencies. Use `asset_link` with the new asset version and `shot_publish` for delivery.

Run the desktop check in a graphics-enabled Blender 5.3.0 session. `NEW_FOLDER` must not exist.

```bash
BLENDER_PATH=/path/to/Blender python3 tests/texture_paint_relocation.py target/debug/blender-gpu-mcp NEW_FOLDER
```

The check paints a UV-mapped material with Blender's stock brush, rejects the unpacked image, then publishes the packed asset and a shot pinned to it. Only `studio/` is copied to the new location. A fresh desktop profile reopens the shot and measures decoded pixels, packed file bytes, shader binding, UVs, color space, and publish hashes. Brush strokes and packing are artist steps in this workflow.

## Testing

Everything runs locally; no CI minutes are needed:

```bash
scripts/check.sh                       # fmt, clippy, unit tests, policy checks
BLENDER_PATH=/Applications/Blender.app/Contents/MacOS/Blender scripts/check.sh --e2e
BLENDER_PATH=... python3 tests/studio_showcase.py target/release/blender-gpu-mcp ./ws   # film and level recipes
python3 tests/live_check.py target/debug/blender-gpu-mcp /Applications/Blender.app/Contents/MacOS/Blender "$(mktemp -d)"   # live mode, opens Blender windows
```

`--e2e` also runs `tests/session_check.py`: it kills Blender mid-session and restarts the server, and checks the scene comes back (autosave plus journal replay), that atomic batches roll back, and that progress notifications arrive.

`--e2e` drives real Blender over MCP: it builds, animates, renders, exports and renders a sprite atlas, and checks that sandbox escapes fail. It then loads the results with the Khronos glTF Validator, three.js `GLTFLoader`, Phaser 4 in headless Chromium, and Bevy 0.20's own glTF and image loaders.

For the versioned studio publish workflow, see [rendering and recovery with Flamenco](docs/flamenco-studio-pilot.md).

Without a Blender install (for example on a Linux box), `tests/fake-blender.sh` runs the same bridge on the official `bpy` wheel (`pip install bpy==5.3.0`).

## FAQ

**How do I connect Blender to Claude Code?** Install Blender 5.3 and the server (`cargo install --git https://github.com/prateekmulye/blender-gpu-mcp --locked`), then `claude mcp add blender-gpu-mcp -- blender-gpu-mcp serve --workspace ~/BlenderAssets`. Claude Desktop, Cursor and other MCP clients use the same command.

**Does it run Python that the AI writes?** No. The model can only call the typed tools above. See [SECURITY.md](SECURITY.md).

**Does it use the GPU on an M1 to M5 Mac?** Yes, Cycles renders on Metal by default. The first Metal render compiles shaders once and can take a few minutes.

**Which engines can load the exports?** three.js and Bevy for GLB (skins, clips, morph targets; both checked by the test suite; Godot should work but is not tested yet), Phaser and Bevy for sprite atlases.

**Is it free? Does it collect data?** Free under GPL-3.0-or-later, with no telemetry and no network client.

## Listings

- mcp-name: io.github.prateekmulye/blender-gpu-mcp
- Website: <https://prateekmulye.github.io/blender-gpu-mcp/>

## License

GPL-3.0-or-later. Blender add-ons that use the `bpy` API must be GPL, and the server embeds the add-on, so the whole project uses one license. Assets you make with it are yours: the license covers this tool, not its output.

Built for Zibble and shared for anyone making games on a Mac. Blender is a trademark of the Blender Foundation; this project is not affiliated with or endorsed by it.
