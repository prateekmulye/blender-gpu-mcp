---
name: festival-check
description: Check a finished film file against a contest's delivery rules - runtime, resolution, aspect, frame rate, codec, audio track - and walk through the rules that a file can't prove (tools used, AI audio provenance, watermark, likeness and IP).
argument-hint: "[video path in the workspace] [contest name, default Higgsfield]"
disable-model-invocation: true
---

# /bevel:festival-check

File and contest: $ARGUMENTS

1. Find the current rules for the named contest (web search; film-pipeline/reference.md has the 2026 Higgsfield rules, which may be out of date). Say which edition you checked.
2. Read the file's facts. If a shell is available: `ffprobe -v error -show_entries format=duration:stream=codec_type,codec_name,width,height,r_frame_rate -of json <file>`. Otherwise load it with `strip_add` (`kind` `movie`) in a scratch scene (`scene_use` with `create` `true`) and read `vse_info`.
3. Report a table: rule, required, actual, pass or fail. Include at least: minimum and recommended runtime, container (MP4 or MOV), resolution (up to 4K), aspect (16:9 or 21:9 recommended for Higgsfield), audio present.
4. Then list the rules a file can't prove and ask the user to confirm each: where every AI image and video was generated, which AI tool made each audio file (keep a list), watermark and packshot present, no real person's likeness or voice, no third-party IP, social post ready.
5. Never submit anything. Submitting is the user's step.
