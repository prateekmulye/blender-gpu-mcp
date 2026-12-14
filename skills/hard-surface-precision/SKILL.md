---
name: hard-surface-precision
description: Use when a part needs exact dimensions and clean solid topology - brackets, flanges, plates with hole patterns, enclosures, nuts, shafts, pipes, furniture, kitbash pieces, 3D-print or CAD handoff (STEP, 3MF, STL). Builds the part in milliseconds with the in-server precision kernel (a fork of Sculta), checks it, then places it in Blender for materials, UVs, render and game export. Not for organic shapes (sculpt-to-game-character) or loose set dressing (environment-and-sets).
when_to_use: hard surface, mechanical part, CAD, precise dimensions, millimeters, bolt holes, hole pattern, chamfer, fillet, bevel, shell, hollow, enclosure, bracket, flange, nut, shaft, pipe, revolve, lathe, 3D print, STEP, 3MF, STL, watertight, manifold, kitbash.
---

# Hard-surface parts with the precision kernel

The `precision` toolset builds solids inside the server: exact booleans, bevels, shells, patterns, revolves and sweeps run in Rust in a few milliseconds and Blender is not touched until you place the result. Every part is checked for watertightness after every statement, and strict mode rolls a script back when a step would break it.

Enable it once: `toolsets` with `{"enable":["precision"]}`.

## 1. Build in one script

Write the whole part as one Sculta-Pipe script: a base primitive, then a pipe of operations. Dimensions are meters unless you set `units("mm")`. Z is up.

`precise_model` with `{"code":"flange = box(4, 2, 0.4) | cut(cyl(0.5, 1)) | cut(cyl(0.25, 1), at=[(1.4,0.5,0),(-1.4,0.5,0),(1.4,-0.5,0),(-1.4,-0.5,0)])","preview":true}`

- One `cut(..., at=[...])` makes a whole hole pattern in a single boolean.
- `z0=` puts a primitive's bottom on a height, so stacked sections meet exactly: `shaft = cyl(0.9, 0.4, z0=0) | add(cyl(0.5, 1.2, z0=0.4))`.
- Bevel by edge group, not by index: `nut = cyl(1.0, 0.8, segs=6) | bevel(outer_rim, 0.1) | cut(cyl(0.5, 1))`.
- Hollow with `shell`: `case = box(2.4, 1.6, 1.0, z0=0) | bevel(vertical, 0.15, segs=3) | shell(0.15, open_top=true)`.
- Turned parts come from a profile: `revolve([(0,0),(0.65,0),(0.65,0.2),(0.2,1.4),(0,1.6)])`.
- Each statement names a part. Parts persist between calls, so edit with `flange = flange | cut(...)`.

The reply gives each part's vertex and face count, `WT=ok` when watertight, genus, volume and bounding box. Read the bounding box against the brief before doing anything else.

## 2. Check

- `precise_inspect` with `{"lint":true}` finds overlapping parts, floating parts, slivers and thin walls across the whole assembly.
- `precise_inspect` with `{"part":"flange"}` lists recognized features (holes and their radii, bosses, planes), which is the quickest way to confirm a hole pattern.
- Use `precise_tx` with `{"action":"checkpoint","tag":"base"}` before a risky step, and `{"action":"rollback","tag":"base"}` if it goes wrong.

## 3. Hand off

- To Blender, for materials, UVs, rendering, animation or game export: `precise_place` with `{"collection":"Parts"}`. Objects keep the part names. Placing again replaces the mesh and keeps the object's materials, so you can iterate on shape after shading. Then use the usual tools, for example `export_model` with `{"output":"models/flange.glb","objects":["flange"]}`.
- Straight to a file: `precise_export` with `{"output":"cad/flange.step"}` (also `.3mf`, `.stl`, `.obj`, `.glb`, `.svg` for a dimensioned drawing, `.png` for a preview).

## Choosing between precision and Blender modeling

| Need | Use |
|---|---|
| Exact dimensions, holes, chamfers, shells, assemblies | precision |
| Many quick iterations on a mechanical shape | precision (milliseconds per try) |
| Organic or sculpted shapes | sculpt toolset |
| Edits on an existing Blender mesh, modifier stacks, geometry nodes | modeling and advanced toolsets |
| A precise base, then artistic detail | precision, then `precise_place`, then modeling |

Measured on Sculta's 12-task hard-surface benchmark (Linux container): all 12 parts pass the strict checks, at about 5 ms per part from script to exported GLB, against about 210 ms per part when the same parts are built with Blender booleans through this server.
