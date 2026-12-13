---
name: product-turntable
description: Light, frame and render a product, prop or character as a polished still or a seamless turntable video (MP4/WebM), with studio lights, sky or HDRI, depth of field and a compositor finish.
---

# Product shot and turntable

Enable: `toolsets {"enable":["render","animation"]}`.

1. **Look**
   - Physically plausible materials (`set_material`: roughness 0.2-0.6, metallic 0 or 1).
   - Avoid pure black or white base colours.
2. **Lights**
   - `light_rig` with `{"preset":"studio","target":"Product","kelvin":5200}`. Or use `three_point` for drama, or `rim` for silhouettes.
   - Raise `power` rather than adding lights.
3. **World**
   - `world_sky` with `{"kind":"gradient","top":[0.9,0.9,0.95],"bottom":[0.6,0.6,0.65],"strength":0.6}`.
   - For reflections use `kind: "hdri"` with an image in the workspace.
4. **Camera**
   - `set_camera` at about 3/4 view.
   - `camera_lens` with `{"lens_mm":85,"dof":{"focus_object":"Product","fstop":2.8}}`. Use 50-100 mm for products, so there's no wide-angle distortion.
5. **Turntable**
   - `turntable` with `{"target":"Product","frames":120,"turns":1}`. It's a seamless loop with linear keys.
6. **Settings**
   - `render_settings` with `{"fps":30,"frame_range":[1,120],"contrast":"medium_high","motion_blur":false}`.
7. **Finish**
   - `compositor` with `{"effects":[{"effect":"glare","type":"bloom","threshold":0.9,"strength":0.3},{"effect":"vignette","strength":0.4},{"effect":"sharpen","amount":0.2}]}`.
8. **Preview**
   - `render` one frame with `return_image: true`. Check framing, highlights and that the product isn't clipped.
9. **Video**
   - `render_animation` with `{"video":"renders/product.mp4","engine":"eevee","width":1080,"height":1080,"quality":"HIGH"}`.
   - Use Cycles with `samples` 64-256 for final quality on the Mac's GPU.
   - Use `.webm` for the web, or `.mov` (ProRes) for editing.

For compositing later, `render_passes` writes depth, normal, AO and cryptomatte to a multilayer EXR.
