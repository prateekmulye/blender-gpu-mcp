# Proof: every claim, what it measured, and how to repeat it

This page is written by `python3 scripts/proof.py page` from recorded runs. Nobody types the numbers in, and
`scripts/check.sh` fails when this page says anything the records do not.

**984 of 992 claims have a recorded run.** [What is not proven](#what-is-not-proven) comes first, then the claims.

## Repeat it yourself

You need [Blender 5.3](https://www.blender.org/download/), [Rust](https://rustup.rs) 1.82+ and Python 3.9+. Mac: `BLENDER_PATH` is `/Applications/Blender.app/Contents/MacOS/Blender`.

```bash
git clone https://github.com/prateekmulye/blender-gpu-mcp && cd blender-gpu-mcp
export BLENDER_PATH=/path/to/blender
python3 scripts/proof.py run --claim 'snowflake'   # one claim: any words from the tables below
python3 scripts/proof.py run destruct_blender      # one test, by the name in the last column
python3 scripts/proof.py run                       # everything
python3 scripts/proof.py page                      # write this page again, now with your numbers
```

`run` starts the real test in real Blender. For each claim it keeps the values that the checking line compared, and
`tests/proof/runs/` gets the command, date, machine and full output. A test that fails, or that passes without reaching
a claimed line, leaves no record.

How to read a row: **Measured** is the closest any check came to its limit in that run, not the best one. "Holds" means a
yes-or-no check. The link goes to the line of code that decides. Your numbers will differ a little on another machine; the limits should still hold.

## What is not proven

- **A person at the open window.** Most runs used Blender without a window. Working side by side in the open window is tested with a script that plays the artist, on a virtual screen without a graphics card. No artist has spent a long session in it.
- **Other computers and graphics chips.** Most records are from Linux on a processor. On a Mac with an Apple M5 Pro only four tests are recorded: rendering on Metal, safety, recovery after a crash, and the long end to end run. NVIDIA, AMD and Intel graphics chips have not been tried. Windows builds from the same code and has never been tried.
- **Other professional programs.** USD, Alembic, EXR and LUT files are read back with OpenUSD, OpenImageIO and OpenColorIO, and edits with the official OpenTimelineIO and EDL readers. None were opened in Maya, Houdini, Nuke, Resolve, Premiere, Avid or Unreal. Godot has not been tried.
- **The walk set beside 57 recorded people.** The scores in TOOLS.md come from one run, kept in tests/recorded_walk.json. It is not among the runs recorded here, because the public recordings can only be downloaded by hand in a browser. The steps to repeat it are at the top of tests/recorded_walk.py.
- **The nine style matches pictured in TOOLS.md.** Their closeness numbers come from one earlier run on reference pictures that are not in the repository. The recorded runs prove that a match moves closer, repeats exactly and finds the right look, on references made by the tests.
- **That a repeated Cycles picture is always the same to the last bit.** The recorded runs repeat exactly. In one other run, 1 of 30 style pictures differed from its repeat in 6 of 173,060 pixels, each by 1 of 255 steps. That step repeated exactly in the 24 further renders made to find the cause, which is not known.
- **Object tracking and cut-outs on real filmed footage.** Only the camera solve has been tried on real shots: four, of which three pass. The shots for object tracking and cut-outs are rendered, because only then are the true motion and edges known. Grain, blur and compression in real footage will make it harder.
- **The MCP revision of 2026-07-28.** The server speaks 2025-11-25. The official conformance suite finds nearly every scenario of the newer revision failing.
- **Paid AI video models.** The handoff pack and the check of what comes back are tested with plates made by the test. Two clips of one product from one paid model have been through it by hand, one take each. They are not in the repository, so no run is recorded and nothing is claimed from them.
- **Taste.** A test can say that a walk follows measured people or that a style matches a reference. It cannot say that a picture is good.
- **47 kinds of work by hand on parts that a style changes or removes, from paint, seams and drivers to copies and deletions: undo, redo and going back each give the whole scene as it stood, and what would go away is asked about.** No recorded run yet: `python3 scripts/proof.py run world_same`.
- **Your own sky is never copied, deleted or forgotten: once a style or light of the world has taken its place, undo, redo, going back or taking the light away puts the very same sky back.** No recorded run yet: `python3 scripts/proof.py run world_same`.
- **After random rows of changes, undo, redo and going back, with skies put in, edited and taken out by hand between them, no sky of yours is gone.** No recorded run yet: `python3 scripts/proof.py run world_same`.
- **A material you put on the object itself, and not on its mesh, stays or is asked about when a style gives the part fewer places for materials, and undo brings it back.** No recorded run yet: `python3 scripts/proof.py run world_same`.
- **When a style would remove a part that your camera, modifier or constraint points at, the question names what points at it, and undo joins them again.** No recorded run yet: `python3 scripts/proof.py run world_same`.
- **A wall you kept comes back in the color it had when you go back several steps.** No recorded run yet: `python3 scripts/proof.py run world_same`.
- **Data of yours under the name the world uses for its colors stays when colors change.** No recorded run yet: `python3 scripts/proof.py run world_same`.
- **The sign of a shop with a porch hangs under the porch roof and does not cut through it, in every way of building.** No recorded run yet: `python3 scripts/proof.py run world_styles`.

## Where the runs were made

- **linux-cpu**: 133 tests, 268 min in total. 89 on Linux, Ubuntu 24.04.5 LTS, Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cores, Cycles on CPU, Blender 5.3.0; 43 on Linux, Ubuntu 24.04.5 LTS, Intel(R) Xeon(R) Processor @ 2.10GHz, 4 cores, Cycles on CPU, Blender 5.3.0; 1 on Linux, Ubuntu 24.04.5 LTS, Intel(R) Xeon(R) Processor @ 2.80GHz, 4 cores, Cycles on CPU, Blender 5.3.0.
- **mac-metal**: 3 tests, 0 min in total. macOS 27.2.1, Apple M5 Pro, 15 cores, Cycles on METAL, Blender 5.3.0.

<a id="core"></a>

## Everyday work

| Claim | Measured | Test |
|---|---|---|
| <a id="core-a-camera-solved-from-tracked-footage-the-test-rendered"></a>A camera solved from tracked footage the test rendered has under 1 pixel of error | linux-cpu: 0.619 (limit: under 1); 24 (limit: at least 20) | [`e2e`](../tests/e2e.py#L892) |
| <a id="core-picture-and-sound-of-an-exported-edit-line-up"></a>Picture and sound of an exported edit line up on the exact frame | linux-cpu: 48 | [`e2e`](../tests/e2e.py#L978) |
| <a id="core-a-sculpted-head-becomes-a-low-poly-copy-within"></a>A sculpted head becomes a low-poly copy within its triangle budget | linux-cpu: 800 (limit: at least 600); 800 (limit: at most 900) | [`e2e`](../tests/e2e.py#L350) |
| <a id="core-a-baked-normal-map-travels-in-the-glb"></a>A baked normal map travels in the GLB | linux-cpu: holds | [`e2e`](../tests/e2e.py#L360) |
| <a id="core-a-failed-mesh-edit-leaves-the-mesh-as-it"></a>A failed mesh edit leaves the mesh as it was | linux-cpu: 110 | [`e2e`](../tests/e2e.py#L637) |
| <a id="core-texel-density-is-even-across-objects-after-unwrapping"></a>Texel density is even across objects after unwrapping | linux-cpu: holds | [`e2e`](../tests/e2e.py#L656) |
| <a id="core-the-tool-counts-and-list-sizes-on-these-pages"></a>The tool counts and list sizes on these pages are the server's own | linux-cpu: holds | [`counts`](../scripts/counts.py#L67) |
| <a id="core-after-blender-crashes-the-next-call-brings-the-scene"></a>After Blender crashes, the next call brings the scene back | linux-cpu: holds<br>mac-metal: holds | [`session_check`](../tests/session_check.py#L91) |

<a id="safety"></a>

## Safety

| Claim | Measured | Test |
|---|---|---|
| <a id="safety-no-tool-reads-or-writes-outside-the-workspace-folder"></a>No tool reads or writes outside the workspace folder: parent folders, absolute paths, links and Windows paths are all refused | linux-cpu: 312 escape attempts refused (limit: at least 100)<br>mac-metal: 271 escape attempts refused (limit: at least 100) | [`safety`](../tests/safety.py#L129) |
| <a id="safety-after-all-those-attempts-the-files-outside-the-workspace"></a>After all those attempts, the files outside the workspace are unchanged | linux-cpu: holds<br>mac-metal: holds | [`safety`](../tests/safety.py#L130) |
| <a id="safety-the-server-and-blender-hold-no-connection-to-anything"></a>The server and Blender hold no connection to anything but this computer | linux-cpu: holds<br>mac-metal: holds | [`safety`](../tests/safety.py#L141) |
| <a id="safety-blender-s-port-answers-nobody-without-the-token-and"></a>Blender's port answers nobody without the token, and the session survives the attempt | linux-cpu: holds<br>mac-metal: holds | [`safety`](../tests/safety.py#L155) |
| <a id="safety-no-tool-runs-a-script"></a>No tool runs a script | linux-cpu: holds<br>mac-metal: holds | [`safety`](../tests/safety.py#L161) |
| <a id="safety-operators-that-run-scripts-open-files-change-preferences-or"></a>Operators that run scripts, open files, change preferences or open web pages are refused | linux-cpu: holds<br>mac-metal: holds | [`safety`](../tests/safety.py#L170) |
| <a id="safety-the-http-server-refuses-a-wrong-token"></a>The HTTP server refuses a wrong token | linux-cpu: 401<br>mac-metal: 401 | [`session_check`](../tests/session_check.py#L225) |

<a id="engines"></a>

## Game engines

| Claim | Measured | Test |
|---|---|---|
| <a id="engines-exported-glb-files-pass-the-khronos-gltf-validator-without"></a>Exported GLB files pass the Khronos glTF Validator without an error | linux-cpu: 0 | [`engines`](../tests/engines.py#L43) |
| <a id="engines-exported-glb-files-need-no-extension"></a>Exported GLB files need no extension | linux-cpu: 0 | [`engines`](../tests/engines.py#L44) |
| <a id="engines-five-exports-load-in-three-js-with-their-skins"></a>Five exports load in three.js, with their skins, clips and morph targets | linux-cpu: 5 of 5 | [`engines`](../tests/engines.py#L40) |
| <a id="engines-sprite-atlases-load-in-phaser"></a>Sprite atlases load in Phaser | linux-cpu: 5 | [`engines`](../tests/engines.py#L41) |
| <a id="engines-the-same-five-exports-load-in-bevy"></a>The same five exports load in Bevy | linux-cpu: 5 of 5 | [`engines`](../tests/engines.py#L42) |
| <a id="engines-the-engine-check-notices-a-model-that-does-not"></a>The engine check notices a model that does not load | linux-cpu: holds | [`engines`](../tests/engines.py#L46) |
| <a id="engines-three-products-pass-22-of-the-23-checks-of"></a>Three products pass 22 of the 23 checks of the Khronos glTF Asset Auditor that ran, with its recommended limits plus beveled and closed edges. The other one, pixels per meter, compares pixels per square meter with its limit (explained in the test) | linux-cpu: holds | [`asset_auditor`](../tests/asset_auditor.py#L117) |
| <a id="engines-a-product-built-to-a-size-in-millimeters-has"></a>A product built to a size in millimeters has that size in the exported file, as the Khronos auditor measures it | linux-cpu: 0 mm (limit: at most 0.1) | [`asset_auditor`](../tests/asset_auditor.py#L124) |
| <a id="engines-the-khronos-auditor-s-product-check-3-tolerance-accepts"></a>The Khronos auditor's product check, 3% tolerance, accepts all three exports | linux-cpu: holds | [`asset_auditor`](../tests/asset_auditor.py#L118) |
| <a id="engines-the-auditor-turns-down-the-same-file-when-the"></a>The auditor turns down the same file when the product is 5% taller | linux-cpu: holds | [`asset_auditor`](../tests/asset_auditor.py#L127) |

<a id="gpu"></a>

## Graphics chip

| Claim | Measured | Test |
|---|---|---|
| <a id="gpu-cycles-renders-on-the-device-that-gpu-info-names"></a>Cycles renders on the device that gpu_info names | linux-cpu: holds<br>mac-metal: holds | [`gpu`](../tests/gpu.py#L74) |
| <a id="gpu-without-a-gpu-the-server-says-that-it-uses"></a>Without a GPU the server says that it uses the CPU, and still renders | linux-cpu: holds | [`gpu`](../tests/gpu.py#L85) |
| <a id="gpu-cycles-renders-on-the-graphics-chip-metal-on-apple"></a>Cycles renders on the graphics chip: Metal on Apple Silicon, OptiX, CUDA, HIP or oneAPI elsewhere | mac-metal: METAL (must be one of [METAL, OPTIX, CUDA, HIP, ONEAPI]) | [`gpu`](../tests/gpu.py#L77) |
| <a id="gpu-a-1280x720-cycles-picture-with-128-samples-takes-under"></a>A 1280x720 Cycles picture with 128 samples takes under a minute on the graphics chip | mac-metal: 2.7 (limit: under 60) | [`gpu`](../tests/gpu.py#L78) |
| <a id="gpu-the-graphics-chip-and-the-processor-render-the-same"></a>The graphics chip and the processor render the same picture, within 3 of 255 on average | mac-metal: 0.0301 (limit: under 3) | [`gpu`](../tests/gpu.py#L82) |

<a id="any-model"></a>

## Works with small models

| Claim | Measured | Test |
|---|---|---|
| <a id="any-model-a-small-model-can-start-with-six-tools-and"></a>A small model can start with six tools and still reach all the others | linux-cpu: holds | [`cargo`](../tests/catalog.rs#L179) |
| <a id="any-model-find-tools-finds-the-right-tool-from-plain-words"></a>find_tools finds the right tool from plain words it was not tuned on | linux-cpu: 96% of the requests it was tuned on (floor 90%) 81% of the unseen requests (floor 75%) | [`cargo`](../src/find.rs#L778) |
| <a id="any-model-find-tools-names-a-right-tool-for-most-sentences"></a>find_tools names a right tool for most sentences that only describe a problem (sentences used while building it) | linux-cpu: 80% in the first five, 85% among all names shown | [`cargo`](../src/find.rs#L802) |
| <a id="any-model-slips-in-arguments-are-fixed-only-when-nothing-is"></a>Slips in arguments are fixed only when nothing is guessed, and the reply says so | linux-cpu: holds | [`cargo`](../src/repair.rs#L522) |
| <a id="any-model-valid-arguments-are-never-changed"></a>Valid arguments are never changed | linux-cpu: holds | [`cargo`](../src/repair.rs#L431) |
| <a id="any-model-any-mcp-client-can-read-the-skills-and-roles"></a>Any MCP client can read the skills and roles, not only Claude Code | linux-cpu: holds | [`cargo`](../tests/catalog.rs#L243) |
| <a id="any-model-scene-check-measures-how-much-of-the-picture-an"></a>scene_check measures how much of the picture an object fills | linux-cpu: 0 (limit: at most 1) | [`scene_check`](../tests/scene_check.py#L53) |
| <a id="any-model-scene-check-names-what-hides-an-object"></a>scene_check names what hides an object | linux-cpu: "Box is 53% hidden behind Wall" | [`scene_check`](../tests/scene_check.py#L70) |
| <a id="any-model-scene-check-changes-nothing-in-the-scene"></a>scene_check changes nothing in the scene | linux-cpu: holds | [`scene_check`](../tests/scene_check.py#L111) |
| <a id="any-model-standing-an-object-on-another-is-exact-on-flat"></a>Standing an object on another is exact, on flat, turned and curved tops | linux-cpu: 0.0007 (limit: at most 0.02) | [`scene_check`](../tests/scene_check.py#L143) |
| <a id="any-model-one-refusal-names-every-problem-in-the-arguments"></a>One refusal names every problem in the arguments | linux-cpu: holds | [`cargo`](../src/repair.rs#L502) |
| <a id="any-model-deleting-joints-and-bodies-from-a-played-simulation-does"></a>Deleting joints and bodies from a played simulation does not crash Blender | linux-cpu: -0.995 (limit: under 3) | [`measured`](../tests/measured.py#L77) |
| <a id="any-model-a-measurement-right-after-a-move-sees-the-move"></a>A measurement right after a move sees the move | linux-cpu: holds | [`scene_check`](../tests/scene_check.py#L117) |
| <a id="any-model-each-benchmark-job-accepts-a-correct-answer-and-rejects"></a>Each benchmark job accepts a correct answer and rejects doing nothing | linux-cpu: holds | [`models`](../bench/models.py#L381) |
| <a id="any-model-a-loop-cut-goes-all-the-way-around-from"></a>A loop cut goes all the way around from one picked edge | linux-cpu: 14 | [`workspaces`](../tests/workspaces/02_modeling.py#L68) |
| <a id="any-model-a-follow-path-constraint-moves-the-object-as-soon"></a>A Follow Path constraint moves the object as soon as it is added | linux-cpu: 0 (limit: at most 0.05) | [`workspaces`](../tests/workspaces/07_animation.py#L165) |
| <a id="any-model-a-mask-can-be-edited-without-any-footage-loaded"></a>A mask can be edited without any footage loaded | linux-cpu: [0.3, 0.331] (must not be [0.2, 0.331]) | [`workspaces`](../tests/workspaces/15_masking.py#L19) |
| <a id="any-model-every-toolbar-button-and-brush-type-of-blender-5"></a>Every toolbar button and brush type of Blender 5.3 is on the coverage map, as proven, in a pull request or missing | linux-cpu: holds | [`coverage`](../scripts/coverage.py#L64) |
| <a id="any-model-picking-edges-by-area-picks-edges"></a>Picking edges by area picks edges | linux-cpu: 24 | [`workspaces`](../tests/workspaces/02_modeling.py#L123) |
| <a id="any-model-in-the-official-mcp-conformance-suite-revision-2025-11"></a>In the official MCP conformance suite, revision 2025-11-25, nothing fails outside a published list with a reason for each: scenarios that need test-only tools, and features the server does not announce | linux-cpu: 0 | [`mcp_conformance`](../tests/mcp_conformance.py#L94) |
| <a id="any-model-every-message-the-server-sent-in-the-mcp-conformance"></a>Every message the server sent in the MCP conformance suite follows the official schema | linux-cpu: 29 scenarios (limit: at least 25) | [`mcp_conformance`](../tests/mcp_conformance.py#L102) |
| <a id="any-model-starting-up-ping-the-lists-of-tools-resources-and"></a>Starting up, ping, the lists of tools, resources and prompts, and protection against DNS rebinding pass the official MCP conformance suite | linux-cpu: holds | [`mcp_conformance`](../tests/mcp_conformance.py#L98) |
| <a id="any-model-every-tool-has-a-card-that-says-when-to"></a>Every tool has a card that says when to use it, when another tool fits better, and what it cannot do | linux-cpu: holds | [`tool_cards`](../tests/tool_cards.py#L85) |
| <a id="any-model-the-help-for-every-tool-lists-exactly-the-settings"></a>The help for every tool lists exactly the settings the server takes | linux-cpu: holds | [`tool_cards`](../tests/tool_cards.py#L54) |
| <a id="any-model-over-http-a-client-gets-the-same-short-tool"></a>Over HTTP a client gets the same short tool list as over stdio, and can still run every tool | linux-cpu: holds | [`tool_cards`](../tests/tool_cards.py#L121) |

<a id="precision"></a>

## Precision modeling

| Claim | Measured | Test |
|---|---|---|
| <a id="precision-a-part-from-the-precision-kernel-is-watertight-and"></a>A part from the precision kernel is watertight and has the volume and bores its drawing asks for | linux-cpu: 5 | [`precise_check`](../tests/precise_check.py#L74) |
| <a id="precision-a-part-exports-to-step-glb-and-3mf-without"></a>A part exports to STEP, GLB and 3MF without Blender | linux-cpu: holds | [`precise_check`](../tests/precise_check.py#L78) |
| <a id="precision-a-placed-part-arrives-in-blender-watertight-with-outward"></a>A placed part arrives in Blender watertight, with outward normals | linux-cpu: 0 | [`precise_check`](../tests/precise_check.py#L86) |
| <a id="precision-placing-an-edited-part-again-keeps-one-object-and"></a>Placing an edited part again keeps one object and its material | linux-cpu: holds | [`precise_check`](../tests/precise_check.py#L94) |
| <a id="precision-a-sculpt-micro-edit-moves-the-surface-by-50"></a>A sculpt micro-edit moves the surface by 50 micrometres, to the nanometre | linux-cpu: 50,000 | [`sculpt_precision`](../tests/sculpt_precision.py#L67) |
| <a id="precision-a-dry-run-or-a-refused-micro-edit-changes"></a>A dry run or a refused micro-edit changes nothing | linux-cpu: holds | [`sculpt_precision`](../tests/sculpt_precision.py#L51) |
| <a id="precision-a-flange-with-five-holes-is-built-faster-than"></a>A flange with five holes is built faster than with Blender's own booleans | linux-cpu: 3.71 (limit: under 117) | [`precise_check`](../tests/precise_check.py#L117) |
| <a id="precision-the-same-script-gives-the-same-glb-byte-for"></a>The same script gives the same GLB, byte for byte | linux-cpu: holds | [`precise_check`](../tests/precise_check.py#L126) |

<a id="handoff"></a>

## AI video handoff

| Claim | Measured | Test |
|---|---|---|
| <a id="handoff-a-faithful-plate-keeps-over-80-of-the-previs"></a>A faithful plate keeps over 80% of the previs structure and passes the continuity check | linux-cpu: 0.945 (limit: over 0.8) | [`handoff`](../tests/handoff.py#L146) |
| <a id="handoff-the-same-set-filmed-from-another-camera-is-caught"></a>The same set filmed from another camera is caught | linux-cpu: 26.9% of the structure kept (limit: under 50) | [`handoff`](../tests/handoff.py#L155) |
| <a id="handoff-every-file-in-a-handoff-pack-matches-its-checksum"></a>Every file in a handoff pack matches its checksum | linux-cpu: holds | [`handoff`](../tests/handoff.py#L120) |
| <a id="handoff-the-camera-s-focal-length-in-pixels-is-exact"></a>The camera's focal length in pixels is exact | linux-cpu: 0.000033 (limit: under 0.01) | [`handoff`](../tests/handoff.py#L127) |
| <a id="handoff-the-continuity-check-measures-how-far-a-plate-moved"></a>The continuity check measures how far a plate moved to within 2% of the frame, on a small product with repeated ports, over a plain desk and over busy wood grain | linux-cpu: 0.0152 (limit: at most 0.02) | [`handoff`](../tests/handoff.py#L261) |
| <a id="handoff-a-plate-of-that-product-that-did-not-move"></a>A plate of that product that did not move passes, though it carries print the controls never showed | linux-cpu: holds | [`handoff`](../tests/handoff.py#L262) |
| <a id="handoff-plates-of-that-product-moved-by-8-to-12"></a>Plates of that product moved by 8% to 12% of the frame are turned down | linux-cpu: holds | [`handoff`](../tests/handoff.py#L263) |

<a id="together"></a>

## Everything in one scene

| Claim | Measured | Test |
|---|---|---|
| <a id="together-an-impossible-triangle-still-holds-in-a-full-scene"></a>An impossible triangle still holds in a full scene, on every frame of a camera move | linux-cpu: 72; 0.0001 (limit: under 0.05) | [`together`](../tests/together.py#L154) |
| <a id="together-48-people-pass-a-wall-and-a-ring-with"></a>48 people pass a wall and a ring with no contact on any frame, with every other toolset in the scene | linux-cpu: 48; 0 | [`together`](../tests/together.py#L156) |
| <a id="together-a-material-set-on-a-wall-before-it-breaks"></a>A material set on a wall before it breaks does not stop it breaking, and its bonds tear at the strike | linux-cpu: 285 (limit: over 20); 24 (limit: at least 23) | [`together`](../tests/together.py#L88) |
| <a id="together-a-town-in-the-same-scene-does-not-change"></a>A town in the same scene does not change what the micro tools measure | linux-cpu: holds | [`together`](../tests/together.py#L166) |
| <a id="together-the-same-scene-gives-the-same-measurements-after-the"></a>The same scene gives the same measurements after the server and Blender restart | linux-cpu: holds | [`together`](../tests/together.py#L210) |
| <a id="together-a-steel-ball-dropped-2-m-in-the-full"></a>A steel ball dropped 2 m in the full scene lands on the right frame at 6.26 m/s | linux-cpu: 17; 0.01 (limit: under 0.05) | [`together`](../tests/together.py#L121) |
| <a id="together-a-timeline-file-written-from-the-full-scene-matches"></a>A timeline file written from the full scene matches the edit on every frame | linux-cpu: holds | [`together`](../tests/together.py#L194) |
| <a id="together-a-drawn-style-put-on-the-full-scene-comes"></a>A drawn style put on the full scene comes off again without changing any measurement | linux-cpu: holds | [`together`](../tests/together.py#L201) |

<a id="impossible"></a>

## Impossible geometry

| Claim | Measured | Test |
|---|---|---|
| <a id="impossible-an-impossible-object-holds-to-a-hundredth-of-a"></a>An impossible object holds to a hundredth of a pixel from its camera, and the check notices when the camera leaves | linux-cpu: 0.0001 px (limit: under 0.01) | [`impossible`](../tests/impossible.py#L106) |
| <a id="impossible-the-picture-is-the-same-wherever-the-hidden-join"></a>The picture is the same wherever the hidden join is | linux-cpu: 0 (limit: under 0.005) | [`impossible`](../tests/impossible.py#L191) |
| <a id="impossible-the-join-can-be-sent-to-a-chosen-beam"></a>The join can be sent to a chosen beam | linux-cpu: 1; 0 (limit: under 0.002) | [`impossible`](../tests/impossible.py#L122) |
| <a id="impossible-a-moving-camera-is-solved-again-on-every-frame"></a>A moving camera is solved again on every frame | linux-cpu: 24; 0.0001 (limit: under 0.01) | [`impossible`](../tests/impossible.py#L204) |
| <a id="impossible-a-ball-climbs-the-endless-stairs-on-every-step"></a>A ball climbs the endless stairs on every step | linux-cpu: 2 (limit: at least 1) | [`impossible`](../tests/impossible.py#L163) |
| <a id="impossible-one-solid-shows-a-circle-to-the-camera-and"></a>One solid shows a circle to the camera and another shape in the mirror | linux-cpu: 0 (limit: under 0.0001); 0.214 (limit: over 0.05) | [`impossible`](../tests/impossible.py#L214) |
| <a id="impossible-the-120-cell-has-its-600-corners-and-1200"></a>The 120-cell has its 600 corners and 1200 edges | linux-cpu: holds | [`impossible`](../tests/impossible.py#L244) |
| <a id="impossible-the-slices-of-a-4d-shape-add-up-to"></a>The slices of a 4D shape add up to its textbook content | linux-cpu: 0 (limit: under 0.0001); 8 | [`impossible`](../tests/impossible.py#L258) |
| <a id="impossible-each-slice-of-a-time-solid-is-the-actor"></a>Each slice of a time solid is the actor at that moment | linux-cpu: 0 (limit: under 0.00001); 12 | [`impossible`](../tests/impossible.py#L286) |
| <a id="impossible-the-sphere-turns-inside-out-without-a-crease"></a>The sphere turns inside out without a crease | linux-cpu: 0.0115 (limit: over 0.001); 0 (limit: under 0.001) | [`impossible`](../tests/impossible.py#L249) |
| <a id="impossible-the-catenoid-bends-into-the-helicoid-with-no-stretch"></a>The catenoid bends into the helicoid with no stretch | linux-cpu: 0.0001 (limit: under 0.002) | [`impossible`](../tests/impossible.py#L251) |
| <a id="impossible-the-view-through-a-portal-is-the-view-a"></a>The view through a portal is the view a camera would have on the other side | linux-cpu: 0 (limit: under 0.02) | [`impossible`](../tests/impossible.py#L311) |
| <a id="impossible-a-handoff-pack-warns-when-depth-or-edges-would"></a>A handoff pack warns when depth or edges would reveal an impossible object | linux-cpu: holds | [`impossible`](../tests/impossible.py#L139) |

<a id="motion"></a>

## Character motion

| Claim | Measured | Test |
|---|---|---|
| <a id="motion-imported-bvh-joints-land-within-2-mm-of-the"></a>Imported BVH joints land within 2 mm of the file's own skeleton math | linux-cpu: 0.000032 (limit: under 0.002) | [`motion_blender`](../tests/motion_blender.py#L195) |
| <a id="motion-bvh-units-and-up-axis-are-worked-out-from"></a>BVH units and up axis are worked out from the skeleton | linux-cpu: holds | [`motion_blender`](../tests/motion_blender.py#L226) |
| <a id="motion-damaged-motion-files-are-refused-and-the-scene-is"></a>Damaged motion files are refused and the scene is left as it was | linux-cpu: holds | [`motion_blender`](../tests/motion_blender.py#L174) |
| <a id="motion-an-fbx-walk-survives-export-and-import-within-1"></a>An FBX walk survives export and import within 1 mm | linux-cpu: 0.0000017 (limit: under 0.001) | [`motion_blender`](../tests/motion_blender.py#L259) |
| <a id="motion-limb-directions-survive-a-t-pose-to-a-pose"></a>Limb directions survive a T-pose to A-pose retarget within 0.3 degrees | linux-cpu: 0.00027 (limit: under 0.3) | [`motion_blender`](../tests/motion_blender.py#L278) |
| <a id="motion-mixamo-rigify-vrm-3ds-max-and-smpl-bone-names"></a>Mixamo, Rigify, VRM, 3ds Max and SMPL bone names are recognised | linux-cpu: holds | [`motion_blender`](../tests/motion_blender.py#L356) |
| <a id="motion-cmu-bone-names-are-recognised-stub-joints-included"></a>CMU bone names are recognised, stub joints included | linux-cpu: holds | [`motion_blender`](../tests/motion_blender.py#L385) |
| <a id="motion-planted-feet-stay-within-1-mm-over-a-full"></a>Planted feet stay within 1 mm over a full cycle in five styles on two rigs | linux-cpu: 0.257 mm (limit: under 1) | [`motion_blender`](../tests/motion_blender.py#L408) |
| <a id="motion-foot-lock-takes-2-cm-of-added-skating-down"></a>Foot lock takes 2 cm of added skating down to under 1 mm | linux-cpu: 0.0000003 (limit: under 0.001) | [`motion_blender`](../tests/motion_blender.py#L448) |
| <a id="motion-loop-auto-finds-the-step-cycle-in-a-longer"></a>Loop auto finds the step cycle in a longer take | linux-cpu: 0 (limit: under 2) | [`motion_blender`](../tests/motion_blender.py#L476) |
| <a id="motion-a-repeated-in-place-walk-travels-without-skating-through"></a>A repeated in-place walk travels without skating, through the seams | linux-cpu: 0.00000038 (limit: under 0.001) | [`motion_blender`](../tests/motion_blender.py#L509) |
| <a id="motion-the-mouth-opens-widest-on-ah-and-closes-between"></a>The mouth opens widest on 'ah' and closes between sounds | linux-cpu: holds | [`motion_blender`](../tests/motion_blender.py#L542) |
| <a id="motion-at-least-80-of-synthesized-words-not-used-for"></a>At least 80% of synthesized words not used for tuning get the right main mouth shape (54 of 60 measured) | linux-cpu: 0.9 (limit: at least 0.8) | [`motion_blender`](../tests/motion_blender.py#L640) |
| <a id="motion-existing-arkit-style-shape-keys-are-found-others-can"></a>Existing ARKit-style shape keys are found, others can be mapped | linux-cpu: holds | [`motion_blender`](../tests/motion_blender.py#L601) |
| <a id="motion-a-walking-talking-character-exports-to-glb-with-its"></a>A walking, talking character exports to GLB with its skin, face shapes and clips | linux-cpu: holds | [`motion`](../tests/motion.py#L158) |
| <a id="motion-knees-only-bend-forward-in-every-generated-gait"></a>Knees only bend forward, in every generated gait | linux-cpu: -0.0223 (limit: under 0.001) | [`motion_blender`](../tests/motion_blender.py#L430) |
| <a id="motion-hip-knee-and-ankle-follow-published-curves-of-walking"></a>Hip, knee and ankle follow published curves of walking and running people within 9 degrees rms | linux-cpu: 7.57 degrees (limit: under 9) | [`human_motion`](../tests/human_motion.py#L64) |
| <a id="motion-the-ground-pushes-a-generated-walk-between-half-and"></a>The ground pushes a generated walk between half and 1.6 times body weight, as under people | linux-cpu: 1.16 (limit: over 1.05); 1.24 (limit: under 1.6) | [`human_motion`](../tests/human_motion.py#L71) |
| <a id="motion-a-generated-run-leaves-the-ground-and-the-ground"></a>A generated run leaves the ground, and the ground never pulls it down | linux-cpu: 0.311 (limit: over 0.1) | [`human_motion`](../tests/human_motion.py#L76) |
| <a id="motion-chest-turns-against-the-hips-by-a-measured-human"></a>Chest turns against the hips by a measured human amount | linux-cpu: 19.1 (limit: over 8); 19.1 (limit: under 20) | [`human_motion`](../tests/human_motion.py#L117) |
| <a id="motion-arms-swing-against-the-legs"></a>Arms swing against the legs | linux-cpu: -0.957 (limit: under -0.8) | [`human_motion`](../tests/human_motion.py#L112) |
| <a id="motion-a-load-on-the-back-leans-the-body-forward"></a>A load on the back leans the body forward | linux-cpu: 15.9 (limit: over 7.97) | [`human_motion`](../tests/human_motion.py#L146) |
| <a id="motion-a-walk-along-a-path-shifts-the-weight-before"></a>A walk along a path shifts the weight before the first foot lifts | linux-cpu: 0.027 (limit: over 0.02); 0.027 (limit: under 0.15) | [`human_motion`](../tests/human_motion.py#L160) |
| <a id="motion-the-head-turns-into-a-corner-before-the-body"></a>The head turns into a corner before the body | linux-cpu: 19 (limit: at least 4); 19 (limit: at most 40) | [`human_motion`](../tests/human_motion.py#L172) |
| <a id="motion-eyes-hold-a-target-within-one-degree"></a>Eyes hold a target within one degree | linux-cpu: 0.847 (limit: under 1) | [`human_motion`](../tests/human_motion.py#L249) |
| <a id="motion-eyes-arrive-before-the-head"></a>Eyes arrive before the head | linux-cpu: 11 (limit: over 8) | [`human_motion`](../tests/human_motion.py#L255) |
| <a id="motion-blinks-come-at-a-human-rate-and-last-0"></a>Blinks come at a human rate and last 0.1 to 0.3 seconds | linux-cpu: holds | [`human_motion`](../tests/human_motion.py#L283) |
| <a id="motion-no-part-of-the-skin-goes-more-than-about"></a>No part of the skin goes more than about a centimeter into the floor in walks, runs, sneaking and tired steps | linux-cpu: -0.0000002 (limit: over -0.012) | [`human_motion`](../tests/human_motion.py#L93) |
| <a id="motion-a-route-is-followed-in-world-meters-on-turned"></a>A route is followed in world meters on turned, moved, scaled and Y-up rigs | linux-cpu: holds | [`human_motion`](../tests/human_motion.py#L212) |
| <a id="motion-ankles-stay-in-the-range-of-a-loaded-ankle"></a>Ankles stay in the range of a loaded ankle in every gait | linux-cpu: 34.6 (limit: under 36) | [`human_motion`](../tests/human_motion.py#L222) |

<a id="rigging"></a>

## Character rigs

| Claim | Measured | Test |
|---|---|---|
| <a id="rigging-building-a-control-rig-moves-the-rest-pose-by"></a>Building a control rig moves the rest pose by less than 0.05 mm | linux-cpu: 0.00246 mm (limit: under 0.05) | [`rig_blender`](../tests/rig_blender.py#L138) |
| <a id="rigging-removing-a-control-rig-leaves-the-skeleton-its-bone"></a>Removing a control rig leaves the skeleton, its bone groups, drivers and constraints as they were | linux-cpu: holds | [`rig_blender`](../tests/rig_blender.py#L144) |
| <a id="rigging-hands-and-feet-arrive-within-half-a-millimeter-of"></a>Hands and feet arrive within half a millimeter of the place asked for | linux-cpu: 0.0507 mm (limit: under 0.5) | [`rig_blender`](../tests/rig_blender.py#L176) |
| <a id="rigging-knees-bend-forward-when-a-foot-is-placed"></a>Knees bend forward when a foot is placed | linux-cpu: 0.235 (limit: over 0.084) | [`rig_blender`](../tests/rig_blender.py#L162) |
| <a id="rigging-a-hand-told-only-where-to-go-gets-an"></a>A hand told only where to go gets an elbow that points down or back | linux-cpu: 0.0448 (limit: over 0) | [`rig_blender`](../tests/rig_blender.py#L172) |
| <a id="rigging-feet-stay-planted-while-the-body-crouches"></a>Feet stay planted while the body crouches | linux-cpu: 0.073 mm (limit: under 0.5) | [`rig_blender`](../tests/rig_blender.py#L191) |
| <a id="rigging-foot-roll-lifts-the-heel-with-the-ball-of"></a>Foot roll lifts the heel with the ball of the foot on the ground | linux-cpu: 0.0000027 (limit: under 0.0005) | [`rig_blender`](../tests/rig_blender.py#L200) |
| <a id="rigging-the-fist-slider-closes-the-fingers-towards-the-palm"></a>The fist slider closes the fingers towards the palm on both hands | linux-cpu: -0.215 (limit: under 0) | [`rig_blender`](../tests/rig_blender.py#L222) |
| <a id="rigging-knees-and-elbows-stop-at-their-human-limits"></a>Knees and elbows stop at their human limits | linux-cpu: 6 (limit: under 7) | [`rig_blender`](../tests/rig_blender.py#L238) |
| <a id="rigging-a-placed-hand-cannot-turn-further-than-a-wrist"></a>A placed hand cannot turn further than a wrist goes | linux-cpu: 61.1 (limit: under 90) | [`rig_blender`](../tests/rig_blender.py#L248) |
| <a id="rigging-both-eyes-aim-at-the-look-target-within-a"></a>Both eyes aim at the look target within a degree | linux-cpu: 0.54 degrees (limit: under 1) | [`rig_blender`](../tests/rig_blender.py#L257) |
| <a id="rigging-a-refused-rigging-call-changes-nothing"></a>A refused rigging call changes nothing | linux-cpu: holds | [`rig_blender`](../tests/rig_blender.py#L277) |
| <a id="rigging-clips-copied-onto-the-controls-stay-within-1-mm"></a>Clips copied onto the controls stay within 1 mm and half a degree, with IK or FK | linux-cpu: 0.0742 mm (limit: under 1) | [`rig_blender`](../tests/rig_blender.py#L310) |
| <a id="rigging-a-clip-baked-back-from-the-controls-stays-within"></a>A clip baked back from the controls stays within 1 mm of the original | linux-cpu: 0.0548 mm (limit: under 1) | [`rig_blender`](../tests/rig_blender.py#L316) |
| <a id="rigging-controls-baked-to-a-clip-play-on-a-rig"></a>Controls baked to a clip play on a rig of another size | linux-cpu: 0 (limit: under 1) | [`rig_blender`](../tests/rig_blender.py#L329) |
| <a id="rigging-a-change-laid-over-a-walk-leaves-the-legs"></a>A change laid over a walk leaves the legs walking | linux-cpu: 0 (limit: under 0.001) | [`rig_blender`](../tests/rig_blender.py#L348) |
| <a id="rigging-switching-between-ik-and-fk-moves-the-body-by"></a>Switching between IK and FK moves the body by less than half a millimeter | linux-cpu: 0.0668 mm (limit: under 0.5) | [`rig_blender`](../tests/rig_blender.py#L368) |
| <a id="rigging-a-hand-set-to-follow-the-chest-rides-along"></a>A hand set to follow the chest rides along with it | linux-cpu: 0.00000081 (limit: under 0.0005) | [`rig_blender`](../tests/rig_blender.py#L384) |
| <a id="rigging-plain-clips-play-on-a-rigged-character-exactly-as"></a>Plain clips play on a rigged character exactly as on a bare one | linux-cpu: 0.00012 (limit: under 0.01) | [`rig_blender`](../tests/rig_blender.py#L398) |
| <a id="rigging-control-bones-are-left-out-of-the-exported-glb"></a>Control bones are left out of the exported GLB | linux-cpu: holds | [`rig_blender`](../tests/rig_blender.py#L413) |
| <a id="rigging-custom-properties-arrive-in-the-glb-as-extras"></a>Custom properties arrive in the GLB as extras | linux-cpu: holds | [`rig_blender`](../tests/rig_blender.py#L414) |
| <a id="rigging-a-driver-follows-a-distance-through-its-points"></a>A driver follows a distance through its points | linux-cpu: holds | [`rig_blender`](../tests/rig_blender.py#L439) |
| <a id="rigging-drivers-never-hold-a-formula"></a>Drivers never hold a formula | linux-cpu: holds | [`rig_blender`](../tests/rig_blender.py#L449) |
| <a id="rigging-drivers-that-would-drive-themselves-are-refused"></a>Drivers that would drive themselves are refused | linux-cpu: "location already has a driver; pass replace true to swap it" | [`rig_blender`](../tests/rig_blender.py#L463) |
| <a id="rigging-custom-properties-are-kept-in-the-blend-file-with"></a>Custom properties are kept in the .blend file with their limits | linux-cpu: holds | [`rig_blender`](../tests/rig_blender.py#L477) |
| <a id="rigging-a-mirrored-pose-is-a-true-mirror-image-within"></a>A mirrored pose is a true mirror image within half a millimeter | linux-cpu: 0.00078 mm (limit: under 0.5) | [`rig_blender`](../tests/rig_blender.py#L512) |
| <a id="rigging-poses-move-by-the-size-of-the-character"></a>Poses move by the size of the character | linux-cpu: holds | [`rig_blender`](../tests/rig_blender.py#L538) |
| <a id="rigging-a-rigify-hand-follows-its-control"></a>A Rigify hand follows its control | linux-cpu: 0.1 (limit: over 0.05) | [`rig_blender`](../tests/rig_blender.py#L564) |
| <a id="rigging-rigging-files-stay-inside-the-project-folder"></a>Rigging files stay inside the project folder | linux-cpu: holds | [`rigging`](../tests/rigging.py#L74) |

<a id="crowds"></a>

## Crowds

| Claim | Measured | Test |
|---|---|---|
| <a id="crowds-hooves-hold-the-ground-within-0-1-mm-in"></a>Hooves hold the ground within 0.1 mm in walk, trot and gallop | linux-cpu: 0.00000036 (limit: under 0.0001) | [`crowd_blender`](../tests/crowd_blender.py#L146) |
| <a id="crowds-wings-beat-up-and-down-fish-tails-side-to"></a>Wings beat up and down, fish tails side to side, and the clips loop | linux-cpu: 2 | [`crowd_blender`](../tests/crowd_blender.py#L161) |
| <a id="crowds-pose-copies-are-the-character-exactly-as-blender-shows"></a>Pose copies are the character exactly as Blender shows it | linux-cpu: 0.0000007 (limit: under 0.00001) | [`crowd_blender`](../tests/crowd_blender.py#L188) |
| <a id="crowds-thinned-copies-stay-within-1-cm-of-the-full"></a>Thinned copies stay within 1 cm of the full body | linux-cpu: 0.00043 (limit: under 0.01) | [`crowd_blender`](../tests/crowd_blender.py#L203) |
| <a id="crowds-crowd-cast-leaves-the-originals-and-the-scene-as"></a>crowd_cast leaves the originals and the scene as they were | linux-cpu: holds | [`crowd_blender`](../tests/crowd_blender.py#L174) |
| <a id="crowds-in-a-street-of-70-people-a-fleeing-herd"></a>In a street of 70 people, a fleeing herd and a flock, whole bodies never cut into each other | linux-cpu: 0 contacts | [`crowd_blender`](../tests/crowd_blender.py#L234) |
| <a id="crowds-nobody-walks-through-an-obstacle"></a>Nobody walks through an obstacle | linux-cpu: holds | [`crowd_blender`](../tests/crowd_blender.py#L241) |
| <a id="crowds-two-opposite-streams-get-past-each-other"></a>Two opposite streams get past each other | linux-cpu: 8.16 (limit: over 8) | [`crowd_blender`](../tests/crowd_blender.py#L252) |
| <a id="crowds-planted-feet-of-crowd-copies-move-about-a-centimeter"></a>Planted feet of crowd copies move about a centimeter a frame at most in the median | linux-cpu: 0.00888 (limit: under 0.012) | [`crowd_blender`](../tests/crowd_blender.py#L267) |
| <a id="crowds-nobody-jumps-or-snaps-when-changing-gait"></a>Nobody jumps or snaps when changing gait | linux-cpu: 0.35 (limit: under 0.4) | [`crowd_blender`](../tests/crowd_blender.py#L291) |
| <a id="crowds-people-do-not-walk-in-step"></a>People do not walk in step | linux-cpu: 46 (limit: over 45) | [`crowd_blender`](../tests/crowd_blender.py#L305) |
| <a id="crowds-any-frame-renders-alone-with-the-same-result"></a>Any frame renders alone with the same result | linux-cpu: holds | [`crowd_blender`](../tests/crowd_blender.py#L309) |
| <a id="crowds-the-same-seed-gives-the-same-crowd-another-seed"></a>The same seed gives the same crowd, another seed another one | linux-cpu: holds | [`crowd_blender`](../tests/crowd_blender.py#L320) |
| <a id="crowds-a-group-goes-after-a-leader"></a>A group goes after a leader | linux-cpu: 21.1 (limit: over 15) | [`crowd_blender`](../tests/crowd_blender.py#L433) |
| <a id="crowds-a-herd-runs-from-a-threat"></a>A herd runs from a threat | linux-cpu: 4.48 (limit: over 3) | [`crowd_blender`](../tests/crowd_blender.py#L401) |
| <a id="crowds-hooves-follow-the-terrain"></a>Hooves follow the terrain | linux-cpu: 0.00802 (limit: under 0.04) | [`crowd_blender`](../tests/crowd_blender.py#L418) |
| <a id="crowds-nobody-climbs-ground-that-is-too-steep-even-when"></a>Nobody climbs ground that is too steep, even when fleeing | linux-cpu: 12.6 (limit: under 14.6) | [`crowd_blender`](../tests/crowd_blender.py#L421) |
| <a id="crowds-birds-fly-around-a-tower"></a>Birds fly around a tower | linux-cpu: holds | [`crowd_blender`](../tests/crowd_blender.py#L454) |
| <a id="crowds-birds-point-where-they-fly"></a>Birds point where they fly | linux-cpu: 1 (limit: over 0.978) | [`crowd_blender`](../tests/crowd_blender.py#L467) |
| <a id="crowds-birds-lean-into-turns"></a>Birds lean into turns | linux-cpu: 0.998 (limit: over 0.95) | [`crowd_blender`](../tests/crowd_blender.py#L472) |
| <a id="crowds-bounds-hold-a-flock"></a>Bounds hold a flock | linux-cpu: -2.47 (limit: under 1.5) | [`crowd_blender`](../tests/crowd_blender.py#L477) |
| <a id="crowds-5000-people-keep-apart"></a>5000 people keep apart | linux-cpu: 1.21 (limit: over 0.8) | [`crowd_blender`](../tests/crowd_blender.py#L511) |
| <a id="crowds-colors-vary-per-agent-and-stay-when-a-close"></a>Colors vary per agent and stay when a close-up character takes over, in a real render | linux-cpu: holds | [`crowd_blender`](../tests/crowd_blender.py#L549) |
| <a id="crowds-a-close-up-character-follows-its-agent-within-6"></a>A close-up character follows its agent within 6 cm | linux-cpu: 0.0257 (limit: under 0.06) | [`crowd_blender`](../tests/crowd_blender.py#L339) |
| <a id="crowds-planted-feet-of-a-close-up-character-move-less"></a>Planted feet of a close-up character move less than 0.2 mm a frame in the median, turns included | linux-cpu: 0.000011 (limit: under 0.0002) | [`crowd_blender`](../tests/crowd_blender.py#L345) |
| <a id="crowds-refused-calls-change-nothing"></a>Refused calls change nothing | linux-cpu: holds | [`crowd_blender`](../tests/crowd_blender.py#L367) |
| <a id="crowds-each-agent-takes-the-allowed-velocity-closest-to-the"></a>Each agent takes the allowed velocity closest to the one it wants | linux-cpu: 1.99883 (limit: under 1.99907) | [`crowd_math`](../tests/crowd_math.py#L77) |
| <a id="crowds-the-way-around-a-wall-is-the-shortest-within"></a>The way around a wall is the shortest within 8 percent | linux-cpu: 0.0699 (limit: at most 0.08) | [`crowd_math`](../tests/crowd_math.py#L150) |
| <a id="crowds-steps-cover-exactly-the-ground-walked"></a>Steps cover exactly the ground walked | linux-cpu: holds | [`crowd_math`](../tests/crowd_math.py#L217) |
| <a id="crowds-a-close-up-character-exports-to-glb-with-its"></a>A close-up character exports to GLB with its skin and its own path, and no other clip | linux-cpu: 153 (limit: over 20) | [`crowds`](../tests/crowds.py#L116) |
| <a id="crowds-people-pick-up-speed-no-faster-than-about-1"></a>People pick up speed no faster than about 1 m/s each second, and frightened animals no faster than about 6 | linux-cpu: 1 (limit: under 1.05) | [`crowd_math`](../tests/crowd_math.py#L103) |
| <a id="crowds-forty-people-who-all-cross-the-same-middle-get"></a>Forty people who all cross the same middle get through, with five different seeds | linux-cpu: 0.602 (limit: under 1) | [`crowd_math`](../tests/crowd_math.py#L95) |
| <a id="crowds-a-walking-crowd-with-a-route-is-already-on"></a>A walking crowd with a route is already on its way on the first frame | linux-cpu: 1.32 (limit: over 1) | [`crowd_blender`](../tests/crowd_blender.py#L272) |
| <a id="crowds-soles-stay-within-about-a-centimeter-of-the-floor"></a>Soles stay within about a centimeter of the floor while people change between standing and walking speeds | linux-cpu: 0.00587 (limit: under 0.012) | [`crowd_blender`](../tests/crowd_blender.py#L284) |
| <a id="crowds-the-lighter-copies-keep-the-character-s-surface-within"></a>The lighter copies keep the character's surface within 2 cm in every pose, with no skin stretched between a hand and a thigh | linux-cpu: 0.00859 (limit: under 0.02) | [`crowd_blender`](../tests/crowd_blender.py#L205) |

<a id="fluids"></a>

## Water, smoke and light

| Claim | Measured | Test |
|---|---|---|
| <a id="fluids-water-glass-and-diamond-mirror-the-share-of-light"></a>Water, glass and diamond mirror the share of light Fresnel's equations give, from straight on to 75 degrees | linux-cpu: 0.0134% (limit: at most 0.6) | [`fluids_blender`](../tests/fluids_blender.py#L146) |
| <a id="fluids-seven-metals-reflect-the-share-and-color-their-measured"></a>Seven metals reflect the share and color their measured refractive index gives | linux-cpu: 0.0000024 (limit: at most 0.006) | [`fluids_blender`](../tests/fluids_blender.py#L157) |
| <a id="fluids-light-leaves-a-mirror-at-the-angle-it-came"></a>Light leaves a mirror at the angle it came in, within 0.15 degrees | linux-cpu: 0.0117 (limit: at most 0.15) | [`fluids_blender`](../tests/fluids_blender.py#L170) |
| <a id="fluids-water-and-glass-bend-light-by-snell-s-law"></a>Water and glass bend light by Snell's law, within 0.2 degrees | linux-cpu: 0.109 (limit: at most 0.2) | [`fluids_blender`](../tests/fluids_blender.py#L185) |
| <a id="fluids-water-gets-bluer-with-depth-by-its-measured-absorption"></a>Water gets bluer with depth by its measured absorption | linux-cpu: 0.00119 (limit: at most 0.012) | [`fluids_blender`](../tests/fluids_blender.py#L197) |
| <a id="fluids-wet-matte-surfaces-darken-as-the-thin-film-model"></a>Wet matte surfaces darken as the thin-film model of Lekner and Dorf predicts, within 0.03 | linux-cpu: 0.00035 (limit: at most 0.03) | [`fluids_blender`](../tests/fluids_blender.py#L220) |
| <a id="fluids-puddles-cover-the-share-of-the-ground-that-was"></a>Puddles cover the share of the ground that was asked for, within 2 points | linux-cpu: 0.00344 (limit: at most 0.02) | [`fluids_blender`](../tests/fluids_blender.py#L229) |
| <a id="fluids-fast-caustics-behind-a-glass-ball-carry-the-light"></a>Fast caustics behind a glass ball carry the light the ball lets through, within 6 points | linux-cpu: 0.0453 (limit: at most 0.06) | [`fluids_blender`](../tests/fluids_blender.py#L288) |
| <a id="fluids-at-the-stated-visibility-a-fog-leaves-2-of"></a>At the stated visibility a fog leaves 2% of the light | linux-cpu: 0.0000021 (limit: at most 0.012) | [`fluids_blender`](../tests/fluids_blender.py#L323) |
| <a id="fluids-patchy-fog-keeps-its-average-density-within-6"></a>Patchy fog keeps its average density, within 6% | linux-cpu: 0.00521 (limit: at most 0.06) | [`fluids_blender`](../tests/fluids_blender.py#L334) |
| <a id="fluids-fog-drifts-at-the-wind-speed"></a>Fog drifts at the wind speed | linux-cpu: 0.996 (limit: over 0.9) | [`fluids_blender`](../tests/fluids_blender.py#L348) |
| <a id="fluids-water-rises-by-the-volume-of-what-goes-in"></a>Water rises by the volume of what goes in, within 1% | linux-cpu: 0.00793 (limit: at most 0.01) | [`fluids_blender`](../tests/fluids_blender.py#L379) |
| <a id="fluids-waves-swing-at-the-gravity-capillary-speed-for-their"></a>Waves swing at the gravity-capillary speed for their length and depth, within 1%, on Earth and on the Moon | linux-cpu: 0.0000024 (limit: at most 0.01) | [`fluids_blender`](../tests/fluids_blender.py#L418) |
| <a id="fluids-the-same-settings-give-the-same-water-byte-for"></a>The same settings give the same water, byte for byte, on the same machine | linux-cpu: holds | [`fluids_blender`](../tests/fluids_blender.py#L438) |
| <a id="fluids-floating-things-settle-at-the-depth-their-density-gives"></a>Floating things settle at the depth their density gives, within 4 mm on a 40 cm crate | linux-cpu: 0.00081 (limit: at most 0.004) | [`fluids_blender`](../tests/fluids_blender.py#L455) |
| <a id="fluids-waves-too-steep-to-stand-break-without-losing-water"></a>Waves too steep to stand break without losing water | linux-cpu: 0.00046 (limit: under 0.00065) | [`fluids_blender`](../tests/fluids_blender.py#L428) |
| <a id="fluids-poured-liquid-is-neither-made-nor-lost-liters-in"></a>Poured liquid is neither made nor lost: liters in the box plus liters that left equal liters poured, within 5 milliliters | linux-cpu: 0.001 (limit: at most 0.005) | [`fluidsim_blender`](../tests/fluidsim_blender.py#L150) |
| <a id="fluids-liquid-falls-by-g-t-squared-over-2-within"></a>Liquid falls by g t squared over 2, within 2 mm | linux-cpu: 0.000036 (limit: at most 0.002) | [`fluidsim_blender`](../tests/fluidsim_blender.py#L93) |
| <a id="fluids-water-in-a-tank-sloshes-at-the-period-wave"></a>Water in a tank sloshes at the period wave theory gives, within 3% | linux-cpu: 0.0051 (limit: at most 0.03) | [`fluidsim_blender`](../tests/fluidsim_blender.py#L117) |
| <a id="fluids-viscosity-slows-flow-in-a-duct-by-the-exact"></a>Viscosity slows flow in a duct by the exact law, within 0.01 | linux-cpu: 0.00437 (limit: at most 0.01) | [`fluidsim_blender`](../tests/fluidsim_blender.py#L134) |
| <a id="fluids-a-sunk-ball-lifts-the-water-by-its-own"></a>A sunk ball lifts the water by its own volume: mean height within 1 mm, and it stays | linux-cpu: 0.00057 (limit: at most 0.001) | [`fluidsim_blender`](../tests/fluidsim_blender.py#L193) |
| <a id="fluids-still-water-stays-still-under-1-mm-s"></a>Still water stays still, under 1 mm/s | linux-cpu: 0.000045 (limit: under 0.001) | [`fluidsim_blender`](../tests/fluidsim_blender.py#L100) |
| <a id="fluids-a-splash-never-gains-more-than-1-energy"></a>A splash never gains more than 1% energy | linux-cpu: 1 (limit: under 1.01) | [`fluidsim_blender`](../tests/fluidsim_blender.py#L141) |
| <a id="fluids-a-cup-with-walls-thinner-than-a-grid-cell"></a>A cup with walls thinner than a grid cell holds what is poured in | linux-cpu: 1 (limit: over 0.995) | [`fluidsim_blender`](../tests/fluidsim_blender.py#L166) |
| <a id="fluids-hotter-smoke-rises-faster"></a>Hotter smoke rises faster | linux-cpu: 0.947 (limit: under 1.41) | [`fluidsim_blender`](../tests/fluidsim_blender.py#L303) |
| <a id="fluids-smoke-is-stopped-by-a-ceiling"></a>Smoke is stopped by a ceiling | linux-cpu: 0.8 (limit: under 0.9) | [`fluidsim_blender`](../tests/fluidsim_blender.py#L317) |
| <a id="fluids-wind-carries-smoke-along"></a>Wind carries smoke along | linux-cpu: 0.196 (limit: over 0.1) | [`fluidsim_blender`](../tests/fluidsim_blender.py#L309) |
| <a id="fluids-in-a-long-pour-into-a-thin-glass-no"></a>In a long pour into a thin glass, no water moves more than 10% faster than a full fall would make it | linux-cpu: 5.13 (limit: under 6.03) | [`fluidsim_blender`](../tests/fluidsim_blender.py#L177) |
| <a id="fluids-in-a-real-dam-break-measured-at-marin-spheric"></a>In a real dam break measured at MARIN (SPHERIC test 2), liquid_sim gives the water height at all four gauges to within 5.5 cm on average over 6 seconds, from 55 cm of water. The limit was set before the first comparison | linux-cpu: 25.7 mm (limit: at most 55) | [`dam_break`](../tests/dam_break.py#L143) |
| <a id="fluids-the-gauges-h1-and-h3-are-swapped-in-the"></a>The gauges H1 and H3 are swapped in the published dam break file: its H1 is wet before the water reaches the box that H1 stands behind. They are read swapped here. Read as labelled, those two miss by about 7 cm | linux-cpu: 0.218 (limit: under 0.393); 0.393 (limit: under 0.92) | [`dam_break`](../tests/dam_break.py#L126) |
| <a id="fluids-crashing-water-throws-spray-foam-and-bubbles-and-none"></a>Crashing water throws spray, foam and bubbles, and none of it ends up inside an obstacle | linux-cpu: 0 | [`fluidsim_blender`](../tests/fluidsim_blender.py#L237) |
| <a id="fluids-calm-water-stays-clear"></a>Calm water stays clear | linux-cpu: 0 | [`fluidsim_blender`](../tests/fluidsim_blender.py#L242) |
| <a id="fluids-turning-foam-on-does-not-change-the-water-itself"></a>Turning foam on does not change the water itself | linux-cpu: holds | [`fluidsim_blender`](../tests/fluidsim_blender.py#L251) |

<a id="destruct"></a>

## Destruction

| Claim | Measured | Test |
|---|---|---|
| <a id="destruct-pieces-of-every-pattern-are-closed-and-add-up"></a>Pieces of every pattern are closed and add up to the solid's volume within 0.1% | linux-cpu: 0.00076% (limit: under 0.1) | [`destruct_blender`](../tests/destruct_blender.py#L108) |
| <a id="destruct-rough-pieces-fit-back-together-with-no-gap-and"></a>Rough pieces fit back together with no gap and no overlap | linux-cpu: 3,000 (limit: at least 2,997) | [`destruct_blender`](../tests/destruct_blender.py#L155) |
| <a id="destruct-the-same-seed-breaks-the-same-way-in-a"></a>The same seed breaks the same way in a new session | linux-cpu: holds | [`destruct_blender`](../tests/destruct_blender.py#L164) |
| <a id="destruct-the-outside-keeps-its-material-and-the-broken-faces"></a>The outside keeps its material and the broken faces get their own | linux-cpu: holds | [`destruct_blender`](../tests/destruct_blender.py#L190) |
| <a id="destruct-impact-makes-pieces-near-the-hit-far-smaller-than"></a>impact makes pieces near the hit far smaller than those away from it | linux-cpu: 42.3 (limit: over 5) | [`destruct_blender`](../tests/destruct_blender.py#L204) |
| <a id="destruct-pieces-weigh-their-volume-times-the-density"></a>Pieces weigh their volume times the density | linux-cpu: holds | [`destruct_blender`](../tests/destruct_blender.py#L232) |
| <a id="destruct-a-bond-s-area-is-the-real-contact-area"></a>A bond's area is the real contact area, within 2% on brickwork | linux-cpu: 0 (limit: under 0.02) | [`destruct_blender`](../tests/destruct_blender.py#L277) |
| <a id="destruct-a-bond-holds-85-of-its-rated-load-and"></a>A bond holds 85% of its rated load and snaps at 115%, across frame rates and substeps | linux-cpu: holds | [`destruct_blender`](../tests/destruct_blender.py#L301) |
| <a id="destruct-a-bonded-wall-under-its-own-weight-does-not"></a>A bonded wall under its own weight does not move or tear | linux-cpu: holds | [`destruct_blender`](../tests/destruct_blender.py#L311) |
| <a id="destruct-pieces-still-collide-after-their-bond-has-torn"></a>Pieces still collide after their bond has torn | linux-cpu: 0 (limit: under 0.02) | [`destruct_blender`](../tests/destruct_blender.py#L323) |
| <a id="destruct-clusters-break-into-clumps-first"></a>Clusters break into clumps first | linux-cpu: 194 (limit: over 0) | [`destruct_blender`](../tests/destruct_blender.py#L336) |
| <a id="destruct-a-crumble-front-travels-at-the-speed-asked"></a>A crumble front travels at the speed asked | linux-cpu: 1.09 (limit: under 1.6) | [`destruct_blender`](../tests/destruct_blender.py#L356) |
| <a id="destruct-a-projectile-flies-at-the-speed-asked-within-1"></a>A projectile flies at the speed asked, within 1% | linux-cpu: 0.00045 (limit: under 0.01) | [`destruct_blender`](../tests/destruct_blender.py#L376) |
| <a id="destruct-a-projectile-hits-on-the-frame-asked-or-one"></a>A projectile hits on the frame asked, or one later | linux-cpu: 31 (must be one of [30, 31]) | [`destruct_blender`](../tests/destruct_blender.py#L379) |
| <a id="destruct-a-blast-throws-pieces-at-the-speed-asked-within"></a>A blast throws pieces at the speed asked, within 20% | linux-cpu: 7.58 (limit: under 8.11); 10.4541 (limit: under 10.4867) | [`destruct_blender`](../tests/destruct_blender.py#L395) |
| <a id="destruct-recorded-hits-have-the-frame-free-fall-predicts"></a>Recorded hits have the frame free fall predicts | linux-cpu: 0.258 (limit: over -0.5); 0.258 (limit: under 1.6) | [`destruct_blender`](../tests/destruct_blender.py#L405) |
| <a id="destruct-two-trial-runs-give-the-same-result-and-the"></a>Two trial runs give the same result, and the keyed run matches them | linux-cpu: holds | [`destruct_blender`](../tests/destruct_blender.py#L420) |
| <a id="destruct-the-keys-replay-without-any-cache-also-after-saving"></a>The keys replay without any cache, also after saving and opening the file | linux-cpu: 0 (limit: under 0.00001) | [`destruct_blender`](../tests/destruct_blender.py#L443) |
| <a id="destruct-the-unbroken-original-shows-until-the-break"></a>The unbroken original shows until the break | linux-cpu: holds | [`destruct_blender`](../tests/destruct_blender.py#L438) |
| <a id="destruct-chips-start-where-and-when-the-simulation-recorded-an"></a>Chips start where and when the simulation recorded an impact | linux-cpu: 0.029 (limit: under 0.15) | [`destruct_blender`](../tests/destruct_blender.py#L547) |
| <a id="destruct-no-chip-shows-before-the-hit"></a>No chip shows before the hit | linux-cpu: 0 | [`destruct_blender`](../tests/destruct_blender.py#L521) |
| <a id="destruct-dust-shows-in-a-render-at-the-impact-and"></a>Dust shows in a render at the impact and is gone later | linux-cpu: 0 (limit: under 0.0001) | [`destruct_blender`](../tests/destruct_blender.py#L577) |
| <a id="destruct-a-refused-call-leaves-the-scene-as-it-was"></a>A refused call leaves the scene as it was | linux-cpu: holds | [`destruct_blender`](../tests/destruct_blender.py#L90) |
| <a id="destruct-pieces-keep-their-motion-in-an-exported-glb"></a>Pieces keep their motion in an exported GLB | linux-cpu: 55 | [`destruct`](../tests/destruct.py#L122) |

<a id="matter"></a>

## Natural physics

| Claim | Measured | Test |
|---|---|---|
| <a id="matter-weight-comes-from-the-mesh-s-volume-and-the"></a>weight comes from the mesh's volume and the material's density | linux-cpu: 0.062 (limit: at most 0.01) | [`matter_blender`](../tests/matter_blender.py#L101) |
| <a id="matter-things-fall-at-the-right-rate-in-a-vacuum"></a>things fall at the right rate in a vacuum and on the Moon | linux-cpu: 0.0102 (limit: at most 0.0005) | [`matter_blender`](../tests/matter_blender.py#L113) |
| <a id="matter-a-bounce-keeps-the-material-s-share-of-the"></a>a bounce keeps the material's share of the speed | linux-cpu: 0.0008 (limit: at most 0.02) | [`matter_blender`](../tests/matter_blender.py#L123) |
| <a id="matter-things-slide-down-a-slope-at-the-rate-friction"></a>things slide down a slope at the rate friction allows, and hold when it is shallow enough | linux-cpu: 0.0008 (limit: at most 0.02) | [`matter_blender`](../tests/matter_blender.py#L141) |
| <a id="matter-a-ball-rolls-at-5-7-of-the-slope"></a>a ball rolls at 5/7 of the slope's pull | linux-cpu: 0.00144 (limit: at most 0.02) | [`matter_blender`](../tests/matter_blender.py#L156) |
| <a id="matter-a-pendulum-keeps-time-within-half-a-percent"></a>a pendulum keeps time within half a percent | linux-cpu: 0.00898% (limit: at most 0.5) | [`matter_blender`](../tests/matter_blender.py#L167) |
| <a id="matter-a-chain-with-a-weight-eight-times-its-links"></a>a chain with a weight eight times its links does not stretch or gain height | linux-cpu: 0 (limit: under 0.555) | [`matter_blender`](../tests/matter_blender.py#L185) |
| <a id="matter-a-spinning-wheel-leans-round-at-the-gyroscope-formula"></a>a spinning wheel leans round at the gyroscope formula's rate | linux-cpu: 0.00073 (limit: at most 0.03) | [`matter_blender`](../tests/matter_blender.py#L200) |
| <a id="matter-a-stack-stands-and-comes-to-rest"></a>a stack stands and comes to rest | linux-cpu: holds | [`matter_blender`](../tests/matter_blender.py#L224) |
| <a id="matter-a-falling-light-ball-reaches-its-terminal-speed-within"></a>a falling light ball reaches its terminal speed within 15 percent | linux-cpu: 1.08 (limit: at most 0.15) | [`matter_blender`](../tests/matter_blender.py#L289) |
| <a id="matter-ice-floats-as-deep-as-archimedes-says"></a>ice floats as deep as Archimedes says | linux-cpu: 0.00391 (limit: at most 0.006) | [`matter_blender`](../tests/matter_blender.py#L299) |
| <a id="matter-in-a-spinning-station-a-thrown-thing-curves-as"></a>in a spinning station a thrown thing curves as it should | linux-cpu: 0.00486 (limit: under 0.02) | [`matter_blender`](../tests/matter_blender.py#L317) |
| <a id="matter-blender-s-own-gravity-is-set-to-the-same"></a>Blender's own gravity is set to the same value | linux-cpu: holds | [`matter_blender`](../tests/matter_blender.py#L331) |
| <a id="matter-cloth-stretches-under-4-percent-when-draped"></a>cloth stretches under 4 percent when draped | linux-cpu: 0.007 (limit: under 0.04) | [`matter_blender`](../tests/matter_blender.py#L353) |
| <a id="matter-a-silk-flag-in-a-gusty-breeze-stretches-under"></a>a silk flag in a gusty breeze stretches under 6 percent at its worst moment | linux-cpu: 0.0424 (limit: under 0.06) | [`matter_blender`](../tests/matter_blender.py#L367) |
| <a id="matter-sheets-droop-within-10-percent-of-the-bending-formula"></a>sheets droop within 10 percent of the bending formula | linux-cpu: 0.00021 (limit: at most 0.1) | [`matter_blender`](../tests/matter_blender.py#L386) |
| <a id="matter-a-soft-block-squashes-within-20-percent-of-the"></a>a soft block squashes within 20 percent of the formula | linux-cpu: 0.00177 (limit: at most 0.2) | [`matter_blender`](../tests/matter_blender.py#L402) |
| <a id="matter-a-soft-block-keeps-its-volume-within-3-percent"></a>a soft block keeps its volume within 3 percent | linux-cpu: 0.000081 (limit: at most 0.03) | [`matter_blender`](../tests/matter_blender.py#L408) |
| <a id="matter-hair-does-not-stretch"></a>hair does not stretch | linux-cpu: 0.00111 (limit: under 0.02) | [`matter_blender`](../tests/matter_blender.py#L445) |
| <a id="matter-plants-lean-down-wind-and-their-feet-stay-in"></a>plants lean down wind and their feet stay in the ground | linux-cpu: 0 (limit: under 0.0001) | [`matter_blender`](../tests/matter_blender.py#L469) |
| <a id="matter-a-dry-sand-heap-rests-at-a-natural-slope"></a>a dry sand heap rests at a natural slope | linux-cpu: 27.3 (limit: over 22); 27.3 (limit: under 38) | [`matter_blender`](../tests/matter_blender.py#L492) |
| <a id="matter-the-same-scene-gives-the-same-motion-also-in"></a>the same scene gives the same motion, also in a newly started Blender | linux-cpu: holds | [`matter_blender`](../tests/matter_blender.py#L522) |
| <a id="matter-clearing-a-bake-puts-things-back-exactly"></a>clearing a bake puts things back exactly | linux-cpu: holds | [`matter_blender`](../tests/matter_blender.py#L524) |
| <a id="matter-all-48-materials-can-be-used-and-bring-a"></a>all 48 materials can be used and bring a look | linux-cpu: holds | [`matter_blender`](../tests/matter_blender.py#L571) |
| <a id="matter-the-gyroscope-reads-felt-weight-within-1-percent"></a>the gyroscope reads felt weight within 1 percent | linux-cpu: 0.00373 (limit: at most 0.01) | [`matter_blender`](../tests/matter_blender.py#L586) |
| <a id="matter-the-gyroscope-tells-a-real-jump-from-a-floaty"></a>the gyroscope tells a real jump from a floaty one | linux-cpu: "falls like a real thing" | [`matter_blender`](../tests/matter_blender.py#L606) |

<a id="vehicles"></a>

## Vehicles

| Claim | Measured | Test |
|---|---|---|
| <a id="vehicles-a-driven-car-s-tyres-stand-still-where-they"></a>A driven car's tyres stand still where they touch the road, within 2% of its speed | linux-cpu: 0.00412 (limit: under 0.02) | [`vehicles_blender`](../tests/vehicles_blender.py#L70) |
| <a id="vehicles-on-rough-ground-every-tyre-stays-within-3-cm"></a>On rough ground every tyre stays within 3 cm of the surface, on every frame looked at | linux-cpu: 0.0206 (limit: under 0.03) | [`vehicles_blender`](../tests/vehicles_blender.py#L119) |
| <a id="vehicles-in-a-bend-the-inner-front-wheel-steers-more"></a>In a bend the inner front wheel steers more than the outer one | linux-cpu: 0.243 (limit: over 0.214) | [`vehicles_blender`](../tests/vehicles_blender.py#L95) |
| <a id="vehicles-the-body-leans-out-of-a-bend"></a>The body leans out of a bend | linux-cpu: 1.03 (limit: over 0.967) | [`vehicles_blender`](../tests/vehicles_blender.py#L137) |
| <a id="vehicles-the-nose-dips-under-braking"></a>The nose dips under braking | linux-cpu: 0.566 (limit: over 0.444) | [`vehicles_blender`](../tests/vehicles_blender.py#L141) |
| <a id="vehicles-rigging-your-own-car-model-moves-none-of-its"></a>Rigging your own car model moves none of its parts | linux-cpu: 0.00000012 (limit: under 0.00001) | [`vehicles_blender`](../tests/vehicles_blender.py#L152) |
| <a id="vehicles-60-cars-in-a-city-keep-at-least-30"></a>60 cars in a city keep at least 30 cm apart, bumper to bumper and side to side | linux-cpu: 4.58 (limit: over 0.3) | [`vehicles_blender`](../tests/vehicles_blender.py#L206) |
| <a id="vehicles-none-of-the-60-cars-drives-into-a-building"></a>None of the 60 cars drives into a building or over a kerb | linux-cpu: 0 | [`vehicles_blender`](../tests/vehicles_blender.py#L213) |
| <a id="vehicles-the-same-seed-gives-the-same-traffic"></a>The same seed gives the same traffic | linux-cpu: holds | [`vehicles_blender`](../tests/vehicles_blender.py#L236) |

<a id="editable"></a>

## Editable worlds

| Claim | Measured | Test |
|---|---|---|
| <a id="editable-showing-two-versions-of-a-bridge-from-the-artist"></a>Showing two versions of a bridge from the artist's camera leaves every object, plant and sky in the file as it was | linux-cpu: holds | [`editable_e2e`](../tests/editable_e2e.py#L110) |
| <a id="editable-part-of-a-proposal-can-be-accepted-and-the"></a>Part of a proposal can be accepted and the rest refused: the wider bridge is built and its new light is not | linux-cpu: holds | [`editable_e2e`](../tests/editable_e2e.py#L120) |
| <a id="editable-paint-by-hand-stays-on-a-bridge-that-is"></a>Paint by hand stays on a bridge that is made wider | linux-cpu: holds | [`editable_e2e`](../tests/editable_e2e.py#L125) |
| <a id="editable-undo-takes-back-only-the-last-ai-change-every"></a>Undo takes back only the last AI change: every object reads the same as before it, hand edits included | linux-cpu: holds | [`editable_e2e`](../tests/editable_e2e.py#L180) |
| <a id="editable-redo-gives-exactly-the-result-it-gave-the-first"></a>Redo gives exactly the result it gave the first time | linux-cpu: holds | [`editable_e2e`](../tests/editable_e2e.py#L186) |
| <a id="editable-after-someone-goes-on-working-on-the-file-in"></a>After someone goes on working on the file in plain Blender, a plan with no request would write nothing over their work | linux-cpu: holds | [`editable_e2e`](../tests/editable_e2e.py#L200) |
| <a id="editable-the-bridge-shows-as-much-in-the-artist-s"></a>The bridge shows as much in the artist's picture after trees are added as before | linux-cpu: 0.0122 (limit: over 0.01); 0.0113 (limit: over 0.0102) | [`editable_e2e`](../tests/editable_e2e.py#L148) |
| <a id="editable-the-same-request-makes-no-edit-the-second-time"></a>The same request makes no edit the second time | linux-cpu: holds | [`editable`](../tests/editable.py#L182) |
| <a id="editable-a-plant-moved-by-hand-keeps-its-place-when"></a>A plant moved by hand keeps its place when its layer is made again | linux-cpu: holds | [`editable`](../tests/editable.py#L1056) |
| <a id="editable-a-plant-deleted-by-hand-stays-deleted-when-its"></a>A plant deleted by hand stays deleted when its layer is made again | linux-cpu: holds | [`editable`](../tests/editable.py#L1057) |
| <a id="editable-a-swimming-fish-is-not-taken-for-something-that"></a>A swimming fish is not taken for something that stands on the stream bed | linux-cpu: holds | [`editable`](../tests/editable.py#L550) |
| <a id="editable-asking-for-fewer-plants-keeps-the-ones-that-stay"></a>Asking for fewer plants keeps the ones that stay exactly where they were | linux-cpu: holds | [`editable`](../tests/editable.py#L1362) |
| <a id="editable-a-part-with-shape-keys-added-by-hand-gets"></a>A part with shape keys added by hand gets its new width on screen, and the keys keep their effect | linux-cpu: 1.77 (limit: over 1.66) | [`editable`](../tests/editable.py#L1270) |
| <a id="editable-undo-never-asks-again-about-a-part-the-artist"></a>Undo never asks again about a part the artist chose to keep | linux-cpu: holds | [`editable`](../tests/editable.py#L1226) |
| <a id="editable-hand-work-done-after-a-change-stays-when-that"></a>Hand work done after a change stays when that change is undone | linux-cpu: holds | [`editable`](../tests/editable.py#L1197) |
| <a id="editable-without-its-leaves-every-new-tree-is-one-connected"></a>Without its leaves every new tree is one connected thing: no twig floats | linux-cpu: holds | [`plants`](../tests/plants.py#L157) |
| <a id="editable-every-leaf-and-blossom-sits-on-a-twig-within"></a>Every leaf and blossom sits on a twig, within a hundredth of the tree's height | linux-cpu: 0 | [`plants`](../tests/plants.py#L181) |
| <a id="editable-more-blossom-changes-no-branch-and-moves-no-blossom"></a>More blossom changes no branch and moves no blossom that was there | linux-cpu: holds | [`plants`](../tests/plants.py#L169) |
| <a id="editable-the-same-seed-gives-the-same-plant-to-the"></a>The same seed gives the same plant, to the last bit, in another session of Blender | linux-cpu: holds | [`plants`](../tests/plants.py#L195) |
| <a id="editable-a-branch-cut-by-hand-stays-cut-when-the"></a>A branch cut by hand stays cut when the tree blossoms more | linux-cpu: holds | [`plants`](../tests/plants.py#L229) |
| <a id="editable-a-tree-that-would-hide-the-shot-is-asked"></a>A tree that would hide the shot is asked about first, and the way out it offers works | linux-cpu: holds | [`plants`](../tests/plants.py#L706) |
| <a id="editable-when-the-water-rises-the-reeds-move-out-with"></a>When the water rises, the reeds move out with its edge | linux-cpu: 22.4 (limit: over 19.3) | [`plants`](../tests/plants.py#L832) |
| <a id="editable-when-the-water-rises-there-is-less-dry-grass"></a>When the water rises, there is less dry grass | linux-cpu: 9,339 (limit: under 9,708) | [`plants`](../tests/plants.py#L837) |
| <a id="editable-when-the-water-rises-the-trees-far-from-it"></a>When the water rises, the trees far from it stay where they were | linux-cpu: 20 (limit: at least 19.4) | [`plants`](../tests/plants.py#L845) |
| <a id="editable-grown-crowns-leave-each-other-room-across-kinds-of"></a>Grown crowns leave each other room, across kinds of tree | linux-cpu: 0.0214 (limit: at least -0.0001) | [`plants`](../tests/plants.py#L855) |
| <a id="editable-in-a-film-shot-a-world-is-changed-around"></a>In a film shot, a world is changed around linked shrines, an animated crane with a library override and a moving camera: links, overrides, keys, places and frame range read the same afterwards | linux-cpu: holds | [`film_e2e`](../tests/film_e2e.py#L47) |
| <a id="editable-changing-a-shot-never-writes-to-the-asset-files"></a>Changing a shot never writes to the asset files it links to | linux-cpu: holds | [`film_e2e`](../tests/film_e2e.py#L77) |
| <a id="editable-the-ground-under-two-linked-shrines-stays-exactly-where"></a>The ground under two linked shrines stays exactly where it was when the stream beside them moves | linux-cpu: holds | [`film_e2e`](../tests/film_e2e.py#L78) |
| <a id="editable-a-linked-shrine-stays-in-view-on-every-checked"></a>A linked shrine stays in view on every checked frame of a moving camera after trees are added | linux-cpu: holds | [`film_e2e`](../tests/film_e2e.py#L82) |
| <a id="editable-the-tree-a-shot-is-framed-around-is-still"></a>The tree a shot is framed around is still there after the layer is made denser | linux-cpu: holds | [`film_e2e`](../tests/film_e2e.py#L80) |
| <a id="editable-a-tool-asked-to-move-a-linked-object-refuses"></a>A tool asked to move a linked object refuses, names the file it comes from and says how to override it | linux-cpu: holds | [`film_e2e`](../tests/film_e2e.py#L95) |
| <a id="editable-when-the-asset-department-publishes-a-new-version-the"></a>When the asset department publishes a new version, the plan says which object changed | linux-cpu: holds | [`film_e2e`](../tests/film_e2e.py#L110) |
| <a id="editable-a-standing-tree-is-never-pushed-out-by-a"></a>A standing tree is never pushed out by a new one | linux-cpu: holds | [`editable`](../tests/editable.py#L1115) |
| <a id="editable-holding-the-ground-covers-a-corner-that-hangs-over"></a>Holding the ground covers a corner that hangs over a slope | linux-cpu: 0 (limit: under 0.002) | [`editable`](../tests/editable.py#L686) |
| <a id="editable-exporting-a-level-for-a-game-puts-every-tree"></a>Exporting a level for a game puts every tree and stone of the world in the file, each as a node named by its own number | linux-cpu: 49 (limit: over 30) | [`level_e2e`](../tests/level_e2e.py#L102) |
| <a id="editable-after-the-ai-moves-a-creek-and-adds-trees"></a>After the AI moves a creek and adds trees, a level exported again has the same crates, spawns, trigger, gate, custom properties and animation as before, byte for byte in shape | linux-cpu: holds | [`level_e2e`](../tests/level_e2e.py#L116) |
| <a id="editable-after-undo-the-exported-game-file-is-byte-for"></a>After undo, the exported game file is byte for byte the first one | linux-cpu: holds | [`level_e2e`](../tests/level_e2e.py#L127) |
| <a id="editable-trees-that-stay-keep-their-name-and-place-in"></a>Trees that stay keep their name and place in the game file from one export to the next | linux-cpu: holds | [`level_e2e`](../tests/level_e2e.py#L122) |
| <a id="editable-plants-too-dense-for-a-game-file-are-named"></a>Plants too dense for a game file are named in the answer instead of missing without a word | linux-cpu: holds | [`level_e2e`](../tests/level_e2e.py#L132) |
| <a id="editable-an-export-says-which-materials-would-come-out-white"></a>An export says which materials would come out white in a game | linux-cpu: 1 | [`level_e2e`](../tests/level_e2e.py#L103) |
| <a id="editable-in-three-js-the-ground-under-every-gameplay-object"></a>In three.js the ground under every gameplay object is where it was before the creek moved | linux-cpu: 0 (limit: under 0.01) | [`level_e2e`](../tests/level_e2e.py#L149) |
| <a id="editable-both-versions-of-the-level-pass-the-khronos-validator"></a>Both versions of the level pass the Khronos validator without errors | linux-cpu: 0; 0 | [`level_e2e`](../tests/level_e2e.py#L143) |
| <a id="editable-an-ai-changes-the-look-of-a-hand-made"></a>An AI changes the look of a hand-made material and none of the artist's nodes, wires or drivers is written | linux-cpu: holds | [`hero_e2e`](../tests/hero_e2e.py#L74) |
| <a id="editable-two-looks-of-a-material-are-shown-from-the"></a>Two looks of a material are shown from the same camera and the file stays as it was | linux-cpu: holds | [`hero_e2e`](../tests/hero_e2e.py#L73) |
| <a id="editable-one-part-of-a-look-is-accepted-and-the"></a>One part of a look is accepted and the other turned down | linux-cpu: holds | [`hero_e2e`](../tests/hero_e2e.py#L75) |
| <a id="editable-another-object-that-wears-the-same-material-keeps-its"></a>Another object that wears the same material keeps its look unless the artist says otherwise | linux-cpu: holds | [`hero_e2e`](../tests/hero_e2e.py#L76) |
| <a id="editable-what-the-artist-recolored-painted-and-dented-after-the"></a>What the artist recolored, painted and dented after the AI's turn is all there after its next one | linux-cpu: holds | [`hero_e2e`](../tests/hero_e2e.py#L115) |
| <a id="editable-after-undo-the-picture-is-the-same-to-the"></a>After undo the picture is the same to the last pixel | linux-cpu: holds | [`hero_e2e`](../tests/hero_e2e.py#L119) |
| <a id="editable-taking-every-change-out-leaves-the-artist-s-node"></a>Taking every change out leaves the artist's node setup and no leftovers | linux-cpu: holds | [`hero_e2e`](../tests/hero_e2e.py#L122) |
| <a id="editable-a-slider-the-artist-moved-is-asked-about-not"></a>A slider the artist moved is asked about, not overwritten | linux-cpu: holds | [`hero_e2e`](../tests/hero_e2e.py#L86) |
| <a id="editable-an-export-says-when-a-hand-made-material-will"></a>An export says when a hand-made material will look different in a game | linux-cpu: holds | [`hero_e2e`](../tests/hero_e2e.py#L92) |
| <a id="editable-baked-for-a-game-a-lantern-keeps-its-glass"></a>Baked for a game, a lantern keeps its glass and flame | linux-cpu: holds | [`hero_e2e`](../tests/hero_e2e.py#L96) |
| <a id="editable-a-hand-made-material-baked-into-pictures-renders-like"></a>A hand-made material baked into pictures renders like the original | linux-cpu: 47.7 (limit: over 30) | [`hero_e2e`](../tests/hero_e2e.py#L127) |
| <a id="editable-a-change-that-fails-half-way-leaves-the-material"></a>A change that fails half way leaves the material as it was | linux-cpu: holds | [`look`](../tests/look.py#L310) |
| <a id="editable-a-change-can-be-kept-to-where-the-artist"></a>A change can be kept to where the artist painted a mask | linux-cpu: 0 (limit: under 0.002) | [`look`](../tests/look.py#L376) |
| <a id="editable-a-file-saved-while-its-ground-was-open-for"></a>A file saved while its ground was open for editing opens with the edit in it | linux-cpu: holds | [`editable`](../tests/editable.py#L981) |
| <a id="editable-a-pasted-layer-is-named-as-the-artist-s"></a>A pasted layer is named as the artist's copy, and as lying on the first | linux-cpu: holds | [`editable`](../tests/editable.py#L913) |
| <a id="editable-an-object-the-artist-deletes-leaves-the-file-also"></a>An object the artist deletes leaves the file, also when the world's plants kept away from it | linux-cpu: holds | [`editable`](../tests/editable.py#L821) |
| <a id="editable-after-an-artist-deletes-something-a-world-s-plants"></a>After an artist deletes something a world's plants kept away from, copied or grew on, the world can still be changed, and the plan names what rests | linux-cpu: holds | [`editable`](../tests/editable.py#L846) |

<a id="buildings"></a>

## Buildings and small towns

| Claim | Measured | Test |
|---|---|---|
| <a id="buildings-a-temple-goes-from-three-to-five-bays-through"></a>A temple goes from three to five bays through the server, and the five gaps between its front posts are equal to a millimetre, measured by a separate reader in the saved file | linux-cpu: 0 (limit: under 0.001) | [`buildings_e2e`](../tests/buildings_e2e.py#L103) |
| <a id="buildings-going-from-three-to-five-bays-leaves-a-hung"></a>Going from three to five bays leaves a hung lantern, a repainted post and a moved chair exactly as the artist left them | linux-cpu: holds | [`buildings_e2e`](../tests/buildings_e2e.py#L101) |
| <a id="buildings-the-front-row-of-roof-tiles-follows-the-curved"></a>The front row of roof tiles follows the curved eave: its height over the timber varies by less than 12 cm along the front | linux-cpu: 0.075 (limit: under 0.12) | [`buildings_e2e`](../tests/buildings_e2e.py#L108) |
| <a id="buildings-after-two-bays-are-added-rays-through-every-front"></a>After two bays are added, rays through every front bay meet that bay's own window or door first | linux-cpu: holds | [`buildings_e2e`](../tests/buildings_e2e.py#L105) |
| <a id="buildings-undoing-the-two-added-bays-gives-back-every-object"></a>Undoing the two added bays gives back every object, and redoing gives the same five bays | linux-cpu: holds | [`buildings_e2e`](../tests/buildings_e2e.py#L114) |
| <a id="buildings-a-workshop-made-by-the-same-rules-has-barn"></a>A workshop made by the same rules has barn doors that swing to 90 degrees, and a crate in their way is named | linux-cpu: holds | [`buildings_e2e`](../tests/buildings_e2e.py#L126) |
| <a id="buildings-in-a-farmyard-a-market-and-a-block-of"></a>In a farmyard, a market and a block of flats every door is reached on foot from the way in | linux-cpu: holds | [`buildings_e2e`](../tests/buildings_e2e.py#L136) |
| <a id="buildings-something-hanging-in-the-air-in-a-town-is"></a>Something hanging in the air in a town is reported by name | linux-cpu: holds | [`buildings_e2e`](../tests/buildings_e2e.py#L140) |
| <a id="buildings-every-request-that-built-these-buildings-and-towns-is"></a>Every request that built these buildings and towns is shorter than 120 characters | linux-cpu: 85 (limit: under 120) | [`buildings_e2e`](../tests/buildings_e2e.py#L232) |
| <a id="buildings-a-refused-or-conflicting-building-request-changes-nothing-in"></a>A refused or conflicting building request changes nothing in the scene | linux-cpu: holds | [`buildings_e2e`](../tests/buildings_e2e.py#L162) |
| <a id="buildings-all-twelve-building-styles-pass-the-building-check"></a>All twelve building styles pass the building check | linux-cpu: holds | [`buildings`](../tests/buildings.py#L287) |
| <a id="buildings-two-buildings-in-one-place-are-asked-about-before"></a>Two buildings in one place are asked about before anything is made | linux-cpu: holds | [`buildings`](../tests/buildings.py#L396) |
| <a id="buildings-digging-a-pond-under-a-standing-building-is-asked"></a>Digging a pond under a standing building is asked about | linux-cpu: "water:temple footing_in_water" | [`buildings`](../tests/buildings.py#L263) |
| <a id="buildings-growing-a-street-from-six-to-eleven-houses-moves"></a>Growing a street from six to eleven houses moves none of the first six | linux-cpu: holds | [`buildings`](../tests/buildings.py#L485) |
| <a id="buildings-changing-one-lot-of-a-street-leaves-its-neighbours"></a>Changing one lot of a street leaves its neighbours as they were | linux-cpu: holds | [`buildings`](../tests/buildings.py#L493) |
| <a id="buildings-a-wall-across-the-way-into-a-town-is"></a>A wall across the way into a town is found: the houses behind it are listed as not reached | linux-cpu: holds | [`buildings`](../tests/buildings.py#L476) |
| <a id="buildings-inside-a-batch-a-building-request-that-wrote-nothing"></a>Inside a batch, a building request that wrote nothing says so, and a fault the building check found is named | linux-cpu: holds | [`buildings_e2e`](../tests/buildings_e2e.py#L176) |
| <a id="buildings-adding-a-box-named-like-a-house-points-to"></a>Adding a box named like a house points to the tool that makes a whole one | linux-cpu: holds | [`buildings_e2e`](../tests/buildings_e2e.py#L165) |
| <a id="buildings-a-house-in-a-town-can-be-changed-by"></a>A house in a town can be changed by the name its parts carry in the scene, such as market.3 | linux-cpu: holds | [`buildings_e2e`](../tests/buildings_e2e.py#L170) |
| <a id="buildings-a-furnished-building-has-a-floor-in-every-room"></a>A furnished building has a floor in every room it names, in 11 styles, and the building check walks from the front door to each of those rooms | linux-cpu: holds | [`buildings`](../tests/buildings.py#L546) |
| <a id="buildings-furniture-stays-inside-its-room-measured-from-its-mesh"></a>Furniture stays inside its room, measured from its mesh | linux-cpu: holds | [`buildings`](../tests/buildings.py#L536) |
| <a id="buildings-pieces-of-furniture-do-not-stand-in-each-other"></a>Pieces of furniture do not stand in each other | linux-cpu: holds | [`buildings`](../tests/buildings.py#L543) |
| <a id="buildings-a-trunk-left-on-the-stairs-is-named-and"></a>A trunk left on the stairs is named, and every room above it counts as not reached | linux-cpu: holds | [`buildings`](../tests/buildings.py#L563) |
| <a id="buildings-a-chest-in-an-inside-doorway-is-named-with"></a>A chest in an inside doorway is named, with the room it shuts off | linux-cpu: a heavy chest (must be one of [World home inside 2 1_0 chair1, a heavy chest]) | [`buildings`](../tests/buildings.py#L573) |
| <a id="buildings-a-chair-moved-by-hand-stays-through-changes-of"></a>A chair moved by hand stays through changes of light, roof, colour, windows and doors | linux-cpu: holds | [`buildings`](../tests/buildings.py#L591) |
| <a id="buildings-a-change-that-would-lay-out-the-room-of"></a>A change that would lay out the room of a moved chair anew writes nothing until it is answered | linux-cpu: holds | [`buildings`](../tests/buildings.py#L598) |
| <a id="buildings-a-chair-that-hangs-in-the-air-indoors-is"></a>A chair that hangs in the air indoors is found | linux-cpu: holds | [`buildings`](../tests/buildings.py#L612) |
| <a id="buildings-one-room-changes-its-use-and-the-furniture-of"></a>One room changes its use and the furniture of the others stays | linux-cpu: holds | [`buildings`](../tests/buildings.py#L624) |
| <a id="buildings-taking-the-rooms-out-again-gives-back-exactly-the"></a>Taking the rooms out again gives back exactly the same shell | linux-cpu: holds | [`buildings`](../tests/buildings.py#L639) |
| <a id="buildings-in-a-furnished-apartment-block-a-market-and-a"></a>In a furnished apartment block, a market and a farmyard every room is reached on foot from the way in | linux-cpu: 10 (limit: at least 5); 130 (limit: at least 100) | [`buildings_e2e`](../tests/buildings_e2e.py#L222) |
| <a id="buildings-a-chair-moved-in-plain-blender-stays-when-the"></a>A chair moved in plain Blender stays when the saved house is opened again and changed through the server | linux-cpu: 1 | [`buildings_e2e`](../tests/buildings_e2e.py#L197) |

<a id="water"></a>

## Rivers, lakes, waterfalls and dams

| Claim | Measured | Test |
|---|---|---|
| <a id="water-rain-on-one-side-of-a-ridge-ends-in"></a>Rain on one side of a ridge ends in one river and rain on the other side in the other, along seven lines across the ridge, followed over the finished ground by a separate tracer | linux-cpu: holds | [`water`](../tests/water.py#L145) |
| <a id="water-rivers-that-find-their-own-way-only-fall-from"></a>Rivers that find their own way only fall from start to end, and no step is steeper than 45 degrees | linux-cpu: 0.000055 (limit: at least 0) | [`water`](../tests/water.py#L168) |
| <a id="water-with-erosion-on-water-from-every-point-of-the"></a>With erosion on, water from every point of the ground reaches a river, a pond or the edge: a separate tracer finds no hollow that holds it | linux-cpu: 0 | [`water`](../tests/water.py#L136) |
| <a id="water-adding-a-dam-moves-no-ground-and-the-water"></a>Adding a dam moves no ground, and the water it changes lies inside its own catchment, with one ground point of doubt along the ridge | linux-cpu: 0 | [`water`](../tests/water.py#L207) |
| <a id="water-raising-a-dam-and-undoing-it-gives-back-every"></a>Raising a dam and undoing it gives back every object exactly | linux-cpu: holds | [`water`](../tests/water.py#L227) |
| <a id="water-a-dam-too-high-to-hold-its-lake-changes"></a>A dam too high to hold its lake changes nothing and is asked about, and the height it offers instead works | linux-cpu: holds | [`water`](../tests/water.py#L254) |
| <a id="water-points-of-the-bed-and-banks-moved-by-hand"></a>Points of the bed and banks moved by hand stay where they were when a dam is added and raised | linux-cpu: holds | [`water`](../tests/water.py#L289) |
| <a id="water-water-check-names-a-hollow-somebody-dug-by-hand"></a>water_check names a hollow somebody dug by hand and says it was sculpted by hand | linux-cpu: holds | [`water`](../tests/water.py#L315) |
| <a id="water-read-from-the-saved-file-by-plain-blender-both"></a>Read from the saved file by plain Blender, both rivers fall more than 3 m, never climb, and their beds stay under the water | linux-cpu: -0.00062 (limit: at most 0); 7.52 (limit: over 3) | [`water_e2e`](../tests/water_e2e.py#L86) |
| <a id="water-a-bank-raised-and-a-boulder-placed-in-plain"></a>A bank raised and a boulder placed in plain Blender stay exactly as they were when a dam is added and raised through the server | linux-cpu: holds | [`water_e2e`](../tests/water_e2e.py#L106) |
| <a id="water-in-rendered-pictures-stripes-on-the-bed-under-water"></a>In rendered pictures, stripes on the bed under water sit where Snell's law puts them, within 6 mm, against a dry control | linux-cpu: 0.00175 (limit: at most 0.006) | [`water_looks`](../tests/water_looks.py#L141) |
| <a id="water-rendered-water-mirrors-more-at-a-low-angle-as"></a>Rendered water mirrors more at a low angle, as Fresnel's equations say, within 0.012 | linux-cpu: 0.00166 (limit: at most 0.012) | [`water_looks`](../tests/water_looks.py#L156) |
| <a id="water-a-brook-and-the-pond-it-runs-through-meet"></a>A brook and the pond it runs through meet at the same height, within 0.2 mm, at both mouths | linux-cpu: 0 (limit: under 0.0002) | [`water_looks`](../tests/water_looks.py#L195) |
| <a id="water-a-lake-that-runs-off-the-ground-ends-straight"></a>A lake that runs off the ground ends straight at its edge, and the land comes up through its shore everywhere else | linux-cpu: 0.117 (limit: over -0.02) | [`water_looks`](../tests/water_looks.py#L227) |
| <a id="water-a-world-made-before-keeps-its-water-exactly-until"></a>A world made before keeps its water exactly, until somebody asks for the newer look | linux-cpu: holds | [`water_looks`](../tests/water_looks.py#L235) |
| <a id="water-a-waterfall-clears-the-rock-behind-it-at-every"></a>A waterfall clears the rock behind it at every point | linux-cpu: 0.115 (limit: over 0) | [`water_looks`](../tests/water_looks.py#L274) |
| <a id="water-a-waterfall-too-high-for-its-river-changes-nothing"></a>A waterfall too high for its river changes nothing and is asked about, and the height it offers instead works | linux-cpu: holds | [`water_looks`](../tests/water_looks.py#L315) |
| <a id="water-a-waterfall-reshaped-by-hand-keeps-its-shape-until"></a>A waterfall reshaped by hand keeps its shape until the artist is asked | linux-cpu: holds | [`water_looks`](../tests/water_looks.py#L338) |
| <a id="water-rings-start-where-a-watched-object-goes-through-the"></a>Rings start where a watched object goes through the water, within 45 cm of its path | linux-cpu: 0.263 (limit: under 0.45) | [`water_looks`](../tests/water_looks.py#L409) |
| <a id="water-rings-leave-an-artist-s-own-modifiers-on-the"></a>Rings leave an artist's own modifiers on the water alone, and stay off once the artist removed them | linux-cpu: holds | [`water_looks`](../tests/water_looks.py#L417) |
| <a id="water-a-waterfall-added-through-the-server-leaves-a-bank"></a>A waterfall added through the server leaves a bank raised and a boulder placed in plain Blender exactly as they were | linux-cpu: holds | [`water_e2e`](../tests/water_e2e.py#L123) |

<a id="routes"></a>

## Roads and trails

| Claim | Measured | Test |
|---|---|---|
| <a id="routes-a-road-asked-to-climb-no-more-than-12"></a>A road asked to climb no more than 12% climbs no more than 12.5% anywhere, walked over the meshes, on hills that are over 20% straight ahead | linux-cpu: 0.115 (limit: under 0.125) | [`routes`](../tests/routes.py#L142) |
| <a id="routes-its-bends-are-as-wide-as-asked-within-7"></a>Its bends are as wide as asked, within 7% | linux-cpu: 13.8 (limit: over 8.37) | [`routes`](../tests/routes.py#L146) |
| <a id="routes-where-there-is-no-way-the-plan-names-a"></a>Where there is no way, the plan names a steepness that has one, and the road made with it is no steeper than that | linux-cpu: 0.227 (limit: under 0.252) | [`routes`](../tests/routes.py#L161) |
| <a id="routes-a-trail-that-meets-a-river-builds-a-bridge"></a>A trail that meets a river builds a bridge with at least 29 cm of air over the water | linux-cpu: 1.16 (limit: over 0.29) | [`routes`](../tests/routes.py#L193) |
| <a id="routes-the-walk-over-such-a-bridge-has-no-gap"></a>The walk over such a bridge has no gap and no step over 13 cm | linux-cpu: 0.0606 (limit: under 0.13) | [`routes`](../tests/routes.py#L183) |
| <a id="routes-a-route-keeps-its-distance-from-houses-and-from"></a>A route keeps its distance from houses and from what the artist put there | linux-cpu: 0.386 (limit: over 0) | [`routes`](../tests/routes.py#L264) |
| <a id="routes-nothing-hangs-into-the-headroom-over-a-trail-through"></a>Nothing hangs into the headroom over a trail through trees | linux-cpu: holds | [`routes`](../tests/routes.py#L279) |
| <a id="routes-two-routes-that-join-meet-within-2-cm-of"></a>Two routes that join meet within 2 cm of height | linux-cpu: 0.00031 (limit: under 0.02) | [`routes`](../tests/routes.py#L312) |
| <a id="routes-the-ground-comes-up-through-no-road-also-where"></a>The ground comes up through no road, also where the faces of the ground are wider than the road | linux-cpu: 0.111 (limit: over 0) | [`routes`](../tests/routes.py#L385) |
| <a id="routes-a-change-elsewhere-leaves-every-point-of-a-route"></a>A change elsewhere leaves every point of a route where it was | linux-cpu: holds | [`routes`](../tests/routes.py#L584) |
| <a id="routes-the-same-request-gives-the-same-roads-bridges-and"></a>The same request gives the same roads, bridges and ground, vertex for vertex | linux-cpu: holds | [`routes`](../tests/routes.py#L644) |
| <a id="routes-a-road-goes-round-a-boulder-that-an-artist"></a>A road goes round a boulder that an artist put on it in plain Blender | linux-cpu: 4.3 (limit: over 3.2) | [`routes_e2e`](../tests/routes_e2e.py#L108) |
| <a id="routes-boulder-and-the-bridge-rail-lifted-by-hand-stay"></a>Boulder and the bridge rail lifted by hand stay exactly where the artist left them while the road moves | linux-cpu: holds | [`routes_e2e`](../tests/routes_e2e.py#L110) |
| <a id="routes-when-the-object-a-road-ends-at-is-deleted"></a>When the object a road ends at is deleted, renamed or taken off the land, every other change to the world still works and the road stays exactly where it is, with a note | linux-cpu: holds | [`routes`](../tests/routes.py#L505) |
| <a id="routes-a-call-that-itself-sends-a-road-to-something"></a>A call that itself sends a road to something that is not there is refused and changes nothing | linux-cpu: holds | [`routes`](../tests/routes.py#L528) |
| <a id="routes-a-road-passes-within-5-cm-of-the-places"></a>A road passes within 5 cm of the places it is told to pass, also round a corner | linux-cpu: 0.000075 (limit: under 0.05) | [`routes`](../tests/routes.py#L169) |
| <a id="routes-a-road-goes-round-a-copy-of-a-building"></a>A road goes round a copy of a building part that the artist put down | linux-cpu: holds | [`routes`](../tests/routes.py#L293) |
| <a id="routes-a-world-from-a-newer-version-of-the-add"></a>A world from a newer version of the add-on is left alone instead of losing what this version does not know | linux-cpu: holds | [`routes`](../tests/routes.py#L616) |
| <a id="routes-where-two-roads-meet-the-corners-between-them-are"></a>Where two roads meet, the corners between them are paved and round | linux-cpu: holds | [`routes`](../tests/routes.py#L427) |
| <a id="routes-no-kerb-and-no-step-runs-across-the-mouth"></a>No kerb and no step runs across the mouth of a road: less than 25 mm between points 5 cm apart | linux-cpu: 0.00598 (limit: under 0.025) | [`routes`](../tests/routes.py#L437) |
| <a id="routes-two-roads-that-lie-on-each-other-are-no"></a>Two roads that lie on each other are no error, and it is said that nothing of the second shows | linux-cpu: holds | [`routes`](../tests/routes.py#L400) |

<a id="caves"></a>

## Caves and tunnels

| Claim | Measured | Test |
|---|---|---|
| <a id="caves-no-gap-with-the-hole-cut-and-the-rock"></a>No gap: with the hole cut and the rock in place, every edge of ground and rock has a face on both sides, in six directions and on three grid sizes | linux-cpu: 0 | [`caves`](../tests/caves.py#L217) |
| <a id="caves-a-cave-asked-to-be-3-2-m-high"></a>A cave asked to be 3.2 m high is at least that from floor to roof all along, measured on the meshes | linux-cpu: 3.46 (limit: at least 3.18) | [`caves`](../tests/caves.py#L165) |
| <a id="caves-it-is-at-least-as-wide-as-asked-rough"></a>It is at least as wide as asked, rough walls and all | linux-cpu: 5.66 (limit: at least 4.98) | [`caves`](../tests/caves.py#L174) |
| <a id="caves-one-walks-in-from-the-meadow-without-a-step"></a>One walks in from the meadow without a step of more than 12 cm | linux-cpu: 0.00474 (limit: under 0.12) | [`caves`](../tests/caves.py#L160) |
| <a id="caves-sculpting-at-the-mouth-stays-to-a-tenth-of"></a>Sculpting at the mouth stays, to a tenth of a millimetre | linux-cpu: 0 (limit: under 0.0001) | [`caves`](../tests/caves.py#L272) |
| <a id="caves-taking-a-cave-out-gives-the-ground-back-byte"></a>Taking a cave out gives the ground back byte for byte | linux-cpu: holds | [`caves`](../tests/caves.py#L254) |
| <a id="caves-on-a-ground-of-a-million-points-a-tunnel"></a>On a ground of a million points a tunnel takes under 20 seconds | linux-cpu: 2.62 (limit: under 20) | [`caves`](../tests/caves.py#L616) |
| <a id="caves-bushes-keep-out-of-the-mouth"></a>Bushes keep out of the mouth | linux-cpu: 4.97 (limit: over 2.5) | [`caves`](../tests/caves.py#L518) |
| <a id="caves-the-same-holds-in-the-saved-file-read-in"></a>The same holds in the saved file, read in plain Blender without the add-on | linux-cpu: 0; 45 (limit: over 10) | [`caves_e2e`](../tests/caves_e2e.py#L86) |
| <a id="caves-earth-heaped-at-a-mouth-and-a-ledge-pulled"></a>Earth heaped at a mouth and a ledge pulled out inside, both by hand in plain Blender, are still there after the assistant's next change | linux-cpu: 0 (limit: under 0.01) | [`caves_e2e`](../tests/caves_e2e.py#L107) |
| <a id="caves-a-sharp-turn-is-made-wide-enough-that-no"></a>A sharp turn is made wide enough that no part of the floor folds over, and the plan says how far that is from the place asked for | linux-cpu: holds | [`caves`](../tests/caves.py#L245) |
| <a id="caves-where-a-cave-has-no-room-to-turn-the"></a>Where a cave has no room to turn, the plan asks and nothing is dug | linux-cpu: holds | [`caves`](../tests/caves.py#L252) |
| <a id="caves-a-road-or-path-runs-up-to-a-mouth"></a>A road or path runs up to a mouth without digging away the hill above it: where the rock over the cave is thinnest it stays as thick as it was | linux-cpu: holds | [`caves`](../tests/caves.py#L538) |
| <a id="caves-a-tunnel-whose-two-mouths-lie-too-far-apart"></a>A tunnel whose two mouths lie too far apart in height to be walked is asked about | linux-cpu: holds | [`caves`](../tests/caves.py#L475) |
| <a id="caves-a-gravel-road-that-ends-before-a-cave-gets"></a>A gravel road that ends before a cave gets lost in the earth: at its very end nothing of it stands out, and there is no straight edge | linux-cpu: 0 | [`caves`](../tests/caves.py#L560) |
| <a id="caves-people-and-cars-stand-on-the-earth-where-the"></a>People and cars stand on the earth where the gravel fades, within 3.5 and 4.5 cm | linux-cpu: -0.0413 (limit: over -0.045) | [`caves`](../tests/caves.py#L603) |

<a id="answers"></a>

## Answering the assistant inside Blender

| Claim | Measured | Test |
|---|---|---|
| <a id="answers-the-artist-can-say-yes-to-a-proposed-change"></a>The artist can say yes to a proposed change inside Blender, and it is made once: the assistant's own copy of the same step then does nothing | linux-cpu: holds | [`answers`](../tests/answers.py#L96) |
| <a id="answers-one-part-of-a-proposal-can-be-left-out"></a>One part of a proposal can be left out before saying yes, and the rest is made | linux-cpu: holds | [`answers`](../tests/answers.py#L138) |
| <a id="answers-saying-no-changes-nothing"></a>Saying no changes nothing | linux-cpu: holds | [`answers`](../tests/answers.py#L89) |
| <a id="answers-a-proposal-the-scene-has-moved-away-from-is"></a>A proposal the scene has moved away from is not made by the button: it is worked out again and shown | linux-cpu: holds | [`answers_e2e`](../tests/answers_e2e.py#L142) |
| <a id="answers-with-two-blenders-open-on-worlds-of-the-same"></a>With two Blenders open on worlds of the same name, a yes in one leaves the other as it was, with its hand work, windows and selection | linux-cpu: holds | [`answers_e2e`](../tests/answers_e2e.py#L120) |
| <a id="answers-saying-yes-keeps-hand-work-that-was-never-saved"></a>Saying yes keeps hand work that was never saved, the selection, hidden objects, the frame and the mode | linux-cpu: holds | [`answers_e2e`](../tests/answers_e2e.py#L118) |
| <a id="answers-and-it-leaves-the-windows-and-editors-of-the"></a>And it leaves the windows and editors of the artist as they are | linux-cpu: holds | [`answers_e2e`](../tests/answers_e2e.py#L119) |
| <a id="answers-the-last-change-can-be-taken-back-with-a"></a>The last change can be taken back with a button, and what was made by hand since stays | linux-cpu: holds | [`answers_e2e`](../tests/answers_e2e.py#L128) |
| <a id="answers-the-button-never-takes-back-another-change-than-the"></a>The button never takes back another change than the one it names | linux-cpu: holds | [`answers`](../tests/answers.py#L290) |
| <a id="answers-a-plan-made-before-the-file-was-changed-is"></a>A plan made before the file was changed is refused after connecting again | linux-cpu: holds | [`answers_e2e`](../tests/answers_e2e.py#L159) |
| <a id="answers-what-the-assistant-itself-had-left-out-of-a"></a>What the assistant itself had left out of a proposal stays out when the artist leaves out another part | linux-cpu: holds | [`answers`](../tests/answers.py#L157) |
| <a id="answers-taking-a-copy-out-of-a-world-leaves-the"></a>Taking a copy out of a world leaves the first object in it | linux-cpu: holds | [`answers`](../tests/answers.py#L330) |
| <a id="answers-take-it-back-on-a-material-never-reaches-into"></a>Take it back on a material never reaches into another material | linux-cpu: holds | [`answers`](../tests/answers.py#L403) |

<a id="layout"></a>

## Placing and checking a scene

| Claim | Measured | Test |
|---|---|---|
| <a id="layout-an-object-given-another-parent-both-turned-and-stretched"></a>An object given another parent, both turned and stretched, stays where it was to a hundredth of a millimetre | linux-cpu: 0.00000048 (limit: under 0.00001) | [`layout`](../tests/layout.py#L148) |
| <a id="layout-an-animated-object-plays-the-same-over-24-frames"></a>An animated object plays the same over 24 frames after it gets another parent | linux-cpu: 0.00000048 (limit: under 0.00001) | [`layout`](../tests/layout.py#L173) |
| <a id="layout-showing-only-one-thing-in-one-view-layer-leaves"></a>Showing only one thing in one view layer leaves the other view layer as it was | linux-cpu: holds | [`layout`](../tests/layout.py#L227) |
| <a id="layout-a-hidden-object-two-collection-instances-deep-is-found"></a>A hidden object two collection instances deep is found, with the path to it | linux-cpu: holds | [`layout`](../tests/layout.py#L245) |
| <a id="layout-objects-that-share-a-mesh-are-told-from-a"></a>Objects that share a mesh are told from a separate copy of the same mesh | linux-cpu: holds | [`layout`](../tests/layout.py#L261) |
| <a id="layout-a-stone-5-cm-above-the-ground-is-named"></a>A stone 5 cm above the ground is named, with the distance, and one that rests is not | linux-cpu: holds | [`layout`](../tests/layout.py#L279) |
| <a id="layout-two-beams-that-cut-into-each-other-are-found"></a>Two beams that cut into each other are found, and one that lies on top is not | linux-cpu: holds | [`layout`](../tests/layout.py#L298) |
| <a id="layout-a-joint-that-is-meant-can-be-allowed"></a>A joint that is meant can be allowed | linux-cpu: holds | [`layout`](../tests/layout.py#L301) |
| <a id="layout-a-crate-on-a-stair-is-named-as-what"></a>A crate on a stair is named as what blocks the way | linux-cpu: holds | [`layout`](../tests/layout.py#L383) |
| <a id="layout-asking-about-one-object-of-forty-gives-the-same"></a>Asking about one object of forty gives the same faults as asking about all | linux-cpu: holds | [`layout`](../tests/layout.py#L355) |
| <a id="layout-a-building-set-on-a-slope-of-20-degrees"></a>A building set on a slope of 20 degrees stays upright | linux-cpu: 0 (limit: under 0.000001) | [`layout`](../tests/layout.py#L443) |
| <a id="layout-a-bridge-out-of-the-frame-a-hidden-gate"></a>A bridge out of the frame, a hidden gate and falls behind a wall are told apart | linux-cpu: holds | [`layout`](../tests/layout.py#L583) |
| <a id="layout-a-veil-that-lets-70-percent-through-leaves-70"></a>A veil that lets 70 percent through leaves 70 percent of the falls visible | linux-cpu: 0.002 (limit: at most 0.02) | [`layout`](../tests/layout.py#L614) |
| <a id="layout-the-camera-check-catches-a-prop-that-floats-5"></a>The camera check catches a prop that floats 5 cm though the picture shows it clearly | linux-cpu: holds | [`layout`](../tests/layout.py#L597) |
| <a id="layout-a-tree-put-in-front-of-a-kept-shot"></a>A tree put in front of a kept shot is named as what now hides the bridge | linux-cpu: "100% of it was visible, now 47%, behind New tree" | [`layout`](../tests/layout.py#L672) |
| <a id="layout-inside-out-faces-a-missing-picture-and-missing-uvs"></a>Inside-out faces, a missing picture and missing UVs are each named, and nothing else | linux-cpu: holds | [`layout`](../tests/layout.py#L768) |
| <a id="layout-planks-that-overlap-in-one-mesh-are-not-called"></a>Planks that overlap in one mesh are not called inside out | linux-cpu: holds | [`layout`](../tests/layout.py#L786) |
| <a id="layout-a-tail-that-does-not-come-round-at-the"></a>A tail that does not come round at the end of a loop is named by its bone | linux-cpu: holds | [`layout`](../tests/layout.py#L821) |
| <a id="layout-three-landmarks-lost-in-three-ways-are-told-apart"></a>Three landmarks lost in three ways are told apart through the server, against a layout kept earlier | linux-cpu: holds | [`layout_e2e`](../tests/layout_e2e.py#L94) |
| <a id="layout-in-an-open-blender-window-the-review-photographs-the"></a>In an open Blender window the review photographs the real viewport and leaves the artist's view as it was | linux-cpu: 1 (limit: over 0); 0.1 (limit: over 0.01) | [`layout_e2e`](../tests/layout_e2e.py#L131) |

<a id="space"></a>

## Planets and beyond

| Claim | Measured | Test |
|---|---|---|
| <a id="space-a-prop-moved-by-1-mm-moves-by-1"></a>A prop moved by 1 mm moves by 1 mm in the saved file, 0 m, 8,192 m, 1,000 km, 1 au and 4 light years from the middle, in a turned place and stretched unevenly itself | linux-cpu: 0.0000004 (limit: under 0.000001); 0 (limit: under 0.000001) | [`space_e2e`](../tests/space_e2e.py#L113) |
| <a id="space-a-flight-from-orbit-ends-within-2-micrometers-of"></a>A flight from orbit ends within 2 micrometers of where it was told to | linux-cpu: 0 (limit: under 0.000002) | [`space_e2e`](../tests/space_e2e.py#L151) |
| <a id="space-moving-the-origin-760-m-changes-less-than-0"></a>Moving the origin 760 m changes less than 0.2 percent of the pixels, from orbit to a ship at arm's length | linux-cpu: 0.000054 (limit: under 0.002) | [`space_e2e`](../tests/space_e2e.py#L161) |
| <a id="space-the-same-picture-made-1-000-km-from-blender"></a>The same picture made 1,000 km from Blender's origin is visibly broken | linux-cpu: 0.029 (limit: over 0.02) | [`space_e2e`](../tests/space_e2e.py#L167) |
| <a id="space-an-origin-that-changes-in-the-middle-of-a"></a>An origin that changes in the middle of a shot with motion blur does not show in the frames around it | linux-cpu: 0.00022 (limit: under 0.002) | [`space_e2e`](../tests/space_e2e.py#L189) |
| <a id="space-moving-the-origin-forty-times-and-back-leaves-every"></a>Moving the origin forty times and back leaves every matrix in the file exactly as it was | linux-cpu: holds | [`space_e2e`](../tests/space_e2e.py#L246) |
| <a id="space-distances-between-the-artist-s-objects-hold-when-the"></a>Distances between the artist's objects hold when the origin moves, after a hand edit, an animation and a constraint made in plain Blender | linux-cpu: 0.00000021 (limit: under 0.00001) | [`space_e2e`](../tests/space_e2e.py#L228) |
| <a id="space-a-ship-moved-by-hand-in-blender-keeps-that"></a>A ship moved by hand in Blender keeps that move in its true position | linux-cpu: 0 (limit: under 0.000001) | [`space_e2e`](../tests/space_e2e.py#L232) |
| <a id="space-glb-and-usd-files-read-back-with-the-parts"></a>GLB and USD files read back with the parts at the right distance | linux-cpu: holds | [`space_e2e`](../tests/space_e2e.py#L279) |
| <a id="space-undo-takes-back-a-move-of-1-mm-true"></a>Undo takes back a move of 1 mm, true position included | linux-cpu: holds | [`space_e2e`](../tests/space_e2e.py#L239) |
| <a id="space-the-ground-of-an-earth-sized-planet-is-true"></a>The ground of an Earth-sized planet is true to a hundredth of a millimeter within 1 km of where people stand | linux-cpu: 0.0000000064 (limit: under 0.00001) | [`space_blender`](../tests/space_blender.py#L72) |
| <a id="space-a-write-based-on-an-old-reading-of-the"></a>A write based on an old reading of the scene changes nothing | linux-cpu: holds | [`space_blender`](../tests/space_blender.py#L110) |
| <a id="space-without-the-toolset-a-move-of-1-mm-at"></a>Without the toolset, a move of 1 mm at 1,000 km is refused instead of reported as done | linux-cpu: holds | [`space_blender`](../tests/space_blender.py#L175) |
| <a id="space-without-the-toolset-a-move-of-1-mm-at-2"></a>Without the toolset, a move of 1 mm at 8,192 m is reported with the distance really stored | linux-cpu: holds | [`space_blender`](../tests/space_blender.py#L179) |

<a id="effects"></a>

## Clothes, marks, sound and scopes

| Claim | Measured | Test |
|---|---|---|
| <a id="effects-clothes-cut-to-a-walking-body-cover-it-in"></a>Clothes cut to a walking body cover it in at least 99% of looks from all round, even with the hidden skin switched back on | linux-cpu: 1 (limit: over 0.99) | [`effects_blender`](../tests/effects_blender.py#L106) |
| <a id="effects-with-the-arms-down-a-shirt-stays-within-3"></a>With the arms down, a shirt stays within 3 cm of the skin everywhere, shoulders included | linux-cpu: 0.023 (limit: under 0.03) | [`effects_blender`](../tests/effects_blender.py#L147) |
| <a id="effects-a-hem-ends-where-asked-within-2-cm-all"></a>A hem ends where asked, within 2 cm all round | linux-cpu: 0.0134 (limit: under 0.02) | [`effects_blender`](../tests/effects_blender.py#L119) |
| <a id="effects-a-cape-lies-on-the-back-of-a-dressed"></a>A cape lies on the back of a dressed body: under 2% of its points fall through | linux-cpu: 0.00505 (limit: under 0.02) | [`effects_blender`](../tests/effects_blender.py#L132) |
| <a id="effects-a-character-stored-lying-down-in-centimeters-gets-the"></a>A character stored lying down in centimeters gets the same clothes, within 2 mm | linux-cpu: 0.00032 (limit: under 0.002) | [`effects_blender`](../tests/effects_blender.py#L177) |
| <a id="effects-a-swinging-skirt-keeps-its-length-within-6"></a>A swinging skirt keeps its length within 6% | linux-cpu: 0.0167 (limit: under 0.06) | [`effects_blender`](../tests/effects_blender.py#L196) |
| <a id="effects-a-rolling-ball-leaves-a-groove-of-its-own"></a>A rolling ball leaves a groove of its own shape, within 4 mm on average | linux-cpu: 0.00071 (limit: under 0.004) | [`effects_blender`](../tests/effects_blender.py#L228) |
| <a id="effects-tracks-appear-when-they-are-touched-and-any-frame"></a>Tracks appear when they are touched, and any frame can be opened alone | linux-cpu: holds | [`effects_blender`](../tests/effects_blender.py#L244) |
| <a id="effects-beats-in-a-recording-are-found-within-0-03"></a>Beats in a recording are found within 0.03 seconds | linux-cpu: 0.01 (limit: under 0.03) | [`effects_blender`](../tests/effects_blender.py#L295) |
| <a id="effects-an-object-keyed-to-the-high-notes-ignores-the"></a>An object keyed to the high notes ignores the drum | linux-cpu: 1 (limit: under 1.1) | [`effects_blender`](../tests/effects_blender.py#L317) |
| <a id="effects-the-vectorscope-puts-the-six-bar-colors-within-1"></a>The vectorscope puts the six bar colors within 1 degree of their broadcast angles | linux-cpu: 0 (limit: under 1) | [`effects_blender`](../tests/effects_blender.py#L356) |
| <a id="effects-smoke-and-fire-files-from-other-programs-show-up"></a>Smoke and fire files from other programs show up where the file puts them, within 12 cm | linux-cpu: 0.0123 (limit: under 0.12) | [`effects_blender`](../tests/effects_blender.py#L399) |
| <a id="effects-the-compositor-joins-several-render-layers-by-depth-and"></a>The compositor joins several render layers by depth and matches one render of the whole scene | linux-cpu: 0.00055 (limit: under 0.01) | [`effects_blender`](../tests/effects_blender.py#L441) |
| <a id="effects-45-scenes-one-for-each-kind-of-work-in"></a>45 scenes, one for each kind of work in the video "Everything Blender can do in one video", are built and measured through the server | linux-cpu: 45 | [`video_features`](../tests/video_features.py#L960) |

<a id="footage"></a>

## Footage tracking and cut-outs

| Claim | Measured | Test |
|---|---|---|
| <a id="footage-a-moving-object-s-place-and-turning-are-found"></a>A moving object's place and turning are found from footage, within 2% of its distance and 1.5 degrees on the test shot | linux-cpu: 0.12 (limit: under 0.3); 0.763 (limit: under 2) | [`footage`](../tests/footage.py#L220) |
| <a id="footage-an-object-is-followed-while-the-camera-moves-too"></a>An object is followed while the camera moves too | linux-cpu: 0.118 (limit: under 0.5); 0.685 (limit: under 2) | [`footage`](../tests/footage.py#L265) |
| <a id="footage-the-object-solver-finds-boxes-flat-signs-and-bumps"></a>The object solver finds boxes, flat signs and bumps, with noise and wrong points among the tracks | linux-cpu: 1.5 (limit: under 2); 0.271 (limit: under 0.5) | [`rigid_check`](../tests/rigid_check.py#L73) |
| <a id="footage-points-on-another-moving-thing-are-thrown-out-not"></a>Points on another moving thing are thrown out, not averaged in | linux-cpu: 0.0351 (limit: under 2) | [`rigid_check`](../tests/rigid_check.py#L81) |
| <a id="footage-a-cut-out-keeps-its-soft-edges-through-the"></a>A cut-out keeps its soft edges through the compositor | linux-cpu: 0.00005 (limit: under 0.001) | [`footage`](../tests/footage.py#L163) |
| <a id="footage-a-cut-out-becomes-a-mask-with-keyed-outlines"></a>A cut-out becomes a mask with keyed outlines that fit the subject | linux-cpu: 0.972 (limit: over 0.97) | [`footage`](../tests/footage.py#L168) |
| <a id="footage-cg-can-be-placed-behind-a-filmed-subject"></a>CG can be placed behind a filmed subject | linux-cpu: 22,062 (limit: over 5,000); 1 (limit: at most 2) | [`footage`](../tests/footage.py#L200) |
| <a id="footage-mattes-changed-after-the-model-wrote-them-are-refused"></a>Mattes changed after the model wrote them are refused | linux-cpu: holds | [`footage`](../tests/footage.py#L133) |
| <a id="footage-a-frame-where-the-subject-was-lost-is-named"></a>A frame where the subject was lost is named | linux-cpu: 1 | [`footage`](../tests/footage.py#L141) |
| <a id="footage-mask-shapes-land-where-the-frame-says-on-wide"></a>Mask shapes land where the frame says, on wide pictures too, and follow a track through a rendered animation | linux-cpu: holds | [`footage`](../tests/footage.py#L184) |
| <a id="footage-clicked-once-sam-2-1-on-this-machine-overlaps"></a>Clicked once, SAM 2.1 on this machine overlaps the true shape by at least 90% on the worst frame of three test shots | linux-cpu: 98% (limit: at least 90) | [`cutouts`](../bench/cutouts.py#L122) |
| <a id="footage-when-an-object-was-hidden-the-answer-says-which"></a>When an object was hidden, the answer says which frames it could not follow | linux-cpu: holds | [`footage`](../tests/footage.py#L285) |
| <a id="footage-matrices-are-set-the-way-describe-shows-them"></a>Matrices are set the way describe shows them | linux-cpu: 0.000015 (limit: under 0.001) | [`footage`](../tests/footage.py#L254) |
| <a id="footage-a-click-on-what-to-leave-out-keeps-what"></a>A click on what to leave out keeps what was already right on that frame | linux-cpu: holds | [`footage`](../tests/footage.py#L153) |
| <a id="footage-one-click-repairs-a-cut-out-that-took-a"></a>One click repairs a cut-out that took a shadow along | linux-cpu: 98.2% (limit: at least 90) | [`cutouts`](../bench/cutouts.py#L124) |
| <a id="footage-on-three-of-four-real-handheld-shots-the-camera"></a>On three of four real handheld shots the camera solve misses by less than 1 pixel. The fourth, a bare floor with a shiny cabinet, fails | linux-cpu: 0.951 px (limit: under 1) | [`real_footage`](../tests/real_footage.py#L136) |
| <a id="footage-on-those-three-shots-the-solved-camera-path-stays"></a>On those three shots the solved camera path stays within 5 cm of motion capture | linux-cpu: 45.7 mm (limit: under 50) | [`real_footage`](../tests/real_footage.py#L137) |
| <a id="footage-when-the-solve-misses-by-more-than-a-pixel"></a>When the solve misses by more than a pixel, the answer warns | linux-cpu: 42.8 (limit: over 1) | [`real_footage`](../tests/real_footage.py#L139) |

<a id="surface"></a>

## Materials and textures

| Claim | Measured | Test |
|---|---|---|
| <a id="surface-surface-bake-reproduces-known-colour-roughness-metallic-normal-and"></a>surface_bake reproduces known colour, roughness, metallic, normal and glow values to about one 8-bit step | linux-cpu: holds | [`surface`](../tests/surface.py#L148) |
| <a id="surface-a-mask-amount-runs-from-nothing-0-to-everything"></a>a mask amount runs from nothing (0) to everything (1) for noise, edges, cavity, up and low | linux-cpu: holds | [`surface`](../tests/surface.py#L162) |
| <a id="surface-snow-and-dust-land-only-on-faces-that-look"></a>snow and dust land only on faces that look up | linux-cpu: holds | [`surface`](../tests/surface.py#L168) |
| <a id="surface-edge-wear-stays-at-the-outside-edges"></a>edge wear stays at the outside edges | linux-cpu: holds | [`surface`](../tests/surface.py#L173) |
| <a id="surface-dirt-collects-in-inside-corners-and-not-at-outside"></a>dirt collects in inside corners and not at outside edges | linux-cpu: holds | [`surface`](../tests/surface.py#L189) |
| <a id="surface-grow-spreads-a-layer-over-time"></a>grow spreads a layer over time | linux-cpu: 0 (limit: under 0.0996); 0.0996 (limit: under 0.354) | [`surface`](../tests/surface.py#L201) |
| <a id="surface-evolve-changes-a-pattern-a-little-per-frame-and"></a>evolve changes a pattern a little per frame and a lot over a second | linux-cpu: 35.5 (limit: over 24.1); 18.1 (limit: under 25) | [`surface`](../tests/surface.py#L210) |
| <a id="surface-micro-adds-fine-relief-below-the-pattern-s-own"></a>micro adds fine relief below the pattern's own size | linux-cpu: 0.317 (limit: over 0.276) | [`surface`](../tests/surface.py#L221) |
| <a id="surface-a-baked-material-looks-like-the-procedural-one-it"></a>a baked material looks like the procedural one it came from | linux-cpu: 48.9 (limit: over 28) | [`surface`](../tests/surface.py#L234) |
| <a id="surface-an-exported-glb-carries-base-colour-metallic-roughness-normal"></a>an exported GLB carries base colour, metallic-roughness, normal, occlusion and emission textures | linux-cpu: holds | [`surface`](../tests/surface.py#L240) |
| <a id="surface-a-detailed-mesh-s-material-bakes-onto-a-simpler"></a>a detailed mesh's material bakes onto a simpler mesh | linux-cpu: 1 (limit: over 0.95) | [`surface`](../tests/surface.py#L249) |
| <a id="surface-surface-bake-refuses-overlapping-uvs"></a>surface_bake refuses overlapping UVs | linux-cpu: holds | [`surface`](../tests/surface.py#L261) |
| <a id="surface-the-render-settings-are-put-back-after-every-bake"></a>the render settings are put back after every bake and view | linux-cpu: holds | [`surface`](../tests/surface.py#L269) |
| <a id="surface-surface-tile-removes-the-seam-of-a-picture-that"></a>surface_tile removes the seam of a picture that does not tile | linux-cpu: 13.5 (limit: over 1.5) | [`surface`](../tests/surface.py#L282) |
| <a id="surface-pictures-from-six-sides-reproduce-the-object-from-cameras"></a>pictures from six sides reproduce the object from cameras that were never used | linux-cpu: 43.1 (limit: over 26) | [`surface`](../tests/surface.py#L315) |
| <a id="surface-a-sheet-and-single-pictures-give-the-same-coverage"></a>a sheet and single pictures give the same coverage | linux-cpu: 0 (limit: under 0.002) | [`surface`](../tests/surface.py#L319) |
| <a id="surface-surface-check-fails-when-a-picture-is-on-the"></a>surface_check fails when a picture is on the wrong side | linux-cpu: holds | [`surface`](../tests/surface.py#L325) |
| <a id="surface-views-with-different-exposure-are-matched"></a>views with different exposure are matched | linux-cpu: 0.0018 (limit: under 0.012) | [`surface`](../tests/surface.py#L332) |
| <a id="surface-a-surface-hidden-behind-another-in-a-picture-is"></a>a surface hidden behind another in a picture is not painted by it | linux-cpu: holds | [`surface`](../tests/surface.py#L374) |
| <a id="surface-fill-keeps-paint-that-is-already-there"></a>fill keeps paint that is already there | linux-cpu: 0 (limit: under 0.004) | [`surface`](../tests/surface.py#L391) |
| <a id="surface-surface-project-refuses-a-mesh-that-changed-since-the"></a>surface_project refuses a mesh that changed since the pictures were made | linux-cpu: holds | [`surface`](../tests/surface.py#L345) |
| <a id="surface-colour-matching-holds-back-when-views-show-different-designs"></a>colour matching holds back when views show different designs instead of different exposure | linux-cpu: 0.055 (limit: under 0.361) | [`surface_math`](../tests/surface_math.py#L77) |
| <a id="surface-fine-detail-does-not-ghost-when-views-are-slightly"></a>fine detail does not ghost when views are slightly misaligned | linux-cpu: 0.2 (limit: over 0.189) | [`surface_math`](../tests/surface_math.py#L98) |
| <a id="surface-localpaint-only-talks-to-this-machine-unless-told-otherwise"></a>localpaint only talks to this machine unless told otherwise | linux-cpu: 2; 5 | [`localpaint_check`](../tests/localpaint_check.py#L173) |
| <a id="surface-localpaint-sends-the-pack-s-own-control-picture-and"></a>localpaint sends the pack's own control picture and returns the surface_project call | linux-cpu: holds | [`localpaint_check`](../tests/localpaint_check.py#L141) |

<a id="brushes"></a>

## Brushes

| Claim | Measured | Test |
|---|---|---|
| <a id="brushes-blender-s-own-brushes-run-along-a-path-with"></a>Blender's own brushes run along a path with nothing on screen | linux-cpu: holds | [`workspaces`](../tests/workspaces/04_sculpting.py#L150) |
| <a id="brushes-50-brushes-are-compared-with-strokes-recorded-from-a"></a>50 brushes are compared with strokes recorded from a mouse in Blender's window | linux-cpu: 50 brushes (limit: at least 48) | [`brushes`](../tests/brushes.py#L167) |
| <a id="brushes-40-of-the-50-change-the-surface-by-within"></a>40 of the 50 change the surface by within 10% of what the mouse did | linux-cpu: 40 of 50 brushes | [`brushes`](../tests/brushes.py#L169) |
| <a id="brushes-draw-clay-strips-crease-sharp-and-pose-strokes-done"></a>Draw, Clay Strips, Crease Sharp and Pose strokes, done ten times, land within 0.5 mm on a 2 m ball | linux-cpu: 0.283 mm (limit: under 0.5) | [`brushes`](../tests/brushes.py#L80) |
| <a id="brushes-brushes-that-vary-from-run-to-run-say-so"></a>Brushes that vary from run to run say so in the reply | linux-cpu: holds | [`brushes`](../tests/brushes.py#L85) |
| <a id="brushes-a-refused-stroke-changes-nothing-even-when-earlier-strokes"></a>A refused stroke changes nothing, even when earlier strokes in the call were fine | linux-cpu: holds | [`brushes`](../tests/brushes.py#L116) |
| <a id="brushes-masked-parts-of-a-sculpt-stay-put"></a>Masked parts of a sculpt stay put | linux-cpu: 0 (limit: under 0.000071) | [`workspaces`](../tests/workspaces/04_sculpting.py#L208) |
| <a id="brushes-box-lasso-and-polygon-act-on-exactly-what-they"></a>Box, lasso and polygon act on exactly what they cover | linux-cpu: holds | [`workspaces`](../tests/workspaces/04_sculpting.py#L277) |
| <a id="brushes-one-stroke-paints-across-several-udim-tiles"></a>One stroke paints across several UDIM tiles | linux-cpu: 447 (limit: over 100) | [`workspaces`](../tests/workspaces/05_texture_paint.py#L163) |
| <a id="brushes-paint-survives-a-restore-point"></a>Paint survives a restore point | linux-cpu: holds | [`brushes`](../tests/brushes.py#L159) |
| <a id="brushes-combing-hair-keeps-its-roots-in-place"></a>Combing hair keeps its roots in place | linux-cpu: 0 (limit: under 0.001) | [`workspaces`](../tests/workspaces/16_physics_hair.py#L117) |
| <a id="brushes-trim-lines-cuts-a-drawn-line-at-the-crossing"></a>Trim lines cuts a drawn line at the crossing | linux-cpu: 0.4 (limit: under 0.46) | [`workspaces`](../tests/workspaces/12_grease_pencil.py#L258) |
| <a id="brushes-a-weight-gradient-is-even-from-one-end-to"></a>A weight gradient is even from one end to the other | linux-cpu: holds | [`workspaces`](../tests/workspaces/07_animation.py#L271) |

<a id="style"></a>

## Styles

| Claim | Measured | Test |
|---|---|---|
| <a id="style-applying-a-recipe-twice-gives-the-same-picture-as"></a>applying a recipe twice gives the same picture as applying it once | linux-cpu: holds | [`style`](../tests/style.py#L118) |
| <a id="style-clearing-a-style-gives-the-plain-picture-back-pixel"></a>clearing a style gives the plain picture back, pixel for pixel | linux-cpu: holds | [`style`](../tests/style.py#L131) |
| <a id="style-clearing-a-style-restores-every-readable-blender-setting-for"></a>clearing a style restores every readable Blender setting, for all nine looks, on a scene with its own compositor, hidden lights and shared materials | linux-cpu: holds | [`style_state`](../tests/style_state.py#L130) |
| <a id="style-one-style-put-straight-over-another-equals-that-style"></a>one style put straight over another equals that style on a clean scene | linux-cpu: holds | [`style_state`](../tests/style_state.py#L138) |
| <a id="style-a-restored-revision-gives-the-old-picture-back-pixel"></a>a restored revision gives the old picture back, pixel for pixel | linux-cpu: holds | [`style`](../tests/style.py#L126) |
| <a id="style-a-refused-edit-leaves-the-recipe-unchanged"></a>a refused edit leaves the recipe unchanged | linux-cpu: holds | [`style`](../tests/style.py#L112) |
| <a id="style-a-small-and-a-large-render-of-a-cartoon"></a>a small and a large render of a cartoon recipe measure at least 80% alike | linux-cpu: 92.3 (limit: at least 80) | [`style`](../tests/style.py#L140) |
| <a id="style-a-small-and-a-large-render-measure-at-least"></a>a small and a large render measure at least 75% alike for each of the nine looks | linux-cpu: 87.4 (limit: at least 75) | [`style_calibrate`](../tests/style_calibrate.py#L61) |
| <a id="style-given-a-picture-of-one-scene-the-ruler-finds"></a>given a picture of one scene, the ruler finds the same look among pictures of other scenes at least 3 times in 4 (chance is 1 in 9) | linux-cpu: 24 (limit: at least 20.2) | [`style_calibrate`](../tests/style_calibrate.py#L60) |
| <a id="style-style-match-recognises-a-cartoon-reference-of-another-scene"></a>style_match recognises a cartoon reference of another scene and moves at least 20 points closer within 30 renders | linux-cpu: 58 (limit: at least 56.1); 30 | [`style`](../tests/style.py#L190) |
| <a id="style-the-same-match-in-a-different-blender-process-takes"></a>the same match in a different Blender process takes the same steps, down to the pixel hash | linux-cpu: holds | [`style`](../tests/style.py#L202) |
| <a id="style-style-replay-renders-logged-steps-again-with-no-pixel"></a>style_replay renders logged steps again with no pixel different | linux-cpu: 3; 0 | [`style`](../tests/style.py#L206) |
| <a id="style-style-replay-says-when-the-scene-has-changed-since"></a>style_replay says when the scene has changed since the run | linux-cpu: 0 | [`style`](../tests/style.py#L209) |
| <a id="style-adjust-limits-a-match-to-the-chosen-groups"></a>adjust limits a match to the chosen groups | linux-cpu: holds | [`style`](../tests/style.py#L216) |
| <a id="style-motion-hold-1-2-and-3-are-read-back"></a>motion.hold 1, 2 and 3 are read back from rendered frames as 1, 2 and 3 | linux-cpu: 1; 24 | [`style`](../tests/style.py#L233) |
| <a id="style-the-backdrop-is-read-behind-the-subject-not-from"></a>the backdrop is read behind the subject, not from the ground along the bottom edge | linux-cpu: holds | [`style_math`](../tests/style_math.py#L72) |
| <a id="style-the-search-takes-the-same-steps-each-time"></a>the search takes the same steps each time | linux-cpu: holds | [`style_math`](../tests/style_math.py#L121) |
| <a id="style-style-brief-writes-the-same-prompt-each-time"></a>style_brief writes the same prompt each time | linux-cpu: holds | [`style`](../tests/style.py#L158) |

<a id="worlds"></a>

## Landscapes and cities

| Claim | Measured | Test |
|---|---|---|
| <a id="worlds-the-same-seed-and-arguments-give-exactly-the-same"></a>The same seed and arguments give exactly the same terrain, for every preset | linux-cpu: holds | [`worlds`](../tests/worlds.py#L106) |
| <a id="worlds-eroded-land-drains-water-has-a-way-down-from"></a>Eroded land drains: water has a way down from every point of the terrain | linux-cpu: 0 (limit: under 0.00012) | [`worlds`](../tests/worlds.py#L133) |
| <a id="worlds-eroded-valleys-follow-flint-s-law-as-real-rivers"></a>Eroded valleys follow Flint's law, as real rivers do: slope falls with drainage area to a power between -0.35 and -0.65 | linux-cpu: -0.622 (limit: over -0.65); -0.622 (limit: under -0.35) | [`worlds`](../tests/worlds.py#L142) |
| <a id="worlds-rain-erosion-accounts-for-all-the-soil-it-moves"></a>Rain erosion accounts for all the soil it moves | linux-cpu: 0 (limit: under 0.000000001) | [`worlds`](../tests/worlds.py#L152) |
| <a id="worlds-rockslides-keep-the-soil-and-leave-under-0-5"></a>Rockslides keep the soil and leave under 0.5 percent of the ground more than 3 percent steeper than talus_deg | linux-cpu: 0.00307 (limit: under 0.005) | [`worlds`](../tests/worlds.py#L161) |
| <a id="worlds-a-river-s-water-surface-never-runs-uphill"></a>A river's water surface never runs uphill | linux-cpu: -0.00017 (limit: at most 0) | [`worlds`](../tests/worlds.py#L189) |
| <a id="worlds-a-saved-heightmap-comes-back-within-one-step-of"></a>A saved heightmap comes back within one step of 16 bits | linux-cpu: 0.00169 (limit: under 0.00369) | [`worlds`](../tests/worlds.py#L218) |
| <a id="worlds-terrain-tiles-meet-without-cracks-at-the-same-level"></a>Terrain tiles meet without cracks at the same level, and skirts cover the gaps between levels | linux-cpu: 5.44 (limit: under 26.6) | [`worlds`](../tests/worlds.py#L250) |
| <a id="worlds-a-road-never-climbs-faster-than-max-grade-within"></a>A road never climbs faster than max_grade (within 0.1 percentage points) | linux-cpu: 12 (limit: under 12.1) | [`worlds`](../tests/worlds.py#L292) |
| <a id="worlds-the-ground-never-pokes-through-a-road"></a>The ground never pokes through a road | linux-cpu: 0.467 (limit: over 0) | [`worlds`](../tests/worlds.py#L299) |
| <a id="worlds-route-moves-less-than-half-the-soil-of-a"></a>route moves less than half the soil of a straight road over the same mountains | linux-cpu: 1,043,880 (limit: under 4,526,960) | [`worlds`](../tests/worlds.py#L321) |
| <a id="worlds-city-buildings-never-overlap"></a>City buildings never overlap | linux-cpu: 0.04 (limit: over -0.001) | [`worlds`](../tests/worlds.py#L373) |
| <a id="worlds-every-city-street-can-be-reached-from-every-other"></a>Every city street can be reached from every other | linux-cpu: 1 | [`worlds`](../tests/worlds.py#L376) |
| <a id="worlds-scattered-instances-stand-on-the-surface-and-obey-the"></a>Scattered instances stand on the surface and obey the distance rules | linux-cpu: 0.000063 (limit: under 0.01) | [`worlds`](../tests/worlds.py#L484) |
| <a id="worlds-min-distance-holds-for-every-pair-and-packs-to"></a>min_distance holds for every pair and packs to at least 0.57 (the closest possible is about 0.70 at random) | linux-cpu: 0.608 (limit: over 0.57) | [`worlds`](../tests/worlds.py#L506) |
| <a id="worlds-count-places-exactly-the-number-asked-for"></a>count places exactly the number asked for | linux-cpu: 1,234 | [`worlds`](../tests/worlds.py#L513) |
| <a id="worlds-level-of-detail-follows-the-live-camera-and-world"></a>Level of detail follows the live camera, and world_report matches what Blender draws | linux-cpu: holds | [`worlds`](../tests/worlds.py#L606) |
| <a id="worlds-at-its-switch-distance-a-simpler-level-strays-from"></a>At its switch distance a simpler level strays from the full shape by no more than one pixel | linux-cpu: 0 | [`worlds`](../tests/worlds.py#L710) |
| <a id="worlds-camera-cull-never-drops-an-instance-whose-origin-is"></a>camera_cull never drops an instance whose origin is in view | linux-cpu: holds | [`worlds`](../tests/worlds.py#L632) |
| <a id="worlds-one-layer-holds-a-million-instances-with-under-a"></a>One layer holds a million instances with under a million stored triangles | linux-cpu: 544,500 (limit: under 1,000,000) | [`worlds`](../tests/worlds.py#L744) |
| <a id="worlds-with-a-million-trees-level-of-detail-cuts-the"></a>With a million trees, level of detail cuts the triangles to draw to under a tenth | linux-cpu: 512,942,652 (limit: under 1,607,050,000) | [`worlds`](../tests/worlds.py#L745) |
| <a id="worlds-a-refused-call-leaves-the-scene-as-it-was"></a>A refused call leaves the scene as it was | linux-cpu: holds | [`worlds`](../tests/worlds.py#L92) |
| <a id="worlds-exported-trees-share-their-meshes-200-trees-2-meshes"></a>Exported trees share their meshes: 200 trees, 2 meshes | linux-cpu: 200; 2 | [`worlds_e2e`](../tests/worlds_e2e.py#L195) |
| <a id="worlds-plain-colours-of-terrain-roads-buildings-and-trees-reach"></a>Plain colours of terrain, roads, buildings and trees reach the GLB | linux-cpu: 0.151 (limit: under 0.9); 0.394 (limit: under 0.9) | [`worlds_e2e`](../tests/worlds_e2e.py#L201) |
| <a id="worlds-one-layer-can-hold-5-million-instances"></a>One layer can hold 5 million instances | linux-cpu: 5,000,000 | [`worlds`](../tests/worlds.py#L753) |
| <a id="worlds-one-city-can-hold-more-than-50-000-buildings"></a>One city can hold more than 50,000 buildings | linux-cpu: 54,300 (limit: over 50,000) | [`worlds`](../tests/worlds.py#L756) |
| <a id="worlds-the-report-counts-the-same-copies-as-a-walk"></a>The report counts the same copies as a walk over every one Blender draws, nested ones included | linux-cpu: 1,000 | [`scale_blender`](../tests/scale_blender.py#L119) |
| <a id="worlds-a-ring-of-1-000-copies-made-with-geometry"></a>A ring of 1,000 copies made with geometry nodes is counted as 1,000, not as none | linux-cpu: 1,000 | [`scale_blender`](../tests/scale_blender.py#L134) |
| <a id="worlds-copies-that-can-t-be-counted-are-reported-as"></a>Copies that can't be counted are reported as not known, never as zero | linux-cpu: holds | [`scale_blender`](../tests/scale_blender.py#L205) |
| <a id="worlds-a-million-copies-are-counted-within-ten-seconds"></a>A million copies are counted within ten seconds | linux-cpu: 0.569 (limit: under 10) | [`scale_blender`](../tests/scale_blender.py#L249) |
| <a id="worlds-a-scatter-that-is-asked-for-more-than-its"></a>A scatter that is asked for more than its own limit is refused and leaves the scene as it was | linux-cpu: holds | [`scale_blender`](../tests/scale_blender.py#L269) |
| <a id="worlds-a-check-of-230-objects-says-that-30-were"></a>A check of 230 objects says that 30 were not measured and names the first ten | linux-cpu: 30 | [`scale_blender`](../tests/scale_blender.py#L318) |
| <a id="worlds-raising-the-lowest-height-of-a-scatter-keeps-every"></a>Raising the lowest height of a scatter keeps every stone that still fits, with its place, size and turn | linux-cpu: 352 | [`worlds`](../tests/worlds.py#L543) |
| <a id="worlds-a-scatter-asked-for-more-stones-keeps-all-it"></a>A scatter asked for more stones keeps all it had | linux-cpu: 441 | [`worlds`](../tests/worlds.py#L547) |

<a id="micro"></a>

## Microscopic worlds

| Claim | Measured | Test |
|---|---|---|
| <a id="micro-the-scale-bar-and-the-field-of-view-are"></a>The scale bar and the field of view are right to 0.1 percent, from 2 nm to 7.3 mm | linux-cpu: 0.0000027 (limit: at most 0.001) | [`micro`](../tests/micro.py#L161) |
| <a id="micro-focus-depth-um-is-the-depth-that-stays-sharp"></a>focus_depth_um is the depth that stays sharp, by the thin-lens formula on the camera's settings | linux-cpu: 0.000000055 (limit: at most 0.01) | [`micro`](../tests/micro.py#L173) |
| <a id="micro-switching-the-look-changes-no-shape-and-no-stored"></a>Switching the look changes no shape and no stored colour | linux-cpu: holds | [`micro`](../tests/micro.py#L199) |
| <a id="micro-the-electron-microscope-look-renders-without-colour"></a>The electron-microscope look renders without colour | linux-cpu: 0 (limit: under 0.02) | [`micro`](../tests/micro.py#L203) |
| <a id="micro-in-brightfield-layers-darken-each-other-by-multiplying-as"></a>In brightfield, layers darken each other by multiplying, as on a slide | linux-cpu: 0.00173 (limit: at most 0.03) | [`micro`](../tests/micro.py#L219) |
| <a id="micro-a-red-blood-cell-has-the-published-volume-94"></a>A red blood cell has the published volume (94 µm3) | linux-cpu: 0.126 µm³ away (limit: at most 2) | [`micro`](../tests/micro.py#L231) |
| <a id="micro-a-red-blood-cell-has-the-published-surface-area"></a>A red blood cell has the published surface area (135 µm2) | linux-cpu: 1.1 (limit: at most 3) | [`micro`](../tests/micro.py#L233) |
| <a id="micro-the-organelles-of-animal-and-plant-cells-never-cut"></a>The organelles of animal and plant cells never cut each other (three seeds of each) | linux-cpu: holds | [`micro`](../tests/micro.py#L248) |
| <a id="micro-tissue-cells-fill-the-asked-shape-sharp-cells-without"></a>Tissue cells fill the asked shape: sharp cells without a gap add up to its volume within 3 percent | linux-cpu: 0.00227 (limit: at most 0.03) | [`micro`](../tests/micro.py#L290) |
| <a id="micro-neighbouring-tissue-cells-never-touch-they-keep-their-gap"></a>Neighbouring tissue cells never touch: they keep their gap | linux-cpu: 0.4 (limit: over 0.35) | [`micro`](../tests/micro.py#L303) |
| <a id="micro-every-tissue-cell-holds-one-nucleus"></a>Every tissue cell holds one nucleus | linux-cpu: 40 | [`micro`](../tests/micro.py#L317) |
| <a id="micro-tissue-goes-up-to-3-000-cells"></a>Tissue goes up to 3,000 cells | linux-cpu: holds | [`micro`](../tests/micro.py#L321) |
| <a id="micro-a-dividing-embryo-keeps-its-volume-within-2-percent"></a>A dividing embryo keeps its volume within 2 percent, checked every fourth frame over four generations | linux-cpu: 0.00691 (limit: at most 0.02) | [`micro`](../tests/micro.py#L345) |
| <a id="micro-the-number-of-cells-doubles-with-each-generation"></a>The number of cells doubles with each generation | linux-cpu: 2 | [`micro`](../tests/micro.py#L346) |
| <a id="micro-no-wall-shows-inside-a-clear-cell-before-it"></a>No wall shows inside a clear cell before it has split | linux-cpu: holds | [`micro`](../tests/micro.py#L391) |
| <a id="micro-daughter-cells-do-not-overlap-when-division-ends"></a>Daughter cells do not overlap when division ends | linux-cpu: 3 (limit: over 2.97) | [`micro`](../tests/micro.py#L366) |
| <a id="micro-a-virus-shell-follows-caspar-and-klug-12-five"></a>A virus shell follows Caspar and Klug: 12 five-fold and 10(T-1) six-fold groups, for seven shells up to T=28 | linux-cpu: holds | [`micro`](../tests/micro.py#L422) |
| <a id="micro-a-virus-shell-keeps-the-rotations-of-an-icosahedron"></a>A virus shell keeps the rotations of an icosahedron | linux-cpu: 0.00000028 (limit: under 0.00126) | [`micro`](../tests/micro.py#L434) |
| <a id="micro-dna-rises-0-34-nm-per-base-pair"></a>DNA rises 0.34 nm per base pair | linux-cpu: 0.0000000012 (limit: at most 0.001) | [`micro`](../tests/micro.py#L464) |
| <a id="micro-dna-turns-once-per-10-5-base-pairs"></a>DNA turns once per 10.5 base pairs | linux-cpu: 0 (limit: at most 0.01) | [`micro`](../tests/micro.py#L466) |
| <a id="micro-dna-is-right-handed"></a>DNA is right-handed | linux-cpu: 808 (limit: over 0) | [`micro`](../tests/micro.py#L467) |
| <a id="micro-the-bases-of-a-dna-strand-spell-the-given"></a>The bases of a DNA strand spell the given sequence, and each meets its partner | linux-cpu: holds | [`micro`](../tests/micro.py#L486) |
| <a id="micro-eight-minerals-have-their-textbook-angles-between-faces-within"></a>Eight minerals have their textbook angles between faces, within 0.15 degrees | linux-cpu: holds | [`micro`](../tests/micro.py#L517) |
| <a id="micro-all-14-minerals-are-closed-convex-solids"></a>All 14 minerals are closed, convex solids | linux-cpu: 0.000000069 (limit: under 0.0001) | [`micro`](../tests/micro.py#L531) |
| <a id="micro-crystals-on-a-mesh-sit-on-its-surface"></a>Crystals on a mesh sit on its surface | linux-cpu: 0.0119 (limit: under 0.05) | [`micro`](../tests/micro.py#L553) |
| <a id="micro-eleven-atomic-structures-have-their-published-nearest-neighbour-distance"></a>Eleven atomic structures have their published nearest-neighbour distance, within 0.012 Å | linux-cpu: 0.00291 (limit: at most 0.012) | [`micro`](../tests/micro.py#L572) |
| <a id="micro-eleven-atomic-structures-have-the-right-number-of-neighbours"></a>Eleven atomic structures have the right number of neighbours per atom | linux-cpu: 6 | [`micro`](../tests/micro.py#L573) |
| <a id="micro-all-six-arms-of-a-snowflake-are-equal-in"></a>All six arms of a snowflake are equal, in every preset | linux-cpu: 0 | [`micro`](../tests/micro.py#L599) |
| <a id="micro-a-snowflake-is-one-closed-piece"></a>A snowflake is one closed piece | linux-cpu: 0 | [`micro`](../tests/micro.py#L592) |
| <a id="micro-woven-threads-cross-without-touching-in-every-pattern"></a>Woven threads cross without touching, in every pattern | linux-cpu: holds | [`micro`](../tests/micro.py#L625) |
| <a id="micro-knitted-rows-loop-over-and-under-each-other"></a>Knitted rows loop over and under each other | linux-cpu: "+--++--++--++--+" | [`micro`](../tests/micro.py#L660) |
| <a id="micro-vessels-follow-murray-s-law-at-each-fork-the"></a>Vessels follow Murray's law at each fork: the cubes of the widths add up within 2 percent | linux-cpu: 0.000002 (limit: at most 0.02) | [`micro`](../tests/micro.py#L725) |
| <a id="micro-every-branch-of-a-branching-tree-is-joined-to"></a>Every branch of a branching tree is joined to the rest | linux-cpu: 7 | [`micro`](../tests/micro.py#L740) |
| <a id="micro-pattern-diffusion-makes-and-loses-nothing-on-any-of"></a>Pattern diffusion makes and loses nothing, on any of the tested meshes | linux-cpu: 0.0000077 (limit: at most 0.0001) | [`micro`](../tests/micro.py#L779) |
| <a id="micro-every-pattern-preset-stays-alive-and-fills-between-5"></a>Every pattern preset stays alive and fills between 5 and 95 percent | linux-cpu: 0.29 (limit: over 0.05); 0.862 (limit: under 0.95) | [`micro`](../tests/micro.py#L790) |
| <a id="micro-a-pattern-grows-on-a-mesh-you-already-have"></a>A pattern grows on a mesh you already have, by the asked height | linux-cpu: 0.0000023 (limit: at most 0.01) | [`micro`](../tests/micro.py#L804) |
| <a id="micro-an-animated-pattern-ends-like-the-still-one"></a>An animated pattern ends like the still one | linux-cpu: 0 (limit: under 0.02) | [`micro`](../tests/micro.py#L830) |
| <a id="micro-growth-only-adds-and-ends-as-exactly-the-full"></a>Growth only adds, and ends as exactly the full object | linux-cpu: holds | [`micro`](../tests/micro.py#L856) |
| <a id="micro-no-part-flies-outside-the-finished-shape-while-it"></a>No part flies outside the finished shape while it grows | linux-cpu: holds | [`micro`](../tests/micro.py#L852) |
| <a id="micro-brownian-motion-follows-einstein-s-law-mean-squared-distance"></a>Brownian motion follows Einstein's law: mean squared distance is 6 D t, within 10 percent | linux-cpu: 0.0222 (limit: at most 0.1) | [`micro`](../tests/micro.py#L904) |
| <a id="micro-flow-is-fastest-in-the-middle-by-poiseuille-s"></a>Flow is fastest in the middle by Poiseuille's law | linux-cpu: holds | [`micro`](../tests/micro.py#L927) |
| <a id="micro-copies-in-a-swarm-never-overlap-on-a-keyed"></a>Copies in a swarm never overlap on a keyed frame | linux-cpu: 4 (limit: at least 3.98) | [`micro`](../tests/micro.py#L913) |
| <a id="micro-a-zoom-magnifies-by-the-same-factor-on-every"></a>A zoom magnifies by the same factor on every frame | linux-cpu: holds | [`micro`](../tests/micro.py#L956) |
| <a id="micro-the-target-stays-in-the-middle-of-the-picture"></a>The target stays in the middle of the picture during a zoom | linux-cpu: 0.0000003 (limit: under 0.002); 0.00000072 (limit: under 0.002) | [`micro`](../tests/micro.py#L949) |
| <a id="micro-a-refused-request-leaves-the-scene-as-it-was"></a>A refused request leaves the scene as it was, for 52 bad requests | linux-cpu: holds | [`micro`](../tests/micro.py#L143) |
| <a id="micro-the-same-seed-gives-the-same-cell"></a>The same seed gives the same cell | linux-cpu: holds | [`micro`](../tests/micro.py#L279) |
| <a id="micro-glb-exports-carry-the-colours-of-micro-objects"></a>GLB exports carry the colours of micro objects | linux-cpu: 0.503 (limit: over 0.241) | [`micro_e2e`](../tests/micro_e2e.py#L120) |
| <a id="micro-a-dividing-embryo-exports-to-glb-with-its-shape"></a>A dividing embryo exports to GLB with its shape changes and motion | linux-cpu: holds | [`micro_e2e`](../tests/micro_e2e.py#L148) |
| <a id="micro-in-a-glb-the-parent-cells-leave-as-their"></a>In a GLB the parent cells leave as their daughters appear, so the embryo plays right in an engine | linux-cpu: 0.00000048 (limit: under 0.001) | [`micro_e2e`](../tests/micro_e2e.py#L170) |
| <a id="micro-a-cell-made-without-its-nucleus-keeps-every-other"></a>A cell made without its nucleus keeps every other part | linux-cpu: holds | [`micro`](../tests/micro.py#L271) |

<a id="interchange"></a>

## Studio file exchange

| Claim | Measured | Test |
|---|---|---|
| <a id="interchange-usd-exports-y-up-in-meters-or-z-up"></a>USD exports, Y up in meters or Z up in centimeters, land within 0.1 mm of the Blender scene, bent character included, when read with the OpenUSD library. | linux-cpu: 0.00141 mm (limit: under 0.1) | [`interchange`](../tests/interchange.py#L118) |
| <a id="interchange-usd-exports-pass-openusd-s-own-validators"></a>USD exports pass OpenUSD's own validators. | linux-cpu: holds | [`interchange`](../tests/interchange.py#L113) |
| <a id="interchange-a-usd-export-never-replaces-a-different-texture-by"></a>A USD export never replaces a different texture by surprise. | linux-cpu: holds | [`interchange`](../tests/interchange.py#L145) |
| <a id="interchange-a-usd-file-that-links-outside-the-workspace-is"></a>A USD file that links outside the workspace is refused before it is opened. | linux-cpu: holds | [`interchange`](../tests/interchange.py#L189) |
| <a id="interchange-exchange-check-catches-an-object-that-changed-by-1"></a>exchange_check catches an object that changed by 1% after the export. | linux-cpu: holds | [`interchange`](../tests/interchange.py#L160) |
| <a id="interchange-usd-compose-turns-and-scales-a-centimeter-y-up"></a>usd_compose turns and scales a centimeter, Y-up asset to sit right in a meter, Z-up shot. | linux-cpu: 0 (limit: under 0.0001); 0 (limit: under 0.0001) | [`interchange`](../tests/interchange.py#L235) |
| <a id="interchange-alembic-exports-hold-the-bent-pose-of-the-last"></a>Alembic exports hold the bent pose of the last frame, found by a reader that is not Blender's. | linux-cpu: 0.000001 (limit: under 0.0001) | [`interchange`](../tests/interchange.py#L270) |
| <a id="interchange-text-which-blender-s-alembic-writer-drops-is-reported"></a>Text, which Blender's Alembic writer drops, is reported instead of silently lost. | linux-cpu: holds | [`interchange`](../tests/interchange.py#L328) |
| <a id="interchange-front-layer-over-back-layer-gives-the-picture-rendered"></a>Front layer over back layer gives the picture rendered in one go. | linux-cpu: 0.000089 (limit: under 0.01); 0.105 (limit: over 0.02) | [`interchange`](../tests/interchange.py#L374) |
| <a id="interchange-light-groups-add-up-to-the-picture"></a>Light groups add up to the picture. | linux-cpu: 0.000044 (limit: under 0.001); 0.0938 (limit: over 0.01) | [`interchange`](../tests/interchange.py#L376) |
| <a id="interchange-exr-files-are-converted-to-the-color-space-they"></a>EXR files are converted to the color space they name. | linux-cpu: 0.00000019 (limit: under 0.002) | [`interchange`](../tests/interchange.py#L527) |
| <a id="interchange-aces-conversions-match-matrices-worked-out-from-the-published"></a>ACES conversions match matrices worked out from the published primaries. | linux-cpu: 0.00047 (limit: under 0.002) | [`interchange`](../tests/interchange.py#L435) |
| <a id="interchange-a-view-baked-by-image-convert-is-the-picture"></a>A view baked by image_convert is the picture Blender writes, for AgX, ACES 2.0 and Filmic. | linux-cpu: 0.000031 (limit: under 0.001) | [`interchange`](../tests/interchange.py#L442) |
| <a id="interchange-a-65-point-lut-of-an-agx-look-is"></a>A 65-point LUT of an AgX look is on average within 0.3 of an 8-bit step of what Blender writes. | linux-cpu: 0.139 (limit: under 0.3); 1.75 (limit: under 2.5) | [`interchange`](../tests/interchange.py#L469) |
| <a id="interchange-a-client-s-lut-becomes-a-view-that-a"></a>A client's LUT becomes a view that a fresh Blender applies correctly from the color folder. | linux-cpu: 0.0000077 (limit: under 0.002) | [`interchange`](../tests/interchange.py#L498) |
| <a id="interchange-a-color-folder-still-works-after-it-is-moved"></a>A color folder still works after it is moved. | linux-cpu: holds | [`interchange`](../tests/interchange.py#L502) |
| <a id="interchange-a-studio-s-color-config-that-reads-files-outside"></a>A studio's color config that reads files outside the workspace is refused. | linux-cpu: holds | [`interchange`](../tests/interchange.py#L546) |
| <a id="interchange-a-delivery-opens-on-its-own-after-it-is"></a>A delivery opens on its own after it is copied elsewhere. | linux-cpu: 2 | [`interchange`](../tests/interchange.py#L574) |
| <a id="interchange-delivery-check-finds-changed-missing-and-extra-files"></a>delivery_check finds changed, missing and extra files. | linux-cpu: holds | [`interchange`](../tests/interchange.py#L584) |

<a id="editorial"></a>

## Editing programs

| Claim | Measured | Test |
|---|---|---|
| <a id="editorial-an-edit-written-to-opentimelineio-and-read-back-shows"></a>An edit written to OpenTimelineIO and read back shows the same picture on every frame, titles, dissolves, fades and scaling included | linux-cpu: holds | [`editorial`](../tests/editorial.py#L308) |
| <a id="editorial-the-numbers-burned-into-the-footage-agree-with-the"></a>The numbers burned into the footage agree with the media frames in the OTIO file, read by a separate reader | linux-cpu: holds | [`editorial`](../tests/editorial.py#L291) |
| <a id="editorial-the-official-opentimelineio-library-reads-the-same-cut-from"></a>The official OpenTimelineIO library reads the same cut from our OTIO file | linux-cpu: holds | [`editorial`](../tests/editorial.py#L304) |
| <a id="editorial-the-official-cmx-3600-reader-reads-the-same-cut"></a>The official CMX 3600 reader reads the same cut from our EDL | linux-cpu: holds | [`editorial`](../tests/editorial.py#L397) |
| <a id="editorial-timecode-stored-inside-the-media-is-used"></a>Timecode stored inside the media is used | linux-cpu: holds | [`editorial`](../tests/editorial.py#L298) |
| <a id="editorial-at-whole-speeds-reverse-and-freezes-blender-shows-the"></a>At whole speeds, reverse and freezes Blender shows the exact frame the file asks for, and at fractional speeds that frame or its neighbor | linux-cpu: holds | [`editorial`](../tests/editorial.py#L363) |
| <a id="editorial-several-picture-tracks-become-several-edl-files-and-come"></a>Several picture tracks become several EDL files and come back together | linux-cpu: holds | [`editorial`](../tests/editorial.py#L404) |
| <a id="editorial-drop-frame-timecode-at-29-97-skips-the-right"></a>Drop-frame timecode at 29.97 skips the right numbers | linux-cpu: holds | [`editorial`](../tests/editorial.py#L545) |
| <a id="editorial-29-97-media-in-a-24-fps-edit-keeps"></a>29.97 media in a 24 fps edit keeps its frames | linux-cpu: holds | [`editorial`](../tests/editorial.py#L566) |
| <a id="editorial-3d-scenes-in-the-edit-are-rendered-with-handles"></a>3D scenes in the edit are rendered with handles, and every frame lands where the live scene had it | linux-cpu: 0.755 (limit: under 2) | [`editorial`](../tests/editorial.py#L596) |
| <a id="editorial-a-one-frame-slip-is-found-and-where"></a>A one-frame slip is found, and where | linux-cpu: 1 | [`editorial`](../tests/editorial.py#L320) |
| <a id="editorial-media-outside-the-workspace-is-never-opened-whether-by"></a>Media outside the workspace is never opened, whether by path, link or address | linux-cpu: holds | [`editorial`](../tests/editorial.py#L613) |
| <a id="editorial-two-files-of-the-same-name-are-reported-not"></a>Two files of the same name are reported, not guessed between | linux-cpu: holds | [`editorial`](../tests/editorial.py#L624) |
| <a id="editorial-what-cannot-go-into-the-file-is-named"></a>What cannot go into the file is named | linux-cpu: holds | [`editorial`](../tests/editorial.py#L631) |
| <a id="editorial-a-missing-clip-keeps-its-place-and-goes-back"></a>A missing clip keeps its place and goes back out with its original timecode | linux-cpu: holds | [`editorial`](../tests/editorial.py#L499) |
| <a id="editorial-nested-sequences-zoom-position-and-opacity-written-the-way"></a>Nested sequences, zoom, position and opacity written the way Resolve does are read | linux-cpu: 0 (limit: under 0.000001); 0 (limit: under 0.0001) | [`editorial`](../tests/editorial.py#L526) |
| <a id="editorial-a-thousand-subtitles-at-23-976-25-29-97"></a>A thousand subtitles at 23.976, 25, 29.97 and 60 fps come back out byte for byte | linux-cpu: holds | [`editorial`](../tests/editorial.py#L689) |
| <a id="editorial-subtitles-appear-in-the-picture-on-the-right-frame"></a>Subtitles appear in the picture on the right frame and in the right place | linux-cpu: 0 (limit: under 20); 255 (limit: over 200) | [`editorial`](../tests/editorial.py#L661) |

<a id="animals"></a>

## animals

| Claim | Measured | Test |
|---|---|---|
| <a id="animals-every-point-of-every-fish-fins-and-all-stays"></a>Every point of every fish, fins and all, stays under the water and off the bed in all 96 frames | linux-cpu: 0.148 (limit: over 0) | [`animals`](../tests/animals.py#L113) |
| <a id="animals-no-two-fish-come-closer-than-2-cm-measured"></a>No two fish come closer than 2 cm, measured between their drawn meshes | linux-cpu: 0.378 (limit: over 0.02) | [`animals`](../tests/animals.py#L120) |
| <a id="animals-tails-beat-on-their-own-and-not-in-step"></a>Tails beat on their own and not in step | linux-cpu: 0.184 (limit: under 0.7) | [`animals`](../tests/animals.py#L138) |
| <a id="animals-a-bird-lands-without-sliding-wherever-its-feet-are"></a>A bird lands without sliding: wherever its feet are at the height of the rail they are within 12 mm of their place | linux-cpu: 0.00379 (limit: under 0.012) | [`animals`](../tests/animals.py#L186) |
| <a id="animals-birds-stand-on-the-rail-within-12-mm"></a>Birds stand on the rail within 12 mm | linux-cpu: 0.0018 (limit: under 0.012) | [`animals`](../tests/animals.py#L201) |
| <a id="animals-a-frame-opened-alone-is-exactly-the-frame-seen"></a>A frame opened alone is exactly the frame seen when playing in a row, also after saving and opening the file | linux-cpu: holds | [`animals`](../tests/animals.py#L242) |
| <a id="animals-one-more-fish-leaves-the-others-where-they-swim"></a>One more fish leaves the others where they swim | linux-cpu: holds | [`animals`](../tests/animals.py#L264) |
| <a id="animals-where-not-all-find-room-there-are-fewer-and"></a>Where not all find room there are fewer, and the plan says how many | linux-cpu: holds | [`animals`](../tests/animals.py#L441) |
| <a id="animals-fish-with-no-water-are-refused-before-anything-is"></a>Fish with no water are refused before anything is made | linux-cpu: 1 | [`animals`](../tests/animals.py#L434) |
| <a id="animals-a-fish-s-way-bent-by-hand-in-plain"></a>A fish's way bent by hand in plain Blender and a beak made longer are still there after the assistant's next change, and no animal moves | linux-cpu: 0 (limit: under 0.001) | [`animals_e2e`](../tests/animals_e2e.py#L101) |
| <a id="animals-a-change-that-would-undo-a-way-bent-by"></a>A change that would undo a way bent by hand asks first | linux-cpu: holds | [`animals_e2e`](../tests/animals_e2e.py#L97) |
| <a id="animals-fish-that-were-given-a-place-ask-before-they"></a>Fish that were given a place ask before they move to other water when theirs is taken away; those without one move with a note | linux-cpu: holds | [`animals`](../tests/animals.py#L284) |

<a id="dragon"></a>

## dragon

| Claim | Measured | Test |
|---|---|---|
| <a id="dragon-a-flying-dragon-catches-a-leaping-fish-with-its"></a>A flying dragon catches a leaping fish with its mouth less than 25 cm from it | linux-cpu: 2.6 (limit: under 25) | [`dragon`](../tests/dragon.py#L80) |
| <a id="dragon-the-same-dragon-score-gives-the-same-flight-twice"></a>The same dragon score gives the same flight twice | linux-cpu: holds | [`dragon`](../tests/dragon.py#L88) |
| <a id="dragon-all-cuts-of-a-film-come-from-one-call"></a>All cuts of a film come from one call, and the same call gives the same cuts again | linux-cpu: holds | [`dragon`](../tests/dragon.py#L182) |
| <a id="dragon-plants-under-a-lake-are-counted-first-then-exactly"></a>Plants under a lake are counted first, then exactly that many are taken away | linux-cpu: 16 | [`dragon`](../tests/dragon.py#L154) |
| <a id="dragon-plants-above-the-water-stay-when-the-ones-under"></a>Plants above the water stay when the ones under it are cleared | linux-cpu: holds | [`dragon`](../tests/dragon.py#L158) |
| <a id="dragon-a-dragon-never-takes-an-artist-s-object-for"></a>A dragon never takes an artist's object for its fish: the call is refused and nothing changes | linux-cpu: holds | [`dragon`](../tests/dragon.py#L100) |
| <a id="dragon-an-artist-s-action-stays-as-it-is-even"></a>An artist's action stays as it is, even when it has the name the dragon would use | linux-cpu: holds | [`dragon`](../tests/dragon.py#L109) |

<a id="ecology"></a>

## ecology

| Claim | Measured | Test |
|---|---|---|
| <a id="ecology-a-later-year-holds-the-same-trees-in-the"></a>A later year holds the same trees in the same places, grown older | linux-cpu: 59 (limit: over 56) | [`ecology`](../tests/ecology.py#L69) |
| <a id="ecology-going-back-to-an-earlier-year-gives-exactly-the"></a>Going back to an earlier year gives exactly the wood that stood then | linux-cpu: holds | [`ecology`](../tests/ecology.py#L77) |
| <a id="ecology-a-cleared-patch-is-bare-in-that-year-and"></a>A cleared patch is bare in that year and has grown back forty years later | linux-cpu: 36 (limit: over 21.6) | [`ecology`](../tests/ecology.py#L132) |
| <a id="ecology-three-years-after-a-clearing-a-control-patch-far"></a>Three years after a clearing, a control patch far from it is the same to the last plant | linux-cpu: holds | [`ecology`](../tests/ecology.py#L140) |
| <a id="ecology-from-bare-land-never-more-plants-stand-than-the"></a>From bare land, never more plants stand than the most that was set | linux-cpu: 300 | [`ecology`](../tests/ecology.py#L147) |
| <a id="ecology-a-tree-moved-by-hand-stays-where-it-was"></a>A tree moved by hand stays where it was put and grows on with the years | linux-cpu: 0.716 (limit: over 0.628) | [`ecology`](../tests/ecology.py#L171) |
| <a id="ecology-a-tree-taken-out-by-hand-does-not-come"></a>A tree taken out by hand does not come back in a later year | linux-cpu: holds | [`ecology`](../tests/ecology.py#L201) |
| <a id="ecology-through-the-server-in-a-file-saved-by-plain"></a>Through the server, in a file saved by plain Blender: a tree moved by hand stays and grows on, a felled one stays away | linux-cpu: 0 (limit: under 0.0001); 6.34 (limit: over 1.05) | [`ecology_e2e`](../tests/ecology_e2e.py#L94) |

<a id="exact"></a>

## exact

| Claim | Measured | Test |
|---|---|---|
| <a id="exact-one-millimetre-along-a-turned-hull-that-is-scaled"></a>One millimetre along a turned hull that is scaled 1.25 lands within a thousandth of a millimetre, and no other object or point changes | linux-cpu: 0.00002 (limit: under 0.001) | [`exact_e2e`](../tests/exact_e2e.py#L110) |
| <a id="exact-looking-at-an-edit-in-numbers-and-in-close"></a>Looking at an edit, in numbers and in close-up pictures, leaves every stored number in the file as it was | linux-cpu: holds | [`exact_e2e`](../tests/exact_e2e.py#L80) |
| <a id="exact-after-an-artist-reverses-a-curve-and-renames-it"></a>After an artist reverses a curve and renames it, an old plan writes nothing and says where the point is now | linux-cpu: holds | [`exact_e2e`](../tests/exact_e2e.py#L89) |
| <a id="exact-a-plan-sent-twice-moves-the-point-once"></a>A plan sent twice moves the point once | linux-cpu: holds | [`exact_e2e`](../tests/exact_e2e.py#L98) |
| <a id="exact-an-edit-is-there-when-the-server-is-killed"></a>An edit is there when the server is killed and comes back, and only the edited object differs | linux-cpu: holds | [`exact_e2e`](../tests/exact_e2e.py#L111) |
| <a id="exact-in-a-saved-and-reopened-file-only-the-assistant"></a>In a saved and reopened file only the assistant's millimetre comes out: the artist's own drag of the same point stays | linux-cpu: 0 (limit: under 0.0000003) | [`exact_e2e`](../tests/exact_e2e.py#L137) |
| <a id="exact-the-notes-that-make-an-edit-removable-stay-out"></a>The notes that make an edit removable stay out of game files | linux-cpu: holds | [`exact_e2e`](../tests/exact_e2e.py#L143) |
| <a id="exact-a-setting-is-not-written-to-another-object-that"></a>A setting is not written to another object that took over a name since it was read | linux-cpu: holds | [`exact_e2e`](../tests/exact_e2e.py#L150) |
| <a id="exact-a-millimetre-that-can-t-be-stored-a-thousand"></a>A millimetre that can't be stored a thousand kilometres from the origin is refused, with the size of the steps | linux-cpu: holds | [`exact_e2e`](../tests/exact_e2e.py#L156) |
| <a id="exact-a-point-found-in-the-picture-is-the-point"></a>A point found in the picture is the point that was projected there | linux-cpu: holds | [`exact_e2e`](../tests/exact_e2e.py#L59) |
| <a id="exact-when-a-description-fits-two-points-the-tool-asks"></a>When a description fits two points, the tool asks instead of choosing | linux-cpu: 2 | [`exact_e2e`](../tests/exact_e2e.py#L65) |
| <a id="exact-taking-an-edit-out-gives-back-every-stored-bit"></a>Taking an edit out gives back every stored bit of the curve, for automatic, free, aligned and vector handles | linux-cpu: holds | [`exact`](../tests/exact.py#L385) |
| <a id="exact-an-object-that-shares-its-shape-can-be-given"></a>An object that shares its shape can be given its own copy for an edit, and shares again when the edit is taken out | linux-cpu: holds | [`exact`](../tests/exact.py#L987) |
| <a id="exact-of-two-cables-that-end-in-the-same-place"></a>Of two cables that end in the same place, the other one is not touched | linux-cpu: holds | [`exact`](../tests/exact.py#L794) |
| <a id="exact-an-address-read-before-the-artist-worked-on-the"></a>An address read before the artist worked on the file is still held to what it named, after the file was opened again and the server was started again | linux-cpu: holds | [`exact_e2e`](../tests/exact_e2e.py#L128) |
| <a id="exact-on-a-body-posed-by-a-rig-a-millimetre"></a>On a body posed by a rig, a millimetre is a millimetre where the point is seen | linux-cpu: holds | [`exact`](../tests/exact.py#L1116) |
| <a id="exact-a-plan-still-holds-when-the-same-file-is"></a>A plan still holds when the same file is opened again unchanged | linux-cpu: holds | [`exact`](../tests/exact.py#L614) |
| <a id="exact-one-stone-of-a-scatter-of-2-000-can"></a>One stone of a scatter of 2,000 can be moved and scaled while every other copy keeps every number | linux-cpu: holds | [`copies_e2e`](../tests/copies_e2e.py#L79) |
| <a id="exact-the-edit-of-one-stone-is-taken-out-alone"></a>The edit of one stone is taken out alone after a rename, hand work and a reopened file, and the scatter is what it was | linux-cpu: holds | [`copies_e2e`](../tests/copies_e2e.py#L97) |
| <a id="exact-when-a-regular-grid-of-copies-is-pushed-along"></a>When a regular grid of copies is pushed along by one step, mirrored or renumbered, no edit lands on a neighbour, and each says it rests | linux-cpu: holds | [`exact`](../tests/exact.py#L1459) |
| <a id="exact-a-correction-of-the-picture-changes-only-pixels-inside"></a>A correction of the picture changes only pixels inside its circle, in every frame that was compared, while the thing it follows crosses the picture | linux-cpu: 5,083 (limit: over 300) | [`picture_e2e`](../tests/picture_e2e.py#L78) |
| <a id="exact-a-correction-of-the-picture-leaves-every-object-where"></a>A correction of the picture leaves every object where it was | linux-cpu: holds | [`picture_e2e`](../tests/picture_e2e.py#L72) |
| <a id="exact-taken-out-after-a-rename-hand-work-and-a"></a>Taken out after a rename, hand work and a reopened file, a correction of the picture leaves the same pixels as a file that never had it | linux-cpu: holds | [`picture_e2e`](../tests/picture_e2e.py#L105) |
| <a id="exact-hiding-one-copy-of-a-scatter-leaves-the-random"></a>Hiding one copy of a scatter leaves the random number of every other copy as it was | linux-cpu: holds | [`exact`](../tests/exact.py#L1614) |
| <a id="exact-a-copy-on-ground-that-is-animated-is-refused"></a>A copy on ground that is animated is refused, also when the ground is back in its place at the end of the shot | linux-cpu: holds | [`exact`](../tests/exact.py#L1548) |
| <a id="exact-when-two-points-could-be-meant-each-gets-a"></a>When two points could be meant, each gets a numbered close-up and there is one question | linux-cpu: 1 | [`exact_e2e`](../tests/exact_e2e.py#L67) |
| <a id="exact-when-copies-keep-numbers-of-their-own-an-edit"></a>When copies keep numbers of their own, an edit stays on its copy after others are deleted | linux-cpu: holds | [`exact`](../tests/exact.py#L1429) |
| <a id="exact-the-question-says-in-words-where-each-candidate-is"></a>The question says in words where each candidate is, and no two get the same words | linux-cpu: 6 | [`exact`](../tests/exact.py#L1980) |
| <a id="exact-the-numbers-of-six-candidates-far-from-the-camera"></a>The numbers of six candidates far from the camera do not cover each other | linux-cpu: holds | [`exact`](../tests/exact.py#L1983) |

<a id="kits"></a>

## kits

| Claim | Measured | Test |
|---|---|---|
| <a id="kits-a-world-with-hills-a-road-a-trail-a"></a>A world with hills, a road, a trail, a pond, a house, a cave, cars, people, fish, birds and an ageing wood comes out of a kit with every placed thing in the same spot, to a millimeter | linux-cpu: holds | [`kits`](../tests/kits.py#L178) |
| <a id="kits-its-ground-is-the-same-to-the-last-digit"></a>Its ground is the same to the last digit | linux-cpu: holds | [`kits`](../tests/kits.py#L179) |
| <a id="kits-a-kit-made-by-one-person-is-used-by"></a>A kit made by one person is used by another with no network at all | linux-cpu: holds | [`kits_e2e`](../tests/kits_e2e.py#L89) |
| <a id="kits-a-model-from-a-kit-keeps-its-size-in"></a>A model from a kit keeps its size in meters within 0.1 mm | linux-cpu: holds | [`kits`](../tests/kits.py#L184) |
| <a id="kits-when-a-kit-is-refused-the-scene-stays-as"></a>When a kit is refused, the scene stays as it was | linux-cpu: holds | [`kits`](../tests/kits.py#L131) |
| <a id="kits-when-a-kit-is-refused-no-file-is-added"></a>When a kit is refused, no file is added to the project | linux-cpu: holds | [`kits`](../tests/kits.py#L132) |
| <a id="kits-a-file-changed-after-the-maker-packed-it-is"></a>A file changed after the maker packed it is found | linux-cpu: holds | [`kits`](../tests/kits.py#L330) |
| <a id="kits-damage-in-a-kit-cannot-be-waved-through"></a>Damage in a kit cannot be waved through | linux-cpu: holds | [`kits`](../tests/kits.py#L547) |
| <a id="kits-a-kit-with-a-part-that-has-no-license"></a>A kit with a part that has no license stops and asks | linux-cpu: holds | [`kits`](../tests/kits.py#L524) |
| <a id="kits-a-kit-cannot-be-saved-without-a-license"></a>A kit cannot be saved without a license | linux-cpu: holds | [`kits`](../tests/kits.py#L575) |
| <a id="kits-a-model-in-the-wrong-unit-is-told-before"></a>A model in the wrong unit is told before it is used | linux-cpu: holds | [`kits`](../tests/kits.py#L532) |
| <a id="kits-a-kind-of-part-this-version-does-not-know"></a>A kind of part this version does not know is left out, told and never run | linux-cpu: holds | [`kits`](../tests/kits.py#L267) |
| <a id="kits-a-version-of-a-kit-is-never-written-over"></a>A version of a kit is never written over | linux-cpu: holds | [`kits`](../tests/kits.py#L569) |
| <a id="kits-changing-the-world-made-from-a-kit-does-not"></a>Changing the world made from a kit does not change the kit | linux-cpu: holds | [`kits`](../tests/kits.py#L198) |
| <a id="kits-what-a-kit-cannot-hold-is-listed-when-it"></a>What a kit cannot hold is listed when it is saved | linux-cpu: holds | [`kits`](../tests/kits.py#L594) |
| <a id="kits-a-hand-drawn-curved-path-keeps-its-shape-within"></a>A hand-drawn curved path keeps its shape within 15 cm with at most 64 points | linux-cpu: 0.0934 (limit: under 0.15) | [`kits`](../tests/kits.py#L648) |
| <a id="kits-drawing-one-line-again-changes-only-that-thing-in"></a>Drawing one line again changes only that thing in the world | linux-cpu: holds | [`kits`](../tests/kits.py#L654) |
| <a id="kits-a-model-from-somebody-else-cannot-change-the-values"></a>A model from somebody else cannot change the values other tools and the artist keep on the scene | linux-cpu: holds | [`kits`](../tests/kits.py#L412) |

<a id="live"></a>

## live

| Claim | Measured | Test |
|---|---|---|
| <a id="live-in-the-open-window-what-the-artist-changes-by"></a>In the open window, what the artist changes by hand is told to the assistant in words, without a picture | linux-cpu: holds | [`live_hands`](../tests/live_hands.py#L54) |
| <a id="live-nothing-is-reported-as-done-by-hand-when-nobody"></a>Nothing is reported as done by hand when nobody touched the scene | linux-cpu: holds | [`live_hands`](../tests/live_hands.py#L49) |
| <a id="live-a-step-on-something-the-artist-changed-unseen-is"></a>A step on something the artist changed unseen is refused once and their change stands | linux-cpu: holds | [`live_hands`](../tests/live_hands.py#L66) |
| <a id="live-undo-in-the-open-window-takes-back-the-assistant"></a>Undo in the open window takes back the assistant's step and keeps the artist's | linux-cpu: holds | [`live_hands`](../tests/live_hands.py#L85) |
| <a id="live-undo-is-refused-when-it-would-drop-work-done"></a>Undo is refused when it would drop work done by hand | linux-cpu: holds | [`live_hands`](../tests/live_hands.py#L90) |
| <a id="live-a-change-waits-while-the-artist-drags-something"></a>A change waits while the artist drags something | linux-cpu: holds | [`live_hands`](../tests/live_hands.py#L148) |
| <a id="live-the-open-window-stays-when-the-assistant-leaves-and"></a>The open window stays when the assistant leaves, and the next session goes on in it with the work done in between | linux-cpu: holds | [`live_hands`](../tests/live_hands.py#L186) |
| <a id="live-a-file-saved-from-the-window-that-follows-the"></a>A file saved from the window that follows the work opens with Blender's usual layout | linux-cpu: holds | [`live_hands`](../tests/live_hands.py#L174) |

<a id="maps"></a>

## maps

| Claim | Measured | Test |
|---|---|---|
| <a id="maps-the-ground-of-a-world-lies-within-3-cm"></a>The ground of a world lies within 3 cm of the heights of the elevation map it was made from | linux-cpu: 0.00016 (limit: under 0.03) | [`maps`](../tests/maps.py#L274) |
| <a id="maps-places-on-utm-and-web-mercator-maps-agree-with"></a>Places on UTM and web Mercator maps agree with PROJ within a millimeter | linux-cpu: 0.00000049 (limit: under 0.001) | [`maps`](../tests/maps.py#L105) |
| <a id="maps-three-known-points-lay-a-map-turned-by-23"></a>Three known points lay a map turned by 23 degrees within a millimeter of each | linux-cpu: 0 (limit: under 0.001) | [`maps`](../tests/maps.py#L328) |
| <a id="maps-a-known-point-that-is-off-by-more-than"></a>A known point that is off by more than the stated tolerance stops the change | linux-cpu: holds | [`maps`](../tests/maps.py#L330) |
| <a id="maps-when-a-map-does-not-say-what-its-heights"></a>When a map does not say what its heights are measured from, that is asked and nothing is made | linux-cpu: holds | [`maps`](../tests/maps.py#L292) |
| <a id="maps-places-go-from-the-world-to-the-map-and"></a>Places go from the world to the map and back within a thousandth of a millimeter | linux-cpu: holds | [`maps`](../tests/maps.py#L340) |
| <a id="maps-where-a-map-has-gaps-the-artist-is-asked"></a>Where a map has gaps the artist is asked, and the ground is marked there | linux-cpu: holds | [`maps`](../tests/maps.py#L357) |
| <a id="maps-a-world-made-from-a-map-can-be-changed"></a>A world made from a map can be changed after the map's file is gone | linux-cpu: holds | [`maps`](../tests/maps.py#L371) |
| <a id="maps-a-surveyed-road-stays-within-1-m-of-its"></a>A surveyed road stays within 1 m of its line, with only the corners rounded | linux-cpu: 0.604 (limit: under 1) | [`maps`](../tests/maps.py#L514) |
| <a id="maps-a-surveyed-stream-stays-within-60-cm-of-its"></a>A surveyed stream stays within 60 cm of its line | linux-cpu: 0.298 (limit: under 0.6) | [`maps`](../tests/maps.py#L542) |
| <a id="maps-where-a-surveyed-road-crosses-a-surveyed-stream-it"></a>Where a surveyed road crosses a surveyed stream it gets a bridge | linux-cpu: 0.00387 (limit: under 3) | [`maps`](../tests/maps.py#L532) |
| <a id="maps-a-scan-is-laid-where-it-belongs-on-the"></a>A scan is laid where it belongs on the map within 2 cm, and none of its points is changed | linux-cpu: 0.0000021 (limit: under 0.02) | [`maps`](../tests/maps.py#L722) |
| <a id="maps-no-road-plant-or-ground-gives-way-to-a"></a>No road, plant or ground gives way to a scan | linux-cpu: holds | [`maps`](../tests/maps.py#L740) |
| <a id="maps-a-scan-moved-by-hand-stays-where-the-artist"></a>A scan moved by hand stays where the artist put it until it is asked to go elsewhere | linux-cpu: holds | [`maps`](../tests/maps.py#L755) |
| <a id="maps-ground-shaped-by-hand-and-a-scan-moved-by"></a>Ground shaped by hand and a scan moved by hand stay through the assistant's next change of a surveyed road, also after the map's files are gone | linux-cpu: 5.92 (limit: over 5); 0 (limit: under 0.001) | [`maps_e2e`](../tests/maps_e2e.py#L149) |
| <a id="maps-a-scan-is-still-known-when-its-copy-has"></a>A scan is still known when its copy has taken its name, also after the file was saved and opened again: a change moves the scan and not the copy | linux-cpu: holds | [`maps`](../tests/maps.py#L838) |
| <a id="maps-undo-brings-back-the-scan-that-was-replaced-where"></a>Undo brings back the scan that was replaced, where the artist had it, also when it has another name now | linux-cpu: holds | [`maps`](../tests/maps.py#L865) |
| <a id="maps-a-scan-that-the-artist-threw-away-does-not"></a>A scan that the artist threw away does not stay in the saved file | linux-cpu: holds | [`maps`](../tests/maps.py#L894) |

<a id="people"></a>

## people

| Claim | Measured | Test |
|---|---|---|
| <a id="people-two-crossing-paths-and-a-queue-are-solved-without"></a>Two crossing paths and a queue are solved without anybody touching: over a whole round the drawn bodies of all people stay apart at 90 moments | linux-cpu: holds | [`people`](../tests/people.py#L411) |
| <a id="people-nobody-is-stuck-on-two-crossing-paths-everybody-goes"></a>Nobody is stuck: on two crossing paths everybody goes at least 5 m from where they began and is back at the end of the round | linux-cpu: 14 (limit: over 5) | [`people`](../tests/people.py#L54) |
| <a id="people-a-queue-moves-up-one-by-one-and-everybody"></a>A queue moves up one by one, and everybody in it gets their turn | linux-cpu: holds | [`people`](../tests/people.py#L94) |
| <a id="people-the-world-tells-how-close-two-people-ever-come"></a>The world tells how close two people ever come, middle to middle, who never moves and who steps in time with another | linux-cpu: holds | [`people`](../tests/people.py#L407) |
| <a id="people-people-cross-a-road-only-when-no-car-is"></a>People cross a road only when no car is near: nobody touches a car at 180 moments of a round | linux-cpu: holds | [`people`](../tests/people.py#L463) |
| <a id="people-the-foot-that-carries-moves-less-than-4-mm"></a>The foot that carries moves less than 4 mm from one frame to the next, on earth, on a road and on a bridge | linux-cpu: 0.00267 (limit: under 0.004) | [`people`](../tests/people.py#L392) |
| <a id="people-nobody-treads-on-the-edge-of-a-kerb"></a>Nobody treads on the edge of a kerb | linux-cpu: 0 (limit: under 0.01) | [`people`](../tests/people.py#L231) |
| <a id="people-knees-bend-forward-only"></a>Knees bend forward only | linux-cpu: 0.0291 (limit: over -0.02) | [`people`](../tests/people.py#L431) |
| <a id="people-a-frame-with-people-opened-alone-is-exactly-the"></a>A frame with people opened alone is exactly the frame seen when playing in a row | linux-cpu: holds | [`people`](../tests/people.py#L440) |
| <a id="people-where-not-everybody-finds-room-there-are-fewer-and"></a>Where not everybody finds room there are fewer, and the plan says how many | linux-cpu: holds | [`people`](../tests/people.py#L666) |
| <a id="people-a-change-of-the-light-after-a-path-was"></a>A change of the light after a path was moved touches nobody | linux-cpu: holds | [`people`](../tests/people.py#L500) |
| <a id="people-a-figure-reshaped-by-hand-in-plain-blender-is"></a>A figure reshaped by hand in plain Blender is kept through the assistant's next changes, and a change elsewhere moves nobody | linux-cpu: 0 (limit: under 0.001) | [`people_e2e`](../tests/people_e2e.py#L99) |

<a id="reliability"></a>

## reliability

| Claim | Measured | Test |
|---|---|---|
| <a id="reliability-animating-one-bone-leaves-every-key-you-did-not"></a>Animating one bone leaves every key you did not name as it was | linux-cpu: holds | [`faults_blender`](../tests/faults_blender.py#L402) |
| <a id="reliability-a-render-that-fails-leaves-your-render-settings-camera"></a>A render that fails leaves your render settings, camera and earlier picture as they were | linux-cpu: holds | [`faults_blender`](../tests/faults_blender.py#L494) |
| <a id="reliability-export-sizes-are-measured-in-the-exported-file-copies"></a>Export sizes are measured in the exported file, copies and negative scales included | linux-cpu: holds | [`faults_blender`](../tests/faults_blender.py#L597) |
| <a id="reliability-the-sea-moves-at-true-speed-at-any-frame"></a>The sea moves at true speed at any frame rate | linux-cpu: holds | [`faults_blender`](../tests/faults_blender.py#L697) |
| <a id="reliability-painting-one-object-leaves-the-objects-that-share-its"></a>Painting one object leaves the objects that share its mesh alone | linux-cpu: holds | [`faults_blender`](../tests/faults_blender.py#L718) |
| <a id="reliability-stopped-at-random-moments-a-session-comes-back-with"></a>Stopped at random moments, a session comes back with no finished edit lost | linux-cpu: holds | [`faults`](../tests/faults.py#L243) |
| <a id="reliability-stopped-at-random-moments-a-session-comes-back-with-2"></a>Stopped at random moments, a session comes back with no edit made twice | linux-cpu: 0 (limit: at most 1) | [`faults`](../tests/faults.py#L245) |
| <a id="reliability-stopping-inside-any-step-of-saving-loses-nothing"></a>Stopping inside any step of saving loses nothing | linux-cpu: holds | [`faults`](../tests/faults.py#L296) |
| <a id="reliability-at-most-50-edits-ever-wait-for-a-save"></a>At most 50 edits ever wait for a save | linux-cpu: 49 (limit: at most 50) | [`faults`](../tests/faults.py#L205) |
| <a id="reliability-a-restore-says-which-files-it-could-not-take"></a>A restore says which files it could not take back | linux-cpu: holds | [`faults`](../tests/faults.py#L340) |
| <a id="reliability-a-solved-camera-follows-the-true-path-within-3"></a>A solved camera follows the true path within 3 percent of the distance travelled | linux-cpu: 0.00146 (limit: under 0.03) | [`camera_solve`](../tests/camera_solve.py#L97) |
| <a id="reliability-footage-whose-camera-only-turned-zoomed-or-stood-still"></a>Footage whose camera only turned, zoomed or stood still is refused, not solved wrongly | linux-cpu: holds | [`camera_solve`](../tests/camera_solve.py#L76) |
| <a id="reliability-two-people-who-review-the-same-saved-scene-see"></a>Two people who review the same saved scene see the same pixels | linux-cpu: holds | [`blind_trials`](../tests/blind_trials.py#L48) |
| <a id="reliability-one-call-puts-an-object-at-a-height-you"></a>One call puts an object at a height you give, even inside a turned and stretched parent | linux-cpu: holds | [`faults_blender`](../tests/faults_blender.py#L271) |
| <a id="reliability-moving-an-object-by-an-amount-moves-it-that"></a>Moving an object by an amount moves it that far in the world, whatever its parent does | linux-cpu: 0.00000048 (limit: under 0.0001) | [`faults_blender`](../tests/faults_blender.py#L281) |
| <a id="reliability-when-something-else-decides-where-an-object-is-the"></a>When something else decides where an object is, the reply names it | linux-cpu: holds | [`faults_blender`](../tests/faults_blender.py#L320) |
| <a id="reliability-slowing-a-finished-motion-to-half-speed-passes-the"></a>Slowing a finished motion to half speed passes the same places | linux-cpu: 0.00000048 (limit: under 0.001) | [`keys_pictures`](../tests/keys_pictures.py#L78) |
| <a id="reliability-moving-keys-of-one-object-leaves-objects-that-share"></a>Moving keys of one object leaves objects that share its motion where they were | linux-cpu: holds | [`keys_pictures`](../tests/keys_pictures.py#L113) |
| <a id="reliability-moved-keys-never-land-on-other-keys-unless-you"></a>Moved keys never land on other keys unless you say so | linux-cpu: holds | [`keys_pictures`](../tests/keys_pictures.py#L101) |
| <a id="reliability-numbered-pictures-on-a-surface-show-the-right-picture"></a>Numbered pictures on a surface show the right picture at every frame | linux-cpu: holds | [`keys_pictures`](../tests/keys_pictures.py#L189) |
| <a id="reliability-changing-one-camera-setting-leaves-the-others-as-the"></a>Changing one camera setting leaves the others as the artist set them | linux-cpu: holds | [`faults_blender`](../tests/faults_blender.py#L61) |
| <a id="reliability-asked-for-one-setting-no-setting-tool-changes-another"></a>Asked for one setting, no setting tool changes another, except the ones listed with a reason | linux-cpu: holds | [`keeps`](../tests/keeps.py#L190) |
| <a id="reliability-changing-a-material-that-other-objects-use-changes-only"></a>Changing a material that other objects use changes only the object you name | linux-cpu: holds | [`faults_blender`](../tests/faults_blender.py#L121) |
| <a id="reliability-an-object-the-artist-locked-in-blender-is-not"></a>An object the artist locked in Blender is not moved | linux-cpu: holds | [`faults_blender`](../tests/faults_blender.py#L211) |
| <a id="reliability-a-picture-in-a-material-can-be-swapped-and"></a>A picture in a material can be swapped, and other objects keep theirs | linux-cpu: holds | [`keys_pictures`](../tests/keys_pictures.py#L244) |
| <a id="reliability-an-animated-object-is-shown-as-animated-with-the"></a>An animated object is shown as animated, with the frames of its keys | linux-cpu: holds | [`keys_pictures`](../tests/keys_pictures.py#L56) |
| <a id="reliability-an-image-sequence-stopped-half-way-continues-with-only"></a>An image sequence stopped half way continues with only the missing pictures, and equals one that was never stopped | linux-cpu: 0 (limit: at most 0.00392) | [`continues`](../tests/continues.py#L114) |
| <a id="reliability-pictures-of-an-earlier-render-stay-untouched-until-every"></a>Pictures of an earlier render stay untouched until every new one is ready | linux-cpu: holds | [`continues`](../tests/continues.py#L161) |
| <a id="reliability-layer-pictures-for-compositing-exr-that-were-stopped-continue"></a>Layer pictures for compositing (EXR) that were stopped continue with only the missing frames, and equal a render that was never stopped | linux-cpu: 0.533 (limit: over 0.2); 0 (limit: at most 0.001) | [`continues`](../tests/continues.py#L210) |
| <a id="reliability-a-set-of-files-stopped-between-any-two-of"></a>A set of files stopped between any two of its moves is completed at the next start | linux-cpu: holds | [`continues`](../tests/continues.py#L254) |
| <a id="reliability-physics-nobody-has-played-yet-still-moves-in-a"></a>Physics nobody has played yet still moves in a rendered sequence | linux-cpu: 13.5 (limit: over 8) | [`playback_blender`](../tests/playback_blender.py#L79) |
| <a id="reliability-rendering-only-the-end-of-a-shot-gives-the"></a>Rendering only the end of a shot gives the same physics as rendering all of it | linux-cpu: 0 (limit: under 0.00392) | [`playback_blender`](../tests/playback_blender.py#L87) |
| <a id="reliability-frames-taken-over-from-an-earlier-render-of-43"></a>Frames taken over from an earlier render: of 43 kinds of change to a scene, none left a frame that looks different to be reused (Cycles; physics, motion blur, movies and stereo are always rendered again) | linux-cpu: 0 | [`same_picture_blender`](../tests/same_picture_blender.py#L362) |
| <a id="reliability-one-of-the-reused-frames-is-rendered-again-and"></a>One of the reused frames is rendered again, and if it differs, all of them are | linux-cpu: holds | [`same_picture_blender`](../tests/same_picture_blender.py#L397) |
| <a id="reliability-undo-brings-back-exactly-the-scene-from-before-each"></a>Undo brings back exactly the scene from before each kind of change, and redo the one after it | linux-cpu: holds | [`undo`](../tests/undo.py#L129) |
| <a id="reliability-undo-is-exact-in-an-artist-s-file-with"></a>Undo is exact in an artist's file with linked assets, also after it was saved over | linux-cpu: holds | [`undo_opened`](../tests/undo_opened.py#L77) |
| <a id="reliability-undo-that-is-killed-half-way-leaves-the-scene"></a>Undo that is killed half way leaves the scene whole, either before or after | linux-cpu: [1, 0, 0] (must be one of [[1, 9, 0], [1, 0, 0]]) | [`undo`](../tests/undo.py#L441) |
| <a id="reliability-restoring-a-save-that-already-holds-the-change-says"></a>Restoring a save that already holds the change says that nothing changed | linux-cpu: holds | [`undo`](../tests/undo.py#L139) |
| <a id="reliability-a-long-render-answers-how-far-it-is-stops"></a>A long render answers how far it is, stops when asked, and continues with only the missing pictures | linux-cpu: 40 | [`jobs`](../tests/jobs.py#L96) |
| <a id="reliability-a-bake-killed-half-way-is-found-again-by"></a>A bake killed half way is found again by its id and ends exactly like one that was never stopped | linux-cpu: holds | [`jobs`](../tests/jobs.py#L132) |
| <a id="reliability-a-render-goes-on-after-the-client-has-left"></a>A render goes on after the client has left, and hands over when the next one comes | linux-cpu: 7 (limit: at most 9); 9 (limit: under 40) | [`jobs`](../tests/jobs.py#L148) |
| <a id="reliability-stopping-a-job-at-once-leaves-the-scene-as"></a>Stopping a job at once leaves the scene as it was before the job | linux-cpu: holds | [`jobs`](../tests/jobs.py#L212) |
| <a id="reliability-two-apps-on-one-folder-cannot-overwrite-each-other"></a>Two apps on one folder cannot overwrite each other's scene | linux-cpu: holds | [`jobs`](../tests/jobs.py#L238) |
| <a id="reliability-changing-one-thing-about-a-lamp-leaves-everything-else"></a>Changing one thing about a lamp leaves everything else about it as it was | linux-cpu: 15; 30 | [`plain_edits`](../tests/plain_edits.py#L61) |
| <a id="reliability-left-in-the-picture-is-left-from-wherever-the"></a>Left in the picture is left from wherever the camera stands | linux-cpu: 35 (limit: under 44) | [`plain_edits`](../tests/plain_edits.py#L103) |
| <a id="reliability-one-call-puts-40-varied-houses-in-two-rows"></a>One call puts 40 varied houses in two rows, and each is still an object of its own | linux-cpu: holds | [`plain_edits`](../tests/plain_edits.py#L131) |
| <a id="reliability-the-reply-says-which-way-a-joint-turns-and"></a>The reply says which way a joint turns, and Blender's bone tips agree | linux-cpu: 0.0569 (limit: over 0.0116) | [`plain_edits`](../tests/plain_edits.py#L185) |
| <a id="reliability-undo-names-the-earlier-changes-that-still-stand-with"></a>Undo names the earlier changes that still stand, with their old values | linux-cpu: holds | [`plain_edits`](../tests/plain_edits.py#L205) |
| <a id="reliability-an-object-that-stood-on-the-ground-and-no"></a>An object that stood on the ground and no longer does is named in the reply | linux-cpu: holds | [`plain_edits`](../tests/plain_edits.py#L210) |
| <a id="reliability-the-receipt-of-a-call-names-exactly-the-files"></a>The receipt of a call names exactly the files that appeared on disk, with their sizes | linux-cpu: holds | [`receipts`](../tests/receipts.py#L56) |
| <a id="reliability-draft-check-s-error-is-the-same-when-worked"></a>draft_check's error is the same when worked out again from its EXR files by other code | linux-cpu: 0.00047 (limit: under 0.01) | [`draft_quality`](../tests/draft_quality.py#L84) |
| <a id="reliability-the-noise-of-the-reference-is-not-blamed-on"></a>The noise of the reference is not blamed on the draft | linux-cpu: 0.102 (limit: under 0.518) | [`draft_quality`](../tests/draft_quality.py#L96) |
| <a id="reliability-a-plan-made-before-names-were-swapped-a-curve"></a>A plan made before names were swapped, a curve was reversed, a point was added or the thing was deleted writes nothing | linux-cpu: holds | [`release_gate`](../tests/release_gate.py#L94) |
| <a id="reliability-an-address-that-is-not-in-the-file-is"></a>An address that is not in the file is refused, and no neighbor is written instead | linux-cpu: holds | [`release_gate`](../tests/release_gate.py#L99) |
| <a id="reliability-taking-out-the-assistant-s-edits-leaves-a-moved"></a>Taking out the assistant's edits leaves a moved object, a new roughness and a dragged point as the hand left them | linux-cpu: 0 (limit: under 0.000001); 0 (limit: under 0.000001) | [`release_gate`](../tests/release_gate.py#L148) |
| <a id="reliability-after-a-key-is-moved-that-acts-on-the"></a>After a key is moved that acts on the picture only through a driver, a render that reuses old frames equals a full render | linux-cpu: holds | [`release_gate`](../tests/release_gate.py#L197) |
| <a id="reliability-copies-made-by-a-node-setup-the-tool-didn"></a>Copies made by a node setup the tool didn't make are in the count, and match what Blender draws | linux-cpu: 1,300; 1,300 | [`release_gate`](../tests/release_gate.py#L167) |
| <a id="reliability-a-hidden-object-is-set-down-where-asked-also"></a>A hidden object is set down where asked, also right after a file was opened | linux-cpu: holds | [`faults_blender`](../tests/faults_blender.py#L887) |
| <a id="reliability-when-an-even-grid-is-pushed-along-by-exactly"></a>When an even grid is pushed along by exactly one step, an edit to one copy never lands on its neighbor | linux-cpu: [] (must be one of [[], [2.5, 2, 0]]) | [`release_gate`](../tests/release_gate.py#L121) |
| <a id="reliability-in-an-open-blender-window-a-change-is-saved"></a>In an open Blender window, a change is saved without first drawing a preview picture, which stops the window | linux-cpu: holds | [`live_check`](../tests/live_check.py#L135) |
| <a id="reliability-in-a-blender-that-the-artist-opened-the-assistant"></a>In a Blender that the artist opened, the assistant's first delete can be undone, and it is not made when the scene can't be saved first | linux-cpu: Vase (must be one of [Camera, Light, Vase]) | [`live_check`](../tests/live_check.py#L114) |
| <a id="reliability-a-file-saved-in-the-middle-of-an-edit"></a>A file saved in the middle of an edit opens in an open Blender window, and work can go on | linux-cpu: holds | [`live_check`](../tests/live_check.py#L161) |
| <a id="reliability-after-a-move-the-reply-says-which-way-it"></a>After a move, the reply says which way it went in the picture, also when the camera looks from behind | linux-cpu: holds | [`faults_blender`](../tests/faults_blender.py#L310) |
| <a id="reliability-hidden-objects-are-listed-where-they-are-also-after"></a>Hidden objects are listed where they are, also after a file is opened again | linux-cpu: holds | [`faults_blender`](../tests/faults_blender.py#L298) |
| <a id="reliability-a-test-picture-leaves-the-size-samples-and-engine"></a>A test picture leaves the size, samples and engine the artist set | linux-cpu: holds | [`faults_blender`](../tests/faults_blender.py#L150) |
| <a id="reliability-lost-textures-and-sounds-are-named-found-again-by"></a>Lost textures and sounds are named, found again by name, and the picture is the same after the fix | linux-cpu: holds | [`lost_files`](../tests/lost_files.py#L91) |
| <a id="reliability-of-two-lost-file-candidates-with-the-same-name"></a>Of two lost-file candidates with the same name neither is taken without being told which | linux-cpu: holds | [`lost_files`](../tests/lost_files.py#L85) |
| <a id="reliability-a-render-that-is-not-told-uses-the-size"></a>A render that is not told uses the size, samples and transparency the artist set, and says which size and samples | linux-cpu: holds | [`plain_edits`](../tests/plain_edits.py#L263) |
| <a id="reliability-a-copy-of-an-object-has-its-hand-edits"></a>A copy of an object has its hand edits, paint, settings and parts, in one call | linux-cpu: holds | [`faults_blender`](../tests/faults_blender.py#L771) |
| <a id="reliability-changing-a-copy-leaves-the-original-alone"></a>Changing a copy leaves the original alone | linux-cpu: holds | [`faults_blender`](../tests/faults_blender.py#L782) |
| <a id="reliability-the-copy-of-an-animated-object-moves-the-same"></a>The copy of an animated object moves the same way from its own place | linux-cpu: holds | [`faults_blender`](../tests/faults_blender.py#L790) |
| <a id="reliability-the-list-of-objects-names-the-ones-that-are"></a>The list of objects names the ones that are easy to mix up, before anything is moved | linux-cpu: holds | [`faults_blender`](../tests/faults_blender.py#L831) |
| <a id="reliability-the-list-of-objects-says-so-when-left-in"></a>The list of objects says so when left in the picture is not the world's minus x | linux-cpu: holds | [`plain_edits`](../tests/plain_edits.py#L451) |
| <a id="reliability-one-object-goes-back-to-where-it-was-and"></a>One object goes back to where it was, and later work on it and on others stays | linux-cpu: holds | [`undo`](../tests/undo.py#L193) |
| <a id="reliability-putting-one-object-back-holds-after-blender-and-the"></a>Putting one object back holds after Blender and the server are killed | linux-cpu: holds | [`undo`](../tests/undo.py#L205) |
| <a id="reliability-what-was-changed-by-hand-since-is-kept-and"></a>What was changed by hand since is kept and named when an object goes back | linux-cpu: holds | [`one_back_blender`](../tests/one_back_blender.py#L84) |
| <a id="reliability-paint-lamp-settings-shape-modifiers-motion-and-parents-of"></a>Paint, lamp settings, shape, modifiers, motion and parents of one object come back exactly | linux-cpu: holds | [`one_back_blender`](../tests/one_back_blender.py#L159) |
| <a id="reliability-the-first-change-to-one-of-two-things-that"></a>The first change to one of two things that the same words could mean comes back as a question, and nothing is changed | linux-cpu: holds | [`undo`](../tests/undo.py#L242) |
| <a id="reliability-undo-of-one-object-after-a-join-is-refused"></a>Undo of one object after a join is refused whole, so the joined part is never lost unseen | linux-cpu: holds | [`one_back_blender`](../tests/one_back_blender.py#L121) |
| <a id="reliability-hand-work-on-an-object-is-kept-when-the"></a>Hand work on an object is kept when the assistant's change to it is taken back | linux-cpu: holds | [`one_back_blender`](../tests/one_back_blender.py#L85) |
| <a id="reliability-a-loose-part-inside-an-object-that-is-moved"></a>A loose part inside an object that is moved is named when it stays behind | linux-cpu: holds | [`plain_edits`](../tests/plain_edits.py#L231) |
| <a id="reliability-a-refused-apply-on-a-shared-mesh-leaves-the"></a>A refused apply on a shared mesh leaves the object as it was | linux-cpu: holds | [`plain_edits`](../tests/plain_edits.py#L242) |
| <a id="reliability-the-object-list-names-the-main-color-of-each"></a>The object list names the main color of each thing in a word | linux-cpu: holds | [`plain_edits`](../tests/plain_edits.py#L284) |
| <a id="reliability-the-object-list-says-what-was-changed-earlier-and"></a>The object list says what was changed earlier and how to put it back | linux-cpu: holds | [`plain_edits`](../tests/plain_edits.py#L292) |
| <a id="reliability-a-copy-that-lands-inside-something-else-says-so"></a>A copy that lands inside something else says so | linux-cpu: holds | [`plain_edits`](../tests/plain_edits.py#L458) |
| <a id="reliability-a-color-the-artist-mixed-by-hand-in-a"></a>A color the artist mixed by hand in a new material is not lost when that material would be taken off again | linux-cpu: holds | [`one_back_blender`](../tests/one_back_blender.py#L107) |
| <a id="reliability-something-moved-into-another-object-is-named-and-boxes"></a>Something moved into another object is named, and boxes that meet over empty space are not | linux-cpu: "it goes into Ring. Unless that is meant, move it" | [`plain_edits`](../tests/plain_edits.py#L442) |
| <a id="reliability-a-warning-about-a-step-is-passed-on-when"></a>A warning about a step is passed on when the step ran in a batch | linux-cpu: holds | [`plain_edits`](../tests/plain_edits.py#L436) |
| <a id="reliability-making-something-20-percent-taller-works-from-the-size"></a>Making something 20 percent taller works from the size it has, whatever its scale was | linux-cpu: 0 (limit: under 0.001) | [`plain_edits`](../tests/plain_edits.py#L309) |
| <a id="reliability-one-object-points-at-another-to-within-0-1"></a>One object points at another to within 0.1 degrees | linux-cpu: 0.000021 (limit: under 0.1) | [`plain_edits`](../tests/plain_edits.py#L343) |
| <a id="reliability-objects-that-turn-by-quaternions-as-imported-models-do"></a>Objects that turn by quaternions, as imported models do, really turn when asked | linux-cpu: holds | [`plain_edits`](../tests/plain_edits.py#L350) |
| <a id="reliability-a-color-sent-as-text-such-as-708090-is"></a>A color sent as text, such as #708090, is that color on the screen | linux-cpu: holds | [`plain_edits`](../tests/plain_edits.py#L461) |
| <a id="reliability-words-that-sound-like-one-thing-never-delete-a"></a>Words that sound like one thing never delete a whole group of look-alikes without a question first | linux-cpu: 3 | [`undo`](../tests/undo.py#L327) |
| <a id="reliability-naming-one-of-several-look-alikes-by-its-color"></a>Naming one of several look-alikes by its color deletes that one without a question | linux-cpu: 2 | [`undo`](../tests/undo.py#L330) |
| <a id="reliability-a-batch-that-deletes-all-of-two-three-or"></a>A batch that deletes all of two, three or four look-alikes asks first and changes nothing, also when it is sent again | linux-cpu: holds | [`undo`](../tests/undo.py#L302) |
| <a id="reliability-a-first-delete-without-the-person-s-words-does"></a>A first delete without the person's words does not let unclear words pass the second time | linux-cpu: holds | [`undo`](../tests/undo.py#L360) |
| <a id="reliability-a-delete-of-one-of-several-look-alikes-is"></a>A delete of one of several look-alikes is asked about however its batch step is spelled or wrapped | linux-cpu: holds | [`undo`](../tests/undo.py#L314) |
| <a id="reliability-a-turn-that-tips-over-what-stood-upright-says"></a>A turn that tips over what stood upright says so in the answer | linux-cpu: holds | [`plain_edits`](../tests/plain_edits.py#L388) |
| <a id="reliability-after-a-question-before-a-delete-only-words-that"></a>After a question before a delete, only words that name one thing by its name or color, or a new yes, place or size, count as an answer | linux-cpu: holds | [`undo`](../tests/undo.py#L358) |
| <a id="reliability-an-object-search-that-finds-nothing-says-how-many"></a>An object search that finds nothing says how many objects the scene has | linux-cpu: holds | [`plain_edits`](../tests/plain_edits.py#L48) |
| <a id="reliability-one-object-can-be-aimed-at-another-by-the"></a>One object can be aimed at another by the name of the part at its front | linux-cpu: holds | [`plain_edits`](../tests/plain_edits.py#L369) |

<a id="studio"></a>

## studio

| Claim | Measured | Test |
|---|---|---|
| <a id="studio-asset-upgrade-keeps-what-was-changed-in-the-shot"></a>asset_upgrade keeps what was changed in the shot by hand and takes the rest from the new version, axis by axis | linux-cpu: holds | [`asset_upgrade`](../tests/asset_upgrade.py#L145) |
| <a id="studio-when-the-asset-and-the-shot-both-changed-the"></a>When the asset and the shot both changed the same thing, asset_compare asks and nothing is written before the answer | linux-cpu: holds | [`asset_upgrade`](../tests/asset_upgrade.py#L118) |
| <a id="studio-asset-compare-leaves-the-shot-as-it-is"></a>asset_compare leaves the shot as it is | linux-cpu: holds | [`asset_upgrade`](../tests/asset_upgrade.py#L124) |
| <a id="studio-an-old-plan-is-refused-and-the-shot-keeps"></a>An old plan is refused and the shot keeps its values | linux-cpu: holds | [`asset_upgrade`](../tests/asset_upgrade.py#L137) |
| <a id="studio-hand-keyed-cameras-have-the-same-keys-after-an"></a>Hand-keyed cameras have the same keys after an upgrade | linux-cpu: holds | [`asset_upgrade`](../tests/asset_upgrade.py#L149) |
| <a id="studio-asset-upgrade-undo-goes-back-to-the-old-version"></a>asset_upgrade undo goes back to the old version and keeps later hand changes | linux-cpu: 5 | [`asset_upgrade`](../tests/asset_upgrade.py#L160) |
| <a id="studio-an-upgrade-that-would-change-the-shot-s-own"></a>An upgrade that would change the shot's own things puts everything back | linux-cpu: holds | [`asset_upgrade`](../tests/asset_upgrade.py#L266) |
| <a id="studio-shot-list-names-the-shots-that-link-an-older"></a>shot_list names the shots that link an older asset version | linux-cpu: holds | [`asset_upgrade`](../tests/asset_upgrade.py#L170) |
| <a id="studio-shots-upgrade-brings-a-new-asset-version-to-several"></a>shots_upgrade brings a new asset version to several published shots and keeps the hand changes of each | linux-cpu: holds | [`asset_upgrade`](../tests/asset_upgrade.py#L230) |
| <a id="studio-shots-upgrade-never-changes-a-shot-version-that-was"></a>shots_upgrade never changes a shot version that was already published | linux-cpu: holds | [`asset_upgrade`](../tests/asset_upgrade.py#L226) |
| <a id="studio-if-one-shot-changed-since-the-report-shots-upgrade"></a>If one shot changed since the report, shots_upgrade publishes none of them | linux-cpu: holds | [`asset_upgrade`](../tests/asset_upgrade.py#L220) |
| <a id="studio-the-open-scene-saved-or-not-is-still-open"></a>The open scene, saved or not, is still open after shots_upgrade | linux-cpu: holds | [`asset_upgrade`](../tests/asset_upgrade.py#L233) |

<a id="traffic"></a>

## traffic

| Claim | Measured | Test |
|---|---|---|
| <a id="traffic-no-two-cars-touch-at-any-of-144-moments"></a>No two cars touch at any of 144 moments of a round, measured between their drawn meshes | linux-cpu: holds | [`traffic`](../tests/traffic.py#L142) |
| <a id="traffic-all-four-wheels-of-every-car-stand-on-the"></a>All four wheels of every car stand on the road or on the deck of an arched bridge within 5 cm | linux-cpu: 0.0212 (limit: under 0.05) | [`traffic`](../tests/traffic.py#L125) |
| <a id="traffic-cars-keep-to-their-side-of-the-road"></a>Cars keep to their side of the road | linux-cpu: 3.01 (limit: over 0) | [`traffic`](../tests/traffic.py#L161) |
| <a id="traffic-wheels-roll-and-do-not-slip"></a>Wheels roll and do not slip | linux-cpu: 0.0125 (limit: under 0.0203) | [`traffic`](../tests/traffic.py#L181) |
| <a id="traffic-with-traffic-lights-a-queue-forms-at-red-and"></a>With traffic lights a queue forms at red and clears: every car arrives | linux-cpu: 16 | [`traffic`](../tests/traffic.py#L238) |
| <a id="traffic-nobody-drives-through-a-red-light-also-where-two"></a>Nobody drives through a red light, also where two crossings lie close together | linux-cpu: 0 | [`traffic`](../tests/traffic.py#L262) |
| <a id="traffic-a-frame-with-cars-opened-alone-is-exactly-the"></a>A frame with cars opened alone is exactly the frame seen when playing in a row | linux-cpu: holds | [`traffic`](../tests/traffic.py#L202) |
| <a id="traffic-a-road-that-is-moved-takes-its-cars-along"></a>A road that is moved takes its cars along | linux-cpu: 0.00451 (limit: under 0.06) | [`traffic`](../tests/traffic.py#L272) |
| <a id="traffic-where-not-all-cars-find-room-there-are-fewer"></a>Where not all cars find room there are fewer, and the plan says how many | linux-cpu: holds | [`traffic`](../tests/traffic.py#L366) |
| <a id="traffic-a-car-body-reshaped-by-hand-in-plain-blender"></a>A car body reshaped by hand in plain Blender is kept through the assistant's next changes, and a change elsewhere moves no car | linux-cpu: 0 (limit: under 0.001) | [`traffic_e2e`](../tests/traffic_e2e.py#L99) |
| <a id="traffic-a-change-of-the-light-after-a-road-was"></a>A change of the light after a road was moved touches no car | linux-cpu: holds | [`traffic`](../tests/traffic.py#L328) |

<a id="views"></a>

## views

| Claim | Measured | Test |
|---|---|---|
| <a id="views-a-length-of-7-3-m-read-off-a"></a>A length of 7.3 m read off a plan is true within 2 mm | linux-cpu: 0.00091 (limit: under 0.002) | [`views`](../tests/views.py#L125) |
| <a id="views-five-meters-drawn-at-1-50-are-100-mm"></a>Five meters drawn at 1:50 are 100 mm on paper, within 0.05 mm | linux-cpu: 0.00431 (limit: under 0.05) | [`views`](../tests/views.py#L134) |
| <a id="views-views-from-the-top-and-the-front-stand-in"></a>Views from the top and the front stand in line, as on a drawing | linux-cpu: 0.0557 (limit: under 0.2) | [`views`](../tests/views.py#L152) |
| <a id="views-a-plan-cut-at-a-height-shows-the-lit"></a>A plan cut at a height shows the lit inside of a house whose roof still stands | linux-cpu: 0.996 (limit: over 0.4) | [`views`](../tests/views.py#L176) |
| <a id="views-a-drawing-that-would-be-too-large-is-refused"></a>A drawing that would be too large is refused with a scale that fits, and it does fit | linux-cpu: holds | [`views`](../tests/views.py#L202) |
| <a id="views-the-two-sides-of-a-picture-all-around-meet"></a>The two sides of a picture all around meet: the step is no larger than between the columns beside it | linux-cpu: 1.71 (limit: under 2.8) | [`views`](../tests/views.py#L276) |
| <a id="views-known-places-in-fisheye-pictures-of-both-kinds-are"></a>Known places in fisheye pictures of both kinds are within 0.6 pixels of where the reply says | linux-cpu: 0.123 (limit: under 0.6) | [`views`](../tests/views.py#L316) |
| <a id="views-the-shift-between-the-pictures-for-two-eyes-is"></a>The shift between the pictures for two eyes is the one that follows from the known distance, within 0.01 pixels | linux-cpu: holds | [`views`](../tests/views.py#L341) |
| <a id="views-places-in-pictures-for-two-eyes-are-within-half"></a>Places in pictures for two eyes are within half a pixel of where the reply says | linux-cpu: 0.142 (limit: under 0.5) | [`views`](../tests/views.py#L337) |
| <a id="views-a-picture-all-around-for-two-eyes-has-the"></a>A picture all around for two eyes has the right depth on every side, also behind | linux-cpu: -9.5 (limit: under -3) | [`views`](../tests/views.py#L404) |
| <a id="views-a-round-picture-for-two-eyes-is-refused-where"></a>A round picture for two eyes is refused where the engine would get the depth wrong | linux-cpu: holds | [`views`](../tests/views.py#L411) |
| <a id="views-plans-round-pictures-and-pairs-leave-the-scene-its"></a>Plans, round pictures and pairs leave the scene, its cameras and its render settings as they were | linux-cpu: holds | [`views`](../tests/views.py#L456) |
| <a id="views-a-wall-moved-by-40-cm-is-40-cm"></a>A wall moved by 40 cm is 40 cm further off on the drawing, within 2 cm | linux-cpu: 0.00203 (limit: under 0.02) | [`views_e2e`](../tests/views_e2e.py#L127) |
| <a id="views-the-screen-for-two-eyes-lies-at-the-distance"></a>The screen for two eyes lies at the distance asked for with every way of fitting the lens, which Blender's own setting misses for lenses fitted to the height | linux-cpu: 0.0496 (limit: under 0.5) | [`views`](../tests/views.py#L353) |
| <a id="views-when-the-disk-is-full-the-earlier-picture-and"></a>When the disk is full, the earlier picture and the record of its places both stay as they were | linux-cpu: holds | [`views`](../tests/views.py#L243) |

<a id="weather"></a>

## weather

| Claim | Measured | Test |
|---|---|---|
| <a id="weather-in-rain-ground-under-a-roof-stays-dry-while"></a>In rain, ground under a roof stays dry while open ground gets wet | linux-cpu: holds | [`weather`](../tests/weather.py#L152) |
| <a id="weather-wind-drives-rain-in-under-a-roof-at-9"></a>Wind drives rain in under a roof: at 9 m/s the dry ground shifts by the height of the roof | linux-cpu: 0.0625 (limit: at most 0.312) | [`weather`](../tests/weather.py#L162) |
| <a id="weather-light-rain-darkens-what-lies-open-first"></a>Light rain darkens what lies open first | linux-cpu: 0.178 (limit: under 0.26) | [`weather`](../tests/weather.py#L173) |
| <a id="weather-even-heavy-rain-leaves-the-ground-under-a-roof"></a>Even heavy rain leaves the ground under a roof its color | linux-cpu: holds | [`weather`](../tests/weather.py#L176) |
| <a id="weather-rain-snow-and-wind-move-no-mesh-of-a"></a>Rain, snow and wind move no mesh of a world | linux-cpu: holds | [`weather`](../tests/weather.py#L182) |
| <a id="weather-undo-gives-back-every-shape-node-value-and-wire"></a>Undo gives back every shape, node, value and wire that was there before the weather | linux-cpu: holds | [`weather`](../tests/weather.py#L186) |
| <a id="weather-a-weather-slider-an-artist-moved-in-blender-keeps"></a>A weather slider an artist moved in Blender keeps its place | linux-cpu: holds | [`weather`](../tests/weather.py#L225) |
| <a id="weather-paint-an-artist-put-on-a-bridge-gets-wet"></a>Paint an artist put on a bridge gets wet too, and paint shared with something outside the world is left alone | linux-cpu: holds | [`weather`](../tests/weather.py#L213) |
| <a id="weather-snow-lies-above-its-line"></a>Snow lies above its line | linux-cpu: 0.798 (limit: over 0.6) | [`weather`](../tests/weather.py#L515) |
| <a id="weather-snow-does-not-stick-to-an-upright-trunk"></a>Snow does not stick to an upright trunk | linux-cpu: holds | [`weather`](../tests/weather.py#L525) |
| <a id="weather-in-wind-plants-lean-the-way-it-blows"></a>In wind, plants lean the way it blows | linux-cpu: 1.59 (limit: over 0.2) | [`weather`](../tests/weather.py#L546) |
| <a id="weather-plants-in-wind-keep-their-feet-where-they-are"></a>Plants in wind keep their feet where they are | linux-cpu: holds | [`weather`](../tests/weather.py#L544) |
| <a id="weather-the-same-frame-always-shows-the-same-wind"></a>The same frame always shows the same wind | linux-cpu: holds | [`weather`](../tests/weather.py#L562) |
| <a id="weather-a-change-of-season-keeps-the-id-of-every"></a>A change of season keeps the id of every plant | linux-cpu: holds | [`weather`](../tests/weather.py#L663) |
| <a id="weather-a-change-of-season-keeps-the-ground-and-the"></a>A change of season keeps the ground and the bridges as they are | linux-cpu: holds | [`weather`](../tests/weather.py#L665) |
| <a id="weather-weather-is-never-taken-for-a-change-by-hand"></a>Weather is never taken for a change by hand | linux-cpu: holds | [`weather`](../tests/weather.py#L612) |
| <a id="weather-a-game-file-made-in-the-rain-has-the"></a>A game file made in the rain has the same colors and materials as one made before it | linux-cpu: holds | [`weather`](../tests/weather.py#L648) |
| <a id="weather-going-back-over-several-changes-keeps-a-weather-slider"></a>Going back over several changes keeps a weather slider you set by hand in between, as undoing each change does | linux-cpu: holds | [`weather`](../tests/weather.py#L366) |
| <a id="weather-an-older-version-of-the-add-on-refuses-to"></a>An older version of the add-on refuses to undo a step that holds a slider you set by hand, instead of losing it | linux-cpu: holds | [`weather`](../tests/weather.py#L456) |

<a id="world_same"></a>

## world_same

| Claim | Measured | Test |
|---|---|---|
| <a id="world_same-a-place-changed-to-a-way-of-building-is"></a>A place changed to a way of building is the same as one built that way, in every point, face, material, map and mark, for every style of house in two of the six ways | linux-cpu: holds | [`world_same`](../tests/world_same.py#L64) |
| <a id="world_same-47-kinds-of-work-by-hand-on-parts-that"></a>47 kinds of work by hand on parts that a style changes or removes, from paint, seams and drivers to copies and deletions: undo, redo and going back each give the whole scene as it stood, and what would go away is asked about | **no record yet** | [`world_same`](../tests/world_same.py#L212) |
| <a id="world_same-a-copy-of-a-part-that-a-style-takes"></a>A copy of a part that a style takes away is never taken for the part itself, through three styles and back | linux-cpu: holds | [`world_same`](../tests/world_same.py#L239) |
| <a id="world_same-in-a-file-from-an-earlier-version-of-the"></a>In a file from an earlier version of the add-on, changing colors moves no point of a building where the parts still have the same faces | linux-cpu: holds | [`world_same`](../tests/world_same.py#L949) |
| <a id="world_same-no-rafter-or-beam-hangs-into-a-room-below"></a>No rafter or beam hangs into a room below its ceiling, in every style with rooms and every way of building | linux-cpu: holds | [`world_same`](../tests/world_same.py#L1035) |
| <a id="world_same-random-rows-of-hand-work-styles-colors-undo-redo"></a>Random rows of hand work, styles, colors, undo, redo and going back give every earlier scene again, compared whole | linux-cpu: holds | [`world_same`](../tests/world_same.py#L730) |
| <a id="world_same-after-going-back-another-target-weight-input-angle-or"></a>After going back, another target, weight, input, angle or curve point on your own constraints and modifiers is noticed, and undo asks before it would be lost | linux-cpu: holds | [`world_same`](../tests/world_same.py#L344) |
| <a id="world_same-your-own-sky-is-never-copied-deleted-or-forgotten"></a>Your own sky is never copied, deleted or forgotten: once a style or light of the world has taken its place, undo, redo, going back or taking the light away puts the very same sky back | **no record yet** | [`world_same`](../tests/world_same.py#L628) |
| <a id="world_same-after-random-rows-of-changes-undo-redo-and-going"></a>After random rows of changes, undo, redo and going back, with skies put in, edited and taken out by hand between them, no sky of yours is gone | **no record yet** | [`world_same`](../tests/world_same.py#L732) |
| <a id="world_same-a-material-you-put-on-the-object-itself-and"></a>A material you put on the object itself, and not on its mesh, stays or is asked about when a style gives the part fewer places for materials, and undo brings it back | **no record yet** | [`world_same`](../tests/world_same.py#L761) |
| <a id="world_same-when-a-style-would-remove-a-part-that-your"></a>When a style would remove a part that your camera, modifier or constraint points at, the question names what points at it, and undo joins them again | **no record yet** | [`world_same`](../tests/world_same.py#L842) |
| <a id="world_same-a-wall-you-kept-comes-back-in-the-color"></a>A wall you kept comes back in the color it had when you go back several steps | **no record yet** | [`world_same`](../tests/world_same.py#L885) |
| <a id="world_same-data-of-yours-under-the-name-the-world-uses"></a>Data of yours under the name the world uses for its colors stays when colors change | **no record yet** | [`world_same`](../tests/world_same.py#L404) |

<a id="world_styles"></a>

## world_styles

| Claim | Measured | Test |
|---|---|---|
| <a id="world_styles-a-world-built-in-six-other-ways-keeps-its"></a>A world built in six other ways keeps its ground to the byte, its path, the place and storeys of every house and its outline but for upper floors that hang over, which stand flush in stone and adobe, the place, width and height of every outer door of the test town, and the artist's own prop | linux-cpu: holds | [`world_styles`](../tests/world_styles.py#L305) |
| <a id="world_styles-doors-and-windows-stay-in-their-bays-when-a"></a>Doors and windows stay in their bays when a place is built another way: the middle of each moves by less than 45 cm | linux-cpu: 0.14 (limit: under 0.45) | [`world_styles`](../tests/world_styles.py#L310) |
| <a id="world_styles-thick-walls-leave-every-door-and-window-open-also"></a>Thick walls leave every door and window open, also at the narrow top of a pagoda, in all six ways of building | linux-cpu: holds | [`world_styles`](../tests/world_styles.py#L319) |
| <a id="world_styles-taking-the-way-of-building-away-again-gives-back"></a>Taking the way of building away again gives back the first scene, byte for byte | linux-cpu: holds | [`world_styles`](../tests/world_styles.py#L127) |
| <a id="world_styles-what-was-said-about-one-building-wins-over-the"></a>What was said about one building wins over the style of the place, and a building kept as it is does not change at all | linux-cpu: holds | [`world_styles`](../tests/world_styles.py#L354) |
| <a id="world_styles-a-single-house-also-one-in-a-town-can"></a>A single house, also one in a town, can be built its own way and given back to the style of the place | linux-cpu: holds | [`world_styles`](../tests/world_styles.py#L376) |
| <a id="world_styles-where-thick-walls-leave-too-little-room-nothing-changes"></a>Where thick walls leave too little room, nothing changes, and the way out that the refusal names works | linux-cpu: holds | [`world_styles`](../tests/world_styles.py#L612) |
| <a id="world_styles-another-palette-changes-colours-only-every-point-of-every"></a>Another palette changes colours only: every point of every mesh stays where it is | linux-cpu: holds | [`world_styles`](../tests/world_styles.py#L715) |
| <a id="world_styles-in-every-palette-a-path-is-at-least-1"></a>In every palette a path is at least 1.4 times as bright or as dark as the land beside it | linux-cpu: 1.49 (limit: over 1.4) | [`world_styles`](../tests/world_styles.py#L734) |
| <a id="world_styles-ground-painted-by-hand-stays-painted-under-another-palette"></a>Ground painted by hand stays painted under another palette | linux-cpu: holds | [`world_styles`](../tests/world_styles.py#L744) |
| <a id="world_styles-a-thinner-planting-is-some-of-the-same-plants"></a>A thinner planting is some of the same plants in the same places | linux-cpu: holds | [`world_styles`](../tests/world_styles.py#L776) |
| <a id="world_styles-a-mood-sets-light-and-weather-and-touches-nothing"></a>A mood sets light and weather and touches nothing else | linux-cpu: holds | [`world_styles`](../tests/world_styles.py#L854) |
| <a id="world_styles-a-building-painted-by-colour-alone-really-changes-on"></a>A building painted by colour alone really changes on screen, and goes back | linux-cpu: 0.483 (limit: over 0.476) | [`world_styles`](../tests/world_styles.py#L123) |
| <a id="world_styles-a-street-with-an-artist-s-own-keyed-prop"></a>A street with an artist's own keyed prop and a lamp pushed aside goes from brick to clay, in the saved file read in plain Blender: the prop is the same, houses stand on the same ground to within 10 cm, the depth of their beams and mouldings, and reach no further above, and doors move by under 3 cm | linux-cpu: 0 (limit: under 0.1) | [`world_styles_e2e`](../tests/world_styles_e2e.py#L102) |
| <a id="world_styles-back-in-its-first-style-every-part-of-that"></a>Back in its first style, every part of that street is what it was, to the last point | linux-cpu: holds | [`world_styles_e2e`](../tests/world_styles_e2e.py#L121) |
| <a id="world_styles-buildings-outside-a-town-are-each-walked-to-and"></a>Buildings outside a town are each walked to, and a thing put before one of their doors is named | linux-cpu: holds | [`buildings`](../tests/buildings.py#L357) |
| <a id="world_styles-a-colour-that-light-and-shade-push-past-white"></a>A colour that light and shade push past white is not taken for paint of the artist's: it changes with the style and comes back | linux-cpu: holds | [`world_styles`](../tests/world_styles.py#L135) |
| <a id="world_styles-moss-that-somebody-painted-on-a-stone-stays-when"></a>Moss that somebody painted on a stone stays when the season and the style change, while the stone's own colour still follows | linux-cpu: holds | [`world_styles`](../tests/world_styles.py#L201) |
| <a id="world_styles-a-wall-painted-by-hand-is-not-made-again"></a>A wall painted by hand is not made again in another shape without asking first | linux-cpu: holds | [`world_styles`](../tests/world_styles.py#L264) |
| <a id="world_styles-in-every-style-and-way-of-building-77-together"></a>In every style and way of building, 77 together, nothing but boards along the gables comes up through the roof | linux-cpu: holds | [`world_styles`](../tests/world_styles.py#L627) |
| <a id="world_styles-no-outer-faces-of-these-77-buildings-lie-on"></a>No outer faces of these 77 buildings lie on each other in one plane, except for less than 0.07 square metres and the brackets of temples | linux-cpu: holds | [`world_styles`](../tests/world_styles.py#L628) |
| <a id="world_styles-where-another-way-of-building-makes-rooms-smaller-the"></a>Where another way of building makes rooms smaller, the reply gives their floor area before and after | linux-cpu: holds | [`world_styles`](../tests/world_styles.py#L426) |
| <a id="world_styles-a-window-that-thicker-walls-leave-no-space-for"></a>A window that thicker walls leave no space for is named in the reply | linux-cpu: holds | [`world_styles`](../tests/world_styles.py#L431) |
| <a id="world_styles-nine-kinds-of-hand-work-on-a-part-paint"></a>Nine kinds of hand work on a part (paint, materials, own data, weights, modifiers, shape keys, a pulled point, a move, protection) come through another shape, another colour and a part that goes, kept or given up, and undo, redo and going back bring back exactly what stood there | linux-cpu: holds | [`world_styles`](../tests/world_styles.py#L1051) |
| <a id="world_styles-a-sun-you-had-set-by-hand-and-that"></a>A sun you had set by hand and that later changes took away comes back as you had set it | linux-cpu: holds | [`world_styles`](../tests/world_styles.py#L1100) |
| <a id="world_styles-a-doorway-that-thicker-walls-make-narrower-is-named"></a>A doorway that thicker walls make narrower is named with both widths | linux-cpu: holds | [`world_styles`](../tests/world_styles.py#L526) |
| <a id="world_styles-no-construction-makes-a-doorway-narrower-than-0-8"></a>No construction makes a doorway narrower than 0.8 m: it is refused, with the way out, and nothing changes | linux-cpu: holds | [`world_styles`](../tests/world_styles.py#L603) |
| <a id="world_styles-the-sign-of-a-shop-with-a-porch-hangs"></a>The sign of a shop with a porch hangs under the porch roof and does not cut through it, in every way of building | **no record yet** | [`world_styles`](../tests/world_styles.py#L638) |

## The tests

What `run` does for each test, if you prefer to type it yourself.

| Test | Command | Last recorded run |
|---|---|---|
| `animals` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/animals.py` | 2026-12-26 05:58 UTC, 28 s, commit `1476d752`, [output](../tests/proof/runs/linux-cpu/animals.log) |
| `animals_e2e` | `python3 tests/animals_e2e.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 06:00 UTC, 26 s, commit `1476d752`, [output](../tests/proof/runs/linux-cpu/animals_e2e.log) |
| `answers` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/answers.py` | 2026-12-26 06:00 UTC, 8 s, commit `1476d752`, [output](../tests/proof/runs/linux-cpu/answers.log) |
| `answers_e2e` | `python3 tests/answers_e2e.py target/release/blender-gpu-mcp` | 2026-12-26 05:46 UTC, 55 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/answers_e2e.log) |
| `asset_auditor` | `python3 tests/asset_auditor.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:04 UTC, 41 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/asset_auditor.log) |
| `asset_upgrade` | `python3 tests/asset_upgrade.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:04 UTC, 11 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/asset_upgrade.log) |
| `blender_parts` | `python3 tests/blender_parts.py target/release/blender-gpu-mcp` | 2026-12-26 05:04 UTC, 3 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/blender_parts.log) |
| `blind_trials` | `python3 tests/blind_trials.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:04 UTC, 13 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/blind_trials.log) |
| `brushes` | `python3 tests/brushes.py target/release/blender-gpu-mcp` | 2026-12-26 05:04 UTC, 12 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/brushes.log) |
| `buildings` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/buildings.py` | 2026-12-26 05:57 UTC, 148 s, commit `1476d752`, [output](../tests/proof/runs/linux-cpu/buildings.log) |
| `buildings_e2e` | `python3 tests/buildings_e2e.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 06:00 UTC, 92 s, commit `1476d752`, [output](../tests/proof/runs/linux-cpu/buildings_e2e.log) |
| `camera_solve` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/camera_solve.py` | 2026-12-26 05:04 UTC, 6 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/camera_solve.log) |
| `cargo` | `cargo test --locked -- --nocapture --test-threads=1` | 2026-12-26 06:23 UTC, 52 s, commit `bb7fb878`, [output](../tests/proof/runs/linux-cpu/cargo.log) |
| `catalog` | `python3 scripts/catalog.py check --exe target/release/blender-gpu-mcp` | 2026-12-26 08:09 UTC, 1 s, commit `e550dc5e`, [output](../tests/proof/runs/linux-cpu/catalog.log) |
| `caves` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/caves.py` | 2026-12-26 05:57 UTC, 83 s, commit `1476d752`, [output](../tests/proof/runs/linux-cpu/caves.log) |
| `caves_e2e` | `python3 tests/caves_e2e.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:59 UTC, 19 s, commit `1476d752`, [output](../tests/proof/runs/linux-cpu/caves_e2e.log) |
| `continues` | `python3 tests/continues.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:06 UTC, 116 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/continues.log) |
| `copies_e2e` | `python3 tests/copies_e2e.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:05 UTC, 28 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/copies_e2e.log) |
| `counts` | `python3 scripts/counts.py --exe target/release/blender-gpu-mcp --check` | 2026-12-26 08:08 UTC, 1 s, commit `e550dc5e`, [output](../tests/proof/runs/linux-cpu/counts.log) |
| `coverage` | `python3 scripts/coverage.py check` | 2026-12-26 08:08 UTC, 0 s, commit `e550dc5e`, [output](../tests/proof/runs/linux-cpu/coverage.log) |
| `crowd_blender` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/crowd_blender.py` | 2026-12-26 05:11 UTC, 338 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/crowd_blender.log) |
| `crowd_math` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/crowd_math.py` | 2026-12-26 05:06 UTC, 21 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/crowd_math.log) |
| `crowds` | `python3 tests/crowds.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:07 UTC, 14 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/crowds.log) |
| `cutouts` | `python3 bench/cutouts.py --exe target/release/blender-gpu-mcp` | 2026-12-24 20:26 UTC, 4686 s, commit `eb756b63`, [output](../tests/proof/runs/linux-cpu/cutouts.log) |
| `dam_break` | `python3 tests/dam_break.py --picture docs/images/dam-break.svg` | 2026-12-26 05:17 UTC, 644 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/dam_break.log) |
| `destruct` | `python3 tests/destruct.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:07 UTC, 8 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/destruct.log) |
| `destruct_blender` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/destruct_blender.py` | 2026-12-26 05:08 UTC, 103 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/destruct_blender.log) |
| `draft_quality` | `python3 tests/draft_quality.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:08 UTC, 21 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/draft_quality.log) |
| `dragon` | `python3 tests/dragon.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:10 UTC, 117 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/dragon.log) |
| `e2e` | `python3 tests/e2e.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:11 UTC, 139 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/e2e.log) |
| `ecology` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/ecology.py` | 2026-12-26 05:57 UTC, 122 s, commit `1476d752`, [output](../tests/proof/runs/linux-cpu/ecology.log) |
| `ecology_e2e` | `python3 tests/ecology_e2e.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:59 UTC, 21 s, commit `1476d752`, [output](../tests/proof/runs/linux-cpu/ecology_e2e.log) |
| `editable` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/editable.py` | 2026-12-26 05:55 UTC, 59 s, commit `1476d752`, [output](../tests/proof/runs/linux-cpu/editable.log) |
| `editable_e2e` | `python3 tests/editable_e2e.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 06:08 UTC, 374 s, commit `1476d752`, [output](../tests/proof/runs/linux-cpu/editable_e2e.log) |
| `editorial` | `python3 tests/editorial.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:12 UTC, 60 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/editorial.log) |
| `effects_blender` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/effects_blender.py` | 2026-12-26 05:12 UTC, 33 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/effects_blender.log) |
| `engines` | `python3 tests/engines.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:16 UTC, 220 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/engines.log) |
| `exact` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/exact.py` | 2026-12-26 05:12 UTC, 21 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/exact.log) |
| `exact_e2e` | `python3 tests/exact_e2e.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:12 UTC, 18 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/exact_e2e.log) |
| `faults` | `python3 tests/faults.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:14 UTC, 96 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/faults.log) |
| `faults_blender` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/faults_blender.py` | 2026-12-26 02:57 UTC, 5 s, commit `458d488c`, [output](../tests/proof/runs/linux-cpu/faults_blender.log) |
| `film_e2e` | `python3 tests/film_e2e.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-25 11:38 UTC, 245 s, commit `1dbd9737`, [output](../tests/proof/runs/linux-cpu/film_e2e.log) |
| `fluids` | `python3 tests/fluids.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:13 UTC, 4 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/fluids.log) |
| `fluids_blender` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/fluids_blender.py` | 2026-12-26 05:14 UTC, 90 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/fluids_blender.log) |
| `fluidsim_blender` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/fluidsim_blender.py` | 2026-12-26 05:20 UTC, 351 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/fluidsim_blender.log) |
| `footage` | `python3 tests/footage.py target/release/blender-gpu-mcp` | 2026-12-26 05:20 UTC, 348 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/footage.log) |
| `gpu` | `python3 tests/gpu.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:16 UTC, 12 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/gpu.log)<br>2026-12-23 03:59 UTC, 19 s, commit `5cd669f0`, [output](../tests/proof/runs/mac-metal/gpu.log) |
| `handoff` | `python3 tests/handoff.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:18 UTC, 105 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/handoff.log) |
| `hero_e2e` | `python3 tests/hero_e2e.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-25 11:33 UTC, 58 s, commit `1dbd9737`, [output](../tests/proof/runs/linux-cpu/hero_e2e.log) |
| `human_motion` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/human_motion.py` | 2026-12-26 05:18 UTC, 28 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/human_motion.log) |
| `impossible` | `python3 tests/impossible.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:18 UTC, 20 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/impossible.log) |
| `impossible_math` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/impossible_math.py` | 2026-12-26 05:18 UTC, 4 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/impossible_math.log) |
| `interchange` | `python3 tests/interchange.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 06:01 UTC, 56 s, commit `1476d752`, [output](../tests/proof/runs/linux-cpu/interchange.log) |
| `jobs` | `python3 tests/jobs.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:21 UTC, 184 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/jobs.log) |
| `keeps` | `python3 tests/keeps.py run target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:30 UTC, 673 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/keeps.log) |
| `keys_pictures` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/keys_pictures.py` | 2026-12-26 05:20 UTC, 6 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/keys_pictures.log) |
| `kits` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/kits.py` | 2026-12-26 05:56 UTC, 47 s, commit `1476d752`, [output](../tests/proof/runs/linux-cpu/kits.log) |
| `kits_e2e` | `python3 tests/kits_e2e.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:58 UTC, 8 s, commit `1476d752`, [output](../tests/proof/runs/linux-cpu/kits_e2e.log) |
| `layout` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/layout.py` | 2026-12-25 09:57 UTC, 42 s, commit `971c1c9f`, [output](../tests/proof/runs/linux-cpu/layout.log) |
| `layout_e2e` | `python3 tests/layout_e2e.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-25 11:29 UTC, 12 s, commit `8950f2e7`, [output](../tests/proof/runs/linux-cpu/layout_e2e.log) |
| `level_e2e` | `python3 tests/level_e2e.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-25 11:34 UTC, 34 s, commit `1dbd9737`, [output](../tests/proof/runs/linux-cpu/level_e2e.log) |
| `linked` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/linked.py` | 2026-12-26 05:59 UTC, 7 s, commit `1476d752`, [output](../tests/proof/runs/linux-cpu/linked.log) |
| `live` | `python3 tests/live.py target/release/blender-gpu-mcp` | 2026-12-26 05:21 UTC, 3 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/live.log) |
| `live_check` | `python3 tests/live_check.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:58 UTC, 23 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/live_check.log) |
| `live_hands` | `python3 tests/live_hands.py target/release/blender-gpu-mcp` | 2026-12-26 05:45 UTC, 193 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/live_hands.log) |
| `localgen_check` | `python3 tests/localgen_check.py` | 2026-12-26 05:21 UTC, 8 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/localgen_check.log) |
| `localpaint_check` | `python3 tests/localpaint_check.py` | 2026-12-26 05:21 UTC, 1 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/localpaint_check.log) |
| `look` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/look.py` | 2026-12-26 05:21 UTC, 4 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/look.log) |
| `lost_files` | `python3 tests/lost_files.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:21 UTC, 2 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/lost_files.log) |
| `maps` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/maps.py` | 2026-12-26 05:58 UTC, 14 s, commit `1476d752`, [output](../tests/proof/runs/linux-cpu/maps.log) |
| `maps_e2e` | `python3 tests/maps_e2e.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 06:00 UTC, 25 s, commit `1476d752`, [output](../tests/proof/runs/linux-cpu/maps_e2e.log) |
| `matter` | `python3 tests/matter.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:22 UTC, 54 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/matter.log) |
| `matter_blender` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/matter_blender.py` | 2026-12-26 05:24 UTC, 147 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/matter_blender.log) |
| `mcp_conformance` | `python3 tests/mcp_conformance.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:22 UTC, 6 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/mcp_conformance.log) |
| `measured` | `python3 tests/measured.py target/release/blender-gpu-mcp` | 2026-12-26 05:22 UTC, 6 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/measured.log) |
| `micro` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/micro.py` | 2026-12-26 05:24 UTC, 138 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/micro.log) |
| `micro_e2e` | `python3 tests/micro_e2e.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:22 UTC, 8 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/micro_e2e.log) |
| `models` | `python3 bench/models.py --exe target/release/blender-gpu-mcp --selftest` | 2026-12-26 05:04 UTC, 57 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/models.log) |
| `motion` | `python3 tests/motion.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:22 UTC, 9 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/motion.log) |
| `motion_blender` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/motion_blender.py` | 2026-12-26 05:23 UTC, 10 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/motion_blender.log) |
| `motion_math` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/motion_math.py` | 2026-12-26 05:23 UTC, 1 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/motion_math.log) |
| `one_back_blender` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/one_back_blender.py` | 2026-12-26 05:23 UTC, 2 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/one_back_blender.log) |
| `people` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/people.py` | 2026-12-26 05:55 UTC, 314 s, commit `1476d752`, [output](../tests/proof/runs/linux-cpu/people.log) |
| `people_e2e` | `python3 tests/people_e2e.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 06:00 UTC, 38 s, commit `1476d752`, [output](../tests/proof/runs/linux-cpu/people_e2e.log) |
| `picture_e2e` | `python3 tests/picture_e2e.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:25 UTC, 34 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/picture_e2e.log) |
| `plain_edits` | `python3 tests/plain_edits.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:25 UTC, 4 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/plain_edits.log) |
| `plants` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/plants.py` | 2026-12-26 05:49 UTC, 503 s, commit `1476d752`, [output](../tests/proof/runs/linux-cpu/plants.log) |
| `playback_blender` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/playback_blender.py` | 2026-12-26 06:00 UTC, 6 s, commit `1476d752`, [output](../tests/proof/runs/linux-cpu/playback_blender.log) |
| `precise_check` | `python3 tests/precise_check.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:25 UTC, 2 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/precise_check.log) |
| `real_footage` | `python3 tests/real_footage.py target/release/blender-gpu-mcp` | 2026-12-26 05:29 UTC, 233 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/real_footage.log) |
| `receipts` | `python3 tests/receipts.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:29 UTC, 4 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/receipts.log) |
| `release_gate` | `python3 tests/release_gate.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:59 UTC, 16 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/release_gate.log) |
| `rig_blender` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/rig_blender.py` | 2026-12-26 06:01 UTC, 24 s, commit `1476d752`, [output](../tests/proof/runs/linux-cpu/rig_blender.log) |
| `rigging` | `python3 tests/rigging.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:29 UTC, 8 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/rigging.log) |
| `rigid_check` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/rigid_check.py` | 2026-12-26 05:30 UTC, 55 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/rigid_check.log) |
| `routes` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/routes.py` | 2026-12-26 05:58 UTC, 85 s, commit `1476d752`, [output](../tests/proof/runs/linux-cpu/routes.log) |
| `routes_e2e` | `python3 tests/routes_e2e.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:59 UTC, 42 s, commit `1476d752`, [output](../tests/proof/runs/linux-cpu/routes_e2e.log) |
| `safety` | `python3 tests/safety.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:30 UTC, 10 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/safety.log)<br>2026-12-23 04:00 UTC, 4 s, commit `5cd669f0`, [output](../tests/proof/runs/mac-metal/safety.log) |
| `same_picture_blender` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/same_picture_blender.py` | 2026-12-26 05:30 UTC, 43 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/same_picture_blender.log) |
| `scale_blender` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/scale_blender.py` | 2026-12-26 05:30 UTC, 7 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/scale_blender.log) |
| `scene_check` | `python3 tests/scene_check.py target/release/blender-gpu-mcp` | 2026-12-26 05:30 UTC, 3 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/scene_check.log) |
| `scene_state` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/scene_state.py` | 2026-12-26 06:00 UTC, 2 s, commit `1476d752`, [output](../tests/proof/runs/linux-cpu/scene_state.log) |
| `sculpt_precision` | `python3 tests/sculpt_precision.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:30 UTC, 3 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/sculpt_precision.log) |
| `session_check` | `python3 tests/session_check.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:30 UTC, 22 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/session_check.log)<br>2026-12-23 04:00 UTC, 16 s, commit `5cd669f0`, [output](../tests/proof/runs/mac-metal/session_check.log) |
| `space_blender` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/space_blender.py` | 2026-12-26 05:30 UTC, 2 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/space_blender.log) |
| `space_e2e` | `python3 tests/space_e2e.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:31 UTC, 64 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/space_e2e.log) |
| `studio_publish` | `python3 tests/studio_publish.py target/release/blender-gpu-mcp "$(mktemp -d)"/publish` | 2026-12-26 05:31 UTC, 6 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/studio_publish.log) |
| `style` | `python3 tests/style.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:35 UTC, 281 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/style.log) |
| `style_calibrate` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/style_calibrate.py` | 2026-12-26 05:33 UTC, 150 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/style_calibrate.log) |
| `style_math` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/style_math.py` | 2026-12-26 05:31 UTC, 4 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/style_math.log) |
| `style_state` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/style_state.py` | 2026-12-26 05:31 UTC, 38 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/style_state.log) |
| `surface` | `python3 tests/surface.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:34 UTC, 149 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/surface.log) |
| `surface_math` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/surface_math.py` | 2026-12-26 05:32 UTC, 3 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/surface_math.log) |
| `together` | `python3 tests/together.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:34 UTC, 134 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/together.log) |
| `tool_cards` | `python3 tests/tool_cards.py target/release/blender-gpu-mcp` | 2026-12-26 08:08 UTC, 5 s, commit `e550dc5e`, [output](../tests/proof/runs/linux-cpu/tool_cards.log) |
| `traffic` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/traffic.py` | 2026-12-26 05:58 UTC, 37 s, commit `1476d752`, [output](../tests/proof/runs/linux-cpu/traffic.log) |
| `traffic_e2e` | `python3 tests/traffic_e2e.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:59 UTC, 25 s, commit `1476d752`, [output](../tests/proof/runs/linux-cpu/traffic_e2e.log) |
| `undo` | `python3 tests/undo.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-25 11:31 UTC, 115 s, commit `8950f2e7`, [output](../tests/proof/runs/linux-cpu/undo.log) |
| `undo_opened` | `python3 tests/undo_opened.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:58 UTC, 7 s, commit `1476d752`, [output](../tests/proof/runs/linux-cpu/undo_opened.log) |
| `vehicles_blender` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/vehicles_blender.py` | 2026-12-26 05:34 UTC, 17 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/vehicles_blender.log) |
| `video_features` | `python3 tests/video_features.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:41 UTC, 403 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/video_features.log) |
| `views` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/views.py` | 2026-12-26 05:35 UTC, 33 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/views.log) |
| `views_e2e` | `python3 tests/views_e2e.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:36 UTC, 69 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/views_e2e.log) |
| `water` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/water.py` | 2026-12-26 05:58 UTC, 38 s, commit `1476d752`, [output](../tests/proof/runs/linux-cpu/water.log) |
| `water_e2e` | `python3 tests/water_e2e.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 06:00 UTC, 47 s, commit `1476d752`, [output](../tests/proof/runs/linux-cpu/water_e2e.log) |
| `water_looks` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/water_looks.py` | 2026-12-26 05:37 UTC, 36 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/water_looks.log) |
| `weather` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/weather.py` | 2026-12-26 05:54 UTC, 221 s, commit `1476d752`, [output](../tests/proof/runs/linux-cpu/weather.log) |
| `workspaces` | `python3 tests/workspaces.py target/release/blender-gpu-mcp` | 2026-12-26 05:41 UTC, 249 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/workspaces.log) |
| `world_same` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/world_same.py` | 2026-12-26 05:55 UTC, 827 s, commit `1476d752`, [output](../tests/proof/runs/linux-cpu/world_same.log) |
| `world_styles` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/world_styles.py` | 2026-12-26 05:50 UTC, 548 s, commit `1476d752`, [output](../tests/proof/runs/linux-cpu/world_styles.log) |
| `world_styles_e2e` | `python3 tests/world_styles_e2e.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:58 UTC, 18 s, commit `1476d752`, [output](../tests/proof/runs/linux-cpu/world_styles_e2e.log) |
| `worlds` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/worlds.py` | 2026-12-26 03:01 UTC, 221 s, commit `458d488c`, [output](../tests/proof/runs/linux-cpu/worlds.log) |
| `worlds_e2e` | `python3 tests/worlds_e2e.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-26 05:38 UTC, 10 s, commit `18074c8c`, [output](../tests/proof/runs/linux-cpu/worlds_e2e.log) |
