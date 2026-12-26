# blender-gpu-mcp

**Let Claude, or any MCP client, build, animate, render and export in Blender 5.3, without running a line of model-written Python.** One Rust binary, 310 typed tools, and [a recorded test run behind each claim](docs/PROOF.md). ([Website](https://prateekmulye.github.io/blender-gpu-mcp/))

- **Typed tools only.** The model picks from a fixed list of operations with checked, bounded inputs. There is no "run this script" tool.
- **Your files stay yours.** Every path is held inside one workspace folder. Blender listens on this computer only, behind a 256-bit token. No telemetry.
- **It measures what it makes.** The tools report sizes, gaps, slide and error, so a model can check a result without seeing it.
- **Ready for games and film.** GLB files with a manifest and a triangle budget, sprite atlases, USD, Alembic, multilayer EXR, and packs for AI video models.
- **Uses your graphics chip.** Cycles picks Metal on Apple Silicon, or OptiX, CUDA, HIP or oneAPI, and says so when it has to use the processor.

## Proof

Each row is measured in real Blender by a test you can run. The middle column is written by the recorder, not by hand.

<!-- proof:start (written by scripts/proof.py page) -->
998 of 998 claims have a recorded run.

| We say | Measured | Repeat it |
|---|---|---|
| [No tool reads or writes outside the workspace folder](docs/PROOF.md#safety-no-tool-reads-or-writes-outside-the-workspace-folder) | 312 escape attempts refused (limit: at least 100) | `python3 scripts/proof.py run safety` |
| [The server and Blender hold no connection to anything but this computer](docs/PROOF.md#safety-the-server-and-blender-hold-no-connection-to-anything) | holds | `python3 scripts/proof.py run safety` |
| [After Blender crashes, the next call brings the scene back](docs/PROOF.md#core-after-blender-crashes-the-next-call-brings-the-scene) | holds | `python3 scripts/proof.py run session_check` |
| [Five exports load in three.js, with their skins, clips and morph targets](docs/PROOF.md#engines-five-exports-load-in-three-js-with-their-skins) | 5 of 5 | `python3 scripts/proof.py run engines` |
| [The same five exports load in Bevy](docs/PROOF.md#engines-the-same-five-exports-load-in-bevy) | 5 of 5 | `python3 scripts/proof.py run engines` |
| [A product built to a size in millimeters has that size in the exported file, as the Khronos auditor measures it](docs/PROOF.md#engines-a-product-built-to-a-size-in-millimeters-has) | 0 mm (limit: at most 0.1) | `python3 scripts/proof.py run asset_auditor` |
| [Product models pass the Khronos Asset Auditor, except a pixel density check that mixes up its units](docs/PROOF.md#engines-three-products-pass-22-of-the-23-checks-of) | holds | `python3 scripts/proof.py run asset_auditor` |
| [An impossible object closes in the picture to a hundredth of a pixel](docs/PROOF.md#impossible-an-impossible-object-holds-to-a-hundredth-of-a) | 0.0001 px (limit: under 0.01) | `python3 scripts/proof.py run impossible` |
| [Generated walks and runs follow the joint curves of measured people](docs/PROOF.md#motion-hip-knee-and-ankle-follow-published-curves-of-walking) | 7.57 degrees (limit: under 9) | `python3 scripts/proof.py run human_motion` |
| [Planted feet stay within 1 mm over a full cycle in five styles on two rigs](docs/PROOF.md#motion-planted-feet-stay-within-1-mm-over-a-full) | 0.257 mm (limit: under 1) | `python3 scripts/proof.py run motion_blender` |
| [On a control rig, hands and feet reach the place asked for](docs/PROOF.md#rigging-hands-and-feet-arrive-within-half-a-millimeter-of) | 0.0507 mm (limit: under 0.5) | `python3 scripts/proof.py run rig_blender` |
| [Bodies in a street, a fleeing herd and a flock never cut into each other](docs/PROOF.md#crowds-in-a-street-of-70-people-a-fleeing-herd) | 0 contacts | `python3 scripts/proof.py run crowd_blender` |
| [Water, glass and diamond reflect light as Fresnel's equations say](docs/PROOF.md#fluids-water-glass-and-diamond-mirror-the-share-of-light) | 0.0134% (limit: at most 0.6) | `python3 scripts/proof.py run fluids_blender` |
| [A pendulum swings at the rate physics gives](docs/PROOF.md#matter-a-pendulum-keeps-time-within-half-a-percent) | 0.00898% (limit: at most 0.5) | `python3 scripts/proof.py run matter_blender` |
| [Broken pieces add up to the solid's volume](docs/PROOF.md#destruct-pieces-of-every-pattern-are-closed-and-add-up) | 0.00076% (limit: under 0.1) | `python3 scripts/proof.py run destruct_blender` |
| [One layer holds a million instances with under a million stored triangles](docs/PROOF.md#worlds-one-layer-holds-a-million-instances-with-under-a) | 544,500 (limit: under 1,000,000) | `python3 scripts/proof.py run worlds` |
| [A red blood cell has the published volume (94 µm3)](docs/PROOF.md#micro-a-red-blood-cell-has-the-published-volume-94) | 0.126 µm³ away (limit: at most 2) | `python3 scripts/proof.py run micro` |
| [Most brushes change a surface within 10% of what a real mouse does](docs/PROOF.md#brushes-40-of-the-50-change-the-surface-by-within) | 40 of 50 brushes | `python3 scripts/proof.py run brushes` |
| [USD exports match the Blender scene, read with the OpenUSD library](docs/PROOF.md#interchange-usd-exports-y-up-in-meters-or-z-up) | 0.00141 mm (limit: under 0.1) | `python3 scripts/proof.py run interchange` |
| [An edit sent out as OpenTimelineIO and read back shows the same picture on every frame](docs/PROOF.md#editorial-an-edit-written-to-opentimelineio-and-read-back-shows) | holds | `python3 scripts/proof.py run editorial` |
| [The camera solves to under a pixel on three of four real handheld shots](docs/PROOF.md#footage-on-three-of-four-real-handheld-shots-the-camera) | 0.951 px (limit: under 1) | `python3 scripts/proof.py run real_footage` |
| [One click cuts a subject out of the test footage, worst frame against the true shape](docs/PROOF.md#footage-clicked-once-sam-2-1-on-this-machine-overlaps) | 98% (limit: at least 90) | `python3 scripts/proof.py run cutouts` |
| [The same set filmed from another camera is caught](docs/PROOF.md#handoff-the-same-set-filmed-from-another-camera-is-caught) | 26.9% of the structure kept (limit: under 50) | `python3 scripts/proof.py run handoff` |
| [`find_tools` has the right tool in its first five for plain requests](docs/PROOF.md#any-model-find-tools-finds-the-right-tool-from-plain-words) | 96% of the requests it was tuned on (floor 90%) 81% of the unseen requests (floor 75%) | `python3 scripts/proof.py run cargo` |
| [The official MCP conformance suite finds no failure outside a published list of reasons](docs/PROOF.md#any-model-in-the-official-mcp-conformance-suite-revision-2025-11) | 0 | `python3 scripts/proof.py run mcp_conformance` |
| [Changes made by hand in the open window reach the assistant in words](docs/PROOF.md#live-in-the-open-window-what-the-artist-changes-by) | holds | `python3 scripts/proof.py run live_hands` |
| [A render is seen in the open window while it is made](docs/PROOF.md#live-a-render-is-seen-in-the-open-window-while) | holds | `python3 scripts/proof.py run live_render` |
| [A simulated dam break follows the water heights measured in a laboratory](docs/PROOF.md#fluids-in-a-real-dam-break-measured-at-marin-spheric) | 25.7 mm (limit: at most 55) | `python3 scripts/proof.py run dam_break` |
<!-- proof:end -->

**All claims, with the line of code that decides each one, the date, the machine and the full output: [docs/PROOF.md](docs/PROOF.md).**

### Repeat it

You need [Blender 5.3](https://www.blender.org/download/), [Rust](https://rustup.rs) 1.82 or newer and Python 3.9 or newer. A few checks need more: `espeak-ng` for lip sync, Node.js for three.js, the Khronos asset auditor and the MCP conformance suite, a C compiler for Bevy, `pip install opentimelineio otio-cmx3600-adapter` for edit files, `pip install numpy mcap` and `ffmpeg` for the real camera shots (a 450 MB download), `pip install xlrd` for the dam break, and SAM 2.1 for cut-outs (setup at the top of [`scripts/localcut.py`](scripts/localcut.py)). If one is missing, the run says which claims it could not check.

```bash
git clone https://github.com/prateekmulye/blender-gpu-mcp && cd blender-gpu-mcp
export BLENDER_PATH=/Applications/Blender.app/Contents/MacOS/Blender   # or the path to blender on Linux
python3 scripts/proof.py run --claim 'inside out'   # one claim, by any words from it
python3 scripts/proof.py run                        # everything
python3 scripts/proof.py page                       # write the proof page again with your own numbers
```

### Not proven yet

- **Most tests on a Mac, and other graphics chips.** On an Apple M5 Pro four tests are recorded: rendering on Metal, safety, recovery after a crash, and the long end to end run. The rest are recorded on Linux with a processor. NVIDIA, AMD and Intel graphics chips have not been tried.
- **A person at the open window.** Working side by side is tested with a script that plays the artist, on a virtual screen without a graphics card.
- **Windows and Godot.** Not tried.
- **Maya, Houdini, Nuke, Resolve, Premiere, Avid, Unreal and paid AI video models.** The files are checked with open libraries, not in those programs.

The [full list](docs/PROOF.md#what-is-not-proven) is kept next to the claims.

## Quick start

```bash
cargo install --git https://github.com/prateekmulye/blender-gpu-mcp --locked
blender-gpu-mcp doctor        # finds Blender and says what Cycles will render on
claude mcp add blender-gpu-mcp -- blender-gpu-mcp serve --workspace ~/BlenderAssets
```

Then ask for something like *"make a low-poly wooden crate, render it and export a GLB for three.js"*. Everything lands in `~/BlenderAssets`. Claude Desktop, Cursor and other MCP clients run the same `blender-gpu-mcp serve` command. No binary release is published yet, so this builds from source.

The first render on a graphics chip is slow, because Blender compiles its shaders once. Run one small render after installing so your client does not time out on the first real one.

Prefer guided film and game work? The same repository is a Claude Code plugin with 45 skills (8 of them slash commands) and 26 specialist agents:

```text
/plugin install bgmcp --marketplace prateekmulye/blender-gpu-mcp
/bgmcp:studio
```

## See it work

Every picture came from tool calls to this server, with no hand edits in Blender: [`tests/showcase.py`](tests/showcase.py) and [`tests/impossible_showcase.py`](tests/impossible_showcase.py). They were rendered on a processor.

| | |
|---|---|
| ![Product shot](docs/images/product.jpg) | ![Impossible triangle with a moving camera](docs/images/impossible-orbit.gif) |
| **Product shot.** Light rig, sky, depth of field and a compositor finish | **An impossible triangle that holds while the camera moves.** It is solved again on every frame |
| ![Physics](docs/images/physics.gif) | ![Endless staircase](docs/images/impossible-stairs.gif) |
| **Physics for games.** Rigid bodies and cloth baked to keys, so an engine needs no physics | **A staircase that only climbs.** No cut and no compositing |
| ![Sculpt](docs/images/sculpt.jpg) | ![Sprite atlas](docs/images/sprite-atlas-8dir.png) |
| **Sculpt to game asset.** A low-poly copy with a baked normal map | **3D to sprites.** Atlas, Phaser JSON and a Bevy grid |

## What it can do

| Area | Toolsets |
|---|---|
| Build | `core`, `modeling`, `precision` (exact CAD-style parts), `sculpt`, `brushes` (Blender's own brushes), `uv`, `surface` (materials, baking, painting with image models) |
| Move | `animation`, `motion` (walks built from measured people, motion capture, lip sync), `rigging` (control rigs), `crowds`, `grease_pencil` |
| Simulate | `vfx`, `matter` (natural physics for 48 materials), `destruct`, `fluids` |
| Worlds | `editable` (places you can keep changing), `buildings` (temples, houses, small towns), `worlds` (terrain, roads, cities), `micro` (cells, crystals, DNA), `impossible` |
| Finish | `render`, `style`, `tracking` (camera, moving objects, cut-outs), `video`, `editorial` (edits for Premiere, Resolve and Avid), `interchange`, `handoff` (AI video), `studio` (versioned publishes) |
| The rest of Blender | `advanced`: any typed setting, modifier, constraint, node or allowed operator |

By default the server lists 29 tools (25 KB). Turning on all optional toolsets lists 310 tools (552 KB). A model with little context can start with `serve --compact`, which lists only the few it needs to find and run the others.

**How much of Blender that covers:** [docs/COVERAGE.md](docs/COVERAGE.md) lists what professionals do in every Blender workspace and marks each task as proven or missing.

## Read more

| | |
|---|---|
| [Proof](docs/PROOF.md) | Every claim, its measured value, and the steps to repeat it |
| [Every tool](docs/TOOLS.md) | All toolsets and their limits, small models, game engine notes |
| [Running the server](docs/SERVER.md) | Mac install, live mode, HTTP, sessions that survive a crash, testing |
| [The studio plugin](docs/STUDIO.md) | Commands, agents, skills, versioned publishes |
| [How it compares](docs/COMPARE.md) | Other Blender MCP servers and AI add-ons, dated and sourced, including where this one is behind |
| [Security](SECURITY.md) | What the model can and cannot do |
| [Contributing](CONTRIBUTING.md) | Adding a tool, and the proof it needs |

## Good to know

- **It can't do what no tool covers.** A one-off trick that takes three lines of Python may need a new tool here.
- **It never generates media or downloads assets.** You run generators yourself and bring the result back; `handoff` prepares and checks it.
- **Only Blender 5.3 is tested.** The server starts on 4.2 or newer, but most toolsets use 5.x features.

mcp-name: io.github.prateekmulye/blender-gpu-mcp

## License

GPL-3.0-or-later, because Blender add-ons that use its Python API must be. What you make with it is yours. The precision kernel in `crates/` is a fork of [Sculta](https://github.com/wrong-nebula/sculta) under the same license; see [crates/NOTICE.md](crates/NOTICE.md).

Built for Zibble and shared for anyone making games on a Mac. Blender is a trademark of the Blender Foundation; this project is not affiliated with or endorsed by it.
