---
name: film
description: Make a short film end to end with Blender - story, shot list, previs, look, hero frames, then the AI-video or full-CG route, edit and delivery check - pausing for the user's approval at each milestone.
argument-hint: "[idea, logline or path to shotlist.json]"
disable-model-invocation: true
---

# /bevel:film

Idea or shot list: $ARGUMENTS

Load film-pipeline first and follow its stages. If the user hasn't settled what, style and deliverable, run `/bevel:studio` instead. Use the agents for their parts: **story-director** (story and shot list), **screenwriter** (pages), **performance-director** and **action-director** (acting sheets, fights), **layout-artist** and **cinematographer** (cameras, look, frames), **character-animator**, **lighting-artist**, **editor**, **ai-video-supervisor** (hero frames, packs, prompts) and **shot-critic** (review after previs and after hero frames). Enable each agent's toolsets before you hand it work.

1. `blender_status` to learn the workspace path. If `shotlist.json` exists there, offer to continue from it.
2. Story and shot list: run the steps of `/bevel:shotlist`. **Stop and show the user** the logline, beat sheet, runtime and shot table. Wait for approval or changes.
3. Designs: character turnarounds and set blockout (characters-and-consistency, environment-and-sets).
4. Previs: run the steps of `/bevel:previs`. Send the animatic path and a contact sheet of first frames. Ask shot-critic for a review and fix what it flags. **Stop for approval.**
5. Look: light and grade the hero shots (lighting-and-color). Re-render the first frames.
6. Hero frames: run the steps of `/bevel:hero-frames`. **Stop and ask** which route: AI video (ai-video-handoff, quote costs first, never spend credits without a yes) or full CG render (`/bevel:shot` per shot).
7. Edit: cut final clips or renders in shot order with edit-and-animatic, add sound the user supplies or generates, titles and grade.
8. Run `/bevel:festival-check` on the export and report.

Keep `shotlist.json` the single source of truth: update it whenever a shot changes.
