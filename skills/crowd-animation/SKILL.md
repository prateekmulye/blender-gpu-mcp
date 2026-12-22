---
name: crowd-animation
description: Use when a shot needs many moving people or animals - a busy street, an audience, an army, a herd, a stampede, a flock of birds or a school of fish that avoid each other, walls and threats and do not move in step. Not for one or two characters (character-motion) or for scattering still props (procedural-environment).
when_to_use: Crowd, extras, pedestrians, passers-by, army, march, audience, herd, stampede, flock, murmuration, shoal, school of fish, swarm, boids, avoid each other, variation, agents.
---

# Crowds, herds and flocks

Enable: `toolsets {"enable":["crowds","motion"]}`. Three steps: a character or animal, a cast, a crowd.

## Pick a route

| The shot needs | Do |
|---|---|
| People walking about | `biped_new` (or your own rigged character), `crowd_cast`, `crowd_new` with `kind` `walk` |
| People standing | The same, with groups that have no `route` |
| Animals on the ground | `creature_new` `quadruped`, `crowd_cast`, `crowd_new` with `kind` `herd` |
| Birds or fish | `creature_new` `bird` or `fish`, `crowd_cast`, `crowd_new` with `kind` `flock` |
| Someone near the camera | `crowd_promote` that agent |
| One animal alone | a crowd with `count` 1, then `crowd_promote` it |

## A busy street

1. `biped_new` with `{"name":"Ann","height":1.68,"location":[60,0,0]}` and `biped_new` with `{"name":"Bob","height":1.82,"build":1.15,"location":[63,0,0]}`. Park the originals out of the shot.
2. `crowd_cast` with `{"name":"People","members":[{"object":"Ann"},{"object":"Bob"}],"colors":[{"material":"AnnTop","choices":[[0.7,0.1,0.1,1],[0.1,0.25,0.5,1],[0.8,0.75,0.6,1]]},{"material":"BobTop","choices":[[0.05,0.05,0.06,1],[0.2,0.35,0.2,1]]}]}`. A biped without `clips` gets a standing clip, walks and runs made for it.
3. `crowd_new` with `{"name":"Street","cast":"People","obstacles":["Kiosk"],"groups":[{"count":60,"start":{"center":[-15,0,0],"size":[12,16,0]},"route":[[20,0,0]]},{"count":60,"start":{"center":[15,0,0],"size":[12,16,0]},"route":[[-20,0,0]]}]}`.
4. Read the reply, then look: `render` with `engine` `workbench`, from the shot's camera, at the first, middle and last frame.
5. Not right? Call `crowd_new` again with `"replace":true` and another `seed`, `count` or `spacing`.

## A herd that flees

1. `creature_new` with `{"kind":"quadruped","name":"Deer","size":1.1,"location":[80,0,0]}`.
2. `crowd_cast` with `{"name":"Deers","members":[{"object":"Deer"}]}`. An animal without `clips` uses all of its own.
3. `crowd_new` with `{"name":"Herd","cast":"Deers","kind":"herd","ground":"Terrain","groups":[{"count":80,"start":{"center":[0,0,0],"radius":16}}],"threats":[{"object":"Wolf","radius":15}]}`. Key the wolf's location first: its path is read from the scene. An animal that is slower than the threat gets caught up with.

## A flock

`crowd_new` with `{"name":"Birds","cast":"Gulls","kind":"flock","obstacles":["Tower"],"groups":[{"count":600,"start":{"center":[-50,0,20],"radius":15},"route":[[0,0,20],[60,0,25]]}],"tune":{"cohesion":1.3}}`. Without a route it wanders: give `bounds` to keep it in the shot.

## What the numbers mean

| Reply | Good | If not |
|---|---|---|
| `closest_gap_cm` | above 0 | raise `spacing`, lower `count`, or widen the passage |
| `frames_with_contact` | 0 | the same |
| `arrived_share` | 1 when the shot needs them there | more `frames`, or a shorter route |
| `foot_slide_cm` median | under 2.5 | give the cast clips nearer the real pace |
| `clip_share` | mostly the gait you want | set `speed` in the group near that clip's speed |

## Good to know

- The paths are worked out once and stored. Move an obstacle, the ground or a threat, and you must run `crowd_new` again. Any frame then renders alone, so a farm can split the shot.
- Set the scene's frame rate and range before `crowd_new`.
- Each agent keeps clear of a disc as wide as its longest step, so bodies do not cut into each other. For a tighter crowd, at 0.8 one pair in 4785 close ones touched in our test street, and at 0.6 one in a hundred did, so check by eye.
- An obstacle counts as its convex outline. Split an L-shaped or hollow building into parts, or people treat the inside as solid. Anything above head height is ignored.
- A `walk` crowd with a `route` is already walking on the first frame. Everyone else starts from standing and needs a second or two to reach their pace.
- Two dense streams that meet head on in a narrow place do jam, and some people are carried back, as in life. Give opposite groups their own lanes.
- Feet of crowd copies wobble by about a centimeter. For anyone larger than a third of the frame, use `crowd_promote` with `{"crowd":"Street","near":{"object":"Camera","frame":80,"count":3}}`: feet are then pinned, and you can pose the bones.
- People stay upright on slopes; four-legged animals lie along them. Nobody climbs steeper than `max_slope_deg`.
- Your own clips must loop on the spot (`clip_edit` with `loop` and `in_place`). Include a standing one, or agents freeze in mid-step when they stop.
- A crowd is instances made by Geometry Nodes, so `export_model` cannot write it as moving characters. Promote the ones you need, then `export_model` with `animations` `true` and the `armature` and `meshes` from the reply as `objects`.

## Check

- `crowd_info` with `{"crowd":"Street"}` measures the crowd again at any time.
- Watch it once in motion: `render_animation` with `engine` `workbench` at a small size. Look for jams first, then for two people alike side by side; more members and `colors` fix that.
