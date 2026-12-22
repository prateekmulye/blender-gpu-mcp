# What the tool covers in Blender 5.3.0

This page is written by `scripts/coverage.py` from runs in real Blender. Do not edit it by hand:
`scripts/check.sh` fails if it says anything the runs do not.

| | Proven | In an open pull request | Missing | Total | Proven share |
|---|---|---|---|---|---|
| Professional tasks, by workspace (below) | 203 | 17 | 32 | 255 | 80% |
| Blender's own toolbar buttons | 153 | 0 | 78 | 231 | 66% |
| Blender's own brush types | 14 | 0 | 66 | 80 | 18% |
| Nodes, modifiers, constraints, strips and object types | 719 | 0 | 9 | 728 | 99% |

- The list of buttons, brushes, nodes and operators was read from Blender, not typed by hand. The list of professional
  tasks was written by us, so its share depends on what we thought to list. The other three rows do not.
- A task is proven when a test does it through the server and measures the result in Blender.
- A toolbar button counts when a tool reaches the same result. The tool does not press the button.
- Blender 5.3.0 has 2,552 operators. 1,799 are open to the tool; the rest touch files, scripts, settings or
  windows. Tried once each on a small test scene, 1,091 worked, 357 had nothing to do there, 105 gave an error,
  and 246 did not fit the scene or are refused because they crash Blender when nothing is on screen.

## By workspace

| Workspace | Proven | In a pull request | Missing | Proven share |
|---|---|---|---|---|
| Layout | 22 | 4 | 3 | 76% |
| Modeling | 36 | 1 | 0 | 97% |
| UV Editing | 9 | 1 | 3 | 69% |
| Sculpting | 19 | 0 | 3 | 86% |
| Texture Paint | 5 | 3 | 2 | 50% |
| Shading | 10 | 1 | 1 | 83% |
| Animation | 28 | 1 | 2 | 90% |
| Rendering | 11 | 2 | 1 | 79% |
| Compositing | 6 | 1 | 1 | 75% |
| Geometry Nodes | 7 | 0 | 1 | 88% |
| Scripting | 6 | 0 | 1 | 86% |
| Grease Pencil | 12 | 0 | 5 | 71% |
| Video Editing | 15 | 0 | 1 | 94% |
| Motion Tracking | 10 | 1 | 1 | 83% |
| Masking | 6 | 0 | 1 | 86% |
| Physics and hair | 10 | 2 | 2 | 71% |

### Layout

- [x] Add primitives: cube, spheres, cylinder, cone, plane, torus (`add_primitive`, `mesh_info`; tests/workspaces.py)
- [x] Add a sphere made of quads (`add_primitive`, `modifier`, `mesh_info`; tests/workspaces.py)
- [x] Move, rotate and scale by exact numbers (`add_primitive`, `transform`, `mesh_info`; tests/workspaces.py)
- [x] Stand one object on another (`add_primitive`, `transform`, `mesh_info`; tests/workspaces.py)
- [x] Line up objects along an axis (`add_primitive`, `run_op`; tests/workspaces.py)
- [x] Scatter positions and turns at random (`add_primitive`, `run_op`; tests/workspaces.py)
- [x] Mirror an object (`add_primitive`, `run_op`; tests/workspaces.py)
- [x] Duplicate, linked or independent (`add_primitive`, `run_op`; tests/workspaces.py)
- [x] Parent objects and keep them in place (`add_primitive`, `run_op`, `transform`, `mesh_info`; tests/workspaces.py)
- [x] Move an object's origin (`add_primitive`, `set_props`, `run_op`, `mesh_info`; tests/workspaces.py)
- [x] Apply rotation and scale (`add_primitive`, `transform`, `mesh_info`; tests/workspaces.py)
- [x] Sort objects into collections and hide a collection (`add_primitive`, `run_op`, `set_props`; tests/workspaces.py)
- [x] Place many copies of a collection as instances (`add_primitive`, `run_op`, `set_props`; tests/workspaces.py)
- [x] Hide objects from the view or the render (`add_primitive`, `set_props`; tests/workspaces.py)
- [x] Lock an object against moving (`add_primitive`, `set_props`; tests/workspaces.py)
- [x] Rename objects and data (`add_primitive`, `set_props`; tests/workspaces.py)
- [x] Add cameras and lights and aim them (`add_primitive`, `set_camera`, `light_rig`, `scene_check`; tests/workspaces.py)
- [x] Join and separate objects (`add_primitive`, `join_objects`, `run_op`; tests/workspaces.py)
- [x] Save a restore point and go back to it (`add_primitive`, `checkpoint`, `delete_object`; tests/workspaces.py)
- [x] Measure sizes and distances (`add_primitive`, `mesh_info`; tests/workspaces.py)
- [x] Pick things to work on by rule or name instead of pointing (`add_primitive`, `mesh_edit`, `mesh_info`; tests/workspaces.py)
- [x] Publish an asset and reuse it by version (`add_primitive`, `run_op`, `save_blend`, `asset_publish`, `asset_link`; tests/workspaces.py)
- [ ] In pull request #86: Scatter thousands of objects by rule, with no overlaps (`scatter`)
- [ ] In pull request #86: Build cities, roads and terrain (`terrain_new`)
- [ ] In pull request #89: Keep one shot's layers apart with view layers (`view_layers`)
- [ ] In pull request #89: Bring in and write USD and Alembic scenes (`usd_import`)
- [ ] **Missing:** Draw notes over the view. Notes are for people pointing at things on screen. An AI model writes notes with the project tool instead.
- [ ] **Missing:** Browse and drag assets from Blender's asset library. Asset operators load other .blend files, so they are off. asset_publish and asset_link cover a studio's own assets.
- [ ] **Missing:** Arrange windows, panels and viewport shading. The tool has no screen. scene_check and render show the scene instead.

### Modeling

- [x] Add primitives inside edit mode (`add_primitive`, `mesh_info`, `run_op`; tests/workspaces.py)
- [x] Move, rotate and scale faces, edges and points (`add_primitive`, `mesh_edit`, `mesh_info`; tests/workspaces.py)
- [x] Extrude faces along their normals, together or one by one (`add_primitive`, `mesh_edit`, `mesh_info`; tests/workspaces.py)
- [x] Extrude and clean up the walls in between (manifold) (`add_primitive`, `mesh_edit`, `run_op`, `mesh_info`; tests/workspaces.py)
- [x] Inset faces (`add_primitive`, `mesh_edit`, `mesh_info`; tests/workspaces.py)
- [x] Bevel edges and points (`add_primitive`, `mesh_edit`, `mesh_info`; tests/workspaces.py)
- [x] Cut loops around a shape (`add_primitive`, `mesh_edit`, `mesh_info`; tests/workspaces.py)
- [x] Add loops on both sides of an edge (`add_primitive`, `mesh_edit`, `mesh_info`, `run_op`; tests/workspaces.py)
- [x] Cut a straight line through a shape (`add_primitive`, `mesh_edit`, `mesh_info`; tests/workspaces.py)
- [x] Cut any drawn outline into a surface (`add_primitive`, `transform`, `join_objects`, `mesh_edit`, `run_op`, `mesh_info`; tests/workspaces.py)
- [x] Slide edges and points along the surface (`add_primitive`, `mesh_edit`, `run_op`, `mesh_info`; tests/workspaces.py)
- [x] Spin a profile into a turned shape (`mesh_from_data`, `mesh_edit`, `mesh_info`; tests/workspaces.py)
- [x] Rip a mesh open (`add_primitive`, `mesh_edit`, `mesh_info`, `run_op`; tests/workspaces.py)
- [x] Shear (`add_primitive`, `run_op`; tests/workspaces.py)
- [x] Pull points into a ball (`add_primitive`, `run_op`; tests/workspaces.py)
- [x] Roughen with random offsets (`add_primitive`, `run_op`; tests/workspaces.py)
- [x] Shrink or fatten along normals (`add_primitive`, `run_op`; tests/workspaces.py)
- [x] Push or pull towards the middle (`add_primitive`, `run_op`; tests/workspaces.py)
- [x] Smooth a shape (`add_primitive`, `run_op`; tests/workspaces.py)
- [x] Build a surface point by point (retopology) (`mesh_from_data`, `modifier`, `mesh_info`; tests/workspaces.py)
- [x] Bridge, fill and grid-fill holes (`add_primitive`, `mesh_edit`, `run_op`, `mesh_info`; tests/workspaces.py)
- [x] Cut, join and intersect solids (`add_primitive`, `transform`, `boolean`, `mesh_info`; tests/workspaces.py)
- [x] Find and fix bad geometry (`mesh_from_data`, `mesh_edit`, `mesh_info`; tests/workspaces.py)
- [x] Stack modifiers without changing the mesh (`add_primitive`, `modifier`, `mesh_info`; tests/workspaces.py)
- [x] Wrap a clean mesh over a dense one (`add_primitive`, `modifier`, `mesh_info`; tests/workspaces.py)
- [x] Set creases, bevel weights, sharp edges and custom normals (`add_primitive`, `run_op`, `modifier`, `mesh_info`; tests/workspaces.py)
- [x] Draw and extend curves (`curve_new`, `run_op`; tests/workspaces.py)
- [x] Move, rotate, scale and shear curve points (`curve_new`, `run_op`; tests/workspaces.py)
- [x] Set curve thickness and twist (`curve_new`, `run_op`; tests/workspaces.py)
- [x] Edit NURBS surfaces (`run_op`; tests/workspaces.py)
- [x] Model with metaballs that melt together (`run_op`, `set_props`, `convert`; tests/workspaces.py)
- [x] Bend a shape with a lattice cage (`add_primitive`, `run_op`, `set_props`, `modifier`; tests/workspaces.py)
- [x] Edit point clouds (`run_op`; tests/workspaces.py)
- [x] Write and shape 3D text (`text_new`, `convert`, `mesh_info`; tests/workspaces.py)
- [x] Remesh and retopologize to clean quads (`add_primitive`, `sculpt_prepare`, `mesh_info`; tests/workspaces.py)
- [x] Make low-poly versions at a triangle budget (`add_primitive`, `sculpt_lowpoly`, `mesh_info`; tests/workspaces.py)
- [ ] In pull request #79: Hard-surface CAD parts with exact edges (`precision toolset`)

### UV Editing

- [x] Unwrap along seams (`add_primitive`, `mesh_edit`, `uv_unwrap`, `uv_info`; tests/workspaces.py)
- [x] Unwrap automatically and pack (`add_primitive`, `uv_unwrap`, `uv_info`; tests/workspaces.py)
- [x] Project from a cube, cylinder, sphere or lightmap (`add_primitive`, `uv_unwrap`; tests/workspaces.py)
- [x] Move, rotate and scale UVs (`add_primitive`, `uv_unwrap`, `run_op`; tests/workspaces.py)
- [x] Relax stretched UVs (`add_primitive`, `uv_unwrap`, `run_op`; tests/workspaces.py)
- [x] Pin, align, straighten and weld UVs (`add_primitive`, `uv_unwrap`, `run_op`; tests/workspaces.py)
- [x] Make every island the same texel density (`add_primitive`, `uv_unwrap`, `uv_info`; tests/workspaces.py)
- [x] Check stretching with a checker picture (`add_primitive`, `uv_unwrap`, `uv_checker`, `set_camera`, `set_world`, `render`; tests/workspaces.py)
- [x] Keep several UV maps on one mesh (`add_primitive`, `uv_unwrap`; tests/workspaces.py)
- [ ] In pull request #88: Tile pictures without visible seams (`surface_tile`)
- [ ] **Missing:** Tear UV islands apart. Blender's rip works from the mouse position.
- [ ] **Missing:** Push and pinch UVs with a brush. Needs a brush stroke in the UV editor.
- [ ] **Missing:** Spread islands over several tiles (UDIM). No tool makes or paints UDIM pictures.

### Sculpting

- [x] Sculpt with the draw brush (`add_primitive`, `sculpt_prepare`, `mesh_info`, `sculpt_stroke`; tests/workspaces.py)
- [x] Sculpt with the clay brush (`add_primitive`, `sculpt_prepare`, `mesh_info`, `sculpt_stroke`; tests/workspaces.py)
- [x] Sculpt with the inflate brush (`add_primitive`, `sculpt_prepare`, `mesh_info`, `sculpt_stroke`; tests/workspaces.py)
- [x] Sculpt with the smooth brush (`add_primitive`, `sculpt_prepare`, `sculpt_stroke`, `mesh_info`; tests/workspaces.py)
- [x] Sculpt with the flatten brush (`add_primitive`, `sculpt_prepare`, `sculpt_stroke`, `mesh_info`; tests/workspaces.py)
- [x] Sculpt with the pinch brush (`add_primitive`, `sculpt_prepare`, `mesh_info`, `sculpt_stroke`; tests/workspaces.py)
- [x] Sculpt with the crease brush (`add_primitive`, `sculpt_prepare`, `mesh_info`, `sculpt_stroke`; tests/workspaces.py)
- [x] Sculpt with the grab brush (`add_primitive`, `sculpt_prepare`, `mesh_info`, `sculpt_stroke`; tests/workspaces.py)
- [x] Sculpt both sides at once (`add_primitive`, `sculpt_prepare`, `sculpt_stroke`, `mesh_info`; tests/workspaces.py)
- [x] Move, rotate and scale while sculpting (`add_primitive`, `sculpt_prepare`, `transform`, `mesh_info`; tests/workspaces.py)
- [x] Filter the whole surface: inflate, smooth, relax, sharpen, noise (`add_primitive`, `sculpt_prepare`, `run_op`; tests/workspaces.py)
- [x] Mask by dents, flood fill, grow and blur the mask (`add_primitive`, `sculpt_prepare`, `run_op`; tests/workspaces.py)
- [x] Split the surface into face sets (`add_primitive`, `sculpt_prepare`, `run_op`; tests/workspaces.py)
- [x] Mirror a sculpt onto the other side (`add_primitive`, `sculpt_prepare`, `sculpt_stroke`, `run_op`, `mesh_info`; tests/workspaces.py)
- [x] Rebuild an even mesh for more detail (`add_primitive`, `sculpt_prepare`, `mesh_info`; tests/workspaces.py)
- [x] Work in levels of detail (multires) (`add_primitive`, `modifier`, `run_op`; tests/workspaces.py)
- [x] Add procedural skin, rock or fabric detail (`add_primitive`, `sculpt_prepare`, `sculpt_detail`; tests/workspaces.py)
- [x] Add base shapes to a sculpt (`add_primitive`, `sculpt_prepare`, `join_objects`, `mesh_info`; tests/workspaces.py)
- [x] Bake sculpted detail into a normal map (`add_primitive`, `sculpt_prepare`, `sculpt_lowpoly`, `bake_normals`; tests/workspaces.py)
- [ ] **Missing:** Use Blender's other sculpt brushes: clay strips, snake hook, pose, cloth, layer, scrape, elastic and 17 more. The tool has its own eight brushes. Blender's own strokes do run with nothing on screen once an undo step exists, so a brush tool can be built.
- [ ] **Missing:** Mask, hide, trim or group with a box, lasso or line. Needs a shape drawn over the view.
- [ ] **Missing:** Filter cloth or colour over the whole sculpt. Not tried with a result we could measure yet.

### Texture Paint

- [x] Fill a mesh with vertex colour (`add_primitive`, `run_op`, `set_props`; tests/workspaces.py)
- [x] Darken dents and corners with vertex colour (`add_primitive`, `run_op`; tests/workspaces.py)
- [x] Smooth, invert and correct vertex colour (`add_primitive`, `run_op`, `set_props`; tests/workspaces.py)
- [x] Bake a material's look into a picture on the model (`add_primitive`, `bake_normals`; tests/workspaces.py)
- [x] Use a picture as a texture on a model (`add_primitive`, `set_camera`, `render`, `uv_unwrap`, `uv_checker`; tests/workspaces.py)
- [ ] In pull request #88: Paint a model by projecting pictures from an image model (`surface_project`)
- [ ] In pull request #88: Add wear, dirt and growth in layers (`surface_material`)
- [ ] In pull request #88: Bake every map a game engine needs (`surface_bake`)
- [ ] **Missing:** Paint on the model with a brush: draw, soften, smear, clone, fill, mask. No brush tool yet. Blender's vertex and weight strokes run with nothing on screen, so one can be built; strokes on a picture still need a test.
- [ ] **Missing:** Paint with layers, stencils and textures. Needs the brush tool first.

### Shading

- [x] Make metal, glass, skin, cloth and glowing materials (`add_primitive`, `set_material`, `set_props`; tests/workspaces.py)
- [x] Build a node material from scratch (`add_primitive`, `node_graph`; tests/workspaces.py)
- [x] Cut and mute links and nodes (`add_primitive`, `set_material`, `set_props`, `node_graph`; tests/workspaces.py)
- [x] Group nodes and reuse the group (`add_primitive`, `set_material`, `run_op`; tests/workspaces.py)
- [x] Give parts of one mesh different materials (`add_primitive`, `set_material`, `run_op`, `set_props`, `mesh_edit`; tests/workspaces.py)
- [x] Light a scene with a picture of the sky, a physical sky or a colour (`world_sky`; tests/workspaces.py)
- [x] Shape light with nodes, colour temperature and light linking (`add_primitive`, `add_light`, `set_props`, `run_op`; tests/workspaces.py)
- [x] Displace and bump surfaces (`add_primitive`, `node_graph`, `set_props`; tests/workspaces.py)
- [x] Fill a space with fog or smoke shading (`add_primitive`, `node_graph`, `run_op`, `set_props`, `set_camera`, `set_world`, `render`; tests/workspaces.py)
- [x] Animate a material (`add_primitive`, `set_material`, `animate`, `set_props`; tests/workspaces.py)
- [ ] In pull request #88: Ready-made layered materials: rust, moss, snow, dust (`surface_material`)
- [ ] **Missing:** Write shaders in code (OSL). Off on purpose: script nodes run code.

### Animation

- [x] Key any setting and choose how it moves (`add_primitive`, `keyframe`, `set_props`, `animate`, `anim_info`; tests/workspaces.py)
- [x] Reshape motion in the graph editor: ease, smooth, clean, flip (`add_primitive`, `keyframe`, `run_op`, `set_props`; tests/workspaces.py)
- [x] Turn a curve into keys on every frame and back (`add_primitive`, `keyframe`, `run_op`, `anim_info`, `set_props`; tests/workspaces.py)
- [x] Retime and copy keys in the dope sheet (`add_primitive`, `keyframe`, `run_op`, `set_props`; tests/workspaces.py)
- [x] Loop, add noise and other curve modifiers (`add_primitive`, `keyframe`, `run_op`, `set_props`; tests/workspaces.py)
- [x] Layer and blend whole actions (NLA) (`add_primitive`, `keyframe`, `nla_strip`, `set_props`; tests/workspaces.py)
- [x] Set breakdowns, push and relax a pose in between keys (`armature_new`, `pose_keys`, `set_props`, `run_op`; tests/workspaces.py)
- [x] Set breakdowns, push and relax objects (`add_primitive`, `keyframe`, `set_props`, `run_op`; tests/workspaces.py)
- [x] Pose bones: move, rotate, scale (`armature_new`, `pose_keys`; tests/workspaces.py)
- [x] Build a skeleton: add, extrude, roll and mirror bones (`armature_new`, `run_op`; tests/workspaces.py)
- [x] Move, rotate, scale and shear bones at rest (`armature_new`, `run_op`; tests/workspaces.py)
- [x] Set bone thickness and envelopes (`armature_new`, `set_props`; tests/workspaces.py)
- [x] Skin a mesh to a skeleton (`armature_new`, `add_primitive`, `transform`, `mesh_edit`, `rig_bind`, `mesh_info`, `pose_keys`, `scene_check`; tests/workspaces.py)
- [x] Set and blend bone weights: fill, gradient, smooth, normalize, mirror (`add_primitive`, `run_op`; tests/workspaces.py)
- [x] Reach with IK and other constraints (`armature_new`, `run_op`, `constraint`, `bake_anim`; tests/workspaces.py)
- [x] Follow a path, look at a target, stick to a surface (`add_primitive`, `curve_new`, `constraint`, `set_props`; tests/workspaces.py)
- [x] Make face shapes and drive them with keys (`add_primitive`, `shape_key`, `animate`, `set_props`; tests/workspaces.py)
- [x] Bake constraints and physics into plain keys (`add_primitive`, `keyframe`, `constraint`, `bake_anim`, `set_props`; tests/workspaces.py)
- [x] Mark beats and switch cameras on the timeline (`run_op`, `markers`, `vse_info`; tests/workspaces.py)
- [x] Show motion paths (`add_primitive`, `keyframe`, `run_op`; tests/workspaces.py)
- [x] Drive one setting with others (drivers), with no formula (`add_primitive`, `driver`, `transform`, `bake_anim`; tests/workspaces.py)
- [x] Keep and apply a library of poses (`armature_new`, `set_props`, `pose_library`; tests/workspaces.py)
- [x] Build a full control rig in one step (`biped_new`, `control_rig`, `control_keys`, `rig_info`, `rig_switch`; tests/workspaces.py)
- [x] Build an animal rig with Rigify (`rigify_rig`; tests/workspaces.py)
- [x] Edit a recorded or made clip by hand on the controls (`biped_new`, `control_rig`, `gait_cycle`, `rig_transfer`, `control_keys`; tests/workspaces.py)
- [x] Bring motion capture onto a character (`motion_import`; tests/motion.py)
- [x] Walk and run cycles with planted feet (`gait_cycle`; tests/motion.py)
- [x] Lip sync and facial expressions (`lip_sync`, `face_keys`; tests/motion.py)
- [ ] In pull request #87: Animate crowds, herds and flocks (`crowd_new`)
- [ ] **Missing:** Paint bone weights with a brush. No brush tool yet. Blender's weight strokes do run with nothing on screen.
- [ ] **Missing:** Move keys with sound. Baking sound to a curve reads a file through the graph editor, which is off.

### Rendering

- [x] Render a still with each engine (`add_primitive`, `set_camera`, `light_rig`, `render`; tests/workspaces.py)
- [x] Render an animation to pictures and to video (`add_primitive`, `keyframe`, `set_camera`, `render_animation`; tests/workspaces.py)
- [x] Render passes for a compositor (EXR, cryptomatte) (`add_primitive`, `set_camera`, `light_rig`, `render_passes`; tests/workspaces.py)
- [x] Aim cameras: lens, depth of field, shift, orthographic, panorama (`add_primitive`, `set_camera`, `light_rig`, `camera_lens`; tests/workspaces.py)
- [x] Set quality: samples, bounces, denoise, motion blur, exposure and view (`add_primitive`, `set_camera`, `light_rig`, `render_settings`, `set_props`; tests/workspaces.py)
- [x] Render only part of the frame, or with a see-through background (`add_primitive`, `set_camera`, `light_rig`, `set_props`, `render`; tests/workspaces.py)
- [x] Draw outlines on a render (Freestyle and Line Art) (`add_primitive`, `set_camera`, `light_rig`, `gp_new`, `gp_modifier`, `set_props`, `render`, `gp_info`; tests/workspaces.py)
- [x] Split a scene into view layers (`add_primitive`, `set_camera`, `light_rig`, `run_op`; tests/workspaces.py)
- [x] Hide things from the camera, shadows or reflections (`add_primitive`, `set_camera`, `light_rig`, `set_props`; tests/workspaces.py)
- [x] Turntable of a model (`add_primitive`, `set_camera`, `light_rig`, `turntable`, `set_props`; tests/workspaces.py)
- [x] Two-eye (stereo) rendering (`add_primitive`, `set_camera`, `light_rig`, `set_props`, `render`; tests/workspaces.py)
- [ ] In pull request #89: Render view layers for compositing in one call (`layers_render`)
- [ ] In pull request #89: Studio colour: ACES, OCIO and lookup tables (`color_manage`)
- [ ] **Missing:** Send a render to a farm or another computer. The tool has no network code on purpose.

### Compositing

- [x] Finish a picture: glow, colour, vignette, lens, blur, sharpen, denoise (`add_primitive`, `set_camera`, `light_rig`, `compositor`, `render`; tests/workspaces.py)
- [x] Build a compositing graph node by node (`add_primitive`, `set_camera`, `light_rig`, `render`, `compositor`, `node_graph`; tests/workspaces.py)
- [x] Group compositing nodes and reuse them (`node_graph`; tests/workspaces.py)
- [x] Key a green screen (`compositor`; tests/e2e.py)
- [x] Put a render over filmed footage (`compositor`, `clip_load`; tests/e2e.py)
- [x] Cut out with a mask (`compositor`, `mask`; tests/e2e.py)
- [ ] In pull request #89: Put together separate render layers and passes (`layers_render`)
- [ ] **Missing:** Write files from inside a compositing graph. Off on purpose: the render tools write the files, and only inside the project folder.

### Geometry Nodes

- [x] Build a node tree and put it on an object (`add_primitive`, `node_graph`, `modifier`, `convert`, `mesh_info`; tests/workspaces.py)
- [x] Scatter copies over a surface (`add_primitive`, `node_graph`, `modifier`, `convert`, `mesh_info`; tests/workspaces.py)
- [x] Run a simulation inside a node tree (`add_primitive`, `run_op`; tests/workspaces.py)
- [x] Repeat a step many times inside a node tree (`add_primitive`, `run_op`; tests/workspaces.py)
- [x] Give each copy of a node effect its own settings, and animate them (`add_primitive`, `node_graph`, `modifier`, `animate`, `set_props`; tests/workspaces.py)
- [x] Bake a node effect into plain geometry (`add_primitive`, `modifier`, `convert`, `mesh_info`; tests/workspaces.py)
- [x] Use every geometry node Blender has, except the seven that read files (`node_graph`; tests/blender_parts.py)
- [ ] **Missing:** Read files from a node tree. Off on purpose: the import nodes would read outside the project folder.

### Scripting

- [x] Read and change any setting in the file (`add_primitive`, `set_props`; tests/workspaces.py)
- [x] Look up what an operator or a node does and takes (; tests/workspaces.py)
- [x] Run many steps as one, all or nothing (`batch`; tests/workspaces.py)
- [x] Build a mesh from numbers (`mesh_from_data`, `mesh_info`; tests/workspaces.py)
- [x] Go back to an earlier state of the file (`add_primitive`, `checkpoint`, `delete_object`; tests/workspaces.py)
- [x] Keep your own data on objects (custom properties) (`add_primitive`, `custom_props`, `animate`, `set_props`; tests/workspaces.py)
- [ ] **Missing:** Write and run Python. Off on purpose: no tool runs code a model wrote. Settings, operators and nodes are open instead.

### Grease Pencil

- [x] Draw lines, boxes, circles, arcs and many-sided shapes (`gp_new`, `gp_draw`, `gp_info`; tests/workspaces.py)
- [x] Colour and fill drawings (`gp_new`, `gp_material`, `gp_draw`; tests/workspaces.py)
- [x] Work in layers: order, opacity, blend, tint, hide, lights (`gp_new`, `gp_draw`, `gp_layer`, `gp_info`; tests/workspaces.py)
- [x] Animate frame by frame: copy, move, delete, clear (`gp_new`, `gp_draw`, `gp_info`, `gp_frames`; tests/workspaces.py)
- [x] Edit drawn points: move, rotate, scale, shear, round off, width (`gp_new`, `gp_draw`, `run_op`; tests/workspaces.py)
- [x] Smooth, simplify, split, join and reorder strokes (`gp_new`, `gp_draw`, `run_op`; tests/workspaces.py)
- [x] Fill in the drawings between two key drawings (`gp_new`, `gp_draw`, `set_props`, `run_op`, `gp_info`; tests/workspaces.py)
- [x] Delete strokes and redraw a frame (`gp_new`, `gp_draw`, `run_op`; tests/workspaces.py)
- [x] Add effects: build, noise, outline, dash, thickness, mirror, array, line art (`gp_new`, `gp_draw`, `gp_modifier`; tests/workspaces.py)
- [x] Turn a picture or a model into a drawing, and a drawing into curves or mesh (`add_primitive`, `run_op`; tests/workspaces.py)
- [x] Recolour whole strokes (`gp_new`, `gp_draw`, `set_props`, `run_op`; tests/workspaces.py)
- [x] Bind a drawing to a skeleton with weights (`gp_new`, `gp_draw`, `armature_new`, `run_op`; tests/workspaces.py)
- [ ] **Missing:** Push, grab, pinch, twist and smooth strokes with a brush. No brush tool yet for drawings; whole selections can be edited.
- [ ] **Missing:** Paint colour and weight on strokes with a brush. No brush tool yet for drawings.
- [ ] **Missing:** Rub out part of a line. Whole strokes can be deleted, but there is no eraser yet.
- [ ] **Missing:** Bend drawings, place a texture on them, and edit curve handles with the pen. These need a mouse drag; no tool stands in for one yet.
- [ ] **Missing:** Trim or carve lines where they cross. Blender's trim works on a lasso drawn on screen, and no tool draws one yet.

### Video Editing

- [x] Lay movies, pictures, sound, titles and colour on a timeline (`add_primitive`, `keyframe`, `set_camera`, `render_animation`, `strip_add`, `vse_info`; tests/workspaces.py)
- [x] Cut, trim, move and slip clips (`strip_add`, `strip_split`, `vse_info`, `run_op`, `strip_edit`; tests/workspaces.py)
- [x] Move, scale and turn a picture in the frame (`strip_add`, `strip_edit`; tests/workspaces.py)
- [x] Fade, cross-dissolve and wipe between clips (`strip_add`, `transition`, `strip_edit`, `vse_info`; tests/workspaces.py)
- [x] Grade clips: brightness, balance, curves, hue, mask (`strip_add`, `strip_edit`; tests/workspaces.py)
- [x] Change clip speed, play backwards (`strip_add`, `set_props`, `strip_edit`; tests/workspaces.py)
- [x] Mix sound: volume, pan, fades, equaliser, echo, pitch (`strip_add`, `strip_edit`; tests/workspaces.py)
- [x] Cut between cameras filming at once (multicam) (`strip_add`, `set_props`, `render`; tests/workspaces.py)
- [x] Nest clips in a group and cut 3D scenes together (`strip_add`, `run_op`, `vse_info`, `scene_use`; tests/workspaces.py)
- [x] Export the edit as a film with sound (`strip_add`, `render_animation`; tests/workspaces.py)
- [x] Board a story and time it as an animatic (`storyboard`; tests/e2e.py)
- [x] Move a cut to and from other editing programs as OpenTimelineIO (`strip_add`, `strip_edit`, `transition`, `markers`, `edit_export`, `render_animation`, `edit_import`, `vse_info`; tests/workspaces.py)
- [x] Move a cut to and from other editing programs as an EDL (`set_props`, `strip_add`, `strip_edit`, `transition`, `markers`, `edit_export`, `render_animation`, `edit_import`, `vse_info`; tests/workspaces.py)
- [x] Find out what changed between the edit and a timeline file (`strip_add`, `strip_edit`, `transition`, `markers`, `edit_export`, `edit_check`, `edit_info`; tests/workspaces.py)
- [x] Write captions and subtitle files (`subtitles_import`, `vse_info`, `subtitles_export`; tests/workspaces.py)
- [ ] **Missing:** Swap the edit with other editing programs as AAF. Not built. AAF is a closed binary format that Blender has no reader for. Avid also takes the OTIO and EDL files.

### Motion Tracking

- [x] Load filmed footage (`clip_load`; tests/e2e.py)
- [x] Find and follow points in footage (`track_features`, `track_info`; tests/e2e.py)
- [x] Throw out bad tracks (`clean_tracks`; tests/e2e.py)
- [x] Work out how the real camera moved (`solve_camera`; tests/e2e.py)
- [x] Pin an object to a tracked point (`track_to_empty`; tests/e2e.py)
- [x] Place, move and lock markers by hand (`add_primitive`, `uv_unwrap`, `uv_checker`, `world_sky`, `set_camera`, `keyframe`, `render_animation`, `clip_load`, `track_features`, `set_props`; tests/workspaces.py)
- [x] Track a flat surface to replace a screen or sign (`clip_load`, `track_features`, `run_op`; tests/workspaces.py)
- [x] Fix lens distortion (`clip_load`, `set_props`, `node_graph`; tests/workspaces.py)
- [x] Steady shaky footage (`clip_load`, `track_features`, `run_op`, `set_props`; tests/workspaces.py)
- [x] Match a scene to the camera: floor, scale and direction (`clip_load`, `track_features`, `solve_camera`, `run_op`, `set_props`; tests/workspaces.py)
- [ ] In pull request #84: Turn filmed people into motion (`motion_import`)
- [ ] **Missing:** Follow a moving object's position and turning in footage. Object solve needs its own tracks list, and solve_camera only solves the camera.

### Masking

- [x] Draw circles, boxes and free shapes, add and subtract (`mask`; tests/e2e.py)
- [x] Make a mask follow a tracked point (`mask`, `track_features`; tests/e2e.py)
- [x] Move, turn and scale mask points (`mask`, `run_op`; tests/workspaces.py)
- [x] Soften edges and set how curves bend (`mask`, `set_props`, `run_op`; tests/workspaces.py)
- [x] Animate a mask's shape over time (`mask`, `run_op`, `set_props`; tests/workspaces.py)
- [x] Order, blend and hide mask layers (`mask`, `set_props`; tests/workspaces.py)
- [ ] **Missing:** Cut a subject out of footage by itself (AI roto). Not built. It needs a segmentation model on the computer; the mask tool can take its outlines.

### Physics and hair

- [x] Drop, collide, stack and join rigid bodies (`rigid_body`, `rigid_connect`, `bake_physics`; tests/e2e.py)
- [x] Cloth that hangs and folds (`cloth`, `collision`; tests/e2e.py)
- [x] Open sea with waves and foam (`ocean`; tests/e2e.py)
- [x] Turn a simulation into plain keys for games (`sim_to_keys`; tests/e2e.py)
- [x] Jelly and rubber (soft bodies) (`add_primitive`, `soft_body`, `collision`; tests/workspaces.py)
- [x] Rain, sparks and dust (particles) (`add_primitive`, `particles`, `set_props`, `physics_info`; tests/workspaces.py)
- [x] Wind, vortex, turbulence and other forces (`force_field`; tests/workspaces.py)
- [x] Wet paint, waves and trails (dynamic paint) (`add_primitive`, `modifier`, `run_op`; tests/workspaces.py)
- [x] Grow hair or grass on a model (`add_primitive`, `particles`, `run_op`; tests/workspaces.py)
- [x] Edit hair curves as points: move, turn, scale, thickness (`run_op`; tests/workspaces.py)
- [ ] In pull request #92: Water, fog, wet looks and light through water (`fluid_presets`)
- [ ] In pull request #90: Break things apart (`fracture`)
- [ ] **Missing:** Comb, cut, grow, puff and place hair with a brush. No brush tool yet for hair.
- [ ] **Missing:** Smoke, fire and liquids inside this proof run. The fluid tool exists, but the Blender used here cannot simulate fluids. It is checked in the full app only.

## Every button and brush that is missing (144)

CURVES_SCULPT ADD, CURVES_SCULPT COMB, CURVES_SCULPT CUT, CURVES_SCULPT DELETE, CURVES_SCULPT DENSITY, CURVES_SCULPT GROW_SHRINK, CURVES_SCULPT PINCH, CURVES_SCULPT PUFF, CURVES_SCULPT SELECTION_PAINT, CURVES_SCULPT SLIDE, CURVES_SCULPT SMOOTH, CURVES_SCULPT SNAKE_HOOK, EDIT_CURVES draw, EDIT_CURVES pen, EDIT_GREASE_PENCIL bend, EDIT_GREASE_PENCIL pen, EDIT_GREASE_PENCIL texture_gradient, GPENCIL ERASE, GPENCIL TINT, GPENCIL_SCULPT CLONE, GPENCIL_SCULPT GRAB, GPENCIL_SCULPT PINCH, GPENCIL_SCULPT PUSH, GPENCIL_SCULPT RANDOMIZE, GPENCIL_SCULPT SMOOTH, GPENCIL_SCULPT STRENGTH, GPENCIL_SCULPT THICKNESS, GPENCIL_SCULPT TWIST, GPENCIL_VERTEX AVERAGE, GPENCIL_VERTEX BLUR, GPENCIL_VERTEX DRAW, GPENCIL_VERTEX REPLACE, GPENCIL_VERTEX SMEAR, GPENCIL_WEIGHT AVERAGE, GPENCIL_WEIGHT BLUR, GPENCIL_WEIGHT SMEAR, GPENCIL_WEIGHT WEIGHT, IMAGE CLONE, IMAGE DRAW, IMAGE FILL, IMAGE MASK, IMAGE PAINT brush, IMAGE PAINT clone, IMAGE PAINT fill, IMAGE PAINT mask, IMAGE PAINT smear, IMAGE PAINT soften, IMAGE SMEAR, IMAGE SOFTEN, IMAGE UV rip_region, IMAGE UV uv_sculpt_grab, IMAGE UV uv_sculpt_pinch, PAINT_GREASE_PENCIL Erase, PAINT_GREASE_PENCIL carver, PAINT_GREASE_PENCIL trim, PAINT_TEXTURE brush, PAINT_TEXTURE clone, PAINT_TEXTURE fill, PAINT_TEXTURE mask, PAINT_TEXTURE smear, PAINT_TEXTURE soften, PAINT_VERTEX brush, PAINT_VERTEX smear, PAINT_WEIGHT brush, PAINT_WEIGHT smear, PARTICLE Add, PARTICLE Comb, PARTICLE Cut, PARTICLE Length, PARTICLE Puff, PARTICLE Smooth, PARTICLE Weight, SCULPT BLOB, SCULPT BLUR, SCULPT BOUNDARY, SCULPT CLAY_STRIPS, SCULPT CLAY_THUMB, SCULPT CLOTH, SCULPT DISPLACEMENT_ERASER, SCULPT DISPLACEMENT_SMEAR, SCULPT DRAW_FACE_SETS, SCULPT DRAW_SHARP, SCULPT ELASTIC_DEFORM, SCULPT LAYER, SCULPT MASK, SCULPT MULTIPLANE_SCRAPE, SCULPT NUDGE, SCULPT PAINT, SCULPT POSE, SCULPT ROTATE, SCULPT SCENE_PROJECT, SCULPT SIMPLIFY, SCULPT SMEAR, SCULPT SNAKE_HOOK, SCULPT THUMB, SCULPT TOPOLOGY, SCULPT box_face_set, SCULPT box_hide, SCULPT box_mask, SCULPT box_trim, SCULPT cloth_filter, SCULPT color_filter, SCULPT displacement_eraser, SCULPT displacement_smear, SCULPT draw_face_sets, SCULPT lasso_face_set, SCULPT lasso_hide, SCULPT lasso_mask, SCULPT lasso_trim, SCULPT line_face_set, SCULPT line_hide, SCULPT line_mask, SCULPT line_project, SCULPT line_trim, SCULPT mask, SCULPT mask_by_color, SCULPT paint, SCULPT polyline_face_set, SCULPT polyline_hide, SCULPT polyline_mask, SCULPT polyline_trim, SCULPT_CURVES add, SCULPT_CURVES brush, SCULPT_CURVES delete, SCULPT_CURVES density, SCULPT_GREASE_PENCIL brush, SCULPT_GREASE_PENCIL clone, SHARED annotate, SHARED annotate_eraser, SHARED annotate_line, SHARED annotate_polygon, VERTEX DRAW, VERTEX SMEAR, VERTEX_GREASE_PENCIL average, VERTEX_GREASE_PENCIL blur, VERTEX_GREASE_PENCIL brush, VERTEX_GREASE_PENCIL replace, VERTEX_GREASE_PENCIL smear, WEIGHT DRAW, WEIGHT SMEAR, WEIGHT_GREASE_PENCIL average, WEIGHT_GREASE_PENCIL blur, WEIGHT_GREASE_PENCIL brush, WEIGHT_GREASE_PENCIL smear
