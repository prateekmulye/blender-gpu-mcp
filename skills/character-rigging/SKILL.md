---
name: character-rigging
description: Use when a character needs controls to be posed by hand - a full control rig on a biped skeleton, IK and FK, hands that hold or follow something, editing motion capture or a made walk by hand, saved poses, animal rigs, drivers that link settings, and custom properties for rigs or game data. Not for making walks or lip sync (character-motion) or the acting itself (animation-acting).
when_to_use: Rig, control rig, Rigify, IK, FK, pole target, foot roll, fist, pose library, pose asset, mirror pose, driver, driven key, custom property, slider, glTF extras, edit mocap, bake to clip.
---

# Character rigging

Enable: `toolsets {"enable":["rigging","motion","animation"]}`.

## Pick a route

| You need | Do |
|---|---|
| Controls on a person's skeleton (your own, Mixamo, a `biped_new`) | `control_rig` |
| An animal, or Rigify itself | `rigify_rig` |
| A walk or motion capture take with something changed | `rig_transfer` to controls, `control_keys` with `on_top`, `rig_transfer` to clip |
| The same pose again, or its mirror image | `pose_library` |
| One thing that moves another (door, wheel, eyelid) | `driver` |
| A slider on a rig, or data for a game | `custom_props` |

## Rig and pose a character

1. `control_rig` with `{"armature":"Ann"}`. If a body part is unknown, fix it with `rig_map` first. The skeleton, skin and clips are not touched.
2. `rig_info` with `{"armature":"Ann"}` lists every control, where it is and its sliders.
3. Say where hands and feet go, in world meters: `control_keys` with `{"armature":"Ann","keys":[{"frame":1,"controls":{"body":{"move":[0,0,0]},"hand.R":{"at":[-0.3,-0.3,1.0]}}},{"frame":20,"controls":{"body":{"move":[0,0,-0.15]},"hand.R":{"object":"Handle"},"fingers.R":{"set":{"fist":0.8}}}}]}`.
4. Read the reply. `out_of_reach` means the arm or leg is too short: move `body` or `hips` closer. `stopped_by_joint_limits` means people cannot bend that far.

- `body` moves everything above the feet, and the feet stay planted. Use it to crouch, lean and shift weight. `root` moves the whole character.
- A hand told only where to go gets a natural elbow and wrist. Give `turn_deg` or key `elbow.R` when the shot needs something else.
- `foot.L` has `roll` (0 to 45 lifts the heel, more goes up on the toes, below 0 back on the heel) and `bank`.
- `fingers.L` has `fist`, `spread` and one slider for each finger. `look` aims both eyes.
- Joints such as `lower_arm.L` or `spine1` take `turn_deg`: x bends the joint closed, y twists, z leans.

## Hold on to something

A hand on a hip or a steering wheel must follow it. Place the hand first, then `rig_switch` with `{"armature":"Ann","control":"hand.L","space":"body","frame":24}`. Nothing jumps. Spaces are root, body, chest and head.

`rig_switch` with `{"armature":"Ann","limbs":["arm.L"],"to":"fk","frame":40}` changes how an arm is driven in the middle of a shot. Use IK while a hand or foot is planted, FK for swinging arms.

## Change a walk or a mocap take

1. `rig_transfer` with `{"armature":"Ann","to":"controls","clip":"Walk","name":"WalkEdit"}`. `largest_difference` should be under 1 mm. If `stopped_by_joint_limits` is there, the clip bends a joint too far. Keep the fix, or pass `"limits":false` for an exact copy.
2. `control_keys` with `{"armature":"Ann","on_top":true,"keys":[{"frame":1,"controls":{"head":{"turn_deg":[0,30,0]}}}]}`. One key changes the whole clip. Two or more keys fade between them. For a loop, end on the same values as you start.
3. `rig_transfer` with `{"armature":"Ann","to":"clip","name":"WalkLooking"}`, then `clip_use`. The clip plays on any rig with the same skeleton.

Without `on_top`, a key replaces one frame of a dense clip and shows as a pop.

Playing a clip with `clip_use` turns the controls off. `rig_switch` with `{"armature":"Ann","controls":true}` turns them on again.

## Poses

- `pose_library` with `{"action":"save","armature":"Ann","name":"Point","frame":20}`, then `{"action":"apply","armature":"Ann","name":"Point","mirror":true,"frame":60}`.
- For a hand shape, give `bones` when saving. For a hint of a pose, apply with `"amount":0.3`.
- A pose saved with controls on needs controls on to be applied. `export_to` and `import_from` carry poses to another file.

## Drivers

`driver` reads one or more things and maps the result through points. There are no formulas.

- A door that opens when someone comes near: `driver` with `{"target":"objects/Door","prop":"rotation_euler","index":2,"from":[{"distance":["Door","Guest"]}],"map":[[1,90],[4,0]],"between":"smooth"}`.
- A slider: `custom_props` with `{"target":"objects/Door","set":[{"name":"open","value":0.0,"min":0,"max":1}]}`, then `driver` with `{"target":"objects/Door","prop":"rotation_euler","index":2,"replace":true,"from":[{"target":"objects/Door","prop":"open"}],"map":[[0,0],[1,90]]}`, then key `open` with `animate`.
- Turns are in degrees, places in meters. Outside the points the end value holds.

## Check

- Render small and look at elbows, knees and wrists first. The controls do not render and are left out of `export_model`.
- For a game engine: `rig_transfer` to a clip, or `bake_anim`, then `export_model` with `animations` `true`. Custom properties on objects arrive as glTF extras.
- Not covered: tails, wings and four legs have no clips or joint limits here (Rigify gives them controls only). Shoulders have no limit, because their range depends on the direction.
