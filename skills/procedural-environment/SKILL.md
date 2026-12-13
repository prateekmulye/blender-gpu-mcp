---
name: procedural-environment
description: Build terrain, scattered foliage or rocks and kitbashed structures with Geometry Nodes, modifiers and particle scattering, then freeze them into exportable meshes for game levels.
---

# Procedural environment

Enable: `toolsets {"enable":["advanced","vfx","modeling"]}`.

## 1. Terrain
- `add_primitive` plane (size 50-200 m). Then `add_modifier` `subdivision` with levels 5-6, or `mesh_edit` `subdivide`.
- Displace it with `modifier` (advanced): `{"object":"Terrain","type":"DISPLACE","props":{"strength":4}}` plus a texture through `set_props`. Or build a Geometry Nodes graph:
  1. `node_graph` with `create: true` and `tree: "node_groups/TerrainGN"`.
  2. Add nodes: Group Input, Set Position, Noise Texture, Combine XYZ, Group Output. Link them, and expose `Height` in `interface`.
  3. `modifier` `{"object":"Terrain","type":"NODES","props":{"node_group":{"ref":"node_groups/TerrainGN"}},"inputs":{"Height":6}}`.
- Use `describe` with `types: "geometry_node"` (or `shader_node`, `function_node`) plus an optional `filter` to list valid node types, and `describe` with `node: "<NodeType>"` to list its inputs, outputs and sockets before linking.

## 2. Scatter
- Instance assets with hair particles: `particles` with `{"emitter":"Terrain","kind":"hair","count":800,"render":"object","instance":"Rock","size":0.4,"size_random":0.6,"rotate":true}`. You can also use `render: "collection"` with a collection of variants.
- Or use a Geometry Nodes Distribute Points on Faces + Instance on Points graph for density masks.
- Freeze for export: `particles_to_objects` with `{"emitter":"Terrain","max":5000}`. It makes linked copies that share one mesh, which stays cheap in glTF.

## 3. Kitbash structures
- `mesh_edit` steps (extrude, inset, bevel, spin, bridge), `boolean` cuts, and `add_modifier` `array`/`mirror` for repetition. Use `curve_new` for rails and cables.

## 4. Export per chunk
- Apply modifiers on export (`export_model` does it). Split big levels into chunks of about 50 m, one GLB each, with `budget: "web"`.
- Colliders: `collider: "trimesh"` for terrain, `convex` for props.

## Check
- `mesh_info` for counts and non-manifold edges. `export_model` budget `pass: true`. Render a top-down `render` with `return_image` to review layout.
