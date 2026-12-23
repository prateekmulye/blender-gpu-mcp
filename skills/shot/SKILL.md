---
name: shot
description: Make one polished cinematic shot fully in Blender (CG route) - set, subject, camera, move, light, atmosphere, grade, effects - render a look frame for approval, then the final frames or video.
argument-hint: "[shot description, e.g. 'low-angle crane up on a lighthouse in a storm, 5 s']"
disable-model-invocation: true
---

# /bevel:shot

Shot: $ARGUMENTS

Load cinematography, lighting-and-color and, as needed, environment-and-sets, animation-acting and film-vfx.

1. Write the shot as one line of the shot-list format (size, angle, lens, length, move, light, mood). Show it to the user only if the request is ambiguous.
2. Build the set and subject at real scale. Light for the mood. Add haze for depth.
3. Camera: `set_camera` (one shot, no storyboard needed), `camera_lens` with lens, `shift` for thirds and `dof`. Key the move with `animate` and keep the aim with `constraint` `TRACK_TO` (needs an aim object).
4. Look frame: `render` the middle frame at half size with `return_image`. Critique it against cinematography's and lighting-and-color's checks and fix the two biggest problems. Show it to the user.
5. Final: `render_settings` with `motion_blur` for moving shots, then `render_animation` with `{"video":"shots/<name>.mp4","engine":"eevee","samples":64,"width":1920,"height":800}`, or Cycles on the GPU for volumes and glass. Long Cycles renders: tell the user the estimate from one test frame first.
6. `save_blend` to `shots/<name>.blend`.
