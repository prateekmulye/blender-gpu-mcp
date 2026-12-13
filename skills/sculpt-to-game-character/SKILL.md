---
name: sculpt-to-game-character
description: Sculpt a character or creature, make a game-ready low-poly copy with a baked normal map, rig and skin it, key a few animation clips and export a skinned GLB that plays in three.js and Bevy.
---

# Sculpt to game character

Enable: `toolsets {"enable":["sculpt","animation","modeling"]}`.

## 1. Base and sculpt
1. Block the silhouette from primitives: `add_primitive` for head, torso and limbs, then `join_objects`.
2. Run `sculpt_prepare` with `method: "voxel"`. Use `voxel_size` 0.01-0.02 for a body about 2 m tall. The mesh comes out watertight and even.
3. Sculpt in passes of up to 64 strokes per `sculpt_stroke` call, with `symmetry: ["x"]`:
   - big forms first: `clay` and `inflate` with radius 0.1-0.2
   - then `crease` and `pinch` for folds
   - `smooth` between passes
   - `grab` with `offset` to adjust proportions
4. `sculpt_detail` adds procedural skin or rock noise (scale, strength).

## 2. Game mesh and normal map
1. `sculpt_lowpoly` with `{"name":"Hero","into":"Hero_low","triangles":4000}`. Use about 4k triangles for phone, 15k for web, 40k for desktop heroes.
2. `bake_normals` with `{"high":"Hero","low":"Hero_low","output":"textures/hero_normal.png","size":2048}`. It unwraps if needed and wires the map into the material.

## 3. Rig and skin
1. `armature_new` with a bone list: hips, then spine, chest, neck, head, plus upper/lower arm and leg bones. Bones need `head`/`tail` in meters and `parent` names. Keep deform bones only.
2. `rig_bind` with `{"armature":"Rig","meshes":["Hero_low"],"weights":"auto"}`. Read the report: every vertex should be weighted, and no bone should have zero vertices unless it's intended.

## 4. Animation clips
- `pose_keys` keys bone rotations per frame for each clip, with `action` set to the clip name (Idle, Walk, Jump). Set `cycle: true` for loops.
- `shape_key` makes facial morphs (blink, smile) by region. Key them with `animate`.
- `nla_strip` lays clips out. `bake_anim` turns IK and constraints into plain keys before export.
- Check `anim_info`: every action should have channels and a frame range.

## 5. Export
- `export_model` with `{"output":"models/hero.glb","objects":["Hero_low"],"budget":"web"}`. The armature comes along, and actions become separate clips.
- In three.js, every clip plays with AnimationMixer. In Bevy, the clips load as AnimationClips with a skin. The repo's tests/web-check and tests/bevy-check prove both.
