---
name: vfx-shot
description: Put CG into live footage. Load the shot, cut out people and things by themselves, track features, solve the camera, follow a moving object, place and light CG on the solved scene, and composite the render over the plate with masks or green-screen keying.
---

# VFX shot: cut out, track, solve, composite

Enable: `toolsets {"enable":["tracking","render"]}`.

## 1. Footage
- Tracking reads image sequences. If you have a video, turn it into frames first: put it in an edit (`video` toolset, `strip_add` kind `movie`), then `render_animation` with `frames: "footage/shot_"`.
- `clip_load` with `{"path":"footage/shot_0001.png","name":"Shot"}`. It sets the scene's range and resolution.

## 2. Cut out what moves
Do this first when anything moves in the shot. The cut-out makes the tracking better too.
- `cutout` with `{"name":"hero","clip":"Shot","points":[[0.4,0.5]]}`. A point is [across, up], 0 to 1 from the bottom left. A box works, and so do words: `"words":"red car"`. Use `"edges":"fine"` for hair, fur or motion blur.
- The model runs in `scripts/localcut.py`, on the user's machine, free. If the reply gives a `command`, that is what has to run. If a helper is already watching, nothing more is needed.
- `cutout_load` with `{"name":"hero"}`. If it says `working`, call it again.
- Look at `picture` and at every frame in `look_at`. To repair one: `cutout` with `{"name":"hero","fix":true,"frame":31,"points":[[0.52,0.4]],"avoid":[[0.7,0.4]]}`, run the helper, load again.
- For an outline an artist can edit: `cutout_load` with `{"name":"hero","outline":"Hero roto","key_every":4}`.

## 3. Track
- Something moves in the shot: `track_features` with `{"clip":"Shot","count":100,"outside":"hero","refill":true}`, so it cannot spoil the camera solve.
- `track_features` with `{"clip":"Shot","count":80,"min_correlation":0.8}`.
- Healthy result: most tracks run the whole range, and the `moved_px` values agree with the camera move.
- For low-texture footage, lower `min_correlation` to about 0.7 and raise `search_size` for fast motion.
- `clean_tracks` with `min_frames` about 40% of the shot length.

## 4. Solve the camera
- `solve_camera` with `{"clip":"Shot","focal_mm":<lens>,"sensor_mm":<sensor>,"max_track_error_px":2}`. Always pass the real lens and sensor if known.
- `solve_error_px` has to be under 1. Above that the answer has a `warning`: track more (`count` 150, `refill` true), longer, and with more depth variety.
- `max_track_error_px` switches off tracks that miss, worst first. Look at `kept_tracks`: under about 30, track more before you trust it.
- Bare floors, blank walls and shiny things give the tracker nothing to hold. Say so instead of placing CG on a bad solve.
- The solve needs parallax. A pure pan (tripod) can't be solved this way.
- `setup_scene` (default) makes the camera follow the solve and adds a ground plane and light.

## 5. Follow a moving object
For CG that sticks to something that moves: a label on a box, a screen on a phone, a helmet.
- The object must be rigid. A walking person is not; a head or a held prop is.
- `track_features` with `{"clip":"Shot","object":"Box","count":60,"inside":"box","refill":true,"pattern_size":15,"search_size":51}`. Without a cut-out use `region`, but keep it well inside the object: background points in it can win.
- Place the CG where it belongs on the first frame, then `solve_object` with `{"clip":"Shot","object":"Box","focal_mm":35,"sensor_mm":36,"distance_m":4,"attach":["Label"]}`. Leave the lens out when `solve_camera` already ran.
- One camera cannot tell a small near thing from a large far one. Give `distance_m`, or `size` with two tracks and the real distance between them.
- After `solve_camera`, meters are the units of that solve. Set its real scale first (`run_op` `clip.set_scale` with two tracks selected).
- `fit_px` under 0.5 is good. Read `warnings`: they say when the turning cannot be trusted.

## 6. Place CG
- `track_to_empty` gives a moving anchor for a 2D feature. Parent or position CG on the solved ground.
- Match lighting with `light_rig` or a `world_sky` HDRI of the location. Match the lens with `camera_lens`.

## 7. Composite
- Render over the plate with `compositor` `{"effects":[{"effect":"over_clip","clip":"Shot"}]}`. This turns on transparent film.
- CG behind the subject: `compositor` with `{"effects":[{"effect":"over_clip","clip":"Shot"},{"effect":"in_front","cutout":"hero"}]}`.
- Only the subject, on nothing: `compositor` with `{"source":{"clip":"Shot"},"effects":[{"effect":"cutout","cutout":"hero"}]}`.
- Hold things out with `mask` (circles, rects, polygons; `follow` a track), then add the `mask` effect.
- Green screen: `compositor` with `{"source":{"clip":"Shot"},"effects":[{"effect":"keying","color":[0.1,0.8,0.2]}]}`.
- Final: `render_animation` to `.mov` (ProRes) for grading, or `.mp4` for review.

## Check
- `track_info` shows `solved: true` and its error.
- Render a middle frame with `return_image`. The CG shouldn't slide against the plate.
