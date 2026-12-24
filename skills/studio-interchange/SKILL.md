---
name: studio-interchange
description: Use when a shot, asset or picture must move between Blender and another studio's tools (Maya, Houdini, Nuke, Resolve, Unreal and others) - USD and Alembic in and out, shot files that reference assets, view layers and light groups to multilayer EXR, ACES and OpenColorIO color, LUTs and CDLs, checked delivery folders. Not for web and game GLB (game-prop) or AI video packs (ai-video-handoff).
when_to_use: USD, USDZ, Alembic, ABC, export to Maya, Houdini, Unreal, Nuke, DaVinci Resolve, send to comp, hand off the shot, vendor delivery, turnover, view layers, render passes, light groups, AOVs, cryptomatte, EXR, ACES, ACEScg, OCIO, LUT, cube file, CDL, color space, log footage, DPX.
---

# Hand a shot to another studio, and take one in

Enable the tools once: `toolsets` with `{"enable":["interchange"]}`.

Agree four things with the other side before exporting, and write them in the delivery notes: up axis, units, frame rate and color space. Most trouble between studios is one of these four.

## 1. Geometry out

| The receiver | Send | Settings |
|---|---|---|
| Lays out, lights or renders in a USD pipeline | USD | `up` Y, `units` as they ask |
| Unreal | USD | `up` Z, `units` centimeters |
| Only needs the moving shapes (comp, FX, cloth on top) | Alembic | meters, Y up |
| Views it on an Apple device | `.usdz` | one asset, no animation |

`usd_export` with `{"output":"usd/S01_anim.usdc","animation":true,"frames":[1,96],"up":"Y","units":"meters"}`

`alembic_export` with `{"output":"abc/S01_hero.abc","objects":["Hero","Cape"],"frames":[1,96],"samples_per_frame":2}`

- Name objects to send only those. A hidden object you name is an error; in a whole-scene export it is listed as left out. Read `hidden_left_out`, `type_left_out` and `problems` in the reply.
- `materials` preview writes the simple surface every USD viewer reads. Procedural shaders do not survive: bake them to textures first. Alembic carries no materials.
- Text does not go into Alembic. Turn it into a mesh first.
- Subdivision goes out as a live setting in USD. Use `"subdivision":"tessellate"` when the receiver wants finished geometry.

## 2. Measure what you wrote

`exchange_check` with `{"path":"usd/S01_anim.usdc","frames":[1,48,96]}`

It compares every vertex and the camera in the file with your scene and reports the largest gap in millimeters. USD is read with the OpenUSD library, not Blender's importer. Send nothing with a `fail`. Run it again after any change to the scene, because the file does not follow.

## 3. Put a shot together from assets

`usd_compose` writes a small text file that points at the assets, the way USD pipelines expect. The assets stay untouched, and a new version of an asset shows up in every shot.

`usd_compose` with `{"output":"shots/S01.usda","up":"Z","units":"meters","fps":24,"frames":[1,96],"references":[{"prim":"/shot/crate_a","path":"assets/crate.usda","location":[2,0,0]},{"prim":"/shot/crate_b","path":"assets/crate.usda","location":[-2,0,0],"variants":{"look":"blue"},"instance":true}]}`

Assets in centimeters or with another up axis are turned and scaled to fit; `converted` says which. Choices inside one asset are variants:

`usd_compose` with `{"output":"assets/crate.usda","up":"Y","units":"meters","variants":[{"prim":"/Crate","set":"look","default":"red","options":[{"name":"red","path":"assets/crate_red.usdc"},{"name":"blue","path":"assets/crate_blue.usdc"}]}]}`

Departments stack as layers, strongest first: `usd_compose` with `{"output":"shots/S01_light.usda","sublayers":["shots/S01_lighting.usda","shots/S01_layout.usda"]}`

## 4. Files coming in

Look before you import: `usd_info` with `{"path":"in/client_set.usd"}` tells the up axis, units, frame rate, contents, variants and missing files.

`usd_import` with `{"path":"in/client_set.usd","collection":"Client set","prims":["/set/Street"]}`

`alembic_import` with `{"path":"in/creature.abc","collection":"Creature","set_timeline":true}`

Everything lands in its own collection. The timeline and world stay as they are unless you ask. A file that links outside the workspace is refused: ask the sender for a package with everything in it. Alembic files do not say their units, so if something is 100 times too big, import with `"scale":0.01`. Moving objects keep reading the file, so do not move it.

## 5. Layers for the compositor

Give the compositor pieces to balance, not one flat picture.

`view_layers` with `{"collections":[{"name":"hero","objects":["Hero"]},{"name":"set","objects":["Floor","Wall"]}],"layers":[{"name":"fg","include":["hero"],"indirect_only":["set"],"passes":["z","vector","cryptomatte_object"]},{"name":"bg","include":["set"],"indirect_only":["hero"],"passes":["z"]}],"light_groups":[{"name":"key","lights":["Key"]},{"name":"rim","lights":["Rim"]}]}`

- `indirect_only` keeps an unseen object's shadows and bounce light, so front over back adds up to the whole picture. `holdout` cuts a hole instead.
- Lights must be in a collection every layer includes, or outside all collections. `warnings` tells you when a layer is dark.
- Put every light, and the world if it is lit, in a light group. Then the groups add up to the picture, and the compositor can change each light without a new render. Only Cycles writes them.

`layers_render` with `{"output":"exr/S01.exr","frames":[1,96],"color_space":"ACEScg","samples":256,"transparent":true}`

`light_groups.error` near 0 means they add up. Test one frame at a small size first. Use `ACES2065-1` for archive, `"split":true` for one file per layer, `dwaa` only when the receiver accepts a lossy codec.

## 6. Color

| Space | Use |
|---|---|
| ACEScg | Rendering and comp, linear |
| ACES2065-1 | Exchange and archive, linear |
| ACEScct | Grading and LUTs, log |
| sRGB, Rec.1886 | Finished pictures for a screen |

- `color_info` with `{"find":"ACES"}` gives the exact names. Never guess one.
- `color_manage` with `{"view":"ACES 2.0","working_space":"ACEScg"}` sets up an ACES show. Do it before lighting: colored light mixes a little differently in a wider space.
- `image_convert` with `{"path":"in/plate_0001.dpx","output":"plates/plate_0001.exr","sequence":true,"from_space":"ARRI LogC4","to_space":"ACEScg"}` brings in camera footage. Ask which log it is; a DPX does not say.
- `image_convert` with `{"path":"exr/S01_0001.exr","output":"dailies/S01_0001.png","sequence":true,"part":"fg.Combined","view":"ACES 2.0"}` makes dailies.

An EXR for comp never gets a view baked in. Send the look separately as a LUT:

`lut_export` with `{"output":"lut/S01_look.cube","input_space":"ACEScct","size":65}`

The reply says how far the LUT is from Blender's own picture, in 8-bit steps. A small average with a larger worst case is normal for strong colors. A `warning` means this view clips in a way a LUT cannot follow (Standard and Filmic do); use AgX or ACES.

When a client sends their own look, build the show a color folder, and work in the scene saved there:

`color_config` with `{"folder":"show_color","name":"Night Market","save_scene":"S01.blend","grades":[{"name":"Client Film","kind":"view","lut":"in/client_film.cube","space":"ARRI LogC4"},{"name":"Day Grade","kind":"look","space":"ACEScct","cdl":{"slope":[1.1,1,0.9],"offset":[0.01,0,0],"power":[1,1,1],"saturation":0.9}}]}`

The names appear in Blender's menus for scenes saved in that folder. Other OpenColorIO programs load `ocio/config.ocio` from it.

## 7. Deliver

`delivery_pack` with `{"name":"S01_to_comp","files":["shots/S01.usda","exr","lut/S01_look.cube"],"notes":"Linear ACEScg, straight from render. Look is in the LUT, input ACEScct."}`

It copies the files, everything the USD links to, checksums and a README into `deliveries/S01_to_comp/v001`. The next one is v002; nothing is overwritten.

`delivery_check` with `{"folder":"deliveries/S01_to_comp/v001"}`

## Check

`exchange_check` passed on the first, middle and last frame. `usd_info` shows no `missing_files` and no `problems`. The EXR names its color space. Light groups add up. The delivery passes `delivery_check`, and its notes name the up axis, units, frame rate and color space. Ask the receiver to open one frame before you send the whole shot: these tools check the files, not the program at the other end.
