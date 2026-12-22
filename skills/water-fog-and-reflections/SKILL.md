---
name: water-fog-and-reflections
description: Use when a Blender scene needs water that reacts to things moving in it, floating objects, wet ground and puddles, fog or mist, light patterns under water, or glass, liquid and metal with correct reflection and refraction. Not for pouring, splashing drops, smoke or fire (film-vfx) or open sea to the horizon (ocean in vfx).
when_to_use: Water, pool, pond, ripples, wake, wading, float, puddle, wet street, rain-soaked, fog, mist, haze, light beams, caustics, glass, ice, mirror, chrome, gold, reflection, refraction.
---

# Water, fog and reflections

Enable: `toolsets {"enable":["fluids","render"]}`. One unit is one meter. Use real sizes, or the physics looks wrong.

## Water that reacts

1. Animate what goes in first: a hand, a ball, a walking character. They must be closed meshes.
2. `water_surface` with `{"size":[4,3],"depth":1,"location":[0,0,0],"frames":[1,120],"bodies":["Ball"],"floats":[{"object":"Crate","density":550}]}`.
3. Give the pool's floor and walls exactly the size you gave the water. The water reaches 5 mm into them, so nothing shines through.
4. Changed the animation? Call it again with the same name.

| You see | Do |
|---|---|
| Waves too small and soft | Raise `resolution` to 224 or more: a body should be 6 cells wide |
| `warnings` says waves broke | Slow the body down. Fast hits need spray, which this surface does not throw |
| Water never settles | Raise `calm` to 0.5 |
| A dead flat lake | `wind_wave_height` 0.02 with `wind_wave_length` 0.6 |
| Waves come back from an edge that is not a wall | `edges` `open` |

## Light under water

`caustics` with `{"through":["Water"],"onto":["Floor"]}`, and light it with a small spot or area light far away: 50 m up for a 4 m pool, with a lot of energy. Sun lights only work with `method` `full`, which needs 2000 samples or more.

## Wet street at night

1. `wet_surface` with `{"objects":["Road"],"wetness":0.85,"puddles":0.35,"puddle_size":1.6}`.
2. `fog` with `{"visibility_m":70,"size":[30,60,14],"location":[0,22,0],"patchy":0.5,"wind":[1.2,0,0],"ground_layer_m":6}`.
3. Keep the camera low, 1 to 1.5 m: puddles mirror far more light at a flat angle.

Use `porosity` 0 for things water does not soak into: paint, plastic, glazed tile.

## Substances

`optic_material` with `{"objects":["Vase"],"substance":"glass"}`. Clear ones must be closed solids: a window is a thin box, not a plane. A liquid in a glass should reach slightly into the glass, never touch it face to face and never leave a gap.

## Limits

- One unbroken surface: no pouring, drops, foam or curling waves.
- `floats` move up, down and tilt. They do not drift or bump into each other.
- Fog does not swirl around things that move through it.
- `fast` caustics are for smooth clear objects. Mirrors need `full`.
- Fog, wet looks and caustics stay in Blender. For a game, make the water with `"store":"keys"` and `resolution` 48 or less, then `export_model`.

## Check

Render one frame at the hit and one at the end. The floor must be visible through the water, and the fog's far end should look the way `visibility_m` says.
