---
name: game-prop
description: Model, unwrap, texture and export a game-ready prop (crate, barrel, weapon, furniture, building piece) as a GLB that loads in three.js and Bevy within a phone, web or desktop budget.
---

# Game prop: block-out to engine

Enable: `toolsets {"enable":["modeling","uv"]}` (add `advanced` for node materials).

## 1. Block out at real scale (meters, Z up)
- Start from `add_primitive` with `size` in meters. One unit is one meter, and a door is about 2.1 m.
- Shape it with one `mesh_edit` call. Select by rule, then edit:
  ```json
  {"object":"Crate","steps":[
    {"op":"select","by":"normal","direction":[0,0,1],"angle_deg":10},
    {"op":"inset","thickness":0.06},{"op":"extrude","distance":-0.04},
    {"op":"select","by":"sharp","angle_deg":40,"mode":"edge"},
    {"op":"bevel","offset":0.015,"segments":2}]}
  ```
- Cut details with `boolean` (exact solver), then check that `mesh_info` reports `watertight: true` and no zero-area faces.
- Curves (`curve_new` with `bevel_depth`) make pipes and cables. Text (`text_new`, then `convert`) makes signage.

## 2. Topology budget
- Phone props: under about 3k triangles. Web: under about 15k. Hero props on desktop: more.
- Use `add_modifier` `decimate` (ratio) or `kind: weld` when over budget. Bevels with 1 or 2 segments read well, so don't over-segment.

## 3. UVs
- `uv_unwrap` with `{"objects":["Crate"],"method":"smart","seams_from_sharp":40,"margin":0.01,"texel_density":512,"texture_size":1024}`.
- Check that `uv_info` shows `overlapping: false` and `out_of_bounds: 0`. Coverage above 0.5 is good.
- Use `uv_checker` with a `render` to see stretching. Then use `uv_checker` with `on:false`.

## 4. Materials
- `set_material` for PBR values: `base_color`, `metallic`, `roughness`, `emission_*`, `transmission`.
- For procedural looks use `node_graph` (advanced) on `materials/<name>/node_tree`. Bake it to textures before export: engines don't run Blender nodes.

## 5. Export and prove it
- `export_model` with `{"output":"models/crate.glb","objects":["Crate"],"budget":"phone","collider":"convex"}`.
- The reply has the triangle count, texture sizes, the budget verdict and a SHA-256 manifest (`.asset.json`). Fix every `problems` entry.
- Optionally render a hero still with `render` (`look: "agx"`) for the asset card.
