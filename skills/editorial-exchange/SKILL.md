---
name: editorial-exchange
description: Move an edit between Blender's video editor and Premiere Pro, DaVinci Resolve, Avid Media Composer or another editor as OpenTimelineIO (.otio) or EDL, check a timeline file frame by frame, relink media, and read or write subtitle files (.srt, .vtt).
when_to_use: Use when a cut has to leave Blender for another editing program or come back from one, when someone sends an .otio, .edl, .srt or .vtt file, or when they mention turnover, conform, relink, offline and online edit, captions or subtitles.
---

# An edit in and out of Blender

Enable: `toolsets` with `{"enable":["editorial","video"]}`.

## Which file

| The other program | Send | Why |
|---|---|---|
| DaVinci Resolve | `.otio` | All tracks, dissolves, speeds, markers. Position, scale, crop and opacity go as Resolve's own settings. |
| Premiere Pro (current versions) | `.otio` | Cuts, speeds and markers. Ask the editor to check every speed change and dissolve after opening. |
| Avid Media Composer 2025.6 or later | `.otio` | Older versions take an EDL. |
| Anything old, or a grading or conform suite | `.edl` | One file per picture track (`cut.edl`, `cut_V2.edl`), four sound tracks, no titles. |

This server checks the files against its own readers and the official OpenTimelineIO library. **It has not opened them in Premiere, Resolve or Avid.** Say so, and ask for one test import before a deadline depends on it.

## Send a cut out

1. `vse_info`: is this the right scene, with no gaps nobody meant?
2. Export:
   `edit_export` with `{"output":"turnover/reel1.otio"}`
   - 3D scenes in the edit are not media. Add `render_scenes` to make ProRes movies of them, with handles for the editor:
     `edit_export` with `{"output":"turnover/reel1.otio","render_scenes":true,"handles":12}`
   - The receiver works on another computer: give the folder where they will put this workspace:
     `edit_export` with `{"output":"turnover/reel1.otio","links":"path","media_root":"D:/show"}`
   - An old system that needs short reel names:
     `edit_export` with `{"output":"turnover/reel1.edl","reels":"short","start_timecode":"01:00:00:00"}`
3. Read the reply. `read_back.frames_different` must be 0. Tell the user everything in `left_out` and `notes`: those parts are not in the file.
4. Media is linked, not copied. Send the media folder too.

## Bring a cut in

1. Put the timeline file and the media in the workspace. Media elsewhere on the computer is never opened.
2. Look first: `edit_info` with `{"path":"in/reel1_v3.otio"}`. An EDL does not say its frame rate, so ask: `edit_info` with `{"path":"in/reel1_v3.edl","fps":23.976}`.
3. `missing` lists media that was not found, or that has several files of the same name. Name one folder to settle it.
4. `edit_import` with `{"path":"in/reel1_v3.otio","scene":"Reel 1 v3","media_folder":"in/media"}` makes a new scene and leaves the old edit alone. Missing clips become dark red strips that keep their place, and go back out with their original address.

## What changed since the last version?

`edit_check` with `{"path":"in/reel1_v3.otio","scene":"Reel 1 v2"}` compares every frame of every track and says where they part.

## Subtitles

- In: `subtitles_import` with `{"path":"subs/en.srt"}`. Files that count from one hour: add `"offset_seconds": -3600`.
- Out: `subtitles_export` with `{"output":"subs/en.vtt","channels":[5]}`. Name the channels, or titles are written as subtitles too.
- The reply lists lines that are too long, too fast or too short to read. Fix those with the user, since a cut in the words is their call.
- Burned-in subtitles need no file: render the scene with the text strips on.

## Limits to say out loud

- Speeds are constant for each clip. A speed ramp stays in Blender: split it into parts of one speed.
- At fractional speeds (50%, 125%) Blender itself may draw a neighboring frame. The file still holds the exact times.
- Grades, effects, blurs and adjustment layers stay in Blender. Render those shots and cut the renders in.
- Titles travel as words. The receiving program picks its own look.
- No AAF and no Final Cut XML.
