# Running the server

[Back to the README](../README.md) · [Every tool](TOOLS.md) · [Proof](PROOF.md)

## Install on a Mac

Requirements: an Apple Silicon Mac (Intel Macs work, but Blender's Metal backend only supports Apple GPUs, so they render on the CPU) and [Blender](https://www.blender.org/download/) 5.3 in `/Applications`.

The [Quick start](../README.md#quick-start) builds from source with `cargo install`. Once a release is published, you can install a prebuilt universal binary from its folder (archive plus `SHA256SUMS`) instead:

```bash
scripts/install.sh ~/Downloads/blender-gpu-mcp-0.1.0          # checks SHA-256, installs ~/.local/bin/blender-gpu-mcp
scripts/install.sh ~/Downloads/blender-gpu-mcp-0.1.0 --addon  # also installs the live-mode add-on and a token
blender-gpu-mcp doctor                                        # expect: device GPU, backend METAL, your Apple GPU
```

**The first GPU render is slow.** On a first run Blender compiles its Metal shaders, which can take a few minutes. Run `blender-gpu-mcp doctor` and one small render once after installing so an MCP client does not time out on its first real render.

From source (Rust 1.82+): `scripts/release.sh` builds the universal binary and checksums into `dist/`, or `cargo build --release --locked` for your own machine only.

For versioned Fountain screenplays, run `python3 scripts/screenplay.py --help` from the extracted release archive or the source checkout. The script runs with Python 3 and uses its standard library.

Add it to Claude Code:

```bash
claude mcp add blender-gpu-mcp -- ~/.local/bin/blender-gpu-mcp serve --workspace ~/BlenderAssets
```

Options: `--blender PATH` (or `BLENDER_PATH`), `--workspace DIR` (or `BGMCP_WORKSPACE`, default `~/BlenderAssets`), `--live [--port 9876]`, `--http [--http-port 9877]`, `--no-resume`, `--toolsets core,...` (or `all`) to choose which toolsets are listed at start, `--compact` to list only six tools (for models with little context), and `--structured` to add MCP `structuredContent` to replies.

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

The workspace is the session, so long work does not start over ([design](../design/0001-live-session.md)):

- **Autosave and resume.** After each change the scene is saved to `.bgmcp/autosave.blend` and the call is added to a journal. If Blender crashes, a call loses it, or Claude Code restarts, the next call loads the autosave, replays the journal steps after it and carries on. A save is due at the latest every 50 steps. Calls that only write files (renders, exports) are not repeated: the reply names their files and says which are missing. If everything stopped in the middle of a call, the reply names that call and what became of its files, and the scene is as it was before it. If pending edits cannot all be replayed, the request stops and keeps the saved state intact. A fixed tool list may refuse a pending edit. Reopen with the needed tools to retry. `--no-resume` starts from an empty scene.
- **`project`.** The brief, characters, locations, shots and assets (with status, camera, frames and outputs), decisions and to-dos, plus the latest steps and restore points, in a few hundred tokens. The model reads it at the start instead of guessing.
- **`checkpoint`.** Named restore points: save, restore, list, delete. `batch` with `atomic: true` restores the scene when a step fails, also when Blender or the server stops halfway. Files written since a restore point stay on disk, and the reply names them. If the live connection changes during the batch, inspect the open scene before restoring anything.
- **Long work in the background.** `job` starts a render, bake or simulation and answers at once with an id. `status` and `wait` tell how far it is, `stop` ends it at the next safe point (with `now` it closes Blender, and the scene comes back as it was before the job), and `minutes` sets a time limit. If the client goes away, the job goes on until it is done or a new session needs the folder; it then stops where it can be continued. An app that ends the server's process ends the job too. Either way the next session finds the job by its id, and `continue` picks it up: a picture sequence renders only what is missing, a video or a bake starts again. While a job runs, other calls that need the scene are turned away with its progress.
- **One session per folder.** A second server on the same workspace does not touch it, and its reply says which app is working there. It takes over as soon as the first one has ended. Some network drives cannot lock a file; there, keep to one app yourself.
- **Progress.** Renders report each finished frame and batches each step, as MCP `notifications/progress` and in `.preview/status.json` for live panes.
- **Stdio or HTTP.** Stdio is the default. `serve --http` (port 9877, or `--http-port N`) serves Streamable HTTP at `http://127.0.0.1:9877/mcp` instead, so one Blender session outlives Claude Code restarts and can be shared by several clients (calls run one at a time). It listens on 127.0.0.1 only, checks Host and Origin, and needs the token file as a bearer token; long calls stream their progress over SSE. HTTP clients may never hear that the list of tools changed, so they get the default list plus `run_tool`, and may call every other tool by name. `--toolsets all` lists everything, as earlier builds did.

```bash
blender-gpu-mcp token     # once
blender-gpu-mcp serve --http --workspace ~/BlenderAssets &
claude mcp add --transport http blender-gpu-mcp http://127.0.0.1:9877/mcp \
  --header "Authorization: Bearer $(cat ~/Library/Application\ Support/blender-gpu-mcp/token)"
```

## Testing

To repeat what this project says about itself, claim by claim, use [the proof page](PROOF.md). The commands below are the developers' gate.

Everything runs locally; no CI minutes are needed:

```bash
scripts/check.sh                       # fmt, clippy, unit tests, policy checks
BLENDER_PATH=/Applications/Blender.app/Contents/MacOS/Blender scripts/check.sh --e2e
BLENDER_PATH=... python3 tests/studio_showcase.py target/release/blender-gpu-mcp ./ws   # film and level recipes
python3 tests/live_check.py target/debug/blender-gpu-mcp /Applications/Blender.app/Contents/MacOS/Blender "$(mktemp -d)"   # live mode, opens Blender windows
```

**How much of Blender is covered.** [`docs/COVERAGE.md`](COVERAGE.md) lists what professionals do in every Blender workspace and marks each task proven, or missing, with the reason. A task counts as proven when a test does it and measures the result. The totals for tasks, toolbar buttons, brushes and nodes are at the top of that page, and the gaps are named with the reason. `scripts/coverage.py check` fails if a button or brush is left off the map or the page says anything the runs do not.

`--e2e` runs `tests/impossible.py`, which builds every impossible object in real Blender, renders pairs with different joins and compares the pixels.

`--e2e` also runs `tests/precise_check.py`, which places precision parts in Blender and checks them there, and `tests/session_check.py`: it kills Blender mid-session and restarts the server, and checks the scene comes back (autosave plus journal replay), that atomic batches roll back, and that progress notifications arrive.

`--e2e` drives real Blender over MCP: it builds, animates, renders, exports and renders a sprite atlas, and checks that sandbox escapes fail. It then loads the results with the Khronos glTF Validator, three.js `GLTFLoader`, Phaser 4 in headless Chromium, and Bevy 0.20's own glTF and image loaders.

For the versioned studio publish workflow, see [rendering and recovery with Flamenco](flamenco-studio-pilot.md).

Without a Blender install (for example on a Linux box), `tests/fake-blender.sh` runs the same bridge on the official `bpy` wheel (`pip install bpy==5.3.0`).
