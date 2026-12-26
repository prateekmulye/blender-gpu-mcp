# Films as tool calls

`dragon-valley.json` is an example to read: without the scene it opens, `mine.blend`, it does not play, and that scene (a valley made with `world_apply` and then changed by hand) is not in this repository. It is a whole film of 3 minutes 25 seconds as 21 tool calls, one on each line: a list of `{"tool", "args"}`, played in order. It opens the scene from the workspace, builds the country and the dragons, flies them, and cuts 36 shots. With the scene, every value can be edited and the film played again. It needs the `core`, `dragon` and `editable` toolsets.
