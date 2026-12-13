---
name: hero-frames
description: Render the AI-video handoff kit for every shot of an approved previs - start and end frames at the delivery aspect, clay frames, depth and normal passes - plus prompts.md built from shotlist.json.
argument-hint: "[shot names to render, default all]"
disable-model-invocation: true
---

# /bgmcp:hero-frames

Shots: $ARGUMENTS (default: every shot in `shotlist.json`)

Load ai-video-handoff and lighting-and-color. The scene must already have the previs (`storyboard` cameras named `<shot> cam`).

1. `vse_info` in the Animatic scene, or `list_objects`, to confirm the shot cameras exist. Read shot frame ranges from `shotlist.json` (shots run back to back from frame 1).
2. Make sure the grade is on (`compositor` chain from lighting-and-color) and the resolution is the delivery size.
3. For each shot, follow ai-video-handoff's five steps: scene camera, start frame, end frame, clay frame, passes. Use `samples` 64 (EEVEE) for start and end frames.
4. Write `prompts.md`: per shot, the asset names, action, move, lens, light, mood and seconds, from the shot list.
5. Show the user a contact sheet (four or six start frames with `return_image`) and the list of files. Do not start any paid generation: list the shots and ask which to generate.
