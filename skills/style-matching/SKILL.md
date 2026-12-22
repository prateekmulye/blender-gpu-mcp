---
name: style-matching
description: Use when a scene, shot or series needs a particular look - cartoon or anime, comic, oil painting, watercolor, claymation, blueprint, ink, film noir, photoreal, or the look of reference pictures - and the look has to be repeatable. Covers writing a style recipe from words, matching reference pictures with a measured loop, reading the closeness report without seeing the picture, keeping one look over many shots, stop-motion timing, and handing the same look to an image or video model.
---

# Style matching

Enable first: `toolsets` `{"enable":["style"]}`.

A style is a **recipe**: a file with 70 settings for light, background, materials, flat shading, lines, brush, paper, print dots, colour, lens, camera and motion timing. The same recipe, scene and seed give the same picture. It works on any mesh and any material, so nothing has to be prepared.

Pick the road:

| You have | Do |
|---|---|
| Words ("warm watercolor, thin lines") | `style_recipe`, then `style_apply` |
| Reference pictures | `style_match` |
| A recipe that is nearly right | `style_recipe` with only what changes |
| A picture and a doubt | `style_measure` |
| An image or video model to brief | `style_brief` |

## From words

`style_recipe` `{"name":"storybook","look":"watercolor","words":["warm","thin_lines"],"set":{"texture.amount":0.3}}`

Then `style_apply` `{"recipe":"storybook"}` and `render` as usual, without `look`.

- The order is look, then words, then `set`. A later one wins.
- `style_info` `{"section":"line"}` lists the exact settings of one section, with ranges. Ask for one section, not all.
- Lengths such as `line.width` are thousandths of the picture height, so a small test render and the final look alike.
- Every edit is a revision. `style_recipe` `{"name":"storybook","restore":1}` brings one back.
- `style_apply` `{"clear":true}` returns the scene exactly as it was. The style works on copies.

## From reference pictures

`style_match` `{"recipe":"harbor","references":["refs/a.png","refs/b.png"],"target":80}`

It renders small, measures, adjusts and stops at the target, at `max_renders`, or when nothing helps. Allow about 2 seconds per render on a 4-core CPU, so 5 minutes or more at the default limit. The references may show anything: only their look is used.

1. Say the kind if you know it: `"look":"clay"`. It saves renders and avoids a wrong guess between looks that measure alike, such as clay and thick paint.
2. Give 2 to 5 references of one look. One picture mixes its look with what it shows: a green meadow makes everything greener. `references_agree` is how alike they are to each other, and no match can be expected to beat it.
3. Hold what must not change: `"set":{"line.color":[0.1,0.1,0.3]}`, or `"adjust":["light","color"]` to leave the rest alone.
4. Look at `sheet`: the reference, the scene before, and the result, side by side. If you cannot see pictures, read `parts` and `falls_short`.
5. If it stopped at the render limit, run it again without references to go on from there. In one test that took a line drawing from 78 to 87. If it stopped because nothing helps, change the look or a setting yourself.
6. Always look at the picture too, or ask the user to. A photo of a night street once scored 81 with pale outlines around everything, because the search had started from the technical look.

| Closeness | Means |
|---|---|
| 100 | the same look |
| about 90 | the same recipe, small against large |
| 80 to 90 | the same kind of picture, small differences in colour or contrast |
| about 65 | same recipe, other scene: this is how much the subject alone matters |
| 50 | as different as two unrelated looks usually are |

Tell the user the number and what `falls_short` says. Never call it an exact match. The ruler measures look, not beauty and not drawing skill, and it cannot see what the picture shows.

## Without eyes

`style_measure` `{"references":["refs/a.png"]}` renders the scene and answers in sentences: "Too bright by 12 of 100 lightness steps: lower grade.exposure or light.key." Change the first one named, measure again, and stop when the number no longer moves.

`style_measure` `{"images":["refs/a.png"]}` alone describes a picture in words, tones and palette.

## One look over a whole film

- Match on one typical shot, then `style_apply` the same recipe in every shot. Do not match each shot by itself: the looks drift apart.
- Check the shots together: `style_measure` `{"images":["s1.png","s2.png","s3.png"],"recipe":"harbor"}`. Look at the odd one out in `each`.
- Timing is part of a style. `motion.hold` 2 is drawn animation on twos, 3 is stop motion. `style_measure` `{"sequence":"refs/clip"}` reads it from a folder of frames.
- Simulations are not held. Turn them into keys first with `sim_to_keys`.

## With an image or video model

`style_brief` `{"recipe":"harbor","subject_text":"a fishing boat at dusk"}` gives a prompt in fixed words, what to avoid, a palette, a seed and a styled start frame. Bring the result back into the workspace and measure it against the recipe. This tells you with a number whether the model kept the style. Tell the user the price and get a yes before each paid generation.

## Proof that it repeats

`style_replay` `{"recipe":"harbor"}` renders the logged best step again and compares every pixel. `"steps":"all"` does the whole run. Use `"device":"cpu"` in both when the pixels must be equal. Another machine or a GPU may differ in the last digit, and the report says so.

## Limits

- A scene has its own objects and colours. A match changes how they look, not what they are.
- Brush strokes follow the shapes in the picture. They are not one painter's hand.
- Lens and focus are never guessed from a reference. Set `camera.lens_mm` and `camera.fstop` yourself.
- A material without a Principled BSDF keeps its own colours. Lines, brush and grade still apply.
