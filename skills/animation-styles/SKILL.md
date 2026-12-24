---
name: animation-styles
description: Use when a film or game should not look like default CG - a comic-book graphic look, a painterly look, anime-style limited animation or a stop-motion feel. Gives the published thinking behind each family (the 12 principles, Spider-Verse's twos and ink lines, Arcane's painted textures and 2D effects) and verified blender-gpu-mcp recipes - stepped keys on twos, Grease Pencil line art over 3D, no motion blur, colour misregistration in the compositor. Not for timing basics (animation-acting) or colour grading (lighting-and-color).
when_to_use: Style, stylized, NPR, non-photorealistic, comic book, graphic novel, Spider-Verse look, painterly, Arcane look, anime, limited animation, on twos, stepped, ink lines, outlines, toon, cel, halftone, stop motion.
---

# Animation styles

A style is a set of rules applied everywhere: timing, line, shading, effects and camera. Pick the rules in the brief (`production/look.md`), test them on one shot, then apply them to all. Sources are in [reference.md](reference.md). These are style **families**: never recreate a specific film's characters, logos or shots, and never name a studio or film in an AI prompt.

Enable: `toolsets {"enable":["animation","grease_pencil","render","advanced"]}`.

## The base layer: the 12 principles

Squash and stretch, anticipation, staging, straight ahead and pose to pose, follow through and overlapping action, slow in and slow out, arcs, secondary action, timing, exaggeration, solid drawing, appeal. Every style below keeps them; a stylised look with weak principles still looks wrong. animation-acting maps them to settings.

## Graphic comic-book look (the Spider-Verse family)

What the filmmakers have described: mostly on twos, also ones and threes; no motion blur, "nothing could be soft"; ink lines drawn as part of the character; printing artefacts such as colour misregistration used for depth; dots for light and lines for shadow; comic-style smears for a frame or two. And "never just do one trick": mix several.

Recipes (verified in Blender 5.3 through the MCP):

1. **On twos.** Key every second frame and step between keys:
   `animate` with `{"target":"objects/Hero","prop":"location","keys":[[1,[0,0,0.5]],[3,[0.3,0,0.5]],[5,[0.6,0,0.6]],[7,[0.9,0,0.5]]],"interpolation":"CONSTANT"}`
   Use `pose_keys` with `"interpolation":"CONSTANT"` for characters. Drop to ones for fast action and to threes for slow, heavy moments.
2. **No motion blur.** `render_settings` with `{"motion_blur":false}`.
3. **Ink lines over the 3D scene.** A Grease Pencil object with a Line Art modifier draws outlines from the geometry:
   `gp_new` with `{"name":"Ink"}`, then `gp_modifier` with `{"object":"Ink","kind":"line_art","radius":0.03}`. Use `"source"` to outline one object only. Freestyle produced no visible lines in our headless tests, so prefer Line Art.
4. **Misregistration (print offset) as defocus.** Shift one colour channel in a compositor group:
   ```json tool=node_graph
   {"tree":"node_groups/Misregister","create":"compositor","clear":true,"interface":[{"name":"Image","in_out":"OUTPUT","socket_type":"NodeSocketColor"}],"nodes":[{"name":"RL","type":"CompositorNodeRLayers"},{"name":"Sep","type":"CompositorNodeSeparateColor"},{"name":"Shift","type":"CompositorNodeTranslate","inputs":{"X":6,"Y":0}},{"name":"Comb","type":"CompositorNodeCombineColor"},{"name":"Out","type":"NodeGroupOutput"}],"links":[{"from":["RL","Image"],"to":["Sep","Image"]},{"from":["Sep","Red"],"to":["Shift","Image"]},{"from":["Shift","Image"],"to":["Comb","Red"]},{"from":["Sep","Green"],"to":["Comb","Green"]},{"from":["Sep","Blue"],"to":["Comb","Blue"]},{"from":["Sep","Alpha"],"to":["Comb","Alpha"]},{"from":["Comb","Image"],"to":["Out","Image"]}]}
   ```
   then `set_props` with `{"target":"scene","props":{"compositing_node_group":{"ref":"node_groups/Misregister"}}}`. This replaces the scene's compositor. If `compositor` effects are already on, read that group first with `describe` and add the separate, shift and combine nodes to that group before its output; a later `compositor` call replaces this group in the same way. Animate the `X` offset with `animate` to pull focus. The `compositor` `lens` `dispersion` effect only fringes the edges, so it is not a substitute.
5. **Flat shading.** Low roughness variation, a strong key and `render_settings` `contrast` `high` or `punchy`. Paint dot and hatch patterns into the textures (lookdev-artist) rather than relying on a toon shader.
6. **Smears.** Model or draw a stretched in-between for 1-2 frames on the fastest move (Grease Pencil `gp_draw` on that frame, or a `shape_key` stretch keyed with `CONSTANT`).

## Painterly look (the Arcane family)

What Fortiche's artists have described: hand-painted textures with highlights and shadows painted in; 2D effects animated at 12 fps over 3D at 24 fps; matte paintings projected onto simple geometry; a simulated handheld camera.

- Paint light into the albedo; keep scene lights soft and few so they don't fight the paint.
- Effects (sparks, smoke, magic) as Grease Pencil on twos (`gp_frames`), layered over the 3D render.
- Backgrounds: a painted image on cards or projected onto blockout geometry (environment-and-sets).
- Handheld: small noisy `animate` keys on camera rotation, 0.2-0.6 degrees, eased.

## Anime-style limited animation

Holds are part of the style: a held drawing with only the mouth, hair or eyes moving; strong key poses on threes; speed lines and impact frames for action; camera moves across a still image to make movement cheap. Use `CONSTANT` keys on threes, `shape_key` for mouth shapes, and Grease Pencil for speed lines and impact frames.

## Stop-motion feel

On ones or twos with `CONSTANT`, no motion blur, slight frame-to-frame jitter (tiny random keys on rotation), tactile materials (felt, clay, fabric roughness) and a shallow depth of field (`camera_lens` `dof` with a low `fstop`) to sell miniature scale.

## Test before you commit

Render 24 frames of one shot with `render_animation` at low samples, look at it moving, and write the chosen rules into `production/look.md`: steps per action type, line weight, offset amount, motion blur on or off, effects frame rate.
