# Films as tool calls

`dragon-valley.json` is a whole film of 3 minutes 25 seconds as 20 tool calls: a list of `{"tool", "args"}`, played in order. It opens `mine.blend` (a valley made with `world_apply` and then changed by hand; not in this repository) from the workspace, builds the country and the dragons, flies them, and cuts 36 shots. Every value in it can be edited and the film played again. It needs the `core`, `dragon`, `editable`, `render` and `advanced` toolsets.
