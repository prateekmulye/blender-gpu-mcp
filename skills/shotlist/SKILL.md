---
name: shotlist
description: Turn an idea or logline into a story (logline, beat sheet, runtime plan) and a shotlist.json with shot sizes, lenses, camera positions, moves, light, sound and AI prompts, ready for /bgmcp:previs.
argument-hint: "[idea or logline] [target runtime, e.g. 3:30]"
disable-model-invocation: true
---

# /bgmcp:shotlist

Idea: $ARGUMENTS

Hand the writing to the **story-director** agent with the idea, the runtime (default 3:30, at least 3:00 for festival entries) and any contest named. It returns the story and `shotlist.json`. Then:

1. Check the shot list against film-pipeline's format: every shot has `name` (`S01 ...`), `beat`, `size`, `lens_mm`, `length` (frames), `location`, `target`, `aim`, `light`, `sound` and `prompt`. The lengths add up to the runtime at the given fps.
2. Sanity-check framing with the cinematography frame math (distance × sensor height ÷ focal length ≈ the size's frame height).
3. Write `shotlist.json` and `story.md` (logline, synopsis, beat sheet with timings, characters, world rule, sound plan) to the workspace root (path from `blender_status`).
4. Show the user a compact table: shot, beat, size, lens, seconds, one-line action. Ask for changes before previs.
