#!/usr/bin/env python3
"""Paint a surface_views pack with an image model on your own machine.

Reads surface/<pack>/surface.json, sends its control pictures to a local runner
and writes the finished pictures to gen/, with a sidecar JSON (runner, model,
prompt, seed, timing, hashes) and the surface_project call that puts them on the
mesh. No paid service, no account, no credits.

Modes:

  sheet  all sides in one picture (default): one model call, so the sides agree
  views  one call per side: more pixels each, but the sides can disagree
  fill   inpaint only what is still missing in one or more views; make the pack
         again with controls current, missing and your control first

Runners:

  comfyui    a ComfyUI server you run, driven by your own workflow saved in API
             format, with {{placeholders}}. Loopback only unless --allow-remote.
             Placeholders: prompt negative seed width height steps guidance
             strength and depth_image normal_image edges_image clay_image
             init_image mask_image.
  diffusers  a model folder or cached model through the diffusers library in this
             Python, with one ControlNet per control. Never downloads unless you
             pass --download.

This is a helper script, separate from the MCP server: the server and the Blender
add-on still have no network or process code. Standard library only, except that
the diffusers runner needs torch, diffusers and Pillow.

  python3 scripts/localpaint.py crate --workspace ~/bevel -p "weathered oak crate, iron bands" \\
      --runner comfyui --workflow depth_controlnet_api.json
"""

import argparse
import hashlib
import ipaddress
import json
import os
import re
import struct
import sys
import time
import urllib.parse
import urllib.request
import uuid

SCHEMA = "bgmcp.surface/1"
GEN_SCHEMA = "bgmcp.localpaint/1"
CONTROLS = ("depth", "normal", "edges", "clay")
PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")
NEGATIVE = "text, watermark, frame, border, strong shadows, highlights, blurry"


class PaintError(Exception):
    pass


# ------------------------------------------------------------------ the pack

def _inside(root, path):
    root, path = os.path.realpath(root), os.path.realpath(path)
    return os.path.commonpath([root, path]) == root


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def png_size(path):
    with open(path, "rb") as f:
        head = f.read(24)
    if head[:8] != b"\x89PNG\r\n\x1a\n" or len(head) < 24:
        raise PaintError(f"{os.path.basename(path)} is not a PNG")
    return struct.unpack(">II", head[16:24])


def load_pack(workspace, pack):
    if not re.fullmatch(r"[A-Za-z0-9 _.-]{1,64}", pack) or pack.strip(".") == "":
        raise PaintError("pack names use letters, digits, space, _ . - (max 64)")
    folder = os.path.join(workspace, "surface", pack)
    path = os.path.join(folder, "surface.json")
    if not os.path.isfile(path):
        raise PaintError(f"no pack at {path}: run surface_views first")
    with open(path) as f:
        m = json.load(f)
    if m.get("schema") != SCHEMA:
        raise PaintError(f"{path} is not a {SCHEMA} pack")
    return m, folder


def _file(workspace, folder, files, kind):
    if kind not in files:
        raise PaintError(f"the pack has no {kind} picture: run surface_views again with {kind} in controls")
    p = os.path.join(folder, files[kind])
    if not _inside(workspace, p):
        raise PaintError(f"pack path leaves the workspace: {files[kind]}")
    if not os.path.isfile(p):
        raise PaintError(f"missing pack file {files[kind]}: run surface_views again")
    return p


def plan(args):
    """The model calls to make: a list of jobs, each with its inputs, size, prompt and output."""
    ws = os.path.realpath(os.path.expanduser(args.workspace))
    m, folder = load_pack(ws, args.pack)
    tag = args.tag or f"v{time.strftime('%Y%m%d-%H%M%S')}"
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,40}", tag):
        raise PaintError("--tag uses letters, digits, _ . - (max 40)")
    stem = os.path.join(ws, "gen", f"{args.pack.replace(' ', '_')}_{tag}")
    subject = args.prompt.strip().rstrip(".")
    plain = "even flat lighting, plain dark background"
    jobs = []
    if args.mode == "sheet":
        sh = m.get("sheet")
        if not sh:
            raise PaintError("the pack has no sheet (more than one view and sheet true): use --mode views")
        cols, rows = sh["columns"], sh["rows"]
        cell = max(64, args.long_side // max(cols, rows) // 8 * 8)
        words = ", ".join(v["words"] for v in m["views"])
        jobs.append({"inputs": {f"{c}_image": _file(ws, folder, sh["files"], c) for c in args.control},
                     "width": cols * cell, "height": rows * cell, "output": stem + "_sheet.png",
                     # Many models read only the first 77 tokens, so what matters most comes first.
                     "prompt": f"{subject}, {plain}. One object from {len(m['views'])} sides in a grid, "
                               f"same materials in every cell: {words}."})
    else:
        want = args.view or [v["view"] for v in m["views"]]
        by = {v["view"]: v for v in m["views"]}
        side = max(64, args.long_side // 8 * 8)
        for k in want:
            if k not in by:
                raise PaintError(f"the pack has no view {k}")
            v = by[k]
            job = {"view": k, "inputs": {f"{c}_image": _file(ws, folder, v["files"], c) for c in args.control},
                   "width": side, "height": side, "output": f"{stem}_view_{k:02d}.png",
                   "prompt": f"{subject}, {plain}, {v['words']}."}
            if args.mode == "fill":
                job["inputs"]["init_image"] = _file(ws, folder, v["files"], "current")
                job["inputs"]["mask_image"] = _file(ws, folder, v["files"], "missing")
            jobs.append(job)
    for j in jobs:
        j["seed"] = args.seed  # the same seed for every view keeps them closer to each other
        if os.path.exists(j["output"]):
            raise PaintError(f"{os.path.relpath(j['output'], ws)} already exists: use another --tag")
    return ws, stem, jobs


# ------------------------------------------------------------------ ComfyUI

def check_url(url, allow_remote):
    u = urllib.parse.urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise PaintError("--comfy-url must be http(s)://host:port")
    try:
        ok = ipaddress.ip_address(u.hostname).is_loopback
    except ValueError:
        ok = u.hostname == "localhost"
    if not ok and not allow_remote:
        raise PaintError("--comfy-url is not on this machine: pass --allow-remote for a server you run yourself")
    return url.rstrip("/")


def fill_workflow(wf, values):
    """Replace {{name}} in every string. A string that is exactly one placeholder takes the value's type."""
    missing = set()

    def one(mt):
        if mt.group(1) not in values:
            missing.add(mt.group(1))
            return mt.group(0)
        return str(values[mt.group(1)])

    def sub(v):
        if isinstance(v, dict):
            return {k: sub(x) for k, x in v.items()}
        if isinstance(v, list):
            return [sub(x) for x in v]
        if isinstance(v, str):
            whole = PLACEHOLDER.fullmatch(v)
            return values[whole.group(1)] if whole and whole.group(1) in values else PLACEHOLDER.sub(one, v)
        return v

    out = sub(wf)
    if missing:
        raise PaintError(f"the workflow uses placeholders this mode does not provide: {', '.join(sorted(missing))}")
    return out


def _http(method, url, data=None, headers=None, timeout=60):
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 (checked URL)
        return r.read()


def _upload(base, path):
    boundary = uuid.uuid4().hex
    name = f"bgmcp_{uuid.uuid4().hex[:8]}_{os.path.basename(path)}"
    with open(path, "rb") as f:
        body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"image\"; filename=\"{name}\"\r\n"
                f"Content-Type: image/png\r\n\r\n").encode() + f.read() + f"\r\n--{boundary}--\r\n".encode()
    r = json.loads(_http("POST", base + "/upload/image", body, {"Content-Type": f"multipart/form-data; boundary={boundary}"}))
    return f"{r['subfolder']}/{r['name']}" if r.get("subfolder") else r["name"]


def comfy_runner(args):
    base = check_url(args.comfy_url, args.allow_remote)
    if not args.workflow:
        raise PaintError("comfyui needs --workflow (a workflow saved in API format, with {{placeholders}})")
    with open(os.path.expanduser(args.workflow)) as f:
        wf = json.load(f)
    used = set(PLACEHOLDER.findall(json.dumps(wf)))

    def request(job, send):
        ignored = set(job["inputs"]) - used
        if ignored:
            raise PaintError(f"the workflow never uses {', '.join(sorted(ignored))}, so the result would not follow the mesh")
        values = {**{k: job[k] for k in ("prompt", "seed", "width", "height")}, "negative": args.negative,
                  "steps": args.steps, "guidance": args.guidance, "strength": args.strength}
        for k, path in job["inputs"].items():
            values[k] = _upload(base, path) if send else os.path.basename(path)
        return fill_workflow(wf, values)

    def run(job):
        body = json.dumps({"prompt": request(job, True), "client_id": uuid.uuid4().hex}).encode()
        pid = json.loads(_http("POST", base + "/prompt", body, {"Content-Type": "application/json"}))["prompt_id"]
        deadline = time.monotonic() + args.timeout
        while True:
            entry = json.loads(_http("GET", base + "/history/" + urllib.parse.quote(pid))).get(pid)
            if entry:
                status = entry.get("status", {})
                if status.get("status_str") == "error":
                    raise PaintError(f"ComfyUI reported an error: {json.dumps(status.get('messages', []))[:400]}")
                outs = [o for node in entry.get("outputs", {}).values() for o in node.get("images", [])
                        if str(o.get("filename", "")).lower().endswith(".png")]
                if outs:
                    break
                if status.get("completed"):
                    raise PaintError("ComfyUI finished without a PNG: end the workflow with a Save Image node")
            if time.monotonic() > deadline:
                raise PaintError(f"no result after {args.timeout} s (prompt {pid} may still be running)")
            time.sleep(args.poll)
        # A saved picture before a preview, when the workflow has both.
        o = sorted(outs, key=lambda o: o.get("type") != "output")[0]
        q = urllib.parse.urlencode({"filename": o["filename"], "subfolder": o.get("subfolder", ""), "type": o.get("type", "output")})
        return _http("GET", base + "/view?" + q, timeout=600)

    run.check = lambda job: request(job, False)
    run.model = os.path.basename(args.workflow)
    return run


# ------------------------------------------------------------------ diffusers

def diffusers_runner(args):
    if not args.model or len(args.controlnet) != len(args.control):
        raise PaintError("diffusers needs --model and one --controlnet for each --control, in the same order")

    def load():
        try:
            import torch
            from diffusers import AutoPipelineForInpainting, AutoPipelineForText2Image, ControlNetModel
        except ImportError as e:
            raise PaintError(f"the diffusers runner needs torch, diffusers, transformers and Pillow in this Python ({e})")
        dev = args.device or ("cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu")
        dtype = torch.float16 if dev == "cuda" else torch.float32
        kw = {"torch_dtype": dtype, "local_files_only": not args.download, "use_safetensors": True}
        try:
            nets = [ControlNetModel.from_pretrained(os.path.expanduser(c), **kw) for c in args.controlnet]
            cls = AutoPipelineForInpainting if args.mode == "fill" else AutoPipelineForText2Image
            pipe = cls.from_pretrained(os.path.expanduser(args.model), controlnet=nets if len(nets) > 1 else nets[0], **kw)
        except (OSError, ValueError) as e:
            raise PaintError(f"could not load the model: {str(e)[:300]}" + ("" if args.download else " (pass --download to fetch it)"))
        return pipe.to(dev), torch

    state = {}

    def run(job):
        if not state:
            state["pipe"], state["torch"] = load()
        import io
        from PIL import Image
        size = (job["width"], job["height"])

        def pic(kind, how=Image.LANCZOS):
            with Image.open(job["inputs"][kind]) as im:
                return im.convert("RGB").resize(size, how)

        maps = [pic(f"{c}_image") for c in args.control]
        scale = [args.control_strength] * len(maps)
        many = len(maps) > 1
        kw = {"prompt": job["prompt"], "negative_prompt": args.negative, "width": size[0], "height": size[1],
              "num_inference_steps": args.steps, "guidance_scale": args.guidance,
              "controlnet_conditioning_scale": scale if many else scale[0],
              "generator": state["torch"].Generator("cpu").manual_seed(job["seed"])}
        maps = maps if many else maps[0]
        if args.mode == "fill":
            kw.update(image=pic("init_image"), mask_image=pic("mask_image", Image.NEAREST).convert("L"),
                      control_image=maps, strength=args.strength)
        else:
            kw["image"] = maps
        out = state["pipe"](**kw)
        if any(getattr(out, "nsfw_content_detected", None) or []):
            raise PaintError("the model's safety filter blanked the picture: change the prompt or the seed")
        buf = io.BytesIO()
        out.images[0].save(buf, "PNG")
        return buf.getvalue()

    run.check = lambda job: None
    run.model = args.model
    return run


# ------------------------------------------------------------------ main

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("pack")
    ap.add_argument("--workspace", default=os.environ.get("BEVEL_WORKSPACE") or os.environ.get("BGMCP_WORKSPACE", "."))
    ap.add_argument("-p", "--prompt", required=True, help="what the object is made of; the view words are added")
    ap.add_argument("--negative", default=NEGATIVE)
    ap.add_argument("--mode", choices=("sheet", "views", "fill"), default="sheet")
    ap.add_argument("--view", type=int, action="append", help="only this view (repeat for more)")
    ap.add_argument("--control", choices=CONTROLS, action="append", help="default depth (repeat for more)")
    ap.add_argument("--runner", choices=("comfyui", "diffusers"), default="comfyui")
    ap.add_argument("--long-side", type=int, default=1536, help="longest side of each generated picture (default 1536)")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--steps", type=int, default=25)
    ap.add_argument("--guidance", type=float, default=6.5)
    ap.add_argument("--strength", type=float, default=1.0, help="fill: how far to repaint the missing part (default 1)")
    ap.add_argument("--tag", help="version tag in the output names (default a timestamp)")
    ap.add_argument("--comfy-url", default="http://127.0.0.1:8188")
    ap.add_argument("--allow-remote", action="store_true")
    ap.add_argument("--workflow")
    ap.add_argument("--timeout", type=int, default=3600)
    ap.add_argument("--poll", type=float, default=1.0)
    ap.add_argument("--model", help="diffusers: model folder or name in the local cache")
    ap.add_argument("--controlnet", action="append", default=[], help="diffusers: one per --control, in order")
    ap.add_argument("--control-strength", type=float, default=1.0)
    ap.add_argument("--device", choices=("cuda", "mps", "cpu"))
    ap.add_argument("--download", action="store_true", help="diffusers: let it fetch weights from Hugging Face")
    ap.add_argument("--dry-run", action="store_true", help="check the pack and the workflow, print the jobs, run nothing")
    args = ap.parse_args(argv)
    args.control = list(dict.fromkeys(args.control or ["depth"]))
    if not 128 <= args.long_side <= 8192:
        ap.error("--long-side must be 128..8192")
    try:
        ws, stem, jobs = plan(args)
        run = {"comfyui": comfy_runner, "diffusers": diffusers_runner}[args.runner](args)
        if args.dry_run:
            for j in jobs:
                run.check(j)
            print(json.dumps({"jobs": jobs}, indent=1))
            return 0
        os.makedirs(os.path.dirname(stem), exist_ok=True)
        if not _inside(ws, os.path.dirname(stem)):
            raise PaintError("gen/ leads out of the workspace")
        t0, made = time.monotonic(), []
        for j in jobs:
            data = run(j)
            with open(j["output"], "wb") as f:
                f.write(data)
            w, h = png_size(j["output"])
            if abs(w * j["height"] - h * j["width"]) > 0.01 * h * j["width"]:
                raise PaintError(f"the model returned {w}x{h} for a {j['width']}x{j['height']} request, which would not line "
                                 f"up with the mesh; it is kept in {os.path.relpath(j['output'], ws)}")
            made.append({"path": os.path.relpath(j["output"], ws), "sha256": _sha256(j["output"]), "size": [w, h],
                         "prompt": j["prompt"], "seed": j["seed"], **({"view": j["view"]} if "view" in j else {})})
        call = {"pack": args.pack}
        if args.mode == "sheet":
            call["sheet"] = made[0]["path"]
        else:
            call["images"] = [{"view": x["view"], "path": x["path"]} for x in made]
        if args.mode == "fill":
            call["mode"] = "fill"
        res = {"seconds": round(time.monotonic() - t0, 1), "next": [{"tool": "surface_project", "args": call}]}
        side = stem + ".json"
        with open(side, "w") as f:
            json.dump({"schema": GEN_SCHEMA, "pack": args.pack, "mode": args.mode, "runner": args.runner, "model": run.model,
                       "controls": args.control, "steps": args.steps, "guidance": args.guidance, "pictures": made,
                       "cost": "local compute only, no credits", "license": "the license of the model you ran", **res}, f, indent=1)
        print(json.dumps({"pictures": [x["path"] for x in made], "sidecar": os.path.relpath(side, ws), **res}, indent=1))
        return 0
    except PaintError as e:
        print(f"localpaint: {e}", file=sys.stderr)
        return 2
    except OSError as e:
        print(f"localpaint: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
