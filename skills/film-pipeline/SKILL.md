---
name: film-pipeline
description: Use for any short film, trailer, music video, AI film contest entry (Higgsfield and similar) or animated story. The master plan from idea to delivered video, what contest winners did, the shot-list format every other film skill reads, and which skill or command handles each stage. Not for a single still or product shot (product-turntable) or game assets (game-prop, game-level-design).
when_to_use: The user says film, movie, short, scene, trailer, story, episode, festival, contest, Higgsfield, previs, animatic, or wants to turn an idea into a video.
---

# Film pipeline: idea to delivered film

A film wins on story first, then on craft. The pipeline below keeps every stage connected through one file, `shotlist.json`, so nothing is retyped and nothing drifts. Mirror each shot's status in `project` (`{"action":"upsert","kind":"shot","item":{"id":"S01","status":"lit","camera":"Cam_S01","frames":[1,72]}}`) so the next session, or you after a long break, sees where every shot stands in one call.

## What the winners did (Higgsfield Global Film Festival 2026)

5,000 films, 176 countries, $1M in prizes, judged on **Directing & Storytelling, Visual Craft, Sound & Editing, Originality & Concept**. Sources are in [reference.md](reference.md).

- **One simple premise, told visually.** 1st place *Listen to Meh* (Purga Studio, about 5 min, no dialogue): a gaucho and a sheep that keeps returning to his roof. Rooted in the makers' own culture. Judge Alex Proyas: "funny, moving, thoughtful and visually inventive."
- **Designs locked before shots.** The same team designed the gaucho, sheep and farm first and used them as references in every shot.
- **A continuity system.** 2nd place *Fukushima* (about 3 min, one continuous shot) organised 3,118 assets, half of them locations, named every character, prop and location so prompts could refer to them by role, and regenerated only the broken frames of a clip (kept frames 1-49 and 121-168, redid 50-120). Paul W. S. Anderson praised its "excellent visual style and immersive sound work."
- **A world with one strong idea.** Honourable mentions: *FIX* (a world made of folded paper), *The Elevator* (nine floors, each stranger than the last), *ROAR* (a father and daughter in a dinosaur park).
- **Hybrid 3D plus AI works.** Higgsfield's own *Passport Rush* went hand-drawn boards, then Blender previs, then AI animation.

## The pipeline

| # | Stage | Output | How |
|---|---|---|---|
| 1 | Story | logline, beat sheet, 3-5 min runtime plan | `/bgmcp:shotlist` or the **story-director** agent |
| 2 | Shot list | `shotlist.json` in the workspace (format below) | same |
| 3 | Designs | character turnarounds, set and prop sheets | characters-and-consistency, environment-and-sets |
| 4 | Previs | sets, shot cameras with real lenses, moves, animatic MP4 | `/bgmcp:previs`, cinematography |
| 5 | Look | lighting, haze, grade on hero shots | lighting-and-color |
| 6 | Hero frames | start and end frame per shot, clay frame, depth and normal passes | `/bgmcp:hero-frames`, ai-video-handoff |
| 7a | Final pixels, AI route | image-to-video from the hero frames in the user's video tool | ai-video-handoff (ask before spending credits) |
| 7b | Final pixels, CG route | full render of each shot in Blender | `/bgmcp:shot`, animation-acting, film-vfx |
| 8 | Edit | cut, titles, sound, colour, delivery file | edit-and-animatic, editorial-exchange |
| 9 | Check | runtime, aspect, codec, rule checklist | `/bgmcp:festival-check` |

`/bgmcp:film` runs the whole thing with a check-in after stages 2, 4 and 6.

## Rules that keep a film good

- **Story beats before shots.** Every shot serves one beat. If a shot has no beat, cut it.
- **Runtime.** Plan seconds per beat. A 3:30 film at 24 fps is 5,040 frames, about 35-45 shots of 4-8 s.
- **Shot variety with purpose.** Establish (EWS/WS), then go closer as emotion rises (MS, CU, ECU). Cut wider to release.
- **Sound is half the film.** Plan sound and music per beat in the shot list, even when another tool makes it.
- **Lock designs, then shoot.** Never improvise a character's look per shot. Render turnarounds once and reuse them.
- **Continuity is a system.** One set in Blender seen from every camera keeps geography consistent. Name assets the same everywhere: `char_keeper`, `prop_kite`, `loc_hill`.
- **Fix frames, not films.** Re-render or regenerate only the broken range of a shot.

## Co-write a screenplay

Keep the working draft as editable UTF-8 Fountain. Use blank lines before and after scene headings and append a stable [Fountain scene number](https://fountain.io/syntax/#scene-headings), such as `EXT. COURTYARD - NIGHT #COURT-1#`. Keep its ID when rewriting or reordering the scene. This scene index handles headings and IDs and skips comments and notes. It does not parse dialogue or timing.

From the Blender GPU MCP source checkout or extracted release archive, save each reviewed working draft to a new, explicit revision. The workspace must already exist.

```bash
python3 scripts/screenplay.py --workspace /path/to/project save 1 /path/to/project/working.fountain
```

The command prints the archived path and SHA-256. Review or diff the archived draft in your editor. The operator alone runs approval with the SHA-256 they reviewed. Give the breakdown JSON to the story director to continue.

```bash
python3 scripts/screenplay.py --workspace /path/to/project approve 1 <reviewed-sha256>
python3 scripts/screenplay.py --workspace /path/to/project breakdown
```

Each version is a plain file in `screenplay/drafts/`. Saving another version leaves approval on the previously selected bytes. Keep edits in the working copy. Approval is a local operator step, and the workspace owner controls filesystem permissions.

For a screenplay-backed shot list, carry the breakdown's `script_revision` and `script_sha256` at the document level and each mapped `scene_id` on its shot. Keep the existing shot list shape and use the normal camera fields when invoking `storyboard`. After approving a new script revision, compare its scene IDs and headings with the prior breakdown, review which shots the script diff affects, and preserve unaffected shot IDs.

## shotlist.json

Write it to the workspace root. `storyboard` takes the camera fields directly. The other fields feed later stages.

```json
{"title":"The Last Kite","logline":"An old kite-maker flies his last kite at sunset.","fps":24,"aspect":"2.4:1","resolution":[1920,800],
 "assets":{"char_keeper":"Keeper: 70s, red coat, black conical hat","prop_kite":"red diamond kite","loc_hill":"windswept hill, lone stone house"},
 "shots":[
  {"name":"S01 Establish","beat":"Isolation","size":"EWS","angle":"eye","lens_mm":24,"length":72,
   "location":[-14,-22,3.2],"target":[0,0,2],"move":{"kind":"push","to":[-12.5,-19.5,3.0],"why":"we close in on his isolation"},"shift":[0,0.07],
   "aim":"House","light":"golden hour, sun behind house","sound":"wind, distant bell","caption":"A lone house. Sunset.",
   "prompt":"slow push-in, grass ripples in the wind, smoke from the chimney"}]}
```

- `size`: EWS, WS, MWS, MS, MCU, CU, ECU, OTS, POV, INSERT. `angle`: eye, low, high, overhead, dutch.
- `move.kind`: static, push, pull, truck, pedestal, crane, orbit, handheld, dolly_zoom. `to` is the end location. `why` (optional) is the story reason for the move in a few words, such as "we discover she is alone"; a move without one should probably be static (cinematography dp-methods).
- `shift`: lens shift `[x, y]` that places the subject off centre (see cinematography).
- `aim`: object the camera tracks. `prompt`: the motion and action to ask a video model for (stage 7a).
- Names are `S01 ...`, `S02 ...` so files sort and markers read well.

## Spending and rules

- Blender renders cost nothing. AI video credits cost money: quote and ask the user before any paid generation.
- Contest rules change per edition. Read the current rules before the first shot, especially: which tools may make AI imagery, whether audio must be AI-made, minimum length, aspect, watermark. The 2026 rules are summarised in [reference.md](reference.md).
