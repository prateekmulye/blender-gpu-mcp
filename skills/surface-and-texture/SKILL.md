---
name: surface-and-texture
description: Use when giving a mesh a material, wear, dirt, snow, growth or a texture - layered procedural materials at real-world scale, micro detail for close-ups, baking to image maps for GLB and game engines, turning a photo or generated swatch into a seamless tile, and painting a mesh with pictures from any image or diffusion model (depth, normal or edge guided) from many sides without visible seams. Covers the surface toolset, prompts, local open models, fixing missing spots, and what each number in the reports means.
---

# Surface and texture

Enable first: `toolsets` `{"enable":["surface"]}`.

Pick the road:

| You want | Use |
|---|---|
| Metal, stone, wood, skin, lava, wear, dirt, snow | `surface_material`, no image model needed |
| The same in a GLB or game engine | then `surface_bake` |
| A photo or generated swatch as a repeating material | `surface_tile`, then `surface_material` |
| A unique painted object from an image model | `surface_views`, your model, `surface_project`, `surface_check` |

## 1. Layered materials

Think in layers, bottom first: what it is made of, what covers it, what happened to it.

`surface_material`
`{"objects":["Crate"],"material":"Old Paint","layers":[{"preset":"steel"},{"preset":"paint","color":[0.02,0.12,0.3],"mask":{"by":"edges","invert":true,"amount":0.5,"size":0.02}},{"preset":"rust","mask":{"by":"cavity","amount":0.45}},{"preset":"dust","mask":{"by":"up","amount":0.4}}]}`

- Sizes and depths are meters. Model at real scale, or set `scale` once for the whole material.
- `amount` runs from 0 (nothing) to 1 (everything) for every rule, so nudge it by 0.1 and look again.
- Close-up: raise `micro` for grain about 30 times finer than the pattern. For a macro shot add a second layer of the same preset with a much smaller `size` and a noise mask.
- `edges` and `cavity` need Cycles in the render. Bake for EEVEE and engines.
- Set `displacement` true only on a dense or subdivided mesh, for silhouettes. Otherwise relief is bump.

Moving surfaces (the fourth dimension):

- Spread: `"mask":{"by":"noise","size":0.4,"grow":{"frames":[1,96],"from":0,"to":0.8}}` on a rust, moss, ice or snow layer.
- Churn: `"evolve":0.5` on a noise, cells, cracks or speckle pattern. It changes in place and never slides.
- Baking freezes one frame. Render moving materials from Blender.

## 2. Bake

`surface_bake` `{"object":"Crate","size":2048,"unwrap":true,"maps":["base_color","orm","normal"]}`

- `unwrap` makes a new UV map beside the old ones. A bake onto overlapping UVs is refused, because two places would fight for the same pixels.
- Sculpt to low poly: `from_object` is the detailed mesh, standing in the same place, with `cage_extrusion` a little more than the largest gap between them.
- Then export with `export_model`. Sheen, thickness and displacement do not survive in GLB; bump does, inside the normal map.

## 3. Seamless tiles

`surface_tile` `{"image":"gen/bark.png","name":"bark","tile_m":0.6}`

It reports the seam before and after (1 means the edge is no rougher than the picture itself) and returns a `layer` to paste into `surface_material`. Height, normal and roughness are guesses from brightness: good for bark, stone and cloth, wrong for anything with printed or painted patterns, so set `depth` to 0 there. Prompt for swatches: "flat top-down photo of ..., even light, no shadows, fills the frame".

## 4. Paint with an image model

1. `surface_views` `{"object":"Golem","name":"golem","views":"box6","size":1024}`
   Use `ring8` or `full10` for shapes with deep folds, `ring4` for things that stand on the ground.
2. Generate. Prefer the **sheet** (all sides in one picture): one generation shares one style, so the sides agree. Single views give more pixels but drift apart in colour and design.
   - Prompt: the material, then the `words` for each side in reading order, then "even flat lighting, plain dark background". Baked-in shadows and highlights look wrong once the object is lit again.
   - Name the material, not the creature. "Jade monkey" puts a second face on the underside; "polished jade with gold inlay" does not.
   - The picture must keep the outline. Use depth or normal control at full strength; a plain restyle without control will not line up.
3. `surface_project` `{"pack":"golem","sheet":"gen/golem_v1_sheet.png","size":2048,"unwrap":true}`
   Or single pictures: `{"pack":"golem","images":[{"view":1,"path":"gen/golem_1.png"},{"view":3,"path":"gen/golem_3.png"}]}`
4. `surface_check` `{"pack":"golem"}`, then look at it: `render` with `return_image` from an angle that was not in the pack.

Fix what is missing: `surface_views` `{"object":"Golem","name":"golem","controls":["current","missing","depth"]}` renders the paint so far and a white mask of bare spots. Inpaint only the white part, then project with `"mode":"fill"`, which never touches paint that is already there.

Side by side: when the sides of a sheet come back in different colours (small models such as SD 1.5 do this), paint the front alone, then repeat for each other side: `surface_views` with `current`, `missing` and `depth`, inpaint that one view, project with `"mode":"fill"`. Every new side then continues the paint it can already see.

Read the reports:

| You see | Do |
|---|---|
| `guessed` over 0.1 | Add views that look at the bare spots, or fill |
| Ghosted double detail | Pictures disagree. Raise `sharpness` to 12 or more, or go back to the sheet |
| Dark or background-coloured rims | Raise `edge_px` |
| `view_difference` still high after matching | The sides show different designs, not just exposure. Generate again |
| `surface_check` fails on one view | That picture lost the outline or fought its neighbours. Replace it |

After painting, `keep_material` true puts the paint under an existing metallic or rough material, and `surface_bake` turns both into engine maps.

## Free, on your own machine

`scripts/localpaint.py` in the repository sends a pack to a ComfyUI workflow you run, or to an open model through the diffusers library, and prints the `surface_project` call to make next. The server never runs it and has no network code, so ask the user to run it, or run it yourself where you have a shell:

```
python3 scripts/localpaint.py golem --workspace ~/BlenderAssets -p "mossy granite golem" --workflow depth_api.json
```

Put `{{prompt}}`, `{{depth_image}}`, `{{width}}`, `{{height}}` and `{{seed}}` in the workflow where the values go. For fill use `--mode fill --view 3` and an inpaint workflow with `{{init_image}}` and `{{mask_image}}`.

A paid image service works the same way: hand it the sheet and bring the file back into the workspace. Tell the user the price and get a yes before each paid generation.
