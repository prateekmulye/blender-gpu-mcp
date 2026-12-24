# Which pack files each model takes

Checked 13 December 2026 from the providers' own documentation. Limits change often: read the current docs before a paid run, and prefer what the user's tool shows over this table.

| Model | What it takes from the pack | Limits that matter for the pack | Source |
|---|---|---|---|
| Veo 3.1 (Google) | `beauty_start` as `image`, `beauty_end` as `lastFrame`; up to 3 reference images (character sheets) | 4, 6 or 8 s (8 s with references, 1080p or 4K); 16:9 or 9:16; 24 fps | [Gemini API: Veo](https://ai.google.dev/gemini-api/docs/veo) |
| Seedance 2.0 (ByteDance) | first frame, or first and last frame; up to 9 reference images, 3 reference videos (`beauty.mp4`, `pose.mp4`) and 3 audio clips | 4-15 s; 21:9, 16:9, 4:3, 1:1, 3:4, 9:16; 480p-1080p, 4K on the full model; no real human faces in references | [BytePlus ModelArk: Seedance 2.0](https://docs.byteplus.com/docs/en/modelark/seedance-2-0.md) |
| Kling 3.0 motion control | a reference video (`beauty.mp4`, or a mocap or clay render of the action) plus a character image | reference 3-30 s, under 10 MB, at least 300 px; image aspect 1:2.5 to 2.5:1; output follows the video's length up to 30 s | [Kling v3.0 Motion Control API](https://novita.ai/docs/api-reference/model-apis-kling-v3.0-motion-control.md) |
| Luma Ray 3.2 modify | `beauty.mp4` as the source, `beauty_start` pinned as frame 0 | keeps the source aspect; strength `adhere`, `flex` or `reimagine`; follows motion and composition but is "not a surgical editor" | [Luma Ray 3.2 editing guide](https://runware.ai/docs/models/luma-ray3-2/guides/editing-video.md) |
| Runway Aleph 2 | `beauty.mp4` (or a clay or previs render) for restyle, relight and object edits | check current limits | [Runway Aleph 2](https://runwayml.com/product/aleph-2) |
| LTX (open weights) IC-LoRA | `depth.mp4`, `pose.mp4`, `edges.mp4` (Union, Canny), reference clips | match the control's resolution and fps to the generation; 24-30 fps works best | [LTX IC-LoRA guide](https://docs.ltx.io/open-source-model/usage-guides/ic-lo-ra) |
| Wan VACE (open weights) | depth, pose and edge control videos, first and last frames, masks | runs locally (ComfyUI); check the model card for size and frame rules | [VACE paper](https://openaccess.thecvf.com/content/ICCV2025/papers/Jiang_VACE_All-in-One_Video_Creation_and_Editing_ICCV_2025_paper.pdf) |
| NVIDIA Cosmos Transfer | `depth.mp4`, `edges.mp4` (edge), segmentation; each control has a weight | control videos need at least the output's frame count and an aspect within 5% | [Cosmos Transfer NIM](https://docs.nvidia.com/nim/cosmos/latest/transfer.html) |
| Higgsfield | routes to several of the models above (Seedance, Kling, Veo and others), so use that model's row; its MCP has cost estimate tools | credits per generation; ask before every spend | [Higgsfield Blender add-on](https://higgsfield.ai/blog/higgsfield-blender-plugin) |

## Picking a route by shot

| Shot | Route | Pack |
|---|---|---|
| Establishing, slow camera move, no acting | first + last frame | `standard`, beauty and clay |
| Character acting to a performance | motion control from a reference video | `hero`, `sequence`, beauty and pose |
| Complex camera through a built set | control video (depth or edges) | `hero`, `sequence`, depth and edges |
| Restyle a finished previs | video to video (modify, Aleph) | `hero`, `sequence`, beauty |
| VFX plate to composite CG into | any route, then `continuity_check` | add `camera`; use `cinema` for metric depth |

## Cost habits

- Try `scripts/localgen.py` (LTX-2.5 on the Mac, or ComfyUI) first; pay only for shots the open model can't hold.
- Render `draft` packs while blocking. They cost nothing and the first paid generation only happens on an approved shot.
- Generate the shortest clip the shot needs, at the lowest resolution that will be kept, then upscale the keepers.
- Run `continuity_check` before any second attempt: if structure held but colour drifted, fix colour in the compositor instead of paying again.

## Layering and relighting over Blender renders

Image models that help a Blender-planned shot without replacing it. Check licences before use; generation on a paid service still needs the user's yes.

| Model | What it does for the pipeline | Licence and notes | Source |
|---|---|---|---|
| Qwen-Image-Layered (Qwen, released 19 December 2025) | Decomposes one image into N RGBA layers (background, characters, props), exportable as PSD or PPTX, so a generated hero frame can be split and re-composited over the Blender plate | Apache 2.0; diffusers pipeline; runs locally on a large GPU | [GitHub](https://github.com/QwenLM/Qwen-Image-Layered), [paper arXiv 2512.15603](https://arxiv.org/abs/2512.15603) |
| IC-Light | Relights a subject from a text description or from a background image, to match a character frame to the Blender set's light | Repository Apache 2.0; its bundled BRIA RMBG background remover is non-commercial, so swap in an open remover such as BiRefNet | [GitHub](https://github.com/lllyasviel/IC-Light) |

Workflow: render the Blender plate and the `depth`/`edges` controls → generate or restyle the hero frame → split it with a layering model → relight the character layer to the plate → composite in Blender (`compositor` `over_clip` or image strips) → use the composite as `beauty_start` for the video model. Keep the Blender camera as the truth and run `continuity_check` on the returned clip.
