---
name: game-level-design
description: Use when designing a playable game space - arena, platformer course, dungeon, town, racing track or puzzle room - from gray-box to an engine-ready GLB with colliders for three.js, Phaser or Bevy. Player metrics, landmarks, sightlines, cover, flow, modular grid pieces and export. Not for a single prop (game-prop), a 2D sprite (sprite-animation-2d) or a non-playable film set (environment-and-sets).
when_to_use: Level, map, arena, stage, course, dungeon, gray box, greybox, blockout, layout, playable space, game world, spawn points, cover, platforming.
---

# Game level design: gray-box to engine

Enable: `toolsets {"enable":["modeling","uv","render","advanced"]}`.

## Metrics first (third-person or first-person, 1 unit = 1 m)

| Thing | Size |
|---|---|
| Player capsule | 0.5 m wide, 1.8 m tall |
| Corridor | 2-3 m wide (one player), 4-6 m (two or a fight) |
| Door | 1.2 m wide, 2.2 m tall |
| Low cover (crouch) | 1.0-1.2 m |
| High cover (stand) | 2.0 m+ |
| Jumpable step / ledge | 0.5 m step, 0.9-1.2 m jump-up |
| Gap jump | 2-3 m |
| Ramp / stairs | 15-30 degrees; step 0.2 m rise, 0.3 m run |

Put a magenta "Player Scale" capsule in every gray-box so everyone sees scale.

## Design rules

- **Landmark.** One tall, unique, lit object visible from most places tells players where they are.
- **Flow.** Loops, not dead ends. Two or three routes between key points. The critical path is lit and wider.
- **Sightlines.** Long views reward, short views surprise. Break long lines with cover.
- **Pacing.** Alternate tension (combat, hazard) and release (safe space, view, reward).
- **Teach, test, twist.** Introduce a mechanic safely, test it, then combine it with something new.
- **Color code gray-box.** Floor neutral, walls lighter, cover orange, hazards red, spawns green, landmark emissive.

## Build on a grid

- Floors and walls from cubes with exact `scale` (cube `size` 1 = 1 m, final size = `size` × `scale`, `location` is the centre).
- A ramp: a box, then pull one top edge down so it becomes a wedge:
  `mesh_edit` with `{"object":"Ramp","steps":[{"op":"select","by":"region","min":[-3,2.9,1.4],"max":[3,3.1,1.6],"mode":"vert"},{"op":"transform","move":[0,0,-1.5]},{"op":"select","by":"all"},{"op":"merge","distance":0.001}]}` (region is world space). `mesh_info` should then show 5 faces and `watertight` true.
- Repeated pieces: one module and `modifier` `ARRAY`, or `add_modifier` `array`.
- Shared materials: make the material once with `set_material`, then `set_props` with `{"target":"objects/Cover 2","props":{"active_material":{"ref":"materials/Cover Orange"}}}` on the rest. Calling `set_material` again on the same material resets the values you leave out.
- Spawns, pickups and triggers: small named meshes (`Spawn A`) or empties via `run_op` `object.empty_add`. Engines read names and glTF extras.

## Review renders

- Top-down map: `set_camera` with `{"location":[0,0,60],"target":[0,0,0],"projection":"orthographic","ortho_scale":36}`, then `render` square. For a map to scale, with the front and side views in line, use `view_render` with `kind` plan.
- Player-eye views: `set_camera` at 1.6 m height from each spawn, `lens_mm` 24-28.
- Gray-box lighting that keeps colours readable: `light_rig` with `{"preset":"outdoor","target":"Floor","power":0.5}` and a gradient `world_sky` with `strength` 0.4.

## Export

`export_model` with `{"output":"levels/arena.glb","objects":["Floor","Platform","Ramp"],"budget":"web","collider":"trimesh"}`. Use `trimesh` for static level geometry and `convex` or `box` for movable props. Fix every `problems` entry in the reply. Keep the scale capsule and spawn markers out of the collision list.

## Check

- `mesh_info` on ramps and stairs: watertight, no zero-area faces.
- The top-down render shows loops and a landmark; the player-eye render from each spawn shows the landmark.
- Budget verdict passes for the target device.
