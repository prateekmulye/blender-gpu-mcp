# Security model

blender-gpu-mcp lets an AI model drive Blender on your computer. Blender's Python can do anything your user account can, so the design keeps the model away from Python entirely.

## What the model can and cannot do

- **Can:** call the named tools in `src/tools.rs`. Each has a closed JSON schema (unknown arguments are refused) with numeric bounds, checked in Rust and again in the bridge.
- **Cannot:** run Python or shell commands. There is no `exec`, `eval` or "run script" tool, and `scripts/check.sh` fails the build if one appears.
- **Can, within limits:** run Blender operators from an allowed list through the generic `run_op` tool, and only when the `advanced` toolset is on.
- **Cannot:** use the operators that step outside the scene through it: file, script, preference, window and add-on operators are off by category, and operators that write presets (Python files in your Blender config), read or write the system clipboard, load assets from other `.blend` files, run collection exporters or importers, or bake caches to disk are refused by name. Settings that hold file paths, driver expressions, scripts or compiled shader code (Cycles custom camera bytecode) cannot be set, and point caches cannot be switched to disk.
- **Cannot:** read or write outside the workspace folder. Paths must be relative; `..`, absolute paths, drive letters, backslashes and symlinked folders that leave the workspace are refused in Rust, and the bridge re-checks with `realpath`.
- **Cannot:** reach the network. blender-gpu-mcp has no HTTP client in its dependency tree, the bridge binds `127.0.0.1` only, and neither sends telemetry.
- **Separate helper:** `scripts/localgen.py` is not part of the server or add-on and is never run by a tool. You run it yourself to generate a plate with an open model: it starts the local `ltx-2-mlx` command or talks to a ComfyUI server on this machine (another host only with `--allow-remote`). It reads only files listed in a handoff manifest, after checking their SHA-256, and writes to `gen/` in the workspace.

- **Helper scripts are separate.** `scripts/localcut.py` runs a segmentation model for the `cutout` tool. You start it yourself; the server cannot. It reads jobs only from the workspace, refuses frame paths that leave it, loads weights only as safetensors, and downloads nothing unless you pass `--download`. `cutout_load` checks every matte against its hash before using it.

How this is tested, and what each test found: [the safety part of the proof page](docs/PROOF.md#safety). Repeat it with `python3 scripts/proof.py run safety`.

## Connections

- Headless mode: a fresh 256-bit token per Blender start, passed through an environment variable (not the command line) and removed from the environment by the bridge once read. Blender starts with `--factory-startup --disable-autoexec`.
- Live mode: the token lives in a file only your user can read (`blender-gpu-mcp token` creates it with mode 600; both sides refuse a file others can read). Compared in constant time.
- One client at a time; lines over 1 MiB are refused.

## Supply chain

- Four direct Rust dependencies from crates.io (`serde_json`, `sha2`, `getrandom`, `base64`) and the precision kernel, whose source is in [`crates/`](crates/NOTICE.md). All are pinned by `Cargo.lock`, built with `--locked`.
- The add-on is plain Python with no native code, so nothing unverified is ever loaded into Blender's process. The headless bridge is embedded in the binary and re-verified by SHA-256 before each start.
- Releases come with `SHA256SUMS`; `scripts/install.sh` checks them before installing anything.

## Helper scripts

- `scripts/localpaint.py` is not part of the server or add-on and no tool runs it. You run it to paint a `surface_views` pack with an open image model: it talks to a ComfyUI server on this machine (another host only with `--allow-remote`) or loads a model through the diffusers library (downloads only with `--download`). It reads the pack and writes to `gen/` in the workspace.

## Known limits

- Anyone running as your user can already read the token and talk to the bridge; blender-gpu-mcp does not defend against malware on your account.
- Importing a model runs Blender's importers on that file. Only import files you trust.
- macOS binaries are not notarized (that needs a paid Apple Developer account). Build from source, or check the checksum before you run them.

- On Windows the live-mode token file relies on your user profile's default permissions; the mode-600 check applies to macOS and Linux.

## Reporting a vulnerability

Please report security problems privately through GitHub's [private vulnerability reporting](https://github.com/prateekmulye/blender-gpu-mcp/security/advisories/new) rather than in a public issue. You should get a first answer within a week.
