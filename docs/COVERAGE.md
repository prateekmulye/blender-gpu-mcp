# What the tool covers in Blender 5.3.0

This page is written by `scripts/coverage.py` from runs in real Blender. Do not edit it by hand:
`scripts/check.sh` fails if it says anything the runs do not.

| | Proven | In an open pull request | Missing | Total | Proven share |
|---|---|---|---|---|---|
| Professional tasks, by workspace (below) | 296 | 0 | 13 | 309 | 96% |
| Blender's own toolbar buttons | 215 | 0 | 16 | 231 | 93% |
| Blender's own brush types | 80 | 0 | 0 | 80 | 100% |
| Nodes, modifiers, constraints, strips and object types | 719 | 0 | 9 | 728 | 99% |

- The list of buttons, brushes, nodes and operators was read from Blender, not typed by hand. The list of professional
  tasks was written by us, so its share depends on what we thought to list. The other three rows do not.
- A task is proven when a test does it through the server and measures the result in Blender.
- A toolbar button counts when a tool reaches the same result. The tool does not press the button.
- Blender 5.3.0 has 2,552 operators. 1,799 are open to the tool; the rest touch files, scripts, settings or
  windows. Tried once each on a small test scene, 1,091 worked, 357 had nothing to do there, 105 gave an error,
  and 246 did not fit the scene or are refused because they crash Blender when nothing is on screen.

## What an AI can do today

Every professional task is in one of five groups. Only the first two count as proven above.

| Group | Tasks | Meaning |
|---|---|---|
| Existing | 163 | Tools made for this job do it, and a test measured the result. |
| Composable | 133 | It works and was measured, but it is put together from Blender's own operators, settings or nodes (`run_op`, `set_props`, `node_graph`). An AI needs more steps and knows less about what can go wrong. |
| Partial | 5 | Some of the job can be done, or done another way. The tools are named below. |
| Untested | 1 | A tool exists, but this test computer cannot run it. |
| Missing | 7 | Not possible, with the reason. Most are off on purpose. |

## Where it works

Blender can run in the background, with nothing on screen, or with its window open while an artist works in it.

- **Background and window**: the same task was run both ways, and the result was measured both times. No window run fits the tasks as they are now.
- **Background only**: measured with nothing on screen. In an open window it is untested.
- **Fails in a window**: measured in the background, but the same task failed in an open window.
- **Needs a person**: someone can do it by hand in Blender; the tool cannot.
- **Unavailable**: not possible through the tool, with the reason below.
- **Untested**: a tool exists, but no recorded run shows it.

| Workspace | Background and window | Background only | Fails in a window | Needs a person | Unavailable | Untested |
|---|---|---|---|---|---|---|
| Layout | 0 | 26 | 0 | 3 | 0 | 0 |
| Modeling | 0 | 37 | 0 | 0 | 0 | 0 |
| UV Editing | 0 | 13 | 0 | 0 | 0 | 0 |
| Sculpting | 0 | 46 | 0 | 1 | 0 | 0 |
| Texture Paint | 0 | 15 | 0 | 0 | 0 | 0 |
| Shading | 0 | 12 | 0 | 0 | 1 | 0 |
| Animation | 0 | 36 | 0 | 0 | 0 | 0 |
| Rendering | 0 | 13 | 0 | 0 | 1 | 0 |
| Compositing | 0 | 7 | 0 | 0 | 1 | 0 |
| Geometry Nodes | 0 | 7 | 0 | 0 | 1 | 0 |
| Scripting | 0 | 6 | 0 | 0 | 1 | 0 |
| Grease Pencil | 0 | 25 | 0 | 1 | 0 | 0 |
| Video Editing | 0 | 15 | 0 | 0 | 1 | 0 |
| Motion Tracking | 0 | 13 | 0 | 0 | 0 | 0 |
| Masking | 0 | 9 | 0 | 0 | 0 | 0 |
| Physics and hair | 0 | 16 | 0 | 1 | 0 | 1 |
| **All** | **0** | **296** | **0** | **6** | **6** | **1** |

## By workspace

| Workspace | Proven | In a pull request | Missing | Proven share |
|---|---|---|---|---|
| Layout | 26 | 0 | 3 | 90% |
| Modeling | 37 | 0 | 0 | 100% |
| UV Editing | 13 | 0 | 0 | 100% |
| Sculpting | 46 | 0 | 1 | 98% |
| Texture Paint | 15 | 0 | 0 | 100% |
| Shading | 12 | 0 | 1 | 92% |
| Animation | 36 | 0 | 0 | 100% |
| Rendering | 13 | 0 | 1 | 93% |
| Compositing | 7 | 0 | 1 | 88% |
| Geometry Nodes | 7 | 0 | 1 | 88% |
| Scripting | 6 | 0 | 1 | 86% |
| Grease Pencil | 25 | 0 | 1 | 96% |
| Video Editing | 15 | 0 | 1 | 94% |
| Motion Tracking | 13 | 0 | 0 | 100% |
| Masking | 9 | 0 | 0 | 100% |
| Physics and hair | 16 | 0 | 2 | 89% |

### Layout

- [x] Add primitives: cube, spheres, cylinder, cone, plane, torus (`add_primitive`, `mesh_info`; tests/workspaces.py; not tried in a window)
- [x] Add a sphere made of quads (`add_primitive`, `modifier`, `mesh_info`; tests/workspaces.py; not tried in a window)
- [x] Move, rotate and scale by exact numbers (`add_primitive`, `transform`, `mesh_info`; tests/workspaces.py; not tried in a window)
- [x] Stand one object on another (`add_primitive`, `transform`, `mesh_info`; tests/workspaces.py; not tried in a window)
- [x] Line up objects along an axis (`add_primitive`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Scatter positions and turns at random (`add_primitive`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Mirror an object (`add_primitive`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Duplicate, linked or independent (`add_primitive`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Parent objects and keep them in place (`add_primitive`, `run_op`, `transform`, `mesh_info`; tests/workspaces.py; put together; not tried in a window)
- [x] Move an object's origin (`add_primitive`, `set_props`, `run_op`, `mesh_info`; tests/workspaces.py; put together; not tried in a window)
- [x] Apply rotation and scale (`add_primitive`, `transform`, `mesh_info`; tests/workspaces.py; not tried in a window)
- [x] Sort objects into collections and hide a collection (`add_primitive`, `run_op`, `set_props`; tests/workspaces.py; put together; not tried in a window)
- [x] Place many copies of a collection as instances (`add_primitive`, `run_op`, `set_props`; tests/workspaces.py; put together; not tried in a window)
- [x] Hide objects from the view or the render (`add_primitive`, `set_props`; tests/workspaces.py; put together; not tried in a window)
- [x] Lock an object against moving (`add_primitive`, `set_props`; tests/workspaces.py; put together; not tried in a window)
- [x] Rename objects and data (`add_primitive`, `set_props`; tests/workspaces.py; put together; not tried in a window)
- [x] Add cameras and lights and aim them (`add_primitive`, `set_camera`, `light_rig`, `scene_check`; tests/workspaces.py; not tried in a window)
- [x] Join and separate objects (`add_primitive`, `join_objects`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Save a restore point and go back to it (`add_primitive`, `checkpoint`, `delete_object`; tests/workspaces.py; not tried in a window)
- [x] Measure sizes and distances (`add_primitive`, `mesh_info`; tests/workspaces.py; not tried in a window)
- [x] Pick things to work on by rule or name instead of pointing (`add_primitive`, `mesh_edit`, `mesh_info`; tests/workspaces.py; not tried in a window)
- [x] Publish an asset and reuse it by version (`add_primitive`, `run_op`, `save_blend`, `asset_publish`, `asset_link`; tests/workspaces.py; put together; not tried in a window)
- [x] Scatter thousands of objects by rule, with no overlaps (`scatter`; tests/worlds.py; not tried in a window)
- [x] Build cities, roads and terrain (`terrain_new`, `city_new`, `road_new`; tests/worlds.py; not tried in a window)
- [x] Keep one shot's layers apart with view layers (`view_layers`, `layers_render`; tests/interchange.py; not tried in a window)
- [x] Bring in and write USD and Alembic scenes (`usd_export`, `usd_import`, `alembic_export`, `alembic_import`; tests/interchange.py; not tried in a window)
- [ ] **Missing:** Draw notes over the view. Notes are for people pointing at things on screen. An AI model writes notes with the project tool instead.
- [ ] **Partial:** Browse and drag assets from Blender's asset library. Asset operators load other .blend files, so they are off. asset_publish and asset_link cover a studio's own assets. (`asset_publish`, `asset_link`)
- [ ] **Partial:** Arrange windows, panels and viewport shading. The tool has no screen. scene_check and render show the scene instead. (`scene_check`, `render`)

### Modeling

- [x] Add primitives inside edit mode (`add_primitive`, `mesh_info`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Move, rotate and scale faces, edges and points (`add_primitive`, `mesh_edit`, `mesh_info`; tests/workspaces.py; not tried in a window)
- [x] Extrude faces along their normals, together or one by one (`add_primitive`, `mesh_edit`, `mesh_info`; tests/workspaces.py; not tried in a window)
- [x] Extrude and clean up the walls in between (manifold) (`add_primitive`, `mesh_edit`, `run_op`, `mesh_info`; tests/workspaces.py; put together; not tried in a window)
- [x] Inset faces (`add_primitive`, `mesh_edit`, `mesh_info`; tests/workspaces.py; not tried in a window)
- [x] Bevel edges and points (`add_primitive`, `mesh_edit`, `mesh_info`; tests/workspaces.py; not tried in a window)
- [x] Cut loops around a shape (`add_primitive`, `mesh_edit`, `mesh_info`; tests/workspaces.py; not tried in a window)
- [x] Add loops on both sides of an edge (`add_primitive`, `mesh_edit`, `mesh_info`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Cut a straight line through a shape (`add_primitive`, `mesh_edit`, `mesh_info`; tests/workspaces.py; not tried in a window)
- [x] Cut any drawn outline into a surface (`add_primitive`, `transform`, `join_objects`, `mesh_edit`, `run_op`, `mesh_info`; tests/workspaces.py; put together; not tried in a window)
- [x] Slide edges and points along the surface (`add_primitive`, `mesh_edit`, `run_op`, `mesh_info`; tests/workspaces.py; put together; not tried in a window)
- [x] Spin a profile into a turned shape (`mesh_from_data`, `mesh_edit`, `mesh_info`; tests/workspaces.py; not tried in a window)
- [x] Rip a mesh open (`add_primitive`, `mesh_edit`, `mesh_info`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Shear (`add_primitive`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Pull points into a ball (`add_primitive`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Roughen with random offsets (`add_primitive`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Shrink or fatten along normals (`add_primitive`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Push or pull towards the middle (`add_primitive`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Smooth a shape (`add_primitive`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Build a surface point by point (retopology) (`mesh_from_data`, `modifier`, `mesh_info`; tests/workspaces.py; not tried in a window)
- [x] Bridge, fill and grid-fill holes (`add_primitive`, `mesh_edit`, `run_op`, `mesh_info`; tests/workspaces.py; put together; not tried in a window)
- [x] Cut, join and intersect solids (`add_primitive`, `transform`, `boolean`, `mesh_info`; tests/workspaces.py; not tried in a window)
- [x] Find and fix bad geometry (`mesh_from_data`, `mesh_edit`, `mesh_info`; tests/workspaces.py; not tried in a window)
- [x] Stack modifiers without changing the mesh (`add_primitive`, `modifier`, `mesh_info`; tests/workspaces.py; not tried in a window)
- [x] Wrap a clean mesh over a dense one (`add_primitive`, `modifier`, `mesh_info`; tests/workspaces.py; not tried in a window)
- [x] Set creases, bevel weights, sharp edges and custom normals (`add_primitive`, `run_op`, `modifier`, `mesh_info`; tests/workspaces.py; put together; not tried in a window)
- [x] Draw and extend curves (`curve_new`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Move, rotate, scale and shear curve points (`curve_new`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Set curve thickness and twist (`curve_new`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Edit NURBS surfaces (`run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Model with metaballs that melt together (`run_op`, `set_props`, `convert`; tests/workspaces.py; put together; not tried in a window)
- [x] Bend a shape with a lattice cage (`add_primitive`, `run_op`, `set_props`, `modifier`; tests/workspaces.py; put together; not tried in a window)
- [x] Edit point clouds (`run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Write and shape 3D text (`text_new`, `convert`, `mesh_info`; tests/workspaces.py; not tried in a window)
- [x] Remesh and retopologize to clean quads (`add_primitive`, `sculpt_prepare`, `mesh_info`; tests/workspaces.py; not tried in a window)
- [x] Make low-poly versions at a triangle budget (`add_primitive`, `sculpt_lowpoly`, `mesh_info`; tests/workspaces.py; not tried in a window)
- [x] Hard-surface CAD parts with exact edges (`precise_model`, `precise_inspect`, `precise_place`; tests/precise_check.py; not tried in a window)

### UV Editing

- [x] Unwrap along seams (`add_primitive`, `mesh_edit`, `uv_unwrap`, `uv_info`; tests/workspaces.py; not tried in a window)
- [x] Unwrap automatically and pack (`add_primitive`, `uv_unwrap`, `uv_info`; tests/workspaces.py; not tried in a window)
- [x] Project from a cube, cylinder, sphere or lightmap (`add_primitive`, `uv_unwrap`; tests/workspaces.py; not tried in a window)
- [x] Move, rotate and scale UVs (`add_primitive`, `uv_unwrap`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Relax stretched UVs (`add_primitive`, `uv_unwrap`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Pin, align, straighten and weld UVs (`add_primitive`, `uv_unwrap`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Make every island the same texel density (`add_primitive`, `uv_unwrap`, `uv_info`; tests/workspaces.py; not tried in a window)
- [x] Check stretching with a checker picture (`add_primitive`, `uv_unwrap`, `uv_checker`, `set_camera`, `set_world`, `render`; tests/workspaces.py; not tried in a window)
- [x] Keep several UV maps on one mesh (`add_primitive`, `uv_unwrap`; tests/workspaces.py; not tried in a window)
- [x] Tear UV islands apart (`run_op`, `uv_brush`; tests/workspaces.py; put together; not tried in a window)
- [x] Push, pinch and relax UVs with a brush (`run_op`, `uv_brush`; tests/workspaces.py; put together; not tried in a window)
- [x] Spread islands over several tiles (UDIM) (`add_primitive`, `uv_unwrap`, `udim_layout`; tests/workspaces.py; not tried in a window)
- [x] Tile pictures without visible seams (`surface_tile`; tests/surface.py; not tried in a window)

### Sculpting

- [x] Sculpt with the draw brush (`add_primitive`, `sculpt_prepare`, `mesh_info`, `sculpt_stroke`; tests/workspaces.py; not tried in a window)
- [x] Sculpt with the clay brush (`add_primitive`, `sculpt_prepare`, `mesh_info`, `sculpt_stroke`; tests/workspaces.py; not tried in a window)
- [x] Sculpt with the inflate brush (`add_primitive`, `sculpt_prepare`, `mesh_info`, `sculpt_stroke`; tests/workspaces.py; not tried in a window)
- [x] Sculpt with the smooth brush (`add_primitive`, `sculpt_prepare`, `sculpt_stroke`, `mesh_info`; tests/workspaces.py; not tried in a window)
- [x] Sculpt with the flatten brush (`add_primitive`, `sculpt_prepare`, `sculpt_stroke`, `mesh_info`; tests/workspaces.py; not tried in a window)
- [x] Sculpt with the pinch brush (`add_primitive`, `sculpt_prepare`, `mesh_info`, `sculpt_stroke`; tests/workspaces.py; not tried in a window)
- [x] Sculpt with the crease brush (`add_primitive`, `sculpt_prepare`, `mesh_info`, `sculpt_stroke`; tests/workspaces.py; not tried in a window)
- [x] Sculpt with the grab brush (`add_primitive`, `sculpt_prepare`, `mesh_info`, `sculpt_stroke`; tests/workspaces.py; not tried in a window)
- [x] Sculpt both sides at once (`add_primitive`, `sculpt_prepare`, `sculpt_stroke`, `mesh_info`; tests/workspaces.py; not tried in a window)
- [x] Move, rotate and scale while sculpting (`add_primitive`, `sculpt_prepare`, `transform`, `mesh_info`; tests/workspaces.py; not tried in a window)
- [x] Filter the whole surface: inflate, smooth, relax, sharpen, noise (`add_primitive`, `sculpt_prepare`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Mask by dents, flood fill, grow and blur the mask (`add_primitive`, `sculpt_prepare`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Split the surface into face sets (`add_primitive`, `sculpt_prepare`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Mirror a sculpt onto the other side (`add_primitive`, `sculpt_prepare`, `sculpt_stroke`, `run_op`, `mesh_info`; tests/workspaces.py; put together; not tried in a window)
- [x] Rebuild an even mesh for more detail (`add_primitive`, `sculpt_prepare`, `mesh_info`; tests/workspaces.py; not tried in a window)
- [x] Work in levels of detail (multires) (`add_primitive`, `modifier`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Add procedural skin, rock or fabric detail (`add_primitive`, `sculpt_prepare`, `sculpt_detail`; tests/workspaces.py; not tried in a window)
- [x] Add base shapes to a sculpt (`add_primitive`, `sculpt_prepare`, `join_objects`, `mesh_info`; tests/workspaces.py; not tried in a window)
- [x] Bake sculpted detail into a normal map (`add_primitive`, `sculpt_prepare`, `sculpt_lowpoly`, `bake_normals`; tests/workspaces.py; not tried in a window)
- [x] Build up clay in strips (`add_primitive`, `brush_stroke`; tests/workspaces.py; not tried in a window)
- [x] Push clay like a thumb (`add_primitive`, `brush_stroke`; tests/workspaces.py; not tried in a window)
- [x] Swell a rounded ridge (`add_primitive`, `brush_stroke`; tests/workspaces.py; not tried in a window)
- [x] Raise an even layer (`add_primitive`, `brush_stroke`; tests/workspaces.py; not tried in a window)
- [x] Cut a sharp groove (`add_primitive`, `brush_stroke`; tests/workspaces.py; not tried in a window)
- [x] Scrape two flat sides with an edge between (`add_primitive`, `brush_stroke`; tests/workspaces.py; not tried in a window)
- [x] Pull out a horn or tentacle (`add_primitive`, `brush_stroke`; tests/workspaces.py; not tried in a window)
- [x] Smudge the surface with a thumb (`add_primitive`, `brush_stroke`; tests/workspaces.py; not tried in a window)
- [x] Nudge the surface sideways (`add_primitive`, `brush_stroke`; tests/workspaces.py; not tried in a window)
- [x] Pull as if it were rubber (`add_primitive`, `brush_stroke`; tests/workspaces.py; not tried in a window)
- [x] Bend a limb around a joint (`add_primitive`, `brush_stroke`; tests/workspaces.py; not tried in a window)
- [x] Twist a part around (`add_primitive`, `brush_stroke`; tests/workspaces.py; not tried in a window)
- [x] Drag a surface like cloth, with folds (`add_primitive`, `brush_stroke`; tests/workspaces.py; not tried in a window)
- [x] Slide points along the surface and keep the shape (`add_primitive`, `brush_stroke`; tests/workspaces.py; not tried in a window)
- [x] Bend the open edge of a sheet (`run_op`, `brush_stroke`; tests/workspaces.py; put together; not tried in a window)
- [x] Paint a mask that protects parts, and erase it (`add_primitive`, `brush_stroke`; tests/workspaces.py; not tried in a window)
- [x] Paint groups of faces (face sets) (`add_primitive`, `brush_stroke`; tests/workspaces.py; not tried in a window)
- [x] Paint, blur and smear colour while sculpting (`add_primitive`, `brush_stroke`; tests/workspaces.py; not tried in a window)
- [x] Add and remove detail only where you brush (`add_primitive`, `mesh_info`, `brush_stroke`; tests/workspaces.py; not tried in a window)
- [x] Press a sculpt onto another object (`add_primitive`, `brush_stroke`; tests/workspaces.py; not tried in a window)
- [x] Smear and wipe off fine detail in a multires sculpt (`add_primitive`, `modifier`, `run_op`, `mesh_info`, `brush_stroke`; tests/workspaces.py; put together; not tried in a window)
- [x] Mask, group, hide and cut away with a box (`add_primitive`, `brush_shape`, `mesh_info`; tests/workspaces.py; not tried in a window)
- [x] Mask, group, hide and cut away with a lasso (`add_primitive`, `brush_shape`, `mesh_info`; tests/workspaces.py; not tried in a window)
- [x] Mask, group, hide and cut away with a polygon (`add_primitive`, `brush_shape`, `mesh_info`; tests/workspaces.py; not tried in a window)
- [x] Mask, group, hide and cut away with a line (`add_primitive`, `brush_shape`, `mesh_info`; tests/workspaces.py; not tried in a window)
- [x] Flatten everything beyond a line (`add_primitive`, `brush_shape`, `mesh_info`; tests/workspaces.py; not tried in a window)
- [x] Change the colours of the whole sculpt, and mask one colour (`add_primitive`, `brush_stroke`, `sculpt_filter`; tests/workspaces.py; not tried in a window)
- [ ] **Partial:** Let the whole sculpt fall or swell like cloth in one go. Blender only runs its cloth filter under a moving mouse. The cloth brushes and the cloth tool do work. (`sculpt_stroke`, `cloth`)

### Texture Paint

- [x] Fill a mesh with vertex colour (`add_primitive`, `run_op`, `set_props`; tests/workspaces.py; put together; not tried in a window)
- [x] Darken dents and corners with vertex colour (`add_primitive`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Smooth, invert and correct vertex colour (`add_primitive`, `run_op`, `set_props`; tests/workspaces.py; put together; not tried in a window)
- [x] Bake a material's look into a picture on the model (`add_primitive`, `bake_normals`; tests/workspaces.py; not tried in a window)
- [x] Use a picture as a texture on a model (`add_primitive`, `set_camera`, `render`, `uv_unwrap`, `uv_checker`; tests/workspaces.py; not tried in a window)
- [x] Paint, fill and erase on the model (`run_op`, `paint_canvas`, `brush_stroke`; tests/workspaces.py; put together; not tried in a window)
- [x] Soften, smear and clone paint on the model (`run_op`, `paint_canvas`, `brush_stroke`; tests/workspaces.py; put together; not tried in a window)
- [x] Paint through a stencil, and paint the stencil itself (`run_op`, `paint_canvas`, `brush_stroke`; tests/workspaces.py; put together; not tried in a window)
- [x] Paint in layers with opacity and blending (`run_op`, `paint_canvas`, `brush_stroke`, `set_props`, `set_camera`, `set_world`, `render`; tests/workspaces.py; put together; not tried in a window)
- [x] Paint with a texture and a shaped brush (`run_op`, `paint_canvas`, `brush_stroke`; tests/workspaces.py; put together; not tried in a window)
- [x] Paint one stroke across several UDIM tiles (`add_primitive`, `uv_unwrap`, `udim_layout`, `paint_canvas`, `brush_stroke`; tests/workspaces.py; not tried in a window)
- [x] Paint and smear vertex colour with a brush (`run_op`, `brush_stroke`; tests/workspaces.py; put together; not tried in a window)
- [x] Paint a model by projecting pictures from an image model (`surface_views`, `surface_project`; tests/surface.py; not tried in a window)
- [x] Add wear, dirt and growth in layers (`surface_material`; tests/surface.py; not tried in a window)
- [x] Bake every map a game engine needs (`surface_bake`; tests/surface.py; not tried in a window)

### Shading

- [x] Make metal, glass, skin, cloth and glowing materials (`add_primitive`, `set_material`, `set_props`; tests/workspaces.py; put together; not tried in a window)
- [x] Build a node material from scratch (`add_primitive`, `node_graph`; tests/workspaces.py; put together; not tried in a window)
- [x] Cut and mute links and nodes (`add_primitive`, `set_material`, `set_props`, `node_graph`; tests/workspaces.py; put together; not tried in a window)
- [x] Group nodes and reuse the group (`add_primitive`, `set_material`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Give parts of one mesh different materials (`add_primitive`, `set_material`, `run_op`, `set_props`, `mesh_edit`; tests/workspaces.py; put together; not tried in a window)
- [x] Light a scene with a picture of the sky, a physical sky or a colour (`world_sky`; tests/workspaces.py; not tried in a window)
- [x] Shape light with nodes, colour temperature and light linking (`add_primitive`, `add_light`, `set_props`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Displace and bump surfaces (`add_primitive`, `node_graph`, `set_props`; tests/workspaces.py; put together; not tried in a window)
- [x] Fill a space with fog or smoke shading (`add_primitive`, `node_graph`, `run_op`, `set_props`, `set_camera`, `set_world`, `render`; tests/workspaces.py; put together; not tried in a window)
- [x] Animate a material (`add_primitive`, `set_material`, `animate`, `set_props`; tests/workspaces.py; put together; not tried in a window)
- [x] Show a picture or numbered pictures on a surface (`show_picture`, `set_camera`, `set_props`, `render`; tests/workspaces.py; put together; not tried in a window)
- [x] Ready-made layered materials: rust, moss, snow, dust (`surface_material`; tests/surface.py; not tried in a window)
- [ ] **Missing:** Write shaders in code (OSL). Off on purpose: script nodes run code.

### Animation

- [x] Key any setting and choose how it moves (`add_primitive`, `keyframe`, `set_props`, `animate`, `anim_info`; tests/workspaces.py; put together; not tried in a window)
- [x] Reshape motion in the graph editor: ease, smooth, clean, flip (`add_primitive`, `keyframe`, `run_op`, `set_props`; tests/workspaces.py; put together; not tried in a window)
- [x] Turn a curve into keys on every frame and back (`add_primitive`, `keyframe`, `run_op`, `anim_info`, `set_props`; tests/workspaces.py; put together; not tried in a window)
- [x] Retime and copy keys in the dope sheet (`add_primitive`, `keyframe`, `run_op`, `set_props`; tests/workspaces.py; put together; not tried in a window)
- [x] Loop, add noise and other curve modifiers (`add_primitive`, `keyframe`, `run_op`, `set_props`; tests/workspaces.py; put together; not tried in a window)
- [x] Layer and blend whole actions (NLA) (`add_primitive`, `keyframe`, `nla_strip`, `set_props`; tests/workspaces.py; put together; not tried in a window)
- [x] Set breakdowns, push and relax a pose in between keys (`armature_new`, `pose_keys`, `set_props`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Set breakdowns, push and relax objects (`add_primitive`, `keyframe`, `set_props`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Pose bones: move, rotate, scale (`armature_new`, `pose_keys`; tests/workspaces.py; not tried in a window)
- [x] Build a skeleton: add, extrude, roll and mirror bones (`armature_new`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Move, rotate, scale and shear bones at rest (`armature_new`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Set bone thickness and envelopes (`armature_new`, `set_props`; tests/workspaces.py; put together; not tried in a window)
- [x] Skin a mesh to a skeleton (`armature_new`, `add_primitive`, `transform`, `mesh_edit`, `rig_bind`, `mesh_info`, `pose_keys`, `scene_check`; tests/workspaces.py; not tried in a window)
- [x] Set and blend bone weights: fill, gradient, smooth, normalize, mirror (`add_primitive`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Reach with IK and other constraints (`armature_new`, `run_op`, `constraint`, `bake_anim`; tests/workspaces.py; put together; not tried in a window)
- [x] Follow a path, look at a target, stick to a surface (`add_primitive`, `curve_new`, `constraint`, `set_props`; tests/workspaces.py; put together; not tried in a window)
- [x] Make face shapes and drive them with keys (`add_primitive`, `shape_key`, `animate`, `set_props`; tests/workspaces.py; put together; not tried in a window)
- [x] Bake constraints and physics into plain keys (`add_primitive`, `keyframe`, `constraint`, `bake_anim`, `set_props`; tests/workspaces.py; put together; not tried in a window)
- [x] Mark beats and switch cameras on the timeline (`run_op`, `markers`, `vse_info`; tests/workspaces.py; put together; not tried in a window)
- [x] Show motion paths (`add_primitive`, `keyframe`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Drive one setting with others (drivers), with no formula (`add_primitive`, `driver`, `transform`, `bake_anim`; tests/workspaces.py; not tried in a window)
- [x] Keep and apply a library of poses (`armature_new`, `set_props`, `pose_library`; tests/workspaces.py; put together; not tried in a window)
- [x] Build a full control rig in one step (`biped_new`, `control_rig`, `control_keys`, `rig_info`, `rig_switch`; tests/workspaces.py; not tried in a window)
- [x] Build an animal rig with Rigify (`rigify_rig`; tests/workspaces.py; not tried in a window)
- [x] Edit a recorded or made clip by hand on the controls (`biped_new`, `control_rig`, `gait_cycle`, `rig_transfer`, `control_keys`; tests/workspaces.py; not tried in a window)
- [x] Paint, smear and fade bone weights with a brush (`run_op`, `brush_stroke`, `brush_shape`; tests/workspaces.py; put together; not tried in a window)
- [x] Make a finished motion slower or faster, and move it in time (`add_primitive`, `keyframe`, `set_props`, `edit_keys`; tests/workspaces.py; put together; not tried in a window)
- [x] Delete or copy some keys of a motion and keep the rest (`add_primitive`, `keyframe`, `edit_keys`, `set_props`; tests/workspaces.py; put together; not tried in a window)
- [x] Go to one frame and leave the range as it is (`set_timeline`; tests/workspaces.py; not tried in a window)
- [x] Move keys with sound (`sound_keys`; tests/effects_blender.py; not tried in a window)
- [x] Animate crowds, herds and flocks (`crowd_cast`, `crowd_new`; tests/crowd_blender.py; not tried in a window)
- [x] Bring motion capture onto a character (`motion_import`; tests/motion.py; not tried in a window)
- [x] Walk and run cycles with planted feet (`gait_cycle`; tests/motion.py; not tried in a window)
- [x] Lip sync and facial expressions (`lip_sync`, `face_keys`; tests/motion.py; not tried in a window)
- [x] Walk a character along a path without sliding feet (`walk_path`; tests/motion.py; not tried in a window)
- [x] Make a character look at something with eyes, head and body (`look_at`; tests/motion.py; not tried in a window)

### Rendering

- [x] Render a still with each engine (`add_primitive`, `set_camera`, `light_rig`, `render`; tests/workspaces.py; not tried in a window)
- [x] Render an animation to pictures and to video (`add_primitive`, `keyframe`, `set_camera`, `render_animation`; tests/workspaces.py; not tried in a window)
- [x] Render passes for a compositor (EXR, cryptomatte) (`add_primitive`, `set_camera`, `light_rig`, `render_passes`; tests/workspaces.py; not tried in a window)
- [x] Aim cameras: lens, depth of field, shift, orthographic, panorama (`add_primitive`, `set_camera`, `light_rig`, `camera_lens`; tests/workspaces.py; not tried in a window)
- [x] Set quality: samples, bounces, denoise, motion blur, exposure and view (`add_primitive`, `set_camera`, `light_rig`, `render_settings`, `set_props`; tests/workspaces.py; put together; not tried in a window)
- [x] Render only part of the frame, or with a see-through background (`add_primitive`, `set_camera`, `light_rig`, `set_props`, `render`; tests/workspaces.py; put together; not tried in a window)
- [x] Draw outlines on a render (Freestyle and Line Art) (`add_primitive`, `set_camera`, `light_rig`, `gp_new`, `gp_modifier`, `set_props`, `render`, `gp_info`; tests/workspaces.py; put together; not tried in a window)
- [x] Split a scene into view layers (`add_primitive`, `set_camera`, `light_rig`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Hide things from the camera, shadows or reflections (`add_primitive`, `set_camera`, `light_rig`, `set_props`; tests/workspaces.py; put together; not tried in a window)
- [x] Turntable of a model (`add_primitive`, `set_camera`, `light_rig`, `turntable`, `set_props`; tests/workspaces.py; put together; not tried in a window)
- [x] Two-eye (stereo) rendering (`add_primitive`, `set_camera`, `light_rig`, `set_props`, `render`; tests/workspaces.py; put together; not tried in a window)
- [x] Render view layers for compositing in one call (`layers_render`; tests/interchange.py; not tried in a window)
- [x] Studio colour: ACES, OCIO and lookup tables (`color_manage`, `lut_export`; tests/interchange.py; not tried in a window)
- [ ] **Missing:** Send a render to a farm or another computer. The tool has no network code on purpose.

### Compositing

- [x] Finish a picture: glow, colour, vignette, lens, blur, sharpen, denoise (`add_primitive`, `set_camera`, `light_rig`, `compositor`, `render`; tests/workspaces.py; not tried in a window)
- [x] Build a compositing graph node by node (`add_primitive`, `set_camera`, `light_rig`, `render`, `compositor`, `node_graph`; tests/workspaces.py; put together; not tried in a window)
- [x] Group compositing nodes and reuse them (`node_graph`; tests/workspaces.py; put together; not tried in a window)
- [x] Key a green screen (`compositor`; tests/e2e.py; not tried in a window)
- [x] Put a render over filmed footage (`compositor`, `clip_load`; tests/e2e.py; not tried in a window)
- [x] Cut out with a mask (`compositor`, `mask`; tests/e2e.py; not tried in a window)
- [x] Put together separate render layers and passes (`layers_render`; tests/interchange.py; not tried in a window)
- [ ] **Missing:** Write files from inside a compositing graph. Off on purpose: the render tools write the files, and only inside the project folder.

### Geometry Nodes

- [x] Build a node tree and put it on an object (`add_primitive`, `node_graph`, `modifier`, `convert`, `mesh_info`; tests/workspaces.py; put together; not tried in a window)
- [x] Scatter copies over a surface (`add_primitive`, `node_graph`, `modifier`, `convert`, `mesh_info`; tests/workspaces.py; put together; not tried in a window)
- [x] Run a simulation inside a node tree (`add_primitive`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Repeat a step many times inside a node tree (`add_primitive`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Give each copy of a node effect its own settings, and animate them (`add_primitive`, `node_graph`, `modifier`, `animate`, `set_props`; tests/workspaces.py; put together; not tried in a window)
- [x] Bake a node effect into plain geometry (`add_primitive`, `modifier`, `convert`, `mesh_info`; tests/workspaces.py; not tried in a window)
- [x] Use every geometry node Blender has, except the seven that read files (`node_graph`; tests/blender_parts.py; put together; not tried in a window)
- [ ] **Missing:** Read files from a node tree. Off on purpose: the import nodes would read outside the project folder.

### Scripting

- [x] Read and change any setting in the file (`add_primitive`, `set_props`; tests/workspaces.py; put together; not tried in a window)
- [x] Look up what an operator or a node does and takes (; tests/workspaces.py; not tried in a window)
- [x] Run many steps as one, all or nothing (`batch`; tests/workspaces.py; not tried in a window)
- [x] Build a mesh from numbers (`mesh_from_data`, `mesh_info`; tests/workspaces.py; not tried in a window)
- [x] Go back to an earlier state of the file (`add_primitive`, `checkpoint`, `delete_object`; tests/workspaces.py; not tried in a window)
- [x] Keep your own data on objects (custom properties) (`add_primitive`, `custom_props`, `animate`, `set_props`; tests/workspaces.py; put together; not tried in a window)
- [ ] **Missing:** Write and run Python. Off on purpose: no tool runs code a model wrote. Settings, operators and nodes are open instead.

### Grease Pencil

- [x] Draw lines, boxes, circles, arcs and many-sided shapes (`gp_new`, `gp_draw`, `gp_info`; tests/workspaces.py; not tried in a window)
- [x] Colour and fill drawings (`gp_new`, `gp_material`, `gp_draw`; tests/workspaces.py; not tried in a window)
- [x] Work in layers: order, opacity, blend, tint, hide, lights (`gp_new`, `gp_draw`, `gp_layer`, `gp_info`; tests/workspaces.py; not tried in a window)
- [x] Animate frame by frame: copy, move, delete, clear (`gp_new`, `gp_draw`, `gp_info`, `gp_frames`; tests/workspaces.py; not tried in a window)
- [x] Edit drawn points: move, rotate, scale, shear, round off, width (`gp_new`, `gp_draw`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Smooth, simplify, split, join and reorder strokes (`gp_new`, `gp_draw`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Fill in the drawings between two key drawings (`gp_new`, `gp_draw`, `set_props`, `run_op`, `gp_info`; tests/workspaces.py; put together; not tried in a window)
- [x] Delete strokes and redraw a frame (`gp_new`, `gp_draw`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Add effects: build, noise, outline, dash, thickness, mirror, array, line art (`gp_new`, `gp_draw`, `gp_modifier`; tests/workspaces.py; not tried in a window)
- [x] Turn a picture or a model into a drawing, and a drawing into curves or mesh (`add_primitive`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Recolour whole strokes (`gp_new`, `gp_draw`, `set_props`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Bind a drawing to a skeleton with weights (`gp_new`, `gp_draw`, `armature_new`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Grab part of a line and pull it (`gp_new`, `gp_material`, `gp_draw`, `brush_stroke`; tests/workspaces.py; not tried in a window)
- [x] Push lines along the stroke (`gp_new`, `gp_material`, `gp_draw`, `brush_stroke`; tests/workspaces.py; not tried in a window)
- [x] Pinch lines together (`gp_new`, `gp_material`, `gp_draw`, `brush_stroke`; tests/workspaces.py; not tried in a window)
- [x] Twist lines around a point (`gp_new`, `gp_material`, `gp_draw`, `brush_stroke`; tests/workspaces.py; not tried in a window)
- [x] Shake lines at random (`gp_new`, `gp_material`, `gp_draw`, `brush_stroke`; tests/workspaces.py; not tried in a window)
- [x] Smooth a shaky line with a brush (`gp_new`, `gp_draw`, `brush_stroke`; tests/workspaces.py; not tried in a window)
- [x] Thicken lines and strengthen their ink with a brush (`gp_new`, `gp_material`, `gp_draw`, `brush_stroke`; tests/workspaces.py; not tried in a window)
- [x] Stamp copies of a drawing with a brush (`gp_new`, `gp_material`, `gp_draw`, `brush_stroke`; tests/workspaces.py; not tried in a window)
- [x] Paint, replace, blur, average and smear colour along lines (`gp_new`, `gp_material`, `gp_draw`, `brush_stroke`; tests/workspaces.py; not tried in a window)
- [x] Paint, blur, average and smear weights along lines (`gp_new`, `gp_material`, `gp_draw`, `brush_stroke`; tests/workspaces.py; not tried in a window)
- [x] Rub out part of a line (`gp_new`, `gp_material`, `gp_draw`, `brush_stroke`, `brush_shape`; tests/workspaces.py; not tried in a window)
- [x] Trim or carve lines where they cross (`gp_new`, `gp_draw`, `brush_shape`; tests/workspaces.py; not tried in a window)
- [x] Turn and place a fill's texture along a line (`gp_new`, `gp_material`, `gp_draw`, `brush_shape`; tests/workspaces.py; not tried in a window)
- [ ] **Missing:** Bend drawings, and edit curve handles with the pen. These need a mouse drag; no tool stands in for one yet.

### Video Editing

- [x] Lay movies, pictures, sound, titles and colour on a timeline (`add_primitive`, `keyframe`, `set_camera`, `render_animation`, `strip_add`, `vse_info`; tests/workspaces.py; not tried in a window)
- [x] Cut, trim, move and slip clips (`strip_add`, `strip_split`, `vse_info`, `run_op`, `strip_edit`; tests/workspaces.py; put together; not tried in a window)
- [x] Move, scale and turn a picture in the frame (`strip_add`, `strip_edit`; tests/workspaces.py; not tried in a window)
- [x] Fade, cross-dissolve and wipe between clips (`strip_add`, `transition`, `strip_edit`, `vse_info`; tests/workspaces.py; not tried in a window)
- [x] Grade clips: brightness, balance, curves, hue, mask (`strip_add`, `strip_edit`; tests/workspaces.py; not tried in a window)
- [x] Change clip speed, play backwards (`strip_add`, `set_props`, `strip_edit`; tests/workspaces.py; put together; not tried in a window)
- [x] Mix sound: volume, pan, fades, equaliser, echo, pitch (`strip_add`, `strip_edit`; tests/workspaces.py; not tried in a window)
- [x] Cut between cameras filming at once (multicam) (`strip_add`, `set_props`, `render`; tests/workspaces.py; put together; not tried in a window)
- [x] Nest clips in a group and cut 3D scenes together (`strip_add`, `run_op`, `vse_info`, `scene_use`; tests/workspaces.py; put together; not tried in a window)
- [x] Export the edit as a film with sound (`strip_add`, `render_animation`; tests/workspaces.py; not tried in a window)
- [x] Board a story and time it as an animatic (`storyboard`; tests/e2e.py; not tried in a window)
- [x] Move a cut to and from other editing programs as OpenTimelineIO (`strip_add`, `strip_edit`, `transition`, `markers`, `edit_export`, `render_animation`, `edit_import`, `vse_info`; tests/workspaces.py; not tried in a window)
- [x] Move a cut to and from other editing programs as an EDL (`set_props`, `strip_add`, `strip_edit`, `transition`, `markers`, `edit_export`, `render_animation`, `edit_import`, `vse_info`; tests/workspaces.py; put together; not tried in a window)
- [x] Find out what changed between the edit and a timeline file (`strip_add`, `strip_edit`, `transition`, `markers`, `edit_export`, `edit_check`, `edit_info`; tests/workspaces.py; not tried in a window)
- [x] Write captions and subtitle files (`subtitles_import`, `vse_info`, `subtitles_export`; tests/workspaces.py; not tried in a window)
- [ ] **Partial:** Swap the edit with other editing programs as AAF. Not built. AAF is a closed binary format that Blender has no reader for. Avid also takes the OTIO and EDL files. (`edit_export`, `edit_import`)

### Motion Tracking

- [x] Load filmed footage (`clip_load`; tests/e2e.py; not tried in a window)
- [x] Find and follow points in footage (`track_features`, `track_info`; tests/e2e.py; not tried in a window)
- [x] Throw out bad tracks (`clean_tracks`; tests/e2e.py; not tried in a window)
- [x] Work out how the real camera moved (`solve_camera`; tests/e2e.py; not tried in a window)
- [x] Pin an object to a tracked point (`track_to_empty`; tests/e2e.py; not tried in a window)
- [x] Place, move and lock markers by hand (`add_primitive`, `uv_unwrap`, `uv_checker`, `world_sky`, `set_camera`, `keyframe`, `render_animation`, `clip_load`, `track_features`, `set_props`; tests/workspaces.py; put together; not tried in a window)
- [x] Track a flat surface to replace a screen or sign (`clip_load`, `track_features`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Fix lens distortion (`clip_load`, `set_props`, `node_graph`; tests/workspaces.py; put together; not tried in a window)
- [x] Steady shaky footage (`clip_load`, `track_features`, `run_op`, `set_props`; tests/workspaces.py; put together; not tried in a window)
- [x] Match a scene to the camera: floor, scale and direction (`clip_load`, `track_features`, `solve_camera`, `run_op`, `set_props`; tests/workspaces.py; put together; not tried in a window)
- [x] Follow a moving object's position and turning in footage (`track_features`, `solve_object`; tests/footage.py; not tried in a window)
- [x] Follow a moving object while the camera moves too (`track_features`, `solve_camera`, `solve_object`; tests/footage.py; not tried in a window)
- [x] Bring in the motion of filmed people from a capture file (BVH or FBX) (`motion_import`; tests/motion_blender.py; not tried in a window)

### Masking

- [x] Draw circles, boxes and free shapes, add and subtract (`mask`; tests/e2e.py; not tried in a window)
- [x] Make a mask follow a tracked point (`mask`, `track_features`; tests/footage.py; not tried in a window)
- [x] Move, turn and scale mask points (`mask`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Soften edges and set how curves bend (`mask`, `set_props`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Animate a mask's shape over time (`mask`, `run_op`, `set_props`; tests/workspaces.py; put together; not tried in a window)
- [x] Order, blend and hide mask layers (`mask`, `set_props`; tests/workspaces.py; put together; not tried in a window)
- [x] Cut a subject out of footage by itself (AI roto) (`cutout`, `cutout_load`; bench/cutouts.py; not tried in a window)
- [x] Turn a cut-out into an outline that can be edited by hand (`cutout_load`, `compositor`; tests/footage.py; not tried in a window)
- [x] Put CG behind a filmed subject (`cutout_load`, `compositor`; tests/footage.py; not tried in a window)

### Physics and hair

- [x] Drop, collide, stack and join rigid bodies (`rigid_body`, `rigid_connect`, `bake_physics`; tests/e2e.py; not tried in a window)
- [x] Cloth that hangs and folds (`cloth`, `collision`; tests/e2e.py; not tried in a window)
- [x] Open sea with waves and foam (`ocean`; tests/e2e.py; not tried in a window)
- [x] Turn a simulation into plain keys for games (`sim_to_keys`; tests/e2e.py; not tried in a window)
- [x] Jelly and rubber (soft bodies) (`add_primitive`, `soft_body`, `collision`; tests/workspaces.py; not tried in a window)
- [x] Rain, sparks and dust (particles) (`add_primitive`, `particles`, `set_props`, `physics_info`; tests/workspaces.py; put together; not tried in a window)
- [x] Wind, vortex, turbulence and other forces (`force_field`; tests/workspaces.py; not tried in a window)
- [x] Wet paint, waves and trails (dynamic paint) (`add_primitive`, `modifier`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Grow hair or grass on a model (`add_primitive`, `particles`, `run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Edit hair curves as points: move, turn, scale, thickness (`run_op`; tests/workspaces.py; put together; not tried in a window)
- [x] Plant hair with a brush, thin it out and delete it (`add_primitive`, `uv_unwrap`, `run_op`, `brush_stroke`; tests/workspaces.py; put together; not tried in a window)
- [x] Comb, puff, pinch, smooth, pull and slide hair with a brush (`add_primitive`, `uv_unwrap`, `run_op`, `brush_stroke`; tests/workspaces.py; put together; not tried in a window)
- [x] Cut hair and let it grow with a brush (`add_primitive`, `uv_unwrap`, `run_op`, `brush_stroke`; tests/workspaces.py; put together; not tried in a window)
- [x] Brush only the hair you picked (`add_primitive`, `uv_unwrap`, `run_op`, `brush_stroke`; tests/workspaces.py; put together; not tried in a window)
- [x] Water, fog, wet looks and light through water (`water_surface`, `fog`, `wet_surface`, `caustics`, `optic_material`; tests/fluids_blender.py; not tried in a window)
- [x] Break things apart (`fracture`, `fracture_bond`, `destruct_bake`; tests/destruct_blender.py; not tried in a window)
- [ ] **Partial:** Groom the old particle hair with a brush, and draw or pen curves freehand. Blender's newer hair is brushed instead, and curves are made from points with curve_new. The old particle hair and the freehand pens need a moving mouse. (`curve_new`)
- [ ] **Untested:** Smoke, fire and liquids inside this proof run. The fluid tool exists, but the Blender used here cannot simulate fluids. It is checked in the full app only. (`gas_sim`)

## Every button and brush that is missing (16)

EDIT_CURVES draw, EDIT_CURVES pen, EDIT_GREASE_PENCIL bend, EDIT_GREASE_PENCIL pen, PARTICLE Add, PARTICLE Comb, PARTICLE Cut, PARTICLE Length, PARTICLE Puff, PARTICLE Smooth, PARTICLE Weight, SCULPT cloth_filter, SHARED annotate, SHARED annotate_eraser, SHARED annotate_line, SHARED annotate_polygon
