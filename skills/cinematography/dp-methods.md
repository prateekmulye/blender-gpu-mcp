# Methods of working cinematographers, adapted to Blender

These are working methods that cinematographers have described in public interviews, written as choices you can make in a Blender shot. Use them as approaches ("large-format intimacy", "single motivated source"), never as an impersonation: do not write as these people, put their names in prompts for AI tools, or claim a shot is theirs. Sources are listed per section, checked 14 December 2026.

## Large-format intimacy (Hoyte van Hoytema on Christopher Nolan's IMAX films)

What he has described:

- On *Oppenheimer* (IMAX 65 mm and 65 mm), he treated **50 mm as the wide and 80 mm as the tight lens**, calling them "the two focal lengths that really touch the sweet spot of immersive-ness in IMAX". The 80 mm worked as a wide from further back. Faces dominate: "we wanted to be much tighter, so that you really feel the perspective and the intimacy." Close-ups were shot wide open (T1.4).
- He operated the roughly 50 lb IMAX camera on his shoulder in short bursts; cranes and dollies did the other moves.
- Light was naturalistic and not over-lit, often from outside windows to match daylight, relying on the negative's latitude.
- Colour carried the subjective story and black-and-white the objective one.
- Effects were done in camera with miniatures and practical elements; CGI was kept to a minimum.
- *The Odyssey* (2026) was shot entirely on IMAX 15-perf 65 mm film with the new IMAX camera, preserving the 1.43:1 frame on IMAX 70 mm prints.

In Blender:

- Format: `camera_lens` `sensor_mm` 70 (the IMAX 15-perf frame is about 70 × 49 mm), frame 1.43:1 (e.g. 2048 × 1432) or 1.90:1. With a 70 mm-wide sensor, 50 mm reads like a 25 mm and 80 mm like a 40 mm on a 36 mm sensor: wide and close at once. Put the camera near the face (0.8-1.5 m) and let the background fall away at f/1.4-2.
- Handheld bursts: short shots with the cinematography handheld noise, more pronounced in moments of panic, locked off elsewhere.
- Light: one large soft daylight source through a window (an `area` light outside a window opening) and nothing that announces itself.
- Practical first: model the real thing at scale (miniature logic), use the vfx toolset for real simulations rather than painted-on effects, and render passes for compositing.
- A two-look structure: one look per point of view (colour vs black-and-white via `render_settings` `contrast` `greyscale` on one scene).

Sources: [British Cinematographer, Oppenheimer](https://britishcinematographer.co.uk/hoyte-van-hoytema-asc-nsc-fsf-oppenheimer/), [Kodak, Oppenheimer](https://www.kodak.com/en/motion/blog-post/oppenheimer/) (a Kodak promotional interview), [CineD, The Odyssey on IMAX film](https://www.cined.com/how-christopher-nolan-shot-the-odyssey-entirely-on-imax-film-inside-the-new-keighley-camera/).

## Lean, motivated camera (Roger Deakins)

What he has said: "If the camera moves it's got to be for a reason"; he rejects "ostentatious camerawork or any extraneous move", preferring a "lean style" that focuses "on what's important in the film without any extraneous nonsense". Directors he works with describe him using as much natural or practical light as possible. He mostly shoots single camera and storyboards key work, while staying open on the day.

In Blender:

- Every move needs a story reason written in `shotlist.json` (`move.why`). If you cannot write one, lock the camera off.
- One camera per setup, chosen by staging, not multi-camera coverage.
- Light from the sources the audience can see (windows, lamps, fire): place an emissive practical and a matching invisible light that does the actual work.

Sources: [Hazlitt interview](https://hazlitt.net/node/10611811), [BAFTA](https://www.bafta.org/stories/roger-deakins-talks-cinematography-skyfall-and-the-coens).

## Natural light and the long take (Emmanuel Lubezki on *The Revenant*)

What was reported: shot "exclusively with natural light and period-correct firelight" ("I wanted to kill any artifice"); a narrow daylight window each day; long, choreographed takes where the camera tracks the actors handheld, on Steadicam or on a Technocrane, and the director described wide lenses showing one point of view so the audience experiences the attack.

In Blender:

- Light only with `world_sky` (sun and sky) plus fire or practical emitters; no fill lights. Pick the sun elevation and keep it consistent across a sequence.
- Long take: one camera, a location path with many keys planned on a top-down map, a wide lens (14-24 mm) close to the action so the frame stays subjective.

Source: [American Cinematographer, Wrap Shot: The Revenant](https://theasc.com/articles/wrap-shot-the-revenant).

## Source-motivated epic (K. K. Senthil Kumar on *RRR*)

What he described: ARRI Alexa LF in open gate protecting for 2.39:1; no fixed lens rules ("we didn't have a standard approach to lenses, like designating a lens only for close-ups"); extreme close-ups to get "into the minds of the characters"; a classical look with deep blacks; lighting that is "majorly source-inspired", for example putting a character "in direct sunlight, so he gets lots of attention" in a courtroom of alternating light and shade; and presenting the stars "in the best possible light" while keeping the story first. Key sequences were previsualised in Unreal Engine and stunt sequences with stuntvis, which he called "the starting point for production design, costumes, action and visual effects".

In Blender:

- 2.39:1, large-sensor look (`sensor_mm` 36-45), deep blacks (`render_settings` `contrast` `high`).
- Hero framing: a hard key on the hero (sun shaft through a window or gap), the rest of the room in shade; low angles for entrances.
- Previs is the plan for every department: render the previs early with `storyboard` and an animatic, and hand the frames to design, VFX and AI teams.

Source: [American Cinematographer, Shooting Stars for RRR](https://theasc.com/article/shooting-stars-for-rrr/).

## The animated feature DP and layout

In feature animation, layout turns the storyboard into the first 3D version of the film: the layout artist chooses the lens, f-stop, angle, staging and moves, may add or remove shots, and later polishes camera, framing and focus after animation (layout finaling).

In Blender: the layout-artist agent does this with `storyboard`, shot cameras and an animatic before any final lighting or animation. Source: [Walt Disney Animation Studios, Layout](https://disneyanimation.com/process/layout/).
