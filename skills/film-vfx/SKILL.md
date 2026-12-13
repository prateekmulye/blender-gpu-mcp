---
name: film-vfx
description: Use for cinematic effects rendered in Blender - fire, smoke, explosions, destruction, debris, dust, rain, snow, sparks, magic glows, ocean and splashes - with the shot, scale and render cost in mind. Maps each effect to vfx and render toolset calls. Not for CG in live footage (vfx-shot) or game-ready baked physics (physics-for-games).
when_to_use: Explosion, fire, smoke, destruction, collapse, shatter, debris, dust, rain, snow, sparks, magic, glow, energy, ocean, water, splash, VFX, effects.
---

# Film VFX in Blender

Enable: `toolsets {"enable":["vfx","render","advanced"]}`.

## Rules of good effects

- **Scale is everything.** Simulations behave by real size. A 0.2 m "explosion" looks like a match. Build at real scale.
- **Reference the timing.** Explosions are fast then slow (a burst in 4-8 frames, smoke rolling for seconds). Debris arcs and bounces.
- **Layer it.** A good explosion is flash + fireball + smoke + debris + dust + light on the surroundings. Each is cheap alone.
- **Light the scene with the effect.** Add a point light at the fire with animated `energy` so the world reacts.
- **Spend frames, not resolution.** Bake and preview at low resolution, then render the final once.

## Recipes

**Fire and smoke.** A domain box around the effect, a flow mesh as the source:
`fluid` with `{"domain":"SmokeDomain","kind":"gas","resolution":96,"frames":[1,120],"noise":true,"flows":[{"object":"Burner","kind":"both","fuel":1.2,"temperature":2}]}`, then `bake_physics` with `{"frames":[1,120]}`. Use resolution 64 to preview, 128-256 for finals. Mantaflow needs the full Blender app (it aborts inside the `bpy` module).

**Destruction.** Split a wall into pieces (`mesh_edit` `separate`, or several cubes), `rigid_body` all pieces, join neighbours with `rigid_connect` `fixed` and a `break_threshold`, hit it with an active body or a `force_field`. Then `bake_physics`.

**Debris and sparks.** `particles` emitter with high `velocity`, short `lifetime` (10-30), `gravity` 1, `render` `object` with a small chunk mesh. Sparks: tiny emissive spheres plus `glare` `streaks`.

**Rain and snow.** A large plane above the camera emits `particles` downwards (rain: fast, stretched; snow: slow, `gravity` 0.05, add a `force_field` `turbulence`). Only cover the camera frustum.

**Magic and energy.** Emissive materials (`emission_strength` 10-50) + `compositor` `glare` `bloom` (threshold 0.8-1). Animate the emission strength for pulses.

**Ocean.** `ocean` with `{"object":"Sea","size":200,"resolution":12,"wave_scale":2,"choppiness":1.2,"foam":0.5,"frames":[1,240]}`. Bigger `wave_scale` and `wind` for storms.

## Render

- `render_settings` with `{"motion_blur":0.5}` (180-degree shutter) for anything fast.
- Glare and bloom in `compositor`. Keep the threshold above 0.8 so only real highlights glow.
- Preview with EEVEE, final with Cycles on the GPU for volumes.

## Check

`physics_info` shows cache states. Render frames at the start, peak and end of the effect, and one late frame to catch leftovers.
