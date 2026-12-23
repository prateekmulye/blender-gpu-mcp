# Proof: every claim, what it measured, and how to repeat it

This page is written by `python3 scripts/proof.py page` from recorded runs. Nobody types the numbers in, and
`scripts/check.sh` fails when this page says anything the records do not.

**292 of 326 claims have a recorded run.** [What is not proven](#what-is-not-proven) comes first, then the claims.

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

- **Blender's own window and live mode.** All runs used Blender without a window. Live mode has a test for the connection, not for a long working session.
- **Macs and graphics chips.** Every record so far is from Linux on a processor. Windows builds from the same code and has never been tried.
- **Other professional programs.** USD, Alembic, EXR and LUT files are read back with OpenUSD, OpenImageIO and OpenColorIO, not opened in Maya, Houdini, Nuke, Resolve or Unreal. Godot has not been tried.
- **Paid AI video models.** The handoff pack and the check of what comes back are tested with plates made by the test. No clip from a paid model has been through it.
- **Taste.** A test can say that a walk follows measured people or that a style matches a reference. It cannot say that a picture is good.
- **A camera solved from tracked footage has under 3 pixels of error.** No recorded run yet: `python3 scripts/proof.py run e2e`.
- **Picture and sound of an exported edit line up on the exact frame.** No recorded run yet: `python3 scripts/proof.py run e2e`.
- **A sculpted head becomes a low-poly copy within its triangle budget.** No recorded run yet: `python3 scripts/proof.py run e2e`.
- **A baked normal map travels in the GLB.** No recorded run yet: `python3 scripts/proof.py run e2e`.
- **A failed mesh edit leaves the mesh as it was.** No recorded run yet: `python3 scripts/proof.py run e2e`.
- **Texel density is even across objects after unwrapping.** No recorded run yet: `python3 scripts/proof.py run e2e`.
- **The tool counts and list sizes on these pages are the server's own.** No recorded run yet: `python3 scripts/proof.py run counts`.
- **Cycles renders on the graphics chip: Metal on Apple Silicon, OptiX, CUDA, HIP or oneAPI elsewhere.** Needs a computer with a supported graphics chip: `python3 scripts/proof.py run gpu`.
- **A 1280x720 Cycles picture with 128 samples takes under a minute on the graphics chip.** Needs a computer with a supported graphics chip: `python3 scripts/proof.py run gpu`.
- **The graphics chip and the processor render the same picture, within 3 of 255 on average.** Needs a computer with a supported graphics chip: `python3 scripts/proof.py run gpu`.
- **The same seed and arguments give exactly the same terrain, for every preset.** No recorded run yet: `python3 scripts/proof.py run worlds`.
- **Eroded land drains: water has a way down from every point of the terrain.** No recorded run yet: `python3 scripts/proof.py run worlds`.
- **Eroded valleys follow Flint's law, as real rivers do: slope falls with drainage area to a power between -0.35 and -0.65.** No recorded run yet: `python3 scripts/proof.py run worlds`.
- **Rain erosion accounts for all the soil it moves.** No recorded run yet: `python3 scripts/proof.py run worlds`.
- **Rockslides keep the soil and leave under 0.5 percent of the ground more than 3 percent steeper than talus_deg.** No recorded run yet: `python3 scripts/proof.py run worlds`.
- **A river's water surface never runs uphill.** No recorded run yet: `python3 scripts/proof.py run worlds`.
- **A saved heightmap comes back within one step of 16 bits.** No recorded run yet: `python3 scripts/proof.py run worlds`.
- **Terrain tiles meet without cracks at the same level, and skirts cover the gaps between levels.** No recorded run yet: `python3 scripts/proof.py run worlds`.
- **A road never climbs faster than max_grade (within 0.1 percentage points).** No recorded run yet: `python3 scripts/proof.py run worlds`.
- **The ground never pokes through a road.** No recorded run yet: `python3 scripts/proof.py run worlds`.
- **route moves less than half the soil of a straight road over the same mountains.** No recorded run yet: `python3 scripts/proof.py run worlds`.
- **City buildings never overlap.** No recorded run yet: `python3 scripts/proof.py run worlds`.
- **Every city street can be reached from every other.** No recorded run yet: `python3 scripts/proof.py run worlds`.
- **Scattered instances stand on the surface and obey the distance rules.** No recorded run yet: `python3 scripts/proof.py run worlds`.
- **min_distance holds for every pair and packs to at least 0.57 (the closest possible is about 0.70 at random).** No recorded run yet: `python3 scripts/proof.py run worlds`.
- **count places exactly the number asked for.** No recorded run yet: `python3 scripts/proof.py run worlds`.
- **Level of detail follows the live camera, and world_report matches what Blender draws.** No recorded run yet: `python3 scripts/proof.py run worlds`.
- **At its switch distance a simpler level strays from the full shape by no more than one pixel.** No recorded run yet: `python3 scripts/proof.py run worlds`.
- **camera_cull never drops an instance whose origin is in view.** No recorded run yet: `python3 scripts/proof.py run worlds`.
- **One layer holds a million instances with under a million stored triangles.** No recorded run yet: `python3 scripts/proof.py run worlds`.
- **With a million trees, level of detail cuts the triangles to draw to under a tenth.** No recorded run yet: `python3 scripts/proof.py run worlds`.
- **A refused call leaves the scene as it was.** No recorded run yet: `python3 scripts/proof.py run worlds`.
- **One layer can hold 5 million instances.** No recorded run yet: `python3 scripts/proof.py run worlds`.
- **One city can hold more than 50,000 buildings.** No recorded run yet: `python3 scripts/proof.py run worlds`.

## Where the runs were made

- **linux-cpu**: Linux, Ubuntu 24.04.5 LTS, Intel(R) Xeon(R) Processor @ 2.10GHz, 4 cores, Cycles on CPU, Blender 5.3.0. 44 tests, 69 minutes in total.

<a id="core"></a>

## Everyday work

| Claim | Measured | Test |
|---|---|---|
| <a id="core-a-camera-solved-from-tracked-footage-has-under-3"></a>A camera solved from tracked footage has under 3 pixels of error | **no record yet** | [`e2e`](../tests/e2e.py#L892) |
| <a id="core-picture-and-sound-of-an-exported-edit-line-up"></a>Picture and sound of an exported edit line up on the exact frame | **no record yet** | [`e2e`](../tests/e2e.py#L978) |
| <a id="core-a-sculpted-head-becomes-a-low-poly-copy-within"></a>A sculpted head becomes a low-poly copy within its triangle budget | **no record yet** | [`e2e`](../tests/e2e.py#L350) |
| <a id="core-a-baked-normal-map-travels-in-the-glb"></a>A baked normal map travels in the GLB | **no record yet** | [`e2e`](../tests/e2e.py#L360) |
| <a id="core-a-failed-mesh-edit-leaves-the-mesh-as-it"></a>A failed mesh edit leaves the mesh as it was | **no record yet** | [`e2e`](../tests/e2e.py#L637) |
| <a id="core-texel-density-is-even-across-objects-after-unwrapping"></a>Texel density is even across objects after unwrapping | **no record yet** | [`e2e`](../tests/e2e.py#L656) |
| <a id="core-the-tool-counts-and-list-sizes-on-these-pages"></a>The tool counts and list sizes on these pages are the server's own | **no record yet** | [`counts`](../scripts/counts.py#L62) |
| <a id="core-after-blender-crashes-the-next-call-brings-the-scene"></a>After Blender crashes, the next call brings the scene back | holds | [`session_check`](../tests/session_check.py#L91) |

<a id="safety"></a>

## Safety

| Claim | Measured | Test |
|---|---|---|
| <a id="safety-no-tool-reads-or-writes-outside-the-workspace-folder"></a>No tool reads or writes outside the workspace folder: parent folders, absolute paths, links and Windows paths are all refused | 228 escape attempts refused (limit: at least 100) | [`safety`](../tests/safety.py#L129) |
| <a id="safety-after-all-those-attempts-the-files-outside-the-workspace"></a>After all those attempts, the files outside the workspace are unchanged | holds | [`safety`](../tests/safety.py#L130) |
| <a id="safety-the-server-and-blender-hold-no-connection-to-anything"></a>The server and Blender hold no connection to anything but this computer | holds | [`safety`](../tests/safety.py#L141) |
| <a id="safety-blender-s-port-answers-nobody-without-the-token-and"></a>Blender's port answers nobody without the token, and the session survives the attempt | holds | [`safety`](../tests/safety.py#L155) |
| <a id="safety-no-tool-runs-a-script"></a>No tool runs a script | holds | [`safety`](../tests/safety.py#L161) |
| <a id="safety-operators-that-run-scripts-open-files-change-preferences-or"></a>Operators that run scripts, open files, change preferences or open web pages are refused | holds | [`safety`](../tests/safety.py#L170) |
| <a id="safety-the-http-server-refuses-a-wrong-token"></a>The HTTP server refuses a wrong token | 401 | [`session_check`](../tests/session_check.py#L225) |

<a id="engines"></a>

## Game engines

| Claim | Measured | Test |
|---|---|---|
| <a id="engines-exported-glb-files-pass-the-khronos-gltf-validator-without"></a>Exported GLB files pass the Khronos glTF Validator without an error | 0 | [`engines`](../tests/engines.py#L43) |
| <a id="engines-exported-glb-files-need-no-extension"></a>Exported GLB files need no extension | 0 | [`engines`](../tests/engines.py#L44) |
| <a id="engines-five-exports-load-in-three-js-with-their-skins"></a>Five exports load in three.js, with their skins, clips and morph targets | 5 of 5 | [`engines`](../tests/engines.py#L40) |
| <a id="engines-sprite-atlases-load-in-phaser"></a>Sprite atlases load in Phaser | 5 | [`engines`](../tests/engines.py#L41) |
| <a id="engines-the-same-five-exports-load-in-bevy"></a>The same five exports load in Bevy | 5 of 5 | [`engines`](../tests/engines.py#L42) |
| <a id="engines-the-engine-check-notices-a-model-that-does-not"></a>The engine check notices a model that does not load | holds | [`engines`](../tests/engines.py#L46) |

<a id="gpu"></a>

## Graphics chip

| Claim | Measured | Test |
|---|---|---|
| <a id="gpu-cycles-renders-on-the-device-that-gpu-info-names"></a>Cycles renders on the device that gpu_info names | holds | [`gpu`](../tests/gpu.py#L74) |
| <a id="gpu-without-a-gpu-the-server-says-that-it-uses"></a>Without a GPU the server says that it uses the CPU, and still renders | holds | [`gpu`](../tests/gpu.py#L85) |
| <a id="gpu-cycles-renders-on-the-graphics-chip-metal-on-apple"></a>Cycles renders on the graphics chip: Metal on Apple Silicon, OptiX, CUDA, HIP or oneAPI elsewhere | **no record yet** | [`gpu`](../tests/gpu.py#L77) |
| <a id="gpu-a-1280x720-cycles-picture-with-128-samples-takes-under"></a>A 1280x720 Cycles picture with 128 samples takes under a minute on the graphics chip | **no record yet** | [`gpu`](../tests/gpu.py#L78) |
| <a id="gpu-the-graphics-chip-and-the-processor-render-the-same"></a>The graphics chip and the processor render the same picture, within 3 of 255 on average | **no record yet** | [`gpu`](../tests/gpu.py#L82) |

<a id="any-model"></a>

## Works with small models

| Claim | Measured | Test |
|---|---|---|
| <a id="any-model-a-small-model-can-start-with-six-tools-and"></a>A small model can start with six tools and still reach all the others | holds | [`cargo`](../tests/catalog.rs#L179) |
| <a id="any-model-find-tools-finds-the-right-tool-from-plain-words"></a>find_tools finds the right tool from plain words it was not tuned on | tune requests, right tool in the first five: 0.961, limit 0.9 held_out requests, right tool in the first five: 0.760, limit 0.75 | [`cargo`](../src/find.rs#L366) |
| <a id="any-model-slips-in-arguments-are-fixed-only-when-nothing-is"></a>Slips in arguments are fixed only when nothing is guessed, and the reply says so | holds | [`cargo`](../src/repair.rs#L446) |
| <a id="any-model-valid-arguments-are-never-changed"></a>Valid arguments are never changed | holds | [`cargo`](../src/repair.rs#L377) |
| <a id="any-model-any-mcp-client-can-read-the-skills-and-roles"></a>Any MCP client can read the skills and roles, not only Claude Code | holds | [`cargo`](../tests/catalog.rs#L243) |
| <a id="any-model-scene-check-measures-how-much-of-the-picture-an"></a>scene_check measures how much of the picture an object fills | 0 (limit: at most 1) | [`scene_check`](../tests/scene_check.py#L53) |
| <a id="any-model-scene-check-names-what-hides-an-object"></a>scene_check names what hides an object | "Box is 53% hidden behind Wall" | [`scene_check`](../tests/scene_check.py#L70) |
| <a id="any-model-scene-check-changes-nothing-in-the-scene"></a>scene_check changes nothing in the scene | holds | [`scene_check`](../tests/scene_check.py#L111) |
| <a id="any-model-standing-an-object-on-another-is-exact-on-flat"></a>Standing an object on another is exact, on flat, turned and curved tops | 0.0007 (limit: at most 0.02) | [`scene_check`](../tests/scene_check.py#L143) |
| <a id="any-model-one-refusal-names-every-problem-in-the-arguments"></a>One refusal names every problem in the arguments | holds | [`cargo`](../src/repair.rs#L426) |
| <a id="any-model-deleting-joints-and-bodies-from-a-played-simulation-does"></a>Deleting joints and bodies from a played simulation does not crash Blender | -0.995 (limit: under 3) | [`measured`](../tests/measured.py#L77) |
| <a id="any-model-a-measurement-right-after-a-move-sees-the-move"></a>A measurement right after a move sees the move | holds | [`scene_check`](../tests/scene_check.py#L117) |
| <a id="any-model-each-benchmark-job-accepts-a-correct-answer-and-rejects"></a>Each benchmark job accepts a correct answer and rejects doing nothing | holds | [`models`](../bench/models.py#L381) |
| <a id="any-model-a-loop-cut-goes-all-the-way-around-from"></a>A loop cut goes all the way around from one picked edge | 14 | [`workspaces`](../tests/workspaces/02_modeling.py#L68) |
| <a id="any-model-a-follow-path-constraint-moves-the-object-as-soon"></a>A Follow Path constraint moves the object as soon as it is added | 0 (limit: at most 0.05) | [`workspaces`](../tests/workspaces/07_animation.py#L165) |
| <a id="any-model-a-mask-can-be-edited-without-any-footage-loaded"></a>A mask can be edited without any footage loaded | [0.3, 0.2] (must not be [0.2, 0.2]) | [`workspaces`](../tests/workspaces/15_masking.py#L19) |
| <a id="any-model-every-toolbar-button-and-brush-type-of-blender-5"></a>Every toolbar button and brush type of Blender 5.3 is on the coverage map, as proven, in a pull request or missing | holds | [`coverage`](../scripts/coverage.py#L60) |
| <a id="any-model-picking-edges-by-area-picks-edges"></a>Picking edges by area picks edges | 24 | [`workspaces`](../tests/workspaces/02_modeling.py#L123) |

<a id="precision"></a>

## Precision modeling

| Claim | Measured | Test |
|---|---|---|
| <a id="precision-a-part-from-the-precision-kernel-is-watertight-and"></a>A part from the precision kernel is watertight and has the volume and bores its drawing asks for | 5 | [`precise_check`](../tests/precise_check.py#L74) |
| <a id="precision-a-part-exports-to-step-glb-and-3mf-without"></a>A part exports to STEP, GLB and 3MF without Blender | holds | [`precise_check`](../tests/precise_check.py#L78) |
| <a id="precision-a-placed-part-arrives-in-blender-watertight-with-outward"></a>A placed part arrives in Blender watertight, with outward normals | 0 | [`precise_check`](../tests/precise_check.py#L86) |
| <a id="precision-placing-an-edited-part-again-keeps-one-object-and"></a>Placing an edited part again keeps one object and its material | holds | [`precise_check`](../tests/precise_check.py#L94) |
| <a id="precision-a-sculpt-micro-edit-moves-the-surface-by-50"></a>A sculpt micro-edit moves the surface by 50 micrometres, to the nanometre | 50,000 | [`sculpt_precision`](../tests/sculpt_precision.py#L67) |
| <a id="precision-a-dry-run-or-a-refused-micro-edit-changes"></a>A dry run or a refused micro-edit changes nothing | holds | [`sculpt_precision`](../tests/sculpt_precision.py#L51) |
| <a id="precision-a-flange-with-five-holes-is-built-faster-than"></a>A flange with five holes is built faster than with Blender's own booleans | 51.2 (limit: under 59.1) | [`precise_check`](../tests/precise_check.py#L117) |
| <a id="precision-the-same-script-gives-the-same-glb-byte-for"></a>The same script gives the same GLB, byte for byte | holds | [`precise_check`](../tests/precise_check.py#L126) |

<a id="handoff"></a>

## AI video handoff

| Claim | Measured | Test |
|---|---|---|
| <a id="handoff-a-faithful-plate-keeps-over-80-of-the-previs"></a>A faithful plate keeps over 80% of the previs structure and passes the continuity check | 0.945 (limit: over 0.8) | [`handoff`](../tests/handoff.py#L146) |
| <a id="handoff-the-same-set-filmed-from-another-camera-is-caught"></a>The same set filmed from another camera is caught | 26.9% of the structure kept (limit: under 50) | [`handoff`](../tests/handoff.py#L155) |
| <a id="handoff-every-file-in-a-handoff-pack-matches-its-checksum"></a>Every file in a handoff pack matches its checksum | holds | [`handoff`](../tests/handoff.py#L120) |
| <a id="handoff-the-camera-s-focal-length-in-pixels-is-exact"></a>The camera's focal length in pixels is exact | 0.000033 (limit: under 0.01) | [`handoff`](../tests/handoff.py#L127) |

<a id="together"></a>

## Everything in one scene

| Claim | Measured | Test |
|---|---|---|
| <a id="together-an-impossible-triangle-still-holds-in-a-full-scene"></a>An impossible triangle still holds in a full scene, on every frame of a camera move | 72; 0.0001 (limit: under 0.05) | [`together`](../tests/together.py#L129) |
| <a id="together-48-people-pass-a-wall-and-a-ring-with"></a>48 people pass a wall and a ring with no contact on any frame, with every other toolset in the scene | 48; 0 | [`together`](../tests/together.py#L131) |
| <a id="together-a-material-set-on-a-wall-before-it-breaks"></a>A material set on a wall before it breaks does not stop it breaking, and its bonds tear at the strike | 285 (limit: over 20); 24 (limit: at least 23) | [`together`](../tests/together.py#L88) |
| <a id="together-a-town-in-the-same-scene-does-not-change"></a>A town in the same scene does not change what the micro tools measure | holds | [`together`](../tests/together.py#L140) |
| <a id="together-the-same-scene-gives-the-same-measurements-after-the"></a>The same scene gives the same measurements after the server and Blender restart | holds | [`together`](../tests/together.py#L169) |

<a id="impossible"></a>

## Impossible geometry

| Claim | Measured | Test |
|---|---|---|
| <a id="impossible-an-impossible-object-holds-to-a-hundredth-of-a"></a>An impossible object holds to a hundredth of a pixel from its camera, and the check notices when the camera leaves | 0.0001 px (limit: under 0.01) | [`impossible`](../tests/impossible.py#L106) |
| <a id="impossible-the-picture-is-the-same-wherever-the-hidden-join"></a>The picture is the same wherever the hidden join is | 0 (limit: under 0.005) | [`impossible`](../tests/impossible.py#L191) |
| <a id="impossible-the-join-can-be-sent-to-a-chosen-beam"></a>The join can be sent to a chosen beam | 1; 0 (limit: under 0.002) | [`impossible`](../tests/impossible.py#L122) |
| <a id="impossible-a-moving-camera-is-solved-again-on-every-frame"></a>A moving camera is solved again on every frame | 24; 0.0001 (limit: under 0.01) | [`impossible`](../tests/impossible.py#L204) |
| <a id="impossible-a-ball-climbs-the-endless-stairs-on-every-step"></a>A ball climbs the endless stairs on every step | 2 (limit: at least 1) | [`impossible`](../tests/impossible.py#L163) |
| <a id="impossible-one-solid-shows-a-circle-to-the-camera-and"></a>One solid shows a circle to the camera and another shape in the mirror | 0 (limit: under 0.0001); 0.214 (limit: over 0.05) | [`impossible`](../tests/impossible.py#L214) |
| <a id="impossible-the-120-cell-has-its-600-corners-and-1200"></a>The 120-cell has its 600 corners and 1200 edges | holds | [`impossible`](../tests/impossible.py#L244) |
| <a id="impossible-the-slices-of-a-4d-shape-add-up-to"></a>The slices of a 4D shape add up to its textbook content | 0 (limit: under 0.0001); 8 | [`impossible`](../tests/impossible.py#L258) |
| <a id="impossible-each-slice-of-a-time-solid-is-the-actor"></a>Each slice of a time solid is the actor at that moment | 0 (limit: under 0.00001); 12 | [`impossible`](../tests/impossible.py#L273) |
| <a id="impossible-the-sphere-turns-inside-out-without-a-crease"></a>The sphere turns inside out without a crease | 0.0115 (limit: over 0.001); 0 (limit: under 0.001) | [`impossible`](../tests/impossible.py#L249) |
| <a id="impossible-the-catenoid-bends-into-the-helicoid-with-no-stretch"></a>The catenoid bends into the helicoid with no stretch | 0.0001 (limit: under 0.002) | [`impossible`](../tests/impossible.py#L251) |
| <a id="impossible-the-view-through-a-portal-is-the-view-a"></a>The view through a portal is the view a camera would have on the other side | 0 (limit: under 0.02) | [`impossible`](../tests/impossible.py#L298) |
| <a id="impossible-a-handoff-pack-warns-when-depth-or-edges-would"></a>A handoff pack warns when depth or edges would reveal an impossible object | holds | [`impossible`](../tests/impossible.py#L139) |

<a id="motion"></a>

## Character motion

| Claim | Measured | Test |
|---|---|---|
| <a id="motion-imported-bvh-joints-land-within-2-mm-of-the"></a>Imported BVH joints land within 2 mm of the file's own skeleton math | 0.000032 (limit: under 0.002) | [`motion_blender`](../tests/motion_blender.py#L195) |
| <a id="motion-bvh-units-and-up-axis-are-worked-out-from"></a>BVH units and up axis are worked out from the skeleton | holds | [`motion_blender`](../tests/motion_blender.py#L226) |
| <a id="motion-damaged-motion-files-are-refused-and-the-scene-is"></a>Damaged motion files are refused and the scene is left as it was | holds | [`motion_blender`](../tests/motion_blender.py#L174) |
| <a id="motion-an-fbx-walk-survives-export-and-import-within-1"></a>An FBX walk survives export and import within 1 mm | 0.0000014 (limit: under 0.001) | [`motion_blender`](../tests/motion_blender.py#L259) |
| <a id="motion-limb-directions-survive-a-t-pose-to-a-pose"></a>Limb directions survive a T-pose to A-pose retarget within 0.3 degrees | 0.00027 (limit: under 0.3) | [`motion_blender`](../tests/motion_blender.py#L278) |
| <a id="motion-mixamo-rigify-vrm-3ds-max-and-smpl-bone-names"></a>Mixamo, Rigify, VRM, 3ds Max and SMPL bone names are recognised | holds | [`motion_blender`](../tests/motion_blender.py#L356) |
| <a id="motion-cmu-bone-names-are-recognised-stub-joints-included"></a>CMU bone names are recognised, stub joints included | holds | [`motion_blender`](../tests/motion_blender.py#L385) |
| <a id="motion-planted-feet-stay-within-1-mm-over-a-full"></a>Planted feet stay within 1 mm over a full cycle in five styles on two rigs | 0.238 mm (limit: under 1) | [`motion_blender`](../tests/motion_blender.py#L408) |
| <a id="motion-foot-lock-takes-2-cm-of-added-skating-down"></a>Foot lock takes 2 cm of added skating down to under 1 mm | 0.00000018 (limit: under 0.001) | [`motion_blender`](../tests/motion_blender.py#L448) |
| <a id="motion-loop-auto-finds-the-step-cycle-in-a-longer"></a>Loop auto finds the step cycle in a longer take | 0 (limit: under 2) | [`motion_blender`](../tests/motion_blender.py#L476) |
| <a id="motion-a-repeated-in-place-walk-travels-without-skating-through"></a>A repeated in-place walk travels without skating, through the seams | 0.00000053 (limit: under 0.001) | [`motion_blender`](../tests/motion_blender.py#L509) |
| <a id="motion-the-mouth-opens-widest-on-ah-and-closes-between"></a>The mouth opens widest on 'ah' and closes between sounds | holds | [`motion_blender`](../tests/motion_blender.py#L542) |
| <a id="motion-at-least-80-of-synthesized-words-not-used-for"></a>At least 80% of synthesized words not used for tuning get the right main mouth shape (54 of 60 measured) | 0.9 (limit: at least 0.8) | [`motion_blender`](../tests/motion_blender.py#L640) |
| <a id="motion-existing-arkit-style-shape-keys-are-found-others-can"></a>Existing ARKit-style shape keys are found, others can be mapped | holds | [`motion_blender`](../tests/motion_blender.py#L601) |
| <a id="motion-a-walking-talking-character-exports-to-glb-with-its"></a>A walking, talking character exports to GLB with its skin, face shapes and clips | holds | [`motion`](../tests/motion.py#L158) |
| <a id="motion-knees-only-bend-forward-in-every-generated-gait"></a>Knees only bend forward, in every generated gait | -0.0211 (limit: under 0.001) | [`motion_blender`](../tests/motion_blender.py#L430) |
| <a id="motion-hip-knee-and-ankle-follow-published-curves-of-walking"></a>Hip, knee and ankle follow published curves of walking and running people within 9 degrees rms | 7.72 degrees (limit: under 9) | [`human_motion`](../tests/human_motion.py#L60) |
| <a id="motion-the-ground-pushes-a-generated-walk-between-half-and"></a>The ground pushes a generated walk between half and 1.6 times body weight, as under people | 1.21 (limit: over 1.05); 1.33 (limit: under 1.6) | [`human_motion`](../tests/human_motion.py#L67) |
| <a id="motion-a-generated-run-leaves-the-ground-and-the-ground"></a>A generated run leaves the ground, and the ground never pulls it down | 0.311 (limit: over 0.1) | [`human_motion`](../tests/human_motion.py#L72) |
| <a id="motion-chest-turns-against-the-hips-by-a-measured-human"></a>Chest turns against the hips by a measured human amount | 14.7 (limit: over 8); 14.7 (limit: under 20) | [`human_motion`](../tests/human_motion.py#L113) |
| <a id="motion-arms-swing-against-the-legs"></a>Arms swing against the legs | -0.931 (limit: under -0.8) | [`human_motion`](../tests/human_motion.py#L108) |
| <a id="motion-a-load-on-the-back-leans-the-body-forward"></a>A load on the back leans the body forward | 20.1 (limit: over 5.68) | [`human_motion`](../tests/human_motion.py#L142) |
| <a id="motion-a-walk-along-a-path-shifts-the-weight-before"></a>A walk along a path shifts the weight before the first foot lifts | 0.0262 (limit: over 0.02); 0.0262 (limit: under 0.15) | [`human_motion`](../tests/human_motion.py#L156) |
| <a id="motion-the-head-turns-into-a-corner-before-the-body"></a>The head turns into a corner before the body | 23 (limit: at least 4); 23 (limit: at most 40) | [`human_motion`](../tests/human_motion.py#L168) |
| <a id="motion-eyes-hold-a-target-within-one-degree"></a>Eyes hold a target within one degree | 0.854 (limit: under 1) | [`human_motion`](../tests/human_motion.py#L217) |
| <a id="motion-eyes-arrive-before-the-head"></a>Eyes arrive before the head | 11 (limit: over 8) | [`human_motion`](../tests/human_motion.py#L223) |
| <a id="motion-blinks-come-at-a-human-rate-and-last-0"></a>Blinks come at a human rate and last 0.1 to 0.3 seconds | holds | [`human_motion`](../tests/human_motion.py#L251) |
| <a id="motion-no-part-of-the-skin-goes-more-than-about"></a>No part of the skin goes more than about a centimeter into the floor in walks, runs, sneaking and tired steps | -0.00000019 (limit: over -0.012) | [`human_motion`](../tests/human_motion.py#L89) |

<a id="crowds"></a>

## Crowds

| Claim | Measured | Test |
|---|---|---|
| <a id="crowds-hooves-hold-the-ground-within-0-1-mm-in"></a>Hooves hold the ground within 0.1 mm in walk, trot and gallop | 0.00000036 (limit: under 0.0001) | [`crowd_blender`](../tests/crowd_blender.py#L146) |
| <a id="crowds-wings-beat-up-and-down-fish-tails-side-to"></a>Wings beat up and down, fish tails side to side, and the clips loop | 2 | [`crowd_blender`](../tests/crowd_blender.py#L161) |
| <a id="crowds-pose-copies-are-the-character-exactly-as-blender-shows"></a>Pose copies are the character exactly as Blender shows it | 0.0000005 (limit: under 0.00001) | [`crowd_blender`](../tests/crowd_blender.py#L188) |
| <a id="crowds-thinned-copies-stay-within-1-cm-of-the-full"></a>Thinned copies stay within 1 cm of the full body | 0.00021 (limit: under 0.01) | [`crowd_blender`](../tests/crowd_blender.py#L200) |
| <a id="crowds-crowd-cast-leaves-the-originals-and-the-scene-as"></a>crowd_cast leaves the originals and the scene as they were | holds | [`crowd_blender`](../tests/crowd_blender.py#L174) |
| <a id="crowds-in-a-street-of-70-people-a-fleeing-herd"></a>In a street of 70 people, a fleeing herd and a flock, whole bodies never cut into each other | 0 contacts | [`crowd_blender`](../tests/crowd_blender.py#L229) |
| <a id="crowds-nobody-walks-through-an-obstacle"></a>Nobody walks through an obstacle | holds | [`crowd_blender`](../tests/crowd_blender.py#L236) |
| <a id="crowds-two-opposite-streams-get-past-each-other"></a>Two opposite streams get past each other | 8.12 (limit: over 8) | [`crowd_blender`](../tests/crowd_blender.py#L242) |
| <a id="crowds-planted-feet-of-crowd-copies-move-about-a-centimeter"></a>Planted feet of crowd copies move about a centimeter a frame at most in the median | 0.00973 (limit: under 0.012) | [`crowd_blender`](../tests/crowd_blender.py#L257) |
| <a id="crowds-nobody-jumps-or-snaps-when-changing-gait"></a>Nobody jumps or snaps when changing gait | 0.365 (limit: under 0.4) | [`crowd_blender`](../tests/crowd_blender.py#L281) |
| <a id="crowds-people-do-not-walk-in-step"></a>People do not walk in step | 48 (limit: over 45) | [`crowd_blender`](../tests/crowd_blender.py#L295) |
| <a id="crowds-any-frame-renders-alone-with-the-same-result"></a>Any frame renders alone with the same result | holds | [`crowd_blender`](../tests/crowd_blender.py#L299) |
| <a id="crowds-the-same-seed-gives-the-same-crowd-another-seed"></a>The same seed gives the same crowd, another seed another one | holds | [`crowd_blender`](../tests/crowd_blender.py#L310) |
| <a id="crowds-a-group-goes-after-a-leader"></a>A group goes after a leader | 21.1 (limit: over 15) | [`crowd_blender`](../tests/crowd_blender.py#L423) |
| <a id="crowds-a-herd-runs-from-a-threat"></a>A herd runs from a threat | 4.48 (limit: over 3) | [`crowd_blender`](../tests/crowd_blender.py#L391) |
| <a id="crowds-hooves-follow-the-terrain"></a>Hooves follow the terrain | 0.00802 (limit: under 0.04) | [`crowd_blender`](../tests/crowd_blender.py#L408) |
| <a id="crowds-nobody-climbs-ground-that-is-too-steep-even-when"></a>Nobody climbs ground that is too steep, even when fleeing | 12.6 (limit: under 14.6) | [`crowd_blender`](../tests/crowd_blender.py#L411) |
| <a id="crowds-birds-fly-around-a-tower"></a>Birds fly around a tower | holds | [`crowd_blender`](../tests/crowd_blender.py#L444) |
| <a id="crowds-birds-point-where-they-fly"></a>Birds point where they fly | 1 (limit: over 0.978) | [`crowd_blender`](../tests/crowd_blender.py#L457) |
| <a id="crowds-birds-lean-into-turns"></a>Birds lean into turns | 0.998 (limit: over 0.95) | [`crowd_blender`](../tests/crowd_blender.py#L462) |
| <a id="crowds-bounds-hold-a-flock"></a>Bounds hold a flock | -2.47 (limit: under 1.5) | [`crowd_blender`](../tests/crowd_blender.py#L467) |
| <a id="crowds-5000-people-keep-apart"></a>5000 people keep apart | 1.12 (limit: over 0.8) | [`crowd_blender`](../tests/crowd_blender.py#L501) |
| <a id="crowds-colors-vary-per-agent-and-stay-when-a-close"></a>Colors vary per agent and stay when a close-up character takes over, in a real render | holds | [`crowd_blender`](../tests/crowd_blender.py#L539) |
| <a id="crowds-a-close-up-character-follows-its-agent-within-6"></a>A close-up character follows its agent within 6 cm | 0.034 (limit: under 0.06) | [`crowd_blender`](../tests/crowd_blender.py#L329) |
| <a id="crowds-planted-feet-of-a-close-up-character-stay-within"></a>Planted feet of a close-up character stay within 2 mm a frame in the median | 0.00164 (limit: under 0.002) | [`crowd_blender`](../tests/crowd_blender.py#L335) |
| <a id="crowds-refused-calls-change-nothing"></a>Refused calls change nothing | holds | [`crowd_blender`](../tests/crowd_blender.py#L357) |
| <a id="crowds-forty-people-swap-places-across-a-circle-without-touching"></a>Forty people swap places across a circle without touching | 0.0195 (limit: over 0) | [`crowd_math`](../tests/crowd_math.py#L83) |
| <a id="crowds-each-agent-takes-the-allowed-velocity-closest-to-the"></a>Each agent takes the allowed velocity closest to the one it wants | 2 (limit: under 2) | [`crowd_math`](../tests/crowd_math.py#L77) |
| <a id="crowds-the-way-around-a-wall-is-the-shortest-within"></a>The way around a wall is the shortest within 8 percent | 0.0699 (limit: at most 0.08) | [`crowd_math`](../tests/crowd_math.py#L150) |
| <a id="crowds-steps-cover-exactly-the-ground-walked"></a>Steps cover exactly the ground walked | holds | [`crowd_math`](../tests/crowd_math.py#L217) |
| <a id="crowds-a-close-up-character-exports-to-glb-with-its"></a>A close-up character exports to GLB with its skin and its own path, and no other clip | 153 (limit: over 20) | [`crowds`](../tests/crowds.py#L116) |
| <a id="crowds-people-pick-up-speed-no-faster-than-about-1"></a>People pick up speed no faster than about 1 m/s each second, and frightened animals no faster than about 6 | 1 (limit: under 1.05) | [`crowd_math`](../tests/crowd_math.py#L103) |
| <a id="crowds-forty-people-who-all-cross-the-same-middle-get"></a>Forty people who all cross the same middle get through, with five different seeds | 0.602 (limit: under 1) | [`crowd_math`](../tests/crowd_math.py#L95) |
| <a id="crowds-a-walking-crowd-with-a-route-is-already-on"></a>A walking crowd with a route is already on its way on the first frame | 1.33 (limit: over 1) | [`crowd_blender`](../tests/crowd_blender.py#L262) |
| <a id="crowds-soles-stay-within-about-a-centimeter-of-the-floor"></a>Soles stay within about a centimeter of the floor while people change between standing and walking speeds | 0.00845 (limit: under 0.012) | [`crowd_blender`](../tests/crowd_blender.py#L274) |

<a id="fluids"></a>

## Water, smoke and light

| Claim | Measured | Test |
|---|---|---|
| <a id="fluids-water-glass-and-diamond-mirror-the-share-of-light"></a>Water, glass and diamond mirror the share of light Fresnel's equations give, from straight on to 75 degrees | 0.0134% (limit: at most 0.6) | [`fluids_blender`](../tests/fluids_blender.py#L146) |
| <a id="fluids-seven-metals-reflect-the-share-and-color-their-measured"></a>Seven metals reflect the share and color their measured refractive index gives | 0.0000024 (limit: at most 0.006) | [`fluids_blender`](../tests/fluids_blender.py#L157) |
| <a id="fluids-light-leaves-a-mirror-at-the-angle-it-came"></a>Light leaves a mirror at the angle it came in, within 0.15 degrees | 0.0117 (limit: at most 0.15) | [`fluids_blender`](../tests/fluids_blender.py#L170) |
| <a id="fluids-water-and-glass-bend-light-by-snell-s-law"></a>Water and glass bend light by Snell's law, within 0.2 degrees | 0.109 (limit: at most 0.2) | [`fluids_blender`](../tests/fluids_blender.py#L185) |
| <a id="fluids-water-gets-bluer-with-depth-by-its-measured-absorption"></a>Water gets bluer with depth by its measured absorption | 0.00119 (limit: at most 0.012) | [`fluids_blender`](../tests/fluids_blender.py#L197) |
| <a id="fluids-wet-matte-surfaces-darken-as-the-thin-film-model"></a>Wet matte surfaces darken as the thin-film model of Lekner and Dorf predicts, within 0.03 | 0.00035 (limit: at most 0.03) | [`fluids_blender`](../tests/fluids_blender.py#L220) |
| <a id="fluids-puddles-cover-the-share-of-the-ground-that-was"></a>Puddles cover the share of the ground that was asked for, within 2 points | 0.00344 (limit: at most 0.02) | [`fluids_blender`](../tests/fluids_blender.py#L229) |
| <a id="fluids-fast-caustics-behind-a-glass-ball-carry-the-light"></a>Fast caustics behind a glass ball carry the light the ball lets through, within 6 points | 0.0453 (limit: at most 0.06) | [`fluids_blender`](../tests/fluids_blender.py#L288) |
| <a id="fluids-at-the-stated-visibility-a-fog-leaves-2-of"></a>At the stated visibility a fog leaves 2% of the light | 0.0000021 (limit: at most 0.012) | [`fluids_blender`](../tests/fluids_blender.py#L321) |
| <a id="fluids-patchy-fog-keeps-its-average-density-within-6"></a>Patchy fog keeps its average density, within 6% | 0.00521 (limit: at most 0.06) | [`fluids_blender`](../tests/fluids_blender.py#L332) |
| <a id="fluids-fog-drifts-at-the-wind-speed"></a>Fog drifts at the wind speed | 0.996 (limit: over 0.9) | [`fluids_blender`](../tests/fluids_blender.py#L346) |
| <a id="fluids-water-rises-by-the-volume-of-what-goes-in"></a>Water rises by the volume of what goes in, within 1% | 0.00793 (limit: at most 0.01) | [`fluids_blender`](../tests/fluids_blender.py#L377) |
| <a id="fluids-waves-swing-at-the-gravity-capillary-speed-for-their"></a>Waves swing at the gravity-capillary speed for their length and depth, within 1%, on Earth and on the Moon | 0.0000024 (limit: at most 0.01) | [`fluids_blender`](../tests/fluids_blender.py#L403) |
| <a id="fluids-the-same-settings-give-the-same-water-byte-for"></a>The same settings give the same water, byte for byte, on the same machine | holds | [`fluids_blender`](../tests/fluids_blender.py#L423) |
| <a id="fluids-floating-things-settle-at-the-depth-their-density-gives"></a>Floating things settle at the depth their density gives, within 4 mm on a 40 cm crate | 0.00081 (limit: at most 0.004) | [`fluids_blender`](../tests/fluids_blender.py#L440) |
| <a id="fluids-waves-too-steep-to-stand-break-without-losing-water"></a>Waves too steep to stand break without losing water | 0.00046 (limit: under 0.00065) | [`fluids_blender`](../tests/fluids_blender.py#L413) |
| <a id="fluids-poured-liquid-is-neither-made-nor-lost-liters-in"></a>Poured liquid is neither made nor lost: liters in the box plus liters that left equal liters poured, within 5 milliliters | 0.001 (limit: at most 0.005) | [`fluidsim_blender`](../tests/fluidsim_blender.py#L149) |
| <a id="fluids-liquid-falls-by-g-t-squared-over-2-within"></a>Liquid falls by g t squared over 2, within 2 mm | 0.000036 (limit: at most 0.002) | [`fluidsim_blender`](../tests/fluidsim_blender.py#L92) |
| <a id="fluids-water-in-a-tank-sloshes-at-the-period-wave"></a>Water in a tank sloshes at the period wave theory gives, within 3% | 0.0051 (limit: at most 0.03) | [`fluidsim_blender`](../tests/fluidsim_blender.py#L116) |
| <a id="fluids-viscosity-slows-flow-in-a-duct-by-the-exact"></a>Viscosity slows flow in a duct by the exact law, within 0.01 | 0.00437 (limit: at most 0.01) | [`fluidsim_blender`](../tests/fluidsim_blender.py#L133) |
| <a id="fluids-a-sunk-ball-lifts-the-water-by-its-own"></a>A sunk ball lifts the water by its own volume: mean height within 1 mm, and it stays | 0.00057 (limit: at most 0.001) | [`fluidsim_blender`](../tests/fluidsim_blender.py#L192) |
| <a id="fluids-still-water-stays-still-under-1-mm-s"></a>Still water stays still, under 1 mm/s | 0.000045 (limit: under 0.001) | [`fluidsim_blender`](../tests/fluidsim_blender.py#L99) |
| <a id="fluids-a-splash-never-gains-more-than-1-energy"></a>A splash never gains more than 1% energy | 1 (limit: under 1.01) | [`fluidsim_blender`](../tests/fluidsim_blender.py#L140) |
| <a id="fluids-a-cup-with-walls-thinner-than-a-grid-cell"></a>A cup with walls thinner than a grid cell holds what is poured in | 1 (limit: over 0.995) | [`fluidsim_blender`](../tests/fluidsim_blender.py#L165) |
| <a id="fluids-hotter-smoke-rises-faster"></a>Hotter smoke rises faster | 0.947 (limit: under 1.41) | [`fluidsim_blender`](../tests/fluidsim_blender.py#L261) |
| <a id="fluids-smoke-is-stopped-by-a-ceiling"></a>Smoke is stopped by a ceiling | 0.8 (limit: under 0.9) | [`fluidsim_blender`](../tests/fluidsim_blender.py#L275) |
| <a id="fluids-wind-carries-smoke-along"></a>Wind carries smoke along | 0.196 (limit: over 0.1) | [`fluidsim_blender`](../tests/fluidsim_blender.py#L267) |
| <a id="fluids-in-a-long-pour-into-a-thin-glass-no"></a>In a long pour into a thin glass, no water moves more than 10% faster than a full fall would make it | 5.13 (limit: under 6.03) | [`fluidsim_blender`](../tests/fluidsim_blender.py#L176) |

<a id="destruct"></a>

## Destruction

| Claim | Measured | Test |
|---|---|---|
| <a id="destruct-pieces-of-every-pattern-are-closed-and-add-up"></a>Pieces of every pattern are closed and add up to the solid's volume within 0.1% | 0.00076% (limit: under 0.1) | [`destruct_blender`](../tests/destruct_blender.py#L108) |
| <a id="destruct-rough-pieces-fit-back-together-with-no-gap-and"></a>Rough pieces fit back together with no gap and no overlap | 3,000 (limit: at least 2,997) | [`destruct_blender`](../tests/destruct_blender.py#L155) |
| <a id="destruct-the-same-seed-breaks-the-same-way-in-a"></a>The same seed breaks the same way in a new session | holds | [`destruct_blender`](../tests/destruct_blender.py#L164) |
| <a id="destruct-the-outside-keeps-its-material-and-the-broken-faces"></a>The outside keeps its material and the broken faces get their own | holds | [`destruct_blender`](../tests/destruct_blender.py#L190) |
| <a id="destruct-impact-makes-pieces-near-the-hit-far-smaller-than"></a>impact makes pieces near the hit far smaller than those away from it | 42.3 (limit: over 5) | [`destruct_blender`](../tests/destruct_blender.py#L204) |
| <a id="destruct-pieces-weigh-their-volume-times-the-density"></a>Pieces weigh their volume times the density | holds | [`destruct_blender`](../tests/destruct_blender.py#L232) |
| <a id="destruct-a-bond-s-area-is-the-real-contact-area"></a>A bond's area is the real contact area, within 2% on brickwork | 0 (limit: under 0.02) | [`destruct_blender`](../tests/destruct_blender.py#L277) |
| <a id="destruct-a-bond-holds-85-of-its-rated-load-and"></a>A bond holds 85% of its rated load and snaps at 115%, across frame rates and substeps | holds | [`destruct_blender`](../tests/destruct_blender.py#L301) |
| <a id="destruct-a-bonded-wall-under-its-own-weight-does-not"></a>A bonded wall under its own weight does not move or tear | holds | [`destruct_blender`](../tests/destruct_blender.py#L311) |
| <a id="destruct-pieces-still-collide-after-their-bond-has-torn"></a>Pieces still collide after their bond has torn | 0 (limit: under 0.02) | [`destruct_blender`](../tests/destruct_blender.py#L323) |
| <a id="destruct-clusters-break-into-clumps-first"></a>Clusters break into clumps first | 194 (limit: over 0) | [`destruct_blender`](../tests/destruct_blender.py#L336) |
| <a id="destruct-a-crumble-front-travels-at-the-speed-asked"></a>A crumble front travels at the speed asked | 0.5 (limit: under 1.6) | [`destruct_blender`](../tests/destruct_blender.py#L356) |
| <a id="destruct-a-projectile-flies-at-the-speed-asked-within-1"></a>A projectile flies at the speed asked, within 1% | 0.00045 (limit: under 0.01) | [`destruct_blender`](../tests/destruct_blender.py#L376) |
| <a id="destruct-a-projectile-hits-on-the-frame-asked-or-one"></a>A projectile hits on the frame asked, or one later | 31 (must be one of [30, 31]) | [`destruct_blender`](../tests/destruct_blender.py#L379) |
| <a id="destruct-a-blast-throws-pieces-at-the-speed-asked-within"></a>A blast throws pieces at the speed asked, within 20% | 7.58 (limit: under 8.11); 10.5 (limit: under 10.5) | [`destruct_blender`](../tests/destruct_blender.py#L395) |
| <a id="destruct-recorded-hits-have-the-frame-free-fall-predicts"></a>Recorded hits have the frame free fall predicts | 0.258 (limit: over -0.5); 0.258 (limit: under 1.6) | [`destruct_blender`](../tests/destruct_blender.py#L405) |
| <a id="destruct-two-trial-runs-give-the-same-result-and-the"></a>Two trial runs give the same result, and the keyed run matches them | holds | [`destruct_blender`](../tests/destruct_blender.py#L420) |
| <a id="destruct-the-keys-replay-without-any-cache-also-after-saving"></a>The keys replay without any cache, also after saving and opening the file | 0 (limit: under 0.00001) | [`destruct_blender`](../tests/destruct_blender.py#L443) |
| <a id="destruct-the-unbroken-original-shows-until-the-break"></a>The unbroken original shows until the break | holds | [`destruct_blender`](../tests/destruct_blender.py#L438) |
| <a id="destruct-chips-start-where-and-when-the-simulation-recorded-an"></a>Chips start where and when the simulation recorded an impact | 0.029 (limit: under 0.15) | [`destruct_blender`](../tests/destruct_blender.py#L547) |
| <a id="destruct-no-chip-shows-before-the-hit"></a>No chip shows before the hit | 0 | [`destruct_blender`](../tests/destruct_blender.py#L521) |
| <a id="destruct-dust-shows-in-a-render-at-the-impact-and"></a>Dust shows in a render at the impact and is gone later | 0 (limit: under 0.0001) | [`destruct_blender`](../tests/destruct_blender.py#L577) |
| <a id="destruct-a-refused-call-leaves-the-scene-as-it-was"></a>A refused call leaves the scene as it was | holds | [`destruct_blender`](../tests/destruct_blender.py#L90) |
| <a id="destruct-pieces-keep-their-motion-in-an-exported-glb"></a>Pieces keep their motion in an exported GLB | 55 | [`destruct`](../tests/destruct.py#L122) |

<a id="surface"></a>

## Materials and textures

| Claim | Measured | Test |
|---|---|---|
| <a id="surface-surface-bake-reproduces-known-colour-roughness-metallic-normal-and"></a>surface_bake reproduces known colour, roughness, metallic, normal and glow values to about one 8-bit step | holds | [`surface`](../tests/surface.py#L148) |
| <a id="surface-a-mask-amount-runs-from-nothing-0-to-everything"></a>a mask amount runs from nothing (0) to everything (1) for noise, edges, cavity, up and low | holds | [`surface`](../tests/surface.py#L162) |
| <a id="surface-snow-and-dust-land-only-on-faces-that-look"></a>snow and dust land only on faces that look up | holds | [`surface`](../tests/surface.py#L168) |
| <a id="surface-edge-wear-stays-at-the-outside-edges"></a>edge wear stays at the outside edges | holds | [`surface`](../tests/surface.py#L173) |
| <a id="surface-dirt-collects-in-inside-corners-and-not-at-outside"></a>dirt collects in inside corners and not at outside edges | holds | [`surface`](../tests/surface.py#L189) |
| <a id="surface-grow-spreads-a-layer-over-time"></a>grow spreads a layer over time | 0 (limit: under 0.0996); 0.0996 (limit: under 0.354) | [`surface`](../tests/surface.py#L201) |
| <a id="surface-evolve-changes-a-pattern-a-little-per-frame-and"></a>evolve changes a pattern a little per frame and a lot over a second | 35.5 (limit: over 24.1); 18.1 (limit: under 25) | [`surface`](../tests/surface.py#L210) |
| <a id="surface-micro-adds-fine-relief-below-the-pattern-s-own"></a>micro adds fine relief below the pattern's own size | 0.317 (limit: over 0.276) | [`surface`](../tests/surface.py#L221) |
| <a id="surface-a-baked-material-looks-like-the-procedural-one-it"></a>a baked material looks like the procedural one it came from | 48.9 (limit: over 28) | [`surface`](../tests/surface.py#L234) |
| <a id="surface-an-exported-glb-carries-base-colour-metallic-roughness-normal"></a>an exported GLB carries base colour, metallic-roughness, normal, occlusion and emission textures | holds | [`surface`](../tests/surface.py#L240) |
| <a id="surface-a-detailed-mesh-s-material-bakes-onto-a-simpler"></a>a detailed mesh's material bakes onto a simpler mesh | 1 (limit: over 0.95) | [`surface`](../tests/surface.py#L249) |
| <a id="surface-surface-bake-refuses-overlapping-uvs"></a>surface_bake refuses overlapping UVs | holds | [`surface`](../tests/surface.py#L261) |
| <a id="surface-the-render-settings-are-put-back-after-every-bake"></a>the render settings are put back after every bake and view | holds | [`surface`](../tests/surface.py#L269) |
| <a id="surface-surface-tile-removes-the-seam-of-a-picture-that"></a>surface_tile removes the seam of a picture that does not tile | 13.5 (limit: over 1.5) | [`surface`](../tests/surface.py#L282) |
| <a id="surface-pictures-from-six-sides-reproduce-the-object-from-cameras"></a>pictures from six sides reproduce the object from cameras that were never used | 43.1 (limit: over 26) | [`surface`](../tests/surface.py#L315) |
| <a id="surface-a-sheet-and-single-pictures-give-the-same-coverage"></a>a sheet and single pictures give the same coverage | 0 (limit: under 0.002) | [`surface`](../tests/surface.py#L319) |
| <a id="surface-surface-check-fails-when-a-picture-is-on-the"></a>surface_check fails when a picture is on the wrong side | holds | [`surface`](../tests/surface.py#L325) |
| <a id="surface-views-with-different-exposure-are-matched"></a>views with different exposure are matched | 0.0018 (limit: under 0.012) | [`surface`](../tests/surface.py#L332) |
| <a id="surface-a-surface-hidden-behind-another-in-a-picture-is"></a>a surface hidden behind another in a picture is not painted by it | holds | [`surface`](../tests/surface.py#L374) |
| <a id="surface-fill-keeps-paint-that-is-already-there"></a>fill keeps paint that is already there | 0 (limit: under 0.004) | [`surface`](../tests/surface.py#L391) |
| <a id="surface-surface-project-refuses-a-mesh-that-changed-since-the"></a>surface_project refuses a mesh that changed since the pictures were made | holds | [`surface`](../tests/surface.py#L345) |
| <a id="surface-colour-matching-holds-back-when-views-show-different-designs"></a>colour matching holds back when views show different designs instead of different exposure | 0.055 (limit: under 0.361) | [`surface_math`](../tests/surface_math.py#L77) |
| <a id="surface-fine-detail-does-not-ghost-when-views-are-slightly"></a>fine detail does not ghost when views are slightly misaligned | 0.2 (limit: over 0.189) | [`surface_math`](../tests/surface_math.py#L98) |
| <a id="surface-localpaint-only-talks-to-this-machine-unless-told-otherwise"></a>localpaint only talks to this machine unless told otherwise | 2; 5 | [`localpaint_check`](../tests/localpaint_check.py#L173) |
| <a id="surface-localpaint-sends-the-pack-s-own-control-picture-and"></a>localpaint sends the pack's own control picture and returns the surface_project call | holds | [`localpaint_check`](../tests/localpaint_check.py#L141) |

<a id="style"></a>

## Styles

| Claim | Measured | Test |
|---|---|---|
| <a id="style-applying-a-recipe-twice-gives-the-same-picture-as"></a>applying a recipe twice gives the same picture as applying it once | holds | [`style`](../tests/style.py#L118) |
| <a id="style-clearing-a-style-gives-the-plain-picture-back-pixel"></a>clearing a style gives the plain picture back, pixel for pixel | holds | [`style`](../tests/style.py#L131) |
| <a id="style-clearing-a-style-restores-every-readable-blender-setting-for"></a>clearing a style restores every readable Blender setting, for all nine looks, on a scene with its own compositor, hidden lights and shared materials | holds | [`style_state`](../tests/style_state.py#L130) |
| <a id="style-one-style-put-straight-over-another-equals-that-style"></a>one style put straight over another equals that style on a clean scene | holds | [`style_state`](../tests/style_state.py#L138) |
| <a id="style-a-restored-revision-gives-the-old-picture-back-pixel"></a>a restored revision gives the old picture back, pixel for pixel | holds | [`style`](../tests/style.py#L126) |
| <a id="style-a-refused-edit-leaves-the-recipe-unchanged"></a>a refused edit leaves the recipe unchanged | holds | [`style`](../tests/style.py#L112) |
| <a id="style-a-small-and-a-large-render-of-a-cartoon"></a>a small and a large render of a cartoon recipe measure at least 80% alike | 92.3 (limit: at least 80) | [`style`](../tests/style.py#L140) |
| <a id="style-a-small-and-a-large-render-measure-at-least"></a>a small and a large render measure at least 75% alike for each of the nine looks | 87.4 (limit: at least 75) | [`style_calibrate`](../tests/style_calibrate.py#L61) |
| <a id="style-given-a-picture-of-one-scene-the-ruler-finds"></a>given a picture of one scene, the ruler finds the same look among pictures of other scenes at least 3 times in 4 (chance is 1 in 9) | 24 (limit: at least 20.2) | [`style_calibrate`](../tests/style_calibrate.py#L60) |
| <a id="style-style-match-recognises-a-cartoon-reference-of-another-scene"></a>style_match recognises a cartoon reference of another scene and moves at least 20 points closer within 30 renders | 58.7 (limit: at least 55.3); 30 | [`style`](../tests/style.py#L190) |
| <a id="style-the-same-match-in-a-different-blender-process-takes"></a>the same match in a different Blender process takes the same steps, down to the pixel hash | holds | [`style`](../tests/style.py#L202) |
| <a id="style-style-replay-renders-logged-steps-again-with-no-pixel"></a>style_replay renders logged steps again with no pixel different | 3; 0 | [`style`](../tests/style.py#L206) |
| <a id="style-style-replay-says-when-the-scene-has-changed-since"></a>style_replay says when the scene has changed since the run | 0 | [`style`](../tests/style.py#L209) |
| <a id="style-adjust-limits-a-match-to-the-chosen-groups"></a>adjust limits a match to the chosen groups | holds | [`style`](../tests/style.py#L216) |
| <a id="style-motion-hold-1-2-and-3-are-read-back"></a>motion.hold 1, 2 and 3 are read back from rendered frames as 1, 2 and 3 | 1; 24 | [`style`](../tests/style.py#L233) |
| <a id="style-the-backdrop-is-read-behind-the-subject-not-from"></a>the backdrop is read behind the subject, not from the ground along the bottom edge | holds | [`style_math`](../tests/style_math.py#L72) |
| <a id="style-the-search-takes-the-same-steps-each-time"></a>the search takes the same steps each time | holds | [`style_math`](../tests/style_math.py#L121) |
| <a id="style-style-brief-writes-the-same-prompt-each-time"></a>style_brief writes the same prompt each time | holds | [`style`](../tests/style.py#L158) |

<a id="worlds"></a>

## Landscapes and cities

| Claim | Measured | Test |
|---|---|---|
| <a id="worlds-the-same-seed-and-arguments-give-exactly-the-same"></a>The same seed and arguments give exactly the same terrain, for every preset | **no record yet** | [`worlds`](../tests/worlds.py#L106) |
| <a id="worlds-eroded-land-drains-water-has-a-way-down-from"></a>Eroded land drains: water has a way down from every point of the terrain | **no record yet** | [`worlds`](../tests/worlds.py#L133) |
| <a id="worlds-eroded-valleys-follow-flint-s-law-as-real-rivers"></a>Eroded valleys follow Flint's law, as real rivers do: slope falls with drainage area to a power between -0.35 and -0.65 | **no record yet** | [`worlds`](../tests/worlds.py#L142) |
| <a id="worlds-rain-erosion-accounts-for-all-the-soil-it-moves"></a>Rain erosion accounts for all the soil it moves | **no record yet** | [`worlds`](../tests/worlds.py#L152) |
| <a id="worlds-rockslides-keep-the-soil-and-leave-under-0-5"></a>Rockslides keep the soil and leave under 0.5 percent of the ground more than 3 percent steeper than talus_deg | **no record yet** | [`worlds`](../tests/worlds.py#L161) |
| <a id="worlds-a-river-s-water-surface-never-runs-uphill"></a>A river's water surface never runs uphill | **no record yet** | [`worlds`](../tests/worlds.py#L189) |
| <a id="worlds-a-saved-heightmap-comes-back-within-one-step-of"></a>A saved heightmap comes back within one step of 16 bits | **no record yet** | [`worlds`](../tests/worlds.py#L218) |
| <a id="worlds-terrain-tiles-meet-without-cracks-at-the-same-level"></a>Terrain tiles meet without cracks at the same level, and skirts cover the gaps between levels | **no record yet** | [`worlds`](../tests/worlds.py#L250) |
| <a id="worlds-a-road-never-climbs-faster-than-max-grade-within"></a>A road never climbs faster than max_grade (within 0.1 percentage points) | **no record yet** | [`worlds`](../tests/worlds.py#L292) |
| <a id="worlds-the-ground-never-pokes-through-a-road"></a>The ground never pokes through a road | **no record yet** | [`worlds`](../tests/worlds.py#L299) |
| <a id="worlds-route-moves-less-than-half-the-soil-of-a"></a>route moves less than half the soil of a straight road over the same mountains | **no record yet** | [`worlds`](../tests/worlds.py#L321) |
| <a id="worlds-city-buildings-never-overlap"></a>City buildings never overlap | **no record yet** | [`worlds`](../tests/worlds.py#L373) |
| <a id="worlds-every-city-street-can-be-reached-from-every-other"></a>Every city street can be reached from every other | **no record yet** | [`worlds`](../tests/worlds.py#L376) |
| <a id="worlds-scattered-instances-stand-on-the-surface-and-obey-the"></a>Scattered instances stand on the surface and obey the distance rules | **no record yet** | [`worlds`](../tests/worlds.py#L484) |
| <a id="worlds-min-distance-holds-for-every-pair-and-packs-to"></a>min_distance holds for every pair and packs to at least 0.57 (the closest possible is about 0.70 at random) | **no record yet** | [`worlds`](../tests/worlds.py#L506) |
| <a id="worlds-count-places-exactly-the-number-asked-for"></a>count places exactly the number asked for | **no record yet** | [`worlds`](../tests/worlds.py#L513) |
| <a id="worlds-level-of-detail-follows-the-live-camera-and-world"></a>Level of detail follows the live camera, and world_report matches what Blender draws | **no record yet** | [`worlds`](../tests/worlds.py#L562) |
| <a id="worlds-at-its-switch-distance-a-simpler-level-strays-from"></a>At its switch distance a simpler level strays from the full shape by no more than one pixel | **no record yet** | [`worlds`](../tests/worlds.py#L666) |
| <a id="worlds-camera-cull-never-drops-an-instance-whose-origin-is"></a>camera_cull never drops an instance whose origin is in view | **no record yet** | [`worlds`](../tests/worlds.py#L588) |
| <a id="worlds-one-layer-holds-a-million-instances-with-under-a"></a>One layer holds a million instances with under a million stored triangles | **no record yet** | [`worlds`](../tests/worlds.py#L700) |
| <a id="worlds-with-a-million-trees-level-of-detail-cuts-the"></a>With a million trees, level of detail cuts the triangles to draw to under a tenth | **no record yet** | [`worlds`](../tests/worlds.py#L701) |
| <a id="worlds-a-refused-call-leaves-the-scene-as-it-was"></a>A refused call leaves the scene as it was | **no record yet** | [`worlds`](../tests/worlds.py#L92) |
| <a id="worlds-exported-trees-share-their-meshes-200-trees-2-meshes"></a>Exported trees share their meshes: 200 trees, 2 meshes | 200; 2 | [`worlds_e2e`](../tests/worlds_e2e.py#L195) |
| <a id="worlds-plain-colours-of-terrain-roads-buildings-and-trees-reach"></a>Plain colours of terrain, roads, buildings and trees reach the GLB | 0.151 (limit: under 0.9); 0.394 (limit: under 0.9) | [`worlds_e2e`](../tests/worlds_e2e.py#L201) |
| <a id="worlds-one-layer-can-hold-5-million-instances"></a>One layer can hold 5 million instances | **no record yet** | [`worlds`](../tests/worlds.py#L709) |
| <a id="worlds-one-city-can-hold-more-than-50-000-buildings"></a>One city can hold more than 50,000 buildings | **no record yet** | [`worlds`](../tests/worlds.py#L712) |

<a id="micro"></a>

## Microscopic worlds

| Claim | Measured | Test |
|---|---|---|
| <a id="micro-the-scale-bar-and-the-field-of-view-are"></a>The scale bar and the field of view are right to 0.1 percent, from 2 nm to 7.3 mm | 0.0000027 (limit: at most 0.001) | [`micro`](../tests/micro.py#L161) |
| <a id="micro-focus-depth-um-is-the-depth-that-stays-sharp"></a>focus_depth_um is the depth that stays sharp, by the thin-lens formula on the camera's settings | 0.000000055 (limit: at most 0.01) | [`micro`](../tests/micro.py#L173) |
| <a id="micro-switching-the-look-changes-no-shape-and-no-stored"></a>Switching the look changes no shape and no stored colour | holds | [`micro`](../tests/micro.py#L199) |
| <a id="micro-the-electron-microscope-look-renders-without-colour"></a>The electron-microscope look renders without colour | 0 (limit: under 0.02) | [`micro`](../tests/micro.py#L203) |
| <a id="micro-in-brightfield-layers-darken-each-other-by-multiplying-as"></a>In brightfield, layers darken each other by multiplying, as on a slide | 0.00173 (limit: at most 0.03) | [`micro`](../tests/micro.py#L219) |
| <a id="micro-a-red-blood-cell-has-the-published-volume-94"></a>A red blood cell has the published volume (94 µm3) | 0.126 µm³ away (limit: at most 2) | [`micro`](../tests/micro.py#L231) |
| <a id="micro-a-red-blood-cell-has-the-published-surface-area"></a>A red blood cell has the published surface area (135 µm2) | 1.1 (limit: at most 3) | [`micro`](../tests/micro.py#L233) |
| <a id="micro-the-organelles-of-animal-and-plant-cells-never-cut"></a>The organelles of animal and plant cells never cut each other (three seeds of each) | holds | [`micro`](../tests/micro.py#L248) |
| <a id="micro-tissue-cells-fill-the-asked-shape-sharp-cells-without"></a>Tissue cells fill the asked shape: sharp cells without a gap add up to its volume within 3 percent | 0.00227 (limit: at most 0.03) | [`micro`](../tests/micro.py#L283) |
| <a id="micro-neighbouring-tissue-cells-never-touch-they-keep-their-gap"></a>Neighbouring tissue cells never touch: they keep their gap | 0.4 (limit: over 0.35) | [`micro`](../tests/micro.py#L296) |
| <a id="micro-every-tissue-cell-holds-one-nucleus"></a>Every tissue cell holds one nucleus | 40 | [`micro`](../tests/micro.py#L310) |
| <a id="micro-tissue-goes-up-to-3-000-cells"></a>Tissue goes up to 3,000 cells | holds | [`micro`](../tests/micro.py#L314) |
| <a id="micro-a-dividing-embryo-keeps-its-volume-within-2-percent"></a>A dividing embryo keeps its volume within 2 percent, checked every fourth frame over four generations | 0.00691 (limit: at most 0.02) | [`micro`](../tests/micro.py#L338) |
| <a id="micro-the-number-of-cells-doubles-with-each-generation"></a>The number of cells doubles with each generation | 2 | [`micro`](../tests/micro.py#L339) |
| <a id="micro-no-wall-shows-inside-a-clear-cell-before-it"></a>No wall shows inside a clear cell before it has split | holds | [`micro`](../tests/micro.py#L384) |
| <a id="micro-daughter-cells-do-not-overlap-when-division-ends"></a>Daughter cells do not overlap when division ends | 3 (limit: over 2.97) | [`micro`](../tests/micro.py#L359) |
| <a id="micro-a-virus-shell-follows-caspar-and-klug-12-five"></a>A virus shell follows Caspar and Klug: 12 five-fold and 10(T-1) six-fold groups, for seven shells up to T=28 | holds | [`micro`](../tests/micro.py#L415) |
| <a id="micro-a-virus-shell-keeps-the-rotations-of-an-icosahedron"></a>A virus shell keeps the rotations of an icosahedron | 0.00000028 (limit: under 0.00126) | [`micro`](../tests/micro.py#L427) |
| <a id="micro-dna-rises-0-34-nm-per-base-pair"></a>DNA rises 0.34 nm per base pair | 0.0000000012 (limit: at most 0.001) | [`micro`](../tests/micro.py#L457) |
| <a id="micro-dna-turns-once-per-10-5-base-pairs"></a>DNA turns once per 10.5 base pairs | 0 (limit: at most 0.01) | [`micro`](../tests/micro.py#L459) |
| <a id="micro-dna-is-right-handed"></a>DNA is right-handed | 808 (limit: over 0) | [`micro`](../tests/micro.py#L460) |
| <a id="micro-the-bases-of-a-dna-strand-spell-the-given"></a>The bases of a DNA strand spell the given sequence, and each meets its partner | holds | [`micro`](../tests/micro.py#L479) |
| <a id="micro-eight-minerals-have-their-textbook-angles-between-faces-within"></a>Eight minerals have their textbook angles between faces, within 0.15 degrees | holds | [`micro`](../tests/micro.py#L510) |
| <a id="micro-all-14-minerals-are-closed-convex-solids"></a>All 14 minerals are closed, convex solids | 0.000000069 (limit: under 0.0001) | [`micro`](../tests/micro.py#L524) |
| <a id="micro-crystals-on-a-mesh-sit-on-its-surface"></a>Crystals on a mesh sit on its surface | 0.0116 (limit: under 0.05) | [`micro`](../tests/micro.py#L546) |
| <a id="micro-eleven-atomic-structures-have-their-published-nearest-neighbour-distance"></a>Eleven atomic structures have their published nearest-neighbour distance, within 0.012 Å | 0.00291 (limit: at most 0.012) | [`micro`](../tests/micro.py#L565) |
| <a id="micro-eleven-atomic-structures-have-the-right-number-of-neighbours"></a>Eleven atomic structures have the right number of neighbours per atom | 6 | [`micro`](../tests/micro.py#L566) |
| <a id="micro-all-six-arms-of-a-snowflake-are-equal-in"></a>All six arms of a snowflake are equal, in every preset | 0 | [`micro`](../tests/micro.py#L592) |
| <a id="micro-a-snowflake-is-one-closed-piece"></a>A snowflake is one closed piece | 0 | [`micro`](../tests/micro.py#L585) |
| <a id="micro-woven-threads-cross-without-touching-in-every-pattern"></a>Woven threads cross without touching, in every pattern | holds | [`micro`](../tests/micro.py#L618) |
| <a id="micro-knitted-rows-loop-over-and-under-each-other"></a>Knitted rows loop over and under each other | "+--++--++--++--+" | [`micro`](../tests/micro.py#L653) |
| <a id="micro-vessels-follow-murray-s-law-at-each-fork-the"></a>Vessels follow Murray's law at each fork: the cubes of the widths add up within 2 percent | 0.000002 (limit: at most 0.02) | [`micro`](../tests/micro.py#L718) |
| <a id="micro-every-branch-of-a-branching-tree-is-joined-to"></a>Every branch of a branching tree is joined to the rest | 7 | [`micro`](../tests/micro.py#L733) |
| <a id="micro-pattern-diffusion-makes-and-loses-nothing-on-any-of"></a>Pattern diffusion makes and loses nothing, on any of the tested meshes | 0.0000077 (limit: at most 0.0001) | [`micro`](../tests/micro.py#L772) |
| <a id="micro-every-pattern-preset-stays-alive-and-fills-between-5"></a>Every pattern preset stays alive and fills between 5 and 95 percent | 0.29 (limit: over 0.05); 0.862 (limit: under 0.95) | [`micro`](../tests/micro.py#L783) |
| <a id="micro-a-pattern-grows-on-a-mesh-you-already-have"></a>A pattern grows on a mesh you already have, by the asked height | 0.0000023 (limit: at most 0.01) | [`micro`](../tests/micro.py#L797) |
| <a id="micro-an-animated-pattern-ends-like-the-still-one"></a>An animated pattern ends like the still one | 0 (limit: under 0.02) | [`micro`](../tests/micro.py#L823) |
| <a id="micro-growth-only-adds-and-ends-as-exactly-the-full"></a>Growth only adds, and ends as exactly the full object | holds | [`micro`](../tests/micro.py#L849) |
| <a id="micro-no-part-flies-outside-the-finished-shape-while-it"></a>No part flies outside the finished shape while it grows | holds | [`micro`](../tests/micro.py#L845) |
| <a id="micro-brownian-motion-follows-einstein-s-law-mean-squared-distance"></a>Brownian motion follows Einstein's law: mean squared distance is 6 D t, within 10 percent | 0.0222 (limit: at most 0.1) | [`micro`](../tests/micro.py#L897) |
| <a id="micro-flow-is-fastest-in-the-middle-by-poiseuille-s"></a>Flow is fastest in the middle by Poiseuille's law | holds | [`micro`](../tests/micro.py#L920) |
| <a id="micro-copies-in-a-swarm-never-overlap-on-a-keyed"></a>Copies in a swarm never overlap on a keyed frame | 4 (limit: at least 3.98) | [`micro`](../tests/micro.py#L906) |
| <a id="micro-a-zoom-magnifies-by-the-same-factor-on-every"></a>A zoom magnifies by the same factor on every frame | holds | [`micro`](../tests/micro.py#L949) |
| <a id="micro-the-target-stays-in-the-middle-of-the-picture"></a>The target stays in the middle of the picture during a zoom | 0.0000003 (limit: under 0.002); 0.00000072 (limit: under 0.002) | [`micro`](../tests/micro.py#L942) |
| <a id="micro-a-refused-request-leaves-the-scene-as-it-was"></a>A refused request leaves the scene as it was, for 52 bad requests | holds | [`micro`](../tests/micro.py#L143) |
| <a id="micro-the-same-seed-gives-the-same-cell"></a>The same seed gives the same cell | holds | [`micro`](../tests/micro.py#L272) |
| <a id="micro-glb-exports-carry-the-colours-of-micro-objects"></a>GLB exports carry the colours of micro objects | 0.503 (limit: over 0.241) | [`micro_e2e`](../tests/micro_e2e.py#L120) |
| <a id="micro-a-dividing-embryo-exports-to-glb-with-its-shape"></a>A dividing embryo exports to GLB with its shape changes and motion | holds | [`micro_e2e`](../tests/micro_e2e.py#L148) |
| <a id="micro-in-a-glb-the-parent-cells-leave-as-their"></a>In a GLB the parent cells leave as their daughters appear, so the embryo plays right in an engine | 0.00000048 (limit: under 0.001) | [`micro_e2e`](../tests/micro_e2e.py#L170) |

<a id="interchange"></a>

## Studio file exchange

| Claim | Measured | Test |
|---|---|---|
| <a id="interchange-usd-exports-y-up-in-meters-or-z-up"></a>USD exports, Y up in meters or Z up in centimeters, land within 0.1 mm of the Blender scene, bent character included, when read with the OpenUSD library. | 0.00141 mm (limit: under 0.1) | [`interchange`](../tests/interchange.py#L118) |
| <a id="interchange-usd-exports-pass-openusd-s-own-validators"></a>USD exports pass OpenUSD's own validators. | holds | [`interchange`](../tests/interchange.py#L113) |
| <a id="interchange-a-usd-export-never-replaces-a-different-texture-by"></a>A USD export never replaces a different texture by surprise. | holds | [`interchange`](../tests/interchange.py#L145) |
| <a id="interchange-a-usd-file-that-links-outside-the-workspace-is"></a>A USD file that links outside the workspace is refused before it is opened. | holds | [`interchange`](../tests/interchange.py#L189) |
| <a id="interchange-exchange-check-catches-an-object-that-changed-by-1"></a>exchange_check catches an object that changed by 1% after the export. | holds | [`interchange`](../tests/interchange.py#L160) |
| <a id="interchange-usd-compose-turns-and-scales-a-centimeter-y-up"></a>usd_compose turns and scales a centimeter, Y-up asset to sit right in a meter, Z-up shot. | 0 (limit: under 0.0001); 0 (limit: under 0.0001) | [`interchange`](../tests/interchange.py#L235) |
| <a id="interchange-alembic-exports-hold-the-bent-pose-of-the-last"></a>Alembic exports hold the bent pose of the last frame, found by a reader that is not Blender's. | 0.000001 (limit: under 0.0001) | [`interchange`](../tests/interchange.py#L270) |
| <a id="interchange-text-which-blender-s-alembic-writer-drops-is-reported"></a>Text, which Blender's Alembic writer drops, is reported instead of silently lost. | holds | [`interchange`](../tests/interchange.py#L328) |
| <a id="interchange-front-layer-over-back-layer-gives-the-picture-rendered"></a>Front layer over back layer gives the picture rendered in one go. | 0.000089 (limit: under 0.01); 0.105 (limit: over 0.02) | [`interchange`](../tests/interchange.py#L374) |
| <a id="interchange-light-groups-add-up-to-the-picture"></a>Light groups add up to the picture. | 0.000044 (limit: under 0.001); 0.0938 (limit: over 0.01) | [`interchange`](../tests/interchange.py#L376) |
| <a id="interchange-exr-files-are-converted-to-the-color-space-they"></a>EXR files are converted to the color space they name. | 0.00000019 (limit: under 0.002) | [`interchange`](../tests/interchange.py#L525) |
| <a id="interchange-aces-conversions-match-matrices-worked-out-from-the-published"></a>ACES conversions match matrices worked out from the published primaries. | 0.00047 (limit: under 0.002) | [`interchange`](../tests/interchange.py#L433) |
| <a id="interchange-a-view-baked-by-image-convert-is-the-picture"></a>A view baked by image_convert is the picture Blender writes, for AgX, ACES 2.0 and Filmic. | 0.000031 (limit: under 0.001) | [`interchange`](../tests/interchange.py#L440) |
| <a id="interchange-a-65-point-lut-of-an-agx-look-is"></a>A 65-point LUT of an AgX look is on average within 0.3 of an 8-bit step of what Blender writes. | 0.139 (limit: under 0.3); 1.75 (limit: under 2.5) | [`interchange`](../tests/interchange.py#L467) |
| <a id="interchange-a-client-s-lut-becomes-a-view-that-a"></a>A client's LUT becomes a view that a fresh Blender applies correctly from the color folder. | 0.0000077 (limit: under 0.002) | [`interchange`](../tests/interchange.py#L496) |
| <a id="interchange-a-color-folder-still-works-after-it-is-moved"></a>A color folder still works after it is moved. | holds | [`interchange`](../tests/interchange.py#L500) |
| <a id="interchange-a-studio-s-color-config-that-reads-files-outside"></a>A studio's color config that reads files outside the workspace is refused. | holds | [`interchange`](../tests/interchange.py#L544) |
| <a id="interchange-a-delivery-opens-on-its-own-after-it-is"></a>A delivery opens on its own after it is copied elsewhere. | 2 | [`interchange`](../tests/interchange.py#L572) |
| <a id="interchange-delivery-check-finds-changed-missing-and-extra-files"></a>delivery_check finds changed, missing and extra files. | holds | [`interchange`](../tests/interchange.py#L582) |

## The tests

What `run` does for each test, if you prefer to type it yourself.

| Test | Command | Last recorded run |
|---|---|---|
| `blender_parts` | `python3 tests/blender_parts.py target/release/blender-gpu-mcp` | 2026-12-22 23:29 UTC, 5 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/blender_parts.log) |
| `cargo` | `cargo test --locked -- --nocapture --test-threads=1` | 2026-12-22 23:29 UTC, 39 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/cargo.log) |
| `counts` | `python3 scripts/counts.py --exe target/release/blender-gpu-mcp --check` | none |
| `coverage` | `python3 scripts/coverage.py check` | 2026-12-22 23:29 UTC, 0 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/coverage.log) |
| `crowd_blender` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/crowd_blender.py` | 2026-12-22 23:58 UTC, 282 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/crowd_blender.log) |
| `crowd_math` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/crowd_math.py` | 2026-12-23 00:00 UTC, 18 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/crowd_math.log) |
| `crowds` | `python3 tests/crowds.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-22 23:30 UTC, 26 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/crowds.log) |
| `destruct` | `python3 tests/destruct.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-22 23:30 UTC, 16 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/destruct.log) |
| `destruct_blender` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/destruct_blender.py` | 2026-12-22 23:34 UTC, 215 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/destruct_blender.log) |
| `e2e` | `python3 tests/e2e.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-22 23:36 UTC, 373 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/e2e.log) |
| `engines` | `python3 tests/engines.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-23 00:03 UTC, 181 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/engines.log) |
| `fluids` | `python3 tests/fluids.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-22 23:33 UTC, 8 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/fluids.log) |
| `fluids_blender` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/fluids_blender.py` | 2026-12-22 23:36 UTC, 178 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/fluids_blender.log) |
| `fluidsim_blender` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/fluidsim_blender.py` | 2026-12-22 23:40 UTC, 393 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/fluidsim_blender.log) |
| `gpu` | `python3 tests/gpu.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-22 23:53 UTC, 39 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/gpu.log) |
| `handoff` | `python3 tests/handoff.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-22 23:54 UTC, 69 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/handoff.log) |
| `human_motion` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/human_motion.py` | 2026-12-22 23:37 UTC, 41 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/human_motion.log) |
| `impossible` | `python3 tests/impossible.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-22 23:38 UTC, 50 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/impossible.log) |
| `impossible_math` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/impossible_math.py` | 2026-12-22 23:38 UTC, 7 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/impossible_math.log) |
| `interchange` | `python3 tests/interchange.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-22 23:40 UTC, 137 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/interchange.log) |
| `live` | `python3 tests/live.py target/release/blender-gpu-mcp` | 2026-12-22 23:38 UTC, 3 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/live.log) |
| `localgen_check` | `python3 tests/localgen_check.py` | 2026-12-22 23:38 UTC, 12 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/localgen_check.log) |
| `localpaint_check` | `python3 tests/localpaint_check.py` | 2026-12-22 23:38 UTC, 1 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/localpaint_check.log) |
| `measured` | `python3 tests/measured.py target/release/blender-gpu-mcp` | 2026-12-22 23:38 UTC, 9 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/measured.log) |
| `micro` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/micro.py` | 2026-12-22 23:44 UTC, 360 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/micro.log) |
| `micro_e2e` | `python3 tests/micro_e2e.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-23 00:00 UTC, 10 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/micro_e2e.log) |
| `models` | `python3 bench/models.py --exe target/release/blender-gpu-mcp --selftest` | 2026-12-22 23:30 UTC, 54 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/models.log) |
| `motion` | `python3 tests/motion.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-22 23:59 UTC, 7 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/motion.log) |
| `motion_blender` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/motion_blender.py` | 2026-12-22 23:53 UTC, 29 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/motion_blender.log) |
| `motion_math` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/motion_math.py` | none |
| `precise_check` | `python3 tests/precise_check.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-22 23:53 UTC, 2 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/precise_check.log) |
| `safety` | `python3 tests/safety.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-22 23:53 UTC, 11 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/safety.log) |
| `scene_check` | `python3 tests/scene_check.py target/release/blender-gpu-mcp` | 2026-12-22 23:41 UTC, 7 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/scene_check.log) |
| `scene_state` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/scene_state.py` | 2026-12-22 23:41 UTC, 4 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/scene_state.log) |
| `sculpt_precision` | `python3 tests/sculpt_precision.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-22 23:53 UTC, 3 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/sculpt_precision.log) |
| `session_check` | `python3 tests/session_check.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-23 00:00 UTC, 19 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/session_check.log) |
| `studio_publish` | `python3 tests/studio_publish.py target/release/blender-gpu-mcp "$(mktemp -d)"/publish` | 2026-12-22 23:41 UTC, 18 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/studio_publish.log) |
| `style` | `python3 tests/style.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-22 23:52 UTC, 651 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/style.log) |
| `style_calibrate` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/style_calibrate.py` | 2026-12-23 00:03 UTC, 174 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/style_calibrate.log) |
| `style_math` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/style_math.py` | 2026-12-22 23:45 UTC, 14 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/style_math.log) |
| `style_state` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/style_state.py` | 2026-12-22 23:46 UTC, 88 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/style_state.log) |
| `surface` | `python3 tests/surface.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-22 23:50 UTC, 249 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/surface.log) |
| `surface_math` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/surface_math.py` | 2026-12-22 23:49 UTC, 2 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/surface_math.log) |
| `together` | `python3 tests/together.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-22 23:51 UTC, 93 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/together.log) |
| `workspaces` | `python3 tests/workspaces.py target/release/blender-gpu-mcp` | 2026-12-23 00:03 UTC, 237 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/workspaces.log) |
| `worlds` | `"$BLENDER_PATH" -b --factory-startup --python-exit-code 1 -P tests/worlds.py` | none |
| `worlds_e2e` | `python3 tests/worlds_e2e.py target/release/blender-gpu-mcp "$(mktemp -d)"` | 2026-12-22 23:51 UTC, 20 s, commit `ce936b6d`, [output](../tests/proof/runs/linux-cpu/worlds_e2e.log) |
