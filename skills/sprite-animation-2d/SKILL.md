---
name: sprite-animation-2d
description: Draw and animate 2D characters or effects frame by frame with Grease Pencil and export a transparent sprite atlas with Phaser JSON and a Bevy grid, or render 3D models to 4/8-direction sprites.
---

# 2D sprite animation

Enable: `toolsets {"enable":["grease_pencil"]}`.

## 1. Drawing setup
- `gp_new` with `{"name":"Hero2D","plane":"front"}`. It draws on X/Z, which the sprite camera sees, and stays unlit so colours stay exact.
- `gp_material` makes inks and fills: `{"object":"Hero2D","material":"Skin","fill":true,"fill_color":[1,0.8,0.6,1]}`.
- `gp_layer` separates Lines, Colour and FX. Order them with `order`.

## 2. Draw frames
- `gp_draw` takes up to 256 strokes per call: lines with `points`, `rect`, `ellipse`, `polygon` or `arc` with `center`/`size`. Add `radii` for tapered ink. Use `fill: true` with a fill material.
- Draw key poses on frames 1, 5, 9... with `frame`. `gp_frames` copies a frame (`action: "copy"`, `to`) to make in-betweens, which you then adjust.
- Keep a consistent scale. About 1 m of drawing is a 64-128 px sprite at the default framing.
- `gp_modifier` adds motion polish: noise (boil), offset, tint, smooth, outline.

## 3. Export the atlas
- `render_sprites` with `{"objects":["Hero2D"],"output":"sprites/hero.png","directions":1,"elevation_deg":0,"frame_start":1,"frame_end":12,"frame_size":128,"look":"standard","budget":"phone"}`.
- The output is a transparent PNG atlas, Phaser atlas JSON with animation names, and an asset manifest whose grid Bevy's TextureAtlasLayout reads.

## 3D to sprites (isometric or top-down games)
- Model and animate in 3D (see game-prop and sculpt-to-game-character).
- Then call `render_sprites` with `directions: 8` and `elevation_deg: 30`, plus `animation: "walk"` and that action's frame range. You get one row per direction, with animation keys like `walk_ne` and `walk_s`.

## Check
- Look at the atlas with `render`, or read the JSON frame count.
- Phaser: `this.load.atlas(key, png, json)`, then `anims.create` from the generated names.
