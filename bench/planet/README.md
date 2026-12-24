# The planetary addendum, repeated

The addendum came with its own test package, measured on c341b40. `run.sh` runs that package's scripts, unchanged, on any build. These results are from 24 December 2026 with plain Blender 5.3.0 on Linux, 4 processor cores and no graphics card. The package isn't in this repository.

Three builds: c341b40 (the addendum's own), b7295a8 (faults work) and d2bc18d (the merged editable worlds build). Exit code 0 from `precision` only means the calls returned, so read the saved values.

| What was tried | Addendum, c341b40 | Here, all three builds |
|---|---|---|
| Move an object 1 mm at 8,192 m | stores 0.9765625 mm, reports success | same |
| Move an object 1 mm at 1,000,000 m | stores nothing, reports success | same |
| Reuse an old point number after the curve is reversed | accepted, changes another point | same |
| Scatter with count 5 and max 3 | makes 5 | same |
| Count a node ring of 1,000 copies | `world_report` says 0 | same |
| Tools that describe their output | 0 of 256 | 0 of 256, 0 of 259, 0 of 277 |
| "Move the middle control point of the engine cable" | `traffic_new` first, `set_props` missing | same |
| Sculpt edit with a stale or too fine offset | refused | same |
| Move one point 1 mm beside 1,000,000 copies | only that point moves, 3 points' automatic handles follow | same |
| Rerender 3 of 12 frames and copy 9 known to be safe | 2.92 times faster, all frames match | 2.75 to 3.32 times faster, all frames match |
| 8 samples instead of 32 | 50.6% less time, 35.2% more error | 68% to 76% less time, 35.2% more error |

The full numbers for each build are in `results/`. `c341b40` and `d2bc18d` had three runs of the timed tests, and `b7295a8` had one.

What these don't show: the reuse script is told which frames are safe, so it measures what reuse could save. It doesn't show that our tool can find a safe range, and no build here has that feature. The copies in the million test share one shape and were never rendered.

Two more things we saw on b7295a8. `transform` with `move_by` has the same silent loss at 1,000,000 m as `set_props`. At 8,192 m, `describe` shows 8192.001 because it rounds for display, which hides the error.

## The first fixes, same scripts

| What was tried | bbd687f, exact edits | d5ea125, planet-sized scenes |
|---|---|---|
| Move an object 1 mm at 1,000,000 m | refused | `set_props` not changed here, `transform` refuses |
| Reuse an old point number after the curve is reversed | refused | still accepted |
| Scatter with count 5 and max 3 | not part of this build | refused, 0 made |
| Count a node ring of 1,000 copies | not part of this build | 1,000 |

`precision` exits with 2 on bbd687f, because the package's script treats a refusal as an error. Both refusals are what the addendum asked for.

I also checked both builds with private files. On bbd687f, `set_props` still writes to a renumbered point when the renumbering happened in plain Blender between two openings of the file. On d5ea125 I found no failure. The report linked from the pull request has the details.
