---
name: film-traditions
description: Use when the user names a filmmaking tradition or market - Hollywood studio style, Indian popular cinema (Hindi, Telugu, Tamil and other industries, with song sequences, the interval and hero framing), anime, European art-house, or an animated-feature look - and the story, shot list, edit and look should follow that tradition's grammar. Gives the structure and visual rules of each, with sources, and what each means for the shot list and previs. Not a style-of-animation guide (animation-styles) or a genre guide.
when_to_use: Hollywood, Bollywood, Tollywood, Kollywood, Indian cinema, masala, song sequence, item song, interval, mass hero, anime, art-house, European cinema, tradition, market, audience, cultural style, blockbuster.
---

# Film traditions

The studio entry asks for a tradition because it changes structure, coverage and the edit, not only the look. Write the choice into `production/brief.md` (`tradition:`) and into `project` `style`. Sources are in [reference.md](reference.md). Learn the grammar; never copy a specific film's scenes, songs, characters or stars, and never put a real person's name in an AI prompt.

## Hollywood studio (classical continuity)

- **Structure:** a clear goal, rising obstacles, a midpoint turn, a crisis and a climax; usually three or four acts.
- **Coverage:** master, singles, over-the-shoulders and inserts; continuity editing that hides the cut (180-degree rule, eyeline match, match on action).
- **Edit:** emotion first (Murch's Rule of Six in edit-and-animatic).
- **Shot list impact:** plan a master per scene and coverage per beat; keep `move.why` honest.

## Indian popular cinema

- **Songs carry story.** A song sequence can be interior monologue, a dream, a courtship or a montage of time passing. It can leave realism behind: new costumes per verse, new places per verse. Plan each song as a mini-film with its own shot list section (`"song":"Title"` on those shots), a beat per verse and chorus, and a cut on the music.
- **The interval.** Feature films usually run with an intermission; the scene just before it (the "interval bang") is the one audiences carry into the break. Put a reversal or a reveal there. Mark it in the shot list (`"interval":true` on the last shot of the first half) and as a marker with `markers`.
- **Hero framing.** Entrances for the star are built up: low angle, slow motion, a reveal in parts (feet, hands, then face), backlight or hard sunlight, music hits. Senthil Kumar (RRR) has said he wanted to "present them in the best possible light" with light that is "majorly source-inspired".
- **Previs as the plan.** RRR's team used previs and stuntvis as "the starting point for production design, costumes, action and visual effects": do the same with `storyboard` and the action-director agent.
- **Shot list impact:** plan song blocks and the interval first, then the drama around them. Runtime is longer; scale the number of shots accordingly.

## Anime (Japanese TV and features)

- Strong key poses and holds, limited animation as a deliberate style (animation-styles), expressive still frames, background art carrying mood, impact frames and speed lines in action.
- **Shot list impact:** more held shots and pans across still art; budget animation where the story peaks.

## European art-house

- Longer takes, fewer cuts, natural light, ambiguity left for the audience, the frame held after the action.
- **Shot list impact:** fewer, longer shots; let `length` run; static or slow motivated moves.

## Animated feature (Western studio)

- Layout decides lens, staging and camera before animation (Disney's layout stage); acting is broad and clear; colour script plans mood across the whole film.
- **Shot list impact:** a layout pass with the layout-artist agent before any animation; a colour script in `production/look.md`.

## Mixing

Many films blend traditions. Write down which rules you keep from each, for example "Hollywood three acts, Indian song structure for two numbers, anime impact frames in the fights".
