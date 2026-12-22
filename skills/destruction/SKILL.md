---
name: destruction
description: Use when something solid has to break in Blender - walls smashed, glass shattered, bricks knocked out, wood splintered, columns crumbling, blasts - with pieces that hold until they are hit, and debris and dust where the impacts are. Not for fire, smoke or explosions as fluids (film-vfx) or cloth tearing.
when_to_use: Destruction, break, shatter, smash, fracture, crack, collapse, demolish, crumble, disintegrate, rubble, debris, dust, broken glass, wrecking ball, bullet hit, blast, explosion damage.
---

# Destruction

Enable: `toolsets {"enable":["destruct","vfx","render"]}`.

Always the same order: `fracture`, then `fracture_bond` or `crumble`, then `strike`, then `destruct_bake`, then `impact_debris`. Work at real size in meters: a wall is 2.5 m high, a brick 0.22 m long.

## Pick a pattern

| Breaking | `pattern` | Also set |
|---|---|---|
| Concrete, stone, plaster | `impact`, with `at` where it is hit | `roughness` 0.4 to 0.7 |
| The whole object at once | `chunks` | `pieces` |
| A window or bottle | `glass`, with `at` | `material` `glass`. Give an open sheet a `thickness` |
| Planks, trunks | `splinters` | `grain` along the wood |
| Masonry | `bricks` | `brick_size` |

## A ball through a wall

1. Floor first, so there is something to land on: `rigid_body` with `{"objects":["Floor"],"type":"passive","shape":"mesh"}`.
2. `fracture` with `{"object":"Wall","pattern":"impact","pieces":150,"at":[[0,0,1.4]],"material":"concrete"}`. The reply names the group, `Wall pieces`.
3. `fracture_bond` with `{"group":"Wall pieces","anchor":["-z"],"clusters":12}`. It now stands on its base and breaks into clumps.
4. `strike` with `{"at":[0,-0.1,1.4],"from":[0,-8,2],"speed":14,"radius":0.3,"frame":20}`. `at` is on the surface facing the ball.
5. Try it: `destruct_bake` with `{"frames":[1,72],"keys":false}`. Read `moved` and `bonds_torn`, change `strength_kpa`, try again.
6. Keep it: `destruct_bake` with `{"frames":[1,72]}`.
7. `impact_debris` with `{"group":"Wall pieces","chips":2000,"dust":120}`.

Use `destruct_bake`, not `bake_physics`, for fracture groups: it swaps in smooth collision shapes and sets the bond strengths for the frame rate.

## Other shots

- **Crumbling column**, no bonds needed: `crumble` with `{"group":"Column pieces","direction":[0,0,-1],"speed":2,"frame":10}`.
- **Blast**: `strike` with `{"kind":"blast","group":"Wall pieces","at":[0,0.6,0.8],"radius":2.5,"speed":9,"frame":20}`.
- **Finer pieces only where the camera looks**: `fracture` with `{"group":"Wall pieces","refine_at":[0,0,1.4],"refine_radius":0.5,"pieces":5}`. Do this before bonding.
- **Broken glass in a frame**: `fracture_bond` with `{"group":"Pane pieces","anchor":["x","-x","z","-z"],"anchor_depth":0.02,"strength_kpa":60}`. Shards stay in the edges.
- **Another take**: `fracture` with `{"object":"Wall","pattern":"impact","at":[[0,0,1.4]],"seed":7,"replace":true}`.

## Read the reply

| You see | Do |
|---|---|
| `warning`: bonds do not carry the load | Raise `strength_kpa` or anchor a side |
| Few `bonds_torn`, only a dent | Lower `strength_kpa` by half, or raise the ball's `mass` or `speed` |
| Everything falls as single pieces | Add `clusters`, or raise `strength_kpa` |
| The wall tips over as one slab | Lower `strength_kpa`: stiff pieces cannot flex, so weak bonds look right |
| `still_moving_at_end` above 0 | Bake more frames |

## Limits

- Chips and dust bounce off the floor and other fixed bodies, not off moving pieces. They render in Blender; only the pieces' keys go into a GLB.
- Textures on Object or Generated coordinates jump when the pieces take over. Use UVs.
- Bonds tear under force, less readily under bending. A long overhang holds longer than it would in life.

## Render

- Dust is lit by bounced light, so keep `dust_color` bright. It is the slow part: check the shot with `dust` 0 first, then render one frame at the peak.
- Turn on motion blur with `render_settings` `{"motion_blur":0.5}`.
- For an engine: first `delete_object` the unbroken original, because an engine does not know it is hidden. Then `export_model` with `animations` `true`. Rough pieces are heavy: use `roughness` 0 for games.

## Check

Look at four frames: one before the hit (it must look whole), the hit, the peak, and the end (nothing floats, nothing sinks into the floor).
