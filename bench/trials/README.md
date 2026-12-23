# Fresh-agent trials

An AI that has never seen the project gets one artist's request and the tools we ship, and nothing else. A separate program sets up the scene, keeps the marking rules, and reads the saved file with plain Blender afterwards.

- `operate.py` runs one trial. The acting model sees only the server's own instructions, its tool list and the brief. It has no file, shell or network access.
- `snap.py` writes down everything in a saved .blend that an artist would care about: places, paint, keys, cameras, lights, mesh shape, what is hidden. It runs in plain Blender with none of our code.
- `one_argument.py` changes one thing with one argument on a scene an artist already set up, then lists everything else that changed. On builds c341b40 and 994c7bb, `set_material`, `set_world` and `set_timeline` also reset things nobody asked about. On c742b64 each changes only what was named.
- A result needs three things: the saved file is right, nothing outside the request changed, and the answer tells the artist the truth. The first two are marked by program (`problems`). The answer is read by a person or a reviewer against `must_say`.
- Every trial keeps its full trace, including failures. Runs are never overwritten.

## Two sets of cases

`kit` is the nine public practice cases that came with the artist-first requirements. `held` is a second set that is not in this repository on purpose: once the people building the tool have read a case, it stops being a fair test. `operate.py held ...` therefore needs a private `held/` folder with `cases.py` and `scene.py`. Each private case was first solved by hand through the shipped tools and marked right, and an empty answer was marked wrong where a change was asked for.

The same agent wrote the private cases and reviews the answers, so this is separate from building but is not a blind outside review. A model passing is never an artist's approval.

## Run one

    # any OpenAI-style server that returns the model's raw text; ours is llama.cpp with gpt-oss 20B
    llama-server -m gpt-oss-20b-MXFP4.gguf -c 40960 -np 1 -t 4 -b 512 --jinja --skip-chat-parsing --port 8080
    BLENDER_PATH=/path/to/blender KIT=/path/to/Blender_Artist_Checks python3 operate.py kit lift 733 /path/to/blender-gpu-mcp default /new/folder

`--skip-chat-parsing` matters. With it off, llama.cpp makes the model write a tool's arguments in one fixed order, so a model that skipped one can't go back for it. We saw it call the same tool five times, each time meaning to add a color. Those runs were thrown out because the fault was in our test and not in the tool.

The model runs at temperature 1, as its maker recommends (`TRIAL_TEMP` changes it). At temperature 0 it once repeated the same few sentences until it ran out of room, which says nothing about the tool.
