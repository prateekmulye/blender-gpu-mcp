---
name: characters-and-consistency
description: Use when designing, blocking out, sculpting, rigging or posing a character for a film or game, and when making character turnaround and expression sheets that keep a character identical across every shot and every AI video generation. Covers proportions, silhouette, naming, turnarounds, shape-key expressions and rigs. For a game-ready sculpt to engine pipeline load sculpt-to-game-character as well.
when_to_use: Character, hero, creature, mascot, protagonist, turnaround, model sheet, reference sheet, consistent character, same face every shot, expressions, rig, pose.
---

# Characters and consistency

Enable: `toolsets {"enable":["modeling","sculpt","animation","render"]}`.

## Design first

- **Silhouette test.** The character must be recognisable as a black shape. Give it one big shape idea (a conical hat, a huge coat, long ears). Check with a `workbench` render.
- **Proportions.** Realistic adults are 7-8 heads tall; heroic 8-9; cartoon 3-5; chibi 2-3. A 1.75 m adult has a head about 0.23 m.
- **Shape language.** Circles read friendly, squares sturdy, triangles dangerous. Mix one dominant with one accent.
- **Colour.** Two or three main colours, one of them unique to this character in the whole film.

## Blockout at real size

`add_primitive` `size` is the full bounding size (the diameter for spheres and cylinders); the final size is `size` × `scale`. A blockout that stands on the ground:

```json tool=batch
{"steps":[
 {"tool":"add_primitive","args":{"kind":"cylinder","name":"Keeper Body","size":1,"segments":48,"location":[0,0,0.75],"scale":[0.42,0.3,1.5]}},
 {"tool":"add_primitive","args":{"kind":"uv_sphere","name":"Keeper Head","size":0.24,"segments":48,"location":[0,0,1.62]}},
 {"tool":"shade","args":{"name":"Keeper Head","mode":"smooth"}},
 {"tool":"add_primitive","args":{"kind":"cone","name":"Keeper Hat","size":0.4,"segments":48,"location":[0,0,1.76],"scale":[1,1,0.3]}}]}
```

Then refine: `sculpt_prepare` + `sculpt_stroke` for organic forms (sculpt-to-game-character), `mesh_edit` for hard parts, `join_objects` when the parts are final.

## Refine a local feature

Use `sculpt_probe` on the base mesh to find a vertex close to the artist's world-space reference point. Confirm the returned anchor belongs to the intended eyelid, lip, or other surface in Blender. Nearby surfaces can be close enough for the wrong one to win the probe.

Checkpoint the asset. Divide each `seed_world_nm` coordinate by one billion to get `expected_seed_world` in meters. Pass that position and the probe's vertex index into `sculpt_micro_edit` with a small displacement and `dry_run: true`. Check the affected vertex count and measured displacement before applying the same edit. Re-probe after a change to topology or object placement. Compare before and after from the same reference camera, and ask the artist to review anatomy and likeness. This brush runs on CPU. Check the actual render device separately.

## Naming = continuity

Name every character, prop and location once and use it everywhere: object names, files, shot-list `assets`, and AI prompts. For example `char_keeper`, `prop_kite`, `loc_hill`. The 2nd-place Higgsfield film did exactly this so prompts could refer to each asset by role.

## Turnaround sheet (do this before the shot cameras exist)

Same lens, same light, transparent background, four angles. Render it after the lights exist (an unlit sheet comes out nearly black) and before `storyboard`, because `set_camera` moves the scene's current camera. Hide the set first with `set_props` `{"hide_render":true}` on each set object (and `collections/<name>` for scattered props) and add a soft front `area` key, then show the set again and hide the key afterwards:

- `set_camera` with `{"location":[0,-4.4,1.2],"target":[0,0,1.0],"lens_mm":60}` (a 1.8 m figure fits a 640x900 frame head to toe) then `render` with `{"output":"sheets/keeper_front.png","engine":"eevee","width":640,"height":900,"transparent":true}`.
- Repeat for three-quarter `[2.8,-2.8,1.2]`, side `[4.4,0,1.2]` and back `[0,4.4,1.2]`.
- Every `render` that passes `width`/`height` changes the scene's resolution, so set it back (or pass sizes on every render) before shots.
- These PNGs are the character's reference images for AI video tools (ai-video-handoff) and the model sheet for the team.

## Expressions and secondary shapes

`shape_key` with `{"object":"Keeper Head","name":"Smile","region":{"min":[-0.1,-0.2,1.55],"max":[0.1,0,1.6]},"offset":[0,0,0.01],"falloff":0.03}`, then `animate` the address it returns. Render an expression sheet the same way as the turnaround.

## Rig and pose

`armature_new` (bone list), `rig_bind` with `weights` `auto`, then `pose_keys`. See animation-acting for timing. For game characters, `bake_anim` before `export_model`.

## Check

- Turnaround: four PNGs, same scale, feet on the same line.
- `list_objects`: parts touch (no floating head or hat). The bottom of each part should sit on the top of the one below.
