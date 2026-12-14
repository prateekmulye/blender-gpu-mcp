---
name: cinematography
description: Use whenever you place, aim, move or frame a camera for a film shot, previs, trailer or cinematic game scene. Shot sizes, lens choice by feel, composition (thirds, headroom, lead room), the 180-degree rule, camera moves (push, crane, orbit, dolly zoom, handheld) and depth of field, each mapped to exact blender-gpu-mcp calls. Not for sprite or turntable cameras (render_sprites and turntable handle those).
when_to_use: Shot, camera, angle, lens, framing, composition, close-up, wide shot, dolly, crane, orbit, push in, depth of field, coverage, cinematic.
---

# Cinematography with blender-gpu-mcp

Enable: `toolsets {"enable":["video","render","animation","advanced"]}`.

## Deeper references

- [shot-vocabulary.md](shot-vocabulary.md): every shot size, angle, move, lens and coverage pattern with its build recipe, including large-format and IMAX-ratio framing.
- [dp-methods.md](dp-methods.md): published working methods of cinematographers (large-format intimacy, the lean motivated camera, natural light and long takes, source-motivated epic light, animated-feature layout), each as Blender recipes with sources. Imitate the method, never the person, and keep names out of AI prompts.

## Frame math (use it, don't guess)

Visible frame height at the subject = distance × sensor height ÷ focal length. With the default 36 mm sensor, the sensor height is 36 ÷ aspect: **15 mm at 2.4:1**, 20.25 mm at 16:9.

| Size | Frames | 2.4:1 example |
|---|---|---|
| EWS / WS | whole place or whole body with room | 24 mm at 20-30 m, 35 mm at 6-8 m |
| MS | waist up, about 1 m tall | 50 mm at 3.3 m |
| MCU | chest up, about 0.6 m | 85 mm at 3.4 m |
| CU | head and shoulders, about 0.45 m | 85 mm at 2.5 m |
| ECU | eyes, about 0.15 m | 100 mm at 1 m |

## Lens by feel

- 14-24 mm: space, scale, unease up close. Establishing shots and action.
- 35 mm: the "human" wide. Walk-and-talk, ensemble.
- 50 mm: neutral, honest.
- 85-135 mm: intimacy, compressed background, faces. Use for emotional beats.
- Long lens plus small f-stop = subject isolation. Wide lens plus deep focus = the world matters.

## Place and aim

- One shot: `set_camera` with `{"location":[3.3,-4,1.5],"target":[0,0,1.4],"lens_mm":50}`. It moves the scene's current camera, so after `storyboard` use the shot cameras instead (below).
- A sequence: `storyboard` makes one camera per shot named `<shot name> cam`, binds markers so the scene cuts between them, and builds an animatic scene. It copies the scene's resolution and fps into the animatic, so set them first with `set_props` with `{"target":"scene/render","props":{"resolution_x":1920,"resolution_y":800,"fps":24}}`. Use even sizes: H.264 refuses odd ones.
- Keep a camera aimed while it moves: `constraint` with `{"object":"S02 Keeper cam","type":"TRACK_TO","props":{"target":{"ref":"objects/Keeper Head"},"track_axis":"TRACK_NEGATIVE_Z","up_axis":"UP_Y"}}`.

## Composition

- Track To centres the subject. Put it on a third with lens shift: `camera_lens` with `{"camera":"S02 Keeper cam","shift":[0.15,0]}`. Positive x moves the subject left, positive y moves it down. Shift is measured in frame WIDTHS on both axes, so a third is about 0.17 across but only about 0.07 vertically at 2.4:1 (0.11 at 16:9). A vertical shift past about 0.2 at 2.4:1 pushes the subject out of frame.
- Lead room: a character looking right sits on the left third. Headroom: eyes on the top third line.
- Horizon on a third, never centred. `shift` y +0.05 to +0.07 at 2.4:1 (+0.08 to +0.11 at 16:9) lowers it for sky-heavy, lonely frames.
- Depth: foreground, subject, background layers. Haze (lighting-and-color) separates them.
- Low angle = power or wonder. High angle = vulnerability. Dutch = unease: roll the camera with `set_props` with `{"target":"objects/S05 Vertigo cam","props":{"rotation_euler":[1.4,0.15,0]}}` (radians, on a camera without Track To).

## Coverage and continuity

- 180-degree rule: keep every camera of a scene on one side of the line between two characters.
- 30-degree rule: consecutive shots of the same subject differ by 30 degrees or more, or by a clear size change.
- Match eyelines and screen direction across cuts. Same lens family per scene.

## Moves

Key the camera's location over its shot's frames (from `storyboard`'s reply). Track To keeps the aim.

- Push in / pull out: `animate` with `{"target":"objects/S03 Eyes cam","prop":"location","keys":[[121,[1.7,-3.35,1.7]],[168,[1.57,-3.08,1.69]]],"easing":"EASE_IN_OUT"}`. Slow pushes (5-10% of the distance over a shot) read as emotion. Fast ones read as shock.
- Crane: animate z up while the target stays. Reveals scale.
- Truck: animate sideways, parallel to the subject. Shows parallax against the background.
- Orbit: `turntable` with `{"target":"Hero","frames":96,"turns":0.25}` makes a quarter orbit.
- Dolly zoom: push in while animating the focal length out. `animate` with `{"target":"cameras/S05 Vertigo cam","prop":"lens","keys":[[1,24],[48,70]]}`, plus a location animate that keeps the subject the same size.
- Handheld: add small noise. `animate` with `{"target":"objects/S05 Vertigo cam","prop":"rotation_euler","keys":[[1,[1.4,0,0]],[7,[1.405,0.004,0.003]],[13,[1.398,-0.003,0]]],"interpolation":"SINE"}`. Values are radians: 0.003-0.015 is a nervous hand-held, more is a shaky cam. It fights Track To, so remove that constraint first.
- Ease in and out on almost everything. Linear moves look robotic, except orbits and mechanical moves.

## Depth of field

`camera_lens` with `{"camera":"S03 Eyes cam","dof":{"focus_object":"Keeper Head","fstop":1.8}}`. f/1.4-2.8 for faces, f/5.6-11 for landscapes. Pull focus by animating `cameras/<cam>/dof` `focus_distance`.

## Check

Render the first and last frame of each shot small (`render` with `return_image: true`, `preview_size` 384) and look for: subject on a third, no tangents at frame edges, no cut-off feet or hands at joints, readable silhouette, horizon level.
