---
name: character-motion
description: Use when a character has to walk, run, move from motion capture, or talk - BVH or FBX import, moving animation between rigs, walk and run cycles, walks along a path, eye contact and glances, sliding feet, looping clips, facial expressions, blinks and lip sync to a voice recording. Not for hand-keyed acting (animation-acting) or building a character's look (characters-and-consistency).
when_to_use: Mocap, motion capture, BVH, FBX, Mixamo, retarget, walk cycle, run cycle, locomotion, foot sliding, foot lock, look at, eye line, gaze, loop, crowd clip, face, expression, blink, lip sync, talking, dialogue, visemes.
---

# Character motion and faces

Enable: `toolsets {"enable":["motion","animation"]}`.

## Pick a route

| You have | Do |
|---|---|
| Nothing yet | `biped_new`, then `gait_cycle` and `clip_use` |
| A character that must go somewhere | `walk_path`, then `clip_use` |
| A body that moves but looks lifeless | `look_at` on top |
| A .bvh or .fbx in the workspace | `motion_import` with `onto` your rig |
| A clip on another rig | `clip_retarget` |
| A clip whose feet skate | `foot_lock` |
| A clip that must repeat | `clip_edit` with `loop` and `in_place` |
| A voice recording | `lip_sync`, then blinks and expressions with `face_keys` |

## A character that walks and talks

1. `biped_new` with `{"name":"Ann","height":1.7}` makes the rig `Ann`, `AnnBody` and `AnnHead`. It faces -Y.
2. `gait_cycle` with `{"armature":"Ann","style":"walk","name":"Walk"}`. Leave speed and stride out unless the shot needs them.
3. `clip_use` with `{"armature":"Ann","clip":"Walk","start":1,"repeat":4}`. The rig moves forward by itself at the matching speed. The reply says where it ends.
4. Next clip: `clip_use` with `{"armature":"Ann","clip":"Run","start":97,"repeat":3,"blend_in":6}`. Start it where the last one ended.
5. `lip_sync` with `{"object":"AnnHead","audio":"audio/line1.wav","start":24}`.
6. `face_keys` with `{"object":"AnnHead","keys":[{"frame":1,"expression":"neutral"},{"frame":20,"expression":"happy","amount":0.6}],"blinks":{"start":1,"end":240}}`.

## Going somewhere, and looking alive

1. `walk_path` with `{"armature":"Ann","points":[[0,-3],[2,-5]],"name":"ToDoor"}`. It starts standing where the rig is now, turns through the corner and stops at the last point. Do not move the rig between this and the next step.
2. `clip_use` with `{"armature":"Ann","clip":"ToDoor","start":1}`.
3. `look_at` last, with `{"armature":"Ann","start":1,"end":150,"targets":[{"object":"Door"},{"frame":70,"at":[1,-9,1.6]},{"frame":110,"ahead":true}]}`. The eyes jump, the head follows, blinks come at a human rate. Change targets every one to three seconds; a held stare looks odd.

- People look at a thing before they walk to it: put the first target before the first step.
- If `let_go_at` is in the reply, the character passed that target and stopped looking.
- With a voice or expressions on the same face, pass `"face_motion":false`.
- Loads and wind: `gait_cycle` with `{"armature":"Ann","style":"walk","name":"Pack","carry":{"kg":12,"where":"back"},"push":{"forward":-0.05}}`.
- Not covered: stairs, slopes, stumbling, sitting, picking things up. Use motion capture for those.
- Plain walks look most natural at 1.0 to 1.5 m/s. In brisk walks (1.8 m/s) the foot lands harder than people's do.

## Motion capture

- `motion_import` with `{"path":"mocap/walk.bvh","onto":"Ann","name":"AnnWalkMocap"}`. Units and the up axis are worked out from the skeleton. The reply says which it chose: check it.
- If a body part is not recognised, look with `rig_map`, then correct only that part: `rig_map` with `{"armature":"Hero","map":{"upper_leg.L":"Thigh_Lft"}}`.
- If the arms come out twisted, the source does not rest in a T or A pose. Find a frame where it stands in one and pass `reference_frame` to `clip_retarget`.
- To make a repeating walk: `clip_edit` with `{"armature":"Ann","clip":"AnnWalkMocap","loop":"auto","in_place":true,"name":"AnnWalkLoop"}`. A `mismatch_cm` above about 5 means the take has no clean cycle; trim to a steadier part.

## What the numbers mean

| Reply | Good | If not |
|---|---|---|
| `slide_cm` | under 0.5 | run `foot_lock`, or pass `contacts` by hand |
| `out_of_reach_cm` | 0 | the stride is too long for this leg: slow down or shorten it |
| `arm_direction_error_deg` | under 1 | check `rig_map` on both rigs |
| `seam_deg` (from `motion_info`) | under 0.1 | loop it again with a longer `blend` |

Stairs and slopes: pass `"flat_ground":false` to `foot_lock`, or it levels every footstep to the floor.

## Groups

One clip plays on any rig with the same skeleton at any size. Give each a different `phase` (0 to 1) and a slightly different `speed`, so nobody steps in unison: `clip_use` with `{"armature":"Bob","clip":"Walk","until":240,"phase":0.35,"speed":1.05}`.

## Faces

- `biped_new` heads are ready. For another mesh, `face_setup` finds ARKit, VRM and Oculus shape keys by name. For a mesh without any, give landmarks in world space and check the result with a close render: `face_setup` with `{"object":"Hero","landmarks":{"mouth":[0,-0.11,1.52],"mouth_width":0.05,"eye_left":[0.032,-0.1,1.6],"eye_right":[-0.032,-0.1,1.6],"chin":[0,-0.1,1.47]}}`. Lips only part where the mesh has a mouth opening.
- Lip sync hears vowel shapes, hiss and closed lips, not words. Use one clean voice with no music. It cannot tell M from a short pause, and can mix up "uh" with its neighbours.
- For close-ups, give exact timing instead: `lip_sync` with `{"object":"AnnHead","cues":[[0,"sil"],[0.2,"PP"],[0.3,"aa"],[0.55,"PP"],[0.65,"aa"],[0.9,"sil"]]}`.
- A rig with a jaw bone: `lip_sync` with `{"armature":"Hero","jaw_bone":"jaw","audio":"audio/line1.wav"}`. If the mouth closes instead, make `jaw_open_deg` negative.

## Check

- Render the shot small and watch it (`render_animation` with `engine` `workbench`). Look at the feet, knees and elbows first.
- For a game engine: `bake_anim`, then `export_model` with `animations` `true`.
