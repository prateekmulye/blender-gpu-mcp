---
name: animation-acting
description: Use when animating anything that should feel alive - characters, creatures, props, vehicles or cameras - for film or games. Timing and spacing, easing, anticipation and overshoot, arcs, holds, cycles and layered actions, mapped to animate, pose_keys, shape_key, nla_strip and bake_anim settings. Not for physics simulations (film-vfx, physics-for-games) or camera framing (cinematography).
when_to_use: Animate, animation, keyframe, walk cycle, run, jump, bounce, gesture, acting, performance, timing, easing, snappy, floaty, robotic, loop.
---

# Animation and acting

Enable: `toolsets {"enable":["animation","advanced"]}`.

## Timing at 24 fps

| Action | Frames |
|---|---|
| Blink | 4-6 |
| Head turn | 8-14 |
| Quick gesture | 6-10 |
| Normal walk step | 12 (a full cycle 24) |
| Run step | 6-8 |
| Jump: anticipation, air, landing | 6, 12-20, 4 + 8 settle |
| A beat of thought (hold) | 12-36 |

Fewer frames = snappier and lighter. More frames = heavier and slower.

To change the timing of motion that is already keyed, use `edit_keys` (move, stretch, copy, delete) instead of keying it again: `{"targets":["Hero"],"do":"stretch","factor":1.5}`.

## Principles mapped to settings

- **Ease in and out** on almost every move: `easing` `EASE_IN_OUT` (`interpolation` `BEZIER`, the default).
- **Anticipation** before a big move: a small key in the opposite direction 4-8 frames earlier.
- **Overshoot and settle**: `interpolation` `BACK` on the arrival, or an extra key past the target and one back.
- **Bounce and impact**: `interpolation` `BOUNCE` for objects landing; `ELASTIC` for springy cartoon motion.
- **Mechanical motion**: `LINEAR` (conveyor, orbit) or `CONSTANT` (stepped, stop-motion feel, flicker).
- **Arcs**: living things move on curves. Key the middle position off the straight line between start and end.
- **Holds**: a still character still breathes. Keep a tiny scale or rotation change during holds.
- **Offset**: parts start and stop at different times (hips lead, head follows 2-4 frames later).

## Objects and properties

`animate` keys any setting. Example, a hop with anticipation and overshoot:

`animate` with `{"target":"objects/Ball","prop":"location","index":2,"keys":[[1,0.5],[6,0.4],[18,2.2],[30,0.5],[33,0.62],[36,0.5]],"easing":"EASE_IN_OUT"}`

- Lights, materials and shape keys animate the same way: `{"target":"lights/Lantern","prop":"energy",...}`, `{"target":"shape_keys/Key/key_blocks/Smile","prop":"value",...}`.
- Loops: `cycle` `true` makes curves repeat forever (idle, walk, flicker).

## Characters

- `pose_keys` with `{"armature":"Rig","action":"Wave","keys":[{"frame":1,"bones":{"UpperArm.R":{"rotation_deg":[0,0,-10]}}},{"frame":10,"bones":{"UpperArm.R":{"rotation_deg":[0,0,-120]}}}],"easing":"EASE_IN_OUT"}`.
- Block in key poses first (stepped, `CONSTANT`), check the timing in the animatic, then switch to `BEZIER` and add breakdowns.
- Layer actions with `nla_strip` (walk on one track, wave on another). For engines, `bake_anim` then `export_model` with `animations` `true`; each action becomes a glTF clip.
- Faces: shape keys for blink, smile, brow (characters-and-consistency).

## Check

- `anim_info` lists actions, frame ranges and channels.
- Render the shot at low size as video (`render_animation` with `engine` `workbench`) and watch it at real speed. Judge weight and timing, not single frames.
