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

Options: `--headless` (no window), `--blender PATH` (or `BLENDER_PATH`), `--workspace DIR` (or `BGMCP_WORKSPACE`, default `~/BlenderAssets`), `--live [--port 9876]`, `--http [--http-port 9877]`, `--no-resume`, `--toolsets core,...` (or `all`) to choose which toolsets are listed at start, `--compact` to list only six tools (for models with little context), and `--structured` to add MCP `structuredContent` to replies.

## How it works

```
MCP client (Claude Code, Claude Desktop, Cursor, ...)
   │ stdio (default) or Streamable HTTP on 127.0.0.1, JSON-RPC
blender-gpu-mcp (Rust): schema checks, workspace sandbox, budgets, manifests,
   │                     journal + autosave + resume, project notes (.bgmcp/)
   │ 127.0.0.1 socket + 256-bit token
Blender 5.3 (a window in front of you, or without one where there is no screen)
   └─ fixed list of named operations (no eval, no exec)
```

### In front of you

The first tool call opens Blender in a window, and every edit happens there while you watch ([design](../design/0002-in-front-of-the-artist.md)). On a Mac it comes to the front and the first time fills your biggest screen. Move it where you like: it opens in the same place next time.

- **It follows the work.** The view moves to what each step changes, puts a box around it, draws a line from where a moved thing was, and says in words what is being done. When you turn the view yourself, it is yours for a moment. `Back to Previous`, at the top, brings all of Blender's editors back.
- **Work in it at any time.** What you change by hand is told to the assistant in words with its next reply ("House: location [0,0,1] to [3,1,1]"), taken from Blender's own data, so it needs no picture to notice. Your work wins: a step that names something you changed, which the assistant has not been told about, is refused once with what you changed. When you turn the window to another scene, the assistant's next change is refused once and names both scenes, so that it asks which one you mean. What you changed in the scene you left is told as well. What an animation plays when you go to another frame is not taken for your work. While you drag something, or have a shape open for editing, a change waits a little and is then refused.
- **Answer in Blender.** When the assistant proposes a change to an editable world, a material or a single point, the *Assistant* tab in the side bar of the 3D view (key N) says what would change and what it costs. There you say yes or no, leave a part out, answer a question about your own work, or press *Show me where*, which marks the parts and selects nothing. Below it the last change can be taken back, and the selected part kept for yourself. The assistant is told with its next reply. If the scene has changed since the proposal, yes shows what it would do now and makes nothing.
- **You see a render being made.** `render`, `render_animation`, `render_passes`, `layers_render`, `view_render` and `handoff_pack` show the picture large in the window while it forms, with how far it is, the time left and, for a sequence, the finished pictures in a row below. One press of Esc stops it at any time, and the assistant is told what is left: the finished pictures of a new sequence stay in the folder, and it hears from which frame to go on; a sequence over earlier pictures, a still and a video leave everything as it was. Until it is done the scene takes no keys and clicks; then it comes back by itself, or at once when you click or press a key. A timeline that was playing plays on afterwards. Another window may show another scene meanwhile. Pictures that take less than a third of a second are not all shown. Closing the view or using it for something else does not stop the render. Closing the window that Blender renders in does, and then nothing is written. If the assistant leaves, a sequence ends after the current picture, and a still or a video ends at once. To have the time instead, untick *Show them while they are made* under *Renders* in the *Assistant* tab, or start the server with `BGMCP_SHOW_RENDERS=0`; the window then stands still until a render is done. If Blender ends in the middle, the finished pictures of a new sequence stay, and the same call renders all again: you may have changed anything by hand, so no older picture is mixed in unseen. A picture that a full disk cut off is noticed and never replaces a good one. With EEVEE each picture appears when it is finished.
- **Undo keeps your work.** What you did by hand is saved as a step of its own before the assistant's next change. `checkpoint` undo takes back the assistant's step only, and is refused when going back would drop yours.
- **It stays open.** When the assistant leaves, the window stays, and the next session in the same workspace goes on in it, with what you did in between.
- **Your own Blender.** If you have Blender open on the workspace with the GPU MCP Bridge add-on running, the assistant works there instead of opening a window. `--live` insists on that, on the port the add-on shows. The button *Open live view* gives the following view a window of its own. Without that view a render leaves your windows and editors as they are, whatever Blender is set to do with a render: the line at the bottom says how far it is, one Esc stops it, and until it is done Blender takes no other keys or clicks and keeps the 3D view dark. To see the picture form, open the live view first. The picture is in the workspace folder afterwards, and in Blender's Image Editor as *Render Result*.

Limits: baking, and the small pictures that other tools make (sprites, options to choose from, style matching, review sheets), still keep the window still until they are done. Showing a render takes extra time, clearly so on a computer without a graphics card. While a picture is being made, a click on Blender's close button does nothing you can see until that picture is finished. An add-on or script that closes the window that renders can end Blender; the close button does not. An Esc counts from when the window says that it renders. One pressed exactly between two pictures can be lost if the key before it was an Esc too: press it again. In a `batch` with `stop_on_error: false` an Esc ends only the picture being made, and the next render of the batch begins: press it once for each. Blender does not say why a render ended early, and mostly keeps the Esc to itself: the assistant is then told that it was most likely Esc, after checking that the picture could be written. A number that a driver sets, or that several animation layers mix, counts as played by the animation once another frame is shown, also when you changed it by hand there without setting a key. What you do to the bones of a pose is saved like all your work, but not told in words. What you did by hand since the assistant's last step is not in its save yet: if Blender crashes then, only Blender's own autosave may have it. On a computer that draws slowly the view changes to simple shading.

A very heavy scene is shown in plain shading, and the view then jumps instead of gliding. When the window is busy for long, the assistant waits up to five minutes and never closes it.

**Without a window**: `--headless`, or `BGMCP_HEADLESS=1` in the environment, for tests, servers and long batches. A computer without a screen, or reached over SSH, works this way by itself.

In both, Blender starts with `--factory-startup --disable-autoexec`, so your startup scripts and add-ons never run. The bridge script is embedded in the binary and re-verified by SHA-256 before every start.

### Sessions that survive crashes and restarts

The workspace is the session, so long work does not start over ([design](../design/0001-live-session.md)):

- **Autosave and resume.** After each change the scene is saved to `.bgmcp/autosave.blend` and the call is added to a journal. If Blender crashes, a call loses it, or Claude Code restarts, the next call loads the autosave, replays the journal steps after it and carries on. A save is due at the latest every 50 steps. Calls that only write files (renders, exports) are not repeated: the reply names their files and says which are missing. If everything stopped in the middle of a call, the reply names that call and what became of its files, and the scene is as it was before it. If pending edits cannot all be replayed, the request stops and keeps the saved state intact. A fixed tool list may refuse a pending edit. Reopen with the needed tools to retry. `--no-resume` starts from an empty scene.
- **`project`.** The brief, characters, locations, shots and assets (with status, camera, frames and outputs), decisions and to-dos, plus the latest steps and restore points, in a few hundred tokens. The model reads it at the start instead of guessing.
- **`checkpoint`.** Named restore points: save, restore, list, delete. `batch` with `atomic: true` restores the scene when a step fails, also when Blender or the server stops halfway. Files written since a restore point stay on disk, and the reply names them. If the live connection changes during the batch, inspect the open scene before restoring anything.
- **Long work in the background.** `job` starts a render, bake or simulation and answers at once with an id. `status` and `wait` tell how far it is, `stop` ends it at the next safe point (with `now` it closes Blender, and the scene comes back as it was before the job), and `minutes` sets a time limit. If the client goes away, the job goes on until it is done or a new session needs the folder; it then stops where it can be continued. An app that ends the server's process ends the job too. Either way the next session finds the job by its id, and `continue` picks it up: a picture sequence renders only what is missing (in an open window all of it), a video or a bake starts again. While a job runs, other calls that need the scene are turned away with its progress.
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
python3 tests/live_hands.py target/debug/blender-gpu-mcp   # an artist (a script) and the assistant in one open window
```

On Linux only, `--e2e` also runs the tests of renders in the open window. They press real keys and look at the screen, so they need the X11 libraries `libX11` and `libXtst`, ImageMagick, and Xvfb where there is no screen:

```bash
python3 tests/live_render.py target/debug/blender-gpu-mcp   # a render seen while it is made, stopped by hand, and after a crash
python3 tests/live_render_safe.py target/debug/blender-gpu-mcp   # what a render must never do to the scene and to earlier pictures
python3 tests/live_render_after.py target/debug/blender-gpu-mcp   # a timeline that plays, and what the artist does right after a render
python3 tests/live_render_own.py target/debug/blender-gpu-mcp   # in a Blender that the artist opened
```

**How much of Blender is covered.** [`docs/COVERAGE.md`](COVERAGE.md) lists what professionals do in every Blender workspace and marks each task proven, or missing, with the reason. A task counts as proven when a test does it and measures the result. The totals for tasks, toolbar buttons, brushes and nodes are at the top of that page, and the gaps are named with the reason. `scripts/coverage.py check` fails if a button or brush is left off the map or the page says anything the runs do not.

`--e2e` runs `tests/impossible.py`, which builds every impossible object in real Blender, renders pairs with different joins and compares the pixels.

`--e2e` also runs `tests/precise_check.py`, which places precision parts in Blender and checks them there, and `tests/session_check.py`: it kills Blender mid-session and restarts the server, and checks the scene comes back (autosave plus journal replay), that atomic batches roll back, and that progress notifications arrive.

`--e2e` drives real Blender over MCP: it builds, animates, renders, exports and renders a sprite atlas, and checks that sandbox escapes fail. It then loads the results with the Khronos glTF Validator, three.js `GLTFLoader`, Phaser 4 in headless Chromium, and Bevy 0.20's own glTF and image loaders.

For the versioned studio publish workflow, see [rendering and recovery with Flamenco](flamenco-studio-pilot.md).

Without a Blender install (for example on a Linux box), `tests/fake-blender.sh` runs the same bridge on the official `bpy` wheel (`pip install bpy==5.3.0`).
