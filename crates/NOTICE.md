# Precision kernel: fork of Sculta

`crates/solid-core` (package `bgmcp-solid`) and `crates/solid-lang` (package
`bgmcp-solid-lang`) are a fork of [Sculta](https://github.com/wrong-nebula/sculta)
by the Sculta contributors (wrong-nebula), taken from commit
`bdf85539a2b458ba50e2acd92ec8a15d3bbc048b` (v0.4.8-dev, 14 Dec 2026):

| Here | Upstream |
| --- | --- |
| `crates/solid-core` | `crates/sculta-core` |
| `crates/solid-lang` | `crates/sculta-lang` (plus `grammar/sculta_pipe.gbnf`) |

Sculta is licensed GPL-3.0-or-later, the same license as blender-gpu-mcp, so the
fork stays GPL-3.0-or-later (see `LICENSE` at the repository root). The library
names stay `sculta_core` and `sculta_lang` so the code is easy to trace and to
sync with upstream; the script language is still Sculta-Pipe.

## Changes from upstream

- `.blend` export no longer starts a Blender process (`export.rs`,
  `write_blend_from_glb_bytes` returns an error). blender-gpu-mcp places parts in
  its own Blender session instead (`precise_place`).
- Script file loads (`load`, `import`, ...) resolve relative paths against the
  server workspace and refuse hidden files and folders and anything outside the
  workspace (`scene.rs`, `resolve_import_path`).
- Formatted with rustfmt defaults; one clippy allow with a reason in `boolean.rs`.
- Tests that read Sculta's repository-wide files are removed or ignored
  (`lint_codes_doc.rs`; two corpus tests in `gbnf_grammar.rs`).

Everything else, including the boolean engine, bevels, shells, lint, renderer and
STEP/3MF/STL/glTF writers, is Sculta's work. Thank you to its authors.
