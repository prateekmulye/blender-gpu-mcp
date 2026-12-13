---
name: hero-frames
description: Render the AI-video handoff pack for every shot of an approved previs with handoff_pack - start and end frames at the delivery aspect, clay frames, depth, normals, edges, pose and exact camera, at a quality tier - plus prompts.md built from shotlist.json and each pack's prompt_facts.
argument-hint: "[shot names to render, default all] [tier: draft|standard|hero|cinema]"
disable-model-invocation: true
---

# /bgmcp:hero-frames

Shots: $ARGUMENTS (default: every shot in `shotlist.json`)

Load ai-video-handoff and lighting-and-color. The scene must already have the previs (`storyboard` cameras named `<shot> cam`).

1. `vse_info` in the Animatic scene, or `list_objects`, to confirm the shot cameras exist. Read shot frame ranges from `shotlist.json` (shots run back to back from frame 1).
2. Make sure the grade is on (`compositor` chain from lighting-and-color) and the resolution is the delivery size.
3. `toolsets` with `{"enable":["handoff"]}`. For each shot, `handoff_pack` with its camera and frame range, for example `{"shot":"S01","camera":"S01 cam","frames":[1,96],"tier":"standard"}` (tier from the arguments, default standard). Add `"sequence":true` for shots going to a control-video or video-to-video model (ai-video-handoff reference.md).
4. Write `prompts.md`: per shot, the asset names and action from the shot list, then the move, lens and seconds from that pack's `prompt_facts` (never retype them), then light and mood.
5. Show the user a contact sheet (four or six start frames with `return_image`) and the list of files. Do not start any paid generation: list the shots and ask which to generate.
