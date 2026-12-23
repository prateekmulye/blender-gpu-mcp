---
name: previs
description: Build a previs from shotlist.json - set blockout, character blockouts and turnarounds, one camera per shot with real lenses, moves, composition shifts and depth of field - and render an animatic MP4 plus a contact sheet of first frames.
argument-hint: "[path to shotlist.json, default shotlist.json]"
disable-model-invocation: true
---

# /bevel:previs

Shot list: $ARGUMENTS (default `shotlist.json` in the workspace)

Load cinematography and environment-and-sets. Delegate the Blender work to the **cinematographer** agent if the list has more than about 8 shots.

1. `toolsets` with `{"enable":["modeling","sculpt","animation","render","video","advanced"]}`. Read the shot list.
2. Set: block out every location the shots see, at real scale (environment-and-sets). Characters: blockouts (characters-and-consistency).
3. Basic light so frames read (lighting-and-color, golden hour or the mood named in the list). Then the turnaround sheets, lit and before any shot camera exists (characters-and-consistency).
4. `set_props` with `{"target":"scene/render","props":{"resolution_x":1920,"resolution_y":800,"fps":24}}` (use the list's resolution and fps; even numbers).
5. `storyboard` with every shot's `name`, `length`, `location`, `target`, `lens_mm`, `caption`, plus `"animatic":"Animatic"`.
6. For each shot from the reply: `constraint` `TRACK_TO` on the shot camera aimed at its `aim` object; `animate` the camera location over the shot's frames for `move`; `camera_lens` with `shift` and `dof` where the list asks.
7. First-frame review: for each shot, set the scene camera and frame, `render` small with `return_image` (`preview_size` 384). Fix framing problems now. Ask the **shot-critic** agent to review the set of frames.
8. Animatic: `scene_use` with `{"name":"Animatic"}`, `render_animation` with `{"video":"previs/animatic.mp4","engine":"workbench","width":960,"height":400}` (the engine also applies to the shot scenes inside the animatic; hide fog or volume boxes first, Workbench draws them as solid walls), then `scene_use` back and `save_blend` to `previs/previs.blend`.
9. Report the animatic path, total runtime and any shots the critic flagged.
