---
name: vfx-shot
description: Put CG into live footage. Load the shot, track features, solve the camera, place and light CG on the solved scene, and composite the render over the plate with masks or green-screen keying.
---

# VFX shot: track, solve, composite

Enable: `toolsets {"enable":["tracking","render"]}`.

## 1. Footage
- Tracking reads image sequences. If you have a video, turn it into frames first: put it in an edit (`video` toolset, `strip_add` kind `movie`), then `render_animation` with `frames: "footage/shot_"`.
- `clip_load` with `{"path":"footage/shot_0001.png","name":"Shot"}`. It sets the scene's range and resolution.

## 2. Track
- `track_features` with `{"clip":"Shot","count":80,"min_correlation":0.8}`.
- Healthy result: most tracks run the whole range, and the `moved_px` values agree with the camera move.
- For low-texture footage, lower `min_correlation` to about 0.7 and raise `search_size` for fast motion.
- `clean_tracks` with `min_frames` about 40% of the shot length.

## 3. Solve
- `solve_camera` with `{"clip":"Shot","focal_mm":<lens>,"sensor_mm":<sensor>}`. Always pass the real lens and sensor if known.
- Aim for `solve_error_px` under 1 (under 2 is usable). Above that, track more, longer, and with more depth variety.
- The solve needs parallax. A pure pan (tripod) can't be solved this way.
- `setup_scene` (default) makes the camera follow the solve and adds a ground plane and light.

## 4. Place CG
- `track_to_empty` gives a moving anchor for a 2D feature. Parent or position CG on the solved ground.
- Match lighting with `light_rig` or a `world_sky` HDRI of the location. Match the lens with `camera_lens`.

## 5. Composite
- Render over the plate with `compositor` `{"effects":[{"effect":"over_clip","clip":"Shot"}]}`. This turns on transparent film.
- Hold things out with `mask` (circles, rects, polygons; `follow` a track), then add the `mask` effect.
- Green screen: `compositor` with `{"source":{"clip":"Shot"},"effects":[{"effect":"keying","color":[0.1,0.8,0.2]}]}`.
- Final: `render_animation` to `.mov` (ProRes) for grading, or `.mp4` for review.

## Check
- `track_info` shows `solved: true` and its error.
- Render a middle frame with `return_image`. The CG shouldn't slide against the plate.
