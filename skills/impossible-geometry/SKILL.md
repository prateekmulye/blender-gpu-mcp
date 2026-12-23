---
name: impossible-geometry
description: Use when a shot needs geometry or motion that cannot exist - Penrose triangles, endless stairs, Escher worlds, an object that is another shape in its mirror, 4D shapes, a sphere turned inside out, portals, rooms bigger inside than outside - or when an AI video model keeps breaking such an idea. Builds each one as real Blender geometry solved for the camera, measures that the illusion holds, and prepares it for an AI video pass. Not for ordinary magic effects (film-vfx) or plain camera moves (cinematography).
when_to_use: impossible object, Penrose, Escher, endless staircase, optical illusion, ambiguous cylinder, mirror illusion, tesseract, hypercube, 4D, Hopf, sphere eversion, minimal surface, portal, non-Euclidean, bigger on the inside, mind-bending, surreal loop.
---

# Impossible geometry that holds up

Video models draw impossible ideas from memory, so the trick drifts between frames. Here the geometry is solved first and measured, so the model only has to add surface and light. Enable it once: `toolsets` with `{"enable":["impossible"]}`.

## Pick the tool

| Idea | Tool | What the viewer sees |
|---|---|---|
| Loop that cannot close | `impossible_object` | Penrose triangle, square, endless stairs, or your own path |
| Something that travels it forever | `impossible_travel` | A ball that only climbs, and is back where it started |
| One shape here, another in the mirror | `ambiguous_object` | A round tube whose reflection is square |
| A shape from the fourth dimension | `hyper_object` | A tesseract or Hopf fibration that turns through itself |
| A 4D visitor crossing our world | `hyper_slice` | A solid appears from nothing, changes its sides and vanishes |
| Time made visible | `time_solid` | A dancer with every past and future pose standing beside them |
| A surface doing what it should not | `surface_morph` | A sphere turned inside out with no crease |
| Two places joined | `portal_pair`, `portal_send` | A door into a hall larger than its building |
| Proof | `impossible_check` | Error in pixels, per frame |

## 1. Camera first, always

Impossible objects and mirror objects are solved **for the scene camera**. Set its position, lens, resolution and its whole move before you build. If the camera changes later, delete the object and build it again.

`set_camera` with `{"location":[7.5,-9,9],"target":[0,0,-0.5],"lens_mm":80}`

- Look down at 25 to 45 degrees, off every axis. Looking along an axis hides a direction, and the solver refuses it.
- Long lenses (60 mm and up) look closest to the classic drawings. Wide lenses work, but the beams visibly change length.
- For a moving camera, key the move, then pass `frames`. The object is solved again on every frame.

## 2. Loops and stairs

`impossible_object` with `{"name":"Stairs","kind":"stairs","size":3.4,"width":0.8,"rise":0.16,"depth":1.5}`

`impossible_object` with `{"name":"Tri","kind":"triangle","size":2.4,"width":0.42,"frames":[1,96]}`

Your own loop: `kind` `path` and `path` as beam directions in order, for example `["-x","+y","+x","-z"]` for the camera above. It must use all three axes, turn at each joint, and lead away from the camera overall. If it is refused, reverse a direction.

Keep `shading` `flat` (the default). One tone per direction means no light or shadow can give the join away. With `lit`, use soft light and check a render by eye.

To stand a person or a prop inside the loop, choose where the join hides: `"join":3` puts it in the third beam. The parts beside the join are the nearest and the farthest, so with the right depth one beam passes in front of the subject and another behind. Render a still, and move the subject along the view until both crossings look right. Keep the join itself off the subject.

Send an actor round it. Its origin must be at its center:

`impossible_travel` with `{"object":"Stairs","actor":"Ball","frames":[1,84],"laps":1}`

If the reply carries a `note` that the actor is too wide, make the actor smaller or the beams longer.

## 3. Mirror objects

`ambiguous_object` with `{"name":"Trick","shape":"circle","second_shape":"square","size":2,"height":1.1,"mirror_distance":1.7}`

Turn it by 180 degrees about Z and the two shapes swap, which is the best shot of all: hold, turn, hold. The swap is close, not exact, because the mirror is not at the object's center. Only the first pose is solved exactly. Put a table under it and leave room for the reflection. Any outline works if each left-to-right position crosses it only twice. The object is a real solid, so it can be exported and 3D printed, and works by eye from the camera's position.

## 4. The fourth dimension and surfaces

`hyper_object` with `{"name":"Cell","kind":"24-cell","frames":[1,96],"turns_xw":0.25,"turns_yz":0.25}`

`surface_morph` with `{"name":"Eversion","kind":"sphere_eversion","frames":[1,144],"windows":8,"loop":true}`

- A dark world and `glow` near 0.5 suit 4D shapes. Quarter turns loop for the tesseract, 16-cell and 24-cell, so the motion can be slow and still seamless.
- View the eversion from above, at 45 degrees. `windows` lets the viewer follow both sides. It passes through itself: that is the theorem, not a fault. Say so if the user expects a physical sheet.
- Both are baked to shape keys, so `export_model` can take them to a game engine. Keep `detail` and the frame range low for that: every frame is one morph target.

### Slices and time

`hyper_slice` with `{"name":"Visitor","kind":"120-cell","size":3,"frames":[1,120],"tilt_deg":17}`

`hyper_object` shows the shadow of a 4D shape. `hyper_slice` shows what would really stand in the room if the shape passed through our space. A tesseract with no tilt arrives as a cube and leaves as one, so tilt it. Tell the viewer's story with a person: a hand that rises as the shape grows. If the person touches it, hold it still for that time and let the push move it: `"moves":[[1,0],[50,1],[90,1],[120,0.3]]` arrives by frame 50, holds until 90, then goes back.

`time_solid` with `{"name":"Block","object":"Dancer","frames":[1,144],"axis":[8,0,0],"step":6,"lines":12}`

- The actor may have an armature. Hide it afterwards: `Block now` plays its part as the present slice.
- Point `axis` across the motion. A person who faces along the axis reads best, seen from ahead and to the side.
- A small `step` gives a smooth solid, a large one separate glass figures. With many layers lower `opacity`.
- To let someone walk along time, move them so that their position along `axis` keeps up with the present: the full axis length over the full frame range.

## 5. Portals (Cycles only)

`portal_pair` with `{"name":"Door","a_location":[0,0,1.1],"a_facing":[0,-1,0],"b_location":[200,8,3.3],"b_facing":[0,-1,0],"width":1.1,"height":2.1,"b_scale":3}`

Each facing is the direction the open front looks. Build the far place well away from the first, with its own light. `b_scale` 3 makes the far place look a third of its size, so a large hall fits behind a small door. Key an object or a rigged character through the front, then carry it across:

`portal_send` with `{"object":"Runner","portal":"Door A","frames":[1,96]}`

The portals themselves must stay still, and EEVEE shows them black: render with `engine` `cycles`.

## 6. Prove it

`impossible_check` with `{"object":"Tri"}`

`holds` means the join is off by less than half a pixel on every frame. Read the notes too:

- **Depth of field and fog** depend on real distance, and the two sides of a join are at different distances. Turn them off, or add them to the finished image.
- **Shadows on other objects** fall from the real, broken shape.
- **Another camera** sees the broken shape. That makes a good reveal: cut to it on purpose.

Then render the first, middle and last frame and look at them.

## 7. Hand it to an AI video model

A depth map shows the broken shape, so it tells the model the secret, and so does the edge pass, which is drawn from depth. Normals are safe: a beam faces the same way on both sides of its join.

`handoff_pack` with `{"shot":"S01","tier":"hero","controls":["beauty","normal","camera"],"sequence":true}`

- Use the start and end frames, plus the beauty video as the reference if the model takes one. Clay frames are lit, so look at them before you send them.
- Keep clips short, and prompt the surface and mood only: "weathered marble staircase, morning haze, the ball rolls steadily". Never describe the paradox. The model tries to repair it.
- Score what returns against the flat frames you sent: `python3 tests/illusion_score.py score FRAMES CLIP.mp4` in the project's repository says if every face still meets where the illusion needs it. With a person in the shot, render the object alone for FRAMES and add `--guest MASKS`, a folder of masks that are white where the person is in front.
- Check what returns with `continuity_check`, then look at the join itself: a model that "fixed" the triangle can still score well.
- Mirror objects, 4D shapes and eversions are true solids, so depth is safe for them. For portals, depth stops at the door.
- Generations cost money: follow the spending rules in ai-video-handoff.

## Done means

For `impossible_object` and `ambiguous_object`, `impossible_check` says `holds` on every frame meant to hold. The other tools report their own measurements (`loops_seamlessly`, `turned_inside_out`, `largest_stretch`, `crosses_at_frame`): read those. Then the stills look right, any note is dealt with or told to the user, and the clip loops if it should.
