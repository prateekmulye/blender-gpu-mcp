---
name: sculpt-and-paint
description: Use when shaping or painting by hand with Blender's own brushes - sculpting (clay strips, snake hook, pose, cloth, masks, face sets), texture painting on a picture or across UDIM tiles, vertex colours, skin weights, hair grooming, and drawing, tinting or erasing Grease Pencil. Says how to place strokes from measurements, which brush does what, and how to check each pass.
---

# Sculpt and paint with Blender's brushes

Enable: `toolsets {"enable":["brushes","sculpt"]}`. A stroke is a list of world points. The path snaps to the surface, so roughly right is enough.

## 1. Know where the surface is
1. `object_info` gives the bounds. Work out points from them: on a 2 m ball at the origin, the front is `[0,-1,0]`.
2. Give the mesh enough points for the detail you want: `sculpt_prepare` with `{"name":"Head","method":"voxel","voxel_size":0.03}`. A brush can't make detail smaller than the faces.
3. `brush_info` with `{"mode":"sculpt"}` lists the brushes. Add `brush` to see its settings and their ranges.

## 2. Sculpt, large to small
| To do this | Brush |
|---|---|
| Move big forms | Grab, Elastic Grab, Snake Hook (pull out horns, tentacles) |
| Build up mass | Clay Strips, Clay, Blob, Inflate/Deflate |
| Cut lines and folds | Crease Sharp, Draw Sharp, Pinch/Magnify |
| Plane down | Flatten/Contrast, Scrape/Fill, Trim, Plateau |
| Bend a limb | Pose |
| Cloth folds | Drag Cloth, Grab Cloth, Pinch Folds Cloth, Bend/Twist Cloth |
| Even out | Smooth, Relax Slide |

- Brow ridge on both sides: `brush_stroke` with `{"object":"Head","mode":"sculpt","brush":"Clay Strips","radius":0.15,"symmetry":["x"],"strokes":[{"path":[[0.1,-1,0.3],[0.5,-0.85,0.35]]}]}`.
- Pull-type brushes take hold at the first point and pull to the last: `brush_stroke` with `{"object":"Head","mode":"sculpt","brush":"Snake Hook","radius":0.2,"strokes":[{"path":[[0.4,0,0.9],[0.7,0,1.4],[0.6,0,1.9]]}]}`.
- `invert` digs instead of raising.
- Protect a part first: `brush_shape` with `{"object":"Head","action":"mask","shape":"box","points":[[-1,0,-1],[1,0,0]],"view":"front"}`. It covers everything behind the box too. Undo it with `unmask`.
- Cut off, fill in or flatten with `brush_shape` actions `trim`, `add` and `flatten`.

## 3. Paint a picture
1. `paint_canvas` with `{"action":"new","object":"Head","image":"Skin","width":2048,"color":[0.6,0.4,0.3]}` makes the picture and a UV map if there is none.
2. For close-ups, spread the UVs first: `udim_layout` with `{"objects":["Head"],"tiles":4}`, then `paint_canvas` with `{"object":"Head","image":"Skin","tiles":"auto"}`. Strokes cross tile borders by themselves.
3. Paint: `brush_stroke` with `{"object":"Head","mode":"image","brush":"Paint Soft","color":[0.8,0.2,0.2],"radius":0.15,"strength":0.6,"strokes":[{"path":[[0.45,-0.85,-0.1]]}],"symmetry":[]}`.
4. Keep changes separate: `paint_canvas` with `{"action":"layer","object":"Head","image":"Dirt","blend":"multiply","opacity":0.7}`, then paint with `"image":"Dirt"`.
5. Break up flat colour with a pattern: add `"mask_texture":{"pattern":"clouds","scale":2}` to the stroke.
6. `paint_canvas` with `{"action":"save","image":"Skin","output":"textures/skin.png"}` writes the file, one per tile.

`symmetry` works for meshes in sculpt, vertex and weight modes. In image mode, give both strokes.

## 4. Colours, weights, hair, drawings
- Vertex colours: mode `vertex`. Skin weights: mode `weight` with `group` and `weight`. A smooth fade between two points: `brush_shape` with `{"object":"Head","action":"weight_gradient","shape":"line","group":"Neck","points":[[0,0,-1],[0,0,0]]}`.
- Hair (a Curves object): mode `hair` with Add, Comb, Cut, Grow/Shrink, Puff, Smooth.
- Grease Pencil: `gp_draw`, `gp_sculpt`, `gp_vertex` and `gp_weight`. `brush_shape` has `erase`, `trim_lines` (cut up to the crossing) and `carve_lines` (open a gap).

## 5. Check every pass
- Each reply says how much changed. A `warning` means the stroke missed: check the path against the bounds.
- `render` with `return_image` after each pass, from two sides.
- `checkpoint` before a risky pass. Cloth, Snake Hook and Density strokes come out slightly differently each time, so save the one you like. Other brushes repeat, unless the path runs exactly along a line of edges on a perfectly even mesh (the middle of a new sphere): there Blender now and then takes the other side. Slant the path a little if you need the same result again.
- Not possible here: the whole-mesh cloth filter, freehand pen and bend tools for drawings and hair, and old particle hair.
