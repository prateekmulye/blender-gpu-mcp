---
name: acting-methods
description: Use when a character has to act - a scene, a reaction, a look, a gesture - in previs, animation or an AI-video prompt. Turns the published methods of Stanislavski (given circumstances, objectives, the through-line), Stella Adler (imagination, actions over feelings), Michael Chekhov (psychological gesture) and Ed Hooks (acting for animators) into an acting sheet per shot, then into pose_keys, shape_key and animate calls. Not for timing basics (animation-acting) or fight choreography (action-design).
when_to_use: Acting, performance, emotion, motivation, objective, subtext, beat, reaction, gesture, Stanislavski, Adler, Chekhov, method, character arc, blocking an actor, facial, eye line.
---

# Acting methods for CG performance

A character in Blender is an actor that never improvises: every choice must be written down before it is keyed. These methods are public teaching, cited in [reference.md](reference.md). Use them as working tools. Never write that a character is "acted like" a real actor, and never put a real person's name in an AI prompt.

## The acting sheet (one per shot)

Write `production/acting/<shot>.md` before posing anything. The performance-director agent writes it; the character-animator keys from it.

```
Shot: S03 Kitchen
Given circumstances: 2 a.m., her brother has just left for the war, she has not slept.   (Stanislavski)
Objective (verb + other person): to make him turn round.                                (Stanislavski: task)
Obstacle: he has already said goodbye.
Super-objective: to keep the family together.                                           (through the film)
Actions, one per beat: B1 to stall him (12 f) | B2 to shame him (20 f) | B3 to release him (30 f).   (Adler: actions, not feelings)
Imagination: she pictures his empty chair at breakfast.                                (Adler: imagination over memory)
Psychological gesture: PULL - both hands drawing something toward the chest.            (Chekhov)
Thinking beat: the hold where she decides, frames 40-58, eyes lead the head by 3 frames.   (the decision is visible before the move)
Subtext line for the AI prompt: "she reaches out, then lets her hand fall".
```

Rules that keep it playable:

- **Verbs, not adjectives.** "To plead", "to warn", "to test", "to dismiss". "Sad" cannot be animated; "to hide her tears from him" can.
- **One action per beat.** A beat changes when the tactic changes. Each beat gets its frame range on the shot's timeline.
- **The obstacle makes the scene.** If nothing stops the objective, there is no scene. Write it.
- **Emotion is a result.** Animate what she does to get what she wants; the audience supplies the feeling. Hooks: "It is not enough to endow a character with the illusion of emotion."

## From sheet to keys

Enable: `toolsets {"enable":["animation","advanced"]}`.

1. **Psychological gesture first, as a whole-body pose.** Pose the PG big (a full PULL with spine, arms and head), key it on the beat's middle frame, then pull it back to 20-40 % for the real pose. The trace of the PG stays in the line of action.
   `pose_keys` with `{"armature":"Rig","action":"S03_Acting","keys":[{"frame":40,"bones":{"Spine":{"rotation_deg":[12,0,0]},"Head":{"rotation_deg":[8,0,0]}}},{"frame":58,"bones":{"Spine":{"rotation_deg":[4,0,0]},"Head":{"rotation_deg":[-6,0,0]}}}],"easing":"EASE_IN_OUT"}`
2. **Eyes lead, head follows, body last.** Offset each by 2-4 frames on every change of thought.
3. **Thinking holds.** Hold the body 12-36 frames while something small keeps moving (breath, a blink, a finger). That hold is where the audience reads the decision.
4. **Face with shape keys.** Make brows and mouth shapes once with `shape_key`, then key their `value` with `animate`:
   `animate` with `{"target":"shape_keys/Key/key_blocks/BrowsUp","prop":"value","keys":[[38,0],[44,0.8],[60,0.3]],"easing":"EASE_IN_OUT"}`
5. **Status in the staging.** High status: still, upright, takes space, looks last. Low status: fidgets, makes itself small, looks first. Choose before you block.
6. **Check the silhouette.** Render the key poses small with `render` and `"return_image":true`. A pose must read as black on white.

## For an AI video model

A model cannot play an objective, but it can play a visible action. From the sheet, write the **actions** and the **PG** as physical verbs in plain words ("she steps toward him, stops, her hand rises then drops"). Keep feelings out of the prompt or keep them to one word. See ai-video-handoff for the rest of the prompt.

## Checklist before handing a shot on

- Every beat has a verb, a frame range and one visible change of tactic.
- The shot has one thinking hold.
- Eyeline matches the other character's position (180-degree rule, cinematography).
- The PG reads in the silhouette.
