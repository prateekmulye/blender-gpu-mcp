#!/usr/bin/env python3
"""Cut a subject out of footage with a segmentation model on your own machine.

The `cutout` tool writes a job into the workspace: which frames, and where the
subject is (a click, a box or words). This helper reads the job, follows the
subject through every frame and writes one matte per frame plus result.json.
`cutout_load` then checks the mattes and brings them into Blender.

  python3 scripts/localcut.py hero --workspace ~/BlenderAssets     # one job
  python3 scripts/localcut.py --watch --workspace ~/BlenderAssets  # do jobs as they come

Models (all Apache 2.0, free, run locally):

  SAM 2.1             follows the subject        facebook/sam2.1-hiera-small   (184 MB)
  Grounding DINO tiny finds it from words        IDEA-Research/grounding-dino-tiny (690 MB, only for words)
  ViTMatte small      soft edges, hair, blur     hustvl/vitmatte-small-composition-1k (104 MB, only for edges fine)

Give a folder or a Hugging Face name. Nothing is downloaded unless you pass
--download. No account, no paid service: your footage never leaves the machine.

This is a helper, separate from the MCP server: the server and the Blender
add-on still have no network or process code. It needs torch, transformers,
Pillow and numpy:  pip install torch transformers pillow numpy
"""
import argparse, hashlib, json, os, re, sys, time

SCHEMA = "bgmcp.cutout/1"
SAM = "facebook/sam2.1-hiera-small"
DINO = "IDEA-Research/grounding-dino-tiny"
MATTE = "hustvl/vitmatte-small-composition-1k"
NAME = re.compile(r"[A-Za-z0-9 _-][A-Za-z0-9 _.-]{0,62}")


class CutError(Exception):
    pass


def inside(root, rel):
    """A workspace file as an absolute path. Jobs are data: they may not point elsewhere."""
    root = os.path.realpath(root)
    full = os.path.realpath(os.path.join(root, rel))
    if os.path.isabs(rel) or os.path.commonpath([root, full]) != root:
        raise CutError(f"{rel} is outside the workspace")
    return full


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def write_json(path, data):
    with open(path + ".part", "w") as f:
        json.dump(data, f, indent=1)
    os.replace(path + ".part", path)


def load_job(ws, name):
    if not NAME.fullmatch(name):
        raise CutError("job names use letters, digits, space, _ . -")
    path = inside(ws, f"cutouts/{name}/job.json")
    if not os.path.isfile(path):
        raise CutError(f"no job at {path}: run the cutout tool first")
    with open(path) as f:
        job = json.load(f)
    if job.get("schema") != SCHEMA:
        raise CutError(f"{path} is not a {SCHEMA} job")
    return job, os.path.dirname(path)


class Models:
    def __init__(self, args):
        try:
            import numpy, torch, transformers, PIL  # noqa: F401
        except ImportError as e:
            raise CutError(f"{e.name} is missing: pip install torch transformers pillow numpy")
        self.torch, self.args = torch, args
        self.device = args.device if args.device != "auto" else "cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu"
        self.have = {}

    def get(self, kind):
        if kind in self.have:
            return self.have[kind]
        import transformers as tf
        where, model, prep = {"sam": (self.args.model, tf.Sam2VideoModel, tf.Sam2VideoProcessor),
                              "dino": (self.args.words_model, tf.AutoModelForZeroShotObjectDetection, tf.AutoProcessor),
                              "matte": (self.args.edge_model, tf.VitMatteForImageMatting, tf.VitMatteImageProcessor)}[kind]
        try:
            kw = {"local_files_only": not self.args.download}
            self.have[kind] = model.from_pretrained(where, use_safetensors=True, **kw).to(self.device).eval(), prep.from_pretrained(where, **kw)
        except OSError as e:
            raise CutError(f"{where} is not on this machine. Run again with --download to fetch it once (free, Apache 2.0), or give a folder. ({str(e).splitlines()[0][:160]})")
        return self.have[kind]


def find_words(models, image, words):
    """The most likely box for a phrase, as pixels."""
    model, prep = models.get("dino")
    inputs = prep(images=image, text=words.lower().strip().rstrip(".") + ".", return_tensors="pt").to(models.device)
    with models.torch.inference_mode():
        out = model(**inputs)
    found = prep.post_process_grounded_object_detection(out, inputs.input_ids, threshold=0.25, text_threshold=0.2, target_sizes=[image.size[::-1]])[0]
    if not len(found["scores"]):
        raise CutError(f"found nothing that looks like {words!r} in that frame: give a point or a box instead")
    order = found["scores"].argsort(descending=True)
    return [{"box": [round(float(v), 1) for v in found["boxes"][i]], "score": round(float(found["scores"][i]), 3)} for i in order[:5]]


def grow(np, m, r):
    """Dilate a boolean picture by r pixels (a square brush)."""
    for axis in (0, 1):
        s = np.cumsum(np.pad(m.astype(np.int32), [(r + 1, r) if a == axis else (0, 0) for a in (0, 1)]), axis=axis)
        n = m.shape[axis]
        m = np.take(s, range(2 * r + 1, n + 2 * r + 1), axis) - np.take(s, range(0, n), axis) > 0
    return m


def fine_edges(models, image, alpha, band):
    """Replace a band around the edge with the matting model's answer; leave the rest alone."""
    import numpy as np
    model, prep = models.get("matte")
    solid = alpha > 0.5
    if not solid.any() or solid.all():
        return alpha
    outer, inner = grow(np, solid, band), ~grow(np, ~solid, band)
    # Only the part of the picture that matters: matting a crop is quicker and sharper.
    ys, xs = np.where(outer)
    pad = 4 * band
    y0, y1, x0, x1 = max(0, ys.min() - pad), ys.max() + pad + 1, max(0, xs.min() - pad), xs.max() + pad + 1
    trimap = np.where(inner, 255, np.where(outer, 128, 0)).astype(np.uint8)[y0:y1, x0:x1]
    crop = np.asarray(image)[y0:y1, x0:x1]
    inputs = prep(images=crop, trimaps=trimap, return_tensors="pt").to(models.device)
    with models.torch.inference_mode():
        got = model(**inputs).alphas[0, 0].float().cpu().numpy()[:crop.shape[0], :crop.shape[1]]
    out = solid.astype(np.float32)
    out[y0:y1, x0:x1] = np.where(trimap == 128, got, out[y0:y1, x0:x1])
    return out


def cut(models, ws, name, say=print):
    import numpy as np
    from PIL import Image
    torch = models.torch
    job, folder = load_job(ws, name)
    began = time.time()
    files = [inside(ws, f) for f in job["frames"]]
    images = [Image.open(f).convert("RGB") for f in files]
    w, h = images[0].size
    if [w, h] != list(job["size"]) or any(i.size != (w, h) for i in images):
        raise CutError("the frames changed size since the job was written: run cutout again")
    first = job["first_frame"]
    prompts, found = [dict(p) for p in job["prompts"]], None
    for p in prompts:
        if p.get("words"):
            found = find_words(models, images[p["frame"] - first], p["words"])
            say(f"{name}: {p['words']!r} is at {found[0]['box']} (score {found[0]['score']})")
            p["pixels"] = found[0]["box"]
    model, prep = models.get("sam")
    session = prep.init_video_session(video=images, inference_device=models.device, video_storage_device="cpu", inference_state_device=models.device)
    px = lambda uv: [uv[0] * w, (1 - uv[1]) * h]  # tools count from the bottom left, pictures from the top
    for p in prompts:
        at = p["frame"] - first
        kw = {}
        dots = [(px(q), 1) for q in p.get("points", []) + p.get("keep", [])] + [(px(q), 0) for q in p.get("avoid", [])]
        if dots:
            kw = {"input_points": [[[d for d, _ in dots]]], "input_labels": [[[k for _, k in dots]]]}
        box = p.get("pixels")
        if p.get("box"):
            (x0, y1), (x1, y0) = px(p["box"][:2]), px(p["box"][2:])
            box = [x0, y0, x1, y1]
        if box:
            kw["input_boxes"] = [[box]]
        prep.add_inputs_to_inference_session(session, frame_idx=at, obj_ids=1, **kw)
        with torch.inference_mode():
            model(session, frame_idx=at)
    start = min(p["frame"] for p in prompts) - first
    band = max(3, round(max(w, h) / 160))
    rows = {}

    def keep(out):
        i = out.frame_idx
        # The model answers at a quarter of its own size, in log odds: smooth it up, then turn it into cover.
        logits = torch.nn.functional.interpolate(out.pred_masks.float().cpu(), size=(h, w), mode="bicubic", align_corners=False)[0, 0].numpy()
        sure = 1 / (1 + np.exp(-np.clip(logits, -30, 30)))
        alpha = (logits > 0).astype(np.float32) if job["edges"] == "hard" else sure.astype(np.float32)
        if job["edges"] == "fine":
            alpha = fine_edges(models, images[i], sure, band)
        solid = sure > 0.5
        file = f"matte_{first + i:04d}.png"
        Image.fromarray(np.round(np.clip(alpha, 0, 1) * 255).astype(np.uint8), "L").save(os.path.join(folder, file))
        rows[i] = {"frame": first + i, "file": file, "sha256": sha256(os.path.join(folder, file)),
                   "sure": round(float(np.abs(sure[grow(np, solid, 2)] - 0.5).mean() * 2), 3) if solid.any() else 0.0}
        if len(rows) % 10 == 0:
            say(f"{name}: {len(rows)} of {len(files)} frames, {time.time() - began:.0f} s")

    for old in os.listdir(folder):
        if re.fullmatch(r"matte_\d+\.png|result\.json", old):
            os.remove(os.path.join(folder, old))
    for back in (False, True):
        for out in model.propagate_in_video_iterator(session, start_frame_idx=start, reverse=back):
            if out.frame_idx not in rows:
                keep(out)
    result = {"schema": SCHEMA, "job": job["id"], "model": str(models.args.model), "edge_model": str(models.args.edge_model) if job["edges"] == "fine" else None,
              "device": models.device, "seconds": round(time.time() - began, 1), "words_found": found, "frames": [rows[i] for i in sorted(rows)]}
    write_json(os.path.join(folder, "result.json"), result)
    say(f"{name}: {len(rows)} mattes in {result['seconds']} s. Next: cutout_load {{\"name\": \"{name}\"}}")
    return result


def waiting(ws):
    """Jobs with no result, or with a result for an older job."""
    root = os.path.join(ws, "cutouts")
    for name in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        try:
            job, folder = load_job(ws, name)
            for done in ("result.json", "failed.json"):
                path = os.path.join(folder, done)
                if os.path.isfile(path) and json.load(open(path)).get("job") == job["id"]:
                    break
            else:
                yield name, job, folder
        except (CutError, ValueError, KeyError):
            continue


def watch(models, ws, every=1.0):
    os.makedirs(os.path.join(ws, "cutouts"), exist_ok=True)
    print(f"waiting for cutout jobs in {ws} (Ctrl+C stops)", flush=True)
    beat = os.path.join(ws, "cutouts", "helper.json")
    alive = lambda *said: (write_json(beat, {"time": time.time(), "doing": said[0] if said else None}), said and print(*said, flush=True))
    try:
        while True:
            alive()
            for name, job, folder in waiting(ws):
                alive(f"{name}: started")
                try:
                    cut(models, ws, name, alive)
                except Exception as e:  # one bad job must not end the watch
                    write_json(os.path.join(folder, "failed.json"), {"job": job["id"], "why": str(e)[:400]})
                    print(f"{name}: failed: {e}", flush=True)
            time.sleep(every)
    finally:
        if os.path.isfile(beat):
            os.remove(beat)


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("name", nargs="?", help="the job to do")
    a.add_argument("--workspace", default=os.environ.get("BEVEL_WORKSPACE") or os.environ.get("BGMCP_WORKSPACE", "~/BlenderAssets"))
    a.add_argument("--watch", action="store_true", help="keep running and do every job the cutout tool writes")
    a.add_argument("--model", default=SAM, help="SAM 2.1 folder or name")
    a.add_argument("--words-model", default=DINO)
    a.add_argument("--edge-model", default=MATTE)
    a.add_argument("--device", default="auto", choices=["auto", "cuda", "mps", "cpu"])
    a.add_argument("--download", action="store_true", help="fetch a missing model from Hugging Face")
    args = a.parse_args(argv)
    if bool(args.name) == args.watch:
        a.error("give a job name, or --watch")
    try:
        ws = os.path.realpath(os.path.expanduser(args.workspace))
        models = Models(args)
        watch(models, ws) if args.watch else cut(models, ws, args.name)
    except CutError as e:
        sys.exit(f"localcut: {e}")
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
