# Camera vocabulary, mapped to blender-gpu-mcp

Every term a director, DP or layout artist will say, with what it means on screen and how to build it. Units: 1 = 1 m, Z up, a standing adult about 1.75 m with eyes at 1.6 m. Shot cameras come from `storyboard` and are named `<shot name> cam`.

## Sizes (what the frame holds)

| Term | Frame holds | Feels | Build (2.4:1, 36 mm sensor) |
|---|---|---|---|
| EWS, extreme wide | a whole place, people are dots | scale, isolation | 18-24 mm, 30 m+ |
| WS, wide / long shot | whole body with room around | geography, context | 24-35 mm, 6-10 m |
| FS, full shot | head to feet, little room | body language | 35 mm, 4-5 m |
| MWS / cowboy | mid-thigh up | western stand-offs, readiness | 35-50 mm, 3-4 m |
| MS, medium | waist up | conversation, neutral | 50 mm, 3.3 m |
| MCU | chest up | attention to a face | 85 mm, 3.4 m |
| CU | head and shoulders | emotion | 85 mm, 2.5 m |
| ECU | eyes, a hand, a detail | intensity, a clue | 100 mm+, 1 m or less |
| Insert | an object that matters | information | macro-like: 100 mm at 0.5 m |

Use frame height = distance × sensor height ÷ focal length (cinematography SKILL.md) to place the camera.

## Angles (where the camera is)

| Term | Build | Reads as |
|---|---|---|
| Eye level | camera z ≈ subject eye z (1.6) | neutral, equal |
| Low angle | camera z 0.3-1.0, aimed up | power, threat, wonder |
| High angle | camera z 3-6, aimed down | vulnerability, smallness |
| Overhead / top shot / bird's-eye | camera straight above: `set_props` `rotation_euler` [0,0,θ] on a camera without Track To, z 6-15 | pattern, fate, choreography read as a map |
| Worm's-eye | z 0.05-0.2, wide lens | heroic exaggeration |
| Dutch / canted | roll 5-20° (0.09-0.35 rad) on y with `set_props` | unease, madness |
| POV | camera at the character's eye, lens 24-35 mm, slight handheld | subjectivity |
| OTS, over the shoulder | camera behind A's shoulder at 0.4-0.6 m, A's shoulder soft in the foreground, B on a third | dialogue, relation |
| Two-shot | both characters, often MS | relationship |
| Profile | 90° to the face | distance, observation |
| Clean / dirty single | single with no / some foreground of the other character | isolation / connection |

## Moves (how the camera travels)

All moves: key `objects/<cam>` `location` with `animate` over the shot's frames; keep the aim with a `TRACK_TO` constraint unless the move is a rotation.

| Term | What moves | Build |
|---|---|---|
| Pan | camera rotates left/right in place | remove Track To; `animate` `rotation_euler` index 2 |
| Tilt | camera rotates up/down in place | `animate` `rotation_euler` index 0 |
| Dolly in / out (push / pull) | camera moves toward or away | animate location along the view line, EASE_IN_OUT |
| Truck / crab | camera moves sideways | animate location parallel to the subject |
| Pedestal / boom | camera moves straight up or down | animate z only |
| Crane / jib | arcing up or down, often a reveal | animate location in 3 keys on an arc |
| Arc / orbit | circles the subject | `turntable` for full or partial orbits, or 5+ location keys on a circle |
| Tracking / follow | moves with a walking subject | parent-free: key location to match the subject's path at the same offset |
| Lead | moves ahead, subject walks toward camera | key camera location ahead of the subject path |
| Dolly zoom (Vertigo) | dolly one way while zooming the other | `animate` `cameras/<cam>` `lens` plus location, keep subject size constant |
| Whip pan | very fast pan with blur | 4-6 frame rotation, `render_settings` `motion_blur` 0.5-1.0 |
| Rack focus | focus moves from one depth to another | `animate` `cameras/<cam>/dof` `focus_distance` |
| Snap zoom | very fast zoom | `animate` lens over 3-6 frames |
| Handheld | breathing, organic | small SINE rotation noise (cinematography SKILL.md) |
| Steadicam / gimbal | smooth floating follow | tracking move with EASE_IN_OUT and a 2-5 cm z bob every 12-16 frames |
| Drone / aerial | high, slow, drifting | crane plus slow yaw, 18-24 mm |
| Oner / long take | one shot, many beats | one camera, many location keys; plan beats on a top-down map first |

## Lenses and formats

| Choice | What it does |
|---|---|
| 14-24 mm | expands space, distorts faces up close, kinetic action |
| 35 mm | human wide, walk-and-talk |
| 50 mm | neutral |
| 85-135 mm | faces, compression, isolation |
| 200 mm+ | heat-haze compression, surveillance, sports |
| Anamorphic look | 2.39:1 frame, horizontal flares (`compositor` `glare` `streaks`), oval bokeh is not available: keep the aspect and flare only |
| Large format look (65 mm / IMAX) | wider field for a given focal length, so use longer focal lengths for the same framing: set `camera_lens` `sensor_mm` 52-70 and pick lenses about 1.5-2× the 35 mm equivalent; shallow depth at normal stops |
| IMAX full height | 1.43:1 frame (e.g. 2048 × 1432) for towering verticals; 1.90:1 for the digital IMAX frame |
| Common aspects | 2.39/2.4:1 scope (epic, landscapes), 1.85:1 flat (drama), 16:9 (TV, web), 1.43:1 (IMAX film), 9:16 (vertical social) |

## Coverage patterns

- Master + singles + inserts: the safe pattern. One WS holds the whole scene, then MS/CU of each character, then detail inserts.
- Shot / reverse shot: two OTS or two singles mirrored across the line.
- Walk-and-talk: lead or follow, 35 mm, steadicam bob.
- Plan-séquence: one designed move replaces coverage. Plan it on a top-down map, rehearse with an animatic before lighting.
- For animation the editor cannot "find it in the cut": coverage is designed in layout, not shot in excess.

## Composition terms

Rule of thirds, centre punch (symmetry, deliberate), leading lines, frame within a frame (door, window), negative space, short side / long side (looking room), foreground wipe, depth staging (foreground, middle, background), silhouette, tangent (an edge kissing another edge: avoid), headroom.
