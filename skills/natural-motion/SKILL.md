---
name: natural-motion
description: Use when things in a scene should move, fall, bend, sway or settle like they do in nature - metal, stone, wood, glass, cloth, leather, flesh, jelly, hair, rope, grass, trees, sand, gravel or snow together under shared gravity, wind, spin or water, on Earth, on other planets or in a space station. Also to check whether an animated jump, fall or camera move is physically believable (g-force, spin, felt down). Covers the matter toolset, choosing materials, forces, baking, reading the report and fixing what looks wrong.
---

# Natural motion

Enable first: `toolsets` `{"enable":["matter"]}`.

You say what each thing is made of. The material brings real density, stiffness, friction, bounce, damping and a look. One solver then moves everything together under one set of forces, and the result is plain keys and shape keys.

| It should | Use |
|---|---|
| Fall, swing, roll, stack, drape, wobble, sway, pour | this skill |
| Break into pieces | film-vfx and the destruction tools, then come back for the pieces |
| Splash, pour or ripple as a liquid; smoke and fire | film-vfx. Here water is only a still level that things float in |
| Walk, talk, act | animation-acting. Then let hair and cloth follow the body here |

## 1. Real size first

Physics is about meters. A marble that is 2 m wide falls like a wrecking ball. Check `list_objects` and scale before anything else.

## 2. Floors and what others touch

`matter` `{"objects":["Floor"],"material":"concrete","behaves":"still"}`

`still` things never move by themselves, but keep their own animation and carry or push what touches them: floors, walls, a hand, a walking body.

## 3. Say what the rest is made of

- Solid: `matter` `{"objects":["Hammer"],"material":"steel","spin_dps":[0,360,0]}`
- Flag on a pole: `matter` `{"objects":["Flag"],"material":"silk","hold":"-x","on":"Pole"}`
- Hair on a head: `matter` `{"objects":["Hair"],"material":"hair","on":"Head"}`
- Swinging lamp: `matter` `{"objects":["Lamp"],"material":"copper","pivot":[0,0,2.4]}`. Chains: give each link a `pivot` and `pivot_to` the link before it.
- Throw from a hand: key the object by hand, then `matter` `{"objects":["Ball"],"material":"rubber","release":24}`. It leaves with the speed it has.
- Heap: any closed mesh, `matter` `{"objects":["Heap"],"material":"sand","grain_size":0.015}`. At most 5000 grains.

Look a material up before you change numbers: `matter_info` `{"material":"cotton"}`. All of them: `matter_info` `{"library":true}`.

Sheets need near-square faces, about 25 to 40 along each side, at most 2500 points. Add a Subdivision modifier for the render. Plants need separate stems or one trunk mesh that touches its branches; the root is the lowest part.

## 4. One set of forces for everything

`forces` `{"place":"earth","wind":[6,1,0],"gust":0.4}`

- Other worlds: `forces` `{"place":"moon"}`. Rotating station: `forces` `{"place":"orbit","spin_rpm":[0,3,0],"spin_at":[0,0,0]}`.
- Gravity that changes: `forces` `{"gravity_keys":[{"frame":1,"gravity":[0,0,-9.81]},{"frame":48,"gravity":[0,0,0]}]}`.
- Floating: `forces` `{"water_level":0.5}`.

Wind of 3 m/s stirs leaves, 8 moves branches, 20 is a gale. A real trunk hardly moves at 8.

## 5. Bake, read, look

1. Quick measure: `matter_bake` `{"frames":[1,24],"keys":false}`. Fix every warning.
2. Full: `matter_bake` `{"frames":[1,96]}`.
3. Look at three or four frames with `render`, not only the last one.

The same scene gives the same motion on the same machine every time; `fingerprint` proves it. To get another take change `seed`, a start position or a spin, then bake again. `matter_bake` `{"clear":true}` puts everything back.

| You see | Do |
|---|---|
| "starts inside" | Move it out first, or it is pushed out with a jump |
| "fell far away" | Add a still floor |
| Floaty or toy-like | The size is wrong, not the gravity |
| Cloth looks like plastic | Smaller faces, or a lighter fabric |
| "stretched" above 0.05 | `quality` 2 |
| Wobbles too long | Raise `damping` |
| Slides or spins forever | Raise `friction` or `rolling` |
| Too stiff in the wind | Thinner stems. Stiffness grows with the fourth power of thickness |

## 6. The gyroscope: is this move real?

`gyroscope` `{"object":"Hero","frames":[1,48]}`

- It reports felt g-force, spin and tilt, and whether a jump falls at the gravity of the scene. If the jump floats, it says how many frames it should take.
- People: walking peaks near 1.2 g, a hard landing 3 to 5 g.
- `gyroscope` `{"object":"Boat","make":"level"}` adds an empty that stays upright: parent a gimbal camera or a ship's lamp to it. `"make":"felt"` points along what a rider feels: tilt a drink or a leaning body by it.

## Say what is approximate

Material values are typical ones, not measurements of your object. Air drag is a good estimate, not a wind tunnel. Plants do not touch other things, sheets and soft bodies do not float, and grains do not go into GLB files. Sheets that are twice as long as wide per face bend about a quarter too easily.
