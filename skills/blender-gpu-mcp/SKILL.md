---
name: blender-gpu-mcp
description: Use first whenever you drive Blender through the blender-gpu-mcp server. Covers toolsets, token-saving habits, the workspace sandbox, budgets, common pitfalls and which skill or /bgmcp command to load for a film, game or asset task.
---

# Working with blender-gpu-mcp

blender-gpu-mcp gives you typed, sandboxed Blender tools. It has no raw Python, by design. Everything you make lands in the workspace and is meant to reach a game engine: three.js (GLB), Phaser (sprite atlas JSON) or Bevy (GLB plus an atlas grid).

## Before you start

1. Call `project` with `{"action":"get"}`. It shows the brief, characters, locations, shots and assets with their status, decisions, to-dos, the latest steps and the restore points. The session survives crashes and restarts, so the scene may already hold earlier work: build on it instead of starting over. Keep it current with `{"action":"upsert","kind":"shot","item":{"id":"S01","status":"animated"}}` and `{"action":"set","fields":{"decisions":[...]}}`, so nothing depends on memory.
2. Call `toolsets` with no arguments to see what is enabled. Toolsets enabled in the last session come back on.
3. Enable only what the task needs, for example `toolsets {"enable":["modeling","uv"]}`, and disable it when you're done. Hidden toolsets cost no tokens. A single tool can be enabled by its name.
4. A render, bake or simulation that takes longer than a minute goes through `job` (toolset `render`): `{"action":"start","tool":"render_animation","args":{…}}`, then `wait`. If the connection drops, `status` finds it again.

| Toolset | For |
|---|---|
| core | Scene, primitives, materials, modifiers, lights, camera, keyframes, render, sprites, glTF export, save |
| precision | Hard-surface and CAD parts built in the server in milliseconds (exact booleans, bevels, shells, hole patterns, revolve, lint, previews, STEP/3MF/STL), then placed in Blender |
| modeling, uv | Edit-mesh steps by rule, curves, text, booleans, mesh health; unwrap, pack, texel density, checker |
| sculpt | Remesh, brush strokes, low-poly copy, normal-map bake |
| brushes | Blender's own brushes along a path: sculpt, picture, vertex and weight paint, hair, Grease Pencil; masks, trims, UDIM tiles |
| animation | Armatures, auto weights, pose keys, keys on any setting, shape keys, NLA, bake, turntable |
| motion | Walk and run cycles, motion capture, retargeting, foot lock, faces, lip sync |
| crowds | Animals, and crowds, herds and flocks whose members avoid each other |
| rigging | Control rigs, IK/FK, posing by control name, editing clips by hand, Rigify, drivers, custom properties, saved poses |
| grease_pencil | 2D drawing and frame-by-frame animation |
| render | Video and sequence output, EXR passes, lens, light rigs, sky/HDRI, settings, compositor |
| vfx | Rigid bodies, joints, particles, fields, cloth, soft body, fluids, ocean, bake, sims to keys |
| destruct | Fracture, breakable bonds, crumbling, projectiles and blasts, debris and dust |
| micro | Cells, tissue, viruses, DNA, crystals, snowflakes, fibres, neurons, growing patterns, swarms, microscope looks, zooms |
| fluids | Reacting water, pouring, splashes, smoke, fire, wet ground, fog, caustics, real glass, liquids and metals |
| tracking | Footage, feature tracking, camera solve, masks |
| video | Sequencer edits, transitions, markers, storyboards, animatics |
| compact | `run_tool`, for clients that list only six tools (`serve --compact`) |
| impossible | Penrose loops and endless stairs solved for the camera, mirror objects, 4D shapes, sphere eversion, portals, and a check that measures them |
| worlds | Eroded terrain, landforms, roads, cities, props, scatter of millions with level of detail, tiles and heightmaps |
| interchange | USD and Alembic in and out, view layers, light groups, EXR, ACES, OCIO, LUTs, deliveries |
| advanced | Any setting, modifier, constraint, node graph or allowlisted operator, type-checked |
| surface | Layered procedural materials with wear and dirt, texture baking, seamless tiles, painting a mesh from image-model pictures |
| style | A saved, repeatable look on any scene, matched to reference pictures with a measured score |
| matter | 48 materials that move as in nature (solids, cloth, flesh, hair, plants, sand) under shared gravity, wind, spin and water; a gyroscope that checks motion |

## Habits that save tokens and mistakes

- **Restore points.** `checkpoint {"action":"save","name":"blocking-done"}` before a risky change; `batch` with `"atomic":true` for all-or-nothing edits. If a reply starts with "Blender restarted" or "Continuing the previous session", read what was restored before going on.
- **Batch.** Put up to 64 calls in one `batch`. Prefer one `mesh_edit` with many steps over many calls.
- **Look before you guess.** Use `describe` (advanced) to read a target's settings and enum options before `set_props`. Use `mesh_info`, `uv_info`, `physics_info`, `track_info`, `vse_info` and `anim_info` to check results.
- **Unsure which tool?** `find_tools` with `{"task":"make the flag wave in the wind"}` searches every toolset in plain words and shows the arguments.
- **Check your work without looking.** `scene_check` measures what is in frame, hidden, floating, sunk into something else, or too dark to see, and says what to fix.
- **Small previews.** `render` with `return_image: true` shows you a downscaled copy (`preview_size`). The full image stays on disk.
- **Paths are workspace-relative** (`models/hero.glb`). Absolute paths, `..` and hidden folders are refused. So are file-path settings inside `set_props`.
- **Errors are atomic.** A failed call leaves the scene as it was, so fix the argument it names and retry.
- **Exports carry a budget.** `export_model` and `render_sprites` take `budget` (`phone`, `web` or `desktop`) and report problems. Fix them before you hand the asset over.

## Pitfalls that cost a retry

- `add_primitive` `size` is the full bounding size (the diameter for spheres, cylinders and cones). The final size is `size` × `scale`.
- `location` is the object's middle, so a 2 m cube at z 0 is half underground. Pass `on` (`ground` or an object's name) to `add_primitive` or `transform` and the height is set for you.
- `set_camera` moves the scene's current camera. After `storyboard`, that is a shot camera, so aim shot cameras with `constraint` `TRACK_TO` instead.
- `render` with `width`/`height` changes the scene's resolution for later renders, and `storyboard` copies the current resolution into its animatic. Video needs even sizes.
- `set_material` and `add_light` with a name that exists change only what you give. To make a lamp half as strong, look up its `energy` with `list_objects` and call `add_light` with its name and the new `energy`; never delete and rebuild it.
- The artist's left and right are the picture's, not the world's. Give `transform` `in_view: true` and `move_by` as [right, away from the camera, up].
- To hide something only in the render, use `set_props` with `{"target":"objects/B","props":{"hide_render":true}}`.
- Many of the same thing in rows or a ring is one `place_many` call, not a loop.
- To give several objects one material, set it once, then `set_props` with `{"target":"objects/B","props":{"active_material":{"ref":"materials/Shared"}}}`.
- A world volume renders black in EEVEE. Use a fog box with a volume material (lighting-and-color).
- `mesh_edit` `subdivide` takes at most 32 cuts per step; add a second step for more.

## Which skill to load

Not sure where to start, or the user wants to be guided: `/bgmcp:studio` (studio). It asks four questions, writes the brief and routes the work to the agents below.

| Task | Skill or command |
|---|---|
| Start any film, animation, VFX or AI-video project, guided | studio, `/bgmcp:studio` |
| A film, short, trailer or contest entry, end to end | film-pipeline, `/bgmcp:film` |
| Story and shot list from an idea | `/bgmcp:shotlist` (agent story-director) |
| Screenplay pages and rewrites | film-pipeline (agent screenwriter) |
| Hollywood, Indian popular cinema, anime or art-house grammar | film-traditions |
| Acting sheets, objectives, gestures | acting-methods (agent performance-director) |
| Fights, chases, stunts, stuntvis | action-design (agent action-director) |
| Layout: cameras and staging per shot | cinematography (agent layout-artist) |
| Previs, animatic, shot cameras, DP methods | cinematography, `/bgmcp:previs` (agent cinematographer) |
| Drawn boards and 2D animatics | edit-and-animatic (agent storyboard-artist) |
| Mood, light, haze, grade | lighting-and-color (agent lighting-artist, agent compositor-colorist) |
| Locations, sets, set dressing | environment-and-sets (agent production-designer) |
| Landscapes, cities, roads, forests, anything kilometers wide | world-building |
| Cells, viruses, crystals, snow, cloth up close, growth, microscope looks | micro-worlds |
| Characters, turnarounds, same look every shot | characters-and-consistency (agent lookdev-artist) |
| Rigs and face shapes | animation-acting (agent rigger) |
| Timing, easing, acting, cycles | animation-acting (agent character-animator) |
| Comic-book, painterly, anime or stop-motion look | animation-styles (agent stylization-artist) |
| Walks, runs, motion capture, talking faces | character-motion |
| Rigs, hand posing, drivers, saved poses | character-rigging |
| Crowds, herds, flocks, extras | crowd-animation |
| Fire, smoke, rain, magic | film-vfx (agent vfx-supervisor) |
| Escher worlds, paradoxes, portals, 4D, optical illusions | impossible-geometry |
| Files to or from another studio, USD, EXR layers, ACES, LUTs | studio-interchange |
| Anything solid that breaks, crumbles or shatters | destruction |
| Water, pouring, smoke, fire, puddles, fog, glass, reflections | water-fog-and-reflections |
| Frames and prompts for an AI video tool | ai-video-handoff, `/bgmcp:hero-frames` (agent ai-video-supervisor) |
| One finished CG shot | `/bgmcp:shot` |
| Review frames like a DP | agent shot-critic |
| Check a film against contest rules | `/bgmcp:festival-check` |
| A playable level, gray-box to GLB | game-level-design, `/bgmcp:level` (agent level-designer) |
| A precise mechanical or hard-surface part (brackets, flanges, enclosures, nuts, shafts, furniture) | hard-surface-precision |
| A prop or building block for a game | game-prop (agent modeler) |
| A sculpted character that animates in an engine | sculpt-to-game-character (agent sculptor, agent technical-artist) |
| Materials, wear, baked textures, texturing with a diffusion model | surface-and-texture (agent texture-artist) |
| Shape, paint or groom by hand with brushes | sculpt-and-paint |
| 2D animated sprites for Phaser or Bevy | sprite-animation-2d |
| A product shot or turntable video | product-turntable |
| CG in live footage | vfx-shot (agent matchmove-artist) |
| A cartoon, painted, clay, noir or reference look, the same in every shot | style-matching (agent style-director) |
| Edit, storyboard or animatic | edit-and-animatic (agent editor) |
| A cut to or from Premiere, Resolve or Avid; subtitle files | editorial-exchange |
| Procedural terrain, scatter, kitbash | procedural-environment |
| Physics baked into game-ready animation | physics-for-games |
| Natural motion for any material, wind, other gravity, checking jumps | natural-motion (agent physics-artist) |

## Done means verified

Finish with the check the recipe names, such as `mesh_info` watertight, a budget pass, a render you looked at, or `vse_info`. Then `save_blend` if the user wants the source file.
