---
name: action-design
description: Use when designing a fight, chase, stunt or any action sequence for film, animation or a game cinematic. Geography first, a top-view choreography map, stuntvis blocking with simple rigs in Blender, then camera coverage that keeps the action readable. Built on published principles (Jackie Chan's action comedy as analysed by Tony Zhou, Chad Stahelski's interviews on John Wick). Not for physics destruction (film-vfx) or acting beats in a dialogue scene (acting-methods).
when_to_use: Fight, action scene, chase, stunt, choreography, stuntvis, martial arts, gunfight, car chase, hit, punch, kick, fall, set piece, action director.
---

# Action design

Action is storytelling with bodies. A viewer must always know **where everyone is, what each one wants, and who is winning**. Methods below are cited in [reference.md](reference.md). Learn from them; never copy a real film's fight beat for beat, and never put a real performer's name in a prompt.

## 1. The action brief (`production/action/<sequence>.md`)

```
Sequence: SEQ04 Market fight
Story job: she learns she cannot win by force, and escapes by wit.
Geography: L-shaped market lane, fruit stalls left, stairs at the end, exit door top of stairs.
Start: she is cornered, unarmed, outnumbered (start with a disadvantage).
Turns: 1 grabs a pole from a stall (use the environment) | 2 takes a hit she feels (pain is humanizing) | 3 the stairs reverse the height advantage | 4 she earns the exit.
End image: door slams on three attackers.
Rhythm: fast-fast-HOLD-fast-fast-fast-HOLD (let the audience feel the rhythm).
```

Every sequence needs: a **story job**, a **start disadvantage**, **3-5 turns** where the advantage changes, and an **earned finish**.

## 2. Geography and the top-view map

Choreograph from above first, as stunt teams do. Block the set with primitives at real scale, then look straight down:

`set_camera` with `{"location":[0,0,25],"target":[0,0,0],"projection":"orthographic","ortho_scale":20}`

This moves the scene's current camera. If shot cameras exist already (after `storyboard`), save a `checkpoint` first and undo to it once the map is rendered, or a shot keeps the top view.

`render` the top view with `"return_image":true` and mark each fighter's path in the brief (A1 → A2 ...). Fix the **180-degree line** for each phase: the axis between the two fighters. Cross it only on a visible move (a fighter circling, the camera tracking round) so screen direction stays clear.

## 3. Stuntvis blocking

Enable: `toolsets {"enable":["animation","advanced","video"]}`.

- Stand-ins: capsules or a simple armature per fighter (`armature_new`, `rig_bind`), real heights.
- Block positions with `animate` on `location`, then key the strikes with `pose_keys`. Keep blocking keys `"interpolation":"CONSTANT"` until timing is approved, then switch to `BEZIER`.
- **Action and reaction in one frame.** Stage the hit and its effect so both read in the same shot whenever you can.
- **Two good hits make one great hit.** In the edit, show an impact from two angles back to back, overlapping a few frames; plan both cameras now.
- Impacts land on a pose, then hold 4-8 frames before the reaction carries on. Contact frames are where the audience feels weight.

## 4. Coverage that keeps it readable

- **Show the performers.** Choose frames wide enough to see full bodies doing the action; cut for rhythm, not to hide missing action.
- Wide lens (24-35 mm) at body distance for the flow; one tighter insert per turn for the stakes (a hand, a face that hurts).
- Keep the camera on the side of the line where the hero moves left-to-right toward the goal (or the reverse, but consistently).
- A long take is a choice: use one where the continuity of effort is the point (a stair fall "with no stitch").
- Vary set pieces: change the light, space and weapon each sequence so no two feel the same.

Build each shot with `storyboard` and preview with `render_animation` at low samples. Name shots `SEQ04_S01 ...` so markers line up with the brief.

## 5. Review

Ask the shot-critic agent, plus these questions: can I draw the top map from the edit alone? Does each turn change who is winning? Is there a hold where the audience catches its breath? Would I be impressed by this? If not, cut it.

## Games

For game cinematics and boss intros, keep the same map: it doubles as the level layout (game-level-design). Bake stuntvis with `bake_anim` before export.
