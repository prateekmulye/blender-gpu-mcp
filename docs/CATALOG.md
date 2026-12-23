# Tool catalog

Written by `scripts/catalog.py` from the server itself. Do not edit by hand. Any agent can read one card with `guide {"topic": "TOOL"}`, and `blender-gpu-mcp catalog` prints all of them as JSON.

## What each mode lists

| Start it with | For | Tools | Size |
|---|---|---|---|
| `serve` | The default: everyday work, and `find_tools` for the rest | 29 | 24,334 bytes |
| `serve --compact` | For small models: find a tool, then `run_tool` | 6 | 4,491 bytes |
| `serve --tools a,b,c` | A fixed list that can never grow (4 tools in this example) | 4 | 2,628 bytes |
| `serve --toolsets all` | Everything at once | 258 | 388,028 bytes |
| default, then `toolsets` turns on `animation` | What a client sees after it asks for more | 40 | 38,765 bytes |

| Toolset | Tools of its own |
|---|---|
| [core](#core) | 29 |
| [grease_pencil](#grease_pencil) | 7 |
| [sculpt](#sculpt) | 7 |
| [brushes](#brushes) | 7 |
| [advanced](#advanced) | 6 |
| [animation](#animation) | 11 |
| [modeling](#modeling) | 7 |
| [uv](#uv) | 3 |
| [motion](#motion) | 14 |
| [crowds](#crowds) | 5 |
| [precision](#precision) | 5 |
| [render](#render) | 7 |
| [rigging](#rigging) | 9 |
| [vfx](#vfx) | 15 |
| [surface](#surface) | 7 |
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
| [interchange](#interchange) | 17 |
| [micro](#micro) | 16 |
| [studio](#studio) | 4 |
| [compact](#compact) | 1 |

The same lists come over stdio, HTTP and live mode, and after a restart; `tests/catalog.py` checks that.

## How the number of tools grew

| Build | Date | Tools | |
|---|---|---|---|
| 80999d7 | 2026-12-13 | 104 | main when the handoff was written. The handoff's 104 names are exactly these. |
| fe7e8f7 | 2026-12-23 | 248 | PR 93, all toolsets combined: 144 new tools. |
| c341b40 | 2026-12-23 | 256 | PR 103, both video features: vehicle_rig, vehicle_drive, traffic_new, garment_new, contact_marks, sound_keys, picture_scopes, vdb_import. |
| this one | | 258 | 2 more, for jobs that fresh agents looked for and could not find: `edit_keys` and `show_picture`. No tool was ever removed or renamed. |

## core

### blender_status

Blender version, platform, workspace folder and detected features (for example Gaussian splat import in Blender 5.3).

- **Rather use:** `gpu_info` for which graphics card renders; `list_objects` for what is in the scene
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded
- **Limits:** If this fails, nothing else will work: fix BLENDER_PATH.

### gpu_info

Select and report the Cycles render device. Can change the scene device and Cycles preferences even on auto. To inspect only, use describe from the advanced toolset with target scene/cycles and props ["device"].

- **Rather use:** `blender_status` for version and features
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Limits:** It also selects the device. To only look, use describe on scene/cycles.

### reset_scene

Start an empty scene (metric units, empty world).

- **Rather use:** `checkpoint` for go back to an earlier state; `delete_object` for remove one thing; `scene_use` for start another scene beside this one
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `list_objects`
- **Limits:** Removes everything. Save a checkpoint first.

### list_objects

List objects with transforms, materials and modifiers. Pass next_offset as offset for the next page when present.

- **Rather use:** `describe` for every setting of one thing; `scene_check` for what the camera sees; `mesh_info` for one mesh's geometry
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded
- **Limits:** Long scenes come in pages.

### add_primitive

Add a mesh primitive. Sizes are meters; +Z is up in Blender and becomes +Y in exported glTF.

- **Rather use:** `mesh_from_data` for exact own shape; `precise_model` for machined parts; `curve_new` for pipes and rails; `prop_new` for plants, rocks, lamps
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `scene_check`, `list_objects`
- **Limits:** The name must be free.
- **Proven for:** Add primitives: cube, spheres, cylinder, cone, plane, torus; Add a sphere made of quads; Move, rotate and scale by exact numbers; Stand one object on another; Line up objects along an axis; Scatter positions and turns at random and 159 more

### transform

Move, rotate or scale an object, or stand it on another. location is the object's middle unless its origin was moved. apply bakes rotation and scale into the mesh.

- **Rather use:** `set_props` for shape or data settings; `edit_keys` for motion that is already keyed; `keyframe` for a move over time
- **Needs first:** object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `list_objects`, `scene_check`
- **Limits:** location is where it ends up, not how far it goes, and is measured from the parent. A keyed object jumps back to its keys.
- **Proven for:** Move, rotate and scale by exact numbers; Stand one object on another; Parent objects and keep them in place; Apply rotation and scale; Cut any drawn outline into a surface; Cut, join and intersect solids and 3 more

### delete_object

Delete an object.

- **Rather use:** `set_props` for only hide it (hide_render); `edit_keys` for remove its motion
- **Needs first:** object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `list_objects`
- **Limits:** Save a checkpoint first; only a restore brings it back.
- **Proven for:** Save a restore point and go back to it; Go back to an earlier state of the file

### join_objects

Join mesh objects into one (fewer draw calls in game engines).

- **Rather use:** `set_props` for group them with a parent and keep them apart; `boolean` for one solid without inner walls
- **Needs first:** mesh objects
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `mesh_info`
- **Limits:** Parts can't be edited one by one afterwards. Keep them apart while the design may change.
- **Proven for:** Join and separate objects; Cut any drawn outline into a surface; Add base shapes to a sculpt

### shade

Flat, smooth or auto-smooth shading.

- **Rather use:** `modifier` for rounder shape, not only shading; `sculpt_prepare` for a denser mesh
- **Needs first:** mesh object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `render`
- **Limits:** Changes how light falls, not the shape.

### set_material

Give an object a Principled BSDF material. Base color, metallic, roughness, emission, alpha and transmission export to glTF; dispersion, thin wall, thin film, coat and sheen are used where this Blender has them. Paints only the named object, even if it shares its mesh. Naming a material that exists changes just what you give, for every object that uses it; the reply lists them in also_changed.

- **Rather use:** `surface_material` for rust, wood, layers, wear; `optic_material` for glass and liquids by real numbers; `show_picture` for a picture or screen; `node_graph` for own shader
- **Needs first:** object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `render`, `list_objects`
- **Limits:** A material name that exists changes everything that uses it; also_changed lists what.
- **Proven for:** Make metal, glass, skin, cloth and glowing materials; Cut and mute links and nodes; Group nodes and reuse the group; Give parts of one mesh different materials; Animate a material

### add_modifier

Add a bounded modifier (bevel, subdivision, solidify, array, mirror, decimate, weld, triangulate). apply bakes it.

- **Rather use:** `modifier` for any other modifier or setting; `mesh_edit` for only some edges or faces; `boolean` for cut with another object
- **Needs first:** mesh object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `mesh_info`, `describe`
- **Limits:** Stays editable unless apply is true.

### add_light

Add a sun, point, area or spot light.

- **Rather use:** `light_rig` for light a subject in one step; `world_sky` for daylight or HDRI; `set_world` for even background light
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `scene_check`, `render`
- **Limits:** Power is in watts, and a sun's is watts per square meter.
- **Proven for:** Shape light with nodes, colour temperature and light linking

### set_camera

Place the scene camera and aim it at a target.

- **Rather use:** `camera_lens` for zoom, blur, focus; `turntable` for orbit; `keyframe` for moving camera
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `scene_check`, `render`
- **Limits:** Aims once; it does not follow. For that use constraint TRACK_TO.
- **Proven for:** Add cameras and lights and aim them; Check stretching with a checker picture; Use a picture as a texture on a model; Paint in layers with opacity and blending; Fill a space with fog or smoke shading; Render a still with each engine and 14 more

### set_world

Set the background color and light strength.

- **Rather use:** `world_sky` for sky, sunset or HDRI; `fog` for haze in the air
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `render`
- **Limits:** One flat color.
- **Proven for:** Check stretching with a checker picture; Paint in layers with opacity and blending; Fill a space with fog or smoke shading

### import_model

Import a model from the workspace (.glb, .gltf, .obj, .fbx, .stl, .ply). .spz, or .ply with as_splat, uses Blender 5.3's Gaussian splat importer.

- **Rather use:** `usd_import` for USD; `alembic_import` for baked animation; `vdb_import` for smoke; `motion_import` for motion capture; `asset_link` for a published studio asset
- **Needs first:** file in the workspace
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `list_objects`, `mesh_info`
- **Limits:** Check the size: units differ between programs.

### render

Render the scene to a PNG in the workspace. Cycles uses the GPU when one is available (Metal on Apple Silicon). return_image shows the result to you. A failed render puts every setting back and keeps the earlier picture.

- **Rather use:** `render_animation` for movie; `render_passes` for depth and masks; `render_sprites` for game sprites; `scene_check` for check framing without a picture
- **Needs first:** camera, light
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** none recorded
- **Check with:** `picture_scopes`, `scene_check`
- **Limits:** Black picture: no light. Slow: fewer samples or the eevee engine.
- **Proven for:** Check stretching with a checker picture; Use a picture as a texture on a model; Paint in layers with opacity and blending; Fill a space with fog or smoke shading; Render a still with each engine; Render only part of the frame, or with a see-through background and 5 more

### scene_check

What a render would show, in words and numbers, for models that cannot see pictures: where each object lands in the frame, what hides it, what floats or cuts into something else, how bright the picture is, and warnings. Changes nothing.

- **Rather use:** `render` for see it; `world_report` for cost of a big world; `mesh_info` for one mesh
- **Needs first:** camera
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded
- **Limits:** Measures boxes and samples, so a thin gap can be missed.
- **Proven for:** Add cameras and lights and aim them; Skin a mesh to a skeleton

### render_sprites

Render mesh or Grease Pencil objects from 1, 4 or 8 directions into a transparent sprite atlas PNG, Phaser atlas JSON and a zibble asset manifest with a Bevy-ready grid. Only listed objects appear. The render stops if animated visibility exposes an excluded object. Sprites render without motion blur. The camera follows the group's center at one scale fitted to the largest sampled pose. Apply root motion in the game. Increase margin for extra space around the subject.

- **Rather use:** `render` for one picture; `export_model` for the 3D model itself
- **Needs first:** objects
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** none recorded
- **Limits:** Never overwrites unless told to.

### export_model

Export a GLB (or .gltf) for three.js, Bevy or Godot: +Y up, meters, modifiers applied, no Draco (none of the engines needs a decoder). Writes <name>.asset.json with SHA-256, stats read from the file (every drawn copy counts) and a budget check. collider adds a collider hint in glTF node extras.

- **Rather use:** `usd_export` for film tools; `alembic_export` for baked geometry; `precise_export` for CAD and 3D printing
- **Needs first:** objects
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** none recorded
- **Limits:** Procedural looks don't travel: run surface_bake first. Simulations: sim_to_keys first.

### keyframe

Key an object's location, rotation or scale at a frame. Exports as a glTF animation clip (three.js AnimationMixer, Bevy AnimationPlayer) and drives sprite frames.

- **Rather use:** `animate` for any other setting; `pose_keys` for bones; `edit_keys` for change keys that exist; `walk_path` for walking
- **Needs first:** object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `anim_info`
- **Limits:** Only location, rotation and scale.
- **Proven for:** Key any setting and choose how it moves; Reshape motion in the graph editor: ease, smooth, clean, flip; Turn a curve into keys on every frame and back; Retime and copy keys in the dope sheet; Loop, add noise and other curve modifiers; Layer and blend whole actions (NLA) and 6 more

### set_timeline

Set the frame range, frames per second, or the current frame. What you leave out stays.

- **Rather use:** `edit_keys` for make the motion itself longer; `scene_use` for another shot
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `anim_info`
- **Limits:** A longer range does not slow anything down.

### save_blend

Save a copy of the scene as a .blend in the workspace.

- **Rather use:** `checkpoint` for a place to go back to; `shot_publish` for a version that can't be overwritten
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** none recorded
- **Check with:** `list_workspace`
- **Limits:** Saves a copy; the session goes on in its own file.
- **Proven for:** Publish an asset and reuse it by version

### list_workspace

List files in the workspace folder (or a subfolder).

- **Rather use:** `list_objects` for what is in the scene
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded

## grease_pencil

### gp_new

Create a Grease Pencil drawing object with one layer and a line material. plane front draws on X/Z (seen by the default sprite camera), top on X/Y. Layers are unlit (flat 2D colors) unless lit is true.

- **Rather use:** `text_new` for lettering; `curve_new` for 3D lines; `paint_canvas` for painting on a surface
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `gp_info`
- **Proven for:** Draw outlines on a render (Freestyle and Line Art); Draw lines, boxes, circles, arcs and many-sided shapes; Colour and fill drawings; Work in layers: order, opacity, blend, tint, hide, lights; Animate frame by frame: copy, move, delete, clear; Edit drawn points: move, rotate, scale, shear, round off, width and 19 more

### gp_material

Add or update a Grease Pencil material on a drawing: line color, and a fill color for closed shapes.

- **Rather use:** `set_material` for 3D objects
- **Needs first:** gp_new
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `gp_info`
- **Proven for:** Colour and fill drawings; Grab part of a line and pull it; Push lines along the stroke; Pinch lines together; Twist lines around a point; Shake lines at random and 6 more

### gp_layer

Add or change a layer: opacity, blend mode, visibility, lighting, tint, offset and stacking order.

- **Rather use:** `view_layers` for layers of a render; `paint_canvas` for paint layers
- **Needs first:** gp_new
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `gp_info`
- **Proven for:** Work in layers: order, opacity, blend, tint, hide, lights

### gp_draw

Draw up to 256 strokes in one call on a layer at a frame: polylines, rectangles, ellipses, polygons and arcs, with width, taper, opacity, material and fill. Draw on several frames for frame-by-frame animation.

- **Rather use:** `brush_stroke` for draw with a brush's texture and pressure
- **Needs first:** gp_new
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `gp_info`, `render`
- **Limits:** At most 256 strokes a call.
- **Proven for:** Draw lines, boxes, circles, arcs and many-sided shapes; Colour and fill drawings; Work in layers: order, opacity, blend, tint, hide, lights; Animate frame by frame: copy, move, delete, clear; Edit drawn points: move, rotate, scale, shear, round off, width; Smooth, simplify, split, join and reorder strokes and 18 more

### gp_frames

Copy, move, delete or clear a keyframe of a layer (copy a pose, then redraw part of it, for animation).

- **Rather use:** `edit_keys` for motion of 3D objects; `gp_draw` for a new drawing
- **Needs first:** gp_new
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `gp_info`
- **Proven for:** Animate frame by frame: copy, move, delete, clear

### gp_modifier

Add a stroke modifier: thickness, smooth, noise (hand-drawn wobble), build (draw-on animation), outline, dash, simplify, subdivide, tint, offset, array, mirror, or line_art (ink outlines of a 3D object or the whole scene).

- **Rather use:** `modifier` for 3D meshes
- **Needs first:** gp_new
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `gp_info`, `render`
- **Proven for:** Draw outlines on a render (Freestyle and Line Art); Add effects: build, noise, outline, dash, thickness, mirror, array, line art

### gp_info

Layers, keyframes, stroke and point counts, materials and modifiers of a drawing.

- **Rather use:** `anim_info` for 3D motion; `describe` for any setting
- **Needs first:** gp_new
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded
- **Proven for:** Draw outlines on a render (Freestyle and Line Art); Draw lines, boxes, circles, arcs and many-sided shapes; Work in layers: order, opacity, blend, tint, hide, lights; Animate frame by frame: copy, move, delete, clear; Fill in the drawings between two key drawings

## sculpt

### sculpt_prepare

Make a mesh dense enough to sculpt: voxel remesh (even, watertight), subdivide, or quadriflow (clean quads). Capped at 2 million vertices.

- **Rather use:** `modifier` for smoother without rebuilding the mesh; `sculpt_lowpoly` for fewer triangles
- **Needs first:** mesh object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `mesh_info`
- **Limits:** Rebuilds the mesh, so UV maps and shape keys go.
- **Proven for:** Remesh and retopologize to clean quads; Sculpt with the draw brush; Sculpt with the clay brush; Sculpt with the inflate brush; Sculpt with the smooth brush; Sculpt with the flatten brush and 13 more

### sculpt_stroke

Sculpt with up to 64 brush strokes in one call (draw, clay, inflate, smooth, flatten, pinch, crease, grab), with optional x/y/z symmetry. Works headless and live, the same way.

- **Rather use:** `brush_stroke` for any of Blender's own brushes; `mesh_edit` for exact edits; `sculpt_detail` for even texture all over
- **Needs first:** a dense mesh (sculpt_prepare)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `mesh_info`, `render`
- **Limits:** Nothing happens on a coarse mesh.
- **Proven for:** Sculpt with the draw brush; Sculpt with the clay brush; Sculpt with the inflate brush; Sculpt with the smooth brush; Sculpt with the flatten brush; Sculpt with the pinch brush and 4 more

### sculpt_probe

Find the nearest base-surface vertex within a world-space distance. Nearby sheets can compete, so verify the returned anchor. Ties go to the lowest index. Returns seed_world_nm (divide each coordinate by 1 billion for meters).

- **Rather use:** `mesh_info` for whole-mesh numbers
- **Needs first:** mesh object
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded

### sculpt_micro_edit

Offset a connected patch of the base mesh on CPU. Smooth falloff uses shortest paths along face edges inside the world-space radius. Requires a local single-user mesh in Object Mode with no modifiers or shape keys. Probe again after geometry or transform changes. Reports unique stored coordinate changes and their maximum world displacement in nanometers, predicted for a dry run.

- **Rather use:** `sculpt_stroke` for visible strokes; `mesh_edit` for exact faces
- **Needs first:** sculpt_probe
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `sculpt_probe`
- **Limits:** Refused if the mesh is shared or has modifiers or shape keys. Try dry_run first.

### sculpt_detail

Add procedural surface detail (clouds, voronoi, noise, marble, stucci, wood, distorted noise) as a displacement, applied by default.

- **Rather use:** `surface_material` for relief without more geometry; `sculpt_stroke` for detail in one place
- **Needs first:** a dense mesh (sculpt_prepare)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `render`
- **Proven for:** Add procedural skin, rock or fabric detail

### sculpt_lowpoly

Make a game-ready low-poly copy of a sculpt at a triangle budget (modifiers baked in, source kept). Pair with bake_normals.

- **Rather use:** `lod_make` for several distances at once; `add_modifier` for decimate that stays editable
- **Needs first:** mesh object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `mesh_info`
- **Limits:** Follow with bake_normals to keep the detail.
- **Proven for:** Make low-poly versions at a triangle budget; Bake sculpted detail into a normal map

### bake_normals

Bake the high-poly sculpt's detail into a tangent-space normal map PNG for the low-poly mesh (Cycles, GPU when available), unwrapping it if it has no UVs, and wire the map into its material so export_model carries it.

- **Rather use:** `surface_bake` for colors, roughness and more
- **Needs first:** high and low mesh in one place
- **Changes:** the scene, and writes files
- **After a crash:** saved at once
- **Example that ran:** none recorded
- **Check with:** `render`
- **Proven for:** Bake sculpted detail into a normal map; Bake a material's look into a picture on the model

## brushes

### brush_stroke

Stroke any of Blender's own brushes along world points: sculpt (clay strips, pose, cloth, snake hook, mask, face sets...), paint pictures, vertex colours and weights, comb, cut and grow hair, and draw, erase, sculpt and tint Grease Pencil. The path snaps to the surface. Says how much changed. Repeats agree closely, except cloth, snake hook and density brushes, which vary a little. brush_info lists the brushes.

- **Rather use:** `sculpt_stroke` for simple strokes with symmetry; `gp_draw` for clean lines; `surface_material` for paint by rule
- **Needs first:** object; a canvas for painting (paint_canvas)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `brush_info`, `render`
- **Limits:** Says how much changed: 0 means the path missed.
- **Proven for:** Build up clay in strips; Push clay like a thumb; Swell a rounded ridge; Raise an even layer; Cut a sharp groove; Scrape two flat sides with an edge between and 39 more

### brush_shape

Draw a box, lasso, polygon or line over an object, as seen from view, and act on all it covers, straight through: mask, hide, face_set, trim (cut away), add or join (fill in a solid), flatten to a line, weight_gradient, or on Grease Pencil erase, trim_lines, carve_lines and texture_gradient.

- **Rather use:** `mesh_edit` for pick by rule; `boolean` for cut with a solid
- **Needs first:** object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `mesh_info`
- **Limits:** Acts straight through, also on the far side.
- **Proven for:** Mask, group, hide and cut away with a box; Mask, group, hide and cut away with a lasso; Mask, group, hide and cut away with a polygon; Mask, group, hide and cut away with a line; Flatten everything beyond a line; Paint, smear and fade bone weights with a brush and 3 more

### sculpt_filter

Change the vertex colours of the whole unmasked mesh at once (fill, hue, saturation, contrast, smooth...), or mask everything of one colour.

- **Rather use:** `surface_material` for color by rule; `brush_stroke` for by hand
- **Needs first:** mesh with vertex colors
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `render`
- **Proven for:** Change the colours of the whole sculpt, and mask one colour

### paint_canvas

Make a picture to paint on. new: a picture wired into the object's material (and a UV map if it has none). layer: a see-through layer over it with opacity and blend. picture: a loose picture, for stencils and brush textures. save: write it to PNG or EXR, one file per UDIM tile.

- **Rather use:** `surface_material` for no painting needed; `show_picture` for a finished picture
- **Needs first:** mesh with a UV map
- **Changes:** the scene, and writes files
- **After a crash:** saved at once
- **Example that ran:** none recorded
- **Check with:** `brush_info`
- **Limits:** Paint lives in the .blend until save.
- **Proven for:** Paint, fill and erase on the model; Soften, smear and clone paint on the model; Paint through a stencil, and paint the stencil itself; Paint in layers with opacity and blending; Paint with a texture and a shaped brush; Paint one stroke across several UDIM tiles

### udim_layout

Spread meshes' UV islands over several UDIM tiles and pack each tile, for more texture detail than one picture holds. Shares by surface area, material or object.

- **Rather use:** `uv_unwrap` for one tile is enough
- **Needs first:** meshes with UV maps
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `uv_info`
- **Limits:** Engines often don't read several tiles.
- **Proven for:** Spread islands over several tiles (UDIM); Paint one stroke across several UDIM tiles

### uv_brush

Push UVs around by hand along [u, v] points: grab, pinch, relax (even out inside an island) or rip (tear along the path).

- **Rather use:** `uv_unwrap` for unwrap again
- **Needs first:** UV map
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `uv_info`
- **Proven for:** Tear UV islands apart; Push, pinch and relax UVs with a brush

### brush_info

List Blender's brushes by mode, or one brush's settings with their ranges and choices.

- **Rather use:** `describe` for other settings
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded

## advanced

### describe

Inspect anything in Blender: a target's settings and values; with props or detail, their types, ranges and enum options. A list with props (meshes/Cube/vertices, co) gives that setting of every item. Or list types (modifier, constraint, strip_modifier, shader_node, geometry_node, compositor_node, texture_node, function_node, socket, roots, operators, operators:<category>), a node type's sockets (node), or an operator's settings (op).

- **Rather use:** `list_objects` for overview; `anim_info` for motion; `mesh_info` for geometry
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded
- **Limits:** Names the settings and ranges set_props takes.

### set_props

Set any of Blender's settings on an addressed target, all or nothing, checked against Blender's types, ranges and enum names. File paths and driver expressions cannot be set.

- **Rather use:** `set_material` for materials; `transform` for placing; `animate` for over time
- **Needs first:** target address from describe
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `describe`
- **Limits:** All or nothing. File paths and scripts are refused.
- **Proven for:** Move an object's origin; Sort objects into collections and hide a collection; Place many copies of a collection as instances; Hide objects from the view or the render; Lock an object against moving; Rename objects and data and 47 more

### modifier

Add any of Blender's modifiers (BEVEL, BOOLEAN, NODES, SKIN, REMESH, SHRINKWRAP, CLOTH, FLUID, OCEAN, ...) with settings; NODES takes a node_group ref and named inputs. Removed again if anything fails. apply bakes it.

- **Rather use:** `add_modifier` for the eight common ones; `cloth` for fabric with presets; `boolean` for cut at once
- **Needs first:** object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `describe`, `mesh_info`
- **Limits:** Order matters: new ones go last.
- **Proven for:** Add a sphere made of quads; Build a surface point by point (retopology); Stack modifiers without changing the mesh; Wrap a clean mesh over a dense one; Set creases, bevel weights, sharp edges and custom normals; Bend a shape with a lattice cage and 7 more

### constraint

Add any object or bone constraint (COPY_LOCATION, TRACK_TO, CHILD_OF, IK, DAMPED_TRACK, LIMIT_ROTATION, FOLLOW_PATH, ...) with settings, e.g. target {"ref":"objects/Empty"}.

- **Rather use:** `driver` for any setting that follows another; `set_props` for a plain parent
- **Needs first:** object and target
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `describe`, `scene_check`
- **Proven for:** Reach with IK and other constraints; Follow a path, look at a target, stick to a surface; Bake constraints and physics into plain keys

### node_graph

Build or edit a node graph in one call: material, world, light, node group (geometry, shader, compositor, texture) or the scene compositor. Adds nodes with settings and input values, links sockets, adds group sockets. Built on a copy and swapped in only if every step works. Nodes that run scripts or touch files are refused.

- **Rather use:** `surface_material` for ready materials; `compositor` for ready picture effects; `set_material` for plain color
- **Needs first:** node names from describe
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `describe`, `render`
- **Limits:** Built on a copy, so a failed graph changes nothing.
- **Proven for:** Build a node material from scratch; Cut and mute links and nodes; Displace and bump surfaces; Fill a space with fog or smoke shading; Build a compositing graph node by node; Group compositing nodes and reuse them and 5 more

### run_op

Run one of Blender's operators (mesh, object, uv, curve, armature, pose, anim, sculpt, paint, particle, rigidbody, ptcache, sequencer, clip, mask, node, transform, ...), e.g. mesh.bevel, mesh.extrude_region_move, uv.smart_project. objects are selected (first is active); mode enters EDIT/SCULPT/POSE/... for the call and returns to object mode. Meshes are restored if it fails. Operators of the graph, dope sheet, NLA, UV, video, clip, mask and node editors work too, with nothing on screen. File, script, preference and window operators are refused.

- **Needs first:** object, mode
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `describe`, `mesh_info`
- **Limits:** Reports what the operator said, not that it did what you meant. Check it, and prefer a tool of its own when find_tools names one.
- **Proven for:** Line up objects along an axis; Scatter positions and turns at random; Mirror an object; Duplicate, linked or independent; Parent objects and keep them in place; Move an object's origin and 88 more

## animation

### armature_new

Build an armature (skeleton) from a bone list in one call: heads, tails, parents, roll, deform flags.

- **Rather use:** `biped_new` for a finished person; `rigify_rig` for a full rig; `creature_new` for an animal
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `anim_info`
- **Proven for:** Set breakdowns, push and relax a pose in between keys; Pose bones: move, rotate, scale; Build a skeleton: add, extrude, roll and mirror bones; Move, rotate, scale and shear bones at rest; Set bone thickness and envelopes; Skin a mesh to a skeleton and 3 more

### rig_bind

Skin meshes to an armature with automatic (heat) weights, envelope weights or empty groups. Reports weighted vertices per bone and any vertices left unweighted. Undone if binding fails.

- **Rather use:** `garment_new` for clothes; `constraint` for stiff parts on a bone
- **Needs first:** armature and mesh in one place
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `anim_info`, `render`
- **Limits:** Unweighted vertices stay behind when it moves: check the count.
- **Proven for:** Skin a mesh to a skeleton

### pose_keys

Pose bones and key them on an editable armature: up to 512 poses per call, each a frame plus bone rotations/locations/scales. For a linked active action, opt into a shot-local copy with copy_linked_action. Optional interpolation, easing and looping.

- **Rather use:** `control_keys` for a rig with controls; `keyframe` for whole objects; `pose_library` for a saved pose
- **Needs first:** armature
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `anim_info`, `render`
- **Limits:** A linked action needs copy_linked_action.
- **Proven for:** Set breakdowns, push and relax a pose in between keys; Pose bones: move, rotate, scale; Skin a mesh to a skeleton

### animate

Keyframe any animatable setting (object location, light energy, material inputs, shape key values, camera focal length, modifier settings...): [[frame, value], ...] on an addressed target, values checked like set_props.

- **Rather use:** `keyframe` for place, turn, size; `edit_keys` for retime what exists; `driver` for follow something; `sound_keys` for follow a sound
- **Needs first:** target address from describe
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `anim_info`
- **Limits:** Adds or replaces keys at the frames given and leaves others.
- **Proven for:** Animate a material; Key any setting and choose how it moves; Make face shapes and drive them with keys; Give each copy of a node effect its own settings, and animate them; Keep your own data on objects (custom properties)

### edit_keys

Retime motion that exists: move, stretch, copy or delete keys. Works on every key of the named objects, or only some bones, one setting or a span of frames. Never lands on other keys unless you say replace, and changes only what you name even if objects share the motion.

- **Rather use:** `animate` for new values; `clip_edit` for a character's clip; `nla_strip` for repeat a whole action; `strip_edit` for speed of a video strip
- **Needs first:** keys (anim_info)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `anim_info`
- **Limits:** Motion that plays from strips is timed with nla_strip. Repeating a move moves it again.

### sound_keys

Make any setting move with a sound: loudness, or the beats, of the whole recording or one band (bass, voice, treble, or [low, high] Hz) becomes keys on a light, a size, a shape key, a material value. Also finds the beats and tempo and can put a marker on every beat.

- **Rather use:** `lip_sync` for speech on a face; `strip_add` for only hear it
- **Needs first:** sound file
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `anim_info`
- **Proven for:** Move keys with sound

### shape_key

Make a shape key (morph target) by moving, or scaling about their centre, the vertices inside a world-space box or vertex group, with a soft falloff. Animate it with animate on the address it returns.

- **Rather use:** `face_setup` for a whole face; `sculpt_stroke` for change the shape for good
- **Needs first:** mesh object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `anim_info`
- **Proven for:** Make face shapes and drive them with keys

### nla_strip

Place an action as an NLA strip (repeat, scale, blend, extrapolation) to layer and sequence clips; each action exports as its own glTF animation.

- **Rather use:** `edit_keys` for change the keys themselves; `clip_use` for clips on a character
- **Needs first:** an action (anim_info)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `anim_info`
- **Proven for:** Layer and blend whole actions (NLA)

### bake_anim

Bake constraints, IK, drivers and NLA into plain keyframes (what game engines can play), for an armature's pose or an object's transform.

- **Rather use:** `sim_to_keys` for simulations; `rig_transfer` for a control rig to a clip
- **Needs first:** motion from constraints or drivers
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `anim_info`
- **Proven for:** Reach with IK and other constraints; Bake constraints and physics into plain keys; Drive one setting with others (drivers), with no formula

### turntable

Orbit the camera around an object: parents it to a pivot keyed 0 to 360 degrees, linear and seamlessly looping, and sets the scene frame range.

- **Rather use:** `micro_zoom` for zoom in; `keyframe` for any camera move
- **Needs first:** object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `scene_check`
- **Limits:** Changes the frame range.
- **Proven for:** Turntable of a model

### anim_info

Actions and frame ranges; for an object, its action, channel count, NLA tracks, bones, shape keys and constraints.

- **Rather use:** `motion_info` for walking clips and foot slide; `gp_info` for drawings; `gyroscope` for speed and force
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded
- **Proven for:** Key any setting and choose how it moves; Turn a curve into keys on every frame and back

## modeling

### mesh_edit

Edit a mesh like a modeler, up to 64 steps in one call: select by rule (facing a direction, inside a box, sharp edges, boundary, material...), then extrude, inset, bevel, loop cut, spin, bisect, bridge, merge, dissolve, delete, fill, solidify, transform and more. Each step reports vertex/face counts; the mesh is restored if any step fails.

- **Rather use:** `precise_model` for exact parts from a script; `sculpt_stroke` for soft shapes; `add_modifier` for stays editable
- **Needs first:** mesh object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `mesh_info`
- **Limits:** One failed step undoes the whole call.
- **Proven for:** Pick things to work on by rule or name instead of pointing; Move, rotate and scale faces, edges and points; Extrude faces along their normals, together or one by one; Extrude and clean up the walls in between (manifold); Inset faces; Bevel edges and points and 12 more

### mesh_from_data

Make a validated mesh from vertex positions and face index lists. The complete UTF-8 bridge request (compact JSON with id, op, args and newline) must fit 1 MiB. The vertex count depends on coordinate precision, faces and edges.

- **Rather use:** `add_primitive` for simple shapes; `curve_new` for tubes; `text_new` for letters
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `mesh_info`
- **Limits:** About 1 MiB a call.
- **Proven for:** Spin a profile into a turned shape; Build a surface point by point (retopology); Find and fix bad geometry; Build a mesh from numbers

### curve_new

A 3D curve through points (bezier with auto handles, poly or nurbs), optionally a tube (bevel_depth) or ribbon (extrude): pipes, cables, rails, paths for follow-path.

- **Rather use:** `precise_model` for exact sweeps; `road_new` for roads
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `render`
- **Proven for:** Draw and extend curves; Move, rotate, scale and shear curve points; Set curve thickness and twist; Follow a path, look at a target, stick to a surface

### text_new

3D text with Blender's built-in font: size, extrude depth, bevel, alignment. Convert to a mesh for export.

- **Rather use:** `strip_add` for text over a video; `gp_draw` for hand-drawn letters
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `render`
- **Limits:** One built-in font. Convert before exporting.
- **Proven for:** Write and shape 3D text

### convert

Convert a curve, text or metaball into a mesh (or a mesh/text into a curve).

- **Rather use:** `modifier` for keep it editable
- **Needs first:** object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `mesh_info`
- **Limits:** The curve or text can't be edited as such afterwards.
- **Proven for:** Model with metaballs that melt together; Write and shape 3D text; Build a node tree and put it on an object; Scatter copies over a surface; Bake a node effect into plain geometry

### boolean

Cut, join or intersect with another mesh (exact solver by default), applied, with the cutter hidden. Cleans slivers and reports watertight plus any warnings.

- **Rather use:** `precise_model` for many exact cuts; `modifier` for a cut that stays editable; `fracture` for break apart
- **Needs first:** two closed meshes
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `mesh_info`
- **Limits:** An open mesh gives a bad cut: check watertight first.
- **Proven for:** Cut, join and intersect solids

### mesh_info

Mesh health: counts, triangles, n-gons, non-manifold and boundary edges, loose vertices, zero-area faces, watertight, outward normals, seams, sharp edges, UV maps, materials, bounds.

- **Rather use:** `precise_inspect` for CAD parts; `uv_info` for UV maps; `scene_check` for how it sits in the scene
- **Needs first:** mesh object
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded
- **Proven for:** Add primitives: cube, spheres, cylinder, cone, plane, torus; Add a sphere made of quads; Move, rotate and scale by exact numbers; Stand one object on another; Parent objects and keep them in place; Move an object's origin and 51 more

## uv

### uv_unwrap

Unwrap meshes: smart project, angle based, conformal, minimum stretch, cube, cylinder, sphere or lightmap; optional seams from sharp edges, packing with margin, a shared texel density. Reports per-mesh islands, coverage (summed triangle area estimate), overlap (null when unchecked), out-of-bounds share and texel density. Restored if it fails.

- **Rather use:** `udim_layout` for several tiles; `surface_material` for needs no UV map
- **Needs first:** mesh object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `uv_info`, `uv_checker`
- **Limits:** Replaces the active UV map, so pictures on it shift.
- **Proven for:** Unwrap along seams; Unwrap automatically and pack; Project from a cube, cylinder, sphere or lightmap; Move, rotate and scale UVs; Relax stretched UVs; Pin, align, straighten and weld UVs and 11 more

### uv_info

UV numbers for a mesh: islands, coverage (summed triangle area estimate, counts overlaps and tiling), overlapping (positive-area intersections, null with overlap_reason if work limit exceeded), out-of-bounds share, texel density at a texture size.

- **Rather use:** `uv_checker` for see it; `mesh_info` for geometry
- **Needs first:** mesh with a UV map
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded
- **Proven for:** Unwrap along seams; Unwrap automatically and pack; Make every island the same texel density

### uv_checker

Show a colour-grid checker on meshes to judge stretching in renders; on false puts their materials back.

- **Rather use:** `uv_info` for numbers
- **Needs first:** mesh with a UV map
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `render`
- **Limits:** Turn it off again before a final render.
- **Proven for:** Check stretching with a checker picture; Use a picture as a texture on a model; Place, move and lock markers by hand

## motion

### biped_new

Make a ready-to-animate character: a named skeleton, a simple skinned body with fingers, and a head with working jaw, lips, eyes, eyelids and brows. Stands at location, faces -Y. Use it as a stand-in or a retarget target.

- **Rather use:** `creature_new` for animals; `armature_new` for only bones; `import_model` for your own character
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `motion_info`, `render`
- **Limits:** A stand-in, not a finished hero character.
- **Proven for:** Build a full control rig in one step; Edit a recorded or made clip by hand on the controls

### rig_map

Show which bones a rig uses for each body part (guessed from Mixamo, Rigify, Unreal, VRM, 3ds Max, CMU and SMPL style names and the hierarchy), and correct it with map. Saved on the rig.

- **Rather use:** `rig_info` for a control rig
- **Needs first:** armature
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `motion_info`
- **Limits:** Correct a wrong guess with map.

### motion_import

Import motion capture from a .bvh or .fbx file as a clip at the scene's frame rate. Works out the units from the skeleton's height and finds the footsteps. onto puts the motion straight onto your own rig and removes the imported skeleton.

- **Rather use:** `gait_cycle` for make a walk; `clip_retarget` for move a clip to another rig
- **Needs first:** .bvh or .fbx file
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `motion_info`
- **Proven for:** Bring motion capture onto a character; Bring in the motion of filmed people from a capture file (BVH or FBX)

### clip_retarget

Move a clip from one humanoid rig to another with different bone names, rest pose, proportions, scale or facing. Limbs keep their direction, travel scales with leg length and planted feet stay locked. Reports arm direction error and foot slide.

- **Rather use:** `clip_use` for same skeleton; `rig_transfer` for onto controls
- **Needs first:** two mapped rigs (rig_map)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `motion_info`
- **Limits:** Look at arm error and foot slide in the reply.

### gait_cycle

Generate a seamless walk, run, sneak, march, tired walk or idle on any mapped biped. Joints follow measurements of real people at that speed and size, the weight balances over the feet, chest and arms counter the legs, and planted feet do not slide. Play it with clip_use. For a walk that starts, turns and stops use walk_path.

- **Rather use:** `walk_path` for turns, starts, stops; `motion_import` for real capture; `clip_use` for a clip that exists
- **Needs first:** mapped rig (rig_map)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `motion_info`
- **Limits:** Makes a clip; clip_use plays it.
- **Proven for:** Edit a recorded or made clip by hand on the controls; Walk and run cycles with planted feet

### walk_path

Walk or run a route from where the character stands: weight shifts first, then steps, speeds up, leans through turns with the head leading, slows and stops with feet together. Makes one clip that carries its own travel; play it with clip_use at the same place.

- **Rather use:** `gait_cycle` for walk straight on a loop; `crowd_new` for many people
- **Needs first:** mapped rig (rig_map)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `motion_info`
- **Limits:** Makes a clip; play it with clip_use at the same place.
- **Proven for:** Walk a character along a path without sliding feet

### look_at

Make a character look at things: eyes jump first, the head and neck follow, then the eyes hold with tiny shifts, blinks and small face movement. Goes on top of the body's clips, so place those first; call again to replace it.

- **Rather use:** `constraint` for a machine that points; `control_keys` for by hand
- **Needs first:** mapped rig; body motion first
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `gyroscope`, `render`
- **Proven for:** Make a character look at something with eyes, head and body

### foot_lock

Remove foot sliding from a clip: finds when each foot is planted (or takes contacts), pins it with leg IK and lowers the hips if a leg would overstretch. Writes a new clip and reports slide before and after in cm.

- **Rather use:** `walk_path` for walks without sliding from the start
- **Needs first:** a clip
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `motion_info`

### clip_edit

Make a new clip from another: trim, change speed, mirror left and right, close it into a loop (auto finds the best cycle), or take out forward travel (in_place) so it can repeat.

- **Rather use:** `edit_keys` for one object or a few keys; `nla_strip` for repeat only
- **Needs first:** a clip (motion_info)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `motion_info`
- **Limits:** Makes a new clip and keeps the old.

### clip_use

Play a clip on a rig: start frame, repeats or an end frame, speed, fade from the clip before, and a phase offset so a group does not step in unison. In-place walks also move the rig forward at the matching speed. Call again to continue with the next clip.

- **Rather use:** `nla_strip` for non-character actions
- **Needs first:** a clip and a rig
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `motion_info`

### motion_info

List clips with length, speed and loop flags; for one clip, its footsteps and source, and with armature, whether it fits that rig plus measured foot slide, floor contact and loop seam.

- **Rather use:** `anim_info` for any other motion
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded

### face_setup

Give a face the controls that face_keys and lip_sync use. Finds existing shape keys (ARKit, VRM, Oculus names), takes a map for other names, or makes 11 to 16 new ones from landmarks in world space. Lips part only where the mesh has a mouth opening.

- **Rather use:** `shape_key` for one shape
- **Needs first:** face mesh
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `face_keys`
- **Limits:** Lips open only if the mesh has a mouth opening.

### face_keys

Key facial expressions over time (happy, sad, angry, surprised, afraid, disgusted, thinking, neutral, or single controls 0 to 1), and add natural random blinks.

- **Rather use:** `lip_sync` for speech; `look_at` for eyes on a target
- **Needs first:** face_setup
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `render`
- **Proven for:** Lip sync and facial expressions

### lip_sync

Move the mouth to a voice recording (WAV, FLAC, OGG, MP3), analysed locally: loudness and vowel shape drive jaw and lips. It hears sounds, not words; for exact timing pass cues. Drives face controls, a jaw bone, or both, and adds the sound to the sequencer.

- **Rather use:** `face_keys` for moods; `sound_keys` for other things that follow sound
- **Needs first:** face_setup or jaw bone; sound file
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `render`
- **Limits:** Hears sounds, not words: give cues for exact timing.
- **Proven for:** Lip sync and facial expressions

## crowds

### creature_new

Make a ready animal for herds and flocks: a rig, a simple skinned body and looping clips. quadruped gets <name>Graze, Walk, Trot and Gallop with hooves that hold the ground; bird gets Flap and Glide; fish gets Swim. Faces -Y. A stand-in: use your own rigged model and clips for close-ups.

- **Rather use:** `biped_new` for people; `rigify_rig` for rig your own animal
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `motion_info`
- **Limits:** A stand-in for groups, not for close-ups.

### crowd_cast

Prepare who can appear in a crowd: bakes looping clips of 1 to 16 rigged characters (or still meshes) into light pose copies, plus steps between gaits, and lets materials vary in color per agent. A mapped biped without clips gets idle, walks and runs made for it. The originals stay as they are. Then call crowd_new.

- **Rather use:** `crowd_new` for a cast exists already
- **Needs first:** characters with clips
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `crowd_info`
- **Proven for:** Animate crowds, herds and flocks

### crowd_new

Fill the scene with up to 5000 agents of a cast. walk: people follow routes and step around each other and obstacles. herd: animals move together over the ground. flock: birds or fish in 3D. They run from threats, change clip with speed, and never share a phase. The whole path is worked out now, so any frame renders alone. Reports the closest gap and foot slide.

- **Rather use:** `scatter` for things that stand still; `micro_swarm` for tiny copies; `traffic_new` for cars
- **Needs first:** crowd_cast
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `crowd_info`
- **Proven for:** Animate crowds, herds and flocks

### crowd_info

List crowds and casts; for one crowd, its measured speed, closest gap, frames with contact, share of each clip and foot slide in cm. near finds agent numbers for crowd_promote.

- **Rather use:** `world_report` for cost of the scene
- **Needs first:** crowd
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded

### crowd_promote

Turn chosen agents into full rigged characters for close-ups, posing or GLB export. Each keeps its path, timing, size and colors, its planted feet are pinned to the ground, and its copy in the crowd is hidden.

- **Rather use:** `biped_new` for a new character
- **Needs first:** crowd
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `crowd_info`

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

- **Rather use:** `mesh_edit` for change a mesh in the scene; `add_primitive` for rough shapes
- **Changes:** the scene
- **After a crash:** saved at once
- **Example that ran:** none recorded
- **Check with:** `precise_inspect`
- **Limits:** Its own language: precise_inspect explains topics.
- **Proven for:** Hard-surface CAD parts with exact edges

### precise_inspect

Precision scene facts: all parts (bbox, volume, watertight), one part's features (holes, bosses, planes), a full lint (contacts, overlaps, floating parts, defects), or a language topic.

- **Rather use:** `mesh_info` for Blender meshes
- **Needs first:** precise_model
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded
- **Proven for:** Hard-surface CAD parts with exact edges

### precise_tx

Precision scene history: checkpoint (named), rollback (to a tag or the latest), undo the last script, or reset to empty.

- **Rather use:** `checkpoint` for the whole scene
- **Needs first:** precise_model
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded
- **Check with:** `precise_inspect`
- **Limits:** Only CAD parts, not the rest of the scene.

### precise_export

Write precision parts to a file in the workspace: .glb .obj .stl .3mf .step .svg (engineering drawing) or .png (preview, returned inline).

- **Rather use:** `export_model` for game engines
- **Needs first:** precise_model
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded
- **Check with:** `precise_inspect`

### precise_place

Put precision parts into the Blender scene as meshes (n-gons kept), replacing objects with the same name but keeping their materials. Reports watertightness as Blender sees it.

- **Rather use:** `precise_model` for place true does it in one call
- **Needs first:** precise_model
- **Changes:** the scene
- **After a crash:** saved at once
- **Example that ran:** none recorded
- **Check with:** `mesh_info`
- **Limits:** Replaces objects with the same names.
- **Proven for:** Hard-surface CAD parts with exact edges

## render

### render_animation

Render the timeline to a video (.mp4/.mkv H.264, .webm VP9, .mov ProRes) or to an image sequence (frames = path prefix, format png/jpeg/exr/webp). Video requires step=1. Larger steps sample image sequences only. For sequences, written counts images saved by this call, including separate views, and files lists the first 20 paths. Start, end, step and nominal integer fps override the scene for this render only. Video reports fps and the scene divisor fps_base. The configured rate is fps / fps_base. Engine also applies to the shot scenes of an animatic. GPU when available.

- **Rather use:** `render` for one frame; `edit_export` for hand the edit to another program; `layers_render` for layers for compositing
- **Needs first:** camera, light, motion
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** none recorded
- **Check with:** `picture_scopes`
- **Limits:** Try a few frames first.
- **Proven for:** Render an animation to pictures and to video; Lay movies, pictures, sound, titles and colour on a timeline; Export the edit as a film with sound; Move a cut to and from other editing programs as OpenTimelineIO; Move a cut to and from other editing programs as an EDL; Place, move and lock markers by hand

### render_passes

Render one frame with extra passes (depth, mist, normal, position, vector, UV, AO, emission, shadow, light components, object/material index, cryptomatte) into a multilayer EXR for compositing or game masks. Returns the channel list.

- **Rather use:** `layers_render` for many layers and frames; `handoff_pack` for for AI video
- **Needs first:** camera
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** none recorded
- **Proven for:** Render passes for a compositor (EXR, cryptomatte)

### camera_lens

Set the camera lens: perspective/orthographic/panoramic, focal length, sensor, ortho scale, clipping, lens shift and depth of field (focus on an object or a distance, f-stop). All values are checked before any is applied.

- **Rather use:** `set_camera` for place and aim
- **Needs first:** camera
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `scene_check`, `render`
- **Proven for:** Aim cameras: lens, depth of field, shift, orthographic, panorama

### light_rig

Light a subject with a preset rig aimed at it: three_point (key, fill, rim), studio (soft top + sides + back), rim (two back lights), outdoor (sun). A new rig replaces the previous one. Power scales with subject size; kelvin sets the colour.

- **Rather use:** `add_light` for one light; `world_sky` for outdoors
- **Needs first:** subject
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `render`, `picture_scopes`
- **Limits:** A new rig replaces the last.
- **Proven for:** Add cameras and lights and aim them; Render a still with each engine; Render passes for a compositor (EXR, cryptomatte); Aim cameras: lens, depth of field, shift, orthographic, panorama; Set quality: samples, bounces, denoise, motion blur, exposure and view; Render only part of the frame, or with a see-through background and 7 more

### world_sky

Set the world background and ambient light: physical sky (sun elevation, altitude, air/dust/ozone), a two-colour gradient, an HDRI image from the workspace, or a flat colour. Strength and rotation for all.

- **Rather use:** `set_world` for flat color; `light_rig` for lamps
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `render`, `picture_scopes`
- **Proven for:** Light a scene with a picture of the sky, a physical sky or a colour; Place, move and lock markers by hand

### render_settings

Scene-wide render settings in one call: fps, frame range, motion blur (true or shutter 0.01-2), exposure, gamma, contrast look (AgX or Filmic: very_low..very_high, punchy, greyscale), simplify (true or max subdivision), Cycles bounces and caustics, persistent data for faster animation renders.

- **Rather use:** `color_manage` for color pipeline; `style_apply` for a whole look
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `describe`
- **Limits:** Stays on the scene for later renders.
- **Proven for:** Set quality: samples, bounces, denoise, motion blur, exposure and view

### compositor

Build a compositor effect chain on the render (applied to render, render_animation and render_sprites): glare/bloom, exposure, contrast, hue/saturation, colour balance, vignette, lens distortion and dispersion, blur, sharpen, denoise, tint, mask cut-outs, green-screen keying, render over footage. Start from the render or from a movie clip; view layers are put together by depth, so call this after view_layers. The whole chain is checked first and replaces the previous one; an empty list turns it off.

- **Rather use:** `node_graph` for own graph; `strip_edit` for color on a video strip
- **Needs first:** camera or clip
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `render`, `picture_scopes`
- **Limits:** Replaces the chain that was there.
- **Proven for:** Finish a picture: glow, colour, vignette, lens, blur, sharpen, denoise; Build a compositing graph node by node; Key a green screen; Put a render over filmed footage; Cut out with a mask; Turn a cut-out into an outline that can be edited by hand and 1 more

## rigging

### control_rig

Build a full control rig on a biped skeleton in one step: root, body, hips, spine, neck, head, shoulders, IK and FK arms and legs, foot roll, finger sliders, eyes and jaw, with human joint limits. The skeleton, its skin and its clips stay as they are. Needs a rig that rig_map understands. remove takes it off again.

- **Rather use:** `rigify_rig` for Blender's own rig, also for animals; `pose_keys` for no controls needed
- **Needs first:** mapped biped (rig_map)
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `rig_info`
- **Proven for:** Build a full control rig in one step; Edit a recorded or made clip by hand on the controls

### control_keys

Pose and key a control rig by control name: hand.L, foot.R, body, hips, head, elbow.L, fingers.L, lower_arm.L... Places are in world meters. Hands told only where to go get a natural elbow and wrist. Switches a limb to IK or FK as needed and reports what is out of reach or beyond a joint. rig_info lists the controls.

- **Rather use:** `pose_keys` for plain bones; `pose_library` for saved poses
- **Needs first:** control_rig
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `rig_info`, `render`
- **Limits:** Reports what is out of reach.
- **Proven for:** Build a full control rig in one step; Edit a recorded or made clip by hand on the controls

### rig_switch

Switch a control rig without a jump: limbs between IK and FK, what a control follows (its space), joint limits, or the whole rig between controls and plain clips. The pose is matched and keyed. Reports how far the body moved.

- **Rather use:** `rig_transfer` for move whole clips
- **Needs first:** control_rig
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `rig_info`
- **Proven for:** Build a full control rig in one step

### rig_transfer

Copy a clip (motion capture, walk cycle) onto the controls so it can be edited by hand, or turn control animation back into a clip that plays on any rig with the same skeleton. Reports the largest difference in mm and degrees.

- **Rather use:** `clip_retarget` for another skeleton; `bake_anim` for other constraints
- **Needs first:** control_rig and a clip
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `rig_info`, `motion_info`
- **Proven for:** Edit a recorded or made clip by hand on the controls

### rig_info

A control rig's controls with place, sliders and spaces, its settings, which limbs are IK or FK, and joints asked to go beyond their limits.

- **Rather use:** `rig_map` for which bone is what; `anim_info` for plain armatures
- **Needs first:** control_rig
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded
- **Proven for:** Build a full control rig in one step

### rigify_rig

Generate a complete Rigify rig (Blender's own rig builder) for a human, horse, cat, wolf, bird, shark or other animal, sized and placed to fit, and optionally skin meshes to it. For a biped that must play motion clips use control_rig.

- **Rather use:** `control_rig` for clips must play on it; `armature_new` for own bones
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `anim_info`
- **Proven for:** Build an animal rig with Rigify

### driver

Make one setting follow others with no formula: read settings, custom properties, an object's or bone's movement, a distance or an angle, combine them (average, sum, min, max) and map the result through [in, out] points. Works on objects, bones, lights, materials, shape keys and modifiers.

- **Rather use:** `constraint` for follow another object's place; `animate` for over time
- **Needs first:** target address from describe
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `describe`
- **Limits:** Set from numbers, never from a typed formula.
- **Proven for:** Drive one setting with others (drivers), with no formula

### custom_props

Read, set or remove your own data on an object, bone, mesh, material, collection or scene: numbers with limits, yes/no, text, colors, vectors, choices. Drivers and animate can use them, and export_model writes an object's as extras for game engines.

- **Rather use:** `set_props` for Blender's own settings
- **Needs first:** target address
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `describe`
- **Proven for:** Keep your own data on objects (custom properties)

### pose_library

Save poses and use them again: whole body or some bones, mirrored left to right, blended in by amount, on any rig with the same bone names at any size. Poses are Blender pose assets, and export and import carry them between projects.

- **Rather use:** `pose_keys` for one-off pose
- **Needs first:** armature
- **Changes:** the scene, and writes files
- **After a crash:** saved at once
- **Example that ran:** none recorded
- **Check with:** `anim_info`
- **Proven for:** Keep and apply a library of poses

## vfx

### rigid_body

Make meshes rigid bodies (active fall and collide, passive stay put) with shape, mass, friction, bounce, damping; also sets world gravity, substeps and the simulation frame range. remove takes them out.

- **Rather use:** `matter` for real substances together; `strike` for a single hit; `fracture` for breaking
- **Needs first:** mesh objects
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `physics_info`, `bake_physics`
- **Limits:** Not on objects that share a cloth or matter simulation.
- **Proven for:** Drop, collide, stack and join rigid bodies

### rigid_connect

Join two rigid bodies with a constraint: fixed (breakable for destruction), point, hinge (with angle limits), slider, piston, generic, spring or motor.

- **Rather use:** `fracture_bond` for pieces of a broken thing; `constraint` for no physics
- **Needs first:** two rigid bodies
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `physics_info`
- **Proven for:** Drop, collide, stack and join rigid bodies

### particles

Add a particle system to a mesh: emitter (count, emit frames, lifetime, velocity, gravity, size, spin; rendered as halos, paths, an object or a collection) or hair (length, segments, children). remove takes it off.

- **Rather use:** `scatter` for things that lie still; `gas_sim` for smoke; `liquid_sim` for water; `impact_debris` for chips from a hit
- **Needs first:** mesh object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `physics_info`
- **Limits:** Follow with bake_physics.
- **Proven for:** Rain, sparks and dust (particles); Grow hair or grass on a model

### force_field

Add a force field that pushes particles, cloth, soft and rigid bodies: wind, force, vortex, turbulence, drag, harmonic, magnetic, charge, fluid flow.

- **Rather use:** `forces` for gravity and wind for everything
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `physics_info`
- **Proven for:** Wind, vortex, turbulence and other forces

### cloth

Make a mesh cloth with a fabric preset (cotton, silk, denim, leather, rubber), stiffness scale, quality, pinning (a vertex group, or the top share of vertices along an axis), pressure for inflatables, thickness and self collision.

- **Rather use:** `garment_new` for clothes for a character; `matter` for fabric among other materials
- **Needs first:** mesh with enough vertices
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `physics_info`, `bake_physics`
- **Limits:** Falls right through anything without collision.
- **Proven for:** Cloth that hangs and folds

### garment_new

Dress a character: a shirt, trousers, skirt, dress or cape cut to its own body, with clean hems. It bends with the skeleton and stays outside the skin and the clothes already worn, so make the inner layer first. Skirts, dresses and capes can hang and swing as cloth.

- **Rather use:** `cloth` for a flag or curtain; `rig_bind` for clothes you already have
- **Needs first:** body on an armature
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `render`
- **Limits:** Inner layers first.

### contact_marks

Footprints, tyre tracks, wet trails and paint left where moving things touch a surface. dent: a soft layer (snow, sand, mud) lies on the ground and is pressed down to the exact shape of what stepped in it. wet and paint: the material changes where it was touched, and can dry again. Only the ground near the contacts is refined. Any frame renders alone. Animate first, then call this; call again after changing the animation.

- **Rather use:** `impact_debris` for chips; `wet_surface` for wet all over
- **Needs first:** objects that already move
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `render`
- **Limits:** Run again after changing the motion.

### soft_body

Make a mesh a soft body (jelly, bouncing, wobbling): mass, stiffness, bend, friction, goal (how strongly it keeps its shape) and self collision.

- **Rather use:** `matter` for flesh and jelly with real numbers; `cloth` for thin things
- **Needs first:** mesh object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `physics_info`, `bake_physics`
- **Proven for:** Jelly and rubber (soft bodies)

### collision

Let meshes block cloth, soft bodies and particles: damping, friction, thickness, particle bounce and friction, stickiness, kill particles on contact.

- **Rather use:** `rigid_body` for solid things that hit each other
- **Needs first:** mesh objects
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `physics_info`
- **Proven for:** Cloth that hangs and folds; Jelly and rubber (soft bodies)

### fluid

Set up a Mantaflow smoke, fire or liquid simulation by hand (liquid_sim and gas_sim do it in one call, and liquid_sim keeps the volume right): a domain mesh (gas or liquid, resolution up to 256, frames), flow meshes and obstacle meshes. The cache lives in the workspace's hidden cache folder. Bake with bake_physics (needs the Blender app, not the bpy module).

- **Rather use:** `liquid_sim` for liquids in one call; `gas_sim` for smoke in one call
- **Needs first:** domain mesh
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `physics_info`, `bake_physics`
- **Limits:** Needs the full Blender app.

### ocean

An animated ocean surface (creates the object if missing): resolution, size, wave scale, choppiness, wind, spectrum, foam, seed, and wave speed over a frame range. The sea starts at time 0 on the first frame and runs in real seconds: speed 1 is real time at any frame rate.

- **Rather use:** `water_surface` for a pool that reacts; `liquid_sim` for pouring
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `render`
- **Limits:** Things don't float in it by themselves.
- **Proven for:** Open sea with waves and foam

### bake_physics

Bake every simulation (rigid bodies, cloth, soft bodies, particles, fluids) over a frame range, or free all bakes. Reports where each simulated object ended up and how many particles are alive.

- **Rather use:** `matter_bake` for objects with matter; `destruct_bake` for fracture groups
- **Needs first:** a simulation
- **Changes:** the scene, and writes files
- **After a crash:** saved at once
- **Example that ran:** none recorded
- **Check with:** `physics_info`
- **Limits:** Free the bake before changing the setup.
- **Proven for:** Drop, collide, stack and join rigid bodies

### sim_to_keys

Turn simulations into data game engines play: rigid bodies become location/rotation keys; cloth, soft body and ocean meshes become one shape key per sampled frame (glTF morph targets). The simulation is removed afterwards.

- **Rather use:** `bake_anim` for constraints; `matter_bake` for matter
- **Needs first:** a simulation
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `anim_info`
- **Limits:** Removes the simulation. Save a checkpoint first.
- **Proven for:** Turn a simulation into plain keys for games

### particles_to_objects

Freeze instanced particles at a frame into real objects (linked copies sharing one mesh) in a new collection: scatter rocks, trees, debris for export.

- **Rather use:** `scatter_to_objects` for scatter layers
- **Needs first:** particles
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `list_objects`

### physics_info

Which objects carry which physics (rigid bodies, joints, fields, cloth, soft bodies, collisions, fluids, particles), cache states and frame ranges, gravity.

- **Rather use:** `matter_info` for matter; `destruct_info` for fracture; `fluids_info` for water and smoke
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded
- **Proven for:** Rain, sparks and dust (particles)

## surface

### surface_material

Build a layered procedural material and assign it: up to 8 layers, bottom first, each a preset (steel, rust, wood, brick, skin, lava...), a picture or your own pattern, laid over the ones below by a mask (worn edges, dirty corners, facing up, noise, height, painted attribute). Real-world sizes, micro detail, animated growth and evolving patterns. No UV map needed. Reusing a material name replaces it everywhere. Bake it with surface_bake before export_model.

- **Rather use:** `set_material` for one plain color; `optic_material` for glass and liquids; `show_picture` for one picture, not repeated
- **Needs first:** mesh objects
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `render`
- **Limits:** A name that exists is replaced everywhere. Bake before exporting.
- **Proven for:** Add wear, dirt and growth in layers; Ready-made layered materials: rust, moss, snow, dust

### show_picture

Put a picture, numbered frames (shot_0001.png, shot_0002.png...) or a movie on a surface: a poster, a photo in a frame, a TV or phone screen that plays. Makes a new flat picture in the right shape, standing up and facing the front (-Y), or covers an object by its UV map.

- **Rather use:** `strip_add` for a picture or movie in the video edit; `surface_material` for a repeating picture as a texture; `paint_canvas` for paint on it
- **Needs first:** picture, movie or numbered frames
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `render`, `set_timeline`
- **Limits:** Engines get only a still. A gap in the numbers is refused.

### surface_bake

Bake any material that ends in one Principled BSDF into textures/<name>/: base_color, orm (occlusion, roughness, metallic in R, G, B), normal, and optionally emission, ao, height and alpha. apply swaps in a plain textured material that export_model can write to GLB. from_object bakes a detailed mesh, with its materials, onto a simpler one. Overlapping UV maps are refused; unwrap makes a new map beside the old ones.

- **Rather use:** `bake_normals` for only relief
- **Needs first:** material that ends in one Principled BSDF; UV map
- **Changes:** the scene, and writes files
- **After a crash:** saved at once
- **Example that ran:** none recorded
- **Check with:** `render`, `uv_info`
- **Proven for:** Bake every map a game engine needs

### surface_tile

Turn one picture (a photo or an image-model swatch) into a seamless texture set in textures/<name>/: evens out the lighting, hides the seams without losing contrast, and guesses height, normal and roughness from brightness. Reports the seam before and after, and a ready layer for surface_material.

- **Rather use:** `surface_material` for patterns without a photo
- **Needs first:** picture
- **Changes:** the scene, and writes files
- **After a crash:** saved at once
- **Example that ran:** none recorded
- **Check with:** `render`
- **Proven for:** Tile pictures without visible seams

### surface_views

Render control pictures of one mesh from all round it into surface/<name>/, for a depth, normal or edge guided image model: one file per view plus one sheet per control with every view in a grid, so a model can paint all sides in one consistent picture. Replies with words for each side for the prompt. current shows the paint so far and missing marks what no picture has reached, for inpainting.

- **Rather use:** `handoff_pack` for a whole shot for AI video
- **Needs first:** mesh object
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** none recorded
- **Check with:** `surface_check`
- **Proven for:** Paint a model by projecting pictures from an image model

### surface_project

Paint the mesh with finished pictures of a surface_views pack (single images by view number, or one sheet). Each texel takes the views that really see it, checked against depth; views are matched in exposure; broad colour blends softly while fine detail comes from the best view, so small misalignments do not ghost. Places no view saw get a smooth guess and are reported. mode fill only adds to what is still missing.

- **Rather use:** `show_picture` for one flat picture
- **Needs first:** surface_views and finished pictures
- **Changes:** the scene, and writes files
- **After a crash:** saved at once
- **Example that ran:** none recorded
- **Check with:** `surface_check`
- **Proven for:** Paint a model by projecting pictures from an image model

### surface_check

Render the painted mesh from the pack's own cameras and compare with the pictures it was painted from: PSNR and structural similarity per view where that view looks at the surface well, with pass or fail. Low scores mean the pictures disagreed with each other. Writes check.json in the pack.

- **Rather use:** `continuity_check` for a whole clip
- **Needs first:** surface_project
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** none recorded

## destruct

### fracture

Break a closed solid into real pieces that fit back together exactly: chunks, impact (small near the hit), glass (radial and ring cracks), splinters (along a grain) or bricks (running bond). Pieces are rigid bodies weighed by volume, in a new group; the original is hidden. refine_at breaks the pieces near a point further. remove deletes the group and brings the original back.

- **Rather use:** `crumble` for how it falls; `boolean` for one clean cut; `mesh_edit` for cut by hand
- **Needs first:** closed mesh
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `destruct_info`
- **Limits:** Then destruct_bake. The original is hidden, not deleted.
- **Proven for:** Break things apart

### fracture_bond

Glue touching pieces with breakable bonds. Each bond's strength is its measured contact area times strength_kpa, so it holds a real load and snaps above it at any frame rate. anchor fixes a side in place. clusters makes it break into clumps first.

- **Rather use:** `rigid_connect` for joints between whole objects
- **Needs first:** fracture
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `destruct_info`
- **Proven for:** Break things apart

### crumble

Let a group fall apart in a travelling front instead of at once: pieces stay in place until the front reaches them. Spreads from a point (at) or along a direction, at a speed in m/s.

- **Rather use:** `strike` for at once
- **Needs first:** fracture
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `destruct_info`

### strike

Hit something. projectile: a new ball or an existing mesh flies from a point, meets `at` on the given frame at a set speed, and then obeys physics. blast: throws a group's pieces away from a point, fastest at the center.

- **Rather use:** `force_field` for steady push
- **Needs first:** fracture or rigid bodies
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `destruct_info`

### destruct_bake

Simulate every fracture group and record it: what moved, when, how many bonds tore, the strongest hits. Writes plain location and rotation keys (renders anywhere, exports to engines) and removes the physics; keys false only tries it out. The unbroken original stands in until the first motion.

- **Rather use:** `bake_physics` for other physics; `matter_bake` for matter
- **Needs first:** fracture
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `destruct_info`
- **Limits:** Removes the physics. keys false only tries it.
- **Proven for:** Break things apart

### impact_debris

Chips and dust exactly where and when destruct_bake recorded hits and torn bonds, more from stronger ones. Chips fly, bounce and come to rest on the floor; dust is a volume that swells and thins. No cache: any frame can be rendered on its own. Run again with the same name to replace it.

- **Rather use:** `particles` for your own spray
- **Needs first:** destruct_bake
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `destruct_info`

### destruct_info

Fracture groups with piece count and sizes, mass, bonds and their strength in newtons, keyed frames and recorded events; debris collections.

- **Rather use:** `physics_info` for other physics
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded

## fluids

### optic_material

Give objects a real substance that reflects and bends light by its measured numbers: water, ice, glass, crystal, diamond, oil, alcohol, or mirror metals (gold, silver, copper, aluminium, iron, chrome, mercury), and milk. Depth colors clear ones: a glass of water is clear, a pool is blue. Closed meshes only for the clear ones.

- **Rather use:** `set_material` for simple glass; `wet_surface` for a film of water
- **Needs first:** closed mesh for clear things
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `render`
- **Limits:** Cycles shows it best.
- **Proven for:** Water, fog, wet looks and light through water

### wet_surface

Make existing materials wet: a water film that mirrors, and the darker color that wet stone, soil and cloth really get. puddles covers that share of the upward faces with flat standing water. Can dry out or get wet over time. remove brings the dry materials back.

- **Rather use:** `optic_material` for the water itself; `contact_marks` for only where touched
- **Needs first:** material
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `render`, `fluids_info`
- **Proven for:** Water, fog, wet looks and light through water

### caustics

Focus light through water and glass onto what is behind them: the bright net on a pool floor, the spot behind a wine glass. fast solves the path through smooth clear objects (few samples; not for sun lights or mirrors). full also does light bounced off mirrors, and needs many samples. Cycles only.

- **Rather use:** `light_rig` for ordinary light
- **Needs first:** clear object, receiver, Cycles
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `render`, `fluids_info`
- **Limits:** fast does not work with sun lights or mirrors.
- **Proven for:** Water, fog, wet looks and light through water

### fog

Fill a box with fog, mist or haze given as the distance you can see, the way weather reports give it. Can hug the ground, be patchy and drift with the wind. Light beams show in it.

- **Rather use:** `gas_sim` for smoke that moves; `vdb_import` for a cloud from a file
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `render`, `fluids_info`
- **Limits:** Slows Cycles renders.
- **Proven for:** Water, fog, wet looks and light through water

### water_surface

A pool, pond or tank of water that reacts to what moves in it: bodies push out waves and wakes, waves bounce off the walls, the level rises by what is put in, and floating things bob. Animate the objects first, then run this. Repeats exactly. It is one unbroken surface: no pouring, no drops, no breaking waves.

- **Rather use:** `liquid_sim` for pouring and splashes; `ocean` for open sea
- **Needs first:** animated objects first
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `fluids_info`
- **Limits:** No drops or breaking waves.
- **Proven for:** Water, fog, wet looks and light through water

### liquid_sim

Simulate liquid that pours, splashes, fills cups and runs around things: water, milk, oil, honey, mercury, with white spray, foam and bubbles if you like. Start it as a stream (pours), as objects that turn to liquid (fill), or both. Moving solids and animated characters push it. No liquid is made or lost: the reply lists liters put in, in the box, and shown. Repeats exactly. For calm pools use water_surface, which is far quicker.

- **Rather use:** `water_surface` for calm water, far quicker; `matter` for sand; `particles` for a light spray
- **Changes:** the scene, and writes files
- **After a crash:** saved at once
- **Example that ran:** none recorded
- **Check with:** `fluids_info`
- **Limits:** Start coarse: time rises steeply with detail.

### gas_sim

Simulate smoke, steam, fire or an explosion that rises, swirls, drifts with the wind and flows around solids, with a lit volume material. Give a point (at) or meshes that give it off (sources). Needs the Blender app, not the bpy module. Repeats exactly on one machine.

- **Rather use:** `fog` for still haze; `particles` for sparks
- **Needs first:** full Blender app
- **Changes:** the scene, and writes files
- **After a crash:** saved at once
- **Example that ran:** none recorded
- **Check with:** `fluids_info`

### fluids_info

Read what fluids made: waters with level, steepness and volume, liquid and gas simulations with their measurements, fogs with visibility, wet objects, caustic objects and lights.

- **Rather use:** `physics_info` for other physics
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded

## style

### style_recipe

Write or edit a style recipe (styles/<name>/recipe.json): lighting, background, materials, flat shading, lines, brush, paper, print dots, colour grade, lens, camera and motion timing. Start from a look, add plain words, then exact settings, in that order; what you leave out keeps its value. references: pictures of the look; background, tones and palette are read from the first one. Every change is a new revision and restore brings one back.

- **Rather use:** `render_settings` for plain settings
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** none recorded
- **Check with:** `style_info`

### style_apply

Put a recipe on the scene: lights, world, restyled copies of the materials, lines, brush, grade, camera and held poses. The originals are kept and clear brings the scene back exactly. Applying twice equals applying once. Works on any mesh. Then render or render_animation as usual, without look.

- **Rather use:** `compositor` for one effect; `set_material` for one object
- **Needs first:** style_recipe
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `style_measure`, `render`
- **Limits:** clear brings the scene back.

### style_measure

How close is a look? Compares pictures, or the scene as it renders now, with references or a recipe's references, whatever they show. Returns closeness (100 same look, 50 as different as two unrelated looks) in total and for tone, colour, lines, detail, shading, strokes and balance, plus sentences saying what to change, so a model that cannot see can work. Without references it describes the pictures: words, palette, tones. sequence also reads how many frames each pose is held.

- **Rather use:** `picture_scopes` for one picture's levels; `continuity_check` for a clip against its shot
- **Needs first:** pictures
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Limits:** A number for closeness, not for taste.

### style_match

Move a recipe toward reference pictures by itself: renders the scene small, measures, adjusts, and stops at the target, at max_renders, or when no setting helps. No randomness: same scene, references and settings give the same steps. Tries every look first unless you name one. Saves the recipe, leaves it on the scene, logs every step under styles/<recipe>/match/ and says where it falls short. About 2 s per render on a 4-core CPU.

- **Rather use:** `style_apply` for a recipe that is right already
- **Needs first:** style_recipe with references
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `style_measure`

### style_replay

Prove a match run repeats: renders logged steps again and compares every pixel with the first time. Says whether the scene itself is still the same. Leaves the run's best recipe on the scene.

- **Rather use:** `style_match` for search again
- **Needs first:** style_match
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded

### style_brief

Turn a recipe into what an image or video model needs: a prompt in fixed words, what to avoid, palette, seed, reference files with hashes, and the styled scene as a start frame. Nothing is generated or sent. Bring the result back and check it with style_measure.

- **Rather use:** `handoff_pack` for control pictures of a shot
- **Needs first:** style_recipe
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Limits:** Nothing is sent anywhere.

### style_info

List looks, words, saved recipes and what is measured; one section's settings with ranges; or one recipe's settings, references and match.

- **Rather use:** `color_info` for color settings
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded

## matter

### forces

Set the forces the whole scene shares: gravity (a planet, a direction, or changing over time), air, wind with gusts, a spinning room or station (outward pull and curved throws), and still water at a level. matter_bake feels all of it; Blender's own gravity and a wind field are set to match, so rigid bodies, particles and smoke agree. Only what you give changes.

- **Rather use:** `force_field` for push in one place; `rigid_body` for only gravity
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `matter_info`

### matter

Say what objects are made of. The material brings real density, stiffness, friction, bounce, inner damping and a matching look, and decides how it moves: solid (metal, stone, wood), soft all through (flesh, jelly), sheet (cloth, paper, leather), strand (hair, rope, wire), plant (grass, trees), grains (the mesh is filled with sand, gravel, snow), or still (floors, walls, or anything animated that others should touch). Set it on everything that moves or gets touched, then run matter_bake. Work in real meters.

- **Rather use:** `rigid_body` for simple hard things; `cloth` for only fabric; `surface_material` for only the look
- **Needs first:** mesh objects
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `matter_info`, `matter_bake`
- **Limits:** Set it on everything that moves or is touched.

### matter_bake

Simulate every object with matter together under the scene's forces and write plain keys: solids get location and rotation keys, sheets, soft things, strands and plants get shape keys, grains become points with a pebble on each. The same scene gives the same motion every time (see fingerprint). Starts from the objects' own places; baking again starts over. Reports mass, first hit, top speed, whether each came to rest, and warnings to fix. Try keys false on a short range first.

- **Rather use:** `bake_physics` for Blender's own simulations
- **Needs first:** matter
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `matter_info`, `gyroscope`
- **Limits:** Try keys false on a short range first.

### gyroscope

Measure how any animated object or bone moves, like an instrument strapped to it: g-force felt (most, least, average), spin, how far the felt down is from its own down, and whether a jump or fall follows gravity, with the frame count that would. make adds an empty that rides along: level always stays upright (a camera gimbal, a ship's lamp), felt points along the felt gravity (how a drink, a hanging lamp or a leaning body should tilt).

- **Rather use:** `anim_info` for which keys; `motion_info` for foot slide
- **Needs first:** moving object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded

### matter_info

What has matter in this scene, the forces in play, the list of materials (library true) or every number of one material.

- **Rather use:** `physics_info` for Blender's own physics
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded

## vehicles

### vehicle_rig

Get a vehicle ready to drive. Either make a simple finished car, van or truck (kind), or rig your own model: name the body meshes and each wheel mesh. Your model does not move; it gets one control for the whole vehicle, one for the body on its springs and one for each wheel. Then use vehicle_drive.

- **Rather use:** `constraint` for one wheel; `control_rig` for people
- **Needs first:** body and wheel meshes
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `describe`

### vehicle_drive

Drive a vehicle from vehicle_rig along points or a curve. It speeds up, slows for bends and brakes at the end; the back wheels cut the corner, each front wheel steers by its own angle, every wheel rolls exactly as far as it travels, and the body leans and dips on its springs. With ground, every tyre follows the terrain. Writes plain keys, so it renders and exports anywhere. Drive again to replace the keys.

- **Rather use:** `traffic_new` for many cars; `keyframe` for slide without wheels
- **Needs first:** vehicle_rig
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `gyroscope`, `render`
- **Limits:** Replaces its earlier keys.

### traffic_new

Fill streets or a road with moving cars and vans that keep their distance, slow for bends and never touch. city: they drive around the blocks of a city from city_new. points or curve: lanes along your own road, in both directions. Same seed, same traffic. Reports the smallest gap between any two.

- **Rather use:** `crowd_new` for people; `vehicle_drive` for one hero car
- **Needs first:** road_new or city_new, or points
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `render`

## tracking

### clip_load

Load footage from the workspace as a movie clip: an image sequence (give its first frame) or a video. By default sets the scene's frame range and resolution to match.

- **Rather use:** `strip_add` for only in the edit; `show_picture` for on a surface in the scene
- **Needs first:** footage in the workspace
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `track_info`
- **Limits:** Changes frame range and resolution.
- **Proven for:** Put a render over filmed footage; Load filmed footage; Place, move and lock markers by hand; Track a flat surface to replace a screen or sign; Fix lens distortion; Steady shaky footage and 1 more

### track_features

Track points through an image-sequence clip: detect up to count corners on the first frame, or follow the points you give; normalized cross-correlation with motion prediction, then a fit that lets the patch turn and stretch, so tracks do not drift. Tracks stop when correlation drops below min_correlation. Written as Blender tracks; reports how far each moved.

- **Rather use:** `cutout` for the outline of a thing
- **Needs first:** clip_load with numbered pictures
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `track_info`
- **Limits:** Movies must be turned into pictures first.
- **Proven for:** Find and follow points in footage; Place, move and lock markers by hand; Track a flat surface to replace a screen or sign; Steady shaky footage; Match a scene to the camera: floor, scale and direction; Follow a moving object's position and turning in footage and 2 more

### clean_tracks

Disable tracks shorter than min_frames (their markers are muted and hidden, so the solver ignores them).

- **Needs first:** track_features
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `track_info`
- **Proven for:** Throw out bad tracks

### track_info

Tracks of a clip with their frame ranges, start and end positions, and the camera solve error when solved.

- **Rather use:** `solve_camera` for 3D from tracks
- **Needs first:** clip_load
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded
- **Proven for:** Find and follow points in footage

### track_to_empty

A moving empty that follows a 2D track at a distance in front of the camera: attach CG, particles or text to something in the footage.

- **Rather use:** `solve_object` for place and turn in 3D
- **Needs first:** track_features
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `render`
- **Proven for:** Pin an object to a tracked point

### solve_camera

Solve the 3D camera motion from the tracks with Blender's libmv solver (needs 8+ tracks over 10+ frames and some parallax), then set up the scene: camera follows the solve, ground and light added. Refuses a shot whose camera hardly travels, because any depth would fit it, and a solve that covers under half the frames. Reports the reprojection error in pixels: under 1 is good. If it is higher, or for any real footage, pass max_track_error_px.

- **Rather use:** `track_to_empty` for one point is enough
- **Needs first:** track_features on a moving camera
- **Changes:** the scene, and writes files
- **After a crash:** saved at once
- **Example that ran:** none recorded
- **Check with:** `track_info`, `render`
- **Limits:** Refuses a camera that only turns: use tripod.
- **Proven for:** Work out how the real camera moved; Match a scene to the camera: floor, scale and direction; Follow a moving object while the camera moves too

### solve_object

Follow a moving rigid thing in footage in 3D: where it is and how it turns on every frame, as a keyed empty. Attach CG to it and it sticks. Needs 8+ tracks on the thing, better 30+ (track_features with object and refill). Tracks that do not move with the others are dropped. If the camera moved too, solve_camera first. Checks itself by looking through the scene camera and reports the miss in pixels.

- **Rather use:** `track_to_empty` for one point
- **Needs first:** track_features on the object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `render`
- **Proven for:** Follow a moving object's position and turning in footage; Follow a moving object while the camera moves too

### cutout

Cut a person or thing out of footage by itself (AI roto): say where it is once, with points on it, a box around it or words for it. Writes a job for a segmentation model (SAM 2.1) that runs on the user's own machine, free, through scripts/localcut.py. fix true adds a hint on a frame that came out wrong. Then cutout_load.

- **Rather use:** `mask` for simple shapes by hand; `compositor` for a green screen
- **Needs first:** clip_load; SAM 2.1 on this machine
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** none recorded
- **Check with:** `cutout_load`
- **Limits:** Runs outside, through scripts/localcut.py.
- **Proven for:** Cut a subject out of footage by itself (AI roto)

### cutout_load

Bring a finished cutout into Blender: checks every matte, lists the frames that look wrong, saves a picture of the result, and makes a matte clip for the compositor effects cutout and in_front. outline also makes an editable mask with its shape keyed over time. Waits for the helper if it is still working.

- **Rather use:** `cutout` for no result yet
- **Needs first:** cutout
- **Changes:** the scene, and writes files
- **After a crash:** saved at once
- **Example that ran:** none recorded
- **Check with:** `render`
- **Proven for:** Cut a subject out of footage by itself (AI roto); Turn a cut-out into an outline that can be edited by hand; Put CG behind a filmed subject

### mask

Draw a mask (rotoscoping): circles, rectangles and polygons, each added, subtracted or combined, optionally following a track. Apply it with the compositor's mask effect.

- **Rather use:** `cutout` for people and complex outlines
- **Needs first:** clip_load
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `render`
- **Proven for:** Cut out with a mask; Draw circles, boxes and free shapes, add and subtract; Make a mask follow a tracked point; Move, turn and scale mask points; Soften edges and set how curves bend; Animate a mask's shape over time and 1 more

## video

### scene_use

Switch the active scene (or create one with the current size and fps): edit an animatic or a cut in its own scene, then come back.

- **Rather use:** `view_layers` for parts of one shot; `reset_scene` for throw this one away
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `list_objects`
- **Proven for:** Nest clips in a group and cut 3D scenes together

### picture_scopes

Read a picture the way a colourist does: black point, white point, clipped and crushed shares, red, green and blue balance, saturation, hue and colour cast as numbers with plain advice, and with output a sheet with the waveform, RGB parade, histogram and vectorscope with the skin line. Measure a render, change the grade, measure again.

- **Rather use:** `style_measure` for against a reference; `scene_check` for what is where
- **Needs first:** picture
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** none recorded

### strip_add

Add a sequencer strip: movie (its audio comes along), image or image sequence, sound, another scene seen through a chosen camera, colour, text (size, position, alignment, outline, shadow, box), adjustment layer, movie clip, mask, meta strip (a group) or an effect on other strips (glow, blur, speed, mixes, compositor, multicam). The scene's frame range grows to fit unless fit_scene is false.

- **Rather use:** `show_picture` for inside the 3D scene; `render_animation` for the 3D scene itself
- **Needs first:** file, scene or strip
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `vse_info`
- **Proven for:** Lay movies, pictures, sound, titles and colour on a timeline; Cut, trim, move and slip clips; Move, scale and turn a picture in the frame; Fade, cross-dissolve and wipe between clips; Grade clips: brightness, balance, curves, hue, mask; Change clip speed, play backwards and 7 more

### strip_edit

Change a strip: move (start, channel), trim to [first, frame after last], mute, opacity, blend mode, volume, pan, reverse, saturation, transform (offset px, scale, rotation), fade in/out (frames), colour modifiers (bright_contrast, color_balance, white_balance, tonemap, hue_correct, curves, mask, compositor) and sound modifiers (sound_equalizer, pitch, echo); remove deletes it.

- **Rather use:** `edit_keys` for 3D motion; `compositor` for 3D render effects
- **Needs first:** strip_add
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `vse_info`
- **Proven for:** Cut, trim, move and slip clips; Move, scale and turn a picture in the frame; Fade, cross-dissolve and wipe between clips; Grade clips: brightness, balance, curves, hue, mask; Change clip speed, play backwards; Mix sound: volume, pan, fades, equaliser, echo, pitch and 3 more

### strip_split

Cut a strip in two at a frame (soft keeps the hidden content for re-trimming, hard drops it).

- **Rather use:** `strip_edit` for trim one end
- **Needs first:** strip_add
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `vse_info`
- **Proven for:** Cut, trim, move and slip clips

### transition

A cross dissolve, gamma cross or wipe between two strips; moves the second strip to overlap by length frames unless make_overlap is false.

- **Rather use:** `strip_edit` for fade in or out
- **Needs first:** two strips
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `vse_info`
- **Limits:** Moves the second strip to overlap.
- **Proven for:** Fade, cross-dissolve and wipe between clips; Move a cut to and from other editing programs as OpenTimelineIO; Move a cut to and from other editing programs as an EDL; Find out what changed between the edit and a timeline file

### vse_info

The edit at a glance: strips by time (type, channel, frames, source, scene and camera, text) and timeline markers.

- **Rather use:** `edit_info` for a timeline file
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded
- **Proven for:** Mark beats and switch cameras on the timeline; Lay movies, pictures, sound, titles and colour on a timeline; Cut, trim, move and slip clips; Fade, cross-dissolve and wipe between clips; Nest clips in a group and cut 3D scenes together; Move a cut to and from other editing programs as OpenTimelineIO and 2 more

### markers

Add, remove or clear timeline markers; a marker with a camera switches to that camera from its frame on (shot cuts in one scene).

- **Rather use:** `storyboard` for many shots at once
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `vse_info`
- **Proven for:** Mark beats and switch cameras on the timeline; Move a cut to and from other editing programs as OpenTimelineIO; Move a cut to and from other editing programs as an EDL; Find out what changed between the edit and a timeline file

### storyboard

Block out a sequence in one call: a camera per shot (location, target, lens, length) bound to markers so the scene cuts between them, and optionally an animatic scene with each shot as a strip, captions and crossfades, ready for render_animation after scene_use.

- **Rather use:** `strip_add` for finished clips
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `vse_info`
- **Proven for:** Board a story and time it as an animatic

## editorial

### edit_export

Write the sequencer's edit as a timeline file for Premiere, DaVinci Resolve, Avid or another editor: .otio (every track, cuts, dissolves, fades, constant speeds, reverse, markers) or .edl (CMX 3600: one file per picture track, four sound tracks). Media is linked, with the timecode stored inside it, not copied. The file is read back and compared with the edit frame by frame; anything that did not fit is named.

- **Rather use:** `render_animation` for a finished video
- **Needs first:** strips
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** none recorded
- **Check with:** `edit_check`
- **Limits:** Effects other programs don't know are listed.
- **Proven for:** Move a cut to and from other editing programs as OpenTimelineIO; Move a cut to and from other editing programs as an EDL; Find out what changed between the edit and a timeline file

### edit_import

Open a timeline file from Premiere, DaVinci Resolve, Avid or another editor (.otio or CMX 3600 .edl) as a new scene with an editable cut, and switch to it. Media is found by path or by name inside the workspace only; what is missing keeps its place as a colored strip and is listed. An .edl brings its _V2, _V3 files along. The result is compared with the file frame by frame.

- **Rather use:** `clip_load` for footage only
- **Needs first:** .otio or .edl file
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `vse_info`, `edit_check`
- **Proven for:** Move a cut to and from other editing programs as OpenTimelineIO; Move a cut to and from other editing programs as an EDL

### edit_info

Look inside a timeline file (.otio or .edl) without importing it: frame rate, start timecode, tracks, clips with their media and speed, transitions, markers, and which media is missing from the workspace.

- **Rather use:** `vse_info` for this scene's edit
- **Needs first:** .otio or .edl file
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded
- **Proven for:** Find out what changed between the edit and a timeline file

### edit_check

Compare a timeline file (.otio or .edl) with the sequencer's edit frame by frame: on every track, which media and which frame of it is seen, and every dissolve and fade. Says pass or fail and where they differ. Use it before sending a cut and to see what changed in a file that came back.

- **Rather use:** `vse_info` for only list it
- **Needs first:** file and edit
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded
- **Proven for:** Find out what changed between the edit and a timeline file

### subtitles_import

Read a subtitle file (.srt or .vtt) into text strips, one per subtitle, timed to the frame, on free channels above the edit. Whole-line italic, bold and top placement are kept.

- **Rather use:** `strip_add` for one title
- **Needs first:** .srt or .vtt file
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `vse_info`
- **Proven for:** Write captions and subtitle files

### subtitles_export

Write text strips as a subtitle file, .srt or .vtt, timed to the frame. Lists subtitles that break common delivery limits: over 42 characters a line, over 2 lines, over 20 characters per second, or on screen under 0.83 s or over 7 s.

- **Rather use:** `edit_export` for the whole edit
- **Needs first:** text strips
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** none recorded
- **Proven for:** Write captions and subtitle files

## handoff

### handoff_pack

Render a shot's conditioning pack for AI image and video models into handoff/<shot>/: start and end frames, clay frames, depth, normals, structure edges, a skeleton from armatures and the exact camera per frame, plus handoff.json (SHA-256 per file) with the camera move in words and lens for the prompt. tier draft/standard/hero/cinema sets size, engine and samples. sequence also writes every frame and control videos (beauty.mp4, depth.mp4, normal.mp4, edges.mp4, pose.mp4) for video-to-video and control models. Depth is normalized over the whole shot so control videos do not flicker.

- **Rather use:** `style_brief` for only the look; `surface_views` for paint one mesh
- **Needs first:** camera
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** none recorded
- **Limits:** Nothing is sent anywhere.

### plate_ingest

Bring a generated (or filmed) video back: extract it to a numbered PNG sequence in plates/<name>/, load that as a movie clip ready for track_features, solve_camera and the compositor, and by default conform the scene's size, fps and frame range to it. With shot, also compares aspect, fps and duration with that handoff pack.

- **Rather use:** `clip_load` for footage to track; `strip_add` for only in the edit
- **Needs first:** video
- **Changes:** the scene, and writes files
- **After a crash:** saved at once
- **Example that ran:** none recorded
- **Check with:** `continuity_check`

### continuity_check

Measure how far a generated clip (from plate_ingest) or image drifted from a shot's handoff pack: structure kept (share of the pack's depth and normal edges found in the plate), framing shift (phase correlation), SSIM and colour drift against the beauty frame, and format (aspect, fps, duration). Returns pass/warn/fail per frame, writes handoff/<shot>/check_<clip>.json, and recommends reusing the Blender camera or solving one.

- **Rather use:** `style_measure` for look only
- **Needs first:** handoff_pack and plate_ingest
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** none recorded

## impossible

### impossible_object

Build an object that cannot exist (Penrose triangle, impossible square, endless staircase, or your own loop of axis directions) as real geometry solved for the scene camera. With frames it is solved again on every frame, so it stays impossible while the camera moves. Set the camera (and its move) first. Replies with the real gap and how much the picture depends on where the join is (0 = perfect).

- **Rather use:** `hyper_object` for four dimensions; `ambiguous_object` for two shapes in one
- **Needs first:** camera
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `impossible_check`
- **Limits:** Works from one camera only.

### impossible_travel

Send a mesh round an impossible object forever: a ball that climbs the endless staircase, or a bead that slides along the impossible triangle. Uses two copies with different joins so the actor never meets one.

- **Rather use:** `keyframe` for ordinary paths
- **Needs first:** impossible_object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `impossible_check`

### impossible_check

Measure whether an illusion holds from the scene camera: the join's error in pixels on every frame for impossible_object, or how exactly the outline matches the shape for ambiguous_object. Warns about depth of field, shadows and depth maps.

- **Rather use:** `scene_check` for ordinary scenes
- **Needs first:** impossible_object
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded

### ambiguous_object

Build a real, printable object that is one shape from the camera and another in a mirror behind it (or from a second viewpoint): a cylinder that is round to you and square in the mirror. Solved exactly for the scene camera's perspective; place the camera first, 15 to 80 degrees above the object.

- **Rather use:** `impossible_object` for can't be built
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `impossible_check`

### hyper_object

Build and animate a four-dimensional shape: tesseract, 5-cell, 16-cell, 24-cell, 120-cell, 600-cell or the Hopf fibration (linked circles), turning in 4D and projected to 3D. Baked to shape keys, so it also exports to games.

- **Rather use:** `surface_morph` for 3D surfaces
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `render`

### hyper_slice

Pass a four-dimensional shape through our 3D space: a solid appears from nothing, changes its number of sides, and vanishes, as a ball does to a flat world. Every frame is an exact cross-section, and the reply adds all of them up to the textbook 4D content as proof.

- **Rather use:** `hyper_object` for its shadow instead of its slice
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `render`

### time_solid

Turn an animated mesh into one solid with time as a direction in space: its whole past and future stand there at once, with lines tracing points through time, and the present is the slice that moves through it. Works on characters with armatures. The reply measures that each slice is the actor at that moment.

- **Rather use:** `sim_to_keys` for keys per frame
- **Needs first:** animated mesh
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `mesh_info`

### surface_morph

Animate a surface in ways that look impossible and are proven possible: sphere_eversion turns a sphere inside out with no tear or crease (it passes through itself); catenoid_helicoid bends one minimal surface into another without stretching. The reply carries the measured proof.

- **Rather use:** `shape_key` for your own shapes
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `render`

### portal_pair

Join two places in space: look or walk into one doorway and come out of the other. b_scale makes the far side larger or smaller (a room bigger inside than outside). Rays really pass through, with light and reflections. Cycles only.

- **Rather use:** `impossible_object` for odd objects
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `render`

### portal_send

Carry an animated mesh through a portal: makes the copy that comes out of the other side in step with it. Animate the object through the front of the portal first.

- **Rather use:** `keyframe` for ordinary paths
- **Needs first:** portal_pair
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `render`

## worlds

### terrain_new

Make a landscape: a square grid mesh shaped by noise, then carved by rivers, rain and rockslides, so valleys branch and drain. Carries masks (slope, flow, wear, sediment, road) as point attributes and a ground colour. Or start from a heightmap image.

- **Rather use:** `import_model` for a scanned place; `add_primitive` for flat ground
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `terrain_query`
- **Proven for:** Build cities, roads and terrain

### terrain_erode

Weather an existing terrain further: rivers cut valleys, rain gullies slopes and fills hollows, talus_deg lets anything steeper slide. Ground under roads and cities stays put. Reports soil moved and a balance check.

- **Rather use:** `terrain_shape` for put a hill or river in
- **Needs first:** terrain_new
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `terrain_query`

### terrain_shape

Place landforms where you want them, up to 64 in one call: hills, ridges, flat pads to build on, craters, and rivers whose bed always runs downhill.

- **Rather use:** `terrain_new` for start again; `sculpt_stroke` for by hand
- **Needs first:** terrain_new
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `terrain_query`
- **Limits:** Things placed on the ground don't move with it.

### terrain_query

Read a terrain in numbers: height, slope and water flow at points, and the highest peaks and flattest building spots. Use it to place things without looking.

- **Rather use:** `mesh_info` for other meshes
- **Needs first:** terrain_new
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded

### terrain_heightmap

Save a terrain's height, or one of its masks, as a 16-bit grayscale PNG for Unity, Unreal, Godot or texturing. The reply gives the meters that black and white stand for.

- **Rather use:** `export_model` for the mesh
- **Needs first:** terrain_new
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** none recorded

### terrain_tiles

Cut a terrain into square tiles, each at several levels of detail, with skirts that hide the seams between levels: ready for export_model and streaming in an engine. Reports each level's triangles and largest height error.

- **Rather use:** `lod_make` for single objects
- **Needs first:** terrain_new
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `world_report`

### road_new

Lay a road across a terrain: it never climbs faster than max_grade, and the ground is cut and filled to meet it. route finds a way around steep ground and water between the points. Roads join earlier roads and city gates at their height.

- **Rather use:** `curve_new` for any strip
- **Needs first:** terrain_new
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `terrain_query`
- **Proven for:** Build cities, roads and terrain

### city_new

Build a city of streets, sidewalks, parks and separate buildings with windows, up to 60,000 buildings, on level ground or on a terrain (which it levels). Makes '<name> Buildings', ' Blocks', ' Streets', ' Parks' and ' Kerbs' (a line to scatter lamps and trees along). Returns gates: where roads should arrive. Build cities before roads.

- **Rather use:** `scatter` for your own buildings
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `world_report`
- **Limits:** On a terrain it levels the land around it.
- **Proven for:** Build cities, roads and terrain

### prop_new

Make a plant, rock or street lamp ready to scatter, with its levels of detail. Each seed gives another shape: make 2 to 4 of a kind and scatter them together.

- **Rather use:** `import_model` for your own; `add_primitive` for simple shapes
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `world_report`

### lod_make

Make simpler copies of a mesh for use far away, measure how far each strays from the original, and give the distance beyond which that is under one pixel for the scene camera. scatter uses them by itself.

- **Rather use:** `sculpt_lowpoly` for one low-poly copy
- **Needs first:** mesh object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `world_report`

### scatter

Cover a surface, or line a road, with up to 5 million instances that share their meshes. Rules: density, count or min_distance; slope, height, masks, clumps; stay away from or near other objects. Objects with levels of detail switch by the live camera, also in animation. Set the camera first.

- **Rather use:** `crowd_new` for living things; `particles` for falling things
- **Needs first:** surface or road, and objects
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `world_report`
- **Limits:** Copies share a mesh: scatter_to_objects frees the ones to edit.
- **Proven for:** Scatter thousands of objects by rule, with no overlaps

### scatter_to_objects

Turn a scatter layer, or the part around a point, into real objects that share meshes, for export_model or hand placement. Hides the layer when all of it was turned.

- **Rather use:** `particles_to_objects` for particles
- **Needs first:** scatter
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `list_objects`

### world_report

What the world costs for the scene camera now: instances per layer and level of detail, triangles with and without it, triangles stored, world bounds, and a warning if the camera's clip distance cuts the world off.

- **Rather use:** `scene_check` for framing; `mesh_info` for one mesh
- **Needs first:** camera
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded

## interchange

### usd_export

Export the scene, or named objects, to USD (.usda text, .usdc binary, .usdz single file) with the up axis and units the other studio uses. Meshes, skeletons, shape keys, cameras, lights, materials and textures. The file is reopened with OpenUSD and validated before it replaces an old one; anything that did not make it in is named.

- **Rather use:** `export_model` for game engines; `alembic_export` for only baked shapes
- **Needs first:** objects
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** none recorded
- **Check with:** `exchange_check`
- **Proven for:** Bring in and write USD and Alembic scenes

### usd_import

Import a USD file, or only some prims of it, into its own collection, converted to meters and Z up. Pick variants on the way in. The timeline is left alone unless set_timeline. Files that link outside the workspace are refused.

- **Rather use:** `import_model` for glTF, FBX, OBJ
- **Needs first:** USD file
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `exchange_check`
- **Proven for:** Bring in and write USD and Alembic scenes

### usd_info

Look inside a USD file without importing it: up axis, units, fps, frame range, prims, variants, every file it links to, missing files, and problems found by OpenUSD's own validators.

- **Rather use:** `usd_import` for bring it in
- **Needs first:** USD file
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded

### usd_compose

Write a small USD file that puts other files together without copying them: reference or instance assets at positions, stack layers (strongest first), or give an asset a set of variants. Assets in other units or with another up axis are corrected and listed under converted. Links are relative, so the folder can move.

- **Rather use:** `usd_export` for write the scene
- **Needs first:** USD files
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** none recorded
- **Check with:** `usd_info`

### alembic_export

Export baked geometry and cameras to Alembic (.abc), Y up: every frame of simulations, rigs and deformations as plain moving points. No materials or lights. samples_per_frame above 1 keeps curved motion for motion blur.

- **Rather use:** `usd_export` for materials and layers too
- **Needs first:** objects
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** none recorded
- **Check with:** `exchange_check`
- **Proven for:** Bring in and write USD and Alembic scenes

### alembic_import

Import an Alembic file into its own collection. Moving objects keep reading the file, so leave it in place. The timeline is left alone unless set_timeline.

- **Rather use:** `usd_import` for USD
- **Needs first:** .abc file
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `exchange_check`
- **Proven for:** Bring in and write USD and Alembic scenes

### vdb_import

Import smoke, clouds or fire saved as OpenVDB (from Houdini, EmberGen or a library), one file or a numbered sequence, with a lit material that reads the file's own density and flames. The scene keeps reading the files.

- **Rather use:** `gas_sim` for make smoke here; `fog` for even haze
- **Needs first:** .vdb file
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `fluids_info`, `render`

### exchange_check

Measure a USD or Alembic file against the scene: the largest distance in millimeters between each mesh and camera and its copy in the file, on several frames. USD is read with OpenUSD, not Blender's importer. Run it after an export and before sending.

- **Rather use:** `delivery_check` for a delivery folder
- **Needs first:** USD or Alembic file
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded

### view_layers

Split a shot into view layers for compositing: which collections each one shows, holds out or keeps only for bounce light and shadows, material and world overrides, samples, passes, custom AOVs, and light groups so each light can be graded later. Group objects into collections in the same call. With no arguments: report the layers.

- **Rather use:** `scene_use` for a separate shot; `compositor` for put them together
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `describe`
- **Proven for:** Keep one shot's layers apart with view layers

### layers_render

Render view layers with all their passes and light groups to multilayer EXR, one file per frame or per layer and frame, in a named linear color space that is written in the file. Reads the result back: channels, color space, and whether the light groups add up to the picture. The scene's render settings are put back.

- **Rather use:** `render_passes` for one frame, one layer
- **Needs first:** view_layers
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** none recorded
- **Proven for:** Keep one shot's layers apart with view layers; Render view layers for compositing in one call; Put together separate render layers and passes

### color_manage

Set the scene's color management: display, view (AgX, ACES 2.0, ACES 1.3, Filmic, Standard...), look, exposure, gamma, white balance, and the working space (Linear Rec.709, Linear Rec.2020 or ACEScg; existing colors are converted). All or nothing. See color_info for names.

- **Rather use:** `render_settings` for only exposure and contrast
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `color_info`
- **Proven for:** Studio colour: ACES, OCIO and lookup tables

### color_info

Color settings in use and the names on offer: displays with their views, looks, color spaces (camera logs, ACES, displays), from Blender's OpenColorIO config or another studio's config in the workspace.

- **Rather use:** `picture_scopes` for a finished picture
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded

### image_convert

Convert an image or numbered sequence with OpenColorIO: between color spaces (to_space), or through a display and view to a finished picture (view). Optionally apply a client's LUT after converting to the space it expects (to_space). EXR, DPX, TIFF, PNG and JPEG. Tells you which source space it used and why.

- **Rather use:** `surface_tile` for make a texture
- **Needs first:** pictures
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** none recorded
- **Check with:** `picture_scopes`

### lut_export

Bake the scene's look (display, view, look, exposure, gamma) into a 3D .cube LUT, so an editor or grading suite shows the same picture as Blender. Input is a log space. The LUT is read back and compared with what Blender writes; the difference is reported in 8-bit steps.

- **Rather use:** `style_brief` for the look in words
- **Needs first:** color_manage
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** none recorded
- **Check with:** `color_info`
- **Proven for:** Studio colour: ACES, OCIO and lookup tables

### color_config

Make a color folder for a show: an OpenColorIO config with the client's LUTs and CDL grades added as views and looks, set up as a Blender project so scenes saved in it open with those names. Other OpenColorIO tools load ocio/config.ocio. save_scene puts a copy of the current scene in it.

- **Rather use:** `color_manage` for use it
- **Changes:** the scene, and writes files
- **After a crash:** saved at once
- **Example that ran:** none recorded
- **Check with:** `color_info`

### delivery_pack

Copy finished files into deliveries/<name>/v001 (then v002...) with everything the USD files link to, a manifest with checksums, frame rate, units and color spaces, and a README for the person who receives it. Versions are never overwritten. Refuses a USD with missing links.

- **Rather use:** `shot_publish` for a version of the .blend
- **Needs first:** finished files
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** none recorded
- **Check with:** `delivery_check`

### delivery_check

Check a delivery folder against its manifest: changed, missing and extra files. Run it on what you received or before sending.

- **Rather use:** `exchange_check` for the content of a file
- **Needs first:** delivery_pack
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded

## micro

### micro_stage

Set the scale of a microscopic scene and make its camera, lights, background and scale bar. Call it first: field_um is how much world the picture shows from left to right. Call it again to reframe or switch the imaging look; the scale itself is fixed once something is built. Looks: cinematic, sem (electron microscope, grey), fluorescence, brightfield (stained slide), darkfield.

- **Rather use:** `light_rig` for ordinary sizes
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `micro_info`
- **Limits:** Do this first: sizes follow its scale.

### cell_new

One detailed cell as a mesh. animal and plant cells hold a nucleus, organelles and vesicles that never cut each other; red_blood has the measured human shape and volume.

- **Rather use:** `tissue_new` for many cells
- **Needs first:** micro_stage
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `micro_info`

### tissue_new

Up to 3,000 packed cells that share walls the way real tissue does, each with a nucleus. sheet is one layer, block and ball are solid. Growable with micro_grow.

- **Rather use:** `cell_new` for one in detail
- **Needs first:** micro_stage
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `micro_info`

### cell_divide

Animate an egg dividing: the chromosomes line up and part, the neck pinches, the daughters round up and nestle, for 1 to 6 generations (2 to 64 cells). Total volume stays the same on every frame. Makes a collection of keyed objects with shape keys.

- **Rather use:** `micro_grow` for simple growth
- **Needs first:** micro_stage
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `micro_info`

### virus_new

A virus particle. capsid is an icosahedral shell built by the Caspar-Klug rule from h and k, so T = h² + hk + k²; corona is a round envelope with spikes; phage has a shell, a tail and six legs.

- **Rather use:** `cell_new` for cells
- **Needs first:** micro_stage
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `micro_info`

### dna_new

A DNA double helix with real B-form measures (2 nm wide, 0.34 nm per base pair, 10.5 pairs a turn, right-handed) and coloured base pairs: A red, T yellow, G green, C blue. Growable.

- **Rather use:** `crystal_lattice` for crystals
- **Needs first:** micro_stage
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `micro_info`

### crystal_new

A crystal with the true angles of a mineral, or of any cell, symmetry and faces you give. count above 1 makes a cluster; on spreads them over a mesh (inward: true lines a geode). Growable.

- **Rather use:** `snowflake_new` for snow; `crystal_lattice` for its atoms
- **Needs first:** micro_stage
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `micro_info`

### crystal_lattice

The atoms of a real crystal as balls and sticks, at measured positions, up to 12,000 atoms. Use a field_um near 0.003.

- **Rather use:** `crystal_new` for the outside
- **Needs first:** micro_stage
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `micro_info`

### snowflake_new

A snow crystal grown cell by cell from vapour, with six exactly equal arms. Growable: micro_grow replays the growth.

- **Rather use:** `crystal_new` for minerals
- **Needs first:** micro_stage
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `micro_info`

### fibre_new

Threads seen up close. weave and knit cross over and under without touching; yarn is twisted plies; network is a mat of wandering fibres; hair is a scaled shaft. Growable. filaments builds each thread from 7 or 19 finer ones.

- **Rather use:** `branch_new` for branching; `curve_new` for one cable
- **Needs first:** micro_stage
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `micro_info`

### branch_new

A branching tree that fills space: neuron (cell body, dendrites, axon with end bulbs), vessel, mycelium or coral. Every fork keeps the width law of the real thing. Growable from the root out.

- **Rather use:** `prop_new` for trees; `fibre_new` for threads
- **Needs first:** micro_stage
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `micro_info`

### pattern_grow

Grow a reaction-diffusion pattern (Gray-Scott) as colour and relief: on a new sheet or sphere (give name), or on your own mesh (give object, 500 to 150,000 even vertices). With frames it plays as an animation. In place on object: keep a copy if you need the original.

- **Rather use:** `surface_material` for ready patterns
- **Needs first:** mesh object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `micro_info`

### micro_grow

Animate a crystal, cluster, snowflake, tissue, DNA, fibre or branch growing from nothing to its full shape, in the order it really forms. Plays in renders; a GLB gets the shape at the current frame.

- **Rather use:** `cell_divide` for division; `shape_key` for your own change
- **Needs first:** a micro object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `micro_info`

### micro_swarm

Copies of an object, up to 3,000, that share its mesh and move without running into each other: brownian (real diffusion for the size, temperature and thickness of the fluid), flow (through a round tube along X, fastest in the middle), swim (runs and tumbles) or still. Makes a collection.

- **Rather use:** `crowd_new` for people and animals; `scatter` for still copies
- **Needs first:** an object
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `micro_info`

### micro_zoom

Zoom the camera from one field of view to another at a constant rate, up to a million times, with the target held in the middle. Hides the scale bar, whose number would be wrong. Chain shots for a longer zoom.

- **Rather use:** `camera_lens` for a small zoom
- **Needs first:** micro_stage
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `micro_info`

### micro_info

Scale, look, and every micro object with its size in µm, vertices, open edges and whether it can grow; swarms with their counts.

- **Rather use:** `world_report` for big worlds
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded

## studio

### asset_publish

Publish a write-once Blender collection version from a self-contained authoring file. Pack media before publishing.

- **Rather use:** `save_blend` for an ordinary copy; `shot_publish` for a whole shot
- **Needs first:** a scene with only the asset
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** none recorded
- **Check with:** `asset_link`
- **Limits:** A version can never be overwritten.
- **Proven for:** Publish an asset and reuse it by version

### asset_link

Link an exact published asset version into the active scene after checking its manifest and Blender file hash.

- **Rather use:** `import_model` for other file types
- **Needs first:** asset_publish
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `list_objects`
- **Limits:** Read-only until asset_override.
- **Proven for:** Publish an asset and reuse it by version

### asset_override

Create or reuse an editable linked rig hierarchy from a verified studio asset already linked in the active scene. Replaces its linked scene root and returns local armature names for pose_keys. The published asset remains linked and unchanged.

- **Rather use:** `asset_link` for only show it
- **Needs first:** asset_link
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `list_objects`

### shot_publish

Save a write-once Blender shot version and record exact shared asset pins and file checksums. Pack media before publishing.

- **Rather use:** `save_blend` for an ordinary copy
- **Needs first:** shot
- **Changes:** files only, not the scene
- **After a crash:** not repeated, file named
- **Example that ran:** none recorded
- **Limits:** A version can never be overwritten.

## core

### guide

Know-how for artists' jobs: film, camera, light, characters, animation, effects, games, AI video. No topic lists every page; topic reads one. Read the page for a job before starting it. A tool's name gives its card: when to pick it, what it needs, an example, limits.

- **Rather use:** `find_tools` for which tool; `describe` for Blender's own settings
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded
- **Limits:** A tool's name gives its card, a topic gives a page.

### find_tools

Find the right tool from a plain sentence, for example "make the flag wave in the wind". Searches every toolset, on or off, and returns each tool's arguments (* means required) and guide pages worth reading.

- **Rather use:** `guide` for how to do a whole job
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded
- **Limits:** One action per search, in everyday words.

## compact

### run_tool

Run any tool by name. Find the name and its arguments with find_tools first.

- **Needs first:** a tool's name from find_tools
- **Changes:** the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Limits:** Only listed with serve --compact.

## core

### batch

Run up to 64 calls in order. Nested batches are refused before execution. Stops on connection failure and by default on any step error. Atomic mode attempts to restore the scene after a step fails.

- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded
- **Limits:** atomic true puts everything back if one call fails.
- **Proven for:** Run many steps as one, all or nothing

### toolsets

List toolsets, or enable/disable them. Only enabled toolsets are listed, which keeps your context small. Enable one before using its tools.

- **Rather use:** `find_tools` for search all, on or off
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded
- **Limits:** A fixed tool list can't be widened.

### project

The big picture, kept on disk across restarts: brief (title, logline, format, style), characters, locations, shots and assets with status, decisions and to-dos, plus recent steps and restore points. Call get at the start of work and after a break; keep it current with set, upsert and remove instead of relying on memory.

- **Rather use:** `checkpoint` for the scene itself
- **Changes:** nothing in the scene
- **After a crash:** nothing to bring back
- **Example that ran:** none recorded
- **Limits:** Notes only; it changes nothing in the scene.

### checkpoint

Named restore points for the scene (saved in the workspace's private session folder). save before a risky change, restore to go back (restore autosave for the latest automatic save), list, delete. The server also autosaves after changes and brings the scene back by itself if Blender crashes or the client restarts.

- **Rather use:** `save_blend` for a file to keep; `precise_tx` for only CAD parts
- **Changes:** nothing in the scene
- **After a crash:** repeated
- **Example that ran:** none recorded
- **Check with:** `list_objects`
- **Limits:** Saves take longer for big scenes.
- **Proven for:** Save a restore point and go back to it; Go back to an earlier state of the file
