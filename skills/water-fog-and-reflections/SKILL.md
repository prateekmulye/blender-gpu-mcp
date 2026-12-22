---
name: water-fog-and-reflections
description: Use when a Blender scene needs water that reacts to things moving in it, floating objects, pouring, splashing or thick liquid, smoke, steam, fire or an explosion, wet ground and puddles, fog or mist, light patterns under water, or glass, liquid and metal with correct reflection and refraction. Not for open sea to the horizon (ocean in vfx).
when_to_use: Water, pool, pond, ripples, wake, wading, float, pour, fill a glass, splash, spill, honey, smoke, steam, fire, flames, explosion, puddle, wet street, rain-soaked, fog, mist, haze, light beams, caustics, glass, ice, mirror, chrome, gold, reflection, refraction.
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

## Pour and splash

1. Put the cup or floor in place. Cups may be thin; make them closed meshes with a wall and a bottom.
2. `liquid_sim` with `{"size":[0.3,0.3,0.4],"frames":[1,72],"resolution":48,"solids":["Glass"],"pours":[{"at":[0,0,0.36],"radius":0.012,"speed":0.8,"frames":[1,48]}]}`.
3. For a splash, make a closed mesh that fills the tank, and an animated body: `{"size":[1.2,1.2,1.4],"frames":[1,48],"fill":["Fill"],"solids":["Ball"]}`.
4. Read `measured` in the reply. `liters_in_box` plus `liters_left_box` is what you put in. `liters_shown` is the drawn surface: near that when calm, up to 20% off in mid splash, and it also counts bodies and bubbles that are fully under water.

| You see | Do |
|---|---|
| Lumpy stream or thick drops | Smaller box first, then `resolution` 64 to 96. Twice the resolution takes about 10 times as long |
| Refused: at least one cell | The stream is thinner than the grid. Smaller box or higher `resolution` |
| Honey runs like water | Real honey does in big blocks. Use real sizes: a spoon, not a bathtub |

## Smoke, steam, fire, explosion

`gas_sim` with `{"kind":"fire","at":[0,0,0.2],"radius":0.15,"size":[1.6,1.6,3],"frames":[1,72],"resolution":96}`. It needs the Blender app. Use `sources` to set an object alight, `solids` for what is in the way, `wind` to bend it. Light smoke from behind or the side; a dark background shows steam. Leave room above: gas is cut off at the box.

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

- `water_surface` is one unbroken surface: no pouring, drops or curling waves. That is `liquid_sim`.
- `liquid_sim` has no foam or surface tension, and liquid does not push objects. It and gas stay in Blender: no GLB.
- `floats` move up, down and tilt. They do not drift or bump into each other.
- Fog does not swirl around things that move through it.
- `fast` caustics are for smooth clear objects. Mirrors need `full`.
- Fog, wet looks and caustics stay in Blender. For a game, make the water with `"store":"keys"` and `resolution` 48 or less, then `export_model`.

- Render glass and liquids with Cycles. EEVEE shows no clear thing behind another clear thing, so liquid in a glass vanishes. Smoke, fire and fog work in both.
- Glass with smooth shading over a sharp rim turns black: mark sharp edges.

## Check

Render one frame at the hit and one at the end. The floor must be visible through the water, and the fog's far end should look the way `visibility_m` says.
