# The planetary addendum, repeated

The addendum came with its own test package, measured on c341b40. `run.sh` runs that package's scripts, unchanged, on any build. These results are from 24 December 2026 with plain Blender 5.3.0 on Linux, 4 processor cores and no graphics card. The package isn't in this repository.

Three builds: c341b40 (the addendum's own), b7295a8 (faults work) and d2bc18d (the merged editable worlds build). Exit code 0 from `precision` only means the calls returned, so read the saved values.

| What was tried | Addendum, c341b40 | Here, all three builds |
|---|---|---|
| Move an object 1 mm at 8,192 m | stores 0.9765625 mm, reports success | same |
| Move an object 1 mm at 1,000,000 m | stores nothing, reports success | same |
| Reuse an old point number after the curve is reversed | accepted, changes another point | same |
| Scatter with count 5 and max 3 | makes 5 | same |
| Count a node ring of 1,000 copies | `world_report` says 0 | same |
| Tools that describe their output | 0 of 256 | 0 of 256, 0 of 259, 0 of 277 |
| "Move the middle control point of the engine cable" | `traffic_new` first, `set_props` missing | same |
| Sculpt edit with a stale or too fine offset | refused | same |
| Move one point 1 mm beside 1,000,000 copies | only that point moves, 3 points' automatic handles follow | same |
| Rerender 3 of 12 frames and copy 9 known to be safe | 2.92 times faster, all frames match | 2.75 to 3.32 times faster, all frames match |
| 8 samples instead of 32 | 50.6% less time, 35.2% more error | 68% to 76% less time, 35.2% more error |

The full numbers for each build are in `results/`. `c341b40` and `d2bc18d` had three runs of the timed tests, and `b7295a8` had one.

What these don't show: the reuse script is told which frames are safe, so it measures what reuse could save. It doesn't show that our tool can find a safe range, and no build here has that feature. The copies in the million test share one shape and were never rendered.

Two more things we saw on b7295a8. `transform` with `move_by` has the same silent loss at 1,000,000 m as `set_props`. At 8,192 m, `describe` shows 8192.001 because it rounds for display, which hides the error.

## The first fixes, same scripts

| What was tried | bbd687f, exact edits | d5ea125, planet-sized scenes |
|---|---|---|
| Move an object 1 mm at 1,000,000 m | refused | `set_props` not changed here, `transform` refuses |
| Reuse an old point number after the curve is reversed | refused | still accepted |
| Scatter with count 5 and max 3 | not part of this build | refused, 0 made |
| Count a node ring of 1,000 copies | not part of this build | 1,000 |

`precision` exits with 2 on bbd687f, because the package's script treats a refusal as an error. Both refusals are what the addendum asked for.

I also checked both builds with private files. On bbd687f, `set_props` writes to a renumbered point only after the server has been restarted. An earlier version of this page said it happened without a restart too. That was my mistake: the test had never let the tool read the point. On d5ea125 I found no failure. The report linked from the pull request has the details.

## Second round of fixes, same scripts

| What was tried | 8774b30, exact edits | 1263d14, handoff faults |
|---|---|---|
| Reuse an old point number after the curve is reversed | refused | not part of this build |
| Tools with an output schema | 0 | 0 |

With private files:

- 8774b30: no failure found. Renumbered, replaced and renamed targets are refused with and without a restart. A point on a posed skin moves 1 mm along the world axis asked for. A tube that would roll makes the tool ask first. Undoing an edit to a copied shape removes the copy.
- 1263d14, `render_animation` with `reuse`: 16 kinds of edit, each compared pixel by pixel with a full render, and no wrong frame. Among them are drivers, easing, off-camera shadows, motion blur, cloth, a changed linked file, and a picture replaced on disk with the same size and date. Timing is in the third round below.
- 1263d14, `draft_check`: on one scene its error figures are within 0.05 points of my own calculation for full-size drafts. A half-size draft reads 6.3 there and 9.0 here, because the two enlarge it differently.
- 1263d14, new fault: `render_animation` without `width`, `height` and `samples` ignores the scene's own settings and renders at 1024 by 1024.
- 1263d14 tool search finds 7 of 12 private sentences, the same as b7295a8.

## Third round, 24 December 2026

| Build | What was checked with private files | Result |
|---|---|---|
| e2185c6 | animation without a stated size | now follows the scene's size and percentage |
| e2185c6 | output schemas | 261 of 261 tools have one, 240 name no fields |
| df4f260 | tool search, right tool in the first five | 24 of 36 sentences, against 19 on b7295a8. On the 12 it had never met: 9, against 7 on e2185c6 |
| 6b6467f, merged | the exact-edit and planet-scale cases of round two | same results, nothing broken by the merge |
| e825b21, eaf6338, f68796b | edits to single copies in a scatter | two wrong-copy faults on the way. On f68796b, 13 hand changes to the ground and no edit on a wrong copy |
| eaf6338, f68796b | a correction to part of the picture | circle too big at half size and target behind the camera, both fixed in f68796b. Undo leaves no pixel changed |
| f68796b | numbered close-ups of 2, 4 and 6 candidates | numbers and targets agree. The question uses the same words for look-alikes |
| 79cd65d | output schemas | 261 of 261 tools name their fields. Answers from 66 tools on a private scene all fit, but `keyframe`, `optic_material` and `uv_info` give a field that isn't listed |
| 79cd65d | tool search, the same 36 sentences | 27 in the first five, 31 found at all |
| 79cd65d | which way a move went in the picture | right for 15 of 15 moves, with cameras in front, behind, rolled and overhead, and for a child of a turned object |
| 79cd65d | heights of hidden objects after reopening | 7 of 7 objects right |
| 84b16e6 | copy an object | the copy has its own mesh, shape keys, modifiers, paint, animation and parts. Repainting it left the original alone |
| 84b16e6 | names that are easy to mix up | in a scene with 68 objects, exactly the 6 planted groups |
| c10049b | take back one object's last change, later work stays | right in every ordinary case. Three faults reported: a joined object's other half is lost, and two replies claim success when nothing changed |
| 6b6467f, c10049b | `transform` with `apply` on an object that shares its mesh | refused, but the object keeps the scale, turn and place that were refused |
| b7295a8, c10049b | `render` with its own size, engine and samples | overwrites the settings saved in the artist's file. Reported |
| fbb7cd8 | the same close-ups, now with places in words | the words fit where the camera sees all 12 candidates tried. Three grid cases repeated, no wrong copy |
| 6942156, joined | take back one object's last change | joined, renamed, remade and parentless objects are now refused with the right reason, nothing changed. After a hand edit to the same object it still refused, with a wrong reason |
| 6942156, joined | `render` and `transform` with `apply`, the two faults above | both fixed: the artist's render settings stay, and a refused `apply` changes nothing |
| 6942156, joined | color words in the object list | 16 of 16 plain colors right. No word when the color comes from one RGB node, and a green glow over black was called black. Said to be fixed in 1ac4fb5, not repeated |
| 1ac4fb5, joined | take back one object's change after eight kinds of hand edit | seven hold: the hand work stays, or the tool refuses with a fair reason. One loses hand work: a new color the artist gave to a material the tool had made is gone from the next saved file. Reported |
| 119891a, joined | the same eight hand edits, and paint the artist then recolored, made rougher, renamed or used on another object | all hold. The artist's color, roughness and name stay, and the refusal names what was changed |
| 5fc7096 | an artist deletes an object that a world's plants keep away from | every later change to that world is refused until the rule is emptied. 216c84f accepted it. Reported |
| fd8d920 | the same, and the object renamed, its name swapped with another, or a new object given the old name | all hold. The world can still be changed, and the plan says the rule rests. Copied and grown-on plants not tried |
| 4fd8e6e | point one object at another, level and tilted; turn and resize imported models that use quaternions | exact. An animated turn gave no warning, and the advice for a locked turn named the wrong lock. Both reported |
| fa2d552 | the two faults above | both fixed: the answer says an animated turn or place goes back to its keys, and names the lock and the axis in the way |

Frame reuse on 1263d14, timed alone on 4 cores: 8 frames, 640 by 360, 6 samples, Cycles, one simple scene. Three pairs for each case, each in a fresh session. This is a first look, not a figure to quote.

| The edit changed | With reuse, seconds | Everything rendered, seconds | Wrong frames |
|---|---|---|---|
| none of the 8 frames | 1.4, 1.2, 1.6 | 10.1, 10.2, 11.0 | 0 |
| 4 of the 8 frames | 6.9, 7.4, 7.2 | 10.4, 8.9, 11.0 | 0 |

Reuse always ran before the full render in each pair, so the order was not balanced.

## The release demo, played back independently, 24 December 2026

Build 216c84f (sha256 starts 23c96a5c60c5), Linux, headless, Blender 5.3.0. The demo builds a ringed planet, a port and a ship, then moves one antenna tip 1 mm at frame 148. It was run with a seed its author had not used, which gives every object another name and creation order.

- All of the demo's own checks pass: 0.99993 mm moved, 0.00007 mm off.
- `bench/readback/every_setting.py` then compared the saved files, about 168,600 values in each. A refused edit left no difference. The approved edit changed the antenna's curve (the tip, its handles and the next point's handles, as the plan says) and the tool's own note on the scene, nothing else.
- 18 other hand changes between preview and approval, and 15 between approval and undo, made for this check. No wrong object was edited, and every undo that went through took off exactly the tool's own part.

What failed, all reported:

- **An out-of-date preview is accepted** when the scene's unit scale changes in between. At a scale of 0.01, the tip moved 100 times as far in Blender units as the preview showed.
- **A deleted object stays in the file.** The tool's note keeps hold of the object it edited, so after a normal delete it is out of sight but is saved every time.
- A modifier or thickness changed in between does not make the plan stale, although its count of moved surface points is then wrong.
- Making the option pictures writes four settings into the file: samples, denoising and two color space fields.

Repeated on 5fc7096 (sha256 starts 354844786d36) with another new seed: the demo passes and all four faults are gone. 27 hand changes before approval and 25 before undo came out right or were refused with a fair reason. One leftover: in a world made by an older build and only opened and saved, a deleted object stays hidden in the file until the next change to that world.

Not covered: an open window, a Mac, a GPU. Every hand edit is a script, so no artist has approved this.
