---
name: lighting-and-color
description: Use when lighting a shot or scene for mood (golden hour, night, noir, horror, sci-fi, overcast, interior practicals), adding atmosphere and haze, and grading the image (contrast look, exposure, bloom, colour balance, vignette). Maps each mood to exact world_sky, add_light, light_rig, node_graph, render_settings and compositor calls. Not for product studio lighting alone (product-turntable covers that).
when_to_use: Light, lighting, mood, atmosphere, fog, haze, god rays, sunset, golden hour, night, moonlight, neon, grade, color grade, look, bloom, too dark, too bright, washed out, flat.
---

# Lighting and colour

Enable: `toolsets {"enable":["render","advanced"]}`.

## Principles

- **Motivate every light.** Sun, sky, window, lamp, fire. The audience feels unmotivated light as fake.
- **Contrast makes mood.** Key-to-fill ratio 2:1 is friendly, 8:1 is drama. Most mood comes from what you leave dark.
- **Backlight separates.** A rim or backlight (sun behind the subject) carves the silhouette from the background.
- **Warm against cool.** Warm key, cool fill (or the reverse) gives depth for free.
- **Atmosphere sells scale.** Haze makes far things lighter and less saturated, so distance reads.

## Building blocks

- Sky: `world_sky` with `{"kind":"sky","sun_elevation_deg":4,"rotation_deg":180,"dust":3,"strength":0.05}`. Sky strength is in physical units: 0.03-0.1 for sunsets, 0.15 (default) for day. Too high washes everything out.
- Gradient or flat world for stylised looks: `world_sky` with `{"kind":"gradient","top":[0.05,0.07,0.15],"bottom":[0.2,0.15,0.2],"strength":0.5}`.
- HDRI: put the `.hdr`/`.exr` in the workspace, then `world_sky` with `{"kind":"hdri","image":"hdri/field.exr","rotation_deg":90}`.
- Sun lamp: `add_light` with `{"kind":"sun","name":"Sun","energy":5,"color":[1,0.55,0.28],"rotation_deg":[-82,0,-25]}`. A sun shines along its local -Z. Rotation x of -80 to -85 gives a low sun from +Y (behind a subject seen from -Y). Energy 3-6 for low sun, 2-4 at noon with sky.
- Fill: a large soft area light opposite the key, cool and weak. `add_light` with `{"kind":"area","name":"Sky Fill","energy":40,"color":[0.6,0.72,1],"location":[3,-6,3],"rotation_deg":[60,0,25]}`.
- Practicals: an emissive material on windows, screens and lamps. `set_material` with `{"name":"Window","base_color":[1,0.7,0.35,1],"emission_color":[1,0.62,0.28,1],"emission_strength":6}`.
- Quick rigs around one subject: `light_rig` with `{"preset":"three_point","target":"Hero","kelvin":3200,"power":0.8}` (also `rim`, `studio`, `outdoor`).

## Haze and fog

Use a fog box, not a world volume: a world volume renders black in EEVEE.

1. `add_primitive` with `{"kind":"cube","name":"Fog","size":1,"location":[0,30,12],"scale":[160,160,40]}` so it surrounds camera and set.
2. `node_graph` with `{"tree":"materials/Fog","create":true,"clear":true,"nodes":[{"name":"Volume","type":"ShaderNodeVolumePrincipled","inputs":{"Density":0.005,"Color":[1,0.85,0.7,1]}},{"name":"Out","type":"ShaderNodeOutputMaterial"}],"links":[{"from":["Volume","Volume"],"to":["Out","Volume"]}]}`
3. `set_props` with `{"target":"objects/Fog","props":{"active_material":{"ref":"materials/Fog"}}}`.

Density 0.002-0.006 for distance haze over a 100 m set, 0.02-0.05 for a smoky room. Tint it with the key light colour. God rays: a strong sun plus haze plus something to cast shadow shapes (trees, window bars).

## Mood recipes

| Mood | Sky / world | Key | Fill and accents | Grade |
|---|---|---|---|---|
| Golden hour | sky, sun 2-8 deg, dust 2-3, strength 0.05 | sun 5, [1,0.55,0.28], behind subject | cool area fill 40 | contrast medium_high, bloom 0.25, warm gain |
| Blue hour | sky, sun -4 to 0 deg, strength 0.08 | none or weak moon | warm practicals 5-10 | contrast medium_low, cool lift |
| Night, moonlight | gradient top [0.01,0.015,0.04] | sun 0.3-0.8, [0.6,0.7,1] | warm practicals, rim | exposure -0.5, contrast high |
| Noir | color [0,0,0] | spot through bars (one hard source) | none | contrast very_high, hue_sat saturation 0 |
| Horror | gradient dark green-grey | low under-light or hard top light | heavy haze 0.02 | saturation 0.6, vignette 0.4 |
| Sci-fi / neon | color dark blue | two coloured area lights (cyan, magenta) from the sides | emissive strips | bloom 0.5, streaks |
| Overcast drama | sky, sun 25 deg, strength 0.05 | weak sun 1 | large soft area | contrast medium_low, desaturate 0.85 |

## Grade

- Look and exposure: `render_settings` with `{"contrast":"medium_high","exposure":0}`. AgX is the default view. Use `standard` only for flat 2D colours.
- Compositor chain (applies to every render after it): `compositor` with `{"effects":[{"effect":"glare","type":"bloom","threshold":0.8,"strength":0.25},{"effect":"color_balance","lift":[0.98,1.0,1.05],"gain":[1.06,1.0,0.92]},{"effect":"vignette","strength":0.25,"size":1.4,"softness":1}]}`.
- Vignette: keep `strength` at 0.3 or less with `size` 1.2-1.5 and `softness` 1. A small hard vignette shows as a visible circle.
- `compositor` with `{"effects":[]}` turns the chain off (do this before sprite or asset renders).

## Check

Render small with `return_image` and judge: Is there one clear brightest area where the eye should go? Is the subject separated from the background? Are blacks rich but not crushed? Does far stuff get lighter? If everything is the same brightness, cut the fill and the sky strength first.
