# Every tool

[Back to the README](../README.md) · [Running the server](SERVER.md) · [Proof](PROOF.md)

By default the server lists 29 tools (25 KB). Turning on all optional toolsets lists 310 tools (554 KB). `serve --compact` lists 6 tools (5 KB) and still reaches all the others (see [Works with small models](TOOLS.md#works-with-small-models)). Enabling only `handoff` adds 3 tools (5 KB); `precision` adds 5 tools (about 6 KB, most of it the script language summary). Enable only what a task needs.

Toolsets: [grease_pencil](#grease_pencil) · [sculpt](#sculpt) · [brushes](#brushes) · [precision](#precision) · [modeling](#modeling) · [uv](#uv) · [animation](#animation) · [render](#render) · [vfx](#vfx) · [motion](#motion) · [crowds](#crowds) · [destruct](#destruct) · [fluids](#fluids) · [rigging](#rigging) · [tracking](#tracking) · [video](#video) · [impossible](#impossible) · [worlds](#worlds) · [editable](#editable) · [buildings](#buildings) · [layout](#layout) · [surface](#surface) · [interchange](#interchange) · [micro](#micro) · [style](#style) · [editorial](#editorial) · [matter](#matter) · [advanced](#advanced)

## Tools

| Tool | What it does |
|---|---|
| `blender_status`, `gpu_info`, `list_objects`, `list_workspace` | Read-only checks (`gpu_info` shows which GPU backend Cycles will use) |
| `find_tools`, `guide` | Search every tool in plain words; read the skills and roles |
| `scene_check` | Measure the shot without looking: framing, hidden or floating objects, overlaps, light |
| `run_tool` (compact) | Run any tool by name, for `serve --compact` |
| `reset_scene`, `add_primitive`, `transform`, `delete_object`, `join_objects`, `shade` | Build geometry |
| `set_material` | Principled BSDF that exports to glTF PBR, plus the 5.x inputs where available |
| `add_modifier` | Bevel, subdivision, solidify, array, mirror, decimate, weld, triangulate (bounded) |
| `add_light`, `set_camera`, `set_world` | Lighting and framing. With the name of a light that exists, `add_light` changes that light and keeps what you do not give |
| `keyframe`, `set_timeline` | Transform animation, exported as a glTF animation clip. `set_timeline` also goes to a frame, and keeps what you do not give |
| `import_model` | `.glb .gltf .obj .fbx .stl .ply`, and Gaussian splats on 5.3 |
| `render` | PNG with Cycles (GPU), EEVEE or Workbench; `return_image` lets the model see it |
| `render_sprites` | 1, 4 or 8 directions × frames into one transparent atlas |
| `export_model` | GLB or glTF, with a manifest and a budget check |
| `save_blend` | Save a `.blend` copy |
| `batch`, `toolsets` | Many calls in one round trip (`atomic` rolls back on failure); turn toolsets on or off |
| `project`, `checkpoint` | The big picture (brief, characters, shots, decisions, recent steps) kept across restarts; named restore points |

### grease_pencil

**`grease_pencil` toolset** (2D drawing and animation; enable with `toolsets {"enable":["grease_pencil"]}`):

| Tool | What it does |
|---|---|
| `gp_new` | A drawing object on the front (X/Z) or top (X/Y) plane, with a line material; unlit flat colors by default |
| `gp_draw` | Up to 256 strokes per call: polylines (with per-point taper), rectangles, ellipses, polygons and arcs, with fills |
| `gp_material`, `gp_layer` | Line and fill colors; layer opacity, blend mode, tint, order |
| `gp_frames` | Copy, move, delete or clear keyframes for frame-by-frame animation |
| `gp_modifier` | Thickness, smooth, noise, build (draw-on), outline, dash, simplify, subdivide, tint, offset, array, mirror, line art |
| `gp_info` | Layers, keyframes and stroke counts |

### sculpt

**`sculpt` toolset** (enable with `toolsets {"enable":["sculpt"]}`):

| Tool | What it does |
|---|---|
| `sculpt_prepare` | Voxel remesh, subdivide or quadriflow to a sculptable density (refused up front past 2 million vertices) |
| `sculpt_stroke` | Up to 64 strokes per call with draw, clay, inflate, smooth, flatten, pinch, crease and grab brushes, falloff curves and X/Y/Z symmetry |
| `sculpt_probe` | Read a nearby base-mesh vertex and its world position in nanometers for a local edit |
| `sculpt_micro_edit` | Preview and apply a displacement limited by distance along connected mesh edges, with a stale-anchor check |
| `sculpt_detail` | Procedural surface detail (clouds, voronoi, noise, marble, stucci, wood) |
| `sculpt_lowpoly` | A low-poly copy at a triangle budget for games |
| `bake_normals` | Bakes the sculpt into a normal map for the low-poly copy and wires it into its material; the GLB carries the map and tangents |

These brushes are a small vertex engine. For Blender's own brushes, use the next toolset.

### brushes

**`brushes` toolset** (enable with `toolsets {"enable":["brushes"]}`):

| Tool | What it does |
|---|---|
| `brush_stroke` | Strokes Blender's own brushes along world points, with nothing on screen: sculpt, paint pictures (UDIM tiles, stencils and textures included), vertex colours and weights, groom hair, and draw, erase, sculpt and tint Grease Pencil |
| `brush_shape` | Box, lasso, polygon and line: mask, hide, face sets, trim, add, flatten, weight gradients, erase and cut drawn lines |
| `sculpt_filter` | Changes the vertex colours of the whole mesh, or masks everything of one colour |
| `paint_canvas` | Makes a picture to paint on, see-through layers over it, and saves it, one file per UDIM tile |
| `udim_layout` | Spreads UV islands over several UDIM tiles |
| `uv_brush` | Grab, pinch, relax and rip UVs |
| `brush_info` | Lists the brushes, and any brush's settings with their ranges |

Blender runs most of these strokes itself. Its hair brushes, and its sculpt, colour and weight brushes for Grease Pencil, only answer to a moving mouse, so those are rewritten here (and so is the side rule of Grab Silhouette) and fitted to recorded mouse strokes. [`tests/brush_truth`](../tests/brush_truth) compares 50 brushes with strokes recorded in Blender's window: 40 change the surface by an amount within 10% of the real one. The ones that differ most are listed in `check.py` there, Grab Planar Cloth first: it moves a third more. Repeated Draw, Clay Strips, Crease Sharp and Pose strokes land within 0.5 mm on a 2 m ball. Cloth, Snake Hook and Density brushes come out slightly differently each time, because Blender works them out that way. Any brush can differ, by millimeters and sometimes centimeters, when its path runs exactly along a line of edges on a perfectly even mesh. ([proof](PROOF.md#brushes))

### precision

**`precision` toolset** (server-side hard-surface and CAD modeling; enable with `toolsets {"enable":["precision"]}`):

| Tool | What it does |
|---|---|
| `precise_model` | Runs a Sculta-Pipe script: primitives, exact booleans, bevels, shells, patterns, revolve, sweeps; strict rollback, lint, optional preview image and placement in Blender |
| `precise_inspect` | Scene facts, one part's features, full assembly lint, language topics |
| `precise_tx` | Checkpoint, rollback, undo, reset |
| `precise_export` | `.glb .obj .stl .3mf .step .svg .png` inside the workspace |
| `precise_place` | Parts into the Blender scene as meshes, replacing same-named objects and keeping their materials |

### modeling

**`modeling` toolset** (enable with `toolsets {"enable":["modeling"]}`):

| Tool | What it does |
|---|---|
| `mesh_edit` | Up to 64 edit steps in one call: select by rule (facing a direction, inside a box, sharp edges, boundary, non-manifold, material, random, indices; grow/shrink), then extrude, inset, bevel, subdivide, loop cut, spin, bisect, merge, dissolve, delete, bridge, fill, triangulate, quads, poke, solidify, normals, smooth, mark seams/sharp, duplicate, transform, assign material, separate. Each step reports vertex and face counts; the mesh is restored if any step fails |
| `mesh_from_data` | A mesh from computed vertices and faces (up to 200,000 vertices), checked and validated |
| `curve_new` | Bezier, poly or NURBS curves through points, as tubes or ribbons |
| `text_new` | 3D text with size, depth, bevel and alignment |
| `place_many` | Up to 5,000 copies in rows or a ring in one call, each a little different, standing on the ground; every copy stays an object of its own |
| `convert` | Curves, text and metaballs to meshes, and back |
| `boolean` | Difference, union or intersect (exact, float or manifold solver), applied, cutter hidden |
| `mesh_info` | Counts, n-gons, non-manifold and boundary edges, loose vertices, watertight, outward normals, seams, UV maps, bounds |

### uv

**`uv` toolset**:

| Tool | What it does |
|---|---|
| `uv_unwrap` | Smart, angle based, conformal, minimum stretch, cube, cylinder, sphere or lightmap unwrap; seams from sharp edges; packing; one texel density across objects. Reports islands, coverage, overlap, out-of-bounds share and texel density |
| `uv_info` | The same numbers for any mesh |
| `uv_checker` | A colour-grid checker for judging stretch in renders, and back to the real materials |

### animation

**`animation` toolset** (enable with `toolsets {"enable":["animation"]}`):

| Tool | What it does |
|---|---|
| `armature_new` | A skeleton from a bone list in one call (heads, tails, parents, roll, deform) |
| `rig_bind` | Skins meshes with automatic (heat), envelope or empty weights and reports weighted vertices per bone and any left unweighted |
| `pose_keys` | Up to 512 bone poses per call, with interpolation, easing and looping |
| `edit_keys` | Moves, stretches, copies or deletes keys that already exist, on objects, bones or any setting; refuses to land on other keys |
| `animate` | Keys any animatable setting by address: object transforms, light energy, material inputs, shape key values, camera lens, modifier settings |
| `shape_key` | A morph target from a box or vertex group (move or scale, soft falloff) |
| `nla_strip` | Lays actions out as NLA strips (repeat, scale, blend) |
| `sound_keys` | Any setting moves with a sound: its loudness or its beats, of the whole recording or one band, plus a marker on every beat |
| `bake_anim` | Bakes constraints, IK and NLA into plain keys that game engines can play |
| `turntable` | A seamless 360 degree camera orbit around an object |
| `anim_info` | Actions, channels, NLA tracks, bones, shape keys and constraints |

`export_model` brings a skinned mesh's armature along automatically. The GLB carries the skin, the actions as separate clips and the morph targets. The test suite plays every clip in three.js and checks that it moves the model, and checks that Bevy loads the skin and the clips.

### render

**`render` toolset** (enable with `toolsets {"enable":["render"]}`):

| Tool | What it does |
|---|---|
| `job` | Run a long render, bake or simulation in the background: ask how far it is, wait, stop, continue after a disconnect or crash, set a time limit |
| `render_animation` | Render a timeline or sequencer edit with sound to H.264 MP4/MKV, VP9 WebM or ProRes MOV, or write a PNG/JPEG/EXR/WebP image sequence. Range and nominal integer fps apply to this render only. The video reply includes the scene divisor `fps_base`. The configured rate is `fps / fps_base`, including when `fps` is overridden. Video requires `step=1`. Larger steps sample image sequences only. |
| `draft_check` | Measure drafts against a clean reference in linear light: error, worst place, brightness, flicker and seconds per frame, and which draft keeps your limits |
| `render_passes` | One frame with depth, mist, normal, position, vector, UV, AO, emission, shadow, light components, index and cryptomatte passes in a multilayer EXR; returns the channel list |
| `camera_lens` | Perspective, orthographic or panoramic; focal length, sensor, clipping, shift and depth of field, checked before anything changes |
| `light_rig` | Three-point, studio, rim or outdoor lighting aimed at a subject, sized to it, with a colour temperature; a new rig replaces the old one |
| `world_sky` | Physical sky, two-colour gradient, HDRI from the workspace or a flat colour, with strength and rotation |
| `render_settings` | fps, frame range, motion blur, exposure, gamma, AgX/Filmic contrast looks, simplify, bounces, caustics, persistent data |
| `compositor` | An effect chain on every render: glare/bloom, exposure, contrast, hue/saturation, colour balance, vignette, lens distortion, blur, sharpen, denoise, tint, mask cut-outs, green-screen keying, render over footage; joins render layers by depth, can run live in the 3D view; starts from the render or a movie clip |

### vfx

**`vfx` toolset** (enable with `toolsets {"enable":["vfx"]}`):

| Tool | What it does |
|---|---|
| `rigid_body` | Active or passive rigid bodies with shape, mass, friction, bounce and damping, plus world gravity, substeps and frame range |
| `rigid_connect` | Fixed (breakable), point, hinge with limits, slider, piston, generic, spring or motor joints |
| `particles` | Emitters (count, lifetime, velocity, gravity, spin; halos, paths, object or collection instances) and hair with children |
| `force_field` | Wind, force, vortex, turbulence, drag, harmonic, magnetic, charge and fluid-flow fields |
| `cloth` | Fabric presets (cotton, silk, denim, leather, rubber), pinning by group or by the top of the mesh, pressure, self collision |
| `soft_body` | Jelly and wobble with mass, stiffness, bend, friction and shape memory |
| `collision` | Lets meshes block cloth, soft bodies and particles |
| `fluid` | Mantaflow smoke, fire or liquid: domain, flows, obstacles, resolution; the cache stays in the workspace |
| `ocean` | An animated ocean surface with spectrum, choppiness, wind and foam |
| `garment_new` | Shirt, trousers, skirt, dress or cape cut to a character's own body, skinned to its skeleton; skirts and capes can swing as cloth |
| `contact_marks` | Footprints, tyre tracks, wet or painted trails exactly where things touch the ground, with a raised rim; marks can dry or fade |
| `bake_physics` | Bakes every simulation over a frame range and reports where things ended up |
| `sim_to_keys` | Rigid bodies become location/rotation keys, and cloth, soft body and ocean become per-frame shape keys (glTF morph targets), so engines can play them |
| `particles_to_objects` | Freezes instanced particles into linked copies for export (scattered rocks, debris) |
| `physics_info` | Which objects carry which physics, cache states, gravity |

The test suite drops crates, drapes a pinned banner, bakes both to keys and morph targets, exports a GLB and plays it in three.js and Bevy. Fluids need the Blender app: Mantaflow aborts inside the `bpy` Python module (even Blender's own Quick Smoke does), so there `fluid` refuses before changing anything.

### motion

**`motion` toolset** (enable with `toolsets {"enable":["motion"]}`):

| Tool | What it does |
|---|---|
| `biped_new` | A ready character: named skeleton with fingers, simple skinned body, and a head with working jaw, lips, eyes, eyelids and brows |
| `rig_map` | Shows which bones a rig uses for each body part (Mixamo, Rigify, Unreal, VRM, 3ds Max, CMU and SMPL style names) and lets you correct it |
| `motion_import` | BVH or FBX motion capture as a clip at the scene's frame rate; works out units and up axis, finds the footsteps, optionally straight onto your rig |
| `clip_retarget` | Moves a clip to a rig with other bone names, rest pose, proportions, scale and facing; planted feet stay locked |
| `gait_cycle` | Seamless walk, run, sneak, march, tired walk or idle for any mapped biped: joints follow measured people at that speed, weight balances over the feet, chest and arms counter the legs; takes loads and pushes |
| `walk_path` | Walks or runs a route with a weight shift into the first step, leaning turns led by the head, and a stop |
| `look_at` | Eyes that jump, hold and blink, with the head following a moment later, layered over any body clip |
| `foot_lock` | Takes foot sliding out of a clip and reports it before and after in centimeters |
| `clip_edit` | Trim, change speed, mirror, close into a loop (finds the best cycle) or take out travel |
| `clip_use` | Plays a clip with repeats, fades, phase offset and matching forward travel |
| `motion_info` | Clips with length, speed, footsteps and measured slide, floor contact and loop seam |
| `face_setup` | Facial controls from existing shape keys (ARKit, VRM, Oculus names) or new ones made from landmarks |
| `face_keys` | Expressions and single controls over time, and natural blinks |
| `lip_sync` | Mouth movement from a voice recording, analysed locally, or from exact cues; drives shape keys or a jaw bone |

Every number is checked in Blender's own evaluated scene, not in the tool's: planted feet stay within 1 mm over a full cycle in five styles on two rigs, and limb directions survive a T-pose to A-pose retarget within 0.3 degrees. ([proof](PROOF.md#motion))

Generated walks and runs are built from published measurements of people and checked against them: joint curves of 54 walking adults ([Moissenet 2019](https://pmc.ncbi.nlm.nih.gov/articles/PMC6606631/)) and 28 runners ([Fukuchi 2017](https://doi.org/10.7717/peerj.3298)), with ground forces worked out from the moving mass. Hip, knee and ankle stay within 9 degrees rms from 1.0 to 4.5 m/s. ([proof](PROOF.md#motion))

The plain walk was also compared with motion capture of 57 adults walking at their own pace ([public dataset, CC BY 4.0](https://data.mendeley.com/datasets/svx74xcrjr/3)): each person against a walk made for the same leg length and speed. A score of 1 means the walk is as close to a person as another person is; lower is closer. It was tuned on 29 people. These are the results for the other 28 ([all numbers](../tests/recorded_walk.json)):

| | hip | knee | ankle | shoulder | elbow | pelvis turn | chest turn | head turn | body rise |
|---|---|---|---|---|---|---|---|---|---|
| Score | 0.88 | 1.22 | 1.22 | 0.72 | 0.96 | 0.80 | 0.72 | 0.69 | 1.15 |

This comparison is one earlier run. It is [not among the recorded runs](PROOF.md#what-is-not-proven), because the recordings can only be downloaded by hand in a browser. The 28 were never tuned on, but they were looked at three times during the work, so they are not a perfectly blind test.

What still differs from people: the ankle rises 18 cm over a stride (people 14), the knee is about 7 degrees more bent at touch-down, the hip swings about 6 degrees further, and the body rises and falls 3.3 cm (people 3.9). Both sides move alike, which no person does exactly. Runs, turns and eye movements follow published numbers but were not compared with recordings, walks faster than 1.7 m/s are outside what was recorded, and the timing of a runner's upper body is an estimate. There are no slopes, stairs, stumbles or shoves. ([proof](PROOF.md#motion))

To check these claims yourself, from the repository folder:

| Claim | Command |
|---|---|
| Planted feet, retargeting, capture files, lip sync (needs `espeak-ng`) | `blender -b --factory-startup --python-exit-code 1 -P tests/motion_blender.py` |
| Published joint curves, ground force, balance, routes, gaze and blinks | `blender -b --factory-startup --python-exit-code 1 -P tests/human_motion.py` |
| Comparison with recorded people | Download the dataset (717 MB) and unpack it, then `blender -b --factory-startup --python-exit-code 1 -P tests/recorded_walk.py -- FOLDER` |

Lip sync recognises mouth shapes, not words: on 60 synthesized words it was not tuned on, 54 got the right main shape. The motion capture files in the tests are written by the tests; takes from a capture studio have not been tried.

### crowds

**`crowds` toolset** (enable with `toolsets {"enable":["crowds"]}`):

| Tool | What it does |
|---|---|
| `creature_new` | A ready animal with looping clips: four-legged (graze, walk, trot, gallop), bird (flap, glide) or fish (swim) |
| `crowd_cast` | Chooses who can appear: bakes the clips of 1 to 16 characters into light pose copies, with in-between steps for changes of gait and colors that vary per agent |
| `crowd_new` | Up to 5000 agents that walk routes, graze and flee as a herd, or fly as a flock, around each other, obstacles, steep ground and threats |
| `crowd_info` | Crowds and casts, and what one measures: closest gap, contacts, speed, share of each clip, foot slide, who is nearest to the camera |
| `crowd_promote` | Turns chosen agents into full rigged characters with the same path, timing and colors, and pinned feet |

The tests read what Blender draws, not what the tool reports: in a street of 70 people, a fleeing herd of 60 and a flock of 250, no two bodies cut into each other on any checked frame, and nobody enters an obstacle. The paths are stored, so any frame renders alone. Not covered: agents count as discs, not body shapes; obstacles stand still; feet of crowd copies wobble by about a centimeter until you promote them; a crowd itself does not export to GLB. Tried on Linux with the CPU only, with clips made by these tools; motion capture casts, motion blur and Metal have not been tried.

### destruct

**`destruct` toolset** (enable with `toolsets {"enable":["destruct"]}`):

| Tool | What it does |
|---|---|
| `fracture` | Breaks a closed solid into pieces that fit back together exactly: chunks, impact, glass, wood splinters or bricks, with rough inner faces in their own material; can break further near a point |
| `fracture_bond` | Breakable bonds sized by the real contact area and a strength in kPa, anchored sides, clumps |
| `crumble` | Pieces let go in a front that travels at a set speed |
| `strike` | A projectile that arrives on a given frame at a given speed, or a blast |
| `destruct_bake` | Simulates, reports what broke and when, and writes plain keys; or only tries it out |
| `impact_debris` | Chips and dust where and when the simulation recorded hits and tears, with no cache |
| `destruct_info` | Groups, piece sizes, mass, bond strengths, recorded events |

Checked in real Blender: pieces add up to the solid's volume within 0.1%, a bond holds 85% of its rated load and snaps at 115% across frame rates and substeps, and a projectile arrives at its speed within 1%. Chips and dust do not bounce off moving pieces and do not go into a GLB; the pieces' keys do. ([proof](PROOF.md#destruct))

### fluids

**`fluids` toolset** (enable with `toolsets {"enable":["fluids"]}`):

| Tool | What it does |
|---|---|
| `water_surface` | Pools and ponds that react to animated bodies and characters, with waves, wakes, a rising level and floating things |
| `optic_material` | Water, ice, glass, diamond, oil, milk and seven metals with measured refraction, reflection and depth color |
| `wet_surface` | Makes existing materials wet: a mirror film, the darker wet color, puddles, drying out |
| `caustics` | Light focused through water and glass, or off mirrors |
| `fog` | Fog and mist by visibility in meters: ground layers, patches, wind |
| `liquid_sim` | Pouring, splashing and filling: water to honey, around cups, objects and characters, with every liter accounted for; `foam` adds spray, foam and bubbles where the water breaks |
| `gas_sim` | Smoke, steam, fire and explosions that rise, drift and flow around things (needs the Blender app) |
| `fluids_info` | What is in the scene |

[Checked](PROOF.md#fluids) in real Blender against textbook optics and wave physics: reflection within 0.6 points, bending within 0.2 degrees, wave speed and water level within 1%. `water_surface` is one unbroken surface. `liquid_sim` pours and splashes with our own solver, because the liquid Mantaflow poured did not keep its volume in our trials; its sloshing period is within 3% of theory. `gas_sim` uses Mantaflow, so it needs the Blender app.

![Water height at four gauges: laboratory and simulation](images/dam-break.svg)

A dam break measured in a laboratory, SPHERIC benchmark test 2, against `liquid_sim`. The average miss stays inside the limit that was set before the first comparison ([results](PROOF.md#fluids)). Later waves arrive a little late, and a splash behind the box comes early and too high.

### rigging

**`rigging` toolset** (enable with `toolsets {"enable":["rigging"]}`):

| Tool | What it does |
|---|---|
| `control_rig` | A full control rig on a biped skeleton in one step: IK and FK arms and legs, foot roll, spine, neck, head, finger sliders, eyes, jaw, human joint limits. The skeleton and its clips stay as they are, and it comes off again |
| `control_keys` | Poses and keys controls by name, in world meters; natural elbows and wrists; reports what is out of reach or beyond a joint; `on_top` changes a whole walk with one key |
| `rig_switch` | Between IK and FK, between spaces (a hand that follows the chest), limits and the whole rig on or off, with the pose matched |
| `rig_transfer` | Puts a clip (motion capture, walk) on the controls, and control animation back into a clip |
| `rig_info` | Controls, sliders, spaces and joints asked to go too far |
| `rigify_rig` | A complete Rigify rig for a human, horse, cat, wolf, bird or shark, with automatic skin weights |
| `driver` | One setting follows others: settings, movement, distances and angles through [in, out] points. No formulas, so no code |
| `custom_props` | Your own data on objects, bones, materials and more, with limits and choices; exported as glTF extras |
| `pose_library` | Poses saved as Blender pose assets: applied by amount, mirrored, on rigs of other sizes, carried between files |

Checked in Blender's evaluated scene: building the rig moves the rest pose by less than 0.01 mm, a run copied onto the controls stays within 0.1 mm of the clip with IK or FK, IK and FK switches move the body by less than 0.1 mm, and a mirrored pose is a mirror image within 0.01 mm. Two skeletons were used: our own, and the same body with Mixamo names, centimeters, Y up and random bone rolls. Rigs from real Mixamo or studio files have not been tried. Joint limits start from published ranges ([CDC](https://archive.cdc.gov/www_cdc_gov/ncbddd/jointrom/index.html), GARP table 3.5.1); fingers, toes and collar bones are estimates, and shoulders have none. ([proof](PROOF.md#rigging))

### vehicles

**`vehicles` toolset** (enable with `toolsets {"enable":["vehicles"]}`):

| Tool | What it does |
|---|---|
| `vehicle_rig` | A ready car, van or truck, or your own model, with wheels that steer and roll and a body on springs |
| `vehicle_drive` | Drives it along points, a road or a curve, over any ground: it speeds up, slows for bends, brakes, leans and dips |
| `traffic_new` | Cars that keep their side and their distance, around the blocks of a city or along your own road |

[Checked](PROOF.md#vehicles) in real Blender: tyres stand still where they touch the road, stay on rough ground, and 60 city cars never touch each other, a building or a kerb.

### tracking

**`tracking` toolset** (enable with `toolsets {"enable":["tracking"]}`):

| Tool | What it does |
|---|---|
| `clip_load` | Footage from the workspace (image sequence or video) as a movie clip; matches the scene's frame range and resolution |
| `track_features` | Detects corners or follows given points through an image sequence with normalized cross-correlation and motion prediction, then lets each patch turn and stretch so tracks do not drift; can keep to a cut-out or stay off it, and refill lost points; writes Blender tracks and reports how far each moved |
| `clean_tracks` | Disables short tracks so the solver ignores them |
| `track_info` | Tracks, frame ranges, positions and the solve error |
| `track_to_empty` | A moving empty that follows a track in front of the camera, to attach CG to the footage |
| `solve_camera` | Blender's libmv camera solve from the tracks, then a scene set up to match (camera follows the solve). `max_track_error_px` drops the worst tracks and solves again; above 1 pixel the answer warns |
| `solve_object` | Follows a moving rigid thing in 3D: place and turning on every frame as a keyed empty, with CG attached to it. Drops points that move on their own, and checks itself through the scene camera |
| `cutout` | Cuts a subject out of footage by itself: click it, box it or name it once. Writes a job for SAM 2.1, which runs on your own machine through `scripts/localcut.py` |
| `cutout_load` | Brings the mattes back: checks each file, lists the frames that look wrong, makes a matte clip for the compositor and, if asked, an editable mask keyed over time |
| `mask` | Rotoscoping masks from circles, rectangles and polygons, added or subtracted, optionally following a track |

The tracker is our own numpy code, so it runs headless and reports exactly what it found. The camera solve uses Blender's libmv through a borrowed Clip Editor area. The test solves a 24-frame parallax shot that the tool rendered itself ([error](PROOF.md#core)). Four real handheld shots are tried too: three solve under 1 pixel, and a bare floor with a shiny cabinet fails and says so ([results](PROOF.md#footage)). The compositor gained `mask`, `keying` (green screen), `over_clip` (render over footage), `cutout` (keep only the subject) and `in_front` (put the filmed subject back over the render, so CG goes behind them) effects, and can start from a clip instead of the render.

**Cut-outs from a local model.** The server starts no programs and opens no connections, so the model runs beside it: `python3 scripts/localcut.py --watch --workspace <folder>` does every job `cutout` writes. It uses SAM 2.1, and Grounding DINO for finding a subject by words and ViTMatte for hair and blur when asked. All three are free and Apache 2.0. Nothing is downloaded without `--download`, and the footage stays on your machine. Clicked once on the first frame, SAM 2.1 small overlaps the true shape by 98% to 99% on three test shots of 24 to 40 frames, including a head passing behind a pole (`bench/cutouts.py`, results in [`bench/results/cutouts.json`](../bench/results/cutouts.json)). Found by words it took part of a shadow with it on one shot (91%), and one click to repair it brought that to 98%. It took 4 to 9 seconds a frame on 4 CPU cores. The test shots are rendered, so real filmed footage, hair and a GPU are still untested. ([proof](PROOF.md#footage))

**How well a moving object is followed.** On the same kind of shot, with the camera locked, a turning crate was followed to within 1% of its distance and 1 degree. With the camera moving too, its path was within 5 cm over 2.15 m and its turning within 1 degree. The object has to be rigid and well textured. Points on it that vanish behind something are let go, and the reply names how much of the shot has no solve (`tests/footage.py`). One camera cannot tell size from distance, so give one of the two. ([proof](PROOF.md#footage))

### video

**`video` toolset**: Video Editing and Storyboarding (enable with `toolsets {"enable":["video"]}`):

| Tool | What it does |
|---|---|
| `scene_use` | Switches to another scene, or creates one, to cut an edit or animatic in its own scene |
| `strip_add` | Movie (with its audio), image or image sequence, sound, another scene through a chosen camera, colour, text, adjustment layer, movie clip or mask |
| `strip_edit` | Move, trim, mute, opacity, blend mode, volume, pan, reverse, saturation, transform, fades, colour balance, white balance, curves and hue curves with their settings and an optional mask, remove |
| `strip_split` | Cuts a strip at a frame (soft or hard) |
| `transition` | Cross dissolve, gamma cross or wipe, making the overlap for you |
| `vse_info` | The edit at a glance: strips by time and markers |
| `picture_scopes` | Luma waveform, RGB parade, vectorscope and histogram of a picture or frame, with the numbers and the faults in words |
| `markers` | Timeline markers; a marker with a camera cuts to it |
| `storyboard` | A camera per shot bound to markers, plus an animatic scene with each shot as a strip, captions and crossfades |

`render_animation` exports the edit with sound (AAC, or Opus for WebM). For a faster video draft, reduce the resolution and keep every frame so the picture stays in sync. When FFmpeg is available, the test suite decodes an MP4 and checks that two flashes line up with their tones.

### impossible

**`impossible` toolset** (enable with `toolsets {"enable":["impossible"]}`):

| Tool | What it does |
|---|---|
| `impossible_object` | Penrose triangle, impossible square, endless staircase, or your own loop of axis directions, solved for the scene camera on every frame of its move |
| `impossible_travel` | Sends a mesh round the loop forever; two copies with different joins trade places so it never meets one |
| `impossible_check` | Measures the illusion: the join's error in pixels per frame, or how closely an outline matches its shape, with notes on what could give it away |
| `ambiguous_object` | A solid that is one shape from the camera and another in a mirror or from a second viewpoint, after [Kokichi Sugihara](https://www.isc.meiji.ac.jp/~kokichis/ambiguousc/ambiguouscylindere.html); built-in or custom outlines |
| `hyper_object` | The six regular 4D polytopes and the Hopf fibration, turned in 4D, projected to 3D and baked to shape keys |
| `hyper_slice` | A 4D polytope passing through our space: every frame is the exact cross-section, and the slices add up to the textbook 4D content |
| `time_solid` | An animated mesh or character with all its moments standing at once, time as a direction in space, and the present moving through it |
| `surface_morph` | Sphere eversion ([Bednorz and Bednorz](https://arxiv.org/abs/1711.10466)), or a catenoid bent into a helicoid without stretching, with the measured proof |
| `portal_pair`, `portal_send` | Two places joined by doorways that light really passes through, at any relative size, and objects that travel between them (Cycles) |

### worlds

**`worlds` toolset**: landscapes, cities and forests (enable with `toolsets {"enable":["worlds"]}`):

| Tool | What it does |
|---|---|
| `terrain_new` | Landscape up to 16 km a side from 11 presets or a heightmap image, carved by rivers, rain and rockslides |
| `terrain_erode`, `terrain_shape` | Weathers it further; places hills, ridges, building pads, craters and rivers |
| `terrain_query` | Heights, slopes, water flow, peaks and flat building spots in numbers |
| `terrain_heightmap`, `terrain_tiles` | 16-bit heightmaps and masks, or tiles with levels of detail, for game engines |
| `road_new` | A road that keeps under a maximum grade, with cut and fill, and finds its own way if asked |
| `city_new` | Streets, blocks, parks and up to 60,000 buildings in 5 styles and 3 layouts |
| `prop_new`, `lod_make` | Trees, bushes, grass, rocks and lamps with levels of detail; levels of detail for your own meshes |
| `scatter`, `scatter_to_objects` | Up to 5 million instances placed by rules, with detail that follows the live camera; real objects when you need them |
| `world_report` | Instances and triangles for the current camera, layer by layer |

In the test suite a million trees take under a million stored triangles. Eroded valleys match the slope law of real rivers, roads keep their grade, and buildings never overlap. A simpler level of detail strays less than a pixel at its default switch distance. Each claim names the line that checks it in [`tests/claims/worlds.json`](../tests/claims/worlds.json). All of this ran on Linux with a CPU only, not yet on a Mac or a GPU. Limits: cities stand on level ground, roads have no bridges or tunnels, and windows and surface patterns are shaders, so a GLB carries plain colours.

### editable

**`editable` toolset**: places that can be changed again and again without losing an artist's work (enable with `toolsets {"enable":["editable"]}`):

| Tool | What it does |
|---|---|
| `world_plan` | Says what a change would touch, why, what it costs in triangles, and asks about anything of yours in its way. Changes nothing. |
| `world_options` | Renders up to six versions of a change from one camera, beside the scene as it is, and takes each back. |
| `world_apply` | Makes a change: land, streams, bridges, paths, plants, sun and sky from one description. Only what depends on the change is made again. Also undo and redo of the last change, or part of a proposal without the rest. |
| `world_state` | Lists every part, what you changed by hand, what is protected, and the history. |
| `water_check` | Follows water from every point of the ground to where it ends. Names hollows, rivers that run uphill, beds above the water and lakes that leak. |
| `world_own` | Protects a part, hands it over to you for good, makes it again, or turns one plant of thousands into an object of its own. |
| `open_blend` | Opens a .blend an artist saved, in place of the open scene. |
| `exact_find` | Finds the point you mean: the last one, the selected one, the one near a place or under a pixel. Says when more than one fits. |
| `exact_plan` | Says what one exact edit would do before it is made: the distance in the world, what Blender can store, what moves along, and how many pixels it is. |
| `exact_apply` | Makes that edit, or takes it out alone later. Refuses a preview that no longer fits, and says where the point is now. |
| `exact_options` | Close-ups with a ring around each point that could be meant, or versions of an edit beside the scene as it is. |
| `exact_mark` | Gives a point, handle, object or setting a name that still finds it after renames and reversals. |

Each part keeps an id inside the file. Before anything is written, three states are compared: what was last made, what is in the scene now, and what would be made. A part you did not touch follows the change. A part you did touch is kept, or the plan asks one question that names it. The file opens in plain Blender without this add-on.

Water finds its own way: `{"ground":{"relief":22,"erosion":0.7},"springs":[{"id":"beck"}],"dams":[{"id":"dam","height":5}]}` gives valleys, a river that only falls, and a stone dam with a spillway where the valley holds most. `erosion` goes from 0 to 1. A river without `at` starts in the largest valley that is free. A dam changes its own valley only, and one that is too high to hold its lake comes back as a question with the height that fits. This is the shape of water, not a simulation of it: nothing flows over time and rain is the same everywhere.

`{"ponds":[{"id":"lake","at":[0,-30],"radius":18,"length":60,"turn":90,"coves":0.7,"on":"beck"}],"falls":[{"id":"force","at":[10,20],"height":4}],"rings":[{"id":"splash","object":"Fish"}]}` lays a long lake with bays on the stream, puts a waterfall in the stream above it (without `at` it goes where the valley is steepest), and lets rings spread where the fish touches the water. The pictures are checked in Cycles against the laws of optics (`tests/water_looks.py`). Foam, mist and rings are made to look right and are not simulated, and rings pass through banks and each other. After you change how the fish moves, name the rings again.

Roads and trails find their own way: `{"routes":[{"id":"road","from":[-78,20],"to":[78,-20],"kind":"gravel","width":3.5},{"id":"trail","from":"house","to":"road"}]}`. A route is never steeper than `grade` or tighter than `bend`, goes round water and whatever stands there, crosses a river on a bridge it builds, and is dug level into the land by no more than `dig`. Plants keep clear of it. If there is no such way, the plan says so and names the steepness that has one, or the nearest dry place when an end lies in water. A road that is there keeps its line through later changes; when something of yours comes to stand on it, it goes round and says why. `world_state` gives length, steepness, tightest bend, cuts and bridges. Not in it: ditches and drains, rail tracks, corridors for pipes and cables, rounded corners where roads meet, and hairpins on slopes too steep for the bend asked for. On ground whose faces are wider than the road (`ground_faces_m`), the land follows the road only roughly. If what a road ends at is later deleted, renamed or taken away, the road stays where it is and `world_state` names what is `gone`.

Caves and tunnels go into a hillside: `{"caves":[{"id":"den","from":[-34,3],"to":[-4,0],"width":5,"height":3.2,"room":11},{"id":"bore","from":[-34,40],"to":[33,31],"width":6,"height":4.2,"through":true}]}`. `from` is outside, at the foot of the slope. A road or path can end there. The way in is dug level, the cave starts where the hill is high enough for it, and its width and height are clear space: hollows only make it wider. The ground's mesh keeps every point. The faces across a mouth are marked and hidden by a modifier, *Cave mouths*, and the rock begins at the same points, so sculpting and paint on the ground stay and nothing gapes. If you sculpt right at a mouth, the next change moves the rock to meet the earth; if you had also carved the rock, it asks, and with `keep` the two no longer meet there. The plan refuses a cave with no hill to go into, with its mouth in water, with too little rock above it, or that runs into another one, and names the place. A sharp turn is made wider so its walls do not fold over, and the plan says how far that is from the place you gave; where there is no room to turn, it asks. `rough` 0 gives the smooth walls of a built tunnel. Not in it: caves that branch or join, shafts, free-standing overhangs and arches, water or dripstones inside, and lining for road tunnels. The edge where rock meets earth shows as a line.

A wood changes over the years: `{"ecology":[{"id":"wood","year":80,"start":"bare","clear":[{"year":60,"at":[15,-15],"radius":20}]}]}`. The trees and bushes of its `layers` (all, unless named) seed themselves, grow, shade each other and die, by how wet, warm and steep the land is. Birches fill open land first and oaks come through later. Every year from 0 to 500 can be shown first, and going back gives the same wood again. A tree keeps its place all its life, so one you moved stays there and grows on, and one you took out does not come back. `world_state` tells how many stood, came and died over the years. This is a model for pictures: its numbers were not checked against measured woods. Not in it: grass and flowers, rainfall that changes, and trees that react to one you moved.

Cars drive on the roads of a world: `{"traffic":[{"id":"cars","count":10,"signals":true}]}`. Each has its own trip: it comes in where a road ends at the edge of the land, keeps to its lane, holds its distance, slows down before bends, waits where roads meet until its way is free, turns, and leaves. With `signals` there are traffic lights, and queues form and clear. All of it is worked out for a whole `round` before anything is made, so no two cars touch, nobody waits for ever, and the pose depends on the time alone: any frame can be opened or rendered first. Wheels roll and steer, all four stand on the road and on arched bridges, and brake lights shine when a car slows. When fewer fit than you ask, the plan says how many and why. The group is `cars.ways`, one line for each car, `cars.body`, the shape all of them wear, which you can sculpt, paint or replace, and `cars.lights`. `world_state` gives `closest_m`, `longest_wait_s` and `ran_a_red_light`. A road narrower than two lanes is driven one way, and it is said. Not in it: overtaking, parking, people on foot (the `crowds` toolset has those), and noticing animals or objects you animate. Cars appear and vanish at the ends of roads, two lists cannot share a road, and roads that run on top of each other make one long crossing with long waits. For a single car you steer yourself there is the `vehicles` toolset.

Fish and birds live in a world: `{"animals":[{"id":"koi","kind":"fish","count":8,"size":0.6},{"id":"birds","kind":"bird","count":3,"on":["bridge"]}]}`. Each animal has its own closed way and its own pace. Fish keep their whole body under water and off the bed, birds take off, fly over what stands there, slow down and land on the same place, and their feet hold still until they leave. All of it is worked out for a whole `round` (60 seconds <!-- setting -->) before anything is made, so no two of the world's animals touch, and the pose depends on the time alone: any frame can be opened or rendered first. When there is no room for as many as you ask, you get fewer and the plan says why. A group is two objects: `koi.ways` holds one line for each animal, which you can bend in edit mode, and `koi.body` is the shape all of them wear, which you can sculpt, paint or replace. Changes by hand are kept as everywhere else. Bending a way by hand can lead a fish out of the water or into another: `world_state` gives `closest_m`. Not in it: animals that walk (the `crowds` toolset has those), landing on branches or on things that move, chasing or fleeing, and noticing objects you animate. The plants and things they keep clear of are measured on the ground's grid, so thin twigs can be brushed.

A whole place can change its look: `{"style":{"construction":"adobe","palette":"sand","density":0.3,"mood":"desert_noon"}}`. The four choices don't depend on each other. `construction` is how buildings are made (`joinery`, `timber_frame`, `stone`, `industrial`, `adobe`, `hull`), `palette` colors ground, leaves, stones and buildings (`moss`, `asphalt`, `sand`, `station`), `density` is how much of every layer of plants stands, also of layers given as a number of plants (more than fits at a layer's `spacing` is cut, and the reply says so), and `mood` fills in light and weather once (`clear_morning`, `golden_evening`, `dusk_after_rain`, `desert_noon`, `orbit`). Paths, the ground, the outline and storeys of houses, the layout of their rooms and which bay holds a door stay, and so do your own objects. One outline changes: an upper floor that hangs over the one below stands flush in `stone` and `adobe`, unless you gave `inset` yourself, because only a frame can carry it. Walls grow inwards, so rooms behind thicker walls get smaller, and windows take the form that belongs to the construction. A door at a corner can get narrower too; one that would be under 0.8 m is refused. The reply names the buildings whose rooms shrink, from how many square metres to how many, the doors that get narrower, the windows there is no space for and the furniture that no longer fits: up to six of each, and how many more there are. It also says when a construction does nothing, as on open walls or on a style that is built that way already. What you said about one building wins, and `"construction":"own"` leaves a building out. Taking the style away gives the first buildings, colors and plants back; the light and weather a mood brought stay until you change them. What somebody painted by hand stays too, also the moss on a stone, and where a new shape would drop it you are asked first. Limits: furniture is fitted anew where walls get thicker, so a bed can stand elsewhere in its room. In a file from an earlier version, new colors keep the shape of what stands; a part that this version makes with other faces is made again, the reply names it, and undo brings back the old one. Bricks, joints and seams are drawn by the materials; a GLB file can't hold them, which `export_model` says, and `surface_bake` turns them into pictures first. A construction is about the outside: only `hull` has an interior of its own, the others share beams, boards and fireplace. Lamps, benches, stalls and carts of a town keep their places, and wood and cobbles on its square turn to metal with `hull`; streets keep the ground of the palette. A mood puts the sun in the east in the morning and in the west in the evening, with north along +Y; say `light` with `direction` to turn it for your camera. It does not light any window: that is `lit` of a building. `hull` is a first version, with the furniture of a cottage in its rooms. A mood wets surfaces but no drops fall, and an open inner door can stand before a window that got wider.

Trees grow from a seed: `blossom` (cherry), `oak`, `maple`, `birch`, `broadleaf`, `pine` and `bush`, with `age` and `trunk` to shape them. Every leaf is a point on a twig, so branches can be cut in edit mode and stay cut, and the shared leaf or blossom can be edited once for all. `grass`, `flower`, `reed`, `fern`, `moss`, `litter` and `deadwood` cover the ground. `wild` lets the land decide where each kind grows, and `under` keeps a layer beneath the trees of another. `world_state` counts each layer by the kind of place it stands in. A tree in full blossom has about 3 million faces near the camera and about 45,000 far away. Nearness is measured from the scene's camera. A game file gets the far version.

An exact edit is about one control point, handle, vertex, object or setting. Blender gives points numbers, and a reversed curve or an added point hands those numbers out again. So a point is remembered by where it is and what is beside it, and an object by itself and not by its name. A note in the .blend holds what the edit wrote. When it is taken out, only its own part goes: if you dragged the same point since, your drag stays. If a point can't be told apart from another, the tool asks, and `exact_options` with `show` makes a numbered close-up of each candidate beside one picture of where they all are, and says in words where each one is, such as "on the left, at the top". One copy of a Geometry Nodes scatter can be edited too (`exact_find` with `copies`): it is moved, turned, scaled or hidden by one modifier with sliders, known by the place it stands at and the number Blender gives it, and no copy is made real. When the ground is nudged by less than a quarter of the way to the next copy, the edit goes along. If place and number point to different copies, as in a grid that was pushed along by one step or a scatter whose points were deleted and numbered again, nothing tells which one is meant, so the edit rests and touches nothing. `open_blend` and `exact_plan` without arguments say so, and the same request with a new address attaches it again. A copy that moves during the shot is refused. Limits: shapes with shape keys, linked files and settings with keys or drivers are refused, and points are those of the shape itself, not the ones a modifier makes. On a mesh that a rig or another modifier bends, the move is measured where the point is seen. To correct only the picture, give `picture` instead of a change: exposure, saturation or a tint inside a soft circle, at a pixel or around a target. It is one node with sliders at the end of the compositor, keyed to where the target was in each frame when it was planned. The plan names what else is inside the circle and in which frames the target is hidden. After the target or the camera moves, plan it again. `tests/picture_e2e.py` compares every pixel of three frames in a Blender without the add-on. `tests/exact_e2e.py` moves the tip of one antenna on one of four ships by a millimetre while an artist, played by a script, reverses, renames and reshapes it.

`tests/editable_e2e.py` plays the whole exchange on two scenes. The steps by hand run as a script in a Blender without the add-on, and another script reads the results. No artist has tried it yet. Limits: one level of land per world, bridges are straight from above, plants do not move in the wind yet, and where plants grow follows rules of thumb, not a measured ecology.

### buildings

**`buildings` toolset**: houses, temples, workshops and small towns that stay editable (enable with `toolsets {"enable":["buildings"]}`):

| Tool | What it does |
|---|---|
| `building_make` | Makes or changes one building from a short line: 12 styles, bays, floors, roof shape and curve, what fills each bay, colours. Send the same id with one setting to change it. |
| `town_make` | A street, crossroads, market square, farmyard or block of flats on uneven ground, with varied buildings, stalls, benches, lamps and fences. More houses leave the first ones in place. |
| `building_check` | Walks from the way in to every door, swings each door through its arc, looks through every opening, and names what hangs in the air or stands out of line. |

A temple of three bays becomes one of five with `{"id":"temple","bays":5}`. Buildings live inside an editable world, so `world_plan`, `world_state`, `world_own`, undo and the questions about handwork work on them too, and other parts of a world can stand beside them. A building can join the end of a bridge or the side of another one.

`tests/buildings_e2e.py` plays the change from three to five bays after a lantern was hung, a post repainted and a chair moved by a script in plain Blender; no artist has tried it yet. It ran on Linux with a CPU only. Limits: buildings are shells without rooms or furniture inside, floor plans are rectangles, a building stands on one level, and streets do not climb steps. For a city of thousands of simple blocks use `city_new`.

### layout

**`layout` toolset**: how a scene is put together, where things stand and what the camera sees (enable with `toolsets {"enable":["layout"]}`):

| Tool | What it does |
|---|---|
| `scene_tree` | Parents, collections, view layers, shared data, real sizes, and why something is not seen. Finds objects inside collection instances, however deep. |
| `scene_group` | Gives objects a new parent or collection without moving them or their keys, and shows only some of them in one view layer. |
| `arrange` | Sets things on a surface, upright or leaning, lines them up, spaces them evenly, or moves an origin. |
| `layout_check` | Names what floats, cuts into something, is too close or blocks a path, with the distance. |
| `frame_check` | Says for every camera and landmark: clear, out of the frame, hidden and by what, cut off, clipped or not rendered. Compares with a layout kept earlier. |
| `review_sheet` | One sheet from fixed cameras: finished, clay, wire, normals, UVs, crops beside an earlier review, and a strip of an animation. Names inside-out faces, missing pictures and loops that jump. |

The three checks and `scene_tree` change nothing, and the sheet puts the camera and the view back. On a large scene name the objects you care about: a check of a few is several times faster than a check of everything. Limits: a scene that was merged by material (all moss in one object) gives many true but unhelpful crossings, so name the objects that matter; a closed surface is needed to say that something is inside it; `viewport` pictures need an open Blender window, otherwise the sheet says it is a stand-in. The window was tested on a virtual screen, not on a Mac.

### space

For scenes from a ship's antenna to a galaxy, at true size. Blender keeps positions in single precision: 8 km from its origin the smallest step is about 1 mm, at 1,000 km it is 6 cm ([proof](PROOF.md#space)). Here every place has its true position in whole nanometers, kept in the server and saved in the .blend, and Blender gets what is left after the shot's origin has been taken off.

| Tool | What it does |
| --- | --- |
| `space_place` | A star, planet, port, ship or antenna tip: nested places with orbits, spins, latitude and longitude. Lengths such as `"1 mm"`, `"384400 km"`, `"1.2 au"`, `"4 ly"`. `move_by` is exact at any distance. |
| `space_origin` | Brings a place to Blender's origin, or changes the origin during a shot, between two frames and outside the shutter. |
| `space_fly` | A camera or a whole place through stops, from orbit to the ground, looking at one point. |
| `space_body` | The surface of a planet at true size, fine where the camera lands, and flat rings. |
| `space_info` | True positions, distances, what was moved by hand, and what rounding costs each camera in pixels. |

Objects hang from a place and keep their own numbers and keys, so your work on them is not rewritten when the origin moves. A place you move by hand in Blender keeps that move: its true position follows. Keys you changed on a place itself are never written over without asking.

Limits: turns are double precision, so a place light years from the one it shares with another is exact in position only where they are near each other. Flights are straight from stop to stop. Planets are smooth balls. A simulation must be baked after the origin is chosen. A picture as background does not turn with a spinning planet. ([proof](PROOF.md#space))

### surface

**`surface` toolset**: materials, baking and painting with image models (enable with `toolsets {"enable":["surface"]}`):

| Tool | What it does |
|---|---|
| `surface_material` | Up to 8 procedural layers from 30 presets or your own patterns, masked by worn edges, dirty corners, facing, height or noise; real-world sizes, micro grain, animated growth and evolving patterns |
| `surface_bake` | Any Principled material to base color, occlusion-roughness-metallic, normal, emission, height and alpha maps, or a detailed mesh onto a simple one |
| `surface_tile` | A photo or generated swatch to a seamless texture set |
| `surface_views` | Depth, normal, edge and inpainting pictures from all sides, one by one and as one sheet |
| `show_picture` | A still, numbered pictures or a movie on a new screen or on an object, playing at the right frame. With `replaces`, another file for a picture a material already uses |
| `surface_project` | Finished pictures back onto the mesh: checked against depth, matched in exposure, blended across views; `fill` adds only what is missing |
| `surface_check` | Renders the painted mesh from the same cameras and scores it against the pictures |

![One material over 60 frames: worn blue paint, spreading rust, settling snow](images/surface-growth.jpg)

![Top: six pictures from an open diffusion model. Bottom: the mesh painted with them, from angles no picture showed](images/surface-diffusion.jpg)

The second picture is Dreamshaper 8 (Stable Diffusion 1.5) with a depth ControlNet, run free on a 4-core CPU: the front first, then each side filled in with `surface_project` mode `fill`. The sides share one look, but not perfectly: `surface_check` passed only 2 of the 6 views at its default limits. This was one run with one model, kept as an example and not as a claim.

The pictures can come from any image model that follows a depth, normal or edge picture. `scripts/localpaint.py` runs that step on your own machine through ComfyUI or the diffusers library. `tests/surface.py` measures the projection with pictures whose right answer is known.

### interchange

**`interchange` toolset**: files other studios can open (enable with `toolsets {"enable":["interchange"]}`):

| Tool | What it does |
|---|---|
| `usd_export`, `usd_import`, `usd_info` | USD and USDZ out and in, with up axis, units, animation, materials, variants and missing files reported |
| `usd_compose` | A shot file that references assets, stacks layers and offers variants; assets in other units or up axes are turned and scaled to fit |
| `alembic_export`, `alembic_import` | Alembic caches with extra samples for motion blur |
| `exchange_check` | Compares every vertex and the camera in a USD or Alembic file with the scene, in millimeters |
| `view_layers`, `layers_render` | View layers, holdouts, overrides, passes, AOVs and light groups, rendered to multilayer EXR in ACEScg, ACES2065-1 or linear Rec.709 / Rec.2020 |
| `color_manage`, `color_info` | Display, view, look, exposure and working space; the names in Blender's OpenColorIO config or another studio's |
| `image_convert`, `lut_export` | Camera logs, ACES and display spaces, CDLs and client LUTs for images and sequences; the scene's look as a `.cube` |
| `color_config` | A color folder for a show: a client's LUTs and grades as views and looks in Blender and other OpenColorIO programs |
| `delivery_pack`, `delivery_check` | Versioned delivery folders with every linked file, checksums and a README for the receiver |
| `vdb_import` | Smoke, clouds or fire saved as OpenVDB by Houdini, EmberGen or a library, one file or a sequence, with a lit material |

How it is checked: [`tests/interchange.py`](../tests/interchange.py) reads each file in a second process with OpenUSD, OpenImageIO, OpenColorIO or a small Alembic reader of its own, never with this project's code. USD and Alembic poses match the scene within 0.1 mm, ACES conversions match matrices worked out from the published primaries within 0.2%, and light groups add up to the picture. A 65-point LUT of an AgX look is on average 0.14 of an 8-bit step from Blender's picture, and up to 6 steps off in very strong colors. Not tested: opening the files in Maya, Houdini, Nuke, Resolve or Unreal, HDR displays, and rendering these layers on a GPU. ([proof](PROOF.md#interchange))

### micro

**`micro` toolset**: worlds under the microscope (enable with `toolsets {"enable":["micro"]}`):

| Tool | What it does |
|---|---|
| `micro_stage` | True scale from ångströms to centimeters, camera, focus depth and scale bar, in five imaging looks: cinematic, electron microscope, fluorescence, brightfield, darkfield |
| `cell_new`, `tissue_new`, `cell_divide` | Cells with packed organelles (with or without a nucleus), up to 3,000 cells sharing walls, an embryo dividing to 64 cells |
| `virus_new`, `dna_new` | Icosahedral, corona and phage particles; a double helix that spells your sequence and unzips |
| `crystal_new`, `crystal_lattice` | 14 minerals or any cell, symmetry and faces, as single crystals, clusters or geodes; the atoms of 11 structures |
| `snowflake_new`, `fibre_new`, `branch_new` | Snow grown from vapour; weaves, knits, yarn, mats and hair; neurons, vessels, mycelium and coral |
| `pattern_grow` | Reaction-diffusion patterns as colour and relief, also on your own mesh, still or growing |
| `micro_grow`, `micro_swarm`, `micro_zoom` | Growth from nothing in the order it forms; up to 3,000 copies drifting, flowing or swimming; zooms at a constant rate |
| `micro_info` | Real sizes, open edges and counts |

The test suite measures the finished shapes against published values: the size, volume and area of a red blood cell, the angles of minerals, bond lengths, the helix of DNA, the protein counts of virus shells, and Einstein's law for Brownian motion. A dividing embryo keeps its volume on every frame it samples, all six arms of a snowflake are equal, and woven or knitted threads cross without touching. Each claim names the line that checks it in [`tests/claims/micro.json`](../tests/claims/micro.json). All of this ran on Linux with a CPU only, not yet on a Mac or a GPU. Limits: it is accurate geometry for pictures, not a scientific simulation; the looks are Blender shaders made for Cycles, so a GLB carries the plain colours; `micro_grow` plays in renders but not in a GLB.

### style

**`style` toolset**: any look as a saved recipe, matched to reference pictures and repeatable (enable with `toolsets {"enable":["style"]}`):

| Tool | What it does |
|---|---|
| `style_recipe` | Write or edit a recipe of 70 settings from a look, plain words or exact values, with revisions |
| `style_apply` | Put it on any scene: light, restyled copies of the materials, lines, brush, print dots, paper, grade, held poses. Clearing brings the scene back exactly |
| `style_measure` | How close two looks are, in total and for eight parts, with sentences saying what to change |
| `style_match` | Render, measure, adjust, stop at a target or limit. No randomness, every step logged |
| `style_replay` | Render logged steps again and compare every pixel |
| `style_brief` | Prompt, palette, seed and styled start frame for an image or video model |
| `style_info` | Looks, words, settings, saved recipes |

![Reference and matched scene, side by side, for nine looks](images/style-matching.jpg)

Each pair is a reference and one Blender scene matched to it, with the measured closeness of the look before and after (50% is as different as two unrelated looks, 100% is the same). The first five references are recipes hidden from the tool and rendered in another scene; they came out at 80 to 87%. The last four are pictures from an open image model; they came out at 73 to 82%. These nine closeness numbers are from one earlier run and are [not among the recorded runs](PROOF.md#what-is-not-proven). The number is not the whole truth: the night street scored 81% with pale outlines the photo does not have. Naming the look (`"look":"noir"`) limits the search to that look.

### editorial

**`editorial` toolset**: edits to and from other editing programs, and subtitles (enable with `toolsets {"enable":["editorial"]}`):

| Tool | What it does |
|---|---|
| `edit_export` | The sequencer's edit as OpenTimelineIO (`.otio`) or CMX 3600 EDL: cuts, dissolves and fades, constant speeds and reverse, markers, sound, and the timecode stored inside the media. Can render the 3D scenes in the edit to ProRes with handles. Names whatever does not fit |
| `edit_import` | An `.otio` or `.edl` file as a new scene with an editable cut. Finds media by path or name inside the workspace; missing clips keep their place |
| `edit_info` | What is in a timeline file, and which media is missing, before importing it |
| `edit_check` | Compares a timeline file with the edit on every frame of every track, and says where they part |
| `subtitles_import` | SubRip (`.srt`) or WebVTT (`.vtt`) into text strips, timed to the frame |
| `subtitles_export` | Text strips to `.srt` or `.vtt`, with a list of lines that are too long, too fast or too short to read |

`tests/editorial.py` cuts footage whose frames carry their own number, sends the edit out and back, renders both and compares every picture. The files are also read by separate readers written for the test and by the official OpenTimelineIO library. **They have not been opened in Premiere Pro, DaVinci Resolve or Avid Media Composer**, so do one test import before you depend on it. Constant speeds are exact in the file; at fractional speeds Blender itself may draw a neighboring frame. Speed ramps, grades and effects stay in Blender, and AAF and Final Cut XML are not supported.

### matter

**`matter` toolset**: natural motion for 48 organic and inorganic materials (enable with `toolsets {"enable":["matter"]}`):

| Tool | What it does |
|---|---|
| `matter` | Says what an object is made of: real density, stiffness, friction, bounce, damping and a look. Decides how it moves: solid, soft, sheet, strand, plant, grains or still |
| `forces` | One set of forces for everything: gravity (eight places or your own, also changing over time), air, gusty wind, a spinning room or station, still water |
| `matter_bake` | Simulates all of it together and writes plain keys and shape keys, with a report of masses, hits, speeds and warnings. The same scene gives the same motion |
| `gyroscope` | Measures g-force, spin and felt down of anything animated, checks a jump or fall against gravity, and can add an empty that stays level |
| `matter_info` | The materials with their numbers, and what is set in this scene |

![Balls of six materials, cloth, soft bodies, grains, wind, and a gyroscope with a chain, all from the matter toolset](images/matter.jpg)

`tests/matter_blender.py` checks the motion against textbook formulas: free fall, bounce, friction on a slope, rolling, pendulum and gyroscope periods, terminal speed, floating depth, cloth droop, squash, and the slope of a sand heap. Approximate: material values are typical ones, air drag is an estimate, plants do not collide, sheets and soft bodies do not float, and grains are not exported to GLB. Tested in Blender 5.3 as a Python module on Linux, without a GPU; not yet on a Mac.

### advanced

**`advanced` toolset**: the rest of Blender, type-checked, still without raw Python (enable with `toolsets {"enable":["advanced"]}`):

| Tool | What it does |
|---|---|
| `describe` | Reads any setting on an addressed target (`scene/render`, `objects/Cube/modifiers/Bevel`, `materials/Red/node_tree/nodes/...`), with types, ranges and enum options on request; lists modifier, constraint, node, socket and operator types; shows a node's sockets or an operator's settings |
| `set_props` | Sets any settings on a target, all or nothing, checked against Blender's own types, ranges and enum names; links data with `{"ref":"objects/Name"}` |
| `modifier` | Any of Blender's modifiers with settings; Geometry Nodes with a node group and named inputs; removed again if a setting is wrong |
| `constraint` | Any object or bone constraint with settings |
| `node_graph` | Builds or edits shader, geometry, compositor and texture node graphs and group sockets in one call; built on a copy and swapped in only when every node and link works |
| `run_op` | Runs an allowlisted Blender operator (mesh, uv, curve, armature, pose, anim, sculpt, paint, particle, physics, sequencer, clip, mask, node, transform, ...) in the right mode on the objects you name; meshes are restored if it fails |

What it refuses, by design: settings that hold file paths, driver expressions or scripts; text, library, preference and window-manager data; node types that run scripts (OSL) or read or write files; operators for files, scripts, add-ons, preferences, the UI and drivers; whole-number settings past Blender's normal range unless `beyond_soft` is set (huge segment or level counts can exhaust memory). Only Blender's typed data (RNA) is reachable, never Python attributes or functions.

Render drawings with `render` (pass `look: "standard"` for exact flat colors) or turn them into a sprite sheet with `render_sprites` (`directions: 1`, `elevation_deg: 0`).

## Spending few tokens

- **Short replies.** Results are compact JSON text, floats rounded to 4 decimals, paths shown relative to the workspace. `structuredContent` (which repeats the same data) is off unless you pass `--structured`.
- **`batch`.** Up to 64 tool calls in one round trip, one short line per step, stopping at the first error unless `stop_on_error` is false.
- **`toolsets`.** Only enabled toolsets appear in `tools/list`. New areas (Grease Pencil, sculpting, VFX, video editing) ship as toolsets you switch on when you need them; the server sends `notifications/tools/list_changed` when the list changes.
- **Small previews.** `render` with `return_image` shows the model a downscaled copy (`preview_size`, default 384 px on the longest side) while the full-size PNG stays in the workspace. <!-- setting -->

## Works with small models

A list of a hundred tools is more than a small model can hold. This server also works with a small model on your own computer. Nothing here calls a model: these are plain functions any MCP client can use.

- **Six tools that reach all the rest.** `serve --compact` lists `find_tools`, `run_tool`, `guide`, `list_objects`, `scene_check` and `render`. The model searches in everyday words ("make the flag wave in the wind"), gets the matching tools with their arguments, and runs one by name.
- **Safe argument repair.** Small models slip: a color as `"#ff0000"`, a list as text, `colour` for `base_color`. The server fixes a slip only when there is one possible meaning, says in the reply what it changed, and never touches valid arguments. Anything that would need a guess is refused, with "did you mean" and the full list of arguments.
- **One change asked for, one change made.** Settings a call does not mention stay as they are, and the reply lists what changed, from what to what. What an artist has locked in Blender is not moved. A test asks every setting tool for one setting at a time and fails when anything else moves ([checked](PROOF.md#reliability)).
- **No sums to place things.** `add_primitive` and `transform` take `"on": "ground"` or `"on": "Table"` and set the exact height from the real surface, turned or curved. `bottom` puts an object at a height, and `move_by` moves it by meters in the world, whatever its parent does. Replies give the object's size, bottom and top, and name anything else that decides where it is.
- **Eyes for models without vision.** `scene_check` measures the picture: which objects are in frame and how large, what hides them, what floats or cuts into something else, and whether it is too dark or blown out. It says what to fix.
- **The skills work in every client.** All skills and roles from the Claude Code plugin are served as MCP prompts and resources, and through the `guide` tool for clients that have neither.

**How well it works.** [`bench/models.py`](../bench/models.py) gives a model 20 small jobs, such as "Move the Vase so it stands on the Table", and measures the Blender scene afterwards. Three free models ran on four processor cores, one try per job. "Before" is this server without the features above:

| Model | All 20 jobs: before | with `--compact` | 12 jobs we tuned on | 8 jobs we did not |
|---|---|---|---|---|
| Granite 4 Tiny | 4 | 8 | 2, then 5 | 2, then 3 |
| Qwen3-4B | 4 | 6 | 2, then 3 | 2, then 3 |
| gpt-oss 20B | 9 | 14 | 4, then 10 | 5, then 4 |
| Together | 17 of 60 | 28 of 60 | 8, then 18 of 36 | 9, then 10 of 24 |

**Read the last column first.** On the 8 jobs we had not looked at while building, the gain is one job, which could be luck. The sure gain is that the model reads about half as much text: 2,800 tokens in the last request on average, against 5,900. The smallest models still fail most jobs, so check their work. Every run is in [`bench/results`](../bench/results).

**One repeat on a Mac.** gpt-oss 20B did the same jobs with `--compact` again, once, on an Apple M5 Pro through Ollama, and passed 15 of 20. It won two jobs it had lost (spin, sprites) and lost one it had won (falls). One job more on one try is chance, not progress. It still failed fence, falls, hole, drape and light-mesh. This is [`gpt-oss-20b-compact-mac.json`](../bench/results/gpt-oss-20b-compact-mac.json).

To measure your own model, start any OpenAI-compatible server (llama.cpp, Ollama, LM Studio, vLLM or a hosted one) and run `python3 bench/models.py --help`.

**Finding a tool.** `find_tools` is checked with requests it was not built on: another model (Qwen3-4B) wrote one per tool from the descriptions, and the vague ones were kept. [How often the right tool is among its first five answers](PROOF.md#any-model).

## Impossible geometry

AI video models draw a paradox from memory, so it drifts from frame to frame. In the [Impossible Videos benchmark](https://arxiv.org/abs/2503.14378), the best model tested produced a good impossible video for 37.3% of its prompts. The `impossible` toolset takes the other road: it solves the geometry, builds it as real Blender meshes, and measures that the illusion holds before anything is rendered or sent to a model.

| | |
|---|---|
| ![Impossible triangle with a moving camera](images/impossible-orbit.gif) | ![Endless staircase](images/impossible-stairs.gif) |
| **It stays impossible while the camera moves.** The beam lengths are solved again on every frame, and a bead travels round the loop | **A staircase that only climbs.** The ball never steps down and is back where it started. No cut, no compositing |
| ![Mirror object](images/impossible-mirror.gif) | ![Portal](images/impossible-portal.gif) |
| **One solid, two shapes.** The tube is round to you and a diamond in the mirror. Turn it halfway and they swap, very nearly | **Bigger on the inside.** The hall behind the door is three times larger than the door says, and a ball rolls through |
| ![Sphere eversion](images/impossible-eversion.gif) | ![24-cell and Hopf fibration](images/impossible-hyper.gif) |
| **A sphere turned inside out** with no tear or crease (it may pass through itself) | **Four dimensions.** A 24-cell and the Hopf fibration, turning in 4D |

**How the triangle works.** A real chain of beams can't close, so there is a join where the near end and the far end only line up in the picture. The solver picks beam lengths so that one trip round the loop moves you exactly along the line of sight, then cuts the chain with a plane through the camera, which is seen edge-on and so has no width. The proof is a test: move the join somewhere else and the picture must not change. Two staircases with different joins give [the same picture](PROOF.md#impossible).

**With an AI video model.** Depth maps reveal the real, broken shape, so `handoff_pack` warns when you ask for depth or edges of an impossible object. Send the beauty frames and normals instead. The [`impossible-geometry`](../skills/impossible-geometry/SKILL.md) skill has the whole recipe. This last step has not been tried on a paid model yet.

**Limits.** Impossible and mirror objects are solved for one camera, so build them again if the camera changes. Depth of field, fog and cast shadows can give a join away. Portals need Cycles and must stay still. An actor on a loop must fit clear of the join, and the tool says when it doesn't.

## Two-way bridge to AI video models

The `handoff` toolset connects Blender previs to image and video models (Higgsfield, Seedance, Veo, Kling, Runway, Luma, and open models such as LTX, Wan VACE and Cosmos Transfer) in both directions, without the server ever touching the network:

- **`handoff_pack`** renders a shot's conditioning pack into `handoff/<shot>/`: start and end frames, clay frames, 16-bit inverse depth, camera-space normals, structure edges, an OpenPose-style skeleton from armatures, the exact camera per frame (intrinsics, OpenCV and Blender extrinsics) and, with `sequence`, control videos. `handoff.json` lists every file with its SHA-256 and gives the camera move in words with magnitudes ("steady push in (2.52 m)") for the prompt. Quality tiers `draft`, `standard`, `hero` and `cinema` go from 960 px EEVEE to 4K Cycles with metric depth. <!-- setting -->
- **`plate_ingest`** brings the generated clip back as numbered frames and a movie clip, conforms the scene, and compares aspect, fps and duration with the pack.
- **`continuity_check`** measures drift: how much of the previs structure the plate kept (chance-corrected), framing shift, SSIM and colour against the beauty frame. It returns pass, warn or fail and recommends reusing the Blender camera for compositing, or solving one.

- **Free local generation.** `scripts/localgen.py` turns a pack into a plate with an open-weights model on your own machine: LTX-2.5 on Apple Silicon through MLX (first and last frame, or a depth, edges or pose control video through an IC-LoRA), or any ComfyUI workflow you run (Wan 2.2 VACE-Fun and others), or with no GPU at all through Lightricks' LTX-2.5 Space on free Hugging Face ZeroGPU. No credits; the server itself still has no network code.

A faithful plate passes, and the same set filmed from another camera fails ([measured values](PROOF.md#handoff)). The [`ai-video-handoff`](../skills/ai-video-handoff/SKILL.md) skill and its [model reference](../skills/ai-video-handoff/reference.md) say which files each model takes, and the plugin's hook asks before any paid generation call.

## Precision modeling

The `precision` toolset builds hard-surface and CAD parts inside the server, without starting Blender: exact booleans, bevels by edge group, shells, hole patterns in one cut, revolves, sweeps, gears and threads, with a watertightness check after every statement and an automatic rollback when a script would break it. The kernel is an in-tree fork of [Sculta](https://github.com/wrong-nebula/sculta) (GPL-3.0-or-later, see [crates/NOTICE.md](../crates/NOTICE.md)).

- **`precise_model`** runs a script (`flange = box(4, 2, 0.4) | cut(cyl(0.25, 1), at=[(1.4,0.5,0),(-1.4,0.5,0)])`) and replies with each part's counts, watertightness, genus, volume and bounds, plus lint findings. `preview` returns an image at once; `place` puts the parts in Blender.
- **`precise_inspect`** gives scene facts, one part's recognized features (holes, bosses, planes) or a full assembly lint (overlaps, floating parts, slivers).
- **`precise_tx`** checkpoints, rolls back, undoes or resets.
- **`precise_export`** writes `.glb .obj .stl .3mf .step`, a dimensioned `.svg` drawing or a `.png` preview inside the workspace.
- **`precise_place`** puts parts into the Blender scene as meshes. Placing again replaces the geometry and keeps the object's materials, so shape and shading can be iterated separately.

Two runs of one script give the same file, byte for byte, and a part with a pattern of holes is built faster than with Blender's own booleans ([proof](PROOF.md#precision)). Script loads can only read mesh files inside the workspace, never hidden files, and the kernel never starts processes or opens sockets. The [`hard-surface-precision`](../skills/hard-surface-precision/SKILL.md) skill shows the workflow.

## What an export gives each engine

`export_model` writes `crate.glb` and `crate.asset.json`. The manifest (`bgmcp.asset/1`) holds SHA-256 checksums, triangle and material counts, bounds in glTF space, a budget verdict (`phone`, `web` or `desktop`), and `review: "pending"`, so your game can require a person's approval before shipping an asset.

- **three.js**: `new GLTFLoader().load('crate.glb', ...)`. Collider hints arrive in `object.userData.collider`; keyframes arrive as `gltf.animations`.
- **Bevy**: `asset_server.load(GltfAssetLabel::Scene(0).from_asset("crate.glb"))`. Hints arrive as `GltfExtras`.
- **Godot** (not tested yet): drop the `.glb` into the project. Hints should arrive as node metadata.

**Renders show more than glTF can carry.** Base color, metallic, roughness, emission, alpha and transmission export. Dispersion, thin film, thin wall, coat and sheen only show in Blender renders and sprite atlases; the GLB leaves them out, so game engines will not show them.

`render_sprites` writes `hero.png` (atlas), `hero.json` (Phaser JSON-hash atlas) and `hero.asset.json` with the grid and per-animation frame ranges:

- **Phaser**: `this.load.atlas('hero', 'hero.png', 'hero.json')`, then build animations from `sprite.animations.<name>.frames`.
- **Bevy**: `TextureAtlasLayout::from_grid(UVec2::splat(frame_size), columns, rows, None, None)`, with animation indices `grid_first..=grid_last`.
