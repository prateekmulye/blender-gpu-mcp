---
name: physics-for-games
description: Simulate rigid-body destruction, falling props, cloth flags or capes, soft bodies and oceans in Blender, bake them, and convert them into keyframes and morph targets that three.js and Bevy play without a physics engine.
---

# Physics baked for games

Enable: `toolsets {"enable":["vfx"]}` (plus `modeling` for subdividing cloth).

## 1. Set up
- Falling or colliding props:
  - `rigid_body` with `{"objects":["CrateA","CrateB"],"mass":2,"bounce":0.2,"frames":[1,60]}` for the active bodies.
  - The ground: `rigid_body` with `type: "passive"`, `shape: "mesh"`.
- Destruction: break a mesh into pieces, make them active rigid bodies, then join neighbours with `rigid_connect` `{"type":"fixed","break_threshold":5}`.
- Cloth:
  - Subdivide first with `mesh_edit` `subdivide`, about 10 cuts for a 2 m flag.
  - Then `cloth` with `{"object":"Flag","preset":"silk","pin_top":0.1,"pin_axis":"y"}`.
  - Add `collision` on obstacles, and `force_field` `wind` for motion.
- Soft body: `soft_body` with `goal` 0.3-0.7 for wobble that returns to shape.
- Ocean: `ocean` with `{"object":"Sea","resolution":8,"choppiness":1.2,"frames":[1,120]}`.

## 2. Bake and check
- `bake_physics` with `{"frames":[1,60]}`. Read `at_last_frame`: bodies came to rest (z near ground), cloth draped (`z_range` lower), particles alive.

## 3. Convert for engines
- `sim_to_keys` with `{"objects":["CrateA","CrateB","Flag"],"frames":[1,60],"step":2}`.
  - Rigid bodies become location and rotation keys.
  - Cloth, soft body and ocean become one shape key per sample, which are glTF morph targets.
  - Keep frames × vertices under 2 million. Raise `step` (2-4) for long shots, since engines interpolate.
- `export_model` with `{"output":"models/collapse.glb","objects":[...],"budget":"web"}`.

## Limits
- Fluids (smoke, fire, liquid) need the Blender app. Inside the bpy Python module Mantaflow aborts, so `fluid` refuses there. For games, render fluids to sprite sheets (`render_sprites`) or flipbooks rather than meshes.
- Morph-target cloth costs memory per frame. For long loops prefer a short cycle (24-48 frames) and play it on repeat.
