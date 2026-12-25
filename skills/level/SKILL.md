---
name: level
description: Gray-box a playable game level from a short brief - player metrics, landmark, routes, cover, spawns - review it with top-down and player-eye renders, and export a GLB with colliders for three.js, Phaser or Bevy.
argument-hint: "[level brief, e.g. '2-team arena, 32 m square, one raised platform'] [phone|web|desktop]"
disable-model-invocation: true
---

# /bgmcp:level

Brief: $ARGUMENTS

Load game-level-design (and game-prop for any hero props).

1. Restate the brief as a plan: genre, camera (first, third, top-down), footprint in meters, routes, landmark, spawns, budget (`web` if not given). Sketch the layout as a small ASCII grid in your reply.
2. `toolsets` with `{"enable":["modeling","uv","render","advanced"]}`, `reset_scene`.
3. Build it in one or two `batch` calls: floor, walls, platforms, ramps (wedge recipe), cover, landmark, spawns, the magenta player-scale capsule. Colour-code with shared materials.
4. `mesh_info` on ramps and stairs. Fix anything not watertight.
5. Draw a top-down map to scale (`view_render` with `kind` plan, in the render toolset) and one player-eye view per spawn, small, with `return_image`. Check the design rules (landmark visible, loops, cover spacing) and fix.
6. `export_model` with `collider` `trimesh` for static geometry and the chosen `budget`. Report triangle count, the budget verdict and the file paths.
