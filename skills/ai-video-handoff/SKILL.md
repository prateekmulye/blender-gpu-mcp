---
name: ai-video-handoff
description: Use when Blender previs must feed an AI video or image tool (Higgsfield Cinema Studio, Seedance, Veo, Kling, Runway and similar) - rendering per-shot start and end frames, clay frames, depth and normal passes, character turnarounds and a prompt sheet so generated shots keep the same characters, sets, lenses and continuity. Also covers credit spending rules and contest compliance. Not for fully rendered CG shots (cinematography plus film-vfx).
when_to_use: AI video, image to video, start frame, end frame, keyframes for AI, reference images, Higgsfield, Seedance, Veo, Kling, Runway, consistent shots, hybrid pipeline, generate the shot.
---

# Handing Blender previs to an AI video tool

Blender gives exact control of space, lens, blocking and continuity. A video model gives final texture and motion. Use each for what it does best: lock composition in Blender, let the model paint and move.

## What to hand over per shot

| File | Why | How |
|---|---|---|
| `frames/S01_start.png` | start frame: composition, lens, light | `render` at the final aspect on the shot's first frame |
| `frames/S01_end.png` | end frame for start-to-end generation | `render` on the shot's last frame |
| `frames/S01_clay.png` | structure-only reference | `render` with `engine` `workbench` |
| `frames/S01_passes.exr` | depth (mist) and normals for depth-guided tools | `render_passes` with `["mist","normal"]` |
| `sheets/char_*.png` | character references (characters-and-consistency) | turnaround renders |
| `prompts.md` | one prompt per shot from `shotlist.json` | write it |

Steps for each shot in `storyboard`'s reply (`camera`, `frames`):

1. `set_props` with `{"target":"scene","props":{"camera":{"ref":"objects/S01 Establish cam"}}}`.
2. `set_props` with `{"target":"scene","props":{"frame_current":1}}`, then `render` with `{"output":"frames/S01_start.png","engine":"eevee","samples":64,"width":1920,"height":800,"look":"agx"}`.
3. Same for the last frame (`frames/S01_end.png`).
4. `render` with `{"output":"frames/S01_clay.png","engine":"workbench","width":960,"height":400}`.
5. `render_passes` with `{"output":"frames/S01_passes.exr","passes":["mist","normal"],"engine":"cycles","samples":4,"width":960,"height":400,"mist_depth":120}`.

Use the final delivery aspect for start frames: most tools crop or pad otherwise, and 1080p output follows the start frame's shape.

## Writing the prompt

One shot = one action. Structure: **subject (by asset name) + action + camera move + lens + light + mood + duration.** For example:

> char_keeper ties the last knot on prop_kite, looks up as wind lifts his coat. Slow push-in, 85 mm, shallow focus. Golden hour backlight, warm rim, haze. Quiet, tender. 4 s.

- Use the asset names from `shotlist.json` every time (the 2nd-place Higgsfield film named every asset by role).
- Describe motion, not the picture: the start frame already shows the picture.
- Keep each generation short (4-8 s). Cut on action between generations, and make the next shot's start frame continue the screen direction.
- If one part of a clip breaks, regenerate only that frame range where the tool allows it.

## Credits and rules

- **Blender renders are free. Generations cost money.** Before any paid generation, show the user the shot, the prompt and the quoted cost, and wait for a yes. Batch approvals per scene, not per click.
- Check the contest's current rules before generating. In the 2026 Higgsfield festival all AI video and images had to be generated inside its Cinema Studio project, Blender was allowed at any stage for non-AI work, and all audio had to be AI-generated (film-pipeline/reference.md).
- Never feed real people's photos or likenesses, or third-party IP, into a generation for a contest film.

## Bring the shots back

Put the generated clips in the workspace (`shots/S01_v1.mp4`), then cut them with edit-and-animatic: `strip_add` with `kind` `movie`, in shot-list order, replacing the animatic strips. Keep version numbers in names so the edit can swap takes.

## Check

Every shot in `shotlist.json` has a start frame, an end frame, a clay frame and a prompt. Start frames are the delivery aspect. File names match shot names.
