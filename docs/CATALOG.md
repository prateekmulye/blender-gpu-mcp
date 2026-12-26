# Tool catalog

Written by `scripts/catalog.py` from the server itself. Do not edit by hand. Any agent can read one card with `guide {"topic": "TOOL"}`, and `blender-gpu-mcp catalog` prints all of them as JSON.

## What each mode lists

| Start it with | For | Tools | Size |
|---|---|---|---|
| `serve` | The default: everyday work, and `find_tools` for the rest | 29 | 24,996 bytes |
| `serve --compact` | For small models: find a tool, then `run_tool` | 6 | 4,564 bytes |
| `serve --tools a,b,c` | A fixed list that can never grow (4 tools in this example) | 4 | 2,687 bytes |
| `serve --toolsets all` | Everything at once | 310 | 552,002 bytes |
| default, then `toolsets` turns on `animation` | What a client sees after it asks for more | 40 | 39,452 bytes |

| Toolset | Tools of its own |
|---|---|
| [core](#core) | 29 |
| [grease_pencil](#grease_pencil) | 7 |
| [sculpt](#sculpt) | 7 |
| [brushes](#brushes) | 7 |
| [advanced](#advanced) | 6 |
| [animation](#animation) | 11 |
| [modeling](#modeling) | 8 |
| [uv](#uv) | 3 |
| [motion](#motion) | 14 |
| [crowds](#crowds) | 5 |
| [dragon](#dragon) | 10 |
| [precision](#precision) | 5 |
| [render](#render) | 10 |
| [rigging](#rigging) | 9 |
| [vfx](#vfx) | 15 |
| [surface](#surface) | 8 |
| [destruct](#destruct) | 7 |
| [fluids](#fluids) | 8 |
| [style](#style) | 7 |
| [matter](#matter) | 5 |
| [vehicles](#vehicles) | 3 |
| [tracking](#tracking) | 10 |
| [video](#video) | 9 |
| [editorial](#editorial) | 6 |
| [handoff](#handoff) | 3 |
| [impossible](#impossible) | 10 |
| [worlds](#worlds) | 13 |
| [editable](#editable) | 16 |
| [buildings](#buildings) | 3 |
| [layout](#layout) | 6 |
| [space](#space) | 5 |
| [interchange](#interchange) | 17 |
| [micro](#micro) | 16 |
| [studio](#studio) | 11 |
| [compact](#compact) | 1 |

The same lists come over stdio and live mode. Over HTTP the default also lists `run_tool` and lets a client call every tool by name, because such a client may never hear that the list changed. `tests/tool_cards.py` checks all of this.

## How the number of tools grew

| Build | Date | Tools | |
|---|---|---|---|
| 80999d7 | 2026-12-13 | 104 | main when the handoff was written. The handoff's 104 names are exactly these. |
| fe7e8f7 | 2026-12-23 | 248 | PR 93, all toolsets combined: 144 new tools. |
| c341b40 | 2026-12-23 | 256 | PR 103, both video features: vehicle_rig, vehicle_drive, traffic_new, garment_new, contact_marks, sound_keys, picture_scopes, vdb_import. |
| this one | | 310 | 54 more, for jobs that fresh agents looked for and could not find: `edit_keys` and `show_picture`. No tool was ever removed or renamed. |

## core

### blender_status

Blender version, platform, workspace folder and detected features.

- **Nearby jobs:** `gpu_info` (which graphics card renders); `list_objects` (what is in the scene)
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{}`
- **Replies with:** background, blender, features, objects, platform, server, version, workspace
- **Limits:** If this fails, nothing else will work: fix BLENDER_PATH.

### gpu_info

Select and report the Cycles render device. Can change the scene device and Cycles preferences even on auto. To only look: describe with target scene/cycles.

- **Nearby jobs:** `blender_status` (version and features)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"prefer": "cpu"}`
- **Replies with:** backend, device, gpus
- **Limits:** It also selects the device. To only look, use describe on scene/cycles.

### reset_scene

Start an empty scene (metric units, empty world).

- **Nearby jobs:** `checkpoint` (go back to an earlier state); `delete_object` (remove one thing); `scene_use` (start another scene beside this one)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{}`
- **Replies with:** ok
- **Check with:** `list_objects`
- **Limits:** Removes everything. Save a checkpoint first.

### list_objects

List objects with transforms, materials, modifiers, light and lens values. An object with a parent also gets world_location and world_size. next_offset is the next page.

- **Nearby jobs:** `describe` (every setting of one thing); `scene_check` (what the camera sees); `mesh_info` (one mesh's geometry)
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"limit": 500, "offset": 100}`
- **Replies with:** next_offset, objects
- **Limits:** Long scenes come in pages. locked names what the artist locked; pictures names the files a material uses. look_alikes names objects that the same words could mean; picture_note says when left in the picture is not -x.

### add_primitive

Add a mesh primitive, or copy any object. Sizes are meters; +Z is up.

- **Nearby jobs:** `place_many` (many copies in rows or a ring); `mesh_from_data` (exact own shape); `precise_model` (machined parts); `curve_new` (pipes and rails); `prop_new` (plants, rocks, lamps)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"kind": "cube", "name": "A"}`
- **Replies with:** bottom, location, name, size, top
- **Check with:** `scene_check`, `list_objects`
- **Limits:** kind copy with of makes one true copy of any object, with its own mesh, the same materials and everything parented to it. The name must be free.
- **Proven for:** Add primitives: cube, spheres, cylinder, cone, plane, torus; Line up objects along an axis; Scatter positions and turns at random; Mirror an object; Duplicate, linked or independent; Hide objects from the view or the render; and 161 more

### transform

Move, rotate, scale or aim an object, or stand it on another. location is where it ends up, measured from its parent if it has one; move_by is how far it goes.

- **Nearby jobs:** `set_props` (shape or data settings); `edit_keys` (motion that is already keyed); `keyframe` (a move over time)
- **Needs first:** object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"apply": true, "name": "b"}`
- **Replies with:** applied, bottom, changed, location, name, size, top
- **Check with:** `list_objects`, `scene_check`
- **Limits:** location is measured from the parent; move_by and bottom work in the world. held in the reply means something else decides where it is. A keyed object jumps back to its keys. Refuses to move what the artist locked, and a step too small for Blender that far out. in_view turns move_by into right, away and up as the camera sees it, level with the ground. resize_by keeps it standing where it stood. point_at turns it level toward the middle of the other object, as a car turns; tilt true also tips it up or down, and cameras and lights always do. front is the side that faces it, or the name of the part that sits on that side; it is asked for when parts tell the sides apart. A move never needs apply.
- **Proven for:** Move, rotate and scale by exact numbers; Stand one object on another; Apply rotation and scale; Parent objects and keep them in place; Cut, join and intersect solids; Move, rotate and scale while sculpting; and 3 more

### delete_object

Delete an object.

- **Nearby jobs:** `set_props` (only hide it (hide_render)); `edit_keys` (remove its motion)
- **Needs first:** object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"name": "Barrel", "said": "yes"}`
- **Replies with:** deleted, name, similar_names_left, type, undo
- **Check with:** `list_objects`
- **Limits:** Save a checkpoint first; only a restore brings it back. When several things look alike it needs said, the person's own words, and checks them against names and colors: one goes only if the words fit it alone, several only if the words mean several. The same words again are no answer.
- **Proven for:** Save a restore point and go back to it; Go back to an earlier state of the file

### join_objects

Join mesh objects into one.

- **Nearby jobs:** `set_props` (group them with a parent and keep them apart); `boolean` (one solid without inner walls)
- **Needs first:** mesh objects
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"into": "A", "names": ["A", "B"]}`
- **Replies with:** name
- **Check with:** `mesh_info`
- **Limits:** Parts can't be edited one by one afterwards. Keep them apart while the design may change.
- **Proven for:** Join and separate objects; Add base shapes to a sculpt; Cut any drawn outline into a surface

### shade

Flat, smooth or auto-smooth shading.

- **Nearby jobs:** `modifier` (rounder shape, not only shading); `sculpt_prepare` (a denser mesh)
- **Needs first:** mesh object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"mode": "smooth", "name": "B0"}`
- **Replies with:** mode, name
- **Check with:** `render`
- **Limits:** Changes how light falls, not the shape.

### set_material

Give an object a Principled BSDF material. Base color, metallic, roughness, emission, alpha and transmission export to glTF; dispersion, thin wall, thin film, coat and sheen are used where this Blender has them. Paints only the named object, even if it shares its mesh. Without material it changes the one the object has. Naming one that exists changes just what you give, for every object that uses it.

- **Nearby jobs:** `surface_material` (rust, wood, layers, wear); `optic_material` (glass and liquids by real numbers); `show_picture` (a picture or screen); `node_graph` (own shader)
- **Needs first:** object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"material": "A", "name": "Cube"}`
- **Replies with:** applied, material
- **Check with:** `render`, `list_objects`
- **Limits:** A material name that exists changes everything that uses it; also_changed lists what.
- **Proven for:** Make metal, glass, skin, cloth and glowing materials; Group nodes and reuse the group; Cut and mute links and nodes; Animate a material; Give parts of one mesh different materials

### add_modifier

Add a bounded modifier. apply bakes it.

- **Nearby jobs:** `modifier` (any other modifier or setting); `mesh_edit` (only some edges or faces); `boolean` (cut with another object)
- **Needs first:** mesh object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"kind": "bevel", "name": "Lamp"}`
- **Replies with:** applied, modifier, name
- **Check with:** `mesh_info`, `describe`
- **Limits:** Stays editable unless apply is true.

### add_light

Add a light, or change the one with this name: what you leave out stays.

- **Nearby jobs:** `light_rig` (light a subject in one step); `world_sky` (daylight or HDRI); `set_world` (even background light)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"energy": 15, "name": "Lamp"}`
- **Replies with:** changed, existed, name, note
- **Check with:** `scene_check`, `render`
- **Limits:** Power is in watts, and a sun's is watts per square meter. The name of a light that exists changes that light and leaves the rest of it alone. Turn it into another kind with set_props.
- **Proven for:** Shape light with nodes, colour temperature and light linking

### set_camera

Place the scene camera and aim it at a target. What you leave out stays.

- **Nearby jobs:** `camera_lens` (zoom, blur, focus); `turntable` (orbit); `keyframe` (moving camera)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"location": [0, 0, 5], "target": [0, 0, 0]}`
- **Replies with:** camera, projection
- **Check with:** `scene_check`, `render`
- **Limits:** Aims once; it does not follow. For that use constraint TRACK_TO.
- **Proven for:** Add cameras and lights and aim them; Show a picture or numbered pictures on a surface; Render a still with each engine; Render an animation to pictures and to video; Render passes for a compositor (EXR, cryptomatte); Aim cameras: lens, depth of field, shift, orthographic, panorama; and 15 more

### set_world

Set the background color and light strength. What you leave out stays.

- **Nearby jobs:** `world_sky` (sky, sunset or HDRI); `fog` (haze in the air)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"color": [0, 0, 0], "strength": 0}`
- **Replies with:** changed, world
- **Check with:** `render`
- **Limits:** One flat color.
- **Proven for:** Check stretching with a checker picture; Paint in layers with opacity and blending; Fill a space with fog or smoke shading

### import_model

Import a model from the workspace (.glb, .gltf, .obj, .fbx, .stl, .ply). .spz, or .ply with as_splat, uses Blender 5.3's Gaussian splat importer.

- **Nearby jobs:** `usd_import` (USD); `alembic_import` (baked animation); `vdb_import` (smoke); `motion_import` (motion capture); `asset_link` (a published studio asset)
- **Needs first:** file in the workspace
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"as_splat": true, "path": "gaussian.ply"}`
- **Replies with:** imported
- **Check with:** `list_objects`, `mesh_info`
- **Limits:** Check the size: units differ between programs.

### render

Render the scene to a PNG in the workspace. Cycles uses the GPU when one is available (Metal on Apple Silicon). return_image shows the result to you.

- **Nearby jobs:** `render_animation` (movie); `render_passes` (depth and masks); `render_sprites` (game sprites); `scene_check` (check framing without a picture)
- **Needs first:** camera, light
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** `{"device": "cpu", "output": "own.png"}`
- **Replies with:** device, engine, output, samples, seconds, size
- **Check with:** `picture_scopes`, `scene_check`
- **Limits:** Black picture: no light. Slow: fewer samples or the eevee engine. Size and samples not given come from the scene; the engine is cycles unless given. What is given is for this picture only; render_settings changes the scene.
- **Proven for:** Cut between cameras filming at once (multicam); Show a picture or numbered pictures on a surface; Render a still with each engine; Use a picture as a texture on a model; Render only part of the frame, or with a see-through background; Two-eye (stereo) rendering; and 6 more

### scene_check

What a render would show, in words and numbers: where each object lands in the frame, what hides it, what floats or cuts into something else, how bright the picture is, and warnings. Changes nothing.

- **Nearby jobs:** `render` (see it); `world_report` (cost of a big world); `mesh_info` (one mesh)
- **Needs first:** camera
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"frame": 2, "picture": false}`
- **Replies with:** camera, cutting_into_each_other, frame, lights, objects, warnings
- **Limits:** Measures boxes and samples, so a thin gap can be missed. In a big scene left_out names what was not measured.
- **Proven for:** Add cameras and lights and aim them; Skin a mesh to a skeleton

### render_sprites

Render mesh or Grease Pencil objects from 1, 4 or 8 directions into a transparent sprite atlas PNG, Phaser atlas JSON and a zibble asset manifest with a Bevy-ready grid. Only listed objects appear. The camera follows the group's center at one scale fitted to the largest sampled pose.

- **Nearby jobs:** `render` (one picture); `export_model` (the 3D model itself)
- **Needs first:** objects
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** `{"directions": 1, "frame_size": 32, "objects": ["Gem"], "output": "sprites/gem.png", "samples": 2}`
- **Replies with:** asset, manifest
- **Limits:** Never overwrites unless told to. No motion blur. Apply root motion in the game. Stops if animated visibility shows an object that is not listed.

### export_model

Export a GLB (or .gltf) for three.js, Bevy or Godot: +Y up, meters, modifiers applied, no Draco. Writes <name>.asset.json with SHA-256, stats read from the file (every drawn copy counts) and a budget check. collider adds a collider hint in glTF node extras.

- **Nearby jobs:** `usd_export` (film tools); `alembic_export` (baked geometry); `precise_export` (CAD and 3D printing)
- **Needs first:** objects
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** `{"budget": "phone", "output": "seed.gltf"}`
- **Replies with:** asset, manifest
- **Limits:** Procedural looks don't travel: run surface_bake first. Simulations: sim_to_keys first.

### keyframe

Key an object's location, rotation or scale at a frame. Exports as a glTF animation clip and drives sprite frames.

- **Nearby jobs:** `edit_keys` (retime motion that exists); `animate` (any other setting); `pose_keys` (bones); `walk_path` (walking)
- **Needs first:** object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"frame": 1, "name": "Knob"}`
- **Replies with:** frame, keyed, name, pose
- **Check with:** `anim_info`
- **Limits:** Only location, rotation and scale.
- **Proven for:** Show motion paths; Reshape motion in the graph editor: ease, smooth, clean, flip; Retime and copy keys in the dope sheet; Loop, add noise and other curve modifiers; Layer and blend whole actions (NLA); Set breakdowns, push and relax objects; and 8 more

### set_timeline

Set the frame range, frames per second, or the current frame. What you leave out stays.

- **Nearby jobs:** `edit_keys` (make the motion itself longer); `scene_use` (another shot)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"frame_end": 3, "frame_start": 1}`
- **Replies with:** fps, frame, frame_end, frame_start
- **Check with:** `anim_info`
- **Limits:** A longer range does not slow anything down.
- **Proven for:** Go to one frame and leave the range as it is

### save_blend

Save a copy of the scene as a .blend in the workspace.

- **Nearby jobs:** `checkpoint` (a place to go back to); `shot_publish` (a version that can't be overwritten)
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** `{"output": "a.blend"}`
- **Replies with:** output
- **Check with:** `list_workspace`
- **Limits:** Saves a copy; the session goes on in its own file.
- **Proven for:** Publish an asset and reuse it by version

### list_workspace

List files in the workspace folder (or a subfolder).

- **Nearby jobs:** `list_objects` (what is in the scene)
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"path": ""}`
- **Replies with:** files, workspace

## grease_pencil

### gp_new

Create a Grease Pencil drawing object with one layer and a line material. plane front draws on X/Z (seen by the default sprite camera), top on X/Y. Layers are unlit (flat 2D colors) unless lit is true.

- **Nearby jobs:** `text_new` (lettering); `curve_new` (3D lines); `paint_canvas` (painting on a surface)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"lit": false, "name": "Toon"}`
- **Replies with:** layer, material, name, plane
- **Check with:** `gp_info`
- **Proven for:** Draw lines, boxes, circles, arcs and many-sided shapes; Colour and fill drawings; Edit drawn points: move, rotate, scale, shear, round off, width; Smooth, simplify, split, join and reorder strokes; Delete strokes and redraw a frame; Add effects: build, noise, outline, dash, thickness, mirror, array, line art; and 19 more

### gp_material

Add or update a Grease Pencil material on a drawing: line color, and a fill color for closed shapes.

- **Nearby jobs:** `set_material` (3D objects)
- **Needs first:** gp_new
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"color": [0, 0, 0], "material": "Plain", "object": "Ink"}`
- **Replies with:** fill, index, material, stroke
- **Check with:** `gp_info`
- **Proven for:** Colour and fill drawings; Grab part of a line and pull it; Push lines along the stroke; Pinch lines together; Twist lines around a point; Shake lines at random; and 6 more

### gp_layer

Add or change a layer: opacity, blend mode, visibility, lighting, tint, offset and stacking order.

- **Nearby jobs:** `view_layers` (layers of a render); `paint_canvas` (paint layers)
- **Needs first:** gp_new
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"blend_mode": "ADD", "layer": "Glow", "object": "Doodle", "opacity": 0.5}`
- **Replies with:** blend_mode, hide, layer, layers, opacity
- **Check with:** `gp_info`
- **Proven for:** Work in layers: order, opacity, blend, tint, hide, lights

### gp_draw

Draw up to 256 strokes in one call on a layer at a frame: polylines, rectangles, ellipses, polygons and arcs, with width, taper, opacity, material and fill. Draw on several frames for frame-by-frame animation.

- **Nearby jobs:** `brush_stroke` (draw with a brush's texture and pressure)
- **Needs first:** gp_new
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"frame": 1, "object": "Ink", "strokes": [{"points": [[0, 0], [0.5, 0.2], [1, 0]], "radius": 0.02}]}`
- **Replies with:** added, frame, layer, object, points, strokes_in_frame
- **Check with:** `gp_info`, `render`
- **Limits:** At most 256 strokes a call.
- **Proven for:** Draw lines, boxes, circles, arcs and many-sided shapes; Colour and fill drawings; Edit drawn points: move, rotate, scale, shear, round off, width; Smooth, simplify, split, join and reorder strokes; Delete strokes and redraw a frame; Add effects: build, noise, outline, dash, thickness, mirror, array, line art; and 18 more

### gp_frames

Copy, move, delete or clear a keyframe of a layer (copy a pose, then redraw part of it, for animation).

- **Nearby jobs:** `edit_keys` (motion of 3D objects); `gp_draw` (a new drawing)
- **Needs first:** gp_new
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"action": "delete", "frame": 8, "layer": "Ink", "object": "Ink"}`
- **Replies with:** frames, layer
- **Check with:** `gp_info`
- **Proven for:** Animate frame by frame: copy, move, delete, clear

### gp_modifier

Add a stroke modifier: thickness, smooth, noise (hand-drawn wobble), build (draw-on animation), outline, dash, simplify, subdivide, tint, offset, array, mirror, or line_art (ink outlines of a 3D object or the whole scene).

- **Nearby jobs:** `modifier` (3D meshes)
- **Needs first:** gp_new
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"kind": "dash", "object": "Ink"}`
- **Replies with:** modifier, object, type
- **Check with:** `gp_info`, `render`
- **Proven for:** Add effects: build, noise, outline, dash, thickness, mirror, array, line art; Draw outlines on a render (Freestyle and Line Art)

### gp_info

Layers, keyframes, stroke and point counts, materials and modifiers of a drawing.

- **Nearby jobs:** `anim_info` (3D motion); `describe` (any setting)
- **Needs first:** gp_new
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"object": "Ink"}`
- **Replies with:** layers, materials, modifiers, name, plane
- **Proven for:** Draw lines, boxes, circles, arcs and many-sided shapes; Work in layers: order, opacity, blend, tint, hide, lights; Animate frame by frame: copy, move, delete, clear; Fill in the drawings between two key drawings; Draw outlines on a render (Freestyle and Line Art)

## sculpt

### sculpt_prepare

Make a mesh dense enough to sculpt: voxel remesh (even, watertight), subdivide, or quadriflow (clean quads). Capped at 2 million vertices.

- **Nearby jobs:** `modifier` (smoother without rebuilding the mesh); `sculpt_lowpoly` (fewer triangles)
- **Needs first:** mesh object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"faces": 400, "method": "quadriflow", "name": "Ball"}`
- **Replies with:** faces, method, name, vertices, vertices_before
- **Check with:** `mesh_info`
- **Limits:** Rebuilds the mesh, so UV maps and shape keys go.
- **Proven for:** Remesh and retopologize to clean quads; Filter the whole surface: inflate, smooth, relax, sharpen, noise; Mask by dents, flood fill, grow and blur the mask; Split the surface into face sets; Rebuild an even mesh for more detail; Add procedural skin, rock or fabric detail; and 13 more

### sculpt_stroke

Sculpt with up to 64 brush strokes in one call (draw, clay, inflate, smooth, flatten, pinch, crease, grab), with optional x/y/z symmetry. Works headless and live, the same way.

- **Nearby jobs:** `brush_stroke` (any of Blender's own brushes); `mesh_edit` (exact edits); `sculpt_detail` (even texture all over)
- **Needs first:** a dense mesh (sculpt_prepare)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"name": "Ball", "strokes": [{"brush": "draw", "path": [[0, 0, 1]], "radius": 0.2, "strength": 1}]}`
- **Replies with:** dabs, name, strokes, vertex_moves
- **Check with:** `mesh_info`, `render`
- **Limits:** Nothing happens on a coarse mesh.
- **Proven for:** Sculpt with the draw brush; Sculpt with the clay brush; Sculpt with the inflate brush; Sculpt with the smooth brush; Sculpt with the flatten brush; Sculpt with the pinch brush; and 4 more

### sculpt_probe

Find the nearest base-surface vertex within a world-space distance. Nearby sheets can compete, so verify the returned anchor. Ties go to the lowest index. Returns seed_world_nm (divide each coordinate by 1 billion for meters).

- **Nearby jobs:** `mesh_info` (whole-mesh numbers)
- **Needs first:** mesh object
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"max_distance": 0.0001, "name": "Patch", "world_point": [0.1234567, 0, 0]}`
- **Replies with:** backend, distance_nm, name, seed_vertex, seed_world_nm

### sculpt_micro_edit

Offset a connected patch of the base mesh on CPU. Smooth falloff uses shortest paths along face edges inside the world-space radius. Requires a local single-user mesh in Object Mode with no modifiers or shape keys. Probe again after geometry or transform changes. Reports unique stored coordinate changes and their maximum world displacement in nanometers, predicted for a dry run.

- **Nearby jobs:** `sculpt_stroke` (visible strokes); `mesh_edit` (exact faces)
- **Needs first:** sculpt_probe
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"expected_seed_world": [0.123456702, 0.0, 0.0], "name": "Patch", "offset": [0, 0, 0], "radius": 0.18, "seed_tolerance": 1e-08, "seed_vertex": 0}`
- **Replies with:** backend, dry_run, max_displacement_nm, name, vertex_moves
- **Check with:** `sculpt_probe`
- **Limits:** Refused if the mesh is shared or has modifiers or shape keys. Try dry_run first.

### sculpt_detail

Add procedural surface detail (clouds, voronoi, noise, marble, stucci, wood, distorted noise) as a displacement, applied by default.

- **Nearby jobs:** `surface_material` (relief without more geometry); `sculpt_stroke` (detail in one place)
- **Needs first:** a dense mesh (sculpt_prepare)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"name": "Ball", "scale": 0.2, "strength": 0.1, "texture": "clouds"}`
- **Replies with:** applied, name, texture
- **Check with:** `render`
- **Proven for:** Add procedural skin, rock or fabric detail

### sculpt_lowpoly

Make a game-ready low-poly copy of a sculpt at a triangle budget (modifiers baked in, source kept). Pair with bake_normals.

- **Nearby jobs:** `lod_make` (several distances at once); `add_modifier` (decimate that stays editable)
- **Needs first:** mesh object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"into": "Low", "name": "Ball", "triangles": 300}`
- **Replies with:** name, source_triangles, triangles, uvs
- **Check with:** `mesh_info`
- **Limits:** Follow with bake_normals to keep the detail.
- **Proven for:** Make low-poly versions at a triangle budget; Bake sculpted detail into a normal map

### bake_normals

Bake the high-poly sculpt's detail into a tangent-space normal map PNG for the low-poly mesh (Cycles, GPU when available), unwrapping it if it has no UVs, and wire the map into its material so export_model carries it.

- **Nearby jobs:** `surface_bake` (colors, roughness and more)
- **Needs first:** high and low mesh in one place
- **Changes:** the scene, and writes files
- **After a crash:** saved at once
- **Example that ran:** `{"high": "Ball", "low": "Low", "output": "n.png", "size": 64}`
- **Replies with:** high, low, material, output, size
- **Check with:** `render`
- **Proven for:** Bake a material's look into a picture on the model; Bake sculpted detail into a normal map

## brushes

### brush_stroke

Stroke any of Blender's own brushes along world points: sculpt (clay strips, pose, cloth, snake hook, mask, face sets...), paint pictures, vertex colours and weights, comb, cut and grow hair, and draw, erase, sculpt and tint Grease Pencil. The path snaps to the surface. Says how much changed. Repeats agree closely, except cloth, snake hook and density brushes, which vary a little. brush_info lists the brushes.

- **Nearby jobs:** `sculpt_stroke` (simple strokes with symmetry); `gp_draw` (clean lines); `surface_material` (paint by rule)
- **Needs first:** object; a canvas for painting (paint_canvas)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"brush": "Draw", "mode": "sculpt", "object": "Ball", "strokes": [{"path": [[-0.3, -1, 0], [0.3, -1, 0]]}]}`
- **Replies with:** brushes, changed, dabs, largest_change, mode, object, strokes
- **Check with:** `brush_info`, `render`
- **Limits:** Says how much changed: 0 means the path missed.
- **Proven for:** Build up clay in strips; Push clay like a thumb; Swell a rounded ridge; Raise an even layer; Cut a sharp groove; Scrape two flat sides with an edge between; and 39 more

### brush_shape

Draw a box, lasso, polygon or line over an object, as seen from view, and act on all it covers, straight through: mask, hide, face_set, trim (cut away), add or join (fill in a solid), flatten to a line, weight_gradient, or on Grease Pencil erase, trim_lines, carve_lines and texture_gradient.

- **Nearby jobs:** `mesh_edit` (pick by rule); `boolean` (cut with a solid)
- **Needs first:** object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"action": "mask", "object": "Ball", "points": [[0, 0, 0], [2, 0, 2]]}`
- **Replies with:** action, changed, largest_change, object, of, reached, shape
- **Check with:** `mesh_info`
- **Limits:** Acts straight through, also on the far side.
- **Proven for:** Mask, group, hide and cut away with a box; Mask, group, hide and cut away with a lasso; Mask, group, hide and cut away with a polygon; Mask, group, hide and cut away with a line; Flatten everything beyond a line; Paint, smear and fade bone weights with a brush; and 3 more

### sculpt_filter

Change the vertex colours of the whole unmasked mesh at once (fill, hue, saturation, contrast, smooth...), or mask everything of one colour.

- **Nearby jobs:** `surface_material` (color by rule); `brush_stroke` (by hand)
- **Needs first:** mesh with vertex colors
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"at": [0, -1, 0], "filter": "mask_by_color", "object": "Ball"}`
- **Replies with:** changed, filter, largest_change, object
- **Check with:** `render`
- **Proven for:** Change the colours of the whole sculpt, and mask one colour

### paint_canvas

Make a picture to paint on. new: a picture wired into the object's material (and a UV map if it has none). layer: a see-through layer over it with opacity and blend. picture: a loose picture, for stencils and brush textures. save: write it to PNG or EXR, one file per UDIM tile.

- **Nearby jobs:** `surface_material` (no painting needed); `show_picture` (a finished picture)
- **Needs first:** mesh with a UV map
- **Changes:** the scene, and writes files
- **After a crash:** saved at once
- **Example that ran:** `{"image": "Skin", "object": "Ball", "width": 64}`
- **Replies with:** channel, image, material, object, size, tiles
- **Check with:** `brush_info`
- **Limits:** Paint lives in the .blend until save.
- **Proven for:** Paint, fill and erase on the model; Soften, smear and clone paint on the model; Paint through a stencil, and paint the stencil itself; Paint with a texture and a shaped brush; Paint one stroke across several UDIM tiles; Paint in layers with opacity and blending

### udim_layout

Spread meshes' UV islands over several UDIM tiles and pack each tile, for more texture detail than one picture holds. Shares by surface area, material or object.

- **Nearby jobs:** `uv_unwrap` (one tile is enough)
- **Needs first:** meshes with UV maps
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"objects": ["Cube"], "tiles": 2}`
- **Replies with:** islands, objects, tiles
- **Check with:** `uv_info`
- **Limits:** Engines often don't read several tiles.
- **Proven for:** Spread islands over several tiles (UDIM); Paint one stroke across several UDIM tiles

### uv_brush

Push UVs around by hand along [u, v] points: grab, pinch, relax (even out inside an island) or rip (tear along the path).

- **Nearby jobs:** `uv_unwrap` (unwrap again)
- **Needs first:** UV map
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"brush": "grab", "object": "Grid", "path": [[0.5, 0.5], [0.6, 0.5]], "radius": 0.2}`
- **Replies with:** brush, corners_moved, islands, islands_before, largest_move, object
- **Check with:** `uv_info`
- **Proven for:** Tear UV islands apart; Push, pinch and relax UVs with a brush

### brush_info

List Blender's brushes by mode, or one brush's settings with their ranges and choices.

- **Nearby jobs:** `describe` (other settings)
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"brush": "Pose", "find": "pose", "mode": "sculpt"}`
- **Replies with:** brush, mode, settings, strength, type

## advanced

### describe

Inspect anything in Blender: a target's settings and values; with props or detail, their types, ranges and enum options. A list with props (meshes/Cube/vertices, co) gives that setting of every item. Or list types (modifier, constraint, strip_modifier, shader_node, geometry_node, compositor_node, texture_node, function_node, socket, roots, operators, operators:<category>), a node type's sockets (node), or an operator's settings (op). Numbers asked for by name come with every digit Blender keeps, and an address that was read is held to what it named then.

- **Nearby jobs:** `list_objects` (overview); `anim_info` (motion); `mesh_info` (geometry)
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"props": ["name"], "target": "Book"}`
- **Replies with:** props, target, type
- **Limits:** Names the settings and ranges set_props takes.

### set_props

Set any of Blender's settings on an addressed target, all or nothing, checked against Blender's types, ranges and enum names. The reply lists what changed, what was not stored exactly, and which handles moved along. An address read earlier that names something else now (after a rename or a reversed curve) is refused. File paths and driver expressions cannot be set.

- **Nearby jobs:** `set_material` (materials); `transform` (placing); `animate` (over time)
- **Needs first:** target address from describe
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"props": {"size": 1.5}, "target": "lights/Lamp"}`
- **Replies with:** changed, set, target
- **Check with:** `describe`
- **Limits:** All or nothing. File paths and scripts are refused.
- **Proven for:** Hide objects from the view or the render; Lock an object against moving; Rename objects and data; Set bone thickness and envelopes; Read and change any setting in the file; Order, blend and hide mask layers; and 50 more

### modifier

Add any of Blender's modifiers (BEVEL, BOOLEAN, NODES, SKIN, REMESH, SHRINKWRAP, CLOTH, FLUID, OCEAN, ...) with settings; NODES takes a node_group ref and named inputs. Removed again if anything fails. apply bakes it.

- **Nearby jobs:** `add_modifier` (the eight common ones); `cloth` (fabric with presets); `boolean` (cut at once)
- **Needs first:** object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"object": "Probe", "type": "WAVE"}`
- **Replies with:** applied, modifier, object, set, type
- **Check with:** `describe`, `mesh_info`
- **Limits:** Order matters: new ones go last.
- **Proven for:** Add a sphere made of quads; Build a surface point by point (retopology); Stack modifiers without changing the mesh; Wrap a clean mesh over a dense one; Work in levels of detail (multires); Wet paint, waves and trails (dynamic paint); and 7 more

### constraint

Add any object or bone constraint (COPY_LOCATION, TRACK_TO, CHILD_OF, IK, DAMPED_TRACK, LIMIT_ROTATION, FOLLOW_PATH, ...) with settings, e.g. target {"ref":"objects/Empty"}.

- **Nearby jobs:** `driver` (any setting that follows another); `set_props` (a plain parent)
- **Needs first:** object and target
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"object": "Mesh", "type": "IK"}`
- **Replies with:** bone, constraint, object, set
- **Check with:** `describe`, `scene_check`
- **Proven for:** Reach with IK and other constraints; Follow a path, look at a target, stick to a surface; Bake constraints and physics into plain keys

### node_graph

Build or edit a node graph in one call: material, world, light, node group (geometry, shader, compositor, texture) or the scene compositor. Adds nodes with settings and input values, links sockets, adds group sockets. Built on a copy and swapped in only if every step works. Nodes that run scripts or touch files are refused.

- **Nearby jobs:** `surface_material` (ready materials); `compositor` (ready picture effects); `set_material` (plain color)
- **Needs first:** node names from describe
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"create": true, "tree": "materials/M"}`
- **Replies with:** created, linked, links, nodes, tree
- **Check with:** `describe`, `render`
- **Limits:** Built on a copy, so a failed graph changes nothing.
- **Proven for:** Group compositing nodes and reuse them; Use every geometry node Blender has, except the seven that read files; Build a node material from scratch; Displace and bump surfaces; Fix lens distortion; Cut and mute links and nodes; and 5 more

### run_op

Run one of Blender's operators (mesh, object, uv, curve, armature, pose, anim, sculpt, paint, particle, rigidbody, ptcache, sequencer, clip, mask, node, transform, ...), e.g. mesh.bevel, mesh.extrude_region_move, uv.smart_project. objects are selected (first is active); mode enters EDIT/SCULPT/POSE/... for the call and returns to object mode. Meshes are restored if it fails. Operators of the graph, dope sheet, NLA, UV, video, clip, mask and node editors work too, with nothing on screen. File, script, preference and window operators are refused.

- **Needs first:** object, mode
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"objects": ["Heavy"], "op": "object.duplicate"}`
- **Replies with:** mesh, op, result
- **Check with:** `describe`, `mesh_info`
- **Limits:** Reports what the operator said, not that it did what you meant. Check it, and prefer a tool of its own when find_tools names one.
- **Proven for:** Edit NURBS surfaces; Edit point clouds; Edit hair curves as points: move, turn, scale, thickness; Line up objects along an axis; Scatter positions and turns at random; Mirror an object; and 88 more

## animation

### armature_new

Build an armature (skeleton) from a bone list in one call: heads, tails, parents, roll, deform flags.

- **Nearby jobs:** `biped_new` (a finished person); `rigify_rig` (a full rig); `creature_new` (an animal)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"bones": [{"head": [0, 0, 0], "name": "A", "tail": [0, 0, 1]}], "name": "Rig"}`
- **Replies with:** bones, name
- **Check with:** `anim_info`
- **Proven for:** Pose bones: move, rotate, scale; Build a skeleton: add, extrude, roll and mirror bones; Move, rotate, scale and shear bones at rest; Set bone thickness and envelopes; Keep and apply a library of poses; Set breakdowns, push and relax a pose in between keys; and 3 more

### rig_bind

Skin meshes to an armature with automatic (heat) weights, envelope weights or empty groups. Reports weighted vertices per bone and any vertices left unweighted. Undone if binding fails.

- **Nearby jobs:** `garment_new` (clothes); `constraint` (stiff parts on a bone)
- **Needs first:** armature and mesh in one place
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"armature": "Rig", "meshes": ["Arm"]}`
- **Replies with:** armature, meshes, weights
- **Check with:** `anim_info`, `render`
- **Limits:** Unweighted vertices stay behind when it moves: check the count.
- **Proven for:** Skin a mesh to a skeleton

### pose_keys

Pose bones and key them on an editable armature: up to 512 poses per call, each a frame plus bone rotations/locations/scales. For a linked active action, opt into a shot-local copy with copy_linked_action. Optional interpolation, easing and looping.

- **Nearby jobs:** `control_keys` (a rig with controls); `keyframe` (whole objects); `pose_library` (a saved pose)
- **Needs first:** armature
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"armature": "Mia", "keys": [{"bones": {"head": {"rotation_deg": [0, 0, 20]}}, "frame": 10}]}`
- **Replies with:** action, armature, channels, frames, keys
- **Check with:** `anim_info`, `render`
- **Limits:** A linked action needs copy_linked_action.
- **Proven for:** Pose bones: move, rotate, scale; Set breakdowns, push and relax a pose in between keys; Skin a mesh to a skeleton

### animate

Keyframe any animatable setting (object location, light energy, material inputs, shape key values, camera focal length, modifier settings...): [[frame, value], ...] on an addressed target, values checked like set_props.

- **Nearby jobs:** `keyframe` (place, turn, size); `edit_keys` (retime what exists); `driver` (follow something); `sound_keys` (follow a sound)
- **Needs first:** target address from describe
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"keys": [[1, [0, 0, 5]], [10, [0, 0, 6]]], "prop": "location", "target": "Book"}`
- **Replies with:** curves, frames, keys, path, prop, target
- **Check with:** `anim_info`
- **Limits:** Adds or replaces keys at the frames given and leaves others.
- **Proven for:** Animate a material; Make face shapes and drive them with keys; Keep your own data on objects (custom properties); Key any setting and choose how it moves; Give each copy of a node effect its own settings, and animate them

### edit_keys

Retime motion that exists: move, stretch, copy or delete keys. Works on every key of the named objects, or only some bones, one setting or a span of frames. Never lands on other keys unless you say replace, and changes only what you name even if objects share the motion.

- **Nearby jobs:** `animate` (new values); `clip_edit` (a character's clip); `nla_strip` (repeat a whole action); `strip_edit` (speed of a video strip)
- **Needs first:** keys (anim_info)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"by": 9, "do": "move", "targets": ["Cube"]}`
- **Replies with:** channels, do, keys, keys_run, now, were
- **Check with:** `anim_info`
- **Limits:** Motion that plays from strips is timed with nla_strip. Repeating a move moves it again.
- **Proven for:** Make a finished motion slower or faster, and move it in time; Delete or copy some keys of a motion and keep the rest

### sound_keys

Make any setting move with a sound: loudness, or the beats, of the whole recording or one band (bass, voice, treble, or [low, high] Hz) becomes keys on a light, a size, a shape key, a material value. Also finds the beats and tempo and can put a marker on every beat.

- **Nearby jobs:** `lip_sync` (speech on a face); `strip_add` (only hear it)
- **Needs first:** sound file
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"audio": "in/beat.wav", "band": "bass", "follow": "beats", "high": 1.8, "low": 1.0, "markers": true, "prop": "scale", "target": "objects/Ball"}`
- **Replies with:** average, beat_count, beats, frames, keys, loudest_at, markers, prop, seconds, target, tempo_bpm
- **Check with:** `anim_info`
- **Proven for:** Move keys with sound

### shape_key

Make a shape key (morph target) by moving, or scaling about their centre, the vertices inside a world-space box or vertex group, with a soft falloff. Animate it with animate on the address it returns.

- **Nearby jobs:** `face_setup` (a whole face); `sculpt_stroke` (change the shape for good)
- **Needs first:** mesh object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"name": "Swell", "object": "Muscle", "scale": 1.6}`
- **Replies with:** animate_with, keys, moved_vertices, object, shape_key
- **Check with:** `anim_info`
- **Proven for:** Make face shapes and drive them with keys

### nla_strip

Place an action as an NLA strip (repeat, scale, blend, extrapolation) to layer and sequence clips; each action exports as its own glTF animation.

- **Nearby jobs:** `edit_keys` (change the keys themselves); `clip_use` (clips on a character)
- **Needs first:** an action (anim_info)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"action": "Wave", "object": "Rig", "repeat": 2, "track": "Base"}`
- **Replies with:** frames, object, strip, track, tracks
- **Check with:** `anim_info`
- **Proven for:** Layer and blend whole actions (NLA)

### bake_anim

Bake constraints, IK, drivers and NLA into plain keyframes (what game engines can play), for an armature's pose or an object's transform.

- **Nearby jobs:** `sim_to_keys` (simulations); `rig_transfer` (a control rig to a clip)
- **Needs first:** motion from constraints or drivers
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"end": 3, "object": "Rig", "start": 1}`
- **Replies with:** action, channels, frames, object
- **Check with:** `anim_info`
- **Proven for:** Reach with IK and other constraints; Drive one setting with others (drivers), with no formula; Bake constraints and physics into plain keys

### turntable

Orbit the camera around an object: parents it to a pivot keyed 0 to 360 degrees, linear and seamlessly looping, and sets the scene frame range.

- **Nearby jobs:** `micro_zoom` (zoom in); `keyframe` (any camera move)
- **Needs first:** object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"frames": 24, "target": "Cube"}`
- **Replies with:** camera, frames, pivot, turns
- **Check with:** `scene_check`
- **Limits:** Changes the frame range.
- **Proven for:** Turntable of a model

### anim_info

Actions and frame ranges; for an object, its action, the frames of every key, channel count, NLA tracks, bones, shape keys and constraints.

- **Nearby jobs:** `motion_info` (walking clips and foot slide); `gp_info` (drawings); `gyroscope` (speed and force)
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"object": "Rig"}`
- **Replies with:** actions, fps, frame_range, object
- **Proven for:** Key any setting and choose how it moves; Turn a curve into keys on every frame and back

## modeling

### mesh_edit

Edit a mesh like a modeler, up to 64 steps in one call: select by rule (facing a direction, inside a box, sharp edges, boundary, material...), then extrude, inset, bevel, loop cut, spin, bisect, bridge, merge, dissolve, delete, fill, solidify, transform and more. Each step reports vertex/face counts; the mesh is restored if any step fails.

- **Nearby jobs:** `precise_model` (exact parts from a script); `sculpt_stroke` (soft shapes); `add_modifier` (stays editable)
- **Needs first:** mesh object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"object": "Rock", "steps": [{"cuts": 9, "op": "subdivide"}]}`
- **Replies with:** faces, object, steps, verts
- **Check with:** `mesh_info`
- **Limits:** One failed step undoes the whole call.
- **Proven for:** Pick things to work on by rule or name instead of pointing; Move, rotate and scale faces, edges and points; Extrude faces along their normals, together or one by one; Inset faces; Bevel edges and points; Cut loops around a shape; and 12 more

### mesh_from_data

Make a validated mesh from vertex positions and face index lists. The complete UTF-8 bridge request (compact JSON with id, op, args and newline) must fit 1 MiB. The vertex count depends on coordinate precision, faces and edges.

- **Nearby jobs:** `add_primitive` (simple shapes); `curve_new` (tubes); `text_new` (letters)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"edges": [], "faces": [], "name": "Street", "vertices": [[0, 0, 0]]}`
- **Replies with:** faces, name, repaired, verts
- **Check with:** `mesh_info`
- **Limits:** About 1 MiB a call.
- **Proven for:** Build a mesh from numbers; Spin a profile into a turned shape; Build a surface point by point (retopology); Find and fix bad geometry

### curve_new

A 3D curve through points (bezier with auto handles, poly or nurbs), optionally a tube (bevel_depth) or ribbon (extrude): pipes, cables, rails, paths for follow-path.

- **Nearby jobs:** `precise_model` (exact sweeps); `road_new` (roads)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"name": "Path", "points": [[30, 0, 0], [40, 0, 0]]}`
- **Replies with:** kind, name, points
- **Check with:** `render`
- **Proven for:** Draw and extend curves; Move, rotate, scale and shear curve points; Set curve thickness and twist; Follow a path, look at a target, stick to a surface

### text_new

3D text with Blender's built-in font: size, extrude depth, bevel, alignment. Convert to a mesh for export.

- **Nearby jobs:** `strip_add` (text over a video); `gp_draw` (hand-drawn letters)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"name": "Label", "text": "I"}`
- **Replies with:** characters, name
- **Check with:** `render`
- **Limits:** One built-in font. Convert before exporting.
- **Proven for:** Write and shape 3D text

### place_many

Put many copies of one or more objects in rows or a ring in one call, each a little different: 40 houses along a street, chairs around a table, columns, trees in an orchard. Copies are ordinary objects that share the original's mesh, and take its children along. With several objects they are mixed evenly. Each copy stands with its lowest point on the ground.

- **Nearby jobs:** `add_primitive` (one copy with its own mesh (kind copy)); `scatter` (thousands over a surface or along a road); `city_new` (a whole city); `add_modifier` (an array that stays one object)
- **Needs first:** an object to copy
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"count": 2, "name": "Row", "objects": ["Lantern"]}`
- **Replies with:** collection, copies, names, objects, seed, shared, size
- **Check with:** `list_objects`, `scene_check`
- **Limits:** At most 5,000 copies. They share one mesh, so an edit to it shows in all; the copies do not follow the original when it moves.

### convert

Convert a curve, text or metaball into a mesh (or a mesh/text into a curve).

- **Nearby jobs:** `modifier` (keep it editable)
- **Needs first:** object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"object": "Cube", "to": "mesh"}`
- **Replies with:** faces, name, type, verts
- **Check with:** `mesh_info`
- **Limits:** The curve or text can't be edited as such afterwards.
- **Proven for:** Model with metaballs that melt together; Write and shape 3D text; Bake a node effect into plain geometry; Build a node tree and put it on an object; Scatter copies over a surface

### boolean

Cut, join or intersect with another mesh (exact solver by default), applied, with the cutter hidden. Cleans slivers and reports watertight plus any warnings.

- **Nearby jobs:** `precise_model` (many exact cuts); `modifier` (a cut that stays editable); `fracture` (break apart)
- **Needs first:** two closed meshes
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"cutter": "c", "object": "b"}`
- **Replies with:** applied, cleaned, faces, object, operation, watertight
- **Check with:** `mesh_info`
- **Limits:** An open mesh gives a bad cut: check watertight first.
- **Proven for:** Cut, join and intersect solids

### mesh_info

Mesh health: counts, triangles, n-gons, non-manifold and boundary edges, loose vertices, zero-area faces, watertight, outward normals, seams, sharp edges, UV maps, materials, bounds.

- **Nearby jobs:** `precise_inspect` (CAD parts); `uv_info` (UV maps); `scene_check` (how it sits in the scene)
- **Needs first:** mesh object
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"object": "A"}`
- **Replies with:** boundary_edges, bounds_max, bounds_min, degenerate_triangles, edges, faces, loose_verts, materials, ngons, non_manifold_edges, normals_outward, object, seams, sharp_edges, triangles, uv_layers, verts, watertight, zero_area_faces
- **Proven for:** Add primitives: cube, spheres, cylinder, cone, plane, torus; Measure sizes and distances; Build a mesh from numbers; Add a sphere made of quads; Move, rotate and scale by exact numbers; Stand one object on another; and 51 more

## uv

### uv_unwrap

Unwrap meshes: smart project, angle based, conformal, minimum stretch, cube, cylinder, sphere or lightmap; optional seams from sharp edges, packing with margin, a shared texel density. Reports per-mesh islands, coverage (summed triangle area estimate), overlap (null when unchecked), out-of-bounds share and texel density. Restored if it fails.

- **Nearby jobs:** `udim_layout` (several tiles); `surface_material` (needs no UV map)
- **Needs first:** mesh object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"method": "cube", "objects": ["Cube"]}`
- **Replies with:** method, objects
- **Check with:** `uv_info`, `uv_checker`
- **Limits:** Replaces the active UV map, so pictures on it shift.
- **Proven for:** Project from a cube, cylinder, sphere or lightmap; Keep several UV maps on one mesh; Unwrap automatically and pack; Move, rotate and scale UVs; Relax stretched UVs; Pin, align, straighten and weld UVs; and 11 more

### uv_info

UV numbers for a mesh: islands, coverage (summed triangle area estimate, counts overlaps and tiling), overlapping (positive-area intersections, null with overlap_reason if work limit exceeded), out-of-bounds share, texel density at a texture size.

- **Nearby jobs:** `uv_checker` (see it); `mesh_info` (geometry)
- **Needs first:** mesh with a UV map
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"object": "A"}`
- **Replies with:** at_texture_px, coverage, coverage_method, islands, layer, layers, object, out_of_bounds, overlap_reason, overlapping, texel_density_px_per_m
- **Proven for:** Unwrap automatically and pack; Make every island the same texel density; Unwrap along seams

### uv_checker

Show a colour-grid checker on meshes to judge stretching in renders; on false puts their materials back.

- **Nearby jobs:** `uv_info` (numbers)
- **Needs first:** mesh with a UV map
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"objects": ["Cube"], "on": true}`
- **Replies with:** checker, objects
- **Check with:** `render`
- **Limits:** Turn it off again before a final render.
- **Proven for:** Use a picture as a texture on a model; Check stretching with a checker picture; Place, move and lock markers by hand

## motion

### biped_new

Make a ready-to-animate character: a named skeleton, a simple skinned body with fingers, and a head with working jaw, lips, eyes, eyelids and brows. Stands at location, faces -Y. Use it as a stand-in or a retarget target.

- **Nearby jobs:** `creature_new` (animals); `armature_new` (only bones); `import_model` (your own character)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"body": true, "name": "Ada"}`
- **Replies with:** armature, bones, face, height_m, mesh
- **Check with:** `motion_info`, `render`
- **Limits:** A stand-in, not a finished hero character.
- **Proven for:** Build a full control rig in one step; Edit a recorded or made clip by hand on the controls

### rig_map

Show which bones a rig uses for each body part (guessed from Mixamo, Rigify, Unreal, VRM, 3ds Max, CMU and SMPL style names and the hierarchy), and correct it with map. Saved on the rig.

- **Nearby jobs:** `rig_info` (a control rig)
- **Needs first:** armature
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"armature": "Ann"}`
- **Replies with:** armature, faces, fingers, leg_m, map, missing, ready_for
- **Check with:** `motion_info`
- **Limits:** Correct a wrong guess with map.

### motion_import

Import motion capture from a .bvh or .fbx file as a clip at the scene's frame rate. Works out the units from the skeleton's height and finds the footsteps. onto puts the motion straight onto your own rig and removes the imported skeleton.

- **Nearby jobs:** `gait_cycle` (make a walk); `clip_retarget` (move a clip to another rig)
- **Needs first:** .bvh or .fbx file
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"name": "Mocap", "onto": "Ann", "path": "mocap/walk.bvh"}`
- **Replies with:** arm_direction_error_deg, armature, clip, frames, in_place, loop, matched, not_matched, planted, seconds, size_ratio, slide_cm, source_fps, speed_mps, units, up, warnings
- **Check with:** `motion_info`
- **Proven for:** Bring motion capture onto a character; Bring in the motion of filmed people from a capture file (BVH or FBX)

### clip_retarget

Move a clip from one humanoid rig to another with different bone names, rest pose, proportions, scale or facing. Limbs keep their direction, travel scales with leg length and planted feet stay locked. Reports arm direction error and foot slide.

- **Nearby jobs:** `clip_use` (same skeleton); `rig_transfer` (onto controls)
- **Needs first:** two mapped rigs (rig_map)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"clip": "WalkGo", "name": "TallGo", "source": "Ann", "target": "Tall"}`
- **Replies with:** arm_direction_error_deg, armature, clip, frames, hips_lowered_cm, in_place, loop, matched, not_matched, out_of_reach_cm, planted, seconds, size_ratio, slide_cm, speed_mps
- **Check with:** `motion_info`
- **Limits:** Look at arm error and foot slide in the reply.

### gait_cycle

Generate a seamless walk, run, sneak, march, tired walk or idle on any mapped biped. Joints follow measurements of real people at that speed and size, the weight balances over the feet, chest and arms counter the legs, and planted feet do not slide. Play it with clip_use. For a walk that starts, turns and stops use walk_path.

- **Nearby jobs:** `walk_path` (turns, starts, stops); `motion_import` (real capture); `clip_use` (a clip that exists)
- **Needs first:** mapped rig (rig_map)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"armature": "Ann", "name": "Walk", "style": "walk"}`
- **Replies with:** armature, clip, cycle_frames, frames, in_place, loop, note, planted_share, seconds, slide_cm, speed_mps, steps_per_minute, stride_m, style
- **Check with:** `motion_info`
- **Limits:** Makes a clip; clip_use plays it.
- **Proven for:** Walk and run cycles with planted feet; Edit a recorded or made clip by hand on the controls

### walk_path

Walk or run a route from where the character stands: weight shifts first, then steps, speeds up, leans through turns with the head leading, slows and stops with feet together. Makes one clip that carries its own travel; play it with clip_use at the same place.

- **Nearby jobs:** `gait_cycle` (walk straight on a loop); `crowd_new` (many people)
- **Needs first:** mapped rig (rig_map)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"armature": "Eve", "name": "Route", "points": [[5, -3], [7, -5]]}`
- **Replies with:** armature, clip, corners_cut_m, frames, in_place, loop, note, route_m, seconds, slide_cm, steps, style, top_speed_mps
- **Check with:** `motion_info`
- **Limits:** Makes a clip; play it with clip_use at the same place.
- **Proven for:** Walk a character along a path without sliding feet

### look_at

Make a character look at things: eyes jump first, the head and neck follow, then the eyes hold with tiny shifts, blinks and small face movement. Goes on top of the body's clips, so place those first; call again to replace it.

- **Nearby jobs:** `constraint` (a machine that points); `control_keys` (by hand)
- **Needs first:** mapped rig; body motion first
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"armature": "Eve", "end": 100, "start": 1, "targets": [{"at": [9, -6, 1.5]}, {"ahead": true, "frame": 60}]}`
- **Replies with:** armature, blinks, bones, clip, eyes, face, face_keys, frames, largest_turn_deg, off_target_deg, targets, track
- **Check with:** `gyroscope`, `render`
- **Proven for:** Make a character look at something with eyes, head and body

### foot_lock

Remove foot sliding from a clip: finds when each foot is planted (or takes contacts), pins it with leg IK and lowers the hips if a leg would overstretch. Writes a new clip and reports slide before and after in cm.

- **Nearby jobs:** `walk_path` (walks without sliding from the start)
- **Needs first:** a clip
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"armature": "Tall", "clip": "TallGo", "name": "TallLocked"}`
- **Replies with:** clip, frames, from_clip, hips_lowered_cm, in_place, loop, out_of_reach_cm, planted, seconds, slide_cm, speed_mps
- **Check with:** `motion_info`

### clip_edit

Make a new clip from another: trim, change speed, mirror left and right, close it into a loop (auto finds the best cycle), or take out forward travel (in_place) so it can repeat.

- **Nearby jobs:** `edit_keys` (one object or a few keys); `nla_strip` (repeat only)
- **Needs first:** a clip (motion_info)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"armature": "Ann", "clip": "Mocap", "in_place": true, "loop": "auto", "name": "Loop"}`
- **Replies with:** clip, found, frames, from_clip, in_place, loop, planted, seam_deg_before, seconds, slide_cm, speed_mps
- **Check with:** `motion_info`
- **Limits:** Makes a new clip and keeps the old.

### clip_use

Play a clip on a rig: start frame, repeats or an end frame, speed, fade from the clip before, and a phase offset so a group does not step in unison. In-place walks also move the rig forward at the matching speed. Call again to continue with the next clip.

- **Nearby jobs:** `nla_strip` (non-character actions)
- **Needs first:** a clip and a rig
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"armature": "Eve", "clip": "Route", "start": 1}`
- **Replies with:** armature, clip, frames, phase, repeats, track
- **Check with:** `motion_info`

### motion_info

List clips with length, speed and loop flags; for one clip, its footsteps and source, and with armature, whether it fits that rig plus measured foot slide, floor contact and loop seam.

- **Nearby jobs:** `anim_info` (any other motion)
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"armature": "Ann", "clip": "Loop"}`
- **Replies with:** clip, contacts, frames, in_place, kind, loop, measured, rig, seconds, source, speed_mps, travel_m

### face_setup

Give a face the controls that face_keys and lip_sync use. Finds existing shape keys (ARKit, VRM, Oculus names), takes a map for other names, or makes 11 to 16 new ones from landmarks in world space. Lips part only where the mesh has a mouth opening.

- **Nearby jobs:** `shape_key` (one shape)
- **Needs first:** face mesh
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"landmarks": {"mouth": [0, -0.95, 4.7], "mouth_width": 0.5}, "object": "Mask"}`
- **Replies with:** controls, expressions, lip_sync_ready, made, missing, object
- **Check with:** `face_keys`
- **Limits:** Lips open only if the mesh has a mouth opening.

### face_keys

Key facial expressions over time (happy, sad, angry, surprised, afraid, disgusted, thinking, neutral, or single controls 0 to 1), and add natural random blinks.

- **Nearby jobs:** `lip_sync` (speech); `look_at` (eyes on a target)
- **Needs first:** face_setup
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"keys": [{"expression": "neutral", "frame": 1}, {"expression": "happy", "frame": 12}], "object": "AdaHead"}`
- **Replies with:** action, frames, keys, moved, object
- **Check with:** `render`
- **Proven for:** Lip sync and facial expressions

### lip_sync

Move the mouth to a voice recording (WAV, FLAC, OGG, MP3), analysed locally: loudness and vowel shape drive jaw and lips. It hears sounds, not words; for exact timing pass cues. Drives face controls, a jaw bone, or both, and adds the sound to the sequencer.

- **Nearby jobs:** `face_keys` (moods); `sound_keys` (other things that follow sound)
- **Needs first:** face_setup or jaw bone; sound file
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"audio": "audio/line.wav", "object": "AnnHead", "start": 1}`
- **Replies with:** action, frames, from, keys, moved, object, seconds, shapes, sound
- **Check with:** `render`
- **Limits:** Hears sounds, not words: give cues for exact timing.
- **Proven for:** Lip sync and facial expressions

## crowds

### creature_new

Make a ready animal for herds and flocks: a rig, a simple skinned body and looping clips. quadruped gets <name>Graze, Walk, Trot and Gallop with hooves that hold the ground; bird gets Flap and Glide; fish gets Swim. Faces -Y. A stand-in: use your own rigged model and clips for close-ups.

- **Nearby jobs:** `biped_new` (people); `rigify_rig` (rig your own animal)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"kind": "bird", "location": [53, 0, 0], "name": "Gull"}`
- **Replies with:** armature, clips, kind, mesh, note, size_m
- **Check with:** `motion_info`
- **Limits:** A stand-in for groups, not for close-ups.

### crowd_cast

Prepare who can appear in a crowd: bakes looping clips of 1 to 16 rigged characters (or still meshes) into light pose copies, plus steps between gaits, and lets materials vary in color per agent. A mapped biped without clips gets idle, walks and runs made for it. The originals stay as they are. Then call crowd_new.

- **Nearby jobs:** `crowd_new` (a cast exists already)
- **Needs first:** characters with clips
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"members": [{"object": "Ada"}], "name": "People"}`
- **Replies with:** cast, members, note, poses
- **Check with:** `crowd_info`
- **Proven for:** Animate crowds, herds and flocks

### crowd_new

Fill the scene with up to 5000 agents of a cast. walk: people follow routes and step around each other and obstacles. herd: animals move together over the ground. flock: birds or fish in 3D. They run from threats, change clip with speed, and never share a phase. The whole path is worked out now, so any frame renders alone. Reports the closest gap and foot slide.

- **Nearby jobs:** `scatter` (things that stand still); `micro_swarm` (tiny copies); `traffic_new` (cars); `world_apply` (people on the trails of an editable world)
- **Needs first:** crowd_cast
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"cast": "Animals", "groups": [{"count": 10, "start": {"center": [0, 40, 0], "radius": 6}}], "kind": "herd", "name": "Herd", "threats": [{"object": "Wolf", "radius": 9}]}`
- **Replies with:** agents, alarmed_share, clip_share, closest_gap_cm, crowd, foot_slide_cm, frames, frames_with_contact, kind, speed_mps
- **Check with:** `crowd_info`
- **Proven for:** Animate crowds, herds and flocks

### crowd_info

List crowds and casts; for one crowd, its measured speed, closest gap, frames with contact, share of each clip and foot slide in cm. near finds agent numbers for crowd_promote.

- **Nearby jobs:** `world_report` (cost of the scene)
- **Needs first:** crowd
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"crowd": "Street", "near": {"count": 2, "frame": 48, "point": [0, -4, 0]}}`
- **Replies with:** agents, arrived_share, clip_share, closest_gap_cm, crowd, foot_slide_cm, frames, frames_with_contact, kind, near, promoted, speed_mps

### crowd_promote

Turn chosen agents into full rigged characters for close-ups, posing or GLB export. Each keeps its path, timing, size and colors, its planted feet are pinned to the ground, and its copy in the crowd is hidden.

- **Nearby jobs:** `biped_new` (a new character)
- **Needs first:** crowd
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"agents": [9], "crowd": "Street", "prefix": "Hero"}`
- **Replies with:** collection, crowd, note, promoted
- **Check with:** `crowd_info`

## dragon

### dragon_new

Make a long wingless dragon in two colors, ready for close-ups: scales, belly plates, antlers, mane, whiskers, a calm face with lids and a jaw that opens, four clawed legs and a full skeleton. Faces -Y. Then give it a flight with dragon_act.

- **Nearby jobs:** `creature_new` (horses, birds and fish for groups); `biped_new` (people)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `scene_check`
- **Limits:** Its skeleton is its own: dragon_act moves it, or pose it by hand with pose_keys.

### dragon_act

Fly a dragon from a score in seconds: a path through the air, how it swims, what its head does, bites, blinks and fish it eats. The body follows its own path like a river and leans into turns; the head stays steady. Reports speed, lean, pull in g, how close the mouth comes to each fish and where the water is touched. Call it again to change the whole flight.

- **Nearby jobs:** `walk_path` (people on a path); `keyframe` (anything else)
- **Needs first:** dragon_new
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `anim_info`, `scene_check`
- **Limits:** Writes the whole flight again; keys you changed by hand on that dragon are replaced.

### dragon_fire

Let a dragon breathe fire between two moments: rolling flames from the mouth with their own light. Hangs on the head, so it follows any change of the flight.

- **Nearby jobs:** `gas_sim` (fire that is simulated and meets things)
- **Needs first:** dragon_act
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `scene_check`

### mountains_new

Stand a scene in a far country of steep limestone mountains with trees on their ledges and mist between them, as in Chinese ink painting. The ground around the scene goes on without a seam, and the scene itself stays as it is and clear of mist. Can carry a lake on to the horizon.

- **Nearby jobs:** `terrain_new` (land one can walk on)
- **Needs first:** the ground mesh of the scene
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `scene_check`, `world_report`
- **Limits:** Only a backdrop: nothing on it can be edited by rule later, only by hand.

### mountains_peak

Add one great snow mountain far behind the others, a wide volcano like Fuji with a crater rim, snow down its gullies and forest at its foot.

- **Nearby jobs:** `terrain_new` (a mountain one can climb)
- **Needs first:** mountains_new
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `scene_check`
- **Limits:** Camera clipping must reach it: camera_lens.

### mountains_cave

Add a rock hill with a deep cave in it, glowing from inside: a home for something large to come out of. It stands on the land that mountains_new made.

- **Nearby jobs:** `terrain_shape` (hollows in terrain)
- **Needs first:** mountains_new
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `scene_check`

### water_spray

Throw up water where things meet it: splashes with a crown of drops, the spray of something swimming fast, drips off what comes out. Each drop flies by gravity and air, and any frame can be shown on its own. dragon_act lists where the water is touched. For waves on the water itself use water_surface.

- **Nearby jobs:** `liquid_sim` (pouring and filling); `water_surface` (waves and wakes); `impact_debris` (dust and chips)
- **Needs first:** animated objects or known times
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `scene_check`
- **Limits:** Drops do not push the water back.

### plants_clear

Remove the loose plants of one layer that stand under water or under another surface. Plants above it stay. With ground, the plants go wherever that ground lies under the surface, even if they hang in the air over a lake that was dug later; plants on the banks stay, and settle sets those down that hang over or under a bank that was reshaped. only_count says how many without changing anything. Ask first if an artist placed them.

- **Nearby jobs:** `scatter` (make a layer again with other rules); `delete_object` (the whole layer)
- **Needs first:** the surface above them
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `list_objects`
- **Limits:** Save a checkpoint first; use only_count to see how many. Plants an artist pasted before a lake was dug hang over it: give ground, and settle for the banks.

### sun_glow

Put a sun one can look at into the sky, a bright disc with a soft glow, just where a sun lamp shines from. The sky, the lamp and the light in the scene stay as they are.

- **Nearby jobs:** `world_sky` (a whole new sky with its own sun); `add_light` (light itself)
- **Needs first:** a sun lamp
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `scene_check`
- **Limits:** It gives no light of its own.

### camera_shots

Cut a film from several cameras in one call: each shot gets its own camera on a smooth path, standing still or riding along with something that moves, looking at one or more moving things, and the scene switches to it on time. Finish the movement first; call again with replace after changing it. Reports how fast each camera turns.

- **Nearby jobs:** `set_camera` (one still camera); `camera_lens` (lens and focus of one camera); `storyboard` (plan before there is a scene)
- **Needs first:** finished movement
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `frame_check`, `anim_info`
- **Limits:** Follows what moves now: call again with replace when that changes.

## precision

### precise_model

Build hard-surface/CAD parts in milliseconds with the in-server precision kernel (no Blender start). Each statement adds or edits a named part; parts persist across calls. strict (default true) rolls back a script that breaks watertightness. place=true puts the parts in Blender as meshes (replacing same names); preview=true returns an instant image. Lint problems (overlaps, floating parts, slivers) are reported.
Sculta-Pipe (Z-up, watertight, default m; scalars persist):
# starts a comment. // is floor division.
name = expr | op (multi-line |; _tmp local; del("name"); def f(a=1)=expr; [e for i in range(n)], [e for i in xs], [e for (x,z) in pairs] (a mesh list pipes as its union; [..]+[..]; add/cut/union([..])); len(list or string), sum(numbers); math +-*/ // % sqrt sin cos tan asin acos atan atan2 abs pi; + joins strings and numbers ("tile_"+i); last exports; pass --scene (CLI) or scene=true (MCP) to export/render ALL parts).
Prims (at=(x,y,z)|[...], z0=Z, rot=(rx,ry,rz)):
box(sx,sy,sz) cyl(r,h,segs=32,axis=z) [6:k*60deg] cone(r0,r1,h,segs=32) sphere(r,segs=32,rings=) icosphere(r,subdiv=1) torus(R,r,segs=32,rings=) pipe(ro,ri,h)
revolve([(r,z),...],segs=32) extrude2d([(x,y),...],z0,z1,holes=) loft([(z,[(x,y),...]),...],t=0) sheet([[(x,y,z),...],...],t=0.02,closed=false) gear(z,m=,h=,bore=)
arc_tube(center=,rx=,rz=,start=-90,end=90,r=) tube([(x,y,z),...],r=) thread(r0,r1,pitch,turns) text3d("T",height=,depth=)
Ops (| or op(m,...); add/cut take at=):
add(b,at=) cut(b,at=) intersect(b) mirror(x|y|z) array(n,step) radial(n,r=,axis=z) shell(t,open_top=true) subsurf(levels=1,crease=false)
bevel(edges,w,segs=1) [vertical|top_rim|bottom_rim|outer_rim|sharp|seam|between(a,b)|all] extrude(faces,d) inset(faces,amt,depth=0) [top|bottom|sides|all]
move(x,y,z) rot(rx,ry,rz) scale(sx,sy,sz) align(x|y|z,min|center|max,val) on(base) align_z0(z)
mat(name,color=(r,g,b[,a]),metallic=0,roughness=0.5,alpha=1,emissive=(r,g,b),transmission=0,double_sided=false) color(r,g,b[,a]) smooth(angle=35) flat() group(path) inst(p,at=,rot=,group=) units("mm") [m|cm|mm|um|in|ft] clearance(a,b) section(part,z) features(part)
Topics (inspect): deform(solidify,deform) curves(bezier,nurbs,sweep) uv(unwrap,tangents,decimate,vcolor) remesh(remesh,bisect,load) scene(group,inst,decal_anchor)

- **Nearby jobs:** `mesh_edit` (change a mesh in the scene); `add_primitive` (rough shapes)
- **Changes:** the scene
- **After a crash:** saved at once
- **Example that ran:** `{"code": "flange = flange | cut(cyl(0.1, 1, at=(0, 0.8, 0)))", "place": true}`
- **Replies with:** ms, parts, placed, text
- **Check with:** `precise_inspect`
- **Limits:** Its own language: precise_inspect explains topics.
- **Proven for:** Hard-surface CAD parts with exact edges

### precise_inspect

Precision scene facts: all parts (bbox, volume, watertight), one part's features (holes, bosses, planes), a full lint (contacts, overlaps, floating parts, defects), or a language topic.

- **Nearby jobs:** `mesh_info` (Blender meshes)
- **Needs first:** precise_model
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"part": "flange"}`
- **Replies with:** text
- **Proven for:** Hard-surface CAD parts with exact edges

### precise_tx

Precision scene history: checkpoint (named), rollback (to a tag or the latest), undo the last script, or reset to empty.

- **Nearby jobs:** `checkpoint` (the whole scene)
- **Needs first:** precise_model
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"action": "reset"}`
- **Replies with:** text
- **Check with:** `precise_inspect`
- **Limits:** Only CAD parts, not the rest of the scene.

### precise_export

Write precision parts to a file in the workspace: .glb .obj .stl .3mf .step .svg (engineering drawing) or .png (preview, returned inline).

- **Nearby jobs:** `export_model` (game engines)
- **Needs first:** precise_model
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"output": "models/same0.glb", "part": "flange"}`
- **Replies with:** ms, output, text
- **Check with:** `precise_inspect`

### precise_place

Put precision parts into the Blender scene as meshes (n-gons kept), replacing objects with the same name but keeping their materials. Reports watertightness as Blender sees it.

- **Nearby jobs:** `precise_model` (place true does it in one call)
- **Needs first:** precise_model
- **Changes:** the scene
- **After a crash:** saved at once
- **Example that ran:** `{"collection": "Hardware", "parts": ["nut"]}`
- **Replies with:** placed, text
- **Check with:** `mesh_info`
- **Limits:** Replaces objects with the same names.
- **Proven for:** Hard-surface CAD parts with exact edges

## render

### job

Run a long call (rendering, baking, simulating) in the background. start {tool, args} answers at once with a job id. status or wait (up to 50 seconds) tells how far it is and gives the result; stop ends it at the next safe point; continue picks up one that was stopped or interrupted, also in a later session, and a picture sequence then renders only what is missing (in an open window all of it). minutes stops it when the time is up.

- **Nearby jobs:** `batch` (several quick calls in one); `render_animation` (a short sequence you can wait for)
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"action": "stop", "now": true}`
- **Replies with:** at, job, receipt, result, seconds, state, tool
- **Limits:** A stopped picture sequence keeps its pictures. A video or a bake starts again from its beginning. While a job runs, other calls that need the scene are turned away.

### render_animation

Render the timeline to a video (.mp4/.mkv H.264, .webm VP9, .mov ProRes) or to an image sequence (frames = path prefix, format png/jpeg/exr/webp). Video requires step=1. Larger steps sample image sequences only. For sequences, written counts images saved by this call, including separate views, and files lists the first 20 paths. A sequence that was interrupted continues when the same call is made again: kept counts the images that were already finished. In an open window it renders all again, because anything may have been changed by hand; the error names the start for the rest. Start, end, step and nominal integer fps override the scene for this render only. Video reports fps and the scene divisor fps_base. The configured rate is fps / fps_base. Engine also applies to the shot scenes of an animatic. GPU when available.

- **Nearby jobs:** `job` (a render longer than a minute); `render` (one frame); `edit_export` (hand the edit to another program); `layers_render` (layers for compositing)
- **Needs first:** camera, light, motion
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** `{"device": "cpu", "end": 1, "frames": "own/f_", "start": 1}`
- **Replies with:** device, engine, files, frames, samples, seconds, size, written
- **Check with:** `picture_scopes`
- **Limits:** Try a few frames first. Size and samples not given come from the scene; the engine is cycles unless given. What is given is for this picture only; render_settings changes the scene.
- **Proven for:** Export the edit as a film with sound; Render an animation to pictures and to video; Lay movies, pictures, sound, titles and colour on a timeline; Move a cut to and from other editing programs as OpenTimelineIO; Move a cut to and from other editing programs as an EDL; Place, move and lock markers by hand

### draft_check

How much worse is a draft than the finished picture, and how much time does it save? Renders up to 6 draft settings and a clean Cycles reference of the same frames, and compares them in linear light on 32-bit pictures. Reports error in percent of the picture's own strength, the worst place, change in brightness, flicker between neighboring frames, seconds per frame, and the noise the reference itself has. With limits it says which drafts keep them and which is cheapest. Leaves the scene as it was.

- **Nearby jobs:** `render_animation` (the shot itself); `style_measure` (how close a look is)
- **Needs first:** camera and lights
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** `{"device": "cpu", "drafts": [{"samples": 8}], "height": 64, "reference_samples": 64, "width": 96}`
- **Replies with:** device, drafts, frames, measured_on, reference, size
- **Limits:** Times are one measurement each on this computer. An EEVEE draft differs in look too, not only in noise.

### render_passes

Render one frame with extra passes (depth, mist, normal, position, vector, UV, AO, emission, shadow, light components, object/material index, cryptomatte) into a multilayer EXR for compositing or game masks. Returns the channel list.

- **Nearby jobs:** `layers_render` (many layers and frames); `handoff_pack` (for AI video)
- **Needs first:** camera
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** `{"engine": "cycles", "height": 32, "output": "p.exr", "passes": ["z", "normal", "cryptomatte_object"], "samples": 1, "width": 48}`
- **Replies with:** bytes, channels, engine, output, samples, size
- **Proven for:** Render passes for a compositor (EXR, cryptomatte)

### view_render

Pictures an ordinary camera does not make, with a record of how they were projected. plan: straight-on views from top, front and so on, laid out in line as on a drawing, to a printed scale (1:50 at 300 dpi) or in px_per_m; cut opens a house at a height. panorama: all around, equirectangular. fisheye. stereo: a pair for two eyes. stereo_panorama: all around for two eyes (cycles only). points tells where objects or places are in the picture, and for two eyes how far apart. Lengths measured in a plan are true. Uses a camera of its own and leaves the scene as it was. Settings that mean nothing for a kind are refused.

- **Nearby jobs:** `render` (an ordinary picture); `camera_lens` (change a camera of the scene)
- **Needs first:** objects
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** `{"at": [0, 0, 1.4], "engine": "eevee", "kind": "panorama", "look": "standard", "output": "round.png", "points": ["Table"], "samples": 8, "width": 400}`
- **Replies with:** device, engine, kind, output, points, samples, seam, seconds, size, views
- **Check with:** `scene_check`
- **Limits:** A still picture, not a film. The scene's compositor is left out. A house stays closed in a plan unless cut is given. For a headset, make width 4096 or more.

### camera_lens

Set the camera lens: perspective/orthographic/panoramic, focal length, sensor, ortho scale, clipping, lens shift and depth of field (focus on an object or a distance, f-stop). All values are checked before any is applied.

- **Nearby jobs:** `set_camera` (place and aim)
- **Needs first:** camera
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"camera": "Camera", "shift": [0, 0.0]}`
- **Replies with:** camera, dof, fstop, lens_mm, type
- **Check with:** `scene_check`, `render`
- **Proven for:** Aim cameras: lens, depth of field, shift, orthographic, panorama

### light_rig

Light a subject with a preset rig aimed at it: three_point (key, fill, rim), studio (soft top + sides + back), rim (two back lights), outdoor (sun). A new rig replaces the previous one. Power scales with subject size; kelvin sets the colour.

- **Nearby jobs:** `add_light` (one light); `world_sky` (outdoors)
- **Needs first:** subject
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"preset": "studio", "target": "Crate2"}`
- **Replies with:** kelvin, lights, preset, replaced
- **Check with:** `render`, `picture_scopes`
- **Limits:** A new rig replaces the last.
- **Proven for:** Add cameras and lights and aim them; Render a still with each engine; Render passes for a compositor (EXR, cryptomatte); Aim cameras: lens, depth of field, shift, orthographic, panorama; Split a scene into view layers; Hide things from the camera, shadows or reflections; and 7 more

### world_sky

Set the world background and ambient light: physical sky (sun elevation, altitude, air/dust/ozone), a two-colour gradient, an HDRI image from the workspace, or a flat colour. Strength and rotation for all.

- **Nearby jobs:** `set_world` (flat color); `light_rig` (lamps)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"kind": "sky", "sun_elevation_deg": 20}`
- **Replies with:** kind, world
- **Check with:** `render`, `picture_scopes`
- **Proven for:** Light a scene with a picture of the sky, a physical sky or a colour; Place, move and lock markers by hand

### render_settings

Scene-wide render settings in one call: fps, frame range, motion blur (true or shutter 0.01-2), exposure, gamma, contrast look (AgX or Filmic: very_low..very_high, punchy, greyscale), simplify (true or max subdivision), Cycles bounces and caustics, persistent data for faster animation renders.

- **Nearby jobs:** `color_manage` (color pipeline); `style_apply` (a whole look)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"fps": 24, "frame_range": [1, 96]}`
- **Replies with:** fps, frames, look, set, view
- **Check with:** `describe`
- **Limits:** Stays on the scene for later renders.
- **Proven for:** Set quality: samples, bounces, denoise, motion blur, exposure and view

### compositor

Build a compositor effect chain on the render (applied to render, render_animation and render_sprites): glare/bloom, exposure, contrast, hue/saturation, colour balance, vignette, lens distortion and dispersion, blur, sharpen, denoise, tint, mask cut-outs, green-screen keying, render over footage. Start from the render or from a movie clip; view layers are put together by depth, so call this after view_layers. The whole chain is checked first and replaces the previous one; an empty list turns it off.

- **Nearby jobs:** `node_graph` (own graph); `strip_edit` (color on a video strip)
- **Needs first:** camera or clip
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"effects": [{"effect": "mask", "mask": "Box"}], "source": {"clip": "Shot"}}`
- **Replies with:** compositor, effects, nodes, source
- **Check with:** `render`, `picture_scopes`
- **Limits:** Replaces the chain that was there.
- **Proven for:** Key a green screen; Put a render over filmed footage; Cut out with a mask; Turn a cut-out into an outline that can be edited by hand; Put CG behind a filmed subject; Finish a picture: glow, colour, vignette, lens, blur, sharpen, denoise; and 1 more

## rigging

### control_rig

Build a full control rig on a biped skeleton in one step: root, body, hips, spine, neck, head, shoulders, IK and FK arms and legs, foot roll, finger sliders, eyes and jaw, with human joint limits. The skeleton, its skin and its clips stay as they are. Needs a rig that rig_map understands. remove takes it off again.

- **Nearby jobs:** `rigify_rig` (Blender's own rig, also for animals); `pose_keys` (no controls needed)
- **Needs first:** mapped biped (rig_map)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"armature": "Ann", "remove": true}`
- **Replies with:** armature, removed_bones
- **Check with:** `rig_info`
- **Proven for:** Build a full control rig in one step; Edit a recorded or made clip by hand on the controls

### control_keys

Pose and key a control rig by control name: hand.L, foot.R, body, hips, head, elbow.L, fingers.L, lower_arm.L... Places are in world meters. Hands told only where to go get a natural elbow and wrist. Switches a limb to IK or FK as needed and reports what is out of reach or beyond a joint. rig_info lists the controls.

- **Nearby jobs:** `pose_keys` (plain bones); `pose_library` (saved poses)
- **Needs first:** control_rig
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"armature": "Ann", "keys": [{"controls": {"head": {"turn_deg": [0, 30, 0]}}, "frame": 1}], "on_top": true}`
- **Replies with:** action, armature, frames, keys
- **Check with:** `rig_info`, `render`
- **Limits:** Reports what is out of reach.
- **Proven for:** Build a full control rig in one step; Edit a recorded or made clip by hand on the controls

### rig_switch

Switch a control rig without a jump: limbs between IK and FK, what a control follows (its space), joint limits, or the whole rig between controls and plain clips. The pose is matched and keyed. Reports how far the body moved.

- **Nearby jobs:** `rig_transfer` (move whole clips)
- **Needs first:** control_rig
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"armature": "Ada", "limbs": ["arm.R"], "to": "fk"}`
- **Replies with:** armature, body_moved_mm, body_turned_deg, frame, keyed, limbs
- **Check with:** `rig_info`
- **Proven for:** Build a full control rig in one step

### rig_transfer

Copy a clip (motion capture, walk cycle) onto the controls so it can be edited by hand, or turn control animation back into a clip that plays on any rig with the same skeleton. Reports the largest difference in mm and degrees.

- **Nearby jobs:** `clip_retarget` (another skeleton); `bake_anim` (other constraints)
- **Needs first:** control_rig and a clip
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"armature": "Ann", "name": "Looking", "to": "clip"}`
- **Replies with:** armature, clip, controls, controls_action, frames, in_place, loop, slide_cm
- **Check with:** `rig_info`, `motion_info`
- **Proven for:** Edit a recorded or made clip by hand on the controls

### rig_info

A control rig's controls with place, sliders and spaces, its settings, which limbs are IK or FK, and joints asked to go beyond their limits.

- **Nearby jobs:** `rig_map` (which bone is what); `anim_info` (plain armatures)
- **Needs first:** control_rig
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"armature": "Ada"}`
- **Replies with:** action, armature, beyond_joint_limits, controls, controls_on, drivers, joint_controls, limbs, settings
- **Proven for:** Build a full control rig in one step

### rigify_rig

Generate a complete Rigify rig (Blender's own rig builder) for a human, horse, cat, wolf, bird, shark or other animal, sized and placed to fit, and optionally skin meshes to it. For a biped that must play motion clips use control_rig.

- **Nearby jobs:** `control_rig` (clips must play on it); `armature_new` (own bones)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"height": 1.6, "kind": "horse", "name": "Horse"}`
- **Replies with:** armature, bones, collections, controls, height_m, kind, moves_the_mesh, note, sliders
- **Check with:** `anim_info`
- **Proven for:** Build an animal rig with Rigify

### driver

Make one setting follow others with no formula: read settings, custom properties, an object's or bone's movement, a distance or an angle, combine them (average, sum, min, max) and map the result through [in, out] points. Works on objects, bones, lights, materials, shape keys and modifiers.

- **Nearby jobs:** `constraint` (follow another object's place); `animate` (over time)
- **Needs first:** target address from describe
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"from": [{"distance": ["Door", "Guest"]}], "index": 2, "map": [[1, 90], [4, 0]], "prop": "rotation_euler", "target": "objects/Door"}`
- **Replies with:** gives, index, now, prop, reads_in, target
- **Check with:** `describe`
- **Limits:** Set from numbers, never from a typed formula.
- **Proven for:** Drive one setting with others (drivers), with no formula

### custom_props

Read, set or remove your own data on an object, bone, mesh, material, collection or scene: numbers with limits, yes/no, text, colors, vectors, choices. Drivers and animate can use them, and export_model writes an object's as extras for game engines.

- **Nearby jobs:** `set_props` (Blender's own settings)
- **Needs first:** target address
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"set": [{"max": 100, "min": 0, "name": "health", "value": 80}, {"name": "loot", "value": "key"}], "target": "objects/Cube"}`
- **Replies with:** properties, target
- **Check with:** `describe`
- **Proven for:** Keep your own data on objects (custom properties)

### pose_library

Save poses and use them again: whole body or some bones, mirrored left to right, blended in by amount, on any rig with the same bone names at any size. Poses are Blender pose assets, and export and import carry them between projects.

- **Nearby jobs:** `pose_keys` (one-off pose)
- **Needs first:** armature
- **Changes:** the scene, and writes files
- **After a crash:** saved at once
- **Example that ran:** `{"action": "delete", "name": "Punch"}`
- **Replies with:** deleted, left
- **Check with:** `anim_info`
- **Proven for:** Keep and apply a library of poses

## vfx

### rigid_body

Make meshes rigid bodies (active fall and collide, passive stay put) with shape, mass, friction, bounce, damping; also sets world gravity, substeps and the simulation frame range. remove takes them out.

- **Nearby jobs:** `matter` (real substances together); `strike` (a single hit); `fracture` (breaking)
- **Needs first:** mesh objects
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"objects": ["Box"], "type": "active"}`
- **Replies with:** objects, shape, type, world_frames
- **Check with:** `physics_info`, `bake_physics`
- **Limits:** Not on objects that share a cloth or matter simulation.
- **Proven for:** Drop, collide, stack and join rigid bodies

### rigid_connect

Join two rigid bodies with a constraint: fixed (breakable for destruction), point, hinge (with angle limits), slider, piston, generic, spring or motor.

- **Nearby jobs:** `fracture_bond` (pieces of a broken thing); `constraint` (no physics)
- **Needs first:** two rigid bodies
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"a": "P0", "b": "P1", "name": "J0", "type": "hinge"}`
- **Replies with:** a, b, breakable, constraint, type
- **Check with:** `physics_info`
- **Proven for:** Drop, collide, stack and join rigid bodies

### particles

Add a particle system to a mesh: emitter (count, emit frames, lifetime, velocity, gravity, size, spin; rendered as halos, paths, an object or a collection) or hair (length, segments, children). remove takes it off.

- **Nearby jobs:** `scatter` (things that lie still); `gas_sim` (smoke); `liquid_sim` (water); `impact_debris` (chips from a hit)
- **Needs first:** mesh object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"count": 10, "emitter": "Mesh"}`
- **Replies with:** count, emitter, kind, render, system
- **Check with:** `physics_info`
- **Limits:** Follow with bake_physics.
- **Proven for:** Grow hair or grass on a model; Rain, sparks and dust (particles)

### force_field

Add a force field that pushes particles, cloth, soft and rigid bodies: wind, force, vortex, turbulence, drag, harmonic, magnetic, charge, fluid flow.

- **Nearby jobs:** `forces` (gravity and wind for everything)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"kind": "drag", "name": "drag", "strength": 5}`
- **Replies with:** field, kind, strength
- **Check with:** `physics_info`
- **Proven for:** Wind, vortex, turbulence and other forces

### cloth

Make a mesh cloth with a fabric preset (cotton, silk, denim, leather, rubber), stiffness scale, quality, pinning (a vertex group, or the top share of vertices along an axis), pressure for inflatables, thickness and self collision.

- **Nearby jobs:** `garment_new` (clothes for a character); `matter` (fabric among other materials)
- **Needs first:** mesh with enough vertices
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"object": "Sheet", "preset": "cotton"}`
- **Replies with:** object, pin_group, pinned, preset, pressure, self_collision
- **Check with:** `physics_info`, `bake_physics`
- **Limits:** Falls right through anything without collision.
- **Proven for:** Cloth that hangs and folds

### garment_new

Dress a character: a shirt, trousers, skirt, dress or cape cut to its own body, with clean hems. It bends with the skeleton and stays outside the skin and the clothes already worn, so make the inner layer first. Skirts, dresses and capes can hang and swing as cloth.

- **Nearby jobs:** `cloth` (a flag or curtain); `rig_bind` (clothes you already have)
- **Needs first:** body on an armature
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"body": "AdaBody", "cloth": false, "color": [0.45, 0.03, 0.05], "kind": "cape", "name": "Cape"}`
- **Replies with:** armature, body, cloth, ease_m, garment, hidden_body_points, kind, points
- **Check with:** `render`
- **Limits:** Inner layers first.

### contact_marks

Footprints, tyre tracks, wet trails and paint left where moving things touch a surface. dent: a soft layer (snow, sand, mud) lies on the ground and is pressed down to the exact shape of what stepped in it. wet and paint: the material changes where it was touched, and can dry again. Only the ground near the contacts is refined. Any frame renders alone. Animate first, then call this; call again after changing the animation.

- **Nearby jobs:** `impact_debris` (chips); `wet_surface` (wet all over)
- **Needs first:** objects that already move
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"depth": 0.08, "frames": [1, 100], "ground": "Snow", "look": "dent", "touching": ["AdaBody"]}`
- **Replies with:** attribute, deepest_m, frames_touched, ground, look, marked_points, marked_share, materials, points
- **Check with:** `render`
- **Limits:** Run again after changing the motion.

### soft_body

Make a mesh a soft body (jelly, bouncing, wobbling): mass, stiffness, bend, friction, goal (how strongly it keeps its shape) and self collision. On one that exists, what you leave out stays.

- **Nearby jobs:** `matter` (flesh and jelly with real numbers); `cloth` (thin things)
- **Needs first:** mesh object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"goal": 0.5, "object": "Cube", "stiffness": 0.5}`
- **Replies with:** goal, mass, object
- **Check with:** `physics_info`, `bake_physics`
- **Proven for:** Jelly and rubber (soft bodies)

### collision

Let meshes block cloth, soft bodies and particles: damping, friction, thickness, particle bounce and friction, stickiness, kill particles on contact.

- **Nearby jobs:** `rigid_body` (solid things that hit each other)
- **Needs first:** mesh objects
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"friction": 5, "objects": ["Ground"]}`
- **Replies with:** objects
- **Check with:** `physics_info`
- **Proven for:** Cloth that hangs and folds; Jelly and rubber (soft bodies)

### fluid

Set up a Mantaflow smoke, fire or liquid simulation by hand (liquid_sim and gas_sim do it in one call, and liquid_sim keeps the volume right): a domain mesh (gas or liquid, resolution up to 256, frames), flow meshes and obstacle meshes. The cache lives in the workspace's hidden cache folder. Bake with bake_physics (needs the Blender app, not the bpy module).

- **Nearby jobs:** `liquid_sim` (liquids in one call); `gas_sim` (smoke in one call)
- **Needs first:** domain mesh
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"domain": "SmokeBox", "flows": [{"fuel": 1.5, "kind": "both", "object": "Burner"}], "frames": [1, 5], "kind": "gas", "resolution": 16}`
- **Replies with:** domain, effectors, flows, frames, kind, resolution
- **Check with:** `physics_info`, `bake_physics`
- **Limits:** Needs the full Blender app.

### ocean

An animated ocean surface (creates the object if missing; on one that exists, what you leave out stays): resolution, size, wave scale, choppiness, wind, spectrum, foam, seed, and wave speed over a frame range. The sea starts at time 0 on the first frame and runs in real seconds: speed 1 is real time at any frame rate.

- **Nearby jobs:** `water_surface` (a pool that reacts); `liquid_sim` (pouring)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"choppiness": 1.5, "foam": 0.3, "frames": [1, 30], "object": "Sea", "resolution": 4}`
- **Replies with:** frames, object, resolution, sea_seconds, size_m
- **Check with:** `render`
- **Limits:** Things don't float in it by themselves.
- **Proven for:** Open sea with waves and foam

### bake_physics

Bake every simulation (rigid bodies, cloth, soft bodies, particles, fluids) over a frame range, or free all bakes. Reports where each simulated object ended up and how many particles are alive.

- **Nearby jobs:** `matter_bake` (objects with matter); `destruct_bake` (fracture groups)
- **Needs first:** a simulation
- **Changes:** the scene, and writes files
- **After a crash:** saved at once
- **Example that ran:** `{"frames": [1, 60], "free": true}`
- **Replies with:** freed
- **Check with:** `physics_info`
- **Limits:** Free the bake before changing the setup.
- **Proven for:** Drop, collide, stack and join rigid bodies

### sim_to_keys

Turn simulations into data game engines play: rigid bodies become location/rotation keys; cloth, soft body and ocean meshes become one shape key per sampled frame (glTF morph targets). The simulation is removed afterwards.

- **Nearby jobs:** `bake_anim` (constraints); `matter_bake` (matter)
- **Needs first:** a simulation
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"frames": [1, 3], "objects": ["Sea"]}`
- **Replies with:** frames, shape_keyed, step
- **Check with:** `anim_info`
- **Limits:** Removes the simulation. Save a checkpoint first.
- **Proven for:** Turn a simulation into plain keys for games

### particles_to_objects

Freeze instanced particles at a frame into real objects (linked copies sharing one mesh) in a new collection: scatter rocks, trees, debris for export.

- **Nearby jobs:** `scatter_to_objects` (scatter layers)
- **Needs first:** particles
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"emitter": "Chute", "frame": 15}`
- **Replies with:** collection, frame, objects, scale_range
- **Check with:** `list_objects`

### physics_info

Which objects carry which physics (rigid bodies, joints, fields, cloth, soft bodies, collisions, fluids, particles), cache states and frame ranges, gravity.

- **Nearby jobs:** `matter_info` (matter); `destruct_info` (fracture); `fluids_info` (water and smoke)
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{}`
- **Replies with:** caches, gravity, objects, rigid_world, scene_frames
- **Proven for:** Rain, sparks and dust (particles)

## surface

### surface_material

Build a layered procedural material and assign it: up to 8 layers, bottom first, each a preset (steel, rust, wood, brick, skin, lava...), a picture or your own pattern, laid over the ones below by a mask (worn edges, dirty corners, facing up, noise, height, painted attribute). Real-world sizes, micro detail, animated growth and evolving patterns. No UV map needed. Reusing a material name replaces it everywhere. Bake it with surface_bake before export_model.

- **Nearby jobs:** `set_material` (one plain color); `optic_material` (glass and liquids); `show_picture` (one picture, not repeated)
- **Needs first:** mesh objects
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"layers": [{"preset": "stone"}], "material": "Basin stone", "objects": ["Basin"]}`
- **Replies with:** amount_nodes, layers, material, nodes, objects, replaced
- **Check with:** `render`
- **Limits:** A name that exists is replaced everywhere. Bake before exporting.
- **Proven for:** Add wear, dirt and growth in layers; Ready-made layered materials: rust, moss, snow, dust

### show_picture

Put a picture, numbered frames (shot_0001.png, shot_0002.png...) or a movie on a surface: a poster, a photo in a frame, a TV or phone screen that plays. Makes a new flat picture in the right shape, standing up and facing the front (-Y), or covers an object by its UV map. With replaces it swaps one picture of an object's material for another file and keeps the rest.

- **Nearby jobs:** `strip_add` (a picture or movie in the video edit); `surface_material` (a repeating picture as a texture); `paint_canvas` (paint on it)
- **Needs first:** picture, movie or numbered frames
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"name": "Screen", "path": "walk_001.png", "play": true, "start": 10}`
- **Replies with:** frames, glow, kind, loop, material, note, object, pixels, plays, size
- **Check with:** `render`, `set_timeline`
- **Limits:** Engines get only a still. A gap in the numbers is refused.
- **Proven for:** Show a picture or numbered pictures on a surface

### missing_files

Which files does this scene need and not find? Lists lost pictures (pink materials), movie clips, sounds, fonts, volumes, caches and linked files, what uses each, and where a file of the same name is in the workspace. With fix it points the scene to that file. It never chooses between two files of the same name.

- **Nearby jobs:** `list_workspace` (what is in the folder); `show_picture` (put another picture in its place); `usd_info` (files a USD needs)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"fix": true, "look_in": "project"}`
- **Replies with:** count, fixed, missing
- **Check with:** `render`
- **Limits:** A linked .blend that is lost is named, not repaired.

### surface_bake

Bake any material that ends in one Principled BSDF into textures/<name>/: base_color, orm (occlusion, roughness, metallic in R, G, B), normal, and optionally emission, ao, height and alpha. apply swaps in a plain textured material that export_model can write to GLB. Plain glass and glowing parts keep their own material. from_object bakes a detailed mesh, with its materials, onto a simpler one. Overlapping UV maps are refused; unwrap makes a new map beside the old ones.

- **Nearby jobs:** `bake_normals` (only relief)
- **Needs first:** material that ends in one Principled BSDF; UV map
- **Changes:** the scene, and writes files
- **After a crash:** saved at once
- **Example that ran:** `{"object": "Both", "samples": 4, "size": 256}`
- **Replies with:** coverage, material, new_uv, object, seconds, size, textures, uv
- **Check with:** `render`, `uv_info`
- **Proven for:** Bake every map a game engine needs

### surface_tile

Turn one picture (a photo or an image-model swatch) into a seamless texture set in textures/<name>/: evens out the lighting, hides the seams without losing contrast, and guesses height, normal and roughness from brightness. Reports the seam before and after, and a ready layer for surface_material.

- **Nearby jobs:** `surface_material` (patterns without a photo)
- **Needs first:** picture
- **Changes:** the scene, and writes files
- **After a crash:** saved at once
- **Example that ran:** `{"image": "in/swatch.png", "name": "swatch", "size": 256, "tile_m": 0.5}`
- **Replies with:** depth_m, layer, note, seam_after, seam_before, seamless, size, textures
- **Check with:** `render`
- **Proven for:** Tile pictures without visible seams

### surface_views

Render control pictures of one mesh from all round it into surface/<name>/, for a depth, normal or edge guided image model: one file per view plus one sheet per control with every view in a grid, so a model can paint all sides in one consistent picture. Replies with words for each side for the prompt. current shows the paint so far and missing marks what no picture has reached, for inpainting.

- **Nearby jobs:** `handoff_pack` (a whole shot for AI video)
- **Needs first:** mesh object
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** `{"controls": ["current"], "name": "idol", "object": "Idol", "size": 256, "views": "ring4"}`
- **Replies with:** controls, folder, object, pack, seconds, sheet_grid, sheets, size, views
- **Check with:** `surface_check`
- **Proven for:** Paint a model by projecting pictures from an image model

### surface_project

Paint the mesh with finished pictures of a surface_views pack (single images by view number, or one sheet). Each texel takes the views that really see it, checked against depth; views are matched in exposure; broad colour blends softly while fine detail comes from the best view, so small misalignments do not ghost. Places no view saw get a smooth guess and are reported. mode fill only adds to what is still missing.

- **Nearby jobs:** `show_picture` (one flat picture)
- **Needs first:** surface_views and finished pictures
- **Changes:** the scene, and writes files
- **After a crash:** saved at once
- **Example that ran:** `{"pack": "head", "sheet": "gen/head_sheet.png", "size": 1024}`
- **Replies with:** guessed, material, new_uv, object, painted, seconds, size, texture, uv, view_difference, views
- **Check with:** `surface_check`
- **Proven for:** Paint a model by projecting pictures from an image model

### surface_check

Render the painted mesh from the pack's own cameras and compare with the pictures it was painted from: PSNR and structural similarity per view where that view looks at the surface well, with pass or fail. Low scores mean the pictures disagreed with each other. Writes check.json in the pack.

- **Nearby jobs:** `continuity_check` (a whole clip)
- **Needs first:** surface_project
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** `{"pack": "both"}`
- **Replies with:** limits, object, pack, pass, texture_painted, views

## destruct

### fracture

Break a closed solid into real pieces that fit back together exactly: chunks, impact (small near the hit), glass (radial and ring cracks), splinters (along a grain) or bricks (running bond). Pieces are rigid bodies weighed by volume, in a new group; the original is hidden. refine_at breaks the pieces near a point further. remove deletes the group and brings the original back.

- **Nearby jobs:** `crumble` (how it falls); `boolean` (one clean cut); `mesh_edit` (cut by hand)
- **Needs first:** closed mesh
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"group": "Post pieces", "remove": true}`
- **Replies with:** removed, restored
- **Check with:** `destruct_info`
- **Limits:** Then destruct_bake. The original is hidden, not deleted.
- **Proven for:** Break things apart

### fracture_bond

Glue touching pieces with breakable bonds. Each bond's strength is its measured contact area times strength_kpa, so it holds a real load and snaps above it at any frame rate. anchor fixes a side in place. clusters makes it break into clumps first.

- **Nearby jobs:** `rigid_connect` (joints between whole objects)
- **Needs first:** fracture
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"anchor": ["-z"], "group": "Wall pieces"}`
- **Replies with:** anchored, asleep, bonds, contact_area_m2, group, median_n, strength_kpa, weakest_n
- **Check with:** `destruct_info`
- **Proven for:** Break things apart

### crumble

Let a group fall apart in a travelling front instead of at once: pieces stay in place until the front reaches them. Spreads from a point (at) or along a direction, at a speed in m/s. Called again before the bake, it keeps what you leave out.

- **Nearby jobs:** `strike` (at once)
- **Needs first:** fracture
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"at": [1.5, 0, 4], "frame": 2, "group": "Ruin", "share": 0.5}`
- **Replies with:** bonds_released, crumbling, first_frame, group, last_frame, staying
- **Check with:** `destruct_info`

### strike

Hit something. projectile: a new ball or an existing mesh flies from a point, meets `at` on the given frame at a set speed, and then obeys physics. blast: throws a group's pieces away from a point, fastest at the center.

- **Nearby jobs:** `force_field` (steady push)
- **Needs first:** fracture or rigid bodies
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"at": [0, -0.1, 0.9], "frame": 12, "from": [0, -5, 1.2], "name": "Ball", "speed": 14}`
- **Replies with:** energy_kj, flight_starts, hits_at, kind, mass_kg, projectile, released, speed_m_s
- **Check with:** `destruct_info`

### destruct_bake

Simulate every fracture group and record it: what moved, when, how many bonds tore, the strongest hits. Writes plain location and rotation keys (renders anywhere, exports to engines) and removes the physics; keys false only tries it out. The unbroken original stands in until the first motion.

- **Nearby jobs:** `bake_physics` (other physics); `matter_bake` (matter)
- **Needs first:** fracture
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"frames": [1, 40], "keys": false}`
- **Replies with:** bonds, bonds_torn, fastest_m_s, first_motion, frames, hits, moved, pieces, seconds, still_moving_at_end, strongest_hits
- **Check with:** `destruct_info`
- **Limits:** Removes the physics. keys false only tries it.
- **Proven for:** Break things apart

### impact_debris

Chips and dust exactly where and when destruct_bake recorded hits and torn bonds, more from stronger ones. Chips fly, bounce and come to rest on the floor; dust is a volume that swells and thins. No cache: any frame can be rendered on its own. Run again with the same name to replace it.

- **Nearby jobs:** `particles` (your own spray)
- **Needs first:** destruct_bake
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"group": "Wall pieces", "remove": true}`
- **Replies with:** removed
- **Check with:** `destruct_info`

### destruct_info

Fracture groups with piece count and sizes, mass, bonds and their strength in newtons, keyed frames and recorded events; debris collections.

- **Nearby jobs:** `physics_info` (other physics)
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{}`
- **Replies with:** debris, groups

## fluids

### optic_material

Give objects a real substance that reflects and bends light by its measured numbers: water, ice, glass, crystal, diamond, oil, alcohol, or mirror metals (gold, silver, copper, aluminium, iron, chrome, mercury), and milk. Depth colors clear ones: a glass of water is clear, a pool is blue. Closed meshes only for the clear ones.

- **Nearby jobs:** `set_material` (simple glass); `wet_surface` (a film of water)
- **Needs first:** closed mesh for clear things
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"objects": ["Knob"], "substance": "water"}`
- **Replies with:** half_gone_after_m, ior, material, objects, reflects_head_on, roughness, substance
- **Check with:** `render`
- **Limits:** Cycles shows it best.
- **Proven for:** Water, fog, wet looks and light through water

### wet_surface

Make existing materials wet: a water film that mirrors, and the darker color that wet stone, soil and cloth really get. puddles covers that share of the upward faces with flat standing water. Can dry out or get wet over time. remove brings the dry materials back.

- **Nearby jobs:** `optic_material` (the water itself); `contact_marks` (only where touched)
- **Needs first:** material
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"objects": ["Ground"], "remove": true}`
- **Replies with:** dry_again
- **Check with:** `render`, `fluids_info`
- **Proven for:** Water, fog, wet looks and light through water

### caustics

Focus light through water and glass onto what is behind them: the bright net on a pool floor, the spot behind a wine glass. fast solves the path through smooth clear objects (few samples; not for sun lights or mirrors). full also does light bounced off mirrors, and needs many samples. Cycles only.

- **Nearby jobs:** `light_rig` (ordinary light)
- **Needs first:** clear object, receiver, Cycles
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"onto": ["Ground"], "through": ["Water"]}`
- **Replies with:** lights, method, onto, samples, through, warnings
- **Check with:** `render`, `fluids_info`
- **Limits:** fast does not work with sun lights or mirrors.
- **Proven for:** Water, fog, wet looks and light through water

### fog

Fill a box with fog, mist or haze given as the distance you can see, the way weather reports give it. Can hug the ground, be patchy and drift with the wind. Light beams show in it.

- **Nearby jobs:** `gas_sim` (smoke that moves); `vdb_import` (a cloud from a file)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"ground_layer_m": 2, "location": [0, 0, -1], "patchy": 0.5, "size": [20, 20, 5], "visibility_m": 30}`
- **Replies with:** fog, light_left_across_depth, per_meter, visibility_m
- **Check with:** `render`, `fluids_info`
- **Limits:** Slows Cycles renders.
- **Proven for:** Water, fog, wet looks and light through water

### water_surface

A pool, pond or tank of water that reacts to what moves in it: bodies push out waves and wakes, waves bounce off the walls, the level rises by what is put in, and floating things bob. Animate the objects first, then run this. Repeats exactly. It is one unbroken surface: no pouring, no drops, no breaking waves.

- **Nearby jobs:** `liquid_sim` (pouring and splashes); `ocean` (open sea)
- **Needs first:** animated objects first
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"bodies": ["Ball"], "depth": 1, "floats": [{"density": 500, "object": "Crate"}], "frames": [1, 24], "resolution": 32, "size": [3, 2], "store": "keys"}`
- **Replies with:** bodies, cells, depth, floats, frames, highest, level_change, lowest, steepest, store, water
- **Check with:** `fluids_info`
- **Limits:** No drops or breaking waves.
- **Proven for:** Water, fog, wet looks and light through water

### liquid_sim

Simulate liquid that pours, splashes, fills cups and runs around things: water, milk, oil, honey, mercury, with white spray, foam and bubbles if you like. Start it as a stream (pours), as objects that turn to liquid (fill), or both. Moving solids and animated characters push it. No liquid is made or lost: the reply lists liters put in, in the box, and shown. Repeats exactly. For calm pools use water_surface, which is far quicker.

- **Nearby jobs:** `water_surface` (calm water, far quicker); `matter` (sand); `particles` (a light spray)
- **Changes:** the scene, and writes files
- **After a crash:** saved at once
- **Example that ran:** `{"frames": [1, 6], "liquid": "milk", "pours": [{"at": [0, 0, 0.3], "radius": 0.03, "speed": 1}], "resolution": 20, "size": [0.3, 0.3, 0.4]}`
- **Replies with:** cell_m, frames, kind, liquid, measured, particles
- **Check with:** `fluids_info`
- **Limits:** Start coarse: time rises steeply with detail.

### gas_sim

Simulate smoke, steam, fire or an explosion that rises, swirls, drifts with the wind and flows around solids, with a lit volume material. Give a point (at) or meshes that give it off (sources). Needs the Blender app, not the bpy module. Repeats exactly on one machine.

- **Nearby jobs:** `fog` (still haze); `particles` (sparks)
- **Needs first:** full Blender app
- **Changes:** the scene, and writes files
- **After a crash:** saved at once
- **Example that ran:** `{"at": [0, 0, 0.3], "frames": [1, 5], "kind": "smoke", "resolution": 24, "size": [1, 1, 2]}`
- **Replies with:** cell_m, frames, gas, kind, measured
- **Check with:** `fluids_info`

### fluids_info

Read what fluids made: waters with level, steepness and volume, liquid and gas simulations with their measurements, fogs with visibility, wet objects, caustic objects and lights.

- **Nearby jobs:** `physics_info` (other physics)
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{}`
- **Replies with:** caustics, fogs, sims, substances, waters, wet

## style

### style_recipe

Write or edit a style recipe (styles/<name>/recipe.json): lighting, background, materials, flat shading, lines, brush, paper, print dots, colour grade, lens, camera and motion timing. Start from a look, add plain words, then exact settings, in that order; what you leave out keeps its value. references: pictures of the look; background, tones and palette are read from the first one. Every change is a new revision and restore brings one back.

- **Nearby jobs:** `render_settings` (plain settings)
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** `{"look": "cel", "name": "toon"}`
- **Replies with:** changed, file, id, in_words, next, recipe, revision, seed
- **Check with:** `style_info`

### style_apply

Put a recipe on the scene: lights, world, restyled copies of the materials, lines, brush, grade, camera and held poses. The originals are kept and clear brings the scene back exactly. Applying twice equals applying once. Works on any mesh. Then render or render_animation as usual, without look.

- **Nearby jobs:** `compositor` (one effect); `set_material` (one object)
- **Needs first:** style_recipe
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"recipe": "far", "subject": "Hero"}`
- **Replies with:** held_curves, id, lights, materials, next, notes, recipe, revision
- **Check with:** `style_measure`, `render`
- **Limits:** clear brings the scene back.

### style_measure

How close is a look? Compares pictures, or the scene as it renders now, with references or a recipe's references, whatever they show. Returns closeness (100 same look, 50 as different as two unrelated looks) in total and for tone, colour, lines, detail, shading, strokes and balance, plus sentences saying what to change, so a model that cannot see can work. Without references it describes the pictures: words, palette, tones. sequence also reads how many frames each pose is held.

- **Nearby jobs:** `picture_scopes` (one picture's levels); `continuity_check` (a clip against its shot)
- **Needs first:** pictures
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"images": ["large.png"], "references": ["large.png"]}`
- **Replies with:** closeness, differences, parts, references, scale
- **Limits:** A number for closeness, not for taste.

### style_match

Move a recipe toward reference pictures by itself: renders the scene small, measures, adjusts, and stops at the target, at max_renders, or when no setting helps. No randomness: same scene, references and settings give the same steps. Tries every look first unless you name one. Saves the recipe, leaves it on the scene, logs every step under styles/<recipe>/match/ and says where it falls short. About 2 s per render on a 4-core CPU.

- **Nearby jobs:** `style_apply` (a recipe that is right already)
- **Needs first:** style_recipe with references
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"adjust": ["color"], "device": "cpu", "max_renders": 8, "recipe": "found", "target": 100}`
- **Replies with:** before, best_step, closeness, falls_short, folder, parts, reached, recipe, renders, revision, run, scale, seconds, sheet, sheet_shows, start, stopped, target
- **Check with:** `style_measure`

### style_replay

Prove a match run repeats: renders logged steps again and compares every pixel with the first time. Says whether the scene itself is still the same. Leaves the run's best recipe on the scene.

- **Nearby jobs:** `style_match` (search again)
- **Needs first:** style_match
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"device": "cpu", "recipe": "found"}`
- **Replies with:** identical, largest_difference, left_on_scene, notes, recipe, replayed, run, same_scene, steps

### style_brief

Turn a recipe into what an image or video model needs: a prompt in fixed words, what to avoid, palette, seed, reference files with hashes, and the styled scene as a start frame. Nothing is generated or sent. Bring the result back and check it with style_measure.

- **Nearby jobs:** `handoff_pack` (control pictures of a shot)
- **Needs first:** style_recipe
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"frame": false, "recipe": "ink-day", "subject_text": "a toy monkey on a table"}`
- **Replies with:** avoid, file, id, motion, next, palette, prompt, recipe, references, revision, schema, seed, style_words
- **Limits:** Nothing is sent anywhere.

### style_info

List looks, words, saved recipes and what is measured; one section's settings with ranges; or one recipe's settings, references and match.

- **Nearby jobs:** `color_info` (color settings)
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{}`
- **Replies with:** looks, measured_parts, not_measured, on_scene, saved, sections, words

## matter

### forces

Set the forces the whole scene shares: gravity (a planet, a direction, or changing over time), air, wind with gusts, a spinning room or station (outward pull and curved throws), and still water at a level. matter_bake feels all of it; Blender's own gravity and a wind field are set to match, so rigid bodies, particles and smoke agree. Only what you give changes.

- **Nearby jobs:** `force_field` (push in one place); `rigid_body` (only gravity)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"gust": 0.4, "seed": 3, "wind": [7, 1.5, 0]}`
- **Replies with:** air, gravity, gust, water, wind
- **Check with:** `matter_info`

### matter

Say what objects are made of. The material brings real density, stiffness, friction, bounce, inner damping and a matching look, and decides how it moves: solid (metal, stone, wood), soft all through (flesh, jelly), sheet (cloth, paper, leather), strand (hair, rope, wire), plant (grass, trees), grains (the mesh is filled with sand, gravel, snow), or still (floors, walls, or anything animated that others should touch). Set it on everything that moves or gets touched, then run matter_bake. Work in real meters.

- **Nearby jobs:** `rigid_body` (simple hard things); `cloth` (only fabric); `surface_material` (only the look)
- **Needs first:** mesh objects
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"material": "jelly", "objects": ["B0"]}`
- **Replies with:** behaves, looks_like, material, objects, organic
- **Check with:** `matter_info`, `matter_bake`
- **Limits:** Set it on everything that moves or is touched.

### matter_bake

Simulate every object with matter together under the scene's forces and write plain keys: solids get location and rotation keys, sheets, soft things, strands and plants get shape keys, grains become points with a pebble on each. The same scene gives the same motion every time (see fingerprint). Starts from the objects' own places; baking again starts over. Reports mass, first hit, top speed, whether each came to rest, and warnings to fix. Try keys false on a short range first.

- **Nearby jobs:** `bake_physics` (Blender's own simulations)
- **Needs first:** matter
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"frames": [1, 48], "keys": false}`
- **Replies with:** fingerprint, frames, keyed, objects, seconds, steps_per_second
- **Check with:** `matter_info`, `gyroscope`
- **Limits:** Try keys false on a short range first.

### gyroscope

Measure how any animated object or bone moves, like an instrument strapped to it: g-force felt (most, least, average), spin, how far the felt down is from its own down, and whether a jump or fall follows gravity, with the frame count that would. make adds an empty that rides along: level always stays upright (a camera gimbal, a ship's lamp), felt points along the felt gravity (how a drink, a hanging lamp or a leaning body should tilt).

- **Nearby jobs:** `anim_info` (which keys); `motion_info` (foot slide)
- **Needs first:** moving object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"airborne": [1, 10], "frames": [1, 48], "make": "level", "object": "Ball"}`
- **Replies with:** airborne, felt_down_vs_own_down_deg, felt_g, frames, made, object, top_speed_mps, top_spin_dps

### matter_info

What has matter in this scene, the forces in play, the list of materials (library true) or every number of one material.

- **Nearby jobs:** `physics_info` (Blender's own physics)
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{}`
- **Replies with:** count, forces, forces_set, objects

## vehicles

### vehicle_rig

Get a vehicle ready to drive. Either make a simple finished car, van or truck (kind), or rig your own model: name the body meshes and each wheel mesh. Your model does not move; it gets one control for the whole vehicle, one for the body on its springs and one for each wheel. Then use vehicle_drive.

- **Nearby jobs:** `constraint` (one wheel); `control_rig` (people)
- **Needs first:** body and wheel meshes
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"color": [0.75, 0.25, 0.02], "kind": "car", "name": "Rover"}`
- **Replies with:** body, size_m, steered, triangles, vehicle, wheel_radius_m, wheelbase_m, wheels
- **Check with:** `describe`

### vehicle_drive

Drive a vehicle from vehicle_rig along points or a curve. It speeds up, slows for bends and brakes at the end; the back wheels cut the corner, each front wheel steers by its own angle, every wheel rolls exactly as far as it travels, and the body leans and dips on its springs. With ground, every tyre follows the terrain. Writes plain keys, so it renders and exports anywhere. Drive again to replace the keys.

- **Nearby jobs:** `traffic_new` (many cars); `keyframe` (slide without wheels)
- **Needs first:** vehicle_rig
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"ground": "Land", "points": [[-25, -12], [-8, 4], [8, -4], [25, 10]], "speed_kmh": 45, "vehicle": "Rover"}`
- **Replies with:** distance_m, frames, most_dip_deg, most_lean_deg, most_steering_deg, seconds, tightest_bend_m, top_speed_kmh, vehicle, wheel_turns
- **Check with:** `gyroscope`, `render`
- **Limits:** Replaces its earlier keys.

### traffic_new

Fill streets or a road with moving cars and vans that keep their distance, slow for bends and never touch. city: they drive around the blocks of a city from city_new. points or curve: lanes along your own road, in both directions. Same seed, same traffic. Reports the smallest gap between any two.

- **Nearby jobs:** `crowd_new` (people); `vehicle_drive` (one hero car)
- **Needs first:** road_new or city_new, or points
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"city": "Town", "count": 40, "frames": 96, "name": "Cars", "seed": 2}`
- **Replies with:** average_speed_kmh, closest_gap_m, collection, frames, lanes, models, vehicles
- **Check with:** `render`

## tracking

### clip_load

Load footage from the workspace as a movie clip: an image sequence (give its first frame) or a video. By default sets the scene's frame range and resolution to match.

- **Nearby jobs:** `strip_add` (only in the edit); `show_picture` (on a surface in the scene)
- **Needs first:** footage in the workspace
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"name": "Clip", "path": "f/a_0001.png"}`
- **Replies with:** clip, frames, size, source, start_frame
- **Check with:** `track_info`
- **Limits:** Changes frame range and resolution.
- **Proven for:** Load filmed footage; Put a render over filmed footage; Track a flat surface to replace a screen or sign; Fix lens distortion; Steady shaky footage; Match a scene to the camera: floor, scale and direction; and 1 more

### track_features

Track points through an image-sequence clip: detect up to count corners on the first frame, or follow the points you give; normalized cross-correlation with motion prediction, then a fit that lets the patch turn and stretch, so tracks do not drift. Tracks stop when correlation drops below min_correlation. Written as Blender tracks; reports how far each moved.

- **Nearby jobs:** `cutout` (the outline of a thing)
- **Needs first:** clip_load with numbered pictures
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"clip": "Clip", "count": 40}`
- **Replies with:** clip, details, frames, size, tracked_to_end, tracks
- **Check with:** `track_info`
- **Limits:** Movies must be turned into pictures first.
- **Proven for:** Find and follow points in footage; Follow a moving object's position and turning in footage; Make a mask follow a tracked point; Track a flat surface to replace a screen or sign; Follow a moving object while the camera moves too; Steady shaky footage; and 2 more

### clean_tracks

Disable tracks shorter than min_frames (their markers are muted and hidden, so the solver ignores them).

- **Needs first:** track_features
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"clip": "Clip", "min_frames": 16}`
- **Replies with:** clip, disabled, kept, names
- **Check with:** `track_info`
- **Proven for:** Throw out bad tracks

### track_info

Tracks of a clip with their frame ranges, start and end positions, and the camera solve error when solved.

- **Nearby jobs:** `solve_camera` (3D from tracks)
- **Needs first:** clip_load
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"clip": "Shot", "object": "Crate"}`
- **Replies with:** clip, details, frames, objects, size, solve_error, solved, tracks
- **Proven for:** Find and follow points in footage

### track_to_empty

A moving empty that follows a 2D track at a distance in front of the camera: attach CG, particles or text to something in the footage.

- **Nearby jobs:** `solve_object` (place and turn in 3D)
- **Needs first:** track_features
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"clip": "Clip", "name": "Pin", "track": "Track.000"}`
- **Replies with:** empty, frames, keys
- **Check with:** `render`
- **Proven for:** Pin an object to a tracked point

### solve_camera

Solve the 3D camera motion from the tracks with Blender's libmv solver (needs 8+ tracks over 10+ frames and some parallax), then set up the scene: camera follows the solve, ground and light added. Refuses a shot whose camera hardly travels, because any depth would fit it, and a solve that covers under half the frames. Reports the reprojection error in pixels: under 1 is good. If it is higher, or for any real footage, pass max_track_error_px.

- **Nearby jobs:** `track_to_empty` (one point is enough)
- **Needs first:** track_features on a moving camera
- **Changes:** the scene, and writes files
- **After a crash:** saved at once
- **Example that ran:** `{"clip": "Clip", "focal_mm": 35, "sensor_mm": 36}`
- **Replies with:** cameras, clip, focal_mm, footage, frames_tracked, solve_error_px, warning
- **Check with:** `track_info`, `render`
- **Limits:** Refuses a camera that only turns: use tripod.
- **Proven for:** Work out how the real camera moved; Follow a moving object while the camera moves too; Match a scene to the camera: floor, scale and direction

### solve_object

Follow a moving rigid thing in footage in 3D: where it is and how it turns on every frame, as a keyed empty. Attach CG to it and it sticks. Needs 8+ tracks on the thing, better 30+ (track_features with object and refill). Tracks that do not move with the others are dropped. If the camera moved too, solve_camera first. Checks itself by looking through the scene camera and reports the miss in pixels.

- **Nearby jobs:** `track_to_empty` (one point)
- **Needs first:** track_features on the object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"clip": "Shot", "distance_m": 6, "focal_mm": 35, "object": "Head", "sensor_mm": 36}`
- **Replies with:** attached, clip, dropped, empty, fit_px, flat, frames, keys, moved_m, object, size_m, solve_error_px, tracks_used, turned_deg, warnings
- **Check with:** `render`
- **Proven for:** Follow a moving object's position and turning in footage; Follow a moving object while the camera moves too

### cutout

Cut a person or thing out of footage by itself (AI roto): say where it is once, with points on it, a box around it or words for it. Writes a job for a segmentation model (SAM 2.1) that runs on the user's own machine, free, through scripts/localcut.py. fix true adds a hint on a frame that came out wrong. Then cutout_load.

- **Nearby jobs:** `mask` (simple shapes by hand); `compositor` (a green screen)
- **Needs first:** clip_load; SAM 2.1 on this machine
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** `{"clip": "Shot", "name": "subject", "points": [[0.3, 0.5]]}`
- **Replies with:** clip, command, cutout, edges, first_time, frames, hints_on_frames, job, next
- **Check with:** `cutout_load`
- **Limits:** Runs outside, through scripts/localcut.py.
- **Proven for:** Cut a subject out of footage by itself (AI roto)

### cutout_load

Bring a finished cutout into Blender: checks every matte, lists the frames that look wrong, saves a picture of the result, and makes a matte clip for the compositor effects cutout and in_front. outline also makes an editable mask with its shape keyed over time. Waits for the helper if it is still working.

- **Nearby jobs:** `cutout` (no result yet)
- **Needs first:** cutout
- **Changes:** the scene, and writes files
- **After a crash:** saved at once
- **Example that ran:** `{"name": "subject", "wait_s": 1}`
- **Replies with:** cutout, helper, next, state
- **Check with:** `render`
- **Proven for:** Cut a subject out of footage by itself (AI roto); Turn a cut-out into an outline that can be edited by hand; Put CG behind a filmed subject

### mask

Draw a mask (rotoscoping): circles, rectangles and polygons, each added, subtracted or combined, optionally following a track. Apply it with the compositor's mask effect.

- **Nearby jobs:** `cutout` (people and complex outlines)
- **Needs first:** clip_load
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"name": "Mask", "shapes": [{"kind": "circle", "radius": 0.2}]}`
- **Replies with:** layers, mask, points
- **Check with:** `render`
- **Proven for:** Draw circles, boxes and free shapes, add and subtract; Cut out with a mask; Make a mask follow a tracked point; Move, turn and scale mask points; Order, blend and hide mask layers; Soften edges and set how curves bend; and 1 more

## video

### scene_use

Switch the active scene (or create one with the current size and fps): edit an animatic or a cut in its own scene, then come back.

- **Nearby jobs:** `view_layers` (parts of one shot); `reset_scene` (throw this one away)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"create": true, "name": "Cut"}`
- **Replies with:** frames, scene, scenes, size
- **Check with:** `list_objects`
- **Proven for:** Nest clips in a group and cut 3D scenes together

### picture_scopes

Read a picture the way a colourist does: black point, white point, clipped and crushed shares, red, green and blue balance, saturation, hue and colour cast as numbers with plain advice, and with output a sheet with the waveform, RGB parade, histogram and vectorscope with the skin line. Measure a render, change the grade, measure again.

- **Nearby jobs:** `style_measure` (against a reference); `scene_check` (what is where)
- **Needs first:** picture
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** `{"output": "tiles/07.png", "picture": "graded.png"}`
- **Replies with:** channels, histogram_16, hue_angle_deg, layout, luma, neutral_cast, notes, output, saturation, size

### strip_add

Add a sequencer strip: movie (its audio comes along), image or image sequence, sound, another scene seen through a chosen camera, colour, text (size, position, alignment, outline, shadow, box), adjustment layer, movie clip, mask, meta strip (a group) or an effect on other strips (glow, blur, speed, mixes, compositor, multicam). The scene's frame range grows to fit unless fit_scene is false.

- **Nearby jobs:** `show_picture` (inside the 3D scene); `render_animation` (the 3D scene itself)
- **Needs first:** file, scene or strip
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"channel": 4, "inputs": ["B"], "kind": "speed", "name": "Slow"}`
- **Replies with:** channel, frames, name, type
- **Check with:** `vse_info`
- **Proven for:** Move, scale and turn a picture in the frame; Grade clips: brightness, balance, curves, hue, mask; Mix sound: volume, pan, fades, equaliser, echo, pitch; Export the edit as a film with sound; Change clip speed, play backwards; Cut between cameras filming at once (multicam); and 7 more

### strip_edit

Change a strip: move (start, channel), trim to [first, frame after last], mute, opacity, blend mode, volume, pan, reverse, saturation, transform (offset px, scale, rotation), fade in/out (frames), colour modifiers (bright_contrast, color_balance, white_balance, tonemap, hue_correct, curves, mask, compositor) and sound modifiers (sound_equalizer, pitch, echo); remove deletes it.

- **Nearby jobs:** `edit_keys` (3D motion); `compositor` (3D render effects)
- **Needs first:** strip_add
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"name": "A", "start": 1}`
- **Replies with:** channel, frames, name, source, type
- **Check with:** `vse_info`
- **Proven for:** Move, scale and turn a picture in the frame; Grade clips: brightness, balance, curves, hue, mask; Mix sound: volume, pan, fades, equaliser, echo, pitch; Change clip speed, play backwards; Fade, cross-dissolve and wipe between clips; Cut, trim, move and slip clips; and 3 more

### strip_split

Cut a strip in two at a frame (soft keeps the hidden content for re-trimming, hard drops it).

- **Nearby jobs:** `strip_edit` (trim one end)
- **Needs first:** strip_add
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"frame": 36, "name": "B"}`
- **Replies with:** left, right
- **Check with:** `vse_info`
- **Proven for:** Cut, trim, move and slip clips

### transition

A cross dissolve, gamma cross or wipe between two strips; moves the second strip to overlap by length frames unless make_overlap is false.

- **Nearby jobs:** `strip_edit` (fade in or out)
- **Needs first:** two strips
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"from": "A", "kind": "cross", "length": 6, "to": "B"}`
- **Replies with:** frames, kind, to_start, transition
- **Check with:** `vse_info`
- **Limits:** Moves the second strip to overlap.
- **Proven for:** Fade, cross-dissolve and wipe between clips; Find out what changed between the edit and a timeline file; Move a cut to and from other editing programs as OpenTimelineIO; Move a cut to and from other editing programs as an EDL

### vse_info

The edit at a glance: strips by time (type, channel, frames, source, scene and camera, text) and timeline markers.

- **Nearby jobs:** `edit_info` (a timeline file)
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{}`
- **Replies with:** fps, frames, markers, scene, strips
- **Proven for:** Mark beats and switch cameras on the timeline; Write captions and subtitle files; Fade, cross-dissolve and wipe between clips; Nest clips in a group and cut 3D scenes together; Cut, trim, move and slip clips; Lay movies, pictures, sound, titles and colour on a timeline; and 2 more

### markers

Add, remove or clear timeline markers; a marker with a camera switches to that camera from its frame on (shot cuts in one scene).

- **Nearby jobs:** `storyboard` (many shots at once)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{}`
- **Replies with:** markers
- **Check with:** `vse_info`
- **Proven for:** Mark beats and switch cameras on the timeline; Find out what changed between the edit and a timeline file; Move a cut to and from other editing programs as OpenTimelineIO; Move a cut to and from other editing programs as an EDL

### storyboard

Block out a sequence in one call: a camera per shot (location, target, lens, length) bound to markers so the scene cuts between them, and optionally an animatic scene with each shot as a strip, captions and crossfades, ready for render_animation after scene_use.

- **Nearby jobs:** `strip_add` (finished clips)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"animatic": "Animatic", "crossfade": 4, "shots": [{"caption": "Wide: the field", "length": 12, "location": [100, -12, 3], "name": "Wide", "target": [100, 5, 0]}, {"caption": "Close up", "length": 12, "lens_mm": 85, "location": [100, -2, 0.5], "name": "Close", "target": [100, 5, 0]}]}`
- **Replies with:** animatic, animatic_frames, frames, scene, shots
- **Check with:** `vse_info`
- **Proven for:** Board a story and time it as an animatic

## editorial

### edit_export

Write the sequencer's edit as a timeline file for Premiere, DaVinci Resolve, Avid or another editor: .otio (every track, cuts, dissolves, fades, constant speeds, reverse, markers) or .edl (CMX 3600: one file per picture track, four sound tracks). Media is linked, with the timecode stored inside it, not copied. The file is read back and compared with the edit frame by frame; anything that did not fit is named.

- **Nearby jobs:** `render_animation` (a finished video)
- **Needs first:** strips
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** `{"output": "cut.edl", "scene": "Cut"}`
- **Replies with:** files, fps, frames, read_back, reused_renders, start_timecode, tracks
- **Check with:** `edit_check`
- **Limits:** Effects other programs don't know are listed.
- **Proven for:** Find out what changed between the edit and a timeline file; Move a cut to and from other editing programs as OpenTimelineIO; Move a cut to and from other editing programs as an EDL

### edit_import

Open a timeline file from Premiere, DaVinci Resolve, Avid or another editor (.otio or CMX 3600 .edl) as a new scene with an editable cut, and switch to it. Media is found by path or by name inside the workspace only; what is missing keeps its place as a colored strip and is listed. An .edl brings its _V2, _V3 files along. The result is compared with the file frame by frame.

- **Nearby jobs:** `clip_load` (footage only)
- **Needs first:** .otio or .edl file
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"path": "up.otio", "scene": "up"}`
- **Replies with:** built, files, fps, frames, markers, missing, scene, start_timecode, tracks
- **Check with:** `vse_info`, `edit_check`
- **Proven for:** Move a cut to and from other editing programs as OpenTimelineIO; Move a cut to and from other editing programs as an EDL

### edit_info

Look inside a timeline file (.otio or .edl) without importing it: frame rate, start timecode, tracks, clips with their media and speed, transitions, markers, and which media is missing from the workspace.

- **Nearby jobs:** `vse_info` (this scene's edit)
- **Needs first:** .otio or .edl file
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"fps": 24, "path": "client.edl"}`
- **Replies with:** clips, files, format, fps, frames, left_out, markers, missing, notes, start_timecode, title, tracks, transitions
- **Proven for:** Find out what changed between the edit and a timeline file

### edit_check

Compare a timeline file (.otio or .edl) with the sequencer's edit frame by frame: on every track, which media and which frame of it is seen, and every dissolve and fade. Says pass or fail and where they differ. Use it before sending a cut and to see what changed in a file that came back.

- **Nearby jobs:** `vse_info` (only list it)
- **Needs first:** file and edit
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"path": "out/cut.otio", "scene": "Cut"}`
- **Replies with:** different_at, files, frames_compared, frames_different, missing, not_compared, scene, tracks, verdict
- **Proven for:** Find out what changed between the edit and a timeline file

### subtitles_import

Read a subtitle file (.srt or .vtt) into text strips, one per subtitle, timed to the frame, on free channels above the edit. Whole-line italic, bold and top placement are kept.

- **Nearby jobs:** `strip_add` (one title)
- **Needs first:** .srt or .vtt file
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"path": "out.srt", "start": 1}`
- **Replies with:** channels, frames, scene, subtitles
- **Check with:** `vse_info`
- **Proven for:** Write captions and subtitle files

### subtitles_export

Write text strips as a subtitle file, .srt or .vtt, timed to the frame. Lists subtitles that break common delivery limits: over 42 characters a line, over 2 lines, over 20 characters per second, or on screen under 0.83 s or over 7 s.

- **Nearby jobs:** `edit_export` (the whole edit)
- **Needs first:** text strips
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** `{"output": "many_out.srt", "start": 0}`
- **Replies with:** frames, output, review, subtitles, to_review
- **Proven for:** Write captions and subtitle files

## handoff

### handoff_pack

Render a shot's conditioning pack for AI image and video models into handoff/<shot>/: start and end frames, clay frames, depth, normals, structure edges, a skeleton from armatures and the exact camera per frame, plus handoff.json (SHA-256 per file) with the camera move in words and lens for the prompt. tier draft/standard/hero/cinema sets size, engine and samples. sequence also writes every frame and control videos (beauty.mp4, depth.mp4, normal.mp4, edges.mp4, pose.mp4) for video-to-video and control models. Depth is normalized over the whole shot so control videos do not flicker.

- **Nearby jobs:** `style_brief` (only the look); `surface_views` (paint one mesh)
- **Needs first:** camera
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** `{"controls": ["beauty"], "engine": "workbench", "height": 180, "sequence": true, "shot": "Conformed", "tier": "draft", "width": 320}`
- **Replies with:** camera_move, depth_m, files, frames, lens, manifest, seconds, size, tier
- **Limits:** Nothing is sent anywhere.

### plate_ingest

Bring a generated (or filmed) video back: extract it to a numbered PNG sequence in plates/<name>/, load that as a movie clip ready for track_features, solve_camera and the compositor, and by default conform the scene's size, fps and frame range to it. With shot, also compares aspect, fps and duration with that handoff pack.

- **Nearby jobs:** `clip_load` (footage to track); `strip_add` (only in the edit)
- **Needs first:** video
- **Changes:** the scene, and writes files
- **After a crash:** saved at once
- **Example that ran:** `{"name": "fall", "path": "fall.mp4"}`
- **Replies with:** clip, conformed_scene, duration_s, fps, frames, sequence, size
- **Check with:** `continuity_check`

### continuity_check

Measure how far a generated clip (from plate_ingest) or image drifted from a shot's handoff pack: structure kept (share of the pack's depth and normal edges found in the plate), framing shift (phase correlation), SSIM and colour drift against the beauty frame, and format (aspect, fps, duration). Returns pass/warn/fail per frame, writes handoff/<shot>/check_<clip>.json, and recommends reusing the Blender camera or solving one.

- **Nearby jobs:** `style_measure` (look only)
- **Needs first:** handoff_pack and plate_ingest
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** `{"clip": "S01_bad", "shot": "S01"}`
- **Replies with:** format, frames, recommendation, report, shot, thresholds, verdict

## impossible

### impossible_object

Build an object that cannot exist (Penrose triangle, impossible square, endless staircase, or your own loop of axis directions) as real geometry solved for the scene camera. With frames it is solved again on every frame, so it stays impossible while the camera moves. Set the camera (and its move) first. Replies with the real gap and how much the picture depends on where the join is (0 = perfect).

- **Nearby jobs:** `hyper_object` (four dimensions); `ambiguous_object` (two shapes in one)
- **Needs first:** camera
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"kind": "stairs", "name": "Again", "size": 3}`
- **Replies with:** climb_per_lap_m, join_in_part, kind, name, note, picture_changes_with_join, real_gap_m, solved_frames, steps_per_lap, vertices
- **Check with:** `impossible_check`
- **Limits:** Works from one camera only.

### impossible_travel

Send a mesh round an impossible object forever: a ball that climbs the endless staircase, or a bead that slides along the impossible triangle. Uses two copies with different joins so the actor never meets one.

- **Nearby jobs:** `keyframe` (ordinary paths)
- **Needs first:** impossible_object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"actor": "Bead", "frames": [1, 24], "object": "Tri"}`
- **Replies with:** actor, always_climbs, first, frames, join_switches, laps, last, loops_seamlessly, object, twin
- **Check with:** `impossible_check`

### impossible_check

Measure whether an illusion holds from the scene camera: the join's error in pixels on every frame for impossible_object, or how exactly the outline matches the shape for ambiguous_object. Warns about depth of field, shadows and depth maps.

- **Nearby jobs:** `scene_check` (ordinary scenes)
- **Needs first:** impossible_object
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"frames": [1, 9], "object": "Trick"}`
- **Replies with:** frames_checked, notes, object, seen_from_camera, verdict, worst_error_px, worst_frame

### ambiguous_object

Build a real, printable object that is one shape from the camera and another in a mirror behind it (or from a second viewpoint): a cylinder that is round to you and square in the mirror. Solved exactly for the scene camera's perspective; place the camera first, 15 to 80 degrees above the object.

- **Nearby jobs:** `impossible_object` (can't be built)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"name": "Solid", "size": 1}`
- **Replies with:** from_camera, in_mirror, mirror, name, note, relief_m, shape_error_deg, vertices
- **Check with:** `impossible_check`

### hyper_object

Build and animate a four-dimensional shape: tesseract, 5-cell, 16-cell, 24-cell, 120-cell, 600-cell or the Hopf fibration (linked circles), turning in 4D and projected to 3D. Baked to shape keys, so it also exports to games.

- **Nearby jobs:** `surface_morph` (3D surfaces)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"kind": "120-cell", "location": [3, 0, 0], "name": "Cell120"}`
- **Replies with:** edge_length_4d, edges_4d, frames, kind, name, points_4d, vertices
- **Check with:** `render`

### hyper_slice

Pass a four-dimensional shape through our 3D space: a solid appears from nothing, changes its number of sides, and vanishes, as a ball does to a flat world. Every frame is an exact cross-section, and the reply adds all of them up to the textbook 4D content as proof.

- **Nearby jobs:** `hyper_object` (its shadow instead of its slice)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"frames": [1, 25], "kind": "tesseract", "name": "Visitor", "size": 2}`
- **Replies with:** appears_at_frame, content_4d, content_4d_textbook, content_error, frames, gone_after_frame, kind, largest_volume_m3, most_corners, name, note, vertices
- **Check with:** `render`

### time_solid

Turn an animated mesh into one solid with time as a direction in space: its whole past and future stand there at once, with lines tracing points through time, and the present is the slice that moves through it. Works on characters with armatures. The reply measures that each slice is the actor at that moment.

- **Nearby jobs:** `sim_to_keys` (keys per frame)
- **Needs first:** animated mesh
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"axis": [6, 0, 0], "frames": [1, 24], "lines": 4, "name": "Block", "object": "Mover", "step": 2}`
- **Replies with:** axis_m, copies, frames, lines, name, note, now, slice_error_m, transparent_bounces
- **Check with:** `mesh_info`

### surface_morph

Animate a surface in ways that look impossible and are proven possible: sphere_eversion turns a sphere inside out with no tear or crease (it passes through itself); catenoid_helicoid bends one minimal surface into another without stretching. The reply carries the measured proof.

- **Nearby jobs:** `shape_key` (your own shapes)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"detail": 32, "frames": [1, 60], "kind": "sphere_eversion", "name": "Eversion", "windows": 8}`
- **Replies with:** crease_free, frames, kind, least_stretch, loops_seamlessly, name, proof, turned_inside_out, vertices, volume_end, volume_start
- **Check with:** `render`

### portal_pair

Join two places in space: look or walk into one doorway and come out of the other. b_scale makes the far side larger or smaller (a room bigger inside than outside). Rays really pass through, with light and reflections. Cycles only.

- **Nearby jobs:** `impossible_object` (odd objects)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"a_facing": [0, -1, 0], "a_location": [0, 6, 0], "b_facing": [1, 0, 0], "b_location": [20, 9, 0], "b_scale": 3, "name": "Room"}`
- **Replies with:** name, note, portals, scale
- **Check with:** `render`

### portal_send

Carry an animated mesh through a portal: makes the copy that comes out of the other side in step with it. Animate the object through the front of the portal first.

- **Nearby jobs:** `keyframe` (ordinary paths)
- **Needs first:** portal_pair
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"frames": [1, 20], "object": "Hero", "portal": "Room A"}`
- **Replies with:** arrives_as, crosses_at_frame, frames, note, object
- **Check with:** `render`

## worlds

### terrain_new

Make a landscape: a square grid mesh shaped by noise, then carved by rivers, rain and rockslides, so valleys branch and drain. Carries masks (slope, flow, wear, sediment, road) as point attributes and a ground colour. Or start from a heightmap image.

- **Nearby jobs:** `import_model` (a scanned place); `add_primitive` (flat ground)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"name": "Land", "preset": "flat", "resolution": 129, "size": 600}`
- **Replies with:** cell_size, eroded, height_range, masks, name, seed, slope_deg, soil_carried_off_m3, vertices
- **Check with:** `terrain_query`
- **Proven for:** Build cities, roads and terrain

### terrain_erode

Weather an existing terrain further: rivers cut valleys, rain gullies slopes and fills hollows, talus_deg lets anything steeper slide. Ground under roads and cities stays put. Reports soil moved and a balance check.

- **Nearby jobs:** `terrain_shape` (put a hill or river in)
- **Needs first:** terrain_new
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"rain": 0.3, "talus_deg": 40, "terrain": "Land"}`
- **Replies with:** height_range, rain, slides, terrain
- **Check with:** `terrain_query`

### terrain_shape

Place landforms where you want them, up to 64 in one call: hills, ridges, flat pads to build on, craters, and rivers whose bed always runs downhill.

- **Nearby jobs:** `terrain_new` (start again); `sculpt_stroke` (by hand)
- **Needs first:** terrain_new
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"features": [{"blend": 70, "kind": "flatten", "level": 0, "points": [[0, 0]], "radius": 130}], "terrain": "Land"}`
- **Replies with:** features, height_range, terrain
- **Check with:** `terrain_query`
- **Limits:** Things placed on the ground don't move with it.

### terrain_query

Read a terrain in numbers: height, slope and water flow at points, and the highest peaks and flattest building spots. Use it to place things without looking.

- **Nearby jobs:** `mesh_info` (other meshes)
- **Needs first:** terrain_new
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"find": 2, "points": [[250, 250]], "radius": 20, "terrain": "Land"}`
- **Replies with:** bounds, cell_size, flat_spots, height_range, median_slope_deg, peaks, points, terrain

### terrain_heightmap

Save a terrain's height, or one of its masks, as a 16-bit grayscale PNG for Unity, Unreal, Godot or texturing. The reply gives the meters that black and white stand for.

- **Nearby jobs:** `export_model` (the mesh)
- **Needs first:** terrain_new
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** `{"output": "maps/land.png", "terrain": "Land"}`
- **Replies with:** bits, black_is, meters_per_pixel, north_up, output, pixels, white_is

### terrain_tiles

Cut a terrain into square tiles, each at several levels of detail, with skirts that hide the seams between levels: ready for export_model and streaming in an engine. Reports each level's triangles and largest height error.

- **Nearby jobs:** `lod_make` (single objects)
- **Needs first:** terrain_new
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"collection": "Tiles", "lods": 2, "terrain": "Land", "tiles": 2}`
- **Replies with:** collection, levels, names, note, skirt, tile_size, tiles
- **Check with:** `world_report`

### road_new

Lay a road across a terrain: it never climbs faster than max_grade, and the ground is cut and filled to meet it. route finds a way around steep ground and water between the points. Roads join earlier roads and city gates at their height.

- **Nearby jobs:** `curve_new` (any strip)
- **Needs first:** terrain_new
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"max_grade": 10, "name": "Hill Road", "points": [[-60, -120], [250, 250]], "route": true, "terrain": "Land"}`
- **Replies with:** cut_m3, deepest_cut, fill_m3, height_range, highest_fill, joins_existing, length, max_grade_pct, name
- **Check with:** `terrain_query`
- **Proven for:** Build cities, roads and terrain

### city_new

Build a city of streets, sidewalks, parks and separate buildings with windows, up to 60,000 buildings, on level ground or on a terrain (which it levels). Makes '<name> Buildings', ' Blocks', ' Streets', ' Parks' and ' Kerbs' (a line to scatter lamps and trees along). Returns gates: where roads should arrive. Build cities before roads.

- **Nearby jobs:** `scatter` (your own buildings)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"name": "Town", "seed": 4, "size": [260, 260], "style": "downtown", "terrain": "Land"}`
- **Replies with:** biggest_height_change, blocks, buildings, built_share, floors, gates, leveled_m3, name, objects, parks, street_level, tallest, triangles
- **Check with:** `world_report`
- **Limits:** On a terrain it levels the land around it.
- **Proven for:** Build cities, roads and terrain

### prop_new

Make a plant, rock or street lamp ready to scatter, with its levels of detail. Each seed gives another shape: make 2 to 4 of a kind and scatter them together.

- **Nearby jobs:** `import_model` (your own); `add_primitive` (simple shapes)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"kind": "rock", "location": [0, 0, -100], "name": "Rock"}`
- **Replies with:** height, kind, levels, name
- **Check with:** `world_report`

### lod_make

Make simpler copies of a mesh for use far away, measure how far each strays from the original, and give the distance beyond which that is under one pixel for the scene camera. scatter uses them by itself.

- **Nearby jobs:** `sculpt_lowpoly` (one low-poly copy)
- **Needs first:** mesh object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"object": "Statue", "ratios": [0.5, 0.1]}`
- **Replies with:** levels, note, object
- **Check with:** `world_report`

### scatter

Cover a surface, or line a road, with up to 5 million instances that share their meshes. Rules: density, count or min_distance; slope, height, masks, clumps; stay away from or near other objects. Objects with levels of detail switch by the live camera, also in animation. Set the camera first.

- **Nearby jobs:** `crowd_new` (living things); `particles` (falling things)
- **Needs first:** surface or road, and objects
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"count": 300, "name": "Stones", "objects": ["Rock"], "surface": "Floor"}`
- **Replies with:** area_m2, dropped, instances, layer, lod_levels, per_m2, per_object
- **Check with:** `world_report`
- **Limits:** Copies share a mesh: scatter_to_objects frees the ones to edit. With replace and a changed rule or count, the copies that still fit stay as they are.
- **Proven for:** Scatter thousands of objects by rule, with no overlaps

### scatter_to_objects

Turn a scatter layer, or the part around a point, into real objects that share meshes, for export_model or hand placement. Hides the layer when all of it was turned.

- **Nearby jobs:** `particles_to_objects` (particles)
- **Needs first:** scatter
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"collection": "Grove Trees", "layer": "Grove", "lod": 1}`
- **Replies with:** collection, layer_hidden, meshes, objects
- **Check with:** `list_objects`

### world_report

What the world costs for the scene camera now: source objects, instances (scatter layers, and copies made by any node group, collection, parent or particle system), triangles drawn and stored, world bounds, and a warning if the camera's clip distance cuts the world off. What can't be counted is null, with the reason under not_counted.

- **Nearby jobs:** `scene_check` (framing); `mesh_info` (one mesh)
- **Needs first:** camera
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{}`
- **Replies with:** bounds, complete, farthest_from_camera, instances, instances_drawn, layers, other_triangles, source_objects, triangles_on_screen_side, triangles_stored, triangles_without_lod
- **Limits:** null means not known, never zero; not_counted says why.

## editable

### world_plan

Look at what a change to an editable world would do, without touching the scene: parts made, updated and removed, plants added, removed and left alone, and conflicts with anything changed by hand. A conflict says what is wrong, where, which answers there are and, where it can, a smaller change that fits (instead). Example of a change: {"streams":[{"id":"brook","shift":[-2,0]}],"layers":[{"id":"cherry","times":{"bloom":2}}],"bridges":[{"id":"bridge","times":{"width":1.2}}]}. Then call world_apply with the same request and the plan value.

- **Nearby jobs:** `world_state` (what is there now, without a change); `scatter` (one layer on any ground)
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"change": {}, "world": "Glen"}`
- **Replies with:** because, conflicts, cost, create, notes, plan, plants, remove, revision, update, world
- **Limits:** Looks only. Pass its plan value to world_apply; a plan is refused once the scene has changed. In an open window the artist sees it too and may say yes or no there; the next reply tells which.

### world_apply

Make a natural world you can keep editing (ground, the real ground of an elevation map with its surveyed roads and streams, hills, eroded valleys, streams, rivers that find their own way, dams with lakes, ponds, paths, roads and trails that find their own way, caves, tunnels, bridges, trees, flowers, grass, rocks, whole plant communities, fish that swim, birds that fly and land, cars that drive on the roads, woods that age over the years), or change it: move the stream, widen the bridge, double the blossoms, switch the season. Only what depends on the change is made again, in place. Trees can be pruned by hand: delete branches in edit mode and they stay off. Objects moved, reshaped, painted, animated or deleted by hand stay that way, and your own objects are never touched. All of it happens or none of it, and the same plan sent twice happens once. Example: {"world":"Vale","change":{"seed":4,"size":80,"streams":[{"id":"brook","points":[[5,40],[0,0],[-6,-40]]}],"bridges":[{"id":"bridge","from":[-6,2],"to":[7,2]}],"layers":[{"id":"cherry","kind":"blossom","density":0.015,"spacing":5,"shore":[3,60]},{"id":"grass","kind":"grass","density":10,"spacing":0.2}]}}.

- **Nearby jobs:** `terrain_new` (ground that is made once); `scatter` (one layer on any ground); `checkpoint` (undo everything, not only the world)
- **Needs first:** plan from world_plan
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"change": {"season": "autumn"}, "world": "Vale"}`
- **Replies with:** because, changed, conflicts, cost, create, notes, plan, remove, revision, update, world
- **Check with:** `world_state`, `layout_check`, `render`
- **Limits:** undo takes back only its own last change and keeps work done by hand. Bridges are straight. Roads have no ditches, rails or pipes.

### world_options

Show up to six versions of a change side by side before choosing: each is made, rendered from the same camera with the same settings as the scene as it is now, and taken back, so the scene does not change. Each comes with its plan value, conflicts and triangle count. To accept one, call world_apply with its change and plan; to accept part of it, add without and plan again. Example: {"world":"Vale","options":[{"name":"slim","change":{"bridges":[{"id":"bridge","width":1.4}]}},{"name":"wide","change":{"bridges":[{"id":"bridge","width":2.4}]}}]}.

- **Nearby jobs:** `world_plan` (words and numbers without pictures); `storyboard` (several shots)
- **Needs first:** world, camera
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** `{"engine": "cycles", "folder": "options", "options": [{"change": {"streams": [{"id": "burn", "shift": [0.6, 0]}]}, "name": "a-little", "resolve": {"on:Shrine Main": "hold"}}, {"change": {"layers": [{"density": 0.022, "id": "cherry"}], "streams": [{"id": "burn", "shift": [1.1, 0]}]}, "name": "closer", "resolve": {"on:Shrine Main": "hold", "view:cherry": "clear"}}], "samples": 8, "width": 480, "world": "Glen"}`
- **Replies with:** camera, engine, options, scene_changed, world
- **Limits:** Pictures only; choose one and pass its plan to world_apply.

### world_state

Read an editable world: its description, its map with coordinate system, heights and credit, every part with the objects that carry it, what was changed by hand, what is protected, plants placed, shared and drawn, and the revisions to go back to.

- **Nearby jobs:** `world_plan` (what a change would do); `list_objects` (everything in the scene)
- **Needs first:** world
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"map_places": [[395900, 5092050]], "places": [[12.5, -30.25]], "world": "Place"}`
- **Replies with:** description, history, id, map, parts, places, revision, routes, scans, world
- **Limits:** Looks only.

### world_sketch

Read a drawing made from above as the layout of a world: each Grease Pencil layer is one thing, named path:way, stream:brook, road:main, bridge:plank, pond:pool, hill:top or pad:yard. Gives the change for world_plan and world_apply, with only what was drawn anew; an emptied layer takes its thing away. Draw with gp_new (plane top) and gp_draw, or by hand. Example: {"sketch":"Board","world":"Vale"}.

- **Nearby jobs:** `world_plan` (a layout in numbers)
- **Needs first:** a drawing made from above
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"sketch": "Yard with markers drawing", "world": "Ben yard"}`
- **Replies with:** change, next, notes, sketch
- **Check with:** `world_plan`, `world_apply`
- **Limits:** Looks only. A stream flows the way it was drawn. Widths, depths and heights stay as they are.

### water_check

Follow the water over an editable world as it is in the scene, hand edits included: where each river rises, falls and ends, how much land drains into it, whether it ever runs uphill, drops suddenly or lies under its own bed, whether a waterfall joins the river above and below, whether a lake behind a dam is closed and how much it holds, and every hollow where water would stand, with the reason for it. With from it tells where rain on each place ends up, such as on two sides of a ridge. Example: {"world":"Vale","from":[[-20,5],[20,5]]}.

- **Nearby jobs:** `world_state` (what the parts are and who changed them); `terrain_erode` (ground outside an editable world)
- **Needs first:** world
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"from": [[-60, 0], [60, -60], [60, 40]], "world": "Vale"}`
- **Replies with:** dams, falls, ok, ponds, problems, rivers, sinks, unexplained_sinks, water_from, world
- **Limits:** Looks only. It follows the ground and water as they are, but does not simulate moving water.

### world_own

Say who owns a part of an editable world. protect: ask before it is ever made again. release: stop asking. detach: it is yours, the world forgets it (give object to pick one of two copies). reset: throw away the hand edits and make it again. promote: take one plant out of a layer as an object of its own, by instance id or the one near a place; the rest stay where they are.

- **Nearby jobs:** `world_apply` (change the part instead)
- **Needs first:** world
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"action": "protect", "id": "bridge.rail_right", "world": "Vale"}`
- **Replies with:** id, protected
- **Check with:** `world_state`
- **Limits:** Parts given to the artist are never changed again until they are given back.

### look_plan

See what look_apply would do to a hand-made material, without touching it: which input, what feeds it, which other objects wear it, and conflicts with sliders moved by hand. With only object it lists the inputs, what feeds them, and the changes already there. Then call look_apply with the same request and the plan value. Example: {"object":"Lantern","adjust":[{"id":"warmer","input":"Base Color","tint":[1,0.7,0.4],"amount":0.5}]}.

- **Nearby jobs:** `describe` (every value of one node); `look_options` (see it first)
- **Needs first:** hand-made material
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"object": "Hull", "undo": true}`
- **Replies with:** changes, conflicts, material, notes, object, plan, revision
- **Limits:** Looks only. Colors and numbers, not normals or animated inputs.

### look_apply

Adjust a hand-made material without rewriting it: warmer, darker, rougher, worn in the crevices. Each change is one labelled node in front of one input, with sliders the artist can move, and none of the artist's own nodes is written. The same id changes the same node later; remove takes it out and joins the wire again. Undo gives back the node setup as it was and keeps what was done by hand since.

- **Nearby jobs:** `set_material` (a new or simple material); `node_graph` (build nodes); `surface_material` (a ready-made surface)
- **Needs first:** plan from look_plan
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"object": "Hull", "plan": "7e2f5a3c49163aa5ef5ed90b", "undo": true}`
- **Replies with:** added, changed, changed_ids, changes, conflicts, material, notes, object, plan, removed, revision
- **Check with:** `look_plan`, `render`
- **Limits:** undo takes back only its own last change. Game files need surface_bake first.

### look_options

Render up to six finishes of a hand-made material next to the scene as it is, before choosing. Each is made on a copy and thrown away, and comes with its plan value for look_apply. Example: {"object":"Lantern","options":[{"name":"warm","adjust":[{"id":"tone","input":"Base Color","tint":[1,0.7,0.4]}]},{"name":"dull","adjust":[{"id":"tone","input":"Roughness","times":1.5}]}]}.

- **Nearby jobs:** `render` (the scene as it is); `style_apply` (the look of a whole picture)
- **Needs first:** hand-made material, camera
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** `{"engine": "cycles", "folder": "lantern", "material": "Old Brass", "object": "Lantern", "options": [{"adjust": [{"amount": 0.8, "brightness": 1.35, "id": "warmer", "input": "Base Color", "tint": [1, 0.74, 0.5]}, {"id": "duller", "input": "Roughness", "times": 1.5}], "name": "warm", "resolve": {"shared": "own"}}, {"adjust": [{"brightness": 1.6, "id": "verdigris", "input": "Base Color", "saturation": 0.7, "tint": [0.25, 0.85, 0.7], "where": {"on": "crevices", "size": 0.15}}, {"id": "crust", "input": "Metallic", "times": 0.35, "where": {"on": "crevices", "size": 0.15}}], "name": "verdigris", "resolve": {"shared": "own"}}], "samples": 24, "width": 384}`
- **Replies with:** camera, engine, object, options, scene_changed
- **Limits:** Pictures only; made on a copy.

### open_blend

Open a .blend from the workspace, such as one an artist worked on in Blender, in place of the scene that is open. Everything in it stays as it is; scripts inside it are not run. The file itself changes only if you save over it. In an open Blender window with unsaved work it refuses unless discard is true.

- **Nearby jobs:** `import_model` (bring a model into this scene); `asset_link` (use a published asset); `scene_use` (another scene of this file)
- **Needs first:** .blend in the workspace
- **Changes:** the scene
- **After a crash:** saved at once
- **Example that ran:** `{"discard": true, "path": "half.blend"}`
- **Replies with:** camera, missing_images, missing_linked_files, objects, scene, was_open_for_editing, worlds_you_can_edit
- **Check with:** `list_objects`, `world_state`
- **Limits:** Replaces the open scene. Save a checkpoint first.

### exact_find

Find the point a person means, on a curve, cable, mesh, lattice or hair: the last point, the selected one, the one near a place, or the one under a pixel of the camera picture. Each comes with its address, its place, whether something hides it, and sure, which is false when more than one fits: then show them with exact_options and ask which one. Example: {"object":"Antenna","which":"last"}.

- **Nearby jobs:** `describe` (every value of one item); `scene_check` (what the camera sees of whole objects)
- **Needs first:** a curve, mesh, lattice or hair
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"object": "Antenna 2", "which": "ends"}`
- **Replies with:** ask, found, notes, points, sure
- **Check with:** `exact_options`
- **Limits:** Points of the shape itself, not the ones a modifier makes; copies finds one copy of a Geometry Nodes scatter. When sure is false, ask.

### exact_plan

Look at what one exact edit would do before it is made: move a single control point, handle, vertex or object by a millimetre, or change one setting. Tells what the distance means in the world, what Blender can really store, which handles, surfaces and other objects change with it, how many pixels it is in the picture, and what has to be asked first. With picture instead of a change, only the picture is corrected (brighter, less colour, a tint) in a soft circle that follows the target, and nothing in the scene moves. The scene stays as it is. Then call exact_apply with the same request and the plan value. With no arguments it lists the edits and marks in the file. Example: {"id":"tip","target":"objects/Antenna/data/splines/0/bezier_points/3","move":{"by":[1,0,0],"unit":"mm","axes_of":"Hull"}}.

- **Nearby jobs:** `describe` (values without a change); `world_plan` (a whole world); `look_plan` (a material); `compositor` (the whole picture)
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"add": {"radius": 0.1}, "id": "p", "target": "mark:plug"}`
- **Replies with:** also, changes, conflicts, do, frames, id, notes, plan, scene_changed, screen, target
- **Limits:** Looks only. Keyed or driven settings and shapes with shape keys are refused.

### exact_apply

Make one exact edit that was planned, or take it out again (undo) and leave all work done since, also after a rename, a reversed curve, or a file that was saved and reopened. If the thing or anything the plan depends on has changed, nothing is written: the reply says what is different, where the point is now, and what the same wish would do. The same plan sent twice happens once.

- **Nearby jobs:** `set_props` (many settings at once, without a note to take them back); `transform` (place whole objects); `mesh_edit` (reshape many points of a mesh); `edit_keys` (what is animated)
- **Needs first:** plan from exact_plan
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"plan": "141ea2375ddbf4593bf10550", "undo": "tip"}`
- **Replies with:** also, changed, changes, conflicts, do, frames, id, notes, plan, screen, target
- **Check with:** `exact_plan`, `exact_options`
- **Limits:** Up to 200 edits are kept in the file. undo takes one of them out and keeps later hand work. A picture correction follows the path its target had then: plan it again after the target or the camera moves.

### exact_options

Close-up pictures for one exact edit. show makes a numbered close-up of each of up to six candidates, one picture of where they all are, one sheet with everything, and the question to ask once, with words for where each one is. options renders up to six versions of an edit beside the scene as it is, each with a plan value for exact_apply. Example: {"id":"tip","target":"mark:tip","options":[{"name":"one","move":{"by":[1,0,0],"unit":"mm"}},{"name":"three","move":{"by":[3,0,0],"unit":"mm"}}]}.

- **Nearby jobs:** `render` (the whole picture); `look_options` (finishes of a material)
- **Needs first:** camera
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** `{"engine": "cycles", "folder": "which", "samples": 16, "show": ["objects/Antenna 2/data/splines/0/bezier_points/0", "objects/Antenna 2/data/splines/0/bezier_points/3"]}`
- **Replies with:** all, ask, camera, notes, points, scene_changed, sheet
- **Limits:** Pictures only; the scene is put back to the bit.

### exact_mark

Name a point, handle, object or setting, so that mark:<name> still finds it after renames, reversals and added points. The name is kept in the .blend. remove takes a mark away, or forgets an edit and leaves its change in the scene for good.

- **Nearby jobs:** `set_props` (rename a whole object)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"name": "plug", "target": "objects/Comms mast/data/splines/0/bezier_points/0"}`
- **Replies with:** mark, target, use_as
- **Check with:** `exact_plan`
- **Limits:** A mark is lost when its point is deleted. A name inside the file, not a tag on the shape.

## buildings

### building_make

Make or change one building: temple, pagoda, teahouse, workshop, cottage, house, townhouse, shop, barn, shed, stall or apartment block, with walls, posts, doors that turn on their hinges, windows, stairs and a tiled roof, and inside it, if asked, rooms with furniture. Say only what matters; the style fills in the rest. Send the same id with one setting to change it: other settings, posts that stay and everything moved, painted or reshaped by hand are kept. If the change would undo handwork it writes nothing and returns conflicts to answer. Example: {"id":"temple","style":"temple","at":[0,0],"bays":3}, later {"id":"temple","bays":5}. Furnish a house: {"id":"home","inside":"furnished"}.

- **Nearby jobs:** `town_make` (streets with many buildings); `prop_new` (a single prop); `precise_model` (exact machined parts); `world_apply` (the land around it)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"bay": 2.9, "id": "home"}`
- **Replies with:** changed, conflicts, id, next, notes, warnings, world, would_create, would_remove, would_update
- **Check with:** `building_check`, `render`
- **Limits:** A new world is made for it if there is none. If hand work would be lost it writes nothing and asks. Rooms and furniture only when inside is set. Rectangular buildings only.

### town_make

Make or change a small town, village, market square, farm or block of flats: streets that follow the land, houses in lots along them, a square with stalls and a well, benches, lamps, fences and carts. Every building is varied and stands level on uneven ground. More houses leave the ones there are in place, one lot can be changed by its number, and things moved by hand stay. Example: {"id":"town","layout":"market","look":"old_town","houses":12}, later {"id":"town","lots":{"3":{"style":"shop","storeys":3}}}.

- **Nearby jobs:** `building_make` (one building, or one lot by its own settings); `world_apply` (hills, streams and plants)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"id": "market", "layout": "market"}`
- **Replies with:** changed, created, id, lots, notes, removed, revision, triangles, updated, world
- **Check with:** `building_check`, `render`
- **Limits:** Small towns, not cities. More houses leave the ones there are in place.

### building_check

Test buildings and towns as someone who lives there: walks from the way in to every door, swings each door through its arc, goes through every room and up the stairs of buildings with rooms, looks through every window and doorway for things across it, finds furniture and your own objects that hang in the air, and posts out of line. Says what is in the way, by name. For one building it also gives its sockets: landing, door, sides and eave corners, where bridges, lanterns or more buildings join. Example: {"id":"town"}.

- **Nearby jobs:** `layout_check` (any objects, not only buildings); `scene_check` (what the camera sees)
- **Needs first:** building or town
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"id": "farm"}`
- **Replies with:** buildings, doors, indoors, ok, problems, standing_checked, walk, world
- **Limits:** Looks only. Goes indoors only where a building has rooms.

## layout

### scene_tree

How the scene is put together: parents and children, collections, view layers, copies, shared data, linked files, units, real sizes and places in the world, and why something is not seen. Narrow it with find, under, types or only. find also looks inside collection instances, however deep, where list_objects cannot. Example: {"find":"lantern","only":["hidden"]}.

- **Nearby jobs:** `list_objects` (sizes and places as numbers); `describe` (every setting of one object)
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"find": "Falls"}`
- **Replies with:** found, objects, objects_in_scene, units, view_layer
- **Limits:** Looks only.

### scene_group

Change what belongs together, without moving anything. parent hangs objects from another (or from a bone) and unparent takes them off: places, keys and drivers stay as they are, or nothing happens. collect puts objects in a collection, uncollect takes them out. isolate shows only these in one view layer and leaves the other layers alone; show_all undoes that. Example: {"action":"parent","objects":["Lantern"],"to":"Gate"}.

- **Nearby jobs:** `arrange` (places); `join_objects` (one mesh)
- **Needs first:** objects
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"action": "collect", "objects": ["Lintel", "Post *"], "to": "Gate"}`
- **Replies with:** added, also_in, collection
- **Check with:** `scene_tree`
- **Limits:** Nothing moves when a parent changes.

### arrange

Place objects by how they relate. snap sets things on a surface, also a tilted or bumpy one: they stay upright unless lean is given. align lines them up, distribute spaces them evenly, origin moves a mesh's origin and leaves the mesh where it is. Children come along. Locked, linked and keyed objects are refused by name. preview shows the moves first. Example: {"action":"snap","objects":["House"],"to":"Hillside"}.

- **Nearby jobs:** `transform` (one object by numbers); `scatter` (many copies)
- **Needs first:** objects
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"action": "snap", "objects": ["Stone"], "to": "Ground"}`
- **Replies with:** changed, stands
- **Check with:** `layout_check`
- **Limits:** Locked objects and linked data are refused.

### layout_check

Find what stands wrong, by name and distance: things that float, cut into each other or sit inside each other, are too close, stick out of what should hold them, or block a path (steps, headroom, width, holes). Measured on the finished surfaces, copies included. Joints you meant go in allow. For what a camera sees use frame_check. Example: {"allow":[{"a":"Beam*","b":"Post*"}],"paths":[{"points":[[0,-4,0],[0,6,3]],"width":0.8}]}.

- **Nearby jobs:** `scene_check` (what the camera sees); `mesh_info` (faults inside one mesh)
- **Needs first:** objects
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"allow": [{"a": "Post*", "b": "Lintel"}], "paths": [{"name": "through the gate", "points": [[0, -6, 0], [0, 10, 0]], "width": 1.2}]}`
- **Replies with:** allowed_intersections, count, measured, ok, paths, problems
- **Limits:** Looks only.

### frame_check

What each camera sees of the things that matter: out of the frame, hidden and by what, behind something see-through, cut by the clipping range, cut off, too small, not rendered and why, or floating. For several cameras and frames at once. Hold a shot to a layout: save it, then compare after changes, or say what you expect. Example: {"cameras":["*"],"landmarks":["Bridge","Gate","Falls"],"save":"layout/valley.json"}.

- **Nearby jobs:** `scene_check` (one camera in words); `solve_camera` (match a photo)
- **Needs first:** camera
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** `{"compare": "layout/court.json", "landmarks": ["Lintel", "Falls"]}`
- **Replies with:** measured_at, ok, picture_size, pictures, problems
- **Limits:** Looks only.

### review_sheet

A labelled sheet to judge the work by, from fixed cameras: finished, clay, wire, normals (backs of faces in red), UV checker, materials in plain light, crops beside an earlier review, and a strip of frames. The reply names inside-out faces, missing pictures, missing UVs, and a loop that jumps, with the bone. Clean tiles are kept in review/<name>/. Make the final picture with render. Example: {"name":"v2","before":"v1","crops":[{"box_percent":[40,30,60,60]}],"strip":{"loop":true}}.

- **Nearby jobs:** `render` (one picture); `world_options` (versions of a change)
- **Needs first:** objects
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** `{"name": "court", "preview_size": 900, "return_image": true, "samples": 4, "width": 320}`
- **Replies with:** evidence, folder, found, frame, ok, sheet, sheet_size, tiles
- **Limits:** Pictures only.

## space

### space_place

Make or change a place in a scene of any size, exact to a nanometer: a star, a planet, a port, a ship, an antenna tip. A place sits in another and moves with it; objects given to it keep their own numbers inside it, in Blender's precision (0.03 mm steps at 300 m), so give what needs less its own place. Lengths are meters, or text such as "1 mm", "384400 km", "1.2 au", "4 ly". What you leave out stays. Then call space_origin on the place the camera is near. Example: {"name":"Port","in":"Planet","ground":{"latitude":12,"longitude":40},"objects":["Quay","Ship"]}.

- **Nearby jobs:** `transform` (things within a few kilometers); `keyframe` (motion inside a place)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"name": "Dock", "remove": true}`
- **Replies with:** removed
- **Check with:** `space_info`, `space_origin`
- **Limits:** Only the place itself is exact to a nanometer: objects keep their own numbers inside it, in Blender's precision (0.03 mm steps at 300 m). Blender only shows it exactly once space_origin is near.

### space_origin

Choose what Blender's origin is, so that what the camera is near is held to a fraction of a micrometer. Nothing moves in the picture. For a shot that is near one place first and another later, give cuts: the origin changes between two frames, outside the shutter. Also sets how fast true time runs. Example: {"place":"Port","cuts":[{"frame":120,"place":"Moon base"}]}.

- **Nearby jobs:** `space_place` (move one place); `set_camera` (only look elsewhere)
- **Needs first:** place
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"cuts": [], "place": "Base"}`
- **Replies with:** axes, only_good_from_afar, origins
- **Check with:** `space_info`, `render`
- **Limits:** Loose objects, simulations and hand-changed keys stop it until you say what to do.

### space_fly

Fly a camera, or a place with its objects, through stops in any places, such as from orbit down to a ship's antenna. It ends exactly where you say. The camera can look at a point all the way. Keys go on the place that carries it: your own keys on the camera stay. Example: {"name":"Descent","camera":"Shot cam","stops":[{"frame":1,"place":"Planet","at":[0,0,"9000 km"]},{"frame":240,"place":"Ship","at":[4,-6,2]}],"look_at":{"place":"Ship"}}.

- **Nearby jobs:** `set_camera` (a still view); `keyframe` (a camera move within a scene); `turntable` (circle one object)
- **Needs first:** place
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"camera": "Moon cam", "look_at": {"at": [0, 0, 1], "place": "Base"}, "name": "Moon watch", "stops": [{"at": [9, -9, 4], "frame": 1, "place": "Base"}, {"at": [6, -11, 3], "frame": 60, "place": "Base"}]}`
- **Replies with:** camera, ease, ends_off_by, frames, marker, place
- **Check with:** `space_info`, `render`
- **Limits:** Flies straight from stop to stop and says when that goes through a planet.

### space_body

Give a place its surface: a ball of true size, fine where the camera lands and coarser toward the far side, or flat rings around it. Set the place's radius with space_place first. Has longitude and latitude UVs for planet maps. Calling it again remakes the mesh and keeps materials. Example: {"place":"Planet","near":"Port"}.

- **Nearby jobs:** `add_primitive` (a ball seen from outside); `terrain_new` (hills and valleys)
- **Needs first:** place with a radius
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"near": "Base", "place": "Moon"}`
- **Replies with:** faces, made, object, shape
- **Check with:** `space_info`, `render`
- **Limits:** Smooth, without mountains: add a terrain_new at the place for those.

### space_info

Where every place truly is, what Blender holds for it, its smallest step there, what was moved by hand, and for each camera how many pixels rounding can cost, with the origin that would mend it. Changes nothing.

- **Nearby jobs:** `world_report` (cost of a big world); `scene_check` (what the camera sees); `list_objects` (Blender's own numbers)
- **Needs first:** place
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"from": "Star", "place": "Moon"}`
- **Replies with:** axes, cameras, frame, origin, places
- **Limits:** Looks only.

## interchange

### usd_export

Export the scene, or named objects, to USD (.usda text, .usdc binary, .usdz single file) with the up axis and units the other studio uses. Meshes, skeletons, shape keys, cameras, lights, materials and textures. The file is reopened with OpenUSD and validated before it replaces an old one; anything that did not make it in is named.

- **Nearby jobs:** `export_model` (game engines); `alembic_export` (only baked shapes)
- **Needs first:** objects
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** `{"animation": true, "output": "usd/shot.usda"}`
- **Replies with:** animated, bytes, default_prim, fps, meters_per_unit, object_count, objects, objects_missing, output, prims, problems, range, textures, up_axis
- **Check with:** `exchange_check`
- **Proven for:** Bring in and write USD and Alembic scenes

### usd_import

Import a USD file, or only some prims of it, into its own collection, converted to meters and Z up. Pick variants on the way in. The timeline is left alone unless set_timeline. Files that link outside the workspace are refused.

- **Nearby jobs:** `import_model` (glTF, FBX, OBJ)
- **Needs first:** USD file
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"collection": "From client", "path": "usd/z.usdc"}`
- **Replies with:** collection, count, file_fps, file_meters_per_unit, file_range, file_up_axis, imported, types, warnings
- **Check with:** `exchange_check`
- **Proven for:** Bring in and write USD and Alembic scenes

### usd_info

Look inside a USD file without importing it: up axis, units, fps, frame range, prims, variants, every file it links to, missing files, and problems found by OpenUSD's own validators.

- **Nearby jobs:** `usd_import` (bring it in)
- **Needs first:** USD file
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"path": "tex/poster.usda"}`
- **Replies with:** default_prim, file_count, files, fps, meters_per_unit, missing_files, path, prim_count, prims, problems, range, types, up_axis, variants

### usd_compose

Write a small USD file that puts other files together without copying them: reference or instance assets at positions, stack layers (strongest first), or give an asset a set of variants. Assets in other units or with another up axis are corrected and listed under converted. Links are relative, so the folder can move.

- **Nearby jobs:** `usd_export` (write the scene)
- **Needs first:** USD files
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** `{"output": "usd/top.usda", "sublayers": ["usd/shot.usda"]}`
- **Replies with:** converted, fps, meters_per_unit, output, prim_count, problems, range, references, sublayers, up_axis
- **Check with:** `usd_info`

### alembic_export

Export baked geometry and cameras to Alembic (.abc), Y up: every frame of simulations, rigs and deformations as plain moving points. No materials or lights. samples_per_frame above 1 keeps curved motion for motion blur.

- **Nearby jobs:** `usd_export` (materials and layers too)
- **Needs first:** objects
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** `{"frames": [1, 1], "output": "odd.abc"}`
- **Replies with:** bytes, fps, frames, object_count, objects, output, samples_per_frame, type_left_out, up_axis
- **Check with:** `exchange_check`
- **Proven for:** Bring in and write USD and Alembic scenes

### alembic_import

Import an Alembic file into its own collection. Moving objects keep reading the file, so leave it in place. The timeline is left alone unless set_timeline.

- **Nearby jobs:** `usd_import` (USD)
- **Needs first:** .abc file
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"path": "abc/shot.abc", "scale": 0.5}`
- **Replies with:** collection, count, file_range, imported, types, warnings
- **Check with:** `exchange_check`
- **Proven for:** Bring in and write USD and Alembic scenes

### vdb_import

Import smoke, clouds or fire saved as OpenVDB (from Houdini, EmberGen or a library), one file or a numbered sequence, with a lit material that reads the file's own density and flames. The scene keeps reading the files.

- **Nearby jobs:** `gas_sim` (make smoke here); `fog` (even haze)
- **Needs first:** .vdb file
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"location": [0, 0, 0], "look": "fire", "name": "Cloud", "path": "in/plume_0001.vdb"}`
- **Replies with:** density_grid, file_frame, grids, heat_grid, notes, object, sequence, size_m
- **Check with:** `fluids_info`, `render`

### exchange_check

Measure a USD or Alembic file against the scene: the largest distance in millimeters between each mesh and camera and its copy in the file, on several frames. USD is read with OpenUSD, not Blender's importer. Run it after an export and before sending.

- **Nearby jobs:** `delivery_check` (a delivery folder)
- **Needs first:** USD or Alembic file
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"path": "out/hero.usdc", "tolerance_mm": 0.5}`
- **Replies with:** compared, frames, not_in_file, notes, objects, only_in_file, path, read_with, seconds, tolerance_mm, verdict, worst_mm

### view_layers

Split a shot into view layers for compositing: which collections each one shows, holds out or keeps only for bounce light and shadows, material and world overrides, samples, passes, custom AOVs, and light groups so each light can be graded later. Group objects into collections in the same call. With no arguments: report the layers.

- **Nearby jobs:** `scene_use` (a separate shot); `compositor` (put them together)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"layers": [{"holdout": ["fg"], "include": ["fg", "bg"], "name": "cut"}, {"include": ["fg", "bg"], "material_override": "Floor_mat", "name": "clay", "samples": 4}], "remove": ["front", "back"]}`
- **Replies with:** in_every_layer, layers, light_groups
- **Check with:** `describe`
- **Proven for:** Keep one shot's layers apart with view layers

### layers_render

Render view layers with all their passes and light groups to multilayer EXR, one file per frame or per layer and frame, in a named linear color space that is written in the file. Reads the result back: channels, color space, and whether the light groups add up to the picture. The scene's render settings are put back.

- **Nearby jobs:** `render_passes` (one frame, one layer)
- **Needs first:** view_layers
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** `{"color_space": "Linear Rec.709", "engine": "cycles", "height": 32, "output": "ws/a.exr", "samples": 4, "width": 32}`
- **Replies with:** bytes, channels, color_space, device, engine, files, layers, samples, seconds, size, written
- **Limits:** Stopped in the middle: the same call again renders only the missing frames, in an open window all of them.
- **Proven for:** Render view layers for compositing in one call; Put together separate render layers and passes; Keep one shot's layers apart with view layers

### color_manage

Set the scene's color management: display, view (AgX, ACES 2.0, ACES 1.3, Filmic, Standard...), look, exposure, gamma, white balance, and the working space (Linear Rec.709, Linear Rec.2020 or ACEScg; existing colors are converted). All or nothing. See color_info for names.

- **Nearby jobs:** `render_settings` (only exposure and contrast)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"exposure": 0, "look": "None", "view": "AgX"}`
- **Replies with:** display, exposure, gamma, look, view, white_balance, working_space
- **Check with:** `color_info`
- **Proven for:** Studio colour: ACES, OCIO and lookup tables

### color_info

Color settings in use and the names on offer: displays with their views, looks, color spaces (camera logs, ACES, displays), from Blender's OpenColorIO config or another studio's config in the workspace.

- **Nearby jobs:** `picture_scopes` (a finished picture)
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{}`
- **Replies with:** color_spaces, config, displays, looks, now, working_space, working_spaces

### image_convert

Convert an image or numbered sequence with OpenColorIO: between color spaces (to_space), or through a display and view to a finished picture (view). Optionally apply a client's LUT after converting to the space it expects (to_space). EXR, DPX, TIFF, PNG and JPEG. Tells you which source space it used and why.

- **Nearby jobs:** `surface_tile` (make a texture)
- **Needs first:** pictures
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** `{"output": "conv/s.jpg", "path": "ramp.exr", "view": "AgX"}`
- **Replies with:** depth, from, from_because, output, size, to, written
- **Check with:** `picture_scopes`

### lut_export

Bake the scene's look (display, view, look, exposure, gamma) into a 3D .cube LUT, so an editor or grading suite shows the same picture as Blender. Input is a log space. The LUT is read back and compared with what Blender writes; the difference is reported in 8-bit steps.

- **Nearby jobs:** `style_brief` (the look in words)
- **Needs first:** color_manage
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** `{"output": "lut/show.cube", "size": 17}`
- **Replies with:** bytes, checked_against, display, exposure, gamma, input_space, look, mean_8bit, output, p99_8bit, size, view, warning, worst_8bit
- **Check with:** `color_info`
- **Proven for:** Studio colour: ACES, OCIO and lookup tables

### color_config

Make a color folder for a show: an OpenColorIO config with the client's LUTs and CDL grades added as views and looks, set up as a Blender project so scenes saved in it open with those names. Other OpenColorIO tools load ocio/config.ocio. save_scene puts a copy of the current scene in it.

- **Nearby jobs:** `color_manage` (use it)
- **Changes:** the scene, and writes files
- **After a crash:** saved at once
- **Example that ran:** `{"folder": "show_color", "grades": [{"kind": "view", "lut": "client.cube", "name": "Client Film", "space": "ACEScct"}, {"cdl": {"offset": [0.01, 0, 0], "power": [1, 1, 1], "saturation": 0.9, "slope": [1.1, 1, 0.9]}, "kind": "look", "name": "Day Grade", "space": "ACEScct"}], "name": "Show", "save_scene": "shot.blend"}`
- **Replies with:** config, folder, looks, scene, valid, views
- **Check with:** `color_info`

### delivery_pack

Copy finished files into deliveries/<name>/v001 (then v002...) with everything the USD files link to, a manifest with checksums, frame rate, units and color spaces, and a README for the person who receives it. Versions are never overwritten. Refuses a USD with missing links.

- **Nearby jobs:** `shot_publish` (a version of the .blend)
- **Needs first:** finished files
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** `{"files": ["abc/box.abc"], "name": "S01_to_comp"}`
- **Replies with:** added, bytes, count, folder, version
- **Check with:** `delivery_check`

### delivery_check

Check a delivery folder against its manifest: changed, missing and extra files. Run it on what you received or before sending.

- **Nearby jobs:** `exchange_check` (the content of a file)
- **Needs first:** delivery_pack
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"folder": "deliveries/S01_to_comp/v001"}`
- **Replies with:** changed, count, extra, folder, missing, notes, verdict

## micro

### micro_stage

Set the scale of a microscopic scene and make its camera, lights, background and scale bar. Call it first: field_um is how much world the picture shows from left to right. Call it again to reframe or switch the imaging look; the scale itself is fixed once something is built. Looks: cinematic, sem (electron microscope, grey), fluorescence, brightfield (stained slide), darkfield.

- **Nearby jobs:** `light_rig` (ordinary sizes)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"field_um": 30, "look": "sem"}`
- **Replies with:** camera, distance, field, look, materials_switched, scale, scale_bar
- **Check with:** `micro_info`
- **Limits:** Do this first: sizes follow its scale.

### cell_new

One detailed cell as a mesh. animal and plant cells hold a nucleus, organelles and vesicles that never cut each other; red_blood has the measured human shape and volume.

- **Nearby jobs:** `tissue_new` (many cells)
- **Needs first:** micro_stage
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"cutaway": true, "kind": "animal", "name": "Cell"}`
- **Replies with:** body_volume_um3, faces, kind, name, parts, scale, size_um, vertices
- **Check with:** `micro_info`

### tissue_new

Up to 3,000 packed cells that share walls the way real tissue does, each with a nucleus. sheet is one layer, block and ball are solid. Growable with micro_grow.

- **Nearby jobs:** `cell_new` (one in detail)
- **Needs first:** micro_stage
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"count": 20, "name": "Thing", "shape": "ball"}`
- **Replies with:** cells, faces, growable, mean_cell_volume_um3, name, scale, size_um, vertices
- **Check with:** `micro_info`

### cell_divide

Animate an egg dividing: the chromosomes line up and part, the neck pinches, the daughters round up and nestle, for 1 to 6 generations (2 to 64 cells). Total volume stays the same on every frame. Makes a collection of keyed objects with shape keys.

- **Nearby jobs:** `micro_grow` (simple growth)
- **Needs first:** micro_stage
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"chromosomes": 0, "frames": [1, 48], "generations": 2, "name": "Embryo"}`
- **Replies with:** chromosomes, collection, final_cells, final_diameter_um, frames, objects, scale, start_diameter_um
- **Check with:** `micro_info`

### virus_new

A virus particle. capsid is an icosahedral shell built by the Caspar-Klug rule from h and k, so T = h² + hk + k²; corona is a round envelope with spikes; phage has a shell, a tail and six legs.

- **Nearby jobs:** `cell_new` (cells)
- **Needs first:** micro_stage
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"h": 1, "k": 1, "kind": "capsid", "name": "Thing"}`
- **Replies with:** faces, kind, name, parts, scale, size_nm, vertices
- **Check with:** `micro_info`

### dna_new

A DNA double helix with real B-form measures (2 nm wide, 0.34 nm per base pair, 10.5 pairs a turn, right-handed) and coloured base pairs: A red, T yellow, G green, C blue. Growable.

- **Nearby jobs:** `crystal_lattice` (crystals)
- **Needs first:** micro_stage
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"name": "Thing", "sequence": "GATTACA"}`
- **Replies with:** base_pairs, complement_start, faces, growable, length_nm, name, scale, sequence_start, size_nm, turns, vertices
- **Check with:** `micro_info`

### crystal_new

A crystal with the true angles of a mineral, or of any cell, symmetry and faces you give. count above 1 makes a cluster; on spreads them over a mesh (inward: true lines a geode). Growable.

- **Nearby jobs:** `snowflake_new` (snow); `crystal_lattice` (its atoms)
- **Needs first:** micro_stage
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"mineral": "garnet", "name": "Thing"}`
- **Replies with:** crystals, faces, faces_per_crystal, forms_shown, growable, name, scale, size_um, vertices
- **Check with:** `micro_info`

### crystal_lattice

The atoms of a real crystal as balls and sticks, at measured positions, up to 12,000 atoms. Use a field_um near 0.003.

- **Nearby jobs:** `crystal_new` (the outside)
- **Needs first:** micro_stage
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"cells": [2, 2, 2], "name": "Thing", "structure": "halite"}`
- **Replies with:** atoms, bond_length_angstrom, bonds, cell_angstrom, faces, name, scale, size_nm, structure, vertices
- **Check with:** `micro_info`

### snowflake_new

A snow crystal grown cell by cell from vapour, with six exactly equal arms. Growable: micro_grow replays the growth.

- **Nearby jobs:** `crystal_new` (minerals)
- **Needs first:** micro_stage
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"name": "Thing", "resolution": 40}`
- **Replies with:** faces, fill, frozen_cells, growable, growth_steps, kind, name, scale, size_um, vertices
- **Check with:** `micro_info`

### fibre_new

Threads seen up close. weave and knit cross over and under without touching; yarn is twisted plies; network is a mat of wandering fibres; hair is a scaled shaft. Growable. filaments builds each thread from 7 or 19 finer ones.

- **Nearby jobs:** `branch_new` (branching); `curve_new` (one cable)
- **Needs first:** micro_stage
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"kind": "weave", "name": "Thing", "threads": [5, 5]}`
- **Replies with:** crossings, faces, growable, kind, name, pattern, scale, size_um, vertices, warp, warp_on_top, weft
- **Check with:** `micro_info`

### branch_new

A branching tree that fills space: neuron (cell body, dendrites, axon with end bulbs), vessel, mycelium or coral. Every fork keeps the width law of the real thing. Growable from the root out.

- **Nearby jobs:** `prop_new` (trees); `fibre_new` (threads)
- **Needs first:** micro_stage
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"density": 80, "kind": "vessel", "name": "Thing"}`
- **Replies with:** branching_exponent, faces, forks, growable, kind, name, scale, segments, size_um, tip_um, tips, trunk_um, vertices
- **Check with:** `micro_info`

### pattern_grow

Grow a reaction-diffusion pattern (Gray-Scott) as colour and relief: on a new sheet or sphere (give name), or on your own mesh (give object, 500 to 150,000 even vertices). With frames it plays as an animation. In place on object: keep a copy if you need the original.

- **Nearby jobs:** `surface_material` (ready patterns)
- **Needs first:** mesh object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"name": "Thing", "pattern": "spots", "resolution": 60, "steps": 1500}`
- **Replies with:** coverage, faces, feed, kill, name, pattern, scale, size_um, steps, vertices
- **Check with:** `micro_info`

### micro_grow

Animate a crystal, cluster, snowflake, tissue, DNA, fibre or branch growing from nothing to its full shape, in the order it really forms. Plays in renders; a GLB gets the shape at the current frame.

- **Nearby jobs:** `cell_divide` (division); `shape_key` (your own change)
- **Needs first:** a micro object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"ease": "slow_end", "object": "Druse"}`
- **Replies with:** ease, frames, note, object, reverse
- **Check with:** `micro_info`

### micro_swarm

Copies of an object, up to 3,000, that share its mesh and move without running into each other: brownian (real diffusion for the size, temperature and thickness of the fluid), flow (through a round tube along X, fastest in the middle), swim (runs and tumbles) or still. Makes a collection.

- **Nearby jobs:** `crowd_new` (people and animals); `scatter` (still copies)
- **Needs first:** an object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"count": 40, "motion": "flow", "name": "Blood", "object": "Red", "region_um": [120, 40, 40]}`
- **Replies with:** bounding_diameter, collection, count, fastest_um_s, frames, lanes, motion, scale
- **Check with:** `micro_info`

### micro_zoom

Zoom the camera from one field of view to another at a constant rate, up to a million times, with the target held in the middle. Hides the scale bar, whose number would be wrong. Chain shots for a longer zoom.

- **Nearby jobs:** `camera_lens` (a small zoom)
- **Needs first:** micro_stage
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"from_um": 400, "object": "Druse", "to_um": 40}`
- **Replies with:** camera, field, frames, magnification, scale_bar_hidden, zoom_per_frame
- **Check with:** `micro_info`

### micro_info

Scale, look, and every micro object with its size in µm, vertices, open edges and whether it can grow; swarms with their counts.

- **Nearby jobs:** `world_report` (big worlds)
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{}`
- **Replies with:** field, look, objects, scale, scale_set, swarms

## studio

### asset_publish

Publish a write-once Blender collection version from a self-contained authoring file. Pack media before publishing.

- **Nearby jobs:** `save_blend` (an ordinary copy); `shot_publish` (a whole shot)
- **Needs first:** a scene with only the asset
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** `{"name": "rig", "version": 1}`
- **Replies with:** blend, collection, kind, name, schema, version
- **Check with:** `asset_link`
- **Limits:** A version can never be overwritten.
- **Proven for:** Publish an asset and reuse it by version

### asset_link

Link an exact published asset version into the active scene after checking its manifest and Blender file hash.

- **Nearby jobs:** `import_model` (other file types)
- **Needs first:** asset_publish
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"name": "rig", "version": 1}`
- **Replies with:** blend, collection, kind, name, schema, version
- **Check with:** `list_objects`
- **Limits:** Read-only until asset_override.
- **Proven for:** Publish an asset and reuse it by version

### asset_override

Create or reuse an editable linked rig hierarchy from a verified studio asset already linked in the active scene. Replaces its linked scene root and returns local armature names for pose_keys. The published asset remains linked and unchanged.

- **Nearby jobs:** `asset_link` (only show it)
- **Needs first:** asset_link
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"name": "rig", "version": 1}`
- **Replies with:** armatures, asset, collection
- **Check with:** `list_objects`

### shot_publish

Save a write-once Blender shot version and record exact shared asset pins and file checksums. Pack media before publishing.

- **Nearby jobs:** `save_blend` (an ordinary copy)
- **Needs first:** shot
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** `{"name": "bell", "version": 1}`
- **Replies with:** assets, blend, frames, kind, name, schema, setup, version
- **Limits:** A version can never be overwritten.

### asset_compare

See what another version of a linked asset would do to this shot, without touching it: hand changes that stay, values that come from the new version, parts added or gone, and conflicts where both sides changed the same thing. Compared by axis. Gives the plan value for asset_upgrade.

- **Nearby jobs:** `shot_list` (which shots are behind at all); `asset_link` (the asset is not in the shot yet)
- **Needs first:** asset_link
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"name": "temple", "version": 2}`
- **Replies with:** added, asset, conflicts, from, from_asset, kept_by_hand, plan, removed, to
- **Limits:** Compares objects and values changed by hand. A new mesh shape under a hand-moved part shows as nothing to ask.

### asset_upgrade

Move this shot, and only this shot, to another version of a linked asset, newer or older. Hand changes, cameras and local materials stay. Needs the plan from asset_compare and an answer for each conflict. undo:true goes back, and keeps what was changed by hand since.

- **Nearby jobs:** `asset_link` (the first time)
- **Needs first:** plan from asset_compare
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"name": "temple", "undo": true}`
- **Replies with:** asset, from, kept_later_hand_changes, to, undone
- **Check with:** `asset_compare`, `render`
- **Limits:** undo goes back one upgrade and keeps later hand changes. Works on one shot at a time.

### shots_upgrade

Bring another version of an asset to many published shots at once. Without plan it only reports, shot by shot: hand changes that stay, what comes from the asset, and conflicts to ask about. With plan it publishes each shot as its next version. Published versions are never changed, and the open scene stays open.

- **Nearby jobs:** `asset_upgrade` (only the shot that is open)
- **Needs first:** published shots that link the asset; the plan from its own report
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** `{"asset": "temple", "version": 3}`
- **Replies with:** applied, asset, next, plan, shots, to
- **Check with:** `shot_list`, `open_blend`
- **Limits:** Published versions are never changed; each shot gets its next version. To go back, send the older asset version. Not in a Blender window somebody works in.

### shot_list

Every published shot at its newest version: frames, frame rate, units, camera, color setup, the exact asset versions it links, which of those have a newer version, and which came without a license.

- **Nearby jobs:** `list_workspace` (files); `project` (plans and notes)
- **Needs first:** shot_publish
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{}`
- **Replies with:** shots
- **Limits:** Reads published shots only, not open work.

### kit_check

Look into a kit somebody sent, a folder or one .zip, before anything of it is used: what is in it, who made it and under which license, damaged or missing files, broken pictures, models in the wrong unit, costs, and parts this version does not know. Works offline and changes nothing; nothing in a kit is ever run. Without kit it lists the installed ones.

- **Nearby jobs:** `import_model` (a single model file); `asset_link` (a published studio asset)
- **Needs first:** a folder or .zip in the project
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{}`
- **Replies with:** installed
- **Check with:** `kit_use`
- **Limits:** Changes nothing. What it stops at is for the artist to decide, not for you.

### kit_use

Use a kit in this scene: its models, pictures, look, drawing and its world, which becomes an editable world of your own. All of it or, when something is wrong, nothing. The kit stays as it came, under kits/. A part that cannot be read gets the stand-in its maker chose, and the reply says so. Example: {"kit":"inbox/yard.zip","world":"My yard"}.

- **Nearby jobs:** `import_model` (a single model file); `asset_link` (keeps following the original)
- **Needs first:** kit_check
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"kit": "from-ann.zip", "world": "Ben yard"}`
- **Replies with:** accepted, already_installed, credits, folder, id, images, kit, next, notes, objects, sketch, skipped, version, world
- **Check with:** `world_state`, `render`
- **Limits:** The world and models are the artist's own copies. Look at license stops together with the artist before you accept them.

### kit_save

Pack models, pictures, a look, a drawing from above and an editable world into a kit another person can use offline: a folder under kits/ and the same as one .zip. Models go in as they look now, without rigs or modifiers. The reply lists what a kit cannot hold. Needs a license, and packs nothing that may not be passed on. A version is never written over.

- **Nearby jobs:** `asset_publish` (inside one studio, with rigs and all of Blender's data); `delivery_pack` (finished files for a client)
- **Needs first:** world_state
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** `{"author": "Ann", "brief": "A small yard.", "license": "CC BY 4.0", "name": "yard", "prompt": "Lead the way around the pond.", "sketch": "Board", "source": "made for this test", "title": "Yard with markers", "version": 1, "world": "Yard"}`
- **Replies with:** bytes, folder, id, kit, left_out, next, parts, version, zip
- **Check with:** `kit_check`
- **Limits:** No rigs, animation, modifiers, real maps or scans. Bake looks made by rules first.

## core

### guide

Know-how for artists' jobs: film, camera, light, characters, animation, effects, games, AI video. No topic lists every page; topic reads one. Read the page for a job before starting it. A tool's name gives its card: when to pick it, what it needs, an example, limits.

- **Nearby jobs:** `find_tools` (which tool); `describe` (Blender's own settings)
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{}`
- **Replies with:** pages
- **Limits:** A tool's name gives its card, a topic gives a page.

### find_tools

Find the right tool from a plain sentence, for example "make the flag wave in the wind". Searches every toolset, on or off, and returns each tool's arguments (* means required) and guide pages worth reading.

- **Nearby jobs:** `guide` (how to do a whole job)
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"task": "retime animation"}`
- **Replies with:** also, close_match, guides, tools
- **Limits:** One action per search, in everyday words.

## compact

### run_tool

Run any tool by name. Find the name and its arguments with find_tools first.

- **Needs first:** a tool's name from find_tools
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** `{"args": {}, "tool": "list_workspace"}`
- **Replies with:** files, workspace
- **Limits:** Only listed with serve --compact.

## core

### batch

Run up to 64 calls in order. No nested batches. Stops on connection failure and by default on any step error. Atomic mode attempts to restore the scene after a step fails.

- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"atomic": true, "steps": [{"args": {"name": "Crate.003", "said": "crate 3"}, "tool": "delete_object"}]}`
- **Replies with:** failed, steps
- **Limits:** atomic true puts everything back if one call fails.
- **Proven for:** Run many steps as one, all or nothing

### toolsets

List toolsets, or enable/disable them. Only enabled toolsets are listed. Enable one, or a single tool by its name, before using it.

- **Nearby jobs:** `find_tools` (search all, on or off)
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"disable": ["show_picture"], "enable": ["surface"]}`
- **Replies with:** note, on, turned_off, turned_on
- **Limits:** A fixed tool list can't be widened.

### project

The big picture, kept on disk across restarts: brief (title, logline, format, style), characters, locations, shots and assets with status, decisions and to-dos, plus recent steps and restore points. Call get at the start of work and after a break; keep it current with set, upsert and remove.

- **Nearby jobs:** `checkpoint` (the scene itself)
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** `{"action": "remove", "id": "S01", "kind": "shot"}`
- **Replies with:** format, logline, shots, title
- **Limits:** Notes only; it changes nothing in the scene.

### checkpoint

Go back. undo takes back the last change and says what it was; repeat for earlier ones; redo. undo with object puts one object back and keeps all later work. save a named restore point before a risky change, restore it later, list, delete. After a crash the scene comes back by itself.

- **Nearby jobs:** `save_blend` (a file to keep); `precise_tx` (only CAD parts)
- **Changes:** nothing in the scene
- **After a crash:** repeated
- **Example that ran:** `{"action": "save", "name": "moved"}`
- **Replies with:** result
- **Check with:** `list_objects`
- **Limits:** undo with object puts back only that object's last change (part narrows it to place, look, shape, settings or motion); what was changed again since stays and is named. undo is off while Blender is open in a window; saves take longer for big scenes.
- **Proven for:** Save a restore point and go back to it; Go back to an earlier state of the file
