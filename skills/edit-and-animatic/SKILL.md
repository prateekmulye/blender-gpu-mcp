---
name: edit-and-animatic
description: Storyboard a sequence with a camera per shot, build an animatic with captions and crossfades, and cut a video edit with footage, music, titles, fades and transitions. Exports an MP4 with sound.
---

# Storyboard, animatic and edit

Enable: `toolsets {"enable":["video","render"]}` (and `grease_pencil` for drawn panels).

## 1. Storyboard in the 3D scene
- `storyboard` sets up the whole sequence in one call:
  ```json
  {"shots":[
    {"name":"Establish","length":48,"location":[0,-14,4],"target":[0,0,1],"lens_mm":28,"caption":"Village at dawn"},
    {"name":"Hero","length":36,"location":[1.5,-3,1.6],"target":[0,0,1.5],"lens_mm":85,"caption":"Zib looks up"}],
   "animatic":"Animatic","crossfade":6}
  ```
  It makes one camera per shot, with markers that cut between them, and an "Animatic" scene of shot strips with captions.
- Drawn boards: draw each panel with Grease Pencil on its own frames, so a shot's camera sees the panel.

## 2. Animatic and edit
- `scene_use` with `{"name":"Animatic"}` switches to the edit.
- Add material:
  - `strip_add` music: `kind: "sound"`, `path: "audio/theme.wav"`, channel 6.
  - Footage: `kind: "movie"` (its audio comes along) or `kind: "image"` with `sequence: true`.
  - Title: `kind: "text"`, with `font_size`, `location`, and `outline` or `box`.
- Shape it:
  - `strip_edit` trims (`trim`: [first, frame after last]), sets `fade_in`/`fade_out` and `volume` on the music.
  - Overlays: `opacity` and `blend` (`screen`, `multiply`).
  - Colour: `modifiers` such as `bright_contrast`.
  - `strip_split` cuts at a frame. `transition` adds cross, gamma_cross or wipe, and makes the overlap itself.
- Check `vse_info`: no unintended gaps, captions over the right shots, music covering the cut.

## 3. Export
- `render_animation` with `{"video":"renders/animatic.mp4","engine":"workbench","width":1280,"height":720}`. Workbench is fast for boards. Use eevee for look-dev animatics.
- Sound is muxed in automatically: AAC in MP4, Opus in WebM.
- `scene_use` back to the main scene when done.
- The cut goes on to Premiere, Resolve or Avid, or needs subtitle files: use the editorial-exchange skill.
