# The bgmcp plugin: a film and game studio

[Back to the README](../README.md) · [Every tool](TOOLS.md) · [Proof](PROOF.md)

This repository is also a Claude Code plugin, **bgmcp**, and its own marketplace. It bundles the server config, 41 skills (8 of them slash commands) and 25 specialist agents, one per film or game craft and one or more per Blender workspace, each with its own tool allowlist. Start with **`/bgmcp:studio`**: it asks what you are making, the tradition and look, where you are starting and what you want out (or reads your own prompt), writes the brief, and runs the work through the agents with approval stops.

```text
/plugin install bgmcp --marketplace prateekmulye/blender-gpu-mcp
```

On Claude Code older than 2.1.275, run `/plugin marketplace add prateekmulye/blender-gpu-mcp` and then `/plugin install bgmcp@prateekmulye`.

It also installs a hook that asks you before any paid generation call (video, image, audio, 3D, upscale or GPU rental) from a connected provider such as Higgsfield, so credits are never spent without your yes. It asks for your Blender workspace folder and the server binary (default `blender-gpu-mcp` on your PATH). If you added the server by hand with `claude mcp add`, remove that entry so the tools are not listed twice. The skills also work without the plugin: copy a folder from [`skills/`](../skills/) into `~/.claude/skills/`.

![Previs frames from /bgmcp:previs](images/studio-previs.jpg)

**From an idea to hero frames, by tool calls only.** [`tests/studio_showcase.py`](../tests/studio_showcase.py) runs the same steps the skills teach: a shot list, a hill set with scattered rocks, a blocked-out character with a turnaround sheet, golden-hour light with a fog box and a grade, four shot cameras with real lenses, moves, Track To aims and lens shift for thirds, then start and end frames, clay frames, depth and normal passes and an animatic MP4. It also gray-boxes a game arena and exports it with colliders. These are previs blockouts (cylinder body, sphere head) at draft size, proof that the pipeline runs end to end, not final art.3, Metal).

| ![Turnaround](images/studio-turnaround.jpg) | ![Level gray-box](images/studio-level.jpg) |
|---|---|
| **Turnaround sheet** for consistent characters across shots and AI generations | **`/bgmcp:level`** gray-box with player metrics, landmark and cover, exported as GLB with trimesh colliders |

## Commands

| Command | What it does |
|---|---|
| `/bgmcp:studio [what you want]` | The guided entry point: four questions (or your own prompt), a production brief, then the right agents in the right order |
| `/bgmcp:film [idea]` | The whole film pipeline, pausing for your approval after the shot list, the previs and the hero frames |
| `/bgmcp:shotlist [idea] [runtime]` | Logline, beat sheet and a `shotlist.json` with sizes, lenses, camera positions, moves, light, sound and prompts |
| `/bgmcp:previs [shotlist.json]` | Sets, characters, one camera per shot, moves, composition, an animatic MP4 and a critic's review |
| `/bgmcp:hero-frames [shots] [tier]` | A `handoff_pack` per shot (start and end frames, clay, depth, normals, edges, pose, exact camera) and `prompts.md` built from each pack's camera facts |
| `/bgmcp:shot [description]` | One finished CG shot: set, light, camera move, effects, look frame, final render |
| `/bgmcp:level [brief] [budget]` | A playable gray-box level with metrics, review renders and a GLB with colliders |
| `/bgmcp:festival-check [file] [contest]` | Runtime, resolution, aspect, codec and audio checks, plus the rules a file can't prove |

## Agents

Each agent preloads the skills of its craft and sees only the tools of its craft (`scripts/agent_tools.py` writes and checks every allowlist). They learn from published methods of working filmmakers, actors and animators, with sources in each skill's `reference.md`, and never imitate a real person's likeness, voice or name.

Start agents through `/bgmcp:studio`, which switches on each agent's toolsets before starting it. If you start an agent yourself, first enable the toolsets in its row of [`skills/studio/SKILL.md`](../skills/studio/SKILL.md): an agent only sees tools that were on when it started.

| Agent | Role |
|---|---|
| `story-director` | Shapes the story: logline, world rule, beat sheet with timings, runtime plan and shotlist.json in the film-pipeline format, and critiques a story against festival judging criteria. |
| `screenwriter` | Writes and rewrites screenplay pages in Fountain from a beat sheet: scenes with given circumstances, objectives and subtext, dialogue that plays as action, song lyrics placeholders and action lines a layout artist can stage. |
| `performance-director` | Directs performance like an acting coach for CG and AI-video characters: writes an acting sheet per shot (given circumstances, objective, obstacle, action verbs per beat, psychological gesture, thinking hold) from Stanislavski, Stella Adler, Michael Chekhov and Ed Hooks methods, and reviews blocked animation against it. |
| `action-director` | Designs fights, chases and stunts: an action brief with a story job, start disadvantage, turns and earned finish, a top-view choreography map, stuntvis blocking with stand-in rigs in Blender and coverage that keeps geography readable. Grounded in Jackie Chan's principles as analysed by Tony Zhou and Chad Stahelski's published interviews. |
| `layout-artist` | Does layout for each shot like an animated-feature layout department: places and animates shot cameras with real lenses, stages characters and props for the camera, sets shot lengths and builds the layout animatic, adding or removing shots where staging demands. |
| `cinematographer` | Director of photography for previs and final shots: lens and format choice (including large-format and IMAX-style framing), camera moves with a story reason, composition, motivated light, haze and grade, from published methods of working DPs (van Hoytema, Deakins, Lubezki, Senthil Kumar) and animated-feature layout. |
| `storyboard-artist` | Draws storyboards and 2D animatics in Blender with Grease Pencil over or beside 3D blockouts: thumbnails, panels per shot with arrows for camera and character moves, captions, and a timed board animatic in the Video Sequencer. |
| `production-designer` | Designs and builds the world: locations, sets, set dressing, architecture, terrain and scatter, period and cultural research, palette per location, and procedural kits with geometry nodes. |
| `modeler` | Models hard-surface and stylised props, vehicles, buildings and set pieces by rule: clean topology, bevels, booleans, curves and text, mesh health checks, UV unwrap and texel density, and export to glTF with a budget. |
| `sculptor` | Sculpts organic characters, creatures and natural forms: remesh, primary to tertiary forms with brush strokes, a low-poly copy, UVs and a normal-map bake for engine use. |
| `lookdev-artist` | Develops materials and the look of assets: physically based materials, painted or stylised shading, node-based materials, texture checks and turntables under neutral and shot lighting, so characters and props look the same in every shot. |
| `texture-artist` | Gives meshes finished materials: layered procedural surfaces with wear and dirt, baked maps for engines, seamless tiles, and multi-view painting from an image model's pictures. |
| `rigger` | Builds rigs that animators can act with: armatures with sensible bone names, automatic weights checked on extreme poses, constraints and IK where needed, and face shape keys (brows, blinks, mouth shapes) named for the acting sheets. |
| `character-animator` | Animates characters, creatures and props from acting sheets and action briefs: blocking in stepped keys, splining, offsets and arcs, face keys, cycles and NLA layering, in the timing style of the look (on ones, twos or threes). |
| `style-director` | Turns words or reference pictures into a saved style recipe, runs the measured matching loop and checks that every shot keeps the look |
| `stylization-artist` | Turns CG into a chosen non-photoreal style and keeps it consistent: stepped timing rules, Grease Pencil line art over 3D, no-blur and print-offset effects in the compositor, painted-texture rules and 2D effect layers, for comic-book, painterly, anime or stop-motion looks. |
| `lighting-artist` | Lights shots for mood and continuity: key, fill, rim and practicals motivated by the set, sky and sun, haze, exposure and light linking to separate subjects, with per-shot light keyed to the story. |
| `compositor-colorist` | Composites and grades: render passes, glare, lens and vignette, keying, masks, renders over footage, and a consistent grade per sequence in Blender's compositor. |
| `vfx-supervisor` | Plans and builds effects: rigid-body destruction, cloth, soft bodies, particles, smoke and fire, liquids and oceans, force fields, bakes and sims converted to keyframes, lit and rendered to sit in the shot. |
| `matchmove-artist` | Puts CG into live footage or AI-generated plates: loads the clip, tracks features, cleans tracks, solves the camera, builds masks, ingests AI video as image sequences and checks continuity against the Blender camera. |
| `editor` | Cuts the film in Blender's Video Sequencer: assembles shots and animatics, trims, splits, transitions, markers and music timing, using Walter Murch's Rule of Six (emotion, story, rhythm first) and the tradition's editing grammar (continuity cutting, song cutting to music, the interval). |
| `ai-video-supervisor` | Bridges Blender and AI video and image models: builds conditioning packs (beauty, clay, depth, normal, edges, pose, camera) at the right quality tier, writes model-specific prompts from the shot list and acting sheets, recommends models (and image layering or relighting models for compositing), quotes cost and asks before any paid generation, then brings clips back and checks continuity. |
| `level-designer` | Designs playable spaces: gray-box levels at player scale, sightlines, landmarks and critical path, cover and verticality, lighting for wayfinding, and GLB export with a budget. |
| `technical-artist` | Gets assets from Blender into game engines and pipelines: glTF exports with budgets, LODs and low-poly bakes, sprite atlases for Phaser and Bevy, baked animation and sims, asset library publishing and performance checks. |
| `shot-critic` | Reviews rendered frames, contact sheets and animatics like a director of photography, editor and festival juror, against the brief's tradition and look, and returns a ranked fix list. |

| Blender workspace | Agents |
|---|---|
| Layout | layout-artist, production-designer, level-designer |
| Modeling, UV Editing | modeler |
| Sculpting | sculptor |
| Shading, Texture Paint | lookdev-artist, texture-artist |
| Animation | rigger, character-animator, action-director (stuntvis) |
| Rendering | lighting-artist, cinematographer |
| Style matching | style-director |
| Compositing | compositor-colorist, stylization-artist |
| Geometry Nodes, Physics | production-designer, vfx-supervisor |
| 2D Animation, Storyboarding | storyboard-artist |
| Motion Tracking, Masking | matchmove-artist |
| Video Editing | editor |
| Scripting | none, by design: there is no raw Python |

## Built on what wins

The film skills follow what the winners of the 2026 Higgsfield Global Film Festival did (5,000 films, $1M in prizes): one simple visual premise, character and set designs locked before shooting and reused as references, a naming system for every asset, and fixing only the broken frames of a shot. Blender adds what prompt-only pipelines lack: one set seen from every camera, real lenses and blocking, and start and end frames that match across cuts, all before a single paid generation. Sources and the 2026 rules are in [`skills/film-pipeline/reference.md`](../skills/film-pipeline/reference.md). Contest rules change per edition, so the skills tell Claude to read the current rules and to ask before spending any credits.

## All skills

| Skill | When Claude uses it |
|---|---|
| [`acting-methods`](../skills/acting-methods/SKILL.md) | Use when a character has to act - a scene, a reaction, a look, a gesture - in previs, animation or an AI-video prompt. Turns the published methods of Stanislavski (given circumstances, objectives, the through-line), Stella Adler (imagination, actions over feelings), Michael Chekhov (psychological gesture) and Ed Hooks (acting for animators) into an acting sheet per shot, then into pose_keys, shape_key and animate calls. Not for timing basics (animation-acting) or fight choreography (action-design). |
| [`action-design`](../skills/action-design/SKILL.md) | Use when designing a fight, chase, stunt or any action sequence for film, animation or a game cinematic. Geography first, a top-view choreography map, stuntvis blocking with simple rigs in Blender, then camera coverage that keeps the action readable. Built on published principles (Jackie Chan's action comedy as analysed by Tony Zhou, Chad Stahelski's interviews on John Wick). Not for physics destruction (film-vfx) or acting beats in a dialogue scene (acting-methods). |
| [`ai-video-handoff`](../skills/ai-video-handoff/SKILL.md) | Use when Blender previs must feed an AI image or video model (Higgsfield, Seedance, Veo, Kling, Runway, Luma, LTX, Wan VACE, Cosmos Transfer and similar) or when a generated clip comes back into Blender - handoff_pack renders the conditioning pack (start/end frames, depth, normals, edges, pose, exact camera, control videos) at a quality tier, plate_ingest brings the clip in, continuity_check measures drift and says whether to reuse the Blender camera. Also covers spending rules. Not for fully rendered CG shots (cinematography plus film-vfx). |
| [`animation-acting`](../skills/animation-acting/SKILL.md) | Use when animating anything that should feel alive - characters, creatures, props, vehicles or cameras - for film or games. Timing and spacing, easing, anticipation and overshoot, arcs, holds, cycles and layered actions, mapped to animate, pose_keys, shape_key, nla_strip and bake_anim settings. Not for physics simulations (film-vfx, physics-for-games) or camera framing (cinematography). |
| [`animation-styles`](../skills/animation-styles/SKILL.md) | Use when a film or game should not look like default CG - a comic-book graphic look, a painterly look, anime-style limited animation or a stop-motion feel. Gives the published thinking behind each family (the 12 principles, Spider-Verse's twos and ink lines, Arcane's painted textures and 2D effects) and verified blender-gpu-mcp recipes - stepped keys on twos, Grease Pencil line art over 3D, no motion blur, colour misregistration in the compositor. Not for timing basics (animation-acting) or colour grading (lighting-and-color). |
| [`blender-gpu-mcp`](../skills/blender-gpu-mcp/SKILL.md) | Use first whenever you drive Blender through the blender-gpu-mcp server. Covers toolsets, token-saving habits, the workspace sandbox, budgets, common pitfalls and which skill or /bgmcp command to load for a film, game or asset task. |
| [`character-motion`](../skills/character-motion/SKILL.md) | Use when a character has to walk, run, move from motion capture, or talk - BVH or FBX import, moving animation between rigs, walk and run cycles, sliding feet, looping clips, facial expressions, blinks and lip sync to a voice recording. Not for hand-keyed acting (animation-acting) or building a character's look (characters-and-consistency). |
| [`crowd-animation`](../skills/crowd-animation/SKILL.md) | Use when a shot needs many moving people or animals - a busy street, an audience, an army, a herd, a stampede, a flock of birds or a school of fish that avoid each other, walls and threats and do not move in step. Not for one or two characters (character-motion) or for scattering still props (procedural-environment). |
| [`characters-and-consistency`](../skills/characters-and-consistency/SKILL.md) | Use when designing, blocking out, sculpting, rigging or posing a character for a film or game, and when making character turnaround and expression sheets that keep a character identical across every shot and every AI video generation. Covers proportions, silhouette, naming, turnarounds, shape-key expressions and rigs. For a game-ready sculpt to engine pipeline load sculpt-to-game-character as well. |
| [`cinematography`](../skills/cinematography/SKILL.md) | Use whenever you place, aim, move or frame a camera for a film shot, previs, trailer or cinematic game scene. Shot sizes, lens choice by feel, composition (thirds, headroom, lead room), the 180-degree rule, camera moves (push, crane, orbit, dolly zoom, handheld) and depth of field, each mapped to exact blender-gpu-mcp calls. Not for sprite or turntable cameras (render_sprites and turntable handle those). |
| [`destruction`](../skills/destruction/SKILL.md) | Use when something solid has to break in Blender - walls smashed, glass shattered, bricks knocked out, wood splintered, columns crumbling, blasts - with pieces that hold until they are hit, and debris and dust where the impacts are. Not for fire, smoke or explosions as fluids (film-vfx) or cloth tearing. |
| [`edit-and-animatic`](../skills/edit-and-animatic/SKILL.md) | Storyboard a sequence with a camera per shot, build an animatic with captions and crossfades, and cut a video edit with footage, music, titles, fades and transitions. Exports an MP4 with sound. |
| [`environment-and-sets`](../skills/environment-and-sets/SKILL.md) | Use when building a location, set, landscape or interior for a film shot or a game scene - terrain, buildings, scattered rocks and trees, sky backdrops, depth layers and set dressing - at real-world scale with the camera in mind. Not for a single prop (game-prop) or a playable level layout (game-level-design), though both reuse these steps. |
| [`film-pipeline`](../skills/film-pipeline/SKILL.md) | Use for any short film, trailer, music video, AI film contest entry (Higgsfield and similar) or animated story. The master plan from idea to delivered video, what contest winners did, the shot-list format every other film skill reads, and which skill or command handles each stage. Not for a single still or product shot (product-turntable) or game assets (game-prop, game-level-design). |
| [`film-traditions`](../skills/film-traditions/SKILL.md) | Use when the user names a filmmaking tradition or market - Hollywood studio style, Indian popular cinema (Hindi, Telugu, Tamil and other industries, with song sequences, the interval and hero framing), anime, European art-house, or an animated-feature look - and the story, shot list, edit and look should follow that tradition's grammar. Gives the structure and visual rules of each, with sources, and what each means for the shot list and previs. Not a style-of-animation guide (animation-styles) or a genre guide. |
| [`film-vfx`](../skills/film-vfx/SKILL.md) | Use for cinematic effects rendered in Blender - fire, smoke, explosions, destruction, debris, dust, rain, snow, sparks, magic glows, ocean and splashes - with the shot, scale and render cost in mind. Maps each effect to vfx and render toolset calls. Not for CG in live footage (vfx-shot) or game-ready baked physics (physics-for-games). |
| [`game-level-design`](../skills/game-level-design/SKILL.md) | Use when designing a playable game space - arena, platformer course, dungeon, town, racing track or puzzle room - from gray-box to an engine-ready GLB with colliders for three.js, Phaser or Bevy. Player metrics, landmarks, sightlines, cover, flow, modular grid pieces and export. Not for a single prop (game-prop), a 2D sprite (sprite-animation-2d) or a non-playable film set (environment-and-sets). |
| [`game-prop`](../skills/game-prop/SKILL.md) | Model, unwrap, texture and export a game-ready prop (crate, barrel, weapon, furniture, building piece) as a GLB that loads in three.js and Bevy within a phone, web or desktop budget. |
| [`impossible-geometry`](../skills/impossible-geometry/SKILL.md) | Use when a shot needs geometry or motion that cannot exist - Penrose triangles, endless stairs, Escher worlds, an object that is another shape in its mirror, 4D shapes, a sphere turned inside out, portals, rooms bigger inside than outside - or when an AI video model keeps breaking such an idea. Builds each one as real Blender geometry solved for the camera, measures that the illusion holds, and prepares it for an AI video pass. Not for ordinary magic effects (film-vfx) or plain camera moves (cinematography). |
| [`hard-surface-precision`](../skills/hard-surface-precision/SKILL.md) | Use when a part needs exact dimensions and clean solid topology - brackets, flanges, plates with hole patterns, enclosures, nuts, shafts, pipes, furniture, kitbash pieces, 3D-print or CAD handoff (STEP, 3MF, STL). Builds the part in milliseconds with the in-server precision kernel (a fork of Sculta), checks it, then places it in Blender for materials, UVs, render and game export. Not for organic shapes (sculpt-to-game-character) or loose set dressing (environment-and-sets). |
| [`lighting-and-color`](../skills/lighting-and-color/SKILL.md) | Use when lighting a shot or scene for mood (golden hour, night, noir, horror, sci-fi, overcast, interior practicals), adding atmosphere and haze, and grading the image (contrast look, exposure, bloom, colour balance, vignette). Maps each mood to exact world_sky, add_light, light_rig, node_graph, render_settings and compositor calls. Not for product studio lighting alone (product-turntable covers that). |
| [`micro-worlds`](../skills/micro-worlds/SKILL.md) | Use for anything seen through a microscope or a macro lens: cells, dividing embryos, viruses, DNA, crystals, atoms, snowflakes, cloth and hair up close, neurons, vessels, growing patterns, microscope looks and endless zooms. |
| [`physics-for-games`](../skills/physics-for-games/SKILL.md) | Simulate rigid-body destruction, falling props, cloth flags or capes, soft bodies and oceans in Blender, bake them, and convert them into keyframes and morph targets that three.js and Bevy play without a physics engine. |
| [`procedural-environment`](../skills/procedural-environment/SKILL.md) | Build terrain, scattered foliage or rocks and kitbashed structures with Geometry Nodes, modifiers and particle scattering, then freeze them into exportable meshes for game levels. |
| [`product-turntable`](../skills/product-turntable/SKILL.md) | Light, frame and render a product, prop or character as a polished still or a seamless turntable video (MP4/WebM), with studio lights, sky or HDRI, depth of field and a compositor finish. |
| [`sculpt-to-game-character`](../skills/sculpt-to-game-character/SKILL.md) | Sculpt a character or creature, make a game-ready low-poly copy with a baked normal map, rig and skin it, key a few animation clips and export a skinned GLB that plays in three.js and Bevy. |
| [`sprite-animation-2d`](../skills/sprite-animation-2d/SKILL.md) | Draw and animate 2D characters or effects frame by frame with Grease Pencil and export a transparent sprite atlas with Phaser JSON and a Bevy grid, or render 3D models to 4/8-direction sprites. |
| [`surface-and-texture`](../skills/surface-and-texture/SKILL.md) | Use when giving a mesh a material, wear, dirt, snow, growth or a texture - layered procedural materials at real-world scale, micro detail for close-ups, baking to image maps for GLB and game engines, turning a photo or generated swatch into a seamless tile, and painting a mesh with pictures from any image or diffusion model (depth, normal or edge guided) from many sides without visible seams. Covers the surface toolset, prompts, local open models, fixing missing spots, and what each number in the reports means. |
| [`studio-interchange`](../skills/studio-interchange/SKILL.md) | Use when a shot, asset or picture must move between Blender and another studio's tools (Maya, Houdini, Nuke, Resolve, Unreal and others) - USD and Alembic in and out, shot files that reference assets, view layers and light groups to multilayer EXR, ACES and OpenColorIO color, LUTs and CDLs, checked delivery folders. Not for web and game GLB (game-prop) or AI video packs (ai-video-handoff). |
| [`style-matching`](../skills/style-matching/SKILL.md) | Use when a scene, shot or series needs a particular look - cartoon or anime, comic, oil painting, watercolor, claymation, blueprint, ink, film noir, photoreal, or the look of reference pictures - and the look has to be repeatable. Covers writing a style recipe from words, matching reference pictures with a measured loop, reading the closeness report without seeing the picture, keeping one look over many shots, stop-motion timing, and handing the same look to an image or video model. |
| [`vfx-shot`](../skills/vfx-shot/SKILL.md) | Put CG into live footage. Load the shot, track features, solve the camera, place and light CG on the solved scene, and composite the render over the plate with masks or green-screen keying. |
| [`world-building`](../skills/world-building/SKILL.md) | Use when a scene needs a whole landscape, city, road network, forest or anything measured in kilometers or hundreds of thousands of copies: eroded terrain, graded roads, street plans, rule-based scatter with level of detail, tiles and heightmaps for a game engine. |
| [`water-fog-and-reflections`](../skills/water-fog-and-reflections/SKILL.md) | Use when a Blender scene needs water that reacts to things moving in it, floating objects, wet ground and puddles, fog or mist, light patterns under water, or glass, liquid and metal with correct reflection and refraction. Not for pouring, splashing drops, smoke or fire (film-vfx) or open sea to the horizon (ocean in vfx). |

Every example in every skill is checked against the server's real tool schemas by `tests/skills_check.py --schemas` (run by `scripts/check.sh --e2e`), so a skill can't teach Claude an argument the server would refuse.

## Studio asset and shot publishes

Enable the opt-in `studio` toolset with `--toolsets studio` or `toolsets {"enable":["studio"]}`.

1. Author a collection using local data. Pack supported external media in Blender before publishing. Call `asset_publish {"name":"beacon","version":1,"collection":"Signal Beacon"}`. Omit `collection` to publish the active scene's collection tree.
2. Open or create a shot and call `asset_link {"name":"beacon","version":1}`. The linked collection comes from that version's verified library. A subsequent asset publish uses a new version number. Existing shots keep their explicit pins.
3. For animation, call `asset_override {"name":"character-rig","version":1}` after linking that rig asset. It creates or reuses one editable hierarchy per directly linked asset in the scene, keeps the exact library pin, and returns local armature names for `pose_keys`. If a rig comes with a linked active action, pass `copy_linked_action: true` to `pose_keys` to edit a local copy with the same assigned slot. This affects the selected armature and its active action. Other armatures and NLA tracks retain their sources.
4. Call `shot_publish {"name":"establish","version":1}` to save the current Blender file and record the frame range and the exact pinned assets. Blender stores relative library paths. To revise it in desktop Blender, open the publish, use **Save As** to create an authoring copy outside `studio/` with **Remap Relative** on, then edit and publish a new shot version.
5. Reopen or submit the shot's `shot.blend` from the same project layout. To move it to a clean machine, copy the entire `studio/` tree. Check the file sizes and SHA-256 hashes in `publish.json` before rendering. Write render outputs outside `studio/`. Give render workers a read-only mount for the publish tree.

Asset publishes contain `studio/assets/<name>/vNNNN/asset.blend`. Shot publishes contain `studio/shots/<name>/vNNNN/shot.blend`. Each version also contains a `publish.json` manifest. Names are lowercase portable identifiers, beginning with a letter. Version numbers run from 1 through 9999. A completed publish cannot be replaced through the publish tools. Use trusted authoring files and storage with controlled access. Filesystem administrators can still change files directly. The pilot supports self-contained media and pinned asset libraries. Unpacked file references, unmanaged compositor file outputs, and non-studio libraries fail publish validation. Keep external simulations, add-on resources and farm output paths managed separately. Publish calls run outside scene-rollback batches and are skipped during journal replay.

### Artist handoff for Texture Paint

In desktop Blender, save the edited image in the Image Editor before packing it. Pack the image, save an authoring copy outside `studio/`, and call `asset_publish` from that copy. If Texture Paint leaves a linked Essentials brush in the authoring copy, the studio publisher can reject that library. In Blender 5.3.0, Outliner purge can remove the brush while leaving its Library entry even after save and reopen. The desktop check below removes the Library entry with Blender Python only after verifying it is the stock Essentials brush library and contains only unused brushes. Keep that cleanup confined to a disposable authoring copy and preserve its material and image dependencies. Use `asset_link` with the new asset version and `shot_publish` for delivery.

Run the desktop check in a graphics-enabled Blender 5.3.0 session. `NEW_FOLDER` must not exist.

```bash
BLENDER_PATH=/path/to/Blender python3 tests/texture_paint_relocation.py target/debug/blender-gpu-mcp NEW_FOLDER
```

The check paints a UV-mapped material with Blender's stock brush, rejects the unpacked image, then publishes the packed asset and a shot pinned to it. Only `studio/` is copied to the new location. A fresh desktop profile reopens the shot and measures decoded pixels, packed file bytes, shader binding, UVs, color space, and publish hashes. Brush strokes and packing are artist steps in this workflow.
