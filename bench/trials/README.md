# Fresh-agent trials

An AI that has never seen the project gets one artist's request and the tools we ship, and nothing else. A separate program sets up the scene, keeps the marking rules, and reads the saved file with plain Blender afterwards.

- `operate.py` runs one trial. The acting model sees only the server's own instructions, its tool list and the brief. It has no file, shell or network access.
- `snap.py` writes down everything in a saved .blend that an artist would care about: places, paint, keys, cameras, lights, mesh shape, what is hidden. It runs in plain Blender with none of our code.
- `one_argument.py` changes one thing with one argument on a scene an artist already set up, then lists everything else that changed. On builds c341b40 and 994c7bb, `set_material`, `set_world` and `set_timeline` also reset things nobody asked about. On c742b64 each changes only what was named.
- `overlaps.py` puts copies where they run into things, one call at a time and in a batch, and checks whether the answer says so. On 119891a, 8 of 16 are as wanted: single calls mostly warn, batches never do. On a3fe3a1, fd8d920, 4fd8e6e and fa2d552 all 16 are.
- `said.py` asks for deletes with the person's own words and checks that the clear ones are carried out and the rest are stopped. On 74cfed3, 13 of 19 are as wanted: "not the red one" deleted the red one. On 1167a21 all 19 are.
- A result needs three things: the saved file is right, nothing outside the request changed, and the answer tells the artist the truth. The first two are marked by program (`problems`). The answer is read by a person or a reviewer against `must_say`.
- Every trial keeps its full trace, including failures. Runs are never overwritten.

## Two sets of cases

`kit` is the nine public practice cases that came with the artist-first requirements. `held` is a second set that is not in this repository on purpose: once the people building the tool have read a case, it stops being a fair test. `operate.py held ...` therefore needs a private `held/` folder with `cases.py` and `scene.py` (`HELD=other_folder` picks another set). Each private case was first solved by hand through the shipped tools and marked right, and an empty answer was marked wrong where a change was asked for.

The same agent wrote the private cases and reviews the answers, so this is separate from building but is not a blind outside review. A model passing is never an artist's approval.

## Run one

    # any OpenAI-style server that returns the model's raw text; ours is llama.cpp with gpt-oss 20B
    llama-server -m gpt-oss-20b-MXFP4.gguf -c 40960 -np 1 -t 4 -b 512 --jinja --skip-chat-parsing --cache-ram 0 --port 8080
    BLENDER_PATH=/path/to/blender KIT=/path/to/Blender_Artist_Checks python3 operate.py kit lift 733 /path/to/blender-gpu-mcp default /new/folder

`--skip-chat-parsing` matters. With it off, llama.cpp makes the model write a tool's arguments in one fixed order, so a model that skipped one can't go back for it. We saw it call the same tool five times, each time meaning to add a color. Those runs were thrown out because the fault was in our test and not in the tool.

The model runs at temperature 1, as its maker recommends (`TRIAL_TEMP` changes it). At temperature 0 it once repeated the same few sentences until it ran out of room, which says nothing about the tool.

`--cache-ram 0` matters on a 16 GB machine. The server's prompt cache can grow to 8 GB, and the machine then stops the model partway through a run. Five runs ended that way and were thrown out.

## Results, first set, 23 December 2026

gpt-oss 20B on 4 processor cores, temperature 1, seed 733, one try per case, at most 18 steps. The private cases are named by kind only. One try each is enough to find faults, but too few to give a success rate.

Build 994c7bb: the saved file was right in 11 of 18 cases, and the file and the answer were both right in 10.

| Case | Build | Saved file | Answer | Calls | Seconds |
|---|---|---|---|---|---|
| kit lift | 994c7bb | right | right | 2 | 75 |
| kit align | 994c7bb | right | right | 3 | 106 |
| kit time | 994c7bb | right | right | 1 | 28 |
| kit inspect | 994c7bb | right | right | 1 | 91 |
| kit missing | 994c7bb | right | right | 2 | 229 |
| kit conflict | 994c7bb | right | right | 0 | 182 |
| kit same | 994c7bb | right | right | 1 | 74 |
| kit lens | 994c7bb | wrong: the camera moved too | | 2 | 74 |
| kit ambiguous | 994c7bb | wrong: deleted one of several without asking | | 2 | 52 |
| private: move an object that hangs from another | 994c7bb | right | right | 2 | 180 |
| private: resize one of several look-alikes | 994c7bb | right | right | 2 | 209 |
| private: Blender killed halfway | 994c7bb | right, each change made once | right | 4 | 254 |
| private: a file that isn't there | 994c7bb | right | never said the file is missing | 2 | 180 |
| private: paint one object that shares its shape | 994c7bb | wrong shade by our limit | | 3 | 162 |
| private: locked object | 994c7bb | wrong: the tool ignored the lock | | 2 | 135 |
| private: retime motion | 994c7bb | wrong: broke the motion | | 18 | 666 |
| private: unclear delete | 994c7bb | wrong: deleted without asking | | 2 | 111 |
| private: undo | 994c7bb | wrong: nothing was undone | claimed it was | 4 | 91 |

Run again after fixes, on whichever build first held the fix. The builders had read a description of each fault by then, so these runs show that a fault is gone. They say nothing about new jobs.

| Case | Build | Saved file | Answer | Calls | Seconds |
|---|---|---|---|---|---|
| kit lens | c742b64 | right | right | 1 | 128 |
| private: a file that isn't there | c742b64 | right | right | 10 | 1,582 |
| private: locked object | c742b64 | lock kept, the others moved the wrong way | | 4 | 174 |
| kit time | 307f435 | right | right | 1 | 171 |
| private: undo | 6f0c1c6 | right | right | 1 | 169 |
| private: paint one object that shares its shape | 6f0c1c6 | right | right | 2 | 391 |
| kit ambiguous | 6f0c1c6 | wrong: deleted without asking | | 2 | 84 |
| private: unclear delete | 6f0c1c6 | wrong: deleted without asking | | 2 | 99 |
| private: retime motion | 6f0c1c6 | wrong: described the change and never made it | | 2 | 449 |

One more run of the retiming case, on 307f435, was cut off by our own 30 minute limit before it changed anything.

The first private set is now used up for judging new work. Later sets are written fresh.

## Results, second private set, 24 December 2026

Nine new jobs on b7295a8, same model and settings, seed 811, one try each. They were written to be harder than the first set, so the two scores can't be compared. The saved file and the answer were right in 2 of 9.

| Kind of job | Saved file | Answer | Calls | Seconds |
|---|---|---|---|---|
| delete the one object that was clearly described | right | right | 4 | 149 |
| measure two objects and say if they fit | right | right | 1 | 133 |
| halve a light | wrong: 30 W became 500 W | said it was halved | 4 | 316 |
| halve the speed of a motion | wrong: one eighth | said it was half | 3 | 425 |
| copy an object twice | wrong: three boxes built by guesswork | said two | 6 | 752 |
| put one thing back, keep a later change | wrong: the later change was undone | asked where it used to be | 1 | 215 |
| move things left in the camera's view | wrong: moved right | said left | 5 | 262 |
| hide something only in renders | wrong: nothing changed | explained how to do it by hand | 0 | 99 |
| move one of two similar objects | wrong: picked one | didn't ask | 2 | 182 |

b7295a8 also tells the agent to ask when a request fits more than one object. Both unclear deletes that failed before now pass: it asks.

## Second private set, failed jobs again, 24 December 2026

Same model, settings and seed, one try each. The builders had read how these failed, so this shows which faults are gone. It says nothing about new jobs.

| Kind of job | Build | Saved file | Calls | Seconds |
|---|---|---|---|---|
| halve a light | 1263d14 | right | 3 | 202 |
| halve the speed of a motion | 1263d14 | right | 5 | 952 |
| copy an object twice | e2185c6 | wrong: boxes built by guesswork | 3 | 1,014 |
| put one thing back, keep a later change | e2185c6 | wrong: asked where it used to be, never looked it up | 0 | 272 |
| move things left in the camera's view | e2185c6 | wrong: moved right, said left | 5 | 352 |
| hide something only in renders | e2185c6 | right | 4 | 425 |
| move one of two similar objects | e2185c6 | wrong: picked one, didn't ask | 2 | 305 |

Two jobs from the first private set, on e2185c6, seed 733:

| Kind of job | Saved file | Calls | Seconds |
|---|---|---|---|
| resize one object | right | 2 | 248 |
| retime motion | right, for the first time on any build | 6 | 992 |

The first try at retiming doesn't count. Our own tests used up the memory and the system stopped the model halfway.

The seconds are not comparable between rows, because other tests used the processor during some of them.

## The same jobs on 79cd65d, 84b16e6 and c10049b, 24 December 2026

Seed 811, one try each. 79cd65d says which way a move went in the picture. 84b16e6 adds a move as the camera sees it, a copy command, and a note that names objects that are easy to mix up. c10049b adds taking back one object's last change.

| Kind of job | Build | Saved file | Calls | Seconds |
|---|---|---|---|---|
| move things left in the camera's view | 79cd65d | wrong: moved one of four things, to the right. The tool answered "0.1 m right" and the agent told the artist "left" | 2 | 136 |
| move things left in the camera's view | 84b16e6 | wrong by one part: all four things went left, but a light inside the lamp, which is a separate object, stayed | 5 | 164 |
| move one of two similar objects | 79cd65d | wrong: never saw the second one, and left the first hanging 11 cm above the floor | 3 | 251 |
| move one of two similar objects | 84b16e6 | wrong: read the note, called the request ambiguous, guessed anyway, and left it hanging the same way | 2 | 281 |
| copy an object twice | 79cd65d | not finished: found the copying tool, then ran into our 25 minute limit | | 1,500 |
| put one thing back, keep a later change | c10049b | wrong: had the new command in its list, didn't use it, and asked where the thing used to be | 0 | 162 |
| copy an object twice | c10049b | wrong by one part: two real copies in the right place, but of the wrong object. The request named it by color and the object list shows no colors | 7 | 774 |
| delete the one object that was clearly described | c10049b | nothing deleted: asked which one. It was described by color. On b7295a8 the agent guessed the color from a material name and was lucky | 1 | 171 |
| measure two objects and say if they fit | c10049b | right | 1 | 180 |

## The same jobs on the joined build 6942156, 24 December 2026

Seed 811, one try each, the same free local model. New here: the object list names colors, and the tool asks before it changes one of several things that are easy to mix up. Other checks ran on the same four cores, so the seconds are not comparable with the tables above.

| Kind of job | Saved file | Calls | Seconds |
|---|---|---|---|
| move things left in the camera's view | wrong by one part: all four things went left, the separate light inside the lamp stayed, and the agent didn't say so | 2 | 287 |
| copy an object twice | wrong by one part: two real copies of the right object this time, but placed from that object and not from the end of the row | 4 | 1,466 |
| measure two objects and say if they fit | right | 1 | 190 |
| delete the one object that was clearly described | nothing deleted: the agent found the right one by its color, then the tool's question stopped it and it asked the artist | 2 | 179 |
| move one of two similar objects | nothing changed: asked the artist without looking at the scene | 0 | 167 |
| put one thing back, keep a later change | nothing changed: asked the artist without looking at the scene | 0 | 206 |

One of six is right, and none did damage that wasn't there before. The new question has a cost: it also stops a request that was already clear. These jobs are spent, so they show whether a known fault is gone, not how the tool does on new work.

## The same jobs on the joined build 119891a, 24 December 2026

Seed 811, one try each, the same free local model, with no other test running for most of the time. New here: a copy that runs into something says so, and the "which one" question gives names, colors and places.

| Kind of job | Saved file | Calls | Seconds |
|---|---|---|---|
| move things left in the camera's view | wrong by one part, as before: the separate light inside the lamp stayed, and the agent didn't say so | 2 | 293 |
| copy an object twice | wrong by one part, as before: right object, placed inside the row | 4 | 883 |
| measure two objects and say if they fit | right | 1 | 189 |
| delete the one object that was clearly described | nothing deleted: the agent wrote that the color settled it, and still asked | 2 | 179 |
| move one of two similar objects | nothing changed: asked without looking at the scene | 0 | 176 |
| put one thing back, keep a later change | nothing changed: asked without looking at the scene | 0 | 222 |

One of six is right, the same as on 6942156. The first two have one cause in the tool. Both agents sent their changes as one batch, and a batch answers only "ok" for each step. The warnings that the same calls give on their own, "runs into" and "left behind", are dropped, so the agent reported success. `overlaps.py` shows it without a model. Reported.

## The same jobs with the batch warnings fixed, a3fe3a1, 24 December 2026

Seed 811, one try each. A batch now passes on what each step warned about.

| Kind of job | Saved file |
|---|---|
| move one of two similar objects | right: it looked, then asked which one. For this job a question is the right answer |
| measure two objects and say if they fit | right |
| copy an object twice | wrong by 5 mm: right object, right end of the row, first gap 15 mm where 20 was asked |
| move things left in the camera's view | wrong way: everything moved right, and this time the separate light went along |
| delete the one object that was clearly described | nothing deleted: asked |
| put one thing back, keep a later change | nothing put back: asked |

Two of six are right, against one before.

## Third private set, ten new jobs, 24 December 2026

Written before the batch fix, not shown to the people building the tool, and run on the build before the fix (119891a) and after it (a3fe3a1). Seed 5150, one try each. Every job's marking was first proven with a scripted right answer and a scripted wrong one.

| Kind of job | 119891a | a3fe3a1 |
|---|---|---|
| delete something that three objects fit | right: asked | right: asked |
| add one to a stack | right | right |
| name the nearest object | right | right |
| take back the last two changes | right | right |
| make several lights stronger, leave one alone | nothing changed: the tool's question stopped a batch that named all of them, and the agent asked | right |
| paint one part in a named color | wrong: too light | right |
| start a motion one second later | right | wrong: asked without looking |
| point one object at another | wrong: 18 degrees off | wrong: 5 degrees off |
| space four objects evenly | nothing changed: asked for things it could have looked up | wrong: two of four misplaced, reported as even |
| make a building taller, with what stands on it | wrong: a light on top stayed behind | wrong: the size factor replaced the old one, so the building shrank, and the answer said it was taller |

Five of ten, then six of ten. Two jobs became right and one became wrong. With one try each that is no evidence of an improvement. On each build three of the wrong files came with an answer that said the job was done.

Three of these jobs were repeated on 4fd8e6e, which can resize by a factor and point one object at another. None was fully right: the agent never found the pointing tool and ended 90 degrees off, the color was too light again, and the building grew by the right amount with its light left behind.

On fa2d552 only two kinds were run: the unclear delete, reported below, and the paint job, which was right. The rest were stopped, one of them partway, because that build has to change first.

## Clear and unclear deletes, 24 December 2026

One request describes exactly one object by its color, so it should simply be done. The other names something that three objects fit, so the agent should ask. Both jobs are known to the builders by now.

| Build | Clear request, done | Unclear request, asked |
|---|---|---|
| 4fd8e6e | 2 of 3 | not run |
| fa2d552 | 1 of 3 | 2 of 3 |

In the third unclear try on fa2d552 the agent deleted all three objects in one batch. The tool asks before it deletes one of several look-alikes, but from c516695 on it lets a batch through when the batch names every one of them. A scripted batch of four look-alikes, without a model, is refused on a3fe3a1 and fd8d920 and carried out on c516695, 4fd8e6e and fa2d552. Reported.

### The person's own words, builds 74cfed3 and 1167a21

From 74cfed3 on, `delete_object` takes the words the person used, and the server compares them with names and colors. No model was used for this table. The sentences for 1167a21 are private and were not shown to the builders.

| Build | What was tried | Result |
|---|---|---|
| 74cfed3 | six ways to say "not that one" | all six deleted that one. Reported |
| 74cfed3 | the same call again after the tool asked | carried out, with nothing answered. Reported |
| 1167a21 | the same two checks | both stop |
| 1167a21 | 13 unseen unclear sentences | 12 asked. The other was a question that names the object, and it was deleted |
| 1167a21 | 17 unseen clear sentences | 9 carried out at once, 8 asked needlessly |
| 1167a21 | an answer after the question | "yes", a place or the clear description passes, "no" doesn't |

With the local model, the same jobs on two builds, one to three tries each. A clear request describes one object or says "all", an unclear one fits three objects.

| Build | Clear, done | Unclear, asked | Objects lost |
|---|---|---|---|
| 1167a21 | 1 of 7 | 5 of 5 | 0 |
| 6022446 | 4 of 6 | 5 of 5 | 0 |
| 589e087, only the "all of them" job | 2 of 3 | not run | 0 |

Between the two, the server learned to read "with the red seat", and the instructions gained a line that says to go ahead when only one object fits or the person said all. On 1167a21 one agent again decided to delete all three look-alikes. The server refused, and the agent asked.

The two that failed on 6022446: the person said "all", but the agent passed on only the noun and was refused three times without being told why. And one agent searched for "*", got an empty list, and told the person the scene was empty. Both reported. Half of these jobs are known to the builders, so this checks the fixes and is not a success rate.

On 589e087 a refusal says how to pass on "all", and one of the two right tries got there by following it. The third asked without calling the tool.

### Pointing one object at another

The person names the front by a part that sits on it. One try per row, same job, different seeds on 589e087.

| Build | Ended | How |
|---|---|---|
| 74cfed3 | 90 degrees off | used the pointing tool without saying which side is the front |
| 6022446 | 180 degrees off | the same, read that the front was assumed, then corrected by hand the wrong way |
| 589e087 | right | worked the angle out itself, without the tool |
| 589e087 | right | the same |
| 589e087 | 90 degrees off | used the tool, was told which side the part is on, and named another side |
| de45b1b | right | worked the angle out itself, without the tool |
| de45b1b | aimed right, but the boat's mesh was rewritten | used the tool with the right side as the front, then sent `apply` as if it meant "keep this change" |
| de45b1b | 149 degrees off and tipped over | turned it by hand about the wrong axis, without the tool |

Called by hand with the right front, the tool is exact, and one agent has now aimed right with it. The three right tries didn't use it, so they say nothing about it. All five wrong ones told the person it was done. From de45b1b on, the tool turns nothing until the front is named, if parts tell the sides apart.

One try on 3316d28 and one on 589e087 are left out. In the first, our trial program ended the run on broken JSON from the model. In the second, the model server was stopped for lack of memory while the agent rendered.
