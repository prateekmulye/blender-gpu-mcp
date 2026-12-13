# Security model

blender-gpu-mcp lets an AI model drive Blender on your computer. Blender's Python can do anything your user account can, so the design keeps the model away from Python entirely.

## What the model can and cannot do

- **Can:** call the named tools in `src/tools.rs`. Each has a closed JSON schema (unknown arguments are refused) with numeric bounds, checked in Rust and again in the bridge.
- **Cannot:** run Python, shell commands or Blender operators by name. There is no `exec`, `eval` or "run script" tool, and `scripts/check.sh` fails the build if one appears.
- **Cannot:** read or write outside the workspace folder. Paths must be relative; `..`, absolute paths, drive letters, backslashes and symlinked folders that leave the workspace are refused in Rust, and the bridge re-checks with `realpath`.
- **Cannot:** reach the network. blender-gpu-mcp has no HTTP client in its dependency tree, the bridge binds `127.0.0.1` only, and neither sends telemetry.

## Connections

- Headless mode: a fresh 256-bit token per Blender start, passed through an environment variable (not the command line) and removed from the environment by the bridge once read. Blender starts with `--factory-startup --disable-autoexec`.
- Live mode: the token lives in a file only your user can read (`blender-gpu-mcp token` creates it with mode 600; both sides refuse a file others can read). Compared in constant time.
- One client at a time; lines over 1 MiB are refused.

## Supply chain

- Four direct Rust dependencies (`serde_json`, `sha2`, `getrandom`, `base64`), pinned by `Cargo.lock`, built with `--locked`.
- The add-on is plain Python with no native code, so nothing unverified is ever loaded into Blender's process. The headless bridge is embedded in the binary and re-verified by SHA-256 before each start.
- Releases come with `SHA256SUMS`; `scripts/install.sh` checks them before installing anything.

## Known limits

- Anyone running as your user can already read the token and talk to the bridge; blender-gpu-mcp does not defend against malware on your account.
- Importing a model runs Blender's importers on that file. Only import files you trust.
- macOS binaries are not notarized (that needs a paid Apple Developer account). Build from source, or check the checksum before you run them.

Report a problem privately to the maintainers rather than in a public issue.
