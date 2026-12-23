# blender-gpu-mcp

**A fast, safe MCP server for Blender, built Apple Silicon first.** ([Website](https://prateekmulye.github.io/blender-gpu-mcp/)) One native Rust binary lets Claude (or any MCP client) model, render and export game-ready assets in Blender 5.3, with Cycles running on the Metal GPU of your M-series Mac.

- **Apple Silicon first.** Ships as one universal macOS binary (arm64 + x86_64) built with `lipo`. No Python environment, Node runtime or Rosetta to install. Linux builds and passes the same test suite (on the `bpy` wheel); Windows builds from the same code but has not been tested.
- **GPU rendering by default.** Cycles uses **Metal** on Apple Silicon, then OptiX, CUDA, HIP or oneAPI elsewhere, with GPU denoising (OpenImageDenoise on Metal). It falls back to CPU only when no GPU backend exists, and says so. Tested on Metal (Apple M5 Pro) and on CPU; the other GPU backends use the same Blender setting but have not been run.
- **Blender 5.3 features.** Gaussian splat import (`.spz`, splat `.ply`), and the newer Principled BSDF inputs: thin wall, transmission dispersion, thin film and diffuse roughness. Built and tested on Blender 5.3. The server starts on 4.2 or newer, but most toolsets use 5.x APIs and have only been tested on 5.3.
- **Safe by design.** No raw Python tool, loopback only with a 256-bit token, no telemetry, every path confined to one workspace folder. See [SECURITY.md](SECURITY.md).
- **Game-ready output.** GLB that the test suite loads in three.js and Bevy (+Y up, meters, no Draco, no required extensions; Godot should load it but is not tested yet), and sprite atlases for Phaser and Bevy. Every export comes with a manifest with checksums, stats and a performance budget verdict.
- **Release tooling ready.** `--locked` builds, `SHA256SUMS` for every archive, and an installer that refuses files that don't match. No binary release is published yet: install from source (below).

## Quick start

You need [Blender 5.3](https://www.blender.org/download/) and [Rust](https://rustup.rs) 1.82 or newer.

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

**What it costs in tokens.** By default the server lists 29 tools (24 KB). Turning on all optional toolsets lists 248 tools (365 KB). `serve --compact` lists 6 tools (4 KB) and still reaches all the others (see [Works with small models](#works-with-small-models)). Enabling only `handoff` adds 3 tools (5 KB); `precision` adds 5 tools (about 6 KB, most of it the script language summary). Enable only what a task needs. One Blender 5.3.0 replay of the physics showcase used 17 calls and about 10.8 KB of tool request and reply JSON, excluding discovery. Hardware timings and client token counts vary.

## Why another Blender MCP?

Before writing this we reviewed the existing servers. One had no Apple Silicon build, and its installer loaded an unverified native library into Blender's process. Another sent telemetry by default and let the model run any Python inside Blender. Both are serious risks on a developer machine. This server keeps the model to a fixed list of bounded operations, and it treats the Mac GPU as the main target, not an afterthought.

## How it compares

Checked 13 December 2026. Star counts and features change, so follow the sources. The other tools do things this one deliberately doesn't (run any Python, fetch assets, call AI generators), so pick by what you need.

| | **blender-gpu-mcp** | [MCP for Blender](https://github.com/ahujasid/blender-mcp) (ahujasid, ~37k stars) | [Blender Lab MCP](https://www.blender.org/?p=96198) (official Claude connector) | [rust-blender-mcp](https://github.com/EL4CTEO/rust-blender-mcp) | [StraySpark Blender MCP](https://www.strayspark.studio/blog/official-blender-mcp-server-comparison-2026) (commercial) |
|---|---|---|---|---|---|
| Runs model-written Python | **Never.** 248 typed tools with bounded inputs | Yes, `execute_blender_code`. Optional `BLENDER_MCP_SAFE_MODE=1` screens scripts | Yes. blender.org says it runs generated code with no guards and suggests a VM | Yes, `exec` (default `guarded`, or `off` or `full`) beside 21 typed tools | Off by default, can be granted |
| Socket auth | 256-bit token, loopback only | README: "no authentication or encryption" | Not stated | Token handshake on a local socket | Optional bearer token |
| Telemetry | None, enforced by a policy check in `scripts/check.sh` | A minimal anonymous usage record by default (content only if you opt in); `DISABLE_TELEMETRY=true` turns it off | Not stated | Not described | None (vendor claim) |
| File sandbox | One workspace, checked in Rust and again in Blender | Not described ([CVE-2026-66004](https://cve.report/CVE-2026-66004), a path traversal in the Poly Haven download tool, fixed in July 2026) | Not stated | Not described | Read and write path jails on by default (vendor claim) |
| Apple Silicon | Universal binary, Cycles on Metal by default | Python, runs where Blender runs | Blender 5.1+ | darwin-arm64 npm package since early December 2026 | macOS untested (vendor page) |
| Game-engine export | GLB + manifest (SHA-256, budget verdict), sprite atlases for Phaser and Bevy, tested in three.js, Phaser and Bevy | Through Python | Through Python | Through Python | Not checked |
| Impossible geometry | Solved for the camera and measured (`impossible` toolset) | Through Python | Through Python | Through Python | Not checked |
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

## Impossible geometry, solved and measured

AI video models draw a paradox from memory, so it drifts from frame to frame. In the [Impossible Videos benchmark](https://arxiv.org/abs/2503.14378), the best model tested produced a good impossible video for 37.3% of its prompts. The `impossible` toolset takes the other road: it solves the geometry, builds it as real Blender meshes, and measures that the illusion holds before anything is rendered or sent to a model.

| | |
|---|---|
| ![Impossible triangle with a moving camera](docs/images/impossible-orbit.gif) | ![Endless staircase](docs/images/impossible-stairs.gif) |
| **It stays impossible while the camera moves.** The beam lengths are solved again on every frame, and a bead travels round the loop | **A staircase that only climbs.** The ball never steps down and is back where it started. No cut, no compositing |
| ![Mirror object](docs/images/impossible-mirror.gif) | ![Portal](docs/images/impossible-portal.gif) |
| **One solid, two shapes.** The tube is round to you and a diamond in the mirror. Turn it halfway and they swap, very nearly | **Bigger on the inside.** The hall behind the door is three times larger than the door says, and a ball rolls through |
| ![Sphere eversion](docs/images/impossible-eversion.gif) | ![24-cell and Hopf fibration](docs/images/impossible-hyper.gif) |
| **A sphere turned inside out** with no tear or crease (it may pass through itself) | **Four dimensions.** A 24-cell and the Hopf fibration, turning in 4D |

Every clip comes from [`tests/impossible_showcase.py`](tests/impossible_showcase.py), by tool calls only, rendered with Cycles on a CPU.

**How the triangle works.** A real chain of beams can't close, so there is a join where the near end and the far end only line up in the picture. The solver picks beam lengths so that one trip round the loop moves you exactly along the line of sight, then cuts the chain with a plane through the camera, which is seen edge-on and so has no width. The proof is a test: move the join somewhere else and the picture must not change. In the test suite two staircases with different joins differ in 0 pixels.

**With an AI video model.** Depth maps reveal the real, broken shape, so `handoff_pack` warns when you ask for depth or edges of an impossible object. Send the beauty frames and normals instead. The [`impossible-geometry`](skills/impossible-geometry/SKILL.md) skill has the whole recipe. This last step has not been tried on a paid model yet.

**Limits.** Impossible and mirror objects are solved for one camera, so build them again if the camera changes. Depth of field, fog and cast shadows can give a join away. Portals need Cycles and must stay still. An actor on a loop must fit clear of the join, and the tool says when it doesn't.

## Two-way bridge to AI video models

The `handoff` toolset connects Blender previs to image and video models (Higgsfield, Seedance, Veo, Kling, Runway, Luma, and open models such as LTX, Wan VACE and Cosmos Transfer) in both directions, without the server ever touching the network:

- **`handoff_pack`** renders a shot's conditioning pack into `handoff/<shot>/`: start and end frames, clay frames, 16-bit inverse depth, camera-space normals, structure edges, an OpenPose-style skeleton from armatures, the exact camera per frame (intrinsics, OpenCV and Blender extrinsics) and, with `sequence`, control videos. `handoff.json` lists every file with its SHA-256 and gives the camera move in words with magnitudes ("steady push in (2.52 m)") for the prompt. Quality tiers `draft`, `standard`, `hero` and `cinema` go from 960 px EEVEE to 4K Cycles with metric depth.
- **`plate_ingest`** brings the generated clip back as numbered frames and a movie clip, conforms the scene, and compares aspect, fps and duration with the pack.
- **`continuity_check`** measures drift: how much of the previs structure the plate kept (chance-corrected), framing shift, SSIM and colour against the beauty frame. It returns pass, warn or fail and recommends reusing the Blender camera for compositing, or solving one.

- **Free local generation.** `scripts/localgen.py` turns a pack into a plate with an open-weights model on your own machine: LTX-2.5 on Apple Silicon through MLX (first and last frame, or a depth, edges or pose control video through an IC-LoRA), or any ComfyUI workflow you run (Wan 2.2 VACE-Fun and others), or with no GPU at all through Lightricks' LTX-2.5 Space on free Hugging Face ZeroGPU. No credits; the server itself still has no network code.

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

From source (Rust 1.82+): `scripts/release.sh` builds the universal binary and checksums into `dist/`, or `cargo build --release --locked` for your own machine only.

For versioned Fountain screenplays, run `python3 scripts/screenplay.py --help` from the extracted release archive or the source checkout. The script runs with Python 3 and uses its standard library.

Add it to Claude Code:

```bash
claude mcp add blender-gpu-mcp -- ~/.local/bin/blender-gpu-mcp serve --workspace ~/BlenderAssets
```

Options: `--blender PATH` (or `BLENDER_PATH`), `--workspace DIR` (or `BGMCP_WORKSPACE`, default `~/BlenderAssets`), `--live [--port 9876]`, `--http [--http-port 9877]`, `--no-resume`, `--toolsets core,...` (or `all`) to choose which toolsets are listed at start, `--compact` to list only six tools (for models with little context), and `--structured` to add MCP `structuredContent` to replies.

### Built to spend few tokens

- **Short replies.** Results are compact JSON text, floats rounded to 4 decimals, paths shown relative to the workspace. `structuredContent` (which repeats the same data) is off unless you pass `--structured`.
- **`batch`.** Up to 64 tool calls in one round trip, one short line per step, stopping at the first error unless `stop_on_error` is false.
- **`toolsets`.** Only enabled toolsets appear in `tools/list`. New areas (Grease Pencil, sculpting, VFX, video editing) ship as toolsets you switch on when you need them; the server sends `notifications/tools/list_changed` when the list changes.
- **Small previews.** `render` with `return_image` shows the model a downscaled copy (`preview_size`, default 384 px on the longest side) while the full-size PNG stays in the workspace.

### Works with small models

A list of a hundred tools is more than a small model can hold. This server also works with a small model on your own computer. Nothing here calls a model: these are plain functions any MCP client can use.

- **Six tools that reach all the rest.** `serve --compact` lists `find_tools`, `run_tool`, `guide`, `list_objects`, `scene_check` and `render`. The model searches in everyday words ("make the flag wave in the wind"), gets the matching tools with their arguments, and runs one by name.
- **Safe argument repair.** Small models slip: a color as `"#ff0000"`, a list as text, `colour` for `base_color`. The server fixes a slip only when there is one possible meaning, says in the reply what it changed, and never touches valid arguments. Anything that would need a guess is refused, with "did you mean" and the full list of arguments.
- **No sums to place things.** `add_primitive` and `transform` take `"on": "ground"` or `"on": "Table"` and set the exact height from the real surface, turned or curved. Replies give the object's size, bottom and top.
- **Eyes for models without vision.** `scene_check` measures the picture: which objects are in frame and how large, what hides them, what floats or cuts into something else, and whether it is too dark or blown out. It says what to fix.
- **The skills work in every client.** All skills and roles from the Claude Code plugin are served as MCP prompts and resources, and through the `guide` tool for clients that have neither.

**Measured, not promised.** [`bench/models.py`](bench/models.py) gives a model 20 small jobs, such as "Move the Vase so it stands on the Table", and measures the Blender scene afterwards. It works with any OpenAI-compatible server (llama.cpp, Ollama, LM Studio, vLLM or a hosted one).

Three free models, run on four CPU cores, one try per job. "Before" is this server without the features above:

| Model | All 20 jobs: before | with `--compact` | 12 jobs we tuned on | 8 jobs we did not |
|---|---|---|---|---|
| Granite 4 Tiny | 4 | 8 | 2, then 5 | 2, then 3 |
| Qwen3-4B | 4 | 6 | 2, then 3 | 2, then 3 |
| gpt-oss 20B | 9 | 14 | 4, then 10 | 5, then 4 |
| Together | 17 of 60 | 28 of 60 | 8, then 18 of 36 | 9, then 10 of 24 |

Read the last column first. We improved the tools while looking at the first 12 jobs, and on the 8 we had not looked at the gain is one job, which one try per job can't tell from luck. What is certain is that the model reads about half as much text (2,800 tokens in the final request on average, against 5,900). The smallest models still fail most jobs. Each reply was cut at 2,000 tokens in both versions, and the model server's own errors count as failures unless the scene was already right. Every run is in [`bench/results/`](bench/results).

`find_tools` had the right tool among its five answers for 80% of 104 requests that were not used to build it. Another model (Qwen3-4B) wrote them from the tool descriptions, one per tool, and the vague ones were kept.

## Precision modeling in milliseconds

The `precision` toolset builds hard-surface and CAD parts inside the server, without starting Blender: exact booleans, bevels by edge group, shells, hole patterns in one cut, revolves, sweeps, gears and threads, with a watertightness check after every statement and an automatic rollback when a script would break it. The kernel is an in-tree fork of [Sculta](https://github.com/wrong-nebula/sculta) (GPL-3.0-or-later, see [crates/NOTICE.md](crates/NOTICE.md)).

- **`precise_model`** runs a script (`flange = box(4, 2, 0.4) | cut(cyl(0.25, 1), at=[(1.4,0.5,0),(-1.4,0.5,0)])`) and replies with each part's counts, watertightness, genus, volume and bounds, plus lint findings. `preview` returns an image at once; `place` puts the parts in Blender.
- **`precise_inspect`** gives scene facts, one part's recognized features (holes, bosses, planes) or a full assembly lint (overlaps, floating parts, slivers).
- **`precise_tx`** checkpoints, rolls back, undoes or resets.
- **`precise_export`** writes `.glb .obj .stl .3mf .step`, a dimensioned `.svg` drawing or a `.png` preview inside the workspace.
- **`precise_place`** puts parts into the Blender scene as meshes. Placing again replaces the geometry and keeps the object's materials, so shape and shading can be iterated separately.

On Sculta's 12-task hard-surface benchmark (flange, L-bracket, pipe tee, slotted block, stepped shaft, table, beveled enclosure, hex nut, mug, bowl, arched bridge, chess pawn), all 12 parts pass its strict checks. Script to exported GLB takes about 5 ms per part in a Linux container, against about 210 ms per part for the same parts built with Blender booleans through this server. Output is byte-identical across runs. Script loads can only read mesh files inside the workspace, never hidden files, and the kernel never starts processes or opens sockets. The [`hard-surface-precision`](skills/hard-surface-precision/SKILL.md) skill shows the workflow.

## Tools

| Tool | What it does |
|---|---|
| `blender_status`, `gpu_info`, `list_objects`, `list_workspace` | Read-only checks (`gpu_info` shows which GPU backend Cycles will use) |
| `find_tools`, `guide` | Search every tool in plain words; read the skills and roles |
| `scene_check` | Measure the shot without looking: framing, hidden or floating objects, overlaps, light |
| `run_tool` (compact) | Run any tool by name, for `serve --compact` |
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
| `sculpt_probe` | Read a nearby base-mesh vertex and its world position in nanometers for a local edit |
| `sculpt_micro_edit` | Preview and apply a displacement limited by distance along connected mesh edges, with a stale-anchor check |
| `sculpt_detail` | Procedural surface detail (clouds, voronoi, noise, marble, stucci, wood) |
| `sculpt_lowpoly` | A low-poly copy at a triangle budget for games |
| `bake_normals` | Bakes the sculpt into a normal map for the low-poly copy and wires it into its material; the GLB carries the map and tangents |

These brushes are a small vertex engine. For Blender's own brushes, use the next toolset.

**`brushes` toolset** (enable with `toolsets {"enable":["brushes"]}`):

| Tool | What it does |
|---|---|
| `brush_stroke` | Strokes Blender's own brushes along world points, with nothing on screen: sculpt, paint pictures (UDIM tiles, stencils and textures included), vertex colours and weights, groom hair, and draw, erase, sculpt and tint Grease Pencil |
| `brush_shape` | Box, lasso, polygon and line: mask, hide, face sets, trim, add, flatten, weight gradients, erase and cut drawn lines |
| `sculpt_filter` | Changes the vertex colours of the whole mesh, or masks everything of one colour |
| `paint_canvas` | Makes a picture to paint on, see-through layers over it, and saves it, one file per UDIM tile |
| `udim_layout` | Spreads UV islands over several UDIM tiles |
| `uv_brush` | Grab, pinch, relax and rip UVs |
| `brush_info` | Lists the brushes, and any brush's settings with their ranges |

Blender runs most of these strokes itself. Its hair brushes, and its sculpt, colour and weight brushes for Grease Pencil, only answer to a moving mouse, so those are rewritten here (and so is the side rule of Grab Silhouette) and fitted to recorded mouse strokes. [`tests/brush_truth`](tests/brush_truth) compares 50 brushes with strokes recorded in Blender's window: 40 change the surface by an amount within 10% of the real one. The ones that differ most are listed in `check.py` there, Grab Planar Cloth first: it moves a third more. Strokes repeat to within 0.5 mm on a 2 m object, except cloth, Snake Hook and Density brushes, which Blender itself works out slightly differently each time.

**`precision` toolset** (server-side hard-surface and CAD modeling; enable with `toolsets {"enable":["precision"]}`):

| Tool | What it does |
|---|---|
| `precise_model` | Runs a Sculta-Pipe script: primitives, exact booleans, bevels, shells, patterns, revolve, sweeps; strict rollback, lint, optional preview image and placement in Blender |
| `precise_inspect` | Scene facts, one part's features, full assembly lint, language topics |
| `precise_tx` | Checkpoint, rollback, undo, reset |
| `precise_export` | `.glb .obj .stl .3mf .step .svg .png` inside the workspace |
| `precise_place` | Parts into the Blender scene as meshes, replacing same-named objects and keeping their materials |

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

**`motion` toolset** (enable with `toolsets {"enable":["motion"]}`):

| Tool | What it does |
|---|---|
| `biped_new` | A ready character: named skeleton with fingers, simple skinned body, and a head with working jaw, lips, eyes, eyelids and brows |
| `rig_map` | Shows which bones a rig uses for each body part (Mixamo, Rigify, Unreal, VRM, 3ds Max, CMU and SMPL style names) and lets you correct it |
| `motion_import` | BVH or FBX motion capture as a clip at the scene's frame rate; works out units and up axis, finds the footsteps, optionally straight onto your rig |
| `clip_retarget` | Moves a clip to a rig with other bone names, rest pose, proportions, scale and facing; planted feet stay locked |
| `gait_cycle` | Seamless walk, run, sneak, march, tired walk or idle for any mapped biped: joints follow measured people at that speed, weight balances over the feet, chest and arms counter the legs; takes loads and pushes |
| `walk_path` | Walks or runs a route with a weight shift into the first step, leaning turns led by the head, and a stop |
| `look_at` | Eyes that jump, hold and blink, with the head following a moment later, layered over any body clip |
| `foot_lock` | Takes foot sliding out of a clip and reports it before and after in centimeters |
| `clip_edit` | Trim, change speed, mirror, close into a loop (finds the best cycle) or take out travel |
| `clip_use` | Plays a clip with repeats, fades, phase offset and matching forward travel |
| `motion_info` | Clips with length, speed, footsteps and measured slide, floor contact and loop seam |
| `face_setup` | Facial controls from existing shape keys (ARKit, VRM, Oculus names) or new ones made from landmarks |
| `face_keys` | Expressions and single controls over time, and natural blinks |
| `lip_sync` | Mouth movement from a voice recording, analysed locally, or from exact cues; drives shape keys or a jaw bone |

Every number is checked in Blender's own evaluated scene, not in the tool's: planted feet stay within 1 mm over a full cycle in five styles on two rigs, and limb directions survive a T-pose to A-pose retarget within 0.3 degrees.

Generated walks and runs are built from published measurements of people and checked against them: joint curves of 54 walking adults ([Moissenet 2019](https://pmc.ncbi.nlm.nih.gov/articles/PMC6606631/)) and 28 runners ([Fukuchi 2017](https://doi.org/10.7717/peerj.3298)), with ground forces worked out from the moving mass. Hip, knee and ankle stay within 9 degrees rms from 1.0 to 4.5 m/s.

The plain walk was also compared with motion capture of 57 adults walking at their own pace ([public dataset, CC BY 4.0](https://data.mendeley.com/datasets/svx74xcrjr/3)): each person against a walk made for the same leg length and speed. A score of 1 means the walk is as close to a person as another person is; lower is closer. It was tuned on 29 people. These are the results for the other 28 ([all numbers](tests/recorded_walk.json)):

| | hip | knee | ankle | shoulder | elbow | pelvis turn | chest turn | head turn | body rise |
|---|---|---|---|---|---|---|---|---|---|
| Score | 0.88 | 1.22 | 1.22 | 0.72 | 0.96 | 0.80 | 0.72 | 0.69 | 1.15 |

The 28 were never tuned on, but they were looked at three times during the work, so they are not a perfectly blind test.

What still differs from people: the ankle rises 18 cm over a stride (people 14), the knee is about 7 degrees more bent at touch-down, the hip swings about 6 degrees further, and the body rises and falls 3.3 cm (people 3.9). Both sides move alike, which no person does exactly. Runs, turns and eye movements follow published numbers but were not compared with recordings, walks faster than 1.7 m/s are outside what was recorded, and the timing of a runner's upper body is an estimate. There are no slopes, stairs, stumbles or shoves.

To check these claims yourself, from the repository folder:

| Claim | Command |
|---|---|
| Planted feet, retargeting, capture files, lip sync (needs `espeak-ng`) | `blender -b --factory-startup --python-exit-code 1 -P tests/motion_blender.py` |
| Published joint curves, ground force, balance, routes, gaze and blinks | `blender -b --factory-startup --python-exit-code 1 -P tests/human_motion.py` |
| Comparison with recorded people | Download the dataset (717 MB) and unpack it, then `blender -b --factory-startup --python-exit-code 1 -P tests/recorded_walk.py -- FOLDER` |

Lip sync recognises mouth shapes, not words: on 60 synthesized words it was not tuned on, 54 got the right main shape. The motion capture files in the tests are written by the tests; takes from a capture studio have not been tried.

**`crowds` toolset** (enable with `toolsets {"enable":["crowds"]}`):

| Tool | What it does |
|---|---|
| `creature_new` | A ready animal with looping clips: four-legged (graze, walk, trot, gallop), bird (flap, glide) or fish (swim) |
| `crowd_cast` | Chooses who can appear: bakes the clips of 1 to 16 characters into light pose copies, with in-between steps for changes of gait and colors that vary per agent |
| `crowd_new` | Up to 5000 agents that walk routes, graze and flee as a herd, or fly as a flock, around each other, obstacles, steep ground and threats |
| `crowd_info` | Crowds and casts, and what one measures: closest gap, contacts, speed, share of each clip, foot slide, who is nearest to the camera |
| `crowd_promote` | Turns chosen agents into full rigged characters with the same path, timing and colors, and pinned feet |

The tests read what Blender draws, not what the tool reports: in a street of 70 people, a fleeing herd of 60 and a flock of 250, no two bodies cut into each other on any checked frame, and nobody enters an obstacle. The paths are stored, so any frame renders alone. Not covered: agents count as discs, not body shapes; obstacles stand still; feet of crowd copies wobble by about a centimeter until you promote them; a crowd itself does not export to GLB. Tried on Linux with the CPU only, with clips made by these tools; motion capture casts, motion blur and Metal have not been tried.

**`destruct` toolset** (enable with `toolsets {"enable":["destruct"]}`):

| Tool | What it does |
|---|---|
| `fracture` | Breaks a closed solid into pieces that fit back together exactly: chunks, impact, glass, wood splinters or bricks, with rough inner faces in their own material; can break further near a point |
| `fracture_bond` | Breakable bonds sized by the real contact area and a strength in kPa, anchored sides, clumps |
| `crumble` | Pieces let go in a front that travels at a set speed |
| `strike` | A projectile that arrives on a given frame at a given speed, or a blast |
| `destruct_bake` | Simulates, reports what broke and when, and writes plain keys; or only tries it out |
| `impact_debris` | Chips and dust where and when the simulation recorded hits and tears, with no cache |
| `destruct_info` | Groups, piece sizes, mass, bond strengths, recorded events |

Checked in real Blender: pieces add up to the solid's volume within 0.1%, a bond holds 85% of its rated load and snaps at 115% across frame rates and substeps, and a projectile arrives at its speed within 1%. Chips and dust do not bounce off moving pieces and do not go into a GLB; the pieces' keys do.

**`fluids` toolset** (enable with `toolsets {"enable":["fluids"]}`):

| Tool | What it does |
|---|---|
| `water_surface` | Pools and ponds that react to animated bodies and characters, with waves, wakes, a rising level and floating things |
| `optic_material` | Water, ice, glass, diamond, oil, milk and seven metals with measured refraction, reflection and depth color |
| `wet_surface` | Makes existing materials wet: a mirror film, the darker wet color, puddles, drying out |
| `caustics` | Light focused through water and glass, or off mirrors |
| `fog` | Fog and mist by visibility in meters: ground layers, patches, wind |
| `liquid_sim` | Pouring, splashing and filling: water to honey, around cups, objects and characters, with every liter accounted for |
| `gas_sim` | Smoke, steam, fire and explosions that rise, drift and flow around things (needs the Blender app) |
| `fluids_info` | What is in the scene |

Checked in real Blender against textbook optics and wave physics: reflection within 0.6 points, bending within 0.2 degrees, wave speed and water level within 1%. `water_surface` is one unbroken surface. `liquid_sim` pours and splashes with our own solver, because Mantaflow's poured liquid grew to 2 to 6 times its volume; its sloshing period is within 3% of theory. `gas_sim` uses Mantaflow, so it needs the Blender app.

**`rigging` toolset** (enable with `toolsets {"enable":["rigging"]}`):

| Tool | What it does |
|---|---|
| `control_rig` | A full control rig on a biped skeleton in one step: IK and FK arms and legs, foot roll, spine, neck, head, finger sliders, eyes, jaw, human joint limits. The skeleton and its clips stay as they are, and it comes off again |
| `control_keys` | Poses and keys controls by name, in world meters; natural elbows and wrists; reports what is out of reach or beyond a joint; `on_top` changes a whole walk with one key |
| `rig_switch` | Between IK and FK, between spaces (a hand that follows the chest), limits and the whole rig on or off, with the pose matched |
| `rig_transfer` | Puts a clip (motion capture, walk) on the controls, and control animation back into a clip |
| `rig_info` | Controls, sliders, spaces and joints asked to go too far |
| `rigify_rig` | A complete Rigify rig for a human, horse, cat, wolf, bird or shark, with automatic skin weights |
| `driver` | One setting follows others: settings, movement, distances and angles through [in, out] points. No formulas, so no code |
| `custom_props` | Your own data on objects, bones, materials and more, with limits and choices; exported as glTF extras |
| `pose_library` | Poses saved as Blender pose assets: applied by amount, mirrored, on rigs of other sizes, carried between files |

Checked in Blender's evaluated scene: building the rig moves the rest pose by less than 0.01 mm, a run copied onto the controls stays within 0.1 mm of the clip with IK or FK, IK and FK switches move the body by less than 0.1 mm, and a mirrored pose is a mirror image within 0.01 mm. Two skeletons were used: our own, and the same body with Mixamo names, centimeters, Y up and random bone rolls. Rigs from real Mixamo or studio files have not been tried. Joint limits start from published ranges ([CDC](https://archive.cdc.gov/www_cdc_gov/ncbddd/jointrom/index.html), GARP table 3.5.1); fingers, toes and collar bones are estimates, and shoulders have none.

**`tracking` toolset** (enable with `toolsets {"enable":["tracking"]}`):

| Tool | What it does |
|---|---|
| `clip_load` | Footage from the workspace (image sequence or video) as a movie clip; matches the scene's frame range and resolution |
| `track_features` | Detects corners or follows given points through an image sequence with normalized cross-correlation and motion prediction, then lets each patch turn and stretch so tracks do not drift; can keep to a cut-out or stay off it, and refill lost points; writes Blender tracks and reports how far each moved |
| `clean_tracks` | Disables short tracks so the solver ignores them |
| `track_info` | Tracks, frame ranges, positions and the solve error |
| `track_to_empty` | A moving empty that follows a track in front of the camera, to attach CG to the footage |
| `solve_camera` | Blender's libmv camera solve from the tracks, then a scene set up to match (camera follows the solve) |
| `solve_object` | Follows a moving rigid thing in 3D: place and turning on every frame as a keyed empty, with CG attached to it. Drops points that move on their own, and checks itself through the scene camera |
| `cutout` | Cuts a subject out of footage by itself: click it, box it or name it once. Writes a job for SAM 2.1, which runs on your own machine through `scripts/localcut.py` |
| `cutout_load` | Brings the mattes back: checks each file, lists the frames that look wrong, makes a matte clip for the compositor and, if asked, an editable mask keyed over time |
| `mask` | Rotoscoping masks from circles, rectangles and polygons, added or subtracted, optionally following a track |

The tracker is our own numpy code, so it runs headless and reports exactly what it found. The camera solve uses Blender's libmv through a borrowed Clip Editor area. In the test suite it solves a 24-frame parallax shot rendered by the tool itself, with about 1.7 px reprojection error. The compositor gained `mask`, `keying` (green screen), `over_clip` (render over footage), `cutout` (keep only the subject) and `in_front` (put the filmed subject back over the render, so CG goes behind them) effects, and can start from a clip instead of the render.

**Cut-outs from a local model.** The server starts no programs and opens no connections, so the model runs beside it: `python3 scripts/localcut.py --watch --workspace <folder>` does every job `cutout` writes. It uses SAM 2.1, and Grounding DINO for finding a subject by words and ViTMatte for hair and blur when asked. All three are free and Apache 2.0. Nothing is downloaded without `--download`, and the footage stays on your machine. Clicked once on the first frame, SAM 2.1 small overlaps the true shape by 98% to 99% on three test shots of 24 to 40 frames, including a head passing behind a pole (`bench/cutouts.py`, results in [`bench/results/cutouts.json`](bench/results/cutouts.json)). Found by words it took part of a shadow with it on one shot (91%), and one click to repair it brought that to 98%. It took 4 to 9 seconds a frame on 4 CPU cores. The test shots are rendered, so real filmed footage, hair and a GPU are still untested.

**How well a moving object is followed.** On the same kind of shot, with the camera locked, a turning crate was followed to within 0.75% of its distance and 0.62 degrees. With the camera moving too, its path was within 5 cm over 2.15 m and its turning within 0.74 degrees. The object has to be rigid and well textured. Points on it that vanish behind something are let go, and the reply names how much of the shot has no solve (`tests/footage.py`). One camera cannot tell size from distance, so give one of the two.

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

**`impossible` toolset** (enable with `toolsets {"enable":["impossible"]}`):

| Tool | What it does |
|---|---|
| `impossible_object` | Penrose triangle, impossible square, endless staircase, or your own loop of axis directions, solved for the scene camera on every frame of its move |
| `impossible_travel` | Sends a mesh round the loop forever; two copies with different joins trade places so it never meets one |
| `impossible_check` | Measures the illusion: the join's error in pixels per frame, or how closely an outline matches its shape, with notes on what could give it away |
| `ambiguous_object` | A solid that is one shape from the camera and another in a mirror or from a second viewpoint, after [Kokichi Sugihara](https://www.isc.meiji.ac.jp/~kokichis/ambiguousc/ambiguouscylindere.html); built-in or custom outlines |
| `hyper_object` | The six regular 4D polytopes and the Hopf fibration, turned in 4D, projected to 3D and baked to shape keys |
| `hyper_slice` | A 4D polytope passing through our space: every frame is the exact cross-section, and the slices add up to the textbook 4D content |
| `time_solid` | An animated mesh or character with all its moments standing at once, time as a direction in space, and the present moving through it |
| `surface_morph` | Sphere eversion ([Bednorz and Bednorz](https://arxiv.org/abs/1711.10466)), or a catenoid bent into a helicoid without stretching, with the measured proof |
| `portal_pair`, `portal_send` | Two places joined by doorways that light really passes through, at any relative size, and objects that travel between them (Cycles) |

**`worlds` toolset**: landscapes, cities and forests (enable with `toolsets {"enable":["worlds"]}`):

| Tool | What it does |
|---|---|
| `terrain_new` | Landscape up to 16 km a side from 11 presets or a heightmap image, carved by rivers, rain and rockslides |
| `terrain_erode`, `terrain_shape` | Weathers it further; places hills, ridges, building pads, craters and rivers |
| `terrain_query` | Heights, slopes, water flow, peaks and flat building spots in numbers |
| `terrain_heightmap`, `terrain_tiles` | 16-bit heightmaps and masks, or tiles with levels of detail, for game engines |
| `road_new` | A road that keeps under a maximum grade, with cut and fill, and finds its own way if asked |
| `city_new` | Streets, blocks, parks and up to 60,000 buildings in 5 styles and 3 layouts |
| `prop_new`, `lod_make` | Trees, bushes, grass, rocks and lamps with levels of detail; levels of detail for your own meshes |
| `scatter`, `scatter_to_objects` | Up to 5 million instances placed by rules, with detail that follows the live camera; real objects when you need them |
| `world_report` | Instances and triangles for the current camera, layer by layer |

In the test suite a million trees take under a million stored triangles. Eroded valleys match the slope law of real rivers, roads keep their grade, and buildings never overlap. A simpler level of detail strays less than a pixel at its default switch distance. Each claim names the line that checks it in [`tests/claims/worlds.json`](tests/claims/worlds.json). All of this ran on Linux with a CPU only, not yet on a Mac or a GPU. Limits: cities stand on level ground, roads have no bridges or tunnels, and windows and surface patterns are shaders, so a GLB carries plain colours.

**`surface` toolset**: materials, baking and painting with image models (enable with `toolsets {"enable":["surface"]}`):

| Tool | What it does |
|---|---|
| `surface_material` | Up to 8 procedural layers from 30 presets or your own patterns, masked by worn edges, dirty corners, facing, height or noise; real-world sizes, micro grain, animated growth and evolving patterns |
| `surface_bake` | Any Principled material to base color, occlusion-roughness-metallic, normal, emission, height and alpha maps, or a detailed mesh onto a simple one |
| `surface_tile` | A photo or generated swatch to a seamless texture set |
| `surface_views` | Depth, normal, edge and inpainting pictures from all sides, one by one and as one sheet |
| `surface_project` | Finished pictures back onto the mesh: checked against depth, matched in exposure, blended across views; `fill` adds only what is missing |
| `surface_check` | Renders the painted mesh from the same cameras and scores it against the pictures |

![One material over 60 frames: worn blue paint, spreading rust, settling snow](docs/images/surface-growth.jpg)

![Top: six pictures from an open diffusion model. Bottom: the mesh painted with them, from angles no picture showed](docs/images/surface-diffusion.jpg)

The second picture is Dreamshaper 8 (Stable Diffusion 1.5) with a depth ControlNet, run free on a 4-core CPU: the front first, then each side filled in with `surface_project` mode `fill`. The sides share one look, but not perfectly: `surface_check` passed 2 of the 6 views at its default limits (21 to 26 dB). One sheet from the same model scored 14 to 19 dB and passed none.

The pictures can come from any image model that follows a depth, normal or edge picture. `scripts/localpaint.py` runs that step on your own machine through ComfyUI or the diffusers library. `tests/surface.py` measures the projection with pictures whose right answer is known.

**`interchange` toolset**: files other studios can open (enable with `toolsets {"enable":["interchange"]}`):

| Tool | What it does |
|---|---|
| `usd_export`, `usd_import`, `usd_info` | USD and USDZ out and in, with up axis, units, animation, materials, variants and missing files reported |
| `usd_compose` | A shot file that references assets, stacks layers and offers variants; assets in other units or up axes are turned and scaled to fit |
| `alembic_export`, `alembic_import` | Alembic caches with extra samples for motion blur |
| `exchange_check` | Compares every vertex and the camera in a USD or Alembic file with the scene, in millimeters |
| `view_layers`, `layers_render` | View layers, holdouts, overrides, passes, AOVs and light groups, rendered to multilayer EXR in ACEScg, ACES2065-1 or linear Rec.709 / Rec.2020 |
| `color_manage`, `color_info` | Display, view, look, exposure and working space; the names in Blender's OpenColorIO config or another studio's |
| `image_convert`, `lut_export` | Camera logs, ACES and display spaces, CDLs and client LUTs for images and sequences; the scene's look as a `.cube` |
| `color_config` | A color folder for a show: a client's LUTs and grades as views and looks in Blender and other OpenColorIO programs |
| `delivery_pack`, `delivery_check` | Versioned delivery folders with every linked file, checksums and a README for the receiver |

How it is checked: [`tests/interchange.py`](tests/interchange.py) reads each file in a second process with OpenUSD, OpenImageIO, OpenColorIO or a small Alembic reader of its own, never with this project's code. USD and Alembic poses match the scene within 0.1 mm, ACES conversions match matrices worked out from the published primaries within 0.2%, and light groups add up to the picture. A 65-point LUT of an AgX look is on average 0.14 of an 8-bit step from Blender's picture, and up to 6 steps off in very strong colors. Not tested: opening the files in Maya, Houdini, Nuke, Resolve or Unreal, HDR displays, and rendering these layers on a GPU.

**`micro` toolset**: worlds under the microscope (enable with `toolsets {"enable":["micro"]}`):

| Tool | What it does |
|---|---|
| `micro_stage` | True scale from ångströms to centimeters, camera, focus depth and scale bar, in five imaging looks: cinematic, electron microscope, fluorescence, brightfield, darkfield |
| `cell_new`, `tissue_new`, `cell_divide` | Cells with packed organelles, up to 3,000 cells sharing walls, an embryo dividing to 64 cells |
| `virus_new`, `dna_new` | Icosahedral, corona and phage particles; a double helix that spells your sequence and unzips |
| `crystal_new`, `crystal_lattice` | 14 minerals or any cell, symmetry and faces, as single crystals, clusters or geodes; the atoms of 11 structures |
| `snowflake_new`, `fibre_new`, `branch_new` | Snow grown from vapour; weaves, knits, yarn, mats and hair; neurons, vessels, mycelium and coral |
| `pattern_grow` | Reaction-diffusion patterns as colour and relief, also on your own mesh, still or growing |
| `micro_grow`, `micro_swarm`, `micro_zoom` | Growth from nothing in the order it forms; up to 3,000 copies drifting, flowing or swimming; zooms at a constant rate |
| `micro_info` | Real sizes, open edges and counts |

The test suite measures the finished shapes against published values: the size, volume and area of a red blood cell, the angles of minerals, bond lengths, the helix of DNA, the protein counts of virus shells, and Einstein's law for Brownian motion. A dividing embryo keeps its volume on every frame it samples, all six arms of a snowflake are equal, and woven or knitted threads cross without touching. Each claim names the line that checks it in [`tests/claims/micro.json`](tests/claims/micro.json). All of this ran on Linux with a CPU only, not yet on a Mac or a GPU. Limits: it is accurate geometry for pictures, not a scientific simulation; the looks are Blender shaders made for Cycles, so a GLB carries the plain colours; `micro_grow` plays in renders but not in a GLB.

**`style` toolset**: any look as a saved recipe, matched to reference pictures and repeatable (enable with `toolsets {"enable":["style"]}`):

| Tool | What it does |
|---|---|
| `style_recipe` | Write or edit a recipe of 70 settings from a look, plain words or exact values, with revisions |
| `style_apply` | Put it on any scene: light, restyled copies of the materials, lines, brush, print dots, paper, grade, held poses. Clearing brings the scene back exactly |
| `style_measure` | How close two looks are, in total and for eight parts, with sentences saying what to change |
| `style_match` | Render, measure, adjust, stop at a target or limit. No randomness, every step logged |
| `style_replay` | Render logged steps again and compare every pixel |
| `style_brief` | Prompt, palette, seed and styled start frame for an image or video model |
| `style_info` | Looks, words, settings, saved recipes |

![Reference and matched scene, side by side, for nine looks](docs/images/style-matching.jpg)

Each pair is a reference and one Blender scene matched to it, with the measured closeness of the look before and after (50% is as different as two unrelated looks, 100% is the same). The first five references are recipes hidden from the tool and rendered in another scene; they came out at 80 to 87%. The last four are pictures from an open image model; they came out at 73 to 82%. The number is not the whole truth: the night street scored 81% with pale outlines the photo does not have. Naming the look (`"look":"noir"`) limits the search to that look.

**`editorial` toolset**: edits to and from other editing programs, and subtitles (enable with `toolsets {"enable":["editorial"]}`):

| Tool | What it does |
|---|---|
| `edit_export` | The sequencer's edit as OpenTimelineIO (`.otio`) or CMX 3600 EDL: cuts, dissolves and fades, constant speeds and reverse, markers, sound, and the timecode stored inside the media. Can render the 3D scenes in the edit to ProRes with handles. Names whatever does not fit |
| `edit_import` | An `.otio` or `.edl` file as a new scene with an editable cut. Finds media by path or name inside the workspace; missing clips keep their place |
| `edit_info` | What is in a timeline file, and which media is missing, before importing it |
| `edit_check` | Compares a timeline file with the edit on every frame of every track, and says where they part |
| `subtitles_import` | SubRip (`.srt`) or WebVTT (`.vtt`) into text strips, timed to the frame |
| `subtitles_export` | Text strips to `.srt` or `.vtt`, with a list of lines that are too long, too fast or too short to read |

`tests/editorial.py` cuts footage whose frames carry their own number, sends the edit out and back, renders both and compares every picture. The files are also read by separate readers written for the test and by the official OpenTimelineIO library. **They have not been opened in Premiere Pro, DaVinci Resolve or Avid Media Composer**, so do one test import before you depend on it. Constant speeds are exact in the file; at fractional speeds Blender itself may draw a neighboring frame. Speed ramps, grades and effects stay in Blender, and AAF and Final Cut XML are not supported.

**`matter` toolset**: natural motion for 48 organic and inorganic materials (enable with `toolsets {"enable":["matter"]}`):

| Tool | What it does |
|---|---|
| `matter` | Says what an object is made of: real density, stiffness, friction, bounce, damping and a look. Decides how it moves: solid, soft, sheet, strand, plant, grains or still |
| `forces` | One set of forces for everything: gravity (eight places or your own, also changing over time), air, gusty wind, a spinning room or station, still water |
| `matter_bake` | Simulates all of it together and writes plain keys and shape keys, with a report of masses, hits, speeds and warnings. The same scene gives the same motion |
| `gyroscope` | Measures g-force, spin and felt down of anything animated, checks a jump or fall against gravity, and can add an empty that stays level |
| `matter_info` | The materials with their numbers, and what is set in this scene |

![Balls of six materials, cloth, soft bodies, grains, wind, and a gyroscope with a chain, all from the matter toolset](docs/images/matter.jpg)

`tests/matter_blender.py` checks the motion against textbook formulas: free fall, bounce, friction on a slope, rolling, pendulum and gyroscope periods, terminal speed, floating depth, cloth droop, squash, and the slope of a sand heap. Approximate: material values are typical ones, air drag is an estimate, plants do not collide, sheets and soft bodies do not float, and grains are not exported to GLB. Tested in Blender 5.3 as a Python module on Linux, without a GPU; not yet on a Mac.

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

This repository is also a Claude Code plugin, **bgmcp**, and its own marketplace. It bundles the server config, 45 skills (8 of them slash commands) and 26 specialist agents, one per film or game craft and one or more per Blender workspace, each with its own tool allowlist. Start with **`/bgmcp:studio`**: it asks what you are making, the tradition and look, where you are starting and what you want out (or reads your own prompt), writes the brief, and runs the work through the agents with approval stops.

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
| `texture-artist` | Gives meshes finished materials: layered procedural surfaces with wear and dirt, baked maps for engines, seamless tiles, and multi-view painting from an image model's pictures. |
| `rigger` | Builds rigs that animators can act with: armatures with sensible bone names, automatic weights checked on extreme poses, constraints and IK where needed, and face shape keys (brows, blinks, mouth shapes) named for the acting sheets. |
| `character-animator` | Animates characters, creatures and props from acting sheets and action briefs: blocking in stepped keys, splining, offsets and arcs, face keys, cycles and NLA layering, in the timing style of the look (on ones, twos or threes). |
| `style-director` | Turns words or reference pictures into a saved style recipe, runs the measured matching loop and checks that every shot keeps the look |
| `stylization-artist` | Turns CG into a chosen non-photoreal style and keeps it consistent: stepped timing rules, Grease Pencil line art over 3D, no-blur and print-offset effects in the compositor, painted-texture rules and 2D effect layers, for comic-book, painterly, anime or stop-motion looks. |
| `lighting-artist` | Lights shots for mood and continuity: key, fill, rim and practicals motivated by the set, sky and sun, haze, exposure and light linking to separate subjects, with per-shot light keyed to the story. |
| `compositor-colorist` | Composites and grades: render passes, glare, lens and vignette, keying, masks, renders over footage, and a consistent grade per sequence in Blender's compositor. |
| `physics-artist` | Says what everything is made of, sets one gravity, wind and spin for the shot, bakes the motion and checks hand-made animation for real weight |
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
| Shading, Texture Paint | lookdev-artist, texture-artist |
| Animation | rigger, character-animator, action-director (stuntvis) |
| Rendering | lighting-artist, cinematographer |
| Style matching | style-director |
| Compositing | compositor-colorist, stylization-artist |
| Geometry Nodes, Physics | production-designer, physics-artist, vfx-supervisor |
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
| [`character-motion`](skills/character-motion/SKILL.md) | Use when a character has to walk, run, move from motion capture, or talk - BVH or FBX import, moving animation between rigs, walk and run cycles, sliding feet, looping clips, facial expressions, blinks and lip sync to a voice recording. Not for hand-keyed acting (animation-acting) or building a character's look (characters-and-consistency). |
| [`crowd-animation`](skills/crowd-animation/SKILL.md) | Use when a shot needs many moving people or animals - a busy street, an audience, an army, a herd, a stampede, a flock of birds or a school of fish that avoid each other, walls and threats and do not move in step. Not for one or two characters (character-motion) or for scattering still props (procedural-environment). |
| [`character-rigging`](skills/character-rigging/SKILL.md) | Use when a character needs controls to be posed by hand - a full control rig, IK and FK, hands that hold something, editing motion capture by hand, saved poses, animal rigs, drivers and custom properties |
| [`characters-and-consistency`](skills/characters-and-consistency/SKILL.md) | Use when designing, blocking out, sculpting, rigging or posing a character for a film or game, and when making character turnaround and expression sheets that keep a character identical across every shot and every AI video generation. Covers proportions, silhouette, naming, turnarounds, shape-key expressions and rigs. For a game-ready sculpt to engine pipeline load sculpt-to-game-character as well. |
| [`cinematography`](skills/cinematography/SKILL.md) | Use whenever you place, aim, move or frame a camera for a film shot, previs, trailer or cinematic game scene. Shot sizes, lens choice by feel, composition (thirds, headroom, lead room), the 180-degree rule, camera moves (push, crane, orbit, dolly zoom, handheld) and depth of field, each mapped to exact blender-gpu-mcp calls. Not for sprite or turntable cameras (render_sprites and turntable handle those). |
| [`destruction`](skills/destruction/SKILL.md) | Use when something solid has to break in Blender - walls smashed, glass shattered, bricks knocked out, wood splintered, columns crumbling, blasts - with pieces that hold until they are hit, and debris and dust where the impacts are. Not for fire, smoke or explosions as fluids (film-vfx) or cloth tearing. |
| [`edit-and-animatic`](skills/edit-and-animatic/SKILL.md) | Storyboard a sequence with a camera per shot, build an animatic with captions and crossfades, and cut a video edit with footage, music, titles, fades and transitions. Exports an MP4 with sound. |
| [`editorial-exchange`](skills/editorial-exchange/SKILL.md) | Move an edit between Blender's video editor and Premiere Pro, DaVinci Resolve, Avid Media Composer or another editor as OpenTimelineIO (.otio) or EDL, check a timeline file frame by frame, relink media, and read or write subtitle files (.srt, .vtt). |
| [`environment-and-sets`](skills/environment-and-sets/SKILL.md) | Use when building a location, set, landscape or interior for a film shot or a game scene - terrain, buildings, scattered rocks and trees, sky backdrops, depth layers and set dressing - at real-world scale with the camera in mind. Not for a single prop (game-prop) or a playable level layout (game-level-design), though both reuse these steps. |
| [`film-pipeline`](skills/film-pipeline/SKILL.md) | Use for any short film, trailer, music video, AI film contest entry (Higgsfield and similar) or animated story. The master plan from idea to delivered video, what contest winners did, the shot-list format every other film skill reads, and which skill or command handles each stage. Not for a single still or product shot (product-turntable) or game assets (game-prop, game-level-design). |
| [`film-traditions`](skills/film-traditions/SKILL.md) | Use when the user names a filmmaking tradition or market - Hollywood studio style, Indian popular cinema (Hindi, Telugu, Tamil and other industries, with song sequences, the interval and hero framing), anime, European art-house, or an animated-feature look - and the story, shot list, edit and look should follow that tradition's grammar. Gives the structure and visual rules of each, with sources, and what each means for the shot list and previs. Not a style-of-animation guide (animation-styles) or a genre guide. |
| [`film-vfx`](skills/film-vfx/SKILL.md) | Use for cinematic effects rendered in Blender - fire, smoke, explosions, destruction, debris, dust, rain, snow, sparks, magic glows, ocean and splashes - with the shot, scale and render cost in mind. Maps each effect to vfx and render toolset calls. Not for CG in live footage (vfx-shot) or game-ready baked physics (physics-for-games). |
| [`game-level-design`](skills/game-level-design/SKILL.md) | Use when designing a playable game space - arena, platformer course, dungeon, town, racing track or puzzle room - from gray-box to an engine-ready GLB with colliders for three.js, Phaser or Bevy. Player metrics, landmarks, sightlines, cover, flow, modular grid pieces and export. Not for a single prop (game-prop), a 2D sprite (sprite-animation-2d) or a non-playable film set (environment-and-sets). |
| [`game-prop`](skills/game-prop/SKILL.md) | Model, unwrap, texture and export a game-ready prop (crate, barrel, weapon, furniture, building piece) as a GLB that loads in three.js and Bevy within a phone, web or desktop budget. |
| [`impossible-geometry`](skills/impossible-geometry/SKILL.md) | Use when a shot needs geometry or motion that cannot exist - Penrose triangles, endless stairs, Escher worlds, an object that is another shape in its mirror, 4D shapes, a sphere turned inside out, portals, rooms bigger inside than outside - or when an AI video model keeps breaking such an idea. Builds each one as real Blender geometry solved for the camera, measures that the illusion holds, and prepares it for an AI video pass. Not for ordinary magic effects (film-vfx) or plain camera moves (cinematography). |
| [`hard-surface-precision`](skills/hard-surface-precision/SKILL.md) | Use when a part needs exact dimensions and clean solid topology - brackets, flanges, plates with hole patterns, enclosures, nuts, shafts, pipes, furniture, kitbash pieces, 3D-print or CAD handoff (STEP, 3MF, STL). Builds the part in milliseconds with the in-server precision kernel (a fork of Sculta), checks it, then places it in Blender for materials, UVs, render and game export. Not for organic shapes (sculpt-to-game-character) or loose set dressing (environment-and-sets). |
| [`lighting-and-color`](skills/lighting-and-color/SKILL.md) | Use when lighting a shot or scene for mood (golden hour, night, noir, horror, sci-fi, overcast, interior practicals), adding atmosphere and haze, and grading the image (contrast look, exposure, bloom, colour balance, vignette). Maps each mood to exact world_sky, add_light, light_rig, node_graph, render_settings and compositor calls. Not for product studio lighting alone (product-turntable covers that). |
| [`micro-worlds`](skills/micro-worlds/SKILL.md) | Use for anything seen through a microscope or a macro lens: cells, dividing embryos, viruses, DNA, crystals, atoms, snowflakes, cloth and hair up close, neurons, vessels, growing patterns, microscope looks and endless zooms. |
| [`natural-motion`](skills/natural-motion/SKILL.md) | Use when things in a scene should move, fall, bend, sway or settle like they do in nature - metal, stone, wood, glass, cloth, leather, flesh, jelly, hair, rope, grass, trees, sand, gravel or snow together under shared gravity, wind, spin or water, on Earth, on other planets or in a space station. Also to check whether an animated jump, fall or camera move is physically believable (g-force, spin, felt down). Covers the matter toolset, choosing materials, forces, baking, reading the report and fixing what looks wrong. |
| [`physics-for-games`](skills/physics-for-games/SKILL.md) | Simulate rigid-body destruction, falling props, cloth flags or capes, soft bodies and oceans in Blender, bake them, and convert them into keyframes and morph targets that three.js and Bevy play without a physics engine. |
| [`procedural-environment`](skills/procedural-environment/SKILL.md) | Build terrain, scattered foliage or rocks and kitbashed structures with Geometry Nodes, modifiers and particle scattering, then freeze them into exportable meshes for game levels. |
| [`product-turntable`](skills/product-turntable/SKILL.md) | Light, frame and render a product, prop or character as a polished still or a seamless turntable video (MP4/WebM), with studio lights, sky or HDRI, depth of field and a compositor finish. |
| [`sculpt-and-paint`](skills/sculpt-and-paint/SKILL.md) | Use when shaping or painting by hand with Blender's own brushes: sculpting, texture painting and UDIM tiles, vertex colours, skin weights, hair grooming, and drawing or erasing Grease Pencil. Says which brush does what and how to check each pass |
| [`sculpt-to-game-character`](skills/sculpt-to-game-character/SKILL.md) | Sculpt a character or creature, make a game-ready low-poly copy with a baked normal map, rig and skin it, key a few animation clips and export a skinned GLB that plays in three.js and Bevy. |
| [`sprite-animation-2d`](skills/sprite-animation-2d/SKILL.md) | Draw and animate 2D characters or effects frame by frame with Grease Pencil and export a transparent sprite atlas with Phaser JSON and a Bevy grid, or render 3D models to 4/8-direction sprites. |
| [`surface-and-texture`](skills/surface-and-texture/SKILL.md) | Use when giving a mesh a material, wear, dirt, snow, growth or a texture - layered procedural materials at real-world scale, micro detail for close-ups, baking to image maps for GLB and game engines, turning a photo or generated swatch into a seamless tile, and painting a mesh with pictures from any image or diffusion model (depth, normal or edge guided) from many sides without visible seams. Covers the surface toolset, prompts, local open models, fixing missing spots, and what each number in the reports means. |
| [`studio-interchange`](skills/studio-interchange/SKILL.md) | Use when a shot, asset or picture must move between Blender and another studio's tools (Maya, Houdini, Nuke, Resolve, Unreal and others) - USD and Alembic in and out, shot files that reference assets, view layers and light groups to multilayer EXR, ACES and OpenColorIO color, LUTs and CDLs, checked delivery folders. Not for web and game GLB (game-prop) or AI video packs (ai-video-handoff). |
| [`style-matching`](skills/style-matching/SKILL.md) | Use when a scene, shot or series needs a particular look - cartoon or anime, comic, oil painting, watercolor, claymation, blueprint, ink, film noir, photoreal, or the look of reference pictures - and the look has to be repeatable. Covers writing a style recipe from words, matching reference pictures with a measured loop, reading the closeness report without seeing the picture, keeping one look over many shots, stop-motion timing, and handing the same look to an image or video model. |
| [`vfx-shot`](skills/vfx-shot/SKILL.md) | Put CG into live footage. Load the shot, track features, solve the camera, place and light CG on the solved scene, and composite the render over the plate with masks or green-screen keying. |
| [`world-building`](skills/world-building/SKILL.md) | Use when a scene needs a whole landscape, city, road network, forest or anything measured in kilometers or hundreds of thousands of copies: eroded terrain, graded roads, street plans, rule-based scatter with level of detail, tiles and heightmaps for a game engine. |
| [`water-fog-and-reflections`](skills/water-fog-and-reflections/SKILL.md) | Use when a Blender scene needs water that reacts to things moving in it, floating objects, wet ground and puddles, fog or mist, light patterns under water, or glass, liquid and metal with correct reflection and refraction. Not for pouring, splashing drops, smoke or fire (film-vfx) or open sea to the horizon (ocean in vfx). |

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
3. For animation, call `asset_override {"name":"character-rig","version":1}` after linking that rig asset. It creates or reuses one editable hierarchy per directly linked asset in the scene, keeps the exact library pin, and returns local armature names for `pose_keys`. If a rig comes with a linked active action, pass `copy_linked_action: true` to `pose_keys` to edit a local copy with the same assigned slot. This affects the selected armature and its active action. Other armatures and NLA tracks retain their sources.
4. Call `shot_publish {"name":"establish","version":1}` to save the current Blender file and record the frame range and the exact pinned assets. Blender stores relative library paths. To revise it in desktop Blender, open the publish, use **Save As** to create an authoring copy outside `studio/` with **Remap Relative** on, then edit and publish a new shot version.
5. Reopen or submit the shot's `shot.blend` from the same project layout. To move it to a clean machine, copy the entire `studio/` tree. Check the file sizes and SHA-256 hashes in `publish.json` before rendering. Write render outputs outside `studio/`. Give render workers a read-only mount for the publish tree.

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

**How much of Blender is covered.** [`docs/COVERAGE.md`](docs/COVERAGE.md) lists what professionals do in every Blender workspace and marks each task proven, in an open pull request or missing, with the reason. Today 289 of 303 tasks are proven by a test that does the task and measures the result. By Blender's own lists, that reaches 215 of 231 toolbar buttons, 80 of 80 brush types, and 719 of 728 nodes, modifiers, constraints, strips and object types. The largest gaps are named on that page with the reason. `scripts/coverage.py check` fails if a button or brush is left off the map or the page says anything the runs do not.

**The proof ledger.** `scripts/proof.py run` drives real Blender through every test suite and records in [`tests/proof/`](tests/proof) which tools succeeded in which passing suite. `scripts/proof.py check` fails if a tool has no such record and no written reason, or if a claim in [`tests/claims/`](tests/claims) points at a check that is gone. Today 248 of 248 tools are proven this way. `fluid` needs the full Blender app, so its record comes from there. A record means the tool ran without error inside a suite whose checks passed. The claims name the exact line that measures a result.

`--e2e` runs `tests/impossible.py` builds every impossible object in real Blender, renders pairs with different joins and compares the pixels.

`--e2e` also runs `tests/precise_check.py`, which places precision parts in Blender and checks them there, and `tests/session_check.py`: it kills Blender mid-session and restarts the server, and checks the scene comes back (autosave plus journal replay), that atomic batches roll back, and that progress notifications arrive.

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

GPL-3.0-or-later. Blender add-ons that use the `bpy` API must be GPL, and the server embeds the add-on, so the whole project uses one license. Assets you make with it are yours: the license covers this tool, not its output. The precision kernel in `crates/` is a fork of Sculta by its contributors, under the same license; see [crates/NOTICE.md](crates/NOTICE.md).

Built for Zibble and shared for anyone making games on a Mac. Blender is a trademark of the Blender Foundation; this project is not affiliated with or endorsed by it.
