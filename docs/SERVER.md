# Running the server

[Back to the README](../README.md) · [Every tool](TOOLS.md) · [Proof](PROOF.md)

## Install on a Mac

Requirements: an Apple Silicon Mac (Intel Macs work, but Blender's Metal backend only supports Apple GPUs, so they render on the CPU) and [Blender](https://www.blender.org/download/) 5.3 in `/Applications`.

The [Quick start](../README.md#quick-start) builds from source with `cargo install`. Once a release is published, you can install a prebuilt universal binary from its folder (archive plus `SHA256SUMS`) instead:

```bash
scripts/install.sh ~/Downloads/bevel-0.1.0          # checks SHA-256, installs ~/.local/bin/bevel
scripts/install.sh ~/Downloads/bevel-0.1.0 --addon  # also installs the live-mode add-on and a token
bevel doctor                                        # expect: device GPU, backend METAL, your Apple GPU
```

**The first GPU render is slow.** On a first run Blender compiles its Metal shaders, which can take a few minutes. Run `bevel doctor` and one small render once after installing so an MCP client does not time out on its first real render.

From source (Rust 1.82+): `scripts/release.sh` builds the universal binary and checksums into `dist/`, or `cargo build --release --locked` for your own machine only.

For versioned Fountain screenplays, run `python3 scripts/screenplay.py --help` from the extracted release archive or the source checkout. The script runs with Python 3 and uses its standard library.

Add it to Claude Code:

```bash
claude mcp add bevel -- ~/.local/bin/bevel serve --workspace ~/BlenderAssets
```

Options: `--blender PATH` (or `BLENDER_PATH`), `--workspace DIR` (or `BEVEL_WORKSPACE`, default `~/BlenderAssets`), `--live [--port 9876]`, `--http [--http-port 9877]`, `--no-resume`, `--toolsets core,...` (or `all`) to choose which toolsets are listed at start, `--compact` to list only six tools (for models with little context), and `--structured` to add MCP `structuredContent` to replies.

## How it works

```
MCP client (Claude Code, Claude Desktop, Cursor, ...)
   │ stdio (default) or Streamable HTTP on 127.0.0.1, JSON-RPC
Bevel (Rust): schema checks, workspace sandbox, budgets, manifests,
   │                     journal + autosave + resume, project notes (.bgmcp/)
   │ 127.0.0.1 socket + 256-bit token
Blender 5.3 (headless, or your open Blender with the Bevel Bridge add-on)
   └─ fixed list of named operations (no eval, no exec)
```

**Headless mode** (default) starts Blender in the background on the first tool call, with `--factory-startup --disable-autoexec`, so your startup scripts and add-ons never run. The bridge script is embedded in the binary and re-verified by SHA-256 before every start.

**Live mode** (`--live`) talks to the Bevel Bridge add-on inside an open Blender, so you can watch the scene being built.

### Sessions that survive crashes and restarts

The workspace is the session, so long work does not start over ([design](../design/0001-live-session.md)):

- **Autosave and resume.** After each change the scene is saved to `.bgmcp/autosave.blend` and the call is added to a journal. If Blender crashes, a call loses it, or Claude Code restarts, the next call loads the autosave, replays the journal steps after it and carries on. If pending edits cannot all be replayed, the request stops and keeps the saved state intact. A fixed tool list may refuse a pending edit. Reopen with the needed tools to retry. `--no-resume` starts from an empty scene.
- **`project`.** The brief, characters, locations, shots and assets (with status, camera, frames and outputs), decisions and to-dos, plus the latest steps and restore points, in a few hundred tokens. The model reads it at the start instead of guessing.
- **`checkpoint`.** Named restore points: save, restore, list, delete. `batch` with `atomic: true` attempts to restore the scene on a step failure. Files already written by batch steps remain. If the live connection changes during the batch, inspect the open scene before restoring anything.
- **Progress.** Renders report each finished frame and batches each step, as MCP `notifications/progress` and in `.preview/status.json` for live panes.
- **Stdio or HTTP.** Stdio is the default. `serve --http` (port 9877, or `--http-port N`) serves Streamable HTTP at `http://127.0.0.1:9877/mcp` instead, so one Blender session outlives Claude Code restarts and can be shared by several clients (calls run one at a time). It listens on 127.0.0.1 only, checks Host and Origin, and needs the token file as a bearer token; long calls stream their progress over SSE. All toolsets are on in HTTP mode.

```bash
bevel token     # once
bevel serve --http --workspace ~/BlenderAssets &
claude mcp add --transport http bevel http://127.0.0.1:9877/mcp \
  --header "Authorization: Bearer $(cat ~/Library/Application\ Support/bevel/token)"
```

## Testing

To repeat what this project says about itself, claim by claim, use [the proof page](PROOF.md). The commands below are the developers' gate.

Everything runs locally; no CI minutes are needed:

```bash
scripts/check.sh                       # fmt, clippy, unit tests, policy checks
BLENDER_PATH=/Applications/Blender.app/Contents/MacOS/Blender scripts/check.sh --e2e
BLENDER_PATH=... python3 tests/studio_showcase.py target/release/bevel ./ws   # film and level recipes
python3 tests/live_check.py target/debug/bevel /Applications/Blender.app/Contents/MacOS/Blender "$(mktemp -d)"   # live mode, opens Blender windows
```

**How much of Blender is covered.** [`docs/COVERAGE.md`](COVERAGE.md) lists what professionals do in every Blender workspace and marks each task proven, or missing, with the reason. A task counts as proven when a test does it and measures the result. The totals for tasks, toolbar buttons, brushes and nodes are at the top of that page, and the gaps are named with the reason. `scripts/coverage.py check` fails if a button or brush is left off the map or the page says anything the runs do not.

`--e2e` runs `tests/impossible.py`, which builds every impossible object in real Blender, renders pairs with different joins and compares the pixels.

`--e2e` also runs `tests/precise_check.py`, which places precision parts in Blender and checks them there, and `tests/session_check.py`: it kills Blender mid-session and restarts the server, and checks the scene comes back (autosave plus journal replay), that atomic batches roll back, and that progress notifications arrive.

`--e2e` drives real Blender over MCP: it builds, animates, renders, exports and renders a sprite atlas, and checks that sandbox escapes fail. It then loads the results with the Khronos glTF Validator, three.js `GLTFLoader`, Phaser 4 in headless Chromium, and Bevy 0.20's own glTF and image loaders.

For the versioned studio publish workflow, see [rendering and recovery with Flamenco](flamenco-studio-pilot.md).

Without a Blender install (for example on a Linux box), `tests/fake-blender.sh` runs the same bridge on the official `bpy` wheel (`pip install bpy==5.3.0`).

## Moving from blender-gpu-mcp

This project was called blender-gpu-mcp, its plugin `bgmcp` and its add-on GPU MCP Bridge. Old projects open as they are. To move a setup over:

- **The program.** Install it again; the command is now `bevel`. `scripts/install.sh` turns an old `~/.local/bin/blender-gpu-mcp` into a link to it, so existing client settings keep working. If you installed with Cargo, run `cargo uninstall blender-gpu-mcp` and change the command in your client from `blender-gpu-mcp` to `bevel`.
- **The Claude Code plugin.** Update the marketplace with `/plugin marketplace update prateekmulye`. Claude Code moves the plugin and its settings to the new name, and the commands become `/bevel:studio` and so on. If they are missing, run `/plugin install bevel@prateekmulye`. If you set the server path yourself, check that it still points at the program.
- **A server you added by hand.** `claude mcp remove blender-gpu-mcp`, then add it again as shown above. Permission rules that name `mcp__blender-gpu-mcp__` tools need `mcp__bevel__` instead.
- **Live mode.** Install the new add-on over the old one. It keeps your port and workspace.

These need nothing from you: a token file in the old `blender-gpu-mcp` settings folder is still used, `BGMCP_WORKSPACE` still works when `BEVEL_WORKSPACE` is not set, and the hidden `.bgmcp` folders, the marks inside saved `.blend` files and the format names in exported JSON (such as `bgmcp.asset/1`) keep their old spelling so that nothing made earlier stops loading.
