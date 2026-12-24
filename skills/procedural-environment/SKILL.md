---
name: procedural-environment
description: Build terrain, scattered foliage or rocks and kitbashed structures with Geometry Nodes, modifiers and particle scattering, then freeze them into exportable meshes for game levels.
---

# Procedural environment

Enable: `toolsets {"enable":["advanced","vfx","modeling"]}`.

## 1. Terrain
A plane has four corners, so it needs a grid before anything can shape it. `mesh_edit` `subdivide` makes one (up to 32 cuts a step). `add_modifier` `subdivision` goes up to `levels` 4 and rounds a bare plane's outline, so use it only on top of a grid.

Both ways below are run as written by `tests/faults.py`. Change the names and numbers to suit.

**With a displace modifier.** The quickest way, driven by one of Blender's textures:

```json tool=batch
{"atomic": true, "steps": [
  {"tool": "add_primitive", "args": {"kind": "plane", "name": "Hills", "size": 100}},
  {"tool": "mesh_edit", "args": {"object": "Hills", "steps": [{"op": "subdivide", "cuts": 32}, {"op": "subdivide", "cuts": 3}]}},
  {"tool": "run_op", "args": {"op": "texture.new"}},
  {"tool": "set_props", "args": {"target": "textures/Texture", "props": {"name": "HillsNoise", "type": "CLOUDS"}}},
  {"tool": "set_props", "args": {"target": "textures/HillsNoise", "props": {"noise_scale": 1.5, "noise_depth": 4}}},
  {"tool": "modifier", "args": {"object": "Hills", "type": "DISPLACE", "props": {"strength": 12, "mid_level": 0.5, "texture": {"ref": "textures/HillsNoise"}, "texture_coords": "LOCAL"}}}
]}
```

**With Geometry Nodes.** Sliders stay on the modifier, so the height can change later. The group needs `"create": "geometry"` and its own `Geometry` input and output:

```json tool=batch
{"atomic": true, "steps": [
  {"tool": "add_primitive", "args": {"kind": "plane", "name": "Terrain", "size": 100}},
  {"tool": "mesh_edit", "args": {"object": "Terrain", "steps": [{"op": "subdivide", "cuts": 32}, {"op": "subdivide", "cuts": 3}]}},
  {"tool": "node_graph", "args": {"tree": "node_groups/TerrainGN", "create": "geometry",
    "interface": [
      {"name": "Geometry", "in_out": "INPUT", "socket_type": "NodeSocketGeometry"},
      {"name": "Geometry", "in_out": "OUTPUT", "socket_type": "NodeSocketGeometry"},
      {"name": "Height", "in_out": "INPUT", "socket_type": "NodeSocketFloat", "default_value": 6},
      {"name": "Scale", "in_out": "INPUT", "socket_type": "NodeSocketFloat", "default_value": 0.05}],
    "nodes": [
      {"name": "In", "type": "NodeGroupInput"},
      {"name": "Position", "type": "GeometryNodeInputPosition"},
      {"name": "Noise", "type": "ShaderNodeTexNoise", "inputs": {"Detail": 6}},
      {"name": "Center", "type": "ShaderNodeMath", "props": {"operation": "SUBTRACT"}, "inputs": {"1": 0.5}},
      {"name": "Lift", "type": "ShaderNodeMath", "props": {"operation": "MULTIPLY"}},
      {"name": "Offset", "type": "ShaderNodeCombineXYZ"},
      {"name": "Move", "type": "GeometryNodeSetPosition"},
      {"name": "Out", "type": "NodeGroupOutput"}],
    "links": [
      {"from": ["Position", "Position"], "to": ["Noise", "Vector"]},
      {"from": ["In", "Scale"], "to": ["Noise", "Scale"]},
      {"from": ["Noise", 0], "to": ["Center", 0]},
      {"from": ["Center", 0], "to": ["Lift", 0]},
      {"from": ["In", "Height"], "to": ["Lift", 1]},
      {"from": ["Lift", 0], "to": ["Offset", "Z"]},
      {"from": ["In", "Geometry"], "to": ["Move", "Geometry"]},
      {"from": ["Offset", "Vector"], "to": ["Move", "Offset"]},
      {"from": ["Move", "Geometry"], "to": ["Out", "Geometry"]}]}},
  {"tool": "modifier", "args": {"object": "Terrain", "type": "NODES", "name": "Terrain", "props": {"node_group": {"ref": "node_groups/TerrainGN"}}, "inputs": {"Height": 20}}}
]}
```

- A graph is built on a copy and swapped in only when every step works, so a mistake leaves the earlier graph as it was.
- Check the result with `mesh_info` before going on: the vertex count and the height range should both have grown.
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
