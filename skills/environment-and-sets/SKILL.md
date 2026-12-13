---
name: environment-and-sets
description: Use when building a location, set, landscape or interior for a film shot or a game scene - terrain, buildings, scattered rocks and trees, sky backdrops, depth layers and set dressing - at real-world scale with the camera in mind. Not for a single prop (game-prop) or a playable level layout (game-level-design), though both reuse these steps.
when_to_use: Environment, set, location, landscape, terrain, hills, mountains, forest, city, street, room, interior, background, world building, scatter, set dressing.
---

# Environments and sets

Enable: `toolsets {"enable":["modeling","sculpt","vfx","advanced"]}`.

## Think like a set designer

- **Build for the camera.** Dress only what the shot list sees. Check the frames from `storyboard` before detailing.
- **Three depth layers.** Foreground (frames the shot, often dark and out of focus), midground (the action), background (silhouette and sky, lightened by haze).
- **Scale is truth.** 1 unit = 1 m, Z up. Door 2.1 m, ceiling 2.6-3 m, step 0.18 m, table 0.75 m, person 1.75 m. `add_primitive` `size` is the bounding size in meters (the diameter for spheres, cylinders and cones), and the final size is `size` × `scale`.
- **One idea per world.** Pick a strong visual rule (paper, rust, overgrown, miniature) and apply it to every material and shape.

## Terrain

- `add_primitive` with `{"kind":"plane","name":"Hill","size":80}`, then `mesh_edit` with `{"object":"Hill","steps":[{"op":"select","by":"all"},{"op":"subdivide","cuts":32},{"op":"subdivide","cuts":1}]}` (cuts go up to 32 per step, so repeat a step for more).
- Shape: `sculpt_detail` with `{"name":"Hill","texture":"clouds","scale":9,"strength":2.2}`. Large `scale` gives broad hills; small gives bumps. Strength is in meters (up to 10 per call; call again or scale the object for mountains).
- Then `shade` with `{"name":"Hill","mode":"smooth"}`, otherwise the facets show.
- Background ridge: a second, bigger plane far behind with `scale` 20+ and `strength` 9, a dark desaturated material. Haze does the rest.
- Hand-shaped hero ground: `sculpt_prepare` then `sculpt_stroke` (grab, draw, flatten).

## Buildings and hard surfaces

- Block from cubes with real sizes, then `mesh_edit`. A pitched roof: select the top face (`by` `normal`, `direction` [0,0,1]), `extrude` 1.2, then `merge` `at` `collapse`.
- Windows and doors: `boolean` cutters, or inset faces and extrude them in by 0.1 m.
- Emissive windows tell the audience someone lives there (lighting-and-color).

## Scatter (rocks, trees, debris, crowds of props)

1. Make one source object off camera (for example `location` [0,0,-50]).
2. `particles` with `{"emitter":"Hill","kind":"hair","count":140,"hair_length":0.6,"size":1,"size_random":0.6,"render":"object","instance":"Rock","name":"Rocks"}`. `size` is each copy's scale (1 = the source's own size).
3. Freeze it so renders and exports match: `particles_to_objects` with `{"emitter":"Hill","collection":"Rocks","max":140}`, then `particles` with `{"emitter":"Hill","name":"Rocks","remove":true}`. Check its `scale_range`: copies near 0 are invisible.
4. Vary scale and colour with 2-3 different source objects. Clumps read more natural than even scatter.

## Materials that read on camera

- Large surfaces: roughness 0.8-1, never pure white or black (base colour 0.04-0.8).
- Value structure: keep the subject's area brightest or most saturated. Backgrounds go darker or hazier.
- Procedural detail via `node_graph` on `materials/<name>` (noise into colour ramp into base colour). Bake to textures before game export.
- Reuse one material on many objects with `set_props` with `{"target":"objects/Wall 2","props":{"active_material":{"ref":"materials/Gray Wall"}}}`. Calling `set_material` again on a shared material resets the values you leave out to defaults.

## Check

Render each shot's camera small. The silhouette of the set should read in the clay render (`render` with `engine` `workbench`). Look for floating objects (`list_objects` z values), gaps at contact points, and repeated patterns.
