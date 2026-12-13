---
name: blender-gpu-mcp
description: Use first whenever you drive Blender through the blender-gpu-mcp server. Covers toolsets, token-saving habits, the workspace sandbox, budgets and which recipe skill to load for a task.
---

# Working with blender-gpu-mcp

blender-gpu-mcp gives you typed, sandboxed Blender tools. It has no raw Python, by design. Everything you make lands in the workspace and is meant to reach a game engine: three.js (GLB), Phaser (sprite atlas JSON) or Bevy (GLB plus an atlas grid).

## Before you start

1. Call `toolsets` with no arguments to see what is enabled. Only `core` is on at the start.
2. Enable only what the task needs, for example `toolsets {"enable":["modeling","uv"]}`, and disable it when you're done. Hidden toolsets cost no tokens.

| Toolset | For |
|---|---|
| core | Scene, primitives, materials, modifiers, lights, camera, keyframes, render, sprites, glTF export, save |
| modeling, uv | Edit-mesh steps by rule, curves, text, booleans, mesh health; unwrap, pack, texel density, checker |
| sculpt | Remesh, brush strokes, low-poly copy, normal-map bake |
| animation | Armatures, auto weights, pose keys, keys on any setting, shape keys, NLA, bake, turntable |
| grease_pencil | 2D drawing and frame-by-frame animation |
| render | Video and sequence output, EXR passes, lens, light rigs, sky/HDRI, settings, compositor |
| vfx | Rigid bodies, joints, particles, fields, cloth, soft body, fluids, ocean, bake, sims to keys |
| tracking | Footage, feature tracking, camera solve, masks |
| video | Sequencer edits, transitions, markers, storyboards, animatics |
| advanced | Any setting, modifier, constraint, node graph or allowlisted operator, type-checked |

## Habits that save tokens and mistakes

- **Batch.** Put up to 64 calls in one `batch`. Prefer one `mesh_edit` with many steps over many calls.
- **Look before you guess.** Use `describe` (advanced) to read a target's settings and enum options before `set_props`. Use `mesh_info`, `uv_info`, `physics_info`, `track_info`, `vse_info` and `anim_info` to check results.
- **Small previews.** `render` with `return_image: true` shows you a downscaled copy (`preview_size`). The full image stays on disk.
- **Paths are workspace-relative** (`models/hero.glb`). Absolute paths, `..` and hidden folders are refused. So are file-path settings inside `set_props`.
- **Errors are atomic.** A failed call leaves the scene as it was, so fix the argument it names and retry.
- **Exports carry a budget.** `export_model` and `render_sprites` take `budget` (`phone`, `web` or `desktop`) and report problems. Fix them before you hand the asset over.

## Recipe skills

| Task | Skill |
|---|---|
| A prop or building block for a game | game-prop |
| A sculpted character that animates in an engine | sculpt-to-game-character |
| 2D animated sprites for Phaser or Bevy | sprite-animation-2d |
| A product shot or turntable video | product-turntable |
| CG in live footage | vfx-shot |
| Edit, storyboard or animatic | edit-and-animatic |
| Procedural terrain, scatter, kitbash | procedural-environment |
| Physics baked into game-ready animation | physics-for-games |

## Done means verified

Finish with the check the recipe names, such as `mesh_info` watertight, a budget pass, a render you looked at, or `vse_info`. Then `save_blend` if the user wants the source file.
