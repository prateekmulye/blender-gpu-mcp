---
name: ai-video-handoff
description: Use when Blender previs must feed an AI image or video model (Higgsfield, Seedance, Veo, Kling, Runway, Luma, LTX, Wan VACE, Cosmos Transfer and similar) or when a generated clip comes back into Blender - handoff_pack renders the conditioning pack (start/end frames, depth, normals, edges, pose, exact camera, control videos) at a quality tier, plate_ingest brings the clip in, continuity_check measures drift and says whether to reuse the Blender camera. Also covers spending rules. Not for fully rendered CG shots (cinematography plus film-vfx).
when_to_use: AI video, image to video, video to video, start frame, end frame, control video, depth map, pose, ControlNet, keyframes for AI, reference images, Higgsfield, Seedance, Veo, Kling, Runway, Luma, LTX, Wan, Cosmos, hybrid pipeline, generate the shot, bring the AI clip back, composite over AI footage.
---

# The two-way bridge: Blender previs to AI video and back

Blender owns space, lens, blocking and continuity. The video model owns texture and motion. The `handoff` toolset makes the exchange exact: everything sent out is measured from the scene, and everything that comes back is measured against it. Nothing about the shot is guessed, and the server never calls a model or the network.

Enable it once: `toolsets` with `{"enable":["handoff"]}`.

## 1. Out: the conditioning pack

For each shot, after the previs is approved:

`handoff_pack` with `{"shot":"S01","camera":"S01 Establish cam","frames":[1,96],"tier":"standard"}`

It writes `handoff/S01/`: `beauty_start.png`, `beauty_end.png`, `clay_*`, `depth_*` (16-bit inverse depth, near is white), `normal_*` (camera space), `edges_*` (structure lines from depth and normals), `pose_*` and `pose.json` (every armature, projected), `camera.json` (intrinsics and OpenCV/Blender extrinsics per frame) and `handoff.json` (SHA-256 of every file). The reply gives the camera move in words with exact magnitudes and the lens, for the prompt.

| Tier | Size (long side) | Beauty | Default controls | Use it for |
|---|---|---|---|---|
| `draft` | 960 | EEVEE 16 | beauty, depth, pose, camera | blocking tests, cheapest model tiers |
| `standard` | 1280 | EEVEE 64 | + clay, edges | most image-to-video work |
| `hero` | 1920 | Cycles 128 | every control | 1080p delivery, control-video models |
| `cinema` | 3840 | Cycles 512 | every control + metric depth EXR | 4K models, compositing with real depth |

**Impossible objects are the exception.** Depth and edges show the real, broken shape behind the illusion. If the reply carries that `warning`, send beauty and normals (see impossible-geometry).

Add `"sequence":true` when the target takes a control or reference video (Kling motion control, Runway Aleph, Luma Modify, LTX IC-LoRA, Wan VACE, Cosmos Transfer). It also writes every frame and `beauty.mp4`, `depth.mp4`, `normal.mp4`, `edges.mp4` and `pose.mp4`. Depth is normalized over the whole shot, so control videos do not flicker.

For OpenPose-style pose control, map keypoints to bones once per character:

`handoff_pack` with `{"shot":"S02","tier":"hero","controls":["beauty","pose","camera"],"openpose_map":{"neck":"Hero/chest:tail","nose":"Hero/head:tail","r_shoulder":"Hero/upper_arm.R","r_elbow":"Hero/forearm.R","r_wrist":"Hero/forearm.R:tail","l_shoulder":"Hero/upper_arm.L","l_elbow":"Hero/forearm.L","l_wrist":"Hero/forearm.L:tail","r_hip":"Hero/thigh.R","r_knee":"Hero/shin.R","r_ankle":"Hero/shin.R:tail","l_hip":"Hero/thigh.L","l_knee":"Hero/shin.L","l_ankle":"Hero/shin.L:tail"}}`

Match the target model before rendering: its aspect ratio, resolution, fps and clip length (see [reference.md](reference.md)). Set the scene size and fps first, and keep shots inside the model's length limit.

## 2. The prompt

One shot = one action. Build it from the pack, not from memory: **subject (asset name) + action + `prompt_facts.camera_move` + `prompt_facts.lens` + light + mood + `prompt_facts.seconds`.**

> char_keeper ties the last knot on prop_kite, looks up as wind lifts his coat. Steady push in (1.20 m), 85 mm, shallow focus. Golden hour backlight, warm rim, haze. Quiet, tender. 4 s.

Describe motion, not the picture: the start frame already shows it. Use the same asset names every time.

## 3. Spend

Blender renders and local open-model generations are free. Paid generations cost money. Before any paid generation, show the user the shot, the prompt, the files you will upload and the quoted cost (use the provider's estimate or quote tool), and wait for a yes. Batch approvals per scene. The bgmcp plugin's guard hook asks for confirmation on every paid generation call it recognizes; never work around it. Never upload real people's likenesses or third-party IP.

## 3b. Free: generate locally with an open model

Before any paid run, try the shot on the user's own machine. `scripts/localgen.py` (a helper next to the server, standard-library Python) reads the pack, checks every file against `handoff.json`'s SHA-256, and runs an open-weights model with no account or credits:

```bash
# LTX-2.5 on Apple Silicon (ltx-2-studio's ltx-2-mlx, weights from Lightricks/LTX-2.5)
python3 scripts/localgen.py run S01 --workspace "$WS" --model ~/models/ltx-2.5 \
  -p "char_keeper ties the last knot on prop_kite, golden hour backlight"
# Control video through an IC-LoRA (pack made with sequence true)
python3 scripts/localgen.py run S01 --workspace "$WS" --model ~/models/ltx-2.5 \
  --lora ~/models/ltx-2.5-ic-lora-union.safetensors --control edges -p "..."
# Any ComfyUI you run (Wan 2.2 VACE-Fun, LTX IC-LoRA workflows): API workflow with {{placeholders}}
python3 scripts/localgen.py run S01 --workspace "$WS" --runner comfyui --workflow wan_vace.json -p "..."
# No GPU, no download: Lightricks' official LTX-2.5 Space on free ZeroGPU (start frame + prompt, up to 5 s)
python3 scripts/localgen.py run S01 --workspace "$WS" --runner space -p "..."
```

Use `--runner space` when the machine has no big GPU or limited data: only the start frame goes up and the clip comes down (a few MB). It uses the Hugging Face login (`HF_TOKEN` or `hf auth login`) for the free daily ZeroGPU quota; when the quota is spent, wait for the reset rather than paying. `--space-call` points it at another Space's endpoint with the same placeholders. For control videos without a local GPU, run `scripts/kaggle/localgen_wan_control.ipynb` on a free Kaggle GPU: it starts ComfyUI inside the notebook, downloads Wan 2.2 Fun Control 5B (about 18 GB, on Kaggle's network, not the user's) and runs `scripts/workflows/wan22_fun_control_5b.json` on the edges and depth passes of a pack. Or run ComfyUI on any box you own and use `--runner comfyui --allow-remote`.

`plan` prints what it would send; `--dry-run` checks the command or workflow. Keyframes mode pins `beauty_start` at frame 0 and `beauty_end` at the pack's last frame; the clip is generated at 8k+1 frames, longest side 768 by default, and trimmed back to the pack's length. The clip lands in `gen/<shot>_<tag>.mp4` with a sidecar JSON (model, prompt, seed, command, time, hash) whose `next` lists the `plate_ingest` and `continuity_check` calls. Workflow placeholders: `prompt`, `width`, `height`, `frames`, `fps`, `seed`, `end_index`, `start_image`, `end_image`, `control_video`, `lora`, `lora_strength`. ComfyUI must be on this machine unless the user passes `--allow-remote` for a box they run.

Licenses: LTX-2.x is free for entities under US$10M a year and Lightricks claims no rights in outputs; Wan 2.2 and VACE-Fun are Apache 2.0. Check the region and revenue limits of any other open model before using it (some exclude the US, EU or UK).

## 4. In: bring the clip back

1. Save the generation in the workspace (`gen/S01_v1.mp4`). Keep version numbers.
2. `plate_ingest` with `{"path":"gen/S01_v1.mp4","name":"S01_v1","shot":"S01"}`. It extracts `plates/S01_v1/` as numbered PNGs, loads the clip and conforms the scene. `vs_pack` reports aspect, fps and duration against the pack.
3. `continuity_check` with `{"shot":"S01","clip":"S01_v1"}`. Per checked frame: `structure_kept` (share of the pack's geometry edges found in the plate, corrected for chance), `framing_shift`, `ssim` and `color_shift` against the beauty frame. The verdict is pass, warn or fail, and the report is saved in `handoff/S01/`.

Act on the recommendation:

- **use_blender_camera**: the model kept the previs framing, so the shot camera already matches. Composite CG, particles, sky or set extensions over the plate with the compositor's `over_clip` effect and the same camera. No solve needed.
- **solve_camera**: the plate drifted. Either regenerate (only the failing range, if the tool allows), or `track_features` on the plate, `solve_camera`, then composite with the solved camera.

Thresholds are heuristics: tighten `min_structure` for hero work, and always look at the frames too.

## 5. Finish in Blender

- Composite: compositor effects `over_clip`, `mask` (roto that follows tracks), `keying`, then glare, colour balance and grain-free grading for the whole sequence.
- Add what models do badly: readable text and signs, exact logos you own, particles that obey the set, matching CG props from the pack's camera.
- Cut: edit-and-animatic, `strip_add` with `kind` `movie` in shot order, replacing the animatic strips.

## Check

Every shot has a pack at the agreed tier, a prompt built from `prompt_facts`, an approved cost, and a `continuity_check` report of pass (or a written reason for keeping a warn). File names match shot names.
