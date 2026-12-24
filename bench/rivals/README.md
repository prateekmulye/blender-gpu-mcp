# Matched tests against other Blender tools

The same small jobs, sent through each product's own MCP server, on one machine, checked by a separate plain Blender. It includes the tests we lose.

Machine: Linux cloud container, 4 CPU cores (Xeon 2.3 GHz), 15 GB, no GPU, Blender 5.3.0 from blender.org, all headless, 2026-12-23. These numbers say nothing about a Mac, a GPU or a Blender with its window open.

| Product | Version tested |
|---|---|
| ours, new | c341b40 (draft PR 103) |
| ours, faults fixed | e12de2a (draft PR 104): section 2 only |
| ours, 80999d7 | 80999d7 (main, the handoff's baseline) |
| EL4CTEO | 531d468, v0.7.0 |
| melihbozkurt10 | 874a43b |
| djeada | 28867c7, v0.5.0 |
| frugal (mohakmalviya) | baf53a9 |
| plain Blender | a script, no server: the control |

## 1. Moving many objects (`speed.py`, `run_speed.sh`)

Median milliseconds to move every object once. 21 pairs at 100 objects (three sessions), 5 pairs at 500 and 1,000 (one session each). One warm-up round is left out; the order of the two modes alternates. Every last file was reopened: 0 wrong positions.

| | 100, one call each | 500 | 1,000 | 100, batched | 500 | 1,000 |
|---|---|---|---|---|---|---|
| ours, c742b64 (timed later, see below) | **51** | **339** | **1,282** | 32 | 221 | 997 |
| ours, c341b40 | 86 | 884 | 2,909 | 70 | 880 | 2,865 |
| ours, old | 518 | 3,017 | 6,007 | 368 | 2,236 | 4,904 |
| melihbozkurt10 | 129 | 679 | 1,463 | 13 | 80 | 239 |
| EL4CTEO | 251 | 4,334 | 16,373 | 13 | 472 | 1,747 |
| frugal, typed steps | 545 | 2,751 | 5,549 | **7** | **50** | **132** |
| frugal, one Python script | 546 | 2,768 | 5,709 | 6 | 25 | 44 |
| djeada | 705 | 6,003 | 16,766 | 147 | 2,457 | 9,974 |
| plain Blender | 7 | 397 | 1,584 | 0.9 | 10 | 36 |

We lose every batched size: at 1,000 objects c742b64 takes about 7.5 times as long as frugal, and c341b40 took about 22 times as long.

c742b64 was timed about two hours after the rest, with c341b40 again beside it and the order swapped each session (`results/speed_recheck`). c341b40 then gave 96, 948 and 3,142 ms for single moves and 74, 937 and 3,019 ms for batches, 5 to 12% slower than its first runs. So the machine was a little slower, not faster, for the new build.

Read these with care:
- The products do different work per call. Ours also writes a journal and autosaves; others return more detail or keep an undo step.
- djeada and frugal were run through the headless test hosts in their own repositories, which wait 5 ms between looks at the queue. With Blender's window open their single calls may be faster.
- Batches are each product's own largest that worked: ours 50 (limit 64), EL4CTEO 200, frugal 100, djeada 32, melihbozkurt10 50.
- melihbozkurt10 stops answering with 100 moves in a batch, and after about 60 created objects. Its queue of 256 messages fills with change events and the reply is dropped (`melih_batch.py`; the drop is in its `dispatcher.py`). Its test scene was therefore made by plain Blender.
- Only 100 objects meets the handoff's rule of 20 or more pairs over several sessions. Treat 500 and 1,000 as a first look.

## 2. 100 stones on a slope, then the water rises (`place.py`)

Five seeds. Rules: height at least 0.2 m, 5 m from the middle, 1 m apart, exactly 100. Checked by the handoff's own `placement_check.py`. Then the same request with the water at 0.7 m.

| | First placement | Stones still allowed that stayed put |
|---|---|---|
| ours, new | 5 of 5 pass | **4 of 441** |
| EL4CTEO | 5 of 5 pass | 459 of 459 |
| djeada | 5 of 5 pass | 442 of 442 |
| melihbozkurt10 | 0 of 5: its scatter tool has no count, height or keep-out rule | not run |

EL4CTEO has no height rule either; a shape under the waterline was given as a place to avoid, which means the same on a flat slope. Ours needs `sink` to put the origin, not the base, on the ground.

Then three edits by hand (one stone moved, one tipped over, one deleted) and the water rises:

| | Moved and tipped stones kept | Deleted stone stays gone | One clean set of 100 |
|---|---|---|---|
| ours, new | yes | yes, but only because all the others moved | no: 199 stones, 8 to 15 too low |
| EL4CTEO | yes | no | no: 199 stones, 7 to 10 too low |
| djeada | no | no | yes |

Build e12de2a gives the same result as c341b40 on every line of both tables (4 of 441; 199 stones, 8 to 15 too low). It wasn't meant to change this.

Nobody gets this right. Ours and EL4CTEO have no way to update a set that was edited, so a second set is added beside the first.

Blender alone (`gn_stability.py`, `override_test.py`, `lattice.py`): its Distribute Points node keeps every surviving point when the waterline moves, but one new edge loop far away moved all of them. Library overrides kept moves, paint, keys and hiding across a regeneration, and dropped an edited stone whose source was gone with only a console warning. Points tied to a world grid kept 85 to 100%.

## 3. Size of the tool list (`lists.py`)

`results/tool_lists.json`: number of tools and bytes of their definitions, as sent to the AI at the start. Ours is 29 tools and 21,140 bytes, or 6 tools and 3,718 bytes with `--compact`. Frugal is 4 tools and 1,258 bytes.

## Run it again

Each rival is someone else's code: read it first, and run it only through `sandbox.sh` (own user, no network, no view of your files). Put the clones and builds in `$COMP` (default `/opt/comp`, folders named as in `products.py`; our own binaries in `$COMP/ours/<commit>`), and set `BLENDER_PATH`.

    install sandbox.sh /usr/local/bin/sandbox; install lo-up /usr/local/bin/lo-up; useradd -m bench
    ./run_speed.sh /path/for/results
    sandbox python3 place.py ours_c341b40 1 /path/out.json
    SANDBOX_ENV="OURS=e12de2a" sandbox python3 place.py ours 1 /path/out.json    # any other build of ours

djeada reads its own version from installed package data, so its environment needs a `blender_mcp_server-0.5.0.dist-info/METADATA` file when it is run from source.
