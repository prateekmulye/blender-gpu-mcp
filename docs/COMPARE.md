# How it compares

[Back to the README](../README.md)

Before writing this we reviewed the existing servers. One had no Apple Silicon build, and its installer loaded an unverified native library into Blender's process. Another sent telemetry by default and let the model run any Python inside Blender. Both are serious risks on a developer machine. This server keeps the model to a fixed list of bounded operations, and it treats the Mac GPU as the main target, not an afterthought.

Checked 13 December 2026. Star counts and features change, so follow the sources. The other tools do things this one deliberately doesn't (run any Python, fetch assets, call AI generators), so pick by what you need.

| | **blender-gpu-mcp** | [MCP for Blender](https://github.com/ahujasid/blender-mcp) (ahujasid, ~37k stars) | [Blender Lab MCP](https://www.blender.org/?p=96198) (official Claude connector) | [rust-blender-mcp](https://github.com/EL4CTEO/rust-blender-mcp) | [StraySpark Blender MCP](https://www.strayspark.studio/blog/official-blender-mcp-server-comparison-2026) (commercial) |
|---|---|---|---|---|---|
<<<<<<< HEAD
| Runs model-written Python | **Never.** 262 typed tools with bounded inputs | Yes, `execute_blender_code`. Optional `BLENDER_MCP_SAFE_MODE=1` screens scripts | Yes. blender.org says it runs generated code with no guards and suggests a VM | Yes, `exec` (default `guarded`, or `off` or `full`) beside 21 typed tools | Off by default, can be granted |
=======
| Runs model-written Python | **Never.** 290 typed tools with bounded inputs | Yes, `execute_blender_code`. Optional `BLENDER_MCP_SAFE_MODE=1` screens scripts | Yes. blender.org says it runs generated code with no guards and suggests a VM | Yes, `exec` (default `guarded`, or `off` or `full`) beside 21 typed tools | Off by default, can be granted |
>>>>>>> 41e3510
| Socket auth | 256-bit token, loopback only | README: "no authentication or encryption" | Not stated | Token handshake on a local socket | Optional bearer token |
| Telemetry | None, enforced by a policy check in `scripts/check.sh` | A minimal anonymous usage record by default (content only if you opt in); `DISABLE_TELEMETRY=true` turns it off | Not stated | Not described | None (vendor claim) |
| File sandbox | One workspace, checked in Rust and again in Blender | Not described ([CVE-2026-66004](https://cve.report/CVE-2026-66004), a path traversal in the Poly Haven download tool, fixed in July 2026) | Not stated | Not described | Read and write path jails on by default (vendor claim) |
| Apple Silicon | Universal binary, Cycles on Metal by default | Python, runs where Blender runs | Blender 5.1+ | darwin-arm64 npm package since early December 2026 | macOS untested (vendor page) |
| Game-engine export | GLB + manifest (SHA-256, budget verdict), sprite atlases for Phaser and Bevy, [tested in three.js, Phaser and Bevy](PROOF.md#engines) | Through Python | Through Python | Through Python | Not checked |
| Impossible geometry | [Solved for the camera and measured](PROOF.md#impossible) | Through Python | Through Python | Through Python | Not checked |
| Asset libraries, AI generation | No network code by design. The `handoff` toolset prepares packs for any video model and measures what comes back | Poly Haven, Sketchfab and 3D generators | No | No | Generation providers off until enabled |
| Price | Free, GPL-3.0-or-later | Free, GPL-3.0 (optional paid features) | Free | Free, Apache-2.0 | $79.99 / $249.99 |

**Where this server is behind.** It can't do anything outside its typed tools, so a one-off trick that a few lines of Python would handle may need a new tool. It has no asset-store integration and never calls a generator itself (you run generations in your own tool and bring them back). It is new, with few users, and its live add-on mode has had less testing than headless mode. Only Blender 5.3 has been tested. Which machines have a recorded run is on the [proof page](PROOF.md#where-the-runs-were-made). Fluid (Mantaflow) simulation needs a full Blender install, because it crashes inside the `bpy` Python module.

**AI generation inside Blender, compared.** These tools generate media from Blender; this server instead hands exact Blender data to whatever generator you use and checks the result.

| | **blender-gpu-mcp `handoff`** | [Higgsfield Blender add-on](https://higgsfield.ai/blog/higgsfield-blender-plugin) | [Reshoot](https://superhivemarket.com/products/reshoot) | [ComfyUI-BlenderAI-node](https://github.com/AIGODLIKE/ComfyUI-BlenderAI-node) |
|---|---|---|---|---|
| What leaves Blender | Start/end frames, clay, inverse depth, normals, structure edges, OpenPose skeleton, per-frame camera intrinsics and extrinsics, control videos, SHA-256 manifest | Scene as the starting point for cloud generation; phone-driven camera | Beauty, mist depth, world normals, albedo, selection mask to your local ComfyUI | Whatever your ComfyUI graph reads |
| What comes back | The clip as frames and a movie clip, plus a measured continuity report (structure kept, framing shift, colour, format) and a camera recommendation | Meshes, rigs, images and flat videos into the scene | Images, and short Wan 2.2 videos, in the Image Editor | Images |
| Where generation runs | Your choice (any provider or local model); the server has no network code | Higgsfield cloud, credits | Your GPU (16 GB VRAM for motion) | Your GPU |
| Price | Free, GPL-3.0-or-later | Higgsfield credits | $39 | Free |

Checked 13 December 2026 from each vendor's page.
